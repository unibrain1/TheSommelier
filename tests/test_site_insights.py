"""Checks of the Cellar Insights page, site/insights.{html,js,css}.

The page runs in the node harness. The data comes from insights_data.build() with an
invented cellar, so the page and its writer use one contract. All years in the cellar
data are 2040 or later, so a year in the page text that comes from fixed text shows.
The expected values are literals, worked from the rows below.
"""

import copy
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from html.parser import HTMLParser
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import pytest

import insights_data
from tests.js_harness import SITE, json_file, run_page

PAGE = "insights.html"
NOW = datetime(2042, 3, 10, 10, 0, tzinfo=ZoneInfo("America/Los_Angeles"))
NO_DATA = "Cellar Insights has no data. The Status page shows the last sync."
FAILED = "Cellar Insights is not available. Refresh the page."
ERROR_PREFIX = "insights.json: load or render failed"
MOTION = {"reduce": False}
NGINX = SITE.parent / "nginx.conf"


# ---- The invented cellar ----


def _bottle(
    region: str,
    wine_type: str,
    bought: str = "10/01/2040",
    gone: str = "",
    short: str = "",
    state: str = "1",
) -> dict:
    return {
        "BottleState": state,
        "ConsumptionDate": gone,
        "PurchaseDate": bought,
        "Region": region,
        "ShortType": short,
        "Type": wine_type,
    }


def _stock(
    producer: str,
    grape: str,
    region: str,
    wine_type: str,
    end: str,
    value: str,
) -> dict:
    return {
        "EndConsume": end,
        "Producer": producer,
        "Region": region,
        "Type": wine_type,
        "Valuation": value,
        "Varietal": grape,
    }


BOTTLES = [
    *[_bottle("Bordeaux", "Red") for _ in range(3)],
    *[_bottle("Burgundy", "White", bought="05/05/2041") for _ in range(2)],
    _bottle("Bordeaux", "Red", gone="06/15/2041", short="Drank", state="0"),
    _bottle("Burgundy", "White", gone="02/02/2042", short="Restaurant", state="0"),
    _bottle("Rioja", "Red", gone="07/07/2041", short="Gift", state="0"),
    _bottle("Rioja", "White - Sparkling", bought="01/05/2042", state="-1"),
    _bottle("Rioja", "White - Sparkling", bought="01/05/2042", state="-1"),
]
INVENTORY = [
    *[
        _stock("Estate A", "Merlot", "Bordeaux", "Red", "2043", "1000")
        for _ in range(3)
    ],
    _stock("Estate B", "Chardonnay", "Burgundy", "White", "2050", "500"),
    _stock("Estate B", "Chardonnay", "Burgundy", "White", "2050", ""),
    _stock("Estate C", "Macabeo", "Rioja", "White - Sparkling", "", "0"),
    _stock("Estate C", "Macabeo", "Rioja", "White - Sparkling", "", "abc"),
]


def _build(
    bottles=BOTTLES, inventory=INVENTORY, start=date(2040, 11, 15), today=NOW.date()
) -> dict:
    return insights_data.build(bottles, inventory, start, today)


DATA = _build()


def _files(data) -> dict:
    return {"insights.json": json_file(data)}


def _run(scenario: str, data=DATA, **options):
    return run_page(PAGE, _files(data), scenario, now=NOW, **options)


STATE = """
return {
  message: page.texts('#message')[0],
  errors: page.errors,
  date: page.texts('#insights-date')[0],
  written: page.html('#insights-stats') + page.html('#insights-rack') + page.html('#insights-charts'),
};
"""


# ---- Messages ----


def test_the_page_says_loading_before_the_script_runs():
    html = (SITE / PAGE).read_text(encoding="utf-8")

    assert re.search(r'id="message" role="status">Loading\.\.\.</p>', html)


def test_good_data_leaves_no_message_and_no_error():
    state = _run(STATE)

    assert state["message"] == ""
    assert state["errors"] == []
    assert state["written"]


@pytest.mark.parametrize(
    "response",
    [None, json_file({"schema": 1, "empty": True})],
    ids=["missing", "empty"],
)
def test_no_data_shows_the_message_and_no_error(response):
    files = {} if response is None else {"insights.json": response}

    state = run_page(PAGE, files, STATE, now=NOW)

    assert state == {"message": NO_DATA, "errors": [], "date": "", "written": ""}


def _changed(path: str, value) -> dict:
    """Return DATA with one value changed. The path is keys and indexes with dots."""
    data = copy.deepcopy(DATA)
    *parents, last = [int(k) if k.isdigit() else k for k in path.split(".")]
    target = data
    for key in parents:
        target = target[key]
    # A wrong path would add a key that the page ignores.
    target[last]  # noqa: B018
    target[last] = value
    return data


WRONG_VALUES = [
    ("schema", "1"),
    ("schema", 2),
    ("today", "2042-02-30"),
    ("today", 20420310),
    ("start", "2042-03-11"),
    ("start", None),
    ("opening", -1),
    ("stats", None),
    ("stats.bottles", "7"),
    ("stats.value", 3500.5),
    ("stats.valued", None),
    ("stats.pending", "2"),
    ("stats.drunk_12m", -1),
    ("stats.due_soon", "3"),
    ("types", {}),
    ("types.0.name", 4),
    ("types.0.bottles", "3"),
    ("regions.0", None),
    ("producers.0.bottles", 1.5),
    ("grape", None),
    ("grape.name", None),
    ("grape.share", 101),
    ("history.dates", []),
    ("history.dates.1", "2040-11-15"),
    ("history.bottles", [1]),
    ("history.types.0.values", [1]),
    ("history.regions.0.values.0", "3"),
    ("flow.years", []),
    ("flow.years", list(range(501))),
    ("flow.bought", [1]),
    ("flow.removed.0", None),
    ("drunk.total", "2"),
    ("drunk.years", "2041"),
    ("drunk.types.0.values", [1]),
    ("drunk.months.0", [0] * 11),
    ("drunk.months", [[0] * 12]),
    ("windows.labels", []),
    ("windows.labels.0", 2042),
    ("windows.bottles", [1]),
    ("windows.types.0.values", [1]),
    ("windows.types.0.name", None),
    ("producers", [{"name": "P", "bottles": 1}] * 5001),
]

NOT_AVAILABLE = [
    *(
        pytest.param(json_file(_changed(path, value)), id=f"{path}-{i}")
        for i, (path, value) in enumerate(WRONG_VALUES)
    ),
    pytest.param(json_file([DATA]), id="a-list"),
    pytest.param(json_file(None), id="null"),
    pytest.param(json_file("text"), id="a-string"),
    pytest.param(json_file({"schema": 1, "empty": "yes"}), id="empty-not-true"),
    pytest.param({"body": "{not json"}, id="not-json"),
    pytest.param(json_file(DATA, status=500), id="status-500"),
    pytest.param(json_file(DATA, status=403), id="status-403"),
    pytest.param({"reject": True}, id="network"),
]


@pytest.mark.parametrize("response", NOT_AVAILABLE)
def test_a_failure_shows_not_available_with_one_error_and_no_half_page(response):
    state = run_page(PAGE, {"insights.json": response}, STATE, now=NOW)

    assert state["message"] == FAILED
    assert len(state["errors"]) == 1
    assert state["errors"][0].startswith(ERROR_PREFIX)
    assert state["written"] == ""
    assert state["date"] == ""


def _with_years(count: int) -> dict:
    """Return DATA with `count` flow years, and lists of the same length."""
    data = _changed("flow.years", list(range(count)))
    data["flow"]["bought"] = data["flow"]["removed"] = [0] * count
    return data


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (_with_years(500), ""),
        (_with_years(501), FAILED),
    ],
    ids=["500-years", "501-years"],
)
def test_the_limits_hold_when_the_list_lengths_agree(data, message):
    assert _run(STATE, data=data)["message"] == message


def test_a_bad_plan_json_does_not_stop_the_charts():
    files = {**_files(DATA), "plan.json": {"body": "{not json"}}

    state = run_page(PAGE, files, STATE, now=NOW)

    assert state["message"] == ""
    assert state["errors"] == []
    assert state["written"]


# ---- Sections, labels and tables ----


def test_the_page_has_the_title_the_date_and_the_four_counts():
    got = _run(
        "return [page.texts('.title')[0], page.texts('#insights-date')[0],"
        " page.texts('#insights-stats div')];"
    )

    assert got == [
        "Cellar Insights",
        "Your wine, 10 March 2042",
        [
            "7bottlesincludes 2 pending",
            "$3,500estimated valueCellarTracker, 4 of 7 bottles",
            "2drunk in 12 months",
            "3due soonwindow ends 2043–2044",
        ],
    ]


def test_the_sections_are_in_the_rows_of_the_mockup():
    # The writer gives the grape card its own markup, so read all cards in page order.
    got = _run(
        "return [page.count('#insights-charts .row'),"
        " page.count('#insights-charts .row section'),"
        " page.texts('#insights-charts section .kicker'),"
        " page.texts('#insights-charts section h2')];"
    )

    assert got == [
        5,
        10,
        [
            "The life of the cellar",
            "Your grape",
            "Over time",
            "Over time",
            "Looking ahead",
            "Where it is from",
            "In and out",
            "What you drank",
            "Who made it",
            "Seasons",
        ],
        [
            "From 6 bottles to 7",
            "43% Merlot",
            "Red, white and more",
            "Where they come from",
            "When to drink them",
            "Regions",
            "What came in, what went out",
            "2 bottles since November 2040",
            "Top producers",
            "When the corks come out",
        ],
    ]


def test_each_chart_has_its_label():
    labels = _run(
        "return page.attrs('#insights svg').map((a) => a['aria-label']).filter(Boolean);"
    )

    assert labels == [
        "7 bottles by type",
        "Bottles held each month since November 2040",
        "43% Merlot",
        "Bottles by type held each month",
        "Bottles by region held each month",
        "Bottles by last year of drinking window",
        "Regions",
        "Bottles bought and removed by year",
        "Bottles drunk by type and year",
        "Bottles drunk by month",
    ]


def test_each_chart_with_axis_text_is_in_a_box_that_takes_focus():
    wrappers, charts, others = _run(
        "return [page.attrs('.chart'), page.attrs('.chart svg'),"
        " [page.count('#insights-rack svg'), page.count('#insights-rack .chart'),"
        " page.count('.glass'), page.count('.chart .glass'),"
        " page.count('.donut'), page.count('.chart .donut')]];"
    )
    labels = [
        "Bottles held each month since November 2040",
        "Bottles by type held each month",
        "Bottles by region held each month",
        "Bottles by last year of drinking window",
        "Bottles bought and removed by year",
        "Bottles drunk by type and year",
        "Bottles drunk by month",
    ]

    # The window and month charts do not run to today, so they start at the left.
    latest = [True, True, True, False, True, True, False]
    assert wrappers == [
        {"class": "chart", "role": "group", "tabindex": "0", "aria-label": label}
        | ({"data-latest": ""} if ends_today else {})
        for label, ends_today in zip(labels, latest, strict=True)
    ]
    assert [svg["aria-label"] for svg in charts] == labels
    # The rack, the glass and the donut are drawn, and they have no box.
    assert others == [1, 0, 1, 0, 1, 0]


def test_a_chart_that_runs_to_today_starts_at_its_right_end():
    scrolls = _run("return page.scrolls('.chart');")

    assert scrolls == [1000, 1000, 1000, 0, 1000, 1000, 0]


@pytest.mark.parametrize(
    ("count", "note", "dots"),
    [
        (300, "one bottle", 300),
        (301, "2 bottles", 151),
        (900, "3 bottles", 300),
    ],
)
def test_a_tall_window_column_draws_at_most_300_dots(count, note, dots):
    data = _changed("windows.types.0.values.1", count)
    data["windows"]["bottles"][1] = count

    circles, notes, html = _run(
        "return [page.attrs('circle.drop'), page.texts('.chart-note'),"
        " page.html('#insights-charts')];",
        data=data,
    )

    assert f"One dot is {note}, at the last year of its drinking window." in notes
    column = [c for c in circles if c["data-tip"] == f"’43: {count} bottles"]
    assert len(column) == dots
    # 82.5 is the center of the second column. Its label keeps the true count.
    assert re.findall(r'<text class="val" x="82\.5"[^>]*>([^<]*)</text>', html) == [
        str(count)
    ]


# ---- Colors ----

RED, WHITE, SPARKLING = "#8b3a3a", "#c49b2a", "#29abe0"


def _chart_parts(html: str, label: str) -> tuple[list, str]:
    """Return the (name, color) pairs of the legend of a chart, and its SVG."""
    found = re.search(
        r'<div class="legend">((?:(?!</div>).)*)</div>'
        rf'<div class="chart"[^>]*aria-label="{label}"><svg[^>]*>(.*?)</svg>',
        html,
    )
    assert found, f"no legend and chart: {label}"
    legend = re.findall(r'background:(#\w+)"></i>([^<]+)', found[1])
    return [(name.strip(), color) for color, name in legend], found[2]


def _colors_by_tip(marks: list[dict], attribute: str) -> set[tuple[str, str]]:
    return {(m["data-tip"], m[attribute]) for m in marks}


def test_each_wine_type_has_its_color_in_the_fills_and_the_legends():
    html, rack, dots, bars = _run(
        "return [page.html('#insights'), page.attrs('#insights-rack path'),"
        " page.attrs('circle.drop'),"
        " page.attrs('rect').filter((a) => a.fill)];"
    )
    types = [("Red", RED), ("White", WHITE), ("Sparkling", SPARKLING)]

    assert _colors_by_tip(rack, "fill") == {
        ("Red: 3 bottles", RED),
        ("White: 2 bottles", WHITE),
        ("Sparkling: 2 bottles", SPARKLING),
    }
    assert _colors_by_tip(dots, "fill") == {
        ("’43: 3 bottles", RED),
        ("’50: 2 bottles", WHITE),
        ("none: 2 bottles", SPARKLING),
    }
    # The rects of the drunk chart. The bars of bought and removed say the word.
    drunk = [b for b in bars if not b["data-tip"].endswith(("bought", "removed"))]
    assert _colors_by_tip(drunk, "fill") == {
        ("2041 Red: 1", RED),
        ("2042 White: 1", WHITE),
    }
    legend, area = _chart_parts(html, "Bottles by type held each month")
    assert legend == types
    assert re.findall(r'<path [^>]*fill="(#\w+)"', area) == [RED, WHITE, SPARKLING]
    assert _chart_parts(html, "Bottles by last year of drinking window")[0] == types
    assert _chart_parts(html, "Bottles drunk by type and year")[0] == types[:2]
    # The legend under the rack.
    assert re.findall(
        r'background:(#\w+)"></i>([^<]+)', html.split('id="insights-charts"')[0]
    ) == [(color, name) for name, color in types]


def test_each_region_has_one_color_in_the_area_chart_and_the_donut():
    html, segments = _run(
        "return [page.html('#insights-charts'), page.attrs('circle.seg')];"
    )
    regions = [("Bordeaux", "#325d88"), ("Burgundy", "#b06a3b"), ("Rioja", "#4f8a6b")]

    legend, area = _chart_parts(html, "Bottles by region held each month")
    assert legend == regions
    assert re.findall(r'<path [^>]*fill="(#\w+)"', area) == [c for _, c in regions]
    assert [(s["data-tip"].split(":")[0], s["stroke"]) for s in segments] == regions
    donut_list = html.split('<div class="donutwrap">')[1].split("</ul>")[0]
    assert re.findall(r'background:(#\w+)"></i>([^<]+?) <b>', donut_list) == [
        (color, name) for name, color in regions
    ]


def test_the_chart_notes_name_the_start_of_the_history():
    notes = _run("return page.texts('.chart-note');")

    assert notes == [
        "Bottles held since November 2040, pending included.",
        "Bottles held at each month end.",
        "Bottles held at each month end.",
        "One dot is one bottle, at the last year of its drinking window.",
        "Counted after the start of November 2040. 2040 is a part year.",
        "Drunk at home, at a restaurant or with friends.",
        "A larger circle is more bottles.",
    ]


@pytest.mark.parametrize(
    ("start", "month"),
    [(None, "October 2040"), (date(2040, 9, 1), "September 2040")],
    ids=["no-start-setting", "start-before-the-first-purchase"],
)
def test_the_chart_notes_without_opening_stock_count_from_the_month(start, month):
    notes = _run("return page.texts('.chart-note');", data=_build(start=start))

    assert f"Bottles held since {month}, pending included." in notes
    assert f"Counted from {month}. 2040 is a part year." in notes


def test_a_history_from_the_first_of_january_has_no_part_year():
    notes = _run(
        "return page.texts('.chart-note');", data=_build(start=date(2041, 1, 1))
    )

    assert "Counted after the start of January 2041." in notes


@pytest.mark.parametrize(
    "start", [date(2040, 11, 15), None], ids=["opening-stock", "no-opening-stock"]
)
def test_the_page_does_not_say_import_or_first_purchase(start):
    text = _run("return page.html('body');", data=_build(start=start))

    assert "Bottles held since" in text
    assert not re.findall(r"(?i)\bimport|first purchase", text)


def test_the_seven_tables_hold_the_values_of_the_data():
    tables = _run(
        "return page.attrs('details').map((_, i) => {"
        "  const box = page.html('#insights-charts').split('<details>')[i + 1]"
        "    .split('</details>')[0];"
        "  return [...box.matchAll(/<tr>(.*?)<\\/tr>/g)].map((r) =>"
        "    [...r[1].matchAll(/<t[hd]>(.*?)<\\/t[hd]>/g)].map((c) => c[1]));"
        "});"
    )

    assert len(tables) == 7
    life, types, regions, windows, flow, drunk, months = tables
    assert life[0] == ["Date", "Held"]
    assert life[1] == ["15 Nov 2040", "6"]
    assert life[-1] == ["10 Mar 2042", "7"]
    assert ["31 May 2041", "8"] in life
    assert len(life) == 19
    assert types[0] == ["Date", "Red", "White", "Sparkling"]
    assert types[-1] == ["10 Mar 2042", "3", "2", "2"]
    assert regions[0] == ["Date", "Bordeaux", "Burgundy", "Rioja"]
    assert regions[1] == ["15 Nov 2040", "4", "1", "1"]
    assert regions[-1] == ["10 Mar 2042", "3", "2", "2"]
    assert windows[0] == ["Window ends", "Bottles"]
    assert windows[1:3] == [["≤2042", "0"], ["’43", "3"]]
    assert windows[9] == ["’50", "2"]
    assert windows[-1] == ["none", "2"]
    assert flow == [
        ["Year", "Bought", "Removed"],
        ["2040", "0", "0"],
        ["2041", "2", "2"],
        ["2042", "2", "1"],
    ]
    assert drunk == [
        ["Year", "Red", "White"],
        ["2040", "0", "0"],
        ["2041", "1", "0"],
        ["2042", "0", "1"],
    ]
    assert months[0] == [
        "Year", "Jan", "Feb", "Mar", "Apr", "May", "Jun",
        "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
    ]  # fmt: skip
    assert months[2] == ["2041", "0", "0", "0", "0", "0", "1"] + ["0"] * 6
    assert months[3] == ["2042", "0", "1"] + ["0"] * 10


def test_the_life_chart_marks_the_start_the_peak_and_today():
    assert _run("return page.texts('text.note');") == [
        "Start 6",
        "Peak 8",
        "Today 7",
    ]


def test_the_producers_and_the_regions_show_their_counts():
    got = _run("return [page.texts('.prow'), page.texts('.donutwrap li')];")

    assert got == [
        ["Estate A3", "Estate B2", "Estate C2"],
        ["Bordeaux 3", "Burgundy 2", "Rioja 2"],
    ]


def test_the_rack_has_one_bottle_shape_for_each_bottle():
    assert _run("return page.count('#insights-rack path');") == 7


def test_a_very_large_cellar_draws_fewer_shapes_and_says_so():
    data = _changed("types.0.bottles", 3000)

    got = _run(
        "return [page.count('#insights-rack path'), page.texts('#insights-rack .chart-note')];",
        data=data,
    )

    # 3004 bottles at 3 bottles for each shape.
    assert got == [1002, ["One shape is 3 bottles."]]


# ---- Sizes and positions ----


def _svg(html: str, label: str) -> tuple[int, int, str]:
    """Return the width, the height and the content of the SVG of a chart."""
    found = re.search(
        rf'aria-label="{label}"><svg viewbox="0 0 (\d+) (\d+)"[^>]*>(.*?)</svg>', html
    )
    assert found, f"no chart: {label}"
    return int(found[1]), int(found[2]), found[3]


def _marks(body: str, tag: str) -> list[dict[str, str]]:
    """Return the attributes of each `tag` element of an SVG."""
    return [
        dict(re.findall(r'([\w-]+)="([^"]*)"', attrs))
        for attrs in re.findall(rf"<{tag} ([^>]*)>", body)
    ]


def _legend_counts(html: str, label: str) -> list[tuple[str, str]]:
    """Return the (name, count) pairs of the legend of a chart."""
    found = re.search(
        r'<div class="legend">((?:(?!</div>).)*)</div>'
        rf'<div class="chart"[^>]*aria-label="{label}">',
        html,
    )
    assert found, f"no legend and chart: {label}"
    return re.findall(r"</i>([^<]+) <b>([^<]*)</b>", found[1])


def _charts_html(data) -> str:
    return _run("return page.html('#insights-charts');", data=data)


def _uneven_history() -> dict:
    """Return DATA with three dates that are 31 days and then 69 days apart."""
    series = [
        {"name": "Red", "values": [1, 5, 2]},
        {"name": "White", "values": [1, 3, 4]},
    ]
    return _changed(
        "history",
        {
            "dates": ["2041-11-30", "2041-12-31", "2042-03-10"],
            "bottles": [2, 8, 6],
            "types": series,
            "regions": series,
        },
    )


def test_the_life_chart_places_each_date_by_time_and_count():
    _, _, body = _svg(
        _charts_html(_uneven_history()), "Bottles held each month since November 2041"
    )
    points = _marks(body, "circle")
    floor = float(re.match(r"M[\d.]+ ([\d.]+)L", _marks(body, "path")[0]["d"])[1])

    assert [p["data-tip"] for p in points] == [
        "30 Nov 2041: 2 bottles",
        "31 Dec 2041: 8 bottles",
        "10 Mar 2042: 6 bottles",
    ]
    x = [float(p["cx"]) for p in points]
    assert x[0] < x[1] < x[2]
    assert (x[1] - x[0]) / (x[2] - x[0]) == pytest.approx(31 / 100, abs=0.001)
    # The height above the floor is the same for each bottle.
    per_bottle = [(floor - float(p["cy"])) / held for p, held in zip(points, [2, 8, 6])]
    assert per_bottle[0] > 0
    assert per_bottle == pytest.approx([per_bottle[0]] * 3, abs=0.05)


@pytest.mark.parametrize(
    "label", ["Bottles by type held each month", "Bottles by region held each month"]
)
def test_each_stacked_area_starts_on_the_top_edge_of_the_area_below(label):
    _, _, body = _svg(_charts_html(_uneven_history()), label)
    paths = [p["d"].strip("MZ").split("L") for p in _marks(body, "path")]
    (first_top, first_base), (second_top, second_base) = [
        (points[:3], points[3:][::-1]) for points in paths
    ]

    assert second_base == first_top
    assert len({point.split()[1] for point in first_base}) == 1
    x, y = zip(*(map(float, point.split()) for point in second_top))
    assert (x[1] - x[0]) / (x[2] - x[0]) == pytest.approx(31 / 100, abs=0.001)
    # The top of the stack is 2, 8 and 6 bottles above the floor.
    floor = float(first_base[0].split()[1])
    per_bottle = [(floor - top) / held for top, held in zip(y, [2, 8, 6])]
    assert per_bottle == pytest.approx([per_bottle[0]] * 3, abs=0.05)


@pytest.mark.parametrize(
    "label", ["Bottles by type held each month", "Bottles by region held each month"]
)
def test_a_stacked_chart_shows_each_date_in_its_tip_and_the_latest_in_its_legend(
    label,
):
    html = _charts_html(_uneven_history())
    _, _, body = _svg(html, label)

    assert [r["data-tip"] for r in _marks(body, "rect")] == [
        "Nov 2041: Red 1, White 1",
        "Dec 2041: Red 5, White 3",
        "Mar 2042: Red 2, White 4",
    ]
    assert _legend_counts(html, label) == [("Red", "2"), ("White", "4")]


def test_the_bought_and_removed_bars_have_the_height_of_their_counts():
    data = _changed("flow.bought", [1, 2, 0])
    data["flow"]["removed"] = [0, 5, 3]

    _, height, body = _svg(_charts_html(data), "Bottles bought and removed by year")
    bars = {r["data-tip"]: r for r in _marks(body, "rect")}

    counts = {
        "2040: 1 bought": 1,
        "2041: 2 bought": 2,
        "2041: 5 removed": 5,
        "2042: 3 removed": 3,
    }
    assert set(bars) == set(counts)
    y = {tip: float(bar["y"]) for tip, bar in bars.items()}
    tall = {tip: float(bar["height"]) for tip, bar in bars.items()}
    per_bottle = [tall[tip] / count for tip, count in counts.items()]
    assert per_bottle[0] > 0
    assert per_bottle == pytest.approx([per_bottle[0]] * 4, abs=0.1)
    for tip in counts:
        assert 0 <= y[tip] < y[tip] + tall[tip] <= height, tip
    # Bought bars stand on one line, and removed bars hang from a line below it.
    bought = [y[tip] + tall[tip] for tip in counts if tip.endswith("bought")]
    removed = [y[tip] for tip in counts if tip.endswith("removed")]
    assert bought == pytest.approx([bought[0]] * 2, abs=0.1)
    assert removed == [removed[0]] * 2
    assert bought[0] < removed[0]


def test_the_drunk_bars_stack_with_the_height_of_their_counts():
    data = _changed(
        "drunk.types",
        [{"name": "Red", "values": [3, 4, 1]}, {"name": "White", "values": [0, 2, 0]}],
    )

    _, height, body = _svg(_charts_html(data), "Bottles drunk by type and year")
    bars = {r["data-tip"]: r for r in _marks(body, "rect")}

    counts = {"2040 Red: 3": 3, "2041 Red: 4": 4, "2041 White: 2": 2, "2042 Red: 1": 1}
    assert set(bars) == set(counts)
    y = {tip: float(bar["y"]) for tip, bar in bars.items()}
    # A bar is 2 units short, which leaves the gap between two types.
    full = {tip: float(bar["height"]) + 2 for tip, bar in bars.items()}
    per_bottle = [full[tip] / count for tip, count in counts.items()]
    assert per_bottle == pytest.approx([per_bottle[0]] * 4, abs=0.1)
    for tip in counts:
        assert 0 <= y[tip] < y[tip] + full[tip] - 2 <= height, tip
    assert y["2041 White: 2"] + full["2041 White: 2"] == pytest.approx(
        y["2041 Red: 4"], abs=0.1
    )
    floors = [y[tip] + full[tip] for tip in counts if "Red" in tip]
    assert floors == pytest.approx([floors[0]] * 3, abs=0.1)
    assert re.findall(r'<text class="val"[^>]*>([^<]*)</text>', body) == ["3", "6", "1"]


def test_each_season_circle_is_under_its_month_with_the_area_of_its_count():
    months = [[0] * 12 for _ in range(3)]
    months[1][0], months[1][3], months[1][11] = 1, 4, 9
    data = _changed("drunk.months", months)

    _, _, body = _svg(_charts_html(data), "Bottles drunk by month")
    month_x = {
        text: x
        for x, text in re.findall(
            r'<text class="ax" x="([\d.]+)"[^>]*>([A-Z][a-z]{2})</text>', body
        )
    }
    circles = _marks(body, "circle")

    assert list(month_x) == [
        "Jan", "Feb", "Mar", "Apr", "May", "Jun",
        "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
    ]  # fmt: skip
    across = [float(x) for x in month_x.values()]
    assert across == sorted(set(across))
    assert [(c["data-tip"], float(c["cx"]), c["r"]) for c in circles] == [
        ("Jan 2041: 1", float(month_x["Jan"]), "7.3"),
        ("Apr 2041: 4", float(month_x["Apr"]), "14.7"),
        ("Dec 2041: 9", float(month_x["Dec"]), "22.0"),
    ]


def test_each_producer_bar_has_the_width_of_its_count():
    styles = _run("return page.attrs('.prow i').map((a) => a.style);")

    assert [s.split(";")[0] for s in styles] == [
        "--w:100.0%",
        "--w:66.7%",
        "--w:66.7%",
    ]


def test_each_donut_segment_has_the_share_and_the_start_of_its_region():
    data = _changed(
        "regions",
        [
            {"name": "Bordeaux", "bottles": 6},
            {"name": "Burgundy", "bottles": 3},
            {"name": "Rioja", "bottles": 1},
        ],
    )

    segments = _run("return page.attrs('circle.seg');", data=data)

    # The circle is 100 units long. A segment is 0.6 short, which leaves a gap.
    # The offset 25 is the top, and each segment starts where the last one ends.
    assert [(s["style"].split(";")[0], s["stroke-dashoffset"]) for s in segments] == [
        ("--p:59.40", "25.00"),
        ("--p:29.40", "-35.00"),
        ("--p:9.40", "-65.00"),
    ]


@pytest.mark.parametrize(("share", "level"), [(0, 140), (50, 75), (100, 10)])
def test_the_glass_fills_to_the_share_of_the_grape(share, level):
    # The bowl of the glass is from y 10 at the rim to y 140 at the bottom.
    data = _changed("grape.share", share)

    waves = _run("return page.attrs('path.wave');", data=data)

    assert [float(w["d"].split()[1]) for w in waves] == [level]


# ---- Fixed text ----


@pytest.mark.parametrize("name", [PAGE, "insights.js"])
def test_the_page_source_has_no_fixed_year_or_event_text(name):
    text = (SITE / name).read_text(encoding="utf-8")

    assert not re.findall(r"\b20\d\d\b", text)
    assert not re.findall(r"(?i)proposal|coming later|clean-?up|value over time", text)
    assert not re.findall(
        r"(?i)\b(january|february|march|april|may|june|july|august|september|october"
        r"|november|december)\s+\d",
        text,
    )


def test_the_shown_text_names_only_years_of_the_data():
    text = _run("return page.html('body');")

    years = set(re.findall(r"(?<![\d.,])20\d\d(?![\d.])", text))
    # 2052 is the last window label, today's year plus 10.
    assert years == {"2040", "2041", "2042", "2043", "2044", "2052"}
    assert not re.findall(r"(?i)proposal|coming later|clean-?up", text)


# ---- Little data ----

_LONE = _bottle("", "", bought="")
_BLANK = _stock("", "", "", "", "", "")
LITTLE = {
    "one-bottle-start-today": _build([_bottle("", "Red")], [_BLANK], start=NOW.date()),
    "no-usable-date": _build([_LONE], [_BLANK], start=None),
    "nothing-drunk": _build([_bottle("A", "Red")], [_BLANK], start=date(2042, 3, 1)),
    "bought-today": _build(
        [_bottle("A", "Red", bought="03/10/2042")], [_BLANK], start=None
    ),
    "all-zero-lists": {
        **_changed("types", []),
        "regions": [],
        "producers": [],
        "history": {
            "dates": ["2042-03-10"],
            "bottles": [0],
            "types": [],
            "regions": [],
        },
    },
}


@pytest.mark.parametrize("data", LITTLE.values(), ids=LITTLE)
@pytest.mark.parametrize("browser", [None, MOTION], ids=["still", "motion"])
def test_little_data_draws_with_no_nan_or_undefined(data, browser):
    scenario = (
        "if (page.intersect) { page.intersect(true); page.advance(700);"
        " page.advance(2000); }"
        "return [page.texts('#message')[0], page.errors, page.html('body'),"
        " page.count('#insights-charts section')];"
    )

    message, errors, html, sections = _run(scenario, data=data, browser=browser)

    assert (message, errors, sections) == ("", [], 10)
    assert not re.findall(r"NaN|undefined|Infinity|\[object|>null<", html)


def test_one_bottle_is_singular():
    data = LITTLE["one-bottle-start-today"]

    got = _run("return page.texts('#insights-charts section h2');", data=data)

    assert got[0] == "1 bottle"
    assert got[7] == "0 bottles since March 2042"


# ---- Motion ----

COUNTS = "page.texts('.count')"
FINAL = ["7", "$3,500", "2", "3", "43", "2"]


@pytest.mark.parametrize(
    "browser",
    [
        None,
        {"reduce": True},
        {"media": False},
        {"observer": False},
    ],
    ids=["no-support", "reduce", "no-matchMedia", "no-observer"],
)
def test_with_no_motion_the_page_shows_the_final_values(browser):
    scenario = (
        f"return [{COUNTS}, page.attrs('#insights')[0].class,"
        " page.observed ? page.observed() : [],"
        " page.pending ? page.pending() : null,"
        " page.texts('#message')[0], page.errors];"
    )

    values, classes, observed, pending, message, errors = _run(
        scenario, browser=browser
    )

    assert (message, errors) == ("", [])

    assert values == FINAL
    assert classes == "insights"
    assert observed == []
    assert pending in (None, {"frames": 0, "timers": 0})


def test_reduced_motion_asks_the_reduce_query():
    got = _run("return page.queries;", browser={"reduce": True})

    assert got == ["(prefers-reduced-motion: reduce)"]


def test_motion_observes_each_block_and_starts_no_count_before_it_shows():
    got = _run(
        f"return [page.attrs('#insights')[0].class, page.observed(), {COUNTS},"
        " page.pending()];",
        browser=MOTION,
    )

    classes, observed, values, pending = got
    assert classes.split() == ["insights", "motion"]
    # The hero and the ten cards.
    assert len(observed) == 11
    assert observed[0] == "hero reveal"
    assert all("reveal" in name.split() for name in observed)
    assert values == FINAL
    assert pending == {"frames": 0, "timers": 0}


def test_a_block_that_is_not_in_view_stays_off():
    got = _run(
        "page.intersect(false); return [page.observed().length, page.count('.on'),"
        " page.pending()];",
        browser=MOTION,
    )

    assert got == [11, 0, {"frames": 0, "timers": 0}]


def test_a_block_in_view_counts_up_from_zero_to_the_final_values():
    scenario = f"""
      page.intersect(true);
      const zero = {COUNTS};
      const on = [page.count('.on'), page.observed().length];
      page.advance(700, {{ timers: false }});
      const half = {COUNTS};
      page.advance(700, {{ timers: false }});
      const end = {COUNTS};
      return [zero, on, half, end, page.pending().frames];
    """

    zero, on, half, end, frames = _run(scenario, browser=MOTION)

    assert zero == ["0", "$0", "0", "0", "0", "0"]
    assert on == [11, 0]
    # Cubic ease out at half of the time gives 7/8 of the value.
    assert half == ["6", "$3,063", "2", "3", "38", "2"]
    assert end == FINAL
    assert frames == 0


def test_with_no_frames_the_timer_sets_the_final_values():
    scenario = f"""
      page.intersect(true);
      page.advance(1599, {{ frames: false }});
      const early = {COUNTS};
      page.advance(1, {{ frames: false }});
      const late = {COUNTS};
      page.advance(100);
      return [early, late, {COUNTS}, page.pending()];
    """

    early, late, after, pending = _run(scenario, browser=MOTION)

    assert early == ["0", "$0", "0", "0", "0", "0"]
    assert late == FINAL
    assert after == FINAL
    assert pending == {"frames": 0, "timers": 0}


def test_only_the_block_in_view_turns_on():
    got = _run(
        "page.intersect(true, 0); return [page.attrs('.on').map((a) => a.class),"
        f" page.observed().length, {COUNTS}];",
        browser=MOTION,
    )

    # The hero holds the first four counts. The other two wait for their cards.
    assert got == [["hero reveal on"], 10, ["0", "$0", "0", "0", "43", "2"]]


# ---- Tooltip ----


def test_the_tooltip_shows_the_text_of_the_mark_under_the_pointer():
    scenario = """
      page.move('#insights-rack path', 0, 100, 50);
      const shown = [page.texts('#insights-tip')[0], page.style('#insights-tip')];
      page.move('.title', 0, 100, 50);
      const off = page.style('#insights-tip').display;
      page.move('#insights-rack path', 6, 100, 50);
      page.leave('#insights');
      return [shown, off, page.texts('#insights-tip')[0], page.style('#insights-tip').display];
    """

    shown, off, last, left = _run(scenario, browser={"width": 1000})

    assert shown == [
        "Red: 3 bottles",
        {"display": "block", "left": "112px", "top": "62px"},
    ]
    assert off == "none"
    assert last == "Sparkling: 2 bottles"
    assert left == "none"


# The shown tooltip of the harness is 100 wide, and the page keeps 8 more free.
@pytest.mark.parametrize(("width", "left"), [(400, "292px"), (5, "0px")])
def test_the_tooltip_stays_in_the_window(width, left):
    scenario = (
        "page.move('#insights-rack path', 0, 390, 0);"
        "return page.style('#insights-tip').left;"
    )

    assert _run(scenario, browser={"width": width}) == left


# ---- Escaping ----

CANARY = """\" data-canary="1"><b class="canary">x</b>'&amp;"""
FOUND = """
  return [page.count('.canary') + page.count('[data-canary]'),
          page.texts('body')[0].includes(%s)];
""" % json.dumps(CANARY)


def _leaves(value, path=()):
    if isinstance(value, dict):
        items = value.items()
    elif isinstance(value, list):
        items = enumerate(value)
    else:
        return [path]
    return [leaf for key, child in items for leaf in _leaves(child, (*path, key))]


def test_no_json_field_adds_markup_and_only_the_names_show():
    def load(path):
        data = copy.deepcopy(DATA)
        target = data
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = CANARY
        return _run(FOUND, data=data)

    paths = _leaves(DATA)
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(load, paths))

    raw = [p for p, (added, _) in zip(paths, results, strict=True) if added]
    shown = {
        re.sub(r"\.\d+", "", ".".join(map(str, p)))
        for p, (_, text) in zip(paths, results, strict=True)
        if text
    }
    assert not raw, f"fields that go into the page without escapeHtml(): {raw}"
    assert shown == {
        "types.name",
        "grape.name",
        "history.types.name",
        "history.regions.name",
        "regions.name",
        "producers.name",
        "drunk.types.name",
        "windows.labels",
    }


# ---- CSS ----


def _css() -> str:
    text = (SITE / "insights.css").read_text(encoding="utf-8")
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)


def _blocks(css: str) -> list[tuple[str, str]]:
    """Return (head, body) of each top-level block."""
    blocks, depth, head, start = [], 0, "", 0
    for i, char in enumerate(css):
        if char == "{":
            if depth == 0:
                head, start = css[start:i].strip(), i + 1
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                blocks.append((head, css[start:i]))
                start = i + 1
    assert depth == 0 and not css[start:].strip()
    return blocks


def _style_rules(css: str) -> list[tuple[str, str]]:
    """Return (selector list, body) of each style rule, without keyframe steps."""
    rules = []
    for head, body in _blocks(css):
        if head.startswith("@media"):
            rules += _style_rules(body)
        elif not head.startswith("@keyframes"):
            rules.append((head, body))
    return rules


def test_each_selector_is_scoped_to_the_insights_page():
    rules = _style_rules(_css())

    assert len(rules) > 50
    loose = [
        part.strip()
        for selectors, _ in rules
        for part in selectors.split(",")
        if not re.match(r"\.insights(?![\w-])", part.strip())
    ]
    assert loose == []


def test_each_keyframe_name_has_the_page_prefix():
    names = re.findall(r"@keyframes\s+([\w-]+)", _css())

    assert names
    assert [name for name in names if not name.startswith("insights-")] == []


def test_all_motion_is_inside_the_no_preference_media_rule():
    motion = "@media (prefers-reduced-motion: no-preference)"
    blocks = _blocks(_css())
    inside = [body for head, body in blocks if head == motion]
    assert len(inside) == 1
    outside = "".join(f"{head}{{{body}}}" for head, body in blocks if head != motion)

    moving = r"animation|transition|@keyframes|\.motion|opacity:\s*0\s*[;}]"
    assert re.findall(moving, outside) == []
    assert {"animation", "transition", "@keyframes"} <= set(
        re.findall(moving, inside[0])
    )


def test_a_narrow_screen_keeps_the_chart_text_and_scrolls_the_box():
    narrow = [b for h, b in _blocks(_css()) if h == "@media (max-width: 1000px)"]

    assert len(narrow) == 1
    rules = {
        selector: dict(
            tuple(part.strip() for part in line.split(":", 1))
            for line in body.split(";")
            if line.strip()
        )
        for selector, body in _style_rules(narrow[0])
    }
    assert rules[".insights section"]["flex-basis"] == "100%"
    assert rules[".insights .chart"]["overflow-x"] == "auto"
    assert rules[".insights .chart svg"]["min-width"] == "540px"


# ---- Content security policy ----


def _csp() -> dict[str, list[str]]:
    text = NGINX.read_text(encoding="utf-8")
    found = re.findall(r'add_header Content-Security-Policy "([^"]+)"', text)
    assert len(found) == 1
    return {
        words[0]: words[1:]
        for words in (part.split() for part in found[0].split(";"))
        if words
    }


def _allowed(csp: dict, directive: str, url: str) -> bool:
    sources = csp.get(directive, csp["default-src"])
    parts = urlsplit(url)
    if parts.scheme == "data":
        return "data:" in sources
    if not parts.scheme and not parts.netloc:
        return "'self'" in sources
    return f"{parts.scheme}://{parts.netloc}" in sources


class _Resources(HTMLParser):
    """Collect (directive, URL) of each file that the page loads."""

    def __init__(self):
        super().__init__()
        self.found = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "script":
            self.found.append(("script-src", attrs["src"]))
        elif tag == "img":
            self.found.append(("img-src", attrs["src"]))
        elif tag == "link":
            directive = {"stylesheet": "style-src"}.get(attrs["rel"], "img-src")
            self.found.append((directive, attrs["href"]))
        else:
            assert "src" not in attrs, f"<{tag} src>: add its CSP directive"


def test_the_csp_allows_each_url_of_the_page():
    parser = _Resources()
    parser.feed((SITE / PAGE).read_text(encoding="utf-8"))
    urls = list(parser.found)
    for sheet in ("style.css", "insights.css"):
        css = (SITE / sheet).read_text(encoding="utf-8")
        assert "@import" not in css
        urls += [("img-src", u) for u in re.findall(r"url\(['\"]?([^'\")]+)", css)]
    fetched, written = _run(
        "return [page.fetched.map((f) => f[0]), page.html('body')];"
    )
    urls += [("connect-src", url) for url in fetched]
    assert not re.search(
        r"\s(src|href)=", written.split("<main", 1)[1].split("</main>")[0]
    )

    assert ("connect-src", "insights.json") in urls
    assert ("script-src", "insights.js") in urls
    assert ("style-src", "insights.css") in urls
    csp = _csp()
    assert [(d, u) for d, u in urls if not _allowed(csp, d, u)] == []
    assert any(urlsplit(url).hostname == "fonts.googleapis.com" for _, url in urls)
    # The Google Fonts stylesheet loads its font files from this host.
    assert _allowed(csp, "font-src", "https://fonts.gstatic.com/s/font.woff2")
    # The page writes style attributes.
    assert "'unsafe-inline'" in csp["style-src"]


def test_the_csp_check_refuses_another_host():
    csp = _csp()

    assert not _allowed(csp, "script-src", "https://cdn.example.com/chart.js")
    assert not _allowed(csp, "connect-src", "https://example.com/insights.json")
    assert not _allowed(csp, "font-src", "fonts/local.woff2")
