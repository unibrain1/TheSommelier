"""Opt-in tests that build and run the real image.

Run with SOMMELIER_DOCKER_TESTS=1. The build takes minutes, so the normal test
command skips this file. Each run uses its own image tag, container names and
volume name, and removes them at the end.
"""

import json
import os
import shutil
import subprocess
import time
import uuid
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
# A fake login makes the settings check pass. --network none makes the fetch
# fail at once, so no test reaches CellarTracker.
FAKE_ENV = {
    "USERNAME": "test-user",
    "PASSWORD": "test-password",
    "GOOGLE_CALENDAR_ICS_URL": "http://127.0.0.1:9/menu.ics",
}
HARDENING = [
    "--read-only",
    "--tmpfs",
    "/tmp",
    "--cap-drop",
    "ALL",
    "--security-opt",
    "no-new-privileges:true",
]


def _docker(
    *args: str, check: bool = True, timeout: int = 900
) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["docker", *args], capture_output=True, text=True, check=check, timeout=timeout
    )


def _docker_available() -> bool:
    if os.environ.get("SOMMELIER_DOCKER_TESTS") != "1":
        return False
    try:
        return _docker("info", check=False, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


pytestmark = pytest.mark.skipif(
    not _docker_available(), reason="set SOMMELIER_DOCKER_TESTS=1 and start Docker"
)


class Sandbox:
    """The names of one test run, and the cleanup of everything it creates."""

    def __init__(self) -> None:
        suffix = uuid.uuid4().hex[:10]
        self.image = f"sommelier-test:{suffix}"
        self.volume = f"sommelier-test-{suffix}"
        self.prefix = f"sommelier-test-{suffix}"
        self.containers: list[str] = []

    def name(self, label: str) -> str:
        name = f"{self.prefix}-{label}"
        self.containers.append(name)
        return name

    def start(self, label: str, *extra: str) -> str:
        """Start the full container in the background and return its name."""
        name = self.name(label)
        env = [arg for k, v in FAKE_ENV.items() for arg in ("-e", f"{k}={v}")]
        _docker(
            "run", "-d", "--name", name, "--network", "none", "-v", f"{self.volume}:/data",
            *HARDENING, *env, *extra, self.image,
        )  # fmt: skip
        return name

    def wait_ready(self, name: str) -> str:
        """Wait for the entrypoint to print Ready. Return the container log."""
        log = ""
        for _ in range(60):
            result = _docker("logs", name, check=False)
            log = result.stdout + result.stderr
            if "==> Ready." in log:
                return log
            state = _docker("inspect", "-f", "{{.State.Running}}", name, check=False)
            assert state.stdout.strip() == "true", f"container stopped:\n{log}"
            time.sleep(1)
        pytest.fail(f"container never became ready:\n{log}")

    def remove_container(self, name: str) -> None:
        _docker("rm", "-f", name, check=False)

    def cleanup(self) -> None:
        for name in self.containers:
            self.remove_container(name)
        _docker("volume", "rm", "-f", self.volume, check=False)
        _docker("image", "rm", "-f", self.image, check=False)


@pytest.fixture(scope="module")
def sandbox():
    box = Sandbox()
    try:
        _docker("build", "-t", box.image, str(REPO), timeout=1800)
        yield box
    finally:
        box.cleanup()


@pytest.fixture(scope="module")
def running(sandbox):
    """One container with the hardening and no bind mount, ready to serve."""
    name = sandbox.start("main")
    log = sandbox.wait_ready(name)
    return name, log


def _exec(name: str, *cmd: str) -> subprocess.CompletedProcess:
    return _docker("exec", name, *cmd, check=False)


def test_image_runs_with_no_bind_mount(running):
    name, _ = running

    mounts = _docker(
        "inspect", "-f", "{{range .Mounts}}{{.Type}} {{end}}", name
    ).stdout.split()

    assert mounts == ["volume"]
    assert _exec(name, "test", "-f", "/app/entrypoint.sh").returncode == 0


def test_image_has_no_git(running):
    name, _ = running

    result = _exec(name, "bash", "-c", "command -v git")

    assert result.returncode != 0
    assert result.stdout == ""


def test_container_user_is_not_root(running):
    name, _ = running

    result = _exec(name, "id", "-u")

    assert result.returncode == 0
    assert result.stdout.strip() not in ("", "0")


def test_image_imports_cronsim(running):
    name, _ = running

    result = _exec(name, "python3", "-c", "import cronsim; print(cronsim.__name__)")

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "cronsim"


def test_image_resolves_the_pacific_time_zone(running):
    # next_run in status.json needs the DST rules: PST in January, PDT in July.
    name, _ = running
    code = (
        "from datetime import datetime; from zoneinfo import ZoneInfo; "
        "z = ZoneInfo('America/Los_Angeles'); "
        "print(datetime(2026, 1, 15, tzinfo=z).utcoffset().total_seconds(), "
        "datetime(2026, 7, 15, tzinfo=z).utcoffset().total_seconds())"
    )

    result = _exec(name, "python3", "-c", code)

    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == ["-28800.0", "-25200.0"]


def test_container_reports_a_health_state(running):
    name, _ = running

    status = _docker("inspect", "-f", "{{.State.Health.Status}}", name).stdout.strip()

    assert status in ("starting", "healthy", "unhealthy")


def test_hardened_container_starts_and_nginx_has_no_alerts(sandbox, running):
    name, log = running

    host_config = _docker(
        "inspect",
        "-f",
        "{{.HostConfig.ReadonlyRootfs}} {{.HostConfig.CapDrop}} {{.HostConfig.SecurityOpt}}",
        name,
    ).stdout
    assert "true" in host_config
    assert "ALL" in host_config
    assert "no-new-privileges" in host_config
    assert (
        _exec(
            name, "curl", "-sf", "-o", "/dev/null", "http://127.0.0.1:8080/index.html"
        ).returncode
        == 0
    )
    # nginx writes to stderr, which the container log holds.
    assert "[alert]" not in log
    assert "[emerg]" not in log


def test_site_serves_index_from_image_and_plan_from_volume(sandbox, running):
    name, _ = running
    _exec(name, "bash", "-c", "echo '{\"seeded\": true}' > /data/site/plan.json")

    index = _exec(name, "curl", "-sf", "http://127.0.0.1:8080/index.html")
    root = _exec(name, "curl", "-sf", "http://127.0.0.1:8080/")
    plan = _exec(name, "curl", "-sf", "http://127.0.0.1:8080/plan.json")

    assert index.returncode == 0
    assert "<html" in index.stdout.lower()
    # Traefik and users open the root URL, not /index.html.
    assert root.returncode == 0
    assert root.stdout == index.stdout
    assert plan.returncode == 0
    assert plan.stdout.strip() == '{"seeded": true}'


def test_site_serves_every_page_script(running):
    name, _ = running
    scripts = sorted(path.name for path in REPO.glob("site/*.js"))
    assert scripts

    for script in scripts:
        headers = _exec(name, "curl", "-sfI", f"http://127.0.0.1:8080/{script}")
        assert headers.returncode == 0, script
        # A browser does not run a script with another type under nosniff.
        assert "javascript" in headers.stdout, headers.stdout


@pytest.mark.parametrize(
    ("path", "content_type"),
    [
        ("insights.html", "text/html"),
        ("insights.js", "javascript"),
        ("insights.css", "text/css"),
    ],
)
def test_site_serves_the_insights_page_files(running, path, content_type):
    name, _ = running

    reply = _exec(
        name, "curl", "-s", "-o", "/dev/null", "-w", "%{http_code} %{content_type}",
        f"http://127.0.0.1:8080/{path}",
    )  # fmt: skip

    assert reply.returncode == 0
    status, _, served = reply.stdout.partition(" ")
    assert status == "200", path
    # A browser ignores a stylesheet or a script of another type under nosniff.
    assert content_type in served, served


def test_site_serves_insights_json_from_the_volume(running):
    name, _ = running
    _exec(name, "bash", "-c", "echo '{\"seeded\": 1}' > /data/site/insights.json")

    reply = _exec(name, "curl", "-sf", "http://127.0.0.1:8080/insights.json")

    assert reply.returncode == 0
    assert reply.stdout.strip() == '{"seeded": 1}'


def test_site_serves_the_dev_version_of_a_local_build(running):
    name, _ = running

    version = _exec(name, "curl", "-sf", "http://127.0.0.1:8080/version.json")

    assert version.returncode == 0
    assert json.loads(version.stdout) == {"version": "dev"}


def test_smoke_test_checks_the_version_of_a_built_image(sandbox):
    # The unit tests of the script use a fake docker. This test proves that the
    # real build args reach the files and labels that the real script reads.
    image = f"{sandbox.image}-smoke"
    version = "9.8.7-rc.1"
    revision = "0123456789abcdef0123456789abcdef01234567"

    def smoke(expected: str) -> subprocess.CompletedProcess:
        env = {**os.environ, "IMAGE": image, "VERSION": expected, "REVISION": revision}
        return subprocess.run(
            [str(REPO / "scripts/smoke-test.sh")],
            env=env, capture_output=True, text=True, timeout=120,
        )  # fmt: skip

    try:
        _docker(
            "build", "-t", image,
            "--build-arg", f"VERSION={version}",
            "--build-arg", f"REVISION={revision}",
            "--build-arg", "CREATED=2026-01-02T03:04:05Z",
            str(REPO), timeout=1800,
        )  # fmt: skip
        right = smoke(version)
        wrong = smoke("9.8.8")
    finally:
        _docker("image", "rm", "-f", image, check=False)

    assert right.returncode == 0, right.stdout + right.stderr
    assert wrong.returncode == 1, wrong.stdout + wrong.stderr
    assert "version.json" in wrong.stderr


def test_volume_survives_removing_the_container(sandbox):
    box = sandbox
    marker = f"kept-{uuid.uuid4().hex}"
    first = box.name("first")
    _docker(
        "run", "--name", first, "-v", f"{box.volume}:/data", *HARDENING,
        "--entrypoint", "sh", box.image, "-c", f"echo {marker} > /data/state.txt",
    )  # fmt: skip
    box.remove_container(first)

    second = _docker(
        "run", "--rm", "-v", f"{box.volume}:/data", *HARDENING,
        "--entrypoint", "cat", box.image, "/data/state.txt",
    )  # fmt: skip

    assert second.stdout.strip() == marker


def test_run_now_checks_settings_and_stops_at_the_fetch(sandbox):
    env = [arg for k, v in FAKE_ENV.items() for arg in ("-e", f"{k}={v}")]

    result = _docker(
        "run", "--rm", "--network", "none", "-v", f"{sandbox.volume}:/data", *HARDENING, *env,
        "--entrypoint", "bash", sandbox.image, "/app/fetch_docker.sh", check=False,
    )  # fmt: skip

    output = result.stdout + result.stderr
    assert "Checking settings" in output
    assert result.returncode != 0
    assert "CellarTracker inventory fetch failed" in output


def test_image_holds_no_secret_or_personal_file(sandbox, tmp_path):
    # Build from a copy of the repo that holds a canary for each file that
    # .dockerignore must keep out. The real working tree may not hold them.
    # Only tracked files, so a private file of the developer never reaches the
    # temp folder and the context does not change with the local tree.
    context = tmp_path / "context"
    tracked = subprocess.run(
        ["git", "-C", str(REPO), "ls-files", "-z"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split("\0")
    for rel in filter(None, tracked):
        if (REPO / rel).is_file():
            (context / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO / rel, context / rel)
    canaries = [
        ".env",
        "config/holidays.yaml",
        "config/evolution_tracks.yaml",
        "site/plan.json",
        "site/cellar.json",
        "site/report.json",
        "site/digest.html",
        "data/state.txt",
        "plans/canary.md",
        ".git/HEAD",
    ]
    for rel in canaries:
        path = context / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("canary\n")
    image = f"{sandbox.image}-canary"
    try:
        _docker("build", "-t", image, str(context), timeout=1800)

        found = [
            rel
            for rel in canaries
            if _docker(
                "run", "--rm", "--entrypoint", "test", image, "-e", f"/app/{rel}",
                check=False,
            ).returncode == 0
        ]  # fmt: skip
    finally:
        _docker("image", "rm", "-f", image, check=False)

    assert found == []


def test_entrypoint_refuses_a_site_dir_other_than_data_site(sandbox):
    result = _docker(
        "run", "--name", sandbox.name("guard"), "-v", f"{sandbox.volume}:/data", *HARDENING,
        "-e", "SITE_DIR=/tmp/site", sandbox.image, check=False, timeout=60,
    )  # fmt: skip

    assert result.returncode != 0
    assert "must be /data/site" in result.stderr


@pytest.mark.parametrize("var", ["SYNC_SCHEDULE", "DIGEST_SEND_SCHEDULE"])
def test_container_stops_on_schedule_with_newline(sandbox, var):
    # The second line would be a crontab entry that runs a command.
    env = [arg for k, v in FAKE_ENV.items() for arg in ("-e", f"{k}={v}")]

    result = _docker(
        "run", "--rm", "--network", "none", "-v", f"{sandbox.volume}:/data", *HARDENING, *env,
        "-e", f"{var}=0 1 * * *\n* * * * * touch /tmp/injected", sandbox.image,
        check=False, timeout=120,
    )  # fmt: skip

    output = result.stdout + result.stderr
    assert result.returncode != 0
    assert f"ERROR: {var} holds a control character" in output
    assert "==> Ready." not in output
    assert "touch /tmp/injected" not in output


def test_container_stops_on_cron_expression_that_is_not_valid(sandbox):
    # supercronic runs in the background. Without the -test step, a bad line
    # stops every job, and the container still prints Ready.
    env = [arg for k, v in FAKE_ENV.items() for arg in ("-e", f"{k}={v}")]

    result = _docker(
        "run", "--rm", "--network", "none", "-v", f"{sandbox.volume}:/data", *HARDENING, *env,
        "-e", "SYNC_SCHEDULE=not a cron expression", sandbox.image,
        check=False, timeout=120,
    )  # fmt: skip

    output = result.stdout + result.stderr
    assert result.returncode != 0
    assert "ERROR: The crontab is not valid." in output
    assert "==> Ready." not in output


def test_container_uses_the_default_for_a_blank_schedule(sandbox):
    name = sandbox.start("blank-schedule", "-e", "SYNC_SCHEDULE=;")
    log = sandbox.wait_ready(name)

    assert "WARNING: SYNC_SCHEDULE has no cron expression. Using the default." in log
    assert "Scheduled sync: */30 6-21 * * *;0 22 * * *" in log
    crontab = _exec(name, "cat", "/tmp/crontab").stdout.splitlines()
    assert len(crontab) == 3, crontab
    sandbox.remove_container(name)


def test_check_warns_op_service_account_token_in_the_container(running):
    name, _ = running

    result = _docker(
        "exec", "-e", "OP_SERVICE_ACCOUNT_TOKEN=x", name,
        "python3", "/app/scripts/settings.py", "check",
        check=False,
    )  # fmt: skip

    assert result.returncode == 0
    assert "WARNING: OP_SERVICE_ACCOUNT_TOKEN is set." in result.stderr


@pytest.fixture
def held_sync_lock(running):
    """Hold /tmp/sync.lock in the container with the real flock, as a sync does."""
    name, _ = running
    # A short sleep, so a holder that is left behind ends on its own. The image
    # has no pkill, so the holder writes its PID for the teardown.
    _docker(
        "exec",
        "-d",
        name,
        "flock",
        "/tmp/sync.lock",
        "bash",
        "-c",
        "echo $$ > /tmp/sync-holder.pid; exec sleep 47",
    )
    try:
        for _ in range(30):
            # Exit 1 means that the lock is taken. Exit 0 means that it is free.
            probe = _exec(name, "flock", "-n", "/tmp/sync.lock", "true")
            if probe.returncode == 1:
                break
            time.sleep(0.5)
        else:
            pytest.fail("the background flock never took /tmp/sync.lock")
        yield name
    finally:
        _exec(
            name, "bash", "-c", 'kill "$(cat /tmp/sync-holder.pid)" 2>/dev/null || true'
        )


def test_sync_sh_skips_a_run_while_another_sync_holds_the_lock(held_sync_lock):
    name = held_sync_lock

    result = _exec(name, "bash", "/app/sync.sh")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "Skipping sync: another sync holds /tmp/sync.lock" in result.stdout
    # The run stopped at the lock: fetch_docker.sh did not start.
    assert "Checking settings" not in result.stdout + result.stderr


def test_notes_generate_in_the_image(sandbox):
    """The allow list must leave the CLI all it needs. Needs a real token."""
    token = os.environ.get("SOMMELIER_CLAUDE_TEST_TOKEN", "")
    if not token:
        pytest.skip("set SOMMELIER_CLAUDE_TEST_TOKEN to a Claude subscription token")
    # PASSWORD is set as in production, so the CLI runs with the allow list
    # applied. The unit tests check that it does not pass. The reply proves that
    # the CLI ran.
    code = (
        "import sys; sys.path.insert(0, '/app/scripts'); import wine_utils; "
        "reply = wine_utils.call_claude('Reply with the word OK and nothing else.'); "
        "print(reply); sys.exit(0 if reply else 1)"
    )

    result = _docker(
        "run", "--rm", *HARDENING, "-e", f"CLAUDE_CODE_OAUTH_TOKEN={token}",
        "-e", "PASSWORD=canary-password-143", "--entrypoint", "python3", sandbox.image,
        "-c", code, check=False, timeout=300,
    )  # fmt: skip

    assert result.returncode == 0, result.stderr[-500:]
    assert "OK" in result.stdout.upper()
