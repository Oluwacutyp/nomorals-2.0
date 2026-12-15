"""Slice 17 — agents: budget defaults via the caps convention (A1) and
the "which agent does what" roster tool (A2).

A1: the agent Budget's defaults used to be baked-in literals ($10 cost,
3600s wall, 2M tokens, 256 children) with no env knob and no registry
entry. They are now resolved from nomorals/agents/limits.py
(NM_AGENTS_DEFAULT_*, all default 0 = unlimited, owner rule), with the
wall-clock check fixed so 0 really means unlimited (it used to mean
"already expired") and child budgets preserving an unlimited parent.
"""

import pytest

from nomorals.agents.base import Budget, DEFAULT_COST_USD
from nomorals.core.errors import BudgetExceeded, DeadlineExceeded


AGENT_ENV_KEYS = (
    "NM_AGENTS_DEFAULT_COST_USD",
    "NM_AGENTS_DEFAULT_WALL_S",
    "NM_AGENTS_DEFAULT_TOKENS",
    "NM_AGENTS_DEFAULT_CHILDREN",
)


@pytest.fixture(autouse=True)
def _clean_agent_env(monkeypatch):
    for key in AGENT_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


# ── A1: budget defaults ──────────────────────────────────────────────


def test_budget_defaults_are_unlimited():
    assert DEFAULT_COST_USD == 0.0
    budget = Budget()
    assert budget.cost_usd == 0.0
    assert budget.wall_seconds == 0.0
    assert budget.tokens == 0
    assert budget.children == 0


def test_budget_check_skips_unlimited_wall():
    # Before the slice-17 guard, wall_seconds=0 meant "already expired"
    # (elapsed() > 0 is immediately true) — an unlimited wall must not
    # trip DeadlineExceeded.
    budget = Budget()
    budget.check()
    budget.charge_tokens(10_000_000)
    budget.charge_cost(999.0)
    budget.check()


def test_budget_env_overrides_each_default(monkeypatch):
    monkeypatch.setenv("NM_AGENTS_DEFAULT_COST_USD", "5")
    monkeypatch.setenv("NM_AGENTS_DEFAULT_WALL_S", "60")
    monkeypatch.setenv("NM_AGENTS_DEFAULT_TOKENS", "1000")
    monkeypatch.setenv("NM_AGENTS_DEFAULT_CHILDREN", "3")
    budget = Budget()
    assert budget.cost_usd == 5.0
    assert budget.wall_seconds == 60.0
    assert budget.tokens == 1000
    assert budget.children == 3


def test_budget_env_garbage_falls_back_to_unlimited(monkeypatch):
    monkeypatch.setenv("NM_AGENTS_DEFAULT_COST_USD", "bogus")
    monkeypatch.setenv("NM_AGENTS_DEFAULT_TOKENS", "nope")
    budget = Budget()
    assert budget.cost_usd == 0.0
    assert budget.tokens == 0


def test_budget_env_unlimited_spellings(monkeypatch):
    for spelling in ("unlimited", "none", "off", "0", "-1"):
        monkeypatch.setenv("NM_AGENTS_DEFAULT_COST_USD", spelling)
        assert Budget().cost_usd == 0.0


def test_budget_explicit_values_win_over_env(monkeypatch):
    monkeypatch.setenv("NM_AGENTS_DEFAULT_COST_USD", "5")
    assert Budget(cost_usd=2.0).cost_usd == 2.0
    assert Budget(cost_usd=0.0).cost_usd == 0.0
    assert Budget(wall_seconds=30.0).wall_seconds == 30.0


def test_budget_finite_cost_still_enforced(monkeypatch):
    monkeypatch.setenv("NM_AGENTS_DEFAULT_COST_USD", "5")
    budget = Budget()
    budget.charge_cost(6.0)
    with pytest.raises(BudgetExceeded):
        budget.check()


def test_budget_finite_wall_still_enforced():
    import time

    budget = Budget(wall_seconds=0.05)
    time.sleep(0.08)
    with pytest.raises(DeadlineExceeded):
        budget.check()


def test_child_budget_preserves_unlimited_parent():
    parent = Budget()
    child = parent.child_budget()
    assert child.wall_seconds == 0.0
    assert child.tokens == 0
    assert child.children == 0
    assert child.cost_usd == 0.0
    finite = Budget(wall_seconds=100.0, tokens=1000,
                    children=10, cost_usd=4.0)
    child2 = finite.child_budget()
    assert child2.wall_seconds == pytest.approx(50.0, abs=0.01)
    assert child2.tokens == 500
    assert child2.children == 5
    assert child2.cost_usd == 2.0


def test_agent_limits_registered_in_core_registry():
    from nomorals.agents import limits as agent_limits
    from nomorals.core.limits import registered_caps

    assert agent_limits.limit("default_cost_usd") == 0.0
    assert agent_limits.limit("default_wall_s") == 0.0
    report = agent_limits.caps_report()
    assert set(report) == {
        "default_cost_usd", "default_wall_s",
        "default_tokens", "default_children",
    }
    assert all(row["unlimited"] for row in report.values())
    assert "unlimited" in agent_limits.format_caps()
    env_keys = {c.env_key for c in registered_caps()}
    assert "NM_AGENTS_DEFAULT_COST_USD" in env_keys
    assert "NM_AGENTS_DEFAULT_WALL_S" in env_keys
    assert "NM_AGENTS_DEFAULT_TOKENS" in env_keys
    assert "NM_AGENTS_DEFAULT_CHILDREN" in env_keys
    with pytest.raises(KeyError):
        agent_limits.limit("no_such_knob")


def test_agent_limits_invalid_env_reported(monkeypatch):
    from nomorals.agents import limits as agent_limits

    monkeypatch.setenv("NM_AGENTS_DEFAULT_COST_USD", "bogus")
    row = agent_limits.caps_report()["default_cost_usd"]
    assert row["invalid"] is True
    assert row["effective"] == 0.0


# ── A2: agent_roster tool ────────────────────────────────────────────


def _agent_registry():
    from nomorals.tools.agents import register
    from nomorals.tools.registry import ToolRegistry

    registry = ToolRegistry()
    register(registry)
    return registry


def test_agent_roster_tool_registered_and_complete():
    registry = _agent_registry()
    spec = registry.get("agent_roster")
    assert spec is not None
    assert "Which agent does what" in (spec.description or "")
    out = spec.fn()
    assert out["ok"] is True
    role_names = {r["name"] for r in out["roles"]}
    assert {"researcher", "coder", "critic", "architect", "tester",
            "verifier", "writer"} <= role_names
    researcher = next(r for r in out["roles"]
                      if r["name"] == "researcher")
    assert researcher["description"]
    assert researcher["tools"]
    assert researcher["budget"]["wall_seconds"] > 0
    assert researcher["budget"]["tokens"] > 0
    assert {c["role"] for c in out["coding_roster"]} >= {
        "planner", "implementer", "reviewer", "tester",
        "refactorer", "dep_hunter", "api_designer",
    }
    module_names = {m["module"] for m in out["modules"]}
    assert "agents.news" in module_names
    assert "agents.cognition" in module_names
    assert out["totals"]["tools"] > 0
    assert out["totals"]["modules"] == len(out["modules"])
    news = next(m for m in out["modules"] if m["module"] == "agents.news")
    assert news["tools"], "news module must list its live tools"
    assert all(t["name"] and t["description"] for t in news["tools"])


def test_agent_roster_query_filters():
    registry = _agent_registry()
    fn = registry.get("agent_roster").fn
    out = fn(query="research")
    assert any(r["name"] == "researcher" for r in out["roles"])
    assert all("research" in (r["name"] + r["description"]).lower()
               or "research" in " ".join(r["tools"]).lower()
               for r in out["roles"])
    out2 = fn(query="zzz-no-such-agent-zzz")
    assert out2["roles"] == []
    assert out2["modules"] == []
    assert out2["totals"]["tools"] == 0


def test_agent_roster_survives_failed_module(monkeypatch):
    from nomorals.tools import agents as agents_bridge

    monkeypatch.setattr(agents_bridge, "failed_agent_modules",
                        lambda: [{"module": "agents.broken",
                                  "error": "ImportError: boom"}])
    out = agents_bridge._build_agent_roster(object(), query="")
    assert {"module": "agents.broken",
            "error": "ImportError: boom"} in out["failed_modules"]
    assert out["roles"], "roles must still list when the registry is junk"
