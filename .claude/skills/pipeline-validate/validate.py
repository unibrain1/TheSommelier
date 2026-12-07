"""Check the JSON files of the last pipeline run in data/ and site/."""

import json
import sys
import time
from pathlib import Path

PLAN_KEYS = ["allWeeks", "quarterInfo", "changelog"]
errors: list[str] = []


def load(name: str, keys: list[str]):
    path = Path(name)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        errors.append(f"{name}: {exc}")
        return None
    age = (time.time() - path.stat().st_mtime) / 3600
    print(f"{name}: read, {age:.1f}h old")
    if not data:
        errors.append(f"{name}: empty")
    errors.extend(f"{name}: no key {k}" for k in keys if k not in data)
    return data


load("data/inventory.json", [])
load("site/report.json", [])
load("data/plan.json", PLAN_KEYS)
plan = load("site/plan.json", PLAN_KEYS)
if plan and "allWeeks" in plan:
    weeks = plan["allWeeks"]
    if len(weeks) != 52:
        errors.append(f"site/plan.json: {len(weeks)} weeks, expected 52")
    if weeks:
        missing = sum(1 for w in weeks if not w.get("note"))
        print(f"Weeks {weeks[0]['date']} to {weeks[-1]['date']}, {missing} no note")

# With the menu feature off, the pipeline removes data/menu.json.
if Path("data/menu.json").exists():
    load("data/menu.json", [])
    load("site/pairing_suggestions.json", ["suggestions"])
else:
    print("No data/menu.json: menu feature is off, pairing files not checked")

for error in errors:
    print(f"FAIL {error}", file=sys.stderr)
sys.exit(1 if errors else 0)
