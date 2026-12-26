import { useCallback, useEffect, useRef, useState } from "react";
import { api, getToken, inr, setToken, streamChat } from "./api";
import Auth from "./components/Auth";
import Chat from "./components/Chat";
import Rail from "./components/Rail";
import { ProfileDialog } from "./components/Profile";
import { CartReceipt, Tracker } from "./components/Receipt";
import { Bag, Logout, Twig } from "./components/icons";

let uid = 0;
const nid = () => `m${Date.now()}-${uid++}`;

// Rebuild chat messages (with merged tool-call traces) from what the server saved.
function restore(display) {
  return (display || []).map((m) => {
    if (m.role === "user") return { id: nid(), role: "user", text: m.text };
    const calls = {};
    (m.trace || []).forEach((e) => {
      if (e.type === "tool_call") calls[e.id] = { id: e.id, name: e.name, args: e.args, status: "done" };
      if (e.type === "tool_result" && calls[e.id]) Object.assign(calls[e.id], { ok: e.ok, summary: e.summary, ms: e.ms, blocked: e.blocked });
    });
    return { id: nid(), role: "bot", text: m.text, trace: Object.values(calls), notices: (m.trace || []).filter((e) => e.type === "notice" && e.kind === "shield").map((e) => e.text) };
  });
}

export default function App() {
  const [authed, setAuthed] = useState(!!getToken());
  const [user, setUser] = useState(null);
  const [messages, setMessages] = useState([]);
  const [busy, setBusy] = useState(false);
  const [cart, setCart] = useState(null);
  const [preview, setPreview] = useState(null);
  const [pending, setPending] = useState(false);
  const [needsSecond, setNeedsSecond] = useState(false);
  const [order, setOrder] = useState(null);
  const [orders, setOrders] = useState([]);
  const [usual, setUsual] = useState(null);
  const [suggestions, setSuggestions] = useState([]);
  const [brain, setBrain] = useState("");
  const [showTrace, setShowTrace] = useState(true);
  const [editing, setEditing] = useState(false);
  const [sheet, setSheet] = useState(false);
  const [toast, setToast] = useState("");
  const toastT = useRef();

  const say = useCallback((t) => { setToast(t); clearTimeout(toastT.current); toastT.current = setTimeout(() => setToast(""), 3200); }, []);
  const logout = useCallback(() => { setToken(null); setAuthed(false); setUser(null); setMessages([]); setOrder(null); setCart(null); setPreview(null); }, []);
  const refreshOrders = useCallback(() => api.orders().then((r) => setOrders(r.orders)).catch(() => {}), []);

  const load = useCallback(async () => {
    try {
      const [me, sess, sug, ords] = await Promise.all([api.me(), api.session(), api.suggestions(), api.orders()]);
      setUser(me.user); setUsual(me.usual); setMessages(restore(sess.messages)); setCart(sess.cart); setPending(sess.pending);
      setBrain(sess.brain); setSuggestions(sug.chips); setOrders(ords.orders);
      const active = ords.orders.find((o) => !["DELIVERED", "CANCELLED"].includes(o.status));
      if (active) setOrder(active);
      const last = sess.messages[sess.messages.length - 1];
      setNeedsSecond(!!(sess.pending && last && /again|once more/i.test(last.text)));
    } catch (e) { if (e.status === 401) logout(); }
  }, [logout]);

  useEffect(() => { if (authed) load(); }, [authed, load]);

  const patchBot = (fn) => setMessages((ms) => { const c = ms.slice(); const i = c.length - 1; c[i] = fn({ ...c[i] }); return c; });

  const send = useCallback(async (text) => {
    setMessages((ms) => [...ms, { id: nid(), role: "user", text }, { id: nid(), role: "bot", text: "", trace: [], notices: [] }]);
    setBusy(true); setOrder((o) => (o && ["DELIVERED", "CANCELLED"].includes(o.status) ? null : o)); setNeedsSecond(false);
    let reply = "";
    try {
      await streamChat(text, (ev) => {
        switch (ev.type) {
          case "text": reply += ev.delta; patchBot((m) => ({ ...m, text: (m.text || "") + ev.delta })); break;
          case "reset_text": reply = ""; patchBot((m) => ({ ...m, text: "" })); break;
          case "tool_call": patchBot((m) => ({ ...m, trace: [...m.trace, { id: ev.id, name: ev.name, args: ev.args, status: "pending" }] })); break;
          case "tool_result": patchBot((m) => ({ ...m, trace: m.trace.map((t) => (t.id === ev.id ? { ...t, status: "done", ok: ev.ok, summary: ev.summary, ms: ev.ms, blocked: ev.blocked } : t)) })); break;
          case "notice": if (ev.kind === "shield") patchBot((m) => ({ ...m, notices: [...(m.notices || []), ev.text] })); else say(ev.text); break;
          case "cart": setCart(ev.cart); if (ev.cart && !ev.cart.empty) setPreview((p) => p); break;
          case "preview": setPreview(ev.preview); setOrder((o) => (o && ["DELIVERED", "CANCELLED"].includes(o.status) ? null : o)); break;
          case "order": setOrder(ev.order); if (ev.order.status === "PLACED") { setPreview(null); setSheet(true); } refreshOrders(); break;
          case "error": say(ev.message); break;
          case "done": setPending(ev.pending); break;
          default: break;
        }
      });
      setNeedsSecond(/again|once more/i.test(reply));
      if (!/preview|total/i.test(reply)) setPreview((p) => p);
    } catch (e) {
      patchBot((m) => ({ ...m, text: m.text || e.message }));
      if (/expired/i.test(e.message)) logout();
    } finally {
      setBusy(false); refreshOrders();
      api.me().then((r) => setUsual(r.usual)).catch(() => {});
    }
  }, [refreshOrders, say, logout]);

  // a changed cart invalidates the preview on the server; mirror that in the UI
  const onCart = (c) => { setCart(c); setPreview(null); setPending(false); setNeedsSecond(false); };

  const openOrder = (o) => { setOrder(o); setSheet(true); };
  const reset = async () => {
    await api.resetSession().catch(() => {}); setMessages([]); setCart({ empty: true, items: [] }); setPreview(null); setPending(false); setNeedsSecond(false);
    say("Fresh chat. Your past orders are still on the left.");
  };

  if (!authed) return <Auth onAuthed={() => setAuthed(true)} />;
  if (!user) return <div style={{ display: "grid", placeItems: "center", height: "100%", color: "var(--ink-soft)" }}>Loading your kitchen…</div>;

  const count = cart?.item_count || 0;
  return (
    <div className="shell">
      <Rail user={user} orders={orders} openId={order?.order_id} usual={usual} onEdit={() => setEditing(true)} onOpenOrder={openOrder}
        onUsual={(u) => send(`Order my usual: ${u.dish}`)} onReset={reset} onLogout={logout} />

      <main className="stage">
        <header className="chat-head">
          <h1>
            <span className="brand-mark mobile-only" style={{ width: 30, height: 30 }}><Twig size={18} /></span>Genie
            <span className={`brain ${brain.startsWith("gemini") ? "" : "offline"}`} title={brain.startsWith("gemini") ? "Powered by Gemini" : "No Gemini key set: running the built-in offline brain"}><i />{brain.startsWith("gemini") ? "Gemini" : "Offline brain"}</span>
          </h1>
          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <label className="toggle"><input type="checkbox" checked={showTrace} onChange={(e) => setShowTrace(e.target.checked)} /><span>Show tool calls</span></label>
            <button className="iconbtn mobile-only" onClick={logout} aria-label="Log out"><Logout /></button>
          </div>
        </header>
        <Chat messages={messages} busy={busy} showTrace={showTrace} pending={pending && !busy} needsSecond={needsSecond} cart={cart}
          suggestions={suggestions} onSend={send} brain={brain} />
      </main>

      <aside className={`side ${sheet ? "open" : ""}`} aria-label="Your receipt">
        <div className="receipt-wrap">
          {order ? (
            <Tracker key={order.order_id} order={order} onOrder={(o) => { setOrder(o); refreshOrders(); }} onToast={say} onDone={() => { setOrder(null); setSheet(false); }} />
          ) : (
            <CartReceipt cart={cart} preview={pending ? preview : null} city={user.city} onCart={onCart} onToast={say} />
          )}
          <button className="btn btn-quiet mobile-only" style={{ width: "100%", margin: "14px 0 20px" }} onClick={() => setSheet(false)}>Back to chat</button>
        </div>
      </aside>

      {!sheet && (count > 0 || order) && (
        <button className="fab" onClick={() => setSheet(true)}><Bag size={18} />{order ? "Track order" : <>Receipt · <span className="num">{inr(cart.total)}</span></>}</button>
      )}
      {editing && <ProfileDialog user={user} onClose={() => setEditing(false)} onSaved={(u) => { setUser(u); setEditing(false); setPreview(null); api.cart().then(setCart); say("Profile saved. Genie will use it from the next message."); }} />}
      {toast && <div className="toast" role="status">{toast}</div>}
    </div>
  );
}
