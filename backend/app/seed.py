"""Load the provided dataset into SQLite (idempotent: only seeds an empty restaurants table)."""
from __future__ import annotations

import json

from . import config, db
from .safety import normalize_allergens


def seed(force: bool = False) -> dict:
    db.init_db()
    conn = db.connect()
    existing = conn.execute("SELECT COUNT(*) c FROM restaurants").fetchone()["c"]
    if existing and not force:
        return {"seeded": False, "restaurants": existing}
    restaurants = json.loads((config.DATA_DIR / "restaurants.json").read_text())
    dishes = json.loads((config.DATA_DIR / "dishes.json").read_text())
    with db.tx() as c:
        if force:
            c.execute("DELETE FROM dishes")
            c.execute("DELETE FROM restaurants")
        c.executemany(
            "INSERT INTO restaurants VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            [
                (r["id"], r["name"], r["city"], r["cuisine"], r["description"], r["lat"], r["lng"],
                 r["rating"], r["open_hours"], 1 if r["is_open"] else 0, r["price_band"])
                for r in restaurants
            ],
        )
        c.executemany(
            "INSERT INTO dishes VALUES (?,?,?,?,?,?,?,?,?,?)",
            [
                (d["id"], d["restaurant_id"], d["name"], d["veg_type"], 1 if d["jain_friendly"] else 0,
                 d["spice_level"], db.jdump(normalize_allergens(d["allergens"])), d["price"],
                 d["prep_minutes"], d["rating"])
                for d in dishes
            ],
        )
    return {"seeded": True, "restaurants": len(restaurants), "dishes": len(dishes)}


if __name__ == "__main__":
    print(seed(force=True))
