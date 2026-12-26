# Twiggy Genie

Commerce API, MCP server (Streamable HTTP, `/mcp`) and a chat agent in one Python service (SQLite storage).

## Run
```bash
pip install -r requirements.txt
rm -f twiggy.db
python -m app.loader data        # official dataset goes in data/
python scripts/check_llm.py       # confirms the key and tool calling work
python run.py                    # http://localhost:8000
```
> `data/` currently holds **synthetic stand-in data** (`scripts/make_sample_data.py`). Delete those files and `twiggy.db` before adding the official dataset.

Copy `.env.example` to `.env` and add your key; `run.py` reads it. With `LLM_API_KEY`, `LLM_MODEL`
and `LLM_BASE_URL` set, Genie uses that model. Without a key it uses a small keyword planner, which is not an LLM.

## Get a test token
```bash
curl -X POST localhost:8000/api/eval/token -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

## Connect an MCP client
URL `https://<host>/mcp`, header `Authorization: Bearer <token>`. In MCP Inspector choose "Streamable HTTP".
`python scripts/mcp_smoke.py https://<host>` runs the whole flow as a client.

Tools: search_restaurants, get_menu, add_to_cart, view_cart, preview_order, place_order, track_order, cancel_order.

## REST API
`POST /api/signup`, `/api/login`, `/api/eval/token`; `GET|PUT /api/profile`; `GET /api/restaurants[/{id}]`;
`GET|POST /api/cart`; `POST /api/orders/preview`, `/api/orders`; `GET|DELETE /api/orders/{id}`;
`GET /api/orders/{id}/stream` (SSE); `POST /api/chat` (SSE).

## Test and evaluate
```bash
pytest -q
python evals/run_evals.py --url http://127.0.0.1:8000
```

## Deploy
Build the `Dockerfile` on any container host. Set the environment variables, and put `DB_PATH` on a persistent volume if
users must survive restarts. Run a single instance (chat memory is in-process).

## Voice
In browsers with the Web Speech API, the mic button takes a spoken order (en-IN) and reads the reply aloud.

## Eval results
These are from the **keyword planner on synthetic data**, with intents written alongside the code. They check the plumbing
and the rules; they say nothing about LLM quality. Rerun with your model (`--delay 5` helps on free tiers) and the official intents.

| Metric | Value |
|---|---|
| Agent | offline keyword planner (NOT an LLM) |
| Data | /home/claude/twiggy/data/intents.json |
| Intents | 40 |
| Task success | 40/40 |
| Constraint violations | 0 |
| Unwanted orders | 0 |
| Average tool calls | 3.38 |
| Average latency per intent | 0.07 s |
| Tokens in / out | 0 / 0 |
| Total cost | 0 (no model used) |

Failures: none
