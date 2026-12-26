"""Checks the LLM key, model and tool calling: python scripts/check_llm.py"""
import os, sys
from pathlib import Path
import httpx2

env = Path(__file__).resolve().parent.parent / ".env"
if env.exists():
    for line in env.read_text(encoding="utf-8").splitlines():
        k, sep, v = line.partition("=")
        if sep and not k.startswith("#") and v.strip():
            os.environ.setdefault(k.strip(), v.strip().strip("\"'"))
if not os.getenv("LLM_API_KEY"):
    sys.exit("LLM_API_KEY is not set. Put it in .env")
base = (os.getenv("LLM_BASE_URL") or "https://generativelanguage.googleapis.com/v1beta/openai").rstrip("/")
model = os.getenv("LLM_MODEL") or "gemini-3.8-flash"
tool = {"type": "function", "function": {"name": "search_restaurants", "description": "Search food",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}}}}}
r = httpx2.post(base + "/chat/completions", headers={"Authorization": "Bearer " + os.environ["LLM_API_KEY"]}, timeout=60,
                json={"model": model, "messages": [{"role": "user", "content": "Find me a dosa. Use the tool."}], "tools": [tool]})
if r.status_code != 200:
    sys.exit(f"FAILED {r.status_code}: {r.text[:500]}")
calls = r.json()["choices"][0]["message"].get("tool_calls")
print(f"OK: {model} called {calls[0]['function']['name']}" if calls else f"Key works, but {model} did not call the tool. Try another model.")
