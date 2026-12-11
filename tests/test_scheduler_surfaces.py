"""Scheduler surfaces round: pagination, verbs, brain tools, CLI parity,
registrar census."""
from __future__ import annotations

import io
import json
import time
from contextlib import redirect_stdout
from types import SimpleNamespace

import pytest

from nomorals.agents.scheduler import Scheduler as AgentScheduler
from nomorals.storage.db import Database


def _sched(**kw):
    db = Database(":memory:")
    db.migrate()
    ctx = SimpleNamespace(db=db, settings=SimpleNamespace(), extras={})
    kw.setdefault("min_interval_s", 0)
    kw.setdefault("retry_delay_floor_s", 0)
    sched = AgentScheduler(ctx, **kw)
    sched.notifier.publish = lambda *a, **k: {"delivered": True}
    ctx.extras["scheduler"] = sched
    return sched, ctx, db


def _seed(sched, n=20):
    for i in range(n):
        sched.add(f"job{i:02d}", "every 1h", "message", {"text": "x"})


# ── pagination / filter / state ─────────────────────────────────────

def test_list_page_pagination_filter_state():
    sched, _, db = _sched()
    _seed(sched, 20)
    page1 = sched.list_page(page=1, per_page=15)
    assert (page1["total"], page1["matched"], page1["pages"]) == (20, 20, 2)
    assert len(page1["jobs"]) == 15
    assert len(sched.list_page(page=2, per_page=15)["jobs"]) == 5
    assert len(sched.list_page(per_page=0)["jobs"]) == 20  # all, unlimited
    assert sched.list_page(filter_text="job1")["matched"] == 10
    sched.pause("job00")
    assert sched.list_page(state="disabled")["matched"] == 1
    assert sched.list_page(state="enabled")["matched"] == 19
    db.execute("UPDATE schedule_jobs SET last_result='job failed: x' "
               "WHERE name='job01'")
    assert sched.list_page(state="failed")["matched"] == 1
    with pytest.raises(ValueError):
        sched.list_page(state="bogus")


def test_chat_list_buttons_and_copyable():
    from nomorals.agents.partner.runtime_schedule import RuntimeScheduleMixin

    sched, _, _ = _sched()
    _seed(sched, 20)
    host = RuntimeScheduleMixin()
    host._scheduler = sched
    msg = host._control_schedule("list")
    assert "20 of 20" in msg.text and "page 1/2" in msg.text
    assert "`/schedule list 2 per 15`" in msg.text
    flat = [b for row in msg.buttons for b in row]
    assert ("🏠 Home", "menu") in flat
    assert any(label.startswith("➡️") for label, _ in flat)
    assert sum(1 for label, _ in flat if label.startswith("🔎")) == 15
    msg2 = host._control_schedule("list 2 per 15 job1")
    assert "10 of 20" in msg2.text


# ── new verbs ────────────────────────────────────────────────────────

def test_pause_resume_update_explain_preview_revive():
    sched, _, db = _sched()
    sched.add("alpha", "every 1h", "message", {"text": "x"})
    assert sched.pause("alpha")["enabled"] is False
    data = sched.explain("alpha")
    assert data["verdict"] == "blocked"
    assert data["reasons"][0]["code"] == "disabled"
    assert "/schedule resume alpha" in data["fixes"]
    assert sched.resume("alpha")["enabled"] is True
    job = sched.update_job("alpha", max_retries=3,
                           missed_fire_policy="skip", routine=True)
    assert job["max_retries"] == 3 and job["routine"] is True
    job = sched.update_job("alpha", spec="every 30m")
    assert job["spec"] == "every 1800s"
    with pytest.raises(ValueError):
        sched.update_job("alpha", bogus=1)
    with pytest.raises(ValueError):
        sched.update_job("alpha", overlap_policy="bogus")
    prev = sched.preview("alpha", 3)
    assert len(prev["next"]) == 3
    assert prev["next"] == sorted(prev["next"])
    # revive a stuck/dead job
    db.execute("UPDATE schedule_jobs SET enabled=0, retry_count=2, "
               "firing_claim='x:1' WHERE name='alpha'")
    job = sched.revive("alpha", when="now")
    assert job["enabled"] and job["retry_count"] == 0
    assert sched._find("alpha")["firing_claim"] is None


def test_explain_dependency_blackout_overdue():
    sched, _, db = _sched()
    sched.add("dep", "every 1h", "message", {"text": "x"})
    sched.add("child", "every 1h", "message", {"text": "x"},
              depends_on="dep")
    data = sched.explain("child")
    assert any(r["code"] == "dependency" for r in data["reasons"])
    db.execute("UPDATE schedule_jobs SET next_run=? WHERE name='dep'",
               (time.time() - 10000,))
    assert any(r["code"] == "overdue"
               for r in sched.explain("dep")["reasons"])


def test_chat_new_verbs_and_health_fixes():
    from nomorals.agents.partner.runtime_schedule import RuntimeScheduleMixin

    sched, _, db = _sched()
    sched.add("alpha", "every 1h", "message", {"text": "x"})
    host = RuntimeScheduleMixin()
    host._scheduler = sched
    assert "paused" in host._control_schedule("pause alpha").text
    assert "blocked" in host._control_schedule("explain alpha").text
    assert "resumed" in host._control_schedule("resume alpha").text
    out = host._control_schedule("update alpha retry=2 missed=skip")
    assert "updated" in out.text
    assert sched.get_job("alpha")["max_retries"] == 2
    assert "next 3" in host._control_schedule("preview alpha 3").text
    db.execute("UPDATE schedule_jobs SET last_result='job failed: boom' "
               "WHERE name='alpha'")
    health = host._control_schedule("health")
    assert "failing: alpha" in health.text
    assert "`/schedule explain alpha`" in health.text
    usage = host._control_schedule("bogusverb")
    for verb in ("list", "health", "explain", "preview", "update",
                 "pause", "resume", "revive", "cron"):
        assert f"`/schedule {verb}" in usage


def test_revive_dead_letters():
    sched, _, db = _sched()
    # Seed a dead-lettered notification through the notifier's own table.
    cols = [r["name"] for r in db.query("PRAGMA table_info(notifications)")]
    if "delivery_state" not in cols:
        pytest.skip("notifications table pre-migration in this fixture")
    db.execute(
        "INSERT INTO notifications (id, kind, title, body, created_at, "
        "delivered, delivery_state, retry_count, next_retry_at) "
        "VALUES ('n1','schedule','t','b',?,0,'dead',9,0)", (time.time(),))
    assert sched.revive_dead_letters() == 1
    row = db.query_one("SELECT * FROM notifications WHERE id='n1'")
    assert row["delivery_state"] == "pending" and row["retry_count"] == 0


# ── brain tools ──────────────────────────────────────────────────────

def test_brain_tools_registered_schema_and_grants():
    from nomorals.core.policy import CapabilitySet
    from nomorals.tools import scheduling
    from nomorals.tools.registry import ToolRegistry

    sched, ctx, _ = _sched()
    reg = ToolRegistry()
    reg.context = ctx
    scheduling.register(reg)
    names = {"schedule_list", "schedule_add", "schedule_cancel",
             "schedule_pause", "schedule_resume", "schedule_run_now",
             "schedule_health", "schedule_runs", "schedule_explain",
             "schedule_preview", "schedule_update", "schedule_revive",
             "reminder_create", "reminder_list", "reminder_complete",
             "reminder_snooze", "__email_triage_tick__", "__redteam_tick__"}
    assert names <= set(reg.names())
    for name in names:
        schema = reg.get(name).schema()
        for prop in schema["parameters"]["properties"].values():
            assert prop.get("type") != "any", (name, prop)
    # Devon body grant (owner/orchestrator = enumerated ALL) writes;
    # readonly reads but cannot write.
    owner = CapabilitySet.role("owner")
    readonly = CapabilitySet.role("readonly")
    out = reg.call("schedule_add", actor="devon", capabilities=owner,
                   name="brainjob", spec="every 1h",
                   payload_kind="message", text="hi")
    assert out.ok and out.value["ok"], out
    out = reg.call("schedule_list", actor="devon", capabilities=readonly)
    assert out.ok and out.value["matched"] == 1
    out = reg.call("schedule_pause", actor="devon", capabilities=readonly,
                   ref="brainjob")
    assert not out.ok  # sched.write not in readonly preset
    out = reg.call("reminder_create", actor="devon", capabilities=owner,
                   text="stretch", when="in 20 minutes")
    assert out.ok and out.value["ok"]
    out = reg.call("reminder_list", actor="devon", capabilities=readonly)
    assert len(out.value["reminders"]) == 1
    ref = out.value["reminders"][0]["name"]
    out = reg.call("reminder_snooze", actor="devon", capabilities=owner,
                   ref=ref, minutes=30)
    assert out.ok and out.value["ok"]
    out = reg.call("reminder_complete", actor="devon", capabilities=owner,
                   ref=ref)
    assert out.value["completed"] is True


def test_scheduling_in_builtin_census():
    import pathlib

    src = pathlib.Path("nomorals/tools/registry.py").read_text()
    assert '"scheduling"' in src


# ── CLI parity ───────────────────────────────────────────────────────

def test_cli_parity_smoke():
    from nomorals.cmdline.commands.schedule import _cmd_schedule
    from nomorals.cmdline.parser import _parser

    sched, ctx, _ = _sched()
    _seed(sched, 20)
    ctx.scheduler_facade = SimpleNamespace(agent_scheduler=sched)

    def run(argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = _cmd_schedule(_parser().parse_args(argv), ctx)
        return rc, buf.getvalue()

    rc, out = run(["schedule", "list", "2", "per", "15"])
    assert rc == 0 and "page 2/2" in out and "20 of 20" in out
    rc, out = run(["schedule", "list", "--json"])
    assert json.loads(out)["total"] == 20
    rc, out = run(["schedule", "explain", "job00"])
    assert rc == 0 and "job00" in out
    rc, out = run(["schedule", "preview", "job00", "3", "--json"])
    assert len(json.loads(out)["next"]) == 3
    rc, out = run(["schedule", "update", "job00", "retry=4"])
    assert rc == 0 and sched.get_job("job00")["max_retries"] == 4
    assert run(["schedule", "pause", "job00"])[0] == 0
    assert sched.get_job("job00")["enabled"] is False
    assert run(["schedule", "resume", "job00"])[0] == 0
    assert run(["schedule", "revive", "job00", "now"])[0] == 0
    rc, out = run(["schedule", "health"])
    assert rc == 0 and "copyable fix commands" in out
    rc, out = run(["schedule", "status", "job00"])
    assert rc == 0 and "job00" in out


# ── registrar census ─────────────────────────────────────────────────

def test_registrar_census_wired_jobs():
    from nomorals.agents.email_triage import ensure_email_triage_agent_job
    from nomorals.finance.jobs import ensure_finance_jobs
    from nomorals.games.daily_quiz import ensure_daily_quiz_job
    from nomorals.games.tournaments_seasons import ensure_season_tick_job

    sched, _, _ = _sched()
    assert ensure_email_triage_agent_job(sched)["scheduled"] is True
    assert ensure_email_triage_agent_job(sched)["already_scheduled"] is True
    ensure_finance_jobs(sched)
    names = {j["name"] for j in sched.list_jobs()}
    assert {"gmail triage", "finance alerts", "finance digest"} <= names
    # Boot wiring evidence: runtime registers both census registrars.
    import pathlib

    runtime = pathlib.Path(
        "nomorals/agents/partner/runtime.py").read_text()
    for fn in ("ensure_email_triage_agent_job", "ensure_redteam_agent_job",
               "ensure_snapshot_prune_job", "ensure_consolidation_job",
               "ensure_maintenance_job", "ensure_daily_quiz_job",
               "ensure_season_tick_job", "ensure_finance_jobs"):
        assert fn in runtime, fn
    # Payload tools of the newly wired jobs exist in the tool module.
    from nomorals.tools import scheduling
    from nomorals.tools.registry import ToolRegistry

    reg = ToolRegistry()
    reg.context = SimpleNamespace(db=None, extras={})
    scheduling.register(reg)
    assert "__email_triage_tick__" in reg.names()
    assert "__redteam_tick__" in reg.names()
    _ = (ensure_daily_quiz_job, ensure_season_tick_job)  # importable


def test_redteam_registrar_profile_gate(monkeypatch):
    from nomorals.agents import redteam

    sched, _, _ = _sched()
    monkeypatch.setattr("nomorals.core.profiles.get_profile_kind",
                        lambda: "termux")
    assert redteam.ensure_redteam_agent_job(sched).get("skipped")
    monkeypatch.setattr("nomorals.core.profiles.get_profile_kind",
                        lambda: "workstation")
    assert redteam.ensure_redteam_agent_job(sched)["scheduled"] is True
