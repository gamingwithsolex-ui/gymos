import { h, debounce } from '../dom.js';
import * as api from '../api.js';
import { pageHeader, panel, btn, field, dataTable, pager, emptyState, errorState, note } from '../ui.js';
import * as F from '../fmt.js';
import { memberColumns, rowActions, loadPlans } from './common.js';

const LIMIT = 20;
const COPY = {
  expiring: { title: 'Expiring memberships', sub: 'Active members whose membership ends within the next 7 days. Renew them before they lapse.', sort: 'expiry', dir: 'asc',
    emptyTitle: 'No one is about to expire', emptyText: 'Memberships ending in the next 7 days will appear here.' },
  expired: { title: 'Expired memberships', sub: 'Members whose membership has ended. Renew to bring them back.', sort: 'expiry', dir: 'desc',
    emptyTitle: 'No expired memberships', emptyText: 'Great – nobody has lapsed.' },
};

export default async function expiry({ params }) {
  const c = COPY[params.section];
  const plans = await loadPlans(true);
  const st = { q: '', offset: 0 };
  const host = h('div');
  const search = field({ name: 'q', type: 'search', placeholder: 'Search name, member ID or phone', onInput: debounce((e) => { st.q = e.target.value.trim(); st.offset = 0; load(); }, 300) });
  search.input.setAttribute('aria-label', 'Search');
  async function load() {
    try {
      const r = await api.get('/api/members', { status: params.section, q: st.q, sort: c.sort, dir: c.dir, limit: LIMIT, offset: st.offset });
      host.replaceChildren(h('div', { class: 'panel panel-flush' }, dataTable({ caption: c.title, columns: memberColumns({ actions: (m) => rowActions(m, plans, load) }), rows: r.items, onRowClick: (m) => { location.hash = `#/members/${m.id}`; },
        empty: emptyState({ icon: params.section === 'expiring' ? 'clock' : 'check', title: st.q ? 'No matches' : c.emptyTitle, text: st.q ? 'Try a different search.' : c.emptyText }) }),
        pager({ total: r.total, limit: LIMIT, offset: st.offset, onPage: (o) => { st.offset = o; load(); } })));
      window.dispatchEvent(new CustomEvent('gymos:counts'));
    } catch (e) { host.replaceChildren(errorState(e, load)); }
  }
  const view = h('div', null, pageHeader(c.title, { subtitle: c.sub, actions: btn('WhatsApp reminders', { icon: 'chat', href: '#/automation' }) }),
    params.section === 'expiring' ? h('div', { style: { marginBottom: '14px' } }, note('Reminders go out automatically before expiry (default: 2 days before). You can change the schedule under WhatsApp automation.', 'info')) : null,
    h('div', { class: 'toolbar' }, h('div', { class: 'search grow' }, search.input)), host);
  await load();
  return view;
}
