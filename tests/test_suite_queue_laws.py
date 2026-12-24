"""Suite-queue laws: the roots behind the 45-failure queue.

Each pin holds both sides of a law the queue exposed, with fake
legs only: direct-read env keys have no config path, bare actor
labels mint no grant while the public games grant plays, batch
sizing failures are logged not swallowed, and the community org
chart owns the roster-sync/tenancy modules.
"""
from __future__ import annotations

import logging


def test_direct_env_key_has_no_config_path():
    from nomorals.core.config import (
        direct_env_consumer, env_var_path)

    # Direct-read: a module consumes it, no Settings field exists.
    assert env_var_path("NM_MASTODON_TOKEN") is None
    assert direct_env_consumer("NM_MASTODON_TOKEN") == \
        "nomorals/social/__init__.py"
    # Mapped keys still resolve; unknown keys stay None both ways.
    assert env_var_path("NM_HOME") == "home"
    assert env_var_path("NM_NO_SUCH_KEY_XYZ") is None
    assert direct_env_consumer("NM_NO_SUCH_KEY_XYZ") is None


def test_games_bare_actor_denied_public_grant_plays():
    from nomorals.core.policy import CapabilitySet
    from nomorals.tools.registry import ToolRegistry

    reg = ToolRegistry()
    reg.register_builtins()
    bare = reg.call("games", action="list", actor="owner")
    assert not bare.ok
    assert "social.play" in bare.error.message
    public = reg.call(
        "games", action="list", actor="outsider",
        capabilities=CapabilitySet.of("social.play"))
    assert public.ok and public.value["count"] > 30


def test_batch_width_invalid_env_logged_not_swallowed(
        monkeypatch, caplog):
    from nomorals.tools.registry import ToolRegistry

    monkeypatch.setenv("NM_TOOL_BATCH_WIDTH", "banana")
    monkeypatch.delenv("NM_TOOL_BATCH_WORKERS", raising=False)
    reg = ToolRegistry()
    with caplog.at_level(logging.WARNING,
                         logger="nomorals.tools.registry"):
        width = reg._batch_width()
    assert width >= 2  # fell back to profile sizing, never serial
    assert any("NM_TOOL_BATCH_WIDTH" in r.message
               for r in caplog.records)


def test_call_many_isolates_exceptions_not_base_exceptions():
    from nomorals.core.policy import CapabilitySet
    from nomorals.tools.registry import ToolRegistry

    reg = ToolRegistry()

    @reg.register("queue_probe_ok", capability="social.play",
                  annotations={"read_only": True})
    def _ok() -> dict:
        return {"ok": True}

    @reg.register("queue_probe_boom", capability="social.play",
                  annotations={"read_only": True})
    def _boom() -> dict:
        raise ValueError("probe boom")

    grant = {"actor": "owner",
             "capabilities": CapabilitySet.all()}
    results = reg.call_many([("queue_probe_ok", {}),
                             ("queue_probe_boom", {}),
                             ("queue_probe_ok", {})], **grant)
    # Isolation + alignment: siblings succeed, the failure is a
    # typed Err in its own slot, order preserved.
    assert [r.ok for r in results] == [True, False, True]
    assert "probe boom" in results[1].error.message


def test_community_org_chart_owns_roster_and_tenancy():
    from nomorals.community import department as dept

    reg = dept.specialist_registry()
    assert reg["unknown_modules_on_disk"] == []
    assert reg["uncovered_modules"] == []
    assert reg["unowned_capabilities"] == []
    owners = {m: s.name for s in dept.SPECIALISTS for m in s.modules}
    assert owners["member_registry"] == "member-roster"
    assert owners["companion_sync"] == "member-roster"
    assert owners["tenancy"] == "policy-registry"
    assert "tenancy_principals" in dept.CAPABILITIES
    assert "roster_sync_identity" in dept.CAPABILITIES
