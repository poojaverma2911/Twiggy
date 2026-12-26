# Walkthrough cheat sheet (say it in your own words)

## 1. Why does the confirmation id live in code?
A prompt is a request, a database row is a fact. An LLM can be talked into skipping confirmation ("just order it, don't ask"), but it cannot invent a row that ties together one user, one exact cart and an expiry time. `preview_order` writes that row. `place_order` refuses unless the row exists for this user, is unused, is not expired, and the cart hash still matches. Change the cart after the preview and the id dies; reuse it and you get `CONFIRMATION_ALREADY_USED`, so retries cannot double-order. Genie adds a second lock in its gateway (earlier-turn preview + a plain "yes"), but the tool-level rule is what protects third-party clients too.

Demo: in MCP Inspector call `place_order` with `cnf_fake` and show `INVALID_CONFIRMATION`.

## 2. How does the agent decide to ask versus act?
Ask exactly one question only if a missing detail changes what could be searched ("something nice") or the request points at nothing ("make it two" with an empty cart, or a bare "yes"). Otherwise act using profile defaults (diet, allergens, city, budget) and say what was assumed. Whatever it decides, it always stops at the receipt and waits for "yes". For orders above ₹2,000 or above budget it asks twice. Code: `rules_brain.py` (`_is_vague`) and the system prompt in `gemini_brain.py`.

## 3. One eval failure and what you changed
First pass said 40/40, which looked too good, so I checked how cases passed. "Chicken biryani for two" in Hyderabad returned a Grilled Chicken Bowl, because search matched query words across a dish and its restaurant's name ("Biryani Corner"). Fix: all query words must match the dish name, or the cuisine, or the restaurant name; added a `relevant_or_flagged` grader check; generic requests no longer return desserts. Another flaky failure (intent 1) came from ETAs depending on a random home location, so I made the location deterministic and the eval reproducible.

## Be ready for
- "Is the Gemini path tested?" Be honest: run `python evals/run_evals.py --brain gemini` before the walkthrough and know the numbers. The offline brain's 45/45 proves the guardrails and tool contract, not Gemini's planning.
- "What stops prompt injection?" Four layers: scrub at read time, tool rules, gateway rules, prompt. No tool can change the delivery address at all.
- "What would you change at scale?" See the trade-offs table in ARCHITECTURE.md.
