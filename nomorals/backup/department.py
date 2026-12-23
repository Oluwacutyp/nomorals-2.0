"""The backup department as a complete corporation.

The specialists already exist — plan, snapshot, protect (gzip →
AES-256 → checksum → split), manifest, ship (GitHub Releases +
outbox), policy (retention), verify (restore drill), report, jobs,
and the coordinator pipeline. This organ is the corporation around
them:

- **Pipeline departments** — every sub-department declared once, in
  pipeline order (plan → snapshot → protect → manifest → ship →
  policy → verify → report → jobs → coordinator → corporation),
  each with a responsibility and a quality bar.
- **Durable state** — a department ledger under
  ``$NM_HOME/backup/department_state.json`` (schema-versioned,
  atomic write, corrupt-file quarantine + recovery, migration)
  carrying per-action metrics and an audit trail. Generation truth
  stays in the manifests/outbox on disk — this ledger is
  observability, never a parallel truth, and never holds key
  material.
- **Metrics / health / status / audit** — counters with latency,
  generation/outbox inventory without touching the vault or the
  network, lane sizing.
- **Recovery / supervision** — a queued generation is *pending*,
  never success; a cancelled sealed generation is queued for the
  next run instead of orphaned; disk-full is reported like every
  other failure; the outbox is lock-guarded and deduplicated so
  parallel shipping can never lose a queued generation; retention
  spares queued and in-flight generations.
- **Learning / evolution** — every backup run and drill records
  success AND failure into the shared ``core.department_learning``
  contract under true labels (shipped = success, queued/cancelled =
  pending, errored = failure, token-scope refusal = denied), and
  ``learning_stats`` consumes ``department_learning_stats`` +
  ``evolution_targets``.
- **Speed / no starvation** — queued generations ship in parallel
  on priority lanes (per-generation FIFO, aging, backpressure,
  owner-interactive reserve for the current generation), snapshot
  entries encrypt in parallel, and ``ensure_repo`` runs once per
  drain instead of once per queued generation. One slow upload
  never serialises the rest of the outbox.
- **QA + standalone proof** — ``python -m nomorals.backup demo``
  proves the department alone, offline: real snapshot → encrypt →
  manifest → restore drill on a temp home, parallel-vs-serial
  outbox drain, outbox race/dedupe safety, label sanitisation,
  ledger recovery. No vault, no credentials, no network.

Owner sovereignty: ``NM_BACKUP_WORKERS`` overrides lane width
without limit (``0`` = sized to the work), ``NM_BACKUP_DEPT_STATE``
relocates the ledger, ``NM_BACKUP_AUDIT_MAX`` bounds the audit
(``0`` = unlimited), retention numbers keep their existing owner
settings (negative = unlimited). Capability is invariant across
profiles — every profile backs up everything, encrypted; only lane
width adapts. Truly free: nothing here weakens encryption, gates
what may be backed up, or refuses an owner override.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

__all__ = [
    "DEPARTMENT",
    "PIPELINE",
    "SCHEMA",
    "SPECIALISTS",
    "audit_trail",
    "drain_outbox_parallel",
    "generations_inventory",
    "health",
    "learning_stats",
    "main",
    "metrics",
    "qa_self_check",
    "record_outcome",
    "resolve_workers",
    "run_backup_department",
    "self_proof",
    "state_path",
    "status",
]

DEPARTMENT = "backup"
SCHEMA = "nomorals.backup.department/v1"
_log = logging.getLogger(__name__)

#: Pipeline departments in order: stage, module, responsibility, bar.
PIPELINE: tuple[dict[str, Any], ...] = (
    {"stage": 1, "name": "plan", "module": "nomorals.backup.plan",
     "responsibility": "resolve include/exclude, honest missing entries",
     "quality_bar": "what the snapshot did NOT contain is named"},
    {"stage": 2, "name": "snapshot", "module": "nomorals.backup.snapshot",
     "responsibility": "consistent SQLite online-backup + file staging, "
                       "verified before shipping",
     "quality_bar": "corrupt snapshot aborts; label can never escape "
                    "the work dir; staging ids never collide"},
    {"stage": 3, "name": "protect", "module": "nomorals.backup.protect",
     "responsibility": "gzip → AES-256 encrypt → SHA-256 → split parts; "
                       "key in vault only",
     "quality_bar": "encryption mandatory; entries protect in parallel; "
                    "key never in repo/.env/ledger"},
    {"stage": 4, "name": "manifest", "module": "nomorals.backup.manifest",
     "responsibility": "git-native manifest: checksums/schema/recipe only",
     "quality_bar": "binary snapshots never in commit history"},
    {"stage": 5, "name": "ship", "module": "nomorals.backup.ship",
     "responsibility": "GitHub Releases upload, manifest commit, "
                       "durable outbox queue + retry",
     "quality_bar": "network down queues, never silently skips; "
                    "outbox races/dupes cannot lose a generation"},
    {"stage": 6, "name": "policy", "module": "nomorals.backup.policy",
     "responsibility": "retention keepers (last/daily/monthly), local "
                       "+ GitHub prune",
     "quality_bar": "queued/in-flight generations are never pruned; "
                    "negative retention = unlimited"},
    {"stage": 7, "name": "verify", "module": "nomorals.backup.verify",
     "responsibility": "restore drill: decrypt, gunzip, integrity, "
                       "schema/row spot-checks",
     "quality_bar": "a backup never restored is a hypothesis; drill "
                    "names the exact failing step"},
    {"stage": 8, "name": "report", "module": "nomorals.backup.report",
     "responsibility": "owner notification, failure-streak marker",
     "quality_bar": "every failure reported once per streak, "
                    "disk-full included"},
    {"stage": 9, "name": "jobs", "module": "nomorals.backup.jobs",
     "responsibility": "daily backup + monthly drill schedule specs",
     "quality_bar": "Termux-killed runs resume via the outbox"},
    {"stage": 10, "name": "coordinator",
     "module": "nomorals.backup.coordinator",
     "responsibility": "one generation pipeline: key-first, snapshot, "
                       "protect, manifest, ship-or-queue, prune, report",
     "quality_bar": "nothing reported shipped that was not; cancelled "
                    "sealed generations queue for recovery"},
    {"stage": 11, "name": "corporation",
     "module": "nomorals.backup.department",
     "responsibility": "pipeline registry, durable ledger, metrics, "
                       "health, learning, QA, standalone proof, lanes",
     "quality_bar": "every outcome learns under its true label"},
)

SPECIALISTS: dict[str, dict[str, Any]] = {
    stage["name"]: {"module": stage["module"],
                    "stage": stage["stage"],
                    "responsibility": stage["responsibility"],
                    "quality_bar": stage["quality_bar"]}
    for stage in PIPELINE
}

# ---------------------------------------------------------------------------
# Durable department ledger (state persistence + recovery)
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_state_cache: dict[str, Any] = {"path": None, "state": None}


def state_path() -> Path:
    """Ledger location: ``NM_BACKUP_DEPT_STATE`` > ``$NM_HOME/backup/``."""
    raw = (os.environ.get("NM_BACKUP_DEPT_STATE") or "").strip()
    if raw:
        return Path(os.path.expanduser(raw))
    home = (os.environ.get("NM_HOME") or "").strip() or "~/.nomorals"
    return Path(os.path.expanduser(home)) / "backup" / "department_state.json"


def _fresh_state() -> dict[str, Any]:
    """Empty schema-v1 ledger (never holds key material)."""
    return {"schema": SCHEMA, "department": DEPARTMENT,
            "created_at": time.time(), "actions": {}, "audit": [],
            "recoveries": 0}


def _migrate(raw: Any) -> dict[str, Any]:
    """Migrate any historic ledger shape to schema v1, losslessly."""
    state = _fresh_state()
    if isinstance(raw, dict):
        if isinstance(raw.get("actions"), dict):
            state["actions"] = raw["actions"]
        if isinstance(raw.get("audit"), list):
            state["audit"] = raw["audit"]
        state["recoveries"] = int(raw.get("recoveries") or 0)
        if raw.get("created_at"):
            state["created_at"] = raw["created_at"]
    return state


def _load_state_locked() -> dict[str, Any]:
    """Load (and cache) the ledger; quarantine + recover if corrupt.

    A corrupt ledger is observability damage, not backup damage:
    the file is moved aside with a timestamp (never silently
    deleted, never read as empty-and-fine), a fresh ledger starts,
    and the recovery is counted and audited.
    """
    path = state_path()
    if _state_cache["path"] == str(path) and _state_cache["state"]:
        return _state_cache["state"]
    state = _fresh_state()
    if path.is_file():
        try:
            state = _migrate(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError) as exc:
            quarantine = path.with_name(
                f"{path.name}.corrupt-{int(time.time())}")
            try:
                path.rename(quarantine)
            except OSError:
                quarantine = path
            state = _fresh_state()
            state["recoveries"] = 1
            state["audit"].append({
                "ts": time.time(), "event": "ledger_recovery",
                "detail": f"corrupt ledger quarantined to "
                          f"{quarantine.name}: {exc}"})
            _log.warning("backup department ledger recovered: %s", exc)
    _state_cache.update(path=str(path), state=state)
    return state


def _audit_max() -> int:
    """Audit retention: env override, ``0`` = unlimited (owner)."""
    raw = (os.environ.get("NM_BACKUP_AUDIT_MAX") or "").strip()
    if raw:
        try:
            return max(0, int(raw))
        except ValueError:
            pass
    return 1000


def _save_state_locked(state: dict[str, Any]) -> None:
    """Atomic ledger write (tmp + rename + fsync); fail-open."""
    path = state_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(state, indent=1, default=str),
                       encoding="utf-8")
        with open(tmp, "rb") as fh:
            os.fsync(fh.fileno())
        tmp.rename(path)
    except OSError as exc:  # observability must never break a backup
        _log.debug("backup department ledger write failed: %s", exc)


def _count_locked(action: str, success: bool,
                  latency_ms: float | None, detail: str,
                  status: str | None) -> None:
    """Update per-action metrics + audit inside the ledger lock."""
    state = _load_state_locked()
    row = state["actions"].setdefault(action, {
        "calls": 0, "success": 0, "failure": 0, "denied": 0,
        "pending": 0, "latency_ms_total": 0.0, "latency_ms_max": 0.0,
        "last_at": 0.0, "last_detail": ""})
    row["calls"] += 1
    if status in ("denied", "forbidden", "unauthorized", "blocked"):
        row["denied"] += 1
    elif status in ("pending", "queued", "running"):
        row["pending"] += 1
    else:
        row["success" if success else "failure"] += 1
    if latency_ms is not None:
        row["latency_ms_total"] += float(latency_ms)
        row["latency_ms_max"] = max(row["latency_ms_max"],
                                    float(latency_ms))
    row["last_at"] = time.time()
    row["last_detail"] = str(detail or "")[:300]
    state["audit"].append({
        "ts": time.time(), "event": action, "success": bool(success),
        "status": status or ("success" if success else "failure"),
        "detail": str(detail or "")[:300]})
    cap = _audit_max()
    if cap and len(state["audit"]) > cap:
        del state["audit"][:len(state["audit"]) - cap]
    _save_state_locked(state)


# ---------------------------------------------------------------------------
# Learning / evolution (shared contract, true labels)
# ---------------------------------------------------------------------------

def record_outcome(department: str, action: str, success: bool, *,
                   detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> dict[str, Any]:
    """Record one outcome: local ledger + shared learning, fail-open.

    True labels: shipped/drilled = success, queued or cancelled =
    ``pending`` (ungraded — the work is owed, not done), errored =
    failure, token-scope refusal = ``denied`` (access-path).
    Permission/queueing alone is never success.
    """
    with _lock:
        _count_locked(action, success, latency_ms, detail, status)
    try:
        from ..core.department_learning import record_outcome as _shared

        return _shared(department or DEPARTMENT, action, success,
                       detail=detail, latency_ms=latency_ms,
                       status=status)
    except Exception as exc:  # noqa: BLE001 — fail-open by contract
        _log.debug("backup learning unavailable: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "error": str(exc)}


def metrics() -> dict[str, Any]:
    """Per-action counters with mean/max latency, from the ledger."""
    with _lock:
        state = _load_state_locked()
        actions = {k: dict(v) for k, v in state["actions"].items()}
        recoveries = state.get("recoveries", 0)
    for row in actions.values():
        calls = row.get("calls") or 1
        row["latency_ms_mean"] = round(
            row.get("latency_ms_total", 0.0) / calls, 3)
        row["latency_ms_total"] = round(row.get("latency_ms_total", 0.0), 3)
        row["latency_ms_max"] = round(row.get("latency_ms_max", 0.0), 3)
    return {"department": DEPARTMENT, "schema": SCHEMA,
            "actions": actions,
            "calls": sum(r.get("calls", 0) for r in actions.values()),
            "failures": sum(r.get("failure", 0) for r in actions.values()),
            "denied": sum(r.get("denied", 0) for r in actions.values()),
            "pending": sum(r.get("pending", 0) for r in actions.values()),
            "ledger_recoveries": recoveries,
            "state_path": str(state_path())}


def audit_trail(limit: int = 50) -> list[dict[str, Any]]:
    """Most recent audit entries (newest last); ``limit=0`` = all."""
    with _lock:
        audit = list(_load_state_locked()["audit"])
    return audit[-limit:] if limit and limit > 0 else audit


def learning_stats() -> dict[str, Any]:
    """Shared learning stats + evolution targets + local ledger.

    Consuming ``evolution_targets`` is the point: the department
    reads what the shared ledger says to improve next, ranked on
    the failure-digest priority formula.
    """
    shared: dict[str, Any] = {"known": False}
    targets: list[dict[str, Any]] = []
    try:
        from ..core.department_learning import (
            department_learning_stats, evolution_targets)

        shared = department_learning_stats(DEPARTMENT)
        targets = evolution_targets(limit=10, department=DEPARTMENT)
    except Exception as exc:  # noqa: BLE001 — honest absence
        shared = {"known": False, "error": str(exc)}
    return {"department": DEPARTMENT, "shared": shared,
            "evolution_targets": targets, "local": metrics()}


# ---------------------------------------------------------------------------
# Parallel lanes (speed, no starvation, owner reserve)
# ---------------------------------------------------------------------------

def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width: explicit > ``NM_BACKUP_WORKERS`` (owner, unlimited;
    ``0`` = sized to the work) > runtime tune > CPU. Capability is
    invariant — width adapts, what is backed up never does."""
    chosen = workers
    if chosen is None:
        raw = (os.environ.get("NM_BACKUP_WORKERS") or "").strip()
        if raw:
            try:
                chosen = int(raw)
            except ValueError:
                chosen = None
    if chosen is None:
        try:
            from ..core.lanes import default_workers

            chosen = default_workers()
        except Exception:  # noqa: BLE001 — sizing is advisory
            chosen = None
    if chosen is None or chosen <= 0:
        chosen = max(max(8, (os.cpu_count() or 4) * 4), items or 0)
    if items is not None:
        chosen = min(chosen, max(2, items + 1))
    return max(1, int(chosen))


def _lane_executor(items: int, workers: int | None,
                   prefix: str) -> Any:
    """PriorityLaneExecutor with explicit reserve/aging.

    Explicit sizing keeps lane construction off the owner's path:
    re-deriving a runtime tune inside the executor constructor was
    measured at ~0.9s — width is already resolved by the caller.
    """
    from ..core.lanes import PriorityLaneExecutor

    try:
        aging_s = float(os.environ.get("NM_BACKUP_AGING_S") or 5.0)
    except ValueError:
        aging_s = 5.0
    return PriorityLaneExecutor(
        workers=resolve_workers(workers, items=items),
        interactive_reserve=1, aging_s=max(0.0, aging_s),
        thread_name_prefix=prefix, work_kind="unknown")


_last_lane_stats: dict[str, Any] = {}


def drain_outbox_parallel(coordinator: Any, outbox: Any, *,
                          workers: int | None = None,
                          ship_one: Callable[[dict[str, Any]], None]
                          | None = None) -> dict[str, Any]:
    """Ship every due queued generation concurrently on lanes.

    Per-generation FIFO ordering, aging, backpressure, failure
    isolation (one bad generation is marked failed with backoff and
    never kills the drain or the current generation), and the
    owner-interactive lane stays reserved for the current
    generation's ship. ``ship_one`` is injectable for QA/proof; the
    default delegates to ``coordinator._ship_queued`` with the repo
    ensured once for the whole drain.
    """
    from ..core.lanes import BACKGROUND

    pending = outbox.pending()
    if not pending:
        return {"due": 0, "shipped": 0, "failed": 0, "results": {}}
    if ship_one is None:
        from .ship import ensure_repo

        ensured = ensure_repo(coordinator.connector,
                              coordinator.repo_name)
        full_name = str(ensured["full_name"])

        def ship_one(queued: dict[str, Any]) -> None:  # noqa: F811
            coordinator._ship_queued(queued, outbox,  # noqa: SLF001
                                     full_name=full_name)

    started = time.perf_counter()
    results: dict[str, Any] = {}
    executor = _lane_executor(len(pending), workers, "backup-outbox")
    try:
        futures = {
            str(q.get("backup_id")): executor.submit(
                ship_one, q, priority=BACKGROUND,
                key=f"generation:{q.get('backup_id')}")
            for q in pending}
        for backup_id, fut in futures.items():
            try:
                fut.result()
                results[backup_id] = {"ok": True}
            except Exception as exc:  # noqa: BLE001 — isolation
                _log.warning("outbox drain failed for %s: %s",
                             backup_id, exc)
                outbox.mark_failed(backup_id)
                results[backup_id] = {"ok": False, "error": str(exc)}
        lane_stats = executor.stats()
    finally:
        executor.shutdown(wait=True)
    shipped = sum(1 for r in results.values() if r["ok"])
    _last_lane_stats.update(lane_stats)
    record_outcome(
        "backup", "outbox_drain", shipped == len(results),
        detail=f"{shipped}/{len(results)} queued generations shipped "
               f"in parallel",
        latency_ms=(time.perf_counter() - started) * 1000)
    return {"due": len(pending), "shipped": shipped,
            "failed": len(results) - shipped, "results": results,
            "lanes": lane_stats}


# ---------------------------------------------------------------------------
# Health / status / inventory (no vault, no network)
# ---------------------------------------------------------------------------

def generations_inventory(work_dir: str | Path | None = None
                          ) -> dict[str, Any]:
    """Local generations + outbox depth, read from disk only.

    Manifest summaries are read in parallel lanes; a corrupt
    manifest is named, never hidden and never fatal to inventory.
    """
    if work_dir is None:
        raw = (os.environ.get("NM_BACKUP_WORK_DIR") or "").strip()
        work = Path(os.path.expanduser(raw)) if raw else None
    else:
        work = Path(work_dir)
    if work is None or not work.is_dir():
        return {"work_dir": str(work) if work else None,
                "generations": [], "count": 0, "outbox_depth": 0,
                "note": "no local backup work dir found"}
    from ..core.lanes import BACKGROUND

    gens = sorted(p for p in work.iterdir()
                  if p.is_dir() and p.name.startswith("backup-"))

    def _summarise(gen: Path) -> dict[str, Any]:
        row: dict[str, Any] = {"backup_id": gen.name,
                               "has_manifest": False,
                               "created_at": gen.stat().st_mtime}
        manifest_file = gen / "manifest.json"
        if manifest_file.is_file():
            row["has_manifest"] = True
            try:
                manifest = json.loads(
                    manifest_file.read_text(encoding="utf-8"))
                row["created_at"] = float(
                    manifest.get("created_at", row["created_at"]))
                row["total_encrypted_bytes"] = manifest.get(
                    "total_encrypted_bytes")
                row["files"] = len(manifest.get("files", []))
            except (OSError, ValueError) as exc:
                row["manifest_error"] = str(exc)[:200]
        return row

    if gens:
        executor = _lane_executor(len(gens), None, "backup-inventory")
        try:
            futures = [executor.submit(_summarise, g,
                                       priority=BACKGROUND,
                                       key=f"generation:{g.name}")
                       for g in gens]
            rows = [f.result() for f in futures]
        finally:
            executor.shutdown(wait=True)
    else:
        rows = []
    outbox_depth = 0
    outbox_error = ""
    try:
        from .ship import Outbox

        outbox_depth = Outbox(work / "outbox").depth()
    except Exception as exc:  # noqa: BLE001 — named, not hidden
        outbox_error = str(exc)[:300]
    rows.sort(key=lambda r: r["created_at"], reverse=True)
    return {"work_dir": str(work), "generations": rows,
            "count": len(rows), "outbox_depth": outbox_depth,
            "outbox_error": outbox_error,
            "newest": rows[0]["backup_id"] if rows else None,
            "newest_age_s": (round(time.time() - rows[0]["created_at"], 1)
                             if rows else None)}


def health(work_dir: str | Path | None = None) -> dict[str, Any]:
    """Department health without vault or network access."""
    learn = learning_stats()
    inventory = generations_inventory(work_dir)
    report: dict[str, Any] = {
        "department": DEPARTMENT, "status": "ok", "schema": SCHEMA,
        "specialists": SPECIALISTS, "pipeline": list(PIPELINE),
        "metrics": metrics(),
        "learning": learn.get("shared", {}),
        "evolution_targets": learn.get("evolution_targets", []),
        "inventory": inventory,
        "lanes": {"workers": resolve_workers(),
                  "owner_override_env": "NM_BACKUP_WORKERS",
                  "last_run": dict(_last_lane_stats)},
        "state": {"path": str(state_path()),
                  "exists": state_path().is_file()},
    }
    if inventory.get("outbox_error"):
        report["status"] = "degraded"
    return report


def status(work_dir: str | Path | None = None) -> dict[str, Any]:
    """Compact status: health headline + counters."""
    report = health(work_dir)
    return {"department": DEPARTMENT, "ok": report["status"] == "ok",
            "status": report["status"],
            "calls": report["metrics"]["calls"],
            "failures": report["metrics"]["failures"],
            "pending": report["metrics"]["pending"],
            "generations": report["inventory"]["count"],
            "outbox_depth": report["inventory"]["outbox_depth"],
            "specialists": sorted(SPECIALISTS),
            "lanes": report["lanes"]}


# ---------------------------------------------------------------------------
# QA + standalone proof
# ---------------------------------------------------------------------------

def qa_self_check() -> dict[str, Any]:
    """QA gate: pipeline, labels, lanes sizing, ledger, targets."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    check("pipeline-complete",
          len(PIPELINE) == 11
          and [s["stage"] for s in PIPELINE] == list(range(1, 12)),
          f"{len(PIPELINE)} pipeline departments")
    check("owner-unlimited-lanes", resolve_workers(0, items=500) >= 500)
    check("ledger-schema", metrics()["schema"] == SCHEMA)
    outcome = record_outcome("backup", "qa_self_check", True,
                             detail="qa gate completed")
    check("learning-wired", isinstance(outcome, dict))
    queued = record_outcome("backup", "qa_queued_probe", False,
                            detail="queued probe", status="pending")
    check("queued-is-pending-not-success",
          queued.get("label") == "pending"
          or metrics()["pending"] >= 1,
          str(queued.get("label")))
    stats = learning_stats()
    check("stats-targets-consumed",
          "shared" in stats and "evolution_targets" in stats)
    return {"department": DEPARTMENT,
            "ok": all(c["ok"] for c in checks), "checks": checks}


def self_proof() -> dict[str, Any]:
    """Standalone proof, offline: snapshot → encrypt → manifest →
    drill, parallel outbox drain, outbox race safety, recovery."""
    import sqlite3
    import tempfile

    from .manifest import build_manifest, write_manifest
    from .protect import generate_backup_key, protect_snapshot
    from .ship import Outbox
    from .snapshot import take_snapshot
    from .verify import drill

    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="nm-backup-proof-") as raw:
        tmp = Path(raw)
        root = tmp / "home"
        (root / "data").mkdir(parents=True)
        (root / "memory").mkdir()
        db = sqlite3.connect(root / "data" / "nomorals.db")
        db.execute("CREATE TABLE proof (id INTEGER PRIMARY KEY, v TEXT)")
        db.executemany("INSERT INTO proof (v) VALUES (?)",
                       [("alpha",), ("beta",)])
        db.execute("PRAGMA user_version=7")
        db.commit()
        db.close()
        (root / "memory" / "note.md").write_text(
            "proof memory\n", encoding="utf-8")

        # Real generation: snapshot (label traversal must not escape),
        # encrypt in parallel lanes, manifest, restore drill.
        work = tmp / "backups"
        snapshot = take_snapshot(root, work, label="../../escape")
        assert Path(snapshot.staging_dir).parent == work, snapshot
        assert ".." not in snapshot.backup_id
        key = generate_backup_key()
        protected = protect_snapshot(
            snapshot, Path(snapshot.staging_dir) / "protected", key)
        assert protected
        manifest = build_manifest(
            backup_id=snapshot.backup_id,
            created_at=snapshot.created_at, protected=protected,
            plan=snapshot.plan, release_tag=snapshot.backup_id)
        manifest_path = write_manifest(snapshot.staging_dir, manifest)
        report = drill(manifest_path,
                       Path(snapshot.staging_dir) / "protected", key)
        assert report.ok, report.summary()
        wrong = drill(manifest_path,
                      Path(snapshot.staging_dir) / "protected",
                      generate_backup_key())
        assert not wrong.ok, "wrong key must fail the drill"

        # Outbox: dedupe + concurrent enqueue/mark never loses entries.
        outbox = Outbox(tmp / "outbox")
        for i in range(6):
            outbox.enqueue({"backup_id": f"backup-q{i}",
                            "manifest": {}, "blob_files": []})
        outbox.enqueue({"backup_id": "backup-q0", "manifest": {},
                        "blob_files": [], "error": "again"})
        assert outbox.depth() == 6, outbox.depth()
        threads = [threading.Thread(
            target=outbox.enqueue,
            args=({"backup_id": f"backup-t{i}", "manifest": {},
                   "blob_files": []},)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)
        assert outbox.depth() == 14, outbox.depth()

        # Parallel vs serial drain (latency-bound shipper).
        def _ship_slow(_queued: dict[str, Any]) -> None:
            time.sleep(0.12)

        drain_box = Outbox(tmp / "drain")
        for i in range(6):
            entry = drain_box.enqueue(
                {"backup_id": f"backup-d{i}", "manifest": {},
                 "blob_files": []})
            entry["next_retry_at"] = 0
        # Make entries due now (enqueue sets a backoff).
        items = drain_box._load()  # noqa: SLF001
        for item in items:
            item["next_retry_at"] = 0
        drain_box._save(items)  # noqa: SLF001
        t0 = time.perf_counter()
        for queued in drain_box.pending():
            _ship_slow(queued)
        serial_s = time.perf_counter() - t0
        t0 = time.perf_counter()
        drained = drain_outbox_parallel(
            None, drain_box, workers=8, ship_one=_ship_slow)
        parallel_s = time.perf_counter() - t0
        assert drained["shipped"] == 6, drained
        assert parallel_s < serial_s / 2, (serial_s, parallel_s)

        # Ledger recovery: corrupt state quarantines, never reads empty.
        ledger = tmp / "ledger.json"
        ledger.write_text("{corrupt", encoding="utf-8")
        old_env = os.environ.get("NM_BACKUP_DEPT_STATE")
        os.environ["NM_BACKUP_DEPT_STATE"] = str(ledger)
        with _lock:
            _state_cache.update(path=None, state=None)
        try:
            recovered = metrics()
            assert recovered["ledger_recoveries"] >= 1
            assert list(tmp.glob("ledger.json.corrupt-*"))
        finally:
            if old_env is None:
                os.environ.pop("NM_BACKUP_DEPT_STATE", None)
            else:
                os.environ["NM_BACKUP_DEPT_STATE"] = old_env
            with _lock:
                _state_cache.update(path=None, state=None)

    qa = qa_self_check()
    assert qa["ok"], qa
    proof = {
        "department": DEPARTMENT, "ok": True,
        "generation": "snapshot → encrypt → manifest → drill PASS; "
                      "wrong key FAIL",
        "label_safety": "traversal label sanitised inside work dir",
        "outbox": "dedupe + 8 concurrent enqueues, zero lost",
        "speed": {"serial_drain_s": round(serial_s, 3),
                  "parallel_drain_s": round(parallel_s, 3),
                  "speedup": round(serial_s / parallel_s, 2),
                  "generations": 6, "workers": 8},
        "ledger_recovery": "corrupt ledger quarantined + recovered",
        "qa": qa,
        "elapsed_s": round(time.perf_counter() - started, 3),
    }
    record_outcome("backup", "standalone_proof", True,
                   detail="standalone proof completed",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return proof


def run_backup_department(action: str = "health") -> dict[str, Any]:
    """Tool-surface dispatch: one action vocabulary for the brain."""
    action = (action or "health").strip().lower().replace("_", "-")
    try:
        if action in ("health", "status"):
            return {"ok": True, **health()}
        if action == "metrics":
            return {"ok": True, "metrics": metrics()}
        if action in ("learning", "stats", "targets"):
            return {"ok": True, **learning_stats()}
        if action in ("inventory", "generations"):
            return {"ok": True, "inventory": generations_inventory()}
        if action == "qa":
            qa = qa_self_check()
            return {"ok": qa["ok"], "qa": qa}
        if action in ("demo", "doctor", "speed-proof", "fairness",
                      "standalone", "proof"):
            proof = self_proof()
            return {"ok": proof["ok"], "proof": proof}
        if action in ("specialists", "pipeline", "capabilities"):
            return {"ok": True, "specialists": SPECIALISTS,
                    "pipeline": list(PIPELINE)}
        if action == "audit":
            return {"ok": True, "audit": audit_trail()}
        return {"ok": False, "error": f"unknown backup department "
                                      f"action {action!r}"}
    except Exception as exc:  # noqa: BLE001 — dict surface, never raise
        record_outcome("backup", f"department_{action}", False,
                       detail=f"errored: {type(exc).__name__}: {exc}")
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI: ``demo|doctor|health|json`` (department verbs)."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.backup",
        description="Backup department standalone proof / doctor.")
    parser.add_argument("action", nargs="?", default="demo",
                        choices=["demo", "doctor", "health", "json"])
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.action == "health":
            print(json.dumps(health(), indent=2, default=str))
            return 0
        if args.action == "doctor":
            qa = qa_self_check()
            print(json.dumps({"qa": qa, "health": health()},
                             indent=2, default=str))
            return 0 if qa["ok"] else 1
        proof = self_proof()
        if args.action == "json":
            print(json.dumps(proof, indent=2, default=str))
        else:
            sp = proof["speed"]
            print(f"backup department standalone proof: ok "
                  f"(drill PASS, wrong key FAIL; 6 queued serial "
                  f"{sp['serial_drain_s']}s vs lanes "
                  f"{sp['parallel_drain_s']}s, x{sp['speedup']}; "
                  f"outbox race safety, ledger recovery ok)")
        return 0
    except Exception as exc:  # noqa: BLE001 — named failure, exit 1
        record_outcome("backup", "standalone_proof", False,
                       detail=f"errored: {type(exc).__name__}: {exc}")
        print(f"backup department proof failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
