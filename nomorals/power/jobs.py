"""Power tick — the heartbeat that revives the power-aware scheduler.

The headline :class:`nomorals.power.scheduler.PowerAwareScheduler` was
tested but dead: zero external callers, so heavy work never actually
waited for good power. This module wires it into the live system:

* :func:`ensure_power_tick_job` registers a durable ``power tick``
  job on the live scheduler (same shape as the health drift job).
* :func:`run_power_tick_once` is one tick: sample the live power
  monitor, open the power scheduler over the shared database, and
  report which power classes flow, which are deferred, and what is
  waiting — including tasks that escalated past ``max_deferrals``
  (they admit on the next poll regardless of tier shed).
* :func:`shared_scheduler` is the one constructor every surface
  (brain tool, CLI, tick) uses, so all of them read the same queue,
  the same monitor config and the same backoff settings.

The tick never raises and never starts work itself: admission happens
at ``poll()`` time, when a worker claims tasks. The tick is the
watcher that proves the gate is alive and says, by name, what it is
holding back and why.
"""

from __future__ import annotations

import contextlib
import os
import threading
import time
from pathlib import Path
from typing import Any

from ..core.logging_setup import get_logger
from .config import scheduler_kwargs, tick_spec
from .monitor import PowerMonitor
from .scheduler import PowerAwareScheduler

__all__ = [
    "POWER_JOB",
    "POWER_TOOL",
    "default_db_path",
    "shared_scheduler",
    "ensure_power_tick_job",
    "run_power_tick_once",
]

_log = get_logger(__name__)

POWER_JOB = "power tick"
POWER_TOOL = "__power_tick__"

# Canonical DDL for the work queue lives in migration V5
# (nomorals.storage.migrations); this mirrors it so a scheduler built
# on a fresh Database (CLI, tests, first boot) works without running
# the full migration suite — the same gap mesh/tasks.py already fixed
# for itself. IF NOT EXISTS keeps it a no-op on migrated databases.
_WORK_QUEUE_DDL = """
CREATE TABLE IF NOT EXISTS work_queue (
    id           TEXT PRIMARY KEY,
    topic        TEXT NOT NULL,
    payload      TEXT NOT NULL DEFAULT '{}',
    priority     INTEGER NOT NULL DEFAULT 0,
    status       TEXT NOT NULL DEFAULT 'ready',
    attempts     INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 5,
    available_at REAL NOT NULL DEFAULT 0,
    lease_until  REAL NOT NULL DEFAULT 0,
    lease_owner  TEXT NOT NULL DEFAULT '',
    result       TEXT NOT NULL DEFAULT '',
    error        TEXT NOT NULL DEFAULT '',
    created_at   REAL NOT NULL,
    updated_at   REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_work_queue_ready
    ON work_queue(topic, status, priority DESC, available_at);
CREATE INDEX IF NOT EXISTS idx_work_queue_lease
    ON work_queue(status, lease_until);
"""


def default_db_path() -> str:
    """The shared database the power queue lives in."""
    home = Path(os.environ.get("NM_HOME") or Path.home() / ".nomorals")
    return str(home / "nomorals.db")


def _open_db(db: Any = None) -> Any:
    if db is not None:
        return db
    from ..storage.db import Database

    return Database(default_db_path())


_DDL_DONE: set[str] = set()
_DDL_LOCK = threading.Lock()


def _ensure_work_queue(db: Any) -> None:
    """Create work_queue once per database path per process.

    ``shared_scheduler`` is built on every tool/CLI/tick call;
    re-running the DDL script each time put a write transaction on
    the hot path for no benefit after the first.
    """
    path = getattr(db, "path", None)
    if not path:  # in-memory/duck DB: no stable identity to cache on
        try:
            db.executescript(_WORK_QUEUE_DDL)
        except Exception:  # noqa: BLE001
            pass
        return
    key = str(path)
    with _DDL_LOCK:
        if key in _DDL_DONE:
            return
        try:
            db.executescript(_WORK_QUEUE_DDL)
        except Exception:  # noqa: BLE001 - a migrated DB already has it
            pass
        _DDL_DONE.add(key)


def shared_scheduler(db: Any = None, *,
                     monitor: Any = None,
                     resources: Any = None) -> PowerAwareScheduler:
    """One PowerAwareScheduler over the shared DB, env-configured."""
    kwargs = scheduler_kwargs()
    kwargs.pop("max_deferrals")
    real_db = _open_db(db)
    # A fresh database has no work_queue table (migrations own it);
    # ensure it so dispatch/poll work on first boot, like MeshTasks.
    _ensure_work_queue(real_db)
    return PowerAwareScheduler(
        real_db, monitor=monitor, resources=resources, **kwargs)


def ensure_power_tick_job(scheduler, *, spec: str | None = None):
    """Register the durable power tick on the live scheduler.

    Mirror of the health-drift ensure: a routine tool job, one per
    scheduler, replaced when its spec goes stale. Never raises —
    scheduling is best-effort; a missing or broken scheduler yields None.
    """
    if scheduler is None:
        return None
    spec = spec or tick_spec()
    try:
        for job in (scheduler.list_jobs() or []):
            name = (job.get("name") if isinstance(job, dict)
                    else getattr(job, "name", None))
            if name != POWER_JOB:
                continue
            job_spec = (job.get("spec") if isinstance(job, dict)
                        else getattr(job, "spec", None))
            if job_spec == spec:
                return job
            with contextlib.suppress(Exception):
                job_id = (job.get("id") if isinstance(job, dict)
                          else getattr(job, "id", None))
                scheduler.remove(job_id)
            break
        return scheduler.add(POWER_JOB, spec, "tool",
                             {"tool": POWER_TOOL, "args": {}},
                             routine=True)
    except Exception:  # noqa: BLE001 - scheduling is best-effort
        return None


def run_power_tick_once(*, db: Any = None,
                        monitor: Any = None) -> dict[str, Any]:
    """One power tick: sample, open the scheduler, report the gate.

    Never raises: a broken monitor or queue is reported as a failed
    tick, not an exception — the scheduler must never die on a tick.
    """
    started = time.monotonic()
    try:
        if monitor is None:
            monitor = _live_monitor()
        status = monitor.status()
    except Exception as exc:  # noqa: BLE001 - tick reports, never raises
        return {"ok": False, "error": f"power monitor failed: {exc}",
                "elapsed_s": round(time.monotonic() - started, 3)}
    try:
        sched = shared_scheduler(db, monitor=monitor)
        stats = sched.stats()
    except Exception as exc:  # noqa: BLE001 - tick reports, never raises
        return {"ok": False, "error": f"power scheduler failed: {exc}",
                "power": status.to_dict(),
                "elapsed_s": round(time.monotonic() - started, 3)}
    flowing: list[str] = ["light"]
    if status.ok and status.degradation_level <= 1:
        flowing.append("medium")
    if status.degradation_level == 0 and not status.should_defer_heavy:
        flowing.append("heavy")
    deferred = {
        "heavy": sched.deferred_heavy_count(),
        "medium": sched.deferred_medium_count(),
    }
    try:
        from .telemetry import emit_event

        emit_event("power.tick", {
            "degradation_level": status.degradation_level,
            "flowing": flowing,
            "deferred": deferred,
            "pending": stats.get("pending", {}),
        }, source=__name__)
    except Exception:  # noqa: BLE001 - telemetry is fail-open
        pass
    return {
        "ok": True,
        "power": status.to_dict(),
        "flowing_classes": flowing,
        "deferred": deferred,
        "stats": stats,
        "hint": sched.next_window_hint(),
        "elapsed_s": round(time.monotonic() - started, 3),
    }


def _live_monitor() -> PowerMonitor:
    """A monitor with the real sampler when one is available.

    L7 callers wire the ResourceManager in as the sampler (the CLI
    does the same); without it the monitor fails open, honestly, and
    says so in its status.
    """
    try:
        from ..os.resources import ResourceManager

        return PowerMonitor(sampler=ResourceManager)
    except Exception:  # noqa: BLE001 - fail-open monitor
        return PowerMonitor()
