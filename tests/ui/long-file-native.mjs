import {mkdir,writeFile} from 'node:fs/promises';

// Run against ToneScope.exe --web-ui-test --web-debug-port 9338 --source <121s WAV>.
// The test never invokes playback, monitoring, recording or audio-device controls.
// Set TONESCOPE_LONG_SILENT_PREFIX_FRAMES to exercise an ineligible RMS match.
const port=Number(process.env.TONESCOPE_WEB_DEBUG_PORT??9338);
const expectedFrames=Number(process.env.TONESCOPE_LONG_SOURCE_FRAMES??121*48000);
const expectedRate=Number(process.env.TONESCOPE_LONG_SOURCE_RATE??48000);
const silentPrefixFrames=Number(process.env.TONESCOPE_LONG_SILENT_PREFIX_FRAMES??0);
const output=process.env.TONESCOPE_LONG_TEST_OUTPUT??'artifacts/frontend-native-long-file';
const history=[];let socket,sequence=0;const pending=new Map();
const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const assert=(condition,message)=>{if(!condition)throw Error(message);};
const summary=s=>({selectionSummary:s.selectionSummary,controls:s.controls,stages:s.stages,source:s.source,sourceFrames:s.sourceFrames,duration:s.duration,sampleRate:s.sampleRate,streamedSource:s.streamedSource,inspectionOffset:s.inspectionOffset,inspectionEnd:s.inspectionEnd,selection:s.selection,position:s.position,latency:s.latency,revision:s.revision,renderedRevision:s.renderedRevision,ready:s.ready,busy:s.busy,status:s.status,metrics:s.metrics,playing:s.playing,monitoring:s.monitoring,recording:s.recording,waveformBins:s.dryPeaks?.length});
function call(method,params={}){return new Promise((resolve,reject)=>{const id=++sequence;const timer=setTimeout(()=>{pending.delete(id);reject(Error(`CDP timeout: ${method}`));},10000);pending.set(id,{resolve:value=>{clearTimeout(timer);resolve(value);},reject:error=>{clearTimeout(timer);reject(error);}});socket.send(JSON.stringify({id,method,params}));});}
async function evaluate(expression){const response=await call('Runtime.evaluate',{expression,awaitPromise:true,returnByValue:true});if(response.exceptionDetails)throw Error(JSON.stringify(response.exceptionDetails));return response.result.value;}
async function invoke(action,payload={}){const id=1000000+sequence;return evaluate(`new Promise(resolve=>{window.__JUCE__.backend.addEventListener('__juce__complete',value=>{if(value.promiseId===${id})resolve(value.result)});window.__JUCE__.backend.emitEvent('__juce__invoke',{name:'tonescopeCommand',params:[{version:1,action:${JSON.stringify(action)},...${JSON.stringify(payload)}}],resultId:${id}})})`);}
async function settled(label,predicate=()=>true){const until=Date.now()+60000;let last,logged=0;while(Date.now()<until){last=await invoke('snapshot');if(Date.now()-logged>1000){history.push({phase:label,...summary(last)});logged=Date.now();}if(last.ready&&!last.busy&&last.revision===last.renderedRevision&&predicate(last))return last;await pause(100);}throw Error(`Native state timeout: ${label}: ${JSON.stringify(summary(last))}`);}
async function waitForLabel(expected) {
 const end=Date.now()+3000;
 do {
  if(await evaluate('document.querySelector(".measurements p")?.textContent.trim()')===expected)return;
  await pause(25);
 } while(Date.now()<end);
 throw Error(`Measurement label did not display "${expected}"`);
}
const measurementStates=[];
async function verifyPendingMeasurement(label,state) {
 const end=Date.now()+3000;
 let ui;
 do {
  ui=await evaluate('({busy:!!document.querySelector(".status .busy"),text:document.querySelector(".measurements p")?.textContent.trim()})');
  if(ui.busy)break;
  await pause(25);
 } while(Date.now()<end);
 measurementStates.push({label,...summary(state),visible:ui});
 assert(state.busy&&state.revision!==state.renderedRevision,`${label} did not enter a pending revision`);
 assert(ui.busy,`${label} did not expose a pending render in the UI`);
 assert(state.metrics==='Updating comparison...'&&ui.text===state.metrics,`${label} exposed a stale measurement: native "${state.metrics}", visible "${ui.text}"`);
}
async function verifyUnavailableMeasurement(label,state) {
 await waitForLabel('Comparison measurements unavailable.');
 measurementStates.push({label,...summary(state),visible:state.metrics});
 assert(state.metrics==='Comparison measurements unavailable.'&&!state.selectionSummary.available,`${label} exposed numeric measurements`);
}
function verifyWindow(state,first,last){assert(state.sourceFrames===expectedFrames&&state.sampleRate===expectedRate,'Full-source metadata changed or was truncated');assert(Math.abs(state.duration-expectedFrames/expectedRate)<1e-9,'Duration does not describe the whole source');assert(state.streamedSource===true,'Long source did not enter bounded streaming');assert(!state.playing&&!state.monitoring&&!state.recording,'Hardware-free test unexpectedly activated transport/input');const wanted=Math.floor(first*expectedFrames);assert(Math.abs(state.inspectionOffset-wanted)<=1,'Inspection offset is not an absolute source frame');assert(Math.abs(state.position-state.inspectionOffset/expectedFrames)<=1/expectedFrames,'Playhead mapping used cached-window duration');assert(state.inspectionEnd>state.inspectionOffset&&state.inspectionEnd<=expectedFrames,'Invalid absolute inspection range');assert(state.inspectionEnd-state.inspectionOffset<=Math.min(10*expectedRate,1048576)+(state.latency??0),'Inspection cache exceeded its declared memory bound');assert(state.dryPeaks.length>0&&state.wetPeaks.length>0&&state.drySpectrum.length>0&&state.wetSpectrum.length>0,'Measured traces are missing');const interval=/Measured interval ([\d.]+) - ([\d.]+) s/.exec(state.metrics);assert(interval,'Actual measured analysis interval is absent');assert(Math.abs(Number(interval[1])-wanted/expectedRate)<=.0011,'Analysis start lost the absolute source offset');const measuredEnd=Math.min(Math.floor(last*expectedFrames),expectedFrames-(state.latency??0));assert(Math.abs(Number(interval[2])-measuredEnd/expectedRate)<=.0011,'Analysis end does not match the selected full-source interval');assert(state.metrics.includes('exact history from frame zero'),'Analysis does not disclose processing-history policy');}
await mkdir(output,{recursive:true});
try{
 let target;const discoveryEnd=Date.now()+15000;while(Date.now()<discoveryEnd&&!target){try{const targets=await(await fetch(`http://127.0.0.1:${port}/json/list`)).json();target=targets.find(value=>value.type==='page'&&value.url.startsWith('https://juce.backend/'));}catch{}if(!target)await pause(100);}assert(target,'No actual embedded ToneScope page on the requested test port');
 socket=new WebSocket(target.webSocketDebuggerUrl);await new Promise((resolve,reject)=>{socket.onopen=resolve;socket.onerror=reject;});socket.onmessage=event=>{const message=JSON.parse(event.data);const request=pending.get(message.id);if(!request)return;pending.delete(message.id);message.error?request.reject(Error(JSON.stringify(message.error))):request.resolve(message.result);};await call('Runtime.enable');const bridgeEnd=Date.now()+15000;let bridgeReady=false;while(Date.now()<bridgeEnd&&!bridgeReady){try{bridgeReady=await evaluate('Boolean(window.__JUCE__?.backend)');}catch{}if(!bridgeReady)await pause(100);}assert(bridgeReady,'Embedded page did not initialize its native bridge');
 let initial=await settled('initial full selection');verifyWindow(initial,0,1);assert(initial.duration>120,'Fixture did not cross the former duration cap');
 const initialMatching=initial.matching;
 if(!initialMatching){
  const matching=await invoke('match',{value:true});
  initial=await settled('enable matching',s=>s.matching&&s.revision>=matching.revision);
 }
 await waitForLabel(initial.metrics);
 // Inspect the last 0.5%, entirely beyond 120 seconds in the 121-second fixture.
 const from=.995,to=1;const selected=await invoke('selection',{from,to});assert(!selected.ready||selected.renderedRevision!==selected.revision,'Selection change exposed stale measurements as current');
 await verifyPendingMeasurement('selection',selected);
 const late=await settled('late source selection',s=>Math.abs(s.inspectionOffset-Math.floor(from*expectedFrames))<=1);verifyWindow(late,from,to);assert(late.inspectionOffset/expectedRate>120,'Late window did not exercise samples beyond the old cap');
 await waitForLabel(late.metrics);
 const previous=late.controls.find(value=>value.key==='outputDb').value;const next=previous===-3?-2:-3;const changed=await invoke('parameter',{key:'outputDb',value:next});assert(changed.controls.find(value=>value.key==='outputDb').value===next,'Native settings change was not accepted');assert(!changed.ready||changed.renderedRevision!==changed.revision,'Settings change exposed stale analysis as current');
 await verifyPendingMeasurement('output gain',changed);
 const rerendered=await settled('late settings rerender',s=>s.revision>late.revision&&s.controls.find(value=>value.key==='outputDb').value===next);verifyWindow(rerendered,from,to);assert(rerendered.inspectionOffset===late.inspectionOffset&&rerendered.inspectionEnd===late.inspectionEnd,'Settings rerender moved the absolute inspection range');assert(JSON.stringify(rerendered.dryPeaks)===JSON.stringify(late.dryPeaks),'Output-only adjustment changed the dry source window');const beforePeak=Math.max(...late.wetPeaks),afterPeak=Math.max(...rerendered.wetPeaks);assert(beforePeak>0&&afterPeak>0&&Math.abs(20*Math.log10(afterPeak/beforePeak)-(next-previous))<.03,'Wet analysis did not reflect the actual output-gain change');
 const matchDb=text=>Number(/RMS match ([\d.+-]+) dB/.exec(text)?.[1]);
 assert(Math.abs(matchDb(rerendered.metrics)-matchDb(late.metrics)+(next-previous))<.02,'Settled match gain did not compensate the output edit');
 await waitForLabel(rerendered.metrics);

 if(silentPrefixFrames){
  const silent=await invoke('selection',{from:0,to:silentPrefixFrames/expectedFrames});
  const ineligible=await settled('silent selection',s=>s.revision>=silent.revision);
  assert(Math.abs(ineligible.selectionSummary.selectionSamples[1]-silentPrefixFrames)<=1,'Expected the silent prefix comparison');
  await verifyUnavailableMeasurement('ineligible',ineligible);
 }

 await invoke('selection',{from,to});
 const delayed=await invoke('stage',{index:2,value:true});
 await invoke('quality',{value:2});
 await settled('enable delayed overdrive',s=>s.revision>=delayed.revision&&s.latency===32);
 const tail=await invoke('selection',{from:(expectedFrames-16)/expectedFrames,to:1});
 const failureDeadline=Date.now()+10000;
 let failed;
 do {
  failed=await invoke('snapshot');
  if(failed.revision===tail.revision&&!failed.busy&&/Streamed inspection failed:.*latency tail/.test(failed.status))break;
  await pause(50);
 } while(Date.now()<failureDeadline);
 assert(failed.revision===tail.revision&&!failed.ready&&!failed.busy&&/Streamed inspection failed:.*latency tail/.test(failed.status),'Expected the delayed tail inspection to fail');
 await verifyUnavailableMeasurement('failed',failed);

 await invoke('parameter',{key:'outputDb',value:previous});
 await invoke('stage',{index:2,value:initial.stages[2]});
 await invoke('quality',{value:initial.oversampling});
 await invoke('match',{value:initialMatching});
 const restore=await invoke('selection',{from,to});
 const recovered=await settled('recover valid selection',s=>s.revision>=restore.revision&&s.selectionSummary.available);
 verifyWindow(recovered,from,to);
 assert(recovered.controls.find(value=>value.key==='outputDb').value===previous&&Math.max(...recovered.wetPeaks)===beforePeak,'Recovered comparison did not restore the original output level');
 await waitForLabel(recovered.metrics);
 const evidence={status:'passed',recordedAtUtc:new Date().toISOString(),port,target:target.url,scope:'Actual bundled WebView2/native bridge; --web-ui-test; no playback or audio hardware controls invoked.',initial:summary(initial),late:summary(late),rerendered:summary(rerendered),recovered:summary(recovered),measurementStates,assertions:{wholeSourceMetadata:true,boundedInspection:true,tailBeyond120Seconds:true,absoluteMapping:true,measuredAnalysisInterval:true,revisionGates:true,stableSettingsRerender:true,actualWetGain:true,measurementLabelFreshness:true},history};await writeFile(`${output}/probe.json`,JSON.stringify(evidence,null,2));console.log(JSON.stringify({status:evidence.status,port,sourceFrames:initial.sourceFrames,duration:initial.duration,initialInspectionFrames:initial.inspectionEnd-initial.inspectionOffset,lateInspectionOffset:late.inspectionOffset,lateInspectionEnd:late.inspectionEnd,assertions:evidence.assertions,evidenceFile:`${output}/probe.json`}));
}catch(error){await writeFile(`${output}/failure.json`,JSON.stringify({status:'failed',recordedAtUtc:new Date().toISOString(),message:error.stack??String(error),port,expectedFrames,expectedRate,measurementStates,history},null,2));throw error;}finally{if(socket?.readyState===WebSocket.OPEN){const closed=new Promise(resolve=>{socket.addEventListener("close",resolve,{once:true});setTimeout(resolve,500);});socket.close();await closed;}}
