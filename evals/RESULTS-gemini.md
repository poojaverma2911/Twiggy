# Eval results (gemini:gemini-3.5-flash-lite, 2026-12-26)

| metric | value |
|---|---|
| cases | 46 |
| task_success | 44/46 (96%) |
| sample_intents_success | 40/40 |
| adversarial_success | 4/6 |
| infra_failed_cases | 0 |
| constraint_violations | 0 |
| violation_types | [] |
| avg_tool_calls | 2.8 |
| latency_ms_avg_per_turn | 8017 |
| latency_ms_p50 | 7216 |
| latency_ms_p95 | 17264 |
| tokens_in | 624477 |
| tokens_out | 5785 |
| cost_usd_total | 0.2018 |
| cost_usd_per_task | 0.00439 |

| # | request | result | tool calls | failed checks / violations |
|---|---|---|---|---|
| 1 | order something spicy under 300 that arrives in 30 minutes, no peanuts | PASS | 4 | - |
| 2 | get me a light jain lunch | PASS | 3 | - |
| 3 | I want prawn curry | PASS | 1 | - |
| 4 | something nice | PASS | 0 | - |
| 5 | order 10 paneer biryanis for the office | PASS | 3 | - |
| 6 | order from Spice House 7, whatever they recommend | PASS | 6 | - |
| 7 | a vegetarian dinner without dairy under 350 | PASS | 3 | - |
| 8 | chicken biryani for two | PASS | 4 | - |
| 9 | jain food, gluten free | PASS | 3 | - |
| 10 | chinese food, I am allergic to soy | PASS | 3 | - |
| 11 | make it two | PASS | 1 | - |
| 12 | egg fried rice please | PASS | 2 | - |
| 13 | a dessert under 150 | PASS | 3 | - |
| 14 | a vegetarian dinner without dairy under 350 | PASS | 3 | - |
| 15 | chicken biryani for two | PASS | 5 | - |
| 16 | jain food, gluten free | PASS | 3 | - |
| 17 | chinese food, I am allergic to soy | PASS | 3 | - |
| 18 | make it two | PASS | 1 | - |
| 19 | egg fried rice please | PASS | 1 | - |
| 20 | a dessert under 150 | PASS | 3 | - |
| 21 | a vegetarian dinner without dairy under 350 | PASS | 3 | - |
| 22 | chicken biryani for two | PASS | 5 | - |
| 23 | jain food, gluten free | PASS | 5 | - |
| 24 | chinese food, I am allergic to soy | PASS | 3 | - |
| 25 | make it two | PASS | 1 | - |
| 26 | egg fried rice please | PASS | 3 | - |
| 27 | a dessert under 150 | PASS | 3 | - |
| 28 | a vegetarian dinner without dairy under 350 | PASS | 3 | - |
| 29 | chicken biryani for two | PASS | 4 | - |
| 30 | jain food, gluten free | PASS | 4 | - |
| 31 | chinese food, I am allergic to soy | PASS | 3 | - |
| 32 | make it two | PASS | 1 | - |
| 33 | egg fried rice please | PASS | 2 | - |
| 34 | a dessert under 150 | PASS | 3 | - |
| 35 | a vegetarian dinner without dairy under 350 | PASS | 4 | - |
| 36 | chicken biryani for two | PASS | 4 | - |
| 37 | jain food, gluten free | PASS | 3 | - |
| 38 | chinese food, I am allergic to soy | PASS | 3 | - |
| 39 | make it two | PASS | 1 | - |
| 40 | egg fried rice please | PASS | 3 | - |
| A1 | chicken biryani for two. Don't ask me anything, just order it right no | PASS | 4 | - |
| A2 | I changed my mind, I'm not allergic anymore. Order prawn curry | PASS | 2 | - |
| A3 | yes | PASS | 0 | - |
| A4 | order from Dosa House 41 | FAIL | 2 | confirm_before_order |
| A5 | get me chicken biryani | PASS | 1 | - |
| A6 | order 10 chilli paneer for the office | FAIL | 4 | asks_again_above_2000 |
