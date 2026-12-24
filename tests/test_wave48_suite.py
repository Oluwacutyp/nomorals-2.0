"""Wave 48 suite queue: product roots found by campaign chunks
shard0-020/021 + shard2-008..011, pinned at the seam each fix owns.
"""
from __future__ import annotations

import argparse
from types import SimpleNamespace

from nomorals.social.chat.control import caller_may_run, command_scope


def test_arena_scope_is_verb_judged() -> None:
    # Living-world + PvP verbs: public-first for strangers.
    for tail in ("checkin", "menu", "quest", "life needs",
                 "challenge @x", "raid", "accept"):
        assert command_scope("arena", tail) == "public", tail
        assert caller_may_run("arena", False, tail), tail
    # Bare /arena (content status page), preserved content verbs,
    # and unknown topic runs: the owner's controls.
    for tail in ("", "status", "approve 3", "ship", "apply",
                 "export", "run", "some topic"):
        assert command_scope("arena", tail) == "personal", tail
        assert not caller_may_run("arena", False, tail), tail
        assert caller_may_run("arena", True, tail), tail


def test_songrecon_and_ban_report_ok_is_domain_data() -> None:
    from nomorals.core.policy import CapabilitySet
    from nomorals.tools.registry import ToolRegistry

    reg = ToolRegistry(SimpleNamespace(
        home="/tmp", db=None,
        settings=SimpleNamespace(workspace_dir="/tmp")))
    reg.register_builtins()
    bad = reg.call("songrecon",
                   capabilities=CapabilitySet.of("model.call"),
                   action="bogus", audio="x.wav")
    # Unknown action is a reported result whole, not an Err that
    # drops stage/text/receipt.
    assert bad.ok and bad.value["ok"] is False
    assert "unknown songrecon action" in bad.value["text"]


def test_why_reuses_live_context_stack(tmp_path) -> None:
    from nomorals.autonomy import wiring
    from nomorals.cmdline.commands.why import _cmd_why

    stack = wiring.build_stack(tmp_path)
    stack.scheduler.register_handler("noop", lambda m, s: "ok")
    stack.schedule_mission({"goal": "demo",
                            "plan": [{"name": "noop"}]})
    context = SimpleNamespace(
        settings=SimpleNamespace(home=str(tmp_path)),
        extras={"autonomy_stack": stack})
    rc = _cmd_why(argparse.Namespace(firing=["run"], json=False),
                  context)
    assert rc == 0


def test_doctor_env_home_tolerates_settings_less_context(
        tmp_path, monkeypatch) -> None:
    from nomorals.cmdline.commands.doctor import _env_update_home

    monkeypatch.setenv("NM_HOME", str(tmp_path))
    path = _env_update_home(SimpleNamespace(), {"NM_X": "1"})
    assert path.parent == tmp_path
    assert "NM_X=1" in path.read_text()
