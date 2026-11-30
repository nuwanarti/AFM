import type { Config, Point } from './types';
import { isRaster } from './types';
import './lateral-channels.css';

export const LATERAL_CHANNELS = ['lateral_v','lateral_force_nn','friction_v','friction_nn'];
export type ChannelNotice = {title:string; text:string; action?:'setup'|'volts'};

/** Identify measured torsion and paired-friction channels by their stable identifiers. */
export const isLateralChannel = (channel:string) => LATERAL_CHANNELS.includes(channel);

/** Prepare compatible next-run settings without starting acquisition or changing its source. */
export function withLateralAcquisition(config:Config):Config {
  return {...config,mode:isRaster(config.mode)?config.mode:'constant_force',
    lateral_force:true,bidirectional:true,excitation_sweep:false};
}

/** Explain absent lateral data using recorded-run settings, independently of next-run edits.
 * Missing measurements or calibration never become zero-valued maps.
 */
export function lateralChannelNotice(channel:string,config:Config,points:Point[],options:{
  preview:boolean; busy:boolean; hasRun:boolean; lateralCalibration?:number|null;
}):ChannelNotice|null {
  if(!isLateralChannel(channel)) return null;
  const friction=channel.startsWith('friction_');
  if(!isRaster(config.mode) || !config.lateral_force) return {
    title:options.hasRun?'This run did not record lateral force':'Record lateral force to view this channel',
    text:'Choose Constant force or Constant height, enable Record lateral force (torsion), then start a new scan. Previously acquired data cannot gain a missing channel.',action:'setup'};
  if(friction && !config.bidirectional) return {
    title:'Friction requires forward and retrace',
    text:'Enable Record forward and retrace for the next lateral-force scan. Friction is calculated from paired sliding measurements.',action:'setup'};
  if(points.some(p=>p.valid && typeof p[channel]==='number' && Number.isFinite(p[channel]))) return null;
  if(config.backend==='hardware' && channel.endsWith('_nn') && options.lateralCalibration===null) return {
    title:'Lateral force calibration is missing',
    text:'The detector signal is available in volts. A measured lateral sensitivity is required to express it in nanonewtons.',action:'volts'};
  if(options.preview || !options.hasRun) return {
    title:'Ready for lateral-force acquisition',
    text:'Start the configured scan to acquire this channel. The sample preview contains only synthetic height and temperature.'};
  if(options.busy) return {
    title:friction?'Waiting for a forward/retrace pair':'Waiting for a lateral measurement',
    text:friction?'Friction appears after the retrace reaches an interior pixel. Initial and turnaround columns are excluded.':'Acquired lateral samples will appear as the scan progresses.'};
  return {title:'No valid samples for this channel',
    text:friction?'This run has no usable paired sliding measurements. Initial and turnaround columns have no friction estimate.':'This run retained no valid values for the selected lateral channel.'};
}

/** Display why a channel is empty and offer a reversible next-scan setup action. */
export function LateralChannelNotice({notice,nextReady,busy,onSetup,onVolts}:{
  notice:ChannelNotice; nextReady:boolean; busy:boolean; onSetup:()=>void; onVolts:()=>void;
}) {
  return <div className="lateral-channel-notice" role="status">
    <span className="channel-notice-symbol">↔</span><h3>{notice.title}</h3><p>{notice.text}</p>
    {notice.action==='setup' && (nextReady
      ? <p className="next-channel-ready">Next scan configured: lateral force + forward/retrace. Start a new scan to acquire the selected channel.</p>
      : <button className="button secondary" disabled={busy} onClick={onSetup}>Set up lateral-force scan</button>)}
    {notice.action==='setup' && busy && <small>Finish or stop the active scan before changing its acquisition settings.</small>}
    {notice.action==='volts' && <button className="button secondary" onClick={onVolts}>Show this channel in volts</button>}
  </div>;
}
