import { HardwarePanel } from './HardwarePanel';

/** Present real controller commands separately from both simulated positioning interfaces. */
export function PhysicalControl() {
  return <div className="physical-workspace">
    <section className="card physical-reference"><h2>Voltage and motion limits</h2><div className="physical-reference-grid">
      <div><strong>15 V manual ceiling by default</strong><p>The backend rejects larger manual piezo commands, even when a controller or axis supports more. A verified profile may impose a lower ceiling.</p></div>
      <div><strong>NanoMax 300 · 75 V nominal piezo limit</strong><p>The NanoMax manual specifies 75 V for the piezo drives. This app uses the lower manual ceiling shown here. The ±15 V supply rails are a separate electrical specification.</p></div>
      <div><strong>DRV208 screws and fine piezos</strong><p>DRV208 screw actuators use step commands through a stepper controller. KPZ101 modules drive the fine piezos. KSG101 modules and KPA101 are sensors. Screw channels need their own axis mapping and travel limits.</p></div>
    </div><p>Reference: <a href="https://thin01mstroc282prod.dxcloud.episerver.net/globalassets/items/m/md/mdt/mdt630b/10997-d02.pdf" target="_blank" rel="noreferrer">Thorlabs NanoMax 300 manual</a>, section 6.1; KPZ101 controller specifications. Software voltage bounds do not establish tip clearance. Recheck clearance before reinstalling a cantilever or sample.</p></section>
    <HardwarePanel dedicated/>
  </div>;
}
