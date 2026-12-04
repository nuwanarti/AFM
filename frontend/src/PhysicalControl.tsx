import { HardwarePanel } from './HardwarePanel';

/** Present real controller commands separately from both simulated positioning interfaces. */
export function PhysicalControl() {
  return <div className="physical-workspace">
    <section className="card physical-reference"><h2>Voltage and motion limits</h2><div className="physical-reference-grid">
      <div><strong>15 V manual ceiling by default</strong><p>The backend rejects larger manual piezo commands, even when a controller or axis supports more. A verified profile may impose a lower ceiling.</p></div>
      <div><strong>75 V for the documented MAX311D stage</strong><p>The AFM manual rules out 100/150 V ranges for that stage. Its rating must be checked against the installed stage model. The ±15 V controller supply is a separate electrical specification.</p></div>
      <div><strong>Verified channels before motion</strong><p>KPZ101 modules drive piezos. KSG101 modules measure displacement, and KPA101 reads the optical detector. A screw motor needs its own actuator model, channel, direction and native travel limits.</p></div>
    </div><p>Reference: Thorlabs EDU-AFM manual, section 6.6.1, printed page 52; KPZ101 controller specifications. Software voltage bounds do not establish tip clearance.</p></section>
    <HardwarePanel dedicated/>
  </div>;
}
