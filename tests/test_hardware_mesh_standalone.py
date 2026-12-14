"""Standalone round #19: hardware + hub + native + offline + os + power + mesh.

Every new surface is exercised end-to-end here: the seven brain
tools, the chat mixin, the CLI parsers/commands, the revived power
tick job, the configurable hub/mesh/power caps, and the dormant
registry cleanup. Hardware tests are honest about the box they run
on: no Kinect SDK here means the probe must *report* the missing SDK
by name, never fake a device.
"""

import json
import os
import sys
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest

from nomorals.tools.registry import ToolRegistry


def _builtins():
    reg = ToolRegistry()
    reg.register_builtins()
    return reg


# ── kinect ────────────────────────────────────────────────────────────

def test_kinect_status_reports_missing_sdk_honestly():
    from nomorals.tools.kinect import kinect_sync

    result = kinect_sync(action="status")
    # This box has no Kinect SDK: the probe must say so by name.
    assert result["sdk_present"] is False
    assert result["device_count"] == 0
    assert result["sdk_error"]
    assert "No Kinect SDK" in (result.get("summary") or "")
    assert result["simulated"] is False


def test_kinect_info_and_parity_no_device_needed():
    from nomorals.tools.kinect import kinect_sync

    info = kinect_sync(action="info")
    assert info["sdk_present"] is False
    assert info["device_count"] == 0
    parity = kinect_sync(action="parity")
    assert parity["total"] > 0
    assert parity["passed"] + len(parity["skipped"]) <= parity["total"]
    assert "passed" in parity


def test_kinect_unknown_action_is_named():
    from nomorals.tools.kinect import kinect_sync

    result = kinect_sync(action="teleport")
    assert result["ok"] is False
    assert "teleport" in result["error"]


# ── mesh (temp home so the shared DB is isolated) ─────────────────────

@pytest.fixture
def _tmp_home(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / ".nomorals"))
    monkeypatch.delenv("NM_HUB_URL", raising=False)
    monkeypatch.delenv("NM_HUB_TOKEN", raising=False)
    return tmp_path


def test_mesh_round_trip_local(_tmp_home):
    from nomorals.tools.mesh import mesh_sync

    reg = mesh_sync(action="register", node="phone",
                    params={"platform": "termux",
                            "capabilities": ["camera"]})
    assert reg["ok"] is True
    node_id = reg["node"]["node_id"]
    assert mesh_sync(action="heartbeat", node=node_id)["ok"] is True
    nodes = mesh_sync(action="nodes")
    assert nodes["ok"] is True
    assert any(n["node_id"] == node_id for n in nodes["nodes"])
    disp = mesh_sync(action="dispatch", params={
        "task_type": "echo", "payload": {"msg": "hi"},
        "target_node": node_id})
    assert disp["ok"] is True
    job_id = disp["job_id"]
    polled = mesh_sync(action="poll", node=node_id)
    assert polled["ok"] is True
    assert any(t["job_id"] == job_id for t in polled["tasks"])
    assert mesh_sync(action="complete",
                     params={"job_id": job_id, "result": "done"})["ok"] is True
    pending = mesh_sync(action="pending")
    assert pending["ok"] is True
    assert all(t["job_id"] != job_id for t in pending["tasks"])
    stats = mesh_sync(action="stats")
    assert stats["ok"] is True


def test_mesh_payload_cap_configurable(_tmp_home, monkeypatch):
    from nomorals.tools.mesh import mesh_sync

    # Default 1 MiB: a 2 MiB payload is refused by name.
    big = {"blob": "x" * (2 * 1024 * 1024)}
    refused = mesh_sync(action="dispatch",
                        params={"task_type": "big", "payload": big})
    assert refused["ok"] is False
    assert "limit" in refused["error"]
    # 0 = unlimited: the same payload now queues.
    monkeypatch.setenv("NM_MESH_MAX_PAYLOAD_BYTES", "0")
    allowed = mesh_sync(action="dispatch",
                        params={"task_type": "big", "payload": big})
    assert allowed["ok"] is True


# ── hub server ────────────────────────────────────────────────────────

def test_hub_config_defaults_and_env(monkeypatch):
    from nomorals.hub.server import hub_config

    monkeypatch.delenv("NM_HUB_MAX_BODY_BYTES", raising=False)
    monkeypatch.delenv("NM_HUB_PULL_MAX_LIMIT", raising=False)
    cfg = hub_config()
    assert cfg["max_body_bytes"] == 8 * 1024 * 1024
    assert cfg["pull_max_limit"] == 5000
    assert cfg["max_wait_seconds"] == 60.0
    monkeypatch.setenv("NM_HUB_MAX_BODY_BYTES", "0")
    monkeypatch.setenv("NM_HUB_PULL_MAX_LIMIT", "0")
    cfg = hub_config()
    assert cfg["max_body_bytes"] == 0
    assert cfg["pull_max_limit"] == 0


def test_hub_server_serves_and_stops(tmp_path):
    from nomorals.hub.server import HubServer
    from nomorals.storage.db import Database

    db = Database(str(tmp_path / "hub.db"))
    server = HubServer(db, host="127.0.0.1", port=0, token="test-token",
                       max_body_bytes=0, pull_max_limit=0)
    assert server.max_body_bytes == 0
    assert server.pull_max_limit == 0
    # pull limit 0 = unlimited: no upper clamp.
    assert server._pull_limit({"limit": ["999999"]}, hi=0) == 999999
    assert server._pull_limit({"limit": ["10"]}, hi=5000) == 10
    assert server._pull_limit({"limit": ["999999"]}, hi=5000) == 5000
    server.start(background=True)
    try:
        assert server.status_dict()["running"] is True
        with urllib.request.urlopen(server.url + "/health",
                                    timeout=5) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        assert body.get("status") in ("ok", "SERVING") or "components" in body \
            or resp.status == 200
    finally:
        server.stop()
    assert server.status_dict()["running"] is False
    db.close()


def test_hub_server_tool_status_and_config():
    from nomorals.tools.hub_server import hub_server_sync

    status = hub_server_sync(action="status")
    assert status["ok"] is True
    assert status["running"] is False  # nothing started in this process
    assert "serve" in status["note"]
    config = hub_server_sync(action="config")
    assert config["ok"] is True
    assert config["config"]["max_body_bytes"] == 8 * 1024 * 1024


# ── native ────────────────────────────────────────────────────────────

def test_native_tool_status_names_backends():
    from nomorals.tools.native_kernels import native_sync

    result = native_sync(action="status")
    assert result["ok"] is True
    assert result["backend"] in ("native-cpp", "pure-python")
    assert set(result["kernels"]) == {"mlp", "bpe", "mem"}
    for block in result["kernels"].values():
        assert block["backend"] in ("native-cpp", "pure-python")


def test_native_tool_benchmark_agrees():
    from nomorals.tools.native_kernels import native_sync

    result = native_sync(action="benchmark")
    assert result["ok"] is True
    assert result["benchmark"]["vectors"] > 0
    assert result["agreement"] is True


# ── offline ───────────────────────────────────────────────────────────

def test_offline_tool_status_matrix_queue():
    from nomorals.tools.offline import offline_sync

    status = offline_sync(action="status")
    assert status["ok"] is True
    assert status["queue"]["total"] == 0
    assert "live_connectivity" in status
    matrix = offline_sync(action="matrix")
    assert matrix["ok"] is True
    assert len(matrix["matrix"]) > 0
    assert all("feature" in row and "level" in row
               for row in matrix["matrix"])
    queue = offline_sync(action="queue")
    assert queue["ok"] is True
    assert queue["total"] == 0


# ── power (revival) ───────────────────────────────────────────────────

def test_power_tool_status_scheduler_enqueue_poll(_tmp_home):
    from nomorals.tools.power import power_sync

    status = power_sync(action="status")
    assert status["ok"] is True
    # System-profile lane: the tool status now measures with the real
    # sampler (ResourceManager, like `nm power battery`) instead of
    # the sampler-less fail-open monitor. The level is the live
    # measurement (0-4 with the machine's actual pressure), never a
    # hardcoded 0, and the fail-open reason is gone.
    assert status["degradation_level"] in (0, 1, 2, 3, 4)
    assert "no sampler configured" not in " ".join(status["reasons"])
    assert "battery_pct" in status
    sched = power_sync(action="scheduler")
    assert sched["ok"] is True
    assert sched["pending"] == {"light": 0, "medium": 0, "heavy": 0}
    enq = power_sync(action="enqueue", params={
        "task_type": "test-work", "power_class": "light",
        "tier": "background"})
    assert enq["ok"] is True
    job_id = enq["job_id"]
    polled = power_sync(action="poll", params={"worker": "test"})
    assert polled["ok"] is True
    assert any(t["job_id"] == job_id for t in polled["tasks"])
    assert power_sync(action="complete",
                      params={"job_id": job_id})["ok"] is True
    after = power_sync(action="scheduler")
    assert after["pending"] == {"light": 0, "medium": 0, "heavy": 0}


def test_power_tick_job_registers_and_runs(_tmp_home):
    from nomorals.power.jobs import (POWER_JOB, POWER_TOOL,
                                     ensure_power_tick_job,
                                     run_power_tick_once)

    class FakeScheduler:
        def __init__(self):
            self.jobs = []

        def list_jobs(self):
            return list(self.jobs)

        def add(self, name, spec, kind, payload, routine=False):
            job = {"id": f"job-{len(self.jobs)}", "name": name,
                   "spec": spec, "kind": kind, "payload": payload,
                   "routine": routine}
            self.jobs.append(job)
            return job

        def remove(self, job_id):
            self.jobs = [j for j in self.jobs if j["id"] != job_id]

    sched = FakeScheduler()
    job = ensure_power_tick_job(sched)
    assert job is not None
    assert job["name"] == POWER_JOB
    assert job["payload"]["tool"] == POWER_TOOL
    # Idempotent: second ensure returns the same job, no duplicate.
    assert ensure_power_tick_job(sched) is job
    assert len(sched.jobs) == 1
    tick = run_power_tick_once()
    assert tick["ok"] is True
    # The live monitor reads this box as it is right now (memory
    # pressure varies run to run): light always flows, heavier
    # classes flow only when the monitor says the box can carry
    # them, and any deferral names its reason. That is the organ
    # working, not failing.
    assert tick["flowing_classes"][0] == "light"
    assert set(tick["flowing_classes"]) <= {"light", "medium", "heavy"}
    if tick["flowing_classes"] != ["light", "medium", "heavy"]:
        assert tick["power"]["reasons"]
    assert tick["deferred"] == {"heavy": 0, "medium": 0}
    # With a fail-open monitor (no sampler) everything flows.
    from nomorals.power.monitor import PowerMonitor
    open_tick = run_power_tick_once(monitor=PowerMonitor())
    assert open_tick["ok"] is True
    assert open_tick["flowing_classes"] == ["light", "medium", "heavy"]


def test_power_config_env_overrides(monkeypatch):
    from nomorals.power.config import power_config, scheduler_kwargs

    assert power_config()["deferral_backoff_cap"] == 1800.0
    monkeypatch.setenv("NM_POWER_DEFERRAL_BACKOFF_CAP", "0")
    monkeypatch.setenv("NM_POWER_MAX_DEFERRALS", "0")
    cfg = scheduler_kwargs()
    assert cfg["deferral_backoff_cap"] == 0.0
    assert cfg["max_deferrals"] == 0  # 0 = never escalate on count


# ── devon os ──────────────────────────────────────────────────────────

def test_devon_os_tool_no_live_kernel_is_honest():
    from nomorals.os.kernel import live_kernel, register_live_kernel
    from nomorals.tools.devon_os import devon_os_sync

    assert live_kernel() is None
    result = devon_os_sync(action="status")
    assert result["ok"] is False
    assert "no live kernel" in result["error"]
    assert "run_chat_bot" in result["fix"]
    # Snapshots work without a live kernel (on-disk state).
    snaps = devon_os_sync(action="snapshots")
    assert snaps["ok"] is True
    assert snaps["live_kernel"] is False


def test_live_kernel_holder_round_trip():
    from nomorals.os.kernel import live_kernel, register_live_kernel
    from nomorals.os.kernel import OSKernel

    kernel = OSKernel()
    try:
        register_live_kernel(kernel)
        assert live_kernel() is kernel
        status = kernel.status()
        assert status["started"] is False
        assert status["ready"] is False
    finally:
        register_live_kernel(None)
    assert live_kernel() is None


# ── registry: all seven tools + the tick ──────────────────────────────

def test_registry_has_all_seven_tools_and_tick():
    reg = _builtins()
    for name in ("kinect", "mesh", "hub_server", "native", "offline",
                 "devon_os", "power", "__power_tick__"):
        assert reg.get(name) is not None, f"tool {name!r} not registered"
    assert reg.get("robot") is not None  # the pre-existing sibling


# ── chat: manifest + mixin ────────────────────────────────────────────

def test_chat_manifest_has_new_commands():
    from nomorals.social.chat.control import CONTROL_COMMANDS

    for kind in ("kinect", "mesh", "hubserver", "native", "offline",
                 "devonos", "powerplan", "sysprofile"):
        assert kind in CONTROL_COMMANDS, f"/{kind} missing from manifest"


def test_chat_mixin_renders(_tmp_home):
    from nomorals.agents.partner.runtime_hardware_mesh import (
        RuntimeHardwareMeshMixin)

    mixin = RuntimeHardwareMeshMixin()
    assert "kinect" in mixin._control_kinect_help()
    assert "mesh" in mixin._control_mesh_help()
    assert "hubserver" in mixin._control_hubserver_help()
    assert "native" in mixin._control_native_help()
    assert "offline" in mixin._control_offline_help()
    assert "devonos" in mixin._control_devonos_help()
    assert "powerplan" in mixin._control_powerplan_help()
    assert "sysprofile" in mixin._control_sysprofile_help()
    assert "No Kinect SDK" in mixin._control_kinect("status", "test")
    assert "no nodes" in mixin._control_mesh("nodes", "test")
    assert "not running" in mixin._control_hubserver("status", "test")
    assert "native:" in mixin._control_native("status", "test")
    assert "offline:" in mixin._control_offline("status", "test")
    assert "no live kernel" in mixin._control_devonos("status", "test")
    assert "power:" in mixin._control_powerplan("status", "test")
    assert "power tick" in mixin._control_powerplan("tick", "test")
    assert "nothing deferred" in mixin._control_powerplan("deferred",
                                                           "test")


# ── CLI: parser + dispatch ────────────────────────────────────────────

def test_cli_parsers():
    from nomorals.cmdline.parser import _parser

    args = _parser().parse_args(["kinect", "probe", "--frames", "3"])
    assert args.kinect_action == "probe"
    assert args.frames == 3
    args = _parser().parse_args(["hubserver", "config"])
    assert args.hubserver_action == "config"
    args = _parser().parse_args(["power", "scheduler", "enqueue", "x",
                               "--class", "heavy", "--tier", "bulk"])
    assert args.power_action == "scheduler"
    assert args.scheduler_verb == "enqueue"
    assert args.task_type == "x"
    assert args.power_class == "heavy"
    assert args.tier == "bulk"
    args = _parser().parse_args(["power", "battery"])
    assert args.power_action == "battery"
    args = _parser().parse_args(["sysprofile", "--line"])
    assert args.command == "sysprofile"
    assert args.line is True
    args = _parser().parse_args(["doctor", "--json"])
    assert args.command == "doctor"
    assert args.json is True


def test_cli_dispatch_has_new_commands():
    from nomorals.cmdline.dispatch import _COMMANDS

    assert "kinect" in _COMMANDS
    assert "hubserver" in _COMMANDS
    assert "mesh" in _COMMANDS and "power" in _COMMANDS
    assert "sysprofile" in _COMMANDS


def test_cli_kinect_and_power_scheduler(_tmp_home, capsys):
    from nomorals.cmdline.commands.kinect import _cmd_kinect
    from nomorals.cmdline.commands.power import _cmd_power
    import argparse

    args = argparse.Namespace(kinect_action="status", frames=0, json=False)
    assert _cmd_kinect(args, None) == 0
    out = capsys.readouterr().out
    assert "No Kinect SDK" in out
    args = argparse.Namespace(power_action="scheduler", scheduler_verb="tick",
                              task_type="", power_class="light",
                              tier="background", worker="cli", batch=5,
                              json=False)
    assert _cmd_power(args, None) == 0
    out = capsys.readouterr().out
    assert "power tick" in out


# ── dormant registry: mesh/hub entries removed ────────────────────────

def test_dormant_registry_no_longer_lists_mesh_or_hub():
    from nomorals.meta.expose_dormant import entries

    names = {e.name for e in entries()}
    assert "mesh node" not in names
    assert "mesh tasks" not in names
    assert "hub server" not in names


# ── hardware package header ───────────────────────────────────────────

def test_hardware_package_exports_both_halves():
    import nomorals.hardware as hw

    assert set(hw.__all__) == {"kinect", "robot"}
    assert hasattr(hw, "kinect") and hasattr(hw, "robot")
