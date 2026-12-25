"""Wave 165: vectorcraft parity composition."""
from nomorals.tools.vectorcraft import (
    format_vectorcraft_query, vectorcraft_query)


def _runner(calls):
    def run(kw):
        calls.append(kw)
        if kw["action"] == "inspect":
            return {"title": "Art", "width": 800, "height": 600,
                    "layers": ["bg", "hero", "fx"], "nodes": 9,
                    "by_kind": {"rect": 4, "circle": 3,
                                "text": 2},
                    "gradients": ["sky", "sun"],
                    "reply": "art.svg: .svg, 9 node(s)."}
        return {"ok": True, "output": kw["output"],
                "node": "n7", "reply": f"{kw['action']} done"}
    return run


def test_status_no_touch():
    calls = []
    out = vectorcraft_query(runner=_runner(calls))
    assert out["ok"] and "boolean" in out["actions"]
    assert "polygon" in out["kinds"] and "xor" in out["ops"]
    assert calls == []
    assert "VectorCraft:" in format_vectorcraft_query(out)


def test_paging_no_repeat_skip():
    a = vectorcraft_query("actions", limit=5, offset=0)
    b = vectorcraft_query("actions", limit=5, offset=5)
    names = [r["name"] for r in a["catalogue"] + b["catalogue"]]
    assert len(names) == len(set(names)) == 10
    assert a["has_more"] and a["total"] == 18
    k = vectorcraft_query("kinds", limit=4, offset=4)
    assert k["count"] == 3 and not k["has_more"]
    o = vectorcraft_query("ops", limit=3, offset=0)
    assert o["count"] == 3 and o["has_more"]


def test_validation_before_touch():
    calls = []
    for kw in ({"action": "bogus"}, {"action": "inspect"},
               {"action": "inspect", "path": "a.png"},
               {"action": "create"},
               {"action": "create", "output": "b.png"},
               {"action": "add", "path": "a.svg",
                "output": "b.svg", "kind": "bogus"},
               {"action": "add", "path": "a.svg",
                "output": "b.svg", "kind": "rect"},
               {"action": "add", "path": "a.svg",
                "output": "b.svg", "kind": "circle"},
               {"action": "add", "path": "a.svg",
                "output": "b.svg", "kind": "path"},
               {"action": "style", "path": "a.svg",
                "output": "b.svg", "node": "n1"},
               {"action": "style", "path": "a.svg",
                "output": "b.svg", "node": "n1",
                "opacity": 2.0},
               {"action": "transform", "path": "a.svg",
                "output": "b.svg", "node": "n1"},
               {"action": "group", "path": "a.svg",
                "output": "b.svg", "nodes": "n1,n1"},
               {"action": "boolean", "path": "a.svg",
                "output": "b.svg", "op": "bogus",
                "a": "n1", "b": "n2"},
               {"action": "boolean", "path": "a.svg",
                "output": "b.svg", "a": "n1", "b": "n1"},
               {"action": "render", "path": "a.svg",
                "output": "b.svg"},
               {"action": "actions", "limit": True}):
        out = vectorcraft_query(runner=_runner(calls), **kw)
        assert not out["ok"] and out["error_kind"] == "bad_input", kw
    assert calls == []


def test_workspace_confinement(tmp_path):
    calls = []
    out = vectorcraft_query("inspect", home=str(tmp_path),
                            path="../escape.svg",
                            runner=_runner(calls))
    assert not out["ok"] and "escapes" in out["error"]
    assert calls == []
    out = vectorcraft_query("inspect", home=str(tmp_path),
                            path="art.svg", runner=_runner(calls))
    assert out["ok"] and calls[0]["sources"][0].endswith(
        "workspace/art.svg")


def test_inspect_layers_nodes_gradients_paged():
    calls = []
    out = vectorcraft_query("inspect", path="a.svg",
                            runner=_runner(calls))
    assert out["nodes"] == 9 and len(out["layers"]) == 3
    layers = vectorcraft_query("layers", path="a.svg", limit=2,
                               offset=2, runner=_runner(calls))
    assert [r["name"] for r in layers["items"]] == ["fx"]
    assert layers["total"] == 3 and not layers["has_more"]
    assert "fx" in format_vectorcraft_query(layers)
    nodes = vectorcraft_query("nodes", path="a.svg", limit=2,
                              offset=2, runner=_runner(calls))
    assert nodes["items"] == [{"name": "text", "count_nodes": 2}]
    grads = vectorcraft_query("gradients", path="a.svg", limit=1,
                              offset=1, runner=_runner(calls))
    assert [r["name"] for r in grads["items"]] == ["sun"]


def test_write_delegate():
    calls = []
    added = vectorcraft_query("add", path="a.svg", output="b.svg",
                              kind="circle", x=10, y=20, r=5,
                              fill="#ff0000",
                              runner=_runner(calls))
    assert added["ok"] and added["node"] == "n7"
    assert calls[-1]["kind"] == "circle" and calls[-1]["r"] == 5.0
    styled = vectorcraft_query("style", path="a.svg",
                               output="b.svg", node="n1",
                               opacity=0.5, runner=_runner(calls))
    assert styled["ok"] and calls[-1]["opacity"] == 0.5
    grouped = vectorcraft_query("group", path="a.svg",
                                output="b.svg", nodes="n1,n2",
                                name="Hero", runner=_runner(calls))
    assert grouped["ok"] and calls[-1]["nodes"] == "n1,n2"
    cut = vectorcraft_query("boolean", path="a.svg",
                            output="b.svg", op="difference",
                            a="n1", b="n2", runner=_runner(calls))
    assert cut["ok"] and calls[-1]["op"] == "difference"
    rendered = vectorcraft_query("render", path="a.svg",
                                 output="b.png", scale=2,
                                 runner=_runner(calls))
    assert rendered["ok"] and calls[-1]["scale"] == 2.0


def test_not_found_upstream_and_real_roundtrip(tmp_path):
    def missing(kw):
        raise FileNotFoundError("gone.svg")
    out = vectorcraft_query("inspect", path="gone.svg",
                            runner=missing)
    assert not out["ok"] and out["error_kind"] == "not_found"
    assert "VectorCraft:" in format_vectorcraft_query(out)

    def no_node(kw):
        raise ValueError("no node 'n9' in the document")
    out = vectorcraft_query("style", path="a.svg", output="b.svg",
                            node="n9", fill="#000000",
                            runner=no_node)
    assert not out["ok"] and out["error_kind"] == "not_found"

    def boom(kw):
        raise RuntimeError("rasterizer died")
    out = vectorcraft_query("render", path="a.svg",
                            output="b.png", runner=boom)
    assert not out["ok"] and out["error_kind"] == "upstream"

    home = str(tmp_path)
    made = vectorcraft_query("create", home=home,
                             output="deep/art.svg", title="Art",
                             width=200, height=100)
    assert made["ok"], made
    added = vectorcraft_query(
        "add", home=home, path="deep/art.svg",
        output="deep/art2.svg", kind="rect", x=1, y=2,
        width=30, height=40, fill="#00ff00")
    assert added["ok"] and added["node"], added
    seen = vectorcraft_query("inspect", home=home,
                             path="deep/art2.svg")
    assert seen["ok"] and seen["nodes"] >= 1, seen
    assert seen["by_kind"].get("rect") == 1
