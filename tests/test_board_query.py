"""Wave 128: board_query composition over the whiteboard organ."""
from nomorals.tools.board import board_query, format_board_query


def _shape(sid, kind="rect", x=0, y=0, **props):
    shape = {"id": sid, "type": kind, "x": x, "y": y,
             "w": 200, "h": 120}
    if props:
        shape["props"] = props
    return shape


def test_status_themes_shapes_paged():
    out = board_query("status")
    assert out["ok"] and "create" in out["actions"]
    assert "whiteboard" in out["source"]
    assert "Board ready" in format_board_query(out)
    p1 = board_query("shapes", limit=3)
    p2 = board_query("shapes", limit=3, offset=3)
    assert p1["total"] == 7 and p1["has_more"]
    assert not {r["shape_type"] for r in p1["shape_types"]} & {
        r["shape_type"] for r in p2["shape_types"]}
    themes = board_query("themes")
    assert {r["theme"] for r in themes["themes"]} == {
        "clean", "sketch"}


def test_create_add_bind_show_paged(tmp_path):
    home = str(tmp_path)
    made = board_query("create", title="flow", home=home)
    assert made["ok"], made
    bid = made["id"]
    for i in range(5):
        added = board_query("add", board_id=bid, home=home,
                            shape=_shape(f"s{i}", x=i * 10,
                                         text=f"step {i}"))
        assert added["ok"], added
    bound = board_query("bind", board_id=bid, home=home,
                        from_shape="s0", to_shape="s1",
                        label="then")
    assert bound["ok"] and bound["bindings"] == 1
    p1 = board_query("show", board_id=bid, home=home, limit=2)
    p2 = board_query("show", board_id=bid, home=home, limit=2,
                     offset=2)
    assert p1["ok"] and p1["total"] == 6  # 5 rects + bind arrow and p1["has_more"]
    assert p1["bindings_total"] == 1
    assert not {s["id"] for s in p1["shape_list"]} & {
        s["id"] for s in p2["shape_list"]}
    assert "flow" in format_board_query(p1)
    listed = board_query("list", home=home)
    assert listed["ok"] and listed["total"] == 1
    assert "flow" in format_board_query(listed)


def test_move_update_remove_undo_redo(tmp_path):
    home = str(tmp_path)
    bid = board_query("create", title="edit", home=home)["id"]
    board_query("add", board_id=bid, home=home,
                shape=_shape("a", text="hi"))
    moved = board_query("move", board_id=bid, home=home,
                        shape_id="a", x=50, y=60)
    assert moved["ok"] and moved["x"] == 50
    undone = board_query("undo", board_id=bid, home=home)
    assert undone["ok"] and undone["can_redo"]
    redone = board_query("redo", board_id=bid, home=home)
    assert redone["ok"]
    removed = board_query("remove", board_id=bid, home=home,
                          shape_id="a")
    assert removed["ok"] and removed["shapes"] == 0


def test_render_and_page(tmp_path):
    home = str(tmp_path)
    bid = board_query("create", title="pic", theme="sketch",
                      home=home)["id"]
    board_query("add", board_id=bid, home=home,
                shape=_shape("a", text="Start"))
    rendered = board_query("render", board_id=bid, home=home,
                           size="640x360")
    assert rendered["ok"], rendered
    assert rendered["path"].endswith(".png")
    page = board_query("page", board_id=bid, home=home)
    assert page["ok"] and page["path"].endswith(".html")


def test_validation_before_store_touch(tmp_path):
    home = str(tmp_path)
    assert board_query("nope")["error_kind"] == "bad_input"
    assert not board_query("show", home=home)["ok"]
    assert not board_query("create", theme="neon",
                           home=home)["ok"]
    assert not board_query("list", limit=True, home=home)["ok"]
    assert not board_query("list", offset=-1, home=home)["ok"]
    assert not board_query("add", board_id="x",
                           shape={"type": "triangle"},
                           home=home)["ok"]
    assert not board_query("move", board_id="x", shape_id="a",
                           x=float("inf"), y=1, home=home)["ok"]
    assert not board_query("render", board_id="x", size="big",
                           home=home)["ok"]
    # nothing was created by the rejected calls
    assert board_query("list", home=home)["total"] == 0


def test_not_found_and_tenant_isolation(tmp_path):
    home = str(tmp_path)
    missing = board_query("show", board_id="deadbeef", home=home)
    assert not missing["ok"]
    assert missing["error_kind"] == "not_found"
    board_query("create", title="mine", home=home)
    other = board_query("list", home=str(tmp_path / "other"))
    assert other["ok"] and other["total"] == 0


def test_diagram_create_and_delete(tmp_path):
    home = str(tmp_path)
    made = board_query(
        "create", title="diagram", home=home,
        diagram={"kind": "diagram", "nodes": [{"id": "a", "label": "Start"},
                           {"id": "b", "label": "End"}],
                 "edges": [{"from": "a", "to": "b"}]})
    assert made["ok"], made
    assert made["shapes"] >= 2
    gone = board_query("delete", board_id=made["id"], home=home)
    assert gone["ok"]
    assert board_query("list", home=home)["total"] == 0
