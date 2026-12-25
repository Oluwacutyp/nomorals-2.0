"""SQLite access layer.

Why SQLite, and why this shape
------------------------------
SQLite is not a compromise here. It is the only database that (a) survives
``pkg install sqlite`` on a phone with no daemon, (b) is a single file you can
back up atomically, and (c) handles hundreds of GB with WAL enabled. The
:class:`Database` wrapper exists to make three things correct that are easy to get
wrong:

1. **Connections are thread-local.** SQLite connections are not shareable across
   threads by default. A pool of thread-local connections gives real parallel
   reads under WAL without a connection-passing ceremony.
2. **One writer at a time, explicitly.** ``BEGIN IMMEDIATE`` takes the write lock
   up front, so a writer fails fast on contention instead of deadlocking halfway
   through a statement batch.
3. **Savepoints for nesting.** ``transaction()`` is re-entrant: an inner call
   becomes a ``SAVEPOINT`` so composed repository methods behave correctly.
4. **One writer *at a time* (the agents).** SQLite allows exactly one writer at a
   time — that is the format, not this code — so concurrent workers used to
   serialize on a process-wide lock and fail at a 30s bound. Instead, every
   worker writes DIRECTLY to the database agent: the write is dropped in
   the agent's space (:class:`_WriteSpace`), one of the agent's own
   sub-agents (:class:`_WriteAgents`) claims it and applies it itself,
   directly, on its own connection, under the bounded write lock — while
   readers keep reading directly through WAL thread-local connections.
   A write is acknowledged only after an agent applied it (and, for a
   transaction, after COMMIT returned), so a write the caller was told
   succeeded is durable to exactly the degree SQLite's configured
   ``synchronous`` mode makes it; a write still sitting in the space when
   the process dies was never acknowledged and is lost — that is the loss
   window, and it is bounded by the caller's wait. No acknowledged write is
   ever lost to the queue.
"""

from __future__ import annotations

import collections
import itertools
import os
import random
import re
import sqlite3
import tempfile
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any

from ..core.errors import ConstraintViolation, NotFound, StorageError
from ..core.limits import register_cap
from ..core.logging_setup import get_logger
from ..core.progress import observe_count as _observe_progress_count
from ..core.style import active_theme, header, kv_lines, paint
from .atomic_write import fsync_dir  # noqa: F401 — re-exported for backwards compatibility; canonical home is nomorals.storage.atomic_write (slice 64 merged the duplicate def that lived here)
from .failures import record_failure


def _observe_statement() -> None:
    """Report one executed statement to the progress ledger.

    The DB organ reporting its own activity: a statement the job's
    thread issued is the job making progress, observed by the system
    (not self-reported by the job).  A no-op when the thread has no
    active observation — the ledger's fast path is a dict lookup, so
    the hot path costs nothing on non-scheduler threads.  Never
    raises: observation must not break the statement.
    """
    with suppress(Exception):  # noqa: BLE001 - observation is best-effort
        _observe_progress_count("statements")

__all__ = [
    "AsyncDatabase", "Database", "Row", "split_sql", "transaction",
    "open_database", "connect_hardened", "fsync_dir", "atomic_write_bytes",
    "ThreadLocalSQLite", "organ_connection",
]

_log = get_logger(__name__)

Row = sqlite3.Row

#: How many total attempts a statement gets when SQLite reports the database
#: as locked/busy before the error is surfaced to the caller.
_LOCK_RETRY_ATTEMPTS = 6
#: Base delay (seconds) for exponential backoff between lock retries.
_LOCK_RETRY_BASE_DELAY_S = 0.05
#: Upper bound (seconds) for a single backoff sleep.
_LOCK_RETRY_MAX_DELAY_S = 2.0
#: Scheduler job that drains the WAL (see
#: :meth:`Database.checkpoint_maintenance`): hourly, routine, silent.
WAL_CHECKPOINT_JOB = "wal checkpoint tick"
WAL_CHECKPOINT_TOOL = "__wal_checkpoint__"
WAL_CHECKPOINT_SPEC = "every 1h"
#: Bound (seconds) for acquiring the process-wide write lock in
#: :meth:`Database.transaction`. The lock used to be acquired
#: unboundedly: a worker abandoned mid-transaction held it forever
#: and every later transaction() in the process blocked forever
#: (reproduced: a holder sleeping inside a transaction blocked a
#: second transaction() past a 60s wall). SQLite's own BEGIN IMMEDIATE
#: already serializes writers at the file level with a bounded retry,
#: so the process lock is a fast-path optimization, not correctness —
#: it must fail fast with the holder named instead of hanging the
#: process.
_WRITE_LOCK_TIMEOUT_S = 30.0
#: Inline-restart guard for dead write agents (see
#: :meth:`Database._ensure_write_agents`): at most this many demand-driven
#: restarts inside the window before the write path goes loud again.
#: A rapidly-dying pool means a poisoned database, and a hot restart
#: loop on the write path is worse than a loud failure. The db-agent's
#: supervise loop is unaffected — it restarts on its own poll.
#: Registered cap (slice 30); 0 removes the guard (restarts unbounded
#: — the owner's explicit choice, a hot loop included).
_INLINE_RESTART_MAX = register_cap(
    "NM_STORAGE_DB_INLINE_RESTART_MAX", 3, area="storage",
    what="most inline write-agent restarts in the guard window (0 = unlimited)",
    protective=True)
_INLINE_RESTART_WINDOW_S = 60.0
#: Bound (seconds) for how long one transaction may hold the writer
#: before the agents' watchdog rolls it back (see
#: :meth:`_WriteAgents._maybe_reap_stale_txn`). Surveyed 2026-11-17 over
#: all 304 ``transaction()`` blocks in the repo: no block does network,
#: subprocess, sleep, LLM, or retry work; the largest live bodies are
#: tens of DML statements (one news batch, one file's code-graph rows,
#: one research session's chunks); the longest OBSERVED transaction
#: anywhere was the Oct-20 scheduler holder at ~27s. 300s is 10x the
#: victim timeout and >10x that longest observation, with margin for a
#: big-table migration DDL on the small EC2 box — while still clearing
#: any wedge ~9x faster than the 2800s one seen live. A legitimate
#: transaction longer than this fails LOUDLY (the owner is told its
#: transaction was lost) instead of corrupting: the rollback is atomic
#: and the work is retried, never half-applied.
_STALE_TXN_REAP_S = 300.0
#: Bound (seconds) for how long ONE statement may run on the writer
#: before the agents' statement watchdog interrupts it (see
#: :meth:`_WriteAgents._stmt_watchdog`). The transaction reaper above
#: only fires between jobs, so a single long statement — one CREATE
#: INDEX over a huge table, one giant executemany, one huge SELECT +
#: fetchall — sat on the writer indefinitely while every other writer
#: timed out at 30s (live: a holder at 995.6s, past the 300s
#: transaction bound, because no transaction was open to reap). One
#: rule for both bounds: nothing holds the writer past 300s. The
#: interrupt is SQLite's own cross-thread abort; a statement inside a
#: transaction is rolled back by the poison arm in
#: :meth:`_WriteAgents._apply`, and the generation bump there makes
#: the owner fail loudly instead of continuing outside its lost
#: transaction. A legitimate statement longer than this fails LOUDLY
#: (the caller gets "interrupted" and may retry) instead of wedging
#: the process — the same trade the transaction reaper already makes.
_STALE_STMT_S = 300.0
#: Bound (seconds) for how long an OPEN transaction may sit IDLE — no
#: statement in flight — before the agents reclaim it (see
#: :meth:`_WriteAgents._maybe_reap_stale_txn`). The 300s total bound
#: above never fired on the live idle holder: a scheduler job
#: (``sched-job-O1M87M2F``) held an open transaction with the writer
#: idle for 4.8s and counting, while every waiter behind it burned its
#: whole wait — the scheduler's abandon interrupt only aborts a SQLite
#: step in flight, and an idle holder has no step to abort, so nothing
#: could free it short of the 300s bound. An idle gap is not work: the
#: 2026-11-17 survey found no transaction body does network,
#: subprocess, sleep, LLM, or retry work, and the live bodies are tens
#: of DML statements whose inter-statement gaps are sub-second, so 10s
#: is >10x any legitimate gap and 30x tighter than the total bound —
#: while still leaving a default 30s waiter time to land its write
#: after the reclaim instead of failing. A transaction with a statement
#: in flight is NEVER reaped by this bound (that is the statement
#: watchdog's job at 300s). A reclaimed owner fails LOUDLY (the epoch
#: bump makes its next call raise "transaction was lost") and the
#: rollback is atomic — never silent, never half-applied.
_IDLE_TXN_REAP_S = 10.0
#: The same idle reclaim, but when a waiter is queued behind the holder
#: (2026-12-04: an arena move hit a StorageError behind an idle
#: transaction held 3.0s while the move's bound is 0.5s — the 10s idle
#: bound is far too slow for a waiter that fails in half a second).
#: An idle gap past this bound WITH a waiter queued is not work:
#: surveyed transaction bodies have sub-second gaps between
#: statements, and the holder fails loudly on its next call either
#: way (the epoch bump). The 10s bound above still governs the
#: no-waiter case, so a quiet box never reaps a merely-slow owner.
_IDLE_TXN_REAP_WAITING_S = 1.0
#: How often (seconds) a write agent wakes from its space wait to run
#: the stale-transaction check, so a wedge is reaped within
#: ``_STALE_TXN_REAP_S + _WATCHDOG_POLL_S`` even when the agents are idle.
_WATCHDOG_POLL_S = 5.0


def _lock_retry_delay(attempt: int) -> float:
    """Exponential backoff with +/-50% jitter for ``database is locked`` retries.

    ``attempt`` is the 1-based retry number (not the initial try).
    """
    delay = min(_LOCK_RETRY_MAX_DELAY_S, _LOCK_RETRY_BASE_DELAY_S * (2 ** (attempt - 1)))
    return delay * (0.5 + random.random())


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {key: row[key] for key in row.keys()}


#: Sentinel for connect_hardened's isolation_level: "sqlite3's own
#: default" (implicit transactions), distinct from an explicit None
#: (autocommit — the caller drives BEGIN/COMMIT itself).
_ISOLATION_DEFAULT = object()


def connect_hardened(
    path: str | os.PathLike[str],
    *,
    readonly: bool = False,
    timeout: float = 30.0,
    busy_timeout_ms: int = 5000,
    wal: bool = False,
    foreign_keys: bool = True,
    synchronous: str | None = None,
    isolation_level: Any = _ISOLATION_DEFAULT,
    row_factory: Any = None,
    immutable: bool | None = None,
) -> sqlite3.Connection:
    """The one hardened way to open a raw SQLite connection (H-30).

    Every bare ``sqlite3.connect`` outside :class:`Database` used to get
    the 5s default busy timeout, no ``busy_timeout`` pragma, and
    ``check_same_thread=True`` — so a probe or backup destination under
    a busy writer failed with ``database is locked`` (or read torn
    state) where the hardened :class:`Database` connections waited.
    Route raw connections through here instead:

    * ``busy_timeout`` pragma + connect ``timeout`` always set;
    * ``check_same_thread=False`` (callers still own synchronization —
      one connection, one logical user at a time);
    * ``foreign_keys=ON`` on read-write connections (unless disabled);
    * ``readonly=True`` opens ``mode=ro`` via a properly quoted
      ``Path.as_uri()`` URI (spaces, ``?``, ``#`` in the path cannot
      corrupt the query string): the file is never created, never
      checkpointed, and a missing file raises instead of silently
      becoming an empty database. When no WAL/journal content exists
      to read, ``immutable=1`` is added so the probe does not even
      leave ``-shm``/``-wal`` sidecars behind (a plain ``mode=ro``
      open of a WAL database creates both, which read as a "dirty"
      live system to snapshot/restore checks). ``immutable=False``
      forces plain ``mode=ro`` for long-lived readers that must see
      later WAL writes from another process; ``True`` forces
      immutable. Use read-only for every probe/verify/read.
    * ``wal=True`` (read-write only) requests WAL journal mode;
      ``synchronous`` sets that pragma when given;
    * ``isolation_level`` defaults to sqlite3's implicit-transaction
      mode; pass ``None`` for autocommit when the caller drives
      transactions (or only reads / receives a backup).

    Read-write file paths get their parent directory created (fresh
    backup destinations); read-only paths never create anything.
    ``:memory:`` and ``file:...`` URIs pass through (``mode=ro`` is
    appended for a read-only URI that does not already carry a mode).
    """
    text = str(path)
    kwargs: dict[str, Any] = {
        "timeout": timeout,
        "check_same_thread": False,
    }
    if isolation_level is not _ISOLATION_DEFAULT:
        kwargs["isolation_level"] = isolation_level
    if text == ":memory:":
        conn = sqlite3.connect(":memory:", **kwargs)
    elif text.startswith("file:"):
        uri = text
        if readonly and "mode=" not in uri:
            uri += ("&" if "?" in uri else "?") + "mode=ro"
        conn = sqlite3.connect(uri, uri=True, **kwargs)
    elif readonly:
        target = Path(path).expanduser()
        if not target.is_file():
            # sqlite3 connects lazily and PRAGMA busy_timeout does not
            # touch the file, so without this check a missing-file
            # probe would "succeed" until its first real query.
            raise sqlite3.OperationalError(
                f"unable to open database file: {target} "
                "(read-only probe of a missing file)")
        uri = target.absolute().as_uri() + "?mode=ro"
        wal_sidecar = Path(f"{target}-wal")
        journal_sidecar = Path(f"{target}-journal")
        try:
            wal_bytes = wal_sidecar.stat().st_size
        except OSError:
            wal_bytes = 0
        if immutable or (immutable is None and wal_bytes == 0
                         and not journal_sidecar.exists()):
            # Nothing outside the main file to read: immutable keeps
            # the probe from creating -shm/-wal sidecars.
            uri += "&immutable=1"
        conn = sqlite3.connect(uri, uri=True, **kwargs)
    else:
        target = Path(path).expanduser()
        if str(target.parent) not in ("", "."):
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                # A parent component that is a file (or otherwise
                # uncreatable) is sqlite's "unable to open", not
                # a leaked FileExistsError from mkdir (wave 66).
                raise sqlite3.OperationalError(
                    f"unable to open database file: {target} "
                    f"(parent directory unusable: {exc})") from exc
        conn = sqlite3.connect(str(target), **kwargs)
    if row_factory is not None:
        conn.row_factory = row_factory
    try:
        conn.execute(f"PRAGMA busy_timeout={int(busy_timeout_ms)}")
        if not readonly:
            if foreign_keys:
                conn.execute("PRAGMA foreign_keys=ON")
            if wal:
                conn.execute("PRAGMA journal_mode=WAL")
            if synchronous:
                conn.execute(f"PRAGMA synchronous={synchronous}")
    except sqlite3.Error:
        conn.close()
        raise
    return conn


class ThreadLocalSQLite:
    """One hardened connection per thread over one organ-owned file.

    The organ stores (travel watches/groups/itinerary/clients, commerce
    carts/stores) each opened a bare ``sqlite3.connect(path)``: default
    ``check_same_thread=True`` (a store built on the boot thread crashed
    with ``ProgrammingError`` the first time a group/scheduler lane touched
    it), no WAL (readers blocked the writer and vice versa), no
    ``busy_timeout`` pragma (parallel groups failed ``database is locked``
    instead of waiting), and rollback-journal durability.  This proxy is
    the drop-in replacement with the same ``execute``/``executemany``/
    ``executescript``/``commit``/``rollback``/``row_factory`` shape:

    * every thread gets its OWN :func:`connect_hardened` connection
      (WAL + ``synchronous=NORMAL`` + busy timeout + foreign keys), so
      reads run truly parallel and writers queue inside SQLite's bounded
      busy wait instead of crashing or starving;
    * a thread's implicit transaction is its own — one lane's
      ``commit()`` can never commit another lane's half-finished work
      (the shared-connection shape did exactly that);
    * ``:memory:`` stays ONE shared connection behind a lock (per-thread
      memory databases would each be empty); the lock serialises only
      that ephemeral shape, never a file store;
    * owner overrides are unlimited: ``NM_ORGAN_SQLITE_BUSY_TIMEOUT_MS``
      / ``NM_ORGAN_SQLITE_SYNCHRONOUS`` env pins, or constructor args.
      Capability is invariant — no profile gets a weaker store.
    """

    def __init__(self, path: str | os.PathLike[str], *,
                 busy_timeout_ms: int | None = None,
                 synchronous: str | None = None,
                 row_factory: Any = None) -> None:
        self.path = str(path)
        if busy_timeout_ms is None:
            raw = os.environ.get("NM_ORGAN_SQLITE_BUSY_TIMEOUT_MS", "").strip()
            busy_timeout_ms = int(raw) if raw.lstrip("-").isdigit() else 30000
        self._busy_timeout_ms = max(0, int(busy_timeout_ms))
        self._synchronous = (
            synchronous
            or os.environ.get("NM_ORGAN_SQLITE_SYNCHRONOUS", "").strip()
            or "NORMAL").upper()
        self._row_factory = row_factory
        self._local = threading.local()
        self._all: dict[int, sqlite3.Connection] = {}
        self._all_lock = threading.Lock()
        self._memory_lock = threading.RLock()
        self._memory_conn: sqlite3.Connection | None = None
        self._closed = False
        # Open eagerly on the constructing thread so a bad path fails at
        # construction (the bare-connect contract), not on first use.
        self._connection()

    def _open(self) -> sqlite3.Connection:
        conn = connect_hardened(
            self.path, wal=self.path != ":memory:",
            busy_timeout_ms=self._busy_timeout_ms,
            synchronous=self._synchronous,
            row_factory=self._row_factory)
        with self._all_lock:
            self._all[threading.get_ident()] = conn
        return conn

    def _connection(self) -> sqlite3.Connection:
        if self._closed:
            raise sqlite3.ProgrammingError("ThreadLocalSQLite is closed")
        if self.path == ":memory:":
            if self._memory_conn is None:
                self._memory_conn = self._open()
            return self._memory_conn
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = self._open()
            self._local.conn = conn
        return conn

    @property
    def row_factory(self) -> Any:
        return self._row_factory

    @row_factory.setter
    def row_factory(self, factory: Any) -> None:
        self._row_factory = factory
        with self._all_lock:
            conns = list(self._all.values())
        for conn in conns:
            conn.row_factory = factory

    def _guard(self):
        # Only the shared :memory: shape serialises; file stores run
        # parallel on per-thread connections.
        return self._memory_lock if self.path == ":memory:" else _null_guard()

    def execute(self, sql: str, params: Any = ()) -> sqlite3.Cursor:
        with self._guard():
            return self._connection().execute(sql, params)

    def executemany(self, sql: str, seq: Any) -> sqlite3.Cursor:
        with self._guard():
            return self._connection().executemany(sql, seq)

    def executescript(self, script: str) -> sqlite3.Cursor:
        with self._guard():
            return self._connection().executescript(script)

    def cursor(self) -> sqlite3.Cursor:
        return self._connection().cursor()

    def commit(self) -> None:
        with self._guard():
            self._connection().commit()

    def rollback(self) -> None:
        with self._guard():
            self._connection().rollback()

    @property
    def in_transaction(self) -> bool:
        return self._connection().in_transaction

    def connection_count(self) -> int:
        with self._all_lock:
            return len(self._all)

    def journal_mode(self) -> str:
        row = self._connection().execute("PRAGMA journal_mode").fetchone()
        return str(row[0]) if row else ""

    def close(self) -> None:
        self._closed = True
        with self._all_lock:
            conns = list(self._all.values())
            self._all.clear()
        for conn in conns:
            with suppress(Exception):
                conn.close()
        self._memory_conn = None


@contextmanager
def _null_guard() -> Iterator[None]:
    yield


def organ_connection(path: str | os.PathLike[str], **kwargs: Any) -> ThreadLocalSQLite:
    """The one way an organ opens its own SQLite file (see
    :class:`ThreadLocalSQLite`).  Replaces every bare ``sqlite3.connect``
    in commerce/travel organ stores."""
    return ThreadLocalSQLite(path, **kwargs)


def atomic_write_bytes(path: str | os.PathLike[str], data: bytes) -> Path:
    """Write ``data`` to ``path`` atomically and durably.

    Unique tmp in the target directory -> write -> fsync -> os.replace
    -> directory fsync. A crash leaves either the old file or the new
    one, never a torn half-write; concurrent writers never share a tmp
    name. Raises on failure (a swallowed error would lie about
    durability) and removes its tmp.
    """
    target = Path(path).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=target.name + ".tmp-", dir=str(target.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, target)
    except BaseException:  # noqa: BLE001 — cleanup partials, then re-raise
        with suppress(OSError):
            os.unlink(tmp)
        raise
    fsync_dir(target.parent)
    return target


class _WriteTimeoutState:
    """Per-sweep write-wait accounting for :meth:`Database.write_timeout`.

    ``deferred`` counts the writes that timed out inside the block —
    the caller reports it, so a deferred write is visible, never
    silent. A timed-out write is cancelled on the writer (it never
    applies late); the caller retries it on its next pass, which is
    only sound for idempotent bookkeeping — never for a write whose
    effect must land exactly once, right now.

    ``wedged`` is set on the first timeout in the block: later waits
    in the same block fail fast (counted, same error) instead of
    burning another full wait re-proving a writer that is already
    known wedged. The next block starts un-wedged and re-probes.
    """

    def __init__(self) -> None:
        self.deferred = 0
        self.wedged = False


class Database:
    """Thread-safe SQLite database with migrations, WAL, and metrics.

        db = Database("data/nomorals.db")
        db.migrate()
        with db.transaction():
            db.execute("INSERT INTO t (a) VALUES (?)", (1,))
        rows = db.query("SELECT * FROM t WHERE a > ?", (0,))
    """

    def __init__(
        self,
        path: str | os.PathLike[str] = ":memory:",
        *,
        wal: bool = True,
        busy_timeout_ms: int = 5000,
        synchronous: str = "NORMAL",
        foreign_keys: bool = True,
        cache_size_kb: int = 64_000,
        timeout: float = 30.0,
        readonly: bool = False,
        wal_autocheckpoint: int = 1000,
        slow_query_threshold_s: float | None = 5.0,
        journal_size_limit: int = 64 * 1024 * 1024,
        write_lock_timeout_s: float = _WRITE_LOCK_TIMEOUT_S,
        stmt_interrupt_s: float = _STALE_STMT_S,
        stale_txn_reap_s: float = _STALE_TXN_REAP_S,
        idle_txn_reap_s: float = _IDLE_TXN_REAP_S,
        idle_txn_reap_waiting_s: float = _IDLE_TXN_REAP_WAITING_S,
        lock_retry_attempts: int = _LOCK_RETRY_ATTEMPTS,
        watchdog_poll_s: float = _WATCHDOG_POLL_S,
    ) -> None:
        # Configurable bounds (defaults = historical constants, so
        # default behaviour is unchanged). 0 means unlimited/disabled
        # for each: no write-wait bound, no statement interrupt, no
        # idle/stale reap, unbounded lock retries.
        self.write_lock_timeout_s = float(write_lock_timeout_s)
        self.stmt_interrupt_s = float(stmt_interrupt_s)
        self.stale_txn_reap_s = float(stale_txn_reap_s)
        self.idle_txn_reap_s = float(idle_txn_reap_s)
        self.idle_txn_reap_waiting_s = float(idle_txn_reap_waiting_s)
        self.lock_retry_attempts = int(lock_retry_attempts)
        self.watchdog_poll_s = float(watchdog_poll_s)
        # NB: compare via str() — a caller may pass Path(":memory:") (e.g.
        # open_database() wraps its argument in Path first), and
        # Path(":memory:") == ":memory:" is False (Path never equals str).
        # The old comparison therefore treated an in-memory database as
        # file-backed with the literal path ":memory:", and the migration
        # lock then created a file named ":memory:.migrate.lock" — a name
        # containing ':' that Windows cannot check out, which broke EVERY
        # Windows clone of the repo (checkout failed, scripts/ missing).
        self.path = None if str(path) == ":memory:" else Path(path)
        self.wal = wal and self.path is not None
        self.busy_timeout_ms = busy_timeout_ms
        self.synchronous = synchronous
        self.foreign_keys = foreign_keys
        self.cache_size_kb = cache_size_kb
        self.readonly = readonly
        self._timeout = timeout
        self.wal_autocheckpoint = wal_autocheckpoint
        #: Log a warning (and bump the slow_queries stat) for any statement
        #: slower than this. None disables. Query observability: a bot that
        #: runs for weeks accrues slow queries silently without this.
        self.slow_query_threshold_s = slow_query_threshold_s
        #: Cap on the -wal sidecar in bytes. When the WAL rewinds, pages above
        #: this limit are returned to the filesystem instead of being held
        #: for reuse — the dev.to "WAL never shrinks" fix. 0 disables.
        self.journal_size_limit = journal_size_limit

        self._local = threading.local()
        self._write_lock = threading.RLock()
        #: Which thread holds _write_lock (ident/name/since), if any. With
        #: the write agents: this record is owned by the agents' transaction
        #: (the record's txn id) — the applying agent's own connection
        #: state (see _WriteAgents._sync_txn_state); the direct path (readonly
        #: databases) still sets it itself.
        self._write_lock_holder: dict[str, Any] | None = None
        #: Thread ident -> that thread's live connection (for
        #: interrupt_thread(): a stuck SQLite step on one thread is
        #: aborted from another via conn.interrupt()).
        self._by_thread: dict[int, sqlite3.Connection] = {}
        self._all_connections: list[sqlite3.Connection] = []
        self._all_lock = threading.Lock()
        #: Guards ``stats``: execute()/transaction() run on every worker
        #: thread and ``+=`` on a dict value is a read-modify-write.
        self._stats_lock = threading.Lock()
        self._closed = False
        self._depth = threading.local()
        #: Per-thread agents generation of the transaction that thread owns
        #: (set by transaction() after a successful begin). A restart
        #: between begin and the next routed call is loud, not silent:
        #: the transaction is gone and the caller is told so.
        self._txn_gen = threading.local()
        #: The write agents (None until the first routed write; readonly
        #: databases never get one). Guarded by _writer_lock.
        self._write_agents: _WriteAgents | None = None
        #: Per-table chained-write sequence (see _WriteSpace): the next
        #: sequence to assign when a caller submits a chained write.
        #: Guarded by _chain_seq_lock; the counter lives on the
        #: Database (one per space), so the order holds however many
        #: agents submit to it.
        self._chain_seq: dict[str, int] = {}
        self._chain_seq_lock = threading.Lock()
        self._writer_lock = threading.Lock()
        self._writer_generation = 0
        #: Monotonic timestamps of demand-driven (inline) writer
        #: restarts, for the restart-rate guard in _ensure_write_agents.
        #: Guarded by _writer_lock.
        self._writer_inline_restarts: collections.deque[float] = (
            collections.deque())
        #: Shared-cache URI for :memory: databases: one per Database
        #: instance, fixed at construction (NOT id(self) — ids are reused
        #: after GC). Every connection of this instance (readers + writer
        #: agents) shares one in-memory database; two Database instances
        #: never share. Plain ":memory:" is per-connection.
        self._memory_uri = f"file:nomorals-mem-{next(_MEMORY_DB_COUNTER)}?mode=memory&cache=shared"

        self.stats = {
            "queries": 0,
            "writes": 0,
            "transactions": 0,
            "retries": 0,
            "errors": 0,
            "slow_queries": 0,
            "query_seconds": 0.0,
        }

        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        # Open eagerly so configuration errors surface at construction.
        self._connection()

    # ── connection management ────────────────────────────────────────────────
    def _connection(self) -> sqlite3.Connection:
        if self._closed:
            raise StorageError("database is closed")
        conn: sqlite3.Connection | None = getattr(self._local, "conn", None)
        if conn is not None:
            return conn
        target = self._memory_uri if self.path is None else str(self.path)
        # One hardened connect for every branch (H-30): the read-only
        # branch used to skip check_same_thread=False and build its URI
        # by string interpolation (a '?' or '#' in the path corrupted
        # the mode=ro query). _configure below still applies the full
        # pragma set (WAL, cache, mmap, ...).
        conn = connect_hardened(
            target,
            readonly=self.readonly and self.path is not None,
            timeout=self._timeout,
            busy_timeout_ms=self.busy_timeout_ms,
            foreign_keys=self.foreign_keys,
            isolation_level=None,  # autocommit; we drive transactions ourselves
            row_factory=sqlite3.Row,
            # A read-only Database is a long-lived reader: plain
            # mode=ro, so later WAL writes stay visible.
            immutable=False,
        )
        self._configure(conn)
        self._local.conn = conn
        with self._all_lock:
            self._all_connections.append(conn)
            self._by_thread[threading.get_ident()] = conn
        return conn

    def _configure(self, conn: sqlite3.Connection) -> None:
        pragmas = [
            ("busy_timeout", self.busy_timeout_ms),
            ("foreign_keys", "ON" if self.foreign_keys else "OFF"),
        ]
        if not self.readonly:
            pragmas += [
                ("journal_mode", "WAL" if self.wal else "DELETE"),
                ("synchronous", self.synchronous),
                ("cache_size", -self.cache_size_kb),
                ("temp_store", "MEMORY"),
                ("mmap_size", 256 * 1024 * 1024),
                ("journal_size_limit", self.journal_size_limit),
            ]
            if self.wal:
                pragmas.append(("wal_autocheckpoint", self.wal_autocheckpoint))
        for name, value in pragmas:
            try:
                conn.execute(f"PRAGMA {name}={value}")
            except sqlite3.Error as exc:  # pragma: no cover - platform dependent
                _log.debug("PRAGMA %s=%s failed: %s", name, value, exc)
        # WAL is attempted, not assumed: on filesystems that can't hold the
        # -shm sidecar (network shares, some FUSE mounts) SQLite silently
        # keeps the old journal mode. A WARN here beats a mysterious
        # "database is locked" three weeks later.
        if self.wal and not self.readonly:
            try:
                actual = conn.execute("PRAGMA journal_mode").fetchone()[0]
            except sqlite3.Error:  # pragma: no cover - introspection only
                actual = "unknown"
            if str(actual).lower() == "unknown":
                # Introspection itself failed (usually a lock held by a
                # concurrent migrator) — that is not evidence WAL failed;
                # a lying warning here trains operators to ignore real ones.
                _log.debug("could not read journal_mode (locked?)")
            elif str(actual).lower() != "wal":
                _log.warning(
                    "requested WAL journal mode but database is in %r mode; "
                    "concurrent readers will block writers",
                    actual,
                )

    def close(self) -> None:
        """Close every connection opened by any thread."""
        self._closed = True
        agents = self._write_agents
        if agents is not None:
            agents.stop()
            self._write_agents = None
        with self._all_lock:
            connections, self._all_connections = self._all_connections, []
            self._by_thread.clear()
        for conn in connections:
            try:
                conn.close()
            except sqlite3.Error as e:  # pragma: no cover
                _log.debug("connection close failed during teardown: %s", e)
        self._local.conn = None

    def release_thread(self) -> None:
        """Close and forget the calling thread's connection.

        Connections are per-thread (``threading.local``) and registered in
        ``_all_connections`` so ``close()`` can tear everything down. When a
        *one-shot* worker thread dies (typing keepalive, delayed reply,
        book build, …) its thread-local entry is dropped but the registered
        connection object — and its file descriptor — lives on until
        process exit. One leaked fd per short-lived thread adds up on a
        bot that runs for weeks, so those threads call this in a ``finally``
        block. Long-lived pool threads must NOT call it; the next
        ``_connection()`` lazily reopens, so a stray call is harmless but
        pointless.
        """
        conn = getattr(self._local, "conn", None)
        self._local.conn = None
        if conn is None:
            return
        with self._all_lock:
            if conn in self._all_connections:
                self._all_connections.remove(conn)
            self._by_thread.pop(threading.get_ident(), None)
        try:
            conn.close()
        except sqlite3.Error:  # pragma: no cover - close is best-effort here
            _log.debug("thread connection close failed", exc_info=True)

    def interrupt_thread(self, ident: int) -> bool:
        """Abort a pending SQLite step on another thread's connection.

        ``sqlite3.Connection.interrupt()`` is the one safe cross-thread
        prod: a worker stuck inside a long stepping loop (fetchall over
        a huge result) aborts at the next step with
        ``OperationalError("interrupted")`` — measured 0.19s — and its
        transaction() finally-block then rolls back and releases the
        write lock, so the abandoned thread unwinds instead of
        lingering with the lock held. It does NOT abort a step blocked
        inside a user-defined function (SQLite only checks the flag
        between VDBE steps) — that limitation is real and named here.
        Never raises; False when the thread has no live connection.

        With the write agents the stuck step usually runs on an AGENT's
        connection, not the worker's own: when *ident* owns the job an
        agent is currently applying, that agent's connection is
        interrupted (and the owner's queued jobs are cancelled so their
        waits unwind immediately). A worker's own connection is
        interrupted first — a stuck read on it is the worker's own step.
        An idle agent connection is NOT interrupted: a stale interrupt
        flag would abort the next innocent agent's statement.
        """
        try:
            interrupted = False
            with self._all_lock:
                conn = self._by_thread.get(int(ident))
            if conn is not None:
                conn.interrupt()
                interrupted = True
            agents = self._write_agents
            if agents is not None:
                if agents.current_job_owner() == int(ident):
                    agent_conn = agents.current_job_connection()
                    if agent_conn is not None and agent_conn is not conn:
                        agent_conn.interrupt()
                        interrupted = True
                if agents.cancel_pending(int(ident)) > 0:
                    interrupted = True
            return interrupted
        except Exception:  # noqa: BLE001 - teardown is best-effort
            _log.debug("interrupt_thread failed", exc_info=True)
            return False

    def lock_state(self) -> dict[str, Any]:
        """Snapshot of the DB lock state for a stuck-call report.

        Names the write-lock holder (thread + how long held), the
        journal mode actually achieved, the WAL sidecar size, and how
        many connections hold an open transaction — the facts that
        decide whether a stuck job is lock-blocked, WAL-starved, or
        elsewhere. Never raises; best-effort reads only.
        """
        holder: dict[str, Any] | None = None
        with self._all_lock:
            raw = self._write_lock_holder
            if raw is not None:
                holder = {
                    "thread": str(raw.get("name") or raw.get("ident") or "?"),
                    "ident": raw.get("ident"),
                    "held_s": round(time.monotonic() - float(
                        raw.get("since") or time.monotonic()), 1),
                }
            open_txns = 0
            for conn in list(self._all_connections):
                try:
                    if conn.in_transaction:
                        open_txns += 1
                except Exception:  # noqa: BLE001 - closed conn
                    pass
            n_conns = len(self._all_connections)
        # With the write agents the holder is the transaction's OWNER
        # thread (its name stays in "thread", as before); the agent
        # holding the transaction + the statement it is applying are
        # extra fields.
        agents = self._write_agents
        if holder is not None and agents is not None:
            work = agents.current_work()
            holder["writer_thread"] = (work or {}).get("agent") or "nm-db-agent"
            holder["writer_ident"] = (work or {}).get("agent_ident")
            holder["current_sql"] = work.get("sql", "") if work else ""
        try:
            journal = self.journal_mode()
        except Exception:  # noqa: BLE001
            journal = "unknown"
        try:
            wal_bytes = self.wal_size_bytes()
        except Exception:  # noqa: BLE001
            wal_bytes = -1
        return {
            "write_lock_holder": holder,
            "journal_mode": journal,
            "wal_bytes": wal_bytes,
            "connections": n_conns,
            "open_transactions": open_txns,
        }

    # ── write agents ─────────────────────────────────────────────────────
    def _start_write_agents(self) -> _WriteAgents:
        """Create + start fresh write agents. Caller must hold _writer_lock."""

        self._writer_generation += 1
        agents = _WriteAgents(self, generation=self._writer_generation)
        self._write_agents = agents
        agents.start()
        return agents

    def _ensure_write_agents(self) -> _WriteAgents:
        """The live write agents, starting them lazily on first write.

        Readonly databases never get one (None is returned by the
        callers' readonly check, not here). A DEAD pool is restarted
        inline, on the write path, instead of failing every write
        until the db-agent's next poll — the recovery is the same
        explicit ``restart_write_agents()``, triggered by demand
        instead of poll. The restart is bounded by the inline-restart
        guard: a rapidly-dying pool means a poisoned database, and
        past the guard the loud failure returns (the db-agent's
        supervise loop stays the backstop).
        """

        agents = self._write_agents
        if agents is not None and agents.is_alive():
            return agents
        with self._writer_lock:
            agents = self._write_agents
            if agents is not None and agents.is_alive():
                return agents
            if agents is not None:
                if self._inline_restart_allowed():
                    dead_error = agents.dead_error
                    _log.warning(
                        "database write agents dead (%s) — restarting "
                        "inline on the write path",
                        dead_error or "no error recorded")
                    self._restart_write_agents_locked()
                    self._bump_stat("writer_inline_restarts")
                    fresh = self._write_agents
                    assert fresh is not None  # noqa: S101 - restart just started one
                    return fresh
                raise StorageError(
                    "database write agents are dead"
                    + (f" ({agents.dead_error})" if agents.dead_error else "")
                    + " — inline restart refused: restarting too fast, "
                    "the database may be poisoned; "
                    "call restart_write_agents()")
            if self._closed:
                raise StorageError("database is closed")
            return self._start_write_agents()

    def _inline_restart_allowed(self) -> bool:
        """True when the inline-restart guard permits one more restart.

        Caller must hold _writer_lock. Counts restarts inside the
        guard window; records this one when allowed.
        """
        now = time.monotonic()
        restarts = self._writer_inline_restarts
        while restarts and now - restarts[0] > _INLINE_RESTART_WINDOW_S:
            restarts.popleft()
        if _INLINE_RESTART_MAX and len(restarts) >= _INLINE_RESTART_MAX:
            return False
        restarts.append(now)
        return True

    def _restart_write_agents_locked(self) -> bool:
        """Restart DEAD write agents. Caller must hold _writer_lock.

        Stops the old pool and closes every sub-agent connection
        (rolling back any dangling transaction they held and releasing
        the file lock), then starts a fresh pool. Returns False when
        the current pool is alive (nothing to restart). Any transaction
        a caller had open across the restart is GONE — its next routed
        call raises StorageError naming the lost transaction instead of
        silently continuing outside one.
        """
        agents = self._write_agents
        if agents is not None and agents.is_alive():
            return False
        if agents is not None:
            agents.stop(reason="write agents restarted")
            for old in agents.agent_connections():
                with self._all_lock:
                    if old in self._all_connections:
                        self._all_connections.remove(old)
                    for ident, conn in list(self._by_thread.items()):
                        if conn is old:
                            self._by_thread.pop(ident, None)
                try:
                    old.close()
                except sqlite3.Error as exc:
                    _log.debug("old agent connection close failed: %s", exc)
        self._start_write_agents()
        return True

    def restart_write_agents(self) -> bool:
        """Restart DEAD write agents (explicit operator recovery).

        Same recovery as the inline restart in :meth:`_ensure_write_agents`,
        on the operator's call instead of the write path's. Raises
        StorageError when the database is closed.
        """

        if self._closed:
            raise StorageError("database is closed")
        with self._writer_lock:
            return self._restart_write_agents_locked()

    def _in_routed_txn(self) -> bool:
        """True when this thread owns a transaction on the write agents.

        Covers both shapes: a transaction() block (thread-local depth)
        and a manual BEGIN issued via execute() (the agents' txn_owner
        is this thread). While True, every statement — reads included —
        routes to the owning agent's connection, so the transaction
        sees its own writes.
        """

        if getattr(self._depth, "value", 0) > 0:
            return True
        agents = self._write_agents
        return agents is not None and agents.txn_owner == threading.get_ident()

    def _check_txn_generation(self) -> None:
        """Fail loudly if the write agents were restarted mid-transaction.

        Also the loud end of a watchdog reap: the reaper bumps the writer
        epoch exactly like a restart moves it, so the owner's next routed
        call — or the ``transaction()`` exit check — raises here instead
        of continuing outside the transaction it thought it held. The
        message names which of the two took the transaction, because
        "restarted" would send the owner hunting a restart that never
        happened.
        """

        if getattr(self._depth, "value", 0) <= 0:
            return
        agents = self._write_agents
        gen = getattr(self._txn_gen, "value", None)
        if agents is not None and gen is not None and gen != agents.generation:
            if agents.generation_reason == "watchdog":
                raise StorageError(
                    "transaction was rolled back by the stale-transaction "
                    "watchdog; the transaction was lost")
            raise StorageError(
                "write agents were restarted; the transaction was lost")

    def _invalidate_writer_generation(self, reason: str) -> None:
        """Advance the writer epoch, invalidating every open transaction.

        Called by the write agents' stale-transaction reaper and by
        ``_WriteAgents._apply``'s poison arm (an interrupted statement
        inside a transaction is rolled back there): after the rollback,
        the owner's next routed call — or its ``transaction()`` exit —
        must fail loudly via :meth:`_check_txn_generation` instead of
        continuing outside the transaction it thought it held. The
        agents and their connections stay alive; only the epoch moves,
        exactly as a restart moves it, and the invariant
        ``agents.generation == _writer_generation`` is kept so a later
        real restart can never reuse a bumped value.
        """

        with self._writer_lock:
            self._writer_generation += 1
            agents = self._write_agents
            if agents is not None:
                agents.note_generation_bump(self._writer_generation, reason)

    def _holder_timeout_error(self, what: str,
                              timeout: float | None = None) -> StorageError:
        """The bounded-acquire error, naming the holder like c5bebb95.

        Names the holder's thread (a scheduler worker's name carries
        its job: ``sched-job-<job-name>-<run>``), how long it has held
        the lock, AND what it is doing (the statement kind + SQL from
        the agents' current work) — a lock nobody can identify is half
        the defect. ``retryable=False``: a stuck holder is not
        transient — retrying just burns another 30s wait against the
        same holder, which is exactly what selfheal's learned 'retry'
        fix did to this error (live 2026-12-03).
        """
        waited = (timeout if timeout is not None
                  else self.write_lock_timeout_s or float("inf"))
        agents = self._write_agents
        work = agents.current_work() if agents is not None else None
        if work is not None:
            who = work.get("thread") or work.get("ident") or "?"
            held = float(work.get("held_s") or 0.0)
            kind = str(work.get("kind") or "")
            sql = str(work.get("sql") or "")
            doing = f" — {kind}: {sql!r}" if sql else (
                f" — {kind} (writer idle)" if kind else "")
            return StorageError(
                f"database write lock held by thread {who} for {held:.1f}s "
                f"(>{waited:g}s wait){doing} — a previous job may have "
                "been abandoned mid-transaction",
                retryable=False)
        return StorageError(
            f"database write for {what} timed out after "
            f"{waited:g}s (write agents did not respond)",
            retryable=False)

    def _convert_execute_error(self, exc: BaseException) -> BaseException:
        """Map a raw error delivered by the agents onto the public types."""

        if isinstance(exc, (StorageError, ConstraintViolation)):
            return exc
        if isinstance(exc, sqlite3.IntegrityError):
            return ConstraintViolation(str(exc))
        if isinstance(exc, sqlite3.OperationalError):
            return StorageError(str(exc), retryable=_is_retryable_sqlite(exc))
        if isinstance(exc, sqlite3.Error):
            return StorageError(str(exc))
        return exc

    def _enqueue_job(self, kind: str, sql: str, params: Any,
                     *, fire_and_forget: bool = False,
                     chain_table: str | None = None,
                     on_done: Any = None) -> _WriteJob:
        """Build + take a job for this thread into the live agents' space.

        One retry on the dead-agents race: the pool can die between
        ``_ensure_write_agents`` returning it and ``enqueue`` — re-ensure
        (which restarts it inline) and enqueue once. Only the
        dead-agents error retries: a generation mismatch means the
        caller's transaction is gone, and that stays loud.

        ``chain_table`` orders a hash-chained write: the job carries
        the next per-table sequence, assigned here, so the space lands
        chained writes in link order without the caller waiting for
        the apply (see _WriteSpace).
        """

        agents = self._ensure_write_agents()
        chain_seq = 0
        if chain_table is not None:
            with self._chain_seq_lock:
                chain_seq = self._chain_seq.get(chain_table, 0)
                self._chain_seq[chain_table] = chain_seq + 1
        job = _WriteJob(kind, sql, params, threading.get_ident(),
                        threading.current_thread().name, agents.generation,
                        fire_and_forget=fire_and_forget,
                        chain_table=chain_table, chain_seq=chain_seq,
                        on_done=on_done)
        try:
            agents.enqueue(job)
        except StorageError as exc:
            if "write agents are dead" not in str(exc):
                raise
            agents = self._ensure_write_agents()
            job = _WriteJob(kind, sql, params, threading.get_ident(),
                            threading.current_thread().name,
                            agents.generation,
                            fire_and_forget=fire_and_forget,
                            chain_table=chain_table, chain_seq=chain_seq,
                        on_done=on_done)
            agents.enqueue(job)
        return job

    def _wait_job(self, job: _WriteJob, *, what: str,
                  timeout: float | None = None) -> Any:
        """Wait for a job, converting its outcome (or a timeout) loudly."""
        if timeout is None:
            timeout = getattr(self._local, "write_timeout_s", None)
        if timeout is None:
            timeout = self.write_lock_timeout_s or None
        state = getattr(self._local, "write_timeout_state", None)
        if state is not None and state.wedged:
            # Smart re-probe: if the write agents are STILL holding a transaction
            # or active job, fail fast in 0ms as designed. If the writer is now
            # completely idle, un-wedge and let this job run!
            agents = self._write_agents
            still_held = (
                agents is not None
                and (agents.txn_owner is not None or agents.current_job_owner() is not None)
            )
            if still_held:
                job.cancelled = True
                if agents is not None:
                    agents._space.discard(job)
                state.deferred += 1
                raise self._holder_timeout_error(what, timeout)
            state.wedged = False
        if not job.event.wait(timeout):
            job.cancelled = True
            agents = self._write_agents
            if agents is not None:
                agents._space.discard(job)
            if state is not None:
                state.deferred += 1
                state.wedged = True
            raise self._holder_timeout_error(what, timeout)
        if job.error is not None:
            raise self._convert_execute_error(job.error)
        return job.result

    @contextmanager
    def write_timeout(self, seconds: float) -> Iterator[_WriteTimeoutState]:
        prev_timeout = getattr(self._local, "write_timeout_s", None)
        prev_state = getattr(self._local, "write_timeout_state", None)
        state = _WriteTimeoutState()
        # Inherit tighter bound when nested inside a stricter outer block
        effective = max(0.0, float(seconds))
        if prev_timeout is not None:
            effective = min(effective, float(prev_timeout))
        # Inherit the wedged flag when nested inside a wedged outer
        # block: a nested block's first wait would otherwise pay the
        # full bound again even though the writer is still held (the
        # outer block already proved it) — a finishing move used to
        # pay the bound once per nested write (persist, settle,
        # credit, XP) instead of once per turn. _wait_job re-probes
        # the writer before trusting the flag, so an idle writer
        # still un-wedges and runs the job.
        if prev_state is not None and prev_state.wedged:
            state.wedged = True
        self._local.write_timeout_s = effective
        self._local.write_timeout_state = state
        try:
            yield state
        finally:
            if prev_state is not None:
                prev_state.deferred += state.deferred
                if state.wedged:
                    prev_state.wedged = True
            self._local.write_timeout_s = prev_timeout
            self._local.write_timeout_state = prev_state

    def _routed_execute(self, sql: str, params: Any = ()) -> _RoutedCursor:
        self._check_txn_generation()
        job = self._enqueue_job("stmt", sql, params)
        return self._wait_job(job, what=f"statement {sql[:60]!r}")

    def _routed_executemany(self, sql: str, seq: Any) -> _RoutedCursor:
        self._check_txn_generation()
        rows = list(seq)
        job = self._enqueue_job("executemany", sql, rows)
        return self._wait_job(job, what=f"statement {sql[:60]!r}")

    def _routed_script(self, script: str) -> None:
        self._check_txn_generation()
        job = self._enqueue_job("script", script, ())
        self._wait_job(job, what="script")

    def _routed_txn_control(self, sql: str) -> _RoutedCursor:
        """BEGIN/COMMIT/ROLLBACK/SAVEPOINT/RELEASE issued via execute()."""

        word = _sql_first_word(sql)
        if word == "BEGIN":
            self._check_txn_generation()
            job = self._enqueue_job("begin", sql, ())
            return self._wait_job(job, what="transaction begin")
        if word in ("COMMIT", "ROLLBACK", "END"):
            job = self._enqueue_job(word.lower() if word != "END" else "commit",
                                    sql, ())
            result = self._wait_job(job, what=f"transaction {word.lower()}")
            return result
        self._check_txn_generation()
        job = self._enqueue_job("stmt", sql, ())
        return self._wait_job(job, what=f"statement {sql[:60]!r}")

    def _agents_begin(self, *, immediate: bool) -> None:
        """Open a transaction on the write agents (bounded wait)."""

        sql = "BEGIN IMMEDIATE" if immediate else "BEGIN"
        job = self._enqueue_job("begin", sql, ())
        self._wait_job(job, what="transaction begin")

    def _agents_close(self, kind: str) -> None:
        """Close a transaction on the write agents; best-effort like _safe.

        Waits in _WRITE_LOCK_TIMEOUT_S slices (3 max) with loud logging,
        then gives up — the transaction stays open on the writer and the
        holder naming + the next begin's failure surface it. Never raises
        out of a transaction() exit path. A close job is never cancelled:
        a close that never applies wedges the agents forever.
        """

        agents = self._write_agents
        if agents is None or not agents.is_alive():
            return
        try:
            job = _WriteJob(kind, kind.upper(), (),
                            threading.get_ident(), threading.current_thread().name,
                            agents.generation)
            agents.enqueue(job)
        except StorageError as exc:
            _log.warning("transaction %s not enqueued: %s", kind, exc)
            return
        for _ in range(3):
            if job.event.wait(self.write_lock_timeout_s or None):
                if job.error is not None:
                    _log.warning("transaction %s failed: %s", kind, job.error)
                return
            _log.warning("transaction %s close wait exceeded %gs (writer busy?)",
                         kind, self.write_lock_timeout_s)
        _log.warning(
            "transaction %s close abandoned after %gs; the write agents "
            "still hold the transaction", kind, 3 * self.write_lock_timeout_s)

    def __enter__(self) -> Database:
        return self
    def __exit__(self, *exc: object) -> None:
        self.close()

    @property
    def is_memory(self) -> bool:
        return self.path is None

    def connection_count(self) -> int:
        with self._all_lock:
            return len(self._all_connections)

    def _bump_stat(self, key: str, amount: float = 1) -> None:
        """Thread-safe stats increment (see ``_stats_lock``)."""
        with self._stats_lock:
            self.stats[key] = self.stats.get(key, 0) + amount

    # ── execution ────────────────────────────────────────────────────────────
    def _with_lock_retry(self, fn: Callable[[], Any]) -> Any:
        """Run ``fn``; retry when SQLite reports the database as locked/busy.

        SQLite's own ``busy_timeout`` usually absorbs contention, but a second
        process, a second :class:`Database` on the same file, or a long
        checkpoint can hold the write lock past the timeout. Retrying here
        (bounded, with backoff + jitter) turns those transient collisions into
        a short pause instead of a failed write.
        """
        attempt = 0
        while True:
            try:
                return fn()
            except sqlite3.OperationalError as exc:
                if not _is_retryable_sqlite(exc) or (self.lock_retry_attempts and attempt + 1 >= self.lock_retry_attempts):
                    raise
                attempt += 1
                self._bump_stat("retries")
                _log.debug("database is locked, retry %d/%d", attempt, self.lock_retry_attempts - 1)
                time.sleep(_lock_retry_delay(attempt))

    def execute(self, sql: str, params: Sequence[Any] | dict[str, Any] = ()) -> sqlite3.Cursor | _RoutedCursor:
        """Run a single statement. Returns the cursor (use ``.lastrowid``/``.rowcount``).

        Writes — and every statement inside a transaction, or on a
        :memory: database — route to the write agents and return a
        :class:`_RoutedCursor` over the materialized rows; plain reads on
        a file-backed database run directly on the caller's WAL connection.
        """
        if not self.readonly and (
                self._in_routed_txn() or self.path is None or _is_write_sql(sql)):
            if _is_txn_control_sql(sql):
                return self._routed_txn_control(sql)
            result = self._routed_execute(sql, params)
            _observe_statement()
            return result
        started = time.perf_counter()
        try:
            cursor = self._with_lock_retry(lambda: self._connection().execute(sql, params))
        except sqlite3.IntegrityError as exc:
            self._bump_stat("errors")
            raise ConstraintViolation(str(exc)) from exc
        except sqlite3.OperationalError as exc:
            self._bump_stat("errors")
            raise StorageError(str(exc), retryable=_is_retryable_sqlite(exc)) from exc
        except sqlite3.Error as exc:
            self._bump_stat("errors")
            raise StorageError(str(exc)) from exc
        finally:
            elapsed = time.perf_counter() - started
            self._bump_stat("queries")
            self._bump_stat("query_seconds", elapsed)
            self._note_slow(sql, elapsed)
        if sql.lstrip()[:6].upper() in {"INSERT", "UPDATE", "DELETE", "REPLAC"}:
            self._bump_stat("writes")
        _observe_statement()
        return cursor

    def submit(self, sql: str,
               params: Sequence[Any] | dict[str, Any] = (),
               *, chain_table: str | None = None,
               on_done: Any = None) -> None:
        """Hand a write to the DB agent and return immediately.

        The owner's design: a DB agent that every other agent writes
        TO — it handles the writing itself, so the others keep working
        without queueing. ``submit`` IS that hand-off: the write is
        taken into the write agents' space and this call
        returns at once, never waiting on the write lock. Use it for
        writes that do not need a result — benchmark records,
        trajectory records, history purges — never for a write whose
        row id / rowcount the next line uses (that is what ``execute``
        is for). Best-effort by design: if the agents later fail the
        write it is logged by the agents and counted in stats
        (``submit_errors`` / ``submit_dropped``), never raised to the
        caller. Raises StorageError when called inside a routed
        transaction (a fire-and-forget write has no ordering against
        the transaction's statements), for transaction-control SQL,
        or on a readonly or closed database.

        ``chain_table`` orders a hash-chained write: the write carries
        the next per-table sequence, so the space lands chained writes
        in link order — the drop returns at once and the chain still
        follows link order, because the ordering lives in the space,
        not in the caller waiting for the apply.
        """

        if self.readonly:
            raise StorageError("cannot submit writes to a readonly database")
        if self._in_routed_txn():
            raise StorageError(
                "cannot submit a fire-and-forget write inside a "
                "transaction — use execute() so it orders with the "
                "transaction's statements")
        if _is_txn_control_sql(sql):
            raise StorageError(
                "cannot submit transaction-control SQL fire-and-forget "
                "— use transaction()")
        self._enqueue_job("stmt", sql, params, fire_and_forget=True,
                          chain_table=chain_table, on_done=on_done)

    def drain(self, timeout: float = 5.0) -> bool:
        """Wait until every write submitted so far has been applied.

        The test seam + graceful-shutdown helper for ``submit``: a
        caller that submitted fire-and-forget writes and then needs
        them durable (a test asserting the row landed, a shutdown
        flushing before exit) calls drain() instead of waiting per
        write. Returns True when the agents are idle (nothing in the
        space, in flight, or waiting on a transaction), False on timeout.
        Never raises.
        """

        if self._closed:
            return False
        try:
            agents = self._ensure_write_agents()
        except StorageError:
            return False
        deadline = time.monotonic() + max(0.0, timeout)
        while True:
            if agents.is_idle():
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.05)

    def _note_slow(self, sql: str, elapsed: float) -> None:
        """Record and warn on statements slower than the configured threshold."""
        threshold = self.slow_query_threshold_s
        if threshold is None or elapsed < threshold:
            return
        self._bump_stat("slow_queries")
        preview = " ".join(sql.split())[:160]
        _log.warning("slow query (%.2fs > %.2fs): %s", elapsed, threshold, preview)

    def executemany(self, sql: str, seq: Iterable[Sequence[Any]]) -> sqlite3.Cursor | _RoutedCursor:
        if not self.readonly:
            result = self._routed_executemany(sql, seq)
            _observe_statement()
            return result
        started = time.perf_counter()
        try:
            cursor = self._with_lock_retry(lambda: self._connection().executemany(sql, list(seq)))
        except sqlite3.IntegrityError as exc:
            self._bump_stat("errors")
            raise ConstraintViolation(str(exc)) from exc
        except sqlite3.OperationalError as exc:
            self._bump_stat("errors")
            raise StorageError(str(exc), retryable=_is_retryable_sqlite(exc)) from exc
        except sqlite3.Error as exc:
            self._bump_stat("errors")
            raise StorageError(str(exc)) from exc
        finally:
            elapsed = time.perf_counter() - started
            self._bump_stat("queries")
            self._bump_stat("query_seconds", elapsed)
            self._note_slow(sql, elapsed)
        self._bump_stat("writes")
        _observe_statement()
        return cursor

    def executescript(self, script: str) -> None:
        """Run a multi-statement script OUTSIDE any transaction.

        Warning: :meth:`sqlite3.Connection.executescript` issues an implicit COMMIT
        before running. Never call this inside :meth:`transaction` — use
        :meth:`execute_statements` instead, which keeps atomicity.
        """
        # Fail fast instead of deadlocking: the write agents defer script
        # jobs while a transaction is open, so executescript inside a
        # transaction waits out the whole write-lock timeout and then
        # raises the holder error. The same-thread check covers both
        # transaction() (thread-local depth) and a manual BEGIN issued via
        # execute() (the agents' recorded owner).
        agents = self._write_agents
        if self.in_transaction or (
                agents is not None
                and agents.txn_owner == threading.get_ident()):
            raise StorageError(
                "executescript() cannot run inside transaction() — the "
                "write agents defer script jobs while a transaction is "
                "open, so this would wait out the write-lock timeout; use "
                "execute_statements() instead, which keeps atomicity")
        if not self.readonly:
            self._routed_script(script)
            _observe_statement()
            return
        try:
            self._connection().executescript(script)
        except sqlite3.Error as exc:
            self._bump_stat("errors")
            raise StorageError(str(exc)) from exc
        _observe_statement()

    def execute_statements(self, script: str) -> int:
        """Run every statement in ``script`` individually, in the current transaction.

        This is the transaction-safe counterpart to :meth:`executescript`, and the
        only correct way to apply DDL migrations: a failure partway through leaves
        the surrounding transaction intact so the caller can roll the whole thing
        back. Returns the number of statements executed.
        """
        statements = split_sql(script)
        if not self.readonly:
            # One job for the whole script, applied statement by
            # statement on the writer's connection inside whatever
            # transaction is open — same atomicity and ordering as
            # execute() per statement, without a queue round-trip
            # (enqueue + wait + lock churn) per statement.  A fresh
            # migrate() is ~850 statements across 97 migrations;
            # per-statement jobs made every fresh database (startup,
            # every test setUp) pay that churn (wave 67).
            self._check_txn_generation()
            job = self._enqueue_job("statements", "", statements)
            return int(self._wait_job(job, what="statement batch"))
        count = 0
        for statement in statements:
            self.execute(statement)
            count += 1
        return count

    def query(self, sql: str, params: Sequence[Any] | dict[str, Any] = ()) -> list[dict[str, Any]]:
        """Return every row as a dict."""
        return [_row_to_dict(row) for row in self.query_rows(sql, params)]

    def query_rows(self, sql: str, params: Sequence[Any] | dict[str, Any] = ()) -> list[sqlite3.Row]:
        cursor = self.execute(sql, params)
        try:
            return cursor.fetchall()
        finally:
            cursor.close()

    def iter_query_rows(self, sql: str, params: Sequence[Any] | dict[str, Any] = (),
                       *, chunk: int = 1000) -> Iterator[list[sqlite3.Row]]:
        """Yield a read's rows in `chunk`-sized batches (fetchmany).

        Same rows as :meth:`query_rows`, but no single ``fetchall()``
        materializes the whole result: each batch is its own step, so
        the watchdog's interrupt can abort between batches and memory
        stays bounded on wide scans (2026-12-04: the news poll's
        14-day title scan was the one unbounded read in the poll, and
        its ``fetchall()`` was the frame the 300s watchdog caught).
        The cursor is closed when the iterator is exhausted or
        abandoned. A routed read (inside a transaction) materializes
        its rows up front by construction — chunking still bounds what
        the caller holds at once.
        """
        size = max(1, int(chunk))
        cursor = self.execute(sql, params)
        try:
            while True:
                rows = cursor.fetchmany(size)
                if not rows:
                    return
                yield rows
        finally:
            cursor.close()

    def query_one(self, sql: str, params: Sequence[Any] | dict[str, Any] = ()) -> dict[str, Any] | None:
        cursor = self.execute(sql, params)
        try:
            row = cursor.fetchone()
        finally:
            cursor.close()
        return _row_to_dict(row) if row is not None else None

    def scalar(self, sql: str, params: Sequence[Any] | dict[str, Any] = (), default: Any = None) -> Any:
        """Return the first column of the first row, or ``default``.

        ``default`` is used both when there is no row *and* when the value is
        SQL NULL. That is deliberate: nearly every call site does
        ``int(db.scalar(...))``, and handing those a None turns a missing value
        into a TypeError somewhere far from here. Use :meth:`query_one` when you
        genuinely need to distinguish NULL from absent.
        """
        row = self.query_one(sql, params)
        if row is None:
            return default
        value = next(iter(row.values()), None)
        return default if value is None else value

    def insert(self, table: str, values: dict[str, Any]) -> int:
        """Insert one row, returning the new rowid."""
        columns = list(values)
        quoted = ", ".join('"' + c + '"' for c in columns)
        placeholders = ", ".join("?" for _ in columns)
        sql = f'INSERT INTO "{table}" ({quoted}) VALUES ({placeholders})'
        cursor = self.execute(sql, [values[c] for c in columns])
        return int(cursor.lastrowid or 0)

    def update(self, table: str, values: dict[str, Any], where: str, params: Sequence[Any] = ()) -> int:
        """Update rows; returns the number of rows changed."""
        if not values:
            return 0
        assignments = ", ".join(f'"{c}" = ?' for c in values)
        sql = f'UPDATE "{table}" SET {assignments} WHERE {where}'
        cursor = self.execute(sql, [*values.values(), *params])
        return cursor.rowcount

    def delete(self, table: str, where: str, params: Sequence[Any] = ()) -> int:
        cursor = self.execute(f'DELETE FROM "{table}" WHERE {where}', params)
        return cursor.rowcount

    # ── transactions ─────────────────────────────────────────────────────────
    @contextmanager
    def transaction(self, *, immediate: bool = True) -> Iterator[Database]:
        """Re-entrant transaction. Nested calls become SAVEPOINTs.

        ``immediate=True`` acquires the write lock at BEGIN, so two writers fail
        fast rather than deadlocking after doing half their work. Writes go
        through the write agents (see the module docstring): the begin waits
        in the agents' space with the same 30s bound, and the holder named
        on timeout is the transaction's owner thread.
        """
        depth = getattr(self._depth, "value", 0)
        if depth > 0:
            savepoint = f"sp_{depth}"
            self.execute(f"SAVEPOINT {savepoint}")
            self._depth.value = depth + 1
            try:
                yield self
            except BaseException:  # noqa: BLE001 — rollback, then re-raise
                # BaseException, not Exception: a KeyboardInterrupt /
                # SystemExit / CancelledError escaping the body must
                # roll the savepoint back like any other failure —
                # skipping this arm used to leave the savepoint (and
                # the outer transaction) open on the writer forever.
                # Cleanup is best-effort: if the watchdog already
                # rolled the whole transaction back, ROLLBACK TO /
                # RELEASE fail too — the original exception is the
                # one that must propagate, and depth must restore
                # either way (a leaked depth poisons every later
                # routed call on this thread with a generation error).
                for _sql in (f"ROLLBACK TO {savepoint}",
                             f"RELEASE {savepoint}"):
                    try:
                        self.execute(_sql)
                    except Exception:  # noqa: BLE001 - see above
                        _log.debug("savepoint cleanup %s failed",
                                   _sql, exc_info=True)
                raise
            else:
                self.execute(f"RELEASE {savepoint}")
            finally:
                self._depth.value = depth
            return

        if self.readonly:
            with self._transaction_direct(immediate=immediate) as handle:
                yield handle
            return

        self._agents_begin(immediate=immediate)
        self._depth.value = 1
        agents = self._write_agents
        self._txn_gen.value = agents.generation if agents is not None else None
        self._bump_stat("transactions")
        try:
            yield self
        except BaseException:  # noqa: BLE001 — rollback, then re-raise
            # BaseException, not Exception: see the savepoint arm above.
            self._agents_close("rollback")
            raise
        else:
            self._agents_close("commit")
            # The close job is best-effort and reads the CURRENT writer
            # epoch, so a transaction the watchdog rolled back (or a
            # restart swallowed mid-body) would otherwise exit normally
            # here: the close fails inside the agents as "no transaction
            # is active" and is swallowed as a warning. Fail loudly
            # instead — the work did not commit.
            self._check_txn_generation()
        finally:
            self._depth.value = 0
            self._txn_gen.value = None

    @contextmanager
    def _transaction_direct(self, *, immediate: bool = True) -> Iterator[Database]:
        """The pre-agents transaction body (RLock + own connection).

        Used only by readonly databases, which have no write agents. The
        RLock serializes writers the old way; the bounded acquire and the
        holder naming are unchanged.
        """
        if not self._write_lock.acquire(timeout=self.write_lock_timeout_s):
            # Bounded, with the holder named: an abandoned worker
            # mid-transaction used to hold this lock forever and every
            # later transaction() in the process blocked forever with
            # it. Fail fast instead — the caller (a job) fails
            # honestly and the alert names who holds the lock.
            holder = self._write_lock_holder
            if holder is not None:
                held = time.monotonic() - float(
                    holder.get("since") or time.monotonic())
                who = str(holder.get("name") or holder.get("ident") or "?")
                raise StorageError(
                    f"database write lock held by thread {who} for "
                    f"{held:.1f}s (>{self.write_lock_timeout_s:g}s wait) — "
                    "a previous job may have been abandoned "
                    "mid-transaction",
                    retryable=False)
            raise StorageError(
                "database write lock not acquired in "
                f"{self.write_lock_timeout_s:g}s",
                retryable=False)
        with self._all_lock:
            self._write_lock_holder = {
                "ident": threading.get_ident(),
                "name": threading.current_thread().name,
                "since": time.monotonic(),
            }
        try:
            self.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
            self._depth.value = 1
            self._bump_stat("transactions")
            try:
                yield self
            except BaseException:  # noqa: BLE001 — rollback, then re-raise
                # BaseException, not Exception: same hole as transaction()
                # — a BaseException escaping the body must roll back,
                # not leave the connection in-transaction while the
                # write lock is released in the finally below.
                self._safe("ROLLBACK")
                raise
            else:
                self._safe("COMMIT")
            finally:
                self._depth.value = 0
        finally:
            with self._all_lock:
                if self._write_lock_holder is not None and \
                        self._write_lock_holder.get("ident") == \
                        threading.get_ident():
                    self._write_lock_holder = None
            self._write_lock.release()

    def _safe(self, sql: str) -> None:
        # A COMMIT that hits SQLITE_BUSY leaves the transaction open, so a
        # blind retry is the correct action (not a fresh BEGIN).
        #
        # If this thread owns a transaction that is dangling on the writer
        # agents (its COMMIT was swallowed, or it was opened by a manual
        # BEGIN), the COMMIT/ROLLBACK belongs on the writer connection,
        # not this thread's own connection — route it there. The agents'
        # own close path calls _safe from an agent thread, where the
        # owner check below is False, so it runs directly on the writer
        # connection as before. Never raises.
        try:
            agents = self._write_agents
            word = _sql_first_word(sql)
            if (agents is not None and agents.is_alive()
                    and word in ("COMMIT", "ROLLBACK")
                    and agents.txn_owner == threading.get_ident()
                    and not agents.is_agent_thread()):
                job = _WriteJob(word.lower(), sql, (),
                                threading.get_ident(),
                                threading.current_thread().name,
                                agents.generation)
                try:
                    agents.enqueue(job)
                except StorageError as exc:
                    _log.warning("%s not enqueued: %s", sql, exc)
                    return
                if not job.event.wait(self.write_lock_timeout_s or None):
                    _log.warning("%s close wait exceeded %gs", sql,
                                 self.write_lock_timeout_s)
                elif job.error is not None:
                    _log.warning("%s failed: %s", sql, job.error)
                return
        except Exception:  # noqa: BLE001 - _safe never raises; direct path below
            _log.debug("_safe agents routing failed; using direct path", exc_info=True)
        try:
            self._with_lock_retry(lambda: self._connection().execute(sql))
        except sqlite3.Error as exc:  # pragma: no cover - rollback of a broken txn
            _log.warning("%s failed: %s", sql, exc)

    @property
    def in_transaction(self) -> bool:
        return getattr(self._depth, "value", 0) > 0

    @property
    def connection_in_transaction(self) -> bool:
        """True while the SQLite connection itself holds an open transaction.

        Unlike :attr:`in_transaction` — the logical nesting depth, which the
        transaction manager resets as it unwinds — this reads SQLite's own
        state, so a COMMIT that failed and was swallowed by :meth:`_safe`
        (``SQLITE_FULL`` on a full disk is the case that matters) still shows
        up here as a dangling transaction whose work never landed. The
        migration runner checks it to prove a commit actually committed.
        With the write agents the transaction lives on the owning agent's
        connection, so a routed transaction owned by this thread counts
        here too — the runner's check must see it.
        """
        try:
            if self._in_routed_txn():
                return True
            return bool(self._connection().in_transaction)
        except Exception:  # noqa: BLE001 - closed/unopened db has no open txn
            return False

    # ── maintenance ──────────────────────────────────────────────────────────
    def pragma(self, name: str, value: Any | None = None) -> Any:
        """Read (or set) a PRAGMA. Read form returns the scalar value."""
        if value is None:
            return self.scalar(f"PRAGMA {name}")
        self.execute(f"PRAGMA {name}={value}")
        return self.scalar(f"PRAGMA {name}")

    def journal_mode(self) -> str:
        """The journal mode SQLite actually achieved for this database.

        Read directly on the caller's own connection, never routed
        through the write agents: this is called by lock_state(), a
        diagnostic that must never wedge behind an open transaction.
        A routed PRAGMA would sit in the agents' space unclaimable
        while another owner's transaction is open — and its mere
        presence reads as a waiter, tightening the idle reaper onto
        the live owner, while lock_state() itself blocks waiting for
        the PRAGMA (a circular wait broken only by the reaper rolling
        the live transaction back). The mode is a per-database fact,
        so any connection reports the same value.
        """
        try:
            row = self._connection().execute(
                "PRAGMA journal_mode").fetchone()
        except Exception:  # noqa: BLE001 - diagnostic, never raises
            return "unknown"
        return str(row[0]) if row else "unknown"

    def optimize(self, mask: int = 0x10002) -> None:
        """Run ``PRAGMA optimize`` so the query planner sees fresh statistics.

        sqlite.org's recipe: run after every schema change / CREATE INDEX, and
        periodically on long-lived connections. :meth:`migrate` calls this
        automatically when it applies anything.
        """
        try:
            self.execute(f"PRAGMA optimize={mask}")
        except sqlite3.Error as exc:  # pragma: no cover - platform dependent
            _log.debug("PRAGMA optimize failed: %s", exc)

    def wal_size_bytes(self) -> int:
        """Current size of the -wal sidecar (0 when not in WAL or no sidecar)."""
        if self.path is None:
            return 0
        sidecar = self.path.with_name(self.path.name + "-wal")
        try:
            return sidecar.stat().st_size
        except OSError:
            return 0

    def backup_to(self, dest: str | os.PathLike[str], *, verify: bool = True) -> Path:
        """Copy this database to ``dest`` with the online backup API.

        Safe to call while the database is live and being written to —
        unlike ``shutil.copy``, which can capture a torn WAL state. When
        ``verify`` is true the copy gets an ``integrity_check`` before this
        returns; a failed verification deletes the copy and raises.
        """
        dest_path = Path(dest)
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        source = self._connection()
        target = connect_hardened(dest_path, isolation_level=None)
        try:
            source.backup(target)
        finally:
            target.close()
        if verify:
            probe = Database(dest_path, readonly=True)
            try:
                result = probe.integrity_check()
            finally:
                probe.close()
            if result.strip().lower() != "ok":
                try:
                    dest_path.unlink()
                except OSError as e:  # pragma: no cover - best effort
                    record_failure('db.Database.backup_to', e)
                raise StorageError(f"backup to {dest_path} failed integrity_check: {result}")
        return dest_path

    def checkpoint(self, mode: str = "TRUNCATE") -> tuple[int, int]:
        """Force a WAL checkpoint. Returns (busy, log_pages).

        ``PRAGMA wal_checkpoint`` returns (busy, log, checkpointed):
        busy is 1 when a reader held the log and the checkpoint could
        not run to completion, log is the frames in the WAL.  (An
        earlier version returned (log, checkpointed) under this
        docstring, which made ``checkpoint_maintenance`` treat any
        non-empty WAL as busy and retry TRUNCATE into the busy
        timeout — fixed here.)
        """
        if not self.wal:
            return (0, 0)
        row = self.query_one(f"PRAGMA wal_checkpoint({mode})")
        if row is None:
            return (0, 0)
        values = list(row.values())
        return (int(values[0] or 0), int(values[1] or 0))

    def wal_health(self) -> dict[str, Any]:
        """WAL health snapshot for the maintenance tick.

        A long-running read transaction pins the checkpointer: ``log_pages``
        keeps growing while ``checkpointed_pages`` stalls, and the -wal file
        never rewinds. A scheduler tick that calls this and alerts when
        ``lag_pages`` grows monotonically catches the leak weeks before disk
        pressure does. (dev.to "Why your SQLite WAL file never shrinks".)
        """
        health: dict[str, Any] = {
            "journal_mode": self.journal_mode(),
            "wal_size_bytes": self.wal_size_bytes(),
            "busy": 0,
            "log_pages": 0,
            "checkpointed_pages": 0,
            "lag_pages": 0,
        }
        if not self.wal:
            return health
        try:
            row = self.query_one("PRAGMA wal_checkpoint(PASSIVE)")
            if row is not None:
                values = list(row.values())
                health["busy"] = int(values[0] or 0)
                health["log_pages"] = int(values[1] or 0)
                health["checkpointed_pages"] = int(values[2] or 0)
                health["lag_pages"] = max(
                    0, health["log_pages"] - health["checkpointed_pages"]
                )
        except sqlite3.Error as e:  # pragma: no cover - introspection only
            record_failure('db.Database.wal_health', e)
        return health

    def checkpoint_maintenance(self) -> dict[str, Any]:
        """Idle-time WAL maintenance: checkpoint what can be checkpointed.

        Call from a quiet-period scheduler tick (not the write hot path).
        The gate is ``wal_health()`` (a PASSIVE checkpoint — measured
        0.000s with a reader holding a snapshot): only when its
        ``lag_pages`` is 0 does TRUNCATE run, rewinding the -wal file
        to zero bytes.  A nonzero lag means a reader pins the log, and
        the call returns at once with ``busy=True`` instead of forcing
        it — TRUNCATE and RESTART stall out the busy timeout when a
        reader pins the log (measured 5.008s), and the old code retried
        TRUNCATE three times into that stall.  PASSIVE's ``busy`` flag
        cannot be the gate: it reports 0 even while pinned (it simply
        checkpoints nothing); the lag is the signal.
        Residual race: a reader starting in the microseconds between
        the health check and TRUNCATE can still stall that one call
        for up to the busy timeout (5s) — bounded, hourly, documented.
        """
        before = self.wal_size_bytes()
        health = self.wal_health()
        if health["lag_pages"]:
            return {
                "busy": True,
                "log_pages": health["log_pages"],
                "wal_bytes_before": before,
                "wal_bytes_after": before,
                "reclaimed_bytes": 0,
            }
        busy, log_pages = self.checkpoint("TRUNCATE")
        after = self.wal_size_bytes()
        return {
            "busy": bool(busy),
            "log_pages": log_pages,
            "wal_bytes_before": before,
            "wal_bytes_after": after,
            "reclaimed_bytes": max(0, before - after),
        }

    def explain(self, sql: str, params: Sequence[Any] | dict[str, Any] = ()) -> list[dict[str, Any]]:
        """``EXPLAIN QUERY PLAN`` rows as dicts — makes slow queries actionable."""
        cursor = self.execute("EXPLAIN QUERY PLAN " + sql, params)
        try:
            rows = cursor.fetchall()
        finally:
            cursor.close()
        return [
            {
                "id": r[0],
                "parent": r[1],
                "notused": r[2],
                "detail": r[3],
            }
            for r in rows
        ]

    def foreign_key_check(self) -> list[dict[str, Any]]:
        """Rows violating foreign keys (empty = clean). Run after stress."""
        cursor = self.execute("PRAGMA foreign_key_check")
        try:
            rows = cursor.fetchall()
        finally:
            cursor.close()
        return [
            {"table": r[0], "rowid": r[1], "fk_table": r[2], "fk_index": r[3]}
            for r in rows
        ]

    def vacuum(self) -> None:
        self.execute("VACUUM")

    def integrity_check(self) -> str:
        return str(self.scalar("PRAGMA integrity_check", default="unknown"))

    def table_exists(self, name: str) -> bool:
        return (
            self.scalar(
                "SELECT 1 FROM sqlite_master WHERE type IN ('table','view') AND name = ?",
                (name,),
            )
            is not None
        )

    def tables(self) -> list[str]:
        rows = self.query(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
        return [r["name"] for r in rows]

    def table_info(self, name: str) -> list[dict[str, Any]]:
        return self.query(f'PRAGMA table_info("{name}")')

    def row_count(self, name: str) -> int:
        return int(self.scalar(f'SELECT COUNT(*) FROM "{name}"', default=0))

    def migrate(self) -> MigrationSummary:
        """Apply all pending migrations, then refresh the query planner."""
        from .migrations import MIGRATIONS
        from .schema import MigrationRunner

        runner = MigrationRunner(self)
        applied = runner.apply_all(MIGRATIONS)
        if applied:
            self.optimize()
        return MigrationSummary(applied=applied, version=runner.current_version())

    def stats_snapshot(self) -> dict[str, Any]:
        # Note: tables() issues a query, so the snapshot itself bumps the
        # "queries" counter by one. The stats merge is taken under
        # _stats_lock for a consistent read.
        info = {
            "path": str(self.path) if self.path else ":memory:",
            "connections": self.connection_count(),
            "tables": len(self.tables()),
            "journal_mode": self.journal_mode(),
            "wal_size_bytes": self.wal_size_bytes(),
        }
        try:
            info["page_count"] = int(self.scalar("PRAGMA page_count", default=0))
            info["freelist_count"] = int(self.scalar("PRAGMA freelist_count", default=0))
            info["page_size"] = int(self.scalar("PRAGMA page_size", default=0))
        except sqlite3.Error as e:  # pragma: no cover - introspection only
            record_failure('db.Database.stats_snapshot', e)
        if self.path is not None and self.path.exists():
            info["size_bytes"] = self.path.stat().st_size
        with self._stats_lock:
            return {**self.stats, **info}

    def format_stats(self, theme: Any = None) -> str:
        """Human-readable database overview through the shared style layer."""
        theme = theme or active_theme()
        snap = self.stats_snapshot()
        wal = self.wal_health() if not self.is_memory else {}
        lines = [
            header("database", theme=theme),
            *kv_lines(
                {
                    "path": snap.get("path"),
                    "journal": snap.get("journal_mode"),
                    "tables": snap.get("tables"),
                    "connections": snap.get("connections"),
                    "size": _fmt_bytes(snap.get("size_bytes", 0)),
                    "wal": _fmt_bytes(wal.get("wal_size_bytes", 0)) if wal else "n/a",
                    "queries": snap.get("queries"),
                    "writes": snap.get("writes"),
                    "transactions": snap.get("transactions"),
                    "retries": snap.get("retries"),
                    "errors": paint(str(snap.get("errors")), "error", theme=theme)
                    if snap.get("errors")
                    else "0",
                    "slow queries": snap.get("slow_queries"),
                },
                theme=theme,
            ),
        ]
        if wal and wal.get("lag_pages"):
            lines.append(
                paint(
                    f"⚠ WAL lag: {wal['lag_pages']} pages uncheckpointed "
                    f"({wal['log_pages']} log / {wal['checkpointed_pages']} done) — "
                    "a pinned reader may be blocking the checkpointer",
                    "warn",
                    theme=theme,
                )
            )
        return "\n".join(lines)


def remove_wal_checkpoint_job(scheduler: Any) -> bool:
    """Remove the durable WAL-checkpoint job by name; idempotent.

    The migration companion to the RETIRED WAL-checkpoint registrar
    (deleted: the checkpoint lives as the ``wal-checkpoint``
    organ tick on the unified scheduler, see
    :mod:`nomorals.autonomy.missions`): when the checkpoint moved onto
    the unified scheduler as an organ tick, the old durable job had to
    go — otherwise the ``__wal_checkpoint__`` tool kept firing from
    the live scheduler alongside the unified tick and the checkpoint
    ran twice an hour.  Returns True when a job was actually removed,
    False when there was nothing to remove (or no scheduler).
    Best-effort, never raises.
    """
    if scheduler is None:
        return False
    try:
        for job in scheduler.list_jobs() or []:
            if isinstance(job, dict):
                name, job_id = job.get("name"), job.get("id")
            else:
                name = getattr(job, "name", None)
                job_id = getattr(job, "id", None)
            if name != WAL_CHECKPOINT_JOB:
                continue
            try:
                return bool(scheduler.remove(job_id))
            except Exception:  # noqa: BLE001 - removal is best-effort
                return False
        return False
    except Exception:  # noqa: BLE001 - removal is best-effort
        return False


def _fmt_bytes(value: Any) -> str:
    try:
        num = float(value or 0)
    except (TypeError, ValueError):
        return str(value)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if num < 1024 or unit == "TB":
            return f"{num:.1f}{unit}" if unit != "B" else f"{int(num)}B"
        num /= 1024
    return f"{num:.1f}TB"  # pragma: no cover


class AsyncDatabase:
    """Async offload wrapper around :class:`Database`.

    The stdlib ``sqlite3`` API is blocking; calling it inside ``async def``
    stalls the event loop for the whole query. This wrapper routes every call
    through a dedicated single-thread executor (the loom/bateau84 skill's
    prescription, pinned to one thread so even ``:memory:`` databases keep a
    single thread-local connection) so async handlers stay responsive. The
    underlying :class:`Database` is thread-safe by design (thread-local
    connections, single-writer lock), so this is safe — not a workaround.

        adb = AsyncDatabase(db)
        rows = await adb.query("SELECT * FROM memories LIMIT 10")
        async with adb.transaction():
            await adb.execute("INSERT INTO t (a) VALUES (?)", (1,))
    """

    def __init__(self, db: Database) -> None:
        import concurrent.futures

        self._db = db
        #: One thread for all DB work: calls serialize here (SQLite is
        #: single-writer anyway) and share one thread-local connection —
        #: this is what makes ``:memory:`` databases work under async.
        self._executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="nm-asyncdb",
        )

    @property
    def db(self) -> Database:
        return self._db

    def close(self) -> None:
        """Shut down the backing executor (the Database itself is untouched)."""
        self._executor.shutdown(wait=True)

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__") and name.endswith("__"):
            raise AttributeError(name)
        attr = getattr(self._db, name)
        if not callable(attr) or name in {"transaction"}:
            return attr

        import asyncio
        import functools

        @functools.wraps(attr)
        async def _offloaded(*args: Any, **kwargs: Any) -> Any:
            loop = asyncio.get_running_loop()
            return await loop.run_in_executor(
                self._executor, functools.partial(attr, *args, **kwargs)
            )

        return _offloaded

    def transaction(self, **kwargs: Any) -> _AsyncTransaction:
        return _AsyncTransaction(self, **kwargs)


class _AsyncTransaction:
    """``async with adb.transaction():`` — offloads the sync context manager."""

    def __init__(self, adb: AsyncDatabase, **kwargs: Any) -> None:
        self._adb = adb
        self._kwargs = kwargs
        self._cm: Any = None

    async def __aenter__(self) -> AsyncDatabase:
        import asyncio

        adb, kwargs = self._adb, self._kwargs
        loop = asyncio.get_running_loop()

        def _enter() -> Any:
            self._cm = adb.db.transaction(**kwargs)
            return self._cm.__enter__()

        await loop.run_in_executor(adb._executor, _enter)
        return adb

    async def __aexit__(self, *exc: Any) -> Any:
        import asyncio

        cm, self._cm = self._cm, None
        if cm is None:
            return False
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._adb._executor, cm.__exit__, *exc)


class MigrationSummary:
    """Result of :meth:`Database.migrate`."""

    __slots__ = ("applied", "version")

    def __init__(self, applied: list[str], version: int) -> None:
        self.applied = applied
        self.version = version

    def __repr__(self) -> str:  # pragma: no cover - trivial
        return f"MigrationSummary(applied={self.applied!r}, version={self.version})"


def _is_retryable_sqlite(exc: sqlite3.Error) -> bool:
    text = str(exc).lower()
    return "locked" in text or "busy" in text


#: Shared-cache in-memory databases: one URI per Database instance so every
#: connection of that instance (reader threads + the write agents) sees the
#: SAME database. Plain ":memory:" is per-connection, which made a
#: multi-thread :memory: use silently read a different empty database.
_MEMORY_DB_COUNTER = itertools.count(1)

#: First keywords that make a statement a write (routed to the write agents).
_WRITE_FIRST = frozenset({
    "INSERT", "UPDATE", "DELETE", "REPLACE", "CREATE", "DROP", "ALTER",
    "VACUUM", "ANALYZE", "REINDEX", "ATTACH", "DETACH",
})

#: Transaction-control keywords. Issued via execute() they open/close a
#: transaction on the writer connection owned by the calling thread (the
#: migration runner and its tests use manual BEGIN/ROLLBACK); transaction()
#: itself uses the same jobs internally.
_TXN_CONTROL = frozenset({"BEGIN", "COMMIT", "ROLLBACK", "SAVEPOINT", "RELEASE", "END"})


def _sql_first_word(sql: str) -> str:
    """First SQL keyword of *sql*, ignoring leading whitespace/comments."""

    text = sql.lstrip()
    while text.startswith("--"):
        newline = text.find("\n")
        if newline < 0:
            return ""
        text = text[newline + 1:].lstrip()
    while text.startswith("/*"):
        end = text.find("*/", 2)
        if end < 0:
            return ""
        text = text[end + 2:].lstrip()
    match = re.match(r"[A-Za-z]+", text)
    return match.group(0).upper() if match else ""


def _is_write_sql(sql: str) -> bool:
    """True when *sql* writes (so it belongs on the write agents)."""

    word = _sql_first_word(sql)
    if not word or word == "EXPLAIN":
        return False
    if word == "WITH":
        return bool(re.search(r"\b(?:INSERT|UPDATE|DELETE|REPLACE)\b", sql, re.IGNORECASE))
    if word in _WRITE_FIRST:
        return True
    if word == "PRAGMA":
        # wal_checkpoint is maintenance (safe + meaningful from any
        # connection; the maintenance tick must not queue behind writes).
        if re.match(r"(?i)pragma\s+wal_checkpoint\b", sql.lstrip()):
            return False
        # The set form (PRAGMA x=y) writes; the read form does not.
        return "=" in sql
    return False


def _is_txn_control_sql(sql: str) -> bool:
    """True when *sql* opens/closes a transaction (BEGIN/COMMIT/...)."""

    return _sql_first_word(sql) in _TXN_CONTROL


class _RoutedCursor:
    """Cursor-shaped view over rows materialized on the writer thread.

    A live sqlite3.Cursor cannot cross threads, so a routed execute()
    fetches on an agent thread and hands the caller this shim: the same
    fetchone/fetchall/fetchmany/close/lastrowid/rowcount/description
    surface the direct path returns. Iterating it iterates the materialized
    rows. It cannot be re-executed (call db.execute() again instead).
    """

    __slots__ = ("_rows", "_pos", "lastrowid", "rowcount", "description")

    def __init__(self, rows: Sequence[Any], lastrowid: Any, rowcount: int,
                 description: Any) -> None:
        self._rows = list(rows)
        self._pos = 0
        self.lastrowid = lastrowid
        self.rowcount = rowcount
        self.description = description

    def fetchall(self) -> list[Any]:
        rest = self._rows[self._pos:]
        self._pos = len(self._rows)
        return rest

    def fetchone(self) -> Any:
        if self._pos >= len(self._rows):
            return None
        row = self._rows[self._pos]
        self._pos += 1
        return row

    def fetchmany(self, size: int | None = None) -> list[Any]:
        if size is None:
            size = 1
        end = min(len(self._rows), self._pos + size)
        chunk = self._rows[self._pos:end]
        self._pos = end
        return chunk

    def __iter__(self) -> Iterator[Any]:
        return iter(self._rows[self._pos:])

    def close(self) -> None:
        return None

    def execute(self, *args: Any, **kwargs: Any) -> None:
        raise StorageError("a routed cursor cannot be re-executed; call db.execute() again")


class _WriteJob:
    """One unit of work for the write agents: a SQL statement (or a
    transaction boundary) handed over by a caller thread, applied on an
    agent's own connection, with the outcome delivered back to the waiter."""

    __slots__ = ("kind", "sql", "params", "owner", "owner_name", "event",
                 "result", "error", "cancelled", "enqueued_at", "generation",
                 "fire_and_forget", "chain_table", "chain_seq",
                 "on_done", "_done_notified")

    def __init__(self, kind: str, sql: str, params: Any, owner: int,
                 owner_name: str, generation: int,
                 fire_and_forget: bool = False,
                 chain_table: str | None = None,
                 chain_seq: int = 0,
                 on_done: Any = None) -> None:
        self.kind = kind
        self.sql = sql
        self.params = params
        self.owner = owner
        self.owner_name = owner_name
        self.event = threading.Event()
        self.result: Any = None
        self.error: BaseException | None = None
        self.cancelled = False
        self.enqueued_at = time.monotonic()
        self.generation = generation
        # Fire-and-forget (see Database.submit): nobody waits on this
        # job's event, so the agents must log + count its failure itself
        # instead of delivering the error to a waiter that never comes.
        self.fire_and_forget = fire_and_forget
        # Hash-chain ordering (see _WriteSpace): a chained write
        # carries its table + the per-table sequence assigned at
        # submit time, so the space can land chained writes in link
        # order without the caller waiting for the apply.
        self.chain_table = chain_table
        self.chain_seq = chain_seq
        # Ack callback for fire-and-forget writes: called exactly once
        # with (rowcount, error) when the write lands, fails, or is
        # dropped — the hash chain confirms/rolls back its provisional
        # head here instead of advancing on submit.
        self.on_done = on_done
        self._done_notified = False

    def finish(self) -> None:
        """Deliver the outcome: ack callback once, then wake waiters."""
        if self.on_done is not None and not self._done_notified:
            self._done_notified = True
            rowcount = getattr(self.result, "rowcount", None)
            error = self.error
            if error is None and self.cancelled:
                error = sqlite3.OperationalError("interrupted")
            try:
                self.on_done(rowcount, error)
            except Exception:  # noqa: BLE001 - ack never breaks agents
                _log.debug("write on_done callback failed", exc_info=True)
        self.event.set()


#: How many arranging sub-agent threads the Database runs (the agent
#: as ordered: sub-agents arranging, writing directly). The writes
#: serialize on the bounded ``_write_lock``, so more agents is not
#: more throughput — 4 is enough that one stuck agent never stalls
#: the intake, small enough for the t3.small box. This is NOT a cap
#: on callers: jobs wait in the space, never on pool size.
_WRITE_AGENT_COUNT = 4


class _WriteSpace:
    """The intake space: every write from anyone, claimed by availability.

    The agent as ordered has a SPACE to take every write, not a
    queue: pending writes sit in a registry, and the arranging
    sub-agents claim any unclaimed write — no FIFO ordering, no
    single-thread funnel. A write is acknowledged only after a
    sub-agent applies it (and, for a transaction, after COMMIT
    returns); ``submit`` (fire-and-forget) is acknowledged at intake,
    as before.
    """

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._pending: dict[int, _WriteJob] = {}
        self._dead = False
        self._dead_error: str | None = None
        #: Per chained table, the sequence of the next write to APPLY.
        #: Chained writes land in link order (not submit order): the
        #: space only hands out a chained job whose sequence is next,
        #: so a later link can never overtake an earlier one even
        #: though agents claim by availability. Set when the first
        #: chained write for a table arrives; recomputed when a write
        #: is done (applied, failed, or discarded) from the lowest
        #: still-pending sequence for the table — so a discarded link
        #: leaves a gap the next link jumps over, never a wedge.
        self._chain_next: dict[str, int] = {}
        #: Highest chained sequence ever submitted, per table.
        self._chain_seen: dict[str, int] = {}

    def submit_job(self, job: _WriteJob, generation: int) -> None:
        """Take a write into the space. Raises when dead or stale."""
        with self._cond:
            if self._dead:
                raise StorageError(
                    "database write agents are dead"
                    + (f" ({self._dead_error})" if self._dead_error else "")
                    + " — call restart_write_agents()")
            if job.generation != generation:
                raise StorageError(
                    "write agents were restarted; the transaction was lost")
            self._pending[id(job)] = job
            if job.chain_table is not None:
                self._chain_seen[job.chain_table] = max(
                    self._chain_seen.get(job.chain_table, -1),
                    job.chain_seq)
                self._chain_next.setdefault(job.chain_table, job.chain_seq)
            self._cond.notify_all()

    def note_chain_done(self, job: _WriteJob) -> None:
        """A chained job is done — the next link may now apply.

        Called when a claimed chained job finishes (applied, failed,
        or skipped as cancelled) and when a chained job is removed
        from the space without applying (discard / cancel_pending).
        Recomputes the next sequence from the lowest still-pending
        link for the table (or one past the highest ever submitted,
        when none is pending), so a discarded link leaves a gap the
        next link jumps over instead of wedging the table.
        """
        if job.chain_table is None:
            return
        with self._cond:
            table = job.chain_table
            pending = [j.chain_seq for j in self._pending.values()
                       if j.chain_table == table]
            if pending:
                self._chain_next[table] = min(pending)
            else:
                self._chain_next[table] = (
                    self._chain_seen.get(table, job.chain_seq) + 1)
            self._cond.notify_all()

    def claim(self, agent_ident: int, txn_owner: int | None,
              txn_agent: int | None) -> _WriteJob | None:
        """Claim any claimable job, or None when nothing is claimable.

        While a transaction is open only its owner's jobs are
        claimable, and only by the sub-agent whose connection holds
        the transaction; everyone else's waits in the space and drains
        when the transaction closes. A shutdown job is claimable by
        any agent. Non-blocking: the caller polls, so the
        stale-transaction check runs even when the pool is idle.
        """
        with self._cond:
            for key, job in list(self._pending.items()):
                if job.cancelled:
                    del self._pending[key]
                    continue
                if job.kind == "shutdown":
                    del self._pending[key]
                    return job
                if (
                    txn_owner is not None
                    and (
                        job.owner != txn_owner
                        or agent_ident != txn_agent
                        or job.kind == "script"
                    )
                ):
                    continue
                if (
                    job.chain_table is not None
                    and self._chain_next.get(job.chain_table) != job.chain_seq
                ):
                    # Hash-chain order: a later link must not overtake
                    # an earlier one. Only the next sequence for the
                    # table is claimable; the rest wait in the space
                    # until it lands (note_chain_done advances it).
                    continue
                del self._pending[key]
                return job
            return None

    def resubmit(self, job: _WriteJob) -> None:
        """Put a claimed job back in the space (it must not apply yet).

        The waiter is still waiting on the job's event — only the
        claim is undone, never the wait. Used when a job was claimed
        before a transaction opened and cannot apply while it is open.
        """
        with self._cond:
            self._pending[id(job)] = job
            self._cond.notify_all()

    def discard(self, job: _WriteJob) -> None:
        """Drop a job from the space (it will never be claimed).

        The waiter gave up (its wait timed out) — the job must not
        linger in the space: a cancelled job left behind keeps the
        space non-empty, so the stale-transaction reaper reads a
        waiter as waiting and tightens its idle bound onto a live
        owner that nobody is actually waiting on. A no-op when the
        job was already claimed (in flight) — the claiming agent
        skips it via the cancelled flag instead.
        """
        with self._cond:
            removed = self._pending.pop(id(job), None)
            self._cond.notify_all()
        if removed is not None:
            removed.finish()
            # A discarded chained link must not wedge the table: the
            # next link jumps over the gap (see note_chain_done).
            self.note_chain_done(removed)

    def wait(self, timeout: float) -> None:
        """Sleep until a write arrives or the timeout lapses."""
        with self._cond:
            self._cond.wait(timeout=timeout)

    def notify(self) -> None:
        """Wake every claiming agent (stop / new transaction state)."""
        with self._cond:
            self._cond.notify_all()

    def is_empty(self) -> bool:
        with self._cond:
            return not self._pending

    def has_pending(self, *, owner: int | None = None,
                    exclude_owner: int | None = None) -> bool:
        """Any unclaimed job in the space, optionally owner-filtered.

        The idle reaper reads this both ways: a pending job FROM the
        transaction owner means its next statement is queued (the
        owner is working, the agents are merely slow to claim), and
        only a pending job from someone ELSE is a waiter queued
        behind the holder.
        """
        with self._cond:
            for job in self._pending.values():
                if job.cancelled:
                    continue
                if owner is not None and job.owner != owner:
                    continue
                if exclude_owner is not None \
                        and job.owner == exclude_owner:
                    continue
                return True
            return False

    def pending_count(self) -> int:
        with self._cond:
            return len(self._pending)

    def cancel_pending(self, owner: int) -> int:
        """Drop + fail every unclaimed job of *owner* in the space."""
        dropped = 0
        removed_chained: list[_WriteJob] = []
        with self._cond:
            for key, job in list(self._pending.items()):
                if job.owner != owner:
                    continue
                del self._pending[key]
                job.error = sqlite3.OperationalError("interrupted")
                job.finish()
                dropped += 1
                if job.chain_table is not None:
                    removed_chained.append(job)
                if job.fire_and_forget:
                    _log.warning(
                        "fire-and-forget write dropped by interrupt "
                        "(%s): %s", job.kind, job.sql[:120])
        for job in removed_chained:
            self.note_chain_done(job)
        return dropped

    def fail_all(self, error: BaseException) -> None:
        """Fail every unclaimed job (pool death / close)."""
        with self._cond:
            for key, job in list(self._pending.items()):
                del self._pending[key]
                job.error = error
                job.finish()

    def mark_dead(self, error: str) -> None:
        with self._cond:
            self._dead = True
            self._dead_error = error


class _WriteAgents:
    """The Database's arranging sub-agents: direct writes, no queue.

    The agent as ordered: every worker writes DIRECTLY to the
    database agent; the agent has a space (see :class:`_WriteSpace`)
    to take every write from anyone, and its OWN sub-agents to
    arrange them; the agents write directly to the database
    themselves. There is no queue and no single writer thread.

    Each sub-agent owns its own SQLite connection and applies the
    jobs it claims from the space, directly, under the Nov 12
    bounded ``_write_lock`` (30s, holder named) — the lock is the
    single serializer now, not a funnel thread. A transaction's jobs
    all land on the one sub-agent whose connection holds the
    transaction (transaction stickiness), so the transaction sees
    its own writes exactly as it did on the single writer.

    Durability contract (stated here, not implied): the space is a
    HANDOFF, not storage. A write is acknowledged to its caller only
    after a sub-agent applied it (and, for a transaction, after
    COMMIT returned) — so a write the caller was told succeeded is
    durable to exactly the degree SQLite's configured ``synchronous``
    mode makes it (``NORMAL`` by default). A write still sitting in
    the space when the process dies was never acknowledged and is
    lost; that is the loss window, and it is bounded by the caller's
    wait (a waiter that times out is told the write failed). No
    acknowledged write is ever lost to the space.

    The one exception is ``Database.submit`` (fire-and-forget): a
    submitted write is acknowledged at INTAKE, before any sub-agent
    applies it — the caller trades durability for never blocking on
    the write lock. A submitted write that fails is logged by the
    agents and counted (``submit_errors`` / ``submit_dropped``),
    never raised to a caller that has already moved on. Submit is
    for writes whose loss is survivable (telemetry, purges), never
    for writes the caller needs to know landed.

    Failure contract: the agents catch per-job errors and keep
    going; a loop-level exception marks the pool dead, fails every
    pending waiter loudly, and exits. Submitting to a dead pool
    raises StorageError naming the dead agents. Recovery is
    explicit — :meth:`Database.restart_write_agents` — never a
    silent restart.
    """

    def __init__(self, db: Database, generation: int) -> None:
        self._db = db
        self._space = _WriteSpace()
        self._agents: list[threading.Thread] = []
        self._agent_ready: list[threading.Event] = []
        #: agent ident -> its own SQLite connection.
        self._agent_conns: dict[int, sqlite3.Connection] = {}
        self._state_lock = threading.Lock()
        self._txn_owner: int | None = None
        self._txn_owner_name: str = ""
        self._txn_since: float = 0.0
        #: When the open transaction last applied a statement (monotonic).
        #: The idle reaper reads this: a transaction whose owner has
        #: issued nothing for _IDLE_TXN_REAP_S is idle, not working.
        self._txn_last_activity: float = 0.0
        #: The sub-agent whose connection holds the open transaction.
        self._txn_agent: int | None = None
        self._txn_conn: sqlite3.Connection | None = None
        #: agent ident -> (claimed job, claim time). A claimed job is
        #: held by its agent (waiting on the lock or applying); only
        #: the agent holding the _write_lock is in a SQLite step.
        self._in_flight: dict[int, tuple[_WriteJob, float]] = {}
        #: The agent currently holding the _write_lock (in a step), if any.
        self._applying_agent: int | None = None
        self._generation = generation
        # Why the epoch last moved: "restart" (a fresh pool after a
        # restart — the default, since every new pool is born of one)
        # or "watchdog" (the stale-transaction reaper rolled a
        # transaction back without restarting anything). Read by
        # Database._check_txn_generation so the owner's loud error names
        # the real cause.
        self._generation_reason = "restart"
        self._dead = False
        self._dead_error: str | None = None
        self._stop = threading.Event()
        # Statement watchdog (see _stmt_watchdog): the transaction
        # reaper only fires between jobs, so a single long statement
        # needs its own daemon watching the applying agent.
        self._watchdog_stop = threading.Event()
        self._watchdog_thread: threading.Thread | None = None

    # -- lifecycle ------------------------------------------------------
    def start(self) -> None:
        for index in range(_WRITE_AGENT_COUNT):
            ready = threading.Event()
            self._agent_ready.append(ready)
            thread = threading.Thread(
                target=self._agent_run, args=(index,),
                name=f"nm-db-agent-{index}", daemon=True)
            self._agents.append(thread)
            thread.start()
        for ready in self._agent_ready:
            if not ready.wait(10.0):
                raise StorageError("database write agents did not start")
        # The statement watchdog starts with the pool and dies with
        # it (stop() below). It reads the applying agent only — it
        # never takes the write lock and never touches a connection
        # except for the interrupt it exists to deliver.
        self._watchdog_thread = threading.Thread(
            target=self._stmt_watchdog, name="nm-db-watchdog", daemon=True)
        self._watchdog_thread.start()

    def is_alive(self) -> bool:
        return not self._dead and any(
            t.is_alive() for t in self._agents)

    @property
    def generation(self) -> int:
        return self._generation

    @property
    def generation_reason(self) -> str:
        with self._state_lock:
            return self._generation_reason

    def note_generation_bump(self, generation: int, reason: str) -> None:
        """Adopt a new writer epoch (see Database._invalidate_writer_generation)."""

        with self._state_lock:
            self._generation = generation
            self._generation_reason = reason

    def is_agent_thread(self, ident: int | None = None) -> bool:
        """True when *ident* (or the current thread) is a pool sub-agent."""
        if ident is None:
            ident = threading.get_ident()
        return any(t.ident == ident for t in self._agents)

    @property
    def dead_error(self) -> str | None:
        return self._dead_error

    def enqueue(self, job: _WriteJob) -> None:
        """Take a write into the space (the pool's intake)."""
        self._space.submit_job(job, self._generation)

    def stop(self, reason: str = "database is closed") -> None:
        """Ask the agents to exit (fail pending waiters) and join them."""

        # Stop the watchdog first: it must not interrupt a connection
        # that is being torn down by close().
        self._watchdog_stop.set()
        if self._watchdog_thread is not None:
            self._watchdog_thread.join(5.0)
        self._stop.set()
        self._fail_all(StorageError(reason))
        self._space.notify()
        for thread in self._agents:
            thread.join(5.0)

    def is_idle(self) -> bool:
        """True when no job is in the space, in flight, or waiting on a
        transaction — the drain seam for Database.drain() (and for
        tests that submit fire-and-forget writes and then assert the
        rows landed)."""

        with self._state_lock:
            return (self._space.is_empty() and not self._in_flight
                    and self._txn_owner is None)

    # -- state readers (for lock_state / interrupt / routing) -----------
    @property
    def txn_owner(self) -> int | None:
        with self._state_lock:
            return self._txn_owner

    @property
    def txn_agent(self) -> int | None:
        """The sub-agent whose connection holds the open transaction."""
        with self._state_lock:
            return self._txn_agent

    def current_work(self) -> dict[str, Any] | None:
        """Who/what the write path is doing now (holder naming)."""

        now = time.monotonic()
        with self._state_lock:
            if self._txn_owner is not None:
                applying = self._in_flight.get(self._txn_agent or 0)
                return {
                    "thread": self._txn_owner_name,
                    "ident": self._txn_owner,
                    "held_s": max(0.0, now - self._txn_since),
                    "kind": "transaction",
                    "sql": applying[0].sql[:120] if applying else "",
                    "agent": self._agent_name(self._txn_agent),
                    "agent_ident": self._txn_agent,
                }
            if self._applying_agent is not None:
                job, started = self._in_flight.get(
                    self._applying_agent, (None, now))
                if job is not None:
                    return {
                        "thread": job.owner_name,
                        "ident": job.owner,
                        "held_s": max(0.0, now - started),
                        "kind": job.kind,
                        "sql": job.sql[:120],
                        "agent": self._agent_name(self._applying_agent),
                        "agent_ident": self._applying_agent,
                    }
        return None

    def _agent_name(self, ident: int | None) -> str:
        if ident is None:
            return ""
        for thread in self._agents:
            if thread.ident == ident:
                return thread.name
        return ""

    def current_job_owner(self) -> int | None:
        """Owner of the job a sub-agent is applying RIGHT NOW, else None.

        Distinct from current_work(): a transaction can be open while
        every agent is idle between statements. Only a job in a SQLite
        step has something to abort — interrupting an idle connection
        would leave a stale flag that aborts the NEXT innocent
        sub-agent's statement.
        """

        with self._state_lock:
            if self._applying_agent is None:
                return None
            held = self._in_flight.get(self._applying_agent)
            return held[0].owner if held is not None else None

    def current_job_connection(self) -> sqlite3.Connection | None:
        """The connection of the sub-agent applying RIGHT NOW, else None."""
        with self._state_lock:
            if self._applying_agent is None:
                return None
            return self._agent_conns.get(self._applying_agent)

    def agent_connections(self) -> list[sqlite3.Connection]:
        """Every sub-agent's own connection (for restart teardown)."""
        with self._state_lock:
            return list(self._agent_conns.values())

    def cancel_pending(self, owner: int) -> int:
        """Drop + fail every job of *owner* not yet applied (interrupt path).

        Unclaimed jobs leave the space; claimed jobs (an agent holds
        them, waiting on the lock) are marked cancelled so the agent
        skips them instead of applying a write whose waiter already
        gave up. The applying job is untouched — its step is aborted
        by the connection interrupt, not by this.
        """

        dropped = self._space.cancel_pending(owner)
        with self._state_lock:
            for agent_ident, (job, _started) in list(
                    self._in_flight.items()):
                if job.owner != owner:
                    continue
                if agent_ident == self._applying_agent:
                    continue
                job.cancelled = True
                job.error = sqlite3.OperationalError("interrupted")
                job.finish()
                dropped += 1
                if job.fire_and_forget:
                    _log.warning(
                        "fire-and-forget write dropped by interrupt "
                        "(%s): %s", job.kind, job.sql[:120])
                    self._db._bump_stat("submit_dropped")
        return dropped

    # -- the sub-agent loop ----------------------------------------------
    def _agent_run(self, agent_index: int) -> None:
        """One arranging sub-agent: claim from the space, write directly."""
        try:
            conn = self._db._connection()
        except Exception as exc:  # noqa: BLE001 - a dead agent must be loud
            self._agent_failed(exc)
            return
        ident = threading.get_ident()
        with self._state_lock:
            self._agent_conns[ident] = conn
        self._agent_ready[agent_index].set()
        try:
            while not self._stop.is_set():
                self._maybe_reap_stale_txn()
                with self._state_lock:
                    txn_owner = self._txn_owner
                    txn_agent = self._txn_agent
                job = self._space.claim(ident, txn_owner, txn_agent)
                if job is None:
                    # A waiter is queued behind the holder (jobs in the
                    # space but none claimable): the idle trigger
                    # tightens, so a move's write is freed in ~1s
                    # instead of burning its whole bound behind an
                    # idle holder.
                    if not self._space.is_empty():
                        self._maybe_reap_stale_txn(waiter_waiting=True)
                    self._space.wait(self._db.watchdog_poll_s or None)
                    continue
                if job.kind == "shutdown":
                    break
                with self._state_lock:
                    self._in_flight[ident] = (job, time.monotonic())
                try:
                    if job.cancelled:
                        job.finish()
                        continue
                    # The bounded _write_lock is the single serializer:
                    # every sub-agent writes directly, under the Nov 12
                    # bound, with the holder named. A sub-agent that
                    # cannot get the lock in 30s fails its job loudly
                    # instead of queueing behind the holder forever.
                    if not self._db._write_lock.acquire(
                            timeout=self._db.write_lock_timeout_s or -1):
                        job.error = self._db._holder_timeout_error(
                            f"statement {job.sql[:60]!r}")
                        job.finish()
                        continue
                    try:
                        # A job for another owner must not apply while a
                        # transaction is open. The claim filter already
                        # refuses such jobs, but a job can be claimed
                        # BEFORE a transaction opens and reach here
                        # after it: its statement would then block on
                        # SQLite's RESERVED lock (held by the open
                        # transaction's connection) while this agent
                        # holds the Python _write_lock — and the open
                        # transaction's next statement waits for that
                        # same Python lock. That is a deadlock (seen
                        # live: two begins claimed concurrently, one
                        # frozen on BEGIN IMMEDIATE for the full 30s).
                        # The check runs under the Python lock, and the
                        # transaction owner only changes under that
                        # same lock, so it is atomic: re-queue the job
                        # and wait for the transaction to close (the
                        # close notifies the space). The job's own
                        # owner, and every job while no transaction is
                        # open, applies normally.
                        with self._state_lock:
                            open_owner = self._txn_owner
                            open_agent = self._txn_agent
                        if open_owner is not None and (
                                open_owner != job.owner
                                or ident != open_agent):
                            # Also the owner's OWN job on the WRONG
                            # agent: claim() filters by a snapshot of
                            # (txn_owner, txn_agent) taken before the
                            # space wait, so an agent that woke from
                            # the wait can claim the owner's next
                            # statement with a stale "no transaction"
                            # snapshot and apply it on its own
                            # connection — outside the transaction,
                            # where its DDL then locks against the
                            # transaction connection ("database table
                            # is locked" mid-migrate) and _sync clears
                            # the owner while the real transaction
                            # stays open. Re-queue for the txn agent.
                            self._space.resubmit(job)
                            continue
                        with self._state_lock:
                            self._applying_agent = ident
                            # The watchdog measures the APPLY, not the
                            # lock wait: re-stamp the claim time now.
                            self._in_flight[ident] = (
                                job, time.monotonic())
                        try:
                            if job.cancelled:
                                job.finish()
                                continue
                            self._apply(job, conn)
                        finally:
                            with self._state_lock:
                                if self._applying_agent == ident:
                                    self._applying_agent = None
                    finally:
                        self._db._write_lock.release()
                finally:
                    with self._state_lock:
                        self._in_flight.pop(ident, None)
                    # A claimed chained job is done (applied, failed,
                    # or skipped as cancelled) — the next link for its
                    # table may now apply (see _WriteSpace).
                    self._space.note_chain_done(job)
        except Exception as exc:  # noqa: BLE001 - a dead pool must be loud
            self._agent_failed(exc)

    def _agent_failed(self, exc: BaseException) -> None:
        """One sub-agent died: the pool is dead, fail everyone loudly."""
        if self._dead:
            return
        self._dead = True
        self._dead_error = str(exc)
        self._space.mark_dead(str(exc))
        self._fail_all(StorageError(f"database write agents died: {exc}"))
        _log.error("write agent died: %s", exc, exc_info=True)

    def _maybe_reap_stale_txn(self, *, waiter_waiting: bool = False) -> bool:
        """Roll back a transaction that can never close cleanly.

        Three triggers, one action. The owner thread is DEAD (it opened
        the transaction and exited without closing — the wedge shape
        fix (a) closes for ``transaction()`` bodies, but a manual BEGIN
        has no such arm), or the transaction has been held longer than
        ``_STALE_TXN_REAP_S`` — live owner or not. The second trigger
        is the one that clears the 2026-11-17 wedge: its owner,
        ``chat-telegram``, was alive and still dispatching inbound
        2800s in, so no liveness check could ever have freed it. The
        third trigger is the idle holder: the transaction is open with
        NO statement in flight and the owner has issued nothing for
        longer than ``_IDLE_TXN_REAP_S`` — the live 2026-12-03 shape, a
        scheduler job holding the writer idle while every waiter behind
        it burned its whole wait. An idle gap is not work (surveyed
        bodies are tens of DML statements with sub-second gaps), and the
        scheduler's abandon interrupt cannot free it (it only aborts a
        step in flight, and an idle holder has none) — so the pool
        reclaims it in seconds instead of waiting out the 300s total
        bound. A transaction with a statement in flight is never reaped
        by the idle trigger; that is the statement watchdog's job.

        ``waiter_waiting`` tightens the idle trigger to
        ``_IDLE_TXN_REAP_WAITING_S`` (2026-12-04: a move's write is
        bounded at 0.5s, so a holder idle 3.0s already killed the move
        long before the 10s bound would have freed it). The tighter
        bound applies ONLY when a non-owner job is queued behind the
        holder — a quiet box still gives a slow owner the full 10s.

        The rollback runs here, on the reaping agent, directly on the
        owning agent's connection — under the _write_lock, so no
        sub-agent can be applying a statement on it concurrently.
        The lock is taken NON-BLOCKING: a sub-agent mid-statement
        holds it, and the reaper skips this round instead of blocking
        the claim loop (the statement watchdog covers a long
        statement). NEVER via ``conn.interrupt()``: interrupting an
        idle connection would poison the next statement (see
        ``Database.interrupt_thread``). A thread blocked inside its
        ``with`` body is alive and is never reaped before its time;
        only a dead owner or an over-age transaction is.

        After a successful rollback the writer epoch is bumped (see
        ``Database._invalidate_writer_generation``) so the owner fails
        loudly on its next routed call or at its ``transaction()``
        exit, instead of continuing outside the transaction it thought
        it held. Returns True when a transaction was rolled back.
        """

        with self._state_lock:
            owner = self._txn_owner
            owner_name = self._txn_owner_name
            held_s = (time.monotonic() - self._txn_since
                      if owner is not None else 0.0)
            idle_s = (time.monotonic() - self._txn_last_activity
                      if owner is not None and self._txn_last_activity
                      else 0.0)
            in_flight = self._applying_agent is not None
            owner_in_flight = any(
                job.owner == owner
                for job, _started in self._in_flight.values())
            txn_conn = self._txn_conn
            txn_agent = self._txn_agent
        if owner is None:
            return False
        dead = not any(t.ident == owner for t in threading.enumerate())
        stale = bool(self._db.stale_txn_reap_s) and held_s > self._db.stale_txn_reap_s
        # A queued statement FROM the owner is work, not idleness:
        # on a loaded box the agents can be seconds behind claiming
        # it, and reaping then rolls back a live transaction whose
        # next statement was already handed over (the watchdog-reaped
        # migrate / games-suite flake). Likewise only a queued job
        # from someone else is a waiter tightening the bound — the
        # owner's own queued job must not tighten it onto itself.
        owner_queued = owner_in_flight or self._space.has_pending(
            owner=owner)
        waiter_waiting = waiter_waiting and self._space.has_pending(
            exclude_owner=owner)
        idle_bound = (self._db.idle_txn_reap_waiting_s if waiter_waiting
                      else self._db.idle_txn_reap_s)
        idle = (not in_flight and not owner_queued
                and bool(idle_bound)
                and idle_s > idle_bound)
        if not dead and not stale and not idle:
            return False
        if dead:
            trigger = "owner thread is dead"
        elif stale:
            trigger = "held past the limit"
        else:
            trigger = (f"idle for {idle_s:.1f}s with no statement in "
                       "flight (writer idle)")
        _log.warning(
            "write agents: rolling back transaction held by thread %s "
            "(ident %s) for %.1fs — %s",
            owner_name or "?", owner, held_s, trigger)
        if txn_conn is None:
            return False
        # Non-blocking: a sub-agent mid-statement holds the lock, and
        # the reaper never blocks the claim loop on it.
        if not self._db._write_lock.acquire(blocking=False):
            return False
        try:
            with self._state_lock:
                if self._txn_owner != owner:
                    return False
                conn = self._txn_conn
            if conn is None:
                return False
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error as exc:
                _log.warning(
                    "write agents: stale-transaction rollback failed: %s",
                    exc)
            # Trust SQLite's state, never the agents' assumption: if the
            # rollback landed, this clears the owner (and the holder
            # record); if it did not, the owner stays and the next check
            # retries the reap. The adopting agent is the one whose
            # connection was rolled back (the txn agent), not the
            # reaping agent — but the adopt branch cannot run here
            # (the connection is out of the transaction after a
            # successful rollback, and the refresh branch runs when
            # the rollback failed), so the ident is carried for
            # completeness.
            self._sync_txn_state(_WriteJob(
                "rollback", "ROLLBACK", (), owner, owner_name,
                self._generation), conn, txn_agent)
            with self._state_lock:
                cleared = self._txn_owner is None
            if cleared:
                self._db._invalidate_writer_generation("watchdog")
            return cleared
        finally:
            self._db._write_lock.release()

    def _stmt_watchdog(self) -> None:
        """Interrupt a single statement that holds the write path past the bound.

        The stale-transaction reaper only fires between jobs: while a
        sub-agent sits inside one statement — one CREATE INDEX over a
        huge table, one giant executemany, one huge SELECT + fetchall —
        the reaper never runs, so the statement held the write path
        for 995s on the owner's box while every other writer timed out
        at 30s. This daemon watches the applying agent directly and,
        past _STALE_STMT_S, interrupts that agent's connection
        (SQLite's cross-thread abort; the poison arm in _apply rolls
        the statement's transaction back and bumps the epoch so the
        owner fails loudly).

        It never touches an open-but-idle transaction — that is the
        reaper's job: current_job_owner() exists precisely because
        interrupting an idle connection would poison the next
        statement with a stale flag. The interrupt is delivered only
        while a job is in flight, re-checked immediately before the
        call; a log line fires on the first interrupt and at most
        every 60s while the same job is still stuck.
        """

        watched: _WriteJob | None = None
        last_log = 0.0
        while not self._watchdog_stop.wait(self._db.watchdog_poll_s or 5.0):
            with self._state_lock:
                applying = self._applying_agent
                held = self._in_flight.get(applying) \
                    if applying is not None else None
                conn = self._agent_conns.get(applying) \
                    if applying is not None else None
            if held is None or conn is None:
                watched = None
                continue
            job, started = held
            if job is not watched:
                watched = job
                last_log = 0.0
            held_s = time.monotonic() - started
            if not self._db.stmt_interrupt_s or held_s <= self._db.stmt_interrupt_s:
                continue
            now = time.monotonic()
            if now - last_log < 60.0:
                continue
            with self._state_lock:
                still = (self._applying_agent == applying
                         and self._in_flight.get(applying, (None, 0))[0]
                         is job)
            if not still:
                continue
            last_log = now
            _log.warning(
                "write agents: interrupting %s job held by thread %s "
                "for %.1fs (past the %.0fs statement bound): %s",
                job.kind, job.owner_name or "?", held_s, self._db.stmt_interrupt_s,
                job.sql[:120])
            try:
                conn.interrupt()
            except Exception as exc:  # noqa: BLE001 - best-effort abort
                _log.warning("write agents: statement interrupt failed: %s",
                             exc)

    def _fail_all(self, error: BaseException) -> None:
        """Fail every pending + claimed waiter loudly (pool death / close)."""
        self._space.fail_all(error)
        with self._state_lock:
            for _agent_ident, (job, _started) in list(
                    self._in_flight.items()):
                job.error = error
                job.finish()

    def _apply(self, job: _WriteJob, conn: sqlite3.Connection) -> None:
        """Apply one job on the claiming agent's own connection.

        The agent holds the _write_lock for the whole apply, so no
        other agent can be on its connection or on the database at
        the same time. The poison arm is unchanged: an interrupted
        statement inside a transaction is rolled back here, and the
        generation bump makes the owner fail loudly instead of
        continuing outside the transaction it thought it held.
        """
        db = self._db
        try:
            if job.kind == "begin":
                if conn.in_transaction:
                    raise StorageError("cannot start a transaction within a transaction")
                db._with_lock_retry(lambda: conn.execute(job.sql))
            elif job.kind in ("commit", "rollback"):
                if not conn.in_transaction:
                    raise StorageError(f"cannot {job.kind} - no transaction is active")
                # _safe runs on the agent thread, on the agent's own
                # connection.
                db._safe(job.sql)
            elif job.kind == "script":
                conn.executescript(job.sql)
            elif job.kind == "statements":
                # execute_statements batch: same per-statement
                # semantics (lock retry, cursor finalize) as the
                # stmt arm below, one queue round-trip per script.
                started = time.perf_counter()
                count = 0
                for statement in job.params:
                    cur = db._with_lock_retry(
                        lambda s=statement: conn.execute(s))
                    if cur.description is not None:
                        cur.fetchall()
                    cur.close()
                    count += 1
                    if statement.lstrip()[:6].upper() in {
                            "INSERT", "UPDATE", "DELETE", "REPLAC"}:
                        db._bump_stat("writes")
                job.result = count
                elapsed = time.perf_counter() - started
                db._bump_stat("queries", count)
                db._bump_stat("query_seconds", elapsed)
            else:  # stmt / executemany
                started = time.perf_counter()
                in_txn = conn.in_transaction
                if job.kind == "executemany":
                    if in_txn:
                        cur = conn.executemany(job.sql, job.params)
                    else:
                        cur = db._with_lock_retry(lambda: conn.executemany(job.sql, job.params))
                elif in_txn:
                    # Single statements retry on locked/busy even
                    # inside a transaction: the statement is atomic
                    # (nothing applied), and shared-cache table locks
                    # from a reader on another connection otherwise
                    # kill e.g. a migration's CREATE INDEX outright
                    # ("database table is locked" in setUp migrate).
                    # executemany above stays unretried — a partial
                    # batch could double-apply.
                    cur = db._with_lock_retry(
                        lambda: conn.execute(job.sql, job.params))
                else:
                    cur = db._with_lock_retry(lambda: conn.execute(job.sql, job.params))
                rows = cur.fetchall() if cur.description is not None else []
                job.result = _RoutedCursor(rows, cur.lastrowid, cur.rowcount, cur.description)
                # Finalize the statement now: an unclosed cursor on
                # this agent's connection holds a shared-cache table
                # lock that blocks the NEXT agent's DDL on that table
                # ("database table is locked" mid-migrate).
                cur.close()
                elapsed = time.perf_counter() - started
                db._bump_stat("queries")
                db._bump_stat("query_seconds", elapsed)
                if job.sql.lstrip()[:6].upper() in {"INSERT", "UPDATE", "DELETE", "REPLAC"}:
                    db._bump_stat("writes")
                db._note_slow(job.sql, elapsed)
        except Exception as exc:  # noqa: BLE001 - delivered to the waiter
            db._bump_stat("errors")
            if (isinstance(exc, sqlite3.OperationalError)
                    and "interrupted" in str(exc).lower()
                    and conn.in_transaction):
                # An interrupted statement inside a transaction must not
                # leave the transaction dangling (the caller may be
                # abandoned) — roll it back now so the write path never
                # wedges.
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error as exc:
                    _log.debug("poison rollback failed: %s", exc)
                else:
                    # The transaction is gone: bump the writer epoch so
                    # the owner fails loudly on its next routed call or
                    # at its transaction() exit, instead of continuing
                    # outside the transaction it thought it held (same
                    # arm as the stale-transaction reaper).
                    db._invalidate_writer_generation("watchdog")
            job.error = exc
            if job.fire_and_forget:
                # Nobody waits on this job's event: the error must be
                # logged + counted here, or the write fails silently.
                _log.warning(
                    "fire-and-forget write failed (%s): %s — %s",
                    job.kind, job.sql[:120], exc)
                db._bump_stat("submit_errors")
        finally:
            self._sync_txn_state(job, conn, threading.get_ident())
            job.finish()

    def _sync_txn_state(self, job: _WriteJob,
                        conn: sqlite3.Connection,
                        agent_ident: int | None) -> None:
        """Trust SQLite's state, never the agents' assumption.

        After every job, adopt the owner when a transaction opened (covers
        a manual BEGIN issued via execute()) and clear it when the
        transaction closed (covers COMMIT/ROLLBACK as statements and
        implicit commits). The holder record follows the same sync. The
        adopting agent is the one whose connection opened the
        transaction — its jobs are the only ones claimable while it is
        open, so the transaction stays on one connection.
        """

        db = self._db
        try:
            in_txn = bool(conn.in_transaction)
        except sqlite3.Error:
            in_txn = False
        closed = False
        with self._state_lock:
            if in_txn and self._txn_owner is None:
                self._txn_owner = job.owner
                self._txn_owner_name = job.owner_name
                self._txn_since = time.monotonic()
                self._txn_last_activity = self._txn_since
                self._txn_agent = agent_ident
                self._txn_conn = conn
                with db._all_lock:
                    db._write_lock_holder = {
                        "ident": job.owner,
                        "name": job.owner_name,
                        "since": self._txn_since,
                    }
            elif in_txn and self._txn_owner is not None \
                    and conn is self._txn_conn:
                # A statement landed inside the open transaction: the
                # owner is working, not idling — refresh the idle clock
                # so the idle reaper never fires on live work.
                self._txn_last_activity = time.monotonic()
            elif not in_txn and self._txn_owner is not None \
                    and conn is self._txn_conn:
                # Only the transaction's OWN connection closing
                # clears the owner. A job that somehow applied on
                # another agent's connection (stale claim snapshot)
                # must not desync the registry while the real
                # transaction stays open on its connection.
                self._txn_owner = None
                self._txn_owner_name = ""
                self._txn_last_activity = 0.0
                self._txn_agent = None
                self._txn_conn = None
                with db._all_lock:
                    db._write_lock_holder = None
                closed = True
        if closed:
            # The transaction just closed: every job that was waiting
            # behind it in the space is claimable NOW. Wake the agents
            # sleeping in the space's poll wait — otherwise each
            # transaction handoff costs up to a full _WATCHDOG_POLL_S
            # and concurrent transactions stack up past the 30s bound.
            self._space.notify()


def split_sql(script: str) -> list[str]:
    """Split a SQL script into individual statements.

    Character-scanning rather than regex or line-based: a ``;`` inside a string
    literal is not a terminator, ``--`` and ``/* */`` comments are stripped, and
    several statements on one line are separated correctly.

    Known limitation: ``CREATE TRIGGER``/``CREATE VIEW ... BEGIN ... END`` bodies
    contain bare semicolons and are not split correctly. The schema does not use
    them; add :func:`sqlite3.complete_statement` bracketing here if that changes.
    """
    statements: list[str] = []
    buffer: list[str] = []
    i, length = 0, len(script)
    in_single = in_double = False

    while i < length:
        ch = script[i]

        if in_single:
            buffer.append(ch)
            if ch == "'":
                if i + 1 < length and script[i + 1] == "'":  # escaped quote
                    buffer.append("'")
                    i += 2
                    continue
                in_single = False
            i += 1
            continue

        if in_double:
            buffer.append(ch)
            if ch == '"':
                in_double = False
            i += 1
            continue

        if ch == "-" and script.startswith("--", i):
            newline = script.find("\n", i)
            i = length if newline < 0 else newline
            continue

        if ch == "/" and script.startswith("/*", i):
            end = script.find("*/", i + 2)
            i = length if end < 0 else end + 2
            continue

        if ch == "'":
            in_single = True
            buffer.append(ch)
            i += 1
            continue

        if ch == '"':
            in_double = True
            buffer.append(ch)
            i += 1
            continue

        if ch == ";":
            statement = "".join(buffer).strip()
            if statement:
                statements.append(statement)
            buffer = []
            i += 1
            continue

        buffer.append(ch)
        i += 1

    tail = "".join(buffer).strip()
    if tail:
        statements.append(tail)
    return statements


@contextmanager
def transaction(db: Database, *, immediate: bool = True) -> Iterator[Database]:
    """Functional form of :meth:`Database.transaction`."""
    with db.transaction(immediate=immediate) as handle:
        yield handle


def require_row(row: dict[str, Any] | None, what: str = "row") -> dict[str, Any]:
    """Unwrap a ``query_one`` result or raise :class:`NotFound`."""
    if row is None:
        raise NotFound(f"{what} not found")
    return row


def release_thread_connection(db: Database | None) -> None:
    """Best-effort per-thread DB connection release for one-shot workers.

    No-op when the thread never touched the DB or ``db`` is None — safe to
    call unconditionally in a thread's ``finally`` block. One line per
    spawn site; see :meth:`Database.release_thread` for why.
    """
    try:
        if db is not None:
            db.release_thread()
    except Exception as e:  # never break thread teardown
        record_failure('db.release_thread_connection', e)


_CORRUPT_MARKERS = (
    "file is not a database",
    "database disk image is malformed",
    "file is corrupted",
    "is encrypted or is not a database",
    "not a database",
)


def _looks_corrupt(exc: BaseException) -> bool:
    """True when ``exc`` smells like a corrupt/unreadable SQLite file rather
    than a transient failure (locked/busy) or a schema problem."""
    text = str(exc).lower()
    return any(marker in text for marker in _CORRUPT_MARKERS)


def open_database(path: str | os.PathLike[str], **kwargs: Any) -> tuple[Database, bool, str | None]:
    """Open ``path`` and run migrations, quarantining a corrupt file instead
    of dying.

    A phone bot that refuses to boot because its SQLite file got clobbered
    (killed mid-checkpoint, dying flash) is a brick until the owner SSHes in
    and deletes it by hand — and deleting it loses everything. So: on a
    *corruption* signature the file (plus WAL/journal sidecars) is moved
    aside to ``<name>.corrupt-<timestamp>`` and a fresh database is created.
    The owner's data survives in the quarantine for later forensics.

    Returns ``(database, recovered, backup_path)`` — ``recovered`` is True
    only when a corrupt file was quarantined. Non-corruption errors raise
    unchanged.
    """
    from pathlib import Path as _Path

    target = _Path(path)
    database: Database | None = None
    corrupt_error: Exception | None = None
    try:
        database = Database(target, **kwargs)
        database.migrate()
        return database, False, None
    except Exception as exc:  # noqa: BLE001 - inspect before deciding
        if target.name == ":memory:" or not _looks_corrupt(exc):
            raise
        corrupt_error = exc  # the except-block name is deleted after the block
    # Corrupt: quarantine the file and its sidecars, then start fresh.
    # Close connections BEFORE the move (Windows cannot rename a file
    # with open handles — the old order failed there exactly when it
    # mattered). Best-effort WAL checkpoint first so sidecar content
    # folds into the main file before close removes -wal/-shm; any
    # sidecars that remain are quarantined too.
    import uuid as _uuid
    stamp = (time.strftime("%Y%m%d-%H%M%S")
             + f"-{os.getpid()}-{_uuid.uuid4().hex[:8]}")
    backup = target.with_name(f"{target.name}.corrupt-{stamp}")
    sidecars = (target.with_name(target.name + "-wal"),
                target.with_name(target.name + "-shm"),
                target.with_name(target.name + "-journal"))
    moved: list[str] = []
    copied: set[Path] = set()
    if database is not None:
        try:
            database.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except Exception:  # noqa: BLE001 - corrupt db may refuse
            pass
        # Snapshot the sidecars BEFORE close: closing the last
        # connection deletes -wal/-shm (SQLite removes them on a
        # clean close), and a corrupt main file refuses the
        # checkpoint above, so without this the sidecars the
        # docstring promises to quarantine are already gone when
        # the move loop runs — the junk -wal a corrupt-db test
        # plants vanished exactly this way. Copy, not move: the
        # handles are still open, and on Windows an open -wal
        # cannot be renamed. A copy that fails (e.g. a held handle
        # refusing the read) falls through to the move loop, which
        # still tries after close.
        import shutil as _shutil
        for candidate in sidecars:
            if not candidate.exists():
                continue
            dest = backup.parent / (candidate.name + ".corrupt-" + stamp)
            try:
                _shutil.copyfile(candidate, dest)
            except OSError:
                continue
            copied.add(dest)
            moved.append(str(dest))
        try:
            database.close()
        except Exception as e:  # best-effort
            record_failure('db.open_database', e)
    for candidate in (target, *sidecars):
        if not candidate.exists():
            continue
        dest = backup.parent / (candidate.name + ".corrupt-" + stamp)
        if dest in copied:
            continue  # already snapshotted above; close may not
            # have removed the original (e.g. -journal), but the
            # quarantine copy already holds its bytes
        last_exc: OSError | None = None
        for attempt in range(6):  # held-handle retry (Windows)
            try:
                os.replace(candidate, dest)
                moved.append(str(dest))
                last_exc = None
                break
            except OSError as move_exc:
                last_exc = move_exc
                time.sleep(0.1 * (attempt + 1))
        if last_exc is not None:
            _log.warning("could not quarantine %s: %s", candidate, last_exc)
    _log.error(
        "database file %s is corrupt (%s); quarantined %d file(s), starting "
        "fresh. The quarantined copy keeps the old data for forensics.",
        target, corrupt_error, len(moved),
    )
    fresh = Database(target, **kwargs)
    fresh.migrate()
    return fresh, True, str(backup)
