import React, { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { Activity, ArrowDownToLine, ArrowLeft, ArrowRight, ArrowUp, ArrowDown, Beaker, BookOpen, Cable, Check, ChevronDown, CircleHelp, Crosshair, Database, FlaskConical, Layers, LayoutDashboard, Microscope, Move, Pause, Play, RotateCcw, ShieldCheck, Square, Terminal, Thermometer, TriangleAlert, Waves, X, Zap } from 'lucide-react';
import { api, useLive } from './api';
import { HardwarePanel } from './HardwarePanel';
import { PhysicalControl } from './PhysicalControl';
import { MethodSettings } from './MethodSettings';
import { LateralChannelNotice, isLateralChannel, lateralChannelNotice, withLateralAcquisition } from './LateralChannelNotice';
import { InteractionView } from './InteractionView';
import { CurvePlot, limits, SurfaceMap } from './plots';
import { ACTIVE, DEFAULT_CONFIG, MODES, SURFACES, pointCount, isRaster } from './types';
import type { Config, Curve, Datum, Point, SavedRun, Trace } from './types';
import './styles.css';

const DISPLAY_ZONE = 'Europe/Brussels';
/**
 * Format a saved UTC timestamp for display in Europe/Brussels. Stored and exported
 * timestamps retain their original UTC meaning.
 */
const dateText = (value: string) => new Date(value).toLocaleString('en-GB', {timeZone: DISPLAY_ZONE});
/**
 * Format finite numeric channels to the requested decimal precision; return an em dash for
 * absent or nonfinite values.
 */
const fmt = (value: unknown, digits = 2) => typeof value === 'number' && Number.isFinite(value) ? value.toFixed(digits) : '—';
const channels: Record<string, {name: string; unit: string}> = {
  height_nm: {name: 'Reconstructed height', unit: 'nm'}, thermal_v: {name: 'Thermal signal', unit: 'V'},
  probe_temperature_c: {name: 'Probe temperature', unit: '°C'}, force_error_nn: {name: 'Force error', unit: 'nN'},
  truth_height_nm: {name: 'Ground-truth height', unit: 'nm'}, truth_temperature_c: {name: 'Ground-truth sample temperature', unit: '°C'},
  height_error_nm: {name: 'Height reconstruction error', unit: 'nm'},
  deflection_nm:{name:'Normal deflection',unit:'nm'}, z_nm:{name:'Fine Z readback',unit:'nm'},
  lateral_v:{name:'Lateral torsion',unit:'V'}, lateral_force_nn:{name:'Lateral force',unit:'nN'},
  friction_v:{name:'Friction half-difference',unit:'V'}, friction_nn:{name:'Friction half-difference',unit:'nN'},
};
const faultNames: Record<string, string> = { none: 'No fault · normal acquisition', force_spike: 'Excessive contact force', optical_dropout: 'Optical signal loss', z_limit: 'Fine Z travel limit', communication: 'Communication timeout' };

/**
 * Render a reusable labeled numeric input with native browser range validation, optional
 * unit text and a disabled state. Pass numeric edits back to the parent configuration
 * handler.
 */
function NumberField({label, unit, value, onChange, min, max, step = 1, disabled = false}: {label: string; unit?: string; value: number; onChange: (value: number) => void; min: number; max: number; step?: number; disabled?: boolean}) {
  return <label className="field"><span>{label}</span><div className="number-input"><input aria-label={label} type="number" required min={min} max={max} step={step} value={value} disabled={disabled} onChange={e => onChange(Number(e.target.value))}/>{unit && <span>{unit}</span>}</div></label>;
}

/**
 * Own the React workspace, settings, saved-run selection and curve annotations. Subscribe
 * to backend live state, request analytical previews, and dispatch user actions through
 * the API. Render experiment, library, simulator and guide views; Python owns all
 * acquisition timing and device commands.
 */
function App() {
  const { live, connected } = useLive();
  const [config, setConfig] = useState<Config>(DEFAULT_CONFIG);
  const [view, setView] = useState('workspace');
  const [channel, setChannel] = useState('height_nm');
  const [threeD, setThreeD] = useState(false);
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);
  const [preview, setPreview] = useState<Point[]>([]);
  const [runs, setRuns] = useState<SavedRun[]>([]);
  const [archive, setArchive] = useState<SavedRun | null>(null);
  const [curve, setCurve] = useState<Curve | null>(null);
  const [note, setNote] = useState('');
  const [search, setSearch] = useState('');
  const [hardware,setHardware] = useState<{hardware_scanning_available:boolean; acquisition_calibration?:{spring_constant_n_m:number; lateral_nn_per_v:number|null}} | null>(null);
  const [scanPass,setScanPass] = useState('forward');
  const [curveAxis,setCurveAxis] = useState('z_displacement_nm');
  const busy = !!live && ACTIVE.has(live.state);
  const locked = busy || !!archive;
  const actualConfig = {...DEFAULT_CONFIG,...(archive?.config || (busy || live?.points.length ? live.config : config))};
  const physical = actualConfig.backend==='hardware';
  const displayedPoints = archive?.points || live?.points || [];
  const isPreview = !physical && !displayedPoints.length && !busy && !archive;
  const passPoints = actualConfig.bidirectional ? displayedPoints.filter(p=>p.scan_pass===(channel.startsWith('friction_')?'retrace':scanPass)) : displayedPoints;
  const points = (isPreview ? preview : passPoints).map(p => ({...p, height_error_nm: typeof p.height_nm === 'number' && typeof p.truth_height_nm === 'number' ? p.height_nm - p.truth_height_nm : null}));
  const mapChannel = isPreview && !isLateralChannel(channel) ? channel === 'truth_temperature_c' ? channel : 'truth_height_nm' : channel;
  const dimensions = isPreview ? {nx: 32, ny: 32} : pointCount(actualConfig) === 1 ? {nx: 1, ny: 1} : actualConfig;
  const total = archive ? pointCount(actualConfig) : live?.run_id ? live.total : pointCount(config);
  const completed = archive ? archive.points?.filter(p => p.valid).length || 0 : live?.completed || 0;
  const runId = archive?.id || live?.run_id;
  const reading = live?.reading || {};
  const metricReading: Datum = archive ? (curve?.result || archive.points?.filter(p => p.valid).at(-1) || {}) : reading;
  const trace = curve?.trace || (archive ? [] : live?.trace) || [];
  const state = archive?.status || live?.state || 'connecting';
  const events = archive?.events || live?.events || [];
  const lateralCalibration = archive ? (archive.summary.calibration as {lateral_nn_per_v?:number|null}|undefined)?.lateral_nn_per_v : hardware?.acquisition_calibration?.lateral_nn_per_v;
  const mapNotice = lateralChannelNotice(mapChannel,actualConfig,passPoints,{preview:isPreview,busy,hasRun:!!runId,lateralCalibration});
  const nextLateralReady = isRaster(config.mode) && config.lateral_force && config.bidirectional;
  const stats = limits(points, mapChannel);
  const validPoints = displayedPoints.filter(p => p.valid && typeof p.height_nm==='number' && typeof p.truth_height_nm==='number');
  const interactionTrace = curve?.trace || (archive ? [] : live?.interaction_history || trace);
  const interactionExamples = (archive?.summary.interaction_examples || (!archive ? live?.interaction_examples : {}) || {}) as Record<string,Trace>;
  const rmse = validPoints.length ? Math.sqrt(validPoints.reduce((s, p) => s + (Number(p.height_nm) - Number(p.truth_height_nm)) ** 2, 0) / validPoints.length) : null;
  /**
   * Immutably update one setting in the next-run form. An active acquisition continues
   * with its own backend configuration snapshot.
   */
  const update = <K extends keyof Config>(key: K, value: Config[K]) => setConfig(c => ({...c, [key]: value}));
  /**
   * Reload saved-run summaries for the library after navigation or acquisition-state
   * changes. Ignore refresh failures so an existing view remains usable while the live
   * connection recovers.
   */
  const refreshRuns = () => api<SavedRun[]>('/runs').then(setRuns).catch(() => {});
  // On mount, align the form with backend defaults; local defaults cover a temporary outage.
  useEffect(() => { api<Config>('/defaults').then(setConfig).catch(() => {}); }, []);
  // Refresh persisted history when a run changes state or the user changes views.
  useEffect(() => { refreshRuns(); api<typeof hardware>('/hardware/status').then(setHardware).catch(()=>{}); }, [live?.state, view]);
  // Physical datasets have neither synthetic truth nor an installed thermal sensor.
  useEffect(()=>{if(physical && (channel.startsWith('truth_') || channel==='height_error_nm' || ['thermal_v','probe_temperature_c'].includes(channel)))setChannel('height_nm');},[physical,channel]);
  // Keep lateral selections visible across runs; explain absent acquisition/calibration beside the map.
  // Debounce sample/area edits into a truth preview; cleanup cancels obsolete requests.
  useEffect(() => {
    const timer = setTimeout(() => {
      if (config.width_um < .1 || config.height_um < .1) return;
      const params = new URLSearchParams({surface: config.surface, width_um: String(config.width_um), height_um: String(config.height_um), origin_x_um: String(config.origin_x_um), origin_y_um: String(config.origin_y_um)});
      api<{points: Point[]}>(`/preview?${params}`).then(data => setPreview(data.points)).catch(() => {});
    }, 180);
    return () => clearTimeout(timer);
  }, [config.surface, config.width_um, config.height_um, config.origin_x_um, config.origin_y_um]);
  // A new run invalidates the previous selected curve; subsequent clicks fetch its own data.
  useEffect(() => { setCurve(null); }, [live?.run_id]);

  /**
   * Wrap an asynchronous user action with pending state and a visible error message.
   * Always release the pending flag so controls recover after either success or failure.
   */
  async function act(task: () => Promise<unknown>) { setPending(true); setError(''); try { await task(); } catch (e) { setError((e as Error).message); } finally { setPending(false); } }
  /**
   * POST a virtual pause, resume, stop, reset or retract action. The backend validates
   * which transitions are allowed and owns the resulting motion.
   */
  const control = (action: string) => act(() => api(`/control/${action}`, {method: 'POST'}));
  /**
   * Validate the experiment form, leave archive inspection and clear the selected curve,
   * then POST the scan configuration. Return promptly while the Python worker acquires
   * asynchronously.
   */
  const start = () => act(async () => { if (!(document.querySelector('#experiment-form') as HTMLFormElement).reportValidity()) return; setArchive(null); setCurve(null); await api('/runs', {method: 'POST', body: JSON.stringify(config)}); });
  /**
   * Fetch a saved configuration, map and events, switch the workspace into archive
   * inspection, and load the last recorded pixel curve and note when available.
   */
  const openRun = (saved: SavedRun) => act(async () => {
    const record = await api<SavedRun>(`/runs/${saved.id}`);
    setArchive(record); setConfig({...DEFAULT_CONFIG,...record.config}); setCurve(null); setView('workspace');
    const last = record.points?.at(-1);
    if (last) { const savedCurve = await api<Curve>(`/runs/${saved.id}/curves/${last.idx}`); setCurve(savedCurve); setNote(savedCurve.note); }
  });
  /**
   * Fetch the selected acquired pixel result, trace and annotation for inspection. Ignore
   * truth-preview cells because they have no saved acquisition curve.
   */
  const selectPoint = (point: Point) => { if (!runId || isPreview) return; act(async () => { const data = await api<Curve>(`/runs/${runId}/curves/${point.idx}`); setCurve(data); setNote(data.note); }); };
  /**
   * Persist the selected curve quality label and note, then update local annotation state.
   * Leave raw measurements unchanged.
   */
  const labelCurve = (label: string) => { if (!runId || !curve) return; act(async () => { await api(`/runs/${runId}/curves/${curve.idx}`, {method: 'PATCH', body: JSON.stringify({label, note})}); setCurve({...curve, label, note}); }); };
  /**
   * Request an idle-only relative move of the virtual stage through the simulator route.
   * This handler never sends physical Thorlabs commands.
   */
  const jog = (axis: string, delta: number) => act(() => api('/simulator/jog', {method: 'POST', body: JSON.stringify({axis, delta})}));
  /**
   * Leave saved-run inspection, clear the selected curve and return to the current
   * workspace. This navigation action does not start or cancel acquisition.
   */
  const newExperiment = () => { setArchive(null); setCurve(null); setView('workspace'); };
  /** Configure the next contact scan for lateral recording; preserve all previously acquired data. */
  const setupLateral = () => {
    if(busy) return;
    setConfig(withLateralAcquisition(config)); setArchive(null); setCurve(null); setView('workspace');
  };

  return <div className="app-shell">
    <aside className="navigation">
      <a className="brand" href="#" onClick={e => {e.preventDefault(); newExperiment();}}><span className="brand-symbol"><Waves size={25}/></span><span>SThJump<small>INSTRUMENT STUDIO</small></span></a>
      <div className="nav-label">WORKSPACE</div>
      <nav>{[{id:'workspace', text:'Experiment', icon:LayoutDashboard}, {id:'library', text:'Run library', icon:Database}, {id:'diagnostics', text:'Simulator', icon:FlaskConical}, {id:'hardware',text:'Physical control',icon:Cable}, {id:'guide', text:'Field guide', icon:BookOpen}].map(item => <button key={item.id} className={view === item.id ? 'active' : ''} onClick={() => setView(item.id)}><item.icon size={18}/>{item.text}{item.id === 'library' && runs.length > 0 && <span className="nav-count">{runs.length}</span>}</button>)}</nav>
      <div className="nav-bottom"><div className="simulation-symbol"><Beaker size={20}/></div><strong>Practice before contact.</strong><p>A virtual instrument for your first experiments.</p><span className="nav-version">AFM STUDIO · v0.2</span></div>
    </aside>
    <div className="app-body">
      <header className="topbar"><div className="breadcrumb">Microscopy lab <span>/</span> <strong>{view === 'workspace' ? 'Experiment' : view === 'library' ? 'Run library' : view === 'diagnostics' ? 'Simulator' : view==='hardware'?'Physical control':'Field guide'}</strong></div><div className="topbar-right"><span className={`connection ${connected ? '' : 'offline'}`}><i/>{connected ? 'Python service connected' : 'Service disconnected'}</span><span className="environment">{view==='hardware'?<Cable size={13}/>:<Beaker size={13}/>} {view==='hardware'?'Physical controllers':physical?'Physical source':'AFM simulation'}</span><button className="icon-button" aria-label="Open field guide" onClick={() => setView('guide')}><CircleHelp size={18}/></button></div></header>
      <main>
        {error && <div className="error-banner" role="alert"><TriangleAlert size={18}/><span>{error}</span><button aria-label="Dismiss error" onClick={() => setError('')}><X size={16}/></button></div>}
        {!connected && <div className="offline-banner">The Python service is unavailable. Controls are disabled; acquisition may still be running. Reconnecting automatically.</div>}
        <div className="page-heading"><div><div className="eyebrow">AFM / SCANNING THERMAL MICROSCOPY</div><h1>{view === 'workspace' ? 'Scan workspace' : view === 'library' ? 'Your experiment library' : view === 'diagnostics' ? 'Inside the simulator' : view==='hardware'?'Physical motor control':'A field guide to your signals'}</h1><p>{view === 'workspace' ? 'Configure a method, acquire signals and inspect surface interactions.' : view === 'library' ? 'Raw curves, scan settings and annotations, saved on this computer.' : view === 'diagnostics' ? 'Inspect the virtual stages and test how acquisition handles faults.' : view==='hardware'?'Read real Thorlabs controllers and send bounded commands to verified channels.':'The physics, the measurement and the assumptions in between.'}</p></div><div className="heading-actions">{view === 'workspace' && runId && <a className="button secondary" href={`/api/runs/${runId}/export?format=hdf5`}><ArrowDownToLine size={16}/> Export HDF5</a>}{view !== 'workspace' && <button className="button secondary" onClick={newExperiment}><ArrowLeft size={16}/> Workspace</button>}<span className="session-tag"><span/> LOCAL SESSION</span></div></div>

        {view === 'workspace' && <>
          {physical && <div className="physical-banner">Physical acquisition: supplied calibration, sequential USB signals and sampled Python force control. Thermal sensing and independent position verification are unavailable.</div>}
          {archive && <div className="archive-banner"><Database size={16}/><span>Viewing saved run <strong>{archive.config.name}</strong> · {dateText(archive.created_at)}</span><button onClick={() => {setArchive(null); setCurve(null);}}>Return to live workspace <ArrowRight size={14}/></button></div>}
          <div className="workspace-grid">
            <section className="setup-panel card">
              <div className="panel-heading"><div className="small-icon"><Crosshair size={17}/></div><h2>Experiment setup</h2><span className="step-label">01</span></div>
              <form id="experiment-form" onSubmit={e => { e.preventDefault(); start(); }}>
                <fieldset disabled={locked || pending || !connected}>
                  <label className="field"><span>Experiment name</span><input aria-label="Experiment name" value={config.name} maxLength={100} required onChange={e => update('name', e.target.value)}/></label>
                  <label className="field"><span>Virtual sample</span><div className="select-wrap"><select aria-label="Virtual sample" value={config.surface} disabled={config.backend==='hardware'} onChange={e => {update('surface', e.target.value as Config['surface']); update('name', SURFACES[e.target.value]);}}>{Object.entries(SURFACES).map(([value, text]) => <option key={value} value={value}>{text}</option>)}</select><ChevronDown size={13}/></div></label>
                  <MethodSettings config={config} setConfig={setConfig} hardwareReady={!!hardware?.hardware_scanning_available} hardwareSpring={hardware?.acquisition_calibration?.spring_constant_n_m}/>
                  <div className="form-section-title">SCAN AREA <span>µm</span></div><div className="field-grid"><NumberField label="Width" unit="µm" value={config.width_um} min={.1} max={20} step={.1} onChange={v => update('width_um',v)}/><NumberField label="Height" unit="µm" value={config.height_um} min={.1} max={20} step={.1} onChange={v => update('height_um',v)}/></div>
                  {pointCount(config) !== 1 && <div className="field-grid"><label className="field"><span>Pixels per line</span><select aria-label="Pixels per line" value={config.nx} onChange={e => {update('nx',+e.target.value); update('ny',+e.target.value);}}>{[8,16,24,32,48,64].map(n => <option key={n} value={n}>{n} × {n}</option>)}</select></label><NumberField label="Contact dwell" unit="ms" value={config.dwell_ms} min={2} max={1000} step={2} onChange={v => update('dwell_ms',v)}/></div>}
                  <div className="form-section-title">CONTACT CONTROL <ShieldCheck size={12}/></div><div className="field-grid"><NumberField label="Force setpoint" unit="nN" value={config.setpoint_nn} min={.2} max={12} step={.1} onChange={v => update('setpoint_nn',v)}/><NumberField label="Force limit" unit="nN" value={config.max_force_nn} min={1} max={30} step={.5} onChange={v => update('max_force_nn',v)}/></div>
                  <details className="advanced"><summary>Probe & thermal settings <ChevronDown size={13}/></summary><div className="field-grid"><NumberField label="Spring constant" unit="N/m" disabled={config.backend==='hardware'} value={config.spring_constant_n_m} min={.05} max={1} step={.05} onChange={v => update('spring_constant_n_m',v)}/><NumberField label="Tip radius" unit="nm" disabled={config.backend==='hardware'} value={config.tip_radius_nm} min={5} max={100} onChange={v => update('tip_radius_nm',v)}/><NumberField label="Clearance" unit="nm" value={config.clearance_nm} min={40} max={300} step={10} onChange={v => update('clearance_nm',v)}/><NumberField label="Approach step" unit="nm" value={config.approach_step_nm} min={.25} max={5} step={.25} onChange={v => update('approach_step_nm',v)}/><NumberField label="Sample modulus" unit="GPa" disabled={config.backend==='hardware'} value={config.modulus_gpa} min={.05} max={50} step={.05} onChange={v => update('modulus_gpa',v)}/><NumberField label="Adhesion" unit="nN" disabled={config.backend==='hardware'} value={config.adhesion_nn} min={0} max={3} step={.1} onChange={v => update('adhesion_nn',v)}/><NumberField label="Thermal time constant" unit="ms" value={config.thermal_tau_ms} min={.2} max={100} step={.2} onChange={v => update('thermal_tau_ms',v)}/><NumberField label="Probe excitation" unit="µW" disabled={config.backend==='hardware'} value={config.probe_power_uw} min={0} max={500} step={10} onChange={v => update('probe_power_uw',v)}/>{pointCount(config) === 1 && <NumberField label="Contact dwell" unit="ms" value={config.dwell_ms} min={2} max={1000} step={2} onChange={v => update('dwell_ms',v)}/>}</div><label className="field"><span>Thermal measurement</span><select aria-label="Thermal measurement" disabled={config.backend==='hardware'} value={config.thermal_mode} onChange={e => {update('thermal_mode',e.target.value as Config['thermal_mode']); if(e.target.value === 'passive') update('excitation_sweep',false);}}><option value="active">Active · heated probe</option><option value="passive">Passive · unheated probe</option></select></label><label className="check-field"><input type="checkbox" checked={config.excitation_sweep} disabled={config.thermal_mode === 'passive' || config.backend==='hardware' || isRaster(config.mode) || config.mode==='force_distance'} onChange={e => update('excitation_sweep',e.target.checked)}/>Sweep excitation during contact</label></details>
                  <div className="speed-control"><span>Simulation speed</span><select aria-label="Simulation speed" disabled={config.backend==='hardware'} value={config.speed} onChange={e => update('speed',+e.target.value)}>{[1,10,50,100,500,1000].map(n => <option key={n} value={n}>{n}×</option>)}</select></div>
                </fieldset>
              </form>
              <div className="setup-actions">{busy ? <div className="button-row"><button className="button primary" disabled={pending || !connected || ['pausing','stopping'].includes(state)} onClick={() => control(state === 'paused' ? 'resume' : 'pause')}>{state === 'paused' ? <Play size={16}/> : <Pause size={16}/>} {state === 'paused' ? 'Resume scan' : state === 'pausing' ? 'Retracting…' : 'Pause scan'}</button><button className="button danger" disabled={pending || !connected || state === 'stopping'} onClick={() => control('stop')}><Square size={13}/> Stop</button></div> : state === 'fault' && !archive ? <button className="button primary full" disabled={pending || !connected} onClick={() => control('reset')}><RotateCcw size={16}/> Reset simulator</button> : archive ? <button className="button primary full" onClick={newExperiment}><ArrowLeft size={16}/> Back to current experiment</button> : <button className="button primary full" disabled={pending || !connected} onClick={start}><Play size={16} fill="currentColor"/> Start {pointCount(config) === 1 ? 'force curve' : 'scan'} <kbd>▶</kbd></button>}<p><ShieldCheck size={12}/>{config.backend==='simulation'?'Scan acquisition uses the AFM simulator':'Physical acquisition uses supplied calibration'}</p></div>
            </section>
            <div className="acquisition-column">
              <div className="metrics-grid">{[{label:'Points acquired', value:`${completed}`, unit:`/ ${total}`, icon:Crosshair, sub:completed ? `${(completed/total*100).toFixed(0)}% of scan complete` : 'Ready to acquire'}, {label:'Normal force', value:fmt(metricReading.force_nn), unit:'nN', icon:Activity, sub:`Setpoint ${fmt(actualConfig.setpoint_nn,1)} nN`}, {label:physical?'Lateral torsion':'Probe temperature', value:fmt(physical?metricReading.lateral_v:metricReading.probe_temperature_c), unit:physical?'V':'°C', icon:Thermometer, sub:physical?'Raw detector channel':actualConfig.thermal_mode === 'active' ? 'Active thermal measurement' : 'Passive thermal measurement'}, {label:'Height RMSE', value:fmt(rmse), unit:'nm', icon:Layers, sub:physical?'Simulation truth unavailable':'Against simulation truth'}].map(metric => <div className="metric card" key={metric.label}><div><span>{metric.label}</span><metric.icon size={15}/></div><strong>{metric.value}<small>{metric.unit}</small></strong><p>{metric.sub}</p></div>)}</div>
              <div className={`acquisition-status ${state === 'fault' ? 'fault' : ''}`}><span className={`state-dot ${busy ? 'pulsing' : ''}`}/><strong>{archive ? 'Saved experiment' : state === 'running' ? 'Acquiring' : state === 'idle' ? 'Ready when you are' : state.replaceAll('_',' ')}</strong><span className="status-message">{archive ? `${MODES[archive.config.mode]} · ${SURFACES[archive.config.surface]}` : live?.message}</span><span className="virtual-clock">{fmt(archive?.summary.simulation_time_s ?? live?.simulation_time_s,1)} s <small>{physical?'elapsed':'simulated'}</small></span></div>
              <div className="data-grid">
                <section className="card map-card"><div className="panel-heading"><h2>Surface explorer</h2><span className={`data-badge ${busy ? 'live' : ''}`}>{mapNotice ? 'CHANNEL INFO' : isPreview ? 'SAMPLE PREVIEW' : archive ? 'SAVED DATA' : busy ? 'LIVE DATA' : 'ACQUIRED DATA'}</span></div><div className="map-toolbar"><select aria-label="Map channel" value={mapChannel} onChange={e => setChannel(e.target.value)}>{Object.entries(channels).map(([key, item]) => <option key={key} value={key} disabled={isPreview && !isLateralChannel(key) && !['truth_height_nm','truth_temperature_c'].includes(key) || physical && (key.startsWith('truth_') || ['height_error_nm','thermal_v','probe_temperature_c'].includes(key))}>{item.name} ({item.unit})</option>)}</select><div className="segmented"><button className={!threeD ? 'selected' : ''} onClick={() => setThreeD(false)}>2D</button><button className={threeD ? 'selected' : ''} onClick={() => setThreeD(true)}>3D</button></div></div>
                  {!actualConfig.lateral_force && !isLateralChannel(channel) && <p className="lateral-channel-help">Need torsion or friction maps? <button disabled={busy} onClick={()=>setChannel('lateral_v')}>Set up lateral-force recording</button></p>}
                  {actualConfig.bidirectional && !isPreview && !mapNotice && <div className="pass-selector">{['forward','retrace'].map(pass=><button key={pass} className={(channel.startsWith('friction_')?'retrace':scanPass)===pass?'selected':''} onClick={()=>{setScanPass(pass);if(channel.startsWith('friction_'))setChannel('lateral_v');}}>{pass==='forward'?'Forward':'Retrace'}</button>)}<span>Friction uses paired retrace pixels</span></div>}
                  {mapNotice ? <LateralChannelNotice notice={mapNotice} nextReady={nextLateralReady} busy={busy} onSetup={setupLateral} onVolts={()=>setChannel(channel==='friction_nn'?'friction_v':'lateral_v')}/> : <><div className="surface-area"><SurfaceMap points={points} nx={dimensions.nx} ny={dimensions.ny} channel={mapChannel} threeD={threeD} onSelect={selectPoint} currentIndex={isPreview || archive ? undefined : live?.trace_index} selectedIndex={curve?.idx}/><div className="color-scale"><span>{fmt(stats[1],mapChannel === 'thermal_v' ? 3 : 1)}</span><div/><span>{fmt(stats[0],mapChannel === 'thermal_v' ? 3 : 1)}</span><small>{channels[mapChannel]?.unit}</small></div></div>
                  <div className="map-caption"><span>{fmt(actualConfig.width_um,1)} × {fmt(actualConfig.height_um,1)} µm <i>·</i> {dimensions.nx} × {dimensions.ny} pixels</span><span>{isPreview ? 'Simulation truth · no acquisition yet' : threeD ? 'Switch to 2D to inspect a pixel' : 'Click an acquired pixel to inspect'}</span></div>
                  </>}<div className="scan-progress"><div style={{width:`${completed/total*100}%`}}/></div>
                </section>
                <section className="card curves-card"><div className="panel-heading"><h2>Interaction curves</h2>{curve ? <button className="text-button" onClick={() => setCurve(null)}>Follow live</button> : <span className="curve-counter">{completed ? `PIXEL ${live?.trace_index ?? 0}` : 'RAW SIGNALS'}</span>}</div><div className="curve-label">Cantilever force <span>{curve ? `Saved pixel ${curve.idx}` : 'Latest interaction'}</span></div>{actualConfig.mode==='force_distance' && <label className="curve-axis">Horizontal axis<select aria-label="Curve horizontal axis" value={curveAxis} onChange={e=>setCurveAxis(e.target.value)}><option value="z_displacement_nm">Displacement from contact reference</option><option value="separation_estimate_nm">Estimated tip–sample separation</option><option value="z_nm">Fine Z readback</option></select></label>}<CurvePlot trace={trace} xAxis={actualConfig.mode==='force_distance'?curveAxis:'z_nm'} setpoint={actualConfig.setpoint_nn}/><div className="curve-label thermal-label">{actualConfig.lateral_force?'Lateral force / torsion':'Probe thermal response'} <span>{actualConfig.lateral_force?'Raw torsion, V':'Sensor temperature, °C'}</span></div><CurvePlot trace={trace} kind={actualConfig.lateral_force?'lateral':'thermal'}/>
<div className="curve-legend"><span><i className="green"/>Approach / contact</span><span><i className="orange"/>Retract</span>{actualConfig.excitation_sweep && <span><i className="purple"/>Excitation sweep</span>}</div>{curve && <div className="curve-review"><select aria-label="Curve quality label" value={curve.label} onChange={e => labelCurve(e.target.value)}><option value="unreviewed">Unreviewed</option><option value="accepted">Accepted</option><option value="suspect">Suspect</option><option value="rejected">Rejected</option></select><input aria-label="Curve annotation" placeholder="Add a curve annotation…" value={note} maxLength={1000} onChange={e => setNote(e.target.value)}/><button className="text-button" onClick={() => labelCurve(curve.label)}>Save note</button></div>}</section>
              </div>
              <InteractionView key={`${runId}-${curve?.idx??'live'}`} trace={interactionTrace} examples={curve?{}:interactionExamples} technique={MODES[actualConfig.mode]+(actualConfig.lateral_force?' · Lateral force':'')} estimated={physical} source={curve?`Saved pixel ${curve.idx}`:archive?'Select a saved pixel':'Recent acquired sequence (up to 600 samples)'}/>
              <div className="bottom-grid"><section className="card stage-card"><div className="panel-heading"><h2>Live instrument readout</h2><span className="tiny-tag">{live?.backend==='hardware'?'CALIBRATED READBACK':'VIRTUAL STAGE'}</span></div><div className="axis-readouts">{[['X',live?.position.x_um,'µm'],['Y',live?.position.y_um,'µm'],['Z',live?.position.z_nm,'nm']].map(([axis,value,unit]) => <div key={String(axis)}><span>{String(axis)}</span><strong>{fmt(value,2)}</strong><small>{String(unit)}</small></div>)}</div><div className={`clearance-status ${live && !live.retraction_verified && !busy ? 'warning' : ''}`}><ShieldCheck size={15}/>{live?.backend==='hardware' ? 'Controller readback · physical position unverified' : live?.position.position_verified === false ? 'Position unverified · communication fault' : live?.position.contact ? 'Tip in contact · force monitored' : 'Tip clear of surface'}<span>Σ {fmt(reading.detector_sum_v)} V</span></div></section><section className="card event-card"><div className="panel-heading"><h2>Acquisition log</h2><span className="tiny-tag">{events.length} EVENTS</span></div><div className="event-list">{events.length ? events.slice(-4).reverse().map((event,i) => <div className={`event ${event.level}`} key={i}><span>{new Date(event.time).toLocaleTimeString([], {hour12:false, timeZone:DISPLAY_ZONE})}</span><p>{event.message}</p></div>) : <div className="empty-log"><Terminal size={17}/><span>Events and saved checkpoints will appear here.</span></div>}</div></section></div>
              <div className="workspace-footnote"><span><Beaker size={13}/> Synthetic sample & calibration</span><span>Pixel pitch: {fmt(actualConfig.width_um/(actualConfig.nx-1)*1000,1)} nm · Sampling interval, not demonstrated spatial resolution</span></div>
            </div>
          </div>
        </>}

        {view === 'library' && <section className="card library-card"><div className="library-toolbar"><div><h2>Saved runs <span>{runs.length}</span></h2><p>Each acquisition retains settings, raw traces and its final status.</p></div><input aria-label="Search experiments" placeholder="Search by name, sample or run ID…" value={search} onChange={e => setSearch(e.target.value)}/></div><div className="table-scroll"><table><thead><tr><th>EXPERIMENT</th><th>METHOD / SAMPLE</th><th>ACQUIRED</th><th>STATUS</th><th>CREATED · BRUSSELS</th><th/></tr></thead><tbody>{runs.filter(r => `${r.config.name} ${r.id} ${r.config.surface}`.toLowerCase().includes(search.toLowerCase())).map(saved => <tr key={saved.id}><td><strong>{saved.config.name}</strong><small>{saved.id}</small></td><td>{MODES[saved.config.mode]}<small>{SURFACES[saved.config.surface]}</small></td><td>{String(saved.summary.completed ?? saved.recorded_points ?? 0)} / {pointCount({...DEFAULT_CONFIG,...saved.config})}</td><td><span className={`run-status ${saved.status}`}>{saved.status}</span></td><td>{dateText(saved.created_at)}</td><td className="run-actions"><button className="button secondary small" onClick={() => openRun(saved)}>Inspect <ArrowRight size={13}/></button><a aria-label={`Export ${saved.config.name} as CSV`} className="icon-button" href={`/api/runs/${saved.id}/export?format=csv`}><ArrowDownToLine size={16}/></a></td></tr>)}</tbody></table></div>{!runs.length && <div className="large-empty"><Database size={34}/><h3>Your first experiment starts here.</h3><p>Run a single force curve or scan a surface. Every run is saved automatically.</p><button className="button primary" onClick={newExperiment}><Play size={15}/> Set up an experiment</button></div>}</section>}

        {view === 'diagnostics' && <div className="diagnostics-grid"><section className="card diagnostics-card"><div className="panel-heading"><h2>Three stages, one motion owner</h2><ShieldCheck size={18}/></div><p className="section-description">The scan worker handles the approach sequence. Coarse and intermediate offsets are cleared before fine Z takes over.</p><div className="stage-sequence">{[{n:'01',name:'Coarse stage',value:live?.position.coarse_gap_nm,desc:'Long-range approach',icon:Move},{n:'02',name:'Intermediate stage',value:live?.position.intermediate_gap_nm,desc:'Reduce the remaining gap',icon:Layers},{n:'03',name:'Fine piezo',value:live?.position.z_nm,desc:'Contact & force feedback',icon:Crosshair}].map(stage => <div key={stage.n}><span className="sequence-number">{stage.n}</span><stage.icon size={22}/><h3>{stage.name}</h3><p>{stage.desc}</p><strong>{fmt(stage.value,0)} <small>nm</small></strong></div>)}</div><div className="manual-controls"><div><h3>Manual fine motion</h3><p>Available between experiments. XY motion requires a detached tip.</p></div><div className="jog-buttons"><button aria-label="Jog X negative" disabled={busy || live?.backend==='hardware' || state==='fault' || !connected || pending} onClick={() => jog('x_um',-.1)}><ArrowLeft size={17}/> X</button><button aria-label="Jog X positive" disabled={busy || live?.backend==='hardware' || state==='fault' || !connected || pending} onClick={() => jog('x_um',.1)}>X <ArrowRight size={17}/></button><button aria-label="Jog Y negative" disabled={busy || live?.backend==='hardware' || state==='fault' || !connected || pending} onClick={() => jog('y_um',-.1)}><ArrowDown size={17}/> Y</button><button aria-label="Jog Y positive" disabled={busy || live?.backend==='hardware' || state==='fault' || !connected || pending} onClick={() => jog('y_um',.1)}>Y <ArrowUp size={17}/></button><button disabled={busy || live?.backend==='hardware' || state==='fault' || !connected || pending} onClick={() => jog('z_nm',-10)}>Z −10 nm</button><button disabled={busy || live?.backend==='hardware' || state==='fault' || !connected || pending} onClick={() => jog('z_nm',10)}>Z +10 nm</button></div><button className="button secondary" disabled={busy || !connected || pending} onClick={() => control('retract')}><ArrowDown size={16}/> Retract tip</button></div></section><section className="card diagnostics-card"><div className="panel-heading"><h2>Fault scenarios</h2><TriangleAlert size={18}/></div><p className="section-description">Arm a scenario for the next experiment. The same acquisition guards handle simulated and future adapter faults.</p><fieldset disabled={busy || config.backend==='hardware'}><label className="field"><span>Next-run scenario</span><select aria-label="Fault scenario" value={config.fault} onChange={e => update('fault', e.target.value)}>{Object.entries(faultNames).map(([key,name]) => <option key={key} value={key}>{name}</option>)}</select></label><NumberField label="Trigger after progress" unit="%" value={config.fault_at_percent} min={0} max={95} step={5} onChange={v => update('fault_at_percent',v)}/><div className="field-grid"><NumberField label="Deflection noise" unit="nm" value={config.noise_nm} min={0} max={2} step={.05} onChange={v => update('noise_nm',v)}/><NumberField label="Vertical drift" unit="nm/s" value={config.drift_nm_s} min={0} max={.05} step={.001} onChange={v => update('drift_nm_s',v)}/></div><NumberField label="Random seed" value={config.seed} min={0} max={2147483647} onChange={v => update('seed',v)}/></fieldset><div className="scenario-note"><Beaker size={18}/><span>{config.fault === 'none' ? 'Normal acquisition is selected.' : `${faultNames[config.fault]} will trigger during the next run.`}</span></div><button className="button primary" onClick={newExperiment}>Continue to experiment <ArrowRight size={15}/></button><button className="button secondary" disabled={busy || !connected || pending} onClick={() => control('reset')}><RotateCcw size={15}/> Reset virtual instrument</button></section><section className="card diagnostics-card assumptions"><h2>What the model assumes</h2><div><span>Mechanical response</span><p>Hertz elastic contact with a phenomenological adhesive withdrawal branch. This is a synthetic approximation, not a fitted JKR or DMT model.</p></div><div><span>Thermal response</span><p>A lumped thermal RC model with parallel losses to the probe base, air and sample. It uses diffusive spreading resistance and synthetic sensor calibration.</p></div><div><span>Known limits</span><p>Probe shape convolution, atomic interactions, a distributed palladium sensor and ballistic heat transport are not quantitatively resolved. Hardware performance remains unvalidated.</p></div></section></div>}

        {view === 'guide' && <div className="guide-grid">{[{icon:Move,title:'Constant height and constant force',text:'Constant height holds Z at one measurement plane and maps cantilever bending. Constant force adjusts Z to maintain a normal-force setpoint and reconstructs height. Both lift between lines.'},{icon:Waves,title:'Force–distance and lateral force',text:'A force–distance curve ramps Z toward and away from the surface. Snap-in starts contact; adhesive pull-off ends it. Lateral-force microscopy measures cantilever torsion. Forward and retrace half-difference estimates friction while reducing slope crosstalk.'},{icon:Activity,title:'A force curve is a complete interaction',text:'Fine Z approaches the sample until the force setpoint is reached, holds for the configured dwell, then retracts. The recorded deflection describes loading and unloading. Adhesion keeps the tip attached briefly during withdrawal.'},{icon:Layers,title:'Two paths across the same surface',text:'Force volume measures a separate approach–retraction cycle at every pixel. Contact raster holds a force setpoint while moving along a line, then lifts before the return and next line. Each acquired point is saved before the scan continues.'},{icon:Thermometer,title:'Probe temperature is a measured channel',text:'The thermal sensor reports its own temperature. It is affected by the sample, contact resistance and heat losses. A temperature image of the sample requires additional calibration and an appropriate inverse model. Ground-truth channels show the synthetic sample separately.'},{icon:Zap,title:'Dwell time changes the answer',text:'Thermal time constant describes how quickly the probe responds. Short contact times can leave memory of the previous pixel. Change dwell and thermal time constant, then compare the raw thermal traces. Wall-time acceleration does not change simulated dynamics.'},{icon:ShieldCheck,title:'Faults produce explicit outcomes',text:'Excess force, lost optical signal and travel limits stop acquisition and request retraction. Communication loss leaves the position unverified. Reset reconstructs a fresh virtual instrument; it does not claim to recover physical hardware.'},{icon:Database,title:'Raw data stays with the experiment',text:'Runs are saved locally in SQLite. HDF5 exports separate measured channels from simulation truth. CSV packages include maps, individual curves and metadata. Select an acquired pixel to annotate its curve for a future labeled dataset.'}].map(item => <section className="card guide-card" key={item.title}><div className="guide-icon"><item.icon size={23}/></div><h2>{item.title}</h2><p>{item.text}</p></section>)}</div>}
        {view === 'diagnostics' && <HardwarePanel/>}
        {view === 'hardware' && <PhysicalControl/>}
      </main><footer className="app-footer"><span>SThJump Studio <i>·</i> A workspace for nanoscale questions.</span><span>Simulation first <i>·</i> Data stays on this computer</span></footer>
    </div>
  </div>;
}

createRoot(document.getElementById('root')!).render(<React.StrictMode><App/></React.StrictMode>);
