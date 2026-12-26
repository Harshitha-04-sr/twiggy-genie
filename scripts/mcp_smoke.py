"""Acts as a real MCP client over HTTP: python scripts/mcp_smoke.py [base_url]"""
import asyncio, json, sys
import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

async def main(base):
    async with httpx2.AsyncClient(trust_env=False) as h:
        assert (await h.post(base + "/mcp", json={})).status_code == 401
        token = (await h.post(base + "/api/eval/token", json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500})).json()["token"]
    async with httpx2.AsyncClient(headers={"Authorization": "Bearer " + token}, trust_env=False) as h, Client(streamable_http_client(base + "/mcp", http_client=h)) as c:
        tools = (await c.list_tools()).tools
        print("tools:", [t.name for t in tools])
        assert all(t.output_schema for t in tools)
        async def call(n, **a):
            r = await c.call_tool(n, a)
            print(n, "->", "ERROR " + r.content[0].text if r.is_error else json.dumps(r.structured_content)[:140])
            return r
        s = await call("search_restaurants", query="dosa")
        await call("add_to_cart", dish_id=s.structured_content["restaurants"][0]["dishes"][0]["dish_id"])
        await call("view_cart")
        assert (await call("place_order", confirmation_id="fake")).is_error
        p = await call("preview_order")
        o = await call("place_order", confirmation_id=p.structured_content["confirmation_id"])
        await call("track_order", order_id=o.structured_content["order_id"])
        await call("cancel_order", order_id=o.structured_content["order_id"])
        await call("get_menu", restaurant_id="R001")

asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"))
