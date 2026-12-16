"""Behavior tests of the inline script in site/status.html.

Each test runs the script in node, in a vm context with a fake `document`, `fetch`,
`setInterval`, `Date.now` and `console`. A scenario settles the fetches and moves the
clock, then reads what the page shows.
"""

import json
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

import pytest

STATUS = Path(__file__).resolve().parent.parent / "site" / "status.html"

NOW_ISO = "2026-06-10T12:00:00+00:00"
NOW = int(datetime.fromisoformat(NOW_ISO).timestamp() * 1000)

SEC = 1000
MIN = 60 * SEC
HOUR = 60 * MIN

# Marks a key that status.json does not have, as distinct from a null value.
MISSING = object()

HARNESS = r"""
const vm = require('vm');
const [script, scenario, start] = process.argv.slice(1);

function element() {
  let text = '';
  return {
    hidden: false, className: '', children: [],
    get textContent() { return text; },
    // As in the DOM, a write of textContent removes the children.
    set textContent(value) { text = String(value); this.children = []; },
    appendChild(child) { this.children.push(child); return child; },
  };
}
const elements = {};
const byId = (id) => (elements[id] = elements[id] || element());
// The initial state of these elements comes from the markup of the page.
byId('status-message').textContent = 'Loading...';
byId('status-content').hidden = true;
byId('run-old').hidden = true;

let now = Number(start);
const requests = [];
const timers = [];
const warnings = [];
const errors = [];
const context = vm.createContext({
  document: {
    getElementById: byId,
    createElement: element,
    querySelectorAll: () => [],
  },
  fetch(url, options) {
    if (url !== 'status.json') return new Promise(() => {});
    return new Promise((resolve, reject) => requests.push({ options, resolve, reject }));
  },
  setInterval(fn, ms) { timers.push({ fn, ms }); },
  console: {
    warn: (...args) => warnings.push(args.map(String).join(' ')),
    error: (...args) => errors.push(args.map(String).join(' ')),
  },
  clock: () => now,
});
vm.runInContext('Date.now = clock;', context);
vm.runInContext(script, context);

const flush = () => new Promise((resolve) => setTimeout(resolve, 10));
async function settle(action) { action(); await flush(); }
const page = {
  requests, timers, warnings, errors,
  advance(ms) { now += ms; },
  tick() { timers.forEach((t) => t.fn()); },
  respond: (i, data) => settle(() => requests[i].resolve(
    { ok: true, status: 200, json: async () => JSON.parse(JSON.stringify(data)) })),
  badJson: (i) => settle(() => requests[i].resolve(
    { ok: true, status: 200, json: async () => JSON.parse('{ not json') })),
  http: (i, status) => settle(() => requests[i].resolve({ ok: false, status })),
  reject: (i) => settle(() => requests[i].reject(new TypeError('Failed to fetch'))),
  lists: () => ({
    features: byId('feature-body').children.map((tr) => tr.children[0].textContent),
    runWarnings: byId('run-warnings').children.map((li) => li.textContent),
    noWarnings: !byId('run-warnings-empty').hidden,
  }),
  shown: () => ({
    message: byId('status-message').textContent,
    visible: !byId('status-content').hidden,
    age: byId('run-age').textContent,
    old: !byId('run-old').hidden,
  }),
};

(async () => {
  const AsyncFunction = (async () => {}).constructor;
  const out = await new AsyncFunction('page', scenario)(page);
  process.stdout.write(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
"""


def _run(scenario: str):
    """Run a scenario against the page script and return the value that it returns."""
    node = shutil.which("node")
    if node is None:
        pytest.fail("node is not on PATH. Install Node.js to test site/status.html.")
    blocks = re.findall(
        r"<script[^>]*>(.*?)</script[^>]*>",
        STATUS.read_text(encoding="utf-8"),
        re.S | re.I,
    )
    assert len(blocks) == 1, f"expected one inline <script> in {STATUS}"
    proc = subprocess.run(
        [node, "-e", HARNESS, "--", blocks[0], scenario, str(NOW)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout, f"the scenario did not finish: {proc.stderr}"
    return json.loads(proc.stdout)


def _iso(offset_ms: int) -> str:
    """Return the time at NOW + offset_ms, with millisecond precision, in UTC."""
    seconds, millis = divmod(NOW + offset_ms, 1000)
    stamp = datetime.fromtimestamp(seconds, tz=datetime.fromisoformat(NOW_ISO).tzinfo)
    return f"{stamp:%Y-%m-%dT%H:%M:%S}.{millis:03d}Z"


def _status(run_time=MISSING, next_run=MISSING) -> dict:
    data = {"result": "ok", "features": []}
    if run_time is not MISSING:
        data["run_time"] = run_time
    if next_run is not MISSING:
        data["next_run"] = next_run
    return data


def _load(data: dict) -> dict:
    shown = _run(
        f"await page.respond(0, {json.dumps(data)});"
        "return { ...page.shown(), errors: page.errors };"
    )
    # An empty age is also what a page that did not render shows.
    assert shown.pop("errors") == []
    assert shown["visible"] is True
    return shown


@pytest.mark.parametrize(
    "age_ms, expected",
    [
        (0, "just now"),
        (59_999, "just now"),
        (MIN, "1 min ago"),
        (12 * MIN, "12 min ago"),
        (59 * MIN, "59 min ago"),
        (HOUR, "1 h 0 min ago"),
        (3 * HOUR + 5 * MIN, "3 h 5 min ago"),
        (23 * HOUR + 59 * MIN, "23 h 59 min ago"),
        (24 * HOUR, "1 d ago"),
        (-(4 * MIN + 59 * SEC), "just now"),
        (-(5 * MIN + 1), ""),
    ],
    ids=[
        "0s",
        "59.999s",
        "60s",
        "12min",
        "59min",
        "60min",
        "3h5min",
        "23h59min",
        "24h",
        "future-4min59s",
        "future-5min1ms",
    ],
)
def test_age_text_valid_run_time_shows_the_age(age_ms, expected):
    assert _load(_status(run_time=_iso(-age_ms)))["age"] == expected


@pytest.mark.parametrize(
    "run_time",
    [None, MISSING, 1781092800000, True, [_iso(0)], {"at": _iso(0)}, "", "garbage"],
    ids=["null", "missing", "number", "bool", "array", "object", "empty", "garbage"],
)
def test_age_text_run_time_not_valid_shows_no_age_and_no_badge(run_time):
    shown = _load(_status(run_time=run_time, next_run=_iso(-10 * HOUR)))

    assert shown["age"] == ""
    assert shown["old"] is False


@pytest.mark.parametrize(
    "past_grace_ms, expected",
    [(-1, False), (0, False), (1, True)],
    ids=["minus-1ms", "at-limit", "plus-1ms"],
)
def test_is_old_next_run_grace_boundary(past_grace_ms, expected):
    next_run = _iso(-HOUR - past_grace_ms)

    shown = _load(_status(run_time=_iso(-2 * HOUR), next_run=next_run))

    assert shown["old"] is expected


def test_is_old_long_age_with_future_next_run_is_not_old():
    shown = _load(_status(run_time=_iso(-700 * MIN), next_run=_iso(30 * MIN)))

    assert shown["old"] is False


@pytest.mark.parametrize(
    "next_run",
    [MISSING, None, 1781092800000, "", "garbage"],
    ids=["missing", "null", "number", "empty", "garbage"],
)
@pytest.mark.parametrize(
    "past_limit_ms, expected",
    [(-1, False), (0, False), (1, True)],
    ids=["minus-1ms", "at-limit", "plus-1ms"],
)
def test_is_old_no_usable_next_run_uses_the_age_limit(
    next_run, past_limit_ms, expected
):
    run_time = _iso(-600 * MIN - past_limit_ms)

    shown = _load(_status(run_time=run_time, next_run=next_run))

    assert shown["old"] is expected


@pytest.mark.parametrize(
    "run_time, expected",
    [
        (_iso(-6 * MIN), False),
        (_iso(5 * MIN), False),
        (_iso(5 * MIN + 1), False),
    ],
    ids=["past", "future-at-tolerance", "future-over-tolerance"],
)
def test_is_old_recent_or_future_run_with_no_next_run_is_not_old(run_time, expected):
    assert _load(_status(run_time=run_time))["old"] is expected


@pytest.mark.parametrize(
    "run_time, old",
    [(_iso(5 * MIN), True), (_iso(5 * MIN + 1), False)],
    ids=["at-tolerance", "over-tolerance"],
)
def test_is_old_future_run_time_over_the_tolerance_is_never_old(run_time, old):
    shown = _load(_status(run_time=run_time, next_run=_iso(-10 * HOUR)))

    assert shown["old"] is old


# NOW is 2026-06-10 12:00 UTC. Each pair is one instant, written with two offsets.
@pytest.mark.parametrize(
    "run_time",
    ["2026-06-10T09:00:00Z", "2026-06-10T01:00:00-08:00"],
    ids=["run-Z", "run-minus-8"],
)
@pytest.mark.parametrize(
    "next_run, old",
    [
        ("2026-06-10T10:59:00Z", True),
        ("2026-06-10T02:59:00-08:00", True),
        ("2026-06-10T11:01:00Z", False),
        ("2026-06-10T03:01:00-08:00", False),
    ],
    ids=["due-Z", "due-minus-8", "not-due-Z", "not-due-minus-8"],
)
def test_is_old_same_instant_with_other_offset_gives_same_result(
    run_time, next_run, old
):
    shown = _load(_status(run_time=run_time, next_run=next_run))

    assert shown == {"message": "", "visible": True, "age": "3 h 0 min ago", "old": old}


FRESH = _status(run_time=_iso(-12 * MIN), next_run=_iso(30 * MIN))
LOADED = f"await page.respond(0, {json.dumps(FRESH)});"

FAILURES = {
    "rejected": "await page.reject({i});",
    "http-500": "await page.http({i}, 500);",
    "http-503": "await page.http({i}, 503);",
    "bad-json": "await page.badJson({i});",
}


def test_interval_tick_with_no_response_updates_the_age():
    out = _run(
        LOADED
        + """
        const before = page.shown().age;
        page.advance(60000);
        page.tick();
        return [before, page.shown().age];
        """
    )

    assert out == ["12 min ago", "13 min ago"]


def test_interval_tick_past_the_grace_time_shows_old():
    out = _run(
        LOADED
        + """
        const before = page.shown().old;
        page.advance(91 * 60000);
        page.tick();
        return [before, page.shown().old];
        """
    )

    assert out == [False, True]


def test_load_status_polls_each_minute_without_the_cache():
    out = _run(
        """
        page.tick();
        page.tick();
        return {
          periods: page.timers.map((t) => t.ms),
          options: page.requests.map((r) => r.options),
        };
        """
    )

    assert out == {"periods": [60000], "options": [{"cache": "no-store"}] * 3}


def test_load_status_new_run_clears_old():
    old = _status(run_time=_iso(-12 * HOUR), next_run=_iso(-2 * HOUR))
    new = _status(run_time=_iso(-2 * MIN), next_run=_iso(30 * MIN))
    out = _run(
        f"""
        await page.respond(0, {json.dumps(old)});
        const before = page.shown();
        page.tick();
        await page.respond(1, {json.dumps(new)});
        return [before, page.shown()];
        """
    )

    assert out == [
        {"message": "", "visible": True, "age": "12 h 0 min ago", "old": True},
        {"message": "", "visible": True, "age": "2 min ago", "old": False},
    ]


@pytest.mark.parametrize("failure", FAILURES.values(), ids=FAILURES.keys())
def test_load_status_failure_after_data_keeps_the_data_and_warns(failure):
    out = _run(
        LOADED
        + "page.advance(60000); page.tick();"
        + failure.format(i=1)
        + """
        const after = page.shown();
        const warned = page.warnings.length;
        page.advance(60000);
        page.tick();
        return { after, warned, later: page.shown() };
        """
    )

    assert out == {
        "after": {"message": "", "visible": True, "age": "13 min ago", "old": False},
        "warned": 1,
        "later": {"message": "", "visible": True, "age": "14 min ago", "old": False},
    }


@pytest.mark.parametrize("failure", FAILURES.values(), ids=FAILURES.keys())
def test_load_status_failure_on_first_load_shows_no_run_data_and_warns(failure):
    out = _run(
        failure.format(i=0)
        + "return { ...page.shown(), warned: page.warnings.length };"
    )

    assert out == {
        "message": "No run data",
        "visible": False,
        "age": "",
        "old": False,
        "warned": 1,
    }


def test_load_status_404_after_data_shows_no_run_data():
    out = _run(
        LOADED
        + """
        const before = page.shown().visible;
        page.tick();
        await page.http(1, 404);
        const after = page.shown();
        page.tick();
        return { before, message: after.message, visible: after.visible,
                 later: page.shown() };
        """
    )

    assert out == {
        "before": True,
        "message": "No run data",
        "visible": False,
        "later": {"message": "No run data", "visible": False, "age": "", "old": False},
    }


@pytest.mark.parametrize(
    "data",
    [None, {}, {"features": "none"}, {"run_time": _iso(0)}],
    ids=["null", "empty-object", "features-string", "no-features"],
)
def test_load_status_no_features_array_shows_no_run_data_and_warns(data):
    out = _run(
        LOADED
        + f"""
        page.tick();
        await page.respond(1, {json.dumps(data)});
        const after = page.shown();
        page.tick();
        return {{ message: after.message, visible: after.visible,
                  age: page.shown().age, warned: page.warnings.length }};
        """
    )

    assert out == {"message": "No run data", "visible": False, "age": "", "warned": 1}


def test_load_status_render_error_shows_status_data_not_valid_and_logs_an_error():
    # String() throws on an object whose toString and valueOf are not functions.
    bad = {**FRESH, "features": [{"name": {"toString": 1, "valueOf": 1}}]}
    out = _run(
        LOADED
        + f"""
        page.tick();
        await page.respond(1, {json.dumps(bad)});
        const after = page.shown();
        page.tick();
        return {{ message: after.message, visible: after.visible,
                  age: page.shown().age, errors: page.errors,
                  warnings: page.warnings }};
        """
    )

    assert out["message"] == "Status data not valid"
    assert out["visible"] is False
    assert out["age"] == ""
    assert len(out["errors"]) == 1
    assert out["errors"][0].startswith("status.json: render failed TypeError")
    # A warning here would show that the error went to the fetch catch.
    assert out["warnings"] == []


@pytest.mark.parametrize(
    "failure",
    [*FAILURES.values(), "await page.http({i}, 404);"],
    ids=[*FAILURES.keys(), "http-404"],
)
def test_load_status_polling_continues_after_a_failure(failure):
    out = _run(
        failure.format(i=0)
        + f"""
        page.tick();
        const count = page.requests.length;
        await page.respond(1, {json.dumps(FRESH)});
        return {{ count, shown: page.shown() }};
        """
    )

    assert out == {
        "count": 2,
        "shown": {"message": "", "visible": True, "age": "12 min ago", "old": False},
    }


def test_load_status_polling_continues_after_a_fetch_that_never_settles():
    out = _run(
        f"""
        const first = page.shown().message;
        page.tick();
        page.tick();
        const count = page.requests.length;
        await page.respond(2, {json.dumps(FRESH)});
        return {{ first, count, shown: page.shown() }};
        """
    )

    assert out == {
        "first": "Loading...",
        "count": 3,
        "shown": {"message": "", "visible": True, "age": "12 min ago", "old": False},
    }


def test_age_grows_while_a_fetch_never_settles():
    out = _run(
        LOADED
        + """
        page.advance(60000);
        page.tick();
        page.advance(60000);
        page.tick();
        return page.shown().age;
        """
    )

    assert out == "14 min ago"


@pytest.mark.parametrize(
    "late",
    [
        f"await page.respond(0, {json.dumps(_status(run_time=_iso(-5 * HOUR)))});",
        "await page.respond(0, null);",
        "await page.http(0, 404);",
        "await page.http(0, 500);",
        "await page.reject(0);",
        "await page.badJson(0);",
    ],
    ids=["older-data", "no-features", "http-404", "http-500", "rejected", "bad-json"],
)
def test_load_status_older_response_after_a_newer_one_does_not_replace_it(late):
    out = _run(
        f"""
        page.tick();
        await page.respond(1, {json.dumps(FRESH)});
        {late}
        return page.shown();
        """
    )

    assert out == {"message": "", "visible": True, "age": "12 min ago", "old": False}


def test_load_status_older_data_after_a_newer_404_does_not_replace_it():
    out = _run(
        f"""
        page.tick();
        await page.http(1, 404);
        await page.respond(0, {json.dumps(FRESH)});
        return page.shown();
        """
    )

    assert out == {"message": "No run data", "visible": False, "age": "", "old": False}


def test_load_status_a_second_render_replaces_the_rows_and_the_warnings():
    first = {"features": [{"name": "menu"}], "warnings": ["menu is late"]}
    second = {"features": [{"name": "digest"}], "warnings": []}

    before, after = _run(
        f"await page.respond(0, {json.dumps(first)});"
        "const before = page.lists();"
        "page.tick();"
        f"await page.respond(1, {json.dumps(second)});"
        "return [before, page.lists()];"
    )

    assert before == {
        "features": ["menu"],
        "runWarnings": ["menu is late"],
        "noWarnings": False,
    }
    assert after == {"features": ["digest"], "runWarnings": [], "noWarnings": True}
