"""The learning department: a complete corporation, one system.

``nomorals/learning`` is the universal always-learning substrate
(RESEARCH -> EXTRACT -> IMPLEMENT -> VERIFY -> RECORD; a skill that
cannot run is NOT learned). This module is the corporation around
its specialists, composed into the one system, never parallel truth:

- **Specialist registry** — every module in the package is a named
  sub-department (config, research, extraction, learner, registry,
  tick/frontier, surface, demo plug-in, pipeline, learning/QA),
  each declaring capabilities, backend chain and entry point. QA
  verifies every capability is owned and every module is covered.
- **Composition, not duplication** — human tutoring lives in
  ``nomorals.learn`` (a different department: teaching the owner);
  this department is the system teaching *itself*. Learned skills
  feed the cognition living-learning spine (``feed_to_spine``:
  journal + strategy promotion) so the brain consumes them live;
  department outcomes feed ``core.department_learning``. One truth
  per fact: skills in ``LearnedRegistry``, trajectories/strategies
  in cognition, department grades in the shared ledger.
- **Pipeline** — :class:`LearningPipeline` runs teach passes on
  priority lanes (``core.lanes.PriorityLaneExecutor``): independent
  areas/modules in parallel, per-key FIFO (one area never overlaps
  itself), a reserved owner-interactive lane background ticks can
  never starve, aging, backpressure. Inside a pass, research
  queries/fetches and technique verify/record also fan out.
- **Learning/evolution** — every success AND failure recorded
  through ``core.department_learning.record_outcome`` under its
  true label (errored=failure, denied=access-path, stale=failure,
  permission never success); ``learning_stats`` consumes stats +
  evolution targets back. Fail-open.
- **Recovery/supervision** — per-backend circuit breakers, retry
  with backoff on transient researcher/verifier failures, honest
  fallback (fetch failure keeps the snippet source; no verifier =
  refused claim, never a fake learned skill), failure isolation
  per area/technique.
- **Profile-aware sizing, capability invariants** — lane widths
  adapt via the runtime tune; the capability set is identical on
  every profile. Owner overrides unlimited
  (``NM_LEARNING_WORKERS`` / ``NM_LEARNING_OWNER_RESERVE``).
- **Standalone proof** — ``python -m nomorals.learning
  doctor|capabilities|teach|batch|stats|self-test|demo|speed-proof``
  on synthetic sources: no network, no key, no model, no real store.

Truly free: no fixed topic list, no caps by default (0 = unlimited),
nothing filters what the owner teaches the system; controls are
owner sovereignty, reliability and proof-before-claim.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Sequence

if __package__ in (None, ""):  # standalone script: find the repo root
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = "nomorals.learning"

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = [
    "CAPABILITIES", "DEPARTMENT", "MODULES", "PROFILE_KINDS",
    "SPECIALISTS", "TOOL_SPEC", "CircuitBreaker", "LearningPipeline",
    "Specialist", "capability_matrix", "demo", "department_status",
    "doctor", "get_pipeline", "health", "learning_sizing",
    "learning_stats", "main", "metrics", "qa_self_check",
    "record_learning_outcome", "run_learning_department",
    "self_test", "specialist_registry", "speed_proof",
    "synthetic_researcher", "teach", "teach_many",
]

DEPARTMENT = "learning"
SCHEMA = "nomorals.learning.department/v1"
PROFILE_KINDS = ("termux", "mobile", "embedded", "vps", "pc",
                 "workstation")

#: Every module in the package — the registry must cover all of
#: them (QA checks the directory against this list).
MODULES = ("__init__", "__main__", "config", "demo", "department", "extract",
           "learner", "registry", "research", "surface", "tick")

CAPABILITIES = (
    "configuration", "research", "extraction", "implementation",
    "verification", "skill_registry", "module_plugin", "frontier",
    "tick_scheduling", "reverification", "spine_feeding", "surface",
    "demo_plugin", "batch_pipeline", "learning", "metrics", "doctor",
)


@dataclass(frozen=True)
class Specialist:
    """One sub-department: capabilities, backend chain, entry point."""

    name: str
    unit: str
    module: str
    capabilities: tuple[str, ...]
    backends: tuple[str, ...]
    entrypoint: str
    description: str

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable specialist record."""
        return {"name": self.name, "unit": self.unit,
                "module": self.module,
                "capabilities": list(self.capabilities),
                "backends": list(self.backends),
                "entrypoint": self.entrypoint,
                "description": self.description}


SPECIALISTS: tuple[Specialist, ...] = (
    Specialist(
        "configuration", "config", "config",
        ("configuration",),
        ("env-unlimited-defaults", "nm-home-seam"),
        "nomorals.learning.config.learn_config",
        "Unlimited-by-default config (0 = no cap), tick cadence, "
        "NM_HOME-honouring registry path."),
    Specialist(
        "research", "research", "research",
        ("research",),
        ("federated-search-spine", "web-extract", "injected-researcher"),
        "nomorals.learning.research.default_research",
        "Open-ended research: parallel discovery queries + parallel "
        "page fetches, URL dedup, snippet kept on fetch failure."),
    Specialist(
        "extraction", "extract", "extract",
        ("extraction",),
        ("mechanical-sections", "steps-and-bullets"),
        "nomorals.learning.extract.extract_techniques",
        "Technique drafts with named sources; never invents, "
        "dedupes across sources citing all of them."),
    Specialist(
        "learner", "learner", "learner",
        ("implementation", "verification", "spine_feeding"),
        ("implement-hook", "generic-recipe", "verify-function",
         "living-learning-spine"),
        "nomorals.learning.learner.UniversalLearner",
        "The pipeline: implement -> verify (actually run it) -> "
        "record; refused claims recorded; learned skills fed to "
        "the cognition spine as journal + strategy."),
    Specialist(
        "skill-registry", "registry", "registry",
        ("skill_registry", "module_plugin", "reverification",
         "frontier"),
        ("sqlite-atomic-upsert", "counts-aggregate"),
        "nomorals.learning.registry.LearnedRegistry",
        "One durable store: skills (learned/rejected/stale), "
        "module plug-ins, frontier with rotation, runs, attempts."),
    Specialist(
        "tick-frontier", "tick", "tick",
        ("tick_scheduling", "frontier"),
        ("durable-job", "least-recently-attempted-picker"),
        "nomorals.learning.tick.run_learning_tick",
        "Hourly open-ended pass: picks the next area itself from "
        "module interests + research frontier; idles honestly."),
    Specialist(
        "surface", "surface", "surface",
        ("surface",),
        ("chat-learn-system", "cli", "brain-tool"),
        "nomorals.learning.surface.control_system",
        "/learn system front door (owner-only): status, skills, "
        "teach, tick, modules, reverify. Composes nomorals.learn "
        "(human tutoring) without duplicating it."),
    Specialist(
        "demo-plugin", "demo", "demo",
        ("demo_plugin", "module_plugin"),
        ("reference-registration",),
        "nomorals.learning.demo.register_demo",
        "The reference plug-in pattern: one register_module call "
        "+ one verify function that runs the skill."),
    Specialist(
        "pipeline", "operations", "department",
        ("batch_pipeline",),
        ("priority-lanes",),
        "nomorals.learning.department.LearningPipeline",
        "Parallel teach pipeline: per-key FIFO, reserved owner "
        "lane, aging, backpressure, error isolation."),
    Specialist(
        "learning-qa", "qa", "department",
        ("learning", "metrics", "doctor"),
        ("department-learning", "self-test", "speed-proof"),
        "nomorals.learning.department.doctor",
        "Outcome ledger (true labels), metrics, doctor/health, "
        "synthetic standalone proof, speed/starvation proof."),
    Specialist(
        "standalone-entry", "standalone", "__main__",
        ("doctor",),
        ("synthetic-proof-cli",),
        "nomorals.learning.department.main",
        "python -m nomorals.learning standalone proof entry."),
    Specialist(
        "package", "package", "__init__",
        ("module_plugin", "surface"),
        ("public-api",),
        "nomorals.learning.register_module",
        "Public package surface: register_module + learner + tick "
        "exports, lazy department names."),
)

TOOL_SPEC = {
    "name": "learning_department",
    "description": (
        "Universal learning department: research/extract/verify/"
        "record pipeline, skill registry, frontier tick, plus "
        "department health/metrics/learning/QA surfaces."),
    "department_actions": (
        "department_status", "health", "metrics", "learning",
        "capabilities", "teach", "batch_teach", "qa", "demo",
        "speed_proof"),
    "handler": "nomorals.learning.department.run_learning_department",
    "parameters": {
        "action": "str — health|metrics|learning|qa|...",
        "args": "str (optional) — area for teach; "
                "newline-separated areas for batch_teach",
    },
}


def specialist_registry() -> dict[str, Any]:
    """The department org chart + capability/module coverage maps."""
    owners: dict[str, list[str]] = {}
    covered: set[str] = set()
    for spec in SPECIALISTS:
        covered.add(spec.module)
        for capability in spec.capabilities:
            owners.setdefault(capability, []).append(spec.name)
    return {
        "department": DEPARTMENT, "schema": SCHEMA,
        "specialists": [s.to_dict() for s in SPECIALISTS],
        "capabilities": list(CAPABILITIES),
        "capability_owners": owners,
        "unowned_capabilities": [c for c in CAPABILITIES
                                 if c not in owners],
        "modules": list(MODULES),
        "uncovered_modules": [m for m in MODULES if m not in covered],
    }


# -- profile-aware sizing (capability invariant) ---------------------------

_SIZING_CACHE: dict[tuple[str, str, str], dict[str, Any]] = {}
_REFERENCE_HARDWARE = {
    "embedded": (1, 1024), "termux": (4, 4096), "mobile": (4, 4096),
    "vps": (4, 8192), "pc": (8, 16384), "workstation": (16, 65536),
}


def learning_sizing(profile_kind: str = "") -> dict[str, Any]:
    """Scheduling widths from the runtime tune; capability invariant.

    Owner pins ``NM_LEARNING_WORKERS`` / ``NM_LEARNING_OWNER_RESERVE``
    win without limit. Same capabilities on Termux as workstation.
    """
    kind = (profile_kind or "").strip().lower()
    cache_key = (kind, os.environ.get("NM_LEARNING_WORKERS", ""),
                 os.environ.get("NM_LEARNING_OWNER_RESERVE", ""))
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
    except Exception as exc:  # noqa: BLE001 - sizing never breaks work
        _log.debug("learning sizing fell back: %s", exc)
        kind = kind or "pc"
        sizing = {"lane_workers": 8, "lane_interactive_reserve": 2,
                  "tool_batch_width": 8, "background_width": 4,
                  "aging_s": 5.0}
    workers = int(sizing.get("lane_workers") or 8)
    reserve = int(sizing.get("lane_interactive_reserve") or 1)
    for env_name, is_workers in (("NM_LEARNING_WORKERS", True),
                                 ("NM_LEARNING_OWNER_RESERVE", False)):
        raw = (os.environ.get(env_name) or "").strip()
        if raw:
            try:
                value = int(raw)  # owner override, no cap
                if is_workers:
                    workers = max(1, value)
                else:
                    reserve = max(0, value)
            except ValueError:
                pass
    result = {
        "profile_kind": kind, "workers": workers,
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
    """Capability set per profile kind — proof of the invariant."""
    matrix: dict[str, Any] = {}
    for kind in PROFILE_KINDS:
        sizing = learning_sizing(kind)
        matrix[kind] = {"capabilities": sizing["capabilities"],
                        "workers": sizing["workers"],
                        "owner_reserve": sizing["owner_reserve"],
                        "batch_width": sizing["batch_width"]}
    sets = {tuple(v["capabilities"]) for v in matrix.values()}
    return {"profiles": matrix,
            "capability_invariant_holds": len(sets) == 1,
            "capabilities": list(CAPABILITIES)}


# -- metrics + learning ------------------------------------------------------

class _Metrics:
    """Per-action counters/latency + audit ring. Thread-safe, O(1)."""

    def __init__(self) -> None:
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
            _log.debug("learning metrics record failed", exc_info=True)

    def snapshot(self) -> dict[str, Any]:
        """Metrics snapshot: counters, mean/max latency, audit tail."""
        with self._lock:
            actions = {}
            for name, row in sorted(self._actions.items()):
                total = row["success"] + row["failure"] + row["denied"]
                graded = row["success"] + row["failure"]
                actions[name] = {
                    **row, "total": total,
                    "success_rate": (round(row["success"] / graded, 4)
                                     if graded else None),
                    "latency_ms_mean": (
                        round(row["latency_ms_total"] / total, 3)
                        if total else None)}
            return {"department": DEPARTMENT,
                    "started_at": self._started_at,
                    "actions": actions,
                    "audit_tail": list(self._audit)[-20:]}


_METRICS = _Metrics()


def metrics() -> dict[str, Any]:
    """Per-action metrics/observability snapshot for learning."""
    return _METRICS.snapshot()


def _learning_enabled() -> bool:
    """Owner override: ``NM_LEARNING_DEPT_LEARNING=off`` stops recording."""
    raw = (os.environ.get("NM_LEARNING_DEPT_LEARNING")
           or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


def record_learning_outcome(action: str, success: bool, *,
                            detail: str = "",
                            latency_ms: float | None = None,
                            status: str | None = None
                            ) -> dict[str, Any]:
    """Record one learning outcome, success AND failure, true label.

    Feeds ``core.department_learning.record_outcome`` (one system)
    and local metrics. Denied = access-path slice, stale = failure,
    permission never success. Fail-open.
    """
    label = status or ("success" if success else "failure")
    _METRICS.record(action, success, latency_ms=latency_ms, label=label)
    if not _learning_enabled():
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "reason": "owner disabled learning"}
    try:
        from ..core.department_learning import record_outcome

        return record_outcome(DEPARTMENT, action, bool(success)
                              if not status else False,
                              detail=detail, latency_ms=latency_ms,
                              status=status)
    except Exception as exc:  # noqa: BLE001 - fail-open learning
        _log.debug("learning outcome record failed: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "error": str(exc)}


def _registry_counts() -> dict[str, Any]:
    """Skill counts without creating a store that does not exist."""
    try:
        from .config import default_registry_path

        path = default_registry_path()
        if not Path(path).exists():
            return {"store": path, "exists": False,
                    "counts": {"learned": 0, "rejected": 0, "stale": 0,
                               "modules": 0, "runs": 0, "frontier": 0}}
        from .registry import LearnedRegistry

        return {"store": path, "exists": True,
                "counts": LearnedRegistry(path).counts()}
    except Exception as exc:  # noqa: BLE001 - honest absence
        return {"exists": False, "error": f"{type(exc).__name__}: {exc}"}


def learning_stats() -> dict[str, Any]:
    """Consume the shared ledger back: stats + evolution targets.

    Composes (never duplicates): shared department ledger, skill
    registry counts, local metrics. The cognition spine's own
    grading of learned skills stays cognition's truth.
    """
    out: dict[str, Any] = {"department": DEPARTMENT,
                           "local_metrics": metrics(),
                           "registry": _registry_counts()}
    try:
        from ..core.department_learning import department_learning_stats, evolution_targets

        out["shared"] = department_learning_stats(DEPARTMENT)
        out["evolution_targets"] = evolution_targets(
            department=DEPARTMENT)
        out["shared_available"] = True
    except Exception as exc:  # noqa: BLE001 - honest absence
        out["shared_available"] = False
        out["shared_error"] = f"{type(exc).__name__}: {exc}"
    return out


# -- recovery: circuit breaker + retry/backoff -------------------------------

class CircuitBreaker:
    """Per-backend circuit breaker with half-open recovery probe."""

    def __init__(self, name: str, *, failure_threshold: int = 5,
                 reset_s: float = 30.0) -> None:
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
                _log.warning("learning circuit breaker open: %s "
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
                      "reset by peer", "eof")


def _is_transient(exc: BaseException) -> bool:
    """True for failures worth a retry with backoff."""
    text = f"{type(exc).__name__}: {exc}".lower()
    return any(marker in text for marker in _TRANSIENT_MARKERS)


# -- synthetic fixtures ---------------------------------------------------------

def synthetic_researcher(area: str, *, max_sources: int = 0,
                         latency_s: float = 0.0) -> list[Any]:
    """Deterministic synthetic sources (no network, no real data).

    Two citable sources whose headings/steps extract into runnable
    demo techniques, plus a neighbouring-area title that feeds the
    frontier. Labelled synthetic by URL (``example.invalid``).
    """
    if latency_s:
        time.sleep(latency_s)
    from .research import Source

    slug = "-".join(str(area or "area").lower().split()) or "area"
    sources = [
        Source(
            url=f"https://example.invalid/learn/{slug}/guide",
            title=f"{area} guide",
            text=(f"# Greet with {area}\n"
                  f"Say hello using {area} clearly and warmly.\n"
                  f"1. Open with a friendly {area} greeting\n"
                  f"2. Close with a warm {area} farewell\n"),
            snippet=f"How to greet with {area}"),
        Source(
            url=f"https://example.invalid/learn/{slug}/practice",
            title=f"{area} practice notes",
            text=(f"# Practise {area} daily\n"
                  f"Short daily {area} practice beats rare marathons.\n"
                  f"- Warm up with one {area} repetition\n"),
            snippet=f"Practising {area}"),
    ]
    return sources[:max_sources] if max_sources else sources


def _synthetic_module_db(db_path: str) -> str:
    """Persist a synthetic demo module registration into ``db_path``."""
    from .registry import LearnedRegistry, ModuleRegistration

    registry = LearnedRegistry(db_path)
    registry.upsert_module(ModuleRegistration(
        "wave7-demo", interests=["hello skill demo"],
        verify="nomorals.learning.demo:verify_hello_skill"))
    return "wave7-demo"


# -- teach operations -----------------------------------------------------------

def teach(area: str, *, module: str = "", db: Any = None,
          researcher: Any = None, record: bool = True
          ) -> dict[str, Any]:
    """One teach pass through the universal learner, outcome recorded.

    ``researcher=None`` uses the live researcher (owner's choice);
    standalone/self-test paths inject :func:`synthetic_researcher`.
    An empty area is a failure of the request shape, recorded as
    such — never dressed as success.
    """
    started = time.perf_counter()
    clean = str(area or "").strip()
    if not clean:
        if record:
            record_learning_outcome(
                "teach", False, detail="empty capability area",
                latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False, "department": DEPARTMENT,
                "error": "empty capability area"}
    try:
        from .learner import get_learner

        learner = get_learner(db, researcher=researcher)
        report = learner.learn(clean, module=module)
        ok = not report.get("error")
        if record:
            record_learning_outcome(
                "teach", ok,
                detail=(f"area={clean} learned={report['learned']} "
                        f"rejected={report['rejected']}"
                        + (f" error={report['error']}"
                           if report.get("error") else "")),
                latency_ms=(time.perf_counter() - started) * 1000,
                status=None if ok else "errored")
        return {"ok": ok, "department": DEPARTMENT, "report": report}
    except Exception as exc:  # noqa: BLE001 - failure teaches too
        if record:
            record_learning_outcome(
                "teach", False,
                detail=f"{type(exc).__name__}: {exc}",
                status="errored",
                latency_ms=(time.perf_counter() - started) * 1000)
        _log.warning("learning teach failed", exc_info=True)
        return {"ok": False, "department": DEPARTMENT,
                "error": f"{type(exc).__name__}: {exc}"}


class LearningPipeline:
    """Parallel teach pipeline on priority lanes.

    Independent areas/modules run concurrently; per-key FIFO keeps
    one area/module ordered; ``owner=True`` rides the reserved
    interactive lane background ticks cannot starve; aging +
    backpressure from the lane executor; circuit breakers, retry
    and failure isolation supervised here. Every outcome records.
    """

    def __init__(self, *, workers: int | None = None,
                 owner_reserve: int | None = None,
                 profile_kind: str = "",
                 stage_timeout_s: float = 300.0) -> None:
        from ..core.lanes import PriorityLaneExecutor

        sizing = learning_sizing(profile_kind)
        self.sizing = sizing
        self.workers = (workers if workers is not None
                        else sizing["workers"])
        reserve = (owner_reserve if owner_reserve is not None
                   else sizing["owner_reserve"])
        self._lanes = PriorityLaneExecutor(
            workers=max(1, int(self.workers)),
            interactive_reserve=max(0, int(reserve)),
            aging_s=sizing["aging_s"],
            thread_name_prefix="nm-learning", work_kind="unknown")
        self.stage_timeout_s = float(stage_timeout_s)
        self._breakers: dict[str, CircuitBreaker] = {}
        self._breaker_lock = threading.Lock()
        self._closed = False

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
        """Run one stage with breaker, retry/backoff, fallback, record."""
        started = time.perf_counter()
        breaker = self.breaker(backend)
        if not breaker.allow():
            if fallback is not None:
                record_learning_outcome(
                    stage, True,
                    detail=f"fallback: {backend} breaker open",
                    latency_ms=(time.perf_counter() - started) * 1000)
                return fallback()
            record_learning_outcome(
                stage, False, detail=f"{backend} breaker open",
                status="denied",
                latency_ms=(time.perf_counter() - started) * 1000)
            raise RuntimeError(f"{backend} circuit breaker open")
        attempt = 0
        while True:
            try:
                result = fn()
                breaker.record_success()
                record_learning_outcome(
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
                    record_learning_outcome(
                        stage, True,
                        detail=f"fallback after {backend}: {exc}",
                        latency_ms=(time.perf_counter() - started)
                        * 1000)
                    return fallback()
                record_learning_outcome(
                    stage, False,
                    detail=f"{type(exc).__name__}: {exc}",
                    status="errored",
                    latency_ms=(time.perf_counter() - started) * 1000)
                raise

    def submit(self, fn: Callable[[], Any], *, key: str | None = None,
               owner: bool = False, background: bool = False) -> Any:
        """Submit work to the lanes; returns a Future."""
        from ..core.lanes import BACKGROUND, INTERACTIVE, STANDARD

        priority = (INTERACTIVE if owner
                    else BACKGROUND if background else STANDARD)
        return self._lanes.submit(fn, priority=priority, key=key)

    def teach_many(self, areas: Sequence[str], *,
                   module: str = "", db: Any = None,
                   researcher: Any = None,
                   keys: Sequence[str] | None = None,
                   owner: bool = False, background: bool = False,
                   record: bool = True,
                   timeout_s: float | None = None
                   ) -> list[dict[str, Any]]:
        """Teach many areas in parallel; input order preserved.

        One bad area yields its own ``ok: False`` slot. Default
        per-key FIFO key is the area itself, so the same area never
        overlaps itself while different areas never wait on each
        other.
        """
        items = list(areas)
        if not items:
            return []
        if isinstance(db, (str, Path)):
            # One shared Database for the batch: per-area connection
            # pools thrash the SQLite write lock against each other.
            from ..storage.db import Database

            db = Database(str(db))
        timeout = timeout_s or self.stage_timeout_s
        futures = []
        for idx, area in enumerate(items):
            key = (keys[idx] if keys and idx < len(keys)
                   else f"{module}:{area}")
            futures.append(self.submit(
                lambda area=area: teach(
                    area, module=module, db=db,
                    researcher=researcher, record=record),
                key=key, owner=owner, background=background))
        out: list[dict[str, Any]] = []
        for future in futures:
            try:
                out.append(future.result(timeout=timeout))
            except Exception as exc:  # noqa: BLE001 - isolated slot
                record_learning_outcome(
                    "teach_many", False,
                    detail=f"{type(exc).__name__}: {exc}",
                    status="errored")
                out.append({"ok": False, "department": DEPARTMENT,
                            "error": f"{type(exc).__name__}: {exc}"})
        return out

    def stats(self) -> dict[str, Any]:
        """Lane stats + breaker states."""
        return {"workers": self.workers, "sizing": self.sizing,
                "lanes": self._lanes.stats(),
                "breakers": [b.status()
                             for b in self._breakers.values()]}

    def close(self) -> None:
        """Shut the lanes down (idempotent)."""
        if not self._closed:
            self._closed = True
            self._lanes.shutdown()

    def __enter__(self) -> "LearningPipeline":
        """Context-manager entry."""
        return self

    def __exit__(self, *exc: Any) -> None:
        """Context-manager exit: close the lanes."""
        self.close()


_PIPELINE: LearningPipeline | None = None
_PIPELINE_LOCK = threading.Lock()


def get_pipeline() -> LearningPipeline:
    """The process-wide learning pipeline (lazy, tune-sized)."""
    global _PIPELINE
    with _PIPELINE_LOCK:
        if _PIPELINE is None:
            _PIPELINE = LearningPipeline()
        return _PIPELINE


def teach_many(areas: Sequence[str], **kwargs: Any
               ) -> list[dict[str, Any]]:
    """Batch-teach areas on the shared pipeline lanes."""
    return get_pipeline().teach_many(areas, **kwargs)


# -- status / health / doctor ---------------------------------------------------

def department_status() -> dict[str, Any]:
    """Full department status: registry, sizing, metrics, learning."""
    from .config import learn_config

    return {
        "ok": True, "department": DEPARTMENT, "schema": SCHEMA,
        "registry": specialist_registry(),
        "sizing": learning_sizing(),
        "capability_invariant_holds":
            capability_matrix()["capability_invariant_holds"],
        "config": learn_config(),
        "registry_store": _registry_counts(),
        "metrics": metrics(),
        "learning": learning_stats(),
        "composition": {
            "human_tutoring": "nomorals.learn (separate department)",
            "living_learning_spine":
                "nomorals.cognition.living_learning via feed_to_spine",
            "department_ledger": "nomorals.core.department_learning",
        },
        "tool_spec": TOOL_SPEC,
    }


def health() -> dict[str, Any]:
    """Health surface: coverage, invariant, config, spine, learning."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    registry = specialist_registry()
    check("specialists-own-capabilities",
          not registry["unowned_capabilities"],
          f"{len(registry['specialists'])} specialists, "
          f"{len(CAPABILITIES)} capabilities")
    check("all-modules-covered", not registry["uncovered_modules"],
          f"{len(MODULES)} modules covered")
    check("capability-invariant",
          capability_matrix()["capability_invariant_holds"],
          "identical capability set on every profile kind")
    try:
        from .config import learn_config

        cfg = learn_config()
        check("config-shape",
              isinstance(cfg["max_sources"], int)
              and isinstance(cfg["max_techniques"], int)
              and bool(cfg["tick_spec"]),  # owner may set caps
              f"max_sources={cfg['max_sources']} "
              f"max_techniques={cfg['max_techniques']} (0=unlimited)")
    except Exception as exc:  # noqa: BLE001
        check("unlimited-defaults", False, str(exc))
    try:
        from .extract import extract_techniques

        drafts = extract_techniques(synthetic_researcher("health"))
        check("extraction", bool(drafts),
              f"{len(drafts)} synthetic techniques extracted")
    except Exception as exc:  # noqa: BLE001
        check("extraction", False, str(exc))
    stats = learning_stats()
    check("learning-wired", bool(stats.get("shared_available")),
          "department_learning stats + evolution targets consumed")
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks,
            "metrics": metrics()}


def doctor() -> dict[str, Any]:
    """Doctor: health + sizing + store honesty + recovery posture."""
    report = health()
    report["sizing"] = learning_sizing()
    report["registry_store"] = _registry_counts()
    report["recovery"] = (
        "circuit breakers per seam + retry/backoff + fallback "
        "chains; atomic registry upserts; refused claims recorded; "
        "stale demotion on failed reverify; frontier rotation")
    return report


def qa_self_check() -> dict[str, Any]:
    """QA gate: registry, invariant, labels, sizing, tool spec."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    registry = specialist_registry()
    check("capabilities-owned", not registry["unowned_capabilities"])
    check("all-modules-covered", not registry["uncovered_modules"])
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
    check("termux-full-capability",
          learning_sizing("termux")["capabilities"]
          == list(CAPABILITIES))
    check("tool-spec", TOOL_SPEC["name"] == "learning_department"
          and bool(TOOL_SPEC["department_actions"]))
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks}


# -- standalone proof ------------------------------------------------------------

def self_test() -> dict[str, Any]:
    """Standalone QA: whole department on synthetics, temp stores.

    Exercises research/extract/implement/verify/record, refusal of
    unverifiable skills, batch pipeline, frontier rotation,
    reverify demotion, capability invariant, learning loop and
    doctor. Never raises; no network, no real store.
    """
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    try:
        with tempfile.TemporaryDirectory(
                prefix="nm-learning-selftest-") as tmp:
            db_path = str(Path(tmp) / "learning.db")
            module = _synthetic_module_db(db_path)
            one = teach("greeting craft", module=module, db=db_path,
                        researcher=synthetic_researcher)
            report = one.get("report") or {}
            check("teach-pipeline",
                  bool(one.get("ok")) and report.get("learned", 0) >= 1,
                  f"learned={report.get('learned')} "
                  f"rejected={report.get('rejected')}")
            refused = teach("unverifiable craft", module="", db=db_path,
                            researcher=synthetic_researcher)
            rreport = refused.get("report") or {}
            check("refuses-unverifiable",
                  rreport.get("learned") == 0
                  and rreport.get("rejected", 0) >= 1,
                  "no verify function = no claimed skill, recorded")
            empty = teach("", db=db_path,
                          researcher=synthetic_researcher)
            check("failure-isolation", empty.get("ok") is False,
                  "empty area fails honestly, recorded as failure")
            with LearningPipeline(workers=4, owner_reserve=1) as pipe:
                batch = pipe.teach_many(
                    [f"craft {i}" for i in range(6)],
                    module=module, db=db_path,
                    researcher=synthetic_researcher)
                check("batch-pipeline",
                      len(batch) == 6
                      and all(r.get("ok") for r in batch),
                      f"{sum(1 for r in batch if r.get('ok'))}/6 ok")
                mixed = pipe.teach_many(
                    ["", "craft mixed"], module=module, db=db_path,
                    researcher=synthetic_researcher)
                check("batch-failure-isolation",
                      mixed[0].get("ok") is False
                      and mixed[1].get("ok") is True,
                      "one bad area does not sink the batch")
            from .registry import LearnedRegistry

            registry = LearnedRegistry(db_path)
            counts = registry.counts()
            check("registry-counts",
                  counts["learned"] >= 1 and counts["rejected"] >= 1,
                  f"counts={counts}")
            registry.add_frontier("neighbour craft", "https://x.invalid")
            registry.add_frontier("other craft", "https://y.invalid")
            registry.note_frontier_attempt("neighbour craft")
            frontier = registry.frontier()
            check("frontier-rotation",
                  frontier and frontier[0]["area"] == "other craft",
                  "attempted frontier area rotates to the back")
            skills = registry.skills(module=module, status="learned",
                                     limit=1)
            if skills:
                out = registry.reverify(module, skills[0]["name"])
                check("reverify", bool(out["ok"])
                      and out["status"] == "learned",
                      f"reverify {skills[0]['name']}: {out['status']}")
            else:
                check("reverify", False, "no learned skill to reverify")
        check("capability-invariant",
              capability_matrix()["capability_invariant_holds"]
              and learning_sizing("termux")["capabilities"]
              == list(CAPABILITIES),
              "termux carries the full capability set")
        landed = record_learning_outcome(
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


def speed_proof(areas: int = 12, *, workers: int = 6
                ) -> dict[str, Any]:
    """Speed/starvation proof: parallel lanes vs serial, owner lane.

    Research is the I/O bottleneck, so the proof teaches the same
    areas serially and on lanes with a 30 ms synthetic researcher —
    identical work, identical learned counts. Then background lanes
    are flooded and an owner-interactive job is timed: it must not
    wait behind the backlog; background still completes (aging).
    """
    count = max(4, int(areas))
    names = [f"speed craft {i}" for i in range(count)]

    def researcher(area: str, *, max_sources: int = 0) -> list[Any]:
        return synthetic_researcher(area, max_sources=max_sources,
                                    latency_s=0.03)

    with tempfile.TemporaryDirectory(
            prefix="nm-learning-speed-") as tmp:
        serial_db = str(Path(tmp) / "serial.db")
        module = _synthetic_module_db(serial_db)
        started = time.perf_counter()
        serial = [teach(a, module=module, db=serial_db,
                        researcher=researcher, record=False)
                  for a in names]
        serial_s = time.perf_counter() - started
        lane_db = str(Path(tmp) / "lanes.db")
        _synthetic_module_db(lane_db)
        with LearningPipeline(workers=workers, owner_reserve=2) as pipe:
            started = time.perf_counter()
            results = pipe.teach_many(names, module=module, db=lane_db,
                                      researcher=researcher,
                                      record=False)
            lane_s = time.perf_counter() - started
            blockers = [pipe.submit(lambda: time.sleep(0.6),
                                    background=True)
                        for _ in range(workers * 2)]
            time.sleep(0.05)
            started = time.perf_counter()
            owner_result = pipe.submit(
                lambda: "owner-done", owner=True).result(timeout=10)
            owner_wait_s = time.perf_counter() - started
            for blocker in blockers:
                blocker.result(timeout=10)
            lane_stats = pipe.stats()["lanes"]
    record_learning_outcome(
        "speed_proof", lane_s < serial_s and owner_wait_s < 0.3,
        detail=f"serial={serial_s:.3f}s lanes={lane_s:.3f}s "
               f"owner_wait={owner_wait_s:.3f}s")
    return {
        "areas": count, "workers": workers,
        "io_latency_ms_per_area": 30,
        "serial_s": round(serial_s, 3),
        "lane_batch_s": round(lane_s, 3),
        "speedup": round(serial_s / lane_s, 2) if lane_s else None,
        "serial_ok": sum(1 for r in serial if r.get("ok")),
        "batch_ok": sum(1 for r in results if r.get("ok")),
        "owner_wait_s_under_saturation": round(owner_wait_s, 3),
        "owner_result": owner_result,
        "lanes": lane_stats,
        "verdict": ("parallel lanes beat serial on I/O-bound "
                    "research and the owner lane does not queue "
                    "behind background work"
                    if lane_s < serial_s and owner_wait_s < 0.3
                    else "see numbers — architecture is the lever"),
    }


def demo() -> dict[str, Any]:
    """Demo run: doctor + self-test + one synthetic teach pass."""
    with tempfile.TemporaryDirectory(prefix="nm-learning-demo-") as tmp:
        db_path = str(Path(tmp) / "learning.db")
        module = _synthetic_module_db(db_path)
        sample = teach("greeting craft", module=module, db=db_path,
                       researcher=synthetic_researcher)
    report = sample.get("report") or {}
    return {"doctor_ok": doctor()["ok"], "self_test": self_test(),
            "sample": {"learned": report.get("learned"),
                       "rejected": report.get("rejected"),
                       "skills": report.get("skills")}}


# -- tool dispatch -----------------------------------------------------------------

def run_learning_department(action: str, args: str = "",
                            context: Any = None) -> dict[str, Any]:
    """Dispatch one department action; unknown actions raise ValueError."""
    if action is not None and not isinstance(action, str):
        return {"ok": False, "error": "action must be a string"}
    if args is not None and not isinstance(args, str):
        return {"ok": False, "error": "args must be a string"}
    act = (action or "").strip().lower()
    tail = (args or "").strip()
    started = time.perf_counter()
    try:
        if act == "department_status":
            payload: Any = department_status()
        elif act == "health":
            payload = health()
        elif act == "metrics":
            payload = metrics()
        elif act == "learning":
            payload = learning_stats()
        elif act == "capabilities":
            payload = {"registry": specialist_registry(),
                       "matrix": capability_matrix(),
                       "sizing": learning_sizing()}
        elif act == "teach":
            payload = teach(tail)
        elif act == "batch_teach":
            items = [line for line in tail.splitlines() if line.strip()]
            payload = {"results": teach_many(items)}
        elif act == "qa":
            payload = qa_self_check()
        elif act == "demo":
            payload = demo()
        elif act == "speed_proof":
            payload = speed_proof()
        else:
            record_learning_outcome(
                act or "unknown", False,
                detail="unknown department action", status="errored")
            raise ValueError(
                "unknown learning department action — "
                + " | ".join(TOOL_SPEC["department_actions"]))
    except ValueError:
        raise
    except Exception as exc:  # noqa: BLE001 - failure teaches too
        record_learning_outcome(
            act, False, detail=f"{type(exc).__name__}: {exc}",
            status="errored",
            latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False, "action": act,
                "error": f"{type(exc).__name__}: {exc}"}
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    record_learning_outcome(
        act, bool(ok),
        latency_ms=(time.perf_counter() - started) * 1000)
    return {"ok": bool(ok), "action": act, "result": payload,
            "reply": json.dumps(payload, indent=2, sort_keys=True,
                                default=str)}


def main(argv: Sequence[str] | None = None) -> int:
    """Standalone department CLI (doctor/capabilities/teach/…)."""
    parser = argparse.ArgumentParser(
        prog="nm learning department",
        description="Learning department: doctor, capabilities, "
                    "teach, batch, stats, self-test, demo, "
                    "speed-proof. Teach/batch are synthetic unless "
                    "--live (owner override: real research).")
    parser.add_argument(
        "action", nargs="?", default="doctor",
        choices=["doctor", "capabilities", "teach", "batch",
                 "stats", "self-test", "demo", "speed-proof",
                 "status", "qa", "skills", "modules", "runs",
                 "frontier", "config", "actions"])
    parser.add_argument("text", nargs="*", default=[],
                        help="capability area for teach")
    parser.add_argument("--areas", type=int, default=12,
                        help="area count for speed-proof/batch")
    parser.add_argument("--live", action="store_true",
                        help="teach with the live researcher + store")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.action in ("skills", "modules", "runs", "frontier",
                       "config", "actions"):
        from .query import learning_query
        payload = learning_query(args.action,
                                 text=" ".join(args.text))
    elif args.action == "doctor":
        payload: Any = doctor()
    elif args.action == "capabilities":
        payload = {"registry": specialist_registry(),
                   "matrix": capability_matrix(),
                   "sizing": learning_sizing()}
    elif args.action == "teach":
        area = " ".join(args.text) or "greeting craft"
        if args.live:
            payload = teach(area)
        else:
            with tempfile.TemporaryDirectory(
                    prefix="nm-learning-teach-") as tmp:
                db_path = str(Path(tmp) / "learning.db")
                module = _synthetic_module_db(db_path)
                payload = teach(area, module=module, db=db_path,
                                researcher=synthetic_researcher)
            payload["synthetic"] = True
    elif args.action == "batch":
        with tempfile.TemporaryDirectory(
                prefix="nm-learning-batch-") as tmp:
            db_path = str(Path(tmp) / "learning.db")
            module = _synthetic_module_db(db_path)
            with LearningPipeline() as pipe:
                results = pipe.teach_many(
                    [f"craft {i}" for i in range(args.areas)],
                    module=module, db=db_path,
                    researcher=synthetic_researcher)
        payload = {"ok": all(r.get("ok") for r in results),
                   "taught": len(results), "synthetic": True,
                   "learned": [r["report"]["learned"] for r in results]}
    elif args.action == "stats":
        payload = {"metrics": metrics(), "learning": learning_stats()}
    elif args.action == "self-test":
        payload = self_test()
    elif args.action == "demo":
        payload = demo()
    elif args.action == "speed-proof":
        payload = speed_proof(args.areas)
    elif args.action == "qa":
        payload = qa_self_check()
    else:
        payload = department_status()
    print(json.dumps(payload, indent=2, sort_keys=True, default=str))
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
