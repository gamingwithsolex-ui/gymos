import { h, debounce } from '../dom.js';
import * as api from '../api.js';
import { pageHeader, panel, btn, field, formAlert, wireForm, dataTable, pager, emptyState, errorState, modal, modalFooter, badge, toast, toastError, busy, toggle } from '../ui.js';
import * as F from '../fmt.js';
import { METHOD_OPTIONS } from './common.js';

const LIMIT = 20;

export default async function payments() {
  const today = F.today();
  const st = { from: F.addDays(today, -29), to: today, method: 'all', q: '', voided: false, offset: 0 };
  const host = h('div'); const totals = h('div', { class: 'stats-row' });
  const from = field({ label: 'From', name: 'from', type: 'date', value: st.from, max: today, onChange: (e) => { st.from = e.target.value; st.offset = 0; load(); } });
  const to = field({ label: 'To', name: 'to', type: 'date', value: st.to, max: today, onChange: (e) => { st.to = e.target.value; st.offset = 0; load(); } });
  const method = field({ label: 'Method', name: 'method', type: 'select', value: 'all', options: [['all', 'All methods'], ...METHOD_OPTIONS], onChange: (e) => { st.method = e.target.value; st.offset = 0; load(); } });
  const q = field({ label: 'Member', name: 'q', type: 'search', placeholder: 'Name, ID or phone', onInput: debounce((e) => { st.q = e.target.value.trim(); st.offset = 0; load(); }, 300) });
  const voided = toggle({ label: 'Show voided', name: 'voided', checked: false, onChange: (e) => { st.voided = e.target.checked; st.offset = 0; load(); } });

  function voidDialog(p) {
    const reason = field({ label: 'Reason', name: 'reason', required: true, maxlength: 200, placeholder: 'e.g. Cheque bounced / entered twice', wide: true });
    const alert = formAlert(); const submit = btn('Void payment', { kind: 'danger', type: 'submit' });
    const form = h('form', { novalidate: true }, h('p', { class: 'muted' }, `This reverses ${F.inr(p.amount)} paid by ${p.member_name || p.member_code} on ${F.date(p.paid_on)} and restores their balance. The entry stays in the ledger as voided.`), reason.el, alert.el, modalFooter(btn('Keep payment', { onClick: () => m.close('cancel') }), submit));
    const m = modal({ title: 'Void this payment?', size: 'sm', danger: true, content: form });
    wireForm(form, { fields: { reason }, alert, submitButton: submit, async submit() { await api.post(`/api/payments/${p.id}/void`, { reason: reason.get() }); m.close('ok'); toast('Payment voided.', 'ok'); load(); } });
  }
  let token = 0;
  async function load() {
    const my = ++token;
    try {
      const r = await api.get('/api/payments', { from: st.from, to: st.to, method: st.method, q: st.q, include_voided: st.voided ? 1 : 0, limit: LIMIT, offset: st.offset });
      if (my !== token) return;
      totals.replaceChildren(h('div', null, 'Collected ', h('strong', null, F.inr(r.totals.collected))), h('div', null, h('strong', null, F.count(r.totals.count)), ' payments'));
      host.replaceChildren(h('div', { class: 'panel panel-flush' }, dataTable({ caption: 'Payments', rows: r.items, columns: [
        { label: 'Date', primary: true, render: (p) => F.date(p.paid_on) },
        { label: 'Member', render: (p) => (p.member_id ? h('a', { href: `#/members/${p.member_id}` }, p.member_name || p.member_code) : h('span', { class: 'muted' }, `${p.member_code} (deleted)`)) },
        { label: 'Amount', align: 'right', render: (p) => h('span', { class: p.voided_at ? 'struck' : '' }, F.inr(p.amount)) },
        { label: 'Method', render: (p) => F.methodLabel(p.method) }, { label: 'For', render: (p) => F.titleCase(p.purpose) },
        { label: 'Reference', render: (p) => p.voided_at ? badge('Voided', 'bad', p.void_reason) : (p.reference || '—') },
        { label: '', class: 'ta-right', render: (p) => (p.voided_at ? null : btn('Void', { size: 'sm', kind: 'ghost', onClick: () => voidDialog(p) })) }],
        empty: emptyState({ icon: 'card', title: 'No payments in this period', text: 'Change the dates or filters, or record a payment from a member’s profile.' }) }),
        pager({ total: r.total, limit: LIMIT, offset: st.offset, onPage: (o) => { st.offset = o; load(); } })));
    } catch (e) { if (my === token) host.replaceChildren(errorState(e, load)); }
  }
  const exp = btn('Export CSV', { icon: 'download', onClick: (e) => busy(e.currentTarget, async () => { try { await api.download('/api/reports/payments.csv', { from: st.from, to: st.to }); } catch (err) { toastError(err); } }) });
  const view = h('div', null, pageHeader('Payments', { subtitle: 'Every rupee received, with who paid, how and when.', actions: exp }),
    h('div', { class: 'toolbar toolbar-fields' }, from.el, to.el, method.el, h('div', { class: 'grow' }, q.el), h('div', { class: 'toolbar-toggle' }, voided.el)), totals, host);
  await load();
  return view;
}
