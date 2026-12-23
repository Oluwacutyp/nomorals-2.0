"""Recruitment learning/evolution adapter: every outcome teaches the system.

The shared contract lives at ``nomorals.core.department_learning``
(``record_outcome(department, action, success, *, detail="",
latency_ms=None)`` and ``department_learning_stats(department)``).
It is imported lazily and optionally: when the shared organ is
absent, not yet built, or itself failing, the recruitment keeps working
(fail-open) and this adapter's own in-process ledger still records
success AND failure outcomes so the department can see its own
failure modes, adapt, and feed evolution/benchmark review.  Nothing
here gates the owner: ``NM_DEPARTMENT_LEARNING=0`` turns recording
off entirely (owner override), and a learning failure never breaks
the operation being learned from.
"""

from __future__ import annotations

import os
import threading
import time
from collections import Counter, deque
from contextlib import contextmanager
from typing import Any, Iterator

__all__ = [
    "DEPARTMENT",
    "department_learning_stats",
    "learning_enabled",
    "record_outcome",
    "recorded",
    "reset_local_ledger",
]

DEPARTMENT = "recruitment"

_LOCK = threading.Lock()
_COUNTS: Counter = Counter()
_LATENCY_MS: Counter = Counter()
_RECENT: deque = deque(maxlen=200)
_SHARED_CACHE: Any = "unresolved"


def learning_enabled() -> bool:
    """Owner override: recording is on unless explicitly switched off."""
    return os.environ.get("NM_DEPARTMENT_LEARNING", "1").strip() not in (
        "0", "off", "false", "no")


def _shared() -> Any:
    """The shared department-learning organ, or None (lazy, optional).

    Resolved on every call while absent so an organ that lands
    mid-process (concurrent build) starts receiving outcomes without
    a restart; cached once found.
    """
    global _SHARED_CACHE
    if _SHARED_CACHE != "unresolved" and _SHARED_CACHE is not None:
        return _SHARED_CACHE
    try:
        import sys

        # Already-loaded (or test-injected) module first; otherwise
        # the explicit lazy import of the shared contract.
        department_learning = sys.modules.get(
            "nomorals.core.department_learning")
        if department_learning is None:
            from ..core import department_learning
    except Exception:  # noqa: BLE001 - optional organ, fail-open
        return None
    _SHARED_CACHE = department_learning
    return department_learning


def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: float | None = None) -> dict[str, Any]:
    """Record one recruitment outcome (success or failure) for learning.

    Forwards to the shared contract when present and always keeps
    the local ledger; returns a small receipt dict.  Never raises.
    """
    receipt: dict[str, Any] = {
        "department": DEPARTMENT, "action": str(action),
        "success": bool(success), "forwarded": False}
    if not learning_enabled():
        receipt["disabled"] = True
        return receipt
    with _LOCK:
        _COUNTS[(str(action), bool(success))] += 1
        if latency_ms is not None:
            _LATENCY_MS[str(action)] += float(latency_ms)
        _RECENT.append({
            "action": str(action), "success": bool(success),
            "detail": str(detail)[:300],
            "latency_ms": latency_ms, "at": time.time()})
    shared = _shared()
    if shared is not None:
        try:
            shared.record_outcome(
                "recruitment", str(action), bool(success),  # == DEPARTMENT
                detail=str(detail), latency_ms=latency_ms)
            receipt["forwarded"] = True
        except Exception as exc:  # noqa: BLE001 - learning never breaks work
            receipt["forward_error"] = f"{type(exc).__name__}: {exc}"
    return receipt


@contextmanager
def recorded(action: str, *, detail: str = "") -> Iterator[dict[str, Any]]:
    """Time a block and record its outcome; failures teach, then raise.

    Yields a mutable ``outcome`` dict: set ``outcome["success"] =
    False`` (and optionally ``outcome["detail"]``) for a soft
    failure that returns instead of raising (e.g. vacancy not found).
    """
    outcome: dict[str, Any] = {"success": True, "detail": detail}
    started = time.perf_counter()
    try:
        yield outcome
    except BaseException as exc:
        record_outcome(
            action, False,
            detail=f"{type(exc).__name__}: {exc}",
            latency_ms=(time.perf_counter() - started) * 1000.0)
        raise
    record_outcome(
        action, bool(outcome.get("success", True)),
        detail=str(outcome.get("detail", detail)),
        latency_ms=(time.perf_counter() - started) * 1000.0)


def department_learning_stats() -> dict[str, Any]:
    """Local ledger merged with the shared organ's stats when present.

    The feedback surface evolution reads: per-action success/failure
    counts, mean latency, recent failures (the failure digest seed),
    and whether outcomes are reaching the shared contract.
    """
    with _LOCK:
        actions: dict[str, dict[str, Any]] = {}
        for (action, success), count in _COUNTS.items():
            entry = actions.setdefault(
                action, {"success": 0, "failure": 0})
            entry["success" if success else "failure"] += count
        for action, entry in actions.items():
            total = entry["success"] + entry["failure"]
            entry["total"] = total
            entry["success_rate"] = (
                round(entry["success"] / total, 4) if total else None)
            entry["mean_latency_ms"] = (
                round(_LATENCY_MS[action] / total, 3) if total else None)
        recent_failures = [dict(r) for r in _RECENT if not r["success"]][-20:]
        totals = {
            "success": sum(e["success"] for e in actions.values()),
            "failure": sum(e["failure"] for e in actions.values()),
        }
    stats: dict[str, Any] = {
        "department": DEPARTMENT,
        "enabled": learning_enabled(),
        "totals": totals,
        "actions": actions,
        "recent_failures": recent_failures,
        "shared_organ": "absent",
    }
    shared = _shared()
    if shared is not None:
        try:
            stats["shared"] = shared.department_learning_stats("recruitment")
            stats["shared_organ"] = "connected"
        except Exception as exc:  # noqa: BLE001 - stats stay fail-open
            stats["shared_organ"] = f"error: {type(exc).__name__}: {exc}"
    return stats


def reset_local_ledger() -> None:
    """Clear the in-process ledger (tests / standalone proof)."""
    with _LOCK:
        _COUNTS.clear()
        _LATENCY_MS.clear()
        _RECENT.clear()
