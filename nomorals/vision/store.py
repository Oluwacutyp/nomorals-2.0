"""Vision department state: the durable store behind the eyes.

A corporation keeps records. This module is the vision department's
records office — one SQLite database (schema-versioned, migrated in
place, WAL) under ``$NM_HOME/vision/vision.db`` holding:

- **outcome ledger** — every vision action's success AND failure, with
  latency and backend, so the department learns from every run
  (failure learning, not just success bookkeeping);
- **analysis cache** — native analysis reports keyed by image sha256,
  so re-seeing the same image is a cache hit, not recompute (speed
  from architecture, never from cutting analysis depth);
- **backend stats** — per-backend success/failure/latency totals the
  learning layer uses to adapt strategy-chain ordering. Ordering
  adapts; capability never does — a backend is reordered, never
  removed, on any profile.

Posture:

- **Fail-open, always.** Vision must never break because its records
  office had a bad day: an unwritable or corrupt database degrades to
  an in-memory store (corrupt file quarantined, never silently
  deleted), and every public call returns a result instead of raising
  into the caller's path. Recovery is automatic and reported in
  :meth:`VisionStore.health`.
- **Owner sovereignty.** ``NM_VISION_STORE`` pins the path, ``off``
  keeps everything in memory, ``memory`` likewise; retention
  ``NM_VISION_OUTCOME_RETENTION`` (0 = unlimited, the owner's call).
  No artificial limit is imposed by default beyond a generous
  retention that keeps the ledger queryable for years.
- **Thread-safe.** One lock, short-lived connections, busy timeout —
  parallel lanes record outcomes concurrently without contention
  turning into a serial queue.
- **Profile-aware, capability-invariant.** The same schema, cache and
  ledger exist on Termux and workstation alike; only scheduling
  widths elsewhere adapt to the machine.

Standalone: ``python -m nomorals.vision.store`` prints store health
and metrics as JSON.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = [
    "SCHEMA_VERSION",
    "VisionStore",
    "default_store_path",
    "get_store",
    "reset_store_for_tests",
    "main",
]

#: Current schema version; migrations run forward in place.
SCHEMA_VERSION = 1

#: Generous default ledger retention (rows). 0 = unlimited (owner).
_DEFAULT_RETENTION = 200_000

_MIGRATIONS: dict[int, tuple[str, ...]] = {
    1: (
        """CREATE TABLE IF NOT EXISTS meta (
               key TEXT PRIMARY KEY, value TEXT NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS outcomes (
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               ts REAL NOT NULL, action TEXT NOT NULL,
               success INTEGER NOT NULL, latency_ms REAL,
               backend TEXT NOT NULL DEFAULT '',
               detail TEXT NOT NULL DEFAULT '')""",
        """CREATE INDEX IF NOT EXISTS idx_outcomes_action_ts
               ON outcomes(action, ts)""",
        """CREATE INDEX IF NOT EXISTS idx_outcomes_success_ts
               ON outcomes(success, ts)""",
        """CREATE TABLE IF NOT EXISTS analysis_cache (
               sha256 TEXT PRIMARY KEY, created_ts REAL NOT NULL,
               report_json TEXT NOT NULL,
               hits INTEGER NOT NULL DEFAULT 0)""",
        """CREATE TABLE IF NOT EXISTS backend_stats (
               backend TEXT PRIMARY KEY,
               successes INTEGER NOT NULL DEFAULT 0,
               failures INTEGER NOT NULL DEFAULT 0,
               latency_total_ms REAL NOT NULL DEFAULT 0,
               last_ts REAL NOT NULL DEFAULT 0,
               last_error TEXT NOT NULL DEFAULT '')""",
    ),
}


def default_store_path() -> Path | None:
    """Resolve the store path: env pin → ``$NM_HOME/vision/vision.db``.

    ``NM_VISION_STORE=off|memory|none`` returns None (in-memory only,
    owner override). Any other value is taken as an explicit path.
    """
    pin = (os.environ.get("NM_VISION_STORE") or "").strip()
    if pin:
        if pin.lower() in ("off", "memory", "none", ":memory:"):
            return None
        return Path(pin).expanduser()
    try:
        from ..core.paths import nm_home

        home = nm_home()
    except Exception:  # noqa: BLE001 - paths helper is best-effort
        home = Path(os.environ.get("NM_HOME") or "~/.nomorals").expanduser()
    return home / "vision" / "vision.db"


def _retention() -> int:
    """Outcome-ledger retention rows (owner override; 0 = unlimited)."""
    raw = (os.environ.get("NM_VISION_OUTCOME_RETENTION") or "").strip()
    if raw:
        try:
            return max(0, int(raw))
        except ValueError:
            pass
    return _DEFAULT_RETENTION


class VisionStore:
    """Durable vision state with automatic recovery and metrics.

    ``path=None`` means in-memory (still fully functional — ledger,
    cache, stats — just not durable). Construction never raises: a
    corrupt or unwritable database is quarantined/replaced and the
    recovery is recorded for :meth:`health`.
    """

    def __init__(self, path: Path | str | None = ...) -> None:  # type: ignore[assignment]
        """Open (or create/migrate/recover) the store at ``path``.

        The sentinel default resolves :func:`default_store_path`;
        pass ``None`` explicitly for in-memory.
        """
        if path is ...:  # type: ignore[comparison-overlap]
            path = default_store_path()
        self.path: Path | None = Path(path) if path else None
        self._lock = threading.RLock()
        self._memory = self.path is None
        self._conn: sqlite3.Connection | None = None
        self._recovery: list[str] = []
        self._opened_at = time.time()
        self._open()

    # -- lifecycle / recovery -------------------------------------------

    def _connect(self, target: str) -> sqlite3.Connection:
        """Open a connection with department pragmas applied."""
        conn = sqlite3.connect(target, timeout=10.0,
                               check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=10000")
        return conn

    def _open(self) -> None:
        """Connect, migrate, and recover from corruption if needed."""
        with self._lock:
            if self._memory:
                self._conn = self._connect(":memory:")
                self._migrate()
                return
            assert self.path is not None
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self._conn = self._connect(str(self.path))
                # Integrity probe: a corrupt file connects fine and
                # only fails on read — probe before trusting it.
                row = self._conn.execute(
                    "PRAGMA quick_check").fetchone()
                if not row or str(row[0]).lower() != "ok":
                    raise sqlite3.DatabaseError(
                        f"quick_check: {row[0] if row else 'no row'}")
                self._migrate()
            except (sqlite3.Error, OSError) as exc:
                self._recover(exc)

    def _recover(self, exc: Exception) -> None:
        """Quarantine a corrupt store and restart clean (never raise)."""
        _log.warning("vision store recovery: %s", exc)
        self._recovery.append(f"{type(exc).__name__}: {exc}")
        try:
            if self._conn is not None:
                self._conn.close()
        except Exception:  # noqa: BLE001
            pass
        self._conn = None
        if self.path is not None and self.path.is_file():
            quarantine = self.path.with_name(
                f"{self.path.name}.corrupt-{int(time.time())}")
            try:
                self.path.replace(quarantine)
                self._recovery.append(f"quarantined to {quarantine.name}")
                for suffix in ("-wal", "-shm"):
                    side = Path(str(self.path) + suffix)
                    if side.is_file():
                        side.replace(Path(str(quarantine) + suffix))
            except OSError as move_exc:
                self._recovery.append(f"quarantine failed: {move_exc}")
        try:
            assert self.path is not None
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._conn = self._connect(str(self.path))
            self._migrate()
            self._recovery.append("recreated clean store")
        except (sqlite3.Error, OSError, AssertionError) as exc2:
            _log.warning("vision store fell back to memory: %s", exc2)
            self._recovery.append(f"in-memory fallback: {exc2}")
            self._memory = True
            self._conn = self._connect(":memory:")
            self._migrate()

    def _migrate(self) -> None:
        """Apply forward migrations to :data:`SCHEMA_VERSION`."""
        assert self._conn is not None
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS meta ("
            "key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        row = self._conn.execute(
            "SELECT value FROM meta WHERE key='schema_version'"
        ).fetchone()
        current = int(row[0]) if row else 0
        for version in range(current + 1, SCHEMA_VERSION + 1):
            for statement in _MIGRATIONS.get(version, ()):
                self._conn.execute(statement)
            self._conn.execute(
                "INSERT INTO meta(key, value) VALUES('schema_version', ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (str(version),))
        self._conn.commit()

    def close(self) -> None:
        """Close the connection (idempotent; store reopens on use)."""
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                except Exception:  # noqa: BLE001
                    pass
                self._conn = None

    def _db(self) -> sqlite3.Connection:
        """Live connection, reopening after :meth:`close` if needed."""
        if self._conn is None:
            self._open()
        assert self._conn is not None
        return self._conn

    # -- outcome ledger (learning substrate) -----------------------------

    def record_outcome(self, action: str, success: bool, *,
                       detail: str = "", latency_ms: float | None = None,
                       backend: str = "") -> dict[str, Any]:
        """Append one outcome (success AND failure) to the ledger.

        Also folds the result into per-backend stats. Fail-open:
        returns ``{"recorded": False, "why": ...}`` instead of raising.
        """
        try:
            with self._lock:
                conn = self._db()
                now = time.time()
                conn.execute(
                    "INSERT INTO outcomes(ts, action, success, "
                    "latency_ms, backend, detail) VALUES(?,?,?,?,?,?)",
                    (now, str(action)[:120], 1 if success else 0,
                     latency_ms, str(backend)[:80], str(detail)[:500]))
                if backend:
                    conn.execute(
                        "INSERT INTO backend_stats(backend, successes, "
                        "failures, latency_total_ms, last_ts, last_error) "
                        "VALUES(?,?,?,?,?,?) ON CONFLICT(backend) DO UPDATE "
                        "SET successes=successes+excluded.successes, "
                        "failures=failures+excluded.failures, "
                        "latency_total_ms=latency_total_ms"
                        "+excluded.latency_total_ms, "
                        "last_ts=excluded.last_ts, "
                        "last_error=CASE WHEN excluded.last_error != '' "
                        "THEN excluded.last_error ELSE last_error END",
                        (str(backend)[:80], 1 if success else 0,
                         0 if success else 1, float(latency_ms or 0.0),
                         now, "" if success else str(detail)[:300]))
                conn.commit()
                self._prune_locked(conn)
            return {"recorded": True, "action": action,
                    "success": bool(success)}
        except Exception as exc:  # noqa: BLE001 - fail-open by contract
            _log.debug("vision store record_outcome failed: %s", exc)
            return {"recorded": False, "why": str(exc)}

    def _prune_locked(self, conn: sqlite3.Connection) -> None:
        """Trim the ledger to retention (0 = unlimited, owner call)."""
        keep = _retention()
        if keep <= 0:
            return
        count = conn.execute("SELECT COUNT(*) FROM outcomes").fetchone()[0]
        if count > keep:
            conn.execute(
                "DELETE FROM outcomes WHERE id IN (SELECT id FROM "
                "outcomes ORDER BY id ASC LIMIT ?)", (count - keep,))
            conn.commit()

    # -- analysis cache ---------------------------------------------------

    def cache_get(self, sha256: str) -> dict[str, Any] | None:
        """Cached native-analysis report for ``sha256``, else None."""
        try:
            with self._lock:
                conn = self._db()
                row = conn.execute(
                    "SELECT report_json FROM analysis_cache "
                    "WHERE sha256=?", (sha256,)).fetchone()
                if row is None:
                    return None
                conn.execute(
                    "UPDATE analysis_cache SET hits=hits+1 "
                    "WHERE sha256=?", (sha256,))
                conn.commit()
                report = json.loads(row[0])
                return report if isinstance(report, dict) else None
        except Exception as exc:  # noqa: BLE001 - cache is best-effort
            _log.debug("vision cache_get failed: %s", exc)
            return None

    def cache_put(self, sha256: str, report: dict[str, Any]) -> bool:
        """Store ``report`` under ``sha256`` atomically (upsert)."""
        try:
            payload = json.dumps(report, default=str)
            with self._lock:
                conn = self._db()
                conn.execute(
                    "INSERT INTO analysis_cache(sha256, created_ts, "
                    "report_json, hits) VALUES(?,?,?,0) "
                    "ON CONFLICT(sha256) DO UPDATE SET "
                    "created_ts=excluded.created_ts, "
                    "report_json=excluded.report_json",
                    (sha256, time.time(), payload))
                conn.commit()
            return True
        except Exception as exc:  # noqa: BLE001
            _log.debug("vision cache_put failed: %s", exc)
            return False

    # -- metrics / observability -------------------------------------------

    def metrics(self) -> dict[str, Any]:
        """Department metrics: totals, per-action, latency, cache, audit."""
        try:
            with self._lock:
                conn = self._db()
                total, ok = conn.execute(
                    "SELECT COUNT(*), COALESCE(SUM(success),0) "
                    "FROM outcomes").fetchone()
                per_action = {
                    row[0]: {"total": row[1], "success": row[2],
                             "failure": row[1] - row[2],
                             "success_rate": round(row[2] / row[1], 4)
                             if row[1] else None,
                             "avg_latency_ms": round(row[3], 2)
                             if row[3] is not None else None}
                    for row in conn.execute(
                        "SELECT action, COUNT(*), SUM(success), "
                        "AVG(latency_ms) FROM outcomes GROUP BY action")
                }
                latencies = [r[0] for r in conn.execute(
                    "SELECT latency_ms FROM outcomes "
                    "WHERE latency_ms IS NOT NULL "
                    "ORDER BY ts DESC LIMIT 2000")]
                cache_rows, cache_hits = conn.execute(
                    "SELECT COUNT(*), COALESCE(SUM(hits),0) "
                    "FROM analysis_cache").fetchone()
                backends = {
                    row[0]: {"successes": row[1], "failures": row[2],
                             "avg_latency_ms": round(
                                 row[3] / max(1, row[1] + row[2]), 2),
                             "last_error": row[4]}
                    for row in conn.execute(
                        "SELECT backend, successes, failures, "
                        "latency_total_ms, last_error FROM backend_stats")
                }
            latencies.sort()
            p95 = (latencies[min(len(latencies) - 1,
                                 int(0.95 * len(latencies)))]
                   if latencies else None)
            return {
                "outcomes_total": int(total),
                "outcomes_success": int(ok),
                "outcomes_failure": int(total) - int(ok),
                "success_rate": round(ok / total, 4) if total else None,
                "latency_p95_ms": round(p95, 2) if p95 is not None else None,
                "per_action": per_action,
                "cache": {"entries": int(cache_rows),
                          "hits": int(cache_hits)},
                "backends": backends,
                "audit": "outcome ledger (success and failure) + "
                         "backend stats + analysis cache",
            }
        except Exception as exc:  # noqa: BLE001 - metrics never crash
            return {"error": str(exc), "outcomes_total": 0}

    def failure_digest(self, limit: int = 20) -> list[dict[str, Any]]:
        """Recent failures grouped by action+detail (failure learning)."""
        try:
            with self._lock:
                rows = self._db().execute(
                    "SELECT action, detail, COUNT(*), MAX(ts) FROM "
                    "outcomes WHERE success=0 GROUP BY action, detail "
                    "ORDER BY MAX(ts) DESC LIMIT ?",
                    (max(1, int(limit)),)).fetchall()
            return [{"action": r[0], "detail": r[1], "count": r[2],
                     "last_ts": r[3]} for r in rows]
        except Exception as exc:  # noqa: BLE001
            _log.debug("vision failure_digest failed: %s", exc)
            return []

    def backend_scores(self) -> dict[str, dict[str, Any]]:
        """Learned per-backend score for strategy-chain adaptation.

        Score blends success rate (dominant) with mean latency; a
        backend with no history scores neutral so it keeps its
        declared place until evidence exists. Adaptation reorders —
        it never removes a backend from a chain.
        """
        stats = self.metrics().get("backends") or {}
        scores: dict[str, dict[str, Any]] = {}
        for backend, info in stats.items():
            total = info["successes"] + info["failures"]
            rate = info["successes"] / total if total else 0.5
            latency = info.get("avg_latency_ms") or 0.0
            scores[backend] = {
                "score": round(rate - min(0.2, latency / 50_000.0), 4),
                "success_rate": round(rate, 4), "samples": total,
                "avg_latency_ms": latency,
            }
        return scores

    def health(self) -> dict[str, Any]:
        """Store health/status: durable?, schema, recovery, size."""
        size = 0
        if self.path is not None and self.path.is_file():
            size = self.path.stat().st_size
        return {
            "status": "ok",
            "durable": not self._memory,
            "path": str(self.path) if self.path else ":memory:",
            "schema_version": SCHEMA_VERSION,
            "bytes": size,
            "retention_rows": _retention(),
            "recovery": list(self._recovery),
            "uptime_s": round(time.time() - self._opened_at, 3),
        }


_default_store: VisionStore | None = None
_default_lock = threading.Lock()


def get_store() -> VisionStore:
    """Process-wide department store (lazy singleton, fail-open)."""
    global _default_store
    with _default_lock:
        if _default_store is None:
            _default_store = VisionStore()
        return _default_store


def reset_store_for_tests(store: VisionStore | None = None) -> None:
    """Swap/reset the singleton (tests pin a temp store; owner tool)."""
    global _default_store
    with _default_lock:
        old, _default_store = _default_store, store
    if old is not None and old is not store:
        old.close()


def main(argv: list[str] | None = None) -> int:
    """Standalone entry: print store health + metrics as JSON."""
    store = get_store()
    print(json.dumps({"health": store.health(),
                      "metrics": store.metrics()},
                     indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
