import { useEffect, useRef, useState } from 'react';
import { Cable, RefreshCw, ShieldCheck } from 'lucide-react';
import { api } from './api';
import { motorSteps, stepMoveBounds } from './motorControl';
import { PositionAligner } from './PositionAligner';
import type { AlignerReading } from './alignerData';
import { StrainGaugePanel } from './StrainGaugePanel';
import type { StrainReading, StrainController } from './StrainGaugePanel';
import './hardware.css';

type Axis = {id: string; controller:string; channel:number; unit: 'steps' | 'V'; minimum: number; maximum: number; max_increment: number; writable: boolean; write_lock_reason?:string|null; manual_voltage_readback_tolerance_v?:number|null; manual_voltage_settle_s?:number;nominal_steps_per_um?:number|null;motor_reference?:{backlash_steps:number}|null};
type VoltageAttempt = {axis:string;requested_voltage_v:number;before_voltage_v:number;reported_voltage_v:number|null;difference_v:number|null;tolerance_v?:number;outcome:string;detail:string|null};
type HardwareStatus = {library: string; library_version: string | null; enabled: boolean; configured: boolean; connected: boolean; fault: string | null; scan_active: boolean; hardware_scanning_available:boolean; manual_voltage_limit_v:number; last_voltage_attempt?:VoltageAttempt|null; controllers:(StrainController & {driver:string})[]; axes: Axis[]; events: string[]};
type Readings = {source: string; axes: {id: string; value: number; unit: string; readback_kind: string; status: string[]; selected_voltage_range_v?:number;voltage_source?:string[]}[]; detectors: Record<string, AlignerReading & {pid: Record<string, number>}>; strain_gauges?: Record<string, StrainReading>};

/** Select one physical channel and submit explicit native-unit commands within server-enforced limits. */
function PhysicalAxisCommands({status,readings,pending,command}:{status:HardwareStatus;readings:Readings|null;pending:boolean;command:(action:string,body?:unknown)=>Promise<boolean>}) {
  const [selected,setSelected]=useState(''),[value,setValue]=useState('');
  const axis=status.axes.find(a=>a.id===selected)??status.axes[0];
  if(!axis)return <div className="hardware-results"><h3>Motor and scanner channels</h3><p>No channels are mapped. Confirm the actuator models, controller serials and native limits before loading a writable profile. Strain-gauge readers and the optical detector are sensors, not positioning motors.</p></div>;
  const controller=status.controllers.find(c=>c.id===axis.controller),reading=readings?.axes.find(a=>a.id===axis.id);
  const voltage=axis.unit==='V',scale=!voltage?axis.nominal_steps_per_um:null,displayScale=scale??1;
  const bounds=stepMoveBounds(axis,reading?.value??0);
  const maximum=voltage?Math.min(axis.maximum,status.manual_voltage_limit_v):bounds.maximum/displayScale;
  const minimum=voltage?axis.minimum:bounds.minimum/displayScale;
  const unit=voltage?'V':scale?'µm':'steps';
  const referenceMissing=controller?.driver==='KinesisMotor'&&(!axis.motor_reference||!reading?.status.includes('homed')||!reading.status.includes('enabled'));
  const reason=!status.connected?'Connect controllers and read signals first.':status.fault?'Resolve the reported communication fault before moving.':status.scan_active?'A physical acquisition owns the controllers.':!axis.writable?(axis.write_lock_reason||'Read-only channel: its actuator mapping, travel limits and probe clearance must be verified before writes are enabled.'):!reading?'Read signals before sending a command.':referenceMissing?'Screw motor must be enabled and homed with its commissioned reference.':'';
  const numeric=Number(value),native=voltage?numeric:motorSteps(numeric,scale);
  const valid=value.trim()!==''&&Number.isFinite(native)&&numeric>=minimum&&numeric<=maximum&&(!voltage?native!==0&&native>=bounds.minimum&&native<=bounds.maximum:!!reading&&Math.abs(numeric-reading.value)<=axis.max_increment+1e-10);
  const nextMinimum=reading?Math.max(minimum,reading.value-axis.max_increment):minimum;
  const nextMaximum=reading?Math.min(maximum,reading.value+axis.max_increment):maximum;
  /** Fill a bounded target relative to the latest controller readback; sending remains explicit. */
  function prepareVoltage(direction:number) {
    if(reason||pending||!reading)return;
    setValue(Math.max(minimum,Math.min(maximum,reading.value+direction*axis.max_increment)).toFixed(12));
  }
  /** Fill one signed screw increment; only the separate Move button sends it. */
  function prepareMotor(direction:number) {
    if(reason||pending)return;
    setValue(String((direction<0?bounds.minimum:bounds.maximum)/displayScale));
  }
  /** Submit once; only a successful command triggers fresh physical readbacks. Never retry a failed write. */
  async function submit(event:React.FormEvent) {
    event.preventDefault();
    if(reason||pending||!valid)return;
    const success=await command(`axes/${axis.id}/${voltage?'voltage':'move'}`,voltage?{voltage_v:native}:{distance_steps:native});
    if(success){if(!voltage)setValue('');await command('readings');}
  }
  return <div className="hardware-results physical-axis-control"><h3>Move a motor or scanner</h3>
    <label className="field"><span>Physical channel</span><select aria-label="Physical motor or scanner" value={axis.id} disabled={pending||status.scan_active} onChange={e=>{setSelected(e.target.value);setValue('');}}>{status.axes.map(a=><option key={a.id} value={a.id}>{a.id.replaceAll('_',' ')} · {a.unit==='V'?'Fine scanner (piezo)':status.controllers.find(c=>c.id===a.controller)?.driver==='KinesisPiezoMotor'?'Piezo step motor':'Coarse screw motor'} · channel {a.channel}</option>)}</select></label>
    <div className="physical-axis-facts"><div><span>Controller</span><strong>{controller?.serial??'—'} · {controller?.driver.replace('Kinesis','')??'—'}</strong></div><div><span>Current readback</span><strong>{reading?`${reading.value.toFixed(voltage?3:0)} ${axis.unit}`:'Read signals'}</strong></div><div><span>Maximum change per command</span><strong>{axis.max_increment} {axis.unit}</strong></div></div>
    {voltage&&<p>Fine piezo scanner channel · manual command envelope: {minimum}–{maximum} V. Selected controller range: {reading?.selected_voltage_range_v??'—'} V. Input source: {reading?.voltage_source?.join(' + ')??'Read signals'}. Command voltage is not a measured displacement.</p>}
    {voltage&&axis.manual_voltage_readback_tolerance_v!=null&&<p>Manual verification waits {axis.manual_voltage_settle_s??0} s, then compares the controller reply within ±{axis.manual_voltage_readback_tolerance_v} V. This is a commissioned monitor tolerance for the displayed target range, not an independent voltage calibration.</p>}
    {!voltage&&<p>Commands use signed integer controller steps. Their distance and direction depend on the verified actuator calibration.</p>}
    {!voltage&&scale&&<p>Nominal position: {reading?(reading.value/scale).toFixed(3):'—'} µm. Maximum move: {(axis.max_increment/scale).toFixed(3)} µm. Distances use the actuator's nominal step scale and have not been independently calibrated.</p>}
    {!voltage&&axis.motor_reference&&<p>Every move checks homing, travel bounds, speed and backlash settings. The target keeps {axis.motor_reference.backlash_steps/displayScale} {unit} clearance from each travel boundary. Turning a rear knob manually invalidates the position reference; re-reference before further commands.</p>}
    <form className="hardware-axis" onSubmit={submit}><label className="field"><span>{voltage?'Requested absolute voltage (V)':`Relative motor move (${unit}${scale?', nominal':''})`}</span><input aria-label="Physical command value" type="number" required step={voltage||scale?'any':1} min={minimum} max={maximum} value={value} disabled={!!reason||pending} onChange={e=>setValue(e.target.value)}/></label><button className="button primary" disabled={!!reason||pending||!valid}>{voltage?'Set voltage':'Move motor'}</button></form>
    {!voltage&&reading&&<><div className="physical-targets"><button className="button secondary" disabled={!!reason||pending||minimum>=0||minimum>maximum} onClick={()=>prepareMotor(-1)}>Prepare −{axis.max_increment/displayScale} {unit}</button><button className="button secondary" disabled={!!reason||pending||maximum<=0||minimum>maximum} onClick={()=>prepareMotor(1)}>Prepare +{axis.max_increment/displayScale} {unit}</button></div><p>Allowed relative move: {minimum.toFixed(3)} to {maximum.toFixed(3)} {unit}. Prepare fills the field; press Move motor to apply it.{valid?` This sends ${native} controller steps.`:''}</p></>}
    {voltage&&reading&&<><div className="physical-targets"><button className="button secondary" disabled={!!reason||pending||reading.value<=minimum} onClick={()=>prepareVoltage(-1)}>Prepare −{axis.max_increment} V</button><button className="button secondary" disabled={!!reason||pending||reading.value>=maximum} onClick={()=>prepareVoltage(1)}>Prepare +{axis.max_increment} V</button></div><p>Next target: {nextMinimum.toFixed(4)}–{nextMaximum.toFixed(4)} V from the latest readback. Prepare fills the field; press Set voltage to apply it. Controller readbacks may be quantized, so use the latest value for each change.</p>{value.trim()!==''&&!valid&&!reason&&<p role="status">Enter a finite target within this interval, then press Set voltage.</p>}</>}
    {reason&&<p className="physical-readonly" role="status">{reason}</p>}
    <p>Commands leave the controller’s range, input source, enable state and feedback mode unchanged. Motor stop is a best-effort request; piezo voltage is held.</p>
  </div>;
}

/**
 * Display PyLabLib dependency/session status and explicitly requested hardware discovery,
 * connection, reads and manual commands. Keep controls disabled during a normal virtual
 * launch; reading this panel never enumerates USB by itself. Physical gateway state stays
 * separate from the simulated scan worker.
 */
export function HardwarePanel({dedicated=false}:{dedicated?:boolean}) {
  const [status, setStatus] = useState<HardwareStatus | null>(null);
  const [readings, setReadings] = useState<Readings | null>(null);
  const [devices, setDevices] = useState<{serial: string; description: string}[] | null>(null);
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);
  const [values, setValues] = useState<Record<string, string>>({});
  const [liveReadout, setLiveReadout] = useState(false);
  const [readAt, setReadAt] = useState<number | null>(null);
  const [readError, setReadError] = useState('');
  const pendingRef = useRef(false);
  const pollInFlight = useRef<Promise<void> | null>(null);
  /**
   * Read gateway metadata and session state from /hardware/status without loading the
   * driver, polling controllers or changing their outputs.
   */
  const refresh = () => api<HardwareStatus>('/hardware/status').then(setStatus);
  // Initial metadata read is passive; enumeration and connection require explicit button actions.
  useEffect(() => { refresh().catch(e => setError(e.message)); }, []);
  /** Timestamp physical replies for the grid; no simulator values or synthetic centre are substituted. */
  function acceptReadings(response: Readings) {
    setReadings(response); setReadAt(Date.now()); setReadError('');
  }
  // Live reads are opt-in. One request at a time; stop on a fault/disconnect/scan and on navigation.
  useEffect(() => {
    if (!liveReadout) return;
    if (!status?.connected || status.scan_active || status.fault) { setLiveReadout(false); return; }
    let disposed = false;
    let timer: ReturnType<typeof setTimeout>;
    /** Fetch a read-only snapshot after checking session ownership; never retry a failed hardware read. */
    async function poll() {
      if (disposed) return;
      if (!document.hidden && !pendingRef.current && !pollInFlight.current) {
        const request = (async () => {
          try {
            const session = await api<HardwareStatus>('/hardware/status');
            if (disposed) return;
            setStatus(session);
            if (!session.connected || session.scan_active || session.fault) { setLiveReadout(false); return; }
            if (pendingRef.current) return;
            const response = await api<Readings>('/hardware/readings', {method: 'POST'});
            if (!disposed) acceptReadings(response);
          } catch (error) {
            if (!disposed) {
              setReadError((error as Error).message); setLiveReadout(false);
              await refresh().catch(() => {});
            }
          }
        })();
        pollInFlight.current = request;
        await request;
        if (pollInFlight.current === request) pollInFlight.current = null;
      }
      if (!disposed) timer = setTimeout(poll, 2000);
    }
    timer = setTimeout(poll, 0);
    return () => { disposed = true; clearTimeout(timer); };
  }, [liveReadout, status?.connected, status?.scan_active, !!status?.fault]);
  /**
   * Send one explicit hardware API action, display returned discovery/readback data or an
   * error, and refresh session/fault state afterward. Disable concurrent UI submissions
   * while the request is pending. The Python gateway serializes and validates the actual
   * controller operations.
   */
  async function command(action: string, body?: unknown) {
    if (pendingRef.current) return false;
    pendingRef.current = true;
    setPending(true); setError('');
    if (action === 'disconnect') setLiveReadout(false);
    let success=false;
    try {
      // Finish the current read before an explicit command; polling cannot start another meanwhile.
      await pollInFlight.current;
      const response = await api<Readings & {devices?: {serial: string; description: string}[]}>(`/hardware/${action}`, {method: 'POST', ...(body ? {body: JSON.stringify(body)} : {})});
      if (response.source) acceptReadings(response);
      if (response.devices) setDevices(response.devices);
      if (action === 'disconnect') { setReadings(null); setReadAt(null); }
      success=true;
    } catch (e) { setError((e as Error).message); if (action === 'readings') { setReadError((e as Error).message); setLiveReadout(false); } }
    finally { await refresh().catch(() => {}); pendingRef.current = false; setPending(false); }
    return success;
  }
  const enabled = !!status?.enabled;
  return <section className="card diagnostics-card hardware-panel">
    <div className="panel-heading"><h2><Cable size={18}/> Thorlabs communication</h2><span className="hardware-badge">{status?.connected ? 'Controllers connected' : enabled ? 'Available · disconnected' : 'Physical connection disabled'}</span></div>
    <p className="section-description">{dedicated?'Connect to read the real controllers. Select a verified channel below to send one motor-step or piezo-voltage command.':'PyLabLib sends commands and reads replies from Thorlabs controllers. The workspace defaults to simulation. Physical scans become selectable only after controller connection and explicit acquisition calibration; the shared worker then owns all commands.'}</p>
    <div className="hardware-facts"><div><span>Communication library</span><strong>PyLabLib {status?.library_version || '· installation required'}</strong></div><div><span>Controller mapping</span><strong>{status?.configured ? 'Profile loaded' : 'Not configured'}</strong></div><div><span>{dedicated?'Manual voltage ceiling':'AFM simulation'}</span><strong>{dedicated?`${status?.manual_voltage_limit_v??15} V`:'Local physics model'}</strong></div></div>
    {!dedicated&&<div className="scenario-note"><ShieldCheck size={18}/><span>Thorlabs Kinesis simulates individual controllers through its own SDK. PyLabLib cannot connect to those simulated USB devices. A public EDU-AFM simulator interface has not been verified.</span></div>}
    <div className="button-row hardware-actions">
      <button className="button secondary" disabled={pending || !enabled || status?.scan_active} onClick={() => command('discover')}>Find controllers</button>
      <button className="button primary" disabled={pending || !enabled || !status?.configured || status?.connected} onClick={() => command('connect')}>Connect controllers</button>
      <button className="button secondary" disabled={pending || !status?.connected || status?.scan_active} onClick={() => command('readings')}>Read signals</button>
      <button className="button danger" disabled={pending || !status?.connected} onClick={() => command('stop')}>Request motor stop</button>
      <button className="button secondary" disabled={pending || !status?.connected || status?.scan_active} onClick={() => command('disconnect')}>Disconnect</button>
      <button className="icon-button" aria-label="Refresh communication status" disabled={pending} onClick={() => {setError(''); refresh().catch(e => setError(e.message));}}><RefreshCw size={16}/></button>
    </div>
    {!enabled && <p className="section-description">Simulation remains active. The hardware profile and launch option enable physical communication later; opening this page never searches for or connects to USB devices.</p>}
    {(error || status?.fault) && <p role="alert" className="hardware-error">{error || status?.fault}</p>}
    {status?.fault&&<p className="section-description">Read signals remains available for diagnosis. Reading does not clear the fault or permit another write.</p>}
    {dedicated && status?.controllers.some(controller => ['KinesisQuadDetector', 'KSG101'].includes(controller.driver)) && <div className="hardware-results">
      <div className="aligner-toolbar"><div><h3>Live sensor readouts</h3><p>Refreshes 2 s after each reply; pauses during commands and while this page is hidden.</p></div><button className="button secondary" disabled={!liveReadout && (pending || !status.connected || status.scan_active || !!status.fault)} onClick={() => {setReadError(''); setLiveReadout(value => !value);}}>{liveReadout ? 'Stop live readout' : 'Start live readout'}</button></div>
      {readError && <p className="aligner-read-error" role="alert">{readError}</p>}
      {status.controllers.some(controller => controller.driver === 'KSG101') && <><h3>Measured fine position · strain gauges</h3><p>KSG101 position relative to each sensor’s zero. Screw counters and piezo voltages are shown separately below. Independent displacement calibration is not established.</p><div className="strain-grid">{status.controllers.filter(controller => controller.driver === 'KSG101').map(controller => <StrainGaugePanel key={controller.id} controller={controller} reading={readings?.strain_gauges?.[controller.id]} readAt={readAt} live={liveReadout && !pending && !readError && !status.fault && status.connected} blocked={pending || !status.connected || status.scan_active || !!status.fault} zeroReady={!!readings && readings.axes.some(axis => axis.unit === 'V') && readings.axes.filter(axis => axis.unit === 'V').every(axis => Math.abs(axis.value) <= .01 && !axis.status.includes('closed_loop') && axis.voltage_source?.join() === 'software')} command={command}/>)}</div></>}
      {status.controllers.some(controller => controller.driver === 'KinesisQuadDetector') && <h3>Position aligner</h3>}
      {status.controllers.filter(controller => controller.driver === 'KinesisQuadDetector').map(controller => <PositionAligner key={controller.id} id={controller.id} serial={controller.serial} reading={readings?.detectors[controller.id]} readAt={readAt} live={liveReadout && !pending && !status.scan_active} connected={status.connected} error={readError || status.fault || ''}/>)}
    </div>}
    {status?.last_voltage_attempt&&<div className="hardware-results"><h3>Latest voltage request · {status.last_voltage_attempt.axis}</h3><div className="physical-axis-facts"><div><span>Requested target</span><strong>{status.last_voltage_attempt.requested_voltage_v.toFixed(6)} V</strong></div><div><span>Controller reported after request</span><strong>{status.last_voltage_attempt.reported_voltage_v===null?'Unavailable':`${status.last_voltage_attempt.reported_voltage_v.toFixed(6)} V`}</strong></div><div><span>Difference</span><strong>{status.last_voltage_attempt.difference_v===null?'Unavailable':`${status.last_voltage_attempt.difference_v.toFixed(6)} V`}</strong></div><div><span>Outcome</span><strong>{status.last_voltage_attempt.outcome.replaceAll('_',' ')}</strong></div></div><p>{status.last_voltage_attempt.detail||'Protocol readback agreement does not independently verify high voltage or stage displacement.'} This request record is retained across disconnect/reconnect until a new voltage request or service restart.</p></div>}
    {devices && <div className="hardware-results"><h3>Discovered controllers</h3>{devices.length ? devices.map(d => <p key={d.serial}>{d.serial} · {d.description}</p>) : <p>No controllers found.</p>}</div>}
    {readings && <div className="hardware-results"><h3>Controller replies</h3><p>Steps and commanded voltages do not establish calibrated tip displacement.</p><div className="table-scroll"><table><thead><tr><th>AXIS</th><th>VALUE</th><th>READBACK</th><th>STATUS</th></tr></thead><tbody>{readings.axes.map(a => <tr key={a.id}><td>{a.id}</td><td>{a.value} {a.unit}</td><td>{a.readback_kind.replaceAll('_', ' ')}</td><td>{a.status.join(', ') || 'No status flags'}</td></tr>)}</tbody></table></div>{Object.entries(readings.detectors).map(([id, d]) => <div key={id}><h3>{id} · {d.mode}</h3><p>{Object.entries(d.signals_v).map(([k,v]) => `${k}: ${typeof v === 'number' ? v.toFixed(4) : 'unavailable'} V`).join(' · ')}</p></div>)}</div>}
    {dedicated&&status&&<PhysicalAxisCommands status={status} readings={readings} pending={pending} command={command}/>}
    {!dedicated&&enabled && status?.connected && !status.scan_active && status.axes.some(a => a.writable) && <div className="hardware-results"><h3>Manual controller commands</h3><p>Use only after the profile's limits and probe clearance have been verified. These commands do not run force feedback.</p>{status.axes.filter(a => a.writable).map(axis => <form className="hardware-axis" key={axis.id} onSubmit={async e => { e.preventDefault(); const value = Number(values[axis.id]); const success=await command(`axes/${axis.id}/${axis.unit === 'V' ? 'voltage' : 'move'}`, axis.unit === 'V' ? {voltage_v:value} : {distance_steps:value}); if (success&&status.connected) await command('readings'); }}><label className="field"><span>{axis.id} · {axis.unit === 'V' ? 'absolute voltage' : 'relative steps'}</span><input type="number" required step={axis.unit === 'steps' ? 1 : 'any'} min={axis.unit === 'V' ? axis.minimum : -axis.max_increment} max={axis.unit === 'V' ? Math.min(axis.maximum,status.manual_voltage_limit_v) : axis.max_increment} value={values[axis.id] ?? ''} onChange={e => setValues({...values, [axis.id]:e.target.value})}/></label><button className="button secondary" disabled={pending || !!status.fault}>Send command</button></form>)}</div>}
  </section>;
}
