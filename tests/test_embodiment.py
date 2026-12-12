"""Embodiment doctrine (owner 2026-11-25): every model surface
gets the live body; digest sorted generally, never a kind list."""
from types import SimpleNamespace

import pytest

from nomorals.agents.embodiment import body_block, body_facts, clear_body_cache


class _Reg:
    def __init__(self, names):
        self._names = names

    def names(self):
        return list(self._names)

    def derived_needs_brain(self, name):
        return name.startswith("search")


@pytest.fixture(autouse=True)
def _fresh():
    clear_body_cache()
    yield
    clear_body_cache()


def test_body_is_live_inventory_not_static():
    reg = _Reg(["search_web", "music_play", "fs_read"])
    block = body_block(registry=reg)
    assert "YOUR BODY" in block
    assert "3 live in your harness" in block
    assert "1 of them need the brain" in block
    # A newly registered tool appears without editing any list.
    clear_body_cache()
    reg._names.append("brand_new_tool")
    assert "4 live in your harness" in body_block(registry=reg)


def test_body_carries_catalog_organs_connectors():
    facts = body_facts(registry=_Reg(["a_b"]))
    assert facts["organs"], "organs derived from package tree"
    assert "agents" in facts["organs"]
    block = body_block(registry=_Reg(["a_b"]))
    assert "commands across" in block  # live command catalog
    assert "Organs (" in block


def test_restricted_actor_gets_no_owner_state():
    ctx = SimpleNamespace(
        tools=_Reg(["a_b"]),
        router=SimpleNamespace(active_model="groq/test"),
        memory=SimpleNamespace(count=lambda: 42),
        db=None, extras={})
    owner = body_block(ctx, actor="owner")
    assert "System state right now" in owner
    assert "groq/test" in owner
    clear_body_cache()
    outsider = body_block(ctx, actor="outsider")
    assert "System state" not in outsider
    assert "groq/test" not in outsider
    assert "YOUR BODY" in outsider


def test_tool_loop_system_prompt_carries_body():
    from nomorals.agents.partner.tool_loop import ToolCallingLoop
    reg = _Reg(["search_web", "music_play"])
    reg.ranked_listing = lambda q, capabilities=None, limit=40: \
        "- search_web: search"
    loop = ToolCallingLoop(llm=SimpleNamespace(), registry=reg)
    prompt = loop._system_prompt(query="find music", actor="owner")
    assert "YOUR BODY" in prompt
    assert "2 live in your harness" in prompt


def test_digest_general_rule_not_kind_list(monkeypatch):
    from nomorals.agents.partner import brain_dispatch as bd
    monkeypatch.delenv("NM_BRAIN_DIGEST_KINDS", raising=False)
    prose = (" ".join(["The source says this happened in detail "
                       "and then more followed from it."] * 12))
    # Any needs-brain kind, not just the old four.
    assert bd.digest_applies("some_new_kind", prose,
                             mode="needs_brain")
    assert bd.digest_applies("search", prose, mode="needs_brain")
    # Standalone kinds and own-pass kinds exempt.
    assert not bd.digest_applies("help", prose, mode="standalone")
    assert not bd.digest_applies("wisdom", prose,
                                 mode="needs_brain")
    # Designed cards and short answers are not raw serving.
    card = prose + "\nPowered by peacethefirst"
    assert not bd.digest_applies("search", card, mode="needs_brain")
    assert not bd.digest_applies("search", "short answer",
                                 mode="needs_brain")
    # Owner can still disable / restrict explicitly.
    monkeypatch.setenv("NM_BRAIN_DIGEST_KINDS", "none")
    assert not bd.digest_applies("search", prose, mode="needs_brain")
    monkeypatch.setenv("NM_BRAIN_DIGEST_KINDS", "search")
    assert bd.digest_applies("search", prose, mode="needs_brain")
    assert not bd.digest_applies("other", prose, mode="needs_brain")
