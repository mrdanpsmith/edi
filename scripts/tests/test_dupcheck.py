"""`scripts/dupcheck.mjs`: jscpd's scan, held to a ratchet that only goes down."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "dupcheck.mjs"  # beside scripts/tests/
RATCHET = ".jscpd-ratchet.json"

# One block jscpd counts as a clone wherever it appears twice: over the 6 lines and
# 60 tokens the config below asks for.
BLOCK = """
def summarise(rows, key, limit):
    totals = {}
    for row in rows:
        value = row.get(key, 0)
        if value is None or value < 0:
            continue
        totals[row["name"]] = totals.get(row["name"], 0) + value
    ordered = sorted(totals.items(), key=lambda item: item[1], reverse=True)
    return [name for name, total in ordered[:limit] if total > 0]
"""


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    if shutil.which("node") is None:
        pytest.skip("node is not installed")
    (tmp_path / ".jscpd.json").write_text(
        json.dumps({"minLines": 6, "minTokens": 60, "reporters": ["console"]})
    )
    (tmp_path / "a.py").write_text(BLOCK)
    (tmp_path / "b.py").write_text(BLOCK)
    return tmp_path


def _run(tree: Path, *, ci: bool) -> subprocess.CompletedProcess[str]:
    # CI sets CI itself, so the local cases must take it out.
    env = {k: v for k, v in os.environ.items() if k != "CI"}
    if ci:
        env["CI"] = "true"
    return subprocess.run(
        ["node", str(SCRIPT)], cwd=tree, env=env, capture_output=True, text=True
    )


def _held(tree: Path) -> dict[str, int]:
    return json.loads((tree / RATCHET).read_text())


def _hold(tree: Path, clones: int, lines: int) -> None:
    (tree / RATCHET).write_text(json.dumps({"clones": clones, "duplicatedLines": lines}))


def _scanned(tree: Path) -> dict[str, int]:
    """What the tree scans to, as a local run with no ratchet writes it."""
    result = _run(tree, ci=False)
    assert result.returncode == 0, result.stderr
    held = _held(tree)
    (tree / RATCHET).unlink()
    return held


def test_a_local_run_without_a_ratchet_writes_one(tree: Path):
    result = _run(tree, ci=False)
    assert result.returncode == 0, result.stderr
    held = _held(tree)
    assert held["clones"] == 1
    assert held["duplicatedLines"] > 0
    assert f"wrote {RATCHET}" in result.stdout


def test_ci_without_a_ratchet_fails_and_writes_nothing(tree: Path):
    result = _run(tree, ci=True)
    assert result.returncode == 1
    assert "is missing" in result.stderr
    assert not (tree / RATCHET).exists()


def test_the_held_numbers_pass(tree: Path):
    now = _scanned(tree)
    _hold(tree, now["clones"], now["duplicatedLines"])
    result = _run(tree, ci=False)
    assert result.returncode == 0, result.stderr
    assert _held(tree) == now


@pytest.mark.parametrize("ci", [False, True])
def test_a_new_clone_fails_and_writes_nothing(tree: Path, ci: bool):
    now = _scanned(tree)
    _hold(tree, now["clones"], now["duplicatedLines"])
    (tree / "c.py").write_text(BLOCK)
    result = _run(tree, ci=ci)
    assert result.returncode == 1
    assert "duplication went up (clones 1 → " in result.stderr
    assert _held(tree) == now


def test_a_longer_clone_fails_on_its_lines_alone(tree: Path):
    now = _scanned(tree)
    _hold(tree, now["clones"], now["duplicatedLines"] - 1)
    result = _run(tree, ci=False)
    assert result.returncode == 1
    assert "duplication went up (duplicatedLines " in result.stderr


def test_a_rise_in_one_number_is_not_excused_by_a_fall_in_the_other(tree: Path):
    now = _scanned(tree)
    _hold(tree, now["clones"] + 5, now["duplicatedLines"] - 1)
    result = _run(tree, ci=False)
    assert result.returncode == 1
    assert _held(tree) == {"clones": now["clones"] + 5, "duplicatedLines": now["duplicatedLines"] - 1}


def test_a_local_run_lowers_the_ratchet_when_duplication_goes_down(tree: Path):
    now = _scanned(tree)
    _hold(tree, now["clones"] + 2, now["duplicatedLines"] + 20)
    result = _run(tree, ci=False)
    assert result.returncode == 0, result.stderr
    assert _held(tree) == now
    assert f"lowered {RATCHET}" in result.stdout


def test_ci_notes_a_drop_but_writes_nothing(tree: Path):
    now = _scanned(tree)
    _hold(tree, now["clones"] + 2, now["duplicatedLines"] + 20)
    result = _run(tree, ci=True)
    assert result.returncode == 0, result.stderr
    assert _held(tree) == {"clones": now["clones"] + 2, "duplicatedLines": now["duplicatedLines"] + 20}
    assert "duplication went down" in result.stdout


@pytest.mark.parametrize("content", ['{"clones": 1}', '{"clones": -1, "duplicatedLines": 3}', '{"clones": 1.5, "duplicatedLines": 3}'])
def test_a_malformed_ratchet_fails(tree: Path, content: str):
    (tree / RATCHET).write_text(content)
    result = _run(tree, ci=False)
    assert result.returncode == 1
    assert "needs whole-number" in result.stderr
    assert (tree / RATCHET).read_text() == content
