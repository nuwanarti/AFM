import { useEffect, useState } from 'react';

export type StrainReading = {axis: string; position_um: number | null; full_scale_um: number; mode: string;
  zeroed: boolean; zeroing: boolean; valid: boolean; raw_counts: number; status_bits: string};
export type StrainController = {id: string; serial: string; sensor_axis?: string | null; sensor_zero_writes?: boolean};

/** Show a KSG101's measured fine position and reference state; zeroing remains an explicit separate action. */
export function StrainGaugePanel({controller, reading, readAt, live, blocked, zeroReady, command}: {
  controller: StrainController; reading?: StrainReading; readAt: number | null; live: boolean;
  blocked: boolean; zeroReady: boolean; command: (action: string, body?: unknown) => Promise<boolean>;
}) {
  const [acknowledged, setAcknowledged] = useState(false);
  const [now, setNow] = useState(Date.now);
  useEffect(() => {const timer = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(timer);}, []);
  const fresh = readAt !== null && now - readAt < 6000;
  const measured = reading?.position_um;
  const numeric = typeof measured === 'number' && Number.isFinite(measured);
  const state = !reading ? 'Read signals' : reading.zeroing ? 'Zeroing…' : !reading.zeroed ? 'N · Not zeroed'
    : reading.mode !== 'position' ? `Mode: ${reading.mode}` : 'Z · Zeroed';
  /** Clear the acknowledgement before submitting one guarded reference operation; never retry automatically. */
  async function zeroSensor() {
    if (!acknowledged || blocked || !zeroReady || !controller.sensor_zero_writes || !reading || reading.zeroing) return;
    setAcknowledged(false);
    await command(`sensors/${controller.id}/zero`, {re_reference: reading.zeroed});
  }
  return <article className="strain-card" aria-label={`${controller.sensor_axis?.toUpperCase()} strain-gauge sensor`}>
    <div className="aligner-heading"><div><h4>{controller.sensor_axis?.toUpperCase()} · KSG101</h4><span>{controller.serial}</span></div><span className={`aligner-state ${reading?.valid && live ? 'current' : ''}`}>{state}</span></div>
    <div className={`strain-position ${!reading?.valid ? 'unreferenced' : ''}`}>{numeric ? measured.toFixed(4) : '—'} <small>µm</small></div>
    <p>{numeric ? `${(measured * 1000).toFixed(1)} nm · ` : ''}{reading?.valid ? 'Sensor-reported position' : 'Position not referenced/available'}</p>
    <p>Range: {reading ? `${reading.full_scale_um} µm` : '—'} · {readAt && !fresh ? 'Stale reading' : live && fresh ? 'Live readout' : 'Last reading'}{readAt ? ` · ${new Date(readAt).toLocaleTimeString()}` : ''}</p>
    {controller.sensor_zero_writes && <div className="strain-zero"><label><input type="checkbox" aria-label={`Acknowledge zero ${controller.sensor_axis?.toUpperCase()} sensor`} checked={acknowledged} disabled={blocked || !zeroReady || !reading || reading.zeroing} onChange={event => setAcknowledged(event.target.checked)}/> {reading?.zeroed ? 'Replace the existing sensor zero reference.' : 'Establish this sensor’s zero reference.'}</label><button className="button secondary" disabled={!acknowledged || blocked || !zeroReady || !reading || reading.zeroing || reading.mode !== 'position'} onClick={zeroSensor}>{reading?.zeroed ? 'Re-zero' : 'Zero'} {controller.sensor_axis?.toUpperCase()} sensor</button><p>Requires stationary motors and all piezos at 0 V, open loop, software input. Zeroing does not move the stage or home a screw motor.</p></div>}
  </article>;
}
