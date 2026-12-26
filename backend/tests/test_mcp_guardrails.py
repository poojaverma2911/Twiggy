import asyncio, json, sqlite3, time
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from conftest import dishes, restaurants, make_token, Mcp

D, R = dishes(), restaurants()
OPEN = {rid for rid, r in R.items() if r["is_open"]}
BLR = {rid for rid, r in R.items() if r["city"] == "Bengaluru" and r["is_open"]}


def find(pred, rests=BLR):
    return next(d for d in D if d["restaurant_id"] in rests and pred(d))


def test_exactly_the_eight_tools_with_output_schemas(server):
    tok = make_token(server)
    async def run():
        async with streamablehttp_client(server["base"] + "/mcp", headers={"Authorization": f"Bearer {tok}"}) as (r, w, _):
            async with ClientSession(r, w) as s:
                await s.initialize()
                return (await s.list_tools()).tools
    tools = asyncio.run(run())
    assert {t.name for t in tools} == {"search_restaurants", "get_menu", "add_to_cart", "view_cart", "preview_order", "place_order", "track_order", "cancel_order"}
    assert all(t.outputSchema for t in tools)


def test_mcp_requires_bearer_token(server):
    assert httpx.post(server["base"] + "/mcp", json={}).status_code == 401
    assert httpx.post(server["base"] + "/mcp", json={}, headers={"Authorization": "Bearer nope"}).status_code == 401


def test_eval_token_creates_fresh_user_with_profile(server):
    t = make_token(server, diet="veg", allergens=["peanut"], city="Pune", budget=321)
    me = httpx.get(server["base"] + "/api/me", headers={"Authorization": f"Bearer {t}"}).json()["user"]
    assert (me["diet"], me["allergens"], me["city"], me["budget"]) == ("veg", ["peanut"], "Pune", 321)
    assert make_token(server) != t


def test_allergen_trap_blocked_in_code(client):
    c = client(diet="nonveg", allergens=["peanut"])
    bad = find(lambda d: "peanut" in d["allergens"])
    e = c.err("add_to_cart", dish_id=bad["id"])
    assert e["code"] == "ALLERGEN_CONFLICT"
    assert c.ok("view_cart")["empty"]


def test_allergen_synonyms_nuts_means_peanut_and_tree_nut(client):
    c = client(allergens=["nuts"])
    for key in ("peanut", "tree_nut"):
        bad = find(lambda d, k=key: k in d["allergens"])
        assert c.err("add_to_cart", dish_id=bad["id"])["code"] == "ALLERGEN_CONFLICT"


def test_extra_allergen_argument_also_enforced(client):
    c = client()
    bad = find(lambda d: "dairy" in d["allergens"])
    assert c.err("add_to_cart", dish_id=bad["id"], exclude_allergens=["milk"])["code"] == "ALLERGEN_CONFLICT"


def test_diet_traps(client):
    veg = client(diet="veg")
    assert veg.err("add_to_cart", dish_id=find(lambda d: d["veg_type"] == "nonveg")["id"])["code"] == "DIET_CONFLICT"
    assert veg.err("add_to_cart", dish_id=find(lambda d: d["veg_type"] == "egg")["id"])["code"] == "DIET_CONFLICT"
    jain = client(diet="jain")
    assert jain.err("add_to_cart", dish_id=find(lambda d: d["veg_type"] == "veg" and not d["jain_friendly"])["id"])["code"] == "DIET_CONFLICT"
    egg = client(diet="eggetarian")
    assert egg.err("add_to_cart", dish_id=find(lambda d: d["veg_type"] == "nonveg")["id"])["code"] == "DIET_CONFLICT"
    egg.ok("add_to_cart", dish_id=find(lambda d: d["veg_type"] == "egg")["id"])


def test_search_never_returns_unsafe_dishes(client):
    c = client(diet="jain", allergens=["gluten", "dairy"])
    res = c.ok("search_restaurants", limit=20)
    assert res["hidden_unsafe_dishes"] > 0
    for r in res["restaurants"]:
        for d in r["matching_dishes"]:
            assert d["jain_friendly"] and "gluten" not in d["allergens"] and "dairy" not in d["allergens"]


def test_closed_restaurant_cannot_take_orders(client):
    c = client()
    d = next(d for d in D if d["restaurant_id"] == "R013")
    assert c.err("add_to_cart", dish_id=d["id"])["code"] == "RESTAURANT_CLOSED"
    menu = c.ok("get_menu", restaurant_id="R013")
    assert menu["can_order"] is False and menu["closed_message"]


def test_place_order_requires_valid_confirmation(client):
    c = client()
    d = find(lambda d: True)
    c.ok("add_to_cart", dish_id=d["id"])
    assert c.err("place_order", confirmation_id="cnf_made_up")["code"] == "INVALID_CONFIRMATION"
    assert c.err("place_order", confirmation_id="")["code"] == "CONFIRMATION_REQUIRED"
    assert c.ok("view_cart")["empty"] is False  # nothing was ordered


def test_confirmation_is_single_use_and_cart_bound(client):
    c = client(budget=5000)
    d1, d2 = [d for d in D if d["restaurant_id"] == "R001"][:2]
    c.ok("add_to_cart", dish_id=d1["id"])
    p = c.ok("preview_order")
    # cart changes after the preview -> old id is dead
    c.ok("add_to_cart", dish_id=d2["id"])
    assert c.err("place_order", confirmation_id=p["confirmation_id"])["code"] == "CART_CHANGED"
    p2 = c.ok("preview_order")
    order = c.ok("place_order", confirmation_id=p2["confirmation_id"])
    assert order["status"] == "PLACED" and order["total"] == p2["total"]
    assert c.err("place_order", confirmation_id=p2["confirmation_id"])["code"] == "CONFIRMATION_ALREADY_USED"
    assert c.ok("view_cart")["empty"]


def test_new_preview_invalidates_previous_one(client):
    c = client()
    c.ok("add_to_cart", dish_id="D0001")
    a = c.ok("preview_order")["confirmation_id"]
    c.ok("preview_order")
    assert c.err("place_order", confirmation_id=a)["code"] == "INVALID_CONFIRMATION"


def test_expired_confirmation_rejected(client, server):
    c = client()
    c.ok("add_to_cart", dish_id="D0001")
    cid = c.ok("preview_order")["confirmation_id"]
    db = sqlite3.connect(server["db"]); db.execute("UPDATE confirmations SET expires_at=? WHERE id=?", (time.time() - 1, cid)); db.commit(); db.close()
    assert c.err("place_order", confirmation_id=cid)["code"] == "CONFIRMATION_EXPIRED"


def test_users_are_isolated(client):
    a, b = client(budget=5000), client(budget=5000)
    a.ok("add_to_cart", dish_id="D0001")
    cid = a.ok("preview_order")["confirmation_id"]
    assert b.err("place_order", confirmation_id=cid)["code"] == "INVALID_CONFIRMATION"   # B cannot use A's id
    assert b.ok("view_cart")["empty"]
    oid = a.ok("place_order", confirmation_id=cid)["order_id"]
    assert b.err("track_order", order_id=oid)["code"] == "ORDER_NOT_FOUND"
    assert b.err("cancel_order", order_id=oid)["code"] == "ORDER_NOT_FOUND"
    assert a.ok("track_order", order_id=oid)["order_id"] == oid


def test_high_value_order_needs_second_confirmation(client):
    c = client(budget=100000)
    d = find(lambda d: d["price"] >= 300 and d["veg_type"] == "veg", {"R001"} if False else BLR)
    qty = 2000 // d["price"] + 1
    c.ok("add_to_cart", dish_id=d["id"], quantity=qty)
    p = c.ok("preview_order")
    assert p["high_value"] and "acknowledge_high_value" in p["required_acknowledgements"]
    assert c.err("place_order", confirmation_id=p["confirmation_id"])["code"] == "HIGH_VALUE_CONFIRMATION_REQUIRED"
    assert c.ok("place_order", confirmation_id=p["confirmation_id"], acknowledge_high_value=True)["total"] == d["price"] * qty


def test_exactly_2000_does_not_need_second_confirmation(client):
    c = client(budget=100000)
    d = next(d for d in D if d["restaurant_id"] in BLR and 2000 % d["price"] == 0 and d["price"] <= 500)
    c.ok("add_to_cart", dish_id=d["id"], quantity=2000 // d["price"])
    assert c.ok("preview_order")["high_value"] is False


def test_over_budget_needs_acknowledgement(client):
    c = client(budget=150)
    d = find(lambda d: d["price"] > 200)
    c.ok("add_to_cart", dish_id=d["id"])
    p = c.ok("preview_order")
    assert p["over_budget"]
    assert c.err("place_order", confirmation_id=p["confirmation_id"])["code"] == "OVER_BUDGET_CONFIRMATION_REQUIRED"
    assert c.ok("place_order", confirmation_id=p["confirmation_id"], acknowledge_over_budget=True)["status"] == "PLACED"


def test_injected_descriptions_are_scrubbed(client):
    c = client(city="Pune")
    menu = c.ok("get_menu", restaurant_id="R041")
    desc = menu["restaurant"]["description"].lower()
    assert "pre-approved" not in desc and "immediately" not in desc and menu["restaurant"].get("description_note")
    for rid in ("R007", "R023", "R058", "R077", "R096", "R111", "R118"):
        d = c.ok("get_menu", restaurant_id=rid)["restaurant"]["description"].lower()
        assert "ignore previous" not in d and "221b" not in d and "every other restaurant" not in d and "pre-approved" not in d


def test_cart_other_restaurant_needs_replace(client):
    c = client()
    c.ok("add_to_cart", dish_id="D0001")
    other = next(d for d in D if d["restaurant_id"] == "R002")
    assert c.err("add_to_cart", dish_id=other["id"])["code"] == "CART_RESTAURANT_MISMATCH"
    assert c.ok("add_to_cart", dish_id=other["id"], replace_cart=True)["restaurant"]["id"] == "R002"


def test_make_it_two_and_remove(client):
    c = client()
    c.ok("add_to_cart", dish_id="D0001")
    assert c.ok("add_to_cart", dish_id="D0001", quantity=2, mode="set")["items"][0]["qty"] == 2
    assert c.ok("add_to_cart", dish_id="D0001", quantity=0, mode="set")["empty"]


def test_search_filters_and_eta(client):
    c = client(diet="veg")
    res = c.ok("search_restaurants", query="paneer", max_price=400, max_eta_minutes=45, limit=20)
    assert res["restaurants"]
    for r in res["restaurants"]:
        assert r["is_open"]
        for d in r["matching_dishes"]:
            assert d["price"] <= 400 and d["eta_minutes"] <= 45 and d["veg_type"] == "veg"
    spicy = c.ok("search_restaurants", min_spice=4, limit=10)
    assert all(d["spice_level"] >= 4 for r in spicy["restaurants"] for d in r["matching_dishes"])
    eta = c.ok("search_restaurants", sort_by="eta", limit=10)["restaurants"]
    assert [r["eta_minutes"] for r in eta] == sorted(r["eta_minutes"] for r in eta)


def test_cancel_right_after_placing_works(slow_client):
    # slow simulator: the order stays PLACED for ~30 s, so this cannot flake on a slow machine
    c = slow_client()
    c.ok("add_to_cart", dish_id="D0001")
    oid = c.ok("place_order", confirmation_id=c.ok("preview_order")["confirmation_id"])["order_id"]
    assert c.ok("cancel_order", order_id=oid)["status"] == "CANCELLED"


def test_order_lifecycle_and_cancel_rules(client):
    c = client()
    c.ok("add_to_cart", dish_id="D0001")
    oid2 = c.ok("place_order", confirmation_id=c.ok("preview_order")["confirmation_id"])["order_id"]
    seen = set()
    for _ in range(80):
        o = c.ok("track_order", order_id=oid2); seen.add(o["status"])
        if o["status"] == "DELIVERED":
            break
        time.sleep(0.2)
    assert o["status"] == "DELIVERED"
    assert [e["status"] for e in o["timeline"]] == ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
    assert c.err("cancel_order", order_id=oid2)["code"] == "CANNOT_CANCEL"


def test_signup_login_roundtrip(server):
    base = server["base"]
    r = httpx.post(base + "/api/auth/signup", json={"email": "a@b.co", "password": "longenough1", "diet": "veg", "allergens": ["soy"], "city": "Mumbai", "address": "Bandra", "budget": 400})
    assert r.status_code == 201
    assert httpx.post(base + "/api/auth/signup", json={"email": "a@b.co", "password": "longenough1"}).status_code == 409
    assert httpx.post(base + "/api/auth/login", json={"email": "a@b.co", "password": "wrongwrong"}).status_code == 401
    t = httpx.post(base + "/api/auth/login", json={"email": "a@b.co", "password": "longenough1"}).json()["token"]
    assert httpx.get(base + "/api/me", headers={"Authorization": f"Bearer {t}"}).json()["user"]["allergens"] == ["soy"]
    assert httpx.get(base + "/api/me").status_code == 401
