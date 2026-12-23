"""The dedicated database agent.

Every other agent and worker writes TO this agent; the agent handles the
writing itself, through the write agents underneath it
(:class:`nomorals.storage.db.Database` / ``_WriteAgents``).

The write agents are real and have been real for a while — every write
drops into the agent's space and one of its own sub-agents claims and
applies it directly, with a statement watchdog, poison rollback, and
an idle-transaction reaper. What never existed was an *agent* over them:
no lifecycle, no supervision, no identity, no one to notice the agents
had died and say so loudly. That is this module.

The agent owns the main :class:`Database` plus one funneled ``Database``
per path handed to :meth:`DbAgent.database_for` (each with its own write
agents, all supervised). A background supervisor thread polls agents
liveness about once a second; on dead agents it calls
``db.restart_write_agents()`` EXPLICITLY, logs loudly, and records the
event — never silently, never half-applied. The 5-minute WatchLoop
(``nomorals/agents/watcher.py``) stays as a second, slower supervisor;
``restart_write_agents()`` returns False when the agents are alive, so a
double heal is a no-op.

Callers never queue or block on the agent: ``submit`` is fire-and-forget
(the agents' space is the hand-off) and ``execute`` is bounded by the
agents' own 30s lock timeout. A restart loses any transaction open
across it — the next routed call raises naming the lost transaction
(generation check in ``storage.db``); the agent does not paper over that.

The collection inbox (``DbAgent.drop``) is the space where agents drop
messy writings with their identity: the agent tags ownership on every
item, arranges it (schema-checked, mapped to the right table + columns),
and writes it itself through the write agents. The drop returns at once.
Arranging runs on one of two rungs, picked by the profile runtime
(``core.profile`` + ``agents.runtime_profile`` — the same envelope math
that sizes every other pool in the repo): on a capable workstation/pc a
batch drop fans the arranging out to subordinate arranger agents
(``Agent.spawn`` + a thread pool, the fanout.py shape); everywhere else
— termux, vps, embedded, and every single-item drop — it runs the light
inline rung. Both rungs give the same rows, the same owners, the same
dead letters: only the DbAgent calls ``submit``, only the DbAgent owns
the result, and a payload that cannot be arranged is dead-lettered with
owner + reason, never dropped silently, never faked as written.
"""

from __future__ import annotations

import json
import re
import threading
import time
from collections.abc import Iterator
from concurrent.futures import as_completed
from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from typing import Any

from ..core.errors import TaskCancelled
from ..core.ids import new_id
from ..core.limits import register_cap, trim_inplace
from ..core.logging_setup import get_logger
from ..core.policy import Capability
from ..core.profile import (
    EnvironmentProfile,
    detect_profile,
    resolve_profile,
)
from ..storage.db import Database, open_database
from ..storage.hashchain import CHAINED_TABLES, chain_lock, link_arranged
from ..storage.hashchain import note_write_outcome as _chain_note_outcome
from ..storage.hashchain import reset_head as _chain_reset_head
from .base import Agent
from .failures import record_failure
from .runtime_profile import workers_for

__all__ = [
    "DbAgent",
    "get_db_agent",
    "set_db_agent",
    "start_db_agent",
    "stop_db_agent",
]

_log = get_logger(__name__)

#: How often the supervisor thread polls write-agents liveness.
DEFAULT_POLL_S = 1.0

#: Cap on recorded restart events kept in memory (a restart storm must
#: not grow the list without bound — the count keeps the total).
#: Registered cap (slice 27); 0 = keep every restart event.
_MAX_RESTART_EVENTS = register_cap(
    "NM_AGENTS_DB_AGENT_MAX_RESTART_EVENTS",
    200,
    area="agents",
    what="most restart events kept in the db-agent memory list (0 = unlimited)",
)

#: Process-global publication, mirroring the ambient-document-store
#: pattern (agents/context.py): the composition root starts the agent
#: once at boot and every other organ reaches it from here.
_agent_lock = threading.Lock()
_published_agent: DbAgent | None = None


# ── collection inbox ─────────────────────────────────────────────────────
#
# Agents drop messy writings with their identity; the agent arranges them
# and writes them itself. Arranging is PURE — a function of (owner,
# payload, schema snapshot) — so both rungs (inline in the calling
# thread, fanned out to subordinate arranger agents on capable hosts)
# run the same code and give the same rows. Only the DbAgent calls
# ``submit``; only the DbAgent owns the result.

#: Durable journal for owner attribution: one row per dropped writing,
#: accepted or dead. Created lazily on the main database on first drop.
_INBOX_JOURNAL_DDL = """
CREATE TABLE IF NOT EXISTS db_agent_inbox_journal (
    receipt    TEXT PRIMARY KEY,
    ts         REAL NOT NULL,
    owner      TEXT NOT NULL,
    target     TEXT NOT NULL,
    table_name TEXT NOT NULL,
    row_key    TEXT NOT NULL DEFAULT '',
    status     TEXT NOT NULL,
    reason     TEXT NOT NULL DEFAULT '',
    dropped    TEXT NOT NULL DEFAULT '[]'
)
"""

#: Caps on the in-memory receipt registry + dead-letter list (the
#: durable journal table is the unbounded record; these stay bounded).
#: Registered caps (slice 27); 0 = keep every receipt / dead letter.
_MAX_INBOX_RECEIPTS = register_cap(
    "NM_AGENTS_DB_AGENT_MAX_INBOX_RECEIPTS",
    500,
    area="agents",
    what="most inbox receipts kept in the db-agent memory registry (0 = unlimited)",
)
_MAX_DEAD_LETTERS = register_cap(
    "NM_AGENTS_DB_AGENT_MAX_DEAD_LETTERS",
    200,
    area="agents",
    what="most dead letters kept in the db-agent memory list (0 = unlimited)",
)

#: Profiles with headroom to fan arranging out. Everything else — termux,
#: mobile, embedded, and vps (the small cloud box, including the owner's
#: 2GB EC2, which detects as vps) — runs the light inline rung. The
#: split is the repo's own detection (core.profile), not a magic number.
_FANOUT_PROFILE_KINDS = frozenset({"workstation", "pc"})

#: Failure-report site for dead letters (the repo's owner-visible
#: failure channel — record_failure never raises).
_DEAD_LETTER_SITE = "db_agent.inbox.dead_letter"


class _Unarrangeable(Exception):
    """A payload that cannot be arranged — carries the reason."""


@dataclass(frozen=True)
class _ColumnInfo:
    """One column of a table, from PRAGMA table_info."""

    name: str
    type: str
    notnull: bool
    dflt: Any
    pk: bool


@dataclass(frozen=True)
class _Arranged:
    """One arranged writing, ready to submit."""

    sql: str
    params: tuple[Any, ...]
    table: str
    row_key: str
    dropped: tuple[str, ...]


def _quote_ident(name: str) -> str:
    """Quote an identifier for SQL (names come from the schema, but a
    table/column name with a quote in it must never break the statement)."""
    return '"' + str(name).replace('"', '""') + '"'


def _sql_first_word(sql: str) -> str:
    return (str(sql or "").strip().split() or [""])[0].upper()


def _coerce_value(value: Any, coltype: str, col: str, table: str) -> Any:
    """Make ``value`` storable in a column of ``coltype``.

    dict/list values become JSON text when the column is TEXT-affinity —
    that is the real shape (audit_log.detail is JSON text). Anything
    else unstorable is an arrange failure, never a silent loss.
    """
    if value is None or isinstance(value, (int, float, str, bytes)):
        if isinstance(value, bool):
            return int(value)
        return value
    if isinstance(value, (dict, list)):
        affinity = (coltype or "").upper()
        if any(tok in affinity for tok in ("TEXT", "CHAR", "CLOB", "JSON")) \
                or not affinity:
            return json.dumps(value, default=str)
        raise _Unarrangeable(
            f"value for column {col!r} of table {table!r} is a "
            f"{type(value).__name__} but the column is {coltype or 'untyped'}")
    raise _Unarrangeable(
        f"value for column {col!r} of table {table!r} is not storable: "
        f"{type(value).__name__}")


def _arrange_record(owner: str, table: str, fields: dict[str, Any],
                    mode: str, schema: dict[str, dict[str, _ColumnInfo]],
                    ) -> _Arranged:
    """Arrange one record dict into an INSERT against the real schema."""
    columns = schema.get(table)
    if columns is None:
        raise _Unarrangeable(f"unknown table {table!r}")
    if not isinstance(fields, dict) or not fields:
        raise _Unarrangeable(f"record for table {table!r} has no fields")
    if mode not in ("insert", "replace", "ignore"):
        raise _Unarrangeable(f"unknown mode {mode!r}")
    dropped = tuple(k for k in fields if k not in columns)
    kept: dict[str, Any] = {k: v for k, v in fields.items() if k in columns}
    # Owner attribution on the row where the schema allows it: an
    # ``owner`` column first, else the ``actor`` column when the payload
    # doesn't set one (audit_log's shape). Otherwise journal-only.
    if "owner" in columns and "owner" not in kept:
        kept["owner"] = owner
    elif "actor" in columns and "actor" not in kept:
        kept["actor"] = owner
    for name, col in columns.items():
        if col.notnull and col.dflt is None and name not in kept:
            raise _Unarrangeable(
                f"missing required column {name!r} for table {table!r}")
        if name in kept and kept[name] is None and col.notnull \
                and col.dflt is None:
            raise _Unarrangeable(
                f"column {name!r} must not be NULL for table {table!r}")
    params = tuple(
        _coerce_value(kept[name], columns[name].type, name, table)
        for name in kept
    )
    verb = {"insert": "INSERT", "replace": "INSERT OR REPLACE",
            "ignore": "INSERT OR IGNORE"}[mode]
    cols = ", ".join(_quote_ident(name) for name in kept)
    placeholders = ", ".join("?" * len(kept))
    sql = f"{verb} INTO {_quote_ident(table)} ({cols}) VALUES ({placeholders})"
    pk_cols = [name for name, col in columns.items() if col.pk]
    row_key = str(kept.get(pk_cols[0], "")) if pk_cols else ""
    return _Arranged(sql, params, table, row_key, dropped)


def _arrange_sql(owner: str, sql: str, params: Any) -> _Arranged:
    """Arrange a raw SQL writing: validated as a write, passed through.

    The caller already built the statement, so there is no column
    mapping — but the write is still tagged with its owner in the
    journal, and non-writes / transaction control are dead letters.
    """
    text = str(sql or "")
    word = _sql_first_word(text)
    if word in ("BEGIN", "COMMIT", "ROLLBACK", "END", "SAVEPOINT", "RELEASE"):
        raise _Unarrangeable(
            "transaction-control SQL cannot be dropped fire-and-forget"
            " — use transaction()")
    if word not in ("INSERT", "UPDATE", "DELETE", "REPLACE"):
        raise _Unarrangeable(
            f"not a write ({word or 'empty'} statement) — the inbox"
            " only collects writings")
    table = ""
    match = re.search(
        r"INSERT\s+(?:OR\s+\w+\s+)?INTO\s+\"?([\w]+)", text, re.IGNORECASE)
    if match:
        table = match.group(1)
    seq = tuple(params) if isinstance(params, (list, tuple)) else (params,)
    return _Arranged(text, seq, table, "", ())


def _arrange_one(receipt: str, owner: str, payload: Any, mode: str,
                 schema: dict[str, dict[str, _ColumnInfo]],
                 ) -> dict[str, Any]:
    """Arrange one dropped item. Returns the arranged dict, or raises
    :class:`_Unarrangeable` with the reason. Shared by both rungs."""
    if isinstance(payload, dict) and "table" in payload:
        arranged = _arrange_record(
            owner, str(payload["table"]),
            payload.get("fields", {}), str(payload.get("mode", mode)), schema)
    elif isinstance(payload, dict) and "sql" in payload:
        arranged = _arrange_sql(owner, str(payload["sql"]),
                                payload.get("params", ()))
    elif isinstance(payload, (list, tuple)) and len(payload) == 2 \
            and isinstance(payload[0], str):
        arranged = _arrange_sql(owner, payload[0], payload[1])
    else:
        raise _Unarrangeable(
            "payload shape not recognized — drop a record dict "
            "{table, fields}, a (sql, params) pair, or a list of those")
    return {
        "receipt": receipt,
        "sql": arranged.sql,
        "params": arranged.params,
        "table": arranged.table,
        "row_key": arranged.row_key,
        "dropped": list(arranged.dropped),
    }


def _resolve_inbox_profile(
        profile: EnvironmentProfile | str | None) -> EnvironmentProfile:
    """The profile the arranging rung reads. ``None`` detects; a string
    pins a kind via resolve_profile (tests pin it); a profile passes
    through. Detection failing fails CLOSED to the smallest envelope —
    the light inline rung — never to a fan-out the box cannot afford."""
    try:
        if profile is None:
            return detect_profile()
        if isinstance(profile, str):
            return resolve_profile(profile)
        return profile
    except Exception:  # noqa: BLE001 - profiling must never break the agent
        _log.warning("db-agent inbox: profile detection failed — "
                     "running the inline rung")
        try:
            return resolve_profile("termux")
        except Exception:  # noqa: BLE001 - last resort, never raise
            return EnvironmentProfile.from_config("termux")


def _payload_table(payload: Any) -> str:
    """The table a payload targets ("" for raw SQL / unknown shapes)."""
    if isinstance(payload, dict):
        return str(payload.get("table", ""))
    return ""


def _payload_tables(payloads: list[Any]) -> list[str]:
    tables: list[str] = []
    for payload in payloads:
        table = _payload_table(payload)
        if table and table not in tables:
            tables.append(table)
    return tables


def _payload_fields_by_table(payloads: list[Any]) -> dict[str, set[str]]:
    """Record fields per table — the snapshot refreshes a table when
    the batch carries a key outside its cached columns."""
    out: dict[str, set[str]] = {}
    for payload in payloads:
        if isinstance(payload, dict) and "table" in payload \
                and isinstance(payload.get("fields"), dict):
            out.setdefault(str(payload["table"]), set()).update(
                payload["fields"])
    return out


class _ArrangerAgent(Agent):
    """Subordinate arranger: arranges one shard of inbox items.

    A pure function of its input — schema snapshot + items in, arranged
    items + dead letters out. It NEVER touches a Database: the DbAgent
    submits the arranged SQL itself and turns every child failure into
    a dead letter. Spawned via ``Agent.spawn`` (narrowed budget +
    intersected grant) and run in the fan-out pool; ``Agent.run`` turns
    a raising child into an ``AgentResult(ok=False)``, never an
    exception escaping the fan-out.
    """

    role = "db-arranger"
    required_capabilities = (Capability.DB_WRITE,)

    def work(self, task_input: Any) -> Any:
        items = task_input["items"]
        schema = task_input["schema"]
        arranged: list[dict[str, Any]] = []
        dead: list[dict[str, Any]] = []
        for receipt, owner, payload, mode in items:
            try:
                arranged.append(
                    _arrange_one(receipt, owner, payload, mode, schema))
            except _Unarrangeable as exc:
                table = ""
                if isinstance(payload, dict):
                    table = str(payload.get("table", ""))
                dead.append({
                    "receipt": receipt,
                    "owner": owner,
                    "table": table,
                    "reason": str(exc),
                    "summary": repr(payload)[:200],
                })
        return {"arranged": arranged, "dead": dead}


class DbAgent(Agent):
    """The agent that owns all database writes.

    ``database`` is the main ``Database`` (passed in, or opened from
    ``path`` via :func:`open_database`). :meth:`database_for` hands out
    one funneled ``Database`` per path for the organs that used to open
    their own raw sqlite connections — every handle is supervised.
    """

    role = "db"
    required_capabilities = (Capability.DB_WRITE, Capability.DB_ADMIN)

    def __init__(
        self,
        database: Database | None = None,
        *,
        path: str | None = None,
        poll_s: float = DEFAULT_POLL_S,
        profile: EnvironmentProfile | str | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        if database is None:
            if path is None:
                database = Database(":memory:")
            else:
                database, recovered, backup_path = open_database(path)
                if recovered:
                    _log.warning(
                        "db-agent: recovered corrupt database at %s "
                        "(quarantined to %s)",
                        path, backup_path,
                    )
        if not isinstance(database, Database):
            raise TypeError(
                "DbAgent needs a real Database (it supervises the write "
                f"agents); got {type(database).__name__}"
            )
        self.database = database
        self.poll_s = max(0.05, float(poll_s))
        self._databases: dict[str, Database] = {}
        self._databases_lock = threading.Lock()
        self._register(database)
        self._thread: threading.Thread | None = None
        self.restarts: list[dict[str, Any]] = []
        self.restart_count = 0
        self.supervise_rounds = 0
        # ── inbox ──
        self._profile = _resolve_inbox_profile(profile)
        self._inbox_lock = threading.RLock()
        self._inbox_schema: dict[int, tuple[Database, dict[str, dict[str, _ColumnInfo]]]] = {}
        self._inbox_receipts: dict[str, dict[str, Any]] = {}
        self._inbox_journal_ready = False
        self._inbox_journal_ok = False
        self.dead_letters: list[dict[str, Any]] = []
        self.inbox_stats: dict[str, int] = {
            "accepted": 0,
            "dead": 0,
            "fanned_out_batches": 0,
            "fallback_inline": 0,
        }

    # ── registry ──────────────────────────────────────────────────────────

    def _register(self, db: Database) -> None:
        with self._databases_lock:
            self._databases[str(db.path)] = db

    def database_for(self, path: str, **kwargs: Any) -> Database:
        """One funneled ``Database`` per path, supervised by this agent.

        Callers that used to open their own raw sqlite connections ask
        here instead: the handle they get routes its writes through the
        write agents, with the reaper, the watchdog, and this agent's
        supervisor on top. Repeated calls for the same path return the
        same handle.
        """
        key = str(path)
        with self._databases_lock:
            existing = self._databases.get(key)
        if existing is not None:
            return existing
        db = Database(path, **kwargs)
        with self._databases_lock:
            return self._databases.setdefault(key, db)

    @property
    def databases(self) -> dict[str, Database]:
        """Snapshot of every Database this agent supervises."""
        with self._databases_lock:
            return dict(self._databases)

    # ── lifecycle ─────────────────────────────────────────────────────────

    def start(self) -> DbAgent:
        """Spawn the supervisor thread (daemon). Idempotent."""
        if self._thread is not None and self._thread.is_alive():
            return self
        self._thread = threading.Thread(
            target=self.run, name="nm-db-agent", daemon=True,
        )
        self._thread.start()
        _log.info("db-agent started (poll %.2fs, %d database(s))",
                  self.poll_s, len(self.databases))
        return self

    def stop(self, timeout: float = 5.0) -> None:
        """Cancel the supervisor loop and join the thread (bounded)."""
        self.cancel()
        thread, self._thread = self._thread, None
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
            if thread.is_alive():
                _log.warning("db-agent supervisor thread did not stop "
                             "within %.1fs", timeout)

    def work(self, task_input: Any = None) -> Any:
        """Supervise the write agents until cancelled.

        Runs under :meth:`Agent.run` (budget enforcement, cancellation,
        result accounting). A normal stop (cancel) ends DONE with a
        summary — cancellation is the supervisor's expected exit, not a
        failure — so TaskCancelled is caught here, not left for run()
        to file as FAILED.
        """
        try:
            while True:
                self.check_cancelled()
                self.supervise_once()
                self.supervise_rounds += 1
                # Sleep in small slices so a cancel lands promptly
                # instead of waiting out the whole poll interval.
                deadline = time.monotonic() + self.poll_s
                while time.monotonic() < deadline:
                    if self.cancel_event.wait(
                        timeout=min(0.1, deadline - time.monotonic())
                    ):
                        self.check_cancelled()
        except TaskCancelled:
            pass
        return {
            "rounds": self.supervise_rounds,
            "restarts": self.restart_count,
        }

    # ── supervision ───────────────────────────────────────────────────────

    def supervise_once(self) -> int:
        """One supervision pass over every owned Database.

        Returns how many dead agents were restarted. Agents that have
        not started yet (no write has been routed — lazy start is
        Database's design) are nothing to supervise. Dead agents are
        restarted EXPLICITLY and LOUDLY: a warning, a failure record,
        and an entry in ``self.restarts``. A restart that raises is
        recorded and does not kill the loop — the next round retries.
        """
        restarted = 0
        for path, db in self.databases.items():
            try:
                agents = getattr(db, "_write_agents", None)
                if agents is None:
                    continue
                if not hasattr(agents, "is_alive") or agents.is_alive():
                    continue
                dead_error = getattr(agents, "dead_error", None)
                _log.warning(
                    "db-agent: write agents dead for %s (%s) — "
                    "restarting explicitly",
                    path, dead_error or "no error recorded",
                )
                healed = db.restart_write_agents()
                event = {
                    "at": time.time(),
                    "path": path,
                    "dead_error": str(dead_error) if dead_error else "",
                    "restarted": bool(healed),
                }
                self.restarts.append(event)
                # Slice 27: trim_inplace() is a no-op at 0 (the old
                # ``del [:len - 0]`` would have emptied the list).
                trim_inplace(self.restarts, _MAX_RESTART_EVENTS)
                self.restart_count += 1
                if healed:
                    restarted += 1
                    _log.warning(
                        "db-agent: write agents restarted for %s "
                        "(restart #%d)", path, self.restart_count,
                    )
                    record_failure(
                        "db_agent.restart_write_agents",
                        RuntimeError(
                            f"write agents for {path} died "
                            f"({dead_error or 'no error recorded'}) "
                            "and were restarted by the db agent",
                        ),
                    )
                else:
                    _log.warning(
                        "db-agent: restart_write_agents() reported the "
                        "agents for %s alive after all — no restart taken",
                        path,
                    )
            except Exception as exc:  # noqa: BLE001 - a failed heal must not kill supervision
                record_failure("db_agent.supervise_once", exc)
                _log.warning("db-agent: supervision pass failed for %s: %s",
                             path, exc)
        return restarted

    # ── write surface (main database) ─────────────────────────────────────
    #
    # Callers never queue or block on the agent: ``submit`` hands the
    # write to the agents' space and returns; ``execute`` is bounded by
    # the agents' own lock timeout. These are thin passthroughs — the
    # funnel IS the Database, the agent is its owner and supervisor.

    def submit(self, sql: str, params: Any = (), *,
               timeout: float | None = None) -> None:
        """Hand a write to the DB agent (fire-and-forget)."""
        self.database.submit(sql, params, timeout=timeout)

    def execute(self, sql: str, params: Any = ()):
        return self.database.execute(sql, params)

    def executemany(self, sql: str, seq_params: Any):
        return self.database.executemany(sql, seq_params)

    def executescript(self, sql: str):
        return self.database.executescript(sql)

    def query(self, sql: str, params: Any = ()) -> list[dict[str, Any]]:
        return self.database.query(sql, params)

    def query_one(self, sql: str, params: Any = ()) -> dict[str, Any] | None:
        return self.database.query_one(sql, params)

    def query_rows(self, sql: str, params: Any = ()):
        return self.database.query_rows(sql, params)

    @contextmanager
    def transaction(self, *, immediate: bool = True) -> Iterator[Database]:
        """Re-entrant transaction on the main database (passthrough)."""
        with self.database.transaction(immediate=immediate) as db:
            yield db

    def drain(self, timeout: float = 5.0) -> bool:
        """Wait until the write agents' space is empty."""
        return self.database.drain(timeout)

    # ── collection inbox ──────────────────────────────────────────────────
    #
    # Agents drop messy writings with their identity; this agent tags
    # ownership on every item, arranges it, and writes it itself through
    # the write agents. The drop returns at once — no agent waits for
    # another's write. ``drop`` takes a single writing (one receipt) or
    # a list of writings (one receipt each, in order). A payload that
    # cannot be arranged is dead-lettered with owner + reason and
    # reported — never dropped silently, never faked as written.

    def drop(self, owner: str, payload: Any, *,
             db: Database | None = None,
             mode: str = "insert") -> str | list[str]:
        """Drop a writing into the inbox. Returns at once.

        ``owner`` is who wrote it (non-empty — a missing owner raises,
        because an unattributed writing is not a writing the agent can
        own). ``payload`` is one of:

        * a record dict ``{"table": ..., "fields": {...}, "mode"?}`` —
          arranged against the real schema (unknown keys dropped and
          journaled, nested values JSON-encoded, owner tagged on the
          row where the schema allows it);
        * a raw SQL writing ``(sql, params)`` or ``{"sql": ..., "params":
          ...}`` — validated as a write, passed through, still
          journaled with its owner;
        * a list of either — a batch, arranged on the profile-picked
          rung and returned as one receipt per item, in order.

        ``db`` targets another Database (a vault's handle, a store's
        handle); the default is this agent's main database. ``mode``
        is the record insert mode: ``insert`` | ``replace`` | ``ignore``.
        """
        if not isinstance(owner, str) or not owner.strip():
            raise ValueError(
                "drop needs a non-empty owner string — the inbox tags "
                "every writing with who wrote it")
        target = db if db is not None else self.database
        if isinstance(payload, list):
            if not payload:
                return []
            return self._drop_batch(owner, payload, target, mode)
        return self._drop_single(owner, payload, target, mode)

    def receipt_status(self, receipt: str) -> dict[str, Any]:
        """The receipt's status: ``submitted`` | ``accepted`` | ``dead``
        (plus ``unknown`` for a receipt this agent never issued)."""
        with self._inbox_lock:
            entry = self._inbox_receipts.get(receipt)
            if entry is None:
                return {"receipt": receipt, "owner": "", "table": "",
                        "status": "unknown",
                        "reason": "no such receipt"}
            return dict(entry)

    # -- inbox internals --

    def _drop_single(self, owner: str, payload: Any, target: Database,
                     mode: str) -> str:
        receipt = new_id("inbox-")
        self._register_receipt(receipt, owner, _payload_table(payload))
        try:
            schema = self._snapshot_for(
                target, _payload_tables([payload]),
                _payload_fields_by_table([payload]))
            arranged = _arrange_one(receipt, owner, payload, mode, schema)
        except _Unarrangeable as exc:
            self._dead_letter(receipt, owner, _payload_table(payload),
                              str(exc), repr(payload)[:200], target)
            return receipt
        self._submit_arranged(receipt, owner, arranged, target)
        return receipt

    def _drop_batch(self, owner: str, payloads: list[Any], target: Database,
                    mode: str) -> list[str]:
        receipts = [new_id("inbox-") for _ in payloads]
        for receipt, item in zip(receipts, payloads, strict=True):
            self._register_receipt(receipt, owner, _payload_table(item))
        items = list(zip(receipts, payloads, strict=True))
        rung, workers = self._arrange_rung(len(payloads))
        if rung == "fanout":
            arranged, dead = self._fanout_arrange(
                owner, items, target, mode, workers)
        else:
            arranged, dead = self._arrange_inline(
                owner, items, target, mode)
        # Fan-in: the parent owns the result, whatever rung arranged it.
        by_receipt = {a["receipt"]: a for a in arranged}
        for receipt in receipts:
            if receipt in by_receipt:
                self._submit_arranged(receipt, owner, by_receipt[receipt],
                                      target)
        for entry in dead:
            self._dead_letter(entry["receipt"], entry["owner"],
                              entry["table"], entry["reason"],
                              entry.get("summary", ""), target)
        return receipts

    def _arrange_inline(self, owner: str,
                        items: list[tuple[str, Any]], target: Database,
                        mode: str) -> tuple[list[dict[str, Any]],
                                            list[dict[str, Any]]]:
        """The light rung: arrange in the calling thread."""
        schema = self._snapshot_for(
            target, _payload_tables([p for _, p in items]),
            _payload_fields_by_table([p for _, p in items]))
        arranged: list[dict[str, Any]] = []
        dead: list[dict[str, Any]] = []
        for receipt, payload in items:
            try:
                arranged.append(
                    _arrange_one(receipt, owner, payload, mode, schema))
            except _Unarrangeable as exc:
                dead.append({
                    "receipt": receipt,
                    "owner": owner,
                    "table": _payload_table(payload),
                    "reason": str(exc),
                    "summary": repr(payload)[:200],
                })
        return arranged, dead

    def _arrange_rung(self, n_items: int) -> tuple[str, int]:
        """Which rung arranges a drop: ``("inline", 0)`` or
        ``("fanout", workers)``.

        Fan-out needs a real batch (one item is pure overhead) AND a
        capable host (workstation/pc envelope, via the profile runtime).
        Everything else — termux, mobile, embedded, vps, and every
        single-item drop — runs the light inline rung. A workers_for
        failure also fails closed to inline.
        """
        if n_items < 2:
            return "inline", 0
        if self._profile.kind not in _FANOUT_PROFILE_KINDS:
            return "inline", 0
        try:
            workers = workers_for(self._profile)
        except Exception:  # noqa: BLE001 - profiling must never break a drop
            return "inline", 0
        return "fanout", max(1, int(workers))

    def _fanout_arrange(self, owner: str,
                        items: list[tuple[str, Any]], target: Database,
                        mode: str, workers: int
                        ) -> tuple[list[dict[str, Any]],
                                   list[dict[str, Any]]]:
        """The fanned-out rung: one _ArrangerAgent per shard.

        The parent passes the schema snapshot in — children never touch
        a Database. Spawn raising (budget spent, or anything else) falls
        the WHOLE batch back to the inline rung, with identical results:
        capability adapts, never deleted. A child that fails is a
        result, never an exception escaping — its shard is dead-lettered
        item by item, with the owner's name on every one.
        """
        schema = self._snapshot_for(
            target, _payload_tables([p for _, p in items]),
            _payload_fields_by_table([p for _, p in items]))
        n_shards = max(1, min(workers, len(items)))
        size = (len(items) + n_shards - 1) // n_shards
        shards = [items[i * size:(i + 1) * size] for i in range(n_shards)]
        shards = [s for s in shards if s]
        children: list[_ArrangerAgent] = []
        try:
            for _ in shards:
                child = _ArrangerAgent()
                self.spawn(child, budget_fraction=0.25)
                children.append(child)
        except Exception as exc:  # noqa: BLE001 - any spawn failure falls back
            self._prune_children(children)
            self._inbox_bump("fallback_inline")
            _log.warning("db-agent inbox: arranger spawn failed (%s) — "
                         "arranging inline", exc)
            return self._arrange_inline(owner, items, target, mode)
        arranged: list[dict[str, Any]] = []
        dead: list[dict[str, Any]] = []
        try:
            with ThreadPoolExecutor(
                    max_workers=len(children),
                    thread_name_prefix="db-arrange",
                    # In-memory payload arranging (cpu-leaning) via
                    # bound child.run: unpicklable, so cpu routing
                    # would only shrink to local threads. Observed
                    # unknown until a picklable arranger exists.
                    work_kind="unknown") as pool:
                futures = {
                    pool.submit(child.run, {
                        "items": [(r, owner, p, mode)
                                  for r, p in shard],
                        "schema": schema,
                    }): shard
                    for child, shard in zip(children, shards, strict=True)
                }
                for future in as_completed(futures):
                    shard = futures[future]
                    try:
                        result = future.result()
                    except Exception as exc:  # noqa: BLE001 - run() never raises; belt and braces
                        result = None
                        error = f"{type(exc).__name__}: {exc}"
                    if result is None or not result.ok:
                        error = result.error if result is not None else error
                        for receipt, payload in shard:
                            dead.append({
                                "receipt": receipt,
                                "owner": owner,
                                "table": _payload_table(payload),
                                "reason": f"arranger failed: {error}",
                                "summary": repr(payload)[:200],
                            })
                        continue
                    out = result.output or {}
                    arranged.extend(out.get("arranged", []))
                    dead.extend(out.get("dead", []))
        finally:
            self._prune_children(children)
        self._inbox_bump("fanned_out_batches")
        return arranged, dead

    def _prune_children(self, children: list[_ArrangerAgent]) -> None:
        """Detach finished arrangers — they are one-batch helpers, not
        permanent children (``cancel`` cascades to ``self.children``,
        so a kept arranger would be cancelled with the agent)."""
        for child in children:
            with suppress(ValueError):
                self.children.remove(child)

    def _snapshot_for(self, target: Database, tables: list[str],
                      fields_by_table: dict[str, set[str]] | None = None
                      ) -> dict[str, dict[str, _ColumnInfo]]:
        """Schema snapshot for ``tables`` on ``target`` (cached per db).

        A table is re-read when it is uncached, or when the batch
        carries a key outside the cached columns — a migration may have
        added the column, and the inbox must pick it up instead of
        dropping the key forever. A table that does not exist is never
        cached (a table created later is picked up on the next drop).
        Actor round-trips happen outside the lock.
        """
        fields_by_table = fields_by_table or {}
        with self._inbox_lock:
            entry = self._inbox_schema.get(id(target))
            if entry is None or entry[0] is not target:
                entry = (target, {})
                self._inbox_schema[id(target)] = entry
                if len(self._inbox_schema) > 32:
                    self._inbox_schema.clear()
                    self._inbox_schema[id(target)] = entry
            cached = entry[1]
            need = [
                table for table in tables
                if table not in cached
                or not fields_by_table.get(table, set()) <= set(cached[table])
            ]
        fresh: dict[str, dict[str, _ColumnInfo]] = {}
        for table in need:
            try:
                rows = target.query(
                    f"PRAGMA table_info({_quote_ident(table)})")
            except Exception:  # noqa: BLE001 - a failed probe is a missing table
                rows = []
            if rows:
                fresh[table] = {
                    str(row["name"]): _ColumnInfo(
                        str(row["name"]), str(row["type"] or ""),
                        bool(row["notnull"]), row["dflt_value"],
                        bool(row["pk"]))
                    for row in rows
                }
        with self._inbox_lock:
            cached.update(fresh)
            return {t: cached[t] for t in tables if t in cached}

    def _submit_arranged(self, receipt: str, owner: str,
                         arranged: dict[str, Any], target: Database) -> None:
        """Hand one arranged writing to the write agents (fire-and-forget).

        A submit that cannot even be taken — inside a transaction,
        readonly, closed — is an honest dead letter, not a silent loss.

        A chained table's row is linked under the chain lock and the
        submit happens under the same lock: the link is computed at
        submit time, the in-memory head advances on accept, and the
        write carries the next per-table chain sequence — so the
        space lands chained writes in link order (the space only
        hands out a chained job whose sequence is next), and the
        chain follows it, WITHOUT the drop waiting for the apply.
        The drop returns at once, as the inbox promises. A link that
        cannot be made (unmigrated table, raw-SQL drop) submits the
        row unlinked, never blocks it.
        """
        effective = arranged
        prev_head: str | None = None
        if arranged["table"] in CHAINED_TABLES:
            with chain_lock():
                linked = link_arranged(target, arranged)
                if linked is not None:
                    effective, prev_head = linked
                # Ack, not submit, confirms the chain head: a dropped
                # write or INSERT OR IGNORE inserting nothing rolls the
                # provisional head back (or records a gap).
                _on_done = None
                if prev_head is not None:
                    _hash = str(effective["params"][-1])
                    _table = arranged["table"]
                    def _on_done(rowcount, error, _h=_hash, _t=_table):
                        _chain_note_outcome(target, _t, _h,
                                            rowcount=rowcount, error=error)
                try:
                    target.submit(effective["sql"], effective["params"],
                                  chain_table=arranged["table"],
                                  on_done=_on_done)
                except Exception as exc:  # noqa: BLE001 - an unenqueueable write is dead, honestly
                    if prev_head is not None:
                        _chain_reset_head(target, arranged["table"], prev_head)
                    _log.warning("db-agent inbox: could not hand %s to the write "
                                 "agents (%s)", receipt, exc)
                    self._dead_letter(receipt, owner, arranged["table"],
                                      f"could not hand the write to the write "
                                      f"agents: {exc}",
                                      repr(effective["sql"])[:200], target)
                    return
            self._set_receipt(receipt, "accepted")
            self._inbox_bump("accepted")
            self._journal(receipt, owner, target, arranged["table"],
                          arranged["row_key"], "accepted",
                          dropped=arranged["dropped"])
            return
        try:
            target.submit(arranged["sql"], arranged["params"])
        except Exception as exc:  # noqa: BLE001 - an unenqueueable write is dead, honestly
            _log.warning("db-agent inbox: could not hand %s to the write "
                         "agents (%s)", receipt, exc)
            self._dead_letter(receipt, owner, arranged["table"],
                              f"could not hand the write to the write "
                              f"agents: {exc}",
                              repr(arranged["sql"])[:200], target)
            return
        self._set_receipt(receipt, "accepted")
        self._inbox_bump("accepted")
        self._journal(receipt, owner, target, arranged["table"],
                      arranged["row_key"], "accepted",
                      dropped=arranged["dropped"])

    def _dead_letter(self, receipt: str, owner: str, table: str,
                     reason: str, summary: str, target: Database) -> None:
        """Record a writing that could not be arranged (or could not be
        handed to the agents): in-memory list + receipt registry +
        owner-visible failure record + durable journal row. Never
        silent, never faked as written."""
        entry = {"receipt": receipt, "ts": time.time(), "owner": owner,
                 "table": table, "reason": reason, "summary": summary}
        with self._inbox_lock:
            self.dead_letters.append(entry)
            trim_inplace(self.dead_letters, _MAX_DEAD_LETTERS)
            self._set_receipt(receipt, "dead", reason)
        self._inbox_bump("dead")
        record_failure(
            _DEAD_LETTER_SITE,
            RuntimeError(f"inbox dead letter from {owner}: {reason}"),
        )
        _log.warning("db-agent inbox: dead letter from %s (%s): %s",
                     owner, table, reason)
        self._journal(receipt, owner, target, table, "", "dead", reason)

    def _register_receipt(self, receipt: str, owner: str, table: str) -> None:
        with self._inbox_lock:
            self._inbox_receipts[receipt] = {
                "receipt": receipt, "owner": owner, "table": table,
                "status": "submitted", "reason": "", "ts": time.time(),
            }
            if _MAX_INBOX_RECEIPTS and len(self._inbox_receipts) > _MAX_INBOX_RECEIPTS:
                oldest = sorted(
                    self._inbox_receipts,
                    key=lambda r: self._inbox_receipts[r]["ts"],
                )[:len(self._inbox_receipts) - _MAX_INBOX_RECEIPTS]
                for key in oldest:
                    del self._inbox_receipts[key]

    def _set_receipt(self, receipt: str, status: str, reason: str = "") -> None:
        with self._inbox_lock:
            entry = self._inbox_receipts.get(receipt)
            if entry is not None:
                entry["status"] = status
                entry["reason"] = reason

    def _inbox_bump(self, key: str) -> None:
        with self._inbox_lock:
            self.inbox_stats[key] = self.inbox_stats.get(key, 0) + 1

    def _ensure_inbox_journal(self) -> bool:
        """Create the durable journal table on the main database, once.
        Best-effort: a journal failure disables journaling for the
        agent's lifetime — the receipt registry, the dead-letter list,
        and the failure record are the always-present channels."""
        if self._inbox_journal_ready:
            return self._inbox_journal_ok
        try:
            self.database.executescript(_INBOX_JOURNAL_DDL)
            ok = True
        except Exception as exc:  # noqa: BLE001 - journaling is best-effort
            _log.warning("db-agent inbox: journal table unavailable (%s) — "
                         "journaling off", exc)
            ok = False
        with self._inbox_lock:
            self._inbox_journal_ok = ok
            self._inbox_journal_ready = True
        return ok

    def _journal(self, receipt: str, owner: str, target: Database,
                 table: str, row_key: str, status: str, reason: str = "",
                 dropped: Any = ()) -> None:
        """One journal row per dropped writing, on the main database,
        via ``submit`` (best-effort — the row write never blocks a drop)."""
        if not self._ensure_inbox_journal():
            return
        try:
            self.database.submit(
                "INSERT OR REPLACE INTO db_agent_inbox_journal "
                "(receipt, ts, owner, target, table_name, row_key, "
                "status, reason, dropped) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (receipt, time.time(), owner,
                 str(getattr(target, "path", "") or ""), table, row_key,
                 status, reason, json.dumps(list(dropped))),
            )
        except Exception as exc:  # noqa: BLE001 - the journal never breaks a drop
            _log.debug("db-agent inbox: journal write failed (%s)", exc)

    # ── introspection ─────────────────────────────────────────────────────

    def health(self) -> dict[str, Any]:
        """Per-database health: actor liveness, generation, restarts."""
        out: dict[str, Any] = {
            "role": self.role,
            "state": self.state,
            "restarts": self.restart_count,
            "supervise_rounds": self.supervise_rounds,
            "inbox": {
                "profile": self._profile.kind,
                "fanout_available":
                    self._profile.kind in _FANOUT_PROFILE_KINDS,
                "stats": dict(self.inbox_stats),
                "dead_letters": len(self.dead_letters),
                "receipts": len(self._inbox_receipts),
            },
            "databases": {},
        }
        for path, db in self.databases.items():
            agents = getattr(db, "_write_agents", None)
            try:
                lock = db.lock_state()
            except Exception as exc:  # noqa: BLE001 - health must not raise
                lock = {"error": str(exc)}
            try:
                stats = db.stats_snapshot()
            except Exception as exc:  # noqa: BLE001 - health must not raise
                stats = {"error": str(exc)}
            out["databases"][path] = {
                "agents_alive": bool(agents.is_alive()) if agents is not None else None,
                "generation": getattr(agents, "generation", None),
                "dead_error": str(getattr(agents, "dead_error", None) or ""),
                "lock": lock,
                "stats": stats,
            }
        return out

    def close(self) -> None:
        """Stop the supervisor, then close every owned Database."""
        self.stop()
        for db in self.databases.values():
            try:
                db.close()
            except Exception as exc:  # noqa: BLE001 - close is best-effort per db
                _log.debug("db-agent close %s: %s", db.path, exc)


# ── process-global publication ────────────────────────────────────────────

def get_db_agent() -> DbAgent | None:
    """The process-global DB agent, or None when none was started."""
    with _agent_lock:
        return _published_agent


def set_db_agent(agent: DbAgent | None) -> DbAgent | None:
    """Publish ``agent`` as the process-global DB agent (replaces any
    previous one, stopping it first). Returns the previous agent."""
    global _published_agent
    with _agent_lock:
        previous = _published_agent
        _published_agent = agent
    if previous is not None and previous is not agent:
        previous.stop()
    return previous


def start_db_agent(
    database: Database | None = None,
    *,
    path: str | None = None,
    poll_s: float = DEFAULT_POLL_S,
    **kwargs: Any,
) -> DbAgent:
    """Create the DB agent, publish it globally, and start it."""
    agent = DbAgent(database, path=path, poll_s=poll_s, **kwargs)
    set_db_agent(agent)
    agent.start()
    return agent


def stop_db_agent(agent: DbAgent | None = None) -> None:
    """Stop (and unpublish) the DB agent — ``agent`` or the published one."""
    global _published_agent
    target = agent if agent is not None else get_db_agent()
    if target is None:
        return
    with _agent_lock:
        if _published_agent is target:
            _published_agent = None
    target.stop()
