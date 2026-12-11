import { useEffect, useMemo, useRef, useState } from 'react';
import { niceStep, pts, signed } from '../lib/format.js';

const M = { left: 52, right: 168, top: 22, bottom: 30 };
const LABEL_GAP = 17;

/**
 * Each rival's Max PF minus yours, week by week. 0 is you: above it they have more Max PF
 * than you (you are below them, which is the goal). Scored weeks are solid; later weeks
 * show the simulated median (dashed) and the middle 80% of runs (band).
 *
 * series: [{ id, name, color, actual: [gap at week 0..last], band: { p10, p50, p90 } for
 * weeks last+1..end }]
 */
export default function GapChart({ series, end, last, height = 280 }) {
  const wrap = useRef(null);
  const [width, setWidth] = useState(900);
  const [hover, setHover] = useState(null);

  useEffect(() => {
    const el = wrap.current;
    if (!el) return undefined;
    const ro = new ResizeObserver(([entry]) => setWidth(Math.max(520, entry.contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // Per series: { week: { v, lo, hi, projected } }
  const points = useMemo(
    () =>
      series.map((s) => {
        const byWeek = {};
        s.actual.forEach((v, w) => {
          byWeek[w] = { v, projected: false };
        });
        s.band.p50.forEach((v, i) => {
          byWeek[last + 1 + i] = { v, lo: s.band.p10[i], hi: s.band.p90[i], projected: true };
        });
        return byWeek;
      }),
    [series, last],
  );

  const values = points.flatMap((p) => Object.values(p).flatMap((q) => [q.v, q.lo ?? q.v, q.hi ?? q.v]));
  const rawLo = Math.min(0, ...values);
  const rawHi = Math.max(0, ...values);
  const step = niceStep(rawHi - rawLo || 1, 5);
  const lo = Math.floor(rawLo / step) * step;
  const hi = Math.ceil(rawHi / step) * step;
  const ticks = [];
  for (let t = lo; t <= hi + step / 2; t += step) ticks.push(Math.round(t));

  const plotW = width - M.left - M.right;
  const x = (w) => M.left + (w / end) * plotW;
  const y = (v) => M.top + (1 - (v - lo) / (hi - lo || 1)) * height;
  const path = (pairs) => pairs.map(([w, v], i) => `${i ? 'L' : 'M'}${x(w).toFixed(1)},${y(v).toFixed(1)}`).join('');

  // End labels: at each series' last point, nudged apart with a leader line when they collide.
  const ends = series
    .map((s, i) => {
      const weeks = Object.keys(points[i]).map(Number);
      const w = Math.max(...weeks);
      return { i, w, v: points[i][w].v, y: y(points[i][w].v) };
    })
    .sort((a, b) => a.y - b.y);
  for (let k = 1; k < ends.length; k++) ends[k].ly = Math.max(ends[k].y, (ends[k - 1].ly ?? ends[k - 1].y) + LABEL_GAP);
  if (ends.length) ends[0].ly = ends[0].ly ?? ends[0].y;

  const weeks = [];
  for (let w = 0; w <= end; w++) weeks.push(w);

  const onMove = (e) => {
    const box = e.currentTarget.getBoundingClientRect();
    const px = e.clientX - box.left;
    const w = Math.round(((px - M.left) / plotW) * end);
    setHover(w >= 0 && w <= end ? w : null);
  };

  const hoverRows =
    hover == null
      ? []
      : series
          .map((s, i) => ({ s, p: points[i][hover] }))
          .filter((r) => r.p)
          .sort((a, b) => b.p.v - a.p.v);
  const tipLeft = hover == null ? 0 : x(hover) + 14 > width - 230 ? x(hover) - 230 : x(hover) + 14;

  return (
    <div className="chart" ref={wrap}>
      <svg
        width={width}
        height={height + M.top + M.bottom}
        role="img"
        aria-label="Each rival's Max PF minus yours by week, with projected medians and 80% ranges"
        onPointerMove={onMove}
        onPointerLeave={() => setHover(null)}
      >
        <g className="grid">
          {ticks.map((t) => (
            <line key={t} x1={M.left} x2={M.left + plotW} y1={y(t)} y2={y(t)} />
          ))}
        </g>
        {ticks.map((t) => (
          <text key={t} className="tick" x={M.left - 8} y={y(t) + 4} textAnchor="end">
            {t === 0 ? '0' : t > 0 ? `+${t}` : t}
          </text>
        ))}
        <line className="baseline" x1={M.left} x2={M.left + plotW} y1={y(0)} y2={y(0)} strokeWidth="1.5" />
        <text className="zone" x={M.left + 6} y={M.top + 12}>
          Above 0: you are below them
        </text>
        <text className="zone" x={M.left + 6} y={M.top + height - 6}>
          Below 0: you are above them
        </text>
        {weeks.map((w) => (
          <text key={w} className="tick" x={x(w)} y={M.top + height + 18} textAnchor="middle">
            {w === 0 ? 'Start' : `W${w}`}
          </text>
        ))}
        {last > 0 && last < end && (
          <g>
            <line className="crosshair" x1={x(last)} x2={x(last)} y1={M.top} y2={M.top + height} opacity="0.6" />
            <text className="zone" x={x(last) + 5} y={M.top - 8}>
              projected from here
            </text>
          </g>
        )}

        {series.map((s, i) => {
          const p = points[i];
          const actual = s.actual.map((v, w) => [w, v]);
          const startV = s.actual[s.actual.length - 1];
          const med = [[last, startV], ...s.band.p50.map((v, k) => [last + 1 + k, v])];
          const upper = [[last, startV], ...s.band.p90.map((v, k) => [last + 1 + k, v])];
          const lower = [[last, startV], ...s.band.p10.map((v, k) => [last + 1 + k, v])];
          const band = s.band.p50.length ? `${path(upper)}${path([...lower].reverse()).replace('M', 'L')}Z` : '';
          return (
            <g key={s.id}>
              {band && <path d={band} fill={s.color} opacity="0.1" />}
              <path d={path(actual)} fill="none" stroke={s.color} strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />
              {s.band.p50.length > 0 && (
                <path d={path(med)} fill="none" stroke={s.color} strokeWidth="2" strokeDasharray="5 4" strokeLinejoin="round" strokeLinecap="round" />
              )}
              {hover != null && p[hover] && (
                <circle cx={x(hover)} cy={y(p[hover].v)} r="4.5" fill={s.color} stroke="var(--bg-secondary)" strokeWidth="2" />
              )}
            </g>
          );
        })}

        {ends.map((e) => {
          const s = series[e.i];
          const lx = x(e.w) + 12;
          return (
            <g key={s.id}>
              <circle cx={x(e.w)} cy={e.y} r="4.5" fill={s.color} stroke="var(--bg-secondary)" strokeWidth="2" />
              {Math.abs(e.ly - e.y) > 2 && <line x1={x(e.w) + 5} y1={e.y} x2={lx - 2} y2={e.ly - 4} stroke="var(--text-muted)" strokeWidth="1" />}
              <text className="label" x={lx} y={e.ly}>
                {s.name}
              </text>
              <text className="label sub" x={lx} y={e.ly + 13}>
                {signed(e.v, 0)} at W{e.w}
              </text>
            </g>
          );
        })}

        {hover != null && <line className="crosshair" x1={x(hover)} x2={x(hover)} y1={M.top} y2={M.top + height} />}
        <rect x={M.left} y={M.top} width={plotW} height={height} fill="transparent" />
      </svg>
      {hover != null && hoverRows.length > 0 && (
        <div className="tooltip" style={{ left: tipLeft, top: M.top + 6 }}>
          <div className="tt-title">
            {hover === 0 ? 'Start of season' : `Week ${hover}`}
            {hoverRows[0].p.projected ? ' (simulated median)' : ''}
          </div>
          {hoverRows.map(({ s, p }) => (
            <div className="tt-row" key={s.id}>
              <span className="key line" style={{ background: s.color }} />
              <span className="tt-val">{signed(p.v, 1)}</span>
              <span className="tt-name">
                {s.name}
                {p.projected ? ` (80%: ${signed(p.lo, 0)} to ${signed(p.hi, 0)})` : ''}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

/** The chart's table twin: the same numbers, readable without hovering. */
export function GapTable({ series, end, last }) {
  const weeks = [];
  for (let w = 1; w <= end; w++) weeks.push(w);
  const cell = (s, w) => {
    if (w <= last) return pts(s.actual[w], 1);
    const k = w - last - 1;
    return `${pts(s.band.p50[k], 0)} (${pts(s.band.p10[k], 0)} to ${pts(s.band.p90[k], 0)})`;
  };
  return (
    <div className="scroll-x">
      <table className="tbl">
        <thead>
          <tr>
            <th>Week</th>
            {series.map((s) => (
              <th key={s.id} className="num">
                {s.name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {weeks.map((w) => (
            <tr key={w}>
              <td>
                W{w}
                {w > last ? ' (sim)' : ''}
              </td>
              {series.map((s) => (
                <td key={s.id} className="num">
                  {cell(s, w)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
