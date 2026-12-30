"""Tests for scripts/record_history.py."""

import json
import sqlite3
from contextlib import closing
from datetime import date

import pytest
import record_history


def _wine(iwine="1", quantity=2):
    return {"iWine": iwine, "Vintage": 2020, "Wine": "Test", "Quantity": quantity}


def _rows(db_path):
    with closing(sqlite3.connect(db_path)) as db:
        return db.execute(
            "SELECT day, iwine, quantity FROM snapshot ORDER BY day, iwine"
        ).fetchall()


def test_later_run_replaces_the_day_and_keeps_other_days(tmp_path):
    db = tmp_path / "history.db"
    record_history.record([_wine()], db, date(2026, 1, 1))
    record_history.record([_wine(), _wine("2")], db, date(2026, 1, 2))
    record_history.record([_wine(quantity=1)], db, date(2026, 1, 2))

    assert _rows(db) == [("2026-01-01", "1", 2), ("2026-01-02", "1", 1)]


@pytest.mark.parametrize("wines", [[], [_wine(iwine="")]])
def test_bad_inventory_keeps_the_history(tmp_path, wines):
    db = tmp_path / "history.db"
    record_history.record([_wine()], db, date(2026, 1, 1))

    with pytest.raises(ValueError):
        record_history.record(wines, db, date(2026, 1, 1))

    assert _rows(db) == [("2026-01-01", "1", 2)]


def test_main_reports_a_failure(tmp_path, capsys):
    inventory = tmp_path / "inventory.json"
    inventory.write_text(json.dumps([]))

    code = record_history.main(["x", str(inventory), str(tmp_path / "history.db")])

    assert code == 1
    assert "record_history:" in capsys.readouterr().err
