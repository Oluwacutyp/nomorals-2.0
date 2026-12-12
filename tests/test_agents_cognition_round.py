"""Agents+cognition standalone round, chunk 1 probes.

Pins the census fixes: owner grant (context mode), roster subagents
wired to a real router/root, orchestrator role resolution +
no-handler-as-failure, configurable caps with unlimited defaults,
small-model-per-role routing, subagent_team exposure, abstention
feedback recording, and the new config knobs.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from nomorals.core.config import Settings, load_settings
from nomorals.core.policy import Capability, CapabilitySet, Policy
from nomorals.llm.base import LLMResponse
from nomorals.tools.registry import ToolRegistry


class FakeLLM:
    """Scripted model: canned responses in order, kwargs recorded."""

    def __init__(self, texts):
        self.texts = list(texts)
        self.calls = []
        self.seen_messages = []

    def chat(self, messages, params=None, **kw):
        self.calls.append(kw)
        self.seen_messages.append(messages)
        text = self.texts[min(len(self.calls) - 1, len(self.texts) - 1)]
        return LLMResponse(text=text, model="fake")


def _ctx(settings=None, router=None, capabilities=None, tmp=None):
    settings = settings or Settings()
    if tmp is not None:
        settings.home = str(tmp)
    ctx = SimpleNamespace(
        settings=settings,
        router=router,
        capabilities=(capabilities if capabilities is not None
                      else CapabilitySet.all()),
        policy=Policy(default_grant=CapabilitySet.all()),
        db=None, blackboard=None, executor=None, extras={},
    )
    ctx.emit = lambda *a, **k: None
    return ctx


def _capability_registry(ctx):
    reg = ToolRegistry(ctx)
    reg.register("probe_read", lambda: "probe-ok",
                 description="capability-bearing probe tool",
                 capability=Capability.FS_READ, parameters={})
    ctx.tools = reg
    return reg


# ── 1. owner grant ────────────────────────────────────────────────────

def test_default_grant_mode_is_context():
    assert Settings().tools.registry_default_grant == "context"
    assert "context" in ToolRegistry.DEFAULT_GRANT_MODES
    for mode in ("none", "all", "explicit", "context"):
        assert mode in ToolRegistry.DEFAULT_GRANT_MODES


def test_owner_loop_capability_tool_under_default_settings():
    """Probe: owner brain loop + scripted FakeLLM + capability-bearing
    tool under DEFAULT settings succeeds (was: Devon denied herself)."""
    from nomorals.agents.partner.tool_loop import ToolCallingLoop

    ctx = _ctx()
    reg = _capability_registry(ctx)
    assert reg.default_grant_mode == "context"
    llm = FakeLLM([
        '```tool\n{"tool": "probe_read", "args": {}}\n```',
        "The probe said probe-ok.",
    ])
    loop = ToolCallingLoop(llm, reg)
    # capabilities=None: the old owner path. Context grant must apply.
    result = loop.run("read the probe", actor="owner", capabilities=None)
    assert result.ok, result.error
    assert result.tools_used == ["probe_read"]
    obs = " ".join(m.content for m in llm.seen_messages[1])
    assert "probe-ok" in obs
    assert "denied" not in obs.lower()


def test_brain_owner_passes_context_capabilities():
    """generate_with_tools passes the context grant explicitly."""
    from nomorals.agents.partner.brain import PartnerBrain
    from nomorals.agents.partner.tool_loop import ToolCallingLoop
    from nomorals.social.chat.base import ChatKind, ChatMessage, ChatRef

    ctx = _ctx()
    reg = _capability_registry(ctx)
    llm = FakeLLM([
        '```tool\n{"tool": "probe_read", "args": {}}\n```',
        "probe-ok received",
    ])
    brain = object.__new__(PartnerBrain)
    brain.context = ctx
    brain.settings = ctx.settings
    brain._tool_loop_inst = ToolCallingLoop(llm, reg)
    message = ChatMessage(
        chat=ChatRef(platform="test", chat_id="dm:1", kind=ChatKind.DM),
        incoming=True, text="read the probe", sender_id="owner")
    result = brain.generate_with_tools(message, is_owner=True)
    assert result.ok, result.error
    assert result.tools_used == ["probe_read"]


def test_context_grant_bare_registry_stays_deny_closed():
    reg = ToolRegistry()  # no context
    reg.register("probe_read", lambda: "probe-ok",
                 description="probe", capability=Capability.FS_READ,
                 parameters={})
    outcome = reg.call("probe_read", actor="owner")
    assert not outcome.ok


def test_context_grant_narrowed_context_and_explicit_wins():
    narrow = CapabilitySet.of(Capability.MODEL_CALL)
    ctx = _ctx(capabilities=narrow)
    reg = _capability_registry(ctx)
    # capabilities=None -> narrowed context grant: fs.read denied.
    assert not reg.call("probe_read", actor="owner").ok
    # Explicit grant still wins over the context default.
    assert reg.call("probe_read", actor="owner",
                    capabilities=CapabilitySet.all()).ok
    # "none" mode restores deny-closed even with an owner context.
    ctx2 = _ctx()
    reg2 = ToolRegistry(ctx2, default_grant_mode="none")
    reg2.register("probe_read", lambda: "probe-ok", description="p",
                  capability=Capability.FS_READ, parameters={})
    assert not reg2.call("probe_read", actor="owner").ok


# ── 2. roster subagents wired ─────────────────────────────────────────

def test_roster_implementer_with_mock_router_returns_ok(tmp_path):
    """Probe: roster implementer actually calls the model."""
    from nomorals.agents.subagents import build_input, make_subagent

    router = FakeLLM([json.dumps({"content": "VALUE = 42\n"})])
    ctx = _ctx(router=router, tmp=tmp_path)
    agent = make_subagent("implementer", ctx,
                          project_root=str(tmp_path))
    assert agent is not None
    assert agent.router is router
    inp = build_input("implementer", {
        "path": "made.py", "instruction": "write VALUE",
        "new_file": True})
    result = agent.run(inp)
    assert result.ok, result.note
    assert (tmp_path / "made.py").read_text() == "VALUE = 42\n"
    assert router.calls and router.calls[0].get("task_kind") == "code"


def test_subagent_run_tool_uses_registry_context(tmp_path):
    from nomorals.agents import subagents

    router = FakeLLM([json.dumps({"content": "X = 1\n"})])
    ctx = _ctx(router=router, tmp=tmp_path)
    ctx.settings.agents.subagent_project_root = str(tmp_path)
    reg = ToolRegistry(ctx)
    subagents.register(reg)
    outcome = reg.call(
        "subagent_run", actor="owner",
        capabilities=CapabilitySet.all(),
        role="implementer",
        input_json=json.dumps({"path": "via_tool.py",
                               "instruction": "write X",
                               "new_file": True}))
    assert outcome.ok, outcome.error
    assert outcome.value["ok"] is True
    assert (tmp_path / "via_tool.py").exists()


def test_subagent_team_parallel_fused(tmp_path):
    from nomorals.agents import subagents

    router = FakeLLM([json.dumps({"content": "A = 1\n"})])
    ctx = _ctx(router=router, tmp=tmp_path)
    ctx.settings.agents.subagent_project_root = str(tmp_path)
    reg = ToolRegistry(ctx)
    subagents.register(reg)
    jobs = [{"role": "implementer",
             "input": {"path": f"team_{i}.py", "instruction": "w",
                       "new_file": True}} for i in range(3)]
    outcome = reg.call("subagent_team", actor="owner",
                       capabilities=CapabilitySet.all(),
                       team_json=json.dumps(jobs))
    assert outcome.ok, outcome.error
    assert outcome.value["ok"] is True
    fused = outcome.value["result"]
    assert fused["succeeded"] == 3 and fused["failed"] == 0
    # team mode through subagent_run too
    outcome2 = reg.call("subagent_run", actor="owner",
                        capabilities=CapabilitySet.all(),
                        role="", mode="team",
                        team_json=json.dumps(jobs[:1]))
    assert outcome2.ok and outcome2.value["ok"] is True


def test_delegation_roster_agent_uses_context(tmp_path):
    from nomorals.agents.delegation_manager import DelegationManager

    router = FakeLLM([json.dumps({"content": "D = 1\n"})])
    ctx = _ctx(router=router, tmp=tmp_path)
    ctx.settings.agents.subagent_project_root = str(tmp_path)
    manager = object.__new__(DelegationManager)
    manager.context = ctx
    out = manager._run_roster_agent("implementer", {
        "path": "delegated.py", "instruction": "write D",
        "new_file": True})
    assert out["ok"] is True, out
    assert (tmp_path / "delegated.py").exists()


# ── 3. orchestrator role resolution ───────────────────────────────────

def test_orchestrator_researcher_not_no_handler():
    """Probe: researcher step resolves to a real agent."""
    from nomorals.agents.orchestrator import MasterOrchestrator
    from nomorals.core.tasks import Task

    router = FakeLLM([json.dumps(
        {"findings": ["f"], "sources": [], "confidence": 0.9,
         "open_questions": []})])
    ctx = _ctx(router=router)
    _capability_registry(ctx)
    orch = MasterOrchestrator(ctx)  # no roles registry: production shape
    out = orch._default_handler(Task(
        name="research", role="research", payload={"goal": "find x"}))
    assert isinstance(out, dict)
    assert out.get("status") != "no handler"
    assert not out.get("error")


def test_orchestrator_writer_role_runs_model():
    from nomorals.agents.orchestrator import MasterOrchestrator
    from nomorals.core.tasks import Task

    router = FakeLLM([json.dumps({"files_changed": [], "notes": "done"})])
    ctx = _ctx(router=router)
    _capability_registry(ctx)
    orch = MasterOrchestrator(ctx)
    out = orch._default_handler(Task(
        name="write", role="writer", payload={"goal": "write docs"}))
    assert out.get("notes") == "done"
    assert router.calls, "writer role never called the model"


def test_no_handler_is_failure_in_dispatch():
    from nomorals.agents.orchestrator import MasterOrchestrator
    from nomorals.core.tasks import Task

    orch = MasterOrchestrator(None)
    out = orch._default_handler(Task(
        name="x", role="research", payload={"goal": "g"}))
    assert out["status"] == "no handler"
    assert out["error"], "no-handler result must carry an error"
    # Dispatch treats even a bare {"status": "no handler"} as failure.
    dispatch = orch._make_dispatch(
        "goal", lambda task: {"status": "no handler"}, {})
    with pytest.raises(Exception):
        dispatch(Task(name="x", role="research", payload={"goal": "g"}))


def test_agent_for_resolves_all_roles():
    from nomorals.tools.agents import agent_for

    ctx = _ctx(router=FakeLLM(["{}"]))
    reg = _capability_registry(ctx)
    for role in ("coding", "coder", "researcher", "research", "vision",
                 "critic", "architect", "tester", "verifier", "writer"):
        assert agent_for(reg, role) is not None, role
    assert agent_for(reg, "definitely-not-a-role") is None


# ── 4. caps configurable, unlimited default ───────────────────────────

def test_cap_defaults_unlimited():
    s = Settings()
    assert s.partner.tool_loop_max_iterations == 0
    assert s.partner.tool_loop_max_calls_per_turn == 0
    assert s.agents.subagent_max_plan_files == 0
    assert s.agents.subagent_tester_max_files == 0
    assert s.agents.subagent_model_input_chars == 0
    assert s.agents.swarm_max_workers == 0
    assert s.agents.build_swarm_max_workers == 0
    assert s.agents.fanout_max_workers == 0
    assert s.agents.research_swarm_max_workers == 0
    assert s.agents.workflow_parallel_max_workers == 0
    assert s.agents.orchestrator_max_steps == 0
    assert s.delegation.max_workers == 0
    assert s.agency.agency_core_shift_turns == 0
    assert s.agency.agency_expansion_shift_turns == 0
    assert s.agency.shift_turn_allowance == 0
    assert s.autonomy.max_goals_per_tick == 0
    assert s.autonomy.max_project_steps_per_tick == 0
    # timeouts keep sane defaults, configurable incl. 0
    assert s.partner.tool_loop_total_timeout_s == 300.0
    assert s.agency.shift_budget_s == 600.0


def test_tool_loop_unlimited_iterations_and_calls():
    from nomorals.agents.partner.tool_loop import ToolCallingLoop

    ctx = _ctx()
    reg = ToolRegistry(ctx)
    reg.register("probe_read", lambda n=0: f"probe-{n}",
                 description="probe", capability=Capability.FS_READ,
                 parameters={"n": "int"})
    ctx.tools = reg
    many = "```tool\n" + "\n".join(
        '{"tool": "probe_read", "args": {"n": %d}}' % i
        for i in range(9)) + "\n```"
    llm = FakeLLM([many] + ["finished"])
    loop = ToolCallingLoop(llm, reg)  # defaults: unlimited
    assert loop.max_iterations == 0 and loop.max_tool_calls_per_turn == 0
    result = loop.run("probe a lot", actor="owner")
    # 9 calls in one turn would have blown the old 5-call cap.
    assert result.ok, result.error
    assert len(result.tools_used) == 9


def test_planner_unlimited_files_and_configured_bound(tmp_path):
    from nomorals.agents.subagents import PlanInput, make_subagent

    items = [{"path": f"f{i}.py", "why": "w", "new_file": True,
              "acceptance": "a"} for i in range(20)]
    router = FakeLLM([json.dumps({"items": items})])
    ctx = _ctx(router=router, tmp=tmp_path)
    planner = make_subagent("planner", ctx, project_root=str(tmp_path))
    result = planner.run(PlanInput(task="big plan"))
    assert len(result.items) == 20  # was capped at 12

    ctx.settings.agents.subagent_max_plan_files = 3
    planner2 = make_subagent("planner", ctx, project_root=str(tmp_path))
    result2 = planner2.run(PlanInput(task="big plan"))
    assert len(result2.items) == 3


def test_swarm_worker_cap_configurable():
    from nomorals.agents.build_swarm import BuildSwarm
    from nomorals.agents.research_swarm import ResearchSwarm
    from nomorals.agents.swarm import SwarmAgent

    ctx = _ctx()
    assert SwarmAgent(ctx)._capped_workers(9) == 9  # was min(...,5)
    ctx.settings.agents.swarm_max_workers = 2
    assert SwarmAgent(ctx)._capped_workers(9) == 2

    ctx2 = _ctx()
    assert BuildSwarm(ctx2, work_root="/tmp").max_workers == 0
    assert ResearchSwarm(ctx2, workers=9).workers == 9  # was min(6,...)
    ctx2.settings.agents.research_swarm_max_workers = 3
    assert ResearchSwarm(ctx2, workers=9).workers == 3


def test_fanout_unlimited_and_configured():
    from nomorals.agents.fanout import fan_out, map_reduce

    angles = [f"a{i}" for i in range(8)]
    result = fan_out("g", angles, worker_fn=lambda a, ag: {"v": a})
    assert len(result.results) == 8 and not result.errors
    reduced = map_reduce(list(range(10)), lambda c, i: sum(c), sum, k=0)
    assert reduced.n_workers == 10  # k=0: one shard per item


def test_orchestrator_max_steps_unlimited_and_configured():
    from nomorals.agents.orchestrator import MasterOrchestrator

    ctx = _ctx()
    assert MasterOrchestrator(ctx).max_steps == 0
    ctx.settings.agents.orchestrator_max_steps = 4
    assert MasterOrchestrator(ctx).max_steps == 4
    assert MasterOrchestrator(ctx, max_steps=7).max_steps == 7


# ── 5. small model per role ───────────────────────────────────────────

def test_role_spec_routing_fields_and_defaults():
    from nomorals.agents.role_specs import BUILTIN_ROLES, role_routing

    assert BUILTIN_ROLES["critic"].tier == "small"
    assert BUILTIN_ROLES["tester"].tier == "small"
    assert BUILTIN_ROLES["coder"].task_kind == "code"
    assert BUILTIN_ROLES["architect"].task_kind == "plan"
    model, tier, kind = role_routing(BUILTIN_ROLES["critic"], None,
                                     roster_role="reviewer")
    assert (model, tier, kind) == ("", "small", "judge")


def test_subagent_models_settings_map(tmp_path):
    from nomorals.agents.subagents import make_subagent

    router = FakeLLM([json.dumps({"flaws": []})])
    ctx = _ctx(router=router, tmp=tmp_path)
    ctx.settings.agents.subagent_models = "reviewer=tiny-model"
    ctx.settings.agents.subagent_tiers = "reviewer=small"
    agent = make_subagent("reviewer", ctx, project_root=str(tmp_path))
    assert agent.model == "tiny-model"
    assert agent.tier == "small"
    assert agent.task_kind == "judge"
    data, error = agent._model_json("sys", "user")
    assert error == "" and data == {"flaws": []}
    call = router.calls[-1]
    assert call.get("tier") == "small"
    assert call.get("constraints") == {"preferred_model": "tiny-model"}


def test_broker_task_kinds_and_preferred_model():
    from nomorals.llm.broker import (
        BrokerConstraints, ModelBroker, _TASK_KIND_CAPABILITY)
    from nomorals.llm.capabilities import Capability, ModelCard

    assert _TASK_KIND_CAPABILITY["tool_loop"] is Capability.CODE
    assert _TASK_KIND_CAPABILITY["plan"] is Capability.JUDGE
    assert _TASK_KIND_CAPABILITY["reviewer"] is Capability.JUDGE
    assert _TASK_KIND_CAPABILITY["implementer"] is Capability.CODE

    broker = ModelBroker()
    broker.register(ModelCard(id="big", provider="p1",
                              capabilities=frozenset({"chat"}),
                              quality=0.99))
    broker.register(ModelCard(id="tiny", provider="p2",
                              capabilities=frozenset({"chat"}),
                              quality=0.5))
    cons = BrokerConstraints.from_mapping({"preferred_model": "tiny"})
    assert broker.select(Capability.CHAT, "judge", cons).id == "tiny"
    # Unknown preferred model is ignored, never an error.
    cons2 = BrokerConstraints.from_mapping({"preferred_model": "nope"})
    assert broker.select(Capability.CHAT, "judge", cons2) is not None


def test_env_knobs_map():
    s = load_settings(env={
        "NM_SUBAGENT_MODELS": "reviewer=tiny",
        "NM_AGENTS_SWARM_MAX_WORKERS": "9",
        "NM_PARTNER_TOOL_LOOP_MAX_ITERATIONS": "3",
        "NM_AGENCY_CORE_SHIFT_TURNS": "4",
        "NM_AUTONOMY_MAX_PROJECT_STEPS_PER_TICK": "2",
        "NM_TOOLS_REGISTRY_DEFAULT_GRANT": "none",
        "NM_DELEGATION_MAX_WORKERS": "5",
    }, use_env_file=False)
    assert s.agents.subagent_models == "reviewer=tiny"
    assert s.agents.swarm_max_workers == 9
    assert s.partner.tool_loop_max_iterations == 3
    assert s.agency.agency_core_shift_turns == 4
    assert s.autonomy.max_project_steps_per_tick == 2
    assert s.tools.registry_default_grant == "none"
    assert s.delegation.max_workers == 5


# ── 6/7. registration failures + abstention feedback ──────────────────

def test_agent_module_registration_failure_surfaces(monkeypatch):
    import nomorals.tools.agents as agents_tools

    before = len(agents_tools.failed_agent_modules())
    monkeypatch.setattr(agents_tools, "AGENT_TOOL_MODULES",
                        ("definitely_missing_module_xyz",))
    reg = ToolRegistry(_ctx())
    reg._failed_modules = []
    agents_tools.register(reg)
    failed = agents_tools.failed_agent_modules()
    assert len(failed) == before + 1
    assert "definitely_missing_module_xyz" in failed[-1]["module"]
    assert reg._failed_modules, "failure must reach failed_modules surface"


def test_abstention_decision_recorded_as_trajectory(tmp_path):
    from nomorals.agents.partner.brain import PartnerBrain
    from nomorals.social.chat.base import ChatKind, ChatMessage, ChatRef
    from nomorals.storage.db import Database

    db = Database(str(tmp_path / "brain.db"))
    ctx = _ctx()
    ctx.db = db
    ctx.metrics = SimpleNamespace(
        incr=lambda *a, **k: None)
    brain = object.__new__(PartnerBrain)
    brain.context = ctx
    brain.settings = ctx.settings
    message = ChatMessage(
        chat=ChatRef(platform="test", chat_id="dm:1", kind=ChatKind.DM),
        incoming=True, text="What is the capital of Zorblaxia?",
        sender_id="owner")
    bundle = SimpleNamespace(model="fake-model", fallback=False)
    parts, abstained = brain._apply_abstention_gate(
        ["Zorblaxia City, obviously."], message, bundle,
        evidence_texts=[])
    assert abstained is True
    # Trajectory recording is async (fire-and-forget via the DB
    # agent) so a reply never blocks on it; poll for the row.
    import time as _time
    rows = []
    for _ in range(50):
        rows = db.query(
            "SELECT task_kind, capability, model_id, success, error "
            "FROM cog_trajectories WHERE task_kind='abstention_gate'")
        if rows:
            break
        _time.sleep(0.1)
    assert len(rows) == 1
    row = rows[0]
    assert row["capability"] == "chat"
    assert row["model_id"] == "fake-model"
    assert row["success"] == 0
    detail = json.loads(row["error"])
    assert detail["decision"] == "abstained"
    assert detail["slice"] == ["chat", "fake-model"]
    assert "confidence" in detail and "threshold" in detail
