"""Shared JSON-store plumbing for the decisions organ (wave 224).

One implementation for the decision journal
(``data/decisions.json``) and the RFC store (``data/rfcs.json``):
a corrupt store is named and its bytes quarantined by name on the
next write, never silently emptied or overwritten; a symlinked
store (or its parent directory) is refused — owner-sovereignty /
anti-hijack, so a planted link cannot redirect the owner's record;
writes are atomic (unique tmp in the same directory, fsync,
replace) and failures raise, never swallow, so callers can roll
back partial state.  Reads create nothing.
"""
from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any

__all__ = ["StoreState", "load_store", "quarantine_store",
           "save_store", "store_symlink"]


class StoreState:
    """Load outcome for one JSON store file."""

    def __init__(self) -> None:
        self.corrupt = False
        self.symlink = False
        self.exists = False
        self.dropped_rows = 0
        self.quarantined_name: str | None = None


def store_symlink(path: str | None) -> bool:
    if not path:
        return False
    p = Path(path)
    return p.is_symlink() or p.parent.is_symlink()


def load_store(path: str | None, state: StoreState) -> Any:
    """Raw parsed JSON, or None when absent/corrupt/symlinked.

    Corrupt means: unreadable, not JSON, or not an object — named
    on ``state``, bytes left exactly where they were.
    """
    if not path:
        return None
    p = Path(path)
    state.symlink = store_symlink(path)
    state.exists = p.is_file() and not p.is_symlink()
    if state.symlink:
        return None
    if not p.exists():
        return None
    if not p.is_file():
        state.corrupt = True
        return None
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state.corrupt = True
        return None
    if not isinstance(raw, dict):
        state.corrupt = True
        return None
    return raw


def quarantine_store(path: str, state: StoreState) -> None:
    """Move damaged bytes aside by name; never delete/overwrite."""
    p = Path(path)
    stamp = time.strftime("%Y%m%d%H%M%S", time.gmtime())
    base = f"{p.name}.corrupt-{stamp}"
    target = p.parent / base
    n = 1
    while target.exists() or target.is_symlink():
        n += 1
        target = p.parent / f"{base}-{n}"
    os.replace(p, target)
    state.quarantined_name = target.name
    state.corrupt = False
    state.exists = False


def save_store(path: str | None, payload: dict[str, Any],
               state: StoreState) -> None:
    """Atomically persist ``payload``; raise on any failure.

    A symlinked store/parent is refused (PermissionError); a
    corrupt store is quarantined by name first, then the new
    state lands — damaged bytes are never silently overwritten.
    """
    if not path:
        return
    p = Path(path)
    if store_symlink(path):
        state.symlink = True
        raise PermissionError("decisions store is a symlink — refused")
    parent = p.parent
    parent.mkdir(parents=True, exist_ok=True)
    if parent.is_symlink() or p.is_symlink():
        state.symlink = True
        raise PermissionError("decisions store is a symlink — refused")
    if state.corrupt and p.exists():
        quarantine_store(path, state)
    fd, tmp = tempfile.mkstemp(dir=str(parent),
                               prefix=p.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    state.exists = True
    state.corrupt = False
    try:  # directory fsync so the rename itself is durable
        dfd = os.open(str(parent), os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError:
        pass
