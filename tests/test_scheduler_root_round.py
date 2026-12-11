"""Root-round scheduler engine probes (agent + user + unified + recurrence)."""
from __future__ import annotations

import asyncio
import json
import threading
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from nomorals.agents.scheduler import Scheduler as AgentScheduler, parse_schedule_spec
from nomorals.scheduler.facade import SchedulerFacade
from nomorals.scheduler.recurrence import next_cron, parse_rrule
from nomorals.scheduler.scheduler import Scheduler as UserScheduler
from nomorals.scheduler.unified_scheduler import UnifiedJob, UnifiedScheduler
from nomorals.storage.db import Database


def _agent(tmp_path=None, handler=None, **kw):
    db = Database(str(tmp_path / "a.db") if tmp_path else ":memory:")
    db.migrate()
    calls = []
    def call(tool, capabilities=None, **args):
        calls.append((tool, args))
        if handler:
            return handler(tool, args)
        return SimpleNamespace(ok=True, value="ok", error=None)
    ctx = SimpleNamespace(db=db, tools=SimpleNamespace(call=call),
                          settings=SimpleNamespace())
    kw.setdefault("retry_delay_floor_s", 0)
    kw.setdefault("min_interval_s", 0)
    sched = AgentScheduler(ctx, **kw)
    published = []
    sched.notifier.publish = lambda *a, **k: published.append((a, k)) or {"delivered": True}
    return sched, db, calls, published


def _fail(tool, args):
    return SimpleNamespace(ok=False, value=None,
                           error=SimpleNamespace(message="boom"))


# ── agent engine ─────────────────────────────────────────────────────

def test_retry_exhaustion_pages_once_and_resets():
    sched, db, calls, published = _agent(handler=_fail)
    job = sched.add("r", "every 1h", "tool", {"tool": "t", "args": {}},
                    max_retries=1, retry_delay=0.01, backoff_jitter=0)
    out = sched.run_now(job["id"])
    assert out["will_retry"] and published == []
    db.execute("UPDATE schedule_jobs SET next_run=? WHERE id=?",
               (time.time() - 1, job["id"]))
    sched.tick()
    assert len(published) == 1
    assert sched._find(job["id"])["retry_count"] == 0


def test_max_retries_zero_respected_and_retry_floor_opt_in():
    sched, db, calls, published = _agent(handler=_fail)
    job = sched.add("a", "every 1h", "tool", {"tool": "t", "args": {}},
                    max_retries=0, retry_delay=0.01)
    assert sched.run_now(job["id"])["will_retry"] is False
    job2 = sched.add("b", "every 1h", "tool", {"tool": "t", "args": {}},
                     max_retries=0, retry_floor=1, retry_delay=0.01)
    # classified transient may or may not classify; floor only applies
    # to classified-retryable, so assert policy plumbing via helper
    assert sched._effective_max_retries(
        {"max_retries": 0, "retry_floor": 1},
        {"retryable": True, "kind": "transient"}) == 1
    assert sched._effective_max_retries(
        {"max_retries": 0, "retry_floor": 0},
        {"retryable": True, "kind": "transient"}) == 0


def test_alert_policies():
    for policy, expected in [("never", 0), ("first", 1), ("every", 1)]:
        sched, db, calls, published = _agent(handler=_fail)
        job = sched.add("r", "every 1h", "tool", {"tool": "t", "args": {}},
                        max_retries=1, retry_delay=0.01, alert_on=policy)
        sched.run_now(job["id"])
        assert len(published) == expected, policy


def test_dedupe_canonical_policy_update_and_fractional():
    sched, db, calls, published = _agent()
    j1 = sched.add("x", "every 10.5s", "tool",
                   {"tool": "t", "args": {"b": 1, "a": 2}}, max_retries=1)
    j2 = sched.add("x", "every 10.5s", "tool",
                   {"tool": "t", "args": {"a": 2, "b": 1}}, max_retries=5)
    assert j1["id"] == j2["id"] and j2["deduped"] and j2["updated"]
    row = sched._find(j1["id"])
    assert row["spec"] == "10.5" and row["max_retries"] == 5
    j3 = sched.add("x", "every 10.5s", "tool",
                   {"tool": "t", "args": {"a": 2, "b": 1}},
                   max_retries=9, on_reregister="keep")
    assert sched._find(j1["id"])["max_retries"] == 5
    with pytest.raises(ValueError):
        sched.add("x", "every 10.5s", "tool",
                  {"tool": "t", "args": {"a": 2, "b": 1}},
                  on_reregister="error")


def test_run_now_consume_option_and_enable_recompute():
    sched, db, calls, published = _agent()
    job = sched.add("once", f"at {datetime.fromtimestamp(time.time()+3600):%Y-%m-%d %H:%M}",
                    "message", {"text": "hi"})
    before = sched._find(job["id"])["next_run"]
    sched.run_now(job["id"])
    row = sched._find(job["id"])
    assert row["enabled"] and row["next_run"] == before
    sched.run_now(job["id"], consume=True)
    assert not sched._find(job["id"])["enabled"]
    job2 = sched.add("rec", "every 1h", "message", {"text": "hi"})
    sched.set_enabled(job2["id"], False)
    db.execute("UPDATE schedule_jobs SET next_run=? WHERE id=?",
               (time.time() - 1000, job2["id"]))
    sched.set_enabled(job2["id"], True)
    assert sched._find(job2["id"])["next_run"] > time.time()


def test_attempt_row_idempotency_and_interrupted_recovery():
    seen = {}
    def handler(tool, args):
        seen.update(args)
        return SimpleNamespace(ok=True, value="ok", error=None)
    sched, db, calls, published = _agent(handler=handler)
    job = sched.add("i", "every 1h", "tool",
                    {"tool": "t", "args": {"_idempotency_key": None}})
    out = sched.run_now(job["id"])
    assert out["idempotency_key"]
    runs = sched.recent_runs(job["id"])
    assert runs[0]["idempotency_key"] == out["idempotency_key"]
    assert runs[0]["scheduled_for"]
    # stale running attempt recovered by a fresh scheduler
    db.execute(
        "INSERT INTO schedule_runs (job_id, started_at, finished_at, "
        "seconds, ok, status, result, retry_attempt, trigger_source, "
        "scheduled_for, idempotency_key) VALUES (?,?,?,?,0,'running',"
        "'',0,'tick',?,?)",
        (job["id"], time.time() - 10000, time.time() - 10000, 0,
         time.time() - 10000, "k1"))
    ctx = SimpleNamespace(db=db, tools=SimpleNamespace(call=lambda *a, **k: None),
                          settings=SimpleNamespace())
    AgentScheduler(ctx, claim_stale_after_s=60)
    row = db.query_one(
        "SELECT status FROM schedule_runs WHERE idempotency_key='k1'")
    assert row["status"] == "interrupted"


def test_claim_fencing_and_fail_closed():
    sched, db, calls, published = _agent()
    job = sched.add("c", "every 1h", "message", {"text": "hi"})
    token = sched._claim_job(job["id"])
    assert token
    assert sched._claim_job(job["id"]) is None
    sched._release_claim(job["id"], token)
    # fail closed: broken DB execute in claim
    orig = db.execute
    def boom(*a, **k):
        raise RuntimeError("db down")
    db.execute = boom
    try:
        assert sched._claim_job(job["id"]) is None
    finally:
        db.execute = orig


def test_dependency_gate_truthful_and_deleted():
    sched, db, calls, published = _agent()
    dep = sched.add("dep", "every 1h", "message", {"text": "hi"})
    child = sched.add("child", "every 1h", "message", {"text": "hi"},
                      depends_on=dep["id"])
    row = sched._find(child["id"])
    assert sched._dependency_state(row)["ok"] is False
    sched.run_now(dep["id"])
    assert sched._dependency_state(sched._find(child["id"]))["ok"] is True
    sched.remove(dep["id"])
    state = sched._dependency_state(sched._find(child["id"]))
    assert state["blocked"] and state["missing"] == [dep["id"]]


def test_health_due_now_and_corrupt_list():
    sched, db, calls, published = _agent()
    job = sched.add("x", "every 1h", "message", {"text": "hi"})
    db.execute("UPDATE schedule_jobs SET next_run=NULL WHERE id=?",
               (job["id"],))
    h = sched.health()
    assert h["jobs"]["due_now"] == 0
    db.execute("UPDATE schedule_jobs SET spec='garbage' WHERE id=?",
               (job["id"],))
    jobs = sched.list_jobs()
    assert jobs[0]["corrupt"] is True


def test_blackout_oneshot_defer():
    sched, db, calls, published = _agent()
    tomorrow = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
    at = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d %H:%M")
    job = sched.add("b", f"at {at}", "message", {"text": "hi"},
                    blackout_dates=[tomorrow])
    row = sched._find(job["id"])
    assert sched._is_blackout_day(row, time.time(),
                                  scheduled_for=row["next_run"])
    sched._skip_blackout(row, time.time())
    row2 = sched._find(job["id"])
    assert row2["enabled"]
    assert datetime.fromtimestamp(row2["next_run"]).strftime("%Y-%m-%d") != tomorrow


def test_caps_configurable_unlimited():
    sched, db, calls, published = _agent(run_history_limit=0,
                                         result_limit=0,
                                         min_tick_s=0, min_wall_s=0)
    assert sched.run_history_limit == 0 and sched.result_limit == 0
    assert sched._truncate_result("x" * 5000) == "x" * 5000
    sched._prune_runs("anything")  # no-op, no raise


def test_concurrent_overlap_advances_at_claim(tmp_path):
    started = threading.Event()
    release = threading.Event()
    count = []
    def handler(tool, args):
        count.append(1)
        if len(count) == 1:
            started.set()
            release.wait(5)
        return SimpleNamespace(ok=True, value="ok", error=None)
    sched, db, calls, published = _agent(tmp_path, handler=handler,
                                         max_concurrent=2)
    job = sched.add("cc", "every 1h", "tool", {"tool": "t", "args": {}},
                    overlap_policy="concurrent")
    db.execute("UPDATE schedule_jobs SET next_run=? WHERE id=?",
               (time.time() - 1, job["id"]))
    t = threading.Thread(target=sched.tick)
    t.start()
    assert started.wait(5)
    # schedule already advanced while first firing runs
    assert sched._find(job["id"])["next_run"] > time.time()
    release.set()
    t.join(5)
    assert count


# ── recurrence ───────────────────────────────────────────────────────

def test_rrule_old_anchor_and_never_matching():
    rule = parse_rrule("FREQ=MINUTELY",
                       datetime(2020, 1, 1, tzinfo=timezone.utc))
    nxt = rule.after(datetime(2026, 12, 11, 10, 30, 15,
                              tzinfo=timezone.utc))
    assert nxt == datetime(2026, 12, 11, 10, 31, tzinfo=timezone.utc)
    never = parse_rrule("FREQ=MONTHLY;BYMONTH=2;BYMONTHDAY=31",
                        datetime(2026, 1, 1, tzinfo=timezone.utc))
    assert never.after(datetime(2026, 1, 2, tzinfo=timezone.utc)) is None


def test_rrule_count_hourly_anchor_month_end():
    rule = parse_rrule("FREQ=DAILY;COUNT=5",
                       datetime(2026, 1, 1, 9, tzinfo=timezone.utc))
    assert rule.after(datetime(2026, 1, 5, 9, tzinfo=timezone.utc)) is None
    hourly = parse_rrule("FREQ=HOURLY",
                         datetime(2026, 12, 11, 9, 30,
                                  tzinfo=timezone.utc))
    assert hourly.after(datetime(2026, 12, 11, 9, 45,
                                 tzinfo=timezone.utc)).minute == 30
    clamp = parse_rrule("FREQ=MONTHLY",
                        datetime(2026, 1, 31, 9, tzinfo=timezone.utc))
    assert clamp.after(datetime(2026, 1, 31, 10,
                                tzinfo=timezone.utc)).day == 28
    skip = parse_rrule("FREQ=MONTHLY",
                       datetime(2026, 1, 31, 9, tzinfo=timezone.utc),
                       month_end="skip")
    assert skip.after(datetime(2026, 1, 31, 10,
                               tzinfo=timezone.utc)).month == 3


def test_cron_nth_wrap_aliases_until_tz():
    after = datetime(2026, 12, 11, 10, 0)
    assert datetime.fromtimestamp(next_cron("0 9 * * 5#1,5#3", after)).day == 18
    assert datetime.fromtimestamp(next_cron("0 9 * * FRI-SUN", after)).day == 12
    assert datetime.fromtimestamp(next_cron("0 9 * NOV-FEB *", after)).day == 12
    assert datetime.fromtimestamp(next_cron("@daily", after)).hour == 0
    assert datetime.fromtimestamp(next_cron("@hourly", after)).minute == 0
    ny = ZoneInfo("America/New_York")
    rule = parse_rrule("FREQ=DAILY;UNTIL=20261213T050000Z",
                       datetime(2026, 12, 11, 9, tzinfo=ny))
    occ = list(rule.occurrences(limit=10))
    assert [o.day for o in occ] == [11, 12]
    with pytest.raises(Exception) as exc:
        parse_schedule_spec("at 2026-09-12 09:00 No/Such_Zone")
    assert "No/Such_Zone" in str(exc.value)


# ── user engine ──────────────────────────────────────────────────────

def _user(**kw):
    db = Database(":memory:")
    db.migrate()
    sched = UserScheduler(db, **kw)
    calls = []
    async def ok(**args):
        calls.append(args)
    async def boom(**args):
        calls.append(args)
        raise RuntimeError("boom")
    sched.register_action("ok", ok)
    sched.register_action("boom", boom)
    return sched, db, calls


def test_user_skip_grace_and_run_count():
    sched, db, calls = _user()
    asyncio.run(sched.schedule_cron("c1", "* * * * *", "ok", {},
                                    missed_fire_policy="skip"))
    db.execute("UPDATE cron_jobs SET next_run=? WHERE task_id='c1'",
               (time.time() - 60,))
    sched._tick()
    assert len(calls) == 1
    assert asyncio.run(sched.get_cron("c1")).run_count == 1
    db.execute("UPDATE cron_jobs SET next_run=? WHERE task_id='c1'",
               (time.time() - 1000,))
    sched._tick()
    assert len(calls) == 1
    assert asyncio.run(sched.get_cron("c1")).run_count == 1


def test_user_corrupt_quarantine_and_missing_park_revive():
    sched, db, calls = _user()
    asyncio.run(sched.schedule_once("bad", time.time() - 1, "ok", {}))
    asyncio.run(sched.schedule_once("good", time.time() - 1, "ok", {}))
    db.execute("UPDATE scheduled_tasks SET parameters='{bad' "
               "WHERE task_id='bad'")
    sched._tick()
    assert asyncio.run(sched.get_task("bad")).status.value == "quarantined"
    assert asyncio.run(sched.get_task("good")).status.value == "completed"
    assert sched.health()["quarantined"]
    asyncio.run(sched.schedule_once("parked1", time.time() - 1,
                                    "missing_action", {}))
    sched._tick()
    task = asyncio.run(sched.get_task("parked1"))
    assert task.status.value == "parked"
    assert task.metadata.get("fail_count", 0) == 0
    assert sched.register_action("missing_action",
                                 lambda **k: None) == 1
    assert asyncio.run(sched.get_task("parked1")).status.value == "pending"


def test_user_dead_revive_pause_max1_and_crud():
    sched, db, calls = _user()
    asyncio.run(sched.schedule_cron("p1", "* * * * *", "boom", {},
                                    max_attempts=1,
                                    pause_on_failure=True))
    db.execute("UPDATE cron_jobs SET next_run=? WHERE task_id='p1'",
               (time.time() - 1,))
    sched._tick()
    assert asyncio.run(sched.get_task("p1")).status.value == "paused"
    asyncio.run(sched.schedule_once("d1", time.time() - 1, "boom", {},
                                    max_attempts=1))
    sched._tick()
    assert asyncio.run(sched.get_task("d1")).status.value == "dead"
    assert asyncio.run(sched.revive_task("d1"))
    task = asyncio.run(sched.get_task("d1"))
    assert task.status.value == "pending"
    assert task.metadata.get("fail_count") == 0
    assert asyncio.run(sched.cancel_cron("nope")) is False
    assert asyncio.run(sched.complete_reminder("d1")) is False
    with pytest.raises(ValueError):
        asyncio.run(sched.snooze_reminder("d1", 0))
    assert asyncio.run(sched.snooze_reminder("d1", 5)) is False


def test_user_hook_event_data_cooldown_attempt():
    sched, db, calls = _user()
    hook = asyncio.run(sched.create_event_hook(
        "ping", {}, "boom", {}, cooldown_s=3600, max_attempts=5))
    asyncio.run(sched.trigger_event("ping", {"x": 1}))
    assert calls[-1]["event_data"] == {"x": 1}
    # failed attempt still starts cooldown (default attempt)
    asyncio.run(sched.trigger_event("ping", {"x": 2}))
    assert len(calls) == 1


def test_user_claim_no_double_fire_and_stale_recovery(tmp_path):
    path = str(tmp_path / "u.db")
    db1 = Database(path); db1.migrate()
    s1 = UserScheduler(db1)
    calls = []
    async def ok(**args):
        calls.append(args)
    s1.register_action("ok", ok)
    asyncio.run(s1.schedule_once("t1", time.time() - 1, "ok", {}))
    db2 = Database(path)
    s2 = UserScheduler(db2)
    s2.register_action("ok", ok)
    s1._tick(); s2._tick()
    assert len(calls) == 1
    # stale running recovery
    asyncio.run(s1.schedule_once("t2", time.time() - 1, "ok", {}))
    db1.execute("UPDATE scheduled_tasks SET status='running', "
                "claim_token='x', claimed_at=? WHERE task_id='t2'",
                (time.time() - 10000,))
    assert s1._recover_stale_running() == ["t2"]
    assert asyncio.run(s1.get_task("t2")).status.value == "pending"
    assert s1.recent_runs("t2")[0]["status"] == "interrupted"


def test_user_resume_shifts_due():
    sched, db, calls = _user()
    rem = asyncio.run(sched.create_reminder("hi", time.time() + 3600,
                                            "u", action="ok"))
    assert asyncio.run(sched.pause(rem.task_id))
    db.execute("UPDATE scheduled_tasks SET paused_at=? WHERE task_id=?",
               (time.time() - 600, rem.task_id))
    sched._write_meta(rem.task_id, {"paused_at": time.time() - 600})
    before = asyncio.run(sched.get_task(rem.task_id)).due_at
    assert asyncio.run(sched.resume(rem.task_id))
    after = asyncio.run(sched.get_task(rem.task_id)).due_at
    assert after - before > 590


# ── unified + facade ─────────────────────────────────────────────────

def test_unified_pure_reads_persist_quarantine(tmp_path):
    now = time.time()
    path = tmp_path / "jobs.json"
    sched = UnifiedScheduler(path)
    job = sched.add_job(UnifiedJob(
        job_id="a", kind="interval",
        recurrence={"type": "interval", "spec": 60,
                    "anchor": now - 3600},
        jitter_frac=0, created_at=now - 3600), now=now)
    assert path.exists()
    job.next_run = now - 10
    assert sched.interval_view(now=now)[0]["next_run"] == now - 10
    assert job.next_run == now - 10
    due = sched.due_jobs(now=now)
    assert due and job.next_run == now - 10
    sched.mark_fired("a", now=now)
    assert job.next_run > now
    assert json.loads(path.read_text())["jobs"][0]["run_count"] == 1
    assert sched.remove_job("a")
    assert json.loads(path.read_text())["jobs"] == []
    path.write_text("{bad")
    sched2 = UnifiedScheduler(path)
    assert sched2.health()["ok"] is False
    assert sched2.quarantined_path is not None
    with pytest.raises(ValueError):
        UnifiedScheduler(jobs=[
            UnifiedJob(job_id="x", kind="once",
                       recurrence={"type": "once", "spec": now + 60}),
            UnifiedJob(job_id="x", kind="once",
                       recurrence={"type": "once", "spec": now + 60})])


def test_unified_one_shot_no_jitter_by_default():
    now = time.time()
    sched = UnifiedScheduler()
    job = sched.add_job(UnifiedJob(
        job_id="o", kind="once",
        recurrence={"type": "once", "spec": now + 3600},
        jitter_frac=0.5), now=now)
    assert job.next_run == now + 3600


def test_facade_agent_delegation():
    sched, db, calls, published = _agent()
    facade = SchedulerFacade(agent_scheduler=sched,
                             spec_parser=parse_schedule_spec,
                             backend="agent")
    job = facade.add_agent_job("f", "every 1h", "message", {"text": "hi"})
    assert facade.list_agent_jobs()[0]["id"] == job["id"]
    assert facade.agent_health()["jobs"]["total"] == 1
    out = facade.run_agent_job(job["id"])
    assert out["ok"]
    assert facade.parse_spec("every 10.5s")[0] == "every"
