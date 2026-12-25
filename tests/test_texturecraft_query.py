"""Wave 172: texturecraft parity composition."""
from __future__ import annotations

import json
import math
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.tools import texturecraft as tc
from nomorals.tools.texturecraft import (
    format_texturecraft_query, texturecraft_query)


def _home(tmp_path):
    (tmp_path / "workspace").mkdir()
    return str(tmp_path)


def _seed(tmp_path):
    home = _home(tmp_path)
    out = texturecraft_query("create", home=home,
                             output="skin.tcraft", title="Skin",
                             width=64, height=64)
    assert out["ok"], out
    out = texturecraft_query(
        "add", home=home, source="skin.tcraft",
        output="skin.tcraft", kind="paint", name="Base")
    assert out["ok"] and out["layer_id"] == 1, out
    return home


def test_catalogue_paged_no_file_touched(tmp_path):
    home = _home(tmp_path)
    seen = []
    for offset in range(0, 26, 5):
        out = texturecraft_query("actions", home=home, limit=5,
                                 offset=offset)
        assert out["ok"] and out["total"] == 26
        seen += [r["name"] for r in out["catalogue"]]
    assert len(seen) == len(set(seen)) == 26
    assert "render" in out["post_only"]
    assert "undo" in out["post_only"]
    assert "compose" not in out["post_only"]
    pat = texturecraft_query("patterns", home=home, limit=10,
                             offset=20)
    assert pat["total"] == 23 and pat["count"] == 3
    assert not pat["has_more"]
    modes = texturecraft_query("blend_modes", home=home, limit=10)
    assert modes["total"] == 32 and modes["has_more"]
    assert "multiply" in format_texturecraft_query(
        texturecraft_query("blend_modes", home=home, limit=32))
    chans = texturecraft_query("channels", home=home, limit=30)
    assert chans["total"] == 21
    assert "base_color (color" in format_texturecraft_query(chans)
    filts = texturecraft_query("filters", home=home)
    assert filts["total"] == 7
    assert "invert" in format_texturecraft_query(filts)
    status = texturecraft_query("status", home=home)
    assert "texture organ" in status["provenance"]
    assert "23 patterns" in format_texturecraft_query(status)
    assert list((tmp_path / "workspace").iterdir()) == []


def test_validation_before_touch(tmp_path, monkeypatch):
    home = _home(tmp_path)
    calls = []
    monkeypatch.setattr(
        tc, "_texturecraft_run",
        lambda **kw: calls.append(kw) or {"ok": True})
    cases = (
        {"action": "nope"},
        {"action": "actions", "limit": True},
        {"action": "actions", "offset": -1},
        {"action": "actions", "limit": 0},
        {"action": "inspect"},
        {"action": "inspect", "source": "a.png"},
        {"action": "inspect", "source": "../escape.tcraft"},
        {"action": "create"},
        {"action": "create", "output": "a.png"},
        {"action": "create", "output": "../escape.tcraft"},
        {"action": "create", "output": "a.tcraft", "width": True},
        {"action": "create", "output": "a.tcraft", "width": 0},
        {"action": "create", "output": "a.tcraft", "height": -4},
        {"action": "add", "source": "a.tcraft",
         "output": "b.tcraft", "kind": "nope"},
        {"action": "add", "source": "a.tcraft",
         "output": "b.tcraft", "kind": "fill"},
        {"action": "add", "source": "a.tcraft",
         "output": "b.tcraft", "kind": "fill",
         "fill": "procedural", "pattern": "nope"},
        {"action": "add", "source": "a.tcraft",
         "output": "b.tcraft", "kind": "fill",
         "fill": "procedural", "pattern": "bricks",
         "seed": 1.5},
        {"action": "paint", "source": "a.tcraft",
         "output": "b.tcraft"},
        {"action": "paint", "source": "a.tcraft",
         "output": "b.tcraft", "layer": True},
        {"action": "paint", "source": "a.tcraft",
         "output": "b.tcraft", "layer": 1, "size": math.inf},
        {"action": "paint", "source": "a.tcraft",
         "output": "b.tcraft", "layer": 1, "size": 0},
        {"action": "paint", "source": "a.tcraft",
         "output": "b.tcraft", "layer": 1,
         "color": "99999,0,0"},
        {"action": "paint", "source": "a.tcraft",
         "output": "b.tcraft", "layer": 1, "color": "red"},
        {"action": "paint", "source": "a.tcraft",
         "output": "b.tcraft", "layer": 1,
         "points": "inf,2;3,4"},
        {"action": "fill", "source": "a.tcraft",
         "output": "b.tcraft", "layer": 1,
         "channel": "nope"},
        {"action": "pattern", "source": "a.tcraft",
         "output": "b.tcraft", "layer": 1},
        {"action": "pattern", "source": "a.tcraft",
         "output": "b.tcraft", "layer": 1, "pattern": "bricks",
         "scale": math.nan},
        {"action": "blend", "source": "a.tcraft",
         "output": "b.tcraft", "layer": 1, "mode": "nope"},
        {"action": "blend", "source": "a.tcraft",
         "output": "b.tcraft", "layer": 1, "mode": "multiply",
         "opacity": 1.5},
        {"action": "filter", "source": "a.tcraft",
         "output": "b.tcraft", "layer": 1, "kind": "nope"},
        {"action": "filter", "source": "a.tcraft",
         "output": "b.tcraft", "layer": 1, "kind": "blur",
         "value": math.inf},
        {"action": "render", "source": "a.tcraft",
         "output": "a.tcraft"},
        {"action": "render", "source": "a.tcraft",
         "output": "a.png", "level": -1},
        {"action": "normal", "source": "a.tcraft",
         "output": "b.tcraft", "strength": math.nan},
        {"action": "dilate", "source": "a.tcraft",
         "output": "b.tcraft", "max_dist": 0},
        {"action": "resize", "source": "a.tcraft",
         "output": "b.tcraft", "width": 0},
        {"action": "undo", "source": "a.tcraft"},
    )
    for kw in cases:
        out = texturecraft_query(home=home, **kw)
        assert not out["ok"], kw
        assert out["error_kind"] == "bad_input", kw
    assert calls == []
    assert list((tmp_path / "workspace").iterdir()) == []


def test_create_add_pattern_fill_inspect_layers(tmp_path):
    home = _home(tmp_path)
    out = texturecraft_query("create", home=home,
                             output="skin.tcraft", title="Skin",
                             width=64, height=64)
    assert out["ok"] and out["width"] == 64, out
    before = (tmp_path / "workspace" / "skin.tcraft").read_bytes()
    # Named output: source untouched, edit lands in the output.
    out = texturecraft_query(
        "add", home=home, source="skin.tcraft",
        output="painted.tcraft", kind="paint", name="Base")
    assert out["ok"] and out["layer_id"] == 1, out
    assert (tmp_path / "workspace"
            / "skin.tcraft").read_bytes() == before
    insp = texturecraft_query("inspect", home=home,
                              source="skin.tcraft")
    assert insp["layer_count"] == 0
    out = texturecraft_query(
        "add", home=home, source="painted.tcraft",
        output="painted.tcraft", kind="fill", name="Brick",
        fill="procedural", pattern="bricks", seed=3)
    assert out["ok"] and out["layer_id"] == 2, out
    out = texturecraft_query(
        "add", home=home, source="painted.tcraft",
        output="painted.tcraft", kind="group", name="Stack")
    assert out["ok"] and out["layer_id"] == 3, out
    out = texturecraft_query(
        "pattern", home=home, source="painted.tcraft",
        output="painted.tcraft", layer=1, pattern="wood",
        seed=2)
    assert out["ok"], out
    out = texturecraft_query(
        "fill", home=home, source="painted.tcraft",
        output="painted.tcraft", layer=1,
        color="65535,0,0,65535")
    assert out["ok"], out
    insp = texturecraft_query("inspect", home=home,
                              source="painted.tcraft")
    assert insp["ok"] and insp["title"] == "Skin"
    assert insp["set_count"] == 1 and insp["layer_count"] == 3
    assert "Skin" in format_texturecraft_query(insp)
    sets = texturecraft_query("sets", home=home,
                              source="painted.tcraft")
    assert sets["total"] == 1
    assert sets["sets"][0]["name"] == "Body"
    assert "Body: 64x64" in format_texturecraft_query(sets)
    seen = []
    for offset in range(0, 3, 2):
        page = texturecraft_query(
            "layers", home=home, source="painted.tcraft",
            limit=2, offset=offset)
        seen += [r["id"] for r in page["layers"]]
    assert seen == [1, 2, 3]
    only = texturecraft_query("layers", home=home,
                              source="painted.tcraft",
                              set_name="Body")
    assert only["total"] == 3
    assert "Base (paint)" in format_texturecraft_query(only)
    missing = texturecraft_query("inspect", home=home,
                                 source="ghost.tcraft")
    assert not missing["ok"]
    assert missing["error_kind"] == "not_found"
    bad_set = texturecraft_query("layers", home=home,
                                 source="painted.tcraft",
                                 set_name="Nope")
    assert not bad_set["ok"]
    assert bad_set["error_kind"] == "not_found"
    escape = texturecraft_query("inspect", home=home,
                                source="../escape.tcraft")
    assert not escape["ok"]
    assert escape["error_kind"] == "bad_input"


def test_render_png_compose_mipmap(tmp_path):
    home = _seed(tmp_path)
    out = texturecraft_query(
        "paint", home=home, source="skin.tcraft",
        output="skin.tcraft", layer=1,
        points="8,8;40,40", size=8,
        color="65535,32768,0,65535")
    assert out["ok"], out
    comp = texturecraft_query("compose", home=home,
                              source="skin.tcraft")
    assert comp["ok"] and comp["allocated_tiles"] >= 1, comp
    assert comp["width"] == 64 and comp["height"] == 64
    mip = texturecraft_query("mipmap", home=home,
                             source="skin.tcraft")
    assert mip["ok"] and mip["levels"] == 7, mip
    assert mip["sizes"][0] == [64, 64]
    assert mip["sizes"][-1] == [1, 1]
    out = texturecraft_query("render", home=home,
                             source="skin.tcraft",
                             output="preview.png", level=1)
    assert out["ok"] and out["width"] == 32, out
    png = (tmp_path / "workspace" / "preview.png").read_bytes()
    assert png.startswith(b"\x89PNG")
    assert "rendered base_color" in format_texturecraft_query(out)


def test_blend_filter_normal_dilate_resize_undo(tmp_path):
    home = _seed(tmp_path)
    out = texturecraft_query(
        "pattern", home=home, source="skin.tcraft",
        output="skin.tcraft", layer=1, channel="height",
        pattern="clouds", seed=5)
    assert out["ok"], out
    before = (tmp_path / "workspace" / "skin.tcraft").read_bytes()
    out = texturecraft_query(
        "blend", home=home, source="skin.tcraft",
        output="blended.tcraft", layer=1, mode="Multiply",
        opacity=0.5)
    assert out["ok"], out
    assert (tmp_path / "workspace"
            / "skin.tcraft").read_bytes() == before
    layers = texturecraft_query("layers", home=home,
                                source="blended.tcraft")
    blend = layers["layers"][0]["channels"]["base_color"]
    assert blend == {"mode": "multiply", "opacity": 0.5}
    out = texturecraft_query(
        "filter", home=home, source="blended.tcraft",
        output="blended.tcraft", layer=1, kind="invert")
    assert out["ok"], out
    out = texturecraft_query(
        "normal", home=home, source="blended.tcraft",
        output="blended.tcraft", strength=2.0)
    assert out["ok"] and out["channel"] == "normal", out
    out = texturecraft_query(
        "dilate", home=home, source="blended.tcraft",
        output="blended.tcraft", max_dist=4)
    assert out["ok"] and "padded_texels" in out, out
    out = texturecraft_query(
        "resize", home=home, source="blended.tcraft",
        output="small.tcraft", width=32, height=32)
    assert out["ok"] and out["width"] == 32, out
    insp = texturecraft_query("inspect", home=home,
                              source="small.tcraft")
    assert insp["width"] == 32 and insp["layer_count"] >= 3
    # Organ refusals named, not faked.
    bad = texturecraft_query(
        "paint", home=home, source="skin.tcraft",
        output="skin.tcraft", layer=99)
    assert not bad["ok"] and bad["error_kind"] == "not_found"
    bad = texturecraft_query(
        "add", home=home, source="skin.tcraft",
        output="skin.tcraft", set_name="Nope", kind="paint")
    assert not bad["ok"] and bad["error_kind"] == "not_found"
    # Undo honestly has no in-session stack on a fresh open:
    # nothing written, source untouched.
    before = (tmp_path / "workspace" / "skin.tcraft").read_bytes()
    out = texturecraft_query(
        "undo", home=home, source="skin.tcraft",
        output="undone.tcraft")
    assert not out["ok"] and out["undone"] is False
    assert out["error_kind"] == "not_found"
    assert not (tmp_path / "workspace" / "undone.tcraft").exists()
    assert (tmp_path / "workspace"
            / "skin.tcraft").read_bytes() == before


def test_parity_attribution_paged(tmp_path):
    home = _home(tmp_path)
    par = texturecraft_query("parity", home=home, limit=2)
    assert par["ok"] and par["count"] == 2 and par["has_more"]
    assert par["failed"] == 0 and par["passed"] == 11
    assert par["total"] == 11
    assert "parity" in format_texturecraft_query(par)
    att = texturecraft_query("attribution", home=home, limit=2)
    assert att["ok"] and att["failed"] == 0
    assert att["total"] == att["skipped"]
    assert att["count"] == min(2, att["total"])
    assert "attribution" in format_texturecraft_query(att)


def test_endpoint_get_reads_post_writes(tmp_path, monkeypatch):
    home = _seed(tmp_path)
    monkeypatch.setenv("NM_HOME", home)
    ep = DevonEndpoints.__new__(DevonEndpoints)

    def req(method, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=method),
            query=query or {}, json=lambda: body or {})

    status, _, payload = ep.h_devon_texturecraft(
        req("GET", {"action": "layers",
                    "source": "skin.tcraft", "limit": "1"}))
    assert status == 200
    data = json.loads(payload)
    assert data["total"] == 1 and data["count"] == 1
    status, _, payload = ep.h_devon_texturecraft(
        req("GET", {"action": "compose",
                    "source": "skin.tcraft"}))
    assert status == 200 and json.loads(payload)["ok"]
    for action in ("create", "paint", "render", "undo"):
        with pytest.raises(HttpError) as exc:
            ep.h_devon_texturecraft(
                req("GET", {"action": action}))
        assert exc.value.status == 400
    status, _, payload = ep.h_devon_texturecraft(
        req("POST", body={"action": "add",
                          "source": "skin.tcraft",
                          "output": "skin.tcraft",
                          "kind": "fill", "name": "Via endpoint",
                          "fill": "uniform",
                          "color": "0,65535,0,65535"}))
    assert status == 200 and json.loads(payload)["ok"]
    layers = texturecraft_query("layers", home=home,
                                source="skin.tcraft")
    assert layers["layers"][-1]["name"] == "Via endpoint"
    with pytest.raises(HttpError) as exc:
        ep.h_devon_texturecraft(
            req("GET", {"action": "inspect",
                        "source": "missing.tcraft"}))
    assert exc.value.status == 404
    with pytest.raises(HttpError) as exc:
        ep.h_devon_texturecraft(
            req("POST", body={"action": "paint",
                              "source": "skin.tcraft",
                              "output": "skin.tcraft",
                              "layer": True}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        ep.h_devon_texturecraft(
            req("POST", body={"action": "create",
                              "output": "../escape.tcraft"}))
    assert exc.value.status == 400
