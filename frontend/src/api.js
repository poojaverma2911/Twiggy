// Thin API layer. The token lives in localStorage when available (private windows can block it).
let memToken = null;
export const getToken = () => {
  try { return localStorage.getItem("twiggy_token") || memToken; } catch { return memToken; }
};
export const setToken = (t) => {
  memToken = t;
  try { t ? localStorage.setItem("twiggy_token", t) : localStorage.removeItem("twiggy_token"); } catch { /* ignore */ }
};

async function req(path, { method = "GET", body, auth = true } = {}) {
  const headers = { "Content-Type": "application/json" };
  if (auth && getToken()) headers.Authorization = `Bearer ${getToken()}`;
  const r = await fetch(path, { method, headers, body: body ? JSON.stringify(body) : undefined });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) {
    const msg = data?.error?.message || data?.detail?.[0]?.msg || data?.detail || `Request failed (${r.status})`;
    const err = new Error(typeof msg === "string" ? msg : "Request failed");
    err.status = r.status;
    throw err;
  }
  return data;
}

export const api = {
  health: () => req("/api/health", { auth: false }),
  signup: (b) => req("/api/auth/signup", { method: "POST", body: b, auth: false }),
  login: (b) => req("/api/auth/login", { method: "POST", body: b, auth: false }),
  guest: (b) => req("/api/eval/token", { method: "POST", body: b, auth: false }),
  me: () => req("/api/me"),
  updateMe: (b) => req("/api/me", { method: "PUT", body: b }),
  session: () => req("/api/genie/session"),
  resetSession: () => req("/api/genie/session", { method: "DELETE" }),
  suggestions: () => req("/api/genie/suggestions"),
  cart: () => req("/api/cart"),
  setQty: (dish_id, quantity) => req("/api/cart/items", { method: "POST", body: { dish_id, quantity, mode: "set" } }),
  orders: () => req("/api/orders"),
  order: (id) => req(`/api/orders/${id}`),
  cancel: (id) => req(`/api/orders/${id}/cancel`, { method: "POST" }),
};

// Reads a server-sent-events body from fetch (EventSource cannot send auth headers).
async function readSSE(res, onEvent, signal) {
  const reader = res.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done || signal?.aborted) break;
    buf += dec.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const chunk = buf.slice(0, i); buf = buf.slice(i + 2);
      let name = "message", data = "";
      for (const line of chunk.split("\n")) {
        if (line.startsWith("event: ")) name = line.slice(7);
        else if (line.startsWith("data: ")) data += line.slice(6);
      }
      if (data) { try { onEvent(name, JSON.parse(data)); } catch { /* ignore bad frame */ } }
    }
  }
}

export async function streamChat(message, onEvent, signal) {
  const res = await fetch("/api/genie/chat", {
    method: "POST", signal,
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${getToken()}` },
    body: JSON.stringify({ message }),
  });
  if (!res.ok) throw new Error(res.status === 401 ? "Your session expired. Sign in again." : "Genie could not be reached.");
  await readSSE(res, (_n, ev) => onEvent(ev), signal);
}

export async function streamOrder(id, onOrder, signal) {
  const res = await fetch(`/api/orders/${id}/stream`, { headers: { Authorization: `Bearer ${getToken()}` }, signal });
  if (!res.ok) throw new Error("tracking unavailable");
  await readSSE(res, (name, data) => { if (name === "order") onOrder(data); }, signal);
}

export const inr = (n) => `₹${Math.round(n || 0).toLocaleString("en-IN")}`;
