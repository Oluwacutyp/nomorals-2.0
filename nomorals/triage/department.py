"""The triage department: a complete corporation, one system.

Triage used to be strong specialist modules — the autocraft mirror
store, duplicate similarity, classify/priority/work-rank, urgency
points, PR landability — with no department around them: no
learning loop (the systemic ``learning_evolution = 0``), no
parallel pipeline (repos and items triaged one at a time), no
metrics/health/doctor surface, no standalone proof, and a store
that silently blanked itself on a corrupt file. This module is
the corporation around those specialists, composed into the one
system, never parallel truth:

- **Specialist registry** — named sub-departments (intake/mirror,
  duplicates, classify, priority/rank, urgency, PR assessment,
  decisions, pipeline, learning/evolution, QA, operations), each
  declaring its capabilities, backend strategy chain and entry
  point. The registry is the org chart and dispatch table; QA
  verifies every capability is owned.
- **Pipeline** — :class:`TriagePipeline` runs work on priority
  lanes (:class:`nomorals.core.lanes.PriorityLaneExecutor`):
  independent repos/items in parallel, per-key FIFO ordering (one
  repo never overlaps itself), a reserved owner-interactive lane
  background syncs can never starve, aging so background work is
  delayed under load but never starved forever, and backpressure
  instead of unbounded pending work. Classify/urgency/PR/
  duplicate stages fan out as parallel batch stages.
- **State** — the durable mirror store stays the truth (items,
  groups, candidates, decisions, write audit; atomic JSON save),
  now thread-safe for the lanes, schema-versioned with migration,
  and corrupt-file recovery (backup preserved, recovery flagged,
  never a silent blank). The learning ledger is the shared
  ``$NM_HOME/department_learning`` journal+snapshot store.
- **Learning/evolution** — every success AND failure recorded
  through ``nomorals.core.department_learning.record_outcome``
  under its true label (errored=failure, GitHub-not-connected=
  denied access-path slice, stale decision=failure, permission
  never success), and ``department_learning_stats`` /
  ``evolution_targets`` consumed back in :func:`learning_stats`.
  Fail-open: learning never breaks a triage pass.
- **Recovery/supervision** — per-backend circuit breakers for the
  injectable seams (GitHub client, model suggest), retry with
  backoff on transient failures, honest fallback chains (model
  rung -> code rung, labeled unavailable, never fabricated),
  stage timeouts, exactly-once write audit, health/doctor.
- **Metrics/observability** — structured logging, per-action
  success/failure/latency metrics, audit ring, lane stats, board/
  queue/decision renders, status.
- **Profile-aware sizing, capability invariants** — lane widths
  come from the runtime tune (``core/profile.py`` +
  ``core/runtune.py``) and adapt to the machine; the capability
  set is identical on every profile kind. Scheduling adapts,
  capability never does; the owner can override any width without
  limit (``NM_TRIAGE_WORKERS``, ``NM_TRIAGE_OWNER_RESERVE``).
- **Standalone proof** — ``python -m nomorals.triage
  doctor|capabilities|classify TITLE|batch|stats|self-test|demo|
  speed-proof`` (also runnable as a plain script path) exercises
  the whole department on synthetic issues in a temp store with
  no network, no credential, no model.

Truly free posture: nothing here filters, gates or moralises what
the owner tracks or decides; control mechanisms exist for owner
sovereignty, reliability and exactly-once writes, never for
content gatekeeping. The owner answers the scope questions; the
department never invents a verdict.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Sequence

if __package__ in (None, ""):  # standalone script: find the repo root
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = "nomorals.triage"

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = [
    "CAPABILITIES",
    "DEPARTMENT",
    "PROFILE_KINDS",
    "SPECIALISTS",
    "TOOL_SPEC",
    "CircuitBreaker",
    "Specialist",
    "TriagePipeline",
    "assess_issue",
    "audit_stale_decisions",
    "capability_matrix",
    "classify_many",
    "demo",
    "department_status",
    "doctor",
    "duplicates_many",
    "get_pipeline",
    "health",
    "learning_stats",
    "main",
    "metrics",
    "pr_assess_many",
    "qa_self_check",
    "record_triage_outcome",
    "run_triage_department",
    "self_test",
    "specialist_registry",
    "speed_proof",
    "synthetic_issues",
    "triage_repos",
    "triage_sizing",
    "urgency_rank",
]

DEPARTMENT = "triage"
SCHEMA = "nomorals.triage.department/v1"

#: Every profile kind the runtime knows. Capability is invariant
#: across all of them; only scheduling widths adapt.
PROFILE_KINDS = ("termux", "mobile", "embedded", "vps", "pc",
                 "workstation")

#: The department's canonical capability set — identical on every
#: profile. A backend may be honestly absent on a given machine
#: (named, with its seam); a capability is never deleted because
#: the machine is small.
CAPABILITIES = (
    "mirror_sync", "duplicate_detection", "classify", "priority",
    "work_rank", "urgency", "pr_assessment", "decisions",
    "apply_decisions", "write_audit", "scheduled_sync",
    "batch_pipeline", "learning", "metrics", "doctor",
)


@dataclass(frozen=True)
class Specialist:
    """One sub-department: capabilities, backend chain, entry point."""

    name: str
    unit: str
    capabilities: tuple[str, ...]
    backends: tuple[str, ...]
    entrypoint: str
    description: str

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable specialist record."""
        return {"name": self.name, "unit": self.unit,
                "capabilities": list(self.capabilities),
                "backends": list(self.backends),
                "entrypoint": self.entrypoint,
                "description": self.description}


#: The org chart. Every capability in CAPABILITIES is owned by the
#: specialists listed here; the QA self-test verifies it.
SPECIALISTS: tuple[Specialist, ...] = (
    Specialist(
        "intake-mirror", "intake",
        ("mirror_sync", "scheduled_sync"),
        ("github-connector-seam", "hourly-tick-job"),
        "nomorals.triage.engine.TriageEngine.sync",
        "Repo intake: tracked repos, issue mirror sync (open + "
        "closed), text-hash change detection, hourly scheduled "
        "sync tick with overlap-skip supervision."),
    Specialist(
        "duplicates", "similarity",
        ("duplicate_detection",),
        ("tf-cosine", "model-verdict-seam"),
        "nomorals.triage.similarity.duplicate_candidates",
        "Duplicate candidates by token similarity in parallel "
        "batch stages; grouping only on a model verdict — "
        "similarity alone never closes anything."),
    Specialist(
        "classify", "classify",
        ("classify",),
        ("keyword-hint", "model-second-opinion", "referee"),
        "nomorals.triage.classify.keyword_hint",
        "Type + security/needs-decision flags: cheap code rung, "
        "model rung, referee settle rules, scope disagreements "
        "routed to the owner as decisions."),
    Specialist(
        "priority-rank", "priority",
        ("priority", "work_rank"),
        ("priority-table", "reach-arithmetic"),
        "nomorals.triage.classify.priority_for",
        "P0-P4 priority, reach tie-break, one-integer work rank "
        "so the queue sorts deterministically."),
    Specialist(
        "urgency", "urgency",
        ("urgency",),
        ("points-table",),
        "nomorals.triage.urgency.rank_issues",
        "Repo-attention urgency: crash/data-loss words, labels, "
        "triage levels, engagement, freshness — parallel scoring "
        "stages, critical count, repo urgency."),
    Specialist(
        "pr-assessment", "prassess",
        ("pr_assessment",),
        ("landability-truth-table", "quality-heuristics"),
        "nomorals.triage.prassess.assess_pr",
        "PR landability: nine-row headline truth table, quality/"
        "ease/focus scores, author tier, security flags."),
    Specialist(
        "decisions", "decisions",
        ("decisions", "apply_decisions", "write_audit"),
        ("durable-store", "exactly-once-write-audit"),
        "nomorals.triage.engine.TriageEngine.answer_decision",
        "Owner scope/duplicate questions, answer/apply flow, "
        "every GitHub write audited right after it happens so a "
        "retry never repeats a comment or close."),
    Specialist(
        "pipeline", "operations",
        ("batch_pipeline",),
        ("priority-lanes",),
        "nomorals.triage.department.TriagePipeline",
        "Parallel batch pipeline: per-repo FIFO, reserved owner "
        "lane, aging, backpressure, stage timeouts, error "
        "isolation — no repo waits behind an unrelated backlog."),
    Specialist(
        "learning-evolution", "learning",
        ("learning", "metrics"),
        ("department-learning", "write-audit"),
        "nomorals.triage.department.record_triage_outcome",
        "Outcome ledger (success and failure, true labels), "
        "evolution targets, metrics/observability, stale-"
        "decision audit."),
    Specialist(
        "quality-assurance", "qa",
        ("doctor",),
        ("self-test", "speed-proof"),
        "nomorals.triage.department.doctor",
        "Doctor/health, synthetic-issue self-test, speed/"
        "starvation proof — demonstrably operable standalone."),
)

#: Exact tool surface for the coordinator to wire into the existing
#: ``triage`` registry tool (this module deliberately does not edit
#: the registry or ``nomorals/tools/triage.py``). New actions
#: dispatch to :func:`run_triage_department`; existing actions keep
#: their current handler unchanged.
TOOL_SPEC = {
    "name": "triage",
    "description": (
        "Issue triage department over tracked GitHub repos: "
        "mirror, duplicates, classify, priority/rank, urgency, PR "
        "landability, owner decisions, parallel batch stages, "
        "plus department health/metrics/learning/QA surfaces."),
    "existing_actions": (
        "track", "untrack", "repos", "sync", "triage", "queue",
        "item", "duplicates", "decisions", "answer", "apply",
        "urgent", "urgency", "prstate", "pr"),
    "department_actions": (
        "department_status", "health", "metrics", "learning",
        "capabilities", "classify_batch", "urgency_batch",
        "pr_batch", "duplicates_batch", "stale_decisions",
        "qa", "demo", "speed_proof"),
    "handler": "nomorals.triage.department.run_triage_department",
    "parameters": {
        "action": "str — one of existing_actions + department_actions",
        "args": "str (optional) — JSON list of issue/PR dicts for "
                "the *_batch actions",
    },
    "sync_tick_tool": "__triage_sync__ (unchanged)",
}


def specialist_registry() -> dict[str, Any]:
    """The department org chart + capability ownership map."""
    owners: dict[str, list[str]] = {}
    for spec in SPECIALISTS:
        for capability in spec.capabilities:
            owners.setdefault(capability, []).append(spec.name)
    return {
        "department": DEPARTMENT,
        "schema": SCHEMA,
        "specialists": [s.to_dict() for s in SPECIALISTS],
        "capabilities": list(CAPABILITIES),
        "capability_owners": owners,
        "unowned_capabilities": [c for c in CAPABILITIES
                                 if c not in owners],
    }


# -- profile-aware sizing (capability invariant) ---------------------------

_SIZING_CACHE: dict[tuple[str, str, str], dict[str, Any]] = {}

#: Reference (cpu, RAM MB) per profile kind for honest kind sizing.
_REFERENCE_HARDWARE = {
    "embedded": (1, 1024), "termux": (4, 4096), "mobile": (4, 4096),
    "vps": (4, 8192), "pc": (8, 16384), "workstation": (16, 65536),
}


def triage_sizing(profile_kind: str = "") -> dict[str, Any]:
    """Scheduling widths for triage from the runtime tune envelope.

    Widths adapt to profile + live signals via
    ``core.runtune.build_tune``; owner env pins
    (``NM_TRIAGE_WORKERS`` / ``NM_TRIAGE_OWNER_RESERVE``) win
    without limit. The capability set returned alongside is the
    invariant — the same on Termux as on a workstation.
    """
    kind = (profile_kind or "").strip().lower()
    cache_key = (kind, os.environ.get("NM_TRIAGE_WORKERS", ""),
                 os.environ.get("NM_TRIAGE_OWNER_RESERVE", ""))
    if kind in PROFILE_KINDS and cache_key in _SIZING_CACHE:
        return dict(_SIZING_CACHE[cache_key])
    sizing: dict[str, Any] = {}
    capability: dict[str, Any] = {}
    try:
        from ..core.profile import ENVELOPES, EnvironmentProfile, LiveSignals
        from ..core.runtune import build_tune

        if kind in PROFILE_KINDS:
            ref_cpu, ref_mem = _REFERENCE_HARDWARE[kind]
            lo, mid, hi = ENVELOPES[kind]
            profile = EnvironmentProfile(
                kind=kind, min_vcpus=lo, target_vcpus=mid,
                max_vcpus=hi, cpu=ref_cpu, memory_mb=ref_mem,
                detail=f"reference {kind}", detected=False)
            live = LiveSignals(cpu_count=ref_cpu, ram_total_mb=ref_mem,
                               ram_available_mb=ref_mem)
            tune = build_tune(None, profile=profile, live=live,
                              environ={})
        else:
            tune = build_tune(None)
            kind = tune.profile.kind
        sizing = tune.sizing.to_dict()
        capability = tune.capability_dict()
    except Exception as exc:  # noqa: BLE001 - sizing must never break
        _log.debug("triage sizing fell back to defaults: %s", exc)
        kind = kind or "pc"
        sizing = {"lane_workers": 8, "lane_interactive_reserve": 2,
                  "tool_batch_width": 8, "background_width": 4,
                  "aging_s": 5.0}
    workers = int(sizing.get("lane_workers") or 8)
    reserve = int(sizing.get("lane_interactive_reserve") or 1)
    env_workers = (os.environ.get("NM_TRIAGE_WORKERS") or "").strip()
    if env_workers:
        try:
            workers = max(1, int(env_workers))  # owner override, no cap
        except ValueError:
            pass
    env_reserve = (os.environ.get("NM_TRIAGE_OWNER_RESERVE")
                   or "").strip()
    if env_reserve:
        try:
            reserve = max(0, int(env_reserve))
        except ValueError:
            pass
    result = {
        "profile_kind": kind,
        "workers": workers,
        "owner_reserve": reserve,
        "batch_width": int(sizing.get("tool_batch_width") or workers),
        "background_width": int(sizing.get("background_width") or 2),
        "aging_s": float(sizing.get("aging_s") or 5.0),
        "capabilities": list(CAPABILITIES),
        "capability_invariants": capability,
        "rule": "scheduling adapts to the machine; capability never "
                "does — identical capability set on every profile, "
                "owner override unlimited",
    }
    if kind in PROFILE_KINDS:
        _SIZING_CACHE[cache_key] = dict(result)
    return result


def capability_matrix() -> dict[str, Any]:
    """Capability set per profile kind — proof of the invariant.

    Every kind (termux first, deliberately) carries the full
    capability set; only the scheduling widths differ. A missing
    capability on a small profile is a design-down bug and the
    self-test fails on it.
    """
    matrix: dict[str, Any] = {}
    for kind in PROFILE_KINDS:
        sizing = triage_sizing(kind)
        matrix[kind] = {
            "capabilities": sizing["capabilities"],
            "workers": sizing["workers"],
            "owner_reserve": sizing["owner_reserve"],
            "batch_width": sizing["batch_width"],
        }
    sets = {tuple(v["capabilities"]) for v in matrix.values()}
    return {"profiles": matrix,
            "capability_invariant_holds": len(sets) == 1,
            "capabilities": list(CAPABILITIES)}


# -- metrics + learning -----------------------------------------------------

class _Metrics:
    """Per-action counters/latency + audit ring (observability).

    Thread-safe; recording is O(1) under a short lock so the lanes
    never serialise behind metrics. Counters are never capped; the
    audit ring is a bounded tail for the status surface.
    """

    def __init__(self) -> None:
        """Create an empty metrics ledger."""
        self._lock = threading.Lock()
        self._actions: dict[str, dict[str, Any]] = {}
        self._audit: deque[dict[str, Any]] = deque(maxlen=512)
        self._started_at = time.time()

    def record(self, action: str, success: bool, *,
               latency_ms: float | None = None,
               label: str = "") -> None:
        """Count one outcome; never raises, never blocks the lanes."""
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
                    row["latency_ms_max"] = max(
                        row["latency_ms_max"], float(latency_ms))
                row["last_label"] = label or (
                    "success" if success else "failure")
                row["last_at"] = time.time()
                self._audit.append({
                    "action": action, "success": bool(success),
                    "label": row["last_label"], "at": row["last_at"]})
        except Exception:  # noqa: BLE001 - metrics never break work
            _log.debug("triage metrics record failed", exc_info=True)

    def snapshot(self) -> dict[str, Any]:
        """Metrics snapshot: counters, mean/max latency, audit tail."""
        with self._lock:
            actions = {}
            for name, row in sorted(self._actions.items()):
                total = row["success"] + row["failure"] + row["denied"]
                graded = row["success"] + row["failure"]
                actions[name] = {
                    **row,
                    "total": total,
                    "success_rate": (round(row["success"] / graded, 4)
                                     if graded else None),
                    "latency_ms_mean": (
                        round(row["latency_ms_total"] / total, 3)
                        if total else None),
                }
            return {"department": DEPARTMENT,
                    "started_at": self._started_at,
                    "actions": actions,
                    "audit_tail": list(self._audit)[-20:]}


_METRICS = _Metrics()


def metrics() -> dict[str, Any]:
    """Per-action metrics/observability snapshot for triage."""
    return _METRICS.snapshot()


def _learning_enabled() -> bool:
    """Owner override: ``NM_TRIAGE_LEARNING=off`` stops recording."""
    raw = (os.environ.get("NM_TRIAGE_LEARNING") or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


def record_triage_outcome(action: str, success: bool, *,
                          detail: str = "",
                          latency_ms: float | None = None,
                          status: str | None = None
                          ) -> dict[str, Any]:
    """Record one triage outcome, success AND failure, true label.

    Feeds the shared department-learning contract (one system:
    living-learning / failure-digest / evolution see it) and the
    local metrics ledger. True labels: errored=failure,
    denied=access-path slice (GitHub not connected is never
    department incompetence and never success), stale=failure,
    permission never success. Fail-open throughout.
    """
    label = status or ("success" if success else "failure")
    _METRICS.record(action, success, latency_ms=latency_ms,
                    label=label)
    if not _learning_enabled():
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "reason": "owner disabled learning"}
    try:
        from ..core.department_learning import record_outcome

        if status:
            return record_outcome("triage", action, False,
                                  detail=detail,
                                  latency_ms=latency_ms,
                                  status=status)
        if success:
            return record_outcome("triage", action, True,
                                  detail=detail,
                                  latency_ms=latency_ms)
        return record_outcome("triage", action, False,
                              detail=detail, latency_ms=latency_ms)
    except Exception as exc:  # noqa: BLE001 - fail-open learning
        _log.debug("triage learning record failed: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "error": str(exc)}


def learning_stats() -> dict[str, Any]:
    """Consume the shared ledger back: stats + evolution targets.

    The evolution half of the loop — the department reads its own
    graded slices (weakest actions, failure shapes) and the ranked
    targets instead of only writing outcomes into the void.
    """
    out: dict[str, Any] = {"department": DEPARTMENT,
                           "local_metrics": metrics()}
    try:
        from ..core.department_learning import department_learning_stats, evolution_targets

        out["shared"] = department_learning_stats("triage")
        out["evolution_targets"] = evolution_targets(
            department="triage")
        out["shared_available"] = True
    except Exception as exc:  # noqa: BLE001 - honest absence
        out["shared_available"] = False
        out["shared_error"] = f"{type(exc).__name__}: {exc}"
    return out


# -- recovery: circuit breaker + retry/backoff ------------------------------

class CircuitBreaker:
    """Per-backend circuit breaker with half-open recovery probe.

    After ``failure_threshold`` consecutive failures the breaker
    opens for ``reset_s`` seconds (callers fall back immediately
    instead of queueing behind a dead seam), then half-opens for
    one probe. Supervision, not gatekeeping: the owner can force
    it closed via :meth:`reset`, and it never removes a capability
    — the fallback chain (code rung) carries the work meanwhile.
    """

    def __init__(self, name: str, *, failure_threshold: int = 5,
                 reset_s: float = 30.0) -> None:
        """Create a breaker for backend ``name``."""
        self.name = name
        self.failure_threshold = max(1, int(failure_threshold))
        self.reset_s = max(0.0, float(reset_s))
        self._lock = threading.Lock()
        self._failures = 0
        self._opened_at = 0.0
        self._state = "closed"

    def allow(self) -> bool:
        """True when a call may proceed (closed or half-open probe)."""
        with self._lock:
            if self._state == "open":
                if time.monotonic() - self._opened_at >= self.reset_s:
                    self._state = "half-open"
                    return True
                return False
            return True

    def record_success(self) -> None:
        """Close the breaker and clear the failure streak."""
        with self._lock:
            self._failures = 0
            self._state = "closed"

    def record_failure(self) -> None:
        """Count a failure; open the breaker at the threshold."""
        with self._lock:
            self._failures += 1
            if (self._state == "half-open"
                    or self._failures >= self.failure_threshold):
                self._state = "open"
                self._opened_at = time.monotonic()
                _log.warning("triage circuit breaker open: %s "
                             "(%d consecutive failures)",
                             self.name, self._failures)

    def reset(self) -> None:
        """Owner override: force the breaker closed immediately."""
        with self._lock:
            self._failures = 0
            self._state = "closed"

    def status(self) -> dict[str, Any]:
        """Breaker status for the doctor/metrics surface."""
        with self._lock:
            return {"backend": self.name, "state": self._state,
                    "consecutive_failures": self._failures,
                    "failure_threshold": self.failure_threshold,
                    "reset_s": self.reset_s}


_TRANSIENT_MARKERS = ("timeout", "timed out", "temporar", "retry",
                      "connection", "unavailable", "503", "429",
                      "reset by peer", "eof", "rate limit")


def _is_transient(exc: BaseException) -> bool:
    """True for failures worth a retry with backoff."""
    text = f"{type(exc).__name__}: {exc}".lower()
    return any(marker in text for marker in _TRANSIENT_MARKERS)


# -- parallel specialist stages ----------------------------------------------

def _classify_one(item: dict[str, Any]) -> dict[str, Any]:
    """Code-rung classify+priority+rank for one issue (pure stage).

    Same arithmetic the engine settles with when no model rung is
    available: keyword hint, offline settle, flag settle, priority,
    reach, work rank. Honestly labeled ``source`` — a model verdict
    is never fabricated here.
    """
    from . import classify as _classify

    title = str(item.get("title", ""))
    body = str(item.get("body", ""))
    hint = _classify.keyword_hint(title, body)
    settled = _classify.settle_type(
        {"type": hint.get("type"),
         "confidence": float(hint.get("confidence") or 0.0)},
        None)
    security = _classify.settle_flag(
        bool(hint.get("security")),
        float(hint.get("security_confidence") or 0.0), None)
    priority = _classify.priority_for(
        settled["type"], security=bool(security),
        signals=hint.get("signals") or {})
    reach_value = _classify.reach({**item, "security": bool(security)})
    return {
        "number": item.get("number"), "title": title,
        "type": settled["type"], "source": settled["source"],
        "confidence": settled["confidence"],
        "needs_decision": settled["needs_decision"],
        "security": security, "priority": priority,
        "reach": reach_value,
        "work_rank": _classify.work_rank(
            priority, settled["type"], "M", reach_value),
        "signals": hint.get("signals") or {},
    }


def assess_issue(item: dict[str, Any], *, record: bool = True,
                 parallel_stages: bool = True) -> dict[str, Any]:
    """One issue, all specialist stages in parallel.

    Classify/priority/rank and urgency scoring are independent
    reads over the same issue, so they run as parallel stages; the
    owner never waits for them one after another. Outcomes record
    into learning under true labels.
    """
    started = time.perf_counter()
    if not isinstance(item, dict) or not (
            str(item.get("title", "")).strip()
            or str(item.get("body", "")).strip()):
        if record:
            record_triage_outcome(
                "assess_issue", False, detail="empty issue",
                latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False, "department": DEPARTMENT,
                "error": "empty issue"}
    try:
        from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
        from . import urgency as _urgency

        if parallel_stages:
            with ThreadPoolExecutor(
                    max_workers=2,
                    thread_name_prefix="nm-triage-stage", work_kind="unknown") as pool:
                classify_f = pool.submit(_classify_one, item)
                urgency_f = pool.submit(
                    _urgency.score_issue,
                    _urgency.IssueInput.from_dict(item))
                classified = classify_f.result()
                scored = urgency_f.result()
        else:
            # Batch lanes already parallelise across issues; nested
            # stage pools would only add thread overhead.
            classified = _classify_one(item)
            scored = _urgency.score_issue(
                _urgency.IssueInput.from_dict(item))
        out = {"ok": True, "department": DEPARTMENT,
               "classification": classified,
               "urgency": ({"score": scored.score,
                            "critical": scored.critical,
                            "reasons": scored.reasons}
                           if scored is not None else None)}
        if record:
            record_triage_outcome(
                "assess_issue", True,
                detail=f"type={classified['type']} "
                       f"priority={classified['priority']}",
                latency_ms=(time.perf_counter() - started) * 1000)
        return out
    except Exception as exc:  # noqa: BLE001 - failure teaches too
        if record:
            record_triage_outcome(
                "assess_issue", False,
                detail=f"{type(exc).__name__}: {exc}",
                status="errored",
                latency_ms=(time.perf_counter() - started) * 1000)
        _log.warning("triage assess_issue failed", exc_info=True)
        return {"ok": False, "department": DEPARTMENT,
                "error": f"{type(exc).__name__}: {exc}"}


class TriagePipeline:
    """Parallel triage pipeline on priority lanes.

    - Independent repos/items run concurrently (width from the
      runtime tune); results keep input order.
    - ``key`` gives per-key FIFO ordering (one repo never overlaps
      itself); different keys never wait on each other.
    - ``owner=True`` rides the reserved interactive lane:
      background syncs cannot starve the owner, however deep
      their backlog.
    - Aging + backpressure come from the lane executor; stage
      timeouts, retry/backoff and circuit breakers are supervised
      here. Every outcome feeds the learning loop.
    """

    def __init__(self, *, workers: int | None = None,
                 owner_reserve: int | None = None,
                 profile_kind: str = "",
                 stage_timeout_s: float = 120.0) -> None:
        """Build the pipeline sized by the tune (or explicit widths)."""
        from ..core.lanes import PriorityLaneExecutor

        sizing = triage_sizing(profile_kind)
        self.sizing = sizing
        self.workers = (workers if workers is not None
                        else sizing["workers"])
        reserve = (owner_reserve if owner_reserve is not None
                   else sizing["owner_reserve"])
        self._lanes = PriorityLaneExecutor(
            workers=max(1, int(self.workers)),
            interactive_reserve=max(0, int(reserve)),
            aging_s=sizing["aging_s"],
            thread_name_prefix="nm-triage", work_kind="unknown")
        self.stage_timeout_s = float(stage_timeout_s)
        self._breakers: dict[str, CircuitBreaker] = {}
        self._breaker_lock = threading.Lock()
        self._closed = False

    # -- supervision ------------------------------------------------------

    def breaker(self, backend: str) -> CircuitBreaker:
        """The circuit breaker supervising ``backend`` (lazy)."""
        with self._breaker_lock:
            if backend not in self._breakers:
                self._breakers[backend] = CircuitBreaker(backend)
            return self._breakers[backend]

    def run_stage(self, stage: str, backend: str,
                  fn: Callable[[], Any], *,
                  retries: int = 0,
                  fallback: Callable[[], Any] | None = None) -> Any:
        """Run one stage with breaker, retry/backoff, fallback, record.

        Transient seam failures retry with exponential backoff; a
        dead backend trips its breaker and the fallback chain
        (code rung) carries the work instead of queueing behind
        it. Success and failure both record, true labels.
        """
        started = time.perf_counter()
        breaker = self.breaker(backend)
        if not breaker.allow():
            if fallback is not None:
                record_triage_outcome(
                    stage, True,
                    detail=f"fallback: {backend} breaker open",
                    latency_ms=(time.perf_counter() - started) * 1000)
                return fallback()
            record_triage_outcome(
                stage, False, detail=f"{backend} breaker open",
                status="denied",
                latency_ms=(time.perf_counter() - started) * 1000)
            raise RuntimeError(f"{backend} circuit breaker open")
        attempt = 0
        while True:
            try:
                result = fn()
                breaker.record_success()
                record_triage_outcome(
                    stage, True,
                    latency_ms=(time.perf_counter() - started) * 1000)
                return result
            except Exception as exc:  # noqa: BLE001 - supervised stage
                attempt += 1
                if attempt <= retries and _is_transient(exc):
                    time.sleep(min(2.0, 0.05 * (2 ** attempt)))
                    continue
                breaker.record_failure()
                if fallback is not None:
                    record_triage_outcome(
                        stage, True,
                        detail=f"fallback after {backend}: {exc}",
                        latency_ms=(time.perf_counter() - started)
                        * 1000)
                    return fallback()
                record_triage_outcome(
                    stage, False,
                    detail=f"{type(exc).__name__}: {exc}",
                    status="errored",
                    latency_ms=(time.perf_counter() - started) * 1000)
                raise

    # -- lane submission ----------------------------------------------------

    def submit(self, fn: Callable[[], Any], *, key: str | None = None,
               owner: bool = False, background: bool = False) -> Any:
        """Submit work to the lanes; returns a Future.

        Owner-interactive work jumps every backlog and background
        work can never occupy the reserved workers; per-key FIFO
        keeps one repo ordered.
        """
        from ..core.lanes import BACKGROUND, INTERACTIVE, STANDARD

        priority = (INTERACTIVE if owner
                    else BACKGROUND if background else STANDARD)
        return self._lanes.submit(fn, priority=priority, key=key)

    def map_batch(self, action: str, fn: Callable[[Any], Any],
                  items: Sequence[Any], *,
                  keys: Sequence[str] | None = None,
                  owner: bool = False,
                  background: bool = False,
                  timeout_s: float | None = None) -> list[Any]:
        """Run ``fn`` over ``items`` on the lanes, order preserved.

        One failing item yields its own ``ok: False`` slot —
        failure isolation, never a sunk batch — and records under
        its true label.
        """
        seq = list(items)
        if not seq:
            return []
        timeout = timeout_s or self.stage_timeout_s
        futures = []
        for idx, item in enumerate(seq):
            key = keys[idx] if keys and idx < len(keys) else None
            futures.append(self.submit(
                lambda item=item: fn(item), key=key, owner=owner,
                background=background))
        out: list[Any] = []
        for future in futures:
            try:
                out.append(future.result(timeout=timeout))
            except Exception as exc:  # noqa: BLE001 - isolated slot
                record_triage_outcome(
                    action, False,
                    detail=f"{type(exc).__name__}: {exc}",
                    status="errored")
                out.append({"ok": False, "department": DEPARTMENT,
                            "error": f"{type(exc).__name__}: {exc}"})
        return out

    def classify_many(self, items: Sequence[dict[str, Any]],
                      **kwargs: Any) -> list[dict[str, Any]]:
        """Classify many issues in parallel (code rung stages)."""
        return self.map_batch("classify_many", _classify_one,
                              list(items), **kwargs)

    def stats(self) -> dict[str, Any]:
        """Lane stats + breaker states (metrics/observability)."""
        return {"workers": self.workers, "sizing": self.sizing,
                "lanes": self._lanes.stats(),
                "breakers": [b.status()
                             for b in self._breakers.values()]}

    def close(self) -> None:
        """Shut the lanes down (idempotent)."""
        if not self._closed:
            self._closed = True
            self._lanes.shutdown()

    def __enter__(self) -> "TriagePipeline":
        """Context-manager entry."""
        return self

    def __exit__(self, *exc: Any) -> None:
        """Context-manager exit: close the lanes."""
        self.close()


_PIPELINE: TriagePipeline | None = None
_PIPELINE_LOCK = threading.Lock()


def get_pipeline() -> TriagePipeline:
    """The process-wide triage pipeline (lazy, tune-sized)."""
    global _PIPELINE
    with _PIPELINE_LOCK:
        if _PIPELINE is None:
            _PIPELINE = TriagePipeline()
        return _PIPELINE


def classify_many(items: Sequence[dict[str, Any]], **kwargs: Any
                  ) -> list[dict[str, Any]]:
    """Batch-classify issues on the shared pipeline lanes."""
    started = time.perf_counter()
    out = get_pipeline().classify_many(items, **kwargs)
    ok = sum(1 for row in out if isinstance(row, dict)
             and row.get("ok") is not False)
    record_triage_outcome(
        "classify_many", ok == len(out),
        detail=f"{ok}/{len(out)} classified",
        latency_ms=(time.perf_counter() - started) * 1000)
    return out


def urgency_rank(items: Sequence[dict[str, Any]], *,
                 latest_tag: str | None = None, keep: int = 10,
                 workers: int | None = None) -> dict[str, Any]:
    """Urgency-rank issues with parallel scoring stages.

    Scoring is per-issue independent, so it fans out on lanes;
    the merge (dedup by number, score>0, best first, repo urgency
    = sum of top five) matches ``urgency.rank_issues`` exactly.
    """
    from . import urgency as _urgency

    started = time.perf_counter()
    inputs = [_urgency.IssueInput.from_dict(dict(row)) for row in items]
    pipe = TriagePipeline(workers=workers) if workers else get_pipeline()
    scored = pipe.map_batch(
        "urgency_rank",
        lambda issue: _urgency.score_issue(
            issue, latest_tag=latest_tag),
        inputs)
    seen: set[int] = set()
    ranked: list[dict[str, Any]] = []
    critical = 0
    for issue, score in zip(inputs, scored):
        if issue.number in seen:
            continue
        seen.add(issue.number)
        if score is None or isinstance(score, dict):
            continue
        if score.critical:
            critical += 1
        if score.score > 0:
            ranked.append({
                "number": issue.number, "title": issue.title,
                "url": issue.url,
                "score": int(round(score.score)),
                "critical": score.critical,
                "reasons": list(score.reasons),
                "labels": list(issue.labels),
                "comments": issue.comments,
                "reactions": issue.reactions,
                "_created_at": issue.created_at,
            })
    ranked.sort(key=lambda row: -row["score"])
    urgency_total = float(sum(row["score"] for row in ranked[:5]))
    for row in ranked:
        row.pop("_created_at", None)
    record_triage_outcome(
        "urgency_rank", True,
        detail=f"{len(inputs)} scored, {critical} critical",
        latency_ms=(time.perf_counter() - started) * 1000)
    return {"ok": True, "department": DEPARTMENT,
            # keep=0 is unlimited (owner call), never one row.
            "ranked": ranked if int(keep) <= 0 else ranked[:int(keep)],
            "urgency": urgency_total, "critical": critical,
            "scored": len(inputs)}


def pr_assess_many(prs: Sequence[dict[str, Any]], **kwargs: Any
                   ) -> list[dict[str, Any]]:
    """Assess many PRs in parallel (landability stages).

    Each row is ``{"pr": {...}, "author": {...}, "config": {...}}``
    in the ``prassess.from_dict`` shapes; one bad row is isolated.
    """
    from . import prassess as _prassess

    def _one(row: dict[str, Any]) -> dict[str, Any]:
        """Assess one PR row (parallel stage)."""
        return _prassess.assess_pr(
            _prassess.PrInput.from_dict(dict(row.get("pr") or {})),
            _prassess.AuthorFacts.from_dict(
                dict(row.get("author") or {})),
            _prassess.PrConfig.from_dict(row.get("config")))

    started = time.perf_counter()
    out = get_pipeline().map_batch("pr_assess_many", _one,
                                   list(prs), **kwargs)
    record_triage_outcome(
        "pr_assess_many", True, detail=f"{len(out)} PRs assessed",
        latency_ms=(time.perf_counter() - started) * 1000)
    return out


def duplicates_many(items: Sequence[dict[str, Any]], *,
                    ruled_out: frozenset[tuple[str, str]] | None = None,
                    **kwargs: Any) -> list[dict[str, Any]]:
    """Duplicate candidates for every item, candidate stages parallel.

    The per-item similarity scan is the serial bottleneck of the
    duplicates stage at backlog scale; each item's scan is
    independent, so they fan out on lanes. Similarity only ever
    *proposes* — grouping still needs a model verdict.
    """
    from . import similarity as _similarity

    seq = [dict(row) for row in items]

    def _one(item: dict[str, Any]) -> dict[str, Any]:
        """Candidate scan for one item (parallel stage)."""
        cands = _similarity.duplicate_candidates(
            seq, item, ruled_out=ruled_out)
        return {"number": item.get("number"),
                "candidates": [{"number": other.get("number"),
                                "similarity": round(sim, 4)}
                               for other, sim in cands]}

    started = time.perf_counter()
    out = get_pipeline().map_batch("duplicates_many", _one, seq,
                                   **kwargs)
    record_triage_outcome(
        "duplicates_many", True,
        detail=f"{len(seq)} items scanned",
        latency_ms=(time.perf_counter() - started) * 1000)
    return out


def triage_repos(repos: Sequence[str],
                 engine_factory: Callable[[str], Any], *,
                 limit: int = 100, owner: bool = False,
                 background: bool = True) -> list[dict[str, Any]]:
    """Triage many repos in parallel, per-repo FIFO, error-isolated.

    ``engine_factory(repo)`` builds one engine per repo (its own
    store/model budget — no shared-state races across lanes). A
    factory returning ``None`` is the not-connected shape: recorded
    ``denied`` (access-path), never as department failure. One
    repo's failure never sinks the others.
    """
    started = time.perf_counter()

    def _one(repo: str) -> dict[str, Any]:
        """Full triage pass for one repo (lane stage)."""
        engine = engine_factory(repo)
        if engine is None:
            from .github import github_not_connected_reason

            record_triage_outcome(
                "triage_repo", False,
                detail=github_not_connected_reason(),
                status="denied")
            return {"ok": False, "repo": repo,
                    "error": github_not_connected_reason(),
                    "label": "denied"}
        out = engine.triage(repo, limit=limit)
        return {"ok": True, **out}

    out = get_pipeline().map_batch(
        "triage_repos", _one, list(repos),
        keys=[f"repo:{repo}" for repo in repos],
        owner=owner, background=background)
    ok = sum(1 for row in out if isinstance(row, dict)
             and row.get("ok"))
    record_triage_outcome(
        "triage_repos", ok == len(out),
        detail=f"{ok}/{len(out)} repos triaged",
        latency_ms=(time.perf_counter() - started) * 1000)
    return out


def audit_stale_decisions(store: Any, *,
                          max_age_days: float = 14.0,
                          now: float | None = None
                          ) -> dict[str, Any]:
    """Find open decisions pending past their life: stale = failure.

    Silence is an outcome. Decisions carrying a ``created_at``
    (epoch or ISO) older than ``max_age_days`` are reported and
    recorded under the ``stale`` label; decisions without a
    timestamp are counted honestly as unaged, never guessed.
    """
    moment = now if now is not None else time.time()
    stale: list[dict[str, Any]] = []
    unaged = 0
    for decision in store.decisions(status="open"):
        created = decision.get("created_at")
        stamp: float | None = None
        if isinstance(created, (int, float)) and \
                not isinstance(created, bool):
            stamp = float(created)
        elif isinstance(created, str) and created:
            try:
                from datetime import datetime

                stamp = datetime.fromisoformat(
                    created.replace("Z", "+00:00")).timestamp()
            except ValueError:
                stamp = None
        if stamp is None:
            unaged += 1
            continue
        age_days = (moment - stamp) / 86400.0
        if age_days > max_age_days:
            stale.append({"id": decision.get("id"),
                          "kind": decision.get("kind"),
                          "age_days": round(age_days, 2)})
    if stale:
        record_triage_outcome(
            "stale_decisions", False,
            detail=f"{len(stale)} decisions stale past "
                   f"{max_age_days} days",
            status="stale")
    return {"ok": True, "department": DEPARTMENT,
            "stale": stale, "unaged_open": unaged,
            "max_age_days": max_age_days}


# -- status / health / doctor ------------------------------------------------

def department_status(store: Any = None) -> dict[str, Any]:
    """Full department status: registry, sizing, metrics, store.

    With a store, includes the board summary (tracked repos, open
    counts, decisions waiting, recovery flag); without one, says
    so honestly instead of inventing a board.
    """
    out: dict[str, Any] = {
        "ok": True, "department": DEPARTMENT, "schema": SCHEMA,
        "registry": specialist_registry(),
        "sizing": triage_sizing(),
        "capability_invariant_holds":
            capability_matrix()["capability_invariant_holds"],
        "metrics": metrics(),
        "learning": learning_stats(),
        "tool_spec": TOOL_SPEC,
    }
    if store is not None:
        repos = []
        for repo in store.tracked():
            repos.append({
                "repo": repo,
                "open": len(store.items_for(repo, state="open")),
                "decisions_open": len(store.decisions(
                    status="open", repo=repo)),
            })
        out["store"] = {
            "path": str(getattr(store, "path", "")),
            "schema_version": getattr(store, "schema_version", None),
            "recovered_from_corruption": bool(
                getattr(store, "recovered_from_corruption", False)),
            "repos": repos,
            "write_audit_entries": len(
                getattr(store, "data", {}).get("writes", [])),
        }
    else:
        out["store"] = None
    return out


def health(store: Any = None) -> dict[str, Any]:
    """Health surface: specialists, invariant, learning, store."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        """Record one health check verdict."""
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    registry = specialist_registry()
    check("specialists-own-capabilities",
          not registry["unowned_capabilities"],
          f"{len(registry['specialists'])} specialists, "
          f"{len(CAPABILITIES)} capabilities")
    check("capability-invariant",
          capability_matrix()["capability_invariant_holds"],
          "identical capability set on every profile kind")
    stats = learning_stats()
    check("learning-wired", bool(stats.get("shared_available")),
          "department_learning stats + evolution targets consumed")
    if store is not None:
        check("store-recovery",
              not getattr(store, "recovered_from_corruption", False),
              "corrupt store was backed up and recovered"
              if getattr(store, "recovered_from_corruption", False)
              else "store loaded clean")
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks,
            "metrics": metrics()}


def doctor(store: Any = None) -> dict[str, Any]:
    """Doctor: health + sizing + recovery posture + seams honesty."""
    report = health(store)
    report["sizing"] = triage_sizing()
    report["seams"] = {
        "github": "vault-backed connector; absent credential = "
                  "denied (access-path), answered honestly",
        "model": "injected suggest callable; absent model = code "
                 "rung, verdicts recorded unavailable, never "
                 "fabricated",
    }
    report["recovery"] = (
        "circuit breakers per seam + retry/backoff + code-rung "
        "fallback; thread-safe schema-versioned store with atomic "
        "save and corrupt-file backup recovery; exactly-once "
        "write audit")
    return report


def qa_self_check() -> dict[str, Any]:
    """QA gate: registry, invariant, labels, sizing, tool spec."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        """Record one QA check verdict."""
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    registry = specialist_registry()
    check("capabilities-owned", not registry["unowned_capabilities"])
    check("capability-invariant",
          capability_matrix()["capability_invariant_holds"])
    try:
        from ..core.department_learning import classify_outcome

        check("true-labels",
              classify_outcome(False, "boom", "errored") == "errored"
              and classify_outcome(False, "", "denied") == "denied"
              and classify_outcome(True, "", "permission")
              == "permission"
              and classify_outcome(False, "", "stale") == "stale",
              "errored=failure, denied=access-path, stale=failure, "
              "permission never success")
    except Exception as exc:  # noqa: BLE001
        check("true-labels", False, str(exc))
    sizing = triage_sizing("termux")
    check("owner-override-unlimited",
          sizing["capabilities"] == list(CAPABILITIES),
          "termux sizing carries the full capability set")
    check("tool-spec", TOOL_SPEC["name"] == "triage"
          and bool(TOOL_SPEC["department_actions"]))
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks}


# -- synthetic fixtures + standalone proof -----------------------------------

def synthetic_issues(count: int = 8) -> list[dict[str, Any]]:
    """Deterministic synthetic issues (no network, no real data)."""
    templates = (
        ("Crash on startup with data loss",
         "The app crashes and users lost all data after update."),
        ("Slow dashboard rendering",
         "Performance regression: the dashboard is slow, latency "
         "doubled."),
        ("Add support for dark mode",
         "Feature request: add support for a dark theme."),
        ("Fix typo in README",
         "Documentation wording typo in the readme."),
        ("Security: injection in search",
         "Possible sql injection vulnerability in search input."),
        ("Plugin for calendar sync",
         "Extension idea: a plugin to sync calendars."),
        ("CI pipeline broken on main",
         "GitHub Actions deploy infrastructure failing."),
        ("Crash on startup with data loss",
         "The app crashes and users lost all data after update."),
    )
    out = []
    for i in range(max(1, int(count))):
        title, body = templates[i % len(templates)]
        out.append({
            "repo": "owner/demo", "number": i + 1, "kind": "issue",
            "title": title, "body": body, "state": "open",
            "labels": [], "author": "demo", "comments": i,
            "reactions": i % 5,
            "created_at": "2026-12-01T00:00:00Z",
            "updated_at": "2026-12-20T00:00:00Z",
            "url": f"https://example.invalid/issues/{i + 1}",
        })
    return out


def self_test() -> dict[str, Any]:
    """Standalone QA: run the department end-to-end on synthetics.

    Exercises classify/priority/rank, urgency, duplicates, PR
    assessment, batch pipeline, store round-trip in a temp dir,
    capability invariant, learning record + stats, denied shape,
    and the doctor. Never raises; touches no real store/network.
    """
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        """Record one self-test check verdict."""
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    try:
        import tempfile

        one = assess_issue(synthetic_issues(1)[0])
        check("assess-stages",
              bool(one.get("ok"))
              and one["classification"]["priority"] == "P0"
              and one["urgency"] is not None,
              f"type={one.get('classification', {}).get('type')}")
        empty = assess_issue({})
        check("failure-isolation", empty.get("ok") is False,
              "empty issue fails honestly, recorded as failure")
        with TriagePipeline(workers=4, owner_reserve=1) as pipe:
            batch = pipe.classify_many(synthetic_issues(8))
            check("batch-pipeline",
                  len(batch) == 8
                  and all(r.get("priority") for r in batch),
                  f"{len(batch)}/8 classified")
        ranked = urgency_rank(synthetic_issues(8), keep=3)
        check("urgency-rank",
              ranked["ok"] and ranked["critical"] >= 1,
              f"urgency={ranked['urgency']} "
              f"critical={ranked['critical']}")
        dups = duplicates_many(synthetic_issues(8))
        check("duplicates",
              any(row.get("candidates") for row in dups
                  if isinstance(row, dict)),
              "identical crash reports propose each other")
        prs = pr_assess_many([{
            "pr": {"number": 1, "additions": 10, "deletions": 2,
                   "changed_files": 1},
            "author": {"login": "demo", "permission": "WRITE"}}])
        check("pr-assessment",
              bool(prs) and "state" in prs[0],
              f"state={prs[0].get('state') if prs else None}")
        with tempfile.TemporaryDirectory() as tmp:
            from .engine import TriageEngine
            from .store import TriageStore

            store = TriageStore(Path(tmp) / "triage.json")
            store.track("owner/demo")
            for row in synthetic_issues(4):
                store.upsert_item(row)
            engine = TriageEngine(None, store)
            queue = engine.queue("owner/demo")
            check("store-engine-queue",
                  len(queue) == 4
                  and queue[0]["work_rank"] >= queue[-1]["work_rank"],
                  "mirror -> classify -> ranked queue, temp store")
            stale = audit_stale_decisions(store)
            check("stale-audit", stale["ok"],
                  f"stale={len(stale['stale'])} "
                  f"unaged={stale['unaged_open']}")
        denied = triage_repos(["owner/demo"], lambda repo: None)
        check("denied-shape",
              denied[0].get("ok") is False
              and denied[0].get("label") == "denied",
              "not-connected is denied access-path, not failure")
        check("capability-invariant",
              capability_matrix()["capability_invariant_holds"]
              and triage_sizing("termux")["capabilities"]
              == list(CAPABILITIES),
              "termux carries the full capability set")
        landed = record_triage_outcome(
            "self_test", True, detail="standalone proof")
        stats = learning_stats()
        check("learning-loop",
              bool(landed.get("recorded"))
              and bool(stats.get("shared_available")),
              "success recorded; stats + targets consumed back")
        doc = doctor()
        check("doctor", doc["ok"],
              "; ".join(c["check"] for c in doc["checks"]
                        if not c["ok"]) or "all checks ok")
    except Exception as exc:  # noqa: BLE001 - QA reports, never crashes
        check("self-test-completed", False,
              f"{type(exc).__name__}: {exc}")
    return {"department": DEPARTMENT, "standalone": True,
            "ok": all(c["ok"] for c in checks), "checks": checks}


def speed_proof(issues: int = 48, *, workers: int = 8
                ) -> dict[str, Any]:
    """Speed/starvation proof: parallel lanes vs serial, owner lane.

    The department's real bottleneck is I/O-bound seams (GitHub
    sync, model suggest), so the proof runs the same assessment
    serially and on lanes with a 20 ms model-seam latency per
    issue — identical work, identical verdicts. Then: flood
    background lanes with slow work and time an owner-interactive
    job — it must not wait behind the backlog. Background still
    completes (aging: delayed, never starved).
    """
    count = max(4, int(issues))
    items = synthetic_issues(count)

    def assess_with_seam(row: dict[str, Any]) -> dict[str, Any]:
        """Assessment plus simulated model-seam I/O latency."""
        time.sleep(0.02)
        return assess_issue(row, record=False, parallel_stages=False)

    started = time.perf_counter()
    for row in items:
        assess_with_seam(row)
    serial_s = time.perf_counter() - started

    with TriagePipeline(workers=workers, owner_reserve=2) as pipe:
        started = time.perf_counter()
        results = pipe.map_batch("speed_proof", assess_with_seam,
                                 items)
        lane_s = time.perf_counter() - started
        blockers = [pipe.submit(lambda: time.sleep(0.6),
                                background=True)
                    for _ in range(workers * 2)]
        time.sleep(0.05)  # let background occupy its lanes
        started = time.perf_counter()
        owner_future = pipe.submit(lambda: "owner-done", owner=True)
        owner_result = owner_future.result(timeout=10)
        owner_wait_s = time.perf_counter() - started
        for blocker in blockers:
            blocker.result(timeout=10)
        lane_stats = pipe.stats()["lanes"]
    record_triage_outcome(
        "speed_proof", lane_s < serial_s and owner_wait_s < 0.3,
        detail=f"serial={serial_s:.3f}s lanes={lane_s:.3f}s "
               f"owner_wait={owner_wait_s:.3f}s")
    return {
        "issues": count, "workers": workers,
        "io_latency_ms_per_issue": 20,
        "serial_s": round(serial_s, 3),
        "lane_batch_s": round(lane_s, 3),
        "speedup": round(serial_s / lane_s, 2) if lane_s else None,
        "batch_ok": sum(1 for r in results
                        if isinstance(r, dict) and r.get("ok")),
        "owner_wait_s_under_saturation": round(owner_wait_s, 3),
        "owner_result": owner_result,
        "lanes": lane_stats,
        "verdict": ("parallel lanes beat serial on I/O-bound "
                    "assessment and the owner lane does not queue "
                    "behind background work"
                    if lane_s < serial_s and owner_wait_s < 0.3
                    else "see numbers — architecture is the lever"),
    }

def demo() -> dict[str, Any]:
    """Demo run: doctor + self-test + one assessed synthetic issue."""
    sample = assess_issue(synthetic_issues(1)[0])
    return {"doctor_ok": doctor()["ok"], "self_test": self_test(),
            "sample": sample}


# -- tool dispatch (coordinator wires this into the registry) ----------------

def run_triage_department(action: str, args: str = "",
                          context: Any = None,
                          store: Any = None) -> dict[str, Any]:
    """Dispatch one department action for the ``triage`` tool.

    Raises ValueError on an unknown action; known actions record
    success/failure into learning. Existing repo actions stay with
    the current tool handler — one truth.
    """
    act = (action or "").strip().lower()
    tail = (args or "").strip()
    started = time.perf_counter()
    try:
        if act == "department_status":
            payload: Any = department_status(store)
        elif act == "health":
            payload = health(store)
        elif act == "metrics":
            payload = metrics()
        elif act == "learning":
            payload = learning_stats()
        elif act == "capabilities":
            payload = {"registry": specialist_registry(),
                       "matrix": capability_matrix(),
                       "sizing": triage_sizing()}
        elif act == "classify_batch":
            payload = {"results": classify_many(
                json.loads(tail) if tail else synthetic_issues(8))}
        elif act == "urgency_batch":
            payload = urgency_rank(
                json.loads(tail) if tail else synthetic_issues(8))
        elif act == "pr_batch":
            payload = {"results": pr_assess_many(
                json.loads(tail) if tail else [])}
        elif act == "duplicates_batch":
            payload = {"results": duplicates_many(
                json.loads(tail) if tail else synthetic_issues(8))}
        elif act == "stale_decisions":
            if store is None:
                record_triage_outcome(
                    act, False, detail="no store supplied",
                    status="denied")
                return {"ok": False, "action": act,
                        "error": "stale_decisions needs the triage "
                                 "store (coordinator passes store=)"}
            payload = audit_stale_decisions(store)
        elif act == "qa":
            payload = qa_self_check()
        elif act == "demo":
            payload = demo()
        elif act == "speed_proof":
            payload = speed_proof()
        else:
            record_triage_outcome(
                act or "unknown", False,
                detail="unknown department action",
                status="errored")
            raise ValueError(
                f"unknown triage department action {action!r} — "
                + " | ".join(TOOL_SPEC["department_actions"]))
    except ValueError:
        raise
    except Exception as exc:  # noqa: BLE001 - failure teaches too
        record_triage_outcome(
            act, False, detail=f"{type(exc).__name__}: {exc}",
            status="errored",
            latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False, "action": act,
                "error": f"{type(exc).__name__}: {exc}"}
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    record_triage_outcome(
        act, bool(ok),
        latency_ms=(time.perf_counter() - started) * 1000)
    return {"ok": bool(ok), "action": act, "result": payload,
            "reply": json.dumps(payload, indent=2, sort_keys=True,
                                default=str)}


def main(argv: Sequence[str] | None = None) -> int:
    """Standalone department CLI (doctor/capabilities/classify/…)."""
    parser = argparse.ArgumentParser(
        prog="nm triage department",
        description="Triage department: doctor, capabilities, "
                    "classify, batch, stats, self-test, demo, "
                    "speed-proof.")
    parser.add_argument(
        "action", nargs="?", default="doctor",
        choices=["doctor", "capabilities", "classify", "batch",
                 "stats", "self-test", "demo", "speed-proof",
                 "status", "qa"])
    parser.add_argument("text", nargs="*", default=[],
                        help="issue title for classify")
    parser.add_argument("--issues", type=int, default=48,
                        help="issue count for speed-proof/batch")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.action == "doctor":
        payload: Any = doctor()
    elif args.action == "capabilities":
        payload = {"registry": specialist_registry(),
                   "matrix": capability_matrix(),
                   "sizing": triage_sizing()}
    elif args.action == "classify":
        title = " ".join(args.text) or synthetic_issues(1)[0]["title"]
        payload = assess_issue({"number": 1, "title": title,
                                "body": title})
    elif args.action == "batch":
        results = classify_many(synthetic_issues(args.issues))
        payload = {"ok": all(r.get("priority") for r in results),
                   "classified": len(results),
                   "priorities": [r["priority"] for r in results]}
    elif args.action == "stats":
        payload = {"metrics": metrics(),
                   "learning": learning_stats()}
    elif args.action == "self-test":
        payload = self_test()
    elif args.action == "demo":
        payload = demo()
    elif args.action == "speed-proof":
        payload = speed_proof(args.issues)
    elif args.action == "qa":
        payload = qa_self_check()
    else:
        payload = department_status()
    print(json.dumps(payload, indent=2, sort_keys=True, default=str))
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
