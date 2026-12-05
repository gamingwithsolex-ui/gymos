import { h, icon, mount } from '../dom.js';
import * as api from '../api.js';
import { session } from '../session.js';
import { pageHeader, panel, btn, iconBtn, field, formAlert, wireForm, formGrid, dataTable, pager, emptyState, errorState, loading, badge, note, toast, toastError, busy, copyBox, confirmDialog, modal, modalFooter, subnav } from '../ui.js';
import * as F from '../fmt.js';

export default async function platform({ params }) {
  const nav = subnav([{ id: 'gyms', label: 'Gyms', href: '#/platform/gyms' }, { id: 'tokens', label: 'Automation tokens', href: '#/platform/tokens' }, { id: 'events', label: 'Platform events', href: '#/platform/events' }], params.section, 'Platform sections');
  const sections = { gyms: gymsSection, tokens: tokensSection, events: eventsSection };
  return h('div', null, pageHeader('Platform administration', { subtitle: 'Onboard and support the gyms you serve. You never see more than you need: acting as a gym is always recorded.' }), nav, await sections[params.section]());
}

function secretReveal(title, label, value, extra) {
  const m = modal({ title, size: 'md', dismissible: false, content: h('div', { class: 'stack' }, note('Copy this now. For security it is shown only once and cannot be retrieved later.', 'warn'), h('div', null, h('div', { class: 'label' }, label), copyBox(value, { label })), extra,
    modalFooter(btn('I have saved it', { kind: 'primary', onClick: () => m.close('ok') }))) });
}

// ------------------------------------------------------------------ gyms
async function gymsSection() {
  const host = h('div');
  async function load() {
    try {
      const [ov, r] = await Promise.all([api.get('/api/platform/overview'), api.get('/api/platform/gyms')]);
      const k = (label, v, sub) => h('div', { class: 'kpi' }, h('div', { class: 'kpi-top' }, h('span', { class: 'kpi-label' }, label)), h('div', { class: 'kpi-value' }, v), sub ? h('div', { class: 'kpi-sub' }, sub) : null);
      host.replaceChildren(h('div', { class: 'stack' },
        h('div', { class: 'kpi-grid' }, k('Gyms', F.count(ov.gyms.total), `${ov.gyms.active} active · ${ov.gyms.suspended} suspended`), k('Members (paying gyms)', F.count(ov.members_total)), k('Collected this month', F.inr(ov.collected_month), 'across paying gyms'),
          k('Messages (24h)', F.count(ov.messages_24h), `${ov.failed_messages_24h} failed`), k('Open events', F.count(ov.open_events), `WhatsApp mode: ${ov.whatsapp_mode}`)),
        h('div', { class: 'panel panel-flush' }, dataTable({ caption: 'Gyms', rows: r.items, columns: [
          { label: 'Gym', primary: true, render: (g) => h('div', { class: 'cell-stack' }, h('span', null, g.name, ' ', g.is_demo ? badge('Demo', 'mock') : null), h('span', { class: 'muted' }, `${g.slug} · ${g.owner_name}`)) },
          { label: 'Members', align: 'right', render: (g) => F.count(g.member_count) }, { label: 'Status', render: (g) => badge(F.titleCase(g.status), g.status === 'active' ? 'ok' : 'bad') },
          { label: 'WhatsApp', render: (g) => badge(F.titleCase(typeof g.whatsapp === 'object' ? g.whatsapp.state : g.whatsapp), (typeof g.whatsapp === 'object' ? g.whatsapp.state : g.whatsapp) === 'connected' ? 'ok' : 'neutral') },
          { label: 'Created', render: (g) => F.datetime(g.created_at) },
          { label: '', class: 'ta-right', render: (g) => h('div', { class: 'row-actions' }, btn('Act as', { size: 'sm', icon: 'eye', onClick: () => actAs(g) }), btn(g.status === 'active' ? 'Suspend' : 'Activate', { size: 'sm', kind: g.status === 'active' ? 'danger' : 'default', onClick: () => setStatus(g) }), btn('Reset password', { size: 'sm', kind: 'ghost', onClick: () => resetPw(g) })) }],
          empty: emptyState({ icon: 'building', title: 'No gyms yet', text: 'Onboard your first paying gym.', action: btn('New gym', { kind: 'primary', onClick: newGym }) }) }))));
    } catch (e) { host.replaceChildren(errorState(e, load)); }
  }
  async function actAs(g) {
    try { await api.post(`/api/platform/gyms/${g.id}/act-as`); session.set(await api.get('/api/auth/me')); window.dispatchEvent(new CustomEvent('gymos:reshell')); location.hash = '#/overview'; } catch (e) { toastError(e); }
  }
  async function setStatus(g) {
    const suspend = g.status === 'active';
    if (!(await confirmDialog({ title: `${suspend ? 'Suspend' : 'Activate'} ${g.name}?`, message: suspend ? 'The gym’s users are signed out immediately and automations stop. Data is kept.' : 'Users can sign in again and automations resume.', confirmLabel: suspend ? 'Suspend gym' : 'Activate gym', danger: suspend }))) return;
    try { await api.post(`/api/platform/gyms/${g.id}/status`, { status: suspend ? 'suspended' : 'active' }); toast(`${g.name} ${suspend ? 'suspended' : 'activated'}.`, 'ok'); load(); } catch (e) { toastError(e); }
  }
  async function resetPw(g) {
    if (!(await confirmDialog({ title: `Reset ${g.owner_name}’s password?`, message: 'A new temporary password is generated and the owner is signed out everywhere. They must choose a new password at next sign-in.', confirmLabel: 'Reset password', danger: true }))) return;
    try { const r = await api.post(`/api/platform/gyms/${g.id}/reset-password`); secretReveal('Temporary password', 'Temporary password', r.temporary_password, h('p', { class: 'muted small' }, `Send it to ${r.owner?.email || 'the owner'} through a private channel.`)); } catch (e) { toastError(e); }
  }
  function newGym() {
    const f = {};
    f.name = field({ label: 'Gym name', name: 'name', required: true, maxlength: 80 });
    f.owner_name = field({ label: 'Owner name', name: 'owner_name', required: true, maxlength: 80 });
    f.owner_email = field({ label: 'Owner email (login)', name: 'owner_email', type: 'email', required: true, autocomplete: 'off' });
    f.owner_phone = field({ label: 'Owner WhatsApp number', name: 'owner_phone', required: true, inputmode: 'tel', hint: 'Receives the daily report.' });
    f.contact_phone = field({ label: 'Gym contact number', name: 'contact_phone', inputmode: 'tel' });
    f.member_prefix = field({ label: 'Member ID prefix', name: 'member_prefix', maxlength: 5, placeholder: 'e.g. IFG', hint: 'Member IDs look like IFG-0001. Optional.' });
    f.slug = field({ label: 'Short name (URL)', name: 'slug', placeholder: 'e.g. iron-forge', hint: 'Lowercase letters and dashes. Optional.' });
    const alert = formAlert(); const submit = btn('Create gym', { kind: 'primary', type: 'submit' });
    const form = h('form', { novalidate: true }, formGrid(f.name.el, f.owner_name.el, f.owner_email.el, f.owner_phone.el, f.contact_phone.el, f.member_prefix.el, f.slug.el), alert.el, modalFooter(btn('Cancel', { onClick: () => m.close('cancel') }), submit));
    const m = modal({ title: 'Onboard a new gym', size: 'lg', description: 'Creates an isolated workspace with default plans and message templates, plus the owner’s login.', content: form });
    wireForm(form, { fields: f, alert, submitButton: submit, async submit() {
      const body = Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v.get().trim()]));
      const r = await api.post('/api/platform/gyms', body); m.close('ok'); load();
      secretReveal('Gym created', 'Temporary owner password', r.temporary_password, h('div', { class: 'stack' }, h('p', null, `Login: `, h('strong', null, r.owner.email)), h('p', { class: 'muted small' }, 'The owner must change this password at first sign-in. Next: connect WhatsApp under Settings → Integrations (use “Act as”).')));
    } });
  }
  await load();
  return h('div', { class: 'stack' }, h('div', { class: 'btn-row' }, btn('New gym', { kind: 'primary', icon: 'plus', onClick: newGym }), btn('Refresh', { icon: 'refresh', onClick: load })), host);
}

// ------------------------------------------------------------------ tokens
async function tokensSection() {
  const host = h('div');
  async function load() {
    try {
      const r = await api.get('/api/platform/tokens');
      host.replaceChildren(h('div', { class: 'panel panel-flush' }, dataTable({ caption: 'API tokens', rows: r.items, columns: [
        { label: 'Name', primary: true, render: (t) => t.name }, { label: 'Token', render: (t) => h('code', null, t.hint) }, { label: 'Created', render: (t) => F.datetime(t.created_at) },
        { label: 'Last used', render: (t) => (t.last_used_at ? F.relTime(t.last_used_at) : 'Never') }, { label: 'Status', render: (t) => (t.revoked_at ? badge('Revoked', 'bad') : badge('Active', 'ok')) },
        { label: '', class: 'ta-right', render: (t) => (t.revoked_at ? null : btn('Revoke', { size: 'sm', kind: 'danger', onClick: () => revoke(t) })) }],
        empty: emptyState({ icon: 'key', title: 'No tokens yet', text: 'Create a token for n8n so it can run jobs for every gym.' }) })));
    } catch (e) { host.replaceChildren(errorState(e, load)); }
  }
  async function revoke(t) { if (!(await confirmDialog({ title: `Revoke “${t.name}”?`, message: 'Anything using this token (for example n8n) stops working immediately.', confirmLabel: 'Revoke token', danger: true }))) return; try { await api.del(`/api/platform/tokens/${t.id}`); toast('Token revoked.', 'ok'); load(); } catch (e) { toastError(e); } }
  function create() {
    const name = field({ label: 'Token name', name: 'name', required: true, maxlength: 60, placeholder: 'e.g. n8n production', wide: true });
    const alert = formAlert(); const submit = btn('Create token', { kind: 'primary', type: 'submit' });
    const form = h('form', { novalidate: true }, name.el, alert.el, modalFooter(btn('Cancel', { onClick: () => m.close('cancel') }), submit));
    const m = modal({ title: 'New automation token', size: 'sm', content: form });
    wireForm(form, { fields: { name }, alert, submitButton: submit, async submit() { const r = await api.post('/api/platform/tokens', { name: name.get().trim() }); m.close('ok'); load(); secretReveal('Token created', 'Token (paste into the n8n credential)', r.token); } });
  }
  await load();
  return h('div', { class: 'stack' }, note('n8n authenticates with a platform token (Authorization: Bearer …). Tokens are stored hashed, so a lost token must be replaced, not recovered.', 'info'), h('div', { class: 'btn-row' }, btn('New token', { kind: 'primary', icon: 'plus', onClick: create })), host);
}

// ------------------------------------------------------------------ events
async function eventsSection() {
  const LIMIT = 25; const st = { offset: 0, unack: false }; const host = h('div');
  async function load() {
    try {
      const r = await api.get('/api/platform/events', { limit: LIMIT, offset: st.offset, acknowledged: st.unack ? 0 : undefined });
      host.replaceChildren(h('div', { class: 'panel panel-flush' }, dataTable({ caption: 'Platform events', rows: r.items, columns: [
        { label: 'When', primary: true, render: (e) => F.datetime(e.ts) }, { label: 'Source', render: (e) => e.source || '—' }, { label: 'Level', render: (e) => badge(F.titleCase(e.severity || 'error'), e.severity === 'info' ? 'info' : e.severity === 'warning' ? 'warn' : 'bad') },
        { label: 'What happened', render: (e) => h('div', { class: 'cell-stack' }, e.title, e.details && e.details.message ? h('span', { class: 'muted clip-2' }, e.details.message) : null) },
        { label: '', class: 'ta-right', render: (e) => (e.acknowledged_at ? badge('Acknowledged', 'neutral') : btn('Acknowledge', { size: 'sm', onClick: () => ack(e) })) }],
        empty: emptyState({ icon: 'check', title: 'No events', text: 'Errors reported by n8n and the platform appear here.' }) }), pager({ total: r.total, limit: LIMIT, offset: st.offset, onPage: (o) => { st.offset = o; load(); } })));
    } catch (e) { host.replaceChildren(errorState(e, load)); }
  }
  async function ack(e) { try { await api.post(`/api/platform/events/${e.id}/ack`); load(); } catch (err) { toastError(err); } }
  await load();
  return h('div', { class: 'stack' }, h('div', { class: 'btn-row' }, btn('Refresh', { icon: 'refresh', onClick: load })), host);
}
