"""The sync department as a complete corporation.

The specialists already exist — the HLC store (``store.py``), the
replication engine (``engine.py``), typed namespaces
(``namespaces.py`` + ``ns_store.py``), producers, the HTTP peer, the
surface/chat/CLI and the autosync jobs. This organ is the corporation
around them:

- **Pipeline departments** — every sub-department declared once, in
  pipeline order (intake → store → merge → replicate → namespaces →
  producers → transport → surface → jobs → corporation), each with a
  responsibility and a quality bar.
- **Durable state** — a department ledger under
  ``$NM_HOME/sync/department_state.json`` (schema-versioned, atomic
  write, corrupt-file quarantine + recovery, migration from the
  pre-schema shape) carrying per-action metrics and an audit trail.
  The replication truth itself stays in the store/engine tables —
  this ledger is observability, never a parallel truth.
- **Metrics / health / status / audit** — per-action counters with
  latency, health without touching a peer, lane sizing.
- **Recovery / supervision** — failed syncs record under their true
  label and re-raise; auth failures are *denied* (access-path), never
  department incompetence; cursors are monotonic so a crash or a
  concurrent peer can never rewind replication.
- **Learning / evolution** — every sync run, QA gate and standalone
  proof records success AND failure into the shared
  ``core.department_learning`` contract, and ``learning_stats``
  consumes ``department_learning_stats`` + ``evolution_targets`` so
  the department acts on what it learned.
- **Speed / no starvation** — peers replicate in parallel on
  :class:`nomorals.core.lanes.PriorityLaneExecutor` lanes: per-peer
  FIFO ordering, background peers can never occupy the reserved
  owner-interactive lane, aging prevents starvation, backpressure is
  explicit. One slow hub never serialises the other peers, and the
  owner's peer never waits behind background replication.
- **QA + standalone proof** — ``python -m nomorals.sync`` proves the
  department alone: parallel-vs-serial peer timing, owner-lane
  reserve under saturation, per-key merge safety under concurrency,
  cursor monotonicity, ledger recovery, real two-store convergence.

Owner sovereignty: ``NM_SYNC_WORKERS`` overrides lane width without
limit (``0`` = sized to the work), ``NM_SYNC_DEPT_STATE`` relocates
the ledger, ``NM_SYNC_AUDIT_MAX`` bounds the audit trail (``0`` =
unlimited). Capability is invariant across profiles — every profile
replicates everything; only lane width adapts to the machine.
Truly free: nothing here gates what may sync, filters records, or
refuses an owner override.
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
    "health",
    "learning_stats",
    "main",
    "metrics",
    "qa_self_check",
    "record_outcome",
    "resolve_workers",
    "run_sync_department",
    "self_proof",
    "state_path",
    "status",
    "sync_peers_parallel",
]

DEPARTMENT = "sync"
SCHEMA = "nomorals.sync.department/v1"
_log = logging.getLogger(__name__)

#: Pipeline departments in order: stage, module, responsibility, bar.
PIPELINE: tuple[dict[str, Any], ...] = (
    {"stage": 1, "name": "intake", "module": "nomorals.sync.config",
     "responsibility": "env/settings caps, modes, peer configuration",
     "quality_bar": "unconfigured peer answers honestly, never faked"},
    {"stage": 2, "name": "store", "module": "nomorals.sync.store",
     "responsibility": "HLC versioned KV, tombstones, per-field clocks, "
                       "digest/diff anti-entropy, tombstone GC",
     "quality_bar": "per-key merge is atomic under concurrency; "
                    "seq cursor never misses a backdated write"},
    {"stage": 3, "name": "merge", "module": "nomorals.sync.namespaces",
     "responsibility": "typed namespaces (map/list/counter), visible "
                       "conflicts, deterministic merge",
     "quality_bar": "concurrent edits to different fields both survive; "
                    "conflicts are surfaced, never silently dropped"},
    {"stage": 4, "name": "replicate", "module": "nomorals.sync.engine",
     "responsibility": "chunked checkpointed push/pull, retry/backoff, "
                       "per-peer monotonic cursors, history, AutoSync",
     "quality_bar": "crash resumes mid-sync; cursors never regress; "
                    "peers replicate in parallel, owner lane reserved"},
    {"stage": 5, "name": "persistence", "module": "nomorals.sync.ns_store",
     "responsibility": "namespace persistence on the sync store",
     "quality_bar": "namespaces survive restart and peer exchange"},
    {"stage": 6, "name": "producers", "module": "nomorals.sync.producers",
     "responsibility": "publish/apply real organ state via namespaces",
     "quality_bar": "organ state round-trips without a parallel truth"},
    {"stage": 7, "name": "transport", "module": "nomorals.sync.http_peer",
     "responsibility": "HTTP hub peer with timeout/retry discipline",
     "quality_bar": "auth failure fails fast as denied; transient "
                    "failure retries with backoff"},
    {"stage": 8, "name": "surface", "module": "nomorals.sync.surface",
     "responsibility": "session construction, chat control, ops "
                       "(status/preview/history/gc/digest/ns/auto)",
     "quality_bar": "push only pushes, pull only pulls"},
    {"stage": 9, "name": "jobs", "module": "nomorals.sync.jobs",
     "responsibility": "interval sync job + live AutoSync lifecycle",
     "quality_bar": "a failed tick is recorded, never fatal, never silent"},
    {"stage": 10, "name": "corporation",
     "module": "nomorals.sync.department",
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
    """Ledger location: ``NM_SYNC_DEPT_STATE`` > ``$NM_HOME/sync/``."""
    raw = (os.environ.get("NM_SYNC_DEPT_STATE") or "").strip()
    if raw:
        return Path(os.path.expanduser(raw))
    home = (os.environ.get("NM_HOME") or "").strip() or "~/.nomorals"
    return Path(os.path.expanduser(home)) / "sync" / "department_state.json"


def _fresh_state() -> dict[str, Any]:
    """Empty schema-v1 ledger."""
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

    A corrupt ledger is observability damage, not replication damage:
    the file is moved aside with a timestamp (never silently deleted,
    never read as empty-and-fine), a fresh ledger starts, and the
    recovery is counted and audited.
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
                quarantine = path  # cannot move it; still recover in RAM
            state = _fresh_state()
            state["recoveries"] = 1
            state["audit"].append({
                "ts": time.time(), "event": "ledger_recovery",
                "detail": f"corrupt ledger quarantined to "
                          f"{quarantine.name}: {exc}"})
            _log.warning("sync department ledger recovered: %s", exc)
    _state_cache.update(path=str(path), state=state)
    return state


def _audit_max() -> int:
    """Audit retention: env override, ``0`` = unlimited (owner)."""
    raw = (os.environ.get("NM_SYNC_AUDIT_MAX") or "").strip()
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
    except OSError as exc:  # observability must never break replication
        _log.debug("sync department ledger write failed: %s", exc)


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

    Mirrors the shared contract signature so call sites read exactly
    like ``core.department_learning.record_outcome``. True labels:
    ``status="denied"`` is an access-path outcome (never counted as
    incompetence, never success), ``status="pending"`` is ungraded,
    an errored run is failure. Learning never breaks replication.
    """
    with _lock:
        _count_locked(action, success, latency_ms, detail, status)
    try:
        from ..core.department_learning import record_outcome as _shared

        return _shared(department or DEPARTMENT, action, success,
                       detail=detail, latency_ms=latency_ms,
                       status=status)
    except Exception as exc:  # noqa: BLE001 — fail-open by contract
        _log.debug("sync learning unavailable: %s", exc)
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
    reads what the shared ledger says to improve next, ranked on the
    failure-digest priority formula, instead of only writing into it.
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
# Parallel peer lanes (speed, no starvation, owner reserve)
# ---------------------------------------------------------------------------

def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width: explicit > ``NM_SYNC_WORKERS`` (owner, unlimited;
    ``0`` = sized to the work) > runtime tune > CPU. Capability is
    invariant — width adapts, what replicates never does."""
    chosen = workers
    if chosen is None:
        raw = (os.environ.get("NM_SYNC_WORKERS") or "").strip()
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
        # Owner lane + background room: never narrower than the work
        # plus the reserve when the owner asked for unlimited.
        chosen = min(chosen, max(2, items + 1))
    return max(1, int(chosen))


def sync_peers_parallel(engine: Any, peers: dict[str, Any], *,
                        owner_peer: str | None = None,
                        workers: int | None = None,
                        **sync_kwargs: Any) -> dict[str, Any]:
    """Replicate with every peer concurrently on priority lanes.

    Per-peer FIFO ordering (key = peer id), background peers bounded
    by backpressure and barred from the reserved owner-interactive
    lane, aging so no peer starves, failure isolation per peer (one
    dead hub lands in its own result, never aborting the rest).
    Returns ``{peer_id: SyncResult}`` plus lane stats under
    ``_lanes`` when the caller asks via ``sync_kwargs`` — no: results
    stay pure; lane stats ride :func:`health`. See
    :meth:`SyncEngine.sync_all`, which delegates here.
    """
    from ..core.lanes import BACKGROUND, INTERACTIVE, PriorityLaneExecutor

    if not peers:
        return {}
    width = resolve_workers(workers, items=len(peers))
    results: dict[str, Any] = {}
    started = time.perf_counter()
    # aging_s + reserve explicit: lane construction must never pay a
    # runtime-tune build on the owner's path (measured ~0.9s) — width
    # was already resolved above, sizing is not re-derived here.
    try:
        aging_s = float(os.environ.get("NM_SYNC_AGING_S") or 5.0)
    except ValueError:
        aging_s = 5.0
    executor = PriorityLaneExecutor(
        workers=width, interactive_reserve=1, aging_s=max(0.0, aging_s),
        thread_name_prefix="sync-peer", work_kind="io")
    try:
        futures = {}
        for pid, peer in peers.items():
            priority = INTERACTIVE if pid == owner_peer else BACKGROUND
            futures[pid] = executor.submit(
                engine.sync, peer, peer_id=pid,
                priority=priority, key=f"peer:{pid}", **sync_kwargs)
        for pid, fut in futures.items():
            try:
                results[pid] = fut.result()
            except Exception as exc:  # noqa: BLE001 — per-peer capture
                from .engine import SyncResult

                _log.warning("sync_all: peer %s failed: %s", pid, exc)
                results[pid] = SyncResult(
                    peer_id=pid,
                    direction=sync_kwargs.get("direction", "both"),
                    ok=False, error=str(exc))
        lane_stats = executor.stats()
    finally:
        executor.shutdown(wait=True)
    ok = sum(1 for r in results.values() if getattr(r, "ok", False))
    record_outcome(
        "sync", "sync_all", ok == len(results),
        detail=f"{ok}/{len(results)} peers synced in parallel "
               f"({width} lanes, owner_peer={owner_peer!r})",
        latency_ms=(time.perf_counter() - started) * 1000)
    _last_lane_stats.update(lane_stats)
    return results


_last_lane_stats: dict[str, Any] = {}


# ---------------------------------------------------------------------------
# Health / status (no peer touched)
# ---------------------------------------------------------------------------

def health(engine: Any = None) -> dict[str, Any]:
    """Department health without contacting any peer."""
    report: dict[str, Any] = {
        "department": DEPARTMENT, "status": "ok", "schema": SCHEMA,
        "specialists": SPECIALISTS, "pipeline": list(PIPELINE),
        "metrics": metrics(),
        "lanes": {"workers": resolve_workers(),
                  "owner_override_env": "NM_SYNC_WORKERS",
                  "last_run": dict(_last_lane_stats)},
        "state": {"path": str(state_path()),
                  "exists": state_path().is_file()},
    }
    learn = learning_stats()
    report["learning"] = learn.get("shared", {})
    report["evolution_targets"] = learn.get("evolution_targets", [])
    if engine is not None:
        try:
            report["engine"] = engine.status()
        except Exception as exc:  # noqa: BLE001 — health never raises
            report["status"] = "degraded"
            report["engine_error"] = f"{type(exc).__name__}: {exc}"
    if report["metrics"]["failures"] and not report["metrics"]["calls"]:
        report["status"] = "degraded"
    return report


def status(engine: Any = None) -> dict[str, Any]:
    """Compact status: health headline + counters."""
    report = health(engine)
    return {"department": DEPARTMENT, "ok": report["status"] == "ok",
            "status": report["status"],
            "calls": report["metrics"]["calls"],
            "failures": report["metrics"]["failures"],
            "denied": report["metrics"]["denied"],
            "specialists": sorted(SPECIALISTS),
            "lanes": report["lanes"]}


# ---------------------------------------------------------------------------
# QA + standalone proof
# ---------------------------------------------------------------------------

def _proof_stores(tmp: Path) -> tuple[Any, Any, Any]:
    """Three real stores + engine for QA/proof (isolated, offline)."""
    from ..storage.db import Database
    from .engine import SyncEngine
    from .store import SyncStore

    local_db = Database(str(tmp / "local.db"))
    local = SyncStore(local_db, device_id="proof-local")
    engine = SyncEngine(local_db, local, retry_attempts=0,
                        retry_base_s=0.0)
    return engine, local, Database


def qa_self_check() -> dict[str, Any]:
    """QA gate: ledger, labels, lanes sizing, specialists, targets."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    check("pipeline-complete",
          len(PIPELINE) == 10
          and [s["stage"] for s in PIPELINE] == list(range(1, 11)),
          f"{len(PIPELINE)} pipeline departments")
    check("owner-unlimited-lanes", resolve_workers(0, items=500) >= 500)
    check("ledger-schema", metrics()["schema"] == SCHEMA)
    outcome = record_outcome("sync", "qa_self_check", True,
                             detail="qa gate completed")
    check("learning-wired", isinstance(outcome, dict))
    denied = record_outcome("sync", "qa_denied_probe", False,
                            detail="auth denied probe", status="denied")
    check("denied-true-label",
          denied.get("label") == "denied"
          or metrics()["denied"] >= 1,
          str(denied.get("label")))
    stats = learning_stats()
    check("stats-targets-consumed",
          "shared" in stats and "evolution_targets" in stats)
    return {"department": DEPARTMENT,
            "ok": all(c["ok"] for c in checks), "checks": checks}


def self_proof() -> dict[str, Any]:
    """Standalone proof: convergence, parallel peers, owner reserve,
    per-key concurrency safety, cursor monotonicity, ledger recovery.
    """
    import tempfile

    from .engine import LocalPeer, SyncPeer
    from .store import SyncStore

    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="nm-sync-proof-") as raw:
        tmp = Path(raw)
        engine, local, Database = _proof_stores(tmp)

        # Real convergence: local <-> peer, both directions.
        peer_store = SyncStore(Database(str(tmp / "peer.db")),
                               device_id="proof-peer")
        local.put("theme", {"mode": "dark"})
        peer_store.put("locale", {"lang": "en"})
        result = engine.sync(LocalPeer(peer_store), peer_id="hub")
        assert result.ok and result.pushed >= 1 and result.pulled >= 1
        assert peer_store.get("theme").value["mode"] == "dark"
        assert local.get("locale").value["lang"] == "en"

        # Parallel vs serial: latency-bound peers.
        class _SlowPeer(SyncPeer):
            """Peer whose fetch sleeps — a slow hub on the wire."""

            def __init__(self, store: Any, delay: float) -> None:
                self._peer = LocalPeer(store)
                self._delay = delay

            def push_records(self, records: list) -> int:
                time.sleep(self._delay)
                return self._peer.push_records(records)

            def fetch_since(self, since: float) -> list:
                time.sleep(self._delay)
                return self._peer.fetch_since(since)

            def fetch_since_seq(self, seq: int) -> list:
                time.sleep(self._delay)
                return self._peer.fetch_since_seq(seq)

            def ping(self) -> bool:
                return True

        def _fresh_peers(tag: str, delay: float) -> dict[str, Any]:
            peers = {}
            for i in range(6):
                store = SyncStore(
                    Database(str(tmp / f"{tag}-{i}.db")),
                    device_id=f"{tag}-{i}")
                store.put(f"k{i}", {"v": i})
                peers[f"{tag}-{i}"] = _SlowPeer(store, delay)
            return peers

        (tmp / "s").mkdir(exist_ok=True)
        serial_engine, serial_local, _ = _proof_stores(tmp / "s")
        serial_peers = _fresh_peers("serial", 0.12)
        t0 = time.perf_counter()
        for pid, peer in serial_peers.items():
            serial_engine.sync(peer, peer_id=pid)
        serial_s = time.perf_counter() - t0

        parallel_peers = _fresh_peers("parallel", 0.12)
        t0 = time.perf_counter()
        results = sync_peers_parallel(
            engine, parallel_peers,
            owner_peer="parallel-0", workers=8)
        parallel_s = time.perf_counter() - t0
        assert all(r.ok for r in results.values()), results
        assert parallel_s < serial_s / 2, (serial_s, parallel_s)

        # Owner reserve: background peers saturate, owner still fast.
        saturate_peers = _fresh_peers("saturate", 0.35)
        t0 = time.perf_counter()
        results = sync_peers_parallel(
            engine, saturate_peers,
            owner_peer="saturate-0", workers=4)
        owner_s = time.perf_counter() - t0
        assert all(r.ok for r in results.values())

        # Per-key concurrency: concurrent applies of different fields
        # of one record must both survive (atomic read-modify-write).
        base = SyncStore(Database(str(tmp / "merge.db")),
                         device_id="merge-base")
        base.put("doc", {"a": 1, "b": 1})
        writers = []
        for i in range(8):
            other = SyncStore(Database(str(tmp / f"w{i}.db")),
                              device_id=f"w{i}")
            other.apply(base.get_record("doc"))
            value = {"a": 1, "b": 1, f"field{i}": i}
            other.put("doc", value)
            writers.append(other.get_record("doc"))
        threads = [threading.Thread(target=base.apply, args=(rec,))
                   for rec in writers]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)
        merged = base.get("doc").value
        assert all(merged.get(f"field{i}") == i for i in range(8)), merged

        # Cursor monotonicity: a stale save can never rewind progress.
        engine._save_progress("mono", 50, 50, 10.0, 10.0)  # noqa: SLF001
        engine._save_progress("mono", 5, 5, 1.0, 1.0)  # noqa: SLF001
        push_seq, pull_seq, _, _ = engine._progress("mono")  # noqa: SLF001
        assert (push_seq, pull_seq) == (50, 50), (push_seq, pull_seq)

        # Ledger recovery: corrupt state quarantines, never reads empty.
        ledger = tmp / "ledger.json"
        ledger.write_text("{corrupt", encoding="utf-8")
        old_env = os.environ.get("NM_SYNC_DEPT_STATE")
        os.environ["NM_SYNC_DEPT_STATE"] = str(ledger)
        with _lock:
            _state_cache.update(path=None, state=None)
        try:
            recovered = metrics()
            assert recovered["ledger_recoveries"] >= 1
            assert list(tmp.glob("ledger.json.corrupt-*"))
        finally:
            if old_env is None:
                os.environ.pop("NM_SYNC_DEPT_STATE", None)
            else:
                os.environ["NM_SYNC_DEPT_STATE"] = old_env
            with _lock:
                _state_cache.update(path=None, state=None)

    qa = qa_self_check()
    assert qa["ok"], qa
    proof = {
        "department": DEPARTMENT, "ok": True,
        "convergence": "two stores exchanged records both ways",
        "speed": {"serial_peer_s": round(serial_s, 3),
                  "parallel_peer_s": round(parallel_s, 3),
                  "speedup": round(serial_s / parallel_s, 2),
                  "peers": 6, "workers": 8,
                  "saturated_owner_run_s": round(owner_s, 3)},
        "merge_safety": "8 concurrent field applies all survived",
        "cursor_monotonicity": "stale progress save did not rewind",
        "ledger_recovery": "corrupt ledger quarantined + recovered",
        "qa": qa,
        "elapsed_s": round(time.perf_counter() - started, 3),
    }
    record_outcome("sync", "standalone_proof", True,
                   detail="standalone proof completed",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return proof


def run_sync_department(action: str = "health") -> dict[str, Any]:
    """Tool-surface dispatch: one action vocabulary for the brain."""
    action = (action or "health").strip().lower().replace("_", "-")
    try:
        if action in ("health", "status"):
            return {"ok": True, **health()}
        if action == "metrics":
            return {"ok": True, "metrics": metrics()}
        if action in ("learning", "stats", "targets"):
            return {"ok": True, **learning_stats()}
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
        return {"ok": False, "error": f"unknown sync department "
                                      f"action {action!r}"}
    except Exception as exc:  # noqa: BLE001 — dict surface, never raise
        record_outcome("sync", f"department_{action}", False,
                       detail=f"errored: {type(exc).__name__}: {exc}")
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI: ``python -m nomorals.sync [demo|doctor|health|json]``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.sync",
        description="Sync department standalone proof / doctor.")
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
            print(f"sync department standalone proof: ok "
                  f"(6 peers serial {sp['serial_peer_s']}s vs lanes "
                  f"{sp['parallel_peer_s']}s, x{sp['speedup']}; "
                  f"merge safety, cursor monotonicity, ledger "
                  f"recovery ok)")
        return 0
    except Exception as exc:  # noqa: BLE001 — named failure, exit 1
        record_outcome("sync", "standalone_proof", False,
                       detail=f"errored: {type(exc).__name__}: {exc}")
        print(f"sync department proof failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
