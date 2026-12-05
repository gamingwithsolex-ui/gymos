import { h, icon } from '../dom.js';
import * as api from '../api.js';
import { session } from '../session.js';
import { pageHeader, panel, btn, emptyState, badge, memberStatusBadge, note } from '../ui.js';
import { chart } from '../charts.js';
import * as F from '../fmt.js';
import { personCell } from './common.js';

function kpi(label, value, { href, tone, sub, ic } = {}) {
  const body = [h('div', { class: 'kpi-top' }, h('span', { class: 'kpi-label' }, label), ic && h('span', { class: ['kpi-ic', tone && `tone-${tone}`] }, icon(ic, 16))),
    h('div', { class: 'kpi-value' }, value), sub && h('div', { class: 'kpi-sub' }, sub)];
  return href ? h('a', { class: ['kpi', 'kpi-link'], href }, body) : h('div', { class: 'kpi' }, body);
}

const ACT_ICON = { member_joined: 'userplus', payment: 'rupee', payment_voided: 'alert', renewal: 'refresh' };

export default async function overview() {
  const o = await api.get('/api/dashboard/overview');
  const k = o.kpis;
  const first = (session.user?.name || '').split(' ')[0];
  const hour = Number(new Intl.DateTimeFormat('en-GB', { hour: 'numeric', hourCycle: 'h23', timeZone: session.gym?.timezone }).format(new Date()));
  const greet = hour < 12 ? 'Good morning' : hour < 17 ? 'Good afternoon' : 'Good evening';
  const head = pageHeader(`${greet}${first ? ', ' + first : ''}`, { subtitle: `${session.gym.name} · ${F.date(F.today())}`,
    actions: [btn('Add member', { kind: 'primary', icon: 'userplus', href: '#/add-member' }), btn('Reports', { icon: 'chart', href: '#/reports' })] });

  if (!k.total_members) {
    return h('div', null, head, panel(null, emptyState({ icon: 'users', title: 'No members yet', text: 'Add your first member, or import your existing register from a spreadsheet (CSV).',
      action: h('div', { class: 'btn-row' }, btn('Add a member', { kind: 'primary', href: '#/add-member' }), btn('Import from CSV', { href: '#/members?import=1' })) })));
  }

  const kpis = h('section', { class: 'kpi-grid', 'aria-label': 'Key numbers' },
    kpi('Active members', F.count(k.active_members), { ic: 'users', sub: `of ${F.count(k.total_members)} registered`, href: '#/members?status=active' }),
    kpi('Expiring soon', F.count(k.expiring_soon), { ic: 'clock', tone: k.expiring_soon ? 'warn' : null, sub: 'next 7 days', href: '#/expiring' }),
    kpi('Recently expired', F.count(k.expired_recent), { ic: 'alert', tone: k.expired_recent ? 'bad' : null, sub: 'win them back', href: '#/expired' }),
    kpi('Outstanding balance', F.inr(k.outstanding_total), { ic: 'rupee', tone: k.outstanding_total ? 'warn' : 'ok', sub: 'pending from members', href: '#/members?payment=due' }),
    kpi('Collected today', F.inr(k.collected_today), { ic: 'card', sub: `${F.inr(k.collected_month)} this month`, href: '#/payments' }),
    kpi('New today', F.count(k.new_today), { ic: 'userplus', sub: 'registrations' }),
    kpi('Renewals today', F.count(k.renewals_today), { ic: 'refresh', sub: 'memberships extended' }));

  const growth = chart({ kind: 'line', title: 'Membership growth', desc: 'Total registered members at the end of each of the last 12 months.',
    data: o.growth.map((g) => ({ label: F.monthName(g.month), axis: F.monthLabel(g.month).split(' ')[0], value: g.total_members, tip: `${F.count(g.total_members)} members (+${g.new_members} new)` })),
    yFormat: (v) => F.count(Math.round(v)),
    tableColumns: [{ label: 'Month', key: 'label', primary: true }, { label: 'Total members', align: 'right', render: (d) => F.count(d.value) }, { label: 'Joined that month', align: 'right', render: (d, i) => d.tip.match(/\+(\d+)/)[1] }] });
  const coll = chart({ kind: 'bar', title: 'Payment collection', desc: 'Money collected per day over the last 30 days.', xLabelEvery: 5,
    data: o.collections.map((c) => ({ label: F.date(c.date), axis: F.dateShort(c.date), value: c.amount, tip: F.inr(c.amount) })), yFormat: (v) => F.inrCompact(v),
    emptyText: 'No payments recorded in the last 30 days.' });

  const activity = o.recent_activity.length
    ? h('ul', { class: 'feed' }, o.recent_activity.map((a) => h('li', null, h('span', { class: ['feed-ic', `feed-${a.type}`] }, icon(ACT_ICON[a.type] || 'info', 15)), h('div', { class: 'feed-text' }, h('div', null, a.text), h('div', { class: 'muted small' }, F.relTime(a.ts))))))
    : emptyState({ icon: 'clock', title: 'Nothing yet', text: 'Activity will appear here.' });
  const soon = o.expiring_preview.length
    ? h('ul', { class: 'feed' }, o.expiring_preview.map((m) => h('li', null, personCell(m), h('div', { class: 'feed-end' }, h('div', null, F.daysLeftText(m.days_left)), h('div', { class: 'muted small' }, F.date(m.expiry_date))))))
    : emptyState({ icon: 'check', title: 'No one is about to expire', text: 'Memberships expiring in the next 7 days will show here.' });

  return h('div', null, head, session.isDemo ? null : null, kpis,
    h('div', { class: 'grid-2' }, panel('Membership growth', growth, { sub: 'Registered members, last 12 months' }), panel('Payments collected', coll, { sub: 'Per day, last 30 days' })),
    h('div', { class: 'grid-2' },
      panel('Expiring soon', soon, { actions: btn('View all', { size: 'sm', href: '#/expiring' }) }),
      panel('Recent activity', activity)));
}
