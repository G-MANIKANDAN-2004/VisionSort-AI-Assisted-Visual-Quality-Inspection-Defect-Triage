export const DEPLOYED_API_BASE = 'https://visionsort-ai-assisted-visual-quality.onrender.com';
const configuredBase = (localStorage.getItem('visionsort_api') || '').trim().replace(/\/+$/, '');
const isLocalHost = ['localhost', '127.0.0.1'].includes(location.hostname);
const isStaticDevPort = ['5500', '5173', '3000'].includes(location.port);
const conflictingLocalApi = configuredBase && (
  /^http:\/\/(127\.0\.0\.1|localhost):8000$/i.test(configuredBase) ||
  (!isLocalHost && /^https?:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/i.test(configuredBase))
);
const sameOriginApi = !isStaticDevPort && location.origin && location.origin.startsWith('http') ? location.origin : '';
const defaultBase = isLocalHost
  ? (sameOriginApi || (location.hostname === 'localhost' ? 'http://localhost:8001' : 'http://127.0.0.1:8001'))
  : (location.origin === DEPLOYED_API_BASE ? location.origin : DEPLOYED_API_BASE);
export const API_BASE = !configuredBase || conflictingLocalApi ? defaultBase : configuredBase;
if (conflictingLocalApi) localStorage.setItem('visionsort_api', API_BASE);
export function token() { return localStorage.getItem('visionsort_token') || ''; }
export function logout() { localStorage.removeItem('visionsort_token'); location.href = '../login/'; }
export async function api(path, options = {}) {
  const defaultTimeout = API_BASE.includes('.onrender.com') ? 60000 : 25000;
  const { auth: useAuth = true, timeoutMs = defaultTimeout, ...fetchOptions } = options;
  const headers = new Headers(options.headers || {});
  if (token() && useAuth) headers.set('Authorization', `Bearer ${token()}`);
  if (fetchOptions.body && typeof fetchOptions.body === 'object' && !(fetchOptions.body instanceof FormData) && !(fetchOptions.body instanceof URLSearchParams) && !(fetchOptions.body instanceof Blob)) {
    if (!headers.has('Content-Type')) headers.set('Content-Type', 'application/json');
    fetchOptions.body = JSON.stringify(fetchOptions.body);
  } else if (fetchOptions.body && !(fetchOptions.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  const controller = !fetchOptions.signal && timeoutMs > 0 ? new AbortController() : null;
  const timer = controller ? setTimeout(() => controller.abort(), timeoutMs) : null;
  let response;
  try { response = await fetch(`${API_BASE}${path}`, { ...fetchOptions, headers, signal: fetchOptions.signal || controller?.signal }); }
  catch (err) {
    if (err?.name === 'AbortError') throw new Error(`Request to VisionSort API at ${API_BASE} timed out.`);
    throw new Error(`Cannot reach the VisionSort API at ${API_BASE}. Start the backend and try again.`);
  } finally {
    if (timer) clearTimeout(timer);
  }
  if (response.status === 401) {
    let detail = '';
    try {
      const body = await response.json();
      if (typeof body?.detail === 'string') detail = body.detail;
    } catch { }
    if (token() && useAuth) logout();
    throw new Error(detail || 'Email or password is incorrect, or your session has expired.');
  }
  if (!response.ok) { let message = `Request failed (${response.status})`; try { const body = await response.json(); const detail = body.detail; if (typeof detail === 'string') message = detail; else if (Array.isArray(detail)) message = detail.map(item => { const where = Array.isArray(item.loc) ? item.loc.filter(x => x !== 'body').join('.') : '', what = item.msg || item.message || 'Invalid value'; return where ? `${where}: ${what}` : String(what) }).join('; '); else if (detail && typeof detail === 'object') message = detail.message || JSON.stringify(detail); else if (body.message) message = body.message; } catch { } throw new Error(message); }
  return response.status === 204 ? null : response.json();
}
export const escapeHtml = value => String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
export function requireAuth() { if (!token()) location.href = '../login/'; }
export function setMessage(node, message, error = false) { node.textContent = message; node.className = error ? 'message error' : 'message'; }
