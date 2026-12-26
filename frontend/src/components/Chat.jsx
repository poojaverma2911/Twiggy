import { useEffect, useRef, useState } from "react";
import { Chevron, Send, Shield, Spark } from "./icons";
import { inr } from "../api";

function inline(s, key) {
  return s.split(/(\*\*[^*]+\*\*)/g).map((p, i) => (p.startsWith("**") && p.endsWith("**") ? <b key={`${key}${i}`}>{p.slice(2, -2)}</b> : p));
}

export function Rich({ text }) {
  const blocks = [];
  let list = [];
  const flush = () => { if (list.length) { blocks.push(<ul key={`u${blocks.length}`}>{list}</ul>); list = []; } };
  (text || "").split("\n").forEach((line, i) => {
    const m = line.match(/^\s*[•\-*]\s+(.*)$/);
    if (m) list.push(<li key={i}>{inline(m[1], i)}</li>);
    else { flush(); if (line.trim()) blocks.push(<p key={`p${i}`}>{inline(line, i)}</p>); }
  });
  flush();
  return <div className="rich">{blocks}</div>;
}

const argText = (a) => Object.entries(a || {}).filter(([, v]) => v !== "" && v !== false && v != null && !(Array.isArray(v) && !v.length))
  .map(([k, v]) => `${k}=${Array.isArray(v) ? v.join("/") : v}`).join("  ");

function Trace({ trace, live }) {
  const [open, setOpen] = useState(live);
  useEffect(() => { if (!live) setOpen(false); }, [live]);
  if (!trace?.length) return null;
  const blocked = trace.filter((t) => t.blocked || (t.ok === false)).length;
  return (
    <div className={`trace ${open ? "open" : ""}`}>
      <button className="trace-head" onClick={() => setOpen(!open)} aria-expanded={open}>
        <Chevron size={14} />
        {live ? "Working" : `Used ${trace.length} tool${trace.length > 1 ? "s" : ""}`}{blocked ? `, ${blocked} refused` : ""}
      </button>
      <div className="trace-list">
        {trace.map((t) => (
          <div key={t.id} className={`call ${t.status === "pending" ? "pending" : t.blocked ? "blocked" : t.ok === false ? "err" : ""}`}>
            <i className="dot" />
            <span><b>{t.name}</b> <span className="args">{argText(t.args)}</span></span>
            <span className="res num">{t.status === "pending" ? "running" : `${t.summary}${t.ms ? ` · ${t.ms}ms` : ""}`}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

function Bot({ m, showTrace, last, busy }) {
  const live = last && busy;
  return (
    <div className="msg-bot">
      <span className="avatar"><Spark size={16} /></span>
      <div className="bot-body">
        {showTrace && <Trace trace={m.trace} live={live} />}
        {m.notices?.map((n, i) => <div key={i} className="shield-note"><Shield size={18} />{n}</div>)}
        {m.text ? <div className={live ? "caret" : ""}><Rich text={m.text} /></div> : live && !m.trace?.length ? <span className="typing" aria-label="Genie is thinking"><i /><i /><i /></span> : null}
      </div>
    </div>
  );
}

export default function Chat({ messages, busy, showTrace, pending, needsSecond, cart, suggestions, onSend, brain }) {
  const [text, setText] = useState("");
  const end = useRef(null);
  const ta = useRef(null);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [messages, busy]);
  useEffect(() => { const el = ta.current; if (el) { el.style.height = "auto"; el.style.height = Math.min(el.scrollHeight, 140) + "px"; } }, [text]);
  const send = (t) => { const v = (t ?? text).trim(); if (!v || busy) return; setText(""); onSend(v); };
  const yesLabel = needsSecond ? `Yes, ${inr(cart?.total)} is right` : cart?.high_value || cart?.over_budget ? `Yes, order for ${inr(cart.total)}` : "Yes, place it";
  const empty = messages.length === 0;
  return (
    <>
      <div className="scroll">
        <div className="col">
          {empty && (
            <div className="empty">
              <h2>What are you in the mood for?</h2>
              <p>Describe it the way you would to a friend: dish, budget, how fast. Genie searches, fills your receipt, and waits for your yes.</p>
              <div className="chips">{suggestions.map((s) => <button key={s} className="suggest" onClick={() => send(s)}>{s}</button>)}</div>
            </div>
          )}
          {messages.map((m, i) => m.role === "user"
            ? <div key={m.id} className="msg-user">{m.text}</div>
            : <Bot key={m.id} m={m} showTrace={showTrace} last={i === messages.length - 1} busy={busy} />)}
          {pending && !busy && (
            <div className="quick" style={{ marginLeft: 42 }}>
              <button className="btn btn-primary" onClick={() => send("Yes")}>{yesLabel}</button>
              <button className="btn btn-quiet" onClick={() => ta.current?.focus()}>Change something</button>
              <button className="btn btn-quiet" onClick={() => send("No")}>Not now</button>
            </div>
          )}
          <div ref={end} />
        </div>
      </div>
      <div className="composer-wrap">
        <form className="composer" onSubmit={(e) => { e.preventDefault(); send(); }}>
          <label className="sr" htmlFor="msg">Message Genie</label>
          <textarea id="msg" ref={ta} rows={1} value={text} placeholder="Try: spicy veg dinner under ₹300, no peanuts" disabled={busy}
            onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }} />
          <button className="send" type="submit" disabled={busy || !text.trim()} aria-label="Send"><Send size={20} /></button>
        </form>
        <p className="hint">Genie never places an order without your yes. Safety checks run in Twiggy’s code, not just in the prompt.</p>
      </div>
    </>
  );
}
