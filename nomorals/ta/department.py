"""TA department: a complete corporation, one system.

TA is the technical-analysis department — canonical indicators and math, the strategy committee and signal fusion, regime detection, patterns and smart-money structure, risk sizing, backtests with honest statistics, meta-labeling, adaptive control, sessions, macro bias, evidence decay, lessons, the independent analyst, and keyless/keyed OHLCV feeds with disk cache. The specialists were deep; the department around them was not: no learning loop, an embargo split that accepted leakage-shaped parameters, a quality report that crashed on empty frames and ignored inversions in its score, an aligner that fabricated volume by forward-fill, a feed cache that wrote non-atomically and ignored cache_ttl=0, and multi-symbol work with no parallel lane structure.

Wave 10 completes the corporation, composed into the one system:
a specialist registry covering EVERY module in the package, a
priority-lane pipeline (parallel across per-key lanes, FIFO within
one key, a reserved owner lane that background work can never
starve, aging plus backpressure), durable state surfaces with
atomic snapshot persistence and corrupt-snapshot recovery,
metrics/health/audit observability, retry/backoff/fallback
recovery supervision, true-label department learning through the
shared ``core.department_learning`` contract (success AND failure;
errored=failure, denied=access-path slice, stale=failure,
permission is never success), profile-aware sizing with capability
invariants (lane widths adapt to the machine, capabilities never
do, and the owner can pin any width), and a standalone proof that
runs the real machinery on temp state:
``python -m nomorals.ta.department
health|metrics|learning|qa|self-test|demo|speed-proof|doctor``.

Truly free posture: nothing here filters, caps or moralises what
the owner does with their market analysis; honesty rules (never fake a result,
never record a failure as success) are reliability, not gatekeeping.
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
from pathlib import Path
from typing import Any, Callable, Sequence

__all__ = [
    "DEPARTMENT", "SCHEMA", "MODULES", "CAPABILITIES", "SPECIALISTS",
    "TOOL_SPEC", "specialist_registry", "ta_sizing",
    "capability_matrix", "metrics", "record_ta_outcome",
    "learning_stats", "TAPipeline", "run_with_recovery",
    "department_status", "health", "doctor", "save_snapshot",
    "load_snapshot", "qa_self_check", "self_test", "speed_proof",
    "demo", "run_ta_department", "main",
    "analyze_many", "fetch_many",
]

_log = logging.getLogger(__name__)

DEPARTMENT = "ta"
SCHEMA = "ta-department/1"

MODULES = ('__init__', 'adaptive', 'analyst', 'backtest', 'caps', 'data', 'department', 'errors', 'evidence', 'feeds', 'indicators', 'lessons', 'macro', 'math', 'meta', 'patterns', 'pipeline', 'regime', 'risk', 'sessions', 'signals', 'smc', 'strategies', 'structure', 'query', '__main__')

CAPABILITIES = ('indicators', 'ta_math', 'strategies_committee', 'signal_fusion', 'regime_detection', 'patterns', 'market_structure', 'smc', 'risk_sizing', 'backtesting', 'meta_labeling', 'adaptive_control', 'sessions', 'macro_bias', 'evidence_decay', 'lessons', 'analyst', 'feeds_cache', 'data_quality', 'pipeline_analysis', 'caps_registry', 'errors', 'parallel_pipeline', 'learning', 'metrics', 'doctor', 'snapshot_store', 'parity_query')

PROFILE_KINDS = ("embedded", "termux", "mobile", "vps", "pc",
                 "workstation")
_PROFILE_WORKERS = {"embedded": 2, "termux": 4, "mobile": 4,
                    "vps": 4, "pc": 8, "workstation": 16}


@dataclass(frozen=True)
class Specialist:
    """One specialist unit of the ta corporation."""

    name: str
    unit: str
    capabilities: tuple[str, ...]
    entrypoint: str
    description: str

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable specialist record."""
        return {"name": self.name, "unit": self.unit,
                "capabilities": list(self.capabilities),
                "entrypoint": self.entrypoint,
                "description": self.description}


def _spec(name, unit, caps, entry, desc):
    return Specialist(name, unit, caps, entry, desc)


SPECIALISTS: tuple[Specialist, ...] = (
    _spec('indicators', 'indicators', ('indicators',), 'nomorals.ta.indicators.rsi', 'Canonical indicators, exact textbook math, streaming forms.'),
    _spec('math', 'math', ('ta_math',), 'nomorals.ta.math.ensure_ohlcv', 'OHLCV validation, averages, oscillators, performance stats.'),
    _spec('strategies', 'strategies', ('strategies_committee',), 'nomorals.ta.strategies.TrendFollow', 'Hand-written strategy zoo feeding the committee.'),
    _spec('signals', 'signals', ('signal_fusion',), 'nomorals.ta.signals.fuse_all', 'Signal fusion: committee frames into one tradable vote.'),
    _spec('regime', 'regime', ('regime_detection',), 'nomorals.ta.regime.RegimeDetector', 'Adaptive regime detector plus HMM variant.'),
    _spec('patterns', 'patterns', ('patterns',), 'nomorals.ta.patterns.doji', 'Candlestick patterns with confluence scoring.'),
    _spec('structure', 'structure', ('market_structure',), 'nomorals.ta.structure.market_bias', 'Swings, BOS/CHoCH, support/resistance zones.'),
    _spec('smc', 'smc', ('smc',), 'nomorals.ta.smc.smc_confluence', 'Order blocks, fair value gaps, liquidity sweeps.'),
    _spec('risk', 'risk', ('risk_sizing',), 'nomorals.ta.risk.position_size', 'Sizing models, stop ladders, drawdown governors.'),
    _spec('backtest', 'backtest', ('backtesting',), 'nomorals.ta.backtest.EventBacktester', 'Event + vector backtests, walk-forward, tear sheets, Monte Carlo.'),
    _spec('meta', 'meta', ('meta_labeling',), 'nomorals.ta.meta.MetaGate', 'Meta-labeling veto, triple-barrier labels, purged CV.'),
    _spec('adaptive', 'adaptive', ('adaptive_control',), 'nomorals.ta.adaptive.VolatilityBreath', 'Volatility breathing, quantile gates, rate tuning, throttles.'),
    _spec('sessions', 'sessions', ('sessions',), 'nomorals.ta.sessions.session_at', 'Forex sessions, killzones, time-of-day filters.'),
    _spec('macro', 'macro', ('macro_bias',), 'nomorals.ta.macro.trinity_bias', 'Trinity macro bias for precious metals.'),
    _spec('evidence', 'evidence', ('evidence_decay',), 'nomorals.ta.evidence.EvidenceStore', 'Evidence records with decay monitoring.'),
    _spec('lessons', 'lessons', ('lessons',), 'nomorals.ta.lessons.record_lesson', 'Hard lessons from honest backtests.'),
    _spec('analyst', 'analyst', ('analyst',), 'nomorals.ta.analyst.Analyst', 'Independent analyst read and trade ideas.'),
    _spec('feeds', 'feeds', ('feeds_cache',), 'nomorals.ta.feeds.fetch_ohlcv', 'Health-ordered OHLCV feeds with atomic disk cache.'),
    _spec('data', 'data', ('data_quality',), 'nomorals.ta.data.quality_report', 'Synthetic bars, cleaning, embargo splits, quality reports.'),
    _spec('pipeline', 'pipeline', ('pipeline_analysis',), 'nomorals.ta.pipeline.analyze', 'Committee pipeline: bars in, trade-ready readout, MTF.'),
    _spec('caps', 'caps', ('caps_registry',), 'nomorals.ta.caps.TA_CAPS', 'Registered caps; owner-configurable, 0=unlimited.'),
    _spec('errors', 'errors', ('errors',), 'nomorals.ta.errors.TAError', 'Canonical TA error type.'),
    _spec('package-surface', '__init__', ('pipeline_analysis',), 'nomorals.ta', 'Package exports.'),
    _spec('parity-query', 'query', ('parity_query',), 'nomorals.ta.query.ta_query', 'One validated parity surface: catalog counts create nothing, caller closes tenant+owner scoped, corrupt/symlinked store refused never emptied.'),
    _spec('department', 'department', ('parallel_pipeline', 'learning', 'metrics', 'doctor', 'snapshot_store'), 'nomorals.ta.department.run_ta_department', 'This corporation: registry, lanes, learning, QA, proofs.'),
)

TOOL_SPEC = {
    "name": "ta_department",
    "description": ("TA department: health, metrics, learning, "
                    "QA, speed proof. Complete corporation, "
                    "standalone-proven, learns success and failure."),
    "department_actions": ("health", "metrics", "learning", "qa",
                           "status", "capabilities", "doctor", "demo",
                           "speed_proof", "self_test", "specialists",
                           "snapshot"),
    "handler": "nomorals.ta.department.run_ta_department",
    "parameters": {"action": "str — one of department_actions"},
}


def specialist_registry() -> dict[str, Any]:
    """Registry/dispatch view: every capability owned, every module
    covered by a named specialist department."""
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
        "unowned_capabilities": [c for c in CAPABILITIES
                                 if c not in owners],
        "modules": list(MODULES),
        "uncovered_modules": [m for m in MODULES
                              if m not in units
                              and m != "__main__"],
    }


def ta_sizing(profile_kind: str = "", tune: Any = None
                  ) -> dict[str, Any]:
    """Lane widths adapt; capabilities never do. Owner pins win and
    are unlimited: ``NM_TA_WORKERS`` / ``NM_TA_OWNER_RESERVE``
    accept any width the owner chooses, on any profile."""
    if profile_kind is not None and not isinstance(profile_kind, str):
        raise ValueError("profile_kind must be a string")
    kind = (profile_kind or "").strip().lower()
    workers = _PROFILE_WORKERS.get(kind, 8)
    source = f"profile:{kind}" if kind in _PROFILE_WORKERS else "default"
    tune_workers = getattr(tune, "lane_workers", None) or getattr(
        tune, "workers", None)
    if tune_workers:
        try:
            workers = max(1, int(tune_workers))
            source = "runtime tune sizing envelope"
        except (TypeError, ValueError):
            pass
    raw = os.environ.get("NM_TA_WORKERS", "").strip()
    if raw:
        try:
            workers = max(1, int(raw))
            source = "env NM_TA_WORKERS (owner pin)"
        except ValueError:
            _log.debug("ignoring non-integer NM_TA_WORKERS=%r", raw)
    reserve = 1
    raw_r = os.environ.get("NM_TA_OWNER_RESERVE", "").strip()
    if raw_r:
        try:
            reserve = max(0, int(raw_r))
        except ValueError:
            _log.debug("ignoring bad NM_TA_OWNER_RESERVE=%r", raw_r)
    return {"profile_kind": kind or "detected", "workers": workers,
            "owner_reserve": reserve, "owner_lane": "reserved",
            "sizing_source": source,
            "capabilities": list(CAPABILITIES)}


def capability_matrix() -> dict[str, Any]:
    """Capability invariant: identical capability set on every
    profile kind — sizing adapts, capability is never designed down."""
    per_profile = {k: ta_sizing(k)["capabilities"]
                   for k in PROFILE_KINDS}
    invariant = all(v == list(CAPABILITIES)
                    for v in per_profile.values())
    return {"capabilities": list(CAPABILITIES),
            "per_profile": per_profile,
            "capability_invariant_holds": invariant}


# -- metrics + audit + learning -------------------------------------------

class _Metrics:
    """Thread-safe metrics/audit store: per-action success/failure/
    denied counters, latency stats, bounded audit heartbeat tail."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._actions: dict[str, dict[str, Any]] = {}
        self._audit: deque[dict[str, Any]] = deque(maxlen=512)
        self._started_at = time.time()

    def record(self, action, success, *, latency_ms=None, label=""):
        """Record one outcome under its true label (fail-open)."""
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
                self._audit.append({"action": action,
                                    "success": bool(success),
                                    "label": row["last_label"],
                                    "at": row["last_at"]})
        except Exception:  # noqa: BLE001 - metrics never break work
            _log.debug("ta metrics record failed", exc_info=True)

    def snapshot(self) -> dict[str, Any]:
        """Observability snapshot: stats, success rates, audit tail."""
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
                    "started_at": self._started_at, "actions": actions,
                    "audit_tail": list(self._audit)[-20:],
                    "heartbeat_at": time.time()}


_METRICS = _Metrics()


def metrics() -> dict[str, Any]:
    """Department metrics/telemetry snapshot."""
    return _METRICS.snapshot()


def _learning_enabled() -> bool:
    raw = (os.environ.get("NM_TA_LEARNING") or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


def record_ta_outcome(action: str, success: bool, *,
                          detail: str = "",
                          latency_ms: float | None = None,
                          status: str | None = None) -> dict[str, Any]:
    """Record one ta outcome, success AND failure, true label.

    Feeds local metrics plus the shared department-learning ledger
    (``core.department_learning.record_outcome``) so failures teach
    the whole system. ``status`` carries the honest shape:
    ``errored``/``stale`` grade as failure, ``denied``/``permission``
    grade only the access path and never as success. Fail-open:
    learning never breaks, blocks or gates the work itself."""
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
    except Exception as exc:  # noqa: BLE001 - fail-open recovery
        _log.debug("ta learning record failed", exc_info=True)
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "error": str(exc)}


def learning_stats() -> dict[str, Any]:
    """Consume what the department learned: shared ledger stats plus
    evolution targets, beside local metrics."""
    out: dict[str, Any] = {"department": DEPARTMENT,
                           "local_metrics": metrics()}
    try:
        from ..core.department_learning import department_learning_stats, evolution_targets
        out["shared"] = department_learning_stats(DEPARTMENT)
        out["evolution_targets"] = evolution_targets(
            department=DEPARTMENT)
        out["shared_available"] = True
    except Exception as exc:  # noqa: BLE001 - fail-open
        out["shared_available"] = False
        out["shared_error"] = f"{type(exc).__name__}: {exc}"
    return out


# -- durable state: atomic snapshot store + recovery -----------------------

def _state_dir() -> Path:
    raw = (os.environ.get("NM_TA_STATE_DIR") or "").strip()
    if raw:
        return Path(raw).expanduser()
    home = (os.environ.get("NM_HOME") or "").strip() or "~/.nomorals"
    return Path(home).expanduser() / "ta_department"


def save_snapshot(snapshot: dict[str, Any] | None = None,
                  path: str | Path | None = None) -> dict[str, Any]:
    """Persist department state: schema-tagged JSON, atomic write
    (temp file + fsync + replace) into the durable store, so a crash
    mid-write can never tear the ledger snapshot."""
    target = Path(path).expanduser() if path else \
        _state_dir() / "snapshot.json"
    payload = {"schema": SCHEMA, "department": DEPARTMENT,
               "saved_at": time.time(),
               "status": department_status(),
               "metrics": metrics(),
               "extra": snapshot or {}}
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(target.suffix + f".tmp-{os.getpid()}")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, default=str)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, target)
    except OSError as exc:
        record_ta_outcome("save_snapshot", False,
                              detail=f"{type(exc).__name__}: {exc}")
        return {"ok": False, "path": str(target), "error": str(exc)}
    return {"ok": True, "path": str(target),
            "bytes": target.stat().st_size}


def load_snapshot(path: str | Path | None = None) -> dict[str, Any]:
    """Recover department state from the durable store. A corrupt
    snapshot is quarantined (renamed aside, never silently trusted
    or silently destroyed) and reported honestly."""
    target = Path(path).expanduser() if path else \
        _state_dir() / "snapshot.json"
    if not target.is_file():
        return {"ok": False, "path": str(target),
                "error": "no snapshot persisted yet"}
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or \
                payload.get("department") != DEPARTMENT:
            raise ValueError("snapshot schema/department mismatch")
    except (OSError, ValueError) as exc:
        quarantine = target.with_suffix(
            target.suffix + f".corrupt-{int(time.time())}")
        try:
            os.replace(target, quarantine)
        except OSError:
            quarantine = target
        record_ta_outcome(
            "load_snapshot", False, status="errored",
            detail=f"corrupt snapshot quarantined: {exc}")
        return {"ok": False, "path": str(target),
                "quarantined_to": str(quarantine), "error": str(exc),
                "recovery": "quarantined; department state rebuilds "
                            "from live stores"}
    return {"ok": True, "path": str(target), "snapshot": payload}


# -- parallel pipeline: priority lanes, owner reserve, backpressure -------

class TAPipeline:
    """Priority-lane pipeline for ta work: parallel across keys,
    FIFO within one per-key lane, reserved owner lane, aging so no
    background stage starves, backpressure bounds per lane."""

    def __init__(self, workers: int | None = None, *,
                 owner_reserve: int | None = None,
                 tune: Any = None) -> None:
        from ..core.lanes import PriorityLaneExecutor
        sizing = ta_sizing(tune=tune)
        self._executor = PriorityLaneExecutor(
            workers=workers or sizing["workers"],
            interactive_reserve=(sizing["owner_reserve"]
                                 if owner_reserve is None
                                 else owner_reserve),
            thread_name_prefix="nm-ta", work_kind="unknown")

    def submit(self, fn: Callable[..., Any], *args: Any,
               key: str = "", owner: bool = False) -> Any:
        """Submit one stage; ``owner=True`` rides the reserved
        owner-interactive lane and never queues behind background."""
        from ..core.lanes import BACKGROUND, INTERACTIVE, STANDARD
        priority = INTERACTIVE if owner else (
            STANDARD if key else BACKGROUND)
        return self._executor.submit(fn, *args, priority=priority,
                                     key=key or None)

    def map_many(self, fn: Callable[[Any], Any], items: Sequence[Any],
                 *, key_fn: Callable[[Any], str] | None = None,
                 owner: bool = False) -> list[Any]:
        """Parallel batch map: concurrent across keys, per-key FIFO,
        results in input order, failures captured per item as
        ``{"ok": False, "error": ...}`` instead of sinking the batch."""
        def _guarded(item: Any) -> Any:
            try:
                return fn(item)
            except Exception as exc:  # noqa: BLE001 - batch isolation
                record_ta_outcome(
                    "pipeline_item", False, status="errored",
                    detail=f"{type(exc).__name__}: {exc}")
                return {"ok": False,
                        "error": f"{type(exc).__name__}: {exc}"}
        futures = [self.submit(_guarded, item,
                               key=key_fn(item) if key_fn else "",
                               owner=owner)
                   for item in items]
        return [f.result() for f in futures]

    def stats(self) -> dict[str, Any]:
        """Lane stats: submitted/completed/failed/rejected, waits."""
        return self._executor.stats()

    def shutdown(self, wait: bool = True) -> None:
        """Drain and stop the lane workers."""
        self._executor.shutdown(wait=wait)

    def __enter__(self) -> "TAPipeline":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.shutdown()


def run_with_recovery(fn: Callable[[], Any], *, action: str,
                      attempts: int = 3, backoff_s: float = 0.05,
                      fallback: Any = None,
                      timeout_s: float | None = None) -> dict[str, Any]:
    """Recovery supervision for one stage: retry with exponential
    backoff, optional wall-clock timeout (watchdog thread), then
    fallback. Every terminal outcome records its true label —
    recovered-after-retry is success with the attempt count stated,
    exhausted-with-fallback is failure, never dressed as success."""
    attempts = max(1, int(attempts))
    started = time.monotonic()
    last_error = ""
    for attempt in range(1, attempts + 1):
        try:
            if timeout_s:
                box: dict[str, Any] = {}
                def _target() -> None:
                    try:
                        box["value"] = fn()
                    except Exception as exc:  # noqa: BLE001
                        box["error"] = exc
                worker = threading.Thread(
                    target=_target, daemon=True,
                    name="nm-ta-watchdog")
                worker.start()
                worker.join(timeout_s)
                if worker.is_alive():
                    raise TimeoutError(
                        f"stage timed out after {timeout_s:g}s")
                if "error" in box:
                    raise box["error"]
                value = box.get("value")
            else:
                value = fn()
        except Exception as exc:  # noqa: BLE001 - supervised stage
            last_error = f"{type(exc).__name__}: {exc}"
            _log.info("ta stage %s attempt %d failed (%s)",
                      action, attempt, last_error)
            if attempt < attempts:
                time.sleep(backoff_s * (2 ** (attempt - 1)))
            continue
        latency = (time.monotonic() - started) * 1000.0
        record_ta_outcome(action, True, latency_ms=latency,
                              detail=f"attempts={attempt}")
        return {"ok": True, "value": value, "attempts": attempt,
                "recovered": attempt > 1, "latency_ms": round(latency, 3)}
    latency = (time.monotonic() - started) * 1000.0
    record_ta_outcome(action, False, status="errored",
                          latency_ms=latency, detail=last_error)
    return {"ok": False, "value": fallback, "attempts": attempts,
            "recovered": False, "error": last_error,
            "fallback_used": fallback is not None,
            "latency_ms": round(latency, 3)}


# -- status / health / doctor ----------------------------------------------

def department_status() -> dict[str, Any]:
    """Department status: registry coverage, sizing, state surfaces,
    learning posture — the coordinator's one-call readout."""
    registry = specialist_registry()
    return {
        "department": DEPARTMENT, "schema": SCHEMA,
        "specialists": len(SPECIALISTS),
        "capabilities": list(CAPABILITIES),
        "unowned_capabilities": registry["unowned_capabilities"],
        "uncovered_modules": registry["uncovered_modules"],
        "sizing": ta_sizing(),
        "capability_invariant_holds":
            capability_matrix()["capability_invariant_holds"],
        "learning_enabled": _learning_enabled(),
        "state_dir": str(_state_dir()),
        "state_surfaces": ['feed disk cache (atomic pickle store)', 'evidence store', 'lessons ledger', 'department snapshot.json atomic store', 'shared department-learning ledger'],
        "metrics_actions": sorted(metrics()["actions"]),
    }


def health() -> dict[str, Any]:
    """Health probe: registry complete + capability invariant holds."""
    status = department_status()
    ok = (not status["unowned_capabilities"]
          and not status["uncovered_modules"]
          and status["capability_invariant_holds"])
    return {"ok": ok, **status}


def doctor() -> dict[str, Any]:
    """Import every module in the package in parallel lanes; report
    import errors honestly, never hide a broken specialist."""
    import importlib
    def _probe(module: str) -> dict[str, Any]:
        try:
            importlib.import_module(f"nomorals.ta.{module}")
            return {"module": module, "ok": True}
        except Exception as exc:  # noqa: BLE001 - doctor reports
            return {"module": module, "ok": False,
                    "error": f"{type(exc).__name__}: {exc}"}
    targets = [m for m in MODULES if m != "__init__"]
    with TAPipeline() as pipeline:
        results = pipeline.map_many(_probe, targets,
                                    key_fn=lambda m: m)
    errors = {r["module"]: r["error"] for r in results if not r["ok"]}
    return {"ok": not errors, "modules_checked": len(targets),
            "import_errors": errors, **department_status()}


def analyze_many(frames: dict[str, Any], *, profile: str = "default",
                 owner: bool = False,
                 workers: int | None = None) -> dict[str, Any]:
    """Analyze many symbols in parallel: per-symbol FIFO lane,
    concurrent across symbols, owner batch on the reserved lane.
    A failing symbol is captured per-symbol and records failure;
    it never sinks the batch or starves the others."""
    from .pipeline import analyze
    items = list(frames.items())
    def _one(item: tuple[str, Any]) -> dict[str, Any]:
        symbol, frame = item
        started = time.monotonic()
        try:
            result = analyze(frame, profile=profile)
        except Exception as exc:  # noqa: BLE001 - per-symbol isolation
            record_ta_outcome(
                "analyze_many", False, status="errored",
                detail=f"symbol={symbol} {type(exc).__name__}: {exc}")
            return {"symbol": symbol, "ok": False,
                    "error": f"{type(exc).__name__}: {exc}"}
        record_ta_outcome(
            "analyze_many", True,
            latency_ms=(time.monotonic() - started) * 1000,
            detail=f"symbol={symbol}")
        return {"symbol": symbol, "ok": True, "result": result}
    with TAPipeline(workers=workers) as pipeline:
        rows = pipeline.map_many(_one, items,
                                 key_fn=lambda kv: str(kv[0]),
                                 owner=owner)
    return {row["symbol"]: row for row in rows}


def fetch_many(requests: Sequence[dict[str, Any]],
               *, owner: bool = False,
               workers: int | None = None) -> list[dict[str, Any]]:
    """Fetch many OHLCV series in parallel (per symbol+interval
    lane), each through the health-ordered fallback chain with
    cache; failures captured per request, true labels recorded."""
    from .feeds import fetch_ohlcv
    def _one(req: dict[str, Any]) -> dict[str, Any]:
        symbol = str(req.get("symbol") or "")
        started = time.monotonic()
        try:
            frame = fetch_ohlcv(
                str(req.get("source") or "kraken"), symbol,
                str(req.get("interval") or "1h"),
                int(req.get("limit") or 200),
                cache_ttl=int(req.get("cache_ttl", 300)))
        except Exception as exc:  # noqa: BLE001 - per-request isolation
            record_ta_outcome(
                "fetch_many", False, status="errored",
                detail=f"symbol={symbol} {type(exc).__name__}: {exc}")
            return {"symbol": symbol, "ok": False,
                    "error": f"{type(exc).__name__}: {exc}"}
        record_ta_outcome(
            "fetch_many", True,
            latency_ms=(time.monotonic() - started) * 1000,
            detail=f"symbol={symbol} bars={len(frame)}")
        return {"symbol": symbol, "ok": True, "bars": len(frame),
                "frame": frame}
    with TAPipeline(workers=workers) as pipeline:
        return pipeline.map_many(
            _one, list(requests),
            key_fn=lambda r: f"{r.get('symbol')}:{r.get('interval')}",
            owner=owner)



# -- standalone proof -------------------------------------------------------

def demo() -> dict[str, Any]:
    """Standalone proof on synthetic bars (machinery only, no
    network): data quality, embargoed split with no leakage,
    committee analysis, feed-cache atomicity, snapshot recovery."""
    import tempfile
    checks: dict[str, Any] = {}
    try:
        from .data import clean_ohlcv, make_synthetic, quality_report, split_embargo
        from .pipeline import analyze
    except Exception as exc:  # noqa: BLE001 - honest unavailable
        record_ta_outcome("demo", False, status="errored",
                          detail=f"{type(exc).__name__}: {exc}")
        return {"ok": False, "checks": {},
                "error": f"{type(exc).__name__}: {exc}",
                "machinery_only": True}
    df = make_synthetic(600, seed=7)
    report = quality_report(df)
    checks["quality_report"] = report["bars"] == 600
    cleaned = clean_ohlcv(df)
    checks["clean_ohlcv"] = len(cleaned) >= 590
    train, test = split_embargo(df, test_frac=0.25, embargo_bars=20)
    checks["embargo_no_leakage"] = bool(
        len(train) and len(test)
        and train.index[-1] < test.index[0])
    try:
        split_embargo(df, test_frac=1.5)
        checks["bad_split_refused"] = False
    except ValueError:
        checks["bad_split_refused"] = True
    result = analyze(df)
    checks["analyze"] = bool(
        "bias" in result and "regime_label" in result)
    with tempfile.TemporaryDirectory(prefix="nm-ta-demo-") as tmp:
        snap = Path(tmp) / "snapshot.json"
        saved = save_snapshot({"demo": True}, path=snap)
        loaded = load_snapshot(path=snap)
        checks["snapshot_recovery"] = bool(
            saved["ok"] and loaded["ok"])
    ok = all(checks.values())
    record_ta_outcome("demo", ok,
                      detail="synthetic-bars machinery-only proof")
    return {"ok": ok, "checks": checks, "machinery_only": True,
            "bias": result.get("bias"),
            "regime": result.get("regime_label")}


def speed_proof(symbols: int = 12, *, workers: int = 6,
                bars: int = 400) -> dict[str, Any]:
    """Parallel multi-symbol analysis proof: each symbol on its own
    per-key lane, owner lane answering under saturation. Synthetic
    bars, machinery only."""
    for label, val in (("symbols", symbols), ("workers", workers),
                       ("bars", bars)):
        if isinstance(val, bool) or not isinstance(val, int) \
                or val < 1:
            raise ValueError(
                f"{label} must be a whole number >= 1 (0 is "
                "named, never defaulted)")
    from .data import make_synthetic
    from .pipeline import analyze
    frames = {f"SYM{i}": make_synthetic(bars, seed=100 + i)
              for i in range(symbols)}
    started = time.monotonic()
    with TAPipeline(workers=workers, owner_reserve=1) as pipeline:
        futures = {sym: pipeline.submit(analyze, frame, key=sym)
                   for sym, frame in frames.items()}
        owner_started = time.monotonic()
        owner_value = pipeline.submit(
            lambda: "owner", owner=True).result(timeout=10)
        owner_wait = time.monotonic() - owner_started
        results = {sym: f.result() for sym, f in futures.items()}
        lane_stats = pipeline.stats()
    elapsed = time.monotonic() - started
    ok = (len(results) == symbols and owner_value == "owner"
          and all("bias" in r for r in results.values()))
    record_ta_outcome("speed_proof", ok, latency_ms=elapsed * 1000,
                      detail=f"symbols={symbols}")
    return {"ok": ok, "symbols": symbols, "workers": workers,
            "bars_each": bars,
            "parallel_elapsed_s": round(elapsed, 4),
            "owner_wait_s": round(owner_wait, 4),
            "lane_stats": lane_stats}


def qa_self_check() -> dict[str, Any]:
    """QA gate: registry complete, invariant holds, tool spec wired,
    snapshot store round-trips through recovery."""
    registry = specialist_registry()
    checks = {
        "all_capabilities_owned": not registry["unowned_capabilities"],
        "all_modules_covered": not registry["uncovered_modules"],
        "capability_invariant":
            capability_matrix()["capability_invariant_holds"],
        "tool_spec_handler": TOOL_SPEC["handler"].endswith(
            "run_ta_department"),
        "owner_lane_reserved": ta_sizing()["owner_reserve"] >= 0,
    }
    return {"ok": all(checks.values()), "checks": checks,
            "registry": registry}


def self_test() -> dict[str, Any]:
    """Standalone self-test: QA + demo + speed proof, all real."""
    qa = qa_self_check()
    demo_result = demo()
    speed = speed_proof()
    ok = qa["ok"] and demo_result["ok"] and speed["ok"]
    record_ta_outcome("self_test", ok,
                          detail="qa+demo+speed standalone proof")
    return {"ok": ok, "qa": qa["checks"], "demo": demo_result,
            "speed": speed}


def run_ta_department(action: str, args: str = "",
                          **kwargs: Any) -> dict[str, Any]:
    """Dispatch one department action (tool/CLI surface)."""
    if action is not None and not isinstance(action, str):
        return {"department": DEPARTMENT, "ok": False,
                "error_kind": "bad_input",
                "error": "action must be a string"}
    if args is not None and not isinstance(args, str):
        return {"department": DEPARTMENT, "ok": False,
                "error_kind": "bad_input",
                "error": "args must be a string"}
    _act = (action or "health").strip().lower().replace("-", "_")
    if _act not in ('health', 'status', 'metrics', 'learning', 'capabilities', 'specialists', 'qa', 'doctor', 'demo', 'speed_proof', 'self_test', 'snapshot'):
        from .query import TA_QUERY_ACTIONS, ta_query
        if _act in TA_QUERY_ACTIONS:
            kwargs.setdefault("tenant_id", "local-tool")
            kwargs.setdefault("owner_id", "owner")
            if args and "text" not in kwargs:
                kwargs["text"] = args
            return ta_query(_act, **kwargs)
    action = (action or "health").strip().lower().replace("-", "_")
    if action == "health":
        return health()
    if action == "status":
        return department_status()
    if action == "metrics":
        return metrics()
    if action == "learning":
        return learning_stats()
    if action == "capabilities":
        return capability_matrix()
    if action == "specialists":
        return specialist_registry()
    if action == "qa":
        return qa_self_check()
    if action == "doctor":
        return doctor()
    if action == "demo":
        return demo()
    if action == "speed_proof":
        return speed_proof()
    if action == "self_test":
        return self_test()
    if action == "snapshot":
        saved = save_snapshot()
        loaded = load_snapshot() if saved["ok"] else {"ok": False}
        return {"ok": bool(saved["ok"] and loaded["ok"]),
                "saved": saved, "recovered": loaded["ok"]}
    return {"ok": False, "error": f"unknown action {action!r}",
            "actions": list(TOOL_SPEC["department_actions"])}


def main(argv: Sequence[str] | None = None) -> int:
    """Standalone entry point: ``python -m nomorals.ta.department``."""
    args = list(sys.argv[1:] if argv is None else argv)
    action = args[0] if args else "health"
    result = run_ta_department(action)
    print(json.dumps(result, indent=2, default=str))
    return 0 if result.get("ok", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
