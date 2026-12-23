"""Shared corporation layer for the sources department.

The specialists — software catalogue (``software.py``), outage
watchtower (``watchtower.py``), free-learning collection
(``learning.py``) — each kept their own copy of durable-JSON
persistence, and each copy had the same failure shapes: a corrupt
store read as empty and was then overwritten (history destroyed,
silently), concurrent writers collided on one fixed ``.tmp`` name,
save failures were suppressed with no trace, and every mutation
rewrote the whole file (batch merges were O(n^2) I/O).  This organ
is the one shared store/pipeline/learning layer they compose on:

- **Durable state / recovery** — atomic writes with a unique tmp
  per writer + fsync before replace; corrupt stores are quarantined
  to ``<name>.corrupt-<ts>-<id>`` (preserved for recovery, never
  silently destroyed) and the quarantine is reported in health.
- **Pipeline lanes** — probe/refresh/search work runs on
  :class:`nomorals.core.lanes.PriorityLaneExecutor`: parallel across
  targets/entries/rungs, per-key FIFO, reserved owner-interactive
  lane, aging against starvation, backpressure.  Width is
  profile-aware with an unlimited owner override
  (``NM_SOURCES_WORKERS`` / ``workers=``; ``0`` = sized to the
  work).  Capability is invariant across profiles; only width
  adapts.
- **Metrics / observability** — per-action counters + latencies,
  save-failure and quarantine ledgers, health/status surface.
- **Learning / evolution** — outcomes record into the shared
  department-learning contract under true labels: errored = failure,
  stale = failure, a blocked route (HTTP 403/451, bot-wall) is
  ``denied`` — an access-path slice, never department incompetence
  and never success; permission alone is never success.
  :func:`learning_stats` consumes shared stats + evolution targets.

Owner sovereignty: nothing here gates or filters what the owner
watches, catalogues or learns; overrides are unlimited.
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

from ..core.lanes import INTERACTIVE, STANDARD, PriorityLaneExecutor
from ..core.logging_setup import get_logger

__all__ = [
    "DEPARTMENT",
    "atomic_json_write",
    "learning_stats",
    "metrics",
    "parallel_map",
    "read_json_store",
    "record_outcome",
    "resolve_workers",
    "store_health",
    "suppress_learning",
]

DEPARTMENT = "sources"
_log = get_logger(__name__)

# ---------------------------------------------------------------------------
# Metrics + learning (local truth + shared contract, fail-open)
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}
_recovery: dict[str, Any] = {"quarantined": [], "save_failures": 0,
                             "last_save_error": ""}
_suppressed: contextvars.ContextVar[int] = contextvars.ContextVar(
    "sources_learning_suppressed", default=0)


@contextlib.contextmanager
def suppress_learning():
    """Inner calls don't double-record; the outer surface records once."""
    token = _suppressed.set(_suppressed.get() + 1)
    try:
        yield
    finally:
        _suppressed.reset(token)


def _count(action: str, success: bool, latency_ms: float | None,
           detail: str) -> None:
    with _lock:
        row = _metrics.setdefault(action, {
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


def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> dict[str, Any]:
    """Record one sources outcome: local metrics + shared learning.

    Success AND failure both teach, under their true label (a
    blocked route passes ``status="denied"``; errored/stale are
    failure; permission is never success).  Fail-open and
    non-blocking: learning never breaks a probe or a search.
    """
    _count(action, success, latency_ms, detail)
    if _suppressed.get():
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "suppressed": True}
    try:
        from ..core.department_learning import record_outcome as _shared

        return _shared("sources", action, success, detail=detail,
                       latency_ms=latency_ms, status=status)
    except Exception as exc:  # noqa: BLE001 — fail-open by contract
        _log.debug("sources learning record unavailable: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "error": str(exc)}


def metrics() -> dict[str, Any]:
    """Per-action counters with mean/max latency (observability)."""
    with _lock:
        actions = {name: dict(row) for name, row in _metrics.items()}
        recovery = {"quarantined": list(_recovery["quarantined"]),
                    "save_failures": _recovery["save_failures"],
                    "last_save_error": _recovery["last_save_error"]}
    for row in actions.values():
        calls = row["calls"] or 1
        row["latency_ms_mean"] = round(row["latency_ms_total"] / calls, 3)
        row["latency_ms_total"] = round(row["latency_ms_total"], 3)
        row["latency_ms_max"] = round(row["latency_ms_max"], 3)
    return {"department": DEPARTMENT, "actions": actions,
            "calls": sum(r["calls"] for r in actions.values()),
            "failures": sum(r["failure"] for r in actions.values()),
            "recovery": recovery}


def learning_stats() -> dict[str, Any]:
    """Shared department-learning stats + evolution targets + local."""
    shared: dict[str, Any] = {}
    targets: Any = []
    try:
        from ..core.department_learning import (
            department_learning_stats,
            evolution_targets,
        )

        shared = department_learning_stats("sources")
        targets = evolution_targets()
    except Exception as exc:  # noqa: BLE001 — honest absence
        shared = {"known": False, "error": str(exc)}
    return {"department": DEPARTMENT, "shared": shared,
            "evolution_targets": targets, "local": metrics()}


# ---------------------------------------------------------------------------
# Durable JSON store: atomic, quarantining, honest about failure
# ---------------------------------------------------------------------------

def atomic_json_write(path: Path, payload: dict[str, Any]) -> None:
    """Write ``payload`` atomically: unique tmp, fsync, replace.

    The unique tmp name ends the concurrent-writer collision where
    two saves shared ``<name>.tmp`` and one replaced the other's
    half-written file.  Raises on failure — callers record it in
    metrics instead of suppressing it silently.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(
        f".{path.name}.tmp-{os.getpid()}-{threading.get_ident()}-"
        f"{uuid.uuid4().hex[:8]}")
    try:
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=1, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        tmp.replace(path)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink()
        with _lock:
            _recovery["save_failures"] += 1
        raise
    # Directory fsync so the rename itself survives a crash.
    with contextlib.suppress(OSError):
        dir_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)


def read_json_store(path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """Read a JSON store; quarantine corruption instead of eating it.

    Returns ``(data, recovery)``.  Missing file = empty store, no
    recovery.  Corrupt/non-dict bytes are copied to
    ``<name>.corrupt-<ts>-<id>`` beside the store (preserved for
    recovery/inspection) and reported — the old behaviour read
    empty and the next save destroyed the evidence and the history.
    """
    recovery: dict[str, Any] = {"quarantined": None, "error": ""}
    if not path.exists():
        return {}, recovery
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError(f"store is {type(raw).__name__}, not an object")
        return raw, recovery
    except Exception as exc:  # noqa: BLE001 — quarantine, never crash
        quarantine = path.with_name(
            f"{path.name}.corrupt-{int(time.time())}-"
            f"{uuid.uuid4().hex[:8]}")
        try:
            quarantine.write_bytes(path.read_bytes())
            recovery["quarantined"] = str(quarantine)
        except OSError as qexc:
            recovery["error"] = f"quarantine failed: {qexc}"
        recovery["error"] = recovery["error"] or f"{type(exc).__name__}: {exc}"
        with _lock:
            _recovery["quarantined"].append(
                {"path": str(path), "quarantine": recovery["quarantined"],
                 "error": recovery["error"], "at": time.time()})
        _log.warning("sources store %s corrupt (%s); quarantined to %s",
                     path, exc, recovery["quarantined"])
        record_outcome("store_recovery", False,
                       detail=f"{path.name}: {recovery['error']}",
                       status="errored")
        return {}, recovery


def store_health() -> dict[str, Any]:
    """Recovery ledger: quarantines + save failures (observability)."""
    with _lock:
        return {"quarantined": list(_recovery["quarantined"]),
                "save_failures": _recovery["save_failures"],
                "last_save_error": _recovery["last_save_error"]}


def note_save_error(exc: BaseException) -> None:
    """Record a save failure where health can see it."""
    with _lock:
        _recovery["last_save_error"] = f"{type(exc).__name__}: {exc}"[:300]


# ---------------------------------------------------------------------------
# Pipeline lanes: profile-aware sizing, owner override, no single-file queue
# ---------------------------------------------------------------------------

_tune_cache: dict[str, Any] = {"at": 0.0, "workers": None}
_tune_lock = threading.Lock()


def _tune_workers() -> int | None:
    """Profile-aware lane width from the runtime tune, cached 30 s."""
    now = time.monotonic()
    with _tune_lock:
        if _tune_cache["workers"] is not None \
                and now - _tune_cache["at"] < 30.0:
            return _tune_cache["workers"]
    try:
        from ..core.runtune import build_tune

        sizing = build_tune().sizing
        width = max(int(sizing.lane_workers),
                    int(sizing.tool_batch_width),
                    int(sizing.background_width))
    except Exception:  # noqa: BLE001 — sizing is advisory
        return None
    with _tune_lock:
        _tune_cache.update(at=now, workers=width)
    return width


def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width for parallel source work.

    Explicit ``workers`` > ``NM_SOURCES_WORKERS`` owner override >
    runtime-tune sizing > CPU count.  ``0``/negative = unlimited,
    sized to the work.  Capability never adapts; only width does.
    """
    chosen: int | None = workers
    if chosen is None:
        raw = (os.environ.get("NM_SOURCES_WORKERS") or "").strip()
        if raw:
            try:
                chosen = int(raw)
            except ValueError:
                chosen = None
    if chosen is None:
        chosen = _tune_workers()
    if chosen is None or chosen <= 0:
        base = max(8, (os.cpu_count() or 4) * 4)
        chosen = max(base, items or 0)
    if items is not None:
        chosen = min(chosen, max(1, items))
    return max(1, int(chosen))


def parallel_map(fn: Callable[[Any], Any], items: Sequence[Any], *,
                 key: Callable[[Any], str | None] | None = None,
                 priority: int | Callable[[Any], int] = STANDARD,
                 workers: int | None = None,
                 action: str = "parallel_map",
                 record: bool = True) -> list[dict[str, Any]]:
    """Run ``fn`` over ``items`` on priority lanes, order preserved.

    Per-key FIFO, different keys in parallel, owner-interactive
    priority (constant or per-item), aging against starvation,
    failure isolation per item.  This replaces the serial probe /
    refresh / search loops where one slow target (10 s timeout)
    starved every target behind it.
    """
    items = list(items)
    if not items:
        return []
    width = resolve_workers(workers, items=len(items))

    def _run(item: Any) -> dict[str, Any]:
        started = time.perf_counter()
        try:
            value = fn(item)
        except Exception as exc:  # noqa: BLE001 — isolation per item
            latency = (time.perf_counter() - started) * 1000.0
            if record:
                record_outcome(action, False,
                               detail=f"{type(exc).__name__}: {exc}",
                               latency_ms=latency, status="errored")
            return {"ok": False,
                    "error": f"{type(exc).__name__}: {exc}",
                    "value": None}
        latency = (time.perf_counter() - started) * 1000.0
        if record:
            record_outcome(action, True, latency_ms=latency)
        return {"ok": True, "error": "", "value": value}

    if width == 1 or len(items) == 1:
        return [_run(item) for item in items]
    with PriorityLaneExecutor(
            workers=width,
            thread_name_prefix="nm-sources", work_kind="unknown") as lanes:
        futures = [
            lanes.submit(
                _run, item,
                priority=priority(item) if callable(priority) else priority,
                key=key(item) if key else None)
            for item in items]
        return [f.result() for f in futures]
