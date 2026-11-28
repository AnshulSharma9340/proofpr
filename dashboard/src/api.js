const TOKEN_KEY = 'proofpr-token';

function headers() {
  let token = null;
  try {
    token = localStorage.getItem(TOKEN_KEY);
  } catch {
    token = null;
  }
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export function setToken(token) {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY);
  } catch {
    /* storage unavailable: the token lasts for this page only */
  }
}

async function request(path, options = {}) {
  const res = await fetch(path, {
    ...options,
    headers: { 'Content-Type': 'application/json', ...headers(), ...(options.headers || {}) },
  });
  if (res.status === 401) throw Object.assign(new Error('unauthorized'), { status: 401 });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail || `Request failed (${res.status})`);
  }
  return res.json();
}

export const api = {
  scans: () => request('/api/scans'),
  scan: (id) => request(`/api/scans/${id}`),
  trace: (id) => request(`/api/scans/${id}/trace`),
  jobs: () => request('/api/jobs'),
  startScan: (body) => request('/api/scans', { method: 'POST', body: JSON.stringify(body) }),
  deleteScan: (id) => request(`/api/scans/${id}`, { method: 'DELETE' }),
  settings: (repoUrl) => request(`/api/settings?repo_url=${encodeURIComponent(repoUrl)}`),
  saveSettings: (body) => request('/api/settings', { method: 'PUT', body: JSON.stringify(body) }),
  fileUrl: (id, rel) => `/api/scans/${id}/files/${rel}`,
};
