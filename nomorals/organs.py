"""Cross-organ event bus — how the organs talk to each other.

Research, wisdom, the brain and the other organs cooperate through
persisted events, not direct imports.  An organ emits events addressed
to another organ; the recipient drains them on its own tick.  This
keeps organs decoupled (no import cycles, no layering violations)
while letting them genuinely cooperate: research findings feed
wisdom, wisdom digests feed the brain, the brain directs research.

This flat module is a complete corporation in one file — direction
(backend selection/configuration), intake (validated emit/emit_many
batch pipeline), routing (per-destination FIFO lanes, parallel
dispatch, reserved owner lane), state (sqlite ``organ_events`` table
and/or the durable JSONL persisted bus), recovery (atomic drain
claims, bounded release/retry, dead-letter review/replay,
compaction), metrics/health/stats observability, department
learning with true labels, QA self-check, and a standalone
self-proof (``python -m nomorals.organs selftest``).

Schema: ``organ_events(id, ts, src, dst, kind, payload, consumed)``
with ``consumed`` 0=pending, 1=consumed, 2=dead-lettered.

Backend mode (``organ_bus_mode`` knob / ``NM_ORGAN_BUS_MODE``):
``sqlite`` (default), ``persisted`` (the durable JSONL
:class:`nomorals.organs_bus.PersistedBus` behind this same emit/drain
API), or ``both`` (sqlite authoritative + persisted mirror; drain and
pending merge persisted-only events without loss or double-delivery).
``configure_organ_bus(settings=...)`` binds mode/path from config at
boot; env wins over the bound value per call.

Guarantees: drain claims are atomic (one UPDATE...RETURNING), so two
ticks can never double-process an event; a crashing handler releases
its event for bounded retry, then dead-letters it for owner review
and replay — nothing is silently dropped.  Outcomes record into the
shared department-learning contract (success only on real delivery,
errored=failure, denied=access-path), fail-open: learning never
breaks the bus it learns from.  The owner is never gated: no
backpressure bound here can refuse an owner event.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Iterable, Optional, Sequence

__all__ = [
    "DEPARTMENT", "SCHEMA", "compact", "configure_organ_bus",
    "dead_letter", "dead_letter_review", "dispatch", "drain",
    "emit", "emit_many", "ensure_schema", "health",
    "learning_stats", "main", "metrics", "organ_bus_health",
    "organ_bus_mode", "organ_bus_stats", "peek", "pending_by_dst",
    "pending_count", "qa_self_check", "release",
    "replay_dead_letters", "reset_organ_bus_cache", "self_proof",
    "self_test",
    "stats",
]

DEPARTMENT = "organs"
SCHEMA = "nomorals.organs/v2"
_MODES = ("sqlite", "persisted", "both")
_DEFAULT_MAX_ATTEMPTS = 3

_LOCK = threading.Lock()
_METRICS: dict[str, Any] = {
    "emitted": 0, "emit_batches": 0, "drained": 0, "released": 0,
    "dead_lettered": 0, "replayed": 0, "dispatched": 0,
    "dispatch_failures": 0, "mirror_failures": 0,
    "validation_failures": 0, "schema_recoveries": 0,
    "last_emit_ms": None, "last_drain_ms": None,
}
_SCHEMA_READY: Any = None  # WeakKeyDictionary, built lazily


def _bump(key: str, amount: int = 1) -> None:
    """Increment one metrics counter (thread-safe, never raises)."""
    with _LOCK:
        _METRICS[key] = int(_METRICS.get(key) or 0) + amount


def metrics() -> dict[str, Any]:
    """Bus metrics counters (intake, drain, recovery, failures)."""
    with _LOCK:
        return dict(_METRICS)


# ── department learning (shared contract, true labels, fail-open) ────
def _record_outcome(action: str, success: bool, *,
                    detail: str = "",
                    latency_ms: Optional[float] = None,
                    status: Optional[str] = None) -> dict[str, Any]:
    """Record one organs outcome; learning never breaks the bus."""
    if os.environ.get("NM_ORGANS_LEARNING") == "0":
        return {"recorded": False, "error": "learning disabled by env"}
    try:
        try:
            from .core.department_learning import record_outcome
        except ImportError:  # standalone script context
            from nomorals.core.department_learning import record_outcome

        return record_outcome("organs", action, bool(success),
                              detail=detail, latency_ms=latency_ms,
                              status=status)
    except Exception as exc:  # noqa: BLE001 - fail-open by contract
        return {"recorded": False, "error": str(exc)}


def learning_stats() -> dict[str, Any]:
    """Organs outcomes + evolution targets from the shared ledger."""
    try:
        try:
            from .core.department_learning import (
                department_learning_stats,
                evolution_targets,
            )
        except ImportError:
            from nomorals.core.department_learning import (
                department_learning_stats,
                evolution_targets,
            )

        return {"department": DEPARTMENT,
                "stats": department_learning_stats(DEPARTMENT),
                "evolution_targets": evolution_targets(5)}
    except Exception as exc:  # noqa: BLE001 - honest absence
        return {"department": DEPARTMENT, "known": False,
                "error": str(exc)}


# ── schema ────────────────────────────────────────────────────────────
def ensure_schema(db: Any) -> None:
    """Create the organ_events table/indexes if absent (idempotent).

    Cached per database object: DDL on every emit/drain was pure
    lock contention on the hot path.  A vanished table (db file
    replaced under a live object) is recovered by the callers'
    schema-retry wrapper, never silently swallowed.
    """
    global _SCHEMA_READY
    if _SCHEMA_READY is None:
        import weakref

        _SCHEMA_READY = weakref.WeakKeyDictionary()
    try:
        if _SCHEMA_READY.get(db):
            return
    except Exception:  # noqa: BLE001 - unhashable fake db: always run
        pass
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
        "ON organ_events(dst, consumed, ts, id)"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_organ_events_dst_kind "
        "ON organ_events(dst, consumed, kind, ts, id)"
    )
    try:
        _SCHEMA_READY[db] = True
    except Exception:  # noqa: BLE001 - cache is best-effort
        pass


def _forget_schema(db: Any) -> None:
    """Drop the schema-ready mark for ``db`` (recovery path)."""
    if _SCHEMA_READY is not None:
        try:
            _SCHEMA_READY.pop(db, None)
        except Exception:  # noqa: BLE001
            pass


def _with_schema_retry(db: Any, operation: Callable[[], Any]) -> Any:
    """Run a sqlite operation, recovering once from a vanished table."""
    try:
        return operation()
    except Exception as exc:
        if "no such table" not in str(exc).lower():
            raise
        _bump("schema_recoveries")
        _forget_schema(db)
        ensure_schema(db)
        return operation()


def _validate(src: Any, dst: Any, kind: Any,
              payload: Any) -> dict[str, Any]:
    """Validate one event before any write (no partial emits)."""
    for label, value in (("src", src), ("dst", dst), ("kind", kind)):
        if not isinstance(value, str) or not value.strip():
            _bump("validation_failures")
            raise ValueError(f"organ event {label} must be a "
                             f"non-empty string, got {value!r}")
    if payload is None:
        payload = {}
    if not isinstance(payload, dict):
        _bump("validation_failures")
        raise TypeError("organ event payload must be a dict, got "
                        f"{type(payload).__name__}")
    try:
        json.dumps(payload)
    except (TypeError, ValueError) as exc:
        _bump("validation_failures")
        raise TypeError(f"organ event payload is not JSON-"
                        f"serialisable: {exc}") from exc
    return payload


def _row_event(row: dict[str, Any]) -> dict[str, Any]:
    """Normalise one sqlite row into the public event dict."""
    try:
        payload = json.loads(row["payload"] or "{}")
    except Exception:  # noqa: BLE001 - corrupt payload shouldn't kill drain
        payload = {"_corrupt_payload": str(row["payload"])[:200]}
    if not isinstance(payload, dict):
        payload = {"value": payload}
    return {"id": row["id"], "ts": row["ts"], "src": row["src"],
            "dst": row["dst"], "kind": row["kind"], "payload": payload}


# ── sqlite backend ────────────────────────────────────────────────────
def _emit_sqlite(db: Any, src: str, dst: str, kind: str,
                 payload: dict[str, Any]) -> int:
    """Queue one event. Returns the event id."""
    def _insert() -> int:
        ensure_schema(db)
        cur = db.execute(
            "INSERT INTO organ_events (ts, src, dst, kind, payload,"
            " consumed) VALUES (?, ?, ?, ?, ?, 0)",
            (time.time(), src, dst, kind, json.dumps(payload)),
        )
        try:
            return int(cur.lastrowid or 0)
        except Exception:  # noqa: BLE001 - cursor shape varies
            return 0

    return int(_with_schema_retry(db, _insert))


def _emit_many_sqlite(db: Any,
                      events: list[dict[str, Any]]) -> list[int]:
    """Queue a batch in one executemany (batch pipeline stage)."""
    ensure_schema(db)
    now = time.time()
    rows = [(now, e["src"], e["dst"], e["kind"],
             json.dumps(e["payload"])) for e in events]
    ids: list[int] = []
    # One multi-row INSERT...RETURNING per chunk: atomic, exact ids
    # even under concurrent writers (MAX(id) counting was not).
    for start in range(0, len(rows), 200):
        chunk = rows[start:start + 200]
        placeholders = ",".join("(?, ?, ?, ?, ?, 0)" for _ in chunk)
        params = [value for row in chunk for value in row]
        try:
            returned = db.query(
                "INSERT INTO organ_events"
                " (ts, src, dst, kind, payload, consumed) VALUES "
                + placeholders + " RETURNING id", tuple(params))
            ids.extend(int(row["id"]) for row in returned or [])
        except Exception as exc:
            if "returning" not in str(exc).lower() \
                    and "syntax" not in str(exc).lower():
                raise
            ids.extend(_emit_sqlite(db, e["src"], e["dst"],
                                    e["kind"], e["payload"])
                       for e in events[start:start + 200])
    return ids


def _drain_sqlite(db: Any, dst: str, kinds: list[str] | None = None,
                  limit: int = 50) -> list[dict[str, Any]]:
    """Atomically claim up to ``limit`` pending events for ``dst``.

    One UPDATE...RETURNING statement: two concurrent ticks can
    never claim the same event (the old SELECT-then-UPDATE could
    double-deliver under concurrency).  Oldest first, id breaks
    timestamp ties deterministically.
    """
    def _claim() -> list[dict[str, Any]]:
        ensure_schema(db)
        kind_clause = ""
        params: list[Any] = [dst]
        if kinds:
            kind_clause = (" AND kind IN ("
                           + ",".join("?" for _ in kinds) + ")")
            params.extend(kinds)
        params.append(limit)
        try:
            rows = db.query(
                "UPDATE organ_events SET consumed = 1 WHERE id IN ("
                " SELECT id FROM organ_events"
                " WHERE dst = ? AND consumed = 0" + kind_clause +
                " ORDER BY ts ASC, id ASC LIMIT ?)"
                " RETURNING id, ts, src, dst, kind, payload",
                tuple(params),
            )
        except Exception as exc:
            if "returning" not in str(exc).lower() \
                    and "syntax" not in str(exc).lower():
                raise
            rows = _drain_sqlite_legacy(db, dst, kinds, limit)
            return rows
        events = [_row_event(row) for row in rows or []]
        events.sort(key=lambda e: (e["ts"], e["id"]))
        return events

    return _with_schema_retry(db, _claim)


def _drain_sqlite_legacy(db: Any, dst: str,
                         kinds: list[str] | None,
                         limit: int) -> list[dict[str, Any]]:
    """Fallback claim for sqlite builds without RETURNING (<3.35).

    The UPDATE re-checks ``consumed = 0`` and only rows this call
    actually flipped are returned, so a racing tick's events are
    never double-delivered even here.
    """
    if kinds:
        placeholders = ",".join("?" for _ in kinds)
        rows = db.query(
            "SELECT id, ts, src, dst, kind, payload FROM organ_events"
            f" WHERE dst = ? AND consumed = 0 AND kind IN ({placeholders})"
            " ORDER BY ts ASC, id ASC LIMIT ?",
            (dst, *kinds, limit),
        )
    else:
        rows = db.query(
            "SELECT id, ts, src, dst, kind, payload FROM organ_events"
            " WHERE dst = ? AND consumed = 0"
            " ORDER BY ts ASC, id ASC LIMIT ?",
            (dst, limit),
        )
    claimed: list[dict[str, Any]] = []
    for row in rows or []:
        cur = db.execute(
            "UPDATE organ_events SET consumed = 1"
            " WHERE id = ? AND consumed = 0", (row["id"],))
        if getattr(cur, "rowcount", 0):
            claimed.append(_row_event(row))
    return claimed


def _peek_sqlite(db: Any, dst: str, kinds: list[str] | None = None,
                 limit: int = 50) -> list[dict[str, Any]]:
    """Pending events for ``dst`` without consuming them."""
    ensure_schema(db)
    if kinds:
        placeholders = ",".join("?" for _ in kinds)
        rows = db.query(
            "SELECT id, ts, src, dst, kind, payload FROM organ_events"
            f" WHERE dst = ? AND consumed = 0 AND kind IN ({placeholders})"
            " ORDER BY ts ASC, id ASC LIMIT ?",
            (dst, *kinds, limit),
        )
    else:
        rows = db.query(
            "SELECT id, ts, src, dst, kind, payload FROM organ_events"
            " WHERE dst = ? AND consumed = 0"
            " ORDER BY ts ASC, id ASC LIMIT ?",
            (dst, limit),
        )
    return [_row_event(row) for row in rows or []]


def _pending_sqlite(db: Any, dst: str) -> int:
    ensure_schema(db)
    row = db.query_one(
        "SELECT COUNT(*) AS n FROM organ_events"
        " WHERE dst = ? AND consumed = 0",
        (dst,),
    )
    return int(row["n"]) if row else 0


# ── backend selection: sqlite | persisted | both ─────────────────────
_CONFIG: dict[str, Any] = {"mode": None, "path": None}
_BUS_CACHE: dict[str, Any] = {}


def configure_organ_bus(*, mode: str | None = None,
                        path: str | Path | None = None,
                        settings: Any = None,
                        clear: bool = False) -> dict[str, Any]:
    """Bind the bus backend from config (boot wiring). Idempotent.

    An invalid mode raises instead of silently degrading to sqlite
    (a typo'd knob must be loud, not a quiet behaviour change);
    ``clear=True`` unbinds mode/path back to env/defaults.
    """
    if clear:
        with _LOCK:
            _CONFIG["mode"] = None
            _CONFIG["path"] = None
    if settings is not None:
        try:
            from .autonomy.knobs import knob_str
        except ImportError:
            from nomorals.autonomy.knobs import knob_str
        mode = mode or knob_str(settings, "organ_bus_mode", "")
        path = path or knob_str(settings, "organ_bus_path", "") or None
    if mode:
        normalised = str(mode).strip().lower()
        if normalised not in _MODES:
            raise ValueError(f"organ bus mode must be one of {_MODES}, "
                             f"got {mode!r}")
        with _LOCK:
            _CONFIG["mode"] = normalised
    if path:
        with _LOCK:
            _CONFIG["path"] = str(path)
    return {"mode": organ_bus_mode(), "path": _CONFIG["path"]}


def organ_bus_mode() -> str:
    """Effective backend mode: env wins over bound config."""
    mode = (os.environ.get("NM_AUTONOMY_ORGAN_BUS_MODE")
            or os.environ.get("NM_ORGAN_BUS_MODE")
            or _CONFIG.get("mode") or "sqlite")
    mode = str(mode).strip().lower()
    return mode if mode in _MODES else "sqlite"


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
    with _LOCK:
        bus = _BUS_CACHE.get(str(path))
        if bus is None:
            try:
                from .organs_bus import PersistedBus
            except ImportError:
                from nomorals.organs_bus import PersistedBus
            _wire_organs_bus_department()
            bus = PersistedBus(path)
            _BUS_CACHE[str(path)] = bus
        return bus


def reset_organ_bus_cache() -> dict[str, Any]:
    """Close and drop cached persisted buses (recovery / tests).

    Files stay on disk; the next emit/drain reopens by path, so a
    replaced or repaired log is picked up instead of a stale handle
    serving forever.
    """
    with _LOCK:
        buses = list(_BUS_CACHE.values())
        _BUS_CACHE.clear()
    closed = 0
    for bus in buses:
        try:
            bus.close()
            closed += 1
        except Exception:  # noqa: BLE001 - best-effort close
            pass
    return {"closed": closed}


def _wire_organs_bus_department() -> None:
    """Composition root for the organs_bus corporation.

    The bus department is a layer-0 leaf and cannot import core
    upward; this module (layer 1) injects the shared
    department-learning contract (success AND failure outcomes
    into evolution) and profile-aware lane sizing (capability
    invariant, width adapts).  Fail-open: wiring failure never
    breaks emit/drain — the department ledger still counts and
    reports ``forward_unwired`` honestly.
    """
    try:
        try:
            from .core.department_learning import (
                department_learning_stats,
                evolution_targets,
                record_outcome,
            )
            from .organs_bus import (
                register_learning_hooks,
                register_sizing_hook,
            )
        except ImportError:
            from nomorals.core.department_learning import (
                department_learning_stats,
                evolution_targets,
                record_outcome,
            )
            from nomorals.organs_bus import (
                register_learning_hooks,
                register_sizing_hook,
            )

        register_learning_hooks(
            record=record_outcome,
            stats=department_learning_stats,
            targets=evolution_targets)
        _cache: dict[str, int] = {}

        def _sizing() -> int:
            if "width" not in _cache:
                try:
                    from .core.runtune import build_tune
                except ImportError:
                    from nomorals.core.runtune import build_tune

                sizing = build_tune().sizing
                _cache["width"] = max(int(sizing.background_width),
                                      int(sizing.tool_batch_width))
            return _cache["width"]

        register_sizing_hook(_sizing)
    except Exception:  # noqa: BLE001 - fail-open wiring
        pass


def _persisted_pending(bus: Any, dst: str,
                       kinds: list[str] | None = None
                       ) -> list[dict[str, Any]] | None:
    """Pending persisted events without consuming, or None when the
    bus exposes no peek surface (caller falls back honestly)."""
    pending = getattr(bus, "_pending", None)
    load_state = getattr(bus, "_load_state", None)
    lock = getattr(bus, "_lock", None)
    if not callable(pending) or not callable(load_state):
        return None
    try:
        if lock is not None:
            with lock:
                return [dict(e) for e in
                        pending(dst, load_state(), kinds)]
        return [dict(e) for e in pending(dst, load_state(), kinds)]
    except Exception:  # noqa: BLE001 - peek is best-effort
        return None


def _is_mirror(event: dict[str, Any]) -> bool:
    """Whether a persisted event mirrors an authoritative sqlite row."""
    payload = event.get("payload")
    return isinstance(payload, dict) and bool(payload.get("_sqlite_id"))


# ── public emit / drain / peek / pending ──────────────────────────────
def emit(db: Any, src: str, dst: str, kind: str,
         payload: dict[str, Any] | None = None) -> int:
    """Queue one event on the configured backend. Returns the sqlite
    event id (0 in persisted-only mode, whose ids are uuids).

    Validated before any write; in ``both`` mode sqlite is
    authoritative and a mirror failure is counted and learned from,
    never raised over an event that did land (the caller retrying
    would duplicate it).
    """
    started = time.perf_counter()
    payload = _validate(src, dst, kind, payload)
    mode = organ_bus_mode()
    try:
        if mode == "sqlite":
            event_id = _emit_sqlite(db, src, dst, kind, payload)
        else:
            bus = _persisted_bus(db)
            if bus is None:  # no durable path: honest sqlite fallback
                event_id = _emit_sqlite(db, src, dst, kind, payload)
            elif mode == "persisted":
                bus.publish(src=src, dst=dst, kind=kind, payload=payload)
                event_id = 0
            else:
                event_id = _emit_sqlite(db, src, dst, kind, payload)
                mirror = dict(payload)
                mirror["_sqlite_id"] = event_id
                try:
                    bus.publish(src=src, dst=dst, kind=kind,
                                payload=mirror)
                except Exception as exc:  # noqa: BLE001 - counted
                    _bump("mirror_failures")
                    _record_outcome("emit_mirror", False,
                                    detail=str(exc), status="errored")
    except Exception as exc:
        _record_outcome("emit", False, detail=str(exc),
                        latency_ms=(time.perf_counter() - started)
                        * 1000.0, status="errored")
        raise
    _bump("emitted")
    with _LOCK:
        _METRICS["last_emit_ms"] = round(
            (time.perf_counter() - started) * 1000.0, 3)
    _record_outcome("emit", True, detail=f"{src}->{dst}:{kind}",
                    latency_ms=(time.perf_counter() - started) * 1000.0)
    return event_id


def emit_many(db: Any,
              events: Iterable[dict[str, Any]]) -> list[int]:
    """Queue a batch of events (one statement / one fsync).

    Every event is validated before the first write, so a poison
    entry never leaves a half-landed batch.  Returns sqlite ids
    (zeros in persisted-only mode), in submission order.
    """
    started = time.perf_counter()
    batch: list[dict[str, Any]] = []
    for event in events:
        payload = _validate(event.get("src"), event.get("dst"),
                            event.get("kind"), event.get("payload"))
        batch.append({"src": event["src"], "dst": event["dst"],
                      "kind": event["kind"], "payload": payload})
    if not batch:
        return []
    mode = organ_bus_mode()
    try:
        if mode == "sqlite":
            ids = _emit_many_sqlite(db, batch)
        else:
            bus = _persisted_bus(db)
            if bus is None:
                ids = _emit_many_sqlite(db, batch)
            elif mode == "persisted":
                bus.publish_many(batch)
                ids = [0] * len(batch)
            else:
                ids = _emit_many_sqlite(db, batch)
                mirrors = []
                for event, event_id in zip(batch, ids):
                    mirror = dict(event)
                    mirror["payload"] = {**event["payload"],
                                         "_sqlite_id": event_id}
                    mirrors.append(mirror)
                try:
                    bus.publish_many(mirrors)
                except Exception as exc:  # noqa: BLE001 - counted
                    _bump("mirror_failures")
                    _record_outcome("emit_many_mirror", False,
                                    detail=str(exc), status="errored")
    except Exception as exc:
        _record_outcome("emit_many", False, detail=str(exc),
                        status="errored")
        raise
    _bump("emitted", len(batch))
    _bump("emit_batches")
    _record_outcome("emit_many", True, detail=f"batch={len(batch)}",
                    latency_ms=(time.perf_counter() - started) * 1000.0)
    return ids


def drain(db: Any, dst: str, kinds: list[str] | None = None,
          limit: int = 50) -> list[dict[str, Any]]:
    """Take up to ``limit`` unconsumed events for ``dst``, oldest
    first, from the configured backend(s). ``limit<=0`` = unlimited.

    ``both`` mode merges persisted-only events into the remaining
    capacity without ever consuming-then-dropping the overflow
    (the old slice-after-drain lost events past the cap).
    """
    started = time.perf_counter()
    cap = limit if limit and limit > 0 else 10 ** 9
    mode = organ_bus_mode()
    try:
        if mode == "sqlite":
            events = _drain_sqlite(db, dst, kinds, cap)
        else:
            bus = _persisted_bus(db)
            if bus is None:
                events = _drain_sqlite(db, dst, kinds, cap)
            elif mode == "persisted":
                events = bus.drain(dst, limit=cap, kinds=kinds)
            else:
                events = _drain_sqlite(db, dst, kinds, cap)
                remaining = cap - len(events)
                while remaining > 0:
                    # Peek to size the claim exactly: mirrors ahead
                    # of the wanted persisted-only events ride along
                    # (already represented by the sqlite drain).
                    pending = _persisted_pending(bus, dst, kinds)
                    if pending is not None:
                        claim = 0
                        wanted = 0
                        for event in pending:
                            if wanted >= remaining:
                                break
                            claim += 1
                            if not _is_mirror(event):
                                wanted += 1
                        if not claim:
                            break
                    else:
                        claim = remaining
                    batch = bus.drain(dst, limit=claim, kinds=kinds)
                    if not batch:
                        break
                    extra = [e for e in batch if not _is_mirror(e)]
                    events.extend(extra[:remaining])
                    remaining -= min(len(extra), remaining)
                    if pending is None and len(batch) < claim:
                        break
    except Exception as exc:
        _record_outcome("drain", False, detail=str(exc),
                        status="errored")
        raise
    if events:
        _bump("drained", len(events))
        with _LOCK:
            _METRICS["last_drain_ms"] = round(
                (time.perf_counter() - started) * 1000.0, 3)
        _record_outcome("drain", True,
                        detail=f"dst={dst} drained={len(events)}",
                        latency_ms=(time.perf_counter() - started)
                        * 1000.0)
    return events


def peek(db: Any, dst: str, kinds: list[str] | None = None,
         limit: int = 50) -> list[dict[str, Any]]:
    """Pending events for ``dst`` without consuming (observability)."""
    cap = limit if limit and limit > 0 else 10 ** 9
    mode = organ_bus_mode()
    if mode == "sqlite":
        return _peek_sqlite(db, dst, kinds, cap)
    bus = _persisted_bus(db)
    if bus is None:
        return _peek_sqlite(db, dst, kinds, cap)
    if mode == "persisted":
        pending = _persisted_pending(bus, dst, kinds)
        return (pending or [])[:cap]
    events = _peek_sqlite(db, dst, kinds, cap)
    pending = _persisted_pending(bus, dst, kinds) or []
    extra = [e for e in pending if not _is_mirror(e)]
    return (events + extra)[:cap]


def pending_count(db: Any, dst: str) -> int:
    """Pending depth for ``dst`` across the configured backend(s).

    ``both`` counts sqlite pending plus persisted-only pending —
    mirrors are not double-counted and persisted-only events are
    not invisible (both were wrong before).
    """
    mode = organ_bus_mode()
    if mode == "sqlite":
        return _pending_sqlite(db, dst)
    bus = _persisted_bus(db)
    if bus is None:
        return _pending_sqlite(db, dst)
    if mode == "persisted":
        return int(bus.pending_count(dst))
    sqlite_pending = _pending_sqlite(db, dst)
    pending = _persisted_pending(bus, dst)
    if pending is None:
        return sqlite_pending
    return sqlite_pending + sum(1 for e in pending
                                if not _is_mirror(e))


def pending_by_dst(db: Any) -> dict[str, int]:
    """Pending depth per destination — starvation observability."""
    depths: dict[str, int] = {}
    mode = organ_bus_mode()
    if mode != "persisted":
        ensure_schema(db)
        for row in db.query(
                "SELECT dst, COUNT(*) AS n FROM organ_events"
                " WHERE consumed = 0 GROUP BY dst") or []:
            depths[str(row["dst"])] = int(row["n"])
    if mode != "sqlite":
        bus = _persisted_bus(db)
        if bus is not None:
            if mode == "persisted":
                return dict(bus.pending_by_topic())
            # both: add persisted-only depth per dst.
            pending = _persisted_pending(bus, None) \
                if hasattr(bus, "_pending") else None
            if pending:
                for event in pending:
                    if not _is_mirror(event):
                        key = str(event.get("dst"))
                        depths[key] = depths.get(key, 0) + 1
    return depths


def release(db: Any, event: dict[str, Any]) -> bool:
    """Un-consume a drained event whose handler failed, so the next
    drain retries it.  Attempts increment atomically in the stored
    payload; only a currently-consumed event can be released (a
    double-release no longer inflates attempts or resurrects a
    dead-lettered event).  The drainer bounds retries and
    dead-letters past the bound instead of releasing forever.
    """
    event_id = event.get("id")
    if isinstance(event_id, int):
        def _release() -> bool:
            ensure_schema(db)
            try:
                cur = db.execute(
                    "UPDATE organ_events SET consumed = 0,"
                    " payload = json_set(payload, '$._drain_attempts',"
                    " COALESCE(json_extract(payload,"
                    " '$._drain_attempts'), 0) + 1)"
                    " WHERE id = ? AND consumed = 1",
                    (event_id,))
            except Exception as exc:
                if "json" not in str(exc).lower() \
                        and "no such function" not in str(exc).lower():
                    raise
                row = db.query_one(
                    "SELECT payload, consumed FROM organ_events"
                    " WHERE id = ?", (event_id,))
                if not row or row["consumed"] != 1:
                    return False
                payload = dict(event.get("payload") or {})
                payload["_drain_attempts"] = int(
                    payload.get("_drain_attempts") or 0) + 1
                cur = db.execute(
                    "UPDATE organ_events SET consumed = 0, payload = ?"
                    " WHERE id = ? AND consumed = 1",
                    (json.dumps(payload), event_id))
            return bool(getattr(cur, "rowcount", 0))

        released = bool(_with_schema_retry(db, _release))
        if released:
            _bump("released")
        return released
    bus = _persisted_bus(db)
    released = bool(bus is not None and bus.release(event_id))
    if released:
        _bump("released")
    return released


def dead_letter(db: Any, event: dict[str, Any],
                reason: str = "") -> bool:
    """Move one event to the dead-letter state for owner review.

    Sqlite events flip to ``consumed = 2`` with the reason recorded
    in the payload; persisted-only events are stored as a dead
    sqlite row so one review/replay surface covers every backend.
    Nothing is deleted: replay re-drives the exact event.
    """
    event_id = event.get("id")
    payload = dict(event.get("payload") or {})
    payload["_dead_reason"] = str(reason or "dead-lettered")[:500]
    payload["_dead_at"] = time.time()
    ensure_schema(db)
    if isinstance(event_id, int):
        cur = db.execute(
            "UPDATE organ_events SET consumed = 2, payload = ?"
            " WHERE id = ? AND consumed IN (0, 1)",
            (json.dumps(payload), event_id))
        done = bool(getattr(cur, "rowcount", 0))
    else:
        payload["_persisted_id"] = str(event_id)
        db.execute(
            "INSERT INTO organ_events (ts, src, dst, kind, payload,"
            " consumed) VALUES (?, ?, ?, ?, ?, 2)",
            (float(event.get("ts") or time.time()),
             str(event.get("src") or "unknown"),
             str(event.get("dst") or "unknown"),
             str(event.get("kind") or "event"),
             json.dumps(payload)))
        done = True
    if done:
        _bump("dead_lettered")
        _record_outcome("dead_letter", False,
                        detail=f"event={event_id} reason={reason}",
                        status="errored")
    return done


# ── department surface: health / dispatch / dead-letter recovery ────
def organ_bus_health(db: Any = None) -> dict[str, Any]:
    """Organs-bus department health (specialists, metrics, learning,
    lanes, durable state) for the configured backend."""
    try:
        from .organs_bus import health as _bus_health
    except ImportError:
        from nomorals.organs_bus import health as _bus_health

    bus = _persisted_bus(db) if db is not None else None
    report = _bus_health(bus)
    report["mode"] = organ_bus_mode()
    return report


def organ_bus_stats(db: Any) -> dict[str, Any]:
    """Persisted-bus stats, or honest sqlite-mode pending depth."""
    bus = _persisted_bus(db)
    if bus is None:
        return {"mode": organ_bus_mode(), "persisted": False}
    return {"mode": organ_bus_mode(), "persisted": True, **bus.stats()}


def stats(db: Any = None) -> dict[str, Any]:
    """Full bus status: mode, depths, dead letters, metrics, age."""
    mode = organ_bus_mode()
    out: dict[str, Any] = {"department": DEPARTMENT, "schema": SCHEMA,
                           "mode": mode, "metrics": metrics()}
    if db is not None and mode != "persisted":
        ensure_schema(db)
        counts = {int(row["consumed"]): int(row["n"]) for row in
                  db.query("SELECT consumed, COUNT(*) AS n"
                           " FROM organ_events GROUP BY consumed")
                  or []}
        oldest = db.query_one(
            "SELECT MIN(ts) AS oldest FROM organ_events"
            " WHERE consumed = 0")
        out["sqlite"] = {
            "pending": counts.get(0, 0),
            "consumed": counts.get(1, 0),
            "dead_lettered": counts.get(2, 0),
            "pending_by_dst": pending_by_dst(db)
            if mode == "sqlite" else {},
            "oldest_pending_age_s": (
                round(time.time() - float(oldest["oldest"]), 3)
                if oldest and oldest["oldest"] else None),
        }
    if db is not None and mode != "sqlite":
        bus = _persisted_bus(db)
        out["persisted"] = bus.stats() if bus is not None else None
        if mode == "both":
            out["pending_by_dst"] = pending_by_dst(db)
    return out


def health(db: Any = None) -> dict[str, Any]:
    """Department health: status, specialists, metrics, learning."""
    report = stats(db)
    dead = 0
    if isinstance(report.get("sqlite"), dict):
        dead += int(report["sqlite"].get("dead_lettered") or 0)
    if isinstance(report.get("persisted"), dict):
        dead += int(report["persisted"].get("dead_lettered") or 0)
    return {
        "department": DEPARTMENT,
        "schema": SCHEMA,
        "ok": dead == 0,
        "status": "degraded-dead-letters" if dead else "ok",
        "mode": organ_bus_mode(),
        "specialists": ["direction", "intake", "routing", "state",
                        "recovery", "metrics", "learning", "qa"],
        "dead_lettered": dead,
        "stats": report,
        "learning": learning_stats(),
        "standalone": "python -m nomorals.organs selftest",
    }


def dispatch(db: Any, handler: Any = None, dst: str | None = None,
             **kwargs: Any) -> dict[str, Any]:
    """Parallel per-destination dispatch with FIFO ordering.

    Destinations run concurrently (a slow/poison destination never
    head-of-line blocks another, and ``owner`` gets a reserved
    lane); events inside one destination run strictly in order.
    Handler failure releases the event for retry; past
    ``max_attempts`` it dead-letters for review/replay.  Persisted
    mode delegates to the persisted bus lanes (subscriber routing,
    backoff); sqlite/both claim atomically here so mirrored events
    are delivered exactly once.  No handler = honestly unrouted.
    """
    mode = organ_bus_mode()
    if mode == "persisted":
        bus = _persisted_bus(db)
        if bus is not None:
            return bus.dispatch(handler, dst, **kwargs)
    limit = int(kwargs.pop("limit", 1000) or 1000)
    kinds = kwargs.pop("kinds", None)
    workers = kwargs.pop("workers", None)
    max_attempts = int(kwargs.pop("max_attempts",
                                  _DEFAULT_MAX_ATTEMPTS)
                       or _DEFAULT_MAX_ATTEMPTS)
    if kwargs:
        raise TypeError(f"dispatch got unexpected arguments: "
                        f"{sorted(kwargs)}")
    if handler is None or not callable(handler):
        pending = pending_count(db, dst) if dst else \
            sum(pending_by_dst(db).values())
        return {"delivered": 0, "dead_lettered": 0, "retried": 0,
                "unrouted": pending, "mode": mode,
                "error": "dispatch needs a handler in sqlite/both "
                         "mode; events stay pending"}
    destinations = [dst] if dst else sorted(pending_by_dst(db))
    if not destinations:
        return {"delivered": 0, "dead_lettered": 0, "retried": 0,
                "unrouted": 0, "mode": mode, "topics": 0}
    started = time.perf_counter()
    totals = {"delivered": 0, "dead_lettered": 0, "retried": 0}
    totals_lock = threading.Lock()

    def run_destination(destination: str, cap: int) -> int:
        """One FIFO lane: claim, handle in order, recover failures.

        Returns how many events were claimed (budget accounting).
        """
        if cap <= 0:
            return 0
        events = drain(db, destination, kinds=kinds, limit=cap)
        for event in events:
            try:
                handler(event)
            except Exception as exc:  # noqa: BLE001 - poison path
                attempts = int((event.get("payload") or {}).get(
                    "_drain_attempts") or 0) + 1
                with totals_lock:
                    totals["retried"] += 1
                _bump("dispatch_failures")
                _record_outcome(
                    "dispatch", False,
                    detail=f"dst={destination} event={event.get('id')}"
                           f" attempt={attempts}: {exc}",
                    status="errored")
                if attempts >= max_attempts:
                    if dead_letter(db, event, reason=str(exc)):
                        with totals_lock:
                            totals["dead_lettered"] += 1
                else:
                    release(db, event)
            else:
                with totals_lock:
                    totals["delivered"] += 1
                _bump("dispatched")
        return len(events)

    owner_destinations = [d for d in destinations if d == "owner"]
    other_destinations = [d for d in destinations if d != "owner"]
    width = workers or min(8, os.cpu_count() or 1)
    width = max(1, min(int(width), max(1, len(other_destinations))))
    # Fair-share rounds: each round every active destination may
    # claim an equal share of the remaining budget, so one deep
    # destination cannot starve the others and the total claimed
    # never exceeds ``limit``.  Saturated destinations (claimed
    # their whole share) join the next round with the leftovers.
    remaining = limit
    active = list(destinations)
    while remaining > 0 and active:
        base_share, extra = divmod(remaining, len(active))
        caps = {d: base_share + (1 if i < extra else 0)
                for i, d in enumerate(active)}
        claimed: dict[str, int] = {}
        round_others = [d for d in active if d != "owner"]
        round_owner = [d for d in active if d == "owner"]
        if round_others:
            with ThreadPoolExecutor(
                    max_workers=width,
                    thread_name_prefix="organs-lane") as pool:
                futures = {d: pool.submit(run_destination, d, caps[d])
                           for d in round_others}
                # Reserved owner lane: runs on the caller thread
                # while background destinations occupy the pool —
                # owner work never queues behind background work.
                for destination in round_owner:
                    claimed[destination] = run_destination(
                        destination, caps[destination])
                for destination, future in futures.items():
                    claimed[destination] = future.result()
        else:
            for destination in round_owner:
                claimed[destination] = run_destination(
                    destination, caps[destination])
        spent = sum(claimed.values())
        if spent <= 0:
            break
        remaining -= spent
        # Stay active only when saturated AND still holding pending
        # work — a destination that claimed its share and drained
        # dry must not eat the next round's budget allocation.
        active = [d for d in active
                  if caps[d] > 0 and claimed.get(d, 0) >= caps[d]
                  and pending_count(db, d) > 0]
    result = {**totals, "unrouted": 0, "mode": mode,
              "topics": len(destinations), "workers": width,
              "elapsed_s": round(time.perf_counter() - started, 4)}
    if totals["delivered"]:
        _record_outcome("dispatch", True,
                        detail=f"delivered={totals['delivered']} "
                               f"topics={len(destinations)}",
                        latency_ms=(time.perf_counter() - started)
                        * 1000.0)
    return result


def dead_letter_review(db: Any) -> list[dict[str, Any]]:
    """Dead-lettered events with reasons, every backend (recovery)."""
    review: list[dict[str, Any]] = []
    mode = organ_bus_mode()
    if mode != "persisted":
        ensure_schema(db)
        for row in db.query(
                "SELECT id, ts, src, dst, kind, payload"
                " FROM organ_events WHERE consumed = 2"
                " ORDER BY ts ASC, id ASC") or []:
            event = _row_event(row)
            payload = event["payload"]
            review.append({
                "event": event,
                "reason": payload.get("_dead_reason", ""),
                "dead_at": payload.get("_dead_at"),
                "backend": "sqlite",
            })
    if mode != "sqlite":
        bus = _persisted_bus(db)
        if bus is not None:
            for entry in bus.dead_letter_review():
                review.append({**entry, "backend": "persisted"})
    return review


def replay_dead_letters(db: Any, event_id: Any = None,
                        **kwargs: Any) -> dict[str, Any]:
    """Re-drive dead-lettered events back to pending (recovery).

    Sqlite dead letters flip back to pending with attempts reset;
    persisted dead letters replay through the persisted bus.  The
    exact event is re-driven — nothing duplicated, nothing lost.
    """
    replayed = 0
    mode = organ_bus_mode()
    if mode != "persisted":
        ensure_schema(db)
        if event_id is None or isinstance(event_id, int):
            rows = db.query(
                "SELECT id, payload FROM organ_events"
                " WHERE consumed = 2"
                + (" AND id = ?" if isinstance(event_id, int) else ""),
                (event_id,) if isinstance(event_id, int) else (),
            ) or []
            for row in rows:
                try:
                    payload = json.loads(row["payload"] or "{}")
                except Exception:  # noqa: BLE001
                    payload = {}
                if isinstance(payload, dict):
                    payload.pop("_dead_reason", None)
                    payload.pop("_dead_at", None)
                    payload["_drain_attempts"] = 0
                cur = db.execute(
                    "UPDATE organ_events SET consumed = 0, payload = ?"
                    " WHERE id = ? AND consumed = 2",
                    (json.dumps(payload), row["id"]))
                replayed += 1 if getattr(cur, "rowcount", 0) else 0
    persisted_result: dict[str, Any] = {}
    if mode != "sqlite":
        bus = _persisted_bus(db)
        if bus is not None:
            persisted_result = bus.replay_dead_letters(event_id,
                                                       **kwargs)
            replayed += int(persisted_result.get("replayed") or 0)
    remaining = len(dead_letter_review(db)) \
        if mode != "persisted" else int(
            persisted_result.get("remaining_dead") or 0)
    if replayed:
        _bump("replayed", replayed)
        _record_outcome("replay_dead_letters", True,
                        detail=f"replayed={replayed}")
    return {"replayed": replayed, "remaining_dead": remaining,
            "mode": mode}


def compact(db: Any, *, older_than_s: float | None = None
            ) -> dict[str, Any]:
    """Retention: drop consumed history, keep pending + dead letters.

    Pending and dead-lettered events are never compacted away —
    recovery evidence outlives housekeeping.
    """
    removed = 0
    mode = organ_bus_mode()
    if mode != "persisted":
        ensure_schema(db)
        if older_than_s is None:
            cur = db.execute(
                "DELETE FROM organ_events WHERE consumed = 1")
        else:
            cur = db.execute(
                "DELETE FROM organ_events WHERE consumed = 1"
                " AND ts < ?", (time.time() - float(older_than_s),))
        removed = int(getattr(cur, "rowcount", 0) or 0)
    persisted: dict[str, Any] = {}
    if mode != "sqlite":
        bus = _persisted_bus(db)
        if bus is not None:
            persisted = bus.compact()
    result = {"removed": removed, "mode": mode,
              "persisted": persisted}
    _record_outcome("compact", True, detail=f"removed={removed}")
    return result


# ── QA + standalone proof ─────────────────────────────────────────────
class _MemoryDB:
    """In-memory sqlite db with the Database query/execute shape.

    Lets QA/self-proof run the real sqlite paths standalone with no
    files, no credentials, and no touching the owner's database.
    """

    path = None

    def __init__(self) -> None:
        self._conn = sqlite3.connect(":memory:",
                                     check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()

    def execute(self, sql: str,
                params: Sequence[Any] = ()) -> sqlite3.Cursor:
        """Execute one statement and commit (Database semantics)."""
        with self._lock:
            cur = self._conn.execute(sql, tuple(params))
            self._conn.commit()
            return cur

    def executemany(self, sql: str,
                    rows: Iterable[Sequence[Any]]) -> sqlite3.Cursor:
        """Execute a batch and commit."""
        with self._lock:
            cur = self._conn.executemany(sql, [tuple(r) for r in rows])
            self._conn.commit()
            return cur

    def query(self, sql: str,
              params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        """Return every row as a dict."""
        with self._lock:
            cur = self._conn.execute(sql, tuple(params))
            rows = [dict(row) for row in cur.fetchall()]
            self._conn.commit()
            return rows

    def query_one(self, sql: str,
                  params: Sequence[Any] = ()) -> dict[str, Any] | None:
        """Return the first row as a dict, or None."""
        rows = self.query(sql, params)
        return rows[0] if rows else None


def qa_self_check() -> dict[str, Any]:
    """QA department: verify bus guarantees on an in-memory db.

    Atomic claim, FIFO order, kind filter, release/retry bounds,
    dead-letter/replay, batch emit, validation — each check named,
    failure reported, never hidden.
    """
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    prior_mode = os.environ.get("NM_ORGAN_BUS_MODE")
    os.environ["NM_ORGAN_BUS_MODE"] = "sqlite"
    try:
        db = _MemoryDB()
        ids = emit_many(db, [
            {"src": "research", "dst": "wisdom", "kind": "finding",
             "payload": {"n": n}} for n in range(5)])
        check("batch-ids-consecutive",
              ids == list(range(ids[0], ids[0] + 5)), f"ids={ids}")
        check("pending-count", pending_count(db, "wisdom") == 5)
        first = drain(db, "wisdom", limit=2)
        check("fifo-order",
              [e["payload"]["n"] for e in first] == [0, 1])
        check("no-redelivery",
              [e["payload"]["n"] for e in drain(db, "wisdom",
                                                limit=2)] == [2, 3])
        released = release(db, first[0])
        redrained = drain(db, "wisdom", limit=1)
        check("release-retry", released
              and redrained[0]["payload"]["n"] == 0)
        check("double-release-refused",
              release(db, redrained[0])
              and not release(db, redrained[0]))
        drain(db, "wisdom", limit=1)  # claim it back for later checks
        poison = emit(db, "a", "b", "poison", {"n": 9})
        event = drain(db, "b")[0]
        check("dead-letter", dead_letter(db, event, reason="qa")
              and len(dead_letter_review(db)) == 1)
        check("replay", replay_dead_letters(db)["replayed"] == 1
              and pending_count(db, "b") == 1)
        try:
            emit(db, "", "b", "k", {})
            check("validation", False, "empty src accepted")
        except ValueError:
            check("validation", True, "empty src refused pre-write")
        check("peek-non-consuming",
              len(peek(db, "wisdom")) == pending_count(db, "wisdom"))
        del poison
    finally:
        if prior_mode is None:
            os.environ.pop("NM_ORGAN_BUS_MODE", None)
        else:
            os.environ["NM_ORGAN_BUS_MODE"] = prior_mode
    ok = all(c["ok"] for c in checks)
    _record_outcome("qa_self_check", ok, detail=f"checks={len(checks)}",
                    status=None if ok else "errored")
    return {"ok": ok, "checks": checks, "department": DEPARTMENT}


def self_proof(topics: int = 6, per_topic: int = 6,
               handler_sleep_s: float = 0.01) -> dict[str, Any]:
    """Standalone proof: parallel lanes, ordering, no head-of-line
    blocking, owner lane, poison dead-letter + replay recovery.

    Demonstrably operable alone on an in-memory db — no files, no
    credentials, no network.
    """
    prior_mode = os.environ.get("NM_ORGAN_BUS_MODE")
    os.environ["NM_ORGAN_BUS_MODE"] = "sqlite"
    try:
        db = _MemoryDB()
        emit_many(db, [
            {"src": "proof", "dst": f"topic{t}", "kind": "work",
             "payload": {"n": n}}
            for t in range(topics) for n in range(per_topic)])
        emit(db, "proof", "owner", "work", {"n": -1})
        handled: dict[str, list[int]] = {}
        handled_lock = threading.Lock()

        def handler(event: dict[str, Any]) -> None:
            time.sleep(handler_sleep_s)
            with handled_lock:
                handled.setdefault(event["dst"], []).append(
                    event["payload"]["n"])

        started = time.perf_counter()
        result = dispatch(db, handler, workers=topics + 1,
                          limit=topics * per_topic + 1)
        elapsed = time.perf_counter() - started
        serial_estimate = (topics * per_topic + 1) * handler_sleep_s
        ordering = all(handled.get(f"topic{t}") == list(range(per_topic))
                       for t in range(topics))
        # Poison path: bounded retry, dead-letter, replay, deliver.
        emit(db, "proof", "poison", "work", {"n": 99})
        for _ in range(_DEFAULT_MAX_ATTEMPTS):
            dispatch(db, lambda e: (_ for _ in ()).throw(
                ValueError("poison")), dst="poison", max_attempts=3)
        dead = dead_letter_review(db)
        replayed = replay_dead_letters(db)["replayed"]
        recovered: list[int] = []
        dispatch(db, lambda e: recovered.append(e["payload"]["n"]),
                 dst="poison")
        proof = {
            "ok": bool(ordering
                       and result["delivered"]
                       == topics * per_topic + 1
                       and handled.get("owner") == [-1]
                       and len(dead) == 1 and replayed == 1
                       and recovered == [99]
                       and pending_count(db, "poison") == 0),
            "per_topic_ordering": ordering,
            "head_of_line_blocking": elapsed >= serial_estimate * 0.8,
            "owner_lane_delivered": handled.get("owner") == [-1],
            "delivered": result["delivered"],
            "dead_lettered_then_replayed": len(dead) == 1
            and replayed == 1 and recovered == [99],
            "speed": {"elapsed_s": round(elapsed, 4),
                      "serial_estimate_s": round(serial_estimate, 4),
                      "speedup": round(serial_estimate / elapsed, 2)
                      if elapsed else None},
            "metrics": metrics(),
            "qa": qa_self_check(),
        }
    finally:
        if prior_mode is None:
            os.environ.pop("NM_ORGAN_BUS_MODE", None)
        else:
            os.environ["NM_ORGAN_BUS_MODE"] = prior_mode
    _record_outcome("self_proof", proof["ok"],
                    detail=f"speedup={proof['speed']['speedup']}",
                    status=None if proof["ok"] else "errored")
    return proof


# Standalone self-test spelling of the proof (same operation).
self_test = self_proof


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI: ``health|selftest|qa`` — standalone, in-memory proof."""
    parser = argparse.ArgumentParser(
        prog="nm organs",
        description="Cross-organ event bus corporation.")
    parser.add_argument("action", nargs="?", default="health",
                        choices=["health", "selftest", "qa"])
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.action == "health":
        print(json.dumps(health(), indent=2, sort_keys=True,
                         default=str))
        return 0
    if args.action == "qa":
        report = qa_self_check()
        print(json.dumps(report, indent=2, sort_keys=True, default=str))
        return 0 if report["ok"] else 2
    proof = self_proof()
    print(json.dumps(proof, indent=2, sort_keys=True, default=str))
    return 0 if proof["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
