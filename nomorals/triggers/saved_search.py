"""Persistent match-alerts: saved searches with instant push.

"Tell me the moment a 2-bed under ₦1.5M/year hits Yaba."

In fast informal markets the alert IS the product (Lamudi's lesson:
search-as-destination loses to alert-as-product).  A saved search is
``{domain, query, filters, cadence}`` + an expiry; a scheduler job runs
the matcher, dedups against what was already seen (photo-hash + address
normalization, shared with #93's ``property.scam``), and pushes new
matches to the owner DM.

First domain: ``property``.  The primitive is deliberately generic —
``gig`` (#1) and ``flight`` (#71) inherit it via the matcher registry.

Scheduler seam: ``ensure_schedule(scheduler)`` registers an hourly cron
with action ``SAVED_SEARCH_ACTION``; the host calls ``check_all()`` when
that action fires.  Each search carries its own ``cadence_s`` and
``check_all`` only runs the ones that are due.

Stale-listing hygiene (BuyRentKenya pattern): every search expires
(7/14/28 days, default 14) — stale demand is how scams recycle.
``purge_expired()`` removes them; ``check_all`` skips them.
"""

from __future__ import annotations

import os
import re
import sqlite3
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ..core.logging_setup import get_logger
from ..core.paths import nm_path
from ..property.scam import _normalize_address, _photo_hash
from . import config as _cfg
from .failures import record_failure

_log = get_logger(__name__)

#: action name the host dispatches to :func:`check_all`
SAVED_SEARCH_ACTION = "saved_search_check"

#: legacy scheduler cron (hourly); live knob config.watch_check_cron()
#: (env NM_TRIGGER_WATCH_CHECK_CRON). Each search's cadence gates it.
CHECK_CRON = "0 * * * *"
SAVED_SEARCH_JOB = "saved search"
SAVED_SEARCH_TICK_TOOL = "__saved_search_tick__"

def _default_db_path() -> str:
    """Default saved-search DB, resolved lazily through the home seam.

    ``nm_path`` reads ``NM_HOME`` at call time, so a home set after
    import is still honoured — the old import-time ``_DEFAULT_DB``
    froze ``~/.nomorals/triggers/saved_search.db`` regardless of
    ``NM_HOME`` (slice 167: a default ``SavedSearchStore()`` — and the
    ``/watch`` chat drive, the ``__saved_search_tick__`` tool job and
    ``register_saved_search`` with no store, which all construct it
    bare — read/wrote the real home even in an isolated-home drive).
    A test that reassigns ``_DEFAULT_DB`` still wins: the reassignment
    lands in the module globals and is read here first. Patch sites
    must use ``mock.patch`` / ``mock.patch.object`` on the constant,
    never ``monkeypatch.setattr`` or manual save/restore — those write
    the captured lazy value back as a permanent real attribute and
    freeze the constant for the rest of the process (slice 166).
    """
    overridden = globals().get("_DEFAULT_DB")
    if overridden is not None:
        return str(overridden)
    return str(nm_path("triggers", "saved_search.db"))


def __getattr__(name: str) -> str:  # PEP 562 — lazy default path
    if name == "_DEFAULT_DB":
        return _default_db_path()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

#: domains the primitive supports; property first, gig + flight inherit
DOMAINS = ("property", "gig", "flight")

#: NL aliases for domains
_DOMAIN_ALIASES = {
    "job": "gig", "jobs": "gig", "freelance": "gig",
    "flat": "property", "rent": "property", "rental": "property",
    "house": "property", "apartment": "property",
}

#: expiry choices in days (BuyRentKenya stale-demand hygiene)
EXPIRY_DAYS = (7, 14, 28)
DEFAULT_TTL_DAYS = 14

#: default cadence between checks for one search (6 hours)
DEFAULT_CADENCE = "6h"

__all__ = [
    "SAVED_SEARCH_ACTION",
    "DOMAINS",
    "EXPIRY_DAYS",
    "SavedSearch",
    "SavedSearchStore",
    "Match",
    "register_matcher",
    "get_matcher",
    "check_search",
    "check_all",
    "deliver_digests",
    "ensure_schedule",
    "register_saved_search",
    "install_default_matchers",
    "matcher_status",
    "format_match",
    "format_digest",
    "format_search",
    "parse_watch",
    "control_watch",
    "register",
]


# ── cadence parsing ──────────────────────────────────────────────────

_CADENCE_RE = re.compile(r"^\s*(\d+)\s*([smhd])\s*$", re.IGNORECASE)


def parse_cadence(text: str) -> int | None:
    """``'45s'``/``'30m'``/``'6h'``/``'1d'`` → seconds (``'0'``/``'off'``
    → 0 = check on every sweep), or None when unparsable."""
    t = (text or "").strip().lower()
    if t in ("0", "off", "every", "always"):
        return 0
    m = _CADENCE_RE.match(t)
    if not m:
        return None
    n, unit = int(m.group(1)), m.group(2).lower()
    if n <= 0:
        return None
    return {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit] * n


# ── model ────────────────────────────────────────────────────────────

@dataclass
class SavedSearch:
    """One persistent match-alert: what to watch, how often, until when."""

    id: str = ""
    domain: str = "property"          # property | gig | flight
    query: str = ""                   # human text, e.g. "2bed Yaba under 1.5m"
    filters: dict[str, Any] = field(default_factory=dict)
    cadence_s: int = 6 * 3600
    ttl_days: int = DEFAULT_TTL_DAYS
    created_at: float = 0.0
    expires_at: float = 0.0
    last_run: float = 0.0
    match_count: int = 0
    active: bool = True
    #: epoch until which the watch is snoozed (0 = not snoozed)
    snooze_until: float = 0.0
    #: "HH:MM" local time — queue matches and push one combined digest at
    #: this hour instead of instant pushes ("" = instant)
    digest_at: str = ""

    @property
    def expired(self) -> bool:
        return bool(self.expires_at) and time.time() >= self.expires_at

    @property
    def snoozed(self) -> bool:
        return bool(self.snooze_until) and time.time() < self.snooze_until

    def due(self, now: float | None = None) -> bool:
        """Active, unexpired, not snoozed, and cadence elapsed."""
        now = now if now is not None else time.time()
        if not self.active or (self.expires_at and now >= self.expires_at):
            return False
        if self.snooze_until and now < self.snooze_until:
            return False
        _floor = _cfg.watch_min_cadence_s()  # 0 = every sweep
        return (now - (self.last_run or 0)) >= max(_floor, self.cadence_s)


@dataclass
class Match:
    """One new listing that matched a saved search."""

    search_id: str = ""
    domain: str = "property"
    title: str = ""
    price_kobo: int = 0
    area: str = ""
    address: str = ""
    beds: str = ""
    url: str = ""
    dedup_key: str = ""
    found_at: float = 0.0


# ── store ────────────────────────────────────────────────────────────

#: The store's own DDL — the native path executes it and the seam
#: mapping is derived from it, so the two can never drift. The
#: saved_searches statement already carries the final shape (the
#: snooze/digest columns are in the CREATE); the PRAGMA-checked
#: ALTERs in ``__init__`` stay as the legacy-file path, and the
#: pending_digest index stays a native-path concern.
_SEARCHES_DDL = """CREATE TABLE IF NOT EXISTS saved_searches (
                       id TEXT PRIMARY KEY, domain TEXT, query TEXT,
                       filters_json TEXT, cadence_s INTEGER,
                       ttl_days INTEGER, created_at REAL, expires_at REAL,
                       last_run REAL, match_count INTEGER, active INTEGER,
                       snooze_until REAL DEFAULT 0,
                       digest_at TEXT DEFAULT '')"""
_SEEN_DDL = """CREATE TABLE IF NOT EXISTS seen_matches (
                       search_id TEXT, dedup_key TEXT,
                       found_at REAL,
                       PRIMARY KEY (search_id, dedup_key))"""
_PENDING_DDL = """CREATE TABLE IF NOT EXISTS pending_digest (
                       seq INTEGER PRIMARY KEY AUTOINCREMENT,
                       search_id TEXT, queued_at REAL,
                       title TEXT, price_kobo INTEGER, area TEXT,
                       address TEXT, beds TEXT, url TEXT)"""
_PENDING_INDEX_DDL = """CREATE INDEX IF NOT EXISTS idx_pending_digest_search
                   ON pending_digest(search_id, seq)"""
_DDL = ";\n".join((_SEARCHES_DDL, _SEEN_DDL, _PENDING_DDL))


def _seen_key(search_id: str, dedup_key: str) -> str:
    """The joined document id of a seen-matches row."""
    return "\x1f".join((str(search_id), str(dedup_key)))


class SavedSearchStore:
    """SQLite store for saved searches + seen-match dedup keys.

    When a document store is resolved (Mongo program P5 — an explicit
    ``store`` or the boot ambient), the same API runs over the seam
    instead (registered in storage.sidecars as triggers-saved-search):
    searches and seen keys are documents in
    ``triggers-saved-search__saved_searches`` / ``__seen_matches``
    (seen is composite-keyed — existence is a joined-id get), and the
    AUTOINCREMENT digest queue rides ``put_raw`` in
    ``__pending_digest`` under its seq, allocated from the port's
    meta counter. The file's existing rows are imported once,
    through the same mapping, at first construction.
    """

    def __init__(self, db_path: str = "", *, store=None) -> None:
        self._db: sqlite3.Connection | None = None
        self._port = None
        self._imported_max_seq = 0
        try:
            path = db_path or _default_db_path()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            from ..storage.sidecars import sidecar_port

            port = sidecar_port(
                "triggers-saved-search", _DDL,
                ("saved_searches", "seen_matches"), path, store=store)
            if port is not None:
                self._import_into(port)
                self._port = port
                return
            # check_same_thread=False: the scheduler handler sweeps on
            # a worker thread while chat reads/writes on its own —
            # thread-affine connections made every sweep see an
            # empty store.  SQLite's own locking serializes writers.
            self._db = sqlite3.connect(path, check_same_thread=False)
            self._db.row_factory = sqlite3.Row
            self._db.execute(_SEARCHES_DDL)
            # migrate older DBs that lack the new columns
            cols = {r[1] for r in self._db.execute(
                "PRAGMA table_info(saved_searches)").fetchall()}
            if "snooze_until" not in cols:
                self._db.execute(
                    "ALTER TABLE saved_searches ADD COLUMN "
                    "snooze_until REAL DEFAULT 0")
            if "digest_at" not in cols:
                self._db.execute(
                    "ALTER TABLE saved_searches ADD COLUMN "
                    "digest_at TEXT DEFAULT ''")
            self._db.execute(_SEEN_DDL)
            # digest queue: matches held for digest_at batching
            self._db.execute(_PENDING_DDL)
            self._db.execute(_PENDING_INDEX_DDL)
            self._db.commit()
        except Exception:  # noqa: BLE001 — a bad DB is an empty store
            _log.warning("saved_search: db unavailable, running empty",
                         exc_info=True)
            self._db = None
            self._port = None

    def _import_into(self, port) -> None:
        """The one-time lazy file import (see SidecarPort): searches
        and seen keys go through their RowTables; pending_digest is
        AUTOINCREMENT-keyed, so its rows ride put_raw under their
        file seq and the id counter is seeded from the imported
        maximum so seam-allocated seqs continue the file's sequence
        (the health-nutrition water precedent)."""

        def write_searches(rows):
            table = port.tables["saved_searches"]
            for row in rows:
                row = dict(row)
                row.setdefault("snooze_until", 0)
                row.setdefault("digest_at", "")
                table.put(row)
            return len(rows)

        def write_seen(rows):
            table = port.tables["seen_matches"]
            for row in rows:
                table.put(row)
            return len(rows)

        def write_pending(rows):
            for row in rows:
                seq = int(row["seq"])
                self._imported_max_seq = max(self._imported_max_seq, seq)
                port.put_raw("pending_digest", str(seq), {
                    "seq": seq, "search_id": row["search_id"],
                    "queued_at": row["queued_at"], "title": row["title"],
                    "price_kobo": row["price_kobo"], "area": row["area"],
                    "address": row["address"], "beds": row["beds"],
                    "url": row["url"]})
            return len(rows)

        def seed_counter(_counts):
            doc = port.store.get(port.meta_collection, "counters") or {}
            if int(doc.get("pending_digest") or 0) < self._imported_max_seq:
                port.store.put(port.meta_collection, "counters", {
                    **doc, "pending_digest": self._imported_max_seq})

        port.ensure_imported(
            {"saved_searches": write_searches, "seen_matches": write_seen,
             "pending_digest": write_pending},
            after_import=seed_counter)

    # — CRUD —

    def create(self, domain: str, query: str,
               filters: dict[str, Any] | None = None,
               *, cadence: str | None = None,
               ttl_days: int | None = None,
               exact_ttl: bool = False,
               now: float | None = None) -> SavedSearch | None:
        """Create a saved search. Never raises; None on bad input.

        ``ttl_days=None`` → config.watch_ttl_days() (env
        NM_TRIGGER_WATCH_TTL_DAYS, default 14, 0 = never expires).
        ``ttl_days=0`` always means never expires.  Legacy callers keep
        the 7/14/28 snap; ``exact_ttl=True`` (the chat path, where the
        owner typed the number) honours any positive day count.
        ``cadence=None`` → config.watch_cadence().
        """
        try:
            domain = _canon_domain(domain)
            if domain is None:
                return None
            query = (query or "").strip()
            if not query:
                return None
            cadence_s = parse_cadence(cadence or _cfg.watch_cadence())
            if cadence_s is None:
                cadence_s = parse_cadence(DEFAULT_CADENCE)
            if ttl_days is None:
                ttl = _cfg.watch_ttl_days()
            elif int(ttl_days) == 0 or exact_ttl:
                ttl = max(0, int(ttl_days))
            elif int(ttl_days) in EXPIRY_DAYS:
                ttl = int(ttl_days)
            else:
                ttl = _cfg.watch_ttl_days()
            now = now if now is not None else time.time()
            s = SavedSearch(
                id="watch_" + uuid.uuid4().hex[:8], domain=domain,
                query=query, filters=dict(filters or {}),
                cadence_s=cadence_s, ttl_days=ttl,
                created_at=now,
                expires_at=(now + ttl * 86400) if ttl > 0 else 0.0)
            import json as _json
            if self._port is not None:
                self._port.tables["saved_searches"].put({
                    "id": s.id, "domain": s.domain, "query": s.query,
                    "filters_json": _json.dumps(s.filters),
                    "cadence_s": s.cadence_s, "ttl_days": s.ttl_days,
                    "created_at": s.created_at, "expires_at": s.expires_at,
                    "last_run": s.last_run, "match_count": s.match_count,
                    "active": 1, "snooze_until": s.snooze_until,
                    "digest_at": s.digest_at})
                return s
            if self._db is None:
                return s
            self._db.execute(
                """INSERT INTO saved_searches
                   (id, domain, query, filters_json, cadence_s, ttl_days,
                    created_at, expires_at, last_run, match_count, active,
                    snooze_until, digest_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (s.id, s.domain, s.query, _json.dumps(s.filters),
                 s.cadence_s, s.ttl_days, s.created_at, s.expires_at,
                 s.last_run, s.match_count, 1, s.snooze_until,
                 s.digest_at))
            self._db.commit()
            return s
        except Exception:  # noqa: BLE001
            _log.debug("saved_search create failed", exc_info=True)
            return None

    def get(self, search_id: str) -> SavedSearch | None:
        try:
            if self._port is not None:
                row = self._port.tables["saved_searches"].get(search_id)
                return _row_to_search(row) if row else None
            if self._db is None:
                return None
            row = self._db.execute(
                "SELECT * FROM saved_searches WHERE id = ?",
                (search_id,)).fetchone()
            return _row_to_search(row) if row else None
        except Exception as exc:  # noqa: BLE001
            record_failure("saved_search.get", exc)
            return None

    def list(self, *, active_only: bool = True,
             include_expired: bool = False) -> list[SavedSearch]:
        try:
            if self._port is not None:
                rows = self._port.tables["saved_searches"].all()
                rows.sort(key=lambda r: (-(r["created_at"] or 0),
                                         r["id"]))
            elif self._db is None:
                return []
            else:
                rows = self._db.execute(
                    "SELECT * FROM saved_searches ORDER BY created_at DESC"
                ).fetchall()
            out = [_row_to_search(r) for r in rows]
            now = time.time()
            if active_only:
                out = [s for s in out if s.active]
            if not include_expired:
                out = [s for s in out
                       if not (s.expires_at and now >= s.expires_at)]
            return out
        except Exception as exc:  # noqa: BLE001
            record_failure("saved_search.list", exc)
            return []

    def remove(self, search_id: str) -> bool:
        """Delete a search and its seen keys. True when it existed."""
        try:
            if self._port is not None:
                existed = self._port.tables["saved_searches"].delete(
                    search_id)
                seen = self._port.tables["seen_matches"]
                for r in seen.all():
                    if r["search_id"] == search_id:
                        seen.delete(_seen_key(search_id, r["dedup_key"]))
                return existed
            if self._db is None:
                return False
            cur = self._db.execute(
                "DELETE FROM saved_searches WHERE id = ?", (search_id,))
            self._db.execute(
                "DELETE FROM seen_matches WHERE search_id = ?", (search_id,))
            self._db.commit()
            return (cur.rowcount or 0) > 0
        except Exception as exc:  # noqa: BLE001
            record_failure("saved_search.remove", exc)
            return False

    def purge_expired(self, now: float | None = None) -> int:
        """Delete expired searches (stale-demand hygiene). Returns count."""
        try:
            if self._port is not None:
                now = now if now is not None else time.time()
                ids = [r["id"]
                       for r in self._port.tables["saved_searches"].all()
                       if r["expires_at"]
                       and r["expires_at"] <= now]
                for sid in ids:
                    self.remove(sid)
                return len(ids)
            if self._db is None:
                return 0
            now = now if now is not None else time.time()
            ids = [r["id"] for r in self._db.execute(
                "SELECT id FROM saved_searches "
                "WHERE expires_at > 0 AND expires_at <= ?",
                (now,)).fetchall()]
            for sid in ids:
                self.remove(sid)
            return len(ids)
        except Exception as exc:  # noqa: BLE001
            record_failure("saved_search.purge_expired", exc)
            return 0

    def mark_run(self, search_id: str, new_matches: int,
                 now: float | None = None) -> None:
        try:
            if self._port is not None:
                now = now if now is not None else time.time()
                table = self._port.tables["saved_searches"]
                if table.get(search_id) is not None:
                    table.update(search_id, {"last_run": now})
                    table.inc(search_id, "match_count",
                              max(0, int(new_matches)))
                return
            if self._db is None:
                return
            now = now if now is not None else time.time()
            self._db.execute(
                "UPDATE saved_searches SET last_run = ?, "
                "match_count = match_count + ? WHERE id = ?",
                (now, max(0, int(new_matches)), search_id))
            self._db.commit()
        except Exception:  # noqa: BLE001
            _log.debug("saved_search mark_run failed", exc_info=True)

    # — dedup —

    def seen(self, search_id: str, dedup_key: str) -> bool:
        try:
            if (self._db is None and self._port is None) or not dedup_key:
                return False
            if self._port is not None:
                return self._port.tables["seen_matches"].get(
                    _seen_key(search_id, dedup_key)) is not None
            return self._db.execute(
                "SELECT 1 FROM seen_matches WHERE search_id = ? "
                "AND dedup_key = ?", (search_id, dedup_key)).fetchone() \
                is not None
        except Exception as exc:  # noqa: BLE001
            record_failure("saved_search.seen", exc)
            return False

    def mark_seen(self, search_id: str, dedup_key: str,
                  now: float | None = None) -> None:
        try:
            if (self._db is None and self._port is None) or not dedup_key:
                return
            now = now if now is not None else time.time()
            if self._port is not None:
                self._port.tables["seen_matches"].insert_ignore({
                    "search_id": search_id, "dedup_key": dedup_key,
                    "found_at": now})
                return
            self._db.execute(
                "INSERT OR IGNORE INTO seen_matches VALUES (?, ?, ?)",
                (search_id, dedup_key, now))
            self._db.commit()
        except Exception:  # noqa: BLE001
            _log.debug("saved_search mark_seen failed", exc_info=True)

    # — snooze + digest —

    def snooze(self, search_id: str, hours: float,
               now: float | None = None) -> bool:
        """Snooze a watch for ``hours`` (Jiji pattern). True when it existed."""
        try:
            if self._port is not None:
                now = now if now is not None else time.time()
                table = self._port.tables["saved_searches"]
                if table.get(search_id) is None:
                    return False
                return table.update(search_id, {
                    "snooze_until": now + max(0.0, float(hours)) * 3600})
            if self._db is None:
                return False
            now = now if now is not None else time.time()
            cur = self._db.execute(
                "UPDATE saved_searches SET snooze_until = ? WHERE id = ?",
                (now + max(0.0, float(hours)) * 3600, search_id))
            self._db.commit()
            return (cur.rowcount or 0) > 0
        except Exception as exc:  # noqa: BLE001
            record_failure("saved_search.snooze", exc)
            return False

    def unsnooze(self, search_id: str) -> bool:
        try:
            if self._port is not None:
                table = self._port.tables["saved_searches"]
                if table.get(search_id) is None:
                    return False
                return table.update(search_id, {"snooze_until": 0})
            if self._db is None:
                return False
            cur = self._db.execute(
                "UPDATE saved_searches SET snooze_until = 0 WHERE id = ?",
                (search_id,))
            self._db.commit()
            return (cur.rowcount or 0) > 0
        except Exception as exc:  # noqa: BLE001
            record_failure("saved_search.unsnooze", exc)
            return False

    def set_digest_at(self, search_id: str, digest_at: str) -> bool:
        """Set digest mode: ``"HH:MM"`` queues matches for one daily push;
        ``""`` restores instant pushes. True when the search existed."""
        try:
            if self._db is None and self._port is None:
                return False
            digest_at = (digest_at or "").strip()
            if digest_at and not re.fullmatch(r"\d{1,2}:\d{2}", digest_at):
                return False
            if digest_at:
                hh, mm = (int(x) for x in digest_at.split(":"))
                if hh > 23 or mm > 59:
                    return False
                digest_at = f"{hh:02d}:{mm:02d}"
            if self._port is not None:
                table = self._port.tables["saved_searches"]
                if table.get(search_id) is None:
                    return False
                return table.update(search_id, {"digest_at": digest_at})
            cur = self._db.execute(
                "UPDATE saved_searches SET digest_at = ? WHERE id = ?",
                (digest_at, search_id))
            self._db.commit()
            return (cur.rowcount or 0) > 0
        except Exception as exc:  # noqa: BLE001
            record_failure("saved_search.set_digest_at", exc)
            return False

    def queue_digest(self, m: Match) -> None:
        """Hold one match for the digest_at batch."""
        try:
            if self._port is not None:
                seq = self._port.next_id("pending_digest")
                self._port.put_raw("pending_digest", str(seq), {
                    "seq": seq, "search_id": m.search_id,
                    "queued_at": m.found_at or time.time(),
                    "title": m.title, "price_kobo": m.price_kobo,
                    "area": m.area, "address": m.address,
                    "beds": m.beds, "url": m.url})
                return
            if self._db is None:
                return
            self._db.execute(
                "INSERT INTO pending_digest (search_id, queued_at, title, "
                "price_kobo, area, address, beds, url) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (m.search_id, m.found_at or time.time(), m.title,
                 m.price_kobo, m.area, m.address, m.beds, m.url))
            self._db.commit()
        except Exception:  # noqa: BLE001
            _log.debug("saved_search queue_digest failed", exc_info=True)

    def pending_digest_count(self, search_id: str) -> int:
        try:
            if self._port is not None:
                return len(self._port.find_raw(
                    "pending_digest", {"search_id": search_id}))
            if self._db is None:
                return 0
            row = self._db.execute(
                "SELECT COUNT(*) AS n FROM pending_digest WHERE search_id = ?",
                (search_id,)).fetchone()
            return int(row["n"]) if row else 0
        except Exception as exc:  # noqa: BLE001
            record_failure("saved_search.pending_digest_count", exc)
            return 0

    def take_digest(self, search_id: str) -> list[Match]:
        """Atomically take (and clear) queued digest matches."""
        try:
            if self._port is not None:
                docs = self._port.find_raw(
                    "pending_digest", {"search_id": search_id})
                docs.sort(key=lambda d: int(d["seq"]))
                out = [Match(
                    search_id=d["search_id"], title=d["title"] or "",
                    price_kobo=int(d["price_kobo"] or 0),
                    area=d["area"] or "", address=d["address"] or "",
                    beds=d["beds"] or "", url=d["url"] or "",
                    found_at=float(d["queued_at"] or 0)) for d in docs]
                collection = f"{self._port.store_name}__pending_digest"
                for d in docs:
                    self._port.store.delete(collection, str(d["seq"]))
                return out
            if self._db is None:
                return []
            rows = self._db.execute(
                "SELECT * FROM pending_digest WHERE search_id = ? "
                "ORDER BY seq ASC", (search_id,)).fetchall()
            out = [Match(
                search_id=r["search_id"], title=r["title"] or "",
                price_kobo=int(r["price_kobo"] or 0), area=r["area"] or "",
                address=r["address"] or "", beds=r["beds"] or "",
                url=r["url"] or "", found_at=float(r["queued_at"] or 0))
                for r in rows]
            self._db.execute(
                "DELETE FROM pending_digest WHERE search_id = ?",
                (search_id,))
            self._db.commit()
            return out
        except Exception as exc:  # noqa: BLE001
            record_failure("saved_search.take_digest", exc)
            return []


def _canon_domain(domain: str) -> str | None:
    d = (domain or "").strip().lower()
    if d in DOMAINS:
        return d
    return _DOMAIN_ALIASES.get(d)


def _row_to_search(row: sqlite3.Row) -> SavedSearch:
    import json as _json
    try:
        filters = _json.loads(row["filters_json"] or "{}")
    except Exception as exc:  # noqa: BLE001
        record_failure("saved_search._row_to_search", exc)
        filters = {}
    def _col(name: str, default: Any = "") -> Any:
        try:
            return row[name]
        except (KeyError, IndexError):
            return default

    return SavedSearch(
        id=row["id"], domain=row["domain"] or "property",
        query=row["query"] or "", filters=filters,
        cadence_s=int(row["cadence_s"] or 21600),
        ttl_days=int(row["ttl_days"] or DEFAULT_TTL_DAYS),
        created_at=float(row["created_at"] or 0),
        expires_at=float(row["expires_at"] or 0),
        last_run=float(row["last_run"] or 0),
        match_count=int(row["match_count"] or 0),
        active=bool(row["active"]),
        snooze_until=float(_col("snooze_until", 0) or 0),
        digest_at=str(_col("digest_at", "") or ""))


# ── matcher registry ────────────────────────────────────────────────

#: matcher(domain, query, filters) -> [listing dicts].  Listing dict keys:
#: title, price_kobo, area, address, beds, url, photo_bytes (optional).
MatcherFn = Callable[[str, str, dict[str, Any]], list[dict[str, Any]]]

_matchers: dict[str, MatcherFn] = {}
_custom_matchers: set[str] = set()
_injected_search = False  # default matcher built over an injected search_fn


def register_matcher(domain: str, fn: MatcherFn) -> bool:
    """Register a listing-source matcher for a domain. Never raises.

    A custom matcher always wins over the built-in web-search matcher
    (install_default_matchers never overwrites a custom one).
    """
    try:
        d = _canon_domain(domain)
        if d is None or not callable(fn):
            return False
        _matchers[d] = fn
        _custom_matchers.add(d)
        return True
    except Exception:  # noqa: BLE001
        return False


def get_matcher(domain: str) -> MatcherFn | None:
    return _matchers.get(_canon_domain(domain) or "")


# ── built-in matchers: the real web-search spine ─────────────────────
#
# Census verdict: there is no property/gig/flight listing backend in the
# system (property/ is scam/passport analysis, careers/ is a store,
# travel/ is itinerary/watchers over other seams).  The real search
# surface that exists is nomorals.search (federated spine over six web
# backends: SearXNG + ddgs keyless, Tavily/Serper/Exa/Brave keyed).
# These matchers run the watch query through that spine, restricted to
# the web sources, and map hits into listing dicts (price/beds parsed
# from title+snippet).  When NO web backend is configured the matcher
# raises with the probe reasons and /watch refuses to create a decoy
# watch — honest, never silently alert-less.

_DOMAIN_QUERY_SUFFIX = {
    "property": "property listing rent buy",
    "gig": "freelance gig job hiring apply",
    "flight": "cheap flights fare book",
}

_PRICE_TEXT_RE = re.compile(
    r"(?:₦|NGN|N)\s*([\d][\d,]*(?:\.\d+)?)\s*([mk])?\b"
    r"|\b([\d][\d,]*(?:\.\d+)?)\s*([mk])\b\s*(?:/|per\s+)?"
    r"(?:year|annum|month|mo\b)",
    re.IGNORECASE)


def _extract_price_kobo(text: str) -> int:
    """Best-effort ₦ price from listing text → kobo (0 = none found)."""
    m = _PRICE_TEXT_RE.search(text or "")
    if not m:
        return 0
    amt_raw = m.group(1) or m.group(3) or ""
    unit = (m.group(2) or m.group(4) or "").lower()
    try:
        amt = float(amt_raw.replace(",", ""))
    except ValueError:
        return 0
    if unit == "m":
        amt *= 1_000_000
    elif unit == "k":
        amt *= 1_000
    return int(amt * 100)


def _hit_to_listing(domain: str, hit: Any,
                    filters: dict[str, Any]) -> dict[str, Any]:
    """Map one search hit (SearchResult or dict) to a listing dict."""
    if isinstance(hit, dict):
        title = str(hit.get("title") or "")
        snippet = str(hit.get("snippet") or hit.get("body") or "")
        prov = hit.get("provenance") or {}
        url = str(hit.get("url") or prov.get("url") or "")
    else:
        title = str(getattr(hit, "title", "") or "")
        snippet = str(getattr(hit, "snippet", "") or "")
        prov = getattr(hit, "provenance", None) or {}
        url = str(prov.get("url") or prov.get("link") or "")
    text = f"{title} {snippet}"
    beds_m = _BEDS_RE.search(text)
    area = str(filters.get("area") or "")
    return {
        "title": title or snippet,
        "price_kobo": _extract_price_kobo(text),
        "area": area if area and area.lower() in text.lower() else "",
        "address": snippet,
        "beds": beds_m.group(1) if beds_m else "",
        "url": url,
    }


def _make_web_matcher(context: Any = None,
                      search_fn: Callable[..., Any] | None = None
                      ) -> MatcherFn:
    """A matcher over the federated web-search spine.

    ``search_fn(query, limit) -> hits`` is injectable for tests; the
    default calls ``nomorals.search.spine.search`` restricted to the
    web sources.  Raises RuntimeError (recorded by check_search) when
    every web backend is skipped/unconfigured, so a watch with no real
    backend is loud in the failure ledger instead of a silent decoy.
    """

    def _matcher(domain: str, query: str,
                 filters: dict[str, Any]) -> list[dict[str, Any]]:
        suffix = _DOMAIN_QUERY_SUFFIX.get(domain, "")
        q = f"{query} {suffix}".strip()
        limit = _cfg.watch_search_limit()
        if search_fn is not None:
            hits = search_fn(q, limit)
            return [_hit_to_listing(domain, h, filters) for h in hits or []]
        from ..search.spine import search as _spine_search
        from ..search.web import web_source_names

        resp = _spine_search(q, sources=web_source_names(), limit=limit,
                             context=context)
        hits = list(getattr(resp, "hits", []) or [])
        if not hits:
            skipped = getattr(resp, "sources_skipped", {}) or {}
            searched = getattr(resp, "sources_searched", []) or []
            if skipped and not searched:
                raise RuntimeError(
                    "no web-search backend available for /watch "
                    f"{domain}: " + "; ".join(
                        f"{k}: {v}" for k, v in list(skipped.items())[:3]))
            return []
        return [_hit_to_listing(domain, h, filters) for h in hits]

    return _matcher


def matcher_status(domain: str | None = None) -> dict[str, Any]:
    """Honest per-domain matcher report for chat/tool surfaces."""
    try:
        from ..search.web import web_backends_configured

        backends = web_backends_configured()
    except Exception as exc:  # noqa: BLE001
        record_failure("saved_search.matcher_status", exc)
        backends = {}
    live = [name for name, ok in backends.items() if ok]
    if _injected_search:
        live = live or ["injected"]
    out: dict[str, Any] = {}
    for d in ((domain,) if domain else DOMAINS):
        canon = _canon_domain(d) or d
        if canon in _custom_matchers:
            out[canon] = {"matcher": "custom", "ready": True,
                          "detail": "custom matcher registered"}
        elif canon in _matchers:
            out[canon] = {
                "matcher": "web-search", "ready": bool(live),
                "detail": ("web backends live: " + ", ".join(live)
                           if live else
                           "no web-search backend configured (install "
                           "ddgs, set NM_SEARXNG_URL, or add a search "
                           "API key)")}
        else:
            out[canon] = {"matcher": None, "ready": bool(live),
                          "detail": "default matcher not installed yet"}
    return out


def install_default_matchers(context: Any = None,
                             search_fn: Callable[..., Any] | None = None
                             ) -> dict[str, Any]:
    """Install the web-search matcher for every domain without a custom
    matcher. Idempotent; returns matcher_status()."""
    global _injected_search
    if search_fn is None and _injected_search and _matchers:
        # A host already installed matchers over an injected search
        # function (register_saved_search); a bare re-install from a
        # chat surface must not downgrade them to the plain web spine.
        return matcher_status()
    _injected_search = search_fn is not None
    matcher = _make_web_matcher(context=context, search_fn=search_fn)
    for d in DOMAINS:
        if d not in _custom_matchers:
            _matchers[d] = matcher
    return matcher_status()


# ── filtering + dedup ───────────────────────────────────────────────

def _matches_filters(listing: dict[str, Any],
                     filters: dict[str, Any],
                     domain: str = "property") -> bool:
    """Apply beds / max-price / area filters. Best-effort, never raises.

    Property uses verbatim area substring; gig/flight treat the leftover
    as keywords (any word hits).
    """
    try:
        want_beds = filters.get("beds")
        if want_beds:
            have = str(listing.get("beds") or "")
            if str(want_beds) not in have and have not in str(want_beds):
                # numeric compare when both parse
                try:
                    if int(have) != int(want_beds):
                        return False
                except (TypeError, ValueError):
                    return False
        max_price = filters.get("max_price_kobo")
        if max_price:
            try:
                if int(listing.get("price_kobo") or 0) > int(max_price):
                    return False
            except (TypeError, ValueError):
                pass
        area = str(filters.get("area") or "").strip().lower()
        if area:
            hay = " ".join([str(listing.get("area") or ""),
                            str(listing.get("address") or ""),
                            str(listing.get("title") or "")]).lower()
            if domain == "property":
                if area not in hay:
                    return False
            else:
                words = [w for w in area.split() if len(w) > 2]
                if words and not any(w in hay for w in words):
                    return False
        return True
    except Exception as exc:  # noqa: BLE001
        record_failure("saved_search._matches_filters", exc)
        return True


def dedup_key(listing: dict[str, Any]) -> str:
    """Stable identity for a listing.

    Shared with #93: photo-hash when bytes exist, otherwise the
    normalized address (+ price) — the same photo or the same address
    is the same listing across sources.
    """
    try:
        photo = listing.get("photo_bytes") or b""
        if photo:
            return "ph:" + _photo_hash(photo)
        addr = _normalize_address(
            str(listing.get("address") or listing.get("title") or ""))
        price = int(listing.get("price_kobo") or 0)
        return f"ad:{addr}|{price}"
    except Exception as exc:  # noqa: BLE001
        record_failure("saved_search.dedup_key", exc)
        return ""


# ── checking ─────────────────────────────────────────────────────────

def check_search(store: SavedSearchStore, search: SavedSearch, *,
                 matcher: MatcherFn | None = None,
                 now: float | None = None) -> list[Match]:
    """Run one saved search: match → filter → dedup → remember.

    Never raises; returns [] when no matcher is configured, the matcher
    fails, or nothing new matched.
    """
    now = now if now is not None else time.time()
    try:
        if search is None or search.expired or not search.active:
            return []
        fn = matcher or get_matcher(search.domain)
        if fn is None:
            _log.debug("saved_search %s: no matcher for %s",
                       search.id, search.domain)
            return []
        try:
            raw = fn(search.domain, search.query, dict(search.filters)) or []
        except Exception as exc:  # noqa: BLE001 — dead source != dead watch
            record_failure(f"saved_search.matcher.{search.domain}", exc)
            _log.warning("saved_search %s matcher failed", search.id,
                         exc_info=True)
            return []
        fresh: list[Match] = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            if not _matches_filters(item, search.filters, search.domain):
                continue
            key = dedup_key(item)
            if not key or store.seen(search.id, key):
                continue
            store.mark_seen(search.id, key, now=now)
            _lim = _cfg.snippet_max_chars()
            fresh.append(Match(
                search_id=search.id, domain=search.domain,
                title=_cfg.truncate(str(item.get("title") or ""), _lim),
                price_kobo=int(item.get("price_kobo") or 0),
                area=_cfg.truncate(str(item.get("area") or ""), _lim),
                address=_cfg.truncate(str(item.get("address") or ""), _lim),
                beds=str(item.get("beds") or ""),
                url=str(item.get("url") or ""),
                dedup_key=key, found_at=now))
        store.mark_run(search.id, len(fresh), now=now)
        return fresh
    except Exception:  # noqa: BLE001
        _log.debug("saved_search check failed", exc_info=True)
        return []


def check_all(store: SavedSearchStore, *,
              matchers: dict[str, MatcherFn] | None = None,
              sender: Callable[[str], Any] | None = None,
              now: float | None = None) -> list[Match]:
    """Host entry point: purge expired, run due searches, push matches.

    ``sender(text)`` is the owner-DM push seam (mirrors #71's watcher
    seam).  Searches with ``digest_at`` set queue their matches instead
    of pushing instantly — call :func:`deliver_digests` to flush.  Never
    raises.
    """
    now = now if now is not None else time.time()
    found: list[Match] = []
    try:
        purged = store.purge_expired(now=now)
        if purged:
            _log.info("saved_search purged %d expired", purged)
        for search in store.list(active_only=True):
            if not search.due(now=now):
                continue
            matcher = (matchers or {}).get(search.domain) \
                or get_matcher(search.domain)
            for m in check_search(store, search, matcher=matcher, now=now):
                found.append(m)
                if search.digest_at:
                    store.queue_digest(m)
                    continue
                if sender is not None:
                    try:
                        sender(format_match(m))
                    except Exception:  # noqa: BLE001 — one bad send != dead run
                        _log.warning("saved_search alert send failed",
                                     exc_info=True)
        return found
    except Exception:  # noqa: BLE001
        _log.debug("saved_search check_all failed", exc_info=True)
        return found


def _digest_due(search: SavedSearch, now: float) -> bool:
    """Local time has passed today's digest_at and something is queued."""
    if not search.digest_at:
        return False
    hh, mm = (int(x) for x in search.digest_at.split(":"))
    lt = time.localtime(now)
    return (lt.tm_hour, lt.tm_min) >= (hh, mm)


def deliver_digests(store: SavedSearchStore, *,
                    sender: Callable[[str], Any] | None = None,
                    now: float | None = None) -> int:
    """Push one combined message per digest-mode search whose digest hour
    has passed.  Returns the number of digests sent.  Never raises."""
    now = now if now is not None else time.time()
    sent = 0
    try:
        for search in store.list(active_only=True):
            if not _digest_due(search, now):
                continue
            items = store.take_digest(search.id)
            if not items:
                continue
            text = format_digest(search, items)
            if sender is not None:
                try:
                    sender(text)
                except Exception:  # noqa: BLE001
                    _log.warning("saved_search digest send failed",
                                 exc_info=True)
                    continue
            sent += 1
        return sent
    except Exception:  # noqa: BLE001
        _log.debug("saved_search deliver_digests failed", exc_info=True)
        return sent


def run_saved_search_once(context: Any = None, *,
                          sender: Any = None) -> dict[str, Any]:
    """One saved-search sweep: due searches checked with the
    registered matchers, matches + due digests delivered via
    ``sender`` when given, always returned as alert texts."""
    store = SavedSearchStore()
    texts: list[str] = []

    def _send(text: str) -> None:
        texts.append(text)
        if sender is not None:
            sender(text)

    matches = check_all(store, sender=_send)
    digests = deliver_digests(store, sender=_send)
    return {"ok": True, "alerts": texts, "count": len(texts),
            "matches": len(matches), "digests": digests}


def ensure_schedule(scheduler: Any) -> bool:
    """Register the hourly saved-search cron on the canonical agent
    scheduler (boot-wired); async path kept for that stack.

    Uses ``list_cron_jobs()`` (the scheduler's actual API — the old
    ``list_jobs()`` call never existed there, so this always failed)
    and ``schedule_cron(task_id, cron_expr, action, parameters)``.
    Returns True when a job was (or is already) registered.  The host
    must also register the action handler — see
    :func:`register_saved_search`, which does both.
    """
    try:
        from ..scheduler.ensure import ensure_job, is_canonical_scheduler

        if is_canonical_scheduler(scheduler):
            ensure_job(scheduler, SAVED_SEARCH_JOB,
                       f"cron {CHECK_CRON}", "tool",
                       {"tool": SAVED_SEARCH_TICK_TOOL, "args": {}},
                       routine=True)
            return True
        import asyncio

        async def _ensure() -> bool:
            try:
                jobs = await scheduler.list_cron_jobs(active_only=False)
            except Exception as exc:  # noqa: BLE001 - still try to schedule
                record_failure("saved_search.ensure_schedule", exc)
                jobs = []
            for j in jobs or []:
                if getattr(j, "action", "") == SAVED_SEARCH_ACTION or \
                        getattr(j, "task_id", "") == "saved-search-hourly":
                    return True
            try:
                await scheduler.schedule_cron(
                    task_id="saved-search-hourly",
                    cron_expr=_cfg.watch_check_cron(),
                    action=SAVED_SEARCH_ACTION,
                    parameters={},
                )
            except Exception as exc:  # noqa: BLE001
                if "exist" in str(exc).lower():
                    return True  # already registered (race / re-boot)
                record_failure("saved_search.ensure_schedule", exc)
                return False
            return True

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return bool(asyncio.run(_ensure()))
        # Inside a running loop (boot on the scheduler's own thread):
        # schedule the registration instead of refusing.
        loop.create_task(_ensure())
        return True
    except Exception as exc:  # noqa: BLE001
        record_failure("saved_search.ensure_schedule", exc)
        _log.debug("saved_search ensure_schedule failed", exc_info=True)
        return False


def register_saved_search(scheduler: Any,
                          store: SavedSearchStore | None = None,
                          sender_fn: Callable[[str], Any] | None = None,
                          *, context: Any = None,
                          search_fn: Callable[..., Any] | None = None
                          ) -> dict[str, Any]:
    """Wire /watch end-to-end on a host scheduler. THE boot call.

    Installs the default web-search matchers, registers the
    ``saved_search_check`` action handler (check_all + deliver_digests,
    pushing via ``sender_fn(text)`` — the owner-DM seam), ensures the
    cron job, and publishes store/sender on the context so
    ``control_watch`` resolves the same instances.  Returns a status
    dict; never raises.
    """
    status: dict[str, Any] = {"action": SAVED_SEARCH_ACTION,
                              "scheduled": False, "handler": False}
    try:
        store = store or _get_store(context)
        if sender_fn is None and context is not None:
            extras = getattr(context, "extras", None)
            if isinstance(extras, dict):
                sender_fn = extras.get("owner_sender")
            if sender_fn is None:
                sender_fn = getattr(context, "owner_sender", None)
        status["matchers"] = install_default_matchers(
            context=context, search_fn=search_fn)

        async def _handler(**_params: Any) -> dict[str, Any]:
            import asyncio

            def _sweep() -> dict[str, Any]:
                found = check_all(store, sender=sender_fn)
                digests = deliver_digests(store, sender=sender_fn)
                return {"matches": len(found), "digests": digests}

            # Web search blocks; keep it off the scheduler loop.
            return await asyncio.to_thread(_sweep)

        if scheduler is not None:
            # The action handler is a legacy-scheduler seam only: the
            # canonical engine fires the __saved_search_tick__ tool job
            # instead (ensure_schedule's canonical branch), and the
            # canonical Scheduler has no register_action.
            if hasattr(scheduler, "register_action"):
                scheduler.register_action(SAVED_SEARCH_ACTION, _handler)
                status["handler"] = True
            status["scheduled"] = ensure_schedule(scheduler)
        if context is not None:
            extras = getattr(context, "extras", None)
            if isinstance(extras, dict):
                extras["saved_search_store"] = store
                if sender_fn is not None:
                    extras["owner_sender"] = sender_fn
            try:
                context.saved_search_store = store
                if sender_fn is not None:
                    context.owner_sender = sender_fn
            except Exception:  # noqa: BLE001 - exotic context
                pass
        status["store"] = store
        return status
    except Exception as exc:  # noqa: BLE001 - boot must never break
        record_failure("saved_search.register_saved_search", exc)
        _log.warning("register_saved_search failed", exc_info=True)
        status["error"] = f"{type(exc).__name__}: {exc}"
        return status


# ── formatting ───────────────────────────────────────────────────────

def _short_kobo(kobo: int) -> str:
    try:
        n = int(kobo or 0)
    except (TypeError, ValueError):
        return "?"
    if n <= 0:
        return "?"
    if n % 100 == 0:
        amt = n // 100
        if amt >= 1_000_000:
            m = amt / 1_000_000
            return f"₦{m:g}m"
        if amt >= 1_000:
            k = amt / 1_000
            return f"₦{k:g}k"
        return f"₦{amt:,}"
    return f"₦{n / 100:,.0f}"


def format_match(m: Match) -> str:
    """Owner-DM push text for one new match."""
    bits = []
    if m.beds:
        bits.append(f"{m.beds}-bed")
    where = m.area or (m.address or "")
    if where:
        bits.append(f"in {where}")
    head = " ".join(bits) or m.title or "new listing"
    price = _short_kobo(m.price_kobo)
    line = f"🏠 New match: {head} — {price}"
    if m.title and m.title not in head:
        line += f"\n{m.title}"
    if m.url:
        line += f"\n{m.url}"
    return line


def format_digest(s: SavedSearch, items: list[Match]) -> str:
    """One combined owner-DM message for a batch of queued matches."""
    head = f"📦 Watch digest: {len(items)} new match(es)"
    f = s.filters
    bits = [s.domain]
    if f.get("beds"):
        bits.append(f"{f['beds']}bed")
    if f.get("area"):
        bits.append(str(f["area"]))
    lines = [head + f" ({' '.join(bits)})"]
    _max_lines = _cfg.watch_digest_max_lines()  # 0 = all (default)
    shown = items[:_max_lines] if _max_lines > 0 else items
    for m in shown:
        where = m.area or (m.address or "")
        tag = f"{m.beds}-bed " if m.beds else ""
        lines.append(f"• {tag}{m.title or 'listing'} — "
                     f"{_short_kobo(m.price_kobo)}"
                     + (f" · {where}" if where else ""))
        if m.url:
            lines.append(f"  {m.url}")
    if len(shown) < len(items):
        lines.append(f"… and {len(items) - len(shown)} more")
    return "\n".join(lines)


def format_search(s: SavedSearch) -> str:
    """One-line summary of a saved search for /watch list."""
    f = s.filters
    bits = [s.domain]
    if f.get("beds"):
        bits.append(f"{f['beds']}bed")
    if f.get("area"):
        bits.append(str(f["area"]))
    if f.get("max_price_kobo"):
        bits.append(f"under {_short_kobo(f['max_price_kobo'])}")
    days_left = max(0, int((s.expires_at - time.time()) / 86400)) \
        if s.expires_at else 0
    extra = ""
    if s.snoozed:
        extra += ", 😴 snoozed till " + time.strftime(
            "%m-%d %H:%M", time.localtime(s.snooze_until))
    if s.digest_at:
        extra += f", 📦 digest at {s.digest_at}"
    expiry = f"expires in {days_left}d" if s.expires_at else "never expires"
    return (f"• `{s.id}` {' '.join(bits)} — every "
            f"{_fmt_cadence(s.cadence_s)}, {s.match_count} match(es), "
            f"{expiry}{extra}")


def _fmt_cadence(seconds: int) -> str:
    if not seconds:
        return "sweep"
    if seconds % 86400 == 0:
        return f"{seconds // 86400}d"
    if seconds % 3600 == 0:
        return f"{seconds // 3600}h"
    return f"{seconds // 60}m"


# ── NL parsing ───────────────────────────────────────────────────────

_PRICE_RE = re.compile(
    r"(?:under|max|below)\s*[₦]?\s*([\d.,]+)\s*([mk])?\b", re.IGNORECASE)
_BEDS_RE = re.compile(r"\b(\d+)\s*-?\s*bed(?:room)?s?\b", re.IGNORECASE)
_TTL_RE = re.compile(r"\bfor\s+(\d+)\s*days?\b", re.IGNORECASE)
_FILLER = {"in", "a", "the", "for", "flat", "apartment", "house", "rent",
           "rental", "to", "me", "please", "pls"}


def _parse_price_kobo(text: str) -> int:
    """'under 1.5m' → 150000000 kobo. 0 when unparsable."""
    m = _PRICE_RE.search(text or "")
    if not m:
        return 0
    try:
        amt = float(m.group(1).replace(",", ""))
    except ValueError:
        return 0
    unit = (m.group(2) or "").lower()
    if unit == "m":
        amt *= 1_000_000
    elif unit == "k":
        amt *= 1_000
    return int(amt * 100)


def parse_watch(text: str) -> dict[str, Any] | None:
    """Parse '/watch 2bed Yaba under 1.5m for 14 days' → search spec.

    Returns ``{domain, query, filters, ttl_days}`` or None when there is
    nothing watchable.  Never raises.
    """
    try:
        raw = (text or "").strip()
        if not raw:
            return None
        words = raw.split()
        domain = "property"
        first = words[0].lower()
        canon = _canon_domain(first)
        if canon is not None and len(words) > 1:
            domain, words = canon, words[1:]
        body = " ".join(words)

        filters: dict[str, Any] = {}
        m = _BEDS_RE.search(body)
        if m:
            filters["beds"] = m.group(1)
        price_kobo = _parse_price_kobo(body)
        if price_kobo > 0:
            filters["max_price_kobo"] = price_kobo
        ttl = _cfg.watch_ttl_days()
        ttl_exact = False
        m = _TTL_RE.search(body)
        if m:
            ttl = int(m.group(1))  # exact: owner typed it (0 = forever)
            ttl_exact = True
        elif re.search(r"\bforever\b", body, re.IGNORECASE):
            ttl = 0
            ttl_exact = True
        cadence = None
        cm = re.search(r"\bevery\s+(\d+\s*[smhd])\b", body,
                       re.IGNORECASE)
        if cm:
            cadence = cm.group(1).replace(" ", "")

        # area = leftover words after stripping matched phrases + filler
        clean = _BEDS_RE.sub(" ", body)
        clean = _PRICE_RE.sub(" ", clean)
        clean = _TTL_RE.sub(" ", clean)
        clean = re.sub(r"\bevery\s+\d+\s*[smhd]\b", " ", clean,
                       flags=re.IGNORECASE)
        clean = re.sub(r"\bforever\b", " ", clean, flags=re.IGNORECASE)
        area_words: list[str] = []
        for w in clean.split():
            wl = w.lower().strip(",.")
            if not wl or wl in _FILLER:
                continue
            if re.fullmatch(r"[\d.,₦mk]+", wl):
                continue
            area_words.append(w.strip(",."))
        area = re.sub(r"\s+", " ", " ".join(area_words)).strip()
        if area:
            filters["area"] = area

        if not filters and not body:
            return None
        return {"domain": domain, "query": raw,
                "filters": filters, "ttl_days": ttl,
                "ttl_exact": ttl_exact, "cadence": cadence}
    except Exception:  # noqa: BLE001
        return None


# ── chat ─────────────────────────────────────────────────────────────

def _usage() -> str:
    return ("🔎 𝗪𝗔𝗧𝗖𝗛 — persistent match alerts (web-search backed).\n"
            "Each command copies on its own:\n"
            "`/watch 2bed Yaba under 1.5m`\n"
            "`/watch 2bed Yaba under 1.5m for 30 days every 1h`\n"
            "`/watch gig python developer remote forever`\n"
            "`/watch flight Lagos to London under 900k`\n"
            "`/watch list`\n"
            "`/watch stop <id>`\n"
            "`/watch snooze <id> <hours>`\n"
            "`/watch unsnooze <id>`\n"
            "`/watch digest <id> HH:MM`\n"
            "`/watch digest <id> off`\n"
            "`/watch check`\n"
            "`/watch status`\n"
            "Owner only. Default expiry "
            f"{_cfg.watch_ttl_days() or 'never'}"
            f"{'d' if _cfg.watch_ttl_days() else ''} — say `forever` or "
            "`for <N> days` for any span.")


def _get_store(context: Any = None) -> SavedSearchStore:
    if context is not None:
        extras = getattr(context, "extras", None)
        if isinstance(extras, dict):
            store = extras.get("saved_search_store")
            if isinstance(store, SavedSearchStore):
                return store
        store = getattr(context, "saved_search_store", None)
        if isinstance(store, SavedSearchStore):
            return store
    return SavedSearchStore()


def _get_sender(context: Any = None) -> Callable[[str], Any] | None:
    if context is None:
        return None
    extras = getattr(context, "extras", None)
    if isinstance(extras, dict) and callable(extras.get("owner_sender")):
        return extras["owner_sender"]
    sender = getattr(context, "owner_sender", None)
    return sender if callable(sender) else None


def control_watch(tail: str, context: Any = None, chat: Any = None,
                  **kwargs: Any) -> str:
    """Chat entry: /watch. Owner-only (enforced at dispatch)."""
    try:
        tail = (tail or "").strip()
        store = _get_store(context)
        if not tail or tail.lower() in ("help", "?"):
            return _usage()
        low = tail.lower()
        if low == "list":
            watches = store.list(active_only=True)
            if not watches:
                return "no active watches. /watch 2bed Yaba under 1.5m"
            return "🔎 active watches:\n" + "\n".join(
                format_search(s) for s in watches)
        if low.startswith("stop "):
            sid = tail[5:].strip()
            if store.remove(sid):
                return f"stopped watch `{sid}`."
            return f"no watch `{sid}` — /watch list"
        if low.startswith("snooze "):
            parts = tail[7:].split()
            if len(parts) != 2:
                return "usage: /watch snooze <id> <hours>"
            sid, hours = parts
            try:
                h = float(hours)
            except ValueError:
                return "usage: /watch snooze <id> <hours>"
            if store.snooze(sid, h):
                return f"😴 snoozed watch `{sid}` for {h:g}h."
            return f"no watch `{sid}` — /watch list"
        if low == "unsnooze" or low.startswith("unsnooze "):
            sid = tail[8:].strip()
            if store.unsnooze(sid):
                return f"woke up watch `{sid}`."
            return f"no watch `{sid}` — /watch list"
        if low.startswith("digest "):
            parts = tail[7:].split()
            if len(parts) != 2:
                return "usage: /watch digest <id> HH:MM|off"
            sid, when = parts
            when = "" if when.lower() == "off" else when
            if store.set_digest_at(sid, when):
                return (f"📦 watch `{sid}` will batch matches daily at "
                        f"{when}." if when else
                        f"watch `{sid}` back to instant pushes.")
            return f"no watch `{sid}` (or bad HH:MM) — /watch list"
        if low == "status":
            install_default_matchers(context=context)
            lines = ["🔎 watch status:"]
            for d, info in matcher_status().items():
                mark = "🟢" if info["ready"] else "🔴"
                lines.append(f"{mark} {d}: {info['matcher']} — "
                             f"{info['detail']}")
            lines.append(f"{len(store.list(active_only=True))} active "
                         "watch(es)")
            lines.append("`/watch list`")
            return "\n".join(lines)
        if low.startswith("check"):
            # manual sweep (owner): run due watches now
            install_default_matchers(context=context)
            sender = _get_sender(context)
            found = check_all(store, sender=sender)
            digests = deliver_digests(store, sender=sender)
            if not found and not digests:
                return "swept due watches — no new matches."
            return (f"swept — {len(found)} new match(es), "
                    f"{digests} digest(s) pushed.")
        spec = parse_watch(tail)
        if spec is None:
            return _usage()
        # Honest gate: the domain HAS a real backend (web-search
        # spine); if none is configured right now the watch is still
        # created but loudly flagged — it starts alerting the moment
        # a backend is configured, and sweeps record the failure in
        # the ledger meanwhile.  Never a silent decoy.
        install_default_matchers(context=context)
        info = matcher_status(spec["domain"])[spec["domain"]]
        backend_warning = ""
        if not info["ready"]:
            backend_warning = (
                f"\n⚠️ NOT alerting yet — {info['detail']}. "
                "This watch activates as soon as a backend is "
                "configured.\n`/watch status`")
        s = store.create(spec["domain"], spec["query"],
                         spec["filters"], cadence=spec.get("cadence"),
                         ttl_days=spec["ttl_days"],
                         exact_ttl=bool(spec.get("ttl_exact")))
        if s is None:
            return "couldn't create that watch — try /watch help"
        f = s.filters
        desc = []
        if f.get("beds"):
            desc.append(f"{f['beds']}-bed")
        if f.get("area"):
            desc.append(str(f["area"]))
        if f.get("max_price_kobo"):
            desc.append(f"under {_short_kobo(f['max_price_kobo'])}")
        what = " ".join(desc) or s.query
        expiry = (f"expires in {s.ttl_days}d" if s.ttl_days
                  else "never expires")
        return (f"🔎 watching: {what} ({s.domain}) — I'll ping you the "
                f"moment a match lands. `{s.id}`, {expiry}, every "
                f"{_fmt_cadence(s.cadence_s)}.\n"
                f"`/watch stop {s.id}`\n"
                f"`/watch check`{backend_warning}")
    except Exception:  # noqa: BLE001
        _log.warning("watch failed", exc_info=True)
        return "watch failed — try /watch help"


def register(registry: Any) -> None:
    """Brain-tool hook: register the ``saved_watch`` tool (organ pattern).

    The old version called ``registry.register(name, fn, description)``
    positionally with an empty capability — the registry's register is
    a decorator factory taking keyword description/capability/
    parameters, so that call could never work.  This registers a real
    action-dispatched tool over the same store/matchers as /watch.
    """
    from ..core.policy import Capability

    context = getattr(registry, "context", None)

    @registry.register(
        "saved_watch",
        description=(
            "Persistent match alerts (/watch): saved searches over "
            "property/gig/flight that push the moment a new listing "
            "matches. action=list|create|stop|snooze|unsnooze|digest|"
            "check|status. create takes query text like "
            "'2bed Yaba under 1.5m for 30 days every 1h' (domain "
            "prefix gig/flight optional). Refuses honestly when no "
            "search backend is configured."),
        capability=Capability.DB_WRITE,
        result_protocol="dict_ok",
        parameters={
            "action": "str — list|create|stop|snooze|unsnooze|digest|check|status",
            "query": "str (optional) — watch text for create",
            "id": "str (optional) — watch id",
            "hours": "float (optional) — snooze hours",
            "digest_at": "str (optional) — HH:MM or off",
        },
    )
    def watch(action: str = "list", *, query: str = "", id: str = "",
              hours: float = 0.0, digest_at: str = "") -> dict[str, Any]:
        store = _get_store(context)
        act = (action or "list").strip().lower()
        try:
            if act == "status":
                install_default_matchers(context=context)
                return {"ok": True, "matchers": matcher_status(),
                        "active": len(store.list(active_only=True))}
            if act == "list":
                return {"ok": True, "watches": [
                    {"id": w.id, "domain": w.domain, "query": w.query,
                     "filters": w.filters, "cadence_s": w.cadence_s,
                     "ttl_days": w.ttl_days, "expires_at": w.expires_at,
                     "match_count": w.match_count,
                     "digest_at": w.digest_at}
                    for w in store.list(active_only=True)]}
            if act == "create":
                spec = parse_watch(query)
                if spec is None:
                    return {"ok": False, "error": "nothing watchable in query"}
                install_default_matchers(context=context)
                info = matcher_status(spec["domain"])[spec["domain"]]
                w = store.create(
                    spec["domain"], spec["query"], spec["filters"],
                    cadence=spec.get("cadence"),
                    ttl_days=spec["ttl_days"],
                    exact_ttl=bool(spec.get("ttl_exact")))
                if w is None:
                    return {"ok": False, "error": "create failed"}
                out = {"ok": True, "id": w.id, "domain": w.domain,
                       "expires_at": w.expires_at,
                       "cadence_s": w.cadence_s,
                       "backend_ready": bool(info["ready"])}
                if not info["ready"]:
                    out["warning"] = (
                        f"not alerting yet: {info['detail']}")
                return out
            if act == "stop":
                return {"ok": store.remove(id), "id": id}
            if act == "snooze":
                return {"ok": store.snooze(id, hours), "id": id}
            if act == "unsnooze":
                return {"ok": store.unsnooze(id), "id": id}
            if act == "digest":
                when = "" if digest_at.lower() == "off" else digest_at
                return {"ok": store.set_digest_at(id, when), "id": id}
            if act == "check":
                install_default_matchers(context=context)
                sender = _get_sender(context)
                found = check_all(store, sender=sender)
                digests = deliver_digests(store, sender=sender)
                return {"ok": True, "matches": len(found),
                        "digests": digests}
            return {"ok": False, "error": f"unknown watch action {act!r}"}
        except Exception as exc:  # noqa: BLE001
            record_failure("saved_search.watch_tool", exc)
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
