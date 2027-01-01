"""Unit tests for scripts/page_data.py, which builds cellar.json."""

import json
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

from generate_plan import diff_plans, format_date
from page_data import build_page_data

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "page_data.py"
YEAR = 2030
TODAY = date(2030, 1, 9)
MONDAY = date(2030, 1, 7)


def wine(name: str, end: int | None = YEAR + 9, quantity: int = 1, **extra) -> dict:
    return {
        "iWine": name,
        "Vintage": 2019,
        "Wine": name,
        "EndConsume": end,
        "Quantity": quantity,
        **extra,
    }


def weeks(*names: str, start: date = MONDAY) -> list[dict]:
    return [
        {
            "week": i + 1,
            "date": format_date(start + timedelta(weeks=i)),
            "vintage": "2019",
            "name": name,
        }
        for i, name in enumerate(names)
    ]


def entry(day: date, old: list[dict], new: list[dict]) -> dict:
    """A history entry with the records of the real diff."""
    return {"date": day.isoformat(), "changes": diff_plans(old, new)}


def build(inventory=(), all_weeks=(), history=()) -> dict:
    plan = {"allWeeks": list(all_weeks), "changelogHistory": list(history)}
    return build_page_data(list(inventory), plan, today=TODAY, year=YEAR)


def test_held_is_the_number_of_bottles():
    assert build([wine("A", quantity=3), wine("B", None, 2)])["held"] == 5


@pytest.mark.parametrize(
    ("end", "due"),
    [
        (YEAR - 1, False),
        (YEAR, False),
        (YEAR + 1, True),
        (YEAR + 2, True),
        (YEAR + 3, False),
        (None, False),
    ],
)
def test_due_is_a_window_that_ends_in_the_next_two_years(end, due):
    result = build([wine("A", end, 2)])["due"]

    assert result["years"] == [YEAR + 1, YEAR + 2]
    assert result["bottles"] == (2 if due else 0)
    assert [w["end"] for w in result["wines"]] == ([end] if due else [])


def test_due_row_shows_each_plan_week_and_the_unplanned_bottles():
    result = build([wine("A", YEAR + 1, 3)], weeks("A", "B", "A"))["due"]

    assert result["wines"] == [
        {
            "vintage": "2019",
            "name": "A",
            "quantity": 3,
            "end": YEAR + 1,
            "weeks": [
                {"week": 1, "date": "Jan 7, 2030"},
                {"week": 3, "date": "Jan 21, 2030"},
            ],
            "unplanned": 1,
        }
    ]


def test_due_rows_of_the_same_wine_are_merged():
    # Two CellarTracker IDs with the same vintage and name.
    rows = [
        wine("A", YEAR + 2, 2, iWine="1"),
        wine("A", YEAR + 1, 1, iWine="2"),
        wine("A", YEAR + 1, 1, iWine="3", Vintage=2020),
    ]

    result = build(rows, weeks("A"))["due"]

    assert result["bottles"] == 4
    assert [
        (w["vintage"], w["quantity"], w["end"], w["unplanned"]) for w in result["wines"]
    ] == [("2019", 3, YEAR + 1, 2), ("2020", 1, YEAR + 1, 1)]


def test_unplanned_is_never_negative():
    result = build([wine("A", YEAR + 1, 1)], weeks("A", "A"))["due"]

    assert result["wines"][0]["unplanned"] == 0


def test_due_rows_are_sorted_by_end_year_then_name():
    rows = [wine("C", YEAR + 1), wine("A", YEAR + 2), wine("B", YEAR + 1)]

    assert [w["name"] for w in build(rows)["due"]["wines"]] == ["B", "C", "A"]


def test_changes_lists_wines_that_entered_and_left():
    old, new = weeks("A", "B", "C"), weeks("A", "C", "D")

    changes = build(all_weeks=new, history=[entry(TODAY, old, new)])["changes"]

    # "C" only moved.
    assert changes == {"since": "2030-01-03", "entered": ["2019 D"], "left": ["2019 B"]}


def test_changes_ignore_one_more_or_one_less_bottle_of_a_planned_wine():
    old, new = weeks("A", "B", "B"), weeks("A", "A", "B")

    changes = build(all_weeks=new, history=[entry(TODAY, old, new)])["changes"]

    assert (changes["entered"], changes["left"]) == ([], [])


def test_changes_use_the_net_of_all_entries():
    # "D" came and went. "B" went and came back. Newest entry first.
    first, second = weeks("A", "B"), weeks("A", "D")
    history = [entry(TODAY, second, first), entry(TODAY, first, second)]

    changes = build(all_weeks=first, history=history)["changes"]

    assert (changes["entered"], changes["left"]) == ([], [])


def test_new_wine_with_one_week_already_past_is_entered():
    history = [
        {
            "date": MONDAY.isoformat(),
            "changes": [{"type": "added", "description": "2019 A added"}] * 2,
        }
    ]
    changes = build(all_weeks=weeks("A"), history=history)["changes"]
    assert changes["entered"] == ["2019 A"]


def test_monday_shift_lists_only_the_new_final_wine():
    old = weeks("A", "B", "C", start=MONDAY - timedelta(weeks=1))
    new = weeks("B", "C", "D")

    changes = build(all_weeks=new, history=[entry(MONDAY, old, new)])["changes"]

    # "A" was the bottle of last week, so it did not leave the plan.
    assert (changes["entered"], changes["left"]) == (["2019 D"], [])


@pytest.mark.parametrize(("days_ago", "listed"), [(0, True), (6, True), (7, False)])
def test_changes_cover_seven_days(days_ago, listed):
    old, new = weeks("A", "B"), weeks("A", "D")
    history = [entry(TODAY - timedelta(days=days_ago), old, new)]

    changes = build(all_weeks=new, history=history)["changes"]

    assert bool(changes["entered"]) is listed
    assert bool(changes["left"]) is listed


def test_output_holds_no_other_inventory_field():
    row = wine("A", YEAR + 1, Location="canary", Price=1.5, Valuation="canary")

    result = build([row], [{**weeks("A")[0], "location": "canary"}])

    assert set(result) == {"held", "due", "changes"}
    assert "canary" not in json.dumps(result)
    assert "1.5" not in json.dumps(result)


# --- Command line ----------------------------------------------------------


def _run(tmp_path: Path, inventory: str, plan: str) -> subprocess.CompletedProcess:
    paths = tmp_path / "inventory.json", tmp_path / "plan.json"
    for path, text in zip(paths, (inventory, plan)):
        path.write_text(text, encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(SCRIPT), *map(str, paths)], capture_output=True, text=True
    )


GOOD_INVENTORY = json.dumps([wine("Rosé", date.today().year + 1, 2)])
GOOD_PLAN = json.dumps({"allWeeks": weeks("Rosé"), "changelogHistory": []})


def test_script_prints_the_json_with_the_current_year(tmp_path):
    result = _run(tmp_path, GOOD_INVENTORY, GOOD_PLAN)

    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data["held"] == 2
    assert data["due"]["years"][0] == date.today().year + 1
    assert data["due"]["wines"][0]["name"] == "Rosé"


@pytest.mark.parametrize(
    ("inventory", "plan"),
    [
        ("not json", GOOD_PLAN),
        ("{}", GOOD_PLAN),
        ("[]", GOOD_PLAN),
        ('[{"Wine": "A"}]', GOOD_PLAN),
        (GOOD_INVENTORY, "not json"),
        (GOOD_INVENTORY, "{}"),
    ],
)
def test_bad_input_gives_no_output_and_a_non_zero_exit(tmp_path, inventory, plan):
    result = _run(tmp_path, inventory, plan)

    assert result.returncode != 0
    assert result.stdout == ""
    assert result.stderr


@pytest.mark.parametrize("weeks", [{}, "", None])
def test_a_plan_with_no_week_list_is_an_error(weeks):
    with pytest.raises(ValueError, match="allWeeks"):
        build_page_data([], {"allWeeks": weeks, "changelogHistory": []})
