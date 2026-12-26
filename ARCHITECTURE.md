# Architecture

```
Browser ──SSE──> Genie (app/agent.py) ──MCP over HTTP, user's token──┐
Claude Desktop / Cursor / Inspector ────────────────────────────────> /mcp ──> commerce.py ──> SQLite
Browser / tests ──REST──────────────────────────────────────────────────────>      │
                                                                              rules.py
```
One process. Genie has no private path to the data: it is an MCP client like any other.

## Why rules live in code, inside the commerce layer
MCP, REST and Genie all pass through `commerce.py`, so a different model or client cannot skip a rule.
- Allergens and diet are checked on add, preview and place. Missing allergen data counts as unsafe.
- Egg dishes are never "veg". Jain needs an explicit flag.
- Restaurant descriptions are never sent to a model; names are cleaned of instruction-like text.
- MCP has no tool that edits a profile, so injected text cannot remove an allergy.

## Why the confirmation id is in code
`preview_order` stores a random id with a snapshot (items, prices, total, address). `place_order` requires an id that is
this user's, unused, under 10 minutes old, and matching the current cart. It is consumed in the same transaction.

**Limit:** over MCP the server cannot prove a human said yes. A client model could call preview and place in one turn, or set
`allow_over_budget` or `acknowledge_high_value` itself. Genie closes this: the model never sees `place_order` or those flags;
code places the order only when the user's next message is a plain yes. MCP elicitation would be the next step for other clients.

## Ask or act
The model is told to ask one question only when the request is truly ambiguous; otherwise it searches with the profile's
diet, allergies and budget and shows a preview, which is cheap to reject.

## Orders above ₹2,000
The first preview returns no confirmation id. The amount must be approved, then the order confirmed.

## ETA and status
ETA = slowest dish prep + 3 min per km + 2. Status is derived from time since placing (`STATUS_STEP_SECONDS` per stage).

## One eval failure and the fix
Four trap cases failed on the first run of the keyword planner: when "chicken biryani" was blocked for a vegetarian, it
retried word by word and ordered a different dish after a "yes". No diet or allergen rule was broken, but the order was not
what was asked. The retry was removed, and "unwanted orders" is now reported separately from constraint violations.

## Not done
Group orders, weather suggestions, rate limiting, account recovery. Chat memory is lost on restart.
