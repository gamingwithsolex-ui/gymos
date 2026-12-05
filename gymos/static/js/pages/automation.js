import { h, icon, mount, debounce } from '../dom.js';
import * as api from '../api.js';
import { session } from '../session.js';
import { pageHeader, panel, btn, field, toggle, formAlert, wireForm, formGrid, dataTable, pager, emptyState, errorState, loading, badge, messageStatusBadge, modeTag, modal, modalFooter, note, toast, toastError, busy, segmented, confirmDialog, copyButton } from '../ui.js';
import * as F from '../fmt.js';

const JOBS = [
  { id: 'expiry_reminders', title: 'Expiry reminder', ic: 'clock', section: 'expiry_reminder', desc: (a) => `Messages members whose membership ends in exactly ${a.expiry_reminder.days_before} day${a.expiry_reminder.days_before === 1 ? '' : 's'}.`, when: (a) => a.expiry_reminder.send_time },
  { id: 'expiry_notices', title: 'Expiry notification', ic: 'alert', section: 'expiry_notice', desc: () => 'Marks lapsed memberships as expired and tells the member.', when: (a) => a.expiry_notice.send_time },
  { id: 'payment_reminders', title: 'Payment follow-up', ic: 'rupee', section: 'payment_reminder', desc: (a) => `Reminds members with a balance, ${a.payment_reminder.first_after_days} days after it began, then every ${a.payment_reminder.repeat_every_days} days (max ${a.payment_reminder.max_reminders}).`, when: (a) => a.payment_reminder.send_time },
  { id: 'daily_report', title: 'Daily owner report', ic: 'chart', section: 'daily_report', desc: () => 'Sends you the day’s numbers on WhatsApp.', when: (a) => a.daily_report.send_time },
];
const KIND_LABEL = { welcome: 'Welcome', expiry_reminder: 'Expiry reminder', expiry_notice: 'Expiry notice', payment_reminder: 'Payment reminder', renewal_confirmation: 'Renewal confirmation', daily_report: 'Daily report', test: 'Test message' };
const TEMPLATE_TITLE = KIND_LABEL;

export default async function automation({ query }) {
  const [sRes, integ] = await Promise.all([api.get('/api/automation/settings'), api.get('/api/integrations')]);
  const state = { settings: sRes.settings, wa: integ.whatsapp, tab: query.tab || 'activity' };
  const body = h('div');
  const tabs = [['activity', 'Activity & run'], ['schedules', 'Schedules'], ['templates', 'Message templates'], ['log', 'Message log']];
  const tabBar = h('div', { class: 'subnav', role: 'tablist', 'aria-label': 'Automation sections' });
  const views = { activity: activityTab, schedules: schedulesTab, templates: templatesTab, log: logTab };
  function drawTabs() {
    mount(tabBar, tabs.map(([id, label]) => h('a', { href: '#', role: 'tab', id: `tab-${id}`, class: id === state.tab ? 'active' : '', 'aria-selected': String(id === state.tab), 'aria-controls': 'tab-body', tabindex: id === state.tab ? 0 : -1,
      onClick: (e) => { e.preventDefault(); select(id); }, onKeydown: (e) => {
        const i = tabs.findIndex((t) => t[0] === state.tab); if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') { const n = tabs[(i + (e.key === 'ArrowRight' ? 1 : tabs.length - 1)) % tabs.length][0]; select(n); document.getElementById(`tab-${n}`).focus(); } } }, label)));
  }
  async function select(id) {
    state.tab = id; drawTabs(); body.setAttribute('role', 'tabpanel'); body.id = 'tab-body'; body.setAttribute('aria-labelledby', `tab-${id}`);
    mount(body, loading());
    try { mount(body, await views[id](state, reload)); } catch (e) { mount(body, errorState(e, () => select(id))); }
  }
  async function reload() { state.settings = (await api.get('/api/automation/settings')).settings; await select(state.tab); }

  const mode = waNote(state.wa);
  const view = h('div', null, pageHeader('WhatsApp automation', { subtitle: 'Reminders, notices and your daily report, sent through the official WhatsApp Cloud API.',
    actions: state.settings.enabled ? badge('Automation on', 'ok') : badge('Automation paused', 'warn') }), mode, tabBar, body);
  await select(state.tab);
  return view;
}

function waNote(wa) {
  if (wa.state === 'demo') return h('div', { class: 'mb' }, note('This is the demo gym: messages are simulated and listed in the log, but nothing is ever sent to WhatsApp.', 'warn'));
  if (wa.state === 'mock') return h('div', { class: 'mb' }, note('This server is in mock mode: messages are rendered and logged but not sent to WhatsApp.', 'warn'));
  if (wa.state === 'connected') return null;
  return h('div', { class: 'mb' }, note(h('span', null, `WhatsApp is not connected (${wa.label}). Messages cannot be delivered until you finish setup. `, h('a', { href: '#/settings' }, 'Open integration settings')), 'error'));
}

// ---------------------------------------------------------------- activity
async function activityTab(state, reload) {
  const a = state.settings;
  const runs = await api.get('/api/automation/runs', { limit: 15 });
  const cards = JOBS.map((j) => {
    const on = a.enabled && a[j.section].enabled;
    const prev = btn('Preview', { size: 'sm', icon: 'eye', onClick: (e) => run(j, true, e.currentTarget) });
    const go = btn('Run now', { size: 'sm', icon: 'play', onClick: (e) => run(j, false, e.currentTarget) });
    return h('div', { class: 'job' }, h('div', { class: 'job-head' }, h('span', { class: 'kpi-ic' }, icon(j.ic, 16)), h('h3', null, j.title), on ? badge(`Daily at ${j.when(a)}`, 'info') : badge('Off', 'neutral')),
      h('p', { class: 'muted small' }, j.desc(a)), h('div', { class: 'btn-row' }, prev, go));
  });
  async function run(j, dry, el) {
    try {
      const r = await busy(el, () => (dry ? api.get('/api/automation/preview', { job: j.id }) : api.post('/api/automation/run', { job: j.id })));
      resultDialog(j, r.results[0], dry); if (!dry) reload();
    } catch (e) { toastError(e); }
  }
  const test = btn('Send test message to owner', { icon: 'send', onClick: async (e) => {
    const ok = await confirmDialog({ title: 'Send a test message?', message: `A sample report is sent to the owner number on file (${session.gym.owner_name}).${state.wa.state === 'connected' ? ' This uses your real WhatsApp connection.' : ' WhatsApp is not live here, so it will be simulated or fail honestly.'}`, confirmLabel: 'Send test' });
    if (!ok) return;
    try { const r = await api.post('/api/automation/test-message'); toast(`Test message ${r.message.status}${r.message.delivery_mode === 'mock' ? ' (simulated)' : ''}.`, r.message.status === 'sent' ? 'ok' : 'warn'); reload(); } catch (err) { toastError(err); }
  } });
  const runTable = dataTable({ caption: 'Recent automation runs', rows: runs.items, columns: [
    { label: 'When', primary: true, render: (r) => F.datetime(r.started_at) }, { label: 'Job', render: (r) => F.titleCase(r.job) }, { label: 'Trigger', render: (r) => F.titleCase(r.trigger) },
    { label: 'Result', render: (r) => badge(F.titleCase(r.status), { success: 'ok', partial: 'warn', failed: 'bad', running: 'info', skipped: 'neutral' }[r.status] || 'neutral') },
    { label: 'Details', render: (r) => r.error ? h('span', { class: 'neg' }, r.error) : summarizeCounts(r.counts) }],
    empty: emptyState({ icon: 'clock', title: 'No runs yet', text: 'Runs appear here when n8n, the scheduler or you trigger a job.' }) });
  return h('div', { class: 'stack' }, h('div', { class: 'job-grid' }, cards), h('div', { class: 'btn-row' }, test),
    panel('Recent runs', runTable, { sub: 'Every execution is logged, including skipped and failed ones.' }));
}
function summarizeCounts(c) {
  if (!c) return '—';
  const bits = [];
  for (const k of ['queued', 'already_queued', 'sent', 'mock_sent', 'retry', 'dead', 'skipped', 'failed', 'opted_out', 'newly_expired']) if (c[k]) bits.push(`${c[k]} ${k.replace('_', ' ')}`);
  return bits.join(', ') || 'Nothing to do';
}
function resultDialog(j, r, dry) {
  const c = r.counts || {}; const cand = c.candidates || [];
  const skipped = r.status === 'skipped';
  const m = modal({ title: `${dry ? 'Preview' : 'Result'}: ${j.title}`, size: 'lg', content: h('div', { class: 'stack' },
    dry ? note('Preview only – nothing was queued or sent.', 'info') : null,
    skipped ? note(`Not run: ${F.titleCase(r.reason)}.`, 'warn') : h('div', { class: 'stats-row' }, ...[['queued', dry ? 'would be queued' : 'queued'], ['already_queued', 'already queued'], ['opted_out', 'opted out']].filter(([k]) => c[k] != null).map(([k, l]) => h('div', null, h('strong', null, c[k]), ' ', l))),
    cand.length ? dataTable({ caption: 'Members', rows: cand.slice(0, 100), columns: [
      { label: 'Member', primary: true, render: (x) => h('div', { class: 'cell-stack' }, x.member_name, h('span', { class: 'muted' }, `${x.member_code || 'Owner'} · ${x.phone}`)) },
      { label: 'Why', render: (x) => x.detail }, { label: 'Outcome', render: (x) => badge(F.titleCase(x.outcome || ''), { queued: 'ok', would_queue: 'info', already_queued: 'neutral', opted_out: 'neutral' }[x.outcome] || 'neutral') }] })
      : (skipped ? null : emptyState({ icon: 'check', title: 'Nobody to message right now', text: j.id === 'expiry_reminders' && c.target_expiry_date ? `No membership expires on ${F.date(c.target_expiry_date)}.` : 'No members match this job today.' })),
    cand[0]?.body_preview ? panel('Message preview', h('pre', { class: 'preview-text' }, cand[0].body_preview)) : null,
    modalFooter(btn('Close', { kind: 'primary', onClick: () => m.close('ok') }))) });
}

// ---------------------------------------------------------------- schedules
function schedulesTab(state, reload) {
  const a = JSON.parse(JSON.stringify(state.settings));
  const f = {};
  const mk = (key, label, o = {}) => (f[key] = field({ label, name: key, ...o }));
  const master = toggle({ label: 'Automation master switch', name: 'enabled', checked: a.enabled, description: 'Turn off to pause every automatic message for this gym.' });
  const num = (key, label, v, lo, hi, hint) => mk(key, label, { type: 'number', min: lo, max: hi, step: '1', value: String(v), hint });
  const tm = (key, label, v) => mk(key, label, { type: 'time', value: v, hint: `${session.gym.timezone || 'Asia/Kolkata'} time` });
  const tg = (key, label, on, desc) => (f[key] = toggle({ label, name: key, checked: on, description: desc }));
  const sec = (title, ...kids) => h('fieldset', { class: 'fs' }, h('legend', null, title), kids);
  const form = h('form', { class: 'stack', novalidate: true },
    panel(null, h('div', { class: 'stack' }, master.el, formGrid(num('expiring_window_days', 'Treat as “expiring” within (days)', a.expiring_window_days, 1, 60, 'Used for the Expiring list and your daily report.'), num('recent_expired_days', 'Count as “recently expired” for (days)', a.recent_expired_days, 1, 90)))),
    panel('Membership messages', h('div', { class: 'stack' },
      sec('Welcome message', tg('welcome_on', 'Send when a member registers', a.welcome.enabled)),
      sec('Renewal confirmation', tg('renewal_on', 'Send when a membership is renewed', a.renewal_confirmation.enabled)),
      sec('Expiry reminder', tg('rem_on', 'Remind before the membership ends', a.expiry_reminder.enabled), formGrid(num('rem_days', 'Days before expiry', a.expiry_reminder.days_before, 1, 30, 'Exactly this many days before the expiry date.'), tm('rem_time', 'Send at', a.expiry_reminder.send_time))),
      sec('Expiry notification', tg('notice_on', 'Tell members when their membership has expired', a.expiry_notice.enabled), formGrid(tm('notice_time', 'Send at', a.expiry_notice.send_time))))),
    panel('Payment follow-up', sec('Outstanding balances', tg('pay_on', 'Send payment reminders', a.payment_reminder.enabled), formGrid(
      num('pay_first', 'First reminder after (days)', a.payment_reminder.first_after_days, 0, 90, 'Counted from when the balance began.'), num('pay_repeat', 'Repeat every (days)', a.payment_reminder.repeat_every_days, 1, 90),
      num('pay_max', 'Maximum reminders', a.payment_reminder.max_reminders, 1, 10, 'Per outstanding balance – no endless nagging.'), mk('pay_min', 'Only if balance is at least', { type: 'number', min: '1', step: '1', prefix: '₹', value: String(a.payment_reminder.min_balance) }), tm('pay_time', 'Send at', a.payment_reminder.send_time)))),
    panel('Daily owner report', sec('WhatsApp summary to the owner', tg('rep_on', `Send to ${session.gym.owner_name}’s number`, a.daily_report.enabled), formGrid(tm('rep_time', 'Send at', a.daily_report.send_time)))));
  const alert = formAlert(); const submit = btn('Save schedules', { kind: 'primary', type: 'submit' });
  form.append(alert.el, h('div', { class: 'form-actions' }, submit));
  wireForm(form, { fields: f, alert, submitButton: submit, async submit() {
    const g = (k) => f[k].get();
    const body = { enabled: master.get(), expiring_window_days: Number(g('expiring_window_days')), recent_expired_days: Number(g('recent_expired_days')),
      welcome: { enabled: g('welcome_on') }, renewal_confirmation: { enabled: g('renewal_on') },
      expiry_reminder: { enabled: g('rem_on'), days_before: Number(g('rem_days')), send_time: g('rem_time') }, expiry_notice: { enabled: g('notice_on'), send_time: g('notice_time') },
      payment_reminder: { enabled: g('pay_on'), first_after_days: Number(g('pay_first')), repeat_every_days: Number(g('pay_repeat')), max_reminders: Number(g('pay_max')), min_balance: Number(g('pay_min')), send_time: g('pay_time') },
      daily_report: { enabled: g('rep_on'), send_time: g('rep_time') } };
    try { await api.put('/api/automation/settings', body); }
    catch (e) { if (e.fields) { const remap = { 'expiry_reminder.days_before': 'rem_days', 'expiry_reminder.send_time': 'rem_time', 'expiry_notice.send_time': 'notice_time', 'payment_reminder.first_after_days': 'pay_first', 'payment_reminder.repeat_every_days': 'pay_repeat', 'payment_reminder.max_reminders': 'pay_max', 'payment_reminder.min_balance': 'pay_min', 'payment_reminder.send_time': 'pay_time', 'daily_report.send_time': 'rep_time' }; const mapped = {}; for (const [k, v] of Object.entries(e.fields)) mapped[remap[k] || k] = v; e.fields = mapped; } throw e; }
    toast('Schedules saved.', 'ok'); reload();
  } });
  return form;
}

// ---------------------------------------------------------------- templates
async function templatesTab(state, reload) {
  const r = await api.get('/api/automation/templates');
  const wa = state.wa;
  return h('div', { class: 'stack' },
    note(h('span', null, 'WhatsApp only lets businesses start conversations with ', h('strong', null, 'Meta-approved templates'), '. Edit the wording here, submit the same text in Meta Business Manager, then mark it Approved once Meta approves it. Variables are filled in automatically. See the WhatsApp setup guide for step-by-step help.'), 'info'),
    r.items.map((t) => templateCard(t, reload)));
}
function approvalBadge(s) { return badge(F.titleCase(s), { approved: 'ok', pending: 'info', rejected: 'bad', paused: 'bad', missing: 'bad', draft: 'neutral', unknown: 'warn' }[s] || 'neutral'); }
function templateCard(t, reload) {
  const body = field({ label: 'Message text', name: 'body', type: 'textarea', rows: t.key === 'daily_report' ? 9 : 5, value: t.body, maxlength: 1024, wide: true });
  const metaName = field({ label: 'Template name at Meta', name: 'meta_name', value: t.meta_name, maxlength: 100, hint: 'Lowercase letters, digits, underscores.' });
  const lang = field({ label: 'Language code', name: 'language', value: t.language, maxlength: 10 });
  const cat = field({ label: 'Category', name: 'category', type: 'select', value: t.category, options: ['UTILITY', 'MARKETING', 'AUTHENTICATION'] });
  const appr = field({ label: 'Approval status', name: 'approval_status', type: 'select', value: t.approval_status, options: [['unknown', 'Unknown'], ['draft', 'Draft (not submitted)'], ['pending', 'Pending review at Meta'], ['approved', 'Approved by Meta'], ['rejected', 'Rejected by Meta'], ['paused', 'Paused'], ['missing', 'Not found at Meta']], hint: 'Only choose “Approved” after Meta has approved this exact text.' });
  const chips = h('div', { class: 'chips', role: 'group', 'aria-label': 'Insert variable' }, t.variables.map((v) => h('button', { type: 'button', class: 'chip', title: `Sample: ${t.sample_values[v]}`, onClick: () => insert(`{{${v}}}`) }, `{{${v}}}`)));
  function insert(txt) { const el = body.input; const s = el.selectionStart ?? el.value.length; const e = el.selectionEnd ?? s; el.setRangeText(txt, s, e, 'end'); el.focus(); el.dispatchEvent(new Event('input')); }
  const out = h('div', { 'aria-live': 'polite' });
  const alert = formAlert();
  const check = btn('Check compliance', { icon: 'shield', onClick: (e) => busy(e.currentTarget, doCheck) });
  const save = btn('Save template', { kind: 'primary', type: 'submit' });
  async function doCheck() {
    try {
      const { check: c } = await api.post(`/api/automation/templates/${t.key}/check`, { body: body.get(), meta_name: metaName.get(), language: lang.get(), category: cat.get() });
      mount(out, h('div', { class: 'stack' }, c.ok ? note('Looks good. This text follows Meta’s template rules we can check here.', 'ok') : note(h('div', null, h('strong', null, c.valid ? 'Warnings' : 'Problems'), h('ul', { class: 'plain-list' }, c.problems.map((p) => h('li', null, p)))), c.valid ? 'warn' : 'error'),
        panel('What members receive (sample data)', h('pre', { class: 'preview-text' }, c.preview)),
        h('details', null, h('summary', null, 'How this maps to Meta’s numbered variables'), h('pre', { class: 'preview-text' }, c.meta_body), copyButton(c.meta_body, 'Copy text for Meta', 'Template text copied'), dataTable({ caption: 'Parameter order', rows: c.sample_values, columns: [{ label: 'Meta', render: (x) => `{{${x.index}}}` }, { label: 'GYM OS variable', render: (x) => x.name }, { label: 'Sample', render: (x) => x.sample }] }))));
    } catch (e) { mount(out, note(e.fields?.body || e.message, 'error')); }
  }
  const form = h('form', { novalidate: true, class: 'stack' }, body.el, h('div', null, h('div', { class: 'label' }, 'Variables (click to insert)'), chips), formGrid(metaName.el, lang.el, cat.el, appr.el), alert.el, out,
    h('div', { class: 'form-actions' }, save, check));
  wireForm(form, { fields: { body, meta_name: metaName, language: lang, category: cat, approval_status: appr }, alert, submitButton: save, async submit() {
    await api.put(`/api/automation/templates/${t.key}`, { body: body.get(), meta_name: metaName.get(), language: lang.get(), category: cat.get(), approval_status: appr.get() });
    toast(`${TEMPLATE_TITLE[t.key]} template saved.`, 'ok'); reload();
  } });
  const d = h('details', { class: 'panel tpl', open: t.problems.length > 0 || undefined }, h('summary', null, h('span', { class: 'tpl-title' }, TEMPLATE_TITLE[t.key]), approvalBadge(t.approval_status), t.compliant ? badge('Compliant', 'ok') : badge(`${t.problems.length} issue${t.problems.length === 1 ? '' : 's'}`, 'warn'), icon('chevD', 16)), h('div', { class: 'tpl-body' }, form));
  return d;
}

// ---------------------------------------------------------------- message log
async function logTab(state) {
  const st = { status: 'all', kind: 'all', q: '', offset: 0 };
  const host = h('div'); const LIMIT = 20;
  const status = field({ name: 'status', type: 'select', value: 'all', options: [['all', 'Any status'], ['queued', 'Queued'], ['sent', 'Sent'], ['failed', 'Retrying'], ['dead', 'Failed'], ['skipped', 'Skipped']], onChange: (e) => { st.status = e.target.value; st.offset = 0; load(); } });
  status.input.setAttribute('aria-label', 'Filter by status');
  const kind = field({ name: 'kind', type: 'select', value: 'all', options: [['all', 'All types'], ...Object.entries(KIND_LABEL)], onChange: (e) => { st.kind = e.target.value; st.offset = 0; load(); } });
  kind.input.setAttribute('aria-label', 'Filter by type');
  const q = field({ name: 'q', type: 'search', placeholder: 'Search member name or ID', onInput: debounce((e) => { st.q = e.target.value.trim(); st.offset = 0; load(); }, 300) });
  q.input.setAttribute('aria-label', 'Search messages');
  async function load() {
    try {
      const r = await api.get('/api/automation/messages', { status: st.status, kind: st.kind, q: st.q, limit: LIMIT, offset: st.offset });
      host.replaceChildren(h('div', { class: 'panel panel-flush' }, dataTable({ caption: 'Message log', rows: r.items, columns: [
        { label: 'When', primary: true, render: (m) => F.datetime(m.sent_at || m.created_at) },
        { label: 'To', render: (m) => h('div', { class: 'cell-stack' }, m.member_name || (m.recipient_kind === 'owner' ? 'Owner' : m.member_code), h('span', { class: 'muted' }, `${m.member_code || ''} ${m.recipient_masked}`.trim())) },
        { label: 'Type', render: (m) => KIND_LABEL[m.kind] || m.kind },
        { label: 'Status', render: (m) => h('div', { class: 'cell-stack' }, h('div', { class: 'btn-row' }, messageStatusBadge(m.provider_status && m.status === 'sent' ? m.provider_status : (m.status === 'dead' ? 'failed' : m.status)), modeTag(m.delivery_mode)), (m.error_message || m.skip_reason) ? h('span', { class: 'muted' }, m.error_message || m.skip_reason) : null) },
        { label: 'Message', render: (m) => h('span', { class: 'clip', title: m.body_preview }, m.body_preview) },
        { label: '', class: 'ta-right', render: (m) => (['failed', 'dead'].includes(m.status) ? btn('Retry', { size: 'sm', icon: 'refresh', onClick: (e) => busy(e.currentTarget, async () => { try { await api.post(`/api/automation/messages/${m.id}/retry`); toast('Retry attempted.', 'ok'); load(); } catch (err) { toastError(err); } }) }) : null) }],
        empty: emptyState({ icon: 'chat', title: 'No messages yet', text: 'Messages appear here as soon as the first one is queued.' }) }),
        pager({ total: r.total, limit: LIMIT, offset: st.offset, onPage: (o) => { st.offset = o; load(); } })));
    } catch (e) { host.replaceChildren(errorState(e, load)); }
  }
  await load();
  return h('div', null, h('div', { class: 'toolbar' }, h('div', { class: 'grow' }, q.input), status.input, kind.input, btn('Refresh', { icon: 'refresh', onClick: load })), host);
}
