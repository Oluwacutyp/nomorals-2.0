"""Tier0 promotion registry department.

Records promotions by generation with dependency declarations and
optional post-rollback verification; public records are deep
copies so callers can never mutate registry state. Re-recording
a name is a fresh generation, never a resurrection; re-recording
while a rollback is in flight is refused unless the owner forces
it. Every record outcome teaches department learning.
"""

from __future__ import annotations

import copy
import threading
import time
from collections.abc import Mapping
from typing import Any, Callable, Iterable, Optional

from . import journal, state as _s
from .journal import _emit
from .state import record_outcome

__all__ = [
    "clear_registry", "forget_promotion", "promotion_status",
    "promotions", "record_promotion",
]

def _public(record: dict[str, Any]) -> dict[str, Any]:
    """Deep-copied serializable record; callers cannot mutate state."""
    return copy.deepcopy({k: v for k, v in record.items()
                          if not k.startswith("_")})


def record_promotion(
    name: str,
    rollback_fn: Callable[[], None],
    *,
    description: str = "",
    metadata: Optional[dict[str, Any]] = None,
    depends_on: Iterable[str] = (),
    verify_rollback: Optional[Callable[[], Any]] = None,
    force: bool = False,
) -> dict[str, Any]:
    """Record (or re-record) a promotion with its rollback function.

    Re-recording a name is a fresh generation at ``active`` — a
    re-promotion after a rollback, not a resurrection.  ``depends_on``
    names promotions this one builds on (they roll back *after* this
    one).  ``verify_rollback`` runs after the rollback function; a
    false return or a raise marks the attempt ``rollback_failed``
    instead of claiming success.
    """
    if not isinstance(name, str) or not name.strip():
        raise ValueError("promotion name is required")
    if not callable(rollback_fn):
        raise TypeError("rollback_fn must be callable")
    if verify_rollback is not None and not callable(verify_rollback):
        raise TypeError("verify_rollback must be callable")
    if isinstance(depends_on, (str, bytes)):
        raise TypeError("depends_on must be an iterable of names, "
                        "not one string")
    if metadata is not None and not isinstance(metadata, Mapping):
        raise TypeError("metadata must be a mapping")
    deps = tuple(dict.fromkeys(str(d) for d in depends_on))
    if any(not d.strip() for d in deps):
        raise ValueError("depends_on names must be non-empty")
    if name in deps:
        raise ValueError(f"promotion {name!r} cannot depend on itself")
    started = time.perf_counter()
    with _s._lock:
        existing = _s._registry.get(name)
        if existing is not None \
                and existing.get("status") == "rolling_back" \
                and not force:
            raise RuntimeError(
                f"promotion {name!r} is rolling back; re-recording "
                "now would orphan the in-flight attempt "
                "(force=True is the owner override)")
        generation = _s._generations.get(name, 0) + 1
        _s._generations[name] = generation
        record: dict[str, Any] = {
            "name": name,
            "description": str(description),
            "metadata": copy.deepcopy(dict(metadata or {})),
            "depends_on": list(deps),
            "status": "active",
            "generation": generation,
            "recorded_at": time.time(),
            "rolled_back_at": None,
            "rollback_error": None,
            "rollback_attempts": 0,
            "rollback_started_at": None,
            "verified": None,
            "_rollback_fn": rollback_fn,
            "_verify_fn": verify_rollback,
            "_done": threading.Event(),
            # Probe flag rides the record: lane threads do not
            # inherit contextvars, so suppression must travel with
            # the work, not the caller's context.
            "_probe": bool(_s._suppressed.get()),
        }
        _s._registry[name] = record
        public = _public(record)
    _emit("recorded", name, generation=generation,
          detail=description, journal=not _s._journal_suppressed.get())
    record_outcome("record_promotion", True,
                   detail=f"name={name} generation={generation}",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return public


def promotions() -> list[dict[str, Any]]:
    """All recorded promotions, in record order."""
    with _s._lock:
        return [_public(r) for r in _s._registry.values()]


def promotion_status(name: str) -> Optional[dict[str, Any]]:
    """One promotion's record, or None when never recorded."""
    with _s._lock:
        record = _s._registry.get(name)
        return _public(record) if record is not None else None


def clear_registry() -> None:
    """Drop every record.  Test support only — never used in production."""
    with _s._lock:
        _s._registry.clear()
        _s._generations.clear()
    _emit("cleared", "", journal=not _s._journal_suppressed.get())


def _forget(name: str) -> None:
    """Remove one record (QA probe cleanup; not a public verb)."""
    with _s._lock:
        _s._registry.pop(name, None)


def forget_promotion(name: str) -> bool:
    """Owner verb: drop one promotion record without rolling back.

    Journaled as ``forgotten`` so recovery agrees; returns whether
    a record existed. This is abandonment, stated — never a silent
    success claim about the promotion itself.
    """
    with _s._lock:
        record = _s._registry.pop(name, None)
    if record is None:
        record_outcome("forget_promotion", False,
                       detail=f"unknown promotion {name!r}",
                       status="denied")
        return False
    _emit("forgotten", name,
          generation=int(record.get("generation") or 0),
          journal=not _s._journal_suppressed.get())
    record_outcome("forget_promotion", True, detail=f"name={name}")
    return True
