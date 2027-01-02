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
STATIC = Path(__file__).parent / "static"
FILES = {"/": ("index.html", "text/html; charset=utf-8"),
         "/qrcode.js": ("qrcode.js", "text/javascript; charset=utf-8"),
         "/rounded-500.woff2": ("rounded-500.woff2", "font/woff2"),
         "/rounded-800.woff2": ("rounded-800.woff2", "font/woff2")}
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
CREATE TABLE IF NOT EXISTS materials (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL UNIQUE COLLATE NOCASE
);
CREATE TABLE IF NOT EXISTS locations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL UNIQUE COLLATE NOCASE
);
-- empty spools by manufacturer, such as "Bambu Lab" + "Reusable plastic"
CREATE TABLE IF NOT EXISTS spool_types (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  brand TEXT NOT NULL COLLATE NOCASE, name TEXT NOT NULL COLLATE NOCASE,
  empty_g REAL NOT NULL, UNIQUE (brand, name)
);
"""

# The lists managed under Settings: table name -> (spool column, wording, starting entries)
LISTS = {
    "brands": ("brand", "Brand",
               ["Bambu Lab", "eSUN", "Overture", "Polymaker", "Prusament", "Sunlu"]),
    "materials": ("material", "Material",
                  ["PLA", "PLA Matte", "PLA Silk", "PETG", "ABS", "ASA", "TPU", "PC", "PA",
                   "PLA-CF", "PETG-CF", "Support"]),
    "locations": ("location", "Location",
                  ["AMS slot 1", "AMS slot 2", "AMS slot 3", "AMS slot 4", "External spool",
                   "Shelf", "Dry box"]),
}
SPOOL_COLS = ["id", "brand", "material", "color_name", "hex", "full_g", "remaining_g",
              "empty_g", "price", "location", "notes", "finished", "weighed_after", "type_id", "colors"]
PRINT_COLS = ["id", "spool_id", "name", "grams", "deducted_g", "cost", "created",
              "spool_label", "hex", "colors"]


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


def colours(data):
    """One or more colours as text, such as "#ff0000,#0000ff". The first is the main one."""
    given = str(data.get("colors") or data.get("hex") or "").split(",")
    if len(given) > 8:
        raise Problem("A spool can have up to 8 colours.")
    return ",".join(colour({"hex": value}) for value in given)


def read_spool(data):
    spool = {
        "brand": text(data, "brand", "Brand", True),
        "material": text(data, "material", "Material", True),
        "color_name": text(data, "color_name", "Colour name", True),
        "colors": colours(data),
        "full_g": number(data, "full_g", "Filament when full", low=1),
        "remaining_g": number(data, "remaining_g", "Filament left"),
        "empty_g": number(data, "empty_g", "Empty spool weight"),
        "price": number(data, "price", "Price"),
        "location": text(data, "location", "Location"),
        "notes": text(data, "notes", "Notes", limit=2000),
    }
    spool["hex"] = spool["colors"].split(",")[0]
    if spool["remaining_g"] > spool["full_g"]:
        raise Problem("Filament left can't be more than the spool held when full.")
    return spool


def find_spool(db, spool_id):
    row = db.execute("SELECT * FROM spools WHERE id=?", (spool_id,)).fetchone()
    if not row:
        raise Problem("That spool no longer exists.", 404)
    return row


def list_name(db, table, name):
    """Add a name to a list if it's new, and return it spelled the way the list has it."""
    if not name:  # a spool doesn't have to have a location
        return ""
    db.execute(f"INSERT OR IGNORE INTO {table} (name) VALUES (?)", (name,))
    return db.execute(f"SELECT name FROM {table} WHERE name=?", (name,)).fetchone()[0]


def list_type_brands(db):
    """Spool types are shown under their brand, so that brand has to be in the list."""
    for row in db.execute("SELECT DISTINCT brand FROM spool_types").fetchall():
        list_name(db, "brands", row["brand"])


def set_up_database():
    with closing(connect()) as db, db:
        db.executescript(SCHEMA)
        # Columns added since the first version
        for table, column, kind in (("spools", "type_id", "INTEGER"), ("spools", "colors", "TEXT"),
                                    ("prints", "colors", "TEXT")):
            if column not in [r["name"] for r in db.execute(f"PRAGMA table_info({table})")]:
                db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
                if column == "colors":
                    db.execute(f"UPDATE {table} SET colors=hex")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        # Each list is filled once, starting with what the spools already use.
        for step, (table, (column, _, starters)) in enumerate(LISTS.items(), 1):
            if version < step:
                used = [r[0] for r in db.execute(f"SELECT {column} FROM spools ORDER BY id")]
                for name in used + starters:
                    list_name(db, table, name)
        db.execute(f"PRAGMA user_version={len(LISTS)}")
        list_type_brands(db)


def last_print_id(db):
    return db.execute("SELECT COALESCE(MAX(id),0) FROM prints").fetchone()[0]


# ---------- what the page can ask for ----------

def get_state(db, _id, _data):
    return {
        "spools": [dict(r) for r in db.execute("SELECT * FROM spools ORDER BY id DESC")],
        "prints": [dict(r) for r in db.execute("SELECT * FROM prints ORDER BY id DESC")],
        **{table: [dict(r) for r in db.execute(
            f"SELECT id, name, (SELECT COUNT(*) FROM spools WHERE {column}=name COLLATE NOCASE)"
            f" AS spools FROM {table} ORDER BY name")] for table, (column, *_) in LISTS.items()},
        "spool_types": [dict(r) for r in db.execute(
            "SELECT *, (SELECT COUNT(*) FROM spools WHERE type_id=spool_types.id) AS spools"
            " FROM spool_types ORDER BY brand, name")],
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


def create_type(db, brand, name, empty_g):
    brand = list_name(db, "brands", brand)
    if db.execute("SELECT 1 FROM spool_types WHERE brand=? AND name=?", (brand, name)).fetchone():
        raise Problem(f"{brand} already has a spool type called {name}.")
    return db.execute("INSERT INTO spool_types (brand, name, empty_g) VALUES (?,?,?)",
                      (brand, name, empty_g)).lastrowid


def chosen_type(db, spool, data):
    """The spool type picked on the form, which may be a new one to add."""
    if data.get("type_id") == "new":
        name = text(data, "new_type", "New spool type name", True)
        empty = number(data, "empty_g", "Empty spool weight", low=1)
        return create_type(db, spool["brand"], name, empty)
    row = db.execute("SELECT id FROM spool_types WHERE id=? AND brand=?",
                     (data.get("type_id"), spool["brand"])).fetchone()
    return row[0] if row else None


def add_spool(db, _id, data):
    s = read_spool(data)
    for table, (column, *_) in LISTS.items():
        s[column] = list_name(db, table, s[column])
    s["type_id"] = chosen_type(db, s, data)
    s["weighed_after"] = last_print_id(db)
    cur = db.execute(f"INSERT INTO spools ({','.join(s)}) VALUES ({','.join('?' * len(s))})",
                     list(s.values()))
    return {"id": cur.lastrowid}


def edit_spool(db, spool_id, data):
    old = find_spool(db, spool_id)
    s = read_spool(data)
    for table, (column, *_) in LISTS.items():
        if s[column] != old[column]:
            s[column] = list_name(db, table, s[column])
    if "type_id" in data:
        s["type_id"] = chosen_type(db, s, data)
    if s["remaining_g"] != old["remaining_g"]:
        s["weighed_after"] = last_print_id(db)
    db.execute(f"UPDATE spools SET {','.join(k + '=?' for k in s)} WHERE id=?",
               [*s.values(), spool_id])
    return {}


def weigh_spool(db, spool_id, data):
    """Total weight on the scale, minus the empty spool, is the filament left."""
    spool = find_spool(db, spool_id)
    total = number(data, "scale_g", "Total weight")
    empty = number(data, "empty_g", "Empty spool weight") if "empty_g" in data else spool["empty_g"]
    left = round(total - empty, 2)
    if left < 0:
        raise Problem(f"The total is lighter than the empty spool ({empty:g} g). "
                      "Check both weights.")
    if left > spool["full_g"]:
        raise Problem(f'That works out to {left:g} g of filament, more than the '
                      f'{spool["full_g"]:g} g spool held. Check both weights.')
    db.execute("UPDATE spools SET remaining_g=?, empty_g=?, weighed_after=? WHERE id=?",
               (left, empty, last_print_id(db), spool_id))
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
            "INSERT INTO prints (spool_id,name,grams,deducted_g,cost,created,spool_label,hex,colors)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (spool["id"], name, grams, deducted,
             round(grams * spool["price"] / spool["full_g"], 2), now,
             f'{spool["brand"]} {spool["material"]} {spool["color_name"]}', spool["hex"],
             spool["colors"]))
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


def move_types(db, old_brand, new_brand):
    """Carry spool types over when a brand is renamed or combined with another."""
    for row in db.execute("SELECT * FROM spool_types WHERE brand=?", (old_brand,)).fetchall():
        twin = db.execute("SELECT id FROM spool_types WHERE brand=? AND name=? AND id<>?",
                          (new_brand, row["name"], row["id"])).fetchone()
        if twin:
            db.execute("UPDATE spools SET type_id=? WHERE type_id=?", (twin["id"], row["id"]))
            db.execute("DELETE FROM spool_types WHERE id=?", (row["id"],))
        else:
            db.execute("UPDATE spool_types SET brand=? WHERE id=?", (new_brand, row["id"]))


def find_type(db, type_id):
    row = db.execute("SELECT * FROM spool_types WHERE id=?", (type_id,)).fetchone()
    if not row:
        raise Problem("That spool type is no longer in the list.", 404)
    return row


def add_type(db, _id, data):
    create_type(db, text(data, "brand", "Brand", True), text(data, "name", "Spool type", True),
                number(data, "empty_g", "Empty weight", low=1))
    return {}


def edit_type(db, type_id, data):
    old = find_type(db, type_id)
    name = text(data, "name", "Spool type", True)
    empty = number(data, "empty_g", "Empty weight", low=1)
    if db.execute("SELECT 1 FROM spool_types WHERE brand=? AND name=? AND id<>?",
                  (old["brand"], name, type_id)).fetchone():
        raise Problem(f'{old["brand"]} already has a spool type called {name}.')
    db.execute("UPDATE spool_types SET name=?, empty_g=? WHERE id=?", (name, empty, type_id))
    # Spools given their own weight while weighing keep it; the rest follow the type.
    db.execute("UPDATE spools SET empty_g=? WHERE type_id=? AND empty_g=?",
               (empty, type_id, old["empty_g"]))
    return {}


def delete_type(db, type_id, _data):
    """Spools that use it keep their empty weight."""
    find_type(db, type_id)
    db.execute("UPDATE spools SET type_id=NULL WHERE type_id=?", (type_id,))
    db.execute("DELETE FROM spool_types WHERE id=?", (type_id,))
    return {}


def list_actions(table):
    """The add, rename and remove actions for one of the lists under Settings."""
    column, word, _ = LISTS[table]

    def find(db, item_id):
        row = db.execute(f"SELECT * FROM {table} WHERE id=?", (item_id,)).fetchone()
        if not row:
            raise Problem(f"That {word.lower()} is no longer in the list.", 404)
        return row

    def add(db, _id, data):
        name = text(data, "name", f"{word} name", True)
        if db.execute(f"SELECT 1 FROM {table} WHERE name=?", (name,)).fetchone():
            raise Problem(f"{name} is already in the list.")
        list_name(db, table, name)
        return {}

    def rename(db, item_id, data):
        """Rename everywhere. With merge set, it joins an entry that already exists."""
        old = find(db, item_id)["name"]
        name = text(data, "name", f"{word} name", True)
        other = db.execute(f"SELECT * FROM {table} WHERE name=? AND id<>?",
                           (name, item_id)).fetchone()
        if other and not data.get("merge"):
            raise Problem(f'{other["name"]} is already in the list.', 409)
        if other:
            name = other["name"]
            db.execute(f"DELETE FROM {table} WHERE id=?", (item_id,))
        else:
            db.execute(f"UPDATE {table} SET name=? WHERE id=?", (name, item_id))
        for row in db.execute(f"SELECT * FROM spools WHERE {column}=? COLLATE NOCASE",
                              (old,)).fetchall():
            # Print history shows "brand material colour", so update the start of that too.
            before = dict(row)
            after = {**before, column: name}
            start, new_start = (f'{s["brand"]} {s["material"]} ' for s in (before, after))
            db.execute("UPDATE prints SET spool_label=? || substr(spool_label,?)"
                       " WHERE spool_id=? AND substr(spool_label,1,?)=?",
                       (new_start, len(start) + 1, row["id"], len(start), start))
            db.execute(f"UPDATE spools SET {column}=? WHERE id=?", (name, row["id"]))
        if table == "brands":
            move_types(db, old, name)
        return {}

    def remove(db, item_id, _data):
        """Takes it off the list only; spools that use it are left as they are."""
        name = find(db, item_id)["name"]
        if table == "brands":  # its spool types go too; spools keep their empty weight
            for row in db.execute("SELECT id FROM spool_types WHERE brand=?", (name,)).fetchall():
                delete_type(db, row["id"], None)
        db.execute(f"DELETE FROM {table} WHERE id=?", (item_id,))
        return {}

    return [("POST", f"/api/{table}", add),
            ("PUT", rf"/api/{table}/(\d+)", rename),
            ("DELETE", rf"/api/{table}/(\d+)", remove)]


def get_backup(db, _id, _data):
    state = get_state(db, None, None)
    return {"filament_tracker_backup": 1, "spools": state["spools"], "prints": state["prints"],
            "spool_types": [{k: t[k] for k in ("id", "brand", "name", "empty_g")}
                            for t in state["spool_types"]],
            **{table: [row["name"] for row in state[table]] for table in LISTS}}


def restore_backup(db, _id, data):
    if data.get("filament_tracker_backup") != 1:
        raise Problem("That file isn't a Filament Tracker backup.")
    try:
        db.execute("DELETE FROM prints")
        db.execute("DELETE FROM spools")
        for table, cols in (("spools", SPOOL_COLS), ("prints", PRINT_COLS)):
            for row in data[table]:
                colour(row)
                row["colors"] = colours(row)  # missing in older backups
                for key in cols:
                    if key == "id" or key.endswith("_g") or key in (
                            "grams", "price", "cost", "finished", "weighed_after"):
                        number(row, key, key, high=1e12)
                db.execute(f"INSERT INTO {table} ({','.join(cols)})"
                           f" VALUES ({','.join('?' * len(cols))})", [row.get(c) if c == "type_id" else row[c] for c in cols])
        if "spool_types" in data:
            db.execute("DELETE FROM spool_types")
            for row in data["spool_types"]:
                db.execute("INSERT INTO spool_types (id, brand, name, empty_g) VALUES (?,?,?,?)",
                           (int(number(row, "id", "id", low=1, high=1e12)),
                            text(row, "brand", "Brand", True), text(row, "name", "Name", True),
                            number(row, "empty_g", "Empty weight", low=1)))
        db.execute("UPDATE spools SET type_id=NULL"
                   " WHERE type_id NOT IN (SELECT id FROM spool_types)")
        for table, (column, word, _) in LISTS.items():
            if table in data:
                db.execute(f"DELETE FROM {table}")
                for name in data[table]:
                    list_name(db, table, text({"name": name}, "name", word, True))
            else:  # a backup from before this list existed
                for row in data["spools"]:
                    list_name(db, table, row[column])
        list_type_brands(db)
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
    *list_actions("brands"),
    *list_actions("materials"),
    *list_actions("locations"),
    ("POST", r"/api/spool_types", add_type),
    ("PUT", r"/api/spool_types/(\d+)", edit_type),
    ("DELETE", r"/api/spool_types/(\d+)", delete_type),
]


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, body, kind="application/json", extra=None):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control",
                         "max-age=604800" if kind == "font/woff2" else "no-store")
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
            if self.command == "GET" and path in FILES:
                name, kind = FILES[path]
                return self.reply(200, (STATIC / name).read_bytes(), kind)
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
