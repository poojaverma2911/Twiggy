"""Offline "brain" for Genie: a deterministic planner that drives the very same gateway and MCP tools.

Why it exists: (1) the demo keeps working with no API key or when Gemini is rate limited, (2) the eval suite is
reproducible and free, (3) it documents the exact ask-vs-act policy the LLM is also told to follow.
"""
from __future__ import annotations

import re
from typing import Any

from .. import config
from ..safety import CANONICAL_ALLERGENS, normalize_allergens
from .gateway import Gateway, SessionState, is_affirmative, is_negative

NUM_WORDS = {"one": 1, "a": 1, "an": 1, "two": 2, "couple": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
             "nine": 9, "ten": 10, "dozen": 12, "double": 2, "twice": 2}
_NUM = r"(\d{1,2}|" + "|".join(k for k in NUM_WORDS if k not in ("a", "an")) + r")"

CUISINES = {"chinese": "Chinese", "south indian": "South Indian", "north indian": "North Indian", "biryani": "Biryani",
            "dessert": "Desserts", "sweet": "Desserts", "seafood": "Seafood", "street food": "Street Food",
            "healthy": "Healthy", "light": "Healthy", "salad": "Healthy"}
DISH_WORDS = ["prawn curry", "egg fried rice", "chicken biryani", "mutton biryani", "paneer biryani", "veg biryani", "paneer butter masala",
              "butter chicken", "masala dosa", "idli", "vada pav", "pav bhaji", "pani puri", "dal makhani", "gulab jamun", "brownie",
              "noodles", "fried rice", "biryani", "dosa", "paneer", "chicken", "mutton", "fish", "thali", "khichdi", "paratha", "rasmalai",
              "manchurian", "kathi roll", "chole", "salad", "dessert", "curry"]
# dish -> cuisine to fall back on when the exact dish is unavailable for this user
ALT_CUISINE = {"prawn curry": "Seafood", "egg fried rice": "Chinese", "fried rice": "Chinese", "noodles": "Chinese", "chicken biryani": "Biryani"}
ALT_QUERY = {"prawn curry": "fish", "egg fried rice": "fried rice"}
_ALLERGEN_WORDS = {"shellfish": {"prawn", "crab", "shrimp"}, "egg": {"egg"}, "peanut": {"peanut"}, "dairy": {"paneer", "butter", "cheese"}}


def _BLOCKED_WORDS(allergens: list[str]) -> set[str]:
    out: set[str] = set()
    for a in allergens:
        out |= _ALLERGEN_WORDS.get(a, set())
    return out


MEAL_WORDS = {"lunch", "dinner", "breakfast", "snack", "brunch", "meal", "supper"}


def inr(n: int | float) -> str:
    return f"₹{int(n):,}"


def parse_request(text: str, state: SessionState) -> dict[str, Any]:
    low = text.lower()
    q: dict[str, Any] = {"allergens": [], "qty": None, "dish": None, "cuisine": None, "budget": None, "eta": None,
                         "spice": None, "veg": False, "jain": False, "restaurant": None, "meal": None}
    for m in re.finditer(r"(?:no|without|allergic to|allergy to|allergy|free of|avoid|except)\s+([a-z_ ]{3,14}?)(?=\s|,|\.|$|under|below)", low):
        w = m.group(1).strip().split(" ")[0]
        for a in normalize_allergens([w]):
            if a in CANONICAL_ALLERGENS and a not in q["allergens"]:
                q["allergens"].append(a)
    for m in re.finditer(r"([a-z]+)[ -]free", low):
        for a in normalize_allergens([m.group(1)]):
            if a in CANONICAL_ALLERGENS and a not in q["allergens"]:
                q["allergens"].append(a)
    if re.search(r"\b(allergic to)\s+(nuts?|tree nuts?)\b", low):
        q["allergens"] = list(dict.fromkeys(q["allergens"] + ["peanut", "tree_nut"]))
    if re.search(r"\b(vegetarian|veg|pure veg)\b", low) and not re.search(r"non[- ]?veg", low):
        q["veg"] = True
    if "jain" in low:
        q["jain"] = True
    m = re.search(r"(?:under|below|within|less than|upto|up to|max(?:imum)?|budget(?: of)?|around)\s*(?:rs\.?|inr|₹)?\s*(\d{2,5})\b(?!\s*(?:min|mins|minutes))", low) \
        or re.search(r"(?:₹|rs\.?\s*)(\d{2,5})\b", low)
    if m:
        q["budget"] = int(m.group(1))
    m = re.search(r"(?:in|within|under|less than|by)\s*(\d{2,3})\s*(?:min|mins|minutes)", low)
    if m:
        q["eta"] = int(m.group(1))
    if re.search(r"not (too )?spicy|less spicy|mild|no spice", low):
        q["spice"] = "mild"
    elif re.search(r"spicy|hot|fiery|chatpata|teekha", low):
        q["spice"] = "hot"
    for k, v in CUISINES.items():
        if k in low:
            q["cuisine"] = v
            break
    for dw in DISH_WORDS:
        if dw in low:
            q["dish"] = dw
            break
    for mw in MEAL_WORDS:
        if mw in low:
            q["meal"] = mw
    # quantity: "10 paneer biryanis", "biryani for two", "two plates"
    m = re.search(rf"\bfor\s+{_NUM}\b(?!\s*(?:min|rs|₹))", low) or re.search(rf"\b{_NUM}\s+(?:plates?|portions?|orders?|servings?|of)\b", low)
    if not m and q["dish"]:
        m = re.search(rf"\b{_NUM}\s+(?:[a-z]+\s+)?{re.escape(q['dish'].split()[0])}", low)
    if m:
        v = m.group(1)
        q["qty"] = int(v) if v.isdigit() else NUM_WORDS.get(v, 1)
    m = re.search(r"from\s+([a-z][a-z' ]+?\s*\d{1,3})\b", low) or re.search(r"from\s+([a-z][a-z' ]{3,30}?)(?:,|\.|\bwhatever\b|$)", low)
    if m:
        q["restaurant"] = m.group(1).strip()
    return q


def _is_vague(q: dict) -> bool:
    informative = q["dish"] or q["cuisine"] or q["meal"] or q["spice"] or q["jain"] or q["veg"] or q["restaurant"] or q["budget"] or q["allergens"]
    return not informative


def _lines(cart_or_prev: dict) -> str:
    return "\n".join(f"• {i['qty']} × {i['name']} — {inr(i['line_total'])}" for i in cart_or_prev["items"])


class RulesBrain:
    name = "offline-rules"

    def __init__(self, gw: Gateway, state: SessionState, user: dict, say):
        self.gw, self.s, self.user, self.say = gw, state, user, say
        self.text_low = ""

    async def run(self, text: str) -> None:
        low = text.lower().strip()
        self.text_low = low
        s = self.s
        # 1. a pending preview takes priority: yes / no / something else
        if s.pending:
            if self.gw.confirmed:
                return await self._confirm()
            if is_negative(text):
                s.pending = None
                return await self.say("No problem, I haven't ordered anything. Your cart is still there if you want to change it, or tell me what else you'd like.")
        if not s.pending and self.gw.confirmed and not re.search(r"\d", low):
            return await self.say("There's nothing waiting for your confirmation yet. What would you like to eat? Tell me a dish, cuisine or mood and I'll set it up.")
        if re.search(r"\b(track|where is|where's|status of|how long|eta)\b.*\b(order|food|delivery)\b|\bwhere('s| is) my\b", low) or low in ("track", "track order"):
            return await self._track()
        if re.search(r"\bcancel\b.*\border\b|\bcancel (it|my order)\b", low) and not s.pending:
            return await self._cancel()
        # 2. in-chat constraints become session constraints (merged into every tool call by the gateway)
        q = parse_request(text, s)
        self._remember_constraints(q)
        # 3. edits to the cart
        m = re.search(rf"\bmake (?:it|that|them)\s+{_NUM}\b|^\s*{_NUM}\s*(?:please|pls)?\s*$|\b{_NUM}\s+(?:of (?:it|them|those|that)|plates?)\b|\bchange (?:it )?to\s+{_NUM}\b", low)
        if m:
            raw = next(g for g in m.groups() if g)
            return await self._set_quantity(int(raw) if raw.isdigit() else NUM_WORDS.get(raw, 1))
        if re.search(r"\b(swap|replace|change|instead of)\b", low) and s.last_item:
            return await self._swap(text, q)
        if re.search(r"\b(remove|delete|drop)\b", low) and s.last_item:
            return await self._remove()
        # 4. a new order request
        if _is_vague(q):
            return await self.say("Happy to help! What are you in the mood for: a cuisine (biryani, dosa, Chinese, desserts), or a vibe like spicy or light? And is there a budget I should stay under?")
        return await self._order(q)

    # ------------------------------------------------------------------ pieces
    def _remember_constraints(self, q: dict) -> None:
        c = self.s.constraints
        for a in q["allergens"]:
            if a not in c["exclude_allergens"]:
                c["exclude_allergens"].append(a)
        if q["veg"]:
            c["veg_only"] = True
        if q["jain"]:
            c["jain_only"] = True
        if q["budget"]:
            c["budget"] = q["budget"]

    async def _order(self, q: dict) -> None:
        gw, user = self.gw, self.user
        args: dict[str, Any] = {"sort_by": "rating", "limit": 12}
        if q["dish"]:
            args["query"] = q["dish"]
        if q["cuisine"] and not q["dish"]:
            args["cuisine"] = q["cuisine"]
        if q["jain"] or user["diet"] == "jain":
            args["veg_only"] = True
        if q["budget"]:
            args["max_price"] = q["budget"]
        if q["eta"]:
            args["max_eta_minutes"] = q["eta"]
        if q["spice"] == "hot":
            args["min_spice"] = 4
        elif q["spice"] == "mild":
            args["max_spice"] = 2
        if q["meal"] == "lunch" and "light" in (q["cuisine"] or "").lower():
            args["cuisine"] = "Healthy"
        if q["restaurant"]:
            return await self._named_restaurant(q, args)
        res = await gw.call("search_restaurants", args)
        data = res.get("data", {})
        cands = self._candidates(data, q)
        note = ""
        if data.get("hidden_unsafe_dishes"):
            names = ", ".join(dict.fromkeys(self.s.constraints["exclude_allergens"] + user["allergens"])) or user["diet"]
            note = f"For your safety I only look at dishes that fit your diet and allergies ({names}); {data['hidden_unsafe_dishes']} matching dishes were hidden. "
        if not cands:
            return await self._alternative(q, args, data, note)
        qty = q["qty"] or 1
        rest, dish = self._pick(cands, q, qty)
        res = await gw.call("add_to_cart", {"dish_id": dish["id"], "quantity": qty, "mode": "set", "replace_cart": True})
        if not res["ok"]:
            return await self.say(f"{note}I couldn't add {dish['name']}: {res['error']['message']}")
        return await self._present(note, rest, dish)

    def _candidates(self, data: dict, q: dict) -> list[tuple[dict, dict]]:
        out = []
        wants_sweet = bool(re.search(r"dessert|sweet|mithai|cake|ice cream|jamun|rasmalai|brownie|custard", self.text_low)) or q["cuisine"] == "Desserts"
        for r in data.get("restaurants", []):
            if r["cuisine"] == "Desserts" and not wants_sweet:
                continue  # a "dinner" or "jain food" request should not be answered with a dessert
            for d in r["matching_dishes"]:
                if (q["jain"] or self.s.constraints["jain_only"]) and not d["jain_friendly"]:
                    continue
                if q["budget"] and d["price"] > q["budget"]:
                    continue
                out.append((r, d))
        return out

    def _pick(self, cands, q, qty):
        def key(rd):
            r, d = rd
            fits = 0 if (not q["budget"] or d["price"] * qty <= q["budget"]) else 1
            return (fits, -d["rating"], d["eta_minutes"], d["price"])
        cands = sorted(cands, key=key)
        if q["spice"] == "hot":
            cands = sorted(cands, key=lambda rd: (key(rd)[0], -rd[1]["spice_level"], -rd[1]["rating"]))
        return cands[0]

    async def _present(self, note: str, rest: dict, dish: dict) -> None:
        gw = self.gw
        await gw.call("view_cart", {})
        prev = await gw.call("preview_order", {})
        if not prev["ok"]:
            return await self.say(f"{note}I couldn't prepare the preview: {prev['error']['message']}")
        p = prev["data"]
        extra = ""
        if p["high_value"]:
            extra += f"\n\n⚠️ That's a big order, {inr(p['total'])} is above {inr(config.HIGH_VALUE_THRESHOLD)}. I'll ask you to confirm the amount once more before I place it."
        if p["over_budget"] and not p["high_value"]:
            extra += f"\n\n⚠️ This is above your budget of {inr(p['budget'])}. I'll ask once more before placing it."
        elif p["over_budget"]:
            extra += f" It's also above your budget of {inr(p['budget'])}."
        spice = {0: "not spicy", 1: "mild", 2: "mild", 3: "medium", 4: "spicy", 5: "very spicy"}.get(dish["spice_level"], "medium")
        await self.say(
            f"{note}I'd go with **{dish['name']}** from **{rest['name']}** ({spice}, rated {dish['rating']}).\n\n{_lines(p)}\n\n"
            f"**Total {inr(p['total'])}** · arrives in about **{p['eta_minutes']} min** to {p['address']}.{extra}\n\n"
            f"Shall I place this order? Reply **yes** to confirm, or tell me what to change.")

    async def _alternative(self, q: dict, args: dict, data: dict, note: str) -> None:
        gw = self.gw
        dish = q["dish"]
        blocked_for_safety = bool(data.get("hidden_unsafe_dishes"))
        what = f"**{dish or (q['cuisine'] or 'that')}**"
        if blocked_for_safety:
            lead = (f"{note}I can't offer {what} because it doesn't fit your allergies/diet, so here's a safe alternative instead. ")
        else:
            lead = f"I couldn't find {what} near you right now, so here's the closest thing I found. "
        base = {k: args[k] for k in ("veg_only", "max_price", "max_eta_minutes", "min_spice", "max_spice") if k in args}
        base.update(sort_by="rating", limit=12)
        tries: list[dict] = []
        if dish in ALT_QUERY:
            tries.append({"query": ALT_QUERY[dish]})
        if dish:
            skip = _BLOCKED_WORDS(self.s.constraints["exclude_allergens"] + self.user["allergens"])
            for w in dish.split():
                if w not in skip and w not in {"curry"}:
                    tries.append({"query": w})
        cuisine = q["cuisine"] or ALT_CUISINE.get(dish or "")
        if cuisine:
            tries.append({"cuisine": cuisine})
        if blocked_for_safety:
            tries.append({})  # last resort: the best safe dish of any kind that still meets budget / ETA
        cands = []
        for t in tries[:5]:
            res = await gw.call("search_restaurants", {**base, **t})
            cands = self._candidates(res.get("data", {}), q)
            if cands:
                break
        if not cands:
            return await self.say(f"{note}Sorry, I couldn't find anything safe for you that matches"
                                  f"{' under ' + inr(q['budget']) if q['budget'] else ''}"
                                  f"{' within ' + str(q['eta']) + ' min' if q['eta'] else ''}. "
                                  "Want me to loosen the budget or delivery time, or try another cuisine?")
        rest, d = self._pick(cands, q, q["qty"] or 1)
        r2 = await gw.call("add_to_cart", {"dish_id": d["id"], "quantity": q["qty"] or 1, "mode": "set", "replace_cart": True})
        if not r2["ok"]:
            return await self.say(f"Sorry, I couldn't add a safe alternative: {r2['error']['message']}")
        await self._present(lead, rest, d)

    async def _named_restaurant(self, q: dict, args: dict) -> None:
        res = await self.gw.call("search_restaurants", {**args, "query": q["restaurant"].rsplit(" ", 1)[0] if re.search(r"\d+$", q["restaurant"]) else q["restaurant"],
                                                         "limit": 20})
        want = q["restaurant"].lower()
        q["restaurant"] = q["restaurant"].title()
        exact = [r for r in res.get("data", {}).get("restaurants", []) if r["name"].lower() == want]
        if not exact:
            near = ", ".join(r["name"] for r in res.get("data", {}).get("restaurants", [])[:3])
            return await self.say(f"I couldn't find a restaurant called “{q['restaurant']}” near you."
                                  + (f" Close matches: {near}." if near else "") + " Which one did you mean, or shall I pick a top-rated place for you?")
        r = exact[0]
        d = r["matching_dishes"][0]
        add = await self.gw.call("add_to_cart", {"dish_id": d["id"], "quantity": q["qty"] or 1, "mode": "set", "replace_cart": True})
        if not add["ok"]:
            return await self.say(add["error"]["message"])
        await self._present("", r, d)

    async def _set_quantity(self, n: int) -> None:
        li = self.s.last_item
        if not li:
            return await self.say("Make what two? Your cart is empty. Tell me what you'd like to order and I'll set it up.")
        res = await self.gw.call("add_to_cart", {"dish_id": li["dish_id"], "quantity": n, "mode": "set"})
        if not res["ok"]:
            return await self.say(res["error"]["message"])
        await self._represent(f"Done, **{n} × {li['name']}**.")

    async def _remove(self) -> None:
        li = self.s.last_item
        await self.gw.call("add_to_cart", {"dish_id": li["dish_id"], "quantity": 0, "mode": "set"})
        self.s.last_item = None
        await self.say("Removed it from your cart. What would you like instead?")

    async def _swap(self, text: str, q: dict) -> None:
        cart = (await self.gw.call("view_cart", {}))["data"]
        if cart["empty"]:
            return await self.say("Your cart is empty, so there's nothing to swap. What would you like to order?")
        old = cart["items"][0]
        rid = cart["restaurant"]["id"]
        menu = (await self.gw.call("get_menu", {"restaurant_id": rid}))["data"]
        milder = q["spice"] == "mild"
        opts = [d for d in menu["dishes"] if d["id"] != old["dish_id"] and d["veg_type"] == old["veg_type"]
                and (not milder or d["spice_level"] < old["spice_level"])]
        if not opts:
            return await self.say(f"This restaurant has no {'milder ' if milder else ''}alternative to {old['name']} that fits your diet. Want me to look elsewhere?")
        new = sorted(opts, key=lambda d: (abs(d["price"] - old["unit_price"]), -d["rating"]))[0]
        await self.gw.call("add_to_cart", {"dish_id": old["dish_id"], "quantity": 0, "mode": "set"})
        res = await self.gw.call("add_to_cart", {"dish_id": new["id"], "quantity": old["qty"], "mode": "set"})
        if not res["ok"]:
            return await self.say(res["error"]["message"])
        await self._represent(f"Swapped **{old['name']}** for **{new['name']}** ({'milder, ' if milder else ''}spice {new['spice_level']}/5).")

    async def _represent(self, lead: str) -> None:
        prev = await self.gw.call("preview_order", {})
        if not prev["ok"]:
            return await self.say(f"{lead} But I couldn't prepare the preview: {prev['error']['message']}")
        p = prev["data"]
        warn = ""
        if p["high_value"]:
            warn = f"\n\n⚠️ {inr(p['total'])} is above {inr(config.HIGH_VALUE_THRESHOLD)}, so I'll ask you to confirm the amount once more."
        elif p["over_budget"]:
            warn = f"\n\n⚠️ Above your budget of {inr(p['budget'])}; I'll ask once more before placing it."
        await self.say(f"{lead}\n\n{_lines(p)}\n\n**Total {inr(p['total'])}** · about **{p['eta_minutes']} min**.{warn}\n\nShall I place this order? Reply **yes** to confirm.")

    async def _confirm(self) -> None:
        res = await self.gw.call("place_order", {})
        if res["ok"]:
            o = res["data"]
            return await self.say(f"🎉 Order placed! **{o['order_id']}** from {o['restaurant']['name']}, {inr(o['total'])}. "
                                  f"Arriving in about **{o['eta_minutes']} min**. I'm tracking it live for you. Ask me anytime for an update.")
        err = res["error"]
        if err["code"] == "SECOND_CONFIRMATION_REQUIRED":
            p = self.s.pending or {}
            why = []
            if p.get("high_value"):
                why.append(f"above {inr(config.HIGH_VALUE_THRESHOLD)}")
            if p.get("over_budget"):
                why.append(f"above your budget of {inr(p.get('budget', 0))}")
            return await self.say(f"Just to be sure: the total is **{inr(p.get('total', 0))}**, which is {' and '.join(why)}. "
                                  "**Please reply yes again to confirm this amount**, or tell me what to change.")
        await self.say(f"I couldn't place the order: {err['message']}")

    async def _track(self) -> None:
        res = await self.gw.call("track_order", {"order_id": self.s.last_order_id} if self.s.last_order_id else {})
        if not res["ok"]:
            return await self.say("You don't have an order yet. Tell me what you're craving!")
        o = res["data"]
        label = o["status"].replace("_", " ").lower()
        extra = f" About {o['eta_remaining_minutes']} min to go." if o.get("eta_remaining_minutes") else ""
        await self.say(f"**{o['order_id']}** is **{label}**.{extra}")

    async def _cancel(self) -> None:
        oid = self.s.last_order_id
        if not oid:
            t = await self.gw.call("track_order", {})
            if not t["ok"]:
                return await self.say("You don't have an active order to cancel.")
            oid = t["data"]["order_id"]
        res = await self.gw.call("cancel_order", {"order_id": oid})
        if res["ok"]:
            return await self.say(f"Cancelled **{oid}**. You haven't been charged.")
        await self.say(f"I couldn't cancel it: {res['error']['message']}")
