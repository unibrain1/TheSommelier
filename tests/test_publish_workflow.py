"""Static checks of the caller of the shared container workflow.

The shared workflow in unibrain1/ci owns the build, the tags and the push. These
checks cover only what this repo still decides: the call, the triggers, the
concurrency group and the permissions.
"""

import re
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parent.parent
WORKFLOWS = REPO / ".github/workflows"
WORKFLOW = WORKFLOWS / "publish-image.yml"
SHARED = "unibrain1/ci/.github/workflows/container-image.yml"


@pytest.fixture(scope="module")
def workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _triggers(workflow: dict) -> dict:
    # PyYAML reads the bare key `on` as the boolean True.
    return workflow.get("on", workflow.get(True))


def _uses_lines(path: Path) -> list[str]:
    return [
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if re.match(r"^\s*-?\s*uses:", line)
    ]


def test_the_image_job_only_calls_the_shared_workflow(workflow):
    # A second job, or steps of its own, could build or push around the smoke test.
    assert set(workflow["jobs"]) == {"image"}
    job = workflow["jobs"]["image"]

    assert re.fullmatch(rf"{re.escape(SHARED)}@[0-9a-f]{{40}}", job["uses"])
    assert "steps" not in job
    assert "runs-on" not in job
    # A named smoke test must exist. Each other input keeps its default: the
    # image name of this repo, both architectures and no push of a PR image.
    assert job["with"] == {"smoke-test": "scripts/smoke-test.sh"}
    assert (REPO / job["with"]["smoke-test"]).is_file()


def test_every_shared_ci_caller_pins_the_same_release():
    lines = [
        line
        for path in sorted(WORKFLOWS.glob("*.y*ml"))
        for line in _uses_lines(path)
        if "unibrain1/ci/" in line
    ]
    pins = [re.search(r"@([0-9a-f]{40})\s+(# v\d+\S*)$", line) for line in lines]

    # One match would make "all the same" true with nothing to compare.
    assert len(lines) >= 2, lines
    assert all(pins), lines
    assert len({pin.groups() for pin in pins}) == 1, lines


def test_a_pull_request_a_push_to_main_and_a_release_start_the_workflow(workflow):
    # The shared workflow fails on a tag push, on a push to another branch and on
    # a manual run, so a trigger for one of them only gives a failed run.
    assert _triggers(workflow) == {
        "pull_request": None,
        "push": {"branches": ["main"]},
        "release": {"types": ["published"]},
    }


def test_release_runs_share_one_group_and_only_a_pull_request_is_cancelled(workflow):
    assert workflow["concurrency"] == {
        "group": "${{ github.workflow }}-"
        "${{ github.event_name == 'release' && 'release' || github.ref }}",
        "cancel-in-progress": "${{ github.event_name == 'pull_request' }}",
    }


def test_each_action_is_pinned_by_commit_sha_with_a_version_comment():
    pinned = re.compile(r"^-?\s*uses:\s+[\w./-]+@[0-9a-f]{40}\s+# v\d+\S*$")
    uses = _uses_lines(WORKFLOW)

    assert uses
    assert all(pinned.match(line) for line in uses), uses


def test_only_the_job_can_write_packages(workflow):
    assert workflow["permissions"] == {"contents": "read"}
    assert workflow["jobs"]["image"]["permissions"] == {
        "contents": "read",
        "packages": "write",
    }
