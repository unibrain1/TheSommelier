#!/usr/bin/env python3
"""Build cellar.json, the cellar counts and lists that the site pages show.

Input:  inventory.json and plan.json paths (positional arguments)
Output: the JSON to stdout. A missing file or bad JSON gives no output and a
non-zero exit. So does a plan with no allWeeks list or no changelogHistory.

The file is public, as plan.json is. It holds wine names, counts and years,
and no location, value or price.
"""

import argparse
import json
import sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from generate_plan import plan_key
from wine_utils import CURRENT_YEAR

CHANGE_DAYS = 7


def build_due(inventory: list[dict], weeks: list[dict], year: int) -> dict:
    """Return the bottles with a window that ends in one of the next two years.

    There is one row for each vintage and name. Only the inventory rows in the
    two years count. Their quantities are added, and the row shows the earliest
    of their end years.
    """
    planned: dict[str, list[dict]] = {}
    for w in weeks:
        planned.setdefault(plan_key(w), []).append(
            {"week": w["week"], "date": w["date"]}
        )

    rows: dict[str, dict] = {}
    for wine in inventory:
        end = wine["EndConsume"]
        if end is None or not year < end <= year + 2:
            continue
        # The same text as make_entry() in generate_plan.py, so the keys match.
        identity = {"vintage": str(wine["Vintage"]), "name": wine["Wine"]}
        row = rows.setdefault(
            plan_key(identity), {**identity, "quantity": 0, "end": end}
        )
        row["quantity"] += wine["Quantity"]
        row["end"] = min(row["end"], end)

    for key, row in rows.items():
        row["weeks"] = planned.get(key, [])
        row["unplanned"] = max(row["quantity"] - len(row["weeks"]), 0)

    return {
        "years": [year + 1, year + 2],
        "bottles": sum(row["quantity"] for row in rows.values()),
        "wines": sorted(
            rows.values(), key=lambda r: (r["end"], r["name"], r["vintage"])
        ),
    }


def build_changes(history: list[dict], weeks: list[dict], today: date) -> dict:
    """Return the wines that entered or left the plan in the last 7 days.

    A move is one removed and one added record, so its net is zero and it does
    not count.
    """
    since = (today - timedelta(days=CHANGE_DAYS - 1)).isoformat()
    net: Counter[str] = Counter()
    for entry in history:
        if entry["date"] < since:
            continue
        for change in entry["changes"]:
            kind = change["type"]
            label = change["description"].removesuffix(f" {kind}")
            if kind == "added":
                net[label] += 1
            elif kind == "removed":
                net[label] -= 1

    # The earlier count, `count - net`, can be below zero: diff_plans() records a
    # week that passed only as part of a move, so two additions can leave a count of one.
    # The same label as diff_plans() in generate_plan.py.
    count = Counter(f"{w['vintage']} {w['name']}" for w in weeks)
    return {
        "since": since,
        "entered": sorted(k for k in net if count[k] and count[k] - net[k] <= 0),
        "left": sorted(k for k in net if not count[k] and count[k] - net[k] > 0),
    }


def build_page_data(
    inventory: list[dict],
    plan: dict,
    today: date | None = None,
    year: int = CURRENT_YEAR,
) -> dict:
    """Return the content of cellar.json."""
    weeks = plan["allWeeks"]
    # An empty object or empty string would mark each due wine as not planned, with no error.
    if not isinstance(weeks, list):
        raise ValueError("plan.json: allWeeks is not a list")
    return {
        "held": sum(wine["Quantity"] for wine in inventory),
        "due": build_due(inventory, weeks, year),
        "changes": build_changes(
            plan["changelogHistory"], weeks, today or date.today()
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Output cellar.json for the site.")
    parser.add_argument("inventory_json", help="Path to inventory.json")
    parser.add_argument("plan_json", help="Path to plan.json")
    args = parser.parse_args()

    inventory = json.loads(Path(args.inventory_json).read_text(encoding="utf-8"))
    plan = json.loads(Path(args.plan_json).read_text(encoding="utf-8"))
    # An empty object would give a count of 0, not an error.
    if not isinstance(inventory, list) or not inventory:
        sys.exit("Error: the inventory is not a list of wines, or it is empty")

    # The whole text is built before the print, so an error leaves no output.
    print(json.dumps(build_page_data(inventory, plan), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
