"""Tests for run_status.py — the event parser, the result rules, the write."""

import io
import json
import re
from datetime import datetime
from pathlib import Path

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


def test_features_doc_lists_every_feature_in_settings_order():
    doc = (PIPELINE.parent / "docs" / "features.md").read_text(encoding="utf-8")
    line = next(
        x for x in doc.splitlines() if x.startswith("- One row for each feature:")
    )
    listed = re.findall(r"`([a-z_]+)`", line.split(". ", 1)[0])

    assert listed == list(settings.FEATURES)
