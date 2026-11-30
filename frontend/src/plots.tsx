import { useEffect, useRef } from 'react';
import type { Point, Trace } from './types';

const stops = [[22, 51, 66], [40, 98, 112], [108, 153, 143], [205, 189, 132], [251, 229, 168]];
/**
 * Clamp a normalized scalar and interpolate neighboring palette stops to return an RGB
 * display color. This changes presentation only, not measurement values.
 */
export function colorAt(t: number) {
  const position = Math.max(0, Math.min(.9999, t)) * (stops.length - 1), i = Math.floor(position), f = position - i;
  return `rgb(${stops[i].map((v, k) => Math.round(v + (stops[i + 1][k] - v) * f)).join(',')})`;
}

/**
 * Find the numeric range of the chosen channel across valid points. Supply a nonzero
 * default span for empty or constant data so map color normalization cannot divide by
 * zero.
 */
export function limits(points: Point[], channel: string) {
  const values = points.filter(p => p.valid && typeof p[channel] === 'number').map(p => Number(p[channel]));
  if (!values.length) return [0, 1];
  const low = Math.min(...values), high = Math.max(...values);
  return [low, high - low < 1e-8 ? low + 1 : high];
}

/**
 * Draw a selected channel as a responsive 2D pixel map or an isometric 3D mesh. Highlight
 * the current/selected pixel, redraw on resize or data changes, and translate 2D clicks
 * into point-selection callbacks. Unmeasured cells remain empty.
 */
export function SurfaceMap({ points, nx, ny, channel, threeD, onSelect, currentIndex, selectedIndex }: {
  points: Point[]; nx: number; ny: number; channel: string; threeD: boolean;
  onSelect: (point: Point) => void; currentIndex?: number; selectedIndex?: number;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  // Rebind drawing to the current data and disconnect the old resize observer on cleanup.
  useEffect(() => {
    const element = canvas.current!;
    /**
     * Resize the canvas for its display size and device-pixel ratio, normalize valid
     * channel data, then paint the map or mesh, axes and selection marker. The
     * ResizeObserver reuses this function when the panel changes size.
     */
    const draw = () => {
      const w = element.clientWidth, h = element.clientHeight, scale = devicePixelRatio || 1;
      element.width = w * scale; element.height = h * scale;
      const ctx = element.getContext('2d')!; ctx.scale(scale, scale); ctx.clearRect(0, 0, w, h);
      const [min, max] = limits(points, channel), margin = 28;
      const cells = new Map(points.filter(p => p.valid).map(p => [p.row * nx + p.col, p]));
      if (threeD) {
        /**
         * Project normalized X, Y and channel height into isometric canvas coordinates for
         * the 3D view. This projection is a visualization transform, not scanner
         * positioning.
         */
        const xy = (x: number, y: number, z: number) => [w / 2 + (x - y) * w * .31, h * .25 + (x + y) * h * .26 - z * h * .30];
        ctx.strokeStyle = '#dfe4dc'; ctx.lineWidth = 1;
        for (let i = 0; i <= 10; i++) for (const flip of [false, true]) {
          const a = flip ? xy(0, i / 10, 0) : xy(i / 10, 0, 0), b = flip ? xy(1, i / 10, 0) : xy(i / 10, 1, 0);
          ctx.beginPath(); ctx.moveTo(...a as [number, number]); ctx.lineTo(...b as [number, number]); ctx.stroke();
        }
        for (let row = 0; row < ny - 1; row++) for (let col = 0; col < nx - 1; col++) {
          const quad = [cells.get(row * nx + col), cells.get(row * nx + col + 1), cells.get((row + 1) * nx + col + 1), cells.get((row + 1) * nx + col)];
          if (quad.some(p => !p || typeof p[channel] !== 'number')) continue;
          ctx.beginPath();
          quad.forEach((p, i) => { const point = p!, z = (Number(point[channel]) - min) / (max - min); const [x, y] = xy(point.col / (nx - 1), point.row / (ny - 1), z); if (!i) ctx.moveTo(x, y); else ctx.lineTo(x, y); });
          ctx.closePath(); ctx.fillStyle = colorAt(quad.reduce((sum, p) => sum + (Number(p![channel]) - min) / (max - min), 0) / 4); ctx.fill();
          ctx.strokeStyle = 'rgba(24,49,54,.13)'; ctx.lineWidth = .45; ctx.stroke();
        }
        ctx.fillStyle = '#738078'; ctx.font = '11px system-ui'; ctx.fillText('X', w * .79, h * .55); ctx.fillText('Y', w * .19, h * .55);
        return;
      }
      const pw = w - margin * 2, ph = h - margin * 2;
      ctx.fillStyle = '#e8ebe5'; ctx.fillRect(margin, margin, pw, ph);
      for (const p of cells.values()) {
        if (typeof p[channel] !== 'number') continue;
        ctx.fillStyle = colorAt((Number(p[channel]) - min) / (max - min));
        ctx.fillRect(margin + p.col * pw / nx, margin + (ny - 1 - p.row) * ph / ny, pw / nx + .5, ph / ny + .5);
      }
      const selection = points.find(p => p.idx === selectedIndex) || points.find(p => p.idx === currentIndex);
      if (selection) {
        const x = margin + (selection.col + .5) * pw / nx, y = margin + (ny - .5 - selection.row) * ph / ny;
        ctx.strokeStyle = '#fff'; ctx.lineWidth = 1.5; ctx.beginPath(); ctx.arc(x, y, Math.min(12, Math.max(4, pw / nx / 2)), 0, Math.PI * 2); ctx.stroke();
        ctx.strokeStyle = '#193a3d'; ctx.lineWidth = .75; ctx.beginPath(); ctx.arc(x, y, Math.min(14, Math.max(6, pw / nx / 2 + 2)), 0, Math.PI * 2); ctx.stroke();
      }
      ctx.strokeStyle = '#d5dbd1'; ctx.strokeRect(margin, margin, pw, ph);
      ctx.fillStyle = '#839087'; ctx.font = '10px system-ui'; ctx.fillText('0', margin - 12, h - margin + 4);
      ctx.fillText('Y', margin - 15, margin + 6); ctx.fillText('X', w - margin - 2, h - 8);
    };
    // First paint immediately, then repaint when the map panel changes size.
    const resize = new ResizeObserver(draw); resize.observe(element); draw();
    return () => resize.disconnect();
  }, [points, nx, ny, channel, threeD, currentIndex, selectedIndex]);
  return <canvas ref={canvas} className={`surface-canvas ${threeD ? 'is-3d' : ''}`} aria-label="Sample surface map" role="img" onClick={event => {
    if (threeD) return;
    const rect = event.currentTarget.getBoundingClientRect(), mx = event.clientX - rect.left - 28, my = event.clientY - rect.top - 28;
    if (mx < 0 || my < 0 || mx >= rect.width - 56 || my >= rect.height - 56) return;
    const col = Math.floor(mx / (rect.width - 56) * nx), row = ny - 1 - Math.floor(my / (rect.height - 56) * ny);
    const point = points.find(p => p.col === col && p.row === row); if (point) onSelect(point);
  }} />;
}

/** Plot raw force, thermal or lateral signals without converting absent sensors into zero.
 * Reference seeks are excluded from distance ramps. Missing channel/axis values
 * break a path rather than bridging an unavailable measurement interval.
 */
export function CurvePlot({ trace, kind='force', xAxis='z_nm', setpoint=3 }: {
  trace:Trace[]; kind?:'force'|'thermal'|'lateral'; xAxis?:string; setpoint?:number;
}) {
  const channel=kind==='thermal'?'probe_temperature_c':kind==='lateral'?'lateral_v':'force_nn';
  const axis=kind==='force'?xAxis:'time_s';
  const base=trace.filter(p=>p.phase!=='contact reference');
  const available=base.filter(p=>typeof p[channel]==='number' && Number.isFinite(p[channel]) && typeof p[axis]==='number' && Number.isFinite(p[axis]));
  const w=480,h=174,left=48,right=15,top=12,bottom=30;
  const offset=axis==='time_s'?(available[0]?.time_s??0):0;
  const xs=available.map(p=>Number(p[axis])-offset),ys=available.map(p=>Number(p[channel]));
  let minX=xs.length?Math.min(...xs):-1,maxX=xs.length?Math.max(...xs):1;
  let minY=ys.length?Math.min(...ys):-1,maxY=ys.length?Math.max(...ys):1;
  if(maxX===minX)maxX+=1;
  const padding=Math.max((maxY-minY)*.14,kind==='thermal'?.02:kind==='lateral'?.001:.2);
  minY-=padding;maxY+=padding;
  /** Transform an axis value into the SVG coordinate inside the plot margins. */
  const px=(v:number)=>left+(v-minX)/(maxX-minX)*(w-left-right);
  /** Invert the vertical coordinate so increasing measured values plot upward. */
  const py=(v:number)=>h-bottom-(v-minY)/(maxY-minY)*(h-top-bottom);
  /** Assign trace phases to visual groups while retaining their original raw labels. */
  const group=(p:Trace)=>p.phase==='retract'?'retract':p.phase==='excitation sweep'?'sweep':'approach';
  /** Split paths at missing samples and phase boundaries to preserve acquisition gaps. */
  const path=(phase:string)=>{
    let connected=false;
    return base.map(p=>{
      if(group(p)!==phase || typeof p[channel]!=='number' || !Number.isFinite(p[channel]) || typeof p[axis]!=='number' || !Number.isFinite(p[axis])){connected=false;return '';}
      const command=connected?'L':'M';connected=true;
      return `${command}${px(Number(p[axis])-offset).toFixed(2)},${py(Number(p[channel])).toFixed(2)}`;
    }).join(' ');
  };
  const xLabel=axis==='time_s'?'Elapsed curve time (s)':axis==='z_displacement_nm'?'Displacement from contact reference (nm)':axis==='separation_estimate_nm'?'Estimated tip–sample separation (nm)':'Fine Z advance (nm)';
  return <div className="plot-wrap"><svg viewBox={`0 0 ${w} ${h}`} role="img" aria-label={kind==='force'?'Cantilever force curve':kind==='lateral'?'Raw lateral torsion curve':'Probe thermal response curve'}>
    {[0,1,2,3].map(i=>{const value=minY+i/3*(maxY-minY),yy=py(value);return <g key={i}><line x1={left} x2={w-right} y1={yy} y2={yy} stroke="#e8eddf"/><text x={left-8} y={yy+3} textAnchor="end" fill="#9aa98a" fontSize="9">{value.toFixed(kind==='lateral'?3:1)}</text></g>;})}
    {[0,.25,.5,.75,1].map(f=><text key={f} x={px(minX+f*(maxX-minX))} y={h-bottom+15} textAnchor="middle" fill="#9aa98a" fontSize="9">{(minX+f*(maxX-minX)).toFixed(axis==='time_s'?2:0)}</text>)}
    {kind==='force' && setpoint>=minY && setpoint<=maxY && <line x1={left} x2={w-right} y1={py(setpoint)} y2={py(setpoint)} stroke="#a5b396" strokeDasharray="4 4"/>}
    {['approach','retract','sweep'].map((phase,i)=><path key={phase} d={path(phase)} fill="none" stroke={['#5c8565','#cb9763','#9d83ab'][i]} strokeWidth="1.5"/>)}
    <text x={(w+left-right)/2} y={h-2} textAnchor="middle" fill="#96a386" fontSize="9">{xLabel}</text>
    <text transform={`translate(12 ${h/2}) rotate(-90)`} textAnchor="middle" fill="#96a386" fontSize="9">{kind==='force'?'Normal force (nN)':kind==='lateral'?'Torsion (V)':'Temperature (°C)'}</text>
    {!available.length && <text x={w/2} y={h/2-7} textAnchor="middle" fill="#a2ae94" fontSize="11">{trace.length?'Channel unavailable in this acquisition':'Your acquired curve will appear here'}</text>}
  </svg></div>;
}
