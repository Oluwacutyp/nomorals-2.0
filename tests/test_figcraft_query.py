"""Wave 170: figcraft parity composition."""
from __future__ import annotations

import json
import math
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.tools.figcraft import (
    format_figcraft_query, figcraft_query)


def _home(tmp_path):
    (tmp_path / "workspace").mkdir()
    return str(tmp_path)


def _seed(tmp_path):
    home = _home(tmp_path)
    out = figcraft_query("create", home=home,
                         output="design.figcraft", title="Demo")
    assert out["ok"], out
    out = figcraft_query("add", home=home,
                         source="design.figcraft",
                         output="design.figcraft", kind="frame",
                         parent=1, name="Home", width=400,
                         height=300, fill="#ffffff")
    assert out["ok"] and out["node"] == 2, out
    out = figcraft_query("add", home=home,
                         source="design.figcraft",
                         output="design.figcraft", kind="text",
                         parent=2, name="Title", text="Hello",
                         x=16, y=16, width=200)
    assert out["ok"] and out["node"] == 3, out
    out = figcraft_query("add", home=home,
                         source="design.figcraft",
                         output="design.figcraft", kind="rect",
                         parent=2, name="Box", x=16, y=60,
                         width=100, height=40, fill="#4472c4")
    assert out["ok"] and out["node"] == 4, out
    return home


def test_catalogue_paged_no_file_touched(tmp_path):
    home = _home(tmp_path)
    seen = []
    for offset in range(0, 19, 5):
        out = figcraft_query("actions", home=home, limit=5,
                             offset=offset)
        assert out["ok"] and out["total"] == 19
        seen += [r["name"] for r in out["catalogue"]]
    assert len(seen) == len(set(seen)) == 19
    assert "render" in out["post_only"]
    assert "collab" in out["post_only"]
    status = figcraft_query("status", home=home)
    assert "design organ" in status["provenance"]
    assert "Figcraft" in format_figcraft_query(status)
    assert list((tmp_path / "workspace").iterdir()) == []


def test_validation_before_touch(tmp_path):
    home = _home(tmp_path)
    cases = (
        {"action": "nope"},
        {"action": "actions", "limit": True},
        {"action": "actions", "offset": -1},
        {"action": "nodes", "node": True},
        {"action": "inspect"},
        {"action": "inspect", "source": "design.fig"},
        {"action": "create"},
        {"action": "create", "output": "design.png"},
        {"action": "add", "source": "design.figcraft",
         "output": "out.figcraft", "kind": "star", "parent": 1},
        {"action": "add", "source": "design.figcraft",
         "output": "out.figcraft", "kind": "rect"},
        {"action": "add", "source": "design.figcraft",
         "output": "out.figcraft", "parent": 1,
         "width": math.inf},
        {"action": "add", "source": "design.figcraft",
         "output": "out.figcraft", "parent": 1, "fill": "red"},
        {"action": "set", "source": "design.figcraft",
         "output": "out.figcraft", "text": "x"},
        {"action": "set", "source": "design.figcraft",
         "output": "out.figcraft", "node": 3},
        {"action": "style", "source": "design.figcraft",
         "output": "out.figcraft", "node": 4},
        {"action": "style", "source": "design.figcraft",
         "output": "out.figcraft", "node": 4, "opacity": 1.5},
        {"action": "style", "source": "design.figcraft",
         "output": "out.figcraft", "node": 4,
         "opacity": math.nan},
        {"action": "instance", "source": "design.figcraft",
         "output": "out.figcraft", "parent": 2},
        {"action": "component", "source": "design.figcraft",
         "kind": "resolve"},
        {"action": "prototype", "source": "design.figcraft",
         "output": "out.figcraft", "node": 4},
        {"action": "prototype", "source": "design.figcraft",
         "output": "out.figcraft", "node": 4,
         "trigger": "on-shake", "destination": 2},
        {"action": "render", "source": "design.figcraft",
         "output": "frame.figcraft", "node": 2},
        {"action": "render", "source": "design.figcraft",
         "output": "frame.png"},
        {"action": "flows", "source": "design.figcraft"},
        {"action": "nodes", "source": "../escape.figcraft"},
        {"action": "create", "output": "../escape.figcraft"},
    )
    for kw in cases:
        out = figcraft_query(home=home, **kw)
        assert not out["ok"], kw
        assert out["error_kind"] == "bad_input", kw
    assert list((tmp_path / "workspace").iterdir()) == []


def test_reads_paged_and_honest_missing(tmp_path):
    home = _seed(tmp_path)
    insp = figcraft_query("inspect", home=home,
                          source="design.figcraft")
    assert insp["ok"] and insp["name"] == "Demo"
    assert insp["nodes"] == 4 and insp["pages"] == [1]
    assert insp["kinds"]["frame"] == 1
    pages = figcraft_query("pages", home=home,
                           source="design.figcraft")
    assert pages["total"] == 1
    assert pages["pages"][0]["children"] == 1
    seen = []
    for offset in (0, 2):
        out = figcraft_query("nodes", home=home,
                             source="design.figcraft", limit=2,
                             offset=offset)
        assert out["ok"] and out["total"] == 4
        seen += [r["id"] for r in out["nodes"]]
    assert seen == [1, 2, 3, 4]
    texts = figcraft_query("nodes", home=home,
                           source="design.figcraft", kind="text")
    assert texts["total"] == 1
    assert texts["nodes"][0]["characters"] == "Hello"
    assert "Title" in format_figcraft_query(texts)
    missing = figcraft_query("inspect", home=home,
                             source="ghost.figcraft")
    assert not missing["ok"]
    assert missing["error_kind"] == "not_found"
    nonode = figcraft_query("flows", home=home,
                            source="design.figcraft", node=999)
    assert nonode["error_kind"] == "not_found"


def test_edits_component_instance_prototype(tmp_path):
    home = _seed(tmp_path)
    out = figcraft_query("set", home=home,
                         source="design.figcraft",
                         output="design.figcraft", node=3,
                         text="Hi there")
    assert out["ok"] and out["changed"] == [3], out
    assert out["untouched_changed"] == 0
    out = figcraft_query("style", home=home,
                         source="design.figcraft",
                         output="design.figcraft", node=4,
                         fill="#ff0000", opacity=0.5,
                         corner_radius=8)
    assert out["ok"], out
    out = figcraft_query("text", home=home,
                         source="design.figcraft",
                         output="design.figcraft", node=3,
                         text="Final")
    assert out["ok"], out
    out = figcraft_query("component", home=home,
                         source="design.figcraft",
                         output="design.figcraft", parent=1,
                         name="Chip", width=120, height=32)
    assert out["ok"], out
    comp = out["node"]
    out = figcraft_query("instance", home=home,
                         source="design.figcraft",
                         output="design.figcraft", parent=2,
                         source_id=comp)
    assert out["ok"], out
    inst = out["node"]
    out = figcraft_query("component", home=home,
                         source="design.figcraft",
                         kind="resolve", node=inst)
    assert out["ok"] and out["root"] == "Chip", out
    out = figcraft_query("prototype", home=home,
                         source="design.figcraft",
                         output="design.figcraft", node=4,
                         trigger="on_click",
                         interaction="navigate", destination=2)
    assert out["ok"], out
    flows = figcraft_query("flows", home=home,
                           source="design.figcraft", node=4)
    assert flows["ok"] and flows["flow_ids"] == [4, 2]
    assert "Flows from 4" in format_figcraft_query(flows)
    # Organ refusals named, not faked: text on a rectangle.
    bad = figcraft_query("text", home=home,
                         source="design.figcraft",
                         output="design.figcraft", node=4,
                         text="nope")
    assert not bad["ok"] and bad["error_kind"] == "bad_input"


def test_render_and_collab(tmp_path):
    home = _seed(tmp_path)
    out = figcraft_query("render", home=home,
                         source="design.figcraft",
                         output="frame.png", node=2)
    assert out["ok"], out
    assert (out["width"], out["height"]) == (400, 300)
    png = (tmp_path / "workspace" / "frame.png").read_bytes()
    assert png.startswith(b"\x89PNG")
    assert "Rendered" in format_figcraft_query(out)
    out = figcraft_query("collab", home=home,
                         source="design.figcraft")
    assert out["ok"] and out["converged"], out
    assert "converged" in format_figcraft_query(out)


def test_parity_attribution_paged(tmp_path):
    home = _home(tmp_path)
    par = figcraft_query("parity", home=home, limit=2)
    assert par["ok"] and par["count"] == 2 and par["has_more"]
    assert par["failed"] == []
    att = figcraft_query("attribution", home=home, limit=2)
    assert att["ok"] and att["count"] == 2 and "checked" in att
    assert att["failed"] == []
    assert "parity" in format_figcraft_query(par)


def test_endpoint_get_reads_post_writes(tmp_path, monkeypatch):
    home = _seed(tmp_path)
    monkeypatch.setenv("NM_HOME", home)
    ep = DevonEndpoints.__new__(DevonEndpoints)

    def req(method, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=method),
            query=query or {}, json=lambda: body or {})

    status, _, payload = ep.h_devon_figcraft(
        req("GET", {"action": "nodes",
                    "source": "design.figcraft", "limit": "2"}))
    assert status == 200
    data = json.loads(payload)
    assert data["total"] == 4 and data["count"] == 2
    for action in ("create", "render", "collab"):
        with pytest.raises(HttpError) as exc:
            ep.h_devon_figcraft(req("GET", {"action": action}))
        assert exc.value.status == 400
    status, _, payload = ep.h_devon_figcraft(
        req("POST", body={"action": "set",
                          "source": "design.figcraft",
                          "output": "design.figcraft",
                          "node": 3, "text": "Via endpoint"}))
    assert status == 200 and json.loads(payload)["ok"]
    nodes = figcraft_query("nodes", home=home,
                           source="design.figcraft", kind="text")
    assert nodes["nodes"][0]["characters"] == "Via endpoint"
    with pytest.raises(HttpError) as exc:
        ep.h_devon_figcraft(
            req("GET", {"action": "inspect",
                        "source": "missing.figcraft"}))
    assert exc.value.status == 404
    with pytest.raises(HttpError) as exc:
        ep.h_devon_figcraft(
            req("POST", body={"action": "style",
                              "source": "design.figcraft",
                              "output": "design.figcraft",
                              "node": True, "opacity": 0.5}))
    assert exc.value.status == 400
