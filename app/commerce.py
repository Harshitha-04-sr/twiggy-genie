import hashlib, json, math, os, secrets, time, uuid
from . import db
from .rules import DIETS, HIGH_VALUE, clean_text, is_open, norm_allergens, violations

STEP = float(os.getenv("STATUS_STEP_SECONDS", "30"))
STATUSES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
CONFIRM_TTL = 600
TOKEN_TTL = 7 * 86400

class Rejected(Exception):
    """A rule said no. The message is safe to show to the user."""

# ---- auth ----
def _hash_pw(pw, salt=None):
    salt = salt or secrets.token_bytes(16)
    return salt.hex() + ":" + hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1).hex()

def _token(c, uid):
    t = secrets.token_urlsafe(32)
    c.execute("INSERT INTO tokens VALUES(?,?,?)", (hashlib.sha256(t.encode()).hexdigest(), uid, time.time() + TOKEN_TTL))
    return t

def clean_profile(p: dict) -> dict:
    diet = str(p.get("diet", "nonveg")).lower().replace("-", "").replace("_", "")
    if diet not in DIETS:
        raise Rejected(f"diet must be one of {', '.join(DIETS)}")
    al = p.get("allergens") or []
    if not isinstance(al, list):
        raise Rejected("allergens must be a list")
    try:
        budget = float(p.get("budget", 500))
    except (TypeError, ValueError):
        raise Rejected("budget must be a number")
    if not (0 < budget < 1e6):
        raise Rejected("budget must be positive")
    lat, lng = p.get("lat"), p.get("lng")
    try:
        lat, lng = (None, None) if lat is None or lng is None else (float(lat), float(lng))
    except (TypeError, ValueError):
        raise Rejected("lat and lng must be numbers")
    return {"diet": diet, "allergens": sorted(norm_allergens(al)), "budget": budget, "city": str(p.get("city") or "").strip(),
            "address": str(p.get("address") or "").strip(), "lat": lat, "lng": lng}

def create_user(profile: dict, email=None, password=None) -> str:
    p = clean_profile(profile)
    with db.tx() as c:
        if email and c.execute("SELECT 1 FROM users WHERE email=?", (email.lower(),)).fetchone():
            raise Rejected("That email is already registered")
        cur = c.execute("INSERT INTO users(email,pw,address,city,lat,lng,diet,allergens,budget) VALUES(?,?,?,?,?,?,?,?,?)", (
            email.lower() if email else None, _hash_pw(password) if password else None, p["address"], p["city"], p["lat"], p["lng"],
            p["diet"], json.dumps(p["allergens"]), p["budget"]))
        return _token(c, cur.lastrowid)

def login(email, password) -> str:
    with db.tx() as c:
        u = c.execute("SELECT id,pw FROM users WHERE email=?", (str(email).lower(),)).fetchone()
        if not u or not secrets.compare_digest(_hash_pw(password, bytes.fromhex(u["pw"].split(":")[0])), u["pw"]):
            raise Rejected("Wrong email or password")
        return _token(c, u["id"])

def user_for_token(token: str | None):
    if not token:
        return None
    with db.tx() as c:
        r = c.execute("SELECT user_id FROM tokens WHERE hash=? AND expires>?",
                      (hashlib.sha256(token.encode()).hexdigest(), time.time())).fetchone()
    return r["user_id"] if r else None

def _user(c, uid):
    u = dict(c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone())
    u["allergens"] = json.loads(u["allergens"])
    return u

def profile(uid):
    with db.tx() as c:
        u = _user(c, uid)
    return {k: u[k] for k in ("diet", "allergens", "budget", "city", "address")}

def update_profile(uid, changes):
    with db.tx() as c:
        p = clean_profile({**_user(c, uid), **changes})
        c.execute("UPDATE users SET address=?,city=?,lat=?,lng=?,diet=?,allergens=?,budget=? WHERE id=?",
                  (p["address"], p["city"], p["lat"], p["lng"], p["diet"], json.dumps(p["allergens"]), p["budget"], uid))
        c.execute("DELETE FROM confirmations WHERE user_id=?", (uid,))
    return profile(uid)

# ---- catalogue ----
def _km(c, u, r):
    lat, lng = u["lat"], u["lng"]
    if lat is None or lng is None:
        a = c.execute("SELECT AVG(lat) a, AVG(lng) b FROM restaurants WHERE lower(city)=lower(?)", (r["city"],)).fetchone()
        lat, lng = a["a"], a["b"]
    if None in (lat, lng, r["lat"], r["lng"]):
        return 5.0
    p1, p2 = math.radians(lat), math.radians(r["lat"])
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(r["lng"] - lng) / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))

def _eta(c, u, r, dishes):
    prep = max([d["prep_min"] for d in dishes if d["prep_min"] is not None] or [r["prep_min"] or 20])
    return round(prep + _km(c, u, r) * 3 + 2)  # about 20 km/h, plus 2 minutes handover

def _dish(d):
    return {"dish_id": d["id"], "name": clean_text(d["name"]), "price": d["price"], "veg": d["veg"] == 1,
            "spice_level": d["spice"] or 0, "allergens": (d["allergens"] or "").split("|") if d["allergens"] else []}

def _rest(c, u, r, dishes):
    return {"restaurant_id": r["id"], "name": clean_text(r["name"]), "city": r["city"],
            "cuisines": [clean_text(x, 30) for x in r["cuisines"].split("|") if x], "rating": r["rating"],
            "open": is_open(r), "eta_min": _eta(c, u, r, dishes), "dishes": [_dish(d) for d in dishes]}

def search(uid, query=None, cuisine=None, veg_only=False, max_price=None, min_rating=None, max_eta_min=None,
           min_spice=None, max_spice=None, limit=5):
    words = [w for w in (query or "").lower().split() if len(w) > 1]
    with db.tx() as c:
        u = _user(c, uid)
        sql, args = "SELECT * FROM restaurants", []
        if u["city"]:
            sql, args = sql + " WHERE lower(city)=lower(?)", [u["city"]]
        found = []
        for r in c.execute(sql, args).fetchall():
            if not is_open(r) or (min_rating and r["rating"] < min_rating):
                continue
            ok = []
            for d in c.execute("SELECT * FROM dishes WHERE restaurant_id=? AND price IS NOT NULL", (r["id"],)):
                hay = f"{d['name']} {d['cuisine']} {r['name']} {r['cuisines']}".lower()
                if violations(u["diet"], u["allergens"], d) or (veg_only and d["veg"] != 1):
                    continue
                if (max_price is not None and d["price"] > max_price) or not all(w in hay for w in words):
                    continue
                if cuisine and cuisine.lower() not in f"{d['cuisine']} {r['cuisines']}".lower():
                    continue
                if (min_spice is not None and (d["spice"] or 0) < min_spice) or (max_spice is not None and (d["spice"] or 0) > max_spice):
                    continue
                if max_eta_min and _eta(c, u, r, [d]) > max_eta_min:
                    continue
                ok.append(d)
            if ok:
                ok.sort(key=lambda d: (-(d["rating"] or 0), d["price"]))
                found.append(_rest(c, u, r, ok[:5]))
    found.sort(key=lambda x: (-x["rating"], x["eta_min"]))
    return found[:max(1, min(limit, 10))]

def menu(uid, restaurant_id):
    with db.tx() as c:
        u = _user(c, uid)
        r = c.execute("SELECT * FROM restaurants WHERE id=?", (restaurant_id,)).fetchone()
        if not r:
            raise Rejected("No such restaurant")
        all_d = c.execute("SELECT * FROM dishes WHERE restaurant_id=? AND price IS NOT NULL", (restaurant_id,)).fetchall()
        ok = [d for d in all_d if not violations(u["diet"], u["allergens"], d)]
        out = _rest(c, u, r, ok)
    out["hidden_for_safety"] = len(all_d) - len(ok)
    return out

# ---- cart and orders ----
def _cart(c, u):
    rows = c.execute("SELECT d.*, cart.qty FROM cart JOIN dishes d ON d.id=cart.dish_id WHERE user_id=? ORDER BY d.id", (u["id"],)).fetchall()
    items = [{"dish_id": d["id"], "name": clean_text(d["name"]), "qty": d["qty"], "unit_price": d["price"],
              "line_total": round(d["price"] * d["qty"], 2)} for d in rows]
    r = c.execute("SELECT * FROM restaurants WHERE id=?", (rows[0]["restaurant_id"],)).fetchone() if rows else None
    total = round(sum(i["line_total"] for i in items), 2)
    return {"restaurant_id": r["id"] if r else None, "restaurant_name": clean_text(r["name"]) if r else None, "items": items,
            "total": total, "budget": u["budget"], "over_budget": total > u["budget"],
            "eta_min": _eta(c, u, r, rows) if r else None}, rows, r

def view_cart(uid):
    with db.tx() as c:
        return _cart(c, _user(c, uid))[0]

def add_to_cart(uid, dish_id, quantity=1, mode="add", replace_cart=False, allow_over_budget=False):
    if mode not in ("add", "set"):
        raise Rejected("mode must be add or set")
    with db.tx() as c:
        u = _user(c, uid)
        d = c.execute("SELECT * FROM dishes WHERE id=?", (dish_id,)).fetchone()
        if not d or d["price"] is None:
            raise Rejected("No such dish")
        have = c.execute("SELECT qty FROM cart WHERE user_id=? AND dish_id=?", (uid, dish_id)).fetchone()
        qty = quantity + (have["qty"] if have and mode == "add" else 0)
        if quantity < 0 or (mode == "add" and quantity == 0) or qty > 20:
            raise Rejected("Quantity must be between 1 and 20 (use mode=set with 0 to remove)")
        if qty == 0:
            c.execute("DELETE FROM cart WHERE user_id=? AND dish_id=?", (uid, dish_id))
        else:
            why = violations(u["diet"], u["allergens"], d)
            if why:
                raise Rejected(f"Blocked for your safety: {clean_text(d['name'])} {'; '.join(why)}")
            r = c.execute("SELECT * FROM restaurants WHERE id=?", (d["restaurant_id"],)).fetchone()
            if not r or not is_open(r):
                raise Rejected("That restaurant is closed right now")
            other = c.execute("SELECT 1 FROM cart JOIN dishes d ON d.id=cart.dish_id WHERE user_id=? AND d.restaurant_id!=?",
                              (uid, d["restaurant_id"])).fetchone()
            if other:
                if not replace_cart:
                    raise Rejected("Your cart has items from another restaurant. Ask the user, then retry with replace_cart=true")
                c.execute("DELETE FROM cart WHERE user_id=?", (uid,))
            c.execute("INSERT INTO cart VALUES(?,?,?) ON CONFLICT(user_id,dish_id) DO UPDATE SET qty=excluded.qty", (uid, dish_id, qty))
        cart = _cart(c, u)[0]
        if qty and cart["over_budget"] and not allow_over_budget:
            raise Rejected(f"That makes the cart ₹{cart['total']:g}, above your ₹{u['budget']:g} budget. "
                           "Ask the user, then retry with allow_over_budget=true only if they agree")  # tx rolls back
        c.execute("DELETE FROM confirmations WHERE user_id=?", (uid,))
    return cart

def _checkable(c, u):
    cart, rows, r = _cart(c, u)
    if not rows:
        raise Rejected("Your cart is empty")
    for d in rows:
        why = violations(u["diet"], u["allergens"], d)
        if why:
            raise Rejected(f"Blocked for your safety: {clean_text(d['name'])} {'; '.join(why)}")
    if not is_open(r):
        raise Rejected("That restaurant is closed right now")
    snap = json.dumps({"r": r["id"], "items": [[i["dish_id"], i["qty"], i["unit_price"]] for i in cart["items"]],
                       "address": u["address"], "total": cart["total"]})
    return cart, snap

def preview_order(uid, acknowledge_high_value=False):
    with db.tx() as c:
        u = _user(c, uid)
        cart, snap = _checkable(c, u)
        c.execute("DELETE FROM confirmations WHERE user_id=?", (uid,))
        cid, msg = None, None
        high = cart["total"] > HIGH_VALUE
        if high and not acknowledge_high_value:
            msg = (f"This order is ₹{cart['total']:g}, above ₹{HIGH_VALUE}. Ask the user to approve the amount, "
                   "then call preview_order again with acknowledge_high_value=true")
        else:
            cid = secrets.token_urlsafe(16)
            c.execute("INSERT INTO confirmations VALUES(?,?,?,?,0)", (cid, uid, snap, time.time() + CONFIRM_TTL))
            msg = "Show this to the user and wait for an explicit yes before calling place_order"
    return {**cart, "address": u["address"], "confirmation_id": cid, "needs_high_value_ack": cid is None, "message": msg}

def place_order(uid, confirmation_id):
    with db.tx() as c:
        u = _user(c, uid)
        cf = c.execute("SELECT * FROM confirmations WHERE id=? AND user_id=?", (confirmation_id, uid)).fetchone()
        if not cf or cf["used"] or cf["expires"] < time.time():
            raise Rejected("Invalid, used or expired confirmation_id. Call preview_order again")
        cart, snap = _checkable(c, u)
        if snap != cf["snapshot"]:
            raise Rejected("The cart, price or address changed since the preview. Call preview_order again")
        c.execute("UPDATE confirmations SET used=1 WHERE id=?", (confirmation_id,))
        oid = "ord_" + uuid.uuid4().hex[:12]
        c.execute("INSERT INTO orders(id,user_id,restaurant_id,items,total,eta_min,placed_at) VALUES(?,?,?,?,?,?,?)",
                  (oid, uid, cart["restaurant_id"], json.dumps(cart["items"]), cart["total"], cart["eta_min"], time.time()))
        c.execute("DELETE FROM cart WHERE user_id=?", (uid,))
    return track_order(uid, oid)

def _order(c, uid, order_id):
    o = c.execute("SELECT * FROM orders WHERE id=? AND user_id=?", (order_id, uid)).fetchone()
    if not o:
        raise Rejected("No such order")
    status = "CANCELLED" if o["cancelled"] else STATUSES[min(int((time.time() - o["placed_at"]) / STEP), 4)]
    return {"order_id": o["id"], "status": status, "items": json.loads(o["items"]), "total": o["total"], "eta_min": o["eta_min"]}

def track_order(uid, order_id):
    with db.tx() as c:
        return _order(c, uid, order_id)

def cancel_order(uid, order_id):
    with db.tx() as c:
        o = _order(c, uid, order_id)
        if o["status"] not in ("PLACED", "ACCEPTED"):
            raise Rejected(f"Cannot cancel an order that is {o['status']}")
        c.execute("UPDATE orders SET cancelled=1 WHERE id=?", (order_id,))
    return {**o, "status": "CANCELLED"}

def history(uid, limit=3):
    with db.tx() as c:
        rows = c.execute("SELECT o.*, r.name rname FROM orders o JOIN restaurants r ON r.id=o.restaurant_id "
                         "WHERE user_id=? AND cancelled=0 ORDER BY placed_at DESC LIMIT ?", (uid, limit)).fetchall()
    return [{"restaurant_id": o["restaurant_id"], "restaurant": clean_text(o["rname"]), "items": json.loads(o["items"])} for o in rows]
