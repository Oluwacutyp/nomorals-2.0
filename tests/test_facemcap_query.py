"""Wave 213: facemcap parity composition."""
from __future__ import annotations

import json
import os
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.media.facemcap import (
    FaceMocapError, peek_take, reset_takes)
from nomorals.media.facemcap.csv import (
    CSVAnimation, CSVFrame, Timestamp)
from nomorals.media.facemcap.loader import (
    load_csv, load_manifest, load_take_json)
from nomorals.media.facemcap.mapping import (
    BoneMapping, FaceMapping, MorphMapping)
from nomorals.media.facemcap.registry import (
    load_take, register_take)
from nomorals.media.facemcap.take import (
    FaceFrame, FaceTake, FaceTakePlayer, drive_take,
    export_take_json, render_frame)
from nomorals.tools.facemcap import (
    FACEMCAP_QUERY_ACTIONS, facemcap_is_write, facemcap_query,
    format_facemcap_query, register)

_CSV = """timecode, blendshapecount, EyeBlinkLeft, JawOpen, HeadZ, Extra
00:00:00:00, 4, 0.5, 0.4, -0.5, 0.1
00:00:00:01, 4, 1.0, 0.8, -0.7, 0.2
00:00:00:02, 4, 0.0, 0.0, 0.0, 0.0
"""
_MAPPING = [
    ["eyeBlinkLeft", "EyeBlinkLeft"],
    ["jawOpen", "JawOpen"],
    [{"path": ["head"], "axis": "Z"}, "HeadZ"],
]


@pytest.fixture(autouse=True)
def _clean_takes():
    reset_takes()
    from nomorals.media.rig.registry import (
        reset_sessions as reset_rig)
    from nomorals.media.show import reset_shows
    reset_rig()
    reset_shows()
    yield
    reset_takes()
    reset_rig()
    reset_shows()


def _ctx(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=str(tmp_path)))


def _fixtures(tmp_path):
    (tmp_path / "smile.csv").write_text(_CSV, encoding="utf-8")
    (tmp_path / "smile-mapping.json").write_text(
        json.dumps(_MAPPING), encoding="utf-8")
    manifest = tmp_path / "smile.morph_anim.json"
    manifest.write_text(json.dumps({
        "csv": "smile.csv", "root_name": "smile",
        "mapping": "smile-mapping.json"}), encoding="utf-8")
    return manifest


def test_catalogue_home_status_takes_paged_create_nothing(tmp_path):
    ctx = _ctx(tmp_path)
    out = facemcap_query("actions", context=ctx, limit=5)
    assert out["ok"] and out["count"] == 5
    assert out["total"] == len(FACEMCAP_QUERY_ACTIONS) == 16
    assert out["has_more"]
    assert out["post_only"] == ["load", "drive", "export",
                                "render", "attach", "drop"]
    names = []
    for offset in (0, 5, 10, 15):
        page = facemcap_query("actions", context=ctx, limit=5,
                              offset=offset)
        names += [r["name"] for r in page["catalogue"]]
    assert names == list(FACEMCAP_QUERY_ACTIONS)
    home = facemcap_query("home", context=ctx)
    assert home["home"] == str(tmp_path)
    status = facemcap_query("status", context=ctx)
    assert status["takes"] == 0 and status["frames"] == 0
    assert status["default_loaded"] is False
    takes = facemcap_query("takes", context=ctx)
    assert takes["total"] == 0
    assert "no face takes" in takes["reply"]
    latest = facemcap_query("latest", context=ctx)
    assert latest["error_kind"] == "not_found"
    ghost = facemcap_query("take", context=ctx, name="ghost")
    assert ghost["error_kind"] == "not_found"
    assert "ghost" not in ghost["error"]
    # Reads created nothing: no default take, no files.
    assert peek_take("default") is None
    assert list(tmp_path.iterdir()) == []


def test_validation_before_anything_touched(tmp_path):
    ctx = _ctx(tmp_path)
    manifest = _fixtures(tmp_path)
    bad = [
        dict(action=42), dict(action="frobnicate-secret"),
        dict(action="takes", limit=True),
        dict(action="takes", limit=1.5),
        dict(action="takes", limit=0),
        dict(action="takes", offset=-1),
        dict(action="takes", offset="1"),
        dict(action="status", query=42),
        dict(action="status", path=str(manifest)),
        dict(action="takes", name="x"),
        dict(action="load"),
        dict(action="load", path=str(tmp_path / "take.txt")),
        dict(action="load", path=str(manifest), fps=0),
        dict(action="load", path=str(manifest), fps=True),
        dict(action="load", path=str(manifest), fps="30"),
        dict(action="load", path=str(manifest),
             fps=float("nan")),
        dict(action="load", path=str(manifest), mapping="arkit"),
        dict(action="load", path=str(tmp_path / "x.csv"),
             mapping="false"),
        dict(action="load", path=str(tmp_path / "x.csv"),
             mapping=False),
        dict(action="load", name="../escape",
             path=str(manifest)),
        dict(action="frame", name="x", index=True),
        dict(action="frame", name="x", index=1.5),
        dict(action="frame", name="x", index=-1),
        dict(action="frame", name="x", index="0"),
        dict(action="export", name="x"),
        dict(action="export", name="x", output="out.png"),
        dict(action="render", name="x", output="out.json"),
        dict(action="drive", name="x", export="out.json"),
        dict(action="attach", name="x"),
        dict(action="drop", name="a/b"),
        dict(action="morphs", rig="default"),
    ]
    for kwargs in bad:
        out = facemcap_query(context=ctx, **kwargs)
        assert not out["ok"], kwargs
        assert out["error_kind"] == "bad_input", kwargs
        assert str(manifest) not in out["error"]
    assert peek_take("default") is None
    assert facemcap_query("takes", context=ctx)["total"] == 0
    missing = facemcap_query(
        "load", context=ctx,
        path=str(tmp_path / "missing.csv"))
    assert missing["error_kind"] == "not_found"
    assert "missing.csv" not in missing["error"]
    assert facemcap_query("takes", context=ctx)["total"] == 0


def test_lifecycle_partial_replace_and_symlinks(tmp_path):
    ctx = _ctx(tmp_path)
    manifest = _fixtures(tmp_path)
    loaded = facemcap_query(
        "load", context=ctx, name="smile", path=str(manifest))
    assert loaded["ok"] and loaded["take"]["frames"] == 3
    assert loaded["take"]["source"] == "smile.morph_anim.json"
    assert str(tmp_path) not in json.dumps(loaded["take"])
    frames = facemcap_query("frames", name="smile", limit=2,
                            offset=2)
    assert frames["total"] == 3 and frames["count"] == 1
    assert not frames["has_more"]
    assert frames["frames"][0]["index"] == 2
    frame = facemcap_query("frame", name="smile", index=0)
    assert frame["frame"]["blendshapes"] == {
        "eyeBlinkLeft": 0.5, "jawOpen": 0.4}
    morphs = facemcap_query("morphs", name="smile", limit=2,
                            offset=2)
    assert [r["name"] for r in morphs["morphs"]] == [
        "HeadZ", "Extra"]
    assert morphs["morphs"][1]["mapped"] is False
    unmapped = facemcap_query("unmapped", name="smile")
    assert [r["name"] for r in unmapped["unmapped"]] == ["Extra"]
    driven = facemcap_query("drive", name="smile")
    assert driven["drive"]["frames"] == 3
    assert driven["drive"]["rig"] == "devon-default"
    bvh = tmp_path / "smile.bvh"
    driven = facemcap_query(
        "drive", name="smile", export=str(bvh),
        render_dir=str(tmp_path / "frames"))
    assert bvh.exists()
    assert len(driven["drive"]["rendered"]) == 3
    out_json = tmp_path / "out.json"
    exported = facemcap_query(
        "export", name="smile", output=str(out_json))
    assert exported["ok"] and exported["frames"] == 3
    back = load_take_json(out_json, name="smile-back")
    assert back.total == 3
    out_png = tmp_path / "f1.png"
    rendered = facemcap_query(
        "render", name="smile", index=1, output=str(out_png))
    assert rendered["ok"] and out_png.exists()
    # A damaged replacement leaves the old take loaded.
    damaged = tmp_path / "damaged.csv"
    damaged.write_text(
        "timecode, blendshapecount, EyeBlinkLeft\n"
        "00:00:00:00, 1, nan\n", encoding="utf-8")
    refused = facemcap_query(
        "load", name="smile", path=str(damaged))
    assert refused["error_kind"] == "refused"
    assert peek_take("smile").total == 3
    # Symlinked input and output are refused, never followed.
    link_in = tmp_path / "link.csv"
    link_in.symlink_to(tmp_path / "smile.csv")
    refused = facemcap_query(
        "load", name="linked", path=str(link_in))
    assert refused["error_kind"] == "refused"
    assert peek_take("linked") is None
    victim = tmp_path / "victim.json"
    victim.write_text("keep me", encoding="utf-8")
    link_out = tmp_path / "link.json"
    link_out.symlink_to(victim)
    refused = facemcap_query(
        "export", name="smile", output=str(link_out))
    assert refused["error_kind"] == "refused"
    assert victim.read_text(encoding="utf-8") == "keep me"
    # Attach to a real show; an unknown show is a 404 shape.
    from nomorals.media.mocap import MocapStateStore
    from nomorals.media.show import load_show
    load_show("gala", MocapStateStore())
    attached = facemcap_query(
        "attach", name="smile", show="gala")
    assert attached["ok"]
    assert attached["attach"]["face_take"] == "smile"
    ghost = facemcap_query("attach", name="smile", show="ghost")
    assert ghost["error_kind"] == "not_found"
    dropped = facemcap_query("drop", name="smile")
    assert dropped["ok"] and dropped["dropped"] == "smile"
    assert peek_take("smile") is None
    again = facemcap_query("drop", name="smile")
    assert again["error_kind"] == "not_found"


def test_organ_garbage_type_sibling_fixes(tmp_path):
    manifest = _fixtures(tmp_path)
    for bad in (42, True, None):
        with pytest.raises(FaceMocapError):
            Timestamp.parse(bad)
    with pytest.raises(FaceMocapError):
        Timestamp.parse("00:00:00:nan")
    with pytest.raises(FaceMocapError):
        Timestamp(0, 0, 0, True)
    assert Timestamp.parse("00:00:00:00").to_seconds(30) == 0.0
    with pytest.raises(FaceMocapError):
        Timestamp(0, 0, 1, 0).to_seconds(True)
    with pytest.raises(FaceMocapError):
        CSVAnimation.parse(42)
    with pytest.raises(FaceMocapError):
        CSVAnimation.parse(
            "timecode, count, A, A\n00:00:00:00, 2, 0.1, 0.2\n")
    with pytest.raises(FaceMocapError):
        CSVAnimation.parse(
            "timecode, count, A\n00:00:00:00, 1, inf\n")
    with pytest.raises(FaceMocapError):
        CSVFrame(Timestamp(0, 0, 0, 0), "abc")
    with pytest.raises(FaceMocapError):
        MorphMapping("")
    with pytest.raises(FaceMocapError):
        BoneMapping(path="head", axis=(0, 0, 1))
    with pytest.raises(FaceMocapError):
        BoneMapping(path=("head",), axis=(True, 0, 0))
    with pytest.raises(FaceMocapError):
        BoneMapping(path=("head",), axis=(0, 0, 0))
    # scale 0 / offset 0 are real, never widened.
    held = BoneMapping(path=("head",), axis=(0, 0, 1),
                       offset=0, scale=0)
    assert held.scale == 0.0 and held.offset == 0.0
    with pytest.raises(FaceMocapError):
        FaceMapping.from_json(
            [["eyeBlinkLeft", "A"], ["eyeBlinkLeft", "B"]])
    with pytest.raises(FaceMocapError):
        FaceMapping.from_json("eyeBlinkLeft")
    with pytest.raises(FaceMocapError):
        FaceMapping.from_file(42)
    with pytest.raises(FaceMocapError):
        FaceFrame(0.0, {"jawOpen": True}, {})
    with pytest.raises(FaceMocapError):
        FaceFrame(0.0, {}, {"head": "123"})
    frame = FaceFrame(0, {"jawOpen": 0}, {"head": (0, 0, 0)})
    assert frame.time_s == 0.0
    assert frame.blendshapes == {"jawOpen": 0.0}
    with pytest.raises(FaceMocapError):
        FaceTake.from_json({
            "format": "face-take-v1", "fps": True,
            "morphs": [], "frames": [
                {"blendshapes": {}, "bones": {}}]})
    with pytest.raises(FaceMocapError):
        FaceTake.from_json({
            "format": "face-take-v1", "fps": 30,
            "morphs": [], "unmapped": "Extra", "frames": [
                {"blendshapes": {}, "bones": {}}]})
    with pytest.raises(FaceMocapError):
        FaceTakePlayer(object())
    take = load_take("smile", manifest)
    with pytest.raises(FaceMocapError):
        drive_take(object(), take)
    with pytest.raises(FaceMocapError):
        render_frame(object(), take, True, tmp_path / "x.png")
    with pytest.raises(FaceMocapError):
        export_take_json(take, tmp_path / "x.png")
    assert not (tmp_path / "x.png").exists()
    # Loader garbage never launders into identity/defaults.
    csv_path = tmp_path / "smile.csv"
    for kwargs in ({"fps": 0}, {"fps": "30"}, {"fps": True},
                   {"mapping": False}, {"mapping": "false"},
                   {"root_name": 42}, {"name": ""}):
        with pytest.raises(FaceMocapError):
            load_csv(csv_path, **kwargs)
    with pytest.raises(FaceMocapError):
        load_take("x", manifest, fps=30)
    bad_manifest = tmp_path / "bad.morph_anim.json"
    bad_manifest.write_text(json.dumps({
        "csv": "smile.csv", "root_name": "smile",
        "fps": True}), encoding="utf-8")
    with pytest.raises(FaceMocapError):
        load_manifest(bad_manifest)
    # A garbage attach leaves the show's old player in place.
    from nomorals.media.mocap import MocapStateStore
    from nomorals.media.show import Show, ShowError
    show = Show("gala", MocapStateStore())
    show.attach_face_take(take.player())
    with pytest.raises(ShowError):
        show.attach_face_take(object())
    assert show._resources["face_take"].name == "smile"
    # register_take shares the same registry as a file load.
    register_take("copy", load_take_json(
        _exported(tmp_path, take), name="copy"))
    assert peek_take("copy") is not None


def _exported(tmp_path, take):
    out = tmp_path / "roundtrip.json"
    export_take_json(take, out)
    return out


def test_home_resolution_order(tmp_path, monkeypatch):
    explicit = tmp_path / "explicit"
    ctx_home = tmp_path / "ctx"
    env_home = tmp_path / "env"
    monkeypatch.setenv("NM_HOME", str(env_home))
    out = facemcap_query("home", home=str(explicit),
                         context=_ctx(ctx_home))
    assert out["home"] == str(explicit)
    out = facemcap_query("home", context=_ctx(ctx_home))
    assert out["home"] == str(ctx_home)
    out = facemcap_query("home")
    assert out["home"] == str(env_home)
    monkeypatch.setenv("NM_HOME", "   ")
    out = facemcap_query("home")
    assert out["home"] == os.path.expanduser("~/.nomorals")
    legacy = SimpleNamespace(
        settings=SimpleNamespace(home="~/facemcap-home-check"))
    out = facemcap_query("home", context=legacy)
    assert out["home"] == os.path.expanduser(
        "~/facemcap-home-check")
    bad = facemcap_query("home", home=42)
    assert bad["error_kind"] == "bad_input"
    assert not explicit.exists() and not ctx_home.exists()


def test_endpoint_and_brain_tool_parity(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    manifest = _fixtures(tmp_path)
    svc = object.__new__(DevonEndpoints)

    def req(query=None, body=None, command="GET"):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ctype, raw = svc.h_devon_facemcap(req(
        body={"action": "load", "name": "web",
              "path": str(manifest)},
        command="POST"))
    payload = json.loads(raw)
    assert status == 200 and payload["ok"]
    assert payload["take"]["name"] == "web"
    status, _ctype, raw = svc.h_devon_facemcap(req(
        {"action": "takes", "limit": "1", "offset": "0"}))
    payload = json.loads(raw)
    assert status == 200 and payload["total"] == 1
    status, _ctype, raw = svc.h_devon_facemcap(req(
        {"action": "frames", "name": "web", "limit": "2"}))
    payload = json.loads(raw)
    assert status == 200 and payload["count"] == 2
    assert payload["total"] == 3 and payload["has_more"]
    status, _ctype, raw = svc.h_devon_facemcap(req(
        {"action": "frame", "name": "web", "index": "0"}))
    assert status == 200
    for query, body, command, code in (
            ({"action": "load", "path": str(manifest)}, None,
             "GET", 400),
            ({"action": "export", "name": "web"}, None,
             "GET", 400),
            ({"action": "drop", "name": "web"}, None,
             "GET", 400),
            ({"action": "takes", "path": str(manifest)}, None,
             "GET", 400),
            (None, {"action": "take", "name": "ghost"},
             "POST", 404),
            (None, {"action": "frame", "name": "web",
                    "index": 99}, "POST", 404),
            (None, {"action": "load", "path": str(manifest),
                    "fps": 0}, "POST", 400),
            (None, {"action": "load",
                    "path": str(tmp_path / "x.csv"),
                    "mapping": "false"}, "POST", 400),
            (None, {"action": "takes", "limit": True},
             "POST", 400),
            (None, {"action": "takes", "limit": 1.5},
             "POST", 400),
            (None, {"action": 42}, "POST", 400),
            (None, {"action": "status", "bogus": 1},
             "POST", 400)):
        with pytest.raises(HttpError) as exc:
            svc.h_devon_facemcap(req(query, body=body,
                                    command=command))
        assert exc.value.status == code, (query, body)
    from nomorals.api.devon_endpoints import ROUTES, ROUTE_DOCS
    assert ("GET", "/v1/devon/facemcap",
            "devon_facemcap") in ROUTES
    assert ("POST", "/v1/devon/facemcap",
            "devon_facemcap") in ROUTES
    assert "GET /v1/devon/facemcap" in ROUTE_DOCS
    assert "POST /v1/devon/facemcap" in ROUTE_DOCS
    assert facemcap_is_write("load")
    assert facemcap_is_write("drop")
    assert not facemcap_is_write("takes")
    assert not facemcap_is_write("frame")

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
    done = tools["facemcap"](
        action="load", sources=str(manifest), node="brain")
    assert done["ok"] and done["name"] == "brain"
    assert "reply" not in done
    status = tools["facemcap"](action="status", node="brain")
    assert status["name"] == "brain"
    listing = tools["facemcap"](action="list")
    assert {t["name"] for t in listing["takes"]} >= {
        "brain", "web"}
    frame = tools["facemcap"](
        action="frame", node="brain", params={"index": 0})
    assert frame["index"] == 0 and frame["total"] == 3
    with pytest.raises(ValueError, match="unknown facemcap"):
        tools["facemcap"](action="bogus")
    with pytest.raises(ValueError, match="one recording"):
        tools["facemcap"](action="load",
                          sources=[str(manifest), str(manifest)])
    with pytest.raises(ValueError, match="params must be"):
        tools["facemcap"](action="load", params="fps=30")
    with pytest.raises(ValueError, match="positive finite"):
        tools["facemcap"](
            action="load", sources=[str(tmp_path / "smile.csv")],
            params={"fps": 0})
    with pytest.raises(FaceMocapError):
        tools["facemcap"](action="status", node="ghost")
    assert format_facemcap_query(
        {"ok": False, "error": "nope"}) == "facemcap: nope"


def test_cli_and_chat_parity(tmp_path, monkeypatch):
    from nomorals.agents.partner.runtime_mocap import (
        RuntimeMocapMixin)
    from nomorals.cmdline.dispatch import main

    manifest = _fixtures(tmp_path)
    assert main(["facemcap", "list"]) == 0
    assert main(["facemcap", "load", "--session", "cli",
                 "--path", str(manifest)]) == 0
    assert main(["facemcap", "status", "--session", "cli"]) == 0
    assert main(["facemcap", "frame", "--session", "cli",
                 "--index", "0"]) == 0
    assert main(["facemcap", "frame", "--session", "cli",
                 "--index", "99"]) == 2
    assert main(["facemcap", "drive", "--session", "cli",
                 "--rig", "default"]) == 0
    out = tmp_path / "cli.json"
    assert main(["facemcap", "export", "--session", "cli",
                 "--out", str(out)]) == 0
    assert json.loads(out.read_text(
        encoding="utf-8"))["format"] == "face-take-v1"
    png = tmp_path / "cli.png"
    assert main(["facemcap", "render", "--session", "cli",
                 "--rig", "default", "--index", "1",
                 "--out", str(png)]) == 0
    assert png.exists()
    assert main(["facemcap", "load", "--session", "bad",
                 "--path", str(tmp_path / "missing.csv")]) == 1
    assert main(["facemcap", "export", "--session", "cli"]) == 2
    assert main(["facemcap", "drop", "--session", "cli"]) == 0

    monkeypatch.chdir(tmp_path)
    mixin = RuntimeMocapMixin()
    help_text = mixin._control_facemcap("", "test")
    assert "/facemcap load" in help_text
    assert "facemcap takes:" in mixin._control_facemcap(
        "list", "test")
    loaded = mixin._control_facemcap(
        f"load {manifest} chatty", "test")
    assert "chatty loaded: 3 frames" in loaded
    status = mixin._control_facemcap("status chatty", "test")
    assert json.loads(status)["frames"] == 3
    frame = mixin._control_facemcap("frame chatty 0", "test")
    assert json.loads(frame)["index"] == 0
    assert "has frames 0..2, got 99" in mixin._control_facemcap(
        "frame chatty 99", "test")
    assert "whole number" in mixin._control_facemcap(
        "frame chatty nope", "test")
    assert "driven through rig" in mixin._control_facemcap(
        "drive chatty", "test")
    exported = mixin._control_facemcap("export chatty", "test")
    assert "facemcap-chatty.json" in exported
    assert (tmp_path / "facemcap-chatty.json").exists()
    rendered = mixin._control_facemcap("render chatty 1", "test")
    assert "facemcap-chatty-1.png" in rendered
    assert (tmp_path / "facemcap-chatty-1.png").exists()
    assert "morphs (4)" in mixin._control_facemcap(
        "morphs chatty", "test")
    assert "unmapped morphs (1): Extra" in \
        mixin._control_facemcap("unmapped chatty", "test")
    assert "chatty dropped" in mixin._control_facemcap(
        "drop chatty", "test")
    assert peek_take("chatty") is None
    assert "/facemcap load" in mixin._control_facemcap(
        "bogus", "test")
