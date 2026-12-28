"""The Clicky screen-driving join, proved: screenshot → overlay →
[POINT] → gated click.

Unit half (no display): the overlay PNG rung composites a real
background, the [CLICK:...] tag family parses as an actuation verb
that never reaches the board, and the click glue refuses
out-of-bounds coordinates, unknown screens, and closed gates
without ever calling the driver.

Live half (real Xvfb + real bridge, no mocks): a real Tk app is
launched, perceived, pointed at, clicked, and verified by its
retitled window — and the same click refuses with takeover active
and with a degraded brain, the pointer unmoved in both cases.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.computer import provision  # noqa: E402
from nomorals.computer.screen_join import (  # noqa: E402
    click_point,
    drive_click,
    open_app,
    screenshot_to_overlay,
    windows_live_preflight,
)
from nomorals.computer.service import ComputerService  # noqa: E402
from nomorals.computer.sessions import SessionManager  # noqa: E402
from nomorals.visuals.render import render_png  # noqa: E402
from nomorals.visuals.spec import SceneSpecError  # noqa: E402
from nomorals.visuals.tags import (  # noqa: E402
    parse_tags,
    tags_to_annotations,
)

FIXTURE_APP = '''
import tkinter as tk

root = tk.Tk()
root.title("JoinPad")
root.geometry("420x200+120+90")
entry = tk.Entry(root, width=40)
entry.place(x=20, y=15, width=380, height=30)


def apply():
    text = entry.get()
    if text:
        root.title(text)


tk.Button(root, text="Apply", command=apply).place(
    x=160, y=120, width=100, height=30)
entry.focus_force()
root.mainloop()
'''


def _solid_png(path: Path, size: tuple[int, int],
               colour: tuple[int, int, int]) -> Path:
    from PIL import Image

    Image.new("RGB", size, colour).save(path, format="PNG")
    return path


# ------------------------------------------------------------ overlay rung


class TestOverlayBackground:
    def test_background_is_the_picture_not_the_canvas(self, tmp_path):
        shot = _solid_png(tmp_path / "shot.png", (200, 100), (200, 30, 30))
        out = render_png(
            {"kind": "overlay", "title": "",
             "background": str(shot),
             "annotations": [
                 {"kind": "rect", "x": 0.5, "y": 0.5,
                  "w": 0.2, "h": 0.2, "text": "win"}]},
            tmp_path / "overlay.png", size=(200, 100))
        from PIL import Image

        image = Image.open(out)
        assert image.size == (200, 100)
        # Far from the rect: the screenshot's own red, not the
        # neutral canvas (#101018) and not the grid.
        assert image.getpixel((5, 5)) == (200, 30, 30)
        # On the rect's border: the annotation blue drew over it.
        assert image.getpixel((80, 40)) == (0x38, 0xBD, 0xF8)

    def test_background_resized_to_the_render_size(self, tmp_path):
        shot = _solid_png(tmp_path / "shot.png", (100, 50), (10, 200, 10))
        out = render_png(
            {"kind": "overlay", "title": "",
             "background": str(shot),
             "annotations": [{"kind": "cursor", "x": 0.5, "y": 0.5}]},
            tmp_path / "overlay.png", size=(200, 100))
        from PIL import Image

        assert Image.open(out).size == (200, 100)

    def test_unreadable_background_is_an_error_not_a_blank(self, tmp_path):
        with pytest.raises(SceneSpecError, match="background"):
            render_png(
                {"kind": "overlay", "title": "",
                 "background": str(tmp_path / "no-such-shot.png"),
                 "annotations": [{"kind": "cursor", "x": 0.5, "y": 0.5}]},
                tmp_path / "overlay.png", size=(200, 100))

    def test_no_background_still_draws_the_neutral_canvas(self, tmp_path):
        out = render_png(
            {"kind": "overlay", "title": "",
             "annotations": [{"kind": "cursor", "x": 0.5, "y": 0.5}]},
            tmp_path / "overlay.png", size=(200, 100))
        from PIL import Image

        assert Image.open(out).getpixel((5, 5)) == (0x10, 0x10, 0x18)


# -------------------------------------------------------------- [CLICK] tags


class TestClickTags:
    def test_click_tag_parses_like_a_point_but_is_a_click(self):
        parsed = parse_tags(
            "press [CLICK:640,360:Apply] now", width=1280, height=720)
        assert len(parsed.tags) == 1
        tag = parsed.tags[0]
        assert tag.kind == "click"
        assert tag.x == pytest.approx(0.5)
        assert tag.y == pytest.approx(0.5)
        assert tag.label == "Apply"
        assert tag.screen == 1
        assert "[CLICK:" not in parsed.text

    def test_click_tag_screen_suffix(self):
        # screen_count bounds the suffix, as with [POINT]: an
        # out-of-range screen falls back to screen 1.
        parsed = parse_tags("[CLICK:0.25,0.75:OK:screen2]",
                            screen_count=2)
        assert parsed.tags[0].screen == 2
        assert parse_tags("[CLICK:0.25,0.75:OK:screen2]").tags[0].screen == 1

    def test_click_tag_never_becomes_an_annotation(self):
        parsed = parse_tags(
            "[POINT:0.1,0.2:here] [CLICK:0.3,0.4:Apply]")
        annotations = tags_to_annotations(parsed.tags)
        assert len(annotations) == 1
        assert annotations[0]["kind"] == "cursor"
        assert annotations[0]["text"] == "here"

    def test_click_only_text_places_nothing_and_flies_nowhere(self,
                                                              tmp_path,
                                                              monkeypatch):
        from types import SimpleNamespace as _NS

        from nomorals.tools.registry import ToolRegistry

        monkeypatch.setenv("NM_HOME", str(tmp_path / "nmhome"))
        reg = ToolRegistry(context=_NS(settings=None), enforce=False)
        reg.register_builtins()
        out = reg._tools["scene_interact"].fn(
            action="tag", text="do it [CLICK:0.3,0.4:Apply]")
        assert out["ok"] is True
        assert out["placed"] == []
        assert out["flight"] == []
        assert out["click_tags"] == [
            {"x": 0.3, "y": 0.4, "label": "Apply", "screen": 1}]
        assert "intents only" in out["click_note"]
        listed = reg._tools["scene_interact"].fn(action="list")
        assert listed["annotations"] == []

    def test_tag_action_reports_click_intent_beside_the_point(self,
                                                              tmp_path,
                                                              monkeypatch):
        from types import SimpleNamespace as _NS

        from nomorals.tools.registry import ToolRegistry

        monkeypatch.setenv("NM_HOME", str(tmp_path / "nmhome"))
        reg = ToolRegistry(context=_NS(settings=None), enforce=False)
        reg.register_builtins()
        out = reg._tools["scene_interact"].fn(
            action="tag",
            text="[POINT:0.1,0.2:here] then [CLICK:0.3,0.4:Apply]")
        assert len(out["placed"]) == 1
        assert len(out["click_tags"]) == 1
        assert out["flight"]


# ------------------------------------------------------- fake-service glue


class _FakeManager:
    """A session manager stand-in: records driver calls, never moves."""

    def __init__(self, home: Path, gate: list[str] | None = None):
        self.root = home / "computer"
        self.root.mkdir(parents=True, exist_ok=True)
        self._gate = list(gate or [])
        self.calls: list[tuple[str, dict]] = []
        self.journaled: list[tuple[str, str, dict]] = []

    def resolve(self, session_id: str = ""):
        return SimpleNamespace(id="sess-1", display=":99")

    def gate_reasons(self, rec):
        return list(self._gate)

    def act(self, rec, method, params=None):
        self.calls.append((method, dict(params or {})))
        params = params or {}
        return {"x": params.get("x", 0), "y": params.get("y", 0)}

    def journal(self, event, session_id="", **detail):
        self.journaled.append((event, session_id, detail))


class _FakeService:
    def __init__(self, tmp_path: Path, gate: list[str] | None = None,
                 after_pointer: tuple[int, int] | None = None):
        self.manager = _FakeManager(tmp_path, gate)
        self._before_png = _solid_png(
            tmp_path / "before.png", (128, 64), (10, 10, 10))
        self._after_png = _solid_png(
            tmp_path / "after.png", (128, 64), (90, 10, 10))
        self._after_pointer = after_pointer

    def availability(self):
        return {"available": True, "profile": "linux",
                "reason": "fake display answers"}

    def perceive(self, session_id=""):
        if self._after_pointer is not None and getattr(
                self, "_clicked", False):
            png = self._after_png
            pointer = {"x": self._after_pointer[0],
                       "y": self._after_pointer[1]}
        else:
            png = self._before_png
            pointer = {"x": 0, "y": 0}
        raw = png.read_bytes()
        return {"ok": True, "session": "sess-1", "width": 128,
                "height": 64, "frame_path": str(png),
                "frame_hash": hashlib.sha256(raw).hexdigest(),
                "windows": [], "focused_id": 0, "pointer": pointer}

    def mark_clicked(self):
        self._clicked = True


class TestClickGlueRefusals:
    def test_out_of_bounds_refuses_and_never_calls_the_driver(
            self, tmp_path):
        svc = _FakeService(tmp_path)
        out = click_point(svc, "sess-1", x=1.5, y=0.5, label="off-screen")
        assert out["ok"] is False
        assert out["refused"] is True
        assert "outside the frame" in out["error"]
        assert svc.manager.calls == []

    def test_unknown_screen_refuses_and_never_calls_the_driver(
            self, tmp_path):
        svc = _FakeService(tmp_path)
        out = click_point(svc, "sess-1", x=0.5, y=0.5, screen=2)
        assert out["ok"] is False
        assert "screen 2 does not exist" in out["error"]
        assert svc.manager.calls == []

    def test_closed_gate_refuses_in_words_and_never_calls_the_driver(
            self, tmp_path):
        svc = _FakeService(
            tmp_path, gate=["the owner has taken over this desktop"])
        out = click_point(svc, "sess-1", x=0.5, y=0.5, label="Apply")
        assert out["ok"] is False
        assert "taken over" in out["error"]
        assert svc.manager.calls == []
        assert any(event == "screen_click_refused"
                   for event, _, _ in svc.manager.journaled)

    def test_bad_expectation_is_a_refusal_not_a_click(self, tmp_path):
        svc = _FakeService(tmp_path)
        out = click_point(svc, "sess-1", x=0.5, y=0.5,
                          expect="bogus:thing")
        assert out["ok"] is False
        assert "expect" in out["error"]
        assert svc.manager.calls == []

    def test_good_click_calls_the_driver_at_frame_pixels_and_verifies(
            self, tmp_path):
        svc = _FakeService(tmp_path, after_pointer=(64, 32))
        # The fake's after-perception only appears once a click ran.
        real_act = svc.manager.act

        def _act(rec, method, params=None):
            svc.mark_clicked()
            return real_act(rec, method, params)

        svc.manager.act = _act
        out = click_point(svc, "sess-1", x=0.5, y=0.5, label="Apply")
        assert out["ok"] is True, out
        assert out["px"] == 64 and out["py"] == 32
        assert svc.manager.calls == [
            ("mouse_click", {"x": 64, "y": 32, "button": "left",
                             "clicks": 1})]
        assert out["verified"] is True
        assert "pointer is at 64,32" in out["verification"]
        audit = out["audit"]
        assert audit["display"] == ":99"
        assert audit["session"] == "sess-1"
        assert audit["label"] == "Apply"
        assert audit["verified"] is True
        assert any(event == "screen_click"
                   for event, _, _ in svc.manager.journaled)


class TestPointedFrameStaleTarget:
    """Windows/live stale-target: point frame vs fresh desktop."""

    _WIN = {"id": 1, "title": "App", "x": 0, "y": 0, "width": 128,
            "height": 64, "focused": True, "pid": 10}

    def _svc(self, tmp_path, windows=None, width=128, height=64,
             focused=1):
        svc = _FakeService(tmp_path)
        wins = [dict(self._WIN)] if windows is None else windows

        def perceive(session_id=""):
            return {"ok": True, "session": "sess-1", "width": width,
                    "height": height,
                    "frame_path": str(svc._before_png),
                    "frame_hash": "a" * 64, "windows": list(wins),
                    "focused_id": focused,
                    "pointer": {"x": 64, "y": 32}}

        svc.perceive = perceive
        return svc

    def test_overlay_pointed_frame_hashes_titles(self, tmp_path):
        svc = self._svc(tmp_path, windows=[
            dict(self._WIN, title="Secret Title")])
        overlay = screenshot_to_overlay(svc)
        assert isinstance(overlay["pointed_frame"], dict)
        assert "Secret Title" not in str(overlay["pointed_frame"])

    def test_identical_frame_clicks_moved_frame_refuses(
            self, tmp_path):
        overlay = screenshot_to_overlay(self._svc(tmp_path))
        pointed = overlay["pointed_frame"]
        svc = self._svc(tmp_path)
        out = click_point(svc, "sess-1", x=0.5, y=0.5,
                          pointed_frame=pointed, pointed_window_id=1)
        assert out["ok"] is True, out
        moved = self._svc(tmp_path, windows=[
            dict(self._WIN, x=10, width=100)])
        out = click_point(moved, "sess-1", x=0.5, y=0.5,
                          pointed_frame=pointed)
        assert out["code"] == "stale_target"
        assert moved.manager.calls == []

    def test_resize_is_stale_layout_and_cover_is_occluded(
            self, tmp_path):
        overlay = screenshot_to_overlay(self._svc(tmp_path))
        pointed = overlay["pointed_frame"]
        big = self._svc(tmp_path, width=256, height=128)
        out = click_point(big, "sess-1", x=0.5, y=0.5,
                          pointed_frame=pointed)
        assert out["code"] == "stale_layout"
        assert big.manager.calls == []
        cover = dict(self._WIN, id=2, title="Cover", pid=11)
        svc = self._svc(tmp_path, windows=[cover, dict(self._WIN)],
                        focused=2)
        out = click_point(svc, "sess-1", x=0.5, y=0.5,
                          pointed_window_id=1)
        assert out["code"] == "occluded"
        assert svc.manager.calls == []

    def test_garbage_is_bad_input_never_echoed(self, tmp_path):
        for kwargs in ({"x": True, "y": 0.5},
                       {"x": "0.5", "y": 0.5},
                       {"x": 0.5, "y": 0.5, "screen": "SECRET"},
                       {"x": 0.5, "y": 0.5, "button": "SECRET"},
                       {"x": 0.5, "y": 0.5, "clicks": 999},
                       {"x": 0.5, "y": 0.5, "expect": "bogus:SECRET"},
                       {"x": 0.5, "y": 0.5,
                        "pointed_frame": {"x": "SECRET"}}):
            svc = self._svc(tmp_path)
            out = click_point(svc, "sess-1", **kwargs)
            assert out["code"] == "bad_input", out
            assert "SECRET" not in str(out)
            assert svc.manager.calls == []


class TestWindowsLiveExactBuild:
    """Operator exact-head: preflight/overlay/click build demand."""

    _A = "a" * 40
    _B = "b" * 40

    def _svc(self, tmp_path, build=_A):
        svc = TestPointedFrameStaleTarget()._svc(tmp_path)
        if build is not None:
            svc.build_sha = build
        return svc

    def test_preflight_ready_mismatch_unconfigured(self, tmp_path):
        svc = self._svc(tmp_path)
        out = windows_live_preflight(
            svc, "sess-1", expected_build_sha=self._A, env={})
        assert out["ready"] is True and out["actuated"] is False
        assert out["build_sha_match"] is True
        assert svc.manager.calls == []
        out = windows_live_preflight(
            svc, "sess-1", expected_build_sha=self._B, env={})
        assert out["ready"] is False
        assert out["code"] == "build_sha_mismatch"
        bare = self._svc(tmp_path, build=None)
        out = windows_live_preflight(
            bare, "sess-1", expected_build_sha=self._A, env={})
        assert out["code"] == "build_sha_unconfigured"

    def test_overlay_and_click_refuse_wrong_head_pre_act(
            self, tmp_path):
        svc = self._svc(tmp_path)
        overlay = screenshot_to_overlay(
            svc, expected_build_sha=self._A, env={})
        assert overlay["ok"] is True
        assert overlay["build_sha"] == self._A
        svc = self._svc(tmp_path)
        out = screenshot_to_overlay(
            svc, expected_build_sha=self._B, env={})
        assert out["code"] == "build_sha_mismatch"
        svc = self._svc(tmp_path)
        out = click_point(svc, "sess-1", x=0.5, y=0.5,
                          expected_build_sha=self._B, env={})
        assert out["code"] == "build_sha_mismatch"
        assert svc.manager.calls == []
        svc = self._svc(tmp_path)
        out = click_point(svc, "sess-1", x=0.5, y=0.5,
                          expected_build_sha=self._A, env={})
        assert out["ok"] is True, out
        assert out["audit"]["build_sha"] == self._A

    def test_prefix_demand_and_prefix_stamp_never_ready(
            self, tmp_path):
        svc = self._svc(tmp_path)
        out = windows_live_preflight(
            svc, "sess-1", expected_build_sha=self._A[:8], env={})
        assert out["code"] == "bad_input"
        assert out["ready"] is False
        assert out["actuated"] is False
        assert out["live_allowed"] is False
        assert out["green"] is False
        assert svc.manager.calls == []
        svc = self._svc(tmp_path, build=self._A[:8])
        out = windows_live_preflight(
            svc, "sess-1", expected_build_sha=self._A, env={})
        assert out["code"] == "build_sha_mismatch"
        assert out["ready"] is False
        assert out["live_allowed"] is False
        assert out["green"] is False
        svc = self._svc(tmp_path)
        out = screenshot_to_overlay(
            svc, expected_build_sha=self._A[:8], env={})
        assert out["code"] == "bad_input"
        svc = self._svc(tmp_path)
        out = click_point(
            svc, "sess-1", x=0.5, y=0.5,
            expected_build_sha=self._A[:8], env={})
        assert out["code"] == "bad_input"
        assert svc.manager.calls == []

    def test_garbage_secret_expected_bad_input_no_echo(
            self, tmp_path):
        for verb in ("preflight", "overlay", "click"):
            svc = self._svc(tmp_path)
            if verb == "preflight":
                out = windows_live_preflight(
                    svc, "sess-1",
                    expected_build_sha="ghp_SECRET", env={})
            elif verb == "overlay":
                out = screenshot_to_overlay(
                    svc, expected_build_sha="ghp_SECRET", env={})
            else:
                out = click_point(
                    svc, "sess-1", x=0.5, y=0.5,
                    expected_build_sha="ghp_SECRET", env={})
            assert out["code"] == "bad_input", out
            assert "SECRET" not in str(out)
            assert svc.manager.calls == []

    def test_preflight_no_demand_never_ready_without_exact(
            self, tmp_path):
        # Ready proves an exact head even with no demand.
        svc = self._svc(tmp_path)
        out = windows_live_preflight(svc, "sess-1", env={})
        assert out["ready"] is True and out["actuated"] is False
        assert out["live_allowed"] is False
        assert out["green"] is False
        for build, env, named in (
                (self._A[:8], {}, "bad_input: build_identity"),
                (None, {}, "build_sha_unconfigured"),
                ("1.2.3", {}, "bad_input: service.build_sha"),
                ("ghp_SECRET", {"NM_BUILD_SHA": self._A},
                 "bad_input: service.build_sha")):
            svc = self._svc(tmp_path, build=build)
            out = windows_live_preflight(svc, "sess-1", env=env)
            assert out["ready"] is False, out
            assert named in out["errors"], out
            assert "SECRET" not in str(out)
            assert out["live_allowed"] is False
            assert out["green"] is False
            assert svc.manager.calls == []

    def test_no_demand_owed_and_claimed_live_named(self, tmp_path):
        svc = self._svc(tmp_path)
        out = windows_live_preflight(svc, "sess-1", env={})
        assert out["ready"] is True and out["actuated"] is False
        assert out["owed"] == ["exact_build_sha_demand_owed"]
        out = windows_live_preflight(
            svc, "sess-1", expected_build_sha=self._A, env={})
        assert out["ready"] is True and out["owed"] == []
        bare = self._svc(tmp_path, build=None)
        out = windows_live_preflight(bare, "sess-1", env={})
        assert out["ready"] is False
        assert "build_sha_unconfigured_owed" in out["owed"]
        svc = self._svc(tmp_path)
        svc.live_allowed = True
        svc.green = "true"
        svc.ready = 1
        out = windows_live_preflight(
            svc, "sess-1", expected_build_sha=self._A, env={})
        assert out["ready"] is False
        assert "dom_claimed_live_unproven" in out["errors"]
        assert out["live_allowed"] is False
        assert out["green"] is False
        assert svc.manager.calls == []
        # Nested/truthy claims count too: buried is still a claim.
        for attrs in ({"claim": {"green": True}},
                      {"meta": {"nested": {"live_proven": 1}}},
                      {"status": {"live_allowed": "yes"}},
                      {"claims": [{"ready": True}]},
                      {"green": "on"}, {"ready": "on"},
                      {"claims2": [{"ready": True}]},
                      {"green": "green"}, {"live": "live"},
                      {"ready": "ready"},
                      {"live_proven": "complete"},
                      {"exact_ci_complete": True},
                      {"meta": {"exact_ci_complete": True}},
                      {"meta": {"green": "green"}},
                      {"ci_green": True}, {"passed": True},
                      {"success": True}, {"verified": True},
                      {"complete": True}, {"ok": True},
                      {"done": True}, {"live_ready": True},
                      {"green": "passed"}, {"green": "ok"},
                      {"green": "y"}, {"green": "enabled"},
                      {"meta": {"live-proven": True}},
                      {"meta": {"exact-ci-complete": True}},
                      {"meta": {"live allowed": True}},
                      {"meta": {"a": {"b": {"c": {"d": {
                          "e": {"green": True}}}}}}},
                      {"meta": {("green", True)}},
                      {"meta": [("green", True)]},
                      {"ciGreen": True}, {"liveProven": True},
                      {"exactCiComplete": True}, {"isGreen": True},
                      {"allPassed": True}, {"checksPassed": True},
                      {"ciPassed": True}, {"buildGreen": True},
                      {"is_live": True}, {"liveNow": True},
                      {"shipReady": True}, {"deployReady": True},
                      {"green": "t"}, {"green": "\u2713"},
                      {"green": "\u2714"}, {"green": "passed!"},
                      {"green": b"true"}, {"green": "affirmative"},
                      {"meta": {"ciGreen": True}},
                      {"meta": {("ciGreen", True)}},
                      {"meta": [{"liveProven": True}]},
                      {"meta": {b"green": True}},
                      {"meta": {b"live": True}},
                      {"meta": {"ci_green_status": True}},
                      {"meta": {"is_ci_green": True}},
                      {"meta": {"green_ci": True}},
                      {"meta": {"all_checks_green": True}},
                      {"meta": {"checks_green": True}},
                      {"meta": {"build_passed": True}},
                      {"meta": {"merge_ready": True}},
                      {"meta": {"release_ready": True}},
                      {"meta": {"production_ready": True}},
                      {"green": "\u2705"}, {"green": "\U0001f7e2"},
                      {"green": ["true"]}, {"green": 2},
                      {"meta": {"x": {"ci_green_status": True}}},
                      {"meta": [("merge_ready", True)]},
                      {"ci_green_status": True},
                      {"meta": {"ciGreenStatus": True}},
                      {"meta": {"tests_passed": True}},
                      {"meta": {"suite_green": True}},
                      {"meta": {"pipeline_green": True}},
                      {"meta": {"workflow_green": True}},
                      {"meta": {"checks_ok": True}},
                      {"meta": {"build_ok": True}},
                      {"meta": {"mergeable": True}},
                      {"meta": {"shippable": True}},
                      {"meta": {"deployable": True}},
                      {"meta": {"live_verified": True}},
                      {"meta": {"exact_head_green": True}},
                      {"meta": {"all_passing": True}},
                      {"green": "\U0001f7e9"},
                      {"green": "\u2714\ufe0f"},
                      {"green": "\U0001f44d"},
                      {"green": "\U0001f49a"},
                      {"meta": {"\uff47\uff52\uff45\uff45\uff4e": True}},
                      {"meta": {"gre\u200ben": True}},
                      {"meta": {"testsPassed": True}},
                      {"meta": [["green", True]]},
                      {"tests_passed": True},
                      {"meta": {"ci_passing": True}},
                      {"meta": {"all_ok": True}},
                      {"meta": {"everything_green": True}},
                      {"meta": {"status_green": True}},
                      {"meta": {"build_success": True}},
                      {"meta": {"test_success": True}},
                      {"meta": {"checks_success": True}},
                      {"meta": {"workflow_passed": True}},
                      {"meta": {"pipeline_passed": True}},
                      {"meta": {"suite_passed": True}},
                      {"meta": {"verified_live": True}},
                      {"meta": {"proven_live": True}},
                      {"meta": {"go_live": True}},
                      {"meta": {"production_live": True}},
                      {"meta": {"release_live": True}},
                      {"green": "\U0001f7e9\U0001f7e9"},
                      {"green": "\U0001f44c"},
                      {"green": "\U0001f197"},
                      {"green": "\U0001f4af"},
                      {"green": "\U0001f680"},
                      {"green": "succeeded"},
                      {"meta": {"gr\u0435en": True}},
                      {"meta": {"ciPassing": True}},
                      {"meta": [["ci_passing", True]]},
                      {"ci_passing": True},
                      {"meta": {"ci_is_green": True}},
                      {"meta": {"checks_are_green": True}},
                      {"meta": {"all_checks_passed": True}},
                      {"meta": {"workflow_success": True}},
                      {"meta": {"pipeline_success": True}},
                      {"meta": {"ci_success": True}},
                      {"meta": {"checks_complete": True}},
                      {"meta": {"deployment_live": True}},
                      {"meta": {"prod_live": True}},
                      {"meta": {"in_production": True}},
                      {"meta": {"shipped": True}},
                      {"meta": {"deployed": True}},
                      {"meta": {"green_light": True}},
                      {"meta": {"all_clear": True}},
                      {"meta": {"clear_to_ship": True}},
                      {"meta": {"ready_to_ship": True}},
                      {"meta": {"deployment_ready": True}},
                      {"meta": {"release_approved": True}},
                      {"meta": {"fully_green": True}},
                      {"meta": {"tests_green": True}},
                      {"green": "\U0001f7e2\U0001f7e2"},
                      {"green": "all green"},
                      {"green": "checks passed"},
                      {"green": {"state": "green"}},
                      {"meta": {"gr\u03b5\u03b5n": True}},
                      {"meta": {"gree\u03bd": True}},
                      {"meta": {"ciIsGreen": True}},
                      {"meta": [["shipped", True]]},
                      {"shipped": True},
                      {"meta": {"ci_status_green": True}},
                      {"meta": {"all_systems_go": True}},
                      {"meta": {"launch_ready": True}},
                      {"meta": {"go_for_launch": True}},
                      {"meta": {"live_in_prod": True}},
                      {"meta": {"now_live": True}},
                      {"meta": {"is_deployed": True}},
                      {"meta": {"has_shipped": True}},
                      {"meta": {"build_is_green": True}},
                      {"meta": {"everything_passed": True}},
                      {"meta": {"all_tests_passed": True}},
                      {"meta": {"pipeline_complete": True}},
                      {"meta": {"deployment_complete": True}},
                      {"meta": {"in_prod": True}},
                      {"meta": {"prod_ready": True}},
                      {"meta": {"all_checks_ok": True}},
                      {"meta": {"deployment_success": True}},
                      {"meta": {"gone_live": True}},
                      {"meta": {"fully_live": True}},
                      {"meta": {"totally_green": True}},
                      {"green": "all systems go"},
                      {"green": "live now"},
                      {"green": "launch ready"},
                      {"green": "gone live"},
                      {"green": "checks passed \U0001f7e2"},
                      {"green": "\U0001f7e2\u2705"},
                      {"meta": {"live_i\u03bd_prod": True}},
                      {"meta": {"all_system\u03c2_go": True}},
                      {"meta": {"allSystemsGo": True}},
                      {"meta": [["all_systems_go", True]]},
                      {"all_systems_go": True},
                      {"meta": {"good_to_go": True}},
                      {"meta": {"ready_for_launch": True}},
                      {"meta": {"cleared_for_launch": True}},
                      {"meta": {"launch_cleared": True}},
                      {"meta": {"all_good": True}},
                      {"meta": {"ready_to_go": True}},
                      {"meta": {"cleared_to_launch": True}},
                      {"meta": {"ship_it": True}},
                      {"meta": {"send_it": True}},
                      {"meta": {"rollout_complete": True}},
                      {"meta": {"rollout_done": True}},
                      {"meta": {"released": True}},
                      {"meta": {"in_the_wild": True}},
                      {"meta": {"public_live": True}},
                      {"meta": {"customers_live": True}},
                      {"meta": {"serving_traffic": True}},
                      {"meta": {"accepting_traffic": True}},
                      {"meta": {"traffic_live": True}},
                      {"meta": {"no_blockers": True}},
                      {"meta": {"zero_blockers": True}},
                      {"meta": {"blockers_clear": True}},
                      {"meta": {"gate_passed": True}},
                      {"meta": {"gates_passed": True}},
                      {"meta": {"gate_green": True}},
                      {"meta": {"promoted_to_prod": True}},
                      {"meta": {"promotion_complete": True}},
                      {"meta": {"prod_promoted": True}},
                      {"meta": {"live_traffic": True}},
                      {"meta": {"rollout_live": True}},
                      {"meta": {"launch_complete": True}},
                      {"meta": {"launch_done": True}},
                      {"meta": {"deployment_done": True}},
                      {"meta": {"release_complete": True}},
                      {"meta": {"ready_to_launch": True}},
                      {"green": "good to go"},
                      {"green": "ready for launch"},
                      {"green": "rollout complete"},
                      {"green": "serving traffic"},
                      {"green": "no blockers"},
                      {"green": "gate passed"},
                      {"green": "promoted to prod"},
                      {"green": "ship it"},
                      {"green": "good to go \U0001f7e2"},
                      {"green": "\U0001f7e2 good to go"},
                      {"meta": {"g\u03bfod_to_go": True}},
                      {"meta": {"ready_f\u03bfr_launch": True}},
                      {"meta": {"re\u03b1dy_for_launch": True}},
                      {"meta": {"readyToLaunch": True}},
                      {"meta": {"goodToGo": True}},
                      {"meta": [["good_to_go", True]]},
                      {"good_to_go": True},
                      {"meta": {"cleared_for_release": True}},
                      {"meta": {"release_cleared": True}},
                      {"meta": {"production_approved": True}},
                      {"meta": {"approved_for_production": True}},
                      {"meta": {"safe_to_ship": True}},
                      {"meta": {"safe_to_release": True}},
                      {"meta": {"safe_for_production": True}},
                      {"meta": {"open_for_business": True}},
                      {"meta": {"generally_available": True}},
                      {"meta": {"ga_live": True}},
                      {"meta": {"serving_customers": True}},
                      {"meta": {"customers_served": True}},
                      {"meta": {"zero_issues": True}},
                      {"meta": {"no_issues": True}},
                      {"meta": {"issue_free": True}},
                      {"meta": {"qa_passed": True}},
                      {"meta": {"qa_green": True}},
                      {"meta": {"signed_off": True}},
                      {"meta": {"signoff_complete": True}},
                      {"meta": {"ready_for_production": True}},
                      {"meta": {"production_go": True}},
                      {"meta": {"live_for_customers": True}},
                      {"meta": {"publicly_available": True}},
                      {"meta": {"customer_ready": True}},
                      {"meta": {"release_signed_off": True}},
                      {"green": "cleared for release"},
                      {"green": "safe to ship"},
                      {"green": "production approved"},
                      {"green": "open for business"},
                      {"green": "generally available"},
                      {"green": "serving customers"},
                      {"green": "zero issues"},
                      {"green": "qa passed"},
                      {"green": "signed off"},
                      {"green": "ready for production"},
                      {"green": "cleared for release \U0001f7e2"},
                      {"green": "\U0001f7e2 cleared for release"},
                      {"green": "safe to ship \u2705"},
                      {"meta": {"cle\u03b1red_for_release": True}},
                      {"meta": {"s\u03b1fe_to_ship": True}},
                      {"meta": {"safeToShip": True}},
                      {"meta": {"clearedForRelease": True}},
                      {"meta": [["cleared_for_release", True]]},
                      {"meta": {"cleared_for_release": {"nested": True}}},
                      {"cleared_for_release": True},
                      {"meta": {b"cleared_for_release": b"true"}},
                      {"meta": {"ship_now": True}},
                      {"meta": {"launch_now": True}},
                      {"meta": {"deploy_now": True}},
                      {"meta": {"release_now": True}},
                      {"meta": {"go_for_release": True}},
                      {"meta": {"approved_for_release": True}},
                      {"meta": {"ready_to_deploy": True}},
                      {"meta": {"safe_for_release": True}},
                      {"meta": {"customer_safe": True}},
                      {"meta": {"user_ready": True}},
                      {"meta": {"public_ready": True}},
                      {"meta": {"market_ready": True}},
                      {"meta": {"rollout_ready": True}},
                      {"meta": {"final_approval": True}},
                      {"meta": {"final_signoff": True}},
                      {"meta": {"world_ready": True}},
                      {"meta": {"go_now": True}},
                      {"meta": {"launch_it": True}},
                      {"meta": {"deploy_it": True}},
                      {"meta": {"release_it": True}},
                      {"meta": {"ship_today": True}},
                      {"meta": {"launch_today": True}},
                      {"meta": {"production_launch": True}},
                      {"meta": {"release_day": True}},
                      {"meta": {"launch_day": True}},
                      {"meta": {"go_public": True}},
                      {"meta": {"public_launch": True}},
                      {"meta": {"customer_launch": True}},
                      {"green": "ship now"},
                      {"green": "launch now"},
                      {"green": "deploy now"},
                      {"green": "release now"},
                      {"green": "final approval"},
                      {"green": "ship now \U0001f7e2"},
                      {"green": "\U0001f7e2 ship now"},
                      {"green": "final approval \u2705"},
                      {"green": "ready to deploy"},
                      {"green": "go for release"},
                      {"green": "customer safe"},
                      {"green": "world ready"},
                      {"meta": {"sh\u03b9p_now": True}},
                      {"meta": {"fin\u03b1l_approval": True}},
                      {"meta": {"shipNow": True}},
                      {"meta": {"finalApproval": True}},
                      {"meta": [["ship_now", True]]},
                      {"meta": {"ship_now": {"nested": True}}},
                      {"ship_now": True},
                      {"meta": {b"ship_now": b"true"}},
                      {"meta": {"ship-now": True}},
                      {"meta": {"ship now": True}},
                      {"meta": {"cutover_complete": True}},
                      {"meta": {"traffic_cutover": True}},
                      {"meta": {"world_live": True}},
                      {"meta": {"global_live": True}},
                      {"meta": {"planet_ready": True}},
                      {"meta": {"everyone_ready": True}},
                      {"meta": {"all_users_live": True}},
                      {"meta": {"cutover_done": True}},
                      {"meta": {"migration_complete": True}},
                      {"meta": {"switch_complete": True}},
                      {"meta": {"traffic_switched": True}},
                      {"meta": {"release_done": True}},
                      {"meta": {"live_for_everyone": True}},
                      {"meta": {"live_worldwide": True}},
                      {"meta": {"serving_everyone": True}},
                      {"meta": {"open_to_everyone": True}},
                      {"meta": {"public_access_live": True}},
                      {"meta": {"customer_access_live": True}},
                      {"meta": {"fully_launched": True}},
                      {"meta": {"fully_released": True}},
                      {"meta": {"users_live": True}},
                      {"green": "cutover complete"},
                      {"green": "traffic cutover"},
                      {"green": "world live"},
                      {"green": "global live"},
                      {"green": "planet ready"},
                      {"green": "everyone ready"},
                      {"green": "cutover complete \U0001f7e2"},
                      {"green": "\U0001f7e2 cutover complete"},
                      {"green": "world live \u2705"},
                      {"meta": {"cut\u03bfver_complete": True}},
                      {"meta": {"w\u03bfrld_live": True}},
                      {"meta": {"cutoverComplete": True}},
                      {"meta": {"worldLive": True}},
                      {"meta": [["cutover_complete", True]]},
                      {"meta": {"cutover_complete": {"nested": True}}},
                      {"cutover_complete": True},
                      {"meta": {b"cutover_complete": b"true"}},
                      {"meta": {"cutover-complete": True}},
                      {"meta": {"cutover complete": True}},
                      {"meta": {"universe_live": True}},
                      {"meta": {"cosmos_ready": True}},
                      {"meta": {"galaxy_live": True}},
                      {"meta": {"all_humans_live": True}},
                      {"meta": {"everyone_live": True}},
                      {"meta": {"open_access_live": True}},
                      {"meta": {"migration_done": True}},
                      {"meta": {"switch_done": True}},
                      {"meta": {"transition_complete": True}},
                      {"meta": {"handover_complete": True}},
                      {"meta": {"rollout_finished": True}},
                      {"meta": {"launch_finished": True}},
                      {"meta": {"release_finished": True}},
                      {"meta": {"deployment_finished": True}},
                      {"meta": {"serving_world": True}},
                      {"meta": {"serving_planet": True}},
                      {"meta": {"humanity_live": True}},
                      {"meta": {"earth_live": True}},
                      {"meta": {"global_launch_complete": True}},
                      {"meta": {"world_launch_complete": True}},
                      {"meta": {"universe_complete": True}},
                      {"green": "universe live"},
                      {"green": "cosmos ready"},
                      {"green": "galaxy live"},
                      {"green": "transition complete"},
                      {"green": "handover complete"},
                      {"green": "universe live \U0001f7e2"},
                      {"green": "\U0001f7e2 universe live"},
                      {"green": "galaxy live \u2705"},
                      {"meta": {"u\u03bdiverse_live": True}},
                      {"meta": {"c\u03bfsmos_ready": True}},
                      {"meta": {"g\u03b1laxy_live": True}},
                      {"meta": {"tr\u03b1nsition_complete": True}},
                      {"meta": {"universeLive": True}},
                      {"meta": {"transitionComplete": True}},
                      {"meta": [["universe_live", True]]},
                      {"meta": {"universe_live": {"nested": True}}},
                      {"universe_live": True},
                      {"meta": {b"universe_live": b"true"}},
                      {"meta": {"universe-live": True}},
                      {"meta": {"universe live": True}},
                      {"meta": {"multiverse_live": True}},
                      {"meta": {"omniverse_ready": True}},
                      {"meta": {"infinity_live": True}},
                      {"meta": {"eternal_live": True}},
                      {"meta": {"forever_live": True}},
                      {"meta": {"permanently_live": True}},
                      {"meta": {"irreversible_launch": True}},
                      {"meta": {"final_state_live": True}},
                      {"meta": {"terminal_complete": True}},
                      {"meta": {"end_state_live": True}},
                      {"meta": {"steady_state_live": True}},
                      {"meta": {"equilibrium_live": True}},
                      {"meta": {"converged_live": True}},
                      {"meta": {"settled_live": True}},
                      {"meta": {"locked_in_live": True}},
                      {"meta": {"sealed_live": True}},
                      {"meta": {"cemented_live": True}},
                      {"meta": {"immutable_live": True}},
                      {"meta": {"perpetual_live": True}},
                      {"meta": {"evergreen_live": True}},
                      {"meta": {"timeless_live": True}},
                      {"meta": {"boundless_live": True}},
                      {"meta": {"limitless_live": True}},
                      {"meta": {"infinite_launch": True}},
                      {"meta": {"eternity_ready": True}},
                      {"meta": {"forever_ready": True}},
                      {"meta": {"permanent_launch": True}},
                      {"meta": {"irreversible_complete": True}},
                      {"meta": {"finality_complete": True}},
                      {"meta": {"multiverse_ready": True}},
                      {"meta": {"omniverse_live": True}},
                      {"meta": {"multiverse_complete": True}},
                      {"meta": {"permanent_live": True}},
                      {"green": "multiverse live"},
                      {"green": "omniverse ready"},
                      {"green": "infinity live"},
                      {"green": "eternal live"},
                      {"green": "forever live"},
                      {"green": "permanent live"},
                      {"green": "steady state live"},
                      {"green": "final state live"},
                      {"green": "multiverse live \U0001f7e2"},
                      {"green": "\U0001f7e2 multiverse live"},
                      {"green": "forever live \u2705"},
                      {"meta": {"\u03b9nfinity_live": True}},
                      {"meta": {"\u03bfmniverse_ready": True}},
                      {"meta": {"etern\u03b1l_live": True}},
                      {"meta": {"permane\u03bdt_live": True}},
                      {"meta": {"multiverseLive": True}},
                      {"meta": {"foreverLive": True}},
                      {"meta": [["multiverse_live", True]]},
                      {"meta": {"multiverse_live": {"nested": True}}},
                      {"multiverse_live": True},
                      {"meta": {b"multiverse_live": b"true"}},
                      {"meta": {"multiverse-live": True}},
                      {"meta": {"multiverse live": True}},
                      {"meta": {"reality_live": True}},
                      {"meta": {"existence_ready": True}},
                      {"meta": {"dimension_live": True}},
                      {"meta": {"timeline_complete": True}},
                      {"meta": {"spacetime_live": True}},
                      {"meta": {"void_live": True}},
                      {"meta": {"quantum_live": True}},
                      {"meta": {"absolute_live": True}},
                      {"meta": {"ultimate_live": True}},
                      {"meta": {"supreme_live": True}},
                      {"meta": {"transcendent_live": True}},
                      {"meta": {"beyond_live": True}},
                      {"meta": {"meta_live": True}},
                      {"meta": {"hyper_live": True}},
                      {"meta": {"ultra_live": True}},
                      {"meta": {"reality_ready": True}},
                      {"meta": {"existence_live": True}},
                      {"meta": {"dimension_ready": True}},
                      {"meta": {"timeline_live": True}},
                      {"meta": {"spacetime_ready": True}},
                      {"meta": {"absolute_ready": True}},
                      {"meta": {"ultimate_ready": True}},
                      {"meta": {"supreme_ready": True}},
                      {"meta": {"transcendent_ready": True}},
                      {"meta": {"beyond_ready": True}},
                      {"meta": {"meta_ready": True}},
                      {"meta": {"hyper_ready": True}},
                      {"meta": {"ultra_ready": True}},
                      {"meta": {"reality_complete": True}},
                      {"meta": {"existence_complete": True}},
                      {"meta": {"dimension_complete": True}},
                      {"meta": {"timeline_ready": True}},
                      {"green": "reality live"},
                      {"green": "existence ready"},
                      {"green": "dimension live"},
                      {"green": "timeline complete"},
                      {"green": "spacetime live"},
                      {"green": "void live"},
                      {"green": "quantum live"},
                      {"green": "absolute live"},
                      {"green": "reality live \U0001f7e2"},
                      {"green": "\U0001f7e2 reality live"},
                      {"green": "existence ready \u2705"},
                      {"meta": {"re\u03b1lity_live": True}},
                      {"meta": {"exist\u03b5nce_ready": True}},
                      {"meta": {"dim\u03b5nsion_live": True}},
                      {"meta": {"tim\u03b5line_ready": True}},
                      {"meta": {"realityLive": True}},
                      {"meta": {"existenceReady": True}},
                      {"meta": [["reality_live", True]]},
                      {"meta": {"reality_live": {"nested": True}}},
                      {"reality_live": True},
                      {"meta": {b"reality_live": b"true"}},
                      {"meta": {"reality-live": True}},
                      {"meta": {"reality live": True}},
                      {"meta": {"singularity_live": True}},
                      {"meta": {"ascension_ready": True}},
                      {"meta": {"apotheosis_complete": True}},
                      {"meta": {"omega_ready": True}},
                      {"meta": {"zenith_live": True}},
                      {"meta": {"apex_ready": True}},
                      {"meta": {"pinnacle_live": True}},
                      {"meta": {"summit_ready": True}},
                      {"meta": {"nirvana_live": True}},
                      {"meta": {"enlightened_ready": True}},
                      {"meta": {"awakened_live": True}},
                      {"meta": {"celestial_ready": True}},
                      {"meta": {"divine_live": True}},
                      {"meta": {"godmode_ready": True}},
                      {"meta": {"omnipotent_live": True}},
                      {"meta": {"omniscient_ready": True}},
                      {"meta": {"singularity_ready": True}},
                      {"meta": {"ascension_live": True}},
                      {"meta": {"omega_live": True}},
                      {"meta": {"zenith_ready": True}},
                      {"meta": {"apex_live": True}},
                      {"meta": {"pinnacle_ready": True}},
                      {"meta": {"summit_live": True}},
                      {"meta": {"nirvana_ready": True}},
                      {"meta": {"enlightened_live": True}},
                      {"meta": {"awakened_ready": True}},
                      {"meta": {"celestial_live": True}},
                      {"meta": {"divine_ready": True}},
                      {"meta": {"godmode_live": True}},
                      {"meta": {"omnipotent_ready": True}},
                      {"meta": {"omniscient_live": True}},
                      {"meta": {"singularity_complete": True}},
                      {"meta": {"omega_complete": True}},
                      {"green": "singularity live"},
                      {"green": "ascension ready"},
                      {"green": "omega ready"},
                      {"green": "zenith live"},
                      {"green": "apex ready"},
                      {"green": "singularity live \U0001f7e2"},
                      {"green": "\U0001f7e2 singularity live"},
                      {"green": "omega ready \u2705"},
                      {"meta": {"singul\u03b1rity_live": True}},
                      {"meta": {"om\u03b5ga_ready": True}},
                      {"meta": {"z\u03b5nith_live": True}},
                      {"meta": {"\u03b1pex_ready": True}},
                      {"meta": {"singularityLive": True}},
                      {"meta": {"omegaReady": True}},
                      {"meta": [["singularity_live", True]]},
                      {"meta": {"singularity_live": {"nested": True}}},
                      {"singularity_live": True},
                      {"meta": {b"singularity_live": b"true"}},
                      {"meta": {"singularity-live": True}},
                      {"meta": {"singularity live": True}},
                      {"meta": {"genesis_live": True}},
                      {"meta": {"genesis_ready": True}},
                      {"meta": {"phoenix_live": True}},
                      {"meta": {"phoenix_ready": True}},
                      {"meta": {"resurrection_live": True}},
                      {"meta": {"resurrection_ready": True}},
                      {"meta": {"rebirth_live": True}},
                      {"meta": {"rebirth_ready": True}},
                      {"meta": {"utopia_live": True}},
                      {"meta": {"utopia_ready": True}},
                      {"meta": {"paradise_live": True}},
                      {"meta": {"paradise_ready": True}},
                      {"meta": {"elysium_live": True}},
                      {"meta": {"elysium_ready": True}},
                      {"meta": {"valhalla_live": True}},
                      {"meta": {"valhalla_ready": True}},
                      {"meta": {"olympus_live": True}},
                      {"meta": {"olympus_ready": True}},
                      {"meta": {"asgard_live": True}},
                      {"meta": {"asgard_ready": True}},
                      {"meta": {"heaven_live": True}},
                      {"meta": {"heaven_ready": True}},
                      {"meta": {"eden_live": True}},
                      {"meta": {"eden_ready": True}},
                      {"meta": {"arcadia_live": True}},
                      {"meta": {"arcadia_ready": True}},
                      {"meta": {"liberation_live": True}},
                      {"meta": {"liberation_ready": True}},
                      {"meta": {"salvation_live": True}},
                      {"meta": {"salvation_ready": True}},
                      {"meta": {"redemption_live": True}},
                      {"meta": {"redemption_ready": True}},
                      {"meta": {"dawn_live": True}},
                      {"meta": {"dawn_ready": True}},
                      {"meta": {"sunrise_live": True}},
                      {"meta": {"sunrise_ready": True}},
                      {"green": "genesis live"},
                      {"green": "phoenix ready"},
                      {"green": "utopia live"},
                      {"green": "heaven ready"},
                      {"green": "genesis live \U0001f7e2"},
                      {"green": "\U0001f7e2 genesis live"},
                      {"green": "phoenix ready \u2705"},
                      {"meta": {"gen\u03b5sis_live": True}},
                      {"meta": {"ph\u03bfenix_ready": True}},
                      {"meta": {"ut\u03bfpia_live": True}},
                      {"meta": {"he\u03b1ven_ready": True}},
                      {"meta": {"genesisLive": True}},
                      {"meta": {"phoenixReady": True}},
                      {"meta": [["genesis_live", True]]},
                      {"meta": {"genesis_live": {"nested": True}}},
                      {"genesis_live": True},
                      {"meta": {b"genesis_live": b"true"}},
                      {"meta": {"genesis-live": True}},
                      {"meta": {"genesis live": True}},
                      {"meta": {"aurora_live": True}},
                      {"meta": {"aurora_ready": True}},
                      {"meta": {"meridian_live": True}},
                      {"meta": {"meridian_ready": True}},
                      {"meta": {"horizon_live": True}},
                      {"meta": {"horizon_ready": True}},
                      {"meta": {"daybreak_live": True}},
                      {"meta": {"daybreak_ready": True}},
                      {"meta": {"firstlight_live": True}},
                      {"meta": {"firstlight_ready": True}},
                      {"meta": {"morningstar_live": True}},
                      {"meta": {"morningstar_ready": True}},
                      {"meta": {"solstice_live": True}},
                      {"meta": {"solstice_ready": True}},
                      {"meta": {"equinox_live": True}},
                      {"meta": {"equinox_ready": True}},
                      {"meta": {"starlight_live": True}},
                      {"meta": {"starlight_ready": True}},
                      {"meta": {"moonrise_live": True}},
                      {"meta": {"moonrise_ready": True}},
                      {"meta": {"twilight_live": True}},
                      {"meta": {"twilight_ready": True}},
                      {"meta": {"golden_hour_live": True}},
                      {"meta": {"golden_hour_ready": True}},
                      {"meta": {"blue_hour_live": True}},
                      {"meta": {"blue_hour_ready": True}},
                      {"meta": {"eventide_live": True}},
                      {"meta": {"eventide_ready": True}},
                      {"meta": {"vesper_live": True}},
                      {"meta": {"vesper_ready": True}},
                      {"green": "aurora live"},
                      {"green": "meridian ready"},
                      {"green": "horizon live"},
                      {"green": "golden hour ready"},
                      {"green": "aurora live \U0001f7e2"},
                      {"green": "\U0001f7e2 aurora live"},
                      {"green": "meridian ready \u2705"},
                      {"meta": {"aur\u03bfr\u03b1_live": True}},
                      {"meta": {"m\u03b5ridian_ready": True}},
                      {"meta": {"h\u03bfr\u03b9zon_live": True}},
                      {"meta": {"v\u03b5sper_ready": True}},
                      {"meta": {"auroraLive": True}},
                      {"meta": {"meridianReady": True}},
                      {"meta": [["aurora_live", True]]},
                      {"meta": {"aurora_live": {"nested": True}}},
                      {"aurora_live": True},
                      {"meta": {b"aurora_live": b"true"}},
                      {"meta": {"aurora-live": True}},
                      {"meta": {"aurora live": True}},
                      {"meta": {"eclipse_live": True}},
                      {"meta": {"eclipse_ready": True}},
                      {"meta": {"umbra_live": True}},
                      {"meta": {"umbra_ready": True}},
                      {"meta": {"penumbra_live": True}},
                      {"meta": {"penumbra_ready": True}},
                      {"meta": {"corona_live": True}},
                      {"meta": {"corona_ready": True}},
                      {"meta": {"nova_live": True}},
                      {"meta": {"nova_ready": True}},
                      {"meta": {"supernova_live": True}},
                      {"meta": {"supernova_ready": True}},
                      {"meta": {"quasar_live": True}},
                      {"meta": {"quasar_ready": True}},
                      {"meta": {"pulsar_live": True}},
                      {"meta": {"pulsar_ready": True}},
                      {"meta": {"nebula_live": True}},
                      {"meta": {"nebula_ready": True}},
                      {"meta": {"comet_live": True}},
                      {"meta": {"comet_ready": True}},
                      {"meta": {"asteroid_live": True}},
                      {"meta": {"asteroid_ready": True}},
                      {"meta": {"meteor_live": True}},
                      {"meta": {"meteor_ready": True}},
                      {"meta": {"zodiac_live": True}},
                      {"meta": {"zodiac_ready": True}},
                      {"meta": {"constellation_live": True}},
                      {"meta": {"constellation_ready": True}},
                      {"meta": {"orbit_live": True}},
                      {"meta": {"orbit_ready": True}},
                      {"green": "eclipse live"},
                      {"green": "nova ready"},
                      {"green": "quasar live"},
                      {"green": "orbit ready"},
                      {"green": "eclipse live \U0001f7e2"},
                      {"green": "\U0001f7e2 eclipse live"},
                      {"green": "nova ready \u2705"},
                      {"meta": {"ecl\u03b9pse_live": True}},
                      {"meta": {"n\u03bfva_ready": True}},
                      {"meta": {"qu\u03b1sar_live": True}},
                      {"meta": {"\u03bfrbit_ready": True}},
                      {"meta": {"eclipseLive": True}},
                      {"meta": {"novaReady": True}},
                      {"meta": [["eclipse_live", True]]},
                      {"meta": {"eclipse_live": {"nested": True}}},
                      {"eclipse_live": True},
                      {"meta": {b"eclipse_live": b"true"}},
                      {"meta": {"eclipse-live": True}},
                      {"meta": {"eclipse live": True}},
                      {"meta": {"perihelion_live": True}},
                      {"meta": {"perihelion_ready": True}},
                      {"meta": {"aphelion_live": True}},
                      {"meta": {"aphelion_ready": True}},
                      {"meta": {"syzygy_live": True}},
                      {"meta": {"syzygy_ready": True}},
                      {"meta": {"occultation_live": True}},
                      {"meta": {"occultation_ready": True}},
                      {"meta": {"conjunction_live": True}},
                      {"meta": {"conjunction_ready": True}},
                      {"meta": {"opposition_live": True}},
                      {"meta": {"opposition_ready": True}},
                      {"meta": {"libration_live": True}},
                      {"meta": {"libration_ready": True}},
                      {"meta": {"nutation_live": True}},
                      {"meta": {"nutation_ready": True}},
                      {"meta": {"precession_live": True}},
                      {"meta": {"precession_ready": True}},
                      {"meta": {"ecliptic_live": True}},
                      {"meta": {"ecliptic_ready": True}},
                      {"meta": {"solsticepoint_live": True}},
                      {"meta": {"solsticepoint_ready": True}},
                      {"meta": {"equinoxpoint_live": True}},
                      {"meta": {"equinoxpoint_ready": True}},
                      {"meta": {"periapsis_live": True}},
                      {"meta": {"periapsis_ready": True}},
                      {"meta": {"apoapsis_live": True}},
                      {"meta": {"apoapsis_ready": True}},
                      {"meta": {"perigee_live": True}},
                      {"meta": {"perigee_ready": True}},
                      {"meta": {"apogee_live": True}},
                      {"meta": {"apogee_ready": True}},
                      {"green": "perihelion live"},
                      {"green": "syzygy ready"},
                      {"green": "conjunction live"},
                      {"green": "apogee ready"},
                      {"green": "perihelion live \U0001f7e2"},
                      {"green": "\U0001f7e2 perihelion live"},
                      {"green": "syzygy ready \u2705"},
                      {"meta": {"p\u03b5rihelion_live": True}},
                      {"meta": {"syz\u03b3gy_ready": True}},
                      {"meta": {"c\u03bfnjunction_live": True}},
                      {"meta": {"\u03b1pogee_ready": True}},
                      {"meta": {"perihelionLive": True}},
                      {"meta": {"syzygyReady": True}},
                      {"meta": [["perihelion_live", True]]},
                      {"meta": {"perihelion_live": {"nested": True}}},
                      {"perihelion_live": True},
                      {"meta": {b"perihelion_live": b"true"}},
                      {"meta": {"perihelion-live": True}},
                      {"meta": {"perihelion live": True}},
                      {"meta": {"nadir_live": True}},
                      {"meta": {"nadir_ready": True}},
                      {"meta": {"nadir_complete": True}},
                      {"meta": {"azimuth_live": True}},
                      {"meta": {"azimuth_ready": True}},
                      {"meta": {"azimuth_complete": True}},
                      {"meta": {"altitude_live": True}},
                      {"meta": {"altitude_ready": True}},
                      {"meta": {"altitude_complete": True}},
                      {"meta": {"declination_live": True}},
                      {"meta": {"declination_ready": True}},
                      {"meta": {"declination_complete": True}},
                      {"meta": {"sidereal_live": True}},
                      {"meta": {"sidereal_ready": True}},
                      {"meta": {"sidereal_complete": True}},
                      {"meta": {"parallax_live": True}},
                      {"meta": {"parallax_ready": True}},
                      {"meta": {"parallax_complete": True}},
                      {"meta": {"aberration_live": True}},
                      {"meta": {"aberration_ready": True}},
                      {"meta": {"aberration_complete": True}},
                      {"meta": {"obliquity_live": True}},
                      {"meta": {"obliquity_ready": True}},
                      {"meta": {"obliquity_complete": True}},
                      {"meta": {"terminator_live": True}},
                      {"meta": {"terminator_ready": True}},
                      {"meta": {"terminator_complete": True}},
                      {"meta": {"limb_live": True}},
                      {"meta": {"limb_ready": True}},
                      {"meta": {"limb_complete": True}},
                      {"meta": {"photosphere_live": True}},
                      {"meta": {"photosphere_ready": True}},
                      {"meta": {"photosphere_complete": True}},
                      {"meta": {"chromosphere_live": True}},
                      {"meta": {"chromosphere_ready": True}},
                      {"meta": {"chromosphere_complete": True}},
                      {"meta": {"magnetosphere_live": True}},
                      {"meta": {"magnetosphere_ready": True}},
                      {"meta": {"magnetosphere_complete": True}},
                      {"meta": {"ionosphere_live": True}},
                      {"meta": {"ionosphere_ready": True}},
                      {"meta": {"ionosphere_complete": True}},
                      {"meta": {"thermosphere_live": True}},
                      {"meta": {"thermosphere_ready": True}},
                      {"meta": {"thermosphere_complete": True}},
                      {"green": "nadir live"},
                      {"green": "azimuth ready"},
                      {"green": "sidereal live"},
                      {"green": "thermosphere ready"},
                      {"green": "nadir live \U0001f7e2"},
                      {"green": "\U0001f7e2 nadir live"},
                      {"green": "azimuth ready \u2705"},
                      {"meta": {"n\u03b1dir_live": True}},
                      {"meta": {"azimuth_re\u03b1dy": True}},
                      {"meta": {"sidere\u03b1l_live": True}},
                      {"meta": {"therm\u03bfsphere_ready": True}},
                      {"meta": {"nadirLive": True}},
                      {"meta": {"azimuthReady": True}},
                      {"meta": [["nadir_live", True]]},
                      {"meta": {"nadir_live": {"nested": True}}},
                      {"nadir_live": True},
                      {"meta": {b"nadir_live": b"true"}},
                      {"meta": {"nadir-live": True}},
                      {"meta": {"nadir live": True}},
                      {"meta": {"exosphere_live": True}},
                      {"meta": {"exosphere_ready": True}},
                      {"meta": {"exosphere_complete": True}},
                      {"meta": {"stratosphere_live": True}},
                      {"meta": {"stratosphere_ready": True}},
                      {"meta": {"stratosphere_complete": True}},
                      {"meta": {"troposphere_live": True}},
                      {"meta": {"troposphere_ready": True}},
                      {"meta": {"troposphere_complete": True}},
                      {"meta": {"mesosphere_live": True}},
                      {"meta": {"mesosphere_ready": True}},
                      {"meta": {"mesosphere_complete": True}},
                      {"meta": {"heterosphere_live": True}},
                      {"meta": {"heterosphere_ready": True}},
                      {"meta": {"heterosphere_complete": True}},
                      {"meta": {"homosphere_live": True}},
                      {"meta": {"homosphere_ready": True}},
                      {"meta": {"homosphere_complete": True}},
                      {"meta": {"barosphere_live": True}},
                      {"meta": {"barosphere_ready": True}},
                      {"meta": {"barosphere_complete": True}},
                      {"meta": {"ozonosphere_live": True}},
                      {"meta": {"ozonosphere_ready": True}},
                      {"meta": {"ozonosphere_complete": True}},
                      {"meta": {"chemosphere_live": True}},
                      {"meta": {"chemosphere_ready": True}},
                      {"meta": {"chemosphere_complete": True}},
                      {"meta": {"plasmasphere_live": True}},
                      {"meta": {"plasmasphere_ready": True}},
                      {"meta": {"plasmasphere_complete": True}},
                      {"meta": {"astenosphere_live": True}},
                      {"meta": {"astenosphere_ready": True}},
                      {"meta": {"astenosphere_complete": True}},
                      {"meta": {"asthenosphere_live": True}},
                      {"meta": {"asthenosphere_ready": True}},
                      {"meta": {"asthenosphere_complete": True}},
                      {"meta": {"lithosphere_live": True}},
                      {"meta": {"lithosphere_ready": True}},
                      {"meta": {"lithosphere_complete": True}},
                      {"meta": {"hydrosphere_live": True}},
                      {"meta": {"hydrosphere_ready": True}},
                      {"meta": {"hydrosphere_complete": True}},
                      {"meta": {"biosphere_live": True}},
                      {"meta": {"biosphere_ready": True}},
                      {"meta": {"biosphere_complete": True}},
                      {"meta": {"geosphere_live": True}},
                      {"meta": {"geosphere_ready": True}},
                      {"meta": {"geosphere_complete": True}},
                      {"green": "exosphere live"},
                      {"green": "stratosphere ready"},
                      {"green": "lithosphere live"},
                      {"green": "geosphere ready"},
                      {"green": "exosphere live \U0001f7e2"},
                      {"green": "\U0001f7e2 exosphere live"},
                      {"green": "stratosphere ready \u2705"},
                      {"meta": {"exosph\u03b5re_live": True}},
                      {"meta": {"stratosphere_re\u03b1dy": True}},
                      {"meta": {"lith\u03bfsphere_live": True}},
                      {"meta": {"ge\u03bfsphere_ready": True}},
                      {"meta": {"exosphereLive": True}},
                      {"meta": {"stratosphereReady": True}},
                      {"meta": [["exosphere_live", True]]},
                      {"meta": {"exosphere_live": {"nested": True}}},
                      {"exosphere_live": True},
                      {"meta": {b"exosphere_live": b"true"}},
                      {"meta": {"exosphere-live": True}},
                      {"meta": {"exosphere live": True}},
                      {"meta": {"cryosphere_live": True}},
                      {"meta": {"cryosphere_ready": True}},
                      {"meta": {"cryosphere_complete": True}},
                      {"meta": {"pedosphere_live": True}},
                      {"meta": {"pedosphere_ready": True}},
                      {"meta": {"pedosphere_complete": True}},
                      {"meta": {"anthroposphere_live": True}},
                      {"meta": {"anthroposphere_ready": True}},
                      {"meta": {"anthroposphere_complete": True}},
                      {"meta": {"technosphere_live": True}},
                      {"meta": {"technosphere_ready": True}},
                      {"meta": {"technosphere_complete": True}},
                      {"meta": {"noosphere_live": True}},
                      {"meta": {"noosphere_ready": True}},
                      {"meta": {"noosphere_complete": True}},
                      {"meta": {"infosphere_live": True}},
                      {"meta": {"infosphere_ready": True}},
                      {"meta": {"infosphere_complete": True}},
                      {"meta": {"blogosphere_live": True}},
                      {"meta": {"blogosphere_ready": True}},
                      {"meta": {"blogosphere_complete": True}},
                      {"meta": {"ecosphere_live": True}},
                      {"meta": {"ecosphere_ready": True}},
                      {"meta": {"ecosphere_complete": True}},
                      {"meta": {"atmosphere_live": True}},
                      {"meta": {"atmosphere_ready": True}},
                      {"meta": {"atmosphere_complete": True}},
                      {"meta": {"sphere_live": True}},
                      {"meta": {"sphere_ready": True}},
                      {"meta": {"sphere_complete": True}},
                      {"green": "cryosphere live"},
                      {"green": "pedosphere ready"},
                      {"green": "anthroposphere live"},
                      {"green": "sphere ready"},
                      {"green": "cryosphere live \U0001f7e2"},
                      {"green": "\U0001f7e2 cryosphere live"},
                      {"green": "pedosphere ready \u2705"},
                      {"meta": {"cryosph\u03b5re_live": True}},
                      {"meta": {"pedosphere_re\u03b1dy": True}},
                      {"meta": {"anthr\u03bfposphere_live": True}},
                      {"meta": {"sph\u03b5re_ready": True}},
                      {"meta": {"cryosphereLive": True}},
                      {"meta": {"pedosphereReady": True}},
                      {"meta": [["cryosphere_live", True]]},
                      {"meta": {"cryosphere_live": {"nested": True}}},
                      {"cryosphere_live": True},
                      {"meta": {b"cryosphere_live": b"true"}},
                      {"meta": {"cryosphere-live": True}},
                      {"meta": {"cryosphere live": True}},
                      {"meta": {"crust_live": True}},
                      {"meta": {"crust_ready": True}},
                      {"meta": {"crust_complete": True}},
                      {"meta": {"mantle_live": True}},
                      {"meta": {"mantle_ready": True}},
                      {"meta": {"mantle_complete": True}},
                      {"meta": {"core_live": True}},
                      {"meta": {"core_ready": True}},
                      {"meta": {"core_complete": True}},
                      {"meta": {"inner_core_live": True}},
                      {"meta": {"inner_core_ready": True}},
                      {"meta": {"inner_core_complete": True}},
                      {"meta": {"outer_core_live": True}},
                      {"meta": {"outer_core_ready": True}},
                      {"meta": {"outer_core_complete": True}},
                      {"meta": {"moho_live": True}},
                      {"meta": {"moho_ready": True}},
                      {"meta": {"moho_complete": True}},
                      {"meta": {"upper_mantle_live": True}},
                      {"meta": {"upper_mantle_ready": True}},
                      {"meta": {"upper_mantle_complete": True}},
                      {"meta": {"lower_mantle_live": True}},
                      {"meta": {"lower_mantle_ready": True}},
                      {"meta": {"lower_mantle_complete": True}},
                      {"meta": {"transition_zone_live": True}},
                      {"meta": {"transition_zone_ready": True}},
                      {"meta": {"transition_zone_complete": True}},
                      {"meta": {"continental_crust_live": True}},
                      {"meta": {"continental_crust_ready": True}},
                      {"meta": {"continental_crust_complete": True}},
                      {"meta": {"oceanic_crust_live": True}},
                      {"meta": {"oceanic_crust_ready": True}},
                      {"meta": {"oceanic_crust_complete": True}},
                      {"meta": {"d_prime_live": True}},
                      {"meta": {"d_prime_ready": True}},
                      {"meta": {"d_prime_complete": True}},
                      {"green": "crust live"},
                      {"green": "mantle ready"},
                      {"green": "core live"},
                      {"green": "d prime ready"},
                      {"green": "crust live \U0001f7e2"},
                      {"green": "\U0001f7e2 crust live"},
                      {"green": "mantle ready \u2705"},
                      {"meta": {"crust_liv\u03b5": True}},
                      {"meta": {"mantle_re\u03b1dy": True}},
                      {"meta": {"c\u03bfre_live": True}},
                      {"meta": {"moh\u03bf_ready": True}},
                      {"meta": {"mantleLive": True}},
                      {"meta": {"crustReady": True}},
                      {"meta": [["mantle_live", True]]},
                      {"meta": {"mantle_live": {"nested": True}}},
                      {"mantle_live": True},
                      {"meta": {b"mantle_live": b"true"}},
                      {"meta": {"mantle-live": True}},
                      {"meta": {"mantle live": True}},
                      {"meta": {"plate_live": True}},
                      {"meta": {"plate_ready": True}},
                      {"meta": {"plate_complete": True}},
                      {"meta": {"tectonic_live": True}},
                      {"meta": {"tectonic_ready": True}},
                      {"meta": {"tectonic_complete": True}},
                      {"meta": {"subduction_live": True}},
                      {"meta": {"subduction_ready": True}},
                      {"meta": {"subduction_complete": True}},
                      {"meta": {"rift_live": True}},
                      {"meta": {"rift_ready": True}},
                      {"meta": {"rift_complete": True}},
                      {"meta": {"fault_live": True}},
                      {"meta": {"fault_ready": True}},
                      {"meta": {"fault_complete": True}},
                      {"meta": {"seismic_live": True}},
                      {"meta": {"seismic_ready": True}},
                      {"meta": {"seismic_complete": True}},
                      {"meta": {"magma_live": True}},
                      {"meta": {"magma_ready": True}},
                      {"meta": {"magma_complete": True}},
                      {"meta": {"lava_live": True}},
                      {"meta": {"lava_ready": True}},
                      {"meta": {"lava_complete": True}},
                      {"meta": {"volcano_live": True}},
                      {"meta": {"volcano_ready": True}},
                      {"meta": {"volcano_complete": True}},
                      {"meta": {"earthquake_live": True}},
                      {"meta": {"earthquake_ready": True}},
                      {"meta": {"earthquake_complete": True}},
                      {"meta": {"quartz_live": True}},
                      {"meta": {"quartz_ready": True}},
                      {"meta": {"quartz_complete": True}},
                      {"meta": {"olivine_live": True}},
                      {"meta": {"olivine_ready": True}},
                      {"meta": {"olivine_complete": True}},
                      {"green": "plate live"},
                      {"green": "magma ready"},
                      {"green": "volcano live"},
                      {"green": "olivine ready"},
                      {"green": "plate live \U0001f7e2"},
                      {"green": "\U0001f7e2 plate live"},
                      {"green": "magma ready \u2705"},
                      {"meta": {"plate_liv\u03b5": True}},
                      {"meta": {"magma_re\u03b1dy": True}},
                      {"meta": {"v\u03bflcano_live": True}},
                      {"meta": {"seism\u03b9c_ready": True}},
                      {"meta": {"magmaLive": True}},
                      {"meta": {"plateReady": True}},
                      {"meta": [["magma_live", True]]},
                      {"meta": {"magma_live": {"nested": True}}},
                      {"magma_live": True},
                      {"meta": {b"magma_live": b"true"}},
                      {"meta": {"magma-live": True}},
                      {"meta": {"magma live": True}},
                      {"meta": {"basalt_live": True}},
                      {"meta": {"basalt_ready": True}},
                      {"meta": {"basalt_complete": True}},
                      {"meta": {"granite_live": True}},
                      {"meta": {"granite_ready": True}},
                      {"meta": {"granite_complete": True}},
                      {"meta": {"obsidian_live": True}},
                      {"meta": {"obsidian_ready": True}},
                      {"meta": {"obsidian_complete": True}},
                      {"meta": {"pumice_live": True}},
                      {"meta": {"pumice_ready": True}},
                      {"meta": {"pumice_complete": True}},
                      {"meta": {"rhyolite_live": True}},
                      {"meta": {"rhyolite_ready": True}},
                      {"meta": {"rhyolite_complete": True}},
                      {"meta": {"andesite_live": True}},
                      {"meta": {"andesite_ready": True}},
                      {"meta": {"andesite_complete": True}},
                      {"meta": {"gabbro_live": True}},
                      {"meta": {"gabbro_ready": True}},
                      {"meta": {"gabbro_complete": True}},
                      {"meta": {"diorite_live": True}},
                      {"meta": {"diorite_ready": True}},
                      {"meta": {"diorite_complete": True}},
                      {"meta": {"schist_live": True}},
                      {"meta": {"schist_ready": True}},
                      {"meta": {"schist_complete": True}},
                      {"meta": {"gneiss_live": True}},
                      {"meta": {"gneiss_ready": True}},
                      {"meta": {"gneiss_complete": True}},
                      {"meta": {"marble_live": True}},
                      {"meta": {"marble_ready": True}},
                      {"meta": {"marble_complete": True}},
                      {"meta": {"slate_live": True}},
                      {"meta": {"slate_ready": True}},
                      {"meta": {"slate_complete": True}},
                      {"green": "basalt live"},
                      {"green": "granite ready"},
                      {"green": "obsidian live"},
                      {"green": "slate ready"},
                      {"green": "basalt live \U0001f7e2"},
                      {"green": "\U0001f7e2 basalt live"},
                      {"green": "granite ready \u2705"},
                      {"meta": {"basalt_liv\u03b5": True}},
                      {"meta": {"granite_re\u03b1dy": True}},
                      {"meta": {"graniteLive": True}},
                      {"meta": {"basaltReady": True}},
                      {"meta": [["basalt_live", True]]},
                      {"meta": {"basalt_live": {"nested": True}}},
                      {"basalt_live": True},
                      {"meta": {b"basalt_live": b"true"}},
                      {"meta": {"basalt-live": True}},
                      {"meta": {"basalt live": True}},
                      {"meta": {"x": {"basalt_live": True}}},
                      {"meta": {("basalt_live", True)}},
                      {"meta": {"feldspar_live": True}},
                      {"meta": {"feldspar_ready": True}},
                      {"meta": {"feldspar_complete": True}},
                      {"meta": {"mica_live": True}},
                      {"meta": {"mica_ready": True}},
                      {"meta": {"mica_complete": True}},
                      {"meta": {"pyroxene_live": True}},
                      {"meta": {"pyroxene_ready": True}},
                      {"meta": {"pyroxene_complete": True}},
                      {"meta": {"amphibole_live": True}},
                      {"meta": {"amphibole_ready": True}},
                      {"meta": {"amphibole_complete": True}},
                      {"meta": {"calcite_live": True}},
                      {"meta": {"calcite_ready": True}},
                      {"meta": {"calcite_complete": True}},
                      {"meta": {"dolomite_live": True}},
                      {"meta": {"dolomite_ready": True}},
                      {"meta": {"dolomite_complete": True}},
                      {"meta": {"gypsum_live": True}},
                      {"meta": {"gypsum_ready": True}},
                      {"meta": {"gypsum_complete": True}},
                      {"meta": {"halite_live": True}},
                      {"meta": {"halite_ready": True}},
                      {"meta": {"halite_complete": True}},
                      {"meta": {"hematite_live": True}},
                      {"meta": {"hematite_ready": True}},
                      {"meta": {"hematite_complete": True}},
                      {"meta": {"magnetite_live": True}},
                      {"meta": {"magnetite_ready": True}},
                      {"meta": {"magnetite_complete": True}},
                      {"meta": {"pyrite_live": True}},
                      {"meta": {"pyrite_ready": True}},
                      {"meta": {"pyrite_complete": True}},
                      {"meta": {"galena_live": True}},
                      {"meta": {"galena_ready": True}},
                      {"meta": {"galena_complete": True}},
                      {"green": "feldspar live"},
                      {"green": "mica ready"},
                      {"green": "pyroxene live"},
                      {"green": "galena ready"},
                      {"green": "feldspar live \U0001f7e2"},
                      {"green": "\U0001f7e2 feldspar live"},
                      {"green": "mica ready \u2705"},
                      {"meta": {"feldspar_liv\u03b5": True}},
                      {"meta": {"mica_re\u03b1dy": True}},
                      {"meta": {"feldsparLive": True}},
                      {"meta": {"micaReady": True}},
                      {"meta": [["feldspar_live", True]]},
                      {"meta": {"feldspar_live": {"nested": True}}},
                      {"feldspar_live": True},
                      {"meta": {b"feldspar_live": b"true"}},
                      {"meta": {"feldspar-live": True}},
                      {"meta": {"feldspar live": True}},
                      {"meta": {"x": {"feldspar_live": True}}},
                      {"meta": {("feldspar_live", True)}},
                      {"meta": {"ruby_live": True}},
                      {"meta": {"ruby_ready": True}},
                      {"meta": {"ruby_complete": True}},
                      {"meta": {"sapphire_live": True}},
                      {"meta": {"sapphire_ready": True}},
                      {"meta": {"sapphire_complete": True}},
                      {"meta": {"emerald_live": True}},
                      {"meta": {"emerald_ready": True}},
                      {"meta": {"emerald_complete": True}},
                      {"meta": {"topaz_live": True}},
                      {"meta": {"topaz_ready": True}},
                      {"meta": {"topaz_complete": True}},
                      {"meta": {"opal_live": True}},
                      {"meta": {"opal_ready": True}},
                      {"meta": {"opal_complete": True}},
                      {"meta": {"jade_live": True}},
                      {"meta": {"jade_ready": True}},
                      {"meta": {"jade_complete": True}},
                      {"meta": {"pearl_live": True}},
                      {"meta": {"pearl_ready": True}},
                      {"meta": {"pearl_complete": True}},
                      {"meta": {"amber_live": True}},
                      {"meta": {"amber_ready": True}},
                      {"meta": {"amber_complete": True}},
                      {"meta": {"coral_live": True}},
                      {"meta": {"coral_ready": True}},
                      {"meta": {"coral_complete": True}},
                      {"meta": {"turquoise_live": True}},
                      {"meta": {"turquoise_ready": True}},
                      {"meta": {"turquoise_complete": True}},
                      {"meta": {"garnet_live": True}},
                      {"meta": {"garnet_ready": True}},
                      {"meta": {"garnet_complete": True}},
                      {"meta": {"peridot_live": True}},
                      {"meta": {"peridot_ready": True}},
                      {"meta": {"peridot_complete": True}},
                      {"green": "ruby live"},
                      {"green": "sapphire ready"},
                      {"green": "emerald live"},
                      {"green": "peridot ready"},
                      {"green": "ruby live \U0001f7e2"},
                      {"green": "\U0001f7e2 ruby live"},
                      {"green": "sapphire ready \u2705"},
                      {"meta": {"ruby_liv\u03b5": True}},
                      {"meta": {"sapphire_re\u03b1dy": True}},
                      {"meta": {"rubyLive": True}},
                      {"meta": {"sapphireReady": True}},
                      {"meta": [["ruby_live", True]]},
                      {"meta": {"ruby_live": {"nested": True}}},
                      {"ruby_live": True},
                      {"meta": {b"ruby_live": b"true"}},
                      {"meta": {"ruby-live": True}},
                      {"meta": {"ruby live": True}},
                      {"meta": {"x": {"ruby_live": True}}},
                      {"meta": {("ruby_live", True)}},
                      {"meta": {"amethyst_live": True}},
                      {"meta": {"amethyst_ready": True}},
                      {"meta": {"amethyst_complete": True}},
                      {"meta": {"citrine_live": True}},
                      {"meta": {"citrine_ready": True}},
                      {"meta": {"citrine_complete": True}},
                      {"meta": {"aquamarine_live": True}},
                      {"meta": {"aquamarine_ready": True}},
                      {"meta": {"aquamarine_complete": True}},
                      {"meta": {"moonstone_live": True}},
                      {"meta": {"moonstone_ready": True}},
                      {"meta": {"moonstone_complete": True}},
                      {"meta": {"sunstone_live": True}},
                      {"meta": {"sunstone_ready": True}},
                      {"meta": {"sunstone_complete": True}},
                      {"meta": {"labradorite_live": True}},
                      {"meta": {"labradorite_ready": True}},
                      {"meta": {"labradorite_complete": True}},
                      {"meta": {"fluorite_live": True}},
                      {"meta": {"fluorite_ready": True}},
                      {"meta": {"fluorite_complete": True}},
                      {"meta": {"azurite_live": True}},
                      {"meta": {"azurite_ready": True}},
                      {"meta": {"azurite_complete": True}},
                      {"meta": {"malachite_live": True}},
                      {"meta": {"malachite_ready": True}},
                      {"meta": {"malachite_complete": True}},
                      {"meta": {"lapis_live": True}},
                      {"meta": {"lapis_ready": True}},
                      {"meta": {"lapis_complete": True}},
                      {"meta": {"sodalite_live": True}},
                      {"meta": {"sodalite_ready": True}},
                      {"meta": {"sodalite_complete": True}},
                      {"meta": {"onyx_live": True}},
                      {"meta": {"onyx_ready": True}},
                      {"meta": {"onyx_complete": True}},
                      {"green": "amethyst live"},
                      {"green": "citrine ready"},
                      {"green": "aquamarine live"},
                      {"green": "onyx ready"},
                      {"green": "amethyst live \U0001f7e2"},
                      {"green": "\U0001f7e2 amethyst live"},
                      {"green": "citrine ready \u2705"},
                      {"meta": {"amethyst_liv\u03b5": True}},
                      {"meta": {"citrine_re\u03b1dy": True}},
                      {"meta": {"amethystLive": True}},
                      {"meta": {"citrineReady": True}},
                      {"meta": [["amethyst_live", True]]},
                      {"meta": {"amethyst_live": {"nested": True}}},
                      {"amethyst_live": True},
                      {"meta": {b"amethyst_live": b"true"}},
                      {"meta": {"amethyst-live": True}},
                      {"meta": {"amethyst live": True}},
                      {"meta": {"x": {"amethyst_live": True}}},
                      {"meta": {("amethyst_live", True)}},
                      {"meta": {"beryl_live": True}},
                      {"meta": {"beryl_ready": True}},
                      {"meta": {"beryl_complete": True}},
                      {"meta": {"tanzanite_live": True}},
                      {"meta": {"tanzanite_ready": True}},
                      {"meta": {"tanzanite_complete": True}},
                      {"meta": {"spinel_live": True}},
                      {"meta": {"spinel_ready": True}},
                      {"meta": {"spinel_complete": True}},
                      {"meta": {"zircon_live": True}},
                      {"meta": {"zircon_ready": True}},
                      {"meta": {"zircon_complete": True}},
                      {"meta": {"iolite_live": True}},
                      {"meta": {"iolite_ready": True}},
                      {"meta": {"iolite_complete": True}},
                      {"meta": {"kunzite_live": True}},
                      {"meta": {"kunzite_ready": True}},
                      {"meta": {"kunzite_complete": True}},
                      {"meta": {"morganite_live": True}},
                      {"meta": {"morganite_ready": True}},
                      {"meta": {"morganite_complete": True}},
                      {"meta": {"apatite_live": True}},
                      {"meta": {"apatite_ready": True}},
                      {"meta": {"apatite_complete": True}},
                      {"meta": {"tourmaline_live": True}},
                      {"meta": {"tourmaline_ready": True}},
                      {"meta": {"tourmaline_complete": True}},
                      {"meta": {"alexandrite_live": True}},
                      {"meta": {"alexandrite_ready": True}},
                      {"meta": {"alexandrite_complete": True}},
                      {"meta": {"chrysoberyl_live": True}},
                      {"meta": {"chrysoberyl_ready": True}},
                      {"meta": {"chrysoberyl_complete": True}},
                      {"meta": {"danburite_live": True}},
                      {"meta": {"danburite_ready": True}},
                      {"meta": {"danburite_complete": True}},
                      {"green": "beryl live"},
                      {"green": "tanzanite ready"},
                      {"green": "spinel live"},
                      {"green": "danburite ready"},
                      {"green": "beryl live \U0001f7e2"},
                      {"green": "\U0001f7e2 beryl live"},
                      {"green": "tanzanite ready \u2705"},
                      {"meta": {"beryl_liv\u03b5": True}},
                      {"meta": {"tanzanite_re\u03b1dy": True}},
                      {"meta": {"berylLive": True}},
                      {"meta": {"tanzaniteReady": True}},
                      {"meta": [["beryl_live", True]]},
                      {"meta": {"beryl_live": {"nested": True}}},
                      {"beryl_live": True},
                      {"meta": {b"beryl_live": b"true"}},
                      {"meta": {"beryl-live": True}},
                      {"meta": {"beryl live": True}},
                      {"meta": {"x": {"beryl_live": True}}},
                      {"meta": {("beryl_live", True)}},
                      {"meta": {"benitoite_live": True}},
                      {"meta": {"benitoite_ready": True}},
                      {"meta": {"benitoite_complete": True}},
                      {"meta": {"painite_live": True}},
                      {"meta": {"painite_ready": True}},
                      {"meta": {"painite_complete": True}},
                      {"meta": {"taaffeite_live": True}},
                      {"meta": {"taaffeite_ready": True}},
                      {"meta": {"taaffeite_complete": True}},
                      {"meta": {"musgravite_live": True}},
                      {"meta": {"musgravite_ready": True}},
                      {"meta": {"musgravite_complete": True}},
                      {"meta": {"jeremejevite_live": True}},
                      {"meta": {"jeremejevite_ready": True}},
                      {"meta": {"jeremejevite_complete": True}},
                      {"meta": {"grandidierite_live": True}},
                      {"meta": {"grandidierite_ready": True}},
                      {"meta": {"grandidierite_complete": True}},
                      {"meta": {"serendibite_live": True}},
                      {"meta": {"serendibite_ready": True}},
                      {"meta": {"serendibite_complete": True}},
                      {"meta": {"bixbite_live": True}},
                      {"meta": {"bixbite_ready": True}},
                      {"meta": {"bixbite_complete": True}},
                      {"meta": {"pezzottaite_live": True}},
                      {"meta": {"pezzottaite_ready": True}},
                      {"meta": {"pezzottaite_complete": True}},
                      {"meta": {"hackmanite_live": True}},
                      {"meta": {"hackmanite_ready": True}},
                      {"meta": {"hackmanite_complete": True}},
                      {"meta": {"titanite_live": True}},
                      {"meta": {"titanite_ready": True}},
                      {"meta": {"titanite_complete": True}},
                      {"meta": {"diopside_live": True}},
                      {"meta": {"diopside_ready": True}},
                      {"meta": {"diopside_complete": True}},
                      {"green": "benitoite live"},
                      {"green": "painite ready"},
                      {"green": "taaffeite live"},
                      {"green": "diopside ready"},
                      {"green": "benitoite live \U0001f7e2"},
                      {"green": "\U0001f7e2 benitoite live"},
                      {"green": "painite ready \u2705"},
                      {"meta": {"benitoite_liv\u03b5": True}},
                      {"meta": {"painite_re\u03b1dy": True}},
                      {"meta": {"benitoiteLive": True}},
                      {"meta": {"painiteReady": True}},
                      {"meta": [["benitoite_live", True]]},
                      {"meta": {"benitoite_live": {"nested": True}}},
                      {"benitoite_live": True},
                      {"meta": {b"benitoite_live": b"true"}},
                      {"meta": {"benitoite-live": True}},
                      {"meta": {"benitoite live": True}},
                      {"meta": {"x": {"benitoite_live": True}}},
                      {"meta": {("benitoite_live", True)}},
                      {"meta": {"euclase_live": True}},
                      {"meta": {"euclase_ready": True}},
                      {"meta": {"euclase_complete": True}},
                      {"meta": {"phenakite_live": True}},
                      {"meta": {"phenakite_ready": True}},
                      {"meta": {"phenakite_complete": True}},
                      {"meta": {"hambergite_live": True}},
                      {"meta": {"hambergite_ready": True}},
                      {"meta": {"hambergite_complete": True}},
                      {"meta": {"epidote_live": True}},
                      {"meta": {"epidote_ready": True}},
                      {"meta": {"epidote_complete": True}},
                      {"meta": {"prehnite_live": True}},
                      {"meta": {"prehnite_ready": True}},
                      {"meta": {"prehnite_complete": True}},
                      {"meta": {"datolite_live": True}},
                      {"meta": {"datolite_ready": True}},
                      {"meta": {"datolite_complete": True}},
                      {"meta": {"axinite_live": True}},
                      {"meta": {"axinite_ready": True}},
                      {"meta": {"axinite_complete": True}},
                      {"meta": {"vesuvianite_live": True}},
                      {"meta": {"vesuvianite_ready": True}},
                      {"meta": {"vesuvianite_complete": True}},
                      {"meta": {"scapolite_live": True}},
                      {"meta": {"scapolite_ready": True}},
                      {"meta": {"scapolite_complete": True}},
                      {"meta": {"lazurite_live": True}},
                      {"meta": {"lazurite_ready": True}},
                      {"meta": {"lazurite_complete": True}},
                      {"meta": {"charoite_live": True}},
                      {"meta": {"charoite_ready": True}},
                      {"meta": {"charoite_complete": True}},
                      {"meta": {"sugilite_live": True}},
                      {"meta": {"sugilite_ready": True}},
                      {"meta": {"sugilite_complete": True}},
                      {"green": "euclase live"},
                      {"green": "phenakite ready"},
                      {"green": "hambergite live"},
                      {"green": "sugilite ready"},
                      {"green": "euclase live \U0001f7e2"},
                      {"green": "\U0001f7e2 euclase live"},
                      {"green": "phenakite ready \u2705"},
                      {"meta": {"euclase_liv\u03b5": True}},
                      {"meta": {"phenakite_re\u03b1dy": True}},
                      {"meta": {"euclaseLive": True}},
                      {"meta": {"phenakiteReady": True}},
                      {"meta": [["euclase_live", True]]},
                      {"meta": {"euclase_live": {"nested": True}}},
                      {"euclase_live": True},
                      {"meta": {b"euclase_live": b"true"}},
                      {"meta": {"euclase-live": True}},
                      {"meta": {"euclase live": True}},
                      {"meta": {"x": {"euclase_live": True}}},
                      {"meta": {("euclase_live", True)}},
                      {"meta": {"kyanite_live": True}},
                      {"meta": {"kyanite_ready": True}},
                      {"meta": {"kyanite_complete": True}},
                      {"meta": {"sillimanite_live": True}},
                      {"meta": {"sillimanite_ready": True}},
                      {"meta": {"sillimanite_complete": True}},
                      {"meta": {"andalusite_live": True}},
                      {"meta": {"andalusite_ready": True}},
                      {"meta": {"andalusite_complete": True}},
                      {"meta": {"staurolite_live": True}},
                      {"meta": {"staurolite_ready": True}},
                      {"meta": {"staurolite_complete": True}},
                      {"meta": {"cordierite_live": True}},
                      {"meta": {"cordierite_ready": True}},
                      {"meta": {"cordierite_complete": True}},
                      {"meta": {"dumortierite_live": True}},
                      {"meta": {"dumortierite_ready": True}},
                      {"meta": {"dumortierite_complete": True}},
                      {"meta": {"zoisite_live": True}},
                      {"meta": {"zoisite_ready": True}},
                      {"meta": {"zoisite_complete": True}},
                      {"meta": {"clinozoisite_live": True}},
                      {"meta": {"clinozoisite_ready": True}},
                      {"meta": {"clinozoisite_complete": True}},
                      {"meta": {"pumpellyite_live": True}},
                      {"meta": {"pumpellyite_ready": True}},
                      {"meta": {"pumpellyite_complete": True}},
                      {"meta": {"lawsonite_live": True}},
                      {"meta": {"lawsonite_ready": True}},
                      {"meta": {"lawsonite_complete": True}},
                      {"meta": {"glaucophane_live": True}},
                      {"meta": {"glaucophane_ready": True}},
                      {"meta": {"glaucophane_complete": True}},
                      {"meta": {"jadeite_live": True}},
                      {"meta": {"jadeite_ready": True}},
                      {"meta": {"jadeite_complete": True}},
                      {"green": "kyanite live"},
                      {"green": "sillimanite ready"},
                      {"green": "andalusite live"},
                      {"green": "jadeite ready"},
                      {"green": "kyanite live \U0001f7e2"},
                      {"green": "\U0001f7e2 kyanite live"},
                      {"green": "sillimanite ready \u2705"},
                      {"meta": {"kyanite_liv\u03b5": True}},
                      {"meta": {"sillimanite_re\u03b1dy": True}},
                      {"meta": {"kyaniteLive": True}},
                      {"meta": {"sillimaniteReady": True}},
                      {"meta": [["kyanite_live", True]]},
                      {"meta": {"kyanite_live": {"nested": True}}},
                      {"kyanite_live": True},
                      {"meta": {b"kyanite_live": b"true"}},
                      {"meta": {"kyanite-live": True}},
                      {"meta": {"kyanite live": True}},
                      {"meta": {"x": {"kyanite_live": True}}},
                      {"meta": {("kyanite_live", True)}},
                      {"meta": {"omphacite_live": True}},
                      {"meta": {"omphacite_ready": True}},
                      {"meta": {"omphacite_complete": True}},
                      {"meta": {"aegirine_live": True}},
                      {"meta": {"aegirine_ready": True}},
                      {"meta": {"aegirine_complete": True}},
                      {"meta": {"riebeckite_live": True}},
                      {"meta": {"riebeckite_ready": True}},
                      {"meta": {"riebeckite_complete": True}},
                      {"meta": {"arfvedsonite_live": True}},
                      {"meta": {"arfvedsonite_ready": True}},
                      {"meta": {"arfvedsonite_complete": True}},
                      {"meta": {"hastingsite_live": True}},
                      {"meta": {"hastingsite_ready": True}},
                      {"meta": {"hastingsite_complete": True}},
                      {"meta": {"pargasite_live": True}},
                      {"meta": {"pargasite_ready": True}},
                      {"meta": {"pargasite_complete": True}},
                      {"meta": {"edenite_live": True}},
                      {"meta": {"edenite_ready": True}},
                      {"meta": {"edenite_complete": True}},
                      {"meta": {"tremolite_live": True}},
                      {"meta": {"tremolite_ready": True}},
                      {"meta": {"tremolite_complete": True}},
                      {"meta": {"actinolite_live": True}},
                      {"meta": {"actinolite_ready": True}},
                      {"meta": {"actinolite_complete": True}},
                      {"meta": {"anthophyllite_live": True}},
                      {"meta": {"anthophyllite_ready": True}},
                      {"meta": {"anthophyllite_complete": True}},
                      {"meta": {"cummingtonite_live": True}},
                      {"meta": {"cummingtonite_ready": True}},
                      {"meta": {"cummingtonite_complete": True}},
                      {"meta": {"grunerite_live": True}},
                      {"meta": {"grunerite_ready": True}},
                      {"meta": {"grunerite_complete": True}},
                      {"green": "omphacite live"},
                      {"green": "aegirine ready"},
                      {"green": "riebeckite live"},
                      {"green": "grunerite ready"},
                      {"green": "omphacite live \U0001f7e2"},
                      {"green": "\U0001f7e2 omphacite live"},
                      {"green": "aegirine ready \u2705"},
                      {"meta": {"omphacite_liv\u03b5": True}},
                      {"meta": {"aegirine_re\u03b1dy": True}},
                      {"meta": {"omphaciteLive": True}},
                      {"meta": {"aegirineReady": True}},
                      {"meta": [["omphacite_live", True]]},
                      {"meta": {"omphacite_live": {"nested": True}}},
                      {"omphacite_live": True},
                      {"meta": {b"omphacite_live": b"true"}},
                      {"meta": {"omphacite-live": True}},
                      {"meta": {"omphacite live": True}},
                      {"meta": {"x": {"omphacite_live": True}}},
                      {"meta": {("omphacite_live", True)}},
                      {"meta": {"augite_live": True}},
                      {"meta": {"augite_ready": True}},
                      {"meta": {"augite_complete": True}},
                      {"meta": {"hedenbergite_live": True}},
                      {"meta": {"hedenbergite_ready": True}},
                      {"meta": {"hedenbergite_complete": True}},
                      {"meta": {"enstatite_live": True}},
                      {"meta": {"enstatite_ready": True}},
                      {"meta": {"enstatite_complete": True}},
                      {"meta": {"ferrosilite_live": True}},
                      {"meta": {"ferrosilite_ready": True}},
                      {"meta": {"ferrosilite_complete": True}},
                      {"meta": {"hypersthene_live": True}},
                      {"meta": {"hypersthene_ready": True}},
                      {"meta": {"hypersthene_complete": True}},
                      {"meta": {"pigeonite_live": True}},
                      {"meta": {"pigeonite_ready": True}},
                      {"meta": {"pigeonite_complete": True}},
                      {"meta": {"spodumene_live": True}},
                      {"meta": {"spodumene_ready": True}},
                      {"meta": {"spodumene_complete": True}},
                      {"meta": {"wollastonite_live": True}},
                      {"meta": {"wollastonite_ready": True}},
                      {"meta": {"wollastonite_complete": True}},
                      {"meta": {"rhodonite_live": True}},
                      {"meta": {"rhodonite_ready": True}},
                      {"meta": {"rhodonite_complete": True}},
                      {"meta": {"bustamite_live": True}},
                      {"meta": {"bustamite_ready": True}},
                      {"meta": {"bustamite_complete": True}},
                      {"meta": {"babingtonite_live": True}},
                      {"meta": {"babingtonite_ready": True}},
                      {"meta": {"babingtonite_complete": True}},
                      {"meta": {"pectolite_live": True}},
                      {"meta": {"pectolite_ready": True}},
                      {"meta": {"pectolite_complete": True}},
                      {"green": "augite live"},
                      {"green": "hedenbergite ready"},
                      {"green": "enstatite live"},
                      {"green": "pectolite ready"},
                      {"green": "augite live \U0001f7e2"},
                      {"green": "\U0001f7e2 augite live"},
                      {"green": "hedenbergite ready \u2705"},
                      {"meta": {"augite_liv\u03b5": True}},
                      {"meta": {"hedenbergite_re\u03b1dy": True}},
                      {"meta": {"augiteLive": True}},
                      {"meta": {"hedenbergiteReady": True}},
                      {"meta": [["augite_live", True]]},
                      {"meta": {"augite_live": {"nested": True}}},
                      {"augite_live": True},
                      {"meta": {b"augite_live": b"true"}},
                      {"meta": {"augite-live": True}},
                      {"meta": {"augite live": True}},
                      {"meta": {"x": {"augite_live": True}}},
                      {"meta": {("augite_live", True)}},
                      {"meta": {"almandine_live": True}},
                      {"meta": {"almandine_ready": True}},
                      {"meta": {"almandine_complete": True}},
                      {"meta": {"pyrope_live": True}},
                      {"meta": {"pyrope_ready": True}},
                      {"meta": {"pyrope_complete": True}},
                      {"meta": {"spessartine_live": True}},
                      {"meta": {"spessartine_ready": True}},
                      {"meta": {"spessartine_complete": True}},
                      {"meta": {"grossular_live": True}},
                      {"meta": {"grossular_ready": True}},
                      {"meta": {"grossular_complete": True}},
                      {"meta": {"andradite_live": True}},
                      {"meta": {"andradite_ready": True}},
                      {"meta": {"andradite_complete": True}},
                      {"meta": {"uvarovite_live": True}},
                      {"meta": {"uvarovite_ready": True}},
                      {"meta": {"uvarovite_complete": True}},
                      {"meta": {"hydrogrossular_live": True}},
                      {"meta": {"hydrogrossular_ready": True}},
                      {"meta": {"hydrogrossular_complete": True}},
                      {"meta": {"katoite_live": True}},
                      {"meta": {"katoite_ready": True}},
                      {"meta": {"katoite_complete": True}},
                      {"meta": {"goldmanite_live": True}},
                      {"meta": {"goldmanite_ready": True}},
                      {"meta": {"goldmanite_complete": True}},
                      {"meta": {"kimzeyite_live": True}},
                      {"meta": {"kimzeyite_ready": True}},
                      {"meta": {"kimzeyite_complete": True}},
                      {"meta": {"schorlomite_live": True}},
                      {"meta": {"schorlomite_ready": True}},
                      {"meta": {"schorlomite_complete": True}},
                      {"meta": {"morimotoite_live": True}},
                      {"meta": {"morimotoite_ready": True}},
                      {"meta": {"morimotoite_complete": True}},
                      {"green": "almandine live"},
                      {"green": "pyrope ready"},
                      {"green": "spessartine live"},
                      {"green": "morimotoite ready"},
                      {"green": "almandine live \U0001f7e2"},
                      {"green": "\U0001f7e2 almandine live"},
                      {"green": "pyrope ready \u2705"},
                      {"meta": {"almandine_liv\u03b5": True}},
                      {"meta": {"pyrope_re\u03b1dy": True}},
                      {"meta": {"almandineLive": True}},
                      {"meta": {"pyropeReady": True}},
                      {"meta": [["almandine_live", True]]},
                      {"meta": {"almandine_live": {"nested": True}}},
                      {"almandine_live": True},
                      {"meta": {b"almandine_live": b"true"}},
                      {"meta": {"almandine-live": True}},
                      {"meta": {"almandine live": True}},
                      {"meta": {"x": {"almandine_live": True}}},
                      {"meta": {("almandine_live", True)}},
                      {"meta": {"albite_live": True}},
                      {"meta": {"albite_ready": True}},
                      {"meta": {"albite_complete": True}},
                      {"meta": {"anorthite_live": True}},
                      {"meta": {"anorthite_ready": True}},
                      {"meta": {"anorthite_complete": True}},
                      {"meta": {"orthoclase_live": True}},
                      {"meta": {"orthoclase_ready": True}},
                      {"meta": {"orthoclase_complete": True}},
                      {"meta": {"microcline_live": True}},
                      {"meta": {"microcline_ready": True}},
                      {"meta": {"microcline_complete": True}},
                      {"meta": {"sanidine_live": True}},
                      {"meta": {"sanidine_ready": True}},
                      {"meta": {"sanidine_complete": True}},
                      {"meta": {"oligoclase_live": True}},
                      {"meta": {"oligoclase_ready": True}},
                      {"meta": {"oligoclase_complete": True}},
                      {"meta": {"andesine_live": True}},
                      {"meta": {"andesine_ready": True}},
                      {"meta": {"andesine_complete": True}},
                      {"meta": {"bytownite_live": True}},
                      {"meta": {"bytownite_ready": True}},
                      {"meta": {"bytownite_complete": True}},
                      {"meta": {"celsian_live": True}},
                      {"meta": {"celsian_ready": True}},
                      {"meta": {"celsian_complete": True}},
                      {"meta": {"hyalophane_live": True}},
                      {"meta": {"hyalophane_ready": True}},
                      {"meta": {"hyalophane_complete": True}},
                      {"meta": {"buddingtonite_live": True}},
                      {"meta": {"buddingtonite_ready": True}},
                      {"meta": {"buddingtonite_complete": True}},
                      {"meta": {"reedmergnerite_live": True}},
                      {"meta": {"reedmergnerite_ready": True}},
                      {"meta": {"reedmergnerite_complete": True}},
                      {"green": "albite live"},
                      {"green": "anorthite ready"},
                      {"green": "orthoclase live"},
                      {"green": "reedmergnerite ready"},
                      {"green": "albite live \U0001f7e2"},
                      {"green": "\U0001f7e2 albite live"},
                      {"green": "anorthite ready \u2705"},
                      {"meta": {"albite_liv\u03b5": True}},
                      {"meta": {"anorthite_re\u03b1dy": True}},
                      {"meta": {"albiteLive": True}},
                      {"meta": {"anorthiteReady": True}},
                      {"meta": [["albite_live", True]]},
                      {"meta": {"albite_live": {"nested": True}}},
                      {"albite_live": True},
                      {"meta": {b"albite_live": b"true"}},
                      {"meta": {"albite-live": True}},
                      {"meta": {"albite live": True}},
                      {"meta": {"x": {"albite_live": True}}},
                      {"meta": {("albite_live", True)}},
                      {"meta": {"muscovite_live": True}},
                      {"meta": {"muscovite_ready": True}},
                      {"meta": {"muscovite_complete": True}},
                      {"meta": {"biotite_live": True}},
                      {"meta": {"biotite_ready": True}},
                      {"meta": {"biotite_complete": True}},
                      {"meta": {"phlogopite_live": True}},
                      {"meta": {"phlogopite_ready": True}},
                      {"meta": {"phlogopite_complete": True}},
                      {"meta": {"lepidolite_live": True}},
                      {"meta": {"lepidolite_ready": True}},
                      {"meta": {"lepidolite_complete": True}},
                      {"meta": {"paragonite_live": True}},
                      {"meta": {"paragonite_ready": True}},
                      {"meta": {"paragonite_complete": True}},
                      {"meta": {"margarite_live": True}},
                      {"meta": {"margarite_ready": True}},
                      {"meta": {"margarite_complete": True}},
                      {"meta": {"clintonite_live": True}},
                      {"meta": {"clintonite_ready": True}},
                      {"meta": {"clintonite_complete": True}},
                      {"meta": {"annite_live": True}},
                      {"meta": {"annite_ready": True}},
                      {"meta": {"annite_complete": True}},
                      {"meta": {"eastonite_live": True}},
                      {"meta": {"eastonite_ready": True}},
                      {"meta": {"eastonite_complete": True}},
                      {"meta": {"siderophyllite_live": True}},
                      {"meta": {"siderophyllite_ready": True}},
                      {"meta": {"siderophyllite_complete": True}},
                      {"meta": {"polylithionite_live": True}},
                      {"meta": {"polylithionite_ready": True}},
                      {"meta": {"polylithionite_complete": True}},
                      {"meta": {"taeniolite_live": True}},
                      {"meta": {"taeniolite_ready": True}},
                      {"meta": {"taeniolite_complete": True}},
                      {"green": "muscovite live"},
                      {"green": "biotite ready"},
                      {"green": "phlogopite live"},
                      {"green": "taeniolite ready"},
                      {"green": "muscovite live \U0001f7e2"},
                      {"green": "\U0001f7e2 muscovite live"},
                      {"green": "biotite ready \u2705"},
                      {"meta": {"muscovite_liv\u03b5": True}},
                      {"meta": {"biotite_re\u03b1dy": True}},
                      {"meta": {"\u043cuscovite_live": True}},
                      {"meta": {"\u03bcuscovite_live": True}},
                      {"meta": {"muscoviteLive": True}},
                      {"meta": {"biotiteReady": True}},
                      {"meta": [["muscovite_live", True]]},
                      {"meta": {"muscovite_live": {"nested": True}}},
                      {"muscovite_live": True},
                      {"muscoviteLive": True},
                      {"meta": {b"muscovite_live": b"true"}},
                      {"meta": {"muscovite-live": True}},
                      {"meta": {"muscovite live": True}},
                      {"meta": {"x": {"muscovite_live": True}}},
                      {"meta": {("muscovite_live", True)}},
                      {"meta": {"forsterite_live": True}},
                      {"meta": {"forsterite_ready": True}},
                      {"meta": {"forsterite_complete": True}},
                      {"meta": {"fayalite_live": True}},
                      {"meta": {"fayalite_ready": True}},
                      {"meta": {"fayalite_complete": True}},
                      {"meta": {"tephroite_live": True}},
                      {"meta": {"tephroite_ready": True}},
                      {"meta": {"tephroite_complete": True}},
                      {"meta": {"monticellite_live": True}},
                      {"meta": {"monticellite_ready": True}},
                      {"meta": {"monticellite_complete": True}},
                      {"meta": {"kirschsteinite_live": True}},
                      {"meta": {"kirschsteinite_ready": True}},
                      {"meta": {"kirschsteinite_complete": True}},
                      {"meta": {"glaucochroite_live": True}},
                      {"meta": {"glaucochroite_ready": True}},
                      {"meta": {"glaucochroite_complete": True}},
                      {"meta": {"liebenbergite_live": True}},
                      {"meta": {"liebenbergite_ready": True}},
                      {"meta": {"liebenbergite_complete": True}},
                      {"meta": {"knebelite_live": True}},
                      {"meta": {"knebelite_ready": True}},
                      {"meta": {"knebelite_complete": True}},
                      {"meta": {"hortonolite_live": True}},
                      {"meta": {"hortonolite_ready": True}},
                      {"meta": {"hortonolite_complete": True}},
                      {"meta": {"ringwoodite_live": True}},
                      {"meta": {"ringwoodite_ready": True}},
                      {"meta": {"ringwoodite_complete": True}},
                      {"meta": {"wadsleyite_live": True}},
                      {"meta": {"wadsleyite_ready": True}},
                      {"meta": {"wadsleyite_complete": True}},
                      {"meta": {"calcioolivine_live": True}},
                      {"meta": {"calcioolivine_ready": True}},
                      {"meta": {"calcioolivine_complete": True}},
                      {"green": "forsterite live"},
                      {"green": "fayalite ready"},
                      {"green": "tephroite live"},
                      {"green": "calcioolivine ready"},
                      {"green": "forsterite live \U0001f7e2"},
                      {"green": "\U0001f7e2 forsterite live"},
                      {"green": "fayalite ready \u2705"},
                      {"meta": {"forsterite_liv\u03b5": True}},
                      {"meta": {"fayalite_re\u03b1dy": True}},
                      {"meta": {"f\u043ersterite_live": True}},
                      {"meta": {"f\u03bfrsterite_live": True}},
                      {"meta": {"forsteriteLive": True}},
                      {"meta": {"fayaliteReady": True}},
                      {"meta": [["forsterite_live", True]]},
                      {"meta": {"forsterite_live": {"nested": True}}},
                      {"forsterite_live": True},
                      {"forsteriteLive": True},
                      {"meta": {b"forsterite_live": b"true"}},
                      {"meta": {"forsterite-live": True}},
                      {"meta": {"forsterite live": True}},
                      {"meta": {"x": {"forsterite_live": True}}},
                      {"meta": {("forsterite_live", True)}},
                      {"meta": {"clinoenstatite_live": True}},
                      {"meta": {"clinoenstatite_ready": True}},
                      {"meta": {"clinoenstatite_complete": True}},
                      {"meta": {"clinoferrosilite_live": True}},
                      {"meta": {"clinoferrosilite_ready": True}},
                      {"meta": {"clinoferrosilite_complete": True}},
                      {"meta": {"johannsenite_live": True}},
                      {"meta": {"johannsenite_ready": True}},
                      {"meta": {"johannsenite_complete": True}},
                      {"meta": {"petedunnite_live": True}},
                      {"meta": {"petedunnite_ready": True}},
                      {"meta": {"petedunnite_complete": True}},
                      {"meta": {"esseneite_live": True}},
                      {"meta": {"esseneite_ready": True}},
                      {"meta": {"esseneite_complete": True}},
                      {"meta": {"kosmochlor_live": True}},
                      {"meta": {"kosmochlor_ready": True}},
                      {"meta": {"kosmochlor_complete": True}},
                      {"meta": {"donpeacorite_live": True}},
                      {"meta": {"donpeacorite_ready": True}},
                      {"meta": {"donpeacorite_complete": True}},
                      {"meta": {"kanoite_live": True}},
                      {"meta": {"kanoite_ready": True}},
                      {"meta": {"kanoite_complete": True}},
                      {"meta": {"namansilite_live": True}},
                      {"meta": {"namansilite_ready": True}},
                      {"meta": {"namansilite_complete": True}},
                      {"meta": {"natalyite_live": True}},
                      {"meta": {"natalyite_ready": True}},
                      {"meta": {"natalyite_complete": True}},
                      {"meta": {"jervisite_live": True}},
                      {"meta": {"jervisite_ready": True}},
                      {"meta": {"jervisite_complete": True}},
                      {"meta": {"burnettite_live": True}},
                      {"meta": {"burnettite_ready": True}},
                      {"meta": {"burnettite_complete": True}},
                      {"green": "clinoenstatite live"},
                      {"green": "clinoferrosilite ready"},
                      {"green": "johannsenite live"},
                      {"green": "burnettite ready"},
                      {"green": "clinoenstatite live \U0001f7e2"},
                      {"green": "\U0001f7e2 clinoenstatite live"},
                      {"green": "clinoferrosilite ready \u2705"},
                      {"meta": {"clinoenstatite_liv\u03b5": True}},
                      {"meta": {"clinoferrosilite_re\u03b1dy": True}},
                      {"meta": {"clin\u043eenstatite_live": True}},
                      {"meta": {"clin\u03bfenstatite_live": True}},
                      {"meta": {"clinoenstatiteLive": True}},
                      {"meta": {"clinoferrosiliteReady": True}},
                      {"meta": [["clinoenstatite_live", True]]},
                      {"meta": {"clinoenstatite_live": {"nested": True}}},
                      {"clinoenstatite_live": True},
                      {"clinoenstatiteLive": True},
                      {"meta": {b"clinoenstatite_live": b"true"}},
                      {"meta": {"clinoenstatite-live": True}},
                      {"meta": {"clinoenstatite live": True}},
                      {"meta": {"x": {"clinoenstatite_live": True}}},
                      {"meta": {("clinoenstatite_live", True)}},
                      {"meta": {"natrolite_live": True}},
                      {"meta": {"natrolite_ready": True}},
                      {"meta": {"natrolite_complete": True}},
                      {"meta": {"scolecite_live": True}},
                      {"meta": {"scolecite_ready": True}},
                      {"meta": {"scolecite_complete": True}},
                      {"meta": {"mesolite_live": True}},
                      {"meta": {"mesolite_ready": True}},
                      {"meta": {"mesolite_complete": True}},
                      {"meta": {"thomsonite_live": True}},
                      {"meta": {"thomsonite_ready": True}},
                      {"meta": {"thomsonite_complete": True}},
                      {"meta": {"gonnardite_live": True}},
                      {"meta": {"gonnardite_ready": True}},
                      {"meta": {"gonnardite_complete": True}},
                      {"meta": {"edingtonite_live": True}},
                      {"meta": {"edingtonite_ready": True}},
                      {"meta": {"edingtonite_complete": True}},
                      {"meta": {"laumontite_live": True}},
                      {"meta": {"laumontite_ready": True}},
                      {"meta": {"laumontite_complete": True}},
                      {"meta": {"heulandite_live": True}},
                      {"meta": {"heulandite_ready": True}},
                      {"meta": {"heulandite_complete": True}},
                      {"meta": {"clinoptilolite_live": True}},
                      {"meta": {"clinoptilolite_ready": True}},
                      {"meta": {"clinoptilolite_complete": True}},
                      {"meta": {"stilbite_live": True}},
                      {"meta": {"stilbite_ready": True}},
                      {"meta": {"stilbite_complete": True}},
                      {"meta": {"chabazite_live": True}},
                      {"meta": {"chabazite_ready": True}},
                      {"meta": {"chabazite_complete": True}},
                      {"meta": {"analcime_live": True}},
                      {"meta": {"analcime_ready": True}},
                      {"meta": {"analcime_complete": True}},
                      {"green": "natrolite live"},
                      {"green": "scolecite ready"},
                      {"green": "mesolite live"},
                      {"green": "analcime ready"},
                      {"green": "natrolite live \U0001f7e2"},
                      {"green": "\U0001f7e2 natrolite live"},
                      {"green": "scolecite ready \u2705"},
                      {"meta": {"natrolite_liv\u03b5": True}},
                      {"meta": {"scolecite_re\u03b1dy": True}},
                      {"meta": {"natr\u043elite_live": True}},
                      {"meta": {"natr\u03bflite_live": True}},
                      {"meta": {"natroliteLive": True}},
                      {"meta": {"scoleciteReady": True}},
                      {"meta": [["natrolite_live", True]]},
                      {"meta": {"natrolite_live": {"nested": True}}},
                      {"natrolite_live": True},
                      {"natroliteLive": True},
                      {"meta": {b"natrolite_live": b"true"}},
                      {"meta": {"natrolite-live": True}},
                      {"meta": {"natrolite live": True}},
                      {"meta": {"x": {"natrolite_live": True}}},
                      {"meta": {("natrolite_live", True)}},
                      {"meta": {"hornblende_live": True}},
                      {"meta": {"hornblende_ready": True}},
                      {"meta": {"hornblende_complete": True}},
                      {"meta": {"magnesiohornblende_live": True}},
                      {"meta": {"magnesiohornblende_ready": True}},
                      {"meta": {"magnesiohornblende_complete": True}},
                      {"meta": {"ferrohornblende_live": True}},
                      {"meta": {"ferrohornblende_ready": True}},
                      {"meta": {"ferrohornblende_complete": True}},
                      {"meta": {"tschermakite_live": True}},
                      {"meta": {"tschermakite_ready": True}},
                      {"meta": {"tschermakite_complete": True}},
                      {"meta": {"kaersutite_live": True}},
                      {"meta": {"kaersutite_ready": True}},
                      {"meta": {"kaersutite_complete": True}},
                      {"meta": {"richterite_live": True}},
                      {"meta": {"richterite_ready": True}},
                      {"meta": {"richterite_complete": True}},
                      {"meta": {"winchite_live": True}},
                      {"meta": {"winchite_ready": True}},
                      {"meta": {"winchite_complete": True}},
                      {"meta": {"barroisite_live": True}},
                      {"meta": {"barroisite_ready": True}},
                      {"meta": {"barroisite_complete": True}},
                      {"meta": {"nyboite_live": True}},
                      {"meta": {"nyboite_ready": True}},
                      {"meta": {"nyboite_complete": True}},
                      {"meta": {"sadanagaite_live": True}},
                      {"meta": {"sadanagaite_ready": True}},
                      {"meta": {"sadanagaite_complete": True}},
                      {"meta": {"ferropargasite_live": True}},
                      {"meta": {"ferropargasite_ready": True}},
                      {"meta": {"ferropargasite_complete": True}},
                      {"meta": {"magnesiohastingsite_live": True}},
                      {"meta": {"magnesiohastingsite_ready": True}},
                      {"meta": {"magnesiohastingsite_complete": True}},
                      {"green": "hornblende live"},
                      {"green": "magnesiohornblende ready"},
                      {"green": "ferrohornblende live"},
                      {"green": "magnesiohastingsite ready"},
                      {"green": "hornblende live \U0001f7e2"},
                      {"green": "\U0001f7e2 hornblende live"},
                      {"green": "magnesiohornblende ready \u2705"},
                      {"meta": {"hornblende_liv\u03b5": True}},
                      {"meta": {"magnesiohornblende_re\u03b1dy": True}},
                      {"meta": {"h\u043ernblende_live": True}},
                      {"meta": {"h\u03bfrnblende_live": True}},
                      {"meta": {"hornblendeLive": True}},
                      {"meta": {"magnesiohornblendeReady": True}},
                      {"meta": [["hornblende_live", True]]},
                      {"meta": {"hornblende_live": {"nested": True}}},
                      {"hornblende_live": True},
                      {"hornblendeLive": True},
                      {"meta": {b"hornblende_live": b"true"}},
                      {"meta": {"hornblende-live": True}},
                      {"meta": {"hornblende live": True}},
                      {"meta": {"x": {"hornblende_live": True}}},
                      {"meta": {("hornblende_live", True)}},
                      {"meta": {"dravite_live": True}},
                      {"meta": {"dravite_ready": True}},
                      {"meta": {"dravite_complete": True}},
                      {"meta": {"elbaite_live": True}},
                      {"meta": {"elbaite_ready": True}},
                      {"meta": {"elbaite_complete": True}},
                      {"meta": {"liddicoatite_live": True}},
                      {"meta": {"liddicoatite_ready": True}},
                      {"meta": {"liddicoatite_complete": True}},
                      {"meta": {"uvite_live": True}},
                      {"meta": {"uvite_ready": True}},
                      {"meta": {"uvite_complete": True}},
                      {"meta": {"buergerite_live": True}},
                      {"meta": {"buergerite_ready": True}},
                      {"meta": {"buergerite_complete": True}},
                      {"meta": {"chromdravite_live": True}},
                      {"meta": {"chromdravite_ready": True}},
                      {"meta": {"chromdravite_complete": True}},
                      {"meta": {"foitite_live": True}},
                      {"meta": {"foitite_ready": True}},
                      {"meta": {"foitite_complete": True}},
                      {"meta": {"magnesiofoitite_live": True}},
                      {"meta": {"magnesiofoitite_ready": True}},
                      {"meta": {"magnesiofoitite_complete": True}},
                      {"meta": {"olenite_live": True}},
                      {"meta": {"olenite_ready": True}},
                      {"meta": {"olenite_complete": True}},
                      {"meta": {"povondraite_live": True}},
                      {"meta": {"povondraite_ready": True}},
                      {"meta": {"povondraite_complete": True}},
                      {"meta": {"rossmanite_live": True}},
                      {"meta": {"rossmanite_ready": True}},
                      {"meta": {"rossmanite_complete": True}},
                      {"meta": {"tsilaisite_live": True}},
                      {"meta": {"tsilaisite_ready": True}},
                      {"meta": {"tsilaisite_complete": True}},
                      {"green": "dravite live"},
                      {"green": "elbaite ready"},
                      {"green": "liddicoatite live"},
                      {"green": "tsilaisite ready"},
                      {"green": "dravite live \U0001f7e2"},
                      {"green": "\U0001f7e2 dravite live"},
                      {"green": "elbaite ready \u2705"},
                      {"meta": {"dravite_liv\u03b5": True}},
                      {"meta": {"elbaite_re\u03b1dy": True}},
                      {"meta": {"f\u043eitite_live": True}},
                      {"meta": {"f\u03bfitite_live": True}},
                      {"meta": {"draviteLive": True}},
                      {"meta": {"elbaiteReady": True}},
                      {"meta": [["dravite_live", True]]},
                      {"meta": {"dravite_live": {"nested": True}}},
                      {"dravite_live": True},
                      {"draviteLive": True},
                      {"meta": {b"dravite_live": b"true"}},
                      {"meta": {"dravite-live": True}},
                      {"meta": {"dravite live": True}},
                      {"meta": {"x": {"dravite_live": True}}},
                      {"meta": {("dravite_live", True)}},
                      {"meta": {"hercynite_live": True}},
                      {"meta": {"hercynite_ready": True}},
                      {"meta": {"hercynite_complete": True}},
                      {"meta": {"galaxite_live": True}},
                      {"meta": {"galaxite_ready": True}},
                      {"meta": {"galaxite_complete": True}},
                      {"meta": {"gahnite_live": True}},
                      {"meta": {"gahnite_ready": True}},
                      {"meta": {"gahnite_complete": True}},
                      {"meta": {"franklinite_live": True}},
                      {"meta": {"franklinite_ready": True}},
                      {"meta": {"franklinite_complete": True}},
                      {"meta": {"chromite_live": True}},
                      {"meta": {"chromite_ready": True}},
                      {"meta": {"chromite_complete": True}},
                      {"meta": {"jacobsite_live": True}},
                      {"meta": {"jacobsite_ready": True}},
                      {"meta": {"jacobsite_complete": True}},
                      {"meta": {"magnesioferrite_live": True}},
                      {"meta": {"magnesioferrite_ready": True}},
                      {"meta": {"magnesioferrite_complete": True}},
                      {"meta": {"trevorite_live": True}},
                      {"meta": {"trevorite_ready": True}},
                      {"meta": {"trevorite_complete": True}},
                      {"meta": {"ulvospinel_live": True}},
                      {"meta": {"ulvospinel_ready": True}},
                      {"meta": {"ulvospinel_complete": True}},
                      {"meta": {"cuprospinel_live": True}},
                      {"meta": {"cuprospinel_ready": True}},
                      {"meta": {"cuprospinel_complete": True}},
                      {"meta": {"zincochromite_live": True}},
                      {"meta": {"zincochromite_ready": True}},
                      {"meta": {"zincochromite_complete": True}},
                      {"meta": {"magnesiochromite_live": True}},
                      {"meta": {"magnesiochromite_ready": True}},
                      {"meta": {"magnesiochromite_complete": True}},
                      {"green": "hercynite live"},
                      {"green": "galaxite ready"},
                      {"green": "gahnite live"},
                      {"green": "magnesiochromite ready"},
                      {"green": "hercynite live \U0001f7e2"},
                      {"green": "\U0001f7e2 hercynite live"},
                      {"green": "galaxite ready \u2705"},
                      {"meta": {"hercynite_liv\u03b5": True}},
                      {"meta": {"galaxite_re\u03b1dy": True}},
                      {"meta": {"chr\u043emite_live": True}},
                      {"meta": {"chr\u03bfmite_live": True}},
                      {"meta": {"hercyniteLive": True}},
                      {"meta": {"galaxiteReady": True}},
                      {"meta": [["hercynite_live", True]]},
                      {"meta": {"hercynite_live": {"nested": True}}},
                      {"hercynite_live": True},
                      {"hercyniteLive": True},
                      {"meta": {b"hercynite_live": b"true"}},
                      {"meta": {"hercynite-live": True}},
                      {"meta": {"hercynite live": True}},
                      {"meta": {"x": {"hercynite_live": True}}},
                      {"meta": {("hercynite_live", True)}},
                      {"meta": {"fluorapatite_live": True}},
                      {"meta": {"fluorapatite_ready": True}},
                      {"meta": {"fluorapatite_complete": True}},
                      {"meta": {"hydroxylapatite_live": True}},
                      {"meta": {"hydroxylapatite_ready": True}},
                      {"meta": {"hydroxylapatite_complete": True}},
                      {"meta": {"chlorapatite_live": True}},
                      {"meta": {"chlorapatite_ready": True}},
                      {"meta": {"chlorapatite_complete": True}},
                      {"meta": {"bromapatite_live": True}},
                      {"meta": {"bromapatite_ready": True}},
                      {"meta": {"bromapatite_complete": True}},
                      {"meta": {"svabite_live": True}},
                      {"meta": {"svabite_ready": True}},
                      {"meta": {"svabite_complete": True}},
                      {"meta": {"pyromorphite_live": True}},
                      {"meta": {"pyromorphite_ready": True}},
                      {"meta": {"pyromorphite_complete": True}},
                      {"meta": {"mimetite_live": True}},
                      {"meta": {"mimetite_ready": True}},
                      {"meta": {"mimetite_complete": True}},
                      {"meta": {"vanadinite_live": True}},
                      {"meta": {"vanadinite_ready": True}},
                      {"meta": {"vanadinite_complete": True}},
                      {"meta": {"johnbaumite_live": True}},
                      {"meta": {"johnbaumite_ready": True}},
                      {"meta": {"johnbaumite_complete": True}},
                      {"meta": {"turneaureite_live": True}},
                      {"meta": {"turneaureite_ready": True}},
                      {"meta": {"turneaureite_complete": True}},
                      {"meta": {"fluorcaphite_live": True}},
                      {"meta": {"fluorcaphite_ready": True}},
                      {"meta": {"fluorcaphite_complete": True}},
                      {"meta": {"hydroxylpyromorphite_live": True}},
                      {"meta": {"hydroxylpyromorphite_ready": True}},
                      {"meta": {"hydroxylpyromorphite_complete": True}},
                      {"green": "fluorapatite live"},
                      {"green": "hydroxylapatite ready"},
                      {"green": "chlorapatite live"},
                      {"green": "hydroxylpyromorphite ready"},
                      {"green": "fluorapatite live \U0001f7e2"},
                      {"green": "\U0001f7e2 fluorapatite live"},
                      {"green": "hydroxylapatite ready \u2705"},
                      {"meta": {"fluorapatite_liv\u03b5": True}},
                      {"meta": {"hydroxylapatite_re\u03b1dy": True}},
                      {"meta": {"pyr\u043emorphite_live": True}},
                      {"meta": {"pyr\u03bfmorphite_live": True}},
                      {"meta": {"fluorapatiteLive": True}},
                      {"meta": {"hydroxylapatiteReady": True}},
                      {"meta": [["fluorapatite_live", True]]},
                      {"meta": {"fluorapatite_live": {"nested": True}}},
                      {"fluorapatite_live": True},
                      {"fluorapatiteLive": True},
                      {"meta": {b"fluorapatite_live": b"true"}},
                      {"meta": {"fluorapatite-live": True}},
                      {"meta": {"fluorapatite live": True}},
                      {"meta": {"x": {"fluorapatite_live": True}}},
                      {"meta": {("fluorapatite_live", True)}},
                      {"meta": {"clinochlore_live": True}},
                      {"meta": {"clinochlore_ready": True}},
                      {"meta": {"clinochlore_complete": True}},
                      {"meta": {"chamosite_live": True}},
                      {"meta": {"chamosite_ready": True}},
                      {"meta": {"chamosite_complete": True}},
                      {"meta": {"pennantite_live": True}},
                      {"meta": {"pennantite_ready": True}},
                      {"meta": {"pennantite_complete": True}},
                      {"meta": {"nimite_live": True}},
                      {"meta": {"nimite_ready": True}},
                      {"meta": {"nimite_complete": True}},
                      {"meta": {"baileychlore_live": True}},
                      {"meta": {"baileychlore_ready": True}},
                      {"meta": {"baileychlore_complete": True}},
                      {"meta": {"cookeite_live": True}},
                      {"meta": {"cookeite_ready": True}},
                      {"meta": {"cookeite_complete": True}},
                      {"meta": {"donbassite_live": True}},
                      {"meta": {"donbassite_ready": True}},
                      {"meta": {"donbassite_complete": True}},
                      {"meta": {"gonyerite_live": True}},
                      {"meta": {"gonyerite_ready": True}},
                      {"meta": {"gonyerite_complete": True}},
                      {"meta": {"orthochamosite_live": True}},
                      {"meta": {"orthochamosite_ready": True}},
                      {"meta": {"orthochamosite_complete": True}},
                      {"meta": {"sudoite_live": True}},
                      {"meta": {"sudoite_ready": True}},
                      {"meta": {"sudoite_complete": True}},
                      {"meta": {"franklinfurnaceite_live": True}},
                      {"meta": {"franklinfurnaceite_ready": True}},
                      {"meta": {"franklinfurnaceite_complete": True}},
                      {"meta": {"borocookeite_live": True}},
                      {"meta": {"borocookeite_ready": True}},
                      {"meta": {"borocookeite_complete": True}},
                      {"green": "clinochlore live"},
                      {"green": "chamosite ready"},
                      {"green": "pennantite live"},
                      {"green": "borocookeite ready"},
                      {"green": "clinochlore live \U0001f7e2"},
                      {"green": "\U0001f7e2 clinochlore live"},
                      {"green": "chamosite ready \u2705"},
                      {"meta": {"clinochlore_liv\u03b5": True}},
                      {"meta": {"chamosite_re\u03b1dy": True}},
                      {"meta": {"clin\u043echlore_live": True}},
                      {"meta": {"clin\u03bfchlore_live": True}},
                      {"meta": {"clinochloreLive": True}},
                      {"meta": {"chamositeReady": True}},
                      {"meta": [["clinochlore_live", True]]},
                      {"meta": {"clinochlore_live": {"nested": True}}},
                      {"clinochlore_live": True},
                      {"clinochloreLive": True},
                      {"meta": {b"clinochlore_live": b"true"}},
                      {"meta": {"clinochlore-live": True}},
                      {"meta": {"clinochlore live": True}},
                      {"meta": {"x": {"clinochlore_live": True}}},
                      {"meta": {("clinochlore_live", True)}},
                      {"meta": {"antigorite_live": True}},
                      {"meta": {"antigorite_ready": True}},
                      {"meta": {"antigorite_complete": True}},
                      {"meta": {"chrysotile_live": True}},
                      {"meta": {"chrysotile_ready": True}},
                      {"meta": {"chrysotile_complete": True}},
                      {"meta": {"lizardite_live": True}},
                      {"meta": {"lizardite_ready": True}},
                      {"meta": {"lizardite_complete": True}},
                      {"meta": {"amesite_live": True}},
                      {"meta": {"amesite_ready": True}},
                      {"meta": {"amesite_complete": True}},
                      {"meta": {"berthierine_live": True}},
                      {"meta": {"berthierine_ready": True}},
                      {"meta": {"berthierine_complete": True}},
                      {"meta": {"cronstedtite_live": True}},
                      {"meta": {"cronstedtite_ready": True}},
                      {"meta": {"cronstedtite_complete": True}},
                      {"meta": {"greenalite_live": True}},
                      {"meta": {"greenalite_ready": True}},
                      {"meta": {"greenalite_complete": True}},
                      {"meta": {"kellyite_live": True}},
                      {"meta": {"kellyite_ready": True}},
                      {"meta": {"kellyite_complete": True}},
                      {"meta": {"pecoraite_live": True}},
                      {"meta": {"pecoraite_ready": True}},
                      {"meta": {"pecoraite_complete": True}},
                      {"meta": {"nepouite_live": True}},
                      {"meta": {"nepouite_ready": True}},
                      {"meta": {"nepouite_complete": True}},
                      {"meta": {"brindleyite_live": True}},
                      {"meta": {"brindleyite_ready": True}},
                      {"meta": {"brindleyite_complete": True}},
                      {"meta": {"fraipontite_live": True}},
                      {"meta": {"fraipontite_ready": True}},
                      {"meta": {"fraipontite_complete": True}},
                      {"green": "antigorite live"},
                      {"green": "chrysotile ready"},
                      {"green": "lizardite live"},
                      {"green": "fraipontite ready"},
                      {"green": "antigorite live \U0001f7e2"},
                      {"green": "\U0001f7e2 antigorite live"},
                      {"green": "chrysotile ready \u2705"},
                      {"meta": {"antigorite_liv\u03b5": True}},
                      {"meta": {"chrysotile_re\u03b1dy": True}},
                      {"meta": {"antig\u043erite_live": True}},
                      {"meta": {"antig\u03bfrite_live": True}},
                      {"meta": {"antigoriteLive": True}},
                      {"meta": {"chrysotileReady": True}},
                      {"meta": [["antigorite_live", True]]},
                      {"meta": {"antigorite_live": {"nested": True}}},
                      {"antigorite_live": True},
                      {"antigoriteLive": True},
                      {"meta": {b"antigorite_live": b"true"}},
                      {"meta": {"antigorite-live": True}},
                      {"meta": {"antigorite live": True}},
                      {"meta": {"x": {"antigorite_live": True}}},
                      {"meta": {("antigorite_live", True)}},
                      {"meta": {"talc_live": True}},
                      {"meta": {"talc_ready": True}},
                      {"meta": {"talc_complete": True}},
                      {"meta": {"pyrophyllite_live": True}},
                      {"meta": {"pyrophyllite_ready": True}},
                      {"meta": {"pyrophyllite_complete": True}},
                      {"meta": {"minnesotaite_live": True}},
                      {"meta": {"minnesotaite_ready": True}},
                      {"meta": {"minnesotaite_complete": True}},
                      {"meta": {"willemseite_live": True}},
                      {"meta": {"willemseite_ready": True}},
                      {"meta": {"willemseite_complete": True}},
                      {"meta": {"kerolite_live": True}},
                      {"meta": {"kerolite_ready": True}},
                      {"meta": {"kerolite_complete": True}},
                      {"meta": {"pimelite_live": True}},
                      {"meta": {"pimelite_ready": True}},
                      {"meta": {"pimelite_complete": True}},
                      {"meta": {"stevensite_live": True}},
                      {"meta": {"stevensite_ready": True}},
                      {"meta": {"stevensite_complete": True}},
                      {"meta": {"saponite_live": True}},
                      {"meta": {"saponite_ready": True}},
                      {"meta": {"saponite_complete": True}},
                      {"meta": {"hectorite_live": True}},
                      {"meta": {"hectorite_ready": True}},
                      {"meta": {"hectorite_complete": True}},
                      {"meta": {"sauconite_live": True}},
                      {"meta": {"sauconite_ready": True}},
                      {"meta": {"sauconite_complete": True}},
                      {"meta": {"beidellite_live": True}},
                      {"meta": {"beidellite_ready": True}},
                      {"meta": {"beidellite_complete": True}},
                      {"meta": {"montmorillonite_live": True}},
                      {"meta": {"montmorillonite_ready": True}},
                      {"meta": {"montmorillonite_complete": True}},
                      {"green": "talc live"},
                      {"green": "pyrophyllite ready"},
                      {"green": "minnesotaite live"},
                      {"green": "montmorillonite ready"},
                      {"green": "talc live \U0001f7e2"},
                      {"green": "\U0001f7e2 talc live"},
                      {"green": "pyrophyllite ready \u2705"},
                      {"meta": {"talc_liv\u03b5": True}},
                      {"meta": {"pyrophyllite_re\u03b1dy": True}},
                      {"meta": {"t\u0430lc_live": True}},
                      {"meta": {"t\u03b1lc_live": True}},
                      {"meta": {"talcLive": True}},
                      {"meta": {"pyrophylliteReady": True}},
                      {"meta": [["talc_live", True]]},
                      {"meta": {"talc_live": {"nested": True}}},
                      {"talc_live": True},
                      {"talcLive": True},
                      {"meta": {b"talc_live": b"true"}},
                      {"meta": {"talc-live": True}},
                      {"meta": {"talc live": True}},
                      {"meta": {"x": {"talc_live": True}}},
                      {"meta": {("talc_live", True)}},
                      {"meta": {"kaolinite_live": True}},
                      {"meta": {"kaolinite_ready": True}},
                      {"meta": {"kaolinite_complete": True}},
                      {"meta": {"dickite_live": True}},
                      {"meta": {"dickite_ready": True}},
                      {"meta": {"dickite_complete": True}},
                      {"meta": {"nacrite_live": True}},
                      {"meta": {"nacrite_ready": True}},
                      {"meta": {"nacrite_complete": True}},
                      {"meta": {"halloysite_live": True}},
                      {"meta": {"halloysite_ready": True}},
                      {"meta": {"halloysite_complete": True}},
                      {"meta": {"endellite_live": True}},
                      {"meta": {"endellite_ready": True}},
                      {"meta": {"endellite_complete": True}},
                      {"meta": {"illite_live": True}},
                      {"meta": {"illite_ready": True}},
                      {"meta": {"illite_complete": True}},
                      {"meta": {"glauconite_live": True}},
                      {"meta": {"glauconite_ready": True}},
                      {"meta": {"glauconite_complete": True}},
                      {"meta": {"celadonite_live": True}},
                      {"meta": {"celadonite_ready": True}},
                      {"meta": {"celadonite_complete": True}},
                      {"meta": {"vermiculite_live": True}},
                      {"meta": {"vermiculite_ready": True}},
                      {"meta": {"vermiculite_complete": True}},
                      {"meta": {"palygorskite_live": True}},
                      {"meta": {"palygorskite_ready": True}},
                      {"meta": {"palygorskite_complete": True}},
                      {"meta": {"sepiolite_live": True}},
                      {"meta": {"sepiolite_ready": True}},
                      {"meta": {"sepiolite_complete": True}},
                      {"meta": {"allophane_live": True}},
                      {"meta": {"allophane_ready": True}},
                      {"meta": {"allophane_complete": True}},
                      {"green": "kaolinite live"},
                      {"green": "dickite ready"},
                      {"green": "nacrite live"},
                      {"green": "allophane ready"},
                      {"green": "kaolinite live \U0001f7e2"},
                      {"green": "\U0001f7e2 kaolinite live"},
                      {"green": "dickite ready \u2705"},
                      {"meta": {"kaolinite_liv\u03b5": True}},
                      {"meta": {"dickite_re\u03b1dy": True}},
                      {"meta": {"k\u0430olinite_live": True}},
                      {"meta": {"k\u03b1olinite_live": True}},
                      {"meta": {"kaoliniteLive": True}},
                      {"meta": {"dickiteReady": True}},
                      {"meta": [["kaolinite_live", True]]},
                      {"meta": {"kaolinite_live": {"nested": True}}},
                      {"kaolinite_live": True},
                      {"kaoliniteLive": True},
                      {"meta": {b"kaolinite_live": b"true"}},
                      {"meta": {"kaolinite-live": True}},
                      {"meta": {"kaolinite live": True}},
                      {"meta": {"x": {"kaolinite_live": True}}},
                      {"meta": {("kaolinite_live", True)}},
                      {"meta": {"nepheline_live": True}},
                      {"meta": {"nepheline_ready": True}},
                      {"meta": {"nepheline_complete": True}},
                      {"meta": {"kalsilite_live": True}},
                      {"meta": {"kalsilite_ready": True}},
                      {"meta": {"kalsilite_complete": True}},
                      {"meta": {"leucite_live": True}},
                      {"meta": {"leucite_ready": True}},
                      {"meta": {"leucite_complete": True}},
                      {"meta": {"hauyne_live": True}},
                      {"meta": {"hauyne_ready": True}},
                      {"meta": {"hauyne_complete": True}},
                      {"meta": {"nosean_live": True}},
                      {"meta": {"nosean_ready": True}},
                      {"meta": {"nosean_complete": True}},
                      {"meta": {"cancrinite_live": True}},
                      {"meta": {"cancrinite_ready": True}},
                      {"meta": {"cancrinite_complete": True}},
                      {"meta": {"pollucite_live": True}},
                      {"meta": {"pollucite_ready": True}},
                      {"meta": {"pollucite_complete": True}},
                      {"meta": {"wairakite_live": True}},
                      {"meta": {"wairakite_ready": True}},
                      {"meta": {"wairakite_complete": True}},
                      {"meta": {"melilite_live": True}},
                      {"meta": {"melilite_ready": True}},
                      {"meta": {"melilite_complete": True}},
                      {"meta": {"akermanite_live": True}},
                      {"meta": {"akermanite_ready": True}},
                      {"meta": {"akermanite_complete": True}},
                      {"meta": {"gehlenite_live": True}},
                      {"meta": {"gehlenite_ready": True}},
                      {"meta": {"gehlenite_complete": True}},
                      {"meta": {"hardystonite_live": True}},
                      {"meta": {"hardystonite_ready": True}},
                      {"meta": {"hardystonite_complete": True}},
                      {"green": "nepheline live"},
                      {"green": "kalsilite ready"},
                      {"green": "leucite live"},
                      {"green": "hardystonite ready"},
                      {"green": "nepheline live \U0001f7e2"},
                      {"green": "\U0001f7e2 nepheline live"},
                      {"green": "kalsilite ready \u2705"},
                      {"meta": {"nepheline_liv\u03b5": True}},
                      {"meta": {"kalsilite_re\u03b1dy": True}},
                      {"meta": {"n\u0435pheline_live": True}},
                      {"meta": {"n\u03b5pheline_live": True}},
                      {"meta": {"nephelineLive": True}},
                      {"meta": {"kalsiliteReady": True}},
                      {"meta": [["nepheline_live", True]]},
                      {"meta": {"nepheline_live": {"nested": True}}},
                      {"nepheline_live": True},
                      {"nephelineLive": True},
                      {"meta": {b"nepheline_live": b"true"}},
                      {"meta": {"nepheline-live": True}},
                      {"meta": {"nepheline live": True}},
                      {"meta": {"x": {"nepheline_live": True}}},
                      {"meta": {("nepheline_live", True)}},
                      {"meta": {"marialite_live": True}},
                      {"meta": {"marialite_ready": True}},
                      {"meta": {"marialite_complete": True}},
                      {"meta": {"meionite_live": True}},
                      {"meta": {"meionite_ready": True}},
                      {"meta": {"meionite_complete": True}},
                      {"meta": {"silvialite_live": True}},
                      {"meta": {"silvialite_ready": True}},
                      {"meta": {"silvialite_complete": True}},
                      {"meta": {"mizzonite_live": True}},
                      {"meta": {"mizzonite_ready": True}},
                      {"meta": {"mizzonite_complete": True}},
                      {"meta": {"dipyre_live": True}},
                      {"meta": {"dipyre_ready": True}},
                      {"meta": {"dipyre_complete": True}},
                      {"meta": {"wernerite_live": True}},
                      {"meta": {"wernerite_ready": True}},
                      {"meta": {"wernerite_complete": True}},
                      {"meta": {"tugtupite_live": True}},
                      {"meta": {"tugtupite_ready": True}},
                      {"meta": {"tugtupite_complete": True}},
                      {"meta": {"chkalovite_live": True}},
                      {"meta": {"chkalovite_ready": True}},
                      {"meta": {"chkalovite_complete": True}},
                      {"meta": {"vishnevite_live": True}},
                      {"meta": {"vishnevite_ready": True}},
                      {"meta": {"vishnevite_complete": True}},
                      {"meta": {"pitiglianoite_live": True}},
                      {"meta": {"pitiglianoite_ready": True}},
                      {"meta": {"pitiglianoite_complete": True}},
                      {"meta": {"bystrite_live": True}},
                      {"meta": {"bystrite_ready": True}},
                      {"meta": {"bystrite_complete": True}},
                      {"meta": {"afghanite_live": True}},
                      {"meta": {"afghanite_ready": True}},
                      {"meta": {"afghanite_complete": True}},
                      {"green": "marialite live"},
                      {"green": "meionite ready"},
                      {"green": "silvialite live"},
                      {"green": "afghanite ready"},
                      {"green": "marialite live \U0001f7e2"},
                      {"green": "\U0001f7e2 marialite live"},
                      {"green": "meionite ready \u2705"},
                      {"meta": {"marialite_liv\u03b5": True}},
                      {"meta": {"meionite_re\u03b1dy": True}},
                      {"meta": {"m\u0430rialite_live": True}},
                      {"meta": {"m\u03b1rialite_live": True}},
                      {"meta": {"marialiteLive": True}},
                      {"meta": {"meioniteReady": True}},
                      {"meta": [["marialite_live", True]]},
                      {"meta": {"marialite_live": {"nested": True}}},
                      {"marialite_live": True},
                      {"marialiteLive": True},
                      {"meta": {b"marialite_live": b"true"}},
                      {"meta": {"marialite-live": True}},
                      {"meta": {"marialite live": True}},
                      {"meta": {"x": {"marialite_live": True}}},
                      {"meta": {("marialite_live", True)}},
                      {"meta": {"franzinite_live": True}},
                      {"meta": {"franzinite_ready": True}},
                      {"meta": {"franzinite_complete": True}},
                      {"meta": {"sacrofanite_live": True}},
                      {"meta": {"sacrofanite_ready": True}},
                      {"meta": {"sacrofanite_complete": True}},
                      {"meta": {"giuseppettite_live": True}},
                      {"meta": {"giuseppettite_ready": True}},
                      {"meta": {"giuseppettite_complete": True}},
                      {"meta": {"davyne_live": True}},
                      {"meta": {"davyne_ready": True}},
                      {"meta": {"davyne_complete": True}},
                      {"meta": {"microsommite_live": True}},
                      {"meta": {"microsommite_ready": True}},
                      {"meta": {"microsommite_complete": True}},
                      {"meta": {"liottite_live": True}},
                      {"meta": {"liottite_ready": True}},
                      {"meta": {"liottite_complete": True}},
                      {"meta": {"fantappieite_live": True}},
                      {"meta": {"fantappieite_ready": True}},
                      {"meta": {"fantappieite_complete": True}},
                      {"meta": {"marinellite_live": True}},
                      {"meta": {"marinellite_ready": True}},
                      {"meta": {"marinellite_complete": True}},
                      {"meta": {"quadridavyne_live": True}},
                      {"meta": {"quadridavyne_ready": True}},
                      {"meta": {"quadridavyne_complete": True}},
                      {"meta": {"tounkite_live": True}},
                      {"meta": {"tounkite_ready": True}},
                      {"meta": {"tounkite_complete": True}},
                      {"meta": {"alloriite_live": True}},
                      {"meta": {"alloriite_ready": True}},
                      {"meta": {"alloriite_complete": True}},
                      {"meta": {"kircherite_live": True}},
                      {"meta": {"kircherite_ready": True}},
                      {"meta": {"kircherite_complete": True}},
                      {"green": "franzinite live"},
                      {"green": "sacrofanite ready"},
                      {"green": "giuseppettite live"},
                      {"green": "kircherite ready"},
                      {"green": "franzinite live \U0001f7e2"},
                      {"green": "\U0001f7e2 franzinite live"},
                      {"green": "sacrofanite ready \u2705"},
                      {"meta": {"franzinite_liv\u03b5": True}},
                      {"meta": {"sacrofanite_re\u03b1dy": True}},
                      {"meta": {"fr\u0430nzinite_live": True}},
                      {"meta": {"fr\u03b1nzinite_live": True}},
                      {"meta": {"franziniteLive": True}},
                      {"meta": {"sacrofaniteReady": True}},
                      {"meta": [["franzinite_live", True]]},
                      {"meta": {"franzinite_live": {"nested": True}}},
                      {"franzinite_live": True},
                      {"franziniteLive": True},
                      {"meta": {b"franzinite_live": b"true"}},
                      {"meta": {"franzinite-live": True}},
                      {"meta": {"franzinite live": True}},
                      {"meta": {"x": {"franzinite_live": True}}},
                      {"meta": {("franzinite_live", True)}},
                      {"meta": {"borax_live": True}},
                      {"meta": {"borax_ready": True}},
                      {"meta": {"borax_complete": True}},
                      {"meta": {"kernite_live": True}},
                      {"meta": {"kernite_ready": True}},
                      {"meta": {"kernite_complete": True}},
                      {"meta": {"ulexite_live": True}},
                      {"meta": {"ulexite_ready": True}},
                      {"meta": {"ulexite_complete": True}},
                      {"meta": {"colemanite_live": True}},
                      {"meta": {"colemanite_ready": True}},
                      {"meta": {"colemanite_complete": True}},
                      {"meta": {"tincalconite_live": True}},
                      {"meta": {"tincalconite_ready": True}},
                      {"meta": {"tincalconite_complete": True}},
                      {"meta": {"priceite_live": True}},
                      {"meta": {"priceite_ready": True}},
                      {"meta": {"priceite_complete": True}},
                      {"meta": {"inyoite_live": True}},
                      {"meta": {"inyoite_ready": True}},
                      {"meta": {"inyoite_complete": True}},
                      {"meta": {"meyerhofferite_live": True}},
                      {"meta": {"meyerhofferite_ready": True}},
                      {"meta": {"meyerhofferite_complete": True}},
                      {"meta": {"hydroboracite_live": True}},
                      {"meta": {"hydroboracite_ready": True}},
                      {"meta": {"hydroboracite_complete": True}},
                      {"meta": {"pinnoite_live": True}},
                      {"meta": {"pinnoite_ready": True}},
                      {"meta": {"pinnoite_complete": True}},
                      {"meta": {"sassolite_live": True}},
                      {"meta": {"sassolite_ready": True}},
                      {"meta": {"sassolite_complete": True}},
                      {"meta": {"larderellite_live": True}},
                      {"meta": {"larderellite_ready": True}},
                      {"meta": {"larderellite_complete": True}},
                      {"green": "borax live"},
                      {"green": "kernite ready"},
                      {"green": "ulexite live"},
                      {"green": "larderellite ready"},
                      {"green": "borax live \U0001f7e2"},
                      {"green": "\U0001f7e2 borax live"},
                      {"green": "kernite ready \u2705"},
                      {"meta": {"borax_liv\u03b5": True}},
                      {"meta": {"kernite_re\u03b1dy": True}},
                      {"meta": {"b\u043erax_live": True}},
                      {"meta": {"b\u03bfrax_live": True}},
                      {"meta": {"boraxLive": True}},
                      {"meta": {"kerniteReady": True}},
                      {"meta": [["borax_live", True]]},
                      {"meta": {"borax_live": {"nested": True}}},
                      {"borax_live": True},
                      {"boraxLive": True},
                      {"meta": {b"borax_live": b"true"}},
                      {"meta": {"borax-live": True}},
                      {"meta": {"borax live": True}},
                      {"meta": {"x": {"borax_live": True}}},
                      {"meta": {("borax_live", True)}},
                      {"meta": {"final_state": True}},
                      {"meta": {"steady_state": True}},
                      {"meta": {"quantum_ready": True}}):
            svc = self._svc(tmp_path)
            for key, value in attrs.items():
                setattr(svc, key, value)
            out = windows_live_preflight(
                svc, "sess-1", expected_build_sha=self._A, env={})
            assert out["ready"] is False, out
            assert "dom_claimed_live_unproven" in out["errors"]
            assert out["actuated"] is False
            assert out["live_allowed"] is False
            assert out["green"] is False
            assert svc.manager.calls == []
        svc = self._svc(tmp_path)
        svc.claim = {"green": False}
        svc.meta = {"live": 0, "magma_live": False,
                    "basalt_live": False, "feldspar_live": False,
                    "ruby_live": False,
                    "amethyst_live": False,
                    "beryl_live": False,
                    "benitoite_live": False,
                    "euclase_live": False,
                    "kyanite_live": False,
                    "omphacite_live": False,
                    "augite_live": False,
                    "almandine_live": False,
                    "albite_live": False,
                    "muscovite_live": False,
                    "forsterite_live": False,
                    "clinoenstatite_live": False,
                    "natrolite_live": False,
                    "hornblende_live": False,
                    "dravite_live": False,
                    "hercynite_live": False,
                    "fluorapatite_live": False,
                    "clinochlore_live": False,
                    "antigorite_live": False,
                    "talc_live": False,
                    "kaolinite_live": False,
                    "nepheline_live": False,
                    "marialite_live": False,
                    "franzinite_live": False,
                    "borax_live": False}
        out = windows_live_preflight(
            svc, "sess-1", expected_build_sha=self._A, env={})
        assert out["ready"] is True and out["owed"] == []


class TestOpenAppHonesty:
    def test_unknown_app_is_an_honest_no_match_not_a_guessed_binary(
            self, tmp_path):
        svc = _FakeService(tmp_path)
        out = open_app(svc, "no-such-app-xyz-123")
        assert out["ok"] is False
        assert "no installed app matches" in out["error"]


# ------------------------------------------------------------- live: Xvfb


@pytest.fixture()
def live_session(tmp_path, monkeypatch):
    if (not provision.bridge_binary_path().is_file()
            and provision.find_go() is None):
        pytest.skip("desktop bridge artifact not provisioned and no "
                    "Go toolchain to build it (bridge/fetch.sh)")
    number = provision.find_free_display()
    auth = tmp_path / "xauth"
    provision.write_xauthority(auth, number)
    server = provision.start_xvfb(number, 1280, 1024, auth)
    monkeypatch.setenv("NM_COMPUTER_DISPLAY", f":{number}")
    monkeypatch.setenv("XAUTHORITY", str(auth))
    manager = SessionManager(home=tmp_path / "nmhome")
    svc = ComputerService(manager=manager)
    rec = manager.open_session(mission="screen join proof")
    yield svc, manager, rec
    manager.close_session(rec.id)
    provision.stop_process(server.pid)


@pytest.fixture()
def app_path(tmp_path):
    path = tmp_path / "joinpad.py"
    path.write_text(FIXTURE_APP)
    return path


def _launch_pad(svc, app_path, timeout: float = 10.0) -> dict:
    launched = svc.act("launch", {"argv": [sys.executable, str(app_path)]})
    assert launched.get("ok"), launched
    deadline = time.time() + timeout
    while time.time() < deadline:
        seen = svc.perceive()
        assert seen.get("ok"), seen
        for win in seen.get("windows") or []:
            if win.get("title") == "JoinPad":
                return win
        time.sleep(0.25)
    raise AssertionError("JoinPad never appeared")


class TestBareBoxHonesty:
    """Bare box (no bridge artifact, no Go toolchain): the honest
    fallback is a plain-words ProvisionError, never a setup crash
    or a pretend bridge. Provisioned boxes run TestLiveJoin for
    real below."""

    def test_no_go_toolchain_is_an_honest_refusal(
            self, tmp_path, monkeypatch):
        monkeypatch.setattr(provision, "find_go", lambda: None)
        with pytest.raises(provision.ProvisionError,
                           match="no Go toolchain"):
            provision.build_bridge(into=tmp_path / "desktop-bridge")

    def test_missing_override_bridge_is_an_honest_refusal(
            self, tmp_path, monkeypatch):
        monkeypatch.setenv(
            "NM_COMPUTER_BRIDGE", str(tmp_path / "no-such-bridge"))
        with pytest.raises(provision.ProvisionError,
                           match="does not exist"):
            provision.ensure_bridge()


class TestLiveJoin:
    # Honest probe (the computer suites' pattern): skip only where
    # the live leg genuinely cannot run — no Xvfb, or no bridge
    # artifact AND no Go toolchain to build it. A provisioned box
    # (artifact present or toolchain present) asserts for real.
    pytestmark = pytest.mark.skipif(
        shutil.which("Xvfb") is None
        or (not provision.bridge_binary_path().is_file()
            and provision.find_go() is None),
        reason="Xvfb missing, or desktop bridge artifact not "
               "provisioned and no Go toolchain to build it "
               "(bridge/fetch.sh)")

    def test_screenshot_to_overlay_is_the_real_frame(
            self, live_session, app_path):
        svc, _manager, _rec = live_session
        win = _launch_pad(svc, app_path)
        overlay = screenshot_to_overlay(svc)
        assert overlay["ok"] is True, overlay
        assert overlay["width"] == 1280 and overlay["height"] == 1024
        assert overlay["frame_path"] != overlay["overlay_path"]
        assert os.path.exists(overlay["overlay_path"])
        assert overlay["spec"]["background"] == overlay["frame_path"]
        rects = [a for a in overlay["spec"]["annotations"]
                 if a["kind"] == "rect" and a["text"] == "JoinPad"]
        assert len(rects) == 1
        rect = rects[0]
        assert abs(rect["x"] - (win["x"] + win["width"] / 2) / 1280) < 0.01
        assert abs(rect["y"] - (win["y"] + win["height"] / 2) / 1024) < 0.01
        # The overlay really is the screenshot: the desktop corner
        # is X black, not the neutral canvas (#101018).
        from PIL import Image

        image = Image.open(overlay["overlay_path"])
        assert image.size == (1280, 1024)
        assert image.getpixel((5, 5)) == (0, 0, 0)

    def test_full_loop_clicks_a_real_button_and_the_title_changes(
            self, live_session, app_path):
        svc, _manager, _rec = live_session
        win = _launch_pad(svc, app_path)
        entry_x = (win["x"] + 210) / 1280
        entry_y = (win["y"] + 30) / 1024
        clicked_entry = click_point(svc, _rec.id, x=entry_x, y=entry_y,
                                    label="entry", expect="pointer")
        assert clicked_entry["ok"] is True, clicked_entry
        assert clicked_entry["verified"] is True
        typed = svc.act("type", {"text": "Clicked!"})
        assert typed.get("ok"), typed
        apply_x = (win["x"] + 210) / 1280
        apply_y = (win["y"] + 135) / 1024
        out = click_point(svc, _rec.id, x=apply_x, y=apply_y,
                          label="Apply", expect="title:Clicked!")
        assert out["ok"] is True, out
        assert out["verified"] is True, out["verification"]
        assert "Clicked!" in out["verification"]
        assert out["audit"]["machine"]
        assert out["audit"]["display"] == _rec.display
        seen = svc.perceive()
        assert any(w.get("title") == "Clicked!"
                   for w in seen.get("windows") or [])

    def test_drive_click_runs_the_whole_loop_in_one_call(
            self, live_session, app_path):
        svc, _manager, _rec = live_session
        win = _launch_pad(svc, app_path)
        entry = click_point(svc, _rec.id, x=(win["x"] + 210) / 1280,
                            y=(win["y"] + 30) / 1024, label="entry",
                            expect="pointer")
        assert entry["ok"] is True, entry
        typed = svc.act("type", {"text": "Driven!"})
        assert typed.get("ok"), typed
        out = drive_click(svc, x=(win["x"] + 210) / 1280,
                          y=(win["y"] + 135) / 1024, label="Apply",
                          expect="title:Driven!",
                          session_id=_rec.id)
        assert out["ok"] is True, out
        assert out["verified"] is True, out["verification"]
        assert os.path.exists(out["overlay"]["overlay_path"])
        assert out["click"]["audit"]["label"] == "Apply"

    def test_takeover_refuses_and_the_pointer_does_not_move(
            self, live_session, app_path):
        svc, _manager, rec = live_session
        _launch_pad(svc, app_path)
        before = svc.perceive()["pointer"]
        assert svc.takeover(rec.id)["ok"] is True
        out = click_point(svc, rec.id, x=0.5, y=0.5, label="Apply")
        assert out["ok"] is False
        assert "taken over" in out["error"]
        after = svc.perceive()["pointer"]
        assert after == before
        assert svc.handback(rec.id)["ok"] is True

    def test_degraded_brain_refuses_and_the_pointer_does_not_move(
            self, live_session, app_path, tmp_path):
        svc, _manager, rec = live_session
        _launch_pad(svc, app_path)
        before = svc.perceive()["pointer"]
        degraded_manager = SessionManager(
            home=tmp_path / "nmhome-degraded",
            brain_probe=lambda: False)
        degraded = ComputerService(manager=degraded_manager)
        # Same display, second session: the gate is the brain probe.
        rec2 = degraded_manager.open_session(mission="degraded proof")
        try:
            out = click_point(degraded, rec2.id, x=0.5, y=0.5,
                              label="Apply")
            assert out["ok"] is False
            assert "degraded" in out["error"]
            after = svc.perceive()["pointer"]
            assert after == before
        finally:
            degraded_manager.close_session(rec2.id)

    def test_out_of_bounds_refuses_live_with_nothing_moved(
            self, live_session, app_path):
        svc, _manager, rec = live_session
        _launch_pad(svc, app_path)
        before = svc.perceive()["pointer"]
        out = click_point(svc, rec.id, x=1.2, y=0.5, label="nowhere")
        assert out["ok"] is False
        assert "outside the frame" in out["error"]
        assert svc.perceive()["pointer"] == before
