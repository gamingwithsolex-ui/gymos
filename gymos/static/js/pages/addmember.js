import { h, icon } from '../dom.js';
import * as api from '../api.js';
import { pageHeader, panel, btn, field, formAlert, wireForm, formGrid, toggle, note, emptyState, toast } from '../ui.js';
import * as F from '../fmt.js';
import { METHOD_OPTIONS, loadPlans } from './common.js';

export default async function addMember() {
  const plans = await loadPlans(false);
  if (!plans.length) return h('div', null, pageHeader('Add member'), panel(null, emptyState({ icon: 'tag', title: 'Create a membership plan first', text: 'Members are registered on a plan, which sets their fee and expiry date.', action: btn('Create a plan', { kind: 'primary', href: '#/plans' }) })));
  const fields = {};
  fields.full_name = field({ label: 'Full name', name: 'full_name', required: true, maxlength: 100, autocomplete: 'off' });
  fields.phone = field({ label: 'WhatsApp number', name: 'phone', required: true, inputmode: 'tel', autocomplete: 'off', placeholder: '98765 43210', hint: 'Reminders are sent to this number. 10-digit Indian mobile or +country code.' });
  fields.plan_id = field({ label: 'Membership plan', name: 'plan_id', type: 'select', required: true, options: plans.map((p) => ({ value: p.id, label: `${p.name} · ${F.inr(p.price)}` })) });
  fields.joining_date = field({ label: 'Joining date', name: 'joining_date', type: 'date', value: F.today(), max: F.today() });
  fields.initial_payment = field({ label: 'Amount paid now', name: 'initial_payment', type: 'number', min: '0', step: '0.01', inputmode: 'decimal', prefix: '₹', placeholder: '0' });
  fields.payment_method = field({ label: 'Payment method', name: 'payment_method', type: 'select', options: METHOD_OPTIONS, value: 'cash' });
  fields.notes = field({ label: 'Notes (optional)', name: 'notes', type: 'textarea', rows: 2, maxlength: 500, wide: true });
  const optIn = toggle({ label: 'Member agrees to receive WhatsApp reminders', name: 'whatsapp_opt_in', checked: true, description: 'Welcome, expiry and payment reminders. Members can reply STOP at any time.' });
  fields.whatsapp_opt_in = optIn;
  const preview = h('div', { class: 'note note-info', 'aria-live': 'polite' });
  const refresh = () => {
    const p = plans.find((x) => String(x.id) === String(fields.plan_id.get()));
    const join = fields.joining_date.get();
    const exp = p && F.computeExpiry(join, p.duration_unit, p.duration_count);
    const paid = Number(fields.initial_payment.get()) || 0;
    preview.replaceChildren(icon('info', 18), h('div', null, p ? [h('strong', null, `Fee ${F.inr(p.price)}`), ` · ${F.durationLabel(p.duration_unit, p.duration_count)}`, exp ? [` · valid until `, h('strong', null, F.date(exp))] : null,
      p.price - paid > 0 ? ` · balance ${F.inr(Math.max(0, p.price - paid))}` : ' · paid in full'] : 'Choose a plan'));
  };
  ['plan_id', 'joining_date', 'initial_payment'].forEach((k) => { fields[k].input.addEventListener('input', refresh); fields[k].input.addEventListener('change', refresh); });
  refresh();
  const alert = formAlert();
  const submit = btn('Register member', { kind: 'primary', type: 'submit', icon: 'check' });
  const form = h('form', { class: 'stack' }, formGrid(fields.full_name.el, fields.phone.el, fields.plan_id.el, fields.joining_date.el, fields.initial_payment.el, fields.payment_method.el, fields.notes.el),
    optIn.el, preview, alert.el, h('div', { class: 'form-actions' }, submit, btn('Cancel', { href: '#/members' })));
  wireForm(form, { fields, alert, submitButton: submit, async submit() {
    const body = { full_name: fields.full_name.get(), phone: fields.phone.get(), plan_id: Number(fields.plan_id.get()), joining_date: fields.joining_date.get() || undefined,
      initial_payment: fields.initial_payment.get() || undefined, payment_method: fields.payment_method.get(), notes: fields.notes.get(), whatsapp_opt_in: optIn.get() };
    try {
      const r = await api.post('/api/members', body);
      toast(`${r.member.full_name} registered as ${r.member.member_code}.`, 'ok'); location.hash = `#/members/${r.member.id}`;
    } catch (e) {
      if (e.code === 'duplicate_member') { alert.set(`${e.message} `); const code = e.body?.existing_member_code || e.fields?.existing_member_code; alert.el.appendChild(h('a', { href: '#/members?q=' + encodeURIComponent(body.full_name) }, 'Find them in Members')); return; }
      throw e;
    }
  } });
  return h('div', { class: 'narrow' }, pageHeader('Add member', { subtitle: 'Register a new member. Their expiry date is calculated from the plan.' }), panel(null, form));
}
