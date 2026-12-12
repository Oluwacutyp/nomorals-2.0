"""Pulse-schedule adoption: the owner's durable confirmation.

:func:`confirm_routine` in :mod:`nomorals.pulses.timezone` renders the
legacy Denver-anchored schedule against the proposed owner-anchored
one and flags the slots that need confirmation — but until now that
rendering had no surface and no memory: nothing recorded whether
the owner ever confirmed anything. This module is that memory:
one small JSON file under the home (``<home>/data/pulses.json``)
holding the adopted schedule, the timezone it was adopted in, and
when it was adopted. The brain tool / chat / CLI read it back in
``status`` so the confirmation is visible, not just performed.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any

from .timezone import PROPOSED_OWNER_SCHEDULE

__all__ = ["AdoptionStore", "default_pulses_path", "record_adoption"]


def default_pulses_path(home: Path | str | None = None) -> Path:
    """The durable pulses file under a home (``<home>/data/pulses.json``)."""
    base = Path(home) if home is not None else Path.home()
    return base / "data" / "pulses.json"


def _atomic_write_text(path: Path, text: str) -> None:
    tmp = path.with_name(
        f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


class AdoptionStore:
    """One durable record: the pulse schedule the owner adopted."""

    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path is not None else None
        self._lock = threading.RLock()
        self._record: dict[str, Any] = {}
        if self.path is not None:
            self._load()

    def _load(self) -> None:
        assert self.path is not None
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(raw, dict):
            self._record = dict(raw)

    def _save(self) -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write_text(self.path, json.dumps(self._record, indent=2,
                                                 sort_keys=True))

    def record(self, schedule: dict[str, str] | None = None, *,
               owner_tz: str = "", source: str = "") -> dict[str, Any]:
        """Record an adoption of ``schedule`` (default: the proposed one)."""
        with self._lock:
            self._record = {
                "schedule": dict(schedule or PROPOSED_OWNER_SCHEDULE),
                "owner_tz": owner_tz,
                "adopted_ts": time.time(),
                "source": source or "owner confirmation",
            }
            self._save()
            return dict(self._record)

    def current(self) -> dict[str, Any]:
        """The adoption record, or {} when nothing was ever adopted."""
        return dict(self._record)


def record_adoption(home: Path | str | None = None, *,
                    schedule: dict[str, str] | None = None,
                    owner_tz: str = "", source: str = "") -> dict[str, Any]:
    """Convenience: record an adoption into the home's pulses file."""
    store = AdoptionStore(default_pulses_path(home))
    return store.record(schedule, owner_tz=owner_tz, source=source)
