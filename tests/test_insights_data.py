"""Tests for insights_data.py, the data of the Cellar Insights page.

The cellar here is invented. Each expected value is a literal that was counted
by hand from the rows below.
"""

import json
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

import insights_data
from tests.helpers import BOTTLES_HEADER, bottle_row, tsv_text, write_tsv

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "insights_data.py"

TODAY = date(2025, 3, 10)
START = date(2024, 11, 15)
EMPTY_TEXT = '{"schema": 1, "empty": true}\n'

INVENTORY_HEADER = [
    "EndConsume",
    "Producer",
    "Region",
    "Type",
    "Valuation",
    "Varietal",
    "Wine",
    "Location",
    "Bin",
    "Price",
    "StoreName",
]


def cellar_bottles() -> list[dict]:
    """Return the invented Table=Bottles rows. The comments name the case."""
    return [
        # held all the time
        bottle_row("1/10/2024"),
        # bought on the start date: opening stock, not a purchase
        bottle_row("11/15/2024"),
        # bought the day after the start: a purchase
        bottle_row("11/16/2024"),
        # drunk on the start date: not held, not removed, not drunk
        bottle_row(
            "2/1/2024",
            "11/15/2024",
            short_type="Drank",
            wine_type="White",
            region="Beta",
            state="0",
        ),
        # drunk the day after the start
        bottle_row(
            "2/1/2024",
            "11/16/2024",
            short_type="Drank",
            wine_type="White",
            region="Beta",
            state="0",
        ),
        # consumed on a month end: not held at that month end
        bottle_row("3/1/2024", "12/31/2024", short_type="Restaurant", state="0"),
        bottle_row(
            "12/1/2024",
            "1/5/2025",
            short_type="Drank friend",
            wine_type="Sparkling",
            region="Gamma",
            state="0",
        ),
        # bought on a month end: held at that month end. Pending.
        bottle_row("1/31/2025", wine_type="Rosé", region="Delta", state="-1"),
        # removed, but not drunk
        bottle_row(
            "1/2/2024", "2/10/2025", short_type="Gift", region="Beta", state="0"
        ),
        # bought today. Pending.
        bottle_row("3/10/2025", region="Gamma", state="-1"),
        # a purchase date after today
        bottle_row("3/11/2025"),
        # bought and drunk after the start
        bottle_row("11/20/2024", "12/1/2024", short_type="Drank", state="0"),
        # bought after the start, still held
        bottle_row("12/15/2024"),
    ]


def stock_row(
    end: str,
    *,
    wine_type: str = "Red",
    value: str = "",
    region: str = "Alpha",
    producer: str = "Estate A",
    varietal: str = "Merlot",
) -> dict:
    return {
        "EndConsume": end,
        "Producer": producer,
        "Region": region,
        "Type": wine_type,
        "Valuation": value,
        "Varietal": varietal,
    }


def cellar_inventory() -> list[dict]:
    """Return ten held bottles. The windows are read against the year 2025."""
    return [
        stock_row("2020", value="10"),
        stock_row("2025", value="20.4"),
        stock_row("2026", value="30"),
        stock_row("2027", value="40.2", producer="Estate B"),
        stock_row(
            "2028", value="0", region="Delta", producer="Estate B", varietal="Syrah"
        ),
        stock_row("2034", region="Gamma", producer="Estate C", varietal="Syrah"),
        stock_row(
            "2035",
            wine_type="White",
            region="Gamma",
            producer="Estate D",
            varietal="Syrah",
        ),
        stock_row(
            "2060",
            wine_type="White",
            region="",
            producer="Estate E",
            varietal="Gamay",
        ),
        stock_row(
            "",
            wine_type="Rosé",
            region="Epsilon",
            producer="Estate F",
            varietal="Gamay",
        ),
        stock_row(
            "0",
            wine_type="Sparkling",
            region="Epsilon",
            producer="Estate G",
            varietal="Chardonnay",
        ),
    ]


def build(bottles=None, inventory=None, start=START, today=TODAY) -> dict:
    return insights_data.build(
        cellar_bottles() if bottles is None else bottles,
        cellar_inventory() if inventory is None else inventory,
        start,
        today,
    )


def series(*pairs) -> list[dict]:
    return [{"name": name, "values": values} for name, values in pairs]


def counts(*pairs) -> list[dict]:
    return [{"name": name, "bottles": n} for name, n in pairs]


# --- With a start date ------------------------------------------------------


def test_build_with_start_gives_the_dates_and_opening_stock():
    data = build()

    assert (data["schema"], data["today"], data["start"]) == (
        1,
        "2025-03-10",
        "2024-11-15",
    )
    assert data["opening"] == 5
    assert data["history"]["dates"] == [
        "2024-11-15",
        "2024-11-30",
        "2024-12-31",
        "2025-01-31",
        "2025-02-28",
        "2025-03-10",
    ]


def test_build_with_start_gives_bottles_held_at_each_date():
    history = build()["history"]

    assert history["bottles"] == [5, 6, 6, 6, 5, 6]
    assert history["types"] == series(
        ("Red", [4, 6, 5, 5, 4, 5]),
        ("White", [1, 0, 0, 0, 0, 0]),
        ("Rosé", [0, 0, 0, 1, 1, 1]),
        ("Sparkling", [0, 0, 1, 0, 0, 0]),
    )
    # Gamma has the fewest bottles over the history, so it is in Other.
    assert history["regions"] == series(
        ("Alpha", [3, 5, 4, 4, 4, 4]),
        ("Beta", [2, 1, 1, 1, 0, 0]),
        ("Delta", [0, 0, 0, 1, 1, 1]),
        ("Other", [0, 0, 1, 0, 0, 1]),
    )


def test_build_with_start_counts_events_only_after_the_start():
    data = build()

    assert data["flow"] == {
        "years": [2024, 2025],
        "bought": [4, 2],
        "removed": [3, 2],
    }
    assert data["drunk"] == {
        "total": 4,
        "years": [2024, 2025],
        "types": series(("Red", [2, 0]), ("White", [1, 0]), ("Sparkling", [0, 1])),
        "months": [
            [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 2],
            [1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
        ],
    }


def test_build_gives_the_stats_of_the_held_bottles():
    assert build()["stats"] == {
        "bottles": 10,
        "pending": 2,
        # 10 + 20.4 + 30 + 40.2 = 100.6
        "value": 101,
        "valued": 4,
        "drunk_12m": 4,
        # 2026 and 2027. Not 2025 and not 2028.
        "due_soon": 2,
    }


def test_build_gives_types_grape_and_regions_of_the_held_bottles():
    data = build()

    assert data["types"] == counts(
        ("Red", 6), ("White", 2), ("Rosé", 1), ("Sparkling", 1)
    )
    assert data["grape"] == {"name": "Merlot", "bottles": 4, "share": 40}
    # Beta has no bottle now, and it stays because it has a history.
    assert data["regions"] == counts(
        ("Alpha", 4), ("Beta", 0), ("Delta", 1), ("Other", 5)
    )


def test_build_gives_the_window_buckets():
    assert build()["windows"] == {
        "labels": [
            "≤2025",
            "’26",
            "’27",
            "’28",
            "’29",
            "’30",
            "’31",
            "’32",
            "’33",
            "’34",
            "2035+",
            "none",
        ],
        "bottles": [2, 1, 1, 1, 0, 0, 0, 0, 0, 1, 2, 2],
        "types": series(
            ("Red", [2, 1, 1, 1, 0, 0, 0, 0, 0, 1, 0, 0]),
            ("White", [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 2, 0]),
            ("Rosé", [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1]),
            ("Sparkling", [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1]),
        ),
    }


def test_build_gives_the_top_five_producers_then_other():
    assert build()["producers"] == counts(
        ("Estate A", 3),
        ("Estate B", 2),
        ("Estate C", 1),
        ("Estate D", 1),
        ("Estate E", 1),
        ("Other", 2),
    )


def test_build_five_producers_adds_no_other():
    inventory = [stock_row("2030", producer=f"Estate {n}") for n in "ABCDE"]

    assert [p["name"] for p in build(inventory=inventory)["producers"]] == [
        "Estate A",
        "Estate B",
        "Estate C",
        "Estate D",
        "Estate E",
    ]


# --- Without a start date, and a start of today -----------------------------


def test_build_without_start_begins_at_the_first_purchase_and_counts_it():
    data = build(start=None)

    assert (data["start"], data["opening"]) == ("2024-01-02", 0)
    dates = data["history"]["dates"]
    assert len(dates) == 16
    assert dates[:3] == ["2024-01-02", "2024-01-31", "2024-02-29"]
    assert dates[-2:] == ["2025-02-28", "2025-03-10"]
    assert data["history"]["bottles"][:2] == [1, 2]
    assert data["history"]["bottles"][-1] == 6
    assert data["flow"] == {
        "years": [2024, 2025],
        "bought": [10, 2],
        "removed": [4, 2],
    }
    assert data["drunk"]["total"] == 5
    assert data["drunk"]["months"][0] == [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 2, 2]


def test_build_start_today_gives_one_date_and_no_events():
    data = build(start=TODAY)

    assert data["history"]["dates"] == ["2025-03-10"]
    assert data["history"]["bottles"] == [6]
    assert data["opening"] == 6
    assert data["flow"] == {"years": [2025], "bought": [0], "removed": [0]}
    assert data["drunk"] == {
        "total": 0,
        "years": [2025],
        "types": [],
        "months": [[0] * 12],
    }


def test_build_drunk_12m_counts_the_last_365_days_only():
    # 2025-03-10 less 365 days is 2024-03-10.
    bottles = [
        bottle_row("1/1/2024", "3/10/2024", short_type="Drank"),
        bottle_row("1/1/2024", "3/11/2024", short_type="Drank"),
        bottle_row("1/1/2024", "3/10/2025", short_type="Drank"),
        # after today
        bottle_row("1/1/2024", "3/11/2025", short_type="Drank"),
    ]

    data = build(bottles=bottles, start=None)

    assert data["stats"]["drunk_12m"] == 2
    assert data["drunk"]["total"] == 3


# --- Names and types --------------------------------------------------------


@pytest.mark.parametrize(
    ("wine_type", "name"),
    [
        ("Red", "Red"),
        ("White - Sweet/Dessert", "White"),
        ("Rosé", "Rosé"),
        ("White - Sparkling", "Sparkling"),
        ("Red - Sparkling", "Sparkling"),
        ("Red - Fortified", "Red"),
        ("Sake", "Other"),
        ("", "Other"),
    ],
)
def test_build_wine_type_maps_to_the_page_type(wine_type, name):
    data = build(inventory=[stock_row("2030", wine_type=wine_type)])

    assert data["types"] == counts((name, 1))


def test_build_blank_grape_producer_and_region_are_unknown():
    bottles = [bottle_row("1/1/2024", region="")]
    inventory = [stock_row("2030", region="", producer="", varietal="")]

    data = build(bottles=bottles, inventory=inventory)

    assert data["grape"]["name"] == "Unknown"
    assert data["producers"] == counts(("Unknown", 1))
    assert data["regions"] == counts(("Unknown", 1))


def test_build_region_with_the_name_other_is_listed_once():
    bottles = [
        bottle_row("1/1/2024", region="Other"),
        bottle_row("1/1/2024", region="Other"),
        bottle_row("1/1/2024"),
    ]
    inventory = [stock_row("2030", region="Other"), stock_row("2030")]

    data = build(bottles=bottles, inventory=inventory)

    assert data["regions"] == counts(("Alpha", 1), ("Other", 1))
    assert data["history"]["regions"][1]["name"] == "Other"
    assert data["history"]["regions"][1]["values"][0] == 2


def test_build_region_with_history_and_no_bottle_now_stays_as_other_with_zero():
    bottles = [
        bottle_row("1/1/2024", "12/1/2024", region="Other", state="0"),
        bottle_row("1/1/2024"),
    ]

    data = build(bottles=bottles, inventory=[stock_row("2030")])

    assert data["regions"] == counts(("Alpha", 1), ("Other", 0))
    assert data["history"]["regions"][1]["name"] == "Other"
    assert data["history"]["regions"][1]["values"][0] == 1
    assert data["history"]["regions"][1]["values"][-1] == 0


def test_build_region_with_a_bottle_now_and_none_in_history_is_listed_in_other():
    data = build(
        bottles=[bottle_row("1/1/2024")],
        inventory=[stock_row("2030"), stock_row("2030", region="Other")],
    )

    assert data["regions"] == counts(("Alpha", 1), ("Other", 1))
    assert data["history"]["regions"][1]["name"] == "Other"
    assert set(data["history"]["regions"][1]["values"]) == {0}


# --- Values that are not usable ---------------------------------------------


@pytest.mark.parametrize(
    "value", ["", "abc", "nan", "inf", "-inf", "1e999", "-5", "0", "1,200", "$10"]
)
def test_build_valuation_that_is_not_a_positive_number_has_no_value(value):
    inventory = [stock_row("2030", value=value), stock_row("2030", value="25")]

    stats = build(inventory=inventory)["stats"]

    assert (stats["value"], stats["valued"]) == (25, 1)


@pytest.mark.parametrize("end", ["", "abc", "nan", "inf", "-2026", "0", "2026.5"])
def test_build_end_year_that_is_not_usable_is_in_the_no_window_bucket(end):
    data = build(inventory=[stock_row(end)])

    assert data["windows"]["bottles"] == [0] * 11 + [1]
    assert data["stats"]["due_soon"] == 0


@pytest.mark.parametrize("column", ["PurchaseDate", "ConsumptionDate"])
@pytest.mark.parametrize(
    "day",
    ["abc", "nan", "inf", "0", "2024-12-01", "12/1/24", "13/45/2024", "2/30/2024"],
)
def test_build_date_that_is_not_m_d_yyyy_raises_and_names_the_column(column, day):
    bottle = {**bottle_row("1/1/2024"), column: day}

    with pytest.raises(insights_data.InvalidDateError) as caught:
        build(bottles=[bottle_row("12/1/2024"), bottle])

    assert isinstance(caught.value, ValueError)
    assert str(caught.value) == f"a date in {column} that is not in the form M/D/YYYY"


@pytest.mark.parametrize("column", ["PurchaseDate", "ConsumptionDate"])
@pytest.mark.parametrize("day", ["1/1/0202", "12/31/1899"])
def test_build_date_before_1900_raises_and_names_the_column(column, day):
    bottle = {**bottle_row("1/1/2024"), column: day}

    with pytest.raises(insights_data.InvalidDateError) as caught:
        build(bottles=[bottle_row("12/1/2024"), bottle])

    assert str(caught.value) == f"a date in {column} that is before 1900"


@pytest.mark.parametrize("day", ["", "   "])
def test_build_blank_purchase_date_counts_as_no_date(day):
    data = build(bottles=[bottle_row(day), bottle_row("12/1/2024")])

    assert data["history"]["bottles"][-1] == 1
    assert data["flow"]["bought"] == [1, 0]


@pytest.mark.parametrize("day", ["", "   "])
def test_build_blank_consumption_date_keeps_the_bottle(day):
    data = build(bottles=[bottle_row("1/1/2024", day, short_type="Drank")])

    assert data["history"]["bottles"][-1] == 1
    assert data["flow"]["removed"] == [0, 0]
    assert data["drunk"]["total"] == 0


def test_build_unknown_short_type_is_removed_and_not_drunk():
    data = build(bottles=[bottle_row("1/1/2024", "12/1/2024", short_type="Lost")])

    assert data["flow"]["removed"] == [1, 0]
    assert data["drunk"]["total"] == 0


# --- Files and the command --------------------------------------------------


def write_exports(folder: Path, bottles=None, inventory=None) -> tuple[Path, Path]:
    """Write the two exports. None writes the invented cellar."""
    return (
        write_tsv(
            folder / "bottles.tsv",
            BOTTLES_HEADER,
            cellar_bottles() if bottles is None else bottles,
        ),
        write_tsv(
            folder / "inventory.tsv",
            INVENTORY_HEADER,
            cellar_inventory() if inventory is None else inventory,
        ),
    )


def run_script(
    bottles: Path, inventory: Path, start: str | None = None
) -> subprocess.CompletedProcess:
    env = {"TZ": "America/Los_Angeles"}
    if start is not None:
        env["CELLAR_HISTORY_START"] = start
    return subprocess.run(
        [sys.executable, str(SCRIPT), str(bottles), str(inventory)],
        env=env,
        capture_output=True,
        encoding="utf-8",
        timeout=60,
    )


def strict_json(text: str) -> dict:
    """Parse JSON, and fail on NaN and Infinity, which a browser rejects."""

    def reject(constant: str) -> None:
        raise AssertionError(f"not JSON: {constant}")

    return json.loads(text, parse_constant=reject)


@pytest.mark.parametrize("kind", ["zero-bytes", "header-only"])
@pytest.mark.parametrize("which", ["inventory", "both"])
def test_script_empty_export_gives_only_the_empty_marker(tmp_path, kind, which):
    bottles, inventory = write_exports(tmp_path)
    for path, name in ((bottles, "bottles"), (inventory, "inventory")):
        if which in (name, "both"):
            header = path.read_text(encoding="latin-1").split("\n")[0]
            path.write_text("" if kind == "zero-bytes" else header + "\n", "latin-1")

    result = run_script(bottles, inventory)

    assert result.returncode == 0, result.stderr
    assert result.stdout == EMPTY_TEXT


@pytest.mark.parametrize("kind", ["zero-bytes", "header-only"])
def test_script_no_bottle_rows_with_inventory_rows_fails(tmp_path, kind):
    bottles, inventory = write_exports(tmp_path)
    header = bottles.read_text(encoding="latin-1").split("\n")[0]
    bottles.write_text("" if kind == "zero-bytes" else header + "\n", "latin-1")

    result = run_script(bottles, inventory)

    assert result.returncode != 0
    assert result.stdout == ""
    assert result.stderr == (
        "ERROR: bottles.tsv has no rows, but the inventory has rows.\n"
    )


@pytest.mark.parametrize(
    ("export", "column"),
    [
        ("bottles", "BottleState"),
        ("bottles", "ConsumptionDate"),
        ("bottles", "PurchaseDate"),
        ("bottles", "Region"),
        ("bottles", "ShortType"),
        ("bottles", "Type"),
        ("inventory", "EndConsume"),
        ("inventory", "Producer"),
        ("inventory", "Region"),
        ("inventory", "Type"),
        ("inventory", "Valuation"),
        ("inventory", "Varietal"),
    ],
)
def test_script_missing_column_fails_and_names_it(tmp_path, export, column):
    paths = dict(zip(("bottles", "inventory"), write_exports(tmp_path)))
    header = BOTTLES_HEADER if export == "bottles" else INVENTORY_HEADER
    rows = cellar_bottles() if export == "bottles" else cellar_inventory()
    write_tsv(paths[export], [c for c in header if c != column], rows)

    result = run_script(paths["bottles"], paths["inventory"])

    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr == f"ERROR: {export}.tsv has no column: {column}\n"


def test_script_missing_file_fails_with_no_output(tmp_path):
    _, inventory = write_exports(tmp_path)

    result = run_script(tmp_path / "none.tsv", inventory)

    assert result.returncode != 0
    assert result.stdout == ""
    assert "none.tsv" in result.stderr


def test_script_wrong_typed_values_give_strict_json(tmp_path):
    bad = ["abc", "nan", "inf", "-inf", "-1"]
    # A date that is not valid stops the script, so the dates are good here.
    bottles = [
        bottle_row("1/1/2024", short_type=v, wine_type=v, region=v, state=v)
        for v in bad
    ]
    inventory = [
        stock_row(v, value=v, wine_type=v, region=v, producer=v, varietal=v)
        for v in bad
    ]

    result = run_script(*write_exports(tmp_path, bottles, inventory))

    assert result.returncode == 0, result.stderr
    stats = strict_json(result.stdout)["stats"]
    assert (stats["bottles"], stats["value"], stats["valued"]) == (5, 0, 0)


@pytest.mark.parametrize("which", [0, 1], ids=["bottles", "inventory"])
@pytest.mark.parametrize(
    "damage",
    [
        "1\n",
        "extra tab",
        "line break",
    ],
    ids=["short", "long", "line-break"],
)
def test_script_row_with_a_wrong_cell_count_fails_and_prints_no_value(
    tmp_path, which, damage
):
    paths = write_exports(tmp_path)
    path = paths[which]
    lines = path.read_text(encoding="latin-1").splitlines(keepends=True)
    cells = lines[1].rstrip("\r\n").split("\t")
    cells[0] = "CANARY" + cells[0]
    if damage == "extra tab":
        lines[1] = "CAN\tARY\t" + "\t".join(cells[1:]) + "\n"
    elif damage == "line break":
        lines[1] = "\t".join(cells[:-1]) + "\nCANARY\t" + cells[-1] + "\n"
    else:
        lines.append(damage)
    path.write_text("".join(lines), encoding="latin-1")

    result = run_script(*paths)

    assert result.returncode == 1
    assert result.stdout == ""
    count = 2 if damage == "line break" else 1
    assert result.stderr == (
        f"ERROR: {path.name} has rows with a wrong number of cells."
        f" Number of rows: {count}\n"
    )


def test_script_reads_latin_1_and_writes_utf_8(tmp_path):
    bottles = [bottle_row("1/1/2024", wine_type="Rosé", region="Côtes")]
    inventory = [
        stock_row("2030", wine_type="Rosé", region="Côtes", producer="Château É")
    ]

    result = run_script(*write_exports(tmp_path, bottles, inventory))

    assert result.returncode == 0, result.stderr
    data = strict_json(result.stdout)
    assert data["types"] == counts(("Rosé", 1))
    assert data["regions"] == counts(("Côtes", 1))
    assert data["producers"] == counts(("Château É", 1))


def test_script_output_holds_no_wine_name_location_price_or_store(tmp_path):
    private = {
        "Wine": "CANARY-wine-name",
        "Location": "CANARY-location",
        "Bin": "CANARY-bin",
        "Price": "98765.43",
        "StoreName": "CANARY-store",
    }
    bottles = [{**row, **private} for row in cellar_bottles()]
    inventory = [{**row, **private} for row in cellar_inventory()]
    paths = write_exports(tmp_path, bottles, inventory)
    assert "CANARY-store" in tsv_text(BOTTLES_HEADER, bottles)

    result = run_script(*paths)

    assert result.returncode == 0, result.stderr
    assert strict_json(result.stdout)["stats"]["bottles"] == 10
    for value in ("CANARY", "98765"):
        assert value not in result.stdout


def test_script_takes_the_start_date_from_the_setting(tmp_path):
    result = run_script(*write_exports(tmp_path), start="2024-11-15")

    assert result.returncode == 0, result.stderr
    data = strict_json(result.stdout)
    assert (data["start"], data["opening"]) == ("2024-11-15", 5)


@pytest.mark.parametrize("start", ["SECRET-canary-start", "future"])
def test_script_invalid_start_date_fails_with_no_output(tmp_path, start):
    if start == "future":
        start = (date.today() + timedelta(days=2)).isoformat()

    result = run_script(*write_exports(tmp_path), start=start)

    assert result.returncode == 1
    assert result.stdout == ""
    assert "ERROR: CELLAR_HISTORY_START is not valid." in result.stderr
    assert start not in result.stderr


@pytest.mark.parametrize("column", ["PurchaseDate", "ConsumptionDate"])
def test_script_invalid_date_fails_and_names_the_file_and_the_column(tmp_path, column):
    bad = {**bottle_row("1/1/2024"), column: "SECRET-canary-date"}
    bottles, inventory = write_exports(tmp_path, [*cellar_bottles(), bad])
    # The name in the message comes from the argument.
    renamed = bottles.rename(tmp_path / "other-name.tsv")

    result = run_script(renamed, inventory)

    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr == (
        f"ERROR: other-name.tsv has a date in {column}"
        " that is not in the form M/D/YYYY.\n"
    )


def test_script_empty_export_wins_over_an_invalid_date(tmp_path):
    result = run_script(*write_exports(tmp_path, [bottle_row("not-a-date")], []))

    assert result.returncode == 0, result.stderr
    assert result.stdout == EMPTY_TEXT


def test_script_removed_bottles_with_no_date_give_a_warning_and_the_json(tmp_path):
    extra = [
        bottle_row("1/1/2024", state="0"),
        bottle_row("1/1/2024", "   ", state="0"),
        # not removed: no date is correct
        bottle_row("1/1/2024", state="1"),
        bottle_row("1/1/2024", state="-1"),
        # removed, with a date
        bottle_row("1/1/2024", "2/1/2024", state="0"),
    ]
    bottles, inventory = write_exports(tmp_path, extra)
    renamed = bottles.rename(tmp_path / "other-name.tsv")

    result = run_script(renamed, inventory)

    assert result.returncode == 0, result.stderr
    assert result.stderr == (
        "WARNING: other-name.tsv has removed bottles with no ConsumptionDate."
        " Cellar Insights counts them as held. Number of bottles: 2\n"
    )
    # The two bottles with no date are held, with the two that are not removed.
    assert strict_json(result.stdout)["history"]["bottles"][-1] == 4


def test_script_bottles_with_no_purchase_date_give_a_warning_and_the_json(tmp_path):
    extra = [bottle_row(""), bottle_row("   ")]
    bottles, inventory = write_exports(tmp_path, [*cellar_bottles(), *extra])
    renamed = bottles.rename(tmp_path / "other-name.tsv")

    result = run_script(renamed, inventory)

    assert result.returncode == 0, result.stderr
    assert result.stderr == (
        "WARNING: other-name.tsv has bottles with no PurchaseDate. The Cellar"
        " Insights history of bottles held and bought does not count them."
        " Number of bottles: 2\n"
    )
    assert strict_json(result.stdout)["schema"] == 1


def test_script_removed_bottle_with_no_dates_gives_one_warning(tmp_path):
    extra = [bottle_row("", state="0")]
    result = run_script(*write_exports(tmp_path, [*cellar_bottles(), *extra]))

    assert result.returncode == 0, result.stderr
    assert result.stderr == (
        "WARNING: bottles.tsv has bottles with no PurchaseDate. The Cellar"
        " Insights history of bottles held and bought does not count them."
        " Number of bottles: 1\n"
    )


def test_script_empty_output_gives_no_history_warning(tmp_path):
    rows = [bottle_row("1/1/2024", state="0"), bottle_row("")]
    result = run_script(*write_exports(tmp_path, rows, []))

    assert result.returncode == 0, result.stderr
    assert result.stdout == EMPTY_TEXT
    assert result.stderr == ""


def test_script_dated_removals_give_no_warning(tmp_path):
    result = run_script(*write_exports(tmp_path))

    assert result.returncode == 0, result.stderr
    assert result.stderr == ""


@pytest.mark.parametrize(
    ("export", "column"),
    [
        ("bottles", "Region"),
        ("bottles", "Type"),
        ("inventory", "Producer"),
        ("inventory", "Region"),
        ("inventory", "Varietal"),
    ],
)
def test_script_stray_quote_does_not_merge_cells_or_rows(tmp_path, export, column):
    private = {
        "Wine": "CANARY-wine-name",
        "Location": "CANARY-location",
        "Bin": "CANARY-bin",
        "Price": "98765.43",
        "StoreName": "CANARY-store",
    }
    rows = {
        "bottles": [{**row, **private} for row in cellar_bottles()],
        "inventory": [{**row, **private} for row in cellar_inventory()],
    }
    rows[export][0][column] = '"' + rows[export][0][column]

    result = run_script(
        *write_exports(tmp_path, rows["bottles"], rows["inventory"]),
        start="2024-11-15",
    )

    assert result.returncode == 0, result.stderr
    for value in ("CANARY", "98765"):
        assert value not in result.stdout
    data = strict_json(result.stdout)
    assert data["stats"]["bottles"] == 10
    held = data["history"]["bottles"]
    # The script reads the true today, so the purchase of 3/11/2025 is in the
    # last history value.
    assert (held[:5], held[-1]) == ([5, 6, 6, 6, 5], 7)


def test_script_blank_first_line_fails_as_missing_columns(tmp_path):
    bottles, inventory = write_exports(tmp_path)
    bottles.write_text("\n" + bottles.read_text("latin-1"), "latin-1")

    result = run_script(bottles, inventory)

    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr == (
        "ERROR: bottles.tsv has no column: BottleState, ConsumptionDate,"
        " PurchaseDate, Region, ShortType, Type\n"
    )
