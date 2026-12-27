"""Agents+cognition standalone round (chunk 2) pins.

Expansion no longer starved, organ-bus drainers route brain/
scheduler events, presence surfaces deliver, the cognitive
off-switch binds, why entries are emitted, the budget gate binds,
and ``nm why run`` refuses handler-less missions.
"""

from __future__ import annotations

import time
from types import SimpleNamespace

from nomorals import organs
from nomorals.storage.db import Database


def _ctx(tmp_path, db=None):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    settings = SimpleNamespace(
        home=str(home), workspace_dir=str(tmp_path),
        autonomy=SimpleNamespace(enabled=True))
    return SimpleNamespace(
        settings=settings, extras={},
        db=db if db is not None else Database(":memory:"))


# ── 1. expansion not starved ─────────────────────────────────────────

def test_expansion_runs_after_normal_seeded_boot_shift(tmp_path):
    from nomorals.agency.expansion import ExpansionSystems
    from nomorals.agency.systems import ActiveSystems

    db = Database(":memory:")
    core = ActiveSystems(db=db)
    core.seed_initiatives()          # normal seeded boot
    shift = core.work_shift(
        max_turns=ActiveSystems.core_shift_allowance(None))
    assert shift["cycle"]["turns"] > 0

    expansion = ExpansionSystems(db=db, registry_collect=lambda: [])
    expansion.seed_initiatives()
    result = expansion.run_cycle(
        max_turns=ActiveSystems.expansion_shift_allowance(None))
    assert result["turns"] > 0
    assert "sourcehealth" in result["ran"]


def test_allowances_separate_and_configurable(monkeypatch):
    from nomorals.agency.systems import ActiveSystems

    assert ActiveSystems.core_shift_allowance(None) == 22
    assert ActiveSystems.expansion_shift_allowance(None) == 0
    monkeypatch.setenv("NM_AUTONOMY_AGENCY_EXPANSION_SHIFT_TURNS", "5")
    assert ActiveSystems.expansion_shift_allowance(None) == 5
    settings = SimpleNamespace(autonomy=SimpleNamespace(
        agency_core_shift_turns=0))
    assert ActiveSystems.core_shift_allowance(settings) == 0


# ── 2. organ-bus drainers ────────────────────────────────────────────

def test_drainer_routes_gap_to_weakness_proposal(tmp_path):
    from nomorals.autonomy.weakness import ensure_schema
    from nomorals.tools.autonomy import drain_organ_bus

    db = Database(":memory:")
    ensure_schema(db)
    db.execute(
        "INSERT INTO weaknesses (id, kind, subject, status) "
        "VALUES ('w1', 'tool_failure', 'flaky', 'researching')")
    organs.emit(db, "research", "brain", "gap.answered", {
        "question": "why flaky?", "synthesis": "the fix is X",
        "weakness_id": "w1"})
    report = drain_organ_bus(_ctx(tmp_path, db), db=db)
    assert report["brain"] == 1
    assert report["routes"].get("weakness.record_proposal") == 1
    row = db.query_one(
        "SELECT status, proposal FROM weaknesses WHERE id='w1'")
    assert row["status"] == "proposed"
    assert row["proposal"] == "the fix is X"
    assert organs.pending_count(db, "brain") == 0
    # idempotent: second drain delivers nothing again
    assert drain_organ_bus(_ctx(tmp_path, db), db=db)["brain"] == 0


def test_drainer_routes_sandbox_build_to_upgrade_queue(tmp_path):
    from nomorals.tools.autonomy import drain_organ_bus

    db = Database(":memory:")
    organs.emit(db, "autonomy.weakness", "scheduler",
                "weakness.sandbox_build", {
                    "weakness_id": "w9", "kind": "tool_failure",
                    "subject": "flaky tool",
                    "proposal": "add retry with backoff to the tool",
                    "sandbox": True})
    report = drain_organ_bus(_ctx(tmp_path, db), db=db)
    assert report["scheduler"] == 1
    assert report["routes"].get("upgrade_queue") == 1
    rows = db.query("SELECT title, status FROM upgrade_proposals")
    assert len(rows) == 1 and rows[0]["status"] == "proposed"
    assert organs.pending_count(db, "scheduler") == 0


def test_persisted_bus_backend_behind_organs_api(tmp_path,
                                                 monkeypatch):
    path = tmp_path / "bus.jsonl"
    monkeypatch.setenv("NM_ORGAN_BUS_MODE", "persisted")
    monkeypatch.setenv("NM_ORGAN_BUS_PATH", str(path))
    db = Database(":memory:")
    organs.emit(db, "research", "brain", "gap.answered",
                {"question": "q", "synthesis": "a"})
    assert organs.pending_count(db, "brain") == 1
    events = organs.drain(db, "brain")
    assert len(events) == 1 and events[0]["kind"] == "gap.answered"
    assert organs.drain(db, "brain") == []


def test_ensure_organ_bus_drain_job_idempotent():
    from nomorals.tools.autonomy import ensure_organ_bus_drain_job

    class Sched:
        def __init__(self):
            self.jobs = []

        def list_jobs(self):
            return list(self.jobs)

        def add(self, name, spec, kind, payload, **kw):
            job = {"id": str(len(self.jobs)), "name": name,
                   "spec": spec, "payload": payload}
            self.jobs.append(job)
            return job

        def remove(self, job_id):
            self.jobs = [j for j in self.jobs if j["id"] != job_id]

    sched = Sched()
    ensure_organ_bus_drain_job(sched)
    ensure_organ_bus_drain_job(sched)
    assert len(sched.jobs) == 1
    assert sched.jobs[0]["payload"]["tool"] == "__organ_bus_drain__"


# ── 3. presence delivery ─────────────────────────────────────────────

def test_presence_surface_delivers_and_feedback(tmp_path):
    from nomorals.autonomy.presence import (
        deliver_pending_surfaces,
        feedback_from_reaction,
        pending_surfaces,
        surface,
    )

    db = Database(":memory:")
    ctx = _ctx(tmp_path, db)
    res = surface(db, "rising_interest", "You're into X",
                  "detail", force=True, context=ctx)
    assert res["ok"]
    assert len(pending_surfaces(db)) == 1
    sent = []
    out = deliver_pending_surfaces(
        db, notify_fn=lambda k, t, b: sent.append((k, t)) or True,
        context=ctx, force=True)
    assert out["delivered"] == 1 and sent
    assert pending_surfaces(db) == []
    fb = feedback_from_reaction(db, res["surface_id"], "👍")
    assert fb["ok"] and fb["reaction"] == "engaged"


# ── 4. cognitive off-switch ──────────────────────────────────────────

def test_cognitive_tick_noops_when_dial_off(tmp_path):
    from nomorals.agents.cognition import (
        CognitiveLoop,
        ensure_cognitive_loop_job,
        set_autonomy_enabled,
    )

    ctx = _ctx(tmp_path)
    ctx.db.migrate()
    set_autonomy_enabled(ctx, False)
    summary = CognitiveLoop(ctx).tick()
    assert summary["skipped"] is True
    assert "off" in summary["reason"]
    assert summary["stages"] == {}

    class Sched:
        def __init__(self):
            self.jobs = []

        def list_jobs(self):
            return list(self.jobs)

        def add(self, name, spec, kind, payload, **kw):
            job = {"id": "1", "name": name, "spec": spec}
            self.jobs.append(job)
            return job

    sched = Sched()
    assert ensure_cognitive_loop_job(ctx, sched) is None
    set_autonomy_enabled(ctx, True)
    assert ensure_cognitive_loop_job(ctx, sched) is not None
    assert ensure_cognitive_loop_job(ctx, sched) is not None
    assert len(sched.jobs) == 1  # idempotent


# ── 5/6. why entries + budget gate + preemption ─────────────────────

def test_why_entries_for_surface_and_cognitive_tick(tmp_path):
    from nomorals.agents.cognition import CognitiveLoop
    from nomorals.autonomy.presence import surface
    from nomorals.autonomy.why import why_store_for

    ctx = _ctx(tmp_path)
    ctx.db.migrate()
    ctx.settings.autonomy = SimpleNamespace(
        enabled=True, tick_goals=False, tick_improvement=False,
        tick_train=False, tick_watchers=False)
    db = Database(":memory:")
    surface(db, "k", "title", force=True, context=ctx)
    CognitiveLoop(ctx).tick()
    kinds = [r["what_fired"]
             for r in why_store_for(ctx).recent(limit=10)]
    assert any(k.startswith("presence-surface:") for k in kinds)
    assert "cognitive-tick" in kinds


def test_budget_gate_binds_and_preemption_logged(tmp_path):
    from nomorals.autonomy.budget import BudgetGovernor
    from nomorals.autonomy.preemption import PreemptionLog
    from nomorals.autonomy.unified import UnifiedScheduler

    budget = BudgetGovernor(daily_seconds_ceiling=0.001)
    budget.track_spend("storage", seconds=10)
    assert budget.check("storage")["allowed"] is False

    preemption = PreemptionLog()
    sched = UnifiedScheduler(tmp_path / "q.json", budget=budget,
                             preemption=preemption)
    ran = []
    sched.register_organ_tick(
        "wal", lambda: ran.append(1), 60, priority="scheduled",
        organ="storage", start_now=time.time() - 120)
    results = sched.run_due()
    assert results[0]["status"] == "deferred"
    assert ran == []
    assert len(preemption) == 1
    assert preemption.entries()[0]["victim"] == "organ-tick:wal"


def test_unified_track_spend_called_from_firings(tmp_path):
    from nomorals.autonomy.budget import BudgetGovernor
    from nomorals.autonomy.unified import UnifiedScheduler

    budget = BudgetGovernor()
    sched = UnifiedScheduler(tmp_path / "q.json", budget=budget)
    sched.register_organ_tick(
        "t", lambda: {"tokens": 5, "calls": 1}, 60,
        priority="ambient", organ="research",
        start_now=time.time() - 120)
    assert sched.run_due()[0]["status"] == "ok"
    assert budget.spent("research")["tokens"] == 5


def test_handler_less_mission_never_marked_done(tmp_path):
    from nomorals.autonomy.unified import UnifiedScheduler

    sched = UnifiedScheduler(tmp_path / "q.json")
    mid = sched.schedule_mission({
        "goal": "nudge", "name": "nudge",
        "plan": [{"name": "notify_owner",
                  "handler": "notify_owner"}],
        "due_at": time.time() - 1})
    assert sched.missing_handlers() == {mid: ["notify_owner"]}
    results = sched.run_due()
    assert results[0]["status"] == "deferred"
    assert sched.get_mission(mid)["status"] == "pending"


def test_nm_why_run_refuses_handler_less(tmp_path, capsys):
    from argparse import Namespace

    from nomorals.autonomy.wiring import build_stack
    from nomorals.cmdline.commands.why import _cmd_why

    home = tmp_path / "home"
    stack = build_stack(home)
    stack.scheduler.schedule_mission({
        "goal": "nudge", "name": "nudge",
        "plan": [{"name": "notify_owner",
                  "handler": "notify_owner"}],
        "due_at": time.time() - 1})
    ctx = SimpleNamespace(
        settings=SimpleNamespace(home=str(home)), extras={})
    code = _cmd_why(Namespace(firing=["run"], json=False), ctx)
    assert code == 2
    assert "refusing" in capsys.readouterr().out
    # mission still pending, not done
    stack2 = build_stack(home)
    assert stack2.scheduler.pending_missions()


def test_commitment_producer_uses_stack_schedule(tmp_path):
    from nomorals.autonomy.missions import produce_commitment_missions
    from nomorals.autonomy.wiring import build_stack

    stack = build_stack(tmp_path / "home")
    commitment = SimpleNamespace(id="c1", what="call mum",
                                 promisee="", deadline=None)
    ledger = SimpleNamespace(
        due_soon=lambda within, ts: [commitment])
    produced = produce_commitment_missions(stack, ledger)
    assert len(produced) == 1
    # usage recorded via stack.schedule_mission
    assert stack.usage.pending()


def test_autonomy_agent_set_mode_suggest_restarts():
    from nomorals.agents.autonomy import (
        DEFAULT_MAX_DM_PER_DAY,
        DEFAULT_MAX_GROUP_PER_DAY,
        AutonomyAgent,
    )

    assert (DEFAULT_MAX_DM_PER_DAY, DEFAULT_MAX_GROUP_PER_DAY) == (10, 5)
    agent = AutonomyAgent.__new__(AutonomyAgent)
    agent.mode = "off"
    agent._thread = None
    started = []
    agent.start = lambda: started.append(True) or True
    agent.stop = lambda: None
    assert agent.set_mode("suggest")["ok"]
    assert started == [True]
