/** Points with fixed decimals; "-" when missing. */
export function pts(x, d = 2) {
  return x == null || Number.isNaN(x) ? '-' : x.toFixed(d);
}

/** Signed points: "+12.50", "-3.10". Rounds first, so a tiny negative shows as "+0.00", not "-0.00". */
export function signed(x, d = 2) {
  if (x == null || Number.isNaN(x)) return '-';
  const r = Number(x.toFixed(d));
  return `${r < 0 ? '-' : '+'}${Math.abs(r).toFixed(d)}`;
}

/** A simulated chance. Never 0% or 100%: a sample cannot prove either. */
export function pct(p) {
  if (p == null) return '-';
  if (p < 0.01) return '<1%';
  if (p > 0.99) return '>99%';
  return `${Math.round(p * 100)}%`;
}

/** A simulated chance to a tenth of a percent, for small changes near 0% or 100%. */
export function pct1(p) {
  if (p == null) return '-';
  if (p < 0.001) return '<0.1%';
  if (p > 0.999) return '>99.9%';
  return `${(p * 100).toFixed(1)}%`;
}

/** "1:37 PM" today, else "Oct 16, 1:37 PM". */
export function when(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const today = new Date().toDateString() === d.toDateString();
  return today
    ? d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })
    : d.toLocaleString([], { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
}

export function weeksLabel(weeks) {
  if (!weeks || !weeks.length) return '';
  return weeks.length > 1 ? `weeks ${weeks[0]}-${weeks[weeks.length - 1]}` : `week ${weeks[0]}`;
}

/** Round an axis maximum up to a clean step. */
export function niceStep(span, ticks = 5) {
  const raw = span / ticks;
  const mag = 10 ** Math.floor(Math.log10(raw || 1));
  const norm = raw / mag;
  const step = norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 2.5 ? 2.5 : norm <= 5 ? 5 : 10;
  return step * mag;
}
