"""Tests for run_status.py — the event parser, the result rules, the write."""

import io
import json
import re
import struct
import time
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

import run_status
import settings

SECRETS = {
    "USERNAME": "SECRET-canary-user",
    "PASSWORD": "SECRET-canary-pass",
    "CLAUDE_CODE_OAUTH_TOKEN": "SECRET-canary-oauth",
    "SMTP_USERNAME": "SECRET-canary-smtp-user",
    "SMTP_PASSWORD": "SECRET-canary-smtp-pass",
    "DIGEST_RECIPIENTS": "SECRET-canary-rcpt@example.com",
    "CT_COMMUNITY_NOTES_RSS": "https://example.com/SECRET-canary-rss",
    "HEALTHCHECK_URL": "https://hc-ping.com/SECRET-canary-hckey/sync",
    "HEALTHCHECK_DIGEST_URL": "https://hc-ping.com/SECRET-canary-hckey/digest",
    "GOOGLE_CALENDAR_ICS_URL": "https://example.com/SECRET-canary-ics",
}
PIPELINE = Path(__file__).resolve().parent.parent / "pipeline.sh"
MENU_URL = {"GOOGLE_CALENDAR_ICS_URL": "https://example.com/menu.ics"}
RSS_URL = {"CT_COMMUNITY_NOTES_RSS": "https://example.com/rss"}
COMMUNITY_WARNING = "WARNING: Community notes incomplete — some feed items skipped"


@pytest.fixture
def site(tmp_path, monkeypatch):
    for name in settings.ALL_VARS:
        monkeypatch.delenv(name, raising=False)
    folder = tmp_path / "site"
    folder.mkdir()
    monkeypatch.setenv("SITE_DIR", str(folder))
    return folder


def _set(monkeypatch, values):
    for name, value in values.items():
        monkeypatch.setenv(name, value)


def _event(feature, result, text=""):
    return f"{feature}\t{result}\t{text}\n"


def _run(args, events=""):
    return run_status.main(list(args), io.StringIO(events))


def _status(site, args=("complete",), events=""):
    assert _run(args, events) == 0
    return json.loads((site / "status.json").read_text(encoding="utf-8"))


def _feature(status, name):
    return next(f for f in status["features"] if f["name"] == name)


def test_on_feature_with_ok_event_is_ok(site, monkeypatch):
    _set(monkeypatch, MENU_URL)

    status = _status(site, events=_event("menu", "ok"))

    menu = _feature(status, "menu")
    assert menu["state"] == "on"
    assert menu["result"] == "ok"
    assert menu["warnings"] == []
    assert status["result"] == "ok"
    assert status["failed_step"] is None
    assert status["warnings"] == []
    assert status["schema"] == 1


def test_off_feature_is_off_with_reason_even_with_an_event(site):
    status = _status(site, events=_event("menu", "ok") + _event("digest", "failed"))

    for name in ("menu", "digest"):
        entry = _feature(status, name)
        assert entry["state"] == "off"
        assert entry["reason"] == "not configured"
        assert entry["result"] == "off"


def test_on_claude_has_the_mode_as_reason(site, monkeypatch):
    _set(monkeypatch, {"CLAUDE_CODE_OAUTH_TOKEN": "token"})

    claude = _feature(_status(site, events=_event("claude", "ok")), "claude")

    assert claude["state"] == "on"
    assert claude["reason"] == "subscription"


def test_warning_event_is_in_the_feature_and_the_run_list(site, monkeypatch):
    _set(monkeypatch, RSS_URL)
    # pipeline.sh (warn_feature) sends one line for one feature warning.
    events = _event("community_notes", "warning", COMMUNITY_WARNING)

    status = _status(site, events=events)

    community = _feature(status, "community_notes")
    assert community["result"] == "warning"
    assert community["warnings"] == [COMMUNITY_WARNING]
    assert status["warnings"] == [COMMUNITY_WARNING]
    assert status["result"] == "warning"


def test_run_level_warning_alone_gives_a_warning_run(site):
    text = "WARNING: CellarTracker notes fetch failed — continuing without notes"

    status = _status(site, events=_event("-", "warning", text))

    assert status["result"] == "warning"
    assert status["warnings"] == [text]
    assert all(f["warnings"] == [] for f in status["features"])


def test_failed_run_names_the_step_and_marks_features(site, monkeypatch):
    _set(monkeypatch, {**MENU_URL, **RSS_URL})

    status = _status(site, ("failed", "pairing"), _event("menu", "failed"))

    assert status["result"] == "failed"
    assert status["failed_step"] == "pairing"
    assert _feature(status, "menu")["result"] == "failed"
    assert _feature(status, "community_notes")["result"] == "not run"


def test_warning_event_with_no_text_gives_a_warning_run(site, monkeypatch):
    _set(monkeypatch, MENU_URL)

    status = _status(site, events=_event("menu", "warning"))

    assert status["result"] == "warning"
    assert status["warnings"] == []
    assert _feature(status, "menu")["warnings"] == []


def test_failed_feature_event_in_a_complete_run_gives_a_failed_run(site, monkeypatch):
    _set(monkeypatch, MENU_URL)

    status = _status(site, events=_event("menu", "failed"))

    assert status["result"] == "failed"
    assert status["failed_step"] is None


@pytest.mark.parametrize(
    ("step", "feature", "values"),
    [
        ("community notes", "community_notes", RSS_URL),
        ("notes", "claude", {"CLAUDE_CODE_OAUTH_TOKEN": "token"}),
        ("menu enrichment", "claude", {"CLAUDE_CODE_OAUTH_TOKEN": "token"}),
        ("pairing", "menu", MENU_URL),
        ("home assistant", "home_assistant", {"HA_ENABLED": "true"}),
        (
            "digest",
            "digest",
            {
                "SMTP_USERNAME": "u@example.test",
                "SMTP_PASSWORD": "pw",
                "DIGEST_RECIPIENTS": "r@example.test",
            },
        ),
    ],
)
def test_failed_step_of_one_feature_fails_the_feature(
    site, monkeypatch, step, feature, values
):
    _set(monkeypatch, values)

    status = _status(site, ("failed", step))

    assert _feature(status, feature)["result"] == "failed"


def test_failed_home_assistant_step_with_ha_off_gives_off(site):
    status = _status(site, ("failed", "home assistant"))

    assert _feature(status, "home_assistant")["result"] == "off"
    assert status["result"] == "failed"


@pytest.mark.parametrize(
    "step", ["settings", "fetch", "parse", "plan", "compare", "publish"]
)
def test_failed_shared_step_fails_no_feature(site, monkeypatch, step):
    _set(monkeypatch, {**MENU_URL, **RSS_URL, "HA_ENABLED": "true"})

    status = _status(site, ("failed", step))

    assert status["result"] == "failed"
    assert not [f for f in status["features"] if f["result"] == "failed"]


def test_step_features_name_steps_of_pipeline_sh():
    steps = set(re.findall(r'STEP="([^"]+)"', PIPELINE.read_text()))

    assert set(run_status.STEP_FEATURES) <= steps
    assert set(run_status.STEP_FEATURES.values()) <= set(settings.FEATURES)


def test_on_feature_with_no_event_is_not_run(site, monkeypatch):
    _set(monkeypatch, {"HEALTHCHECK_URL": "https://hc-ping.com/key/sync"})

    status = _status(site)

    assert _feature(status, "healthcheck")["result"] == "not run"


@pytest.mark.parametrize(
    ("results", "expected"),
    [
        (("ok", "warning"), "warning"),
        (("warning", "ok"), "warning"),
        (("ok", "warning", "failed"), "failed"),
        (("failed", "ok"), "failed"),
        (("ok", "ok"), "ok"),
    ],
)
def test_failed_wins_over_warning_and_warning_wins_over_ok(
    site, monkeypatch, results, expected
):
    _set(monkeypatch, MENU_URL)
    events = "".join(_event("menu", r, "x") for r in results)

    assert _feature(_status(site, events=events), "menu")["result"] == expected


def test_features_are_in_settings_order(site):
    status = _status(site)

    assert [f["name"] for f in status["features"]] == list(settings.FEATURES)


def test_run_time_is_iso_8601_with_an_offset(site):
    status = _status(site)

    run_time = datetime.fromisoformat(status["run_time"])
    assert run_time.utcoffset() is not None


def test_empty_lines_are_ignored(site, monkeypatch):
    _set(monkeypatch, MENU_URL)

    status = _status(site, events="\n" + _event("menu", "ok") + "\n\n")

    assert _feature(status, "menu")["result"] == "ok"


@pytest.mark.parametrize(
    "line",
    [
        pytest.param("nosuch\tok\t\n", id="unknown feature"),
        pytest.param("\tok\t\n", id="empty feature"),
        pytest.param("menu\tdone\t\n", id="unknown result"),
        pytest.param("menu\tok\n", id="too few fields"),
        pytest.param("menu\n", id="one field"),
        pytest.param("menu\tok\ttext\textra\n", id="too many fields"),
        pytest.param("-\tok\t\n", id="run-level event that is not a warning"),
        pytest.param("-\tfailed\t\n", id="run-level failed event"),
    ],
)
def test_bad_line_exits_1_with_a_message_and_writes_no_file(site, capsys, line):
    assert _run(["complete"], _event("menu", "ok") + line) == 1

    assert "ERROR:" in capsys.readouterr().err
    assert list(site.iterdir()) == []


def test_bad_line_removes_the_file_of_the_last_run(site):
    # The page must show "No run data", not an older run as the last run.
    (site / "status.json").write_text('{"schema": 1}')

    assert _run(["complete"], "nosuch\tok\t\n") == 1

    assert not (site / "status.json").exists()


@pytest.mark.parametrize(
    "args",
    [[], ["failed"], ["failed", ""], ["complete", "x"], ["done"], ["failed", "a", "b"]],
)
def test_bad_arguments_exit_2(site, capsys, args):
    assert _run(args) == 2

    assert "Usage:" in capsys.readouterr().err
    assert list(site.iterdir()) == []


def test_file_is_0644_and_no_temporary_file_stays(site):
    _status(site)

    assert (site / "status.json").stat().st_mode & 0o777 == 0o644
    assert [p.name for p in site.iterdir()] == ["status.json"]


def test_write_error_exits_1_removes_the_temporary_file_and_names_no_path(
    site, capsys, monkeypatch
):
    def fail(*_args):
        raise PermissionError(13, "Permission denied", str(site / "status.json"))

    monkeypatch.setattr(run_status.os, "replace", fail)

    assert _run(["complete"]) == 1

    err = capsys.readouterr().err
    assert "Permission denied" in err
    assert str(site) not in err
    assert list(site.iterdir()) == []


def test_write_error_removes_the_file_of_the_last_run(site, monkeypatch):
    (site / "status.json").write_text('{"schema": 1}')

    def fail(*_args):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(run_status.os, "replace", fail)

    assert _run(["complete"]) == 1

    assert list(site.iterdir()) == []


def test_unexpected_error_removes_the_file_of_the_last_run_and_raises(site):
    # Python reads a byte that is not UTF-8 on stdin as a lone surrogate, and
    # the UTF-8 write then fails with an error that is not an OSError.
    (site / "status.json").write_text('{"schema": 1}')

    with pytest.raises(UnicodeEncodeError):
        _run(["complete"], _event("-", "warning", "bad \udcff"))

    assert list(site.iterdir()) == []


def test_failed_remove_keeps_the_first_error_message(site, capsys, monkeypatch):
    def fail(*_args, **_kwargs):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(run_status.Path, "unlink", fail)

    assert _run(["complete"], "nosuch\tok\t\n") == 1

    err = capsys.readouterr().err
    assert "ERROR: Status file not written: event line 1" in err
    assert "WARNING: Old status file not removed" in err
    assert str(site) not in err


def test_missing_site_dir_exits_1(site, capsys, monkeypatch):
    monkeypatch.setenv("SITE_DIR", str(site / "missing"))

    assert _run(["complete"]) == 1

    assert "ERROR:" in capsys.readouterr().err
    assert not (site / "missing").exists()


def test_no_secret_value_is_in_the_file(site, monkeypatch):
    _set(monkeypatch, SECRETS)
    events = "".join(_event(name, "ok") for name in settings.FEATURES)

    assert _run(["failed", "fetch"], events) == 0
    text = (site / "status.json").read_text(encoding="utf-8")

    assert "SECRET-canary" not in text
    for value in SECRETS.values():
        assert value not in text


def test_no_secret_value_is_in_the_reason_of_an_incomplete_feature(site, monkeypatch):
    # Only one digest setting: the reason names the missing variables.
    _set(monkeypatch, {"SMTP_PASSWORD": "SECRET-canary-smtp-pass"})

    status = _status(site)

    digest = _feature(status, "digest")
    assert digest["state"] == "off"
    assert "SMTP_USERNAME" in digest["reason"]
    assert "SECRET-canary" not in json.dumps(status)


def test_operations_doc_lists_every_feature_in_settings_order():
    doc = (PIPELINE.parent / "docs" / "operations.md").read_text(encoding="utf-8")
    line = next(
        x for x in doc.splitlines() if x.startswith("- One row for each feature:")
    )
    listed = re.findall(r"`([a-z_]+)`", line.split(". ", 1)[0])

    assert listed == list(settings.FEATURES)


# --- next_run ------------------------------------------------------------------
# Each expected time is a literal. A value that cronsim computes would agree
# with the code by construction.

LA = "America/Los_Angeles"
SCHEDULE_WARNING = "WARNING: Next run not computed: SYNC_SCHEDULE not valid"
ZONE_WARNING = "WARNING: Next run not computed: time zone not valid"


@pytest.fixture
def next_run(site):
    """Run main() at a fixed instant and return next_run from status.json."""
    with pytest.MonkeyPatch.context() as patch:

        def run(at, schedule=None, zone=LA, args=("complete",)):
            instant = datetime.fromisoformat(at)

            class FrozenDatetime(datetime):
                @classmethod
                def now(cls, tz=None):
                    return instant.astimezone(UTC)

            patch.setenv("TZ", zone)
            # run_time gets its offset from libc. Some libcs read a changed TZ
            # only after tzset().
            time.tzset()
            if schedule is not None:
                patch.setenv("SYNC_SCHEDULE", schedule)
            patch.setattr(run_status, "datetime", FrozenDatetime)
            return _status(site, args)["next_run"]

        yield run
    time.tzset()


@pytest.mark.parametrize(
    ("at", "expected"),
    [
        pytest.param(
            "2026-06-10T10:07:00-07:00", "2026-06-10T10:30:00-07:00", id="first-half"
        ),
        pytest.param(
            "2026-06-10T10:41:00-07:00", "2026-06-10T11:00:00-07:00", id="second-half"
        ),
        pytest.param(
            "2026-06-10T21:41:00-07:00",
            "2026-06-10T22:00:00-07:00",
            id="second-expression",
        ),
    ],
)
def test_next_run_default_schedule_is_the_next_half_hour(next_run, at, expected):
    assert next_run(at) == expected


@pytest.mark.parametrize(
    ("at", "expected"),
    [
        ("2026-06-10T10:30:00-07:00", "2026-06-10T11:00:00-07:00"),
        ("2026-06-10T06:00:00-07:00", "2026-06-10T06:30:00-07:00"),
    ],
)
def test_next_run_on_a_fire_time_is_strictly_later(next_run, at, expected):
    assert next_run(at) == expected


@pytest.mark.parametrize(
    "at", ["2026-06-10T22:00:00-07:00", "2026-06-10T23:45:00-07:00"]
)
def test_next_run_in_the_night_gap_is_the_next_morning(next_run, at):
    assert next_run(at) == "2026-06-11T06:00:00-07:00"


@pytest.mark.parametrize(
    "schedule", ["15 14 * * *;45 11 * * *", "45 11 * * *;15 14 * * *"]
)
def test_next_run_with_two_expressions_is_the_earliest_in_any_order(next_run, schedule):
    assert next_run("2026-06-10T10:07:00-07:00", schedule) == (
        "2026-06-10T11:45:00-07:00"
    )


@pytest.mark.parametrize(
    ("schedule", "expected"),
    [
        ("17 3 * * *", "2026-06-11T03:17:00-07:00"),
        ("5 9 20 * *", "2026-06-20T09:05:00-07:00"),
    ],
)
def test_next_run_with_a_changed_cron_follows_it(next_run, schedule, expected):
    assert next_run("2026-06-10T10:07:00-07:00", schedule) == expected


@pytest.mark.parametrize("schedule", ["", "   ", " ; "])
def test_next_run_with_a_blank_schedule_uses_the_default(next_run, schedule):
    assert next_run("2026-06-10T10:07:00-07:00", schedule) == (
        "2026-06-10T10:30:00-07:00"
    )


@pytest.mark.parametrize("zone", ["Europe/Berlin", ":Europe/Berlin"])
def test_next_run_uses_the_zone_of_tz(next_run, zone):
    # 22:10 in Berlin is 13:10 in Los Angeles, where the next run is 13:30.
    assert next_run("2026-06-10T22:10:00+02:00", zone=zone) == (
        "2026-06-11T06:00:00+02:00"
    )


def test_next_run_with_an_empty_tz_uses_utc(next_run):
    assert next_run("2026-06-10T10:07:00+00:00", zone="") == (
        "2026-06-10T10:30:00+00:00"
    )


def test_next_run_without_tz_uses_the_zone_of_etc_localtime(site, monkeypatch):
    berlin = Path("/usr/share/zoneinfo/Europe/Berlin")
    if not berlin.is_file():
        pytest.skip("no system zoneinfo files")
    opened = []

    def fake_open(path, mode):
        opened.append(path)
        return berlin.open(mode)

    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat("2026-06-10T20:10:00+00:00")

    monkeypatch.delenv("TZ")
    monkeypatch.setattr(run_status, "open", fake_open, raising=False)
    monkeypatch.setattr(run_status, "datetime", FrozenDatetime)

    assert _status(site)["next_run"] == "2026-06-11T06:00:00+02:00"
    assert opened == ["/etc/localtime"]


def test_next_run_with_an_unknown_zone_is_null_with_a_warning(next_run, capsys):
    assert next_run("2026-06-10T10:07:00+00:00", zone="Nowhere/TZ-canary") is None

    captured = capsys.readouterr()
    assert ZONE_WARNING in captured.err
    assert "TZ-canary" not in captured.out + captured.err


@pytest.mark.parametrize(
    ("at", "schedule", "expected"),
    [
        pytest.param(
            "2026-03-07T22:00:00-08:00",
            None,
            "2026-03-08T06:00:00-07:00",
            id="spring-default",
        ),
        pytest.param(
            "2026-03-08T00:00:00-08:00",
            "0 0,6 * * *",
            "2026-03-08T06:00:00-07:00",
            id="spring-from-midnight",
        ),
        pytest.param(
            "2026-03-07T03:30:00-08:00",
            "30 3 * * *",
            "2026-03-08T03:30:00-07:00",
            id="spring-after-the-gap",
        ),
        pytest.param(
            "2026-10-31T22:00:00-07:00",
            None,
            "2026-11-01T06:00:00-08:00",
            id="fall-default",
        ),
        pytest.param(
            "2026-11-01T00:00:00-07:00",
            "0 0,6 * * *",
            "2026-11-01T06:00:00-08:00",
            id="fall-from-midnight",
        ),
    ],
)
def test_next_run_on_a_dst_night_has_the_new_offset(next_run, at, schedule, expected):
    assert next_run(at, schedule) == expected


# The expected values of the repeated-hour tests, the skipped-hour test and the
# xfail tests follow supercronic v0.2.33, measured
# with its cronexpr package and the loop of its cron.go: in the skipped hour the
# job does not fire at a nonexistent wall time, and in the repeated hour it
# fires once.


@pytest.mark.parametrize(
    ("at", "expected"),
    [
        pytest.param(
            "2026-11-01T00:10:00-07:00", "2026-11-01T01:30:00-07:00", id="before"
        ),
        pytest.param(
            "2026-11-01T01:30:00-07:00", "2026-11-02T01:30:00-08:00", id="at-the-fire"
        ),
        # cronsim gives 01:30 PDT here, which is before the run time.
        pytest.param(
            "2026-11-01T01:10:00-08:00", "2026-11-02T01:30:00-08:00", id="second-pass"
        ),
    ],
)
def test_next_run_in_the_repeated_hour_fires_once(next_run, at, expected):
    assert next_run(at, "30 1 * * *") == expected


def test_next_run_after_the_skipped_hour_is_the_next_day(next_run):
    assert next_run("2026-03-08T03:10:00-07:00", "30 2 * * *") == (
        "2026-03-09T02:30:00-07:00"
    )


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="cronsim follows Debian cron on DST nights, so next_run can differ from supercronic",
)
@pytest.mark.parametrize(
    ("at", "schedule", "expected"),
    [
        # cronsim gives 01:00 PST, a second pass through the repeated hour.
        pytest.param(
            "2026-11-01T01:30:00-07:00",
            "*/30 * * * *",
            "2026-11-01T02:00:00-08:00",
            id="fall-wildcard-hour",
        ),
        # cronsim gives 03:00 PDT. supercronic misses that slot.
        pytest.param(
            "2026-03-08T01:30:00-08:00",
            "*/30 * * * *",
            "2026-03-08T03:30:00-07:00",
            id="spring-wildcard-hour",
        ),
        # cronsim gives 03:00 PDT. supercronic fires early, at 01:30 PST.
        pytest.param(
            "2026-03-07T02:30:00-08:00",
            "30 2 * * *",
            "2026-03-08T01:30:00-08:00",
            id="spring-fixed-time-in-the-gap",
        ),
    ],
)
def test_next_run_on_a_dst_night_matches_supercronic(next_run, at, schedule, expected):
    assert next_run(at, schedule) == expected


@pytest.mark.parametrize(
    ("schedule", "cron_text"),
    [
        pytest.param("CRONCANARY * * * *", "CRONCANARY", id="garbage"),
        pytest.param("CRONCANARY 6 * *", "CRONCANARY", id="four-fields"),
        # cronsim accepts this one, with seconds as the first field.
        pytest.param("13 17 6 * * *", "13 17 6", id="six-fields"),
        pytest.param("0 0 31 2 *", "0 0 31 2", id="never-fires"),
        pytest.param("17 3 * * *;CRONCANARY * * * *", "CRONCANARY", id="bad-second"),
        pytest.param("CRONCANARY * * * *;17 3 * * *", "CRONCANARY", id="bad-first"),
        pytest.param(
            "17 3 * * *\nCRONCANARY * * * *", "CRONCANARY", id="control-character"
        ),
    ],
)
def test_next_run_with_an_invalid_schedule_is_null_with_a_warning_and_no_cron_text(
    next_run, site, capsys, schedule, cron_text
):
    assert next_run("2026-06-10T10:07:00-07:00", schedule) is None

    captured = capsys.readouterr()
    assert SCHEDULE_WARNING in captured.err
    text = (site / "status.json").read_text(encoding="utf-8")
    for output in (text, captured.out, captured.err):
        assert cron_text not in output


def test_next_run_is_in_the_file_of_a_failed_run(next_run):
    assert next_run("2026-06-10T10:07:00-07:00", args=("failed", "fetch")) == (
        "2026-06-10T10:30:00-07:00"
    )


def test_valid_schedule_text_is_not_in_the_file_or_the_output(next_run, site, capsys):
    next_run("2026-06-10T10:07:00-07:00", "17 3 */9 * *")

    captured = capsys.readouterr()
    text = (site / "status.json").read_text(encoding="utf-8")
    for output in (text, captured.out, captured.err):
        assert "*/9" not in output


@pytest.mark.parametrize(
    "schedule",
    [
        pytest.param("0 6 */2 * 1", id="stepped-day-of-month"),
        pytest.param("0 6 15 * */2", id="stepped-day-of-week"),
    ],
)
def test_next_run_is_null_when_cronsim_and_supercronic_join_the_days_differently(
    next_run, capsys, schedule
):
    # cronsim joins the two day fields with AND when one starts with "*", as in
    # "*/2". supercronic joins them with OR unless a field is only "*", so a
    # computed time can be days late.
    assert next_run("2026-12-16T11:11:00-08:00", schedule) is None
    assert SCHEDULE_WARNING in capsys.readouterr().err


@pytest.mark.parametrize(
    "end",
    [
        pytest.param(20, id="cut-in-the-header"),
        pytest.param(None, id="cut-in-the-footer"),
    ],
)
def test_next_run_with_a_truncated_zone_file_is_null_with_a_warning(
    monkeypatch, capsys, end
):
    def truncated() -> ZoneInfo:
        data = Path("/etc/localtime").read_bytes()
        # The footer is the TZ string between the last two newlines.
        cut = data[:-1].rindex(b"\n") if end is None else end
        return ZoneInfo.from_file(io.BytesIO(data[:cut]))

    monkeypatch.setattr(run_status, "_local_zone", truncated)

    assert run_status.next_run_after(datetime.now().astimezone()) is None
    assert ZONE_WARNING in capsys.readouterr().err


def test_next_run_with_two_fixed_day_fields_is_the_first_day_that_matches_either(
    next_run,
):
    assert next_run("2026-12-16T11:11:00-08:00", "0 6 15 * 1") == (
        "2026-12-21T06:00:00-08:00"
    )


def test_next_run_with_a_zone_offset_out_of_range_names_the_time_zone(
    monkeypatch, capsys
):
    # ZoneInfo loads this file. The offset fails only when a time uses it.
    tzif = (
        b"TZif"
        + bytes(16)
        + struct.pack(">6l", 0, 0, 0, 0, 1, 4)
        + struct.pack(">lbb", 100000, 0, 0)
        + b"BAD\0"
    )
    monkeypatch.delenv("SYNC_SCHEDULE", raising=False)
    monkeypatch.setattr(
        run_status, "_local_zone", lambda: ZoneInfo.from_file(io.BytesIO(tzif))
    )

    assert run_status.next_run_after(datetime.now().astimezone()) is None
    err = capsys.readouterr().err
    assert ZONE_WARNING in err
    assert SCHEDULE_WARNING not in err
