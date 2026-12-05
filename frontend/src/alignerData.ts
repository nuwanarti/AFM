export type AlignerReading = {
  signals_v: Record<string, number | undefined>;
  mode: string;
  coordinate_convention?: string;
};

/** Map detector difference voltages into a signed unit square; preserve clipping explicitly. */
export function alignerPoint(signals: AlignerReading['signals_v'] | undefined, range: number) {
  const x = signals?.xdiff, y = signals?.ydiff;
  if (typeof x !== 'number' || typeof y !== 'number' || !Number.isFinite(x) || !Number.isFinite(y)
      || !Number.isFinite(range) || range <= 0) return null;
  return {
    x: Math.max(-1, Math.min(1, x / range)),
    y: Math.max(-1, Math.min(1, y / range)),
    clipped: Math.abs(x) > range || Math.abs(y) > range,
  };
}

/** Format physical voltages without turning a missing or invalid reply into a zero reading. */
export function alignerVoltage(value: number | undefined) {
  return typeof value === 'number' && Number.isFinite(value) ? `${value.toFixed(4)} V` : 'Unavailable';
}
