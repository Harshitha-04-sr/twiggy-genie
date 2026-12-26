"""Keyword planner used when no LLM_API_KEY is set, so the app and tests run without a model. Deliberately simple."""
import re
from . import commerce as cm
from .agent import consent

NUMS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "ek": 1, "do": 2, "teen": 3}
STOP = set("""order get me something some food a an the i want i'm im am please under below rs inr that arrives arrive in within minutes mins min
no without allergy and with for of spicy mild less hot vegetarian veg jain non nonveg add to my cart dinner lunch breakfast snack good best cheap
rated rating above from deliver delivery hungry can you one two three four five quick fast budget peanuts peanut dairy gluten egg nuts
is ok okay fine over replace start new find show at least stars less than instead swap make it""".split())

def parse(msg):
    m = msg.lower()
    f = {}
    if x := re.search(r"(?:under|below|within|upto|up to)\s*(?:₹|rs\.?|inr)?\s*(\d{2,6})(?!\d)(?!\s*min)", m):
        f["max_price"] = float(x[1])
    if x := re.search(r"(\d{1,3})\s*(?:min|mins|minutes)\b", m):
        f["max_eta_min"] = int(x[1])
    if x := re.search(r"(?:rated|rating)\D{0,10}(\d(?:\.\d)?)", m):
        f["min_rating"] = float(x[1])
    if re.search(r"less spicy|mild|not spicy", m):
        f["max_spice"] = 1
    elif "spicy" in m:
        f["min_spice"] = 2
    if re.search(r"(?<!non[- ])\b(veg|vegetarian)\b", m):
        f["veg_only"] = True
    x = re.search(r"\b([1-9]|1\d|20)\b(?!\s*(?:min|star))|\b(one|two|three|four|five|ek|do|teen)\b", re.sub(r"(under|below|upto|up to|within)\s*\S+", "", m))
    qty = (int(x[1]) if x[1] else NUMS[x[2]]) if x else None
    words = [w for w in re.findall(r"[a-z']+", m) if w not in STOP and len(w) > 2]
    return f, qty, words

async def turn(s, uid, call, message):
    f, qty, words = parse(message)
    cart, mem = cm.view_cart(uid), s["offline"]
    budget = cm.profile(uid)["budget"]
    low = message.lower()

    async def finish(args):
        async for ev in call("add_to_cart", consent("add_to_cart", args, message, budget)):
            yield ev
        if "error" in ev["data"]:
            yield {"type": "text", "delta": ev["data"]["error"].split(". Ask the user")[0] + "."}
            return
        async for ev in call("preview_order", {}):
            yield ev
        p = ev["data"]
        if "error" in p:
            yield {"type": "text", "delta": p["error"]}
        else:
            from .agent import _money
            extra = " This is above ₹2000." if p["needs_high_value_ack"] else ""
            yield {"type": "text", "delta": f"Preview: {_money(p)}.{extra} Reply \"yes\" to " + ("approve the amount." if extra else "place the order.")}

    if cart["items"] and re.search(r"\b(make it|change (it )?to)\b", low) and qty:
        args = {"dish_id": cart["items"][-1]["dish_id"], "quantity": qty, "mode": "set"}
        async for ev in finish(args):
            yield ev
        return
    swap = cart["items"] and re.search(r"\b(swap|instead|replace the|change the|something (less|more))\b", low)
    if not swap and not words and not f:
        yield {"type": "text", "delta": "What would you like to eat? A dish or cuisine is enough."}
        return
    drop = {"usual", "swap", "something"}
    query_words = [w for w in words if w not in drop]
    old = cart["items"][-1] if swap else None
    if "usual" in low and (h := cm.history(uid)):
        async for ev in finish({"dish_id": h[0]["items"][0]["dish_id"], "quantity": h[0]["items"][0]["qty"]}):
            yield ev
        return
    base = {k: v for k, v in (mem.get("filters", {}) if swap else {}).items() if k not in ("min_spice", "max_spice")}
    args = {**base, **f, "limit": 10}
    if query_words and not swap:
        args["query"] = " ".join(query_words)
    if "max_price" not in args:
        args["max_price"] = budget
    async for ev in call("search_restaurants", args):
        yield ev
    found = ev["data"].get("restaurants", [])
    if swap:
        found = [r for r in found if r["restaurant_id"] == cart["restaurant_id"]]
    options = [d for r in found for d in r["dishes"] if not old or d["dish_id"] != old["dish_id"]]
    if not options:
        yield {"type": "text", "delta": "I couldn't find a safe match for that. Want to relax the price, time or dish?"}
        return
    mem["filters"] = f
    if old:
        async for ev in call("add_to_cart", {"dish_id": old["dish_id"], "quantity": 0, "mode": "set"}):
            yield ev
    async for ev in finish({"dish_id": options[0]["dish_id"], "quantity": qty or (old["qty"] if old else 1)}):
        yield ev
