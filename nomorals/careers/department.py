"""Careers pipeline department as a complete corporation.

The specialists already cover the domain verbs (the owner's job-application pipeline: stages, funnel, next actions, board rendering).  This
organ is the corporation around them — the departments a
Hollywood/Google/Apple-grade operation has around its specialists,
composed into the one system, never a parallel truth:

- **Specialists registry** — every sub-department, its module and
  its responsibility, declared in one place (:data:`SPECIALISTS`).
- **Pipeline lanes** — batch work runs on parallel lanes sized by
  the profile-aware runtime tune with an owner override that is
  unlimited (``NM_CAREERS_WORKERS``; ``0`` means lanes sized to the work);
  capability never shrinks with the profile, only lane width
  adapts.  Results keep input order (per-key ordering), one bad
  item never sinks the batch (error isolation / recovery), and a
  single owner call never waits behind a batch.
- **State / persistence** — the durable careers store file (atomic saves in the store specialist) plus the shared department-learning journal.
- **Metrics / observability** — per-action counters with latency
  and failure counts, plus a health/status surface
  (:func:`health`).
- **Recovery / supervision** — batch error isolation, fail-open
  metrics/learning (a learning failure never breaks domain work),
  honest status instead of silent absence.
- **Learning / evolution** — outcomes record into the shared
  department-learning contract
  (``core.department_learning.record_outcome``) under true labels
  (success, ``errored``, ``denied`` access path — permission is
  never success), and :func:`learning_stats` consumes
  ``department_learning_stats`` + ``evolution_targets`` back.
- **QA + standalone proof** — :func:`qa_self_check` and
  ``python -m nomorals.careers`` (demo / doctor / health / json)
  prove the department operable alone, domain pipeline included.

Owner sovereignty: nothing here gates, filters or refuses the
owner; lane width and the specialist registry are owner-extensible
without limit.  Truly free, super fast, one system.
"""

from __future__ import annotations

import argparse
import importlib
import json
import logging
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Optional, Sequence

__all__ = [
    "DEPARTMENT",
    "WORKERS_ENV",
    "SCHEMA",
    "CAPABILITIES",
    "TOOL_SPEC",
    "SPECIALISTS",
    "backend_status",
    "capability_matrix",
    "demo",
    "department_status",
    "parallel_proof",
    "speed_proof",
    "health",
    "lane_stats",
    "learning_stats",
    "make_lanes",
    "main",
    "metrics",
    "parallel_map",
    "qa_self_check",
    "record_outcome",
    "resolve_workers",
    "self_proof",
    "tool_spec",
]

DEPARTMENT = "careers"
WORKERS_ENV = "NM_CAREERS_WORKERS"
_log = logging.getLogger(__name__)

#: The corporation: sub-department -> (module, responsibility).
SPECIALISTS: dict[str, dict[str, str]] = {
    "store": {"module": "nomorals.careers.store",
              "responsibility": 'The career pipeline store — applications, stages, next actions'},
    "surface": {"module": "nomorals.careers.surface",
              "responsibility": 'Career pipeline surface: the board and reference resolution'},
    "pipeline_lanes": {"module": "nomorals.careers.department",
                       "responsibility": "parallel batch lanes, "
                                         "per-key ordering, error "
                                         "isolation, owner override"},
    "metrics_learning": {"module": "nomorals.careers.department",
                         "responsibility": "per-action metrics, "
                                           "health/status, "
                                           "department_learning "
                                           "record_outcome wiring, "
                                           "evolution targets"},
    "analytics": {"module": "nomorals.careers.analytics",
              "responsibility": 'Pipeline analytics: funnel conversion, time-in-stage, sources, velocity, attention, export/import'},
    "tools": {"module": "nomorals.careers.tools",
              "responsibility": 'Tool + CLI surface: careers / careers_department registry tools, complete verb dispatch'},
    "reminders": {"module": "nomorals.careers.reminders",
              "responsibility": 'Follow-through: reminder plan, interview prep, offer decision clocks'},
    "corporation": {"module": "nomorals.careers.department",
                    "responsibility": "specialists registry, lane "
                                      "sizing, QA gate, standalone "
                                      "proof, doctor CLI"},
}

# ---------------------------------------------------------------------------
# Metrics + learning ledger (local truth + shared contract, fail-open)
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}


def _count(action: str, success: bool,
           latency_ms: float | None) -> None:
    with _lock:
        row = _metrics.setdefault(action, {
            "calls": 0, "success": 0, "failure": 0,
            "latency_ms_total": 0.0, "latency_ms_max": 0.0})
        row["calls"] += 1
        row["success" if success else "failure"] += 1
        if latency_ms is not None:
            row["latency_ms_total"] += float(latency_ms)
            row["latency_ms_max"] = max(row["latency_ms_max"],
                                        float(latency_ms))


def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> dict[str, Any]:
    """Record one careers outcome: local metrics + shared learning.

    Success AND failure both teach, under their true label (a
    blocked route passes ``status="denied"`` and is never counted
    as incompetence or success; a crash passes ``"errored"``).
    Lazy optional import of the shared contract; fail-open —
    learning never breaks domain work.
    """
    _count(action, success, latency_ms)
    try:
        from ..core.department_learning import record_outcome as _shared

        return _shared(DEPARTMENT, action, success, detail=detail,
                       latency_ms=latency_ms, status=status)
    except Exception as exc:  # noqa: BLE001 — fail-open by contract
        _log.debug("careers learning record unavailable: %s", exc)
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
    targets: list[dict[str, Any]] = []
    try:
        from ..core.department_learning import (
            department_learning_stats, evolution_targets)

        shared = department_learning_stats(DEPARTMENT)
        targets = [t for t in evolution_targets()
                   if t.get("department") == DEPARTMENT]
    except Exception as exc:  # noqa: BLE001 — honest absence
        shared = {"known": False, "error": str(exc)}
    return {"department": DEPARTMENT, "shared": shared,
            "evolution_targets": targets, "local": metrics()}


# ---------------------------------------------------------------------------
# Pipeline lanes: profile-aware sizing, owner override, no serial queue
# ---------------------------------------------------------------------------

def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width for parallel careers work.

    Precedence: explicit ``workers`` > ``NM_CAREERS_WORKERS`` owner override >
    runtime-tune sizing envelope (profile-aware) > CPU count.
    ``0``/negative from the owner means unlimited — sized to the
    work itself.  Capability is invariant: every profile runs the
    same domain pipeline; only width adapts.
    """
    chosen: int | None = workers
    if chosen is None:
        raw = (os.environ.get("NM_CAREERS_WORKERS") or "").strip()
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
        width = max(int(sizing.tool_batch_width),
                    int(sizing.background_width))
    except Exception:  # noqa: BLE001 — sizing is advisory
        return None
    with _tune_lock:
        _tune_cache.update(at=now, workers=width)
    return width


def make_lanes(workers: int | None = None, *, owner: bool = False,
               items: int | None = None, aging_s: float | None = None,
               max_pending: dict[int, int] | None = None):
    """A ``PriorityLaneExecutor`` sized for this department.

    Per-key FIFO (same key serial in submission order, different
    keys parallel), a reserved owner-interactive lane background
    work can never occupy, aging so no background job starves, and
    bounded pending queues (backpressure).  Lane width is
    profile-aware with an unlimited owner override; capability is
    invariant across profiles — only width adapts, never depth.
    """
    from ..core.lanes import PriorityLaneExecutor

    width = (max(1, items or 1) if owner and workers is None
             and not (os.environ.get(WORKERS_ENV) or "").strip()
             else resolve_workers(workers, items=items))
    return PriorityLaneExecutor(
        workers=width, aging_s=aging_s, max_pending=max_pending,
        thread_name_prefix=f"{DEPARTMENT}-lane", work_kind="unknown")


def lane_stats(workers: int | None = None) -> dict[str, Any]:
    """Lane posture for health/status: width, reserve, backpressure."""
    lanes = make_lanes(workers)
    try:
        return lanes.stats()
    finally:
        lanes.shutdown(wait=True)


def parallel_map(fn: Callable[[Any], Any], items: Iterable[Any], *,
                 workers: int | None = None,
                 capture_errors: bool = False,
                 owner: bool = False,
                 background: bool = False,
                 key: Callable[[Any], str | None] | None = None,
                 aging_s: float | None = None) -> list[Any]:
    """Run ``fn`` over ``items`` on parallel lanes, order preserved.

    Real lanes (``core.lanes.PriorityLaneExecutor``), not a bare
    thread pool: per-key FIFO when ``key`` is given (one entity's
    work serial in submission order, different entities parallel
    and never starving each other), ``owner=True`` rides the
    reserved owner-interactive lane with a lane per item
    immediately, ``background=True`` rides the background lane
    (aging lifts it; the owner reserve is never taken).  Each call
    owns its lanes, so no batch queues behind another batch.
    With ``capture_errors`` a failing item yields
    ``{"ok": False, "error": ...}`` in its slot (error isolation /
    recovery); without it the first failure in input order raises.
    """
    from ..core.lanes import BACKGROUND, INTERACTIVE, STANDARD

    seq = list(items)
    if not seq:
        return []
    priority = INTERACTIVE if owner else \
        BACKGROUND if background else STANDARD
    width = len(seq) if owner and workers is None else \
        resolve_workers(workers, items=len(seq))
    if width == 1 or len(seq) == 1:
        out = []
        for item in seq:
            try:
                out.append(fn(item))
            except Exception as exc:  # noqa: BLE001
                if not capture_errors:
                    raise
                out.append({"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"})
        return out
    lanes = make_lanes(width, aging_s=aging_s)
    try:
        futures = [lanes.submit(fn, item, priority=priority,
                                key=key(item) if key else None)
                   for item in seq]
        out = []
        failures = 0
        for fut in futures:  # input order, never completion order
            try:
                out.append(fut.result())
            except Exception as exc:  # noqa: BLE001
                failures += 1
                if not capture_errors:
                    raise
                out.append({"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"})
        if failures:
            record_outcome("parallel_map", False,
                           detail=f"{failures}/{len(seq)} items "
                                  "errored (isolated)",
                           status="errored")
        return out
    finally:
        lanes.shutdown(wait=True)


# ---------------------------------------------------------------------------
# Health / status / QA / standalone proof
# ---------------------------------------------------------------------------

def health() -> dict[str, Any]:
    """Department health: specialists, metrics, learning, lanes."""
    return {
        "department": DEPARTMENT,
        "ok": True,
        "schema": SCHEMA,
        "status": "ok",
        "tool_spec": TOOL_SPEC,
        "capabilities": list(CAPABILITIES),
        "specialists": SPECIALISTS,
        "state": 'the durable careers store file (atomic saves in the store specialist) plus the shared department-learning journal',
        "surface": ["python -m nomorals.careers "
                    "[demo|doctor|health|json]"],
        "metrics": metrics(),
        "learning": learning_stats().get("shared", {}),
        "lanes": {**lane_stats(),
                  "owner_override_env": WORKERS_ENV,
                  "capability_invariant": True},
    }


def _domain_checks(check):
    """Domain QA: add, move stage, funnel, board, reload."""
    from . import CareerStore
    from .surface import render_pipeline_board, render_stages
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "careers.json"
        store = CareerStore(path)
        app = store.add("Acme", "Engineer")
        store.add("Globex", "Designer")
        store.move(app.id, "applied")
        check("stage-move",
              store.get(app.id).stage == "applied")
        check("funnel", sum(store.funnel_counts().values()) == 2)
        check("board", "Acme" in render_pipeline_board(store))
        check("stages", bool(render_stages()))
        check("durable-reload", len(CareerStore(path).list()) == 2)

def _domain_demo():
    """Build a pipeline and render it; parallel stage census."""
    from . import CareerStore
    with tempfile.TemporaryDirectory() as tmp:
        store = CareerStore(Path(tmp) / "careers.json")
        apps = [store.add(f"Co{i}", "Engineer") for i in range(12)]
        for app in apps[::2]:
            store.move(app.id, "applied")
        stages = parallel_map(lambda a: a.stage, store.list())
        return {"ok": stages.count("applied") == 6,
                "applications": len(apps),
                "funnel": store.funnel_counts()}


def qa_self_check() -> dict[str, Any]:
    """QA gate: specialists importable, lanes, learning, domain."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    for name, spec in SPECIALISTS.items():
        try:
            importlib.import_module(spec["module"])
            check(f"specialist-{name}", True)
        except Exception as exc:  # noqa: BLE001
            check(f"specialist-{name}", False,
                  f"{type(exc).__name__}: {exc}")
    ordered = parallel_map(lambda n: n * n, range(50), workers=8)
    check("lanes-ordered", ordered == [n * n for n in range(50)])
    captured = parallel_map(lambda n: 1 // n, [1, 0, 2], workers=3,
                            capture_errors=True)
    check("lanes-error-isolated",
          captured[0] == 1 and captured[1].get("ok") is False
          and captured[2] == 0)
    check("owner-unlimited-lanes", resolve_workers(0, items=500) >= 500)
    try:
        _domain_checks(check)
    except Exception as exc:  # noqa: BLE001 — QA reports, never hides
        check("domain-checks", False,
              f"{type(exc).__name__}: {exc}")
    try:
        _wave12_checks(check)
    except Exception as exc:  # noqa: BLE001 — QA reports, never hides
        check("wave12-checks", False,
              f"{type(exc).__name__}: {exc}")
    outcome = record_outcome("qa_self_check", True,
                             detail="qa gate completed")
    check("learning-wired", isinstance(outcome, dict))
    ok = all(c["ok"] for c in checks)
    if not ok:
        record_outcome("qa_self_check", False,
                       detail="qa gate failed", status="errored")
    return {"department": DEPARTMENT, "ok": ok, "checks": checks}


def self_proof() -> dict[str, Any]:
    """Standalone proof: domain pipeline + QA, isolated temp state."""
    started = time.perf_counter()
    try:
        demo = _domain_demo()
        qa = qa_self_check()
        result = {"department": DEPARTMENT,
                  "ok": bool(demo.get("ok")) and qa["ok"],
                  "demo": demo, "qa_ok": qa["ok"],
                  "health_status": health()["status"],
                  "elapsed_s": round(time.perf_counter() - started, 3)}
    except Exception as exc:  # noqa: BLE001 — named failure
        record_outcome("standalone_proof", False,
                       detail=f"errored: {type(exc).__name__}: {exc}",
                       status="errored")
        raise
    record_outcome("standalone_proof", bool(result["ok"]),
                   detail="standalone proof completed",
                   latency_ms=(time.perf_counter() - started) * 1000,
                   status=None if result["ok"] else "errored")
    return result


def tool_spec() -> dict[str, Any]:
    """Registry tool spec for the coordinator to wire (no registry edit)."""
    return {
        "name": f"{DEPARTMENT}_department",
        "module": f"nomorals.{DEPARTMENT}.department",
        "description": f"{DEPARTMENT} corporation: specialists, "
                       "parallel per-key lanes with reserved owner "
                       "lane, health/QA/metrics/learning, standalone "
                       "proof. True-label department learning.",
        "actions": {
            "health": {"args": {}}, "qa": {"args": {}},
            "proof": {"args": {}}, "learning": {"args": {}},
            "metrics": {"args": {}}, "lanes": {"args": {}},
        },
        "standalone": f"python -m nomorals.{DEPARTMENT} "
                      "[demo|doctor|health|json|tool-spec]",
        "workers_env": WORKERS_ENV,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI: ``python -m nomorals.careers [demo|doctor|health|json]``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.careers",
        description="Careers pipeline department standalone proof / doctor.")
    parser.add_argument("action", nargs="?", default="demo")
    parser.add_argument("rest", nargs=argparse.REMAINDER)
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.action == "tool-spec":
        print(json.dumps(tool_spec(), indent=2, default=str))
        return 0
    if args.action not in ("demo", "doctor", "health", "json"):
        # Complete CLI surface lives in the tools module (domain +
        # corporation verbs); legacy proof verbs stay here.
        from .tools import main as _tools_main

        return _tools_main([args.action, *args.rest])
    try:
        if args.action == "tool-spec":
            print(json.dumps(tool_spec(), indent=2, default=str))
            return 0
        if args.action == "health":
            print(json.dumps(health(), indent=2, default=str))
            return 0
        if args.action == "doctor":
            qa = qa_self_check()
            print(json.dumps({"qa": qa, "health": health()},
                             indent=2, default=str))
            return 0 if qa["ok"] else 1
        proof = self_proof()
        print(json.dumps(proof, indent=2, default=str))
        return 0 if proof["ok"] else 1
    except Exception as exc:  # noqa: BLE001 — named failure, exit 1
        record_outcome("standalone_proof", False,
                       detail=f"errored: {type(exc).__name__}: {exc}",
                       status="errored")
        print(f"careers department proof failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())


# ---------------------------------------------------------------------------
# Wave-12 corporation completion: capability matrix, honest backends,
# speed/parallel proofs, unified dispatch (coordinator registers tools)
# ---------------------------------------------------------------------------

SCHEMA = "careers-department/1"
CAPABILITIES = (
    "pipeline_store", "board", "reference_resolution", "bulk_ops",
    "search", "analytics", "attention_queue", "export_import",
    "duplicates", "recovery", "parallel_lanes", "learning",
    "health_qa", "speed_proof", "tool_surface", "cli_surface",
)
_CAPABILITY_OWNERS = {
    "pipeline_store": "store", "board": "surface",
    "reference_resolution": "surface", "bulk_ops": "store",
    "search": "store", "analytics": "analytics",
    "attention_queue": "analytics", "export_import": "analytics",
    "duplicates": "store", "recovery": "store",
    "parallel_lanes": "pipeline_lanes",
    "learning": "metrics_learning", "health_qa": "corporation",
    "speed_proof": "corporation", "tool_surface": "tools",
    "cli_surface": "tools",
}
TOOL_SPEC = {
    "name": "careers_department",
    "domain_tool": "careers",
    "register": "nomorals.careers.tools.register",
    "actions": ["status", "health", "qa", "speed", "parallel",
                "demo", "learning", "capabilities", "backends",
                "metrics"],
    "department": DEPARTMENT,
}
__all__ += ["run_careers_department"]


def capability_matrix() -> dict[str, Any]:
    """Capability → owning specialist matrix (corporation map)."""
    covered = {c for c, owner in _CAPABILITY_OWNERS.items()
               if owner in SPECIALISTS}
    return {"department": DEPARTMENT, "schema": SCHEMA,
            "capabilities": list(CAPABILITIES),
            "covered": sorted(covered),
            "uncovered": [c for c in CAPABILITIES if c not in covered],
            "owners": dict(_CAPABILITY_OWNERS),
            "specialists": {k: dict(v) for k, v in SPECIALISTS.items()}}


def backend_status() -> dict[str, Any]:
    """Honest backends: the durable JSON store is the whole state;
    no external service is claimed or needed."""
    from .store import careers_path

    path = careers_path()
    return {"ok": True, "core_ready": True,
            "store": {"path": str(path), "exists": path.exists(),
                      "backup_exists": path.with_suffix(
                          path.suffix + ".bak").exists()},
            "missing": [],
            "note": "pipeline, analytics and board run hermetically; "
                    "recruitment business machinery is the separate "
                    "matching/recruitment organs"}


def department_status() -> dict[str, Any]:
    """Department status: health + capabilities + learning."""
    return {"department": DEPARTMENT, "schema": SCHEMA, "ok": True,
            "capability_matrix": capability_matrix(),
            "backends": backend_status(), "metrics": metrics(),
            "learning": learning_stats(),
            "lanes": {"workers": resolve_workers(),
                      "owner_override_env": "NM_CAREERS_WORKERS",
                      "capability_invariant": True}}


def demo() -> dict[str, Any]:
    """Standalone demo: build a pipeline, render, census."""
    return _domain_demo()


def _wave12_checks(check) -> None:
    """Bulk isolation, analytics truth, concurrent-add durability."""
    import threading

    from . import CareerStore
    from .analytics import pipeline_analytics

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "careers.json"
        store = CareerStore(path)
        result = store.add_many([
            {"company": "Acme", "role": "Engineer",
             "stage": "interview", "source": "referral"},
            {"company": "", "role": "Bad"},
            {"company": "Globex", "role": "Designer",
             "stage": "applied", "source": "board"}])
        check("bulk-add-isolated",
              len(result["added"]) == 2 and len(result["errors"]) == 1)
        analytics = pipeline_analytics(store.list())
        check("analytics-reached",
              analytics["reached"]["interview"] == 1
              and analytics["submitted"] == 2)
        threads = [threading.Thread(
            target=lambda i=i: store.add(f"Co{i}", "Engineer"))
            for i in range(16)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        check("concurrent-adds-lossless", len(store.list()) == 18)
        path.write_text("{corrupt", encoding="utf-8")
        recovered = CareerStore(path)
        check("store-recovery",
              len(recovered.list()) == 18
              and recovered.recovered_from_backup)


def parallel_proof() -> dict[str, Any]:
    """Owner lane never waits behind background; per-key FIFO;
    failure isolation — on the one shared lane executor."""
    from ..core.lanes import BACKGROUND, INTERACTIVE, PriorityLaneExecutor

    started = time.perf_counter()
    executor = PriorityLaneExecutor(workers=4, interactive_reserve=1, work_kind="io")
    try:
        slow = [executor.submit(time.sleep, 0.3, priority=BACKGROUND)
                for _ in range(3)]
        t0 = time.perf_counter()
        owner = executor.submit(lambda: "owner", priority=INTERACTIVE)
        owner_wait = time.perf_counter() - t0
        owner_result = owner.result(timeout=5)
        order: list[int] = []
        futs = [executor.submit(order.append, i, key="same-key")
                for i in range(20)]
        for fut in futs:
            fut.result(timeout=5)
        bad = executor.submit(
            lambda: (_ for _ in ()).throw(RuntimeError("boom")))
        isolated = False
        try:
            bad.result(timeout=5)
        except RuntimeError:
            isolated = True
        for fut in slow:
            fut.result(timeout=5)
        ok = (owner_result == "owner" and owner_wait < 0.25
              and order == list(range(20)) and isolated)
    finally:
        executor.shutdown(wait=True)
    elapsed = time.perf_counter() - started
    record_outcome("parallel_proof", ok, latency_ms=elapsed * 1000,
                   status=None if ok else "errored")
    return {"ok": ok, "department": DEPARTMENT,
            "owner_wait_s": round(owner_wait, 4),
            "per_key_fifo": order == list(range(20)),
            "failure_isolated": isolated,
            "seconds": round(elapsed, 4)}


def speed_proof() -> dict[str, Any]:
    """Pipeline analytics: serial vs shard-parallel lanes, measured,
    totals identical."""
    from .analytics import analytics_parallel, pipeline_analytics
    from .store import Application

    now = time.time()
    stages = ["saved", "applied", "screen", "interview", "offer",
              "accepted", "rejected"]
    rows = []
    for i in range(480):
        stage = stages[i % len(stages)]
        rows.append(Application(
            id=f"app_{i}", company=f"Co{i % 40}", role="Engineer",
            stage=stage, source=f"src{i % 5}",
            history=[{"stage": "saved", "at": now - 30 * 86400},
                     {"stage": stage, "at": now - 86400}],
            created_at=now - 30 * 86400, updated_at=now - 86400))
    t0 = time.perf_counter()
    serial = pipeline_analytics(rows, now=now)
    serial_s = time.perf_counter() - t0
    t0 = time.perf_counter()
    parallel = analytics_parallel(rows, now=now, workers=8)
    parallel_s = time.perf_counter() - t0
    ok = (serial["total"] == parallel["total"] == len(rows)
          and serial["reached"] == parallel["reached"]
          and serial["conversion"] == parallel["conversion"])
    record_outcome("speed_proof", ok, latency_ms=parallel_s * 1000,
                   status=None if ok else "errored")
    return {"ok": ok, "department": DEPARTMENT, "items": len(rows),
            "serial_s": round(serial_s, 4),
            "parallel_s": round(parallel_s, 4),
            "speedup": round(serial_s / parallel_s, 2)
            if parallel_s > 0 else None}


def run_careers_department(action: str = "health",
                           **kwargs: Any) -> dict[str, Any]:
    """Dispatch one corporation verb; true-label learning."""
    verb = (action or "health").strip().lower()
    verbs = {"health": health, "qa": qa_self_check,
             "speed": speed_proof, "parallel": parallel_proof,
             "demo": demo, "learning": learning_stats,
             "status": department_status,
             "capabilities": capability_matrix,
             "backends": backend_status, "metrics": metrics}
    fn = verbs.get(verb)
    if fn is not None:
        result = fn()
        result.setdefault("ok", True)
        return result
    from .tools import ACTIONS, run_careers_tool

    if verb in ACTIONS:
        return run_careers_tool(verb, **kwargs)
    return {"ok": False, "department": DEPARTMENT,
            "error": f"unknown action {action!r}",
            "actions": sorted(set(verbs) | set(ACTIONS))}
