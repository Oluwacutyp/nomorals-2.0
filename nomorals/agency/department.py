"""The agency department: a complete corporation, one system.

Agency is the AGI spine — initiatives, deliberation, standing
authority, proactive triggers, rotation fairness, maker-checker
verification, follow-through, knowledge digestion, source health —
the organs that decide what the autonomous system does next and
prove it did it. The specialists existed; the department around
them did not: no learning loop (the systemic
``learning_evolution = 0``), no parallel deliberation/execution
lanes (rotation cycles ran one system at a time, deliberation
scored serially and wrote one event INSERT per initiative), no
unified health/metrics/QA surface, and no standalone proof.

This module is that corporation, composed into the one system:

- **Specialist registry** — named sub-departments covering EVERY
  module in the package. QA verifies every capability is owned and
  every module is covered.
- **Pipeline** — :class:`AgencyPipeline` on priority lanes
  (:class:`nomorals.core.lanes.PriorityLaneExecutor`): independent
  initiatives/objectives execute in parallel, per-objective FIFO
  (one objective never overlaps itself), a reserved owner lane
  background agency work can never starve, aging, backpressure.
  Deliberation scoring shards across lanes; selection itself stays
  one deterministic decision (parallel scoring, single verdict).
- **Honest evaluation** — deliberation estimates are labelled
  estimates; a completion is ``verified`` only via the maker-checker
  (or an explicit checker flag), otherwise ``unverified`` and never
  counted as a closed loop. Denied authority is an access-path
  outcome, never success and never department incompetence.
- **Learning/evolution** — every success AND failure on the
  department paths recorded through
  ``nomorals.core.department_learning.record_outcome`` under its
  true label; ``learning_stats`` consumes stats + evolution targets
  back. Fail-open: learning never breaks agency work.
- **Recovery** — boot reconcile (expired-lease recovery fenced
  against fresh claims), supervision watch re-registration,
  follow-through waits, source-health circuit breakers.
- **Profile-aware sizing, capability invariants** — lane widths
  adapt to profile/env; the capability set is identical on every
  profile. Owner env pins (``NM_AGENCY_WORKERS``,
  ``NM_AGENCY_OWNER_RESERVE``) win without limit.
- **Standalone proof** — ``python -m nomorals.agency.department
  health|metrics|learning|qa|self-test|demo|speed-proof|fairness``
  exercises the whole department on an in-memory store with a fake
  handler labelled machinery-only: no network, no credentials, no
  model calls.

Truly free posture: nothing here filters or moralises what the
owner directs the system to pursue; standing authority is the
owner's own grant surface, preserved exactly — this department
never mints, widens, or silently narrows it.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable, Sequence

__all__ = [
    "DEPARTMENT", "SCHEMA", "MODULES", "CAPABILITIES", "SPECIALISTS",
    "TOOL_SPEC", "specialist_registry", "agency_sizing",
    "capability_matrix", "metrics", "record_agency_outcome",
    "learning_stats", "AgencyPipeline", "deliberate_parallel",
    "execute_parallel", "launch_chosen_missions",
    "department_status", "health", "doctor",
    "qa_self_check", "self_test", "speed_proof", "fairness_proof",
    "demo", "run_agency_department", "main",
]

_log = logging.getLogger(__name__)

DEPARTMENT = "agency"
SCHEMA = "agency-department/1"

MODULES = (
    "__init__", "adapters", "adequacy", "checker", "deliberation",
    "digestion", "domains", "expansion", "failures", "followthrough",
    "initiatives", "knowledge", "proactive", "rotation",
    "sourcehealth", "sources_registry", "supervision", "systems",
    "views", "wiring", "department", 'query', '__main__')

CAPABILITIES = (
    "initiatives", "deliberation", "standing_authority",
    "proactive_triggers", "rotation_fairness", "verification",
    "followthrough", "knowledge", "digestion", "adequacy",
    "domain_loops", "expansion_systems", "source_health",
    "supervision_recovery", "owner_views", "composition_wiring",
    "mission_launch",
    "failure_ledger", "parallel_pipeline", "learning", "metrics",
    "doctor", 'parity_query')

PROFILE_KINDS = ("embedded", "termux", "mobile", "vps", "pc",
                 "workstation")
_PROFILE_WORKERS = {"embedded": 2, "termux": 4, "mobile": 4,
                    "vps": 4, "pc": 8, "workstation": 16}


@dataclass(frozen=True)
class Specialist:
    name: str
    unit: str
    capabilities: tuple[str, ...]
    backends: tuple[str, ...]
    entrypoint: str
    description: str

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "unit": self.unit,
                "capabilities": list(self.capabilities),
                "backends": list(self.backends),
                "entrypoint": self.entrypoint,
                "description": self.description}


def _spec(name, unit, caps, entry, desc):
    return Specialist(name, unit, caps, ("injected-organs", "durable-store"),
                      entry, desc)


SPECIALISTS: tuple[Specialist, ...] = (
    _spec("initiative-backlog", "initiatives", ("initiatives",),
          "nomorals.agency.initiatives.InitiativeStore",
          "Durable initiative backlog: next-action/wake/blocker "
          "invariant, lease fencing, dedupe merge, lineage."),
    _spec("deliberation", "deliberation",
          ("deliberation", "mission_launch"),
          "nomorals.agency.deliberation.DeliberationLoop",
          "Deterministic ranking with unbounded aging, starvation "
          "reservation, dependency gating, exploration share; the "
          "chooser above canonical missions (launch_chosen_missions "
          "creates verdict-carrying missions on the TaskGraph)."),
    _spec("standing-authority", "adapters", ("standing_authority",),
          "nomorals.agency.adapters.AgencyAuthority",
          "Owner standing authority mapped onto policy gradient + "
          "payment mandate; never minted or widened here."),
    _spec("organ-adapters", "adapters", ("domain_loops",),
          "nomorals.agency.adapters.build_adapters",
          "Deals/weather/news/social/leads/gigs/planner adapters "
          "over injected real organs."),
    _spec("proactive-triggers", "proactive", ("proactive_triggers",),
          "nomorals.agency.proactive.detect_triggers",
          "Systems notice events/changes/silence and initiate work "
          "through the lifecycle, durable dedupe state."),
    _spec("rotation-fairness", "rotation", ("rotation_fairness",),
          "nomorals.agency.rotation.RotationScheduler",
          "Weighted fair queuing, bounded preemption, cooldowns, "
          "duplicate-work claims; thread-safe for parallel lanes."),
    _spec("maker-checker", "checker", ("verification",),
          "nomorals.agency.checker.Checker",
          "Independent re-read verification; vacuous claims fail "
          "closed, unverified is never verified."),
    _spec("followthrough", "followthrough", ("followthrough",),
          "nomorals.agency.followthrough.PlanTracker",
          "Waiting states with correlation/trigger/review/expiry "
          "and canonical stop reasons."),
    _spec("knowledge-base", "knowledge", ("knowledge",),
          "nomorals.agency.knowledge.KnowledgeStore",
          "Always-growing deduped knowledge with corroboration and "
          "freshness; expired never served as fresh."),
    _spec("digestion", "digestion", ("digestion",),
          "nomorals.agency.digestion.digest",
          "Source to claims to knowledge/decision/action deltas; "
          "action NONE is a valid answer."),
    _spec("adequacy-gate", "adequacy", ("adequacy",),
          "nomorals.agency.adequacy.assess_gap_adequacy",
          "Evidence-supported gap resolution: distinct registrable "
          "domains, relevance, subquestions, contradictions kept."),
    _spec("domain-lifecycles", "domains", ("domain_loops",),
          "nomorals.agency.domains.advance_lead",
          "Validated lead/gig/deal/weather/news/social lifecycles "
          "and honest scoring."),
    _spec("core-systems", "systems", ("domain_loops", "deliberation"),
          "nomorals.agency.systems.ActiveSystems",
          "The eleven core systems: standing initiatives, rotation "
          "turns, proactive scan, maker-checker completions."),
    _spec("expansion-systems", "expansion", ("expansion_systems",),
          "nomorals.agency.expansion.ExpansionSystems",
          "Second-wave systems on the same scheduler and stores — "
          "one capacity pool, no parallel system."),
    _spec("source-health", "sourcehealth", ("source_health",),
          "nomorals.agency.sourcehealth.SourceHealth",
          "Per-source live verification + circuit breaker; only "
          "verified-live sources in an active chain."),
    _spec("sources-registry", "sources_registry", ("source_health",),
          "nomorals.agency.sources_registry.collect",
          "Single-sourced registry of every verifiable source."),
    _spec("supervision", "supervision", ("supervision_recovery",),
          "nomorals.agency.supervision.BootSupervisor",
          "Boot reconcile: lease recovery, missed-check coalescing, "
          "idempotent watch re-registration."),
    _spec("owner-views", "views", ("owner_views",),
          "nomorals.agency.views.now_view",
          "Now / since / why views and reconciled agenda; closed "
          "loops are verified completions only."),
    _spec("composition-wiring", "wiring", ("composition_wiring",),
          "nomorals.agency.wiring.boot_agency",
          "One composition root for scheduled + interactive agency."),
    _spec("failure-ledger", "failures", ("failure_ledger",),
          "nomorals.agency.failures.record_failure",
          "Durable ledger so degraded paths never read as healthy."),
    _spec("package-surface", "__init__", ("composition_wiring",),
          "nomorals.agency",
          "Package exports: the agency surface in one place."),
    _spec('parity-query', 'query', ('parity_query',), 'nomorals.agency.query.agency_query',
          'One validated parity surface: catalog counts create nothing, caller content tenant+owner scoped, corrupt/symlinked store refused never emptied.'),
    _spec("department-pipeline", "department",
          ("parallel_pipeline", "learning", "metrics", "doctor"),
          "nomorals.agency.department.AgencyPipeline",
          "Parallel deliberation/execution lanes, learning loop, "
          "health/metrics/QA, standalone proof."),
)

TOOL_SPEC = {
    "name": "agency_department",
    "description": ("Agency department: health, metrics, learning, QA, "
                    "fairness/speed proofs. Complete corporation, "
                    "standalone-proven, learns success and failure."),
    "department_actions": ("health", "metrics", "learning", "qa",
                           "status", "capabilities", "demo",
                           "speed_proof", "fairness"),
    "handler": "nomorals.agency.department.run_agency_department",
    "parameters": {"action": "str — one of department_actions"},
}


def specialist_registry() -> dict[str, Any]:
    owners: dict[str, list[str]] = {}
    units: set[str] = set()
    for spec in SPECIALISTS:
        units.add(spec.unit)
        for cap in spec.capabilities:
            owners.setdefault(cap, []).append(spec.name)
    return {
        "department": DEPARTMENT, "schema": SCHEMA,
        "specialists": [s.to_dict() for s in SPECIALISTS],
        "capabilities": list(CAPABILITIES),
        "capability_owners": owners,
        "unowned_capabilities": [c for c in CAPABILITIES if c not in owners],
        "modules": list(MODULES),
        "uncovered_modules": [m for m in MODULES
                              if m not in units
                              and m != "__main__"],
    }


def agency_sizing(profile_kind: str = "") -> dict[str, Any]:
    """Lane widths adapt; capabilities never do. Owner pins unlimited."""
    if profile_kind is not None and not isinstance(profile_kind, str):
        raise ValueError("profile_kind must be a string")
    kind = (profile_kind or "").strip().lower()
    workers = _PROFILE_WORKERS.get(kind, 8)
    source = f"profile:{kind}" if kind in _PROFILE_WORKERS else "default"
    raw = os.environ.get("NM_AGENCY_WORKERS", "").strip()
    if raw:
        try:
            workers = max(1, int(raw)); source = "env NM_AGENCY_WORKERS"
        except ValueError:
            pass
    reserve = 1
    raw_r = os.environ.get("NM_AGENCY_OWNER_RESERVE", "").strip()
    if raw_r:
        try:
            reserve = max(0, int(raw_r))
        except ValueError:
            pass
    return {"profile_kind": kind or "detected", "workers": workers,
            "owner_reserve": reserve, "sizing_source": source,
            "capabilities": list(CAPABILITIES)}


def capability_matrix() -> dict[str, Any]:
    per_profile = {k: agency_sizing(k)["capabilities"]
                   for k in PROFILE_KINDS}
    invariant = all(v == list(CAPABILITIES) for v in per_profile.values())
    return {"capabilities": list(CAPABILITIES),
            "per_profile": per_profile,
            "capability_invariant_holds": invariant}


# -- metrics + learning -----------------------------------------------------

class _Metrics:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._actions: dict[str, dict[str, Any]] = {}
        self._audit: deque[dict[str, Any]] = deque(maxlen=512)
        self._started_at = time.time()

    def record(self, action, success, *, latency_ms=None, label=""):
        try:
            with self._lock:
                row = self._actions.setdefault(action, {
                    "success": 0, "failure": 0, "denied": 0,
                    "latency_ms_total": 0.0, "latency_ms_max": 0.0,
                    "last_label": "", "last_at": 0.0})
                if label in ("denied", "permission"):
                    row["denied"] += 1
                elif success:
                    row["success"] += 1
                else:
                    row["failure"] += 1
                if latency_ms is not None:
                    row["latency_ms_total"] += float(latency_ms)
                    row["latency_ms_max"] = max(row["latency_ms_max"],
                                                float(latency_ms))
                row["last_label"] = label or ("success" if success
                                              else "failure")
                row["last_at"] = time.time()
                self._audit.append({"action": action,
                                    "success": bool(success),
                                    "label": row["last_label"],
                                    "at": row["last_at"]})
        except Exception:  # noqa: BLE001
            _log.debug("agency metrics record failed", exc_info=True)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            actions = {}
            for name, row in sorted(self._actions.items()):
                total = row["success"] + row["failure"] + row["denied"]
                graded = row["success"] + row["failure"]
                actions[name] = {
                    **row, "total": total,
                    "success_rate": (round(row["success"] / graded, 4)
                                     if graded else None),
                    "latency_ms_mean": (round(row["latency_ms_total"]
                                              / total, 3) if total
                                        else None)}
            return {"department": DEPARTMENT,
                    "started_at": self._started_at, "actions": actions,
                    "audit_tail": list(self._audit)[-20:]}


_METRICS = _Metrics()


def metrics() -> dict[str, Any]:
    return _METRICS.snapshot()


def _learning_enabled() -> bool:
    raw = (os.environ.get("NM_AGENCY_LEARNING") or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


def record_agency_outcome(action: str, success: bool, *,
                          detail: str = "",
                          latency_ms: float | None = None,
                          status: str | None = None) -> dict[str, Any]:
    """Record one agency outcome, success AND failure, true label."""
    if not isinstance(action, str) or not action.strip():
        raise ValueError("action must be a non-empty string")
    if not isinstance(success, bool):
        raise ValueError("success must be a boolean")
    if detail is not None and not isinstance(detail, str):
        raise ValueError("detail must be a string")
    if latency_ms is not None and (
            isinstance(latency_ms, bool)
            or not isinstance(latency_ms, (int, float))
            or latency_ms != latency_ms
            or latency_ms in (float("inf"), float("-inf"))
            or latency_ms < 0):
        raise ValueError("latency_ms must be a number >= 0")
    if status is not None and not isinstance(status, str):
        raise ValueError("status must be a string")
    label = status or ("success" if success else "failure")
    _METRICS.record(action, success, latency_ms=latency_ms, label=label)
    if not _learning_enabled():
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "reason": "owner disabled learning"}
    try:
        from ..core.department_learning import record_outcome
        if status:
            return record_outcome(DEPARTMENT, action, False,
                                  detail=detail, latency_ms=latency_ms,
                                  status=status)
        return record_outcome(DEPARTMENT, action, bool(success),
                              detail=detail, latency_ms=latency_ms)
    except Exception as exc:  # noqa: BLE001 - fail-open
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "error": str(exc)}


def learning_stats() -> dict[str, Any]:
    out: dict[str, Any] = {"department": DEPARTMENT,
                           "local_metrics": metrics()}
    try:
        from ..core.department_learning import department_learning_stats, evolution_targets
        out["shared"] = department_learning_stats(DEPARTMENT)
        out["evolution_targets"] = evolution_targets(department=DEPARTMENT)
        out["shared_available"] = True
    except Exception as exc:  # noqa: BLE001
        out["shared_available"] = False
        out["shared_error"] = f"{type(exc).__name__}: {exc}"
    return out


# -- parallel pipeline --------------------------------------------------------

class AgencyPipeline:
    """Priority lanes for agency work: parallel across objectives,
    FIFO within one objective, reserved owner lane."""

    def __init__(self, workers: int | None = None, *,
                 owner_reserve: int | None = None) -> None:
        from ..core.lanes import PriorityLaneExecutor
        sizing = agency_sizing()
        self._executor = PriorityLaneExecutor(
            workers=workers or sizing["workers"],
            interactive_reserve=(sizing["owner_reserve"]
                                 if owner_reserve is None
                                 else owner_reserve),
            thread_name_prefix="nm-agency", department="agency", work_kind="unknown")

    def submit(self, fn: Callable[..., Any], *args: Any,
               objective: str = "", owner: bool = False) -> Any:
        from ..core.lanes import BACKGROUND, INTERACTIVE, STANDARD
        priority = INTERACTIVE if owner else (
            STANDARD if objective else BACKGROUND)
        return self._executor.submit(fn, *args, priority=priority,
                                     key=objective or None)

    def stats(self) -> dict[str, Any]:
        return self._executor.stats()

    def shutdown(self, wait: bool = True) -> None:
        self._executor.shutdown(wait=wait)


def deliberate_parallel(store: Any, *, capacity: int = 3,
                        now: float | None = None,
                        workers: int = 8) -> dict[str, Any]:
    """Score in parallel shards; choose with one deterministic verdict.

    Returns chosen ids + the explain table. Scoring is the parallel
    part; selection stays single-threaded so fairness rules
    (critical/starvation/exploration/dependencies) decide once.
    """
    from .deliberation import DeliberationLoop, score
    started = time.perf_counter()
    now = time.time() if now is None else now
    active = store.list_active()
    pipeline = AgencyPipeline(workers=workers)
    try:
        shards = [active[i::workers] for i in range(workers) if active[i::workers]]
        futs = [pipeline.submit(
            lambda shard=shard: [(it.id, score(it, now=now))
                                 for it in shard],
            objective=f"deliberate-{i}")
            for i, shard in enumerate(shards)]
        scores: dict[str, float] = {}
        for fut in futs:
            scores.update(dict(fut.result()))
    finally:
        pipeline.shutdown()
    loop = DeliberationLoop(store)
    chosen = loop.choose(now=now, capacity=capacity)
    elapsed_ms = (time.perf_counter() - started) * 1000
    record_agency_outcome("deliberate", True, latency_ms=elapsed_ms,
                          detail=f"active={len(active)} chosen={len(chosen)}")
    return {"chosen": [it.id for it in chosen],
            "scores_estimate": scores,
            "explain": loop.explain(now=now),
            "elapsed_ms": round(elapsed_ms, 3),
            "machinery_only": False}


def execute_parallel(store: Any, handler: Callable[[Any], dict[str, Any]],
                     *, capacity: int = 8, now: float | None = None,
                     workers: int = 8, owner: bool = False,
                     checker: Any = None) -> dict[str, Any]:
    """Deliberate, claim, and execute chosen initiatives in parallel.

    Handler work runs on lanes in parallel (per-objective FIFO);
    commits (store mutations + learning records) apply serially
    after — parallel execution, ordered commit. Thread-contended
    DB/learning writes inside the lanes measurably ate the speedup.

    ``handler(initiative) -> {ok, stop_reason, verification, blocker,
    next_action, next_review_at, denied}``. Completions go through
    the maker-checker when supplied; without a checker pass the
    completion is recorded UNVERIFIED. Denied authority advances
    with a blocker and records the denied (access-path) label.
    """
    from .deliberation import DeliberationLoop
    started = time.perf_counter()
    now = time.time() if now is None else now
    chosen = DeliberationLoop(store).choose(now=now, capacity=capacity)
    tokens = store.claim_many([it.id for it in chosen],
                              owner="agency-department",
                              lease_s=600, now=now)
    claimed = [(it, tokens[it.id]) for it in chosen if it.id in tokens]
    pipeline = AgencyPipeline(workers=workers)

    def _run(it):
        t0 = time.perf_counter()
        try:
            outcome = handler(it) or {}
        except Exception as exc:  # noqa: BLE001 - per-initiative isolation
            outcome = {"ok": False,
                       "error": f"{type(exc).__name__}: {exc}"}
        return outcome, (time.perf_counter() - t0) * 1000

    try:
        futs = [(it, token, pipeline.submit(
            _run, it, objective=it.objective or it.id, owner=owner))
            for it, token in claimed]
        ran = [(it, token, *fut.result()) for it, token, fut in futs]
    finally:
        pipeline.shutdown()

    results: list[dict[str, Any]] = []
    for it, token, outcome, latency in ran:
        entry = {"id": it.id, "objective": it.objective}
        try:
            if outcome.get("denied"):
                store.advance(it.id, blocker=str(
                    outcome.get("blocker") or "authority denied"),
                    next_review_at=now + 3600, lease_token=token, now=now)
                record_agency_outcome("execute", False, status="denied",
                                      latency_ms=latency,
                                      detail=it.objective)
                entry["result"] = "denied"
                store.release(it.id, owner="agency-department",
                              lease_token=token)
            elif outcome.get("ok"):
                verification = dict(outcome.get("verification") or {})
                verified = False
                rejected = False
                if checker is not None:
                    check = checker.verify(it.objective, verification)
                    verified = bool(getattr(check, "passed", False))
                    verification["maker_checker"] = {
                        "passed": verified,
                        "checks": list(getattr(check, "checks", [])),
                        "reason": getattr(check, "reason", "")}
                    rejected = not verified
                if rejected:
                    store.advance(it.id, blocker="maker-checker rejected: "
                                  + str(verification["maker_checker"]
                                        ["reason"]),
                                  next_review_at=now + 3600,
                                  lease_token=token, now=now)
                    record_agency_outcome(
                        "execute", False, latency_ms=latency,
                        detail=f"checker rejected {it.objective}")
                    entry["result"] = "checker_rejected"
                    store.release(it.id, owner="agency-department",
                                  lease_token=token)
                else:
                    if verified:
                        verification["verified"] = True
                    store.complete(it.id, stop_reason=str(
                        outcome.get("stop_reason") or "delivered"),
                        verification=verification, lease_token=token)
                    record_agency_outcome("execute", True,
                                          latency_ms=latency,
                                          detail=it.objective)
                    entry["result"] = ("completed_verified" if verified
                                       else "completed_unverified")
            else:
                store.advance(
                    it.id,
                    next_action=outcome.get("next_action") or it.next_action,
                    blocker=outcome.get("blocker"),
                    next_review_at=outcome.get("next_review_at",
                                               now + 3600),
                    evidence=str(outcome.get("error") or ""),
                    lease_token=token, now=now)
                record_agency_outcome(
                    "execute", False, latency_ms=latency,
                    status="errored" if outcome.get("error") else None,
                    detail=str(outcome.get("error") or it.objective))
                entry["result"] = "advanced"
                store.release(it.id, owner="agency-department",
                              lease_token=token)
        except Exception as exc:  # noqa: BLE001
            entry["result"] = f"error:{type(exc).__name__}:{exc}"
            record_agency_outcome("execute", False, status="errored",
                                  latency_ms=latency, detail=str(exc))
        results.append(entry)
    elapsed_ms = (time.perf_counter() - started) * 1000
    return {"chosen": [it.id for it in chosen],
            "claimed": [it.id for it, _ in claimed],
            "results": sorted(results, key=lambda r: r["id"]),
            "elapsed_ms": round(elapsed_ms, 3)}



def launch_chosen_missions(store: Any, *, db: Any = None,
                           mission_store: Any = None,
                           capacity: int = 3,
                           now: float | None = None,
                           owner: bool = False) -> dict[str, Any]:
    """Agency chooser ABOVE canonical missions (wave 17).

    Deliberation chooses (one deterministic verdict, fairness rules
    intact); each chosen initiative becomes a canonical mission —
    a row in the missions store carrying the ONE plan verdict,
    executing on the TaskGraph substrate — instead of agency
    running a private execution loop. The initiative is claimed
    under lease and advanced with the mission id as its next
    action evidence; mission completion/failure learning flows
    back through the missions department. Creating the mission is
    the launch; driving it is the mission runner's job (the caller
    may run/resume it immediately or let boot-resume pick it up).
    """
    from .deliberation import DeliberationLoop
    started = time.perf_counter()
    now = time.time() if now is None else now
    chosen = DeliberationLoop(store).choose(now=now, capacity=capacity)
    if mission_store is None:
        if db is None:
            db = getattr(store, "db", None)
        if db is None:
            record_agency_outcome(
                "launch_missions", False, status="denied",
                detail="no db for canonical mission store")
            return {"chosen": [it.id for it in chosen], "missions": [],
                    "error": "no db for canonical mission store"}
        from ..missions.mission import MissionStore
        mission_store = MissionStore(db)
    tokens = store.claim_many([it.id for it in chosen],
                              owner="agency-chooser",
                              lease_s=600, now=now)
    from ..planning.verdict import verdict_from_steps
    launched: list[dict[str, Any]] = []
    for it in chosen:
        token = tokens.get(it.id)
        if token is None:
            launched.append({"initiative_id": it.id,
                             "result": "claim_lost"})
            continue
        goal = it.outcome or it.objective or it.next_action
        verdict = verdict_from_steps(
            "agency-chooser", goal, [{
                "id": "execute", "name": it.next_action or "execute",
                "goal": it.next_action or goal, "role": "execution",
                "criteria": (it.verification or {}).get("criteria")
                or "initiative outcome delivered with evidence",
                "owner": owner,
                "payload": {"initiative_id": it.id,
                            "kind": it.kind,
                            "evidence": it.evidence},
            }],
            evidence={"initiative_id": it.id, "objective": it.objective,
                      "chooser": "deliberation"})
        try:
            mission = mission_store.create_new(
                goal, name=(it.objective or goal)[:60],
                state={"plan": verdict.mission_plan_entries(),
                       "plan_verdict": verdict.to_dict(),
                       "task_graph": {"schema": verdict.schema,
                                      "status": verdict.status,
                                      "levels": verdict.levels(),
                                      "deps": verdict.deps},
                       "agency_initiative_id": it.id},
                metadata={"source": "agency-chooser",
                          "initiative_id": it.id,
                          "owner": bool(owner)},
                tags=["agency", it.kind])
            verdict.mission_id = mission.id
            mission.state["plan_verdict"] = verdict.to_dict()
            mission_store.save(mission)
        except Exception as exc:  # noqa: BLE001 - per-initiative isolation
            record_agency_outcome(
                "launch_missions", False, status="errored",
                detail=f"{it.id}: {exc}")
            store.release(it.id, owner="agency-chooser",
                          lease_token=token)
            launched.append({"initiative_id": it.id,
                             "result": f"error:{type(exc).__name__}:{exc}"})
            continue
        store.advance(
            it.id, next_action=f"mission {mission.id} launched",
            evidence=f"canonical mission {mission.id}",
            next_review_at=now + 3600, lease_token=token, now=now)
        store.release(it.id, owner="agency-chooser",
                      lease_token=token)
        launched.append({"initiative_id": it.id,
                         "mission_id": mission.id,
                         "verdict_status": verdict.status,
                         "result": "launched"})
    elapsed_ms = (time.perf_counter() - started) * 1000
    ok = all(entry["result"] == "launched" for entry in launched)
    record_agency_outcome(
        "launch_missions", ok, latency_ms=elapsed_ms,
        status=None if ok else "errored",
        detail=f"chosen={len(chosen)} launched="
               f"{sum(1 for e in launched if e['result'] == 'launched')}")
    return {"chosen": [it.id for it in chosen], "missions": launched,
            "elapsed_ms": round(elapsed_ms, 3)}


# -- health / QA / proof ------------------------------------------------------

def department_status() -> dict[str, Any]:
    return {"ok": True, "department": DEPARTMENT, "schema": SCHEMA,
            "registry": specialist_registry(),
            "sizing": agency_sizing(),
            "capability_invariant_holds":
                capability_matrix()["capability_invariant_holds"],
            "metrics": metrics(), "learning": learning_stats(),
            "tool_spec": TOOL_SPEC}


def health() -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    def check(name, ok, detail=""):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    registry = specialist_registry()
    check("specialists-own-capabilities",
          not registry["unowned_capabilities"],
          f"{len(registry['specialists'])} specialists, "
          f"{len(CAPABILITIES)} capabilities")
    check("modules-covered", not registry["uncovered_modules"],
          f"{len(MODULES)} modules covered")
    check("capability-invariant",
          capability_matrix()["capability_invariant_holds"],
          "identical capability set on every profile kind")
    try:
        import importlib
        for module in MODULES:
            if module != "__init__":
                importlib.import_module(f"nomorals.agency.{module}")
        check("modules-importable", True, ", ".join(MODULES))
    except Exception as exc:  # noqa: BLE001
        check("modules-importable", False, str(exc))
    stats = learning_stats()
    check("learning-wired", bool(stats.get("shared_available")),
          "department_learning stats + evolution targets consumed")
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks,
            "metrics": metrics()}


def doctor() -> dict[str, Any]:
    report = health()
    report["sizing"] = agency_sizing()
    report["recovery"] = (
        "boot reconcile recovers expired leases fenced against fresh "
        "claims; supervision coalesces missed checks; follow-through "
        "waits expire honestly; source-health circuit breakers stand "
        "down dead sources; unverified completions never count as "
        "closed loops")
    return report


def _memory_store():
    from ..storage.db import Database
    from .initiatives import InitiativeStore
    return InitiativeStore(Database(":memory:"))


def qa_self_check() -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    def check(name, ok, detail=""):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    registry = specialist_registry()
    check("capabilities-owned", not registry["unowned_capabilities"])
    check("modules-covered", not registry["uncovered_modules"])
    check("capability-invariant",
          capability_matrix()["capability_invariant_holds"])
    try:
        from ..core.department_learning import classify_outcome
        check("true-labels",
              classify_outcome(False, "boom", "errored") == "errored"
              and classify_outcome(False, "", "denied") == "denied"
              and classify_outcome(True, "", "permission") == "permission"
              and classify_outcome(False, "", "stale") == "stale",
              "errored=failure, denied=access-path, stale=failure, "
              "permission never success")
    except Exception as exc:  # noqa: BLE001
        check("true-labels", False, str(exc))
    # Machinery checks on an in-memory store (fake data, labelled).
    try:
        from .checker import Checker
        from .deliberation import DeliberationLoop
        from .initiatives import Initiative
        now = time.time()
        store = _memory_store()
        old = store.create(Initiative(
            outcome="old low value", kind="standing", objective="qa",
            next_action="work", benefit=0.01, priority=0.1,
            created_at=now - 7 * 86400), now=now - 7 * 86400)
        for i in range(5):
            store.create(Initiative(
                outcome=f"fresh {i}", objective="qa",
                next_action="work", benefit=10.0, priority=1.0), now=now)
        chosen = DeliberationLoop(store).choose(now=now, capacity=2)
        check("no-starvation", old.id in {c.id for c in chosen},
              "7-day-old initiative guaranteed a slot")
        check("checker-fail-closed",
              not Checker().verify("news", {}, adapters={"news": object()})
              .passed,
              "vacuous claim never verifies")
    except Exception as exc:  # noqa: BLE001
        check("machinery", False, f"{type(exc).__name__}: {exc}")
    check("tool-spec", TOOL_SPEC["name"] == "agency_department"
          and bool(TOOL_SPEC["department_actions"]))
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks,
            "machinery_only": True}


def self_test() -> dict[str, Any]:
    """Whole-department proof on in-memory store + fake handler.

    Machinery-only: the handler is a labelled fake; no network, no
    credentials, no model calls, no real organ work claimed.
    """
    from .initiatives import Initiative
    from .rotation import RotationScheduler, SystemSlot, WorkResult
    from .supervision import BootSupervisor
    now = time.time()
    store = _memory_store()
    dep = store.create(Initiative(
        outcome="prerequisite", objective="alpha", next_action="do dep"),
        now=now)
    for i in range(6):
        store.create(Initiative(
            outcome=f"task {i}", objective=f"obj-{i % 3}",
            next_action="work", benefit=float(i),
            dependencies=[dep.id] if i == 0 else []), now=now)

    def fake_handler(it):
        time.sleep(0.02)
        return {"ok": True, "stop_reason": "delivered",
                "verification": {"fake": True}}

    first = execute_parallel(store, fake_handler, capacity=8, now=now)
    second = execute_parallel(store, fake_handler, capacity=8, now=now)
    sched = RotationScheduler()
    for name in ("a", "b", "c"):
        sched.register(SystemSlot(name=name))
    alloc = sched.allocate_cycle(total_budget=600.0)
    for name in ("a", "b", "c"):
        sched.record_result(name, WorkResult(useful=True, cost=1.0), now=now)
    boot = BootSupervisor(store).reconcile(now=now)
    agenda_ok = True
    from .views import reconciled_agenda
    agenda = reconciled_agenda(store, now=now)
    agenda_ok = agenda["closed_loops"] == []  # fake = unverified
    ok = (len(first["results"]) >= 6 and len(second["results"]) >= 1
          and abs(sum(alloc.values()) - 600.0) < 1e-6 and agenda_ok)
    record_agency_outcome("self_test", ok,
                          detail="machinery-only fake handler")
    return {"ok": ok, "machinery_only": True,
            "first": first, "second": second,
            "allocation": alloc, "boot": boot,
            "unverified_completed": len(agenda["unverified_completed"]),
            "fairness": sched.fairness_stats()}


def speed_proof(initiatives: int = 24, *, workers: int = 8,
                handler_s: float = 0.05) -> dict[str, Any]:
    """Measured parallel execution + owner-lane wait under saturation."""
    if isinstance(initiatives, bool) \
            or not isinstance(initiatives, int) or initiatives < 1:
        raise ValueError(
            "initiatives must be a whole number >= 1 (0 is "
            "named, never defaulted)")
    if isinstance(workers, bool) or not isinstance(workers, int) \
            or workers < 1:
        raise ValueError("workers must be a whole number >= 1")
    if isinstance(handler_s, bool) or not isinstance(
            handler_s, (int, float)) or handler_s < 0:
        raise ValueError("handler_s must be a number >= 0")
    from .initiatives import Initiative
    now = time.time()
    store = _memory_store()
    for i in range(initiatives):
        store.create(Initiative(
            outcome=f"speed {i}", objective=f"obj-{i}",
            next_action="work", benefit=1.0), now=now)

    def fake_handler(it):
        time.sleep(handler_s)
        return {"ok": True, "stop_reason": "delivered",
                "verification": {"fake": True}}

    serial_estimate_s = initiatives * handler_s
    result = execute_parallel(store, fake_handler,
                              capacity=initiatives, now=now,
                              workers=workers)
    # Owner lane: saturate background, owner must not queue behind it.
    pipeline = AgencyPipeline(workers=4, owner_reserve=1)
    try:
        blockers = [pipeline.submit(time.sleep, 0.3,
                                    objective=f"bg-{i}")
                    for i in range(8)]
        t0 = time.perf_counter()
        owner_fut = pipeline.submit(lambda: "owner", owner=True)
        owner_value = owner_fut.result()
        owner_wait_s = time.perf_counter() - t0
        for fut in blockers:
            fut.result()
    finally:
        pipeline.shutdown()
    parallel_s = result["elapsed_ms"] / 1000
    return {"ok": parallel_s < serial_estimate_s / 2
            and owner_wait_s < 0.25 and owner_value == "owner",
            "machinery_only": True, "initiatives": initiatives,
            "workers": workers, "handler_s": handler_s,
            "serial_estimate_s": round(serial_estimate_s, 3),
            "parallel_s": round(parallel_s, 3),
            "speedup": round(serial_estimate_s / parallel_s, 2)
            if parallel_s else None,
            "owner_wait_s": round(owner_wait_s, 4),
            "results": len(result["results"])}


def fairness_proof(rounds: int = 60) -> dict[str, Any]:
    """No-starvation proof: rotation shares + deliberation aging."""
    from .deliberation import DeliberationLoop
    from .initiatives import Initiative
    from .rotation import RotationScheduler, SystemSlot, WorkResult
    now = time.time()
    sched = RotationScheduler()
    names = ["alpha", "beta", "gamma", "delta"]
    for name in names:
        sched.register(SystemSlot(name=name))
    counts = {n: 0 for n in names}
    for _ in range(rounds):
        nxt = sched.next_system(runnable=set(names), now=now)
        counts[nxt] += 1
        sched.record_result(nxt, WorkResult(useful=True, cost=1.0),
                            now=now)
    store = _memory_store()
    old = store.create(Initiative(
        outcome="ancient", objective="fair", next_action="work",
        benefit=0.0, priority=0.1, created_at=now - 30 * 86400),
        now=now - 30 * 86400)
    for i in range(10):
        store.create(Initiative(
            outcome=f"hot {i}", objective="fair", next_action="work",
            benefit=100.0, priority=1.0), now=now)
    chosen = DeliberationLoop(store).choose(now=now, capacity=3)
    ok = (min(counts.values()) >= rounds // len(names) - 1
          and old.id in {c.id for c in chosen})
    return {"ok": ok, "machinery_only": True, "rotation_counts": counts,
            "fairness": sched.fairness_stats(),
            "ancient_chosen": old.id in {c.id for c in chosen}}


def demo() -> dict[str, Any]:
    return {"department": DEPARTMENT, "machinery_only": True,
            "self_test_ok": self_test()["ok"],
            "fairness": fairness_proof(),
            "note": "fake handler; no real organ work claimed"}


def run_agency_department(action: str, args: str = "",
                          **kwargs: Any) -> dict[str, Any]:
    if action is not None and not isinstance(action, str):
        return {"department": DEPARTMENT, "ok": False,
                "error_kind": "bad_input",
                "error": "action must be a string"}
    if args is not None and not isinstance(args, str):
        return {"department": DEPARTMENT, "ok": False,
                "error_kind": "bad_input",
                "error": "args must be a string"}
    _act = (action or "status").strip().lower().replace("-", "_")
    if _act not in ('status', 'health', 'doctor', 'metrics', 'learning', 'qa', 'demo', 'specialists', 'capabilities', 'fairness', 'self_test', 'speed_proof'):
        from .query import AGENCY_QUERY_ACTIONS, agency_query
        if _act in AGENCY_QUERY_ACTIONS:
            kwargs.setdefault("tenant_id", "local-tool")
            kwargs.setdefault("owner_id", "owner")
            if args and "text" not in kwargs:
                kwargs["text"] = args
            return agency_query(_act, **kwargs)
    actions = {
        "health": health, "metrics": metrics,
        "learning": learning_stats, "qa": qa_self_check,
        "status": department_status, "capabilities": capability_matrix,
        "demo": demo, "speed_proof": speed_proof,
        "fairness": fairness_proof, "self_test": self_test,
        "doctor": doctor,
    }
    action = action.replace("-", "_")
    fn = actions.get(action)
    if fn is None:
        return {"ok": False, "error": f"unknown action {action!r}",
                "actions": sorted(actions)}
    result = fn()
    return {"ok": bool(result.get("ok", True)), action: result}


def main(argv: Sequence[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    action = argv[0] if argv else "health"
    result = run_agency_department(action)
    print(json.dumps(result, indent=2, default=str))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
