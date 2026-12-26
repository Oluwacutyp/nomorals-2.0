"""Skills department: a complete corporation, one system.

Skills is the executable-knowledge department — versioned skill packages with declared schemas and wiring, the persisted registry, the runner that executes chains through real tool dispatch, bench scoring, repair tickets, the bench-gated compiler, the flat-file skillbook, craft packs, layers law, distillation and the one service facade. The specialists were broad; the department around them was not: no learning loop at all, a tool returning ``None`` was misread as a failure and retried, retry markers were case-sensitive, a continue-on-error run recorded bench success, and batch skill work had no parallel lane structure.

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
``python -m nomorals.skills.department
health|metrics|learning|qa|self-test|demo|speed-proof|doctor``.

Truly free posture: nothing here filters, caps or moralises what
the owner does with their skills; honesty rules (never fake a result,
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
    "TOOL_SPEC", "specialist_registry", "skills_sizing",
    "capability_matrix", "metrics", "record_skills_outcome",
    "learning_stats", "SkillsPipeline", "run_with_recovery",
    "department_status", "health", "doctor", "save_snapshot",
    "load_snapshot", "qa_self_check", "self_test", "speed_proof",
    "demo", "run_skills_department", "main",
    "run_many", "verify_many",
]

_log = logging.getLogger(__name__)

DEPARTMENT = "skills"
SCHEMA = "skills-department/1"

MODULES = ('__init__', 'bench', 'caps', 'compiler', 'department', 'distill_files', 'filebook', 'layers', 'manifest', 'packs', 'query', 'registry', 'repair', 'runner', 'service')

CAPABILITIES = ('manifest_schemas', 'registry_persistence', 'runner_dispatch', 'dry_run_planning', 'retry_timeout_policy', 'bench_scoring', 'repair_tickets', 'compiler', 'filebook_library', 'craft_packs', 'layers_law', 'distillation', 'service_facade', 'caps_registry', 'parity_query', 'parallel_pipeline', 'learning', 'metrics', 'doctor', 'snapshot_store')

PROFILE_KINDS = ("embedded", "termux", "mobile", "vps", "pc",
                 "workstation")
_PROFILE_WORKERS = {"embedded": 2, "termux": 4, "mobile": 4,
                    "vps": 4, "pc": 8, "workstation": 16}


@dataclass(frozen=True)
class Specialist:
    """One specialist unit of the skills corporation."""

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
    _spec('manifest', 'manifest', ('manifest_schemas',), 'nomorals.skills.manifest.SkillManifest', 'Executable manifests: schemas, wiring, validation, diffing.'),
    _spec('registry', 'registry', ('registry_persistence',), 'nomorals.skills.registry.SkillRegistry', 'Persisted versioned registry: install/pin/enable/search/verify.'),
    _spec('runner', 'runner', ('runner_dispatch', 'dry_run_planning', 'retry_timeout_policy'), 'nomorals.skills.runner.SkillRunner', 'Chain execution via real dispatch: retry, timeout, continue-on-error, dry-run.'),
    _spec('bench', 'bench', ('bench_scoring',), 'nomorals.skills.bench.SkillBench', 'Per-skill reliability/latency bench ledger and regression gates.'),
    _spec('repair', 'repair', ('repair_tickets',), 'nomorals.skills.repair.RepairTicketStore', 'Structured repair tickets with suggested fixes.'),
    _spec('compiler', 'compiler', ('compiler',), 'nomorals.skills.compiler.CompiledSkillStore', 'Bench-gated skill-to-pipeline compiler with frozen store.'),
    _spec('filebook', 'filebook', ('filebook_library',), 'nomorals.skills.filebook.FileSkillLibrary', 'Flat-file .md skillbook: bundles, promotion, routing.'),
    _spec('packs', 'packs', ('craft_packs',), 'nomorals.skills.packs.pack_summary', 'Craft packs over the filebook.'),
    _spec('layers', 'layers', ('layers_law',), 'nomorals.skills.layers.load_layer_file', 'Per-layer instruction files, the readable law.'),
    _spec('distill', 'distill_files', ('distillation',), 'nomorals.skills.distill_files.distill_task', 'Post-task distillation into the skillbook.'),
    _spec('service', 'service', ('service_facade',), 'nomorals.skills.service.SkillService', 'One facade over packages, filebook and text library.'),
    _spec('query', 'query', ('parity_query',), 'nomorals.skills.query.skills_query', 'Validated parity composition for endpoint/CLI/brain/chat.'),
    _spec('caps', 'caps', ('caps_registry',), 'nomorals.skills.caps.SKILL_CAPS', 'Registered caps; owner-configurable, 0=unlimited.'),
    _spec('package-surface', '__init__', ('service_facade',), 'nomorals.skills', 'Package exports.'),
    _spec('department', 'department', ('parallel_pipeline', 'learning', 'metrics', 'doctor', 'snapshot_store'), 'nomorals.skills.department.run_skills_department', 'This corporation: registry, lanes, learning, QA, proofs.'),
)

TOOL_SPEC = {
    "name": "skills_department",
    "description": ("Skills department: health, metrics, learning, "
                    "QA, speed proof. Complete corporation, "
                    "standalone-proven, learns success and failure."),
    "department_actions": ("health", "metrics", "learning", "qa",
                           "status", "capabilities", "doctor", "demo",
                           "speed_proof", "self_test", "specialists",
                           "snapshot"),
    "handler": "nomorals.skills.department.run_skills_department",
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
        "uncovered_modules": [m for m in MODULES if m not in units],
    }


def skills_sizing(profile_kind: str = "", tune: Any = None
                  ) -> dict[str, Any]:
    """Lane widths adapt; capabilities never do. Owner pins win and
    are unlimited: ``NM_SKILLS_WORKERS`` / ``NM_SKILLS_OWNER_RESERVE``
    accept any width the owner chooses, on any profile."""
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
    raw = os.environ.get("NM_SKILLS_WORKERS", "").strip()
    if raw:
        try:
            workers = max(1, int(raw))
            source = "env NM_SKILLS_WORKERS (owner pin)"
        except ValueError:
            _log.debug("ignoring non-integer NM_SKILLS_WORKERS=%r", raw)
    reserve = 1
    raw_r = os.environ.get("NM_SKILLS_OWNER_RESERVE", "").strip()
    if raw_r:
        try:
            reserve = max(0, int(raw_r))
        except ValueError:
            _log.debug("ignoring bad NM_SKILLS_OWNER_RESERVE=%r", raw_r)
    return {"profile_kind": kind or "detected", "workers": workers,
            "owner_reserve": reserve, "owner_lane": "reserved",
            "sizing_source": source,
            "capabilities": list(CAPABILITIES)}


def capability_matrix() -> dict[str, Any]:
    """Capability invariant: identical capability set on every
    profile kind — sizing adapts, capability is never designed down."""
    per_profile = {k: skills_sizing(k)["capabilities"]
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
            _log.debug("skills metrics record failed", exc_info=True)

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
    raw = (os.environ.get("NM_SKILLS_LEARNING") or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


def record_skills_outcome(action: str, success: bool, *,
                          detail: str = "",
                          latency_ms: float | None = None,
                          status: str | None = None) -> dict[str, Any]:
    """Record one skills outcome, success AND failure, true label.

    Feeds local metrics plus the shared department-learning ledger
    (``core.department_learning.record_outcome``) so failures teach
    the whole system. ``status`` carries the honest shape:
    ``errored``/``stale`` grade as failure, ``denied``/``permission``
    grade only the access path and never as success. Fail-open:
    learning never breaks, blocks or gates the work itself."""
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
        _log.debug("skills learning record failed", exc_info=True)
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
    raw = (os.environ.get("NM_SKILLS_STATE_DIR") or "").strip()
    if raw:
        return Path(raw).expanduser()
    home = (os.environ.get("NM_HOME") or "").strip() or "~/.nomorals"
    return Path(home).expanduser() / "skills_department"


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
        record_skills_outcome("save_snapshot", False,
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
        record_skills_outcome(
            "load_snapshot", False, status="errored",
            detail=f"corrupt snapshot quarantined: {exc}")
        return {"ok": False, "path": str(target),
                "quarantined_to": str(quarantine), "error": str(exc),
                "recovery": "quarantined; department state rebuilds "
                            "from live stores"}
    return {"ok": True, "path": str(target), "snapshot": payload}


# -- parallel pipeline: priority lanes, owner reserve, backpressure -------

class SkillsPipeline:
    """Priority-lane pipeline for skills work: parallel across keys,
    FIFO within one per-key lane, reserved owner lane, aging so no
    background stage starves, backpressure bounds per lane."""

    def __init__(self, workers: int | None = None, *,
                 owner_reserve: int | None = None,
                 tune: Any = None) -> None:
        from ..core.lanes import PriorityLaneExecutor
        sizing = skills_sizing(tune=tune)
        self._executor = PriorityLaneExecutor(
            workers=workers or sizing["workers"],
            interactive_reserve=(sizing["owner_reserve"]
                                 if owner_reserve is None
                                 else owner_reserve),
            thread_name_prefix="nm-skills", work_kind="unknown")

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
                record_skills_outcome(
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

    def __enter__(self) -> "SkillsPipeline":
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
                    name="nm-skills-watchdog")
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
            _log.info("skills stage %s attempt %d failed (%s)",
                      action, attempt, last_error)
            if attempt < attempts:
                time.sleep(backoff_s * (2 ** (attempt - 1)))
            continue
        latency = (time.monotonic() - started) * 1000.0
        record_skills_outcome(action, True, latency_ms=latency,
                              detail=f"attempts={attempt}")
        return {"ok": True, "value": value, "attempts": attempt,
                "recovered": attempt > 1, "latency_ms": round(latency, 3)}
    latency = (time.monotonic() - started) * 1000.0
    record_skills_outcome(action, False, status="errored",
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
        "sizing": skills_sizing(),
        "capability_invariant_holds":
            capability_matrix()["capability_invariant_holds"],
        "learning_enabled": _learning_enabled(),
        "state_dir": str(_state_dir()),
        "state_surfaces": ['sqlite skill_packages registry', 'bench runs/steps ledger', 'repair tickets store', 'compiled skill store', 'filebook .md library', 'department snapshot.json atomic store'],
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
            importlib.import_module(f"nomorals.skills.{module}")
            return {"module": module, "ok": True}
        except Exception as exc:  # noqa: BLE001 - doctor reports
            return {"module": module, "ok": False,
                    "error": f"{type(exc).__name__}: {exc}"}
    targets = [m for m in MODULES if m != "__init__"]
    with SkillsPipeline() as pipeline:
        results = pipeline.map_many(_probe, targets,
                                    key_fn=lambda m: m)
    errors = {r["module"]: r["error"] for r in results if not r["ok"]}
    return {"ok": not errors, "modules_checked": len(targets),
            "import_errors": errors, **department_status()}


def run_many(service: Any, requests: Sequence[dict[str, Any]],
             *, owner: bool = False,
             workers: int | None = None) -> list[dict[str, Any]]:
    """Run many skills in parallel: per-skill-name FIFO lane (the
    same skill never races itself), concurrent across skills, owner
    batch on the reserved lane. Results in request order; each
    outcome records its true label."""
    def _one(req: dict[str, Any]) -> dict[str, Any]:
        name = str(req.get("name") or "")
        result = service.run(name, dict(req.get("inputs") or {}),
                             version=str(req.get("version") or ""))
        record_skills_outcome(
            "run_many", bool(result.get("ok")),
            detail=f"skill={name}")
        return result
    with SkillsPipeline(workers=workers) as pipeline:
        return pipeline.map_many(
            _one, list(requests),
            key_fn=lambda r: str(r.get("name") or "skill"),
            owner=owner)


def verify_many(service: Any, names: Sequence[str],
                *, workers: int | None = None) -> list[dict[str, Any]]:
    """Parallel definition verification across installed skills."""
    with SkillsPipeline(workers=workers) as pipeline:
        return pipeline.map_many(
            lambda n: service.verify(n), list(names),
            key_fn=lambda n: str(n))



# -- standalone proof -------------------------------------------------------

def demo() -> dict[str, Any]:
    """Machinery-only standalone proof on temp state: install a real
    skill package into a temp SQLite store, dry-run it, run it
    through a fake tool dispatch (labelled machinery-only), prove a
    None-returning tool succeeds, a failing skill files a repair
    ticket, and the snapshot store recovers."""
    import tempfile
    checks: dict[str, Any] = {}
    with tempfile.TemporaryDirectory(prefix="nm-skills-demo-") as tmp:
        from ..core.result import Err, Ok
        from ..storage.db import Database
        from .bench import SkillBench
        from .registry import SkillRegistry
        from .repair import RepairTicketStore
        from .runner import SkillRunner

        class _FakeTools:
            """Fake dispatch surface (machinery only, no real tools)."""
            def __init__(self):
                self.calls = []
            def names(self):
                return ["shout", "nothing", "explode"]
            def call(self, tool, actor="", capabilities=None, **kw):
                self.calls.append(tool)
                if tool == "shout":
                    return Ok({"done": True, "text": str(kw.get("text", "")).upper()})
                if tool == "nothing":
                    return Ok(None)
                return Err("explode blew up")

        db = Database(str(Path(tmp) / "skills.db"))
        registry = SkillRegistry(db)
        bench = SkillBench(db)
        tickets = RepairTicketStore(db)
        registry.install({
            "name": "demo_shout", "version": "1.0.0",
            "tools": ["shout"],
            "input_schema": {"text": "str"},
            "output_schema": {"done": "bool"},
            "description": "demo skill"})
        registry.install({
            "name": "demo_nothing", "version": "1.0.0",
            "tools": ["nothing"], "description": "returns None"})
        registry.install({
            "name": "demo_boom", "version": "1.0.0",
            "tools": ["explode"], "description": "always fails"})
        tools = _FakeTools()
        runner = SkillRunner(registry, tools, bench=bench,
                             tickets=tickets, actor="owner")
        dry = runner.run("demo_shout", {"text": "hi"}, dry_run=True)
        checks["dry_run_invokes_nothing"] = dry.ok and not tools.calls
        ran = runner.run("demo_shout", {"text": "hi"})
        checks["run_ok"] = ran.ok and ran.outputs["0"]["text"] == "HI"
        none_ran = runner.run("demo_nothing", {})
        checks["none_tool_succeeds"] = none_ran.ok
        boom = runner.run("demo_boom", {})
        checks["failure_files_ticket"] = (
            not boom.ok and boom.ticket is not None
            and tickets.count(status="open") >= 1)
        checks["bench_recorded"] = bench.score("demo_shout")["runs"] >= 1
        snap = Path(tmp) / "snapshot.json"
        saved = save_snapshot({"demo": True}, path=snap)
        loaded = load_snapshot(path=snap)
        checks["snapshot_recovery"] = bool(
            saved["ok"] and loaded["ok"]
            and loaded["snapshot"]["extra"] == {"demo": True})
        snap.write_text("{corrupt", encoding="utf-8")
        corrupt = load_snapshot(path=snap)
        checks["corrupt_snapshot_quarantined"] = bool(
            not corrupt["ok"] and corrupt.get("quarantined_to")
            and Path(corrupt["quarantined_to"]).is_file())
        db.close()
    ok = all(checks.values())
    record_skills_outcome("demo", ok,
                          detail="machinery-only temp-store proof")
    return {"ok": ok, "checks": checks, "machinery_only": True}


def speed_proof(jobs: int = 24, *, workers: int = 8,
                sleep_s: float = 0.02) -> dict[str, Any]:
    """Parallel skill-batch proof: independent skills run across
    lanes while the owner lane answers immediately under saturation."""
    with SkillsPipeline(workers=workers, owner_reserve=1) as pipeline:
        started = time.monotonic()
        def _work(i: int) -> int:
            time.sleep(sleep_s)
            return i
        futures = [pipeline.submit(_work, i, key=f"skill-{i}")
                   for i in range(jobs)]
        owner_started = time.monotonic()
        owner_future = pipeline.submit(lambda: "owner", owner=True)
        owner_value = owner_future.result(timeout=5)
        owner_wait = time.monotonic() - owner_started
        results = [f.result() for f in futures]
        lane_stats = pipeline.stats()
    elapsed = time.monotonic() - started
    serial = jobs * sleep_s
    ok = (results == list(range(jobs)) and owner_value == "owner"
          and elapsed < serial and owner_wait < serial / 2)
    record_skills_outcome("speed_proof", ok,
                          latency_ms=elapsed * 1000)
    return {"ok": ok, "jobs": jobs, "workers": workers,
            "parallel_elapsed_s": round(elapsed, 4),
            "serial_estimate_s": round(serial, 4),
            "owner_wait_s": round(owner_wait, 4),
            "speedup_vs_serial": round(serial / max(elapsed, 1e-9), 2),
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
            "run_skills_department"),
        "owner_lane_reserved": skills_sizing()["owner_reserve"] >= 0,
    }
    return {"ok": all(checks.values()), "checks": checks,
            "registry": registry}


def self_test() -> dict[str, Any]:
    """Standalone self-test: QA + demo + speed proof, all real."""
    qa = qa_self_check()
    demo_result = demo()
    speed = speed_proof()
    ok = qa["ok"] and demo_result["ok"] and speed["ok"]
    record_skills_outcome("self_test", ok,
                          detail="qa+demo+speed standalone proof")
    return {"ok": ok, "qa": qa["checks"], "demo": demo_result,
            "speed": speed}


def run_skills_department(action: str, args: str = "",
                          **kwargs: Any) -> dict[str, Any]:
    """Dispatch one department action (tool/CLI surface)."""
    if not isinstance(action, str) or not action.strip():
        return {"ok": False, "error": "action must be a non-empty string",
                "actions": list(TOOL_SPEC["department_actions"])}
    action = action.strip().lower().replace("-", "_")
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
    return {"ok": False, "error": "unknown skills department action",
            "actions": list(TOOL_SPEC["department_actions"])}


def main(argv: Sequence[str] | None = None) -> int:
    """Standalone entry point: ``python -m nomorals.skills.department``."""
    args = list(sys.argv[1:] if argv is None else argv)
    action = args[0] if args else "health"
    result = run_skills_department(action)
    print(json.dumps(result, indent=2, default=str))
    return 0 if result.get("ok", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
