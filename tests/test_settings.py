"""Tests for settings.py — the on/off rule, required variables, paths, log."""

import dataclasses
import os
import re
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

import settings

REPO = Path(__file__).resolve().parent.parent
SETTINGS_CLI = str(REPO / "scripts" / "settings.py")

# Every variable that settings.py reads. A developer shell can set any of them.
SETTING_VARS = settings.ALL_VARS

# feature -> (flag or None, {variable: value}) with every setting present
FEATURES = {
    "digest": (
        None,
        {
            "SMTP_USERNAME": "SECRET-canary-smtp-user",
            "SMTP_PASSWORD": "SECRET-canary-smtp-pass",
            "DIGEST_RECIPIENTS": "SECRET-canary-rcpt@example.com",
        },
    ),
    "community_notes": (
        None,
        {"CT_COMMUNITY_NOTES_RSS": "https://example.com/SECRET-canary-rss"},
    ),
    "healthcheck": (
        None,
        {"HEALTHCHECK_URL": "https://hc-ping.com/SECRET-canary-hckey/the-sommelier"},
    ),
    "healthcheck_digest": (
        None,
        {"HEALTHCHECK_DIGEST_URL": "https://hc-ping.com/SECRET-canary-hckey/digest"},
    ),
    "menu": (
        None,
        {"GOOGLE_CALENDAR_ICS_URL": "https://example.com/SECRET-canary-ics"},
    ),
}

# Features with no settings to check. Only the flag can turn them on.
OPT_IN = {"home_assistant": "HA_ENABLED"}

# The claude feature has no flag. Its keys choose a mode.
API_KEY = "SECRET-canary-api-key"
OAUTH = "SECRET-canary-oauth"
CLAUDE_VALUES = {
    "api_key": {"ANTHROPIC_API_KEY": API_KEY},
    "subscription": {"CLAUDE_CODE_OAUTH_TOKEN": OAUTH},
}
CLAUDE_LOG = {
    "api_key": "claude: on (API key)",
    "subscription": "claude: on (subscription)",
}
CREDENTIALS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN")


def test_local_feature_list_matches_settings():
    """A feature added to settings.FEATURES needs a case in this file."""
    assert set(FEATURES) | set(OPT_IN) | {"claude"} == set(settings.FEATURES)


def test_a_feature_with_a_flag_has_no_settings():
    # feature() applies only the flag rule to a feature that has a flag. A flag
    # on a feature with settings would make those settings have no effect.
    for name, (flag, needed) in settings.FEATURES.items():
        assert not (flag and needed), name


def test_local_flags_match_settings():
    for name, (flag, _) in FEATURES.items():
        assert settings.FEATURES[name][0] == flag
    assert set(settings.REMOVED_FLAGS) == {
        "CLAUDE_ENABLED",
        "DIGEST_ENABLED",
        "COMMUNITY_NOTES_ENABLED",
    }


REQUIRED_VALUES = {
    "USERNAME": "SECRET-canary-user",
    "PASSWORD": "SECRET-canary-password",
}

# Features with more than one setting can be partly set.
MULTI = [(f, v) for f, (_, vs) in FEATURES.items() if len(vs) > 1 for v in vs]


@pytest.fixture
def clean_env(monkeypatch):
    for name in SETTING_VARS:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def set_feature(monkeypatch, name, skip=()):
    for var, value in FEATURES[name][1].items():
        if var not in skip:
            monkeypatch.setenv(var, value)


def run_cli(args, values=None):
    """Run settings.py as a script with an explicit environment."""
    env = {"PATH": os.environ["PATH"], **(values or {})}
    return subprocess.run(
        [sys.executable, SETTINGS_CLI, *args],
        env=env,
        capture_output=True,
        text=True,
        cwd=REPO,
    )


def all_canaries():
    values = [*REQUIRED_VALUES.values(), API_KEY, OAUTH]
    for _, vs in FEATURES.values():
        values += list(vs.values())
    return values


def feature_values(name):
    return dict(FEATURES[name][1])


# --- on/off rule for each feature ---------------------------------------


@pytest.mark.parametrize("name", FEATURES)
class TestFeatureRule:
    def test_on_when_all_settings_present(self, clean_env, name):
        set_feature(clean_env, name)
        state = settings.feature(name)
        assert state.on is True
        assert state.problems == []
        assert state.log_line() == f"{name}: on"

    def test_off_not_configured_when_nothing_set(self, clean_env, name):
        state = settings.feature(name)
        assert state.on is False
        assert not state.problems
        assert state.log_line() == f"{name}: off (not configured)"


@pytest.mark.parametrize(("name", "missing"), MULTI)
def test_partial_settings_give_off_with_warning_naming_variables(
    clean_env, name, missing
):
    set_feature(clean_env, name, skip=(missing,))
    state = settings.feature(name)
    assert state.on is False
    assert state.problems == [missing]
    values = {**REQUIRED_VALUES, **feature_values(name)}
    del values[missing]
    result = run_cli(["check"], values)
    assert result.returncode == 0
    assert f"{name}: off (missing or not valid: {missing})" in result.stdout
    assert re.search(rf"WARNING: {name} is off.*{missing}", result.stderr)
    for canary in all_canaries():
        assert canary not in result.stdout
        assert canary not in result.stderr


@pytest.mark.parametrize(
    ("name", "var"),
    [(f, v) for f, (_, vs) in FEATURES.items() for v in vs],
)
def test_op_reference_gives_off_with_warning(clean_env, name, var):
    set_feature(clean_env, name)
    clean_env.setenv(var, "op://vault/item/field-canary")
    state = settings.feature(name)
    assert state.on is False
    assert var in state.problems
    values = {
        **REQUIRED_VALUES,
        **feature_values(name),
        var: "op://vault/item/field-canary",
    }
    result = run_cli(["check"], values)
    assert result.returncode == 0
    assert re.search(rf"WARNING: {name} is off.*{var}", result.stderr)
    assert "op run" in result.stderr
    assert "op://vault/item/field-canary" not in result.stdout + result.stderr


def test_only_op_reference_set_is_not_silently_not_configured(clean_env):
    clean_env.setenv("HEALTHCHECK_URL", "op://vault/item/url")
    state = settings.feature("healthcheck")
    assert state.on is False
    assert state.problems


def test_unknown_feature_name_raises(clean_env):
    with pytest.raises(ValueError):
        settings.feature("nope")


# --- required variables -------------------------------------------------


@pytest.mark.parametrize("missing", list(REQUIRED_VALUES))
def test_required_missing_exits_nonzero(missing):
    values = {k: v for k, v in REQUIRED_VALUES.items() if k != missing}
    result = run_cli(["check"], values)
    assert result.returncode == 1
    assert missing in result.stderr
    others = [k for k in REQUIRED_VALUES if k != missing]
    for other in others:
        assert f"Required variable {other} " not in result.stderr


def test_required_all_present_exits_zero():
    result = run_cli(["check"], REQUIRED_VALUES)
    assert result.returncode == 0


def test_required_all_missing_names_both():
    result = run_cli(["check"], {})
    assert result.returncode == 1
    for name in REQUIRED_VALUES:
        assert name in result.stderr
    assert "GOOGLE_CALENDAR_ICS_URL" not in result.stderr


@pytest.mark.parametrize("empty", list(REQUIRED_VALUES))
@pytest.mark.parametrize("blank", ["", "   "])
def test_required_empty_value_is_missing(empty, blank):
    values = {**REQUIRED_VALUES, empty: blank}
    result = run_cli(["check"], values)
    assert result.returncode == 1
    assert empty in result.stderr


@pytest.mark.parametrize("name", list(REQUIRED_VALUES))
def test_required_op_reference_is_error_without_value(name):
    values = {**REQUIRED_VALUES, name: "op://vault/item/secret-canary"}
    result = run_cli(["check"], values)
    assert result.returncode == 1
    assert name in result.stderr
    assert "secret-canary" not in result.stdout + result.stderr


def test_required_function_lists_missing_names(clean_env):
    clean_env.setenv("USERNAME", "x")
    assert settings.required() == ["PASSWORD"]


def test_required_is_username_and_password_only():
    assert settings.REQUIRED == ("USERNAME", "PASSWORD")
    assert settings.FEATURES["menu"] == (None, ("GOOGLE_CALENDAR_ICS_URL",))


def test_check_without_calendar_url_exits_zero_and_logs_menu_off():
    result = run_cli(["check"], REQUIRED_VALUES)
    assert result.returncode == 0
    assert "menu: off (not configured)" in result.stdout
    assert "WARNING" not in result.stderr


# --- SMTP ---------------------------------------------------------------


def test_smtp_defaults(clean_env):
    set_feature(clean_env, "digest")
    smtp = settings.smtp()
    assert smtp.host == "smtp.gmail.com"
    assert smtp.port == 587


def test_smtp_host_port_from_env(clean_env):
    set_feature(clean_env, "digest")
    clean_env.setenv("SMTP_HOST", "mail.example.test")
    clean_env.setenv("SMTP_PORT", "2525")
    smtp = settings.smtp()
    assert smtp.host == "mail.example.test"
    assert smtp.port == 2525
    assert isinstance(smtp.port, int)
    assert settings.feature("digest").on is True


def test_smtp_from_defaults_to_username(clean_env):
    clean_env.setenv("SMTP_USERNAME", "sender@example.com")
    assert settings.smtp().sender == "sender@example.com"


def test_smtp_from_env_wins(clean_env):
    clean_env.setenv("SMTP_USERNAME", "sender@example.com")
    clean_env.setenv("SMTP_FROM", "Sommelier <wine@example.com>")
    assert settings.smtp().sender == "Sommelier <wine@example.com>"


def test_smtp_recipients_are_split_and_trimmed(clean_env):
    clean_env.setenv("DIGEST_RECIPIENTS", " a@x.com ,b@x.com,, ")
    assert settings.smtp().recipients == ["a@x.com", "b@x.com"]


@pytest.mark.parametrize("port", ["abc", "0", "70000", "-1", "587.5", "65536", "²"])
def test_invalid_smtp_port_turns_digest_off_with_warning(clean_env, port):
    set_feature(clean_env, "digest")
    clean_env.setenv("SMTP_PORT", port)
    state = settings.feature("digest")
    assert state.on is False
    assert "SMTP_PORT" in state.problems
    values = {**REQUIRED_VALUES, **feature_values("digest"), "SMTP_PORT": port}
    result = run_cli(["check"], values)
    assert result.returncode == 0
    assert re.search(r"WARNING: digest is off.*SMTP_PORT", result.stderr)


@pytest.mark.parametrize("port", ["1", "587", "65535"])
def test_valid_smtp_port_boundaries_keep_digest_on(clean_env, port):
    set_feature(clean_env, "digest")
    clean_env.setenv("SMTP_PORT", port)
    assert settings.feature("digest").on is True
    assert settings.smtp().port == int(port)


# --- HEALTH_MAX_AGE_MINUTES ----------------------------------------------


def test_health_max_age_default_is_600(clean_env):
    assert settings.health_max_age_minutes() == 600


def test_health_max_age_from_env(clean_env):
    clean_env.setenv("HEALTH_MAX_AGE_MINUTES", "30")
    assert settings.health_max_age_minutes() == 30


def test_check_gives_no_health_max_age_warning_for_valid_value():
    result = run_cli(["check"], {**REQUIRED_VALUES, "HEALTH_MAX_AGE_MINUTES": "30"})
    assert "HEALTH_MAX_AGE_MINUTES" not in result.stdout + result.stderr


@pytest.mark.parametrize(
    "value", ["0", "-5", "abc", "²", "op://vault/SECRET-canary-health/age"]
)
def test_invalid_health_max_age_gives_default_with_warning(clean_env, value):
    clean_env.setenv("HEALTH_MAX_AGE_MINUTES", value)
    assert settings.health_max_age_minutes() == 600
    result = run_cli(["check"], {**REQUIRED_VALUES, "HEALTH_MAX_AGE_MINUTES": value})
    assert result.returncode == 0
    assert "WARNING: HEALTH_MAX_AGE_MINUTES is not a positive integer" in result.stderr
    # A token match, because "0" is part of the default 600 in the warning.
    leak = re.compile(rf"(?<![\w-]){re.escape(value)}(?!\w)")
    assert not leak.search(result.stdout + result.stderr)


@pytest.mark.parametrize("recipients", [" , ,", ",", "   "])
def test_recipients_with_only_separators_count_as_missing(clean_env, recipients):
    set_feature(clean_env, "digest")
    clean_env.setenv("DIGEST_RECIPIENTS", recipients)
    state = settings.feature("digest")
    assert state.on is False
    assert state.problems == ["DIGEST_RECIPIENTS"]


# --- Healthchecks -------------------------------------------------------


HC_KEY = "SECRET-canary-hckey"


@pytest.mark.parametrize(
    "url",
    [
        f"https://hc-ping.com/{HC_KEY}/the-sommelier",
        f"https://hc-ping.com/{HC_KEY}",
        f"http://hc.example.test:8000/ping/{HC_KEY}",
        f"https://h.example.test:65535/{HC_KEY}",
    ],
    ids=["key_and_slug", "uuid", "self_hosted_prefix", "max_port"],
)
def test_healthcheck_url_is_used_as_given(clean_env, url):
    clean_env.setenv("HEALTHCHECK_URL", url)
    assert settings.feature("healthcheck").on is True
    assert settings.healthcheck_url() == url
    assert settings.healthcheck_url("fail") == url + "/fail"


@pytest.mark.parametrize("suffix", ["/", "///"])
def test_healthcheck_trailing_slash_gives_no_double_slash(clean_env, suffix):
    clean_env.setenv("HEALTHCHECK_URL", f"https://hc.example.test/{HC_KEY}{suffix}")
    assert settings.healthcheck_url() == f"https://hc.example.test/{HC_KEY}"
    assert settings.healthcheck_url("fail") == f"https://hc.example.test/{HC_KEY}/fail"


REJECTED_HC_URLS = [
    f"ftp://x/{HC_KEY}",
    f"hc-ping.com/{HC_KEY}",
    f"javascript:{HC_KEY}",
    "http://",
    f"http://[bad/{HC_KEY}",
    f"https://h:99999/{HC_KEY}",
    f"https://h:70000/{HC_KEY}",
    f"https://h:abc/{HC_KEY}",
    f"https://h:0/{HC_KEY}",
    f"https://h/{HC_KEY}?q=",
    f"https://h/{HC_KEY}#x",
    f"https://h/{HC_KEY}?",
    f"https://h/{HC_KEY}#",
    f"https://h/{HC_KEY} x",
    f"https://h/{HC_KEY}\nx",
    f"https://h/{HC_KEY}\tx",
    f"https://h/{HC_KEY}\x01x",
    f"https://h/{HC_KEY}\x7fx",
    f"https://h/{HC_KEY}\u00e9",
    f"https://h/{HC_KEY}\u200bx",
    f"https://h/{HC_KEY}\u00a0x",
    f"https://h\u00e9.test/{HC_KEY}",
    f"https://u@hc-ping.com/{HC_KEY}",
    f"https://u:p@hc-ping.com/{HC_KEY}",
    f"https://hc-ping.com\\@evil.test/{HC_KEY}",
]


@pytest.mark.parametrize("url", REJECTED_HC_URLS)
def test_healthcheck_rejected_url_turns_feature_off_without_value(clean_env, url):
    clean_env.setenv("HEALTHCHECK_URL", url)
    state = settings.feature("healthcheck")
    assert state.on is False
    assert state.kind == "incomplete"
    assert state.problems == ["HEALTHCHECK_URL"]
    assert (
        state.log_line() == "healthcheck: off (missing or not valid: HEALTHCHECK_URL)"
    )
    assert settings.healthcheck_url() is None
    assert settings.healthcheck_url("fail") is None
    # The warning names the variable and never holds the value.
    info, warnings, errors = settings.check_lines()
    assert any("HEALTHCHECK_URL" in w for w in warnings)
    assert HC_KEY not in "\n".join(info + warnings + errors)


def test_healthcheck_digest_url_is_used_as_given(clean_env):
    sync = f"https://hc-ping.com/{HC_KEY}/the-sommelier"
    digest = f"https://hc-ping.com/{HC_KEY}/digest"
    clean_env.setenv("HEALTHCHECK_URL", sync)
    clean_env.setenv("HEALTHCHECK_DIGEST_URL", digest + "/")
    assert settings.feature("healthcheck_digest").on is True
    assert settings.healthcheck_url(check="digest") == digest
    assert settings.healthcheck_url("fail", check="digest") == digest + "/fail"
    # The sync check keeps its own URL.
    assert settings.healthcheck_url() == sync
    assert settings.healthcheck_url("fail", check="sync") == sync + "/fail"


def test_healthcheck_digest_off_gives_no_url_even_with_sync_on(clean_env):
    clean_env.setenv("HEALTHCHECK_URL", f"https://hc-ping.com/{HC_KEY}")
    assert settings.feature("healthcheck_digest").kind == "not_configured"
    assert settings.healthcheck_url(check="digest") is None
    assert settings.healthcheck_url("fail", check="digest") is None


def test_healthcheck_url_unknown_check_raises(clean_env):
    clean_env.setenv("HEALTHCHECK_URL", f"https://hc-ping.com/{HC_KEY}")
    with pytest.raises(ValueError):
        settings.healthcheck_url(check="nope")


@pytest.mark.parametrize("url", REJECTED_HC_URLS)
def test_healthcheck_digest_rejected_url_turns_feature_off_without_value(
    clean_env, url
):
    clean_env.setenv("HEALTHCHECK_DIGEST_URL", url)
    state = settings.feature("healthcheck_digest")
    assert state.on is False
    assert state.kind == "incomplete"
    assert state.problems == ["HEALTHCHECK_DIGEST_URL"]
    assert state.log_line() == (
        "healthcheck_digest: off (missing or not valid: HEALTHCHECK_DIGEST_URL)"
    )
    assert settings.healthcheck_url(check="digest") is None
    assert settings.healthcheck_url("fail", check="digest") is None
    info, warnings, errors = settings.check_lines()
    assert any("HEALTHCHECK_DIGEST_URL" in w for w in warnings)
    assert HC_KEY not in "\n".join(info + warnings + errors)


def test_healthcheck_digest_op_url_is_one_unresolved_problem(clean_env):
    clean_env.setenv("HEALTHCHECK_DIGEST_URL", "op://vault/item/url")
    state = settings.feature("healthcheck_digest")
    assert state.on is False
    assert state.problems == ["HEALTHCHECK_DIGEST_URL"]
    _, warnings, _ = settings.check_lines()
    assert any("op run" in w for w in warnings)
    assert not any("vault/item" in w for w in warnings)


def test_healthcheck_op_url_is_one_unresolved_problem(clean_env):
    clean_env.setenv("HEALTHCHECK_URL", "op://vault/item/url")
    state = settings.feature("healthcheck")
    assert state.on is False
    assert state.problems == ["HEALTHCHECK_URL"]
    _, warnings, _ = settings.check_lines()
    assert any("op run" in w for w in warnings)
    assert not any("vault/item" in w for w in warnings)


def test_healthcheck_old_variables_alone_leave_feature_not_configured():
    # Owner decision: the old variables get no warning. The check reports "down".
    values = {
        **REQUIRED_VALUES,
        "HEALTHCHECK_PING_KEY": HC_KEY,
        "HEALTHCHECK_SLUG": "the-sommelier",
        "HEALTHCHECK_BASE_URL": "https://hc-ping.com",
        "HEALTHCHECK_ENABLED": "true",
    }
    result = run_cli(["check"], values)
    assert result.returncode == 0
    assert "healthcheck: off (not configured)" in result.stdout
    assert "WARNING" not in result.stdout + result.stderr
    assert run_cli(["enabled", "healthcheck"], values).returncode == 1


@pytest.mark.parametrize("flag_value", ["false", "0", "no", "maybe", ""])
def test_healthcheck_enabled_has_no_effect(clean_env, flag_value):
    url = f"https://hc-ping.com/{HC_KEY}"
    clean_env.setenv("HEALTHCHECK_URL", url)
    clean_env.setenv("HEALTHCHECK_ENABLED", flag_value)
    clean_env.setenv("HEALTHCHECK_PING_KEY", "other-key")
    clean_env.setenv("HEALTHCHECK_BASE_URL", "ftp://x")
    clean_env.setenv("HEALTHCHECK_SLUG", "a/b")
    assert settings.feature("healthcheck").kind == "on"
    assert settings.healthcheck_url() == url
    info, warnings, _ = settings.check_lines()
    assert any(re.fullmatch(r"\s*healthcheck: on", line) for line in info)
    assert not any("HEALTHCHECK_" in w for w in warnings)


def test_feature_state_is_frozen(clean_env):
    state = settings.feature("claude")
    with pytest.raises(dataclasses.FrozenInstanceError):
        state.on = True  # type: ignore[misc]


def test_smtp_settings_is_frozen(clean_env):
    for name, value in FEATURES["digest"][1].items():
        clean_env.setenv(name, value)
    smtp = settings.smtp()
    with pytest.raises(dataclasses.FrozenInstanceError):
        smtp.host = "evil.example.test"  # type: ignore[misc]


def test_smtp_password_is_not_in_repr(clean_env):
    for name, value in FEATURES["digest"][1].items():
        clean_env.setenv(name, value)
    smtp = settings.smtp()
    assert smtp.password == "SECRET-canary-smtp-pass"
    assert "SECRET-canary-smtp-pass" not in repr(smtp)
    assert "SECRET-canary-smtp-pass" not in str(smtp)
    # The other fields stay visible for debugging.
    assert "SECRET-canary-smtp-user" in repr(smtp)


def test_healthcheck_url_none_when_not_set(clean_env):
    assert settings.feature("healthcheck").kind == "not_configured"
    assert settings.healthcheck_url() is None


# --- Menu calendar ------------------------------------------------------

ICS_CANARY = "SECRET-canary-ics"


@pytest.mark.parametrize(
    "url",
    [
        f"https://calendar.google.com/calendar/ical/x/{ICS_CANARY}/basic.ics",
        f"http://cal.example.test:8080/{ICS_CANARY}.ics",
        f"https://h.example.test:65535/{ICS_CANARY}",
        f"https://h.example.test/{ICS_CANARY}.ics?token=abc&x=1",
    ],
    ids=["google", "http_port", "max_port", "query_allowed"],
)
def test_menu_valid_url_is_on(clean_env, url):
    clean_env.setenv("GOOGLE_CALENDAR_ICS_URL", url)
    state = settings.feature("menu")
    assert state.on is True
    assert state.log_line() == "menu: on"
    result = run_cli(["check"], {**REQUIRED_VALUES, "GOOGLE_CALENDAR_ICS_URL": url})
    assert result.returncode == 0
    assert re.search(r"^\s*menu: on$", result.stdout, re.MULTILINE)
    # test_check_warns_http_url_without_value covers the http warning.
    warnings = [ln for ln in result.stderr.splitlines() if "WARNING" in ln]
    if url.startswith("http:"):
        assert warnings == [HTTP_WARNING["GOOGLE_CALENDAR_ICS_URL"]]
    else:
        assert warnings == []
    assert ICS_CANARY not in result.stdout + result.stderr


@pytest.mark.parametrize(
    "url",
    [
        f"ftp://x/{ICS_CANARY}",
        "https://",
        f"https://h/{ICS_CANARY} x",
        f"https://h/{ICS_CANARY}\u00e9",
        f"https://h\u00e9.test/{ICS_CANARY}",
        f"https://h/{ICS_CANARY}\nx",
        f"https://h/{ICS_CANARY}\tx",
        f"https://h/{ICS_CANARY}\x01x",
        f"https://h:0/{ICS_CANARY}",
        f"https://h:99999/{ICS_CANARY}",
        f"https://h:abc/{ICS_CANARY}",
        f"calendar.example.test/{ICS_CANARY}",
        f"https://h/{ICS_CANARY}.ics ",
        f"https://h/{ICS_CANARY}.ics\r",
        f" https://h/{ICS_CANARY}.ics",
    ],
    ids=[
        "ftp",
        "no_host",
        "space",
        "non_ascii_path",
        "non_ascii_host",
        "newline",
        "tab",
        "control_char",
        "port_0",
        "port_99999",
        "port_text",
        "no_scheme",
        "trailing_space",
        "trailing_cr",
        "leading_space",
    ],
)
def test_menu_invalid_url_is_incomplete_not_a_crash(clean_env, url):
    clean_env.setenv("GOOGLE_CALENDAR_ICS_URL", url)
    state = settings.feature("menu")
    assert state.on is False
    assert state.kind == "incomplete"
    assert state.problems == ["GOOGLE_CALENDAR_ICS_URL"]
    result = run_cli(["check"], {**REQUIRED_VALUES, "GOOGLE_CALENDAR_ICS_URL": url})
    assert result.returncode == 0
    assert "menu: off (missing or not valid: GOOGLE_CALENDAR_ICS_URL)" in result.stdout
    assert (
        "WARNING: menu is off. Missing or not valid: GOOGLE_CALENDAR_ICS_URL"
        in result.stderr
    )
    assert ICS_CANARY not in result.stdout + result.stderr
    assert (
        run_cli(["enabled", "menu"], {"GOOGLE_CALENDAR_ICS_URL": url}).returncode == 1
    )


def test_menu_op_reference_gives_both_warnings_without_value():
    url = "op://vault/item/ics-canary"
    result = run_cli(["check"], {**REQUIRED_VALUES, "GOOGLE_CALENDAR_ICS_URL": url})
    assert result.returncode == 0
    assert "menu: off (missing or not valid: GOOGLE_CALENDAR_ICS_URL)" in result.stdout
    assert "WARNING: menu is off. Missing or not valid: GOOGLE_CALENDAR_ICS_URL" in (
        result.stderr
    )
    assert "op run" in result.stderr
    assert "ics-canary" not in result.stdout + result.stderr


def test_menu_url_with_query_is_valid_but_healthcheck_url_is_not(clean_env):
    url = "https://h.example.test/x?token=abc"
    clean_env.setenv("GOOGLE_CALENDAR_ICS_URL", url)
    clean_env.setenv("HEALTHCHECK_URL", url)
    assert settings.feature("menu").on is True
    assert settings.feature("healthcheck").on is False


# --- startup log --------------------------------------------------------


def test_check_log_lists_every_feature_and_no_secret():
    values = dict(REQUIRED_VALUES)
    for name in FEATURES:
        values.update(feature_values(name))
    values.update(CLAUDE_VALUES["subscription"])
    values["ANTHROPIC_AUTH_TOKEN"] = "SECRET-canary-anthropic-token"
    result = run_cli(["check"], values)
    assert result.returncode == 0
    for name in FEATURES:
        assert re.search(rf"^\s*{name}: on$", result.stdout, re.MULTILINE)
    assert re.search(r"^\s*claude: on \(subscription\)$", result.stdout, re.MULTILINE)
    combined = result.stdout + result.stderr
    for canary in all_canaries():
        assert canary not in combined
    assert "SECRET-canary" not in combined


def test_check_log_shows_state_of_off_features():
    values = {
        **REQUIRED_VALUES,
        "SMTP_USERNAME": "SECRET-canary-smtp-user",
    }
    result = run_cli(["check"], values)
    assert result.returncode == 0
    assert "claude: off (not configured)" in result.stdout
    assert "healthcheck: off (not configured)" in result.stdout
    assert "community_notes: off (not configured)" in result.stdout
    assert re.search(
        r"digest: off \(missing or not valid: SMTP_PASSWORD, DIGEST_RECIPIENTS\)",
        result.stdout,
    )
    assert "SECRET-canary" not in result.stdout + result.stderr


def test_check_gives_no_warning_when_all_features_not_configured():
    result = run_cli(["check"], REQUIRED_VALUES)
    assert result.returncode == 0
    assert "WARNING" not in result.stdout + result.stderr


@pytest.mark.parametrize("extra", [{}, CLAUDE_VALUES["subscription"]])
def test_check_warns_auth_token_is_not_used(extra):
    values = {**REQUIRED_VALUES, **extra, "ANTHROPIC_AUTH_TOKEN": "SECRET-canary-gw"}
    result = run_cli(["check"], values)
    assert result.returncode == 0
    lines = [ln for ln in result.stderr.splitlines() if "ANTHROPIC_AUTH_TOKEN" in ln]
    assert len(lines) == 1
    assert lines[0].startswith("WARNING: ANTHROPIC_AUTH_TOKEN is set. It is not used.")
    assert "SECRET-canary" not in result.stdout + result.stderr


def test_auth_token_alone_is_not_a_mode(clean_env):
    clean_env.setenv("ANTHROPIC_AUTH_TOKEN", "SECRET-canary-gw")
    assert settings.claude_mode() == "none"
    assert settings.feature("claude").kind == "not_configured"


def test_check_gives_no_warning_for_api_key_alone():
    result = run_cli(["check"], {**REQUIRED_VALUES, **CLAUDE_VALUES["api_key"]})
    assert result.returncode == 0
    assert "claude: on (API key)" in result.stdout
    assert "WARNING" not in result.stderr
    assert API_KEY not in result.stdout + result.stderr


def test_check_no_anthropic_warning_when_unset():
    result = run_cli(["check"], REQUIRED_VALUES)
    assert "ANTHROPIC" not in result.stdout + result.stderr


# --- paths and call-time reads ------------------------------------------


def test_values_read_at_call_time(clean_env, tmp_path):
    clean_env.setenv("DATA_DIR", str(tmp_path / "a"))
    assert settings.data_dir() == tmp_path / "a"
    clean_env.setenv("DATA_DIR", str(tmp_path / "b"))
    assert settings.data_dir() == tmp_path / "b"
    assert settings.feature("claude").on is False
    clean_env.setenv("CLAUDE_CODE_OAUTH_TOKEN", "t")
    assert settings.feature("claude").on is True
    clean_env.setenv("ANTHROPIC_API_KEY", "k")
    assert settings.feature("claude").on is False


def test_data_dir_default_is_slash_data(clean_env):
    assert settings.data_dir() == Path("/data")


def test_config_dir_default_is_config(clean_env):
    assert settings.config_dir() == Path("/config")


def test_config_dir_from_env(clean_env, tmp_path):
    clean_env.setenv("CONFIG_DIR", str(tmp_path))
    assert settings.config_dir() == tmp_path


def test_config_dir_empty_is_default(clean_env):
    clean_env.setenv("CONFIG_DIR", "")
    assert settings.config_dir() == Path("/config")


def test_plan_config_is_gone():
    assert "PLAN_CONFIG" not in settings.ALL_VARS
    assert "CONFIG_DIR" in settings.ALL_VARS
    assert not hasattr(settings, "plan_config_path")
    assert not hasattr(settings, "DEFAULT_PLAN_CONFIG")


def test_data_dir_empty_is_default(clean_env):
    clean_env.setenv("DATA_DIR", "")
    assert settings.data_dir() == Path("/data")


def test_data_dir_relative_value_is_accepted(clean_env):
    clean_env.setenv("DATA_DIR", "rel/data")
    assert settings.data_dir() == Path("rel/data")


def test_site_dir_default_is_data_dir_site(clean_env):
    assert settings.site_dir() == Path("/data/site")


def test_site_dir_follows_data_dir(clean_env, tmp_path):
    clean_env.setenv("DATA_DIR", str(tmp_path))
    assert settings.site_dir() == tmp_path / "site"


def test_explicit_site_dir_wins(clean_env, tmp_path):
    clean_env.setenv("DATA_DIR", str(tmp_path / "d"))
    clean_env.setenv("SITE_DIR", str(tmp_path / "elsewhere"))
    assert settings.site_dir() == tmp_path / "elsewhere"


def test_get_data_dir_default_is_data():
    result = run_cli(["get", "data_dir"])
    assert result.returncode == 0
    assert result.stdout.strip() == "/data"


def test_get_data_dir_empty_is_default():
    result = run_cli(["get", "data_dir"], {"DATA_DIR": ""})
    assert result.returncode == 0
    assert result.stdout.strip() == "/data"


def test_get_site_dir_default_is_data_dir_site():
    result = run_cli(["get", "site_dir"])
    assert result.returncode == 0
    assert result.stdout.strip() == "/data/site"


def test_get_site_dir_follows_data_dir(tmp_path):
    result = run_cli(["get", "site_dir"], {"DATA_DIR": str(tmp_path)})
    assert result.returncode == 0
    assert result.stdout.strip() == str(tmp_path / "site")


def test_get_explicit_site_dir_wins(tmp_path):
    result = run_cli(
        ["get", "site_dir"],
        {"DATA_DIR": str(tmp_path / "d"), "SITE_DIR": str(tmp_path / "s")},
    )
    assert result.returncode == 0
    assert result.stdout.strip() == str(tmp_path / "s")


def test_get_unknown_name_exits_2():
    result = run_cli(["get", "password"], {"PASSWORD": "SECRET-canary-password"})
    assert result.returncode == 2
    assert "SECRET-canary" not in result.stdout + result.stderr


def test_no_arguments_exits_2_with_usage():
    result = run_cli([])
    assert result.returncode == 2
    assert "Usage" in result.stderr


@pytest.mark.parametrize("name", FEATURES)
def test_enabled_exit_codes(name):
    on = run_cli(["enabled", name], feature_values(name))
    assert on.returncode == 0
    off = run_cli(["enabled", name], {})
    assert off.returncode == 1
    for result in (on, off):
        assert "SECRET-canary" not in result.stdout + result.stderr


# --- kind, op:// in lists and in optional values ---------------------------


@pytest.mark.parametrize(
    "flag_value, kind",
    [("false", "disabled"), ("maybe", "bad_flag"), ("true", "on")],
)
def test_kind_names_the_state_class(clean_env, flag_value, kind):
    clean_env.setenv("HA_ENABLED", flag_value)
    assert settings.feature("home_assistant").kind == kind


def test_kind_not_configured_and_incomplete(clean_env):
    assert settings.feature("digest").kind == "not_configured"
    set_feature(clean_env, "digest", skip=("SMTP_PASSWORD",))
    assert settings.feature("digest").kind == "incomplete"


def test_op_reference_in_recipient_list_turns_digest_off(clean_env):
    set_feature(clean_env, "digest")
    clean_env.setenv("DIGEST_RECIPIENTS", "a@example.com,op://vault/item/rcpt")
    state = settings.feature("digest")
    assert state.on is False
    assert state.problems == ["DIGEST_RECIPIENTS"]
    _, warnings, _ = settings.check_lines()
    assert settings.OP_WARNING in warnings


@pytest.mark.parametrize("var", ["SMTP_HOST", "SMTP_FROM"])
def test_op_reference_in_smtp_option_turns_digest_off(clean_env, var):
    set_feature(clean_env, "digest")
    clean_env.setenv(var, "op://vault/item/field")
    state = settings.feature("digest")
    assert state.on is False
    assert var in state.problems


@pytest.mark.parametrize("var", ["DATA_DIR", "SITE_DIR", "CONFIG_DIR"])
def test_op_reference_in_path_is_error(var):
    result = run_cli(["check"], {**REQUIRED_VALUES, var: "op://vault/item/path"})
    assert result.returncode == 1
    assert f"ERROR: {var} is not resolved" in result.stderr
    assert "op://vault" not in result.stdout + result.stderr


def test_op_reference_in_site_url_is_warning(clean_env):
    clean_env.setenv("SITE_URL", "op://vault/item/url")
    _, warnings, errors = settings.check_lines()
    assert "WARNING: SITE_URL is not resolved. It is not used." in warnings
    assert settings.OP_WARNING in warnings
    assert not any("SITE_URL" in e for e in errors)


def test_smtp_port_is_none_when_not_valid(clean_env):
    clean_env.setenv("SMTP_PORT", "abc")
    assert settings.smtp().port is None


# --- opt-in features (no settings besides the flag) ---------------------


@pytest.mark.parametrize(("name", "flag"), OPT_IN.items())
class TestOptInFeature:
    def test_off_when_flag_not_set(self, clean_env, name, flag):
        state = settings.feature(name)
        assert state.kind == "not_configured"
        assert state.on is False
        assert state.log_line() == f"{name}: off (set {flag}=true to turn on)"
        assert settings._main(["enabled", name]) == 1

    @pytest.mark.parametrize("value", ["true", "True", "TRUE", "1", "yes", "YES"])
    def test_on_when_flag_true(self, clean_env, name, flag, value):
        clean_env.setenv(flag, value)
        state = settings.feature(name)
        assert state.on is True
        assert state.log_line() == f"{name}: on"
        assert settings._main(["enabled", name]) == 0

    @pytest.mark.parametrize("value", ["false", "False", "0", "no", "NO"])
    def test_disabled_when_flag_false(self, clean_env, name, flag, value):
        clean_env.setenv(flag, value)
        state = settings.feature(name)
        assert state.kind == "disabled"
        assert settings._main(["enabled", name]) == 1

    @pytest.mark.parametrize("value", ["maybe", "2", "", "   ", "tru"])
    def test_bad_flag_value_keeps_feature_off_with_warning(
        self, clean_env, name, flag, value
    ):
        clean_env.setenv(flag, value)
        state = settings.feature(name)
        assert state.kind == "bad_flag"
        assert state.problems == [flag]
        assert settings._main(["enabled", name]) == 1
        result = run_cli(["check"], {**REQUIRED_VALUES, flag: value})
        assert result.returncode == 0
        assert f"WARNING: {name} is off" in result.stderr
        assert flag in result.stderr

    def test_check_log_shows_state_when_on(self, clean_env, name, flag):
        on = run_cli(["check"], {**REQUIRED_VALUES, flag: "true"})
        assert re.search(rf"^\s*{name}: on$", on.stdout, re.MULTILINE)
        assert "WARNING" not in on.stdout + on.stderr


# --- removed HA_SSH_TARGET ------------------------------------------------


def test_removed_ssh_target_gives_warning_without_value(clean_env):
    result = run_cli(
        ["check"], {**REQUIRED_VALUES, "HA_SSH_TARGET": "root@secret-host"}
    )
    assert result.returncode == 0
    assert "WARNING: HA_SSH_TARGET is set. The SSH push was removed." in result.stderr
    assert "secret-host" not in result.stdout + result.stderr


def test_no_ssh_target_warning_when_not_set(clean_env):
    result = run_cli(["check"], REQUIRED_VALUES)
    assert "HA_SSH_TARGET" not in result.stdout + result.stderr


# --- Claude auth mode ----------------------------------------------------


@pytest.mark.parametrize(
    ("values", "mode"),
    [
        ({}, "none"),
        (CLAUDE_VALUES["api_key"], "api_key"),
        (CLAUDE_VALUES["subscription"], "subscription"),
        ({**CLAUDE_VALUES["api_key"], **CLAUDE_VALUES["subscription"]}, "conflict"),
        # An op:// value is a secret the host did not resolve: not set.
        (
            {"ANTHROPIC_API_KEY": "op://v/i/k", "CLAUDE_CODE_OAUTH_TOKEN": OAUTH},
            "subscription",
        ),
        (
            {"ANTHROPIC_API_KEY": API_KEY, "CLAUDE_CODE_OAUTH_TOKEN": "op://v/i/t"},
            "api_key",
        ),
        ({"CLAUDE_CODE_OAUTH_TOKEN": "op://v/i/t"}, "none"),
        # Compose passes an unset host variable as an empty string.
        ({"ANTHROPIC_API_KEY": "", "CLAUDE_CODE_OAUTH_TOKEN": OAUTH}, "subscription"),
        ({"ANTHROPIC_API_KEY": "   ", "CLAUDE_CODE_OAUTH_TOKEN": ""}, "none"),
        ({"ANTHROPIC_AUTH_TOKEN": "SECRET-canary-gw"}, "none"),
    ],
)
def test_claude_mode(values, mode):
    assert settings.claude_mode(values) == mode


def test_claude_mode_reads_os_environ_by_default(clean_env):
    assert settings.claude_mode() == "none"
    clean_env.setenv("ANTHROPIC_API_KEY", API_KEY)
    assert settings.claude_mode() == "api_key"


@pytest.mark.parametrize("mode", ["api_key", "subscription"])
def test_claude_on_logs_the_mode(clean_env, mode):
    for var, value in CLAUDE_VALUES[mode].items():
        clean_env.setenv(var, value)
    state = settings.feature("claude")
    assert state.kind == "on"
    assert state.log_line() == CLAUDE_LOG[mode]
    result = run_cli(["check"], {**REQUIRED_VALUES, **CLAUDE_VALUES[mode]})
    assert re.search(
        rf"^\s*{re.escape(CLAUDE_LOG[mode])}$", result.stdout, re.MULTILINE
    )
    assert run_cli(["enabled", "claude"], CLAUDE_VALUES[mode]).returncode == 0


def test_claude_off_when_no_key(clean_env):
    state = settings.feature("claude")
    assert state.kind == "not_configured"
    assert state.log_line() == "claude: off (not configured)"
    assert run_cli(["enabled", "claude"], {}).returncode == 1


def test_claude_conflict_is_incomplete_and_names_both_keys(clean_env):
    clean_env.setenv("ANTHROPIC_API_KEY", API_KEY)
    clean_env.setenv("CLAUDE_CODE_OAUTH_TOKEN", OAUTH)
    state = settings.feature("claude")
    assert state.kind == "incomplete"
    assert "ANTHROPIC_API_KEY" in state.reason
    assert "CLAUDE_CODE_OAUTH_TOKEN" in state.reason


def test_check_with_both_keys_warns_once_and_exits_zero():
    values = {
        **REQUIRED_VALUES,
        **CLAUDE_VALUES["api_key"],
        **CLAUDE_VALUES["subscription"],
    }
    result = run_cli(["check"], values)
    assert result.returncode == 0
    assert "ERROR" not in result.stderr
    assert "claude: off" in result.stdout
    warnings = [ln for ln in result.stderr.splitlines() if ln.startswith("WARNING")]
    assert len(warnings) == 1
    assert "ANTHROPIC_API_KEY" in warnings[0]
    assert "CLAUDE_CODE_OAUTH_TOKEN" in warnings[0]
    assert run_cli(["enabled", "claude"], values).returncode == 1
    assert "SECRET-canary" not in result.stdout + result.stderr


@pytest.mark.parametrize("var", ["ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN"])
def test_check_warns_op_reference_in_claude_key(var):
    result = run_cli(["check"], {**REQUIRED_VALUES, var: "op://vault/SECRET-canary/k"})
    assert result.returncode == 0
    assert "claude: off (not configured)" in result.stdout
    assert f"WARNING: {var} is not resolved. It is not used." in result.stderr
    assert "op run" in result.stderr
    assert "SECRET-canary" not in result.stdout + result.stderr


REMOVED_FLAGS = settings.REMOVED_FLAGS


def _removed_flag_values(var):
    name = REMOVED_FLAGS[var]
    values = CLAUDE_VALUES["subscription"] if name == "claude" else feature_values(name)
    return name, values


@pytest.mark.parametrize("var", REMOVED_FLAGS)
@pytest.mark.parametrize("flag_value", ["false", "true", "", "SECRET-canary-flag"])
def test_removed_flag_warns_once_and_has_no_effect(clean_env, var, flag_value):
    name, values = _removed_flag_values(var)
    for key, value in {**values, var: flag_value}.items():
        clean_env.setenv(key, value)
    assert settings.feature(name).on is True
    env = {**REQUIRED_VALUES, **values, var: flag_value}
    result = run_cli(["check"], env)
    assert result.returncode == 0
    assert re.search(rf"^\s*{name}: on\b", result.stdout, re.MULTILINE)
    lines = [ln for ln in result.stderr.splitlines() if var in ln]
    assert len(lines) == 1
    assert lines[0].startswith(
        f"WARNING: {var} is set. The flag was removed. Remove it from .env."
    )
    assert "SECRET-canary" not in result.stdout + result.stderr
    assert run_cli(["enabled", name], env).returncode == 0


@pytest.mark.parametrize(
    ("var", "rule"),
    [
        (
            "CLAUDE_ENABLED",
            "The claude feature is on when exactly one of ANTHROPIC_API_KEY and "
            "CLAUDE_CODE_OAUTH_TOKEN is set.",
        ),
        (
            "DIGEST_ENABLED",
            "The digest feature is on when SMTP_USERNAME, SMTP_PASSWORD and "
            "DIGEST_RECIPIENTS are set.",
        ),
        (
            "COMMUNITY_NOTES_ENABLED",
            "The community_notes feature is on when CT_COMMUNITY_NOTES_RSS is set.",
        ),
    ],
)
def test_removed_flag_warning_names_the_settings(clean_env, var, rule):
    clean_env.setenv(var, "false")
    _, warnings, _ = settings.check_lines()
    assert (
        f"WARNING: {var} is set. The flag was removed. Remove it from .env. {rule}"
        in warnings
    )


@pytest.mark.parametrize("var", REMOVED_FLAGS)
def test_removed_flag_does_not_turn_a_feature_on(clean_env, var):
    name = REMOVED_FLAGS[var]
    clean_env.setenv(var, "true")
    assert settings.feature(name).on is False


@pytest.mark.parametrize("var", REMOVED_FLAGS)
def test_no_removed_flag_warning_when_not_set(var):
    _, values = _removed_flag_values(var)
    result = run_cli(["check"], {**REQUIRED_VALUES, **values})
    assert var not in result.stdout + result.stderr


ALL_CREDENTIALS = {
    "ANTHROPIC_API_KEY": API_KEY,
    "ANTHROPIC_AUTH_TOKEN": "SECRET-canary-gw",
    "CLAUDE_CODE_OAUTH_TOKEN": OAUTH,
}


@pytest.mark.parametrize(
    ("values", "kept"),
    [
        ({}, {}),
        ({"ANTHROPIC_AUTH_TOKEN": "SECRET-canary-gw"}, {}),
        (
            {**CLAUDE_VALUES["api_key"], "ANTHROPIC_AUTH_TOKEN": "g"},
            CLAUDE_VALUES["api_key"],
        ),
        (
            {**CLAUDE_VALUES["subscription"], "ANTHROPIC_AUTH_TOKEN": "g"},
            CLAUDE_VALUES["subscription"],
        ),
        (ALL_CREDENTIALS, {}),
        (
            {"ANTHROPIC_API_KEY": "op://v/i/k", "CLAUDE_CODE_OAUTH_TOKEN": OAUTH},
            CLAUDE_VALUES["subscription"],
        ),
        (
            {"ANTHROPIC_API_KEY": "", "CLAUDE_CODE_OAUTH_TOKEN": OAUTH},
            CLAUDE_VALUES["subscription"],
        ),
        ({"CLAUDE_CODE_OAUTH_TOKEN": f"  {OAUTH}\n"}, CLAUDE_VALUES["subscription"]),
    ],
)
def test_claude_env_holds_only_the_mode_credential(values, kept):
    environ = {"PATH": "/usr/bin", "HOME": "/home/x", **values}
    before = dict(environ)
    env = settings.claude_env(environ)
    assert {k: v for k, v in env.items() if k in CREDENTIALS} == kept
    assert env["PATH"] == "/usr/bin"
    assert env["HOME"] == "/home/x"
    # The caller's mapping stays as it was.
    assert environ == before


ALLOWED_ENV = {
    "PATH": "/usr/bin",
    "HOME": "/home/x",
    "TMPDIR": "/tmp",
    "TZ": "America/Los_Angeles",
    "LANG": "C.UTF-8",
    "LC_ALL": "C.UTF-8",
    "CLAUDE_CONFIG_DIR": "/tmp/.claude",
    "DISABLE_AUTOUPDATER": "1",
    "NODE_EXTRA_CA_CERTS": "/etc/ssl/ca.pem",
    "HTTPS_PROXY": "http://proxy.example.test:3128",
    "ALL_PROXY": "socks5://proxy.example.test:1080",
    "SSL_CERT_DIR": "/etc/ssl/certs",
    "CLAUDE_CODE_USE_BEDROCK": "1",
    "ANTHROPIC_BASE_URL": "https://gw.example.test",
}
BLOCKED_ENV = {
    "PASSWORD": "SECRET-canary-password",
    "USERNAME": "SECRET-canary-user",
    "SMTP_PASSWORD": "SECRET-canary-smtp-pass",
    "GOOGLE_CALENDAR_ICS_URL": "https://example.com/SECRET-canary-ics",
    "CT_COMMUNITY_NOTES_RSS": "https://example.com/SECRET-canary-rss",
    "HEALTHCHECK_URL": "https://hc-ping.com/SECRET-canary-hckey",
    "OP_SERVICE_ACCOUNT_TOKEN": "SECRET-canary-op",
}


def test_claude_env_keeps_only_allowed_names():
    environ = {**ALLOWED_ENV, **BLOCKED_ENV, **CLAUDE_VALUES["subscription"]}
    env = settings.claude_env(environ)
    assert env == {**ALLOWED_ENV, **CLAUDE_VALUES["subscription"]}


@pytest.mark.parametrize("mode", ["api_key", "subscription"])
def test_claude_env_never_passes_a_credential_by_prefix(mode):
    # Each credential matches an allowed prefix (ANTHROPIC_, CLAUDE_CODE_).
    other = {"api_key": "CLAUDE_CODE_OAUTH_TOKEN", "subscription": "ANTHROPIC_API_KEY"}[
        mode
    ]
    environ = {
        "PATH": "/usr/bin",
        **CLAUDE_VALUES[mode],
        "ANTHROPIC_AUTH_TOKEN": "SECRET-canary-gw",
        other: "op://vault/item/other",
    }
    env = settings.claude_env(environ)
    assert env == {"PATH": "/usr/bin", **CLAUDE_VALUES[mode]}


# --- control characters, http and unused variables ----------------------


@pytest.mark.parametrize("name", list(REQUIRED_VALUES))
@pytest.mark.parametrize("char", ["\n", "\r", "\t", "\x01", "\x7f"])
def test_check_errors_on_control_character_in_credentials(name, char):
    values = {**REQUIRED_VALUES, name: f"SECRET-canary{char}x"}
    result = run_cli(["check"], values)
    assert result.returncode == 1
    errors = [ln for ln in result.stderr.splitlines() if ln.startswith("ERROR")]
    assert errors == [f"ERROR: {name} holds a control character"]
    assert "SECRET-canary" not in result.stdout + result.stderr


def test_check_accepts_printable_and_non_ascii_credentials():
    values = {"USERNAME": "user name", "PASSWORD": 'p&w"d\\x\u00e9'}
    result = run_cli(["check"], values)
    assert result.returncode == 0
    assert "ERROR" not in result.stderr


HTTP_WARNING = {
    var: f"WARNING: {var} uses http. The value holds a secret. Use https."
    for var in ("HEALTHCHECK_URL", "HEALTHCHECK_DIGEST_URL", "GOOGLE_CALENDAR_ICS_URL")
}


@pytest.mark.parametrize(
    ("name", "var"),
    [
        ("healthcheck", "HEALTHCHECK_URL"),
        ("healthcheck_digest", "HEALTHCHECK_DIGEST_URL"),
        ("menu", "GOOGLE_CALENDAR_ICS_URL"),
    ],
)
@pytest.mark.parametrize("scheme", ["http", "HTTP"])
def test_check_warns_http_url_without_value(name, var, scheme):
    url = f"{scheme}://h.example.test/SECRET-canary-url"
    result = run_cli(["check"], {**REQUIRED_VALUES, var: url})
    assert result.returncode == 0
    # The warning does not turn the feature off.
    assert re.search(rf"^\s*{name}: on$", result.stdout, re.MULTILINE)
    warnings = [ln for ln in result.stderr.splitlines() if "WARNING" in ln]
    assert warnings == [HTTP_WARNING[var]]
    assert "SECRET-canary" not in result.stdout + result.stderr


@pytest.mark.parametrize("var", list(HTTP_WARNING))
def test_check_gives_no_http_warning_for_https_or_a_bad_url(var):
    for url in ("https://h.example.test/x", "http://"):
        result = run_cli(["check"], {**REQUIRED_VALUES, var: url})
        assert HTTP_WARNING[var] not in result.stderr


def _set_required(monkeypatch):
    for var, value in REQUIRED_VALUES.items():
        monkeypatch.setenv(var, value)


def test_check_warns_op_service_account_token_in_a_container(monkeypatch, tmp_path):
    marker = tmp_path / ".dockerenv"
    marker.touch()
    monkeypatch.setattr(settings, "CONTAINER_MARKERS", (str(marker),))
    _set_required(monkeypatch)
    monkeypatch.setenv("OP_SERVICE_ACCOUNT_TOKEN", "SECRET-canary-op")
    _, warnings, errors = settings.check_lines()
    assert errors == []
    lines = [ln for ln in warnings if "OP_SERVICE" in ln]
    assert lines == [
        "WARNING: OP_SERVICE_ACCOUNT_TOKEN is set. The Sommelier does not use it. "
        "Remove it from .env."
    ]
    assert "SECRET-canary" not in "".join(warnings)


def test_check_no_op_service_account_warning_on_a_host(monkeypatch, tmp_path):
    # op run for a checkout run needs the token in the shell.
    monkeypatch.setattr(settings, "CONTAINER_MARKERS", (str(tmp_path / "none"),))
    _set_required(monkeypatch)
    monkeypatch.setenv("OP_SERVICE_ACCOUNT_TOKEN", "SECRET-canary-op")
    _, warnings, _ = settings.check_lines()
    assert not [ln for ln in warnings if "OP_SERVICE" in ln]


def test_check_no_op_service_account_warning_when_unset(monkeypatch, tmp_path):
    marker = tmp_path / ".dockerenv"
    marker.touch()
    monkeypatch.setattr(settings, "CONTAINER_MARKERS", (str(marker),))
    _set_required(monkeypatch)
    monkeypatch.delenv("OP_SERVICE_ACCOUNT_TOKEN", raising=False)
    _, warnings, _ = settings.check_lines()
    assert not [ln for ln in warnings if "OP_SERVICE" in ln]


# --- schedules ----------------------------------------------------------

SCHEDULES = {
    "sync_schedule": ("SYNC_SCHEDULE", "*/30 6-21 * * *;0 22 * * *"),
    "digest_schedule": ("DIGEST_SEND_SCHEDULE", "0 8 * * *"),
}


@pytest.mark.parametrize("name", SCHEDULES)
@pytest.mark.parametrize(
    "char",
    ["\n", "\r", "\t", "\x01", "\x7f"],
    ids=["newline", "cr", "tab", "soh", "del"],
)
def test_get_schedule_rejects_control_character(name, char):
    var, _ = SCHEDULES[name]
    value = f"0 8 * * *{char}SECRET-canary-cmd"
    result = run_cli(["get", name], {var: value})
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr.strip() == (
        f"ERROR: {var} holds a control character. "
        "Use one line, with spaces between the fields."
    )
    assert "SECRET-canary" not in result.stderr


@pytest.mark.parametrize("name", SCHEDULES)
@pytest.mark.parametrize(
    ("unset", "blank"),
    [(True, ""), (False, ""), (False, "   ")],
    ids=["unset", "empty", "spaces"],
)
def test_get_schedule_default(name, unset, blank):
    var, default = SCHEDULES[name]
    result = run_cli(["get", name], {} if unset else {var: blank})
    assert result.returncode == 0
    assert result.stdout == default + "\n"
    # Only a value that is set but holds no entry warns.
    assert bool(result.stderr) == bool(blank)


@pytest.mark.parametrize("name", SCHEDULES)
def test_get_schedule_gives_the_value(name):
    var, _ = SCHEDULES[name]
    result = run_cli(["get", name], {var: "*/5 * * * *"})
    assert result.returncode == 0
    assert result.stdout == "*/5 * * * *\n"


def test_get_sync_schedule_gives_more_than_one_expression():
    result = run_cli(
        ["get", "sync_schedule"], {"SYNC_SCHEDULE": "*/5 * * * *;0 1 * * *"}
    )
    assert result.returncode == 0
    assert result.stdout == "*/5 * * * *;0 1 * * *\n"


@pytest.mark.parametrize("value", ["0 8 * * *;0 18 * * *", "0 8 * * *; ;0 18 * * *"])
def test_get_digest_schedule_rejects_more_than_one_expression(value):
    # entrypoint.sh writes the digest as one crontab line, and supercronic
    # rejects the whole crontab for a ";" in it.
    result = run_cli(["get", "digest_schedule"], {"DIGEST_SEND_SCHEDULE": value})
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr.strip() == (
        "ERROR: DIGEST_SEND_SCHEDULE holds more than one cron expression. Use one."
    )


@pytest.mark.parametrize("name", SCHEDULES)
@pytest.mark.parametrize(
    "value",
    ["   ", ";", "  ;  ", "\u00a0", "\u00a0;\u3000"],
    ids=["spaces", "separator", "blank_entries", "nbsp", "unicode_spaces"],
)
def test_get_schedule_with_no_entry_gives_the_default_and_warns(name, value):
    # A crontab line with no schedule makes supercronic reject the whole file.
    var, default = SCHEDULES[name]
    result = run_cli(["get", name], {var: value})
    assert result.returncode == 0
    assert result.stdout == default + "\n"
    assert result.stderr.strip() == (
        f"WARNING: {var} has no cron expression. Using the default."
    )


@pytest.mark.parametrize(
    ("name", "value", "expected"),
    [
        ("sync_schedule", "*/5 * * * *;\u00a0;  ;0 1 * * *;", "*/5 * * * *;0 1 * * *"),
        ("digest_schedule", "\u00a0;  ;0 1 * * *;", "0 1 * * *"),
    ],
)
def test_get_schedule_removes_blank_entries(name, value, expected):
    var, _ = SCHEDULES[name]
    result = run_cli(["get", name], {var: value})
    assert result.returncode == 0
    assert result.stdout == expected + "\n"
    assert result.stderr == ""


@pytest.mark.parametrize("name", SCHEDULES)
def test_get_schedule_rejects_a_lone_line_break(name):
    var, _ = SCHEDULES[name]
    result = run_cli(["get", name], {var: "\n"})
    assert result.returncode == 1
    assert "holds a control character" in result.stderr


# --- CELLAR_HISTORY_START ------------------------------------------------

HISTORY_WARNING = (
    "WARNING: CELLAR_HISTORY_START is not a date in the form YYYY-MM-DD, "
    "or it is before 1900 or in the future. The Cellar Insights page has no data."
)


@pytest.mark.parametrize("value", [None, "", "   "], ids=["unset", "empty", "blank"])
def test_history_start_not_set_gives_none(clean_env, value):
    if value is not None:
        clean_env.setenv("CELLAR_HISTORY_START", value)

    assert settings.history_start() is None


@pytest.mark.parametrize(
    "value", ["1900-01-01", "2022-04-04", "2025-03-09", "2025-03-10", " 2025-03-10 "]
)
def test_history_start_not_after_today_is_returned(clean_env, value):
    clean_env.setenv("CELLAR_HISTORY_START", value)

    start = settings.history_start(date(2025, 3, 10))

    assert start == date.fromisoformat(value.strip())


@pytest.mark.parametrize(
    "value",
    [
        "2025-03-11",
        "1899-12-31",
        "0202-04-04",
        "abc",
        "2022-4-4",
        "20220404",
        "2022-W14-1",
        "2022-13-01",
        "2022-02-30",
        "04/04/2022",
        "2022-04-04T00:00:00",
        "op://vault/item/start",
    ],
)
def test_history_start_invalid_or_future_raises_without_value(clean_env, value):
    clean_env.setenv("CELLAR_HISTORY_START", value)

    with pytest.raises(settings.SettingError) as error:
        settings.history_start(date(2025, 3, 10))

    assert str(error.value) == (
        "ERROR: CELLAR_HISTORY_START is not valid. "
        "Use a date in the form YYYY-MM-DD, from 1900, that is not in the future."
    )


def test_history_start_with_no_today_argument_uses_current_date(clean_env):
    today = date.today()
    clean_env.setenv("CELLAR_HISTORY_START", today.isoformat())
    assert settings.history_start() == today

    clean_env.setenv("CELLAR_HISTORY_START", (today + timedelta(days=1)).isoformat())
    with pytest.raises(settings.SettingError):
        settings.history_start()


@pytest.mark.parametrize(
    "values",
    [{}, {"CELLAR_HISTORY_START": ""}, {"CELLAR_HISTORY_START": "2022-04-04"}],
    ids=["unset", "blank", "valid"],
)
def test_check_usable_history_start_gives_no_warning(values):
    result = run_cli(["check"], {**REQUIRED_VALUES, **values})

    assert result.returncode == 0
    assert "CELLAR_HISTORY_START" not in result.stdout + result.stderr


@pytest.mark.parametrize("value", ["SECRET-canary-start", "2999-01-01"])
def test_check_invalid_history_start_warns_and_exits_zero(value):
    result = run_cli(["check"], {**REQUIRED_VALUES, "CELLAR_HISTORY_START": value})

    assert result.returncode == 0
    assert HISTORY_WARNING in result.stderr.splitlines()
    assert value not in result.stdout + result.stderr


def test_check_unresolved_history_start_also_gives_op_warning(clean_env):
    clean_env.setenv("CELLAR_HISTORY_START", "op://vault/item/start")

    _, warnings, _ = settings.check_lines()

    assert HISTORY_WARNING in warnings
    assert settings.OP_WARNING in warnings
