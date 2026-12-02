const API_BASE = import.meta.env.VITE_API_BASE || '/api/v1';
export function getToken() { return localStorage.getItem('gcc-auth-token') || ''; }
export async function api(path, options = {}) {
  const headers = { ...(options.body ? { 'Content-Type': 'application/json' } : {}), ...(getToken() ? { Authorization: `Bearer ${getToken()}` } : {}), ...options.headers };
  const response = await fetch(`${API_BASE}${path}`, { ...options, headers });
  const type = response.headers.get('content-type') || '';
  if (!response.ok) {
    const body = type.includes('application/json') ? await response.json() : { error: await response.text() };
    const detail = Array.isArray(body.details) ? body.details.join('\n') : body.details ? JSON.stringify(body.details) : body.validation?.errors?.join('\n') || body.diagnostics?.errors?.join('\n') || '';
    throw new Error([body.error || `Request failed (${response.status})`, detail].filter(Boolean).join('\n'));
  }
  if (options.download) return response.blob();
  return type.includes('application/json') ? response.json() : response;
}
export const saveToken = (token) => localStorage.setItem('gcc-auth-token', token);
export const clearToken = () => localStorage.removeItem('gcc-auth-token');
