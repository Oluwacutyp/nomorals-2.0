"""Shared home resolution for the games JSON stores (slice 56).

Slice 55 moved the ghost-run store out of the repo tree; slice 56
moves the other six games stores the same way. They all share one
resolution order, so it lives here once instead of being copied
into six modules:

1. ``$NM_<STORE>_DIR`` when set — the explicit override.
2. A per-process temp dir while running under pytest (one
   ``tempfile.mkdtemp`` per store, cached per process, so a write
   and a later load in the same run see the same dir) — a test run
   never writes into the repo tree (or anywhere durable).
3. ``$NM_HOME/games/<store>`` in production — the data-home
   convention (``nomorals.core.paths.nm_path``) the rest of the
   runtime uses; never the repo tree. Slice 57 adds the community
   family (``family="community"``): the same order, but the
   production home is ``$NM_HOME/community/<store>`` — the
   community dir's folder, which is what those stores are.

The old repo-tree location (``nomorals/games/data/<store>``) is
read-only legacy: :func:`legacy_store_dir` gives it to the store
modules so their loads can still read it, and the first new record
for an item migrates that item into the live store. Nothing is
ever written there again.
"""

from __future__ import annotations

import os as _os
import sys as _sys
import tempfile as _tempfile
from pathlib import Path as _Path

__all__ = [
    "env_override",
    "legacy_store_dir",
    "resolve_store_dir",
    "_under_pytest",
]


def _under_pytest() -> bool:
    """True inside a pytest process (per-test env var, or pytest
    imported at all — the store must not guess wrong either way)."""
    return bool(_os.environ.get("PYTEST_CURRENT_TEST")) or "pytest" in _sys.modules


def env_override(env_var: str) -> _Path | None:
    """The explicit ``$NM_<STORE>_DIR`` override, or None."""
    raw = (_os.environ.get(env_var) or "").strip()
    if not raw:
        return None
    return _Path(_os.path.expanduser(raw))


#: Per-process temp store roots while running under pytest, one
#: per store name, created once so a write and a later load in the
#: same run see the same dir.
_PYTEST_DIRS: dict[str, _Path] = {}


def resolve_store_dir(env_var: str, subdir: str,
                      family: str = "games") -> _Path:
    """Where a games store lives.

    ``$NM_<STORE>_DIR`` wins, then a per-process temp dir under
    pytest, then ``$NM_HOME/<family>/<subdir>`` in production.
    ``family`` is ``"games"`` for the repo-tree stores (slice 56)
    and ``"community"`` for the community-family stores (slice 57:
    seasons / async games), whose production home is the community
    dir's folder, not a games folder. Never the repo tree. The
    directory is created.
    """
    override = env_override(env_var)
    if override is not None:
        p = override
    elif _under_pytest():
        if subdir not in _PYTEST_DIRS:
            _PYTEST_DIRS[subdir] = _Path(_tempfile.mkdtemp(
                prefix=f"nm-{subdir}-test-"))
        p = _PYTEST_DIRS[subdir]
    else:
        from ..core.paths import nm_path
        p = nm_path(family, subdir)
    p.mkdir(parents=True, exist_ok=True)
    return p


def legacy_store_dir(subdir: str) -> _Path:
    """The pre-slice-55/56 location under the repo tree. Read-only
    legacy — loads may read it, nothing ever writes there."""
    return _Path(__file__).resolve().parent / "data" / subdir
