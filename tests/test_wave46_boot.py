"""Wave 46 boot wiring: wise self-heal tick/probes + device
takeover natural-language lane wired into PartnerRuntime boot,
intake and shutdown. Fake legs only; no real device/traffic.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

from nomorals.agents.wise_selfheal_boot import (
    BootConfig,
    Probe,
    WiseBootRegistry,
    WiseBootRuntimeMixin,
    WiseBootWiring,
    claim_intent,
    render_reply,
    run_self_proof,
)

OWNER = "stephanie"


@pytest.fixture()
def pkg(tmp_path):
    root = tmp_path / "pkg"
    (root / "alpha").mkdir(parents=True)
    (root / "__init__.py").write_text("")
    (root / "alpha" / "__init__.py").write_text("")
    (root / "alpha" / "engine.py").write_text(
        "class Engine:\n    def heal(self):\n        return True\n")
    return root


@pytest.fixture()
def wiring(tmp_path, pkg):
    notes: list[str] = []
    w = WiseBootWiring(
        BootConfig(owner_id=OWNER,
                   state_dir=str(tmp_path / "state"),
                   package_root=str(pkg),
                   tick_seconds=3600.0),
        notify=notes.append)
    w.notes = notes  # type: ignore[attr-defined]
    yield w
    w.stop()


def started(w):
    out = w.start()
    assert out["ok"], out
    if w._scan_thread is not None:
        w._scan_thread.join(timeout=10)
    return out


# -- boot ----------------------------------------------------------

def test_boot_registers_components_probes_actions(wiring):
    out = started(wiring)
    assert out["device_ready"] is True
    assert out["leg_mode"] == "fake"
    st = wiring.status()
    assert st["started"] and st["tick_thread_alive"]
    assert st["scan"]["modules"] >= 2
    assert {"device_lane", "healer_graph", "tick_thread"} \
        <= set(st["probes"])
    assert {"rebind_device_legs", "rescan_system_map"} \
        <= set(st["healer"]["actions"])
    nodes = wiring.healer.graph.nodes
    for node in ("component:partner-runtime",
                 "component:wise-boot",
                 "component:wise-selfheal",
                 "component:device-takeover"):
        assert node in nodes
    # idempotent boot
    assert wiring.start()["already_started"] is True


def test_boot_disabled_by_owner_switch(tmp_path, pkg):
    w = WiseBootWiring(BootConfig(
        enabled=False, owner_id=OWNER,
        state_dir=str(tmp_path / "s"), package_root=str(pkg)))
    out = w.start()
    assert out == {"ok": True, "enabled": False,
                   "reason": "NM_WISE_BOOT=0"}
    assert w.status()["started"] is False
    assert any(e["event"] == "boot_disabled_by_owner"
               for e in w._journal)


def test_real_legs_refused_by_name_never_silent(tmp_path, pkg):
    w = WiseBootWiring(BootConfig(
        leg_mode="real", owner_id=OWNER,
        state_dir=str(tmp_path / "s"), package_root=str(pkg),
        tick_seconds=3600.0))
    try:
        started(w)
        assert w.status()["device_ready"] is False
        out = w.say("take control", is_owner=True)
        assert out["ok"] is False
        assert "not bound" in out["refused"]
        assert w.doctor()["ok"] is False
        assert any(e["event"] == "leg_mode_refused"
                   for e in w._journal)
    finally:
        w.stop()


def test_state_persists_across_boot(tmp_path, pkg):
    cfg = BootConfig(owner_id=OWNER,
                     state_dir=str(tmp_path / "s"),
                     package_root=str(pkg), tick_seconds=3600.0)
    w1 = WiseBootWiring(cfg)
    started(w1)
    w1.tick()
    w1.stop()
    assert (tmp_path / "s" / "wise-state.json").exists()
    w2 = WiseBootWiring(cfg)
    try:
        out = started(w2)
        assert out["state"]["loaded"] is True
    finally:
        w2.stop()


# -- tick / probes ---------------------------------------------------

def test_tick_runs_probes_into_graph(wiring):
    started(wiring)
    report = wiring.tick()
    assert report["ok"] is True
    assert {r["name"] for r in report["readings"]} >= {
        "device_lane", "healer_graph", "tick_thread"}
    node = wiring.healer.graph.nodes["component:device-takeover"]
    assert node.signals.get("health")
    assert wiring.status()["metrics"]["ticks"] == 1


def test_failing_probe_named_not_silent(wiring):
    started(wiring)
    wiring.register_probe(Probe(
        "boom", "component:boom",
        lambda: (_ for _ in ()).throw(RuntimeError("probe down"))))
    report = wiring.tick()
    assert report["ok"] is False
    bad = [r for r in report["readings"] if r["name"] == "boom"]
    assert bad and "probe down" in bad[0]["error"]
    assert wiring.status()["metrics"]["probe_failures"] == 1
    # tick thread discipline: a second tick still runs
    assert wiring.tick()["readings"]


def test_anticipation_notifies_owner(wiring):
    started(wiring)
    # Falling health signal across ticks -> anticipation path
    # must at minimum journal/notify, never stay silent. Feed
    # the graph directly with a drifting signal.
    import time as _t
    node = "component:device-takeover"
    now = _t.time()
    for i, value in enumerate((1.0, 0.9, 0.8, 0.7, 0.6)):
        wiring.healer.graph.record_signal(
            node, "health", value, threshold=0.5,
            direction="below")
        wiring.healer.graph.nodes[node].signals["health"][-1] = (
            now - (5 - i) * 60, value)
    report = wiring.tick()
    if report["anticipated"]:
        assert wiring.notes, "anticipation must tell the owner"
    assert any(e["event"] == "tick" for e in wiring._journal)


# -- claim predicate: natural language, no hijack --------------------

@pytest.mark.parametrize("text,is_owner,armed,in_dm,claimed", [
    ("take control", True, False, True, True),
    ("/takecontrol", True, False, True, True),
    ("take over this pc please", True, False, True, True),
    ("take control", False, False, True, True),    # named refusal
    ("take control", False, False, False, False),  # group stranger
    ("stop", True, True, True, True),
    ("stop", True, False, True, False),            # not ours unarmed
    ("play collector", True, False, True, False),  # existing games
    ("play collector in the browser", True, False, True, True),
    ("browse example.com", True, False, True, False),
    ("browse example.com in the browser", True, False, True, True),
    ("play collector", True, True, True, True),
    ("browse example.com then click sign in", True, True, True, True),
    ("play collector", False, True, True, False),  # stranger never
    ("hello there", True, True, True, False),
    ("", True, True, True, False),
])
def test_claim_intent(text, is_owner, armed, in_dm, claimed):
    got, reason = claim_intent(text, is_owner=is_owner,
                               armed=armed, in_dm=in_dm)
    assert got is claimed, (text, reason)


# -- device lane through the wiring ----------------------------------

def test_take_control_play_stop_flow(wiring):
    started(wiring)
    refused = wiring.say("play collector in the browser",
                         is_owner=True)
    assert refused["needs_permission"] is True
    ready = wiring.say("take control", is_owner=True)
    assert ready["ok"] and ready["permission"] == "granted"
    assert ready["leg_mode"] == "fake"
    assert wiring.armed is True
    played = wiring.say(
        "play collector in the browser until score 50, carefully",
        is_owner=True)
    assert played["ok"] and played["score"] >= 50
    browsed = wiring.say("browse example.com then click sign in",
                         is_owner=True)
    assert browsed["ok"]
    stopped = wiring.say("stop", is_owner=True)
    assert stopped["ok"] and wiring.armed is False
    # after stop, bare play falls through to existing surfaces
    assert wiring.say("play collector", is_owner=True) is None
    # take control resumes
    assert wiring.say("take control", is_owner=True)["ok"]


def test_stranger_never_granted(wiring):
    started(wiring)
    out = wiring.say("take control", is_owner=False, in_dm=True)
    assert out["ok"] is False and "Only the owner" in out["refused"]
    assert wiring.armed is False
    assert wiring.say("take control", is_owner=False,
                      in_dm=False) is None
    assert wiring.status()["metrics"]["refusals"] == 1


def test_owner_stop_and_render(wiring):
    started(wiring)
    wiring.say("take control", is_owner=True)
    out = wiring.owner_stop()
    assert out["ok"] and wiring.armed is False
    text = render_reply({"permission": "granted",
                         "host": {"flavor": "server"},
                         "games": [{"title": "collector"}],
                         "leg_mode": "fake"})
    assert "fake" in text and "stop" in text


def test_rebind_heal_action_verified(wiring):
    started(wiring)
    wiring.say("take control", is_owner=True)
    act = wiring.healer.actions["rebind_device_legs"]
    assert act.is_root_fix and not act.needs_approval
    out = act.apply()
    assert out["rebound"] is True
    # grants never silently carry over a rebind
    assert wiring.armed is False


# -- tenant isolation --------------------------------------------------

def test_registry_tenant_isolation(tmp_path, pkg):
    reg = WiseBootRegistry()
    a = reg.get_or_create("tenant-a", config=BootConfig(
        owner_id="alice", state_dir=str(tmp_path / "a"),
        package_root=str(pkg), tick_seconds=3600.0))
    b = reg.get_or_create("tenant-b", config=BootConfig(
        owner_id="bob", state_dir=str(tmp_path / "b"),
        package_root=str(pkg), tick_seconds=3600.0))
    try:
        a.start(); b.start()
        a.say("take control", is_owner=True)
        assert a.armed is True and b.armed is False
        assert reg.tenants() == ["tenant-a", "tenant-b"]
        assert a.healer is not b.healer
    finally:
        reg.stop_all()


# -- runtime mixin (duck-typed host, no full runtime boot) ------------

class _Chat:
    platform = "local"
    kind = "dm"
    chat_id = "1"
    key = "local:1"


class _Msg:
    def __init__(self, text, owner=True):
        self.text = text
        self.chat = _Chat()
        self.meta = {"is_owner": owner}


class _Gateway:
    def __init__(self):
        self.sent = []

    def send(self, platform, chat, text, **kw):
        self.sent.append(text)


class _Host(WiseBootRuntimeMixin):
    def __init__(self, tmp_path, pkg):
        self.gateway = _Gateway()
        self._owner_chats = {"local:1"}
        self._cfg = BootConfig(
            owner_id=OWNER, state_dir=str(tmp_path / "s"),
            package_root=str(pkg), tick_seconds=3600.0)

    def _is_owner_sender(self, message):
        return bool(message.meta.get("is_owner"))

    def _wise_boot(self):  # bind test config, same lifecycle
        w = getattr(self, "_wise_boot_wiring", None)
        if w is None:
            w = WiseBootWiring(self._cfg,
                               notify=self._wise_boot_notify)
            self._wise_boot_wiring = w
        return w


def test_runtime_mixin_turn_lifecycle(tmp_path, pkg):
    host = _Host(tmp_path, pkg)
    assert host._start_wise_boot()["ok"] is True
    host._wise_boot_wiring._scan_thread.join(timeout=10)
    assert host._wise_boot_turn(_Msg("hello there")) is False
    assert host.gateway.sent == []
    assert host._wise_boot_turn(_Msg("take control")) is True
    assert "in control" in host.gateway.sent[-1]
    assert host._wise_boot_turn(
        _Msg("play collector in the browser until score 50")) \
        is True
    assert host._wise_boot_turn(_Msg("stop")) is True
    assert "Stopped" in host.gateway.sent[-1]
    host._stop_wise_boot()
    assert host._wise_boot_wiring.status()["started"] is False


def test_runtime_source_wiring_is_minimal_and_present():
    src = Path("nomorals/agents/partner/runtime.py").read_text()
    tree = ast.parse(src)
    assert "WiseBootRuntimeMixin" in src
    assert src.count("self._start_wise_boot()") == 1
    assert src.count("self._stop_wise_boot()") == 1
    assert src.count("self._wise_boot_turn(message)") == 1
    cls = next(n for n in tree.body
               if isinstance(n, ast.ClassDef)
               and n.name == "PartnerRuntime")
    bases = [ast.unparse(b) for b in cls.bases]
    assert "WiseBootRuntimeMixin" in bases


def test_self_proof():
    proof = run_self_proof()
    assert proof["ok"] is True, proof
    assert proof["leg_mode"] == "fake"
    assert proof["live_proof_owed"] is True
