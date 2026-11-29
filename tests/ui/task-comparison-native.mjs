import assert from 'node:assert/strict';

// Actual embedded controls and native measurements. This fixture measures no
// human behavior, listening preference, or physical audio output.
export async function checkTaskComparison({call,evaluate,invoke,waitFor,settled}){
  const select=async(label,value)=>{
    await evaluate(`(()=>{
      const element=document.querySelector(${JSON.stringify(`select[aria-label="${label}"]`)});
      if(!element || !Array.from(element.options).some(option=>option.value===${JSON.stringify(value)})) throw Error('Missing view choice');
      element.value=${JSON.stringify(value)};
      element.dispatchEvent(new Event('change',{bubbles:true}));
    })()`);
  };
  const edit=async(key,value)=>{
    await evaluate(`(()=>{
      const element=document.getElementById(${JSON.stringify(key)});
      element.focus();
      element.select();
    })()`);
    await call('Input.insertText',{text:String(value)});
    await call('Input.dispatchKeyEvent',{type:'keyDown',key:'Enter',code:'Enter',windowsVirtualKeyCode:13});
    await call('Input.dispatchKeyEvent',{type:'keyUp',key:'Enter',code:'Enter',windowsVirtualKeyCode:13});
    return waitFor(state=>state.ready&&state.controls.some(control=>control.key===key&&control.value===value),`rendered ${key}=${value}`);
  };
  const trace=()=>evaluate(`document.querySelector('.wet-spectrum')?.getAttribute('d')`);
  const click=label=>evaluate(`document.querySelector(${JSON.stringify(`button[aria-label="${label}"]`)}).click()`);
  const waitForTrace=async(matches=()=>true)=>{
    const end=Date.now()+5000;
    while(Date.now()<end){
      const current=await trace();
      if(current && current.length>100 && matches(current))return current;
      await new Promise(resolve=>setTimeout(resolve,100));
    }
    throw Error('Expected a populated, updated trace');
  };

  await invoke('stage',{index:0,value:true});
  await invoke('stage',{index:1,value:true});
  await invoke('parameter',{key:'thresholdDb',value:-50});
  await invoke('selection',{from:0,to:1});
  const start=await settled();
  const results={};
  for(const view of ['microscope','comparator']){
    // Commit any pending numeric blur before isolating the view transition.
    await evaluate('document.activeElement?.blur()');
    const previous=await settled();
    await select('Workspace view',view);
    const full=view==='microscope';
    const dom=await evaluate(`({
      waveform:!!document.querySelector('.waveform'),
      comparisonCurve:!!document.querySelector('.dry-spectrum'),
      analysisChoice:!!document.querySelector('[aria-label="Analysis view"]'),
      passages:!!document.querySelector('.passage-compare'),
      summary:!!document.querySelector('.selection-summary'),
      assistant:!![...document.querySelectorAll('[role="tab"]')].find(e=>e.textContent.trim()==='Assistant'),
      transport:!!document.querySelector('[aria-label="Playback position"]') && !!document.querySelector('[aria-label="Audition source"]')
    })`);
    assert.deepEqual(dom,{waveform:full,comparisonCurve:full,analysisChoice:full,passages:full,summary:full,assistant:full,transport:true});
    const before=await settled();
    assert.equal(before.revision,previous.revision,`Switching to ${view} altered the native revision`);
    assert.deepEqual(before.selection,start.selection);
    assert.deepEqual(before.controls,start.controls);
    await click('Play');
    await waitFor(state=>state.playing,'play command');
    await click('Rewind to selection');
    await waitFor(state=>!state.playing&&state.position===state.selection[0],'rewind command');
    await select('Audition source','1');
    await waitFor(state=>state.ready&&state.mode===1,'dry audition');
    await select('Audition source','2');
    await waitFor(state=>state.ready&&state.mode===2,'processed audition');
    const original=before.controls.find(control=>control.key==='midDb').value;
    const initialTrace=await waitForTrace();
    const edited=await edit('midDb',-8);
    assert.notDeepEqual(edited.wetSpectrum,before.wetSpectrum,'EQ did not change the processed spectrum');
    await waitForTrace(current=>current!==initialTrace);
    const restored=await edit('midDb',original);
    await waitForTrace(current=>current===initialTrace);
    assert.deepEqual(restored.controls,before.controls);
    assert.ok(restored.gainReductionHistory.some(value=>value>0),'Fixture must exercise real gain reduction');
    const noReduction=await edit('thresholdDb',0);
    assert.ok(noReduction.gainReductionHistory.every(value=>value===0));
    const compressorRestored=await edit('thresholdDb',-50);
    assert.deepEqual(compressorRestored.controls,before.controls);
    await waitForTrace(current=>current===initialTrace);
    if(full){
      await select('Analysis view','reduction');
      await waitForTrace(current=>current!==initialTrace);
      assert.ok(await evaluate(`!!document.querySelector('[aria-label="Measured compressor gain reduction"]')`));
      await select('Analysis view','spectrum');
      await waitForTrace(current=>current===initialTrace);
    }
    results[view]={
      transport:true,dryProcessedAudition:true,compressorControls:true,gainReductionTraceVisible:full,
      spectrumBins:edited.wetSpectrum.length,
      maxEqBinChangeDb:Math.max(...edited.wetSpectrum.map((after,i)=>Math.abs(after-before.wetSpectrum[i]))),
      peakGainReductionDb:Math.max(...restored.gainReductionHistory),
      peakGainReductionAtZeroThresholdDb:Math.max(...noReduction.gainReductionHistory)
    };
  }
  await select('Workspace view','microscope');
  return results;
}
