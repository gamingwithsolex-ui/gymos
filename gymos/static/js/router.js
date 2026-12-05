// Hash router. Each route lazily imports a page module whose default export is
//   async render(ctx) -> Node   (ctx: {params, query, section, refresh()})
import { session } from './session.js';
import { h, mount } from './dom.js';
import { loading, errorState } from './ui.js';

export const ROUTES = [
  { path: /^\/overview$/, mod: './pages/overview.js', nav: 'overview', title: 'Overview', gym: true },
  { path: /^\/members$/, mod: './pages/members.js', nav: 'members', title: 'Members', gym: true },
  { path: /^\/members\/(\d+)$/, mod: './pages/member.js', nav: 'members', title: 'Member profile', gym: true, params: ['id'] },
  { path: /^\/add-member$/, mod: './pages/addmember.js', nav: 'add-member', title: 'Add member', gym: true },
  { path: /^\/plans$/, mod: './pages/plans.js', nav: 'plans', title: 'Membership plans', gym: true },
  { path: /^\/payments$/, mod: './pages/payments.js', nav: 'payments', title: 'Payments', gym: true },
  { path: /^\/expiring$/, mod: './pages/expiry.js', nav: 'expiring', title: 'Expiring memberships', gym: true, section: 'expiring' },
  { path: /^\/expired$/, mod: './pages/expiry.js', nav: 'expired', title: 'Expired memberships', gym: true, section: 'expired' },
  { path: /^\/automation$/, mod: './pages/automation.js', nav: 'automation', title: 'WhatsApp automation', gym: true },
  { path: /^\/reports$/, mod: './pages/reports.js', nav: 'reports', title: 'Reports', gym: true },
  { path: /^\/settings$/, mod: './pages/settings.js', nav: 'settings', title: 'Settings', gym: true },
  { path: /^\/platform\/(gyms|tokens|events)$/, mod: './pages/platform.js', nav: 'platform', title: 'Platform', admin: true, params: ['section'] },
];

export function parseHash() {
  const raw = location.hash.replace(/^#/, '') || '';
  const [path, qs] = raw.split('?');
  return { path: path || '/', query: Object.fromEntries(new URLSearchParams(qs || '')) };
}
export function go(path, { replace = false } = {}) {
  const target = `#${path}`;
  if (location.hash === target) { window.dispatchEvent(new HashChangeEvent('hashchange')); return; }
  if (replace) location.replace(target); else location.hash = target;
}
export function defaultRoute() { return session.isAdmin && !session.hasGym ? '/platform/gyms' : '/overview'; }

let token = 0;
/** Render the route for the current hash into `container`. Returns the route (for nav highlighting) or null. */
export async function renderRoute(container, onRoute) {
  const { path, query } = parseHash();
  if (path === '/' || path === '') { go(defaultRoute(), { replace: true }); return null; }
  const route = ROUTES.find((r) => r.path.test(path));
  if (!route) { go(defaultRoute(), { replace: true }); return null; }
  if (route.admin && !session.isAdmin) { go('/overview', { replace: true }); return null; }
  if (route.gym && !session.hasGym) { go('/platform/gyms', { replace: true }); return null; }
  const my = ++token;
  const m = route.path.exec(path);
  const params = {};
  (route.params || []).forEach((k, i) => { params[k] = m[i + 1]; });
  if (route.section) params.section = route.section;
  onRoute && onRoute(route, path);
  document.title = `${route.title} · GYM OS`;
  mount(container, loading());
  const refresh = () => renderRoute(container, onRoute);
  try {
    const mod = await import(route.mod);
    const node = await mod.default({ params, query, route, refresh, path });
    if (my !== token) return route;                  // a newer navigation won the race
    mount(container, h('div', { class: 'view-enter' }, node));
    const title = container.querySelector('#page-title');
    if (title) title.focus({ preventScroll: true }); else container.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  } catch (err) {
    if (my !== token) return route;
    console.error(err);
    mount(container, errorState(err, refresh));
  }
  return route;
}
