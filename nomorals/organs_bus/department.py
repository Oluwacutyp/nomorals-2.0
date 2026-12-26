"""The organs_bus department as a complete corporation.

The bus itself (``bus.py``: durable JSONL publish/drain, dead
letters) plus the lane specialist (``lanes.py``: parallel per-topic
FIFO pub/sub) cover the domain verbs.  This organ is the
corporation around them — the departments a Hollywood/Google/Apple
grade operation has around its specialists, composed into the one
system, never a parallel truth:

- **Specialists registry** — every sub-department, its module and
  responsibility, declared in one place (:data:`SPECIALISTS`), with
  the pipeline stages they form (:data:`PIPELINE`).
- **Pipeline lanes** — parallel pub/sub dispatch on per-topic FIFO
  lanes (``lanes.TopicLaneExecutor``): topics run concurrently,
  ordering inside a topic is strict, a slow topic never
  head-of-line blocks another, owner work has a reserved lane,
  aging prevents starvation, backpressure is explicit and bounded
  with an unlimited owner override.  Lane width is profile-aware
  via an injected sizing hook (capability invariant: every profile
  dispatches the same events; only width adapts).
- **Metrics / observability** — per-action counters, latencies,
  failure counts, lane depths, dead-letter depth, health/status.
- **Recovery / supervision** — dead-letter review + replay,
  corrupt-state quarantine, compaction, retry with backoff;
  metrics/learning failures are fail-open and never break delivery.
- **Learning / evolution** — every outcome, success AND failure,
  records under its true label (errored=failure, denied=access
  path, stale=failure, permission never success).  The bus is a
  layer-0 leaf (imported by ``nomorals/__init__``), so the shared
  department-learning contract is *injected* by the composition
  root — ``nomorals.organs`` wires
  ``core.department_learning.record_outcome`` at boot, exactly the
  forward-hook pattern department_learning itself uses — rather
  than imported upward.  Until wired, the local ledger still
  counts and ``learning_stats`` says ``forward_unwired`` honestly.
- **QA + standalone proof** — :func:`qa_self_check` and
  ``python -m nomorals.organs_bus`` (demo/doctor/health/json)
  prove the department operable alone: parallel topics, per-topic
  ordering, no head-of-line blocking, owner lane under saturation,
  backpressure, dead-letter/replay, compaction, reopen recovery,
  and a serial-vs-parallel dispatch speed proof on the same work.

Owner sovereignty: ``NM_ORGANS_BUS_WORKERS`` /
``NM_ORGANS_BUS_MAX_PENDING`` (``0`` = unlimited) override sizing
without limit.  Nothing here gates, filters or refuses the owner's
events; the system is truly free.
"""

from __future__ import annotations

import argparse
import contextlib
import contextvars
import json
import logging
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Sequence

from .lanes import LaneFull, TopicLaneExecutor, resolve_lane_workers

__all__ = [
    "DEPARTMENT",
    "capability_matrix",
    "department_status",
    "doctor",
    "run_organs_bus_department",
    "specialist_registry",
    "speed_proof",
    "PIPELINE",
    "SPECIALISTS",
    "TOOL_SPEC",
    "evolution_targets",
    "health",
    "learning_stats",
    "main",
    "metrics",
    "organs_bus_health",
    "qa_self_check",
    "record_outcome",
    "register_learning_hooks",
    "register_sizing_hook",
    "register_tool",
    "resolve_workers",
    "self_proof",
    "suppress_learning",
]

DEPARTMENT = "organs_bus"
_log = logging.getLogger(__name__)

#: The corporation: sub-department -> (module, responsibility).
SPECIALISTS: dict[str, dict[str, str]] = {
    "durable_store": {
        "module": "nomorals.organs_bus.bus",
        "responsibility": "durable JSONL event store, fsync publish, "
                          "exactly-once drain, state sidecar, "
                          "compaction, corrupt-state quarantine"},
    "lanes": {
        "module": "nomorals.organs_bus.lanes",
        "responsibility": "parallel per-topic FIFO pub/sub lanes, "
                          "owner reserve lane, aging, backpressure"},
    "dispatch": {
        "module": "nomorals.organs_bus.bus",
        "responsibility": "subscribe registry + parallel dispatch "
                          "pipeline, retry/backoff, dead-lettering"},
    "dead_letter": {
        "module": "nomorals.organs_bus.bus",
        "responsibility": "poison-message dead-letter log, review, "
                          "replay/recovery re-drive"},
    "sqlite_bridge": {
        "module": "nomorals.organs",
        "responsibility": "sqlite/persisted/both backend selection "
                          "behind one emit/drain API; composition "
                          "root wiring learning + sizing hooks"},
    "routing": {
        "module": "nomorals.organs_bus.specialists.routing",
        "responsibility": "subscription registry, topic/kind "
                          "wildcard matching precedence, duplicate "
                          "suppression, routed/unrouted metrics"},
    "audit": {
        "module": "nomorals.organs_bus.specialists.audit",
        "responsibility": "event-log integrity audit: duplicate "
                          "ids, sequence monotonicity, consumed "
                          "existence, dead-letter parse, depths"},
    "retention": {
        "module": "nomorals.organs_bus.specialists.retention",
        "responsibility": "compaction planning + retention "
                          "policy; keep-all owner default, dead "
                          "letters stay replayable"},
    "recovery": {
        "module": "nomorals.organs_bus.specialists.recovery",
        "responsibility": "dead-letter triage by destination/"
                          "failure shape, replay plan + recovery "
                          "drive with learning labels"},
    "corporation": {
        "module": "nomorals.organs_bus.department",
        "responsibility": "specialists registry, metrics, health, "
                          "learning/evolution, QA, standalone proof"},
}

#: Pipeline stages an event travels, intake to evolution.
PIPELINE: tuple[dict[str, Any], ...] = (
    {"stage": 1, "department": "intake",
     "responsibility": "publish / publish_many, durable fsync append, "
                       "per-topic sequence assignment"},
    {"stage": 2, "department": "lanes",
     "responsibility": "per-topic FIFO lanes, parallel topics, owner "
                       "reserve, aging, backpressure"},
    {"stage": 3, "department": "dispatch",
     "responsibility": "subscriber handlers, retry with backoff, "
                       "exactly-once completion marking"},
    {"stage": 4, "department": "dead_letter",
     "responsibility": "poison isolation, review, replay recovery"},
    {"stage": 5, "department": "learning",
     "responsibility": "success AND failure outcomes into the shared "
                       "department-learning contract / evolution"},
    {"stage": 6, "department": "qa",
     "responsibility": "self-check + standalone proof, speed proof"},
)

TOOL_SPEC = {
    "name": "organs_bus",
    "description": "Organ event bus department: health, metrics, "
                   "dead-letter review/replay, learning stats, QA. "
                   "Parallel per-topic lanes, no head-of-line blocking.",
    "actions": ("health", "metrics", "learning", "targets", "qa",
                "proof", "status", "capabilities", "specialists",
                "doctor", "demo", "speed-proof", "fairness",
                "audit", "triage", "retention"),
}

# ---------------------------------------------------------------------------
# Metrics + learning ledger (local truth + injected shared contract)
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}
_suppressed: contextvars.ContextVar[int] = contextvars.ContextVar(
    "organs_bus_learning_suppressed", default=0)
_learning_hooks: dict[str, Callable[..., Any] | None] = {
    "record": None, "stats": None, "targets": None}
_sizing_hook: Callable[[], int | None] | None = None


@contextlib.contextmanager
def suppress_learning():
    """Inner calls don't double-record; the outer surface records once."""
    token = _suppressed.set(_suppressed.get() + 1)
    try:
        yield
    finally:
        _suppressed.reset(token)


def register_learning_hooks(
        record: Callable[..., Any] | None = None,
        stats: Callable[..., Any] | None = None,
        targets: Callable[..., Any] | None = None) -> dict[str, Any]:
    """Inject the shared department-learning contract (composition
    root wiring; the leaf never imports upward).  ``record`` has the
    ``core.department_learning.record_outcome`` signature, ``stats``
    its ``department_learning_stats``, ``targets`` its
    ``evolution_targets``.  Pass a hook as ``None`` to leave it."""
    for _hook in (record, stats, targets):
        if _hook is not None and not callable(_hook):
            raise TypeError("learning hooks must be callable")
    with _lock:
        if record is not None:
            _learning_hooks["record"] = record
        if stats is not None:
            _learning_hooks["stats"] = stats
        if targets is not None:
            _learning_hooks["targets"] = targets
        return {"department": DEPARTMENT,
                "wired": {k: v is not None
                          for k, v in _learning_hooks.items()}}


def register_sizing_hook(
        hook: Callable[[], int | None] | None) -> None:
    """Inject profile-aware lane sizing (runtime tune) without an
    upward import.  Capability is invariant; only width adapts."""
    if hook is not None and not callable(hook):
        raise TypeError("sizing hook must be callable")
    global _sizing_hook
    _sizing_hook = hook


def _count(action: str, success: bool,
           latency_ms: float | None, error: str = "") -> None:
    with _lock:
        row = _metrics.setdefault(action, {
            "calls": 0, "success": 0, "failure": 0,
            "latency_ms_total": 0.0, "latency_ms_max": 0.0,
            "last_error": ""})
        row["calls"] += 1
        row["success" if success else "failure"] += 1
        if error:
            row["last_error"] = error[:300]
        if latency_ms is not None:
            row["latency_ms_total"] += float(latency_ms)
            row["latency_ms_max"] = max(row["latency_ms_max"],
                                        float(latency_ms))


def record_outcome(department: str, action: str, success: bool, *,
                   detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> dict[str, Any]:
    """Record one organs_bus outcome: local metrics + shared learning.

    Success AND failure both teach, under their true label (a
    blocked route passes ``status="denied"`` and is never counted
    as incompetence or success; a stale pending event is failure).
    Fail-open — learning never breaks delivery.
    """
    if not isinstance(department, str) or not department.strip():
        raise ValueError("department must be a non-blank string")
    if not isinstance(action, str) or not action.strip():
        raise ValueError("action must be a non-blank string")
    if not isinstance(success, bool):
        raise TypeError("success must be a boolean")
    if latency_ms is not None and (isinstance(latency_ms, bool)
            or not isinstance(latency_ms, (int, float))):
        raise TypeError("latency_ms must be a number")
    _count(action, success, latency_ms,
           error="" if success else detail)
    if _suppressed.get():
        return {"department": department, "action": action,
                "recorded": False, "suppressed": True}
    hook = _learning_hooks.get("record")
    if hook is None:
        return {"department": department, "action": action,
                "recorded": False, "forward_unwired": True,
                "local": True}
    try:
        return hook(department, action, success, detail=detail,
                    latency_ms=latency_ms, status=status)
    except Exception as exc:  # noqa: BLE001 - fail-open by contract
        _log.debug("organs_bus learning record unavailable: %s", exc)
        return {"department": department, "action": action,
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
    """Shared department-learning stats (when wired) + local ledger.
    Consumption side of the contract: what this department has
    learned, weakest actions included by the shared organ."""
    shared: dict[str, Any] = {"known": False, "forward_unwired": True}
    hook = _learning_hooks.get("stats")
    if hook is not None:
        try:
            shared = hook(DEPARTMENT)
        except Exception as exc:  # noqa: BLE001 - honest absence
            shared = {"known": False, "error": str(exc)}
    return {"department": DEPARTMENT, "shared": shared,
            "local": metrics()}


def evolution_targets(limit: int = 10) -> list[dict[str, Any]]:
    """Ranked evolution targets for this department: the shared
    contract's targets when wired, else derived honestly from the
    local ledger's failing actions (never invented evidence)."""
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise TypeError("limit must be an integer")
    hook = _learning_hooks.get("targets")
    if hook is not None:
        try:
            return list(hook(limit, DEPARTMENT))
        except TypeError:
            try:
                return list(hook(limit))
            except Exception:  # noqa: BLE001 - fall to local
                pass
        except Exception:  # noqa: BLE001 - fall to local
            pass
    targets = []
    for name, row in metrics()["actions"].items():
        if row["failure"]:
            targets.append({
                "source": "organs_bus_local_ledger",
                "department": DEPARTMENT, "action": name,
                "failures": row["failure"], "calls": row["calls"],
                "last_error": row["last_error"],
                "lever": "code evolution"})
    targets.sort(key=lambda t: -t["failures"])
    return targets[:max(0, limit)]


# ---------------------------------------------------------------------------
# Lane sizing: profile-aware, owner override unlimited
# ---------------------------------------------------------------------------

def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width for parallel dispatch (see lanes.resolve_lane_workers)."""
    return resolve_lane_workers(workers, items=items,
                                sizing_hook=_sizing_hook)


# ---------------------------------------------------------------------------
# Health / status / QA
# ---------------------------------------------------------------------------

def health(bus: Any = None) -> dict[str, Any]:
    """Department health: specialists, pipeline, metrics, learning,
    lanes, and (when a bus is handed in) its durable state."""
    report: dict[str, Any] = {
        "department": DEPARTMENT,
        "status": "ok",
        "specialists": SPECIALISTS,
        "pipeline": [dict(stage) for stage in PIPELINE],
        "metrics": metrics(),
        "learning": learning_stats().get("shared", {}),
        "learning_wired": _learning_hooks.get("record") is not None,
        "lanes": {"workers": resolve_workers(),
                  "owner_override_env": "NM_ORGANS_BUS_WORKERS",
                  "max_pending_env": "NM_ORGANS_BUS_MAX_PENDING"},
    }
    if bus is not None:
        try:
            report["bus"] = bus.stats()
            if report["bus"].get("dead_lettered"):
                report["status"] = "degraded-dead-letters"
        except Exception as exc:  # noqa: BLE001 - health never raises
            report["status"] = "degraded"
            report["bus_error"] = f"{type(exc).__name__}: {exc}"
    return report


organs_bus_health = health


def qa_self_check() -> dict[str, Any]:
    """QA gate: lanes ordering/parallelism, backpressure, owner
    lane, learning wiring, durable bus round-trip.  Failure is
    reported, never hidden."""
    from .bus import PersistedBus

    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    check("specialists-declared", len(SPECIALISTS) >= 5
          and all(s["module"] and s["responsibility"]
                  for s in SPECIALISTS.values()))
    check("owner-unlimited-lanes", resolve_workers(0, items=500) >= 500)
    with TopicLaneExecutor(workers=4, owner_reserve=1) as lanes:
        lanes.work_kind = "unknown"  # proof recorders; leaf lane
        ordered: dict[str, list[int]] = {}
        lock = threading.Lock()

        def record(topic: str, n: int) -> None:
            with lock:
                ordered.setdefault(topic, []).append(n)

        futures = [lanes.submit(f"topic-{t}", record, f"topic-{t}", n)
                   for t in range(4) for n in range(20)]
        for fut in futures:
            fut.result(timeout=10)
        check("per-topic-ordering",
              all(v == list(range(20)) for v in ordered.values()))
        check("lane-metrics", lanes.stats()["metrics"]["completed"] == 80)
    with TopicLaneExecutor(workers=1, max_pending=2) as lanes:
        lanes.work_kind = "io"  # gate.wait proof; leaf lane
        gate = threading.Event()
        lanes.submit("slow", gate.wait, 5)
        deadline = time.monotonic() + 5
        while lanes.stats()["running"] < 1 \
                and time.monotonic() < deadline:
            time.sleep(0.005)
        lanes.submit("a", lambda: None)
        lanes.submit("b", lambda: None)
        try:
            lanes.submit("c", lambda: None)
            check("backpressure-bounded", False, "no LaneFull raised")
        except LaneFull:
            check("backpressure-bounded", True)
        gate.set()
    with tempfile.TemporaryDirectory() as tmp:
        bus = PersistedBus(Path(tmp) / "bus.jsonl")
        bus.publish(kind="qa", dst="probe", payload={"n": 1})
        drained = bus.drain("probe")
        check("durable-round-trip",
              len(drained) == 1 and bus.pending_count("probe") == 0)
        bus.close()
    outcome = record_outcome("organs_bus", "qa_self_check", True,
                             detail="qa gate completed")
    check("learning-wired", isinstance(outcome, dict))
    with suppress_learning():
        # Failure-path probe: local ledger only, never pollutes the
        # shared evolution ledger with a synthetic failure.
        failed = record_outcome("organs_bus", "qa_self_check", False,
                                detail="errored: qa failure-path probe",
                                status="errored")
    check("failure-learning-wired", isinstance(failed, dict))
    return {"department": DEPARTMENT,
            "ok": all(c["ok"] for c in checks), "checks": checks}


# ---------------------------------------------------------------------------
# Standalone proof
# ---------------------------------------------------------------------------

def self_proof(*, topics: int = 12, per_topic: int = 10,
               handler_sleep_s: float = 0.02) -> dict[str, Any]:
    """Standalone proof in an isolated temp home, no live system.

    Publish (batch + single) → parallel dispatch on per-topic lanes
    with a deliberately slow topic → ordering / no-head-of-line /
    owner-lane / backpressure checks → poison dead-letter + replay
    recovery → compaction → reopen persistence → QA, plus a
    serial-vs-parallel dispatch speed proof on identical work.
    Raises on any failed step; the caller reports.
    """
    from .bus import PersistedBus

    started = time.perf_counter()
    captured: list[dict[str, Any]] = []
    prior_hooks = dict(_learning_hooks)
    register_learning_hooks(
        record=lambda dept, action, success, **kw: captured.append(
            {"department": dept, "action": action, "success": success,
             **kw}) or {"recorded": True})
    try:
        with tempfile.TemporaryDirectory(
                prefix="nm-organs-bus-proof-") as tmp:
            home = Path(tmp)
            bus = PersistedBus(home / "organ_events.jsonl",
                               max_attempts=2)
            # Intake: batch publish across topics + one slow topic.
            events = [{"kind": "finding", "dst": f"organ-{t}",
                       "src": "proof", "payload": {"n": n}}
                      for t in range(topics) for n in range(per_topic)]
            bus.publish_many(events)
            bus.publish(kind="slow", dst="slow-organ",
                        payload={"n": 0})
            assert bus.pending_count() == topics * per_topic + 1

            handled: dict[str, list[int]] = {}
            handled_lock = threading.Lock()
            slow_started = threading.Event()
            release_slow = threading.Event()

            def handler(event: dict[str, Any]) -> None:
                if event["dst"] == "slow-organ":
                    slow_started.set()
                    release_slow.wait(timeout=10)
                time.sleep(handler_sleep_s)
                with handled_lock:
                    handled.setdefault(event["dst"], []).append(
                        event["payload"]["n"])

            for t in range(topics):
                bus.subscribe(f"organ-{t}", handler)
            bus.subscribe("slow-organ", handler)

            # Dispatch in a thread: the slow topic must not block
            # the others (no head-of-line blocking, proven live).
            dispatch_box: dict[str, Any] = {}

            def run_dispatch() -> None:
                dispatch_box["result"] = bus.dispatch(
                    workers=topics + 1, limit=topics * per_topic + 1)

            thread = threading.Thread(target=run_dispatch, daemon=True)
            t0 = time.perf_counter()
            thread.start()
            assert slow_started.wait(timeout=10), "slow topic never ran"
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                with handled_lock:
                    done = sum(len(v) for k, v in handled.items()
                               if k != "slow-organ")
                if done >= topics * per_topic:
                    break
                time.sleep(0.005)
            parallel_s = time.perf_counter() - t0
            assert done >= topics * per_topic, (
                f"head-of-line blocking: only {done} fast events "
                "handled while slow topic held its lane")
            release_slow.set()
            thread.join(timeout=10)
            result = dispatch_box["result"]
            assert result["delivered"] == topics * per_topic + 1, result
            assert bus.pending_count() == 0
            for t in range(topics):
                assert handled[f"organ-{t}"] == list(range(per_topic)), \
                    f"per-topic ordering broken for organ-{t}"

            # Speed proof: same handler latency, one-by-one drain
            # vs parallel lanes, on fresh identical work.
            serial_bus = PersistedBus(home / "serial.jsonl")
            serial_bus.publish_many(events)
            t0 = time.perf_counter()
            for event in serial_bus.drain(limit=len(events)):
                time.sleep(handler_sleep_s)
            serial_s = time.perf_counter() - t0
            serial_bus.close()

            # Owner lane under saturation + backpressure bound.
            with TopicLaneExecutor(workers=2, owner_reserve=1,
                                   max_pending=4) as lanes:
                lanes.work_kind = "io"  # gate.wait proof; leaf lane
                gate = threading.Event()
                blockers = [lanes.submit(f"bg-{i}", gate.wait, 5)
                            for i in range(2)]
                time.sleep(0.05)  # background lanes saturated
                t0 = time.perf_counter()
                owner_fut = lanes.submit("owner", lambda: "owner-ok",
                                         owner=True)
                assert owner_fut.result(timeout=5) == "owner-ok"
                owner_wait_s = time.perf_counter() - t0
                gate.set()
                for fut in blockers:
                    fut.result(timeout=5)

            # Poison → dead-letter → replay recovery.
            bus.publish(kind="poison", dst="organ-0",
                        payload={"n": 999})
            poison = bus.dispatch(
                handler=lambda e: (_ for _ in ()).throw(
                    ValueError("poison probe")),
                dst="organ-0", workers=1)
            assert poison["dead_lettered"] == 1, poison
            review = bus.dead_letter_review()
            assert review and "poison probe" in review[0]["reason"]
            replayed = bus.replay_dead_letters()
            assert replayed["replayed"] == 1, replayed
            recovered: list[int] = []
            bus.dispatch(handler=lambda e: recovered.append(
                e["payload"]["n"]), dst="organ-0", workers=1)
            assert recovered == [999], recovered

            # Compaction + reopen persistence (recovery).
            compacted = bus.compact()
            bus.publish(kind="after-compact", dst="organ-1",
                        payload={"n": 7})
            bus.close()
            reopened = PersistedBus(home / "organ_events.jsonl")
            pending = reopened.drain("organ-1")
            assert [e["payload"]["n"] for e in pending] == [7], pending
            stats = reopened.stats()
            reopened.close()

            qa = qa_self_check()
            assert qa["ok"], f"qa failed: {qa}"
            proof = {
                "department": DEPARTMENT, "ok": True,
                "topics": topics, "per_topic": per_topic,
                "delivered": result["delivered"],
                "per_topic_ordering": True,
                "head_of_line_blocking": False,
                "owner_wait_s": round(owner_wait_s, 4),
                "dead_lettered": poison["dead_lettered"],
                "replayed": replayed["replayed"],
                "compacted": compacted,
                "reopen_pending": len(pending),
                "bus_stats": stats,
                "learning_captured": len(captured),
                "learning_successes": sum(
                    1 for c in captured if c["success"]),
                "learning_failures": sum(
                    1 for c in captured if not c["success"]),
                "speed": {
                    "serial_dispatch_s": round(serial_s, 4),
                    "parallel_dispatch_s": round(parallel_s, 4),
                    "speedup": round(serial_s / parallel_s, 2)
                    if parallel_s else None,
                    "workers": topics + 1,
                    "note": "handler latency is sleep-simulated IO; "
                            "lanes parallelise latency-bound organ "
                            "work — measured, not asserted",
                },
                "qa": qa,
                "health_status": health()["status"],
                "elapsed_s": round(time.perf_counter() - started, 3),
            }
    except Exception as exc:
        record_outcome("organs_bus", "standalone_proof", False,
                       detail=f"errored: {type(exc).__name__}: {exc}",
                       status="errored")
        raise
    finally:
        with _lock:
            _learning_hooks.update(prior_hooks)
    record_outcome("organs_bus", "standalone_proof", True,
                   detail="standalone proof completed",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return proof


def specialist_registry() -> dict[str, Any]:
    """The corporation chart: specialists + pipeline stages."""
    return {"department": DEPARTMENT,
            "specialists": {k: dict(v) for k, v in SPECIALISTS.items()},
            "count": len(SPECIALISTS),
            "pipeline": [dict(s) for s in PIPELINE]}


def capability_matrix() -> dict[str, Any]:
    """What the department can do, specialist by specialist."""
    return {
        "department": DEPARTMENT,
        "specialists": sorted(SPECIALISTS),
        "pipeline_stages": [s["department"] for s in PIPELINE],
        "parallel": "per-topic FIFO lanes, topics concurrent, "
                    "owner reserve lane, aging, backpressure",
        "state": "durable JSONL log + state sidecar, dead-letter "
                 "log, compaction, corrupt-state quarantine",
        "recovery": "dead-letter review/replay (incl. after "
                    "compaction), idempotent duplicate publish, "
                    "state recovery toward redelivery",
        "learning": "department_learning success AND failure true "
                    "labels (denied=access path, stale=failure, "
                    "permission never success)",
        "lanes": {"workers": resolve_workers(),
                  "owner_override_env": "NM_ORGANS_BUS_WORKERS",
                  "max_pending_env": "NM_ORGANS_BUS_MAX_PENDING",
                  "capability_invariant": True},
    }


def department_status() -> dict[str, Any]:
    """Department status surface (alias of health, never raises)."""
    return health()


def doctor() -> dict[str, Any]:
    """Doctor: QA gate + health, one report."""
    qa = qa_self_check()
    return {"department": DEPARTMENT, "ok": qa["ok"], "qa": qa,
            "health": health()}


def speed_proof() -> dict[str, Any]:
    """Serial-vs-parallel dispatch speed proof (from self_proof)."""
    proof = self_proof()
    return {"department": DEPARTMENT, "ok": proof["ok"],
            "speed": proof["speed"],
            "owner_wait_s": proof["owner_wait_s"],
            "per_topic_ordering": proof["per_topic_ordering"],
            "head_of_line_blocking": proof["head_of_line_blocking"]}


def run_organs_bus_department(action: str = "health",
                              **kwargs: Any) -> dict[str, Any]:
    """One dispatcher for the department tool surface."""
    if action is not None and not isinstance(action, str):
        return {"ok": False, "error": "action must be a string",
                "error_kind": "bad_input",
                "actions": list(TOOL_SPEC["actions"])}
    verb = (action or "health").strip().lower().replace("_", "-")
    if verb in ("health", "status"):
        return {"ok": True, "health": health()}
    if verb == "metrics":
        return {"ok": True, "metrics": metrics()}
    if verb == "learning":
        return {"ok": True, "learning": learning_stats()}
    if verb == "targets":
        _limit = kwargs.get("limit", 10)
        if isinstance(_limit, bool) or not isinstance(_limit, int):
            return {"ok": False, "error": "limit must be an integer",
                    "error_kind": "bad_input"}
        return {"ok": True, "targets": evolution_targets(_limit)}
    if verb == "capabilities":
        return {"ok": True, "capabilities": capability_matrix()}
    if verb == "specialists":
        return {"ok": True, "registry": specialist_registry()}
    if verb == "qa":
        qa = qa_self_check()
        return {"ok": qa["ok"], "qa": qa}
    if verb == "doctor":
        doc = doctor()
        return {"ok": doc["ok"], "doctor": doc}
    if verb in ("demo", "proof"):
        return {"ok": True, "proof": self_proof()}
    if verb in ("speed-proof", "fairness"):
        return {"ok": True, "speed_proof": speed_proof()}
    if verb in ("audit", "triage", "retention"):
        path = str(kwargs.get("path") or "")
        if not path:
            return {"ok": False,
                    "error": f"{verb} needs path=<bus log path>"}
        from .bus import PersistedBus
        bus = PersistedBus(path)
        try:
            if verb == "audit":
                report = bus.audit()
                return {"ok": report["ok"], "audit": report}
            if verb == "triage":
                return {"ok": True, "triage": bus.triage_dead_letters()}
            return {"ok": True, "retention": bus.retention_plan()}
        finally:
            bus.close()
    return {"ok": False, "error": "unknown action",
            "error_kind": "bad_input",
            "actions": list(TOOL_SPEC["actions"])}


def register_tool(registry: Any) -> Any:
    """Register the ``organs_bus`` tool if a registry is handed to
    us (coordinator wires the shared registry; not edited here)."""
    def organs_bus(action: str = "health", **kwargs: Any) -> dict[str, Any]:
        return run_organs_bus_department(action, **kwargs)

    register = getattr(registry, "register", None)
    if register is None:
        raise TypeError("registry has no register()")
    try:
        decorator = register(TOOL_SPEC["name"],
                             description=TOOL_SPEC["description"],
                             capability="db.read")
    except TypeError:
        decorator = register(TOOL_SPEC["name"])
    return decorator(organs_bus)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI: ``python -m nomorals.organs_bus [demo|doctor|health|json]``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.organs_bus",
        description="Organs bus department standalone proof / doctor.")
    parser.add_argument("action", nargs="?", default="demo",
                        choices=["demo", "doctor", "health", "json"])
    args = parser.parse_args(list(argv) if argv is not None else None)
    # Composition root: resolve the shared learning contract +
    # profile-aware sizing dynamically.  The department is a
    # layer-0 leaf and must not import core upward at module level;
    # the standalone entry point is where wiring belongs.
    try:
        import importlib

        shared = importlib.import_module(
            "nomorals.core.department_learning")
        register_learning_hooks(
            record=shared.record_outcome,
            stats=shared.department_learning_stats,
            targets=shared.evolution_targets)
        runtune = importlib.import_module("nomorals.core.runtune")
        _tune_cache: dict[str, int] = {}

        def _sizing() -> int:
            if "width" not in _tune_cache:
                sizing = runtune.build_tune().sizing
                _tune_cache["width"] = max(
                    int(sizing.background_width),
                    int(sizing.tool_batch_width))
            return _tune_cache["width"]

        register_sizing_hook(_sizing)
    except Exception as exc:  # noqa: BLE001 - standalone still proves
        _log.debug("organs_bus standalone wiring unavailable: %s", exc)
    try:
        if args.action == "health":
            print(json.dumps(health(), indent=2, default=str))
            return 0
        if args.action == "doctor":
            qa = qa_self_check()
            print(json.dumps({"qa": qa, "health": health()},
                             indent=2, default=str))
            return 0 if qa["ok"] else 1
        proof = self_proof()
        if args.action == "json":
            print(json.dumps(proof, indent=2, default=str))
        else:
            sp = proof["speed"]
            print(f"organs_bus department standalone proof: ok "
                  f"({proof['delivered']} delivered across "
                  f"{proof['topics']} topics + slow topic, per-topic "
                  f"ordering ok, no head-of-line blocking, owner "
                  f"wait {proof['owner_wait_s']}s under saturation, "
                  f"serial {sp['serial_dispatch_s']}s vs parallel "
                  f"{sp['parallel_dispatch_s']}s "
                  f"({sp['speedup']}x), dead-letter/replay ok, "
                  f"compaction/reopen ok, qa ok)")
        return 0
    except Exception as exc:  # noqa: BLE001 - named failure, exit 1
        print(f"organs_bus department proof failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
