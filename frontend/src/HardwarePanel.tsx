import { useEffect, useState } from 'react';
import { Cable, RefreshCw, ShieldCheck } from 'lucide-react';
import { api } from './api';
import './hardware.css';

type Axis = {id: string; unit: 'steps' | 'V'; minimum: number; maximum: number; max_increment: number; writable: boolean};
type HardwareStatus = {library: string; library_version: string | null; enabled: boolean; configured: boolean; connected: boolean; fault: string | null; scan_active: boolean; hardware_scanning_available:boolean; axes: Axis[]; events: string[]};
type Readings = {source: string; axes: {id: string; value: number; unit: string; readback_kind: string; status: string[]}[]; detectors: Record<string, {signals_v: Record<string, number>; mode: string; pid: Record<string, number>}>};

/**
 * Display PyLabLib dependency/session status and explicitly requested hardware discovery,
 * connection, reads and manual commands. Keep controls disabled during a normal virtual
 * launch; reading this panel never enumerates USB by itself. Physical gateway state stays
 * separate from the simulated scan worker.
 */
export function HardwarePanel() {
  const [status, setStatus] = useState<HardwareStatus | null>(null);
  const [readings, setReadings] = useState<Readings | null>(null);
  const [devices, setDevices] = useState<{serial: string; description: string}[] | null>(null);
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);
  const [values, setValues] = useState<Record<string, string>>({});
  /**
   * Read gateway metadata and session state from /hardware/status without loading the
   * driver, polling controllers or changing their outputs.
   */
  const refresh = () => api<HardwareStatus>('/hardware/status').then(setStatus);
  // Initial metadata read is passive; enumeration and connection require explicit button actions.
  useEffect(() => { refresh().catch(e => setError(e.message)); }, []);
  /**
   * Send one explicit hardware API action, display returned discovery/readback data or an
   * error, and refresh session/fault state afterward. Disable concurrent UI submissions
   * while the request is pending. The Python gateway serializes and validates the actual
   * controller operations.
   */
  async function command(action: string, body?: unknown) {
    setPending(true); setError('');
    try {
      const response = await api<Readings & {devices?: {serial: string; description: string}[]}>(`/hardware/${action}`, {method: 'POST', ...(body ? {body: JSON.stringify(body)} : {})});
      if (response.source) setReadings(response);
      if (response.devices) setDevices(response.devices);
      if (action === 'disconnect') setReadings(null);
    } catch (e) { setError((e as Error).message); }
    finally { await refresh().catch(() => {}); setPending(false); }
  }
  const enabled = !!status?.enabled;
  return <section className="card diagnostics-card hardware-panel">
    <div className="panel-heading"><h2><Cable size={18}/> Thorlabs communication</h2><span className="hardware-badge">{status?.connected ? 'Controllers connected' : enabled ? 'Available · disconnected' : 'Physical connection disabled'}</span></div>
    <p className="section-description">PyLabLib sends commands and reads replies from Thorlabs controllers. The workspace defaults to simulation. Physical scans become selectable only after controller connection and explicit acquisition calibration; the shared worker then owns all commands.</p>
    <div className="hardware-facts"><div><span>Communication library</span><strong>PyLabLib {status?.library_version || '· installation required'}</strong></div><div><span>Controller mapping</span><strong>{status?.configured ? 'Profile loaded' : 'Not configured'}</strong></div><div><span>AFM simulation</span><strong>Local physics model</strong></div></div>
    <div className="scenario-note"><ShieldCheck size={18}/><span>Thorlabs Kinesis simulates individual controllers through its own SDK. PyLabLib cannot connect to those simulated USB devices. A public EDU-AFM simulator interface has not been verified.</span></div>
    <div className="button-row hardware-actions">
      <button className="button secondary" disabled={pending || !enabled || status?.scan_active} onClick={() => command('discover')}>Find controllers</button>
      <button className="button primary" disabled={pending || !enabled || !status?.configured || status?.connected} onClick={() => command('connect')}>Connect controllers</button>
      <button className="button secondary" disabled={pending || !status?.connected || !!status?.fault || status?.scan_active} onClick={() => command('readings')}>Read signals</button>
      <button className="button danger" disabled={pending || !status?.connected} onClick={() => command('stop')}>Request motor stop</button>
      <button className="button secondary" disabled={pending || !status?.connected || status?.scan_active} onClick={() => command('disconnect')}>Disconnect</button>
      <button className="icon-button" aria-label="Refresh communication status" disabled={pending} onClick={() => {setError(''); refresh().catch(e => setError(e.message));}}><RefreshCw size={16}/></button>
    </div>
    {!enabled && <p className="section-description">Simulation remains active. The hardware profile and launch option enable physical communication later; opening this page never searches for or connects to USB devices.</p>}
    {(error || status?.fault) && <p role="alert" className="hardware-error">{error || status?.fault}</p>}
    {devices && <div className="hardware-results"><h3>Discovered controllers</h3>{devices.length ? devices.map(d => <p key={d.serial}>{d.serial} · {d.description}</p>) : <p>No controllers found.</p>}</div>}
    {readings && <div className="hardware-results"><h3>Controller replies</h3><p>Steps and commanded voltages do not establish calibrated tip displacement.</p><div className="table-scroll"><table><thead><tr><th>AXIS</th><th>VALUE</th><th>READBACK</th><th>STATUS</th></tr></thead><tbody>{readings.axes.map(a => <tr key={a.id}><td>{a.id}</td><td>{a.value} {a.unit}</td><td>{a.readback_kind.replaceAll('_', ' ')}</td><td>{a.status.join(', ') || 'No status flags'}</td></tr>)}</tbody></table></div>{Object.entries(readings.detectors).map(([id, d]) => <div key={id}><h3>{id} · {d.mode}</h3><p>{Object.entries(d.signals_v).map(([k,v]) => `${k}: ${v.toFixed(4)} V`).join(' · ')}</p></div>)}</div>}
    {enabled && status?.connected && !status.scan_active && status.axes.some(a => a.writable) && <div className="hardware-results"><h3>Manual controller commands</h3><p>Use only after the profile's limits and probe clearance have been verified. These commands do not run force feedback.</p>{status.axes.filter(a => a.writable).map(axis => <form className="hardware-axis" key={axis.id} onSubmit={async e => { e.preventDefault(); const value = Number(values[axis.id]); await command(`axes/${axis.id}/${axis.unit === 'V' ? 'voltage' : 'move'}`, axis.unit === 'V' ? {voltage_v:value} : {distance_steps:value}); if (status.connected) await command('readings'); }}><label className="field"><span>{axis.id} · {axis.unit === 'V' ? 'absolute voltage' : 'relative steps'}</span><input type="number" required step={axis.unit === 'steps' ? 1 : 'any'} min={axis.unit === 'V' ? axis.minimum : -axis.max_increment} max={axis.unit === 'V' ? axis.maximum : axis.max_increment} value={values[axis.id] ?? ''} onChange={e => setValues({...values, [axis.id]:e.target.value})}/></label><button className="button secondary" disabled={pending || !!status.fault}>Send command</button></form>)}</div>}
  </section>;
}
