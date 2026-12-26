"""Wave 214: kinect parity composition."""
from __future__ import annotations

import json
import os
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.hardware.kinect import DeviceConfig, probe
from nomorals.hardware.kinect.bindings import load_library
from nomorals.hardware.kinect.device import KinectDevice
from nomorals.hardware.kinect.errors import KinectError
from nomorals.hardware.kinect.record import (
    Playback,
    Recorder,
    load_record_library,
    record_live,
)
from nomorals.tools.kinect import (
    KINECT_QUERY_ACTIONS,
    format_kinect_query,
    kinect_is_write,
    kinect_query,
    kinect_sync,
    register,
)


@pytest.fixture(autouse=True)
def _no_sdk_env(monkeypatch):
    # Deterministic missing-SDK box, whatever the host has:
    # explicit overrides pointing nowhere (never echoed back).
    monkeypatch.setenv("K4A_LIB", "/nonexistent-secret/libk4a.so")
    monkeypatch.setenv("K4A_RECORD_LIB",
                       "/nonexistent-secret/libk4arecord.so")
    yield


def _ctx(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=str(tmp_path)))


def test_catalogue_home_status_reads_paged_create_nothing(tmp_path):
    ctx = _ctx(tmp_path)
    out = kinect_query("actions", context=ctx, limit=5)
    assert out["ok"] and out["count"] == 5
    assert out["total"] == len(KINECT_QUERY_ACTIONS) == 13
    assert out["has_more"] and out["post_only"] == ["probe"]
    names = []
    for offset in (0, 5, 10):
        page = kinect_query("actions", context=ctx, limit=5,
                            offset=offset)
        names += [r["name"] for r in page["catalogue"]]
    assert names == list(KINECT_QUERY_ACTIONS)
    home = kinect_query("home", context=ctx)
    assert home["home"] == str(tmp_path)
    assert home["home_exists"] is True
    status = kinect_query("status", context=ctx)
    # Missing SDK is a report, not an error and not a fake.
    assert status["ok"] and status["sdk_present"] is False
    assert status["device_count"] == 0
    assert status["simulated"] is False
    assert "nonexistent-secret" not in json.dumps(status)
    info = kinect_query("info", context=ctx)
    assert info["ok"] and info["record_sdk_present"] is False
    devices = kinect_query("devices", context=ctx)
    assert devices["ok"] and devices["total"] == 0
    device = kinect_query("device", context=ctx, index=0)
    assert device["error_kind"] == "unavailable"
    enums = kinect_query("enums", context=ctx, limit=4)
    assert enums["total"] == 16 and enums["has_more"]
    depth = kinect_query("enum", context=ctx, name="depth")
    assert depth["family"] == "depth_mode"
    assert depth["values"][2] == {
        "name": "NFOV_UNBINNED", "value": 2,
        "width": 640, "height": 576}
    fps = kinect_query("enum", context=ctx, name="fps",
                       query="30")
    assert fps["values"] == [
        {"name": "FPS_30", "value": 2, "hz": 30}]
    config = kinect_query("config", context=ctx, limit=100)
    assert config["total"] == 9
    assert config["config"][0]["field"] == "color_format"
    libraries = kinect_query("libraries", context=ctx)
    assert [r["library"] for r in libraries["libraries"]] == [
        "libk4a", "libk4arecord"]
    assert all(r["override_set"] for r in libraries["libraries"])
    assert "nonexistent-secret" not in json.dumps(libraries)
    # Reads created nothing.
    assert list(tmp_path.iterdir()) == []


def test_validation_before_anything_touched(tmp_path):
    ctx = _ctx(tmp_path)
    bad = [
        dict(action=42), dict(action="teleport-secret"),
        dict(action="actions", limit=True),
        dict(action="actions", limit=1.5),
        dict(action="actions", limit=0),
        dict(action="actions", offset=-1),
        dict(action="actions", offset="1"),
        dict(action="status", query=42),
        dict(action="status", frames=1),
        dict(action="info", timeout_ms=5),
        dict(action="devices", name="x"),
        dict(action="device"),
        dict(action="device", index=-1),
        dict(action="device", index=True),
        dict(action="device", index="0"),
        dict(action="enum"),
        dict(action="enum", name="nope-secret"),
        dict(action="probe", frames=True),
        dict(action="probe", frames="false"),
        dict(action="probe", frames=-1),
        dict(action="probe", frames=100001),
        dict(action="probe", timeout_ms=0),
        dict(action="probe", timeout_ms="false"),
        dict(action="probe", timeout_ms=-5),
        dict(action="status", home=42),
        dict(action="status", home="   "),
    ]
    for kwargs in bad:
        out = kinect_query(context=ctx, **kwargs)
        assert not out["ok"], kwargs
        assert out["error_kind"] == "bad_input", kwargs
        assert "secret" not in out["error"], kwargs
    # Falsy zero honoured where it is real: frames 0 probes
    # enumeration-only; index 0 is the first device (here the
    # honest unavailable, not a bad_input).
    probe0 = kinect_query("probe", context=ctx, frames=0)
    assert probe0["ok"] and probe0["frames_captured"] == 0
    assert kinect_is_write("probe") and kinect_is_write("capture")
    assert not kinect_is_write("status")
    assert list(tmp_path.iterdir()) == []


def test_parity_and_attribution_paged_reports(tmp_path):
    ctx = _ctx(tmp_path)
    parity = kinect_query("parity", context=ctx, limit=3)
    assert parity["ok"] and parity["parity_ok"] is True
    assert parity["count"] == 3 and parity["has_more"]
    assert parity["total"] == parity["cases_total"]
    assert parity["passed"] + len(parity["failed"]) \
        + len(parity["skipped"]) == parity["cases_total"]
    ids = []
    offset = 0
    while True:
        page = kinect_query("parity", context=ctx, limit=7,
                            offset=offset)
        ids += [r["id"] for r in page["cases"]]
        if not page["has_more"]:
            break
        offset += 7
    assert len(ids) == len(set(ids)) == parity["cases_total"]
    skipped = kinect_query("parity", context=ctx,
                           query="skipped", limit=100)
    assert all(r["status"] == "skipped"
               for r in skipped["cases"])
    assert "kinect parity: OK" in parity["reply"]
    attribution = kinect_query("attribution", context=ctx,
                               limit=2)
    assert attribution["ok"]
    assert attribution["attribution_ok"] is True
    assert attribution["verified"] > 0
    assert attribution["count"] == 2
    assert str(tmp_path) not in json.dumps(attribution)
    assert "attribution: OK" in format_kinect_query(attribution)


def test_organ_garbage_type_sibling_fixes(tmp_path, monkeypatch):
    # Probe/config/device garbage refused before any touch.
    for call in (
            lambda: probe(frames=True),
            lambda: probe(frames="3"),
            lambda: probe(timeout_ms=0),
            lambda: probe(timeout_ms="false"),
            lambda: probe(config=False),
            lambda: DeviceConfig(
                synchronized_images_only="false"),
            lambda: DeviceConfig(color_format="COLOR_MJPG"),
            lambda: DeviceConfig(
                subordinate_delay_off_master_usec=-1),
            lambda: KinectDevice(index=-1),
            lambda: KinectDevice(index=True),
            lambda: KinectDevice(lib="libk4a.so")):
        with pytest.raises(KinectError):
            call()
    # Bare-string sonames never char-split; blank override is
    # no override; override path never echoed.
    with pytest.raises(KinectError):
        load_library("libk4a.so")
    with pytest.raises(KinectError):
        load_record_library(["libk4arecord.so", 42])
    monkeypatch.setenv("K4A_LIB", "   ")
    with pytest.raises(KinectError) as caught:
        load_library(("libk4a-nope-214.so",))
    assert "libk4a-nope-214.so" in str(caught.value)
    monkeypatch.setenv("K4A_LIB", str(tmp_path / "secret.so"))
    with pytest.raises(KinectError) as caught:
        load_library()
    assert "secret" not in str(caught.value)
    # Record/playback validation before library or file touch:
    # symlink, garbage tags/imu/config leave nothing behind.
    target = tmp_path / "take.mkv"
    link = tmp_path / "link.mkv"
    link.symlink_to(target)
    for call in (
            lambda: Recorder.create(str(link), DeviceConfig()),
            lambda: Recorder.create(
                str(target), config=False),
            lambda: Recorder.create(
                str(target), tags="LOCATION"),
            lambda: Recorder.create(
                str(target), tags={"lower": "x"}),
            lambda: Playback.open(str(link)),
            lambda: Playback.open(42),
            lambda: record_live(str(target), frames=True),
            lambda: record_live(str(target), imu="false"),
            lambda: record_live(str(target), tags="LOCATION")):
        with pytest.raises((KinectError, FileNotFoundError)):
            call()
    assert not target.exists()
    with pytest.raises((KinectError, FileNotFoundError)) as caught:
        Playback.open(str(tmp_path / "missing-secret.mkv"))
    assert "secret" not in str(caught.value)


def test_home_resolution_order(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "env-home"))
    out = kinect_query("home")
    assert out["home"] == str(tmp_path / "env-home")
    monkeypatch.setenv("NM_HOME", "   ")
    out = kinect_query("home")
    assert out["home"].endswith("/.nomorals")
    assert "   " not in out["home"]
    ctx = _ctx(tmp_path / "ctx-home")
    assert kinect_query("home", context=ctx)["home"] == str(
        tmp_path / "ctx-home")
    legacy = SimpleNamespace(
        settings=SimpleNamespace(home="~/kinect-home-check"))
    assert kinect_query("home", context=legacy)["home"] == \
        os.path.expanduser("~/kinect-home-check")
    assert kinect_query(
        "home", context=ctx,
        home=str(tmp_path / "explicit"))["home"] == str(
            tmp_path / "explicit")
    # Home reads create nothing.
    assert not (tmp_path / "env-home").exists()


def test_endpoint_and_brain_tool_parity(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    svc = object.__new__(DevonEndpoints)

    def call(command, src):
        request = SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=src if command == "GET" else {},
            json=lambda: src)
        return svc.h_devon_kinect(request)

    status, _, body = call("GET", {"action": "enums",
                                   "limit": "2", "offset": "2"})
    assert status == 200
    payload = json.loads(body)
    assert payload["count"] == 2 and payload["total"] == 16
    status, _, body = call("GET", {"action": "status"})
    assert json.loads(body)["sdk_present"] is False
    status, _, body = call(
        "POST", {"action": "probe", "frames": 0,
                 "timeout_ms": 500})
    assert status == 200
    assert json.loads(body)["frames_captured"] == 0
    for command, src, want in (
            ("GET", {"action": "probe"}, 400),
            ("GET", {"action": "status", "frames": "1"}, 400),
            ("GET", {"action": "device", "index": "0"}, 503),
            ("GET", {"action": "enum", "name": "nope"}, 400),
            ("POST", {"action": "probe", "timeout_ms": 0}, 400),
            ("POST", {"action": "probe", "frames": True}, 400),
            ("POST", {"action": "status", "bogus": 1}, 400),
            ("POST", {"action": 42}, 400)):
        with pytest.raises(HttpError) as caught:
            call(command, src)
        assert caught.value.status == want, (command, src)
    # Brain tool legacy shapes over the same query.
    legacy = kinect_sync("status")
    assert legacy["ok"] is False
    assert legacy["sdk_present"] is False
    assert "No Kinect SDK" in legacy["error"]
    assert kinect_sync("info")["device_count"] == 0
    parity = kinect_sync("parity")
    assert parity["ok"] is True and parity["total"] > 0
    assert kinect_sync("probe", params={"frames": "false"})[
        "ok"] is False
    assert kinect_sync("status", params={"frames": 1})[
        "ok"] is False
    assert kinect_sync("teleport")["ok"] is False
    assert kinect_sync(42)["ok"] is False
    captured = {}

    class FakeRegistry:
        def register(self, name, **kwargs):
            def deco(fn):
                captured[name] = (kwargs, fn)
                return fn
            return deco

    register(FakeRegistry())
    kwargs, fn = captured["kinect"]
    assert kwargs["result_protocol"] == "dict_ok"
    assert fn("status")["sdk_present"] is False


def test_cli_and_chat_parity(tmp_path, monkeypatch, capsys):
    from nomorals.agents.partner.runtime_hardware_mesh import (
        RuntimeHardwareMeshMixin)
    from nomorals.cmdline.dispatch import main

    monkeypatch.setenv("NM_HOME", str(tmp_path))
    assert main(["kinect", "status"]) == 0
    assert "No Kinect SDK" in capsys.readouterr().out
    assert main(["kinect", "info"]) == 0
    assert main(["kinect", "parity"]) == 0
    assert "parity: OK" in capsys.readouterr().out
    assert main(["kinect", "enums"]) == 0
    assert main(["kinect", "enum", "depth_mode"]) == 0
    assert "NFOV_UNBINNED=2" in capsys.readouterr().out
    assert main(["kinect", "devices"]) == 0
    assert main(["kinect", "device", "0"]) == 1
    capsys.readouterr()
    assert main(["kinect", "probe", "--frames", "0"]) == 0
    assert main(["kinect", "status", "--frames", "2"]) == 2
    capsys.readouterr()
    assert main(["kinect", "status", "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["sdk_present"] is False

    mixin = RuntimeHardwareMeshMixin()
    assert "No Kinect SDK" in mixin._control_kinect("", "test")
    assert "No Kinect SDK" in mixin._control_kinect(
        "status", "test")
    assert "devices: 0 connected" in mixin._control_kinect(
        "info", "test")
    assert "parity: OK" in mixin._control_kinect(
        "parity", "test")
    assert "depth_mode" in mixin._control_kinect(
        "enum depth_mode", "test")
    assert "no devices" in mixin._control_kinect(
        "devices", "test")
    assert "whole number" in mixin._control_kinect(
        "probe frames nope", "test")
    assert "/kinect status" in mixin._control_kinect(
        "probe bogus", "test")
    assert "/kinect status" in mixin._control_kinect(
        "bogus", "test")
