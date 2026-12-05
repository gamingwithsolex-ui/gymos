import { h, icon } from '../dom.js';
import * as api from '../api.js';
import { pageHeader, panel, btn, dataTable, emptyState, kv, memberStatusBadge, paymentBadge, messageStatusBadge, modeTag, badge, note, toast } from '../ui.js';
import * as F from '../fmt.js';
import { recordPaymentDialog, renewDialog, editMemberDialog, deleteMemberFlow, loadPlans } from './common.js';

export default async function member({ params, refresh }) {
  const [d, plans] = await Promise.all([api.get(`/api/members/${params.id}`), loadPlans(true)]);
  const m = d.member;
  const pct = m.total_fee > 0 ? Math.min(100, Math.round((m.amount_paid / m.total_fee) * 100)) : 100;
  const wa = F.waLink(m.phone);
  const head = h('header', { class: 'page-head' },
    h('div', { class: 'profile-id' }, h('span', { class: 'avatar avatar-lg', 'aria-hidden': 'true' }, F.initials(m.full_name)),
      h('div', null, h('p', { class: 'small' }, h('a', { href: '#/members' }, '← Members')),
        h('h1', { id: 'page-title', tabindex: '-1' }, m.full_name),
        h('div', { class: 'btn-row', style: { marginTop: '6px' } }, h('span', { class: 'mono muted' }, m.member_code), memberStatusBadge(m), paymentBadge(m.payment_status), m.whatsapp_opt_in ? null : badge('Opted out of WhatsApp', 'neutral')))),
    h('div', { class: 'page-actions' },
      m.balance > 0 ? btn('Record payment', { kind: 'primary', icon: 'rupee', onClick: () => recordPaymentDialog(m, refresh) }) : null,
      btn('Renew', { kind: m.balance > 0 ? 'default' : 'primary', icon: 'refresh', onClick: () => renewDialog(m, plans, refresh) }),
      btn('Edit', { icon: 'edit', onClick: () => editMemberDialog(m, refresh) }),
      btn('Delete', { kind: 'danger', icon: 'trash', onClick: () => deleteMemberFlow(m, () => { location.hash = '#/members'; }) })));

  const details = panel('Membership', kv([
    ['Plan', m.plan_name], ['Joined', F.date(m.joining_date)], ['Current period starts', F.date(m.start_date)],
    ['Expires', h('span', null, F.date(m.expiry_date), ' ', h('span', { class: 'muted' }, `(${F.daysLeftText(m.days_left)})`))],
    ['WhatsApp number', wa ? h('a', { href: wa, target: '_blank', rel: 'noopener noreferrer' }, m.phone, ' ', icon('ext', 13)) : m.phone],
    ['Reminders', m.whatsapp_opt_in ? 'Opted in' : 'Opted out'], ['Source', F.titleCase(m.source)], ['Registered', F.datetime(m.registered_at)],
    m.notes ? ['Notes', m.notes] : null]));

  const money = panel('Fees & payments', h('div', null,
    h('div', { class: 'money-row' }, h('div', null, h('div', { class: 'muted small' }, 'Total fees'), h('div', { class: 'money' }, F.inr(m.total_fee))),
      h('div', null, h('div', { class: 'muted small' }, 'Paid'), h('div', { class: 'money pos' }, F.inr(m.amount_paid))),
      h('div', null, h('div', { class: 'muted small' }, 'Balance'), h('div', { class: ['money', m.balance > 0 && 'neg'] }, F.inr(m.balance)))),
    h('div', { class: 'progress', role: 'progressbar', 'aria-valuemin': 0, 'aria-valuemax': 100, 'aria-valuenow': pct, 'aria-label': 'Fees paid' }, h('div', { class: 'progress-bar', style: { width: `${pct}%` } }))));

  const periods = panel('Membership history', dataTable({ caption: 'Membership periods', rows: d.periods, columns: [
    { label: 'Plan', key: 'plan_name', primary: true }, { label: 'From', render: (p) => F.date(p.start_date) }, { label: 'Until', render: (p) => F.date(p.end_date) },
    { label: 'Type', render: (p) => F.titleCase(p.kind) }, { label: 'Fee', align: 'right', render: (p) => F.inr(p.fee) }],
    empty: emptyState({ icon: 'clock', title: 'No history' }) }), { class: 'panel-flush-body' });
  const pays = panel('Payments', dataTable({ caption: 'Payments', rows: d.payments, columns: [
    { label: 'Date', render: (p) => F.date(p.paid_on), primary: true }, { label: 'Amount', align: 'right', render: (p) => h('span', { class: p.voided_at ? 'struck' : '' }, F.inr(p.amount)) },
    { label: 'Method', render: (p) => F.methodLabel(p.method) }, { label: 'For', render: (p) => F.titleCase(p.purpose) },
    { label: 'Note', render: (p) => p.voided_at ? badge('Voided', 'bad', p.void_reason) : (p.reference || p.note || '—') }],
    empty: emptyState({ icon: 'card', title: 'No payments yet', text: 'Recorded payments appear here.' }) }));
  const msgs = panel('WhatsApp messages', d.messages.length ? dataTable({ caption: 'Messages sent to this member', rows: d.messages, columns: [
    { label: 'When', render: (x) => F.datetime(x.sent_at || x.created_at), primary: true }, { label: 'Type', render: (x) => F.titleCase(x.kind) },
    { label: 'Status', render: (x) => h('div', { class: 'btn-row' }, messageStatusBadge(x.status), modeTag(x.delivery_mode)) },
    { label: 'Message', render: (x) => h('span', { class: 'clip', title: x.body_preview }, x.body_preview) }] })
    : emptyState({ icon: 'chat', title: 'No messages yet', text: 'Welcome, reminder and renewal messages sent to this member are listed here.' }));
  return h('div', null, head, h('div', { class: 'grid-2 mb' }, details, money), h('div', { class: 'stack' }, periods, pays, msgs));
}
