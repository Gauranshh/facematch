export class ApiError extends Error {
  constructor(status, detail) {
    super(typeof detail === 'string' ? detail : (detail && detail.message) || 'Something went wrong');
    this.status = status; this.detail = detail;
  }
}

export async function api(path, { method = 'GET', json, form, signal } = {}) {
  const opt = { method, credentials: 'same-origin', signal, headers: {} };
  if (json !== undefined) { opt.body = JSON.stringify(json); opt.headers['content-type'] = 'application/json'; }
  if (form) opt.body = form;
  let r;
  try { r = await fetch(path, opt); }
  catch (e) { throw new ApiError(0, 'No connection to the server.'); }
  let data = null;
  const ct = r.headers.get('content-type') || '';
  if (ct.includes('json')) data = await r.json().catch(() => null);
  if (!r.ok) {
    let d = data && data.detail;
    if (Array.isArray(d)) d = d.map(x => x.msg).join(' ');
    if (r.status === 401 && !path.startsWith('/api/auth/')) window.dispatchEvent(new Event('fm:unauth'));
    throw new ApiError(r.status, d || r.statusText);
  }
  return data;
}
