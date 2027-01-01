"""Behavior tests of the home page: common.js and home.js in the node harness."""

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

PACIFIC = ZoneInfo("America/Los_Angeles")
MONDAY = date(2026, 4, 13)
WEDNESDAY = datetime(2026, 4, 15, 10, 0, tzinfo=PACIFIC)
# 09:30 on WEDNESDAY, in the format of nginx.
PUBLISHED = "Wed, 15 Apr 2026 16:30:00 GMT"
STATUS = {
    "result": "ok",
    "run_time": "2026-04-15T09:30:00-07:00",
    "next_run": "2026-04-15T10:00:00-07:00",
}
CELLAR = {
    "held": 321,
    "due": {"years": [2027, 2028], "bottles": 17, "wines": []},
    "changes": {"since": "2026-04-09", "entered": ["A", "B"], "left": ["C"]},
}

TILES = """
  return Object.fromEntries(['pull', 'held', 'due', 'changes'].map(
    (name) => [name, page.texts('#tile-' + name)[0]]));
"""
HEADER = "return [page.texts('#updated')[0], page.count('#updated-old[hidden]') === 0];"


def _files(weeks=None, meals=(), **overrides):
    files = {
        "plan.json": json_file(
            plan_file(weeks_from(MONDAY, 3) if weeks is None else weeks), PUBLISHED
        ),
        "pairing_suggestions.json": json_file({"suggestions": list(meals)}),
        "cellar.json": json_file(CELLAR),
        "status.json": json_file(STATUS),
        "version.json": json_file({"version": "9.8.7"}),
    }
    for name, value in overrides.items():
        url = f"{name}.json"
        if value is None:
            del files[url]
        else:
            files[url] = value
    return files


def _home(files, scenario, now=WEDNESDAY, **kwargs):
    return run_page("index.html", files, scenario, now=now, **kwargs)


# ---- Weeks ----


@pytest.mark.parametrize(
    ("now", "this_monday"),
    [
        (datetime(2026, 4, 13, 0, 0), date(2026, 4, 13)),
        (datetime(2026, 4, 19, 23, 59), date(2026, 4, 13)),
        (datetime(2026, 12, 31, 12, 0), date(2026, 12, 28)),
        # The clock changes on Sunday 2026-03-08 and on Sunday 2026-11-01.
        (datetime(2026, 3, 8, 23, 30), date(2026, 3, 2)),
        (datetime(2026, 3, 9, 0, 30), date(2026, 3, 9)),
        (datetime(2026, 11, 1, 23, 30), date(2026, 10, 26)),
    ],
)
def test_the_two_cards_are_this_monday_week_and_the_next(now, this_monday):
    weeks = weeks_from(this_monday - timedelta(weeks=1), 4)

    out = _home(
        _files(weeks),
        "return [page.texts('.week h2'), page.texts('.week-date')];",
        now=now.replace(tzinfo=PACIFIC),
    )

    assert out == [["This week", "Next week"], [weeks[1]["date"], weeks[2]["date"]]]


def test_the_week_is_the_week_of_the_local_date_of_the_browser():
    # 20:00 on Sunday in Los Angeles is Monday in Berlin.
    now = datetime(2026, 4, 19, 20, 0, tzinfo=PACIFIC)
    scenario = "return page.texts('.week-num')[0];"

    assert _home(_files(), scenario, now) == "Week 1"
    assert _home(_files(), scenario, now, tz="Europe/Berlin") == "Week 2"


def test_a_missing_week_has_a_text_and_no_card():
    out = _home(
        _files(weeks_from(MONDAY, 1)),
        "return [page.count('.week-card'), page.texts('.no-week')];",
    )

    assert out == [1, ["The plan has no week that starts on Apr 20."]]


def test_a_plan_that_does_not_load_gives_a_message():
    out = _home(
        _files(plan=None),
        "return [page.texts('#message')[0], page.count('.week'), page.errors.length];",
    )

    assert out[0].startswith("Unable to load the wine plan.")
    assert out[1:] == [0, 1]


# ---- Card ----


def test_the_card_shows_each_field():
    week = plan_week(
        MONDAY,
        7,
        badge="sparkling",
        occasion="Test Birthday",
        note="Pour it cold.",
    )
    fields = (
        "week-num week-date badge wine-name wine-appellation wine-meta "
        "occasion-tag note-text"
    ).split()

    out = _home(
        _files([week]),
        "return Object.fromEntries("
        + str(fields)
        + ".map((c) => [c, page.texts('.week-card .' + c)]));",
    )

    assert out == {
        "week-num": ["Week 7"],
        "week-date": ["Apr 13, 2026"],
        "badge": ["Sparkling"],
        "wine-name": ["2018 Test Estate 7"],
        "wine-appellation": ["Test Valley"],
        "wine-meta": ["Window 2020–2030Score CT91"],
        "occasion-tag": ["Test Birthday"],
        "note-text": ["Pour it cold."],
    }


@pytest.mark.parametrize("mark", ["urgent", "evolution"])
def test_the_card_has_the_mark_of_the_week_only(mark):
    out = _home(
        _files([plan_week(MONDAY, 1, **{mark: True})]),
        "return [page.count('.urgent-flag'), page.count('.evolution-flag'),"
        " page.attrs('.week-card')[0].class];",
    )

    assert out == [int(mark == "urgent"), int(mark == "evolution"), f"week-card {mark}"]


@pytest.mark.parametrize("value", ["orange", "constructor", None])
def test_an_unknown_badge_or_confidence_keeps_the_card(value):
    out = _home(
        _files(
            [plan_week(MONDAY, 1, badge=value)],
            [meal(WEDNESDAY.date(), confidence=value)],
        ),
        "return [page.attrs('.badge')[0].class, page.count('.pairing-row'),"
        " page.count('.confidence-badge'), page.errors];",
    )

    assert out == ["badge badge-red", 1, 0, []]


# ---- Meals ----


def test_each_meal_has_one_row_with_its_confidence():
    meals = [
        meal(MONDAY + timedelta(days=3), "Stew", score="good", confidence="high"),
        meal(MONDAY + timedelta(days=4), "Soup", "Fake White", confidence="medium"),
        meal(MONDAY + timedelta(days=5), "Tart\nSalad", confidence="low"),
        meal(MONDAY + timedelta(days=6), "Toast", confidence=None),
    ]

    out = _home(
        _files(meals=meals),
        "return [page.texts('.pairing-row strong'), page.texts('.pairing-detail'),"
        " page.texts('.confidence-badge'), page.attrs('.pairing-row').map((a) => a.class),"
        " page.texts('.pairing-meta')];",
    )

    assert out == [
        ["Thu: Stew", "Fri: Soup", "Sat: Tart, Salad", "Sun: Toast"],
        [
            "planned wine pairs well",
            "The Sommelier suggests: 2019 Fake White",
            "enjoy the planned wine",
            "enjoy the planned wine",
        ],
        ["high confidence", "med confidence", "low confidence"],
        [
            "pairing-row good",
            "pairing-row sommelier",
            "pairing-row partial",
            "pairing-row partial",
        ],
        ["Window 2021–2028 · Score CT92"],
    ]


def test_only_the_past_days_of_this_week_are_dim():
    meals = [meal(MONDAY + timedelta(days=d), f"Dish {d}") for d in (0, 1, 2, 6, 7)]

    out = _home(
        _files(meals=meals),
        "return [page.texts('.pairing-row.past strong'), page.count('.pairing-row')];",
    )

    assert out == [["Mon: Dish 0", "Tue: Dish 1"], 5]


def test_menu_off_shows_the_cards_with_no_meal_rows():
    out = _home(
        _files(pairing_suggestions=None),
        "return [page.count('.week-card'), page.count('.pairing-row'),"
        " page.texts('#tile-pull')[0], page.texts('#message')[0], page.errors];",
    )

    assert out == [2, 0, "2", "", []]


def test_home_shows_no_location():
    out = _home(
        _files(meals=[meal(WEDNESDAY.date(), bottle="Fake White")]),
        "return page.html('body');",
    )

    assert "Fake White" in out
    assert "Secret Rack" not in out


# ---- Tiles ----


def test_the_tiles_show_the_four_counts():
    out = _home(
        _files(meals=[meal(WEDNESDAY.date(), bottle="Fake White")]),
        TILES,
    )

    assert out == {"pull": "3", "held": "321", "due": "17", "changes": "3"}


def test_three_tiles_are_links_and_in_cellar_is_not():
    out = _home(
        _files(),
        "return [page.texts('.tile .tile-label'),"
        " page.attrs('a.tile').map((a) => a.href), page.texts('div.tile .tile-label')];",
    )

    assert out == [
        ["To pull", "In cellar", "Due soon", "Changes"],
        ["picklist.html", "due.html", "plan.html#changes"],
        ["In cellar"],
    ]


@pytest.mark.parametrize(
    "cellar",
    [
        None,
        {"reject": True},
        {"body": "{not json"},
        json_file(None),
        json_file({}),
        json_file({"held": "many", "due": None, "changes": {"entered": 3}}),
    ],
)
def test_a_missing_or_bad_cellar_file_gives_dashes_and_keeps_the_cards(cellar):
    out = _home(
        _files(cellar=cellar),
        "return [page.count('.week-card'), page.texts('.tile-num')];",
    )

    assert out == [2, ["2", "—", "—", "—"]]


# ---- Pick list function ----


@pytest.mark.parametrize(
    ("days", "expected"),
    [
        ([1], 2),  # past
        ([2], 3),  # today
        ([1, 4], 3),  # past and future
        ([4, 8], 3),  # two meals, one bottle
        ([13], 3),  # the last day of next week
        ([14], 2),  # after the two weeks
    ],
)
def test_to_pull_counts_a_suggested_bottle_of_a_meal_from_today(days, expected):
    meals = [meal(MONDAY + timedelta(days=d), bottle="Fake White") for d in days]

    assert _home(_files(meals=meals), TILES)["pull"] == str(expected)


def test_to_pull_counts_a_planned_bottle_that_is_also_suggested_one_time():
    weeks = weeks_from(MONDAY, 2)
    weeks[1].update(vintage="2019", name="Fake White")

    out = _home(
        _files(weeks, [meal(WEDNESDAY.date(), bottle="Fake White")]),
        TILES,
    )

    assert out["pull"] == "2"


# ---- Header and footer ----


def test_the_header_shows_the_time_of_the_plan_and_the_footer_the_version():
    out = _home(
        _files(),
        "return [page.texts('#updated')[0], page.count('#updated-old[hidden]'),"
        " page.texts('#app-version')[0]];",
    )

    assert out[0].replace("\u202f", " ") == "Updated today 9:30 AM"
    assert out[1:] == [1, "9.8.7"]


@pytest.mark.parametrize(
    ("change", "old"),
    [
        ({}, False),
        ({"result": "warning"}, False),
        ({"result": "failed"}, True),
        ({"next_run": "2026-04-15T09:01:00-07:00"}, False),
        ({"next_run": "2026-04-15T08:59:00-07:00"}, True),
        ({"next_run": None}, False),
        ({"next_run": None, "run_time": "2026-04-14T23:59:00-07:00"}, True),
    ],
)
def test_old_follows_the_status_rule_and_a_failed_run(change, old):
    out = _home(_files(status=json_file({**STATUS, **change})), HEADER)

    assert out[1] is old


@pytest.mark.parametrize("status", [None, {"reject": True}, json_file({})])
@pytest.mark.parametrize(("minutes", "old"), [(599, False), (601, True)])
def test_the_age_of_the_plan_decides_when_status_is_missing(status, minutes, old):
    published = datetime(2026, 4, 15, 16, 30, tzinfo=ZoneInfo("UTC"))

    out = _home(
        _files(status=status), HEADER, now=published + timedelta(minutes=minutes)
    )

    assert out[1] is old


def test_a_failed_run_keeps_the_time_of_the_plan():
    failed = {**STATUS, "result": "failed", "run_time": "2026-04-15T09:59:00-07:00"}

    out = _home(_files(status=json_file(failed)), HEADER)

    assert out[0].replace("\u202f", " ") == "Updated today 9:30 AM"


def test_a_missing_version_keeps_unknown_and_the_page_works():
    out = _home(
        _files(version=None),
        "return [page.texts('#app-version')[0], page.count('.week-card')];",
    )

    assert out == ["unknown", 2]


def test_each_data_file_is_checked_with_the_server_on_each_load():
    out = _home(_files(), "return page.fetched;")

    assert sorted(out) == [
        ["cellar.json", "no-cache"],
        ["pairing_suggestions.json", "no-cache"],
        ["plan.json", "no-cache"],
        ["status.json", "no-cache"],
        ["version.json", "no-cache"],
    ]


# ---- Failures and marks that must show ----


@pytest.mark.parametrize(
    "response",
    [
        {"body": "{}", "status": 500},
        {"reject": True},
        {"body": "not json", "status": 200},
        json_file({}),
        json_file({"suggestions": [None]}),
    ],
)
def test_bad_meal_suggestions_give_a_message_and_keep_the_cards(response):
    out = _home(
        _files(pairing_suggestions=response),
        "return [page.texts('#message')[0], page.count('.week-card'),"
        " page.texts('#tile-pull')[0]];",
    )

    assert out == ["Meal suggestions are not available. Refresh the page.", 2, "2"]


def test_a_missing_suggestions_file_gives_no_message():
    out = _home(_files(pairing_suggestions=None), "return page.texts('#message')[0];")

    assert out == ""


def test_the_pull_tile_does_not_count_a_past_week():
    weeks = weeks_from(MONDAY - timedelta(weeks=1), 4)

    assert _home(_files(weeks), "return page.texts('#tile-pull')[0];") == "2"


def test_an_update_of_another_day_shows_its_date():
    now = WEDNESDAY + timedelta(days=2)

    out = _home(_files(), "return page.texts('#updated')[0];", now)

    assert "Apr 15" in out and "today" not in out


def test_a_past_meal_says_past_to_a_screen_reader():
    meals = [meal(MONDAY, "Stew"), meal(MONDAY + timedelta(days=4), "Soup")]

    out = _home(_files(meals=meals), "return page.texts('.pairing-row .sr-only');")

    assert out == ["Past", "confidence", "confidence"]


@pytest.mark.parametrize("page_name", ["plan.html", "due.html", "picklist.html"])
def test_each_page_shows_the_update_time_and_the_old_mark(page_name):
    failed = json_file({**STATUS, "result": "failed"})

    out = run_page(page_name, _files(status=failed), HEADER, now=WEDNESDAY)

    assert out[0].startswith("Updated today") and out[1] is True


@pytest.mark.parametrize("page_name", ["plan.html", "picklist.html"])
def test_a_list_page_with_no_plan_gives_a_message(page_name):
    out = run_page(
        page_name,
        _files(plan=None),
        "return [page.texts('#message')[0], page.errors.length];",
        now=WEDNESDAY,
    )

    assert out[0].startswith("Unable to load the wine plan.")
    assert out[1] == 1


def test_a_plan_page_with_no_plan_hides_the_filters_and_what_changed():
    out = run_page(
        "plan.html",
        _files(plan=None),
        "return [page.count('#filters[hidden]'), page.count('#changes[hidden]')];",
        now=WEDNESDAY,
    )

    assert out == [1, 1]


def test_a_pick_list_with_no_plan_hides_the_range_buttons():
    out = run_page(
        "picklist.html",
        _files(plan=None),
        "return page.count('#ranges[hidden]');",
        now=WEDNESDAY,
    )

    assert out == 1
