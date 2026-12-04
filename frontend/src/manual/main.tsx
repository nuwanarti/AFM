import { useEffect,useState } from 'react';
import { createRoot } from 'react-dom/client';
import type { ManualState,ManualRow,ManualPoint,ManualSession,Motor,Axis } from './types';
import { ManualPlots } from './ManualPlots';
import { decorateInteraction } from '../interactionData';
import './manual.css';

/** Call the isolated manual service and surface meaningful motion or validation errors. */
async function request<T>(path:string,body?:unknown):Promise<T> {
  const response=await fetch('/api/manual'+path,body===undefined?undefined:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  const data=await response.json();
  if(!response.ok)throw new Error(typeof data.detail==='string'?data.detail:'Check the entered values.');
  return data;
}
/** Render a minimal independent GUI for operator-controlled three-stage force-volume points. */
function ManualApp() {
  const [state,setState]=useState<ManualState|null>(null),[connected,setConnected]=useState(false),[error,setError]=useState(''),[busy,setBusy]=useState(false);
  const [motor,setMotor]=useState<Motor>('coarse'),[axis,setAxis]=useState<Axis>('z'),[steps,setSteps]=useState<Record<Motor,number>>({coarse:.2,intermediate:100,fine:5});
  const [pointLabel,setPointLabel]=useState(''),[selected,setSelected]=useState<{trace:ManualRow[];result:ManualPoint;raw_samples:number}|null>(null);
  const [settings,setSettings]=useState({name:'Manual practice',surface:'plane',thermal_mode:'active',max_force_nn:12});
  const [sessions,setSessions]=useState<ManualSession[]>([]);
  useEffect(()=>{
    let disposed=false,pending=false;
    /** Poll a read-only snapshot; one in-flight request prevents overlapping updates. */
    const poll=async()=>{
      if(pending)return;pending=true;
      try{const next=await request<ManualState>('/state');if(!disposed){setState(next);setConnected(true);}}
      catch{if(!disposed)setConnected(false);}finally{pending=false;}
    };
    void poll();const timer=setInterval(()=>void poll(),250);
    return()=>{disposed=true;clearInterval(timer);};
  },[]);
  /** Execute one manual action and show actual returned state, without optimistic motion. */
  const act=async(path:string,body:unknown={})=>{
    setBusy(true);setError('');setSelected(null);
    try{setState(await request<ManualState>(path,body));setConnected(true);if(path==='/point/save')setPointLabel('');}
    catch(e){setError((e as Error).message);}finally{setBusy(false);}
  };
  /** Inspect a saved point without moving the current virtual sample or changing raw data. */
  const inspect=async(point:ManualPoint)=>{
    if(!state)return;
    try{setSelected(await request('/sessions/'+state.session_id+'/points/'+point.idx));setError('');}catch(e){setError((e as Error).message);}
  };
  /** Refresh the separate manual recordings list for durable raw CSV access. */
  const history=async()=>{try{setSessions(await request('/sessions'));}catch(e){setError((e as Error).message);}};
  const blocked=busy||!connected||!state||!!state.fault,unit=state?.motors[motor].unit??'µm';
  const delta=steps[motor]*(state?.motors[motor].display_scale??1000);
  const pointStages=decorateInteraction(state?.trace??[]);
  const ready=!!state?.capturing&&!state.motion&&!state.reading.contact&&pointStages.some(s=>s.event==='snap_in')&&pointStages.some(s=>s.event==='pull_off')&&pointStages.some(s=>s.reading.contact&&s.reading.force_nn>0);
  const trace=selected?.trace??state?.trace??[];
  // Open the paired workspace on this instrument computer when viewing it remotely.
  const automatedWorkspace=`${location.protocol}//${location.hostname}${location.protocol==='https:'?'':':8765'}/`;
  return <div className="manual-shell"><header className="manual-header"><div><p>AFM / THREE-STAGE PRACTICE</p><h1>Manual control</h1></div><div><span className="manual-badge">Simulation only</span><a href={automatedWorkspace} target="_blank" rel="noreferrer">Automated workspace ↗</a></div></header>
    <div className="manual-intro">You control every move. Position X/Y, record a point, approach and retract Z, then save.</div>
    {!connected&&<div className="manual-alert">Connecting to the manual service. Movement controls are disabled.</div>}
    {error&&<div className="manual-alert" role="alert">{error}</div>}
    {state?.fault&&<div className="manual-alert" role="alert">{state.fault}</div>}
    <main className="manual-layout"><aside className="manual-controls"><section className="manual-card"><div className="manual-card-title"><h2>Move the sample</h2><span className={'manual-status '+(state?.running?'on':'')}>{state?.running?'Recording':'Paused'}</span></div>
      <button className="manual-primary manual-wide" disabled={busy||!connected||!!state?.motion||!!state?.fault} onClick={()=>void act('/recording/'+(state?.running?'pause':'start'))}>{state?.running?'Pause recording':'Start recording'}</button>
      <label className="manual-field">Motor<select aria-label="Motor" value={motor} onChange={e=>setMotor(e.target.value as Motor)}><option value="coarse">Coarse motor</option><option value="intermediate">Intermediate piezo</option><option value="fine">Fine scanner</option></select></label>
      <div className="manual-field">Axis<div className="manual-axis">{(['x','y','z'] as Axis[]).map(a=><button key={a} aria-label={a.toUpperCase()+' axis'} aria-pressed={axis===a} className={axis===a?'active':''} onClick={()=>setAxis(a)}>{a.toUpperCase()}</button>)}</div></div>
      <label className="manual-field">Step size ({unit})<input aria-label="Step size" type="number" min={.001} max={(state?.motors[motor].max_move_nm??2000)/(state?.motors[motor].display_scale??1000)} step="any" value={steps[motor]} onChange={e=>setSteps({...steps,[motor]:Number(e.target.value)})}/></label>
      <div className="manual-move-buttons"><button disabled={blocked||!state?.running||!!state.motion||!Number.isFinite(delta)||delta<=0} onClick={()=>void act('/move',{motor,axis,delta_nm:-delta})}>− Move</button><button disabled={blocked||!state?.running||!!state.motion||!Number.isFinite(delta)||delta<=0} onClick={()=>void act('/move',{motor,axis,delta_nm:delta})}>+ Move</button></div>
      <p className="manual-hint">+Z brings the sample toward the tip. −Z retracts it. X/Y moves require total Z ≤ −240 nm.</p>
      <button className="manual-stop manual-wide" disabled={!connected||!state?.motion} onClick={()=>void act('/stop')}>Stop movement</button>
      <p className="manual-message" role="status">{state?.message??'Waiting for the manual service…'}</p>
      <div className="manual-selected-position">{(['x','y','z'] as Axis[]).map(a=><div key={a}><span>{a.toUpperCase()}</span><strong>{((state?.positions_nm[motor][a]??0)/(state?.motors[motor].display_scale??1000)).toFixed(unit==='µm'?3:1)}</strong><small>{unit}</small></div>)}</div>
    </section>
    <details className="manual-card manual-settings"><summary>Session settings</summary><label className="manual-field">Session name<input aria-label="Session name" value={settings.name} onChange={e=>setSettings({...settings,name:e.target.value})}/></label><label className="manual-field">Virtual sample<select aria-label="Manual virtual sample" value={settings.surface} onChange={e=>setSettings({...settings,surface:e.target.value})}><option value="plane">Tilted plane</option><option value="grating">Calibration grating</option><option value="particles">Nanoparticle array</option><option value="terrace">Thin film terraces</option></select></label><label className="manual-field">Force limit (nN)<input aria-label="Manual force limit" type="number" min="1" max="30" value={settings.max_force_nn} onChange={e=>setSettings({...settings,max_force_nn:Number(e.target.value)})}/></label><label className="manual-field">Probe mode<select aria-label="Manual probe mode" value={settings.thermal_mode} onChange={e=>setSettings({...settings,thermal_mode:e.target.value})}><option value="active">Active · heated probe</option><option value="passive">Passive · unheated probe</option></select></label><button className="manual-wide" disabled={busy||!connected||!!state?.motion||state?.capturing} onClick={()=>void act('/session',settings)}>New session</button><p className="manual-hint">Earlier recordings are preserved. The virtual stages start at zero, with fine Z at −320 nm.</p></details>
    </aside><div className="manual-results"><div className="manual-readouts"><div><span>Normal force</span><strong>{state?.reading.force_nn.toFixed(3)??'—'} <small>nN</small></strong></div><div><span>Total Z</span><strong>{state?.reading.total_z_nm.toFixed(1)??'—'} <small>nm</small></strong></div><div><span>Probe temperature</span><strong>{state?.reading.probe_temperature_c?.toFixed(3)??'—'} <small>°C</small></strong></div><div><span>Sample position</span><strong>{state?.reading.x_um.toFixed(3)??'—'}, {state?.reading.y_um.toFixed(3)??'—'} <small>µm</small></strong></div></div>
    <section className="manual-card manual-point-toolbar"><div className="manual-point-top"><div><h2>Manual point</h2><small>{state?.points.length??0} saved · approach, hold, retract, save</small></div><input aria-label="Point name" value={pointLabel} placeholder={'Point '+((state?.points.length??0)+1)+' (optional name)'} onChange={e=>setPointLabel(e.target.value)}/><div>{!state?.capturing?<button className="manual-primary" disabled={blocked||!state?.running||!!state?.motion||state?.reading.contact} onClick={()=>void act('/point/begin')}>Record point</button>:<><button className="manual-primary" disabled={busy||!connected||!ready||!!state?.fault} onClick={()=>void act('/point/save',{label:pointLabel})}>Save point</button><button className="manual-link" disabled={busy||!!state.motion} onClick={()=>void act('/point/cancel')}>End point</button></>}</div></div>{state?.capturing&&<p className={'manual-capture '+(ready?'ready':'')}>{ready?'Cycle complete · ready to save':'Point recording · use Z moves to approach, hold contact, then retract to detachment.'}</p>}</section>
    {selected&&<div className="manual-saved-banner">Viewing saved {selected.result.label}<button onClick={()=>setSelected(null)}>Follow live</button></div>}
    <ManualPlots trace={trace} source={selected?selected.result.label+' · '+selected.raw_samples+' raw samples':(state?.capturing?'Current manual point':'Recent live sequence')+' · '+(state?.trace_samples??0)+' raw samples'+(state?.display_decimated?' · display reduced, CSV retains all samples':'')}/>
    <section className="manual-card"><div className="manual-card-title"><h2>Saved points</h2>{state&&<a href={'/api/manual/sessions/'+state.session_id+'/export.csv'}>Export session CSV</a>}</div><div className="manual-table-wrap"><table><thead><tr><th>Point</th><th>X / Y (µm)</th><th>Height estimate (nm)</th><th>Force (nN)</th><th>Probe (°C)</th><th/></tr></thead><tbody>{state?.points.map(p=><tr key={p.idx}><td>{p.label}</td><td>{p.x_um.toFixed(3)} / {p.y_um.toFixed(3)}</td><td>{p.height_nm.toFixed(2)}</td><td>{p.force_nn.toFixed(2)}</td><td>{p.probe_temperature_c.toFixed(3)}</td><td><button onClick={()=>void inspect(p)}>View curve</button></td></tr>)}</tbody></table>{!state?.points.length&&<p className="manual-empty">Your manually recorded points will appear here.</p>}</div></section>
    <details className="manual-card" onToggle={e=>{if(e.currentTarget.open)void history();}}><summary>Previous manual recordings</summary><p className="manual-hint">Raw CSV files contain every sample and all three stage positions.</p>{sessions.map(s=><div className="manual-history" key={s.id}><span><strong>{s.settings.name}</strong><small>{new Date(s.created).toLocaleString('en-GB',{timeZone:'Europe/Brussels'})} · {s.points} points · {s.samples} samples</small></span><a href={'/api/manual/sessions/'+s.id+'/export.csv'}>CSV ↓</a></div>)}</details>
    <div className="manual-detector">Detector normal: {state?.reading.deflection_v.toFixed(4)??'—'} V · Detector sum: {state?.reading.detector_sum_v.toFixed(3)??'—'} V · All readings are simulated.</div>
    </div></main><footer className="manual-footer">Independent manual practice · Each move comes from you · Original automated screens remain unchanged</footer></div>;
}
createRoot(document.getElementById('manual-root')!).render(<ManualApp/>);
