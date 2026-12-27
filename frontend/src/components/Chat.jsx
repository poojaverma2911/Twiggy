import { useEffect, useRef, useState } from "react";
import { Chevron, Mic, Send, Shield, Spark, Speaker } from "./icons";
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

// Voice uses the browser's own speech features (no extra service). Both are optional: the buttons only appear if the browser supports them.
const SR = typeof window !== "undefined" ? window.SpeechRecognition || window.webkitSpeechRecognition : null;
const canSpeak = typeof window !== "undefined" && "speechSynthesis" in window && typeof SpeechSynthesisUtterance !== "undefined";
const VOICE_LANG = "en-IN";
const spoken = (s) => s.replace(/\*\*/g, "").replace(/^\s*[•\-*]\s+/gm, "").replace(/₹\s?([\d,]+)/g, "$1 rupees").replace(/\s+/g, " ").trim();
const readPref = () => { try { return localStorage.getItem("twiggy.readAloud") === "1"; } catch { return false; } };
const savePref = (v) => { try { localStorage.setItem("twiggy.readAloud", v ? "1" : "0"); } catch { /* storage can be blocked */ } };

export default function Chat({ messages, busy, showTrace, pending, needsSecond, cart, suggestions, onSend, brain }) {
  const [text, setText] = useState("");
  const end = useRef(null);
  const ta = useRef(null);
  const [listening, setListening] = useState(false);
  const [voiceNote, setVoiceNote] = useState("");
  const [readAloud, setReadAloud] = useState(readPref);
  const rec = useRef(null);
  const wasBusy = useRef(false);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [messages, busy]);
  useEffect(() => { const el = ta.current; if (el) { el.style.height = "auto"; el.style.height = Math.min(el.scrollHeight, 140) + "px"; } }, [text]);
  const send = (t) => { const v = (t ?? text).trim(); if (!v || busy) return; if (canSpeak) window.speechSynthesis.cancel(); setText(""); setVoiceNote(""); onSend(v); };
  // the recognition callbacks outlive a render, so they read the latest values through refs
  const latest = useRef({});
  latest.current = { send, pending };

  const toggleMic = () => {
    if (listening) { rec.current?.stop(); return; }
    if (canSpeak) window.speechSynthesis.cancel();
    const r = new SR();
    r.lang = VOICE_LANG; r.interimResults = true; r.continuous = false;
    let heard = "";
    r.onstart = () => { setListening(true); setVoiceNote(""); };
    r.onresult = (e) => {
      let final = "", interim = "";
      for (let i = 0; i < e.results.length; i++) (e.results[i].isFinal ? (final += e.results[i][0].transcript) : (interim += e.results[i][0].transcript));
      heard = final.trim();
      setText((final + interim).trim());
    };
    r.onerror = (e) => {
      if (e.error === "not-allowed" || e.error === "service-not-allowed") setVoiceNote("The microphone is blocked. Allow it in your browser's site settings to talk to Genie.");
      else if (e.error === "no-speech") setVoiceNote("I didn't hear anything. Tap the mic and try again.");
      else if (e.error !== "aborted") setVoiceNote("Voice input stopped. You can type instead.");
    };
    r.onend = () => {
      setListening(false);
      if (!heard) return;
      // Never auto-send while an order waits for "yes": a misheard word must not place an order.
      if (latest.current.pending) setVoiceNote("Check what I heard, then press send. I don't send automatically while your order waits for a yes.");
      else latest.current.send(heard);
    };
    rec.current = r;
    try { r.start(); } catch { setListening(false); }
  };
  useEffect(() => () => { rec.current?.abort(); if (canSpeak) window.speechSynthesis.cancel(); }, []);
  useEffect(() => { if (busy) rec.current?.abort(); }, [busy]);
  // read the finished reply aloud
  useEffect(() => {
    if (wasBusy.current && !busy && readAloud && canSpeak) {
      const last = [...messages].reverse().find((m) => m.role !== "user");
      if (last?.text) { window.speechSynthesis.cancel(); const u = new SpeechSynthesisUtterance(spoken(last.text)); u.lang = VOICE_LANG; window.speechSynthesis.speak(u); }
    }
    wasBusy.current = busy;
  }, [busy]); // eslint-disable-line react-hooks/exhaustive-deps
  const toggleRead = () => { const v = !readAloud; setReadAloud(v); savePref(v); if (!v && canSpeak) window.speechSynthesis.cancel(); };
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
          <textarea id="msg" ref={ta} rows={1} value={text} placeholder={listening ? "Listening…" : "Try: spicy veg dinner under ₹300, no peanuts"} disabled={busy}
            onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }} />
          {canSpeak && (
            <button type="button" className={`voice-btn ${readAloud ? "on" : ""}`} onClick={toggleRead} aria-pressed={readAloud}
              aria-label="Read Genie's replies aloud" title={readAloud ? "Replies are read aloud" : "Read replies aloud"}><Speaker size={20} muted={!readAloud} /></button>
          )}
          {SR && (
            <button type="button" className={`voice-btn ${listening ? "listening" : ""}`} onClick={toggleMic} disabled={busy} aria-pressed={listening}
              aria-label={listening ? "Stop listening" : "Speak your order"} title={listening ? "Stop listening" : "Speak your order"}><Mic size={20} /></button>
          )}
          <button className="send" type="submit" disabled={busy || !text.trim()} aria-label="Send"><Send size={20} /></button>
        </form>
        {voiceNote && <p className="hint voice-note" role="status">{voiceNote}</p>}
        <p className="hint">Genie never places an order without your yes. Safety checks run in Twiggy’s code, not just in the prompt.</p>
      </div>
    </>
  );
}
