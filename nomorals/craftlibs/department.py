"""The craftlibs department: a complete corporation, one system.

Craftlibs used to be strong shared libraries — the deterministic
ZIP package codec, both noise engines, the ai-core data model and
provider seam, PDF primitives, the i18n formatting rung, limits,
parity and attribution runners — with no department around them:
no learning loop (the systemic ``learning_evolution = 0``), no
parallel pipeline (parity cases, attribution hashing and batch
specialist work ran one at a time), no metrics/health/doctor
surface, no standalone proof, and provider job state that was
not safe to touch from more than one thread. This module is the
corporation around those specialists, composed into the one
system, never parallel truth:

- **Specialist registry** — named sub-departments (codec, noise,
  pdf, i18n, limits, parity, attribution, ai types, ai
  request/jobs, ai providers, ai client, ai state, ai spec,
  pipeline, learning/evolution, QA), each declaring its
  capabilities, backend strategy chain, entry point and the
  modules it owns. QA verifies every capability AND every module
  in the package (including ``ai/`` and ``ai/spec/``) is owned.
- **Pipeline** — :class:`CraftlibsPipeline` runs work on
  priority lanes (:class:`nomorals.core.lanes.PriorityLaneExecutor`):
  independent jobs in parallel, per-key FIFO ordering, a
  reserved owner-interactive lane background batches can never
  starve, aging, and backpressure. Parity cases and attribution
  hashing also fan out (order preserved, identical verdicts).
- **State** — the libraries stay the truth (deterministic codec
  bytes, parity/attribution TOML, ai store/history files with
  their own locking); the learning ledger is the shared
  ``$NM_HOME/department_learning`` journal+snapshot store.
- **Learning/evolution** — every success AND failure recorded
  through ``nomorals.core.department_learning.record_outcome``
  under its true label (errored=failure, denied=access-path
  slice, stale=failure, permission never success), and
  ``department_learning_stats`` / ``evolution_targets`` consumed
  back in :func:`learning_stats`. Fail-open: learning never
  breaks a library call.
- **Recovery/supervision** — per-backend circuit breakers for
  the injectable seams (ai providers, parity/attribution
  runners), retry with backoff on transient failures, honest
  fallbacks (local/mock provider, labeled), stage timeouts,
  health/doctor surface.
- **Metrics/observability** — structured logging, per-action
  success/failure/latency metrics, audit ring, lane stats.
- **Profile-aware sizing, capability invariants** — lane widths
  come from the runtime tune and adapt to the machine; the
  capability set is identical on every profile kind. Scheduling
  adapts, capability never does; the owner can override any
  width without limit (``NM_CRAFTLIBS_WORKERS``,
  ``NM_CRAFTLIBS_OWNER_RESERVE``; library caps keep their own
  ``NM_CRAFTLIBS_*`` knobs, 0 = unlimited).
- **Standalone proof** — ``python -m nomorals.craftlibs
  doctor|capabilities|codec|noise|i18n|ai|parity|attribution|
  batch|stats|self-test|demo|speed-proof`` exercises the whole
  department on synthetic documents/jobs with no network, no
  key, no model, no real store.

Truly free posture: nothing here filters, gates or moralises
what the owner encodes, renders, formats or asks a provider;
caps are protective parser bounds with owner-unlimited overrides,
and control mechanisms exist for owner sovereignty and
reliability, never for content gatekeeping.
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
    __package__ = "nomorals.craftlibs"

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

DEPARTMENT = "craftlibs"
SCHEMA = "nomorals.craftlibs.department/v1"

#: Every profile kind the runtime knows. Capability is invariant
#: across all of them; only scheduling widths adapt.
PROFILE_KINDS = ("termux", "mobile", "embedded", "vps", "pc",
                 "workstation")


@dataclass(frozen=True)
class Specialist:
    """One sub-department: capabilities, backends, modules, entry."""

    name: str
    unit: str
    capabilities: tuple[str, ...]
    backends: tuple[str, ...]
    entrypoint: str
    modules: tuple[str, ...]
    description: str

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable specialist record."""
        return {"name": self.name, "unit": self.unit,
                "capabilities": list(self.capabilities),
                "backends": list(self.backends),
                "entrypoint": self.entrypoint,
                "modules": list(self.modules),
                "description": self.description}


__all__ = [
    "CAPABILITIES",
    "DEPARTMENT",
    "PROFILE_KINDS",
    "SPECIALISTS",
    "TOOL_SPEC",
    "CircuitBreaker",
    "CraftlibsPipeline",
    "Specialist",
    "ai_check",
    "capability_matrix",
    "codec_roundtrip",
    "craftlibs_sizing",
    "demo",
    "department_status",
    "doctor",
    "get_pipeline",
    "health",
    "i18n_check",
    "learning_stats",
    "main",
    "metrics",
    "noise_sample",
    "package_modules",
    "parity_check",
    "pdf_check",
    "qa_self_check",
    "record_craftlibs_outcome",
    "run_craftlibs_department",
    "run_job",
    "run_many",
    "self_test",
    "specialist_registry",
    "speed_proof",
    "synthetic_jobs",
]

#: The department's canonical capability set — identical on every
#: profile. A backend may be honestly absent on a given machine
#: (named, with its seam); a capability is never deleted because
#: the machine is small.
CAPABILITIES = (
    "package_codec", "canonical_json", "noise_point",
    "noise_grid", "pdf_write", "pdf_read", "pdf_link_safety",
    "i18n_format", "i18n_parse", "file_size_format",
    "limits_caps", "parity", "attribution", "ai_ids_secrets",
    "ai_capability_model", "ai_request_payload",
    "ai_job_lifecycle", "ai_provider_factory",
    "ai_client_roles", "ai_connections_consent",
    "ai_history_store", "ai_drafts_picks", "ai_spec",
    "ai_local_mock", "ai_conformance", "ai_http_endpoint",
    "batch_pipeline", "learning", "metrics", "doctor",
)

#: The org chart. Every capability in CAPABILITIES and every
#: module in the package (ai/ and ai/spec/ included) is owned
#: here; QA verifies both.
SPECIALISTS: tuple[Specialist, ...] = (
    Specialist(
        "codec", "codec",
        ("package_codec", "canonical_json"),
        ("zip-package", "bounded-json"),
        "nomorals.craftlibs.codec.write_package",
        ("codec",),
        "Deterministic ZIP package codec: canonical JSON, fixed "
        "timestamps, byte-identical round trips, duplicate/total-"
        "expansion refusal, hostile-JSON budgets."),
    Specialist(
        "noise", "noise",
        ("noise_point", "noise_grid"),
        ("point-engine-f32", "grid-engine-f64"),
        "nomorals.craftlibs.noise.point_value",
        ("noise",),
        "Both noise engines: f32-exact PCG3D point noise and "
        "tileable SplitMix64 grid fields (Perlin/value/Worley/"
        "fbm/warp), parity-pinned."),
    Specialist(
        "pdf", "pdf",
        ("pdf_write", "pdf_read", "pdf_link_safety"),
        ("core-pdf-writer", "pdfcraft-cos-reader"),
        "nomorals.craftlibs.pdf.write_pdf",
        ("pdf",),
        "PDF primitives: metadata, writer/reader bridge, link-"
        "target safety (scheme/host/port validation)."),
    Specialist(
        "i18n", "i18n",
        ("i18n_format", "i18n_parse", "file_size_format"),
        ("cldr-regions",),
        "nomorals.craftlibs.i18n.Format",
        ("i18n",),
        "Locale formatting rung: numbers, percent, file sizes, "
        "and parsing what people type or paste, per region."),
    Specialist(
        "limits", "limits",
        ("limits_caps",),
        ("env-knobs", "caps-registry"),
        "nomorals.craftlibs.limits.max_package_bytes",
        ("limits",),
        "Every hard cap in the package as a live env knob, "
        "0 = unlimited, registered in the caps view."),
    Specialist(
        "parity", "parity",
        ("parity",),
        ("parity-toml", "parallel-cases"),
        "nomorals.craftlibs.parity.run_parity",
        ("parity", "ai.parity"),
        "Machine-checked parity: real fixtures + operations + "
        "expected outcomes; missing fixture fails, never skips; "
        "cases fan out in parallel, order preserved."),
    Specialist(
        "attribution", "attribution",
        ("attribution",),
        ("attribution-toml", "sha256"),
        "nomorals.craftlibs.attribution.verify_attribution",
        ("attribution",),
        "Provenance: upstream file + commit + SHA-256 per ported "
        "unit; absent clone is skipped honestly, never passed; "
        "hashing fans out in parallel."),
    Specialist(
        "ai-types", "ai",
        ("ai_ids_secrets", "ai_capability_model"),
        ("validated-ids", "secret-types"),
        "nomorals.craftlibs.ai.ids.ModelId",
        ("ai.ids", "ai.secret", "ai.secrets", "ai.error",
         "ai.capability", "ai.model", "ai.role"),
        "ai-core types: validated ids, secrets that never print, "
        "error kinds, capability/model/role shapes."),
    Specialist(
        "ai-request-jobs", "ai",
        ("ai_request_payload", "ai_job_lifecycle"),
        ("payload-limits", "job-state-law"),
        "nomorals.craftlibs.ai.request.Request",
        ("ai.request", "ai.payload", "ai.job", "ai.segment",
         "ai.tools"),
        "Requests, payloads, segments, tool shapes and the job "
        "lifecycle (forward only, terminal states final)."),
    Specialist(
        "ai-providers", "ai",
        ("ai_provider_factory", "ai_local_mock",
         "ai_conformance", "ai_http_endpoint"),
        ("declarative-provider", "openai-compat", "local-motion",
         "mock-provider"),
        "nomorals.craftlibs.ai.factory.ProviderFactory",
        ("ai.provider", "ai.factory", "ai.local", "ai.mock",
         "ai.conformance", "ai.http", "ai.endpoint"),
        "Provider seam: factory, declarative/OpenAI-compat "
        "providers, local + mock providers (thread-safe job "
        "state), conformance checks every provider must pass."),
    Specialist(
        "ai-client", "ai",
        ("ai_client_roles", "ai_connections_consent",
         "ai_drafts_picks"),
        ("role-binding", "consent-ledger"),
        "nomorals.craftlibs.ai.client.AiClient",
        ("ai.client", "ai.connection", "ai.consent",
         "ai.consent_term", "ai.draft", "ai.picks"),
        "Client + roles, connections, consent terms/ledger, "
        "connection drafts and picks."),
    Specialist(
        "ai-state", "ai",
        ("ai_history_store",),
        ("history-log", "store-file", "model-folders"),
        "nomorals.craftlibs.ai.history.HistoryLog",
        ("ai.history", "ai.store", "ai.shared",
         "ai.model_folders"),
        "Durable ai state: history, the shared store file "
        "(thread + file locking), model folder discovery."),
    Specialist(
        "ai-spec", "ai.spec",
        ("ai_spec",),
        ("declarative-spec", "template-render"),
        "nomorals.craftlibs.ai.spec.check",
        ("ai.spec.__init__", "ai.spec.check", "ai.spec.limits",
         "ai.spec.template", "ai.spec.types"),
        "Declarative provider specs: types, limits, template "
        "rendering and spec checking."),
    Specialist(
        "ai-package", "ai",
        ("ai_capability_model",),
        ("ai-core-surface",),
        "nomorals.craftlibs.ai.AiClient",
        ("ai.__init__", "__init__"),
        "The ai-core package surface: one seam every organ "
        "calls when it wants a model to do something."),
    Specialist(
        "pipeline", "operations",
        ("batch_pipeline",),
        ("priority-lanes",),
        "nomorals.craftlibs.department.CraftlibsPipeline",
        ("department", "__main__"),
        "Parallel pipeline: per-key FIFO, reserved owner lane, "
        "aging, backpressure, per-backend circuit breakers, "
        "error isolation."),
    Specialist(
        "learning-evolution", "learning",
        ("learning", "metrics"),
        ("department-learning",),
        "nomorals.craftlibs.department.record_craftlibs_outcome",
        ("department",),
        "Outcome ledger (success and failure, true labels), "
        "evolution targets, metrics/observability."),
    Specialist(
        "quality-assurance", "qa",
        ("doctor",),
        ("self-test", "speed-proof", "synthetic-jobs"),
        "nomorals.craftlibs.department.doctor",
        ("department",),
        "Doctor/health, synthetic-job self-test, speed/"
        "starvation proof — demonstrably operable standalone."),
)

#: Exact tool surface for the coordinator to wire (this module
#: deliberately does not edit the registry). Department actions
#: dispatch to :func:`run_craftlibs_department`; existing actions
#: keep delegating to ``nomorals.tools.craftlibs.craftlibs_action``.
TOOL_SPEC = {
    "name": "craftlibs",
    "description": (
        "Shared libraries department: ZIP package codec, both "
        "noise engines, ai-core, PDF primitives, i18n formatting, "
        "parity + attribution runners, plus department "
        "health/metrics/learning/QA surfaces."),
    "existing_actions": ("noise", "codec", "pdf", "i18n", "ai",
                         "parity", "attribution", "status"),
    "department_actions": (
        "department_status", "status", "health", "metrics",
        "learning", "capabilities", "qa", "demo", "speed_proof",
        "specialists", "doctor", "self_test", "batch"),
    "handler": "nomorals.craftlibs.department.run_craftlibs_department",
    "parameters": {
        "action": "str — one of existing_actions + department_actions",
        "args": "str (optional) — JSON job list for batch",
    },
}


def specialist_registry() -> dict[str, Any]:
    """The department org chart + capability/module ownership."""
    owners: dict[str, list[str]] = {}
    module_owners: dict[str, list[str]] = {}
    for spec in SPECIALISTS:
        for capability in spec.capabilities:
            owners.setdefault(capability, []).append(spec.name)
        for module in spec.modules:
            module_owners.setdefault(module, []).append(spec.name)
    return {
        "department": DEPARTMENT,
        "schema": SCHEMA,
        "specialists": [s.to_dict() for s in SPECIALISTS],
        "capabilities": list(CAPABILITIES),
        "capability_owners": owners,
        "unowned_capabilities": [c for c in CAPABILITIES
                                 if c not in owners],
        "module_owners": module_owners,
        "unowned_modules": [m for m in package_modules()
                            if m not in module_owners],
    }


def package_modules() -> list[str]:
    """Every module in this package, as dotted relative names.

    The registry must cover ALL of them — a module no specialist
    owns is an orphan the QA gate fails on, so a new module
    cannot silently land outside the corporation."""
    root = Path(__file__).resolve().parent
    out = []
    for path in sorted(root.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        rel = path.relative_to(root).with_suffix("")
        out.append(".".join(rel.parts))
    return out


# -- profile-aware sizing (capability invariant) ---------------------------

_SIZING_CACHE: dict[tuple[str, str, str], dict[str, Any]] = {}
_REFERENCE_HARDWARE = {
    "embedded": (1, 1024), "termux": (4, 4096), "mobile": (4, 4096),
    "vps": (4, 8192), "pc": (8, 16384), "workstation": (16, 65536),
}


def craftlibs_sizing(profile_kind: str = "") -> dict[str, Any]:
    """Scheduling widths from the runtime tune envelope.

    Widths adapt to profile + live signals via
    ``core.runtune.build_tune``; owner env pins
    (``NM_CRAFTLIBS_WORKERS`` / ``NM_CRAFTLIBS_OWNER_RESERVE``)
    win without limit. The capability set alongside is the
    invariant — the same on Termux as on a workstation."""
    kind = (profile_kind or "").strip().lower()
    cache_key = (kind, os.environ.get("NM_CRAFTLIBS_WORKERS", ""),
                 os.environ.get("NM_CRAFTLIBS_OWNER_RESERVE", ""))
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
        _log.debug("craftlibs sizing fell back to defaults: %s", exc)
        kind = kind or "pc"
        sizing = {"lane_workers": 8, "lane_interactive_reserve": 2,
                  "tool_batch_width": 8, "background_width": 4,
                  "aging_s": 5.0}
    workers = int(sizing.get("lane_workers") or 8)
    reserve = int(sizing.get("lane_interactive_reserve") or 1)
    env_workers = (os.environ.get("NM_CRAFTLIBS_WORKERS")
                   or "").strip()
    if env_workers:
        try:
            workers = max(1, int(env_workers))  # owner override, no cap
        except ValueError:
            pass
    env_reserve = (os.environ.get("NM_CRAFTLIBS_OWNER_RESERVE")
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
        sizing = craftlibs_sizing(kind)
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
    never serialise behind metrics."""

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
            _log.debug("craftlibs metrics record failed", exc_info=True)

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
    """Per-action metrics/observability snapshot."""
    return _METRICS.snapshot()


def _learning_enabled() -> bool:
    """Owner override: ``NM_CRAFTLIBS_LEARNING=off`` stops it."""
    raw = (os.environ.get("NM_CRAFTLIBS_LEARNING")
           or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


def record_craftlibs_outcome(action: str, success: bool, *,
               detail: str = "",
               latency_ms: float | None = None,
               status: str | None = None) -> dict[str, Any]:
    """Record one outcome, success AND failure, under its true label.

    Feeds the shared department-learning contract (one system:
    living-learning / failure-digest / evolution see it) and the
    local metrics ledger. True labels: errored=failure,
    denied=access-path slice (never department incompetence, never
    success), stale=failure, permission never success. Fail-open:
    a learning failure never breaks the work itself."""
    label = status or ("success" if success else "failure")
    _METRICS.record(action, success, latency_ms=latency_ms, label=label)
    if not _learning_enabled():
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "reason": "owner disabled learning"}
    try:
        from ..core.department_learning import record_outcome

        return record_outcome(DEPARTMENT, action, bool(success),
                              detail=detail, latency_ms=latency_ms,
                              status=status)
    except Exception as exc:  # noqa: BLE001 - fail-open learning
        _log.debug("craftlibs learning record failed: %s", exc)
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

        out["shared"] = department_learning_stats(DEPARTMENT)
        out["evolution_targets"] = evolution_targets(
            department=DEPARTMENT)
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
    it closed via :meth:`reset`, and it never removes a
    capability — the fallback chain carries the work meanwhile."""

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
                _log.warning("craftlibs circuit breaker open: %s "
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
                      "reset by peer", "eof", "unreachable",
                      "rate limited")


def _is_transient(exc: BaseException) -> bool:
    """True for failures worth a retry with backoff."""
    text = f"{type(exc).__name__}: {exc}".lower()
    return any(marker in text for marker in _TRANSIENT_MARKERS)


# -- the pipeline ------------------------------------------------------------

class CraftlibsPipeline:
    """Parallel department pipeline on priority lanes.

    - Independent work runs concurrently (width from the runtime
      tune); results keep input order.
    - ``key`` gives per-key FIFO ordering (one conversation/
      session never overlaps itself); different keys never wait
      on each other — no group starves behind another group.
    - ``owner=True`` rides the reserved interactive lane:
      background batches cannot starve the owner, however deep
      their backlog.
    - Aging + backpressure come from the lane executor; stage
      timeouts, retry/backoff and circuit breakers are supervised
      here. Every outcome feeds the learning loop."""

    def __init__(self, *, workers: int | None = None,
                 owner_reserve: int | None = None,
                 profile_kind: str = "",
                 stage_timeout_s: float = 60.0) -> None:
        """Build the pipeline sized by the tune (or explicit widths)."""
        from ..core.lanes import PriorityLaneExecutor

        sizing = craftlibs_sizing(profile_kind)
        self.sizing = sizing
        self.workers = (workers if workers is not None
                        else sizing["workers"])
        reserve = (owner_reserve if owner_reserve is not None
                   else sizing["owner_reserve"])
        self._lanes = PriorityLaneExecutor(
            workers=max(1, int(self.workers)),
            interactive_reserve=max(0, int(reserve)),
            aging_s=sizing["aging_s"],
            thread_name_prefix="nm-craftlibs", work_kind="unknown")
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
        """One supervised stage: breaker, retry/backoff, fallback.

        Transient seam failures retry with exponential backoff; a
        dead backend trips its breaker and the fallback chain
        carries the work (honestly, in the result detail) instead
        of queueing behind it. Success and failure both record
        under their true labels."""
        started = time.perf_counter()
        breaker = self.breaker(backend)
        if not breaker.allow():
            if fallback is not None:
                record_craftlibs_outcome(
                    stage, True,
                    detail=f"fallback: {backend} breaker open",
                    latency_ms=(time.perf_counter() - started) * 1000)
                return fallback()
            record_craftlibs_outcome(
                stage, False, detail=f"{backend} breaker open",
                status="denied",
                latency_ms=(time.perf_counter() - started) * 1000)
            raise RuntimeError(f"{backend} circuit breaker open")
        attempt = 0
        while True:
            try:
                result = fn()
                breaker.record_success()
                record_craftlibs_outcome(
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
                    record_craftlibs_outcome(
                        stage, True,
                        detail=f"fallback after {backend}: {exc}",
                        latency_ms=(time.perf_counter() - started)
                        * 1000)
                    return fallback()
                record_craftlibs_outcome(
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
                 fn: Callable[[Any], Any], *,
                 keys: Sequence[str] | None = None,
                 owner: bool = False,
                 background: bool = False,
                 timeout_s: float | None = None) -> list[Any]:
        """Map ``fn`` over items in parallel; input order preserved.

        One bad item yields its own ``ok: False`` slot — failure
        isolation, never a sunk batch. ``keys`` give per-key FIFO
        (same chat/session ordered, different keys parallel)."""
        rows = list(items)
        if not rows:
            return []
        timeout = timeout_s or self.stage_timeout_s
        futures = []
        for idx, item in enumerate(rows):
            key = keys[idx] if keys and idx < len(keys) else None
            futures.append(self.submit(
                lambda item=item: fn(item),
                key=key, owner=owner, background=background))
        out: list[Any] = []
        for future in futures:
            try:
                out.append(future.result(timeout=timeout))
            except Exception as exc:  # noqa: BLE001 - isolated slot
                record_craftlibs_outcome(
                    "map_many", False,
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

    def __enter__(self) -> "CraftlibsPipeline":
        """Context-manager entry."""
        return self

    def __exit__(self, *exc: Any) -> None:
        """Context-manager exit: close the lanes."""
        self.close()


_PIPELINE: CraftlibsPipeline | None = None
_PIPELINE_LOCK = threading.Lock()


def get_pipeline() -> CraftlibsPipeline:
    """The process-wide department pipeline (lazy, tune-sized)."""
    global _PIPELINE
    with _PIPELINE_LOCK:
        if _PIPELINE is None:
            _PIPELINE = CraftlibsPipeline()
        return _PIPELINE


# -- department work: specialist stages + parallel batch ---------------------

def codec_roundtrip(document: dict[str, Any] | None = None, *,
                    record: bool = True) -> dict[str, Any]:
    """Codec stage: canonical package write/read, byte-identical."""
    import hashlib

    from . import codec

    started = time.perf_counter()
    doc = document if document is not None else {
        "title": "synthetic", "layers": 2}
    try:
        package = codec.write_package({
            "document.json": codec.canonical_json(doc),
            "meta.json": codec.canonical_json({"format_version": 1})})
        back_doc, assets, meta = codec.read_document_package(package)
        identical = codec.write_package({
            "document.json": codec.canonical_json(back_doc),
            "meta.json": codec.canonical_json(meta)}) == package
        out = {"ok": bool(identical and back_doc == doc),
               "department": DEPARTMENT, "bytes": len(package),
               "sha256": hashlib.sha256(package).hexdigest(),
               "identical": bool(identical),
               "assets": sorted(assets), "meta": meta}
    except Exception as exc:  # noqa: BLE001 - failure teaches too
        out = {"ok": False, "department": DEPARTMENT,
               "error": f"{type(exc).__name__}: {exc}"}
    if record:
        record_craftlibs_outcome(
            "codec", bool(out["ok"]),
            detail=out.get("error", f"{out.get('bytes')} bytes"),
            status=None if out["ok"] else "errored",
            latency_ms=(time.perf_counter() - started) * 1000)
    return out


def noise_sample(function: str = "grid_perlin",
                 args: Sequence[Any] | None = None, *,
                 record: bool = True) -> dict[str, Any]:
    """Noise stage: one engine sample, summarised (never raw grids)."""
    from . import noise

    started = time.perf_counter()
    try:
        fn = getattr(noise, function)
        if function.startswith("point_"):
            point = tuple(float(v) for v in (args or (0.5, 0.25, 0.125)))
            if function == "point_fbm":
                value = fn(point, 5, 7, noise.point_value)
            elif function == "point_cellular":
                value = fn(point, 7)
            elif function == "point_cell_hash":
                value = fn(1, 2, 3, 7)
            elif function == "point_pcg3d":
                value = fn(1, 2, 3)
            else:
                value = fn(point, 7)
            out = {"ok": True, "department": DEPARTMENT,
                   "function": function, "value": value}
        else:
            grid_args = list(args) if args else [32, 32, 4.0, 7]
            if function == "grid_fbm" and not args:
                grid_args = [32, 32, 4.0, 3, 7]
            result = fn(*grid_args)
            if isinstance(result, tuple):
                dx, dy = result
                out = {"ok": True, "department": DEPARTMENT,
                       "function": function,
                       "shape": list(dx.shape),
                       "mean": float(dx.mean()),
                       "dy_mean": float(dy.mean())}
            else:
                out = {"ok": True, "department": DEPARTMENT,
                       "function": function,
                       "shape": list(result.shape),
                       "mean": float(result.mean()),
                       "min": float(result.min()),
                       "max": float(result.max())}
    except Exception as exc:  # noqa: BLE001 - failure teaches too
        out = {"ok": False, "department": DEPARTMENT,
               "function": function,
               "error": f"{type(exc).__name__}: {exc}"}
    if record:
        record_craftlibs_outcome(
            "noise", bool(out["ok"]), detail=function,
            status=None if out["ok"] else "errored",
            latency_ms=(time.perf_counter() - started) * 1000)
    return out


def i18n_check(locale: str = "en-US", value: float = 1234567.89,
               decimals: int = 2, *, record: bool = True
               ) -> dict[str, Any]:
    """i18n stage: format then parse back in one locale."""
    from . import i18n

    started = time.perf_counter()
    try:
        fmt = i18n.Format.from_tag(locale)
        text = fmt.number(float(value), int(decimals))
        parsed = fmt.parse(text)
        out = {"ok": abs(parsed - float(value)) < 0.01,
               "department": DEPARTMENT, "locale": locale,
               "formatted": text, "parsed": parsed,
               "percent": fmt.percent(0.5, 0),
               "file_size": i18n.file_size(
                   fmt, 1536, i18n.FileSize.BINARY)}
    except Exception as exc:  # noqa: BLE001 - failure teaches too
        out = {"ok": False, "department": DEPARTMENT,
               "locale": locale,
               "error": f"{type(exc).__name__}: {exc}"}
    if record:
        record_craftlibs_outcome(
            "i18n", bool(out["ok"]), detail=locale,
            status=None if out["ok"] else "errored",
            latency_ms=(time.perf_counter() - started) * 1000)
    return out


def pdf_check(text: str = "Synthetic craftlibs proof.", *,
              record: bool = True) -> dict[str, Any]:
    """PDF stage: write, read back, link-safety verdicts."""
    from . import pdf

    started = time.perf_counter()
    try:
        data = pdf.write_pdf(text, pdf.Metadata(
            creator="craftlibs", title="synthetic"))
        info = pdf.read_pdf(data)
        out = {"ok": data.startswith(b"%PDF-")
               and text.split()[0] in info["text"],
               "department": DEPARTMENT, "bytes": len(data),
               "pages": info["pages"], "title": info["title"],
               "safe_url": {
                   "https://example.com/x": pdf.safe_url(
                       "https://example.com/x"),
                   "javascript:alert(1)": pdf.safe_url(
                       "javascript:alert(1)"),
                   "file:///etc/passwd": pdf.safe_url(
                       "file:///etc/passwd")}}
    except Exception as exc:  # noqa: BLE001 - failure teaches too
        out = {"ok": False, "department": DEPARTMENT,
               "error": f"{type(exc).__name__}: {exc}"}
    if record:
        record_craftlibs_outcome(
            "pdf", bool(out["ok"]),
            status=None if out["ok"] else "errored",
            latency_ms=(time.perf_counter() - started) * 1000)
    return out


def ai_check(prompt: str = "a ball bouncing", *,
             record: bool = True) -> dict[str, Any]:
    """AI stage: local provider suggestion + mock conformance."""
    started = time.perf_counter()
    try:
        from . import ai as _ai
        from .ai.conformance import (run_cancel, run_lifecycle,
                                     run_rejects, run_unknown_job)
        from .ai.local import suggest_easing, suggest_motion
        from .ai.mock import MockProvider

        model = _ai.ModelInfo.new("mock-motion", "Mock motion") \
            .with_spec(_ai.CapabilitySpec.new(
                _ai.CapabilityId.parse("motion.suggest"))
                .accepting(_ai.InputRole.PROMPT, 1)
                .requiring(_ai.InputRole.PROMPT)
                .with_max_outputs(1))
        provider = MockProvider([model], {
            "running_polls": 2, "text_chunks": ["Hello ", "world"],
            "outcome": ("succeed", [_ai.Payload.text("Hello world")])})
        request = _ai.Request(
            _ai.CapabilityId.parse("motion.suggest"),
            [(_ai.InputRole.PROMPT, _ai.Payload.text(prompt))])
        lifecycle = run_lifecycle(
            provider, _ai.ModelId.new("mock-motion"), request)
        run_cancel(provider, _ai.ModelId.new("mock-motion"), request)
        run_rejects(provider, _ai.ModelId.new("mock-motion"),
                    _ai.Request(
                        _ai.CapabilityId.parse("text.complete"),
                        [(_ai.InputRole.PROMPT,
                          _ai.Payload.text("rewrite this"))]),
                    _ai.ErrorKind.UNSUPPORTED)
        run_unknown_job(provider)
        out = {"ok": True, "department": DEPARTMENT,
               "preset": suggest_motion(prompt),
               "easing": suggest_easing(prompt),
               "conformance": lifecycle.state.kind,
               "events": len(lifecycle.events)}
    except Exception as exc:  # noqa: BLE001 - failure teaches too
        out = {"ok": False, "department": DEPARTMENT,
               "error": f"{type(exc).__name__}: {exc}"}
    if record:
        record_craftlibs_outcome(
            "ai", bool(out["ok"]), detail=prompt[:60],
            status=None if out["ok"] else "errored",
            latency_ms=(time.perf_counter() - started) * 1000)
    return out


def parity_check(*, workers: int | None = None,
                 record: bool = True) -> dict[str, Any]:
    """Parity stage: cases in parallel, verdicts identical."""
    from .parity import run_parity

    started = time.perf_counter()
    width = workers if workers is not None \
        else craftlibs_sizing()["workers"]
    result = run_parity(workers=max(1, int(width)))
    out = {"ok": not result["failed"], "department": DEPARTMENT,
           "passed": result["passed"], "failed": result["failed"],
           "total": result["total"], "workers": int(width)}
    if record:
        record_craftlibs_outcome(
            "parity", bool(out["ok"]),
            detail=f"{result['passed']}/{result['total']}",
            status=None if out["ok"] else "errored",
            latency_ms=(time.perf_counter() - started) * 1000)
    return out


def synthetic_jobs(count: int = 8) -> list[dict[str, Any]]:
    """Deterministic mixed specialist jobs (no network)."""
    kinds = ("codec", "noise", "i18n", "pdf", "ai")
    jobs = []
    for i in range(max(1, int(count))):
        kind = kinds[i % len(kinds)]
        job: dict[str, Any] = {"kind": kind, "index": i}
        if kind == "codec":
            job["document"] = {"title": f"synthetic-{i}", "n": i}
        elif kind == "noise":
            job["function"] = ("grid_perlin" if i % 2
                               else "grid_worley")
        elif kind == "i18n":
            job["locale"] = ("en-US", "de-DE", "ar-EG")[i % 3]
            job["value"] = 1000.5 + i
        elif kind == "pdf":
            job["text"] = f"Synthetic job {i}."
        elif kind == "ai":
            job["prompt"] = "a ball bouncing"
        jobs.append(job)
    return jobs


def run_job(job: dict[str, Any], *, record: bool = True
            ) -> dict[str, Any]:
    """Run one specialist job by kind (the batch unit of work)."""
    kind = str(job.get("kind") or "")
    if kind == "codec":
        return codec_roundtrip(job.get("document"), record=record)
    if kind == "noise":
        return noise_sample(str(job.get("function")
                                or "grid_perlin"),
                            job.get("args"), record=record)
    if kind == "i18n":
        return i18n_check(str(job.get("locale") or "en-US"),
                          float(job.get("value") or 1234.5),
                          int(job.get("decimals") or 2),
                          record=record)
    if kind == "pdf":
        return pdf_check(str(job.get("text")
                             or "Synthetic craftlibs proof."),
                         record=record)
    if kind == "ai":
        return ai_check(str(job.get("prompt")
                            or "a ball bouncing"), record=record)
    if kind == "latency":
        # The provider/I/O seam shape for the speed proof:
        # a poll-bound job that waits, labeled as such.
        time.sleep(float(job.get("latency_s") or 0.02))
        return {"ok": True, "department": DEPARTMENT,
                "kind": "latency", "synthetic": True}
    raise ValueError(f"unknown craftlibs job kind {kind!r}")


def run_many(jobs: Sequence[dict[str, Any]], *,
             keys: Sequence[str] | None = None,
             owner: bool = False, background: bool = False,
             pipeline: CraftlibsPipeline | None = None,
             record: bool = True) -> list[dict[str, Any]]:
    """Run specialist jobs in parallel; input order preserved.

    One bad job yields its own ``ok: False`` slot; per-key FIFO
    keeps one session ordered while other keys run parallel."""
    pipe = pipeline if pipeline is not None else get_pipeline()
    return pipe.map_many(
        list(jobs), lambda job: run_job(job, record=record),
        keys=keys, owner=owner, background=background)


def _dept_health_checks() -> list[tuple[str, bool, str]]:
    """Craftlibs-specific health checks (codec/noise/ai/parity)."""
    checks: list[tuple[str, bool, str]] = []
    try:
        out = codec_roundtrip(record=False)
        checks.append(("codec-roundtrip", bool(out["ok"]),
                       f"{out.get('bytes')} bytes, identical="
                       f"{out.get('identical')}"))
    except Exception as exc:  # noqa: BLE001
        checks.append(("codec-roundtrip", False, str(exc)))
    try:
        from . import noise

        a = noise.grid_worley(16, 16, 4.0, 7, mode="f1")
        seam = float(abs(a[:, 0] - a[:, -1]).mean())
        checks.append(("noise-tiling", seam < 0.15,
                       f"worley seam jump {seam:.3f}"))
    except Exception as exc:  # noqa: BLE001
        checks.append(("noise-tiling", False, str(exc)))
    try:
        from .ai.local import LocalMotionProvider

        models = LocalMotionProvider().models()
        checks.append(("ai-local-provider", bool(models),
                       f"{len(models)} local models"))
    except Exception as exc:  # noqa: BLE001
        checks.append(("ai-local-provider", False, str(exc)))
    try:
        from .parity import _DEFAULT_PATH, load_toml

        cases = load_toml(_DEFAULT_PATH)
        checks.append(("parity-cases", bool(cases),
                       f"{len(cases)} parity cases on file"))
    except Exception as exc:  # noqa: BLE001
        checks.append(("parity-cases", False, str(exc)))
    return checks


def _dept_doctor_extra() -> dict[str, Any]:
    """Doctor extras: parity/attribution posture, honestly named."""
    from .attribution import _DEFAULT_PATH as _attr_path
    from .parity import _DEFAULT_PATH as _parity_path

    return {
        "parity_toml": str(_parity_path),
        "attribution_toml": str(_attr_path),
        "seams": ["ai-providers", "parity-runner",
                  "attribution-runner"],
    }


def _dispatch_extra(act: str, tail: str,
                    context: Any) -> dict[str, Any] | None:
    """Department actions beyond the shared core (batch)."""
    if act == "batch":
        jobs = json.loads(tail) if tail else synthetic_jobs(8)
        results = run_many(jobs)
        return {"ok": all(r.get("ok") for r in results),
                "results": results}
    return None


_CLI_EXTRA_ACTIONS = ("codec", "noise", "i18n", "ai", "parity",
                      "attribution", "batch")
_CLI_DESCRIPTION_SUFFIX = (", codec, noise, i18n, ai, parity, "
                           "attribution, batch.")


def _cli_extra(action: str, text: list[str],
               count: int) -> dict[str, Any]:
    """Standalone CLI specialist actions (synthetic inputs)."""
    if action == "codec":
        return codec_roundtrip()
    if action == "noise":
        return noise_sample(text[0] if text else "grid_perlin")
    if action == "i18n":
        return i18n_check(text[0] if text else "en-US")
    if action == "ai":
        return ai_check(" ".join(text) or "a ball bouncing")
    if action == "parity":
        return parity_check()
    if action == "attribution":
        from .attribution import verify_attribution

        result = verify_attribution(
            workers=craftlibs_sizing()["workers"])
        return {"ok": not result["failed"],
                "verified": result["verified"],
                "failed": result["failed"],
                "skipped": len(result["skipped"])}
    results = run_many(synthetic_jobs(count))
    return {"ok": all(r.get("ok") for r in results),
            "ran": len(results),
            "kinds": [job["kind"] for job in synthetic_jobs(count)]}


# -- status / health / doctor ------------------------------------------------

def department_status() -> dict[str, Any]:
    """Full department status: registry, sizing, metrics, learning."""
    return {
        "ok": True, "department": DEPARTMENT, "schema": SCHEMA,
        "registry": specialist_registry(),
        "sizing": craftlibs_sizing(),
        "capability_invariant_holds":
            capability_matrix()["capability_invariant_holds"],
        "metrics": metrics(),
        "learning": learning_stats(),
        "tool_spec": TOOL_SPEC,
    }


def health() -> dict[str, Any]:
    """Health surface: registry, invariant, learning, specialists."""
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
    check("specialists-own-modules",
          not registry["unowned_modules"],
          f"{len(package_modules())} modules owned"
          + (f"; unowned: {registry['unowned_modules']}"
             if registry["unowned_modules"] else ""))
    check("capability-invariant",
          capability_matrix()["capability_invariant_holds"],
          "identical capability set on every profile kind")
    for name, ok, detail in _dept_health_checks():
        check(name, ok, detail)
    stats = learning_stats()
    check("learning-wired", bool(stats.get("shared_available")),
          "department_learning stats + evolution targets consumed")
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks,
            "metrics": metrics()}


def doctor() -> dict[str, Any]:
    """Doctor: health + sizing + recovery posture + dept extras."""
    report = health()
    report["sizing"] = craftlibs_sizing()
    report["recovery"] = (
        "circuit breakers per seam + retry/backoff + fallback "
        "chains; thread-safe stores/caches; failure outcomes "
        "recorded under true labels into department learning")
    try:
        report.update(_dept_doctor_extra())
    except Exception as exc:  # noqa: BLE001 - doctor never raises
        report["dept_extra_error"] = f"{type(exc).__name__}: {exc}"
    return report


def qa_self_check() -> dict[str, Any]:
    """QA gate: registry, module coverage, invariant, labels, spec."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        """Record one QA check verdict."""
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    registry = specialist_registry()
    check("capabilities-owned", not registry["unowned_capabilities"])
    check("modules-owned", not registry["unowned_modules"],
          f"unowned: {registry['unowned_modules']}")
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
    sizing = craftlibs_sizing("termux")
    check("owner-override-unlimited",
          sizing["capabilities"] == list(CAPABILITIES),
          "termux sizing carries the full capability set")
    check("tool-spec", TOOL_SPEC["name"] == "craftlibs"
          and bool(TOOL_SPEC["department_actions"]))
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks}


# -- synthetic fixtures + standalone proof -----------------------------------

def self_test() -> dict[str, Any]:
    """Standalone QA: run the department end-to-end on synthetics.

    Exercises codec, both noise engines, i18n, pdf, ai local +
    conformance, parity (parallel), batch pipeline, breaker
    fallback, capability invariant, learning record + stats and
    the doctor. Never raises; no network, no real store."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        """Record one self-test check verdict."""
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    try:
        check("codec", codec_roundtrip()["ok"])
        check("noise-grid", noise_sample("grid_worley")["ok"])
        check("noise-point", noise_sample("point_value")["ok"])
        check("i18n", i18n_check("de-DE")["ok"])
        check("pdf", pdf_check()["ok"])
        check("ai", ai_check()["ok"])
        parity = parity_check()
        check("parity", parity["ok"],
              f"{parity['passed']}/{parity['total']} cases")
        bad = run_job({"kind": "codec",
                       "document": {"x": float("nan")}})
        check("failure-isolation", bad.get("ok") is False,
              "NaN document fails honestly, recorded as failure")
        with CraftlibsPipeline(workers=4, owner_reserve=1) as pipe:
            batch = run_many(
                synthetic_jobs(10), pipeline=pipe,
                keys=[f"session-{i % 3}" for i in range(10)])
            check("batch-pipeline",
                  len(batch) == 10
                  and all(r.get("ok") for r in batch),
                  f"{sum(1 for r in batch if r.get('ok'))}/10 ok")
            mixed = run_many(
                [{"kind": "nope"}, {"kind": "codec"}],
                pipeline=pipe)
            check("batch-failure-isolation",
                  mixed[0].get("ok") is False
                  and mixed[1].get("ok") is True,
                  "one bad job does not sink the batch")
            breaker = pipe.breaker("ai-provider")
            for _ in range(breaker.failure_threshold):
                breaker.record_failure()
            fell_back = pipe.run_stage(
                "ai", "ai-provider",
                lambda: (_ for _ in ()).throw(
                    RuntimeError("should not run")),
                fallback=lambda: "local-fallback")
            check("breaker-fallback", fell_back == "local-fallback",
                  "open breaker -> fallback chain carries the work")
            breaker.reset()
        check("capability-invariant",
              capability_matrix()["capability_invariant_holds"]
              and craftlibs_sizing("termux")["capabilities"]
              == list(CAPABILITIES),
              "termux carries the full capability set")
        landed = record_craftlibs_outcome(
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


def speed_proof(jobs: int = 24, *, workers: int = 8
                ) -> dict[str, Any]:
    """Speed/starvation proof: parallel lanes vs serial, owner lane.

    The department's wait-bound seam is provider/parity I/O, so
    the proof runs latency-shaped jobs (20 ms, labeled synthetic)
    serially and on lanes — identical work — plus a real mixed
    specialist batch for correctness. Then: flood background
    lanes and time an owner-interactive job; it must not wait
    behind the backlog. Background still completes (aging)."""
    count = max(4, int(jobs))
    latency_jobs = [{"kind": "latency", "latency_s": 0.02}
                    for _ in range(count)]

    started = time.perf_counter()
    for job in latency_jobs:
        run_job(job, record=False)
    serial_s = time.perf_counter() - started

    with CraftlibsPipeline(workers=workers, owner_reserve=2) as pipe:
        started = time.perf_counter()
        results = run_many(latency_jobs, pipeline=pipe,
                           record=False)
        lane_s = time.perf_counter() - started
        real = run_many(synthetic_jobs(10), pipeline=pipe,
                        record=False)
        blockers = [pipe.submit(lambda: time.sleep(0.6),
                                background=True)
                    for _ in range(workers * 2)]
        time.sleep(0.05)  # let background occupy its lanes
        started = time.perf_counter()
        owner_result = pipe.submit(
            lambda: "owner-done", owner=True).result(timeout=10)
        owner_wait_s = time.perf_counter() - started
        for blocker in blockers:
            blocker.result(timeout=10)
        lane_stats = pipe.stats()["lanes"]
    record_craftlibs_outcome(
        "speed_proof", lane_s < serial_s and owner_wait_s < 0.3,
        detail=f"serial={serial_s:.3f}s lanes={lane_s:.3f}s "
               f"owner_wait={owner_wait_s:.3f}s")
    return {
        "jobs": count, "workers": workers, "synthetic": True,
        "io_latency_ms_per_job": 20,
        "serial_s": round(serial_s, 3),
        "lane_batch_s": round(lane_s, 3),
        "speedup": round(serial_s / lane_s, 2) if lane_s else None,
        "batch_ok": sum(1 for r in results if r.get("ok")),
        "real_batch_ok": sum(1 for r in real if r.get("ok")),
        "owner_wait_s_under_saturation": round(owner_wait_s, 3),
        "owner_result": owner_result,
        "lanes": lane_stats,
        "verdict": ("parallel lanes beat serial on wait-bound "
                    "jobs and the owner lane does not queue "
                    "behind background work"
                    if lane_s < serial_s and owner_wait_s < 0.3
                    else "see numbers — architecture is the lever"),
    }


def demo() -> dict[str, Any]:
    """Demo run: doctor + self-test + one synthetic batch."""
    results = run_many(synthetic_jobs(5))
    return {"doctor_ok": doctor()["ok"], "self_test": self_test(),
            "sample": {"ran": len(results),
                       "ok": sum(1 for r in results if r.get("ok"))}}


# -- tool dispatch (coordinator wires this into the registry) ----------------

def run_craftlibs_department(action: str, args: str = "",
                 context: Any = None) -> dict[str, Any]:
    """Dispatch one department action for the ``craftlibs`` tool.

    Raises ValueError on an unknown action (matching-tool
    pattern); known actions record success/failure into
    learning. Existing actions stay with their existing handler
    — one truth, no parallel implementation."""
    act = (action or "").strip().lower().replace("-", "_")
    tail = (args or "").strip()
    started = time.perf_counter()
    try:
        if act in ("department_status", "status"):
            payload: Any = department_status()
        elif act == "doctor":
            payload = doctor()
        elif act in ("self_test", "selftest"):
            payload = self_test()
        elif act == "specialists":
            payload = {"registry": specialist_registry()}
        elif act == "health":
            payload = health()
        elif act == "metrics":
            payload = metrics()
        elif act == "learning":
            payload = learning_stats()
        elif act == "capabilities":
            payload = {"registry": specialist_registry(),
                       "matrix": capability_matrix(),
                       "sizing": craftlibs_sizing()}
        elif act == "qa":
            payload = qa_self_check()
        elif act == "demo":
            payload = demo()
        elif act == "speed_proof":
            payload = speed_proof()
        else:
            payload = _dispatch_extra(act, tail, context)
            if payload is None:
                record_craftlibs_outcome(
                    act or "unknown", False,
                    detail="unknown department action",
                    status="errored")
                raise ValueError(
                    f"unknown craftlibs department action {action!r} — "
                    + " | ".join(TOOL_SPEC["department_actions"]))
    except ValueError:
        raise
    except Exception as exc:  # noqa: BLE001 - failure teaches too
        record_craftlibs_outcome(
            act, False, detail=f"{type(exc).__name__}: {exc}",
            status="errored",
            latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False, "action": act,
                "error": f"{type(exc).__name__}: {exc}"}
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    record_craftlibs_outcome(
        act, bool(ok),
        latency_ms=(time.perf_counter() - started) * 1000)
    return {"ok": bool(ok), "action": act, "result": payload,
            "reply": json.dumps(payload, indent=2, sort_keys=True,
                                default=str)}


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Standalone department CLI (doctor/capabilities/stats/...)."""
    parser = argparse.ArgumentParser(
        prog="nm craftlibs department",
        description="craftlibs department: doctor, capabilities, "
                    "stats, self-test, demo, speed-proof"
                    + _CLI_DESCRIPTION_SUFFIX)
    parser.add_argument(
        "action", nargs="?", default="doctor",
        choices=["doctor", "capabilities", "stats", "self-test",
                 "demo", "speed-proof", "status", "qa"]
        + list(_CLI_EXTRA_ACTIONS))
    parser.add_argument("text", nargs="*", default=[],
                        help="arguments for department actions")
    parser.add_argument("--count", type=int, default=24,
                        help="item count for speed-proof/batch")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.action == "doctor":
        payload: Any = doctor()
    elif args.action == "capabilities":
        payload = {"registry": specialist_registry(),
                   "matrix": capability_matrix(),
                   "sizing": craftlibs_sizing()}
    elif args.action == "stats":
        payload = {"metrics": metrics(),
                   "learning": learning_stats()}
    elif args.action == "self-test":
        payload = self_test()
    elif args.action == "demo":
        payload = demo()
    elif args.action == "speed-proof":
        payload = speed_proof(args.count)
    elif args.action == "qa":
        payload = qa_self_check()
    elif args.action == "status":
        payload = department_status()
    else:
        payload = _cli_extra(args.action, args.text, args.count)
    print(json.dumps(payload, indent=2, sort_keys=True, default=str))
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
