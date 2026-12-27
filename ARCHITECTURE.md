# Architecture

## Overview

One FastAPI process serves three things: the **Commerce API** (`/api/*`), the **MCP server** (`/mcp`) and the **web app** (static files). All three call one **service layer**, so every business and safety rule exists exactly once.

```mermaid
flowchart LR
  subgraph Clients
    A[Claude / ChatGPT / Cursor<br/>MCP Inspector]
    W[Genie web app<br/>React]
  end
  subgraph Twiggy["Twiggy (one FastAPI process)"]
    MCP["/mcp  Streamable HTTP<br/>bearer auth middleware<br/>8 typed tools"]
    API["/api  REST + SSE"]
    G["Genie agent<br/>gateway + brain"]
    S["services.py<br/>search, cart, preview, place,<br/>lifecycle, safety rules"]
    SIM[Order simulator<br/>background loop]
    DB[(SQLite)]
  end
  LLM[Gemini<br/>function calling]
  A -- MCP --> MCP
  W -- chat SSE --> API --> G
  G -- "MCP client (real protocol, user's token)" --> MCP
  G -. optional .-> LLM
  W -- cart, orders, tracking --> API
  MCP --> S
  API --> S
  S --> DB
  SIM --> S
```

Genie is a genuine MCP client of our own server: it connects to `/mcp` with the user's bearer token, exactly like a third-party assistant. There is no private shortcut into the service layer, which means anything Genie can do, a hidden test client can do, and vice versa.

## Data model (SQLite)

```
users(id, email?, password_hash?, name, diet, allergens[json], city, address, lat, lng, budget, is_eval)
tokens(token_hash PK, user_id, kind, expires_at)             -- tokens stored as SHA-256, never in clear
restaurants(id, name, city, cuisine, description, lat, lng, rating, open_hours, is_open, price_band)
dishes(id, restaurant_id, name, veg_type, jain_friendly, spice_level, allergens[json], price, prep_minutes, rating)
carts(user_id PK, restaurant_id)  +  cart_items(user_id, dish_id, qty)      -- one cart per user, one restaurant per cart
confirmations(id PK, user_id, cart_hash, total, high_value, over_budget, budget, snapshot, expires_at, used, order_id)
orders(id PK, user_id, restaurant_id, items[json], subtotal, delivery_fee, total, status, eta_minutes, prep_minutes, address, placed_at, ...)
order_events(order_id, status, at)                           -- the timeline
genie_sessions(user_id PK, state[json])                      -- chat, LLM history, pending preview, session constraints
```

Every cart, order, confirmation and chat session carries `user_id`, and every query in `services.py` filters by it. Asking for another user's order returns `ORDER_NOT_FOUND`, the same answer as for an order that does not exist, so ids cannot be probed.

## The ordering flow and why the confirmation id lives in code

```
add_to_cart ─► view_cart ─► preview_order ──► (user says yes) ──► place_order(confirmation_id)
                                │                                     │
                                └─ creates cnf_… row:                 └─ one transaction (BEGIN IMMEDIATE):
                                   user, cart_hash, total,               exists for THIS user? unused? unexpired?
                                   flags, expires in 10 min              cart_hash still equal? restaurant open?
                                                                         every dish re-checked vs diet/allergens?
                                                                         >₹2000 / over budget => acknowledgement?
                                                                         then insert order, mark id used, clear cart
```

A prompt is a request; a database row is a fact. An LLM can be talked into "skip the confirmation", but it cannot invent a row that binds a user, an exact cart and an expiry time. The cart hash means "yes to *this* cart", so changing the cart after the preview kills the id (`CART_CHANGED`). A new preview deletes older ones. Reusing an id returns `CONFIRMATION_ALREADY_USED`, so a retry can never place a duplicate order.

## Guardrail layers (defence in depth)

| Layer | Where | Stops |
|---|---|---|
| 1. Data hygiene | `safety.sanitize_untrusted` at read time | Injection sentences in restaurant descriptions never leave the API |
| 2. Tool rules | `services.add_to_cart`, `preview_order`, `place_order` | Allergen, diet, closed restaurant, wrong restaurant, expired/used/foreign confirmation |
| 3. Agent gateway | `genie/gateway.py` | No order without an earlier-turn preview **and** a plain yes from the user; confirmation id taken from state, not from the model; second yes for big orders; chat constraints ("no peanuts") merged into every call; tool results scrubbed again |
| 4. Prompt | `gemini_brain.SYSTEM_PROMPT` | Behaviour and tone only. Nothing depends on it |

Layers 2 and 3 are independent: a third-party MCP client skips layer 3 and is still held by layer 2.

## How the agent decides to ask or act

The policy is the same for both brains (written in the Gemini system prompt, implemented in `rules_brain.py`):
- **Ask one question** only when a missing detail changes what could be searched ("something nice") or the request points at nothing ("make it two" with an empty cart, a bare "yes" with nothing pending).
- **Act** when profile defaults can fill the gaps (diet, allergens, city, budget), and say what was assumed.
- **Always stop before `place_order`** and show the receipt. Edits ("make it two", "swap the paneer for something less spicy") change the existing cart with `add_to_cart(mode="set")` and re-preview.

Two brains share one gateway: `GeminiBrain` (LLM function calling over the MCP tool schemas) and `RulesBrain` (deterministic planner). Gemini calls that fail with a temporary error (429 rate limit, 503 overload) are retried up to three times; a *daily* quota error is not retried. If Gemini still fails on the first call of a turn (no key, quota, network) Genie falls back to the rules brain for that reply and says so in the UI. If it fails later in a turn, the user sees a short "couldn't finish, please try again" message; nothing unsafe can happen in that case, because an order is only ever placed after a confirmed preview.

**What is and is not enforced in code.** Safety (allergens, diet, confirmation, big orders, injection) is enforced in code. *Ask versus act* is behaviour: for Gemini it lives in the system prompt and is measured by the evals, not enforced. The evals showed why this matters: for "something nice" Gemini first searched instead of asking, and for a dish missing from the city's data it repeated the search eight times. The prompt now says that a request naming nothing searchable gets one question and no tool calls, and that one request gets at most three searches before Genie says what is missing and offers the closest dish. A hard code-level check (for example a vagueness detector in front of the LLM) is the next step if the prompt alone proves unreliable.

## Order lifecycle simulator

Status is a pure function of elapsed time: `PLACED 0 → ACCEPTED 1 → PREPARING 2 → OUT_FOR_DELIVERY max(3, prep) → DELIVERED eta` (simulated minutes; `SIM_SECONDS_PER_MINUTE` real seconds each). `advance_order` is idempotent and is called lazily on every read (`track_order`, SSE) **and** by a one-second background loop, so state is correct even if the loop is not running and tests do not need sleeps tuned to a scheduler. The web app follows an order over SSE (`/api/orders/{id}/stream`), with polling as fallback.

## Search and ETA

Per dish: `eta = prep_minutes + 5 (dispatch) + ceil(haversine_km / 22 km/h · 60)`. A restaurant's ETA is its fastest matching dish; the cart ETA uses the longest prep time. Dishes match when all query words are in the dish name, or all are the restaurant's cuisine, or all are in the restaurant name. Diet and allergen filtering happens *inside* the search, so unsafe dishes are never ranked, shown or counted as results; the response only reports how many were hidden.

## Trade-offs and what I would change at scale

| Decision | Why | At scale |
|---|---|---|
| SQLite, single process | Zero setup, atomic `BEGIN IMMEDIATE` transactions, enough for the demo | Postgres; row locks on `confirmations`; run the simulator as a worker |
| Opaque random bearer tokens (hashed in DB) instead of JWT | Revocable, one format for REST and MCP, nothing to leak from a token body | Short-lived access tokens + refresh, OAuth 2.1 for MCP per the spec |
| Stateless MCP (`stateless_http`, JSON responses) | Works behind any proxy and with several workers | Add SSE streaming/notifications if tools ever need progress events |
| Straight-line distance for ETA | No map dependency, deterministic for tests | Routing API with live traffic |
| Delivery fee ₹0, prices tax-inclusive | "Under ₹300" is unambiguous for graders and users | Fee and tax lines in the receipt |
| Rule-based brain next to the LLM | Free, reproducible evals and a demo that never breaks | Keep it as the fallback, add an LLM-as-judge eval set for the real model |
| Allergen keyword net on dish names | Safety must survive a bad data row | Maintain from a food-safety taxonomy |
| One in-memory rate limiter, keyed by client IP | Protects signup, login and the token endpoint | Redis-backed, per-token limits. Behind Render's proxy all callers can look like one IP unless `--proxy-headers` is enabled |
| Gemini Flash-Lite on the free tier | Cheap and fast enough (p50 about 7 s per turn, about $0.004 per task at list price) | A stronger model or paid quota; the free tier allows about 500 requests per day, after which Genie uses the offline brain |
| Keyword and state based eval grader | Deterministic, no second LLM to pay for | LLM-as-judge on top of the state checks (it wrongly failed honest Hinglish refusals and clarifying questions until the wording list was widened) |

## Known limitations
- The Gemini brain was evaluated on `gemini-3.5-flash-lite` (free tier): 44/46 on the full run, 0 constraint violations. Replies vary a little between runs, and the full run was done with the earlier grader; the cases it failed (A4, A6) were re-run after the grader fix and passed.
- It has been tried with MCP Inspector and the official Python client, not with Claude Desktop or Cursor.
- On a free Render instance the SQLite file lives on ephemeral disk: users and orders reset on restart (the dataset and the demo user are re-created at start-up). A persistent disk fixes that.
- No payment: orders are "pay on delivery".
- Free text understanding in the offline brain is rule-based (English, light Hinglish confirmations such as "haan" and "kar do"), not a full language model.
- The dataset has no desserts in Mumbai, Hyderabad or Chennai and no chicken biryani in Delhi or Pune; Genie says so or offers a clearly labelled alternative.