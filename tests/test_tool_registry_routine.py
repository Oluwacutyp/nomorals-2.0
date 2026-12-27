"""Tool registry + policy/grants: routine-job exemption, nested grant
inheritance, grant inspector/simulator/dashboard.

Regression anchor: __snapshot_prune_tick__ (fs.delete, confirmable +
biometric) and __dunning_tick__ (confirm=True) were denied on EVERY
scheduler firing because a scheduled job can never present an
interactive confirmation token. Every routine-confirm mode is proven
here, plus the confirm mode honestly still denying.
"""

from __future__ import annotations

import time
import types

import pytest

from nomorals.agents.scheduler import Scheduler
from nomorals.browser.snapshot import Snapshot, SnapshotStore, prune
from nomorals.core.policy import (
    ROUTINE_CONFIRM_MODES,
    Capability,
    CapabilitySet,
    Policy,
)
from nomorals.tools.registry import ToolRegistry


def _ctx(mode="scoped", **reg_kw):
    ctx = types.SimpleNamespace(
        policy=Policy(enforce=True, audit_mode="memory",
                      routine_confirm_mode=mode),
        db=None, settings=None)
    reg = ToolRegistry(ctx, routine_confirm_mode=mode, **reg_kw)
    ctx.tools = reg
    return ctx, reg


def _seed_store(home):
    from nomorals.browser.snapshot import set_retention

    store = SnapshotStore(home)
    # Slice 43: retention is opt-in — a store with no setting
    # keeps everything forever (retention_days 0, pinned by
    # test_gapfix_snapshot), so a prune tick over an unset store
    # correctly removes nothing. These tests pin the routine
    # exemption, not the default: give the seeded store an
    # explicit 30-day window, so the 200-day-old snapshot is
    # genuinely due and the tick must remove it.
    set_retention(store, 30)
    old_dir = store.snapshot_dir("old1")
    old_dir.mkdir(parents=True, exist_ok=True)
    (old_dir / "dom.html").write_text("<html>old</html>")
    store.add(Snapshot(
        id="old1", url="https://example.com/old",
        captured_at=time.time() - 200 * 86400, captured_iso="",
        title="old", kind="capture", source="devon-browser",
        rendered=False, render_reason="", content_hash="x",
        render_hash="y", dom_path=str(old_dir / "dom.html"),
        screenshot_path=""))
    store.add(Snapshot(
        id="new1", url="https://example.com/new",
        captured_at=time.time(), captured_iso="",
        title="new", kind="capture", source="devon-browser",
        rendered=False, render_reason="", content_hash="x",
        render_hash="y", dom_path="", screenshot_path=""))
    return store


def _register_ticks(reg, home):
    def _prune():
        return prune(SnapshotStore(home))
    reg.register("__snapshot_prune_tick__", _prune,
                 capability=Capability.FS_DELETE, result_protocol="dict_ok")
    reg.register("__dunning_tick__", lambda: {"ok": True, "charged": 0},
                 capability=Capability.SYS_CONFIG, confirm=True,
                 result_protocol="dict_ok")


def _scheduler(ctx):
    sched = object.__new__(Scheduler)
    sched.context = ctx
    sched.tool_grant_mode = "minimal"
    return sched


@pytest.mark.parametrize("mode", ROUTINE_CONFIRM_MODES)
def test_snapshot_prune_tick_each_routine_mode(tmp_path, mode):
    home = str(tmp_path)
    _seed_store(home)
    ctx, reg = _ctx(mode)
    _register_ticks(reg, home)
    sched = _scheduler(ctx)
    text, _doc, _silent = (None, None, None)
    try:
        text, _doc, _silent = sched._run_tool_report(
            {"tool": "__snapshot_prune_tick__", "args": {}},
            job_name="snapshot prune tick", routine=True)
    except RuntimeError as exc:
        assert mode == "confirm", f"{mode} must not deny: {exc}"
        assert "confirmation token" in str(exc)
        assert SnapshotStore(home).get("old1") is not None
        return
    assert mode != "confirm"
    store = SnapshotStore(home)
    assert store.get("old1") is None, text
    assert store.get("new1") is not None
    assert not (tmp_path / "snapshots" / "old1").exists()


@pytest.mark.parametrize("mode", ROUTINE_CONFIRM_MODES)
def test_dunning_tick_confirm_true_each_mode(tmp_path, mode):
    ctx, reg = _ctx(mode)
    _register_ticks(reg, str(tmp_path))
    sched = _scheduler(ctx)
    try:
        text, _d, _s = sched._run_tool_report(
            {"tool": "__dunning_tick__", "args": {}},
            job_name="dunning tick", routine=True)
    except RuntimeError as exc:
        assert mode == "confirm"
        assert "confirmation token" in str(exc)
        return
    assert mode != "confirm"
    assert "charged" in text


def test_interactive_call_still_needs_token(tmp_path):
    """No routine grant = no exemption: the interactive gate stands."""
    ctx, reg = _ctx("scoped")
    _register_ticks(reg, str(tmp_path))
    out = reg.call("__snapshot_prune_tick__", actor="owner",
                   capabilities=CapabilitySet.of(Capability.FS_DELETE))
    assert not out.ok
    assert "confirmation token" in out.error.message


def test_scoped_grant_wrong_tool_or_capability_denied(tmp_path):
    ctx, reg = _ctx("scoped")
    _register_ticks(reg, str(tmp_path))
    grant, _tok, _mode = reg.routine_grant_for(
        "other job", "__dunning_tick__")
    out = reg.call("__snapshot_prune_tick__",
                   capabilities=CapabilitySet.of(Capability.FS_DELETE),
                   routine_grant=grant)
    assert not out.ok


def test_routine_path_scope(tmp_path):
    ctx, reg = _ctx("scoped")
    reg.register("wipe", lambda path="": {"ok": True, "path": path},
                 capability=Capability.FS_DELETE, result_protocol="dict_ok")
    grant, _t, _m = reg.routine_grant_for(
        "wipe job", "wipe", path_scope=("/tmp/allowed",))
    ok = reg.call("wipe", path="/tmp/allowed/x",
                  capabilities=CapabilitySet.of(Capability.FS_DELETE),
                  routine_grant=grant)
    assert ok.ok
    grant2, _t, _m = reg.routine_grant_for(
        "wipe job", "wipe", path_scope=("/tmp/allowed",))
    bad = reg.call("wipe", path="/etc/passwd",
                   capabilities=CapabilitySet.of(Capability.FS_DELETE),
                   routine_grant=grant2)
    assert not bad.ok
    assert "path scope" in bad.error.message


def test_routine_grant_max_uses_and_revoke(tmp_path):
    ctx, reg = _ctx("scoped")
    _register_ticks(reg, str(tmp_path))
    grant, _t, _m = reg.routine_grant_for(
        "j", "__snapshot_prune_tick__", max_uses=1)
    caps = CapabilitySet.of(Capability.FS_DELETE)
    assert reg.call("__snapshot_prune_tick__", capabilities=caps,
                    routine_grant=grant).ok
    assert not reg.call("__snapshot_prune_tick__", capabilities=caps,
                        routine_grant=grant).ok
    grant2, _t, _m = reg.routine_grant_for("j", "__snapshot_prune_tick__")
    grant2.revoke()
    assert not reg.call("__snapshot_prune_tick__", capabilities=caps,
                        routine_grant=grant2).ok


def test_deny_rule_and_missing_grant_still_win():
    pol = Policy(audit_mode="memory")
    pol.deny("fs.delete", note="never")
    grant = pol.mint_routine_grant(job="j", tool="t",
                                   capability="fs.delete")
    d = pol.check("fs.delete", grant=CapabilitySet.of("fs.delete"),
                  context={"tool": "t"}, routine_grant=grant)
    assert not d.allowed and "never" in d.reason
    pol2 = Policy(audit_mode="memory")
    grant2 = pol2.mint_routine_grant(job="j", tool="t",
                                     capability="fs.delete")
    d2 = pol2.check("fs.delete", grant=CapabilitySet.none(),
                    context={"tool": "t"}, routine_grant=grant2)
    assert not d2.allowed and "lacks capability" in d2.reason


def test_oversight_never_routine_exempt():
    pol = Policy(audit_mode="memory", routine_confirm_mode="unlimited")
    grant = pol.mint_routine_grant(job="j", tool="t",
                                   capability="fs.write")
    d = pol.check("fs.write", grant=CapabilitySet.of("fs.write"),
                  context={"tool": "t", "oversight": True,
                           "args_digest": "d"},
                  routine_grant=grant)
    assert not d.allowed and "oversight" in d.reason


def test_nested_call_inherits_grant_and_actor():
    ctx, reg = _ctx()
    reg.register("inner_read", lambda: {"ok": True, "v": 1},
                 capability=Capability.FS_READ, result_protocol="dict_ok")

    def outer():
        out = reg.call("inner_read")  # no capabilities: inherit
        return {"ok": out.ok, "v": (out.value or {}).get("v")}
    reg.register("outer", outer, capability=Capability.FS_READ,
                 result_protocol="dict_ok")
    out = reg.call("outer", actor="devon",
                   capabilities=CapabilitySet.of(Capability.FS_READ))
    assert out.ok and out.value == {"ok": True, "v": 1}
    # inheritance never widens: inner needs a cap the caller lacks
    reg.register("inner_write", lambda: {"ok": True},
                 capability=Capability.FS_WRITE, result_protocol="dict_ok")

    def outer2():
        inner = reg.call("inner_write")
        return {"ok": True, "inner_ok": inner.ok}
    reg.register("outer2", outer2, capability=Capability.FS_READ,
                 result_protocol="dict_ok")
    out2 = reg.call("outer2", actor="devon",
                    capabilities=CapabilitySet.of(Capability.FS_READ))
    assert out2.ok and out2.value["inner_ok"] is False


def test_nested_grant_mode_none_restores_old_drop():
    ctx, reg = _ctx(nested_grant_mode="none")
    reg.register("inner_read", lambda: {"ok": True},
                 capability=Capability.FS_READ, result_protocol="dict_ok")

    def outer():
        return {"ok": True, "inner_ok": reg.call("inner_read").ok}
    reg.register("outer", outer, capability=Capability.FS_READ,
                 result_protocol="dict_ok")
    out = reg.call("outer", capabilities=CapabilitySet.of(Capability.FS_READ))
    assert out.ok and out.value["inner_ok"] is False


def test_explain_simulate_dry_run_consumes_nothing(tmp_path):
    ctx, reg = _ctx()
    _register_ticks(reg, str(tmp_path))
    caps = CapabilitySet.of(Capability.FS_DELETE)
    denied = reg.explain_call("__snapshot_prune_tick__", capabilities=caps)
    assert denied["would_allow"] is False
    assert denied["needs_confirmation"] and denied["needs_biometric"]
    allowed = reg.simulate("__snapshot_prune_tick__", capabilities=caps,
                           routine_job="snapshot prune tick")
    assert allowed["would_allow"] is True and allowed["routine_exempt"]
    # dry-run wrote no audit and consumed no token
    assert ctx.policy.stats()["counts"]["allow"] == 0
    tok = ctx.policy.issue_confirmation("fs.delete")
    sim = reg.explain_call("__snapshot_prune_tick__", capabilities=caps,
                           confirmation=tok)
    assert sim["would_allow"] is True
    assert ctx.policy.pending_confirmations() == 1
    assert reg.least_privilege("__snapshot_prune_tick__")[
        "minimal_grant"] == ["fs.delete"]


def test_explain_call_dry_run_grant_shares_policy_clock(tmp_path):
    """Slice 147 (slice-69 leftover): the dry-run simulator minted its
    RoutineGrant with no clock, so the grant ran on the SystemClock
    default while the policy ran on its injected clock. The grant must
    be constructed with the policy's clock — proven by spying on the
    RoutineGrant construction inside explain_call."""
    from unittest.mock import patch

    from nomorals.core import policy as policy_mod
    from nomorals.core.clock import FakeClock
    from nomorals.core.policy import RoutineGrant as RealGrant

    fake = FakeClock(start=1_234_500.0)
    ctx = types.SimpleNamespace(
        policy=Policy(enforce=True, audit_mode="memory",
                      routine_confirm_mode="scoped", clock=fake),
        db=None, settings=None)
    reg = ToolRegistry(ctx, routine_confirm_mode="scoped")
    ctx.tools = reg
    _register_ticks(reg, str(tmp_path))

    seen = []

    class SpyGrant(RealGrant):
        def __init__(self, *a, **kw):
            seen.append(kw)
            super().__init__(*a, **kw)

    caps = CapabilitySet.of(Capability.FS_DELETE)
    with patch.object(policy_mod, "RoutineGrant", SpyGrant):
        out = reg.explain_call("__snapshot_prune_tick__",
                               capabilities=caps,
                               routine_job="snapshot prune tick")
    assert out["would_allow"] is True
    assert seen, "explain_call did not mint a RoutineGrant"
    assert seen[0].get("clock") is fake


def test_audit_dashboard_and_registry_tool(tmp_path):
    ctx, reg = _ctx()
    _register_ticks(reg, str(tmp_path))
    from nomorals.tools import registry_inspect
    registry_inspect.register(reg)
    caps = CapabilitySet.of(Capability.DB_READ)
    out = reg.call("registry", action="dashboard", actor="devon",
                   capabilities=caps)
    assert out.ok and out.value["modes"]["routine_confirm_mode"] == "scoped"
    assert "__snapshot_prune_tick__" in out.value["routine_ticks"]
    assert "`/registry`" in out.value["text"]
    sim = reg.call("registry", action="simulate",
                   tool="__snapshot_prune_tick__", routine=True,
                   actor="devon", capabilities=caps)
    assert sim.ok and sim.value["would_allow"] is True
    dash = reg.audit_dashboard()
    assert dash["ok"] and "denied_by_tool" in dash


def test_per_job_payload_mode_override(tmp_path):
    """payload routine_mode=confirm opts one job out of the exemption."""
    home = str(tmp_path)
    _seed_store(home)
    ctx, reg = _ctx("scoped")
    _register_ticks(reg, home)
    sched = _scheduler(ctx)
    with pytest.raises(RuntimeError, match="confirmation token"):
        sched._run_tool_report(
            {"tool": "__snapshot_prune_tick__", "args": {},
             "routine_mode": "confirm"},
            job_name="snapshot prune tick", routine=True)
    # and token mode per-job works under a scoped registry
    text, _d, _s = sched._run_tool_report(
        {"tool": "__snapshot_prune_tick__", "args": {},
         "routine_mode": "token"},
        job_name="snapshot prune tick", routine=True)
    assert SnapshotStore(home).get("old1") is None
