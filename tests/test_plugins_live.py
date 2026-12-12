"""Live plugin bridge tests: installed plugins actually run.

Covers manifest completion (entry/aliases/args/capability validation),
PluginBridge sync/tool/command/hook/notify, conflict policies,
consent modes, env caps (0 = unlimited), shipping skill packs, and
the CLI verbs. Probe: a sample plugin installed through the registry
goes live in a real ToolRegistry and answers tool + command calls.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.cmdline.commands.plugin import _cmd_plugin
from nomorals.core.policy import CapabilitySet
from nomorals.plugins import (
    ManifestError,
    PluginBridge,
    PluginRegistry,
    load_manifest,
)
from nomorals.plugins.shipping import install_plugin as ship_install
from nomorals.storage.db import Database
from nomorals.tools.registry import ToolRegistry

CODE = '''
def run(caps):
    return {"ok": True}

def shout_tool(caps, text=""):
    return {"shouted": text.upper(), "perms": sorted(caps.granted)}

def dict_tool(args):
    return {"got": args}

def caps_tool(caps):
    caps.notify("hello owner", title="hi")
    return "notified"

def shout_cmd(caps, arg, tail, message=None):
    return f"SHOUT {arg} {tail}".strip()

def on_ping(caps, payload=""):
    return f"pong:{payload}"
'''


def _plugin_dir(base: Path, name: str = "demo", version: str = "1.0.0",
                manifest_extra: dict | None = None,
                code: str = CODE) -> Path:
    d = base / f"{name}-{version}-src"
    d.mkdir(parents=True, exist_ok=True)
    manifest = {
        "name": name, "version": version,
        "description": "demo live plugin", "author": "test",
        "entry_points": {"main": "demo:run"},
        "permissions": ["notify.send"],
        "hooks": {"on_ping": "demo:on_ping"},
        "contributes": {
            "commands": [{
                "name": "shout", "title": "Shout",
                "description": "shouts", "entry": "demo:shout_cmd",
                "aliases": ["yell"], "usage": "/shout <text>",
                "min_args": 1, "public": True}],
            "tools": [
                {"name": "shout_tool", "description": "shouts text",
                 "entry": "demo:shout_tool",
                 "schema": {"type": "object",
                            "properties": {"text": {"type": "string"}},
                            "required": ["text"]}},
                {"name": "dict_tool", "description": "dict shape",
                 "entry": "demo:dict_tool",
                 "schema": {"type": "object", "properties": {}}},
                {"name": "caps_tool", "description": "caps shape",
                 "entry": "demo:caps_tool",
                 "schema": {"type": "object", "properties": {}}},
            ],
        },
    }
    manifest.update(manifest_extra or {})
    (d / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
    (d / "demo.py").write_text(code, encoding="utf-8")
    return d


@pytest.fixture()
def env(tmp_path, monkeypatch):
    for var in list(os.environ):
        if var.startswith("NM_PLUGIN"):
            monkeypatch.delenv(var, raising=False)
    db = Database(str(tmp_path / "t.db"))
    workspace = tmp_path / "workspace"
    context = SimpleNamespace(
        db=db, settings=SimpleNamespace(workspace_dir=str(workspace)),
        extras={}, bus=None, router=None)
    context.tools = ToolRegistry(context, needs_brain_cache=False)
    reg = PluginRegistry(db, workspace / "plugins")
    bridge = PluginBridge(context, registry=reg)
    yield SimpleNamespace(tmp=tmp_path, db=db, context=context, reg=reg,
                          bridge=bridge, workspace=workspace)
    # Plugin-contributed kinds register into the global catalog;
    # a test must not leak them into later census/help tests.
    from nomorals.social.chat.control import (
        dynamic_commands, unregister_dynamic_command)
    for kind in list(dynamic_commands()):
        unregister_dynamic_command(kind)


# ── manifest completion ─────────────────────────────────────────────

def _base(**kw):
    data = {"name": "demo", "version": "1.0.0",
            "entry_points": {"main": "m:f"}}
    data.update(kw)
    return data


def test_manifest_parses_contributions_into_dataclasses():
    m = load_manifest(_base(contributes={
        "commands": [{"name": "shout", "entry": "m:cmd",
                      "aliases": ["yell"], "min_args": 1, "max_args": 3,
                      "usage": "/shout x", "public": True}],
        "tools": [{"name": "shout_tool", "entry": "m:tool",
                   "capability": "net.out", "kind": "net",
                   "confirm": True,
                   "schema": {"type": "object", "properties": {}}}]}))
    cmd, tool = m.commands[0], m.tools[0]
    assert cmd.entry == "m:cmd" and cmd.aliases == ["yell"]
    assert cmd.min_args == 1 and cmd.max_args == 3 and cmd.public
    assert tool.capability == "net.out" and tool.kind == "net"
    assert tool.confirm is True and tool.callable
    # round-trip keeps everything
    m2 = load_manifest(m.to_dict())
    assert m2.commands == m.commands and m2.tools == m.tools


def test_manifest_legacy_missing_entry_warns_uncallable():
    m = load_manifest(_base(contributes={
        "commands": [{"name": "shout"}],
        "tools": [{"name": "shout_tool"}]}))
    assert not m.commands[0].callable and not m.tools[0].callable
    assert len(m.warnings) == 2
    assert all("uncallable" in w for w in m.warnings)


@pytest.mark.parametrize("contributes", [
    {"commands": [{"name": "Bad Name", "entry": "m:f"}]},
    {"commands": [{"name": "ok", "aliases": ["ok"], "entry": "m:f"}]},
    {"commands": [{"name": "dup", "entry": "m:f"},
                  {"name": "dup", "entry": "m:g"}]},
    {"tools": [{"name": "dup", "entry": "m:f"},
               {"name": "dup", "entry": "m:g"}]},
    {"tools": [{"name": "Bad-Tool!", "entry": "m:f"}]},
    {"tools": [{"name": "ok_tool", "entry": "m:f",
                "capability": "Not A Capability"}]},
    {"tools": [{"name": "ok_tool", "entry": "m:f", "kind": "Bad Kind"}]},
    {"tools": [{"name": "ok_tool", "entry": "m:f", "confirm": "maybe"}]},
    {"tools": [{"name": "ok_tool", "entry": "m:f",
                "schema": {"type": "string"}}]},
    {"tools": [{"name": "ok_tool", "entry": "m:f",
                "schema": {"type": "object",
                           "properties": {"x": {"type": "nope"}}}}]},
    {"tools": [{"name": "ok_tool", "entry": "m:f",
                "schema": {"type": "object", "required": "x"}}]},
    {"commands": [{"name": "ok", "entry": "m:f",
                   "min_args": 3, "max_args": 1}]},
    {"bogus_kind": [{"name": "ok"}]},
])
def test_manifest_rejects_bad_contributions(contributes):
    with pytest.raises(ManifestError):
        load_manifest(_base(contributes=contributes))


def test_manifest_limits_zero_is_unlimited():
    m = load_manifest(_base(limits={"entry_timeout_s": 0,
                                    "fetch_bytes": 0}))
    assert m.limits["entry_timeout_s"] == 0
    with pytest.raises(ManifestError):
        load_manifest(_base(limits={"entry_timeout_s": -1}))


# ── bridge live ─────────────────────────────────────────────────────

def test_bridge_sync_registers_tool_and_dispatches_command(env):
    env.reg.install(_plugin_dir(env.tmp))
    outcome = env.bridge.sync()
    assert outcome["ok"] and outcome["activated"] == ["demo"]

    # tool live in the real registry, callable through its gates
    spec = env.context.tools.get("shout_tool")
    assert spec is not None
    assert spec.capability == "plugin.demo"  # notify.send → extension
    result = env.context.tools.call(
        "shout_tool", actor="devon",
        capabilities=CapabilitySet.all(), text="hey")
    assert result.ok, result
    assert result.value["shouted"] == "HEY"
    assert result.value["perms"] == ["notify.send"]

    # graceful entry shapes
    assert env.context.tools.call(
        "dict_tool", capabilities=CapabilitySet.all(), a=1).value == \
        {"got": {"a": 1}}
    assert env.context.tools.call(
        "caps_tool", capabilities=CapabilitySet.all()).value == "notified"
    # notify queued honestly (no notifier wired)
    status = env.bridge.status()
    assert status["notifications"]["queued"][0]["text"] == "hello owner"
    assert status["notifications"]["notifier_wired"] is False

    # commands + aliases + arg validation
    commands = env.bridge.commands()
    assert commands["shout"]["plugin"] == "demo"
    assert commands["shout"]["public"] is True
    assert commands["shout"]["min_args"] == 1
    assert env.bridge.dispatch_command("shout", "hello", "world") == \
        "SHOUT hello world"
    assert env.bridge.dispatch_command("yell", "hello", "") == "SHOUT hello"
    assert env.bridge.dispatch_command("shout", "", "") == \
        "usage: /shout <text>"
    assert env.bridge.dispatch_command("nope", "", "") is None

    # hooks attached + emit
    assert env.bridge.status()["hooks"] == {"on_ping": ["demo"]}
    results = env.bridge.emit("on_ping", "x")
    assert results.results == [("demo", "pong:x")]

    # tools() / list_plugins() / status shape
    tools = {t["name"]: t for t in env.bridge.tools()}
    assert tools["shout_tool"]["registered_name"] == "shout_tool"
    listed = env.bridge.list_plugins()
    assert listed[0]["active"] is True
    assert listed[0]["consent"]["granted"] == ["notify.send"]


def test_bridge_deactivate_unregisters(env):
    env.reg.install(_plugin_dir(env.tmp))
    env.bridge.sync()
    assert env.context.tools.get("shout_tool") is not None
    outcome = env.bridge.deactivate("demo")
    assert outcome["ok"] and outcome["was_active"] is True
    assert env.context.tools.get("shout_tool") is None
    assert env.bridge.commands() == {}
    assert env.bridge.dispatch_command("shout", "x", "") is None
    assert env.reg.get("demo").enabled is False
    # re-activate goes live again
    assert env.bridge.activate("demo")["ok"]
    assert env.context.tools.get("shout_tool") is not None


def test_bridge_sync_picks_up_disable_and_latest_version(env):
    env.reg.install(_plugin_dir(env.tmp, version="1.0.0"))
    env.reg.install(_plugin_dir(env.tmp, version="1.1.0"))
    env.bridge.sync()
    assert env.bridge.list_plugins()[0]["version"] == "1.1.0"
    assert env.bridge.status()["active"] == ["demo"]
    env.reg.disable("demo", "1.1.0")
    env.reg.disable("demo", "1.0.0")
    outcome = env.bridge.sync()
    assert outcome["deactivated"] == ["demo"]
    assert env.context.tools.get("shout_tool") is None


def test_bridge_broken_plugin_rolls_back_others_live(env):
    bad = _plugin_dir(env.tmp, name="broken", manifest_extra={
        "contributes": {"tools": [{
            "name": "broken_tool", "entry": "demo:missing_fn",
            "schema": {"type": "object", "properties": {}}}]},
        "hooks": {}})
    env.reg.install(bad)
    env.reg.install(_plugin_dir(env.tmp))
    outcome = env.bridge.sync()
    assert outcome["activated"] == ["demo"]
    assert [f["plugin"] for f in outcome["failed"]] == ["broken"]
    assert env.context.tools.get("broken_tool") is None
    assert env.bridge.failures and \
        env.bridge.failures[0]["plugin"] == "broken"


def test_bridge_uncallable_contributions_surfaced(env):
    src = _plugin_dir(env.tmp, manifest_extra={
        "hooks": {},
        "contributes": {
            "commands": [{"name": "ghost", "title": "Ghost"}],
            "tools": [{"name": "ghost_tool"}]}})
    env.reg.install(src)
    assert env.bridge.sync()["ok"]
    assert env.bridge.commands()["ghost"]["callable"] is False
    assert "uncallable" in env.bridge.dispatch_command("ghost", "", "")
    tools = {t["name"]: t for t in env.bridge.tools()}
    assert tools["ghost_tool"]["callable"] is False
    assert env.bridge.list_plugins()[0]["warnings"]


# ── conflicts ───────────────────────────────────────────────────────

def _install_conflicting(env):
    env.context.tools.register(
        "shout_tool", lambda **kw: "builtin",
        description="builtin", capability="fs.read", kind="read")
    env.reg.install(_plugin_dir(env.tmp))


def test_conflict_refuse_default(env):
    _install_conflicting(env)
    outcome = env.bridge.sync()
    assert outcome["activated"] == ["demo"]  # rest of plugin lives
    spec = env.context.tools.get("shout_tool")
    assert spec.description == "builtin"  # incumbent stands
    assert env.bridge.conflicts[0]["resolution"].startswith("refused")
    tools = {t["name"]: t for t in env.bridge.tools()}
    assert tools["shout_tool"]["registered_name"] is None
    assert "refused" in tools["shout_tool"]["error"]
    # command still dispatched
    assert env.bridge.dispatch_command("shout", "x", "") == "SHOUT x"


def test_conflict_namespace(env, monkeypatch):
    monkeypatch.setenv("NM_PLUGIN_CONFLICT", "namespace")
    _install_conflicting(env)
    env.bridge.sync()
    assert env.context.tools.get("demo_shout_tool") is not None
    assert env.context.tools.get("shout_tool").description == "builtin"
    env.bridge.deactivate("demo")
    assert env.context.tools.get("demo_shout_tool") is None


def test_conflict_plugin_wins_restores(env, monkeypatch):
    monkeypatch.setenv("NM_PLUGIN_CONFLICT", "plugin_wins")
    _install_conflicting(env)
    env.bridge.sync()
    result = env.context.tools.call(
        "shout_tool", capabilities=CapabilitySet.all(), text="hey")
    assert result.value["shouted"] == "HEY"
    env.bridge.deactivate("demo")
    restored = env.context.tools.get("shout_tool")
    assert restored is not None and restored.description == "builtin"


# ── capability derivation ───────────────────────────────────────────

def test_capability_derived_from_permissions(env):
    src = _plugin_dir(env.tmp, manifest_extra={
        "permissions": ["network.fetch"]})
    env.reg.install(src)
    env.bridge.sync()
    assert env.context.tools.get("shout_tool").capability == "net.out"


def test_capability_declared_wins(env):
    extra = {"contributes": {"tools": [{
        "name": "shout_tool", "entry": "demo:shout_tool",
        "capability": "db.read", "kind": "read",
        "schema": {"type": "object", "properties": {}}}]},
        "hooks": {}}
    env.reg.install(_plugin_dir(env.tmp, manifest_extra=extra))
    env.bridge.sync()
    assert env.context.tools.get("shout_tool").capability == "db.read"


# ── timeout / caps ──────────────────────────────────────────────────

SLOW_CODE = CODE + '''
import time
def slow_tool(caps):
    time.sleep(0.6)
    return "slow done"
'''


def _slow_plugin(env, limits):
    extra = {"hooks": {}, "limits": limits,
             "contributes": {"tools": [{
                 "name": "slow_tool", "entry": "demo:slow_tool",
                 "schema": {"type": "object", "properties": {}}}]},
             "permissions": []}
    env.reg.install(_plugin_dir(env.tmp, manifest_extra=extra,
                                code=SLOW_CODE))
    env.bridge.sync()
    return env.context.tools.get("slow_tool").fn


def test_entry_timeout_enforced(env):
    fn = _slow_plugin(env, {"entry_timeout_s": 0.05})
    with pytest.raises(Exception) as excinfo:
        fn()
    assert "exceeded" in str(excinfo.value)


def test_entry_timeout_zero_unlimited(env):
    fn = _slow_plugin(env, {"entry_timeout_s": 0})
    assert fn() == "slow done"


def test_entry_timeout_env_override_unlimited(env, monkeypatch):
    monkeypatch.setenv("NM_PLUGIN_ENTRY_TIMEOUT_S", "0")
    fn = _slow_plugin(env, {"entry_timeout_s": 0.05})
    assert fn() == "slow done"


def test_size_caps_env_unlimited(env, monkeypatch):
    monkeypatch.setenv("NM_PLUGIN_MAX_BYTES", "10")
    with pytest.raises(Exception):
        env.reg.install(_plugin_dir(env.tmp))
    monkeypatch.setenv("NM_PLUGIN_MAX_BYTES", "0")
    plugin = env.reg.install(_plugin_dir(env.tmp))
    assert plugin.name == "demo"


def test_fetch_bytes_budget(env, monkeypatch):
    from nomorals.plugins import PluginCapabilities
    caps = PluginCapabilities(
        granted=frozenset({"network.fetch"}), plugin_name="demo",
        fetcher=lambda url, timeout=30: b"x" * 100,
        limits={"fetch_bytes": 150, "fetch_calls": 0})
    assert len(caps.fetch("https://example.com")) == 100
    with pytest.raises(Exception):
        caps.fetch("https://example.com")
    monkeypatch.setenv("NM_PLUGIN_FETCH_BYTES", "0")
    caps2 = PluginCapabilities(
        granted=frozenset({"network.fetch"}), plugin_name="demo",
        fetcher=lambda url, timeout=30: b"x" * 100,
        limits={"fetch_bytes": 150, "fetch_calls": 0})
    assert len(caps2.fetch("https://example.com")) == 100
    assert len(caps2.fetch("https://example.com")) == 100


# ── consent ─────────────────────────────────────────────────────────

def test_consent_prompt_blocks_until_approved(env, monkeypatch):
    monkeypatch.setenv("NM_PLUGIN_CONSENT", "prompt")
    plugin = env.reg.install(_plugin_dir(env.tmp))
    assert plugin.enabled is False  # lands disabled, pending
    status = env.reg.consent_status(plugin)
    assert status["pending"] is True and status["granted"] == []
    with pytest.raises(Exception):
        env.reg.enable("demo")
    outcome = env.bridge.sync()
    assert outcome["activated"] == []  # disabled: not live
    env.reg.approve("demo")
    assert env.bridge.activate("demo")["ok"]
    assert env.context.tools.get("shout_tool") is not None
    assert env.bridge.list_plugins()[0]["consent"]["approved"] is True


def test_consent_manifest_records_grant(env):
    plugin = env.reg.install(_plugin_dir(env.tmp))
    status = env.reg.consent_status(plugin)
    assert status["mode"] == "manifest" and status["approved"]
    assert status["granted"] == ["notify.send"]


# ── shipping skill packs ────────────────────────────────────────────

def test_skill_packs_surfaced_in_status(env):
    pack = env.tmp / "pack-src"
    (pack / "skills").mkdir(parents=True)
    (pack / "skills" / "greet.md").write_text("# Greet\n", encoding="utf-8")
    (pack / "plugin.json").write_text(json.dumps({
        "name": "skillpack", "version": "1.0.0",
        "permissions": ["fs"],
        "artifacts": {"skill_packs": [{"path": "skills"}]},
    }), encoding="utf-8")
    ship_install(pack, plugins_dir=env.workspace / "plugins")
    status = env.bridge.status()
    assert len(status["skill_packs"]) == 1
    files = status["skill_packs"][0]["skill_files"]
    assert len(files) == 1 and files[0].endswith("greet.md")
    assert Path(files[0]).is_file()


# ── notify delivery ─────────────────────────────────────────────────

def test_notify_delivers_via_context_notifier(env):
    sent = []
    env.context.notifier = lambda body, title="": sent.append((body, title))
    env.reg.install(_plugin_dir(env.tmp))
    env.bridge.sync()
    env.context.tools.call("caps_tool", capabilities=CapabilitySet.all())
    assert sent and "hello owner" in sent[0][0]
    assert env.bridge.status()["notifications"]["delivered"] == 1
    assert env.bridge.status()["notifications"]["queued"] == []


# ── CLI verbs ───────────────────────────────────────────────────────

def _args(task, json_out=False):
    return SimpleNamespace(task=list(task), json=json_out)


def test_cli_verbs(env, capsys):
    env.reg.install(_plugin_dir(env.tmp))
    ctx = env.context
    assert _cmd_plugin(_args(["health", "demo"]), ctx) == 0
    assert "shout_tool" in capsys.readouterr().out
    assert _cmd_plugin(_args(["search", "demo"]), ctx) == 0
    assert "demo" in capsys.readouterr().out
    assert _cmd_plugin(_args(["status"]), ctx) == 0
    assert "plugin status" in capsys.readouterr().out
    assert _cmd_plugin(_args(["status"], json_out=True), ctx) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["live"] is False  # no bridge on this context
    assert payload["plugins"][0]["name"] == "demo"
    assert _cmd_plugin(_args(["sync"]), ctx) == 0
    assert "no resident bridge" in capsys.readouterr().out
    assert _cmd_plugin(_args(["config", "get", "demo"]), ctx) == 0
    capsys.readouterr()
    assert _cmd_plugin(
        _args(["config", "set", "demo", "loud", "true"]), ctx) == 0
    assert json.loads(capsys.readouterr().out)["loud"] is True
    assert _cmd_plugin(_args(["config", "get", "demo", "loud"]), ctx) == 0
    assert json.loads(capsys.readouterr().out) is True
    assert _cmd_plugin(_args(["approve", "demo"]), ctx) == 0
    assert "approved demo" in capsys.readouterr().out


def test_cli_upgrade_and_bridge_status(env, capsys):
    env.reg.install(_plugin_dir(env.tmp, version="1.0.0"))
    env.context.plugins_bridge = env.bridge
    env.bridge.sync()
    assert _cmd_plugin(_args(["status"], json_out=True),
                       env.context) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["live"] is True and payload["active"] == ["demo"]
    src = _plugin_dir(env.tmp, version="1.1.0")
    assert _cmd_plugin(_args(["upgrade", str(src)]), env.context) == 0
    out = capsys.readouterr().out
    assert "upgraded demo to 1.1.0" in out
    assert env.bridge.list_plugins()[0]["version"] == "1.1.0"
    assert _cmd_plugin(_args(["sync"]), env.context) == 0
    assert "sync:" in capsys.readouterr().out
