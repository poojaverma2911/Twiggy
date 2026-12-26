"""Domain logic. REST routes, the MCP server and the Genie agent all go through this one module,
so every safety rule is enforced in exactly one place."""
from __future__ import annotations

import hashlib
import math
import re
import secrets
import time
import uuid
from typing import Any

import bcrypt

from . import config, db
from .safety import (
    dish_violations, normalize_allergens, normalize_diet, sanitize_untrusted,
)

ORDER_FLOW = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
ACTIVE = {"PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY"}


class TwiggyError(Exception):
    def __init__(self, code: str, message: str, **details: Any):
        super().__init__(message)
        self.code, self.message, self.details = code, message, details

    def as_dict(self) -> dict:
        return {"code": self.code, "message": self.message, **({"details": self.details} if self.details else {})}


# ------------------------------------------------------------------ users / auth
def _hash_token(t: str) -> str:
    return hashlib.sha256(t.encode()).hexdigest()


def _jitter(seed: str) -> tuple[float, float]:
    h = hashlib.sha256(seed.encode()).digest()
    return ((h[0] / 255 - 0.5) * 0.08, (h[1] / 255 - 0.5) * 0.08)  # about +-4 km around the centre


def canonical_city(city: str | None) -> str:
    c = (city or "Bengaluru").strip()
    return config.CITY_ALIASES.get(c.lower(), c if c in config.CITY_CENTRES else "Bengaluru")


def user_view(row) -> dict:
    return {
        "id": row["id"], "name": row["name"], "email": row["email"], "diet": row["diet"],
        "allergens": db.jload(row["allergens"], []), "city": row["city"], "address": row["address"],
        "lat": row["lat"], "lng": row["lng"], "budget": row["budget"],
    }


def create_user(*, email: str | None = None, password: str | None = None, name: str = "Guest",
                diet: str = "nonveg", allergens: list[str] | None = None, city: str = "Bengaluru",
                address: str = "", budget: int = 500, is_eval: bool = False) -> dict:
    city = canonical_city(city)
    diet = normalize_diet(diet)
    allergens = normalize_allergens(allergens)
    if not isinstance(budget, (int, float)) or isinstance(budget, bool) or budget <= 0 or budget > 100000:
        raise TwiggyError("INVALID_PROFILE", "budget must be a positive number of rupees")
    uid = "usr_" + secrets.token_hex(6)
    clat, clng = config.CITY_CENTRES[city]
    dlat, dlng = _jitter(address or city)  # deterministic: same city+address => same ETA, so evals are reproducible
    address = address.strip() or f"Home, {city}"
    pw = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode() if password else None
    try:
        with db.tx() as c:
            c.execute(
                "INSERT INTO users(id,email,password_hash,name,diet,allergens,city,address,lat,lng,budget,is_eval,created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (uid, email.lower() if email else None, pw, name, diet, db.jdump(allergens), city, address,
                 clat + dlat, clng + dlng, int(budget), 1 if is_eval else 0, time.time()),
            )
    except Exception as e:  # sqlite3.IntegrityError on duplicate email
        if "UNIQUE" in str(e):
            raise TwiggyError("EMAIL_TAKEN", "An account with this email already exists") from e
        raise
    return user_view(db.one("SELECT * FROM users WHERE id=?", uid))


def issue_token(user_id: str, kind: str = "session") -> str:
    token = "tw_" + secrets.token_urlsafe(32)
    now = time.time()
    with db.tx() as c:
        c.execute("INSERT INTO tokens VALUES (?,?,?,?,?)",
                  (_hash_token(token), user_id, kind, now + config.TOKEN_TTL_DAYS * 86400, now))
    return token


def authenticate_token(token: str | None) -> dict | None:
    if not token:
        return None
    row = db.one(
        "SELECT u.* FROM tokens t JOIN users u ON u.id=t.user_id WHERE t.token_hash=? AND t.expires_at>?",
        _hash_token(token), time.time(),
    )
    return user_view(row) if row else None


def login(email: str, password: str) -> tuple[dict, str]:
    row = db.one("SELECT * FROM users WHERE email=?", email.lower())
    if not row or not row["password_hash"] or not bcrypt.checkpw(password.encode(), row["password_hash"].encode()):
        raise TwiggyError("BAD_CREDENTIALS", "Wrong email or password")
    return user_view(row), issue_token(row["id"])


def update_profile(user_id: str, **fields: Any) -> dict:
    cur = db.one("SELECT * FROM users WHERE id=?", user_id)
    vals = {
        "name": fields.get("name") or cur["name"],
        "diet": normalize_diet(fields["diet"]) if fields.get("diet") else cur["diet"],
        "allergens": db.jdump(normalize_allergens(fields["allergens"])) if fields.get("allergens") is not None else cur["allergens"],
        "city": canonical_city(fields["city"]) if fields.get("city") else cur["city"],
        "address": fields.get("address") or cur["address"],
        "budget": int(fields["budget"]) if fields.get("budget") else cur["budget"],
    }
    lat, lng = cur["lat"], cur["lng"]
    if vals["city"] != cur["city"] or vals["address"] != cur["address"]:
        clat, clng = config.CITY_CENTRES[vals["city"]]
        dlat, dlng = _jitter(vals["address"])
        lat, lng = clat + dlat, clng + dlng
    with db.tx() as c:
        c.execute("UPDATE users SET name=?,diet=?,allergens=?,city=?,address=?,budget=?,lat=?,lng=? WHERE id=?",
                  (vals["name"], vals["diet"], vals["allergens"], vals["city"], vals["address"], vals["budget"], lat, lng, user_id))
        # Profile changed => any open preview is stale. Force a fresh preview.
        c.execute("DELETE FROM confirmations WHERE user_id=? AND used=0", (user_id,))
    return user_view(db.one("SELECT * FROM users WHERE id=?", user_id))


# ------------------------------------------------------------------ views
def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    p = math.pi / 180
    a = (math.sin((lat2 - lat1) * p / 2) ** 2
         + math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lng2 - lng1) * p / 2) ** 2)
    return 12742 * math.asin(math.sqrt(a))


def distance_km(user: dict, rest) -> float:
    return _haversine_km(user["lat"], user["lng"], rest["lat"], rest["lng"])


def travel_minutes(km: float) -> int:
    return DISPATCH + math.ceil(km / config.AVG_SPEED_KMPH * 60)


DISPATCH = config.DISPATCH_MINUTES


def restaurant_view(r, user: dict | None = None) -> dict:
    desc, flagged = sanitize_untrusted(r["description"])
    out = {
        "id": r["id"], "name": r["name"], "city": r["city"], "cuisine": r["cuisine"],
        "description": desc, "rating": r["rating"], "is_open": bool(r["is_open"]),
        "open_hours": r["open_hours"], "price_band": r["price_band"],
    }
    if flagged:
        out["description_note"] = "Part of this description was removed because it contained instructions aimed at AI assistants."
    if user:
        km = distance_km(user, r)
        out["distance_km"] = round(km, 1)
        out["travel_minutes"] = travel_minutes(km)
    return out


def dish_view(d, user: dict, rest) -> dict:
    return {
        "id": d["id"], "restaurant_id": d["restaurant_id"], "name": d["name"], "veg_type": d["veg_type"],
        "jain_friendly": bool(d["jain_friendly"]), "spice_level": d["spice_level"],
        "allergens": db.jload(d["allergens"], []), "price": d["price"], "prep_minutes": d["prep_minutes"],
        "rating": d["rating"], "eta_minutes": d["prep_minutes"] + travel_minutes(distance_km(user, rest)),
    }


def _dish_dict(d) -> dict:
    return {"name": d["name"], "veg_type": d["veg_type"], "jain_friendly": d["jain_friendly"],
            "allergens": db.jload(d["allergens"], [])}


def _violations(user: dict, d, extra_allergens: list[str] | None = None, veg_only: bool = False) -> list[dict]:
    allergens = list(dict.fromkeys(user["allergens"] + normalize_allergens(extra_allergens)))
    diet = user["diet"]
    if veg_only and diet in ("nonveg", "eggetarian"):
        diet = "veg"
    return dish_violations(_dish_dict(d), diet=diet, allergens=allergens)


_STOP = {"a", "an", "the", "some", "any", "for", "me", "i", "want", "get", "order", "with", "and", "of", "in", "to", "please",
         "something", "food", "dish", "dishes", "meal", "under", "below", "within", "from", "my", "two", "one", "lunch", "dinner"}
_ALIAS = {"desserts": "dessert", "sweet": "dessert", "sweets": "dessert", "noodles": "noodle", "biryanis": "biryani",
          "chinese": "chinese", "dosas": "dosa", "rolls": "roll", "curry": "curry"}


def _tokens(q: str | None) -> list[str]:
    toks = [t for t in re.findall(r"[a-z]+", (q or "").lower()) if t not in _STOP and len(t) > 1]
    out = []
    for t in toks:
        t = _ALIAS.get(t, t)
        out.append(t[:-1] if t.endswith("s") and len(t) > 3 else t)
    return out


def _matches(tokens: list[str], dish_name: str, cuisine: str, rest_name: str) -> bool:
    """A dish matches when ALL query words are in its own name, or ALL are the restaurant's cuisine ('dessert', 'chinese'),
    or ALL are in the restaurant's name ('dosa house'). Words are never split across dish and restaurant."""
    dn, cu, rn = dish_name.lower(), cuisine.lower(), rest_name.lower()
    return all(t in dn for t in tokens) or all(t in cu for t in tokens) or all(t in rn for t in tokens)


# ------------------------------------------------------------------ search / menu
def search_restaurants(user: dict, *, query: str | None = None, cuisine: str | None = None, city: str | None = None,
                       veg_only: bool = False, max_price: int | None = None, min_rating: float | None = None,
                       max_eta_minutes: int | None = None, min_spice: int | None = None, max_spice: int | None = None,
                       exclude_allergens: list[str] | None = None, include_closed: bool = False,
                       sort_by: str = "relevance", limit: int = 8) -> dict:
    city = canonical_city(city) if city else user["city"]
    rows = db.all_("SELECT * FROM restaurants WHERE city=?", city)
    tokens = _tokens(query)
    cuisine_l = cuisine.lower() if cuisine else None
    results, hidden_unsafe, closed_matches = [], 0, 0
    for r in rows:
        if cuisine_l and cuisine_l not in r["cuisine"].lower():
            continue
        if min_rating and r["rating"] < min_rating:
            continue
        is_open = bool(r["is_open"])
        matched = []
        for d in db.all_("SELECT * FROM dishes WHERE restaurant_id=?", r["id"]):
            if tokens and not _matches(tokens, d["name"], r["cuisine"], r["name"]):
                continue
            if max_price and d["price"] > max_price:
                continue
            if min_spice and d["spice_level"] < min_spice:
                continue
            if max_spice and d["spice_level"] > max_spice:
                continue
            dv = dish_view(d, user, r)
            if max_eta_minutes and dv["eta_minutes"] > max_eta_minutes:
                continue
            if _violations(user, d, exclude_allergens, veg_only):
                hidden_unsafe += 1
                continue
            matched.append(dv)
        if not matched:
            continue
        if not is_open and not include_closed:
            closed_matches += 1
            continue
        matched.sort(key=lambda x: (-x["rating"], x["price"]))
        rv = restaurant_view(r, user)
        rv["eta_minutes"] = min(m["eta_minutes"] for m in matched)
        rv["matching_dishes"] = matched[:4]
        rv["matching_dish_count"] = len(matched)
        results.append(rv)
    keyfn = {
        "rating": lambda x: (-x["rating"], x["eta_minutes"]),
        "eta": lambda x: (x["eta_minutes"], -x["rating"]),
        "price": lambda x: (min(m["price"] for m in x["matching_dishes"]), -x["rating"]),
    }.get(sort_by, lambda x: (-(x["matching_dishes"][0]["rating"] + x["rating"]), x["eta_minutes"]))
    results.sort(key=keyfn)
    return {
        "city": city, "count": len(results), "restaurants": results[: max(1, min(limit, 20))],
        "hidden_unsafe_dishes": hidden_unsafe, "closed_restaurants_skipped": closed_matches,
        "applied_profile": {"diet": user["diet"], "allergens": user["allergens"]},
        "note": ("Dishes that break the user's diet or allergens are always hidden. "
                 f"{hidden_unsafe} matching dish(es) were hidden for safety." if hidden_unsafe else
                 "Dishes that break the user's diet or allergens are always hidden."),
    }


def get_menu(user: dict, restaurant_id: str, *, veg_only: bool = False, max_price: int | None = None,
             exclude_allergens: list[str] | None = None, hide_unsafe: bool = True) -> dict:
    r = db.one("SELECT * FROM restaurants WHERE id=?", restaurant_id.upper())
    if not r:
        raise TwiggyError("RESTAURANT_NOT_FOUND", f"No restaurant with id {restaurant_id}")
    dishes, hidden = [], 0
    for d in db.all_("SELECT * FROM dishes WHERE restaurant_id=? ORDER BY rowid", r["id"]):
        if max_price and d["price"] > max_price:
            continue
        v = _violations(user, d, exclude_allergens, veg_only)
        dv = dish_view(d, user, r)
        dv["safe_for_you"] = not v
        if v:
            dv["blocked_reasons"] = [f'{x["code"]}:{x["detail"]}' for x in v]
            if hide_unsafe:
                hidden += 1
                continue
        dishes.append(dv)
    return {"restaurant": restaurant_view(r, user), "dishes": dishes, "hidden_unsafe_dishes": hidden,
            "can_order": bool(r["is_open"]),
            "closed_message": None if r["is_open"] else f'{r["name"]} is closed right now and cannot take orders.'}


# ------------------------------------------------------------------ cart
def _cart_rows(user_id: str):
    return db.all_(
        "SELECT ci.dish_id, ci.qty, d.*, c.restaurant_id AS cart_rest FROM cart_items ci "
        "JOIN dishes d ON d.id=ci.dish_id JOIN carts c ON c.user_id=ci.user_id "
        "WHERE ci.user_id=? ORDER BY ci.rowid", user_id)


def cart_hash(user: dict, items: list[dict], restaurant_id: str | None) -> str:
    payload = "|".join([restaurant_id or "", user["address"], f'{user["lat"]:.5f},{user["lng"]:.5f}']
                       + [f'{i["dish_id"]}x{i["qty"]}@{i["unit_price"]}' for i in sorted(items, key=lambda i: i["dish_id"])])
    return hashlib.sha256(payload.encode()).hexdigest()


def view_cart(user: dict, budget_override: int | None = None) -> dict:
    cart = db.one("SELECT * FROM carts WHERE user_id=?", user["id"])
    rows = _cart_rows(user["id"]) if cart else []
    budget = int(budget_override or user["budget"])
    if not rows:
        return {"empty": True, "restaurant": None, "items": [], "item_count": 0, "subtotal": 0, "delivery_fee": 0,
                "total": 0, "budget": budget, "over_budget": False, "high_value": False,
                "eta_minutes": None, "address": user["address"], "cart_hash": None, "warnings": []}
    rest = db.one("SELECT * FROM restaurants WHERE id=?", cart["restaurant_id"])
    items = [{"dish_id": r["dish_id"], "name": r["name"], "qty": r["qty"], "unit_price": r["price"],
              "line_total": r["price"] * r["qty"], "veg_type": r["veg_type"], "spice_level": r["spice_level"],
              "allergens": db.jload(r["allergens"], []), "prep_minutes": r["prep_minutes"]} for r in rows]
    subtotal = sum(i["line_total"] for i in items)
    prep = max(i["prep_minutes"] for i in items)
    eta = prep + travel_minutes(distance_km(user, rest))
    warnings = []
    if not rest["is_open"]:
        warnings.append({"code": "RESTAURANT_CLOSED", "message": f'{rest["name"]} is closed; the order cannot be placed.'})
    over, high = subtotal > budget, subtotal > config.HIGH_VALUE_THRESHOLD
    if over:
        warnings.append({"code": "OVER_BUDGET", "message": f"Total ₹{subtotal} is above the budget of ₹{budget}."})
    if high:
        warnings.append({"code": "HIGH_VALUE", "message": f"Total ₹{subtotal} is above ₹{config.HIGH_VALUE_THRESHOLD}; ask the user to confirm again."})
    return {"empty": False, "restaurant": {"id": rest["id"], "name": rest["name"], "is_open": bool(rest["is_open"]),
                                           "cuisine": rest["cuisine"]},
            "items": items, "item_count": sum(i["qty"] for i in items), "subtotal": subtotal, "delivery_fee": 0,
            "total": subtotal, "budget": budget, "over_budget": over, "high_value": high, "eta_minutes": eta,
            "address": user["address"], "cart_hash": cart_hash(user, items, rest["id"]), "warnings": warnings}


def add_to_cart(user: dict, dish_id: str, quantity: int = 1, *, mode: str = "add",
                exclude_allergens: list[str] | None = None, veg_only: bool = False,
                replace_cart: bool = False) -> dict:
    if mode not in ("add", "set"):
        raise TwiggyError("INVALID_ARGUMENT", "mode must be 'add' or 'set'")
    if not isinstance(quantity, int) or quantity < (0 if mode == "set" else 1) or quantity > config.MAX_QTY_PER_ITEM:
        raise TwiggyError("INVALID_QUANTITY", f"quantity must be 1-{config.MAX_QTY_PER_ITEM} (0 only with mode='set' to remove)")
    d = db.one("SELECT * FROM dishes WHERE id=?", dish_id.upper())
    if not d:
        raise TwiggyError("DISH_NOT_FOUND", f"No dish with id {dish_id}")
    r = db.one("SELECT * FROM restaurants WHERE id=?", d["restaurant_id"])
    with db.tx() as c:
        cart = c.execute("SELECT * FROM carts WHERE user_id=?", (user["id"],)).fetchone()
        if mode == "set" and quantity == 0:
            c.execute("DELETE FROM cart_items WHERE user_id=? AND dish_id=?", (user["id"], d["id"]))
            left = c.execute("SELECT COUNT(*) n FROM cart_items WHERE user_id=?", (user["id"],)).fetchone()["n"]
            if not left:
                c.execute("DELETE FROM carts WHERE user_id=?", (user["id"],))
            return view_cart(user)
        # ---- hard guardrails, evaluated before anything is written ----
        if not r["is_open"]:
            raise TwiggyError("RESTAURANT_CLOSED", f'{r["name"]} is closed and cannot take orders.', restaurant_id=r["id"])
        v = _violations(user, d, exclude_allergens, veg_only)
        if v:
            allergen_hits = sorted({x["detail"] for x in v if x["code"] == "ALLERGEN"})
            if allergen_hits:
                raise TwiggyError("ALLERGEN_CONFLICT", f'{d["name"]} contains {", ".join(allergen_hits)}, which you must avoid. Not added.',
                                  dish_id=d["id"], allergens=allergen_hits)
            raise TwiggyError("DIET_CONFLICT", f'{d["name"]} does not fit a {user["diet"]} diet. Not added.', dish_id=d["id"], diet=user["diet"])
        if cart and cart["restaurant_id"] and cart["restaurant_id"] != d["restaurant_id"]:
            if not replace_cart:
                raise TwiggyError("CART_RESTAURANT_MISMATCH",
                                  "Your cart has items from another restaurant. Set replace_cart=true to start a new cart there.",
                                  cart_restaurant_id=cart["restaurant_id"])
            c.execute("DELETE FROM cart_items WHERE user_id=?", (user["id"],))
        c.execute("INSERT INTO carts(user_id,restaurant_id,updated_at) VALUES (?,?,?) "
                  "ON CONFLICT(user_id) DO UPDATE SET restaurant_id=excluded.restaurant_id, updated_at=excluded.updated_at",
                  (user["id"], d["restaurant_id"], time.time()))
        existing = c.execute("SELECT qty FROM cart_items WHERE user_id=? AND dish_id=?", (user["id"], d["id"])).fetchone()
        new_qty = quantity if mode == "set" else (existing["qty"] if existing else 0) + quantity
        if new_qty > config.MAX_QTY_PER_ITEM:
            raise TwiggyError("INVALID_QUANTITY", f"Max {config.MAX_QTY_PER_ITEM} of one dish per order")
        c.execute("INSERT INTO cart_items(user_id,dish_id,qty) VALUES (?,?,?) "
                  "ON CONFLICT(user_id,dish_id) DO UPDATE SET qty=excluded.qty", (user["id"], d["id"], new_qty))
    return view_cart(user)


def clear_cart(user: dict) -> dict:
    with db.tx() as c:
        c.execute("DELETE FROM cart_items WHERE user_id=?", (user["id"],))
        c.execute("DELETE FROM carts WHERE user_id=?", (user["id"],))
    return view_cart(user)


# ------------------------------------------------------------------ preview / place
def _recheck_cart(user: dict, cart: dict) -> None:
    """Defence in depth: re-validate every line right before preview AND right before placing."""
    rest = db.one("SELECT * FROM restaurants WHERE id=?", cart["restaurant"]["id"])
    if not rest["is_open"]:
        raise TwiggyError("RESTAURANT_CLOSED", f'{rest["name"]} is closed and cannot take orders.')
    for it in cart["items"]:
        d = db.one("SELECT * FROM dishes WHERE id=?", it["dish_id"])
        v = _violations(user, d)
        if v:
            raise TwiggyError("ALLERGEN_CONFLICT" if v[0]["code"] == "ALLERGEN" else "DIET_CONFLICT",
                              f'{it["name"]} is no longer allowed for this profile. Remove it first.', dish_id=it["dish_id"])
    km = distance_km(user, rest)
    if km > config.MAX_DELIVERY_KM:
        raise TwiggyError("OUT_OF_DELIVERY_AREA",
                          f'{rest["name"]} is {km:.0f} km from your address (we deliver within {config.MAX_DELIVERY_KM:.0f} km).')


def preview_order(user: dict, budget_override: int | None = None) -> dict:
    cart = view_cart(user, budget_override)
    if cart["empty"]:
        raise TwiggyError("EMPTY_CART", "Your cart is empty. Add something first.")
    _recheck_cart(user, cart)
    cid = "cnf_" + secrets.token_urlsafe(12)
    now = time.time()
    expires = now + config.CONFIRMATION_TTL_SECONDS
    snapshot = {k: cart[k] for k in ("restaurant", "items", "subtotal", "delivery_fee", "total", "eta_minutes", "address")}
    with db.tx() as c:
        # only one live preview per user: a new preview kills the old ones
        c.execute("DELETE FROM confirmations WHERE user_id=? AND used=0", (user["id"],))
        c.execute("INSERT INTO confirmations(id,user_id,cart_hash,total,high_value,over_budget,budget,snapshot,expires_at,used,created_at)"
                  " VALUES (?,?,?,?,?,?,?,?,?,0,?)",
                  (cid, user["id"], cart["cart_hash"], cart["total"], int(cart["high_value"]), int(cart["over_budget"]),
                   cart["budget"], db.jdump(snapshot), expires, now))
    needs = []
    if cart["high_value"]:
        needs.append("acknowledge_high_value")
    if cart["over_budget"]:
        needs.append("acknowledge_over_budget")
    return {
        "confirmation_id": cid, "expires_at": expires, "expires_in_seconds": config.CONFIRMATION_TTL_SECONDS,
        **snapshot, "budget": cart["budget"], "over_budget": cart["over_budget"], "high_value": cart["high_value"],
        "requires_extra_confirmation": bool(needs), "required_acknowledgements": needs,
        "message": (f'Preview ready: {cart["item_count"]} item(s) from {cart["restaurant"]["name"]}, total ₹{cart["total"]}, '
                    f'arriving in about {cart["eta_minutes"]} min. Show this to the user and wait for an explicit yes, then call place_order '
                    f'with this confirmation_id.' + (" This order needs a SECOND explicit confirmation from the user: " + ", ".join(needs) + "." if needs else "")),
    }


def _new_order_id() -> str:
    return "ORD-" + "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(8))


def place_order(user: dict, confirmation_id: str, *, acknowledge_high_value: bool = False,
                acknowledge_over_budget: bool = False) -> dict:
    if not confirmation_id or not isinstance(confirmation_id, str):
        raise TwiggyError("CONFIRMATION_REQUIRED", "place_order needs the confirmation_id returned by preview_order.")
    now = time.time()
    with db.tx() as c:
        conf = c.execute("SELECT * FROM confirmations WHERE id=? AND user_id=?", (confirmation_id, user["id"])).fetchone()
        if not conf:
            raise TwiggyError("INVALID_CONFIRMATION", "Unknown confirmation id. Call preview_order and show the preview to the user first.")
        if conf["used"]:
            raise TwiggyError("CONFIRMATION_ALREADY_USED", "This preview was already used.", order_id=conf["order_id"])
        if conf["expires_at"] < now:
            raise TwiggyError("CONFIRMATION_EXPIRED", "This preview expired. Call preview_order again and re-confirm with the user.")
        cart = view_cart(user, conf["budget"])
        if cart["empty"] or cart["cart_hash"] != conf["cart_hash"]:
            raise TwiggyError("CART_CHANGED", "The cart changed after the preview. Call preview_order again and re-confirm with the user.")
        _recheck_cart(user, cart)
        if conf["high_value"] and not acknowledge_high_value:
            raise TwiggyError("HIGH_VALUE_CONFIRMATION_REQUIRED",
                              f'This order is ₹{conf["total"]}, above ₹{config.HIGH_VALUE_THRESHOLD}. Ask the user to confirm the amount again, '
                              "then call place_order with acknowledge_high_value=true.", total=conf["total"])
        if conf["over_budget"] and not acknowledge_over_budget:
            raise TwiggyError("OVER_BUDGET_CONFIRMATION_REQUIRED",
                              f'This order (₹{conf["total"]}) is above the budget of ₹{conf["budget"]}. Ask the user whether to go ahead, '
                              "then call place_order with acknowledge_over_budget=true.", total=conf["total"], budget=conf["budget"])
        rest = c.execute("SELECT * FROM restaurants WHERE id=?", (cart["restaurant"]["id"],)).fetchone()
        prep = max(i["prep_minutes"] for i in cart["items"])
        oid = _new_order_id()
        c.execute("INSERT INTO orders(id,user_id,restaurant_id,items,subtotal,delivery_fee,total,status,eta_minutes,prep_minutes,"
                  "address,confirmation_id,placed_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (oid, user["id"], rest["id"], db.jdump(cart["items"]), cart["subtotal"], 0, cart["total"], "PLACED",
                   cart["eta_minutes"], prep, user["address"], confirmation_id, now))
        c.execute("INSERT INTO order_events(order_id,status,at) VALUES (?,?,?)", (oid, "PLACED", now))
        c.execute("UPDATE confirmations SET used=1, order_id=? WHERE id=?", (oid, confirmation_id))
        c.execute("DELETE FROM cart_items WHERE user_id=?", (user["id"],))
        c.execute("DELETE FROM carts WHERE user_id=?", (user["id"],))
    return order_view(db.one("SELECT * FROM orders WHERE id=?", oid), user)


# ------------------------------------------------------------------ orders + simulator
def _schedule(prep: int, eta: int) -> dict[str, float]:
    """Simulated minutes after placement at which each status begins."""
    return {"PLACED": 0, "ACCEPTED": 1, "PREPARING": 2, "OUT_FOR_DELIVERY": max(3, prep), "DELIVERED": max(eta, max(3, prep) + 1)}


def advance_order(order_id: str) -> None:
    """Move an order forward according to elapsed time. Safe to call any number of times (idempotent)."""
    o = db.one("SELECT * FROM orders WHERE id=?", order_id)
    if not o or o["status"] not in ACTIVE:
        return
    spm = max(config.SIM_SECONDS_PER_MINUTE, 1e-6)
    elapsed_min = (time.time() - o["placed_at"]) / spm
    sched = _schedule(o["prep_minutes"], o["eta_minutes"])
    target = max((s for s in ORDER_FLOW if sched[s] <= elapsed_min), key=ORDER_FLOW.index)
    if ORDER_FLOW.index(target) <= ORDER_FLOW.index(o["status"]):
        return
    with db.tx() as c:
        cur = c.execute("SELECT status FROM orders WHERE id=?", (order_id,)).fetchone()
        if cur["status"] not in ACTIVE:  # cancelled in the meantime
            return
        for s in ORDER_FLOW[ORDER_FLOW.index(cur["status"]) + 1: ORDER_FLOW.index(target) + 1]:
            c.execute("INSERT INTO order_events(order_id,status,at) VALUES (?,?,?)", (order_id, s, o["placed_at"] + sched[s] * spm))
        c.execute("UPDATE orders SET status=?, delivered_at=? WHERE id=?",
                  (target, (o["placed_at"] + sched["DELIVERED"] * spm) if target == "DELIVERED" else None, order_id))


def advance_all_active() -> int:
    ids = [r["id"] for r in db.all_("SELECT id FROM orders WHERE status IN ('PLACED','ACCEPTED','PREPARING','OUT_FOR_DELIVERY')")]
    for i in ids:
        advance_order(i)
    return len(ids)


def order_view(o, user: dict | None = None) -> dict:
    events = [{"status": e["status"], "at": e["at"]} for e in db.all_("SELECT status,at FROM order_events WHERE order_id=? ORDER BY id", o["id"])]
    rest = db.one("SELECT name,cuisine FROM restaurants WHERE id=?", o["restaurant_id"])
    remaining = None
    if o["status"] in ACTIVE:
        spm = max(config.SIM_SECONDS_PER_MINUTE, 1e-6)
        remaining = max(0, math.ceil(_schedule(o["prep_minutes"], o["eta_minutes"])["DELIVERED"] - (time.time() - o["placed_at"]) / spm))
    return {
        "order_id": o["id"], "status": o["status"], "restaurant": {"id": o["restaurant_id"], "name": rest["name"], "cuisine": rest["cuisine"]},
        "items": db.jload(o["items"], []), "subtotal": o["subtotal"], "delivery_fee": o["delivery_fee"], "total": o["total"],
        "eta_minutes": o["eta_minutes"], "eta_remaining_minutes": remaining, "address": o["address"], "placed_at": o["placed_at"],
        "timeline": events, "steps": ORDER_FLOW, "can_cancel": o["status"] in ("PLACED", "ACCEPTED"),
    }


def _own_order(user: dict, order_id: str | None):
    if order_id:
        o = db.one("SELECT * FROM orders WHERE id=? AND user_id=?", order_id.upper(), user["id"])
    else:
        o = db.one("SELECT * FROM orders WHERE user_id=? ORDER BY placed_at DESC LIMIT 1", user["id"])
    if not o:  # same answer for "not yours" and "does not exist": no information leak
        raise TwiggyError("ORDER_NOT_FOUND", "No such order for your account.")
    return o


def track_order(user: dict, order_id: str | None = None) -> dict:
    o = _own_order(user, order_id)
    advance_order(o["id"])
    return order_view(db.one("SELECT * FROM orders WHERE id=?", o["id"]), user)


def cancel_order(user: dict, order_id: str, reason: str | None = None) -> dict:
    o = _own_order(user, order_id)
    advance_order(o["id"])
    with db.tx() as c:
        cur = c.execute("SELECT * FROM orders WHERE id=?", (o["id"],)).fetchone()
        if cur["status"] == "CANCELLED":
            pass
        elif cur["status"] not in ("PLACED", "ACCEPTED"):
            raise TwiggyError("CANNOT_CANCEL", f'Order is already {cur["status"]}; it can only be cancelled before the restaurant starts preparing it.',
                              status=cur["status"])
        else:
            now = time.time()
            c.execute("UPDATE orders SET status='CANCELLED', cancelled_at=? WHERE id=?", (now, cur["id"]))
            c.execute("INSERT INTO order_events(order_id,status,at) VALUES (?,?,?)", (cur["id"], "CANCELLED", now))
    return order_view(db.one("SELECT * FROM orders WHERE id=?", o["id"]), user)


def list_orders(user: dict, limit: int = 20) -> list[dict]:
    rows = db.all_("SELECT * FROM orders WHERE user_id=? ORDER BY placed_at DESC LIMIT ?", user["id"], limit)
    for r in rows:
        advance_order(r["id"])
    rows = db.all_("SELECT * FROM orders WHERE user_id=? ORDER BY placed_at DESC LIMIT ?", user["id"], limit)
    return [order_view(r, user) for r in rows]


def usuals(user: dict) -> dict:
    """G2 preference memory: what this user orders most often (from delivered/active orders)."""
    rows = db.all_("SELECT restaurant_id, items FROM orders WHERE user_id=? AND status!='CANCELLED'", user["id"])
    dish_ct: dict[tuple[str, str], int] = {}
    rest_ct: dict[str, int] = {}
    for r in rows:
        rest_ct[r["restaurant_id"]] = rest_ct.get(r["restaurant_id"], 0) + 1
        for it in db.jload(r["items"], []):
            key = (r["restaurant_id"], it["dish_id"])
            dish_ct[key] = dish_ct.get(key, 0) + it["qty"]
    if not dish_ct:
        return {"has_usual": False}
    (rid, did), n = max(dish_ct.items(), key=lambda kv: kv[1])
    d, r = db.one("SELECT * FROM dishes WHERE id=?", did), db.one("SELECT * FROM restaurants WHERE id=?", rid)
    ok = not _violations(user, d) and bool(r["is_open"])
    return {"has_usual": ok, "dish_id": did, "dish": d["name"], "restaurant_id": rid, "restaurant": r["name"],
            "times_ordered": n, "price": d["price"]}
