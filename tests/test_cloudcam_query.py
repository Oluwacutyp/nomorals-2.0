"""Wave 212: cloudcam parity composition."""
from __future__ import annotations

import json
import os
import time
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.media.cloudcam import peek_session, reset_sessions
from nomorals.media.cloudcam.errors import CloudCamError
from nomorals.media.cloudcam.protocol import (
    CloudCamPoint,
    decode_data_packet,
    encode_data_packet,
    encode_length_packet,
)
from nomorals.media.cloudcam.registry import load_session
from nomorals.media.cloudcam.render import write_ply
from nomorals.media.cloudcam.ring import RingBuffer
from nomorals.media.cloudcam.session import CloudCamSession
from nomorals.media.cloudcam.sources import CallableSource, FileSource, StoreSource, depth_shade
from nomorals.media.cloudcam.stage import stage_frame
from nomorals.tools.cloudcam import (
    CLOUDCAM_QUERY_ACTIONS,
    cloudcam_is_write,
    cloudcam_query,
    format_cloudcam_query,
    register,
)


@pytest.fixture(autouse=True)
def _clean_sessions():
    reset_sessions()
    yield
    reset_sessions()


def _ctx(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=str(tmp_path)))


def _frames_file(tmp_path, count=8, name="cloud.json"):
    cloud = tmp_path / name
    cloud.write_text(json.dumps({"frames": [[
        [float(i), float(i * 2), float(i * 3), 10, 20, 30, 255]
        for i in range(count)]]}), encoding="utf-8")
    return cloud


def _wait_points(name, count=1):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        out = cloudcam_query("points", name=name, limit=100)
        if out.get("total", 0) >= count:
            return out
        time.sleep(0.02)
    raise AssertionError(f"no frame arrived for {name}")


def test_catalogue_home_status_sessions_paged_create_nothing(tmp_path):
    ctx = _ctx(tmp_path)
    out = cloudcam_query("actions", context=ctx, limit=5)
    assert out["ok"] and out["count"] == 5
    assert out["total"] == len(CLOUDCAM_QUERY_ACTIONS) == 16
    assert out["has_more"]
    assert out["post_only"] == ["start", "stop", "tick", "stage",
                                "export", "render", "drop"]
    names = []
    for offset in (0, 5, 10, 15):
        page = cloudcam_query("actions", context=ctx, limit=5,
                              offset=offset)
        names += [r["name"] for r in page["catalogue"]]
    assert names == list(CLOUDCAM_QUERY_ACTIONS)
    sources = cloudcam_query("sources", context=ctx, limit=2,
                             offset=2)
    assert sources["total"] == 4 and sources["count"] == 2
    assert [r["name"] for r in sources["sources"]] == [
        "store", "file"]
    home = cloudcam_query("home", context=ctx)
    assert home["home"] == str(tmp_path)
    status = cloudcam_query("status", context=ctx)
    assert status["sessions"] == 0 and status["running"] == 0
    assert status["default_loaded"] is False
    sessions = cloudcam_query("sessions", context=ctx)
    assert sessions["total"] == 0
    assert "no cloudcam sessions" in sessions["reply"]
    latest = cloudcam_query("latest", context=ctx)
    assert latest["error_kind"] == "not_found"
    ghost = cloudcam_query("session", context=ctx, name="ghost")
    assert ghost["error_kind"] == "not_found"
    assert "ghost" not in ghost["error"]
    # Reads created nothing: no default session, no files.
    assert peek_session("default") is None
    assert list(tmp_path.iterdir()) == []


def test_validation_before_anything_touched(tmp_path):
    ctx = _ctx(tmp_path)
    cloud = _frames_file(tmp_path)
    bad = [
        dict(action=42), dict(action="frobnicate-secret"),
        dict(action="sessions", limit=True),
        dict(action="sessions", limit=1.5),
        dict(action="sessions", limit=0),
        dict(action="sessions", offset=-1),
        dict(action="sessions", offset="1"),
        dict(action="status", query=42),
        dict(action="status", path=str(cloud)),
        dict(action="sessions", name="x"),
        dict(action="start", width=0),
        dict(action="start", height=0),
        dict(action="start", capacity=0),
        dict(action="start", width=True),
        dict(action="start", width="256"),
        dict(action="start", source="false"),
        dict(action="start", source=False),
        dict(action="start", source="file"),
        dict(action="start", source="idle", path=str(cloud)),
        dict(action="start", source="file",
             endpoint="tcp://*:9999", path=str(cloud)),
        dict(action="start", source="file",
             path=str(tmp_path / "cloud.txt")),
        dict(action="start", name="../escape"),
        dict(action="export", name="x"),
        dict(action="export", name="x", output="out.png"),
        dict(action="render", name="x", output="out.ply"),
        dict(action="render", name="x", output="out.png",
             view="side"),
        dict(action="render", name="x", output="out.png",
             width=0),
        dict(action="drop", name="a/b"),
        dict(action="points", source="idle"),
    ]
    for kwargs in bad:
        out = cloudcam_query(context=ctx, **kwargs)
        assert not out["ok"], kwargs
        assert out["error_kind"] == "bad_input", kwargs
        assert str(cloud) not in out["error"]
    assert peek_session("default") is None
    assert cloudcam_query("sessions", context=ctx)["total"] == 0
    missing = cloudcam_query(
        "start", context=ctx, source="file",
        path=str(tmp_path / "missing.json"))
    assert missing["error_kind"] == "not_found"
    assert "missing.json" not in missing["error"]
    assert cloudcam_query("sessions", context=ctx)["total"] == 0


def test_file_lifecycle_partial_replace_and_symlinks(tmp_path):
    ctx = _ctx(tmp_path)
    cloud = _frames_file(tmp_path, count=8)
    started = cloudcam_query(
        "start", context=ctx, name="demo", source="file",
        path=str(cloud), width=16, height=16, capacity=4)
    assert started["ok"] and started["session"]["running"]
    assert started["session"]["grid"] == "16x16"
    points = _wait_points("demo", count=8)
    assert points["total"] == 8
    page = cloudcam_query("points", name="demo", limit=3,
                          offset=6)
    assert page["count"] == 2 and not page["has_more"]
    bounds = cloudcam_query("bounds", name="demo")
    assert bounds["bounds"]["count"] == 8
    tick = cloudcam_query("tick", name="demo")
    assert tick["receipt"]["placeholder"] is False
    assert tick["receipt"]["packed"] == 8
    out_ply = tmp_path / "out.ply"
    exported = cloudcam_query(
        "export", name="demo", output=str(out_ply))
    assert exported["ok"] and exported["points"] == 8
    assert "element vertex 8" in out_ply.read_text(
        encoding="utf-8")
    out_png = tmp_path / "view.png"
    rendered = cloudcam_query(
        "render", name="demo", output=str(out_png),
        view="front", width=320, height=200)
    assert rendered["ok"] and rendered["render"]["plotted"] == 8
    assert out_png.exists()
    # A damaged replacement leaves the old stream running.
    damaged = tmp_path / "damaged.json"
    damaged.write_text('{"frames": [[[true, 0, 0]]]}',
                       encoding="utf-8")
    refused = cloudcam_query(
        "start", name="demo", source="file", path=str(damaged))
    assert not refused["ok"]
    assert peek_session("demo").running is True
    assert peek_session("demo").latest_points()
    # Symlinked input and output are refused, never followed.
    link_in = tmp_path / "link.json"
    link_in.symlink_to(cloud)
    refused = cloudcam_query(
        "start", name="linked", source="file",
        path=str(link_in))
    assert refused["error_kind"] == "refused"
    assert peek_session("linked") is None
    victim = tmp_path / "victim.ply"
    victim.write_text("keep me", encoding="utf-8")
    link_out = tmp_path / "link.ply"
    link_out.symlink_to(victim)
    refused = cloudcam_query(
        "export", name="demo", output=str(link_out))
    assert refused["error_kind"] == "refused"
    assert victim.read_text(encoding="utf-8") == "keep me"
    stopped = cloudcam_query("stop", name="demo")
    assert stopped["ok"] and not stopped["session"]["running"]
    dropped = cloudcam_query("drop", name="demo")
    assert dropped["ok"] and dropped["dropped"] == "demo"
    assert peek_session("demo") is None
    again = cloudcam_query("drop", name="demo")
    assert again["error_kind"] == "not_found"


def test_organ_garbage_type_sibling_fixes(tmp_path):
    with pytest.raises(CloudCamError):
        CloudCamPoint(True, 0.0, 0.0)
    with pytest.raises(CloudCamError):
        CloudCamPoint(0.0, 0.0, 0.0, r=True)
    with pytest.raises(CloudCamError):
        encode_data_packet("not-points")
    with pytest.raises(CloudCamError):
        encode_data_packet([], command=True)
    with pytest.raises(CloudCamError):
        decode_data_packet("not-bytes")
    with pytest.raises(CloudCamError):
        encode_length_packet(2, -1)
    for capacity in (0, True, "10", 2.5):
        with pytest.raises(CloudCamError):
            RingBuffer(capacity=capacity)
    ring = RingBuffer(capacity=2)
    with pytest.raises(CloudCamError):
        ring.new_frame("abc")
    with pytest.raises(CloudCamError):
        stage_frame([], 0, 4)
    with pytest.raises(CloudCamError):
        stage_frame([], True, 4)
    with pytest.raises(CloudCamError):
        depth_shade([[True, 0, 0]])
    with pytest.raises(CloudCamError):
        depth_shade("abc")
    with pytest.raises(CloudCamError):
        write_ply("abc", tmp_path / "x.ply")
    assert not (tmp_path / "x.ply").exists()
    # Damaged JSON frames / PLY rows are named, never half-read.
    bad_json = tmp_path / "bad.json"
    bad_json.write_text('{"frames": [[{"x": 1}]]}',
                        encoding="utf-8")
    with pytest.raises(CloudCamError):
        FileSource(bad_json)
    bad_ply = tmp_path / "bad.ply"
    bad_ply.write_text(
        "ply\nformat ascii 1.0\nelement vertex -1\n"
        "property float x\nproperty float y\n"
        "property float z\nend_header\n", encoding="utf-8")
    with pytest.raises(CloudCamError):
        FileSource(bad_ply)
    short_ply = tmp_path / "short.ply"
    short_ply.write_text(
        "ply\nformat ascii 1.0\nelement vertex 1\n"
        "property float x\nproperty float y\n"
        "property float z\nend_header\n1 2\n",
        encoding="utf-8")
    with pytest.raises(CloudCamError):
        FileSource(short_ply)
    with pytest.raises(CloudCamError):
        FileSource(tmp_path)
    # A garbage store payload is named by the poller.
    store = SimpleNamespace(read=lambda channel, since_seq=None: {
        "seq": 1, "changes": [
            {"payload": {"points": [[True, 0, 0]]}}]})
    with pytest.raises(CloudCamError):
        StoreSource(store).poll()
    # A source returning garbage events never kills the poller.
    session = CloudCamSession(
        "garbage", CallableSource(lambda: None))
    session.source = SimpleNamespace(
        kind="garbage", poll=lambda: "not-events",
        close=lambda: None)
    # Bypass the constructor's source check the way a damaged
    # embedding could; the loop itself must stay honest.
    session.start()
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if session.status()["error_count"]:
            break
        time.sleep(0.02)
    status = session.status()
    assert status["running"] is True
    assert status["error_count"] >= 1
    assert "garbage" in status["last_error"]
    session.stop()
    with pytest.raises(CloudCamError):
        CloudCamSession("x", object())
    with pytest.raises(CloudCamError):
        load_session("x", source="idle", width=0)
    assert peek_session("x") is None


def test_home_resolution_order(tmp_path, monkeypatch):
    explicit = tmp_path / "explicit"
    ctx_home = tmp_path / "ctx"
    env_home = tmp_path / "env"
    monkeypatch.setenv("NM_HOME", str(env_home))
    out = cloudcam_query("home", home=str(explicit),
                         context=_ctx(ctx_home))
    assert out["home"] == str(explicit)
    out = cloudcam_query("home", context=_ctx(ctx_home))
    assert out["home"] == str(ctx_home)
    out = cloudcam_query("home")
    assert out["home"] == str(env_home)
    monkeypatch.setenv("NM_HOME", "   ")
    out = cloudcam_query("home")
    assert out["home"] == os.path.expanduser("~/.nomorals")
    legacy = SimpleNamespace(
        settings=SimpleNamespace(home="~/cloudcam-home-check"))
    out = cloudcam_query("home", context=legacy)
    assert out["home"] == os.path.expanduser(
        "~/cloudcam-home-check")
    bad = cloudcam_query("home", home=42)
    assert bad["error_kind"] == "bad_input"
    assert not explicit.exists() and not ctx_home.exists()


def test_endpoint_and_brain_tool_parity(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    cloud = _frames_file(tmp_path, count=6)
    svc = object.__new__(DevonEndpoints)

    def req(query=None, body=None, command="GET"):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ctype, raw = svc.h_devon_cloudcam(req(
        body={"action": "start", "name": "web",
              "source": "file", "path": str(cloud)},
        command="POST"))
    payload = json.loads(raw)
    assert status == 200 and payload["ok"]
    assert payload["session"]["name"] == "web"
    _wait_points("web", count=6)
    status, _ctype, raw = svc.h_devon_cloudcam(req(
        {"action": "sessions", "limit": "1", "offset": "0"}))
    payload = json.loads(raw)
    assert status == 200 and payload["total"] == 1
    status, _ctype, raw = svc.h_devon_cloudcam(req(
        {"action": "points", "name": "web", "limit": "2"}))
    payload = json.loads(raw)
    assert status == 200 and payload["count"] == 2
    assert payload["total"] == 6 and payload["has_more"]
    for query, body, command, code in (
            ({"action": "start", "source": "idle"}, None,
             "GET", 400),
            ({"action": "export", "name": "web"}, None,
             "GET", 400),
            ({"action": "drop", "name": "web"}, None,
             "GET", 400),
            ({"action": "sessions", "path": str(cloud)}, None,
             "GET", 400),
            (None, {"action": "session", "name": "ghost"},
             "POST", 404),
            (None, {"action": "start", "width": 0},
             "POST", 400),
            (None, {"action": "start", "source": "false"},
             "POST", 400),
            (None, {"action": "sessions", "limit": True},
             "POST", 400),
            (None, {"action": "sessions", "limit": 1.5},
             "POST", 400),
            (None, {"action": 42}, "POST", 400),
            (None, {"action": "status", "bogus": 1},
             "POST", 400)):
        with pytest.raises(HttpError) as exc:
            svc.h_devon_cloudcam(req(query, body=body,
                                    command=command))
        assert exc.value.status == code, (query, body)
    from nomorals.api.devon_endpoints import ROUTE_DOCS, ROUTES
    assert ("GET", "/v1/devon/cloudcam",
            "devon_cloudcam") in ROUTES
    assert ("POST", "/v1/devon/cloudcam",
            "devon_cloudcam") in ROUTES
    assert "GET /v1/devon/cloudcam" in ROUTE_DOCS
    assert "POST /v1/devon/cloudcam" in ROUTE_DOCS
    assert cloudcam_is_write("start")
    assert cloudcam_is_write("drop")
    assert not cloudcam_is_write("sessions")
    assert not cloudcam_is_write("points")

    tools = {}

    class _Registry:
        context = _ctx(tmp_path / "brain")

        def register(self, name, fn=None, **kwargs):
            def deco(func):
                tools[name] = func
                return func
            return deco(fn) if fn else deco

    register(_Registry())
    # Bare-string sources is one path, never char-split.
    done = tools["cloudcam"](
        action="start", sources=str(cloud), node="brain",
        params={"source": "file"})
    assert done["ok"] and done["name"] == "brain"
    assert "reply" not in done
    _wait_points("brain", count=6)
    status = tools["cloudcam"](action="status", node="brain")
    assert status["name"] == "brain"
    listing = tools["cloudcam"](action="list")
    assert {s["name"] for s in listing["sessions"]} >= {
        "default", "brain", "web"}
    with pytest.raises(ValueError, match="unknown cloudcam"):
        tools["cloudcam"](action="bogus")
    with pytest.raises(ValueError, match="one frames file"):
        tools["cloudcam"](action="start",
                          sources=[str(cloud), str(cloud)],
                          params={"source": "file"})
    with pytest.raises(ValueError, match="params must be"):
        tools["cloudcam"](action="start", params="source=file")
    with pytest.raises(ValueError, match="integer >= 1"):
        tools["cloudcam"](action="start", params={"width": 0})
    assert format_cloudcam_query(
        {"ok": False, "error": "nope"}) == "cloudcam: nope"


def test_cli_and_chat_parity(tmp_path, monkeypatch):
    from nomorals.agents.partner.runtime_mocap import RuntimeMocapMixin
    from nomorals.cmdline.dispatch import main

    cloud = _frames_file(tmp_path, count=6)
    assert main(["cloudcam", "list"]) == 0
    assert main(["cloudcam", "status"]) == 0
    assert main(["cloudcam", "start", "--session", "cli",
                 "--source", "file", "--path", str(cloud)]) == 0
    _wait_points("cli", count=6)
    assert main(["cloudcam", "tick", "--session", "cli"]) == 0
    out = tmp_path / "cli.ply"
    assert main(["cloudcam", "export", "--session", "cli",
                 "--out", str(out)]) == 0
    assert "element vertex 6" in out.read_text(encoding="utf-8")
    png = tmp_path / "cli.png"
    assert main(["cloudcam", "render", "--session", "cli",
                 "--out", str(png), "--view", "front"]) == 0
    assert png.exists()
    assert main(["cloudcam", "stop", "--session", "cli"]) == 0
    assert main(["cloudcam", "start", "--session", "bad",
                 "--source", "nope"]) == 2
    assert main(["cloudcam", "tick", "--session", "ghost"]) == 1
    assert main(["cloudcam", "export", "--session", "cli"]) == 2

    mixin = RuntimeMocapMixin()
    help_text = mixin._control_cloudcam("", "test")
    assert "/cloudcam start" in help_text
    assert "cloudcam sessions:" in mixin._control_cloudcam(
        "list", "test")
    started = mixin._control_cloudcam("start chatty idle", "test")
    assert "streaming" in started
    ticked = mixin._control_cloudcam("tick chatty", "test")
    assert "placeholder" in ticked
    status = mixin._control_cloudcam("status chatty", "test")
    assert '"name": "chatty"' in status
    assert "cloudcam sources" in mixin._control_cloudcam(
        "sources", "test")
    assert "point(s)" in mixin._control_cloudcam(
        "points chatty", "test")
    assert "stopped" in mixin._control_cloudcam(
        "stop chatty", "test")
    assert "dropped" in mixin._control_cloudcam(
        "drop chatty", "test")
    assert peek_session("chatty") is None
    assert "/cloudcam start" in mixin._control_cloudcam(
        "bogus", "test")
