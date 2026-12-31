"""Static checks of the Dockerfile, the shell scripts and .dockerignore."""

import re
import subprocess
from pathlib import Path, PurePosixPath

import pytest

REPO = Path(__file__).resolve().parent.parent
SCRIPTS = (
    "entrypoint.sh",
    "pipeline.sh",
    "fetch.sh",
    "fetch_docker.sh",
    "send_digest.sh",
    "sync.sh",
)


def _dockerfile_lines() -> list[str]:
    """Return the instructions with line continuations joined and comments dropped."""
    text = (REPO / "Dockerfile").read_text(encoding="utf-8")
    text = re.sub(r"\\\n", " ", text)
    return [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.startswith("#")
    ]


def _instructions(name: str) -> list[str]:
    return [
        line.split(None, 1)[1]
        for line in _dockerfile_lines()
        if line.split()[0] == name
    ]


def _code_lines(script: str) -> list[str]:
    lines = (REPO / script).read_text(encoding="utf-8").splitlines()
    return [line for line in lines if not line.lstrip().startswith("#")]


def test_dockerfile_copies_the_code_into_app():
    assert ". /app" in _instructions("COPY")


def test_dockerfile_installs_no_git():
    apt_lines = [line for line in _instructions("RUN") if "apt-get install" in line]

    assert apt_lines
    for line in apt_lines:
        assert not re.search(r"\bgit\b", line), line


@pytest.mark.parametrize("script", SCRIPTS)
def test_script_runs_no_git_and_no_pip_install(script):
    code = _code_lines(script)
    assert code

    for line in code:
        assert not re.search(r"\bgit\b", line), f"{script}: {line}"
        assert "pip install" not in line, f"{script}: {line}"


@pytest.mark.parametrize(
    ("getter", "var"),
    [("sync_schedule", "SYNC_SCHEDULE"), ("digest_schedule", "DIGEST_SEND_SCHEDULE")],
)
def test_entrypoint_reads_schedules_from_settings(getter, var):
    # settings.py stops a value with a newline. A direct env read would put
    # that value into the crontab, where each line is a command.
    code = "\n".join(_code_lines("entrypoint.sh"))
    assert re.search(
        rf"=\$\(python3 /app/scripts/settings\.py get {getter}\) \|\| (exit 1|\{{)",
        code,
    )
    assert not re.search(rf"\$\{{?{var}\b", code)


def test_sync_script_runs_the_sync_under_a_lock_with_its_own_skip_code():
    # -E 75 keeps a skipped run apart from a failed run, which also exits 1.
    code = "\n".join(_code_lines("sync.sh"))
    assert re.search(
        r"^flock -n -E 75 -o /tmp/sync\.lock bash fetch_docker\.sh\b", code, re.M
    )
    assert re.search(r"-eq 75 \]\]", code)


def test_entrypoint_starts_every_sync_through_sync_script():
    code = "\n".join(_code_lines("entrypoint.sh"))
    assert re.search(r"^printf '%s cd /app && bash sync\.sh\\n' ", code, re.M)
    assert re.search(r"^bash /app/sync\.sh \|\| ", code, re.M)
    assert "flock" not in code
    assert "fetch_docker.sh" not in code


def test_dockerfile_env_sets_pythonunbuffered():
    env = " ".join(_instructions("ENV")).split()
    assert "PYTHONUNBUFFERED=1" in env


def test_dockerfile_user_is_numeric_and_not_root():
    users = _instructions("USER")

    assert len(users) == 1
    uid = users[0].split(":")[0]
    assert uid.isdigit(), users[0]
    assert int(uid) != 0


def test_dockerfile_healthcheck_calls_container_health():
    health = _instructions("HEALTHCHECK")

    assert len(health) == 1
    assert "container_health.py" in health[0]


# --- .dockerignore ---------------------------------------------------------


def _pattern_regex(pattern: str) -> re.Pattern[str]:
    """Translate a .dockerignore pattern: `*` stays in one folder, `**` crosses them."""
    out = ""
    i = 0
    while i < len(pattern):
        if pattern.startswith("**", i):
            out += ".*"
            i += 2
        elif pattern[i] == "*":
            out += "[^/]*"
            i += 1
        elif pattern[i] == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(pattern[i])
            i += 1
    return re.compile(out + "$")


def _ignored(path: str) -> bool:
    """Apply the rules in order. The last rule that matches the path or a parent wins."""
    parts = PurePosixPath(path).parts
    prefixes = ["/".join(parts[: n + 1]) for n in range(len(parts))]
    ignored = False
    for raw in (REPO / ".dockerignore").read_text(encoding="utf-8").splitlines():
        rule = raw.strip()
        if not rule or rule.startswith("#"):
            continue
        negated = rule.startswith("!")
        regex = _pattern_regex(rule.lstrip("!").strip("/"))
        if any(regex.match(prefix) for prefix in prefixes):
            ignored = not negated
    return ignored


@pytest.mark.parametrize(
    "path",
    [
        ".env",
        "config/holidays.yaml",
        "config/evolution_tracks.yaml",
        "data/inventory.json",
        "plans/issues/issue-112.md",
        ".git/HEAD",
        "docker-compose.override.yml",
        "site/plan.json",
        "site/cellar.json",
        "site/thisweek.json",
        "site/digest.html",
        "site/status.json",
        "scripts/smoke-test.sh",
    ],
)
def test_dockerignore_excludes(path):
    assert _ignored(path), f"{path} would go into the image"


@pytest.mark.parametrize(
    "path",
    [
        "scripts/settings.py",
        "scripts/container_health.py",
        "entrypoint.sh",
        "fetch_docker.sh",
        "sync.sh",
        "requirements.txt",
        "nginx.conf",
        "site/index.html",
        "site/status.html",
        "site/status.css",
        "site/insights.html",
        "site/insights.js",
        "site/insights.css",
    ],
)
def test_dockerignore_keeps_what_the_container_runs(path):
    assert (REPO / path).exists(), path
    assert not _ignored(path), f"{path} would be missing from the image"


def test_dockerignore_keeps_every_site_script():
    # Each page loads its script. A page without its script shows no data.
    scripts = [path.relative_to(REPO).as_posix() for path in REPO.glob("site/*.js")]

    assert scripts
    assert [path for path in scripts if _ignored(path)] == []


# --- Supply chain ----------------------------------------------------------


def test_dockerfile_pins_base_image_by_digest():
    froms = _instructions("FROM")

    assert froms
    for line in froms:
        # The tag stays next to the digest, so Dependabot can update both.
        assert re.match(r"python:3\.14-slim@sha256:[0-9a-f]{64}\b", line), line


@pytest.mark.parametrize("arch", ("amd64", "arm64"))
def test_dockerfile_checks_supercronic_sha256(arch):
    args = dict(line.split("=", 1) for line in _instructions("ARG") if "=" in line)
    sha = args.get(f"SUPERCRONIC_SHA256_{arch}", "")
    assert re.fullmatch(r"[0-9a-f]{64}", sha), sha

    runs = [line for line in _instructions("RUN") if "supercronic-linux-" in line]
    assert len(runs) == 1
    run = runs[0]
    assert f"${{SUPERCRONIC_SHA256_{arch}}}" in run
    assert "sha256sum -c -" in run
    assert "--connect-timeout" in run and "--max-time" in run


def test_dockerfile_writes_the_version_after_the_copy_and_before_the_user():
    lines = _dockerfile_lines()
    copy = lines.index("COPY . /app")
    arg = lines.index("ARG VERSION=dev")
    write = next(
        i
        for i, line in enumerate(lines)
        if line.startswith("RUN ") and "/app/site/version.json" in line
    )
    user = lines.index("USER " + _instructions("USER")[0])

    # /app/site exists only after the COPY. A write after USER fails, because root owns /app.
    assert copy < arg < write < user
    assert "json.dump" in lines[write]
    assert '"${VERSION}"' in lines[write]


# --- Build args and labels -------------------------------------------------


def test_dockerfile_declares_created_as_the_last_arg_with_no_run_after_it():
    lines = _dockerfile_lines()

    assert "REVISION" in _instructions("ARG")
    assert _instructions("ARG")[-1] == "CREATED"
    # The shared workflow gives CREATED a new value at each build, so each RUN
    # after it would miss the cache.
    after = lines[lines.index("ARG CREATED") + 1 :]
    assert [line for line in after if line.startswith("RUN ")] == []


@pytest.mark.parametrize(
    ("label", "arg"),
    [("version", "VERSION"), ("revision", "REVISION"), ("created", "CREATED")],
)
def test_dockerfile_label_takes_its_value_from_the_build_arg(label, arg):
    lines = _dockerfile_lines()
    index, text = next(
        (i, line) for i, line in enumerate(lines) if line.startswith("LABEL ")
    )
    labels = dict(re.findall(r'(\S+)="([^"]*)"', text))

    assert labels.get(f"org.opencontainers.image.{label}") == f"${{{arg}}}"
    # An arg declared after the LABEL gives an empty label.
    declared = [i for i, line in enumerate(lines) if re.match(rf"ARG {arg}\b", line)]
    assert declared and declared[0] < index


def test_no_tracked_file_names_the_old_version_arg():
    # Joined from parts, so that this file does not match itself.
    old = "_".join(["APP", "VERSION"]).encode()
    tracked = subprocess.run(
        ["git", "ls-files", "-z"], cwd=REPO, capture_output=True, text=True, check=True
    ).stdout.split("\0")
    # Release notes are history and can name it.
    files = [
        name
        for name in tracked
        if name and not name.startswith("docs/releases/") and (REPO / name).is_file()
    ]
    assert {"Dockerfile", ".claude/agents/site-reviewer.md"} <= set(files)

    assert [name for name in files if old in (REPO / name).read_bytes()] == []
