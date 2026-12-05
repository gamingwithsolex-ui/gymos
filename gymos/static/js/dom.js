// Tiny DOM helpers. Nothing here ever uses innerHTML: every dynamic string becomes a text node
// or an attribute value, so user data can never be interpreted as markup.

const SVG_NS = 'http://www.w3.org/2000/svg';
const BOOL_PROPS = new Set(['checked', 'disabled', 'selected', 'readOnly', 'required', 'multiple', 'hidden', 'open', 'indeterminate']);
const PROP_ATTRS = new Set(['value', 'checked', 'selected', 'disabled', 'readOnly', 'indeterminate', 'textContent']);

function append(parent, child) {
  if (child == null || child === false || child === true) return;
  if (Array.isArray(child)) { child.forEach((c) => append(parent, c)); return; }
  if (child instanceof Node) { parent.appendChild(child); return; }
  parent.appendChild(document.createTextNode(String(child)));
}

function applyProps(el, props, isSvg) {
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) { if (k === 'checked' || k === 'disabled' || k === 'selected') el[k] = false; continue; }
    if (k === 'class' || k === 'className') { el.setAttribute('class', Array.isArray(v) ? v.filter(Boolean).join(' ') : v); }
    else if (k === 'style') {
      if (typeof v === 'string') el.setAttribute('style', v);
      else for (const [sk, sv] of Object.entries(v)) {
        if (sk.startsWith('--')) el.style.setProperty(sk, sv); else el.style[sk] = sv;
      }
    }
    else if (k === 'dataset') { for (const [dk, dv] of Object.entries(v)) el.dataset[dk] = dv; }
    else if (k.startsWith('on') && typeof v === 'function') { el.addEventListener(k.slice(2).toLowerCase(), v); }
    else if (!isSvg && PROP_ATTRS.has(k)) { el[k] = v; }
    else if (v === true) { el.setAttribute(k, ''); }
    else { el.setAttribute(k, String(v)); }
  }
}

/** h('div', {class:'x', onClick}, child, [children], 'text') */
export function h(tag, props, ...children) {
  const el = document.createElement(tag);
  if (props && (props instanceof Node || typeof props !== 'object' || Array.isArray(props))) { children.unshift(props); props = null; }
  applyProps(el, props, false);
  children.forEach((c) => append(el, c));
  return el;
}

export function svg(tag, props, ...children) {
  const el = document.createElementNS(SVG_NS, tag);
  if (props && (props instanceof Node || typeof props !== 'object' || Array.isArray(props))) { children.unshift(props); props = null; }
  applyProps(el, props, true);
  children.forEach((c) => append(el, c));
  return el;
}

export function frag(...children) {
  const f = document.createDocumentFragment();
  children.forEach((c) => append(f, c));
  return f;
}

export function clear(el) { el.replaceChildren(); return el; }
export function mount(el, ...children) { el.replaceChildren(...children.flat().filter((c) => c != null && c !== false)); return el; }
export function $(sel, root = document) { return root.querySelector(sel); }
export function $$(sel, root = document) { return Array.from(root.querySelectorAll(sel)); }

let uid = 0;
export function nextId(prefix = 'id') { uid += 1; return `${prefix}-${uid}`; }

export function debounce(fn, ms = 250) {
  let t;
  const d = (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
  d.cancel = () => clearTimeout(t);
  return d;
}

// ---------------- icons ----------------
const ICONS = {
  grid: 'M4 4h7v7H4z M13 4h7v7h-7z M4 13h7v7H4z M13 13h7v7h-7z',
  users: 'M16 19v-1.5a3.5 3.5 0 0 0-3.5-3.5h-5A3.5 3.5 0 0 0 4 17.5V19 M10 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7 M20 19v-1.5a3.5 3.5 0 0 0-2.5-3.35 M15.5 4.15a3.5 3.5 0 0 1 0 6.7',
  userplus: 'M15 19v-1.5a3.5 3.5 0 0 0-3.5-3.5h-4A3.5 3.5 0 0 0 4 17.5V19 M9.5 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7 M19 8v6 M16 11h6',
  tag: 'M3 12V4h8l9 9-8 8z M7.5 8.5h.01',
  card: 'M3 6h18v12H3z M3 10h18 M7 15h3',
  clock: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18 M12 7v5l3 2',
  alert: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18 M12 8v5 M12 16.5h.01',
  chat: 'M4 5h16v11h-8l-4.5 3.5V16H4z',
  chart: 'M5 20v-9 M12 20V4 M19 20v-6',
  sliders: 'M4 7h10 M18 7h2 M4 17h2 M10 17h10 M14 5v4 M6 15v4',
  building: 'M4 21V4h10v17 M14 9h6v12 M8 8h2 M8 12h2 M8 16h2 M3 21h18',
  key: 'M8 15a4 4 0 1 1 3.5-2L20 21 M16 17l2-2',
  bell: 'M6 16v-5a6 6 0 1 1 12 0v5l1.5 2h-15z M10 21h4',
  menu: 'M4 6h16 M4 12h16 M4 18h16',
  x: 'M6 6l12 12 M18 6L6 18',
  search: 'M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14 M20 20l-4-4',
  plus: 'M12 5v14 M5 12h14',
  download: 'M12 4v11 M7 11l5 5 5-5 M5 20h14',
  upload: 'M12 16V5 M7 9l5-5 5 5 M5 20h14',
  check: 'M5 12.5l4.5 4.5L19 7',
  chevR: 'M9 6l6 6-6 6',
  chevL: 'M15 6l-6 6 6 6',
  chevD: 'M6 9l6 6 6-6',
  refresh: 'M20 11a8 8 0 1 0-2.3 5.7 M20 5v6h-6',
  copy: 'M9 9h11v11H9z M5 15V4h11',
  trash: 'M4 7h16 M9 7V4h6v3 M6 7l1 13h10l1-13 M10 11v6 M14 11v6',
  edit: 'M4 20h4L19 9l-4-4L4 16z M13 7l4 4',
  logout: 'M10 4H4v16h6 M15 8l4 4-4 4 M19 12H9',
  send: 'M21 3L10 14 M21 3l-7 18-4-7-7-4z',
  play: 'M7 5l12 7-12 7z',
  eye: 'M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6',
  info: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18 M12 11v5 M12 8h.01',
  warn: 'M12 3l10 18H2z M12 10v5 M12 18h.01',
  shield: 'M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z',
  ext: 'M14 4h6v6 M20 4l-9 9 M18 14v6H4V6h6',
  sort: 'M8 5v14 M4 15l4 4 4-4 M16 19V5 M12 9l4-4 4 4',
  up: 'M12 19V5 M6 11l6-6 6 6',
  down: 'M12 5v14 M6 13l6 6 6-6',
  rupee: 'M7 5h10 M7 9h10 M7 5c6 0 6 8 0 8h-1l7 7',
  list: 'M8 6h12 M8 12h12 M8 18h12 M4 6h.01 M4 12h.01 M4 18h.01',
  table: 'M3 5h18v14H3z M3 10h18 M9 10v9',
  more: 'M5 12h.01 M12 12h.01 M19 12h.01',
  mark: 'M8 8v8 M5 10v4 M16 8v8 M19 10v4 M8 12h8',
};

export function icon(name, size = 18, extra = {}) {
  const path = ICONS[name] || ICONS.info;
  return svg('svg', {
    viewBox: '0 0 24 24', width: size, height: size, fill: 'none', stroke: 'currentColor',
    'stroke-width': '1.8', 'stroke-linecap': 'round', 'stroke-linejoin': 'round',
    'aria-hidden': 'true', focusable: 'false', class: 'icon', ...extra,
  }, ...path.split(' M').map((seg, i) => svg('path', { d: (i ? 'M' : '') + seg })));
}
