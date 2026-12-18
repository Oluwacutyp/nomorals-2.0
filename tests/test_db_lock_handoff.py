"""The DB write-lock hand-off (2026-12-03).

Live defect: scheduler jobs held the database write lock for minutes
(995.6s in the owner's screenshot) and every other writer failed after
a 30s wait. The fix has two parts, both pinned here:

1. THE HAND-OFF — writes that do not need a result are submitted to
   the DB agent (``Database.submit``) and the caller carries on; the
   agent drains them in FIFO order. The victims in the screenshots
   (benchmark records, trajectory records, the trigger purge) all use
   it by default now.
2. THE LONG HOLDER — one statement can no longer wedge the writer
   past 300s (the statement watchdog interrupts it), and the holder
   error names what the holder is doing and is NOT retryable (the
   learned 'retry' fix just burned another 30s against the same
   holder).
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from nomorals.core.errors import StorageError
from nomorals.storage.db import Database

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


class SubmitTests(_FileDbTest):
    def test_submit_returns_immediately_behind_slow_holder(self):
        # The repro from the owner's screenshots: a holder sits on the
        # writer (here an open transaction, the shape the trigger purge
        # died on) and a telemetry write must NOT wait 30s for it.
        db = self.make_db()
        db.execute("CREATE TABLE t (a INTEGER)")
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
            db.submit("INSERT INTO t VALUES (?)", (1,))
            returned_in = time.perf_counter() - t0
            # The caller returns at once — it never waits on the lock.
            self.assertLess(returned_in, 2.0)
            # The write is queued behind the holder, not applied yet:
            # a direct WAL read sees nothing (the writer still holds
            # the transaction open).
            self.assertEqual(
                db.query("SELECT COUNT(*) c FROM t")[0]["c"], 0)
        finally:
            release.set()
            t.join(timeout=10)
        # The agent drains the queued write once the holder releases.
        self.assertTrue(db.drain(timeout=5.0))
        self.assertEqual(
            db.query("SELECT COUNT(*) c FROM t")[0]["c"], 1)

    def test_submit_orders_fifo(self):
        db = self.make_db()
        db.execute("CREATE TABLE t (a INTEGER)")
        for i in (1, 2, 3):
            db.submit("INSERT INTO t VALUES (?)", (i,))
        self.assertTrue(db.drain(timeout=5.0))
        self.assertEqual(
            [r["a"] for r in db.query("SELECT a FROM t ORDER BY rowid")],
            [1, 2, 3])

    def test_submit_refused_inside_transaction(self):
        db = _mem_db()
        self.addCleanup(db.close)
        db.execute("CREATE TABLE t (a INTEGER)")
        with db.transaction(), self.assertRaises(StorageError):
            db.submit("INSERT INTO t VALUES (1)")
        # The transaction itself still works after the refused submit.
        with db.transaction():
            db.execute("INSERT INTO t VALUES (2)")
        self.assertEqual(db.query("SELECT a FROM t"), [{"a": 2}])

    def test_submit_failure_surfaces_in_actor_log_not_caller(self):
        # A submitted write that fails (no such table) must not raise
        # to the caller — it is logged by the actor and counted.
        db = _mem_db()
        self.addCleanup(db.close)
        db.submit("INSERT INTO no_such_table VALUES (1)")
        self.assertTrue(db.drain(timeout=5.0))
        self.assertGreaterEqual(db.stats.get("submit_errors", 0), 1)

    def test_drain_false_when_holder_never_releases(self):
        db = self.make_db()
        db.execute("CREATE TABLE t (a INTEGER)")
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
            db.submit("INSERT INTO t VALUES (1)")
            # The holder never releases inside the drain window.
            self.assertFalse(db.drain(timeout=0.5))
        finally:
            release.set()
            t.join(timeout=10)
        self.assertTrue(db.drain(timeout=5.0))


class VictimTests(unittest.TestCase):
    def test_benchmark_record_async_lands_after_drain(self):
        from nomorals.llm.benchmarks import BenchmarkDB

        bench = BenchmarkDB()
        self.addCleanup(bench.db.close)
        row_id = bench.record("groq", "chat", 0.2, True)
        # The async default returns no id — the row lands later.
        self.assertEqual(row_id, 0)
        self.assertTrue(bench.db.drain(timeout=5.0))
        self.assertEqual(bench.summary("groq")["samples"], 1)

    def test_benchmark_record_sync_returns_id_at_once(self):
        from nomorals.llm.benchmarks import BenchmarkDB

        bench = BenchmarkDB()
        self.addCleanup(bench.db.close)
        row_id = bench.record("groq", "chat", 0.2, True, sync=True)
        self.assertGreater(row_id, 0)
        self.assertEqual(bench.summary("groq")["samples"], 1)

    def test_trajectory_record_async_lands_after_drain(self):
        from nomorals.cognition import TrajectoryStore

        store = TrajectoryStore()
        self.addCleanup(store.db.close)
        # The id is generated client-side, so it is known at once even
        # on the async path — only the row lands later.
        row_id = store._add(
            task_kind="chat", capability="general", model_id="m1",
            success=True, sync=False)
        self.assertTrue(str(row_id).startswith("traj_"))
        store.record(
            task_kind="chat", capability="general", model_id="m1",
            success=True)
        self.assertTrue(store.db.drain(timeout=5.0))
        self.assertGreater(
            store.success_rate("chat", "general", model_id="m1"), 0.9)

    def test_purge_old_async_lands_after_drain(self):
        from nomorals.triggers.store import TriggerStore

        db = _mem_db()
        self.addCleanup(db.close)
        store = TriggerStore(db)
        store.record("trigger_1", "no_match", {"i": 1})
        store.record("trigger_1", "no_match", {"i": 2})
        self.assertEqual(len(store.history("trigger_1")), 2)
        removed = store.purge_old(ttl_s=-1)
        # The async default returns no count — the rows go later.
        self.assertEqual(removed, 0)
        self.assertTrue(db.drain(timeout=5.0))
        self.assertEqual(store.history("trigger_1"), [])


class HolderErrorTests(unittest.TestCase):
    def test_holder_error_names_sql_and_is_not_retryable(self):
        # The waiter must learn WHAT the holder is doing, not just
        # that a lock is held — and the error must not be retryable
        # (retrying just burns another 30s against the same holder).
        # The 0.5s bound is a constructor kwarg, not a live global:
        # _WRITE_LOCK_TIMEOUT_S is read once, as the Database()
        # default, and transaction() waits on the instance attribute.
        # Patching the module constant after the db exists is a no-op
        # (slice 52) — the begin then waited the default 30s and the
        # test took 30.5s; with the kwarg it fails fast at 0.5s.
        db = _mem_db(write_lock_timeout_s=0.5)
        self.addCleanup(db.close)
        db.execute("CREATE TABLE t (a INTEGER)")
        for i in range(100):
            db.execute("INSERT INTO t VALUES (?)", (i,))
        started = threading.Event()
        outcome: list[str] = []

        def holder() -> None:
            try:
                with db.transaction():
                    started.set()
                    db.query(
                        "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL "
                        "SELECT x+1 FROM c LIMIT 30000000) "
                        "SELECT count(*) FROM c, t")
            except BaseException as exc:  # noqa: BLE001 - outcome asserted
                outcome.append(str(exc))

        t = threading.Thread(target=holder, name="writer-holder",
                             daemon=True)
        t.start()
        self.assertTrue(started.wait(10))
        time.sleep(0.5)  # let the statement get deep into its loop
        try:
            with self.assertRaises(StorageError) as cm, db.transaction():
                pass
            self.assertIn("writer-holder", str(cm.exception))
            self.assertIn("held by thread", str(cm.exception))
            # The SQL the holder is running, not just the thread.
            self.assertIn("WITH RECURSIVE", str(cm.exception))
            self.assertFalse(cm.exception.retryable)
        finally:
            db.interrupt_thread(t.ident)
            t.join(timeout=10)

    def test_statement_watchdog_interrupts_long_statement(self):
        # The 995s holder: a single statement, no transaction open to
        # reap, so the reaper never ran. The statement watchdog must
        # interrupt it past the bound — with nobody calling
        # interrupt_thread.
        #
        # The bounds are constructor kwargs, not live globals:
        # _STALE_STMT_S / _WATCHDOG_POLL_S are read once, as
        # Database() defaults, and the watchdog then reads the
        # instance attributes (stmt_interrupt_s / watchdog_poll_s).
        # Patching the module constants after the db exists is a
        # no-op — the watchdog would only fire at 300s and this
        # test gives up at 20s. So the small bounds go in here.
        db = Database(":memory:", stmt_interrupt_s=2.0,
                      watchdog_poll_s=0.5)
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
        t.join(timeout=20)
        self.assertFalse(t.is_alive())
        # Either the "interrupted" error itself, or the loud watchdog
        # rollback the poison arm raises at the transaction exit —
        # both prove the watchdog fired; the rollback message names
        # the watchdog explicitly.
        self.assertTrue(
            any("interrupted" in o.lower() or "watchdog" in o.lower()
                for o in outcome),
            f"expected an interrupt/watchdog outcome in {outcome}")
        # The writer is free again: a fresh transaction completes.
        self.assertIsNone(db.lock_state()["write_lock_holder"])
        with db.transaction():
            db.execute("INSERT INTO t VALUES (999)")
        self.assertEqual(
            db.query("SELECT COUNT(*) c FROM t WHERE a = 999")[0]["c"], 1)


class SchedulerThreadNameTests(unittest.TestCase):
    def test_worker_thread_name_carries_job_name(self):
        # The holder error names the thread; the thread name must
        # therefore carry the JOB name, not just the run-id prefix —
        # "sched-job-01M87M2F" never said which job held the lock.
        from nomorals.agents.scheduler import Scheduler

        db = _mem_db()
        db.migrate()
        self.addCleanup(db.close)

        def slow_call(tool, capabilities=None, **kw):
            time.sleep(2.0)
            return SimpleNamespace(ok=True, value="ok", error=None)

        tools = SimpleNamespace(call=slow_call)
        ctx = SimpleNamespace(db=db, tools=tools,
                              settings=SimpleNamespace(), extras={})
        sched = Scheduler(ctx)
        row = {
            "id": "01M8WGQ2ZMH60MPNCGY0PTF2VF",
            "name": "own-domain mail sweep",
            "payload": json.dumps({"tool": "mail.sweep", "args": {}}),
            "payload_kind": "tool",
        }
        seen: list[str] = []
        done = threading.Event()

        def run() -> None:
            try:
                sched._run_payload_guarded(row, timeout_s=30)
            finally:
                done.set()

        runner = threading.Thread(target=run, daemon=True)
        runner.start()
        try:
            deadline = time.monotonic() + 10.0
            while time.monotonic() < deadline:
                names = [th.name for th in threading.enumerate()]
                hit = [n for n in names
                       if n.startswith("sched-job-own-domain-mail-sweep-")]
                if hit:
                    seen.extend(hit)
                    break
                time.sleep(0.05)
            self.assertTrue(
                seen,
                "no worker thread named sched-job-own-domain-mail-sweep-* "
                f"appeared; threads were "
                f"{[th.name for th in threading.enumerate()]}")
            self.assertIn("01M8WGQ2", seen[0])
        finally:
            self.assertTrue(done.wait(10))
            runner.join(timeout=10)


if __name__ == "__main__":
    unittest.main()
