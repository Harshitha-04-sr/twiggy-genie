"""Loads restaurants/dishes from JSON or CSV. Tolerant of field names, strict about safety fields."""
import csv, json, sys
from pathlib import Path
from . import db

def pick(row, *names):
    low = {str(k).lower().replace(" ", "_"): v for k, v in row.items()}
    for n in names:
        if n in low and low[n] not in (None, ""):
            return low[n]
    return None

def num(v, default=None):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default

def flag(v):
    if v is None:
        return None
    s = str(v).strip().lower()
    if s in ("1", "true", "yes", "y", "veg", "vegetarian", "open"):
        return 1
    if s in ("0", "false", "no", "n", "non-veg", "nonveg", "non_veg", "egg", "closed"):
        return 0
    return None

def listing(v):
    if v is None:
        return None
    if isinstance(v, list):
        return [str(x).strip() for x in v]
    s = str(v).strip()
    if s.startswith("["):
        return listing(json.loads(s.replace("'", '"')))
    for sep in "|;,":
        if sep in s:
            return [x.strip() for x in s.split(sep) if x.strip()]
    return [] if s.lower() in ("none", "nil", "[]") else [s]

SPICE = {"none": 0, "not spicy": 0, "mild": 1, "low": 1, "medium": 2, "spicy": 3, "hot": 3, "high": 3, "extra hot": 4}

def rows(folder: Path, stem: str):
    for p in sorted(folder.rglob("*")):
        name = p.name.lower()
        if stem in name and p.suffix.lower() == ".json":
            data = json.loads(p.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else data.get(stem + ("es" if stem == "dish" else "s"), [])
    for p in sorted(folder.rglob("*")):
        if stem in p.name.lower() and p.suffix.lower() == ".csv":
            with p.open(encoding="utf-8-sig", newline="") as f:
                return list(csv.DictReader(f))
    return []

def load(folder: str) -> tuple[int, int]:
    folder = Path(folder)
    rests = rows(folder, "restaurant")
    dishes = rows(folder, "dish") or rows(folder, "menu")
    if not dishes:
        dishes = [dict(d, restaurant_id=pick(r, "id", "restaurant_id")) for r in rests for d in (pick(r, "dishes", "menu") or [])]
    if not rests or not dishes:
        sys.exit(f"No restaurant/dish files found under {folder}")
    db.init()
    with db.tx() as c:
        c.execute("DELETE FROM restaurants"); c.execute("DELETE FROM dishes")
        for r in rests:
            loc = pick(r, "location") if isinstance(pick(r, "location"), dict) else r
            hours = pick(r, "hours", "timings")
            h = hours if isinstance(hours, dict) else r
            opened = flag(pick(r, "is_open", "open_now"))
            c.execute("INSERT INTO restaurants VALUES(?,?,?,?,?,?,?,?,?,?,?)", (
                str(pick(r, "id", "restaurant_id")), pick(r, "name", "restaurant_name"), pick(r, "city") or pick(loc, "city"),
                "|".join(listing(pick(r, "cuisines", "cuisine")) or []), num(pick(r, "rating", "avg_rating"), 0),
                num(pick(loc, "lat", "latitude")), num(pick(loc, "lng", "lon", "longitude")),
                pick(h, "opens", "open_time", "opening_time", "opens_at", "open"), pick(h, "closes", "close_time", "closing_time", "closes_at", "close"),
                opened, num(pick(r, "prep_time", "prep_time_min", "prep_mins", "avg_prep_time"))))
        for d in dishes:
            v = pick(d, "veg", "is_veg", "veg_or_nonveg", "diet_type", "type", "veg_nonveg")
            al = listing(pick(d, "allergens", "allergen"))
            if al is None and any(str(k).lower() in ("allergens", "allergen") for k in d):
                al = []  # column exists and is empty: the dish declares no allergens
            sp = pick(d, "spice_level", "spice", "spiciness")
            tags = [t.lower() for t in (listing(pick(d, "tags", "diet_tags")) or [])]
            egg = str(v).lower() in ("egg", "eggetarian") or flag(pick(d, "egg", "contains_egg", "is_egg")) == 1
            c.execute("INSERT INTO dishes VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (
                str(pick(d, "id", "dish_id", "item_id")), str(pick(d, "restaurant_id", "rest_id")), pick(d, "name", "dish_name"),
                pick(d, "cuisine", "category"), num(pick(d, "price", "price_inr")), flag(v), int(egg),
                1 if "jain" in tags else flag(pick(d, "jain_friendly", "is_jain", "jain")),
                SPICE.get(str(sp).strip().lower(), int(num(sp, 0))), None if al is None else "|".join(al),
                num(pick(d, "prep_time", "prep_time_min", "prep_mins")), num(pick(d, "rating"), 0)))
        bad = c.execute("SELECT SUM(price IS NULL) p, SUM(veg IS NULL AND egg=0) v, SUM(allergens IS NULL) a, "
                        "SUM(jain IS NULL) j, COUNT(*) n FROM dishes").fetchone()
        orphan = c.execute("SELECT COUNT(*) FROM dishes WHERE restaurant_id NOT IN (SELECT id FROM restaurants)").fetchone()[0]
    print(f"Loaded {len(rests)} restaurants, {len(dishes)} dishes")
    for label, n in (("price", bad["p"]), ("veg flag", bad["v"]), ("allergens", bad["a"]), ("jain flag", bad["j"]), ("restaurant", orphan)):
        if n:
            print(f"WARNING: {n}/{bad['n']} dishes have no usable {label}; they are treated as unsafe or unorderable. Check app/loader.py aliases.")
    return len(rests), len(dishes)

if __name__ == "__main__":
    load(sys.argv[1] if len(sys.argv) > 1 else "data")
