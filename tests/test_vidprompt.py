"""Vidprompt: six-part prompt, stitch cap, frame check honesty."""

from nomorals.media.director.vidprompt import (
    build_prompt, check_frames, parse_request, render_check,
    render_prompt)
from nomorals.social.chat.control import (
    COMMAND_DETAILS, CONTROL_COMMANDS, LIST_GROUPS, LIST_ONELINERS,
    PUBLIC_COMMANDS)


def test_parse_duration_and_default():
    assert parse_request("15s a dancer") == (15.0, "a dancer")
    assert parse_request("a dancer") == (10.0, "a dancer")


def test_six_parts_present():
    vp = build_prompt("a dancer in neon Lagos rain, tracking shot", 15)
    assert list(vp.parts) == [
        "Subject", "Scene", "Action/timeline", "Camera",
        "Light/style", "Continuity"]
    assert "tracking" in vp.parts["Camera"]
    assert "neon" in vp.parts["Light/style"]
    assert "no face-lock is guaranteed" in vp.parts["Continuity"]
    assert vp.segments == [] and vp.warnings == []


def test_over_30_stitches_with_anchors():
    vp = build_prompt("a boat crossing the lagoon", 75)
    assert [s["duration_s"] for s in vp.segments] == [30, 30, 15]
    assert vp.segments[1]["anchor"] == "last frame of segment 1"
    assert "single-take cap" in vp.warnings[0]
    assert "3 stitched segments" in render_prompt(vp)


def test_empty_idea_refused():
    try:
        build_prompt("  ")
    except ValueError:
        return
    raise AssertionError("empty idea must refuse")


def test_check_missing_clip_unavailable(tmp_path):
    rec = check_frames(str(tmp_path / "nope.mp4"), 10)
    assert rec["status"] == "unavailable"
    assert "not found" in rec["notes"]
    assert "🚫" in render_check(rec)


def test_check_ok_with_injected_seams(tmp_path):
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"fake")
    rec = check_frames(
        str(clip), 10,
        extract_fn=lambda p, count: {
            "frames": [f"f{i}.jpg" for i in range(count)],
            "backend": "fake"},
        probe_fn=lambda p: 10.4)
    assert rec["status"] == "ok" and len(rec["frames"]) == 5


def test_check_duration_mismatch_named(tmp_path):
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"fake")
    rec = check_frames(
        str(clip), 30,
        extract_fn=lambda p, count: {"frames": ["f.jpg"]},
        probe_fn=lambda p: 9.0)
    assert rec["status"] == "mismatch"
    assert "9.0s != expected 30s" in rec["notes"]


def test_check_no_ffprobe_unverified_not_pass(tmp_path):
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"fake")
    rec = check_frames(
        str(clip), 10,
        extract_fn=lambda p, count: {"frames": ["f.jpg"]},
        probe_fn=lambda p: None)
    assert rec["status"] == "unavailable"
    assert "duration unverified" in rec["notes"]


def test_registry_owner_only_and_listed():
    assert "vidprompt" in CONTROL_COMMANDS
    assert "vidprompt" not in PUBLIC_COMMANDS
    assert "vidprompt" in COMMAND_DETAILS
    assert "vidprompt" in LIST_ONELINERS
    grouped = [c for _name, cmds in LIST_GROUPS for c in cmds]
    assert grouped.count("vidprompt") == 1
