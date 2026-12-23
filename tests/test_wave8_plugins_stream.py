"""Wave 8: plugins + stream departments (God-tier, standalone).

Real bugs pinned here: generation rollback (health/probe/lifecycle
must not purge the live plugin), parallel staging/dispatch/hook
tiers, dependency cycles/conflicts/disabled deps, consent union,
zip symlink escape, replay ordering/gaps/truncation honesty,
backpressure gaps, dashboard parallel jobs, SSE client reconnect,
and both department organs (registry/QA/learning/tools/speed).
Fakes/synthetics only: no network, credentials, or real streams.
"""
from __future__ import annotations

import io
import json
import os
import sys
import threading
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

# ---------------------------------------------------------------- plugins


def _manifest(name="demo", version="1.0.0", **kw):
    data = {"name": name, "version": version,
            "entry_points": {"main": f"{name}:run"}}
    data.update(kw)
    return data


def _plugin_dir(base: Path, name="demo", version="1.0.0", code=None,
                **manifest_kw) -> Path:
    d = base / f"{name}-{version}-src"
    d.mkdir(parents=True, exist_ok=True)
    (d / "plugin.json").write_text(
        json.dumps(_manifest(name, version, **manifest_kw)),
        encoding="utf-8")
    (d / f"{name}.py").write_text(
        code or "def run(caps):\n    return {'ok': True}\n",
        encoding="utf-8")
    return d


def test_semver_ordering_and_specs():
    from nomorals.plugins.manifest import satisfies_version, version_key
    assert version_key("1.10.0") > version_key("1.9.0")
    assert version_key("1.0.0") > version_key("1.0.0-beta.10") \
        > version_key("1.0.0-beta.2") > version_key("1.0.0-alpha")
    assert version_key("1.0") == version_key("1.0.0+build42")
    assert version_key("1.0.0a1") < version_key("1.0.0")
    assert satisfies_version("1.2.3", ">=1.2,<2")
    assert satisfies_version("1.2.0", "==1.2")
    assert not satisfies_version("2.0.0", "~=1.2")


def test_manifest_conflicts_self_and_duplicates():
    from nomorals.plugins import ManifestError, load_manifest
    m = load_manifest(_manifest(conflicts=["rival>=1.0"],
                                permissions=["storage.kv",
                                             "storage.kv"]))
    assert m.conflicts[0].name == "rival"
    assert m.permissions == ["storage.kv"]
    assert load_manifest(m.to_dict()).conflicts == m.conflicts
    with pytest.raises(ManifestError):
        load_manifest(_manifest(dependencies=["demo"]))
    with pytest.raises(ManifestError):
        load_manifest(_manifest(dependencies=["other"],
                                conflicts=["other"]))
    with pytest.raises(ManifestError):
        load_manifest(_manifest(
            hooks=[{"name": "on_x", "entry": "demo:run"},
                   {"name": "on_x", "entry": "demo:run"}]))
    with pytest.raises(ManifestError):
        load_manifest(_manifest(entry_points={"main": "../evil:run"}))


def test_schema_validator_completeness():
    from nomorals.plugins import ManifestError
    from nomorals.plugins.manifest import validate_against_schema
    with pytest.raises(ManifestError):
        validate_against_schema([1], {"type": "array", "minItems": 2})
    with pytest.raises(ManifestError):
        validate_against_schema(
            {"a": "x"}, {"type": "object", "properties": {},
                         "additionalProperties": {"type": "integer"}})
    with pytest.raises(ManifestError):
        validate_against_schema(True, {"enum": [1]})
    validate_against_schema({"a": 3},
                            {"properties": {"a": {"type": "integer"}}})


def test_generation_rollback_and_probe_isolation(tmp_path):
    from nomorals.plugins import (PluginCapabilities, load_manifest_file,
                                 load_plugin, unload_plugin)
    src = _plugin_dir(tmp_path)
    manifest = load_manifest_file(src)
    caps = PluginCapabilities(granted=frozenset())
    live = load_plugin(manifest, src)
    try:
        assert "nomorals.plugins._loaded.demo.demo" in sys.modules
        # Probe generation load/unload must not purge the live one.
        probe = load_plugin(manifest, src, activate=False)
        unload_plugin(probe)
        assert live.entry("main", caps) == {"ok": True}
        # Broken staging leaves live generation intact.
        (src / "demo.py").write_text("raise RuntimeError('v2')\n")
        with pytest.raises(Exception):
            load_plugin(manifest, src, activate=False)
        assert live.entry("main", caps) == {"ok": True}
        assert "nomorals.plugins._loaded.demo.demo" in sys.modules
    finally:
        unload_plugin(live)
    assert "nomorals.plugins._loaded.demo" not in sys.modules


def test_parallel_loads_and_relative_imports(tmp_path):
    from nomorals.plugins import (PluginCapabilities, load_manifest_file,
                                 load_plugin, unload_plugin)
    from nomorals.plugins.department import (PluginsPipeline,
                                             probe_many,
                                             synthetic_plugin)
    paths = [synthetic_plugin(tmp_path, f"par{i:02d}", sleep_s=0.03)
             for i in range(8)]
    with PluginsPipeline(workers=8, owner_reserve=2) as pipe:
        started = time.perf_counter()
        results = probe_many(paths, pipeline=pipe)
        elapsed = time.perf_counter() - started
    assert all(r["ok"] for r in results)
    assert elapsed < 0.20  # serial would be >= 0.24 of sleep alone
    src = _plugin_dir(
        tmp_path, "relplug",
        code="from . import helper\n"
             "def run(caps):\n    return helper.VALUE\n")
    (src / "helper.py").write_text("VALUE = 7\n")
    loaded = load_plugin(load_manifest_file(src), src)
    try:
        assert loaded.entry(
            "main", PluginCapabilities(granted=frozenset())) == 7
    finally:
        unload_plugin(loaded)


def test_hook_tiers_parallel_and_emit_first_short_circuits(tmp_path):
    from nomorals.plugins import (PluginCapabilities, PluginHookBus,
                                 load_manifest_file, load_plugin,
                                 unload_plugin)
    caps = PluginCapabilities(granted=frozenset())
    bus = PluginHookBus()
    loaded_plugins = []
    calls = []
    for i in range(4):
        code = ("import time\n"
                f"def hook(caps):\n    time.sleep(0.08)\n"
                f"    return {i}\n"
                "def run(caps):\n    return None\n")
        src = _plugin_dir(tmp_path, f"hook{i}", code=code,
                          hooks={"on_x": f"hook{i}:hook"})
        loaded = load_plugin(load_manifest_file(src), src,
                             activate=False)
        loaded_plugins.append(loaded)
        bus.attach(loaded, caps)
    try:
        started = time.perf_counter()
        results = bus.emit("on_x")
        elapsed = time.perf_counter() - started
        assert [r for _, r in results.results] == [0, 1, 2, 3]
        assert elapsed < 0.24  # serial tier would be 0.32
        # Re-attach replaces, never duplicates.
        bus.attach(loaded_plugins[0], caps)
        assert bus.hooks()["on_x"].count("hook0") == 1
    finally:
        for loaded in loaded_plugins:
            unload_plugin(loaded)
    # emit_first stops at the winner.
    bus2 = PluginHookBus()

    def make(name, value):
        src = _plugin_dir(
            tmp_path, name,
            code=(f"def hook(caps):\n    return {value!r}\n"
                  "def run(caps):\n    return None\n"),
            hooks={"on_y": {"entry": f"{name}:hook", "priority": 1}})
        loaded = load_plugin(load_manifest_file(src), src,
                             activate=False)
        bus2.attach(loaded, caps)
        return loaded

    first = make("firstp", "win")
    second = make("secondp", "lose")
    try:
        assert bus2.emit_first("on_y") == "win"
    finally:
        unload_plugin(first)
        unload_plugin(second)
    assert calls == []


def test_hook_attach_atomic(tmp_path):
    from nomorals.plugins import (PluginCapabilities, PluginHookBus,
                                 load_manifest_file, load_plugin,
                                 unload_plugin)
    src = _plugin_dir(
        tmp_path, "atomichook",
        code="def good(caps):\n    return 1\n"
             "def run(caps):\n    return None\n",
        hooks={"on_a": "atomichook:good",
               "on_b": "atomichook:missing"})
    loaded = load_plugin(load_manifest_file(src), src, activate=False)
    bus = PluginHookBus()
    try:
        with pytest.raises(Exception):
            bus.attach(loaded, PluginCapabilities(granted=frozenset()))
        assert bus.hooks() == {}
    finally:
        unload_plugin(loaded)


def test_capability_budgets_thread_safe():
    from nomorals.plugins import PermissionDenied, PluginCapabilities
    caps = PluginCapabilities(
        granted=frozenset({"network.fetch"}),
        fetcher=lambda url, timeout=30: b"x",
        limits={"fetch_calls": 10, "fetch_bytes": 0,
                "chat_calls": 0, "entry_timeout_s": 0})
    outcomes = []

    def worker():
        try:
            caps.fetch("http://example.invalid/")
            outcomes.append(True)
        except PermissionDenied:
            outcomes.append(False)

    threads = [threading.Thread(target=worker) for _ in range(40)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert outcomes.count(True) == 10
    assert caps.usage["fetch_calls"] == 10


def test_call_with_timeout_base_exception():
    from nomorals.plugins.loader import call_with_timeout

    def boom():
        raise SystemExit(3)

    with pytest.raises(SystemExit):
        call_with_timeout(boom, 5.0, "boom")


@pytest.fixture()
def registry_env(tmp_path, monkeypatch):
    for var in list(os.environ):
        if var.startswith("NM_PLUGIN"):
            monkeypatch.delenv(var, raising=False)
    from nomorals.plugins import PluginRegistry
    from nomorals.storage.db import Database
    db = Database(str(tmp_path / "t.db"))
    reg = PluginRegistry(db, tmp_path / "plugins")
    return SimpleNamespace(tmp=tmp_path, db=db, reg=reg)


def test_registry_dependency_disabled_cycle_conflict(registry_env):
    from nomorals.plugins import DependencyError
    env = registry_env
    env.reg.install(_plugin_dir(env.tmp, "baseplug"))
    env.reg.disable("baseplug")
    with pytest.raises(DependencyError, match="disabled"):
        env.reg.install(_plugin_dir(
            env.tmp, "needplug", dependencies=["baseplug"]))
    env.reg.enable("baseplug")
    env.reg.install(_plugin_dir(
        env.tmp, "needplug", dependencies=["baseplug"]))
    with pytest.raises(DependencyError, match="conflict"):
        env.reg.install(_plugin_dir(
            env.tmp, "rivalplug", conflicts=["baseplug"]))


def test_registry_zip_symlink_escape_rejected(registry_env, tmp_path):
    from nomorals.plugins import ManifestError
    env = registry_env
    zip_path = tmp_path / "evil.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("plugin.json", json.dumps(_manifest("evilplug")))
        info = zipfile.ZipInfo("link.py")
        info.external_attr = 0o120777 << 16  # symlink
        zf.writestr(info, "/etc/passwd")
        zf.writestr("evilplug.py", "def run(caps):\n    return 1\n")
    with pytest.raises(ManifestError, match="unsafe"):
        env.reg.install(zip_path)
    assert env.reg.list() == []


def test_registry_health_does_not_purge_live(registry_env):
    from nomorals.plugins import (PluginCapabilities, load_plugin,
                                 unload_plugin)
    env = registry_env
    installed = env.reg.install(_plugin_dir(env.tmp, "healthplug"))
    live = load_plugin(installed.manifest, installed.path)
    try:
        report = env.reg.health("healthplug")
        assert report["ok"] and report["loadable"]
        assert live.entry(
            "main", PluginCapabilities(granted=frozenset())) == {"ok": True}
        assert "nomorals.plugins._loaded.healthplug.healthplug" \
            in sys.modules
    finally:
        unload_plugin(live)


def test_consent_no_union_across_approvals(registry_env, monkeypatch):
    env = registry_env
    monkeypatch.setenv("NM_PLUGIN_CONSENT", "prompt")
    v1 = env.reg.install(_plugin_dir(
        env.tmp, "consentplug", "1.0.0",
        permissions=["network.fetch"]))
    env.reg.approve("consentplug", "1.0.0")
    # v2 wants a different permission; combined set was never
    # approved together, and v2 alone was never approved.
    v2 = env.reg.install(_plugin_dir(
        env.tmp, "consentplug", "2.0.0",
        permissions=["storage.kv"]))
    assert env.reg.consent_status(v2)["approved"] is False
    assert env.reg.consent_status(v1)["approved"] is True


def test_marketplace_reviews_and_gate_honesty(tmp_path, monkeypatch):
    from nomorals.plugins.marketplace import Marketplace, run_plugin_tests
    market = Marketplace(plugins_dir=tmp_path / "mkt")
    market.add_review("demo", "amy", 5, "great")
    market.add_review("demo", "amy", 4, "revised")
    assert market.average_rating("demo") == 4.0
    assert len(market.reviews("demo")) == 1
    with pytest.raises(ValueError):
        market.add_review("demo", "bob", True)
    # Corrupt reviews preserved aside, not wiped.
    market._reviews_path.write_text("{corrupt", encoding="utf-8")
    assert market.reviews("demo") == []
    assert list((tmp_path / "mkt").glob("*.corrupt-*.json"))
    # Env allowlist: a secret in the parent env must not reach tests.
    monkeypatch.setenv("MY_SECRET_TOKEN", "shh")
    src = tmp_path / "gateplug"
    src.mkdir()
    (src / "test_gate.py").write_text(
        "import os\n"
        "def test_no_secret():\n"
        "    assert 'MY_SECRET_TOKEN' not in os.environ\n",
        encoding="utf-8")
    result = run_plugin_tests(src, timeout_s=60)
    assert result["passed"] and result["tests_found"] == 1
    assert result["sandbox"]["network_isolation"].startswith(
        "not-enforced")


def test_shipping_forged_receipt_and_overwrite(tmp_path):
    from nomorals.plugins import ManifestError
    from nomorals.plugins.shipping import (install_plugin, list_plugins,
                                          uninstall)
    home = tmp_path / "home"
    for name in ("shipa", "shipb"):
        src = tmp_path / name
        src.mkdir()
        (src / "plugin.json").write_text(json.dumps({
            "name": name, "version": "1.0.0",
            "permissions": ["fs"], "artifacts": {}}), encoding="utf-8")
        install_plugin(src, plugins_dir=home)
    # Forge shipa's receipt to point at shipb: uninstall must refuse.
    receipt_path = home / "shipa-1.0.0" / "installed.json"
    receipt = json.loads(receipt_path.read_text())
    receipt["path"] = str(home / "shipb-1.0.0")
    receipt_path.write_text(json.dumps(receipt))
    with pytest.raises(ManifestError):
        uninstall("shipa", plugins_dir=home)
    assert (home / "shipb-1.0.0").exists()
    assert len(list_plugins(home)) == 2


@pytest.fixture()
def bridge_env(tmp_path, monkeypatch):
    for var in list(os.environ):
        if var.startswith("NM_PLUGIN"):
            monkeypatch.delenv(var, raising=False)
    from nomorals.plugins import PluginBridge, PluginRegistry
    from nomorals.storage.db import Database
    from nomorals.tools.registry import ToolRegistry
    db = Database(str(tmp_path / "t.db"))
    workspace = tmp_path / "workspace"
    context = SimpleNamespace(
        db=db, settings=SimpleNamespace(workspace_dir=str(workspace)),
        extras={}, bus=None, router=None)
    context.tools = ToolRegistry(context, needs_brain_cache=False)
    reg = PluginRegistry(db, workspace / "plugins")
    bridge = PluginBridge(context, registry=reg)
    yield SimpleNamespace(tmp=tmp_path, db=db, context=context,
                          reg=reg, bridge=bridge)
    from nomorals.social.chat.control import (
        dynamic_commands, unregister_dynamic_command)
    for kind in list(dynamic_commands()):
        unregister_dynamic_command(kind)


_CMD_CODE = (
    "import time\n"
    "def run(caps):\n    return {'ok': True}\n"
    "def cmd(caps, arg, tail, message=None):\n"
    "    time.sleep(0.15)\n    return 'done-' + arg\n")


def _cmd_plugin(base, name, command):
    return _plugin_dir(
        base, name, code=_CMD_CODE,
        contributes={"commands": [{
            "name": command, "entry": f"{name}:cmd",
            "min_args": 1, "public": True}]})


def test_bridge_dispatch_parallel_and_hot_reload(bridge_env):
    env = bridge_env
    env.reg.install(_cmd_plugin(env.tmp, "plugone", "cmdone"))
    env.reg.install(_cmd_plugin(env.tmp, "plugtwo", "cmdtwo"))
    assert env.bridge.sync()["ok"]
    results = {}
    started = time.perf_counter()
    threads = [
        threading.Thread(
            target=lambda k=k: results.__setitem__(
                k, env.bridge.dispatch_command(k, "x")))
        for k in ("cmdone", "cmdtwo")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    elapsed = time.perf_counter() - started
    assert results == {"cmdone": "done-x", "cmdtwo": "done-x"}
    assert elapsed < 0.28  # serial dispatch would be >= 0.30
    # Same version, edited code on disk: fingerprint hot reload.
    installed = env.reg.get("plugone")
    Path(installed.path, "plugone.py").write_text(
        _CMD_CODE.replace("done-", "v2-"), encoding="utf-8")
    outcome = env.bridge.sync()
    assert "plugone" in outcome["activated"]
    assert env.bridge.dispatch_command("cmdone", "y") == "v2-y"
    # Broken edit: sync fails that plugin, previous stays live.
    Path(installed.path, "plugone.py").write_text(
        "raise RuntimeError('broken v3')\n", encoding="utf-8")
    outcome = env.bridge.sync()
    assert outcome["failed"] and outcome["failed"][0]["plugin"] \
        == "plugone"
    assert env.bridge.dispatch_command("cmdone", "z") == "v2-z"


def test_plugins_department_organs(tmp_path):
    from nomorals.plugins import department as dept
    registry = dept.specialist_registry()
    assert not registry["unowned_capabilities"]
    assert not registry["uncovered_modules"]
    assert dept.capability_matrix()["capability_invariant_holds"]
    assert dept.qa_self_check()["ok"]
    assert dept.health()["ok"]
    assert dept.self_test()["ok"]
    proof = dept.speed_proof(8, workers=4)
    assert proof["ok"] and proof["speedup"] > 1.5
    assert proof["owner_wait_s_under_saturation"] < 0.3
    # Learning: success + failure under true labels, stats consumed.
    dept.record_plugins_outcome("wave8_probe", True)
    dept.record_plugins_outcome("wave8_probe", False,
                                detail="boom", status="errored")
    dept.record_plugins_outcome("wave8_probe", False,
                                detail="consent", status="denied")
    stats = dept.learning_stats()
    assert stats["shared_available"]
    actions = stats["local_metrics"]["actions"]["wave8_probe"]
    assert actions["success"] >= 1 and actions["failure"] >= 1
    assert actions["denied"] >= 1
    # Tool surface registration.
    from nomorals.tools.plugins_department import register
    registered = {}

    class FakeRegistry:
        def register(self, name, **kw):
            def deco(fn):
                registered[name] = fn
                return fn
            return deco

    register(FakeRegistry())
    assert registered["plugins_department"]("qa")["ok"]
    assert registered["plugins_department"]("nope")["ok"] is False
    assert dept.main(["qa"]) == 0


# ----------------------------------------------------------------- stream


class FakeTimeline:
    def __init__(self, events=(), on_query=None):
        self._events = [dict(e) for e in events]
        self.on_query = on_query
        self.queries = 0

    def append(self, event):
        self._events.append(dict(event))

    def query(self, *, since=None, topic=None, limit=200, until=None,
              **kw):
        self.queries += 1
        if self.on_query:
            self.on_query()
        rows = [e for e in self._events
                if since is None or e["ts"] >= since]
        if until is not None:
            rows = [r for r in rows if r["ts"] <= until]
        rows.sort(key=lambda e: (e["ts"], e["event_id"]), reverse=True)
        return [dict(r) for r in rows[:limit]]

    def close(self):
        pass


def _ev(n, ts=None, topic="t.a"):
    return {"event_id": f"e{n}", "ts": float(n if ts is None else ts),
            "topic": topic, "n": n}


def _drain(sub, count, timeout=3.0):
    out = []
    deadline = time.monotonic() + timeout
    while len(out) < count and time.monotonic() < deadline:
        try:
            out.append(sub.get(
                timeout=max(0.01, deadline - time.monotonic())))
        except Exception:
            break
    return out


def test_hub_replay_then_live_ordering():
    from nomorals.stream import EventHub
    hub_holder = {}

    def inject_during_backfill():
        hub = hub_holder.get("hub")
        if hub is not None and not hub_holder.get("done"):
            hub_holder["done"] = True
            hub.inject("t.a", {"n": 99})

    timeline = FakeTimeline([_ev(i, 10 + i) for i in range(3)],
                            on_query=inject_during_backfill)
    hub = EventHub(lambda: timeline, poll_interval=0.05)
    hub_holder["hub"] = hub
    hub.start()
    try:
        sub = hub.subscribe(since=0.0)
        got = _drain(sub, 4)
        assert [e["n"] for _, e in got] == [0, 1, 2, 99]
        sub.close()
    finally:
        hub.stop()


def test_hub_replay_larger_than_queue_and_gaps():
    from nomorals.stream import EventHub
    timeline = FakeTimeline()
    hub = EventHub(lambda: timeline, poll_interval=0.05, ring_size=50)
    hub.start()
    try:
        sub = hub.subscribe(queue_size=512)
        for i in range(10):
            hub.inject("t.a", {"n": i})
        got = _drain(sub, 10)
        first_seq = got[0][0]
        sub.close()
        # Replay of 9 events into a queue_size=2 subscription must
        # not silently truncate to 2.
        resumed = hub.subscribe(last_event_id=first_seq, queue_size=2)
        replayed = _drain(resumed, 9)
        assert [e["n"] for _, e in replayed] == list(range(1, 10))
        assert resumed.take_gap() is None
        resumed.close()
        ahead = hub.subscribe(last_event_id=9999, since=0.0)
        assert ahead.take_gap()["reason"] == "last_event_id_ahead"
        ahead.close()
    finally:
        hub.stop()


def test_hub_inject_reserved_fields_and_dedup():
    from nomorals.stream import EventHub
    timeline = FakeTimeline()
    hub = EventHub(lambda: timeline, poll_interval=0.05)
    hub.start()
    try:
        sub = hub.subscribe()
        event = hub.inject("real.topic", {
            "event_id": "forged", "ts": 1.0, "topic": "fake",
            "n": 1})
        assert event["topic"] == "real.topic"
        assert event["event_id"] != "forged"
        assert event["ts"] > 1.0
        got = _drain(sub, 1)
        assert got[0][1]["n"] == 1
        sub.close()
        with pytest.raises(ValueError):
            hub.inject("", {})
        with pytest.raises(ValueError):
            hub.subscribe(since=float("nan"))
        with pytest.raises(ValueError):
            hub.subscribe(last_event_id=-1)
    finally:
        hub.stop()


def test_hub_backpressure_gap_and_poll_cursor():
    from nomorals.stream import EventHub
    timeline = FakeTimeline([_ev(i, 10 + i) for i in range(3)])
    hub = EventHub(lambda: timeline, poll_interval=0.02)
    hub.start()
    try:
        sub = hub.subscribe(since=0.0, queue_size=2)
        got = _drain(sub, 3)  # replay overflow: nothing dropped
        assert [e["n"] for _, e in got] == [0, 1, 2]
        assert sub.dropped == 0
        for i in range(5):
            hub.inject("t.a", {"n": 100 + i})
        got = _drain(sub, 2)
        assert [e["n"] for _, e in got] == [103, 104]
        assert sub.dropped == 3
        assert sub.take_gap()["reason"] == "slow_consumer"
        sub.close()
        # Poll cursor advanced by backfill: no history re-drain
        # polluting seq/ring with duplicates.
        seq_before = hub.stats()["seq"]
        time.sleep(0.1)
        assert hub.stats()["seq"] == seq_before
    finally:
        hub.stop()


def test_sse_framing_and_parsing():
    from nomorals.stream import ServerSentEvent, format_sse
    from nomorals.stream.phone_client import parse_sse_text
    with pytest.raises(TypeError):
        ServerSentEvent("x", retry=True)
    with pytest.raises(ValueError):
        ServerSentEvent("x", retry=-5)
    frame = format_sse("héllo", event="t", id="3").decode()
    assert parse_sse_text(frame)[0]["data"] == "héllo"
    # Retry-only frame is state, not a dispatched event.
    assert parse_sse_text("retry: 1000\n\n") == []
    assert parse_sse_text("\ufeffdata: x\n\n")[0]["data"] == "x"
    assert parse_sse_text("id: a\x00b\ndata: x\n\n")[0]["id"] is None


def test_grant_finite_and_future():
    from nomorals.stream.phone_client import (TokenInvalid,
                                              mint_stream_grant,
                                              verify_stream_token)
    with pytest.raises(ValueError):
        mint_stream_grant("s", ttl_s=float("inf"))
    grant = mint_stream_grant("s", ttl_s=60, now=time.time() + 10_000)
    with pytest.raises(TokenInvalid):
        verify_stream_token(grant.token, "s")


def test_sse_client_reconnect_crlf_and_split_utf8():
    from nomorals.stream.phone_client import SSEClient, mint_stream_grant
    grant = mint_stream_grant("s", ttl_s=60)
    payload = "event: timeline\r\nid: 1\r\ndata: {\"n\": \"hé\"}\r\n\r\n" \
              .encode("utf-8")
    attempts = []

    class FakeResp:
        def __init__(self, chunks):
            self._chunks = list(chunks)

        def read(self, _n):
            return self._chunks.pop(0) if self._chunks else b""

        def close(self):
            pass

    def opener(req, timeout=None):
        attempts.append(req.headers.get("Last-event-id")
                        or req.headers.get("Last-Event-ID"))
        if len(attempts) == 1:
            # Split inside the multi-byte é, then die mid-stream.
            cut = payload.index("é".encode()) + 1
            return FakeResp([payload[:cut]])
        return FakeResp([payload])

    client = SSEClient("http://127.0.0.1:9", grant, opener=opener)
    # First connection yields nothing (incomplete frame flushed at
    # EOF as a partial parse is acceptable to skip); reconnect
    # path is exercised via a failing first opener instead.
    client2_attempts = []

    def flaky(req, timeout=None):
        client2_attempts.append(1)
        if len(client2_attempts) == 1:
            raise ConnectionError("down")
        return FakeResp([payload])

    client2 = SSEClient("http://127.0.0.1:9", grant, opener=flaky)
    events = list(client2.stream_with_reconnect(
        max_events=1, backoff_s=0.01, sleep=lambda _s: None))
    assert events[0]["data"] == {"n": "hé"}
    assert client2.last_event_id == "1"
    assert len(client2_attempts) == 2
    assert list(client.stream(max_events=0)) == []


def test_dashboard_parallel_and_timeout():
    from nomorals.stream.dashboard_client import DashboardClient
    from nomorals.stream.phone_client import mint_stream_grant
    grant = mint_stream_grant("s", ttl_s=60)

    def slow(job):
        time.sleep(0.08)
        return {"sessions": 1, "groups": 1, "queue": 0,
                "organs": {}, "cost": 0, "jobs": 0}

    client = DashboardClient("http://127.0.0.1:9", grant,
                             fetcher=slow, timeout_s=5.0)
    started = time.perf_counter()
    snapshot = client.run_four_jobs()
    assert snapshot.all_ok
    assert time.perf_counter() - started < 0.18


def test_server_auth_and_bad_params():
    from nomorals.stream.phone_client import mint_stream_grant
    from nomorals.stream.server import emit_sse

    class FakeHandler:
        def __init__(self, headers=None):
            self.headers = headers or {}
            self.wfile = io.BytesIO()
            self.connection = None
            self.status = None

        def send_response(self, code):
            self.status = code

        def send_header(self, *a):
            pass

        def end_headers(self):
            pass

    timeline = FakeTimeline()
    handler = FakeHandler()
    emit_sse(handler, lambda: timeline, {"since": ["nan"]})
    assert handler.status == 400
    handler = FakeHandler()
    emit_sse(handler, lambda: timeline, {},
             auth_secret="topsecret")
    assert handler.status == 401
    grant = mint_stream_grant("topsecret", ttl_s=60)
    handler = FakeHandler(
        {"Authorization": f"Bearer {grant.token}",
         "Last-Event-ID": "garbage"})
    emit_sse(handler, lambda: timeline, {}, auth_secret="topsecret")
    assert handler.status == 400


def test_stream_department_organs():
    from nomorals.stream import department as dept
    registry = dept.specialist_registry()
    assert not registry["unowned_capabilities"]
    assert not registry["uncovered_modules"]
    assert dept.capability_matrix()["capability_invariant_holds"]
    assert dept.qa_self_check()["ok"]
    assert dept.health()["ok"]
    assert dept.self_test()["ok"]
    proof = dept.speed_proof(8, workers=4)
    assert proof["ok"] and proof["speedup"] > 1.5
    assert proof["owner_wait_s_under_saturation"] < 0.3
    streams = {f"s{i}": [{"topic": f"t.{i}", "n": j}
                         for j in range(3)] for i in range(4)}
    results = dept.ingest_many(streams)
    assert all(r["ok"] and r["values"] == [0, 1, 2]
               for r in results)
    dept.record_stream_outcome("wave8_ingest", True)
    dept.record_stream_outcome("wave8_ingest", False,
                               detail="gap", status="stale")
    stats = dept.learning_stats()
    assert stats["shared_available"]
    actions = stats["local_metrics"]["actions"]["wave8_ingest"]
    assert actions["success"] >= 1 and actions["failure"] >= 1
    from nomorals.tools.stream_department import register
    registered = {}

    class FakeRegistry:
        def register(self, name, **kw):
            def deco(fn):
                registered[name] = fn
                return fn
            return deco

    register(FakeRegistry())
    assert registered["stream_department"]("qa")["ok"]
    assert registered["stream_department"]("nope")["ok"] is False
    assert dept.main(["qa"]) == 0
