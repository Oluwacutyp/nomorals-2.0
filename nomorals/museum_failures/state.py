"""Museum failures state department: store + learning.

The shared store every museum_failures specialist reads and
writes: the failure ring, ever-count, writer-lane generations,
action counters, acknowledgements, and the true-label
department-learning recorder. Persistence rides
``core.failure_store`` (owner cap, 0 = unlimited); learning is
fail-open and never breaks the ledger or its callers.
"""

from __future__ import annotations

import contextlib
import contextvars
import os
import threading
from collections import deque
from typing import Any, Iterator

from nomorals.core import failure_store as _failure_store
from nomorals.core.limits import env_limit, tail

from .model import Failure

__all__ = ["DEPARTMENT", "SPECIALISTS", "record_outcome"]

DEPARTMENT = "museum_failures"

SPECIALISTS: dict[str, dict[str, str]] = {
    "model": {
        "module": "nomorals.museum_failures.model",
        "responsibility": "Failure record, fingerprint, schema, "
                          "tolerant row coercion"},
    "state_store": {
        "module": "nomorals.museum_failures.state",
        "responsibility": "durable ring store, counters, "
                          "acknowledgements, true-label learning"},
    "writer_lane": {
        "module": "nomorals.museum_failures.writer",
        "responsibility": "coalescing background persistence "
                          "with backoff, flush barrier, "
                          "epoch-guarded prune/clear"},
    "failure_ledger": {
        "module": "nomorals.museum_failures.ledger",
        "responsibility": "record/recent/query/groups/format, "
                          "never raises, retention prune"},
    "analytics": {
        "module": "nomorals.museum_failures.analytics",
        "responsibility": "trend buckets, alert thresholds, "
                          "site/fingerprint reports, retention "
                          "planning"},
    "interchange": {
        "module": "nomorals.museum_failures.interchange",
        "responsibility": "export/import bundles with dedup, "
                          "acknowledgement workflow"},
    "pipeline_lanes": {
        "module": "nomorals.museum_failures.lanes",
        "responsibility": "parallel aggregation lanes, per-key "
                          "ordering, owner override"},
    "corporation": {
        "module": "nomorals.museum_failures.corporation",
        "responsibility": "metrics, health/status, QA gate, "
                          "standalone proof, doctor CLI"},
}

_MAX_FAILURES = 0


def _max_failures() -> int:
    """Owner ring cap, resolved live (0 = unlimited)."""
    return env_limit("NM_CORE_FAILURES_MAX_ENTRIES", _MAX_FAILURES)

_ledger: deque[Failure] = deque(maxlen=None)


_lock = threading.RLock()


_total = 0


_store = _failure_store.Store("museum")


_loaded = False

# Home this process's ledger is bound to (set on load/clear);
# a scoped surface for another home must refuse, not leak.
_bound_home: str | None = None


_generation = 0


_saved_generation = 0


_epoch = 0


_saves = 0


_save_failures = 0


_last_save_ms = 0.0


_last_save_ok = True


_writer: threading.Thread | None = None


_writer_cond = threading.Condition()


_save_lock = threading.Lock()


_counters: dict[str, dict[str, Any]] = {}


_suppressed: contextvars.ContextVar[int] = contextvars.ContextVar(
    "museum_failures_learning_suppressed", default=0)

# Writer backoff + acknowledgement state (wave-14 specialists).
_save_failure_streak = 0
_save_backoff_until = 0.0
_writer_restarts = 0
_acknowledged: dict[str, float] = {}

@contextlib.contextmanager
def _suppress_learning() -> Iterator[None]:
    """Proof probes don't teach; the proof itself records once."""
    token = _suppressed.set(_suppressed.get() + 1)
    try:
        yield
    finally:
        _suppressed.reset(token)


def _sync_mode() -> bool:
    """Owner override: synchronous write-through instead of the lane."""
    return os.environ.get(
        "NM_MUSEUM_FAILURES_SYNC", "").strip() in ("1", "true", "yes")


def _ensure_loaded() -> None:
    """Load persisted entries once per process. Caller holds ``_lock``.

    Never raises: a broken store yields an empty ledger plus the
    store's own diagnostic, not a crashed Museum caller.
    """
    global _loaded, _total, _bound_home
    if _loaded:
        return
    _loaded = True
    try:
        _bound_home = str(_failure_store.home_dir())
    except Exception:  # noqa: BLE001 - binding is best-effort here
        _bound_home = None
    try:
        entries, total = _store.load()
    except Exception:  # noqa: BLE001 - load is best-effort by contract
        entries, total = [], 0
    for row in tail(entries, _max_failures()):
        failure = Failure.from_dict(row) if isinstance(row, dict) else None
        if failure is not None:
            _ledger.append(failure)
    _total = max(_total, total, len(_ledger))


def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> dict[str, Any]:
    """Record one department outcome: local counters + shared learning."""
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
        from nomorals.core.department_learning import record_outcome as _shared

        return _shared(DEPARTMENT, action, success, detail=detail,
                       latency_ms=latency_ms, status=status)
    except Exception as exc:  # noqa: BLE001 - learning never breaks work
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "error": str(exc)}
