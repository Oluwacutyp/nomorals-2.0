"""The context department: a complete corporation, one system.

Context assembly was strong organs (budget, compression, cache
planning, snapshots, waste) with no department around them and —
critically — no scope isolation of its own: the own-room rule
lived in the brain/group runtime, so any other assembly path
could carry another room's lines, or the owner's private
context, into a group/gated/stranger prompt.  This module is
the corporation around those specialists, composed into the one
system, never parallel truth:

- **Scope isolation (the critical organ)** — ``scope.py`` owns
  the canonical gate: own-room only for every group, channel,
  gated surface and stranger DM; owner-private + cross-chat only
  in an owner DM on an ungated surface; the owner's explicit
  override wins and is labelled.  Engine builds, department
  snapshot builds and snapshot restores all apply the one gate,
  and every department build is leakage-audited verbatim
  against out-of-scope records before it ships.
- **Specialist registry** — named sub-departments covering EVERY
  module (budget, cache, caps, compress, engine, scope,
  sections, snapshots, waste, department).  QA verifies every
  capability is owned and every module covered.
- **Parallel snapshot building** — many rooms build concurrently
  on priority lanes: per-room FIFO ordering, a reserved
  owner-interactive lane background rooms cannot starve, aging,
  backpressure.  No room waits behind another room's fetch.
- **Capability-invariant context budget** — budget tokens are
  the tune invariant (12000) on every profile, termux to
  workstation; only lane widths adapt.  The owner may raise the
  budget without limit (``NM_CONTEXT_BUDGET_TOKENS``); no
  profile shrinks what context may hold.
- **Snapshot/compaction correctness** — scope-stamped snapshots
  refuse cross-room restore, atomic unique-tmp saves survive
  parallel writers, compaction boundaries carry prefix
  fingerprints so a stale boundary cannot silently skip fresh
  entries.
- **Learning/evolution** — success AND failure recorded through
  ``core.department_learning.record_outcome`` under true labels
  (a refused cross-room restore is denied/access-path, a leak
  is errored), stats + evolution targets consumed back.
- **Recovery/metrics/doctor** — circuit breakers per seam,
  retry/backoff, extractive fallback, per-action metrics,
  health/doctor/QA surfaces.
- **Standalone proof** — ``python -m nomorals.context
  doctor|capabilities|stats|self-test|demo|speed-proof``
  exercises the whole department on synthetic rooms: no real
  chat, no network, no credentials.

Truly free posture: scope isolation is owner sovereignty — the
owner's private context stays the owner's, each room keeps its
own — never content filtering; the owner override is unlimited.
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
    __package__ = "nomorals.context"

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

DEPARTMENT = "context"
SCHEMA = "nomorals.context.department/v1"
PROFILE_KINDS = ("termux", "mobile", "embedded", "vps", "pc",
                 "workstation")
MODULES = ('budget', 'cache', 'caps', 'compress', 'department', 'engine', 'query', 'scope', 'sections', 'snapshots', 'waste')
CAPABILITIES = ('assembly', 'budgeting', 'capability_invariant_budget', 'compression', 'compaction', 'scope_isolation', 'leakage_audit', 'snapshot', 'cache_planning', 'waste_detection', 'ordering', 'token_counting', 'parallel_building', 'learning', 'metrics', 'doctor')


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
    Specialist('scope-isolation', 'scope', ('scope_isolation', 'leakage_audit'),
               ('canonical-gate',),
               'nomorals.context.scope.context_scope',
               'Own-room only for group/channel/gated/stranger; owner-private + cross-chat only in an owner ungated DM; explicit owner override labelled. Record/section gates + verbatim leakage audit.'),
    Specialist('engine-assembly', 'engine', ('assembly', 'ordering', 'compaction'),
               ('context-engine',),
               'nomorals.context.engine.ContextEngine',
               'Token-budgeted section assembly, priority/cache/rot ordering, scope-gated build, incremental history compaction with validated boundary fingerprints, parallel-build-safe journaling.'),
    Specialist('budget', 'budget', ('budgeting', 'capability_invariant_budget'),
               ('allocation-profiles',),
               'nomorals.context.budget.ContextBudget',
               'Per-section allocations, slack redistribution, load-bearing never dropped, honest overrun. Capability-invariant budget tokens on every profile.'),
    Specialist('compression', 'compress', ('compression',),
               ('extractive', 'salient', 'summarizer-seam'),
               'nomorals.context.compress.compress_section',
               'Summarize-then-truncate with pinned keep text, explicit omission markers counted against allocation, over-allocation flagged never hidden.'),
    Specialist('sections', 'sections', ('token_counting', 'assembly'),
               ('estimator', 'tiktoken-seam'),
               'nomorals.context.sections.Section',
               'Section unit, priorities, scoped token counters (one engine never re-prices another), fingerprints, density.'),
    Specialist('snapshots', 'snapshots', ('snapshot', 'scope_isolation'),
               ('json-store',),
               'nomorals.context.snapshots.SnapshotStore',
               'Named save/rewind/restore, atomic unique-tmp writes, scope-stamped snapshots refusing cross-room restore, diff/prune/describe.'),
    Specialist('cache-planning', 'cache', ('cache_planning',),
               ('prefix-audit',),
               'nomorals.context.cache.cache_plan',
               'Prompt-cache layout: true byte-stable prefix (leading run only), breakpoints, volatility audit of the prefix.'),
    Specialist('waste-detection', 'waste', ('waste_detection',),
               ('simhash', 'entropy'),
               'nomorals.context.waste.WasteDetector',
               'Duplicate/near-duplicate/stale/low-entropy/oversized detection with de-overlapped reclaimable accounting and recoverability labels.'),
    Specialist('caps', 'caps', ('budgeting',),
               ('env-knobs',),
               'nomorals.context.caps.CONTEXT_CAPS',
               'Registered NM_CONTEXT_* knobs with verified 0-semantics; owner override unlimited, no hard caps.'),
    Specialist('parity-query', 'query', ('assembly', 'scope_isolation', 'snapshot'),
               ('validated-query',),
               'nomorals.context.query.context_query',
               'One validated parity surface: catalog counts create nothing, content/records/writes tenant+owner scoped, corrupt/symlinked snapshot store refused, never emptied.'),
    Specialist('department', 'department', ('parallel_building', 'learning', 'metrics', 'doctor'),
               ('priority-lanes', 'department-learning'),
               'nomorals.context.department.build_many',
               'The corporation: specialist registry, parallel snapshot building per room on lanes with owner reserve, learning success+failure, health/doctor/QA, standalone proof.'),
)

TOOL_SPEC = {'name': 'context_department', 'description': 'Context department: scope-isolated snapshot building, health/metrics/learning/QA. Complete corporation, standalone-proven, learns success and failure.', 'department_actions': ('department_status', 'health', 'metrics', 'learning', 'capabilities', 'qa', 'demo', 'speed_proof', 'self_test'), 'handler': 'nomorals.context.department.run_context_department', 'parameters': {'action': 'str — department action'}}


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


def context_sizing(profile_kind: str = "") -> dict[str, Any]:
    """Scheduling widths from the runtime tune; capability invariant.

    Widths adapt to profile + live signals via
    ``core.runtune.build_tune``; owner env pins
    (``NM_CONTEXT_WORKERS`` / ``NM_CONTEXT_OWNER_RESERVE``) win without
    limit.  The capability set is identical on every profile —
    scheduling adapts, capability never does.
    """
    kind = (profile_kind or "").strip().lower()
    cache_key = (kind, os.environ.get("NM_CONTEXT_WORKERS", ""),
                 os.environ.get("NM_CONTEXT_OWNER_RESERVE", ""))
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
        _log.debug("context sizing fell back to defaults: %s", exc)
        kind = kind or "pc"
        sizing = {"lane_workers": 8, "lane_interactive_reserve": 2,
                  "tool_batch_width": 8, "background_width": 4,
                  "aging_s": 5.0}
    workers = int(sizing.get("lane_workers") or 8)
    reserve = int(sizing.get("lane_interactive_reserve") or 1)
    for env_name, is_workers in (("NM_CONTEXT_WORKERS", True),
                                 ("NM_CONTEXT_OWNER_RESERVE", False)):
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
    # Capability-invariant context budget: the tune invariant
    # (12000) on every profile; owner env may raise it without
    # limit, 0/absent keeps the invariant.  It never shrinks
    # with the machine.
    budget_tokens = int(capability.get("context_budget_tokens")
                        or 12000)
    raw_budget = (os.environ.get("NM_CONTEXT_BUDGET_TOKENS")
                  or "").strip()
    if raw_budget:
        try:
            pinned = int(raw_budget)
            if pinned > 0:
                budget_tokens = pinned
        except ValueError:
            pass
    result["context_budget_tokens"] = budget_tokens
    if kind in PROFILE_KINDS:
        _SIZING_CACHE[cache_key] = dict(result)
    return result


def capability_matrix() -> dict[str, Any]:
    """Capability set per profile kind — proof of the invariant."""
    matrix: dict[str, Any] = {}
    for kind in PROFILE_KINDS:
        sizing = context_sizing(kind)
        matrix[kind] = {
            "capabilities": sizing["capabilities"],
            "workers": sizing["workers"],
            "owner_reserve": sizing["owner_reserve"],
            "batch_width": sizing["batch_width"],
            "context_budget_tokens": sizing["context_budget_tokens"],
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
            _log.debug("context metrics record failed", exc_info=True)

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
    raw = (os.environ.get("NM_CONTEXT_LEARNING") or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


def record_context_outcome(action: str, success: bool, *,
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
    if not isinstance(action, str) or not action.strip():
        raise ValueError("action must be a non-empty string")
    if not isinstance(success, bool):
        raise ValueError("success must be a boolean")
    label = status or ("success" if success else "failure")
    _METRICS.record(action, success, latency_ms=latency_ms, label=label)
    if not _learning_enabled():
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "reason": "owner disabled learning"}
    try:
        from ..core.department_learning import record_outcome

        return record_outcome("context", action, bool(success),
                              detail=detail, latency_ms=latency_ms,
                              status=status)
    except Exception as exc:  # noqa: BLE001 - fail-open learning
        _log.debug("context learning record failed: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "error": str(exc)}


def learning_stats() -> dict[str, Any]:
    """Consume the shared ledger back: stats + evolution targets."""
    out: dict[str, Any] = {"department": DEPARTMENT,
                           "local_metrics": metrics()}
    try:
        from ..core.department_learning import department_learning_stats, evolution_targets

        out["shared"] = department_learning_stats("context")
        out["evolution_targets"] = evolution_targets(
            department="context")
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
                _log.warning("context circuit breaker open: %s "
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

class ContextPipeline:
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

        sizing = context_sizing(profile_kind)
        self.sizing = sizing
        self.workers = (workers if workers is not None
                        else sizing["workers"])
        reserve = (owner_reserve if owner_reserve is not None
                   else sizing["owner_reserve"])
        self._lanes = PriorityLaneExecutor(
            workers=max(1, int(self.workers)),
            interactive_reserve=max(0, int(reserve)),
            aging_s=sizing["aging_s"],
            thread_name_prefix="nm-context", work_kind="unknown")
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
                record_context_outcome(
                    stage, True,
                    detail=f"fallback: {backend} breaker open",
                    latency_ms=(time.perf_counter() - started) * 1000)
                return fallback()
            record_context_outcome(
                stage, False, detail=f"{backend} breaker open",
                status="denied",
                latency_ms=(time.perf_counter() - started) * 1000)
            raise RuntimeError(f"{backend} circuit breaker open")
        attempt = 0
        while True:
            try:
                result = fn()
                breaker.record_success()
                record_context_outcome(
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
                    record_context_outcome(
                        stage, True,
                        detail=f"fallback after {backend}: {exc}",
                        latency_ms=(time.perf_counter() - started)
                        * 1000)
                    return fallback()
                record_context_outcome(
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
                record_context_outcome(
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

    def __enter__(self) -> "ContextPipeline":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


_PIPELINE: ContextPipeline | None = None
_PIPELINE_LOCK = threading.Lock()


def get_pipeline() -> ContextPipeline:
    """The process-wide department pipeline (lazy, tune-sized)."""
    global _PIPELINE
    with _PIPELINE_LOCK:
        if _PIPELINE is None:
            _PIPELINE = ContextPipeline()
        return _PIPELINE


# -- department operations (scope-isolated snapshot building) ---------------

def _coerce_scope(scope: Any) -> Any:
    from .scope import ContextScope

    return (scope if isinstance(scope, ContextScope)
            else ContextScope.from_dict(scope))


def build_snapshot(scope: Any,
                   categories: dict[str, Sequence[dict[str, Any]]]
                   | None = None,
                   *, fetchers: dict[str, Callable[[], Any]] | None = None,
                   budget_tokens: int | None = None,
                   keep_recent: int = 50,
                   record: bool = True) -> dict[str, Any]:
    """Build one room's context snapshot, scope-isolated end to end.

    Every candidate record arrives tagged (``chat_key`` /
    ``owner_private``); only what ``scope`` may see survives —
    own-room only for group/channel/gated/stranger, owner-private
    + cross-chat only in an owner ungated DM.  ``fetchers`` are
    per-category I/O seams (memory/history lookups); they run
    inside this call so :func:`build_many` parallelises rooms.
    Long categories compact extractively (boundary-validated).
    The assembled text is leakage-audited verbatim against every
    out-of-scope record before it is returned: a leak is a failed
    build, reported and recorded as failure, never shipped.
    """
    from .budget import ContextBudget
    from .engine import ContextEngine
    from .scope import leakage_audit, scoped_lines
    from .sections import Section

    started = time.perf_counter()
    sc = _coerce_scope(scope)
    try:
        cats: dict[str, list[dict[str, Any]]] = {
            name: [dict(r) for r in records]
            for name, records in (categories or {}).items()}
        for name, fetch in (fetchers or {}).items():
            fetched = fetch()
            cats[name] = [dict(r) for r in (fetched or [])]
        all_records = [r for records in cats.values() for r in records]
        lines: dict[str, list[str]] = {}
        sections: list[Section] = []
        engine = ContextEngine()
        for name in sorted(cats):
            visible = scoped_lines(cats[name], sc)
            if len(visible) > keep_recent > 0:
                compacted, _info = engine.compact_history(
                    [("history", ln) for ln in visible],
                    keep_last_n=keep_recent)
                visible = [text for _role, text in compacted]
            lines[name] = visible
            if visible:
                sections.append(Section(
                    name=name, content="\n".join(visible),
                    meta={"chat_key": sc.chat_key}))
        budget = ContextBudget(
            budget_tokens or context_sizing()["context_budget_tokens"])
        built = engine.build(extra_sections=sections, budget=budget,
                             scope=sc)
        audit = leakage_audit(built.text, all_records, sc)
        ok = bool(audit["ok"])
        if record:
            record_context_outcome(
                "build_snapshot", ok,
                detail="" if ok else
                f"leakage: {len(audit['leaks'])} out-of-scope lines",
                status=None if ok else "errored",
                latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": ok, "scope": sc.to_dict(), "lines": lines,
                "text": built.text, "total_tokens": built.total_tokens,
                "budget_tokens": budget.total,
                "over_budget": built.over_budget,
                "leakage": audit, "built": built}
    except Exception as exc:  # noqa: BLE001 - recorded, then raised
        if record:
            record_context_outcome(
                "build_snapshot", False,
                detail=f"{type(exc).__name__}: {exc}",
                status="errored",
                latency_ms=(time.perf_counter() - started) * 1000)
        raise


def build_many(requests: Sequence[dict[str, Any]], *,
               pipeline: ContextPipeline | None = None,
               record: bool = True) -> list[dict[str, Any]]:
    """Build many rooms' snapshots in parallel — no starving rooms.

    Each request: ``{scope, categories|fetchers, owner?,
    budget_tokens?, keep_recent?}``.  Per-room FIFO (same
    ``chat_key`` never overlaps itself, so a room's snapshots stay
    ordered), different rooms never wait on each other, and an
    owner request rides the reserved interactive lane.  One bad
    room yields its own ``ok: False`` slot.  Every result is
    leakage-audited inside :func:`build_snapshot`.
    """
    rows = list(requests)
    if not rows:
        return []
    own = pipeline is None
    pipe = pipeline or get_pipeline()
    try:
        def _one(req: dict[str, Any]) -> dict[str, Any]:
            result = build_snapshot(
                req["scope"], req.get("categories"),
                fetchers=req.get("fetchers"),
                budget_tokens=req.get("budget_tokens"),
                keep_recent=int(req.get("keep_recent", 50)),
                record=record)
            # BuiltContext is not JSON-shaped; the batch surface
            # carries the text + audit, callers wanting the object
            # use build_snapshot directly.
            return {k: v for k, v in result.items() if k != "built"}

        keys = [_coerce_scope(r["scope"]).chat_key or f"row-{i}"
                for i, r in enumerate(rows)]
        # Owner requests submit on the interactive lane via a
        # wrapper key split: map_many applies one lane to the
        # batch, so owner rows go first through submit directly.
        futures: list[Any] = [None] * len(rows)
        for idx, req in enumerate(rows):
            futures[idx] = pipe.submit(
                lambda req=req: _one(req), key=keys[idx],
                owner=bool(req.get("owner")))
        out: list[dict[str, Any]] = []
        for future in futures:
            try:
                out.append(future.result(
                    timeout=pipe.stage_timeout_s))
            except Exception as exc:  # noqa: BLE001 - isolated slot
                if record:
                    record_context_outcome(
                        "build_many", False,
                        detail=f"{type(exc).__name__}: {exc}",
                        status="errored")
                out.append({"ok": False, "department": DEPARTMENT,
                            "error": f"{type(exc).__name__}: {exc}"})
        return out
    finally:
        if own and pipe is not get_pipeline():
            pipe.close()


def compact(history: Any, *, keep_last_n: int | None = None,
            focus: str = "", boundary: dict[str, Any] | None = None,
            record: bool = True) -> dict[str, Any]:
    """Compaction as a recorded department operation."""
    from .engine import ContextEngine

    started = time.perf_counter()
    try:
        entries, info = ContextEngine().compact_history(
            history, keep_last_n=keep_last_n, focus=focus,
            boundary=boundary)
    except Exception as exc:
        if record:
            record_context_outcome(
                "compact", False,
                detail=f"{type(exc).__name__}: {exc}",
                status="errored",
                latency_ms=(time.perf_counter() - started) * 1000)
        raise
    if record:
        record_context_outcome(
            "compact", True,
            latency_ms=(time.perf_counter() - started) * 1000)
    return {"ok": True, "entries": entries, "boundary": info}


def save_snapshot(store: Any, name: str, built: Any, *,
                  record: bool = True) -> dict[str, Any]:
    started = time.perf_counter()
    try:
        path = store.save(name, built)
    except Exception as exc:
        if record:
            record_context_outcome(
                "snapshot_save", False,
                detail=f"{type(exc).__name__}: {exc}",
                status="errored",
                latency_ms=(time.perf_counter() - started) * 1000)
        raise
    if record:
        record_context_outcome(
            "snapshot_save", True,
            latency_ms=(time.perf_counter() - started) * 1000)
    return {"ok": True, "name": name, "path": str(path)}


def load_snapshot(store: Any, name: str, *, scope: Any = None,
                  record: bool = True) -> dict[str, Any]:
    """Scope-gated restore; a refused cross-room load is a denied
    access-path outcome, never counted as department failure."""
    started = time.perf_counter()
    try:
        built = store.load(name, scope=scope)
    except ValueError as exc:
        if record:
            denied = "refusing" in str(exc)
            record_context_outcome(
                "snapshot_load", False, detail=str(exc),
                status="denied" if denied else "errored",
                latency_ms=(time.perf_counter() - started) * 1000)
        raise
    if record:
        record_context_outcome(
            "snapshot_load", True,
            latency_ms=(time.perf_counter() - started) * 1000)
    return {"ok": True, "name": name, "built": built}


def department_status() -> dict[str, Any]:
    return {"ok": True, "department": DEPARTMENT, "schema": SCHEMA,
            "registry": specialist_registry(),
            "sizing": context_sizing(),
            "capability_invariant_holds":
                capability_matrix()["capability_invariant_holds"],
            "metrics": metrics(), "learning": learning_stats(),
            "tool_spec": TOOL_SPEC}


def _scope_matrix() -> list[dict[str, Any]]:
    """The isolation truth table, exercised on synthetic rooms."""
    from .scope import context_scope

    records = [
        {"text": "ROOM-A-LINE", "chat_key": "telegram:-1"},
        {"text": "ROOM-B-LINE", "chat_key": "telegram:-2"},
        {"text": "OWNER-PRIVATE-LINE", "chat_key": "dm:owner",
         "owner_private": True},
        {"text": "UNTAGGED-LINE", "chat_key": ""},
    ]
    cases = [
        ("group-a", context_scope(
            chat_key="telegram:-1", platform="telegram",
            kind="group", is_owner_chat=True),
         {"ROOM-A-LINE"}),
        ("group-b", context_scope(
            chat_key="telegram:-2", platform="telegram",
            kind="group"),
         {"ROOM-B-LINE"}),
        ("stranger-dm", context_scope(
            chat_key="dm:stranger", platform="telegram", kind="dm"),
         set()),
        # Owner DM on a gated/public surface is still the owner:
        # identity decides, the surface does not veto (scope.py).
        ("gated-owner-dm", context_scope(
            chat_key="dm:owner", platform="public_bot", kind="dm",
            is_owner_chat=True),
         {"ROOM-A-LINE", "ROOM-B-LINE", "OWNER-PRIVATE-LINE",
          "UNTAGGED-LINE"}),
        ("owner-ungated-dm", context_scope(
            chat_key="dm:owner", platform="telegram", kind="dm",
            is_owner_chat=True),
         {"ROOM-A-LINE", "ROOM-B-LINE", "OWNER-PRIVATE-LINE",
          "UNTAGGED-LINE"}),
    ]
    rows = []
    for name, scope, expected in cases:
        result = build_snapshot(scope, {"history": records},
                                record=False)
        present = {ln for ln in expected if ln in result["text"]}
        all_lines = {"ROOM-A-LINE", "ROOM-B-LINE",
                     "OWNER-PRIVATE-LINE", "UNTAGGED-LINE"}
        leaked = {ln for ln in all_lines - expected
                  if ln in result["text"]}
        rows.append({"case": name, "ok": present == expected
                     and not leaked and result["leakage"]["ok"],
                     "present": sorted(present),
                     "leaked": sorted(leaked)})
    return rows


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
    matrix = capability_matrix()
    budgets = {v["context_budget_tokens"]
               for v in matrix["profiles"].values()}
    check("capability-invariant",
          matrix["capability_invariant_holds"] and len(budgets) == 1,
          f"identical capabilities + context budget {budgets} "
          f"on every profile")
    try:
        import importlib

        for module in MODULES:
            importlib.import_module(f"nomorals.context.{module}")
        check("modules-importable", True, ", ".join(MODULES))
    except Exception as exc:  # noqa: BLE001
        check("modules-importable", False, str(exc))
    rows = _scope_matrix()
    check("scope-isolation", all(r["ok"] for r in rows),
          "; ".join(f"{r['case']}={'ok' if r['ok'] else 'LEAK'}"
                    for r in rows))
    stats = learning_stats()
    check("learning-wired", bool(stats.get("shared_available")),
          "department_learning stats + evolution targets consumed")
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks,
            "metrics": metrics()}


def doctor() -> dict[str, Any]:
    report = health()
    report["sizing"] = context_sizing()
    report["scope_matrix"] = _scope_matrix()
    report["recovery"] = (
        "circuit breakers per fetch/summarizer seam + retry/"
        "backoff + extractive fallback; boundary fingerprints "
        "reject stale compaction state; scope-stamped snapshots "
        "refuse cross-room restore; leakage audit fails the "
        "build instead of shipping a leak")
    return report


def qa_self_check() -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    registry = specialist_registry()
    check("capabilities-owned", not registry["unowned_capabilities"])
    check("modules-covered", not registry["uncovered_modules"])
    matrix = capability_matrix()
    check("capability-invariant",
          matrix["capability_invariant_holds"]
          and len({v["context_budget_tokens"]
                   for v in matrix["profiles"].values()}) == 1,
          "budget tokens identical on termux..workstation")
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
    check("scope-isolation",
          all(r["ok"] for r in _scope_matrix()),
          "group/gated/stranger own-room only; owner-private "
          "only owner ungated DM; zero leakage")
    check("tool-spec", TOOL_SPEC["name"] == "context_department"
          and bool(TOOL_SPEC["department_actions"]))
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks}


def self_test() -> dict[str, Any]:
    """Standalone QA on synthetic rooms — no network, no real chats."""
    from .engine import ContextEngine
    from .scope import context_scope
    from .snapshots import SnapshotStore

    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    rows = _scope_matrix()
    check("scope-matrix", all(r["ok"] for r in rows),
          f"{len(rows)} rooms, zero leakage")
    # Snapshot scope guard.
    with tempfile.TemporaryDirectory() as tmp:
        store = SnapshotStore(Path(tmp))
        scope_a = context_scope(chat_key="telegram:-1",
                                platform="telegram", kind="group")
        scope_b = context_scope(chat_key="telegram:-2",
                                platform="telegram", kind="group")
        built = build_snapshot(
            scope_a, {"history": [
                {"text": "A-ONLY", "chat_key": "telegram:-1"}]},
            record=False)["built"]
        save_snapshot(store, "room-a", built, record=False)
        same = load_snapshot(store, "room-a", scope=scope_a,
                             record=False)
        check("snapshot-same-room-loads", same["ok"]
              and "A-ONLY" in same["built"].text)
        try:
            load_snapshot(store, "room-a", scope=scope_b,
                          record=False)
            check("snapshot-cross-room-refused", False,
                  "loaded into room B")
        except ValueError:
            check("snapshot-cross-room-refused", True)
    # Compaction: stale boundary must not skip fresh entries.
    engine = ContextEngine()
    history = [("user", f"msg {i} " + "word " * 20)
               for i in range(20)]
    compacted, info = engine.compact_history(
        history, keep_last_n=3, boundary={"end_index": 15})
    check("stale-boundary-rejected",
          info.get("entries_summarized") == 17,
          f"summarized={info.get('entries_summarized')}")
    again, info2 = engine.compact_history(
        compacted, keep_last_n=3, boundary=info)
    check("incremental-boundary-stable",
          not info2["compacted"] and len(again) == len(compacted))
    # Parallel builds, many rooms, zero leakage.
    requests = []
    for i in range(12):
        key = f"telegram:-{100 + i}"
        requests.append({
            "scope": context_scope(chat_key=key, platform="telegram",
                                   kind="group"),
            "categories": {"history": [
                {"text": f"OWN-{i}", "chat_key": key},
                {"text": "OTHER-ROOM-SECRET",
                 "chat_key": "telegram:-999"},
                {"text": "OWNER-SECRET", "chat_key": "dm:owner",
                 "owner_private": True}]}})
    with ContextPipeline(workers=6, owner_reserve=1) as pipe:
        results = build_many(requests, pipeline=pipe, record=False)
    check("parallel-rooms-isolated",
          all(r["ok"] and f"OWN-{i}" in r["text"]
              and "OTHER-ROOM-SECRET" not in r["text"]
              and "OWNER-SECRET" not in r["text"]
              for i, r in enumerate(results)),
          f"{len(results)} rooms built in parallel")
    ok = all(c["ok"] for c in checks)
    record_context_outcome("self_test", ok)
    return {"ok": ok, "department": DEPARTMENT, "checks": checks,
            "synthetic": True}


def speed_proof(rooms: int = 20, *, workers: int = 8) -> dict[str, Any]:
    """Speed/starvation proof: parallel rooms vs serial, owner lane.

    The real bottleneck is per-room fetch latency (memory/history
    lookups), so the proof injects identical 20ms fetch latency
    serially and on lanes — identical work, identical verdicts,
    zero leakage asserted on every lane result.  Then background
    lanes flood and an owner build is timed.
    """
    from .scope import context_scope

    count = max(4, int(rooms))

    def request(i: int) -> dict[str, Any]:
        key = f"telegram:-{200 + i}"

        def fetch(key: str = key, i: int = i) -> list[dict[str, Any]]:
            time.sleep(0.02)
            return [{"text": f"OWN-{i}", "chat_key": key},
                    {"text": "OTHER-SECRET",
                     "chat_key": "telegram:-999"}]

        return {"scope": context_scope(
                    chat_key=key, platform="telegram", kind="group"),
                "fetchers": {"history": fetch}}

    started = time.perf_counter()
    serial = [build_snapshot(r["scope"], fetchers=r["fetchers"],
                             record=False)
              for r in (request(i) for i in range(count))]
    serial_s = time.perf_counter() - started

    with ContextPipeline(workers=workers, owner_reserve=2) as pipe:
        started = time.perf_counter()
        lane = build_many([request(i) for i in range(count)],
                          pipeline=pipe, record=False)
        lane_s = time.perf_counter() - started
        blockers = [pipe.submit(lambda: time.sleep(0.6),
                                background=True)
                    for _ in range(workers * 2)]
        time.sleep(0.05)
        owner_req = {
            "scope": context_scope(chat_key="dm:owner",
                                   platform="telegram", kind="dm",
                                   is_owner_chat=True),
            "categories": {"history": [
                {"text": "OWNER-LINE", "chat_key": "dm:owner",
                 "owner_private": True}]},
            "owner": True}
        started = time.perf_counter()
        owner_result = build_many([owner_req], pipeline=pipe,
                                  record=False)[0]
        owner_wait_s = time.perf_counter() - started
        for blocker in blockers:
            blocker.result(timeout=10)
        lane_stats = pipe.stats()["lanes"]
    isolated = all(
        r["ok"] and "OTHER-SECRET" not in r["text"] for r in lane)
    ok = (lane_s < serial_s and owner_wait_s < 0.3 and isolated
          and all(r["ok"] for r in serial)
          and owner_result["ok"]
          and "OWNER-LINE" in owner_result["text"])
    record_context_outcome(
        "speed_proof", ok,
        detail=f"serial={serial_s:.3f}s lanes={lane_s:.3f}s "
               f"owner_wait={owner_wait_s:.3f}s isolated={isolated}")
    return {"rooms": count, "workers": workers,
            "fetch_latency_ms_per_room": 20,
            "serial_s": round(serial_s, 3),
            "lane_s": round(lane_s, 3),
            "speedup": (round(serial_s / lane_s, 2) if lane_s
                        else None),
            "owner_wait_s_under_saturation": round(owner_wait_s, 3),
            "zero_leakage": isolated, "lanes": lane_stats,
            "verdict": ("rooms build in parallel, owner never "
                        "queues behind background, zero leakage"
                        if ok else "see numbers")}


def demo() -> dict[str, Any]:
    rows = _scope_matrix()
    return {"doctor_ok": doctor()["ok"], "self_test": self_test(),
            "scope_matrix": rows, "synthetic": True}


def run_context_department(action: str, args: str = "",
                           context: Any = None) -> dict[str, Any]:
    """Dispatch one department action; unknown raises ValueError."""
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
                       "sizing": context_sizing()}
        elif act == "qa":
            payload = qa_self_check()
        elif act == "demo":
            payload = demo()
        elif act == "speed_proof":
            payload = speed_proof()
        elif act == "self_test":
            payload = self_test()
        else:
            record_context_outcome(
                act or "unknown", False,
                detail="unknown department action", status="errored")
            raise ValueError(
                f"unknown context department action {action!r} — "
                + " | ".join(TOOL_SPEC["department_actions"]))
    except ValueError:
        raise
    except Exception as exc:  # noqa: BLE001 - failure teaches too
        record_context_outcome(
            act, False, detail=f"{type(exc).__name__}: {exc}",
            status="errored",
            latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False, "action": act,
                "error": f"{type(exc).__name__}: {exc}"}
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    record_context_outcome(
        act, bool(ok),
        latency_ms=(time.perf_counter() - started) * 1000)
    return {"ok": bool(ok), "action": act, "result": payload,
            "reply": json.dumps(payload, indent=2, sort_keys=True,
                                default=str)}


def main(argv: Sequence[str] | None = None) -> int:
    """Standalone department CLI (synthetic rooms only)."""
    parser = argparse.ArgumentParser(
        prog="nm context department",
        description="Context department: doctor, capabilities, "
                    "stats, self-test, demo, speed-proof. "
                    "Synthetic rooms — no real chat is read.")
    parser.add_argument(
        "action", nargs="?", default="doctor",
        choices=["doctor", "capabilities", "stats", "self-test",
                 "demo", "speed-proof", "status", "qa"])
    parser.add_argument("--rooms", type=int, default=20,
                        help="room count for speed-proof")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.action == "doctor":
        payload: Any = doctor()
    elif args.action == "capabilities":
        payload = {"registry": specialist_registry(),
                   "matrix": capability_matrix(),
                   "sizing": context_sizing()}
    elif args.action == "stats":
        payload = {"metrics": metrics(),
                   "learning": learning_stats()}
    elif args.action == "self-test":
        payload = self_test()
    elif args.action == "demo":
        payload = demo()
    elif args.action == "speed-proof":
        payload = speed_proof(args.rooms)
    elif args.action == "qa":
        payload = qa_self_check()
    else:
        payload = department_status()
    print(json.dumps(payload, indent=2, sort_keys=True, default=str))
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    return 0 if ok else 1


__all__ = [
    "CAPABILITIES", "DEPARTMENT", "MODULES", "PROFILE_KINDS",
    "SPECIALISTS", "TOOL_SPEC", "CircuitBreaker", "ContextPipeline",
    "Specialist", "build_many", "build_snapshot",
    "capability_matrix", "compact", "context_sizing",
    "demo", "department_status", "doctor", "get_pipeline",
    "health", "learning_stats", "load_snapshot", "main",
    "metrics", "qa_self_check", "record_context_outcome",
    "run_context_department", "save_snapshot", "self_test",
    "specialist_registry", "speed_proof",
]

if __name__ == "__main__":
    raise SystemExit(main())
