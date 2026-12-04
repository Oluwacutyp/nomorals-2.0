"""The dedicated database agent.

Every other agent and worker writes TO this agent; the agent handles the
writing itself, through the writer actor underneath it
(:class:`nomorals.storage.db.Database` / ``_WriterActor``).

The writer actor is real and has been real for a while — it funnels every
write through one thread, with a statement watchdog, poison rollback, and
an idle-transaction reaper. What never existed was an *agent* over it: no
lifecycle, no supervision, no identity, no one to notice the actor had
died and say so loudly. That is this module.

The agent owns the main :class:`Database` plus one funneled ``Database``
per path handed to :meth:`DbAgent.database_for` (each with its own writer
actor, all supervised). A background supervisor thread polls actor
liveness about once a second; on a dead actor it calls
``db.restart_writer_actor()`` EXPLICITLY, logs loudly, and records the
event — never silently, never half-applied. The 5-minute WatchLoop
(``nomorals/agents/watcher.py``) stays as a second, slower supervisor;
``restart_writer_actor()`` returns False when the actor is alive, so a
double heal is a no-op.

Callers never queue or block on the agent: ``submit`` is fire-and-forget
(the actor's queue is the hand-off) and ``execute`` is bounded by the
writer's own 30s lock timeout. A restart loses any transaction open
across it — the next routed call raises naming the lost transaction
(generation check in ``storage.db``); the agent does not paper over that.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from ..core.errors import TaskCancelled
from ..core.logging_setup import get_logger
from ..core.policy import Capability
from ..storage.db import Database, open_database
from .base import Agent
from .failures import record_failure

__all__ = [
    "DbAgent",
    "get_db_agent",
    "set_db_agent",
    "start_db_agent",
    "stop_db_agent",
]

_log = get_logger(__name__)

#: How often the supervisor thread polls writer-actor liveness.
DEFAULT_POLL_S = 1.0

#: Cap on recorded restart events kept in memory (a restart storm must
#: not grow the list without bound — the count keeps the total).
_MAX_RESTART_EVENTS = 200

#: Process-global publication, mirroring the ambient-document-store
#: pattern (agents/context.py): the composition root starts the agent
#: once at boot and every other organ reaches it from here.
_agent_lock = threading.Lock()
_published_agent: DbAgent | None = None


class DbAgent(Agent):
    """The agent that owns all database writes.

    ``database`` is the main ``Database`` (passed in, or opened from
    ``path`` via :func:`open_database`). :meth:`database_for` hands out
    one funneled ``Database`` per path for the organs that used to open
    their own raw ``sqlite3.connect`` — every handle is supervised.
    """

    role = "db"
    required_capabilities = (Capability.DB_WRITE, Capability.DB_ADMIN)

    def __init__(
        self,
        database: Database | None = None,
        *,
        path: str | None = None,
        poll_s: float = DEFAULT_POLL_S,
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
                "DbAgent needs a real Database (it supervises the writer "
                f"actor); got {type(database).__name__}"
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

    # ── registry ──────────────────────────────────────────────────────────

    def _register(self, db: Database) -> None:
        with self._databases_lock:
            self._databases[str(db.path)] = db

    def database_for(self, path: str, **kwargs: Any) -> Database:
        """One funneled ``Database`` per path, supervised by this agent.

        Callers that used to open their own raw ``sqlite3.connect`` ask
        here instead: the handle they get routes its writes through the
        writer actor, with the reaper, the watchdog, and this agent's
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
        """Supervise the writer actors until cancelled.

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

        Returns how many dead actors were restarted. An actor that has
        not started yet (no write has been routed — lazy start is
        Database's design) is nothing to supervise. A dead actor is
        restarted EXPLICITLY and LOUDLY: a warning, a failure record,
        and an entry in ``self.restarts``. A restart that raises is
        recorded and does not kill the loop — the next round retries.
        """
        restarted = 0
        for path, db in self.databases.items():
            try:
                actor = getattr(db, "_writer_actor", None)
                if actor is None:
                    continue
                if not hasattr(actor, "is_alive") or actor.is_alive():
                    continue
                dead_error = getattr(actor, "dead_error", None)
                _log.warning(
                    "db-agent: writer actor dead for %s (%s) — "
                    "restarting explicitly",
                    path, dead_error or "no error recorded",
                )
                healed = db.restart_writer_actor()
                event = {
                    "at": time.time(),
                    "path": path,
                    "dead_error": str(dead_error) if dead_error else "",
                    "restarted": bool(healed),
                }
                self.restarts.append(event)
                if len(self.restarts) > _MAX_RESTART_EVENTS:
                    del self.restarts[: len(self.restarts) - _MAX_RESTART_EVENTS]
                self.restart_count += 1
                if healed:
                    restarted += 1
                    _log.warning(
                        "db-agent: writer actor restarted for %s "
                        "(restart #%d)", path, self.restart_count,
                    )
                    record_failure(
                        "db_agent.restart_writer_actor",
                        RuntimeError(
                            f"writer actor for {path} died "
                            f"({dead_error or 'no error recorded'}) "
                            "and was restarted by the db agent",
                        ),
                    )
                else:
                    _log.warning(
                        "db-agent: restart_writer_actor() reported the "
                        "actor for %s alive after all — no restart taken",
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
    # write to the actor's queue and returns; ``execute`` is bounded by
    # the writer's own lock timeout. These are thin passthroughs — the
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
        """Wait until the writer actor's queue is empty."""
        return self.database.drain(timeout)

    # ── introspection ─────────────────────────────────────────────────────

    def health(self) -> dict[str, Any]:
        """Per-database health: actor liveness, generation, restarts."""
        out: dict[str, Any] = {
            "role": self.role,
            "state": self.state,
            "restarts": self.restart_count,
            "supervise_rounds": self.supervise_rounds,
            "databases": {},
        }
        for path, db in self.databases.items():
            actor = getattr(db, "_writer_actor", None)
            try:
                lock = db.lock_state()
            except Exception as exc:  # noqa: BLE001 - health must not raise
                lock = {"error": str(exc)}
            try:
                stats = db.stats_snapshot()
            except Exception as exc:  # noqa: BLE001 - health must not raise
                stats = {"error": str(exc)}
            out["databases"][path] = {
                "actor_alive": bool(actor.is_alive()) if actor is not None else None,
                "generation": getattr(actor, "generation", None),
                "dead_error": str(getattr(actor, "dead_error", None) or ""),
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
