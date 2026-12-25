"""Wave 169: filmcraft parity composition."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.tools.filmcraft import (
    format_filmcraft_query, filmcraft_query)


def _home(tmp_path):
    (tmp_path / "workspace").mkdir()
    return str(tmp_path)


def _png(tmp_path, name, color):
    from PIL import Image
    Image.new("RGB", (160, 90), color).save(
        tmp_path / "workspace" / name)


def _seed(tmp_path):
    home = _home(tmp_path)
    _png(tmp_path, "red.png", (200, 30, 30))
    _png(tmp_path, "blue.png", (30, 30, 200))
    out = filmcraft_query("create", home=home, name="demo",
                          width=160, height=90, fps=12)
    assert out["ok"], out
    for source, at in (("red.png", 0), ("blue.png", 2)):
        out = filmcraft_query("add_clip", home=home, name="demo",
                              track="V1", source=source, at=at,
                              duration=2)
        assert out["ok"], out
    out = filmcraft_query("transition", home=home, name="demo",
                          from_id="c1", to_id="c2",
                          kind="cross_dissolve", duration=0.5)
    assert out["ok"], out
    out = filmcraft_query("title", home=home, name="demo",
                          track="T1", text="Hello Devon", at=0,
                          duration=2)
    assert out["ok"], out
    out = filmcraft_query(
        "caption", home=home, name="demo", track="C1",
        words=[{"text": "hello world", "start": 0.5, "end": 1.5}])
    assert out["ok"], out
    out = filmcraft_query("marker", home=home, name="demo", time=1,
                          label="beat")
    assert out["ok"], out
    out = filmcraft_query("grade", home=home, name="demo", clip="c1",
                          gain=1.2, saturation=1.0)
    assert out["ok"] and out["clip"]["grade"]["gain"] == 1.2, out
    out = filmcraft_query("duck", home=home, name="demo",
                          duck_gain=0.2)
    assert out["ok"] and out["ducking"]["duck_gain"] == 0.2, out
    return home


def test_catalogue_paged_no_touch(tmp_path):
    home = _home(tmp_path)
    seen = []
    for offset in range(0, 41, 7):
        out = filmcraft_query("actions", home=home, limit=7,
                              offset=offset)
        assert out["ok"] and out["total"] == 41
        seen += [r["name"] for r in out["catalogue"]]
    assert len(seen) == len(set(seen)) == 41
    assert "render" in out["post_only"]
    assert "comp_preview" in out["post_only"]
    status = filmcraft_query("status", home=home)
    assert "timeline" in status["provenance"]
    assert "Filmcraft" in format_filmcraft_query(status)
    fx = filmcraft_query("effects", home=home, limit=3)
    assert fx["ok"] and fx["count"] == 3 and fx["has_more"]
    one = filmcraft_query("effects", home=home, effect="brightness")
    assert one["total"] == 1 and "params" in one["effects"][0]
    # Nothing touched: no stores created by reads of catalogues.
    assert sorted(p.name for p in tmp_path.iterdir()) == ["workspace"]
    assert list((tmp_path / "workspace").iterdir()) == []


def test_validation_before_touch(tmp_path):
    home = _home(tmp_path)
    cases = (
        {"action": "nope"},
        {"action": "actions", "limit": True},
        {"action": "actions", "offset": -1},
        {"action": "show"},
        {"action": "create", "name": "a/b"},
        {"action": "create", "name": "x", "width": 0},
        {"action": "create", "name": "x", "width": 12.5},
        {"action": "create", "name": "x", "fps": float("nan")},
        {"action": "add_clip", "name": "x", "track": "V1",
         "source": "../escape.png", "at": 0, "duration": 1},
        {"action": "add_clip", "name": "x", "track": "V1",
         "source": "a.png", "at": 0},
        {"action": "add_clip", "name": "x", "track": "V1",
         "source": "a.png", "at": -1, "duration": 1},
        {"action": "add_clip", "name": "x", "track": "V1",
         "source": "a.png", "at": 0, "duration": 1, "kind": "bogus"},
        {"action": "trim", "name": "x", "clip": "c1", "edge": "mid",
         "delta": 1},
        {"action": "transition", "name": "x", "from_id": "c1",
         "to_id": "c1", "duration": 1},
        {"action": "caption", "name": "x", "track": "C1",
         "words": [{"text": "hi", "start": 2, "end": 1}]},
        {"action": "caption", "name": "x", "track": "C1",
         "words": "not json"},
        {"action": "grade", "name": "x", "clip": "c1"},
        {"action": "grade", "name": "x", "clip": "c1", "gamma": 0},
        {"action": "render", "name": "x", "out": "../escape.mp4"},
        {"action": "export_srt", "name": "x", "out": "caps.txt"},
        {"action": "comp_add_layer", "name": "x", "kind": "image"},
        {"action": "comp_add_layer", "name": "x", "kind": "solid",
         "color": [255, 0]},
        {"action": "comp_add_layer", "name": "x", "kind": "solid",
         "color": [True, 0, 0]},
        {"action": "comp_add_layer", "name": "x", "opacity": 2},
        {"action": "comp_keyframe", "name": "x", "layer": True,
         "property": "opacity", "time": 0, "value": 1},
        {"action": "comp_keyframe", "name": "x", "layer": 0,
         "property": "bogus", "time": 0, "value": 1},
        {"action": "comp_effect", "name": "x", "layer": 0,
         "effect": "bogus_effect"},
        {"action": "comp_camera", "name": "x", "position": [0, 0]},
        {"action": "comp_camera", "name": "x", "fov_y": 200},
        {"action": "comp_preview", "name": "x", "out": "frame.jpg"},
        {"action": "probe_aep", "source": "../escape.aep"},
    )
    for kw in cases:
        out = filmcraft_query(home=home, **kw)
        assert not out["ok"], kw
        assert out["error_kind"] == "bad_input", kw
    assert sorted(p.name for p in tmp_path.iterdir()) == ["workspace"]
    assert list((tmp_path / "workspace").iterdir()) == []


def test_film_reads_paged_and_honest_missing(tmp_path):
    home = _seed(tmp_path)
    show = filmcraft_query("show", home=home, name="demo")
    assert show["ok"] and show["project"]["duration"] == 4.0
    assert "Film demo" in format_filmcraft_query(show)
    seen = []
    for offset in (0, 2):
        out = filmcraft_query("clips", home=home, name="demo",
                              limit=2, offset=offset)
        assert out["ok"] and out["total"] == 4
        seen += [r["id"] for r in out["clips"]]
    assert len(seen) == len(set(seen)) == 4
    v1 = filmcraft_query("clips", home=home, name="demo", track="V1")
    assert v1["total"] == 2
    tracks = filmcraft_query("tracks", home=home, name="demo")
    assert [t["name"] for t in tracks["tracks"]] == ["V1", "T1", "C1"]
    trans = filmcraft_query("transitions", home=home, name="demo")
    assert trans["total"] == 1
    marks = filmcraft_query("markers", home=home, name="demo")
    assert marks["markers"][0]["name"] == "beat"
    val = filmcraft_query("validate", home=home, name="demo")
    assert val["ok"] and val["valid"] and val["total"] == 0
    projects = filmcraft_query("projects", home=home)
    assert projects["total"] == 1
    missing = filmcraft_query("show", home=home, name="ghost")
    assert missing["error_kind"] == "not_found"
    notrack = filmcraft_query("clips", home=home, name="demo",
                              track="Nope")
    assert notrack["error_kind"] == "not_found"
    noclip = filmcraft_query("lift", home=home, name="demo",
                             clip="c99")
    assert noclip["error_kind"] == "not_found"
    dup = filmcraft_query("create", home=home, name="demo")
    assert not dup["ok"] and dup["error_kind"] == "refused"
    probe = filmcraft_query("probe_aep", home=home,
                            source="ghost.aep")
    assert probe["error_kind"] == "not_found"


def test_film_edit_algebra(tmp_path):
    home = _home(tmp_path)
    assert filmcraft_query("create", home=home, name="edit",
                           width=160, height=90, fps=12)["ok"]
    for source, at in (("a.png", 0), ("b.png", 2)):
        assert filmcraft_query(
            "add_clip", home=home, name="edit", track="V1",
            source=source, at=at, duration=2)["ok"]
    # Ripple insert at 2s pushes b.png to 3s.
    out = filmcraft_query("insert", home=home, name="edit",
                          track="V1", source="c.png", at=2,
                          duration=1)
    assert out["ok"] and out["project"]["duration"] == 5.0, out
    clips = filmcraft_query("clips", home=home, name="edit",
                            track="V1")["clips"]
    assert [(c["id"], c["at"]) for c in clips] == [
        ("c1", 0.0), ("c3", 2.0), ("c2", 3.0)]
    # Overlap is refused by the organ and not saved.
    bad = filmcraft_query("add_clip", home=home, name="edit",
                          track="V1", source="d.png", at=0,
                          duration=1)
    assert not bad["ok"]
    assert filmcraft_query("clips", home=home, name="edit",
                           track="V1")["total"] == 3
    out = filmcraft_query("split", home=home, name="edit",
                          clip="c1", at=1)
    assert out["ok"] and out["second"]["at"] == 1.0, out
    out = filmcraft_query("trim", home=home, name="edit", clip="c2",
                          edge="out", delta=-0.5)
    assert out["ok"] and out["clip"]["duration"] == 1.5, out
    out = filmcraft_query("lift", home=home, name="edit",
                          clip="c4")
    assert out["ok"], out
    out = filmcraft_query("extract", home=home, name="edit",
                          clip="c3")
    assert out["ok"], out
    clips = filmcraft_query("clips", home=home, name="edit",
                            track="V1")["clips"]
    assert [(c["id"], c["at"], c["duration"]) for c in clips] == [
        ("c1", 0.0, 1.0), ("c2", 2.0, 1.5)]
    out = filmcraft_query("ripple_delete", home=home, name="edit",
                          clip="c1")
    assert out["ok"], out
    clips = filmcraft_query("clips", home=home, name="edit",
                            track="V1")["clips"]
    assert [(c["id"], c["at"]) for c in clips] == [("c2", 1.0)]
    out = filmcraft_query("delete", home=home, name="edit")
    assert out["ok"] and out["deleted"] == "edit"
    gone = filmcraft_query("show", home=home, name="edit")
    assert gone["error_kind"] == "not_found"


def test_render_and_srt_real(tmp_path):
    home = _seed(tmp_path)
    out = filmcraft_query("export_srt", home=home, name="demo",
                          out="caps.srt")
    assert out["ok"] and "hello world" in out["srt"], out
    assert "00:00:00,500" in out["srt"]
    assert (tmp_path / "workspace" / "caps.srt").is_file()
    out = filmcraft_query("render", home=home, name="demo",
                          out="film.mp4")
    assert out["ok"], out
    rendered = tmp_path / "workspace" / "film.mp4"
    assert rendered.is_file() and rendered.stat().st_size > 0
    assert "Rendered" in format_filmcraft_query(out)
    # A clip whose media is missing fails honestly, not faked.
    assert filmcraft_query("create", home=home, name="broken",
                           width=160, height=90, fps=12)["ok"]
    assert filmcraft_query(
        "add_clip", home=home, name="broken", track="V1",
        source="ghost.png", at=0, duration=1)["ok"]
    bad = filmcraft_query("render", home=home, name="broken",
                          out="broken.mp4")
    assert not bad["ok"]
    assert bad["error_kind"] in ("not_found", "upstream"), bad


def test_comp_lifecycle_preview_render(tmp_path):
    home = _home(tmp_path)
    out = filmcraft_query("comp_create", home=home, name="comp1",
                          width=64, height=36, fps=6, duration=0.5)
    assert out["ok"], out
    dup = filmcraft_query("comp_create", home=home, name="comp1")
    assert dup["error_kind"] == "refused"
    out = filmcraft_query("comp_add_layer", home=home, name="comp1",
                          kind="solid", color=[30, 120, 200])
    assert out["ok"] and out["index"] == 0, out
    out = filmcraft_query("comp_add_layer", home=home, name="comp1",
                          kind="text", text="Devon",
                          color=[255, 255, 255], opacity=0.9)
    assert out["ok"] and out["layers"] == 2, out
    out = filmcraft_query("comp_keyframe", home=home, name="comp1",
                          layer=0, property="opacity", time=0,
                          value=0.5)
    assert out["ok"], out
    out = filmcraft_query("comp_expression", home=home, name="comp1",
                          layer=1, property="opacity",
                          expr="0.5 + 0.5 * sin(time)")
    assert out["ok"], out
    out = filmcraft_query("comp_effect", home=home, name="comp1",
                          layer=0, effect="brightness", params={})
    assert out["ok"], out
    bad = filmcraft_query("comp_effect", home=home, name="comp1",
                          layer=9, effect="brightness")
    assert bad["error_kind"] == "not_found", bad
    out = filmcraft_query("comp_camera", home=home, name="comp1",
                          position=[0, 0, 500], rotation=[0, 0, 0],
                          fov_y=40)
    assert out["ok"] and out["camera"]["fov_y"] == 40.0, out
    layers = filmcraft_query("layers", home=home, name="comp1",
                             limit=1)
    assert layers["total"] == 2 and layers["has_more"]
    assert layers["layers"][0]["effects"][0]["name"] == "brightness"
    comps = filmcraft_query("compositions", home=home)
    assert comps["total"] == 1
    show = filmcraft_query("comp_show", home=home, name="comp1")
    assert "Composition comp1" in format_filmcraft_query(show)
    out = filmcraft_query("comp_preview", home=home, name="comp1",
                          out="frame.png", time=0.25)
    assert out["ok"] and out["size"] > 0, out
    assert (tmp_path / "workspace" / "frame.png").is_file()
    late = filmcraft_query("comp_preview", home=home, name="comp1",
                           out="late.png", time=9)
    assert not late["ok"] and late["error_kind"] == "bad_input"
    out = filmcraft_query("comp_render", home=home, name="comp1",
                          out="comp.mp4")
    assert out["ok"], out
    assert (tmp_path / "workspace" / "comp.mp4").stat().st_size > 0
    out = filmcraft_query("comp_delete", home=home, name="comp1")
    assert out["ok"]
    gone = filmcraft_query("comp_show", home=home, name="comp1")
    assert gone["error_kind"] == "not_found"


def test_endpoint_get_reads_post_writes(tmp_path, monkeypatch):
    home = _seed(tmp_path)
    monkeypatch.setenv("NM_HOME", home)
    ep = DevonEndpoints.__new__(DevonEndpoints)

    def req(method, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=method),
            query=query or {}, json=lambda: body or {})

    status, _, payload = ep.h_devon_filmcraft(
        req("GET", {"action": "clips", "name": "demo",
                    "limit": "2"}))
    assert status == 200
    data = json.loads(payload)
    assert data["total"] == 4 and data["count"] == 2
    with pytest.raises(HttpError) as exc:
        ep.h_devon_filmcraft(req("GET", {"action": "create",
                                         "name": "x"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        ep.h_devon_filmcraft(
            req("GET", {"action": "clips", "name": "demo",
                        "limit": "true"}))
    assert exc.value.status == 400
    status, _, payload = ep.h_devon_filmcraft(
        req("POST", body={"action": "marker", "name": "demo",
                          "time": 2.5, "label": "drop"}))
    assert status == 200 and json.loads(payload)["ok"]
    marks = filmcraft_query("markers", home=home, name="demo")
    assert marks["total"] == 2
    with pytest.raises(HttpError) as exc:
        ep.h_devon_filmcraft(
            req("GET", {"action": "show", "name": "missing"}))
    assert exc.value.status == 404
    with pytest.raises(HttpError) as exc:
        ep.h_devon_filmcraft(
            req("POST", body={"action": "create", "name": "demo"}))
    assert exc.value.status == 403
