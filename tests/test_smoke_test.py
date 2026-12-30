"""Tests of scripts/smoke-test.sh with a fake `docker` on PATH."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts/smoke-test.sh"
REVISION = "0123456789abcdef0123456789abcdef01234567"
IMAGE = "registry.invalid/app@sha256:abc"

# The fake prints its output before it exits with an error. A script that ignores
# the exit status then reads good values and passes, so the test catches it.
# It rejects a `run` with no --entrypoint, because the real image would start the
# app and not print the file.
FAKE_DOCKER = """#!/usr/bin/env bash
printf '%s\\n' "$*" >>"$FAKE_LOG"
case "$1" in
  run)
    [[ " $* " == *" --entrypoint cat "* ]] || { echo "no --entrypoint" >&2; exit 125; }
    [[ "${@: -1}" == /app/site/version.json ]] || { echo "wrong file" >&2; exit 1; }
    printf '%s\\n' "$FAKE_VERSION_JSON"
    exit "$FAKE_RUN_EXIT"
    ;;
  inspect)
    printf '%s\\n' "$FAKE_LABELS"
    exit "$FAKE_INSPECT_EXIT"
    ;;
  *) echo "unexpected docker command: $1" >&2; exit 64 ;;
esac
"""

needs_jq = pytest.mark.skipif(shutil.which("jq") is None, reason="jq is not installed")


def _labels(version: str | None, revision: str | None) -> str:
    labels = {
        "org.opencontainers.image.version": version,
        "org.opencontainers.image.revision": revision,
    }
    return json.dumps({k: v for k, v in labels.items() if v is not None})


@pytest.fixture
def smoke(tmp_path):
    """Run the real script. Each keyword replaces one input of a good image."""
    fake = tmp_path / "bin" / "docker"
    fake.parent.mkdir()
    fake.write_text(FAKE_DOCKER, encoding="utf-8")
    fake.chmod(0o755)
    log = tmp_path / "docker.log"
    log.write_text("", encoding="utf-8")

    def run(version: str = "4.4.0", **changes: str):
        env = {
            "PATH": f"{fake.parent}{os.pathsep}{os.environ['PATH']}",
            "IMAGE": IMAGE,
            "VERSION": version,
            "REVISION": REVISION,
            "FAKE_LOG": str(log),
            "FAKE_VERSION_JSON": json.dumps({"version": version}),
            "FAKE_LABELS": _labels(version, REVISION),
            "FAKE_RUN_EXIT": "0",
            "FAKE_INSPECT_EXIT": "0",
            **changes,
        }
        # No `bash` in front: the workflow runs the file itself.
        result = subprocess.run(
            [str(SCRIPT)], env=env, capture_output=True, text=True, timeout=60
        )
        return result, log.read_text(encoding="utf-8").splitlines()

    return run


def test_smoke_test_script_is_executable():
    assert SCRIPT.stat().st_mode & 0o111 == 0o111


@needs_jq
@pytest.mark.parametrize("version", ["4.4.0", "4.4.0-rc.1", "edge", "pr"])
def test_smoke_test_passes_for_an_image_that_reports_the_version(smoke, version):
    result, calls = smoke(version)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "Smoke test passed." in result.stdout
    assert [call.split()[0] for call in calls] == ["run", "inspect"]


@needs_jq
def test_smoke_test_runs_the_image_with_no_network_and_no_env(smoke):
    result, calls = smoke()

    assert result.returncode == 0, result.stderr
    run = calls[0].split()
    assert "--network none" in calls[0]
    assert not {"-e", "--env", "--env-file"} & set(run)
    assert IMAGE in run


@needs_jq
@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"FAKE_VERSION_JSON": '{"version": "dev"}'}, "version in version.json"),
        ({"FAKE_VERSION_JSON": "{}"}, "version in version.json"),
        ({"FAKE_LABELS": _labels("4.3.0", REVISION)}, "version label"),
        ({"FAKE_LABELS": _labels(None, REVISION)}, "version label"),
        ({"FAKE_LABELS": _labels("4.4.0", "f" * 40)}, "revision label"),
        ({"FAKE_LABELS": _labels("4.4.0", None)}, "revision label"),
        ({"FAKE_VERSION_JSON": "not json"}, "version.json is not valid JSON"),
        ({"FAKE_LABELS": "not json"}, "labels are not valid JSON"),
        ({"FAKE_RUN_EXIT": "1"}, "cannot read /app/site/version.json"),
        ({"FAKE_INSPECT_EXIT": "1"}, "cannot read the image labels"),
    ],
    ids=[
        "wrong-version-file",
        "no-version-in-file",
        "wrong-version-label",
        "no-version-label",
        "wrong-revision-label",
        "no-revision-label",
        "file-not-json",
        "labels-not-json",
        "docker-run-fails",
        "docker-inspect-fails",
    ],
)
def test_smoke_test_fails_with_a_message_on_stderr(smoke, changes, message):
    result, _ = smoke(**changes)

    assert result.returncode == 1, result.stdout + result.stderr
    assert "Smoke test failed: " in result.stderr
    assert message in result.stderr
    assert "Smoke test passed." not in result.stdout


@needs_jq
@pytest.mark.parametrize("name", ["IMAGE", "VERSION", "REVISION"])
def test_smoke_test_stops_on_an_empty_input(smoke, name):
    # Without the guard, the checks pass. For VERSION and REVISION, the fake
    # image reports the empty value too. For IMAGE, the fake ignores the name.
    changes = {name: ""}
    if name == "VERSION":
        changes["FAKE_VERSION_JSON"] = '{"version": ""}'
        changes["FAKE_LABELS"] = _labels("", REVISION)
    if name == "REVISION":
        changes["FAKE_LABELS"] = _labels("4.4.0", "")

    result, calls = smoke(**changes)

    assert result.returncode != 0, result.stdout
    assert f"{name} is not set" in result.stderr
    assert calls == []
