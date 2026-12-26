import asyncio, json, os
from pathlib import Path
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, StreamingResponse
from mcp.server.transport_security import TransportSecuritySettings
from . import agent, commerce as cm, db, loader
from .mcp_server import mcp

ROOT = Path(__file__).resolve().parent.parent
PORT = int(os.getenv("PORT", "8000"))
MCP_URL = os.getenv("INTERNAL_MCP_URL", f"http://127.0.0.1:{PORT}/mcp")

def bearer(req):
    h = req.headers.get("authorization", "")
    return h[7:] if h.lower().startswith("bearer ") else None

def api(path, methods, auth=True):
    def deco(fn):
        @mcp.custom_route(path, methods=methods)
        async def handler(req: Request):
            uid = cm.user_for_token(bearer(req)) if auth else None
            if auth and uid is None:
                return JSONResponse({"error": "Unauthorized"}, 401)
            try:
                body = await req.json() if req.method in ("POST", "PUT") and await req.body() else {}
                if not isinstance(body, dict):
                    raise ValueError
                out = fn(req, uid, body)
            except cm.Rejected as e:
                return JSONResponse({"error": str(e)}, 400)
            except (ValueError, TypeError, KeyError):
                return JSONResponse({"error": "Bad request"}, 400)
            return out if not isinstance(out, (dict, list)) else JSONResponse(out)
        return fn
    return deco

@api("/api/signup", ["POST"], auth=False)
def signup(req, uid, b):
    if "@" not in str(b.get("email", "")) or len(str(b.get("password", ""))) < 8:
        raise cm.Rejected("Give a valid email and a password of 8+ characters")
    return {"token": cm.create_user(b, b["email"], b["password"])}

@api("/api/login", ["POST"], auth=False)
def login(req, uid, b):
    return {"token": cm.login(b["email"], str(b["password"]))}

@api("/api/eval/token", ["POST"], auth=False)
def eval_token(req, uid, b):
    return {"token": cm.create_user(b)}

@api("/api/profile", ["GET", "PUT"])
def prof(req, uid, b):
    return cm.update_profile(uid, b) if req.method == "PUT" else cm.profile(uid)

@api("/api/restaurants", ["GET"])
def restaurants(req, uid, b):
    q = req.query_params
    num = lambda k: float(q[k]) if q.get(k) else None
    return cm.search(uid, q.get("q"), q.get("cuisine"), q.get("veg") == "true", num("max_price"), num("min_rating"), num("max_eta"))

@api("/api/restaurants/{rid}", ["GET"])
def menu(req, uid, b):
    return cm.menu(uid, req.path_params["rid"])

@api("/api/cart", ["GET", "POST"])
def cart(req, uid, b):
    if req.method == "GET":
        return cm.view_cart(uid)
    return cm.add_to_cart(uid, str(b["dish_id"]), int(b.get("quantity", 1)), b.get("mode", "add"),
                          b.get("replace_cart") is True, b.get("allow_over_budget") is True)

@api("/api/orders/preview", ["POST"])
def preview(req, uid, b):
    return cm.preview_order(uid, b.get("acknowledge_high_value") is True)

@api("/api/orders", ["POST"])
def place(req, uid, b):
    return cm.place_order(uid, str(b["confirmation_id"]))

@api("/api/orders/{oid}", ["GET", "DELETE"])
def order(req, uid, b):
    fn = cm.cancel_order if req.method == "DELETE" else cm.track_order
    return fn(uid, req.path_params["oid"])

def sse(gen):
    return StreamingResponse((f"data: {json.dumps(e)}\n\n" async for e in gen), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

@api("/api/chat", ["POST"])
def chat(req, uid, b):
    message, token = str(b["message"])[:1000], bearer(req)
    async def gen():
        try:
            async for e in agent.respond(uid, token, message, MCP_URL):
                yield e
        except Exception as exc:
            print("chat failed:", repr(exc))
            yield {"type": "text", "delta": "Something went wrong. Please try again."}
            yield {"type": "done", "awaiting_confirmation": False}
    return sse(gen())

@api("/api/orders/{oid}/stream", ["GET"])
def stream(req, uid, b):
    oid = req.path_params["oid"]
    cm.track_order(uid, oid)
    async def gen():
        last = None
        while True:
            o = cm.track_order(uid, oid)
            if o["status"] != last:
                last = o["status"]
                yield {"type": "status", "order_id": oid, "status": last}
            if last in ("DELIVERED", "CANCELLED"):
                return
            await asyncio.sleep(2)
    return sse(gen())

@mcp.custom_route("/", methods=["GET"])
async def index(req):
    return FileResponse(ROOT / "static" / "index.html")

@mcp.custom_route("/health", methods=["GET"])
async def health(req):
    return JSONResponse({"ok": True, "llm": bool(os.getenv("LLM_API_KEY"))})

class RequireBearerOnMcp:
    """401 at the transport for /mcp; each tool call also re-checks the token."""
    def __init__(self, app):
        self.app = app
    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"].rstrip("/") == "/mcp":
            h = dict(scope["headers"]).get(b"authorization", b"").decode(errors="ignore")
            if not h.lower().startswith("bearer ") or cm.user_for_token(h[7:]) is None:
                return await JSONResponse({"error": "Unauthorized"}, 401, {"WWW-Authenticate": "Bearer"})(scope, receive, send)
        await self.app(scope, receive, send)

def create_app():
    db.init()
    with db.tx() as c:
        empty = not c.execute("SELECT COUNT(*) FROM dishes").fetchone()[0]
    if empty:
        loader.load(os.getenv("DATA_DIR", str(ROOT / "data")))
    # DNS-rebinding protection is for unauthenticated localhost servers; this one requires a bearer token.
    app = mcp.streamable_http_app(stateless_http=True, host="0.0.0.0",
                                  transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))
    return RequireBearerOnMcp(app)
