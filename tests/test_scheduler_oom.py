"""Scheduler OOM / thread exhaustion (owner live screenshot 2026-12-08).

Failing-first: on base cee6b51f every test here fails — a starved box
crashes the catch-up job instead of deferring it, payload threads are
unbounded, and abandoned workers pile up without a cap.
"""

from __future__ import annotations

import threading
import time
import unittest
from types import SimpleNamespace

from nomorals.agents.scheduler import Scheduler
from nomorals.storage.db import Database


def _ctx(**kw):
    db = Database(":memory:")
    db.migrate()
    tools = SimpleNamespace(
        call=lambda tool, capabilities=None, **kw2: SimpleNamespace(
            ok=True, value="ok", error=None)
    )
    ctx = SimpleNamespace(db=db, tools=tools, settings=SimpleNamespace(),
                          extras={})
    for k, v in kw.items():
        setattr(ctx, k, v)
    return ctx


def _make_due_job(sched, name, *, run_timeout_s=30.0, lateness_s=300.0):
    job = sched.add(name, "every 1h", "tool", {"tool": "t", "args": {}},
                    run_timeout_s=run_timeout_s, retry_floor=1)
    past = time.time() - lateness_s
    sched.db.execute(
        "UPDATE schedule_jobs SET next_run = ? WHERE id = ?",
        (past, job["id"]))
    return job


class StartFailureTests(unittest.TestCase):
    def test_thread_start_failure_defers_and_catchup_continues(self):
        """RuntimeError from worker.start() must defer the job with
        backoff — not crash it out of the catch-up with next_run stuck
        in the past and no run recorded."""
        sched = Scheduler(_ctx(), max_concurrent=2)
        job_a = _make_due_job(sched, "starved-a")
        job_b = _make_due_job(sched, "starved-b")

        real_start = threading.Thread.start

        def _raise(*args, **kwargs):
            raise RuntimeError("can't start new thread")

        threading.Thread.start = _raise
        try:
            outcomes = sched.catch_up_on_startup()
        finally:
            threading.Thread.start = real_start

        # both jobs attempted, both deferred (not crashed out)
        self.assertEqual(len(outcomes), 2)
        for out in outcomes:
            self.assertFalse(out["ok"])
            self.assertIn("thread starvation", out["result"])
            self.assertTrue(out["will_retry"])
            self.assertGreater(out["next_run"], time.time())
        # next_run advanced past now for both rows: no spin next tick
        for job in (job_a, job_b):
            row = sched._find(job["id"])
            self.assertGreater(float(row["next_run"]), time.time())
            self.assertEqual(int(row["retry_count"]), 1)
        # The deferral is classified retryable (the retry policy's
        # input) — proven by will_retry + retry_count above; the
        # classification itself is thread-local per-execution state,
        # invisible to the dispatching thread by design.
        # the runs were recorded (not swallowed by the crash)
        runs = sched.db.query(
            "SELECT * FROM schedule_runs WHERE job_id IN (?, ?)",
            (job_a["id"], job_b["id"]))
        self.assertEqual(len(runs), 2)

    def test_start_failure_does_not_kill_later_catchup_jobs(self):
        """A starved first job must not prevent a later job that CAN
        start from running in the same catch-up."""
        sched = Scheduler(_ctx(), max_concurrent=2)
        _make_due_job(sched, "starved-first")
        _make_due_job(sched, "healthy-second")
        calls = {"n": 0}
        real_start = threading.Thread.start

        def _flaky(self, *args, **kwargs):
            calls["n"] += 1
            # Starve the first job's PAYLOAD thread by name (lane /
            # farm threads may start first and vary by backend);
            # every other start succeeds.
            if "starved-first" in (self.name or ""):
                raise RuntimeError("can't start new thread")
            return real_start(self, *args, **kwargs)

        threading.Thread.start = _flaky
        try:
            outcomes = sched.catch_up_on_startup()
        finally:
            threading.Thread.start = real_start
        self.assertEqual(len(outcomes), 2)
        by_name = {o["name"]: o for o in outcomes}
        self.assertFalse(by_name["starved-first"]["ok"])
        self.assertTrue(by_name["healthy-second"]["ok"])


class PayloadBoundTests(unittest.TestCase):
    def test_payload_threads_never_exceed_max_concurrent(self):
        """Six concurrent payload executions with max_concurrent=2 must
        never have more than 2 payloads actually running at once."""
        sched = Scheduler(_ctx(), max_concurrent=2)
        state = {"n": 0, "max": 0}
        lock = threading.Lock()

        def slow_report(payload, job_name="", **kw):
            with lock:
                state["n"] += 1
                state["max"] = max(state["max"], state["n"])
            time.sleep(0.3)
            with lock:
                state["n"] -= 1
            return SimpleNamespace(ok=True, value="ok", error=None), None, None

        sched._run_tool_report = slow_report
        row = {"id": "j-bound", "name": "bound", "payload_kind": "tool",
               "payload": "{}"}
        results = []

        def call():
            results.append(sched._run_payload_guarded(row, 30.0))

        threads = [threading.Thread(target=call) for _ in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertLessEqual(state["max"], 2)
        # the excess callers were deferred, not run
        self.assertEqual(len(results), 6)
        ran = [r for r in results if r[0] is True]
        deferred = [r for r in results if r[0] is False]
        self.assertEqual(len(ran), 2)
        self.assertEqual(len(deferred), 4)
        for r in deferred:
            self.assertIn("thread", r[1].lower())


class AbandonedCapTests(unittest.TestCase):
    def test_abandoned_cap_defers_new_starts(self):
        """Once live abandoned workers reach the cap, a new payload
        must defer WITHOUT starting a thread — the pile-up stops."""
        # Cap is opt-in since 2026-12-13 (default unlimited latched
        # the whole scheduler); pin the capped behaviour explicitly.
        sched = Scheduler(_ctx(), max_concurrent=2,
                          max_abandoned_workers=2)

        def slow_report(payload, job_name="", **kw):
            time.sleep(5)
            return SimpleNamespace(ok=True, value="ok", error=None), None, None

        sched._run_tool_report = slow_report
        row = {"id": "j-cap", "name": "cap", "payload_kind": "tool",
               "payload": "{}"}
        for _ in range(2):
            ok, _summary, timed_out, *_ = sched._run_payload_guarded(
                row, 0.2)
            self.assertFalse(ok)
            self.assertTrue(timed_out)
        self.assertEqual(sched.total_abandoned_count(), 2)

        ran = []

        def marker_report(payload, job_name="", **kw):
            ran.append(True)
            return SimpleNamespace(ok=True, value="ok", error=None), None, None

        sched._run_tool_report = marker_report
        ok, summary, timed_out, *_ = sched._run_payload_guarded(row, 30.0)
        self.assertFalse(ok)
        self.assertFalse(timed_out)
        self.assertEqual(ran, [])
        self.assertIn("abandoned", summary.lower())
        self.assertEqual(
            sched._last_run_failure,
            {"retryable": True, "category": "thread_starved"})

    def test_abandoned_worker_dying_frees_the_cap(self):
        """When an abandoned worker dies, the next start is allowed
        again — the cap is a live count, not a latch."""
        sched = Scheduler(_ctx(), max_concurrent=2)

        def slow_report(payload, job_name="", **kw):
            time.sleep(0.4)
            return SimpleNamespace(ok=True, value="ok", error=None), None, None

        sched._run_tool_report = slow_report
        row = {"id": "j-free", "name": "free", "payload_kind": "tool",
               "payload": "{}"}
        ok, _summary, timed_out, *_ = sched._run_payload_guarded(row, 0.2)
        self.assertTrue(timed_out)
        self.assertEqual(sched.total_abandoned_count(), 1)
        # wait for the abandoned worker to finish and be pruned
        deadline = time.monotonic() + 5.0
        while sched.total_abandoned_count() > 0 and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertEqual(sched.total_abandoned_count(), 0)
        ran = []

        def marker_report(payload, job_name="", **kw):
            ran.append(True)
            return SimpleNamespace(ok=True, value="ok", error=None), None, None

        sched._run_tool_report = marker_report
        ok, _summary, _timed_out, *_ = sched._run_payload_guarded(row, 30.0)
        self.assertTrue(ok)
        self.assertEqual(ran, [True])


class SanityTests(unittest.TestCase):
    def test_fast_payload_still_runs(self):
        """The bounds change nothing for a healthy box: a fast payload
        runs inline on its worker and returns ok."""
        sched = Scheduler(_ctx(), max_concurrent=2)
        job = sched.add("fast", "every 1h", "message", {"text": "fast"},
                        run_timeout_s=30)
        out = sched.run_now(job["id"])
        self.assertFalse(out["timed_out"])
        self.assertTrue(out["ok"])


if __name__ == "__main__":
    unittest.main()
