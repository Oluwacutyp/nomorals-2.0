"""Tier0 rollback state department: registry store + learning.

The shared in-process store every tier0_rollback specialist reads
and writes: promotion registry, audit history, action counters,
journal counters, suppression context, and the true-label
department-learning recorder. Layer-0 leaf: stdlib only, never
imports upward; the shared learning organ is used only when the
composition root has already loaded it, and absence is reported
honestly. Durable state lives in the journal specialist; this
store is the live registry (rollback functions are code).
"""

from __future__ import annotations

import contextlib
import contextvars
import threading
from typing import Any, Iterator

__all__ = ["DEPARTMENT", "SPECIALISTS", "record_outcome"]

DEPARTMENT = "tier0_rollback"

SPECIALISTS: dict[str, dict[str, str]] = {
    "state_store": {
        "module": "nomorals.tier0_rollback.state",
        "responsibility": "live registry store, audit history, "
                          "action counters, true-label learning"},
    "durable_journal": {
        "module": "nomorals.tier0_rollback.journal",
        "responsibility": "append-only schema-versioned event "
                          "journal, checksum verify, compaction, "
                          "restart recovery + orphan detection"},
    "promotion_registry": {
        "module": "nomorals.tier0_rollback.registry",
        "responsibility": "record promotions by generation with "
                          "dependencies, verification, deep-copied "
                          "public records"},
    "rollback_engine": {
        "module": "nomorals.tier0_rollback.engine",
        "responsibility": "exactly-once concurrent rollback, "
                          "failed-state + retry, verify step, "
                          "cascade to dependents"},
    "batch_lanes": {
        "module": "nomorals.tier0_rollback.lanes",
        "responsibility": "dependency-wave parallel rollback_all/"
                          "rollback_many, per-item error isolation, "
                          "owner-unlimited lane override"},
    "planning": {
        "module": "nomorals.tier0_rollback.planning",
        "responsibility": "dependency graph, dry-run rollback "
                          "plan, cycle/missing-dep audit"},
    "supervision": {
        "module": "nomorals.tier0_rollback.supervision",
        "responsibility": "retry with backoff, stuck-rollback "
                          "watchdog, registry prune/export, "
                          "recovery supervision"},
    "corporation": {
        "module": "nomorals.tier0_rollback.corporation",
        "responsibility": "health/status, metrics, QA gate, "
                          "standalone proof, doctor CLI"},
    "parity_query": {
        "module": "nomorals.tier0_rollback.query",
        "responsibility": "validated paged query composition "
                          "for endpoint/CLI/plain command, "
                          "tenant+owner scoped, home-bound"},
}

_registry: dict[str, dict[str, Any]] = {}


_history: list[dict[str, Any]] = []


_lock = threading.RLock()


_journal_lock = threading.Lock()


_generations: dict[str, int] = {}


_counters: dict[str, dict[str, Any]] = {}


_journal_writes = 0


_journal_failures = 0


_suppressed: contextvars.ContextVar[int] = contextvars.ContextVar(
    "tier0_learning_suppressed", default=0)


_journal_override: contextvars.ContextVar[str | None] = \
    contextvars.ContextVar("tier0_journal_override", default=None)


_journal_suppressed: contextvars.ContextVar[int] = contextvars.ContextVar(
    "tier0_journal_suppressed", default=0)


# Home this process's registry/journal is bound to (set on first
# code-surface record or scoped query; cleared with the registry).
# A scoped surface for another home must refuse, not leak.
_bound_home: str | None = None


@contextlib.contextmanager
def _suppress_learning() -> Iterator[None]:
    """Probes pollute neither learning nor journal; QA records once."""
    token = _suppressed.set(_suppressed.get() + 1)
    jtoken = _journal_suppressed.set(_journal_suppressed.get() + 1)
    try:
        yield
    finally:
        _suppressed.reset(token)
        _journal_suppressed.reset(jtoken)


def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> dict[str, Any]:
    """True-label department learning, fail-open, never imports upward."""
    if not isinstance(action, str) or not action.strip():
        raise TypeError("action must be a non-empty string")
    if not isinstance(success, bool):
        raise TypeError("success must be a boolean")
    if not isinstance(detail, str):
        raise TypeError("detail must be a string")
    if status is not None and not isinstance(status, str):
        raise TypeError("status must be a string or None")
    if latency_ms is not None and (
            isinstance(latency_ms, bool)
            or not isinstance(latency_ms, (int, float))):
        raise TypeError("latency_ms must be a number or None")
    with _lock:
        row = _counters.setdefault(action, {
            "calls": 0, "success": 0, "failure": 0,
            "latency_ms_total": 0.0, "latency_ms_max": 0.0,
            "last_error": ""})
        row["calls"] += 1
        row["success" if success else "failure"] += 1
        if latency_ms is not None:
            row["latency_ms_total"] += float(latency_ms)
            row["latency_ms_max"] = max(row["latency_ms_max"],
                                        float(latency_ms))
        if not success and detail:
            row["last_error"] = detail[:300]
    if _suppressed.get():
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "suppressed": True}
    try:
        import sys as _sys

        _mod = _sys.modules.get("nomorals.core.department_learning")
        if _mod is None:
            return {"department": DEPARTMENT, "action": action,
                    "recorded": False,
                    "error": "learning organ not loaded (layer-0 leaf "
                             "never imports upward; composition root "
                             "loads core.department_learning)"}
        return _mod.record_outcome(DEPARTMENT, action, success,
                                   detail=detail,
                                   latency_ms=latency_ms, status=status)
    except Exception as exc:  # noqa: BLE001 - learning never breaks work
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "error": str(exc)}
