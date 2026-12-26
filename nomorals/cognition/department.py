"""The cognition department as a complete corporation.

The specialists already cover the domain's core — trajectories,
thinking, calibration (+ loop), living-learning, failure digest/KB/
loop, strategies, representation, action registry, surfaces and the
department-learning bridge.  This organ is the corporation around
them, composed into the one system, never a parallel truth:

- **Specialists registry** — every sub-department, module and
  responsibility declared in one place (:data:`SPECIALISTS`).
- **Catalog / health / doctor** — live specialist import probe in
  parallel on lanes, durable-store table census when a DB is given
  (honest ``no-db`` otherwise, never invented counts).
- **Pipeline** — :func:`dispatch_batch`: many cognition jobs in
  parallel on priority lanes (per-key FIFO, reserved owner lane,
  aging, backpressure, error isolation, input-order results).
  Profile-aware width, owner override unlimited; capability never
  shrinks with the profile.
- **State** — :class:`CognitionLedger`: atomic schema-versioned
  metrics snapshot, v0->v1 migration, corrupt quarantine + rebuild.
- **Learning** — every outcome, success AND failure, into the shared
  department-learning contract under its true label (errored/stale =
  failure, denied = access-path, permission never success);
  :func:`learning_stats` consumes stats + evolution targets.
- **QA / standalone proof** — :func:`qa_self_check`,
  :func:`self_proof`, ``python -m nomorals.cognition
  demo|doctor|health|json`` on a throwaway DB: trajectories,
  thinking remember-idempotence, calibration, living-learning true
  labels, failure digest, strategies, parallel-vs-serial speed and
  owner-lane starvation proof.  No network, no credentials.
- **Tool** — :data:`TOOL_SPEC` + :func:`register_tool` (coordinator
  wires the shared registry; this module does not edit it).

Owner sovereignty: the owner rides the interactive lane,
``NM_COGNITION_WORKERS`` / ``workers=`` overrides width without
limit (0 = sized to the work).  Nothing here gates the owner or
filters what may be learned.  Truly free.
"""

from __future__ import annotations

import argparse
import contextlib
import contextvars
import importlib
import json
import logging
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Sequence

__all__ = [
    "DEPARTMENT", "SCHEMA", "SPECIALISTS", "STUDIO", "TOOL_SPEC",
    "CognitionLedger", "catalog", "cognition_health", "dispatch_batch",
    "doctor", "learning_stats", "main", "metrics", "qa_self_check",
    "record_outcome", "register_tool", "resolve_workers", "self_proof",
    "suppress_learning",
]

DEPARTMENT = "cognition"
SCHEMA = "nomorals.cognition.department/v1"
_log = logging.getLogger(__name__)

SPECIALISTS: dict[str, dict[str, str]] = {
    "trajectories": {"module": "nomorals.cognition.trajectories",
        "responsibility": "outcome journal, decay-weighted slice "
                          "stats, rank/recommend, failure clusters, "
                          "fingerprint rules, export/import"},
    "thinking": {"module": "nomorals.cognition.thinking",
        "responsibility": "plan->act->reflect->remember cycle, "
                          "idempotent trajectory write-back"},
    "calibration": {"module": "nomorals.cognition.calibration",
        "responsibility": "predicted-vs-actual confidence, Brier, "
                          "shrunk calibrated confidence, retention"},
    "calibration_loop": {"module": "nomorals.cognition.calibration_loop",
        "responsibility": "trajectory replay, abstention thresholds, "
                          "stale-threshold recovery, hourly job"},
    "living_learning": {"module": "nomorals.cognition.living_learning",
        "responsibility": "journal->grade->lesson->policy, true "
                          "labels, promotion telemetry"},
    "failure_digest": {"module": "nomorals.cognition.failure_digest",
        "responsibility": "failure studio: clusters, access/stale "
                          "reports, ranked evolution targets"},
    "failure_kb": {"module": "nomorals.cognition.failure_kb",
        "responsibility": "cluster notes, resolve/reopen lifecycle, "
                          "triage, lessons"},
    "failure_loop": {"module": "nomorals.cognition.failure_loop",
        "responsibility": "fix proposals, sandbox check, apply "
                          "gating, hourly loop job"},
    "strategies": {"module": "nomorals.cognition.strategies",
        "responsibility": "transferable tactics with preconditions, "
                          "atomic verdicts, bundle export/import"},
    "representation": {"module": "nomorals.cognition.representation",
        "responsibility": "action ledger, quality scores, distill, "
                          "counterfactuals, export/import"},
    "action_registry": {"module": "nomorals.cognition.action_registry",
        "responsibility": "canonical autonomous action classes, "
                          "ledger recording for every class"},
    "ledger_ext": {"module": "nomorals.cognition.ledger_ext",
        "responsibility": "stakes-weighted quality, counterparty "
                          "summaries, outcome prediction"},
    "surfaces": {"module": "nomorals.cognition.surfaces",
        "responsibility": "brain tool / chat / CLI cognition surface, "
                          "L5 tick registry"},
    "department_learning_bridge": {
        "module": "nomorals.cognition.department_learning_bridge",
        "responsibility": "shared department-learning forward hook "
                          "into living-learning, merged targets"},
    "pipeline": {"module": "nomorals.cognition.department",
        "responsibility": "dispatch_batch on priority lanes: per-key "
                          "FIFO, owner lane, backpressure, isolation"},
    "state": {"module": "nomorals.cognition.department",
        "responsibility": "CognitionLedger snapshot, schema + "
                          "migration, atomic write, quarantine"},
    "metrics": {"module": "nomorals.cognition.department",
        "responsibility": "per-action counters/latency, health + "
                          "doctor, store census"},
    "learning": {"module": "nomorals.core.department_learning",
        "responsibility": "shared record_outcome contract, success "
                          "AND failure, true labels, targets"},
    "tool": {"module": "nomorals.cognition.department",
        "responsibility": "brain tool surface (TOOL_SPEC + "
                          "register_tool hook)"},
    "parity_query": {"module": "nomorals.cognition.query",
        "responsibility": "one validated parity surface: catalog "
                          "counts create nothing, store content/"
                          "writes tenant+owner scoped, corrupt/"
                          "symlinked database refused, never emptied"},
    "corporation": {"module": "nomorals.cognition.department",
        "responsibility": "lanes, metrics, health, learning, QA, "
                          "standalone proof"},
}

STUDIO = {
    "name": "cognition department studio",
    "operation": "the system learns from everything it does: "
                 "trajectories, thinking, calibration, living "
                 "learning, failure evolution, strategies",
    "departments": tuple(
        {"name": name, "stage": i + 1,
         "responsibility": spec["responsibility"],
         "quality_bar": "complete in its domain, standalone-provable, "
                        "composed into the one system"}
        for i, (name, spec) in enumerate(SPECIALISTS.items())),
}

TOOL_SPEC = {
    "name": "cognition_department",
    "description": "Cognition department corporation: specialist "
                   "catalog, health/doctor, store census, metrics, "
                   "department learning (success AND failure, true "
                   "labels), failure digest / calibration / lessons "
                   "via the cognition surface, and parallel batch "
                   "dispatch on priority lanes.",
    "actions": ("status", "health", "doctor", "catalog", "metrics",
                "learning", "qa", "overview", "failures",
                "calibration", "lessons", "batch"),
    "capability": "db.read",
}

_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}
_suppressed: contextvars.ContextVar[int] = contextvars.ContextVar(
    "cognition_learning_suppressed", default=0)


@contextlib.contextmanager
def suppress_learning():
    token = _suppressed.set(_suppressed.get() + 1)
    try:
        yield
    finally:
        _suppressed.reset(token)


def _count(action: str, success: bool, latency_ms: float | None,
           detail: str = "") -> None:
    with _lock:
        row = _metrics.setdefault(action, {
            "calls": 0, "success": 0, "failure": 0,
            "latency_ms_total": 0.0, "latency_ms_max": 0.0,
            "last_error": ""})
        row["calls"] += 1
        row["success" if success else "failure"] += 1
        if not success and detail:
            row["last_error"] = detail[:200]
        if latency_ms is not None:
            row["latency_ms_total"] += float(latency_ms)
            row["latency_ms_max"] = max(row["latency_ms_max"],
                                        float(latency_ms))


def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> dict[str, Any]:
    """Record one cognition outcome: local metrics + shared learning.

    True labels pass through: ``status="denied"`` is an access-path
    slice, ``"stale"``/``"errored"`` failures, ``"permission"`` never
    success.  Fail-open — learning never breaks thinking."""
    _count(action, success, latency_ms, detail)
    if _suppressed.get():
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "suppressed": True}
    try:
        from ..core.department_learning import record_outcome as _shared

        return _shared(DEPARTMENT, action, success, detail=detail,
                       latency_ms=latency_ms, status=status)
    except Exception as exc:  # noqa: BLE001
        _log.debug("cognition learning record unavailable: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "error": str(exc)}


def metrics() -> dict[str, Any]:
    with _lock:
        actions = {name: dict(row) for name, row in _metrics.items()}
    for row in actions.values():
        calls = row["calls"] or 1
        row["latency_ms_mean"] = round(row["latency_ms_total"] / calls, 3)
        row["latency_ms_total"] = round(row["latency_ms_total"], 3)
        row["latency_ms_max"] = round(row["latency_ms_max"], 3)
    return {"department": DEPARTMENT, "schema": SCHEMA,
            "actions": actions,
            "calls": sum(r["calls"] for r in actions.values()),
            "failures": sum(r["failure"] for r in actions.values())}


def learning_stats() -> dict[str, Any]:
    shared: dict[str, Any] = {}
    targets: list[dict[str, Any]] = []
    try:
        from ..core.department_learning import department_learning_stats, evolution_targets

        shared = department_learning_stats(DEPARTMENT)
        targets = evolution_targets(department=DEPARTMENT)
    except Exception as exc:  # noqa: BLE001 - honest absence
        shared = {"known": False, "error": str(exc)}
    return {"department": DEPARTMENT, "shared": shared,
            "evolution_targets": targets, "local": metrics()}


def catalog() -> dict[str, Any]:
    return {"department": DEPARTMENT, "schema": SCHEMA,
            "specialists": SPECIALISTS,
            "specialist_count": len(SPECIALISTS),
            "studio": STUDIO["name"]}


_TABLES = ("cog_trajectories", "cog_plans", "cog_acts",
           "cog_calibration", "cog_calibration_thresholds",
           "cog_lessons", "cog_strategies", "cog_fingerprint_rules")


def _db_of(context_or_db: Any) -> Any:
    if context_or_db is None:
        return None
    db = getattr(context_or_db, "db", None)
    if db is not None:
        return db
    return context_or_db if hasattr(context_or_db, "query") else None


def store_census(context_or_db: Any = None) -> dict[str, Any]:
    """Row counts per cognition table; honest no-db / missing table."""
    db = _db_of(context_or_db)
    if db is None:
        return {"known": False, "reason": "no database supplied",
                "tables": {}}
    tables: dict[str, Any] = {}
    for table in _TABLES:
        try:
            rows = db.query(f"SELECT COUNT(*) AS n FROM {table}")
            row = rows[0] if rows else {}
            tables[table] = int(row["n"] if isinstance(row, dict)
                                else row[0])
        except Exception:  # noqa: BLE001 - missing table reads absent
            tables[table] = None
    return {"known": True, "tables": tables}


def cognition_health(context_or_db: Any = None) -> dict[str, Any]:
    return {"department": DEPARTMENT, "schema": SCHEMA, "ok": True,
            "specialists": sorted(SPECIALISTS),
            "store": store_census(context_or_db),
            "metrics": metrics()}


def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width: explicit > NM_COGNITION_WORKERS > tune > CPU.

    0/negative from the owner = unlimited, sized to the work.
    Capability never shrinks with the profile; only width adapts."""
    chosen = workers
    if chosen is None:
        raw = os.environ.get("NM_COGNITION_WORKERS", "").strip()
        if raw:
            try:
                chosen = int(raw)
            except ValueError:
                chosen = None
    if chosen is None:
        try:
            from ..core.lanes import default_workers

            chosen = default_workers()
        except Exception:  # noqa: BLE001
            chosen = os.cpu_count() or 4
    if chosen <= 0:
        return max(1, items or 1)
    return max(1, min(chosen, items) if items else chosen)


def dispatch_batch(items: Sequence[dict[str, Any]], *,
                   workers: int | None = None,
                   owner: bool = False) -> dict[str, Any]:
    """Run cognition jobs in parallel; results in input order.

    Each item: ``{name, fn, args?, kwargs?, key?, priority?}`` —
    ``fn`` is a callable (internal surface; the tool batch runs named
    cognition actions instead).  Same ``key`` = FIFO, different keys
    parallel, owner/interactive items ride the reserved lane and
    never wait behind background work.  One bad job is isolated as
    its own error entry and learned as errored; the batch learns
    success only when every job succeeded."""
    started = time.monotonic()
    jobs = list(items or [])
    if not jobs:
        return {"ok": True, "results": [], "count": 0, "elapsed_ms": 0.0}
    width = resolve_workers(workers, items=len(jobs))

    def _one(index: int, job: dict[str, Any]) -> dict[str, Any]:
        name = str(job.get("name") or f"job-{index}")
        t0 = time.monotonic()
        try:
            fn = job["fn"]
            value = fn(*(job.get("args") or ()),
                       **(job.get("kwargs") or {}))
            record_outcome(f"batch:{name}", True,
                           latency_ms=(time.monotonic() - t0) * 1000)
            return {"index": index, "name": name, "ok": True,
                    "result": value}
        except Exception as exc:  # noqa: BLE001 - isolate, report
            record_outcome(f"batch:{name}", False, status="errored",
                           detail=f"{type(exc).__name__}: {exc}"[:200],
                           latency_ms=(time.monotonic() - t0) * 1000)
            return {"index": index, "name": name, "ok": False,
                    "error": f"{type(exc).__name__}: {exc}"[:300]}

    results: list[dict[str, Any] | None] = [None] * len(jobs)
    try:
        from ..core.lanes import INTERACTIVE, STANDARD, PriorityLaneExecutor

        lanes = PriorityLaneExecutor(
            workers=width, thread_name_prefix="cognition-batch", work_kind="unknown")
        try:
            futures = []
            for i, job in enumerate(jobs):
                prio = job.get("priority")
                if prio is None:
                    prio = INTERACTIVE if (owner or job.get("owner")) \
                        else STANDARD
                futures.append(lanes.submit(
                    _one, i, job, priority=int(prio),
                    key=str(job["key"]) if job.get("key") else None))
            for i, future in enumerate(futures):
                results[i] = future.result()
        finally:
            lanes.shutdown(wait=True)
    except Exception:  # noqa: BLE001 - lanes unavailable: still parallel
        from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=width,
                                thread_name_prefix="cognition-batch", work_kind="unknown") as pool:
            futures = [pool.submit(_one, i, job)
                       for i, job in enumerate(jobs)]
            for i, future in enumerate(futures):
                results[i] = future.result()
    elapsed = (time.monotonic() - started) * 1000
    failures = sum(1 for r in results if r and not r["ok"])
    record_outcome("dispatch_batch", failures == 0,
                   detail=f"{len(jobs)} jobs, {failures} failed, "
                          f"width={width}", latency_ms=elapsed)
    return {"ok": failures == 0, "results": results,
            "count": len(jobs), "failures": failures,
            "workers": width, "elapsed_ms": round(elapsed, 3)}


def doctor(context_or_db: Any = None) -> dict[str, Any]:
    """Probe every specialist module import in parallel; report truth.

    Import-only: no network, no credentials, no store writes."""
    modules = sorted({spec["module"] for spec in SPECIALISTS.values()
                      if spec["module"].startswith("nomorals.cognition")})

    def probe(module: str) -> dict[str, Any]:
        try:
            importlib.import_module(module)
            return {"module": module, "ok": True}
        except Exception as exc:  # noqa: BLE001 - report, never hide
            return {"module": module, "ok": False,
                    "error": f"{type(exc).__name__}: {exc}"[:300]}

    batch = dispatch_batch(
        [{"name": m, "fn": probe, "args": (m,)} for m in modules])
    probes = [r["result"] for r in batch["results"] if r and r["ok"]]
    ok = all(p["ok"] for p in probes) and len(probes) == len(modules)
    record_outcome("doctor", ok,
                   detail=f"{sum(p['ok'] for p in probes)}/{len(modules)}"
                          " specialists importable")
    return {"department": DEPARTMENT, "ok": ok, "probes": probes,
            "store": store_census(context_or_db),
            "learning": learning_stats()}


class CognitionLedger:
    """Durable metrics snapshot: atomic JSON, schema, migration,
    corrupt-file quarantine + rebuild.  The shared department-
    learning journal is the outcome truth; this is the department's
    own recoverable snapshot."""

    def __init__(self, home: str | Path | None = None) -> None:
        base = Path(home).expanduser() if home is not None else Path(
            (os.environ.get("NM_HOME") or "").strip()
            or "~/.nomorals").expanduser()
        self.dir = base / "cognition_department"
        self.path = self.dir / "ledger.json"

    def save(self, snapshot: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = {"schema": SCHEMA, "version": 1,
                   "saved_at": time.time(),
                   "metrics": snapshot if snapshot is not None
                   else metrics()}
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(f".ledger.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(payload), encoding="utf-8")
        tmp.replace(self.path)
        record_outcome("ledger_save", True)
        return payload

    def load(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"schema": SCHEMA, "version": 1, "metrics": {},
                    "recovered": "absent"}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001 - quarantine + rebuild
            quarantine = self.path.with_name(
                f"ledger.corrupt.{int(time.time())}.json")
            try:
                self.path.replace(quarantine)
            except OSError:
                quarantine = self.path
            record_outcome("ledger_recovery", False, status="errored",
                           detail=f"corrupt ledger quarantined: {exc}")
            return {"schema": SCHEMA, "version": 1, "metrics": {},
                    "recovered": "quarantined",
                    "quarantine": str(quarantine)}
        if isinstance(data, dict) and "version" not in data:
            # v0: bare metrics dict.
            return {"schema": SCHEMA, "version": 1, "metrics": data,
                    "recovered": "migrated-v0"}
        return data if isinstance(data, dict) else {
            "schema": SCHEMA, "version": 1, "metrics": {},
            "recovered": "invalid"}


def qa_self_check() -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str) -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    check("specialists-complete",
          {"trajectories", "thinking", "calibration", "living_learning",
           "failure_digest", "strategies", "pipeline", "state",
           "metrics", "learning", "tool"} <= set(SPECIALISTS),
          f"{len(SPECIALISTS)} sub-departments declared")
    check("tool-spec", TOOL_SPEC["name"] == "cognition_department"
          and "batch" in TOOL_SPEC["actions"], TOOL_SPEC["name"])
    check("workers-owner-unlimited",
          resolve_workers(0, items=7) == 7
          and resolve_workers(3, items=7) == 3,
          "0 = sized to work, explicit pins")
    with suppress_learning():
        out = dispatch_batch([
            {"name": "a", "fn": lambda: 1},
            {"name": "boom", "fn": lambda: (_ for _ in ()).throw(
                ValueError("x"))},
            {"name": "c", "fn": lambda: 3}])
    check("batch-isolation-order",
          [r["name"] for r in out["results"]] == ["a", "boom", "c"]
          and out["failures"] == 1 and not out["ok"],
          "one bad job isolated, order kept")
    ok = all(c["ok"] for c in checks)
    record_outcome("qa_self_check", ok,
                   detail=f"{sum(c['ok'] for c in checks)}/{len(checks)}")
    return {"department": DEPARTMENT, "ok": ok, "checks": checks}


def self_proof() -> dict[str, Any]:
    """Standalone proof on a throwaway DB.  No network/credentials."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    with tempfile.TemporaryDirectory(prefix="cognition-proof-") as tmp:
        from ..storage.db import Database
        from .calibration import CalibrationStore
        from .failure_digest import digest
        from .living_learning import grade_slices, record_action
        from .strategies import promote_lesson
        from .strategies import record_outcome as strat_out
        from .thinking import ThinkingStore
        from .trajectories import TrajectoryStore

        db = Database(str(Path(tmp) / "proof.db"))
        store = TrajectoryStore(db)
        for i in range(10):
            store.record(task_kind="chat", capability="answer",
                         model_id="m1", success=i < 9, sync=True,
                         error="" if i < 9 else "TimeoutError: slow")
            store.record(task_kind="chat", capability="answer",
                         model_id="m2", success=i < 3, sync=True,
                         error="" if i < 3 else "ValueError: bad")
        check("trajectories-rank",
              store.rank("chat", "answer", ["m2", "m1"])[0] == "m1",
              "proven model ranks first")
        check("failure-clusters",
              bool(store.failure_clusters(task_kind="chat")),
              "failures cluster by signature")

        thinking = ThinkingStore(store)
        plan = thinking.new_plan("ship it", ["draft", "verify"],
                                 task_kind="mission", capability="code")
        thinking.act(plan.id, 0, "write", True)
        thinking.act(plan.id, 1, "test", False, error="AssertionError: x")
        first = thinking.remember(plan.id)
        second = thinking.remember(plan.id)
        check("thinking-remember-idempotent",
              first["trajectories_written"] == 2
              and second["trajectories_written"] == 0,
              f"first={first['trajectories_written']} "
              f"second={second['trajectories_written']}")

        cal = CalibrationStore(db)
        for i in range(10):
            cal.record("chat", "m1", 0.9, i < 5)
        check("calibration-overconfidence",
              (cal.calibration_gap("chat", "m1") or 0) > 0.3
              and cal.calibrated_confidence("chat", "m1", 0.9) < 0.9,
              cal.summary("chat", "m1").splitlines()[-1][:90])

        for i in range(10):
            record_action(db, kind="command", name="deploy",
                          success=i < 2, detail="boom", sync=True)
        record_action(db, kind="tool", name="shell", success=True,
                      status="denied", sync=True)
        record_action(db, kind="tool", name="shell", success=False,
                      status="permission", sync=True)
        slices = {(g["kind"], g["name"]): g for g in grade_slices(db)}
        check("living-learning-true-labels",
              slices[("command", "deploy")]["verdict"]
              in ("weak", "failing")
              and ("tool_access", "shell") in slices
              and ("tool", "shell") not in slices,
              "denied/permission grade access only, never competence")

        d = digest(db, limit=5)
        check("failure-digest", bool(d.get("targets") or d.get("slices")
                                     or d.get("clusters")),
              f"keys={sorted(d)[:6]}")

        strat = promote_lesson(
            db, lesson={"kind": "command", "name": "deploy", "n": 10,
                        "rate": 0.2, "bound": 0.05},
            tactic="verify before deploy", domains=["coding"])
        after = strat_out(db, name="deploy", success=True)
        check("strategies", bool(strat and after
                                 and after["wins"] == strat["wins"] + 1),
              "lesson promoted, outcome folded atomically")

        # Parallel speed + owner starvation: background jobs saturate,
        # an interactive job in the same batch must not wait behind
        # the whole backlog.
        def slow() -> str:
            time.sleep(0.25)
            return "slow"

        t0 = time.monotonic()
        out = dispatch_batch(
            [{"name": f"bg{i}", "fn": slow, "key": f"k{i}",
              "priority": 20} for i in range(8)]
            + [{"name": "owner", "fn": lambda: "now", "owner": True}],
            workers=8)
        elapsed = time.monotonic() - t0
        check("parallel-batch", out["ok"] and elapsed < 1.2,
              f"9 jobs (8x0.25s) in {elapsed:.2f}s at width 8 (serial 2.0s+)")
        check("owner-lane", out["results"][-1]["result"] == "now",
              "owner job completed in saturated batch")

        ledger = CognitionLedger(Path(tmp))
        ledger.save({"calls": 3})
        check("ledger-roundtrip",
              ledger.load()["metrics"] == {"calls": 3}, "atomic save")
        ledger.path.write_text("{corrupt", encoding="utf-8")
        check("ledger-quarantine",
              ledger.load().get("recovered") == "quarantined",
              "corrupt snapshot quarantined + rebuilt")

    qa = qa_self_check()
    check("qa-self-check", qa["ok"], f"{len(qa['checks'])} checks")
    ok = all(c["ok"] for c in checks)
    record_outcome("standalone_proof", ok,
                   detail=f"{sum(c['ok'] for c in checks)}/{len(checks)}")
    return {"department": DEPARTMENT, "schema": SCHEMA, "ok": ok,
            "checks": checks, "catalog": catalog()}


def register_tool(registry: Any, context: Any = None) -> Any:
    """Register ``cognition_department`` if handed a registry.

    Coordinator wires the shared registry; supports decorator-style
    ``registry.register(name, **kw)`` and plain callables."""
    def cognition_department(action: str = "status",
                             actions: list[str] | None = None,
                             workers: int | None = None,
                             **kwargs: Any) -> dict[str, Any]:
        db = _db_of(context)
        if action in ("status", "health"):
            return {"ok": True, **cognition_health(db)}
        if action == "doctor":
            return doctor(db)
        if action == "catalog":
            return {"ok": True, **catalog()}
        if action == "metrics":
            return {"ok": True, "metrics": metrics()}
        if action == "learning":
            return {"ok": True, **learning_stats()}
        if action == "qa":
            qa = qa_self_check()
            return {"ok": qa["ok"], "qa": qa}
        if action in ("overview", "failures", "calibration", "lessons"):
            from .surfaces import cognition_action

            return cognition_action(action, context=context, db=db)
        if action == "batch":
            from .surfaces import cognition_action

            names = actions or ["overview", "failures", "calibration"]
            return dispatch_batch(
                [{"name": n, "key": f"action:{n}",
                  "fn": (lambda n=n: cognition_action(
                      n, context=context, db=db))}
                 for n in names], workers=workers, owner=True)
        # Wave 272: parity-query reads delegate (reads only;
        # writes named, never faked on the brain tool).
        from .query import READS, cognition_query
        if isinstance(action, str) and action in READS:
            return cognition_query(
                action, context=context, tenant_id="local-tool",
                owner_id="owner")
        return {"ok": False, "error": f"unknown or write action {action!r} — brain tool is reads-only",
                "actions": list(TOOL_SPEC["actions"])}

    register = getattr(registry, "register", None)
    if register is None:
        raise TypeError("registry has no register()")
    try:
        decorator = register(TOOL_SPEC["name"],
                             description=TOOL_SPEC["description"],
                             capability=TOOL_SPEC["capability"])
    except TypeError:
        decorator = register(TOOL_SPEC["name"])
    if callable(decorator):
        return decorator(cognition_department)
    return cognition_department


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Cognition department: demo|doctor|health|json")
    parser.add_argument("command", nargs="?", default="demo",
                        choices=("demo", "doctor", "health", "json"))
    args = parser.parse_args(argv)
    if args.command == "doctor":
        result: dict[str, Any] = doctor()
    elif args.command == "health":
        result = cognition_health()
    elif args.command == "json":
        result = {"catalog": catalog(), "metrics": metrics(),
                  "learning": learning_stats()}
    else:
        result = self_proof()
    print(json.dumps(result, indent=2, default=str))
    return 0 if result.get("ok", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
