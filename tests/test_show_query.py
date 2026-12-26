"""Wave 217: live show parity composition."""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.media.cloudcam import peek_session as peek_cc
from nomorals.media.mocap import MocapStateStore
from nomorals.media.mocap.bvh import (
    Joint,
    Skeleton,
    SkeletonFrame,
    write_bvh,
)
from nomorals.media.rig import peek_session as peek_rig
from nomorals.media.show import (
    Show,
    ShowError,
    peek_show,
    reset_shows,
)
from nomorals.media.show.player import TakePlayer
from nomorals.media.show.registry import load_show
from nomorals.media.show.web import (
    export_web,
    list_demos,
    serve_demo,
    stop_demo,
)
from nomorals.tools.show import (
    SHOW_QUERY_ACTIONS,
    format_show_query,
    register,
    show_is_write,
    show_query,
)


@pytest.fixture(autouse=True)
def _clean_shows():
    from nomorals.media.cloudcam.registry import (
        reset_sessions as reset_cloudcam,
    )
    from nomorals.media.rig.registry import (
        reset_sessions as reset_rig,
    )

    def _reset():
        for demo in list_demos():
            stop_demo(demo["dir"])
        reset_shows()
        reset_cloudcam()
        reset_rig()

    _reset()
    yield
    _reset()


def _ctx(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=str(tmp_path)))


def _write_bvh(tmp_path: Path, name: str = "take.bvh") -> Path:
    head = Joint(name="Head", offset=(0.0, 10.0, 0.0),
                 channels=("Zrotation", "Xrotation",
                           "Yrotation"),
                 children=[])
    hips = Joint(name="Hips", offset=(0.0, 0.0, 0.0),
                 channels=("Xposition", "Yposition",
                           "Zposition", "Zrotation",
                           "Xrotation", "Yrotation"),
                 children=[head])
    frames = [SkeletonFrame(values={
        "Hips": (0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
        "Head": (0.0, float(i * 15.0), 0.0)}) for i in range(4)]
    path = tmp_path / name
    path.write_text(write_bvh(Skeleton(root=hips), frames),
                    encoding="utf-8")
    return path


def test_catalogue_home_status_shows_events_paged_create_nothing(
        tmp_path):
    ctx = _ctx(tmp_path)
    out = show_query("status", context=ctx)
    assert out["ok"] and out["shows"] == 0
    assert out["home"] == str(tmp_path)
    assert out["default_loaded"] is False
    # Reads create nothing: no show, rig or cloudcam appears.
    assert peek_show("default") is None
    assert peek_rig("default") is None
    assert peek_cc("default") is None
    page1 = show_query("actions", limit=10, offset=0)
    page2 = show_query("actions", limit=10, offset=10)
    page3 = show_query("actions", limit=10, offset=20)
    names = [r["name"] for r in page1["catalogue"]
             + page2["catalogue"] + page3["catalogue"]]
    assert names == list(SHOW_QUERY_ACTIONS)
    assert page1["total"] == 25 and page1["has_more"]
    assert not page3["has_more"]
    states = show_query("states", limit=100)
    assert [r["state"] for r in states["states"]] == [
        "idle", "arming", "live", "paused", "stopping",
        "done", "failed"]
    phases = show_query("phases")
    assert [r["phase"] for r in phases["phases"]] == [
        "capture", "drive", "render", "publish"]
    assert show_query("home", context=ctx)["home"] == str(
        tmp_path)
    assert show_query("shows")["total"] == 0
    assert show_query("demos")["total"] == 0
    latest = show_query("latest")
    assert not latest["ok"]
    assert latest["error_kind"] == "not_found"
    ghost = show_query("show", name="ghost")
    assert ghost["error_kind"] == "not_found"
    created = show_query("create", name="gala", context=ctx)
    assert created["ok"] and created["show"]["state"] == "idle"
    assert show_query("latest")["latest"]["name"] == "gala"
    listing = show_query("shows", query="gal")
    assert listing["total"] == 1
    assert show_query("shows", query="nope")["total"] == 0
    show_query("start", name="gala")
    events = show_query("events", name="gala", limit=2)
    assert events["count"] == 2 and events["total"] >= 4
    assert events["has_more"]
    rest = show_query("events", name="gala", limit=100,
                      offset=2)
    kinds = [e["kind"] for e in events["events"]
             + rest["events"]]
    assert len(kinds) == events["total"]
    assert len(set(range(len(kinds)))) == len(kinds)
    assert "show gala: live" in show_query(
        "status", name="gala")["reply"]


def test_validation_before_anything_touched(tmp_path):
    out_file = tmp_path / "never.bvh"
    cases = [
        ({"action": 42}, "bad_input"),
        ({"action": "bogus"}, "bad_input"),
        ({"action": "shows", "limit": True}, "bad_input"),
        ({"action": "shows", "limit": 0}, "bad_input"),
        ({"action": "shows", "offset": -1}, "bad_input"),
        ({"action": "shows", "name": "x"}, "bad_input"),
        ({"action": "create", "name": "a/b"}, "bad_input"),
        ({"action": "create", "name": 42}, "bad_input"),
        ({"action": "create", "fps": 0}, "bad_input"),
        ({"action": "create", "fps": "false"}, "bad_input"),
        ({"action": "create", "fps": math.nan}, "bad_input"),
        ({"action": "create", "fps": math.inf}, "bad_input"),
        ({"action": "create", "cloudcam_source": "nope"},
         "bad_input"),
        ({"action": "create", "endpoint": "tcp://x"},
         "bad_input"),
        ({"action": "create", "cloudcam": "cam",
          "cloudcam_source": "idle"}, "bad_input"),
        ({"action": "create", "take": str(tmp_path / "x.txt")},
         "bad_input"),
        ({"action": "run", "ticks": 0}, "bad_input"),
        ({"action": "run", "ticks": True}, "bad_input"),
        ({"action": "run", "interval_s": -1}, "bad_input"),
        ({"action": "web", "output": str(tmp_path / "d"),
          "overwrite": "false"}, "bad_input"),
        ({"action": "web", "output": str(tmp_path / "d"),
          "width": 0}, "bad_input"),
        ({"action": "web", "output": str(tmp_path / "d"),
          "max_frames": 0}, "bad_input"),
        ({"action": "export", "output": str(out_file) + ".txt"},
         "bad_input"),
        ({"action": "export"}, "bad_input"),
        ({"action": "serve", "output": str(tmp_path),
          "port": 70000}, "bad_input"),
        ({"action": "serve", "output": str(tmp_path),
          "port": True}, "bad_input"),
        ({"action": "attach_rig"}, "bad_input"),
        ({"action": "load_take"}, "bad_input"),
        ({"action": "start", "name": "ghost"}, "not_found"),
        ({"action": "create", "rig": "ghost"}, "not_found"),
        ({"action": "create", "cloudcam": "ghost"},
         "not_found"),
        ({"action": "create",
          "take": str(tmp_path / "missing.bvh")}, "not_found"),
    ]
    for kwargs, kind in cases:
        out = show_query(**kwargs)
        assert not out["ok"], kwargs
        assert out["error_kind"] == kind, (kwargs, out)
        assert str(tmp_path) not in out["error"], kwargs
    # Nothing was created or written by any refusal.
    assert peek_show("default") is None
    assert peek_rig("default") is None
    assert peek_cc("default") is None
    assert not out_file.exists()
    assert not (tmp_path / "d").exists()


def test_lifecycle_partial_replace_and_symlinks(tmp_path):
    bvh = _write_bvh(tmp_path)
    created = show_query("create", name="gala",
                         take=str(bvh))
    assert created["ok"]
    assert created["show"]["take"]["name"] == "take.bvh"
    assert str(tmp_path) not in json.dumps(created)
    # A bad take never replaces the live show.
    bad = tmp_path / "bad.bvh"
    bad.write_text("not a bvh", encoding="utf-8")
    refused = show_query("create", name="gala", take=str(bad))
    assert not refused["ok"]
    assert peek_show("gala").take.total == 4
    # Symlinked take refused, path never echoed.
    link = tmp_path / "link.bvh"
    os.symlink(bvh, link)
    refused = show_query("load_take", name="gala",
                         take=str(link))
    assert refused["error_kind"] == "refused"
    assert str(tmp_path) not in refused["error"]
    started = show_query("start", name="gala")
    assert started["ok"]
    assert started["auto_attached"] == [
        "rig:default", "cloudcam:idle"]
    assert started["show"]["state"] == "live"
    again = show_query("start", name="gala")
    assert again["error_kind"] == "refused"  # bad transition
    ran = show_query("run", name="gala", ticks=3,
                     interval_s=0)
    assert ran["ok"] and ran["show"]["posed"] >= 3
    out_bvh = tmp_path / "out.bvh"
    exported = show_query("export", name="gala",
                          output=str(out_bvh))
    assert exported["ok"] and out_bvh.exists()
    assert exported["export"]["path"] == "out.bvh"
    assert str(tmp_path) not in json.dumps(exported)
    demo = tmp_path / "demo"
    web = show_query("web", name="gala", output=str(demo),
                     ticks=5, max_frames=10)
    assert web["ok"] and (demo / "index.html").exists()
    assert web["web"]["dir"] == "demo"
    assert str(tmp_path) not in json.dumps(web)
    # Non-empty dir without overwrite refused; "false" never
    # laundered (validation test) and True honoured.
    assert show_query("web", name="gala",
                      output=str(demo))["error_kind"] == "refused"
    assert show_query("web", name="gala", output=str(demo),
                      overwrite=True)["ok"]
    served = show_query("serve", output=str(demo), port=0)
    assert served["ok"] and served["serve"]["port"] > 0
    assert served["serve"]["demo"] == "demo"
    assert show_query("demos")["total"] == 1
    # Re-serving elsewhere is refused, never silently ignored.
    moved = show_query("serve", output=str(demo), port=1)
    assert moved["error_kind"] == "refused"
    assert show_query("unserve", output=str(demo))["ok"]
    assert show_query("demos")["total"] == 0
    paused = show_query("pause", name="gala")
    assert paused["show"]["state"] == "paused"
    assert show_query("resume", name="gala")["show"][
        "state"] == "live"
    assert show_query("tick", name="gala")["ok"]
    assert show_query("stop", name="gala")["show"][
        "state"] == "done"
    dropped = show_query("drop", name="gala")
    assert dropped["ok"] and peek_show("gala") is None
    assert show_query("drop", name="gala")[
        "error_kind"] == "not_found"


def test_organ_garbage_type_sibling_fixes(tmp_path):
    store = MocapStateStore()
    for fps in (0, -1, "15", True, math.nan, math.inf):
        with pytest.raises(ShowError):
            Show("x", store, fps=fps)
    with pytest.raises(ShowError):
        Show(42, store)  # type: ignore[arg-type]
    with pytest.raises(ShowError):
        Show("a/b", store)
    with pytest.raises(ShowError):
        Show("x", store, render_dir=42)  # type: ignore[arg-type]
    show = Show("x", store)
    show._record("probe", {})
    assert show.events(0) == []  # falsy zero is real
    assert len(show.events(1)) == 1
    for limit in (-1, True, "1", 1.5):
        with pytest.raises(ShowError):
            show.events(limit)  # type: ignore[arg-type]
    for ticks, interval in ((True, 0.0), (0, 0.0),
                            (1, math.nan), (1, "0"),
                            (1, True)):
        with pytest.raises(ShowError):
            show.run(ticks, interval)  # type: ignore[arg-type]
    # Garbage attach refused before anything is stored.
    with pytest.raises(ShowError):
        show.attach_rig(object())
    with pytest.raises(ShowError):
        show.attach_cloudcam(object())
    assert "rig" not in show.status()["resources"]
    assert "cloudcam" not in show.status()["resources"]
    # Take loading: no path echo, kinds named.
    with pytest.raises(ShowError) as exc:
        show.load_take(str(tmp_path / "missing.bvh"))
    assert exc.value.kind == "missing_take"
    assert str(tmp_path) not in str(exc.value)
    with pytest.raises(ShowError):
        TakePlayer.from_bvh(42)  # type: ignore[arg-type]
    # Registry: a failed replacement build keeps the old show.
    old = load_show("keep", MocapStateStore())
    with pytest.raises(ShowError):
        load_show("keep", MocapStateStore(), fps=math.nan)
    assert peek_show("keep") is old
    # Web export validation + already-serving honesty.
    live = load_show("webby", MocapStateStore())
    show_query("start", name="webby")
    show_query("run", name="webby", ticks=2)
    for kwargs in ({"overwrite": "false"}, {"width": 0},
                   {"width": "64"}, {"ticks": True},
                   {"max_frames": 0}, {"title": 42}):
        with pytest.raises(ShowError):
            export_web(live, tmp_path / "d2", **kwargs)
    a_file = tmp_path / "afile"
    a_file.write_text("x", encoding="utf-8")
    with pytest.raises(ShowError):
        export_web(live, a_file)
    demo = tmp_path / "demo2"
    export_web(live, demo, ticks=2)
    status = serve_demo(demo)
    assert serve_demo(demo)["port"] == status["port"]
    with pytest.raises(ShowError) as exc:
        serve_demo(demo, port=status["port"] + 1
                   if status["port"] < 65535 else 1)
    assert exc.value.kind == "already_serving"
    with pytest.raises(ShowError):
        serve_demo(demo, port=True)
    with pytest.raises(ShowError):
        serve_demo(42)  # type: ignore[arg-type]
    stop_demo(demo)


def test_home_resolution_order(tmp_path, monkeypatch):
    explicit = tmp_path / "explicit"
    ctx_home = tmp_path / "ctx"
    env_home = tmp_path / "env"
    monkeypatch.setenv("NM_HOME", str(env_home))
    assert show_query("home", home=str(explicit),
                      context=_ctx(ctx_home))["home"] == str(
                          explicit)
    assert show_query("home", context=_ctx(ctx_home))[
        "home"] == str(ctx_home)
    assert show_query("home")["home"] == str(env_home)
    monkeypatch.setenv("NM_HOME", "   ")
    blank = show_query("home")["home"]
    assert blank.endswith(".nomorals") and " " not in blank
    bad = show_query("home", home=42)
    assert not bad["ok"] and bad["error_kind"] == "bad_input"
    bad = show_query("home", home="   ")
    assert not bad["ok"]


def test_endpoint_and_brain_tool_parity(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    bvh = _write_bvh(tmp_path)
    svc = object.__new__(DevonEndpoints)

    def req(query=None, body=None, command="GET"):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ctype, raw = svc.h_devon_show(req(
        body={"action": "create", "name": "web",
              "take": str(bvh)}, command="POST"))
    payload = json.loads(raw)
    assert status == 200 and payload["ok"]
    assert payload["show"]["name"] == "web"
    assert str(tmp_path) not in raw.decode()
    status, _ctype, raw = svc.h_devon_show(req(
        {"action": "shows", "limit": "1", "offset": "0"}))
    payload = json.loads(raw)
    assert status == 200 and payload["total"] == 1
    status, _ctype, raw = svc.h_devon_show(req(
        {"action": "states", "limit": "2"}))
    assert json.loads(raw)["count"] == 2
    for query, body, command, code in (
            ({"action": "start"}, None, "GET", 400),
            ({"action": "create"}, None, "GET", 400),
            ({"action": "drop"}, None, "GET", 400),
            ({"action": "shows", "take": str(bvh)}, None,
             "GET", 400),
            (None, {"action": "show", "name": "ghost"},
             "POST", 404),
            (None, {"action": "create", "fps": 0},
             "POST", 400),
            (None, {"action": "web", "output": str(tmp_path),
                    "overwrite": "false"}, "POST", 400),
            (None, {"action": "shows", "limit": True},
             "POST", 400),
            (None, {"action": "shows", "limit": 1.5},
             "POST", 400),
            (None, {"action": 42}, "POST", 400),
            (None, {"action": "status", "bogus": 1},
             "POST", 400),
            (None, {"action": "pause", "name": "web"},
             "POST", 403)):
        with pytest.raises(HttpError) as exc:
            svc.h_devon_show(req(query, body=body,
                                 command=command))
        assert exc.value.status == code, (query, body)
    from nomorals.api.devon_endpoints import ROUTES, ROUTE_DOCS
    assert ("GET", "/v1/devon/show", "devon_show") in ROUTES
    assert ("POST", "/v1/devon/show", "devon_show") in ROUTES
    assert "GET /v1/devon/show" in ROUTE_DOCS
    assert "POST /v1/devon/show" in ROUTE_DOCS
    assert show_is_write("create") and show_is_write("serve")
    assert not show_is_write("shows")
    assert not show_is_write("events")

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
    made = tools["show"](action="create", node="brain",
                         sources=str(bvh))
    assert made["name"] == "brain" and "reply" not in made
    assert made["take"]["total"] == 4
    started = tools["show"](action="start", node="brain")
    assert started["state"] == "live"
    assert started["auto_attached"]
    listing = tools["show"](action="list")
    assert {s["name"] for s in listing["shows"]} >= {
        "brain", "web"}
    events = tools["show"](action="events", node="brain",
                           params={"limit": 0})
    assert events["events"] == []
    with pytest.raises(ValueError, match="unknown show"):
        tools["show"](action="bogus")
    with pytest.raises(ValueError, match="one take file"):
        tools["show"](action="create",
                      sources=[str(bvh), str(bvh)])
    with pytest.raises(ValueError, match="params must be"):
        tools["show"](action="create", params="fps=15")
    with pytest.raises(ValueError, match="fps must be"):
        tools["show"](action="create", params={"fps": 0})
    with pytest.raises(ShowError):
        tools["show"](action="status", node="ghost")
    assert format_show_query(
        {"ok": False, "error": "nope"}) == "show: nope"


def test_cli_and_chat_parity(tmp_path, monkeypatch):
    from nomorals.agents.partner.runtime_mocap import (
        RuntimeMocapMixin,
    )
    from nomorals.cmdline.dispatch import main

    bvh = _write_bvh(tmp_path)
    assert main(["show", "list"]) == 0
    assert main(["show", "states"]) == 0
    assert main(["show", "create", "--session", "cli",
                 "--take", str(bvh)]) == 0
    assert main(["show", "status", "--session", "cli"]) == 0
    assert main(["show", "start", "--session", "cli"]) == 0
    assert main(["show", "tick", "--session", "cli"]) == 0
    assert main(["show", "events", "--session", "cli"]) == 0
    out = tmp_path / "cli.bvh"
    assert main(["show", "export", "--session", "cli",
                 "--out", str(out)]) == 0
    assert out.exists()
    demo = tmp_path / "clidemo"
    assert main(["show", "web", "--session", "cli",
                 "--out", str(demo), "--ticks", "5"]) == 0
    assert (demo / "index.html").exists()
    assert main(["show", "demos"]) == 0
    assert main(["show", "stop", "--session", "cli"]) == 0
    assert main(["show", "drop", "--session", "cli"]) == 0
    assert main(["show", "status", "--session", "ghost"]) == 1
    assert main(["show", "web", "--session", "cli"]) == 2

    mixin = RuntimeMocapMixin()
    help_text = mixin._control_live("", "test")
    assert "/live create" in help_text
    assert "shows:" in mixin._control_live("list", "test")
    assert "created" in mixin._control_live(
        "create chatty", "test")
    assert "live" in mixin._control_live("start chatty", "test")
    assert "tick" in mixin._control_live("tick chatty", "test")
    assert '"name": "chatty"' in mixin._control_live(
        "status chatty", "test")
    assert "show states" in mixin._control_live("states", "test")
    assert "events:" in mixin._control_live(
        "events chatty", "test")
    assert "paused" in mixin._control_live(
        "pause chatty", "test")
    assert "live again" in mixin._control_live(
        "resume chatty", "test")
    assert "stopped" in mixin._control_live(
        "stop chatty", "test")
    assert "dropped" in mixin._control_live(
        "drop chatty", "test")
    assert peek_show("chatty") is None
    assert "/live create" in mixin._control_live(
        "bogus", "test")
