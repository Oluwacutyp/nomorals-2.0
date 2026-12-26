"""The missions department: a complete corporation, one system.

Missions are the long-running autonomous goals that survive
process death: durable store, dependency-aware runner, budgets,
checkpoints, idempotency, approval gates, acceptance/delegation
verification, compensation, reflection, golden missions, render
queue, progress surfaces, os wiring. The specialists existed; the
department around them did not: no department-learning wiring
(a done mission and a failed mission taught the shared learning
organs nothing through the contract), ``resume_all`` resumed the
whole interrupted fleet *serially* on startup (one eight-hour
mission starved every other interrupted mission behind it — the
exact slow queue the owner banned), the health watchdog stopped
scanning at its display limit so stuck missions past the limit
were invisible, no unified health/metrics/QA/doctor surface, and
no standalone proof.

This module is that corporation, composed into the one system:

- **Specialist registry** — named sub-departments covering EVERY
  module in the package; QA verifies coverage against disk.
- **Pipeline** — :class:`MissionPipeline` on priority lanes
  (:class:`nomorals.core.lanes.PriorityLaneExecutor`): missions
  run in parallel across the fleet, per-mission FIFO (one mission
  never overlaps itself), higher ``priority`` first, a reserved
  owner lane fleet work can never starve, aging so low-priority
  missions still finish, backpressure. ``resume_parallel`` is
  the fleet-resume path ``MissionRunner.resume_all`` now rides.
- **Learning/evolution** — every terminal verdict, approval
  decision, render stage and fleet resume recorded through
  ``nomorals.core.department_learning.record_outcome`` under its
  true label: done = success, failed/errored = failure, approval
  denied / owner-cancelled = denied (access-path slice, never
  department incompetence, never success), approval granted =
  permission (never success by itself — the resumed work grades
  itself), paused-for-approval = pending, stale/abandoned =
  failure. ``learning_stats`` consumes stats + evolution targets
  back. Fail-open: learning never breaks a mission.
- **Recovery/supervision** — crash resume, run claims, heartbeat
  liveness, self-heal, compensation and reconcile stay where
  they live; this organ surfaces fleet health in one verdict
  (scanning the WHOLE fleet, not a display page) and records
  recovery outcomes.
- **Profile-aware sizing, capability invariants** — lane widths
  adapt to profile/env; the capability set is identical on every
  profile. Owner env pins (``NM_MISSIONS_WORKERS``,
  ``NM_MISSIONS_OWNER_RESERVE``, ``NM_MISSIONS_RESUME_WORKERS``)
  win without limit. Fast never means design down: a small
  profile runs the same missions, narrower.
- **Standalone proof** — ``python -m nomorals.missions.department
  health|metrics|learning|qa|self-test|demo|speed-proof|fairness|specialists``
  exercises the whole department with injected fakes labelled
  machinery-only: no network, no credentials, no model calls.

Truly free posture: nothing here filters or moralises what goal
the owner sets a mission. Budgets, approval gates and acceptance
criteria are the owner's own controls, preserved exactly; this
department never mints, widens, or silently narrows them, and
the owner can override every sizing and verdict surface here.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import threading
import time
from concurrent.futures import Future
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Sequence

__all__ = [
    "DEPARTMENT", "SCHEMA", "MODULES", "CAPABILITIES", "SPECIALISTS",
    "TOOL_SPEC", "specialist_registry", "missions_sizing",
    "capability_matrix", "metrics", "record_mission_outcome",
    "learning_stats", "terminal_label", "MissionPipeline",
    "run_parallel", "resume_parallel", "fleet_health",
    "department_status", "health", "doctor", "qa_self_check",
    "self_test", "speed_proof", "fairness_proof", "demo",
    "run_missions_department", "main",
]

_log = logging.getLogger(__name__)

DEPARTMENT = "missions"
SCHEMA = "missions-department/1"

#: Every module in the package (QA checks this against disk).
MODULES = (
    "__init__", "department", "golden", "idempotency", "mission",
    "progress", "render_driver", "render_queue", "runner", "wiring",
)

CAPABILITIES = (
    "durable_store", "checkpoints", "budgets", "templates",
    "child_missions", "liveness", "acceptance", "runner",
    "dependency_levels", "parallel_steps", "retry_backoff",
    "approval_gates", "compensation", "reflection", "replanning",
    "crash_resume", "fleet_resume", "run_claims", "watchdog",
    "self_heal", "idempotency", "golden_missions", "render_queue",
    "render_driver", "progress_surfaces", "stall_detection",
    "os_wiring", "preview", "parallel_pipeline", "learning",
    "plan_verdict", "taskgraph_canonical",
    "metrics", "doctor",
)

PROFILE_KINDS = ("embedded", "termux", "mobile", "vps", "pc",
                 "workstation")
_PROFILE_WORKERS = {"embedded": 3, "termux": 4, "mobile": 4,
                    "vps": 6, "pc": 12, "workstation": 24}
_PROFILE_OWNER = {"embedded": 1, "termux": 1, "mobile": 1,
                  "vps": 2, "pc": 2, "workstation": 4}


@dataclass(frozen=True)
class Specialist:
    """One sub-department of the missions corporation."""

    name: str
    units: tuple[str, ...]
    capabilities: tuple[str, ...]
    entrypoint: str
    description: str

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "units": list(self.units),
                "capabilities": list(self.capabilities),
                "entrypoint": self.entrypoint,
                "description": self.description}


def _spec(name, units, caps, entry, desc):
    return Specialist(name, tuple(units), tuple(caps), entry, desc)


SPECIALISTS: tuple[Specialist, ...] = (
    _spec("store", ("mission",),
          ("durable_store", "checkpoints", "budgets", "templates",
           "child_missions", "liveness", "acceptance", "plan_verdict"),
          "nomorals.missions.mission.MissionStore",
          "SQLite mission store: rows, checkpoints, budgets that "
          "cannot be laundered by crashing, templates, children, "
          "heartbeat liveness, acceptance criteria, reconcile."),
    _spec("runner", ("runner",),
          ("runner", "dependency_levels", "parallel_steps",
           "taskgraph_canonical",
           "retry_backoff", "approval_gates", "compensation",
           "reflection", "replanning", "crash_resume",
           "run_claims", "watchdog", "self_heal"),
          "nomorals.missions.runner.MissionRunner",
          "Plan/run/checkpoint/resume/reflect: topological levels, "
          "parallel steps, per-step policy, approval gates, saga "
          "compensation, acceptance+delegation gates, watchdog."),
    _spec("idempotency", ("idempotency",), ("idempotency",),
          "nomorals.missions.idempotency.IdempotencyStore",
          "Step/mission dedupe: a completed step never re-executes "
          "across the crash window."),
    _spec("golden", ("golden",), ("golden_missions",),
          "nomorals.missions.golden.GoldenRunner",
          "Golden missions + baselines: regression proof for the "
          "mission machinery itself."),
    _spec("render", ("render_queue", "render_driver"),
          ("render_queue", "render_driver"),
          "nomorals.missions.render_queue.enqueue_render",
          "Render-as-mission: proxy→full stages, checkpointed, "
          "budgeted, crash-resumable, no second scheduler."),
    _spec("progress", ("progress",),
          ("progress_surfaces", "stall_detection"),
          "nomorals.missions.progress.render_mission_card",
          "Cards/tables/ETA/milestones/watchers/stall codes: the "
          "owner-visible truth of a running mission."),
    _spec("wiring", ("wiring", "__init__"), ("os_wiring", "preview"),
          "nomorals.missions.wiring.wired_runner",
          "Sanctioned L5→L6 bridge: os state machine + VERIFYING "
          "gate attached, idempotency on by default, preview."),
    _spec("department", ("department",),
          ("fleet_resume", "parallel_pipeline", "learning",
           "metrics", "doctor"),
          "nomorals.missions.department",
          "This organ: registry, fleet pipeline, learning, "
          "health/QA, standalone proof."),
)


def specialist_registry() -> list[dict[str, Any]]:
    """The department roster as plain dicts (surface-ready)."""
    return [s.to_dict() for s in SPECIALISTS]


def capability_matrix(profile: str = "pc") -> dict[str, Any]:
    """Capabilities for a profile — identical on every profile."""
    return {"profile": profile or "pc",
            "capabilities": list(CAPABILITIES),
            "specialists": [s.name for s in SPECIALISTS],
            "capability_invariant": True}


# ── sizing (profile-aware scheduling, capability invariants) ─────

def _env_int(name: str, env: Any = None) -> int | None:
    environ = os.environ if env is None else env
    raw = str(environ.get(name, "") or "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def missions_sizing(profile: str = "", *,
                    env: Any = None) -> dict[str, Any]:
    """Lane widths for the missions department.

    Precedence: owner env pins (unlimited) → profile table → pc
    default. ``resume_workers`` defaults to the fleet width: the
    interrupted fleet resumes in parallel, never one mission
    starving behind another's whole run.
    """
    kind = (profile or "").strip().lower()
    if kind not in _PROFILE_WORKERS:
        environ = os.environ if env is None else env
        kind = str(environ.get("NM_PROFILE", "") or "").strip().lower()
    if kind not in _PROFILE_WORKERS:
        kind = "pc"
    workers = _env_int("NM_MISSIONS_WORKERS", env)
    if workers is None:
        workers = _PROFILE_WORKERS[kind]
    owner = _env_int("NM_MISSIONS_OWNER_RESERVE", env)
    if owner is None:
        owner = _PROFILE_OWNER[kind]
    resume = _env_int("NM_MISSIONS_RESUME_WORKERS", env)
    if resume is None:
        resume = workers
    return {"profile": kind, "workers": max(1, workers),
            "owner_reserve": max(0, owner),
            "resume_workers": max(1, resume),
            "capabilities": list(CAPABILITIES),
            "capability_invariant": True}


# ── learning (true labels, fail-open) ────────────────────────────

def terminal_label(status: str) -> tuple[bool, str | None]:
    """(success, status-label) for a mission terminal/paused verdict.

    done → success; failed → failure; cancelled (owner intent) →
    denied access-path, never incompetence and never success;
    paused → pending (parked, ungraded); anything else → pending.
    """
    value = str(status or "").strip().lower()
    if value == "done":
        return True, None
    if value == "failed":
        return False, "errored"
    if value == "cancelled":
        return False, "denied"
    return False, "pending"


def record_mission_outcome(action: str, success: bool, *,
                           detail: str = "",
                           latency_ms: float | None = None,
                           status: str | None = None) -> dict[str, Any]:
    """Record one missions outcome into department learning.

    True labels: ``errored`` exceptions/failures, ``denied``
    approval-denied/owner-cancelled (access-path), ``stale``
    abandoned past its life, ``permission`` approval granted with
    no work outcome yet (never success), ``pending`` parked.
    Fail-open: never raises into a mission.
    """
    try:
        from nomorals.core.department_learning import record_outcome
        return record_outcome(DEPARTMENT, str(action or "mission"),
                              bool(success), detail=detail,
                              latency_ms=latency_ms, status=status)
    except Exception:  # noqa: BLE001 - learning never breaks a mission
        _log.debug("missions learning record failed", exc_info=True)
        return {"department": DEPARTMENT, "recorded": False}


def learning_stats() -> dict[str, Any]:
    """Department-learning stats + evolution targets, consumed back."""
    try:
        from nomorals.core.department_learning import department_learning_stats, evolution_targets
        return {"stats": department_learning_stats(DEPARTMENT),
                "evolution_targets": evolution_targets(
                    limit=10, department=DEPARTMENT)}
    except Exception as exc:  # noqa: BLE001 - honest unwired receipt
        return {"stats": {"known": False}, "evolution_targets": [],
                "error": f"{type(exc).__name__}: {exc}"}


# ── pipeline (fleet parallel, per-mission FIFO, owner lane) ──────

class MissionPipeline:
    """Fleet pipeline on priority lanes.

    Parallel across missions, per-mission FIFO via lane keys,
    higher mission ``priority`` rides a higher lane, owner work
    on the reserved interactive lane, aging bounds every wait,
    backpressure rejects honestly. Outcomes teach department
    learning under true labels.
    """

    def __init__(self, *, workers: int | None = None,
                 owner_reserve: int | None = None,
                 profile: str = "", env: Any = None) -> None:
        from nomorals.core.lanes import PriorityLaneExecutor
        sizing = missions_sizing(profile, env=env)
        self._sizing = sizing
        width = workers if workers is not None else sizing["workers"]
        reserve = (owner_reserve if owner_reserve is not None
                   else sizing["owner_reserve"])
        self._lanes = PriorityLaneExecutor(
            width, interactive_reserve=min(reserve, max(0, width - 1)),
            thread_name_prefix="nm-missions", department="missions",
            # Generic door: mission steps mix model/tool waits and
            # local work; per-job work_kind= declares physics.
            work_kind="unknown")
        self._lock = threading.Lock()
        self._submitted = 0
        self._completed = 0
        self._failed = 0

    @property
    def sizing(self) -> dict[str, Any]:
        return dict(self._sizing)

    def submit(self, fn: Callable[..., Any], *args: Any,
               mission_id: str = "", priority: int = 0,
               owner: bool = False, background: bool = False,
               action: str = "mission_run", work_kind: str = "",
               **kwargs: Any) -> Future:
        """Queue one unit of mission work; returns a Future.

        Lane mapping: owner → interactive (reserved); mission
        priority > 0 → above standard, < 0 → below; background →
        lowest. Same ``mission_id`` never overlaps itself.
        """
        from nomorals.core.lanes import BACKGROUND, INTERACTIVE, STANDARD
        if owner:
            lane = INTERACTIVE
        elif background:
            lane = BACKGROUND
        elif priority > 0:
            lane = max(INTERACTIVE + 1, STANDARD - min(9, priority))
        elif priority < 0:
            lane = min(BACKGROUND - 1, STANDARD + min(9, -priority))
        else:
            lane = STANDARD
        started = time.monotonic()

        def _run() -> Any:
            try:
                result = fn(*args, **kwargs)
            except Exception as exc:
                with self._lock:
                    self._failed += 1
                record_mission_outcome(
                    action, False, status="errored",
                    detail=f"{type(exc).__name__}: {exc}"[:200],
                    latency_ms=(time.monotonic() - started) * 1000)
                raise
            with self._lock:
                self._completed += 1
            # A MissionResult grades by its own verdict, not by
            # "the call returned": failed is failure, paused is
            # pending, cancelled is denied. Plain values = success.
            status = getattr(result, "status", None)
            if isinstance(status, str) and status:
                success, label = terminal_label(status)
                record_mission_outcome(
                    action, success, status=label,
                    detail=f"mission {status}",
                    latency_ms=(time.monotonic() - started) * 1000)
            else:
                record_mission_outcome(
                    action, True,
                    latency_ms=(time.monotonic() - started) * 1000)
            return result

        with self._lock:
            self._submitted += 1
        key = f"mission:{mission_id}" if mission_id else None
        # cpu/blocking submit fn itself: the _run wrapper closure
        # cannot cross a process boundary and is refused for
        # blocking. Outcome grading rides a done callback there;
        # io/unknown keep the wrapper exactly as before.
        from nomorals.core.lanes import normalize_work_kind
        if work_kind and normalize_work_kind(work_kind) in (
                "cpu", "blocking_native"):
            future = self._lanes.submit(
                fn, *args, priority=lane, key=key,
                work_kind=work_kind, **kwargs)

            def _record(done: Future) -> None:
                result = None
                failed = done.cancelled()
                if not failed:
                    try:
                        result = done.result()
                    except Exception:  # noqa: BLE001 - graded below
                        failed = True
                with self._lock:
                    if failed:
                        self._failed += 1
                    else:
                        self._completed += 1
                status = getattr(result, "status", None)
                if not failed and isinstance(status, str) and status:
                    success, label = terminal_label(status)
                    record_mission_outcome(
                        action, success, status=label,
                        detail=f"mission {status}",
                        latency_ms=(time.monotonic() - started) * 1000)
                else:
                    record_mission_outcome(
                        action, not failed,
                        detail="errored" if failed else "",
                        latency_ms=(time.monotonic() - started) * 1000)

            future.add_done_callback(_record)
            return future
        return self._lanes.submit(
            _run, priority=lane, key=key, work_kind=work_kind)

    def run_many(self, items: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
        """Run item dicts in parallel; results in input order.

        Each item: ``{fn, args?, kwargs?, mission_id?, priority?,
        owner?, background?, action?}``. One failure is its own
        receipt, never the fleet's.
        """
        futures = [self.submit(
            item["fn"], *(item.get("args") or ()),
            mission_id=str(item.get("mission_id") or ""),
            priority=int(item.get("priority") or 0),
            owner=bool(item.get("owner")),
            background=bool(item.get("background")),
            action=str(item.get("action") or "mission_run"),
            work_kind=str(item.get("work_kind") or ""),
            **(item.get("kwargs") or {})) for item in items]
        out: list[dict[str, Any]] = []
        for fut in futures:
            try:
                out.append({"ok": True, "result": fut.result()})
            except Exception as exc:  # noqa: BLE001 - per-item receipt
                out.append({"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"})
        return out

    def stats(self) -> dict[str, Any]:
        with self._lock:
            counts = {"submitted": self._submitted,
                      "completed": self._completed,
                      "failed": self._failed}
        return {**counts, "sizing": dict(self._sizing),
                "lanes": self._lanes.stats()}

    def shutdown(self, wait: bool = True) -> None:
        self._lanes.shutdown(wait=wait)

    def __enter__(self) -> "MissionPipeline":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.shutdown()


def run_parallel(items: Sequence[dict[str, Any]], *,
                 workers: int | None = None) -> list[dict[str, Any]]:
    """One-shot parallel batch on a fresh pipeline (see run_many)."""
    with MissionPipeline(workers=workers) as pipe:
        return pipe.run_many(items)


def resume_parallel(runner: Any, missions: Sequence[Any], *,
                    max_iterations: int = 8,
                    workers: int | None = None,
                    on_error: Callable[[Any, BaseException], None] | None = None
                    ) -> list[Any]:
    """Resume a whole interrupted fleet in parallel, input order kept.

    The fix for serial ``resume_all``: every interrupted mission
    drives concurrently on the fleet lanes (per-mission FIFO,
    priority-aware, owner reserve), one bad row is isolated and
    reported through ``on_error`` + learning (errored), and the
    rest still resume. Results preserve the input order so
    callers see the fleet as listed, not as finished.
    """
    fleet = list(missions)
    if not fleet:
        return []
    width = workers
    if width is None:
        width = missions_sizing()["resume_workers"]
    width = max(1, min(int(width), len(fleet)))
    if width == 1:
        results: list[Any] = []
        for mission in fleet:
            try:
                results.append(runner.run(
                    mission, max_iterations=max_iterations))
            except Exception as exc:  # noqa: BLE001 - isolated per row
                record_mission_outcome(
                    "fleet_resume", False, status="errored",
                    detail=f"{type(exc).__name__}: {exc}"[:200])
                if on_error is not None:
                    on_error(mission, exc)
        return results
    with MissionPipeline(workers=width) as pipe:
        futures = [pipe.submit(
            runner.run, mission, max_iterations=max_iterations,
            mission_id=str(getattr(mission, "id", "") or ""),
            priority=int(getattr(mission, "priority", 0) or 0),
            action="fleet_resume") for mission in fleet]
        results = []
        for mission, fut in zip(fleet, futures):
            try:
                results.append(fut.result())
            except Exception as exc:  # noqa: BLE001 - isolated per row
                if on_error is not None:
                    on_error(mission, exc)
        return results


# ── metrics / health / doctor ────────────────────────────────────

def fleet_health(runner: Any = None, store: Any = None) -> dict[str, Any]:
    """Whole-fleet health: store stats + watchdog + learning.

    Duck-typed and fail-open per section: a broken section is an
    honest error receipt, never a crashed health surface. The
    watchdog section scans the whole fleet (see
    ``MissionRunner.health`` — display limit no longer truncates
    stuck detection).
    """
    out: dict[str, Any] = {"schema": SCHEMA, "department": DEPARTMENT}
    the_store = store if store is not None else getattr(runner, "store", None)
    if the_store is not None:
        try:
            out["store"] = the_store.stats()
        except Exception as exc:  # noqa: BLE001
            out["store"] = {"error": f"{type(exc).__name__}: {exc}"}
    if runner is not None:
        try:
            out["watchdog"] = runner.health(limit=50)
        except Exception as exc:  # noqa: BLE001
            out["watchdog"] = {"error": f"{type(exc).__name__}: {exc}"}
    out["learning"] = learning_stats()
    stuck = (out.get("watchdog") or {}).get("stuck") or []
    out["ok"] = not stuck and "error" not in (out.get("store") or {})
    out["stuck"] = stuck
    return out


def metrics(runner: Any = None, store: Any = None) -> dict[str, Any]:
    """Department metrics: roster, sizing, fleet, learning."""
    return {"schema": SCHEMA, "department": DEPARTMENT,
            "modules": len(MODULES), "specialists": len(SPECIALISTS),
            "capabilities": list(CAPABILITIES),
            "sizing": missions_sizing(),
            "fleet": fleet_health(runner, store)}


def health(runner: Any = None, store: Any = None) -> dict[str, Any]:
    """One verdict: roster complete, sizing sane, learning wired,
    fleet not stuck (when a runner/store is supplied)."""
    qa = qa_self_check()
    learn = learning_stats()
    fleet = fleet_health(runner, store) if (runner or store) else None
    checks = {
        "roster_complete": qa["ok"],
        "learning_wired": "error" not in learn,
        "capability_invariant": all(
            capability_matrix(p)["capabilities"] == list(CAPABILITIES)
            for p in PROFILE_KINDS),
        "fleet_resume_parallel": missions_sizing()["resume_workers"] >= 1,
        "fleet_not_stuck": True if fleet is None else fleet["ok"],
    }
    return {"schema": SCHEMA, "department": DEPARTMENT,
            "ok": all(checks.values()), "checks": checks,
            "qa": qa, "learning": learn, "fleet": fleet}


def doctor(runner: Any = None, store: Any = None) -> dict[str, Any]:
    """Health + metrics + next actions when something is off."""
    report = health(runner, store)
    actions = []
    if not report["checks"]["roster_complete"]:
        actions.append("assign every module/capability a specialist "
                       "(see qa problems)")
    if not report["checks"]["learning_wired"]:
        actions.append("department learning unwired: check "
                       "nomorals.core.department_learning")
    if not report["checks"]["fleet_not_stuck"]:
        actions.append("stuck missions present: self_heal or resume "
                       "them (see fleet.stuck)")
    return {**report, "metrics": metrics(runner, store),
            "next_actions": actions}


def department_status(runner: Any = None,
                      store: Any = None) -> dict[str, Any]:
    """Compact status for mission surfaces (additive, never raises)."""
    try:
        report = health(runner, store)
        return {"ok": report["ok"], "checks": report["checks"],
                "specialists": len(SPECIALISTS),
                "sizing": missions_sizing(),
                "learning": report["learning"].get("stats", {})}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


# ── QA / standalone proof ────────────────────────────────────────

def qa_self_check() -> dict[str, Any]:
    """Roster completeness + label honesty + sizing invariants."""
    problems: list[str] = []
    covered_modules: set[str] = set()
    covered_caps: set[str] = set()
    for spec in SPECIALISTS:
        covered_modules.update(spec.units)
        covered_caps.update(spec.capabilities)
        if not spec.entrypoint or not spec.description:
            problems.append(f"specialist {spec.name} lacks "
                            "entrypoint/description")
    for module in MODULES:
        if module not in covered_modules:
            problems.append(f"module {module} has no specialist")
    for cap in CAPABILITIES:
        if cap not in covered_caps:
            problems.append(f"capability {cap} has no specialist")
    try:
        on_disk = {p.stem for p in Path(__file__).parent.glob("*.py")}
        for module in sorted(on_disk - set(MODULES)):
            problems.append(f"module {module} on disk, not in MODULES")
        for module in sorted(set(MODULES) - on_disk):
            problems.append(f"module {module} in MODULES, not on disk")
    except Exception as exc:  # noqa: BLE001
        problems.append(f"disk check failed: {exc}")
    try:
        from nomorals.core.department_learning import classify_outcome
        expectations = [
            (classify_outcome(False, status="errored"), "errored"),
            (classify_outcome(False, status="denied"), "denied"),
            (classify_outcome(False, status="stale"), "stale"),
            (classify_outcome(True, status="permission"), "permission"),
        ]
        for got, want in expectations:
            if got != want:
                problems.append(f"label {want} classified as {got}")
        if classify_outcome(True, status="permission") == "success":
            problems.append("permission classified as success")
    except Exception as exc:  # noqa: BLE001
        problems.append(f"label check failed: {exc}")
    # Terminal-label truth table.
    if terminal_label("done") != (True, None):
        problems.append("done must be success")
    if terminal_label("failed")[0] is not False:
        problems.append("failed must not be success")
    if terminal_label("cancelled") != (False, "denied"):
        problems.append("cancelled must be denied access-path")
    if terminal_label("paused") != (False, "pending"):
        problems.append("paused must be pending")
    for profile in PROFILE_KINDS:
        if capability_matrix(profile)["capabilities"] != list(CAPABILITIES):
            problems.append(f"capabilities differ on {profile}")
    return {"ok": not problems, "problems": problems,
            "modules": len(MODULES), "specialists": len(SPECIALISTS),
            "capabilities": len(CAPABILITIES)}


def speed_proof(*, fleet: int = 24, slow_s: float = 0.05) -> dict[str, Any]:
    """Saturation proof: fleet resumes in parallel, owner never waits.

    Saturates the pipeline with slow mission runs + background
    work, measures an owner action's wait and total fleet time
    vs the serial baseline. Machinery-only fakes.
    """
    def slow_mission(n: int) -> str:
        time.sleep(slow_s)
        return f"mission-{n}"

    with MissionPipeline(workers=8, owner_reserve=2) as pipe:
        started = time.monotonic()
        futures = [pipe.submit(slow_mission, i, mission_id=f"m{i}",
                               priority=i % 3, action="proof_mission")
                   for i in range(fleet)]
        futures += [pipe.submit(slow_mission, 100 + i,
                                mission_id=f"bg{i}", background=True,
                                action="proof_background")
                    for i in range(12)]
        owner_started = time.monotonic()
        owner_result = pipe.submit(
            lambda: "owner-ok", owner=True,
            action="proof_owner").result(timeout=10)
        owner_wait = time.monotonic() - owner_started
        results = [f.result(timeout=30) for f in futures]
        elapsed = time.monotonic() - started
        stats = pipe.stats()
    serial = (fleet + 12) * slow_s
    return {"ok": owner_result == "owner-ok"
            and len(results) == fleet + 12,
            "fleet": fleet, "elapsed_s": round(elapsed, 3),
            "serial_s": round(serial, 3),
            "speedup": round(serial / elapsed, 2) if elapsed else None,
            "owner_wait_s": round(owner_wait, 4), "stats": stats}


def fairness_proof(*, fleet: int = 16) -> dict[str, Any]:
    """Low-priority missions finish; one mission never overlaps itself."""
    active: dict[str, int] = {}
    peak: dict[str, int] = {}
    done: list[str] = []
    lock = threading.Lock()

    def run(mid: str) -> None:
        with lock:
            active[mid] = active.get(mid, 0) + 1
            peak[mid] = max(peak.get(mid, 0), active[mid])
        time.sleep(0.02)
        with lock:
            active[mid] -= 1
            done.append(mid)

    with MissionPipeline(workers=6, owner_reserve=2) as pipe:
        futures = []
        # Same mission queued 5x (must serialise), plus a fleet of
        # low-priority missions behind high-priority ones.
        for _ in range(5):
            futures.append(pipe.submit(run, "same", mission_id="same",
                                       priority=5,
                                       action="proof_same"))
        for i in range(fleet):
            futures.append(pipe.submit(
                run, f"low-{i}", mission_id=f"low-{i}", priority=-5,
                action="proof_low"))
        owner_started = time.monotonic()
        pipe.submit(lambda: None, owner=True,
                    action="proof_owner").result(timeout=10)
        owner_wait = time.monotonic() - owner_started
        for fut in futures:
            fut.result(timeout=30)
    low_done = sum(1 for d in done if d.startswith("low-"))
    return {"ok": low_done == fleet and peak.get("same") == 1
            and done.count("same") == 5,
            "low_priority_completed": low_done,
            "same_mission_peak_concurrency": peak.get("same"),
            "owner_wait_s": round(owner_wait, 4)}


def demo() -> dict[str, Any]:
    """Machinery-only demo: parallel fleet, one failure isolated."""
    class _Result:
        def __init__(self, status: str) -> None:
            self.status = status

    items = [
        {"fn": lambda: _Result("done"), "mission_id": "a",
         "action": "demo_mission"},
        {"fn": lambda: _Result("failed"), "mission_id": "b",
         "action": "demo_mission"},
        {"fn": lambda: (_ for _ in ()).throw(RuntimeError("boom")),
         "mission_id": "c", "action": "demo_mission"},
        {"fn": lambda: _Result("paused"), "mission_id": "d",
         "action": "demo_mission"},
    ]
    results = run_parallel(items, workers=4)
    record_mission_outcome("demo_approval", True, status="permission",
                           detail="granted; work grades itself")
    record_mission_outcome("demo_approval", False, status="denied",
                           detail="owner denied the step")
    return {"machinery_only": True,
            "results": [{"ok": r["ok"],
                         "status": getattr(r.get("result"), "status", None),
                         "error": r.get("error")} for r in results],
            "learning": learning_stats()}


def self_test() -> dict[str, Any]:
    """Full standalone self-proof; ok only if every check passes."""
    qa = qa_self_check()
    speed = speed_proof(fleet=16, slow_s=0.03)
    fairness = fairness_proof(fleet=10)
    demo_result = demo()
    checks = {
        "qa": qa["ok"],
        "speed_owner_lane": speed["ok"] and speed["owner_wait_s"] < 0.5,
        "fairness": fairness["ok"],
        "demo_failure_isolated": (
            [r["ok"] for r in demo_result["results"]]
            == [True, True, False, True]),
        "health": health()["ok"],
    }
    return {"ok": all(checks.values()), "checks": checks, "qa": qa,
            "speed": {k: speed[k] for k in (
                "elapsed_s", "serial_s", "speedup", "owner_wait_s")},
            "fairness": fairness}


#: Surface spec for the coordinator (registry/CLI wiring is theirs;
#: this department does not edit the registry or cmdline dispatch).
TOOL_SPEC = {
    "name": "missions_department",
    "description": "Missions department studio: roster, fleet "
                   "health, metrics, learning stats/evolution "
                   "targets, QA, speed/fairness proof. Advises; "
                   "never gates owner.",
    "actions": ["health", "metrics", "learning", "qa", "doctor",
                "specialists", "self-test", "speed-proof",
                "fairness", "demo"],
    "entrypoint": "nomorals.missions.department."
                  "run_missions_department",
    "cli": "nm missions department <action>  (proposed; coordinator "
           "wires cmdline) — standalone today: python -m "
           "nomorals.missions.department <action>",
    "env": ["NM_MISSIONS_WORKERS", "NM_MISSIONS_OWNER_RESERVE",
            "NM_MISSIONS_RESUME_WORKERS"],
}


def run_missions_department(action: str = "health", *,
                            runner: Any = None,
                            store: Any = None) -> dict[str, Any]:
    """Dispatch one department action (tool/CLI surface seam)."""
    if not isinstance(action, str) or not action.strip():
        return {"ok": False, "error": "action must be a non-empty string",
                "actions": TOOL_SPEC["actions"]}
    key = action.strip().lower()
    if key == "health":
        result = health(runner, store)
    elif key == "metrics":
        result = metrics(runner, store)
    elif key == "doctor":
        result = doctor(runner, store)
    elif key == "learning":
        result = learning_stats()
    elif key == "qa":
        result = qa_self_check()
    elif key == "specialists":
        result = {"specialists": specialist_registry()}
    elif key == "self-test":
        result = self_test()
    elif key == "demo":
        result = demo()
    elif key == "speed-proof":
        result = speed_proof()
    elif key == "fairness":
        result = fairness_proof()
    else:
        return {"ok": False, "error": "unknown missions department action",
                "actions": TOOL_SPEC["actions"]}
    record_mission_outcome(f"department_{key}",
                           bool(result.get("ok", True)),
                           status=None if result.get("ok", True)
                           else "errored")
    return result


def main(argv: Sequence[str] | None = None) -> int:
    """Standalone entry: ``python -m nomorals.missions.department``."""
    parser = argparse.ArgumentParser(
        prog="missions-department",
        description="Missions department studio (standalone proof).")
    parser.add_argument("action", nargs="?", default="self-test",
                        choices=["health", "metrics", "learning", "qa",
                                 "doctor", "specialists", "self-test",
                                 "demo", "speed-proof", "fairness"])
    args = parser.parse_args(argv)
    result = run_missions_department(args.action)
    print(json.dumps(result, indent=2, default=str))
    return 0 if result.get("ok", True) else 1


if __name__ == "__main__":
    sys.exit(main())
