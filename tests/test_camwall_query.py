"""Wave 210: camwall parity composition."""
from __future__ import annotations

import contextlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.media.camwall import (
    CamWallError,
    drop_wall,
    get_wall,
    list_served,
    list_walls,
    load_config,
    load_wall,
    reset_walls,
    stop_wall,
)
from nomorals.tools.camwall import (
    CAMWALL_QUERY_ACTIONS,
    camwall_is_write,
    camwall_query,
    camwall_sync,
    format_camwall_query,
    register,
)

JPEG = b"\xff\xd8" + b"\x00" * 32 + b"\xff\xd9"


class _CamHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(JPEG)))
        self.end_headers()
        self.wfile.write(JPEG)


@pytest.fixture(scope="module")
def server():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _CamHandler)
    thread = threading.Thread(target=httpd.serve_forever,
                              daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture(autouse=True)
def _clean():
    reset_walls()
    yield
    for entry in list_served():
        with contextlib.suppress(CamWallError):
            stop_wall(entry["dir"])
    reset_walls()


def _ctx(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=str(tmp_path)))


def _config(server):
    return {"cameras": [
        {"name": "Front", "location": "Gate",
         "full-url": f"{server}/front.jpg"},
        {"name": "Back", "location": "Yard",
         "full-url": f"{server}/back.jpg"}]}


def test_catalogue_home_status_paged_touch_nothing(tmp_path):
    ctx = _ctx(tmp_path)
    out = camwall_query("actions", context=ctx, limit=7)
    assert out["ok"] and out["count"] == 7
    assert out["total"] == len(CAMWALL_QUERY_ACTIONS) == 22
    assert out["has_more"]
    assert out["post_only"] == [
        "load", "start", "stop", "drop", "tick", "pause",
        "resume", "focus", "wall", "server", "rows", "add",
        "snapshot", "export", "serve", "unserve"]
    names = []
    for offset in (0, 7, 14, 21):
        page = camwall_query("actions", context=ctx, limit=7,
                             offset=offset)
        names += [r["name"] for r in page["catalogue"]]
    assert names == list(CAMWALL_QUERY_ACTIONS)
    home = camwall_query("home", context=ctx)
    assert home["home"] == str(tmp_path)
    assert home["default_config"] == str(
        tmp_path / "camwall" / "cameras.json")
    assert home["walls"] == home["served"] == 0
    status = camwall_query("status", context=ctx)
    assert status["walls"] == status["cameras"] == 0
    assert status["running"] == []
    for action, key in (("walls", "walls"),
                        ("cameras", "cameras"),
                        ("served", "servers")):
        out = camwall_query(action, context=ctx)
        assert out["ok"] and out["total"] == 0 and out[key] == []
    missing = camwall_query("status", context=ctx, name="ghost")
    assert missing["error_kind"] == "not_found"
    assert "ghost" not in missing["error"]
    missing = camwall_query("cameras", context=ctx, name="ghost")
    assert missing["error_kind"] == "not_found"
    assert list(tmp_path.iterdir()) == []
    assert list_walls() == []


def test_validation_before_anything_touched(tmp_path, server):
    ctx = _ctx(tmp_path)
    assert camwall_query(
        "load", context=ctx, name="home",
        config=_config(server))["ok"]
    bad = [
        dict(action=42), dict(action="dance-secret"),
        dict(action="walls", limit=True),
        dict(action="walls", limit=1.5),
        dict(action="walls", limit=0),
        dict(action="walls", offset=-1),
        dict(action="walls", offset="1"),
        dict(action="status", query=42),
        dict(action="status", path="/tmp/x.json"),
        dict(action="walls", name="home"),
        dict(action="load", rows=0),
        dict(action="load", rows="2"),
        dict(action="load", rows=True),
        dict(action="load", server="sideways"),
        dict(action="load", config=42),
        dict(action="load", config="  "),
        dict(action="load", path="/x.json", config=_config(server)),
        dict(action="pause", name="home"),
        dict(action="pause", name="home", camera=42),
        dict(action="tick", name="home", wait="false"),
        dict(action="export", name="home", output="/tmp/w",
             overwrite="false"),
        dict(action="serve", output="/tmp/w", port=True),
        dict(action="serve", output="/tmp/w", port=70000),
        dict(action="rows", name="home", rows=0),
        dict(action="server", name="home", server="up"),
        dict(action="add", name="home"),
        dict(action="add", name="home", camera_entry="Front"),
        dict(action="snapshot", name="home", camera="Front"),
        dict(action="status", home=42),
        dict(action="status", home="  "),
    ]
    for kwargs in bad:
        out = camwall_query(context=ctx, **kwargs)
        assert not out["ok"], kwargs
        assert out["error_kind"] in (
            "bad_input", "refused", "not_found"), kwargs
    # A damaged reload leaves the old wall loaded and intact.
    out = camwall_query(
        "load", context=ctx, name="home",
        config={"cameras": [{"name": "A",
                             "full-url": "ftp://x/a.jpg"}]})
    assert not out["ok"] and out["error_kind"] == "bad_input"
    assert get_wall("home").status()["cameras"] == 2
    # A duplicate add changes nothing.
    out = camwall_query(
        "add", context=ctx, name="home",
        camera_entry={"name": "front",
                      "full-url": f"{server}/front.jpg"})
    assert out["error_kind"] == "refused"
    assert get_wall("home").status()["cameras"] == 2
    # A snapshot with no frame creates no file or parent.
    shot = tmp_path / "shots" / "front.jpg"
    out = camwall_query("snapshot", context=ctx, name="home",
                        camera="Front", output=str(shot))
    assert out["error_kind"] == "not_found"
    assert not shot.exists() and not shot.parent.exists()


def test_load_tick_control_snapshot_export_serve_flow(
        tmp_path, server):
    ctx = _ctx(tmp_path)
    loaded = camwall_query("load", context=ctx, name="home",
                           config=_config(server), rows=3)
    assert loaded["ok"] and loaded["cameras"] == 2
    assert loaded["rows"] == 3
    assert "wall home" in loaded["reply"]
    walls = camwall_query("walls", context=ctx, limit=1)
    assert walls["total"] == 1 and walls["count"] == 1
    cameras = camwall_query("cameras", context=ctx, name="home",
                            limit=1, offset=1)
    assert cameras["total"] == 2
    assert cameras["cameras"][0]["name"] == "Back"
    ticked = camwall_query("tick", context=ctx, name="home")
    assert ticked["ok"] and sorted(ticked["ticked"]) == [0, 1]
    assert all(c["has_frame"] for c in ticked["camera_list"])
    paused = camwall_query("pause", context=ctx, name="home",
                           camera="Front")
    assert paused["paused"] is True
    focused = camwall_query("focus", context=ctx, name="home",
                            camera="Back")
    states = {c["name"]: c["paused"]
              for c in focused["camera_list"]}
    assert states == {"Front": True, "Back": False}
    whole = camwall_query("wall", context=ctx, name="home")
    assert all(not c["paused"] for c in whole["camera_list"])
    assert camwall_query("server", context=ctx, name="home",
                         server="local")["server"] == "local"
    assert camwall_query("rows", context=ctx, name="home",
                         rows=4)["rows"] == 4
    added = camwall_query(
        "add", context=ctx, name="home",
        camera_entry={"name": "Side",
                      "full-url": f"{server}/side.jpg"})
    assert added["ok"] and added["id"] == 2
    shot = tmp_path / "front.jpg"
    saved = camwall_query("snapshot", context=ctx, name="home",
                          camera="Front", output=str(shot))
    assert saved["ok"] and saved["bytes"] == len(JPEG)
    assert shot.read_bytes() == JPEG
    out_dir = tmp_path / "wall-page"
    exported = camwall_query("export", context=ctx, name="home",
                             output=str(out_dir),
                             title="Home wall")
    assert exported["ok"] and exported["cameras"] == 3
    assert (out_dir / "index.html").is_file()
    served = camwall_query("serve", context=ctx,
                           output=str(out_dir), port=0)
    assert served["ok"] and served["port"] > 0
    assert camwall_query("served", context=ctx)["total"] == 1
    assert camwall_query("unserve", context=ctx,
                         output=str(out_dir))["ok"]
    gone = camwall_query("unserve", context=ctx,
                         output=str(out_dir))
    assert gone["error_kind"] == "not_found"
    started = camwall_query("start", context=ctx, name="home")
    assert started["running"] is True
    assert camwall_query("status", context=ctx)["running"] == [
        "home"]
    assert camwall_query("stop", context=ctx,
                         name="home")["running"] is False
    assert camwall_query("drop", context=ctx,
                         name="home")["dropped"] is True
    assert camwall_query("walls", context=ctx)["total"] == 0


def test_error_kinds_and_no_secret_echo(tmp_path, server):
    ctx = _ctx(tmp_path)
    missing = camwall_query(
        "load", context=ctx, name="home",
        path=str(tmp_path / "nope-secret.json"))
    assert missing["error_kind"] == "not_found"
    assert "nope-secret" not in missing["error"]
    damaged = tmp_path / "cameras.json"
    damaged.write_text("{not json", encoding="utf-8")
    out = camwall_query("load", context=ctx, name="home",
                        path=str(damaged))
    assert out["error_kind"] == "refused"
    assert str(damaged) not in out["error"]
    assert damaged.read_text(encoding="utf-8") == "{not json"
    # Credentials in the config never surface: status and the
    # exported manifest carry the URL with userinfo stripped.
    secret_cfg = {"cameras": [{
        "name": "Gate", "location": "Porch",
        "full-url": f"http://cam:hunter2@{server.split('://')[1]}"
                    "/front.jpg",
        "username": "cam", "password": "hunter2"}]}
    loaded = camwall_query("load", context=ctx, name="home",
                           config=secret_cfg)
    assert loaded["ok"]
    blob = json.dumps(loaded)
    assert "hunter2" not in blob
    assert loaded["camera_list"][0]["url"] == \
        f"{server}/front.jpg"
    out_dir = tmp_path / "page"
    assert camwall_query("export", context=ctx, name="home",
                         output=str(out_dir))["ok"]
    manifest = (out_dir / "data" / "wall.json").read_text(
        encoding="utf-8")
    assert "hunter2" not in manifest
    again = camwall_query("export", context=ctx, name="home",
                          output=str(out_dir))
    assert again["error_kind"] == "refused"
    assert str(out_dir) not in again["error"]
    bad = camwall_query(
        "add", context=ctx, name="home",
        camera_entry={"name": "X", "full-url": "ftp://x/a.jpg",
                      "password": "hunter2"})
    assert bad["error_kind"] == "bad_input"
    assert "hunter2" not in bad["error"]
    unknown = camwall_query("pause", context=ctx, name="home",
                            camera="ghost-cam")
    assert unknown["error_kind"] == "not_found"
    assert "ghost-cam" not in unknown["error"]
    no_export = camwall_query("serve", context=ctx,
                              output=str(tmp_path / "nothing"))
    assert no_export["error_kind"] == "not_found"


def test_organ_garbage_types_root_fixed(tmp_path, server):
    from nomorals.media.camwall import RequestQueue, Wall, dump_config, export_web, serve_wall
    from nomorals.media.camwall.config import camera_from_dict
    from nomorals.media.camwall.fetch import fetch_mjpeg_frame, fetch_snapshot

    for entry in (
            {"name": 42, "full-url": "http://x/a.jpg"},
            {"name": "A", "full-url": 42},
            {"name": "A", "full-url": "http://x/a.jpg",
             "password": 42},
            {"name": "A", "full-url": "http://x/a.jpg",
             "image-params": "false"},
            {"name": "A", "full-url": "http://x/a.jpg",
             "timeout_s": 0},
            {"name": "A", "full-url": "http://x/a.jpg",
             "timeout_s": "3"},
            {"name": "A", "full-url": "http://x/a.jpg",
             "refresh_s": -1},
            {"name": "A", "remote-host": "http://x",
             "image": "/a.jpg"},
            {"name": "A", "remote-host": "user@x",
             "image": "/a.jpg"},
            {"name": "A", "full-url": "http://x/a.jpg",
             "mjpeg-full-url": "ftp://x/m"},
            {"name": "A", "image": "/a.jpg"},
    ):
        with pytest.raises(CamWallError):
            camera_from_dict(entry)
    # refresh_s=0 is a real value and round-trips.
    cams = load_config({"cameras": [{
        "name": "A", "full-url": "http://x/a.jpg",
        "refresh_s": 0, "timeout_s": 3}]})
    assert cams[0].refresh_s == 0.0
    path = tmp_path / "cameras.json"
    dump_config(cams, path)
    assert load_config(path)[0].timeout_s == 3.0
    assert oct(path.stat().st_mode)[-3:] == "600"
    link = tmp_path / "link.json"
    link.symlink_to(path)
    with pytest.raises(CamWallError):
        dump_config(cams, link)
    with pytest.raises(CamWallError):
        load_config(42)
    with pytest.raises(CamWallError):
        load_config({"cameras": [
            {"name": "A", "full-url": "http://x/a.jpg"},
            {"name": "a", "full-url": "http://x/b.jpg"}]})
    wall = load_wall("organ", _config(server))
    for call in (
            lambda: Wall("x", cams, rows=0),
            lambda: Wall("x", cams, rows=True),
            lambda: Wall("x", cams, server="sideways"),
            lambda: Wall(42, cams),
            lambda: wall.set_rows(True),
            lambda: wall.set_rows(0),
            lambda: wall.tick(wait="false"),
            lambda: wall.find(True),
            lambda: wall.find(42.5),
            lambda: RequestQueue(max_length=0),
            lambda: fetch_snapshot("ftp://x/a.jpg"),
            lambda: fetch_snapshot(f"{server}/a.jpg",
                                   timeout_s=0),
            lambda: fetch_snapshot(f"{server}/a.jpg",
                                   password=42),
            lambda: fetch_mjpeg_frame(f"{server}/m",
                                      max_read_bytes=0),
            lambda: export_web(wall, tmp_path / "p",
                               overwrite="false"),
            lambda: serve_wall(tmp_path, port=True),
            lambda: stop_wall(tmp_path / "never-served"),
    ):
        with pytest.raises(CamWallError):
            call()
    # A bad reload never stops the running wall.
    wall.start()
    try:
        with pytest.raises(CamWallError):
            load_wall("organ", _config(server), rows=0)
        assert get_wall("organ").running is True
    finally:
        wall.stop()
    drop_wall("organ")


def test_home_seam_explicit_context_nm_home(tmp_path, monkeypatch,
                                            server):
    explicit = tmp_path / "explicit"
    out = camwall_query("home", home=str(explicit),
                        context=_ctx(tmp_path))
    assert out["home"] == str(explicit)
    monkeypatch.setenv("NM_HOME", str(tmp_path / "env-home"))
    out = camwall_query("home", context=_ctx(tmp_path))
    assert out["home"] == str(tmp_path)
    out = camwall_query("home")
    assert out["home"] == str(tmp_path / "env-home")
    monkeypatch.setenv("NM_HOME", "   ")
    out = camwall_query("home")
    assert out["home"] == str(Path("~/.nomorals").expanduser())
    assert not explicit.exists()
    # The default config loads from <home>/camwall/cameras.json.
    cfg_dir = tmp_path / "camwall"
    cfg_dir.mkdir()
    (cfg_dir / "cameras.json").write_text(
        json.dumps(_config(server)), encoding="utf-8")
    loaded = camwall_query("load", context=_ctx(tmp_path),
                           name="from-home")
    assert loaded["ok"] and loaded["cameras"] == 2
    # add writes back to that config (passwords and all).
    assert camwall_query(
        "add", context=_ctx(tmp_path), name="from-home",
        camera_entry={"name": "Side",
                      "full-url": f"{server}/side.jpg"})["ok"]
    doc = json.loads((cfg_dir / "cameras.json").read_text(
        encoding="utf-8"))
    assert [c["name"] for c in doc["cameras"]] == [
        "Front", "Back", "Side"]


def test_endpoint_brain_chat_cli_parity(tmp_path, monkeypatch,
                                        server):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    svc = object.__new__(DevonEndpoints)

    def req(query=None, body=None, command="GET"):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ctype, raw = svc.h_devon_camwall(req(
        body={"action": "load", "name": "home",
              "config": _config(server)}, command="POST"))
    assert status == 200 and json.loads(raw)["ok"]
    status, _ctype, raw = svc.h_devon_camwall(req(
        body={"action": "tick", "name": "home"}, command="POST"))
    assert json.loads(raw)["ticked"] == [0, 1] or \
        sorted(json.loads(raw)["ticked"]) == [0, 1]
    status, _ctype, raw = svc.h_devon_camwall(req(
        {"action": "cameras", "name": "home", "limit": "1"}))
    payload = json.loads(raw)
    assert status == 200 and payload["total"] == 2
    assert payload["count"] == 1
    status, _ctype, raw = svc.h_devon_camwall(req(
        {"action": "status", "name": "home"}))
    assert json.loads(raw)["cameras"] == 2
    for query, body, command, code in (
            ({"action": "load", "name": "home"}, None,
             "GET", 400),
            ({"action": "tick", "name": "home"}, None,
             "GET", 400),
            ({"action": "cameras", "config": "{}"}, None,
             "GET", 400),
            (None, {"action": "load", "name": "x",
                    "path": "/nope/missing.json"}, "POST", 404),
            (None, {"action": "status", "name": "ghost"},
             "POST", 404),
            (None, {"action": "walls", "limit": True},
             "POST", 400),
            (None, {"action": "tick", "name": "home",
                    "wait": "false"}, "POST", 400),
            (None, {"action": "load", "name": "x", "rows": 0,
                    "config": _config(server)}, "POST", 400),
            (None, {"action": "status", "bogus": 1},
             "POST", 400)):
        with pytest.raises(HttpError) as exc:
            svc.h_devon_camwall(req(query, body=body,
                                    command=command))
        assert exc.value.status == code, (query, body)

    from nomorals.api.devon_endpoints import ROUTE_DOCS, ROUTES
    assert ("GET", "/v1/devon/camwall", "devon_camwall") in ROUTES
    assert ("POST", "/v1/devon/camwall",
            "devon_camwall") in ROUTES
    assert "GET /v1/devon/camwall" in ROUTE_DOCS
    assert "POST /v1/devon/camwall" in ROUTE_DOCS
    assert camwall_is_write("load")
    assert camwall_is_write("snapshot")
    assert not camwall_is_write("cameras")
    assert not camwall_is_write("list")

    tools = {}

    class _Registry:
        context = _ctx(tmp_path)

        def register(self, name, fn=None, **kwargs):
            def deco(func):
                tools[name] = func
                return func
            return deco(fn) if fn else deco

    register(_Registry())
    # Bare-string sources is one config path, never char-split.
    cfg = tmp_path / "cameras.json"
    cfg.write_text(json.dumps(_config(server)), encoding="utf-8")
    loaded = tools["camwall"](action="load", sources=str(cfg),
                              node="brain")
    assert loaded["ok"] and loaded["wall"] == "brain"
    assert tools["camwall"](action="list")["walls"]
    status = tools["camwall"](action="status", node="brain")
    assert status["cameras"] == 2 and "ok" not in status
    ticked = camwall_sync(action="tick", node="brain")
    assert ticked["ok"] is True  # CLI/chat check it (wave 210)
    with pytest.raises(ValueError, match="unknown camwall"):
        tools["camwall"](action="dance")
    with pytest.raises(ValueError, match="wait"):
        tools["camwall"](action="tick", node="brain",
                         params={"wait": "false"})
    bad = camwall_sync(action="load", node="brain",
                       params={"config": {"cameras": [{
                           "name": "A",
                           "full-url": "ftp://x/a.jpg"}]}})
    assert bad["ok"] is False and bad["kind"] == "bad_url"

    from nomorals.agents.partner.runtime_camwall import RuntimeCamwallMixin
    mixin = RuntimeCamwallMixin()
    assert "home" in mixin._control_camwall("list", "t")
    assert "Front" in mixin._control_camwall("cameras home", "t")
    assert "camwall actions" in mixin._control_camwall(
        "actions", "t")
    assert "ticked" in mixin._control_camwall("tick home", "t")
    assert "no server" in mixin._control_camwall(
        f"unserve {tmp_path}/never", "t")

    from nomorals.cmdline.commands.camwall import _cmd_camwall
    from nomorals.cmdline.parser import _parser
    args = _parser().parse_args(
        ["camwall", "status", "--wall", "home"])
    assert _cmd_camwall(args, None) == 0
    args = _parser().parse_args(
        ["camwall", "tick", "--wall", "home", "--wait"])
    assert _cmd_camwall(args, None) == 0
    args = _parser().parse_args(
        ["camwall", "status", "--wall", "ghost"])
    assert _cmd_camwall(args, None) == 1
    args = _parser().parse_args(["camwall", "drop",
                                 "--wall", "brain"])
    assert _cmd_camwall(args, None) == 0
    assert format_camwall_query(
        {"ok": False, "error": "nope"}) == "camwall: nope"
