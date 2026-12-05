// Hand-built SVG charts (no libraries). Accessible: role="img" + title/desc, keyboard-focusable data points,
// and a "Show as table" toggle with the same numbers. Re-drawn on resize so text stays crisp on phones.
import { h, svg, mount, icon } from './dom.js';
import { nextId } from './dom.js';
import { btn, dataTable } from './ui.js';

const H = 240;
const PAD = { t: 14, r: 12, b: 30, l: 46 };

function niceStep(max, n = 4) {
  const raw = Math.max(max, 1e-9) / n;
  const p = 10 ** Math.floor(Math.log10(raw));
  const r = raw / p;
  return (r <= 1 ? 1 : r <= 2 ? 2 : r <= 2.5 ? 2.5 : r <= 5 ? 5 : 10) * p;
}
function niceMax(v) { return v <= 0 ? 4 : niceStep(v) * 4; }
function ticks(max, n = 4) { return Array.from({ length: n + 1 }, (_, i) => (max / n) * i); }

/**
 * chart({kind:'bar'|'line', data:[{label, value, tip, ...}], title, desc, yFormat, xLabelEvery, columns})
 * `columns` (optional) = [{key,label,render}] for the table view.
 */
export function chart({ kind = 'bar', data, title, desc, yFormat = (v) => String(v), xLabelEvery = 1, tableColumns, emptyText = 'No data for this period yet.' }) {
  const id = nextId('chart');
  const wrap = h('div', { class: 'chart-wrap' });
  const tip = h('div', { class: 'chart-tip', role: 'presentation', hidden: true });
  const stage = h('div', { class: 'chart-stage' });
  const tableHost = h('div', { class: 'chart-table', hidden: true });
  let showTable = false;
  const toggle = btn('Show as table', { size: 'sm', icon: 'table', onClick: () => { showTable = !showTable; toggle.querySelector('span').textContent = showTable ? 'Show as chart' : 'Show as table'; stage.hidden = showTable; tableHost.hidden = !showTable; } });
  toggle.setAttribute('aria-controls', `${id}-t`);
  tableHost.id = `${id}-t`;

  const total = data.reduce((a, d) => a + (d.value || 0), 0);
  mount(tableHost, dataTable({
    caption: title, rows: data,
    columns: tableColumns || [{ key: 'label', label: 'Period', primary: true }, { label: 'Value', align: 'right', render: (d) => yFormat(d.value) }],
  }));

  function draw() {
    const width = Math.max(260, Math.floor(stage.clientWidth || wrap.clientWidth || 600));
    const iw = width - PAD.l - PAD.r; const ih = H - PAD.t - PAD.b;
    if (!data.length || (total === 0 && kind === 'bar' && data.every((d) => !d.value))) {
      mount(stage, h('div', { class: 'chart-empty', style: { height: `${H}px` } }, emptyText));
      return;
    }
    const max = niceMax(Math.max(...data.map((d) => d.value || 0), 1));
    const y = (v) => PAD.t + ih - (v / max) * ih;
    const n = data.length;
    const x = kind === 'bar' ? (i) => PAD.l + (iw / n) * (i + 0.5) : (i) => PAD.l + (n === 1 ? iw / 2 : (iw / (n - 1)) * i);
    const s = svg('svg', { class: 'chart', width, height: H, viewBox: `0 0 ${width} ${H}`, role: 'img', 'aria-labelledby': `${id}-ti ${id}-de` },
      svg('title', { id: `${id}-ti` }, title), svg('desc', { id: `${id}-de` }, desc || ''));
    ticks(max).forEach((t) => {
      s.appendChild(svg('line', { class: 'chart-grid', x1: PAD.l, x2: width - PAD.r, y1: y(t), y2: y(t) }));
      s.appendChild(svg('text', { class: 'chart-axis', x: PAD.l - 8, y: y(t) + 4, 'text-anchor': 'end' }, yFormat(t)));
    });
    const every = Math.max(1, Math.ceil(n / Math.max(2, Math.floor(iw / 56))), xLabelEvery);
    data.forEach((d, i) => { if (i % every === 0 || i === n - 1 && (n - 1) % every === 0) s.appendChild(svg('text', { class: 'chart-axis', x: x(i), y: H - 9, 'text-anchor': 'middle' }, d.axis || d.label)); });
    const hits = [];
    if (kind === 'bar') {
      const bw = Math.max(3, Math.min(34, (iw / n) * 0.64));
      data.forEach((d, i) => {
        const hgt = Math.max(d.value ? 2 : 0, (d.value / max) * ih);
        s.appendChild(svg('rect', { class: 'chart-bar', x: x(i) - bw / 2, y: PAD.t + ih - hgt, width: bw, height: hgt, rx: Math.min(3, bw / 2) }));
        hits.push({ i, cx: x(i), top: y(d.value || 0), w: iw / n });
      });
    } else {
      const pts = data.map((d, i) => [x(i), y(d.value || 0)]);
      const path = pts.map((p, i) => `${i ? 'L' : 'M'}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(' ');
      s.appendChild(svg('path', { class: 'chart-area', d: `${path} L${pts[pts.length - 1][0]},${PAD.t + ih} L${pts[0][0]},${PAD.t + ih} Z` }));
      s.appendChild(svg('path', { class: 'chart-line', d: path }));
      pts.forEach((p) => s.appendChild(svg('circle', { class: 'chart-dot', cx: p[0], cy: p[1], r: n > 24 ? 2 : 3.5 })));
      data.forEach((d, i) => hits.push({ i, cx: x(i), top: y(d.value || 0), w: n === 1 ? iw : iw / (n - 1) }));
    }
    const marker = svg('line', { class: 'chart-marker', x1: 0, x2: 0, y1: PAD.t, y2: PAD.t + ih, hidden: true });
    s.appendChild(marker);
    const show = (hit) => {
      const d = data[hit.i];
      tip.hidden = false;
      mount(tip, h('div', { class: 'chart-tip-title' }, d.label), h('div', null, d.tip || yFormat(d.value)));
      const tw = tip.offsetWidth || 120;
      tip.style.left = `${Math.min(Math.max(hit.cx - tw / 2, 4), width - tw - 4)}px`;
      tip.style.top = `${Math.max(hit.top - (tip.offsetHeight || 44) - 10, 0)}px`;
      marker.removeAttribute('hidden'); marker.setAttribute('x1', hit.cx); marker.setAttribute('x2', hit.cx);
    };
    const hide = () => { tip.hidden = true; marker.setAttribute('hidden', ''); };
    hits.forEach((hit) => {
      const d = data[hit.i];
      const r = svg('rect', { class: 'chart-hit', x: hit.cx - hit.w / 2, y: PAD.t, width: hit.w, height: ih, tabindex: 0, role: 'img', 'aria-label': `${d.label}: ${d.tip || yFormat(d.value)}` });
      r.addEventListener('pointerenter', () => show(hit)); r.addEventListener('pointermove', () => show(hit));
      r.addEventListener('pointerleave', hide); r.addEventListener('focus', () => show(hit)); r.addEventListener('blur', hide);
      s.appendChild(r);
    });
    mount(stage, s);
  }

  mount(wrap, h('div', { class: 'chart-head' }, toggle), h('div', { class: 'chart-body' }, stage, tip), tableHost);
  let last = 0;
  const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(() => {
    const w = Math.round(stage.clientWidth);
    if (w && Math.abs(w - last) > 1) { last = w; draw(); }
  }) : null;
  // Draw once attached so clientWidth is real; the observer takes over afterwards.
  requestAnimationFrame(() => { draw(); ro && ro.observe(stage); });
  return wrap;
}

/** Small inline sparkline for KPI cards (decorative: the number beside it carries the meaning). */
export function sparkline(values, w = 96, hgt = 28) {
  if (!values || values.length < 2) return null;
  const max = Math.max(...values, 1); const min = Math.min(...values, 0);
  const pts = values.map((v, i) => [(w / (values.length - 1)) * i, hgt - 2 - ((v - min) / (max - min || 1)) * (hgt - 4)]);
  return svg('svg', { class: 'spark', width: w, height: hgt, viewBox: `0 0 ${w} ${hgt}`, 'aria-hidden': 'true', focusable: 'false' },
    svg('path', { d: pts.map((p, i) => `${i ? 'L' : 'M'}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(' ') }));
}
