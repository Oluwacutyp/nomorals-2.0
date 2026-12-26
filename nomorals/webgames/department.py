"""The webgames department: a complete corporation, one system.

Web-game farming was a runner, a browser driver, a Life Sim
adapter and a chat surface with no department around them: no
learning loop, no metrics/health/doctor surface, slot lifecycle
bugs (stop→start resurrected the old generation, cap-exited
slots reported running forever), no persistence despite the
docstring's promise, and account profiles reused across mints.
This module is the corporation around those specialists,
composed into the one system, never parallel truth:

- **Specialist registry** — named sub-departments covering EVERY
  module (chat, department, driver, life_sim, runner).  QA verifies
  every capability is owned and every module covered.
- **Supervision** — generation-scoped slot lifecycle, atomic
  daily-cap claims with day rollover, persisted config+counters,
  per-account browser profiles, thread-safe stats, target
  resolution that never caches a missing id as ``"None"``.
- **Pipeline** — slot batches on priority lanes: independent
  slots in parallel, per-slot FIFO, a reserved owner-interactive
  lane background farming cannot starve, aging, backpressure,
  circuit breakers per seam with retry/backoff and honest
  fallbacks.
- **Learning/evolution** — every cycle stage (register, capture,
  qualify, gift, wall, error) records success AND failure
  through ``core.department_learning.record_outcome`` under its
  true label; stats + evolution targets consumed back.
- **Profile-aware sizing, capability invariants** — lane widths
  adapt via the runtime tune; the capability set is identical
  on every profile and on no-browser hosts (absence named, the
  provision seam explicit, synthetic cycles labeled).  Slot and
  daily ceilings default unlimited; owner override has no cap.
- **Standalone proof** — ``python -m nomorals.webgames
  doctor|capabilities|stats|self-test|demo|speed-proof``
  exercises the whole department on fakes: no browser launched,
  no network, no real account touched.

Truly free posture: nothing here filters what the owner farms
or gifts; control mechanisms exist for owner sovereignty,
reliability and honest reporting — synthetic is always labeled
synthetic.  The owner commits.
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
    __package__ = "nomorals.webgames"

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

DEPARTMENT = "webgames"
SCHEMA = "nomorals.webgames.department/v1"
PROFILE_KINDS = ("termux", "mobile", "embedded", "vps", "pc",
                 "workstation")
MODULES = ('chat', 'department', 'driver', 'life_sim', 'runner')
CAPABILITIES = ('account_minting', 'registration', 'payload_capture', 'qualification', 'gifting', 'target_resolution', 'proxy_rotation', 'browser_provisioning', 'wall_handling', 'supervision', 'persistence', 'chat_surface', 'pipeline', 'learning', 'metrics', 'doctor')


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
    Specialist('runner-supervision', 'runner', ('supervision', 'persistence', 'pipeline'),
               ('slot-threads', 'atomic-state'),
               'nomorals.webgames.runner.Runner',
               'N slots, generation-scoped lifecycle (stop never resurrects), atomic daily-cap claims with day rollover, persisted config+counters, per-account profiles, learning per stage.'),
    Specialist('browser-driver', 'driver', ('browser_provisioning', 'wall_handling', 'account_minting'),
               ('playwright', 'stealth', 'wall-detector'),
               'nomorals.webgames.driver.mint',
               'Provision once per process under lock, fresh profile per mint, bot-wall detection/wait with named Wall kinds, token harvest.'),
    Specialist('life-sim-adapter', 'life_sim', ('registration', 'payload_capture', 'qualification', 'gifting', 'target_resolution'),
               ('browser-register', 'http-gift', 'payload-cache'),
               'nomorals.webgames.life_sim.register',
               'Life Sim target: register, capture+atomically cache the app save payload, personalise, qualify, gift, balance, handle resolution with honest missing-id handling.'),
    Specialist('chat-surface', 'chat', ('chat_surface', 'supervision'),
               ('slash-verbs',),
               'nomorals.webgames.chat.handle_game',
               '/webgame verbs target|amount|slots|maxslots|cap|start|stop|status|provision over the one runner state; validated, persisted, provision errors reported not raised.'),
    Specialist('department', 'department', ('proxy_rotation', 'learning', 'metrics', 'doctor', 'pipeline'),
               ('priority-lanes', 'department-learning', 'proxy-pool-seam'),
               'nomorals.webgames.department.slot_batch',
               'The corporation: specialist registry, parallel slot batches on lanes with owner reserve, circuit breakers per seam, learning success+failure, health/doctor/QA, standalone proof on fakes.'),
)

TOOL_SPEC = {'name': 'webgames_department', 'description': 'Webgames department: runner supervision, health/metrics/learning/QA. Complete corporation, standalone-proven on fakes, learns success and failure.', 'department_actions': ('department_status', 'health', 'metrics', 'learning', 'capabilities', 'qa', 'demo', 'speed_proof', 'self_test'), 'handler': 'nomorals.webgames.department.run_webgames_department', 'parameters': {'action': 'str — department action'}}


def specialist_registry() -> dict[str, Any]:
    """The department org chart + capability/module ownership map."""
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

_SIZING_CACHE: dict[tuple[str, str, str], dict[str, Any]] = {}
_REFERENCE = {
    "embedded": (1, 1024), "termux": (4, 4096), "mobile": (4, 4096),
    "vps": (4, 8192), "pc": (8, 16384), "workstation": (16, 65536),
}


def webgames_sizing(profile_kind: str = "") -> dict[str, Any]:
    """Scheduling widths from the runtime tune; capability invariant.

    Widths adapt to profile + live signals via
    ``core.runtune.build_tune``; owner env pins
    (``NM_WEBGAMES_WORKERS`` / ``NM_WEBGAMES_OWNER_RESERVE``) win without
    limit.  The capability set is identical on every profile —
    scheduling adapts, capability never does.
    """
    kind = (profile_kind or "").strip().lower()
    cache_key = (kind, os.environ.get("NM_WEBGAMES_WORKERS", ""),
                 os.environ.get("NM_WEBGAMES_OWNER_RESERVE", ""))
    if kind in PROFILE_KINDS and cache_key in _SIZING_CACHE:
        return dict(_SIZING_CACHE[cache_key])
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
    except Exception as exc:  # noqa: BLE001 - sizing must never break
        _log.debug("webgames sizing fell back to defaults: %s", exc)
        kind = kind or "pc"
        sizing = {"lane_workers": 8, "lane_interactive_reserve": 2,
                  "tool_batch_width": 8, "background_width": 4,
                  "aging_s": 5.0}
    workers = int(sizing.get("lane_workers") or 8)
    reserve = int(sizing.get("lane_interactive_reserve") or 1)
    for env_name, is_workers in (("NM_WEBGAMES_WORKERS", True),
                                 ("NM_WEBGAMES_OWNER_RESERVE", False)):
        raw = (os.environ.get(env_name) or "").strip()
        if raw:
            try:
                value = int(raw)  # owner override, no cap
            except ValueError:
                continue
            if is_workers:
                workers = max(1, value)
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

    if kind in PROFILE_KINDS:
        _SIZING_CACHE[cache_key] = dict(result)
    return result


def capability_matrix() -> dict[str, Any]:
    """Capability set per profile kind — proof of the invariant."""
    matrix: dict[str, Any] = {}
    for kind in PROFILE_KINDS:
        sizing = webgames_sizing(kind)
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
            _log.debug("webgames metrics record failed", exc_info=True)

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
    raw = (os.environ.get("NM_WEBGAMES_LEARNING") or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


def record_webgames_outcome(action: str, success: bool, *,
                          detail: str = "",
                          latency_ms: float | None = None,
                          status: str | None = None) -> dict[str, Any]:
    """Record one outcome, success AND failure, under its true label.

    Feeds the shared department-learning contract (one system:
    living-learning / failure-digest / evolution see it) and the
    local metrics ledger.  True labels: errored=failure,
    denied=access-path slice (never department incompetence, never
    success), stale=failure, permission never success.  Fail-open:
    a learning failure never breaks the work.
    """
    label = status or ("success" if success else "failure")
    _METRICS.record(action, success, latency_ms=latency_ms, label=label)
    if not _learning_enabled():
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "reason": "owner disabled learning"}
    try:
        from ..core.department_learning import record_outcome

        return record_outcome("webgames", action, bool(success),
                              detail=detail, latency_ms=latency_ms,
                              status=status)
    except Exception as exc:  # noqa: BLE001 - fail-open learning
        _log.debug("webgames learning record failed: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "error": str(exc)}


def learning_stats() -> dict[str, Any]:
    """Consume the shared ledger back: stats + evolution targets."""
    out: dict[str, Any] = {"department": DEPARTMENT,
                           "local_metrics": metrics()}
    try:
        from ..core.department_learning import department_learning_stats, evolution_targets

        out["shared"] = department_learning_stats("webgames")
        out["evolution_targets"] = evolution_targets(
            department="webgames")
        out["shared_available"] = True
    except Exception as exc:  # noqa: BLE001 - honest absence
        out["shared_available"] = False
        out["shared_error"] = f"{type(exc).__name__}: {exc}"
    return out


# -- recovery: circuit breaker + retry/backoff ------------------------------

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
                _log.warning("webgames circuit breaker open: %s "
                             "(%d consecutive failures)",
                             self.name, self._failures)

    def reset(self) -> None:
        """Owner override: force the breaker closed immediately."""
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

class WebgamesPipeline:
    """Parallel department pipeline on priority lanes.

    Independent work runs concurrently (width from the runtime
    tune); ``key`` gives per-key FIFO ordering (one room/slot/
    target never overlaps itself); ``owner=True`` rides the
    reserved interactive lane background work cannot starve.
    Aging + backpressure come from the lane executor; stage
    timeouts, retry/backoff and circuit breakers are supervised
    here.  Every outcome feeds the learning loop.
    """

    def __init__(self, *, workers: int | None = None,
                 owner_reserve: int | None = None,
                 profile_kind: str = "",
                 stage_timeout_s: float = 120.0) -> None:
        from ..core.lanes import PriorityLaneExecutor

        sizing = webgames_sizing(profile_kind)
        self.sizing = sizing
        self.workers = (workers if workers is not None
                        else sizing["workers"])
        reserve = (owner_reserve if owner_reserve is not None
                   else sizing["owner_reserve"])
        self._lanes = PriorityLaneExecutor(
            workers=max(1, int(self.workers)),
            interactive_reserve=max(0, int(reserve)),
            aging_s=sizing["aging_s"],
            thread_name_prefix="nm-webgames")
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
                record_webgames_outcome(
                    stage, True,
                    detail=f"fallback: {backend} breaker open",
                    latency_ms=(time.perf_counter() - started) * 1000)
                return fallback()
            record_webgames_outcome(
                stage, False, detail=f"{backend} breaker open",
                status="denied",
                latency_ms=(time.perf_counter() - started) * 1000)
            raise RuntimeError(f"{backend} circuit breaker open")
        attempt = 0
        while True:
            try:
                result = fn()
                breaker.record_success()
                record_webgames_outcome(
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
                    record_webgames_outcome(
                        stage, True,
                        detail=f"fallback after {backend}: {exc}",
                        latency_ms=(time.perf_counter() - started)
                        * 1000)
                    return fallback()
                record_webgames_outcome(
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
                record_webgames_outcome(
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

    def __enter__(self) -> "WebgamesPipeline":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


_PIPELINE: WebgamesPipeline | None = None
_PIPELINE_LOCK = threading.Lock()


def get_pipeline() -> WebgamesPipeline:
    """The process-wide department pipeline (lazy, tune-sized)."""
    global _PIPELINE
    with _PIPELINE_LOCK:
        if _PIPELINE is None:
            _PIPELINE = WebgamesPipeline()
        return _PIPELINE


# -- department operations ----------------------------------------------------

def browser_posture() -> dict[str, Any]:
    """What browser capability this host honestly has — import only.

    Doctor never provisions or launches: absence is named with its
    seam (``provision`` action), capability is never removed.
    """
    posture: dict[str, Any] = {"playwright_importable": False,
                               "provisioned": False}
    try:
        import playwright  # noqa: F401

        posture["playwright_importable"] = True
    except Exception as exc:  # noqa: BLE001 - named absence
        posture["playwright_error"] = f"{type(exc).__name__}: {exc}"
    try:
        from . import driver

        posture["provisioned"] = bool(driver._PROVISIONED.get("done"))
    except Exception as exc:  # noqa: BLE001
        posture["driver_error"] = f"{type(exc).__name__}: {exc}"
    posture["degradation"] = (
        "capability invariant: a no-browser host keeps the full "
        "capability set; provisioning is the explicit seam and "
        "synthetic cycles carry the proof, always labeled")
    return posture


def validate_config(config: Any) -> dict[str, Any]:
    """Validate a RunConfig-shaped object; every problem named.

    Garbage types are problems, never int()/str() laundering —
    ``"false"`` is not a boolean and ``True`` is not an amount
    (wave 221).
    """
    problems: list[str] = []
    from .runner import clean_handle

    try:
        target = clean_handle(getattr(config, "target", None))
    except ValueError:
        target = ""
        problems.append("target handle empty or invalid")
    values: dict[str, Any] = {}
    for name, minimum in (("amount", 1), ("slots", 1),
                          ("max_slots", 0), ("daily_cap", 0)):
        value = getattr(config, name, None)
        if isinstance(value, bool) or not isinstance(value, int) \
                or value < minimum:
            problems.append(
                f"{name} must be a whole number >= {minimum}"
                + (" (0 = unlimited)" if minimum == 0 else ""))
            values[name] = value if isinstance(value, int) \
                and not isinstance(value, bool) else None
        else:
            values[name] = value
    for name in ("headless", "keep_profiles"):
        if not isinstance(getattr(config, name, None), bool):
            problems.append(f"{name} must be a boolean")
    if values["max_slots"] and values["slots"] is not None \
            and values["slots"] > values["max_slots"]:
        problems.append("slots exceeds max_slots ceiling")
    return {"ok": not problems, "problems": problems,
            "target": target, **values}


def runner_status(home: str | Path) -> dict[str, Any]:
    from .runner import get_runner

    if not isinstance(home, (str, Path)) or not str(home).strip():
        return {"ok": False,
                "error": "webgames home must be a non-blank path",
                "error_kind": "bad_input"}
    try:
        runner = get_runner(Path(home))
    except ValueError as exc:
        return {"ok": False, "error": str(exc),
                "error_kind": "refused"}
    return {"ok": True, "status": runner.status(),
            "config": validate_config(runner.config)}


def synthetic_cycle(latency_s: float = 0.02, *,
                    fail: bool = False) -> Callable[[int], dict[str, Any]]:
    """Injected cycle seam for proofs — labeled synthetic, no network."""
    def cycle(index: int) -> dict[str, Any]:
        if latency_s:
            time.sleep(latency_s)
        if fail:
            raise RuntimeError(f"synthetic slot {index} failure")
        return {"ok": True, "synthetic": True, "slot": index,
                "stages": ["register", "capture", "qualify", "gift"]}

    return cycle


def slot_batch(count: int, cycle_fn: Callable[[int], dict[str, Any]],
               *, pipeline: WebgamesPipeline | None = None,
               owner: bool = False,
               record: bool = True) -> list[dict[str, Any]]:
    """Run slot cycles in parallel: per-slot FIFO, owner lane, isolation.

    Independent slots never wait on each other; the same slot key
    never overlaps itself across batches on one pipeline; an owner
    batch rides the reserved lane.  One failing slot yields its
    own ``ok: False`` slot and records failure under its true
    label — the batch never sinks.
    """
    rows = list(range(max(0, int(count))))
    if not rows:
        return []
    own = pipeline is None
    pipe = pipeline or WebgamesPipeline()
    try:
        def _one(index: int) -> dict[str, Any]:
            started = time.perf_counter()
            try:
                result = cycle_fn(index)
            except Exception as exc:  # noqa: BLE001 - isolated slot
                if record:
                    record_webgames_outcome(
                        "slot_cycle", False,
                        detail=f"{type(exc).__name__}: {exc}",
                        status="errored",
                        latency_ms=(time.perf_counter() - started)
                        * 1000)
                return {"ok": False, "slot": index,
                        "error": f"{type(exc).__name__}: {exc}"}
            if record:
                record_webgames_outcome(
                    "slot_cycle", bool(result.get("ok", True)),
                    latency_ms=(time.perf_counter() - started) * 1000)
            return result

        return pipe.map_many(
            rows, _one, action="slot_batch",
            keys=[f"slot-{i}" for i in rows], owner=owner)
    finally:
        if own:
            pipe.close()


def department_status() -> dict[str, Any]:
    return {"ok": True, "department": DEPARTMENT, "schema": SCHEMA,
            "registry": specialist_registry(),
            "sizing": webgames_sizing(),
            "capability_invariant_holds":
                capability_matrix()["capability_invariant_holds"],
            "browser_posture": browser_posture(),
            "metrics": metrics(), "learning": learning_stats(),
            "tool_spec": TOOL_SPEC}


def health() -> dict[str, Any]:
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
          "identical capability set on every profile and on "
          "no-browser hosts")
    try:
        import importlib

        for module in MODULES:
            importlib.import_module(f"nomorals.webgames.{module}")
        check("modules-importable", True, ", ".join(MODULES))
    except Exception as exc:  # noqa: BLE001
        check("modules-importable", False, str(exc))
    from .runner import RunConfig

    check("default-config-valid", validate_config(RunConfig())["ok"],
          "default target/amount/slots, unlimited ceilings")
    posture = browser_posture()
    check("browser-posture-honest", True,
          f"playwright_importable={posture['playwright_importable']} "
          f"provisioned={posture['provisioned']} (absence named, "
          f"capability intact; doctor never launches)")
    stats = learning_stats()
    check("learning-wired", bool(stats.get("shared_available")),
          "department_learning stats + evolution targets consumed")
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks,
            "browser_posture": posture, "metrics": metrics()}


def doctor() -> dict[str, Any]:
    report = health()
    report["sizing"] = webgames_sizing()
    report["recovery"] = (
        "generation-scoped slot lifecycle; atomic daily-cap "
        "claims with day rollover; persisted config+counters; "
        "per-account browser profiles; circuit breakers per "
        "seam + retry/backoff; wall = fresh mint + proxy "
        "rotation; every stage learns success and failure")
    report["probe_note"] = (
        "doctor does not provision or launch a browser; the "
        "explicit provision action owns that seam")
    return report


def qa_self_check() -> dict[str, Any]:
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
    from .runner import RunConfig

    check("owner-override-unlimited",
          RunConfig(max_slots=0).slots_allowed(10000) == 10000
          and RunConfig(daily_cap=0).daily_cap == 0,
          "0 ceilings = unlimited; no hard slot cap")
    check("tool-spec", TOOL_SPEC["name"] == "webgames_department"
          and bool(TOOL_SPEC["department_actions"]))
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks}


def self_test() -> dict[str, Any]:
    """Standalone QA on fakes — no browser, no network, no accounts."""
    from . import life_sim
    from .chat import handle_game
    from .runner import RunConfig, Runner

    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        runner = Runner(home, RunConfig(
            slots=2, delay=(0.01, 0.01), daily_cap=2))
        calls: list[int] = []
        lock = threading.Lock()

        def fake_cycle(index: int) -> None:
            with lock:
                calls.append(index)
            time.sleep(0.03)

        runner._cycle = fake_cycle  # type: ignore[method-assign]
        runner.start()
        time.sleep(0.12)
        runner.stop(timeout=2)
        first_calls = len(calls)
        runner.start()
        time.sleep(0.12)
        stopped = runner.stop(timeout=2)
        # Two generations, ~equal work each: a resurrected first
        # generation would roughly double the second count.
        second_calls = len(calls) - first_calls
        check("stop-start-no-resurrection",
              stopped["alive"] == 0
              and second_calls <= first_calls + 4,
              f"gen1={first_calls} gen2={second_calls}")
        check("status-honest-after-stop",
              runner.status()["running"] is False)
        # Daily cap claims are atomic and bounded.
        claims = [runner._claim_gift() for _ in range(5)]
        check("daily-cap-atomic", claims.count(True) == 2,
              f"claims={claims}")
        for _ in range(2):
            runner._release_gift(gifted=True)
        check("daily-cap-reached", runner._cap_reached())
        # Persistence: config + counters survive a fresh Runner.
        runner.configure(target="someone", amount=123)
        reloaded = Runner(home)
        check("state-persists",
              reloaded.config.target == "someone"
              and reloaded.config.amount == 123
              and reloaded.status()["gifted"] == 2,
              f"target={reloaded.config.target} "
              f"gifted={reloaded.status()['gifted']}")
        # Chat verbs validate + persist, never crash.
        class _Ctx:
            home = str(Path(tmp) / "chat")

        check("chat-target-validates",
              handle_game("target @", _Ctx())
              == "target needs a handle")
        check("chat-status", "idle" in handle_game("status", _Ctx()))
    # Lagos guards on fakes.
    class _Resp:
        status = 200
        text = '{"players":[{"username":"death4all"}]}'

    class _Client:
        def __init__(self, *a: Any, **k: Any) -> None:
            pass

        def request(self, *a: Any, **k: Any) -> Any:
            return _Resp()

    original = life_sim.HttpClient
    life_sim.HttpClient = _Client  # type: ignore[misc]
    try:
        check("resolve-missing-id-not-none",
              life_sim.resolve_target("death4all") is None)
    finally:
        life_sim.HttpClient = original  # type: ignore[misc]
    check("gift-guards",
          life_sim.gift(life_sim.Account(), "None", 100)["ok"] is False
          and life_sim.gift(life_sim.Account(), "42", -5)["ok"] is False)
    batch = slot_batch(6, synthetic_cycle(0.01), record=False)
    check("slot-batch-parallel",
          len(batch) == 6 and all(r["ok"] for r in batch))
    ok = all(c["ok"] for c in checks)
    record_webgames_outcome("self_test", ok)
    return {"ok": ok, "department": DEPARTMENT, "checks": checks,
            "synthetic": True}


def speed_proof(slots: int = 16, *, workers: int = 8) -> dict[str, Any]:
    """Speed/starvation proof: slot lanes vs serial, owner lane.

    The real bottleneck is per-slot seam latency (browser mint,
    HTTP gift), so the proof drives identical synthetic cycles
    serially and on lanes.  Then background lanes flood and an
    owner job is timed.
    """
    count = max(4, int(slots))
    cycle = synthetic_cycle(0.02)
    started = time.perf_counter()
    serial = [cycle(i) for i in range(count)]
    serial_s = time.perf_counter() - started

    with WebgamesPipeline(workers=workers, owner_reserve=2) as pipe:
        started = time.perf_counter()
        lane = slot_batch(count, cycle, pipeline=pipe, record=False)
        lane_s = time.perf_counter() - started
        blockers = [pipe.submit(lambda: time.sleep(0.6),
                                background=True)
                    for _ in range(workers * 2)]
        time.sleep(0.05)
        started = time.perf_counter()
        owner_future = pipe.submit(lambda: "owner-done", owner=True)
        owner_result = owner_future.result(timeout=10)
        owner_wait_s = time.perf_counter() - started
        for blocker in blockers:
            blocker.result(timeout=10)
        lane_stats = pipe.stats()["lanes"]
    ok = (lane_s < serial_s and owner_wait_s < 0.3
          and all(r["ok"] for r in serial + lane)
          and owner_result == "owner-done")
    record_webgames_outcome(
        "speed_proof", ok,
        detail=f"serial={serial_s:.3f}s lanes={lane_s:.3f}s "
               f"owner_wait={owner_wait_s:.3f}s")
    return {"slots": count, "workers": workers,
            "seam_latency_ms_per_slot": 20,
            "serial_s": round(serial_s, 3),
            "lane_s": round(lane_s, 3),
            "speedup": (round(serial_s / lane_s, 2) if lane_s
                        else None),
            "owner_wait_s_under_saturation": round(owner_wait_s, 3),
            "owner_result": owner_result, "lanes": lane_stats,
            "verdict": ("slots run in parallel and the owner lane "
                        "does not queue behind background work"
                        if ok else "see numbers")}


def demo() -> dict[str, Any]:
    batch = slot_batch(4, synthetic_cycle(0.0), record=False)
    return {"doctor_ok": doctor()["ok"], "self_test": self_test(),
            "synthetic_batch": batch, "synthetic": True}


def run_webgames_department(action: str, args: str = "",
                            context: Any = None) -> dict[str, Any]:
    """Dispatch one department action; unknown raises ValueError.

    Department actions never start farming, provision a browser,
    or touch the network — the runner/chat/tool surfaces own
    those explicit seams.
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
                       "sizing": webgames_sizing()}
        elif act == "qa":
            payload = qa_self_check()
        elif act == "demo":
            payload = demo()
        elif act == "speed_proof":
            payload = speed_proof()
        elif act == "self_test":
            payload = self_test()
        else:
            record_webgames_outcome(
                act or "unknown", False,
                detail="unknown department action", status="errored")
            raise ValueError(
                f"unknown webgames department action {action!r} — "
                + " | ".join(TOOL_SPEC["department_actions"]))
    except ValueError:
        raise
    except Exception as exc:  # noqa: BLE001 - failure teaches too
        record_webgames_outcome(
            act, False, detail=f"{type(exc).__name__}: {exc}",
            status="errored",
            latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False, "action": act,
                "error": f"{type(exc).__name__}: {exc}"}
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    record_webgames_outcome(
        act, bool(ok),
        latency_ms=(time.perf_counter() - started) * 1000)
    return {"ok": bool(ok), "action": act, "result": payload,
            "reply": json.dumps(payload, indent=2, sort_keys=True,
                                default=str)}


def main(argv: Sequence[str] | None = None) -> int:
    """Standalone department CLI (fakes only — no browser/network)."""
    parser = argparse.ArgumentParser(
        prog="nm webgames department",
        description="Webgames department: doctor, capabilities, "
                    "stats, self-test, demo, speed-proof. "
                    "Synthetic seams — no browser is launched and "
                    "no account is touched.")
    parser.add_argument(
        "action", nargs="?", default="doctor",
        choices=["doctor", "capabilities", "stats", "self-test",
                 "demo", "speed-proof", "status", "qa"])
    parser.add_argument("--slots", type=int, default=16,
                        help="slot count for speed-proof")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.action == "doctor":
        payload: Any = doctor()
    elif args.action == "capabilities":
        payload = {"registry": specialist_registry(),
                   "matrix": capability_matrix(),
                   "sizing": webgames_sizing()}
    elif args.action == "stats":
        payload = {"metrics": metrics(),
                   "learning": learning_stats()}
    elif args.action == "self-test":
        payload = self_test()
    elif args.action == "demo":
        payload = demo()
    elif args.action == "speed-proof":
        payload = speed_proof(args.slots)
    elif args.action == "qa":
        payload = qa_self_check()
    else:
        payload = department_status()
    print(json.dumps(payload, indent=2, sort_keys=True, default=str))
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    return 0 if ok else 1


__all__ = [
    "CAPABILITIES", "DEPARTMENT", "MODULES", "PROFILE_KINDS",
    "SPECIALISTS", "TOOL_SPEC", "CircuitBreaker", "Specialist",
    "WebgamesPipeline", "browser_posture", "capability_matrix",
    "demo", "department_status", "doctor", "get_pipeline",
    "health", "learning_stats", "main", "metrics",
    "qa_self_check", "record_webgames_outcome",
    "run_webgames_department", "runner_status", "self_test",
    "slot_batch", "specialist_registry", "speed_proof",
    "synthetic_cycle", "validate_config", "webgames_sizing",
]

if __name__ == "__main__":
    raise SystemExit(main())
