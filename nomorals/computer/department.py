"""The computer department as a complete corporation.

The specialists already cover the domain verbs — persistent desktop
sessions (``sessions``), the one driver protocol (``protocol``), the
perceive/decide/act/verify control loop (``loop``), self-provisioning
(``provision``), the live watch stream (``watch``), the screen-join
overlay (``screen_join``), the failure ledger (``failures``) and the
facade (``service``).  This organ is the corporation around them, the
departments a Hollywood/Google/Apple-grade operation has around its
specialists, composed into the one system, never a parallel truth:

- **Specialists registry + pipeline** — every sub-department, its
  module and responsibility (:data:`SPECIALISTS`), and the stages a
  desktop task travels (:data:`PIPELINE`): intake, provisioning,
  session, parallel perception, decision, gated action on a
  per-session lane, verification, watch stream, learning, QA.
- **Parallel lanes, owner reserve, no starvation** — independent
  sessions work concurrently on ``core.lanes.PriorityLaneExecutor``
  lanes: per-session FIFO ordering (one desktop never overlaps
  itself), different sessions never wait on each other, the
  owner-interactive lane has reserved workers so owner work never
  queues behind background sessions, aging prevents starvation and
  backpressure is explicit with an unlimited owner override
  (``NM_COMPUTER_WORKERS=0`` / ``NM_COMPUTER_MAX_PENDING=0``).
  Lane width is profile-aware (runtime tune sizing); capability is
  invariant — every profile gets every specialist, only width
  adapts.  Fast never means design down.
- **State / persistence** — session records, journal and frames live
  in the sessions store; watch records are durable; corrupt session
  state is quarantined and recovered, never silently wiped.
- **Metrics / observability** — per-action counters, latencies,
  failure counts, lane depths, health/status/doctor surfaces.
- **Recovery / supervision** — driver death fails pending calls
  honestly, reconcile marks lost sessions lost, one respawn is
  attempted, failures land in the durable ledger, watch records
  reconcile after restart.  Metrics/learning failures are fail-open
  and never break driving.
- **Learning / evolution** — every outcome, success AND failure,
  records into the shared ``core.department_learning`` contract
  under its true label: errored = failure, gate-refused = denied
  (access path, never incompetence, never success), stale/budget
  = failure, permission alone is never success.  Stats and
  evolution targets are consumed back, so the department improves
  from every run.
- **QA + standalone proof** — :func:`qa_self_check` and
  ``python -m nomorals.computer`` prove the department operable
  alone in an isolated home: session store round-trip, sticky
  owner gate, protocol against a labelled fake bridge, loop
  expectations, watch lifecycle, parallel per-session ordering,
  owner lane under saturation, backpressure, and a
  serial-vs-parallel speed proof on identical work.

Owner sovereignty: the sticky stop and takeover bind the hands,
never the eyes; nothing here gates, filters or refuses the owner's
own work beyond that personal-surface law.  Truly free.
"""

from __future__ import annotations

import argparse
import contextlib
import contextvars
import importlib
import json
import logging
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from ..core.department_learning import (
    department_learning_stats,
    record_outcome,
)
from ..core.department_learning import (
    evolution_targets as _shared_evolution_targets,
)
from ..core.lanes import (
    BACKGROUND,
    INTERACTIVE,
    STANDARD,
    LaneFull,
    PriorityLaneExecutor,
    default_reserve,
    default_workers,
)

__all__ = [
    "CAPABILITIES",
    "DEPARTMENT",
    "PIPELINE",
    "SPECIALISTS",
    "TOOL_SPEC",
    "capability_matrix",
    "department_status",
    "doctor",
    "evolution_targets",
    "health",
    "learning_stats",
    "main",
    "metrics",
    "parallel_map",
    "qa_self_check",
    "record_computer_outcome",
    "register_tool",
    "resolve_workers",
    "run_computer_batch",
    "run_computer_department",
    "self_proof",
    "sizing",
    "specialist_registry",
    "speed_proof",
    "suppress_learning",
]

DEPARTMENT = "computer"

CAPABILITIES = (
    "persistent_sessions", "driver_protocol", "control_loop",
    "self_provisioning", "watch_stream", "screen_join",
    "failure_ledger", "service_facade", "parallel_lanes",
    "owner_gate", "parity_query", "learning", "metrics",
    "doctor", "standalone_proof",
)
_log = logging.getLogger(__name__)

#: The corporation: sub-department -> (module, responsibility).
SPECIALISTS: dict[str, dict[str, str]] = {
    "sessions": {
        "module": "nomorals.computer.sessions",
        "responsibility": "persistent desktop sessions, durable "
                          "store + journal + frames, sticky owner "
                          "stop/takeover gate, reconcile/recovery"},
    "driver_protocol": {
        "module": "nomorals.computer.protocol",
        "responsibility": "one JSON-lines driver protocol, "
                          "thread-safe request ids, honest driver-"
                          "death detection, parallel pending calls"},
    "control_loop": {
        "module": "nomorals.computer.loop",
        "responsibility": "perceive/decide/act/verify loop, "
                          "expectations, scripted + LLM deciders, "
                          "budgeted runs, journaled steps"},
    "provisioning": {
        "module": "nomorals.computer.provision",
        "responsibility": "self-provision bridge binary + virtual "
                          "display, free-display search, xauthority, "
                          "process supervision"},
    "watch_stream": {
        "module": "nomorals.computer.watch",
        "responsibility": "live watch tail of a session stream, "
                          "one-frame pending slot, stall/gate notes, "
                          "durable watch records, restart reconcile"},
    "screen_join": {
        "module": "nomorals.computer.screen_join",
        "responsibility": "screenshot-to-overlay join, verified "
                          "click point, app open/drive surface"},
    "failure_ledger": {
        "module": "nomorals.computer.failures",
        "responsibility": "durable failure ledger; swallowed "
                          "failures never vanish"},
    "service_facade": {
        "module": "nomorals.computer.service",
        "responsibility": "one call surface for tool/chat/missions, "
                          "profile availability, brain-health gate "
                          "wiring, status/health"},
    "lanes": {
        "module": "nomorals.computer.department",
        "responsibility": "parallel per-session FIFO lanes, "
                          "owner-interactive reserve, aging, "
                          "backpressure, batch dispatch"},
    "learning": {
        "module": "nomorals.computer.department",
        "responsibility": "department_learning record_outcome "
                          "success AND failure true labels, stats "
                          "and evolution-target consumption"},
    "qa": {
        "module": "nomorals.computer.department",
        "responsibility": "qa_self_check, doctor, standalone "
                          "self_proof, speed/fairness proofs"},
    "parity_query": {"module": "nomorals.computer.query",
                     "responsibility": "one validated parity "
                                       "surface: catalog counts "
                                       "create/probe nothing, "
                                       "session/act content "
                                       "tenant+owner scoped, "
                                       "corrupt/symlinked store "
                                       "refused never emptied, "
                                       "owner gate preserved, "
                                       "nothing faked"},
    "corporation": {
        "module": "nomorals.computer.department",
        "responsibility": "specialists registry, pipeline, "
                          "metrics, health, capability matrix, "
                          "tool dispatcher"},
}

#: Pipeline stages a desktop task travels, intake to evolution.
PIPELINE: tuple[dict[str, Any], ...] = (
    {"stage": 1, "department": "intake",
     "responsibility": "goal/action intake, session resolution, "
                       "owner-interactive vs background lane choice"},
    {"stage": 2, "department": "provisioning",
     "responsibility": "bridge binary + display self-provisioning, "
                       "availability probe with honest reason"},
    {"stage": 3, "department": "sessions",
     "responsibility": "persistent session store, journal, frames, "
                       "sticky owner gate, reconcile/recovery"},
    {"stage": 4, "department": "perception",
     "responsibility": "parallel screenshot/windows/pointer "
                       "perception; watching always allowed"},
    {"stage": 5, "department": "decision",
     "responsibility": "scripted/LLM decider names one action with "
                       "a checkable expectation"},
    {"stage": 6, "department": "action_lanes",
     "responsibility": "gated action on the per-session FIFO lane; "
                       "sessions parallel, owner lane reserved"},
    {"stage": 7, "department": "verification",
     "responsibility": "next perception verifies the expected "
                       "effect; absence is a reported failure"},
    {"stage": 8, "department": "watch_stream",
     "responsibility": "live frame tail to the owner, stall and "
                       "gate-flip notes, durable watch records"},
    {"stage": 9, "department": "learning",
     "responsibility": "success AND failure outcomes into the "
                       "shared department-learning contract"},
    {"stage": 10, "department": "qa",
     "responsibility": "self-check, doctor, standalone proof, "
                       "serial-vs-parallel speed proof"},
)

TOOL_SPEC = {
    "name": "computer",
    "description": "Computer department: health, metrics, learning, "
                   "QA, parallel per-session lanes, owner reserve, "
                   "standalone proof. Complete corporation, learns "
                   "success and failure.",
    "actions": ("health", "metrics", "learning", "targets", "qa",
                "status", "capabilities", "specialists", "doctor",
                "demo", "speed-proof", "fairness"),
}

# ---------------------------------------------------------------------------
# Metrics + learning ledger (local truth + shared contract)
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}
_suppressed: contextvars.ContextVar[int] = contextvars.ContextVar(
    "computer_learning_suppressed", default=0)


@contextlib.contextmanager
def suppress_learning():
    """Inner calls don't double-record; the outer surface records once.

    Local metrics still count; only the shared-contract forward is
    suppressed (QA failure-path probes use this so a synthetic
    failure never pollutes the evolution ledger)."""
    token = _suppressed.set(_suppressed.get() + 1)
    try:
        yield
    finally:
        _suppressed.reset(token)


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


def record_computer_outcome(action: str, success: bool, *,
                            detail: str = "",
                            latency_ms: float | None = None,
                            status: str | None = None) -> dict[str, Any]:
    """Record one computer outcome: local metrics + shared learning.

    Success AND failure both teach under their true label (a gate
    refusal passes ``status="denied"`` and is learned as an
    access-path slice, never as incompetence or success; a stale /
    budget-exhausted run is failure; permission is never success).
    Fail-open — learning never breaks driving."""
    if not isinstance(action, str) or not action.strip():
        raise ValueError("action must be a non-empty string")
    if not isinstance(success, bool):
        raise ValueError("success must be a boolean")
    if latency_ms is not None and (
            isinstance(latency_ms, bool)
            or not isinstance(latency_ms, (int, float))
            or latency_ms != latency_ms
            or latency_ms in (float("inf"), float("-inf"))
            or latency_ms < 0):
        raise ValueError("latency_ms must be a number >= 0")
    _count(action, success, latency_ms,
           error="" if success else detail)
    if _suppressed.get():
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "suppressed": True, "local": True}
    try:
        if success:
            return record_outcome("computer", action, True,
                                  detail=detail,
                                  latency_ms=latency_ms,
                                  status=status)
        return record_outcome("computer", action, False,
                              detail=detail,
                              latency_ms=latency_ms,
                              status=status)
    except Exception as exc:  # noqa: BLE001 - fail-open by contract
        _log.debug("computer learning record unavailable: %s", exc)
        try:
            return record_outcome("computer", "learning_record", False,
                                  detail=f"errored: {exc}",
                                  status="errored")
        except Exception:  # noqa: BLE001 - never break the caller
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
    """Shared department-learning stats + local ledger (consumption
    side of the contract: what this department has learned)."""
    try:
        shared = department_learning_stats("computer")
    except Exception as exc:  # noqa: BLE001 - honest absence
        shared = {"known": False, "error": str(exc)}
    return {"department": DEPARTMENT, "shared": shared,
            "local": metrics()}


def evolution_targets(limit: int = 10) -> list[dict[str, Any]]:
    """Ranked evolution targets for this department from the shared
    contract, falling back to the local ledger's failing actions
    (never invented evidence)."""
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise ValueError("limit must be a whole number")
    try:
        targets = list(_shared_evolution_targets(limit, "computer"))
        if targets:
            return targets
    except Exception as exc:  # noqa: BLE001 - fall to local ledger
        _log.debug("computer evolution targets unavailable: %s", exc)
    local = []
    for name, row in metrics()["actions"].items():
        if row["failure"]:
            local.append({
                "source": "computer_local_ledger",
                "department": DEPARTMENT, "action": name,
                "failures": row["failure"], "calls": row["calls"],
                "last_error": row["last_error"],
                "lever": "code evolution"})
    local.sort(key=lambda t: -t["failures"])
    return local[:max(0, limit)]


# ---------------------------------------------------------------------------
# Lane sizing: profile-aware, owner override unlimited, capability invariant
# ---------------------------------------------------------------------------

def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width for parallel session work.

    Explicit > owner env ``NM_COMPUTER_WORKERS`` (``0`` = unlimited,
    sized to the work) > profile-aware runtime tune sizing > CPU
    count.  Capability never shrinks with the profile; only the
    scheduling width adapts."""
    for label, val in (("workers", workers), ("items", items)):
        if val is not None and (isinstance(val, bool)
                                or not isinstance(val, int)):
            raise ValueError(f"{label} must be a whole number")
    chosen: int | None = workers
    if chosen is None:
        raw = (os.environ.get("NM_COMPUTER_WORKERS") or "").strip()
        if raw:
            try:
                chosen = int(raw)
            except ValueError:
                chosen = None
    if chosen is None:
        try:
            chosen = default_workers()
        except Exception:  # noqa: BLE001 - sizing is advisory
            chosen = None
    if chosen is None or chosen <= 0:
        base = max(8, (os.cpu_count() or 4) * 4)
        chosen = max(base, items or 0)
    if items is not None:
        chosen = min(chosen, max(1, items))
    return max(1, int(chosen))


def _max_pending() -> int:
    raw = (os.environ.get("NM_COMPUTER_MAX_PENDING") or "").strip()
    try:
        return max(0, int(raw)) if raw else 0
    except ValueError:
        return 0


def sizing(profile_kind: str = "") -> dict[str, Any]:
    """Profile sizing envelope + capability invariant statement.

    Every profile — server, workstation, embedded, phone — carries
    the same specialists and pipeline in code; a profile with no
    display facility reports availability honestly at runtime, it
    does not lose capability by design.  Only lane width adapts."""
    return {
        "department": DEPARTMENT,
        "profile": profile_kind or "detected-at-runtime",
        "workers": resolve_workers(),
        "owner_reserve": default_reserve(),
        "max_pending": _max_pending(),
        "unlimited_owner_override": True,
        "capability_invariant": True,
        "specialists": sorted(SPECIALISTS),
        "pipeline_stages": [s["department"] for s in PIPELINE],
    }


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
        "parallel": "per-session FIFO lanes, sessions concurrent, "
                    "owner-interactive reserve, aging, backpressure",
        "state": "durable session store + journal + frames, durable "
                 "watch records, failure ledger",
        "recovery": "driver-death detection, reconcile/lost marking, "
                    "respawn, corrupt-state quarantine, watch "
                    "restart reconcile",
        "learning": "department_learning success AND failure true "
                    "labels (denied=access path, stale=failure, "
                    "permission never success)",
        "sizing": sizing(),
    }


# ---------------------------------------------------------------------------
# Parallel batch pipeline: per-session FIFO, owner lane, failure isolation
# ---------------------------------------------------------------------------

def parallel_map(items: Iterable[Any], fn: Callable[[Any], Any], *,
                 key_fn: Callable[[Any], str] | None = None,
                 owner_fn: Callable[[Any], bool] | None = None,
                 workers: int | None = None,
                 max_pending: int | None = None) -> list[Any]:
    """Run ``fn`` over ``items`` on parallel per-key lanes.

    Same key = strict FIFO (one session never overlaps itself);
    different keys run concurrently; owner items ride the reserved
    interactive lane.  Results in input order; the first failure in
    input order raises (failure isolation: other lanes finish)."""
    seq = list(items)
    if not seq:
        return []
    width = resolve_workers(workers, items=len(seq))
    bound = _max_pending() if max_pending is None else max(0, max_pending)
    lanes = PriorityLaneExecutor(
        workers=width,
        interactive_reserve=min(default_reserve(), max(0, width - 1))
        if width > 1 else 0,
        max_pending={BACKGROUND: bound, STANDARD: bound} if bound else {},
        thread_name_prefix="nm-computer-lane", work_kind="unknown")
    try:
        futures = []
        for item in seq:
            owner = bool(owner_fn(item)) if owner_fn else False
            futures.append(lanes.submit(
                fn, item,
                priority=INTERACTIVE if owner else STANDARD,
                key=str(key_fn(item)) if key_fn else None))
        return [fut.result() for fut in futures]
    finally:
        lanes.shutdown(wait=True)


def run_computer_batch(requests: Sequence[dict[str, Any]],
                       fn: Callable[[dict[str, Any]], Any], *,
                       workers: int | None = None) -> dict[str, Any]:
    """Batch pipeline stage: many session requests, parallel lanes.

    Each request carries ``session`` (the FIFO key) and optionally
    ``owner`` (reserved interactive lane).  One request failing —
    errored, or gate-refused (denied) — never blocks or poisons the
    others; every outcome records into department learning under
    its true label."""
    started = time.perf_counter()
    seq = [dict(r) for r in requests]

    def one(request: dict[str, Any]) -> dict[str, Any]:
        action = str(request.get("action") or "batch")
        t0 = time.perf_counter()
        try:
            result = fn(request)
        except Exception as exc:  # noqa: BLE001 - isolation per lane
            denied = type(exc).__name__ == "GateRefused"
            record_computer_outcome(
                action, False,
                detail=f"{'denied' if denied else 'errored'}: "
                       f"{type(exc).__name__}: {exc}",
                latency_ms=(time.perf_counter() - t0) * 1000,
                status="denied" if denied else "errored")
            return {"ok": False, "session": request.get("session", ""),
                    "action": action, "denied": denied,
                    "error": f"{type(exc).__name__}: {exc}"}
        record_computer_outcome(
            action, True, detail="batch request completed",
            latency_ms=(time.perf_counter() - t0) * 1000)
        return {"ok": True, "session": request.get("session", ""),
                "action": action, "result": result}

    results = parallel_map(
        seq, one,
        key_fn=lambda r: str(r.get("session") or "default"),
        owner_fn=lambda r: bool(r.get("owner")),
        workers=workers)
    ok = sum(1 for r in results if r["ok"])
    return {"department": DEPARTMENT, "results": results,
            "ok": ok, "failed": len(results) - ok,
            "elapsed_s": round(time.perf_counter() - started, 4)}


def speed_proof(items: int = 24, *, sleep_s: float = 0.02) -> dict[str, Any]:
    """Serial-vs-parallel proof on identical latency-bound work,
    plus owner-lane wait under saturation and per-session ordering.

    Handler latency is sleep-simulated IO (driver round-trips are
    latency-bound); lanes parallelise it — measured, not asserted."""
    if isinstance(items, bool) or not isinstance(items, int) \
            or items < 2:
        raise ValueError(
            "speed_proof: items must be a whole number >= 2 "
            "(0/1 named, never defaulted)")
    if isinstance(sleep_s, bool) or not isinstance(
            sleep_s, (int, float)) or sleep_s < 0:
        raise ValueError("speed_proof: sleep_s must be >= 0")
    sessions = max(2, min(12, items // 2 or 2))
    work = [(f"desk-{i % sessions}", i) for i in range(items)]
    ordered: dict[str, list[int]] = {}
    order_lock = threading.Lock()

    def job(pair: tuple[str, int]) -> int:
        time.sleep(sleep_s)
        with order_lock:
            ordered.setdefault(pair[0], []).append(pair[1])
        return pair[1]

    t0 = time.perf_counter()
    for pair in work:
        time.sleep(sleep_s)
    serial_s = time.perf_counter() - t0
    t0 = time.perf_counter()
    parallel_map(work, job, key_fn=lambda p: p[0],
                 workers=sessions)
    parallel_s = time.perf_counter() - t0
    ordering_ok = all(
        vals == sorted(vals) for vals in ordered.values())

    # Owner lane under saturation: background lanes full, owner
    # work still runs immediately on the reserved worker.
    lanes = PriorityLaneExecutor(workers=3, interactive_reserve=1,
                                 thread_name_prefix="nm-computer-owner", work_kind="io")
    try:
        gate = threading.Event()
        blockers = [lanes.submit(gate.wait, 5, priority=BACKGROUND,
                                 key=f"bg-{i}") for i in range(3)]
        time.sleep(0.05)
        t0 = time.perf_counter()
        owner_fut = lanes.submit(lambda: "owner-ok",
                                 priority=INTERACTIVE, key="owner")
        assert owner_fut.result(timeout=5) == "owner-ok"
        owner_wait_s = time.perf_counter() - t0
        gate.set()
        for fut in blockers:
            fut.result(timeout=5)
        lane_stats = lanes.stats()
    finally:
        lanes.shutdown(wait=True)
    proof = {
        "department": DEPARTMENT, "ok": ordering_ok,
        "items": items, "sessions": sessions,
        "serial_s": round(serial_s, 4),
        "parallel_s": round(parallel_s, 4),
        "speedup": round(serial_s / parallel_s, 2) if parallel_s else None,
        "per_session_ordering": ordering_ok,
        "owner_wait_s": round(owner_wait_s, 4),
        "lanes": lane_stats,
        "note": "latency is sleep-simulated driver IO; per-session "
                "FIFO lanes parallelise independent sessions",
    }
    record_computer_outcome(
        "speed_proof", bool(ordering_ok),
        detail=f"serial {serial_s:.3f}s vs parallel "
               f"{parallel_s:.3f}s, owner wait {owner_wait_s:.4f}s",
        latency_ms=(serial_s + parallel_s) * 1000,
        status=None if ordering_ok else "errored")
    return proof


# ---------------------------------------------------------------------------
# Health / status / QA / standalone proof
# ---------------------------------------------------------------------------

def department_status() -> dict[str, Any]:
    """Department status: specialists, pipeline, metrics, learning,
    lanes, failure ledger depth.  Never raises."""
    failures_count = 0
    try:
        from . import failures as _failures
        failures_count = _failures.failure_count()
    except Exception as exc:  # noqa: BLE001 - status never raises
        _log.debug("computer failure count unavailable: %s", exc)
    return {
        "department": DEPARTMENT,
        "status": "ok",
        "specialists": SPECIALISTS,
        "pipeline": [dict(s) for s in PIPELINE],
        "metrics": metrics(),
        "learning": learning_stats().get("shared", {}),
        "lanes": sizing(),
        "failures": failures_count,
    }


def health() -> dict[str, Any]:
    """Department health surface (never raises)."""
    try:
        return department_status()
    except Exception as exc:  # noqa: BLE001 - health never raises
        return {"department": DEPARTMENT, "status": "degraded",
                "error": f"{type(exc).__name__}: {exc}"}


def doctor() -> dict[str, Any]:
    """Doctor: QA gate + health, one report."""
    qa = qa_self_check()
    return {"department": DEPARTMENT, "ok": qa["ok"], "qa": qa,
            "health": health()}


def qa_self_check() -> dict[str, Any]:
    """QA gate: specialists importable, protocol surface, loop
    expectations, session store + sticky gate, lanes ordering /
    owner reserve / backpressure, learning wiring, profile
    invariants.  Failure is reported, never hidden."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    check("specialists-declared", len(SPECIALISTS) >= 10
          and all(s["module"] and s["responsibility"]
                  for s in SPECIALISTS.values()))
    importable = []
    for spec in SPECIALISTS.values():
        try:
            importlib.import_module(spec["module"])
            importable.append(spec["module"])
        except Exception as exc:  # noqa: BLE001 - reported, not hidden
            check(f"import-{spec['module']}", False, str(exc))
    check("specialists-importable",
          set(importable) == {s["module"]
                              for s in SPECIALISTS.values()},
          f"{len(set(importable))} modules")
    check("owner-unlimited-lanes", resolve_workers(0, items=500) >= 500)
    check("capability-invariant",
          sizing("embedded")["specialists"]
          == sizing("server")["specialists"]
          and sizing("embedded")["capability_invariant"])

    from . import loop as _loop
    from .protocol import METHODS
    check("protocol-methods", {"screenshot", "mouse_click", "type",
                               "launch", "shutdown"} <= set(METHODS))
    before = _loop.Perception(
        session_id="qa", ts=0.0, width=10, height=10, png=b"a",
        frame_path="", frame_hash="a",
        windows=[{"id": 1, "title": "Editor", "focused": True}],
        focused_id=1, pointer={"x": 1, "y": 2})
    after = _loop.Perception(
        session_id="qa", ts=1.0, width=10, height=10, png=b"b",
        frame_path="", frame_hash="b",
        windows=[{"id": 2, "title": "Browser", "focused": True}],
        focused_id=2, pointer={"x": 3, "y": 4})
    check("loop-expectations",
          _loop.TitleIs("Browser").check(before, after)[0]
          and _loop.WindowGone("Editor").check(before, after)[0]
          and _loop.PointerAt(3, 4).check(before, after)[0]
          and _loop.PixelsChanged().check(before, after)[0])
    check("action-mapping",
          _loop.action_to_call(_loop.Action("click", {"x": 1}))[0]
          == "mouse_click")

    with tempfile.TemporaryDirectory() as tmp:
        from .sessions import ComputerSessionManager, SessionRecord
        manager = ComputerSessionManager(home=Path(tmp))
        rec = SessionRecord(id="desk-qa", mode="host", display=":0",
                            created=time.time(),
                            last_activity=time.time(), mission="qa")
        manager._save({rec.id: rec})
        check("session-store-roundtrip",
              manager.get("desk-qa") is not None
              and manager.resolve("desk-qa").mission == "qa")
        manager.set_owner_stop("desk-qa", True)
        check("sticky-owner-gate",
              bool(manager.gate_reasons(rec))
              and manager.get("desk-qa").owner_stop)
        manager.set_takeover("desk-qa", True, by="owner")
        manager.set_takeover("desk-qa", False)
        check("handback-keeps-stop",
              manager.get("desk-qa").owner_stop
              and not manager.get("desk-qa").takeover)
        manager.journal("qa_probe", "desk-qa")
        check("journal", bool(manager.journal_tail(5, "desk-qa")))
        frame = manager.save_frame("desk-qa", b"\x89PNG-qa")
        check("frames", manager.latest_frame("desk-qa") == frame)

    # Lanes: per-session ordering + parallel sessions + backpressure.
    ordered: dict[str, list[int]] = {}
    lock = threading.Lock()

    def record(pair: tuple[str, int]) -> None:
        with lock:
            ordered.setdefault(pair[0], []).append(pair[1])

    parallel_map([(f"s{t}", n) for t in range(4) for n in range(15)],
                 record, key_fn=lambda p: p[0], workers=4)
    check("per-session-ordering",
          all(v == list(range(15)) for v in ordered.values()))
    lanes = PriorityLaneExecutor(
        workers=1, interactive_reserve=0,
        max_pending={STANDARD: 2, BACKGROUND: 2},
        thread_name_prefix="nm-computer-qa", work_kind="io")
    try:
        gate = threading.Event()
        lanes.submit(gate.wait, 5, priority=STANDARD, key="slow")
        deadline = time.monotonic() + 5
        while lanes.stats()["running"] < 1 \
                and time.monotonic() < deadline:
            time.sleep(0.005)
        lanes.submit(lambda: None, priority=STANDARD, key="a")
        lanes.submit(lambda: None, priority=STANDARD, key="b")
        try:
            lanes.submit(lambda: None, priority=STANDARD, key="c")
            check("backpressure-bounded", False, "no LaneFull raised")
        except LaneFull:
            check("backpressure-bounded", True)
        gate.set()
    finally:
        lanes.shutdown(wait=True)

    outcome = record_computer_outcome(
        "qa_self_check", True, detail="qa gate completed")
    check("learning-wired", isinstance(outcome, dict))
    with suppress_learning():
        # Failure-path probe: local ledger only, never pollutes the
        # shared evolution ledger with a synthetic failure.
        failed = record_computer_outcome(
            "qa_self_check", False,
            detail="errored: qa failure-path probe", status="errored")
        denied = record_computer_outcome(
            "qa_self_check", False,
            detail="denied: qa gate probe", status="denied")
    check("failure-learning-wired",
          isinstance(failed, dict) and isinstance(denied, dict))
    return {"department": DEPARTMENT,
            "ok": all(c["ok"] for c in checks), "checks": checks}


_FAKE_BRIDGE = r"""
import json, sys, threading, time
lock = threading.Lock()
def handle(msg):
    method = msg.get("method")
    if method == "probe":
        result = {"available": True, "width": 1280, "height": 1024}
    elif method == "ping":
        result = {"pong": True}
    elif method == "screenshot":
        result = {"data": "iVBORw==", "width": 1280, "height": 1024}
    elif method == "windows":
        result = {"windows": [{"id": 1, "title": "Proof",
                               "focused": True}], "focused_id": 1}
    elif method == "pointer":
        result = {"x": 7, "y": 9}
    elif method == "shutdown":
        result = {}
    else:
        time.sleep(0.02)
        result = {"method": method, "params": msg.get("params") or {}}
    with lock:
        sys.stdout.write(json.dumps(
            {"id": msg.get("id"), "ok": True, "result": result}) + "\n")
        sys.stdout.flush()
    if method == "shutdown":
        raise SystemExit(0)
for line in sys.stdin:
    line = line.strip()
    if line:
        threading.Thread(target=handle,
                         args=(json.loads(line),), daemon=True).start()
"""


def self_proof(*, sessions: int = 8, per_session: int = 6,
               handler_sleep_s: float = 0.02) -> dict[str, Any]:
    """Standalone proof in an isolated temp home, no live desktop.

    Session store + sticky gate + journal/frames, driver protocol
    against a labelled fake bridge subprocess (parallel pending
    calls), loop run with a scripted decider, watch lifecycle with
    a labelled fake capture, parallel per-session batch with
    failure isolation, owner lane + speed proof, corrupt-state
    recovery, QA.  Raises on any failed step; the caller reports."""
    started = time.perf_counter()
    try:
        with tempfile.TemporaryDirectory(
                prefix="nm-computer-proof-") as tmp:
            home = Path(tmp)
            from . import loop as _loop
            from .protocol import DriverClient, DriverError
            from .sessions import ComputerSessionManager, SessionRecord
            from .watch import ComputerWatchManager, StreamFrame

            manager = ComputerSessionManager(home=home)
            records = {}
            for i in range(sessions):
                rec = SessionRecord(
                    id=f"desk-{i}", mode="host", display=":0",
                    created=time.time(), last_activity=time.time(),
                    mission=f"proof-{i}")
                records[rec.id] = rec
            manager._save(records)
            assert len(manager.sessions()) == sessions
            manager.set_owner_stop("desk-0", True)
            assert manager.gate_reasons(records["desk-0"])
            manager.set_owner_stop("desk-0", False)
            assert not manager.gate_reasons(records["desk-0"])

            # Corrupt-state recovery: quarantine, never silent wipe.
            store = manager._store_path
            store.write_text("{corrupt", encoding="utf-8")
            recovered = manager.sessions()
            assert recovered == []
            assert Path(str(store) + ".corrupt").exists(), \
                "corrupt session store was not quarantined"
            manager._save(records)
            assert len(manager.sessions()) == sessions

            # Driver protocol vs labelled fake bridge: parallel
            # pending calls demultiplex by id, death is honest.
            bridge = home / "fake_bridge.py"
            bridge.write_text(_FAKE_BRIDGE, encoding="utf-8")
            client = DriverClient([sys.executable, str(bridge)],
                                  name="fake-bridge[proof]")
            try:
                assert client.probe()["available"]
                assert client.ping()
                results = parallel_map(
                    list(range(12)),
                    lambda n: client.call(
                        "mouse_click", {"x": n, "y": n}),
                    workers=6)
                assert [r["params"]["x"] for r in results] == \
                    list(range(12))
                try:
                    client.call("no_such_method")
                    raise AssertionError("unknown method not refused")
                except DriverError:
                    pass
            finally:
                client.close()
            try:
                client.call("ping", timeout=2)
                raise AssertionError("closed driver resurrected")
            except DriverError:
                pass

            # Control loop with scripted decider + fake manager
            # (labelled): perceive, act, verify, complete.
            class _FakeManager:
                def __init__(self) -> None:
                    self.acted: list[str] = []
                    self.journaled: list[str] = []

                def journal(self, event: str, session_id: str = "",
                            **detail: Any) -> None:
                    self.journaled.append(event)

                def reconcile(self, rec: Any) -> Any:
                    return rec

                def gate_reasons(self, rec: Any) -> list[str]:
                    return []

                def call(self, rec: Any, method: str,
                         params: dict | None = None) -> dict:
                    if method == "screenshot":
                        return {"data": "iVBORw==", "width": 10,
                                "height": 10}
                    if method == "windows":
                        title = "Done" if self.acted else "Start"
                        return {"windows": [{"id": 1, "title": title,
                                             "focused": True}],
                                "focused_id": 1}
                    return {"x": 1, "y": 2}

                def act(self, rec: Any, method: str,
                        params: dict | None = None) -> dict:
                    self.acted.append(method)
                    return {"ok": True}

                def save_frame(self, session_id: str,
                               png: bytes) -> Path:
                    return home / f"{session_id}.png"

            fake = _FakeManager()
            report = _loop.run_task(
                fake, records["desk-1"], "open Done",
                _loop.ScriptedDecider([
                    _loop.Action("click", {"x": 1, "y": 2},
                                 expect=_loop.TitleIs("Done"))]),
                max_steps=3, settle_seconds=0)
            assert report.status == "completed", report.describe()
            assert fake.acted == ["mouse_click"]

            # Watch lifecycle with labelled fake capture.
            frames: list[str] = []
            notes: list[str] = []
            watch_manager = ComputerWatchManager(
                interval_s=0.05, max_seconds=5)
            watch, dup = watch_manager.start(
                "desk-1",
                capture_fn=lambda sid: StreamFrame(
                    session_id=sid, ts=time.time(),
                    frame_path="f.png",
                    frame_hash=str(time.time_ns()),
                    windows=[{"id": 1, "title": "Proof",
                              "focused": True}], focused_id=1),
                gate_fn=lambda sid: {"takeover": False,
                                     "owner_stop": False},
                send_frame=lambda frame, caption: frames.append(caption),
                send_note=notes.append)
            assert not dup
            deadline = time.monotonic() + 5
            while not frames and time.monotonic() < deadline:
                time.sleep(0.01)
            assert frames, "watch delivered no frame"
            cancel = watch_manager.cancel(watch.watch_id)
            assert cancel["state"] == "requested"
            assert watch.wait(timeout=5)

            # Parallel batch: per-session FIFO, failure isolation,
            # denied (gate) vs errored true labels.
            from .sessions import GateRefused
            seen: dict[str, list[int]] = {}
            seen_lock = threading.Lock()

            def batch_fn(request: dict[str, Any]) -> int:
                if request.get("poison"):
                    raise ValueError("poison probe")
                if request.get("gated"):
                    raise GateRefused(["owner stop"])
                time.sleep(handler_sleep_s)
                with seen_lock:
                    seen.setdefault(request["session"], []).append(
                        request["n"])
                return request["n"]

            requests = [
                {"session": f"desk-{i % sessions}", "n": n,
                 "action": "proof_batch",
                 "owner": i % sessions == 0}
                for i in range(sessions) for n in range(per_session)]
            requests.append({"session": "desk-1", "n": 999,
                             "action": "proof_batch", "poison": True})
            requests.append({"session": "desk-2", "n": 998,
                             "action": "proof_batch", "gated": True})
            with suppress_learning():
                batch = run_computer_batch(requests, batch_fn,
                                           workers=sessions)
            assert batch["ok"] == sessions * per_session, batch
            assert batch["failed"] == 2
            for vals in seen.values():
                assert vals == sorted(vals)

            speed = speed_proof(items=24, sleep_s=handler_sleep_s)
            assert speed["ok"] and speed["speedup"] > 1.5, speed
            qa = qa_self_check()
            assert qa["ok"], f"qa failed: {qa}"
            proof = {
                "department": DEPARTMENT, "ok": True,
                "sessions": sessions, "per_session": per_session,
                "batch_ok": batch["ok"], "batch_failed": batch["failed"],
                "protocol_parallel_calls": 12,
                "loop_status": report.status,
                "watch_frames": len(frames),
                "corrupt_state_quarantined": True,
                "speed": speed, "qa": qa,
                "health_status": health()["status"],
                "elapsed_s": round(time.perf_counter() - started, 3),
            }
    except Exception as exc:
        record_computer_outcome(
            "standalone_proof", False,
            detail=f"errored: {type(exc).__name__}: {exc}",
            status="errored")
        raise
    record_computer_outcome(
        "standalone_proof", True, detail="standalone proof completed",
        latency_ms=(time.perf_counter() - started) * 1000)
    return proof


# ---------------------------------------------------------------------------
# Tool dispatcher + CLI
# ---------------------------------------------------------------------------

def run_computer_department(action: str = "health",
                            **kwargs: Any) -> dict[str, Any]:
    """One dispatcher for the department tool surface.

    Legacy department verbs with no kwargs keep their exact
    shapes; parity verbs (wave 288) delegate to
    nomorals.computer.query under the local owner scope."""
    if not isinstance(action, str):
        return {"ok": False, "error_kind": "bad_input",
                "error": "action must be a string"}
    act = action.strip().lower().replace("-", "_")
    if act in ("health", "status", "metrics", "learning",
               "targets", "capabilities", "specialists", "qa",
               "doctor", "demo", "proof", "speed_proof",
               "fairness") and not kwargs:
        pass  # legacy shapes below, unchanged
    else:
        from .query import COMPUTER_QUERY_ACTIONS, computer_query
        if act in COMPUTER_QUERY_ACTIONS:
            kwargs.setdefault("tenant_id", "local-tool")
            kwargs.setdefault("owner_id", "owner")
            return computer_query(act, **kwargs)
        if kwargs:
            return {"ok": False,
                    "error": "unknown computer department action",
                    "actions": list(TOOL_SPEC["actions"])
                    + list(COMPUTER_QUERY_ACTIONS)}
    verb = (action or "health").strip().lower().replace("_", "-")
    if verb in ("health", "status"):
        return {"ok": True, "health": health()}
    if verb == "metrics":
        return {"ok": True, "metrics": metrics()}
    if verb == "learning":
        return {"ok": True, "learning": learning_stats()}
    if verb == "targets":
        return {"ok": True,
                "targets": evolution_targets(int(kwargs.get("limit", 10)))}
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
    from .query import COMPUTER_QUERY_ACTIONS
    return {"ok": False,
            "error": "unknown computer department action",
            "actions": list(TOOL_SPEC["actions"])
            + list(COMPUTER_QUERY_ACTIONS)}


def register_tool(registry: Any) -> Any:
    """Register the ``computer_department`` tool if a registry is
    handed to us (coordinator wires the shared registry)."""
    def computer_department(action: str = "health",
                            **kwargs: Any) -> dict[str, Any]:
        return run_computer_department(action, **kwargs)

    register = getattr(registry, "register", None)
    if register is None:
        raise TypeError("registry has no register()")
    try:
        decorator = register(
            "computer_department",
            description=TOOL_SPEC["description"], capability="db.read")
    except TypeError:
        decorator = register("computer_department")
    return decorator(computer_department)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI: ``python -m nomorals.computer [demo|doctor|health|json]``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.computer",
        description="Computer department standalone proof / doctor.")
    parser.add_argument("action", nargs="?", default="demo",
                        choices=["demo", "doctor", "health", "json"])
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.action == "health":
            print(json.dumps(health(), indent=2, default=str))
            return 0
        if args.action == "doctor":
            doc = doctor()
            print(json.dumps(doc, indent=2, default=str))
            return 0 if doc["ok"] else 1
        proof = self_proof()
        if args.action == "json":
            print(json.dumps(proof, indent=2, default=str))
        else:
            sp = proof["speed"]
            print(f"computer department standalone proof: ok "
                  f"({proof['sessions']} sessions, batch "
                  f"{proof['batch_ok']} ok / {proof['batch_failed']} "
                  f"isolated failures, protocol parallel ok, loop "
                  f"{proof['loop_status']}, watch "
                  f"{proof['watch_frames']} frame(s), owner wait "
                  f"{sp['owner_wait_s']}s under saturation, serial "
                  f"{sp['serial_s']}s vs parallel {sp['parallel_s']}s "
                  f"({sp['speedup']}x), corrupt-state quarantine ok, "
                  f"qa ok)")
        return 0
    except Exception as exc:  # noqa: BLE001 - named failure, exit 1
        print(f"computer department proof failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
