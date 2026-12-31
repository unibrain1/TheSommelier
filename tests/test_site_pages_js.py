"""Behavior tests of the Plan, Due soon and Pick List pages in the node harness."""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from tests.js_harness import (
    json_file,
    meal,
    plan_file,
    plan_week,
    run_page,
    weeks_from,
)

MONDAY = date(2026, 4, 13)
NOW = datetime(2026, 4, 15, 10, 0, tzinfo=ZoneInfo("America/Los_Angeles"))
CHANGES = {
    "since": "2026-04-09",
    "entered": ["2020 New Wine"],
    "left": ["2010 Gone Wine", "2011 Gone Wine"],
}


# ---- Plan ----


def _plan(weeks, scenario, history=None, cellar=None, **kwargs):
    files = {"plan.json": json_file(plan_file(weeks, history))}
    if cellar is not None:
        files["cellar.json"] = json_file(cellar)
    return run_page("plan.html", files, scenario, now=NOW, **kwargs)


def test_the_plan_has_one_row_for_each_of_the_52_weeks():
    weeks = weeks_from(MONDAY, 52)
    weeks[0].update(urgent=True, occasion="Test Birthday", badge="rose")

    out = _plan(
        weeks,
        "return [page.count('.plan-row'), page.texts('.row-wine'),"
        " page.texts('.plan-date').slice(0, 2), page.texts('.row-info').slice(0, 2)];",
    )

    assert out[0] == 52
    assert out[1] == [f"2018 Test Estate {n}" for n in range(1, 53)]
    assert out[2] == ["Apr 13", "Apr 20"]
    assert out[3] == ["Week 1 · Rosé · Urgent · Test Birthday", "Week 2 · Red"]


@pytest.mark.parametrize(
    ("name", "numbers"),
    [
        ("all", [1, 2, 3, 4, 5]),
        ("urgent", [2, 5]),
        ("red", [1, 5]),
        ("white", [2]),
        ("rose", [3]),
        ("sparkling", [4]),
    ],
)
def test_each_filter_shows_its_weeks(name, numbers):
    badges = ["red", "white", "rose", "sparkling", "red"]
    weeks = [
        plan_week(
            MONDAY + timedelta(weeks=i), i + 1, badge=badge, urgent=i + 1 in (2, 5)
        )
        for i, badge in enumerate(badges)
    ]

    out = _plan(
        weeks,
        f"""page.click('[data-filter="{name}"]');
        return [page.texts('.row-info').map((t) => Number(t.split(' ')[1])),
                page.attrs('[aria-pressed="true"]').map((a) => a['data-filter'])];""",
    )

    assert out == [numbers, [name]]


def test_the_plan_has_the_six_filters():
    out = _plan([], "return page.texts('.filters button');")

    assert out == ["All", "Urgent", "Red", "White", "Rosé", "Sparkling"]


def test_a_filter_with_no_week_gives_a_message():
    out = _plan(
        weeks_from(MONDAY, 1),
        """page.click('[data-filter="white"]');
        return [page.count('.plan-row'), page.texts('#message')[0]];""",
    )

    assert out == [0, "No bottles match this filter."]


def test_what_changed_shows_the_seven_days_and_the_history_below_the_list():
    history = [
        {
            "date": "2026-04-14",
            "summary": "2 changes",
            "changes": [
                {"type": "added", "week": 3, "description": "2020 New Wine added"},
                {"type": "removed", "description": "2010 Gone Wine removed"},
            ],
        }
    ]

    out = _plan(
        weeks_from(MONDAY, 2),
        "const html = page.html('main');"
        "return [html.indexOf('id=\"plan-rows\"') < html.indexOf('id=\"changes\"'),"
        " page.texts('#changes-week p')[0], page.texts('.change-list li'),"
        " page.texts('#changes-history td')];",
        history,
        {"changes": CHANGES},
    )

    assert out == [
        True,
        "In the last 7 days, 1 wine entered the plan and 2 wines left it. "
        "A move to another week does not count.",
        ["2020 New Wine", "2010 Gone Wine", "2011 Gone Wine"],
        ["Apr 14, 2026", "Wk 3 2020 New Wine added", "2010 Gone Wine removed"],
    ]


def test_a_missing_cellar_file_keeps_the_plan_and_the_history():
    out = _plan(
        weeks_from(MONDAY, 2),
        "return [page.count('.plan-row'), page.texts('#changes-week')[0],"
        " page.texts('#changes-history')[0]];",
    )

    assert out == [
        2,
        "The changes of the last 7 days are not available.",
        "No changes in the last 90 days.",
    ]


@pytest.mark.parametrize(("hash_", "opened"), [("#changes", 1), ("", 0)])
def test_the_changes_link_opens_what_changed(hash_, opened):
    out = _plan(
        weeks_from(MONDAY, 2),
        "return [page.count('#changes[open]'), page.scrolled];",
        hash=hash_,
    )

    assert out == [opened, ["changes"] * opened]


# ---- Due soon ----


def _due_wine(name, quantity, end, weeks, unplanned):
    return {
        "vintage": "2015",
        "name": name,
        "quantity": quantity,
        "end": end,
        "weeks": [{"week": n, "date": day} for n, day in weeks],
        "unplanned": unplanned,
    }


def _due(files, scenario):
    return run_page("due.html", files, scenario, now=NOW)


def test_each_due_wine_shows_its_bottles_end_year_weeks_and_mark():
    wines = [
        _due_wine("All In", 2, 2027, [(3, "Apr 27, 2026"), (9, "Jun 8, 2026")], 0),
        _due_wine("Part In", 3, 2027, [(5, "May 11, 2026")], 2),
        _due_wine("Not In", 1, 2028, [], 1),
    ]
    due = {"years": [2027, 2028], "bottles": 6, "wines": wines}

    out = _due(
        {"cellar.json": json_file({"due": due})},
        "return [page.texts('.row-wine'), page.texts('.row-info'), page.texts('.chip'),"
        " page.texts('.chip-missing'), page.texts('#due-summary')[0],"
        " page.texts('#message')[0]];",
    )

    assert out == [
        ["2015 All In", "2015 Part In", "2015 Not In"],
        [
            "2 bottles · window ends 2027",
            "3 bottles · window ends 2027",
            "1 bottle · window ends 2028",
        ],
        [
            "Week 3 · Apr 27, 2026",
            "Week 9 · Jun 8, 2026",
            "Week 5 · May 11, 2026",
            "2 more not in the plan",
            "Not in the plan",
        ],
        ["2 more not in the plan", "Not in the plan"],
        "6 bottles with a window that ends in 2027 or 2028. In the plan: 3.",
        "",
    ]


@pytest.mark.parametrize("files", [{}, {"cellar.json": json_file({"held": 3})}])
def test_a_missing_or_bad_due_list_gives_a_message(files):
    out = _due(files, "return [page.texts('#message')[0], page.count('.due-row')];")

    assert out == ["The Due soon list is not available.", 0]


# ---- Pick List ----


def _picks(scenario, weeks=None, meals=()):
    files = {
        "plan.json": json_file(plan_file(weeks or weeks_from(MONDAY, 10))),
        "pairing_suggestions.json": json_file({"suggestions": list(meals)}),
    }
    return run_page("picklist.html", files, scenario, now=NOW)


def test_the_default_range_is_two_weeks():
    out = _picks(
        "return [page.texts('.row-wine'), page.texts('.row-info'),"
        " page.texts('#pick-summary')[0],"
        " page.attrs('[aria-pressed=\"true\"]').map((a) => a['data-range'])];",
        meals=[
            meal(MONDAY, "Old Dish", "Past White"),
            meal(NOW.date(), "Stew", "Fake White"),
        ],
    )

    assert out == [
        ["2018 Test Estate 1", "2019 Fake White", "2018 Test Estate 2"],
        [
            "Red · Bottle of the week, Apr 13",
            "White · Wed, Apr 15: Stew",
            "Red · Bottle of the week, Apr 20",
        ],
        "This week and next week · 0 of 3 pulled",
        ["2"],
    ]


@pytest.mark.parametrize(("range_", "count"), [(2, 2), (4, 4), (8, 8), (0, 10)])
def test_each_range_shows_its_weeks(range_, count):
    out = _picks(
        f"""page.click('[data-range="{range_}"]'); return page.count('.pick-row');"""
    )

    assert out == count


def test_a_pulled_bottle_stays_pulled_when_the_range_changes():
    out = _picks(
        """page.check('.pick-row input', 1, true);
        const first = page.texts('#pick-summary')[0];
        page.click('[data-range="4"]');
        const boxes = page.attrs('.pick-row input').map((a) => 'checked' in a);
        const second = page.texts('#pick-summary')[0];
        page.check('.pick-row input', 1, false);
        return [first, boxes, second, page.texts('#pick-summary')[0]];"""
    )

    assert out == [
        "This week and next week · 1 of 2 pulled",
        [False, True, False, False],
        "Next 4 weeks · 1 of 4 pulled",
        "Next 4 weeks · 0 of 4 pulled",
    ]


def test_the_pick_list_shows_no_location():
    out = _picks(
        "return page.html('body');", meals=[meal(NOW.date(), bottle="Fake White")]
    )

    assert "Fake White" in out
    assert "Secret Rack" not in out


def _meal_picks(weeks, meals, scenario, response=None):
    files = {
        "plan.json": json_file(plan_file(weeks)),
        "pairing_suggestions.json": response or json_file({"suggestions": meals}),
    }
    return run_page("picklist.html", files, scenario, now=NOW)


def test_a_longer_range_keeps_the_near_meal_and_its_tick():
    weeks = weeks_from(MONDAY, 8)
    weeks[4].update(vintage="2019", name="Later Wine")
    meals = [meal(MONDAY + timedelta(days=2), "Stew", "Later Wine")]

    out = _meal_picks(
        weeks,
        meals,
        """const before = page.texts('.row-info');
        const index = page.texts('.row-wine').indexOf('2019 Later Wine');
        page.check('#pick-rows input', index, true);
        page.click('[data-range="8"]');
        return [before, page.texts('.row-info'), page.texts('#pick-summary')[0]];""",
    )

    need = "Wed, Apr 15: Stew"
    assert any(need in row for row in out[0])
    assert any(need in row for row in out[1])
    assert not any("May 11" in row for row in out[1])
    assert out[2] == "Next 8 weeks · 1 of 8 pulled"


def test_the_pick_list_does_not_hold_a_past_week():
    weeks = weeks_from(MONDAY - timedelta(weeks=1), 4)

    out = _meal_picks(
        weeks,
        [],
        """const two = page.texts('.row-wine');
        page.click('[data-range="0"]');
        return [two, page.texts('.row-wine')];""",
    )

    assert out == [
        ["2018 Test Estate 2", "2018 Test Estate 3"],
        ["2018 Test Estate 2", "2018 Test Estate 3", "2018 Test Estate 4"],
    ]


def test_failed_meal_suggestions_give_a_message_on_the_pick_list():
    out = _meal_picks(
        weeks_from(MONDAY, 2),
        [],
        "return [page.texts('#message')[0], page.count('.row-wine')];",
        {"body": "{}", "status": 500},
    )

    assert out == ["Meal suggestions are not available. Refresh the page.", 2]


def test_a_wine_planned_twice_has_two_rows_with_their_own_ticks():
    weeks = weeks_from(MONDAY, 6)
    weeks[1].update(name=weeks[0]["name"])

    out = _meal_picks(
        weeks,
        [],
        """const two = page.texts('.row-info');
        if (two.length !== 2) return [two];
        page.check('.pick-row input', 1, true);
        page.click('[data-range="4"]');
        const boxes = page.attrs('.pick-row input').map((a) => 'checked' in a);
        return [two, boxes, page.texts('#pick-summary')[0]];""",
    )

    assert out == [
        ["Red · Bottle of the week, Apr 13", "Red · Bottle of the week, Apr 20"],
        [False, True, False, False],
        "Next 4 weeks · 1 of 4 pulled",
    ]


def test_a_later_meal_keeps_the_reason_of_the_planned_week():
    weeks = weeks_from(MONDAY, 2)
    weeks[0].update(vintage="2019", name="Planned Wine")

    out = _meal_picks(
        weeks,
        [meal(MONDAY + timedelta(days=9), "Stew", "Planned Wine")],
        "return page.texts('.row-info');",
    )

    assert out == [
        "Red · Bottle of the week, Apr 13",
        "Red · Bottle of the week, Apr 20",
    ]


def test_two_meals_for_an_unplanned_bottle_keep_the_first_reason():
    meals = [
        meal(MONDAY + timedelta(days=2), "Stew", "Fake White"),
        meal(MONDAY + timedelta(days=8), "Pie", "Fake White"),
    ]

    out = _meal_picks(
        weeks_from(MONDAY, 2),
        meals,
        "return [page.texts('.row-wine'), page.texts('.row-info')];",
    )

    assert out == [
        ["2018 Test Estate 1", "2019 Fake White", "2018 Test Estate 2"],
        [
            "Red · Bottle of the week, Apr 13",
            "White · Wed, Apr 15: Stew",
            "Red · Bottle of the week, Apr 20",
        ],
    ]


@pytest.mark.parametrize(
    ("type_", "label"),
    [("Red", "Red"), ("White - Sparkling", "Sparkling"), ("Rosé", "Rosé")],
)
def test_a_suggested_bottle_has_the_badge_of_its_type(type_, label):
    entry = meal(NOW.date(), "Stew", "Fake Bottle")
    entry["suggested_bottle"]["type"] = type_

    out = _meal_picks(
        weeks_from(MONDAY, 1),
        [entry],
        "const at = page.texts('.row-wine').indexOf('2019 Fake Bottle');"
        "return page.texts('.row-info')[at];",
    )

    assert out == f"{label} · Wed, Apr 15: Stew"


def test_the_meal_warning_stays_when_the_range_changes():
    out = _meal_picks(
        weeks_from(MONDAY, 4),
        [],
        """page.click('[data-range="4"]');
        return [page.texts('#message')[0], page.count('.row-wine')];""",
        {"body": "{}", "status": 500},
    )

    assert out == ["Meal suggestions are not available. Refresh the page.", 4]
