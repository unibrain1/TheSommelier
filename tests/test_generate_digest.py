"""Tests for generate_digest.py — digest generation logic."""

import base64
import json
from pathlib import Path

import pytest

import generate_digest
from generate_digest import (
    _logo_src,
    build_digest,
    find_meals_for_date,
    format_digest_html,
)
from wine_utils import find_current_week

# The digest uses the Pacific date (generate_digest._today_local). The CI runner
# is on UTC, so date.today() is a different day from 16:00 to 24:00 Pacific.
# Use the same helper here.


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _week(date_str: str, name: str = "Test Wine", vintage: str = "2020") -> dict:
    return {
        "week": 1,
        "date": date_str,
        "name": name,
        "vintage": vintage,
        "badge": "red",
        "note": "A fine wine.",
        "window": "2020–2025",
        "score": "CT90",
        "location": "Cellar",
        "urgent": False,
    }


def _suggestion(date_str: str, meal: str, score: str = "good") -> dict:
    return {
        "date": date_str,
        "meal": meal,
        "pairing": {"score": score, "details": "test"},
    }


def _digest() -> dict:
    return {
        "date": "2026-04-18",
        "date_display": "Friday, April 18, 2026",
        "has_content": False,
        "wine": None,
        "pairings": [],
    }


# ---------------------------------------------------------------------------
# TestFindCurrentWeek
# ---------------------------------------------------------------------------


class TestFindCurrentWeek:
    def test_finds_matching_week(self):
        from datetime import timedelta

        today = generate_digest._today_local()
        monday = today - timedelta(days=today.weekday())
        week = _week(monday.strftime("%b %-d, %Y"))
        result = find_current_week([week], today)
        assert result is not None
        assert result["name"] == "Test Wine"

    def test_returns_none_when_no_match(self):
        from datetime import date

        result = find_current_week([_week("Jan 1, 2020")], date(2026, 6, 15))
        assert result is None

    def test_empty_list(self):
        assert find_current_week([], generate_digest._today_local()) is None


# ---------------------------------------------------------------------------
# TestFindMealsForDate
# ---------------------------------------------------------------------------


class TestFindMealsForDate:
    def test_finds_meals(self):
        suggestions = [
            _suggestion("2026-04-18", "Pasta"),
            _suggestion("2026-04-19", "Steak"),
            _suggestion("2026-04-18", "Salad"),
        ]
        result = find_meals_for_date(suggestions, "2026-04-18")
        assert len(result) == 2

    def test_no_meals(self):
        result = find_meals_for_date([_suggestion("2026-04-18", "Pasta")], "2026-04-20")
        assert len(result) == 0

    def test_empty_list(self):
        assert find_meals_for_date([], "2026-04-18") == []


# ---------------------------------------------------------------------------
# TestBuildDigest
# ---------------------------------------------------------------------------


class TestBuildDigest:
    def test_has_content_when_pairings_exist(self, tmp_path):
        from datetime import timedelta

        today = generate_digest._today_local()
        monday = today - timedelta(days=today.weekday())

        plan = {
            "allWeeks": [_week(monday.strftime("%b %-d, %Y"))],
        }
        pairings = {
            "suggestions": [_suggestion(today.isoformat(), "Chicken dinner")],
        }

        plan_path = tmp_path / "plan.json"
        pairing_path = tmp_path / "pairings.json"
        plan_path.write_text(json.dumps(plan))
        pairing_path.write_text(json.dumps(pairings))

        digest = build_digest(plan_path, pairing_path)
        assert digest["has_content"] is True
        assert len(digest["pairings"]) == 1
        assert digest["wine"] is not None

    def test_no_content_when_no_pairings(self, tmp_path):
        from datetime import timedelta

        today = generate_digest._today_local()
        monday = today - timedelta(days=today.weekday())

        plan = {"allWeeks": [_week(monday.strftime("%b %-d, %Y"))]}
        pairings = {"suggestions": []}

        plan_path = tmp_path / "plan.json"
        pairing_path = tmp_path / "pairings.json"
        plan_path.write_text(json.dumps(plan))
        pairing_path.write_text(json.dumps(pairings))

        digest = build_digest(plan_path, pairing_path)
        assert digest["has_content"] is False


# ---------------------------------------------------------------------------
# TestFormatDigestHtml
# ---------------------------------------------------------------------------


class TestFormatDigestHtml:
    def test_contains_wine_name(self):
        digest = {
            "date": "2026-04-18",
            "date_display": "Friday, April 18, 2026",
            "has_content": True,
            "wine": {
                "name": "Dion Vineyard Pinot Noir",
                "vintage": "2020",
                "badge": "red",
                "note": "Great wine.",
                "window": "2023–2028",
                "score": "CT90",
                "location": "Cellar",
                "urgent": False,
            },
            "pairings": [],
        }
        html = format_digest_html(digest)
        assert "Dion Vineyard Pinot Noir" in html
        assert "2020" in html

    def test_good_pairing_shows_no_swap_needed(self):
        digest = {
            "date": "2026-04-18",
            "date_display": "Friday, April 18, 2026",
            "has_content": True,
            "wine": None,
            "tonight": None,
            "pairings": [
                {
                    "meal": "Grilled chicken",
                    "pairing": {"score": "good", "details": "matches well"},
                }
            ],
        }
        html = format_digest_html(digest)
        assert "Grilled chicken" in html
        assert "no swap needed" in html

    def test_tonight_suggestion_is_primary(self):
        digest = {
            "date": "2026-04-18",
            "date_display": "Friday, April 18, 2026",
            "has_content": True,
            "wine": None,
            "tonight": {
                "meal": "Pasta",
                "bottle": {
                    "vintage": "2018",
                    "wine": "Laurène Pinot Noir",
                    "type": "Red",
                    "window": "2022–2031",
                    "urgency": "in peak window",
                },
                "pairing": {"score": "poor", "details": "no match"},
            },
            "pairings": [
                {
                    "meal": "Pasta",
                    "pairing": {"score": "poor", "details": "no match"},
                    "suggested_bottle": {
                        "vintage": "2018",
                        "wine": "Laurène Pinot Noir",
                        "window": "2022–2031",
                        "urgency": "in peak window",
                    },
                }
            ],
        }
        html = format_digest_html(digest)
        assert "Pull for Tonight" in html
        assert "Laurène Pinot Noir" in html

    def test_urgent_wine_shows_warning(self):
        digest = {
            "date": "2026-04-18",
            "date_display": "Friday, April 18, 2026",
            "has_content": True,
            "wine": {
                "name": "Old Wine",
                "vintage": "2010",
                "badge": "red",
                "note": "",
                "window": "2015–2020",
                "score": None,
                "location": "",
                "urgent": True,
            },
            "pairings": [],
        }
        html = format_digest_html(digest)
        assert "Past peak" in html

    def test_data_values_are_escaped(self):
        attack = "<script>alert(1)</script>"
        amp_attack = "Tom & Jerry <script>x</script>"
        wine = _week("2026-04-13", name=f'Wine "{amp_attack}"', vintage=attack)
        wine["note"] = amp_attack
        wine["location"] = attack
        wine["window"] = attack
        wine["score"] = attack
        digest = {
            "date": "2026-04-18",
            "date_display": attack,
            "has_content": True,
            "wine": wine,
            "tonight": {
                "meal": attack,
                "bottle": {
                    "vintage": attack,
                    "wine": attack,
                    "type": "Red",
                    "window": attack,
                    "urgency": attack,
                    "location": attack,
                },
                "pairing": {"score": attack},
            },
            "pairings": [],
        }

        html = format_digest_html(digest)

        assert "<script>" not in html
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
        assert "Tom & Jerry" not in html
        assert "Tom &amp; Jerry &lt;script&gt;x&lt;/script&gt;" in html
        assert "Wine &quot;" in html

    def test_meal_of_a_good_pairing_is_escaped(self):
        digest = _digest() | {
            "pairings": [{"meal": "<b>Pasta</b>", "pairing": {"score": "good"}}]
        }

        html = format_digest_html(digest)

        assert "<b>Pasta</b>" not in html
        assert "&lt;b&gt;Pasta&lt;/b&gt;" in html

    def test_branding_present(self):
        digest = {
            "date": "2026-04-18",
            "date_display": "Friday, April 18, 2026",
            "has_content": False,
            "wine": None,
            "pairings": [],
        }
        html = format_digest_html(digest)
        assert "The Sommelier" in html
        assert "Drink the right bottles at the right time" in html


# ---------------------------------------------------------------------------
# TestLogoSrc
# ---------------------------------------------------------------------------


class TestLogoSrc:
    def test_logo_file_returns_data_uri(self, tmp_path, monkeypatch):
        monkeypatch.delenv("SITE_URL", raising=False)
        (tmp_path / "logo.png").write_bytes(b"png-bytes")
        expected = "data:image/png;base64," + base64.b64encode(b"png-bytes").decode()
        assert _logo_src(tmp_path) == expected

    def test_logo_file_wins_over_site_url(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SITE_URL", "https://example.com")
        (tmp_path / "logo.png").write_bytes(b"png-bytes")
        assert _logo_src(tmp_path).startswith("data:image/png;base64,")

    def test_site_url_used_when_no_file(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SITE_URL", "https://example.com")
        assert _logo_src(tmp_path) == "https://example.com/logo.png"

    def test_http_site_url_is_accepted(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SITE_URL", "http://example.test")
        assert _logo_src(tmp_path) == "http://example.test/logo.png"

    def test_trailing_slashes_are_stripped(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SITE_URL", "https://example.com///")
        assert _logo_src(tmp_path) == "https://example.com/logo.png"

    def test_site_url_is_escaped(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SITE_URL", 'https://example.com/a"b&c=d')
        result = _logo_src(tmp_path)
        assert '"' not in result
        assert "&quot;" in result
        assert "&amp;" in result

    def test_unset_returns_empty_and_warns(self, tmp_path, monkeypatch, capsys):
        monkeypatch.delenv("SITE_URL", raising=False)
        assert _logo_src(tmp_path) == ""
        captured = capsys.readouterr()
        assert captured.out == ""
        assert captured.err.startswith("WARNING:")
        assert len(captured.err.strip().splitlines()) == 1

    def test_empty_site_url_returns_empty_and_warns(
        self, tmp_path, monkeypatch, capsys
    ):
        monkeypatch.setenv("SITE_URL", "")
        assert _logo_src(tmp_path) == ""
        captured = capsys.readouterr()
        assert captured.out == ""
        assert captured.err.startswith("WARNING:")

    @pytest.mark.parametrize("value", ["javascript:alert(1)", "sommelier.example.com"])
    def test_non_http_site_url_returns_empty_and_warns(
        self, tmp_path, monkeypatch, capsys, value
    ):
        monkeypatch.setenv("SITE_URL", value)
        assert _logo_src(tmp_path) == ""
        captured = capsys.readouterr()
        assert captured.out == ""
        assert captured.err.startswith("WARNING:")

    def test_site_url_whitespace_stripped(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SITE_URL", "  https://example.test/\n")
        assert _logo_src(tmp_path) == "https://example.test/logo.png"

    def test_no_warning_when_file_found(self, tmp_path, monkeypatch, capsys):
        monkeypatch.delenv("SITE_URL", raising=False)
        (tmp_path / "logo.png").write_bytes(b"png-bytes")
        _logo_src(tmp_path)
        captured = capsys.readouterr()
        assert captured.out == ""
        assert captured.err == ""

    def test_no_warning_when_site_url_used(self, tmp_path, monkeypatch, capsys):
        monkeypatch.setenv("SITE_URL", "https://example.com")
        _logo_src(tmp_path)
        captured = capsys.readouterr()
        assert captured.out == ""
        assert captured.err == ""


# ---------------------------------------------------------------------------
# TestFormatDigestHtmlLogo
# ---------------------------------------------------------------------------


class TestFormatDigestHtmlLogo:
    def test_img_present_with_logo_src(self):
        html = format_digest_html(_digest(), logo_src="https://example.com/logo.png")
        assert '<img src="https://example.com/logo.png"' in html

    def test_img_omitted_when_logo_src_empty(self):
        assert "<img" not in format_digest_html(_digest(), logo_src="")

    def test_img_omitted_with_default_argument(self):
        assert "<img" not in format_digest_html(_digest())

    def test_output_has_no_unibrain(self):
        assert "unibrain" not in format_digest_html(_digest())


class TestSourceGuard:
    def test_module_source_has_no_unibrain(self):
        assert "unibrain" not in Path(generate_digest.__file__).read_text()


# ---------------------------------------------------------------------------
# TestMainWithoutPairingFile: the menu feature is optional
# ---------------------------------------------------------------------------


class TestMainWithoutPairingFile:
    @pytest.fixture
    def site(self, tmp_path, monkeypatch):
        from datetime import timedelta

        monday = generate_digest._today_local() - timedelta(
            days=generate_digest._today_local().weekday()
        )
        plan = {"allWeeks": [_week(monday.strftime("%b %-d, %Y"))]}
        (tmp_path / "plan.json").write_text(json.dumps(plan))
        monkeypatch.setenv("DATA_DIR", str(tmp_path))
        monkeypatch.setenv("SITE_DIR", str(tmp_path / "site"))
        monkeypatch.setattr("sys.argv", ["generate_digest.py"])
        return tmp_path

    def test_menu_off_writes_digest_and_exits_2(self, site, monkeypatch):
        monkeypatch.delenv("GOOGLE_CALENDAR_ICS_URL", raising=False)
        # Digest files of an earlier run must be replaced, not kept.
        (site / "digest.json").write_text('{"stale": true}')
        (site / "digest.html").write_text("stale")

        with pytest.raises(SystemExit) as exc:
            generate_digest.main()

        assert exc.value.code == 2
        digest = json.loads((site / "digest.json").read_text())
        assert "stale" not in digest
        assert digest["has_content"] is False
        assert digest["pairings"] == []
        assert digest["wine"] is not None
        assert (site / "digest.html").read_text() != "stale"

    def test_menu_on_exits_1_and_names_the_file(self, site, monkeypatch, capsys):
        monkeypatch.setenv("GOOGLE_CALENDAR_ICS_URL", "https://example.test/menu.ics")

        with pytest.raises(SystemExit) as exc:
            generate_digest.main()

        assert exc.value.code == 1
        assert "pairing_suggestions.json" in capsys.readouterr().err
        assert not (site / "digest.json").exists()

    def test_menu_off_with_a_pairing_file_still_uses_it(self, site, monkeypatch):
        monkeypatch.delenv("GOOGLE_CALENDAR_ICS_URL", raising=False)
        pairings = {
            "suggestions": [
                _suggestion(generate_digest._today_local().isoformat(), "Dinner")
            ]
        }
        (site / "pairing_suggestions.json").write_text(json.dumps(pairings))

        generate_digest.main()

        digest = json.loads((site / "digest.json").read_text())
        assert digest["has_content"] is True

    def test_missing_plan_exits_1_with_menu_off(self, site, monkeypatch):
        monkeypatch.delenv("GOOGLE_CALENDAR_ICS_URL", raising=False)
        (site / "plan.json").unlink()

        with pytest.raises(SystemExit) as exc:
            generate_digest.main()

        assert exc.value.code == 1


# ---------------------------------------------------------------------------
# TestMainAtomicWrite: a crash never leaves a cut-off or stale digest
# ---------------------------------------------------------------------------


class TestMainAtomicWrite:
    @pytest.fixture
    def site(self, tmp_path, monkeypatch):
        from datetime import date, timedelta

        monday = date.today() - timedelta(days=date.today().weekday())
        plan = {"allWeeks": [_week(monday.strftime("%b %-d, %Y"))]}
        (tmp_path / "plan.json").write_text(json.dumps(plan))
        monkeypatch.setenv("DATA_DIR", str(tmp_path))
        monkeypatch.setenv("SITE_DIR", str(tmp_path / "site"))
        monkeypatch.setattr("sys.argv", ["generate_digest.py"])
        monkeypatch.delenv("GOOGLE_CALENDAR_ICS_URL", raising=False)
        return tmp_path

    def test_writes_both_files_whole_and_leaves_no_tmp(self, site):
        with pytest.raises(SystemExit) as exc:
            generate_digest.main()

        assert exc.value.code == 2
        digest = json.loads((site / "digest.json").read_text())
        assert digest["wine"] is not None
        assert (site / "digest.html").read_text().rstrip().endswith("</html>")
        assert list(site.glob("*.tmp")) == []

    def test_each_file_has_its_own_tmp_name(self, site, monkeypatch):
        replaced: list[tuple[str, str]] = []
        real_replace = Path.replace

        def spy(self, target):
            replaced.append((self.name, Path(target).name))
            return real_replace(self, target)

        monkeypatch.setattr(Path, "replace", spy)

        with pytest.raises(SystemExit):
            generate_digest.main()

        assert replaced == [
            ("digest.html.tmp", "digest.html"),
            ("digest.json.tmp", "digest.json"),
        ]

    def test_failed_replace_exits_1_and_leaves_no_files(
        self, site, monkeypatch, capsys
    ):
        (site / "digest.json").write_text('{"stale": true}')
        (site / "digest.html").write_text("stale")

        def fail(self, target):
            raise OSError("disk full")

        monkeypatch.setattr(Path, "replace", fail)

        with pytest.raises(SystemExit) as exc:
            generate_digest.main()

        assert exc.value.code == 1
        assert "ERROR: Failed to write digest files: disk full" in (
            capsys.readouterr().err
        )
        assert list(site.glob("*.tmp")) == []
        assert not (site / "digest.json").exists()
        assert not (site / "digest.html").exists()
