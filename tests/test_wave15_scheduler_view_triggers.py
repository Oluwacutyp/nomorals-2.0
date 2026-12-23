"""Wave-15 B: SchedulerView fold + TriggerEngine canonical emission.

Pins:
* SchedulerView rename (UnifiedScheduler = back-compat alias, no
  collision with autonomy's class);
* projection mode derives from canonical rows — add emits a real
  canonical job, peek verdicts derive from canonical missed policy
  (no view claim token minted), claim delegates firing to canonical
  tick, mark_fired delegates to run_now;
* facade is the one seam: with a canonical scheduler injected,
  backend="unified" and backend="agent" are the same truth;
* TriggerEngine matched events emit canonical one-shot wake-up jobs
  with exactly-once dedupe, pending wake-ups fire via canonical
  tick, duplicate delivery never re-runs the action, owner disable
  cancels pending wake-ups, owner override fires directly;
* schedule triggers ensure-by-name dedupe on re-wire.
"""
from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

from nomorals.agents.scheduler import Scheduler as AgentScheduler
from nomorals.scheduler.facade import SchedulerFacade
from nomorals.scheduler.unified_scheduler import (
    SchedulerView,
    UnifiedJob,
    UnifiedScheduler,
    canonical_missed_policy,
    recurrence_to_canonical_spec,
    view_missed_policy,
)
from nomorals.storage.db import Database
from nomorals.triggers import TriggerEngine


def _canon(calls=None):
    db = Database(":memory:")
    db.migrate()
    calls = calls if calls is not None else []

    def _call(tool, capabilities=None, **kw):
        calls.append(tool)
        return SimpleNamespace(ok=True, value="ok", error=None)

    ctx = SimpleNamespace(
        db=db, tools=SimpleNamespace(call=_call),
        settings=SimpleNamespace(), extras={})
    return db, AgentScheduler(ctx), calls


def _stale(db, name, seconds=7200.0):
    db.execute("UPDATE schedule_jobs SET next_run = ? WHERE name = ?",
               (time.time() - seconds, name))


# ── rename / mapping ─────────────────────────────────────────────────

def test_scheduler_view_rename_alias():
    assert UnifiedScheduler is SchedulerView
    assert SchedulerView.__name__ == "SchedulerView"
    from nomorals.autonomy.unified import UnifiedScheduler as AutonomyUS
    assert AutonomyUS is not SchedulerView


def test_missed_policy_mapping():
    assert canonical_missed_policy("catch_up_once") == "fire_now"
    assert canonical_missed_policy("backfill") == "fire_now"
    assert canonical_missed_policy("skip") == "skip"
    assert canonical_missed_policy("next_only") == "next_only"
    assert view_missed_policy("fire_now") == "catch_up_once"
    assert view_missed_policy("next_only") == "skip"
    with pytest.raises(ValueError):
        canonical_missed_policy("nope")


def test_recurrence_spec_rendering():
    assert recurrence_to_canonical_spec(
        {"type": "cron", "spec": "0 9 * * *"}) == "cron 0 9 * * *"
    assert recurrence_to_canonical_spec(
        {"type": "interval", "spec": 3600}) == "every 3600s"
    spec = recurrence_to_canonical_spec(
        {"type": "once", "spec": 1893456000.25})
    assert spec.startswith("at 2030-01-01T00:00:00.250000")


# ── projection mode ──────────────────────────────────────────────────

def test_projection_add_emits_canonical_job():
    db, canon, calls = _canon()
    view = SchedulerView(canonical=canon)
    assert view.is_projection
    job = view.add_job(UnifiedJob(
        job_id="digest", kind="interval",
        recurrence={"type": "interval", "spec": 3600},
        missed_policy="skip", jitter_frac=0.0,
        payload={"tool": "digest_tool", "args": {"x": 1}}))
    rows = canon.list_jobs()
    assert len(rows) == 1
    assert rows[0]["name"] == "schedview:interval:digest"
    assert rows[0]["kind"] == "every"
    assert rows[0]["missed_fire_policy"] == "skip"
    assert job.payload["canonical_id"] == rows[0]["id"]
    # Reads derive from canonical state.
    assert [j.job_id for j in view.list_jobs()] == ["digest"]
    assert view.get_job("digest").missed_policy == "skip"
    assert view.next_run("digest") == rows[0]["next_run"]
    assert view.interval_view()[0]["source"] == "canonical"
    with pytest.raises(ValueError):
        view.add_job(UnifiedJob(
            job_id="digest", kind="interval",
            recurrence={"type": "interval", "spec": 60},
            jitter_frac=0.0, payload={"tool": "t", "args": {}}))
    assert view.remove_job("digest") is True
    assert canon.list_jobs() == []


def test_projection_peek_derives_and_claim_delegates_to_tick():
    db, canon, calls = _canon()
    view = SchedulerView(canonical=canon)
    view.add_job(UnifiedJob(
        job_id="skipper", kind="interval",
        recurrence={"type": "interval", "spec": 3600},
        missed_policy="skip", jitter_frac=0.0,
        payload={"tool": "skip_tool", "args": {}}))
    view.add_job(UnifiedJob(
        job_id="firer", kind="cron",
        recurrence={"type": "cron", "spec": "0 9 * * *"},
        jitter_frac=0.0, payload={"tool": "fire_tool", "args": {}}))
    _stale(db, "schedview:interval:skipper")
    _stale(db, "schedview:cron:firer", seconds=10)
    before = {r["name"]: r["next_run"] for r in canon.list_jobs()}
    peek = {d["job"].job_id: d for d in view.due_jobs()}
    assert peek["skipper"]["action"] == "skipped"
    assert peek["skipper"]["missed_fire_policy"] == "skip"
    assert peek["firer"]["action"] == "fire_once"
    # Peek minted no claim and advanced nothing.
    assert all(not d["claim_token"] for d in peek.values())
    assert {r["name"]: r["next_run"]
            for r in canon.list_jobs()} == before
    assert calls == []
    # Claim = canonical tick decides: skipper advances unfired,
    # firer executes through canonical.
    claim = {d["job"].job_id: d
             for d in view.due_jobs(mode="claim")}
    assert claim["skipper"]["action"] == "skipped"
    assert claim["skipper"]["next_run"] > time.time()
    assert claim["firer"]["action"] == "fired"
    assert calls == ["fire_tool"]


def test_projection_mark_fired_delegates_run_now():
    db, canon, calls = _canon()
    view = SchedulerView(canonical=canon)
    view.add_job(UnifiedJob(
        job_id="ping", kind="cron",
        recurrence={"type": "cron", "spec": "0 9 * * *"},
        jitter_frac=0.0, payload={"tool": "ping_tool", "args": {}}))
    assert view.mark_fired("ping", advance=False) is True
    assert calls == ["ping_tool"]
    with pytest.raises(KeyError):
        view.mark_fired("nope")


def test_projection_mission_organ_classification_survives():
    db, canon, calls = _canon()
    view = SchedulerView(canonical=canon)
    view.add_job(UnifiedJob(
        job_id="nightly", kind="mission",
        recurrence={"type": "cron", "spec": "0 2 * * *"},
        jitter_frac=0.0, plan=[{"step": "consolidate"}],
        payload={"tool": "mission_tool", "args": {}}))
    view.add_job(UnifiedJob(
        job_id="heartbeat", kind="organ_tick",
        recurrence={"type": "interval", "spec": 900},
        jitter_frac=0.0, organ="presence",
        payload={"tool": "tick_tool", "args": {}}))
    assert [r["job_id"] for r in view.mission_view()] == ["nightly"]
    assert [r["job_id"] for r in view.organ_tick_view()] == ["heartbeat"]


def test_standalone_view_unchanged():
    view = SchedulerView()
    assert not view.is_projection
    view.add_job(UnifiedJob(
        job_id="j", kind="interval",
        recurrence={"type": "interval", "spec": 3600},
        jitter_frac=0.0), now=1_700_000_000.0)
    nxt = view.next_run("j")
    assert nxt > 1_700_000_000.0 and nxt % 3600 == 0  # phase grid


# ── facade one seam ──────────────────────────────────────────────────

def test_facade_unified_and_agent_are_same_canonical_truth():
    db, canon, calls = _canon()
    facade = SchedulerFacade(agent_scheduler=canon)  # backend unified
    facade.add_job(UnifiedJob(
        job_id="digest", kind="interval",
        recurrence={"type": "interval", "spec": 3600},
        jitter_frac=0.0, payload={"tool": "digest_tool", "args": {}}))
    assert [r["name"] for r in facade.list_agent_jobs()] == [
        "schedview:interval:digest"]
    assert [j.job_id for j in facade.list_jobs()] == ["digest"]
    assert facade.view.is_projection
    assert facade.unified is facade.view
    facade.set_backend("agent")
    _stale(db, "schedview:interval:digest", seconds=10)
    due = facade.due_jobs()
    assert [d["job"].job_id for d in due] == ["digest"]
    assert due[0]["id"] == canon.list_jobs()[0]["id"]
    claim = facade.due_jobs(mode="claim")
    assert claim[0]["action"] == "fired"
    assert calls == ["digest_tool"]


def test_facade_agent_backend_uninjected_still_refuses():
    facade = SchedulerFacade(backend="agent")
    with pytest.raises(RuntimeError):
        facade.due_jobs()
    with pytest.raises(RuntimeError):
        facade.add_job(object())
    assert facade.health()["ok"] is False


# ── trigger canonical emission ───────────────────────────────────────

def _engine(fired, **kw):
    kw.setdefault(
        "notify_fn",
        lambda trig, title, body, eng: fired.append(title) or {"ok": True})
    return TriggerEngine(Database(":memory:"), **kw)


def test_trigger_event_emits_canonical_wakeup_and_fires_once():
    fired = []
    eng = _engine(fired)
    t = eng.add("deploy-watch", "message",
                {"pattern": "deploy failed", "chat": "telegram:1"},
                "notify", {"title": "deploy!"})
    assert eng.on_message("deploy failed on prod", "telegram:1") == [t.id]
    assert fired == ["deploy!"]
    rows = eng.db.query("SELECT * FROM trigger_wakeups")
    assert len(rows) == 1 and rows[0]["state"] == "fired"
    assert rows[0]["job_name"].startswith("trigger-wakeup:")
    # Terminal wake-up job removed; record lives in ledger/history.
    assert eng._ensure_scheduler().list_jobs() == []
    assert [h["outcome"] for h in eng.history(t.id)] == ["fired"]
    result = eng.manual_fire(t.id)
    assert result["fired"] and result["emission"] == "canonical_wakeup"
    assert result["canonical_job_name"].startswith("trigger-wakeup:")
    assert fired == ["deploy!", "deploy!"]


def test_trigger_pending_wakeup_fires_via_canonical_tick_exactly_once():
    fired = []
    eng = _engine(fired, drive_wakeups=False)
    t = eng.add("hook", "webhook", {"secret": "s"}, "notify",
                {"title": "hook!"})
    result = eng.fire_webhook(t.id, secret="s", event_id="evt-1")
    assert result["outcome"] == "emitted" and result["pending_wakeup"]
    assert fired == []
    pending = eng.pending_wakeups(t.id)
    assert len(pending) == 1
    # Canonical tick is the firing truth for the pending wake-up.
    sch = eng._ensure_scheduler()
    sch.db.execute("UPDATE schedule_jobs SET next_run = ?",
                   (time.time() - 1,))
    sch.tick()
    assert fired == ["hook!"]
    assert eng.pending_wakeups(t.id) == []
    # Duplicate delivery of the same wake-up never re-runs.
    dup = eng._fire_by_id(
        f"{t.id}#wakeup:{result['dedupe_key']}", {"source": "webhook"})
    assert dup["fired"] is False and dup["reason"] == "duplicate_wakeup"
    assert fired == ["hook!"]


def test_trigger_deterministic_dedupe_key_blocks_second_emission():
    fired = []
    eng = _engine(fired)
    t = eng.add("m", "message", {"pattern": "hi"}, "notify",
                {"title": "hi!"})
    first = eng._fire(t, {"source": "message", "event_id": "e-9"})
    second = eng._fire(t, {"source": "message", "event_id": "e-9"})
    assert first["fired"] is True
    assert second["fired"] is False
    assert second["reason"] == "duplicate_wakeup"
    assert fired == ["hi!"]


def test_trigger_owner_disable_cancels_pending_wakeup():
    fired = []
    eng = _engine(fired, drive_wakeups=False)
    t = eng.add("hook", "webhook", {"secret": "s"}, "notify",
                {"title": "hook!"})
    eng.fire_webhook(t.id, secret="s", event_id="evt-2")
    assert len(eng.pending_wakeups(t.id)) == 1
    eng.set_enabled(t.id, False)
    assert eng.pending_wakeups(t.id) == []
    rows = eng.db.query(
        "SELECT state FROM trigger_wakeups WHERE trigger_id = ?",
        (t.id,))
    assert rows[0]["state"] == "cancelled"
    sch = eng._ensure_scheduler()
    assert [r for r in sch.list_jobs()
            if r["name"].startswith("trigger-wakeup:")] == []
    assert fired == []


def test_trigger_owner_override_fires_directly():
    fired = []
    eng = _engine(fired, emit_canonical=False)
    t = eng.add("m", "message", {"pattern": "hi"}, "notify",
                {"title": "hi!"})
    assert eng.on_message("hi", "c") == [t.id]
    assert fired == ["hi!"]
    assert eng._scheduler is None  # no canonical emission attempted


def test_schedule_trigger_rewire_dedupes_canonical_job():
    fired = []
    eng = _engine(fired)
    t = eng.add("morn", "schedule", {"cron": "0 9 * * *"}, "notify",
                {"title": "gm"})
    eng.wire_schedule(t)
    eng.wire_schedule(t)
    rows = [r for r in eng._ensure_scheduler().list_jobs()
            if r["name"] == f"trigger:{t.id}"]
    assert len(rows) == 1
    assert rows[0]["spec"] == "cron 0 9 * * *"
    assert eng.next_run(t.id) == rows[0]["next_run"]
    status = eng.status(t.id)
    assert status["canonical_job"]["name"] == f"trigger:{t.id}"
    assert status["pending_wakeups"] == 0
    # Scheduler firing executes directly (already a canonical job),
    # no second wake-up is emitted for it.
    result = eng._fire_by_id(t.id, {"source": "schedule",
                                    "via": "scheduler"})
    assert result["fired"] is True and fired == ["gm"]
    assert eng.db.query("SELECT * FROM trigger_wakeups") == []


def test_trigger_parallel_batch_one_canonical_job():
    fired = []
    eng = _engine(fired)
    for i in range(4):
        eng.add(f"w{i}", "message", {"pattern": "boom"}, "notify",
                {"title": f"t{i}"})
    got = eng.on_message("boom", "c")
    assert len(got) == 4 and sorted(fired) == ["t0", "t1", "t2", "t3"]
    rows = eng.db.query(
        "SELECT DISTINCT job_name FROM trigger_wakeups")
    assert len(rows) == 1
    assert rows[0]["job_name"].startswith("trigger-wakeup-batch:")
    states = eng.db.query(
        "SELECT state, COUNT(*) AS c FROM trigger_wakeups "
        "GROUP BY state")
    assert states == [{"state": "fired", "c": 4}]
    # Duplicate batch delivery never re-runs actions.
    batch_key = rows[0]["job_name"].partition(":")[2]
    dup = eng._fire_by_id(f"__batch__#wakeup:{batch_key}", {})
    assert dup["batch"] == 0
    assert sorted(fired) == ["t0", "t1", "t2", "t3"]


def test_trigger_parallel_lanes_no_starvation():
    fired = []
    eng = _engine(fired)
    ids = []
    for i in range(6):
        trig = eng.add(f"w{i}", "message", {"pattern": "boom"},
                       "notify", {"title": f"t{i}"})
        ids.append(trig.id)
    got = eng.on_message("boom", "c")
    assert sorted(got) == sorted(ids)
    assert sorted(fired) == [f"t{i}" for i in range(6)]
