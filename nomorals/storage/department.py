"""The storage department: a complete corporation, one system.

Storage is the spine every other department stands on — SQLite
substrate with write agents, migrations, durable work queue, KV,
document store + sidecar federation, blobs/S3, FTS, vectors, backups,
replication, parity/carry, health/housekeeping.  The specialists were
deep; the department around them was not: no learning loop (the
systemic ``learning_evolution = 0``), queue consumers leased and
completed one job at a time, batch enqueue paid a savepoint + probes
+ a routed write per job, organ stores in commerce/travel opened bare
raw connections that crashed cross-thread, backup/replication
verification and housekeeping legs ran serially, and there was no
unified health/metrics/QA surface or standalone proof.

Wave 9 completes the corporation, composed into the one system:

- **Specialist registry** — named sub-departments covering EVERY
  module in the package; QA verifies every capability is owned and
  every module is covered.
- **Parallel pipeline** — priority lanes
  (:class:`nomorals.core.lanes.PriorityLaneExecutor`): parallel across
  keys, FIFO within a key, reserved owner lane background storage
  work can never starve, aging, backpressure.  The queue consumer
  (:meth:`WorkQueue.run_workers`), batch enqueue/lease/complete/fail,
  parallel backup/replication verification and parallel housekeeping
  legs are the department's own fast paths, not demos.
- **Durability/recovery** — WAL + write agents + busy timeouts,
  ``ThreadLocalSQLite``/``organ_connection`` for organ-owned files,
  fenced leases with reclaim, integrity-checked backups, corrupt
  stores quarantined never erased, honest admin writes.
- **Learning/evolution** — success AND failure recorded through
  ``nomorals.core.department_learning.record_outcome`` under true
  labels (errored=failure, denied=access-path, stale=failure,
  permission never success); ``learning_stats`` consumes stats +
  evolution targets back.  Fail-open: learning never breaks storage.
- **Profile-aware sizing, capability invariants** — lane widths
  adapt to profile/env; the capability set is identical on every
  profile.  Owner env pins (``NM_STORAGE_WORKERS``,
  ``NM_STORAGE_OWNER_RESERVE``) win without limit.
- **Standalone proof** — ``python -m nomorals.storage.department
  health|metrics|learning|qa|self-test|demo|speed-proof`` exercises
  the whole department on temp files: no network, no credentials.

Truly free posture: nothing here filters what the owner stores,
queues, or backs up; caps are owner-configurable sizing, never
capability gates.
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
from typing import Any, Callable, Sequence

__all__ = [
    "DEPARTMENT", "SCHEMA", "MODULES", "CAPABILITIES", "SPECIALISTS",
    "TOOL_SPEC", "specialist_registry", "storage_sizing",
    "capability_matrix", "metrics", "record_storage_outcome",
    "learning_stats", "StoragePipeline", "department_status",
    "health", "doctor", "qa_self_check", "self_test", "speed_proof",
    "demo", "run_storage_department", "main",
]

_log = logging.getLogger(__name__)

DEPARTMENT = "storage"
SCHEMA = "storage-department/1"

MODULES = (
    "__init__", "analytics", "artifacts", "atomic_write", "backup",
    "blob", "caps", "carry", "conversations", "cookie_estate",
    "cutover", "db", "delivery_records", "docstore", "failures",
    "fts", "hashchain", "health", "kv", "migrations", "models",
    "parity", "queue", "replication", "repository",
    "router_telemetry", "rowstore", "s3blob", "schedule_claim",
    "schema", "share", "sidecars", "vectors", "department",
    "query", "__main__",
)

CAPABILITIES = (
    "sqlite_substrate", "write_agents", "organ_connections",
    "migrations", "work_queue", "batch_consumers", "kv_store",
    "document_store", "sidecar_federation", "blobs", "search_fts",
    "vectors", "analytics", "backups", "replication", "parity_carry",
    "health_housekeeping", "durability_recovery", "failure_ledger",
    "parallel_pipeline", "learning", "metrics", "doctor",
    "parity_query",
)

PROFILE_KINDS = ("embedded", "termux", "mobile", "vps", "pc",
                 "workstation")
_PROFILE_WORKERS = {"embedded": 2, "termux": 4, "mobile": 4,
                    "vps": 4, "pc": 8, "workstation": 16}


@dataclass(frozen=True)
class Specialist:
    name: str
    unit: str
    capabilities: tuple[str, ...]
    entrypoint: str
    description: str

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "unit": self.unit,
                "capabilities": list(self.capabilities),
                "entrypoint": self.entrypoint,
                "description": self.description}


def _spec(name, unit, caps, entry, desc):
    return Specialist(name, unit, caps, entry, desc)


SPECIALISTS: tuple[Specialist, ...] = (
    _spec("sqlite-substrate", "db", ("sqlite_substrate", "write_agents",
          "organ_connections", "durability_recovery"),
          "nomorals.storage.db.Database",
          "Thread-local WAL connections, write agents (one writer, "
          "acknowledged only after apply), ThreadLocalSQLite organ "
          "connections, integrity checks, hardened raw connects."),
    _spec("atomic-writes", "atomic_write", ("durability_recovery",),
          "nomorals.storage.atomic_write",
          "Unique-tmp + fsync + replace + dir-fsync file publication."),
    _spec("migrations", "migrations", ("migrations",),
          "nomorals.storage.migrations.MIGRATIONS",
          "Frozen numbered migration chain for the central store."),
    _spec("schema-runner", "schema", ("migrations",),
          "nomorals.storage.schema.MigrationRunner",
          "Apply/status/history with savepoint atomicity."),
    _spec("work-queue", "queue", ("work_queue", "batch_consumers",
          "durability_recovery"),
          "nomorals.storage.queue.WorkQueue",
          "At-least-once leases with fencing tokens, queueing locks, "
          "backpressure, batch enqueue/lease/complete/fail, parallel "
          "run_workers consumer, cron recurring jobs."),
    _spec("schedule-claims", "schedule_claim", ("work_queue",),
          "nomorals.storage.schedule_claim.ScheduleClaimStore",
          "Durable scheduler claim fencing."),
    _spec("kv", "kv", ("kv_store",), "nomorals.storage.kv.KVStore",
          "Namespaced KV with TTL, CAS, counters, seam pickup."),
    _spec("document-store", "docstore", ("document_store",),
          "nomorals.storage.docstore.open_document_store",
          "SQLite/Mongo document seam, shadow parity, backend status."),
    _spec("sidecars", "sidecars", ("sidecar_federation",),
          "nomorals.storage.sidecars.sidecar_port",
          "Federation registry: every organ store classified, ports "
          "with lazy one-time import."),
    _spec("rowstore", "rowstore", ("document_store",),
          "nomorals.storage.rowstore.RowTable",
          "Row-shaped documents over the seam with CAS fencing."),
    _spec("carry", "carry", ("parity_carry",),
          "nomorals.storage.carry.run_parity_gate",
          "Central-table carry dispositions + parity gate."),
    _spec("parity", "parity", ("parity_carry",),
          "nomorals.storage.parity.check_document_parity",
          "Document/KV parity checksums and housekeeping."),
    _spec("cutover", "cutover", ("parity_carry", "durability_recovery"),
          "nomorals.storage.cutover",
          "Backend cutover with read-only probes."),
    _spec("blobs", "blob", ("blobs",), "nomorals.storage.blob.BlobStore",
          "Content-addressed blobs, trash/orphan sweep, quotas."),
    _spec("s3-blobs", "s3blob", ("blobs",),
          "nomorals.storage.s3blob.open_blob_store",
          "S3-compatible blob backend + presigned URLs."),
    _spec("artifacts", "artifacts", ("blobs",),
          "nomorals.storage.artifacts",
          "Artifact registry/resolution over blob storage."),
    _spec("share", "share", ("blobs",), "nomorals.storage.share",
          "Share links/ticks over stored artifacts."),
    _spec("fts", "fts", ("search_fts",), "nomorals.storage.fts.FTSIndex",
          "FTS5 indexes, safe match queries, drift/optimize."),
    _spec("vectors", "vectors", ("vectors",),
          "nomorals.storage.vectors.VectorStore",
          "Embedder-space-tagged vector search (incomparable spaces "
          "never compared)."),
    _spec("analytics", "analytics", ("analytics",),
          "nomorals.storage.analytics.open_analytics",
          "DuckDB/SQLite analytics backends + exports."),
    _spec("backups", "backup", ("backups", "durability_recovery"),
          "nomorals.storage.backup.BackupManager",
          "Integrity-verified snapshots, retention, restore, "
          "parallel verify_all."),
    _spec("replication", "replication", ("replication",),
          "nomorals.storage.replication.SqliteReplicator",
          "Snapshot generations with sha256 + integrity verify, "
          "parallel verify_all, lag/RPO."),
    _spec("health", "health", ("health_housekeeping", "doctor"),
          "nomorals.storage.health.storage_health",
          "One read-only health core + parallel-leg housekeeping."),
    _spec("caps", "caps", ("health_housekeeping",),
          "nomorals.storage.caps",
          "Owner-configurable storage caps (sizing, not capability)."),
    _spec("conversations", "conversations", ("sqlite_substrate",),
          "nomorals.storage.conversations",
          "Conversation persistence over the substrate."),
    _spec("cookie-estate", "cookie_estate", ("sqlite_substrate",),
          "nomorals.storage.cookie_estate",
          "Browser cookie estate storage/probes."),
    _spec("delivery-records", "delivery_records", ("work_queue",),
          "nomorals.storage.delivery_records",
          "Delivery receipts/reconciliation records."),
    _spec("hashchain", "hashchain", ("durability_recovery",),
          "nomorals.storage.hashchain",
          "Hash-chained append-only records, ordered submission."),
    _spec("models", "models", ("sqlite_substrate",),
          "nomorals.storage.models", "Shared storage record models."),
    _spec("repository", "repository", ("sqlite_substrate",),
          "nomorals.storage.repository",
          "Repository layer over Database transactions."),
    _spec("router-telemetry", "router_telemetry", ("metrics",),
          "nomorals.storage.router_telemetry",
          "LLM router telemetry persistence."),
    _spec("failure-ledger", "failures", ("failure_ledger",),
          "nomorals.storage.failures.record_failure",
          "Storage failure ledger feeding the failure digest."),
    _spec("package-surface", "__init__", ("doctor",),
          "nomorals.storage",
          "Package exports: Database, WorkQueue, KV, blobs, vectors."),
    _spec('parity-query', 'query', ('parity_query',), 'nomorals.storage.query.storage_query',
          'One validated parity surface: catalog counts create nothing, caller content tenant+owner scoped, corrupt/symlinked store refused never emptied.'),
    _spec("department", "department",
          ("parallel_pipeline", "learning", "metrics", "doctor"),
          "nomorals.storage.department.run_storage_department",
          "This corporation: registry, lanes, learning, QA, proofs."),
)

TOOL_SPEC = {
    "name": "storage_department",
    "description": ("Storage department: health, metrics, learning, "
                    "QA, speed proof. Complete corporation, "
                    "standalone-proven, learns success and failure."),
    "department_actions": ("health", "metrics", "learning", "qa",
                           "status", "capabilities", "doctor", "demo",
                           "speed_proof", "self_test"),
    "handler": "nomorals.storage.department.run_storage_department",
    "parameters": {"action": "str — one of department_actions"},
}


def specialist_registry() -> dict[str, Any]:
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


def storage_sizing(profile_kind: str = "") -> dict[str, Any]:
    """Lane widths adapt; capabilities never do. Owner pins unlimited."""
    if profile_kind is not None and not isinstance(profile_kind, str):
        raise ValueError("profile_kind must be a string")
    kind = (profile_kind or "").strip().lower()
    workers = _PROFILE_WORKERS.get(kind, 8)
    source = f"profile:{kind}" if kind in _PROFILE_WORKERS else "default"
    raw = os.environ.get("NM_STORAGE_WORKERS", "").strip()
    if raw:
        try:
            workers = max(1, int(raw))
            source = "env NM_STORAGE_WORKERS"
        except ValueError:
            pass
    reserve = 1
    raw_r = os.environ.get("NM_STORAGE_OWNER_RESERVE", "").strip()
    if raw_r:
        try:
            reserve = max(0, int(raw_r))
        except ValueError:
            pass
    return {"profile_kind": kind or "detected", "workers": workers,
            "owner_reserve": reserve, "sizing_source": source,
            "capabilities": list(CAPABILITIES)}


def capability_matrix() -> dict[str, Any]:
    per_profile = {k: storage_sizing(k)["capabilities"]
                   for k in PROFILE_KINDS}
    invariant = all(v == list(CAPABILITIES)
                    for v in per_profile.values())
    return {"capabilities": list(CAPABILITIES),
            "per_profile": per_profile,
            "capability_invariant_holds": invariant}


# -- metrics + learning -----------------------------------------------------

class _Metrics:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._actions: dict[str, dict[str, Any]] = {}
        self._audit: deque[dict[str, Any]] = deque(maxlen=512)
        self._started_at = time.time()

    def record(self, action, success, *, latency_ms=None, label=""):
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
        except Exception:  # noqa: BLE001
            _log.debug("storage metrics record failed", exc_info=True)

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
                        if total else None)}
            return {"department": DEPARTMENT,
                    "started_at": self._started_at, "actions": actions,
                    "audit_tail": list(self._audit)[-20:]}


_METRICS = _Metrics()


def metrics() -> dict[str, Any]:
    return _METRICS.snapshot()


def _learning_enabled() -> bool:
    raw = (os.environ.get("NM_STORAGE_LEARNING") or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


def record_storage_outcome(action: str, success: bool, *,
                           detail: str = "",
                           latency_ms: float | None = None,
                           status: str | None = None) -> dict[str, Any]:
    """Record one storage outcome, success AND failure, true label."""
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
    except Exception as exc:  # noqa: BLE001 - fail-open
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "error": str(exc)}


def learning_stats() -> dict[str, Any]:
    out: dict[str, Any] = {"department": DEPARTMENT,
                           "local_metrics": metrics()}
    try:
        from ..core.department_learning import department_learning_stats, evolution_targets
        out["shared"] = department_learning_stats(DEPARTMENT)
        out["evolution_targets"] = evolution_targets(
            department=DEPARTMENT)
        out["shared_available"] = True
    except Exception as exc:  # noqa: BLE001
        out["shared_available"] = False
        out["shared_error"] = f"{type(exc).__name__}: {exc}"
    return out


# -- parallel pipeline --------------------------------------------------------

class StoragePipeline:
    """Priority lanes for storage work: parallel across keys, FIFO
    within one key, reserved owner lane."""

    def __init__(self, workers: int | None = None, *,
                 owner_reserve: int | None = None) -> None:
        from ..core.lanes import PriorityLaneExecutor
        sizing = storage_sizing()
        self._executor = PriorityLaneExecutor(
            workers=workers or sizing["workers"],
            interactive_reserve=(sizing["owner_reserve"]
                                 if owner_reserve is None
                                 else owner_reserve),
            thread_name_prefix="nm-storage", work_kind="unknown")

    def submit(self, fn: Callable[..., Any], *args: Any,
               key: str = "", owner: bool = False) -> Any:
        from ..core.lanes import BACKGROUND, INTERACTIVE, STANDARD
        priority = INTERACTIVE if owner else (
            STANDARD if key else BACKGROUND)
        return self._executor.submit(fn, *args, priority=priority,
                                     key=key or None)

    def stats(self) -> dict[str, Any]:
        return self._executor.stats()

    def shutdown(self, wait: bool = True) -> None:
        self._executor.shutdown(wait=wait)


# -- status / health / doctor -------------------------------------------------

def department_status() -> dict[str, Any]:
    registry = specialist_registry()
    return {
        "department": DEPARTMENT, "schema": SCHEMA,
        "specialists": len(SPECIALISTS),
        "capabilities": list(CAPABILITIES),
        "unowned_capabilities": registry["unowned_capabilities"],
        "uncovered_modules": registry["uncovered_modules"],
        "sizing": storage_sizing(),
        "capability_invariant_holds":
            capability_matrix()["capability_invariant_holds"],
        "learning_enabled": _learning_enabled(),
        "metrics_actions": sorted(metrics()["actions"]),
    }


def health() -> dict[str, Any]:
    status = department_status()
    ok = (not status["unowned_capabilities"]
          and not status["uncovered_modules"]
          and status["capability_invariant_holds"])
    return {"ok": ok, **status}


def doctor() -> dict[str, Any]:
    """Import every module in the package; report, never hide."""
    import importlib
    errors: dict[str, str] = {}
    for module in MODULES:
        if module == "__init__":
            continue
        try:
            importlib.import_module(f"nomorals.storage.{module}")
        except Exception as exc:  # noqa: BLE001
            errors[module] = f"{type(exc).__name__}: {exc}"
    return {"ok": not errors, "modules_checked": len(MODULES) - 1,
            "import_errors": errors, **department_status()}


# -- standalone proof -----------------------------------------------------------

def _temp_queue(tmp: str):
    from .db import Database
    from .migrations import MIGRATIONS
    from .queue import WorkQueue
    from .schema import MigrationRunner
    db = Database(os.path.join(tmp, "proof.db"))
    MigrationRunner(db).apply_all(MIGRATIONS)
    return db, WorkQueue(db)


def demo() -> dict[str, Any]:
    """Machinery-only proof on temp files (labelled as such)."""
    import tempfile
    checks: dict[str, Any] = {}
    with tempfile.TemporaryDirectory(prefix="nm-storage-demo-") as tmp:
        db, queue = _temp_queue(tmp)
        try:
            ids = queue.enqueue_many(
                "demo", [{"i": i} for i in range(24)])
            checks["enqueue_many"] = len(ids) == 24
            checks["dedupe_lock"] = (
                queue.enqueue_many("demo", [{"x": 1}, {"x": 2}],
                                   queueing_lock="one")
                == [queue.enqueue("demo", {"x": 3},
                                  queueing_lock="one")] * 2)
            result = queue.run_workers(
                "demo", lambda job: job.payload.get("i", 0) * 2,
                workers=8)
            checks["run_workers"] = result["handled"] == 25
            # Fencing: stale generation cannot complete.
            queue.enqueue("fence", {"v": 1})
            first = queue.lease_one("fence", "w1", lease_seconds=0.01)
            time.sleep(0.02)
            second = queue.lease_one("fence", "w2")
            checks["fencing"] = (
                first is not None and second is not None
                and queue.complete_many([(first, "stale")])[first.id]
                is False
                and queue.complete_many([(second, "ok")])[second.id]
                is True)
            checks["reconcile"] = queue.reconcile(ids + ["missing"]) \
                == ["missing"]
            checks["integrity"] = db.integrity_check() == "ok"
            checks["journal_wal"] = db.journal_mode() == "wal"
        finally:
            db.close()
        # Organ connection: cross-thread use + WAL (the wave-9 fix).
        from .db import organ_connection
        conn = organ_connection(os.path.join(tmp, "organ.db"))
        conn.execute("CREATE TABLE t (v INTEGER)")
        conn.commit()
        seen: list[Any] = []

        def cross_thread() -> None:
            conn.execute("INSERT INTO t VALUES (7)")
            conn.commit()
            seen.append(conn.execute(
                "SELECT v FROM t").fetchone()[0])

        thread = threading.Thread(target=cross_thread)
        thread.start()
        thread.join()
        checks["organ_cross_thread"] = seen == [7]
        checks["organ_wal"] = conn.journal_mode() == "wal"
        conn.close()
    ok = all(checks.values())
    record_storage_outcome("demo", ok,
                           detail="machinery-only temp-file proof")
    return {"ok": ok, "checks": checks, "machinery_only": True}


def speed_proof(jobs: int = 240, *, workers: int = 8,
                handler_sleep_s: float = 0.01) -> dict[str, Any]:
    """Parallel consumer + batch paths vs the serial shape."""
    if isinstance(jobs, bool) or not isinstance(jobs, int) \
            or jobs < 1:
        raise ValueError(
            "jobs must be a whole number >= 1 (0 is named, "
            "never defaulted)")
    if isinstance(workers, bool) or not isinstance(workers, int) \
            or workers < 1:
        raise ValueError("workers must be a whole number >= 1")
    if isinstance(handler_sleep_s, bool) or not isinstance(
            handler_sleep_s, (int, float)) or handler_sleep_s < 0:
        raise ValueError("handler_sleep_s must be a number >= 0")
    import tempfile
    with tempfile.TemporaryDirectory(prefix="nm-storage-speed-") as tmp:
        db, queue = _temp_queue(tmp)
        try:
            started = time.monotonic()
            queue.enqueue_many("speed", [{"i": i} for i in range(jobs)])
            enqueue_s = time.monotonic() - started

            def handler(job: Any) -> int:
                time.sleep(handler_sleep_s)
                return job.payload["i"]

            result = queue.run_workers("speed", handler,
                                       workers=workers)
            serial_estimate_s = jobs * handler_sleep_s
            ok = (result["handled"] == jobs
                  and result["elapsed_s"] < serial_estimate_s / 2)
            record_storage_outcome("speed_proof", ok,
                                   latency_ms=result["elapsed_s"] * 1000)
            return {"ok": ok, "jobs": jobs, "workers": workers,
                    "enqueue_many_s": round(enqueue_s, 4),
                    "parallel_elapsed_s": result["elapsed_s"],
                    "serial_estimate_s": round(serial_estimate_s, 4),
                    "speedup_vs_serial": round(
                        serial_estimate_s
                        / max(result["elapsed_s"], 1e-9), 2),
                    "handled": result["handled"]}
        finally:
            db.close()


def qa_self_check() -> dict[str, Any]:
    registry = specialist_registry()
    checks = {
        "all_capabilities_owned": not registry["unowned_capabilities"],
        "all_modules_covered": not registry["uncovered_modules"],
        "capability_invariant":
            capability_matrix()["capability_invariant_holds"],
        "tool_spec_handler": TOOL_SPEC["handler"].endswith(
            "run_storage_department"),
    }
    return {"ok": all(checks.values()), "checks": checks,
            "registry": registry}


def self_test() -> dict[str, Any]:
    qa = qa_self_check()
    demo_result = demo()
    speed = speed_proof(jobs=120)
    ok = qa["ok"] and demo_result["ok"] and speed["ok"]
    return {"ok": ok, "qa": qa["checks"], "demo": demo_result,
            "speed": speed}


def run_storage_department(action: str, args: str = "",
                           **kwargs: Any) -> dict[str, Any]:
    if action is not None and not isinstance(action, str):
        return {"department": DEPARTMENT, "ok": False,
                "error_kind": "bad_input",
                "error": "action must be a string"}
    if args is not None and not isinstance(args, str):
        return {"department": DEPARTMENT, "ok": False,
                "error_kind": "bad_input",
                "error": "args must be a string"}
    _act = (action or "health").strip().lower().replace("-", "_")
    if _act not in ('health', 'status', 'metrics', 'learning', 'capabilities', 'qa', 'doctor', 'demo', 'speed_proof', 'self_test'):
        from .query import STORAGE_QUERY_ACTIONS, storage_query
        if _act in STORAGE_QUERY_ACTIONS:
            kwargs.setdefault("tenant_id", "local-tool")
            kwargs.setdefault("owner_id", "owner")
            if args and "text" not in kwargs:
                kwargs["text"] = args
            return storage_query(_act, **kwargs)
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
    return {"ok": False, "error": f"unknown action {action!r}",
            "actions": list(TOOL_SPEC["department_actions"])}


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    action = args[0] if args else "health"
    result = run_storage_department(action)
    print(json.dumps(result, indent=2, default=str))
    return 0 if result.get("ok", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
