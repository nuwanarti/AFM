import { Activity, ArrowDownUp, Check, Move, Waves } from 'lucide-react';
import type { Config } from './types';
import { isRaster } from './types';
import './methods.css';

type Props = {config: Config; setConfig: (next: Config) => void; hardwareReady: boolean; hardwareSpring?: number};

/** Configure the webpage's contact methods; physical selection remains explicitly gated. */
export function MethodSettings({config,setConfig,hardwareReady,hardwareSpring}:Props) {
  /** Preserve shared settings while clearing channel options invalid for a new strategy. */
  const choose = (mode: Config['mode']) => setConfig({...config,mode,
    excitation_sweep: !isRaster(mode) && mode!=='force_distance' && config.excitation_sweep,
    lateral_force:isRaster(mode) && config.lateral_force,
    bidirectional:isRaster(mode) && config.bidirectional});
  /** A physical run uses wall timing and no simulated faults or unavailable heater excitation. */
  const backend = (value: Config['backend']) => setConfig({...config,backend:value,
    ...(value==='hardware' ? {speed:1,thermal_mode:'passive',excitation_sweep:false,fault:'none',spring_constant_n_m:hardwareSpring ?? config.spring_constant_n_m} : {})});
  return <>
    <label className="field"><span>Acquisition source</span><select aria-label="Acquisition source" value={config.backend} onChange={e=>backend(e.target.value as Config['backend'])}><option value="simulation">AFM simulator</option><option value="hardware" disabled={!hardwareReady}>Thorlabs · calibrated connector</option></select></label>
    <div className="field"><span>Acquisition method</span><div className="mode-options">{[
      {value:'constant_force',name:'Constant force',desc:'Adjust Z to hold normal force',icon:Move},
      {value:'constant_height',name:'Constant height',desc:'Hold Z; record bending changes',icon:ArrowDownUp},
      {value:'force_distance',name:'Force–distance',desc:'Position ramp; snap-in and pull-off',icon:Waves},
      {value:'force_volume',name:'Force volume',desc:'Approach and retract at each pixel',icon:Activity},
      {value:'single_curve',name:'Force-controlled curve',desc:'Setpoint, dwell and retraction',icon:Activity},
    ].map(method=><button type="button" key={method.value} className={config.mode===method.value || (config.mode==='contact_raster' && method.value==='constant_force') ? 'selected':''} onClick={()=>choose(method.value as Config['mode'])}><method.icon size={18}/><span><strong>{method.name}</strong><small>{method.desc}</small></span><i>{config.mode===method.value && <Check size={10}/>}</i></button>)}</div></div>
    {isRaster(config.mode) && <div className="method-options">
      <label className="check-field"><input aria-label="Record lateral force" type="checkbox" checked={config.lateral_force} onChange={e=>setConfig({...config,lateral_force:e.target.checked,bidirectional:e.target.checked || config.bidirectional})}/>Record lateral force (torsion)</label>
      <label className="check-field"><input aria-label="Record retrace" type="checkbox" checked={config.bidirectional} onChange={e=>setConfig({...config,bidirectional:e.target.checked})}/>Record forward and retrace</label>
      {config.lateral_force && <p>Keep both directions to inspect friction half-difference alongside raw torsion.</p>}
      {config.mode==='constant_height' && <p>Z is fixed during measurements. A loss of contact is recorded; the normal-force limit remains active.</p>}
    </div>}
    {config.mode==='force_distance' && <div className="method-options"><div className="field-grid"><label className="field"><span>Ramp start (nm)</span><input aria-label="Ramp start" type="number" min={-400} max={-5} step={1} value={config.curve_start_nm} onChange={e=>setConfig({...config,curve_start_nm:+e.target.value})}/></label><label className="field"><span>Ramp end (nm)</span><input aria-label="Ramp end" type="number" min={1} max={100} step={1} value={config.curve_end_nm} onChange={e=>setConfig({...config,curve_end_nm:+e.target.value})}/></label></div><p>Displacement is relative to a guarded contact reference. The recorded ramp has no normal-force feedback.</p></div>}
    <div className="field-grid"><label className="field"><span>Origin X (µm)</span><input aria-label="Origin X" type="number" min={-10} max={10} step={.1} value={config.origin_x_um} onChange={e=>setConfig({...config,origin_x_um:+e.target.value})}/></label><label className="field"><span>Origin Y (µm)</span><input aria-label="Origin Y" type="number" min={-10} max={10} step={.1} value={config.origin_y_um} onChange={e=>setConfig({...config,origin_y_um:+e.target.value})}/></label></div>
  </>;
}
