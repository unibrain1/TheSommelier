"""Tests of scripts/check-release-notes.sh, the release gate for placeholders."""

import os
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "check-release-notes.sh"

PLACEHOLDERS = ["_To be completed as issues land._", "_To be completed._"]


def _check(tmp_path: Path, body: str) -> subprocess.CompletedProcess:
    """Run the script in a new repo whose release notes have `body`."""
    # A git hook (pre-commit) sets GIT_* variables. They point git at the real
    # repo, not at tmp_path.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(
        ["git", "init", "-q", "-b", "milestone/v9.9.9"],
        cwd=tmp_path,
        env=env,
        check=True,
    )
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude/project.md").write_text(
        "- release_notes: `docs/releases/{version}.md`\n", encoding="utf-8"
    )
    notes = tmp_path / "docs/releases/v9.9.9.md"
    notes.parent.mkdir(parents=True)
    notes.write_text(
        f"# v9.9.9\n\n## Summary\n\nDone.\n\n## Deploy Steps\n\n{body}\n",
        encoding="utf-8",
    )
    return subprocess.run(
        ["bash", str(SCRIPT)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
    )


def _named_sections(stderr: str) -> list[str]:
    return [line[4:] for line in stderr.splitlines() if line.startswith("  - ")]


@pytest.mark.parametrize("placeholder", PLACEHOLDERS)
def test_check_whole_line_placeholder_exits_1_and_names_section(tmp_path, placeholder):
    result = _check(tmp_path, placeholder)

    assert result.returncode == 1, result.stderr
    assert _named_sections(result.stderr) == ["Deploy Steps"]


@pytest.mark.parametrize("placeholder", PLACEHOLDERS)
def test_check_placeholder_with_surrounding_spaces_exits_1(tmp_path, placeholder):
    result = _check(tmp_path, f"   {placeholder}   ")

    assert result.returncode == 1, result.stderr
    assert _named_sections(result.stderr) == ["Deploy Steps"]


@pytest.mark.parametrize("placeholder", PLACEHOLDERS)
@pytest.mark.parametrize(
    "line",
    [
        '- fix: the check does not find the "{}" placeholder',
        "{} Then add the steps.",
        "Replace this: {}",
    ],
    ids=["quoted", "text-after", "text-before"],
)
def test_check_placeholder_inside_longer_line_exits_0(tmp_path, placeholder, line):
    result = _check(tmp_path, line.format(placeholder))

    assert result.returncode == 0, result.stderr


def test_check_no_placeholder_exits_0(tmp_path):
    result = _check(tmp_path, "Set the new env variable.")

    assert result.returncode == 0, result.stderr
