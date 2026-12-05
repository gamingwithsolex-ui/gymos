// Small UI kit: toasts, modals (focus trap), confirm, forms with inline errors, tables, pagers,
// badges, skeletons, empty/error states, dropdown menus, copy buttons.
import { h, icon, nextId, $$, clear } from './dom.js';
import { ApiError } from './api.js';
import { titleCase, count } from './fmt.js';

const FOCUSABLE = 'a[href],button:not([disabled]),input:not([disabled]):not([type=hidden]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])';
const reducedMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;

// ---------------- toasts ----------------
export function toast(message, kind = 'info', opts = {}) {
  const host = document.getElementById('toasts');
  const ic = { ok: 'check', error: 'alert', warn: 'warn', info: 'info' }[kind] || 'info';
  const el = h('div', { class: `toast toast-${kind}`, role: kind === 'error' ? 'alert' : 'status' },
    icon(ic, 18), h('div', { class: 'toast-msg' }, message),
    h('button', { class: 'icon-btn', type: 'button', 'aria-label': 'Dismiss notification', onClick: () => dismiss() }, icon('x', 16)));
  let gone = false;
  const dismiss = () => { if (gone) return; gone = true; el.classList.add('leaving'); setTimeout(() => el.remove(), reducedMotion() ? 0 : 180); };
  host.appendChild(el);
  while (host.children.length > 4) host.firstChild.remove();
  setTimeout(dismiss, opts.timeout ?? (kind === 'error' ? 9000 : 4500));
  return dismiss;
}
export const toastError = (err) => toast(err instanceof ApiError ? err.message : (err?.message || 'Something went wrong.'), 'error');

// ---------------- buttons ----------------
export function btn(label, { kind = 'default', icon: ic, onClick, type = 'button', size, href, title, disabled, ariaLabel, class: cls } = {}) {
  const props = { class: ['btn', kind !== 'default' && `btn-${kind}`, size && `btn-${size}`, cls], title, 'aria-label': ariaLabel, disabled };
  const kids = [ic && icon(ic, 16), label != null && label !== '' && h('span', null, label)];
  if (href) return h('a', { ...props, href, onClick }, kids);
  return h('button', { ...props, type, onClick }, kids);
}
export function iconBtn(name, label, onClick, extra = {}) {
  return h('button', { class: 'icon-btn', type: 'button', 'aria-label': label, title: label, onClick, ...extra }, icon(name, 18));
}
/** Disable a button + show a spinner while fn runs. */
export async function busy(button, fn) {
  if (button) { button.disabled = true; button.classList.add('is-busy'); button.setAttribute('aria-busy', 'true'); }
  try { return await fn(); }
  finally { if (button && button.isConnected) { button.disabled = false; button.classList.remove('is-busy'); button.removeAttribute('aria-busy'); } }
}

// ---------------- modals ----------------
const modalStack = [];
export function modal({ title, content, size = 'md', dismissible = true, description, onClose, danger = false } = {}) {
  const opener = document.activeElement;
  const titleId = nextId('modal-title');
  const closeBtn = dismissible ? h('button', { class: 'icon-btn', type: 'button', 'aria-label': 'Close dialog', onClick: () => api.close('cancel') }, icon('x', 18)) : null;
  const body = h('div', { class: 'modal-body' }, description && h('p', { class: 'muted modal-desc' }, description), content);
  const dialog = h('div', { class: `modal modal-${size}${danger ? ' modal-danger' : ''}`, role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': titleId, tabindex: '-1' },
    h('header', { class: 'modal-head' }, h('h2', { id: titleId }, title), closeBtn), body);
  const backdrop = h('div', { class: 'modal-backdrop' }, dialog);
  let closed = false;
  const api = {
    el: dialog, body,
    close(reason = 'close') {
      if (closed) return; closed = true;
      const i = modalStack.indexOf(api); if (i >= 0) modalStack.splice(i, 1);
      backdrop.classList.add('leaving');
      setTimeout(() => backdrop.remove(), reducedMotion() ? 0 : 140);
      if (!modalStack.length) { document.getElementById('app').inert = false; document.body.classList.remove('modal-open'); }
      document.removeEventListener('keydown', onKey, true);
      if (opener && opener.isConnected && opener.focus) opener.focus();
      if (onClose) onClose(reason);
    },
  };
  function onKey(e) {
    if (modalStack[modalStack.length - 1] !== api) return;
    if (e.key === 'Escape' && dismissible) { e.stopPropagation(); e.preventDefault(); api.close('cancel'); return; }
    if (e.key !== 'Tab') return;
    const f = $$(FOCUSABLE, dialog).filter((n) => n.offsetParent !== null);
    if (!f.length) { e.preventDefault(); dialog.focus(); return; }
    const first = f[0]; const last = f[f.length - 1];
    if (e.shiftKey && (document.activeElement === first || document.activeElement === dialog)) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  }
  backdrop.addEventListener('mousedown', (e) => { if (e.target === backdrop && dismissible) api.close('cancel'); });
  document.addEventListener('keydown', onKey, true);
  modalStack.push(api);
  document.getElementById('app').inert = true;
  document.body.classList.add('modal-open');
  document.body.appendChild(backdrop);
  const auto = dialog.querySelector('[autofocus],input:not([type=hidden]),select,textarea') || dialog.querySelector('.modal-footer .btn-primary,.modal-footer .btn-danger') || dialog;
  requestAnimationFrame(() => auto.focus());
  return api;
}
export const modalFooter = (...kids) => h('div', { class: 'modal-footer' }, kids);

/** confirmDialog -> Promise<boolean>. requireText forces typing an exact string (e.g. the member code). */
export function confirmDialog({ title, message, confirmLabel = 'Confirm', danger = false, requireText, requireLabel, details } = {}) {
  return new Promise((resolve) => {
    let decided = false;
    const done = (v) => { if (decided) return; decided = true; m.close(v ? 'ok' : 'cancel'); resolve(v); };
    const okBtn = btn(confirmLabel, { kind: danger ? 'danger' : 'primary', onClick: () => done(true) });
    let typed = null;
    if (requireText) {
      okBtn.disabled = true;
      const id = nextId('confirm');
      typed = h('input', { class: 'input', id, autocomplete: 'off', spellcheck: 'false', 'aria-describedby': `${id}-h`,
        onInput: (e) => { okBtn.disabled = e.target.value.trim() !== requireText; },
        onKeydown: (e) => { if (e.key === 'Enter' && !okBtn.disabled) { e.preventDefault(); done(true); } } });
      var typedBlock = h('div', { class: 'field' },
        h('label', { class: 'label', for: id }, requireLabel || `Type ${requireText} to confirm`),
        typed, h('p', { class: 'hint', id: `${id}-h` }, 'This action cannot be undone.'));
    }
    const m = modal({
      title, size: 'sm', danger, onClose: (r) => { if (!decided) { decided = true; resolve(false); } },
      content: h('div', null, h('p', { class: 'confirm-msg' }, message), details, typedBlock,
        modalFooter(btn('Cancel', { onClick: () => done(false) }), okBtn)),
    });
    if (!requireText) requestAnimationFrame(() => okBtn.focus());
  });
}

// ---------------- forms ----------------
function optPairs(options) { return options.map((o) => (Array.isArray(o) ? { value: o[0], label: o[1] } : (typeof o === 'object' ? o : { value: o, label: String(o) }))); }

/**
 * field({label,name,type,value,options,hint,required,...}) -> {el,input,name,get(),set(v),error(msg),clear()}
 * Inline errors are tied to the control with aria-describedby + aria-invalid.
 */
export function field(o) {
  const { label, name, type = 'text', value = '', hint, required, options, placeholder, rows = 4, autocomplete, inputmode, min, max, step, readonly,
    maxlength, prefix, suffix, onInput, onChange, disabled, wide } = o;
  const id = nextId(`f-${name || 'x'}`);
  const hintEl = hint ? h('p', { class: 'hint', id: `${id}-hint` }, hint) : null;
  const errEl = h('p', { class: 'field-error', id: `${id}-err`, hidden: true });
  let input;
  const common = { id, name, required, disabled, 'aria-describedby': [hint && `${id}-hint`, `${id}-err`].filter(Boolean).join(' ') };
  if (type === 'select') {
    input = h('select', { ...common, class: 'input select', onChange },
      optPairs(options || []).map((op) => h('option', { value: op.value, selected: String(op.value) === String(value), disabled: op.disabled }, op.label)));
  } else if (type === 'textarea') {
    input = h('textarea', { ...common, class: 'input', rows, placeholder, maxlength, onInput }, value ?? '');
  } else {
    input = h('input', { ...common, class: 'input', type, value: value ?? '', placeholder, autocomplete, inputmode, min, max, step, readOnly: readonly, maxlength, onInput, onChange });
  }
  const control = (prefix || suffix)
    ? h('div', { class: 'input-group' }, prefix && h('span', { class: 'input-affix' }, prefix), input, suffix && h('span', { class: 'input-affix' }, suffix))
    : input;
  const el = h('div', { class: ['field', wide && 'field-wide'] },
    label && h('label', { class: 'label', for: id }, label, required && h('span', { class: 'req', 'aria-hidden': 'true' }, ' *')),
    control, hintEl, errEl);
  const f = {
    el, input, name,
    get() { return type === 'number' && input.value !== '' ? input.value : input.value; },
    set(v) { input.value = v ?? ''; },
    error(msg) {
      errEl.textContent = msg || ''; errEl.hidden = !msg;
      if (msg) { input.setAttribute('aria-invalid', 'true'); el.classList.add('has-error'); }
      else { input.removeAttribute('aria-invalid'); el.classList.remove('has-error'); }
    },
    clear() { f.error(''); },
  };
  input.addEventListener('input', () => { if (errEl.hidden === false) f.error(''); });
  return f;
}

/** Switch (checkbox) with label + description. get() returns boolean. */
export function toggle({ label, description, name, checked = false, onChange, disabled } = {}) {
  const id = nextId(`t-${name || 'x'}`);
  const input = h('input', { type: 'checkbox', role: 'switch', id, name, checked, disabled, class: 'switch-input', 'aria-describedby': description ? `${id}-d` : null, onChange });
  const el = h('label', { class: 'switch', for: id },
    input, h('span', { class: 'switch-track', 'aria-hidden': 'true' }, h('span', { class: 'switch-thumb' })),
    h('span', { class: 'switch-text' }, h('span', { class: 'switch-label' }, label), description && h('span', { class: 'hint', id: `${id}-d` }, description)));
  const errEl = h('p', { class: 'field-error', hidden: true });
  const wrap = h('div', { class: 'field' }, el, errEl);
  return { el: wrap, input, name, get: () => input.checked, set: (v) => { input.checked = !!v; }, error(m) { errEl.textContent = m || ''; errEl.hidden = !m; }, clear() { errEl.hidden = true; } };
}

export function checkbox({ label, name, checked = false, onChange } = {}) {
  const id = nextId(`c-${name || 'x'}`);
  const input = h('input', { type: 'checkbox', id, name, checked, onChange });
  const errEl = h('p', { class: 'field-error', hidden: true });
  return { el: h('div', { class: 'field' }, h('label', { class: 'check', for: id }, input, h('span', null, label)), errEl), input, name,
    get: () => input.checked, set: (v) => { input.checked = !!v; }, error(m) { errEl.textContent = m || ''; errEl.hidden = !m; }, clear() { errEl.hidden = true; } };
}

/** Form-level alert (non-field errors). */
export function formAlert() {
  const el = h('div', { class: 'form-alert', role: 'alert', hidden: true });
  return { el, set(msg) { el.textContent = msg || ''; el.hidden = !msg; }, clear() { el.hidden = true; el.textContent = ''; } };
}

/** Map server `error.fields` onto field objects (dotted keys supported). Returns the unmatched messages. */
export function applyFieldErrors(fields, err) {
  Object.values(fields).forEach((f) => f.clear && f.clear());
  const unmatched = [];
  let first = null;
  for (const [k, msg] of Object.entries(err.fields || {})) {
    const f = fields[k] || fields[k.split('.').pop()];
    if (f) { f.error(String(msg)); first = first || f; }
    else if (k !== '_body') unmatched.push(`${titleCase(k)}: ${msg}`);
  }
  if (first && first.input) first.input.focus();
  return unmatched;
}

/**
 * Wire a form: runs `submit()` on submit with busy state; ApiError with fields -> inline errors,
 * otherwise a form alert. `fields` is {name: fieldObject}. Returns {alert}.
 */
export function wireForm(form, { fields, submitButton, alert, submit }) {
  form.noValidate = true;
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    Object.values(fields).forEach((f) => f.clear && f.clear());
    alert && alert.clear();
    const b = submitButton || form.querySelector('button[type=submit]');
    try { await busy(b, submit); }
    catch (err) {
      if (!(err instanceof ApiError)) { console.error(err); alert ? alert.set('Something went wrong. Please try again.') : toastError(err); return; }
      if (err.fields) {
        const rest = applyFieldErrors(fields, err);
        if (alert) alert.set(rest.length ? rest.join(' ') : err.message);
      } else if (alert) alert.set(err.message + (err.requestId && err.status >= 500 ? ` (request ${err.requestId})` : ''));
      else toastError(err);
      if (alert && !alert.el.hidden && !err.fields) alert.el.scrollIntoView({ block: 'nearest' });
    }
  });
}

export const formGrid = (...kids) => h('div', { class: 'form-grid' }, kids);

// ---------------- badges, states ----------------
export function badge(text, kind = 'neutral', title) {
  return h('span', { class: `badge badge-${kind}`, title }, text);
}
export function memberStatusBadge(m) {
  if (m.status === 'expired') return badge('Expired', 'bad');
  if (m.expiring_soon) return badge('Expiring', 'warn');
  return badge('Active', 'ok');
}
export function paymentBadge(status) {
  return badge(titleCase(status), { paid: 'ok', partial: 'warn', unpaid: 'bad' }[status] || 'neutral');
}
const MSG_KIND = { queued: 'neutral', retry: 'warn', sending: 'info', sent: 'info', delivered: 'ok', read: 'ok', failed: 'bad', skipped: 'neutral', opted_out: 'neutral' };
export function messageStatusBadge(status) { return badge(titleCase(status), MSG_KIND[status] || 'neutral'); }
export const modeTag = (mode) => (mode && mode !== 'live' ? badge(titleCase(mode), 'mock', mode === 'mock' ? 'Simulated: nothing was sent to WhatsApp' : undefined) : null);

export function skeleton(kind = 'rows', n = 5) {
  if (kind === 'cards') return h('div', { class: 'sk-cards', 'aria-hidden': 'true' }, Array.from({ length: n }, () => h('div', { class: 'sk sk-card' })));
  if (kind === 'text') return h('div', { class: 'sk-text', 'aria-hidden': 'true' }, Array.from({ length: n }, (_, i) => h('div', { class: 'sk sk-line', style: { width: `${90 - ((i * 17) % 40)}%` } })));
  return h('div', { class: 'sk-rows', 'aria-hidden': 'true' }, Array.from({ length: n }, () => h('div', { class: 'sk sk-row' })));
}
export function loading(label = 'Loading…') { return h('div', { role: 'status', class: 'loading' }, h('span', { class: 'sr-only' }, label), skeleton('rows', 4)); }

export function emptyState({ icon: ic = 'info', title, text, action } = {}) {
  return h('div', { class: 'empty' }, h('div', { class: 'empty-icon' }, icon(ic, 22)), h('h3', null, title), text && h('p', { class: 'muted' }, text), action);
}
export function errorState(err, retry) {
  const msg = err instanceof ApiError ? err.message : 'Something went wrong loading this.';
  return h('div', { class: 'empty empty-error', role: 'alert' },
    h('div', { class: 'empty-icon' }, icon('warn', 22)), h('h3', null, 'Could not load this'), h('p', { class: 'muted' }, msg),
    err?.requestId && h('p', { class: 'hint' }, `Request ID: ${err.requestId}`),
    retry && btn('Try again', { icon: 'refresh', onClick: retry }));
}

// ---------------- layout bits ----------------
export function pageHeader(title, { subtitle, actions } = {}) {
  return h('header', { class: 'page-head' },
    h('div', { class: 'page-head-text' }, h('h1', { id: 'page-title', tabindex: '-1' }, title), subtitle && h('p', { class: 'muted' }, subtitle)),
    actions && h('div', { class: 'page-actions' }, actions));
}
export function panel(title, body, { actions, class: cls, sub } = {}) {
  const id = nextId('panel');
  return h('section', { class: ['panel', cls], 'aria-labelledby': title ? id : null },
    (title || actions) && h('div', { class: 'panel-head' }, h('div', null, title && h('h2', { id }, title), sub && h('p', { class: 'muted small' }, sub)), actions && h('div', { class: 'panel-actions' }, actions)),
    body);
}
export function subnav(items, active, label = 'Sections') {
  return h('nav', { class: 'subnav', 'aria-label': label }, items.map((it) =>
    h('a', { href: it.href, class: it.id === active ? 'active' : '', 'aria-current': it.id === active ? 'page' : null }, it.label)));
}
/** Segmented filter buttons: items [{id,label,count}], single-select via aria-pressed. */
export function segmented(items, active, onSelect, label) {
  const root = h('div', { class: 'seg', role: 'group', 'aria-label': label },
    items.map((it) => h('button', { type: 'button', class: ['seg-btn', it.id === active && 'on'], 'aria-pressed': String(it.id === active), onClick: () => onSelect(it.id) },
      it.label, it.count != null && h('span', { class: 'seg-count' }, count(it.count)))));
  return root;
}
export function kv(rows) {
  return h('dl', { class: 'kv' }, rows.filter(Boolean).map(([k, v]) => [h('dt', null, k), h('dd', null, v ?? '—')]));
}
export function note(text, kind = 'info', ic) {
  return h('div', { class: `note note-${kind}` }, icon(ic || { info: 'info', warn: 'warn', error: 'alert', ok: 'check' }[kind] || 'info', 18), h('div', null, text));
}

// ---------------- table ----------------
/**
 * dataTable({columns, rows, rowKey, onRowClick, caption, sort, onSort, empty})
 * column: {key,label,render(row),sortKey,align,class,primary}
 * Below 720px the table reflows into stacked cards using the column labels.
 */
export function dataTable({ columns, rows, onRowClick, caption, sort, onSort, empty, rowClass }) {
  if (!rows.length && empty) return empty;
  const thead = h('thead', null, h('tr', null, columns.map((c) => {
    const sorted = sort && c.sortKey && sort.key === c.sortKey;
    const content = c.sortKey && onSort
      ? h('button', { type: 'button', class: 'th-sort', onClick: () => onSort(c.sortKey) }, c.label, icon(sorted ? (sort.dir === 'asc' ? 'up' : 'down') : 'sort', 14))
      : c.label;
    return h('th', { scope: 'col', class: [c.align && `ta-${c.align}`, c.class], 'aria-sort': sorted ? (sort.dir === 'asc' ? 'ascending' : 'descending') : null }, content);
  })));
  const tbody = h('tbody', null, rows.map((r) => {
    const tr = h('tr', { class: [onRowClick && 'clickable', rowClass && rowClass(r)] }, columns.map((c) =>
      h('td', { 'data-label': c.label, class: [c.align && `ta-${c.align}`, c.class, c.primary && 'cell-primary'] }, c.render ? c.render(r) : (r[c.key] ?? '—'))));
    if (onRowClick) tr.addEventListener('click', (e) => { if (e.target.closest('a,button,input,select,label')) return; onRowClick(r); });
    return tr;
  }));
  return h('div', { class: 'table-wrap' }, h('table', { class: 'table' }, caption && h('caption', { class: 'sr-only' }, caption), thead, tbody));
}

export function pager({ total, limit, offset, onPage }) {
  if (!total) return h('div');
  const from = offset + 1; const to = Math.min(offset + limit, total);
  const page = Math.floor(offset / limit) + 1; const pages = Math.max(1, Math.ceil(total / limit));
  return h('nav', { class: 'pager', 'aria-label': 'Pagination' },
    h('span', { class: 'muted small', 'aria-live': 'polite' }, `Showing ${count(from)}–${count(to)} of ${count(total)}`),
    pages > 1 && h('div', { class: 'pager-btns' },
      btn('Previous', { icon: 'chevL', size: 'sm', disabled: offset <= 0, onClick: () => onPage(Math.max(0, offset - limit)) }),
      h('span', { class: 'small muted' }, `Page ${page} of ${pages}`),
      btn('Next', { size: 'sm', disabled: offset + limit >= total, onClick: () => onPage(offset + limit) }, ),
    ));
}

// ---------------- dropdown menu ----------------
export function dropdown({ label, trigger, items, align = 'right' }) {
  const id = nextId('menu');
  const list = h('div', { class: ['menu', `menu-${align}`], role: 'menu', id, hidden: true }, items.map((it) => {
    if (it.separator) return h('div', { class: 'menu-sep', role: 'separator' });
    if (it.heading) return h('div', { class: 'menu-heading' }, it.heading);
    const el = h(it.href ? 'a' : 'button', { class: ['menu-item', it.danger && 'danger'], role: 'menuitem', tabindex: '-1', href: it.href, type: it.href ? null : 'button',
      onClick: () => { close(); it.onClick && it.onClick(); } }, it.icon && icon(it.icon, 16), it.label);
    return el;
  }));
  const trig = trigger || h('button', { class: 'btn', type: 'button' }, label);
  trig.setAttribute('aria-haspopup', 'menu'); trig.setAttribute('aria-expanded', 'false'); trig.setAttribute('aria-controls', id);
  const root = h('div', { class: 'menu-root' }, trig, list);
  const itemsEls = () => $$('[role=menuitem]', list);
  function open(focusIdx) {
    list.hidden = false; trig.setAttribute('aria-expanded', 'true');
    const its = itemsEls(); if (its.length) its[focusIdx < 0 ? its.length - 1 : focusIdx].focus();
    setTimeout(() => { document.addEventListener('click', outside, true); }, 0);
  }
  function close(refocus) {
    list.hidden = true; trig.setAttribute('aria-expanded', 'false');
    document.removeEventListener('click', outside, true);
    if (refocus) trig.focus();
  }
  function outside(e) { if (!root.contains(e.target)) close(false); }
  trig.addEventListener('click', () => (list.hidden ? open(0) : close(true)));
  trig.addEventListener('keydown', (e) => { if (e.key === 'ArrowDown') { e.preventDefault(); open(0); } else if (e.key === 'ArrowUp') { e.preventDefault(); open(-1); } });
  list.addEventListener('keydown', (e) => {
    const its = itemsEls(); const i = its.indexOf(document.activeElement);
    if (e.key === 'Escape') { e.preventDefault(); close(true); }
    else if (e.key === 'ArrowDown') { e.preventDefault(); its[(i + 1) % its.length].focus(); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); its[(i - 1 + its.length) % its.length].focus(); }
    else if (e.key === 'Home') { e.preventDefault(); its[0].focus(); }
    else if (e.key === 'End') { e.preventDefault(); its[its.length - 1].focus(); }
    else if (e.key === 'Tab') close(false);
  });
  return { el: root, close };
}

// ---------------- clipboard ----------------
export async function copyText(text, what = 'Copied') {
  try { await navigator.clipboard.writeText(text); }
  catch {
    const ta = h('textarea', { style: 'position:fixed;opacity:0', 'aria-hidden': 'true' }, text);
    document.body.appendChild(ta); ta.select();
    try { document.execCommand('copy'); } catch { /* ignore */ }
    ta.remove();
  }
  toast(`${what} to clipboard.`, 'ok', { timeout: 2200 });
}
export function copyButton(text, label = 'Copy', what) {
  return btn(label, { icon: 'copy', size: 'sm', onClick: () => copyText(typeof text === 'function' ? text() : text, what) });
}
/** A read-only value box with a copy button (URLs, keys, temporary passwords). */
export function copyBox(value, { label } = {}) {
  return h('div', { class: 'copybox' }, h('code', { tabindex: '0', 'aria-label': label }, value), copyButton(value, 'Copy', label ? `${label} copied` : 'Copied'));
}

/** Generic key/value dump for responses whose exact shape is flexible (counts etc.). */
export function countsList(obj) {
  const entries = Object.entries(obj || {}).filter(([, v]) => v == null || typeof v !== 'object');
  if (!entries.length) return null;
  return kv(entries.map(([k, v]) => [titleCase(k), String(v)]));
}
export { clear };
