import type { Trace } from './types';

export type StageId = 'approaching'|'snap_in'|'touching'|'retracting'|'adhesive'|'pull_off'|'fully_retracted'|'contact_lost';
export type PlotSample = {reading:Trace; state:StageId; event?:'snap_in'|'pull_off'; previous?:Trace};
export const STAGES:{id:StageId; name:string; color:string; description:string}[] = [
  {id:'approaching',name:'Approach',color:'#64748b',description:'The tip and sample approach. Attractive force can appear before contact.'},
  {id:'snap_in',name:'Snap-in',color:'#7c3aed',description:'Contact begins between the last detached and first attached sample. The exact transition lies within that sampling interval.'},
  {id:'touching',name:'Contact',color:'#15803d',description:'The tip is in compressive contact. Positive normal force bends the cantilever.'},
  {id:'retracting',name:'Retraction',color:'#b45309',description:'Z withdraws and unloads the cantilever. Dashed lines identify withdrawal.'},
  {id:'adhesive',name:'Adhesion',color:'#db2777',description:'The tip remains attached under tensile, negative force. During withdrawal this delays detachment.'},
  {id:'pull_off',name:'Pull-off',color:'#dc2626',description:'Contact ends during withdrawal. The release is bracketed by the last attached and first detached sample.'},
  {id:'fully_retracted',name:'Fully retracted',color:'#0284c7',description:'Declared clearance has been reached with no contact indicated.'},
  {id:'contact_lost',name:'Contact lost',color:'#7c2d12',description:'A measurement no longer indicates contact. Reconstructed height is unavailable here.'},
];

/** Classify the sampled force/contact state, preserving explicit recorded clearance labels. */
export function sampleStage(reading:Trace):StageId {
  if(reading.contact) return reading.force_nn<0?'adhesive':reading.phase==='retract'?'retracting':'touching';
  if(reading.interaction_state==='fully_retracted') return 'fully_retracted';
  if(reading.interaction_state==='contact_lost') return 'contact_lost';
  return reading.phase==='retract'?'retracting':'approaching';
}

/** Derive event brackets from consecutive contact flags without modifying raw measurements.
 * A negative force alone never establishes contact. A trace starting in contact
 * does not establish snap-in. Lateral contact loss is not an adhesive pull-off.
 */
export function decorateInteraction(trace:Trace[]):PlotSample[] {
  const result:PlotSample[]=[];
  let previous:Trace|undefined;
  for(const reading of trace) {
    if(reading.phase==='contact reference' || !Number.isFinite(reading.time_s) || !Number.isFinite(reading.z_nm) || !Number.isFinite(reading.force_nn)) {
      previous=undefined; continue;
    }
    const ordered=previous && reading.time_s>=previous.time_s;
    let event:PlotSample['event'];
    if(ordered && previous!.contact===false && reading.contact===true && ['approach','feedback'].includes(reading.phase)) event='snap_in';
    if(ordered && previous!.contact===true && reading.contact===false && reading.phase==='retract') event='pull_off';
    result.push({reading,state:sampleStage(reading),event,previous:event?previous:undefined});
    previous=reading;
  }
  return result;
}

/** Focus the latest contact cycle, preserving its approach, event brackets and final clearance. */
export function latestInteraction(samples:PlotSample[]):PlotSample[] {
  let snap=-1;
  for(let i=samples.length-1;i>=0;i--) if(samples[i].event==='snap_in'){snap=i;break;}
  if(snap<0) return samples;
  let start=0,end=samples.length;
  for(let i=snap-1;i>=0;i--) if(samples[i].state==='fully_retracted'){start=i;break;}
  let released=false;
  for(let i=snap+1;i<samples.length;i++) {
    if(samples[i].event==='pull_off') released=true;
    if(released && samples[i].state==='fully_retracted'){end=i+1;break;}
  }
  return samples.slice(start,end);
}

/** Choose actual representative samples, including the deepest tensile withdrawal value. */
export function stageSamples(samples:PlotSample[]):Partial<Record<StageId,PlotSample>> {
  const result:Partial<Record<StageId,PlotSample>>={};
  for(const sample of samples) {
    const old=result[sample.state],force=sample.reading.force_nn;
    if(!old || sample.state==='touching' && force>old.reading.force_nn
       || sample.state==='adhesive' && force<old.reading.force_nn) result[sample.state]=sample;
    if(sample.event) result[sample.event]=sample;
  }
  return result;
}

/** Zoom around observed contact and neighboring event samples, not around the long clearance path. */
export function contactDomain(samples:PlotSample[],zoom:boolean):[number,number] {
  const contact=samples.filter(s=>s.reading.contact || s.event);
  const focused=zoom && contact.length?contact:samples;
  const values=focused.flatMap(s=>s.event && s.previous?[s.previous.z_nm,s.reading.z_nm]:[s.reading.z_nm]);
  if(!values.length) return [-5,20];
  const low=Math.min(...values),high=Math.max(...values),pad=Math.max(zoom?2:5,(high-low)*.12);
  return [low-pad,high+pad];
}


export type SequenceKind = 'force'|'z'|'thermal';
export type SequencePanel = {kind:SequenceKind;label:string;top:number;bottom:number;low:number;high:number;digits:number;available:boolean};

/** Read a recorded sequence channel; absent/non-finite thermal data stay unavailable, never zero. */
export function sequenceValue(reading:Trace,kind:SequenceKind):number|null {
  const value=reading[kind==='force'?'force_nn':kind==='z'?'z_nm':'probe_temperature_c'];
  return typeof value==='number' && Number.isFinite(value)?value:null;
}

/** Define aligned force, fine-Z and probe-temperature panels with readable independent scales. */
export function sequencePanels(samples:PlotSample[]):SequencePanel[] {
  return (['force','z','thermal'] as const).map(kind=>{
    const values=samples.map(s=>sequenceValue(s.reading,kind)).filter((v):v is number=>v!==null);
    let low=values.length?Math.min(...values):0,high=values.length?Math.max(...values):1;
    if(kind==='force'){low=Math.min(-.1,low);high=Math.max(.1,high);}
    if(kind==='z'){low=Math.min(0,low);high=Math.max(1,high);}
    if(kind==='thermal' && values.length){const padding=Math.max(.01,(high-low)*.1);low-=padding;high+=padding;}
    return {kind,label:kind==='force'?'NORMAL FORCE (nN)':kind==='z'?'FINE Z (nm)':'PROBE THERMAL RESPONSE (°C)',
      top:kind==='force'?358:kind==='z'?459:555,bottom:kind==='force'?423:kind==='z'?519:620,
      low,high,digits:kind==='z'?1:kind==='thermal' && high-low<.04?3:2,available:values.length>0};
  });
}

/** Connect only consecutive, timestamp-ordered samples with both channel values available. */
export function sequenceSegments(samples:PlotSample[],kind:SequenceKind):{from:PlotSample;to:PlotSample}[] {
  const segments:{from:PlotSample;to:PlotSample}[]=[];
  for(let i=1;i<samples.length;i++) {
    const from=samples[i-1],to=samples[i];
    if(to.reading.time_s>=from.reading.time_s && sequenceValue(from.reading,kind)!==null && sequenceValue(to.reading,kind)!==null) segments.push({from,to});
  }
  return segments;
}
