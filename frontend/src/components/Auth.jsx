import { useState } from "react";
import { api, setToken } from "../api";
import { ProfileFields } from "./Profile";
import { Shield, Twig } from "./icons";

export default function Auth({ onAuthed }) {
  const [tab, setTab] = useState("start");
  const [profile, setProfile] = useState({ diet: "veg", allergens: ["peanut"], city: "Bengaluru", budget: 400, address: "" });
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  const submit = async (e) => {
    e.preventDefault(); setBusy(true); setErr("");
    try {
      let token;
      if (tab === "start") token = (await api.guest({ diet: profile.diet, allergens: profile.allergens, city: profile.city, budget: Number(profile.budget) || 500 })).token;
      else if (tab === "signup") token = (await api.signup({ ...profile, budget: Number(profile.budget) || 500, email, password, name: name || "Foodie" })).token;
      else token = (await api.login({ email, password })).token;
      setToken(token); onAuthed();
    } catch (e2) { setErr(e2.message); setBusy(false); }
  };

  return (
    <main className="auth">
      <form className="auth-form" onSubmit={submit}>
        <div className="brand"><span className="brand-mark"><Twig size={20} /></span>twiggy</div>
        <div>
          <h1>Order in plain words.</h1>
          <p className="lead">Tell Genie what you want. Twiggy checks every dish against your diet, allergies and budget before it reaches your cart.</p>
        </div>
        <div className="tabs" role="tablist" aria-label="How to start">
          {[["start", "Try it now"], ["signup", "Create account"], ["login", "Sign in"]].map(([k, l]) => (
            <button type="button" role="tab" key={k} aria-selected={tab === k} onClick={() => { setTab(k); setErr(""); }}>{l}</button>
          ))}
        </div>

        {tab === "signup" && (
          <div className="grid2">
            <div className="field"><label htmlFor="nm">Name</label><input id="nm" className="input" autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} /></div>
            <div className="field"><label htmlFor="em">Email</label><input id="em" className="input" type="email" required autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} /></div>
          </div>
        )}
        {tab === "login" && (
          <div className="grid2">
            <div className="field"><label htmlFor="em">Email</label><input id="em" className="input" type="email" required autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} /></div>
            <div className="field"><label htmlFor="pw">Password</label><input id="pw" className="input" type="password" required autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} /></div>
          </div>
        )}
        {tab !== "login" && <ProfileFields value={profile} onChange={setProfile} withAddress={tab === "signup"} />}
        {tab === "signup" && (
          <div className="field"><label htmlFor="pw">Password (8+ characters)</label><input id="pw" className="input" type="password" minLength={8} required autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} /></div>
        )}
        {err && <div className="error" role="alert">{err}</div>}
        <div><button className="btn btn-primary" disabled={busy} style={{ minHeight: 48, padding: "0 28px", fontSize: 17 }}>
          {busy ? "One moment" : tab === "start" ? "Start ordering" : tab === "signup" ? "Create account" : "Sign in"}
        </button></div>
        {tab === "start" && <p style={{ margin: 0, color: "var(--ink-faint)", fontSize: 13.5 }}>No sign-up needed. You get a temporary profile with the settings above.</p>}
      </form>

      <aside className="auth-art" aria-hidden="true">
        <div className="ask">Spicy veg dinner under ₹300, no peanuts</div>
        <div className="receipt">
          <div className="receipt-top"><div className="brand"><span className="brand-mark" style={{ width: 28, height: 28 }}><Twig size={16} /></span>twiggy</div><p>Dosa Point 12 · Bengaluru</p></div>
          <ul className="r-lines" style={{ marginTop: 6 }}>
            <li className="r-line" style={{ animation: "none" }}><span className="r-name">Mysore masala dosa</span><span className="r-price num">₹272</span><span className="r-sub">Spicy · 26 min</span></li>
          </ul>
          <div className="r-totals"><div className="grand"><span>Total</span><span className="num">₹272</span></div></div>
          <div className="stamp">Waiting for your yes</div>
        </div>
        <div className="guard"><Shield size={22} /><span>Peanut chutney thali blocked. Contains peanut.</span></div>
      </aside>
    </main>
  );
}
