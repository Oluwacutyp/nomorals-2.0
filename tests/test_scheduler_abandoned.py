"""Scheduler abandoned workers (owner live screenshot 2026-12-09).

The box deferred every tick: "abandoned worker cap reached (2 live
abandoned workers, cap 2)".  The regression trace (see WORKLOG §1-§3)
proved the Nov 12 DB poison is gone — the single-writer actor made the
unbounded transaction() acquire unreachable — and the stuck mechanism is
elsewhere: no cooperative stop, unbounded loops, and a fixed wall-clock
that abandons slow legitimate work.  These pins hold the redesign:

* the database agent as ordered — direct writes into its space, its
  own sub-agents arranging them, no queue, no single writer thread;
* observed progress, not self-report — the deadline is a silence
  window that extends only while the OBSERVED position advances;
* honest status — abandoned is not failed;
* self-heal + error intelligence live on the abandonment path;
* the watchdog's stuck-call naming durable in the run row;
* an abandoned loop unwinds with a partial result instead of lingering.

Failing-first: on base f36d5355 every test here fails — there is no
progress ledger, no detached path, no "abandoned" status, and the
Database still has a single-writer actor with a FIFO queue.
"""

from __future__ import annotations

import threading
import time
import unittest
from types import SimpleNamespace

from nomorals.agents.scheduler import (
    Scheduler,
    current_progress_reporter,
    note_progress,
    note_worker_heartbeat,
)
from nomorals.core.progress import counted, current_worker_abandoned, observe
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


def _tool_row(name: str = "job1", *, run_timeout_s: float = 0.0,
              progress_unit: str = "", progress_total: float = 0.0,
              detached: bool = False) -> dict:
    return {"id": f"job-{name}", "name": name, "payload_kind": "tool",
            "payload": "{}", "run_timeout_s": run_timeout_s,
            "progress_unit": progress_unit, "progress_total": progress_total,
            "detached": detached, "max_retries": 0, "retry_count": 0,
            "last_result": ""}


def _sched(**kw) -> Scheduler:
    return Scheduler(_ctx(), max_concurrent=2, **kw)


def _stuck_in_sleep(seconds: float) -> None:
    """A recognisable stuck frame for the watchdog pin."""
    time.sleep(seconds)


class DatabaseAgentShapeTests(unittest.TestCase):
    def test_write_reaches_agents_not_actor_queue(self) -> None:
        """Routing pin (owner correction 1): no queue, no actor.

        A write from a job reaches the agent — its space plus its own
        sub-agents — and the Database exposes no writer actor and no
        FIFO queue underneath.
        """
        db = Database(":memory:")
        self.addCleanup(db.close)
        self.assertFalse(hasattr(db, "_writer_actor"),
                         "the single-writer actor must be gone")
        self.assertFalse(hasattr(db, "_writer_conn"),
                         "the actor's single connection must be gone")
        db.execute("CREATE TABLE t (a INTEGER)")
        db.execute("INSERT INTO t VALUES (7)")
        agents = db._write_agents
        self.assertIsNotNone(agents, "a routed write starts the agents")
        self.assertTrue(agents.is_alive())
        # The intake is a space (registry), not a queue: pending writes
        # sit in a dict keyed by job, claimed by availability.
        from nomorals.storage.db import _WriteSpace
        self.assertIsInstance(agents._space, _WriteSpace)
        self.assertIsInstance(agents._space._pending, dict)
        self.assertEqual(db.query("SELECT a FROM t"), [{"a": 7}])
        # A write from a worker thread lands through the same agents.
        seen: list[list[dict]] = []

        def worker() -> None:
            db.execute("INSERT INTO t VALUES (8)")
            seen.append(db.query("SELECT a FROM t ORDER BY a"))

        t = threading.Thread(target=worker, daemon=True)
        t.start()
        t.join(timeout=10)
        self.assertFalse(t.is_alive())
        self.assertEqual(seen, [[{"a": 7}, {"a": 8}]])
        self.assertTrue(hasattr(db, "restart_write_agents"))
        self.assertFalse(hasattr(db, "restart_writer_actor"),
                         "the actor restart must be gone too")


class ObservedProgressTests(unittest.TestCase):
    def test_advancing_observed_position_is_not_abandoned(self) -> None:
        """Pin (a): observed position advancing past the old 300s wall
        is slow, not stuck — the job runs to completion."""
        sched = _sched()
        done: list[str] = []

        def _work(payload, job_name="", routine=False, job_context=None):
            for i in range(1, 13):
                observe("items", i)
                time.sleep(0.25)
            done.append("done")
            return "processed 12 items", None, None

        sched._run_tool_report = _work
        row = _tool_row("progressing", progress_unit="items",
                        progress_total=12)
        ok, summary, timed_out, _d, _doc, _sil = sched._run_payload_guarded(
            row, timeout_s=1.0)
        self.assertTrue(ok, f"advancing job must not be abandoned: {summary}")
        self.assertFalse(timed_out)
        self.assertEqual(done, ["done"])
        self.assertIn("12 items", summary)

    def test_frozen_observed_position_is_abandoned(self) -> None:
        """Pin (b): observed position frozen past the window is stuck."""
        sched = _sched()
        sched._run_tool_report = lambda p, job_name="", routine=False, job_context=None: (
            _stuck_in_sleep(5.0), ("late", None, None))[1]
        row = _tool_row("frozen", progress_unit="items", progress_total=12)
        t0 = time.perf_counter()
        ok, summary, timed_out, _d, _doc, _sil = sched._run_payload_guarded(
            row, timeout_s=1.0)
        waited = time.perf_counter() - t0
        self.assertFalse(ok)
        self.assertTrue(timed_out)
        self.assertLess(waited, 4.0, "abandonment must land at the window")
        self.assertTrue(summary.startswith("job abandoned:"),
                        f"honest status, got: {summary[:80]}")
        self.assertIn("observed progress: none (silent)", summary)

    def test_heartbeat_with_frozen_observed_position_is_abandoned(self) -> None:
        """Pin (c): a heartbeat / self-report with a frozen observed
        position is NOT progress — the job is abandoned like (b)."""
        sched = _sched()
        beats: list[str] = []

        def _work(payload, job_name="", routine=False, job_context=None):
            for _ in range(12):
                note_worker_heartbeat()
                note_progress("still working")
                reporter = current_progress_reporter()
                if reporter is not None:
                    reporter.report("still working")
                beats.append("beat")
                time.sleep(0.25)
            return "late", None, None

        sched._run_tool_report = _work
        row = _tool_row("heartbeating", progress_unit="items",
                        progress_total=12)
        ok, summary, timed_out, _d, _doc, _sil = sched._run_payload_guarded(
            row, timeout_s=1.0)
        self.assertFalse(ok)
        self.assertTrue(timed_out, "heartbeat must not extend the deadline")
        self.assertTrue(summary.startswith("job abandoned:"))
        self.assertGreaterEqual(len(beats), 4,
                                "the job really did heartbeat past the wall")
        self.assertIn("self-reported: 'still working' (not progress)", summary)

    def test_job_observed_through_organ_without_any_reporter_call(self) -> None:
        """Pin (e): a job that never calls any progress reporter still
        gets its progress observed through the organ it works through
        (the counted iterator) — reporting is not the job's job."""
        sched = _sched()
        seen: list[int] = []

        def _work(payload, job_name="", routine=False, job_context=None):
            for i in counted(range(12), "items", total=12):
                seen.append(i)
                time.sleep(0.25)
            return "counted 12 items", None, None

        sched._run_tool_report = _work
        row = _tool_row("counted", progress_unit="items", progress_total=12)
        ok, summary, timed_out, _d, _doc, _sil = sched._run_payload_guarded(
            row, timeout_s=1.0)
        self.assertTrue(ok, f"organ-observed job must finish: {summary}")
        self.assertFalse(timed_out)
        self.assertEqual(seen, list(range(12)))


class DetachedTests(unittest.TestCase):
    def test_silent_long_job_runs_detached_and_finishes(self) -> None:
        """Pin (d): a silent long job runs detached — off the tick
        loop, never abandoned for being slow — and finishes."""
        sched = _sched()
        finished: list[str] = []

        def _work(payload, job_name="", routine=False, job_context=None):
            # A raw blocking library call: no organ, no reporter, no
            # checkpoints — silent by shape, not by neglect.
            time.sleep(2.0)
            finished.append("done")
            return "detached work done", None, None

        sched._run_tool_report = _work
        job = sched.add("silent-long", "every 1h", "tool",
                        {"tool": "t", "args": {}}, run_timeout_s=1.0,
                        detached=True)
        row = sched._find(job["id"])
        self.assertTrue(row.get("detached"))
        t0 = time.perf_counter()
        out = sched._execute(row)
        dispatch_s = time.perf_counter() - t0
        self.assertTrue(out["ok"])
        self.assertTrue(out["detached"])
        self.assertLess(dispatch_s, 1.0,
                        "dispatch must return at once, not join the work")
        self.assertIn("detached", out["result"])
        # The dispatch records status detached; the completion records
        # the real outcome (status ran) when the job finishes.
        for _ in range(50):
            runs = sched.db.query(
                "SELECT status, result FROM schedule_runs "
                "WHERE job_id = ? ORDER BY started_at, rowid",
                (job["id"],))
            if any(r["status"] == "ran" for r in runs):
                break
            time.sleep(0.1)
        self.assertEqual(finished, ["done"])
        runs = sched.db.query(
            "SELECT status, result FROM schedule_runs WHERE job_id = ? "
            "ORDER BY started_at, rowid", (job["id"],))
        self.assertEqual([r["status"] for r in runs],
                         ["detached", "ran"])
        self.assertIn("detached work done", runs[-1]["result"])


class HonestStatusTests(unittest.TestCase):
    def test_abandoned_job_records_status_abandoned_never_failed(self) -> None:
        """Pin (item 5): the job didn't fail — the system abandoned
        it.  The durable record says ABANDONED, never FAILED."""
        sched = _sched()
        sched._run_tool_report = lambda p, job_name="", routine=False, job_context=None: (
            _stuck_in_sleep(5.0), ("late", None, None))[1]
        job = sched.add("abandoned-job", "every 1h", "tool",
                        {"tool": "t", "args": {}}, run_timeout_s=1.0)
        out = sched._execute(sched._find(job["id"]))
        self.assertFalse(out["ok"])
        self.assertTrue(out["timed_out"])
        runs = sched.db.query(
            "SELECT status, ok, result FROM schedule_runs WHERE job_id = ?",
            (job["id"],))
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["status"], "abandoned")
        self.assertEqual(runs[0]["ok"], 0)
        self.assertTrue(runs[0]["result"].startswith("job abandoned:"))
        self.assertNotIn("job failed:", runs[0]["result"])
        row = sched._find(job["id"])
        self.assertTrue(str(row["last_result"]).startswith("job abandoned:"))

    def test_payload_that_raises_records_failed(self) -> None:
        """FAILED means the job's own logic failed."""
        sched = _sched()

        def _boom(payload, job_name="", routine=False, job_context=None):
            raise ValueError("the job's own bug")

        sched._run_tool_report = _boom
        job = sched.add("raising-job", "every 1h", "tool",
                        {"tool": "t", "args": {}}, run_timeout_s=30.0)
        out = sched._execute(sched._find(job["id"]))
        self.assertFalse(out["ok"])
        self.assertFalse(out["timed_out"])
        runs = sched.db.query(
            "SELECT status, result FROM schedule_runs WHERE job_id = ?",
            (job["id"],))
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["status"], "failed")
        self.assertIn("job failed: the job's own bug", runs[0]["result"])


class DiagnoseAndHealTests(unittest.TestCase):
    def test_abandonment_is_diagnosed_and_recovery_attempted(self) -> None:
        """Pin (item 6): on abandonment the stuck call is diagnosed
        by error intelligence and self-heal attempts recovery of the
        wedged subsystem — live, recorded, not decoration."""
        sched = _sched()
        sched._run_tool_report = lambda p, job_name="", routine=False, job_context=None: (
            _stuck_in_sleep(5.0), ("late", None, None))[1]
        job = sched.add("wedged-job", "every 1h", "tool",
                        {"tool": "t", "args": {}}, run_timeout_s=1.0)
        sched._execute(sched._find(job["id"]))
        runs = sched.db.query(
            "SELECT result FROM schedule_runs WHERE job_id = ?",
            (job["id"],))
        self.assertEqual(len(runs), 1)
        result = runs[0]["result"]
        self.assertIn("diagnosed:", result,
                      "error intelligence must fingerprint the stuck call")
        self.assertIn("recovery:", result,
                      "self-heal must attempt recovery of the subsystem")
        # Learning is shared with the retry classifier's intel: the
        # stuck call is recorded there, not just in the run row.
        intel = getattr(sched, "_run_failure_intel", None)
        self.assertIsNotNone(intel)


class WatchdogDurabilityTests(unittest.TestCase):
    def test_timeout_run_row_carries_stuck_call_samples(self) -> None:
        """Pin (item 8): the watchdog names the stuck call, and the
        naming is durable — the run row carries the stuck-call
        samples, not just the 160-char ledger line."""
        sched = _sched()
        sched._run_tool_report = lambda p, job_name="", routine=False, job_context=None: (
            _stuck_in_sleep(5.0), ("late", None, None))[1]
        job = sched.add("stuck-job", "every 1h", "tool",
                        {"tool": "t", "args": {}}, run_timeout_s=1.0)
        sched._execute(sched._find(job["id"]))
        runs = sched.db.query(
            "SELECT result FROM schedule_runs WHERE job_id = ?",
            (job["id"],))
        self.assertEqual(len(runs), 1)
        result = runs[0]["result"]
        self.assertIn("_stuck_in_sleep", result,
                      "the run row must name the stuck call's frame")
        self.assertIn("where the time went:", result,
                      "the samples histogram must land in the run row")


class CooperativeStopTests(unittest.TestCase):
    def test_abandoned_loop_unwinds_with_partial_result(self) -> None:
        """Pin (item 7): an abandoned worker unwinds instead of
        lingering — a loop that checks the abandoned flag at natural
        checkpoints exits promptly with its partial result."""
        sched = _sched()
        processed: list[int] = []

        def _work(payload, job_name="", routine=False, job_context=None):
            for i in range(100):
                if current_worker_abandoned():
                    return f"partial: processed {len(processed)} items", None, None
                processed.append(i)
                time.sleep(0.2)
            return "processed 100 items", None, None

        sched._run_tool_report = _work
        row = _tool_row("looping", progress_unit="items", progress_total=100)
        ok, summary, timed_out, _d, _doc, _sil = sched._run_payload_guarded(
            row, timeout_s=1.0)
        self.assertFalse(ok)
        self.assertTrue(timed_out)
        # The worker was abandoned at ~1s; the loop must have unwound
        # promptly after that — not run out its 20s of work.
        entries = sched._abandoned.get(row["id"], [])
        self.assertEqual(len(entries), 1)
        worker = entries[0]["thread"]
        worker.join(timeout=5.0)
        self.assertFalse(worker.is_alive(),
                         "the abandoned worker must unwind, not linger")
        self.assertLess(len(processed), 100,
                        "the loop stopped early with a partial result")
        self.assertGreaterEqual(len(processed), 4,
                                "the loop did real work before abandonment")


if __name__ == "__main__":
    unittest.main()
