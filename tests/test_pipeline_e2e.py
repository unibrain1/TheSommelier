"""Run the real shell pipeline against a fake `curl`. No network, no `claude`.

Each test copies the shell scripts and `scripts/` into `tmp_path/app`, so the
real `data/` and `site/` folders stay as they are. The fake `curl` reads its
config on stdin, copies a fixture file, and logs each URL and its argv. A local HTTP server stands in for
Healthchecks.io and for the community notes feed (that script uses urllib,
not curl).
"""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import pytest
from pairing import suggest_pairings

from tests.helpers import (
    ALL_FIELDS,
    BOTTLES_HEADER,
    CONSUMED_HEADER,
    FOODTAGS_HEADER,
    NOTES_HEADER,
    bottle_row,
    build_community_rss,
    build_header_only_tsv,
    build_ics,
    build_inventory_tsv,
    ha_rest_sensors,
    inventory_rows,
    write_tsv,
)
from tests.test_suggest_pairings import _inventory_wine, _monday_str, _plan_week

REPO = Path(__file__).resolve().parent.parent
SHELL_SCRIPTS = (
    "pipeline.sh",
    "fetch.sh",
    "fetch_docker.sh",
    "send_digest.sh",
    "sync.sh",
)
KEY_CANARY = "canary-key-7f3a9c1e5b"
FAKE_USER = "fake-user"
FAKE_PASSWORD = "fake-password-canary"
# 6 rows x 14 = 84 bottles of 5 wines: enough for 52 weekly slots.
BOTTLE_COPIES = 14
BOTTLES = 6 * BOTTLE_COPIES
ICS_URL = "https://calendar.example.test/private/menu.ics"
# Fixed past dates, so the asserted values do not change with the day of the run.
INSIGHTS_BOTTLES = [
    bottle_row("1/10/2024"),
    bottle_row("5/5/2024"),
    bottle_row("6/1/2024", "7/1/2024", short_type="Drank"),
]

# Reads the config on stdin (`-K -`) like real curl, logs its argv and the
# URL it would send, and copies the fixture. The URL is `url?data&data...` in
# config order, with each data-urlencode value encoded as curl 8 does it
# (space as `+`, lowercase hex). With no --connect-timeout or --max-time it
# exits 28, the curl timeout code, so each run also checks the timeouts. A
# missing fixture is an HTTP error for `curl -f`: exit 22. Without globoff,
# real curl reads [] and {} as a glob and fails a URL with them: exit 3.
# A `<fixture>.partial` file is a download that stops: exit 18 after the copy.
# A `<fixture>.nofile` file is a reply that curl saves no file for: exit 0.
FAKE_CURL = r"""#!/usr/bin/env python3
import os, re, shutil, sys

UNRESERVED = re.compile(r"[A-Za-z0-9._~-]")


def encode(text):
    out = []
    for byte in text.encode("utf-8"):
        char = chr(byte)
        if UNRESERVED.fullmatch(char):
            out.append(char)
        elif char == " ":
            out.append("+")
        else:
            out.append("%%%02x" % byte)
    return "".join(out)


def config_value(raw):
    if not raw.startswith('"'):
        return raw.split()[0] if raw.split() else ""
    escapes = {"t": "\t", "n": "\n", "r": "\r", "v": "\v"}
    out, i = [], 1
    while i < len(raw) and raw[i] != '"':
        if raw[i] == "\\" and i + 1 < len(raw):
            i += 1
            out.append(escapes.get(raw[i], raw[i]))
        else:
            out.append(raw[i])
        i += 1
    return "".join(out)


args = sys.argv[1:]
with open(os.environ["FAKE_CURL_ARGV_LOG"], "a") as log:
    log.write(" ".join(args) + "\n")

out, url, get, globoff, timeouts, data = "", "", False, False, set(), []
lines = []
i = 0
while i < len(args):
    arg = args[i]
    if arg == "-o":
        out, i = args[i + 1], i + 2
        continue
    if arg == "-K":
        if args[i + 1] != "-":
            sys.exit(2)
        # curl ends a config line only at \n. splitlines() also splits at
        # U+2028 and other characters that real curl keeps in the value.
        lines = sys.stdin.read().split("\n")
        i += 2
        continue
    if arg in ("--connect-timeout", "--max-time"):
        timeouts.add(arg)
        i += 2
        continue
    if not arg.startswith("-"):
        url = arg
    i += 1

for line in lines:
    line = line.strip()
    if not line or line.startswith("#"):
        continue
    match = re.match(r"(?:--)?([A-Za-z-]+)\s*[=:]?\s*(.*)$", line)
    if match is None:
        sys.exit(2)
    key, value = match.group(1), config_value(match.group(2))
    if key == "url":
        url = value
    elif key == "get":
        get = True
    elif key == "globoff":
        globoff = True
    elif key == "data":
        data.append(value)
    elif key == "data-urlencode":
        name, sep, content = value.partition("=")
        if not sep:
            sys.exit(2)
        data.append(name + "=" + encode(content))
    else:
        sys.exit(2)

if data:
    if not get:
        sys.exit(2)
    url = url + "?" + "&".join(data)
with open(os.environ["FAKE_CURL_LOG"], "a") as log:
    log.write(url + "\n")

if timeouts != {"--connect-timeout", "--max-time"}:
    sys.exit(28)
if not globoff and re.search(r"[\[\]{}]", url):
    sys.exit(3)
name = "menu.ics"
for table, fixture in (("Inventory", "inventory.tsv"), ("Notes", "notes.tsv"),
                       ("FoodTags", "foodtags.tsv"), ("Consumed", "consumed.tsv"),
                       ("Bottles", "bottles.tsv")):
    if "Table=" + table in url:
        name = fixture
source = os.path.join(os.environ["FAKE_CURL_FIXTURES"], name)
if os.path.isfile(source + ".nofile"):
    sys.exit(0)
if os.path.isfile(source + ".partial"):
    shutil.copy(source + ".partial", out)
    sys.exit(18)
if not os.path.isfile(source):
    sys.exit(22)
shutil.copy(source, out)
"""


class LocalServer:
    """Records each POST (Healthchecks.io stand-in). Serves a feed on GET /rss."""

    def __init__(self, rss: str) -> None:
        self.posts: list[tuple[str, str]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length).decode("utf-8", errors="replace")
                outer.posts.append((self.path, body))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"OK")

            def do_GET(self) -> None:
                if self.path != "/rss":
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/rss+xml")
                self.end_headers()
                self.wfile.write(rss.encode("utf-8"))

            def log_message(self, *args: object) -> None:
                pass

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base_url = f"http://127.0.0.1:{self._httpd.server_address[1]}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()

    @property
    def paths(self) -> list[str]:
        return [p for p, _ in self.posts]


@dataclass
class Harness:
    root: Path
    app: Path
    fixtures: Path
    curl_log: Path
    curl_argv_log: Path
    path: str
    server: LocalServer
    env: dict[str, str] = field(default_factory=dict)

    def curl_urls(self) -> list[str]:
        if not self.curl_log.exists():
            return []
        return self.curl_log.read_text().splitlines()

    def curl_argvs(self) -> list[str]:
        if not self.curl_argv_log.exists():
            return []
        return self.curl_argv_log.read_text().splitlines()

    def run(
        self,
        script: str,
        args: tuple[str, ...] = (),
        extra: dict[str, str] | None = None,
        drop: tuple[str, ...] = (),
    ) -> subprocess.CompletedProcess:
        env = {**self.env, **(extra or {})}
        for name in drop:
            env.pop(name, None)
        return subprocess.run(
            ["bash", script, *args],
            cwd=self.app,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )


def _snapshot(folder: Path) -> dict[str, int] | None:
    """Return {relative path: mtime in ns} for a folder, or None if it is absent."""
    if not folder.exists():
        return None
    return {str(p.relative_to(folder)): p.stat().st_mtime_ns for p in folder.rglob("*")}


@pytest.fixture(autouse=True)
def repo_data_and_site_unchanged():
    """A pipeline run in the copy must not touch the real data/ and site/."""
    before = {name: _snapshot(REPO / name) for name in ("data", "site")}
    yield
    after = {name: _snapshot(REPO / name) for name in ("data", "site")}
    assert after == before


@pytest.fixture
def server():
    srv = LocalServer(build_community_rss())
    srv.start()
    yield srv
    srv.stop()


@pytest.fixture
def harness(tmp_path, server) -> Harness:
    jq = shutil.which("jq")
    if jq is None:
        pytest.skip("jq is not installed")

    app = tmp_path / "app"
    app.mkdir()
    for name in SHELL_SCRIPTS:
        shutil.copy2(REPO / name, app / name)
    shutil.copytree(
        REPO / "scripts",
        app / "scripts",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    # The samples, not the personal config files of the owner.
    (app / "config").mkdir()
    for name in ("holidays.yaml", "evolution_tracks.yaml"):
        shutil.copy2(REPO / "config" / f"{name}.sample", app / "config" / name)

    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    build_inventory_tsv(fixtures / "inventory.tsv", copies=BOTTLE_COPIES)
    build_header_only_tsv(fixtures / "notes.tsv", NOTES_HEADER)
    build_header_only_tsv(fixtures / "foodtags.tsv", FOODTAGS_HEADER)
    build_header_only_tsv(fixtures / "consumed.tsv", CONSUMED_HEADER)
    (fixtures / "menu.ics").write_text(build_ics(), encoding="utf-8")
    write_tsv(fixtures / "bottles.tsv", BOTTLES_HEADER, INSIGHTS_BOTTLES)

    fake_bin = tmp_path / "fakebin"
    fake_bin.mkdir()
    curl = fake_bin / "curl"
    curl.write_text(FAKE_CURL)
    curl.chmod(0o755)
    # A link to `jq` only. Its own folder can also hold `claude`.
    (fake_bin / "jq").symlink_to(jq)

    venv_bin = Path(sys.executable).parent
    if not (venv_bin / "python3").exists():
        pytest.skip(f"no python3 next to {sys.executable}")
    path = os.pathsep.join([str(fake_bin), str(venv_bin), "/usr/bin", "/bin"])
    if shutil.which("claude", path=path) is not None:
        pytest.skip("a claude CLI is on the test PATH, the tests need none")

    curl_log = tmp_path / "curl.log"
    curl_argv_log = tmp_path / "curl_argv.log"
    env = {
        "PATH": path,
        "HOME": str(tmp_path / "home"),
        "PYTHONDONTWRITEBYTECODE": "1",
        "TZ": os.environ["TZ"],
        "FAKE_CURL_LOG": str(curl_log),
        "FAKE_CURL_ARGV_LOG": str(curl_argv_log),
        "FAKE_CURL_FIXTURES": str(fixtures),
        "USERNAME": FAKE_USER,
        "PASSWORD": FAKE_PASSWORD,
        "GOOGLE_CALENDAR_ICS_URL": ICS_URL,
        "DATA_DIR": str(tmp_path / "run" / "data"),
        "SITE_DIR": str(tmp_path / "run" / "data" / "site"),
        "CONFIG_DIR": str(app / "config"),
    }
    return Harness(tmp_path, app, fixtures, curl_log, curl_argv_log, path, server, env)


def _output(result: subprocess.CompletedProcess) -> str:
    return f"--- stdout ---\n{result.stdout}\n--- stderr ---\n{result.stderr}"


def _enable_healthcheck(h: Harness) -> dict[str, str]:
    return {
        "HEALTHCHECK_URL": f"{h.server.base_url}/{KEY_CANARY}/the-sommelier",
    }


def _assert_site_files(site: Path) -> None:
    for name in (
        "plan.json",
        "pairing_suggestions.json",
        "report.json",
    ):
        assert (site / name).is_file(), f"{name} is missing in {site}"


def test_fixtures_parse_as_expected(harness):
    """Guard the fixtures: the later tests depend on two meals and six bottles."""
    result = subprocess.run(
        [
            sys.executable,
            "scripts/parse_menu.py",
            str(harness.fixtures / "menu.ics"),
        ],
        cwd=harness.app,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, _output(result)
    meals = json.loads(result.stdout)
    assert [m["meal"] for m in meals] == [
        "Grilled Steak with Roasted Potatoes",
        "Lemon Chicken Piccata",
    ]


def test_pipeline_runs_with_tmp_data_and_site_dirs(harness):
    data = Path(harness.env["DATA_DIR"])
    site = Path(harness.env["SITE_DIR"])
    assert not data.exists() and not site.exists()

    result = harness.run("fetch_docker.sh")

    assert result.returncode == 0, _output(result)
    # The fake ran: one call for each of the six fetches.
    urls = harness.curl_urls()
    assert len(urls) == 6, urls
    plan = json.loads((site / "plan.json").read_text())
    assert len(plan["allWeeks"]) == 52
    _assert_site_files(site)
    assert (data / "inventory.json").is_file()
    report = json.loads((site / "report.json").read_text())
    assert report["summary"]["inventory_total_bottles"] == BOTTLES
    assert "Skipping note generation" in result.stdout
    assert "Skipping menu enrichment" in result.stdout
    assert "Pairing summary:" in result.stdout
    # The app copy keeps no run output.
    assert not (harness.app / "data").exists()
    assert not (harness.app / "site").exists()


def test_pipeline_site_dir_outside_data_dir(harness, tmp_path):
    data = Path(harness.env["DATA_DIR"])
    site = tmp_path / "elsewhere" / "public" / "site"

    result = harness.run(
        "fetch_docker.sh", extra={"SITE_DIR": str(site), "HA_ENABLED": "true"}
    )

    assert result.returncode == 0, _output(result)
    _assert_site_files(site)
    assert not (data / "site").exists()
    assert (data / "inventory.json").is_file()
    # The run output stays out of the data folder: it holds only staged files.
    for name in ("thisweek.json", "today.json"):
        assert (site / name).is_file()
        assert not (data / name).exists()
    assert not (site / "inventory.json").exists()


@pytest.mark.parametrize("missing", ["USERNAME", "PASSWORD"])
def test_pipeline_missing_required_exits_nonzero(harness, missing):
    result = harness.run("fetch_docker.sh", drop=(missing,))

    assert result.returncode != 0, _output(result)
    assert missing in result.stderr, _output(result)
    # The settings check stops the run before any fetch.
    assert harness.curl_urls() == []
    assert not Path(harness.env["DATA_DIR"]).exists()


def test_failed_run_leaves_published_plan_unchanged(harness):
    # container_health.py reads the mtime of plan.json as the time of the last
    # complete run. A run that fails before the publish must not touch it.
    plan = Path(harness.env["SITE_DIR"]) / "plan.json"
    first = harness.run("fetch_docker.sh")
    assert first.returncode == 0, _output(first)
    before = plan.stat().st_mtime_ns
    (harness.app / "scripts" / "pairing.py").write_text("raise SystemExit(1)\n")

    second = harness.run("fetch_docker.sh")

    assert second.returncode != 0, _output(second)
    assert "ERROR: Pairing failed" in second.stderr
    assert "ERROR: Pairing failed" not in second.stdout
    assert plan.stat().st_mtime_ns == before


def test_pipeline_failure_sends_fail_ping(harness):
    (harness.fixtures / "inventory.tsv").unlink()

    result = harness.run("fetch_docker.sh", extra=_enable_healthcheck(harness))

    assert result.returncode != 0, _output(result)
    # The fake ran, and it failed the inventory fetch.
    assert any("Table=Inventory" in u for u in harness.curl_urls())
    assert harness.server.paths == [f"/{KEY_CANARY}/the-sommelier/fail"]
    body = harness.server.posts[0][1]
    assert "Pipeline failed at step: fetch." in body
    assert KEY_CANARY not in body
    assert FAKE_PASSWORD not in body
    assert KEY_CANARY not in result.stdout
    assert KEY_CANARY not in result.stderr


def test_pipeline_settings_failure_sends_fail_ping(harness):
    """A run that stops at the settings check still sends the fail ping."""
    result = harness.run(
        "fetch_docker.sh", extra=_enable_healthcheck(harness), drop=("PASSWORD",)
    )

    assert result.returncode != 0, _output(result)
    assert harness.server.paths == [f"/{KEY_CANARY}/the-sommelier/fail"]
    assert "Pipeline failed at step: settings." in harness.server.posts[0][1]
    # No fetch ran.
    assert harness.curl_urls() == []
    assert KEY_CANARY not in result.stdout
    assert KEY_CANARY not in result.stderr


def test_pipeline_success_sends_ping(harness):
    result = harness.run("fetch_docker.sh", extra=_enable_healthcheck(harness))

    assert result.returncode == 0, _output(result)
    assert harness.curl_urls()
    assert harness.server.paths == [f"/{KEY_CANARY}/the-sommelier"]
    assert "healthcheck: on" in result.stdout
    body = harness.server.posts[0][1]
    assert f"Bottles: {BOTTLES}" in body
    assert "Weeks planned: 52" in body
    # The local server is http, so the settings check warns once.
    assert (
        "Warnings: 1\n- WARNING: HEALTHCHECK_URL uses http. The value holds a secret. "
        "Use https.\nTime: "
    ) in body
    assert KEY_CANARY not in result.stdout
    assert KEY_CANARY not in result.stderr


def test_degraded_run_success_ping_counts_and_lists_warnings(harness):
    """A settings warning (incomplete digest) and a failed note step both count."""
    path = _stub_claude(harness.root) + os.pathsep + harness.path

    result = harness.run(
        "fetch_docker.sh",
        extra={
            **_enable_healthcheck(harness),
            "PATH": path,
            "CLAUDE_CODE_OAUTH_TOKEN": "key-canary-9d2c",
            # Only one SMTP setting puts the digest in the incomplete state.
            "SMTP_USERNAME": "sender@example.test",
        },
    )

    assert result.returncode == 0, _output(result)
    assert harness.server.paths == [f"/{KEY_CANARY}/the-sommelier"]
    body = harness.server.posts[0][1]
    lines = body.splitlines()
    count = next(int(s.split(": ")[1]) for s in lines if s.startswith("Warnings: "))
    listed = [s for s in lines if s.startswith("- WARNING: ")]
    assert count == len(listed)
    assert count >= 2
    assert any(s.startswith("- WARNING: digest is off.") for s in listed), body
    assert "- WARNING: Note generation failed — new weeks have no note" in lines
    assert "Pipeline completed successfully." in body
    claude = _status_feature(_status(harness), "claude")
    assert claude["result"] == "warning"
    assert (
        "WARNING: Note generation failed — new weeks have no note" in claude["warnings"]
    )
    for secret in (KEY_CANARY, "key-canary-9d2c", FAKE_PASSWORD):
        assert secret not in body


def test_pipeline_ignores_the_old_healthcheck_variables(harness):
    old = {
        "HEALTHCHECK_PING_KEY": KEY_CANARY,
        "HEALTHCHECK_SLUG": "the-sommelier",
        "HEALTHCHECK_BASE_URL": harness.server.base_url,
        "HEALTHCHECK_ENABLED": "true",
    }
    result = harness.run("fetch_docker.sh", extra=old)

    assert result.returncode == 0, _output(result)
    assert harness.server.paths == []
    assert "healthcheck: off (not configured)" in result.stdout
    assert "HEALTHCHECK_" not in result.stdout + result.stderr


def test_pipeline_community_notes_off_and_on(harness):
    data = Path(harness.env["DATA_DIR"])

    off = harness.run("fetch_docker.sh")
    assert off.returncode == 0, _output(off)
    assert "community notes feature is off" in off.stdout
    assert not (data / "community_notes.json").exists()

    # The removed flag has no effect: the URL alone turns the fetch on.
    on = harness.run(
        "fetch_docker.sh",
        extra={
            "CT_COMMUNITY_NOTES_RSS": f"{harness.server.base_url}/rss",
            "COMMUNITY_NOTES_ENABLED": "false",
        },
    )
    assert on.returncode == 0, _output(on)
    assert "Fetching community tasting notes" in on.stdout
    assert "COMMUNITY_NOTES_ENABLED is set. The flag was removed." in _output(on)
    cache = json.loads((data / "community_notes.json").read_text())
    assert list(cache) == ["200001"]
    assert cache["200001"][0]["score"] == 93


COMMUNITY_FAILED = (
    "- WARNING: Community notes fetch failed — continuing without community notes"
)
COMMUNITY_INCOMPLETE = "- WARNING: Community notes incomplete — some feed items skipped"


def _community_ping(harness, feed: str | None = None):
    """Run the pipeline with a community feed. Return the result and the ping warnings.

    feed is the body to serve at /rss. None uses the feed of the harness server.
    """
    server = harness.server if feed is None else LocalServer(feed)
    if feed is not None:
        server.start()
    try:
        result = harness.run(
            "fetch_docker.sh",
            extra={
                **_enable_healthcheck(harness),
                "CT_COMMUNITY_NOTES_RSS": f"{server.base_url}/rss",
            },
        )
    finally:
        if feed is not None:
            server.stop()
    assert result.returncode == 0, _output(result)
    count, listed = _warning_lines(harness.server.posts[-1][1])
    assert count == len(listed)
    return result, listed


def test_clean_community_feed_adds_no_warning_to_the_success_ping(harness):
    # Without this test, a mapping that warns on exit 0 passes the suite.
    _, listed = _community_ping(harness)

    assert not [line for line in listed if "Community notes" in line]
    assert _status_feature(_status(harness), "community_notes") == {
        "name": "community_notes",
        "state": "on",
        "reason": "",
        "result": "ok",
        "warnings": [],
    }


def test_community_feed_that_is_html_is_listed_in_the_success_ping(harness):
    # A CK token that stops working gives an HTML login page, not RSS.
    result, listed = _community_ping(
        harness, "<!DOCTYPE html><html><body>Please log in&nbsp;<br></body></html>"
    )

    assert "ERROR: RSS body is not an RSS feed" in result.stderr
    assert "Please log in" not in _output(result)
    assert COMMUNITY_FAILED in listed
    assert not (Path(harness.env["DATA_DIR"]) / "community_notes.json").exists()


def test_community_feed_with_a_skipped_item_is_listed_in_the_success_ping(harness):
    no_inote = (
        "<item><title>x</title>"
        "<link>https://www.cellartracker.com/notes.asp?iWine=999</link></item>"
    )
    feed = build_community_rss().replace("</channel>", no_inote + "</channel>")

    result, listed = _community_ping(harness, feed)

    assert "WARNING: 1 RSS items skipped" in result.stderr
    assert COMMUNITY_INCOMPLETE in listed
    community = _status_feature(_status(harness), "community_notes")
    assert community["result"] == "warning"
    assert community["warnings"] == [COMMUNITY_INCOMPLETE.removeprefix("- ")]
    cache = json.loads(
        (Path(harness.env["DATA_DIR"]) / "community_notes.json").read_text()
    )
    assert list(cache) == ["200001"]


COMMUNITY_CORRUPT = (
    "- WARNING: Community notes cache is corrupt — "
    "repair or delete community_notes.json"
)


@pytest.mark.parametrize(
    "corrupt",
    [b'{"200001": [{"iNote": "1"', b'{"200001": ["x"]}'],
    ids=["not-json", "bad-shape"],
)
def test_corrupt_community_cache_is_kept_and_listed_in_the_success_ping(
    harness, corrupt
):
    data = Path(harness.env["DATA_DIR"])
    data.mkdir(parents=True)
    cache = data / "community_notes.json"
    cache.write_bytes(corrupt)

    result, listed = _community_ping(harness)

    assert "not overwritten" in result.stderr
    assert cache.read_bytes() == corrupt
    assert COMMUNITY_CORRUPT in listed
    assert COMMUNITY_FAILED not in listed
    # The plan step reads the same file and goes on without community notes.
    assert "Traceback" not in result.stderr
    assert (Path(harness.env["SITE_DIR"]) / "plan.json").is_file()
    community = _status_feature(_status(harness), "community_notes")
    assert community["result"] == "warning"
    assert community["warnings"] == [COMMUNITY_CORRUPT.removeprefix("- ")]


@pytest.mark.parametrize(
    ("cache_bytes", "warned"),
    [(b'{"200001": ["x"]}', True), (b"{}", False)],
    ids=["bad-shape", "good"],
)
def test_corrupt_community_cache_warns_with_the_feature_off(
    harness, cache_bytes, warned
):
    data = Path(harness.env["DATA_DIR"])
    data.mkdir(parents=True)
    cache = data / "community_notes.json"
    cache.write_bytes(cache_bytes)

    result = harness.run("fetch_docker.sh", extra=_enable_healthcheck(harness))

    assert result.returncode == 0, _output(result)
    assert cache.read_bytes() == cache_bytes
    body = harness.server.posts[-1][1]
    assert (COMMUNITY_CORRUPT in body) is warned
    status = _status(harness)
    text = COMMUNITY_CORRUPT.removeprefix("- ")
    assert (text in status["warnings"]) is warned
    assert _status_feature(status, "community_notes")["result"] == "off"


@pytest.mark.parametrize(
    ("make_cache_fail", "text"),
    [
        (
            lambda h, cache: cache.mkdir(),
            "Community notes cache could not be read — "
            "check the file permissions and the data mount",
        ),
        (
            # A crash of the check exits 1, which is not a mount problem.
            lambda h, cache: (
                h.app / "scripts" / "fetch_community_notes.py"
            ).write_text(
                "def load_cache(path):\n    return {}\n"
                "if __name__ == '__main__':\n    raise TypeError('boom')\n"
            ),
            "Community notes cache check failed — check the container logs",
        ),
    ],
    ids=["cannot-be-read", "crash"],
)
def test_failed_community_cache_check_warns_with_the_feature_off(
    harness, make_cache_fail, text
):
    data = Path(harness.env["DATA_DIR"])
    data.mkdir(parents=True)
    make_cache_fail(harness, data / "community_notes.json")

    result = harness.run("fetch_docker.sh", extra=_enable_healthcheck(harness))

    assert result.returncode == 0, _output(result)
    body = harness.server.posts[-1][1]
    assert f"- WARNING: {text}" in body
    assert COMMUNITY_CORRUPT not in body
    assert f"WARNING: {text}" in _status(harness)["warnings"]


def test_fetch_sh_runs_locally(harness):
    (harness.app / ".env").write_text(
        f"USERNAME='{FAKE_USER}'\n"
        f"PASSWORD='{FAKE_PASSWORD}'\n"
        f"GOOGLE_CALENDAR_ICS_URL='{ICS_URL}'\n"
    )

    result = harness.run(
        "fetch.sh",
        drop=(
            "USERNAME",
            "PASSWORD",
            "GOOGLE_CALENDAR_ICS_URL",
            "DATA_DIR",
            "SITE_DIR",
        ),
    )

    assert result.returncode == 0, _output(result)
    assert any(f"User={FAKE_USER}&" in u for u in harness.curl_urls())
    assert (harness.app / "data" / "inventory.json").is_file()
    _assert_site_files(harness.app / "site")
    assert "inventory_total_bottles" in result.stdout


def test_fetch_sh_reads_the_config_folder_of_the_repo(harness):
    # A field that is not valid shows which folder fetch.sh gave to the plan step.
    (harness.app / "config" / "holidays.yaml").write_text("holidays: 1\n")
    (harness.app / ".env").write_text(
        f"USERNAME='{FAKE_USER}'\n"
        f"PASSWORD='{FAKE_PASSWORD}'\n"
        f"GOOGLE_CALENDAR_ICS_URL='{ICS_URL}'\n"
    )

    result = harness.run(
        "fetch.sh",
        drop=(
            "USERNAME",
            "PASSWORD",
            "GOOGLE_CALENDAR_ICS_URL",
            "DATA_DIR",
            "SITE_DIR",
            "CONFIG_DIR",
        ),
    )

    assert result.returncode != 0, _output(result)
    output = _output(result)
    assert (
        f"{harness.app / 'config' / 'holidays.yaml'}: holidays: must be a list"
        in output
    )
    assert "Plan generation failed" in output


def test_run_without_config_files_uses_default_holidays(harness, tmp_path):
    empty = tmp_path / "empty-config"
    empty.mkdir()

    result = harness.run("fetch_docker.sh", extra={"CONFIG_DIR": str(empty)})

    assert result.returncode == 0, _output(result)
    assert "Note: no holidays.yaml" in result.stdout
    assert "Note: no evolution_tracks.yaml" in result.stdout
    site = Path(harness.env["SITE_DIR"])
    weeks = json.loads((site / "plan.json").read_text())["allWeeks"]
    defaults = {
        "Thanksgiving",
        "Christmas",
        "New Year's Eve",
        "Valentine's Day",
        "4th of July",
    }
    assert any(w["occasion"] in defaults for w in weeks)


def test_fetch_sh_does_not_override_env_with_dotenv(harness):
    (harness.app / ".env").write_text(
        "USERNAME='fromfile'\nPASSWORD='fromfile-pw'\nGOOGLE_CALENDAR_ICS_URL='https://file.example.test/x.ics'\n"
    )

    # fetch.sh skips .env only when both required values are in the env.
    result = harness.run(
        "fetch.sh",
        extra={
            "USERNAME": "fromenv",
            "PASSWORD": "fromenv-pw",
            "GOOGLE_CALENDAR_ICS_URL": "https://env.example.test/x.ics",
        },
    )

    assert result.returncode == 0, _output(result)
    urls = harness.curl_urls()
    assert urls
    assert any("User=fromenv&Password=fromenv-pw" in u for u in urls)
    assert "https://env.example.test/x.ics" in urls
    assert not any("fromfile" in u or "file.example.test" in u for u in urls)


@pytest.mark.parametrize("missing", ["USERNAME", "PASSWORD"])
def test_fetch_sh_reads_dotenv_when_one_required_value_is_missing(harness, missing):
    """One of two values in the shell does not skip .env: the file is sourced."""
    (harness.app / ".env").write_text(
        "USERNAME='fromfile'\nPASSWORD='fromfile-pw'\nGOOGLE_CALENDAR_ICS_URL='https://file.example.test/x.ics'\n"
    )

    result = harness.run(
        "fetch.sh",
        extra={
            "USERNAME": "fromenv",
            "PASSWORD": "fromenv-pw",
            "GOOGLE_CALENDAR_ICS_URL": "https://env.example.test/x.ics",
        },
        drop=(missing,),
    )

    assert result.returncode == 0, _output(result)
    urls = harness.curl_urls()
    assert urls
    # The script sources the file after the env, so the file value wins for
    # each name.
    assert any("User=fromfile&Password=fromfile-pw" in u for u in urls)
    assert "https://file.example.test/x.ics" in urls


def test_fetch_sh_with_only_username_in_env_reads_dotenv(harness):
    (harness.app / ".env").write_text(
        "USERNAME='fromfile'\nPASSWORD='fromfile-pw'\nGOOGLE_CALENDAR_ICS_URL='https://file.example.test/x.ics'\n"
    )

    result = harness.run(
        "fetch.sh",
        extra={"USERNAME": "fromenv"},
        drop=("PASSWORD",),
    )

    assert result.returncode == 0, _output(result)
    urls = harness.curl_urls()
    assert any("User=fromfile&Password=fromfile-pw" in u for u in urls)
    assert not any("fromenv" in u for u in urls)


def test_fetch_sh_with_username_and_password_in_env_does_not_read_dotenv(harness):
    # The calendar URL is only in .env. If fetch.sh read the file, the menu
    # would turn on and curl would fetch the calendar.
    (harness.app / ".env").write_text(
        f"USERNAME='fromfile'\nPASSWORD='fromfile-pw'\n"
        f"GOOGLE_CALENDAR_ICS_URL='{ICS_URL}'\n"
    )

    result = harness.run(
        "fetch.sh",
        extra={"USERNAME": "fromenv", "PASSWORD": "fromenv-pw"},
        drop=("GOOGLE_CALENDAR_ICS_URL", "DATA_DIR", "SITE_DIR"),
    )

    assert result.returncode == 0, _output(result)
    urls = harness.curl_urls()
    assert any("User=fromenv&Password=fromenv-pw" in u for u in urls)
    assert not any("fromfile" in u for u in urls)
    assert ICS_URL not in urls
    assert "menu: off (not configured)" in result.stdout
    assert "Pairing: menu feature is off" in result.stdout
    assert not (harness.app / "data" / "pairing_suggestions.json").exists()
    assert not (harness.app / "site" / "pairing_suggestions.json").exists()


def test_fetch_sh_with_menu_on_prints_pairing_summary(harness):
    result = harness.run("fetch.sh")

    assert result.returncode == 0, _output(result)
    assert "Pairing summary:" in result.stdout
    assert "Pairing: menu feature is off" not in result.stdout


def _write_digest(data: Path, html: str = "<html>digest</html>") -> None:
    """Write the digest files that send_digest.py --force sends."""
    (data / "digest.html").write_text(html, encoding="utf-8")
    (data / "digest.json").write_text(
        json.dumps({"date": "2000-01-01", "has_content": True, "wine": None}),
        encoding="utf-8",
    )


_SMTP_DOTENV = (
    "SMTP_USERNAME='sender@example.test'\n"
    "SMTP_PASSWORD='smtp-pw-canary'\n"
    "DIGEST_RECIPIENTS='a@example.test'\n"
)


def test_send_digest_sh_stale_digest_sends_fail_ping(harness):
    data = Path(harness.env["DATA_DIR"])
    data.mkdir(parents=True)
    _write_digest(data)
    (harness.app / ".env").write_text(_SMTP_DOTENV)

    result = harness.run("send_digest.sh", extra=_enable_healthcheck(harness))

    assert result.returncode == 3, _output(result)
    assert harness.server.paths == [f"/{KEY_CANARY}/the-sommelier/fail"]
    body = harness.server.posts[0][1]
    assert body == (
        "Digest not sent: digest.json is not for today. The last sync did not "
        "finish, or it did not make a new digest."
    )
    assert "smtp-pw-canary" not in body


def test_send_digest_sh_failed_send_sends_fail_ping(harness):
    """No digest.json is a failed send, not a stale digest."""
    (harness.app / ".env").write_text(_SMTP_DOTENV)

    result = harness.run("send_digest.sh", extra=_enable_healthcheck(harness))

    assert result.returncode == 1, _output(result)
    assert harness.server.paths == [f"/{KEY_CANARY}/the-sommelier/fail"]
    assert harness.server.posts[0][1] == (
        "Digest send failed. Check container logs for details."
    )


@pytest.mark.parametrize("args", [("--dry-run",), ("--force", "--dry-run")])
def test_send_digest_sh_manual_run_sends_no_ping(harness, args):
    (harness.app / ".env").write_text(_SMTP_DOTENV)

    result = harness.run(
        "send_digest.sh", args=args, extra=_enable_healthcheck(harness)
    )

    assert result.returncode == 1, _output(result)
    assert harness.server.posts == []


def _digest_not_sent_case(harness: Harness, case: str) -> None:
    """Set up one of the good states in which the scheduled digest sends nothing."""
    if case == "not_configured":
        return
    import send_digest

    data = Path(harness.env["DATA_DIR"])
    data.mkdir(parents=True)
    today = send_digest._today_local()
    has_content = case == "already_sent"
    (data / "digest.html").write_text("<html>digest</html>", encoding="utf-8")
    (data / "digest.json").write_text(
        json.dumps({"date": today, "has_content": has_content, "wine": None}),
        encoding="utf-8",
    )
    (harness.app / ".env").write_text(_SMTP_DOTENV)
    if case == "already_sent":
        (data / "digest_last_sent.txt").write_text(today, encoding="utf-8")


@pytest.mark.parametrize(
    ("case", "message"),
    [
        ("not_configured", "Digest email not configured"),
        ("nothing_to_send", "Nothing to send (no menu today)"),
        ("already_sent", "Digest already sent today"),
    ],
)
def test_send_digest_sh_good_scheduled_run_sends_no_ping(harness, case, message):
    """A scheduled run that exits 0 must not ping, whatever the reason."""
    _digest_not_sent_case(harness, case)

    result = harness.run("send_digest.sh", extra=_enable_healthcheck(harness))

    assert result.returncode == 0, _output(result)
    assert message in result.stdout, _output(result)
    assert harness.server.posts == []


def _enable_digest_check(h: Harness) -> dict[str, str]:
    return {
        **_enable_healthcheck(h),
        "HEALTHCHECK_DIGEST_URL": f"{h.server.base_url}/{KEY_CANARY}/digest",
    }


def _stub_send_digest(harness: Harness, rc: int, message: str = "") -> Path:
    """Replace send_digest.py in the copy with a stub that exits with rc.

    The stub writes message to the --ping-message-file path and logs that path,
    so a test can check the text that send_digest.sh pings and that the shell
    deletes the file. The unit tests cover the real script.
    """
    log = harness.root / "stub_args.txt"
    (harness.app / "scripts" / "send_digest.py").write_text(
        "import sys\n"
        "from pathlib import Path\n"
        f"Path({str(log)!r}).write_text(' '.join(sys.argv[1:]))\n"
        "if '--ping-message-file' in sys.argv:\n"
        "    path = sys.argv[sys.argv.index('--ping-message-file') + 1]\n"
        f"    Path(path).write_text({message!r})\n"
        f"sys.exit({rc})\n",
        encoding="utf-8",
    )
    return log


def test_send_digest_sh_partial_refusal_pings_the_count(harness):
    message = (
        "Digest sent, but the SMTP server refused 1 of 2 recipients. "
        "Check container logs for details.\n"
    )
    log = _stub_send_digest(harness, 4, message)

    result = harness.run("send_digest.sh", extra=_enable_healthcheck(harness))

    assert result.returncode == 4, _output(result)
    assert harness.server.paths == [f"/{KEY_CANARY}/the-sommelier/fail"]
    assert harness.server.posts[0][1] == message.strip()
    # The shell made the file with mktemp and deleted it at exit.
    args = log.read_text().split()
    assert args[0] == "--ping-message-file"
    assert not Path(args[1]).exists()


def test_send_digest_sh_partial_refusal_with_empty_file_pings_fixed_text(harness):
    _stub_send_digest(harness, 4)

    result = harness.run("send_digest.sh", extra=_enable_healthcheck(harness))

    assert result.returncode == 4, _output(result)
    assert harness.server.posts[0][1] == (
        "Digest sent, but the SMTP server refused some recipients. "
        "Check container logs for details."
    )


def test_send_digest_sh_sent_date_not_saved_pings_the_cause(harness):
    message = (
        "Digest sent, but the sent date was not saved. The next scheduled run "
        "can send it again. The SMTP server also refused 1 of 2 recipients. "
        "Check container logs for details.\n"
    )
    _stub_send_digest(harness, 5, message)

    result = harness.run("send_digest.sh", extra=_enable_healthcheck(harness))

    assert result.returncode == 5, _output(result)
    assert harness.server.paths == [f"/{KEY_CANARY}/the-sommelier/fail"]
    assert harness.server.posts[0][1] == message.strip()


def test_send_digest_sh_sent_date_not_saved_with_empty_file_pings_fixed_text(
    harness,
):
    _stub_send_digest(harness, 5)

    result = harness.run("send_digest.sh", extra=_enable_digest_check(harness))

    assert result.returncode == 5, _output(result)
    assert harness.server.paths == [f"/{KEY_CANARY}/digest/fail"]
    assert harness.server.posts[0][1] == (
        "Digest sent, but the sent date was not saved. The next scheduled run "
        "can send it again. Check container logs for details."
    )


@pytest.mark.parametrize(
    ("rc", "path", "body"),
    [
        (0, "/digest", "Digest send complete."),
        (3, "/digest/fail", "Digest not sent: digest.json is not for today."),
        (4, "/digest/fail", "refused 1 of 2 recipients"),
    ],
)
def test_send_digest_sh_digest_check_gets_every_scheduled_result(
    harness, rc, path, body
):
    """With HEALTHCHECK_DIGEST_URL, the sync check gets no digest ping."""
    _stub_send_digest(
        harness, rc, "Digest sent, but the SMTP server refused 1 of 2 recipients."
    )

    result = harness.run("send_digest.sh", extra=_enable_digest_check(harness))

    assert result.returncode == rc, _output(result)
    assert harness.server.paths == [f"/{KEY_CANARY}{path}"]
    assert body in harness.server.posts[0][1]


def test_send_digest_sh_digest_check_clears_on_a_real_good_run(harness):
    """A real 'Nothing to send' run sends a success ping to the digest check."""
    _digest_not_sent_case(harness, "nothing_to_send")

    result = harness.run("send_digest.sh", extra=_enable_digest_check(harness))

    assert result.returncode == 0, _output(result)
    assert harness.server.paths == [f"/{KEY_CANARY}/digest"]
    assert KEY_CANARY not in result.stdout + result.stderr


def test_send_digest_sh_manual_run_sends_no_digest_ping(harness):
    _stub_send_digest(harness, 0)

    result = harness.run(
        "send_digest.sh", args=("--force",), extra=_enable_digest_check(harness)
    )

    assert result.returncode == 0, _output(result)
    assert harness.server.posts == []


def _fake_flock(harness: Harness, rc: int) -> str:
    """Return a PATH with a `flock` that only exits with rc. The host can lack flock."""
    return _stub_bin(harness.root, "flock", rc) + os.pathsep + harness.path


def test_sync_sh_logs_the_cause_of_a_skipped_run(harness):
    result = harness.run("sync.sh", extra={"PATH": _fake_flock(harness, 75)})

    assert result.returncode == 0, _output(result)
    assert "Skipping sync: another sync holds /tmp/sync.lock" in result.stdout


def test_sync_sh_keeps_the_exit_code_of_a_failed_run(harness):
    result = harness.run("sync.sh", extra={"PATH": _fake_flock(harness, 1)})

    assert result.returncode == 1, _output(result)
    assert "Skipping sync" not in result.stdout + result.stderr


def test_send_digest_sh_dry_run_without_op(harness):
    run = harness.run("fetch_docker.sh")
    assert run.returncode == 0, _output(run)
    (harness.app / ".env").write_text(
        "SMTP_USERNAME='sender@example.test'\n"
        "SMTP_PASSWORD='smtp-pw-canary'\n"
        "DIGEST_RECIPIENTS='a@example.test,b@example.test'\n"
    )

    result = harness.run("send_digest.sh", args=("--dry-run",))

    assert result.returncode == 0, _output(result)
    assert "=== DRY RUN ===" in result.stdout
    assert "From: sender@example.test" in result.stdout
    assert "To: a@example.test, b@example.test" in result.stdout
    assert "smtp-pw-canary" not in result.stdout + result.stderr


def test_send_digest_sh_with_dotenv_reads_data_folder_of_the_app(harness):
    """With a .env and no DATA_DIR or SITE_DIR, the folders are <app>/data and <app>/site."""
    data = harness.app / "data"
    data.mkdir()
    html = "<html>" + "x" * 94 + "</html>"
    _write_digest(data, html)
    (harness.app / ".env").write_text(_SMTP_DOTENV)

    result = harness.run(
        "send_digest.sh",
        args=("--dry-run", "--force"),
        drop=("DATA_DIR", "SITE_DIR"),
    )

    assert result.returncode == 0, _output(result)
    assert "=== DRY RUN ===" in result.stdout
    assert f"Body: {len(html)} bytes HTML" in result.stdout
    assert "smtp-pw-canary" not in result.stdout + result.stderr

    # Without the file in <app>/data, the same call fails and names the path.
    (data / "digest.json").unlink()
    missing = harness.run(
        "send_digest.sh",
        args=("--dry-run", "--force"),
        drop=("DATA_DIR", "SITE_DIR"),
    )
    assert missing.returncode == 1, _output(missing)
    assert str(data / "digest.json") in missing.stderr


def test_send_digest_sh_does_not_override_env_with_dotenv(harness):
    data = Path(harness.env["DATA_DIR"])
    data.mkdir(parents=True)
    _write_digest(data)
    (harness.app / ".env").write_text(
        "SMTP_USERNAME='fromfile@example.com'\n"
        "SMTP_PASSWORD='fromfile-pw'\n"
        "DIGEST_RECIPIENTS='file@example.com'\n"
    )

    result = harness.run(
        "send_digest.sh",
        args=("--dry-run", "--force"),
        extra={
            "SMTP_USERNAME": "fromenv@example.com",
            "SMTP_PASSWORD": "fromenv-pw",
            "DIGEST_RECIPIENTS": "env@example.com",
        },
    )

    assert result.returncode == 0, _output(result)
    assert "From: fromenv@example.com" in result.stdout
    assert "To: env@example.com" in result.stdout
    assert "fromfile" not in result.stdout + result.stderr


@pytest.mark.parametrize("missing", ["SMTP_USERNAME", "SMTP_PASSWORD"])
def test_send_digest_sh_reads_dotenv_when_one_smtp_secret_is_missing(harness, missing):
    """One of the two secrets in the shell does not skip .env, as in fetch.sh."""
    # Only the SMTP_PASSWORD case fails with the old rule, which checked only
    # SMTP_USERNAME.
    data = Path(harness.env["DATA_DIR"])
    data.mkdir(parents=True)
    _write_digest(data)
    (harness.app / ".env").write_text(
        "SMTP_USERNAME='fromfile@example.com'\n"
        "SMTP_PASSWORD='smtp-pw-canary'\n"
        "DIGEST_RECIPIENTS='file@example.com'\n"
    )

    result = harness.run(
        "send_digest.sh",
        args=("--dry-run", "--force"),
        extra={
            "SMTP_USERNAME": "fromenv@example.com",
            "SMTP_PASSWORD": "fromenv-pw",
            "DIGEST_RECIPIENTS": "env@example.com",
        },
        drop=(missing,),
    )

    assert result.returncode == 0, _output(result)
    # The script sources the file after the env, so the file value wins for
    # each name.
    assert "From: fromfile@example.com" in result.stdout
    assert "To: file@example.com" in result.stdout
    assert "smtp-pw-canary" not in result.stdout + result.stderr


def test_send_digest_sh_checks_each_container_marker():
    # The test host cannot create the marker files, so check the script text.
    import settings

    script = (REPO / "send_digest.sh").read_text(encoding="utf-8")
    for marker in settings.CONTAINER_MARKERS:
        assert f"! -f {marker}" in script, marker


def test_send_digest_sh_without_dotenv_uses_repo_data_folder(harness):
    """On the host, fetch.sh writes to the repo folders with or without .env."""
    data = harness.app / "data"
    data.mkdir(exist_ok=True)
    _write_digest(data)
    assert not (harness.app / ".env").exists()

    result = harness.run(
        "send_digest.sh",
        args=("--dry-run", "--force"),
        extra={"SMTP_USERNAME": "fromenv@example.com"},
        drop=("DATA_DIR", "SITE_DIR"),
    )

    assert result.returncode == 0, _output(result)
    assert "=== DRY RUN ===" in result.stdout


def test_pipeline_failure_after_success_ping_sends_no_fail_ping(harness):
    """The wrapper runs `jq` after the success ping. Its failure is not a pipeline failure."""
    jq = harness.root / "fakebin" / "jq"
    jq.unlink()
    jq.write_text("#!/usr/bin/env bash\nexit 1\n")
    jq.chmod(0o755)

    result = harness.run("fetch_docker.sh", extra=_enable_healthcheck(harness))

    # The wrapper failed after the pipeline finished.
    assert result.returncode != 0, _output(result)
    assert "Sync complete" in result.stdout
    assert harness.server.paths == [f"/{KEY_CANARY}/the-sommelier"]


def _stub_bin(root: Path, name: str, rc: int) -> str:
    """Return a new PATH folder that holds a `name` that only exits with rc."""
    folder = root / f"{name}bin"
    folder.mkdir()
    stub = folder / name
    stub.write_text(f"#!/usr/bin/env bash\nexit {rc}\n")
    stub.chmod(0o755)
    return str(folder)


def test_partial_notes_count_as_incomplete(harness):
    """A Claude reply with a note for week 1 only leaves the other weeks empty."""
    claude_bin = harness.root / "partialbin"
    claude_bin.mkdir()
    stub = claude_bin / "claude"
    stub.write_text('#!/usr/bin/env bash\necho \'{"1": "A bright, fresh wine."}\'\n')
    stub.chmod(0o755)

    result = harness.run(
        "fetch_docker.sh",
        extra={
            **_enable_healthcheck(harness),
            "PATH": str(claude_bin) + os.pathsep + harness.path,
            "CLAUDE_CODE_OAUTH_TOKEN": "key-canary-9d2c",
        },
    )

    assert result.returncode == 0, _output(result)
    assert "notes missing: weeks 2, 3," in result.stderr
    lines = harness.server.posts[0][1].splitlines()
    assert (
        "- WARNING: Note generation incomplete — some new weeks have no note" in lines
    )


def test_plan_failure_names_the_plan_step(harness):
    (harness.app / "config" / "holidays.yaml").write_text("holidays: 42\n")

    result = harness.run("fetch_docker.sh", extra=_enable_healthcheck(harness))

    assert result.returncode != 0, _output(result)
    assert "ERROR: Plan generation failed" in result.stderr
    assert "ERROR: Plan generation failed" not in result.stdout
    assert harness.server.paths == [f"/{KEY_CANARY}/the-sommelier/fail"]
    assert "Pipeline failed at step: plan." in harness.server.posts[0][1]
    status = _status(harness)
    assert status["failed_step"] == "plan"
    # The menu fetch and parse are done, but the menu has no pairing.
    assert _status_feature(status, "menu")["result"] == "not run"


def _stub_claude(root: Path) -> str:
    """Return a PATH folder that holds a `claude` that always fails.

    generate_notes.py and enrich_menu.py treat a failing CLI as non-fatal.
    """
    return _stub_bin(root, "claude", 1)


def _stub_claude_notes(root: Path, extra: dict | None = None) -> str:
    """Return a PATH folder that holds a `claude` with a note for weeks 1 to 60.

    generate_notes.py skips a key that is not a week of the batch, so one reply
    serves every batch. The stub also answers enrich_menu.py with this text.
    `extra` adds keys to the reply, for example an enrichment for entry "0".
    """
    folder = root / "notesbin"
    folder.mkdir()
    reply = folder / "reply.json"
    reply.write_text(
        json.dumps(
            {str(week): f"A fine note for week {week}." for week in range(1, 61)}
            | (extra or {})
        )
    )
    stub = folder / "claude"
    stub.write_text(f"#!/usr/bin/env bash\ncat '{reply}'\n")
    stub.chmod(0o755)
    return str(folder)


def _warning_lines(body: str) -> tuple[int, list[str]]:
    lines = body.splitlines()
    count = next(int(s.split(": ")[1]) for s in lines if s.startswith("Warnings: "))
    return count, [s for s in lines if s.startswith("- WARNING: ")]


def test_complete_notes_add_no_note_warning(harness):
    path = _stub_claude_notes(harness.root) + os.pathsep + harness.path

    result = harness.run(
        "fetch_docker.sh",
        extra={
            **_enable_healthcheck(harness),
            "PATH": path,
            "CLAUDE_CODE_OAUTH_TOKEN": "key-canary-9d2c",
        },
        drop=MENU_OFF,
    )

    assert result.returncode == 0, _output(result)
    assert "Generating tasting notes" in result.stdout
    # The stub filled all 52 weeks: the plan has no empty note.
    plan = json.loads((Path(harness.env["SITE_DIR"]) / "plan.json").read_text())
    assert [w["week"] for w in plan["allWeeks"] if not w["note"]] == []
    body = harness.server.posts[0][1]
    count, listed = _warning_lines(body)
    assert "Note generation" not in body
    # Only the settings warning for the http HEALTHCHECK_URL is left.
    assert count == len(listed) == 1, body
    assert listed[0].startswith("- WARNING: HEALTHCHECK_URL uses http."), body
    assert "key-canary-9d2c" not in body
    claude = _status_feature(_status(harness), "claude")
    assert (claude["result"], claude["warnings"]) == ("ok", [])


def test_second_run_reuses_every_note_with_no_claude_call(harness):
    folder = Path(_stub_claude_notes(harness.root))
    calls = harness.root / "claude_calls.log"
    stub = folder / "claude"
    stub.write_text(
        f"#!/usr/bin/env bash\necho call >> '{calls}'\ncat '{folder / 'reply.json'}'\n"
    )
    extra = {
        "PATH": str(folder) + os.pathsep + harness.path,
        "CLAUDE_CODE_OAUTH_TOKEN": "key-canary-9d2c",
    }

    first = harness.run("fetch_docker.sh", extra=extra, drop=MENU_OFF)
    assert first.returncode == 0, _output(first)
    assert calls.read_text().count("call") > 0
    calls.write_text("")

    second = harness.run("fetch_docker.sh", extra=extra, drop=MENU_OFF)

    assert second.returncode == 0, _output(second)
    assert calls.read_text() == ""
    assert "Notes: 52 reused from the previous plan, 0 weeks have no note" in (
        second.stdout
    )
    assert "All entries already have notes." in second.stdout
    plan = json.loads((Path(harness.env["SITE_DIR"]) / "plan.json").read_text())
    assert [w["week"] for w in plan["allWeeks"] if not w["note"]] == []


_PLAN_WARNING = (
    "- WARNING: Plan generation could not use the previous plan — "
    "changelog history or reused notes lost"
)


# usable_weeks() has its own unit tests. These two cases check the main() path.
@pytest.mark.parametrize(
    "content", ["[1, 2, 3]", '{"allWeeks": [{"week": "1", "note": "Old note."}]}']
)
def test_bad_shape_live_plan_is_replaced(harness, content):
    site = Path(harness.env["SITE_DIR"])
    site.mkdir(parents=True, exist_ok=True)
    (site / "plan.json").write_text(content)

    result = harness.run(
        "fetch_docker.sh", extra=_enable_healthcheck(harness), drop=MENU_OFF
    )

    assert result.returncode == 0, _output(result)
    assert "WARNING: existing plan has no usable allWeeks list" in result.stderr
    assert _PLAN_WARNING in _warning_lines(harness.server.posts[0][1])[1]
    assert "Notes: 0 reused from the previous plan, 52 weeks have no note" in (
        result.stdout
    )
    plan = json.loads((site / "plan.json").read_text())
    assert len(plan["allWeeks"]) == 52


def test_bad_changelog_history_in_live_plan_is_dropped(harness):
    site = Path(harness.env["SITE_DIR"])
    site.mkdir(parents=True, exist_ok=True)
    (site / "plan.json").write_text(
        json.dumps(
            {
                "allWeeks": [],
                "changelogHistory": [
                    "entry",
                    {"date": 5, "changes": []},
                    {"date": "2099-01-01", "changes": 5},
                ],
            }
        )
    )

    result = harness.run(
        "fetch_docker.sh", extra=_enable_healthcheck(harness), drop=MENU_OFF
    )

    assert result.returncode == 0, _output(result)
    assert "WARNING: dropped 3 changelog history entries" in result.stderr
    assert _PLAN_WARNING in _warning_lines(harness.server.posts[0][1])[1]
    plan = json.loads((site / "plan.json").read_text())
    for entry in plan["changelogHistory"]:
        assert isinstance(entry["date"], str)
        assert isinstance(entry["changes"], list)


@pytest.mark.parametrize("history", [5, "history"])
def test_changelog_history_that_is_not_a_list_is_dropped(harness, history):
    site = Path(harness.env["SITE_DIR"])
    site.mkdir(parents=True, exist_ok=True)
    (site / "plan.json").write_text(
        json.dumps({"allWeeks": [], "changelogHistory": history})
    )

    result = harness.run(
        "fetch_docker.sh", extra=_enable_healthcheck(harness), drop=MENU_OFF
    )

    assert result.returncode == 0, _output(result)
    assert "WARNING: dropped 1 changelog history entries" in result.stderr
    assert _PLAN_WARNING in _warning_lines(harness.server.posts[0][1])[1]
    plan = json.loads((site / "plan.json").read_text())
    assert isinstance(plan["changelogHistory"], list)


def test_claude_failing_after_a_run_asks_only_for_the_blank_note(harness):
    token = {"CLAUDE_CODE_OAUTH_TOKEN": "key-canary-9d2c"}
    first = harness.run(
        "fetch_docker.sh",
        extra={
            **token,
            "PATH": _stub_claude_notes(harness.root) + os.pathsep + harness.path,
        },
        drop=MENU_OFF,
    )
    assert first.returncode == 0, _output(first)
    plan_path = Path(harness.env["SITE_DIR"]) / "plan.json"
    plan = json.loads(plan_path.read_text())
    # reuse_notes() gives the notes of one wine to its weeks in week order.
    # With the note of the last week of a wine blank, each other week of that
    # wine keeps its own note.
    first_wine = plan["allWeeks"][0]
    blank = [
        w
        for w in plan["allWeeks"]
        if (w["vintage"], w["name"]) == (first_wine["vintage"], first_wine["name"])
    ][-1]
    blank["note"] = ""
    plan_path.write_text(json.dumps(plan))
    before = {w["week"]: w["note"] for w in plan["allWeeks"]}

    second = harness.run(
        "fetch_docker.sh",
        extra={
            **token,
            **_enable_healthcheck(harness),
            "PATH": _stub_claude(harness.root) + os.pathsep + harness.path,
        },
        drop=MENU_OFF,
    )

    assert second.returncode == 0, _output(second)
    assert (
        "- WARNING: Note generation failed — new weeks have no note"
        in (_warning_lines(harness.server.posts[0][1])[1])
    )
    assert "Generating notes for 1 entries..." in second.stdout
    assert "Notes: 51 reused from the previous plan, 1 weeks have no note" in (
        second.stdout
    )
    after = {
        w["week"]: w["note"] for w in json.loads(plan_path.read_text())["allWeeks"]
    }
    assert after == before


def test_unreadable_live_plan_is_listed_in_the_success_ping(harness):
    site = Path(harness.env["SITE_DIR"])
    site.mkdir(parents=True, exist_ok=True)
    (site / "plan.json").write_text("{not json")

    result = harness.run(
        "fetch_docker.sh", extra=_enable_healthcheck(harness), drop=MENU_OFF
    )

    assert result.returncode == 0, _output(result)
    assert "WARNING: could not read existing plan" in result.stderr
    assert harness.server.paths == [f"/{KEY_CANARY}/the-sommelier"]
    assert _PLAN_WARNING in _warning_lines(harness.server.posts[0][1])[1]


def test_good_live_plan_adds_no_plan_warning(harness):
    first = harness.run("fetch_docker.sh", drop=MENU_OFF)
    assert first.returncode == 0, _output(first)

    second = harness.run(
        "fetch_docker.sh", extra=_enable_healthcheck(harness), drop=MENU_OFF
    )

    assert second.returncode == 0, _output(second)
    assert "Plan generation" not in harness.server.posts[0][1]


def test_run_with_claude_off_keeps_the_notes_of_the_last_run(harness):
    folder = _stub_claude_notes(harness.root)
    first = harness.run(
        "fetch_docker.sh",
        extra={
            "PATH": folder + os.pathsep + harness.path,
            "CLAUDE_CODE_OAUTH_TOKEN": "key-canary-9d2c",
        },
        drop=MENU_OFF,
    )
    assert first.returncode == 0, _output(first)

    second = harness.run("fetch_docker.sh", drop=MENU_OFF)

    assert second.returncode == 0, _output(second)
    assert "Generating tasting notes" not in second.stdout
    assert "Notes: 52 reused from the previous plan, 0 weeks have no note" in (
        second.stdout
    )
    plan = json.loads((Path(harness.env["SITE_DIR"]) / "plan.json").read_text())
    assert [w["note"] for w in plan["allWeeks"]] == [
        f"A fine note for week {w['week']}." for w in plan["allWeeks"]
    ]


def test_failed_menu_enrichment_is_listed_in_the_success_ping(harness):
    path = _stub_claude(harness.root) + os.pathsep + harness.path

    result = harness.run(
        "fetch_docker.sh",
        extra={
            **_enable_healthcheck(harness),
            "PATH": path,
            "CLAUDE_CODE_OAUTH_TOKEN": "key-canary-9d2c",
        },
    )

    assert result.returncode == 0, _output(result)
    assert "WARNING: Empty response from Claude" in result.stderr
    count, listed = _warning_lines(harness.server.posts[0][1])
    assert count == len(listed)
    assert (
        "- WARNING: Menu enrichment failed — some or all meals use keyword matching only"
        in listed
    )
    claude = _status_feature(_status(harness), "claude")
    assert claude["result"] == "warning"
    assert (
        "WARNING: Menu enrichment failed — some or all meals use keyword matching only"
        in claude["warnings"]
    )


def test_incomplete_menu_enrichment_is_listed_in_the_success_ping(harness):
    # The menu fixture has two meals and the cache is empty. The reply enriches
    # entry "0" only. Its key "1" is a week note, not a usable enrichment.
    extra = {"0": {"protein": "beef"}}
    path = _stub_claude_notes(harness.root, extra) + os.pathsep + harness.path

    result = harness.run(
        "fetch_docker.sh",
        extra={
            **_enable_healthcheck(harness),
            "PATH": path,
            "CLAUDE_CODE_OAUTH_TOKEN": "key-canary-9d2c",
        },
    )

    assert result.returncode == 0, _output(result)
    assert "WARNING: 1 of 2 menu entries not enriched" in result.stderr
    count, listed = _warning_lines(harness.server.posts[0][1])
    assert count == len(listed)
    assert (
        "- WARNING: Menu enrichment incomplete — some meals use keyword matching only"
        in listed
    )
    claude = _status_feature(_status(harness), "claude")
    assert claude["result"] == "warning"
    assert claude["warnings"] == [
        "WARNING: Menu enrichment incomplete — some meals use keyword matching only"
    ]
    assert not any("Menu enrichment failed" in line for line in listed)


def test_claude_on_without_cli_lists_both_skip_warnings(harness):
    # harness.path holds no `claude`: the fixture skips the test if it does.
    result = harness.run(
        "fetch_docker.sh",
        extra={
            **_enable_healthcheck(harness),
            "CLAUDE_CODE_OAUTH_TOKEN": "key-canary-9d2c",
        },
    )

    assert result.returncode == 0, _output(result)
    assert harness.server.paths == [f"/{KEY_CANARY}/the-sommelier"]
    body = harness.server.posts[0][1]
    count, listed = _warning_lines(body)
    assert count == len(listed)
    lines = body.splitlines()
    assert "- WARNING: Skipping note generation — claude CLI not available" in lines
    assert "- WARNING: Skipping menu enrichment — claude CLI not available" in lines
    for secret in (KEY_CANARY, "key-canary-9d2c", FAKE_PASSWORD):
        assert secret not in body
    claude = _status_feature(_status(harness), "claude")
    assert claude["result"] == "warning"
    assert claude["warnings"] == [
        "WARNING: Skipping note generation — claude CLI not available",
        "WARNING: Skipping menu enrichment — claude CLI not available",
    ]


@pytest.mark.parametrize(
    ("step", "script", "menu_result", "error"),
    [
        ("parse", "parse_inventory.py", "not run", "ERROR: Inventory parse failed"),
        ("parse", "parse_menu.py", "failed", "ERROR: Menu parse failed"),
        ("compare", "compare.py", "not run", "ERROR: Compare failed"),
        ("pairing", "pairing.py", "failed", "ERROR: Pairing failed"),
    ],
)
def test_failed_step_names_the_step_in_the_fail_ping(
    harness, step, script, menu_result, error
):
    (harness.app / "scripts" / script).write_text("raise SystemExit(1)\n")

    result = harness.run("fetch_docker.sh", extra=_enable_healthcheck(harness))

    assert result.returncode != 0, _output(result)
    assert harness.server.paths == [f"/{KEY_CANARY}/the-sommelier/fail"]
    body = harness.server.posts[0][1]
    assert f"Pipeline failed at step: {step}." in body
    for secret in (KEY_CANARY, FAKE_PASSWORD, ICS_URL):
        assert secret not in body
    status = _status(harness)
    assert status["failed_step"] == step
    assert _status_feature(status, "menu")["result"] == menu_result
    # An error line goes to stderr, apart from the progress lines.
    assert error in result.stderr
    assert error not in result.stdout


def test_pipeline_sends_every_error_line_to_stderr():
    # A plain log call writes to stdout. Each error must use log_err.
    source = (REPO / "pipeline.sh").read_text(encoding="utf-8")
    assert 'log "ERROR' not in source


@pytest.mark.parametrize(
    ("key", "mode"),
    [
        ("CLAUDE_CODE_OAUTH_TOKEN", "subscription"),
        ("ANTHROPIC_API_KEY", "API key"),
    ],
)
def test_pipeline_claude_gate_on_runs_both_steps(harness, key, mode):
    path = _stub_claude(harness.root) + os.pathsep + harness.path

    result = harness.run(
        "fetch_docker.sh",
        extra={"PATH": path, key: "key-canary-9d2c"},
    )

    assert result.returncode == 0, _output(result)
    assert f"claude: on ({mode})" in result.stdout + result.stderr
    assert "Generating tasting notes" in result.stdout
    assert "Enriching menu entries" in result.stdout
    assert "Skipping note generation" not in result.stdout
    assert "key-canary-9d2c" not in result.stdout + result.stderr
    _assert_site_files(Path(harness.env["SITE_DIR"]))


def test_pipeline_claude_gate_off_when_both_keys_set(harness):
    """A wrong key setting turns notes off, but the plan still publishes."""
    path = _stub_claude(harness.root) + os.pathsep + harness.path

    result = harness.run(
        "fetch_docker.sh",
        extra={
            "PATH": path,
            "CLAUDE_CODE_OAUTH_TOKEN": "oauth-canary-9d2c",
            "ANTHROPIC_API_KEY": "apikey-canary-4f1a",
        },
    )

    assert result.returncode == 0, _output(result)
    assert "Sync complete" in result.stdout
    assert "Claude feature is off" in result.stdout
    # The operator must see why the notes are off.
    output = result.stdout + result.stderr
    assert "WARNING: claude is off (both ANTHROPIC_API_KEY" in output
    assert "CLAUDE_CODE_OAUTH_TOKEN are set" in output
    assert "Generating tasting notes" not in result.stdout
    assert "Enriching menu entries" not in result.stdout
    assert "oauth-canary-9d2c" not in result.stdout + result.stderr
    assert "apikey-canary-4f1a" not in result.stdout + result.stderr
    _assert_site_files(Path(harness.env["SITE_DIR"]))


def test_pipeline_removed_claude_flag_does_not_turn_notes_off(harness):
    path = _stub_claude(harness.root) + os.pathsep + harness.path

    result = harness.run(
        "fetch_docker.sh",
        extra={
            "PATH": path,
            "CLAUDE_CODE_OAUTH_TOKEN": "oauth-canary-9d2c",
            "CLAUDE_ENABLED": "false",
        },
    )

    assert result.returncode == 0, _output(result)
    assert "Generating tasting notes" in result.stdout
    assert "Enriching menu entries" in result.stdout
    assert "Claude feature is off" not in result.stdout


def test_pipeline_claude_gate_off_without_token_even_with_cli(harness):
    path = _stub_claude(harness.root) + os.pathsep + harness.path

    result = harness.run("fetch_docker.sh", extra={"PATH": path})

    assert result.returncode == 0, _output(result)
    assert "Claude feature is off" in result.stdout
    assert "Generating tasting notes" not in result.stdout


# --- Home Assistant REST sensor files ------------------------------------


def _run_script(harness: Harness, script: str, *args: str) -> str:
    result = subprocess.run(
        [sys.executable, f"scripts/{script}", *args],
        cwd=harness.app,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, _output(result)
    return result.stdout


def test_ha_enabled_makes_thisweek_and_today(harness):
    result = harness.run("fetch_docker.sh", extra={"HA_ENABLED": "true"})

    assert result.returncode == 0, _output(result)
    site = Path(harness.env["SITE_DIR"])
    assert "Generating Home Assistant JSON" in result.stdout
    expected_week = _run_script(harness, "thisweek.py", str(site / "plan.json"))
    assert json.loads((site / "thisweek.json").read_text()) == json.loads(expected_week)
    today = json.loads((site / "today.json").read_text())
    assert today["date"] == date.today().isoformat()
    ha = _status_feature(_status(harness), "home_assistant")
    assert (ha["result"], ha["warnings"]) == ("ok", [])


def test_readme_sensor_attributes_exist_in_the_json(harness):
    """A renamed field would make a sensor show unknown, with no error."""
    result = harness.run("fetch_docker.sh", extra={"HA_ENABLED": "true"})
    assert result.returncode == 0, _output(result)
    site = Path(harness.env["SITE_DIR"])
    week = json.loads((site / "thisweek.json").read_text())
    # today.json holds one entry of pairing_suggestions.json, or a date and null.
    suggestions = json.loads((site / "pairing_suggestions.json").read_text())[
        "suggestions"
    ]
    # pairing.py adds suggested_bottle only for a poor or partial score. The
    # planned wines of the run change with the date, so a week can have no such
    # score. One fixed poor pairing gives the key on each date.
    poor = suggest_pairings(
        [{"date": _monday_str, "meal": "Grilled Fish", "keywords": []}],
        [_plan_week(name="Big Cabernet")],
        [_inventory_wine("Sauvignon Blanc", "Sauvignon Blanc", wine_type="White")],
        [
            {
                "date": _monday_str,
                "meal": "Grilled Fish",
                "enriched": {"protein": "fish", "preparation": "grilled"},
            }
        ],
    )
    assert "suggested_bottle" in poor[0], "the fixed pairing gave no other bottle"
    meal_keys = set().union(*suggestions, *poor)

    sensors = ha_rest_sensors()
    assert [Path(s["resource"]).name for s in sensors] == [
        "thisweek.json",
        "today.json",
    ]
    for sensor, keys in zip(sensors, (set(week), meal_keys)):
        spec = sensor["sensor"][0]
        state_field = re.search(r"value_json\.(\w+)", spec["value_template"])
        assert state_field, f"{sensor['resource']}: no field in value_template"
        missing = ({state_field.group(1)} | set(spec["json_attributes"])) - keys
        assert not missing, f"{sensor['resource']}: {sorted(missing)}"


def test_ha_off_by_default_makes_no_files_and_logs_skip(harness):
    result = harness.run("fetch_docker.sh")

    assert result.returncode == 0, _output(result)
    site = Path(harness.env["SITE_DIR"])
    assert not (site / "thisweek.json").exists()
    assert not (site / "today.json").exists()
    assert "Skipping Home Assistant JSON" in result.stdout
    assert "Generating Home Assistant JSON" not in result.stdout


def test_ha_off_removes_files_from_an_earlier_run(harness):
    site = Path(harness.env["SITE_DIR"])
    site.mkdir(parents=True)
    (site / "thisweek.json").write_text("{}")
    (site / "today.json").write_text("{}")

    result = harness.run("fetch_docker.sh", extra={"HA_ENABLED": "false"})

    assert result.returncode == 0, _output(result)
    assert not (site / "thisweek.json").exists()
    assert not (site / "today.json").exists()
    assert "Skipping Home Assistant JSON" in result.stdout
    _assert_site_files(site)


def test_ha_failed_script_removes_its_file_and_run_goes_on(harness):
    site = Path(harness.env["SITE_DIR"])
    site.mkdir(parents=True)
    (site / "thisweek.json").write_text('{"name": "old"}')
    (harness.app / "scripts" / "thisweek.py").write_text(
        "import sys\nprint('{\"na')\nsys.exit(1)\n"
    )

    result = harness.run("fetch_docker.sh", extra={"HA_ENABLED": "true"})

    assert result.returncode == 0, _output(result)
    assert "WARNING: thisweek.py failed (exit 1)" in result.stdout
    # No empty or partial file at the public URL, and no temporary file.
    assert not (site / "thisweek.json").exists()
    assert not list(site.glob(".thisweek.json.*"))
    # The other file and the rest of the run are not affected.
    assert json.loads((site / "today.json").read_text())
    assert "Sync complete" in result.stdout
    ha = _status_feature(_status(harness), "home_assistant")
    assert ha["result"] == "warning"
    assert ha["warnings"] == [
        "WARNING: thisweek.py failed (exit 1) — removed thisweek.json"
    ]


def test_ha_files_are_readable_by_the_web_server(harness):
    result = harness.run("fetch_docker.sh", extra={"HA_ENABLED": "true"})

    assert result.returncode == 0, _output(result)
    site = Path(harness.env["SITE_DIR"])
    for name in ("thisweek.json", "today.json"):
        assert (site / name).stat().st_mode & 0o777 == 0o644


def test_leftover_temp_files_are_removed_at_start(harness):
    data = Path(harness.env["DATA_DIR"])
    site = Path(harness.env["SITE_DIR"])
    site.mkdir(parents=True)
    (site / ".plan.json.Op9asd").write_text('{"all')
    (site / ".pairing_suggestions.json.Fg2hjk").write_text('{"sug')
    (site / ".thisweek.json.AbC123").write_text('{"na')
    (site / ".today.json.XyZ789").write_text("")
    (site / ".status.json.Qw3rty").write_text('{"sch')
    (site / ".cellar.json.Rt5yui").write_text('{"he')
    (site / ".insights.json.Ui7opa").write_text('{"sch')
    # The real digest step writes and renames its own temp files. A stub that
    # writes nothing leaves only the startup rm -f to remove these.
    (harness.app / "scripts" / "generate_digest.py").write_text("raise SystemExit(2)\n")
    (data / "digest.json.tmp").write_text('{"da')
    (data / "digest.html.tmp").write_text("<ht")

    result = harness.run("fetch_docker.sh")

    assert result.returncode == 0, _output(result)
    assert not list(site.glob(".*.json.*"))
    assert not list(data.glob("digest.*.tmp"))


# --- No bottle location in the public files ---------------------------------

# The prefixes of every Location and Bin value of the canary inventory.
LOCATION_CANARIES = ("ZZLOC", "ZZBIN")


def _write_canary_inventory(path: Path) -> None:
    """Write the fixture inventory with a unique location and bin in each row.

    The rose is past its peak. With no holidays, week 1 then never gets a wine
    that is a full match for steak, on any run date.
    """
    past = {"EndConsume": str(date.today().year - 1)}
    rows = [
        {
            **row,
            **(past if row["Wine"] == "Test Rose" else {}),
            "Location": f"ZZLOC{i}-{n}",
            "Bin": f"ZZBIN{i}-{n}",
        }
        for i, row in enumerate(inventory_rows())
        for n in range(BOTTLE_COPIES)
    ]
    write_tsv(path, ALL_FIELDS, rows)


def _keys(value: object) -> set[str]:
    """Return each object key of a JSON value, at any depth."""
    if isinstance(value, dict):
        return set(value).union(*(_keys(v) for v in value.values()))
    if isinstance(value, list):
        return set().union(*(_keys(v) for v in value))
    return set()


def test_no_public_file_holds_a_bottle_location(harness):
    """The site has no login, so no file in the site folder has a location."""
    _write_canary_inventory(harness.fixtures / "inventory.tsv")
    # For a steak meal the pairing step then suggests a second bottle, which has a
    # location of its own. A holiday could give week 1 a different wine.
    (harness.app / "config" / "holidays.yaml").write_text(
        "holidays: []\n", encoding="utf-8"
    )
    (harness.fixtures / "menu.ics").write_text(
        build_ics(
            meal_today="Ribeye Steak with Roasted Potatoes",
            description_today="Ribeye steak, roasted potatoes",
        ),
        encoding="utf-8",
    )
    data = Path(harness.env["DATA_DIR"])
    site = Path(harness.env["SITE_DIR"])

    result = harness.run(
        "fetch_docker.sh",
        extra={
            "HA_ENABLED": "true",
            "SMTP_USERNAME": "sender@example.test",
            "SMTP_PASSWORD": "smtp-pw-canary",
            "DIGEST_RECIPIENTS": "a@example.test",
        },
    )

    assert result.returncode == 0, _output(result)
    for name in (
        "plan.json",
        "pairing_suggestions.json",
        "thisweek.json",
        "today.json",
    ):
        assert (site / name).is_file(), name
        # mktemp makes mode 0600, and a published file must be 0644.
        assert (site / name).stat().st_mode & 0o777 == 0o644, name
    for path in (p for p in site.rglob("*") if p.is_file()):
        content = path.read_bytes()
        for canary in LOCATION_CANARIES:
            assert canary.encode() not in content, f"{canary} is in {path.name}"
        if path.suffix == ".json":
            assert "location" not in _keys(json.loads(content)), path.name

    # The digest email still shows where the two bottles are.
    digest = json.loads((data / "digest.json").read_text())
    planned = digest["wine"]["location"]
    suggested = [
        p["suggested_bottle"]["location"]
        for p in digest["pairings"]
        if p.get("suggested_bottle")
    ]
    assert suggested, "the meal gave no suggested bottle"
    # Else the planned wine's location would satisfy the check of both.
    assert suggested[0] != planned, "the suggested bottle is the planned wine"
    html = (data / "digest.html").read_text(encoding="utf-8")
    for location in (planned, suggested[0]):
        assert "ZZLOC" in location and "ZZBIN" in location
        assert location in html


@pytest.mark.parametrize("failure", ["settings", "fetch"])
def test_old_public_digest_is_removed_when_the_sync_fails(harness, failure):
    """An earlier version wrote the digest, with locations, to the site folder."""
    site = Path(harness.env["SITE_DIR"])
    site.mkdir(parents=True)
    names = ("digest.json", "digest.html", "digest.json.tmp", "digest.html.tmp")
    for name in names:
        (site / name).write_text("ZZLOC")
    if failure == "fetch":
        (harness.fixtures / "inventory.tsv").unlink()

    result = harness.run(
        "fetch_docker.sh", drop=("USERNAME",) if failure == "settings" else ()
    )

    assert result.returncode != 0, _output(result)
    if failure == "settings":
        assert "ERROR: Settings check failed" in result.stderr, _output(result)
    else:
        assert any("Table=Inventory" in u for u in harness.curl_urls())
    assert [name for name in names if (site / name).exists()] == []


def test_cut_off_public_copy_does_not_exit_0(tmp_path):
    """A full disk can take only part of a write. That must not look like success."""
    source = tmp_path / "plan.json"
    source.write_text(json.dumps([{"name": "x" * 100}] * 500), encoding="utf-8")
    out = tmp_path / "public.json"
    # The file size limit stands in for a full disk. The image sets PYTHONUNBUFFERED.
    result = subprocess.run(
        [
            "bash",
            "-c",
            'ulimit -f 8; exec "$1" "$2" "$3" > "$4"',
            "bash",
            sys.executable,
            str(REPO / "scripts" / "public_json.py"),
            str(source),
            str(out),
        ],
        env={**os.environ, "PYTHONUNBUFFERED": "1"},
        capture_output=True,
        text=True,
    )

    assert result.returncode != 0
    assert "Cannot make a public copy of plan.json" in result.stderr


@pytest.mark.parametrize("failing", ["plan.json", "pairing_suggestions.json"])
def test_failed_public_copy_stops_the_run_and_keeps_the_old_plan(harness, failing):
    first = harness.run("fetch_docker.sh")
    assert first.returncode == 0, _output(first)
    site = Path(harness.env["SITE_DIR"])
    plan = site / "plan.json"
    content, mtime = plan.read_bytes(), plan.stat().st_mtime_ns
    script = harness.app / "scripts" / "public_json.py"
    # The real script still runs for the other file.
    script.write_text(
        f"import sys\nif sys.argv[1].endswith({failing!r}):\n"
        "    print('{\"allW')\n    sys.exit(1)\n" + script.read_text()
    )

    second = harness.run("fetch_docker.sh")

    assert second.returncode == 1, _output(second)
    assert "ERROR: Publish failed" in second.stderr, _output(second)
    assert plan.read_bytes() == content
    assert plan.stat().st_mtime_ns == mtime
    assert list(site.glob(".plan.json.*")) == []
    assert list(site.glob(".pairing_suggestions.json.*")) == []


# --- cellar.json ------------------------------------------------------------


@pytest.mark.parametrize("menu_on", [True, False])
def test_cellar_json_is_published_for_the_web_server(harness, menu_on):
    result = harness.run("fetch_docker.sh", drop=() if menu_on else MENU_OFF)

    assert result.returncode == 0, _output(result)
    cellar = Path(harness.env["SITE_DIR"]) / "cellar.json"
    assert json.loads(cellar.read_text())["held"] == BOTTLES
    assert cellar.stat().st_mode & 0o777 == 0o644


def test_failed_cellar_json_removes_the_old_file_and_warns(harness):
    site = Path(harness.env["SITE_DIR"])
    site.mkdir(parents=True)
    (site / "cellar.json").write_text('{"held": 1}')
    (harness.app / "scripts" / "page_data.py").write_text(
        "import sys\nprint('{\"he')\nsys.exit(1)\n"
    )

    result = harness.run("fetch_docker.sh")

    assert result.returncode == 0, _output(result)
    assert not (site / "cellar.json").exists()
    assert not list(site.glob(".cellar.json.*"))
    _assert_site_files(site)
    assert "Sync complete" in result.stdout
    warning = "WARNING: Cellar page data failed — removed cellar.json"
    assert warning in result.stdout
    assert warning in _status(harness)["warnings"]


# --- Menu calendar is optional ----------------------------------------------


MENU_OFF = ("GOOGLE_CALENDAR_ICS_URL",)


def test_pipeline_without_calendar_url_runs(harness):
    data = Path(harness.env["DATA_DIR"])
    site = Path(harness.env["SITE_DIR"])

    result = harness.run("fetch_docker.sh", drop=MENU_OFF)

    assert result.returncode == 0, _output(result)
    assert (site / "plan.json").is_file()
    assert (site / "report.json").is_file()
    # The five CellarTracker fetches ran. No call went to the calendar.
    urls = harness.curl_urls()
    assert len(urls) == 5, urls
    assert all(urlparse(u).hostname == "www.cellartracker.com" for u in urls), urls
    assert not any("calendar" in u or u.endswith(".ics") for u in urls), urls
    for folder in (data, site):
        assert not (folder / "pairing_suggestions.json").exists()
    assert not (data / "menu.ics").exists()
    assert not (data / "menu.json").exists()
    assert "menu: off (not configured)" in result.stdout
    assert "Skipping menu calendar — menu feature is off" in result.stdout
    assert "Skipping menu enrichment" not in result.stdout
    assert "Generating pairing suggestions" not in result.stdout
    assert "Pairing: menu feature is off" in result.stdout
    # No earlier run published pairings, so nothing is removed.
    assert "removing the pairings of an earlier run" not in result.stdout


def test_pipeline_menu_on_logs_state_and_no_skip_line(harness):
    result = harness.run("fetch_docker.sh")

    assert result.returncode == 0, _output(result)
    assert re.search(r"^\s*menu: on$", result.stdout, re.MULTILINE)
    assert "Skipping menu calendar" not in result.stdout
    assert ICS_URL in harness.curl_urls()


def test_pipeline_menu_off_removes_files_of_an_earlier_run(harness):
    data = Path(harness.env["DATA_DIR"])
    site = Path(harness.env["SITE_DIR"])
    first = harness.run("fetch_docker.sh")
    assert first.returncode == 0, _output(first)
    stale = (
        data / "menu.ics",
        data / "menu.json",
        data / "pairing_suggestions.json",
        site / "pairing_suggestions.json",
    )
    for path in stale:
        assert path.is_file(), path

    second = harness.run("fetch_docker.sh", drop=MENU_OFF)

    assert second.returncode == 0, _output(second)
    for path in stale:
        assert not path.exists(), path
    assert (site / "plan.json").is_file()
    assert (
        "WARNING: menu feature is off — removing the pairings of an earlier run"
        in second.stdout
    )


def test_pipeline_menu_url_with_brackets_is_fetched_as_is(harness):
    # Without globoff, curl reads [] as a glob and fails the fetch.
    url = "https://calendar.example.test/private/menu[1].ics"

    result = harness.run("fetch_docker.sh", extra={"GOOGLE_CALENDAR_ICS_URL": url})

    assert result.returncode == 0, _output(result)
    assert url in harness.curl_urls()
    assert (Path(harness.env["SITE_DIR"]) / "pairing_suggestions.json").is_file()


def test_pipeline_menu_on_failed_calendar_fetch_fails_and_pings(harness):
    (harness.fixtures / "menu.ics").unlink()

    result = harness.run("fetch_docker.sh", extra=_enable_healthcheck(harness))

    assert result.returncode != 0, _output(result)
    assert "ERROR: Google Calendar fetch failed" in result.stderr
    assert "ERROR: Google Calendar fetch failed" not in result.stdout
    assert ICS_URL in harness.curl_urls()
    assert harness.server.paths == [f"/{KEY_CANARY}/the-sommelier/fail"]


def test_pipeline_menu_off_ignores_a_missing_calendar_fixture(harness):
    # With the menu off, a calendar that would fail is never fetched.
    (harness.fixtures / "menu.ics").unlink()

    result = harness.run(
        "fetch_docker.sh",
        extra=_enable_healthcheck(harness),
        drop=MENU_OFF,
    )

    assert result.returncode == 0, _output(result)
    assert harness.server.paths == [f"/{KEY_CANARY}/the-sommelier"]


def test_pipeline_menu_not_valid_url_is_off_and_not_fetched(harness):
    result = harness.run(
        "fetch_docker.sh", extra={"GOOGLE_CALENDAR_ICS_URL": "ftp://x/SECRET-ics"}
    )

    assert result.returncode == 0, _output(result)
    assert "menu: off (missing or not valid: GOOGLE_CALENDAR_ICS_URL)" in result.stdout
    assert "Skipping menu calendar" in result.stdout
    assert not any("SECRET-ics" in u for u in harness.curl_urls())
    assert "SECRET-ics" not in result.stdout + result.stderr


def test_pipeline_menu_off_with_ha_makes_today_with_no_meal(harness):
    site = Path(harness.env["SITE_DIR"])

    result = harness.run("fetch_docker.sh", extra={"HA_ENABLED": "true"}, drop=MENU_OFF)

    assert result.returncode == 0, _output(result)
    today = json.loads((site / "today.json").read_text())
    assert today == {"date": date.today().isoformat(), "meal": None}
    week = json.loads((site / "thisweek.json").read_text())
    assert week
    assert "WARNING: today.py failed" not in result.stdout


def test_pipeline_menu_off_digest_is_nothing_to_send(harness):
    data = Path(harness.env["DATA_DIR"])
    digest_env = {
        "SMTP_USERNAME": "sender@example.test",
        "SMTP_PASSWORD": "smtp-pw-canary",
        "DIGEST_RECIPIENTS": "a@example.test",
    }

    result = harness.run("fetch_docker.sh", extra=digest_env, drop=MENU_OFF)

    assert result.returncode == 0, _output(result)
    assert "Digest: nothing to send" in result.stdout
    assert "Digest generation failed" not in result.stdout
    assert (data / "digest.json").is_file()
    assert (data / "digest.html").is_file()
    import send_digest

    digest = json.loads((data / "digest.json").read_text())
    assert digest["date"] == send_digest._today_local()
    assert _status_feature(_status(harness), "digest")["result"] == "ok"

    # The sync wrote this digest.json, so the scheduled send must not see a
    # stale digest.
    sent = harness.run(
        "send_digest.sh", extra={**digest_env, **_enable_healthcheck(harness)}
    )

    assert sent.returncode == 0, _output(sent)
    assert "Nothing to send" in sent.stdout, _output(sent)
    assert harness.server.posts == []


def test_credentials_are_not_in_curl_argv(harness):
    # Another process can read an argv with `ps`. The secrets go on stdin.
    result = harness.run("fetch_docker.sh")

    assert result.returncode == 0, _output(result)
    argvs = harness.curl_argvs()
    assert len(argvs) == 6, argvs
    for argv in argvs:
        for secret in (FAKE_PASSWORD, FAKE_USER, ICS_URL):
            assert secret not in argv, argv
        assert "-K -" in argv, argv


def test_credentials_are_url_encoded(harness):
    # Each character of the value must stay in the value: `&` must not start
    # a new parameter, and `"` and `\\` must not break the config quoting.
    password = 'p&w"d\\x %+{}'
    username = "a user"

    result = harness.run(
        "fetch_docker.sh", extra={"USERNAME": username, "PASSWORD": password}
    )

    assert result.returncode == 0, _output(result)
    ct_urls = [u for u in harness.curl_urls() if "Table=" in u]
    assert len(ct_urls) == 5, ct_urls
    # curl writes lowercase hex. Compare with no case, as curl versions differ.
    credentials = "User=a+user&Password=p%26w%22d%5cx+%25%2b%7b%7d"
    base = "https://www.cellartracker.com/xlquery.asp?Format=tab&Table="
    expected = {
        f"{base}Inventory&Location=1&{credentials}".lower(),
        f"{base}Notes&{credentials}".lower(),
        f"{base}FoodTags&{credentials}".lower(),
        f"{base}Consumed&{credentials}".lower(),
        f"{base}Bottles&{credentials}".lower(),
    }
    assert {u.lower() for u in ct_urls} == expected


def test_every_curl_in_pipeline_has_timeouts():
    text = (REPO / "pipeline.sh").read_text()
    assert re.search(
        r"^CURL_TIMEOUTS=\(--connect-timeout \d+ --max-time \d+\)$", text, re.MULTILINE
    )
    calls = [
        line
        for line in text.splitlines()
        if re.search(r"\bcurl\s", line) and not line.lstrip().startswith("#")
    ]
    assert len(calls) == 2, calls
    for line in calls:
        assert '"${CURL_TIMEOUTS[@]}"' in line, line


# --- Status file (status.json for status.html) -------------------------------


def _status(harness: Harness) -> dict:
    return json.loads((Path(harness.env["SITE_DIR"]) / "status.json").read_text())


def _status_feature(status: dict, name: str) -> dict:
    return next(f for f in status["features"] if f["name"] == name)


def _assert_next_run_is_new_year(status: dict) -> None:
    """Check next_run for SYNC_SCHEDULE "0 0 1 1 *" in the Pacific zone."""
    run_time = datetime.fromisoformat(status["run_time"])
    assert status["next_run"] == f"{run_time.year + 1}-01-01T00:00:00-08:00"
    assert datetime.fromisoformat(status["next_run"]) > run_time


def test_complete_run_writes_status_with_menu_ok(harness):
    # A yearly schedule gives a known next_run at any time of the test run.
    result = harness.run("fetch_docker.sh", extra={"SYNC_SCHEDULE": "0 0 1 1 *"})

    assert result.returncode == 0, _output(result)
    status = _status(harness)
    _assert_next_run_is_new_year(status)
    assert status["result"] == "ok"
    assert status["failed_step"] is None
    assert status["warnings"] == []
    assert _status_feature(status, "menu") == {
        "name": "menu",
        "state": "on",
        "reason": "",
        "result": "ok",
        "warnings": [],
    }
    assert _status_feature(status, "digest")["result"] == "off"
    site = Path(harness.env["SITE_DIR"])
    assert (site / "status.json").stat().st_mode & 0o777 == 0o644
    assert not list(site.glob(".status.json.*"))


def test_run_with_menu_off_gives_menu_off_in_status(harness):
    result = harness.run("fetch_docker.sh", drop=MENU_OFF)

    assert result.returncode == 0, _output(result)
    menu = _status_feature(_status(harness), "menu")
    assert menu["state"] == "off"
    assert menu["reason"] == "not configured"
    assert menu["result"] == "off"


def test_community_feed_that_is_html_gives_a_community_warning_in_status(harness):
    _community_ping(
        harness, "<!DOCTYPE html><html><body>Please log in&nbsp;<br></body></html>"
    )

    status = _status(harness)
    warning = COMMUNITY_FAILED.removeprefix("- ")
    community = _status_feature(status, "community_notes")
    assert community["result"] == "warning"
    assert community["warnings"] == [warning]
    assert warning in status["warnings"]
    assert status["result"] == "warning"
    assert "Please log in" not in json.dumps(status)


def test_failed_inventory_fetch_gives_a_failed_status_and_still_pings(harness):
    (harness.fixtures / "inventory.tsv").unlink()

    result = harness.run(
        "fetch_docker.sh",
        extra={**_enable_healthcheck(harness), "SYNC_SCHEDULE": "0 0 1 1 *"},
    )

    assert result.returncode != 0, _output(result)
    status = _status(harness)
    _assert_next_run_is_new_year(status)
    assert status["result"] == "failed"
    assert status["failed_step"] == "fetch"
    assert _status_feature(status, "menu")["result"] == "not run"
    assert harness.server.paths == [f"/{KEY_CANARY}/the-sommelier/fail"]


def test_failed_calendar_fetch_gives_menu_failed_in_status(harness):
    (harness.fixtures / "menu.ics").unlink()

    result = harness.run("fetch_docker.sh")

    assert result.returncode != 0, _output(result)
    status = _status(harness)
    assert status["result"] == "failed"
    assert status["failed_step"] == "fetch"
    assert _status_feature(status, "menu")["result"] == "failed"


def test_failed_status_write_still_sends_the_fail_ping(harness):
    (harness.fixtures / "inventory.tsv").unlink()
    (harness.app / "scripts" / "run_status.py").write_text("raise SystemExit(1)\n")

    result = harness.run("fetch_docker.sh", extra=_enable_healthcheck(harness))

    assert result.returncode != 0, _output(result)
    assert "ERROR: Status file write failed" in result.stderr
    assert harness.server.paths == [f"/{KEY_CANARY}/the-sommelier/fail"]


def test_failed_status_write_is_listed_in_the_success_ping(harness):
    (harness.app / "scripts" / "run_status.py").write_text("raise SystemExit(1)\n")

    result = harness.run("fetch_docker.sh", extra=_enable_healthcheck(harness))

    assert result.returncode == 0, _output(result)
    _, listed = _warning_lines(harness.server.posts[-1][1])
    assert "- WARNING: Status file write failed" in listed


def test_status_holds_no_secret_value_of_the_run(harness):
    secrets = {
        **_enable_healthcheck(harness),
        "CT_COMMUNITY_NOTES_RSS": f"{harness.server.base_url}/rss",
        "CLAUDE_CODE_OAUTH_TOKEN": "key-canary-9d2c",
        "SMTP_USERNAME": "smtp-user-canary@example.test",
        "SMTP_PASSWORD": "smtp-pw-canary",
        "DIGEST_RECIPIENTS": "rcpt-canary@example.test",
        "HEALTHCHECK_DIGEST_URL": f"{harness.server.base_url}/{KEY_CANARY}/digest",
    }

    result = harness.run("fetch_docker.sh", extra=secrets)

    assert result.returncode == 0, _output(result)
    text = (Path(harness.env["SITE_DIR"]) / "status.json").read_text()
    for value in (*secrets.values(), FAKE_USER, FAKE_PASSWORD, ICS_URL, KEY_CANARY):
        assert value not in text
    assert harness.server.base_url not in text


@pytest.mark.parametrize(
    ("rc", "result", "warnings"),
    [
        (0, "ok", []),
        (2, "ok", []),
        (1, "warning", ["WARNING: Digest generation failed"]),
    ],
)
def test_digest_exit_code_gives_the_digest_result_in_status(
    harness, rc, result, warnings
):
    script = harness.app / "scripts" / "generate_digest.py"
    script.write_text(f"raise SystemExit({rc})\n")
    digest_env = {
        "SMTP_USERNAME": "sender@example.test",
        "SMTP_PASSWORD": "smtp-pw-canary",
        "DIGEST_RECIPIENTS": "a@example.test",
    }

    run = harness.run("fetch_docker.sh", extra=digest_env)

    assert run.returncode == 0, _output(run)
    digest = _status_feature(_status(harness), "digest")
    assert (digest["result"], digest["warnings"]) == (result, warnings)


def test_settings_failure_after_a_good_run_replaces_the_status(harness):
    assert harness.run("fetch_docker.sh").returncode == 0
    assert _status(harness)["result"] == "ok"

    result = harness.run("fetch_docker.sh", drop=("PASSWORD",))

    assert result.returncode != 0, _output(result)
    status = _status(harness)
    assert status["result"] == "failed"
    assert status["failed_step"] == "settings"


@pytest.mark.parametrize(
    ("sig", "code"),
    [(signal.SIGTERM, 143), (signal.SIGINT, 130)],
    ids=["SIGTERM", "SIGINT"],
)
def test_signal_during_a_sync_writes_a_failed_status_and_pings(harness, sig, code):
    marker = harness.root / "digest-started"
    release = harness.root / "digest-release"
    # The stub waits for the release file, not a fixed time, so that it still
    # runs when the signal arrives on a slow runner.
    (harness.app / "scripts" / "generate_digest.py").write_text(
        "import pathlib, time\n"
        f"pathlib.Path({str(marker)!r}).touch()\n"
        "deadline = time.monotonic() + 60\n"
        f"while not pathlib.Path({str(release)!r}).exists():\n"
        "    assert time.monotonic() < deadline, 'no release file'\n"
        "    time.sleep(0.05)\n"
    )
    env = {**harness.env, **_enable_healthcheck(harness)}
    proc = subprocess.Popen(
        ["bash", "fetch_docker.sh"],
        cwd=harness.app,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        # A background test run starts with SIGINT ignored, and bash cannot
        # trap a signal that is ignored when it starts.
        preexec_fn=lambda: signal.signal(sig, signal.SIG_DFL),
    )
    try:
        deadline = time.monotonic() + 120
        while not marker.exists():
            assert proc.poll() is None, proc.communicate()
            assert time.monotonic() < deadline, "the digest step did not start"
            time.sleep(0.1)
        # The signal goes to bash only. Bash runs the trap when the child exits.
        proc.send_signal(sig)
        release.touch()
        stdout, stderr = proc.communicate(timeout=60)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.communicate()

    assert proc.returncode == code, f"{stdout}\n{stderr}"
    status = _status(harness)
    assert status["result"] == "failed"
    assert status["failed_step"] == "digest"
    assert harness.server.paths == [f"/{KEY_CANARY}/the-sommelier/fail"]


# --- A rejected CellarTracker login -------------------------------------------

# CellarTracker answers a rejected login with HTTP 200 and this page, so
# `curl -f` takes it as a good reply.
LOGIN_PAGE = (
    "<html><body>You are currently not logged into CellarTracker.</body></html>"
)
LOGIN_ERROR = "ERROR: CellarTracker rejected the login — check USERNAME and PASSWORD"


def test_rejected_login_on_inventory_fails_the_fetch_step_and_keeps_the_plan(harness):
    plan = Path(harness.env["SITE_DIR"]) / "plan.json"
    first = harness.run("fetch_docker.sh")
    assert first.returncode == 0, _output(first)
    before = plan.stat().st_mtime_ns
    (harness.fixtures / "inventory.tsv").write_text(LOGIN_PAGE, encoding="latin-1")

    second = harness.run("fetch_docker.sh")

    assert second.returncode != 0, _output(second)
    assert LOGIN_ERROR in second.stderr, _output(second)
    assert LOGIN_ERROR not in second.stdout
    for secret in (FAKE_USER, FAKE_PASSWORD):
        assert secret not in second.stdout + second.stderr
    assert _status(harness)["failed_step"] == "fetch"
    assert plan.stat().st_mtime_ns == before


@pytest.mark.parametrize(
    ("fixture", "warning"),
    [
        (
            "notes.tsv",
            "- WARNING: CellarTracker notes fetch failed — continuing without notes",
        ),
        (
            "foodtags.tsv",
            "- WARNING: CellarTracker food tags fetch failed — "
            "continuing without food tags",
        ),
        (
            "consumed.tsv",
            "- WARNING: CellarTracker consumed fetch failed — "
            "continuing without consumed data",
        ),
        (
            "bottles.tsv",
            "- WARNING: CellarTracker bottles fetch failed — "
            "continuing without Cellar Insights data",
        ),
    ],
    ids=["Notes", "FoodTags", "Consumed", "Bottles"],
)
def test_rejected_login_on_optional_table_warns_and_removes_the_reply(
    harness, fixture, warning
):
    (harness.fixtures / fixture).write_text(LOGIN_PAGE, encoding="latin-1")

    result = harness.run("fetch_docker.sh", extra=_enable_healthcheck(harness))

    assert result.returncode == 0, _output(result)
    assert LOGIN_ERROR in result.stderr, _output(result)
    _, listed = _warning_lines(harness.server.posts[-1][1])
    assert warning in listed
    assert not (Path(harness.env["DATA_DIR"]) / fixture).exists()


@pytest.mark.parametrize(
    "reply",
    [
        # A real export starts with a tab-separated header. A note can quote
        # the text of the login page.
        "\t".join(NOTES_HEADER)
        + "\n200001\tTest Estate Cabernet\t1/1/2026\t"
        + "The shop page said: You are currently not logged into CellarTracker.\n",
        # The message names the login, so another error page must not match.
        "<html><body>Service unavailable.</body></html>",
    ],
    ids=["export-that-quotes-the-text", "other-page"],
)
def test_reply_that_is_not_the_login_page_is_kept_with_no_warning(harness, reply):
    (harness.fixtures / "notes.tsv").write_text(reply, encoding="latin-1")

    result = harness.run("fetch_docker.sh", extra=_enable_healthcheck(harness))

    assert result.returncode == 0, _output(result)
    assert LOGIN_ERROR not in result.stderr
    _, listed = _warning_lines(harness.server.posts[-1][1])
    assert not [line for line in listed if "CellarTracker" in line]
    saved = Path(harness.env["DATA_DIR"]) / "notes.tsv"
    assert saved.read_text(encoding="latin-1") == reply


# --- insights.json (the data of the Cellar Insights page) ---------------------

INSIGHTS_FETCH_WARNING = (
    "WARNING: CellarTracker bottles fetch failed — "
    "continuing without Cellar Insights data"
)
INSIGHTS_BUILD_WARNING = "WARNING: Cellar Insights data failed — removed insights.json"


def _insights_site(harness: Harness) -> Path:
    """Return the site folder with an insights.json of an earlier run in it."""
    site = Path(harness.env["SITE_DIR"])
    site.mkdir(parents=True)
    (site / "insights.json").write_text('{"schema": 1, "old": true}')
    return site


def _insights(harness: Harness) -> dict:
    return json.loads((Path(harness.env["SITE_DIR"]) / "insights.json").read_text())


def _assert_no_insights_but_plan_published(harness: Harness, result) -> None:
    site = Path(harness.env["SITE_DIR"])
    assert result.returncode == 0, _output(result)
    assert not (site / "insights.json").exists()
    assert not list(site.glob(".insights.json.*"))
    _assert_site_files(site)
    assert (site / "cellar.json").is_file()
    assert "Sync complete" in result.stdout


@pytest.mark.parametrize("menu_on", [True, False])
def test_insights_json_is_published_for_the_web_server(harness, menu_on):
    result = harness.run("fetch_docker.sh", drop=() if menu_on else MENU_OFF)

    assert result.returncode == 0, _output(result)
    site = Path(harness.env["SITE_DIR"])
    data = _insights(harness)
    assert (data["start"], data["opening"]) == ("2024-01-10", 0)
    assert data["stats"]["bottles"] == BOTTLES
    assert data["flow"]["bought"][0] == 3
    assert data["drunk"]["total"] == 1
    assert (site / "insights.json").stat().st_mode & 0o777 == 0o644
    assert not list(site.glob(".insights.json.*"))
    assert "Cellar Insights" not in result.stdout + result.stderr


def test_insights_second_run_updates_the_data(harness):
    first = harness.run("fetch_docker.sh")
    assert first.returncode == 0, _output(first)
    assert _insights(harness)["drunk"]["total"] == 1
    write_tsv(
        harness.fixtures / "bottles.tsv",
        BOTTLES_HEADER,
        [*INSIGHTS_BOTTLES, bottle_row("2/2/2024", "3/3/2024", short_type="Drank")],
    )

    second = harness.run("fetch_docker.sh")

    assert second.returncode == 0, _output(second)
    assert _insights(harness)["drunk"]["total"] == 2


def test_insights_header_only_bottles_export_warns_and_publishes_no_data(harness):
    build_header_only_tsv(harness.fixtures / "bottles.tsv", BOTTLES_HEADER)

    result = harness.run("fetch_docker.sh")

    _assert_no_insights_but_plan_published(harness, result)
    assert INSIGHTS_BUILD_WARNING in _output(result)


def test_insights_history_start_setting_sets_the_opening_stock(harness):
    result = harness.run(
        "fetch_docker.sh", extra={"CELLAR_HISTORY_START": "2024-06-01"}
    )

    assert result.returncode == 0, _output(result)
    data = _insights(harness)
    assert (data["start"], data["opening"]) == ("2024-06-01", 3)
    assert data["flow"]["bought"][0] == 0


@pytest.mark.parametrize("value", ["04/04/2022", "2999-01-01"])
def test_insights_invalid_history_start_warns_and_removes_the_file(harness, value):
    _insights_site(harness)

    result = harness.run("fetch_docker.sh", extra={"CELLAR_HISTORY_START": value})

    _assert_no_insights_but_plan_published(harness, result)
    assert INSIGHTS_BUILD_WARNING in result.stdout
    assert "ERROR: CELLAR_HISTORY_START is not valid." in result.stderr
    warnings = _status(harness)["warnings"]
    assert INSIGHTS_BUILD_WARNING in warnings
    assert any(w.startswith("WARNING: CELLAR_HISTORY_START is not") for w in warnings)


@pytest.mark.parametrize("failure", ["http-error", "partial", "login-page"])
def test_insights_failed_bottles_fetch_warns_and_removes_the_files(harness, failure):
    _insights_site(harness)
    fixture = harness.fixtures / "bottles.tsv"
    if failure == "http-error":
        fixture.unlink()
    elif failure == "partial":
        # A header and one whole row: the file would build if it stayed.
        lines = fixture.read_text(encoding="latin-1").splitlines(keepends=True)
        (harness.fixtures / "bottles.tsv.partial").write_text(
            "".join(lines[:2]), encoding="latin-1"
        )
    else:
        fixture.write_text(LOGIN_PAGE, encoding="latin-1")

    result = harness.run("fetch_docker.sh")

    assert any("Table=Bottles&" in u for u in harness.curl_urls())
    _assert_no_insights_but_plan_published(harness, result)
    assert not (Path(harness.env["DATA_DIR"]) / "bottles.tsv").exists()
    assert INSIGHTS_FETCH_WARNING in result.stdout
    assert INSIGHTS_BUILD_WARNING not in result.stdout
    assert _status(harness)["warnings"] == [INSIGHTS_FETCH_WARNING]


def test_insights_bottles_file_of_an_earlier_run_is_not_used(harness):
    # curl can end with exit 0 and save no file. Only the removal before the
    # fetch keeps the old file out of this run.
    site = _insights_site(harness)
    data = Path(harness.env["DATA_DIR"])
    write_tsv(data / "bottles.tsv", BOTTLES_HEADER, INSIGHTS_BOTTLES)
    (harness.fixtures / "bottles.tsv.nofile").touch()

    result = harness.run("fetch_docker.sh")

    assert result.returncode == 0, _output(result)
    assert not (data / "bottles.tsv").exists()
    assert not (site / "insights.json").exists()
    _assert_site_files(site)


@pytest.mark.parametrize("failure", ["script-fails", "missing-column"])
def test_insights_failed_build_warns_and_removes_the_file(harness, failure):
    _insights_site(harness)
    if failure == "script-fails":
        (harness.app / "scripts" / "insights_data.py").write_text(
            "import sys\nprint('{\"sch')\nsys.exit(1)\n"
        )
    else:
        write_tsv(
            harness.fixtures / "bottles.tsv",
            [c for c in BOTTLES_HEADER if c != "PurchaseDate"],
            INSIGHTS_BOTTLES,
        )

    result = harness.run("fetch_docker.sh")

    _assert_no_insights_but_plan_published(harness, result)
    assert INSIGHTS_BUILD_WARNING in result.stdout
    assert _status(harness)["warnings"] == [INSIGHTS_BUILD_WARNING]
