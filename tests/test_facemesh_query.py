"""Wave 208: facemesh parity composition."""
from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

import nomorals.tools.facemesh as fm_tool
from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.media.facemcap.registry import _TAKES, list_takes, register_take, reset_takes
from nomorals.media.facemcap.take import FaceFrame, FaceTake
from nomorals.media.facemesh.capture import (
    CaptureResult,
    capture_camera,
    capture_image,
    capture_video,
)
from nomorals.media.facemesh.errors import FaceMeshError
from nomorals.media.facemesh.provision import ensure_model, facemesh_home, mediapipe_status
from nomorals.media.facemesh.take import landmarks_to_take
from nomorals.tools.facemesh import (
    FACEMESH_QUERY_ACTIONS,
    facemesh_is_write,
    facemesh_query,
    format_facemesh_query,
    register,
)


@pytest.fixture(autouse=True)
def _clean_registry():
    reset_takes()
    yield
    reset_takes()


def _ctx(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=str(tmp_path)))


def _take(name="default", frames=3):
    return FaceTake(
        name=name, root_name=name, fps=30.0,
        morph_names=["jawOpen", "tongueOut"],
        frames=[FaceFrame(
            time_s=i / 30.0,
            blendshapes={"jawOpen": i / 10.0, "tongueOut": 0.0},
            bones={"head": (0.0, float(i), 0.0)})
            for i in range(frames)],
        source="recording.mp4")


def _result(name="default", frames=3):
    return CaptureResult(
        take=_take(name, frames), frames_read=frames + 1,
        frames_with_face=frames, frames_skipped=1,
        first_landmarks=[(0.1, 0.2, 0.3)] * 468)


def test_catalogue_home_status_paged_touch_nothing(tmp_path):
    ctx = _ctx(tmp_path)
    out = facemesh_query("actions", context=ctx, limit=5)
    assert out["ok"] and out["count"] == 5
    assert out["total"] == len(FACEMESH_QUERY_ACTIONS) == 13
    assert out["has_more"]
    assert out["post_only"] == ["capture", "landmarks",
                                "camera", "drop"]
    page2 = facemesh_query("actions", context=ctx, limit=5,
                           offset=5)
    page3 = facemesh_query("actions", context=ctx, limit=5,
                           offset=10)
    names = [r["name"] for r in out["catalogue"]
             + page2["catalogue"] + page3["catalogue"]]
    assert names == list(FACEMESH_QUERY_ACTIONS)
    shapes = facemesh_query("blendshapes", context=ctx, limit=4,
                            offset=48)
    assert shapes["total"] == 52 and shapes["count"] == 4
    assert shapes["blendshapes"][-1]["name"] == "tongueOut"
    assert "always 0" in shapes["blendshapes"][-1]["note"]
    home = facemesh_query("home", context=ctx)
    assert home["home"] == str(tmp_path)
    assert home["model_path"].endswith(
        "media/facemesh/models/face_landmarker.task")
    status = facemesh_query("status", context=ctx)
    assert status["takes"] == 0 and status["damaged"] == 0
    assert status["model"] is False
    model = facemesh_query("model", context=ctx)
    assert model["model"]["present"] is False
    assert model["model"]["min_bytes"] == 3_000_000
    takes = facemesh_query("takes", context=ctx)
    assert takes["total"] == 0
    assert "no face takes" in takes["reply"]
    latest = facemesh_query("latest", context=ctx)
    assert latest["error_kind"] == "not_found"
    missing = facemesh_query("take", context=ctx, name="ghost")
    assert missing["error_kind"] == "not_found"
    assert "ghost" not in missing["error"]
    assert not (tmp_path / "media").exists()


def test_validation_before_file_touched(tmp_path):
    ctx = _ctx(tmp_path)
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"not a real video")
    bad = [
        dict(action=42), dict(action="frobnicate-secret"),
        dict(action="takes", limit=True),
        dict(action="takes", limit=1.5),
        dict(action="takes", limit=0),
        dict(action="takes", offset=-1),
        dict(action="takes", offset="1"),
        dict(action="status", query=42),
        dict(action="status", path=str(video)),
        dict(action="status", name="x"),
        dict(action="status", device=0),
        dict(action="capture"),
        dict(action="capture", path=42),
        dict(action="capture", path=str(tmp_path / "photo.png")),
        dict(action="landmarks", path=str(tmp_path / "x.txt")),
        dict(action="capture", path=str(video), max_frames=0),
        dict(action="capture", path=str(video), max_frames=True),
        dict(action="capture", path=str(video), max_frames="3"),
        dict(action="camera", device=-1),
        dict(action="camera", device="0"),
        dict(action="camera", width=0),
        dict(action="camera", height=1.5),
        dict(action="camera", path=str(video)),
        dict(action="drop", max_frames=3),
        dict(action="take", name=42),
        dict(action="home", home=42),
        dict(action="home", home=""),
    ]
    for kwargs in bad:
        out = facemesh_query(context=ctx, **kwargs)
        assert out["ok"] is False, kwargs
        assert out["error_kind"] == "bad_input", kwargs
        assert "frobnicate-secret" not in out["error"]
        assert str(video) not in out["error"]
    assert not (tmp_path / "media").exists()
    assert list_takes() == []


def test_capture_landmarks_camera_drop_flow(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path)
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    photo = tmp_path / "face.jpg"
    photo.write_bytes(b"photo")
    calls = []

    def fake_video(path, *, name, max_frames, home):
        calls.append(("video", path, name, max_frames, home))
        return _result(name, frames=3)

    def fake_image(path, *, name, home):
        calls.append(("image", path, name, home))
        return _result(name, frames=1)

    def fake_camera(*, name, device, width, height, home):
        calls.append(("camera", name, device, width, height))
        return _result(name, frames=1)

    monkeypatch.setattr(fm_tool, "capture_video", fake_video)
    monkeypatch.setattr(fm_tool, "capture_image", fake_image)
    monkeypatch.setattr(fm_tool, "capture_camera", fake_camera)

    done = facemesh_query("capture", context=ctx, path=str(video),
                          name="smile", max_frames=9)
    assert done["ok"] and done["take"]["name"] == "smile"
    assert done["frames_skipped"] == 1
    assert calls[0][1:] == (str(video), "smile", 9, str(tmp_path))
    takes = facemesh_query("takes", context=ctx, limit=1)
    assert takes["total"] == 1
    assert takes["takes"][0]["frames"] == 3
    one = facemesh_query("take", context=ctx, name="smile")
    assert one["take"]["morphs"] == ["jawOpen", "tongueOut"]
    frames = facemesh_query("frames", context=ctx, name="smile",
                            limit=2)
    frames2 = facemesh_query("frames", context=ctx, name="smile",
                             limit=2, offset=2)
    times = [f["time_s"] for f in frames["frames"]
             + frames2["frames"]]
    assert len(times) == len(set(times)) == 3
    assert frames["has_more"] and not frames2["has_more"]
    latest = facemesh_query("latest", context=ctx)
    assert latest["latest"]["name"] == "smile"

    marks = facemesh_query("landmarks", context=ctx,
                           path=str(video), limit=2)
    assert marks["ok"] and marks["landmark_count"] == 468
    assert marks["count"] == 2 and marks["total"] == 3
    # Landmarks on a video defaults to the first frame only,
    # and registers nothing.
    assert calls[-1][3] == 1
    assert facemesh_query("takes", context=ctx)["total"] == 1
    still = facemesh_query("landmarks", context=ctx,
                           path=str(photo))
    assert still["ok"] and still["total"] == 1
    assert calls[-1][0] == "image"

    cam = facemesh_query("camera", context=ctx, device=0)
    assert cam["ok"] and cam["take"]["name"] == "default"
    assert calls[-1] == ("camera", "default", 0, 1280, 720)

    dropped = facemesh_query("drop", context=ctx, name="smile")
    assert dropped["ok"] and dropped["frames"] == 3
    again = facemesh_query("drop", context=ctx, name="smile")
    assert again["error_kind"] == "not_found"


def test_error_kinds_and_damaged_registry(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path)
    missing = facemesh_query(
        "capture", context=ctx,
        path=str(tmp_path / "secret-name.mp4"))
    assert missing["error_kind"] == "not_found"
    assert "secret-name" not in missing["error"]
    folder = tmp_path / "folder.mp4"
    folder.mkdir()
    refused = facemesh_query("capture", context=ctx,
                             path=str(folder))
    assert refused["error_kind"] == "refused"

    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")

    def no_face(path, *, name, max_frames, home):
        raise FaceMeshError(
            f"no face found in any frame of {path}",
            kind="no_face")

    monkeypatch.setattr(fm_tool, "capture_video", no_face)
    out = facemesh_query("capture", context=ctx, path=str(video))
    assert out["error_kind"] == "refused"
    assert str(video) not in out["error"]

    def unavailable(path, *, name, max_frames, home):
        raise FaceMeshError("mediapipe is not installed",
                            kind="missing_mediapipe")

    monkeypatch.setattr(fm_tool, "capture_video", unavailable)
    out = facemesh_query("capture", context=ctx, path=str(video))
    assert out["error_kind"] == "unavailable"

    monkeypatch.setattr(
        fm_tool, "capture_video",
        lambda *a, **k: SimpleNamespace(take=None))
    out = facemesh_query("capture", context=ctx, path=str(video))
    assert out["error_kind"] == "upstream"

    register_take("healthy", _take("healthy", frames=2))
    _TAKES["broken"] = object()  # corrupt store entry
    takes = facemesh_query("takes", context=ctx)
    assert takes["total"] == 2
    damaged = [r for r in takes["takes"] if r["damaged"]]
    assert [r["name"] for r in damaged] == ["broken"]
    status = facemesh_query("status", context=ctx)
    assert status["damaged"] == 1
    latest = facemesh_query("latest", context=ctx)
    assert latest["latest"]["name"] == "healthy"


def test_organ_garbage_types_root_fixed(tmp_path, monkeypatch):
    # Blank NM_HOME is unset, never a relative media/ folder.
    monkeypatch.setenv("NM_HOME", "  ")
    assert facemesh_home() == Path(
        os.path.expanduser("~/.nomorals")) / "media" / "facemesh"
    with pytest.raises(FaceMeshError):
        facemesh_home(42)
    with pytest.raises(FaceMeshError):
        ensure_model(download="false", home=str(tmp_path))
    # A symlinked model is refused, never followed.
    models = tmp_path / "media" / "facemesh" / "models"
    models.mkdir(parents=True)
    outside = tmp_path / "outside.task"
    outside.write_bytes(b"x" * 10)
    (models / "face_landmarker.task").symlink_to(outside)
    status = mediapipe_status(str(tmp_path))
    assert status["model_symlink"] is True
    assert status["model_ok"] is False
    with pytest.raises(FaceMeshError):
        ensure_model(download=False, home=str(tmp_path))
    assert outside.read_bytes() == b"x" * 10

    for call in (
            lambda: capture_video(42),
            lambda: capture_video(tmp_path / "x.mp4",
                                  max_frames=0),
            lambda: capture_video(tmp_path / "x.mp4",
                                  max_frames="3"),
            lambda: capture_video(tmp_path / "x.mp4",
                                  install="false"),
            lambda: capture_video(tmp_path / "x.mp4", name=42),
            lambda: capture_image(42),
            lambda: capture_camera("positional"),
            lambda: capture_camera(device=True),
            lambda: capture_camera(width=0),
            lambda: capture_camera(bogus=1),
            lambda: landmarks_to_take(42, [], fps=30),
            lambda: landmarks_to_take("x", "frames", fps=30),
            lambda: landmarks_to_take("x", [(0.0, [])],
                                      fps=float("nan")),
    ):
        with pytest.raises(FaceMeshError):
            call()
    # A corrupt image is refused by name before provisioning.
    bad_img = tmp_path / "bad.jpg"
    bad_img.write_bytes(b"not an image")
    with pytest.raises(FaceMeshError) as exc:
        capture_image(bad_img, home=str(tmp_path))
    assert exc.value.kind == "bad_image"

    with pytest.raises(Exception):
        register_take("x", object())
    with pytest.raises(Exception):
        register_take(42, _take())
    with pytest.raises(Exception):
        FaceTake(name="x", root_name="x", fps=True,
                 morph_names=[], frames=[FaceFrame(
                     0.0, {}, {})])
    with pytest.raises(Exception):
        FaceTake(name="x", root_name="x", fps=30.0,
                 morph_names=[], frames=[{"time_s": 0}])
    _TAKES["broken"] = object()
    rows = list_takes()
    assert rows[0]["damaged"] is True


def test_home_seam_explicit_context_nm_home(tmp_path, monkeypatch):
    env_home = tmp_path / "env-home"
    monkeypatch.setenv("NM_HOME", str(env_home))
    out = facemesh_query("home")
    assert out["home"] == str(env_home)
    ctx = _ctx(tmp_path / "ctx-home")
    out = facemesh_query("home", context=ctx)
    assert out["home"] == str(tmp_path / "ctx-home")
    out = facemesh_query(
        "home", context=ctx, home=str(tmp_path / "explicit"))
    assert out["home"] == str(tmp_path / "explicit")
    legacy = SimpleNamespace(
        settings=SimpleNamespace(home="~/facemesh-home-check"))
    out = facemesh_query("home", context=legacy)
    assert out["home"] == os.path.expanduser(
        "~/facemesh-home-check")
    monkeypatch.setenv("NM_HOME", "")
    out = facemesh_query("home")
    assert out["home"] == os.path.expanduser("~/.nomorals")
    assert not (tmp_path / "media").exists()


def test_endpoint_and_brain_tool_parity(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    monkeypatch.setattr(
        fm_tool, "capture_video",
        lambda path, *, name, max_frames, home: _result(name))
    svc = object.__new__(DevonEndpoints)

    def req(query=None, body=None, command="GET"):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ctype, raw = svc.h_devon_facemesh(req(
        body={"action": "capture", "path": str(video),
              "name": "web"},
        command="POST"))
    payload = json.loads(raw)
    assert status == 200 and payload["ok"]
    assert payload["take"]["name"] == "web"
    status, _ctype, raw = svc.h_devon_facemesh(req(
        {"action": "takes", "limit": "1", "offset": "0"}))
    payload = json.loads(raw)
    assert status == 200 and payload["total"] == 1
    status, _ctype, raw = svc.h_devon_facemesh(req(
        {"action": "frames", "name": "web", "limit": "2"}))
    payload = json.loads(raw)
    assert status == 200 and payload["count"] == 2
    assert payload["total"] == 3 and payload["has_more"]
    for query, body, command, code in (
            ({"action": "capture", "path": str(video)}, None,
             "GET", 400),
            ({"action": "camera"}, None, "GET", 400),
            ({"action": "drop", "name": "web"}, None, "GET", 400),
            ({"action": "takes", "path": str(video)}, None,
             "GET", 400),
            (None, {"action": "capture",
                    "path": "/nope/missing.mp4"}, "POST", 404),
            (None, {"action": "take", "name": "ghost"},
             "POST", 404),
            (None, {"action": "takes", "limit": True},
             "POST", 400),
            (None, {"action": "takes", "limit": 1.5},
             "POST", 400),
            (None, {"action": "camera", "device": "0x"},
             "POST", 400),
            (None, {"action": 42}, "POST", 400),
            (None, {"action": "status", "bogus": 1}, "POST", 400)):
        with pytest.raises(HttpError) as exc:
            svc.h_devon_facemesh(req(query, body=body,
                                     command=command))
        assert exc.value.status == code, (query, body)

    from nomorals.api.devon_endpoints import ROUTE_DOCS, ROUTES
    assert ("GET", "/v1/devon/facemesh",
            "devon_facemesh") in ROUTES
    assert ("POST", "/v1/devon/facemesh",
            "devon_facemesh") in ROUTES
    assert "GET /v1/devon/facemesh" in ROUTE_DOCS
    assert "POST /v1/devon/facemesh" in ROUTE_DOCS
    assert facemesh_is_write("capture")
    assert facemesh_is_write("drop")
    assert not facemesh_is_write("takes")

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
    done = tools["facemesh"](action="capture",
                             sources=str(video), node="brain")
    assert done["ok"] and done["name"] == "brain"
    assert done["frames"] == 3 and "reply" not in done
    status = tools["facemesh"](action="status")
    assert set(status) == {"mediapipe", "mediapipe_version",
                           "model", "model_path", "model_bytes",
                           "model_ok", "ffmpeg"}
    marks = tools["facemesh"](action="landmarks",
                              sources=[str(video)])
    assert len(marks["landmarks"]) == 468
    assert marks["frames"][0]["bones"]["head"] == (0.0, 0.0, 0.0)
    with pytest.raises(ValueError, match="unknown facemesh"):
        tools["facemesh"](action="bogus")
    with pytest.raises(ValueError, match="one recording"):
        tools["facemesh"](action="capture",
                          sources=[str(video), str(video)])
    with pytest.raises(ValueError, match="params must be"):
        tools["facemesh"](action="capture", sources=[str(video)],
                          params="max_frames=3")
    assert format_facemesh_query(
        {"ok": False, "error": "nope"}) == "facemesh: nope"
