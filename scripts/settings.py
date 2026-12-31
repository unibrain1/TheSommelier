#!/usr/bin/env python3
"""Settings from plain environment variables — the one place for the rules.

The host injects the values (compose env_file, op run, Ansible vault). Python
scripts import the functions. Shell scripts use the CLI, because the security
rules forbid eval:

  settings.py check              Log the state of each feature. Exit 1 when a
                                 required variable (USERNAME, PASSWORD) is
                                 missing or holds a control character.
  settings.py enabled <feature>  Exit 0 when the feature is on, else 1.
  settings.py get <name>         Print one value (data_dir, site_dir,
                                 sync_schedule, digest_schedule).

A bad argument exits 2. DATA_DIR defaults to /data, SITE_DIR defaults to
$DATA_DIR/site, and CONFIG_DIR (the folder of the plan files) defaults to
/config.
HEALTH_MAX_AGE_MINUTES defaults to 600. A value that is not a positive integer
gives the default, and check logs a warning.
CELLAR_HISTORY_START (YYYY-MM-DD, from 1900, not in the future) is optional. With an
invalid value, check logs a warning and the Cellar Insights data is not built.
get removes each blank entry (between ";") of SYNC_SCHEDULE or
DIGEST_SEND_SCHEDULE. A value with no entry left gives the default and a
warning. Only SYNC_SCHEDULE can hold more than one cron expression.
get exits 1 (not 2) when a schedule holds a control character, such as a line
break, or when DIGEST_SEND_SCHEDULE holds more than one cron expression.

A feature turns on when all its settings are present and valid. Only
home_assistant has a <FEATURE>_ENABLED flag. It has no settings, so it turns
on only when its flag is a true value. The claude feature turns on when
exactly one of ANTHROPIC_API_KEY (API key mode) and CLAUDE_CODE_OAUTH_TOKEN
(subscription mode) is set. The menu feature turns on when
GOOGLE_CALENDAR_ICS_URL is set to a valid http or https URL.

Each function reads os.environ when it is called, not at import, so tests can
change the environment with monkeypatch.
"""

import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

REQUIRED = ("USERNAME", "PASSWORD")

# The two Claude keys, one for each mode. Exactly one is allowed, so the
# choice of bill is explicit and not left to the CLI.
CLAUDE_API_KEY = "ANTHROPIC_API_KEY"
CLAUDE_OAUTH_TOKEN = "CLAUDE_CODE_OAUTH_TOKEN"
# Not a mode. The subprocess must never get it.
UNUSED_ANTHROPIC_VAR = "ANTHROPIC_AUTH_TOKEN"
CLAUDE_CREDENTIALS = (CLAUDE_API_KEY, UNUSED_ANTHROPIC_VAR, CLAUDE_OAUTH_TOKEN)

# The claude subprocess gets only these variables, so a new secret in .env
# cannot reach it by default. The prefixes keep the CLI and provider settings.
CLAUDE_ENV_NAMES = frozenset(
    {
        "PATH",
        "HOME",
        "TMPDIR",
        "TZ",
        "LANG",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "NO_PROXY",
        "http_proxy",
        "https_proxy",
        "no_proxy",
        "ALL_PROXY",
        "all_proxy",
        "NODE_EXTRA_CA_CERTS",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
        "CLAUDE_CONFIG_DIR",
    }
)
CLAUDE_ENV_PREFIXES = ("LC_", "CLAUDE_CODE_", "ANTHROPIC_", "DISABLE_")

# The container gets its secrets from the host and runs no 1Password CLI. A
# service account token left in .env is a secret with no use. A checkout run
# with 1Password on a host needs the token, so check warns only in a container.
UNUSED_OP_VAR = "OP_SERVICE_ACCOUNT_TOKEN"
# Docker writes /.dockerenv and Podman writes /run/.containerenv.
CONTAINER_MARKERS = ("/.dockerenv", "/run/.containerenv")

# The SSH push to Home Assistant was removed in v4.0.0. A host that still sets
# this variable would otherwise see frozen sensors with no signal.
REMOVED_HA_VAR = "HA_SSH_TARGET"
# removed flag -> its feature. The settings alone turn these features on. A
# host that still sets a flag to false would otherwise get a feature it thinks
# is off, with no signal.
REMOVED_FLAGS: dict[str, str] = {
    "CLAUDE_ENABLED": "claude",
    "DIGEST_ENABLED": "digest",
    "COMMUNITY_NOTES_ENABLED": "community_notes",
}

# An older year in a date is a typing error.
FIRST_YEAR = 1900
DEFAULT_DATA_DIR = "/data"
DEFAULT_CONFIG_DIR = "/config"
DEFAULT_SMTP_HOST = "smtp.gmail.com"
DEFAULT_SMTP_PORT = 587
# The 8-hour night gap of the default schedule, plus 2 hours.
DEFAULT_HEALTH_MAX_AGE_MINUTES = 600
# ";" separates the cron expressions of one schedule.
DEFAULT_SYNC_SCHEDULE = "*/30 6-21 * * *;0 22 * * *"
DEFAULT_DIGEST_SCHEDULE = "0 8 * * *"

# feature -> (enable flag, settings that must be present). A feature with no
# flag is on when its settings are. The claude feature has its own rule in
# _claude_state().
FEATURES: dict[str, tuple[str | None, tuple[str, ...]]] = {
    "digest": (None, ("SMTP_USERNAME", "SMTP_PASSWORD", "DIGEST_RECIPIENTS")),
    "claude": (None, (CLAUDE_API_KEY, CLAUDE_OAUTH_TOKEN)),
    "community_notes": (None, ("CT_COMMUNITY_NOTES_RSS",)),
    "healthcheck": (None, ("HEALTHCHECK_URL",)),
    "healthcheck_digest": (None, ("HEALTHCHECK_DIGEST_URL",)),
    "menu": (None, ("GOOGLE_CALENDAR_ICS_URL",)),
    # Home Assistant pulls the two JSON files, so the app needs no credentials.
    # With no settings to check, only the flag can turn the feature on.
    "home_assistant": ("HA_ENABLED", ()),
}

# Every variable that this module reads. Tests clear these before each case.
ALL_VARS: tuple[str, ...] = (
    *REQUIRED,
    *(v for flag, needed in FEATURES.values() for v in (flag, *needed) if v),
    "DATA_DIR",
    "SITE_DIR",
    "CONFIG_DIR",
    "SITE_URL",
    "SMTP_HOST",
    "SMTP_PORT",
    "SMTP_FROM",
    "HEALTH_MAX_AGE_MINUTES",
    "CELLAR_HISTORY_START",
    "SYNC_SCHEDULE",
    "DIGEST_SEND_SCHEDULE",
    UNUSED_ANTHROPIC_VAR,
    UNUSED_OP_VAR,
    REMOVED_HA_VAR,
    *REMOVED_FLAGS,
)

_TRUE = {"true", "1", "yes"}
_FALSE = {"false", "0", "no"}

# Optional values that are not feature settings. An op:// value here would
# become a wrong path, host or address, with no other message.
_PATH_VARS = ("DATA_DIR", "SITE_DIR", "CONFIG_DIR")
_OTHER_VARS = ("SMTP_HOST", "SMTP_FROM", "SITE_URL")

# The state classes of the plan. Callers test kind, not the reason text, so a
# change to the log text cannot change what a caller does.
Kind = Literal["on", "disabled", "not_configured", "bad_flag", "incomplete"]
ClaudeMode = Literal["none", "api_key", "subscription", "conflict"]

_MODE_KEY: dict[str, str] = {
    "api_key": CLAUDE_API_KEY,
    "subscription": CLAUDE_OAUTH_TOKEN,
}
_MODE_LABEL: dict[str, str] = {"api_key": "API key", "subscription": "subscription"}

# Healthchecks.io check -> (feature, variable). Both checks use one URL rule,
# because both URLs hold a ping key and get a /fail suffix.
_HC_CHECKS: dict[str, tuple[str, str]] = {
    "sync": ("healthcheck", "HEALTHCHECK_URL"),
    "digest": ("healthcheck_digest", "HEALTHCHECK_DIGEST_URL"),
}
# feature -> URL variable, for the URL check of each feature.
_HC_VARS: dict[str, str] = dict(_HC_CHECKS.values())


class SettingError(ValueError):
    """A setting value that must stop the start. The message holds no value."""


@dataclass(frozen=True)
class FeatureState:
    name: str
    kind: Kind
    reason: str = ""
    # Names of variables that are missing or not valid. Never values.
    problems: list[str] = field(default_factory=list)

    @property
    def on(self) -> bool:
        return self.kind == "on"

    def log_line(self) -> str:
        # Only claude sets a reason when on: the mode label.
        if self.on:
            return (
                f"{self.name}: on ({self.reason})"
                if self.reason
                else f"{self.name}: on"
            )
        return f"{self.name}: off ({self.reason})"


@dataclass(frozen=True)
class SmtpSettings:
    host: str
    port: int | None
    username: str
    password: str = field(repr=False)
    sender: str
    recipients: list[str]


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def _unresolved(value: str) -> bool:
    """An op:// reference means the host did not resolve the secret."""
    return value.startswith("op://")


def _var_unresolved(var: str) -> bool:
    # DIGEST_RECIPIENTS is a list, so one op:// entry can follow a real address.
    if var == "DIGEST_RECIPIENTS":
        return any(_unresolved(r) for r in _recipients())
    return _unresolved(_env(var))


def data_dir() -> Path:
    return Path(_env("DATA_DIR") or DEFAULT_DATA_DIR)


def site_dir() -> Path:
    value = _env("SITE_DIR")
    return Path(value) if value else data_dir() / "site"


def config_dir() -> Path:
    return Path(_env("CONFIG_DIR") or DEFAULT_CONFIG_DIR)


def _has_control_char(value: str) -> bool:
    return any(ord(c) < 32 or ord(c) == 127 for c in value)


def required() -> list[str]:
    """Return the names of required variables that are missing or unresolved."""
    return [n for n in REQUIRED if not _env(n) or _unresolved(_env(n))]


def _recipients() -> list[str]:
    return [r.strip() for r in _env("DIGEST_RECIPIENTS").split(",") if r.strip()]


def _positive_int(raw: str) -> int | None:
    # isdigit alone accepts "²", which int() rejects.
    if not (raw.isascii() and raw.isdigit()):
        return None
    value = int(raw)
    return value if value >= 1 else None


def _smtp_port() -> int | None:
    raw = _env("SMTP_PORT")
    if not raw:
        return DEFAULT_SMTP_PORT
    port = _positive_int(raw)
    return port if port is not None and port <= 65535 else None


def _hc_url(var: str) -> str:
    return _env(var).rstrip("/")


def _http_url_valid(url: str) -> bool:
    """Return True for an http or https URL with a host and a valid port."""
    try:
        parts = urlsplit(url)
        parts.port  # noqa: B018 — raises ValueError for a port out of range
    except ValueError:
        return False
    # A space, a control character or a non-ASCII character fails only when the
    # URL is fetched, where the failure has no cause in the log. A bad paste
    # must fail here. A real URL is printable ASCII.
    return (
        parts.scheme in ("http", "https")
        and bool(parts.hostname)
        and parts.port != 0
        and all("!" <= c <= "~" for c in url)
    )


def _hc_url_valid(var: str) -> bool:
    url = _hc_url(var)
    # A query or a fragment, even an empty one, would swallow the /fail suffix.
    # urllib connects to the whole netloc, so userinfo or a backslash gives a
    # host that urlsplit does not see.
    return (
        _http_url_valid(url)
        and "?" not in url
        and "#" not in url
        and "@" not in urlsplit(url).netloc
        and "\\" not in url
    )


def _invalid_values(name: str) -> list[str]:
    """Variables of a feature that are set but have a value that is not valid."""
    problems = []
    if name == "digest":
        if _smtp_port() is None:
            problems.append("SMTP_PORT")
        problems += [v for v in ("SMTP_HOST", "SMTP_FROM") if _unresolved(_env(v))]
    elif name in _HC_VARS:
        var = _HC_VARS[name]
        url = _env(var)
        # An op:// value is already a problem, as an unresolved setting.
        if url and not _unresolved(url) and not _hc_url_valid(var):
            problems.append(var)
    elif name == "menu":
        url = _env("GOOGLE_CALENDAR_ICS_URL")
        # curl fetches the calendar, so the urllib rules of the ping URL do not
        # apply here. curl gets the raw value, not the stripped one. A space or
        # a CR from a CRLF .env would fail the fetch with no cause in the log.
        raw = os.environ.get("GOOGLE_CALENDAR_ICS_URL", "")
        if url and not _unresolved(url) and (raw != url or not _http_url_valid(url)):
            problems.append("GOOGLE_CALENDAR_ICS_URL")
    return problems


def _present(var: str) -> bool:
    if var == "DIGEST_RECIPIENTS":
        return bool(_recipients())
    return bool(_env(var))


def _key_set(environ: Mapping[str, str], var: str) -> bool:
    value = environ.get(var, "").strip()
    return bool(value) and not _unresolved(value)


def claude_mode(environ: Mapping[str, str] | None = None) -> ClaudeMode:
    """Return the Claude auth mode. An empty or op:// key counts as not set.

    environ defaults to os.environ, read at call time.
    """
    env = os.environ if environ is None else environ
    api_key = _key_set(env, CLAUDE_API_KEY)
    token = _key_set(env, CLAUDE_OAUTH_TOKEN)
    if api_key and token:
        return "conflict"
    if api_key:
        return "api_key"
    if token:
        return "subscription"
    return "none"


def claude_env(environ: Mapping[str, str]) -> dict[str, str]:
    """Return the environment for the claude subprocess.

    It holds only the variables in CLAUDE_ENV_NAMES or with a prefix in
    CLAUDE_ENV_PREFIXES. It holds no Claude credential except the key of the
    chosen mode. With mode none or conflict, it holds none of them.
    """
    env = {
        k: v
        for k, v in environ.items()
        if (k in CLAUDE_ENV_NAMES or k.startswith(CLAUDE_ENV_PREFIXES))
        and k not in CLAUDE_CREDENTIALS
    }
    key = _MODE_KEY.get(claude_mode(environ))
    if key:
        env[key] = environ[key].strip()
    return env


def _claude_state() -> FeatureState:
    mode = claude_mode()
    if mode == "conflict":
        return FeatureState(
            "claude",
            "incomplete",
            f"both {CLAUDE_API_KEY} and {CLAUDE_OAUTH_TOKEN} are set. "
            "Set one of them, or neither",
        )
    if mode == "none":
        return FeatureState("claude", "not_configured", "not configured")
    return FeatureState("claude", "on", _MODE_LABEL[mode])


def _flag_state(name: str, flag: str) -> FeatureState:
    """Apply the flag rule of a feature that has no settings."""
    flag_value = _env(flag).lower()
    if flag in os.environ and flag_value not in _TRUE | _FALSE:
        # An unknown value fails safe: the feature stays off.
        return FeatureState(name, "bad_flag", f"not valid: {flag}", [flag])
    if flag_value in _FALSE:
        return FeatureState(name, "disabled", f"disabled by {flag}")
    if flag_value in _TRUE:
        return FeatureState(name, "on")
    return FeatureState(name, "not_configured", f"set {flag}=true to turn on")


def _turn_on_rule(name: str) -> str:
    needed = FEATURES[name][1]
    # claude needs exactly one of its keys. The others need all their settings.
    if name == "claude":
        return f"The claude feature is on when exactly one of {' and '.join(needed)} is set."
    *rest, last = needed
    if not rest:
        return f"The {name} feature is on when {last} is set."
    return f"The {name} feature is on when {', '.join(rest)} and {last} are set."


def feature(name: str) -> FeatureState:
    """Apply the on/off rule to one feature."""
    if name not in FEATURES:
        raise ValueError(f"unknown feature: {name}")
    if name == "claude":
        return _claude_state()
    flag, needed = FEATURES[name]
    if flag is not None:
        return _flag_state(name, flag)

    present = [v for v in needed if _present(v)]
    if not present:
        return FeatureState(name, "not_configured", "not configured")

    problems = [v for v in needed if not _present(v) or _var_unresolved(v)]
    problems += _invalid_values(name)
    if problems:
        return FeatureState(
            name, "incomplete", "missing or not valid: " + ", ".join(problems), problems
        )
    return FeatureState(name, "on")


def smtp() -> SmtpSettings:
    """Return the SMTP values. Port is None when SMTP_PORT is not valid."""
    username = _env("SMTP_USERNAME")
    return SmtpSettings(
        host=_env("SMTP_HOST") or DEFAULT_SMTP_HOST,
        port=_smtp_port(),
        username=username,
        password=_env("SMTP_PASSWORD"),
        sender=_env("SMTP_FROM") or username,
        recipients=_recipients(),
    )


def healthcheck_url(status: str = "success", check: str = "sync") -> str | None:
    """Return the ping URL of a check (plus /fail), or None when its feature is off.

    check "sync" uses HEALTHCHECK_URL and "digest" uses HEALTHCHECK_DIGEST_URL.
    Raises ValueError for an unknown check.
    """
    if check not in _HC_CHECKS:
        raise ValueError(f"unknown check: {check}")
    name, var = _HC_CHECKS[check]
    if not feature(name).on:
        return None
    url = _hc_url(var)
    return url + "/fail" if status == "fail" else url


def community_notes_url() -> str:
    return _env("CT_COMMUNITY_NOTES_RSS")


def site_url() -> str:
    return _env("SITE_URL")


def _health_max_age() -> int | None:
    raw = _env("HEALTH_MAX_AGE_MINUTES")
    if not raw:
        return DEFAULT_HEALTH_MAX_AGE_MINUTES
    return _positive_int(raw)


def health_max_age_minutes() -> int:
    """Return the maximum age of plan.json for a healthy container.

    A value that is not valid gives the default. check_lines() warns about it.
    """
    return _health_max_age() or DEFAULT_HEALTH_MAX_AGE_MINUTES


def history_start(today: date | None = None) -> date | None:
    """Return the first date of the cellar history, or None when it is not set.

    today defaults to the current date. Raises SettingError when the value is
    not a date in the form YYYY-MM-DD, or when it is before 1900 or after today.
    """
    raw = _env("CELLAR_HISTORY_START")
    if not raw:
        return None
    try:
        start = date.fromisoformat(raw)
    except ValueError:
        start = None
    # fromisoformat also accepts other ISO forms, such as 20220404.
    if (
        start is None
        or start.isoformat() != raw
        or not date(FIRST_YEAR, 1, 1) <= start <= (today or date.today())
    ):
        raise SettingError(
            "ERROR: CELLAR_HISTORY_START is not valid. "
            "Use a date in the form YYYY-MM-DD, from 1900, that is not in the future."
        )
    return start


def _schedule(var: str, default: str, multiple: bool) -> str:
    # Each entry goes into the crontab as given. A newline would add a crontab
    # line that runs any command.
    value = os.environ.get(var, "")
    # Before the blank check, so that a lone line break is an error, not blank.
    if _has_control_char(value):
        raise SettingError(
            f"ERROR: {var} holds a control character. "
            "Use one line, with spaces between the fields."
        )
    # A crontab line with no schedule makes supercronic reject the whole file,
    # digest line included. str.strip also removes a no-break space.
    entries = [entry for entry in value.split(";") if entry.strip()]
    if not entries:
        if value:
            print(
                f"WARNING: {var} has no cron expression. Using the default.",
                file=sys.stderr,
            )
        return default
    # entrypoint.sh writes the digest as one crontab line. A ";" in that line
    # makes supercronic reject the whole crontab, sync lines included.
    if not multiple and len(entries) > 1:
        raise SettingError(
            f"ERROR: {var} holds more than one cron expression. Use one."
        )
    return ";".join(entries)


def sync_schedule() -> str:
    """Return SYNC_SCHEDULE with no blank entry, or the default when none is left.

    Raises SettingError when the value holds a control character.
    """
    return _schedule("SYNC_SCHEDULE", DEFAULT_SYNC_SCHEDULE, multiple=True)


def digest_schedule() -> str:
    """Return DIGEST_SEND_SCHEDULE with no blank entry, or the default when none is left.

    Raises SettingError when the value holds a control character or more than
    one cron expression.
    """
    return _schedule("DIGEST_SEND_SCHEDULE", DEFAULT_DIGEST_SCHEDULE, multiple=False)


OP_WARNING = (
    "WARNING: A value starts with op://. "
    "Resolve it before the start, for example with op run."
)


def check_lines() -> tuple[list[str], list[str], list[str]]:
    """Return (info lines, warnings, errors). No line holds a value."""
    states = [feature(n) for n in FEATURES]
    info = ["Settings:"] + [f"    {state.log_line()}" for state in states]
    warnings = []
    for state in states:
        n = state.name
        if state.problems:
            warnings.append(
                f"WARNING: {n} is off. Missing or not valid: {', '.join(state.problems)}"
            )
            if any(_var_unresolved(v) for v in state.problems):
                warnings.append(OP_WARNING)
        elif state.kind == "incomplete":
            # Only the claude conflict (both keys set) has no problem variable to name.
            warnings.append(f"WARNING: {n} is off ({state.reason}).")
    for var in (*_OTHER_VARS, CLAUDE_API_KEY, CLAUDE_OAUTH_TOKEN):
        if _unresolved(_env(var)) and not any(var in s.problems for s in states):
            warnings.append(f"WARNING: {var} is not resolved. It is not used.")
            warnings.append(OP_WARNING)
    if _health_max_age() is None:
        warnings.append(
            "WARNING: HEALTH_MAX_AGE_MINUTES is not a positive integer. "
            f"The health check uses {DEFAULT_HEALTH_MAX_AGE_MINUTES}."
        )
        if _unresolved(_env("HEALTH_MAX_AGE_MINUTES")):
            warnings.append(OP_WARNING)
    try:
        history_start()
    except SettingError:
        warnings.append(
            "WARNING: CELLAR_HISTORY_START is not a date in the form YYYY-MM-DD, "
            "or it is before 1900 or in the future. The Cellar Insights page has no data."
        )
        if _unresolved(_env("CELLAR_HISTORY_START")):
            warnings.append(OP_WARNING)
    # Each URL holds a secret, which http sends as clear text.
    on = {state.name: state.on for state in states}
    for name, var, url in (
        *((n, v, _hc_url(v)) for n, v in _HC_CHECKS.values()),
        ("menu", "GOOGLE_CALENDAR_ICS_URL", _env("GOOGLE_CALENDAR_ICS_URL")),
    ):
        if on[name] and urlsplit(url).scheme == "http":
            warnings.append(
                f"WARNING: {var} uses http. The value holds a secret. Use https."
            )
    if _env(UNUSED_ANTHROPIC_VAR):
        warnings.append(
            f"WARNING: {UNUSED_ANTHROPIC_VAR} is set. It is not used. "
            f"Remove it from .env. Set {CLAUDE_API_KEY} or {CLAUDE_OAUTH_TOKEN}."
        )
    if _env(UNUSED_OP_VAR) and any(os.path.exists(m) for m in CONTAINER_MARKERS):
        warnings.append(
            f"WARNING: {UNUSED_OP_VAR} is set. The Sommelier does not use it. "
            "Remove it from .env."
        )
    if _env(REMOVED_HA_VAR):
        warnings.append(
            f"WARNING: {REMOVED_HA_VAR} is set. The SSH push was removed. "
            "Remove it from .env. To feed the Home Assistant sensors, set "
            "HA_ENABLED=true and change the sensors to read the site URLs."
        )
    for var, name in REMOVED_FLAGS.items():
        # An empty value counts: before the removal, it turned the feature off.
        if var in os.environ:
            warnings.append(
                f"WARNING: {var} is set. The flag was removed. "
                f"Remove it from .env. {_turn_on_rule(name)}"
            )
    errors = [
        f"ERROR: Required variable {n} is missing or not resolved" for n in required()
    ]
    # pipeline.sh gives the credentials to curl as lines of a config. A newline
    # or a CR would end the line.
    errors += [
        f"ERROR: {n} holds a control character"
        for n in REQUIRED
        if _has_control_char(os.environ.get(n, ""))
    ]
    errors += [
        f"ERROR: {n} is not resolved. Set a path."
        for n in _PATH_VARS
        if _unresolved(_env(n))
    ]
    return info, warnings, errors


def _main(argv: list[str]) -> int:
    if len(argv) >= 1 and argv[0] == "check":
        info, warnings, errors = check_lines()
        for line in info:
            print(line)
        for line in warnings + errors:
            print(line, file=sys.stderr)
        return 1 if errors else 0
    if len(argv) == 2 and argv[0] == "enabled":
        if argv[1] not in FEATURES:
            print(f"ERROR: Unknown feature: {argv[1]}", file=sys.stderr)
            return 2
        return 0 if feature(argv[1]).on else 1
    if len(argv) == 2 and argv[0] == "get":
        getters = {
            "data_dir": data_dir,
            "site_dir": site_dir,
            "sync_schedule": sync_schedule,
            "digest_schedule": digest_schedule,
        }
        if argv[1] not in getters:
            print(f"ERROR: Unknown setting: {argv[1]}", file=sys.stderr)
            return 2
        try:
            print(getters[argv[1]]())
        except SettingError as e:
            print(e, file=sys.stderr)
            return 1
        return 0
    print(
        "Usage: settings.py check | enabled <feature> | get <data_dir|site_dir|"
        "sync_schedule|digest_schedule>",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
