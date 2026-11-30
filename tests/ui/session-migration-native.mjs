import {mkdir,readFile,writeFile} from 'node:fs/promises';

// Run via scripts/test-session-migration.ps1: ToneScope.exe --web-ui-test
// --session <file>. Hardware-free; never plays, monitors or records.
// TONESCOPE_SESSION_CASE: legacy-fast | legacy-in-range | current-invalid.
const port=Number(process.env.TONESCOPE_WEB_DEBUG_PORT);
const kind=process.env.TONESCOPE_SESSION_CASE;
const recovery=process.env.TONESCOPE_RECOVERY_SESSION;
const output=process.env.TONESCOPE_SESSION_TEST_OUTPUT;
let socket,sequence=0;const pending=new Map();
const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const assert=(condition,message)=>{if(!condition)throw Error(message);};
function call(method,params={}){return new Promise((resolve,reject)=>{const id=++sequence;const timer=setTimeout(()=>{pending.delete(id);reject(Error(`CDP timeout: ${method}`));},10000);pending.set(id,{resolve:value=>{clearTimeout(timer);resolve(value);},reject:error=>{clearTimeout(timer);reject(error);}});socket.send(JSON.stringify({id,method,params}));});}
async function evaluate(expression){const response=await call('Runtime.evaluate',{expression,awaitPromise:true,returnByValue:true});if(response.exceptionDetails)throw Error(JSON.stringify(response.exceptionDetails));return response.result.value;}
async function invoke(action,payload={}){const id=1000000+sequence;return evaluate(`new Promise(resolve=>{window.__JUCE__.backend.addEventListener('__juce__complete',value=>{if(value.promiseId===${id})resolve(value.result)});window.__JUCE__.backend.emitEvent('__juce__invoke',{name:'tonescopeCommand',params:[{version:1,action:${JSON.stringify(action)},...${JSON.stringify(payload)}}],resultId:${id}})})`);}
async function until(label,predicate,timeout=30000){const end=Date.now()+timeout;let last;while(Date.now()<end){last=await invoke('snapshot');if(predicate(last))return last;await pause(100);}throw Error(`${label}: ${JSON.stringify({status:last?.status,ready:last?.ready,notice:last?.sessionNotice})}`);}
const control=(state,key)=>state.controls.find(c=>c.key===key)?.value;
const banner=()=>evaluate('document.querySelector(".session-notice p")?.textContent ?? null');
await mkdir(output,{recursive:true});
const evidence={kind,port};
try{
 let target;const discoveryEnd=Date.now()+15000;while(Date.now()<discoveryEnd&&!target){try{const targets=await(await fetch(`http://127.0.0.1:${port}/json/list`)).json();target=targets.find(t=>t.type==='page'&&t.url.startsWith('https://juce.backend/'));}catch{}if(!target)await pause(100);}assert(target,'No embedded ToneScope page on the test port');
 socket=new WebSocket(target.webSocketDebuggerUrl);await new Promise((resolve,reject)=>{socket.onopen=resolve;socket.onerror=reject;});socket.onmessage=event=>{const message=JSON.parse(event.data);const request=pending.get(message.id);if(!request)return;pending.delete(message.id);message.error?request.reject(Error(JSON.stringify(message.error))):request.resolve(message.result);};await call('Runtime.enable');
 const bridgeEnd=Date.now()+15000;let ready=false;while(Date.now()<bridgeEnd&&!ready){try{ready=await evaluate('Boolean(window.__JUCE__?.backend)');}catch{}if(!ready)await pause(100);}assert(ready,'Native bridge did not initialize');
 if(kind==='current-invalid'){
  const state=await until('invalid session status',s=>/^Invalid session:/.test(s.status));
  evidence.appStatus=state.status;evidence.notice=state.sessionNotice;evidence.attackMs=control(state,'attackMs');
  assert(!state.sessionNotice&&(await banner())===null,'Rejected session showed a migration notice');
  assert(control(state,'attackMs')===18&&control(state,'releaseMs')===160,'Rejected session changed the controls');
 } else {
  const state=await until('session applied',s=>s.ready&&!!s.sessionNotice);
  const notice=state.sessionNotice;evidence.notice=notice;evidence.attackMs=control(state,'attackMs');evidence.releaseMs=control(state,'releaseMs');
  assert(notice.includes('schema 1')&&notice.includes('schema 2')&&notice.includes('responds faster'),'Notice does not explain the migration');
  if(kind==='legacy-fast'){
   assert(notice.includes('attackMs 0.1 ms was raised to 7.5 ms')&&notice.includes('releaseMs 10 ms was raised to 25 ms'),'Notice does not name the clamped parameters and values');
   assert(evidence.attackMs===7.5&&evidence.releaseMs===25,'Clamped values were not applied to the controls');
  } else {
   assert(notice.includes('attackMs 10 ms was kept')&&notice.includes('releaseMs 150 ms was kept')&&!notice.includes('raised'),'In-range notice is wrong');
   assert(evidence.attackMs===10&&evidence.releaseMs===150,'In-range legacy values changed');
  }
  const deadline=Date.now()+3000;let visible=null;while(Date.now()<deadline&&visible!==notice){visible=await banner();await pause(50);}
  assert(visible===notice,'Notice is not visible in the page');evidence.visible=visible;
  const shot=await call('Page.captureScreenshot',{format:'png'});await writeFile(`${output}/${kind}.png`,Buffer.from(shot.data,'base64'));
  assert(state.ready&&!state.busy,'Notice blocked the render');
  // The app's own session writer (recovery snapshot) must write the current schema.
  const saveEnd=Date.now()+10000;let saved;while(Date.now()<saveEnd){try{saved=JSON.parse(await readFile(recovery,'utf8'));if(saved.parameters?.attackMs===evidence.attackMs)break;}catch{}await pause(200);}
  assert(saved?.schema_version===2&&saved.parameters.attackMs===evidence.attackMs&&saved.parameters.releaseMs===evidence.releaseMs,'Saved session after migration is not schema 2 with the applied values');
  evidence.savedSchemaVersion=saved.schema_version;
  await invoke('notice.dismiss');
  const dismissed=await until('notice dismissed',s=>!s.sessionNotice,5000);
  assert((await banner())===null||(await pause(300),await banner())===null,'Dismissed notice is still visible');
  assert(control(dismissed,'attackMs')===evidence.attackMs,'Dismiss changed parameters');
 }
 evidence.status='passed';await writeFile(`${output}/${kind}.json`,JSON.stringify(evidence,null,2));console.log(JSON.stringify(evidence));
}catch(error){evidence.status='failed';evidence.message=error.stack??String(error);await writeFile(`${output}/${kind}.json`,JSON.stringify(evidence,null,2));throw error;}
finally{if(socket?.readyState===WebSocket.OPEN)socket.close();}
