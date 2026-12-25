"""Wave 161: cadcraft parity composition."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.tools.cadcraft import (
    cadcraft_query, format_cadcraft_query)


def _home(tmp_path):
    (tmp_path / "workspace").mkdir()
    return str(tmp_path)


def _seed(tmp_path):
    home = _home(tmp_path)
    out = cadcraft_query("create", home=home, output="draw.cadcraft",
                         title="Bracket")
    assert out["ok"], out
    for kw in ({"kind": "line", "x": 0, "y": 0, "width": 10},
               {"kind": "circle", "x": 5, "y": 5, "radius": 2},
               {"kind": "text", "x": 1, "y": 1, "text": "hi",
                "height": 2.5}):
        out = cadcraft_query("add", home=home,
                             source="draw.cadcraft",
                             output="draw.cadcraft", **kw)
        assert out["ok"], out
    return home


def test_catalogues_paged_no_file_touched(tmp_path):
    home = _home(tmp_path)
    seen = []
    for offset in range(0, 26, 5):
        out = cadcraft_query("actions", home=home, limit=5,
                             offset=offset)
        assert out["ok"] and out["total"] == 26
        seen += [r["name"] for r in out["catalogue"]]
    assert len(seen) == len(set(seen)) == 26
    assert "render" in out["post_only"]
    kinds = cadcraft_query("kinds", home=home, limit=1, offset=1)
    assert kinds["kinds"][0]["kind"] == "circle"
    cons = cadcraft_query("constraints", home=home)
    assert cons["total"] == 18
    status = cadcraft_query("status", home=home)
    assert "CAD" in status["provenance"]
    assert "Cadcraft" in format_cadcraft_query(status)
    assert list((tmp_path / "workspace").iterdir()) == []


def test_validation_before_touch(tmp_path):
    home = _home(tmp_path)
    cases = (
        {"action": "nope"},
        {"action": "actions", "limit": True},
        {"action": "actions", "offset": -1},
        {"action": "inspect"},
        {"action": "create"},
        {"action": "create", "output": "x.txt"},
        {"action": "render", "source": "a.cadcraft",
         "output": "b.cadcraft"},
        {"action": "export", "source": "a.cadcraft",
         "output": "b.cadcraft"},
        {"action": "add", "source": "a.cadcraft",
         "output": "b.cadcraft", "kind": "banner"},
        {"action": "add", "source": "a.cadcraft",
         "output": "b.cadcraft", "kind": "circle"},
        {"action": "constrain", "source": "a.cadcraft",
         "output": "b.cadcraft", "kind": "magic", "nodes": "e1"},
        {"action": "dimension", "source": "a.cadcraft",
         "output": "b.cadcraft", "kind": "magic", "nodes": "e1"},
        {"action": "draft", "source": "a.cadcraft",
         "output": "b.cadcraft", "command": "magic"},
        {"action": "move", "source": "a.cadcraft",
         "output": "b.cadcraft"},
        {"action": "scale", "source": "a.cadcraft",
         "output": "b.cadcraft", "nodes": "e1", "factor": 0},
        {"action": "inspect", "source": "../escape.cadcraft"},
        {"action": "create", "output": "../escape.cadcraft"},
        {"action": "inspect", "source": 3},
        {"action": "add", "source": "a.cadcraft",
         "output": "b.cadcraft", "x": float("nan")},
        {"action": "move", "source": "a.cadcraft",
         "output": "b.cadcraft", "nodes": [1]},
        {"action": "draft", "source": "a.cadcraft",
         "output": "b.cadcraft", "command": "line",
         "params": "x"},
    )
    for case in cases:
        out = cadcraft_query(home=home, **case)
        assert not out["ok"] and out["error_kind"] == "bad_input", case
    assert list((tmp_path / "workspace").iterdir()) == []


def test_reads_paged(tmp_path):
    home = _seed(tmp_path)
    insp = cadcraft_query("inspect", home=home,
                          source="draw.cadcraft")
    assert insp["ok"] and insp["entities"] == 3
    assert insp["title"] == "Bracket" and insp["bounds"]
    assert "Bracket" in format_cadcraft_query(insp)
    page1 = cadcraft_query("entities", home=home,
                           source="draw.cadcraft", limit=2)
    page2 = cadcraft_query("entities", home=home,
                           source="draw.cadcraft", limit=2,
                           offset=2)
    ids = [r["id"] for r in page1["entities"] + page2["entities"]]
    assert len(ids) == len(set(ids)) == 3 and page1["has_more"]
    text = cadcraft_query("text", home=home, source="draw.cadcraft")
    assert [r["text"] for r in text["text"]] == ["hi"]
    layers = cadcraft_query("layers", home=home,
                            source="draw.cadcraft")
    assert layers["total"] >= 1
    dof = cadcraft_query("dof", home=home, source="draw.cadcraft")
    assert dof["ok"] and "dof" in dof
    missing = cadcraft_query("inspect", home=home,
                             source="nope.cadcraft")
    assert missing["error_kind"] == "not_found"


def test_writes_move_constrain_solve(tmp_path):
    home = _seed(tmp_path)
    ents = cadcraft_query("entities", home=home,
                          source="draw.cadcraft")["entities"]
    line_id = ents[0]["id"]
    out = cadcraft_query("move", home=home, source="draw.cadcraft",
                         output="moved.cadcraft", nodes=line_id,
                         dx=1, dy=2)
    assert out["ok"] and out["items"] == [line_id]
    out = cadcraft_query("constrain", home=home,
                         source="moved.cadcraft",
                         output="moved.cadcraft", kind="horizontal",
                         nodes=f"{line_id}:whole")
    assert out["ok"], out
    out = cadcraft_query("solve", home=home,
                         source="moved.cadcraft",
                         output="solved.cadcraft")
    assert out["ok"] and "converged" in out
    assert "Solved" in format_cadcraft_query(out)


def test_render_honours_size_and_export_import(tmp_path):
    home = _seed(tmp_path)
    out = cadcraft_query("render", home=home,
                         source="draw.cadcraft", output="draw.png",
                         render_width=320, render_height=240)
    assert out["ok"] and out["width"] == 320
    png = (tmp_path / "workspace" / "draw.png").read_bytes()
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    import struct
    assert struct.unpack(">II", png[16:24]) == (320, 240)
    out = cadcraft_query("export", home=home,
                         source="draw.cadcraft", output="draw.dxf")
    assert out["ok"] and out["size_after"] > 0
    out = cadcraft_query("import", home=home, source="draw.dxf",
                         output="back.cadcraft")
    assert out["ok"] and out["entities"] >= 1


def test_parity_attribution_paged(tmp_path):
    home = _home(tmp_path)
    par = cadcraft_query("parity", home=home, limit=2)
    assert par["ok"] and par["count"] <= 2
    att = cadcraft_query("attribution", home=home, limit=2)
    assert att["ok"] and "checked" in att


def test_endpoint_get_reads_post_writes(tmp_path, monkeypatch):
    home = _seed(tmp_path)
    monkeypatch.setenv("NM_HOME", home)
    ep = DevonEndpoints.__new__(DevonEndpoints)

    def req(method, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=method),
            query=query or {}, json=lambda: body or {})

    status, _, payload = ep.h_devon_cadcraft(
        req("GET", {"action": "entities",
                    "source": "draw.cadcraft", "limit": "2"}))
    assert status == 200
    data = json.loads(payload)
    assert data["total"] == 3 and data["count"] == 2
    with pytest.raises(HttpError) as exc:
        ep.h_devon_cadcraft(req("GET", {"action": "create",
                                        "output": "x.cadcraft"}))
    assert exc.value.status == 400
    status, _, payload = ep.h_devon_cadcraft(
        req("POST", body={"action": "create",
                          "output": "new.cadcraft",
                          "title": "New"}))
    assert status == 200 and json.loads(payload)["ok"]
    with pytest.raises(HttpError) as exc:
        ep.h_devon_cadcraft(
            req("GET", {"action": "inspect",
                        "source": "missing.cadcraft"}))
    assert exc.value.status == 404
