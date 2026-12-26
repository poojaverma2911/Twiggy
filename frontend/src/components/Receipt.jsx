import { useEffect, useState } from "react";
import { api, inr, streamOrder } from "../api";
import { Check, Minus, Plus, Twig } from "./icons";
import { Chilli, VegMark } from "./icons";

function Countdown({ until }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t); }, []);
  const s = Math.max(0, Math.floor(until - now / 1000));
  return <>{Math.floor(s / 60)}:{String(s % 60).padStart(2, "0")}</>;
}

export function CartReceipt({ cart, preview, city, onCart, onToast }) {
  const [busy, setBusy] = useState(false);
  const change = async (it, qty) => {
    if (busy) return; setBusy(true);
    try { onCart(await api.setQty(it.dish_id, qty)); } catch (e) { onToast(e.message); } finally { setBusy(false); }
  };
  const empty = !cart || cart.empty || !cart.items?.length;
  return (
    <div className="receipt" aria-live="polite">
      <div className="receipt-top">
        <div className="brand"><span className="brand-mark" style={{ width: 28, height: 28 }}><Twig size={16} /></span>twiggy</div>
        <p>{empty ? city : `${cart.restaurant?.name} · ${city}`}</p>
      </div>
      {empty ? (
        <div className="r-empty"><b>Your receipt is empty</b>Ask Genie for a dish. It will print here as it is added.</div>
      ) : (
        <>
          <ul className="r-lines">
            {cart.items.map((it) => (
              <li className="r-line" key={it.dish_id}>
                <span className="r-name"><VegMark type={it.veg_type} />{it.name}</span>
                <span className="r-price num">{inr(it.line_total)}</span>
                <span className="r-sub">
                  <span className="spice" aria-label={`Spice ${it.spice_level} of 5`}>{[1, 2, 3, 4, 5].map((n) => <Chilli key={n} on={n <= it.spice_level} />)}</span>
                  <span className="num">{inr(it.unit_price)} each</span>
                </span>
                <span className="stepper">
                  <button aria-label={`Remove one ${it.name}`} onClick={() => change(it, it.qty - 1)}><Minus size={14} /></button>
                  <span className="num">{it.qty}</span>
                  <button aria-label={`Add one ${it.name}`} onClick={() => change(it, it.qty + 1)}><Plus size={14} /></button>
                </span>
              </li>
            ))}
          </ul>
          <div className="r-totals num">
            <div><span>Subtotal</span><span>{inr(cart.subtotal)}</span></div>
            <div><span>Delivery</span><span>Free</span></div>
            <div className="grand"><span>Total</span><span>{inr(cart.total)}</span></div>
          </div>
          <p className="r-eta">Arrives in about <b className="num">{cart.eta_minutes} min</b> at {cart.address}</p>
          {cart.warnings?.map((w) => <p className="r-warn" key={w.code}>{w.message}</p>)}
          {preview && (
            <div className="stamp">Waiting for your yes
              <small>Preview {preview.confirmation_id.slice(0, 8)} · valid for <span className="num"><Countdown until={preview.expires_at} /></span></small>
            </div>
          )}
        </>
      )}
    </div>
  );
}

const STEPS = [["PLACED", "Placed"], ["ACCEPTED", "Accepted"], ["PREPARING", "Preparing"], ["OUT_FOR_DELIVERY", "On the way"], ["DELIVERED", "Delivered"]];
const fmt = (t) => new Date(t * 1000).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", second: "2-digit" });

export function Tracker({ order, onOrder, onDone, onToast }) {
  const id = order.order_id;
  useEffect(() => {
    if (["DELIVERED", "CANCELLED"].includes(order.status)) return;
    const ctl = new AbortController();
    let poll;
    streamOrder(id, onOrder, ctl.signal).catch(() => {
      if (ctl.signal.aborted) return;
      poll = setInterval(async () => { try { onOrder(await api.order(id)); } catch { /* retry */ } }, 3000);
    });
    return () => { ctl.abort(); clearInterval(poll); };
  }, [id, order.status === "DELIVERED" || order.status === "CANCELLED"]); // eslint-disable-line

  const idx = Math.max(0, STEPS.findIndex(([k]) => k === order.status));
  const cancelled = order.status === "CANCELLED";
  const delivered = order.status === "DELIVERED";
  const fill = (idx / (STEPS.length - 1)) * 100;
  const cancel = async () => { try { onOrder(await api.cancel(id)); onToast("Order cancelled"); } catch (e) { onToast(e.message); } };
  const headline = cancelled ? "Cancelled" : delivered ? "Delivered" : { PLACED: "Order placed", ACCEPTED: "Restaurant accepted", PREPARING: "Being prepared", OUT_FOR_DELIVERY: "Rider is on the way" }[order.status];
  return (
    <div className="receipt" aria-live="polite">
      <div className="receipt-top">
        <div className="brand"><span className="brand-mark" style={{ width: 28, height: 28 }}><Twig size={16} /></span>twiggy</div>
        <p className="num">{order.order_id}</p>
      </div>
      <h2 className="track-title">{headline}</h2>
      <p className="track-sub">{order.restaurant.name}{!cancelled && !delivered && order.eta_remaining_minutes != null && <> · about <b className="num">{order.eta_remaining_minutes} min</b> to go</>}</p>
      {delivered && <span className="delivered-badge"><Check size={16} />Enjoy your meal</span>}
      {!cancelled && (
        <div className="route" role="img" aria-label={`Order status: ${headline}`}>
          <div className="route-fill" style={{ width: `calc(${fill}% - ${fill / 100 * 16}px)` }} />
          {STEPS.map(([k, l], i) => <div key={k} className={`stop ${i < idx || delivered ? "done" : i === idx ? "now" : ""}`}><i /><span>{l}</span></div>)}
        </div>
      )}
      <ul className="timeline num" style={{ marginTop: cancelled ? 18 : 40 }}>
        {order.timeline.map((e) => <li key={e.status}><b>{e.status.replace(/_/g, " ").toLowerCase().replace(/^./, (c) => c.toUpperCase())}</b><span>{fmt(e.at)}</span></li>)}
      </ul>
      <ul className="r-lines" style={{ marginTop: 10 }}>
        {order.items.map((it) => <li className="r-line" key={it.dish_id} style={{ animation: "none" }}><span className="r-name"><VegMark type={it.veg_type} />{it.qty} × {it.name}</span><span className="r-price num">{inr(it.line_total)}</span></li>)}
      </ul>
      <div className="r-totals num"><div className="grand"><span>Paid on delivery</span><span>{inr(order.total)}</span></div></div>
      <div className="track-actions">
        {order.can_cancel && <button className="btn btn-danger" onClick={cancel}>Cancel order</button>}
        {(delivered || cancelled) && <button className="btn btn-primary" onClick={onDone}>Order something else</button>}
        {!delivered && !cancelled && !order.can_cancel && <button className="btn btn-quiet" onClick={onDone}>Back to cart</button>}
      </div>
    </div>
  );
}
