// Boot: public config -> session -> sign-in screen or application shell.
import { h, mount, icon } from './dom.js';
import { session } from './session.js';
import * as api from './api.js';
import { renderShell } from './shell.js';
import { go, defaultRoute } from './router.js';
import { field, btn, wireForm, formAlert, note, toast } from './ui.js';

const root = document.getElementById('app');
let shellHandle = null;

function authCard(...kids) {
  return h('div', { class: 'auth' }, h('div', { class: 'auth-card' },
    h('div', { class: 'brand', style: { padding: 0 } }, h('span', { class: 'brand-mark' }, icon('mark', 20)), h('span', { class: 'brand-name' }, 'GYM OS')), kids));
}

function showLogin(message) {
  shellHandle && shellHandle.destroy(); shellHandle = null;
  root.inert = false;
  document.title = 'Sign in · GYM OS';
  const email = field({ label: 'Email', name: 'email', type: 'email', autocomplete: 'username', required: true });
  const password = field({ label: 'Password', name: 'password', type: 'password', autocomplete: 'current-password', required: true });
  const alert = formAlert();
  const submit = btn('Sign in', { kind: 'primary', type: 'submit', class: 'btn-block btn-lg' });
  const form = h('form', null, email.el, password.el, alert.el, submit);
  wireForm(form, {
    fields: { email, password }, alert, submitButton: submit,
    async submit() {
      const me = await api.post('/api/auth/login', { email: email.get().trim(), password: password.get() }, { noAuthRedirect: true });
      session.set(me); afterLogin();
    },
  });
  const demoOn = session.config?.demo_login;
  const demoBtn = demoOn && btn('Try the demo gym', { class: 'btn-block', icon: 'play', onClick: async (e) => {
    try { const me = await api.post('/api/auth/demo-login', {}, { noAuthRedirect: true }); session.set(me); afterLogin(); }
    catch (err) { alert.set(err.message); }
  } });
  mount(root, authCard(h('h1', null, 'Sign in'), h('p', { class: 'muted' }, 'Manage members, renewals and WhatsApp reminders.'),
    message && h('div', { style: { marginTop: '14px' } }, note(message, 'info')),
    form,
    demoOn && [h('div', { class: 'auth-sep' }, 'or'), demoBtn, h('p', { class: 'hint', style: { marginTop: '8px', textAlign: 'center' } }, 'Uses dummy data. Nothing is ever sent to WhatsApp.')],
    h('p', { class: 'auth-foot' }, 'Trouble signing in? Ask your GYM OS administrator to reset your password.')));
  email.input.focus();
}

function showPasswordChange() {
  shellHandle && shellHandle.destroy(); shellHandle = null;
  const cur = field({ label: 'Current (temporary) password', name: 'current_password', type: 'password', autocomplete: 'current-password', required: true });
  const next = field({ label: 'New password', name: 'new_password', type: 'password', autocomplete: 'new-password', required: true, hint: 'At least 10 characters with letters and numbers.' });
  const again = field({ label: 'Repeat new password', name: 'again', type: 'password', autocomplete: 'new-password', required: true });
  const alert = formAlert();
  const submit = btn('Set new password', { kind: 'primary', type: 'submit', class: 'btn-block btn-lg' });
  const form = h('form', null, cur.el, next.el, again.el, alert.el, submit);
  wireForm(form, {
    fields: { current_password: cur, new_password: next, again }, alert, submitButton: submit,
    async submit() {
      if (next.get() !== again.get()) { again.error('The two passwords do not match.'); return; }
      await api.post('/api/auth/change-password', { current_password: cur.get(), new_password: next.get() });
      session.set(await api.get('/api/auth/me')); toast('Password updated.', 'ok'); afterLogin();
    },
  });
  mount(root, authCard(h('h1', null, 'Choose a new password'),
    h('p', { class: 'muted' }, `Welcome${session.user ? ', ' + session.user.name : ''}. For security, replace your temporary password before continuing.`), form,
    h('p', { class: 'auth-foot' }, h('a', { href: '#', onClick: async (e) => { e.preventDefault(); try { await api.post('/api/auth/logout', {}, { noAuthRedirect: true }); } catch {} session.clear(); showLogin(); } }, 'Sign out'))));
  cur.input.focus();
}

function afterLogin() {
  if (session.user?.must_change_password) { showPasswordChange(); return; }
  if (!location.hash || location.hash === '#/' || location.hash === '#') location.hash = `#${defaultRoute()}`;
  shellHandle = renderShell(root);
}

api.on('unauthorized', () => { if (session.user) { session.clear(); showLogin('Your session ended. Please sign in again.'); } });
api.on('passwordChange', () => showPasswordChange());
window.addEventListener('gymos:reshell', () => { shellHandle && shellHandle.destroy(); shellHandle = renderShell(root); });
window.addEventListener('gymos:signedout', () => { location.hash = ''; showLogin(); });

(async function boot() {
  try { session.config = await api.get('/api/auth/config', null, { noAuthRedirect: true }); } catch { session.config = null; }
  try { session.set(await api.get('/api/auth/me', null, { noAuthRedirect: true })); afterLogin(); }
  catch { showLogin(); }
})();
