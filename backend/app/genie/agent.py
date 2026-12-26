"""Runs one Genie turn: loads session, connects to MCP, picks a brain, streams events, saves session."""
from __future__ import annotations

import asyncio
import time
from typing import AsyncIterator

from .. import config, db
from .gateway import Gateway, SessionState
from .gemini_brain import BrainUnavailable, GeminiBrain
from .mcp_client import McpToolbox
from .rules_brain import RulesBrain

_locks: dict[str, asyncio.Lock] = {}


def load_state(user_id: str) -> SessionState:
    row = db.one("SELECT state FROM genie_sessions WHERE user_id=?", user_id)
    return SessionState.from_json(db.jload(row["state"]) if row else None)


def save_state(user_id: str, state: SessionState) -> None:
    with db.tx() as c:
        c.execute("INSERT INTO genie_sessions(user_id,state,updated_at) VALUES (?,?,?) "
                  "ON CONFLICT(user_id) DO UPDATE SET state=excluded.state, updated_at=excluded.updated_at",
                  (user_id, db.jdump(state.to_json()), time.time()))


def reset_state(user_id: str) -> None:
    with db.tx() as c:
        c.execute("DELETE FROM genie_sessions WHERE user_id=?", (user_id,))


async def run_turn(user: dict, token: str, text: str, *, brain: str | None = None, mcp_url: str | None = None) -> AsyncIterator[dict]:
    """Yields UI events. Runs the whole turn in ONE task (anyio cancel scopes must not cross tasks)."""
    queue: asyncio.Queue = asyncio.Queue()
    lock = _locks.setdefault(user["id"], asyncio.Lock())

    async def emit(ev: dict) -> None:
        await queue.put(ev)

    async def worker() -> None:
        started = time.time()
        async with lock:
            state = load_state(user["id"])
            state.turn += 1
            state.display.append({"role": "user", "text": text})
            reply_parts: list[str] = []
            trace: list[dict] = []
            usage = {"tokens_in": 0, "tokens_out": 0, "llm_calls": 0, "brain": "offline-rules", "tool_calls": 0}

            async def tee(ev: dict) -> None:
                if ev["type"] in ("tool_call", "tool_result", "notice"):
                    trace.append(ev)
                await emit(ev)

            async def say(chunk: str, stream: bool = False) -> None:
                reply_parts.append(chunk)
                if stream:
                    await emit({"type": "text", "delta": chunk})
                else:  # rules brain speaks in one piece: stream it word by word so the UI feels alive
                    words = chunk.split(" ")
                    for i in range(0, len(words), 3):
                        await emit({"type": "text", "delta": " ".join(words[i:i + 3]) + (" " if i + 3 < len(words) else "")})
                        await asyncio.sleep(0.012)

            try:
                async with McpToolbox(mcp_url or config.MCP_INTERNAL_URL, token) as tools:
                    gw = Gateway(tools, state, text, tee)
                    use_gemini = (brain or ("gemini" if config.GEMINI_API_KEY else "rules")) == "gemini" and bool(config.GEMINI_API_KEY)
                    done = False
                    if use_gemini:
                        g = GeminiBrain(gw, state, user, say)
                        try:
                            await g.run(text)
                            done = True
                            usage.update(tokens_in=g.tokens_in, tokens_out=g.tokens_out, llm_calls=g.llm_calls, brain=f"gemini:{config.GEMINI_MODEL}")
                        except BrainUnavailable as e:
                            await tee({"type": "notice", "kind": "fallback", "text": f"Gemini unavailable ({str(e)[:80]}). Using the offline brain for this reply."})
                            reply_parts.clear()
                            await emit({"type": "reset_text"})
                    if not done:
                        await RulesBrain(gw, state, user, say).run(text)
                    usage["tool_calls"] = gw.tool_calls
                    usage["blocked"] = list(gw.blocked)
            except Exception as e:  # never leave the UI hanging
                import traceback; traceback.print_exc()
                await emit({"type": "error", "message": f"Something went wrong ({type(e).__name__}). Please try again."})
                reply_parts.append("Something went wrong on my side. Please try again.")
            reply = "".join(reply_parts).strip()
            state.display.append({"role": "assistant", "text": reply, "trace": trace[-24:]})
            state.display = state.display[-60:]
            if not state.history or usage["brain"] == "offline-rules":
                # keep an LLM-readable text history even when the rules brain answered
                from google.genai import types  # local import: optional dependency path
                state.history = (state.history + [
                    types.Content(role="user", parts=[types.Part(text=text)]).model_dump_json(exclude_none=True),
                    types.Content(role="model", parts=[types.Part(text=reply or "…")]).model_dump_json(exclude_none=True),
                ])[-40:]
            save_state(user["id"], state)
            usage["latency_ms"] = int((time.time() - started) * 1000)
            await emit({"type": "done", "usage": usage, "pending": bool(state.pending)})
            await queue.put(None)

    task = asyncio.create_task(worker())
    try:
        while True:
            ev = await queue.get()
            if ev is None:
                break
            yield ev
    finally:
        if not task.done():
            task.cancel()
