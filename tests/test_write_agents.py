"""Write agents for SQLite (2026-12-09, reshaped from the 2026-11-12
single-writer actor): every worker writes DIRECTLY to the database
agent — the write drops into the agent's space, one of the agent's own
sub-agents claims it and applies it itself, directly, on its own
connection, under the bounded (30s) write lock; readers keep reading
directly via WAL thread-local connections.

The owner's order: every worker/agent writes directly to the database
agent, anyhow; the agent has a space to take every write from anyone,
and its own sub-agents to arrange them; the agent writes directly to
the database itself. No queue, no single writer thread. SQLite allows
exactly one writer at a time — that is the format, not our code — so
the ceiling on concurrent workers was the write lock. The agents remove
the lock spinning, the busy retries and the starvation; they do NOT
parallelize transactions (one transaction at a time is inherent).

Durability contract (pinned here + in db.py): the space is a HANDOFF,
not storage. A write is acknowledged only after an agent applied it
(and, for a transaction, after COMMIT returned), so a write the caller
was told succeeded is durable to exactly the degree SQLite's configured
synchronous mode makes it. A write still sitting in the space when the
process dies was never acknowledged and is lost; that is the loss window,
bounded by the caller's wait.
"""

from __future__ import annotations

import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from nomorals.core.errors import StorageError
from nomorals.storage.db import Database

_TEST_TMPDIR = os.environ.get("NM_TEST_TMPDIR") or None


def _mem_db() -> Database:
    return Database(":memory:")


class _FileDbTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(dir=_TEST_TMPDIR)
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "test.db"

    def make_db(self) -> Database:
        db = Database(self.path)
        self.addCleanup(db.close)
        return db


class ConcurrentWriterTests(_FileDbTest):
    def test_eight_threads_write_without_retries_or_errors(self):
        db = self.make_db()
        db.execute("CREATE TABLE w (n INTEGER)")
        errors: list[BaseException] = []

        def worker(k: int) -> None:
            try:
                for i in range(100):
                    db.insert("w", {"n": k * 1000 + i})
            except BaseException as exc:  # noqa: BLE001 - collected, asserted
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(k,), daemon=True)
                   for k in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        self.assertEqual(errors, [])
        self.assertTrue(all(not t.is_alive() for t in threads))
        self.assertEqual(
            db.query("SELECT COUNT(*) c FROM w")[0]["c"], 800)
        # The agents serialize under one lock: no busy retries, no
        # lock failures — the whole point of the space.
        self.assertEqual(db.stats.get("retries", 0), 0)
        self.assertEqual(db.stats.get("errors", 0), 0)

    def test_concurrent_transactions_all_commit(self):
        db = self.make_db()
        db.execute("CREATE TABLE t (a INTEGER)")
        errors: list[BaseException] = []

        def worker(k: int) -> None:
            try:
                for _ in range(20):
                    with db.transaction():
                        db.execute("INSERT INTO t VALUES (?)", (k,))
            except BaseException as exc:  # noqa: BLE001 - collected
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(k,), daemon=True)
                   for k in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        self.assertEqual(errors, [])
        self.assertEqual(
            db.query("SELECT COUNT(*) c FROM t")[0]["c"], 80)

    def test_memory_db_is_shared_across_threads(self):
        # Plain ":memory:" used to be per-connection: a reader thread
        # silently read a DIFFERENT empty database. The shared-cache URI
        # makes every connection of one Database see the same database.
        db = _mem_db()
        self.addCleanup(db.close)
        db.execute("CREATE TABLE t (a INTEGER)")
        db.insert("t", {"a": 7})
        seen: list[list[dict]] = []

        def reader() -> None:
            seen.append(db.query("SELECT a FROM t"))

        t = threading.Thread(target=reader, daemon=True)
        t.start()
        t.join(timeout=10)
        self.assertEqual(seen, [[{"a": 7}]])


class RoutedCursorTests(unittest.TestCase):
    def test_routed_cursor_surface(self):
        db = _mem_db()
        self.addCleanup(db.close)
        db.execute("CREATE TABLE t (a INTEGER)")
        cur = db.execute("INSERT INTO t VALUES (5)")
        self.assertEqual(int(cur.lastrowid or 0), 1)
        cur = db.execute("UPDATE t SET a = 6 WHERE a = 5")
        self.assertEqual(cur.rowcount, 1)
        with db.transaction():
            db.execute("INSERT INTO t VALUES (6)")
            db.execute("INSERT INTO t VALUES (7)")
            cur = db.execute("SELECT a FROM t ORDER BY a")
            # The routed cursor returns sqlite3.Row, exactly like the
            # direct path's cursor — query() is the dict-converting layer.
            self.assertEqual(dict(cur.fetchone()), {"a": 6})
            # Rows are 6, 6, 7 (the updated row + the two inserts).
            self.assertEqual([dict(r) for r in cur.fetchmany(1)], [{"a": 6}])
            self.assertEqual([dict(r) for r in cur.fetchall()], [{"a": 7}])
            cur2 = db.execute("SELECT a FROM t ORDER BY a")
            self.assertEqual([dict(r) for r in cur2],
                             [{"a": 6}, {"a": 6}, {"a": 7}])
            with self.assertRaises(StorageError):
                cur2.execute("SELECT 1")
        self.assertEqual(
            db.query("SELECT COUNT(*) c FROM t")[0]["c"], 3)

    def test_executemany_and_executescript_routed(self):
        db = _mem_db()
        self.addCleanup(db.close)
        db.execute("CREATE TABLE t (a INTEGER)")
        cur = db.executemany("INSERT INTO t VALUES (?)", [(1,), (2,), (3,)])
        self.assertEqual(cur.rowcount, 3)
        db.executescript("CREATE TABLE u (b TEXT); INSERT INTO u VALUES ('x');")
        self.assertEqual(db.query("SELECT b FROM u"), [{"b": "x"}])
        self.assertEqual(
            db.query("SELECT COUNT(*) c FROM t")[0]["c"], 3)


class ManualTransactionTests(unittest.TestCase):
    def test_manual_begin_rollback(self):
        db = _mem_db()
        self.addCleanup(db.close)
        db.execute("CREATE TABLE t (a INTEGER)")
        self.assertFalse(db.connection_in_transaction)
        db.execute("BEGIN")
        self.assertTrue(db.connection_in_transaction)
        db.execute("INSERT INTO t VALUES (9)")
        self.assertEqual(db.query("SELECT a FROM t"), [{"a": 9}])
        db.execute("ROLLBACK")
        self.assertFalse(db.connection_in_transaction)
        self.assertEqual(db.query("SELECT COUNT(*) c FROM t")[0]["c"], 0)

    def test_double_begin_and_stray_commit_raise(self):
        db = _mem_db()
        self.addCleanup(db.close)
        db.execute("CREATE TABLE t (a INTEGER)")
        db.execute("BEGIN")
        try:
            with self.assertRaises(StorageError):
                db.execute("BEGIN")
        finally:
            db.execute("ROLLBACK")
        with self.assertRaises(StorageError):
            db.execute("COMMIT")


class BoundedAcquireTests(unittest.TestCase):
    def test_second_transaction_fails_fast_naming_holder(self):
        db = _mem_db()
        self.addCleanup(db.close)
        entered = threading.Event()
        release = threading.Event()

        def holder() -> None:
            with db.transaction():
                entered.set()
                release.wait(30)

        t = threading.Thread(target=holder, name="writer-holder",
                             daemon=True)
        t.start()
        self.assertTrue(entered.wait(10))
        try:
            with mock.patch(
                    "nomorals.storage.db._WRITE_LOCK_TIMEOUT_S", 0.5):
                t0 = time.perf_counter()
                with self.assertRaises(StorageError) as cm, db.transaction():
                    pass
                waited = time.perf_counter() - t0
            self.assertLess(waited, 10)
            self.assertIn("writer-holder", str(cm.exception))
            self.assertIn("held by thread", str(cm.exception))
        finally:
            release.set()
            t.join(timeout=10)
        with db.transaction():
            db.execute("CREATE TABLE t (a INTEGER)")
            db.execute("INSERT INTO t VALUES (1)")
        self.assertEqual(db.query("SELECT a FROM t"), [{"a": 1}])

    def test_lock_state_names_owner_thread_and_writer(self):
        db = _mem_db()
        self.addCleanup(db.close)
        entered = threading.Event()
        release = threading.Event()

        def holder() -> None:
            with db.transaction():
                entered.set()
                release.wait(30)

        t = threading.Thread(target=holder, name="writer-state",
                             daemon=True)
        t.start()
        self.assertTrue(entered.wait(10))
        try:
            state = db.lock_state()
            holder_state = state["write_lock_holder"]
            self.assertIsNotNone(holder_state)
            # "thread" stays the OWNER thread's name (the dbstall pin);
            # the writer thread is an extra field, not a replacement.
            self.assertEqual(holder_state["thread"], "writer-state")
            self.assertTrue(
                str(holder_state["writer_thread"]).startswith("nm-db-agent"),
                f"expected an agent name, got {holder_state['writer_thread']!r}")
            self.assertGreaterEqual(holder_state["held_s"], 0)
            self.assertEqual(state["open_transactions"], 1)
        finally:
            release.set()
            t.join(timeout=10)
        self.assertIsNone(db.lock_state()["write_lock_holder"])


class InterruptAgentsTests(unittest.TestCase):
    def test_interrupt_aborts_stuck_fetchall_through_agents(self):
        # The stuck fetchall runs on an AGENT's connection (inside a
        # routed transaction), so interrupt_thread(worker) must map the
        # worker to the agents' current job and interrupt the agent.
        db = _mem_db()
        self.addCleanup(db.close)
        db.execute("CREATE TABLE t (a INTEGER)")
        for i in range(100):
            db.execute("INSERT INTO t VALUES (?)", (i,))
        started = threading.Event()
        outcome: list[str] = []

        def worker() -> None:
            try:
                with db.transaction():
                    started.set()
                    db.query(
                        "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL "
                        "SELECT x+1 FROM c LIMIT 30000000) "
                        "SELECT count(*) FROM c, t")
            except BaseException as exc:  # noqa: BLE001 - outcome asserted
                outcome.append(str(exc))

        t = threading.Thread(target=worker, name="writer-stuck",
                             daemon=True)
        t.start()
        self.assertTrue(started.wait(10))
        time.sleep(0.5)  # let the fetchall get deep into its stepping loop
        self.assertTrue(db.interrupt_thread(t.ident))
        t.join(timeout=10)
        self.assertFalse(t.is_alive())
        self.assertTrue(any("interrupted" in o.lower() for o in outcome),
                        f"expected 'interrupted' in {outcome}")
        self.assertIsNone(db.lock_state()["write_lock_holder"])
        with db.transaction():
            db.execute("INSERT INTO t VALUES (999)")
        self.assertEqual(
            db.query("SELECT COUNT(*) c FROM t WHERE a = 999")[0]["c"], 1)

    def test_interrupt_unknown_thread_is_false(self):
        db = _mem_db()
        self.addCleanup(db.close)
        self.assertFalse(db.interrupt_thread(999999999))


class AgentsDeathTests(_FileDbTest):
    def _kill_agents(self, db: Database) -> None:
        # Kill the pool for real: patch the space's claim so the FIRST
        # claim after the patch still returns the trigger job (so the
        # trigger is applied, proving the pool was alive and working),
        # and the next idle claim raises inside _agent_run, which marks
        # the pool dead and fails waiters. The trigger is a SELECT
        # submitted straight to the agents (no visible side effect).
        # While a transaction is open only its owner's jobs are
        # claimable, so the trigger carries the transaction owner's
        # ident and the owning agent claims it.
        from nomorals.storage.db import _WriteJob

        agents = db._ensure_write_agents()
        orig_claim = agents._space.claim
        claimed = [0]

        def _claim_once(ident, txn_owner, txn_agent):
            job = orig_claim(ident, txn_owner, txn_agent)
            if job is not None:
                claimed[0] += 1
                return job
            if claimed[0] > 0:
                raise RuntimeError("simulated agents death")
            return None

        agents._space.claim = _claim_once  # type: ignore[method-assign]
        owner = agents.txn_owner
        if owner is None:
            owner = threading.get_ident()
        job = _WriteJob("stmt", "SELECT 1", (), owner,
                        "test", agents.generation)
        agents.enqueue(job)
        self.assertTrue(job.event.wait(5))
        for _ in range(100):
            if not agents.is_alive():
                break
            time.sleep(0.05)
        self.assertFalse(agents.is_alive())

    def test_dead_agents_restart_inline_on_the_write_path(self):
        # Reliability sweep: dead agents no longer fail every write
        # until the db-agent's next poll — the write path restarts them
        # inline (the same explicit restart, triggered by demand).
        # The loud failure survives only past the restart-rate guard.
        db = self.make_db()
        db.execute("CREATE TABLE t (a INTEGER)")
        db.insert("t", {"a": 1})
        self.assertFalse(db.restart_write_agents())  # alive: nothing to do
        self._kill_agents(db)
        db.insert("t", {"a": 2})
        self.assertEqual(
            db.query("SELECT COUNT(*) c FROM t")[0]["c"], 2)
        self.assertEqual(db.stats.get("writer_inline_restarts", 0), 1)

    def test_inline_restart_guard_goes_loud_on_rapid_deaths(self):
        # Reliability sweep: past the guard (3 inline restarts in
        # 60s) the write path goes loud again — rapidly-dying agents
        # mean a poisoned database, and a hot restart loop is worse
        # than a loud failure. The operator restart still recovers.
        db = self.make_db()
        db.execute("CREATE TABLE t (a INTEGER)")
        for i in range(3):
            self._kill_agents(db)
            db.insert("t", {"a": i})
        self._kill_agents(db)
        with self.assertRaises(StorageError) as cm:
            db.insert("t", {"a": 99})
        self.assertIn("write agents are dead", str(cm.exception))
        self.assertIn("inline restart refused", str(cm.exception))
        self.assertTrue(db.restart_write_agents())
        db.insert("t", {"a": 99})
        self.assertEqual(
            db.query("SELECT COUNT(*) c FROM t")[0]["c"], 4)

    def test_space_waiter_gets_the_death_error(self):
        db = self.make_db()
        db.execute("CREATE TABLE t (a INTEGER)")
        entered = threading.Event()
        release = threading.Event()

        def holder() -> None:
            with db.transaction():
                entered.set()
                release.wait(30)

        t = threading.Thread(target=holder, name="writer-death-holder",
                             daemon=True)
        t.start()
        self.assertTrue(entered.wait(10))
        outcome: list[str] = []

        def waiter() -> None:
            try:
                with db.transaction():
                    pass
            except BaseException as exc:  # noqa: BLE001 - outcome asserted
                outcome.append(str(exc))

        w = threading.Thread(target=waiter, daemon=True)
        w.start()
        time.sleep(0.5)  # let the waiter's begin reach the space
        try:
            self._kill_agents(db)
        finally:
            release.set()
            t.join(timeout=10)
        w.join(timeout=10)
        self.assertFalse(w.is_alive())
        self.assertTrue(
            any("write agents died" in o for o in outcome),
            f"expected death error in {outcome}")

    def test_restart_mid_transaction_is_loud_not_silent(self):
        db = self.make_db()
        db.execute("CREATE TABLE t (a INTEGER)")
        entered = threading.Event()
        outcome: list[str] = []

        def holder() -> None:
            try:
                with db.transaction():
                    db.execute("INSERT INTO t VALUES (1)")
                    entered.set()  # the first row has LANDED on the writer
                    time.sleep(2.0)  # the restart lands mid-transaction
                    # The next routed call must fail LOUDLY: the transaction
                    # is gone, and continuing outside one would be silent
                    # de-transactionalization.
                    try:
                        db.execute("INSERT INTO t VALUES (2)")
                    except StorageError as exc:
                        outcome.append(str(exc))
                    else:
                        outcome.append("NO ERROR — silently de-transactionalized")
            except BaseException as exc:  # noqa: BLE001 - outcome asserted
                outcome.append(f"UNEXPECTED {exc!r}")

        t = threading.Thread(target=holder, daemon=True)
        t.start()
        self.assertTrue(entered.wait(10))
        time.sleep(0.3)
        self._kill_agents(db)
        self.assertTrue(db.restart_write_agents())
        t.join(timeout=10)
        self.assertFalse(t.is_alive())
        self.assertTrue(
            any("transaction was lost" in o for o in outcome),
            f"expected 'transaction was lost' in {outcome}")
        # The lost transaction's row never landed; a fresh transaction
        # works normally afterwards.
        self.assertEqual(
            db.query("SELECT COUNT(*) c FROM t")[0]["c"], 0)
        with db.transaction():
            db.execute("INSERT INTO t VALUES (3)")
        self.assertEqual(
            db.query("SELECT COUNT(*) c FROM t")[0]["c"], 1)


class SlowWorkOutsideTransactionTests(unittest.TestCase):
    def test_slow_embed_does_not_hold_the_agents(self):
        # The call-site fix: MemoryManager.remember embeds BEFORE the
        # transaction, so a 1s embed must not serialize a concurrent
        # writer. (On the old shape — embed inside the transaction —
        # the concurrent transaction waited the full second.)
        from types import SimpleNamespace

        from nomorals.memory.manager import MemoryManager

        db = _mem_db()
        self.addCleanup(db.close)
        db.migrate()

        class SlowEmbedder:
            def embed(self, text: str) -> list[float]:
                time.sleep(1.0)
                return [0.0, 1.0]

            def embed_many(self, texts: list[str]) -> list[list[float]]:
                return [self.embed(t) for t in texts]

        ctx = SimpleNamespace(db=db, settings=None, router=None)
        mgr = MemoryManager(ctx, embedder=SlowEmbedder(),
                            vector_backend="legacy")
        done: list[str] = []
        errors: list[BaseException] = []

        def storer() -> None:
            try:
                mgr.remember("slow memory", index=True)
                done.append("stored")
            except BaseException as exc:  # noqa: BLE001 - asserted below
                errors.append(exc)

        t = threading.Thread(target=storer, daemon=True)
        t0 = time.perf_counter()
        t.start()
        # While the embed is still running (no transaction open yet),
        # a concurrent transaction must complete promptly.
        time.sleep(0.2)
        with db.transaction():
            db.execute("CREATE TABLE IF NOT EXISTS probe (a INTEGER)")
            db.execute("INSERT INTO probe VALUES (1)")
        waited = time.perf_counter() - t0
        self.assertLess(waited, 0.9)
        t.join(timeout=10)
        self.assertEqual(errors, [])
        self.assertEqual(done, ["stored"])
        self.assertEqual(
            db.query("SELECT COUNT(*) c FROM probe")[0]["c"], 1)


class IdleHolderReapTests(unittest.TestCase):
    """Idle-holder reclaim (2026-12-03): an open transaction with no
    statement in flight whose owner has issued nothing for
    _IDLE_TXN_REAP_S is reclaimed in seconds, not at the 300s total
    bound — the live sched-job-O1M87M2F shape, where the scheduler's
    abandon interrupt could not free the holder (it only aborts a
    step in flight, and an idle holder has none). The bounds are
    patched small here so the tests run in seconds; the prove script
    exercises the real 10s bound."""

    def test_idle_transaction_reclaimed_space_write_lands(self):
        db = _mem_db()
        self.addCleanup(db.close)
        db.execute("CREATE TABLE t (a INTEGER)")
        entered = threading.Event()
        release = threading.Event()
        outcome: list[str] = []
        landed: list[float] = []

        def holder() -> None:
            try:
                with db.transaction():
                    db.execute("INSERT INTO t VALUES (1)")
                    entered.set()
                    release.wait(30)
            except BaseException as exc:  # noqa: BLE001 - outcome asserted
                outcome.append(str(exc))

        def waiter() -> None:
            try:
                t0 = time.perf_counter()
                db.insert("t", {"a": 2})
                landed.append(time.perf_counter() - t0)
            except BaseException as exc:  # noqa: BLE001 - outcome asserted
                outcome.append(f"WAITER {exc!r}")

        t = threading.Thread(target=holder, name="idle-holder",
                             daemon=True)
        t.start()
        self.assertTrue(entered.wait(10))
        try:
            with mock.patch("nomorals.storage.db._IDLE_TXN_REAP_S", 1.0, create=True), \
                    mock.patch("nomorals.storage.db._WATCHDOG_POLL_S", 0.2):
                w = threading.Thread(target=waiter, daemon=True)
                w.start()
                # The holder sits idle; the reclaim must land the
                # waiting write in seconds — not at the 30s waiter
                # bound and never at the 300s total bound.
                w.join(timeout=10)
                self.assertFalse(w.is_alive())
                self.assertEqual(len(landed), 1)
                self.assertLess(landed[0], 10)
        finally:
            release.set()
            t.join(timeout=10)
        self.assertFalse(t.is_alive())
        # The holder's transaction was rolled back ATOMICALLY (its row
        # never landed) and it failed LOUDLY on exit — never silent,
        # never half-applied.
        self.assertEqual(
            db.query("SELECT a FROM t ORDER BY a"), [{"a": 2}])
        self.assertTrue(
            any("transaction was lost" in o for o in outcome),
            f"expected loud 'transaction was lost' in {outcome}")
        self.assertTrue(
            any("rolled back by the stale-transaction watchdog" in o
                for o in outcome),
            f"expected watchdog rollback named in {outcome}")
        self.assertIsNone(db.lock_state()["write_lock_holder"])
        # The writer is healthy afterwards: a fresh transaction works.
        with db.transaction():
            db.execute("INSERT INTO t VALUES (3)")
        self.assertEqual(
            db.query("SELECT COUNT(*) c FROM t")[0]["c"], 2)

    def test_active_transaction_not_reaped_by_idle_watch(self):
        db = _mem_db()
        self.addCleanup(db.close)
        db.execute("CREATE TABLE t (a INTEGER)")
        entered = threading.Event()
        outcome: list[str] = []

        def holder() -> None:
            try:
                with db.transaction():
                    for k in range(10):
                        db.execute("INSERT INTO t VALUES (?)", (k,))
                        entered.set()
                        time.sleep(0.3)
            except BaseException as exc:  # noqa: BLE001 - outcome asserted
                outcome.append(str(exc))

        with mock.patch("nomorals.storage.db._IDLE_TXN_REAP_S", 1.0, create=True), \
                mock.patch("nomorals.storage.db._WATCHDOG_POLL_S", 0.2):
            t = threading.Thread(target=holder, name="active-holder",
                                 daemon=True)
            t.start()
            self.assertTrue(entered.wait(10))
            t.join(timeout=15)
        self.assertFalse(t.is_alive())
        # Ten statements 0.3s apart span 3s — past the 1s idle bound
        # in total, but every statement refreshes the idle clock, so
        # the transaction must commit whole, never be reaped mid-work.
        self.assertEqual(outcome, [])
        self.assertEqual(
            db.query("SELECT COUNT(*) c FROM t")[0]["c"], 10)

    def test_inflight_statement_not_reaped_by_idle_watch(self):
        db = _mem_db()
        self.addCleanup(db.close)
        db.execute("CREATE TABLE t (a INTEGER)")
        entered = threading.Event()
        outcome: list[str] = []
        seen: list[list[dict]] = []

        def holder() -> None:
            try:
                with db.transaction():
                    entered.set()
                    # One statement in flight for ~2s (measured ~0.67s
                    # per 1M rows on this box): the idle reaper must
                    # never fire while _current is set — that is the
                    # statement watchdog's job, at 300s.
                    seen.append(db.query(
                        "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL "
                        "SELECT x+1 FROM c LIMIT 3000000) "
                        "SELECT count(*) n FROM c"))
                    db.execute("INSERT INTO t VALUES (1)")
            except BaseException as exc:  # noqa: BLE001 - outcome asserted
                outcome.append(str(exc))

        with mock.patch("nomorals.storage.db._IDLE_TXN_REAP_S", 0.5, create=True), \
                mock.patch("nomorals.storage.db._WATCHDOG_POLL_S", 0.1):
            t = threading.Thread(target=holder, name="inflight-holder",
                                 daemon=True)
            t.start()
            self.assertTrue(entered.wait(10))
            t.join(timeout=15)
        self.assertFalse(t.is_alive())
        self.assertEqual(outcome, [])
        self.assertEqual(seen, [[{"n": 3000000}]])
        self.assertEqual(
            db.query("SELECT COUNT(*) c FROM t")[0]["c"], 1)


    def test_queued_owner_statement_is_not_idle(self):
        # A transaction whose NEXT statement is already queued in the
        # space is working, not idling — the agents are merely slow
        # to claim it (loaded box). The idle reaper must not roll it
        # back: the queued job is the owner's own, so it also must
        # not read as a "waiter" tightening the idle bound. This is
        # the watchdog-reaped migrate / games-suite flake shape.
        from nomorals.storage.db import _WriteAgents, _WriteJob

        db = _mem_db()
        self.addCleanup(db.close)
        conn = db._connection()
        conn.execute("CREATE TABLE t (a INTEGER)")
        conn.commit()
        conn.execute("BEGIN")
        conn.execute("INSERT INTO t VALUES (1)")
        agents = _WriteAgents(db, 0)
        owner = threading.get_ident()
        now = time.monotonic()
        agents._txn_owner = owner
        agents._txn_owner_name = "queued-owner"
        agents._txn_since = now - 5
        agents._txn_last_activity = now - 5
        agents._txn_conn = conn
        agents._txn_agent = 999999
        job = _WriteJob("execute", "INSERT INTO t VALUES (2)", (),
                        owner, "queued-owner", 0)
        agents._space.submit_job(job, 0)
        try:
            self.assertFalse(
                agents._maybe_reap_stale_txn(waiter_waiting=True))
            self.assertTrue(conn.in_transaction)
        finally:
            conn.rollback()


    def test_nested_savepoint_depth_restored_on_cleanup_failure(self):
        # If the watchdog rolled the transaction back, the nested
        # savepoint's ROLLBACK TO / RELEASE fail too. Depth must
        # still restore and the ORIGINAL exception must propagate —
        # a leaked depth poisons every later routed call on the
        # thread with a stale-generation error.
        db = _mem_db()
        self.addCleanup(db.close)
        db.execute("CREATE TABLE t (a INTEGER)")
        real_execute = db.execute

        def flaky(sql, params=()):
            if str(sql).startswith(("ROLLBACK TO", "RELEASE")):
                raise StorageError("no such savepoint")
            return real_execute(sql, params)

        with db.transaction():
            db.execute("INSERT INTO t VALUES (1)")
            with mock.patch.object(db, "execute", flaky), \
                    self.assertRaises(ValueError), db.transaction():
                raise ValueError("inner boom")
            self.assertEqual(getattr(db._depth, "value", 0), 1)
        self.assertEqual(getattr(db._depth, "value", 0), 0)
        # the thread is usable afterwards, not generation-poisoned
        self.assertEqual(
            db.query("SELECT COUNT(*) c FROM t")[0]["c"], 1)

    def test_sync_on_other_connection_does_not_clear_txn_owner(self):
        # A job that applied on a DIFFERENT agent's connection (the
        # stale claim-snapshot race: an agent wakes from the space
        # wait and claims the owner's next statement believing no
        # transaction is open) must not clear the txn registry
        # while the real transaction stays open on its connection —
        # that desync left the transaction dangling and the next
        # DDL died "database table is locked" mid-migrate.
        from nomorals.storage.db import _WriteAgents, _WriteJob

        db = _mem_db()
        self.addCleanup(db.close)
        conn = db._connection()
        conn.execute("CREATE TABLE t (a INTEGER)")
        conn.commit()
        conn.execute("BEGIN")
        conn.execute("INSERT INTO t VALUES (1)")
        import sqlite3
        other = sqlite3.connect(db._memory_uri, uri=True,
                                isolation_level=None)
        self.addCleanup(other.close)
        self.assertIsNot(other, conn)
        self.assertFalse(other.in_transaction)
        agents = _WriteAgents(db, 0)
        owner = threading.get_ident()
        agents._txn_owner = owner
        agents._txn_owner_name = "owner"
        agents._txn_since = time.monotonic()
        agents._txn_last_activity = time.monotonic()
        agents._txn_conn = conn
        agents._txn_agent = 424242
        job = _WriteJob("stmt", "CREATE TABLE x (a INTEGER)", (),
                        owner, "owner", 0)
        try:
            # sync as if that job applied on the other connection
            # (not in a transaction): owner must survive.
            agents._sync_txn_state(job, other, 434343)
            self.assertEqual(agents._txn_owner, owner)
            self.assertTrue(conn.in_transaction)
        finally:
            conn.rollback()


class CloseTests(unittest.TestCase):
    def test_close_then_write_raises(self):
        db = _mem_db()
        db.execute("CREATE TABLE t (a INTEGER)")
        db.close()
        with self.assertRaises(StorageError):
            db.execute("INSERT INTO t VALUES (1)")


if __name__ == "__main__":
    unittest.main()
