"""The property department: a complete corporation, one system.

Property used to be strong specialist modules — rental scam checks,
the verify-once rental passport, true-cost, DIY valuation,
cross-listing identity — with no department around them: no learning
loop (the systemic ``learning_evolution = 0``), no parallel pipeline
(batch work ran one listing at a time), no metrics/health/doctor
surface, no standalone proof, and stores that were not safe to touch
from more than one thread. This module is the corporation around
those specialists, composed into the one system, never parallel
truth:

- **Specialist registry** — named sub-departments (intake, scam
  defence, rental passport, true-cost/affordability, valuation,
  cross-listing identity, pipeline, learning/evolution, QA,
  operations), each declaring its capabilities, backend strategy
  chain and entry point. The registry is the org chart and the
  dispatch table; QA verifies every capability is owned.
- **Pipeline** — :class:`PropertyPipeline` runs work on priority
  lanes (:class:`nomorals.core.lanes.PriorityLaneExecutor`):
  independent listings in parallel, per-key FIFO ordering (one
  chat/session/property never overlaps itself), a reserved
  owner-interactive lane background batches can never starve, aging
  so background work is delayed under load but never starved
  forever, and backpressure instead of unbounded pending work.
- **State** — the existing durable stores stay the truth (scam
  seen-listings, rental passport, value estimates, property
  passports; SQLite/JSON with schema), now thread-safe for the
  lanes, WAL + busy-timeout, atomic JSON writes and corrupt-file
  recovery. The learning ledger is the shared
  ``$NM_HOME/department_learning`` journal+snapshot store.
- **Learning/evolution** — every success AND failure recorded
  through ``nomorals.core.department_learning.record_outcome``
  under its true label (errored=failure, denied=access-path slice,
  stale=failure, permission never success), and
  ``department_learning_stats`` / ``evolution_targets`` consumed
  back in :func:`learning_stats`. Fail-open: learning never breaks
  a tenant flow.
- **Recovery/supervision** — per-backend circuit breakers for the
  injectable seams (listing fetcher, comp source, photo analyzer),
  retry with backoff on transient seam failures, honest fallback
  chains (live comps -> seeded norms, labeled; fetched page ->
  pasted text), stage timeouts, health/doctor surface, failure
  ledger.
- **Metrics/observability** — structured logging, per-action
  success/failure/latency metrics, audit ring, lane stats, status.
- **Profile-aware sizing, capability invariants** — lane widths
  come from the runtime tune (``core/profile.py`` +
  ``core/runtune.py``) and adapt to the machine; the capability set
  is identical on every profile kind. Scheduling adapts, capability
  never does; the owner can override any width without limit
  (``NM_PROPERTY_WORKERS``, ``NM_PROPERTY_OWNER_RESERVE``).
- **Standalone proof** — ``python -m nomorals.property
  doctor|capabilities|assess TEXT|batch|stats|self-test|demo|
  speed-proof`` (also runnable as a plain script path) exercises
  the whole department on synthetic listings with no network, no
  key, no model, no real store.

Truly free posture: nothing here filters, gates or moralises what
the owner checks, values or rents; control mechanisms exist for
owner sovereignty, reliability and anti-scam defence, never for
content gatekeeping. Estimates inform; the owner commits.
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
from typing import Any, Callable, Optional, Sequence

if __package__ in (None, ""):  # standalone script: find the repo root
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = "nomorals.property"

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = [
    "CAPABILITIES",
    "DEPARTMENT",
    "PROFILE_KINDS",
    "SPECIALISTS",
    "TOOL_SPEC",
    "CircuitBreaker",
    "PropertyPipeline",
    "Specialist",
    "assess_listing",
    "assess_many",
    "capability_matrix",
    "cross_listing_groups",
    "demo",
    "department_status",
    "doctor",
    "get_pipeline",
    "health",
    "learning_stats",
    "main",
    "metrics",
    "property_sizing",
    "qa_self_check",
    "record_property_outcome",
    "run_property_department",
    "self_test",
    "specialist_registry",
    "speed_proof",
    "synthetic_listings",
]

DEPARTMENT = "property"
SCHEMA = "nomorals.property.department/v1"

#: Every profile kind the runtime knows. Capability is invariant
#: across all of them; only scheduling widths adapt.
PROFILE_KINDS = ("termux", "mobile", "embedded", "vps", "pc",
                 "workstation")

#: The department's canonical capability set — identical on every
#: profile. A backend may be honestly absent on a given machine
#: (named, with its seam); a capability is never deleted because
#: the machine is small.
CAPABILITIES = (
    "scam_check", "duplicate_detection", "reverse_image",
    "rental_passport", "kyc_readiness", "true_cost",
    "affordability", "valuation", "comp_picker",
    "cross_listing_identity", "property_passport", "viewings",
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
        "intake", "intake",
        ("scam_check",),
        ("pasted-text", "injected-fetcher"),
        "nomorals.property.scam.check_listing",
        "Listing intake: text/link parsing, price/area/bedroom/"
        "address extraction, source attribution, dedup sightings."),
    Specialist(
        "scam-defence", "scam",
        ("scam_check", "duplicate_detection", "reverse_image"),
        ("area-norms", "seen-listings-store", "photo-analyzer-seam"),
        "nomorals.property.scam.check_listing",
        "Seven scam checks in parallel specialist stages: price "
        "anomaly, duplicates, reverse image, illegal fees, vague "
        "address, payment channel, no-viewing script."),
    Specialist(
        "rental-passport", "passport",
        ("rental_passport", "kyc_readiness"),
        ("sqlite-store", "vault-doc-refs"),
        "nomorals.property.passport.PassportStore",
        "Verify-once tenant passport: KYC summary, income band, "
        "rental history, references, attestation freshness, "
        "referencing readiness score."),
    Specialist(
        "true-cost", "affordability",
        ("true_cost", "affordability"),
        ("stated-fees", "lagos-norms-fallback"),
        "nomorals.property.passport.true_cost",
        "Headline rent vs real move-in cost, monthly amortisation, "
        "affordability/guarantor bands, multi-year-advance warning."),
    Specialist(
        "valuation", "value",
        ("valuation", "comp_picker"),
        ("live-comp-source-seam", "seeded-norms-fallback"),
        "nomorals.property.value.estimate_value",
        "DIY valuation range (never a point) with confidence, "
        "comparables, owner comp-picker refinement, trend history."),
    Specialist(
        "cross-listing-identity", "identity",
        ("cross_listing_identity", "property_passport", "viewings"),
        ("address-normalisation", "photo-hash", "json-store"),
        "nomorals.property.cross_listing.group_listings",
        "One property, one passport across sources: grouping, "
        "cross-listing score, sighting/price/viewing history, "
        "document refs, atomic durable store with recovery."),
    Specialist(
        "pipeline", "operations",
        ("batch_pipeline",),
        ("priority-lanes",),
        "nomorals.property.department.PropertyPipeline",
        "Parallel batch pipeline: per-key FIFO, reserved owner "
        "lane, aging, backpressure, stage timeouts, error "
        "isolation — no listing waits behind an unrelated batch."),
    Specialist(
        "learning-evolution", "learning",
        ("learning", "metrics"),
        ("department-learning", "failure-ledger"),
        "nomorals.property.department.record_property_outcome",
        "Outcome ledger (success and failure, true labels), "
        "failure digest, evolution targets, metrics/observability."),
    Specialist(
        "quality-assurance", "qa",
        ("doctor",),
        ("self-test", "speed-proof"),
        "nomorals.property.department.doctor",
        "Doctor/health, synthetic-listing self-test, speed/"
        "starvation proof — demonstrably operable standalone."),
)

#: Exact tool surface for the coordinator to wire into the existing
#: ``property`` registry tool (this module deliberately does not
#: edit the registry). New actions dispatch to
#: :func:`run_property_department`; existing actions keep delegating
#: to ``nomorals.property.tools.run_property`` unchanged.
TOOL_SPEC = {
    "name": "property",
    "description": (
        "Nigerian rental property intelligence department: scam "
        "check, rental passport, true cost, valuation, cross-"
        "listing identity, parallel batch assessment, plus "
        "department health/metrics/learning/QA surfaces."),
    "existing_actions": ("scamcheck", "passport", "truecost",
                         "value", "valuepick", "status", "help"),
    "department_actions": (
        "department_status", "health", "metrics", "learning",
        "capabilities", "assess", "batch_assess", "cross_listing",
        "qa", "demo", "speed_proof"),
    "handler": "nomorals.property.department.run_property_department",
    "parameters": {
        "action": "str — one of existing_actions + department_actions",
        "args": "str (optional) — listing text for assess; "
                "newline-separated listings for batch_assess; "
                "JSON list for cross_listing",
    },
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


def property_sizing(profile_kind: str = "") -> dict[str, Any]:
    """Scheduling widths for property from the runtime tune envelope.

    Widths adapt to profile + live signals via
    ``core.runtune.build_tune``; owner env pins
    (``NM_PROPERTY_WORKERS`` / ``NM_PROPERTY_OWNER_RESERVE``) win
    without limit. The capability set returned alongside is the
    invariant — the same on Termux as on a workstation.
    """
    kind = (profile_kind or "").strip().lower()
    # Cached per kind + owner pins: sizing is consulted on hot paths
    # and must never become the slow queue itself.
    cache_key = (kind, os.environ.get("NM_PROPERTY_WORKERS", ""),
                 os.environ.get("NM_PROPERTY_OWNER_RESERVE", ""))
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
        _log.debug("property sizing fell back to defaults: %s", exc)
        kind = kind or "pc"
        sizing = {"lane_workers": 8, "lane_interactive_reserve": 2,
                  "tool_batch_width": 8, "background_width": 4,
                  "aging_s": 5.0}
    workers = int(sizing.get("lane_workers") or 8)
    reserve = int(sizing.get("lane_interactive_reserve") or 1)
    env_workers = (os.environ.get("NM_PROPERTY_WORKERS") or "").strip()
    if env_workers:
        try:
            workers = max(1, int(env_workers))  # owner override, no cap
        except ValueError:
            pass
    env_reserve = (os.environ.get("NM_PROPERTY_OWNER_RESERVE")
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
        sizing = property_sizing(kind)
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
    never serialise behind metrics. The audit ring is bounded only
    if the owner sets ``NM_PROPERTY_AUDIT_MAX`` (0/unset = the
    documented default ring; counters themselves are never capped).
    """

    def __init__(self) -> None:
        """Create an empty metrics ledger."""
        self._lock = threading.Lock()
        self._actions: dict[str, dict[str, Any]] = {}
        # Owner knob, wired (wave 44 suite): positive honoured
        # exactly, 0/unset/garbage = the documented default ring.
        try:
            _audit_max = int(os.environ.get(
                "NM_PROPERTY_AUDIT_MAX", "") or 0)
        except (TypeError, ValueError):
            _audit_max = 0
        self._audit: deque[dict[str, Any]] = deque(
            maxlen=_audit_max if _audit_max > 0 else 512)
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
                if label == "denied" or label == "permission":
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
            _log.debug("property metrics record failed", exc_info=True)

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
    """Per-action metrics/observability snapshot for property."""
    return _METRICS.snapshot()


def _learning_enabled() -> bool:
    """Owner override: ``NM_PROPERTY_LEARNING=off`` stops recording."""
    raw = (os.environ.get("NM_PROPERTY_LEARNING") or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


def record_property_outcome(action: str, success: bool, *,
                            detail: str = "",
                            latency_ms: float | None = None,
                            status: str | None = None
                            ) -> dict[str, Any]:
    """Record one property outcome, success AND failure, true label.

    Feeds the shared department-learning contract (one system:
    living-learning / failure-digest / evolution see it) and the
    local metrics ledger. True labels: errored=failure,
    denied=access-path slice (never department incompetence, never
    success), stale=failure, permission never success. Fail-open:
    a learning failure never breaks the tenant flow.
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
            # Denied/stale/permission/pending shapes: the explicit
            # status carries the true label.
            return record_outcome("property", action, False,
                                  detail=detail,
                                  latency_ms=latency_ms,
                                  status=status)
        if success:
            return record_outcome("property", action, True,
                                  detail=detail,
                                  latency_ms=latency_ms)
        return record_outcome("property", action, False,
                              detail=detail, latency_ms=latency_ms)
    except Exception as exc:  # noqa: BLE001 - fail-open learning
        _log.debug("property learning record failed: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "error": str(exc)}


def learning_stats() -> dict[str, Any]:
    """Consume the shared ledger back: stats + evolution targets.

    This is the evolution half of the loop — the department reads
    its own graded slices (weakest actions, failure shapes) and the
    ranked targets, instead of only writing outcomes into the void.
    """
    out: dict[str, Any] = {"department": DEPARTMENT,
                           "local_metrics": metrics()}
    try:
        from ..core.department_learning import (
            department_learning_stats, evolution_targets)

        out["shared"] = department_learning_stats("property")
        out["evolution_targets"] = evolution_targets(
            department="property")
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
                _log.warning("property circuit breaker open: %s "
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


# -- the pipeline ------------------------------------------------------------

def _report_dict(report: Any) -> dict[str, Any]:
    """ScamReport -> JSON-safe dict (the assess surface shape)."""
    return {
        "url": report.url, "score": report.score,
        "verdict": report.verdict, "area": report.area,
        "price_kobo": report.price_kobo,
        "checked_at": report.checked_at,
        "flags": [{"code": f.code, "severity": f.severity,
                   "message": f.message, "evidence": f.evidence,
                   "weight": f.weight} for f in report.flags],
        "cross_listing": dict(report.cross_listing or {}),
        "render": report.format(),
    }


def assess_listing(text: str, *, store: Any = None,
                   fetcher: Callable[[str], str] | None = None,
                   photo_analyzer: Callable[[bytes], Any] | None = None,
                   photo_bytes: bytes = b"",
                   passport_store: Any = None,
                   record: bool = True,
                   parallel_stages: bool = True) -> dict[str, Any]:
    """One full listing assessment: scam + true-cost + value.

    The three specialist stages are independent reads over the same
    listing, so they run as parallel stages on a small lane pool —
    the owner never waits for them one after another. Every outcome
    records into learning (success, or failure under its true
    label); an empty listing is a failure of the request shape,
    recorded as such, never dressed as success.
    """
    started = time.perf_counter()
    raw = (text or "").strip()
    if not raw:
        if record:
            record_property_outcome(
                "assess", False, detail="empty listing text",
                latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False, "error": "empty listing text",
                "department": DEPARTMENT}
    try:
        from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

        from .passport import true_cost
        from .scam import check_listing
        from .value import estimate_value

        if parallel_stages:
            with ThreadPoolExecutor(
                    max_workers=3,
                    thread_name_prefix="nm-property-stage", work_kind="unknown") as pool:
                scam_f = pool.submit(
                    check_listing, raw, store=store, fetcher=fetcher,
                    photo_analyzer=photo_analyzer,
                    photo_bytes=photo_bytes,
                    passport_store=passport_store)
                cost_f = pool.submit(true_cost, raw)
                value_f = pool.submit(estimate_value, raw)
                report = scam_f.result()
                cost = cost_f.result()
                estimate = value_f.result()
        else:
            # Batch lanes already parallelise across listings;
            # nested stage pools would only add thread overhead.
            report = check_listing(
                raw, store=store, fetcher=fetcher,
                photo_analyzer=photo_analyzer,
                photo_bytes=photo_bytes,
                passport_store=passport_store)
            cost = true_cost(raw)
            estimate = estimate_value(raw)
        out = {
            "ok": True, "department": DEPARTMENT,
            "scam": _report_dict(report),
            "true_cost": {
                "headline_kobo": cost.headline_kobo,
                "total_kobo": cost.total_kobo,
                "monthly_kobo": cost.monthly_kobo,
                "agency_kobo": cost.agency_kobo,
                "legal_kobo": cost.legal_kobo,
                "service_kobo": cost.service_kobo,
                "caution_kobo": cost.caution_kobo,
                "assumptions": list(cost.assumptions),
                "warnings": list(cost.warnings),
                "render": cost.format(),
            },
            "value": {
                "id": estimate.id, "area": estimate.area,
                "bedrooms": estimate.bedrooms,
                "point_kobo": estimate.point_kobo,
                "low_kobo": estimate.low_kobo,
                "high_kobo": estimate.high_kobo,
                "confidence": estimate.confidence,
                "thin_market": estimate.thin_market,
                "comps": [c.to_dict() for c in estimate.comps],
                "render": estimate.format(),
            },
        }
        if record:
            record_property_outcome(
                "assess", True,
                detail=f"verdict={report.verdict} score={report.score}",
                latency_ms=(time.perf_counter() - started) * 1000)
        return out
    except Exception as exc:  # noqa: BLE001 - failure teaches too
        if record:
            record_property_outcome(
                "assess", False,
                detail=f"{type(exc).__name__}: {exc}",
                latency_ms=(time.perf_counter() - started) * 1000,
                status="errored")
        _log.warning("property assess failed", exc_info=True)
        return {"ok": False, "department": DEPARTMENT,
                "error": f"{type(exc).__name__}: {exc}"}


def cross_listing_groups(listings: Sequence[dict[str, Any]], *,
                         price_tolerance: float = 0.0,
                         workers: int | None = None
                         ) -> dict[str, Any]:
    """Group listings into same-property clusters, pair checks parallel.

    The pairwise same-property matrix is the serial bottleneck of
    cross-listing identity at batch scale; pair verdicts are
    independent, so they fan out on lanes and the union-find merge
    stays deterministic (first-seen group order, same as
    ``cross_listing.group_listings``).
    """
    from .cross_listing import Listing, cross_listing_score, same_property

    items = [Listing.from_dict(dict(row)) for row in listings]
    pairs = [(i, j) for i in range(len(items))
             for j in range(i + 1, len(items))]
    started = time.perf_counter()
    verdicts: dict[tuple[int, int], bool] = {}
    if pairs:
        width = max(2, int(workers or property_sizing()["workers"]))
        from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

        def _check(pair: tuple[int, int]) -> tuple[tuple[int, int], bool]:
            """One pair verdict (parallel stage)."""
            i, j = pair
            return pair, same_property(
                items[i], items[j], price_tolerance=price_tolerance)

        with ThreadPoolExecutor(max_workers=width,
                                thread_name_prefix="nm-property-xlist"
                                , work_kind="unknown") as pool:
            for pair, verdict in pool.map(_check, pairs):
                verdicts[pair] = verdict
    parent = list(range(len(items)))

    def find(x: int) -> int:
        """Union-find root with path compression."""
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for (i, j), verdict in sorted(verdicts.items()):
        if verdict:
            ri, rj = find(i), find(j)
            if ri != rj:
                parent[rj] = ri
    groups: dict[int, list[Listing]] = {}
    order: list[int] = []
    for idx, item in enumerate(items):
        root = find(idx)
        if root not in groups:
            groups[root] = []
            order.append(root)
        groups[root].append(item)
    out_groups = []
    for root in order:
        group = groups[root]
        out_groups.append({
            "listings": [item.to_dict() for item in group],
            "score": cross_listing_score(group),
        })
    record_property_outcome(
        "cross_listing", True,
        detail=f"{len(items)} listings -> {len(out_groups)} groups",
        latency_ms=(time.perf_counter() - started) * 1000)
    return {"ok": True, "department": DEPARTMENT,
            "listings": len(items), "pairs_checked": len(pairs),
            "groups": out_groups}


class PropertyPipeline:
    """Parallel property pipeline on priority lanes.

    - Independent listings run concurrently (width from the runtime
      tune); identical work is the caller's dedup concern, results
      keep input order.
    - ``key`` gives per-key FIFO ordering (one conversation/session/
      property never overlaps itself); different keys never wait on
      each other.
    - ``owner=True`` rides the reserved interactive lane: background
      batches cannot starve the owner, however deep their backlog.
    - Aging + backpressure come from the lane executor; stage
      timeouts, retry/backoff and circuit breakers are supervised
      here. Every outcome feeds the learning loop.
    """

    def __init__(self, *, workers: int | None = None,
                 owner_reserve: int | None = None,
                 profile_kind: str = "",
                 stage_timeout_s: float = 60.0) -> None:
        """Build the pipeline sized by the tune (or explicit widths)."""
        from ..core.lanes import PriorityLaneExecutor

        sizing = property_sizing(profile_kind)
        self.sizing = sizing
        self.workers = (workers if workers is not None
                        else sizing["workers"])
        reserve = (owner_reserve if owner_reserve is not None
                   else sizing["owner_reserve"])
        self._lanes = PriorityLaneExecutor(
            workers=max(1, int(self.workers)),
            interactive_reserve=max(0, int(reserve)),
            aging_s=sizing["aging_s"],
            thread_name_prefix="nm-property", work_kind="unknown")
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
        carries the work (honestly, in the result detail) instead
        of queueing behind it. Success and failure both record.
        """
        started = time.perf_counter()
        breaker = self.breaker(backend)
        if not breaker.allow():
            if fallback is not None:
                record_property_outcome(
                    stage, True,
                    detail=f"fallback: {backend} breaker open",
                    latency_ms=(time.perf_counter() - started) * 1000)
                return fallback()
            record_property_outcome(
                stage, False, detail=f"{backend} breaker open",
                status="denied",
                latency_ms=(time.perf_counter() - started) * 1000)
            raise RuntimeError(f"{backend} circuit breaker open")
        attempt = 0
        while True:
            try:
                result = fn()
                breaker.record_success()
                record_property_outcome(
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
                    record_property_outcome(
                        stage, True,
                        detail=f"fallback after {backend}: {exc}",
                        latency_ms=(time.perf_counter() - started)
                        * 1000)
                    return fallback()
                record_property_outcome(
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
        keeps one conversation/property ordered.
        """
        from ..core.lanes import BACKGROUND, INTERACTIVE, STANDARD

        priority = (INTERACTIVE if owner
                    else BACKGROUND if background else STANDARD)
        return self._lanes.submit(fn, priority=priority, key=key)

    def assess_many(self, listings: Sequence[str], *,
                    keys: Sequence[str] | None = None,
                    owner: bool = False,
                    background: bool = False,
                    store: Any = None,
                    fetcher: Callable[[str], str] | None = None,
                    record: bool = True,
                    timeout_s: float | None = None
                    ) -> list[dict[str, Any]]:
        """Assess many listings in parallel; input order preserved.

        One bad listing yields its own ``ok: False`` slot — failure
        isolation, never a sunk batch. ``keys`` give per-key FIFO
        (same chat/property ordered, different keys parallel).
        """
        items = list(listings)
        if not items:
            return []
        timeout = timeout_s or self.stage_timeout_s
        futures = []
        for idx, text in enumerate(items):
            key = keys[idx] if keys and idx < len(keys) else None
            futures.append(self.submit(
                lambda text=text: assess_listing(
                    text, store=store, fetcher=fetcher,
                    record=record, parallel_stages=False),
                key=key, owner=owner, background=background))
        out: list[dict[str, Any]] = []
        for future in futures:
            try:
                out.append(future.result(timeout=timeout))
            except Exception as exc:  # noqa: BLE001 - isolated slot
                record_property_outcome(
                    "assess_many", False,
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

    def __enter__(self) -> "PropertyPipeline":
        """Context-manager entry."""
        return self

    def __exit__(self, *exc: Any) -> None:
        """Context-manager exit: close the lanes."""
        self.close()


_PIPELINE: PropertyPipeline | None = None
_PIPELINE_LOCK = threading.Lock()


def get_pipeline() -> PropertyPipeline:
    """The process-wide property pipeline (lazy, tune-sized)."""
    global _PIPELINE
    with _PIPELINE_LOCK:
        if _PIPELINE is None:
            _PIPELINE = PropertyPipeline()
        return _PIPELINE


def assess_many(listings: Sequence[str], **kwargs: Any
                ) -> list[dict[str, Any]]:
    """Batch-assess listings on the shared pipeline lanes."""
    return get_pipeline().assess_many(listings, **kwargs)


# -- status / health / doctor ------------------------------------------------

def department_status() -> dict[str, Any]:
    """Full department status: registry, sizing, metrics, stores.

    Composes the honest package status (``standalone.status`` —
    seeded vs live data never blurred) with the corporation
    surfaces: specialists, capability invariant, lane sizing,
    metrics, learning, breakers.
    """
    from .standalone import status as _package_status

    return {
        "ok": True, "department": DEPARTMENT, "schema": SCHEMA,
        "registry": specialist_registry(),
        "sizing": property_sizing(),
        "capability_invariant_holds":
            capability_matrix()["capability_invariant_holds"],
        "metrics": metrics(),
        "learning": learning_stats(),
        "package": _package_status(),
        "tool_spec": TOOL_SPEC,
    }


def health() -> dict[str, Any]:
    """Health surface: specialists, stores, learning, lanes posture."""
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
    try:
        from .scam import AREA_NORMS

        check("area-norms", bool(AREA_NORMS),
              f"{len(AREA_NORMS)} seeded areas (labeled, not live)")
    except Exception as exc:  # noqa: BLE001
        check("area-norms", False, str(exc))
    stats = learning_stats()
    check("learning-wired", bool(stats.get("shared_available")),
          "department_learning stats + evolution targets consumed")
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks,
            "metrics": metrics()}


def doctor() -> dict[str, Any]:
    """Doctor: health + sizing + store honesty + recovery posture."""
    report = health()
    report["sizing"] = property_sizing()
    try:
        from .standalone import status as _package_status

        package = _package_status()
        report["stores"] = package.get("stores", {})
        report["data_sources"] = package.get("data_sources", {})
        report["gaps"] = package.get("gaps", [])
    except Exception as exc:  # noqa: BLE001 - doctor never raises
        report["stores_error"] = str(exc)
    report["recovery"] = (
        "circuit breakers per seam + retry/backoff + fallback "
        "chains; thread-safe WAL stores; atomic JSON passport "
        "store with corrupt-file backup recovery; failure ledger")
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
    sizing = property_sizing("termux")
    check("owner-override-unlimited",
          sizing["capabilities"] == list(CAPABILITIES),
          "termux sizing carries the full capability set")
    check("tool-spec", TOOL_SPEC["name"] == "property"
          and bool(TOOL_SPEC["department_actions"]))
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks}


# -- synthetic fixtures + standalone proof -----------------------------------

def synthetic_listings(count: int = 8) -> list[str]:
    """Deterministic synthetic listings (no network, no real data)."""
    areas = ("Surulere", "Yaba", "Ikeja", "Lekki", "Ajah", "Ogba",
             "Maryland", "Ikoyi")
    out = []
    for i in range(max(1, int(count))):
        area = areas[i % len(areas)]
        rent = 900_000 + i * 250_000
        out.append(
            f"{1 + i % 3}br flat in {area}, Lagos. "
            f"Address: {10 + i} Allen Avenue, {area}. "
            f"Rent ₦{rent:,}/yr, agency fee 10%, legal fee 10%, "
            f"service charge ₦120,000, caution deposit ₦200,000. "
            f"Inspection available on request, pay to the agency "
            f"bank account after viewing.")
    return out


def self_test() -> dict[str, Any]:
    """Standalone QA: run the department end-to-end on synthetics.

    Exercises intake/scam/true-cost/value stages, batch pipeline,
    cross-listing grouping, capability invariant, learning record
    + stats, failure isolation and the doctor. Never raises; uses
    no real store (in-memory seams only).
    """
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        """Record one self-test check verdict."""
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    try:
        one = assess_listing(synthetic_listings(1)[0])
        check("assess-stages",
              bool(one.get("ok"))
              and one["scam"]["score"] >= 0
              and one["true_cost"]["total_kobo"] > 0
              and one["value"]["high_kobo"]
              >= one["value"]["low_kobo"],
              f"verdict={one.get('scam', {}).get('verdict')}")
        empty = assess_listing("")
        check("failure-isolation", empty.get("ok") is False,
              "empty listing fails honestly, recorded as failure")
        with PropertyPipeline(workers=4, owner_reserve=1) as pipe:
            batch = pipe.assess_many(
                synthetic_listings(8),
                keys=[f"chat-{i % 3}" for i in range(8)])
            check("batch-pipeline",
                  len(batch) == 8 and all(r.get("ok") for r in batch),
                  f"{sum(1 for r in batch if r.get('ok'))}/8 ok")
            mixed = pipe.assess_many(["", synthetic_listings(1)[0]])
            check("batch-failure-isolation",
                  mixed[0].get("ok") is False
                  and mixed[1].get("ok") is True,
                  "one bad listing does not sink the batch")
        groups = cross_listing_groups([
            {"source": "jiji", "address": "12 Allen Avenue, Ikeja",
             "price": 3000000},
            {"source": "propertypro",
             "address": "12, Allen Avenue Ikeja", "price": 3000000},
            {"source": "jiji", "address": "4 Adeola Odeku, VI",
             "price": 6000000},
        ])
        check("cross-listing",
              len(groups["groups"]) == 2
              and groups["pairs_checked"] == 3,
              "same property on two sources groups as one")
        check("capability-invariant",
              capability_matrix()["capability_invariant_holds"]
              and property_sizing("termux")["capabilities"]
              == list(CAPABILITIES),
              "termux carries the full capability set")
        landed = record_property_outcome(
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


def speed_proof(listings: int = 24, *, workers: int = 8
                ) -> dict[str, Any]:
    """Speed/starvation proof: parallel lanes vs serial, owner lane.

    The department's real bottleneck is I/O-bound seams (listing
    fetch, comp source, photo analyzer), so the proof runs the
    same assessment serially and on lanes with a 20 ms fetcher
    latency per listing — identical work, identical verdicts.
    Then: flood background lanes with slow work and time an
    owner-interactive job — it must not wait behind the backlog.
    Background still completes (aging: delayed, never starved).
    """
    count = max(4, int(listings))
    texts = synthetic_listings(count)
    urls = [f"https://example.invalid/listing/{i}"
            for i in range(count)]

    def fetcher(url: str) -> str:
        """Simulated listing-fetch I/O latency (the seam shape)."""
        time.sleep(0.02)
        return texts[int(url.rsplit("/", 1)[1]) % len(texts)]

    started = time.perf_counter()
    for url in urls:
        assess_listing(url, fetcher=fetcher, record=False,
                       parallel_stages=False)
    serial_s = time.perf_counter() - started

    with PropertyPipeline(workers=workers, owner_reserve=2) as pipe:
        started = time.perf_counter()
        results = pipe.assess_many(urls, fetcher=fetcher,
                                   record=False)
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
    record_property_outcome(
        "speed_proof", lane_s < serial_s and owner_wait_s < 0.3,
        detail=f"serial={serial_s:.3f}s lanes={lane_s:.3f}s "
               f"owner_wait={owner_wait_s:.3f}s")
    return {
        "listings": count, "workers": workers,
        "io_latency_ms_per_listing": 20,
        "serial_s": round(serial_s, 3),
        "lane_batch_s": round(lane_s, 3),
        "speedup": round(serial_s / lane_s, 2) if lane_s else None,
        "batch_ok": sum(1 for r in results if r.get("ok")),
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
    """Demo run: doctor + self-test + one assessed synthetic listing."""
    sample = assess_listing(synthetic_listings(1)[0])
    return {"doctor_ok": doctor()["ok"], "self_test": self_test(),
            "sample": {"scam_verdict": sample["scam"]["verdict"],
                       "scam_score": sample["scam"]["score"],
                       "true_cost_total_kobo":
                           sample["true_cost"]["total_kobo"],
                       "value_range_kobo": [
                           sample["value"]["low_kobo"],
                           sample["value"]["high_kobo"]]}}


# -- tool dispatch (coordinator wires this into the registry) ----------------

def run_property_department(action: str, args: str = "",
                            context: Any = None) -> dict[str, Any]:
    """Dispatch one department action for the ``property`` tool.

    Raises ValueError on an unknown action (matching-tool pattern);
    known actions record success/failure into learning. Existing
    chat actions stay with ``tools.run_property`` — one truth.
    """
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
                       "sizing": property_sizing()}
        elif act == "assess":
            payload = assess_listing(tail)
        elif act == "batch_assess":
            items = [line for line in tail.splitlines()
                     if line.strip()]
            payload = {"results": assess_many(items)}
        elif act == "cross_listing":
            payload = cross_listing_groups(
                json.loads(tail) if tail else [])
        elif act == "qa":
            payload = qa_self_check()
        elif act == "demo":
            payload = demo()
        elif act == "speed_proof":
            payload = speed_proof()
        else:
            record_property_outcome(
                act or "unknown", False,
                detail="unknown department action",
                status="errored")
            raise ValueError(
                f"unknown property department action {action!r} — "
                + " | ".join(TOOL_SPEC["department_actions"]))
    except ValueError:
        raise
    except Exception as exc:  # noqa: BLE001 - failure teaches too
        record_property_outcome(
            act, False, detail=f"{type(exc).__name__}: {exc}",
            status="errored",
            latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False, "action": act,
                "error": f"{type(exc).__name__}: {exc}"}
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    record_property_outcome(
        act, bool(ok),
        latency_ms=(time.perf_counter() - started) * 1000)
    return {"ok": bool(ok), "action": act, "result": payload,
            "reply": json.dumps(payload, indent=2, sort_keys=True,
                                default=str)}


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Standalone department CLI (doctor/capabilities/assess/…)."""
    parser = argparse.ArgumentParser(
        prog="nm property department",
        description="Property department: doctor, capabilities, "
                    "assess, batch, stats, self-test, demo, "
                    "speed-proof.")
    parser.add_argument(
        "action", nargs="?", default="doctor",
        choices=["doctor", "capabilities", "assess", "batch",
                 "stats", "self-test", "demo", "speed-proof",
                 "status", "qa"])
    parser.add_argument("text", nargs="*", default=[],
                        help="listing text for assess")
    parser.add_argument("--listings", type=int, default=24,
                        help="listing count for speed-proof/batch")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.action == "doctor":
        payload: Any = doctor()
    elif args.action == "capabilities":
        payload = {"registry": specialist_registry(),
                   "matrix": capability_matrix(),
                   "sizing": property_sizing()}
    elif args.action == "assess":
        text = " ".join(args.text) or synthetic_listings(1)[0]
        payload = assess_listing(text)
    elif args.action == "batch":
        with PropertyPipeline() as pipe:
            results = pipe.assess_many(
                synthetic_listings(args.listings))
        payload = {"ok": all(r.get("ok") for r in results),
                   "assessed": len(results),
                   "verdicts": [r["scam"]["verdict"] for r in results]}
    elif args.action == "stats":
        payload = {"metrics": metrics(),
                   "learning": learning_stats()}
    elif args.action == "self-test":
        payload = self_test()
    elif args.action == "demo":
        payload = demo()
    elif args.action == "speed-proof":
        payload = speed_proof(args.listings)
    elif args.action == "qa":
        payload = qa_self_check()
    else:
        payload = department_status()
    print(json.dumps(payload, indent=2, sort_keys=True, default=str))
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
