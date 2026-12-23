"""Wave 17 planners convergence: ONE verdict, canonical TaskGraph.

Proves: every producer emits the same shape; missions execute on
the core TaskGraph; reverse shadow merged into canonical truth with
migration; agency chooser above missions; parallel independent
steps, per-mission ordered settlement, owner lane / no starvation;
true-label failures; learning on success and failure.
"""
from __future__ import annotations

import asyncio
import threading
import time
from types import SimpleNamespace

import pytest

from nomorals.planning.verdict import (
    FAILURE_LABELS,
    PlanVerdict,
    apply_owner_override,
    execute_verdict,
    verdict_from_steps,
)

VERDICT_KEYS = {"schema", "status", "steps", "deps", "criteria",
                "evidence", "failure_labels", "owner_override",
                "goal", "producer", "levels"}


def _assert_verdict_shape(data):
    assert VERDICT_KEYS <= set(data), data.keys()
    assert data["schema"] == "plan-verdict/1"
    for step in data["steps"]:
        assert {"id", "name", "depends_on", "criteria", "evidence",
                "status", "failure_label"} <= set(step)
    for label in data["failure_labels"]:
        assert label["label"] in FAILURE_LABELS


# ── verdict core ─────────────────────────────────────────────────

def test_verdict_shape_and_levels():
    v = verdict_from_steps("test", "goal", [
        {"id": "a", "name": "a", "criteria": "a done"},
        {"id": "b", "name": "b"},
        {"id": "c", "name": "c", "depends_on": ["a", "b"]}])
    _assert_verdict_shape(v.to_dict())
    assert v.status == "ready"
    assert v.levels() == [["a", "b"], ["c"]]
    assert v.deps == {"a": [], "b": [], "c": ["a", "b"]}
    graph = v.to_task_graph()
    assert graph.get("c").deps == ["a", "b"]  # task id == step id


def test_invalid_verdict_true_labels():
    cycle = verdict_from_steps("t", "g", [
        {"id": "x", "depends_on": ["y"]},
        {"id": "y", "depends_on": ["x"]}])
    assert cycle.status == "invalid"
    assert cycle.failure_labels[0].label == "dependency_cycle"
    unknown = verdict_from_steps("t", "g", [
        {"id": "x", "depends_on": ["ghost"]}])
    assert unknown.status == "invalid"
    assert unknown.failure_labels[0].label == "unknown_dependency"
    empty = verdict_from_steps("t", "g", [])
    assert empty.failure_labels[0].label == "empty_plan"
    degraded = verdict_from_steps(
        "t", "g", [{"id": "a"}], plan_error="no model — template")
    assert degraded.status == "degraded"
    assert degraded.failure_labels[0].label == "degraded_producer"


def test_owner_override_force_waive_cancel_but_not_cycle():
    v = verdict_from_steps("t", "g", [
        {"id": "a", "depends_on": ["ghost"],
         "criteria": [{"name": "c", "spec": {}, "required": True}]}])
    apply_owner_override(v, {"action": "force", "reason": "ship it"})
    assert v.status == "ready"
    assert v.step("a").depends_on == []
    assert v.owner_override["action"] == "force"
    apply_owner_override(v, {"action": "waive_criteria"})
    assert v.step("a").criteria[0]["required"] is False
    cycle = verdict_from_steps("t", "g", [
        {"id": "x", "depends_on": ["y"]},
        {"id": "y", "depends_on": ["x"]}])
    apply_owner_override(cycle, {"action": "force"})
    assert cycle.status == "invalid"  # physics, not policy
    cancelled = verdict_from_steps("t", "g", [{"id": "a"}])
    apply_owner_override(cancelled, {"action": "cancel"})
    out = execute_verdict(cancelled, lambda s: 1)
    assert not out["ok"] and cancelled.status == "cancelled"


def test_parallel_independent_steps_timing():
    # Warm the shared farm (first lease spawns it) so the timing
    # measures scheduling, not process startup.
    execute_verdict(verdict_from_steps("warm", "g", [{"id": "w"}]),
                    lambda s: 1, learn=False)
    steps = [{"id": f"s{i}", "name": f"s{i}"} for i in range(8)]
    v = verdict_from_steps("t", "g", steps)
    started = time.perf_counter()
    out = execute_verdict(
        v, lambda s: (time.sleep(0.1), s.id)[1], max_parallel=8)
    elapsed = time.perf_counter() - started
    assert out["ok"] and v.status == "done"
    assert elapsed < 0.6, f"8x0.1s parallel took {elapsed:.2f}s (serial 0.8)"


def test_dependency_order_and_ordered_settlement():
    v = verdict_from_steps("t", "g", [
        {"id": "slow", "name": "slow"},
        {"id": "fast", "name": "fast"},
        {"id": "join", "name": "join", "depends_on": ["slow", "fast"]}])
    events = []
    lock = threading.Lock()

    def handler(step):
        with lock:
            events.append(("start", step.id))
        time.sleep(0.15 if step.id == "slow" else 0.01)
        with lock:
            events.append(("end", step.id))
        return step.id

    settled = []
    out = execute_verdict(v, handler, max_parallel=4,
                          on_settle=lambda s, val: settled.append(s.id))
    assert out["ok"]
    # join never starts before both deps end (per-mission ordering)
    assert events.index(("start", "join")) > events.index(("end", "slow"))
    assert events.index(("start", "join")) > events.index(("end", "fast"))
    seqs = [v.step(s).evidence["settle_seq"] for s in settled]
    assert seqs == sorted(seqs) and len(set(seqs)) == 3


def test_failure_labels_dependency_and_alternative():
    v = verdict_from_steps("t", "g", [
        {"id": "a", "name": "a", "alternatives": ["a2"]},
        {"id": "a2", "name": "a2"},
        {"id": "b", "name": "b", "depends_on": ["a"]}])
    out = execute_verdict(
        v, lambda s: (_ for _ in ()).throw(RuntimeError("down"))
        if s.id == "a" else s.id)
    assert out["ok"] and out["reroutes"]
    assert v.step("a").evidence["satisfied_via"] == "a2"

    v2 = verdict_from_steps("t", "g", [
        {"id": "a", "name": "a"},
        {"id": "b", "name": "b", "depends_on": ["a"]}])
    out2 = execute_verdict(
        v2, lambda s: {"ok": False, "error": "verification failed",
                       "failure_label": "verification_failed"})
    assert not out2["ok"]
    assert v2.step("a").failure_label == "verification_failed"
    assert v2.step("b").status == "skipped"
    assert v2.step("b").failure_label == "dependency_failed"


def test_owner_lane_not_starved_by_background():
    # Saturate background lanes, then an owner step must still run
    # promptly on the reserved lane.
    from nomorals.core.lanes import BACKGROUND, PriorityLaneExecutor
    pool = PriorityLaneExecutor(workers=2, interactive_reserve=1,
                                department="missions")
    gate = threading.Event()
    try:
        blockers = [pool.submit(lambda: gate.wait(5),
                                priority=BACKGROUND, label=f"bg{i}")
                    for i in range(6)]
        time.sleep(0.2)
        v = verdict_from_steps("t", "owner goal", [
            {"id": "own", "name": "own", "owner": True}])
        started = time.perf_counter()
        out = execute_verdict(v, lambda s: "owner-done",
                              max_parallel=2, department="missions")
        elapsed = time.perf_counter() - started
        assert out["ok"] and elapsed < 1.0, elapsed
    finally:
        gate.set()
        pool.shutdown(wait=True)


def test_learning_records_success_and_failure(monkeypatch):
    import nomorals.planning.department as dept
    seen = []
    monkeypatch.setattr(
        dept, "record_planning_outcome",
        lambda action, success, **kw: seen.append((action, success, kw)))
    ok_v = verdict_from_steps("learn-test", "g", [{"id": "a"}])
    execute_verdict(ok_v, lambda s: 1)
    bad_v = verdict_from_steps("learn-test", "g", [{"id": "a"}])
    execute_verdict(bad_v, lambda s: {"ok": False, "error": "boom"})
    assert seen[0][1] is True
    assert seen[1][1] is False and seen[1][2]["status"] == "errored"


# ── producers emit ONE shape ─────────────────────────────────────

def test_orchestrator_producer_verdict():
    from nomorals.agents.orchestrator import (
        MasterOrchestrator, OrchestratorPlan, OrchestratorPlanStep)
    plan = OrchestratorPlan(goal="g", steps=[
        OrchestratorPlanStep(name="a", goal="do a", role="research"),
        OrchestratorPlanStep(name="b", goal="do b", role="coding",
                             depends_on=["a"])])
    verdict = plan.produce_verdict()
    _assert_verdict_shape(verdict.to_dict())
    assert verdict.producer == "orchestrator"
    graph = plan.as_task_graph()
    assert graph.get("b").deps == ["a"]
    orch = MasterOrchestrator(SimpleNamespace(router=None))
    degraded = orch.produce_verdict("write a report")
    _assert_verdict_shape(degraded.to_dict())
    assert degraded.status == "degraded"  # no router: labelled


def test_agent_planner_decomposition_verdict():
    from nomorals.agents.planner import AgentPlanner
    planner = AgentPlanner()
    verdict = asyncio.run(planner.decompose("buy shoes"))
    _assert_verdict_shape(verdict.to_dict())
    assert verdict.producer == "agent-planner"
    assert verdict.status == "degraded"  # template, labelled
    result = asyncio.run(planner.execute(
        goal="wait a bit", account="a@b.c"))
    assert result.verdict and result.verdict["schema"] == "plan-verdict/1"


def test_planner_subagent_verdict():
    from nomorals.agents.subagents import PlanInput, Planner
    planner = Planner.__new__(Planner)
    # Minimal init surface the fallback path needs.
    planner.project_root = "."
    planner.max_plan_files = 0
    planner.context = None
    planner._model_json = lambda *a, **k: (None, "no model in test")
    result = planner.run(PlanInput(task="fix the thing"))
    assert result.fallback is True
    _assert_verdict_shape(result.verdict)
    assert result.verdict["status"] == "degraded"
    assert result.verdict["steps"][0]["criteria"]


def test_planning_runner_producer_and_parallel_execution():
    from nomorals.agents.modes import PlanningRunner
    runner = PlanningRunner()
    runner.planner._action_handlers.update(
        {"a": lambda **kw: None, "b": lambda **kw: None})

    def decompose(goal, evidence=None):
        return [
            {"step_id": "s1", "name": "one", "action": "a",
             "parameters": {}, "depends_on": []},
            {"step_id": "s2", "name": "two", "action": "b",
             "parameters": {}, "depends_on": []},
            {"step_id": "s3", "name": "join", "action": "a",
             "parameters": {}, "depends_on": ["s1", "s2"]},
        ]

    verdict = asyncio.run(runner.produce_verdict("g", decompose))
    _assert_verdict_shape(verdict.to_dict())
    assert verdict.producer == "planning-runner"
    assert verdict.levels() == [["s1", "s2"], ["s3"]]

    def execute(step, ctx):
        time.sleep(0.12)
        return step.name

    started = time.perf_counter()
    result = asyncio.run(runner.run(
        "g", decompose=decompose, execute_step=execute))
    elapsed = time.perf_counter() - started
    assert result.success, result.errors
    assert result.verdict["status"] == "done"
    # s1+s2 parallel (0.12) then join (0.12): under serial 0.36
    assert elapsed < 0.34, elapsed


def test_planner_bridge_verdict():
    from nomorals.agents.orchestration.planner_bridge import (
        model_steps_to_plan)
    tools = SimpleNamespace(has=lambda name: name == "search")
    plan = model_steps_to_plan("g", [
        {"name": "look", "goal": "look it up", "tool": "search"},
        {"name": "write", "goal": "write it", "tool": "search",
         "depends_on": ["look"]}], tools)
    assert plan is not None
    _assert_verdict_shape(plan.verdict.to_dict())
    assert plan.verdict.levels() == [["look"], ["write"]]


def test_graph_missions_verdict_and_parallel():
    from nomorals.planning.graph_missions import (
        execute_graph, plan_authoring)
    graph = plan_authoring({"goal": "ship", "tasks": [
        {"id": "a", "label": "a", "action": "a", "depends_on": []},
        {"id": "b", "label": "b", "action": "b", "depends_on": []},
        {"id": "c", "label": "c", "action": "c",
         "depends_on": ["a", "b"]}]})
    verdict = graph.to_verdict()
    _assert_verdict_shape(verdict.to_dict())
    assert verdict.levels() == [["a", "b"], ["c"]]

    def slow(node, ctx):
        time.sleep(0.1)
        return True

    started = time.perf_counter()
    result = execute_graph(graph, {"a": slow, "b": slow, "c": slow})
    elapsed = time.perf_counter() - started
    assert result.ok and result.verdict["status"] == "done"
    assert elapsed < 0.32, elapsed


def test_planning_service_verdict_surface():
    from nomorals.planning.service import (
        PlanningService, handle_planning_command)
    svc = PlanningService()
    data = svc.verdict("ship", [{"id": "a"}, {"id": "b",
                                               "depends_on": ["a"]}])
    _assert_verdict_shape(data)
    text = handle_planning_command(
        "verdict Ship report | collect; draft:collect", svc)
    assert "ready" in text and "collect" in text


# ── missions canonical ───────────────────────────────────────────

def _mission_ctx(tmp_path):
    from nomorals.storage.db import Database
    db = Database(str(tmp_path / "m.db"))
    return SimpleNamespace(db=db, memory=None, settings=None,
                           router=None)


def test_mission_verdict_persisted_and_graph(tmp_path):
    from nomorals.missions import MissionStore
    ctx = _mission_ctx(tmp_path)
    store = MissionStore(ctx.db)
    verdict = verdict_from_steps("test", "goal", [
        {"id": "a", "name": "a", "role": "research"},
        {"id": "b", "name": "b", "role": "coding",
         "depends_on": ["a"]}])
    mission = store.create_new(
        "goal", state={"plan": verdict.mission_plan_entries(),
                       "plan_verdict": verdict.to_dict()})
    loaded = store.get(mission.id)
    assert loaded.plan_verdict().levels() == [["a"], ["b"]]
    assert loaded.task_graph().get("b").deps == ["a"]
    # Legacy mission (plan only) derives + labels its verdict.
    legacy = store.create_new("old goal", state={"plan": [
        {"name": "x", "goal": "x", "role": "research", "kind": "io",
         "depends_on": []}]})
    assert legacy.plan_verdict().producer == "missions-legacy-plan"


def test_mission_runner_dry_run_verdict(tmp_path):
    from nomorals.missions import MissionRunner, MissionStore
    ctx = _mission_ctx(tmp_path)
    runner = MissionRunner(ctx, store=MissionStore(ctx.db),
                           milestones=False, idempotency=None)
    out = runner.dry_run("research something")
    _assert_verdict_shape(out["verdict"])


# ── agency chooser above missions ────────────────────────────────

def test_agency_chooser_launches_canonical_missions(tmp_path):
    from nomorals.agency.department import launch_chosen_missions
    from nomorals.agency.initiatives import Initiative, InitiativeStore
    from nomorals.missions import MissionStore
    from nomorals.storage.db import Database
    db = Database(str(tmp_path / "agency.db"))
    store = InitiativeStore(db)
    now = time.time()
    it = store.create(Initiative(
        outcome="ship the report", objective="report",
        next_action="draft it", benefit=5.0, priority=0.9,
        created_at=now - 3600, updated_at=now - 3600))
    out = launch_chosen_missions(store, db=db, capacity=3, now=now)
    assert out["chosen"] == [it.id]
    assert out["missions"][0]["result"] == "launched"
    mission = MissionStore(db).get(out["missions"][0]["mission_id"])
    assert mission.plan_verdict().producer == "agency-chooser"
    assert mission.metadata["initiative_id"] == it.id
    assert mission.task_graph().get("execute") is not None


def test_agency_planner_adapter_verdict():
    from nomorals.agency.adapters import PlannerAdapter
    from nomorals.planning.graph_missions import (
        execute_graph, plan_authoring)
    adapter = PlannerAdapter(
        graphs=[{"goal": "g", "tasks": [
            {"id": "a", "label": "a", "action": "a",
             "depends_on": []}]}],
        actions={"a": lambda node, ctx: True},
        execute_fn=execute_graph,
        compile_fn=lambda spec: plan_authoring(spec).to_verdict(),
        graph_factory=lambda spec: plan_authoring(spec))
    verdict = adapter.produce_verdict(adapter.pending_graphs()[0])
    _assert_verdict_shape(verdict)
    result = adapter.execute_graph(adapter.pending_graphs()[0])
    assert result["ok"] is True
    assert result["verdict"]["status"] == "done"


# ── reverse missions canonical merge ─────────────────────────────

def test_reverse_shadow_migration_to_canonical(tmp_path):
    from nomorals.agents.reverse.missions import MissionStore as ReStore
    from nomorals.missions import MissionStore
    from nomorals.storage.db import Database
    db = Database(str(tmp_path / "re.db"))
    # Write a legacy shadow mission the old way.
    db.execute("""CREATE TABLE IF NOT EXISTS re_missions (
        mission_id TEXT PRIMARY KEY, question TEXT, targets TEXT,
        status TEXT, plan TEXT, report TEXT, created_at REAL,
        updated_at REAL, closed_at REAL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS re_mission_steps (
        mission_id TEXT, seq INTEGER, rung TEXT, action TEXT,
        target TEXT, detail TEXT, status TEXT, evidence_ids TEXT,
        unknown_ids TEXT, note TEXT, updated_at REAL,
        PRIMARY KEY (mission_id, seq))""")
    db.execute(
        "INSERT INTO re_missions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        ("ms:legacy123", "how does it work?", '["/x/bin"]', "closed",
         '{"intents": ["deep"], "steps": []}', '{"steps_total": 1}',
         1000.0, 1001.0, 1002.0))
    db.execute(
        "INSERT INTO re_mission_steps VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        ("ms:legacy123", 0, "inspect", "inspect", "/x/bin", "{}",
         "done", '["ev1"]', "[]", "elf via light", 1001.0))
    store = ReStore(db)  # open migrates shadow -> canonical
    mission = MissionStore(db).get("ms:legacy123")
    assert mission.status == "done"
    assert mission.state["reverse"]["question"] == "how does it work?"
    assert mission.plan_verdict().producer == "reverse-missions"
    got = store.get("ms:legacy123")
    assert got["status"] == "closed"
    assert store.steps("ms:legacy123")[0]["evidence_ids"] == ["ev1"]
    assert store.counts() == {"closed": 1}


def test_reverse_plan_verdict_deps():
    from nomorals.agents.reverse.missions import plan_steps
    plan = plan_steps("how does it work?", ["/x/a", "/x/b"])
    _assert_verdict_shape(plan["verdict"])
    levels = plan["verdict"]["levels"]
    # Provision (if planned) is level 0; the two independent
    # targets inspect in the SAME level after it (parallel).
    inspect_level = next(lvl for lvl in levels if len(lvl) >= 2)
    assert len(inspect_level) == 2
