"""Windows-checkout guard: no tracked filename may be illegal on Windows.

Regression: the repo once contained a tracked file named
``:memory:.migrate.lock`` — created by the migration lock when a
``Database`` was opened on ``Path(":memory:")`` (``Path != str``, so the
in-memory check missed it). ``:`` is illegal in Windows filenames, so
``git clone`` on Windows failed the ENTIRE checkout with
``error: invalid path ':memory:.migrate.lock'`` / ``fatal: unable to
checkout working tree`` — leaving ``scripts/`` and everything else
missing. It was never user error; it was this file.

This test fails if ANY tracked path contains a Windows-illegal name, so
the breakage can never come back.
"""

from __future__ import annotations

import fnmatch
import os
import re
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

# Characters illegal in a Windows filename component. "/" is the path
# separator and is checked per-component, so it is not in this set.
ILLEGAL_CHARS = set('<>:"|?*')
# Bare names Windows reserves regardless of extension (COM1..COM9, LPT1..LPT9).
RESERVED = {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)}


def illegal_components(rel_path: str) -> list[str]:
    """Return the offending components of a repo-relative path, if any."""
    bad = []
    for comp in rel_path.replace("\\", "/").split("/"):
        if not comp or comp in (".", ".."):
            continue
        if any(ch in comp for ch in ILLEGAL_CHARS):
            bad.append(comp)
        elif comp != comp.rstrip(" ."):
            bad.append(comp)  # trailing space / dot: illegal on Windows
        elif comp.split(".")[0].upper() in RESERVED:
            bad.append(comp)
    return bad


def _pattern_matches(pattern: str, rel: str, is_dir: bool) -> bool:
    """One .gitignore pattern against a repo-relative path."""
    pat = pattern.strip()
    if not pat or pat.startswith("#"):
        return False
    dir_only = pat.endswith("/")
    pat = pat.rstrip("/")
    anchored = pat.startswith("/") or "/" in pat
    pat = pat.lstrip("/")
    if not pat:
        return False
    parts = rel.split("/")
    # A pattern matching a parent directory ignores everything under
    # it; a dir-only pattern matches directories (and their trees).
    candidates = ["/".join(parts[:i]) for i in range(1, len(parts))]
    candidates.append(rel)
    for cand in candidates:
        cand_is_dir = cand != rel or is_dir
        if dir_only and not cand_is_dir:
            continue
        if anchored:
            if fnmatch.fnmatchcase(cand, pat) or \
                    fnmatch.fnmatchcase(cand, pat + "/*"):
                return True
        elif fnmatch.fnmatchcase(cand.rsplit("/", 1)[-1], pat):
            return True
    return False


def _is_ignored(rel: str, is_dir: bool, patterns: list[str]) -> bool:
    ignored = False
    for pattern in patterns:
        negated = pattern.startswith("!")
        if _pattern_matches(pattern[1:] if negated else pattern,
                            rel, is_dir):
            ignored = not negated
    return ignored


def _walk_tracked(root: Path) -> list[str]:
    """Snapshot-tree scan: every file git would not ignore.

    A campaign snapshot has no usable .git, so the old fallback
    walked EVERYTHING — including runtime litter the suite itself
    created in the cwd (``MagicMock/mock.db.path/…/<MagicMock
    …>.gz``, caches, data/) — and flagged untracked junk as if it
    were a tracked Windows-illegal name (wave 71).  The scan's
    subject is tracked names; without git, the hermetic proxy is
    the tree minus what .gitignore says is never source.
    """
    patterns: list[str] = []
    ignore_file = root / ".gitignore"
    if ignore_file.is_file():
        patterns = ignore_file.read_text(
            encoding="utf-8", errors="replace").splitlines()
    found = []
    for dirpath, dirnames, filenames in os.walk(root):
        base = Path(dirpath)
        kept = []
        for name in dirnames:
            if name == ".git":
                continue
            rel = (base / name).relative_to(root).as_posix()
            if not _is_ignored(rel, True, patterns):
                kept.append(name)
        dirnames[:] = kept
        for name in filenames:
            rel = (base / name).relative_to(root).as_posix()
            if not _is_ignored(rel, False, patterns):
                found.append(rel)
    return found


def tracked_files(root: Path = REPO_ROOT) -> list[str]:
    """Tracked paths via git; hermetic walk when git cannot speak
    for THIS tree (absent, or root is a snapshot inside some other
    repo — inheriting a parent repo's index would scan the wrong
    tree entirely)."""
    try:
        top = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=root, capture_output=True, text=True,
            timeout=60, check=True)
        if Path(top.stdout.strip()).resolve() != root.resolve():
            return _walk_tracked(root)
        out = subprocess.run(
            ["git", "ls-files"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        )
        return [line for line in out.stdout.splitlines() if line.strip()]
    except (OSError, subprocess.SubprocessError):
        return _walk_tracked(root)


def test_no_windows_illegal_tracked_filenames() -> None:
    bad: dict[str, list[str]] = {}
    for rel in tracked_files():
        offenders = illegal_components(rel)
        if offenders:
            bad[rel] = offenders
    assert not bad, (
        "Windows-illegal filenames in the repo (a Windows clone cannot "
        f"check out these files at all): {bad}"
    )


def test_no_memory_migrate_lock_file() -> None:
    assert ":memory:.migrate.lock" not in tracked_files()
    assert not (REPO_ROOT / ":memory:.migrate.lock").exists()


def test_memory_database_never_creates_lock_file(tmp_path, monkeypatch) -> None:
    """Database(Path(':memory:')) is in-memory and migrate() creates no lock file.

    Regression for the exact chain that produced the illegal file:
    open_database() wraps its argument in Path() first, so a ":memory:"
    database arrived at Database.__init__ as Path(":memory:"), and
    Path(":memory:") == ":memory:" is False — the old check missed it.
    """
    from nomorals.storage.db import Database, open_database

    monkeypatch.chdir(tmp_path)

    db = Database(Path(":memory:"))
    assert db.path is None
    assert db.is_memory
    db.migrate()
    db.close()
    assert list(tmp_path.iterdir()) == []

    db2, _recovered, _backup = open_database(":memory:")
    assert db2.path is None
    assert db2.is_memory
    db2.close()
    assert list(tmp_path.iterdir()) == []
    assert not (tmp_path / ":memory:.migrate.lock").exists()


def test_migration_lock_skips_in_memory_and_unsafe_names(tmp_path, monkeypatch) -> None:
    """_migration_lock yields without touching the filesystem for :memory:."""
    from nomorals.storage.schema import MigrationRunner

    monkeypatch.chdir(tmp_path)

    class FakeDb:
        def __init__(self, path):
            self.path = path

        def execute(self, *args, **kwargs):
            return None

        def query(self, *args, **kwargs):
            return []

    for in_memory_path in (":memory:", Path(":memory:")):
        runner = MigrationRunner.__new__(MigrationRunner)
        runner.db = FakeDb(in_memory_path)
        with runner._migration_lock():
            pass
        assert list(tmp_path.iterdir()) == []

    # A path whose derived lock filename would contain ':' is also skipped.
    runner = MigrationRunner.__new__(MigrationRunner)
    runner.db = FakeDb(Path("we:ird.db"))
    with runner._migration_lock():
        pass
    assert list(tmp_path.iterdir()) == []


def test_snapshot_scan_is_hermetic_to_runtime_litter(tmp_path) -> None:
    """No .git (campaign snapshot): untracked runtime litter the
    suite created in the cwd is not scanned as tracked source, but
    a genuinely illegal source name still is."""
    (tmp_path / ".gitignore").write_text(
        "MagicMock/\ndata/\n*.gz\n__pycache__/\n", encoding="utf-8")
    litter = tmp_path / "MagicMock" / "mock.db.path" / "123" / "blobs"
    litter.mkdir(parents=True)
    (litter / "<MagicMock name='mock.db.query_one()' id='1'>.gz"
     ).write_bytes(b"x")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "bad:name.db").write_bytes(b"x")
    (tmp_path / "nomorals").mkdir()
    (tmp_path / "nomorals" / "fine.py").write_text("", encoding="utf-8")
    (tmp_path / "nomorals" / "bad:name.py").write_text(
        "", encoding="utf-8")
    scanned = tracked_files(tmp_path)
    assert "nomorals/fine.py" in scanned
    assert "nomorals/bad:name.py" in scanned  # still caught
    assert not any(s.startswith(("MagicMock/", "data/"))
                   for s in scanned), scanned


def test_mock_context_paths_create_nothing_in_cwd(tmp_path,
                                                  monkeypatch) -> None:
    """Production sibling: a MagicMock context's auto-vivified
    db.path / workspace must never be rooted into the cwd."""
    from unittest import mock

    import pytest

    from nomorals.core.antivirus import quarantine_dir_for
    from nomorals.core.errors import StorageError
    from nomorals.core.paths import real_path
    from nomorals.storage.blob import BlobStore

    monkeypatch.chdir(tmp_path)
    ctx = mock.MagicMock()
    assert real_path(ctx.db.path) is None
    assert real_path(Path(ctx.db.path)) is None
    assert real_path(ctx.workspace) is None
    assert real_path("data/blobs") == Path("data/blobs")
    assert quarantine_dir_for(ctx) is None
    with pytest.raises(StorageError):
        BlobStore(ctx.db, Path(ctx.db.path).parent / "blobs")
    with pytest.raises(StorageError):
        BlobStore(ctx.db, ctx.db.path)
    assert list(tmp_path.iterdir()) == []


def test_blob_store_mock_db_row_mints_no_mock_filename(
        tmp_path, monkeypatch) -> None:
    """A mock db answering query_one with auto-vivified fields is
    'no row', never a dedup hit named after the mock repr."""
    from unittest import mock

    from nomorals.storage.blob import BlobStore

    monkeypatch.chdir(tmp_path)
    store = BlobStore(mock.MagicMock(), tmp_path / "blobs")
    info = store.put_bytes(b"hello blob", mime="text/plain")
    assert info.sha256 and len(info.sha256) == 64
    names = [p.name for p in (tmp_path / "blobs").rglob("*")]
    assert not any("MagicMock" in n for n in names), names
    assert not (tmp_path / "MagicMock").exists()
