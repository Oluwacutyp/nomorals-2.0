"""Wave-116 map_query composition over a fake MapAgent."""

from nomorals.tools.map import format_map_query, map_query


class _Agent:
    def packs(self):
        return {"operation": "packs", "outcome": "ok",
                "packs": [{"name": f"Pack {i}"} for i in range(12)],
                "receipt_ids": ["r1"], "detail": ""}

    def find(self, query, limit=8):
        rows = [{"name": f"{query} {i}", "kind": "town",
                 "lat": 7.6, "lon": 5.2, "pack_id": "p",
                 "score": 1.0, "matched_as": "exact"}
                for i in range(limit)]
        return {"operation": "find", "outcome": "ok", "query": query,
                "candidates": rows, "posture": "local",
                "provider": "", "receipt_id": "r2"}

    def near(self, lat, lon, limit=8):
        return {"operation": "near", "outcome": "unavailable",
                "lat": lat, "lon": lon, "candidates": [],
                "receipt_id": "",
                "detail": "no map packs installed"}

    def route(self, start, end):
        return {"operation": "route", "outcome": "ok",
                "distance_m": 1200, "duration_s": 180,
                "steps": [{"name": f"Road {i}",
                           "road_class": "primary",
                           "length_m": 100, "named": True}
                          for i in range(12)],
                "geometry": [[7.6, 5.2]], "receipt_id": "r3",
                "posture": "local", "provider": ""}

    def marks(self):
        return {"operation": "marks", "outcome": "ok",
                "marks": [{"label": "home", "lat": 7.6, "lon": 5.2,
                           "place_hint": "", "platform": "tg",
                           "method": "share", "accuracy": None,
                           "created_at": "", "updated_at": ""}]}

    def overlays(self):
        return {"operation": "overlays", "outcome": "ok",
                "overlays": [{"overlay_id": "o1", "name": "stops",
                              "created_at": "", "feature_count": 2,
                              "kinds": ["marker"], "features": []}]}

    def view(self, lat, lon, zoom=None):
        return {"operation": "view", "outcome": "ok",
                "image_path": "/tmp/view.png", "receipt_id": "r4"}

    def view_mark(self, label, zoom=None):
        return {"operation": "view", "outcome": "ok",
                "mark": {"label": label},
                "image_path": "/tmp/mark.png", "receipt_id": "r5"}

    def overlay_render(self, name, zoom=None):
        return {"operation": "overlay_render", "outcome": "ok",
                "overlay": {"name": name},
                "image_path": "/tmp/overlay.png", "receipt_id": "r6"}


def test_status_home_no_agent():
    for action in ("status", "home"):
        out = map_query(action)
        assert out["ok"] and "route" in out["actions"]
        assert "capture" in out["marks"]
    assert "Atlas:" in format_map_query(map_query("status"))


def test_packs_paged_receipts_preserved():
    out = map_query("packs", limit=5, offset=5, agent=_Agent())
    page = out["packs"]
    assert [p["name"] for p in page["rows"]] == \
        [f"Pack {i}" for i in range(5, 10)]
    assert (page["count"], page["total"], page["has_more"]) == \
        (5, 12, True)
    assert out["ticket"]["receipt_ids"] == ["r1"]
    assert "Pack 5" in format_map_query(out)


def test_find_probe_paging_honest_floor():
    out = map_query("find", query="Ilawe", limit=5, offset=5,
                    agent=_Agent())
    page = out["candidates"]
    assert page["count"] == 5 and page["has_more"]
    assert page["total"] == 10 and page["total_is_floor"]
    assert out["ticket"]["candidates"] == page["rows"]
    assert "more available" in format_map_query(out)


def test_route_steps_paged():
    out = map_query("route", start="Ilawe", end="Ado Ekiti",
                    limit=5, offset=10, agent=_Agent())
    page = out["steps"]
    assert page["count"] == 2 and not page["has_more"]
    assert out["ticket"]["distance_m"] == 1200
    assert "Road 10" in format_map_query(out)


def test_validation_before_agent():
    class Boom:
        def __getattr__(self, name):
            raise AssertionError("agent touched")

    for kwargs in ({"action": "bogus"},
                   {"action": "find"},
                   {"action": "near"},
                   {"action": "near", "point": "91,5"},
                   {"action": "near", "point": "x,y"},
                   {"action": "route", "start": "A"},
                   {"action": "view"},
                   {"action": "overlay"},
                   {"action": "packs", "limit": True},
                   {"action": "packs", "offset": -1},
                   {"action": "view", "point": "7,5", "zoom": 99}):
        out = map_query(agent=Boom(), **kwargs)
        assert not out["ok"] and out["error_kind"] == "bad_input", kwargs


def test_unavailable_never_dressed_as_success():
    out = map_query("near", point="7.62,5.22", agent=_Agent())
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert "no map packs" in out["error"]
    assert out["ticket"]["outcome"] == "unavailable"


def test_marks_overlays_view_overlay():
    agent = _Agent()
    out = map_query("marks", agent=agent)
    assert out["ok"] and out["marks"]["total"] == 1
    assert "home" in format_map_query(out)
    out = map_query("overlays", agent=agent)
    assert out["ok"] and "stops" in format_map_query(out)
    out = map_query("view", point="7.62,5.22", zoom=13, agent=agent)
    assert out["ok"] and out["ticket"]["image_path"].endswith(".png")
    out = map_query("view", query="home", agent=agent)
    assert out["ok"] and out["ticket"]["mark"]["label"] == "home"
    out = map_query("overlay", overlay="stops", agent=agent)
    assert out["ok"] and "overlay.png" in format_map_query(out)
