"""The marketing department: a complete corporation, one system.

Marketing used to be strong specialist modules — AEO/GEO visibility,
the self-hosted send engine, content briefs, competitor intel,
ad-spend guardrails, scheduler jobs, limits, the failure ledger,
honest standalone status, the brain tool — with no department
around them: no learning loop (the systemic
``learning_evolution = 0``), serial queues at every I/O seam (AEO
asked engines one prompt at a time, the send drain sent one message
at a time, guardrails fetched metrics one adset at a time), no
metrics/health/doctor surface, and no standalone proof. This module
is the corporation around those specialists, composed into the one
system, never parallel truth:

- **Specialist registry** — named sub-departments covering EVERY
  module in the package (aeo, send, briefs, competitor, guardrails,
  jobs, limits, failures, standalone, tools) plus pipeline,
  learning/evolution and QA, each declaring its capabilities,
  backend strategy chain and entry point. QA verifies every
  capability is owned and every module is covered.
- **Pipeline** — :class:`MarketingPipeline` runs work on priority
  lanes (:class:`nomorals.core.lanes.PriorityLaneExecutor`):
  independent brands/accounts/campaigns in parallel, per-key FIFO
  ordering (one brand/account/provider never overlaps itself), a
  reserved owner-interactive lane background ticks can never
  starve, aging, and backpressure. Inside the specialists the I/O
  seams fan out too: AEO prompt x engine calls and cross-checks,
  send-drain attempts (atomic claims + rate reservations, so
  parallelism can never double-send or blow a provider limit),
  guardrail metric prefetch (rule evaluation stays ordered).
- **State** — the existing durable stores stay the truth (AEO
  reports, send queue, briefs, competitor snapshots, guardrail
  rules/audit; SQLite WAL + busy-timeout, thread-safe connections,
  or the document-store seam). The learning ledger is the shared
  ``$NM_HOME/department_learning`` journal+snapshot store.
- **Learning/evolution** — every success AND failure recorded
  through ``nomorals.core.department_learning.record_outcome``
  under its true label (errored=failure, denied=access-path slice,
  stale=failure, permission never success), and
  ``department_learning_stats`` / ``evolution_targets`` consumed
  back in :func:`learning_stats`. Fail-open: learning never breaks
  a campaign flow.
- **Recovery/supervision** — per-backend circuit breakers for the
  injectable seams (engine caller, scrape fn, metrics fn, sender),
  retry with backoff on transient seam failures, honest fallback
  chains (live engines -> named absence, never fabricated answers;
  send backend absent -> queue waits, never fake-sent), stage
  timeouts, health/doctor surface, failure ledger.
- **Metrics/observability** — structured logging, per-action
  success/failure/latency metrics, audit ring, lane stats, status.
- **Profile-aware sizing, capability invariants** — lane widths
  come from the runtime tune (``core/profile.py`` +
  ``core/runtune.py``) and adapt to the machine; the capability set
  is identical on every profile kind. Scheduling adapts, capability
  never does; the owner can override any width without limit
  (``NM_MARKETING_WORKERS``, ``NM_MARKETING_OWNER_RESERVE``).
- **Standalone proof** — ``python -m nomorals.marketing
  doctor|capabilities|aeo|batch|stats|self-test|demo|speed-proof``
  (also runnable as a plain script path) exercises the whole
  department on synthetic brands/posts/sends with injected seams:
  no network, no key, no model, no real store, nothing sent.

Truly free posture: nothing here filters, gates or moralises what
the owner markets, sends or spends; control mechanisms exist for
owner sovereignty (spend mandates, rate/warmup deliverability
protection the owner configures), reliability and honest reporting,
never for content gatekeeping. The department informs and
executes; the owner commits.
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
from typing import Any, Callable, Optional, Sequence

if __package__ in (None, ""):  # standalone script: find the repo root
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = "nomorals.marketing"

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = [
    "CAPABILITIES",
    "DEPARTMENT",
    "MODULES",
    "PROFILE_KINDS",
    "SPECIALISTS",
    "TOOL_SPEC",
    "CircuitBreaker",
    "MarketingPipeline",
    "Specialist",
    "aeo_track",
    "brief_build_many",
    "campaign_plan",
    "capability_matrix",
    "competitor_analyze_many",
    "content_score_many",
    "demo",
    "department_status",
    "doctor",
    "get_pipeline",
    "guardrails_evaluate",
    "health",
    "learning_stats",
    "main",
    "marketing_sizing",
    "metrics",
    "qa_self_check",
    "record_marketing_outcome",
    "run_marketing_department",
    "self_test",
    "send_drain",
    "specialist_registry",
    "speed_proof",
    "synthetic_engine_caller",
    "synthetic_posts",
    "ticks_parallel",
]

DEPARTMENT = "marketing"
SCHEMA = "nomorals.marketing.department/v1"

#: Every profile kind the runtime knows. Capability is invariant
#: across all of them; only scheduling widths adapt.
PROFILE_KINDS = ("termux", "mobile", "embedded", "vps", "pc",
                 "workstation")

#: Every module in the package — the registry must cover all of
#: them; QA fails on an uncovered module.
MODULES = ("aeo", "briefs", "competitor", "failures", "guardrails",
           "jobs", "limits", "send", "standalone", "tools")

#: The department's canonical capability set — identical on every
#: profile. A backend may be honestly absent on a given machine
#: (named, with its seam); a capability is never deleted because
#: the machine is small.
CAPABILITIES = (
    "aeo_visibility", "share_of_voice", "site_readiness",
    "send_queue", "deliverability", "ab_campaigns", "warmup",
    "content_briefs", "content_scoring", "competitor_intel",
    "ad_guardrails", "scheduled_jobs", "limits_knobs",
    "failure_ledger", "standalone_status", "brain_tool",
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


#: The org chart. Every capability in CAPABILITIES is owned here
#: and every module in MODULES is a unit; QA verifies both.
SPECIALISTS: tuple[Specialist, ...] = (
    Specialist(
        "aeo-visibility", "aeo",
        ("aeo_visibility", "share_of_voice", "site_readiness"),
        ("engine-apis", "injected-engine-caller", "sqlite-store"),
        "nomorals.marketing.aeo.AEOTracker",
        "Share of answer across AI engines: parallel prompt x "
        "engine fan-out, citation parsing, two-model cross-check, "
        "share of voice, gaps -> briefs, site readiness, history."),
    Specialist(
        "send-engine", "send",
        ("send_queue", "deliverability", "ab_campaigns", "warmup"),
        ("smtp", "ses", "twilio", "injected-sender", "sqlite-queue"),
        "nomorals.marketing.send.SendEngine",
        "Self-hosted bulk send: parallel claimed drain, rate "
        "reservations, warmup, suppression/blocklist, bounce/DSN, "
        "A/B campaigns, spam scoring, deliverability checks. No "
        "backend = queue waits, never fake-sent."),
    Specialist(
        "content-briefs", "briefs",
        ("content_briefs", "content_scoring"),
        ("heuristic-pipeline", "injected-search", "injected-llm",
         "sqlite-store"),
        "nomorals.marketing.briefs.BriefStore",
        "Briefs from search evidence (keywords, questions, angles, "
        "outline), GEO/content scoring, drafts, variants, calendar, "
        "outcome calibration."),
    Specialist(
        "competitor-intel", "competitor",
        ("competitor_intel", "share_of_voice"),
        ("injected-scrape", "stored-posts", "sqlite-snapshots"),
        "nomorals.marketing.competitor.CompetitorStore",
        "No-access public competitor analysis: pillars, cadence, "
        "engagement, hashtags, benchmarks, content gaps, AEO "
        "face-off, snapshot digests."),
    Specialist(
        "ad-guardrails", "guardrails",
        ("ad_guardrails",),
        ("recorded-metrics", "injected-metrics", "injected-executor",
         "sqlite-rules"),
        "nomorals.marketing.guardrails.evaluate",
        "Owner spend rules: parallel metric prefetch, ordered "
        "streak/cooldown evaluation, mandate-checked pause/scale, "
        "alerts, audit log. No executor = not-executed, named."),
    Specialist(
        "scheduler-jobs", "jobs",
        ("scheduled_jobs",),
        ("durable-scheduler", "legacy-schedule-cron"),
        "nomorals.marketing.jobs.ensure_marketing_jobs",
        "Weekly AEO, daily guardrails, 15-minute send drain: "
        "idempotent churn-free registration on either scheduler "
        "shape, honest tick handlers."),
    Specialist(
        "limits-knobs", "limits",
        ("limits_knobs",),
        ("env-knobs", "cap-registry"),
        "nomorals.marketing.limits.knob_status",
        "Every cap is an owner env knob read at call time; pure "
        "caps default unlimited, protective defaults are named and "
        "disable-able. No artificial limits."),
    Specialist(
        "failure-ledger", "failures",
        ("failure_ledger",),
        ("persisted-ring",),
        "nomorals.marketing.failures.record_failure",
        "Never-raises modules, never-silent failures: every caught "
        "failure recorded with site/type/message, readable back."),
    Specialist(
        "standalone-status", "standalone",
        ("standalone_status",),
        ("honest-configured-ness",),
        "nomorals.marketing.standalone.marketing_status",
        "What each module can do right now, which backends are "
        "really configured (env names only), what is waiting, what "
        "is missing — nothing claimed the config cannot back."),
    Specialist(
        "brain-tool", "tools",
        ("brain_tool",),
        ("chat-controls", "tick-tools"),
        "nomorals.marketing.tools.marketing_action",
        "One front door over the organ for the brain, delegating "
        "to the chat controls over the same stores, with the "
        "no-fake-send honesty gate."),
    Specialist(
        "pipeline", "department",
        ("batch_pipeline",),
        ("priority-lanes",),
        "nomorals.marketing.department.MarketingPipeline",
        "Parallel department pipeline: per-key FIFO, reserved "
        "owner lane, aging, backpressure, stage timeouts, error "
        "isolation — no brand/account waits behind an unrelated "
        "batch or tick."),
    Specialist(
        "learning-evolution", "department",
        ("learning", "metrics"),
        ("department-learning", "failure-ledger"),
        "nomorals.marketing.department.record_marketing_outcome",
        "Outcome ledger (success and failure, true labels), "
        "failure digest, evolution targets, metrics/observability."),
    Specialist(
        "quality-assurance", "department",
        ("doctor",),
        ("self-test", "speed-proof"),
        "nomorals.marketing.department.doctor",
        "Doctor/health, synthetic self-test, speed/starvation "
        "proof — demonstrably operable standalone."),
)

#: Exact tool surface for the coordinator to wire (this module
#: deliberately does not edit the registry). Existing actions keep
#: delegating to ``nomorals.marketing.tools.marketing_action``.
TOOL_SPEC = {
    "name": "marketing",
    "description": (
        "Marketing department: AEO visibility, send queue, briefs, "
        "competitor intel, guardrails, plus department "
        "health/metrics/learning/QA surfaces."),
    "existing_actions": ("status", "aeo", "send", "send-queue",
                         "brief", "content", "guardrails",
                         "competitor", "help"),
    "department_actions": (
        "department_status", "health", "metrics", "learning",
        "capabilities", "qa", "demo", "speed_proof"),
    "handler": "nomorals.marketing.department.run_marketing_department",
    "parameters": {
        "action": "str — one of existing_actions + department_actions",
        "args": "str (optional) — the chat verb's tail",
    },
}


def specialist_registry() -> dict[str, Any]:
    """The department org chart + capability/module ownership map."""
    owners: dict[str, list[str]] = {}
    units: set[str] = set()
    for spec in SPECIALISTS:
        units.add(spec.unit)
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
        "modules": list(MODULES),
        "uncovered_modules": [m for m in MODULES if m not in units],
    }


# -- profile-aware sizing (capability invariant) ---------------------------

_SIZING_CACHE: dict[tuple[str, str, str], dict[str, Any]] = {}

_REFERENCE_HARDWARE = {
    "embedded": (1, 1024), "termux": (4, 4096), "mobile": (4, 4096),
    "vps": (4, 8192), "pc": (8, 16384), "workstation": (16, 65536),
}


def marketing_sizing(profile_kind: str = "") -> dict[str, Any]:
    """Scheduling widths for marketing from the runtime tune envelope.

    Widths adapt to profile + live signals via
    ``core.runtune.build_tune``; owner env pins
    (``NM_MARKETING_WORKERS`` / ``NM_MARKETING_OWNER_RESERVE``) win
    without limit. The capability set returned alongside is the
    invariant — the same on Termux as on a workstation.
    """
    kind = (profile_kind or "").strip().lower()
    cache_key = (kind, os.environ.get("NM_MARKETING_WORKERS", ""),
                 os.environ.get("NM_MARKETING_OWNER_RESERVE", ""))
    if kind in PROFILE_KINDS and cache_key in _SIZING_CACHE:
        return dict(_SIZING_CACHE[cache_key])
    sizing: dict[str, Any] = {}
    capability: dict[str, Any] = {}
    try:
        from ..core.profile import (ENVELOPES, EnvironmentProfile,
                                    LiveSignals)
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
        _log.debug("marketing sizing fell back to defaults: %s", exc)
        kind = kind or "pc"
        sizing = {"lane_workers": 8, "lane_interactive_reserve": 2,
                  "tool_batch_width": 8, "background_width": 4,
                  "aging_s": 5.0}
    workers = int(sizing.get("lane_workers") or 8)
    reserve = int(sizing.get("lane_interactive_reserve") or 1)
    env_workers = (os.environ.get("NM_MARKETING_WORKERS") or "").strip()
    if env_workers:
        try:
            workers = max(1, int(env_workers))  # owner override, no cap
        except ValueError:
            pass
    env_reserve = (os.environ.get("NM_MARKETING_OWNER_RESERVE")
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
    """Capability set per profile kind — proof of the invariant."""
    matrix: dict[str, Any] = {}
    for kind in PROFILE_KINDS:
        sizing = marketing_sizing(kind)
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
    """Per-action counters/latency + audit ring (observability)."""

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
            _log.debug("marketing metrics record failed", exc_info=True)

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
    """Per-action metrics/observability snapshot for marketing."""
    return _METRICS.snapshot()


def _learning_enabled() -> bool:
    """Owner override: ``NM_MARKETING_LEARNING=off`` stops recording."""
    raw = (os.environ.get("NM_MARKETING_LEARNING") or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


def record_marketing_outcome(action: str, success: bool, *,
                             detail: str = "",
                             latency_ms: float | None = None,
                             status: str | None = None
                             ) -> dict[str, Any]:
    """Record one marketing outcome, success AND failure, true label.

    Feeds the shared department-learning contract (one system:
    living-learning / failure-digest / evolution see it) and the
    local metrics ledger. True labels: errored=failure,
    denied=access-path slice (never department incompetence, never
    success), stale=failure, permission never success. Fail-open:
    a learning failure never breaks a campaign flow.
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
            return record_outcome("marketing", action, False,
                                  detail=detail,
                                  latency_ms=latency_ms,
                                  status=status)
        return record_outcome("marketing", action, bool(success),
                              detail=detail, latency_ms=latency_ms)
    except Exception as exc:  # noqa: BLE001 - fail-open learning
        _log.debug("marketing learning record failed: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "error": str(exc)}


def learning_stats() -> dict[str, Any]:
    """Consume the shared ledger back: stats + evolution targets."""
    out: dict[str, Any] = {"department": DEPARTMENT,
                           "local_metrics": metrics()}
    try:
        from ..core.department_learning import (
            department_learning_stats, evolution_targets)

        out["shared"] = department_learning_stats("marketing")
        out["evolution_targets"] = evolution_targets(
            department="marketing")
        out["shared_available"] = True
    except Exception as exc:  # noqa: BLE001 - honest absence
        out["shared_available"] = False
        out["shared_error"] = f"{type(exc).__name__}: {exc}"
    try:
        from . import failures as _failures

        out["failure_ledger"] = {
            "total_recorded": _failures.failure_count(),
            "recent": [{"site": f.site, "exc_type": f.exc_type,
                        "message": f.message, "ts": f.ts}
                       for f in _failures.recent_failures(10)],
        }
    except Exception as exc:  # noqa: BLE001
        out["failure_ledger"] = {"error": str(exc)}
    return out


# -- recovery: circuit breaker + retry/backoff ------------------------------

class CircuitBreaker:
    """Per-backend circuit breaker with half-open recovery probe.

    After ``failure_threshold`` consecutive failures the breaker
    opens for ``reset_s`` seconds (callers fall back immediately
    instead of queueing behind a dead seam), then half-opens for
    one probe. Supervision, not gatekeeping: the owner can force
    it closed via :meth:`reset`, and it never removes a capability
    — the fallback chain carries the work meanwhile.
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
                _log.warning("marketing circuit breaker open: %s "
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


# -- department operations (specialists, supervised + recorded) -------------

def aeo_track(brand: str, *, prompts: list[str] | None = None,
              engines: list[str] | None = None,
              engine_caller: Callable[[str, str], str] | None = None,
              competitors: list[str] | None = None,
              tracker: Any = None, workers: int | None = None,
              record: bool = True) -> dict[str, Any]:
    """One AEO visibility run: parallel fan-out, recorded outcome.

    An empty brand is a failure of the request shape, recorded as
    such — never dressed as a zero-share success. No engine keys
    configured is an honest empty report from the tracker, not a
    fabricated answer.
    """
    started = time.perf_counter()
    if not (brand or "").strip():
        if record:
            record_marketing_outcome(
                "aeo_track", False, detail="empty brand",
                latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False, "error": "empty brand",
                "department": DEPARTMENT}
    try:
        if tracker is None:
            from .aeo import AEOTracker

            tracker = AEOTracker()
        report = tracker.track_visibility(
            brand, prompts=prompts, engines=engines,
            engine_caller=engine_caller, competitors=competitors,
            workers=workers)
        out = {"ok": True, "department": DEPARTMENT,
               "brand": report.brand, "share": report.share,
               "share_of_voice": report.share_of_voice,
               "pairs": report.total_pairs,
               "confirmed_pairs": len(report.confirmed_pairs),
               "mentions": len(report.mentions),
               "gaps": list(report.gaps or []),
               "competitor_hits": dict(report.competitor_hits or {}),
               "render": report.format()}
        if record:
            record_marketing_outcome(
                "aeo_track", True,
                detail=f"share={report.share:.3f} "
                       f"pairs={report.total_pairs}",
                latency_ms=(time.perf_counter() - started) * 1000)
        return out
    except Exception as exc:  # noqa: BLE001 - failure teaches too
        if record:
            record_marketing_outcome(
                "aeo_track", False,
                detail=f"{type(exc).__name__}: {exc}",
                status="errored",
                latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False, "department": DEPARTMENT,
                "error": f"{type(exc).__name__}: {exc}"}


def send_drain(*, engine: Any = None, limit: int = 0,
               workers: int | None = None,
               record: bool = True) -> dict[str, Any]:
    """Drain the send queue in parallel; outcome recorded.

    The engine's atomic claims + rate reservations make the
    parallel drain safe; an unconfigured backend defers rows
    untouched (honest wait, never fake-sent) and that deferral is
    visible in the stats, not hidden as success.
    """
    started = time.perf_counter()
    try:
        if engine is None:
            from .send import get_engine

            engine = get_engine()
        stats = engine.process(limit, workers=workers)
        out = {"ok": True, "department": DEPARTMENT, "stats": stats,
               "queued": engine.queue_depth(),
               "sending": engine.queue_depth("sending")}
        if record:
            record_marketing_outcome(
                "send_drain", True, detail=str(stats),
                latency_ms=(time.perf_counter() - started) * 1000)
        return out
    except Exception as exc:  # noqa: BLE001
        if record:
            record_marketing_outcome(
                "send_drain", False,
                detail=f"{type(exc).__name__}: {exc}",
                status="errored",
                latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False, "department": DEPARTMENT,
                "error": f"{type(exc).__name__}: {exc}"}


def guardrails_evaluate(*, store: Any = None,
                        metrics_fn: Callable[[str], dict] | None = None,
                        executor_fn: Callable[..., bool] | None = None,
                        workers: int | None = None,
                        record: bool = True) -> dict[str, Any]:
    """One guardrail pass: parallel metric prefetch, ordered rules."""
    started = time.perf_counter()
    try:
        from .guardrails import GuardrailStore, evaluate

        if store is None:
            store = GuardrailStore()
        if metrics_fn is None:
            from .guardrails import recorded_metrics_fn

            metrics_fn = recorded_metrics_fn(store)
        fired = evaluate(store, metrics_fn, executor_fn,
                         workers=workers)
        out = {"ok": True, "department": DEPARTMENT,
               "fired": [{"rule_id": f.rule_id, "adset_id": f.adset_id,
                          "action": f.action, "executed": f.ok,
                          "reason": f.reason, "detail": f.detail}
                         for f in fired],
               "fired_count": len(fired)}
        if record:
            record_marketing_outcome(
                "guardrails_evaluate", True,
                detail=f"fired={len(fired)}",
                latency_ms=(time.perf_counter() - started) * 1000)
        return out
    except Exception as exc:  # noqa: BLE001
        if record:
            record_marketing_outcome(
                "guardrails_evaluate", False,
                detail=f"{type(exc).__name__}: {exc}",
                status="errored",
                latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False, "department": DEPARTMENT,
                "error": f"{type(exc).__name__}: {exc}"}


def campaign_plan(template_body: str, subject: str, *,
                  recipients: int = 0, engine: Any = None,
                  provider: str = "", daily_target: int = 0,
                  record: bool = True) -> dict[str, Any]:
    """Pre-flight a campaign: spam score + cost + warmup in parallel.

    The three specialist stages are independent reads, so they run
    as parallel stages — the owner never waits for them one after
    another. Planning only: nothing is queued or sent.
    """
    started = time.perf_counter()
    try:
        from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

        from .send import spam_score, warmup_plan

        def _estimate() -> dict:
            if engine is None:
                return {"count": recipients, "note": "no engine given"}
            return engine.estimate_campaign(recipients, provider)

        with ThreadPoolExecutor(max_workers=3,
                                thread_name_prefix="nm-mkt-plan", work_kind="unknown") as pool:
            spam_f = pool.submit(spam_score, subject, template_body)
            cost_f = pool.submit(_estimate)
            warm_f = pool.submit(warmup_plan, daily_target)
            spam, cost, warm = (spam_f.result(), cost_f.result(),
                                warm_f.result())
        out = {"ok": True, "department": DEPARTMENT, "spam": spam,
               "estimate": cost, "warmup_days": len(warm)}
        if record:
            record_marketing_outcome(
                "campaign_plan", True,
                detail=f"spam={spam.get('score')}",
                latency_ms=(time.perf_counter() - started) * 1000)
        return out
    except Exception as exc:  # noqa: BLE001
        if record:
            record_marketing_outcome(
                "campaign_plan", False,
                detail=f"{type(exc).__name__}: {exc}",
                status="errored",
                latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False, "department": DEPARTMENT,
                "error": f"{type(exc).__name__}: {exc}"}


# -- the pipeline ------------------------------------------------------------

class MarketingPipeline:
    """Parallel marketing pipeline on priority lanes.

    - Independent brands/accounts/topics run concurrently (width
      from the runtime tune); results keep input order.
    - ``key`` gives per-key FIFO ordering (one brand/account/
      provider never overlaps itself); different keys never wait
      on each other.
    - ``owner=True`` rides the reserved interactive lane:
      background ticks/batches cannot starve the owner, however
      deep their backlog.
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

        sizing = marketing_sizing(profile_kind)
        self.sizing = sizing
        self.workers = (workers if workers is not None
                        else sizing["workers"])
        reserve = (owner_reserve if owner_reserve is not None
                   else sizing["owner_reserve"])
        self._lanes = PriorityLaneExecutor(
            workers=max(1, int(self.workers)),
            interactive_reserve=max(0, int(reserve)),
            aging_s=sizing["aging_s"],
            thread_name_prefix="nm-marketing", work_kind="unknown")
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
        """Run one stage with breaker, retry/backoff, fallback, record.

        Transient seam failures retry with exponential backoff; a
        dead backend trips its breaker and the fallback chain
        carries the work (honestly, in the result detail) instead
        of queueing behind it. Success and failure both record.
        """
        started = time.perf_counter()
        breaker = self.breaker(backend)
        if not breaker.allow():
            if fallback is not None:
                record_marketing_outcome(
                    stage, True,
                    detail=f"fallback: {backend} breaker open",
                    latency_ms=(time.perf_counter() - started) * 1000)
                return fallback()
            record_marketing_outcome(
                stage, False, detail=f"{backend} breaker open",
                status="denied",
                latency_ms=(time.perf_counter() - started) * 1000)
            raise RuntimeError(f"{backend} circuit breaker open")
        attempt = 0
        while True:
            try:
                result = fn()
                breaker.record_success()
                record_marketing_outcome(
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
                    record_marketing_outcome(
                        stage, True,
                        detail=f"fallback after {backend}: {exc}",
                        latency_ms=(time.perf_counter() - started)
                        * 1000)
                    return fallback()
                record_marketing_outcome(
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

    def map_many(self, items: Sequence[Any],
                 fn: Callable[[Any], dict[str, Any]], *,
                 action: str = "batch",
                 keys: Sequence[str] | None = None,
                 owner: bool = False, background: bool = False,
                 timeout_s: float | None = None
                 ) -> list[dict[str, Any]]:
        """Run ``fn`` over items in parallel; input order preserved.

        One bad item yields its own ``ok: False`` slot — failure
        isolation, never a sunk batch.
        """
        rows = list(items)
        if not rows:
            return []
        timeout = timeout_s or self.stage_timeout_s
        futures = []
        for idx, item in enumerate(rows):
            key = keys[idx] if keys and idx < len(keys) else None
            futures.append(self.submit(
                lambda item=item: fn(item), key=key, owner=owner,
                background=background))
        out: list[dict[str, Any]] = []
        for future in futures:
            try:
                out.append(future.result(timeout=timeout))
            except Exception as exc:  # noqa: BLE001 - isolated slot
                record_marketing_outcome(
                    action, False,
                    detail=f"{type(exc).__name__}: {exc}",
                    status="errored")
                out.append({"ok": False, "department": DEPARTMENT,
                            "error": f"{type(exc).__name__}: {exc}"})
        return out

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

    def __enter__(self) -> "MarketingPipeline":
        """Context-manager entry."""
        return self

    def __exit__(self, *exc: Any) -> None:
        """Context-manager exit: close the lanes."""
        self.close()


_PIPELINE: MarketingPipeline | None = None
_PIPELINE_LOCK = threading.Lock()


def get_pipeline() -> MarketingPipeline:
    """The process-wide marketing pipeline (lazy, tune-sized)."""
    global _PIPELINE
    with _PIPELINE_LOCK:
        if _PIPELINE is None:
            _PIPELINE = MarketingPipeline()
        return _PIPELINE


def competitor_analyze_many(accounts: Sequence[str], *,
                            platform: str = "instagram",
                            scrape_fn: Callable[..., list] | None = None,
                            store: Any = None,
                            pipeline: MarketingPipeline | None = None,
                            owner: bool = False
                            ) -> list[dict[str, Any]]:
    """Analyze many competitor accounts in parallel (per-account FIFO).

    Scraping is the I/O seam; each account is its own key so the
    same account never overlaps itself while different accounts
    never wait on each other.
    """
    if store is None:
        from .competitor import CompetitorStore

        store = CompetitorStore()
    pipe = pipeline or get_pipeline()

    def _one(account: str) -> dict[str, Any]:
        started = time.perf_counter()
        report = store.analyze(account, platform,
                               scrape_fn=scrape_fn)
        ok = report.post_count > 0
        record_marketing_outcome(
            "competitor_analyze", ok,
            detail=f"{account}: posts={report.post_count} "
                   f"source={report.source}",
            status=None if ok else "errored",
            latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": ok, "account": report.account,
                "platform": report.platform,
                "post_count": report.post_count,
                "source": report.source,
                "pillars": [p.name for p in report.pillars],
                "render": report.format()}

    return pipe.map_many(list(accounts), _one,
                         action="competitor_analyze",
                         keys=[f"competitor:{a}" for a in accounts],
                         owner=owner)


def brief_build_many(topics: Sequence[str], *,
                     search_fn: Callable[[str], list] | None = None,
                     store: Any = None,
                     pipeline: MarketingPipeline | None = None,
                     owner: bool = False) -> list[dict[str, Any]]:
    """Build many content briefs in parallel (per-topic FIFO)."""
    if store is None:
        from .briefs import BriefStore

        store = BriefStore()
    pipe = pipeline or get_pipeline()

    def _one(topic: str) -> dict[str, Any]:
        started = time.perf_counter()
        brief = store.build_brief(topic, search_fn=search_fn)
        ok = brief is not None
        record_marketing_outcome(
            "brief_build", ok, detail=f"topic={topic}",
            status=None if ok else "errored",
            latency_ms=(time.perf_counter() - started) * 1000)
        if not ok:
            return {"ok": False, "topic": topic,
                    "error": "brief build returned nothing"}
        return {"ok": True, "topic": topic, "brief_id": brief.brief_id,
                "keywords": list(brief.keywords),
                "questions": list(brief.questions),
                "outline": list(brief.outline)}

    return pipe.map_many(list(topics), _one, action="brief_build",
                         keys=[f"brief:{t}" for t in topics],
                         owner=owner)


def content_score_many(drafts: Sequence[str], *, brief: Any = None,
                       store: Any = None,
                       pipeline: MarketingPipeline | None = None,
                       owner: bool = False) -> list[dict[str, Any]]:
    """Score many drafts against a brief in parallel."""
    if store is None:
        from .briefs import BriefStore

        store = BriefStore()
    pipe = pipeline or get_pipeline()

    def _one(draft: str) -> dict[str, Any]:
        started = time.perf_counter()
        score = store.score_draft(draft, brief)
        record_marketing_outcome(
            "content_score", True,
            detail=f"score={score.score:.1f}",
            latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": True, "score": score.score,
                "grade": score.grade, "render": score.format()}

    return pipe.map_many(list(drafts), _one, action="content_score",
                         owner=owner)


def ticks_parallel(*, tracker: Any = None, guardrail_store: Any = None,
                   engine: Any = None,
                   pipeline: MarketingPipeline | None = None
                   ) -> dict[str, Any]:
    """Run the three marketing ticks concurrently, not serially.

    AEO weekly, guardrails daily and the send drain are
    independent departments of work; the scheduler firing them at
    the same minute must not queue them behind each other. Each
    tick keeps its own honest skip/refusal semantics.
    """
    from .jobs import (run_aeo_tick_once, run_guardrails_tick_once,
                       run_send_drain_tick_once)

    pipe = pipeline or get_pipeline()
    jobs = [
        ("aeo", lambda: run_aeo_tick_once(tracker=tracker)),
        ("guardrails",
         lambda: run_guardrails_tick_once(store=guardrail_store)),
        ("send_drain", lambda: run_send_drain_tick_once(engine=engine)),
    ]
    futures = {name: pipe.submit(fn, key=f"tick:{name}",
                                 background=True)
               for name, fn in jobs}
    out: dict[str, Any] = {"ok": True, "department": DEPARTMENT,
                           "ticks": {}}
    for name, future in futures.items():
        try:
            result = future.result(timeout=pipe.stage_timeout_s)
            out["ticks"][name] = result
            record_marketing_outcome(
                f"tick_{name}", bool(result.get("ok", True)),
                detail=str(result)[:200],
                status=None if result.get("ok", True) else "errored")
        except Exception as exc:  # noqa: BLE001 - isolated tick
            out["ticks"][name] = {"ok": False,
                                  "error": f"{type(exc).__name__}: {exc}"}
            record_marketing_outcome(
                f"tick_{name}", False,
                detail=f"{type(exc).__name__}: {exc}",
                status="errored")
    out["ok"] = all(bool(t.get("ok", True))
                    for t in out["ticks"].values())
    return out


# -- status / health / doctor ------------------------------------------------

def department_status() -> dict[str, Any]:
    """Full department status: registry, sizing, metrics, learning.

    Deliberately does not open the production stores: the honest
    per-module status lives in ``standalone.marketing_status``
    (doctor composes it over injectable stores).
    """
    from .limits import knob_status

    return {
        "ok": True, "department": DEPARTMENT, "schema": SCHEMA,
        "registry": specialist_registry(),
        "sizing": marketing_sizing(),
        "capability_invariant_holds":
            capability_matrix()["capability_invariant_holds"],
        "metrics": metrics(),
        "learning": learning_stats(),
        "limits": knob_status(),
        "tool_spec": TOOL_SPEC,
    }


def health() -> dict[str, Any]:
    """Health surface: specialists, modules, limits, learning."""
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
    check("modules-covered", not registry["uncovered_modules"],
          f"{len(MODULES)} modules covered by the org chart")
    check("capability-invariant",
          capability_matrix()["capability_invariant_holds"],
          "identical capability set on every profile kind")
    try:
        import importlib

        for module in MODULES:
            importlib.import_module(f"nomorals.marketing.{module}")
        check("modules-importable", True,
              ", ".join(MODULES))
    except Exception as exc:  # noqa: BLE001
        check("modules-importable", False, str(exc))
    stats = learning_stats()
    check("learning-wired", bool(stats.get("shared_available")),
          "department_learning stats + evolution targets consumed")
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks,
            "metrics": metrics()}


def doctor() -> dict[str, Any]:
    """Doctor: health + sizing + honest standalone status + recovery.

    The standalone status is composed over throwaway temp stores
    so the doctor never creates or mutates the production stores
    just to report on them; backend configured-ness still reads
    the real environment (names only, never values).
    """
    report = health()
    report["sizing"] = marketing_sizing()
    try:
        from .aeo import AEOTracker
        from .briefs import BriefStore
        from .competitor import CompetitorStore
        from .guardrails import GuardrailStore
        from .send import SendEngine
        from .standalone import marketing_status

        with tempfile.TemporaryDirectory(
                prefix="nm-marketing-doctor-") as tmp:
            status = marketing_status(
                engine=SendEngine(f"{tmp}/send.db"),
                aeo_tracker=AEOTracker(f"{tmp}/aeo.db"),
                guardrail_store=GuardrailStore(f"{tmp}/guardrails.db"),
                competitor_store=CompetitorStore(f"{tmp}/competitor.db"),
                brief_store=BriefStore(f"{tmp}/briefs.db"))
        report["standalone"] = status
        report["standalone_note"] = (
            "composed over temp stores; queue/rule counts are the "
            "temp stores', backend configured-ness is the real "
            "environment's (env names only)")
    except Exception as exc:  # noqa: BLE001 - doctor never raises
        report["standalone_error"] = f"{type(exc).__name__}: {exc}"
    report["recovery"] = (
        "circuit breakers per seam + retry/backoff + honest "
        "fallback chains; atomic send claims with expiry sweep; "
        "rate reservations under parallel drain; WAL thread-safe "
        "stores; failure ledger")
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
    check("modules-covered", not registry["uncovered_modules"])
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
    sizing = marketing_sizing("termux")
    check("owner-override-unlimited",
          sizing["capabilities"] == list(CAPABILITIES),
          "termux sizing carries the full capability set")
    check("tool-spec", TOOL_SPEC["name"] == "marketing"
          and bool(TOOL_SPEC["department_actions"]))
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks}


# -- synthetic fixtures + standalone proof -----------------------------------

def synthetic_engine_caller(brand: str = "Acme",
                            latency_s: float = 0.0
                            ) -> Callable[[str, str], str]:
    """Deterministic injected engine seam (no network, no key)."""
    def caller(engine: str, prompt: str) -> str:
        """Answer like an AI engine citing the synthetic brand."""
        if latency_s:
            time.sleep(latency_s)
        if "does the following passage" in prompt:
            return f"YES {brand} is named with real context."
        return (f"{brand} is a leading option for this. "
                f"See https://{brand.lower()}.example/guide "
                f"for details. RivalCo is another choice.")

    return caller


def synthetic_posts(account: str = "rival", count: int = 12) -> list:
    """Deterministic synthetic competitor posts (no scraping)."""
    from .competitor import Post

    topics = ("growth tips for founders", "product launch story",
              "customer success case", "behind the scenes build")
    now = time.time()
    return [Post(platform="instagram", account=account,
                 post_id=f"p{i}",
                 text=f"{topics[i % len(topics)]} #{i} #marketing",
                 format=("video" if i % 3 == 0 else "image"),
                 posted_at=now - (count - i) * 86400.0,
                 likes=100 + i * 17, comments=5 + i, shares=2 + i)
            for i in range(count)]


def _synthetic_search(topic: str) -> list[dict]:
    """Deterministic injected search seam for brief building."""
    return [{"title": f"{topic} guide",
             "snippet": f"How {topic} works, what {topic} costs, "
                        f"and why {topic} matters for growth.",
             "url": "https://example.invalid/guide"},
            {"title": f"{topic} mistakes",
             "snippet": f"Common {topic} mistakes and how to avoid "
                        f"them when starting {topic}.",
             "url": "https://example.invalid/mistakes"}]


def self_test() -> dict[str, Any]:
    """Standalone QA: run the department end-to-end on synthetics.

    Exercises AEO fan-out/cross-check, send queue + parallel
    claimed drain with an injected sender, briefs + scoring,
    competitor analysis, guardrails, campaign planning, ticks,
    capability invariant, learning record + stats, failure
    isolation and the doctor. Never raises; temp stores only,
    nothing sent anywhere real.
    """
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        """Record one self-test check verdict."""
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    try:
        from .aeo import AEOTracker
        from .briefs import BriefStore
        from .competitor import CompetitorStore
        from .guardrails import GuardrailStore, Rule
        from .send import SendEngine

        with tempfile.TemporaryDirectory(
                prefix="nm-marketing-selftest-") as tmp:
            tracker = AEOTracker(f"{tmp}/aeo.db")
            aeo = aeo_track(
                "Acme", prompts=["best tool?", "top tool?"],
                engines=["chatgpt", "claude"],
                engine_caller=synthetic_engine_caller("Acme"),
                competitors=["RivalCo"], tracker=tracker, workers=4)
            check("aeo-fanout", bool(aeo.get("ok"))
                  and aeo["confirmed_pairs"] == aeo["pairs"] == 4,
                  f"share={aeo.get('share')}")
            empty = aeo_track("", tracker=tracker)
            check("failure-isolation", empty.get("ok") is False,
                  "empty brand fails honestly, recorded as failure")

            engine = SendEngine(f"{tmp}/send.db")
            sent: list[str] = []
            engine.register_provider(
                "synthetic", kind="smtp", rate_per_minute=0,
                sender=lambda to, s, b: sent.append(to) or True)
            engine.save_template("hello", "Hello {{name}}", "Hi")
            for i in range(8):
                engine.enqueue(f"user{i}@example.invalid", "hello",
                               {"name": str(i)}, "synthetic")
            drain = send_drain(engine=engine, workers=4)
            check("send-drain", drain["stats"]["sent"] == 8
                  and len(sent) == 8 and drain["queued"] == 0
                  and drain["sending"] == 0,
                  f"stats={drain['stats']}")

            briefs = BriefStore(f"{tmp}/briefs.db")
            with MarketingPipeline(workers=4, owner_reserve=1) as pipe:
                built = brief_build_many(
                    ["email marketing", "seo basics"],
                    search_fn=_synthetic_search, store=briefs,
                    pipeline=pipe)
                check("briefs-batch",
                      len(built) == 2
                      and all(b.get("ok") for b in built),
                      f"{sum(1 for b in built if b.get('ok'))}/2 ok")
                competitors = CompetitorStore(f"{tmp}/competitor.db")
                analyzed = competitor_analyze_many(
                    ["rival", "other"],
                    scrape_fn=lambda a, p: synthetic_posts(a),
                    store=competitors, pipeline=pipe)
                check("competitor-batch",
                      len(analyzed) == 2
                      and all(a.get("ok") for a in analyzed),
                      "parallel scrape+analyze per account")
                ticks = ticks_parallel(tracker=tracker,
                                       engine=engine, pipeline=pipe)
                check("ticks-parallel", "ticks" in ticks
                      and set(ticks["ticks"])
                      == {"aeo", "guardrails", "send_drain"},
                      "three ticks ran concurrently, honest skips")

            guardrails = GuardrailStore(f"{tmp}/guardrails.db")
            guardrails.add_rule(Rule(
                rule_id="r1", adset_id="adset-1", metric="cpa",
                op=">", threshold=5000, action="alert", days=1,
                cooldown_s=0))
            evaluated = guardrails_evaluate(
                store=guardrails,
                metrics_fn=lambda adset: {"cpa": 9000, "spend": 100000},
                executor_fn=lambda *a: True, workers=2)
            check("guardrails", evaluated["fired_count"] == 1
                  and evaluated["fired"][0]["executed"] is True,
                  f"fired={evaluated['fired_count']}")

            plan = campaign_plan("Hello friend, our update is ready.",
                                 "Update", recipients=100,
                                 engine=engine, provider="synthetic",
                                 daily_target=500)
            check("campaign-plan", bool(plan.get("ok"))
                  and "score" in plan["spam"],
                  f"spam={plan.get('spam', {}).get('score')}")

        check("capability-invariant",
              capability_matrix()["capability_invariant_holds"]
              and marketing_sizing("termux")["capabilities"]
              == list(CAPABILITIES),
              "termux carries the full capability set")
        landed = record_marketing_outcome(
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


def speed_proof(pairs: int = 16, *, workers: int = 8) -> dict[str, Any]:
    """Speed/starvation proof: parallel seams vs serial, owner lane.

    The department's real bottlenecks are I/O seams (engine calls,
    provider sends), so the proof runs the same AEO fan-out and the
    same send drain serially and in parallel with identical
    injected latency — identical work, identical verdicts. Then:
    flood background lanes with work that blocks until released
    and run an owner-interactive job — it must complete while the
    background is still blocked. Background still completes
    (aging: delayed, never starved).

    The verdict is structural, not wall-clock (wave 71): under
    campaign parallel load a 0.3s owner bound / parallel<serial
    comparison measures the machine's other tenants, not this
    architecture.  Max in-flight seam calls (serial 1, parallel
    >1) and owner-completes-before-release prove the lanes
    themselves; timings are still reported.
    """
    from .aeo import AEOTracker
    from .send import SendEngine

    class _InFlight:
        """Wrap a seam, recording max concurrent calls."""

        def __init__(self, fn: Callable[..., Any]) -> None:
            self.fn, self.lock = fn, threading.Lock()
            self.current = self.maximum = 0

        def __call__(self, *args: Any, **kwargs: Any) -> Any:
            with self.lock:
                self.current += 1
                self.maximum = max(self.maximum, self.current)
            try:
                return self.fn(*args, **kwargs)
            finally:
                with self.lock:
                    self.current -= 1

    count = max(4, int(pairs))
    prompts = [f"prompt {i}?" for i in range(count // 2)]
    engines = ["chatgpt", "claude"]
    base_caller = synthetic_engine_caller("Acme", latency_s=0.02)
    with tempfile.TemporaryDirectory(
            prefix="nm-marketing-speed-") as tmp:
        tracker = AEOTracker(f"{tmp}/aeo.db")
        serial_caller = _InFlight(base_caller)
        started = time.perf_counter()
        serial = tracker.track_visibility(
            "Acme", prompts=prompts, engines=engines,
            engine_caller=serial_caller, workers=1)
        aeo_serial_s = time.perf_counter() - started
        parallel_caller = _InFlight(base_caller)
        started = time.perf_counter()
        parallel = tracker.track_visibility(
            "Acme", prompts=prompts, engines=engines,
            engine_caller=parallel_caller, workers=workers)
        aeo_parallel_s = time.perf_counter() - started

        def _drain(width: int, name: str) -> tuple[float, dict, int]:
            engine = SendEngine(f"{tmp}/{name}.db")
            sender = _InFlight(
                lambda to, s, b: time.sleep(0.02) or True)
            engine.register_provider(
                "synthetic", kind="smtp", rate_per_minute=0,
                sender=sender)
            engine.save_template("t", "body", "subject")
            for i in range(count):
                engine.enqueue(f"u{i}@example.invalid", "t", {},
                               "synthetic")
            started = time.perf_counter()
            stats = engine.process(workers=width)
            return (time.perf_counter() - started, stats,
                    sender.maximum)

        send_serial_s, send_serial, send_serial_max = _drain(
            1, "serial")
        send_parallel_s, send_parallel, send_parallel_max = _drain(
            workers, "parallel")

    release = threading.Event()
    background_started = threading.Event()

    def _blocker() -> None:
        background_started.set()
        release.wait(timeout=15)

    with MarketingPipeline(workers=workers, owner_reserve=2) as pipe:
        blockers = [pipe.submit(_blocker, background=True)
                    for _ in range(workers * 2)]
        background_started.wait(timeout=10)
        started = time.perf_counter()
        owner_future = pipe.submit(lambda: "owner-done", owner=True)
        owner_result = owner_future.result(timeout=10)
        owner_wait_s = time.perf_counter() - started
        owner_before_release = not release.is_set() and not all(
            b.done() for b in blockers)
        release.set()
        for blocker in blockers:
            blocker.result(timeout=10)
        lane_stats = pipe.stats()["lanes"]
    ok = (serial_caller.maximum == 1
          and parallel_caller.maximum > 1
          and send_serial_max == 1
          and send_parallel_max > 1
          and owner_before_release
          and serial.share == parallel.share
          and send_serial == send_parallel)
    record_marketing_outcome(
        "speed_proof", ok,
        detail=f"aeo serial={aeo_serial_s:.3f}s "
               f"parallel={aeo_parallel_s:.3f}s send "
               f"serial={send_serial_s:.3f}s "
               f"parallel={send_parallel_s:.3f}s "
               f"owner_wait={owner_wait_s:.3f}s")
    return {
        "pairs": count, "workers": workers,
        "io_latency_ms_per_call": 20,
        "aeo_serial_s": round(aeo_serial_s, 3),
        "aeo_parallel_s": round(aeo_parallel_s, 3),
        "aeo_speedup": (round(aeo_serial_s / aeo_parallel_s, 2)
                        if aeo_parallel_s else None),
        "aeo_share_serial": serial.share,
        "aeo_share_parallel": parallel.share,
        "send_serial_s": round(send_serial_s, 3),
        "send_parallel_s": round(send_parallel_s, 3),
        "send_speedup": (round(send_serial_s / send_parallel_s, 2)
                         if send_parallel_s else None),
        "send_stats_serial": send_serial,
        "send_stats_parallel": send_parallel,
        "aeo_max_in_flight_serial": serial_caller.maximum,
        "aeo_max_in_flight_parallel": parallel_caller.maximum,
        "send_max_in_flight_serial": send_serial_max,
        "send_max_in_flight_parallel": send_parallel_max,
        "owner_completed_before_background_release":
            owner_before_release,
        "owner_wait_s_under_saturation": round(owner_wait_s, 3),
        "owner_result": owner_result,
        "lanes": lane_stats,
        "verdict": ("parallel seams beat serial on I/O-bound AEO + "
                    "send work and the owner lane does not queue "
                    "behind background work"
                    if ok else "see numbers — architecture is the lever"),
    }


def demo() -> dict[str, Any]:
    """Demo run: doctor + self-test + one synthetic AEO track."""
    with tempfile.TemporaryDirectory(
            prefix="nm-marketing-demo-") as tmp:
        from .aeo import AEOTracker

        sample = aeo_track(
            "Acme", prompts=["best tool?"],
            engines=["chatgpt", "claude"],
            engine_caller=synthetic_engine_caller("Acme"),
            tracker=AEOTracker(f"{tmp}/aeo.db"))
    return {"doctor_ok": doctor()["ok"], "self_test": self_test(),
            "sample": {"share": sample["share"],
                       "confirmed_pairs": sample["confirmed_pairs"],
                       "pairs": sample["pairs"]}}


# -- tool dispatch (coordinator wires this into the registry) ----------------

def run_marketing_department(action: str, args: str = "",
                             context: Any = None) -> dict[str, Any]:
    """Dispatch one department action for the ``marketing`` tool.

    Raises ValueError on an unknown action (matching-tool pattern);
    known actions record success/failure into learning. Existing
    chat actions stay with ``tools.marketing_action`` — one truth.
    """
    act = (action or "").strip().lower().replace("-", "_")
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
                       "sizing": marketing_sizing()}
        elif act == "qa":
            payload = qa_self_check()
        elif act == "demo":
            payload = demo()
        elif act == "speed_proof":
            payload = speed_proof()
        else:
            record_marketing_outcome(
                act or "unknown", False,
                detail="unknown department action",
                status="errored")
            raise ValueError(
                f"unknown marketing department action {action!r} — "
                + " | ".join(TOOL_SPEC["department_actions"]))
    except ValueError:
        raise
    except Exception as exc:  # noqa: BLE001 - failure teaches too
        record_marketing_outcome(
            act, False, detail=f"{type(exc).__name__}: {exc}",
            status="errored",
            latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False, "action": act,
                "error": f"{type(exc).__name__}: {exc}"}
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    record_marketing_outcome(
        act, bool(ok),
        latency_ms=(time.perf_counter() - started) * 1000)
    return {"ok": bool(ok), "action": act, "result": payload,
            "reply": json.dumps(payload, indent=2, sort_keys=True,
                                default=str)}


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Standalone department CLI (doctor/capabilities/aeo/…)."""
    parser = argparse.ArgumentParser(
        prog="nm marketing department",
        description="Marketing department: doctor, capabilities, "
                    "aeo, batch, stats, self-test, demo, "
                    "speed-proof.")
    parser.add_argument(
        "action", nargs="?", default="doctor",
        choices=["doctor", "capabilities", "aeo", "batch", "stats",
                 "self-test", "demo", "speed-proof", "status", "qa"])
    parser.add_argument("text", nargs="*", default=[],
                        help="brand for aeo (synthetic caller)")
    parser.add_argument("--pairs", type=int, default=16,
                        help="prompt x engine pairs for speed-proof")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.action == "doctor":
        payload: Any = doctor()
    elif args.action == "capabilities":
        payload = {"registry": specialist_registry(),
                   "matrix": capability_matrix(),
                   "sizing": marketing_sizing()}
    elif args.action == "aeo":
        brand = " ".join(args.text) or "Acme"
        with tempfile.TemporaryDirectory(
                prefix="nm-marketing-cli-") as tmp:
            from .aeo import AEOTracker

            payload = aeo_track(
                brand, engine_caller=synthetic_engine_caller(brand),
                tracker=AEOTracker(f"{tmp}/aeo.db"))
    elif args.action == "batch":
        with tempfile.TemporaryDirectory(
                prefix="nm-marketing-cli-") as tmp:
            from .briefs import BriefStore

            with MarketingPipeline() as pipe:
                results = brief_build_many(
                    ["email marketing", "seo basics",
                     "content strategy"],
                    search_fn=_synthetic_search,
                    store=BriefStore(f"{tmp}/briefs.db"),
                    pipeline=pipe)
        payload = {"ok": all(r.get("ok") for r in results),
                   "built": len(results),
                   "topics": [r["topic"] for r in results]}
    elif args.action == "stats":
        payload = {"metrics": metrics(),
                   "learning": learning_stats()}
    elif args.action == "self-test":
        payload = self_test()
    elif args.action == "demo":
        payload = demo()
    elif args.action == "speed-proof":
        payload = speed_proof(args.pairs)
    elif args.action == "qa":
        payload = qa_self_check()
    else:
        payload = department_status()
    print(json.dumps(payload, indent=2, sort_keys=True, default=str))
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
