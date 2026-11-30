import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {readFile,writeFile} from 'node:fs/promises';
import {join,resolve} from 'node:path';

export async function checkUsabilityPreflight({evaluate,invoke,waitFor,clickText}){
  const bundle=process.env.TONESCOPE_STUDY_BUNDLE;
  const pid=Number(process.env.TONESCOPE_STUDY_PID);
  assert.ok(Number.isInteger(pid)&&pid>0,'Expected owned native desktop process ID');
  const privateDir=join(bundle,'private-review');
  const {keys,rate_hz:rate}=JSON.parse(await readFile(join(privateDir,'scoring-key.json'),'utf8'));
  const select=async(view)=>evaluate(`(()=>{
    const input=document.querySelector('[aria-label="Workspace view"]');
    input.value=${JSON.stringify(view)};
    input.dispatchEvent(new Event('change',{bubbles:true}));
  })()`);
  const records={};
  for(const [id,key] of Object.entries(keys)){
    const opening=invoke('open');
    opening.catch(()=>{});
    execFileSync('powershell.exe',[
      '-NoProfile','-ExecutionPolicy','Bypass','-File',resolve('tests/ui/file-dialog-uia.ps1'),
      '-ProcessId',String(pid),'-Title','Open ToneScope session','-Path',join(bundle,'trials',id+'.json'),
      '-TimeoutSeconds','8'
    ],{windowsHide:true,timeout:10000});
    await opening;
    const snapshot=await waitFor(state=>state.ready&&state.source===id+'.wav'&&state.assistant?.message?.startsWith('Optional assistant unavailable.'),
      'loaded study session with disabled assistant');
    assert.deepEqual(snapshot.selection,[0,1]);
    assert.equal(snapshot.sampleRate,rate);
    assert.equal(snapshot.band,0);
    assert.equal(snapshot.mode,2);
    assert.equal(snapshot.matching,false);
    assert.equal(snapshot.playing,false);
    const compressor=id.startsWith('C');
    assert.deepEqual(snapshot.stages,[compressor,!compressor,false]);
    const controls=Object.fromEntries(snapshot.controls.map(control=>[control.key,control.value]));
    const record={frames:snapshot.sourceFrames,controls,stages:snapshot.stages,arms:{}};
    if(compressor){
      for(const [name,value] of Object.entries(key.starting_parameters)){
        if(name!=='compressor')assert.equal(controls[name],value);
      }
      const [,loudFrom,loudTo]=key.quiet_loud_quiet_boundaries_frames;
      const trace=snapshot.gainReductionHistory.map((db,i)=>[snapshot.gainReductionSamples[i],db]);
      assert.ok(trace.length&&trace.every(([sample,db])=>Number.isFinite(sample)&&Number.isFinite(db)));
      const region=(from,to)=>trace.filter(([sample])=>sample>=from&&sample<to);
      const maximum=(points)=>Math.max(0,...points.map(([,db])=>db));
      const firstReduction=trace.find(([,db])=>db>=1)?.[0];
      const peakLoud=maximum(region(loudFrom,loudTo));
      const releaseTail=maximum(region(loudTo,loudTo+rate/5));
      const lastQuiet=maximum(region(snapshot.sourceFrames-rate/5,snapshot.sourceFrames));
      assert.ok(firstReduction>loudFrom&&firstReduction<loudTo&&peakLoud>3&&releaseTail>1&&releaseTail<peakLoud&&lastQuiet<1,
        'Expected delayed meaningful reduction during loud phrase and recovery after it');
      record.compressor={firstReductionAbove1DbFrame:firstReduction,peakLoudDb:peakLoud,releaseTailDb:releaseTail,lastQuietDb:lastQuiet,trace};
    }else{
      assert.equal(controls.midDb,0);
      assert.equal(snapshot.sourceFrames,8*rate);
    }
    for(const view of ['microscope','comparator']){
      await select(view);
      const assistantTab=await evaluate(`[...document.querySelectorAll('[role="tab"]')].some(node=>node.textContent.trim()==='Assistant')`);
      assert.equal(assistantTab,view==='microscope');
      if(assistantTab){
        await clickText('Assistant','tab');
        assert.ok(await evaluate(`!document.getElementById('assistant-prompt')&&document.querySelector('.assistant')?.textContent.includes('SERVICE UNAVAILABLE')`));
        await clickText('Signal chain','tab');
      }
      // Exercise the native command even when the UI has no prompt.
      const rejected=await invoke('assistant.ask',{prompt:'Make this passage louder'});
      assert.equal(rejected.assistant?.status,'unavailable');
      assert.equal(rejected.assistant.proposal,undefined);
      assert.equal(rejected.revision,snapshot.revision);
      record.arms[view]={promptAvailable:false,nativeRequestRejected:true};
    }
    records[id]=record;
  }
  await select('microscope');
  await writeFile(join(privateDir,'desktop-probe.json'),JSON.stringify({classification:'Hardware-free software evidence',records},null,2)+'\n');
  return {loaded:Object.keys(records),assistantUnavailableInBothArms:true};
}
