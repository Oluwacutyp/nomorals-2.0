"""Life archive — the owner's private, append-only life log.

Events from any source (journal, health, finance, messages, …) land
here with their provenance intact: *where* each entry came from and
*when* it was recorded. The archive is private by design:

* Owner-only: every public method requires ``owner=True`` (keyword),
  otherwise :class:`PermissionError`. The default is ``False`` so a
  caller that forgets the flag is denied, not silently admitted.
* No public by default: there is deliberately NO publish method on
  this class. Publishing life entries — if ever wanted — goes through
  an explicit, separate publicface flow, never this module.

Storage: SQLite, ``:memory:`` by default. Pass a file path for a
durable archive. ``search`` is substring matching over ``text`` +
``kind`` (case-insensitive); ``timeline`` returns newest-first.
The archive also runs over the document-store seam (Mongo program
P5 — ``life-archive__life_events``) when the composition layer
injects a port; this module is layer L0 and never imports storage.
"""

from __future__ import annotations

import math
import os
import sqlite3
import time
import uuid
from typing import Any

__all__ = ["LifeArchive"]


def _require_owner(owner: bool) -> None:
    if owner is not True:
        raise PermissionError("life archive is owner-only")


def _text_field(name: str, value: Any, *, required: bool = True) -> str:
    """A real string, never garbage-type laundering (wave 223:
    ``42``/``["a"]`` used to crash on ``.strip`` or bind as a blob;
    ``"false"`` is text, never truthiness)."""
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a string")
    if required and not value.strip():
        raise ValueError(f"{name} is required")
    return value


def _ts_field(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("ts must be epoch seconds")
    out = float(value)
    if not math.isfinite(out):
        raise ValueError("ts must be epoch seconds")
    return out


#: The archive's own DDL — the native path executes it and the seam
#: mapping is derived from it, so the two can never drift. (The ts /
#: kind indexes stay native-path concerns; the seam reads by find.)
_DDL = """CREATE TABLE IF NOT EXISTS life_events (
       id TEXT PRIMARY KEY, source TEXT NOT NULL,
       kind TEXT NOT NULL, text TEXT NOT NULL,
       ts REAL NOT NULL, provenance TEXT NOT NULL,
       private INTEGER NOT NULL, created_ts REAL NOT NULL)"""


class LifeArchive:
    """Life-event archive. Private; no publish method exists.

    Native path: a SQLite file (or ``:memory:``). When the
    composition layer injects a ``port`` (Mongo program P5 — a
    SidecarPort built by ``storage.sidecars.sidecar_port``, from
    this module's own ``_DDL``), the same owner-gated API runs over
    the seam in the ``life-archive__life_events`` collection
    instead, and a file-backed archive's existing rows are imported
    once at construction. This module is layer L0 (stdlib only):
    the port arrives injected and is used duck-typed; the module
    never imports storage.
    """

    def __init__(self, db_path: str = ":memory:", *,
                 port: Any = None) -> None:
        if not isinstance(db_path, (str, os.PathLike)) \
                or not str(db_path).strip():
            raise ValueError("db_path must be a non-blank path")
        db_path = os.fspath(db_path).strip()
        self.db_path = db_path
        #: Garbage rows skipped by the last read (wave 223: counted
        #: and named, never coerced into invented events).
        self.dropped_rows = 0
        self._closed = False
        self._db: sqlite3.Connection | None = None
        self._port: Any = None
        if port is not None:
            table = port.tables["life_events"]

            def write_events(rows: list[dict[str, Any]]) -> int:
                for row in rows:
                    table.put(row)
                return len(rows)

            port.ensure_imported({"life_events": write_events})
            self._port = port
            return
        self._db = sqlite3.connect(db_path)
        self._db.row_factory = sqlite3.Row
        self._db.execute(_DDL)
        self._db.execute(
            "CREATE INDEX IF NOT EXISTS idx_life_ts ON life_events(ts)")
        self._db.execute(
            "CREATE INDEX IF NOT EXISTS idx_life_kind ON life_events(kind)")
        self._db.commit()

    # ── write ────────────────────────────────────────────────────
    def record_event(self, source: str, kind: str, text: str,
                     ts: float | None = None, provenance: str = "",
                     private: bool = True, *, owner: bool = False) -> str:
        """Record one event; return its id.

        ``provenance`` is stored verbatim (e.g. ``"journal:2026-10-16"``
        or ``"import:health-app"``) so every entry stays attributable
        to its source. ``private`` defaults to True.
        """
        _require_owner(owner)
        self._require_open()
        source = _text_field("source", source).strip()
        kind = _text_field("kind", kind).strip()
        text = _text_field("text", text).strip()
        provenance = _text_field(
            "provenance", provenance, required=False)
        if not isinstance(private, bool):
            # "false"/0/1 is not a boolean (wave 223).
            raise ValueError("private must be a boolean")
        now = time.time()
        when = _ts_field(ts) if ts is not None else now
        # A minted id that collides retries; it never overwrites an
        # existing event (the port's put would have, silently).
        for _ in range(8):
            event_id = uuid.uuid4().hex[:12]
            if self._port is not None:
                if self._port.tables["life_events"].get(
                        event_id) is not None:
                    continue
                self._port.tables["life_events"].put({
                    "id": event_id, "source": source, "kind": kind,
                    "text": text, "ts": when,
                    "provenance": provenance,
                    "private": 1 if private else 0,
                    "created_ts": now})
                return event_id
            try:
                self._db.execute(
                    "INSERT INTO life_events VALUES "
                    "(?, ?, ?, ?, ?, ?, ?, ?)",
                    (event_id, source, kind, text, when, provenance,
                     1 if private else 0, now))
            except sqlite3.IntegrityError:
                self._db.rollback()
                continue
            self._db.commit()
            return event_id
        raise RuntimeError("could not mint a unique life event id")

    # ── reads ────────────────────────────────────────────────────
    def get(self, event_id: str, *, owner: bool = False) -> dict[str, Any] | None:
        """Fetch one event by id, or ``None`` when absent."""
        _require_owner(owner)
        self._require_open()
        if not isinstance(event_id, str):
            raise ValueError("event id must be a string")
        if not event_id.strip():
            return None
        if self._port is not None:
            row = self._port.tables["life_events"].get(event_id)
            return self._row_to_dict(row) if row is not None else None
        row = self._db.execute(
            "SELECT * FROM life_events WHERE id = ?", (event_id,)).fetchone()
        return self._row_to_dict(row) if row is not None else None

    def timeline(self, limit: int = 50, kind: str | None = None, *,
                 owner: bool = False) -> list[dict[str, Any]]:
        """Newest-first events, optionally filtered by ``kind``."""
        _require_owner(owner)
        self._require_open()
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise ValueError("limit must be an integer")
        if limit < 0:
            raise ValueError("limit must be >= 0")
        if kind is not None:
            kind = _text_field("kind", kind).strip()
        if self._port is not None:
            rows = self._port.tables["life_events"].all()
            if kind is not None:
                rows = [r for r in rows if r.get("kind") == kind]
            # ts DESC, created_ts DESC — the native ORDER BY.
            valid = self._valid_rows(rows)
            valid.sort(key=lambda r: (r["ts"], r["created_ts"]),
                       reverse=True)
            return valid[:limit]
        if kind is None:
            rows = self._db.execute(
                "SELECT * FROM life_events "
                "ORDER BY ts DESC, created_ts DESC").fetchall()
        else:
            rows = self._db.execute(
                "SELECT * FROM life_events WHERE kind = ? "
                "ORDER BY ts DESC, created_ts DESC",
                (kind,)).fetchall()
        return self._valid_rows(rows)[:limit]

    def search(self, query: str, *, owner: bool = False) -> list[dict[str, Any]]:
        """Substring search (case-insensitive) over ``text`` + ``kind``.

        ``%``/``_`` in the query are literal characters, never LIKE
        wildcards (wave 223: searching ``%`` used to match the whole
        archive).  A blank query refuses instead of matching all.
        """
        _require_owner(owner)
        self._require_open()
        query = _text_field("query", query).strip()
        if self._port is not None:
            needle = query.lower()
            rows = [r for r in self._port.tables["life_events"].all()
                    if isinstance(r, dict)
                    and needle in str(r.get("text") or "").lower()
                    or isinstance(r, dict)
                    and needle in str(r.get("kind") or "").lower()]
            valid = self._valid_rows(rows)
            valid.sort(key=lambda r: (r["ts"], r["created_ts"]),
                       reverse=True)
            return valid
        escaped = (query.lower().replace("\\", "\\\\")
                   .replace("%", "\\%").replace("_", "\\_"))
        needle = f"%{escaped}%"
        rows = self._db.execute(
            "SELECT * FROM life_events "
            "WHERE LOWER(text) LIKE ? ESCAPE '\\' "
            "OR LOWER(kind) LIKE ? ESCAPE '\\' "
            "ORDER BY ts DESC, created_ts DESC",
            (needle, needle)).fetchall()
        return self._valid_rows(rows)

    def _require_open(self) -> None:
        if self._closed:
            raise ValueError("life archive is closed")

    def _valid_rows(self, rows: Any) -> list[dict[str, Any]]:
        out = []
        dropped = 0
        for row in rows:
            event = self._row_to_dict(row)
            if event is None:
                dropped += 1
            else:
                out.append(event)
        self.dropped_rows = dropped
        return out

    @staticmethod
    def _row_to_dict(row: Any) -> dict[str, Any] | None:
        """One stored row, or ``None`` for a garbage row (wave 223:
        a text ``ts``, a ``"false"`` private flag, a blob text or a
        blank id is dropped and counted, never coerced)."""
        try:
            event = {
                "id": row["id"], "source": row["source"],
                "kind": row["kind"], "text": row["text"],
                "ts": row["ts"], "provenance": row["provenance"],
                "private": row["private"],
                "created_ts": row["created_ts"],
            }
        except Exception:  # noqa: BLE001 - garbage row shape
            return None
        for name in ("id", "source", "kind", "text"):
            if not isinstance(event[name], str) \
                    or not event[name].strip():
                return None
        if not isinstance(event["provenance"], str):
            return None
        for name in ("ts", "created_ts"):
            value = event[name]
            if isinstance(value, bool) or not isinstance(
                    value, (int, float)) \
                    or not math.isfinite(float(value)):
                return None
            event[name] = float(value)
        if isinstance(event["private"], bool):
            pass
        elif isinstance(event["private"], int) \
                and event["private"] in (0, 1):
            event["private"] = bool(event["private"])
        else:
            return None
        return event

    def close(self) -> None:
        self._closed = True
        if self._db is not None:
            self._db.close()
            self._db = None
