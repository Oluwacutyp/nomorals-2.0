"""Archives learning department: metrics + true-label outcomes.

Per-action counters with latency/failure census, the shared
department-learning recorder (success AND failure under true
labels: errored = failure, partial = failure slice, denied =
access path, permission never success), the ``learned`` decorator
that gives every outermost surface exactly one outcome, and
learning-stats consumption (``department_learning_stats`` +
``evolution_targets``) so the department reads what it learns.
Fail-open: learning never breaks archive work.
"""

from __future__ import annotations

import contextlib
import contextvars
import functools
import logging
import threading
import time
from typing import Any, Callable

__all__ = [
    "DEPARTMENT", "learned", "learning_stats", "metrics",
    "record_outcome", "suppress_learning",
]

DEPARTMENT = "archives"

_log = logging.getLogger(__name__)


_lock = threading.Lock()


_metrics: dict[str, dict[str, Any]] = {}


_suppressed: contextvars.ContextVar[int] = contextvars.ContextVar(
    "archives_learning_suppressed", default=0)


@contextlib.contextmanager
def suppress_learning():
    """Inner calls don't double-record; the outer surface records once."""
    token = _suppressed.set(_suppressed.get() + 1)
    try:
        yield
    finally:
        _suppressed.reset(token)


def _count(action: str, success: bool, latency_ms: float | None,
           detail: str = "") -> None:
    with _lock:
        row = _metrics.setdefault(action, {
            "calls": 0, "success": 0, "failure": 0,
            "latency_ms_total": 0.0, "latency_ms_max": 0.0,
            "last_error": "", "last_success_at": 0.0,
            "last_failure_at": 0.0})
        row["calls"] += 1
        row["success" if success else "failure"] += 1
        if not success and detail:
            row["last_error"] = detail[:300]
        row["last_success_at" if success else "last_failure_at"] = \
            time.time()
        if latency_ms is not None:
            row["latency_ms_total"] += float(latency_ms)
            row["latency_ms_max"] = max(row["latency_ms_max"],
                                        float(latency_ms))


def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> dict[str, Any]:
    """Record one archives outcome: local metrics + shared learning.

    Success AND failure both teach, under their true label (a
    blocked/unsafe route passes ``status="denied"`` and is never
    counted as incompetence or success). Lazy optional import of the
    shared contract; fail-open — learning never breaks archive work.
    """
    _count(action, success, latency_ms, detail)
    if _suppressed.get():
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "suppressed": True}
    try:
        from ..core.department_learning import record_outcome as _shared

        return _shared("archives", action, success, detail=detail,
                       latency_ms=latency_ms, status=status)
    except Exception as exc:  # noqa: BLE001 — fail-open by contract
        _log.debug("archives learning record unavailable: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "error": str(exc)}


def learned(action: str, *,
            verdict: Callable[[Any], tuple[bool, str]] | None = None):
    """Decorator: one true-labelled outcome per outermost call.

    Nested department calls are suppressed (the outer surface owns
    the record, so ``create`` → ``info`` teaches once, as create).
    ``verdict`` maps a returned result to ``(success, detail)`` for
    honest-partial surfaces (a partial extraction, a verify
    mismatch, an unreadable info note are failures, not successes).
    Exceptions record failure and re-raise unchanged. Detail never
    carries arguments — passwords and paths stay out of the ledger.
    """

    def decorate(fn: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            if _suppressed.get():
                return fn(*args, **kwargs)
            started = time.perf_counter()
            try:
                with suppress_learning():
                    result = fn(*args, **kwargs)
            except Exception as exc:
                record_outcome(
                    action, False,
                    detail=f"errored: {type(exc).__name__}: {exc}"[:300],
                    latency_ms=(time.perf_counter() - started) * 1000)
                raise
            try:
                success, detail = (verdict(result) if verdict
                                   else (True, ""))
            except Exception as exc:  # verdict bug = failure, named
                record_outcome(
                    action, False,
                    detail=f"verdict errored: {type(exc).__name__}: "
                           f"{exc}"[:300],
                    latency_ms=(time.perf_counter() - started) * 1000)
                raise
            record_outcome(
                action, success, detail=detail,
                latency_ms=(time.perf_counter() - started) * 1000)
            return result

        return wrapper

    return decorate


def metrics() -> dict[str, Any]:
    """Per-action counters with mean/max latency (observability)."""
    with _lock:
        actions = {name: dict(row) for name, row in _metrics.items()}
    for row in actions.values():
        calls = row["calls"] or 1
        row["latency_ms_mean"] = round(row["latency_ms_total"] / calls, 3)
        row["latency_ms_total"] = round(row["latency_ms_total"], 3)
        row["latency_ms_max"] = round(row["latency_ms_max"], 3)
    return {"department": DEPARTMENT, "actions": actions,
            "calls": sum(r["calls"] for r in actions.values()),
            "failures": sum(r["failure"] for r in actions.values()),
            "last_success_at": max(
                (r.get("last_success_at", 0.0)
                 for r in actions.values()), default=0.0),
            "last_failure_at": max(
                (r.get("last_failure_at", 0.0)
                 for r in actions.values()), default=0.0)}


def learning_stats() -> dict[str, Any]:
    """Shared department-learning stats + evolution targets + local."""
    shared: dict[str, Any] = {}
    targets: Any = []
    try:
        from ..core.department_learning import (
            department_learning_stats,
            evolution_targets,
        )

        shared = department_learning_stats("archives")
        targets = [t for t in evolution_targets()
                   if isinstance(t, dict)
                   and t.get("department") == DEPARTMENT]
    except Exception as exc:  # noqa: BLE001 — honest absence
        shared = {"known": False, "error": str(exc)}
    return {"department": DEPARTMENT, "shared": shared,
            "evolution_targets": targets, "local": metrics()}
