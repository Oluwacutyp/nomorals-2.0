"""Tracked-pycache guard: no bytecode may be committed.

36 ``__pycache__/*.cpython-312.pyc`` files were tracked in main
despite ``.gitignore`` covering ``__pycache__/`` + ``*.py[cod]``
(chase27, main b3c8a71f); 9 more rode a direct batch in 9911fd04
before fix-forward b3c8a71f removed those. Ignore rules do not
untrack files, so this guard checks the tracked set itself:
``git ls-files`` must name no ``__pycache__`` path and no
``.pyc``/``.pyo`` file. Untracked bytecode from running the suite
is fine and never counted.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


def find_tracked_pycache(paths):
    """Return sorted tracked paths that are committed bytecode.

    Garbage input is a named refusal, never a bare empty success:
    a non-iterable or non-str entry raises TypeError naming it.
    """
    if isinstance(paths, (str, bytes)) or paths is None:
        raise TypeError(f"bad_input: paths must be an iterable of str, got {type(paths).__name__}")
    hits = []
    for path in paths:
        if not isinstance(path, str):
            raise TypeError(f"bad_input: tracked path must be str, got {type(path).__name__}: {path!r}")
        parts = path.replace("\\", "/").split("/")
        if "__pycache__" in parts or path.lower().endswith((".pyc", ".pyo")):
            hits.append(path)
    return sorted(hits)


def test_seed_fault_matcher_detects_committed_bytecode():
    seeded = [
        "nomorals/designux/__pycache__/cards.cpython-312.pyc",
        "nomorals/x/module.pyo",
        "nomorals/y/__pycache__/notes.txt",
        "nomorals/z/UPPER.PYC",
        "nomorals/clean/module.py",
        "tests/test_clean.py",
    ]
    assert find_tracked_pycache(seeded) == [
        "nomorals/designux/__pycache__/cards.cpython-312.pyc",
        "nomorals/x/module.pyo",
        "nomorals/y/__pycache__/notes.txt",
        "nomorals/z/UPPER.PYC",
    ]


def test_matcher_clean_tree_is_empty_and_garbage_refused():
    assert find_tracked_pycache(["nomorals/a.py", "tests/test_a.py", "README.md"]) == []
    with pytest.raises(TypeError, match="bad_input"):
        find_tracked_pycache("nomorals/a/__pycache__/a.pyc")
    with pytest.raises(TypeError, match="bad_input"):
        find_tracked_pycache([None])
    with pytest.raises(TypeError, match="bad_input"):
        find_tracked_pycache(None)


def test_gitignore_covers_pycache_and_bytecode():
    rules = {
        line.strip()
        for line in (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    assert "__pycache__/" in rules
    assert "*.py[cod]" in rules


def test_no_tracked_pycache_in_repo():
    if not (REPO_ROOT / ".git").exists():
        pytest.skip("no .git checkout: tracked set unknowable, guard owed in CI checkout")
    out = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-files", "-z"],
        capture_output=True, text=True, timeout=120, check=True,
    ).stdout
    tracked = [p for p in out.split("\0") if p]
    assert tracked, "git ls-files returned empty: tracked set unknown, not clean"
    hits = find_tracked_pycache(tracked)
    assert hits == [], f"tracked bytecode committed ({len(hits)}): {hits[:20]}"
