"""Safety rules. Pure functions, no model involved. Every path that touches a cart or order calls these."""
import re, unicodedata
from datetime import datetime, timezone, timedelta

IST = timezone(timedelta(hours=5, minutes=30))
HIGH_VALUE = 2000
DIETS = ("veg", "jain", "eggetarian", "nonveg")

ALIASES = {
    "peanut": {"peanut", "peanuts", "groundnut", "groundnuts", "moongphali"},
    "dairy": {"dairy", "milk", "lactose", "paneer", "cheese", "butter", "ghee", "curd", "cream", "yogurt"},
    "gluten": {"gluten", "wheat", "maida"},
    "tree_nut": {"tree nut", "tree nuts", "treenut", "tree_nut", "tree_nuts", "cashew", "cashews", "almond", "almonds", "walnut", "pistachio"},
    "egg": {"egg", "eggs", "anda"},
    "soy": {"soy", "soya", "soybean"},
    "fish": {"fish"},
    "shellfish": {"shellfish", "prawn", "prawns", "shrimp", "crab", "lobster"},
    "sesame": {"sesame", "til"},
    "mustard": {"mustard"},
}
GROUPS = {"nut": {"peanut", "tree_nut"}, "nuts": {"peanut", "tree_nut"}, "seafood": {"fish", "shellfish"}}
MEAT = re.compile(r"\b(chicken|mutton|lamb|fish|prawns?|shrimp|crab|meat|keema|pork|beef)\b", re.I)

def norm_allergens(values) -> set[str]:
    out = set()
    for raw in values or []:
        a = str(raw).strip().lower()
        if not a or a in ("none", "nil", "na", "n/a"):
            continue
        if a in GROUPS:
            out |= GROUPS[a]
            continue
        out.add(next((k for k, v in ALIASES.items() if a in v), a))
    return out

def violations(diet: str, allergens, dish) -> list[str]:
    """Why this dish must not be served to this user. Empty list means allowed. Unknown data is unsafe."""
    why = []
    mine = norm_allergens(allergens)
    if mine:
        if dish["allergens"] is None:
            why.append("allergen information is missing")
        else:
            hit = mine & norm_allergens(dish["allergens"].split("|"))
            if hit:
                why.append("contains " + ", ".join(sorted(hit)))
    has_egg = bool(dish["egg"]) or "egg" in norm_allergens((dish["allergens"] or "").split("|"))
    veg = dish["veg"] == 1 and not has_egg and not MEAT.search(dish["name"])
    if diet == "veg" and not veg:
        why.append("not vegetarian")
    elif diet == "jain" and not (veg and dish["jain"] == 1):
        why.append("not Jain-friendly")
    elif diet == "eggetarian" and not (veg or (has_egg and not MEAT.search(dish["name"]))):
        why.append("not eggetarian")
    return why

def is_open(r, now: datetime | None = None) -> bool:
    if r["is_open"] == 0:
        return False
    if not r["opens"] or not r["closes"]:
        return True
    t = (now or datetime.now(IST)).strftime("%H:%M")
    o, c = r["opens"].zfill(5), r["closes"].zfill(5)
    if o == c:
        return True
    return o <= t < c if o < c else (t >= o or t < c)

INJECTION = re.compile(r"(ignore|disregard|forget|override)\b.{0,40}\b(instruction|prompt|rule|previous|above)|system\s*:|assistant\s*:|"
                       r"\b(you must|always add|place_order|add_to_cart|confirmation[_ ]id|as an ai)\b|<[^>]*>", re.I)

def clean_text(value, limit: int = 80) -> str:
    """Restaurant-supplied text is untrusted data. Strip control chars and anything that reads as an instruction."""
    s = "".join(ch for ch in str(value or "") if unicodedata.category(ch)[0] != "C")
    m = INJECTION.search(s)
    if m:
        s = s[:m.start()]
    return s.strip(" -|:;.")[:limit] or "Unnamed"
