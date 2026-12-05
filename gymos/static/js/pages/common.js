// Shared building blocks for the pages: member table columns and the payment / renew / edit / delete dialogs.
import { h, icon } from '../dom.js';
import * as api from '../api.js';
import { session } from '../session.js';
import { btn, iconBtn, modal, modalFooter, field, formAlert, wireForm, formGrid, toast, toastError, confirmDialog, memberStatusBadge, paymentBadge, note, kv } from '../ui.js';
import * as F from '../fmt.js';

const METHODS = [['cash', 'Cash'], ['upi', 'UPI'], ['card', 'Card'], ['bank_transfer', 'Bank transfer'], ['other', 'Other']];
export const METHOD_OPTIONS = METHODS;

export const memberLink = (m, text) => h('a', { href: `#/members/${m.id}` }, text ?? m.full_name);

export function personCell(m) {
  return h('div', { class: 'cell-person' }, h('span', { class: 'avatar', 'aria-hidden': 'true' }, F.initials(m.full_name)),
    h('div', { class: 'cell-stack' }, h('a', { href: `#/members/${m.id}`, class: 'cell-link' }, m.full_name), h('span', { class: 'muted' }, `${m.member_code} · ${m.phone}`)));
}

/** Standard member table columns. `extra` appends action columns. */
export function memberColumns({ actions } = {}) {
  const cols = [
    { label: 'Member', sortKey: 'name', render: personCell, primary: true },
    { label: 'Plan', render: (m) => m.plan_name },
    { label: 'Expires', sortKey: 'expiry', render: (m) => h('div', { class: 'cell-stack' }, F.date(m.expiry_date), h('span', { class: 'muted' }, F.daysLeftText(m.days_left))) },
    { label: 'Status', render: (m) => memberStatusBadge(m) },
    { label: 'Payment', render: (m) => h('div', { class: 'cell-stack' }, paymentBadge(m.payment_status), m.balance > 0 ? h('span', { class: 'muted' }, `${F.inr(m.balance)} due`) : null) },
  ];
  if (actions) cols.push({ label: '', class: 'ta-right', render: actions });
  return cols;
}

function dialog(title, bodyFn, opts = {}) {
  const alert = formAlert();
  const fields = {};
  const form = h('form', { novalidate: true });
  const m = modal({ title, size: opts.size || 'md', description: opts.description, content: form });
  return { alert, fields, form, m };
}

export function recordPaymentDialog(member, onDone) {
  const { alert, fields, form, m } = dialog(`Record payment – ${member.full_name}`);
  fields.amount = field({ label: 'Amount', name: 'amount', type: 'number', min: '1', step: '0.01', inputmode: 'decimal', required: true, value: member.balance > 0 ? String(member.balance) : '', prefix: '₹', hint: `Outstanding balance: ${F.inr(member.balance)}` });
  fields.method = field({ label: 'Method', name: 'method', type: 'select', options: METHODS, value: 'cash' });
  fields.paid_on = field({ label: 'Date received', name: 'paid_on', type: 'date', value: F.today(), max: F.today() });
  fields.reference = field({ label: 'Reference (optional)', name: 'reference', maxlength: 100, placeholder: 'UPI ref / receipt no.' });
  fields.note = field({ label: 'Note (optional)', name: 'note', maxlength: 200, wide: true });
  const submit = btn('Record payment', { kind: 'primary', type: 'submit' });
  const quick = member.balance > 0 ? h('div', { class: 'btn-row' }, btn('Full balance', { size: 'sm', onClick: () => { fields.amount.set(String(member.balance)); } }),
    member.balance > 1 ? btn('Half', { size: 'sm', onClick: () => fields.amount.set(String(Math.round(member.balance / 2 * 100) / 100)) }) : null) : null;
  form.append(...[formGrid(fields.amount.el, fields.method.el, fields.paid_on.el, fields.reference.el, fields.note.el), quick, alert.el, modalFooter(btn('Cancel', { onClick: () => m.close('cancel') }), submit)].filter(Boolean));
  wireForm(form, { fields, alert, submitButton: submit, async submit() {
    const body = { amount: fields.amount.get(), method: fields.method.get(), paid_on: fields.paid_on.get() || undefined, reference: fields.reference.get(), note: fields.note.get() };
    const r = await api.post(`/api/members/${member.id}/payments`, body);
    m.close('ok'); toast(`Payment of ${F.inr(r.payment.amount)} recorded.`, 'ok'); onDone && onDone(r);
  } });
  return m;
}

export function renewDialog(member, plans, onDone) {
  const { alert, fields, form, m } = dialog(`Renew membership – ${member.full_name}`, null, { size: 'md' });
  const active = plans.filter((p) => p.is_active || p.id === member.plan_id);
  fields.plan_id = field({ label: 'Plan', name: 'plan_id', type: 'select', value: member.plan_id, options: active.map((p) => ({ value: p.id, label: `${p.name} · ${F.inr(p.price)} · ${F.durationLabel(p.duration_unit, p.duration_count)}` })) });
  const autoStart = member.expiry_date >= F.today() ? F.addDays(member.expiry_date, 1) : F.today();
  fields.start_date = field({ label: 'New period starts', name: 'start_date', type: 'date', value: autoStart, hint: member.expiry_date >= F.today() ? 'Continues straight after the current expiry – no days are lost.' : 'The membership has already expired, so it restarts today.' });
  fields.discount = field({ label: 'Discount (optional)', name: 'discount', type: 'number', min: '0', step: '0.01', inputmode: 'decimal', prefix: '₹', value: '' });
  fields.amount_paid = field({ label: 'Amount paid now', name: 'amount_paid', type: 'number', min: '0', step: '0.01', inputmode: 'decimal', prefix: '₹', value: '', hint: 'Leave empty to renew now and collect payment later.' });
  fields.method = field({ label: 'Payment method', name: 'method', type: 'select', options: METHODS, value: 'cash' });
  fields.reference = field({ label: 'Reference (optional)', name: 'reference', maxlength: 100 });
  const summary = h('div', { class: 'note note-info', 'aria-live': 'polite' });
  const refresh = () => {
    const p = plans.find((x) => String(x.id) === String(fields.plan_id.get()));
    if (!p) return;
    const disc = Number(fields.discount.get()) || 0; const fee = Math.max(0, p.price - disc);
    const exp = F.computeExpiry(fields.start_date.get(), p.duration_unit, p.duration_count);
    const prevBal = member.balance || 0;
    summary.replaceChildren(icon('info', 18), h('div', null, h('strong', null, `New fee ${F.inr(fee)}`), exp ? ` · valid until ${F.date(exp)}` : '', prevBal > 0 ? ` · previous balance ${F.inr(prevBal)} carries over` : ''));
  };
  ['plan_id', 'start_date', 'discount'].forEach((k) => { fields[k].input.addEventListener('input', refresh); fields[k].input.addEventListener('change', refresh); });
  refresh();
  const submit = btn('Renew membership', { kind: 'primary', type: 'submit' });
  form.append(formGrid(fields.plan_id.el, fields.start_date.el, fields.discount.el, fields.amount_paid.el, fields.method.el, fields.reference.el), summary, alert.el,
    modalFooter(btn('Cancel', { onClick: () => m.close('cancel') }), submit));
  wireForm(form, { fields, alert, submitButton: submit, async submit() {
    const body = { plan_id: Number(fields.plan_id.get()), start_date: fields.start_date.get() || undefined, discount: fields.discount.get() || undefined, amount_paid: fields.amount_paid.get() || undefined, method: fields.method.get(), reference: fields.reference.get() };
    const r = await api.post(`/api/members/${member.id}/renew`, body);
    m.close('ok'); toast(`Renewed until ${F.date(r.member.expiry_date)}.`, 'ok'); onDone && onDone(r);
  } });
  return m;
}

export function editMemberDialog(member, onDone) {
  const { alert, fields, form, m } = dialog(`Edit – ${member.member_code}`);
  fields.full_name = field({ label: 'Full name', name: 'full_name', value: member.full_name, required: true, maxlength: 100, autocomplete: 'off' });
  fields.phone = field({ label: 'WhatsApp number', name: 'phone', value: member.phone, required: true, inputmode: 'tel', hint: '10-digit Indian mobile, or international format like +44…' });
  fields.joining_date = field({ label: 'Joining date', name: 'joining_date', type: 'date', value: member.joining_date, max: F.today() });
  fields.whatsapp_opt_in = field({ label: 'WhatsApp messages', name: 'whatsapp_opt_in', type: 'select', value: member.whatsapp_opt_in ? '1' : '0', options: [['1', 'Opted in – can receive reminders'], ['0', 'Opted out – no messages']] });
  fields.notes = field({ label: 'Notes', name: 'notes', type: 'textarea', value: member.notes, maxlength: 500, rows: 3, wide: true });
  const submit = btn('Save changes', { kind: 'primary', type: 'submit' });
  form.append(formGrid(fields.full_name.el, fields.phone.el, fields.joining_date.el, fields.whatsapp_opt_in.el, fields.notes.el), alert.el, modalFooter(btn('Cancel', { onClick: () => m.close('cancel') }), submit));
  wireForm(form, { fields, alert, submitButton: submit, async submit() {
    const body = { full_name: fields.full_name.get(), phone: fields.phone.get(), joining_date: fields.joining_date.get(), whatsapp_opt_in: fields.whatsapp_opt_in.get() === '1', notes: fields.notes.get() };
    const r = await api.put(`/api/members/${member.id}`, body);
    m.close('ok'); toast('Member updated.', 'ok'); onDone && onDone(r);
  } });
  return m;
}

export async function deleteMemberFlow(member, onDone) {
  const ok = await confirmDialog({ title: `Delete ${member.full_name}?`, danger: true, confirmLabel: 'Delete member', requireText: member.member_code,
    message: 'The member and their membership history will be removed. Payment records stay in the ledger for your accounts.', requireLabel: `Type ${member.member_code} to confirm` });
  if (!ok) return;
  try { await api.del(`/api/members/${member.id}`, { confirm: member.member_code }); toast(`${member.full_name} was deleted.`, 'ok'); onDone && onDone(); }
  catch (e) { toastError(e); }
}

export async function loadPlans(includeInactive = false) {
  const r = await api.get('/api/plans', includeInactive ? { include_inactive: 1 } : undefined);
  return r.items;
}

/** Small row of actions for a member row: pay / renew / WhatsApp link. */
export function rowActions(m, plans, reload) {
  return h('div', { class: 'row-actions' },
    m.balance > 0 ? iconBtn('rupee', `Record payment for ${m.full_name}`, () => recordPaymentDialog(m, reload)) : null,
    iconBtn('refresh', `Renew ${m.full_name}`, () => renewDialog(m, plans, reload)),
    iconBtn('chevR', `Open ${m.full_name}`, () => { location.hash = `#/members/${m.id}`; }));
}
