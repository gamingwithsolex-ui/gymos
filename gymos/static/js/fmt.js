// Formatting helpers. Dates arrive as gym-local YYYY-MM-DD and are never passed through Date() with a
// timezone, so a date can't shift by a day. Timestamps arrive as UTC ISO strings.
import { session } from './session.js';

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const inr0 = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 0 });
const inr2 = new Intl.NumberFormat('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const num = new Intl.NumberFormat('en-IN');

export function inr(n) {
  if (n == null || n === '' || Number.isNaN(Number(n))) return '—';
  const v = Number(n);
  const body = Number.isInteger(v) ? inr0.format(Math.abs(v)) : inr2.format(Math.abs(v));
  return (v < 0 ? '-₹' : '₹') + body;
}
export function inrCompact(n) {
  const v = Number(n) || 0; const a = Math.abs(v);
  if (a >= 1e7) return `₹${+(v / 1e7).toFixed(2)}Cr`;
  if (a >= 1e5) return `₹${+(v / 1e5).toFixed(1)}L`;
  if (a >= 1e3) return `₹${+(v / 1e3).toFixed(1)}k`;
  return `₹${Math.round(v)}`;
}
export function count(n) { return n == null ? '—' : num.format(n); }

export function parseDate(s) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(s || '');
  return m ? { y: +m[1], m: +m[2], d: +m[3] } : null;
}
export function date(s) {
  const p = parseDate(s); if (!p) return s ? String(s) : '—';
  return `${p.d} ${MONTHS[p.m - 1]} ${p.y}`;
}
export function dateShort(s) {
  const p = parseDate(s); if (!p) return s ? String(s) : '—';
  return `${p.d} ${MONTHS[p.m - 1]}`;
}
export function monthLabel(s) { // 'YYYY-MM' or 'YYYY-MM-DD'
  const p = parseDate(s.length === 7 ? s + '-01' : s); if (!p) return s;
  return `${MONTHS[p.m - 1]} ${String(p.y).slice(2)}`;
}
export function monthName(s) {
  const p = parseDate(s.length === 7 ? s + '-01' : s); if (!p) return s;
  return `${MONTHS[p.m - 1]} ${p.y}`;
}

/** Add days / months to a YYYY-MM-DD string with pure calendar arithmetic (UTC, no DST problems). */
export function isoOf(dt) { return dt.toISOString().slice(0, 10); }
export function addDays(s, n) {
  const p = parseDate(s); const dt = new Date(Date.UTC(p.y, p.m - 1, p.d + n)); return isoOf(dt);
}
export function addMonths(s, n) {
  const p = parseDate(s); const idx = p.y * 12 + (p.m - 1) + n; const y = Math.floor(idx / 12); const m = idx % 12;
  const last = new Date(Date.UTC(y, m + 1, 0)).getUTCDate();
  return isoOf(new Date(Date.UTC(y, m, Math.min(p.d, last))));
}
/** Mirrors gymos.dates.compute_expiry: expiry is the last valid day, inclusive. */
export function computeExpiry(start, unit, cnt) {
  if (!parseDate(start) || !(cnt >= 1)) return null;
  return unit === 'month' ? addDays(addMonths(start, cnt), -1) : addDays(start, cnt - 1);
}
/** Gym-local today as YYYY-MM-DD, using the gym's timezone when known. */
export function today() {
  const tz = session.gym?.timezone || undefined;
  try { return new Intl.DateTimeFormat('en-CA', { timeZone: tz, year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date()); }
  catch { return isoOf(new Date()); }
}
export function daysBetween(a, b) {
  const x = parseDate(a); const y = parseDate(b);
  return Math.round((Date.UTC(y.y, y.m - 1, y.d) - Date.UTC(x.y, x.m - 1, x.d)) / 86400000);
}

export function datetime(ts) {
  if (!ts) return '—';
  const d = new Date(ts); if (Number.isNaN(d.getTime())) return String(ts);
  try {
    return new Intl.DateTimeFormat('en-IN', { timeZone: session.gym?.timezone || undefined, day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit', hour12: true }).format(d);
  } catch { return d.toLocaleString(); }
}
export function relTime(ts) {
  if (!ts) return '';
  const d = new Date(ts); if (Number.isNaN(d.getTime())) return String(ts);
  const s = Math.round((Date.now() - d.getTime()) / 1000);
  if (s < 45) return 'just now';
  if (s < 3600) return `${Math.max(1, Math.round(s / 60))} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  if (s < 86400 * 7) return `${Math.round(s / 86400)} d ago`;
  return datetime(ts);
}
export function daysLeftText(n) {
  if (n == null) return '';
  if (n === 0) return 'Expires today';
  if (n === 1) return 'Expires tomorrow';
  if (n > 0) return `${n} days left`;
  if (n === -1) return 'Expired yesterday';
  return `Expired ${-n} days ago`;
}
export function plural(n, one, many) { return `${count(n)} ${n === 1 ? one : (many || one + 's')}`; }
export function titleCase(s) { return String(s || '').replace(/[_-]+/g, ' ').replace(/^\w/, (c) => c.toUpperCase()); }
export function initials(name) {
  const parts = String(name || '?').trim().split(/\s+/).slice(0, 2);
  return parts.map((p) => p[0] || '').join('').toUpperCase() || '?';
}
export function methodLabel(m) {
  return ({ cash: 'Cash', upi: 'UPI', card: 'Card', bank_transfer: 'Bank transfer', other: 'Other' })[m] || titleCase(m);
}
export function durationLabel(unit, n) {
  const u = unit === 'month' ? 'month' : 'day';
  return `${n} ${u}${n === 1 ? '' : 's'}`;
}
export function waLink(phone) {
  const d = String(phone || '').replace(/\D/g, '');
  return d ? `https://wa.me/${d}` : null;
}
