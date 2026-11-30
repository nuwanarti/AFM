import { useId, useRef, useState } from 'react';
import type { Trace } from './types';
import { STAGES, decorateInteraction, latestInteraction, stageSamples, contactDomain, sampleStage, sequenceValue, sequencePanels, sequenceSegments } from './interactionData';
import type { PlotSample, StageId, SequenceKind } from './interactionData';
import './interaction.css';

/** Show a zoomed contact cycle and full recorded sequence with explicit contact-event markers. */
export function InteractionView({trace,examples={},technique,estimated=false,source}:{
  trace:Trace[]; examples?:Record<string,Trace>; technique:string; estimated?:boolean; source:string;
}) {
  const [selected,setSelected]=useState<StageId|null>(null);
  const [index,setIndex]=useState<number|null>(null);
  const [zoom,setZoom]=useState(true);
  const svg=useRef<SVGSVGElement>(null);
  const clipId='contact-'+useId().replace(/[^a-zA-Z0-9]/g,'');
  const samples=decorateInteraction(trace),cycle=latestInteraction(samples),observed=stageSamples(cycle);
  // Saved summary examples are a fallback only when no raw curve has been selected.
  if(!cycle.length) for(const reading of Object.values(examples)) {
    if(Number.isFinite(reading.force_nn)) {const state=sampleStage(reading);observed[state]={reading,state};}
  }
  const chosen=selected?observed[selected]:index!==null?samples[Math.min(index,samples.length-1)]:cycle.at(-1);
  const selectedStage=selected || chosen?.event || chosen?.state || 'approaching';
  const stage=STAGES.find(s=>s.id===selectedStage)!;
  const reading=chosen?.reading;
  const color=(id:StageId)=>STAGES.find(s=>s.id===id)!.color;
  const w=780,h=710,left=64,right=22,pw=w-left-right,detailTop=55,detailBottom=230;
  const [zLow,zHigh]=contactDomain(cycle,zoom);
  const forces=cycle.map(s=>s.reading.force_nn),f0=Math.min(-.1,...forces),f1=Math.max(.1,...forces);
  const fPad=Math.max(.15,(f1-f0)*.13),fLow=f0-fPad,fHigh=f1+fPad;
  const t0=samples[0]?.reading.time_s??0,t1=samples.at(-1)?.reading.time_s??1,span=Math.max(.001,t1-t0);
  const panels=sequencePanels(samples);
  /** Project recorded fine Z onto the selected contact-domain horizontal axis. */
  const dx=(z:number)=>left+(z-zLow)/(zHigh-zLow)*pw;
  /** Project normal force into the contact-detail panel, preserving negative tensile force. */
  const dy=(f:number)=>detailBottom-(f-fLow)/(fHigh-fLow)*(detailBottom-detailTop);
  /** Project an original timestamp onto the complete recent-sequence time axis. */
  const tx=(t:number)=>left+(t-t0)/span*pw;
  /** Scale each recorded channel independently while retaining one shared timestamp axis. */
  const ty=(v:number,kind:SequenceKind)=>{const p=panels.find(p=>p.kind===kind)!;return p.bottom-(v-p.low)/(p.high-p.low)*(p.bottom-p.top);};
  /** Draw an unmistakable diamond at a transition sample; its interval remains in raw data. */
  const diamond=(x:number,y:number)=>'M'+x+','+(y-5)+'L'+(x+5)+','+y+'L'+x+','+(y+5)+'L'+(x-5)+','+y+'Z';
  /** Export contact detail and all three aligned channels, event annotations and the color legend. */
  const download=()=>{
    if(!svg.current)return;
    const blob=new Blob([new XMLSerializer().serializeToString(svg.current)],{type:'image/svg+xml'});
    const url=URL.createObjectURL(blob),link=document.createElement('a');
    link.href=url;link.download=technique.toLowerCase().replace(/[^a-z0-9]+/g,'-')+'-contact-stages.svg';
    link.click();URL.revokeObjectURL(url);
  };
  /** Select the nearest recorded point in the detail plot or full time overview. */
  const inspect=(event:React.MouseEvent<SVGSVGElement>)=>{
    if(!samples.length)return;
    const box=event.currentTarget.getBoundingClientRect(),sx=(event.clientX-box.left)/box.width*w,sy=(event.clientY-box.top)/box.height*h;
    let nearest:PlotSample|undefined,best=Infinity;
    for(const sample of sy<280?cycle:samples) {
      const x=sy<280?dx(sample.reading.z_nm):tx(sample.reading.time_s);
      const kind:SequenceKind=sy>=540?'thermal':sy>=440?'z':'force';
      const value=sequenceValue(sample.reading,kind);
      if(sy>=280 && value===null)continue;
      const y=sy<280?dy(sample.reading.force_nn):ty(value!,kind);
      const distance=(x-sx)**2+(y-sy)**2;
      if(distance<best){best=distance;nearest=sample;}
    }
    if(nearest){setSelected(null);setIndex(samples.indexOf(nearest));}
  };
  const attached=!!reading?.contact,adhesive=selectedStage==='adhesive',tipY=attached?92:selectedStage==='fully_retracted'?48:68;
  const callouts=(['snap_in','touching','adhesive','pull_off'] as StageId[]).filter(id=>observed[id]);
  return <section className="card interaction-card">
    <div className="panel-heading"><h2>Contact & retraction</h2><span className="tiny-tag">{technique}</span><button className="text-button" disabled={!samples.length} onClick={download}>Save plot</button></div>
    <div className="interaction-content"><div className="phase-inspector">
      <div className="phase-buttons">{STAGES.map(s=><button key={s.id} aria-pressed={selectedStage===s.id} className={!observed[s.id]?'unobserved':''}
        style={{borderColor:s.color,color:selectedStage===s.id?'white':s.color,background:selectedStage===s.id?s.color:'white'}}
        title={observed[s.id]?s.description:'Not observed or resolved in this interaction'}
        onClick={()=>{setSelected(s.id);setIndex(null);if(['snap_in','adhesive','pull_off'].includes(s.id))setZoom(true);}}>
        <i style={{background:s.color}}/>{s.name}{!observed[s.id]&&<small>—</small>}</button>)}</div>
      <svg className="contact-schematic" viewBox="0 0 260 142" role="img" aria-label={(reading?stage.name:'Unobserved '+stage.name)+': qualitative tip and sample diagram'}>
        <rect x="12" y="116" width="236" height="17" fill="#e3dfbf"/><path d="M12 116H248" stroke="#777b62" strokeWidth="2"/>
        <rect x="21" y="23" width="18" height="31" rx="3" fill="#83918a"/>
        <path d={'M37 39 Q123 '+(attached?(adhesive?26:54):39)+' 193 '+(tipY-22)} fill="none" stroke={stage.color} strokeWidth="8"/>
        <path d={'M181 '+(tipY-21)+'L205 '+(tipY-21)+'L193 '+(tipY+24)+'Z'} fill="#617c82"/>
        {!attached&&<path d={'M218 '+(tipY+25)+'V112M214 '+(tipY+25)+'H222M214 112H222'} stroke="#a7b1a4" strokeDasharray="3 2"/>}
        {adhesive&&attached&&<path d="M187 115Q193 98 199 115" fill="none" stroke={stage.color} strokeWidth="3"/>}
        <text x="20" y="101" fontSize="10" fill="#68745f">SAMPLE</text>
      </svg>
      <div className="phase-description"><strong style={{color:stage.color}}>{samples.length||selected?stage.name:'Awaiting an interaction'}</strong>
        <p>{reading?stage.description:selected?'Not observed or resolved in this interaction. The diagram is illustrative; no measurement is invented.':'Run a scan or select a saved pixel to inspect contact stages.'}</p>
        <small>Qualitative diagram · {estimated?'detector-based contact estimate':'simulation contact state'}</small>
      </div>
      {reading&&<div className="phase-values"><span>F <b>{reading.force_nn.toFixed(3)} nN</b></span><span>Z <b>{reading.z_nm.toFixed(2)} nm</b></span><span>T <b>{sequenceValue(reading,'thermal')?.toFixed(3)??'—'} °C</b></span></div>}
      {chosen?.event&&chosen.previous&&<p className="event-bracket">Transition bracket: {chosen.previous.z_nm.toFixed(2)} to {chosen.reading.z_nm.toFixed(2)} nm. The diamond marks the first sample after the transition.</p>}
      <div className="stage-key-values">{callouts.map(id=><div key={id} style={{borderColor:color(id)}}><span style={{color:color(id)}}>{STAGES.find(s=>s.id===id)!.name}</span><strong>{observed[id]!.previous ? observed[id]!.previous!.z_nm.toFixed(1)+' → '+observed[id]!.reading.z_nm.toFixed(1)+' nm' : observed[id]!.reading.force_nn.toFixed(2)+' nN'}</strong></div>)}</div>
    </div><div className="phase-timeline">
      <div className="contact-plot-toolbar"><div><strong>Contact stages</strong><small>{source}</small></div><div className="segmented"><button className={zoom?'selected':''} onClick={()=>setZoom(true)}>Contact detail</button><button className={!zoom?'selected':''} onClick={()=>setZoom(false)}>Whole interaction</button></div></div>
      <svg ref={svg} xmlns="http://www.w3.org/2000/svg" viewBox={'0 0 '+w+' '+h} role="img" aria-label={technique+': snap-in, contact, adhesion and pull-off plots'} onClick={inspect}>
        <title>{technique}: recorded contact stages</title>
        <desc>Contact detail uses a zoomed fine-Z axis. The force, fine Z and probe thermal response share original timestamps and aligned event markers. Diamonds identify contact transitions bracketed by samples.</desc>
        <defs><clipPath id={clipId}><rect x={left} y={detailTop} width={pw} height={detailBottom-detailTop}/></clipPath></defs>
        <rect width={w} height={h} fill="#fffef9"/>
        <text x={left} y="17" fontSize="12" fill="#334155" fontWeight="600">{zoom?'CONTACT DETAIL':'WHOLE INTERACTION'} · FORCE VS FINE Z</text>
        {[0,.25,.5,.75,1].map(frac=>{const f=fLow+frac*(fHigh-fLow),z=zLow+frac*(zHigh-zLow);return <g key={frac}>
          <line x1={left} x2={w-right} y1={dy(f)} y2={dy(f)} stroke="#e2e8f0"/><text x={left-9} y={dy(f)+4} textAnchor="end" fontSize="11" fill="#526276">{f.toFixed(2)}</text>
          <text x={dx(z)} y={detailBottom+17} textAnchor="middle" fontSize="11" fill="#526276">{z.toFixed(1)}</text>
        </g>;})}
        <text x={left+pw/2} y="268" textAnchor="middle" fontSize="11" fill="#526276">Fine Z advance (nm) · recorded coordinates</text>
        <text transform="translate(15 145) rotate(-90)" textAnchor="middle" fontSize="11" fill="#526276">Normal force (nN)</text>
        <line x1={left} x2={w-right} y1={dy(0)} y2={dy(0)} stroke="#94a3b8" strokeDasharray="4 4"/>
        <g clipPath={'url(#'+clipId+')'}>
          {cycle.slice(1).map((s,i)=><line key={i} x1={dx(cycle[i].reading.z_nm)} x2={dx(s.reading.z_nm)} y1={dy(cycle[i].reading.force_nn)} y2={dy(s.reading.force_nn)} stroke={color(s.event||s.state)} strokeWidth={s.reading.phase==='retract'?2.4:3.6} strokeDasharray={s.reading.phase==='retract'?'6 3':undefined}/>)}
          {cycle.filter(s=>s.event).map((s,i)=><path key={i} d={diamond(dx(s.reading.z_nm),dy(s.reading.force_nn))} fill={color(s.event!)} stroke="white" strokeWidth="1.3"/>)}
        </g>
        {(cycle.length?callouts:[]).map(id=>{
          const s=observed[id]!,cx=dx(s.reading.z_nm),cy=dy(s.reading.force_nn),event=id==='snap_in'||id==='pull_off';
          const label=STAGES.find(stage=>stage.id===id)!.name;
          const lx=id==='snap_in'?left+10:id==='pull_off'?left+150:Math.min(w-110,Math.max(left+10,cx+14));
          const ly=event?35:id==='touching'?Math.max(detailTop+13,cy+13):Math.min(detailBottom-9,cy-14);
          if(cx<left||cx>w-right)return null;
          return <g key={id}><line x1={lx+27} y1={ly+4} x2={cx} y2={cy} stroke={color(id)} strokeWidth="1.2"/>
            <rect x={lx-5} y={ly-13} width={id==='adhesive'?80:72} height="21" rx="4" fill="white" stroke={color(id)} strokeWidth="1.5"/>
            <text x={lx+3} y={ly+1} fontSize="12" fill={color(id)} fontWeight="600">{label}</text>
            <circle cx={cx} cy={cy} r="3.5" fill={color(id)} stroke="white" strokeWidth="1"/>
          </g>;
        })}
        {STAGES.map((s,i)=><g key={s.id}><line x1={left+(i%4)*174} x2={left+(i%4)*174+14} y1={290+Math.floor(i/4)*20} y2={290+Math.floor(i/4)*20} stroke={s.color} strokeWidth="3"/><text x={left+(i%4)*174+20} y={294+Math.floor(i/4)*20} fontSize="11" fill={s.color} fontWeight="500">{s.name}</text></g>)}
        <text x={left} y="339" fontSize="12" fill="#334155" fontWeight="600">FULL RECORDED SEQUENCE · ORIGINAL TIME AXIS</text>
        {[0,.25,.5,.75,1].map(frac=><g key={frac}>{panels.map(p=><line key={p.kind} x1={left+frac*pw} x2={left+frac*pw} y1={p.top} y2={p.bottom} stroke="#f1f5f9"/>)}</g>)}
        {panels.map(p=><g key={p.kind} role="group" aria-label={p.label}>
          {p.available && [0,.5,1].map(frac=>{const v=p.low+frac*(p.high-p.low),y=ty(v,p.kind);return <g key={frac}><line x1={left} x2={w-right} y1={y} y2={y} stroke="#e2e8f0"/><text x={left-9} y={y+3} textAnchor="end" fontSize="10" fill="#526276">{v.toFixed(p.digits)}</text></g>;})}
          <text x={left} y={p.top-8} fontSize="10" fill="#526276">{p.label}</text>
          {sequenceSegments(samples,p.kind).map(({from,to},i)=><line key={i} x1={tx(from.reading.time_s)} x2={tx(to.reading.time_s)} y1={ty(sequenceValue(from.reading,p.kind)!,p.kind)} y2={ty(sequenceValue(to.reading,p.kind)!,p.kind)} stroke={color(to.event||to.state)} strokeWidth="2.2"/>)}
          {samples.filter(s=>sequenceValue(s.reading,p.kind)!==null).map((s,i)=><circle key={i} cx={tx(s.reading.time_s)} cy={ty(sequenceValue(s.reading,p.kind)!,p.kind)} r="1" fill={color(s.event||s.state)}/>)}
          {!p.available&&<g><rect x={left} y={p.top} width={pw} height={p.bottom-p.top} fill="#f1f5f9"/><text x={left+pw/2} y={(p.top+p.bottom)/2+4} textAnchor="middle" fontSize="12" fill="#64748b">{p.kind==='thermal'?'No probe temperature recorded':'No recorded samples'}</text></g>}
        </g>)}
        {samples.filter(s=>s.event).map((s,i)=><g key={i}><line x1={tx(s.reading.time_s)} x2={tx(s.reading.time_s)} y1="357" y2="622" stroke={color(s.event!)} strokeWidth="1" strokeDasharray="3 3"/>{panels.map(p=>{const value=sequenceValue(s.reading,p.kind);return value===null?null:<path key={p.kind} d={diamond(tx(s.reading.time_s),ty(value,p.kind))} fill={color(s.event!)} stroke="white"/>;})}</g>)}
        {[0,.25,.5,.75,1].map(frac=><text key={frac} x={left+frac*pw} y="641" textAnchor="middle" fontSize="11" fill="#526276">{(frac*span).toFixed(3)}</text>)}
        <text x={left+pw/2} y="662" textAnchor="middle" fontSize="11" fill="#526276">Elapsed sequence time (s) · shared by all three channels</text>
        {reading&&reading.time_s>=t0&&reading.time_s<=t1&&<g><line x1={tx(reading.time_s)} x2={tx(reading.time_s)} y1="355" y2="622" stroke={stage.color} strokeDasharray="5 3"/>{panels.map(p=>{const value=sequenceValue(reading,p.kind);return value===null?null:<circle key={p.kind} cx={tx(reading.time_s)} cy={ty(value,p.kind)} r="4.5" fill={stage.color} stroke="white"/>;})}</g>}
        {!samples.length&&<text x={w/2} y="137" textAnchor="middle" fontSize="14" fill="#64748b">No acquired interaction yet</text>}
        <text x={left} y="689" fontSize="10" fill="#64748b">Diamonds = contact transitions between samples · dashed detail curve = withdrawal</text>
      </svg>
      <p className="phase-note">The top plot focuses the latest contact interaction; the three lower plots retain the full available sequence on one time axis. Probe temperature is the sensor temperature; missing thermal samples remain gaps. Snap-in and pull-off are transition events, not long holds. {estimated?'Contact onset/release are detector-threshold estimates; a mechanical snap-in is not independently established.':'Contact transitions come from the simulation attachment flags.'} A stage marked — was not observed or resolved. With zero adhesion or coarse sampling, a tensile branch may be absent.</p>
      <button className="text-button" onClick={()=>{setSelected(null);setIndex(null);}}>Follow latest sample</button>
    </div></div>
  </section>;
}
