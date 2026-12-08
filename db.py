"""SQLite storage for wardrobe items and outfit history."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).parent
DATA_DIR = BASE_DIR / "data"
PHOTO_DIR = DATA_DIR / "photos"
DB_PATH = DATA_DIR / "wardrobe.db"

CATEGORIES = [
    "Outerwear", "Blazer / Sport coat", "Suit", "Shirt", "Knitwear",
    "T-shirt / Polo", "Trousers", "Jeans", "Shorts", "Shoes", "Belt", "Tie",
    "Pocket square", "Socks", "Watch", "Bag", "Hat / Scarf / Gloves", "Other",
]
SEASONS = ["Spring", "Summer", "Fall", "Winter"]
CONDITIONS = ["New", "Good", "Worn", "Needs repair"]

ITEM_FIELDS = [
    "name", "category", "subcategory", "brand", "primary_color",
    "secondary_color", "pattern", "material", "fit", "size", "formality",
    "seasons", "condition", "notes", "photo",
]


@contextmanager
def _conn():
    DATA_DIR.mkdir(exist_ok=True)
    PHOTO_DIR.mkdir(exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    try:
        yield con
        con.commit()
    finally:
        con.close()


def init_db():
    with _conn() as con:
        con.execute(
            """CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT, category TEXT, subcategory TEXT, brand TEXT,
                primary_color TEXT, secondary_color TEXT, pattern TEXT,
                material TEXT, fit TEXT, size TEXT, formality INTEGER,
                seasons TEXT, condition TEXT, notes TEXT, photo TEXT,
                created_at TEXT
            )"""
        )
        con.execute(
            """CREATE TABLE IF NOT EXISTS outfits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                worn_on TEXT, occasion TEXT, item_ids TEXT, notes TEXT
            )"""
        )


def _clean(d):
    out = {k: d.get(k) for k in ITEM_FIELDS}
    if isinstance(out.get("seasons"), list):
        out["seasons"] = ", ".join(out["seasons"])
    return out


def add_item(d) -> int:
    row = _clean(d)
    row["created_at"] = datetime.now().isoformat(timespec="seconds")
    cols = ", ".join(row)
    qs = ", ".join("?" for _ in row)
    with _conn() as con:
        cur = con.execute(f"INSERT INTO items ({cols}) VALUES ({qs})", list(row.values()))
        return cur.lastrowid


def update_item(item_id: int, d):
    row = _clean(d)
    sets = ", ".join(f"{k} = ?" for k in row)
    with _conn() as con:
        con.execute(f"UPDATE items SET {sets} WHERE id = ?", [*row.values(), item_id])


def delete_item(item_id: int):
    item = get_item(item_id)
    with _conn() as con:
        con.execute("DELETE FROM items WHERE id = ?", (item_id,))
    if item and item.get("photo"):
        p = BASE_DIR / item["photo"]
        if p.exists():
            p.unlink()


def get_item(item_id: int):
    with _conn() as con:
        r = con.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        return dict(r) if r else None


def list_items():
    with _conn() as con:
        rows = con.execute("SELECT * FROM items ORDER BY category, name").fetchall()
        return [dict(r) for r in rows]


def log_outfit(occasion: str, item_ids, notes: str = ""):
    with _conn() as con:
        con.execute(
            "INSERT INTO outfits (worn_on, occasion, item_ids, notes) VALUES (?, ?, ?, ?)",
            (datetime.now().date().isoformat(), occasion, json.dumps(list(item_ids)), notes),
        )


def recent_outfits(n: int = 10):
    with _conn() as con:
        rows = con.execute("SELECT * FROM outfits ORDER BY id DESC LIMIT ?", (n,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["item_ids"] = json.loads(d["item_ids"] or "[]")
        out.append(d)
    return out


def item_line(it) -> str:
    """Compact one-line description sent to the LLM."""
    parts = [
        f"#{it['id']}", it.get("category") or "", it.get("name") or "",
        f"brand: {it['brand']}" if it.get("brand") else "",
        f"color: {it['primary_color']}" + (f"/{it['secondary_color']}" if it.get("secondary_color") else "")
        if it.get("primary_color") else "",
        f"pattern: {it['pattern']}" if it.get("pattern") else "",
        f"material: {it['material']}" if it.get("material") else "",
        f"fit: {it['fit']}" if it.get("fit") else "",
        f"formality {it['formality']}/5" if it.get("formality") else "",
        f"seasons: {it['seasons']}" if it.get("seasons") else "",
        f"condition: {it['condition']}" if it.get("condition") and it["condition"] != "Good" else "",
        f"notes: {it['notes']}" if it.get("notes") else "",
    ]
    return " | ".join(p for p in parts if p)
