#!/usr/bin/env python3
"""Record a daily snapshot of the cellar in a SQLite database.

CellarTracker exports show the cellar as it is now. This history lets a
later graph show how the cellar changed.

Input:  inventory.json (from parse_inventory.py)
Output: history.db, one row per wine for each day. A later run on the same
        day replaces the rows of that day.
Exit:   0 recorded, 1 not recorded, 2 bad command line.
"""

import json
import sqlite3
import sys
from contextlib import closing
from datetime import date
from pathlib import Path

import wine_utils  # noqa: F401 - applies TZ before date.today()

# Database column -> inventory.json field.
COLUMNS = {
    "iwine": "iWine",
    "vintage": "Vintage",
    "wine": "Wine",
    "producer": "Producer",
    "type": "Type",
    "varietal": "Varietal",
    "country": "Country",
    "region": "Region",
    "quantity": "Quantity",
    "valuation": "TotalValuation",
    "begin_consume": "BeginConsume",
    "end_consume": "EndConsume",
    "ct_score": "CT",
}


def record(wines: list[dict], db_path: str | Path, day: date) -> int:
    """Replace the snapshot of one day. Returns the number of wines."""
    # An error page from CellarTracker parses to rows with no wine ID. Such a
    # run must not record an empty or false cellar.
    if not wines or not all(str(w.get("iWine", "")).isdigit() for w in wines):
        raise ValueError("the inventory is empty or has a wine with no ID")

    names = ", ".join(COLUMNS)
    marks = ", ".join("?" * (len(COLUMNS) + 1))
    rows = [
        (day.isoformat(), *(wine.get(field) for field in COLUMNS.values()))
        for wine in wines
    ]
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute(
            f"CREATE TABLE IF NOT EXISTS snapshot (day TEXT NOT NULL, {names}, "
            "PRIMARY KEY (day, iwine, vintage))"
        )
        db.execute("DELETE FROM snapshot WHERE day = ?", (day.isoformat(),))
        db.executemany(f"INSERT INTO snapshot (day, {names}) VALUES ({marks})", rows)
    return len(rows)


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("Usage: record_history.py <inventory.json> <history.db>", file=sys.stderr)
        return 2
    try:
        wines = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
        record(wines, argv[2], date.today())
    except (OSError, ValueError, sqlite3.Error) as err:
        print(f"record_history: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
