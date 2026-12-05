import { useEffect, useState } from 'react';
import { alignerPoint, alignerVoltage } from './alignerData';
import type { AlignerReading } from './alignerData';

/** Display measured KPA101 X/Y differences on a centred voltage grid without issuing commands. */
export function PositionAligner({id, serial, reading, readAt, live, connected, error}: {
  id: string; serial: string; reading?: AlignerReading; readAt: number | null;
  live: boolean; connected: boolean; error: string;
}) {
  const [range, setRange] = useState(.1);
  const [now, setNow] = useState(Date.now);
  // Advance the freshness label even when no new replies arrive; retain the last measured marker.
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  const point = alignerPoint(reading?.signals_v, range);
  const age = readAt === null ? null : Math.max(0, Math.floor((now - readAt) / 1000));
  const fresh = point !== null && age !== null && age < 6 && connected && !error;
  const current = fresh && live;
  const state = !point ? 'No valid X/Y reading' : !connected ? 'Disconnected · last reading'
    : error ? 'Read failed · last reading' : !fresh ? 'Stale reading' : live ? 'Live reading' : 'Last reading';
  const signals = reading?.signals_v;
  return <article className="aligner-display" aria-label={`Position aligner ${id}`}>
    <div className="aligner-heading"><div><h4>KPA101 · {serial}</h4><span>{id.replaceAll('_', ' ')} · {reading?.mode ?? 'Mode not read'}</span></div>
      <label className="field"><span>Grid range</span><select aria-label={`Aligner grid range ${id}`} value={range} onChange={event => setRange(Number(event.target.value))}>
        {[.02, .1, 1, 10].map(value => <option key={value} value={value}>±{value} V</option>)}
      </select></label>
    </div>
    <div className="aligner-layout">
      <div className="aligner-plot">
        <svg viewBox="0 0 400 380" role="img" aria-label={`Detector difference grid: X ${alignerVoltage(signals?.xdiff)}, Y ${alignerVoltage(signals?.ydiff)}. ${state}.${point?.clipped ? ' Outside selected range.' : ''}`}>
          <title>Detector X/Y difference voltages</title>
          <rect x="56" y="28" width="288" height="288" rx="4" fill="#fafcfb" stroke="#cfdad4"/>
          {Array.from({length: 7}, (_, index) => 92 + index * 36).map(position => <g key={position} className="aligner-grid-lines">
            <line x1={position} x2={position} y1="28" y2="316"/>
            <line x1="56" x2="344" y1={position - 28} y2={position - 28}/>
          </g>)}
          <path d="M56 172H344 M200 28V316" className="aligner-axes"/>
          <path d="M190 172H210 M200 162V182" className="aligner-centre"/>
          <g className="aligner-tick-labels">
            <text x="56" y="337" textAnchor="middle">−{range}</text><text x="200" y="337" textAnchor="middle">0</text><text x="344" y="337" textAnchor="middle">+{range}</text>
            <text x="47" y="32" textAnchor="end">+{range}</text><text x="47" y="176" textAnchor="end">0</text><text x="47" y="320" textAnchor="end">−{range}</text>
            <text x="200" y="365" textAnchor="middle">X difference (V)</text><text x="16" y="172" textAnchor="middle" transform="rotate(-90 16 172)">Y difference (V)</text>
          </g>
          {point && <g className={`aligner-marker ${current ? 'current' : 'last'}`} data-clipped={point.clipped}>
            <line x1="200" y1="172" x2={200 + point.x * 144} y2={172 - point.y * 144}/>
            <circle cx={200 + point.x * 144} cy={172 - point.y * 144} r="8"/>
            <circle cx={200 + point.x * 144} cy={172 - point.y * 144} r="2" className="aligner-marker-core"/>
          </g>}
          {!point && <text x="200" y="214" textAnchor="middle" className="aligner-empty">Read signals to show the detector</text>}
        </svg>
        <div className="aligner-legend"><span><i className="aligner-centre-key">+</i> Zero difference</span><span><i className={`aligner-dot ${current ? '' : 'last'}`}/> {current ? 'Measured X/Y' : 'Last measured X/Y'}</span></div>
      </div>
      <div className="aligner-details">
        <span className={`aligner-state ${current ? 'current' : ''}`}>{state}</span>
        <dl><div><dt>X difference</dt><dd>{alignerVoltage(signals?.xdiff)}</dd></div><div><dt>Y difference</dt><dd>{alignerVoltage(signals?.ydiff)}</dd></div><div><dt>SUM · total light signal</dt><dd>{alignerVoltage(signals?.sum)}</dd></div></dl>
        <p>{readAt === null ? 'Press Read signals or start the live readout.' : `Received ${new Date(readAt).toLocaleTimeString()} · ${age ?? 0} s ago`}</p>
        {point?.clipped && <p className="aligner-clipped" role="status">Outside ±{range} V. The marker is clipped to the grid edge; choose a wider range.</p>}
        <p>These are detector voltages, not stage displacement. Small X/Y differences alone do not establish alignment; check SUM and the optical setup.</p>
        <p className="aligner-convention">Positive X → right · positive Y → up. Uses the API’s PyLabLib X convention; camera orientation can differ.</p>
      </div>
    </div>
  </article>;
}
