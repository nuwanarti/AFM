import { useState } from 'react';
import { STAGES,decorateInteraction,latestInteraction,stageSamples,contactDomain } from '../interactionData';
import type { StageId,PlotSample } from '../interactionData';
import type { ManualRow } from './types';

/** Read a finite sensor field without converting an absent channel into a zero measurement. */
function value(row:PlotSample,key:string):number|null {
  const n=row.reading[key];return typeof n==='number'&&Number.isFinite(n)?n:null;
}
/** Build contiguous stage-colored paths, breaking at missing values and reversed timestamps. */
function paths(samples:PlotSample[],key:string,x:(s:PlotSample)=>number,y:(v:number)=>number) {
  const groups:{color:string;path:string;withdraw:boolean}[]=[];
  let last=-1;
  for(let i=1;i<samples.length;i++) {
    const a=value(samples[i-1],key),b=value(samples[i],key);
    if(a===null||b===null||samples[i].reading.time_s<samples[i-1].reading.time_s){last=-1;continue;}
    const color=STAGES.find(s=>s.id===(samples[i].event||samples[i].state))!.color;
    const current=groups.at(-1),withdraw=samples[i].reading.phase==='retract';
    if(last===i-1&&current?.color===color&&current.withdraw===withdraw)current.path+='L'+x(samples[i]).toFixed(2)+','+y(b).toFixed(2);
    else groups.push({color,withdraw,path:'M'+x(samples[i-1]).toFixed(2)+','+y(a).toFixed(2)+'L'+x(samples[i]).toFixed(2)+','+y(b).toFixed(2)});
    last=i;
  }
  return groups;
}
/** Plot manual total-Z interaction and time-aligned force, total Z and probe temperature. */
export function ManualPlots({trace,source}:{trace:ManualRow[];source:string}) {
  const [zoom,setZoom]=useState(true),[selected,setSelected]=useState<number|null>(null);
  const samples=decorateInteraction(trace),cycle=latestInteraction(samples),observed=stageSamples(cycle);
  const transformed=cycle.map(s=>({...s,reading:{...s.reading,z_nm:Number(s.reading.total_z_nm)},previous:s.previous?{...s.previous,z_nm:Number(s.previous.total_z_nm)}:undefined}));
  const [zl,zh]=contactDomain(transformed,zoom);
  const force=cycle.map(s=>s.reading.force_nn),low=Math.min(-.1,...force),high=Math.max(.1,...force),pad=Math.max(.15,(high-low)*.12);
  const left=62,right=800,width=right-left;
  /** Project the combined Z displacement onto the force-curve horizontal axis. */
  const dx=(s:PlotSample)=>left+(Number(s.reading.total_z_nm)-zl)/(zh-zl)*width;
  /** Scale positive and tensile force in the contact-detail panel. */
  const dy=(f:number)=>196-(f-low+pad)/(high-low+2*pad)*148;
  const t0=samples[0]?.reading.time_s??0,span=Math.max(.001,(samples.at(-1)?.reading.time_s??1)-t0);
  /** Place every sensor channel on the same original sample-time axis. */
  const tx=(s:PlotSample)=>left+(s.reading.time_s-t0)/span*width;
  const channels=[{key:'force_nn',label:'Normal force (nN)'},{key:'total_z_nm',label:'Total Z advance (nm)'},{key:'probe_temperature_c',label:'Probe thermal response (°C)'}];
  const focus=selected===null?undefined:samples.reduce<PlotSample|undefined>((best,s)=>!best||Math.abs(s.reading.time_s-selected)<Math.abs(best.reading.time_s-selected)?s:best,undefined);
  const highlights=(['snap_in','touching','adhesive','pull_off'] as StageId[]).filter(s=>observed[s]);
  /** Choose the nearest real timestamp and align the selection across all three channels. */
  const select=(event:React.MouseEvent<SVGSVGElement>)=>{
    const box=event.currentTarget.getBoundingClientRect(),x=(event.clientX-box.left)/box.width*820;
    setSelected(t0+Math.max(0,Math.min(1,(x-left)/width))*span);
  };
  /** Download the two visible SVG panels as a single self-contained SVG file. */
  const download=()=>{
    const svgs=document.querySelectorAll('.manual-plots>svg');
    if(svgs.length!==2)return;
    const content=Array.from(svgs).map((s,i)=>'<g transform="translate(0 '+(i?270:0)+')">'+s.innerHTML+'</g>').join('');
    const legend=STAGES.filter(s=>s.id!=='contact_lost').map((s,i)=>'<g transform="translate('+(62+i*105)+' 678)"><line x2="12" stroke="'+s.color+'" stroke-width="3"/><text x="17" y="4" style="fill:'+s.color+';font-size:9px">'+s.name+'</text></g>').join('');
    const blob=new Blob(['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 820 700"><style>text{font:11px Segoe UI,Arial;fill:#647788}</style><rect width="820" height="700" fill="white"/>'+content+legend+'</svg>'],{type:'image/svg+xml'});
    const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download='manual-afm-curves.svg';a.click();URL.revokeObjectURL(url);
  };
  return <section className="manual-card manual-plots"><div className="manual-card-title"><div><h2>Resulting curves</h2><small>{source}</small></div><button onClick={download} disabled={!trace.length}>Save plot</button></div>
    <div className="manual-plot-toolbar"><strong>Force vs total Z</strong><label><input type="checkbox" checked={zoom} onChange={e=>setZoom(e.target.checked)}/>Contact zoom</label></div>
    <svg viewBox="0 0 820 260" role="img" aria-label="Manual force versus total Z, with contact stages">
      <rect width="820" height="260" fill="white"/><defs><clipPath id="manual-contact-clip"><rect x={left} y="45" width={width} height="154"/></clipPath></defs>
      {[0,.25,.5,.75,1].map(frac=>{const f=low-pad+frac*(high-low+2*pad);return <g key={frac}><line x1={left} x2={right} y1={dy(f)} y2={dy(f)} stroke="#e2e8f0"/><text x={left-9} y={dy(f)+4} textAnchor="end">{f.toFixed(2)}</text><text x={left+frac*width} y="216" textAnchor="middle">{(zl+frac*(zh-zl)).toFixed(1)}</text></g>;})}
      <g clipPath="url(#manual-contact-clip)">{paths(cycle,'force_nn',dx,dy).map((p,i)=><path key={i} d={p.path} fill="none" stroke={p.color} strokeWidth="2.6" strokeDasharray={p.withdraw?'5 3':undefined}/>)}</g>
      {highlights.map((id,i)=>{const s=observed[id]!,stage=STAGES.find(s=>s.id===id)!,x=dx(s),y=dy(s.reading.force_nn);return <g key={id}><text x={left+12+i*180} y="23" style={{fill:stage.color}} fontWeight="700">{stage.name}</text>{x>=left&&x<=right&&<><line x1={left+30+i*180} x2={x} y1="28" y2={y} stroke={stage.color} strokeWidth=".8" opacity=".55"/><circle cx={x} cy={y} r="4" fill={stage.color} stroke="white"/></>}</g>;})}
      <text x="18" y="123" transform="rotate(-90 18 123)" textAnchor="middle">Normal force (nN)</text><text x="431" y="241" textAnchor="middle">Total Z advance (nm) · coarse + intermediate + fine</text>
      {!samples.length&&<text x="431" y="115" textAnchor="middle">Start recording and move a motor to see the response.</text>}
    </svg>
    <div className="manual-plot-toolbar"><strong>Same time, three responses</strong><small>Click a sample to compare all channels</small></div>
    <svg viewBox="0 0 820 380" role="img" aria-label="Manual normal force, total Z and probe temperature on one time axis" onClick={select}>
      <rect width="820" height="380" fill="white"/>
      {channels.map((channel,index)=>{
        const values=samples.map(s=>value(s,channel.key)).filter((v):v is number=>v!==null);
        const min=Math.min(...values),max=Math.max(...values),padding=values.length?Math.max(channel.key==='probe_temperature_c'?.01:.1,(max-min)*.1):0;
        const lo=values.length?min-padding:0,hi=values.length?max+padding:1,top=24+index*110,bottom=top+70;
        /** Project one sensor value using this channel’s independent readable scale. */
        const y=(v:number)=>bottom-(v-lo)/(hi-lo)*70;
        return <g key={channel.key} role="group" aria-label={channel.label}>
          <text x={left} y={top-9} fontWeight="600">{channel.label}</text>
          {[0,.5,1].map(frac=><g key={frac}><line x1={left} x2={right} y1={top+frac*70} y2={top+frac*70} stroke="#e2e8f0"/>{values.length>0&&<text x={left-9} y={top+frac*70+4} textAnchor="end">{(hi-frac*(hi-lo)).toFixed(channel.key==='total_z_nm'?1:hi-lo<.04?3:2)}</text>}</g>)}
          {[0,.25,.5,.75,1].map(frac=><line key={frac} x1={left+frac*width} x2={left+frac*width} y1={top} y2={bottom} stroke="#f1f5f9"/>)}
          {paths(samples,channel.key,tx,y).map((p,i)=><path key={i} d={p.path} fill="none" stroke={p.color} strokeWidth="2"/>)}
          {samples.filter(s=>s.event).map(s=>{const v=value(s,channel.key),color=STAGES.find(stage=>stage.id===s.event)!.color;return <g key={s.reading.seq as number}><line x1={tx(s)} x2={tx(s)} y1={top} y2={bottom} stroke={color} strokeDasharray="3 3"/>{v!==null&&<circle cx={tx(s)} cy={y(v)} r="3.5" fill={color}/>}</g>;})}
          {focus&&<g><line x1={tx(focus)} x2={tx(focus)} y1={top} y2={bottom} stroke="#334155" strokeDasharray="4 3"/>{value(focus,channel.key)!==null&&<circle cx={tx(focus)} cy={y(value(focus,channel.key)!)} r="3.5" fill="#334155"/>}</g>}
          {!values.length&&<text x="431" y={top+40} textAnchor="middle">No recorded samples</text>}
        </g>;
      })}
      {[0,.25,.5,.75,1].map(frac=><text key={frac} x={left+frac*width} y="344" textAnchor="middle">{(frac*span).toFixed(2)}</text>)}
      <text x="431" y="369" textAnchor="middle">Elapsed simulation time (s) · shared time axis</text>
    </svg>
    <div className="manual-stage-legend">{STAGES.filter(s=>s.id!=='contact_lost').map(s=><span key={s.id}><i style={{background:s.color}}/>{s.name}</span>)}</div>
    {focus&&<p className="manual-selection">Selected sample: F {focus.reading.force_nn.toFixed(3)} nN · total Z {Number(focus.reading.total_z_nm).toFixed(2)} nm · probe {Number(focus.reading.probe_temperature_c).toFixed(3)} °C <button onClick={()=>setSelected(null)}>Clear cursor</button></p>}
    <p className="manual-chart-note">Total Z includes all three stages; fine-scanner Z alone would miss coarse and intermediate moves. Dashed force–Z lines show withdrawal. Event markers bracket sampled attachment/release. Probe temperature is the sensor temperature.</p>
  </section>;
}
