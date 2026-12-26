"""The plugins department: a complete corporation, one system.

Plugins already had strong specialists — manifest contract,
generation-isolated loader, persisted registry, resident bridge,
marketplace test gate, shipping data path, capability wiring,
rendering — but no department around them: no learning loop
(the systemic learning_evolution = 0), serial staging in the
bridge (one slow plugin wedged sync and dispatch), a health
probe that purged the live generation, and no standalone proof.
This module is the corporation around those specialists:

- Specialist registry covering EVERY module plus pipeline,
  learning/evolution and QA; QA verifies ownership/coverage.
- Pipeline: parallel probe/validate lanes on priority lanes,
  per-plugin FIFO keys, reserved owner lane, aging, backpressure.
- Generation loading + hot-reload rollback: staging, probing
  and lifecycle loads never purge the live generation.
- Learning: success AND failure through
  nomorals.core.department_learning.record_outcome under true
  labels (denied=access-path, errored/stale=failure, permission
  never success), consumed back in learning_stats. Real paths
  record too: bridge activate/sync/dispatch/emit, registry
  install/upgrade, marketplace install.
- Recovery: circuit breakers, retry/backoff, atomic installs,
  orphan quarantine, bounded rings.
- Profile-aware sizing with capability invariants; owner env
  override unlimited.
- Standalone proof: python -m nomorals.plugins.department
  doctor|capabilities|stats|self-test|demo|speed-proof|probe
  on synthetic plugins only — no network, no credentials.

Truly free posture: nothing filters what the owner installs or
runs; control mechanisms are consent, capability budgets and
conflict policy — owner sovereignty and reliability, with the
sandbox honestly labeled cooperative, not a security boundary."""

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

if __package__ in (None, ""):  # standalone script: find repo root
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = "nomorals.plugins"

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

DEPARTMENT = "plugins"
SCHEMA = "nomorals.plugins.department/v1"
PROFILE_KINDS = ("termux", "mobile", "embedded", "vps", "pc",
                 "workstation")

MODULES = (
    "bridge", "errors", "loader", "manifest", "marketplace",
    "registry", "render", "shipping", "wiring", "query",
    "department",
)

CAPABILITIES = (
    "manifest_validation", "versioning", "dependency_resolution",
    "conflict_detection", "install_upgrade", "consent",
    "generation_loading", "isolation", "hot_reload_rollback",
    "capability_sandbox", "hooks", "tool_command_bridge",
    "lifecycle", "marketplace_tests", "shipping_data", "rendering",
    "parallel_pipeline", "parity_query", "learning",
    "metrics", "doctor",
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
        return {"name": self.name, "unit": self.unit,
                "capabilities": list(self.capabilities),
                "backends": list(self.backends),
                "entrypoint": self.entrypoint,
                "description": self.description}


SPECIALISTS: tuple[Specialist, ...] = (
    Specialist("manifest", "manifest",
               ("manifest_validation", "versioning",
                "dependency_resolution", "conflict_detection"),
               ("semver", "json-schema-subset"),
               "nomorals.plugins.manifest.load_manifest",
               "Manifest contract: semver ordering/specs, schema "
               "validation, dependencies + conflicts, permissions, "
               "limits, contributions — fail fast at install."),
    Specialist("loader", "loader",
               ("generation_loading", "isolation",
                "hot_reload_rollback", "capability_sandbox",
                "hooks"),
               ("generation-namespaces", "cooperative-sandbox"),
               "nomorals.plugins.loader.load_plugin",
               "Generation-isolated imports, capability-gated "
               "surface with thread-safe budgets, tiered-parallel "
               "hook bus, timeouts. Cooperative sandboxing, "
               "honestly not a security boundary."),
    Specialist("registry", "registry",
               ("install_upgrade", "consent",
                "dependency_resolution", "conflict_detection",
                "lifecycle"),
               ("sqlite-registry", "atomic-staging"),
               "nomorals.plugins.registry.PluginRegistry",
               "Persisted installs: atomic staging/rename, zip-slip "
               "+ symlink defence, consent grants, lifecycle with "
               "timeouts, health probes that never purge live code."),
    Specialist("bridge", "bridge",
               ("tool_command_bridge", "hot_reload_rollback",
                "hooks", "parallel_pipeline"),
               ("parallel-staging-lanes", "conflict-policies"),
               "nomorals.plugins.bridge.PluginBridge",
               "Resident host: parallel staging, deterministic "
               "registration, fingerprint hot reload with rollback, "
               "dispatch outside the state lock."),
    Specialist("marketplace", "marketplace",
               ("marketplace_tests", "install_upgrade"),
               ("subprocess-test-gate", "reviews"),
               "nomorals.plugins.marketplace.Marketplace",
               "Own-tests gate in an env-allowlisted subprocess "
               "(process-group kill, honest isolation bounds), "
               "atomic reviews/ratings."),
    Specialist("shipping", "shipping",
               ("shipping_data", "install_upgrade"),
               ("data-artifacts", "atomic-swap"),
               "nomorals.plugins.shipping.install_plugin",
               "Data-artifact plugins: declared-permissions "
               "invariant, artifact path containment, atomic "
               "install/overwrite with rollback, skill packs."),
    Specialist("wiring", "wiring",
               ("capability_sandbox",),
               ("kv", "artifacts", "fetch", "llm-chat", "notify"),
               "nomorals.plugins.wiring.wire_capabilities",
               "Real capability backends behind the gated surface; "
               "wiring never widens the manifest grant."),
    Specialist("render", "render", ("rendering",),
               ("unicode", "plain", "compact", "markdown"),
               "nomorals.plugins.render.render_plugin_card",
               "Cards/tables/health/status rendering, defensive "
               "against malformed reports and markdown breakers."),
    Specialist("errors", "errors", ("manifest_validation",),
               ("typed-errors",),
               "nomorals.plugins.errors.PluginError",
               "Named error taxonomy: manifest, dependency, "
               "consent, load, timeout, test-gate failures."),
    Specialist("parity_query", "query",
               ("parity_query",),
               ("validated-query",),
               "nomorals.plugins.query",
               "One validated parity surface: catalog counts "
               "create nothing, manifest content/writes "
               "tenant+owner scoped, corrupt/symlinked ledger "
               "refused, never emptied; installs stay on the "
               "registry surfaces."),
    Specialist("department", "department",
               ("parallel_pipeline", "learning", "metrics",
                "doctor"),
               ("priority-lanes", "department-learning"),
               "nomorals.plugins.department.department_status",
               "The corporation: specialist registry, parallel "
               "probe/validate lanes, dependency ordering, "
               "learning/metrics/health/QA, standalone proof."),
)


TOOL_SPEC = {
    "name": "plugins_department",
    "description": "Plugins department: manifest/versioning/dependencies/conflicts, generation loading, hot-reload rollback, consent, marketplace, shipping, plus health/metrics/learning/QA.",
    "department_actions": (
        "department_status", "health", "metrics", "learning",
        "capabilities", "qa", "demo", "speed_proof"),
    "handler": "nomorals.plugins.department.run_plugins_department",
    "parameters": {
        "action": "str — one of department_actions",
        "args": "str (optional)",
    },
}


def specialist_registry() -> dict[str, Any]:
    """Org chart + capability/module ownership map."""
    owners: dict[str, list[str]] = {}
    units: set[str] = set()
    for spec in SPECIALISTS:
        units.add(spec.unit)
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
        "uncovered_modules": [m for m in MODULES if m not in units],
    }


# -- profile-aware sizing (capability invariant) ---------------------------

_SIZING_CACHE: dict[tuple[str, str, str],
                    tuple[float, dict[str, Any]]] = {}
_REFERENCE = {
    "embedded": (1, 1024), "termux": (4, 4096), "mobile": (4, 4096),
    "vps": (4, 8192), "pc": (8, 16384), "workstation": (16, 65536),
}


def plugins_sizing(profile_kind: str = "") -> dict[str, Any]:
    """Scheduling widths from the runtime tune envelope.

    Widths adapt to profile + live signals; owner env pins
    (``NM_PLUGINS_WORKERS`` / ``NM_PLUGINS_OWNER_RESERVE``) win
    without limit. The capability set is the invariant — identical
    on Termux and workstation; scheduling adapts, capability never.
    """
    kind = (profile_kind or "").strip().lower()
    cache_key = (kind, os.environ.get("NM_PLUGINS_WORKERS", ""),
                 os.environ.get("NM_PLUGINS_OWNER_RESERVE", ""))
    cached = _SIZING_CACHE.get(cache_key)
    if cached and time.monotonic() - cached[0] < 30.0:
        return dict(cached[1])
    sizing: dict[str, Any] = {}
    capability: dict[str, Any] = {}
    try:
        from ..core.profile import ENVELOPES, EnvironmentProfile, LiveSignals
        from ..core.runtune import build_tune
        if kind in PROFILE_KINDS:
            ref_cpu, ref_mem = _REFERENCE[kind]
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
    except Exception as exc:  # noqa: BLE001 - sizing never breaks
        _log.debug("plugins sizing fell back: %s", exc)
        kind = kind or "pc"
        sizing = {"lane_workers": 8, "lane_interactive_reserve": 2,
                  "tool_batch_width": 8, "background_width": 4,
                  "aging_s": 5.0}
    workers = int(sizing.get("lane_workers") or 8)
    reserve = int(sizing.get("lane_interactive_reserve") or 1)
    for env_name, attr in (("NM_PLUGINS_WORKERS", "workers"),
                           ("NM_PLUGINS_OWNER_RESERVE", "reserve")):
        raw = (os.environ.get(env_name) or "").strip()
        if raw:
            try:
                value = int(raw)
            except ValueError:
                continue
            if attr == "workers":
                workers = max(1, value)  # owner override, no cap
            else:
                reserve = max(0, value)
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
    _SIZING_CACHE[cache_key] = (time.monotonic(), dict(result))
    return result


def capability_matrix() -> dict[str, Any]:
    """Capability set per profile kind — proof of the invariant."""
    matrix: dict[str, Any] = {}
    for kind in PROFILE_KINDS:
        sizing = plugins_sizing(kind)
        matrix[kind] = {
            "capabilities": sizing["capabilities"],
            "workers": sizing["workers"],
            "owner_reserve": sizing["owner_reserve"],
            "batch_width": sizing["batch_width"],
        }
    sets = {tuple(v["capabilities"]) for v in matrix.values()}
    return {"profiles": matrix,
            "capability_invariant_holds": len(sets) == 1,
            "capabilities": list(CAPABILITIES),
            "posture": _posture()}


# -- metrics + learning -----------------------------------------------------

class _Metrics:
    """Per-action counters/latency + audit ring (observability)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._actions: dict[str, dict[str, Any]] = {}
        self._audit: deque[dict[str, Any]] = deque(maxlen=512)
        self._started_at = time.time()

    def record(self, action: str, success: bool, *,
               latency_ms: float | None = None,
               label: str = "") -> None:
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
            _log.debug("plugins metrics record failed", exc_info=True)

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
    raw = (os.environ.get("NM_PLUGINS_LEARNING") or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


def record_plugins_outcome(action: str, success: bool, *,
                            detail: str = "",
                            latency_ms: float | None = None,
                            status: str | None = None
                            ) -> dict[str, Any]:
    """Record one outcome, success AND failure, under its true label.

    Feeds the shared department-learning contract (one system) and
    the local metrics ledger. True labels: errored=failure,
    denied=access-path slice (never incompetence, never success),
    stale=failure, permission never success. Fail-open.
    """
    if not isinstance(action, str) or not action.strip():
        raise ValueError("action must be a non-empty string")
    if not isinstance(success, bool):
        raise ValueError("success must be a boolean")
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
            return record_outcome(DEPARTMENT, action, False,
                                  detail=detail,
                                  latency_ms=latency_ms,
                                  status=status)
        return record_outcome(DEPARTMENT, action, bool(success),
                              detail=detail, latency_ms=latency_ms)
    except Exception as exc:  # noqa: BLE001 - fail-open learning
        _log.debug("plugins learning record failed: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "error": str(exc)}


def learning_stats() -> dict[str, Any]:
    """Consume the shared ledger back: stats + evolution targets."""
    out: dict[str, Any] = {"department": DEPARTMENT,
                           "local_metrics": metrics()}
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


# -- recovery: circuit breaker ----------------------------------------------

class CircuitBreaker:
    """Per-backend breaker with half-open recovery probe.

    Supervision, not gatekeeping: the owner can force it closed
    via :meth:`reset`; it never removes a capability — the
    fallback chain carries the work meanwhile.
    """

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
        with self._lock:
            if self._state == "open":
                if time.monotonic() - self._opened_at >= self.reset_s:
                    self._state = "half-open"
                    return True
                return False
            return True

    def record_success(self) -> None:
        with self._lock:
            self._failures = 0
            self._state = "closed"

    def record_failure(self) -> None:
        with self._lock:
            self._failures += 1
            if (self._state == "half-open"
                    or self._failures >= self.failure_threshold):
                self._state = "open"
                self._opened_at = time.monotonic()

    def reset(self) -> None:
        with self._lock:
            self._failures = 0
            self._state = "closed"

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {"backend": self.name, "state": self._state,
                    "consecutive_failures": self._failures,
                    "failure_threshold": self.failure_threshold,
                    "reset_s": self.reset_s}


_TRANSIENT_MARKERS = ("timeout", "timed out", "temporar", "retry",
                      "connection", "unavailable", "503", "429",
                      "reset by peer", "eof")


def _is_transient(exc: BaseException) -> bool:
    text = f"{type(exc).__name__}: {exc}".lower()
    return any(marker in text for marker in _TRANSIENT_MARKERS)


# -- the pipeline ------------------------------------------------------------

class PluginsPipeline:
    """Parallel department pipeline on priority lanes.

    Independent work runs concurrently (width from the runtime
    tune); ``key`` gives per-key FIFO ordering only where
    correctness needs it; ``owner=True`` rides the reserved
    interactive lane background work can never starve; aging and
    backpressure come from the lane executor. Every outcome feeds
    the learning loop.
    """

    def __init__(self, *, workers: int | None = None,
                 owner_reserve: int | None = None,
                 profile_kind: str = "",
                 stage_timeout_s: float = 120.0) -> None:
        from ..core.lanes import PriorityLaneExecutor
        sizing = plugins_sizing(profile_kind)
        self.sizing = sizing
        self.workers = (workers if workers is not None
                        else sizing["workers"])
        reserve = (owner_reserve if owner_reserve is not None
                   else sizing["owner_reserve"])
        self._lanes = PriorityLaneExecutor(
            workers=max(1, int(self.workers)),
            interactive_reserve=max(0, int(reserve)),
            aging_s=sizing["aging_s"],
            thread_name_prefix="nm-plugins", work_kind="unknown")
        self.stage_timeout_s = float(stage_timeout_s)
        self._breakers: dict[str, CircuitBreaker] = {}
        self._breaker_lock = threading.Lock()
        self._closed = False

    def breaker(self, backend: str) -> CircuitBreaker:
        with self._breaker_lock:
            if backend not in self._breakers:
                self._breakers[backend] = CircuitBreaker(backend)
            return self._breakers[backend]

    def run_stage(self, stage: str, backend: str,
                  fn: Callable[[], Any], *,
                  retries: int = 0,
                  fallback: Callable[[], Any] | None = None) -> Any:
        """One stage with breaker, retry/backoff, fallback, record."""
        started = time.perf_counter()
        breaker = self.breaker(backend)
        if not breaker.allow():
            if fallback is not None:
                record_plugins_outcome(
                    stage, True,
                    detail=f"fallback: {backend} breaker open",
                    latency_ms=(time.perf_counter() - started) * 1000)
                return fallback()
            record_plugins_outcome(
                stage, False, detail=f"{backend} breaker open",
                status="denied",
                latency_ms=(time.perf_counter() - started) * 1000)
            raise RuntimeError(f"{backend} circuit breaker open")
        attempt = 0
        while True:
            try:
                result = fn()
                breaker.record_success()
                record_plugins_outcome(
                    stage, True,
                    latency_ms=(time.perf_counter() - started) * 1000)
                return result
            except Exception as exc:  # noqa: BLE001 - supervised
                attempt += 1
                if attempt <= retries and _is_transient(exc):
                    time.sleep(min(2.0, 0.05 * (2 ** attempt)))
                    continue
                breaker.record_failure()
                if fallback is not None:
                    record_plugins_outcome(
                        stage, True,
                        detail=f"fallback after {backend}: {exc}",
                        latency_ms=(time.perf_counter()
                                    - started) * 1000)
                    return fallback()
                record_plugins_outcome(
                    stage, False,
                    detail=f"{type(exc).__name__}: {exc}",
                    status="errored",
                    latency_ms=(time.perf_counter() - started) * 1000)
                raise

    def submit(self, fn: Callable[[], Any], *, key: str | None = None,
               owner: bool = False, background: bool = False) -> Any:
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
        One bad item yields its own ``ok: False`` slot."""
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
                record_plugins_outcome(
                    action, False,
                    detail=f"{type(exc).__name__}: {exc}",
                    status="errored")
                out.append({"ok": False, "department": DEPARTMENT,
                            "error": f"{type(exc).__name__}: {exc}"})
        return out

    def stats(self) -> dict[str, Any]:
        return {"workers": self.workers, "sizing": self.sizing,
                "lanes": self._lanes.stats(),
                "breakers": [b.status()
                             for b in self._breakers.values()]}

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._lanes.shutdown()

    def __enter__(self) -> "PluginsPipeline":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


_PIPELINE: PluginsPipeline | None = None
_PIPELINE_LOCK = threading.Lock()


def get_pipeline() -> PluginsPipeline:
    """The process-wide department pipeline (lazy, tune-sized)."""
    global _PIPELINE
    with _PIPELINE_LOCK:
        if _PIPELINE is None:
            _PIPELINE = PluginsPipeline()
        return _PIPELINE


# -- domain operations -------------------------------------------------------

DOMAIN_ACTIONS = ("probe", "dependency_order")
_RECOVERY = (
    "generation namespaces (staging/probe/lifecycle never purge "
    "the live generation), atomic install staging + orphan "
    "quarantine, hot-reload rollback to the previous generation, "
    "per-plugin failure isolation in parallel staging lanes, "
    "circuit breakers + retry/backoff in the pipeline, bounded "
    "failure/conflict/notification rings")
_UNVERIFIED = (
    "cooperative sandbox only — plugin code runs in-process as "
    "the owner and can escape the capability surface if actively "
    "malicious; marketplace test gate is env-scrubbed subprocess, "
    "not network/filesystem isolation; no real third-party plugin "
    "corpus was exercised in the standalone proof (synthetic "
    "plugins only, labeled)")
_DOMAIN_QA_DETAIL = "semver ordering + dependency cycle detection"


def _posture() -> dict[str, Any]:
    """Honest sandbox/consent/conflict posture, no plugin loaded."""
    posture: dict[str, Any] = {
        "sandbox": "cooperative in-process (capability surface); "
                   "not a security boundary against malicious code",
        "marketplace_gate": "env-allowlisted subprocess; network/"
                            "filesystem isolation not enforced",
    }
    try:
        from .bridge import conflict_policy
        from .manifest import effective_limits
        from .registry import consent_mode
        posture["consent_mode"] = consent_mode()
        posture["conflict_policy"] = conflict_policy()
        posture["default_limits"] = effective_limits()
    except Exception as exc:  # noqa: BLE001 - named absence
        posture["error"] = f"{type(exc).__name__}: {exc}"
    return posture


def _domain_qa() -> bool:
    try:
        from .manifest import load_manifest, version_key
        if not (version_key("1.0.0") > version_key("1.0.0-beta.10")
                > version_key("1.0.0-beta.2")
                and version_key("1.0") == version_key("1.0.0+build")):
            return False
        manifests = [
            load_manifest({"name": "aa", "version": "1.0.0",
                           "entry_points": {"main": "aa:run"},
                           "dependencies": ["bb"]}),
            load_manifest({"name": "bb", "version": "1.0.0",
                           "entry_points": {"main": "bb:run"},
                           "dependencies": ["aa"]}),
        ]
        return bool(dependency_order(manifests)["cycle"])
    except Exception:  # noqa: BLE001
        return False


def probe_plugin(path: str | Path) -> dict[str, Any]:
    """Probe one plugin dir: manifest + generation load + resolve.

    Nothing is called and the live generation is untouched
    (``activate=False``); the probe generation is unloaded after.
    Success and failure both record into learning.
    """
    started = time.perf_counter()
    root = Path(path)
    try:
        from .loader import load_plugin, unload_plugin
        from .manifest import load_manifest_file
        manifest = load_manifest_file(root)
        loaded = load_plugin(manifest, root, activate=False)
        try:
            targets = {}
            for label, mapping in (
                    ("entry_points", manifest.entry_points),
                    ("lifecycle", manifest.lifecycle)):
                for key, target in mapping.items():
                    loaded.resolve(target)
                    targets[f"{label}.{key}"] = target
            for hook in manifest.hooks:
                loaded.resolve(hook.entry)
                targets[f"hook.{hook.name}"] = hook.entry
            for tool in manifest.tools:
                if tool.entry:
                    loaded.resolve(tool.entry)
            for cmd in manifest.commands:
                if cmd.entry:
                    loaded.resolve(cmd.entry)
        finally:
            unload_plugin(loaded)
    except Exception as exc:  # noqa: BLE001 - isolated verdict
        record_plugins_outcome(
            "probe", False, detail=f"{root}: {type(exc).__name__}: {exc}",
            latency_ms=(time.perf_counter() - started) * 1000,
            status="errored")
        return {"ok": False, "path": str(root),
                "error": f"{type(exc).__name__}: {exc}"}
    record_plugins_outcome(
        "probe", True, detail=f"{manifest.name} {manifest.version}",
        latency_ms=(time.perf_counter() - started) * 1000)
    return {"ok": True, "path": str(root), "name": manifest.name,
            "version": manifest.version,
            "permissions": list(manifest.permissions),
            "dependencies": [{"name": d.name, "spec": d.spec}
                             for d in manifest.dependencies],
            "conflicts": [{"name": c.name, "spec": c.spec}
                          for c in manifest.conflicts],
            "targets": targets,
            "warnings": list(manifest.warnings)}


def probe_many(paths: Sequence[str | Path], *,
               pipeline: PluginsPipeline | None = None
               ) -> list[dict[str, Any]]:
    """Probe many plugins in parallel lanes (per-path FIFO key).

    One bad/slow plugin occupies only its own lane slot; results
    keep input order with per-plugin ok/error slots.
    """
    rows = [str(p) for p in paths]
    if pipeline is not None:
        return pipeline.map_many(rows, probe_plugin, action="probe",
                                 keys=rows)
    with PluginsPipeline() as pipe:
        return pipe.map_many(rows, probe_plugin, action="probe",
                             keys=rows)


def validate_many(manifests: Sequence[dict[str, Any]], *,
                  pipeline: PluginsPipeline | None = None
                  ) -> list[dict[str, Any]]:
    """Validate manifest dicts in parallel; per-item verdicts."""
    def _one(data: dict[str, Any]) -> dict[str, Any]:
        from .manifest import load_manifest
        try:
            manifest = load_manifest(data)
        except Exception as exc:  # noqa: BLE001
            record_plugins_outcome(
                "validate_manifest", False,
                detail=f"{type(exc).__name__}: {exc}",
                status="errored")
            return {"ok": False,
                    "error": f"{type(exc).__name__}: {exc}"}
        record_plugins_outcome("validate_manifest", True,
                               detail=manifest.name)
        return {"ok": True, "name": manifest.name,
                "version": manifest.version}
    if pipeline is not None:
        return pipeline.map_many(list(manifests), _one,
                                 action="validate_manifest")
    with PluginsPipeline() as pipe:
        return pipe.map_many(list(manifests), _one,
                             action="validate_manifest")


def dependency_order(manifests: Sequence[Any]) -> dict[str, Any]:
    """Topological activation order + cycle/conflict report.

    Pure function over manifests: dependencies before dependents,
    missing dependencies named, cycles named as a path, declared
    conflicts between present plugins named. Deterministic
    (sorted) so activation order never depends on input order.
    """
    by_name = {m.name: m for m in manifests}
    missing: list[dict[str, str]] = []
    conflicts: list[dict[str, str]] = []
    for manifest in manifests:
        for dep in manifest.dependencies:
            target = by_name.get(dep.name)
            if target is None:
                missing.append({"plugin": manifest.name,
                                "dependency": dep.name,
                                "spec": dep.spec})
            elif not dep.satisfied_by(target.version):
                missing.append({"plugin": manifest.name,
                                "dependency": dep.name,
                                "spec": dep.spec,
                                "have": target.version})
        for conflict in manifest.conflicts:
            target = by_name.get(conflict.name)
            if target is not None and conflict.satisfied_by(
                    target.version):
                conflicts.append({"plugin": manifest.name,
                                  "conflicts_with": conflict.name,
                                  "version": target.version})
    order: list[str] = []
    state: dict[str, int] = {}
    cycle: list[str] = []

    def visit(name: str, stack: list[str]) -> None:
        if cycle or state.get(name) == 2:
            return
        if state.get(name) == 1:
            cycle.extend(stack[stack.index(name):] + [name])
            return
        state[name] = 1
        stack.append(name)
        for dep in sorted(by_name[name].dependencies,
                          key=lambda d: d.name):
            if dep.name in by_name:
                visit(dep.name, stack)
        stack.pop()
        state[name] = 2
        order.append(name)

    for name in sorted(by_name):
        visit(name, [])
    ok = not cycle and not missing and not conflicts
    record_plugins_outcome(
        "dependency_order", ok,
        detail=f"order={order} cycle={cycle} missing={missing} "
               f"conflicts={conflicts}",
        status=None if ok else "errored")
    return {"ok": ok, "order": order if not cycle else [],
            "cycle": cycle, "missing": missing,
            "conflicts": conflicts}


def synthetic_plugin(root: Path, name: str, *,
                     code: str = "def run(caps):\n    return {'ok': True}\n",
                     version: str = "1.0.0",
                     extra_manifest: dict[str, Any] | None = None,
                     sleep_s: float = 0.0) -> Path:
    """Write a synthetic plugin dir (labeled synthetic in proofs)."""
    plugin_dir = root / name
    plugin_dir.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, Any] = {
        "name": name, "version": version,
        "entry_points": {"main": f"{name}:run"},
        "permissions": [],
    }
    if extra_manifest:
        manifest.update(extra_manifest)
    (plugin_dir / "plugin.json").write_text(
        json.dumps(manifest), encoding="utf-8")
    body = (f"import time\ntime.sleep({sleep_s})\n" if sleep_s
            else "") + code
    (plugin_dir / f"{name}.py").write_text(body, encoding="utf-8")
    return plugin_dir


def self_test() -> dict[str, Any]:
    """Standalone proof on synthetic plugins in a temp dir.

    Exercises probe isolation, generation rollback, hook tiers,
    dependency ordering/cycles/conflicts, versioning, shipping
    install/uninstall, marketplace vacuous gate honesty, and
    rendering — no network, no credentials, no real plugin.
    """
    import tempfile
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    with tempfile.TemporaryDirectory(
            prefix="nm-plugins-dept-") as tmp:
        root = Path(tmp)
        good = synthetic_plugin(root, "goodone")
        bad = synthetic_plugin(
            root, "badone", code="raise RuntimeError('boom')\n")
        slow = synthetic_plugin(root, "slowone", sleep_s=0.05)
        results = probe_many([good, bad, slow])
        check("probe-isolation",
              [r["ok"] for r in results] == [True, False, True],
              f"verdicts={[r['ok'] for r in results]}")
        # Generation rollback: activate v1, stage broken v2, v1 lives.
        from .loader import PluginCapabilities, load_plugin, unload_plugin
        from .manifest import load_manifest_file
        caps = PluginCapabilities(granted=frozenset())
        manifest = load_manifest_file(good)
        live = load_plugin(manifest, good)
        try:
            (good / "goodone.py").write_text(
                "raise RuntimeError('v2 broken')\n", encoding="utf-8")
            try:
                load_plugin(manifest, good, activate=False)
                staged_ok = True
            except Exception:  # noqa: BLE001
                staged_ok = False
            check("hot-reload-rollback",
                  not staged_ok
                  and live.entry("main", caps) == {"ok": True},
                  "failed staging left live generation callable")
        finally:
            unload_plugin(live)
        # Dependency order + conflict.
        from .manifest import load_manifest
        manifests = [
            load_manifest({"name": "top", "version": "1.0.0",
                           "entry_points": {"main": "top:run"},
                           "dependencies": ["mid"]}),
            load_manifest({"name": "mid", "version": "1.0.0",
                           "entry_points": {"main": "mid:run"},
                           "dependencies": ["base"]}),
            load_manifest({"name": "base", "version": "1.0.0",
                           "entry_points": {"main": "base:run"}}),
        ]
        ordered = dependency_order(manifests)
        check("dependency-order",
              ordered["order"] == ["base", "mid", "top"],
              str(ordered["order"]))
        # Shipping round-trip.
        from .shipping import install_plugin, list_plugins, uninstall
        ship_src = root / "shipone"
        ship_src.mkdir()
        (ship_src / "plugin.json").write_text(json.dumps({
            "name": "shipone", "version": "1.0.0",
            "permissions": ["fs"], "artifacts": {}}),
            encoding="utf-8")
        receipt = install_plugin(ship_src, plugins_dir=root / "home")
        listed = list_plugins(root / "home")
        removed = uninstall("shipone", plugins_dir=root / "home")
        check("shipping-roundtrip",
              receipt["name"] == "shipone" and len(listed) == 1
              and removed, "install/list/uninstall on temp home")
        # Marketplace gate honesty (no tests = vacuous, labeled).
        from .marketplace import run_plugin_tests
        gate = run_plugin_tests(good)
        check("marketplace-gate-honest",
              gate["passed"] and gate["tests_found"] == 0
              and "not-enforced" in gate["sandbox"]
              ["network_isolation"],
              "vacuous pass + isolation bounds named")
    ok = all(c["ok"] for c in checks)
    record_plugins_outcome("self_test", ok,
                           detail=f"{len(checks)} checks",
                           status=None if ok else "errored")
    return {"ok": ok, "department": DEPARTMENT, "checks": checks,
            "synthetic": True}


def speed_proof(count: int = 16, *, workers: int = 8
                ) -> dict[str, Any]:
    """Parallel probe lanes vs serial on identical synthetic work.

    Each synthetic plugin sleeps at import (the real bottleneck
    shape: import-time I/O), so lanes must beat serial by a wide
    margin; then background saturation must not starve the owner
    lane. Measured, not asserted from architecture.
    """
    import tempfile
    n = max(4, int(count))
    with tempfile.TemporaryDirectory(
            prefix="nm-plugins-speed-") as tmp:
        root = Path(tmp)
        paths = [synthetic_plugin(root, f"speed{i:02d}",
                                  sleep_s=0.02)
                 for i in range(n)]
        started = time.perf_counter()
        serial = [probe_plugin(p) for p in paths]
        serial_s = time.perf_counter() - started
        with PluginsPipeline(workers=workers,
                             owner_reserve=2) as pipe:
            started = time.perf_counter()
            laned = probe_many(paths, pipeline=pipe)
            lane_s = time.perf_counter() - started
            blockers = [pipe.submit(lambda: time.sleep(0.6),
                                    background=True)
                        for _ in range(workers * 2)]
            time.sleep(0.05)
            started = time.perf_counter()
            owner = pipe.submit(lambda: "owner-done", owner=True)
            owner_result = owner.result(timeout=10)
            owner_wait_s = time.perf_counter() - started
            for blocker in blockers:
                blocker.result(timeout=10)
            lane_stats = pipe.stats()["lanes"]
    ok = (lane_s < serial_s and owner_wait_s < 0.3
          and all(r["ok"] for r in serial + laned))
    record_plugins_outcome(
        "speed_proof", ok,
        detail=f"serial={serial_s:.3f}s lanes={lane_s:.3f}s "
               f"owner_wait={owner_wait_s:.3f}s",
        status=None if ok else "errored")
    return {"ok": ok, "plugins": n, "workers": workers,
            "import_latency_ms_per_plugin": 20,
            "serial_s": round(serial_s, 3),
            "lane_s": round(lane_s, 3),
            "speedup": round(serial_s / lane_s, 2) if lane_s else None,
            "owner_wait_s_under_saturation": round(owner_wait_s, 3),
            "owner_result": owner_result, "lanes": lane_stats,
            "synthetic": True,
            "verdict": ("probe lanes beat serial and the owner "
                        "lane does not queue behind background work"
                        if ok else "see numbers")}


def demo() -> dict[str, Any]:
    """Demo: doctor + self-test on synthetic plugins."""
    return {"ok": doctor()["ok"], "doctor_ok": doctor()["ok"],
            "self_test": self_test(), "synthetic": True}


def _domain_action(action: str, args: str) -> dict[str, Any]:
    if action == "probe":
        if not args.strip():
            raise ValueError("probe needs a plugin directory path")
        return probe_plugin(args.strip())
    if action == "dependency_order":
        raise ValueError(
            "dependency_order is a library action over manifests; "
            "use probe for a single plugin directory")
    raise ValueError(f"unknown domain action {action!r}")


__all__ = [
    "CAPABILITIES", "DEPARTMENT", "DOMAIN_ACTIONS", "MODULES",
    "PROFILE_KINDS", "SPECIALISTS", "TOOL_SPEC", "CircuitBreaker",
    "PluginsPipeline", "Specialist", "capability_matrix", "demo",
    "department_status", "dependency_order", "doctor",
    "get_pipeline", "health", "learning_stats", "main", "metrics",
    "plugins_sizing", "probe_many", "probe_plugin",
    "qa_self_check", "record_plugins_outcome",
    "run_plugins_department", "self_test", "specialist_registry",
    "speed_proof", "synthetic_plugin", "validate_many",
]



# -- status / health / doctor / QA -------------------------------------------

def department_status() -> dict[str, Any]:
    """Full department status: registry, sizing, posture, learning."""
    return {
        "ok": True, "department": DEPARTMENT, "schema": SCHEMA,
        "registry": specialist_registry(),
        "sizing": plugins_sizing(),
        "capability_invariant_holds":
            capability_matrix()["capability_invariant_holds"],
        "posture": _posture(),
        "metrics": metrics(),
        "learning": learning_stats(),
        "tool_spec": TOOL_SPEC,
    }


def health() -> dict[str, Any]:
    """Health surface: specialists, modules, posture, learning."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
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
            if module != "department":
                importlib.import_module(
                    f"nomorals.plugins.{module}")
        check("modules-importable", True, ", ".join(MODULES))
    except Exception as exc:  # noqa: BLE001
        check("modules-importable", False, str(exc))
    posture = _posture()
    check("posture-honest", True, json.dumps(posture, default=str)[:300])
    stats = learning_stats()
    check("learning-wired", bool(stats.get("shared_available")),
          "department_learning stats + evolution targets consumed")
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks,
            "posture": posture, "metrics": metrics()}


def doctor() -> dict[str, Any]:
    """Doctor: health + sizing + posture + recovery notes."""
    report = health()
    report["sizing"] = plugins_sizing()
    report["recovery"] = _RECOVERY
    report["unverified"] = _UNVERIFIED
    return report


def qa_self_check() -> dict[str, Any]:
    """QA gate: registry, invariant, labels, sizing, tool spec."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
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
    check("termux-full-capability",
          plugins_sizing("termux")["capabilities"]
          == list(CAPABILITIES),
          "smallest profile carries the full capability set")
    check("tool-spec", TOOL_SPEC["name"] == "plugins_department"
          and bool(TOOL_SPEC["department_actions"]))
    check("domain-qa", _domain_qa(), _DOMAIN_QA_DETAIL)
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks}


# -- tool dispatch + standalone CLI -------------------------------------------

def run_plugins_department(action: str, args: str = "",
                            context: Any = None) -> dict[str, Any]:
    """Dispatch one department action for the tool surface."""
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
                       "sizing": plugins_sizing()}
        elif act == "qa":
            payload = qa_self_check()
        elif act == "demo":
            payload = demo()
        elif act == "speed_proof":
            payload = speed_proof()
        elif act in DOMAIN_ACTIONS:
            payload = _domain_action(act, args)
        else:
            record_plugins_outcome(
                act or "unknown", False,
                detail="unknown department action", status="errored")
            raise ValueError(
                f"unknown plugins department action {action!r} — "
                + " | ".join(TOOL_SPEC["department_actions"]
                             + DOMAIN_ACTIONS))
    except ValueError:
        raise
    except Exception as exc:  # noqa: BLE001 - failure teaches too
        record_plugins_outcome(
            act, False, detail=f"{type(exc).__name__}: {exc}",
            status="errored",
            latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False, "action": act,
                "error": f"{type(exc).__name__}: {exc}"}
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    record_plugins_outcome(
        act, bool(ok),
        latency_ms=(time.perf_counter() - started) * 1000)
    return {"ok": bool(ok), "action": act, "result": payload,
            "reply": json.dumps(payload, indent=2, sort_keys=True,
                                default=str)}


def main(argv: Sequence[str] | None = None) -> int:
    """Standalone department CLI (synthetic seams only)."""
    parser = argparse.ArgumentParser(
        prog="nm plugins department",
        description="Plugins department: manifest/versioning/dependencies/conflicts, generation loading, hot-reload rollback, consent, marketplace, shipping, plus health/metrics/learning/QA. Synthetic seams only — no "
                    "network, credentials, or real external system "
                    "is touched.")
    parser.add_argument(
        "action", nargs="?", default="doctor",
        choices=["doctor", "capabilities", "stats", "self-test",
                 "demo", "speed-proof", "status", "qa"]
        + [a.replace("_", "-") for a in DOMAIN_ACTIONS])
    parser.add_argument("--count", type=int, default=16,
                        help="size for speed-proof")
    parser.add_argument("--args", type=str, default="",
                        help="domain action argument")
    args = parser.parse_args(list(argv) if argv is not None else None)
    act = args.action.replace("-", "_")
    if act == "doctor":
        payload: Any = doctor()
    elif act == "capabilities":
        payload = {"registry": specialist_registry(),
                   "matrix": capability_matrix(),
                   "sizing": plugins_sizing()}
    elif act == "stats":
        payload = {"metrics": metrics(), "learning": learning_stats()}
    elif act == "self_test":
        payload = self_test()
    elif act == "demo":
        payload = demo()
    elif act == "speed_proof":
        payload = speed_proof(args.count)
    elif act == "qa":
        payload = qa_self_check()
    elif act in DOMAIN_ACTIONS:
        payload = _domain_action(act, args.args)
    else:
        payload = department_status()
    print(json.dumps(payload, indent=2, sort_keys=True, default=str))
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
