"""Wave 166: designcraft parity composition."""
from nomorals.tools.designcraft import (
    designcraft_query, format_designcraft_query)


def _runner(calls):
    def run(kw):
        calls.append(kw)
        if kw["action"] == "inspect":
            return {
                "title": "Magazine", "pages": 2, "items": 3,
                "stories": 1, "layers": ["Layer 1", "Art"],
                "swatches": ["Black", "None", "Red"],
                "spreads": 1,
                "page_rows": [
                    {"id": "P1", "name": "1", "width": 612.0,
                     "height": 792.0, "items": 2, "guides": 1},
                    {"id": "P2", "name": "2", "width": 612.0,
                     "height": 792.0, "items": 1, "guides": 0}],
                "item_rows": [
                    {"id": "I1", "name": "hero", "shape": "rectangle",
                     "layer": "L1", "content_type": "unassigned",
                     "story_id": None, "opacity": 1.0,
                     "hidden": False, "locked": False},
                    {"id": "I2", "name": "ball", "shape": "oval",
                     "layer": "L1", "content_type": "unassigned",
                     "story_id": None, "opacity": 0.5,
                     "hidden": False, "locked": True},
                    {"id": "I3", "name": "body", "shape": "rectangle",
                     "layer": "L2", "content_type": "text",
                     "story_id": "S1", "opacity": 1.0,
                     "hidden": True, "locked": False}],
                "layer_rows": [
                    {"id": "L1", "name": "Layer 1", "visible": True,
                     "locked": False, "color": "#000000"},
                    {"id": "L2", "name": "Art", "visible": True,
                     "locked": False, "color": "#ff0000"}],
                "swatch_rows": [
                    {"name": "Black", "kind": "process",
                     "rgb": [0, 0, 0]},
                    {"name": "None", "kind": "none", "rgb": None},
                    {"name": "Red", "kind": "process",
                     "rgb": [255, 0, 0]}],
                "story_rows": [
                    {"id": "S1", "paras": 2, "text_chars": 42}],
                "reply": "mag.designcraft: .designcraft, "
                         "2 page(s), 3 item(s), 1 stories."}
        return {"ok": True, "output": kw["output"],
                "item": "I7", "reply": f"{kw['action']} done"}
    return run


def test_status_no_touch():
    calls = []
    out = designcraft_query(runner=_runner(calls))
    assert out["ok"] and "guides" in out["actions"]
    assert "layout" in out["actions"]
    assert out["kinds"] == ["rect", "oval", "text"]
    assert out["axes"] == ["vertical", "horizontal"]
    assert calls == []
    assert "DesignCraft:" in format_designcraft_query(out)


def test_paging_no_repeat_skip():
    a = designcraft_query("actions", limit=5, offset=0)
    b = designcraft_query("actions", limit=5, offset=5)
    names = [r["name"] for r in a["catalogue"] + b["catalogue"]]
    assert len(names) == len(set(names)) == 10
    assert a["has_more"] and a["total"] == 22
    k = designcraft_query("kinds", limit=2, offset=2)
    assert k["count"] == 1 and not k["has_more"]
    assert k["catalogue"][0]["name"] == "text"
    ax = designcraft_query("axes", limit=1, offset=0)
    assert ax["count"] == 1 and ax["has_more"] and ax["total"] == 2


def test_validation_before_touch():
    calls = []
    src = {"path": "a.designcraft", "output": "b.designcraft"}
    for kw in ({"action": "bogus"}, {"action": "inspect"},
               {"action": "inspect", "path": "a.svg"},
               {"action": "pages"},
               {"action": "create"},
               {"action": "create", "output": "b.png"},
               {"action": "create", "output": "b.designcraft",
                "width": 300},
               {"action": "create", "output": "b.designcraft",
                "height": 200},
               {"action": "create", "output": "b.designcraft",
                "width": -300, "height": 200},
               {"action": "add", **src, "kind": "bogus",
                "width": 10, "height": 10},
               {"action": "add", **src, "kind": "rect"},
               {"action": "add", **src, "kind": "text",
                "width": 10, "height": 10},
               {"action": "style", **src, "node": "I1"},
               {"action": "style", **src, "node": "I1",
                "opacity": 2.0},
               {"action": "style", **src, "fill": "Red"},
               {"action": "move", **src},
               {"action": "resize", **src, "node": "I1"},
               {"action": "group", **src, "nodes": "I1,I1"},
               {"action": "group", **src, "nodes": "I1"},
               {"action": "layout", "path": "a.designcraft"},
               {"action": "guides", **src, "axis": "diagonal",
                "position": 10},
               {"action": "render", "path": "a.designcraft",
                "output": "b.designcraft"},
               {"action": "render", "path": "a.designcraft",
                "output": "b.png", "scale": -1},
               {"action": "actions", "limit": True},
               {"action": "actions", "offset": -1},
               {"action": "inspect", "path": 7}):
        out = designcraft_query(runner=_runner(calls), **kw)
        assert not out["ok"] and out["error_kind"] == "bad_input", kw
    assert calls == []


def test_workspace_confinement(tmp_path):
    calls = []
    out = designcraft_query("inspect", home=str(tmp_path),
                            path="../escape.designcraft",
                            runner=_runner(calls))
    assert not out["ok"] and "escapes" in out["error"]
    assert calls == []
    out = designcraft_query("create", home=str(tmp_path),
                            output="../escape.designcraft",
                            runner=_runner(calls))
    assert not out["ok"] and "escapes" in out["error"]
    assert calls == []
    out = designcraft_query("inspect", home=str(tmp_path),
                            path="mag.designcraft",
                            runner=_runner(calls))
    assert out["ok"] and calls[0]["sources"][0].endswith(
        "workspace/mag.designcraft")


def test_inspect_and_paged_rows():
    calls = []
    out = designcraft_query("inspect", path="a.designcraft",
                            runner=_runner(calls))
    assert out["title"] == "Magazine" and out["pages"] == 2
    assert out["items"] == 3 and out["stories"] == 1
    assert len(out["page_rows"]) == 2
    assert len(out["item_rows"]) == 3
    assert out["story_rows"][0]["text_chars"] == 42
    pages = designcraft_query("pages", path="a.designcraft",
                              limit=1, offset=1,
                              runner=_runner(calls))
    assert [r["id"] for r in pages["items"]] == ["P2"]
    assert pages["total"] == 2 and not pages["has_more"]
    assert "P2" in format_designcraft_query(pages)
    items = designcraft_query("items", path="a.designcraft",
                              limit=2, offset=2,
                              runner=_runner(calls))
    assert [r["id"] for r in items["items"]] == ["I3"]
    assert items["items"][0]["story_id"] == "S1"
    layers = designcraft_query("layers", path="a.designcraft",
                               limit=1, offset=1,
                               runner=_runner(calls))
    assert [r["name"] for r in layers["items"]] == ["Art"]
    swatches = designcraft_query("swatches", path="a.designcraft",
                                 limit=2, offset=2,
                                 runner=_runner(calls))
    assert [r["name"] for r in swatches["items"]] == ["Red"]
    assert "Red: process" in format_designcraft_query(swatches)
    stories = designcraft_query("stories", path="a.designcraft",
                                runner=_runner(calls))
    assert stories["items"] == [
        {"id": "S1", "paras": 2, "text_chars": 42}]
    assert all(c["action"] == "inspect" for c in calls)


def test_write_delegate():
    calls = []
    src = {"path": "a.designcraft", "output": "b.designcraft"}
    added = designcraft_query("add", **src, kind="oval", x=10,
                              y=20, width=30, height=40,
                              fill="Red", name="ball",
                              runner=_runner(calls))
    assert added["ok"] and added["item"] == "I7"
    assert calls[-1]["kind"] == "oval"
    assert calls[-1]["width"] == 30.0 and calls[-1]["fill"] == "Red"
    styled = designcraft_query("style", **src, node="I1",
                               opacity=0.5, runner=_runner(calls))
    assert styled["ok"] and calls[-1]["opacity"] == 0.5
    moved = designcraft_query("move", **src, node="I1", x=5, y=6,
                              runner=_runner(calls))
    assert moved["ok"] and calls[-1]["x"] == 5.0
    assert calls[-1]["y"] == 6.0
    grouped = designcraft_query("group", **src, nodes="I1,I2",
                                name="Hero", runner=_runner(calls))
    assert grouped["ok"] and calls[-1]["nodes"] == "I1,I2"
    assert calls[-1]["name"] == "Hero"
    guided = designcraft_query("guides", **src, axis="horizontal",
                               position=72, runner=_runner(calls))
    assert guided["ok"] and calls[-1]["axis"] == "horizontal"
    assert calls[-1]["position"] == 72.0
    rendered = designcraft_query("render", path="a.designcraft",
                                 output="b.png", scale=2,
                                 runner=_runner(calls))
    assert rendered["ok"] and calls[-1]["scale"] == 2.0


def test_not_found_upstream_and_real_roundtrip(tmp_path):
    def missing(kw):
        raise FileNotFoundError("gone.designcraft")
    out = designcraft_query("inspect", path="gone.designcraft",
                            runner=missing)
    assert not out["ok"] and out["error_kind"] == "not_found"
    assert "DesignCraft:" in format_designcraft_query(out)

    def no_item(kw):
        raise ValueError("no item 'I9'")
    out = designcraft_query("style", path="a.designcraft",
                            output="b.designcraft", node="I9",
                            fill="Red", runner=no_item)
    assert not out["ok"] and out["error_kind"] == "not_found"

    def boom(kw):
        raise RuntimeError("renderer died")
    out = designcraft_query("render", path="a.designcraft",
                            output="b.png", runner=boom)
    assert not out["ok"] and out["error_kind"] == "upstream"

    def refused(kw):
        return {"ok": False, "reply": "parity failed"}
    out = designcraft_query("parity", runner=refused)
    assert not out["ok"] and out["error_kind"] == "upstream"

    home = str(tmp_path)
    made = designcraft_query("create", home=home,
                             output="deep/page.designcraft",
                             title="Poster", width=300, height=200)
    assert made["ok"], made
    added = designcraft_query(
        "add", home=home, path="deep/page.designcraft",
        output="deep/page.designcraft", kind="rect", x=10, y=10,
        width=80, height=60, fill="Black", name="hero")
    assert added["ok"] and added["item"], added
    texted = designcraft_query(
        "add", home=home, path="deep/page.designcraft",
        output="deep/page.designcraft", kind="text", x=10, y=90,
        width=200, height=40, text="Hello poster", name="body")
    assert texted["ok"] and texted["item"], texted
    seen = designcraft_query("inspect", home=home,
                             path="deep/page.designcraft")
    assert seen["ok"] and seen["title"] == "Poster", seen
    assert seen["items"] >= 2 and seen["stories"] >= 1
    assert seen["page_rows"][0]["width"] == 300.0
    assert seen["page_rows"][0]["height"] == 200.0
    assert seen["story_rows"][0]["text_chars"] == len("Hello poster")
    pages = designcraft_query("pages", home=home,
                              path="deep/page.designcraft",
                              limit=1, offset=0)
    assert pages["ok"] and pages["total"] == 1
    assert pages["items"][0]["items"] >= 2
    items = designcraft_query("items", home=home,
                              path="deep/page.designcraft",
                              limit=1, offset=1)
    assert items["ok"] and items["total"] >= 2
    assert items["count"] == 1 and items["has_more"] is False
    guided = designcraft_query(
        "guides", home=home, path="deep/page.designcraft",
        output="deep/page.designcraft", axis="horizontal",
        position=50)
    assert guided["ok"] and guided["guide"]["axis"] == "horizontal"
    rendered = designcraft_query(
        "render", home=home, path="deep/page.designcraft",
        output="deep/page.png")
    assert rendered["ok"], rendered
    png = tmp_path / "workspace" / "deep" / "page.png"
    assert png.is_file() and png.stat().st_size > 0
    assert png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
