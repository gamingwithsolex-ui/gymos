// Application shell: sidebar navigation, mode banners, mobile drawer, route outlet.
import { h, icon, mount, $$ } from './dom.js';
import { session } from './session.js';
import * as api from './api.js';
import { btn, toast, toastError, confirmDialog, dropdown, busy } from './ui.js';
import { renderRoute, go, defaultRoute } from './router.js';
import { initials, count } from './fmt.js';

const GYM_NAV = [
  ['overview', 'Overview', 'grid', '#/overview'],
  ['members', 'Members', 'users', '#/members'],
  ['add-member', 'Add member', 'userplus', '#/add-member'],
  ['plans', 'Membership plans', 'tag', '#/plans'],
  ['payments', 'Payments', 'card', '#/payments'],
  ['expiring', 'Expiring', 'clock', '#/expiring'],
  ['expired', 'Expired', 'alert', '#/expired'],
  ['automation', 'WhatsApp automation', 'chat', '#/automation'],
  ['reports', 'Reports', 'chart', '#/reports'],
  ['settings', 'Settings', 'sliders', '#/settings'],
];
const PLATFORM_NAV = [
  ['gyms', 'Gyms', 'building', '#/platform/gyms'],
  ['tokens', 'Automation tokens', 'key', '#/platform/tokens'],
  ['events', 'Platform events', 'bell', '#/platform/events'],
];

let counts = null;

export function renderShell(root) {
  const navEl = h('nav', { class: 'nav', 'aria-label': 'Main' });
  const platNav = h('nav', { class: 'nav', 'aria-label': 'Platform administration' });
  const bannerHost = h('div', { id: 'banners' });
  const outlet = h('main', { id: 'main', class: 'content', tabindex: '-1' });
  const topTitle = h('div', { class: 'topbar-title' }, 'GYM OS');
  const gymChip = h('div', { class: 'gym-chip' });
  const menuBtn = h('button', { class: 'icon-btn', type: 'button', 'aria-label': 'Open navigation', 'aria-expanded': 'false', 'aria-controls': 'sidebar', onClick: () => toggleNav(true) }, icon('menu', 22));
  const shell = h('div', { class: 'shell', id: 'shell' });

  function toggleNav(open) {
    shell.classList.toggle('nav-open', open);
    menuBtn.setAttribute('aria-expanded', String(open));
    if (open) { const first = sidebar.querySelector('a[aria-current="page"],a'); first && first.focus(); } else if (document.activeElement && sidebar.contains(document.activeElement)) menuBtn.focus();
  }

  const userMenu = dropdown({
    trigger: h('button', { class: 'btn btn-ghost btn-block', type: 'button', style: { justifyContent: 'flex-start', padding: '6px 8px', height: 'auto' }, 'aria-label': 'Account menu' },
      h('span', { class: 'avatar' }, initials(session.user.name)),
      h('span', { class: 'user-chip-text', style: { textAlign: 'left', flex: '1' } },
        h('div', { class: 'user-chip-name' }, session.user.name),
        h('div', { class: 'user-chip-role' }, session.isAdmin ? 'Platform admin' : 'Gym owner')),
      icon('chevD', 16)),
    align: 'left',
    items: [
      { label: 'Settings & password', icon: 'sliders', href: session.hasGym ? '#/settings' : null, onClick: () => { if (!session.hasGym) toast('Open a gym (Act as) to see its settings.', 'info'); } },
      { separator: true },
      { label: 'Sign out', icon: 'logout', onClick: signOut },
    ].filter((i) => i.separator || i.label),
  });
  userMenu.el.querySelector('.menu').style.bottom = 'calc(100% + 6px)'; userMenu.el.querySelector('.menu').style.top = 'auto';

  const sidebar = h('aside', { class: 'sidebar', id: 'sidebar', 'aria-label': 'Sidebar' },
    h('a', { class: 'brand', href: `#${defaultRoute()}` },
      h('span', { class: 'brand-mark' }, icon('mark', 20)), h('span', null, h('div', { class: 'brand-name' }, 'GYM OS'), h('div', { class: 'brand-sub' }, 'Membership & renewals'))),
    gymChip, navEl, platNav,
    h('div', { class: 'sidebar-foot' },
      h('div', null, h('span', { class: ['mode-chip', session.isDemo ? 'demo' : 'prod'] }, session.isDemo ? 'Demo mode' : 'Production')),
      userMenu.el));
  const topbar = h('header', { class: 'topbar' }, menuBtn, topTitle, session.isDemo ? h('span', { class: 'mode-chip demo' }, 'Demo') : null);
  const scrim = h('div', { class: 'scrim', onClick: () => toggleNav(false) });
  mount(shell, sidebar, scrim, h('div', { class: 'main-col' }, topbar, bannerHost, outlet));
  mount(root, shell);
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && shell.classList.contains('nav-open')) toggleNav(false); });
  sidebar.addEventListener('click', (e) => { if (e.target.closest('a[href^="#"]')) toggleNav(false); });

  function drawNav(activeId, section) {
    const gymItems = session.hasGym ? GYM_NAV : [];
    mount(navEl, session.hasGym && session.isAdmin ? h('div', { class: 'nav-label' }, 'Gym') : null,
      gymItems.map(([id, label, ic, href]) => {
        const c = id === 'expiring' ? counts?.expiring : id === 'expired' ? counts?.expired : null;
        return h('a', { href, 'aria-current': activeId === id ? 'page' : null }, icon(ic, 18), h('span', null, label),
          c ? h('span', { class: ['nav-count', id === 'expiring' && 'warn'] }, count(c)) : null);
      }));
    mount(platNav, session.isAdmin ? [h('div', { class: 'nav-label' }, 'Platform'),
      PLATFORM_NAV.map(([id, label, ic, href]) => h('a', { href, 'aria-current': activeId === 'platform' && section === id ? 'page' : null }, icon(ic, 18), h('span', null, label)))] : null);
  }

  function drawBanners() {
    const kids = [];
    if (session.actingGymId && session.gym) {
      kids.push(h('div', { class: 'banner banner-act', role: 'status' }, icon('eye', 16),
        h('span', null, h('strong', null, 'Acting as '), session.gym.name, ' – every change you make is recorded in that gym’s audit log.'),
        btn('Stop acting', { size: 'sm', onClick: stopActing })));
    }
    if (session.isDemo) {
      kids.push(h('div', { class: 'banner banner-demo', role: 'status' }, icon('warn', 16),
        h('span', null, h('strong', null, 'Demo mode '), '– dummy members and numbers. WhatsApp messages are simulated and never sent.'),
        btn('Reset demo data', { size: 'sm', icon: 'refresh', onClick: resetDemo })));
    }
    mount(bannerHost, kids);
  }

  async function drawGymChip() {
    if (!session.hasGym) { mount(gymChip, null); gymChip.hidden = true; return; }
    gymChip.hidden = false;
    let logo = null;
    try { const { gym } = await api.get('/api/gym'); if (gym.has_logo) logo = `/api/gym/logo?v=${encodeURIComponent(gym.name)}${Date.now() % 100000}`; } catch { /* the chip still works without a logo */ }
    mount(gymChip, h('div', { class: 'gym-logo' }, logo ? h('img', { src: logo, alt: '' }) : initials(session.gym.name)),
      h('div', { class: 'gym-chip-text' }, h('div', { class: 'gym-chip-name', title: session.gym.name }, session.gym.name), h('div', { class: 'gym-chip-meta' }, session.isDemo ? 'Demo gym' : session.gym.owner_name)));
  }
  async function loadCounts() {
    if (!session.hasGym) return;
    try { const r = await api.get('/api/members', { limit: 1 }); counts = r.counts; } catch { /* nav still works */ }
  }

  async function stopActing() {
    try { await api.post('/api/platform/act-as/stop'); session.set(await api.get('/api/auth/me')); window.dispatchEvent(new CustomEvent('gymos:reshell')); go('/platform/gyms'); }
    catch (e) { toastError(e); }
  }
  async function resetDemo() {
    const ok = await confirmDialog({ title: 'Reset demo data?', message: 'This wipes the demo gym’s members, payments and messages and re-creates the sample data. Only the demo gym is affected.', confirmLabel: 'Reset demo data', danger: true });
    if (!ok) return;
    try { await api.post('/api/demo/reset'); toast('Demo data has been reset.', 'ok'); await loadCounts(); await refreshRoute(); }
    catch (e) { toastError(e); }
  }
  async function signOut() {
    try { await api.post('/api/auth/logout', {}, { noAuthRedirect: true }); } catch { /* signing out locally anyway */ }
    session.clear(); window.dispatchEvent(new CustomEvent('gymos:signedout'));
  }

  let current = null;
  async function refreshRoute() {
    current = await renderRoute(outlet, (route) => {
      drawNav(route.nav, route.section || null); topTitle.textContent = route.title;
    });
    if (current) { loadCounts().then(() => drawNav(current.nav, current.section || null)); }
  }
  function onHash() { refreshRoute(); }
  function start(rebuild) {
    drawBanners(); drawGymChip(); drawNav(null);
  }
  start();
  window.addEventListener('hashchange', onHash);
  window.addEventListener('gymos:refresh', async () => { await loadCounts(); refreshRoute(); });
  refreshRoute();
  return { destroy() { window.removeEventListener('hashchange', onHash); } };
}
