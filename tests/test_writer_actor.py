"""Single-writer actor for SQLite (2026-11-12): workers hand writes to a
queue, ONE dedicated writer thread owns the SQLite write connection and
passes the queued writes into SQLite serially; readers keep reading
directly via WAL thread-local connections.

The owner's design, in his words: "have them write somewhere and have a
way it gets passed into sqlite". SQLite allows exactly one writer at a
time — that is the format, not our code — so the ceiling on concurrent
workers was the write lock. The actor removes the lock spinning, the busy
retries and the starvation (fair FIFO); it does NOT parallelize
transactions (one transaction at a time on one connection is inherent).

Durability contract (pinned here + in db.py): the queue is a HANDOFF, not
storage. A write is acknowledged only after the writer applied it (and,
for a transaction, after COMMIT returned), so a write the caller was told
succeeded is durable to exactly the degree SQLite's configured
synchronous mode makes it. A write still sitting in the queue when the
process dies was never acknowledged and is lost; that is the loss window,
bounded by the caller's wait.

NOTE (slice 53, 2026-12-16): the single-writer actor this file was
written against (2026-11-12) was superseded on 2026-12-09 by the
write-agents pool (``_WriteAgents`` in db.py): a pool of sub-agents
named ``nm-db-agent-N``, each with its own connection, claiming jobs
from a shared space instead of one funnel thread. The behaviour tests
in this file still run against the pool unchanged; the death/restart
tests (``AgentsDeathTests``, formerly ``WriterDeathTests``) and the
lock-state writer pin were re-targeted at the pool surface
(``db._ensure_write_agents()`` / ``db.restart_write_agents()``,
``writer_inline_restarts`` stat, "write agents died" errors) — the
pool equivalents already proven in ``test_write_agents.py``'s
``AgentsDeathTests``. The old actor API (``_ensure_writer`` /
``restart_writer_actor`` / ``nm-db-writer``) no longer exists.
"""

from __future__ import annotations

import os
import tempfile
import threading
import time
import unittest
from pathlib import Path

from nomorals.core.errors import StorageError
from nomorals.storage.db import Database
from tests import write_agents_death

_TEST_TMPDIR = os.environ.get("NM_TEST_TMPDIR") or None


def _mem_db(**kwargs) -> Database:
    return Database(":memory:", **kwargs)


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
        # The agents serialize on the write lock: no busy retries, no
        # lock failures — the whole point of the pool. (Slice 53: was
        # "the actor serializes on one connection" under the
        # single-writer design; the lock is the serializer now.)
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
        # The write-lock bound is a constructor kwarg, not a live
        # global: _WRITE_LOCK_TIMEOUT_S is read once, as the
        # Database() default, and transaction() then waits on the
        # instance attribute. Patching the module constant after the
        # db exists is a no-op (slice 52) — the begin then waited the
        # default 30s, and the idle-with-waiter reaper (1s bound, 5s
        # poll) rolled the holder back first, so the begin succeeded
        # instead of failing fast. The 0.5s bound goes in here.
        db = _mem_db(write_lock_timeout_s=0.5)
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
            # The writer is a pool sub-agent now, not the single
            # "nm-db-writer" thread: the name is nm-db-agent-N and
            # the index varies with which agent claimed the
            # transaction (slice 53 — was an exact "nm-db-writer"
            # pin from the 2026-11-12 actor design).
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
        # (Slice 53: renamed from InterruptActorTests / ..._through_actor;
        # same behaviour, pool wording.)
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
    # Slice 53: re-targeted from the single-writer actor
    # (WriterDeathTests / _kill_actor / restart_writer_actor) to the
    # write-agents pool. The pool surface is db._ensure_write_agents()
    # / db.restart_write_agents(); a dead pool is killed the same way
    # test_write_agents.py's AgentsDeathTests kills it — patch the
    # space's claim so the first claim after the patch still returns
    # the trigger job and the next idle claim raises inside
    # _agent_run, which marks the pool dead and fails waiters. The
    # four tests keep proving exactly what the actor versions proved
    # (inline restart on the write path, the restart-rate guard, the
    # queued waiter getting the death error, a mid-transaction
    # restart failing loudly) against the current design; only the
    # mechanism names and the death-error wording changed
    # ("write agents died" / "write agents are dead" for the pool).
    # Slice 67: the four tests were byte-identical to
    # test_write_agents.py's AgentsDeathTests, so the shared
    # mechanics (pool-kill seam, db fixture setup, thread scaffolding,
    # waits, every assertion) now live in tests/write_agents_death.py
    # and these methods are thin wrappers over it. The test names
    # and the behaviour each proves are unchanged.
    def test_dead_agents_restart_inline_on_the_write_path(self):
        write_agents_death.check_dead_agents_restart_inline(self)

    def test_inline_restart_guard_goes_loud_on_rapid_deaths(self):
        write_agents_death.check_inline_restart_guard(self)

    def test_space_waiter_gets_the_death_error(self):
        write_agents_death.check_space_waiter_death(self)

    def test_restart_mid_transaction_is_loud_not_silent(self):
        write_agents_death.check_restart_mid_transaction(self)


class SlowWorkOutsideTransactionTests(unittest.TestCase):
    def test_slow_embed_does_not_hold_the_writer(self):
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
    constructor kwargs here so the tests run in seconds; the prove
    script exercises the real 10s bound. (They were module-constant
    patches before slice 52 — a no-op, since the constants are read
    once as Database() defaults and the reaper reads the instance
    attributes; the tests passed anyway on the default 1s
    waiter-bound / 5s poll, only slower.)"""

    def test_idle_transaction_reclaimed_queued_write_lands(self):
        # idle_txn_reap_waiting_s is the bound that actually fires
        # here: a waiter is queued behind the holder, so the reaper
        # uses the waiting bound (default 1.0s), not idle_txn_reap_s.
        # Both are pinned at 1.0s so the reclaim lands in ~1s.
        db = _mem_db(idle_txn_reap_s=1.0, idle_txn_reap_waiting_s=1.0,
                     watchdog_poll_s=0.2)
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
            w = threading.Thread(target=waiter, daemon=True)
            w.start()
            # The holder sits idle; the reclaim must land the
            # queued write in seconds — not at the 30s waiter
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
        db = _mem_db(idle_txn_reap_s=1.0, watchdog_poll_s=0.2)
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
        db = _mem_db(idle_txn_reap_s=0.5, watchdog_poll_s=0.1)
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


class CloseTests(unittest.TestCase):
    def test_close_then_write_raises(self):
        db = _mem_db()
        db.execute("CREATE TABLE t (a INTEGER)")
        db.close()
        with self.assertRaises(StorageError):
            db.execute("INSERT INTO t VALUES (1)")


if __name__ == "__main__":
    unittest.main()
