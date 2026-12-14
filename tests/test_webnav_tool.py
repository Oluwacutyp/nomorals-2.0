"""webnav brain tool — registration + invocation (fake driver)."""
from __future__ import annotations

import pytest

from tests.registry_census import TOOL_CENSUS


def test_webnav_registers_with_net_browser_capability():
    from nomorals.core.policy import Capability
    from nomorals.tools.registry import ToolRegistry

    registry = ToolRegistry().register_builtins()
    assert len(registry._tools) == TOOL_CENSUS
    assert registry.failed_modules() == []
    spec = registry.get("webnav")
    assert spec is not None
    assert spec.capability == Capability.NET_BROWSER
    assert spec.description
    assert "webnav" in spec.description or "DomDriver" in spec.description


def test_webnav_sync_unknown_action_never_raises():
    from nomorals.tools.webnav import webnav_sync

    out = webnav_sync("bogus-verb", url="https://example.com")
    assert out["ok"] is False
    assert out["code"] == "unsupported"


def test_webnav_sync_passes_proxy_string_as_playwright_dict(monkeypatch):
    import nomorals.tools.webnav as wv

    seen: dict = {}

    def fake_sync(action, **kwargs):
        seen.update(kwargs)
        return {"ok": True, "action": action}

    monkeypatch.setattr(wv, "dom_driver_sync", fake_sync)
    out = wv.webnav_sync("observe", url="https://example.com",
                         proxy="http://127.0.0.1:18080",
                         ignore_https_errors=True)
    assert out == {"ok": True, "action": "observe"}
    assert seen["proxy"] == {"server": "http://127.0.0.1:18080"}
    assert seen["ignore_https_errors"] is True
    assert seen["url"] == "https://example.com"


def test_webnav_tool_fn_wraps_sync(monkeypatch):
    import nomorals.tools.webnav as wv
    from nomorals.tools.registry import ToolRegistry

    seen: dict = {}

    def fake_sync(action, **kwargs):
        seen["action"] = action
        seen.update(kwargs)
        return {"ok": True, "found": None}

    monkeypatch.setattr(wv, "webnav_sync", fake_sync)
    spec = ToolRegistry().register_builtins().get("webnav")
    assert spec is not None
    out = spec.fn(action="find", url="https://example.com",
                  role="link", name="Learn more")
    assert out == {"ok": True, "found": None}
    assert seen["action"] == "find"
    assert seen["role"] == "link"
    assert seen["name"] == "Learn more"


def test_webnav_plain_fn_rejects_unknown_action():
    from nomorals.tools.webnav import webnav

    with pytest.raises(ValueError, match="unknown webnav action"):
        webnav("bogus-verb")


def test_parse_webnav_steps_grammar():
    from nomorals.tools.webnav import parse_webnav_steps

    steps = parse_webnav_steps(
        ["observe", "extract", "tables", "find", "link", "Learn more",
         "click", "link", "Learn more", "fill", "textbox", "Customer name:",
         "=", "Ada Lovelace", "submit", "wait", "text", "thank you",
         "eval", "document.title", "back", "box", "ref:ax1",
         "scroll", "down", "800", "press", "Enter"])
    assert [s["action"] for s in steps] == [
        "observe", "extract", "find", "click", "fill", "submit",
        "wait_for", "evaluate", "back", "box", "scroll", "press"]
    assert steps[1]["kind"] == "tables"
    assert steps[2] == {"action": "find", "role": "link",
                        "name": "Learn more"}
    assert steps[3]["target"] == "link Learn more"
    assert steps[4]["value"] == "Ada Lovelace"
    assert steps[4]["target"] == "textbox Customer name:"
    assert steps[6]["text"] == "thank you"
    assert steps[7]["js"] == "document.title"
    assert steps[9]["target"] == "ref:ax1"
    assert steps[10] == {"action": "scroll", "direction": "down",
                         "pixels": 800}
    assert steps[11]["key"] == "Enter"


def test_parse_webnav_steps_unknown_verb_reports_not_guesses():
    from nomorals.tools.webnav import parse_webnav_steps

    steps = parse_webnav_steps(["observe", "teleport", "home"])
    assert steps[0]["action"] == "observe"
    assert steps[1]["action"] == "unknown"
    assert "teleport" in steps[1]["error"]


def test_split_webnav_tail_keeps_quoted_names():
    from nomorals.tools.webnav import split_webnav_tail

    assert split_webnav_tail(
        'https://example.com find link "Learn more"') == [
        "https://example.com", "find", "link", "Learn more"]
