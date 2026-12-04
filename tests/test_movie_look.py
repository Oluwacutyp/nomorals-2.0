"""The movie's picture: anime characters, a title that leaves,
no name tags, sets with depth — the look lane's contract.

The crafts lane proved the timeline; this file pins the picture:
characters are a real anime rig (not stick figures), the title
card is gone before the first line speaks, no name label floats
over any head, and the sets carry light, shadow and texture.
"""
from __future__ import annotations

import json

from nomorals.media.animation.model import Easing, MotionTrack
from nomorals.media.videogen.anime_characters import anime_character_svg
from nomorals.media.videogen.movie_animation import (
    build_character_document,
    evaluate_character_document,
)
from nomorals.media.videogen.movie_film import TITLE_LEAD, build_movie_project
from nomorals.media.videogen.movie_scenes import (
    _background_svg,
    movie_characters_for,
    movie_html,
    movie_scene_page,
)

CAST = movie_characters_for(["Ana", "Ben"])
PARK = {"set": "park", "lines": [
    {"speaker": "Ana", "text": "Hello Ben, welcome here.",
     "expression": "smile", "pose": "standing"},
    {"speaker": "Ben", "text": "Hello Ana, bright day today.",
     "expression": "neutral", "pose": "standing"},
]}
ROOM = {"set": "room", "lines": [
    {"speaker": "Ana", "text": "Now we are inside.",
     "expression": "surprised", "pose": "standing"},
]}


def _stage(html: str) -> str:
    """The page's SVG stage only — the mast/subtitle are HTML."""
    return html.split('id="stage"')[1].split("</svg>")[0]


def test_anime_character_is_a_rig_not_stick_figures():
    svg = anime_character_svg(CAST[0])
    for fragment in ("head-ana", "torso-ana", "arm-l-upper-ana",
                     "arm-r-fore-ana", "leg-l-thigh-ana",
                     "leg-r-shin-ana", "mouth-curve-ana",
                     "mouth-open-ana", "brows-serious-ana"):
        assert fragment in svg, fragment
    # A face, not a circle: big anime eyes with iris + highlights,
    # a tapered jaw, hair with a fringe — and cel shading (flat
    # shade shapes at partial opacity, the anime look).
    assert svg.count("ellipse") >= 6
    assert 'opacity="0.5"' in svg or 'opacity="0.55"' in svg


def test_no_name_tags_on_screen():
    for page in (movie_html("Crafts Prove", CAST, [PARK, ROOM]),
                 movie_scene_page("Crafts Prove", CAST, PARK, slot=3.0)):
        assert "<text" not in _stage(page["html"])
    # The names still exist — in the dialogue data the subtitle
    # pill and the caption track read, never as a label on a head.
    flat = movie_html("Crafts Prove", CAST, [PARK, ROOM])
    assert '"speaker": "Ana"' in flat["html"]
    assert '"speaker": "Ben"' in flat["html"]


def test_title_lead_ends_before_the_first_line():
    build = build_movie_project("Crafts Prove", CAST, [PARK, ROOM])
    assert build["dialogue"][0]["start"] == TITLE_LEAD
    assert TITLE_LEAD == 1.5
    titles = [t for t in build["project"].tracks
              if t.kind == "title"]
    assert titles, "no title track"
    title_clips = titles[0].items
    assert len(title_clips) == 1
    assert title_clips[0].duration == TITLE_LEAD
    # Scene 0's page carries the lead: its dialogue starts after it.
    page = movie_scene_page("Crafts Prove", CAST, PARK, slot=3.0,
                            lead=TITLE_LEAD)
    assert page["dialogue"][0]["start"] == TITLE_LEAD
    assert page["duration"] == TITLE_LEAD + 2 * 3.0
    # Scene 1 has no lead — it starts talking at once.
    page2 = movie_scene_page("Crafts Prove", CAST, ROOM, slot=3.0)
    assert page2["dialogue"][0]["start"] == 0.0


def test_characters_walk_in_during_the_lead_and_gesture():
    lines = [{"speaker": "Ana", "text": "Hello Ben.",
              "expression": "smile", "pose": "standing",
              "start": 1.5, "end": 4.5, "speak": 1.6},
             {"speaker": "Ben", "text": "Hello Ana.",
              "expression": "neutral", "pose": "standing",
              "start": 4.5, "end": 7.5, "speak": 1.6}]
    # The motion table comes from the character's AniCraft document
    # now (movie_animation), not from hand-rolled tracks — the
    # contract is the same: walk in, settle, raise the inner arm.
    doc = build_character_document(
        "ana", lines=lines, fps=12.0, duration=7.5, lead=1.5,
        home_x=427.0, enter_from="left", facing="right")
    motion = evaluate_character_document(doc, int(7.5 * 12) + 1)
    root = motion["root"]
    # Off-frame at the open, home by the time the first line starts.
    assert root[0][0] < 0
    assert root[18][0] == 427.0
    # Legs swing while walking, then settle.
    thigh = motion["rot"]["leg-l-thigh"]
    assert any(abs(v) > 5 for v in thigh[:18])
    assert all(v == 0.0 for v in thigh[22:])
    # The speaker's inner arm raises through her line.
    inner = motion["rot"]["arm-r-upper"]
    assert min(inner[19:40]) < -20
    # The table is time-indexed: one root per frame at 12 fps.
    assert len(root) == int(7.5 * 12) + 1


def test_motion_track_same_frame_keys_with_different_easings():
    # Breathing + a gesture can both key frame 0 at value 0 with
    # different easings — value_at must not fall through to
    # comparing Easing objects (no order defined).
    track = MotionTrack(property="rotation", keys=[
        (0, 0.0, Easing.named("sine-in-out")),
        (0, 0.0, Easing.named("quad-in-out")),
        (12, 4.0, Easing.named("quad-in-out")),
    ])
    assert track.value_at(0) == 0.0
    assert track.value_at(12) == 4.0
    assert 0.0 < track.value_at(6) < 4.0


def test_sets_carry_light_shadow_and_texture():
    park = _background_svg("park")
    assert "url(#tex-grass)" in park
    assert park.count('fill="#000000" opacity="0.18"') >= 1  # shadows
    assert 'fill="#ffd94a"' in park  # sun + glow
    room = _background_svg("room")
    for fragment in ("url(#tex-plaster)", "url(#tex-floor)",
                     "url(#tex-rug)", 'fill="#ffd94a"'):
        assert fragment in room, fragment
    # The window's light shaft reaches the floor.
    assert "<polygon" in room
    # Both pages embed the texture defs the sets reference.
    page = movie_scene_page("Crafts Prove", CAST, PARK, slot=3.0)
    assert "tex-grass" in page["html"] and "tex-plaster" in page["html"]


def test_flat_movie_keeps_motion_and_dialogue_windows():
    scene = movie_html("Crafts Prove", CAST, [PARK, ROOM])
    assert "MOTION" in scene["html"] and "applyMotion" in scene["html"]
    assert scene["dialogue"][0]["start"] == 0.0
    assert scene["duration"] > 0
    # The flat path's characters stand at home (no lead to walk in):
    # the motion table's first root is the cast's home x.
    start = scene["html"].index("const MOTION = ") + len("const MOTION = ")
    end = scene["html"].index(";", start)
    motion = json.loads(scene["html"][start:end])
    assert abs(motion["ana"]["root"][0][0] - CAST[0]["x"]) < 0.1
