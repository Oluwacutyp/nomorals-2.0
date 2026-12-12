"""Scheduler OOM / thread-exhaustion bounds (load-probe driven).

Before (base 757d14b probe): 40 due detached jobs -> 40 live threads
(cap default unlimited, check-then-start race); _dispatch_pool queued
198 of 200 futures in memory; 6 concurrent dispatch callers spawned
12 pool threads at max_concurrent=2; agent tick materialized all
3,001 due rows at once (14.7MB traced); user tick loaded 3,000 FUTURE
one-time tasks every second (2.9MB, 0.24s); dead abandoned-registry
keys and duplicate listeners never pruned.

Bounds here are supervision, not capability caps: every due job still
runs in the same tick (pagination), detached excess defers with retry
(never drops), and explicit 0 still means unlimited where it did.
"""
from __future__ import annotations

import asyncio
import os
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from nomorals.agents.scheduler import Scheduler as AgentScheduler
from nomorals.scheduler.scheduler import Scheduler as UserScheduler
from nomorals.storage.db import Database


def _ctx(db):
    tools = SimpleNamespace(
        call=lambda tool, capabilities=None, **kw: SimpleNamespace(
            ok=True, value="ok", error=None))
    return SimpleNamespace(db=db, tools=tools, settings=SimpleNamespace(),
                           extras={})


def _agent(**kw):
    db = Database(":memory:")
    db.migrate()
    return AgentScheduler(_ctx(db), **kw), db


def _user(**kw):
    db = Database(":memory:")
    db.migrate()
    return UserScheduler(db, **kw), db


class DetachedBoundTests(unittest.TestCase):
    def test_default_detached_cap_is_bounded(self):
        sched, _db = _agent(max_concurrent=2)
        self.assertGreater(sched.detached_cap, 0)

    def test_explicit_zero_detached_cap_stays_unlimited(self):
        sched, _db = _agent(max_concurrent=2, detached_cap=0)
        self.assertEqual(sched.detached_cap, 0)
        with mock.patch.dict(os.environ,
                             {"NM_SCHEDULER_DETACHED_CAP": "0"}):
            sched2, _ = _agent(max_concurrent=2)
        self.assertEqual(sched2.detached_cap, 0)

    def test_detached_reservation_is_atomic(self):
        sched, _db = _agent(max_concurrent=2, detached_cap=3)
        results = []
        barrier = threading.Barrier(20)

        def grab():
            barrier.wait()
            results.append(sched._reserve_detached_slot()[0])

        threads = [threading.Thread(target=grab) for _ in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(results.count(True), 3)
        self.assertEqual(sched._detached_active, 3)

    def test_detached_load_defers_excess_never_drops(self):
        sched, db = _agent(max_concurrent=2, detached_cap=3)
        release = threading.Event()
        started = {"n": 0}
        lock = threading.Lock()

        def slow(payload, job_name="", **kw):
            with lock:
                started["n"] += 1
            release.wait(10)
            return SimpleNamespace(ok=True, value="ok", error=None), None, None

        sched._run_tool_report = slow
        base = threading.active_count()
        for i in range(10):
            job = sched.add(f"det-{i}", "every 1h", "tool",
                            {"tool": "t", "args": {}}, detached=True)
            db.execute("UPDATE schedule_jobs SET next_run=? WHERE id=?",
                       (time.time() - 1, job["id"]))
        try:
            outcomes = sched.tick()
            time.sleep(0.3)
            self.assertLessEqual(threading.active_count() - base, 3)
            self.assertEqual(sched._detached_active, 3)
            deferred = [o for o in outcomes if not o["ok"]]
            self.assertEqual(len(deferred), 7)
            for out in deferred:
                self.assertTrue(out["will_retry"])
                self.assertGreater(out["next_run"], time.time())
        finally:
            release.set()
            deadline = time.monotonic() + 10
            while sched._detached_active and time.monotonic() < deadline:
                time.sleep(0.05)


class DispatchPoolBoundTests(unittest.TestCase):
    def _file_sched(self, tmp):
        db = Database(os.path.join(tmp, "sched.db"))
        db.migrate()
        return AgentScheduler(_ctx(db), max_concurrent=2), db

    def test_dispatch_window_bounds_queued_futures(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            sched, _db = self._file_sched(tmp)
            release = threading.Event()
            begun = {"n": 0}
            lock = threading.Lock()

            def counting(row, trigger_source="tick"):
                with lock:
                    begun["n"] += 1
                release.wait(10)
                return {"id": row["id"], "ok": True}

            sched._execute = counting
            rows = [{"id": f"j{i}", "name": f"j{i}"} for i in range(50)]
            out = []
            t = threading.Thread(
                target=lambda: out.extend(sched._dispatch_pool(rows, "tick")))
            t.start()
            time.sleep(0.5)
            # window = 2 * max_concurrent submitted, rest not yet futures
            self.assertLessEqual(begun["n"], 2)
            self.assertLessEqual(sched._dispatch_submitted_peak, 4)
            release.set()
            t.join(10)
            self.assertEqual([o["id"] for o in out],
                             [f"j{i}" for i in range(50)])

    def test_concurrent_pools_do_not_multiply_threads(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            sched, _db = self._file_sched(tmp)
            release = threading.Event()
            sched._execute = lambda row, trigger_source="tick": (
                release.wait(10), {"id": row["id"], "ok": True})[1]
            threads = []
            for c in range(4):
                rows = [{"id": f"c{c}j{i}", "name": "x"} for i in range(4)]
                t = threading.Thread(
                    target=lambda r=rows: sched._dispatch_pool(r, "tick"))
                t.start()
                threads.append(t)
            time.sleep(0.5)
            pool_threads = [t for t in threading.enumerate()
                            if t.name.startswith("sched-job")]
            self.assertLessEqual(len(pool_threads), 2)
            release.set()
            for t in threads:
                t.join(10)


class DuePaginationTests(unittest.TestCase):
    def test_agent_tick_paginates_but_runs_everything(self):
        sched, db = _agent(max_concurrent=2, due_batch_size=5)
        for i in range(23):
            job = sched.add(f"due-{i}", "every 1h", "message",
                            {"text": "hi"})
            db.execute("UPDATE schedule_jobs SET next_run=? WHERE id=?",
                       (time.time() - 1, job["id"]))
        seen_max = {"n": 0}
        orig_query = db.query

        def counting_query(sql, params=()):
            rows = orig_query(sql, params)
            if "FROM schedule_jobs" in sql and "next_run <=" in sql:
                seen_max["n"] = max(seen_max["n"], len(rows))
            return rows

        db.query = counting_query
        outcomes = sched.tick()
        self.assertEqual(len(outcomes), 23)
        self.assertLessEqual(seen_max["n"], 5)

    def test_agent_catchup_paginates_but_runs_everything(self):
        sched, db = _agent(max_concurrent=2, due_batch_size=4)
        for i in range(11):
            job = sched.add(f"missed-{i}", "every 1h", "message",
                            {"text": "hi"})
            db.execute("UPDATE schedule_jobs SET next_run=? WHERE id=?",
                       (time.time() - 60, job["id"]))
        outcomes = sched.catch_up_on_startup()
        self.assertEqual(len(outcomes), 11)

    def test_user_tick_does_not_load_future_onetime(self):
        sched, db = _user(due_batch_size=5)
        ran = []
        sched.register_action("noop", lambda **kw: ran.append(1))
        now = time.time()
        for i in range(50):
            asyncio.run(sched.schedule_once(
                f"future-{i}", now + 86400 + i, "noop", {}))
        for i in range(23):
            asyncio.run(sched.schedule_once(
                f"due-{i}", now - 1, "noop", {}))
        seen_max = {"n": 0}
        orig_query = db.query

        def counting_query(sql, params=()):
            rows = orig_query(sql, params)
            if "scheduled_tasks" in sql and "one_time" in sql:
                seen_max["n"] = max(seen_max["n"], len(rows))
            return rows

        db.query = counting_query
        sched._tick()
        self.assertEqual(len(ran), 23)
        self.assertLessEqual(seen_max["n"], 5)


class RegistryPruneTests(unittest.TestCase):
    def test_abandoned_registry_keys_pruned(self):
        sched, _db = _agent(max_concurrent=2)
        for i in range(50):
            sched._abandoned[f"job-{i}"] = []
        self.assertEqual(sched.total_abandoned_count(), 0)
        self.assertEqual(len(sched._abandoned), 0)

    def test_remove_cleans_registries(self):
        sched, _db = _agent(max_concurrent=2)
        job = sched.add("gone", "every 1h", "message", {"text": "x"})
        sched._queued_firings.add(job["id"])
        sched._deferrals[job["id"]] = 2
        sched._dep_alerted.add((job["id"], "dep-1"))
        sched._abandoned[job["id"]] = []
        self.assertTrue(sched.remove(job["id"]))
        self.assertNotIn(job["id"], sched._queued_firings)
        self.assertNotIn(job["id"], sched._deferrals)
        self.assertNotIn((job["id"], "dep-1"), sched._dep_alerted)
        self.assertNotIn(job["id"], sched._abandoned)

    def test_user_listeners_dedupe_and_delete_cleans(self):
        sched, db = _user()
        cb = lambda payload: None  # noqa: E731
        for _ in range(20):
            sched.add_listener("fired", cb)
        self.assertEqual(len(sched._listeners["fired"]), 1)
        asyncio.run(sched.schedule_once(
            "t1", time.time() + 3600, "noop", {}))
        sched._deferrals["t1"] = 3
        sched._overlap_recorded.add(("t1", time.time()))
        asyncio.run(sched.delete_task("t1"))
        self.assertNotIn("t1", sched._deferrals)
        self.assertFalse(any(k[0] == "t1"
                             for k in sched._overlap_recorded))

    def test_user_deferral_cleared_when_task_fires(self):
        sched, db = _user()
        ran = []
        sched.register_action("noop", lambda **kw: ran.append(1))
        asyncio.run(sched.schedule_once(
            "t2", time.time() - 1, "noop", {}))
        sched._deferrals["t2"] = 5
        sched._tick()
        self.assertEqual(len(ran), 1)
        self.assertNotIn("t2", sched._deferrals)


class StartFailureTests(unittest.TestCase):
    def test_agent_start_thread_starvation_recovers(self):
        sched, _db = _agent(max_concurrent=2)
        real_start = threading.Thread.start

        def _raise(self, *a, **kw):
            raise RuntimeError("can't start new thread")

        threading.Thread.start = _raise
        try:
            self.assertFalse(sched.start(catch_up=False))
        finally:
            threading.Thread.start = real_start
        self.assertFalse(sched.running())
        self.assertTrue(sched.start(catch_up=False))
        sched.stop(timeout=2)

    def test_user_start_thread_starvation_recovers(self):
        sched, _db = _user()
        real_start = threading.Thread.start

        def _raise(self, *a, **kw):
            raise RuntimeError("can't start new thread")

        threading.Thread.start = _raise
        try:
            sched.start(catch_up=False)  # must not raise into boot
        finally:
            threading.Thread.start = real_start
        self.assertFalse(sched._running)
        sched.start(catch_up=False)
        self.assertTrue(sched._running)
        sched.stop(timeout=2)


if __name__ == "__main__":
    unittest.main()
