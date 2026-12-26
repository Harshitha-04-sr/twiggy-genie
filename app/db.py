import os, sqlite3, threading
from contextlib import contextmanager

DB_PATH = os.getenv("DB_PATH", "twiggy.db")
_lock = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, email TEXT UNIQUE, pw TEXT, address TEXT, city TEXT,
  lat REAL, lng REAL, diet TEXT NOT NULL, allergens TEXT NOT NULL, budget REAL NOT NULL);
CREATE TABLE IF NOT EXISTS tokens(hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), expires REAL);
CREATE TABLE IF NOT EXISTS restaurants(id TEXT PRIMARY KEY, name TEXT, city TEXT, cuisines TEXT, rating REAL,
  lat REAL, lng REAL, opens TEXT, closes TEXT, is_open INTEGER, prep_min REAL);
CREATE TABLE IF NOT EXISTS dishes(id TEXT PRIMARY KEY, restaurant_id TEXT NOT NULL, name TEXT, cuisine TEXT,
  price REAL, veg INTEGER, egg INTEGER, jain INTEGER, spice INTEGER, allergens TEXT, prep_min REAL, rating REAL);
CREATE INDEX IF NOT EXISTS dish_rest ON dishes(restaurant_id);
CREATE TABLE IF NOT EXISTS cart(user_id INTEGER, dish_id TEXT, qty INTEGER, PRIMARY KEY(user_id, dish_id));
CREATE TABLE IF NOT EXISTS confirmations(id TEXT PRIMARY KEY, user_id INTEGER, snapshot TEXT, expires REAL, used INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY, user_id INTEGER, restaurant_id TEXT, items TEXT, total REAL,
  eta_min REAL, placed_at REAL, cancelled INTEGER DEFAULT 0);
"""

@contextmanager
def tx():
    """One serialized write transaction. Commits on success, rolls back on any error."""
    with _lock:
        con = sqlite3.connect(DB_PATH, timeout=10, isolation_level=None)
        con.row_factory = sqlite3.Row
        try:
            con.execute("BEGIN IMMEDIATE")
            yield con
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise
        finally:
            con.close()

def init():
    con = sqlite3.connect(DB_PATH)
    con.executescript(SCHEMA)
    con.close()
