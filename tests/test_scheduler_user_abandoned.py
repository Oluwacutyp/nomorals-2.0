"""User-scheduler abandonment doctrine.

Owner doctrine: no job is abandoned merely for running past a fixed
timeout — jobs run and finish; a job the scheduler gives up on is
ABANDONED, never FAILED.  The agent scheduler already implements
this (silence window + progress); the user scheduler carried a
default 300s wall-clock cap whose expiry recorded a failure and
burned retries toward dead-letter.  These tests pin the finish:
no default cap, explicit bound expiry = abandoned (failure streak
untouched, never dead, schedule advances / refire owed).
"""
from __future__ import annotations

import asyncio
import json
import time

from nomorals.scheduler.scheduler import JobAbandonedError, Scheduler
from nomorals.storage.db import Database


def _sched():
    db = Database(":memory:")
    db.migrate()
    return Scheduler(db), db


async def _slow(**_kw):
    await asyncio.sleep(5)


def _runs(db, task_id):
    return [dict(r) for r in db.query(
        "SELECT * FROM task_runs WHERE task_id = ? ORDER BY started_at",
        (task_id,))]


def _task(db, task_id):
    return dict(db.query_one(
        "SELECT * FROM scheduled_tasks WHERE task_id = ?", (task_id,)))


def test_no_default_timeout_cap():
    # Absent / zero / garbage timeout_s all mean: run and finish.
    assert Scheduler._job_timeout_s({}) == 0.0
    assert Scheduler._job_timeout_s({"timeout_s": 0}) == 0.0
    assert Scheduler._job_timeout_s({"timeout_s": None}) == 0.0
    assert Scheduler._job_timeout_s({"timeout_s": "junk"}) == 0.0
    assert Scheduler._job_timeout_s({"timeout_s": 12}) == 12.0


def test_cron_explicit_bound_abandons_never_fails():
    sched, db = _sched()
    sched.register_action("slow", _slow)
    asyncio.run(sched.schedule_cron(
        "c1", "* * * * *", "slow", {}, timeout_s=0.05,
        max_attempts=1, pause_on_failure=True))
    db.execute("UPDATE cron_jobs SET next_run = ?", (time.time() - 1,))
    sched._tick()
    runs = _runs(db, "c1")
    assert [r["status"] for r in runs] == ["abandoned"]
    assert runs[0]["ok"] == 0
    task = _task(db, "c1")
    assert task["status"] == "pending"  # not dead, not paused
    meta = json.loads(task["metadata"] or "{}")
    assert not meta.get("fail_count")
    cron = dict(db.query_one(
        "SELECT * FROM cron_jobs WHERE task_id = 'c1'"))
    assert cron["run_count"] == 1
    assert cron["next_run"] > time.time()  # advanced on its own clock


def test_cron_without_bound_runs_to_completion():
    sched, db = _sched()
    done = []

    async def work(**_kw):
        await asyncio.sleep(0.05)
        done.append(True)

    sched.register_action("work", work)
    asyncio.run(sched.schedule_cron("c2", "* * * * *", "work", {}))
    # Legacy row shape: no timeout_s key at all (the old 300s default
    # applied to exactly these rows).
    meta = json.loads(_task(db, "c2")["metadata"])
    meta.pop("timeout_s", None)
    db.execute("UPDATE scheduled_tasks SET metadata = ? WHERE task_id = 'c2'",
               (json.dumps(meta),))
    db.execute("UPDATE cron_jobs SET next_run = ?", (time.time() - 1,))
    sched._tick()
    assert done == [True]
    assert [r["status"] for r in _runs(db, "c2")] == ["ran"]


def test_reminder_explicit_bound_abandons_and_refires():
    sched, db = _sched()
    sched.register_action("slow", _slow)
    rem = asyncio.run(sched.create_reminder(
        "call", time.time() - 1, "u1", action="slow", timeout_s=0.05,
        max_attempts=1, retry_base_s=5))
    sched._tick()
    assert [r["status"] for r in _runs(db, rem.task_id)] == ["abandoned"]
    task = _task(db, rem.task_id)
    assert task["status"] == "pending"  # not completed, not dead
    assert not json.loads(task["metadata"] or "{}").get("fail_count")
    row = dict(db.query_one(
        "SELECT * FROM reminders WHERE task_id = ?", (rem.task_id,)))
    assert row["due_at"] > time.time()  # refire owed, no hot loop


def test_onetime_explicit_bound_abandons_and_refires():
    sched, db = _sched()
    sched.register_action("slow", _slow)
    asyncio.run(sched.schedule_once(
        "t1", time.time() - 1, "slow", {}, timeout_s=0.05,
        max_attempts=1, retry_base_s=5))
    sched._tick()
    assert [r["status"] for r in _runs(db, "t1")] == ["abandoned"]
    task = _task(db, "t1")
    assert task["status"] == "pending"
    meta = json.loads(task["metadata"] or "{}")
    assert not meta.get("fail_count")
    assert meta["run_at"] > time.time()


def test_run_now_bound_records_abandoned():
    sched, db = _sched()
    sched.register_action("slow", _slow)
    asyncio.run(sched.schedule_once(
        "t2", time.time() + 3600, "slow", {}, timeout_s=0.05))
    assert asyncio.run(sched.run_now("t2")) is False
    assert [r["status"] for r in _runs(db, "t2")] == ["abandoned"]


def test_real_failure_still_fails():
    sched, db = _sched()

    async def boom(**_kw):
        raise ValueError("nope")

    sched.register_action("boom", boom)
    asyncio.run(sched.schedule_cron(
        "c3", "* * * * *", "boom", {}, max_attempts=1))
    db.execute("UPDATE cron_jobs SET next_run = ?", (time.time() - 1,))
    sched._tick()
    assert [r["status"] for r in _runs(db, "c3")] == ["failed"]
    assert _task(db, "c3")["status"] == "dead"


def test_abandoned_error_is_distinct():
    assert issubclass(JobAbandonedError, RuntimeError)
