"""Wave 171: materialcraft parity composition."""
from __future__ import annotations

import json
import math
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.tools.materialcraft import (
    format_materialcraft_query, materialcraft_query)


def _home(tmp_path):
    (tmp_path / "workspace").mkdir()
    return str(tmp_path)


def _seed(tmp_path):
    home = _home(tmp_path)
    out = materialcraft_query("preset", home=home, value="brick",
                              output="brick.mcraft")
    assert out["ok"] and out["nodes"] == 10, out
    return home


def test_catalogue_paged_no_file_touched(tmp_path):
    home = _home(tmp_path)
    seen = []
    for offset in range(0, 24, 5):
        out = materialcraft_query("actions", home=home, limit=5,
                                  offset=offset)
        assert out["ok"] and out["total"] == 24
        seen += [r["name"] for r in out["catalogue"]]
    assert len(seen) == len(set(seen)) == 24
    assert "cook" in out["post_only"]
    assert "render" in out["post_only"]
    cat = materialcraft_query("catalog", home=home, limit=10,
                              offset=20)
    assert cat["total"] == 26 and cat["count"] == 6
    assert not cat["has_more"]
    pbr = materialcraft_query("catalog", home=home, kind="PBR")
    assert pbr["total"] == 3
    assert "height_to_normal" in format_materialcraft_query(pbr)
    status = materialcraft_query("status", home=home)
    assert "PBR material organ" in status["provenance"]
    assert "brick" in format_materialcraft_query(status)
    assert list((tmp_path / "workspace").iterdir()) == []


def test_validation_before_touch(tmp_path):
    home = _home(tmp_path)
    cases = (
        {"action": "nope"},
        {"action": "actions", "limit": True},
        {"action": "actions", "offset": -1},
        {"action": "catalog", "kind": "Nope"},
        {"action": "nodes", "kind": "nope",
         "source": "a.mcraft"},
        {"action": "inspect"},
        {"action": "inspect", "source": "a.png"},
        {"action": "create"},
        {"action": "create", "output": "a.png"},
        {"action": "preset", "output": "a.mcraft"},
        {"action": "preset", "value": "nope",
         "output": "a.mcraft"},
        {"action": "add", "source": "a.mcraft",
         "output": "b.mcraft", "kind": "nope"},
        {"action": "add", "source": "a.mcraft",
         "output": "b.mcraft", "kind": "perlin_noise",
         "x": math.inf},
        {"action": "add", "source": "a.mcraft",
         "output": "b.mcraft", "kind": "perlin_noise",
         "params": [1]},
        {"action": "connect", "source": "a.mcraft",
         "output": "b.mcraft", "node": "n1"},
        {"action": "remove", "source": "a.mcraft",
         "output": "b.mcraft"},
        {"action": "move", "source": "a.mcraft",
         "output": "b.mcraft", "node": "n1", "y": math.nan},
        {"action": "set", "source": "a.mcraft",
         "output": "b.mcraft", "node": "n1"},
        {"action": "set", "source": "a.mcraft",
         "output": "b.mcraft", "node": "n1", "kind": "output",
         "value": "nope"},
        {"action": "set", "source": "a.mcraft",
         "output": "b.mcraft", "node": "n1", "kind": "size",
         "value": 99999},
        {"action": "render", "source": "a.mcraft",
         "output": "a.mcraft"},
        {"action": "export", "source": "a.mcraft",
         "output": "a.mcraft"},
        {"action": "import", "source": "a.mcraft",
         "output": "b.mcraft"},
        {"action": "nodes", "source": "../escape.mcraft"},
        {"action": "create", "output": "../escape.mcraft"},
    )
    for kw in cases:
        out = materialcraft_query(home=home, **kw)
        assert not out["ok"], kw
        assert out["error_kind"] == "bad_input", kw
    assert list((tmp_path / "workspace").iterdir()) == []


def test_reads_paged_and_honest_missing(tmp_path):
    home = _seed(tmp_path)
    insp = materialcraft_query("inspect", home=home,
                               source="brick.mcraft")
    assert insp["ok"] and insp["title"] == "Red Brick"
    assert insp["nodes"] == 10 and insp["connections"] == 8
    assert insp["outputs"] == ["albedo", "height", "normal",
                               "roughness"]
    assert "metallic" in insp["missing_channels"]
    assert "Red Brick" in format_materialcraft_query(insp)
    seen = []
    for offset in range(0, 10, 4):
        out = materialcraft_query("nodes", home=home,
                                  source="brick.mcraft",
                                  limit=4, offset=offset)
        seen += [r["id"] for r in out["nodes"]]
    assert len(seen) == len(set(seen)) == 10
    wires = materialcraft_query("connections", home=home,
                                source="brick.mcraft", limit=3)
    assert wires["total"] == 8 and wires["has_more"]
    assert "->" in format_materialcraft_query(wires)
    outs = materialcraft_query("outputs", home=home,
                               source="brick.mcraft")
    assert outs["total"] == 4
    assert "albedo:" in format_materialcraft_query(outs)
    lib = materialcraft_query("library", home=home, query="wood")
    assert lib["total"] == 1
    assert lib["presets"][0]["id"] == "wood"
    missing = materialcraft_query("inspect", home=home,
                                  source="ghost.mcraft")
    assert not missing["ok"]
    assert missing["error_kind"] == "not_found"


def test_writes_add_connect_set_remove(tmp_path):
    home = _home(tmp_path)
    out = materialcraft_query("create", home=home,
                              output="made.mcraft", title="Made")
    assert out["ok"], out
    out = materialcraft_query(
        "add", home=home, source="made.mcraft",
        output="made.mcraft", kind="perlin_noise", node="n1",
        x=40, y=40)
    assert out["ok"] and out["node"] == "n1", out
    out = materialcraft_query(
        "add", home=home, source="made.mcraft",
        output="made.mcraft", kind="output", node="n2",
        x=300, y=40, params={"channel": "height"})
    assert out["ok"] and out["node"] == "n2", out
    out = materialcraft_query(
        "connect", home=home, source="made.mcraft",
        output="made.mcraft", node="n1", nodes="n2")
    assert out["ok"] and out["from"] == "n1", out
    out = materialcraft_query(
        "set", home=home, source="made.mcraft",
        output="made.mcraft", node="n1", kind="scale", value=6.0)
    assert out["ok"], out
    out = materialcraft_query(
        "set", home=home, source="made.mcraft",
        output="made.mcraft", node="n2", kind="output",
        value="height")
    assert out["ok"], out
    out = materialcraft_query(
        "move", home=home, source="made.mcraft",
        output="made.mcraft", node="n1", x=50, y=60)
    assert out["ok"], out
    nodes = materialcraft_query("nodes", home=home,
                                source="made.mcraft",
                                kind="perlin_noise")
    assert nodes["nodes"][0]["x"] == 50.0
    # Organ refusals named, not faked: unknown param, bad wire.
    bad = materialcraft_query(
        "set", home=home, source="made.mcraft",
        output="made.mcraft", node="n1", kind="nope", value=1)
    assert not bad["ok"] and bad["error_kind"] == "bad_input"
    bad = materialcraft_query(
        "connect", home=home, source="made.mcraft",
        output="made.mcraft", node="n1", nodes="ghost")
    assert not bad["ok"] and bad["error_kind"] == "not_found"
    out = materialcraft_query(
        "disconnect", home=home, source="made.mcraft",
        output="made.mcraft", node="n1", nodes="n2")
    assert out["ok"] and out["connections"] == 0, out
    out = materialcraft_query(
        "remove", home=home, source="made.mcraft",
        output="made.mcraft", node="n2")
    assert out["ok"] and out["nodes"] == 1, out
    insp = materialcraft_query("inspect", home=home,
                               source="made.mcraft")
    assert insp["outputs"] == []


def test_cook_render_export_import(tmp_path):
    home = _seed(tmp_path)
    out = materialcraft_query("cook", home=home,
                              source="brick.mcraft",
                              output="maps/brick")
    assert out["ok"], out
    assert out["channels"] == ["albedo", "height", "normal",
                               "roughness"]
    assert len(out["maps"]) == 4
    for name in out["maps"]:
        assert name.endswith(".png")
    png = (tmp_path / "workspace" / "maps"
           / "brick.albedo.png").read_bytes()
    assert png.startswith(b"\x89PNG")
    out = materialcraft_query("render", home=home,
                              source="brick.mcraft",
                              output="preview.png")
    assert out["ok"], out
    assert (tmp_path / "workspace"
            / "preview.png").read_bytes().startswith(b"\x89PNG")
    out = materialcraft_query("export", home=home,
                              source="brick.mcraft",
                              output="brick.mcmat")
    assert out["ok"] and "albedo" in out["channels"], out
    out = materialcraft_query("import", home=home,
                              source="brick.mcmat",
                              output="back.mcraft")
    assert out["ok"], out
    insp = materialcraft_query("inspect", home=home,
                               source="back.mcraft")
    assert insp["title"] == "Red Brick" and insp["nodes"] == 10


def test_parity_attribution_paged(tmp_path):
    home = _home(tmp_path)
    par = materialcraft_query("parity", home=home, limit=2)
    assert par["ok"] and par["count"] == 2 and par["has_more"]
    assert par["failed"] == 0 and par["passed"] == 10
    att = materialcraft_query("attribution", home=home, limit=2)
    assert att["ok"] and att["count"] == 2
    assert att["failed"] == 0 and att["skipped"] >= 22
    assert "parity" in format_materialcraft_query(
        {**par, "reply": "materialcraft parity: 10 passed"})


def test_endpoint_get_reads_post_writes(tmp_path, monkeypatch):
    home = _seed(tmp_path)
    monkeypatch.setenv("NM_HOME", home)
    ep = DevonEndpoints.__new__(DevonEndpoints)

    def req(method, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=method),
            query=query or {}, json=lambda: body or {})

    status, _, payload = ep.h_devon_materialcraft(
        req("GET", {"action": "nodes",
                    "source": "brick.mcraft", "limit": "3"}))
    assert status == 200
    data = json.loads(payload)
    assert data["total"] == 10 and data["count"] == 3
    for action in ("create", "cook", "render", "export"):
        with pytest.raises(HttpError) as exc:
            ep.h_devon_materialcraft(
                req("GET", {"action": action}))
        assert exc.value.status == 400
    status, _, payload = ep.h_devon_materialcraft(
        req("POST", body={"action": "set",
                          "source": "brick.mcraft",
                          "output": "brick.mcraft",
                          "node": "courses", "kind": "label",
                          "value": "Via endpoint"}))
    assert status == 200 and json.loads(payload)["ok"]
    nodes = materialcraft_query("nodes", home=home,
                                source="brick.mcraft",
                                kind="brick_generator")
    assert nodes["nodes"][0]["label"] == "Via endpoint"
    with pytest.raises(HttpError) as exc:
        ep.h_devon_materialcraft(
            req("GET", {"action": "inspect",
                        "source": "missing.mcraft"}))
    assert exc.value.status == 404
    with pytest.raises(HttpError) as exc:
        ep.h_devon_materialcraft(
            req("POST", body={"action": "add",
                              "source": "brick.mcraft",
                              "output": "brick.mcraft",
                              "kind": "perlin_noise",
                              "x": True}))
    assert exc.value.status == 400
