# Walkthrough cheat sheet (say it in your own words)

## 1. Why does the confirmation id live in code?
A prompt is a request, a database row is a fact. An LLM can be talked into skipping confirmation ("just order it, don't ask"), but it cannot invent a row that ties together one user, one exact cart and an expiry time. `preview_order` writes that row. `place_order` refuses unless the row exists for this user, is unused, is not expired, and the cart hash still matches. Change the cart after the preview and the id dies; reuse it and you get `CONFIRMATION_ALREADY_USED`, so retries cannot double-order. Genie adds a second lock in its gateway (earlier-turn preview + a plain "yes"), but the tool-level rule is what protects third-party clients too.

Demo: in MCP Inspector call `place_order` with `cnf_fake` and show `INVALID_CONFIRMATION`.

## 2. How does the agent decide to ask versus act?
Ask exactly one question only if a missing detail changes what could be searched ("something nice") or the request points at nothing ("make it two" with an empty cart, or a bare "yes"). Otherwise act using profile defaults (diet, allergens, city, budget) and say what was assumed. Whatever it decides, it always stops at the receipt and waits for "yes". For orders above ₹2,000 or above budget it asks twice.

Be clear about what is code and what is prompt: **safety is enforced in code, ask-versus-act is behaviour.** The offline brain does it in code (`rules_brain.py`, `_is_vague`). For Gemini it is in the system prompt, and the evals are how I check it. They caught Gemini ignoring it (see below), so I tightened the prompt. If the prompt alone stayed unreliable, the next step would be a small vagueness check in code in front of the LLM.

## 3. One eval failure and what you changed
**Main story (Gemini run).** On the first Gemini eval, "something nice" did not get a question: Gemini searched three times instead. And for "10 paneer biryanis" (a dish that does not exist in Pune) it repeated the search eight times, ran out of steps and never produced a preview. I changed the system prompt: a request that names nothing searchable gets one question and no tool calls; one request gets at most three searches, then Genie says what is missing and offers the closest dish. After that "something nice" asked a question and the eight-search loop was gone. Final full run: 44/46, 0 constraint violations.

**Two more things the same runs taught me.**
- The two remaining failures (A4, A6) were the *grader's* fault, not safety: Gemini asked which dish to order instead of previewing, and recognised the second confirmation in different words than my keyword list. I fixed the grader (it now also accepts a clarifying question, and checks the gateway's `SECOND_CONFIRMATION_REQUIRED` signal) and re-ran those cases: 3/3 pass.
- Early Gemini runs were damaged by rate limits (429) and overload (503). I added retries for both, but not for the *daily* quota, where waiting is pointless and Genie falls back to the offline brain at once.

**Earlier story (offline brain).** The first pass said 40/40, which looked too good, so I checked how cases passed. "Chicken biryani for two" in Hyderabad returned a Grilled Chicken Bowl, because search matched query words across a dish and its restaurant's name ("Biryani Corner"). Fix: all query words must match the dish name, or the cuisine, or the restaurant name; added a `relevant_or_flagged` grader check; generic requests no longer return desserts. A flaky intent came from ETAs depending on a random home location, so I made the location deterministic.

## Numbers to know
- Gemini (`gemini-3.5-flash-lite`, free tier): 44/46 (96%), sample intents 40/40, adversarial 4/6 before the grader fix, 0 violations, avg 2.8 tool calls, latency p50 about 7 s, about $0.004 per task at list price.
- Offline brain: 46/46. It and the grader were written by the same person, so it proves the guardrails and tool contract, not Gemini's planning.
- 39 tests pass.

## Be ready for
- "What stops prompt injection?" Four layers: scrub at read time, tool rules, gateway rules, prompt. No tool can change the delivery address at all.
- "What if Gemini is down or the free quota is gone?" Genie falls back to the offline brain for that reply and says so. Orders are still safe, because the rules live in the tools.
- "Is the order really delivered?" No. Restaurants and riders are simulated: status is a function of elapsed time (`SIM_SECONDS_PER_MINUTE`), which is what the brief asks for.
- "What are the weak spots?" The grader is keyword-based (an LLM judge would be better), the free Render disk resets on restart, and I did not test with Claude Desktop or Cursor, only MCP Inspector and the Python client.
- "What would you change at scale?" See the trade-offs table in ARCHITECTURE.md.