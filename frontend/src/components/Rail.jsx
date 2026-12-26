import { Logout, Pencil, Refresh, Shield, Twig } from "./icons";
import { allergenLabel, dietLabel } from "./Profile";
import { inr } from "../api";

const live = (s) => !["DELIVERED", "CANCELLED"].includes(s);
const label = (s) => s.replace(/_/g, " ").toLowerCase().replace(/^./, (c) => c.toUpperCase());

export default function Rail({ user, orders, openId, usual, onEdit, onOpenOrder, onUsual, onReset, onLogout }) {
  return (
    <nav className="rail" aria-label="Profile and orders">
      <div className="brand"><span className="brand-mark"><Twig size={20} /></span>twiggy</div>

      <section className="profile" aria-label="Safety profile">
        <h2><Shield size={18} />Safe for you</h2>
        <div className="profile-row">
          <span className="chip">{dietLabel(user.diet)}</span>
          {user.allergens.length ? user.allergens.map((a) => <span key={a} className="chip warn">No {allergenLabel(a).toLowerCase()}</span>) : <span className="chip plain">No allergies set</span>}
        </div>
        <p className="meta num">{user.city} · budget {inr(user.budget)}</p>
        <button className="link" onClick={onEdit} style={{ marginTop: 6, display: "inline-flex", gap: 6, alignItems: "center" }}><Pencil size={14} />Edit profile</button>
      </section>

      {usual?.has_usual && (
        <button className="usual" onClick={() => onUsual(usual)}>
          <small>Your usual</small>
          <b>{usual.dish}</b>
          <small>{usual.restaurant} · {inr(usual.price)}</small>
        </button>
      )}

      <section aria-label="Orders">
        <h2 className="rail-title">Orders</h2>
        {orders.length === 0 && <p style={{ color: "var(--ink-faint)", fontSize: 14, margin: 0, padding: "0 4px" }}>Nothing ordered yet.</p>}
        {orders.slice(0, 6).map((o) => (
          <button key={o.order_id} className={`order-item ${openId === o.order_id ? "is-open" : ""}`} onClick={() => onOpenOrder(o)}>
            <b>{o.restaurant.name}</b>
            <span className="num">{inr(o.total)} · {o.items.reduce((n, i) => n + i.qty, 0)} {o.items.reduce((n, i) => n + i.qty, 0) === 1 ? "item" : "items"}</span>
            <span className={`pill ${live(o.status) ? "live" : o.status === "CANCELLED" ? "cancelled" : ""}`}>{label(o.status)}</span>
          </button>
        ))}
      </section>

      <div className="rail-foot">
        <button className="iconbtn" onClick={onReset} aria-label="Start a fresh chat" title="Start a fresh chat"><Refresh /></button>
        <button className="iconbtn" onClick={onLogout} aria-label="Log out" title="Log out"><Logout /></button>
      </div>
    </nav>
  );
}
