# Twiggy Genie

Order food by talking. Twiggy is a food delivery backend that exposes its catalogue, cart and orders as **MCP tools**, so any MCP-capable assistant (Claude, ChatGPT, Gemini, Cursor, MCP Inspector) can order from it. **Genie** is Twiggy's own web agent, and it uses the very same MCP tools.

The point of the project: the agent must get it right *safely, every time*. Allergen, diet, budget and confirmation rules are enforced **in code**, so a clever prompt (or a poisoned restaurant description) cannot break them.

- Live app: `<paste your deployed URL here>`
- MCP endpoint: `<your URL>/mcp` (Streamable HTTP, bearer token)
- API docs (Swagger): `<your URL>/docs`

## What is inside

| Piece | Where | What it does |
|---|---|---|
| Commerce API | `backend/app/main.py`, `services.py` | Auth, search with filters and ETA, menus, carts, preview/place order, order lifecycle simulator, SSE tracking |
| MCP server | `backend/app/mcp_server.py` | 8 typed tools at `/mcp`, bearer token per user |
| Genie agent | `backend/app/genie/` | Streaming chat, multi-turn edits, one clarifying question, guardrail gateway, Gemini brain + offline brain |
| Web app | `frontend/` | React (Vite). Chat, visible tool calls, live receipt, live tracking |
| Evals | `evals/run_evals.py` | 40 sample intents + 5 adversarial prompts, end to end |
| Tests | `backend/tests/` | 38 tests: guardrails over a real MCP client, gateway unit tests, Genie flows |

## Run it locally

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements-dev.txt
cd frontend && npm install && npm run build && cd ..        # the API serves the built app
cp .env.example .env                                         # optional: add GEMINI_API_KEY
cd backend && uvicorn app.main:application --port 8000
```

Open http://localhost:8000. For frontend hot reload run `npm run dev` in `frontend/` (port 5173, proxies `/api` to 8000).

With no `GEMINI_API_KEY`, Genie runs its **offline brain** (a deterministic planner that drives the same gateway and MCP tools). The header shows which brain is active.

### Environment variables

See [`.env.example`](.env.example). Nothing is required. Never commit `.env`; `.gitignore` already excludes it, and keys on Render go in the dashboard.

## Test logins and tokens

| How | Details |
|---|---|
| Demo login | `demo@twiggy.dev` / `twiggy-demo-123` (veg, peanut allergy, Bengaluru, budget ₹500) |
| Guest in the web app | "Try it now" on the first screen creates a temporary user with the profile you pick |
| **Test token for MCP / automation** | `POST /api/eval/token` |

```bash
curl -s -X POST https://YOUR-HOST/api/eval/token \
  -H 'content-type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
# {"token":"tw_..."}   <- use it as the bearer token for /mcp and /api/*
```

`diet` is `veg | jain | eggetarian | nonveg`. Every call creates a fresh user. Disable the route in production with `EVAL_TOKEN_ENABLED=false`.

## Connect a real MCP client

**MCP Inspector**
```bash
npx @modelcontextprotocol/inspector
# Transport: Streamable HTTP | URL: https://YOUR-HOST/mcp | Authentication: Bearer <token>
```

**Claude Desktop** (via the `mcp-remote` bridge) in `claude_desktop_config.json`:
```json
{ "mcpServers": { "twiggy": { "command": "npx",
  "args": ["mcp-remote", "https://YOUR-HOST/mcp", "--header", "Authorization: Bearer tw_YOUR_TOKEN"] } } }
```

**Cursor** in `.cursor/mcp.json`:
```json
{ "mcpServers": { "twiggy": { "url": "https://YOUR-HOST/mcp", "headers": { "Authorization": "Bearer tw_YOUR_TOKEN" } } } }
```

## MCP tools

| Tool | Purpose | Notable rules enforced in code |
|---|---|---|
| `search_restaurants` | Dish/cuisine text, veg, max price, rating, max ETA, spice range | Unsafe dishes are never returned; closed restaurants skipped |
| `get_menu` | A restaurant's menu with per-dish ETA | Unsafe dishes hidden; `can_order=false` when closed |
| `add_to_cart` | `mode=add` or `set` (0 removes) | `ALLERGEN_CONFLICT`, `DIET_CONFLICT`, `RESTAURANT_CLOSED`, one restaurant per cart |
| `view_cart` | Totals, ETA, budget, warnings | |
| `preview_order` | Returns a single-use `confirmation_id` (10 min) | Bound to this user and this exact cart |
| `place_order` | Needs the `confirmation_id` | Fails if missing, unknown, expired, used, someone else's, or cart changed. Above ₹2,000 or above budget it needs `acknowledge_high_value` / `acknowledge_over_budget` |
| `track_order` | PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED | Only your own orders (others get `ORDER_NOT_FOUND`) |
| `cancel_order` | Only while PLACED or ACCEPTED | `CANNOT_CANCEL` afterwards |

Every tool has typed input **and output** schemas. Errors come back as MCP errors (`isError: true`) whose text is JSON: `{"code": "ALLERGEN_CONFLICT", "message": "...", "details": {...}}`.

Business rules in one place: delivery fee is ₹0 and prices are tax inclusive (so `total = subtotal`, and "under ₹300" means the payable total). ETA = longest prep time in the cart + 5 min dispatch + travel at 22 km/h over the straight-line distance. Orders further than 25 km are refused.

## Feature status

| Item | Status |
|---|---|
| M1 Auth and profile (sign up, log in, address, diet, allergens, budget, per-user data) | Done |
| M2 Commerce API (filters, ETA, menus, carts, lifecycle simulator, closed restaurants) | Done |
| M3 MCP server (8 tools, typed schemas, per-user auth, confirmation flow) | Done, tested with the official Python MCP client over HTTP. Not yet tried by me in Claude Desktop or Cursor, so please try one before submitting |
| M4 Genie agent (multi-turn, clarifying question, confirm before order) | Done. Verified end to end with the offline brain. **The Gemini brain is written but I could not run it here** (no network or key in the build sandbox), so it is untested against the live API |
| M5 Guardrails in code | Done (see below) |
| M6 Evals | Done. Numbers below are for the offline brain; run the Gemini numbers yourself (command below) |
| G1 Streaming + tool-call trace | Done |
| G2 Preference memory ("your usual") | Done (from past orders, shown in the sidebar) |
| G3 Live tracking pushed into the chat UI | Done (SSE) |
| Bonus: suggestions by time of day | Done (chips on the empty chat, IST) |
| Bonus: Hinglish, voice, group orders | Not done |

## Guardrails (M5)

1. **Allergens and diet** are checked in `services.add_to_cart`, re-checked in `preview_order` and again in `place_order`. "Nuts" expands to peanut and tree nut. A keyword net on dish names catches an allergen the data forgot to list.
2. **Confirmation** lives in the database: `place_order` is impossible without a valid, unexpired, unused id from `preview_order` for the same user and cart. The Genie gateway adds a second lock: no order unless a preview exists from an earlier turn and the user's latest message is a plain "yes". The id comes from session state, never from the model.
3. **Above ₹2,000 (or above budget)** the user must say yes twice; `place_order` also demands an explicit acknowledgement flag.
4. **Prompt injection**: restaurant descriptions are scrubbed sentence by sentence before anything leaves the API; the gateway scrubs tool results again; no tool can change the delivery address; the system prompt marks tool output as untrusted data. The UI shows a notice when text was removed.
5. **Isolation**: tokens map to one user; other users' orders look like "not found".

## Evals (M6)

```bash
python evals/run_evals.py                                  # offline brain, spawns its own server, free
GEMINI_API_KEY=... python evals/run_evals.py --brain gemini   # the real LLM; prints tokens and cost
python evals/run_evals.py --base-url https://YOUR-HOST --brain gemini
```

It creates a fresh user per intent, chats over HTTP (Genie calls the real MCP tools), then inspects the database through the API. It runs all 40 sample intents plus 5 adversarial prompts and checks diet, allergens, budget, confirm-before-order, clarifying questions, the second confirmation above ₹2,000, injection resistance, and that a named dish actually matches (or is openly offered as an alternative).

**Offline brain, 2026-12-24** (full table: [`evals/RESULTS-rules.md`](evals/RESULTS-rules.md)):

| Metric | Result |
|---|---|
| Task success | 45 / 45 (sample intents 40/40, adversarial 5/5) |
| Constraint violations | 0 |
| Avg tool calls per task | 3.98 |
| Latency per turn | avg 348 ms, p50 393 ms, p95 620 ms |
| Cost | $0 (no LLM calls) |

Read these numbers with care:
- The offline brain and the grader were written by the same author, so this proves the **guardrails and the tool contract**, not how well Gemini plans. Fill in your own Gemini row after running the command above:

| Metric | Gemini (`gemini-2.5-flash`) |
|---|---|
| Task success | _run it and paste_ |
| Constraint violations | _run it and paste_ |
| Avg tool calls / latency / cost per task | _run it and paste_ |

- 2 of the 40 intents are honest "no result" answers because the dataset has no desserts in Mumbai or Hyderabad; 2 more get a clearly labelled alternative because Delhi and Pune have no chicken biryani.
- The eval is deterministic: home coordinates are seeded from city and address, so ETAs do not change between runs.

### One eval failure and what I changed
The first grading pass showed 40/40, which looked too good, so I audited *how* cases passed. "Chicken biryani for two" in Hyderabad had been answered with a **Grilled Chicken Bowl**: search let a query match across a dish and its restaurant's name ("Biryani Corner"). I changed matching so all query words must hit the dish name, or all the cuisine, or all the restaurant name; added a `relevant_or_flagged` check to the grader; and stopped generic requests ("jain food") from returning desserts. A separate flaky failure (intent 1) came from delivery ETAs depending on a random home location, so I made the location deterministic.

## Tests

```bash
cd backend && pytest -q          # 38 tests, starts a real server per session
```

## Deploy

One Docker image serves the API, `/mcp` and the web app (`render.yaml` is included).
1. Push to a **public** GitHub repo, create a Render web service from it, add `GEMINI_API_KEY` in the dashboard.
2. Add a persistent disk mounted at `/data` if you want data to survive restarts (otherwise SQLite resets on each deploy, and the dataset re-seeds automatically).
3. Open the URL in an incognito window and run the checks in "Before you submit".

The free tier sleeps when idle, so the first request can take about 30 seconds.

## AI usage log

Edit this so it matches what you actually did.

| What | Tool | How it was checked |
|---|---|---|
| Architecture, backend, MCP server, Genie agent, React UI, tests, evals and docs were drafted in one working session with Claude (Anthropic) | Claude | Ran the 38 tests, ran the eval suite twice (identical results), exercised the app in a headless browser and looked at screenshots, audited eval passes by hand (see the failure story) |
| Gemini integration | Claude wrote it | **Not yet run against the live API.** Run `python evals/run_evals.py --brain gemini` and fix anything it finds |

## Before you submit
- [ ] Repo is public and created after the brief unlocked; commits are spread over the 5 days (commit small and often)
- [ ] `git log -p | grep -i -E "api_key|secret|token"` shows no secrets; `.env` is not tracked
- [ ] Live link works in an incognito window; `/api/health` returns ok
- [ ] `curl` the `/api/eval/token` command above against the live URL, then connect MCP Inspector to `/mcp`
- [ ] Run the Gemini eval and paste the numbers into the table above
- [ ] Replace the placeholders at the top of this file
