// API client: JSON in/out, CSRF header on writes, uniform error object, 401 -> sign-in screen.
import { session } from './session.js';

export class ApiError extends Error {
  constructor(status, body, fallback) {
    const e = (body && body.error) || {};
    super(e.message || fallback || 'Something went wrong.');
    this.status = status;
    this.code = e.code || 'error';
    this.fields = e.fields || null;
    this.requestId = e.request_id || '';
    this.body = e;
  }
}

const listeners = { unauthorized: [], passwordChange: [] };
export function on(evt, fn) { listeners[evt].push(fn); }
function emit(evt, arg) { listeners[evt].forEach((fn) => fn(arg)); }

const WRITES = new Set(['POST', 'PUT', 'PATCH', 'DELETE']);

function buildUrl(path, query) {
  if (!query) return path;
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(query)) {
    if (v === undefined || v === null || v === '' || v === 'all') continue;
    p.set(k, String(v));
  }
  const qs = p.toString();
  return qs ? `${path}?${qs}` : path;
}

async function send(method, path, { query, body, noAuthRedirect, retried } = {}) {
  const headers = { Accept: 'application/json' };
  const init = { method, headers, credentials: 'same-origin' };
  if (body !== undefined) { headers['Content-Type'] = 'application/json'; init.body = JSON.stringify(body); }
  if (WRITES.has(method) && session.csrf) headers['X-CSRF-Token'] = session.csrf;
  let res;
  try { res = await fetch(buildUrl(path, query), init); }
  catch { throw new ApiError(0, null, 'Cannot reach the server. Check your connection and try again.'); }
  return { res, retry: () => send(method, path, { query, body, noAuthRedirect, retried: true }), retried, noAuthRedirect };
}

async function parse(res) {
  if (res.status === 204) return {};
  const ct = res.headers.get('content-type') || '';
  if (ct.includes('application/json')) { try { return await res.json(); } catch { return {}; } }
  return {};
}

async function request(method, path, opts = {}) {
  const ctx = await send(method, path, opts);
  const { res } = ctx;
  const data = await parse(res);
  if (res.ok) return data;
  const err = new ApiError(res.status, data, res.status >= 500 ? 'The server had a problem. Try again in a moment.' : undefined);
  if (res.status === 403 && err.code === 'csrf' && !opts.retried) {
    try { const me = await get('/api/auth/me'); session.set(me); return request(method, path, { ...opts, retried: true }); } catch { /* fall through */ }
  }
  if (res.status === 401 && !opts.noAuthRedirect) emit('unauthorized', err);
  if (res.status === 403 && err.code === 'password_change_required') emit('passwordChange', err);
  throw err;
}

export const get = (path, query, opts) => request('GET', path, { query, ...opts });
export const post = (path, body = {}, opts) => request('POST', path, { body, ...opts });
export const put = (path, body = {}, opts) => request('PUT', path, { body, ...opts });
export const patch = (path, body = {}, opts) => request('PATCH', path, { body, ...opts });
export const del = (path, body, opts) => request('DELETE', path, { body, ...opts });

/** Download a file response (CSV etc.) through fetch so the session cookie and error handling apply. */
export async function download(path, query, filename) {
  const ctx = await send('GET', path, { query });
  if (!ctx.res.ok) {
    const data = await parse(ctx.res);
    const err = new ApiError(ctx.res.status, data, 'Download failed.');
    if (ctx.res.status === 401) emit('unauthorized', err);
    throw err;
  }
  const blob = await ctx.res.blob();
  const cd = ctx.res.headers.get('content-disposition') || '';
  const m = /filename="?([^";]+)"?/i.exec(cd);
  const name = filename || (m && m[1]) || 'download.csv';
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}
