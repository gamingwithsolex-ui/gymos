import { h, icon, mount } from '../dom.js';
import * as api from '../api.js';
import { session } from '../session.js';
import { pageHeader, panel, btn, field, formAlert, wireForm, formGrid, dataTable, pager, emptyState, errorState, loading, badge, note, toast, toastError, busy, copyBox, confirmDialog, kv, modal, modalFooter } from '../ui.js';
import * as F from '../fmt.js';

const TABS = [['profile', 'Gym profile'], ['integrations', 'Integrations'], ['account', 'Account & security'], ['audit', 'Audit log']];

export default async function settings({ query }) {
  const state = { tab: query.tab || 'integrations' };
  const body = h('div', { role: 'tabpanel', id: 'tab-body' });
  const bar = h('div', { class: 'subnav', role: 'tablist', 'aria-label': 'Settings sections' });
  const views = { profile: profileTab, integrations: integrationsTab, account: accountTab, audit: auditTab };
  function draw() {
    mount(bar, TABS.map(([id, label]) => h('a', { href: '#', role: 'tab', id: `stab-${id}`, class: id === state.tab ? 'active' : '', 'aria-selected': String(id === state.tab), 'aria-controls': 'tab-body', tabindex: id === state.tab ? 0 : -1,
      onClick: (e) => { e.preventDefault(); select(id); }, onKeydown: (e) => { const i = TABS.findIndex((t) => t[0] === state.tab); if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') { const n = TABS[(i + (e.key === 'ArrowRight' ? 1 : TABS.length - 1)) % TABS.length][0]; select(n); document.getElementById(`stab-${n}`).focus(); } } }, label)));
  }
  async function select(id) {
    state.tab = id; draw(); body.setAttribute('aria-labelledby', `stab-${id}`); mount(body, loading());
    try { mount(body, await views[id](() => select(id))); } catch (e) { mount(body, errorState(e, () => select(id))); }
  }
  const view = h('div', null, pageHeader('Settings', { subtitle: 'Your gym details, connections and security.' }), bar, body);
  await select(state.tab);
  return view;
}

// ------------------------------------------------------------------ profile
async function profileTab(reload) {
  const { gym } = await api.get('/api/gym');
  const f = {};
  f.name = field({ label: 'Gym name', name: 'name', value: gym.name, required: true, maxlength: 80 });
  f.owner_name = field({ label: 'Owner name', name: 'owner_name', value: gym.owner_name, required: true, maxlength: 80 });
  f.owner_phone = field({ label: 'Owner WhatsApp number', name: 'owner_phone', value: gym.owner_phone, required: true, inputmode: 'tel', hint: 'Your daily report is sent here.' });
  f.contact_phone = field({ label: 'Gym contact number', name: 'contact_phone', value: gym.contact_phone, inputmode: 'tel', hint: 'Shown to members in reminders so they know who to call.' });
  f.contact_email = field({ label: 'Contact email', name: 'contact_email', type: 'email', value: gym.contact_email });
  f.address = field({ label: 'Address', name: 'address', type: 'textarea', rows: 2, value: gym.address, maxlength: 240, wide: true });
  const alert = formAlert(); const submit = btn('Save changes', { kind: 'primary', type: 'submit' });
  const form = h('form', { novalidate: true, class: 'stack' }, formGrid(f.name.el, f.owner_name.el, f.owner_phone.el, f.contact_phone.el, f.contact_email.el, f.address.el), alert.el, h('div', { class: 'form-actions' }, submit));
  wireForm(form, { fields: f, alert, submitButton: submit, async submit() {
    const r = await api.put('/api/gym', Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v.get()])));
    session.gym = { ...session.gym, name: r.gym.name, owner_name: r.gym.owner_name }; toast('Gym profile saved.', 'ok'); window.dispatchEvent(new CustomEvent('gymos:reshell'));
  } });

  // logo
  const logoUrl = gym.has_logo ? `/api/gym/logo?t=${Date.now()}` : null;
  const preview = h('div', { class: 'logo-preview' }, logoUrl ? h('img', { src: logoUrl, alt: `${gym.name} logo` }) : h('span', null, F.initials(gym.name)));
  const file = h('input', { type: 'file', accept: 'image/png,image/jpeg,image/webp', class: 'input', 'aria-label': 'Choose a logo image' });
  const up = btn('Upload logo', { icon: 'upload', onClick: (e) => busy(e.currentTarget, async () => {
    const fl = file.files[0]; if (!fl) { toast('Choose an image first.', 'warn'); return; }
    if (fl.size > 512 * 1024) { toast('The logo must be 512 KB or smaller.', 'error'); return; }
    const data = await new Promise((res, rej) => { const r = new FileReader(); r.onload = () => res(String(r.result)); r.onerror = rej; r.readAsDataURL(fl); });
    try { await api.put('/api/gym/logo', { content_type: fl.type, data_base64: data }); toast('Logo updated.', 'ok'); window.dispatchEvent(new CustomEvent('gymos:reshell')); reload(); } catch (err) { toastError(err); }
  }) });
  const rm = gym.has_logo ? btn('Remove', { kind: 'danger', onClick: async () => { try { await api.del('/api/gym/logo'); toast('Logo removed.', 'ok'); window.dispatchEvent(new CustomEvent('gymos:reshell')); reload(); } catch (e) { toastError(e); } } }) : null;
  return h('div', { class: 'grid-2 grid-2-wide' }, panel('Gym details', form), panel('Logo', h('div', { class: 'stack' }, preview, file, h('p', { class: 'hint' }, 'PNG, JPEG or WebP, up to 512 KB. Shown in the sidebar.'), h('div', { class: 'btn-row' }, up, rm))));
}

// ------------------------------------------------------------------ integrations
const STATE_META = {
  connected: { kind: 'ok', label: 'Connected' }, pending: { kind: 'info', label: 'Not verified yet' }, disconnected: { kind: 'neutral', label: 'Not connected' },
  misconfigured: { kind: 'bad', label: 'Needs attention' }, mock: { kind: 'mock', label: 'Mock mode' }, demo: { kind: 'mock', label: 'Demo' },
};
const stateBadge = (c) => badge((STATE_META[c.state] || STATE_META.disconnected).label, (STATE_META[c.state] || STATE_META.disconnected).kind);

function checklist(checks) {
  return h('ul', { class: 'checks' }, checks.map((c) => h('li', { class: c.ok === true ? 'ok' : c.ok === false ? 'bad' : 'na' },
    icon(c.ok === true ? 'check' : c.ok === false ? 'x' : 'info', 15), h('div', null, h('strong', null, c.name), h('div', { class: 'muted small' }, c.detail)))));
}
function card(title, c, body, actions) {
  return h('section', { class: ['panel', 'integ', `integ-${c.state}`] }, h('div', { class: 'panel-head' }, h('div', null, h('h2', null, title), h('p', { class: 'muted small' }, c.detail)), stateBadge(c)),
    h('div', { class: 'stack' }, checklist(c.checks || []), body, actions && h('div', { class: 'btn-row' }, actions), c.last_check_at ? h('p', { class: 'hint' }, `Last checked ${F.datetime(c.last_check_at)}`) : null));
}

async function integrationsTab(reload) {
  const [st, wh] = await Promise.all([api.get('/api/integrations'), api.get('/api/integrations/webhook-info')]);
  const demo = session.isDemo;
  const sum = ['whatsapp', 'sheets', 'form', 'n8n', 'templates'].map((k) => [k, st[k]]);
  const overview = h('div', { class: 'integ-summary', role: 'list', 'aria-label': 'Integration status' }, [['WhatsApp Cloud API', st.whatsapp], ['Google Sheets', st.sheets], ['Google Form', st.form], ['n8n automation', st.n8n], ['Message templates', st.templates]].map(([n, c]) => h('div', { class: 'integ-pill', role: 'listitem' }, h('span', null, n), stateBadge(c))));

  // --- WhatsApp
  const wc = st.whatsapp.config; const wf = {};
  wf.phone_number_id = field({ label: 'Phone number ID', name: 'phone_number_id', value: wc.phone_number_id, inputmode: 'numeric', autocomplete: 'off', hint: 'WhatsApp Manager → API setup. Not the phone number itself.' });
  wf.waba_id = field({ label: 'WhatsApp Business Account ID', name: 'waba_id', value: wc.waba_id, inputmode: 'numeric', autocomplete: 'off', hint: 'Needed to read template approval status.' });
  const secretField = (name, label, set, hint, help) => field({ label, name, type: 'password', autocomplete: 'new-password', placeholder: set ? `Saved (${hint}) – leave empty to keep` : 'Not set', hint: help });
  wf.access_token = secretField('access_token', 'Access token', wc.access_token_set, wc.access_token_hint, 'Use a permanent System User token. Stored encrypted; never shown again.');
  wf.app_secret = secretField('app_secret', 'App secret', wc.app_secret_set, wc.app_secret_hint, 'Used to verify that delivery webhooks really come from Meta.');
  wf.verify_token = secretField('verify_token', 'Webhook verify token', wc.verify_token_set, wc.verify_token_hint, 'Any random string; paste the same value into Meta’s webhook setup.');
  const walert = formAlert(); const wsave = btn('Save credentials', { kind: 'primary', type: 'submit', disabled: demo });
  const wform = h('form', { novalidate: true, class: 'stack' }, formGrid(wf.phone_number_id.el, wf.waba_id.el, wf.access_token.el, wf.app_secret.el, wf.verify_token.el), walert.el, h('div', { class: 'form-actions' }, wsave));
  wireForm(wform, { fields: wf, alert: walert, submitButton: wsave, async submit() {
    const body = {}; for (const [k, v] of Object.entries(wf)) { const val = v.get().trim(); if (val) body[k] = val; }
    if (!Object.keys(body).length) { walert.set('Enter at least one value to save.'); return; }
    await api.put('/api/integrations/whatsapp', body); toast('WhatsApp settings saved. Press “Verify with Meta” to test them.', 'ok'); reload();
  } });
  const verify = btn('Verify with Meta', { icon: 'shield', disabled: demo, onClick: (e) => busy(e.currentTarget, async () => { try { const r = await api.post('/api/integrations/whatsapp/validate'); const c = r.whatsapp; toast(c.state === 'connected' ? 'WhatsApp is connected.' : `WhatsApp check: ${c.detail}`, c.state === 'connected' ? 'ok' : 'warn'); reload(); } catch (err) { toastError(err); } }) });
  const whInfo = h('div', { class: 'stack' }, h('div', null, h('div', { class: 'label' }, 'Callback URL (paste into Meta → WhatsApp → Configuration)'), copyBox(wh.callback_url, { label: 'Callback URL' })),
    h('p', { class: 'hint' }, 'Subscribe to the “messages” field. Verify token and app secret must match the values saved above.'));
  const waCard = card('WhatsApp Cloud API', st.whatsapp, h('details', { class: 'plain-details' }, h('summary', null, demo ? 'Credentials (disabled in the demo)' : 'Edit credentials'), wform, h('hr'), whInfo), [verify]);

  // --- Sheets
  const sf = field({ label: 'Spreadsheet ID', name: 'spreadsheet_id', value: st.sheets.spreadsheet_id || '', autocomplete: 'off', hint: 'The long ID in the sheet’s URL: docs.google.com/spreadsheets/d/<ID>/edit. Share the sheet with your n8n Google account.' });
  const salert = formAlert(); const ssave = btn('Save', { type: 'submit', kind: 'primary', disabled: demo });
  const sform = h('form', { novalidate: true, class: 'stack' }, sf.el, salert.el, h('div', { class: 'form-actions' }, ssave));
  wireForm(sform, { fields: { spreadsheet_id: sf }, alert: salert, submitButton: ssave, async submit() { await api.put('/api/integrations/sheets', { spreadsheet_id: sf.get().trim() }); toast('Spreadsheet saved.', 'ok'); reload(); } });
  const sheetsCard = card('Google Sheets mirror', st.sheets, sform, [btn('Re-check', { icon: 'refresh', disabled: demo, onClick: (e) => busy(e.currentTarget, async () => { try { await api.post('/api/integrations/sheets/validate'); reload(); } catch (err) { toastError(err); } }) })]);

  // --- Form
  const ff = field({ label: 'Registration form link', name: 'form_url', value: st.form.form_url || '', hint: 'The public link of your Google Form (docs.google.com/forms/…). Share it with new members.' });
  const falert = formAlert(); const fsave = btn('Save', { type: 'submit', kind: 'primary', disabled: demo });
  const keyBox = h('div'); 
  const rotate = btn(st.form.key_hint ? 'Rotate intake key' : 'Generate intake key', { icon: 'key', disabled: demo, onClick: async () => {
    if (st.form.key_hint && !(await confirmDialog({ title: 'Rotate the intake key?', message: 'The current key stops working immediately. Update it in your n8n credential straight away or form submissions will be rejected.', confirmLabel: 'Rotate key', danger: true }))) return;
    try { const r = await api.post('/api/integrations/form/rotate-key'); mount(keyBox, note(h('div', { class: 'stack' }, h('strong', null, 'Copy this key now – it is shown only once.'), copyBox(r.key, { label: 'Intake key' })), 'warn')); toast('New intake key generated.', 'ok'); } catch (e) { toastError(e); } } });
  const fform = h('form', { novalidate: true, class: 'stack' }, ff.el, falert.el, h('div', { class: 'form-actions' }, fsave));
  wireForm(fform, { fields: { form_url: ff }, alert: falert, submitButton: fsave, async submit() { await api.put('/api/integrations/form', { form_url: ff.get().trim() }); toast('Form link saved.', 'ok'); reload(); } });
  const formCard = card('Google Form registration', st.form, h('div', { class: 'stack' }, fform, h('div', null, h('div', { class: 'label' }, 'Intake endpoint (used by n8n)'), copyBox(st.form.intake_url, { label: 'Intake endpoint' })), st.form.key_hint ? h('p', { class: 'hint' }, `Current key ends in ${st.form.key_hint}.`) : null, keyBox), [rotate]);

  // --- n8n
  const nf = field({ label: 'n8n webhook URL', name: 'webhook_url', value: st.n8n.webhook_url || '', placeholder: 'https://n8n.example.com/webhook/…', hint: 'The production URL of workflow 01 (New Member Registration). Must be https.' });
  const nalert = formAlert(); const nsave = btn('Save', { type: 'submit', kind: 'primary', disabled: demo });
  const nform = h('form', { novalidate: true, class: 'stack' }, nf.el, nalert.el, h('div', { class: 'form-actions' }, nsave));
  wireForm(nform, { fields: { webhook_url: nf }, alert: nalert, submitButton: nsave, async submit() { await api.put('/api/integrations/n8n', { webhook_url: nf.get().trim() }); toast('n8n URL saved.', 'ok'); reload(); } });
  const n8nCard = card('n8n automation', st.n8n, nform, [btn('Test connection', { icon: 'play', disabled: demo, onClick: (e) => busy(e.currentTarget, async () => { try { const r = await api.post('/api/integrations/n8n/validate'); toast(r.n8n.state === 'connected' ? 'n8n responded.' : r.n8n.detail, r.n8n.state === 'connected' ? 'ok' : 'warn'); reload(); } catch (err) { toastError(err); } }) })]);

  // --- templates
  const tplCard = card('Message templates', st.templates, null, [btn('Edit templates', { icon: 'edit', href: '#/automation?tab=templates' })]);

  return h('div', { class: 'stack' }, demo ? note('This is the demo gym: integrations are shown for reference, cannot be edited, and nothing is ever sent.', 'warn') : note('Nothing here is marked “Connected” unless it has actually been verified. Until then, messages are not delivered.', 'info'),
    overview, waCard, h('div', { class: 'grid-2' }, formCard, sheetsCard), n8nCard, tplCard);
}

// ------------------------------------------------------------------ account
async function accountTab() {
  const f = {};
  f.current_password = field({ label: 'Current password', name: 'current_password', type: 'password', autocomplete: 'current-password', required: true });
  f.new_password = field({ label: 'New password', name: 'new_password', type: 'password', autocomplete: 'new-password', required: true, hint: 'At least 10 characters with letters and numbers.' });
  f.again = field({ label: 'Repeat new password', name: 'again', type: 'password', autocomplete: 'new-password', required: true });
  const alert = formAlert(); const submit = btn('Change password', { kind: 'primary', type: 'submit' });
  const form = h('form', { novalidate: true, class: 'stack' }, f.current_password.el, f.new_password.el, f.again.el, alert.el, h('div', { class: 'form-actions' }, submit));
  wireForm(form, { fields: f, alert, submitButton: submit, async submit() {
    if (f.new_password.get() !== f.again.get()) { f.again.error('The two passwords do not match.'); return; }
    await api.post('/api/auth/change-password', { current_password: f.current_password.get(), new_password: f.new_password.get() });
    toast('Password changed. Other devices were signed out.', 'ok'); form.reset();
  } });
  return h('div', { class: 'grid-2 grid-2-wide' }, panel('Change password', form),
    panel('Your account', kv([['Name', session.user.name], ['Email', session.user.email], ['Role', session.isAdmin ? 'Platform administrator' : 'Gym owner'], ['Gym', session.gym?.name], ['Timezone', session.gym?.timezone]])));
}

// ------------------------------------------------------------------ audit
async function auditTab() {
  const LIMIT = 25; const st = { offset: 0 }; const host = h('div');
  async function load() {
    try {
      const r = await api.get('/api/audit', { limit: LIMIT, offset: st.offset });
      host.replaceChildren(h('div', { class: 'panel panel-flush' }, dataTable({ caption: 'Audit log', rows: r.items, columns: [
        { label: 'When', primary: true, render: (a) => F.datetime(a.ts) }, { label: 'Who', render: (a) => a.actor + (a.acting_as_admin ? ' (platform admin)' : '') },
        { label: 'Action', render: (a) => a.action }, { label: 'Item', render: (a) => (a.entity_type ? `${F.titleCase(a.entity_type)} ${a.entity_id || ''}` : '—') }],
        empty: emptyState({ icon: 'shield', title: 'No activity recorded yet' }) }), pager({ total: r.total, limit: LIMIT, offset: st.offset, onPage: (o) => { st.offset = o; load(); } })));
    } catch (e) { host.replaceChildren(errorState(e, load)); }
  }
  await load();
  return h('div', { class: 'stack' }, note('Every change to members, payments, plans and settings is recorded here. Entries cannot be edited or deleted.', 'info'), host);
}
