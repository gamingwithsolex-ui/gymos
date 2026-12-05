import { h } from '../dom.js';
import * as api from '../api.js';
import { pageHeader, panel, btn, iconBtn, field, formAlert, wireForm, formGrid, toggle, modal, modalFooter, dataTable, emptyState, badge, toast, toastError, confirmDialog, note } from '../ui.js';
import * as F from '../fmt.js';

export default async function plans({ refresh }) {
  const r = await api.get('/api/plans', { include_inactive: 1 });
  const rows = r.items;

  function planDialog(p) {
    const fields = {};
    fields.name = field({ label: 'Plan name', name: 'name', value: p?.name || '', required: true, maxlength: 60, placeholder: 'e.g. Quarterly' });
    fields.price = field({ label: 'Price', name: 'price', type: 'number', min: '0', step: '0.01', inputmode: 'decimal', prefix: '₹', value: p ? String(p.price) : '', required: true });
    fields.duration_count = field({ label: 'Duration', name: 'duration_count', type: 'number', min: '1', max: '120', step: '1', value: p ? String(p.duration_count) : '1', required: true });
    fields.duration_unit = field({ label: 'Unit', name: 'duration_unit', type: 'select', value: p?.duration_unit || 'month', options: [['month', 'Months'], ['day', 'Days']] });
    fields.description = field({ label: 'Description (optional)', name: 'description', type: 'textarea', rows: 2, maxlength: 200, value: p?.description || '', wide: true });
    const active = toggle({ label: 'Available for new members', name: 'is_active', checked: p ? p.is_active : true, description: 'Archived plans stay on existing members but cannot be chosen for new ones.' });
    fields.is_active = active;
    const alert = formAlert();
    const submit = btn(p ? 'Save plan' : 'Create plan', { kind: 'primary', type: 'submit' });
    const form = h('form', { novalidate: true }, formGrid(fields.name.el, fields.price.el, fields.duration_count.el, fields.duration_unit.el, fields.description.el), p ? active.el : null, alert.el, modalFooter(btn('Cancel', { onClick: () => m.close('cancel') }), submit));
    const m = modal({ title: p ? `Edit ${p.name}` : 'New membership plan', content: form });
    wireForm(form, { fields, alert, submitButton: submit, async submit() {
      const body = { name: fields.name.get(), price: fields.price.get(), duration_count: Number(fields.duration_count.get()), duration_unit: fields.duration_unit.get(), description: fields.description.get() };
      if (p) { body.is_active = active.get(); await api.put(`/api/plans/${p.id}`, body); } else await api.post('/api/plans', body);
      m.close('ok'); toast(p ? 'Plan updated.' : 'Plan created.', 'ok'); refresh();
    } });
  }
  async function remove(p) {
    const ok = await confirmDialog({ title: `Remove ${p.name}?`, danger: true, confirmLabel: 'Remove plan',
      message: p.member_count ? `${p.member_count} member${p.member_count === 1 ? ' is' : 's are'} on this plan, so it will be archived (hidden from new registrations) rather than deleted.` : 'No members use this plan, so it will be deleted permanently.' });
    if (!ok) return;
    try { const res = await api.del(`/api/plans/${p.id}`); toast(res.archived ? 'Plan archived.' : 'Plan deleted.', 'ok'); refresh(); } catch (e) { toastError(e); }
  }
  const table = dataTable({ caption: 'Membership plans', rows, columns: [
    { label: 'Plan', primary: true, render: (p) => h('div', { class: 'cell-stack' }, p.name, p.description ? h('span', { class: 'muted' }, p.description) : null) },
    { label: 'Duration', render: (p) => F.durationLabel(p.duration_unit, p.duration_count) },
    { label: 'Price', align: 'right', render: (p) => F.inr(p.price) },
    { label: 'Members', align: 'right', render: (p) => F.count(p.member_count) },
    { label: 'Status', render: (p) => (p.is_active ? badge('Active', 'ok') : badge('Archived', 'neutral')) },
    { label: '', class: 'ta-right', render: (p) => h('div', { class: 'row-actions' }, iconBtn('edit', `Edit ${p.name}`, () => planDialog(p)), iconBtn('trash', `Remove ${p.name}`, () => remove(p))) }],
    empty: emptyState({ icon: 'tag', title: 'No plans yet', text: 'Create the plans you sell, e.g. Monthly, Quarterly, Annual.', action: btn('Create a plan', { kind: 'primary', onClick: () => planDialog() }) }) });
  return h('div', null, pageHeader('Membership plans', { subtitle: 'The plans members can join. Prices and durations decide fees and expiry dates.', actions: btn('New plan', { kind: 'primary', icon: 'plus', onClick: () => planDialog() }) }),
    h('div', { class: 'panel panel-flush' }, table));
}
