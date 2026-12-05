import { h, icon } from '../dom.js';
import { debounce } from '../dom.js';
import * as api from '../api.js';
import { pageHeader, panel, btn, field, segmented, dataTable, pager, emptyState, errorState, loading, toast, toastError, modal, modalFooter, note, kv, busy, formAlert } from '../ui.js';
import * as F from '../fmt.js';
import { memberColumns, rowActions, loadPlans } from './common.js';

const LIMIT = 15;

export default async function members({ query }) {
  const plans = await loadPlans(true);
  const st = { q: '', status: query.status || 'all', payment: query.payment || 'all', plan_id: 'all', sort: 'name', dir: 'asc', offset: 0 };
  const listHost = h('div');
  const segHost = h('div');
  const search = field({ name: 'q', type: 'search', placeholder: 'Search name, member ID or phone', onInput: debounce((e) => { st.q = e.target.value.trim(); st.offset = 0; load(); }, 300) });
  search.input.setAttribute('aria-label', 'Search members');
  const pay = field({ name: 'payment', type: 'select', value: st.payment, options: [['all', 'Any payment status'], ['paid', 'Paid in full'], ['partial', 'Partly paid'], ['unpaid', 'Unpaid'], ['due', 'Has balance due']], onChange: (e) => { st.payment = e.target.value; st.offset = 0; load(); } });
  pay.input.setAttribute('aria-label', 'Filter by payment status');
  const planSel = field({ name: 'plan', type: 'select', value: 'all', options: [['all', 'All plans'], ...plans.map((p) => [String(p.id), p.name + (p.is_active ? '' : ' (archived)')])], onChange: (e) => { st.plan_id = e.target.value; st.offset = 0; load(); } });
  planSel.input.setAttribute('aria-label', 'Filter by plan');
  const sortSel = field({ name: 'sort', type: 'select', value: 'name:asc', options: [['name:asc', 'Name A–Z'], ['name:desc', 'Name Z–A'], ['expiry:asc', 'Expiry: soonest'], ['expiry:desc', 'Expiry: latest'], ['joined:desc', 'Newest joined'], ['balance:desc', 'Highest balance']], onChange: (e) => { [st.sort, st.dir] = e.target.value.split(':'); st.offset = 0; load(); } });
  sortSel.input.setAttribute('aria-label', 'Sort members');
  if (st.payment !== 'all') pay.set(st.payment);

  let token = 0;
  async function load() {
    const my = ++token;
    listHost.setAttribute('aria-busy', 'true');
    try {
      const r = await api.get('/api/members', { q: st.q, status: st.status, payment: st.payment, plan_id: st.plan_id, sort: st.sort, dir: st.dir, limit: LIMIT, offset: st.offset });
      if (my !== token) return;
      segHost.replaceChildren(segmented([
        { id: 'all', label: 'All', count: r.counts.all }, { id: 'active', label: 'Active', count: r.counts.active },
        { id: 'expiring', label: 'Expiring', count: r.counts.expiring }, { id: 'expired', label: 'Expired', count: r.counts.expired }], st.status, (id) => { st.status = id; st.offset = 0; load(); }, 'Filter by membership status'));
      const filtered = st.q || st.status !== 'all' || st.payment !== 'all' || st.plan_id !== 'all';
      listHost.replaceChildren(h('div', { class: 'panel panel-flush' },
        dataTable({ caption: 'Members', columns: memberColumns({ actions: (m) => rowActions(m, plans, load) }), rows: r.items, onRowClick: (m) => { location.hash = `#/members/${m.id}`; },
          empty: emptyState({ icon: 'users', title: filtered ? 'No members match these filters' : 'No members yet', text: filtered ? 'Try a different search or clear the filters.' : 'Add your first member to get started.',
            action: filtered ? btn('Clear filters', { onClick: () => { st.q = ''; st.status = 'all'; st.payment = 'all'; st.plan_id = 'all'; search.set(''); pay.set('all'); planSel.set('all'); load(); } }) : btn('Add member', { kind: 'primary', href: '#/add-member' }) }) }),
        pager({ total: r.total, limit: LIMIT, offset: st.offset, onPage: (o) => { st.offset = o; load(); window.scrollTo({ top: 0 }); } })));
    } catch (e) { if (my === token) listHost.replaceChildren(errorState(e, load)); }
    finally { listHost.removeAttribute('aria-busy'); }
  }

  const exportBtn = btn('Export CSV', { icon: 'download', onClick: (e) => busy(e.currentTarget, async () => { try { await api.download('/api/members/export.csv'); } catch (err) { toastError(err); } }) });
  const importBtn = btn('Import CSV', { icon: 'upload', onClick: () => importDialog(load) });
  const view = h('div', null,
    pageHeader('Members', { subtitle: 'Search, filter and manage everyone on your register.', actions: [exportBtn, importBtn, btn('Add member', { kind: 'primary', icon: 'userplus', href: '#/add-member' })] }),
    h('div', { class: 'toolbar' }, h('div', { class: 'search grow' }, icon('search', 16), search.input), pay.input, planSel.input, sortSel.input),
    h('div', { class: 'toolbar' }, segHost), listHost);
  listHost.append(loading());
  await load();
  if (query.import) setTimeout(() => importDialog(load), 50);
  return view;
}

const TEMPLATE = 'full_name,phone,plan,joining_date,amount_paid,payment_method,notes\nAsha Verma,9876500101,Monthly,2026-01-05,1500,upi,\n';

function importDialog(done) {
  const text = field({ label: 'Paste CSV data', name: 'csv', type: 'textarea', rows: 7, placeholder: TEMPLATE, wide: true, hint: 'First row must be the column names. Required: full_name, phone, plan. Optional: joining_date, amount_paid, payment_method, notes.' });
  const fileIn = h('input', { type: 'file', accept: '.csv,text/csv,text/plain', class: 'input', 'aria-label': 'Choose a CSV file', onChange: async (e) => {
    const f = e.target.files[0]; if (!f) return;
    if (f.size > 900 * 1024) { toast('That file is too large (limit about 900 KB).', 'error'); return; }
    text.set(await f.text()); result.replaceChildren(); go.hidden = true; } });
  const result = h('div', { 'aria-live': 'polite' });
  const alert = formAlert();
  const check = btn('Check file', { icon: 'eye' });
  const go = btn('Import', { kind: 'primary', icon: 'upload' }); go.hidden = true;
  const tpl = btn('Download template', { size: 'sm', icon: 'download', onClick: () => {
    const url = URL.createObjectURL(new Blob([TEMPLATE], { type: 'text/csv' })); const a = h('a', { href: url, download: 'gymos-import-template.csv' }); document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 1500); } });
  const m = modal({ title: 'Import members from CSV', size: 'lg', description: 'Nothing is saved until you press Import. Duplicates (same phone and name) are skipped. No WhatsApp messages are sent for imported members.',
    content: h('div', { class: 'stack' }, h('div', { class: 'btn-row' }, fileIn, tpl), text.el, alert.el, result, modalFooter(btn('Close', { onClick: () => m.close('cancel') }), check, go)) });
  const render = (r) => {
    result.replaceChildren(h('div', { class: 'stats-row' }, h('div', null, h('strong', null, r.created), r.dry_run ? ' will be created' : ' created'), h('div', null, h('strong', null, r.skipped.length), ' skipped'), h('div', null, h('strong', null, r.errors.length), ' with errors')),
      r.errors.length ? dataTable({ caption: 'Rows with errors', columns: [{ label: 'Row', key: 'row' }, { label: 'Problem', render: (e) => e.reason }], rows: r.errors.slice(0, 50) }) : null,
      r.skipped.length ? dataTable({ caption: 'Skipped rows', columns: [{ label: 'Row', key: 'row' }, { label: 'Why', render: (e) => e.reason }], rows: r.skipped.slice(0, 50) }) : null);
  };
  async function run(dry, btnEl) {
    alert.clear();
    if (!text.get().trim()) { alert.set('Paste CSV data or choose a file first.'); return; }
    try { const r = await busy(btnEl, () => api.post('/api/members/import', { csv: text.get(), dry_run: dry })); render(r);
      if (dry) { go.hidden = r.created === 0; go.querySelector('span').textContent = `Import ${r.created} member${r.created === 1 ? '' : 's'}`; }
      else { toast(`${r.created} member${r.created === 1 ? '' : 's'} imported.`, 'ok'); m.close('ok'); done && done(); } }
    catch (e) { alert.set(e.fields ? Object.values(e.fields).join(' ') : e.message); }
  }
  check.addEventListener('click', () => run(true, check)); go.addEventListener('click', () => run(false, go));
  text.input.addEventListener('input', () => { go.hidden = true; });
}
