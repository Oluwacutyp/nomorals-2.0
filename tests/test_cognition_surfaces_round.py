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


@pytest.fixture()
def _clean_ticks():
    """Snapshot + restore the cognition tick registry (slice 139):
    registration is process-global, so a test that wires a tick
    must not leak it into the unwired-path tests."""
    from nomorals.cognition.surfaces import (
        register_cognition_tick,
        registered_cognition_ticks,
        unregister_cognition_tick,
    )
    before = registered_cognition_ticks()
    yield
    for name in registered_cognition_ticks():
        unregister_cognition_tick(name)
    for name, fn in before.items():
        register_cognition_tick(name, fn)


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


def test_proposal_approve_flow(ctx, _clean_ticks):
    # Slice 139: the upgrade-queue tick is registered at boot in
    # production; the test wires the real organ the same way.
    from nomorals.agents.upgrade_queue import UpgradeQueue
    from nomorals.cognition.surfaces import cognition_action, register_cognition_tick
    register_cognition_tick("upgrade_queue", UpgradeQueue)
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


def test_cognition_tick_registry_validation(_clean_ticks):
    """Slice 139: the registry rejects unknown names and
    non-callables, and register/unregister round-trip."""
    from nomorals.cognition.surfaces import (
        COGNITION_TICK_NAMES,
        cognition_tick,
        register_cognition_tick,
        registered_cognition_ticks,
        unregister_cognition_tick,
    )

    assert COGNITION_TICK_NAMES == (
        "upgrade_queue", "weakness_approve", "golden_run",
        "mission_health", "braineval_feed")
    assert registered_cognition_ticks() == {}
    with pytest.raises(ValueError, match="unknown cognition tick"):
        register_cognition_tick("nope", lambda: None)
    with pytest.raises(TypeError, match="not callable"):
        register_cognition_tick("golden_run", "not-a-callable")

    def stub(*args, **kwargs):
        return {"ok": True}

    assert register_cognition_tick("golden_run", stub) is None
    assert cognition_tick("golden_run") is stub
    assert registered_cognition_ticks() == {"golden_run": stub}

    def stub2(*args, **kwargs):
        return {"ok": False}

    assert register_cognition_tick("golden_run", stub2) is stub
    assert cognition_tick("golden_run") is stub2
    assert unregister_cognition_tick("golden_run") is stub2
    assert cognition_tick("golden_run") is None
    assert unregister_cognition_tick("golden_run") is None


def test_cognition_ticks_registered_and_unwired(ctx, _clean_ticks):
    """Slice 139: the five L5 ticks reach the L3 engine through the
    registry (boot wiring) or per-call injection — and an unwired
    tick reports honestly instead of faking a run."""
    from nomorals.cognition.surfaces import _hand_off_fix, cognition_action, register_cognition_tick

    seen: dict[str, object] = {}
    calls: dict[str, int] = {"golden": 0}

    class StubQueue:
        def __init__(self, context):
            seen["queue_context"] = context

        def propose(self, **kw):
            seen["propose_kw"] = kw
            return "stub-ticket-1"

    def stub_weakness(db, weakness_id, *, context=None):
        seen["weakness"] = (db, weakness_id, context)
        return {"ok": True, "text": "stub weakness approved"}

    def stub_golden(*, context=None, db=None, settings=None):
        calls["golden"] += 1
        seen["golden"] = (context, db, settings)
        return {"ok": True, "text": "stub golden ran"}

    def stub_health(*, context=None, db=None, settings=None):
        seen["health"] = (context, db, settings)
        return {"ok": True, "text": "stub health ok"}

    def stub_feed(*, context=None, settings=None):
        seen["feed"] = (context, settings)
        return {"ok": True, "text": "stub feed ok"}

    # Unwired first: every tick reports honestly, nothing is faked.
    for action in ("weakness_approve", "golden_run", "mission_health",
                   "braineval_feed"):
        result = cognition_action(action, context=ctx, weakness_id="w1")
        assert not result["ok"], (action, result)
        assert "not wired" in result["error"], result
        assert "regressed" not in result.get("data", {})
    handoff = _hand_off_fix(ctx, {"fix_kind": "fix", "task_kind": "chat",
                                  "error_signature": "TimeoutError",
                                  "cluster_key": "chat::TimeoutError",
                                  "count": 1})
    assert handoff["handed_off"] is False
    assert "not wired" in handoff["reason"]

    # Registered: the stubs run and their results flow through.
    register_cognition_tick("upgrade_queue", StubQueue)
    register_cognition_tick("weakness_approve", stub_weakness)
    register_cognition_tick("golden_run", stub_golden)
    register_cognition_tick("mission_health", stub_health)
    register_cognition_tick("braineval_feed", stub_feed)

    out = cognition_action("weakness_approve", context=ctx,
                           weakness_id="w1")
    assert out["ok"] and out["text"] == "stub weakness approved"
    assert seen["weakness"][1] == "w1"
    assert seen["weakness"][2] is ctx
    out = cognition_action("golden_run", context=ctx)
    assert out["ok"] and out["text"] == "stub golden ran"
    assert seen["golden"][0] is ctx
    out = cognition_action("mission_health", context=ctx)
    assert out["ok"] and out["text"] == "stub health ok"
    out = cognition_action("braineval_feed", context=ctx)
    assert out["ok"] and out["text"] == "stub feed ok"

    # The registered queue hands the approved fix off.
    approved = cognition_action("proposal_approve", context=ctx, index=1)
    assert approved["ok"], approved
    assert approved["handed_off"]
    assert approved["upgrade_ticket"] == "stub-ticket-1"
    assert seen["queue_context"] is ctx
    assert seen["propose_kw"]["source"] == "failure_loop"

    # Per-call ticks beat the registry: a different stub runs and
    # the registered one is not called again.
    def stub_golden2(*, context=None, db=None, settings=None):
        return {"ok": True, "text": "override golden"}

    out = cognition_action("golden_run", context=ctx,
                           ticks={"golden_run": stub_golden2})
    assert out["text"] == "override golden"
    assert calls["golden"] == 1


def test_runtime_cognition_injects_ticks(ctx, monkeypatch):
    """Slice 139: the L5 runtime passes the tick organs into the L3
    engine (the slice-112 frame= shape) — the chat path works at
    both runtime construction sites with no boot dependency."""
    import nomorals.agents.improvement as improvement_mod
    import nomorals.agents.upgrade_queue as queue_mod
    from nomorals.agents.partner.runtime_cognition import RuntimeCognitionMixin
    from nomorals.autonomy import weakness as weakness_mod
    from nomorals.missions import golden as golden_mod

    seen: dict[str, object] = {}

    def stub_weakness(db, weakness_id, *, context=None):
        seen["weakness"] = weakness_id
        return {"ok": True, "text": "stub weakness via runtime"}

    def stub_golden(*, context=None, db=None, settings=None):
        seen["golden"] = True
        return {"ok": True, "text": "stub golden via runtime"}

    def stub_health(*, context=None, db=None, settings=None):
        seen["health"] = True
        return {"ok": True, "text": "stub health via runtime"}

    def stub_feed(*, context=None, settings=None):
        seen["feed"] = True
        return {"ok": True, "text": "stub feed via runtime"}

    class StubQueue:
        def __init__(self, context):
            pass

        def propose(self, **kw):
            return "stub-ticket-runtime"

    monkeypatch.setattr(weakness_mod, "weakness_approve", stub_weakness)
    monkeypatch.setattr(golden_mod, "run_golden_suite", stub_golden)
    monkeypatch.setattr(golden_mod, "mission_health_tick", stub_health)
    monkeypatch.setattr(improvement_mod, "braineval_feed_tick", stub_feed)
    monkeypatch.setattr(queue_mod, "UpgradeQueue", StubQueue)

    class FakeRuntime(RuntimeCognitionMixin):
        context = ctx
        _scheduler = None
        _agency = None

    rt = FakeRuntime()
    reply = rt._control_cognition("weakness approve w1")
    assert "stub weakness via runtime" in reply
    assert seen["weakness"] == "w1"
    reply = rt._control_cognition("golden_run")
    assert "stub golden via runtime" in reply
    reply = rt._control_cognition("mission_health")
    assert "stub health via runtime" in reply
    reply = rt._control_cognition("braineval_feed")
    assert "stub feed via runtime" in reply
    reply = rt._control_cognition("proposals approve 1")
    assert "stub-ticket-runtime" in reply


def test_cli_cognition_injects_ticks(ctx, monkeypatch, capsys):
    """Slice 139: ``nm cognition`` passes the tick organs into the
    L3 engine — the CLI process wires its own ticks."""
    import argparse

    import nomorals.agents.upgrade_queue as queue_mod
    from nomorals.cmdline.commands.cognition import _cmd_cognition
    from nomorals.missions import golden as golden_mod

    def stub_golden(*, context=None, db=None, settings=None):
        return {"ok": True, "text": "stub golden via cli"}

    class StubQueue:
        def __init__(self, context):
            pass

        def propose(self, **kw):
            return "stub-ticket-cli"

    monkeypatch.setattr(golden_mod, "run_golden_suite", stub_golden)
    monkeypatch.setattr(queue_mod, "UpgradeQueue", StubQueue)

    args = argparse.Namespace(action="golden_run", limit="",
                              task_kind="", candidates="",
                              approve="", json=False)
    assert _cmd_cognition(args, ctx) == 0
    assert "stub golden via cli" in capsys.readouterr().out

    args = argparse.Namespace(action="proposals", limit="",
                              task_kind="", candidates="",
                              approve="1", json=False)
    assert _cmd_cognition(args, ctx) == 0
    assert "stub-ticket-cli" in capsys.readouterr().out


def test_failure_loop_autonomous_handoff_unwired_is_noted(
        ctx, monkeypatch, _clean_ticks):
    """Slice 139: the autonomous handoff through an unwired registry
    is recorded on the KB — a dropped tick is visible, never
    silent."""
    from nomorals.cognition.failure_kb import FailureKB
    from nomorals.cognition.failure_loop import run_failure_loop_once

    monkeypatch.setenv("NM_FAILURE_LOOP_APPLY_MODE", "autonomous")
    out = run_failure_loop_once(ctx.db, context=ctx)
    assert out["mode"] == "autonomous"
    assert out["proposals"] and out["proposals"][0]["applied"] is True
    clusters = FailureKB(db=ctx.db).triage(limit=50)
    notes = [n.get("note_text", "")
             for c in clusters for n in c.get("notes", [])]
    assert any("handoff failed" in n and "not wired" in n
               for n in notes), notes
