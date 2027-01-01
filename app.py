"""Filament Tracker: a small web app that stores your spools in one database file.

Uses only what ships with Python, so there is nothing extra to install or update.
"""
import json
import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DATA_DIR = Path(os.environ.get("DATA_DIR", "data"))
DB_FILE = DATA_DIR / "filament.db"
PAGE = Path(__file__).parent / "static" / "index.html"
PORT = int(os.environ.get("PORT", "8484"))
LOW_GRAMS = float(os.environ.get("LOW_GRAMS", "150"))
CURRENCY = os.environ.get("CURRENCY", "$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS spools (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  brand TEXT NOT NULL, material TEXT NOT NULL, color_name TEXT NOT NULL,
  hex TEXT NOT NULL, full_g REAL NOT NULL, remaining_g REAL NOT NULL,
  empty_g REAL NOT NULL, price REAL NOT NULL, location TEXT NOT NULL,
  notes TEXT NOT NULL, finished INTEGER NOT NULL DEFAULT 0,
  -- prints up to this id happened before the weight was last set by hand
  weighed_after INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS prints (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  spool_id INTEGER, name TEXT NOT NULL, grams REAL NOT NULL,
  deducted_g REAL NOT NULL, cost REAL NOT NULL, created TEXT NOT NULL,
  spool_label TEXT NOT NULL, hex TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS brands (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL UNIQUE COLLATE NOCASE
);
"""
STARTER_BRANDS = ["Bambu Lab", "eSUN", "Overture", "Polymaker", "Prusament", "Sunlu"]
SPOOL_COLS = ["id", "brand", "material", "color_name", "hex", "full_g", "remaining_g",
              "empty_g", "price", "location", "notes", "finished", "weighed_after"]
PRINT_COLS = ["id", "spool_id", "name", "grams", "deducted_g", "cost", "created",
              "spool_label", "hex"]


class Problem(Exception):
    """Something the person can fix; the message is shown on the page."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def connect():
    db = sqlite3.connect(DB_FILE, timeout=10)
    db.row_factory = sqlite3.Row
    return db


def text(data, key, label, required=False, limit=200):
    value = str(data.get(key) or "").strip()[:limit]
    if required and not value:
        raise Problem(f"{label} is missing.")
    return value


def number(data, key, label, low=0.0, high=100000.0):
    try:
        value = float(data.get(key))
    except (TypeError, ValueError):
        raise Problem(f"{label} needs to be a number.") from None
    if not low <= value <= high:  # also rejects NaN
        raise Problem(f"{label} needs to be between {low:g} and {high:g}.")
    return round(value, 2)


def colour(data):
    value = str(data.get("hex") or "")
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        raise Problem("Pick a colour for the spool.")
    return value.lower()


def read_spool(data):
    spool = {
        "brand": text(data, "brand", "Brand", True),
        "material": text(data, "material", "Material", True),
        "color_name": text(data, "color_name", "Colour name", True),
        "hex": colour(data),
        "full_g": number(data, "full_g", "Filament when full", low=1),
        "remaining_g": number(data, "remaining_g", "Filament left"),
        "empty_g": number(data, "empty_g", "Empty spool weight"),
        "price": number(data, "price", "Price"),
        "location": text(data, "location", "Location"),
        "notes": text(data, "notes", "Notes", limit=2000),
    }
    if spool["remaining_g"] > spool["full_g"]:
        raise Problem("Filament left can't be more than the spool held when full.")
    return spool


def find_spool(db, spool_id):
    row = db.execute("SELECT * FROM spools WHERE id=?", (spool_id,)).fetchone()
    if not row:
        raise Problem("That spool no longer exists.", 404)
    return row


def list_brand(db, name):
    """Add a brand to the list if it's new, and return it spelled the way the list has it."""
    db.execute("INSERT OR IGNORE INTO brands (name) VALUES (?)", (name,))
    return db.execute("SELECT name FROM brands WHERE name=?", (name,)).fetchone()[0]


def set_up_database():
    with closing(connect()) as db, db:
        db.executescript(SCHEMA)
        if db.execute("PRAGMA user_version").fetchone()[0] < 1:
            # First run with a brand list: start with what the spools already use.
            used = [r[0] for r in db.execute("SELECT DISTINCT brand FROM spools ORDER BY id")]
            for name in used + STARTER_BRANDS:
                list_brand(db, name)
            db.execute("PRAGMA user_version=1")


def last_print_id(db):
    return db.execute("SELECT COALESCE(MAX(id),0) FROM prints").fetchone()[0]


# ---------- what the page can ask for ----------

def get_state(db, _id, _data):
    return {
        "spools": [dict(r) for r in db.execute("SELECT * FROM spools ORDER BY id DESC")],
        "prints": [dict(r) for r in db.execute("SELECT * FROM prints ORDER BY id DESC")],
        "brands": [dict(r) for r in db.execute(
            "SELECT id, name, (SELECT COUNT(*) FROM spools WHERE brand=name COLLATE NOCASE)"
            " AS spools FROM brands ORDER BY name")],
        "low_grams": LOW_GRAMS, "currency": CURRENCY,
    }


def get_summary(db, _id, _data):
    """Compact totals, handy for Home Assistant."""
    active = [dict(r) for r in db.execute("SELECT * FROM spools WHERE finished=0")]
    low = [s for s in active if s["remaining_g"] <= LOW_GRAMS]
    return {
        "spools": len(active),
        "remaining_kg": round(sum(s["remaining_g"] for s in active) / 1000, 2),
        "low_count": len(low),
        "low_spools": [f'{s["brand"]} {s["material"]} {s["color_name"]}' for s in low],
    }


def add_spool(db, _id, data):
    s = read_spool(data)
    s["brand"] = list_brand(db, s["brand"])
    s["weighed_after"] = last_print_id(db)
    cur = db.execute(f"INSERT INTO spools ({','.join(s)}) VALUES ({','.join('?' * len(s))})",
                     list(s.values()))
    return {"id": cur.lastrowid}


def edit_spool(db, spool_id, data):
    old = find_spool(db, spool_id)
    s = read_spool(data)
    if s["brand"] != old["brand"]:
        s["brand"] = list_brand(db, s["brand"])
    if s["remaining_g"] != old["remaining_g"]:
        s["weighed_after"] = last_print_id(db)
    db.execute(f"UPDATE spools SET {','.join(k + '=?' for k in s)} WHERE id=?",
               [*s.values(), spool_id])
    return {}


def weigh_spool(db, spool_id, data):
    spool = find_spool(db, spool_id)
    left = round(number(data, "scale_g", "Scale reading") - spool["empty_g"], 2)
    if left < 0:
        raise Problem(f'That is lighter than the empty spool ({spool["empty_g"]:g} g). '
                      "Check the empty spool weight under Edit.")
    if left > spool["full_g"]:
        raise Problem(f'That works out to {left:g} g of filament, more than the '
                      f'{spool["full_g"]:g} g spool held. Check the empty spool weight under Edit.')
    db.execute("UPDATE spools SET remaining_g=?, weighed_after=? WHERE id=?",
               (left, last_print_id(db), spool_id))
    return {"remaining_g": left}


def finish_spool(db, spool_id, data):
    find_spool(db, spool_id)
    db.execute("UPDATE spools SET finished=? WHERE id=?",
               (1 if data.get("finished") else 0, spool_id))
    return {}


def delete_spool(db, spool_id, _data):
    find_spool(db, spool_id)
    db.execute("UPDATE prints SET spool_id=NULL WHERE spool_id=?", (spool_id,))
    db.execute("DELETE FROM spools WHERE id=?", (spool_id,))
    return {}


def add_print(db, _id, data):
    name = text(data, "name", "Print name") or "Untitled print"
    used = data.get("used")
    if not isinstance(used, list) or not used or not all(isinstance(u, dict) for u in used):
        raise Problem("Choose at least one spool.")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for item in used:
        spool = find_spool(db, item.get("spool_id"))
        grams = number(item, "grams", "Grams used", low=0.01)
        deducted = min(grams, spool["remaining_g"])
        db.execute("UPDATE spools SET remaining_g=? WHERE id=?",
                   (round(spool["remaining_g"] - deducted, 2), spool["id"]))
        db.execute(
            "INSERT INTO prints (spool_id,name,grams,deducted_g,cost,created,spool_label,hex)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (spool["id"], name, grams, deducted,
             round(grams * spool["price"] / spool["full_g"], 2), now,
             f'{spool["brand"]} {spool["material"]} {spool["color_name"]}', spool["hex"]))
    return {}


def delete_print(db, print_id, _data):
    row = db.execute("SELECT * FROM prints WHERE id=?", (print_id,)).fetchone()
    if not row:
        raise Problem("That print was already removed.", 404)
    # Put the filament back, unless the spool was weighed since (the scale is right).
    db.execute("UPDATE spools SET remaining_g=MIN(full_g, ROUND(remaining_g+?,2))"
               " WHERE id=? AND weighed_after<?",
               (row["deducted_g"], row["spool_id"], print_id))
    db.execute("DELETE FROM prints WHERE id=?", (print_id,))
    return {}


def find_brand(db, brand_id):
    row = db.execute("SELECT * FROM brands WHERE id=?", (brand_id,)).fetchone()
    if not row:
        raise Problem("That brand is no longer in the list.", 404)
    return row


def add_brand(db, _id, data):
    name = text(data, "name", "Brand name", True)
    if db.execute("SELECT 1 FROM brands WHERE name=?", (name,)).fetchone():
        raise Problem(f"{name} is already in the list.")
    list_brand(db, name)
    return {}


def rename_brand(db, brand_id, data):
    """Rename a brand everywhere. With merge set, it joins a brand that already exists."""
    old = find_brand(db, brand_id)["name"]
    name = text(data, "name", "Brand name", True)
    other = db.execute("SELECT * FROM brands WHERE name=? AND id<>?", (name, brand_id)).fetchone()
    if other and not data.get("merge"):
        raise Problem(f'{other["name"]} is already in the list.', 409)
    if other:
        name = other["name"]
        db.execute("DELETE FROM brands WHERE id=?", (brand_id,))
    else:
        db.execute("UPDATE brands SET name=? WHERE id=?", (name, brand_id))
    for spool in db.execute("SELECT id, brand FROM spools WHERE brand=? COLLATE NOCASE",
                            (old,)).fetchall():
        start = spool["brand"] + " "
        db.execute("UPDATE prints SET spool_label=? || substr(spool_label,?)"
                   " WHERE spool_id=? AND substr(spool_label,1,?)=?",
                   (name + " ", len(start) + 1, spool["id"], len(start), start))
        db.execute("UPDATE spools SET brand=? WHERE id=?", (name, spool["id"]))
    return {}


def delete_brand(db, brand_id, _data):
    """Takes the brand off the list only; spools that use it keep their brand."""
    find_brand(db, brand_id)
    db.execute("DELETE FROM brands WHERE id=?", (brand_id,))
    return {}


def get_backup(db, _id, _data):
    state = get_state(db, None, None)
    return {"filament_tracker_backup": 1, "spools": state["spools"], "prints": state["prints"],
            "brands": [b["name"] for b in state["brands"]]}


def restore_backup(db, _id, data):
    if data.get("filament_tracker_backup") != 1:
        raise Problem("That file isn't a Filament Tracker backup.")
    try:
        db.execute("DELETE FROM prints")
        db.execute("DELETE FROM spools")
        for table, cols in (("spools", SPOOL_COLS), ("prints", PRINT_COLS)):
            for row in data[table]:
                colour(row)
                for key in cols:
                    if key == "id" or key.endswith("_g") or key in (
                            "grams", "price", "cost", "finished", "weighed_after"):
                        number(row, key, key, high=1e12)
                db.execute(f"INSERT INTO {table} ({','.join(cols)})"
                           f" VALUES ({','.join('?' * len(cols))})", [row[c] for c in cols])
        if "brands" in data:
            db.execute("DELETE FROM brands")
            for name in data["brands"]:
                list_brand(db, text({"name": name}, "name", "Brand name", True))
        else:  # a backup from before the brand list existed
            for row in data["spools"]:
                list_brand(db, row["brand"])
    except (KeyError, TypeError, AttributeError, sqlite3.Error, Problem):
        raise Problem("That backup file is damaged, so nothing was changed.") from None
    return {}


ROUTES = [
    ("GET", r"/api/state", get_state),
    ("GET", r"/api/summary", get_summary),
    ("GET", r"/api/backup", get_backup),
    ("POST", r"/api/restore", restore_backup),
    ("POST", r"/api/spools", add_spool),
    ("PUT", r"/api/spools/(\d+)", edit_spool),
    ("POST", r"/api/spools/(\d+)/weigh", weigh_spool),
    ("POST", r"/api/spools/(\d+)/finish", finish_spool),
    ("DELETE", r"/api/spools/(\d+)", delete_spool),
    ("POST", r"/api/prints", add_print),
    ("DELETE", r"/api/prints/(\d+)", delete_print),
    ("POST", r"/api/brands", add_brand),
    ("PUT", r"/api/brands/(\d+)", rename_brand),
    ("DELETE", r"/api/brands/(\d+)", delete_brand),
]


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, body, kind="application/json", extra=None):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def handle_request(self):
        path = self.path.split("?")[0]
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if size > 20_000_000:
                self.close_connection = True
                raise Problem("That file is too large.", 413)
            raw = self.rfile.read(size)
            if self.command == "GET" and path == "/":
                return self.reply(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            for method, pattern, action in ROUTES:
                match = re.fullmatch(pattern, path)
                if not match or method != self.command:
                    continue
                data = {}
                if method != "GET":
                    # Stops other websites from quietly sending changes to this app.
                    if self.headers.get("Content-Type") != "application/json":
                        raise Problem("Changes must be sent as JSON.", 415)
                    try:
                        data = json.loads(raw or b"{}")
                    except ValueError:
                        raise Problem("That file or request isn't valid JSON.") from None
                    if not isinstance(data, dict):
                        raise Problem("Unexpected data.")
                item_id = int(match[1]) if match.groups() else None
                # Everything in one request is saved together, or not at all.
                with closing(connect()) as db, db:
                    if method != "GET":
                        db.execute("BEGIN IMMEDIATE")
                    result = action(db, item_id, data)
                extra = None
                if path == "/api/backup":
                    day = datetime.now().strftime("%Y-%m-%d")
                    extra = {"Content-Disposition":
                             f'attachment; filename="filament-backup-{day}.json"'}
                return self.reply(200, result, extra=extra)
            raise Problem("Not found.", 404)
        except Problem as err:
            self.reply(err.status, {"error": str(err)})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as err:  # keep running, and leave a trace in the Docker logs
            print(f"Unexpected error on {self.command} {path}: {err!r}", flush=True)
            self.reply(500, {"error": "Something went wrong. The Docker logs have details."})

    do_GET = do_POST = do_PUT = do_DELETE = handle_request

    def log_message(self, *_args):
        pass


def drop_admin_rights():
    """In Docker: hand the data folder to an ordinary user, then carry on as that user."""
    if not hasattr(os, "getuid") or os.getuid() != 0 or "PUID" not in os.environ:
        return
    uid, gid = int(os.environ["PUID"]), int(os.environ.get("PGID", "100"))
    for path in [DATA_DIR, *DATA_DIR.glob("filament.db*")]:
        try:
            os.chown(path, uid, gid)
        except OSError as err:  # some network drives don't allow it
            print(f"Couldn't change the owner of {path}: {err}", flush=True)
    os.setgroups([])
    os.setgid(gid)
    os.setuid(uid)


if __name__ == "__main__":
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    drop_admin_rights()
    set_up_database()
    print(f"Filament Tracker is running on port {PORT}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
