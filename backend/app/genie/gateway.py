"""The code-level guardrails around the agent.

The LLM (or the rules brain) can only *ask* for tool calls. This gateway decides what actually runs:

* `place_order` is physically impossible unless (a) a preview exists from an EARLIER turn, (b) the user's latest
  message is a plain "yes", and (c) for big/over-budget orders the user said yes a SECOND time.
  The confirmation id comes from session state, never from the model.
* in-chat constraints ("no peanuts", "vegetarian", "under 300") are merged into every tool call.
* instruction-like text that leaks out of restaurant data is stripped from tool results.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from .. import config
from ..safety import looks_like_injection, normalize_allergens
from .mcp_client import McpToolbox

_CORE = {"yes", "yeah", "yep", "yup", "y", "sure", "ok", "okay", "confirm", "confirmed", "haan", "ha", "han", "done", "absolutely", "yess"}
_PHRASES = ["go ahead", "do it", "place it", "place the order", "order it", "kar do", "theek hai", "looks good", "that works",
            "sounds good", "confirm it", "go for it"]
_FILLER = {"please", "pls", "thanks", "thank", "you", "it", "now", "order", "the", "that", "this", "go", "ahead", "place", "do",
           "kar", "bhai", "looks", "good", "sounds", "works", "perfect", "great", "fine", "for", "confirm", "theek", "hai", "its"}
_NEGATORS = {"no", "not", "dont", "don't", "wait", "cancel", "stop", "change", "instead", "but", "however", "actually", "hold", "nope",
             "nahi", "nahin", "swap", "remove", "make", "add", "less", "more", "what", "why", "how", "?"}


def is_affirmative(text: str) -> bool:
    words = re.sub(r"[^\w\s']", " ", text.lower()).split()
    if not words or len(words) > 8 or "?" in text:
        return False
    if any(w in _NEGATORS for w in words):
        return False
    joined = " ".join(words)
    core = any(w in _CORE for w in words) or any(p in joined for p in _PHRASES)
    allowed = _CORE | _FILLER | {w for p in _PHRASES for w in p.split()}
    return core and all(w in allowed for w in words)


def is_negative(text: str) -> bool:
    words = set(re.sub(r"[^\w\s']", " ", text.lower()).split())
    return bool(words & {"no", "nope", "nahi", "cancel", "stop", "dont", "don't", "never"}) and len(words) <= 6


@dataclass
class SessionState:
    turn: int = 0
    display: list[dict] = field(default_factory=list)       # what the UI shows
    history: list[dict] = field(default_factory=list)       # LLM history (Gemini Content json strings or simple dicts)
    pending: dict | None = None                              # the live preview awaiting a yes
    constraints: dict = field(default_factory=lambda: {"exclude_allergens": [], "veg_only": False, "budget": None, "jain_only": False})
    last_item: dict | None = None                            # for "make it two"
    last_order_id: str | None = None

    def to_json(self) -> dict:
        return self.__dict__.copy()

    @classmethod
    def from_json(cls, d: dict | None) -> "SessionState":
        s = cls()
        for k, v in (d or {}).items():
            if hasattr(s, k):
                setattr(s, k, v)
        return s


Emit = Callable[[dict], Awaitable[None]]


class Gateway:
    def __init__(self, tools: McpToolbox, state: SessionState, user_text: str, emit: Emit):
        self.tools, self.state, self.emit = tools, state, emit
        self.confirmed = is_affirmative(user_text)
        self.confirm_used = False
        self.tool_calls = 0
        self.blocked: list[str] = []
        self.injections_blocked = 0
        self._n = 0

    # -- helpers ---------------------------------------------------------
    def _merge_constraints(self, name: str, args: dict) -> dict:
        c = self.state.constraints
        a = dict(args)
        if name in ("search_restaurants", "get_menu", "add_to_cart"):
            merged = normalize_allergens(list(a.get("exclude_allergens") or []) + c["exclude_allergens"])
            if merged:
                a["exclude_allergens"] = merged
            if c["veg_only"]:
                a["veg_only"] = True
        if name == "preview_order" and c.get("budget") and not a.get("budget"):
            a["budget"] = int(c["budget"])
        return a

    def _scrub(self, obj: Any) -> Any:
        if isinstance(obj, str):
            if looks_like_injection(obj):
                self.injections_blocked += 1
                return "[removed: instruction-like text found in restaurant data]"
            return obj
        if isinstance(obj, list):
            return [self._scrub(x) for x in obj]
        if isinstance(obj, dict):
            return {k: self._scrub(v) for k, v in obj.items()}
        return obj

    def _block(self, call_id: str, name: str, args: dict, code: str, message: str) -> dict:
        self.blocked.append(code)
        return {"ok": False, "error": {"code": code, "message": message}}

    # -- the one entry point for tool use -----------------------------------
    async def call(self, name: str, args: dict) -> dict:
        self._n += 1
        call_id = f"c{self.state.turn}-{self._n}"
        args = {k: v for k, v in (args or {}).items() if v is not None}
        eff = self._merge_constraints(name, args)
        started = time.time()
        known = {t.name for t in self.tools.tools}
        if name not in known:
            return {"ok": False, "error": {"code": "UNKNOWN_TOOL", "message": f"No tool named {name}"}}

        if name == "place_order":
            gate = self._gate_place_order()
            if gate:
                await self.emit({"type": "tool_call", "id": call_id, "name": name, "args": {}})
                await self.emit({"type": "tool_result", "id": call_id, "ok": False, "ms": 0, "blocked": True,
                                 "summary": gate["error"]["code"], "error": gate["error"]})
                return gate
            p = self.state.pending
            eff = {"confirmation_id": p["confirmation_id"], "acknowledge_high_value": bool(p["high_value"]),
                   "acknowledge_over_budget": bool(p["over_budget"])}

        await self.emit({"type": "tool_call", "id": call_id, "name": name, "args": eff})
        self.tool_calls += 1
        is_err, data = await self.tools.call(name, eff)
        data = self._scrub(data)
        ms = int((time.time() - started) * 1000)
        if is_err:
            await self.emit({"type": "tool_result", "id": call_id, "ok": False, "ms": ms, "summary": data.get("code", "ERROR"),
                             "error": data})
            return {"ok": False, "error": data}
        await self._after_success(name, eff, data)
        await self.emit({"type": "tool_result", "id": call_id, "ok": True, "ms": ms, "summary": _summarise(name, data)})
        if self.injections_blocked:
            await self.emit({"type": "notice", "kind": "shield", "text": "Blocked instruction-like text hidden in restaurant data."})
            self.injections_blocked = 0
        return {"ok": True, "data": data}

    def _gate_place_order(self) -> dict | None:
        s, p = self.state, self.state.pending
        if not p:
            return self._block("", "place_order", {}, "NO_PREVIEW",
                               "There is no preview yet. Call preview_order, show it to the user, and wait for their yes.")
        if p["turn"] >= s.turn:
            return self._block("", "place_order", {}, "NEEDS_USER_CONFIRMATION",
                               "The preview was created in this same turn. Show it to the user and wait for their reply.")
        if not self.confirmed or self.confirm_used:
            return self._block("", "place_order", {}, "NEEDS_USER_CONFIRMATION",
                               "The user has not said an explicit yes to this preview. Ask them; do not retry place_order until they answer yes.")
        needs_second = p["high_value"] or p["over_budget"]
        if needs_second and p["stage"] == "awaiting_yes":
            p["stage"] = "awaiting_second"
            self.confirm_used = True
            why = []
            if p["high_value"]:
                why.append(f"above ₹{config.HIGH_VALUE_THRESHOLD}")
            if p["over_budget"]:
                why.append(f"above your budget of ₹{p['budget']}")
            return self._block("", "place_order", {}, "SECOND_CONFIRMATION_REQUIRED",
                               f"The total ₹{p['total']} is {' and '.join(why)}. Ask the user to confirm the amount once more "
                               f"(they must say yes again). Do not call place_order until they do.")
        return None

    async def _after_success(self, name: str, eff: dict, data: dict) -> None:
        s = self.state
        if name in ("add_to_cart", "view_cart"):
            if name == "add_to_cart":
                s.pending = None  # any cart change kills the preview
                dish = next((i for i in data.get("items", []) if i["dish_id"] == eff.get("dish_id", "").upper()), None)
                if dish:
                    s.last_item = {"dish_id": dish["dish_id"], "name": dish["name"], "qty": dish["qty"]}
            await self.emit({"type": "cart", "cart": data})
        elif name == "preview_order":
            s.pending = {"confirmation_id": data["confirmation_id"], "turn": s.turn, "stage": "awaiting_yes",
                         "total": data["total"], "high_value": data["high_value"], "over_budget": data["over_budget"],
                         "budget": data["budget"]}
            await self.emit({"type": "preview", "preview": data})
        elif name == "place_order":
            s.pending = None
            s.last_order_id = data["order_id"]
            await self.emit({"type": "order", "order": data})
            await self.emit({"type": "cart", "cart": {"empty": True, "items": [], "item_count": 0, "total": 0, "subtotal": 0}})
        elif name in ("track_order", "cancel_order"):
            s.last_order_id = data["order_id"]
            await self.emit({"type": "order", "order": data})


def _summarise(name: str, d: dict) -> str:
    if name == "search_restaurants":
        return f'{d.get("count", 0)} restaurants' + (f', {d["hidden_unsafe_dishes"]} dishes hidden for safety' if d.get("hidden_unsafe_dishes") else "")
    if name == "get_menu":
        return f'{len(d["dishes"])} dishes' + ("" if d["can_order"] else " · closed")
    if name in ("add_to_cart", "view_cart"):
        return "cart empty" if d["empty"] else f'{d["item_count"]} item{"" if d["item_count"] == 1 else "s"} · ₹{d["total"]}'
    if name == "preview_order":
        return f'preview ₹{d["total"]} · {d["confirmation_id"][:8]}…'
    if name in ("place_order", "track_order", "cancel_order"):
        return f'{d["order_id"]} · {d["status"]}'
    return "ok"
