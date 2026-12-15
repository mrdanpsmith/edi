"""`scripts/pm.sh`: the project-management file on its own orphan branch."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "pm.sh"  # beside scripts/tests/


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def _pm(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([str(SCRIPT), *args], cwd=repo, capture_output=True, text=True)


def _ok(repo: Path, *args: str) -> str:
    result = _pm(repo, *args)
    assert result.returncode == 0, result.stderr
    return result.stdout


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    _git(path, "init", "-q", "-b", "main")
    _git(path, "config", "user.email", "test@example.com")
    _git(path, "config", "user.name", "Test")
    (path / "code.txt").write_text("code\n")
    _git(path, "add", "code.txt")
    _git(path, "commit", "-q", "-m", "code")
    return path


@pytest.fixture
def started(repo: Path) -> Path:
    (repo / "pm.md").write_text("# PM\n")
    _ok(repo, "init", "Start the board")
    return repo


def test_init_makes_an_orphan_branch_holding_only_the_file(started: Path):
    assert _git(started, "ls-tree", "--name-only", "pm") == "pm.md"
    assert _git(started, "rev-list", "--count", "pm") == "1"
    result = subprocess.run(
        ["git", "-C", str(started), "merge-base", "main", "pm"], capture_output=True
    )
    assert result.returncode == 1  # no common ancestor


def test_save_commits_onto_pm_and_leaves_the_checkout_alone(started: Path):
    head = _git(started, "rev-parse", "HEAD")
    (started / "pm.md").write_text("# PM\n\n- a card\n")

    _ok(started, "save", "Add a card")

    assert _git(started, "show", "pm:pm.md") == "# PM\n\n- a card"
    assert _git(started, "log", "-1", "--format=%s", "pm") == "Add a card"
    assert _git(started, "rev-parse", "HEAD") == head
    assert _git(started, "symbolic-ref", "HEAD") == "refs/heads/main"
    assert _git(started, "status", "--porcelain", "--", "code.txt") == ""


def test_save_with_no_change_commits_nothing(started: Path):
    before = _git(started, "rev-parse", "pm")
    assert "nothing to save" in _ok(started, "save", "No-op")
    assert _git(started, "rev-parse", "pm") == before


def test_open_writes_the_tip_from_another_worktree(started: Path, tmp_path: Path):
    other = tmp_path / "other"
    _git(started, "worktree", "add", "-q", "--detach", str(other), "main")
    (started / "pm.md").write_text("# PM\n\nfrom main checkout\n")
    _ok(started, "save", "Edit")

    _ok(other, "open")

    assert (other / "pm.md").read_text() == "# PM\n\nfrom main checkout\n"


def test_save_refuses_when_pm_moved_since_open(started: Path, tmp_path: Path):
    other = tmp_path / "other"
    _git(started, "worktree", "add", "-q", "--detach", str(other), "main")
    _ok(other, "open")
    (started / "pm.md").write_text("# PM\n\nfirst\n")
    _ok(started, "save", "First")
    moved_to = _git(started, "rev-parse", "pm")

    (other / "pm.md").write_text("# PM\n\nsecond\n")
    result = _pm(other, "save", "Second")

    assert result.returncode == 1
    assert result.stderr.endswith(
        f"pm is now {_git(started, 'rev-parse', '--short', 'pm')}); "
        "copy your edits aside, open, and apply them again\n"
    )
    assert _git(started, "rev-parse", "pm") == moved_to


def test_open_refuses_to_overwrite_unsaved_edits(started: Path):
    (started / "pm.md").write_text("# PM\n\nunsaved\n")

    result = _pm(started, "open")

    assert result.returncode == 1
    assert "never saved" in result.stderr
    assert (started / "pm.md").read_text() == "# PM\n\nunsaved\n"


def test_open_refuses_a_file_it_did_not_write(repo: Path, tmp_path: Path):
    (repo / "pm.md").write_text("# PM\n")
    _ok(repo, "init", "Start")
    other = tmp_path / "other"
    _git(repo, "worktree", "add", "-q", "--detach", str(other), "main")
    (other / "pm.md").write_text("stray\n")

    assert _pm(other, "open").returncode == 1
    assert _pm(other, "save", "x").returncode == 1


def test_init_refuses_when_pm_exists(started: Path):
    result = _pm(started, "init", "Again")
    assert result.returncode == 1
    assert "already exists" in result.stderr


def test_status_reports_unsaved_edits(started: Path):
    short = _git(started, "rev-parse", "--short", "pm")
    assert _ok(started, "status") == (
        f"pm tip:  {short} Start the board\nopened:  {short}\npm.md:   as opened\n"
    )
    (started / "pm.md").write_text("changed\n")
    assert "unsaved edits" in _ok(started, "status")


def test_messages_are_required(started: Path):
    assert _pm(started, "save").returncode == 1
    assert _pm(started, "bogus").returncode == 1
