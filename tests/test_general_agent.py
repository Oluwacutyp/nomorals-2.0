"""General agent: brain-directed, unscoped, full harness, graded.

Owner shape (2026-12-02): brain is directing layer, NEVER an
agent; general AGENT wanted — same Agent shape as fixed
specialists, not scoped to one job, directed by brain.
"""
import time
from types import SimpleNamespace

from nomorals.agents.base import Agent, Budget
from nomorals.agents.general import GeneralAgent, register
from nomorals.cognition.living_learning import grade_slices
from nomorals.storage.db import Database


class FakeLoop:
    def __init__(self, registry):
        self.registry = registry
        self.calls = []

    def run(self, goal, **kw):
        self.calls.append((goal, kw))
        return SimpleNamespace(
            answer=f"worked: {goal}", tools_used=["fs_read"],
            iterations=2, degraded=False, degrade_note="",
            model="fake-model", ok=True, error="")


class FakeRegistry:
    def __init__(self, context=None):
        self.context = context
        self.registered = {}

    def names(self):
        return ["fs_read", "browser", "general_agent"]

    def register(self, name, **kw):
        def deco(fn):
            self.registered[name] = (fn, kw)
            return fn
        return deco

    def agent_for(self, role):
        if role == "researcher":
            return SimpleNamespace(
                run=lambda task: {"ok": True, "output": f"researched {task}"})
        return None


def _context(tmp_path, **kw):
    db = Database(str(tmp_path / "ga.db"))
    ctx = SimpleNamespace(db=db, extras={}, settings=None,
                          capabilities=None, router=None)
    ctx.tools = FakeRegistry(ctx)
    for k, v in kw.items():
        setattr(ctx, k, v)
    return ctx


def _agent(ctx, **kw):
    kw.setdefault("loop_factory", lambda registry: FakeLoop(registry))
    return GeneralAgent(ctx, **kw)


def _wait_grade(ctx, name, n):
    for _ in range(50):
        rows = grade_slices(ctx, kind="agent")
        got = next((g["n"] for g in rows if g["name"] == name), 0)
        if got >= n:
            return rows
        time.sleep(0.1)
    return grade_slices(ctx, kind="agent")


def test_same_agent_shape_as_specialists(tmp_path):
    agent = _agent(_context(tmp_path))
    assert isinstance(agent, Agent)
    assert agent.role == "general"
    assert agent.required_capabilities == ()
    # spawn/lineage/budget contract identical to specialists
    child = _agent(agent.context)
    agent.spawn(child)
    assert child.parent is agent
    assert child.lineage()[0].startswith("general:")
    assert child.budget.wall_seconds <= agent.budget.wall_seconds


def test_inline_run_full_harness_and_directive(tmp_path):
    ctx = _context(tmp_path)
    agent = _agent(ctx)
    result = agent.run("check the thing")
    assert result.ok
    out = result.output
    assert out["mode"] == "inline"
    assert out["answer"] == "worked: check the thing"
    assert out["tools_used"] == ["fs_read"]
    assert out["inventory"]["tools"] == 3
    assert out["directive"]["source"] == "living-learning"
    assert out["agent"]["role"] == "general"


def test_brain_direction_wins(tmp_path):
    ctx = _context(tmp_path)
    brain = SimpleNamespace(
        direct_general_agent=lambda goal: f"brain says: {goal} carefully")
    agent = _agent(ctx, brain=brain)
    out = agent.run("do it").output
    assert out["directive"]["source"] == "brain"
    assert "brain says" in out["directive"]["directive"]


def test_explicit_directive_wins_over_brain(tmp_path):
    ctx = _context(tmp_path)
    brain = SimpleNamespace(direct_general_agent=lambda goal: "brain")
    agent = _agent(ctx, brain=brain)
    out = agent.run({"goal": "x", "directive": "owner direction"}).output
    assert out["directive"]["source"] == "explicit"


def test_mode_decision(tmp_path):
    agent = _agent(_context(tmp_path))
    assert agent.decide_mode("quick check") == "inline"
    assert agent.decide_mode("keep working until done") == "mission"
    assert agent.decide_mode("quick", "mission") == "mission"
    assert agent.decide_mode("keep working", "inline") == "inline"
    assert agent.decide_mode(" ".join(["word"] * 61)) == "mission"


def test_mission_mode_durable_runner(tmp_path):
    ctx = _context(tmp_path)
    seen = {}

    class FakeRunner:
        def start(self, goal, **kw):
            seen["goal"] = goal
            seen["kw"] = kw
            return SimpleNamespace(
                ok=True, mission_id="m123", status="done", error="",
                summary_card=lambda: "mission done card")

    agent = _agent(ctx, mission_runner_factory=lambda c: FakeRunner())
    out = agent.run({"goal": "big job", "mode": "mission"}).output
    assert out["ok"] is True
    assert out["mode"] == "mission"
    assert out["mission_id"] == "m123"
    assert "Brain directive" in seen["goal"]
    assert seen["kw"]["metadata"]["general_agent"] == agent.id


def test_no_model_honest_degraded(tmp_path):
    ctx = _context(tmp_path)
    # mock router = no brain; no injected llm/loop
    ctx.router = SimpleNamespace(
        providers=["mock"])
    agent = GeneralAgent(ctx)
    out = agent.run("anything").output
    assert out["ok"] is False
    assert out["degraded"] is True
    assert "No model is up" in out["answer"]
    assert out["inventory"]["tools"] == 3


def test_living_learning_grading_wired(tmp_path):
    ctx = _context(tmp_path)
    agent = _agent(ctx)
    assert agent.run("one").ok
    assert agent.run("two").ok
    rows = _wait_grade(ctx, "general", 2)
    names = {g["name"] for g in rows}
    assert "general" in names
    assert "general:inline" in names


def test_delegate_specialist_and_unknown_role(tmp_path):
    ctx = _context(tmp_path)
    agent = _agent(ctx)
    out = agent.delegate("researcher", "gold")
    assert out["ok"] is True
    bad = agent.delegate("nope-role", "x")
    assert bad["ok"] is False
    assert "no specialist" in bad["error"]


def test_recursion_fence(tmp_path):
    ctx = _context(tmp_path)
    ctx.extras["_general_agent_depth"] = 2
    agent = _agent(ctx)
    out = agent.run("delegate to yourself").output
    assert out["ok"] is False
    assert out["mode"] == "refused"


def test_tool_registration(tmp_path):
    ctx = _context(tmp_path)
    registry = FakeRegistry(ctx)
    register(registry)
    assert "general_agent" in registry.registered
    fn, kw = registry.registered["general_agent"]
    assert kw["capability"] == "agent.spawn"
    assert fn(goal="")["ok"] is False


def test_general_command_registered():
    from nomorals.social.chat.control import CONTROL_COMMANDS
    assert "general" in CONTROL_COMMANDS
    from nomorals.agents.partner.brain_dispatch import BRAIN_ADJACENT_KINDS
    assert "general" in BRAIN_ADJACENT_KINDS


def test_budget_enforced_like_specialists(tmp_path):
    ctx = _context(tmp_path)
    agent = _agent(ctx, budget=Budget(wall_seconds=0.001))
    time.sleep(0.01)
    result = agent.run("too late")
    assert result.ok is False
