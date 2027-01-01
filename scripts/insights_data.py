#!/usr/bin/env python3
"""Build insights.json, the data of the Cellar Insights page.

Usage:  insights_data.py BOTTLES_TSV INVENTORY_TSV
Input:  the CellarTracker exports Table=Bottles (one row for each bottle, past
        and present) and Table=Inventory (one row for each bottle held).
Output: the JSON to stdout. These give no output and a non-zero exit:
          - a missing file or a missing column
          - a Bottles export with no rows, when the Inventory export has rows
          - an invalid CELLAR_HISTORY_START
          - a row with more or fewer cells than the header (a blank line is
            skipped)
          - a date that is not M/D/YYYY, or is before 1900, when both exports
            have rows
        A blank date is valid. A removed bottle with no consumption date counts
        as held from its purchase date. A bottle with no purchase date is not
        in the history of bottles held or bought. When both exports have
        rows, stderr gets a warning for each of these two cases, with the
        number of bottles. A bottle in both cases is in the second one only.

The file is public. It holds counts, the names of grapes, regions and
producers, and the total estimated value. It holds no wine name, location,
bin, price or store.

When the Inventory export has no rows, the output is exactly {"schema": 1, "empty": true}.
Otherwise it has these keys. Each count is an integer of 0 or more. Each date
is an ISO text (YYYY-MM-DD). A blank grape, region or producer is "Unknown".

  schema       1
  today        date of the run
  start        first date of the history
  opening      bottles held on the start date that do not count as bought.
               0 when CELLAR_HISTORY_START is not set
  stats
    bottles    rows of the inventory, pending included
    pending    bottles bought but not delivered
    value      total estimated value, a whole number
    valued     bottles that have a value
    drunk_12m  bottles drunk in the last 365 days, inside the history (after
               CELLAR_HISTORY_START when it is set)
    due_soon   bottles with a window that ends in one of the next two years
  types        [{name, bottles}], bottles held now. The names are Red, White,
               Rosé, Sparkling and Other, in this order, with no zero
  grape        {name, bottles, share}, the most common grape. share is a
               whole percentage of stats.bottles
  history      bottles held at the start, at each month end, and today
    dates      [date]. One date only when start is today
    bottles    [count], one for each date
    types      [{name, values}], one value for each date. The names come from
               the same list as in types, in the same order, with no series of
               zeros only. A type held earlier and not now is here, but not in
               types
    regions    [{name, values}], with the names and the order of regions
  regions      [{name, bottles}], bottles held now. The three regions with the
               largest sum of bottles held over all history dates, then Other
               when it has a bottle in the history or now. bottles can be 0
  flow         {years, bought, removed}, three lists of one length
  drunk
    total      bottles drunk at home, in a restaurant or with friends
    years      [year], the same as flow.years
    types      [{name, values}], one value for each year. Can be empty
    months     [[12 counts]], one row for each year, January first
  windows      bottles held now by the last year of their drinking window
    labels     [text], 12 of them: this year or earlier, each of the next nine
               years, later, and no window
    bottles    [count], one for each label
    types      [{name, values}], one value for each label
  producers    [{name, bottles}], the top five, then Other when there are more

An invented example, with the lists cut short:

  {"schema": 1, "today": "2026-03-10", "start": "2025-01-15", "opening": 40,
   "stats": {"bottles": 50, "pending": 2, "value": 1500, "valued": 48,
             "drunk_12m": 10, "due_soon": 7},
   "types": [{"name": "Red", "bottles": 35}, {"name": "White", "bottles": 15}],
   "grape": {"name": "Merlot", "bottles": 20, "share": 40},
   "history": {"dates": ["2025-01-15", "2025-01-31", "2026-03-10"],
               "bottles": [40, 42, 50],
               "types": [{"name": "Red", "values": [30, 31, 35]}],
               "regions": [{"name": "Bordeaux", "values": [25, 25, 30]}]},
   "regions": [{"name": "Bordeaux", "bottles": 30},
               {"name": "Other", "bottles": 20}],
   "flow": {"years": [2025, 2026], "bought": [18, 4], "removed": [10, 2]},
   "drunk": {"total": 11, "years": [2025, 2026],
             "types": [{"name": "Red", "values": [9, 2]}],
             "months": [[0, 1, 0, 1, 0, 2, 0, 1, 1, 0, 1, 2],
                        [1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]]},
   "windows": {"labels": ["≤2026", "’27", "2036+", "none"],
               "bottles": [3, 4, 5, 2],
               "types": [{"name": "Red", "values": [2, 2, 5, 1]}]},
   "producers": [{"name": "Example Estate", "bottles": 12},
                 {"name": "Other", "bottles": 38}]}
"""

import argparse
import calendar
import csv
import json
import math
import sys
from collections import Counter
from collections.abc import Iterable
from datetime import date, datetime, timedelta
from pathlib import Path

import settings
from parse_inventory import float_or_none, int_or_none
from wine_utils import TYPE_TO_BADGE

SCHEMA = 1

BOTTLES_COLUMNS = (
    "BottleState",
    "ConsumptionDate",
    "PurchaseDate",
    "Region",
    "ShortType",
    "Type",
)
INVENTORY_COLUMNS = (
    "EndConsume",
    "Producer",
    "Region",
    "Type",
    "Valuation",
    "Varietal",
)

OTHER = "Other"
UNKNOWN = "Unknown"
BADGE_LABELS = {
    "red": "Red",
    "white": "White",
    "rose": "Rosé",
    "sparkling": "Sparkling",
}
TYPE_NAMES = (*BADGE_LABELS.values(), OTHER)

PENDING_STATE = "-1"
REMOVED_STATE = "0"
# The other removals (for example a gift or a sale) are not drunk.
DRUNK_TYPES = ("Drank", "Restaurant", "Drank friend")

TOP_REGIONS = 3
TOP_PRODUCERS = 5
# The years after this one that have a window bucket of their own.
WINDOW_YEARS = 9

Row = dict[str, str | None]


class MissingColumnError(ValueError):
    """An export does not have a column that the page needs."""


class MalformedRowError(ValueError):
    """A row does not have one cell for each column of the header."""


class InvalidDateError(ValueError):
    """A date in the bottles export is not blank and not a usable M/D/YYYY date."""


def read_export(path: str | Path, columns: tuple[str, ...]) -> list[Row]:
    """Return the rows of a CellarTracker export. A zero-byte file has none.

    Raises MissingColumnError when the header does not have all the columns, and
    MalformedRowError when a row does not have one cell for each column.
    """
    with open(path, encoding="latin-1", newline="") as f:
        # A quote is part of a name. As a CSV quote, it could join rows and columns.
        reader = csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE)
        if reader.fieldnames is None:
            return []
        missing = [c for c in columns if c not in reader.fieldnames]
        if missing:
            raise MissingColumnError(
                f"{Path(path).name} has no column: {', '.join(missing)}"
            )
        rows = list(reader)
    # A tab or a line break in a cell moves text to another column, and the
    # public file could then hold a wine name or a note. A long row has a None
    # key, and a short row has a None value.
    bad = sum(None in row or None in row.values() for row in rows)
    if bad:
        raise MalformedRowError(
            f"{Path(path).name} has rows with a wrong number of cells."
            f" Number of rows: {bad}"
        )
    return rows


def _text(row: Row, column: str) -> str:
    return (row[column] or "").strip()


def _name(row: Row, column: str) -> str:
    return _text(row, column) or UNKNOWN


def _day(row: Row, column: str) -> date | None:
    text = _text(row, column)
    if not text:
        return None
    try:
        day = datetime.strptime(text, "%m/%d/%Y").date()
    except ValueError:
        # "from None": the original message holds the value from the export.
        raise InvalidDateError(
            f"a date in {column} that is not in the form M/D/YYYY"
        ) from None
    if day.year < settings.FIRST_YEAR:
        raise InvalidDateError(
            f"a date in {column} that is before {settings.FIRST_YEAR}"
        )
    return day


def _value(row: Row) -> float | None:
    value = float_or_none(_text(row, "Valuation"))
    return value if value is not None and math.isfinite(value) and value > 0 else None


def _end_year(row: Row) -> int | None:
    end = int_or_none(_text(row, "EndConsume"))
    return end if end is not None and end > 0 else None


def _type_name(row: Row) -> str:
    wine_type = _text(row, "Type")
    badge = TYPE_TO_BADGE.get(wine_type)
    if badge is None and "Sparkling" in wine_type:
        badge = "sparkling"
    if badge is None:
        # "Red - Fortified" is not in the map, but "Red" is.
        badge = TYPE_TO_BADGE.get(wine_type.split(" - ")[0])
    return BADGE_LABELS[badge] if badge else OTHER


def _history_dates(start: date, today: date) -> list[date]:
    """Return the start, each month end between the two dates, and today."""
    dates = {start, today}
    for year in range(start.year, today.year + 1):
        for month in range(1, 13):
            end = date(year, month, calendar.monthrange(year, month)[1])
            if start < end < today:
                dates.add(end)
    return sorted(dates)


def _bottle_list(counts: Iterable[tuple[str, int]]) -> list[dict]:
    return [{"name": name, "bottles": n} for name, n in counts]


def _type_series(groups: list[Counter[str]]) -> list[dict]:
    """Return the values of each type over the groups, with no all-zero type."""
    return [
        {"name": name, "values": [group[name] for group in groups]}
        for name in TYPE_NAMES
        if any(group[name] for group in groups)
    ]


def _build_windows(inventory: list[Row], year: int) -> dict:
    later = WINDOW_YEARS + 1
    labels = [
        f"≤{year}",
        *(f"’{(year + n) % 100:02d}" for n in range(1, later)),
        f"{year + later}+",
        "none",
    ]
    groups: list[Counter[str]] = [Counter() for _ in labels]
    for row in inventory:
        end = _end_year(row)
        index = len(labels) - 1 if end is None else min(max(end - year, 0), later)
        groups[index][_type_name(row)] += 1
    return {
        "labels": labels,
        "bottles": [group.total() for group in groups],
        "types": _type_series(groups),
    }


def build(
    bottles: list[Row], inventory: list[Row], start: date | None, today: date
) -> dict:
    """Return the content of insights.json.

    The bottles held on the start date are the opening stock, and events count
    only after that date. With no start date, the history starts at the first
    purchase, which counts as bought.

    Raises InvalidDateError when both lists have rows and a date in bottles is
    not blank, and is not M/D/YYYY or is before 1900.
    """
    if not bottles or not inventory:
        return {"schema": SCHEMA, "empty": True}

    dated = [(b, _day(b, "PurchaseDate"), _day(b, "ConsumptionDate")) for b in bottles]
    if start is None:
        first = min((p for _, p, _ in dated if p and p <= today), default=today)
        first_event = first
    else:
        first = start
        first_event = start + timedelta(days=1)

    def counts(day: date | None) -> bool:
        return day is not None and first_event <= day <= today

    # Bottles held, one list for each date.
    dates = _history_dates(first, today)
    held = [
        [b for b, p, c in dated if p and p <= day and not (c and c <= day)]
        for day in dates
    ]
    # One list of regions for all charts, so a color always means one region.
    seen = Counter(_name(b, "Region") for group in held for b in group)
    del seen[OTHER]
    top_regions = [name for name, _ in seen.most_common(TOP_REGIONS)]

    def region(row: Row) -> str:
        name = _name(row, "Region")
        return name if name in top_regions else OTHER

    held_regions = [Counter(map(region, group)) for group in held]
    regions_now = Counter(map(region, inventory))
    region_names = list(top_regions)
    if regions_now[OTHER] or any(group[OTHER] for group in held_regions):
        region_names.append(OTHER)

    years = list(range(first.year, today.year + 1))
    bought = Counter(p.year for _, p, _ in dated if p and counts(p))
    removed = Counter(c.year for _, _, c in dated if c and counts(c))
    drunk = [
        (b, c)
        for b, _, c in dated
        if c and counts(c) and _text(b, "ShortType") in DRUNK_TYPES
    ]
    drunk_months = Counter((c.year, c.month) for _, c in drunk)
    year_ago = today - timedelta(days=365)

    total = len(inventory)
    values = [v for row in inventory if (v := _value(row)) is not None]
    ends = [end for row in inventory if (end := _end_year(row)) is not None]
    types_now = Counter(map(_type_name, inventory))
    grape, grape_count = Counter(_name(r, "Varietal") for r in inventory).most_common(
        1
    )[0]
    producers = Counter(_name(r, "Producer") for r in inventory).most_common()
    top_producers = producers[:TOP_PRODUCERS]
    rest = sum(n for _, n in producers[TOP_PRODUCERS:])
    if rest:
        top_producers.append((OTHER, rest))

    return {
        "schema": SCHEMA,
        "today": today.isoformat(),
        "start": first.isoformat(),
        "opening": 0 if start is None else len(held[0]),
        "stats": {
            "bottles": total,
            "pending": sum(_text(b, "BottleState") == PENDING_STATE for b in bottles),
            "value": round(sum(values)),
            "valued": len(values),
            "drunk_12m": sum(c > year_ago for _, c in drunk),
            "due_soon": sum(today.year < end <= today.year + 2 for end in ends),
        },
        "types": _bottle_list((n, types_now[n]) for n in TYPE_NAMES if types_now[n]),
        "grape": {
            "name": grape,
            "bottles": grape_count,
            "share": round(grape_count / total * 100),
        },
        "history": {
            "dates": [day.isoformat() for day in dates],
            "bottles": [len(group) for group in held],
            "types": _type_series([Counter(map(_type_name, group)) for group in held]),
            "regions": [
                {"name": name, "values": [group[name] for group in held_regions]}
                for name in region_names
            ],
        },
        "regions": _bottle_list((name, regions_now[name]) for name in region_names),
        "flow": {
            "years": years,
            "bought": [bought[year] for year in years],
            "removed": [removed[year] for year in years],
        },
        "drunk": {
            "total": len(drunk),
            "years": years,
            "types": _type_series(
                [
                    Counter(_type_name(b) for b, c in drunk if c.year == year)
                    for year in years
                ]
            ),
            "months": [
                [drunk_months[year, month] for month in range(1, 13)] for year in years
            ],
        },
        "windows": _build_windows(inventory, today.year),
        "producers": _bottle_list(top_producers),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Output insights.json for the site.")
    parser.add_argument("bottles_tsv", help="Path to the Table=Bottles export")
    parser.add_argument("inventory_tsv", help="Path to the Table=Inventory export")
    args = parser.parse_args()

    today = date.today()
    try:
        start = settings.history_start(today)
        bottles = read_export(args.bottles_tsv, BOTTLES_COLUMNS)
        inventory = read_export(args.inventory_tsv, INVENTORY_COLUMNS)
    except settings.SettingError as e:
        sys.exit(str(e))
    except (MissingColumnError, MalformedRowError) as e:
        sys.exit(f"ERROR: {e}")

    bottles_name = Path(args.bottles_tsv).name
    # A cellar with bottles has rows in both exports, so this is a bad download.
    # The failure makes pipeline.sh warn. The empty marker would not.
    if inventory and not bottles:
        sys.exit(f"ERROR: {bottles_name} has no rows, but the inventory has rows.")

    try:
        data = build(bottles, inventory, start, today)
    except InvalidDateError as e:
        sys.exit(f"ERROR: {bottles_name} has {e}.")

    # The empty marker has no history, so no warning about the history is true.
    rows = [] if data.get("empty") else bottles
    # A bottle with no purchase date is not held, so only the second warning has it.
    undated = sum(
        _text(b, "BottleState") == REMOVED_STATE
        and not _text(b, "ConsumptionDate")
        and bool(_text(b, "PurchaseDate"))
        for b in rows
    )
    if undated:
        print(
            f"WARNING: {bottles_name} has removed bottles with no ConsumptionDate."
            f" Cellar Insights counts them as held. Number of bottles: {undated}",
            file=sys.stderr,
        )
    unbought = sum(not _text(b, "PurchaseDate") for b in rows)
    if unbought:
        print(
            f"WARNING: {bottles_name} has bottles with no PurchaseDate. The Cellar"
            " Insights history of bottles held and bought does not count them."
            f" Number of bottles: {unbought}",
            file=sys.stderr,
        )
    # The whole text is built before the print, so an error leaves no output.
    print(json.dumps(data, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
