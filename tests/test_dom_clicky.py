"""DOM Clicky join: point never actuates; click is gated + verified."""
import pytest

from nomorals.browser.dom_clicky import (
    DomClickyError, click_ref_gated, point_at_ref)
from nomorals.tools.webnav import parse_webnav_steps


class FakeDriver:
    url = "https://example.test/"
    title = "Example"
    viewport_size = {"width": 1000, "height": 800}

    def __init__(self, box=None, wall="", change=True):
        self._box = box or {"x": 100.0, "y": 80.0, "width": 200.0,
                            "height": 40.0, "center_x": 200.0,
                            "center_y": 100.0, "visible": True}
        self.wall, self.change = wall, change
        self.clicks, self.observes = [], 0

    def box_for_ref(self, ref):
        if ref != "ref:e3":
            raise ValueError("unknown ref")
        return dict(self._box)

    def click_at(self, x, y):
        self.clicks.append((x, y))
        if self.change:
            self.title = "Clicked"
        return {"ok": True, "x": x, "y": y}

    def observe(self):
        self.observes += 1
        return {"text": f"page {self.title}", "wall": self.wall}


def test_point_overlay_tags_and_no_actuation():
    d = FakeDriver()
    out = point_at_ref(d, "ref:e3", label="Buy [now]:x")
    assert out["ok"] and out["actuated"] is False and d.clicks == []
    assert out["point_tag"].startswith("[POINT:0.2000,0.1250:Buy")
    assert out["rect_tag"].startswith("[RECT:0.1000,0.1000,0.2000,0.0500:")
    assert "[" not in out["label"] and ":" not in out["label"]


def test_click_gated_verified_and_audited():
    d, journal = FakeDriver(), []
    pointed = point_at_ref(d, "ref:e3")
    out = click_ref_gated(d, "ref:e3", pointed_box=pointed["box"],
                          journal=journal.append)
    assert out["ok"] and out["verified"] and d.clicks == [(200.0, 100.0)]
    assert "title" in out["verification"] and journal[-1]["ok"] is True


def test_moved_target_refused_not_chased():
    d = FakeDriver()
    out = click_ref_gated(d, "ref:e3",
                          pointed_box={"center_x": 10.0, "center_y": 10.0})
    assert out["refused"] and out["code"] == "stale_target"
    assert d.clicks == []


def test_out_of_bounds_refused_never_clamped():
    box = {"x": 990.0, "y": 0.0, "width": 40.0, "height": 40.0,
           "center_x": 1010.0, "center_y": 20.0}
    d = FakeDriver(box=box)
    out = click_ref_gated(d, "ref:e3")
    assert out["code"] == "out_of_bounds" and d.clicks == []


def test_degraded_owner_stop_and_wall_refuse():
    for kw, code in (({"degraded": True}, "degraded"),
                     ({"owner_stop": True}, "owner_stop")):
        d = FakeDriver()
        assert click_ref_gated(d, "ref:e3", **kw)["code"] == code
        assert d.clicks == []
    d = FakeDriver(wall="login_wall")
    assert click_ref_gated(d, "ref:e3")["code"] == "login_wall"
    assert d.clicks == []


def test_no_change_named_unverified_not_fake_green():
    d = FakeDriver(change=False)
    out = click_ref_gated(d, "ref:e3")
    assert out["ok"] and out["verified"] is False
    assert "no observable change" in out["verification"]


def test_garbage_named_by_field_never_echoed():
    d = FakeDriver()
    for call in (lambda: point_at_ref(d, ""),
                 lambda: point_at_ref(d, "ref:e3", label=3),
                 lambda: point_at_ref(d, "ref:e3", viewport="big"),
                 lambda: click_ref_gated(d, "ref:e3",
                                         pointed_box={"center_x": "x"})):
        with pytest.raises(DomClickyError) as exc:
            call()
        assert exc.value.code == "bad_input"


def test_webnav_steps_point_and_clicky_parse():
    steps = parse_webnav_steps(
        ["observe", "point", "ref:e3", "clicky", "ref:e3"])
    assert steps == [{"action": "observe"},
                     {"action": "point", "target": "ref:e3"},
                     {"action": "clicky_click", "target": "ref:e3"}]
