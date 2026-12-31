"""Check that JSON data cannot add markup to a site page.

The test puts a canary in one JSON field at a time, loads the page in the node harness,
and looks for an element or an attribute that the canary made. It also checks which
fields the page shows, so a page that shows nothing cannot pass.
tests/test_site_status.py has the checks of the status page.
"""

import copy
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from tests import js_harness
from tests.js_harness import json_file, meal, plan_file, plan_week, run_page

SITE = js_harness.SITE
NOW = datetime(2026, 4, 15, 10, 0, tzinfo=ZoneInfo("America/Los_Angeles"))
# It adds an attribute in a quoted value, and an element in both places.
CANARY = """\" data-canary="1"><b class="canary">x</b>'&amp;"""
FOUND = """
  return [page.count('.canary') + page.count('[data-canary]'),
          page.texts('body')[0].includes(%s)];
""" % json.dumps(CANARY)

DATA = {
    "plan.json": plan_file(
        [
            plan_week(
                date(2026, 4, 13),
                1,
                urgent=True,
                occasion="Test Birthday",
                note="Test note",
            )
        ],
        [
            {
                "date": "2026-04-14",
                "summary": "1 change",
                "changes": [{"type": "added", "week": 1, "description": "W added"}],
            }
        ],
    ),
    "pairing_suggestions.json": {
        "suggestions": [meal(NOW.date(), bottle="Fake White")]
    },
    "cellar.json": {
        "held": 5,
        "due": {
            "years": [2027, 2028],
            "bottles": 2,
            "wines": [
                {
                    "vintage": "2015",
                    "name": "Due Wine",
                    "quantity": 2,
                    "end": 2027,
                    "weeks": [{"week": 1, "date": "Apr 13, 2026"}],
                    "unplanned": 1,
                }
            ],
        },
        "changes": {"since": "2026-04-09", "entered": ["In"], "left": ["Out"]},
    },
    "status.json": {
        "result": "ok",
        "run_time": "2026-04-15T09:30:00-07:00",
        "next_run": "2026-04-15T10:00:00-07:00",
    },
    "version.json": {"version": "9.8.7"},
}

WEEK = "plan.json allWeeks 0 "
MEAL = "pairing_suggestions.json suggestions 0 "
DUE = "cellar.json due "
ENTRY = "plan.json changelogHistory 0 changes 0 "

# The fields that each page shows as text, of those that the canary reaches. Home has a
# separate test for week.date, because a canary in place of the date gives no card.
SHOWN = {
    "index.html": {
        *(
            WEEK + field
            for field in (
                "week vintage name appellation window score occasion note".split()
            )
        ),
        MEAL + "meal",
        MEAL + "suggested_bottle vintage",
        MEAL + "suggested_bottle wine",
        MEAL + "suggested_bottle window",
        "version.json version",
    },
    "plan.html": {
        *(WEEK + field for field in ("week", "date", "vintage", "name", "occasion")),
        ENTRY + "week",
        ENTRY + "description",
        "cellar.json changes entered 0",
        "cellar.json changes left 0",
        "version.json version",
    },
    "due.html": {
        DUE + "years 0",
        DUE + "years 1",
        DUE + "bottles",
        *(DUE + "wines 0 " + field for field in ("vintage", "name", "quantity", "end")),
        DUE + "wines 0 weeks 0 week",
        DUE + "wines 0 weeks 0 date",
        "version.json version",
    },
    "picklist.html": {
        WEEK + "vintage",
        WEEK + "name",
        MEAL + "meal",
        MEAL + "suggested_bottle vintage",
        MEAL + "suggested_bottle wine",
        "version.json version",
    },
}


def _leaves(value, path=()):
    if isinstance(value, dict):
        items = value.items()
    elif isinstance(value, list):
        items = enumerate(value)
    else:
        return [path]
    return [leaf for key, child in items for leaf in _leaves(child, (*path, key))]


def _with_canary(path):
    data = copy.deepcopy(DATA)
    target = data
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = CANARY
    return {url: json_file(content) for url, content in data.items()}


@pytest.mark.parametrize("page", SHOWN)
def test_no_json_field_adds_markup_and_only_the_known_fields_show(page):
    def load(path):
        return run_page(page, _with_canary(path), FOUND, now=NOW)

    paths = _leaves(DATA)
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(load, paths))

    names = [" ".join(map(str, path)) for path in paths]
    raw = [name for name, (added, _) in zip(names, results, strict=True) if added]
    shown = {name for name, (_, text) in zip(names, results, strict=True) if text}
    assert not raw, f"fields that go into {page} without escapeHtml(): {raw}"
    assert shown == SHOWN[page]


@pytest.mark.parametrize("name", ["Last-Modified", "error text"])
def test_the_plan_response_adds_no_markup(name):
    files = {url: json_file(content) for url, content in DATA.items()}
    if name == "Last-Modified":
        files["plan.json"]["modified"] = CANARY
    else:
        files["plan.json"]["body"] = CANARY

    assert run_page("index.html", files, FOUND, now=NOW)[0] == 0


@pytest.mark.parametrize(
    "write",
    ["'<p>' + v.version + '</p>'", "'<p title=\"' + v.version + '\"></p>'"],
)
def test_the_canary_finds_a_raw_write(tmp_path, monkeypatch, write):
    (tmp_path / "raw.html").write_text(
        '<body><p id="app-version"></p><div id="box"></div><script>'
        "fetch('version.json').then((r) => r.json()).then((v) => {"
        f" document.getElementById('box').innerHTML = {write}; }});"
        "</script></body>",
        encoding="utf-8",
    )
    monkeypatch.setattr(js_harness, "SITE", tmp_path)

    found = run_page(
        "raw.html", _with_canary(("version.json", "version")), FOUND, now=NOW
    )

    assert found[0] > 0


@pytest.mark.parametrize("path", sorted(SITE.glob("*.js")), ids=lambda p: p.name)
def test_a_script_writes_html_only_through_inner_html(path):
    # innerHTML is the only HTML write that the harness parses.
    script = path.read_text(encoding="utf-8")

    for sink in (
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "createContextualFragment",
        "eval(",
        "new Function",
    ):
        assert sink not in script, sink
    assert not re.search(r"innerHTML\s*\+=", script)


def test_the_week_date_adds_no_markup():
    # A browser ignores text in parentheses, so this date still selects the week.
    files = {url: json_file(content) for url, content in DATA.items()}
    plan = json.loads(files["plan.json"]["body"])
    plan["allWeeks"][0]["date"] = f"Apr 13, 2026 ({CANARY})"
    files["plan.json"] = json_file(plan)

    assert run_page("index.html", files, FOUND, now=NOW) == [0, True]
