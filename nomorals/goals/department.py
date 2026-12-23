"""The goals department as a complete corporation.

The specialists already cover the domain verbs — tracker + ideas
(``goals/__init__.py``), goal classes as data (``classes.py``),
measured-progress providers (``providers.py``), board/briefing
surface (``surface.py``).  This organ is the corporation around
them, composed into the one system, never a parallel truth:

- **Specialists registry** — every sub-department, module and
  responsibility declared in one place (:data:`SPECIALISTS`).
- **Pipeline lanes** — batch create / progress / check-in work runs
  on :class:`nomorals.core.lanes.PriorityLaneExecutor`: departments
  in parallel, per-goal/per-user FIFO ordering, a reserved
  owner-interactive lane that never waits behind background batches,
  aging so nothing starves, backpressure instead of silent growth.
  Lane width is profile-aware (runtime-tune sizing envelope) with an
  unlimited owner override (``NM_GOALS_WORKERS`` / ``workers=``;
  ``0`` = sized to the work).  Capability is invariant across
  profiles — only scheduling width adapts, never what goals can do.
- **Metrics / observability** — per-action counters + latencies and
  a health/status surface over the real store (counts by status and
  class, overdue, stale, integrity).
- **Recovery / supervision** — :func:`integrity_audit` finds orphan
  child rows, corrupt tag JSON, null/out-of-range progress,
  completed-state mismatches and duplicate links; :func:`repair`
  fixes them transactionally (dry-run first if asked).  A corrupt
  row never takes the whole board down (row mapping is tolerant).
- **Learning / evolution** — every batch outcome, success AND
  failure, records into the shared department-learning contract
  under its true label: errored = failure, stale goals swept =
  failure (``status="stale"``), permission is never success.
  :func:`learning_stats` consumes the shared stats + evolution
  targets so the department steers by what it learned.
- **QA + standalone proof** — :func:`qa_self_check` /
  ``python -m nomorals.goals.department`` (health / doctor / demo /
  self-test) prove the department operable alone on an isolated
  store, including a parallel-batch speed proof.

Owner sovereignty: nothing here gates, filters or refuses the
owner's goals; overrides are unlimited and every repair is
inspectable before it runs.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import contextvars
import json
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Optional, Sequence

from ..core.lanes import BACKGROUND, INTERACTIVE, STANDARD, PriorityLaneExecutor
from ..core.logging_setup import get_logger

__all__ = [
    "DEPARTMENT",
    "SPECIALISTS",
    "batch_check_in",
    "batch_create",
    "batch_update_progress",
    "goals_health",
    "integrity_audit",
    "learning_stats",
    "main",
    "metrics",
    "parallel_map",
    "qa_self_check",
    "record_outcome",
    "repair",
    "resolve_workers",
    "self_proof",
    "stale_sweep",
    "suppress_learning",
]

DEPARTMENT = "goals"
_log = get_logger(__name__)

#: The corporation: sub-department -> (module, responsibility).
SPECIALISTS: dict[str, dict[str, str]] = {
    "tracker": {"module": "nomorals.goals",
                "responsibility": "durable goals/subgoals/OKR/journal/"
                                  "links/milestones/reminders/templates"},
    "ideas": {"module": "nomorals.goals",
              "responsibility": "idea cards, ICE scoring, promotion"},
    "classes": {"module": "nomorals.goals.classes",
                "responsibility": "goal classes as data, cadences, "
                                  "provider registry"},
    "providers": {"module": "nomorals.goals.providers",
                  "responsibility": "measured progress from real stores"},
    "surface": {"module": "nomorals.goals.surface",
                "responsibility": "board, briefings, focus, snapshot"},
    "corporation": {"module": "nomorals.goals.department",
                    "responsibility": "lanes, metrics, health, recovery, "
                                      "learning, QA, standalone proof"},
}

# ---------------------------------------------------------------------------
# Metrics + learning (local truth + shared contract, fail-open)
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}
_suppressed: contextvars.ContextVar[int] = contextvars.ContextVar(
    "goals_learning_suppressed", default=0)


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
    """Record one goals outcome: local metrics + shared learning.

    Success AND failure both teach, under their true label (errored
    and stale are failure; a blocked route passes ``status="denied"``
    and grades only the access path; permission alone is never
    success).  Fail-open: learning never breaks goal work and never
    blocks the owner lane on disk.
    """
    _count(action, success, latency_ms, detail)
    if _suppressed.get():
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "suppressed": True}
    try:
        from ..core.department_learning import record_outcome as _shared

        return _shared("goals", action, success, detail=detail,
                       latency_ms=latency_ms, status=status)
    except Exception as exc:  # noqa: BLE001 — fail-open by contract
        _log.debug("goals learning record unavailable: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "error": str(exc)}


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
            "failures": sum(r["failure"] for r in actions.values())}


def learning_stats() -> dict[str, Any]:
    """Shared department-learning stats + evolution targets + local."""
    shared: dict[str, Any] = {}
    targets: Any = []
    try:
        from ..core.department_learning import (
            department_learning_stats,
            evolution_targets,
        )

        shared = department_learning_stats("goals")
        targets = evolution_targets()
    except Exception as exc:  # noqa: BLE001 — honest absence
        shared = {"known": False, "error": str(exc)}
    return {"department": DEPARTMENT, "shared": shared,
            "evolution_targets": targets, "local": metrics()}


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
    """Lane width for parallel goal work.

    Precedence: explicit ``workers`` > ``NM_GOALS_WORKERS`` owner
    override > runtime-tune sizing envelope > CPU count.  ``0`` or
    negative from the owner means unlimited — sized to the work.
    Capability never adapts; only width does.
    """
    chosen: int | None = workers
    if chosen is None:
        raw = (os.environ.get("NM_GOALS_WORKERS") or "").strip()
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
                 priority: int = STANDARD,
                 workers: int | None = None,
                 action: str = "parallel_map") -> list[dict[str, Any]]:
    """Run ``fn`` over ``items`` on priority lanes, order preserved.

    Per-key FIFO (same goal/user never overlaps itself), different
    keys in parallel, owner-interactive priority available, aging
    against starvation, failure isolation: one bad item is a failed
    result row, never a sunk batch.  Every item records its outcome
    (success True / failure False) under ``action``.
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
            record_outcome(action, False,
                           detail=f"{type(exc).__name__}: {exc}",
                           latency_ms=latency, status="errored")
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}",
                    "value": None}
        latency = (time.perf_counter() - started) * 1000.0
        record_outcome(action, True, latency_ms=latency)
        return {"ok": True, "error": "", "value": value}

    if width == 1 or len(items) == 1:
        return [_run(item) for item in items]
    with PriorityLaneExecutor(
            workers=width,
            thread_name_prefix="nm-goals", work_kind="unknown") as lanes:
        futures = [lanes.submit(_run, item, priority=priority,
                                key=key(item) if key else None)
                   for item in items]
        return [f.result() for f in futures]


def _run_coro(coro: Any) -> Any:
    """Drive one tracker coroutine on a lane thread's own loop."""
    return asyncio.run(coro)


def batch_create(tracker: Any, user_id: str,
                 specs: Sequence[dict[str, Any]], *,
                 workers: int | None = None,
                 owner: bool = False) -> list[dict[str, Any]]:
    """Create many goals in parallel (per-user key, owner lane opt-in).

    Each spec is ``GoalTracker.create`` kwargs (``title`` required).
    Results in input order; a bad spec fails alone and teaches as
    failure, the rest still land.
    """
    def _one(spec: dict[str, Any]) -> dict[str, Any]:
        goal = _run_coro(tracker.create(user_id, **dict(spec)))
        return goal.to_dict()

    # Distinct goals create in parallel; only identical titles keep
    # FIFO (a per-user key would serialise the whole batch).
    return parallel_map(
        _one, list(specs),
        key=lambda spec: f"create:{user_id}:{spec.get('title', '')}",
        priority=INTERACTIVE if owner else STANDARD,
        workers=workers, action="batch_create")


def batch_update_progress(tracker: Any,
                          items: Sequence[dict[str, Any]], *,
                          workers: int | None = None,
                          owner: bool = False) -> list[dict[str, Any]]:
    """Update many goals' progress in parallel, per-goal FIFO.

    Items: ``{"goal_id", "progress", "note"?}``.  Same goal twice in
    one batch applies in input order; different goals never wait.
    """
    def _one(item: dict[str, Any]) -> dict[str, Any]:
        _run_coro(tracker.update_progress(
            item["goal_id"], float(item["progress"]),
            note=str(item.get("note") or "")))
        return {"goal_id": item["goal_id"],
                "progress": float(item["progress"])}

    return parallel_map(
        _one, list(items),
        key=lambda i: f"goal:{i.get('goal_id')}",
        priority=INTERACTIVE if owner else STANDARD,
        workers=workers, action="batch_update_progress")


def batch_check_in(tracker: Any, items: Sequence[dict[str, Any]], *,
                   workers: int | None = None,
                   owner: bool = False) -> list[dict[str, Any]]:
    """Check in on many goals in parallel, per-goal FIFO.

    Items: ``{"goal_id", "note"?, "progress"?}``.
    """
    def _one(item: dict[str, Any]) -> dict[str, Any]:
        result = _run_coro(tracker.check_in(
            item["goal_id"], note=str(item.get("note") or ""),
            progress=item.get("progress")))
        return result if isinstance(result, dict) else {"result": result}

    return parallel_map(
        _one, list(items),
        key=lambda i: f"goal:{i.get('goal_id')}",
        priority=INTERACTIVE if owner else STANDARD,
        workers=workers, action="batch_check_in")


def stale_sweep(tracker: Any, user_id: str, *, days: float = 7.0,
                now: float | None = None) -> dict[str, Any]:
    """Surface stale active goals; each teaches as stale=failure.

    Silence is an outcome: a goal untouched past its window records
    ``status="stale"`` (failure label), never success, never ignored.
    """
    stale = _run_coro(tracker.stale_goals(user_id, days=days, now=now)) \
        if _accepts_now(tracker) else _run_coro(
            tracker.stale_goals(user_id, days=days))
    for goal in stale:
        record_outcome("goal_stale", False,
                       detail=f"goal {goal.goal_id} stale >{days}d",
                       status="stale")
    return {"user_id": user_id, "days": days, "stale": len(stale),
            "goal_ids": [g.goal_id for g in stale]}


def _accepts_now(tracker: Any) -> bool:
    import inspect

    try:
        return "now" in inspect.signature(tracker.stale_goals).parameters
    except (TypeError, ValueError):
        return False


# ---------------------------------------------------------------------------
# Recovery: integrity audit + transactional repair
# ---------------------------------------------------------------------------

_CHILD_TABLES = ("subgoals", "goal_progress_history", "goal_reminders",
                 "goal_key_results", "goal_journal", "goal_milestones")


def _table_exists(db: Any, name: str) -> bool:
    row = db.query_one(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
        (name,))
    return row is not None


def integrity_audit(db: Any) -> dict[str, Any]:
    """Audit the goals store for recoverable corruption.  Read-only.

    Finds: orphan child rows (goal deleted, children left), orphan
    links, corrupt/non-list tag JSON, null or out-of-range progress,
    completed goals with no ``completed_at``, non-completed goals
    carrying one, duplicate links.  Counts + sample ids, never raises
    on a missing table (reported, not crashed on).
    """
    audit: dict[str, Any] = {"ok": True, "orphans": {},
                             "corrupt_tags": 0, "bad_progress": 0,
                             "completed_mismatch": 0,
                             "duplicate_links": 0, "missing_tables": []}
    if not _table_exists(db, "goals"):
        audit["ok"] = False
        audit["missing_tables"].append("goals")
        return audit
    for table in _CHILD_TABLES:
        if not _table_exists(db, table):
            audit["missing_tables"].append(table)
            continue
        row = db.query_one(
            f"SELECT COUNT(*) AS n FROM {table} c "
            "LEFT JOIN goals g ON g.goal_id = c.goal_id "
            "WHERE g.goal_id IS NULL")
        audit["orphans"][table] = int(row["n"]) if row else 0
    if _table_exists(db, "goal_links"):
        row = db.query_one(
            "SELECT COUNT(*) AS n FROM goal_links l "
            "LEFT JOIN goals a ON a.goal_id = l.from_goal_id "
            "LEFT JOIN goals b ON b.goal_id = l.to_goal_id "
            "WHERE a.goal_id IS NULL OR b.goal_id IS NULL")
        audit["orphans"]["goal_links"] = int(row["n"]) if row else 0
        row = db.query_one(
            "SELECT COALESCE(SUM(n-1),0) AS n FROM ("
            "SELECT COUNT(*) AS n FROM goal_links "
            "GROUP BY from_goal_id, to_goal_id, kind HAVING n > 1)")
        audit["duplicate_links"] = int(row["n"]) if row else 0
    for row in db.query("SELECT goal_id, tags, progress, status, "
                        "completed_at FROM goals"):
        try:
            tags = json.loads(row["tags"] or "[]")
            if not isinstance(tags, list):
                audit["corrupt_tags"] += 1
        except (ValueError, TypeError):
            audit["corrupt_tags"] += 1
        progress = row["progress"]
        if progress is None or not (0.0 <= float(progress) <= 100.0):
            audit["bad_progress"] += 1
        if (row["status"] == "completed") != (row["completed_at"]
                                              is not None):
            audit["completed_mismatch"] += 1
    audit["ok"] = not (any(audit["orphans"].values())
                       or audit["corrupt_tags"] or audit["bad_progress"]
                       or audit["completed_mismatch"]
                       or audit["duplicate_links"])
    return audit


def repair(db: Any, *, dry_run: bool = False) -> dict[str, Any]:
    """Repair what :func:`integrity_audit` found, in one transaction.

    Orphans are deleted (their goal is gone; keeping them only
    poisons joins), corrupt tags reset to ``[]``, bad progress
    clamped (null -> 0), completed-state timestamps reconciled,
    duplicate links deduped keeping the earliest.  ``dry_run``
    reports without touching.  Outcome records success/failure.
    """
    before = integrity_audit(db)
    if dry_run or before["ok"]:
        record_outcome("repair", True,
                       detail="dry_run" if dry_run else "already clean")
        return {"dry_run": dry_run, "before": before,
                "after": before, "repaired": 0}
    repaired = 0
    try:
        with db.transaction():
            for table in _CHILD_TABLES:
                if _table_exists(db, table):
                    cur = db.execute(
                        f"DELETE FROM {table} WHERE goal_id NOT IN "
                        "(SELECT goal_id FROM goals)")
                    repaired += int(getattr(cur, "rowcount", 0) or 0)
            if _table_exists(db, "goal_links"):
                cur = db.execute(
                    "DELETE FROM goal_links WHERE from_goal_id NOT IN "
                    "(SELECT goal_id FROM goals) OR to_goal_id NOT IN "
                    "(SELECT goal_id FROM goals)")
                repaired += int(getattr(cur, "rowcount", 0) or 0)
                cur = db.execute(
                    "DELETE FROM goal_links WHERE rowid NOT IN ("
                    "SELECT MIN(rowid) FROM goal_links "
                    "GROUP BY from_goal_id, to_goal_id, kind)")
                repaired += int(getattr(cur, "rowcount", 0) or 0)
            for row in db.query("SELECT goal_id, tags, progress, "
                                "status, completed_at, updated_at "
                                "FROM goals"):
                updates: dict[str, Any] = {}
                try:
                    if not isinstance(json.loads(row["tags"] or "[]"),
                                      list):
                        updates["tags"] = "[]"
                except (ValueError, TypeError):
                    updates["tags"] = "[]"
                progress = row["progress"]
                if progress is None:
                    updates["progress"] = 0.0
                elif not (0.0 <= float(progress) <= 100.0):
                    updates["progress"] = max(0.0, min(100.0,
                                                       float(progress)))
                if row["status"] == "completed" \
                        and row["completed_at"] is None:
                    updates["completed_at"] = row["updated_at"]
                elif row["status"] != "completed" \
                        and row["completed_at"] is not None:
                    updates["completed_at"] = None
                if updates:
                    clause = ", ".join(f"{k} = ?" for k in updates)
                    db.execute(f"UPDATE goals SET {clause} "
                               "WHERE goal_id = ?",
                               (*updates.values(), row["goal_id"]))
                    repaired += 1
    except Exception as exc:  # noqa: BLE001 — recorded, then raised
        record_outcome("repair", False,
                       detail=f"{type(exc).__name__}: {exc}",
                       status="errored")
        raise
    after = integrity_audit(db)
    record_outcome("repair", bool(after["ok"]),
                   detail=f"repaired {repaired} row(s)")
    return {"dry_run": False, "before": before, "after": after,
            "repaired": repaired}


# ---------------------------------------------------------------------------
# Health / status / standalone proof
# ---------------------------------------------------------------------------

def goals_health(db: Any = None, *, user_id: str | None = None,
                 now: float | None = None) -> dict[str, Any]:
    """Department health: specialists, store census, integrity,
    metrics, learning, lane sizing.  Without a db, honest partial."""
    now_f = float(now if now is not None else time.time())
    health: dict[str, Any] = {
        "department": DEPARTMENT, "status": "ok",
        "specialists": SPECIALISTS, "metrics": metrics(),
        "learning": learning_stats(),
        "lanes": {"workers": resolve_workers(),
                  "owner_lane": "reserved interactive",
                  "ordering": "per-goal/per-user FIFO",
                  "aging": True, "backpressure": True},
        "store": None,
    }
    if db is None:
        health["status"] = "partial"
        health["store"] = {"known": False,
                           "reason": "no db supplied"}
        return health
    where = "WHERE user_id = ?" if user_id else ""
    params: tuple[Any, ...] = (user_id,) if user_id else ()
    by_status = {r["status"]: int(r["n"]) for r in db.query(
        f"SELECT status, COUNT(*) AS n FROM goals {where} "
        "GROUP BY status", params)} if _table_exists(db, "goals") else {}
    overdue = 0
    if _table_exists(db, "goals"):
        row = db.query_one(
            "SELECT COUNT(*) AS n FROM goals WHERE status='active' "
            "AND target_date IS NOT NULL AND target_date < ?"
            + (" AND user_id = ?" if user_id else ""),
            (now_f, *params))
        overdue = int(row["n"]) if row else 0
    audit = integrity_audit(db)
    health["store"] = {"known": True, "by_status": by_status,
                       "total": sum(by_status.values()),
                       "overdue_active": overdue, "integrity": audit}
    health["status"] = "ok" if audit["ok"] else "degraded"
    return health


def qa_self_check() -> dict[str, Any]:
    """Standalone QA: isolated store, parallel batch, recovery, export.

    No network, no credentials, temp directory only.  Returns every
    check's verdict; the caller decides the exit code.
    """
    from ..storage.db import Database
    from . import GoalTracker

    checks: dict[str, bool] = {}
    detail: dict[str, Any] = {}
    with tempfile.TemporaryDirectory(prefix="nm-goals-") as tmp:
        db = Database(str(Path(tmp) / "goals.db"))
        tracker = GoalTracker(db)
        started = time.perf_counter()
        results = batch_create(
            tracker, "owner",
            [{"title": f"goal {i}", "tags": ["qa"]} for i in range(24)],
            owner=True)
        detail["batch_create_s"] = round(time.perf_counter() - started, 3)
        checks["batch_create_all_ok"] = all(r["ok"] for r in results)
        goal_ids = [r["value"]["goal_id"] for r in results if r["ok"]]
        bad = batch_update_progress(tracker, [
            {"goal_id": goal_ids[0], "progress": 40.0},
            {"goal_id": "missing", "progress": 10.0},
            {"goal_id": goal_ids[1], "progress": 80.0}])
        checks["batch_failure_isolated"] = (
            bad[0]["ok"] and not bad[1]["ok"] and bad[2]["ok"])
        # Inject corruption, prove audit finds it and repair fixes it.
        # Raw connection (FK off by default) injects the orphan the
        # routed Database connection would rightly refuse.
        import sqlite3 as _sqlite3

        raw = _sqlite3.connect(str(Path(tmp) / "goals.db"))
        raw.execute("INSERT INTO subgoals (subgoal_id, goal_id, "
                    "title) VALUES ('orphan-1', 'gone', 'x')")
        raw.execute("UPDATE goals SET tags = '{broken', "
                    "progress = 250 WHERE goal_id = ?", (goal_ids[0],))
        raw.commit()
        raw.close()
        audit = integrity_audit(db)
        checks["audit_finds_corruption"] = not audit["ok"]
        fixed = repair(db)
        checks["repair_restores"] = bool(fixed["after"]["ok"])
        export = _run_coro(tracker.export_json("owner"))
        checks["export_complete"] = len(export["goals"]) == 24
        health = goals_health(db, user_id="owner")
        checks["health_ok"] = health["status"] == "ok"
        detail["health_total"] = health["store"]["total"]
    ok = all(checks.values())
    record_outcome("standalone_proof", ok,
                   detail=json.dumps(checks, sort_keys=True))
    if not ok:
        record_outcome("standalone_proof", False,
                       detail="qa checks failed", status="errored")
    return {"department": DEPARTMENT, "ok": ok, "checks": checks,
            "detail": detail, "metrics": metrics()}


def self_proof() -> int:
    """Run QA and print the verdict; 0 only when every check passes."""
    result = qa_self_check()
    print(json.dumps(result, indent=2, default=str))
    return 0 if result["ok"] else 1


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Standalone CLI: health / doctor / demo / self-test / json."""
    parser = argparse.ArgumentParser(
        prog="nomorals.goals.department",
        description="Goals department: health, doctor, standalone proof")
    parser.add_argument("command", nargs="?", default="self-test",
                        choices=("health", "doctor", "demo",
                                 "self-test", "json"))
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.command in ("health", "json"):
        print(json.dumps(goals_health(), indent=2, default=str))
        return 0
    return self_proof()


if __name__ == "__main__":
    raise SystemExit(main())
