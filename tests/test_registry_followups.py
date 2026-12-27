"""Registry follow-ups: duplicate truth, agents bridge, metadata.

Pins four repairs:

* duplicate registration is first-wins in EVERY mode — "allow"
  is not a silent last-wins overwrite; replacement requires an
  explicit ``override_reason`` (the old allow+reason branch was
  unreachable behind the override return);
* the agents bridge registers through an override proxy, so an
  agent module's real implementation replaces a same-name thin
  ``tools/`` wrapper deliberately and ledgered, instead of losing
  first-wins to it;
* author ``metadata`` (and the ``idempotent`` annotation) is
  validated at registration, not only when the graph census runs;
* census prose quotes constants, not stale numbers.
"""

from __future__ import annotations

import pytest

from nomorals.core.errors import ValidationError
from nomorals.tools.agents import _AgentsBridgeRegistry
from nomorals.tools.graph_declarations import validate_tool_metadata
from nomorals.tools.registry import ToolRegistry


def _one() -> int:
    return 1


def _two() -> int:
    return 2


def _register(reg, name, fn, **kwargs):
    kwargs.setdefault("description", f"Followup fixture {name}.")
    kwargs.setdefault("capability", "db.write")
    kwargs.setdefault("annotations", {"read_only": True})
    return reg.register(name, fn, **kwargs)


@pytest.mark.parametrize("mode", ["warn", "allow"])
def test_duplicate_first_wins_without_override_reason(mode) -> None:
    reg = ToolRegistry(duplicate_mode=mode)
    _register(reg, "x", _one)
    _register(reg, "x", _two)
    assert reg._tools["x"].fn is _one
    assert [i.kind for i in reg.incidents()] == ["duplicate"]


@pytest.mark.parametrize("mode", ["warn", "refuse", "allow"])
def test_override_reason_replaces_in_every_mode(mode) -> None:
    reg = ToolRegistry(duplicate_mode=mode)
    _register(reg, "x", _one)
    _register(reg, "x", _two, override_reason="deliberate")
    assert reg._tools["x"].fn is _two
    assert [i.kind for i in reg.incidents()] == ["override"]


def test_agents_bridge_replaces_wrapper_ledgered() -> None:
    reg = ToolRegistry()
    _register(reg, "goal", _one)  # thin tools/ wrapper, first
    bridge = _AgentsBridgeRegistry(reg)
    _register(bridge, "goal", _two)  # agent module, real impl
    assert reg._tools["goal"].fn is _two
    incidents = reg.incidents()
    assert [i.kind for i in incidents] == ["override"]
    assert "agents bridge" in incidents[0].reason


def test_agents_bridge_fresh_name_no_incident() -> None:
    reg = ToolRegistry()
    bridge = _AgentsBridgeRegistry(reg)
    _register(bridge, "fresh", _one)
    assert reg._tools["fresh"].fn is _one
    assert reg.incidents() == ()


def test_agents_bridge_decorator_form_and_delegation() -> None:
    reg = ToolRegistry()
    _register(reg, "goal", _one)
    bridge = _AgentsBridgeRegistry(reg)

    @bridge.register("goal", description="real", capability="db.write",
                     annotations={"read_only": True})
    def goal() -> int:
        return 2

    assert reg._tools["goal"].fn is goal
    assert bridge._tools is reg._tools  # delegation


def test_agents_bridge_respects_caller_override_reason() -> None:
    reg = ToolRegistry()
    _register(reg, "goal", _one)
    bridge = _AgentsBridgeRegistry(reg)
    _register(bridge, "goal", _two, override_reason="caller said so")
    assert reg.incidents()[0].reason == "caller said so"


@pytest.mark.parametrize("metadata", [
    {"graph": {"inputz": ["net.url"]}},
    {"graph": {"cost": []}},
    {"graph": "everything"},
    {"graph": {"idempotency": "yes"}},
    {"graph": {"cost": ["  "]}},
    [("graph", {"cost": "local"})],
    "ab",
    123,
    {1: "x"},
    {"": "x"},
])
def test_bad_metadata_refused_at_registration(metadata) -> None:
    reg = ToolRegistry()
    with pytest.raises(ValidationError):
        _register(reg, "x", _one, metadata=metadata)
    assert "x" not in reg._tools


def test_good_metadata_registers_and_copies() -> None:
    reg = ToolRegistry()
    metadata = {"graph": {"cost": "local", "idempotency": True},
                "custom": {"any": "data"}}
    _register(reg, "x", _one, metadata=metadata)
    assert reg._tools["x"].metadata == metadata
    assert reg._tools["x"].metadata is not metadata


def test_non_bool_idempotent_annotation_refused_at_registration() -> None:
    reg = ToolRegistry()
    with pytest.raises(ValidationError):
        _register(reg, "x", _one,
                  annotations={"read_only": True, "idempotent": "false"})
    assert "x" not in reg._tools


def test_validate_tool_metadata_unit() -> None:
    assert validate_tool_metadata("x", None) == {}
    assert validate_tool_metadata("x", {"a": 1}) == {"a": 1}
    with pytest.raises(ValueError):
        validate_tool_metadata("x", {"graph": {"nope": "y"}})
