"""Wave 215: robot parity composition."""
from __future__ import annotations

import json
import math
import os
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import (
    ROUTES, ROUTE_DOCS, DevonEndpoints, HttpError)
from nomorals.hardware.robot import (
    Geometry, LoopbackBackend, OccupancyGrid, Pose, RobotError,
    Scan, create_robot, drop_robot, get_robot)
from nomorals.hardware.robot.drive import step_pose
from nomorals.hardware.robot.serial import open_serial
from nomorals.hardware.robot.state import RobotState
from nomorals.tools.robot import (
    ROBOT_QUERY_ACTIONS, format_robot_query, register,
    robot_is_write, robot_query, robot_sync)


@pytest.fixture(autouse=True)
def _cleanup():
    yield
    for name in ("w215-a", "w215-b", "w215-cli", "w215-chat"):
        try:
            drop_robot(name)
        except RobotError:
            pass


def _ctx(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=str(tmp_path)))


def test_catalogue_home_list_reads_paged_create_nothing(tmp_path):
    ctx = _ctx(tmp_path)
    out = robot_query("actions", context=ctx, limit=5)
    assert out["ok"] and out["count"] == 5
    assert out["total"] == len(ROBOT_QUERY_ACTIONS) == 23
    assert out["has_more"] and "drive" in out["post_only"]
    names = []
    for offset in range(0, 23, 5):
        page = robot_query("actions", context=ctx, limit=5,
                           offset=offset)
        names += [r["name"] for r in page["catalogue"]]
    assert names == list(ROBOT_QUERY_ACTIONS)
    home = robot_query("home", context=ctx)
    assert home["home"] == str(tmp_path)
    assert home["home_exists"] is True
    errors = robot_query("errors", context=ctx, query="bad_scan")
    assert [r["code"] for r in errors["errors"]] == ["bad_scan"]
    # Reads create nothing: a missing robot is a named
    # not-found, never a materialised default.
    missing = robot_query("status", context=ctx, name="w215-a")
    assert missing["error_kind"] == "not_found"
    assert missing["robot_kind"] == "no_robot"
    created = robot_query("create", context=ctx, name="w215-a")
    assert created["ok"] and created["created"] is True
    assert created["simulated"] is True
    again = robot_query("create", context=ctx, name="w215-a")
    assert again["created"] is False
    robot_query("create", context=ctx, name="w215-b")
    listed = robot_query("list", context=ctx, query="w215-",
                         limit=1)
    assert listed["count"] == 1 and listed["total"] == 2
    assert listed["has_more"]
    page2 = robot_query("list", context=ctx, query="w215-",
                        limit=1, offset=1)
    assert page2["robots"][0]["name"] != listed["robots"][0]["name"]
    served = robot_query("served", context=ctx, query="w215-")
    assert served["total"] == 0
    assert list(tmp_path.iterdir()) == []


def test_validation_before_anything_touched(tmp_path):
    ctx = _ctx(tmp_path)
    bad = [
        dict(action=42), dict(action="teleport-secret"),
        dict(action="actions", limit=True),
        dict(action="actions", limit=1.5),
        dict(action="actions", limit=0),
        dict(action="actions", offset=-1),
        dict(action="status", query="x"),
        dict(action="status", name=42),
        dict(action="drive", name="w215-a"),
        dict(action="drive", name="w215-a", m1=True),
        dict(action="drive", name="w215-a", m1="false"),
        dict(action="drive", name="w215-a", m1=101),
        dict(action="drive", name="w215-a", m1=10, seconds=0),
        dict(action="drive", name="w215-a", m1=10,
             seconds=float("nan")),
        dict(action="tick", name="w215-a", dt=-1),
        dict(action="tick", name="w215-a", dt="false"),
        dict(action="scan", name="w215-a"),
        dict(action="scan", name="w215-a", ranges="12"),
        dict(action="scan", name="w215-a",
             ranges={"angles": "12", "ranges": [1, 2]}),
        dict(action="scan", name="w215-a",
             ranges={"angles": [0], "ranges": [float("nan")]}),
        dict(action="scan", name="w215-a", source="depth",
             depths="12"),
        dict(action="scan", name="w215-a", source="depth",
             depths=[1.0], max_range=0),
        dict(action="scan", name="w215-a", source="cloudcam",
             ranges=[1.0]),
        dict(action="plan", name="w215-a", steps="x"),
        dict(action="plan", name="w215-a",
             steps=[{"m1": True, "m2": 0, "seconds": 1}]),
        dict(action="plan", name="w215-a",
             steps=[{"m1": 0, "m2": 0, "seconds": 0}]),
        dict(action="serve", name="w215-a", port=True),
        dict(action="serve", name="w215-a", port=70000),
        dict(action="blink", name="w215-a", l1="false"),
        dict(action="blink", name="w215-a", l1=2),
        dict(action="attach", name="w215-a", kind="serial"),
        dict(action="attach", name="w215-a", kind="loopback",
             device="/dev/secret"),
        dict(action="attach", name="w215-a", kind="serial",
             device="/dev/x", baud=0),
        dict(action="map", name="w215-a", width=0),
        dict(action="export", name="w215-a", output=""),
        dict(action="status", home=42),
        dict(action="status", home="   "),
    ]
    for kwargs in bad:
        out = robot_query(context=ctx, **kwargs)
        assert not out["ok"], kwargs
        assert out["error_kind"] == "bad_input", kwargs
        assert "secret" not in out["error"], kwargs
    # Validation preceded the registry: no robot was created.
    assert robot_query("list", context=ctx,
                       query="w215-a")["total"] == 0
    # Falsy zeros honoured where real: dt 0 ticks, port 0 is
    # ephemeral, m1 0 drives nowhere.
    robot_query("create", context=ctx, name="w215-a")
    ticked = robot_query("tick", context=ctx, name="w215-a", dt=0)
    assert ticked["ok"] and ticked["pose"]["x"] == 0
    served = robot_query("serve", context=ctx, name="w215-a",
                         port=0)
    assert served["ok"] and served["port"] > 0
    assert robot_query("served", context=ctx,
                       query="w215-a")["total"] == 1
    robot_query("unserve", context=ctx, name="w215-a")
    refused = robot_query("serve", context=ctx, name="w215-a",
                          host="0.0.0.0")
    assert refused["error_kind"] == "refused"
    assert robot_is_write("drive") and robot_is_write("mogo")
    assert not robot_is_write("status")
    assert list(tmp_path.iterdir()) == []


def test_drive_scan_map_plan_battery_flow(tmp_path):
    ctx = _ctx(tmp_path)
    robot_query("create", context=ctx, name="w215-a")
    drove = robot_query("drive", context=ctx, name="w215-a",
                        m1=100, m2=100, seconds=1.0)
    assert drove["ok"] and drove["pose"]["x"] == pytest.approx(0.5)
    assert "simulated" in drove["reply"]
    scanned = robot_query(
        "scan", context=ctx, name="w215-a",
        ranges={"angles": [-20, 0, 20], "ranges": [2.0, 2.0, 2.0]})
    assert scanned["ok"] and scanned["hits"] == 3
    mapped = robot_query("map", context=ctx, name="w215-a",
                         width=40)
    assert mapped["ok"] and "#" in mapped["ascii"]
    assert mapped["scans"] == 1
    depth = robot_query("scan", context=ctx, name="w215-a",
                        source="depth", depths=[1.0, None, 1.0])
    assert depth["ok"] and depth["hits"] == 2
    battery = robot_query("battery", context=ctx, name="w215-a")
    assert battery["error_kind"] == "unavailable"
    attached = robot_query("attach", context=ctx, name="w215-a",
                           kind="loopback")
    assert attached["backend"] == "loopback"
    assert attached["simulated"] is False
    battery = robot_query("battery", context=ctx, name="w215-a")
    assert battery["ok"] and battery["battery"] == 100.0
    blinked = robot_query("blink", context=ctx, name="w215-a",
                          l1=1, l2=0)
    assert blinked["leds"] == {"l1": 1, "l2": 0}
    plan = robot_query("plan", context=ctx, name="w215-a",
                       steps=[{"m1": 10, "m2": 10, "seconds": 1}])
    assert plan["error_kind"] == "refused"  # loop not running
    robot_query("start", context=ctx, name="w215-a")
    plan = robot_query("plan", context=ctx, name="w215-a",
                       steps=[{"m1": 0, "m2": 0, "seconds": 0.01}])
    assert plan["ok"] and plan["plan"]["steps"] == 1
    stopped = robot_query("stop", context=ctx, name="w215-a")
    assert stopped["motors"] == {"m1": 0, "m2": 0}
    detached = robot_query("detach", context=ctx, name="w215-a")
    assert detached["simulated"] is True
    dropped = robot_query("drop", context=ctx, name="w215-a")
    assert dropped["ok"] and dropped["dropped"] == "w215-a"
    assert robot_query("status", context=ctx,
                       name="w215-a")["error_kind"] == "not_found"


def test_export_atomic_symlink_and_no_path_echo(tmp_path):
    ctx = _ctx(tmp_path)
    robot_query("create", context=ctx, name="w215-a")
    robot_query("scan", context=ctx, name="w215-a",
                ranges={"angles": [0], "ranges": [2.0]})
    out_dir = tmp_path / "secret-export"
    exported = robot_query("export", context=ctx, name="w215-a",
                           output=str(out_dir))
    assert exported["ok"]
    assert exported["files"] == ["map.pgm", "map.json", "map.txt"]
    assert "secret-export" not in json.dumps(exported)
    for fname in exported["files"]:
        assert (out_dir / fname).exists()
    assert not list(out_dir.glob("*.tmp"))
    loaded = OccupancyGrid.load(out_dir / "map.json")
    assert loaded.counts()["scans"] == 1
    # Symlinked target refuses and preserves the victim bytes.
    victim = tmp_path / "victim.txt"
    victim.write_text("keep me", encoding="utf-8")
    link_dir = tmp_path / "link-export"
    link_dir.mkdir()
    (link_dir / "map.txt").symlink_to(victim)
    refused = robot_query("export", context=ctx, name="w215-a",
                          output=str(link_dir))
    assert refused["error_kind"] == "refused"
    assert victim.read_text(encoding="utf-8") == "keep me"
    # Damaged saved grid refuses by name, bytes preserved.
    damaged = tmp_path / "damaged.json"
    damaged.write_text("{not json secret", encoding="utf-8")
    with pytest.raises(RobotError):
        OccupancyGrid.load(damaged)
    assert "secret" in damaged.read_text(encoding="utf-8")
    with pytest.raises(RobotError):
        OccupancyGrid.load(out_dir / "map.txt")


def test_organ_garbage_type_root_fixes():
    state = RobotState(name="t")
    for call in (
            lambda: state.set_motors(True, 0),
            lambda: state.set_motors("50", 0),
            lambda: state.set_motors(50.5, 0),
            lambda: state.set_blink("false", 0),
            lambda: state.set_blink(2, 0),
            lambda: Pose(x=float("nan")),
            lambda: Geometry(wheelbase=0),
            lambda: Geometry(wheelbase="0.3"),
            lambda: step_pose(Pose(), 100, 100, float("nan"),
                              Geometry()),
            lambda: Scan(angles="12", ranges=[1, 2]),
            lambda: Scan(angles=[0.0], ranges=[float("nan")]),
            lambda: Scan(angles=[0.0], ranges=[1.0],
                         max_range=float("inf")),
            lambda: Scan.from_depth_row("12"),
            lambda: Scan.from_depth_row([True]),
            lambda: Scan.from_points("abc"),
            lambda: Scan.from_points([(1.0, 0.0, 0.0)],
                                     beams=True),
            lambda: OccupancyGrid(width_m=float("nan")),
            lambda: OccupancyGrid(cell_m=0),
            lambda: OccupancyGrid().render_ascii(width=0),
            lambda: OccupancyGrid().occupied_cells(
                threshold=float("nan")),
            lambda: LoopbackBackend(battery="false"),
            lambda: LoopbackBackend(battery=101),
            lambda: open_serial(""),
            lambda: open_serial("/dev/x", baud=0),
            lambda: create_robot(42),
            lambda: get_robot(42)):
        with pytest.raises((RobotError, ValueError)):
            call()
    # Legacy clamp / zero-dt semantics kept.
    state.set_motors(500, -500)
    assert (state.m1, state.m2) == (100, -100)
    assert step_pose(Pose(1, 2, 0.5), 100, 100, 0.0,
                     Geometry()).x == 1
    daemon = create_robot("w215-a")
    for call in (
            lambda: daemon.drive(10, 10, seconds=float("inf")),
            lambda: daemon.tick(dt=float("nan")),
            lambda: daemon.plan(
                [{"m1": "10", "m2": 0, "seconds": 1}]),
            lambda: daemon.plan(
                [{"m1": 0, "m2": 0, "seconds": 1, "x": 1}]),
            lambda: daemon.serve(host=42),
            lambda: daemon.serve(port="0"),
            lambda: daemon.attach(object()),
            lambda: daemon.scan("ranges")):
        with pytest.raises(RobotError):
            call()
    # A failed attach leaves the previous backend driving.
    daemon.attach(LoopbackBackend())
    with pytest.raises(RobotError):
        daemon.attach(object())
    assert daemon.backend is not None
    assert daemon.status()["backend"] == "loopback"
    # Serial device path never echoed.
    with pytest.raises(RobotError) as caught:
        open_serial("/nonexistent-secret/robot-xyz")
    assert "secret" not in str(caught.value)
    assert math.isfinite(daemon.status()["pose"]["x"])


def test_home_resolution_order(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "env-home"))
    assert robot_query("home")["home"] == str(tmp_path / "env-home")
    monkeypatch.setenv("NM_HOME", "   ")
    out = robot_query("home")
    assert out["home"].endswith("/.nomorals")
    assert "   " not in out["home"]
    ctx = _ctx(tmp_path / "ctx-home")
    assert robot_query("home", context=ctx)["home"] == str(
        tmp_path / "ctx-home")
    legacy = SimpleNamespace(
        settings=SimpleNamespace(home="~/robot-home-check"))
    assert robot_query("home", context=legacy)["home"] == \
        os.path.expanduser("~/robot-home-check")
    assert robot_query("home", context=ctx,
                       home=str(tmp_path / "explicit"))["home"] == \
        str(tmp_path / "explicit")
    assert not (tmp_path / "env-home").exists()


def test_endpoint_brain_cli_chat_parity(tmp_path, monkeypatch,
                                        capsys):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    svc = object.__new__(DevonEndpoints)

    def call(command, src):
        request = SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=src if command == "GET" else {},
            json=lambda: src)
        return svc.h_devon_robot(request)

    assert ("GET", "/v1/devon/robot", "devon_robot") in ROUTES
    assert ("POST", "/v1/devon/robot", "devon_robot") in ROUTES
    assert "GET /v1/devon/robot" in ROUTE_DOCS
    assert "POST /v1/devon/robot" in ROUTE_DOCS
    status, _, body = call("POST", {"action": "create",
                                    "name": "w215-a"})
    assert status == 200
    assert json.loads(body)["created"] is True
    status, _, body = call("GET", {"action": "list",
                                   "query": "w215-",
                                   "limit": "1", "offset": "0"})
    payload = json.loads(body)
    assert payload["count"] == 1 and payload["total"] >= 1
    status, _, body = call(
        "POST", {"action": "drive", "name": "w215-a",
                 "m1": 100, "m2": 100, "seconds": 1})
    assert json.loads(body)["pose"]["x"] == pytest.approx(0.5)
    for command, src, want in (
            ("GET", {"action": "drive", "name": "w215-a"}, 400),
            ("GET", {"action": "status", "m1": "1"}, 400),
            ("GET", {"action": "status", "name": "nope"}, 404),
            ("POST", {"action": "drive", "name": "w215-a",
                      "m1": True}, 400),
            ("POST", {"action": "battery", "name": "w215-a"}, 503),
            ("POST", {"action": "serve", "name": "w215-a",
                      "host": "0.0.0.0"}, 403),
            ("POST", {"action": "status", "bogus": 1}, 400),
            ("POST", {"action": 42}, 400)):
        with pytest.raises(HttpError) as caught:
            call(command, src)
        assert caught.value.status == want, (command, src)
    # Brain tool legacy shapes over the same query.
    legacy = robot_sync(action="list")
    assert any(r["name"] == "w215-a" for r in legacy["robots"])
    drove = robot_sync(action="drive", node="w215-a", value=0,
                       params={"seconds": None})
    assert drove["ok"] and drove["name"] == "w215-a"
    refused = robot_sync(action="battery", node="w215-a")
    assert refused["ok"] is False
    assert refused["kind"] == "no_serial"
    with pytest.raises(ValueError):
        robot_sync(action="fly", node="w215-a")
    with pytest.raises(ValueError):
        robot_sync(action="status", node="w215-a",
                   params={"bogus": 1})
    captured = {}

    class FakeRegistry:
        def register(self, name, **kwargs):
            def deco(fn):
                captured[name] = (kwargs, fn)
                return fn
            return deco

    register(FakeRegistry())
    _kwargs, fn = captured["robot"]
    assert fn("status", node="w215-a")["name"] == "w215-a"
    assert "robot w215-a" in format_robot_query(
        robot_query("status", name="w215-a"))
    # CLI parity plus the new plain-words reads (the old
    # m2=None crash is covered by the brain drive above).
    from nomorals.cmdline.dispatch import main

    assert main(["robot", "create", "w215-cli"]) == 0
    capsys.readouterr()
    assert main(["robot", "drive", "100", "100", "w215-cli",
                 "--seconds", "1"]) == 0
    assert "x=0.50" in capsys.readouterr().out
    assert main(["robot", "actions"]) == 0
    assert "robot actions" in capsys.readouterr().out
    assert main(["robot", "errors", "scan"]) == 0
    assert "bad_scan" in capsys.readouterr().out
    assert main(["robot", "home"]) == 0
    capsys.readouterr()
    assert main(["robot", "status", "nope"]) == 1
    capsys.readouterr()
    assert main(["robot", "drop", "w215-cli"]) == 0
    capsys.readouterr()
    # Chat parity.
    from nomorals.agents.partner.runtime_robot import (
        RuntimeRobotMixin)

    mixin = RuntimeRobotMixin()
    assert "w215-chat" in mixin._control_robot(
        "create w215-chat", "test")
    reply = mixin._control_robot(
        "drive 100 100 1 w215-chat", "test")
    assert "x=0.50" in reply
    assert "simulated" in mixin._control_robot(
        "status w215-chat", "test")
    assert "robot actions" in mixin._control_robot(
        "actions", "test")
    assert "bad_scan" in mixin._control_robot("errors scan",
                                              "test")
    assert "/robot list" in mixin._control_robot("bogus", "test")
    assert "dropped" in mixin._control_robot(
        "drop w215-chat", "test")
