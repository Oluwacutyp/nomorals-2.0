"""Canonical scheduler abandonment doctrine (wave 16 rewrite).

Owner doctrine: a job the scheduler gives up on is ABANDONED, never
FAILED — abandonment does not burn the failure streak toward
dead-letter.  This file pinned that doctrine on the legacy user
scheduler; it now pins it on the canonical engine, whose bound is
``run_timeout_s`` (explicit wall cap) over an observed-progress
silence window (deep pins: tests/test_scheduler_abandoned.py).
"""
from __future__ import annotations

import time
from types import SimpleNamespace

from nomorals.agents.scheduler import Scheduler
from nomorals.storage.db import Database


def _sched(tool_fn):
    db = Database(":memory:")
    db.migrate()

    class _Tools:
        def call(self, tool, capabilities=None, **args):
            return tool_fn(tool)

    ctx = SimpleNamespace(db=db, tools=_Tools(),
                          settings=SimpleNamespace(), extras={})
    sched = Scheduler(ctx)
    sched.notifier = SimpleNamespace(
        publish=lambda *a, **k: {"delivered": True})
    return sched, db


def _ok(_tool):
    return SimpleNamespace(ok=True, value={"ok": True}, error=None)


def _slow(_tool):
    time.sleep(3)
    return SimpleNamespace(ok=True, value={"ok": True}, error=None)


def _due(sched, db, job):
    with db.transaction():
        db.execute("UPDATE schedule_jobs SET next_run = ? WHERE id = ?",
                   (time.time() - 1, job["id"]))


def test_no_explicit_bound_means_no_wall_cap():
    sched, db = _sched(_ok)
    job = sched.add("plain", "every 1h", "tool", {"tool": "echo"})
    row = db.query_one(
        "SELECT run_timeout_s FROM schedule_jobs WHERE id = ?",
        (job["id"],))
    assert float(row["run_timeout_s"] or 0) == 0.0


def test_cron_explicit_bound_abandons_never_fails():
    sched, db = _sched(_slow)
    job = sched.add("slow cron", "cron * * * * *", "tool",
                    {"tool": "slow"}, run_timeout_s=0.2, max_retries=0)
    _due(sched, db, job)
    sched.tick()
    runs = sched.recent_runs(job["id"])
    assert runs[0]["status"] == "abandoned"
    assert runs[0]["ok"] is False
    row = db.query_one("SELECT * FROM schedule_jobs WHERE id = ?",
                       (job["id"],))
    assert row["enabled"]  # not dead-lettered / disabled
    assert int(row["retry_count"] or 0) == 0  # streak untouched
    assert row["next_run"] > time.time()  # advanced on its own clock


def test_job_without_bound_runs_to_completion():
    sched, db = _sched(_ok)
    job = sched.add("work", "cron * * * * *", "tool", {"tool": "echo"})
    _due(sched, db, job)
    sched.tick()
    assert [r["status"] for r in sched.recent_runs(job["id"])] == ["ran"]


def test_onetime_explicit_bound_abandons_and_refires():
    sched, db = _sched(_slow)
    when = time.strftime("%Y-%m-%d %H:%M:%S",
                         time.localtime(time.time() + 3600))
    job = sched.add("slow once", f"at {when}", "tool",
                    {"tool": "slow"}, run_timeout_s=0.2, max_retries=0)
    _due(sched, db, job)
    sched.tick()
    assert sched.recent_runs(job["id"])[0]["status"] == "abandoned"
    row = db.query_one("SELECT * FROM schedule_jobs WHERE id = ?",
                       (job["id"],))
    assert row["enabled"]
    assert int(row["retry_count"] or 0) == 0
    assert row["next_run"] > time.time()  # refire owed, no hot loop


def test_run_now_bound_records_abandoned():
    sched, db = _sched(_slow)
    job = sched.add("slow now", "every 1h", "tool", {"tool": "slow"},
                    run_timeout_s=0.2)
    out = sched.run_now(job["id"])
    assert out["ok"] is False
    assert sched.recent_runs(job["id"])[0]["status"] == "abandoned"


def test_real_failure_still_fails():
    def boom(_tool):
        raise ValueError("nope")

    sched, db = _sched(boom)
    job = sched.add("boom", "cron * * * * *", "tool", {"tool": "boom"},
                    max_retries=0)
    _due(sched, db, job)
    sched.tick()
    assert sched.recent_runs(job["id"])[0]["status"] == "failed"
