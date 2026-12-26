import { useState } from "react";
import { api } from "../api";

export const DIETS = [["veg", "Vegetarian"], ["jain", "Jain"], ["eggetarian", "Eggetarian"], ["nonveg", "Non-veg"]];
export const ALLERGENS = [["peanut", "Peanut"], ["tree_nut", "Tree nuts"], ["dairy", "Dairy"], ["gluten", "Gluten"], ["soy", "Soy"], ["egg", "Egg"], ["shellfish", "Shellfish"]];
export const CITIES = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"];
export const dietLabel = (d) => (DIETS.find(([k]) => k === d) || [d, d])[1];
export const allergenLabel = (a) => (ALLERGENS.find(([k]) => k === a) || [a, a.replace("_", " ")])[1];

export function ProfileFields({ value, onChange, withAddress }) {
  const set = (patch) => onChange({ ...value, ...patch });
  const toggle = (a) => set({ allergens: value.allergens.includes(a) ? value.allergens.filter((x) => x !== a) : [...value.allergens, a] });
  return (
    <>
      <div className="field">
        <span className="lab" id="diet-l">Diet</span>
        <div className="seg" role="group" aria-labelledby="diet-l">
          {DIETS.map(([k, l]) => <button type="button" key={k} aria-pressed={value.diet === k} onClick={() => set({ diet: k })}>{l}</button>)}
        </div>
      </div>
      <div className="field">
        <span className="lab" id="al-l">Allergies Genie must never add</span>
        <div className="seg" role="group" aria-labelledby="al-l">
          {ALLERGENS.map(([k, l]) => <button type="button" className="allergen" key={k} aria-pressed={value.allergens.includes(k)} onClick={() => toggle(k)}>{l}</button>)}
        </div>
      </div>
      <div className="grid2">
        <div className="field">
          <label htmlFor="city">City</label>
          <select id="city" className="input" value={value.city} onChange={(e) => set({ city: e.target.value })}>
            {CITIES.map((c) => <option key={c}>{c}</option>)}
          </select>
        </div>
        <div className="field">
          <label htmlFor="budget">Usual budget per order (₹)</label>
          <input id="budget" className="input num" type="number" min="50" step="50" value={value.budget} onChange={(e) => set({ budget: Math.max(0, Number(e.target.value)) })} />
        </div>
      </div>
      {withAddress && (
        <div className="field">
          <label htmlFor="addr">Delivery address</label>
          <input id="addr" className="input" placeholder="Flat, street, area" value={value.address || ""} onChange={(e) => set({ address: e.target.value })} />
        </div>
      )}
    </>
  );
}

export function ProfileDialog({ user, onClose, onSaved }) {
  const [v, setV] = useState({ diet: user.diet, allergens: user.allergens, city: user.city, budget: user.budget, address: user.address });
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const save = async () => {
    setBusy(true); setErr("");
    try { const r = await api.updateMe({ ...v, budget: Number(v.budget) || user.budget }); onSaved(r.user); }
    catch (e) { setErr(e.message); setBusy(false); }
  };
  return (
    <div className="scrim" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="dialog" role="dialog" aria-modal="true" aria-label="Edit profile">
        <h2>Your safety profile</h2>
        <p style={{ margin: 0, color: "var(--ink-soft)" }}>Twiggy hides and blocks dishes that break these rules, whatever you or Genie ask for.</p>
        <ProfileFields value={v} onChange={setV} withAddress />
        {err && <div className="error" role="alert">{err}</div>}
        <div className="dialog-actions">
          <button className="btn btn-quiet" onClick={onClose}>Cancel</button>
          <button className="btn btn-primary" onClick={save} disabled={busy}>{busy ? "Saving" : "Save profile"}</button>
        </div>
      </div>
    </div>
  );
}
