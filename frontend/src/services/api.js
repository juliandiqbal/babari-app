const API_BASE_URL =
  // Production builds are served by the backend itself, so requests stay on the same address.
  import.meta.env.VITE_API_URL || (import.meta.env.DEV ? 'http://127.0.0.1:8000' : '');

const TOKEN_KEY = 'babari_token';
const USER_KEY = 'babari_user';

export function getStoredToken() {
  return localStorage.getItem(TOKEN_KEY);
}

export function setStoredAuth(token, user) {
  if (token) {
    localStorage.setItem(TOKEN_KEY, token);
  }
  if (user) {
    localStorage.setItem(USER_KEY, JSON.stringify(user));
  }
}

export function getStoredUser() {
  const raw = localStorage.getItem(USER_KEY);
  if (!raw) return null;
  try {
    return JSON.parse(raw);
  } catch {
    return null;
  }
}

export function clearStoredAuth() {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(USER_KEY);
}

function handleUnauthorizedResponse(statusCode, path = '') {
  const skipLogout =
    path.startsWith('/api/auth/login') ||
    path.startsWith('/api/auth/change-password') ||
    path.startsWith('/api/auth/reset-password') ||
    path.startsWith('/api/auth/forgot-password');
  if (statusCode === 401 && !skipLogout) {
    const hadToken = Boolean(getStoredToken());
    clearStoredAuth();
    if (hadToken) {
      window.dispatchEvent(new CustomEvent('babari:unauthorized'));
    }
  }
}

async function request(path, options = {}) {
  const { method = 'GET', body, headers = {}, isFormData = false } = options;
  const token = getStoredToken();

  const requestHeaders = { ...headers };
  if (token && !requestHeaders.Authorization) {
    requestHeaders.Authorization = `Bearer ${token}`;
  }
  if (body && !isFormData && !requestHeaders['Content-Type']) {
    requestHeaders['Content-Type'] = 'application/json';
  }

  const response = await fetch(`${API_BASE_URL}${path}`, {
    method,
    headers: requestHeaders,
    body: body ? (isFormData ? body : JSON.stringify(body)) : undefined,
  });

  handleUnauthorizedResponse(response.status, path);

  const contentType = response.headers.get('content-type') || '';
  const isJson = contentType.includes('application/json');
  const payload = isJson ? await response.json() : await response.text();

  if (!response.ok) {
    const detail =
      (payload && typeof payload === 'object' && payload.detail) ||
      (typeof payload === 'string' && payload) ||
      `HTTP ${response.status}`;
    const err = new Error(detail);
    err.status = response.status;
    err.payload = payload;
    throw err;
  }

  return payload;
}

export const authApi = {
  login: (email, password) =>
    request('/api/auth/login', { method: 'POST', body: { email, password } }),
  register: (payload) =>
    request('/api/auth/register', { method: 'POST', body: payload }),
  me: () => request('/api/auth/me'),
  updateGuardrails: (payload) =>
    request('/api/auth/guardrails', { method: 'PATCH', body: payload }),
  updateProfile: (payload) =>
    request('/api/auth/profile', { method: 'PATCH', body: payload }),
  updateQris: (qrisImageUrl) =>
    request('/api/auth/qris', {
      method: 'PATCH',
      body: { qris_image_url: qrisImageUrl },
    }),
  changePassword: (payload) =>
    request('/api/auth/change-password', { method: 'POST', body: payload }),
  forgotPassword: (email) =>
    request('/api/auth/forgot-password', { method: 'POST', body: { email } }),
  resetPassword: (payload) =>
    request('/api/auth/reset-password', { method: 'POST', body: payload }),
};

export const dashboardApi = {
  getSummary: ({ hppBoostPct = 0, adminFeePct = null } = {}) => {
    const params = new URLSearchParams();
    if (hppBoostPct) params.set('hpp_boost_pct', String(hppBoostPct));
    if (adminFeePct !== null && adminFeePct !== undefined) {
      params.set('admin_fee_pct', String(adminFeePct));
    }
    const qs = params.toString();
    return request(`/api/dashboard/summary${qs ? `?${qs}` : ''}`);
  },
  getSkus: ({ hppBoostPct = 0, adminFeePct = null, search = '', status = '' } = {}) => {
    const params = new URLSearchParams();
    if (hppBoostPct) params.set('hpp_boost_pct', String(hppBoostPct));
    if (adminFeePct !== null && adminFeePct !== undefined) {
      params.set('admin_fee_pct', String(adminFeePct));
    }
    if (search) params.set('search', search);
    if (status) params.set('status', status);
    const qs = params.toString();
    return request(`/api/skus${qs ? `?${qs}` : ''}`);
  },
  createSku: (payload) =>
    request('/api/skus', { method: 'POST', body: payload }),
  updateSku: (id, payload) =>
    request(`/api/skus/${id}`, { method: 'PATCH', body: payload }),
};

export const ordersApi = {
  create: (payload) =>
    request('/api/orders', { method: 'POST', body: payload }),
  confirmPayment: (id) =>
    request(`/api/orders/${id}/confirm-payment`, { method: 'POST', body: {} }),
  list: (status = '') =>
    request(`/api/orders${status ? `?status=${encodeURIComponent(status)}` : ''}`),
  updateStatus: (id, status) =>
    request(`/api/orders/${id}/status`, { method: 'PATCH', body: { status } }),
};

export const simulateApi = {
  hppSpike: (payload = {}) =>
    request('/api/simulate/hpp-spike', { method: 'POST', body: payload }),
  adminHike: (payload = {}) =>
    request('/api/simulate/admin-hike', { method: 'POST', body: payload }),
  resetDemo: () =>
    request('/api/simulate/reset-demo', { method: 'POST', body: {} }),
  getMarketIndex: () => request('/api/market-index'),
};

export const ingestApi = {
  uploadCsv: (file) => {
    const formData = new FormData();
    formData.append('file', file);
    return request('/api/ingest/csv', {
      method: 'POST',
      body: formData,
      isFormData: true,
    });
  },
  parseChat: (text, sourceHint = 'whatsapp') =>
    request('/api/ingest/chat-parser', {
      method: 'POST',
      body: { text, source_hint: sourceHint },
    }),
  confirm: (items) =>
    request('/api/ingest/confirm', { method: 'POST', body: { items } }),
};

export const agentApi = {
  run: (focusPrompt = null) =>
    request('/api/agent/run', {
      method: 'POST',
      body: focusPrompt ? { focus_prompt: focusPrompt } : {},
    }),
  getTraces: (runId = null) =>
    request(`/api/agent/traces${runId ? `?run_id=${encodeURIComponent(runId)}` : ''}`),
};

export const approvalsApi = {
  list: (status = '') =>
    request(`/api/approvals${status ? `?status=${encodeURIComponent(status)}` : ''}`),
  edit: (id, payload) =>
    request(`/api/approvals/${id}/edit`, { method: 'POST', body: payload }),
  approve: (id, payload = null) =>
    request(`/api/approvals/${id}/approve`, {
      method: 'POST',
      body: payload || {},
    }),
  reject: (id, payload = null) =>
    request(`/api/approvals/${id}/reject`, {
      method: 'POST',
      body: payload || {},
    }),
};

export const auditApi = {
  list: (status = '') =>
    request(`/api/audit-logs${status ? `?status=${encodeURIComponent(status)}` : ''}`),
  exportCsv: async () => {
    const token = getStoredToken();
    const response = await fetch(`${API_BASE_URL}/api/audit-logs/export.csv`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    handleUnauthorizedResponse(response.status, '/api/audit-logs/export.csv');
    if (!response.ok) {
      throw new Error('Gagal mengunduh file CSV audit log.');
    }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = 'babari_audit_logs.csv';
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  },
};

export function formatIDR(value, { withPrefix = true } = {}) {
  const num = Number(value || 0);
  const formatted = new Intl.NumberFormat('id-ID', {
    maximumFractionDigits: 0,
  }).format(Math.round(num));
  return withPrefix ? `Rp ${formatted}` : formatted;
}

export function formatDateTimeID(isoString) {
  if (!isoString) return '-';
  const dt = new Date(isoString);
  if (Number.isNaN(dt.getTime())) return String(isoString);
  return new Intl.DateTimeFormat('id-ID', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  }).format(dt);
}
