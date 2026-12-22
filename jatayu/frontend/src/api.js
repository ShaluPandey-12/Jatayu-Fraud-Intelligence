// Same-origin by default: Vite proxies /api to the backend in dev, nginx does it in Docker.
const BASE = import.meta.env.VITE_API_URL ?? "";
const KEY = "jatayu.session";

// sessionStorage: closing the tab ends the session (an extra safety net on shared bank computers)
export const session = {
  get() { try { return JSON.parse(sessionStorage.getItem(KEY)); } catch { return null; } },
  set(v) { try { sessionStorage.setItem(KEY, JSON.stringify(v)); } catch { /* private mode */ } },
  clear() { try { sessionStorage.removeItem(KEY); } catch { /* ignore */ } },
};

async function request(path, opts = {}, { background = false } = {}) {
  const s = session.get();
  const headers = { ...(s ? { Authorization: `Bearer ${s.token}` } : {}), ...(background ? { "X-Background": "1" } : {}) };
  if (opts.body && !(opts.body instanceof FormData)) headers["Content-Type"] = "application/json";
  let res;
  try {
    res = await fetch(BASE + path, { ...opts, headers });
  } catch {
    throw new Error("Cannot reach the server. Is the backend running?");
  }
  if (!res.ok) {
    let msg = await res.text();
    try { const j = JSON.parse(msg); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch { /* plain text */ }
    if (res.status === 401 && s) {
      session.clear();
      window.dispatchEvent(new CustomEvent("jatayu-auth", { detail: msg }));
    }
    throw new Error(msg || `Request failed (${res.status})`);
  }
  return res.status === 204 ? null : res.json();
}

const post = (path, body) => request(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });

export async function download(path, filename) {
  const s = session.get();
  const res = await fetch(BASE + path, { headers: s ? { Authorization: `Bearer ${s.token}` } : {} });
  if (!res.ok) throw new Error("Download failed");
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url; a.download = filename; a.click();
  URL.revokeObjectURL(url);
}

export const api = {
  health: () => request("/api/health"),
  requestOtp: (phone) => post("/api/auth/request-otp", { phone }),
  verifyOtp: (phone, otp) => post("/api/auth/verify-otp", { phone, otp }),
  logout: () => post("/api/auth/logout"),
  touch: () => request("/api/auth/touch", { method: "POST" }, { background: false }),
  me: () => request("/api/auth/me"),

  stats: () => request("/api/stats"),
  system: () => request("/api/system"),
  accounts: () => request("/api/accounts"),
  cases: (status = "open") => request(`/api/cases?status=${status}`),
  caseDetail: (id) => request(`/api/cases/${id}`),
  graph: (id) => request(`/api/graph/${id}`),
  investigate: (id) => post(`/api/cases/${id}/investigate`),
  decide: (id, decision, notes = "") => post(`/api/cases/${id}/decision`, { decision, notes }),
  chat: (question, account_id, history) => post("/api/chat", { question, account_id, history }),
  scoreTxn: (payload) => post("/api/transactions", payload),
  retrain: () => post("/api/retrain"),
  seed: () => post("/api/seed"),
  patterns: () => request("/api/patterns"),
  getSettings: () => request("/api/settings"),
  saveSettings: (body) => post("/api/settings", body),

  notifications: () => request("/api/notifications", {}, { background: true }),
  markRead: (body) => post("/api/notifications/read", body),
  audit: () => request("/api/audit?limit=150"),
  users: () => request("/api/users"),
  addUser: (phone, name) => post("/api/users", { phone, name }),
  disableUser: (phone) => request(`/api/users/${phone}`, { method: "DELETE" }),
  policies: () => request("/api/policies"),
  uploadPolicy: (file) => { const f = new FormData(); f.append("file", file); return request("/api/policies", { method: "POST", body: f }); },

  upload: (file) => { const f = new FormData(); f.append("file", file); return request("/api/upload", { method: "POST", body: f }); },
  uploads: () => request("/api/uploads"),
  uploadStatus: (id) => request(`/api/uploads/${id}`, {}, { background: true }),

  // console pages
  dashboard: (q = "") => request(`/api/dashboard${q}`),
  transactions: (params) => request(`/api/transactions?${qs(params)}`),
  txnTypes: () => request("/api/transactions/types"),
  txn: (id) => request(`/api/transactions/${encodeURIComponent(id)}`),
  featureDictionary: () => request("/api/features/dictionary"),
  featurePreview: (limit = 25) => request(`/api/features/preview?limit=${limit}`),
  networkSummary: () => request("/api/network/summary"),
  models: () => request("/api/models"),
  datasets: () => request("/api/datasets"),
  deleteDataset: (id) => request(`/api/datasets/${id}`, { method: "DELETE" }),
  caseBoard: () => request("/api/case-board"),
  workflow: (id) => request(`/api/cases/${id}/workflow`),
  addNote: (id, text, kind = "note") => post(`/api/cases/${id}/notes`, { text, kind }),
  setCaseStatus: (id, body) => request(`/api/cases/${id}/status`, { method: "PATCH", body: JSON.stringify(body) }),
  report: () => request("/api/reports/summary"),
  security: () => request("/api/security"),
  setIdle: (idle_minutes) => post("/api/auth/timeout", { idle_minutes }),
  rules: () => request("/api/rules"),
  createRule: (r) => post("/api/rules", r),
  updateRule: (id, r) => request(`/api/rules/${id}`, { method: "PUT", body: JSON.stringify(r) }),
  deleteRule: (id) => request(`/api/rules/${id}`, { method: "DELETE" }),
  applyRules: () => post("/api/rules/apply"),
};

const qs = (p) => Object.entries(p || {}).filter(([, v]) => v !== "" && v !== null && v !== undefined)
  .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(v)}`).join("&");
export { qs };

export async function downloadPost(path, body, filename) {
  const s = session.get();
  const res = await fetch(BASE + path, { method: "POST", headers: { "Content-Type": "application/json", ...(s ? { Authorization: `Bearer ${s.token}` } : {}) }, body: JSON.stringify(body) });
  if (!res.ok) { let m = "Download failed"; try { m = (await res.json()).detail || m; } catch { /* ignore */ } throw new Error(m); }
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url; a.download = filename; a.click();
  URL.revokeObjectURL(url);
}

export const inr = (n) => "₹" + Number(n || 0).toLocaleString("en-IN", { maximumFractionDigits: 0 });
export const inrShort = (n) => { n = Number(n || 0); return n >= 1e7 ? `₹${(n / 1e7).toFixed(2)} Cr` : n >= 1e5 ? `₹${(n / 1e5).toFixed(2)} L` : "₹" + n.toLocaleString("en-IN", { maximumFractionDigits: 0 }); };
export const pct = (x) => `${Math.round((x || 0) * 100)}%`;
export const prettySignal = (s) => String(s).replace(/_/g, " ");
export const fmtTime = (t) => String(t || "").replace("T", " ").slice(0, 16);
