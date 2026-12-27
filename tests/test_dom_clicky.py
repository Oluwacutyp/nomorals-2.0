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


# -- a11y grounding -------------------------------------------------------

from nomorals.browser.dom_clicky import (  # noqa: E402
    click_a11y_gated, ground_a11y, point_at_a11y, snap_point_to_a11y)


def _node(role, name, ref, disabled=False, children=None):
    return {"role": role, "name": name, "ref": ref,
            "disabled": disabled, "children": children or []}


class A11yDriver(FakeDriver):
    def __init__(self, nodes, boxes, **kw):
        super().__init__(**kw)
        self._nodes, self._boxes = nodes, boxes

    def observe(self):
        self.observes += 1
        return {"text": f"page {self.title}", "wall": self.wall,
                "nodes": self._nodes}

    def box_for_ref(self, ref):
        if ref not in self._boxes:
            raise ValueError("unknown ref")
        return dict(self._boxes[ref])


_BOX = {"x": 100.0, "y": 80.0, "width": 200.0, "height": 40.0,
        "center_x": 200.0, "center_y": 100.0, "visible": True}


def test_ground_exact_name_not_substring_trap():
    nodes = [_node("button", "Save draft", "e1"),
             _node("button", "Unsaved", "e2")]
    out = ground_a11y(nodes, "Save", role="button")
    assert out["code"] == "not_found" and out["near_misses"] == 2
    ok = ground_a11y(nodes, " save   DRAFT ", role="button")
    assert ok["ok"] and ok["node"]["ref"] == "ref:e1"


def test_ground_ambiguous_refused_never_first():
    nodes = [_node("button", "Delete", "e1"),
             _node("button", "Delete", "e2"),
             _node("link", "Delete", "e3")]
    out = ground_a11y(nodes, "Delete", role="button")
    assert out["code"] == "ambiguous" and out["candidate_count"] == 2
    assert [c["ref"] for c in out["candidates"]] == ["ref:e1", "ref:e2"]


def test_ground_disabled_and_no_ref_refused():
    assert ground_a11y([_node("button", "Pay", "e1", disabled=True)],
                       "Pay")["code"] == "disabled"
    assert ground_a11y([_node("button", "Pay", "")],
                       "Pay")["code"] == "no_ref"


def test_point_at_a11y_snaps_box_no_actuation():
    d = A11yDriver([_node("button", "Buy", "e3")], {"ref:e3": _BOX})
    out = point_at_a11y(d, "Buy", role="button")
    assert out["ok"] and out["actuated"] is False and d.clicks == []
    assert out["grounding"]["match"] == "exact"
    assert out["point_tag"].startswith("[POINT:0.2000,0.1250:")


def test_click_a11y_gated_and_ambiguous_actuates_nothing():
    d = A11yDriver([_node("button", "Buy", "e3")], {"ref:e3": _BOX})
    out = click_a11y_gated(d, "Buy", role="button")
    assert out["ok"] and out["verified"] and d.clicks == [(200.0, 100.0)]
    dup = A11yDriver([_node("button", "Buy", "e3"),
                      _node("button", "Buy", "e4")],
                     {"ref:e3": _BOX, "ref:e4": _BOX})
    out = click_a11y_gated(dup, "Buy", role="button")
    assert out["code"] == "ambiguous" and dup.clicks == []


def test_hidden_grounded_refused():
    box = {**_BOX, "visible": False}
    d = A11yDriver([_node("button", "Buy", "e3")], {"ref:e3": box})
    assert point_at_a11y(d, "Buy")["code"] == "hidden"
    assert click_a11y_gated(d, "Buy")["code"] == "hidden"
    assert d.clicks == []


def test_snap_smallest_containing_and_no_snap():
    big = {"x": 0.0, "y": 0.0, "width": 500.0, "height": 300.0,
           "center_x": 250.0, "center_y": 150.0, "visible": True}
    d = A11yDriver([_node("generic", "Panel", "e1"),
                    _node("button", "Buy", "e3")],
                   {"ref:e1": big, "ref:e3": _BOX})
    out = snap_point_to_a11y(d, 200, 100)
    assert out["ok"] and out["snap"] == "containing"
    assert out["node"]["ref"] == "ref:e3" and d.clicks == []
    far = snap_point_to_a11y(d, 990, 790)
    assert far["code"] == "no_snap" and far["actuated"] is False


def test_snap_disabled_not_skipped_to_neighbour():
    d = A11yDriver([_node("button", "Pay", "e3", disabled=True)],
                   {"ref:e3": _BOX})
    out = snap_point_to_a11y(d, 200, 100)
    assert out["code"] == "disabled" and d.clicks == []


def test_ground_garbage_bad_input():
    for call in (lambda: ground_a11y([], ""),
                 lambda: ground_a11y("nope", "Buy"),
                 lambda: ground_a11y([], "Buy", role=3),
                 lambda: snap_point_to_a11y(A11yDriver([], {}), "x", 1)):
        with pytest.raises(DomClickyError) as exc:
            call()
        assert exc.value.code == "bad_input"


def test_webnav_ground_snap_clicky_a11y_parse():
    steps = parse_webnav_steps(
        ["ground", "button", "Buy", "now", "snap", "200", "100",
         "clicky-a11y", "button", "Buy", "now"])
    assert steps == [{"action": "ground", "role": "button",
                      "name": "Buy now"},
                     {"action": "snap", "x": 200.0, "y": 100.0},
                     {"action": "clicky_a11y", "role": "button",
                      "name": "Buy now"}]
    bad = parse_webnav_steps(["snap", "left", "100"])
    assert bad[0]["action"] == "unknown"


def test_multi_agent_points_coexist_and_claim_refused():
    from nomorals.browser.dom_clicky import PointClaims, point_at_ref_as
    d, claims = FakeDriver(), PointClaims(ttl_s=60)
    a = point_at_ref_as(d, "ref:e3", "merlin", claims, now=100.0)
    assert a["ok"] and a["agent"] == "merlin" and d.clicks == []
    b = point_at_ref_as(d, "ref:e3", "vrede", claims, now=101.0)
    assert b["code"] == "point_claimed" and b["holder"] == "merlin"
    assert b["actuated"] is False and d.clicks == []
    # a different ref coexists in vrede's own slot, merlin's stands
    claims.point("vrede", {"ref": "ref:e9", "point_tag": "[POINT:0,0]"},
                 now=102.0)
    listing = claims.list(now=103.0)
    assert [(p["agent"], p["ref"]) for p in listing["points"]] == [
        ("merlin", "ref:e3"), ("vrede", "ref:e9")]


def test_handoff_holder_only_and_release():
    from nomorals.browser.dom_clicky import PointClaims
    claims = PointClaims(ttl_s=60)
    claims.point("merlin", {"ref": "ref:e3"}, now=0.0)
    assert claims.handoff("vrede", "anu", "ref:e3",
                          now=1.0)["code"] == "not_holder"
    out = claims.handoff("merlin", "anu", "ref:e3", now=2.0)
    assert out["ok"] and out["agent"] == "anu"
    assert out["handed_off_from"] == "merlin"
    assert claims.release("merlin", "ref:e3",
                          now=3.0)["code"] == "not_holder"
    assert claims.release("anu", "ref:e3", now=3.0)["ok"]
    assert claims.list(now=3.0)["points"] == []


def test_stale_claim_expires_named_never_stolen_silently():
    from nomorals.browser.dom_clicky import PointClaims
    claims = PointClaims(ttl_s=10)
    claims.point("merlin", {"ref": "ref:e3"}, now=0.0)
    stale = claims.handoff("merlin", "anu", "ref:e3", now=11.0)
    assert stale["code"] == "stale_claim"
    out = claims.point("vrede", {"ref": "ref:e3"}, now=12.0)
    assert out["ok"] and out["agent"] == "vrede"


def test_point_claims_garbage_bad_input_no_echo():
    from nomorals.browser.dom_clicky import PointClaims
    for call in (lambda: PointClaims(ttl_s=0),
                 lambda: PointClaims().point("bad agent!", {"ref": "r"}),
                 lambda: PointClaims().point("merlin", "nope"),
                 lambda: PointClaims().handoff("merlin", "", "ref:e3")):
        with pytest.raises(DomClickyError) as exc:
            call()
        assert exc.value.code == "bad_input"
        assert "bad agent" not in str(exc.value)


def test_webnav_multi_agent_parse():
    steps = parse_webnav_steps(
        ["point-as", "merlin", "ref:e3", "points",
         "handoff", "merlin", "anu", "ref:e3",
         "release-point", "anu", "ref:e3"])
    assert steps == [
        {"action": "point_as", "agent": "merlin", "target": "ref:e3"},
        {"action": "points"},
        {"action": "handoff", "agent": "merlin", "to_agent": "anu",
         "target": "ref:e3"},
        {"action": "release_point", "agent": "anu",
         "target": "ref:e3"}]


# -- residuals: occlusion / identity / layout / voice ---------------------

from nomorals.browser.dom_clicky import (  # noqa: E402
    execute_voice_command, parse_voice_command)


class GuardedDriver(A11yDriver):
    def __init__(self, *a, hit=None, identity=None, epoch=1, dpr=2.0, **kw):
        super().__init__(*a, **kw)
        self._hit, self._identity = hit, identity
        self.layout_epoch, self.device_pixel_ratio = epoch, dpr

    def hit_test(self, x, y):
        return self._hit

    def identity_for_ref(self, ref):
        return dict(self._identity) if self._identity else None


def _guarded(**kw):
    nodes = [_node("button", "Buy now", "e3")]
    return GuardedDriver(nodes, {"ref:e3": dict(_BOX)},
                         identity={"role": "button", "name": "Buy now"},
                         **kw)


def test_occluded_centre_refused_never_clicked_through():
    d = _guarded(hit={"ref": "ref:overlay", "occluded": True})
    out = click_ref_gated(d, "ref:e3")
    assert out["code"] == "occluded" and d.clicks == []
    d2 = _guarded(hit={"ref": "ref:e3"})
    assert click_ref_gated(d2, "ref:e3")["ok"] and d2.clicks


def test_identity_changed_same_box_refused():
    d = _guarded(hit="ref:e3")
    pointed = point_at_ref(d, "ref:e3")
    assert pointed["identity"]["name"] == "buy now"
    d._identity = {"role": "button", "name": "Delete everything"}
    out = click_ref_gated(d, "ref:e3", pointed_box=pointed["box"],
                          pointed_identity=pointed["identity"],
                          pointed_layout=pointed["layout"])
    assert out["code"] == "identity_changed" and d.clicks == []


def test_stale_layout_epoch_and_dpr_refused():
    for mutate in (lambda d: setattr(d, "layout_epoch", 2),
                   lambda d: setattr(d, "device_pixel_ratio", 1.0)):
        d = _guarded(hit="ref:e3")
        pointed = point_at_ref(d, "ref:e3")
        mutate(d)
        out = click_ref_gated(d, "ref:e3",
                              pointed_identity=pointed["identity"],
                              pointed_layout=pointed["layout"])
        assert out["code"] == "stale_layout" and d.clicks == []


def test_voice_point_actuates_nothing_click_is_gated():
    d = _guarded(hit="ref:e3")
    out = execute_voice_command(d, "point at button Buy now")
    assert out["ok"] and out["actuated"] is False and d.clicks == []
    out = execute_voice_command(d, "click button Buy now")
    assert out["ok"] and out["actuated"] is True and d.clicks
    assert parse_voice_command("where is ref e3")["intent"] == "point"
    assert parse_voice_command("tap ref:e3")["intent"] == "click"


def test_voice_garbage_and_pronouns_refused_no_echo():
    for bad in ("click it", "buy now", "click", "", 3,
                "point at the"):
        with pytest.raises(DomClickyError) as exc:
            parse_voice_command(bad)
        assert exc.value.code == "bad_input"
        assert "Buy" not in str(exc.value)


def test_webnav_voice_step_parse():
    steps = parse_webnav_steps(
        ["observe", "voice", "point", "at", "button", "Buy", "now"])
    assert steps[-1] == {"action": "voice",
                         "utterance": "point at button Buy now"}


# -- driver hooks contract -------------------------------------------------

def test_hit_hook_receives_ref_and_two_arg_hook_still_works():
    seen = []

    class ThreeArg(_guarded().__class__):
        def hit_test(self, x, y, ref=""):
            seen.append(ref)
            return {"ref": ref, "occluded": False}

    nodes = [_node("button", "Buy now", "e3")]
    d = ThreeArg(nodes, {"ref:e3": dict(_BOX)},
                 identity={"role": "button", "name": "Buy now"})
    assert click_ref_gated(d, "ref:e3")["ok"] and seen == ["ref:e3"]
    # GuardedDriver's two-arg hit_test keeps working (existing tests).
    assert click_ref_gated(_guarded(hit="ref:e3"), "ref:e3")["ok"]


def test_identity_frame_only_compared_when_pointed():
    d = _guarded(hit="ref:e3")
    d._identity = {"role": "button", "name": "Buy now",
                   "frame": ["iframe#pay"]}
    # click_a11y-style pointed identity carries no frame: the
    # grounded role/name is the identity, frame is not invented.
    out = click_ref_gated(
        d, "ref:e3",
        pointed_identity={"role": "button", "name": "Buy now"})
    assert out["ok"] and d.clicks
    d2 = _guarded(hit="ref:e3")
    d2._identity = {"role": "button", "name": "Buy now",
                    "frame": ["iframe#other"]}
    out = click_ref_gated(
        d2, "ref:e3",
        pointed_identity={"role": "button", "name": "Buy now",
                          "frame": ["iframe#pay"]})
    assert out["code"] == "identity_changed" and d2.clicks == []


def test_voice_click_carries_pointed_identity():
    d = _guarded(hit="ref:e3")
    pointed = execute_voice_command(d, "point at ref e3")
    assert pointed["ok"] and pointed["identity"]["name"] == "buy now"
    d._identity = {"role": "button", "name": "Delete everything"}
    out = execute_voice_command(d, "click ref e3", pointed=pointed)
    assert out["code"] == "identity_changed" and d.clicks == []
    # A pointed record for a different ref carries nothing.
    d2 = _guarded(hit="ref:e3")
    out = execute_voice_command(
        d2, "click ref e3", pointed={**pointed, "ref": "ref:e9"})
    assert out["ok"] and d2.clicks
