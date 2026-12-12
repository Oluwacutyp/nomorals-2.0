"""Cross-organ event bus — how Devon's organs talk to each other.

Research, wisdom, the brain and the other organs cooperate through
persisted events, not direct imports. An organ emits events addressed
to another organ; the recipient drains them on its own tick. This keeps
organs decoupled (no import cycles, no layering violations) while
letting them genuinely cooperate: research findings feed wisdom,
wisdom digests feed the brain, the brain directs research.

Schema: ``organ_events(id, ts, src, dst, kind, payload_json, consumed)``.

Backend mode (``organ_bus_mode`` knob / ``NM_ORGAN_BUS_MODE``):
``sqlite`` (default, the table above), ``persisted`` (the durable
JSONL :class:`nomorals.organs_bus.PersistedBus` behind this same
emit/drain API — no longer a parallel unused bus), or ``both``
(sqlite authoritative + persisted mirror; drain merges persisted-only
events). ``configure_organ_bus(settings=...)`` binds mode/path from
config at boot; env wins over the bound value per call.
``drain`` returns unconsumed events for ``dst`` and marks them consumed
atomically, so two ticks can never double-process an event.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

__all__ = ["ensure_schema", "emit", "drain", "pending_count",
           "configure_organ_bus", "organ_bus_mode", "release"]


def ensure_schema(db: Any) -> None:
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS organ_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts REAL NOT NULL,
            src TEXT NOT NULL,
            dst TEXT NOT NULL,
            kind TEXT NOT NULL,
            payload TEXT NOT NULL DEFAULT '{}',
            consumed INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_organ_events_dst "
        "ON organ_events(dst, consumed, ts)"
    )


def _emit_sqlite(db: Any, src: str, dst: str, kind: str,
         payload: dict[str, Any] | None = None) -> int:
    """Queue one event. Returns the event id."""
    ensure_schema(db)
    cur = db.execute(
        "INSERT INTO organ_events (ts, src, dst, kind, payload, consumed)"
        " VALUES (?, ?, ?, ?, ?, 0)",
        (time.time(), src, dst, kind, json.dumps(payload or {})),
    )
    try:
        return int(cur.lastrowid or 0)
    except Exception:  # noqa: BLE001 - cursor shape varies by backend
        return 0


def _drain_sqlite(db: Any, dst: str, kinds: list[str] | None = None,
          limit: int = 50) -> list[dict[str, Any]]:
    """Take up to ``limit`` unconsumed events for ``dst``, oldest first.

    Marks them consumed in the same transaction — a crashing tick can't
    re-deliver them later.
    """
    ensure_schema(db)
    if kinds:
        placeholders = ",".join("?" for _ in kinds)
        rows = db.query(
            "SELECT id, ts, src, dst, kind, payload FROM organ_events"
            f" WHERE dst = ? AND consumed = 0 AND kind IN ({placeholders})"
            " ORDER BY ts ASC LIMIT ?",
            (dst, *kinds, limit),
        )
    else:
        rows = db.query(
            "SELECT id, ts, src, dst, kind, payload FROM organ_events"
            " WHERE dst = ? AND consumed = 0"
            " ORDER BY ts ASC LIMIT ?",
            (dst, limit),
        )
    events: list[dict[str, Any]] = []
    ids: list[int] = []
    for row in rows or []:
        try:
            payload = json.loads(row["payload"] or "{}")
        except Exception:  # noqa: BLE001 - corrupt payload shouldn't kill drain
            payload = {}
        events.append({
            "id": row["id"], "ts": row["ts"], "src": row["src"],
            "dst": row["dst"], "kind": row["kind"], "payload": payload,
        })
        ids.append(int(row["id"]))
    if ids:
        placeholders = ",".join("?" for _ in ids)
        db.execute(
            f"UPDATE organ_events SET consumed = 1 WHERE id IN ({placeholders})",
            tuple(ids),
        )
    return events


def _pending_sqlite(db: Any, dst: str) -> int:
    ensure_schema(db)
    row = db.query_one(
        "SELECT COUNT(*) AS n FROM organ_events WHERE dst = ? AND consumed = 0",
        (dst,),
    )
    return int(row["n"]) if row else 0


# ── backend selection: sqlite | persisted | both ─────────────────────
_CONFIG: dict[str, Any] = {"mode": None, "path": None}
_BUS_CACHE: dict[str, Any] = {}


def configure_organ_bus(*, mode: str | None = None,
                        path: str | Path | None = None,
                        settings: Any = None) -> dict[str, Any]:
    """Bind the bus backend from config (boot wiring). Idempotent."""
    if settings is not None:
        from .autonomy.knobs import knob_str
        mode = mode or knob_str(settings, "organ_bus_mode", "")
        path = path or knob_str(settings, "organ_bus_path", "") or None
    if mode:
        _CONFIG["mode"] = str(mode).strip().lower()
    if path:
        _CONFIG["path"] = str(path)
    return {"mode": organ_bus_mode(), "path": _CONFIG["path"]}


def organ_bus_mode() -> str:
    mode = (os.environ.get("NM_AUTONOMY_ORGAN_BUS_MODE")
            or os.environ.get("NM_ORGAN_BUS_MODE")
            or _CONFIG.get("mode") or "sqlite")
    mode = str(mode).strip().lower()
    return mode if mode in ("sqlite", "persisted", "both") else "sqlite"


def _persisted_bus(db: Any) -> Any | None:
    """The PersistedBus for this db/config, or None when no durable
    path can be derived (in-memory db + no configured path)."""
    path = (os.environ.get("NM_AUTONOMY_ORGAN_BUS_PATH")
            or os.environ.get("NM_ORGAN_BUS_PATH")
            or _CONFIG.get("path"))
    if not path:
        db_path = getattr(db, "path", None)
        if db_path is None:
            return None
        path = str(Path(db_path).parent / "organ_events.jsonl")
    bus = _BUS_CACHE.get(str(path))
    if bus is None:
        from .organs_bus import PersistedBus
        bus = PersistedBus(path)
        _BUS_CACHE[str(path)] = bus
    return bus


def emit(db: Any, src: str, dst: str, kind: str,
         payload: dict[str, Any] | None = None) -> int:
    """Queue one event on the configured backend. Returns the sqlite
    event id (0 in persisted-only mode, whose ids are uuids)."""
    mode = organ_bus_mode()
    if mode == "sqlite":
        return _emit_sqlite(db, src, dst, kind, payload)
    bus = _persisted_bus(db)
    if bus is None:  # no durable path: sqlite is the honest fallback
        return _emit_sqlite(db, src, dst, kind, payload)
    if mode == "persisted":
        bus.publish(src=src, dst=dst, kind=kind, payload=payload or {})
        return 0
    event_id = _emit_sqlite(db, src, dst, kind, payload)
    mirror = dict(payload or {})
    mirror["_sqlite_id"] = event_id
    bus.publish(src=src, dst=dst, kind=kind, payload=mirror)
    return event_id


def drain(db: Any, dst: str, kinds: list[str] | None = None,
          limit: int = 50) -> list[dict[str, Any]]:
    """Take up to ``limit`` unconsumed events for ``dst``, oldest
    first, from the configured backend(s). ``limit<=0`` = unlimited."""
    mode = organ_bus_mode()
    cap = limit if limit and limit > 0 else 10 ** 9
    if mode == "sqlite":
        return _drain_sqlite(db, dst, kinds, cap)
    bus = _persisted_bus(db)
    if bus is None:
        return _drain_sqlite(db, dst, kinds, cap)
    if mode == "persisted":
        return bus.drain(dst, limit=cap, kinds=kinds)
    events = _drain_sqlite(db, dst, kinds, cap)
    # Mirror copies carry _sqlite_id and are already represented by
    # the sqlite drain; only persisted-only events join the merge.
    extra = [e for e in bus.drain(dst, limit=cap, kinds=kinds)
             if not (isinstance(e.get("payload"), dict)
                     and e["payload"].get("_sqlite_id"))]
    return (events + extra)[:cap]


def pending_count(db: Any, dst: str) -> int:
    mode = organ_bus_mode()
    if mode == "sqlite":
        return _pending_sqlite(db, dst)
    bus = _persisted_bus(db)
    if bus is None:
        return _pending_sqlite(db, dst)
    if mode == "persisted":
        return bus.pending_count(dst)
    return _pending_sqlite(db, dst)


def release(db: Any, event: dict[str, Any]) -> bool:
    """Un-consume a drained event whose handler failed, so the next
    drain retries it. The drainer bounds retries via payload
    ``_drain_attempts`` and dead-letters past the bound instead of
    releasing forever."""
    event_id = event.get("id")
    if isinstance(event_id, int):
        ensure_schema(db)
        payload = dict(event.get("payload") or {})
        payload["_drain_attempts"] = int(
            payload.get("_drain_attempts") or 0) + 1
        cur = db.execute(
            "UPDATE organ_events SET consumed = 0, payload = ?"
            " WHERE id = ?",
            (json.dumps(payload), event_id))
        return bool(getattr(cur, "rowcount", 0))
    bus = _persisted_bus(db)
    return bool(bus is not None and bus.release(event_id))
