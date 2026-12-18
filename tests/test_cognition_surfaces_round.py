"""Agents+cognition standalone round, chunk 3: cognition surfaces,
failure-loop proposals, mission brain parity, golden/health jobs,
agency/autonomy/braineval chat verbs, congestion/logistics seams."""
from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

from nomorals.storage.db import Database


@pytest.fixture()
def ctx(tmp_path, monkeypatch):
    monkeypatch.delenv("NM_FAILURE_LOOP_APPLY_MODE", raising=False)
    db = Database(str(tmp_path / "nm.db"))
    db.migrate()
    settings = SimpleNamespace(
        home_path=tmp_path, workspace_dir=str(tmp_path))
    context = SimpleNamespace(db=db, settings=settings, extras={})
    from nomorals.cognition.trajectories import TrajectoryStore
    store = TrajectoryStore(db)
    for _ in range(4):
        store.record(task_kind="chat", capability="llm", model_id="m1",
                     success=False, error="TimeoutError: slow",
                     failure_class="timeout", sync=True)
    for _ in range(3):
        store.record(task_kind="chat", capability="llm", model_id="m2",
                     success=True, sync=True)
    return context


def test_cognition_tool_actions_seeded(ctx):
    from nomorals.cognition.surfaces import cognition_action
    for action in ("overview", "failures", "calibration", "thresholds",
                   "thinking", "abstention", "lessons", "proposals"):
        result = cognition_action(action, context=ctx)
        assert result["ok"], (action, result)
        assert result["text"]
        assert "/menu" in result["commands"]
    traj = cognition_action("trajectories", context=ctx,
                            task_kind="chat", capability="llm",
                            candidates="m1,m2")
    assert traj["ok"]
    assert traj["data"]["clusters"]
    assert traj["data"]["trend"]["direction"] in (
        "improving", "declining", "stable")
    assert traj["data"]["rank"][0] == "m2"
    assert traj["data"]["recommend"]["best"] == "m2"
    failures = cognition_action("failures", context=ctx)
    assert failures["data"]["triage"][0]["count"] == 4


def test_cognition_tool_registers(ctx):
    from nomorals.tools.representation import register
    registered = {}

    class FakeRegistry:
        context = ctx

        def register(self, name, **kw):
            def deco(fn):
                registered[name] = fn
                return fn
            return deco

    register(FakeRegistry())
    assert "cognition" in registered
    assert "representation_lookup" in registered
    out = registered["cognition"](action="failures")
    assert out["ok"] and out["data"]["triage"]


def test_proposal_approve_flow(ctx):
    from nomorals.cognition.surfaces import cognition_action
    proposals = cognition_action("proposals", context=ctx)
    assert proposals["data"]["proposals"]
    assert proposals["data"]["proposals"][0]["sandbox_passed"]
    assert not proposals["data"]["proposals"][0]["approved"]
    approved = cognition_action("proposal_approve", context=ctx, index=1)
    assert approved["ok"], approved
    assert approved["proposal"]["applied"] is True
    assert approved["handed_off"] and approved["upgrade_ticket"]
    again = cognition_action("proposals", context=ctx)
    assert again["data"]["proposals"][0]["approved"] is True
    # Idempotent second approve.
    assert cognition_action(
        "proposal_approve", context=ctx, index=1)["ok"]


def test_proposal_mode_off_and_autonomous(ctx, monkeypatch):
    from nomorals.cognition.failure_loop import run_failure_loop_once
    from nomorals.cognition.surfaces import cognition_action
    monkeypatch.setenv("NM_FAILURE_LOOP_APPLY_MODE", "off")
    assert not cognition_action(
        "proposal_approve", context=ctx, index=1)["ok"]
    assert run_failure_loop_once(ctx.db)["proposals"] == []
    monkeypatch.setenv("NM_FAILURE_LOOP_APPLY_MODE", "autonomous")
    out = run_failure_loop_once(ctx.db, context=ctx)
    assert out["mode"] == "autonomous"
    assert out["proposals"] and out["proposals"][0]["applied"] is True
    monkeypatch.setenv("NM_FAILURE_LOOP_APPLY_MODE", "approval")
    out = run_failure_loop_once(ctx.db, context=ctx)
    assert out["proposals"][0]["applied"] is False


def test_weakness_approve_seam(ctx):
    from nomorals.autonomy.weakness import (
        open_weaknesses, report_weakness, weakness_approve)
    wid = report_weakness(ctx.db, "tool_failure", "flaky_tool",
                          {"failures": 5}, fuzzy=False)
    result = weakness_approve(ctx.db, wid, context=ctx)
    assert result["ok"], result
    assert result["upgrade_ticket"]
    rows = [w for w in open_weaknesses(ctx.db) if w["id"] == wid]
    assert rows and rows[0]["status"] == "approved"


def test_mission_tool_start_status_list_pause_cancel(ctx):
    from nomorals.agents.mission import mission_action
    from nomorals.missions import MissionStore

    class FakeRunner:
        def __init__(self, context, store=None):
            self.store = store

        def run(self, mission):
            return SimpleNamespace(to_dict=lambda: {"ok": True})

        def resume(self, mission_id):
            return None

        def cancel(self, reason=""):
            return None

    started = mission_action(ctx, "start", goal="write the report",
                             runner_factory=FakeRunner)
    assert started["ok"], started
    mid = started["mission"]["id"]
    status = mission_action(ctx, "status", mission_id=mid)
    assert status["ok"] and status["mission"]["goal"] == "write the report"
    listed = mission_action(ctx, "list")
    assert any(m["id"] == mid for m in listed["missions"])
    paused = mission_action(ctx, "pause", mission_id=mid)
    assert paused["mission"]["status"] == "paused"
    resumed = mission_action(ctx, "resume", mission_id=mid,
                             runner_factory=FakeRunner)
    assert resumed["ok"]
    cancelled = mission_action(ctx, "cancel", mission_id=mid,
                               runner_factory=FakeRunner)
    assert cancelled["mission"]["status"] == "cancelled"
    assert MissionStore(ctx.db).get(mid).status == "cancelled"
    assert not mission_action(ctx, "status", mission_id="nope-nope")["ok"]


def test_chat_verbs_render_copyable(ctx):
    from nomorals.agents.partner.runtime_cognition import (
        RuntimeCognitionMixin)

    class FakeRuntime(RuntimeCognitionMixin):
        context = ctx
        _scheduler = None
        _agency = None

    rt = FakeRuntime()
    for tail in ("", "failures", "proposals", "lessons", "thresholds"):
        reply = rt._control_cognition(tail)
        assert "`/cognition failures`" in reply
        assert "`/menu`" in reply
    proposals = rt._control_cognition("proposals")
    assert "`/cognition proposals approve 1`" in proposals
    agency = rt._control_agency("status")
    assert "`/agency initiatives`" in agency and "`/menu`" in agency
    assert "`/agency views`" in rt._control_agency("views")
    autonomy = rt._control_autonomy("status")
    assert "`/autonomy tick`" in autonomy
    braineval = rt._control_braineval("status")
    assert "`/braineval last`" in braineval


def test_cognition_reply_framer_is_injected(ctx, monkeypatch):
    """Slice 112: render_cognition_reply takes its framer as a
    parameter instead of importing the L4 chat style layer. The L3
    engine renders plain without one; the L5 runtime passes the real
    frame_panel down."""
    from nomorals.agents.partner.runtime_cognition import RuntimeCognitionMixin
    from nomorals.cognition.surfaces import render_cognition_reply
    from nomorals.social.chat import output_style

    result = {"action": "overview", "text": "hello",
              "commands": ["/cognition failures"]}

    # No framer: the plain ASCII panel, no L4 import involved.
    plain = render_cognition_reply(result)
    assert plain.startswith("╭─ 🧠 cognition overview")
    assert "`/cognition failures`" in plain and "`/menu`" in plain
    assert "│" not in plain  # no side borders without a framer

    # A stub framer is used verbatim and receives (title, text, kind,
    # platform).
    seen = {}

    def stub_frame(title, text, *, kind=None, platform=None):
        seen.update(title=title, kind=kind, platform=platform,
                    text=text)
        return "STUB-FRAMED"

    assert render_cognition_reply(result, frame=stub_frame) == \
        "STUB-FRAMED"
    assert seen["title"] == "cognition overview"
    assert seen["kind"] == "system"
    assert seen["platform"] is None
    assert "`/cognition failures`" in seen["text"]
    assert render_cognition_reply(
        result, frame=stub_frame, platform="telegram") == "STUB-FRAMED"
    assert seen["platform"] == "telegram"

    # A raising framer falls back to the plain panel (art never
    # breaks the reply).
    def boom(*args, **kwargs):
        raise RuntimeError("style exploded")

    assert render_cognition_reply(result, frame=boom) == plain

    # The L5 runtime passes the real framer: patch frame_panel and
    # prove _control_cognition routes through it.
    calls = []
    real = output_style.frame_panel

    def spy(title, text, *, kind=None, platform=None, style="rounded"):
        calls.append((title, kind))
        return real(title, text, kind=kind, platform=platform,
                    style=style)

    monkeypatch.setattr(output_style, "frame_panel", spy)

    class FakeRuntime(RuntimeCognitionMixin):
        context = ctx
        _scheduler = None
        _agency = None

    reply = FakeRuntime()._control_cognition("")
    assert calls == [("cognition overview", "system")]
    assert "`/cognition failures`" in reply and "`/menu`" in reply


def test_golden_and_health_job_registrars(ctx):
    from nomorals.missions.golden import (
        ensure_golden_job, ensure_mission_health_job, mission_health_tick)

    class FakeScheduler:
        def __init__(self):
            self.jobs = []

        def list_jobs(self):
            return list(self.jobs)

        def add(self, name, spec, kind, payload, routine=False):
            job = {"id": f"j{len(self.jobs)}", "name": name,
                   "spec": spec, "kind": kind, "payload": payload,
                   "routine": routine}
            self.jobs.append(job)
            return job

        def remove(self, job_id):
            self.jobs = [j for j in self.jobs if j["id"] != job_id]

    scheduler = FakeScheduler()
    job = ensure_golden_job(scheduler)
    assert job["spec"] == "every 168h"
    assert job["payload"] == {"tool": "cognition",
                              "args": {"action": "golden_run"}}
    # Idempotent.
    assert ensure_golden_job(scheduler)["id"] == job["id"]
    health = ensure_mission_health_job(scheduler)
    assert health["spec"] == "every 6h"
    # 0 = off.
    off = SimpleNamespace(cognition=SimpleNamespace(
        golden_mission_interval_hours=0,
        mission_health_interval_hours=0))
    assert ensure_golden_job(FakeScheduler(), settings=off) is None
    assert ensure_mission_health_job(
        FakeScheduler(), settings=off) is None
    tick = mission_health_tick(context=ctx)
    assert tick["ok"] and "mission health" in tick["text"]


def test_golden_suite_regression_files_weakness(ctx, monkeypatch):
    from nomorals.missions import golden
    from nomorals.missions.golden import GoldenResult, run_golden_suite

    class FakeRunner:
        def __init__(self, db):
            pass

        def run(self, key):
            return GoldenResult(mission_id="m1", key=key, ok=False,
                                status="failed", error="boom")

    monkeypatch.setattr(golden, "GoldenRunner", FakeRunner)
    out = run_golden_suite(context=ctx, keys=["research_write_verify"])
    assert out["regressed"] == ["research_write_verify"]
    assert out["weakness_ids"]


def test_braineval_feed_blend_and_job(ctx):
    from nomorals.agents.improvement import (
        blend_braineval_dimensions, braineval_dimensions,
        ensure_braineval_job)

    class FakeEngine:
        def last(self):
            return {"status": "complete", "aggregate": {"suites": {
                "capability": {"score": 0.4},
                "tools": {"score": 0.6},
                "freedom": {"score": 0.9}}}}

    dims = braineval_dimensions(engine=FakeEngine())
    assert dims == {"reasoning": 0.4, "tool_use": 0.6}
    blended = blend_braineval_dimensions({"reasoning": 0.8}, dims)
    assert blended["reasoning"] == pytest.approx(0.6)
    assert blended["tool_use"] == pytest.approx(0.6)
    off = SimpleNamespace(cognition=SimpleNamespace(
        braineval_feed_weight=0))
    assert blend_braineval_dimensions(
        {"reasoning": 0.8}, dims, settings=off) == {"reasoning": 0.8}

    class FakeScheduler:
        jobs = []

        def list_jobs(self):
            return []

        def add(self, name, spec, kind, payload, routine=False):
            return {"name": name, "spec": spec, "payload": payload}

        def remove(self, job_id):
            pass

    job = ensure_braineval_job(FakeScheduler())
    assert job["spec"] == "every 168h"
    assert job["payload"]["args"] == {"action": "braineval_feed"}


def test_congestion_fanout_and_logistics(ctx):
    from nomorals.planning.commerce_logistics import enrich_plan_steps
    from nomorals.planning.congestion import (
        ContentionMonitor, fanout_plan, guarded_fanout)

    monitor = ContentionMonitor(in_memory=True)
    monitor.register("ep1", kind="endpoint", capacity=4)
    plan = fanout_plan(monitor, ["ep1"], agents_waiting=2)
    assert plan["resources"]["ep1"]["target"] == "ep1"
    results = guarded_fanout(monitor, "ep1",
                             [lambda: 1, lambda: 2, lambda: 3])
    assert [r["value"] for r in results] == [1, 2, 3]
    assert all(r["ok"] for r in results)

    steps = [{"name": "pack boxes"}, {"name": "ship the order",
                                       "weight_kg": 2.0}]
    enriched = enrich_plan_steps(steps)
    assert len(enriched) == 3
    assert enriched[2]["kind"] == "logistics"
    assert enriched[2]["cost_minor"] > 0
    assert len(steps) == 2  # input untouched


def test_representation_record_all_routing(ctx, tmp_path):
    from nomorals.cognition.representation import log_representation_action
    settings = SimpleNamespace(home_path=tmp_path)
    action_id = log_representation_action(
        "message", "told Ada the plan", settings=settings,
        outcome="success",
        metadata={"action_class": "message", "counterparty": "Ada"})
    assert action_id


def test_cli_cognition_and_agency(ctx, capsys):
    import argparse

    from nomorals.cmdline.commands.agency import _cmd_agency
    from nomorals.cmdline.commands.cognition import _cmd_cognition
    args = argparse.Namespace(action="proposals", limit="",
                              task_kind="", candidates="",
                              approve="", json=False)
    assert _cmd_cognition(args, ctx) == 0
    out = capsys.readouterr().out
    assert "Failure-loop proposals" in out
    args = argparse.Namespace(action="status", json=False)
    assert _cmd_agency(args, ctx) == 0
    assert "agency" in capsys.readouterr().out


def test_parser_registers_cognition_agency():
    from nomorals.cmdline.parser import _parser
    parser = _parser()
    args = parser.parse_args(["cognition", "failures"])
    assert args.action == "failures"
    args = parser.parse_args(["agency", "views"])
    assert args.action == "views"
