"""Wave 175: studio parity composition."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.tools.studio import (
    _run_studio, format_studio_query, studio_query)


def _ctx(tmp_path):
    return SimpleNamespace(workspace=str(tmp_path / "ws"))


def _clip(tmp_path, name="clip.mp4"):
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg not available")
    p = tmp_path / name
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error",
         "-f", "lavfi", "-i", "testsrc=duration=2:size=320x240:rate=15",
         "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
         "-shortest", str(p), "-y"],
        capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr[:300]
    return p


def test_catalogue_paged_nothing_created(tmp_path):
    ctx = _ctx(tmp_path)
    seen = []
    for offset in range(0, 29, 5):
        out = studio_query("actions", context=ctx, limit=5,
                           offset=offset)
        assert out["ok"] and out["total"] == 29
        seen += [r["name"] for r in out["catalogue"]]
    assert len(seen) == len(set(seen)) == 29
    assert "look" in out["post_only"]
    assert "detect_scenes" not in out["post_only"]
    assert not (tmp_path / "ws").exists()  # catalogue creates nothing
    status = studio_query("status", context=ctx)
    assert status["ok"] and status["counts"]["looks"] == 5
    assert status["counts"]["templates"] == 5
    assert not (tmp_path / "ws").exists()
    assert "studio status:" in format_studio_query(status)
    looks = studio_query("looks", context=ctx, limit=2, offset=4)
    assert looks["total"] == 5 and looks["count"] == 1
    effects = studio_query("effects", context=ctx, limit=5, offset=25)
    assert effects["total"] == 29 and effects["count"] == 4
    one = studio_query("effects", context=ctx, effect="blur")
    assert one["ok"] and one["effect"] == "blur"
    formats = studio_query("formats", context=ctx, limit=5, offset=15)
    assert formats["total"] == 19 and formats["count"] == 4
    resolved = studio_query("formats", context=ctx,
                            format="tiktok_short")
    assert resolved["ok"] and "format" in resolved
    templates = studio_query("templates", context=ctx, limit=2)
    assert templates["total"] == 5 and templates["has_more"]
    easings = studio_query("easings", context=ctx)
    assert easings["total"] == 5
    assert not studio_query("nope", context=ctx)["ok"]
    assert not studio_query("actions", context=ctx, limit=True)["ok"]
    assert not studio_query("actions", context=ctx, offset=-1)["ok"]
    assert not (tmp_path / "ws").exists()


def test_media_reads_and_writes(tmp_path):
    ctx = _ctx(tmp_path)
    clip = _clip(tmp_path)
    scenes = studio_query("detect_scenes", context=ctx, path=str(clip),
                          limit=1)
    assert scenes["ok"] and scenes["total"] >= 1
    assert scenes["count"] == 1
    scopes = studio_query("scopes", context=ctx, path=str(clip), at=0.5)
    assert scopes["ok"]
    look = studio_query("look", context=ctx, path=str(clip),
                        look="noir")
    assert look["ok"] and Path(look["path"]).is_file()
    assert "rendered:" in format_studio_query(look)
    reframe = studio_query("reframe", context=ctx, path=str(clip),
                           aspect="9:16")
    assert reframe["ok"] and Path(reframe["path"]).is_file()
    curves = studio_query("grade_curves", context=ctx, path=str(clip),
                          master="0/0 0.5/0.6 1/1")
    assert curves["ok"] and Path(curves["path"]).is_file()
    batch = studio_query("batch", context=ctx, paths=[str(clip)],
                         op="auto_reframe", aspect="1:1", limit=1)
    assert batch["ok"] and batch["total"] == 1
    missing = studio_query("look", context=ctx,
                           path=str(tmp_path / "ghost.mp4"), look="noir")
    assert not missing["ok"] and missing["error_kind"] == "not_found"


def test_keyframe_fade_zoom_timeline(tmp_path):
    ctx = _ctx(tmp_path)
    kf = studio_query("keyframe", context=ctx, clip_id="c1",
                      effect="zoom", param="scale",
                      keys=["0:1.0", "2:1.5"], easing="smooth")
    assert kf["ok"] and kf["track"]["keys"][1]["value"] == 1.5
    fade = studio_query("fade", context=ctx, clip_id="c1",
                        direction="out", start=2.0, duration=1.0)
    assert fade["ok"] and "track" in fade
    zoom = studio_query("zoom_ramp", context=ctx, clip_id="c1",
                        start=0.0, end=2.0, z0=1.0, z1=1.5)
    assert zoom["ok"] and "track" in zoom
    tl = studio_query("timeline_new", context=ctx, name="demo")
    assert tl["ok"] and tl["timeline"]["name"] == "demo"
    assert not (tmp_path / "ws").exists()  # pure builders write nothing


def test_validation_before_touch(tmp_path):
    ctx = _ctx(tmp_path)
    ghost = str(tmp_path / "ghost.mp4")
    for kwargs in (
            {"action": "look", "path": ghost, "look": "neon"},
            {"action": "apply_effect", "path": ghost, "effect": "nope"},
            {"action": "edit_template", "template": "nope",
             "paths": [ghost]},
            {"action": "reframe", "path": ghost, "aspect": "0:0"},
            {"action": "reframe", "path": ghost, "aspect": "wide"},
            {"action": "fade", "clip_id": "c", "direction": "sideways"},
            {"action": "fade", "clip_id": "c", "duration": 0},
            {"action": "zoom_ramp", "clip_id": "c", "start": 2, "end": 1},
            {"action": "keyframe", "clip_id": "c", "effect": "zoom",
             "param": "scale", "keys": ["0:nan"]},
            {"action": "keyframe", "clip_id": "c", "effect": "zoom",
             "param": "scale", "keys": ["0:1"], "easing": "bouncy"},
            {"action": "grade_lut", "path": ghost, "lut": "/x.cube",
             "strength": 1.5},
            {"action": "grade_lut", "path": ghost, "lut": "/x.cube",
             "strength": float("inf")},
            {"action": "detect_scenes", "path": ghost, "threshold": 2},
            {"action": "cut_silences", "path": ghost, "noise_db": 5},
            {"action": "cut_silences", "path": ghost, "padding": -1},
            {"action": "grade_curves", "path": ghost,
             "master": "0/0 a/b"},
            {"action": "grade_curves", "path": ghost},
            {"action": "grade_wheels", "path": ghost, "gamma_r": 0},
            {"action": "batch", "paths": [], "op": "cut_silences"},
            {"action": "batch", "paths": [ghost], "op": "explode"},
            {"action": "scopes", "path": ghost, "at": -1},
            {"action": "remove_background", "path": ghost,
             "segmentation": "magic"},
            {"action": "render_timeline", "timeline": {"x": 1},
             "out_name": "../escape.mp4"},
            {"action": "look", "look": "noir"},
            {"action": "formats", "format": "nope"},
            {"action": "effects", "effect": "nope"},
            {"action": "status", "bogus_field": 1}):
        out = studio_query(context=ctx, **kwargs)
        assert not out["ok"] and out["error_kind"] == "bad_input", kwargs
    assert not (tmp_path / "ws").exists()


def test_organ_sibling_root_fixes(tmp_path):
    ctx = _ctx(tmp_path)
    # Garbage direction used to silently become fade_out.
    out = _run_studio(ctx, "fade", clip_id="c", direction="sideways",
                      start=0.0, duration=1.0)
    assert not out["ok"]
    # 0:0 aspect used to divide by zero downstream.
    out = _run_studio(ctx, "reframe", path="/no.mp4", aspect="0:0")
    assert not out["ok"] and "aspect" in out["reason"]
    out = _run_studio(ctx, "reframe", path="/no.mp4", aspect="-9:16")
    assert not out["ok"]
    # Strength outside 0..1 / NaN used to reach the blend filter.
    for strength in (2.0, -0.5, float("nan")):
        out = _run_studio(ctx, "grade_lut", path="/no.mp4",
                          lut="/no.cube", strength=strength)
        assert not out["ok"], strength
    # Empty batch used to report ok with done=0.
    out = _run_studio(ctx, "batch", paths=[], op="cut_silences")
    assert not out["ok"]
    # Unknown template used to raise; now a named refusal.
    out = _run_studio(ctx, "edit_template", template="nope",
                      paths=["/no.mp4"], still_duration=1.0)
    assert not out["ok"] and "unknown edit template" in out["reason"]
    # out_name traversal used to escape the renders dir.
    out = _run_studio(ctx, "apply_effect", path="/no.mp4",
                      effect="blur", out_name="../escape.mp4")
    assert not out["ok"]
    assert not (tmp_path / "ws").exists()


def test_confinement(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    ctx = SimpleNamespace(workspace=str(ws))
    clip = _clip(ws)
    out = studio_query("detect_scenes", context=ctx, path="clip.mp4",
                       confine_root=str(ws))
    assert out["ok"]
    outside = studio_query("detect_scenes", context=ctx,
                           path="/etc/hostname", confine_root=str(ws))
    assert not outside["ok"] and outside["error_kind"] == "refused"
    escape = studio_query("batch", context=ctx, paths=["../clip.mp4"],
                          op="detect_scenes", confine_root=str(ws))
    assert not escape["ok"] and escape["error_kind"] == "refused"
    assert clip.is_file()


def test_endpoint_get_reads_post_only(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    ep = DevonEndpoints.__new__(DevonEndpoints)

    def req(method, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=method),
            query=query or {}, json=lambda: body or {})

    status, _, payload = ep.h_devon_studio(
        req("GET", {"action": "actions", "limit": "5", "offset": "5"}))
    assert status == 200
    data = json.loads(payload)
    assert data["count"] == 5 and data["total"] == 29
    status, _, payload = ep.h_devon_studio(
        req("GET", {"action": "status"}))
    assert status == 200 and json.loads(payload)["counts"]["looks"] == 5
    for action in ("look", "reframe", "batch", "apply_effect",
                   "render_timeline"):
        with pytest.raises(HttpError) as exc:
            ep.h_devon_studio(req("GET", {"action": action}))
        assert exc.value.status == 400
    ws = tmp_path / "home" / "workspace"
    ws.mkdir(parents=True)
    _clip(ws)
    status, _, payload = ep.h_devon_studio(
        req("GET", {"action": "detect_scenes", "path": "clip.mp4"}))
    assert status == 200 and json.loads(payload)["total"] >= 1
    status, _, payload = ep.h_devon_studio(
        req("POST", body={"action": "look", "path": "clip.mp4",
                          "look": "noir"}))
    assert status == 200
    assert Path(json.loads(payload)["path"]).is_file()
    with pytest.raises(HttpError) as exc:
        ep.h_devon_studio(req("GET", {"action": "detect_scenes",
                                      "path": "/etc/hostname"}))
    assert exc.value.status == 403
    with pytest.raises(HttpError) as exc:
        ep.h_devon_studio(req("GET", {"action": "detect_scenes",
                                      "path": "ghost.mp4"}))
    assert exc.value.status == 404
    with pytest.raises(HttpError) as exc:
        ep.h_devon_studio(
            req("POST", body={"action": "look", "path": "clip.mp4",
                              "look": "neon"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        ep.h_devon_studio(
            req("POST", body={"action": "actions", "limit": True}))
    assert exc.value.status == 400
