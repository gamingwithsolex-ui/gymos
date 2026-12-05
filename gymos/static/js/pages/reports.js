import { h, icon, mount } from '../dom.js';
import * as api from '../api.js';
import { session } from '../session.js';
import { pageHeader, panel, btn, field, dataTable, emptyState, errorState, loading, segmented, toastError, busy, kv, badge } from '../ui.js';
import { chart } from '../charts.js';
import * as F from '../fmt.js';

export default async function reports() {
  const today = F.today();
  const st = { from: today.slice(0, 8) + '01', to: today, preset: 'month', day: today };
  const summaryHost = h('div'); const dailyHost = h('div');
  const from = field({ label: 'From', name: 'from', type: 'date', value: st.from, max: today, onChange: (e) => { st.from = e.target.value; st.preset = 'custom'; presetBar(); loadSummary(); } });
  const to = field({ label: 'To', name: 'to', type: 'date', value: st.to, max: today, onChange: (e) => { st.to = e.target.value; st.preset = 'custom'; presetBar(); loadSummary(); } });
  const presets = h('div');
  function apply(id) {
    const t = today; const first = (d) => d.slice(0, 8) + '01';
    if (id === 'today') { st.from = t; st.to = t; }
    if (id === '7d') { st.from = F.addDays(t, -6); st.to = t; }
    if (id === '30d') { st.from = F.addDays(t, -29); st.to = t; }
    if (id === 'month') { st.from = first(t); st.to = t; }
    if (id === 'last') { const lm = F.addMonths(first(t), -1); st.from = lm; st.to = F.addDays(first(t), -1); }
    st.preset = id; from.set(st.from); to.set(st.to); presetBar(); loadSummary();
  }
  function presetBar() { mount(presets, segmented([{ id: 'today', label: 'Today' }, { id: '7d', label: '7 days' }, { id: '30d', label: '30 days' }, { id: 'month', label: 'This month' }, { id: 'last', label: 'Last month' }], st.preset, apply, 'Date range presets')); }
  presetBar();

  let tk = 0;
  async function loadSummary() {
    const my = ++tk; mount(summaryHost, loading());
    try {
      const r = await api.get('/api/reports/summary', { from: st.from, to: st.to });
      if (my !== tk) return;
      const bars = r.by_day.length ? chart({ kind: 'bar', title: 'Collections by day', desc: `Money collected each day from ${F.date(r.from)} to ${F.date(r.to)}.`, data: fillDays(r.from, r.to, r.by_day), yFormat: (v) => F.inrCompact(v), xLabelEvery: 1, emptyText: 'No payments in this period.' }) : emptyState({ icon: 'card', title: 'No payments in this period' });
      mount(summaryHost, h('div', { class: 'stack' },
        h('div', { class: 'kpi-grid' },
          h('div', { class: 'kpi' }, h('div', { class: 'kpi-top' }, h('span', { class: 'kpi-label' }, 'Collected')), h('div', { class: 'kpi-value' }, F.inr(r.totals.collected)), h('div', { class: 'kpi-sub' }, `${F.count(r.totals.count)} payments${r.totals.voided_count ? ` · ${r.totals.voided_count} voided` : ''}`)),
          h('div', { class: 'kpi' }, h('div', { class: 'kpi-top' }, h('span', { class: 'kpi-label' }, 'New members')), h('div', { class: 'kpi-value' }, F.count(r.new_members))),
          h('div', { class: 'kpi' }, h('div', { class: 'kpi-top' }, h('span', { class: 'kpi-label' }, 'Renewals')), h('div', { class: 'kpi-value' }, F.count(r.renewals))),
          h('div', { class: 'kpi' }, h('div', { class: 'kpi-top' }, h('span', { class: 'kpi-label' }, 'Outstanding now')), h('div', { class: 'kpi-value' }, F.inr(r.totals.outstanding)), h('div', { class: 'kpi-sub' }, 'all members, today'))),
        panel('Collections', bars),
        h('div', { class: 'grid-2' },
          panel('By payment method', dataTable({ caption: 'Collections by method', rows: r.by_method, columns: [{ label: 'Method', primary: true, render: (x) => F.methodLabel(x.method) }, { label: 'Payments', align: 'right', render: (x) => F.count(x.count) }, { label: 'Amount', align: 'right', render: (x) => F.inr(x.amount) }], empty: emptyState({ icon: 'card', title: 'No payments' }) })),
          panel('By plan', dataTable({ caption: 'Sales by plan', rows: r.by_plan, columns: [{ label: 'Plan', primary: true, render: (x) => x.plan_name }, { label: 'New', align: 'right', render: (x) => F.count(x.new) }, { label: 'Renewals', align: 'right', render: (x) => F.count(x.renewals) }, { label: 'Billed', align: 'right', render: (x) => F.inr(x.billed) }], empty: emptyState({ icon: 'tag', title: 'No memberships sold' }) })))));
    } catch (e) { if (my === tk) mount(summaryHost, errorState(e, loadSummary)); }
  }

  const day = field({ label: 'Day', name: 'day', type: 'date', value: today, max: today, onChange: (e) => { st.day = e.target.value || today; loadDaily(); } });
  async function loadDaily() {
    try {
      const r = await api.get('/api/reports/daily', { date: st.day });
      mount(dailyHost, h('div', { class: 'report-sheet' },
        h('div', { class: 'report-title' }, h('strong', null, session.gym.name), h('span', { class: 'muted' }, ` · Daily report · ${F.date(r.date)}`)),
        kv([['Total registered members', F.count(r.total_members)], ['Currently active', F.count(r.active_members)], ['Expiring soon', F.count(r.expiring_soon)], ['Recently expired', F.count(r.recently_expired)], ['New registrations', F.count(r.new_today)],
          ['Payments collected', F.inr(r.collected_today)], ['Renewals completed', F.count(r.renewals_today)], ['Total outstanding', F.inr(r.outstanding_total)]]),
        r.payments.length ? dataTable({ caption: 'Payments that day', rows: r.payments, columns: [{ label: 'Member', primary: true, render: (p) => p.member_name || p.member_code }, { label: 'Method', render: (p) => F.methodLabel(p.method) }, { label: 'For', render: (p) => F.titleCase(p.purpose) }, { label: 'Amount', align: 'right', render: (p) => F.inr(p.amount) }] }) : h('p', { class: 'muted small' }, 'No payments were recorded on this day.')));
    } catch (e) { mount(dailyHost, errorState(e, loadDaily)); }
  }
  const exp = btn('Export payments CSV', { icon: 'download', onClick: (e) => busy(e.currentTarget, async () => { try { await api.download('/api/reports/payments.csv', { from: st.from, to: st.to }); } catch (err) { toastError(err); } }) });
  const view = h('div', null, pageHeader('Reports', { subtitle: 'Business numbers for any period, plus the same daily report WhatsApp sends you.', actions: exp }),
    h('div', { class: 'toolbar toolbar-fields' }, presets, from.el, to.el), summaryHost,
    panel('Daily report', h('div', { class: 'stack' }, h('div', { class: 'toolbar' }, day.el), dailyHost), { sub: 'The numbers in your evening WhatsApp summary.' }));
  await Promise.all([loadSummary(), loadDaily()]);
  return view;
}

function fillDays(from, to, byDay) {
  const map = new Map(byDay.map((d) => [d.date, d.amount])); const out = []; let d = from; let guard = 0;
  const n = F.daysBetween(from, to);
  if (n > 92) return byDay.map((x) => ({ label: F.date(x.date), axis: F.dateShort(x.date), value: x.amount, tip: F.inr(x.amount) }));
  while (d <= to && guard++ < 100) { out.push({ label: F.date(d), axis: F.dateShort(d), value: map.get(d) || 0, tip: F.inr(map.get(d) || 0) }); d = F.addDays(d, 1); }
  return out;
}
