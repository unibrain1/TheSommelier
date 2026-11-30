#!/usr/bin/env python3
"""Write SITE_DIR/status.json, the result of the last sync, for status.html.

Usage: run_status.py complete | run_status.py failed <step>

pipeline.sh gives the events on stdin, one line for each event:

  <feature>\t<ok|warning|failed>\t<text>

The feature is a name of settings.FEATURES, or "-" for a warning of a core
step. A "-" event must have the result "warning". An empty line is ignored.
The run-level list holds the text of each warning event that has text, of a
feature or "-". A feature row holds the warnings of that feature. A failed
step of STEP_FEATURES also fails its feature. The on/off state and the
reason of each feature come from settings.feature().

Exit codes:
  0 — status.json written
  1 — a bad event line, or a setting or write error. No file is written, and
      the file of an earlier run is removed when SITE_DIR is known.
  2 — bad arguments
"""

import json
import os
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, TextIO

import settings

SCHEMA = 1
RUN_LEVEL = "-"
RESULTS = ("ok", "warning", "failed")
STATUS_FILE = "status.json"
# A STEP name of pipeline.sh -> the feature that owns the step. Only a step of
# one feature is here. The shared steps (settings, fetch, parse, plan, compare,
# publish) do work for all features, so their failure fails no feature.
# pipeline.sh marks menu failed itself at the calendar fetch and the menu parse.
STEP_FEATURES = {
    "community notes": "community_notes",
    "notes": "claude",
    "menu enrichment": "claude",
    "pairing": "menu",
    "home assistant": "home_assistant",
    "digest": "digest",
}


class EventError(ValueError):
    """An event line that pipeline.sh must not send."""


@dataclass(frozen=True)
class Event:
    feature: str
    result: str
    text: str


def parse_events(text: str) -> list[Event]:
    """Parse the event lines. Raise EventError for a bad line.

    A bad line is a bug in pipeline.sh, so it must stop the write and not hide.
    The message does not show the event text.
    """
    events = []
    # Not splitlines(): it also splits at characters that a text can hold.
    for number, line in enumerate(text.split("\n"), start=1):
        if not line:
            continue
        fields = line.split("\t")
        if len(fields) != 3:
            raise EventError(f"event line {number} has {len(fields)} fields, not 3")
        feature, result, event_text = fields
        if feature != RUN_LEVEL and feature not in settings.FEATURES:
            raise EventError(f"event line {number} has an unknown feature")
        if result not in RESULTS:
            raise EventError(f"event line {number} has an unknown result")
        if feature == RUN_LEVEL and result != "warning":
            raise EventError(
                f"event line {number} is a run-level event that is not a warning"
            )
        events.append(Event(feature, result, event_text))
    return events


def _warning_texts(events: list[Event]) -> list[str]:
    return [e.text for e in events if e.result == "warning" and e.text]


def _worst(results: list[str], default: str) -> str:
    # RESULTS is in order of severity, so the worst result is the max.
    return max(results, key=RESULTS.index, default=default)


def _feature_entry(
    name: str, events: list[Event], failed_step: str | None
) -> dict[str, Any]:
    state = settings.feature(name)
    entry = {"name": name, "state": "off", "reason": state.reason}
    if not state.on:
        # An off feature has the result off and no warnings of its own, so its
        # warnings show only in the run-level list.
        return {**entry, "result": "off", "warnings": []}
    own = [e for e in events if e.feature == name]
    results = [e.result for e in own]
    if STEP_FEATURES.get(failed_step or "") == name:
        results.append("failed")
    result = _worst(results, "not run")
    return {**entry, "state": "on", "result": result, "warnings": _warning_texts(own)}


def build_status(
    events: list[Event], failed_step: str | None, run_time: datetime
) -> dict[str, Any]:
    """Apply the result rules. failed_step is None for a complete run.

    The run result is the worst event result, or failed when a step failed.
    """
    results = [e.result for e in events]
    if failed_step is not None:
        results.append("failed")
    # A warning event with no text still makes a warning run.
    result = _worst(results, "ok")
    return {
        "schema": SCHEMA,
        "run_time": run_time.isoformat(timespec="seconds"),
        "result": result,
        "failed_step": failed_step,
        "warnings": _warning_texts(events),
        "features": [
            _feature_entry(name, events, failed_step) for name in settings.FEATURES
        ],
    }


def write_status(path: Path, status: dict[str, Any]) -> None:
    """Write the file through a temporary file in the same folder.

    The temporary file is in the same folder, so os.replace stays on one file
    system and is atomic. The page never reads a cut-off file.
    """
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(status, f, indent=2, ensure_ascii=False)
            f.write("\n")
        # mkstemp creates mode 0600, and the web server user must read the file.
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _remove_old_status(site: Path | None) -> None:
    """Remove the file of an earlier run, so the page does not show it as last.

    site is None when settings.site_dir() failed. A second error only warns,
    so it does not hide the first message.
    """
    if site is None:
        return
    try:
        (site / STATUS_FILE).unlink(missing_ok=True)
    except OSError as e:
        print(
            f"WARNING: Old status file not removed from SITE_DIR: "
            f"{e.strerror or type(e).__name__}",
            file=sys.stderr,
        )


def _usage() -> int:
    print(
        "Usage: run_status.py complete | run_status.py failed <step>", file=sys.stderr
    )
    return 2


def main(argv: list[str] | None = None, stdin: TextIO | None = None) -> int:
    """Read the events and write status.json. Return the exit code."""
    args = sys.argv[1:] if argv is None else argv
    if args == ["complete"]:
        failed_step = None
    elif len(args) == 2 and args[0] == "failed" and args[1]:
        failed_step = args[1]
    else:
        return _usage()

    site: Path | None = None
    try:
        site = settings.site_dir()
        events = parse_events((sys.stdin if stdin is None else stdin).read())
        status = build_status(events, failed_step, datetime.now().astimezone())
        write_status(site / STATUS_FILE, status)
    except (EventError, settings.SettingError) as e:
        print(f"ERROR: Status file not written: {e}", file=sys.stderr)
        _remove_old_status(site)
        return 1
    except OSError as e:
        # strerror only: the exception text holds the path, a setting value.
        print(
            f"ERROR: Status file not written in SITE_DIR: "
            f"{e.strerror or type(e).__name__}",
            file=sys.stderr,
        )
        _remove_old_status(site)
        return 1
    except Exception:
        # An unexpected error is a bug, so the traceback stays. The old file
        # must still go, or the page shows an earlier run as the last run.
        _remove_old_status(site)
        raise
    return 0


if __name__ == "__main__":
    sys.exit(main())
