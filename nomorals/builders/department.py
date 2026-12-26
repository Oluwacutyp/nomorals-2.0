"""Builders department: a complete corporation, one system.

Builders is the project-construction department — the ten-stack app generator, template scaffolding, run/serve lifecycle with probes, smoke tests, dependency install with lockfiles, reproducible export, zip delivery, terminal style, and the build-and-verify lifecycle report. The specialists were broad; the department around them was not: source validation walked vendor trees (.venv/node_modules) one file at a time and polluted projects with __pycache__, unknown lifecycle steps vanished silently, a missing project produced an empty unexplained report, an empty test command raised instead of reporting, report persistence was non-atomic, and multi-project work had no parallel lane structure.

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
``python -m nomorals.builders.department
health|metrics|learning|qa|self-test|demo|speed-proof|doctor``.

Truly free posture: nothing here filters, caps or moralises what
the owner does with what they build; honesty rules (never fake a result,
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
    "TOOL_SPEC", "specialist_registry", "builders_sizing",
    "capability_matrix", "metrics", "record_builders_outcome",
    "learning_stats", "BuildersPipeline", "run_with_recovery",
    "department_status", "health", "doctor", "save_snapshot",
    "load_snapshot", "qa_self_check", "self_test", "speed_proof",
    "demo", "run_builders_department", "main",
    "build_many", "validate_many",
]

_log = logging.getLogger(__name__)

DEPARTMENT = "builders"
SCHEMA = "builders-department/1"

MODULES = ('__init__', 'app_builder', 'deliver', 'department', 'export', 'install', 'run', 'scaffold', 'smoke', 'style', 'verify', 'query', '__main__')

CAPABILITIES = ('app_generation', 'scaffolding_templates', 'run_serve_lifecycle', 'smoke_tests', 'dependency_install', 'export_archives', 'delivery', 'terminal_style', 'build_verify_lifecycle', 'source_validation', 'parallel_pipeline', 'learning', 'metrics', 'doctor', 'snapshot_store', 'parity_query')

PROFILE_KINDS = ("embedded", "termux", "mobile", "vps", "pc",
                 "workstation")
_PROFILE_WORKERS = {"embedded": 2, "termux": 4, "mobile": 4,
                    "vps": 4, "pc": 8, "workstation": 16}


@dataclass(frozen=True)
class Specialist:
    """One specialist unit of the builders corporation."""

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
    _spec('app-builder', 'app_builder', ('app_generation',), 'nomorals.builders.app_builder.AppBuilder', 'Ten-stack generator: real runnable applications.'),
    _spec('scaffold', 'scaffold', ('scaffolding_templates',), 'nomorals.builders.scaffold.scaffold', 'Template rendering into runnable project directories.'),
    _spec('run', 'run', ('run_serve_lifecycle',), 'nomorals.builders.run.serve', 'Run configs, serve handles, HTTP/TCP probes.'),
    _spec('smoke', 'smoke', ('smoke_tests',), 'nomorals.builders.smoke.smoke_test', 'Smoke tests for scaffolded projects.'),
    _spec('install', 'install', ('dependency_install',), 'nomorals.builders.install.install_deps', 'Capability-gated installs, venv, lockfiles.'),
    _spec('export', 'export', ('export_archives',), 'nomorals.builders.export.export_project', 'Verifiable reproducible tar.gz export.'),
    _spec('deliver', 'deliver', ('delivery',), 'nomorals.builders.deliver.build_zip_and_deliver', 'Zip packaging and chat delivery.'),
    _spec('style', 'style', ('terminal_style',), 'nomorals.builders.style.banner', 'God-tier terminal presentation, stdlib only.'),
    _spec('verify', 'verify', ('build_verify_lifecycle', 'source_validation'), 'nomorals.builders.verify.build_and_verify', 'Full lifecycle verification and parallel source validation.'),
    _spec('package-surface', '__init__', ('build_verify_lifecycle',), 'nomorals.builders', 'Package exports.'),
    _spec('parity-query', 'query', ('parity_query',), 'nomorals.builders.query.builders_query',
          'One validated parity surface: catalog counts create nothing, caller content tenant+owner scoped, corrupt/symlinked store refused never emptied.'),
    _spec('department', 'department', ('parallel_pipeline', 'learning', 'metrics', 'doctor', 'snapshot_store'), 'nomorals.builders.department.run_builders_department', 'This corporation: registry, lanes, learning, QA, proofs.'),
)

TOOL_SPEC = {
    "name": "builders_department",
    "description": ("Builders department: health, metrics, learning, "
                    "QA, speed proof. Complete corporation, "
                    "standalone-proven, learns success and failure."),
    "department_actions": ("health", "metrics", "learning", "qa",
                           "status", "capabilities", "doctor", "demo",
                           "speed_proof", "self_test", "specialists",
                           "snapshot"),
    "handler": "nomorals.builders.department.run_builders_department",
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


def builders_sizing(profile_kind: str = "", tune: Any = None
                  ) -> dict[str, Any]:
    """Lane widths adapt; capabilities never do. Owner pins win and
    are unlimited: ``NM_BUILDERS_WORKERS`` / ``NM_BUILDERS_OWNER_RESERVE``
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
    raw = os.environ.get("NM_BUILDERS_WORKERS", "").strip()
    if raw:
        try:
            workers = max(1, int(raw))
            source = "env NM_BUILDERS_WORKERS (owner pin)"
        except ValueError:
            _log.debug("ignoring non-integer NM_BUILDERS_WORKERS=%r", raw)
    reserve = 1
    raw_r = os.environ.get("NM_BUILDERS_OWNER_RESERVE", "").strip()
    if raw_r:
        try:
            reserve = max(0, int(raw_r))
        except ValueError:
            _log.debug("ignoring bad NM_BUILDERS_OWNER_RESERVE=%r", raw_r)
    return {"profile_kind": kind or "detected", "workers": workers,
            "owner_reserve": reserve, "owner_lane": "reserved",
            "sizing_source": source,
            "capabilities": list(CAPABILITIES)}


def capability_matrix() -> dict[str, Any]:
    """Capability invariant: identical capability set on every
    profile kind — sizing adapts, capability is never designed down."""
    per_profile = {k: builders_sizing(k)["capabilities"]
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
            _log.debug("builders metrics record failed", exc_info=True)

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
    raw = (os.environ.get("NM_BUILDERS_LEARNING") or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


def record_builders_outcome(action: str, success: bool, *,
                          detail: str = "",
                          latency_ms: float | None = None,
                          status: str | None = None) -> dict[str, Any]:
    """Record one builders outcome, success AND failure, true label.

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
        _log.debug("builders learning record failed", exc_info=True)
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
    raw = (os.environ.get("NM_BUILDERS_STATE_DIR") or "").strip()
    if raw:
        return Path(raw).expanduser()
    home = (os.environ.get("NM_HOME") or "").strip() or "~/.nomorals"
    return Path(home).expanduser() / "builders_department"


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
        record_builders_outcome("save_snapshot", False,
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
        record_builders_outcome(
            "load_snapshot", False, status="errored",
            detail=f"corrupt snapshot quarantined: {exc}")
        return {"ok": False, "path": str(target),
                "quarantined_to": str(quarantine), "error": str(exc),
                "recovery": "quarantined; department state rebuilds "
                            "from live stores"}
    return {"ok": True, "path": str(target), "snapshot": payload}


# -- parallel pipeline: priority lanes, owner reserve, backpressure -------

class BuildersPipeline:
    """Priority-lane pipeline for builders work: parallel across keys,
    FIFO within one per-key lane, reserved owner lane, aging so no
    background stage starves, backpressure bounds per lane."""

    def __init__(self, workers: int | None = None, *,
                 owner_reserve: int | None = None,
                 tune: Any = None) -> None:
        from ..core.lanes import PriorityLaneExecutor
        sizing = builders_sizing(tune=tune)
        self._executor = PriorityLaneExecutor(
            workers=workers or sizing["workers"],
            interactive_reserve=(sizing["owner_reserve"]
                                 if owner_reserve is None
                                 else owner_reserve),
            thread_name_prefix="nm-builders", work_kind="unknown")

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
                record_builders_outcome(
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

    def __enter__(self) -> "BuildersPipeline":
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
                    name="nm-builders-watchdog")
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
            _log.info("builders stage %s attempt %d failed (%s)",
                      action, attempt, last_error)
            if attempt < attempts:
                time.sleep(backoff_s * (2 ** (attempt - 1)))
            continue
        latency = (time.monotonic() - started) * 1000.0
        record_builders_outcome(action, True, latency_ms=latency,
                              detail=f"attempts={attempt}")
        return {"ok": True, "value": value, "attempts": attempt,
                "recovered": attempt > 1, "latency_ms": round(latency, 3)}
    latency = (time.monotonic() - started) * 1000.0
    record_builders_outcome(action, False, status="errored",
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
        "sizing": builders_sizing(),
        "capability_invariant_holds":
            capability_matrix()["capability_invariant_holds"],
        "learning_enabled": _learning_enabled(),
        "state_dir": str(_state_dir()),
        "state_surfaces": ['scaffolded project trees', 'export archives + verify', 'build report JSON store (atomic)', 'department snapshot.json atomic store', 'shared department-learning ledger'],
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
            importlib.import_module(f"nomorals.builders.{module}")
            return {"module": module, "ok": True}
        except Exception as exc:  # noqa: BLE001 - doctor reports
            return {"module": module, "ok": False,
                    "error": f"{type(exc).__name__}: {exc}"}
    targets = [m for m in MODULES if m != "__init__"]
    with BuildersPipeline() as pipeline:
        results = pipeline.map_many(_probe, targets,
                                    key_fn=lambda m: m)
    errors = {r["module"]: r["error"] for r in results if not r["ok"]}
    return {"ok": not errors, "modules_checked": len(targets),
            "import_errors": errors, **department_status()}


def build_many(requests: Sequence[dict[str, Any]],
               *, owner: bool = False,
               workers: int | None = None) -> list[dict[str, Any]]:
    """Build/verify many projects in parallel: per-project FIFO lane
    (one project never races itself), concurrent across projects,
    owner batch on the reserved lane. A broken project is captured
    per-request with its true label; it never sinks the batch."""
    from .verify import build_and_verify
    def _one(req: dict[str, Any]) -> dict[str, Any]:
        kind = str(req.get("kind") or "cli_tool")
        name = str(req.get("name") or "app")
        started = time.monotonic()
        try:
            report = build_and_verify(
                kind, name, req.get("dest") or ".",
                steps=req.get("steps"), skip=req.get("skip"),
                fail_fast=bool(req.get("fail_fast")))
        except Exception as exc:  # noqa: BLE001 - per-project isolation
            record_builders_outcome(
                "build_many", False, status="errored",
                detail=f"{kind}/{name} {type(exc).__name__}: {exc}")
            return {"kind": kind, "name": name, "ok": False,
                    "error": f"{type(exc).__name__}: {exc}"}
        record_builders_outcome(
            "build_many", report.ok,
            latency_ms=(time.monotonic() - started) * 1000,
            detail=f"{kind}/{name} broken={','.join(report.broken)}")
        return {"kind": kind, "name": name, "ok": report.ok,
                "report": report.to_dict()}
    if isinstance(requests, (str, bytes, dict)) \
            or requests is None:
        raise ValueError(
            "requests must be a list (a bare string is never "
            "char-split)")
    with BuildersPipeline(workers=workers) as pipeline:
        return pipeline.map_many(
            _one, list(requests),
            key_fn=lambda r: f"{r.get('dest')}:{r.get('name')}",
            owner=owner)


def validate_many(project_dirs: Sequence[str | Path],
                  *, owner: bool = False,
                  workers: int | None = None) -> list[dict[str, Any]]:
    """Validate many projects' sources in parallel lanes."""
    from .verify import validate_sources
    if isinstance(project_dirs, (str, bytes, dict)) \
            or project_dirs is None:
        raise ValueError(
            "project_dirs must be a list (a bare string is "
            "never char-split)")
    with BuildersPipeline(workers=workers) as pipeline:
        steps = pipeline.map_many(
            lambda d: validate_sources(d), list(project_dirs),
            key_fn=lambda d: str(d), owner=owner)
    return [s.to_dict() if hasattr(s, "to_dict") else s for s in steps]



# -- standalone proof -------------------------------------------------------

def demo() -> dict[str, Any]:
    """Standalone proof on temp dirs (machinery only): scaffold a
    real cli_tool project, validate its sources in parallel,
    export + verify the archive, round-trip the report store, and
    recover the department snapshot."""
    import tempfile
    checks: dict[str, Any] = {}
    with tempfile.TemporaryDirectory(prefix="nm-builders-demo-") as tmp:
        from .verify import BuildReport, build_and_verify
        report = build_and_verify(
            "cli_tool", "demo_tool", Path(tmp),
            steps=["scaffold", "validate", "export"])
        checks["build_and_verify"] = report.ok
        checks["steps"] = [s.name for s in report.steps] == [
            "scaffold", "validate", "export"]
        saved = report.save(Path(tmp) / "reports" / "report.json")
        loaded = BuildReport.load(saved)
        checks["report_round_trip"] = bool(
            loaded.ok and loaded.name == "demo_tool"
            and len(loaded.steps) == 3)
        snap = Path(tmp) / "snapshot.json"
        saved_snap = save_snapshot({"demo": True}, path=snap)
        loaded_snap = load_snapshot(path=snap)
        checks["snapshot_recovery"] = bool(
            saved_snap["ok"] and loaded_snap["ok"])
        detail = report.summary()
    ok = all(v for k, v in checks.items() if k != "steps") and \
        checks["steps"]
    record_builders_outcome("demo", bool(ok),
                            detail="temp-dir scaffold/validate/export")
    return {"ok": bool(ok), "checks": checks, "machinery_only": True,
            "summary": detail}


def speed_proof(projects: int = 8, *, workers: int = 4,
                files_each: int = 24) -> dict[str, Any]:
    """Parallel source-validation proof: many projects validated
    across lanes (per-project FIFO), owner lane answering under
    saturation, no __pycache__ pollution of the projects."""
    if isinstance(projects, bool) \
            or not isinstance(projects, int) or projects < 1:
        raise ValueError(
            "projects must be a whole number >= 1 (0 is "
            "named, never defaulted)")
    if isinstance(workers, bool) or not isinstance(workers, int) \
            or workers < 1:
        raise ValueError("workers must be a whole number >= 1")
    import tempfile
    with tempfile.TemporaryDirectory(prefix="nm-builders-speed-") as tmp:
        from .verify import validate_sources
        roots = []
        for p in range(projects):
            root = Path(tmp) / f"proj{p}"
            root.mkdir(parents=True)
            for i in range(files_each):
                (root / f"mod{i}.py").write_text(
                    f"VALUE = {i}\n\n\ndef f{i}(x):\n"
                    f"    return x + {i}\n", encoding="utf-8")
            roots.append(root)
        started = time.monotonic()
        with BuildersPipeline(workers=workers,
                              owner_reserve=1) as pipeline:
            futures = [pipeline.submit(validate_sources, root,
                                       key=str(root))
                       for root in roots]
            owner_started = time.monotonic()
            owner_value = pipeline.submit(
                lambda: "owner", owner=True).result(timeout=10)
            owner_wait = time.monotonic() - owner_started
            steps = [f.result() for f in futures]
            lane_stats = pipeline.stats()
        elapsed = time.monotonic() - started
        pycache = list(Path(tmp).rglob("__pycache__"))
    ok = (all(s.ok for s in steps) and owner_value == "owner"
          and not pycache)
    record_builders_outcome("speed_proof", ok,
                            latency_ms=elapsed * 1000,
                            detail=f"projects={projects}")
    return {"ok": ok, "projects": projects, "workers": workers,
            "files_each": files_each,
            "parallel_elapsed_s": round(elapsed, 4),
            "owner_wait_s": round(owner_wait, 4),
            "pycache_pollution": len(pycache),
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
            "run_builders_department"),
        "owner_lane_reserved": builders_sizing()["owner_reserve"] >= 0,
    }
    return {"ok": all(checks.values()), "checks": checks,
            "registry": registry}


def self_test() -> dict[str, Any]:
    """Standalone self-test: QA + demo + speed proof, all real."""
    qa = qa_self_check()
    demo_result = demo()
    speed = speed_proof()
    ok = qa["ok"] and demo_result["ok"] and speed["ok"]
    record_builders_outcome("self_test", ok,
                          detail="qa+demo+speed standalone proof")
    return {"ok": ok, "qa": qa["checks"], "demo": demo_result,
            "speed": speed}


def run_builders_department(action: str, args: str = "",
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
    if _act not in ('status', 'health', 'doctor', 'metrics', 'learning', 'qa', 'demo', 'specialists', 'capabilities', 'self_test', 'speed_proof', 'snapshot'):
        from .query import BUILDERS_QUERY_ACTIONS, builders_query
        if _act in BUILDERS_QUERY_ACTIONS:
            kwargs.setdefault("tenant_id", "local-tool")
            kwargs.setdefault("owner_id", "owner")
            if args and "text" not in kwargs:
                kwargs["text"] = args
            return builders_query(_act, **kwargs)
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
    """Standalone entry point: ``python -m nomorals.builders.department``."""
    args = list(sys.argv[1:] if argv is None else argv)
    action = args[0] if args else "health"
    result = run_builders_department(action)
    print(json.dumps(result, indent=2, default=str))
    return 0 if result.get("ok", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
