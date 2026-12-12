"""Durable trigger storage.

Follows the scheduler's persistence pattern: a ``storage.db.Database``
(SQLite, WAL) with two tables — ``trigger_defs`` for definitions and
``trigger_history`` for every evaluation outcome.  Nothing here is
in-memory-only: a restart loses no definitions and no history.
"""

from __future__ import annotations

import json
import time
from typing import Any

from ..core.logging_setup import get_logger
from ..storage.db import Database
from . import config as _cfg
from .models import OUTCOME_FIRED, Trigger

_log = get_logger(__name__)

#: legacy history TTL (7d). Live knob: config.history_ttl_s()
#: (env NM_TRIGGER_HISTORY_RETENTION_DAYS; 0 = keep forever, now the
#: default — history is evidence, not trash).
HISTORY_TTL_S = 7 * 24 * 3600


class TriggerStore:
    """SQLite-backed store for trigger definitions and fire history."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self._ensure_schema()

    def _ensure_schema(self) -> None:
        with self.db.transaction():
            self.db.execute("""
                CREATE TABLE IF NOT EXISTS trigger_defs (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    source TEXT NOT NULL,
                    condition TEXT NOT NULL DEFAULT '{}',
                    action TEXT NOT NULL,
                    action_params TEXT NOT NULL DEFAULT '{}',
                    cooldown_s REAL NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL,
                    last_fired REAL,
                    last_outcome TEXT,
                    fire_count INTEGER NOT NULL DEFAULT 0,
                    conditions TEXT NOT NULL DEFAULT '[]',
                    mode TEXT NOT NULL DEFAULT 'parallel',
                    poll_s REAL NOT NULL DEFAULT 0
                )
            """)
            # migrate pre-sweep DBs
            cols = {r["name"] for r in self.db.query(
                "PRAGMA table_info(trigger_defs)")}
            for col, ddl in (
                ("conditions", "TEXT NOT NULL DEFAULT '[]'"),
                ("mode", "TEXT NOT NULL DEFAULT 'parallel'"),
                ("poll_s", "REAL NOT NULL DEFAULT 0"),
            ):
                if col not in cols:
                    self.db.execute(
                        f"ALTER TABLE trigger_defs ADD COLUMN {col} {ddl}")
            self.db.execute("""
                CREATE TABLE IF NOT EXISTS trigger_history (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    trigger_id TEXT NOT NULL,
                    at REAL NOT NULL,
                    outcome TEXT NOT NULL,
                    detail TEXT NOT NULL DEFAULT '{}',
                    error TEXT
                )
            """)
            self.db.execute("""
                CREATE INDEX IF NOT EXISTS idx_trigger_history_id
                ON trigger_history(trigger_id, seq)
            """)
            # webhook replay dedup (Stripe idempotency-key pattern):
            # (trigger_id, event_id) seen inside the TTL is a replay.
            self.db.execute("""
                CREATE TABLE IF NOT EXISTS trigger_webhook_events (
                    trigger_id TEXT NOT NULL,
                    event_id TEXT NOT NULL,
                    seen_at REAL NOT NULL,
                    PRIMARY KEY (trigger_id, event_id)
                )
            """)
            # digest buffer: notify/message actions with digest:true queue
            # rendered texts here until flush_digests() combines them.
            self.db.execute("""
                CREATE TABLE IF NOT EXISTS trigger_digests (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    trigger_id TEXT NOT NULL,
                    queued_at REAL NOT NULL,
                    title TEXT NOT NULL DEFAULT '',
                    text TEXT NOT NULL
                )
            """)
            self.db.execute("""
                CREATE INDEX IF NOT EXISTS idx_trigger_digests_id
                ON trigger_digests(trigger_id, seq)
            """)

    # ── definitions ──────────────────────────────────────────────────────

    def save(self, trigger: Trigger) -> None:
        with self.db.transaction():
            self.db.execute(
                """INSERT INTO trigger_defs
                   (id, name, enabled, source, condition, action, action_params,
                    cooldown_s, created_at, last_fired, last_outcome, fire_count,
                    conditions, mode, poll_s)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET
                     name=excluded.name, enabled=excluded.enabled,
                     source=excluded.source, condition=excluded.condition,
                     action=excluded.action, action_params=excluded.action_params,
                     cooldown_s=excluded.cooldown_s,
                     last_fired=excluded.last_fired,
                     last_outcome=excluded.last_outcome,
                     fire_count=excluded.fire_count,
                     conditions=excluded.conditions,
                     mode=excluded.mode,
                     poll_s=excluded.poll_s""",
                (trigger.id, trigger.name, int(trigger.enabled),
                 trigger.source, json.dumps(trigger.condition),
                 trigger.action, json.dumps(trigger.action_params),
                 trigger.cooldown_s, trigger.created_at, trigger.last_fired,
                 trigger.last_outcome, trigger.fire_count,
                 json.dumps(trigger.conditions or []), trigger.mode or
                 "parallel", trigger.poll_s or 0.0),
            )

    def _row_to_trigger(self, row: dict[str, Any]) -> Trigger:
        try:
            conditions = json.loads(row.get("conditions") or "[]")
        except (ValueError, TypeError):  # noqa: BLE001 - corrupt row → empty
            conditions = []
        return Trigger(
            id=row["id"],
            name=row["name"],
            enabled=bool(row["enabled"]),
            source=row["source"],
            condition=json.loads(row["condition"] or "{}"),
            action=row["action"],
            action_params=json.loads(row["action_params"] or "{}"),
            cooldown_s=float(row["cooldown_s"] or 0.0),
            conditions=[c for c in conditions if isinstance(c, dict)],
            mode=str(row.get("mode") or "parallel"),
            poll_s=float(row.get("poll_s") or 0.0),
            created_at=float(row["created_at"]),
            last_fired=row["last_fired"],
            last_outcome=row["last_outcome"],
            fire_count=int(row["fire_count"] or 0),
        )

    def get(self, trigger_id: str) -> Trigger | None:
        row = self.db.query_one(
            "SELECT * FROM trigger_defs WHERE id = ?", (trigger_id,))
        return self._row_to_trigger(row) if row else None

    def list(self, *, enabled_only: bool = False,
             source: str | None = None) -> list[Trigger]:
        sql = "SELECT * FROM trigger_defs"
        clauses, params = [], []
        if enabled_only:
            clauses.append("enabled = 1")
        if source:
            clauses.append("source = ?")
            params.append(source)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY created_at ASC"
        return [self._row_to_trigger(r)
                for r in self.db.query(sql, params)]

    def delete(self, trigger_id: str) -> bool:
        with self.db.transaction():
            cur = self.db.execute(
                "DELETE FROM trigger_defs WHERE id = ?", (trigger_id,))
            self.db.execute(
                "DELETE FROM trigger_history WHERE trigger_id = ?",
                (trigger_id,))
        return (cur.rowcount or 0) > 0

    def set_enabled(self, trigger_id: str, enabled: bool) -> bool:
        with self.db.transaction():
            cur = self.db.execute(
                "UPDATE trigger_defs SET enabled = ? WHERE id = ?",
                (int(enabled), trigger_id))
        return (cur.rowcount or 0) > 0

    # ── history ──────────────────────────────────────────────────────────

    def record(self, trigger_id: str, outcome: str,
               detail: dict[str, Any] | None = None,
               error: str | None = None,
               *, fired: bool = False) -> None:
        """Record one evaluation outcome.  ``fired=True`` also bumps the
        definition's ``fire_count``/``last_fired``/``last_outcome``."""
        now = time.time()
        with self.db.transaction():
            self.db.execute(
                """INSERT INTO trigger_history
                   (trigger_id, at, outcome, detail, error)
                   VALUES (?, ?, ?, ?, ?)""",
                (trigger_id, now, outcome, json.dumps(detail or {}), error),
            )
            if fired:
                self.db.execute(
                    """UPDATE trigger_defs
                       SET fire_count = fire_count + 1, last_fired = ?,
                           last_outcome = ?
                       WHERE id = ?""",
                    (now, outcome, trigger_id),
                )
            else:
                self.db.execute(
                    "UPDATE trigger_defs SET last_outcome = ? WHERE id = ?",
                    (outcome, trigger_id),
                )

    def history(self, trigger_id: str | None = None,
                *, limit: int = 100) -> list[dict[str, Any]]:
        sql = ("SELECT seq, trigger_id, at, outcome, detail, error "
               "FROM trigger_history")
        params: list[Any] = []
        if trigger_id:
            sql += " WHERE trigger_id = ?"
            params.append(trigger_id)
        sql += " ORDER BY seq DESC"
        if limit and limit > 0:  # limit <= 0 = everything retained
            sql += " LIMIT ?"
            params.append(int(limit))
        rows = []
        for r in self.db.query(sql, params):
            rows.append({
                "seq": r["seq"],
                "trigger_id": r["trigger_id"],
                "at": r["at"],
                "outcome": r["outcome"],
                "detail": json.loads(r["detail"] or "{}"),
                "error": r["error"],
            })
        return rows

    def purge_old(self, ttl_s: float | None = None, *,
                  wait: bool = False) -> int:
        """Delete history rows older than ``ttl_s``; returns rows removed.

        Default is fire-and-forget: the DELETE is handed to the DB
        agent and the caller carries on; returns 0 (the count is not
        known). The purge is hygiene, and the tick that calls it must
        never block 30s on the write lock for it (live 2026-12-03:
        the purge's transaction died on the holder timeout). The
        single DELETE is atomic on its own, so the async path needs
        no transaction wrapper. ``wait=True`` keeps the old
        synchronous transaction path, for callers that need the count
        (tests).
        """
        if ttl_s is None:
            ttl_s = _cfg.history_ttl_s()  # 0 = keep forever (default)
        if ttl_s == 0:
            return 0
        if not wait:
            self.db.submit(
                "DELETE FROM trigger_history WHERE at < ?",
                (time.time() - ttl_s,))
            return 0
        with self.db.transaction():
            cur = self.db.execute(
                "DELETE FROM trigger_history WHERE at < ?",
                (time.time() - ttl_s,))
        return cur.rowcount or 0

    def count(self) -> int:
        row = self.db.query_one("SELECT COUNT(*) AS n FROM trigger_defs")
        return int(row["n"]) if row else 0

    def count_outcome(self, trigger_id: str, outcome: str,
                      since_ts: float) -> int:
        """How many ``outcome`` rows since ``since_ts`` — backs the
        ``rate`` condition gate."""
        row = self.db.query_one(
            "SELECT COUNT(*) AS n FROM trigger_history "
            "WHERE trigger_id = ? AND outcome = ? AND at >= ?",
            (trigger_id, outcome, since_ts))
        return int(row["n"]) if row else 0

    def stats(self, trigger_id: str | None = None) -> dict[str, Any]:
        """Outcome counts (+ last fire) for one trigger or the whole store."""
        params: list[Any] = []
        where = ""
        if trigger_id:
            where = "WHERE trigger_id = ?"
            params.append(trigger_id)
        rows = self.db.query(
            f"SELECT outcome, COUNT(*) AS n FROM trigger_history "
            f"{where} GROUP BY outcome", params)
        out: dict[str, Any] = {r["outcome"]: int(r["n"]) for r in rows}
        row = self.db.query_one(
            "SELECT MAX(at) AS last FROM trigger_history "
            + where, params)
        out["last_event_at"] = row["last"] if row else None
        return out

    # ── webhook idempotency ──────────────────────────────────────────

    def seen_webhook_event(self, trigger_id: str, event_id: str,
                           *, ttl_s: float | None = None) -> bool:
        """True when this (trigger, event_id) was seen inside the TTL —
        i.e. the delivery is a replay. Read-only probe used by the
        chat/tool status surfaces; the atomic claim below is the
        enforcement path. ``ttl_s`` 0/None-config = dedup forever."""
        if not event_id:
            return False
        if ttl_s is None:
            ttl_s = _cfg.webhook_event_ttl_s()
        row = self.db.query_one(
            "SELECT seen_at FROM trigger_webhook_events "
            "WHERE trigger_id = ? AND event_id = ?",
            (trigger_id, event_id))
        if not row:
            return False
        return ttl_s <= 0 or (time.time() - float(row["seen_at"])) < ttl_s

    def claim_webhook_event(self, trigger_id: str, event_id: str,
                            *, ttl_s: float | None = None) -> bool:
        """Atomically claim a webhook delivery id.

        Returns ``True`` when this caller owns the delivery (first
        sight, or the previous claim aged past ``ttl_s``) and
        ``False`` when it is a replay of a delivery already claimed
        inside the TTL.  Check-and-set happens inside one write
        transaction (BEGIN IMMEDIATE), so two concurrent deliveries
        of the same event cannot both pass — the check-then-note pair
        it replaces raced and could double-fire (pass #51).
        """
        if not event_id:
            return True
        if ttl_s is None:
            ttl_s = _cfg.webhook_event_ttl_s()  # 0 = dedup forever
        now = time.time()
        with self.db.transaction():
            row = self.db.query_one(
                "SELECT seen_at FROM trigger_webhook_events "
                "WHERE trigger_id = ? AND event_id = ?",
                (trigger_id, event_id))
            if row and (ttl_s <= 0
                        or (now - float(row["seen_at"])) < ttl_s):
                return False
            self.db.execute(
                "INSERT OR REPLACE INTO trigger_webhook_events "
                "(trigger_id, event_id, seen_at) VALUES (?, ?, ?)",
                (trigger_id, event_id, now))
            _retention = _cfg.webhook_event_retention_days()
            if _retention > 0:  # 0 = keep dedup rows (default)
                self.db.execute(
                    "DELETE FROM trigger_webhook_events WHERE seen_at < ?",
                    (now - _retention * 86400,))
        return True

    # ── digest buffer ────────────────────────────────────────────────

    def digest_append(self, trigger_id: str, title: str, text: str) -> int:
        """Queue one rendered alert line; returns the buffered count."""
        with self.db.transaction():
            self.db.execute(
                "INSERT INTO trigger_digests (trigger_id, queued_at, title, text)"
                " VALUES (?, ?, ?, ?)",
                (trigger_id, time.time(), title or "", text or ""))
            row = self.db.query_one(
                "SELECT COUNT(*) AS n FROM trigger_digests WHERE trigger_id = ?",
                (trigger_id,))
        return int(row["n"]) if row else 0

    def digest_pending(self, trigger_id: str) -> list[dict[str, Any]]:
        rows = self.db.query(
            "SELECT seq, queued_at, title, text FROM trigger_digests "
            "WHERE trigger_id = ? ORDER BY seq ASC", (trigger_id,))
        return [{"seq": r["seq"], "queued_at": r["queued_at"],
                 "title": r["title"], "text": r["text"]} for r in rows]

    def digest_oldest(self, trigger_id: str) -> float | None:
        row = self.db.query_one(
            "SELECT MIN(queued_at) AS oldest FROM trigger_digests "
            "WHERE trigger_id = ?", (trigger_id,))
        return float(row["oldest"]) if row and row["oldest"] else None

    def digest_take(self, trigger_id: str) -> list[dict[str, Any]]:
        """Atomically take (and clear) every buffered line for a trigger."""
        with self.db.transaction():
            items = self.digest_pending(trigger_id)
            self.db.execute(
                "DELETE FROM trigger_digests WHERE trigger_id = ?",
                (trigger_id,))
        return items

    def digest_purge(self, ttl_s: float | None = None) -> int:
        if ttl_s is None:
            _days = _cfg.digest_retention_days()
            ttl_s = _days * 86400.0 if _days > 0 else 0.0
        if ttl_s == 0:  # keep forever (default)
            return 0
        with self.db.transaction():
            cur = self.db.execute(
                "DELETE FROM trigger_digests WHERE queued_at < ?",
                (time.time() - ttl_s,))
        return cur.rowcount or 0
