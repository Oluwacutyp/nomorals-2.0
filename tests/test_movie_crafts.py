"""The movie path runs on the crafts: FilmProject timeline + EffectCraft.

Failing-first for the movie-through-the-crafts lane: the director
(``nomorals.media.videogen.movie_film``) did not exist before this lane.
The /movie command keeps its shape; underneath, the flat HTML renderer
is replaced by a real FilmProject (scenes as composition clips,
dialogue on the caption track, camera as keyframed layer tracks,
transitions from the film set, grade + catalog effects per scene)
rendered through ``film/render.py``.
"""

from __future__ import annotations

import pytest

from nomorals.media.effects import list_effects
from nomorals.media.videogen.movie_film import (
    SCENE_LOOKS,
    TITLE_LEAD,
    TRANSITION_CYCLE,
    build_movie_project,
    movie_scene_page,
)
from nomorals.media.videogen.movie_scenes import movie_html

TITLE = "Crafts Test"
CHARACTERS = [
    {"name": "Ana", "color": "#ff7a59", "pose": "wave"},
    {"name": "Ben", "color": "#4aa3ff", "pose": "idle"},
]
SCENES = [
    {
        "set": "park",
        "lines": [
            {"speaker": "Ana", "text": "Hello Ben.", "expression": "smile"},
            {"speaker": "Ben", "text": "Hello Ana.", "expression": "smile"},
        ],
    },
    {
        "set": "room",
        "lines": [
            {"speaker": "Ana", "text": "We are inside now.",
             "expression": "surprised"},
        ],
        # Camera keys are movie_html's shape: (offset, x, y, w, h) in
        # page coords — a 2x close-up on the frame centre from t=1.0.
        "camera": [
            (1.0, 320.0, 180.0, 640.0, 360.0),
        ],
    },
]


def _tracks(project):
    return {t.name: t for t in project.tracks}


def test_build_movie_project_structure():
    """Scenes become composition clips, dialogue the caption track."""
    build = build_movie_project(TITLE, CHARACTERS, SCENES)
    project = build["project"]
    tracks = _tracks(project)
    assert set(tracks) == {"Scenes", "Titles", "Dialogue"}
    scenes = tracks["Scenes"]
    assert len(scenes.items) == 2
    assert all(c.kind == "composition" for c in scenes.items)
    assert scenes.items[0].at == 0.0
    assert scenes.items[1].at == pytest.approx(scenes.items[0].duration)
    # Transitions cycle the film set, one between each pair of scenes.
    assert [tr.kind for tr in project.transitions] == [
        TRANSITION_CYCLE[0]]
    assert project.transitions[0].duration == pytest.approx(0.5)
    # Title card on the title track, one caption clip per dialogue line.
    assert len(tracks["Titles"].items) == 1
    assert tracks["Titles"].items[0].text == TITLE
    assert len(tracks["Dialogue"].items) == 3
    assert tracks["Dialogue"].items[0].words[0]["text"].startswith("Ana:")
    # One marker per scene start.
    assert [m.time for m in project.markers] == [
        0.0, pytest.approx(scenes.items[0].duration)]
    # Every scene carries a grade + catalog effects, all real names.
    known = set(list_effects())
    for clip in scenes.items:
        assert clip.grade is not None
        assert clip.effects, "a scene with no catalog effects is a stub"
        for eff in clip.effects:
            assert eff["name"] in known


def test_scene_looks_come_from_the_catalog():
    """No look names an effect that does not exist."""
    known = set(list_effects())
    assert set(SCENE_LOOKS) == {"park", "room"}
    for look in SCENE_LOOKS.values():
        for eff in look["effects"]:
            assert eff["name"] in known


def test_camera_keys_become_keyframed_layer_tracks():
    """The room close-up key is a keyframed scale/position track."""
    build = build_movie_project(TITLE, CHARACTERS, SCENES)
    room = build["compositions"]["scene-1"]
    layer = room.layers[0]
    assert layer.kind == "html"
    tracks = layer.transform
    assert {"scale", "position_x", "position_y"} <= set(tracks)
    scale = tracks["scale"]
    # Wide at the scene start, 1280/640 = 2x at the close-up key (t=1.0).
    assert scale.sample(0.0) == pytest.approx(1.0)
    assert scale.sample(1.0) == pytest.approx(2.0)
    # Position centres the (320, 180) window at the key.
    assert tracks["position_x"].sample(1.0) == pytest.approx(-640.0)
    assert tracks["position_y"].sample(1.0) == pytest.approx(-360.0)


def test_scene_page_has_no_subtitle_pill_or_camera_js():
    """The page is one clip source: no pill, no viewBox camera, no mast."""
    page = movie_scene_page(TITLE, CHARACTERS, SCENES[0])
    assert 'id="subtitle"' not in page["html"]
    assert "updateCamera" not in page["html"]
    assert "mast" not in page["html"]
    assert "Ana" in page["html"] and "Hello Ben." in page["html"]
    assert page["dialogue"][0]["start"] == 0.0
    assert page["duration"] > 0.0


def test_dialogue_windows_match_the_flat_path():
    """The same script gets the same dialogue windows either way —
    shifted by the title lead on the film path.

    The flat path has no title card, so its first line starts at
    0. The film opens on the title for TITLE_LEAD seconds while the
    characters walk in, so its windows are the flat windows moved
    later by exactly the lead — the voice still lands in the same
    windows the mouth moves in, on both paths.
    """
    flat = movie_html(TITLE, CHARACTERS, SCENES)
    build = build_movie_project(TITLE, CHARACTERS, SCENES)
    flat_windows = [(d["start"], d["end"]) for d in flat["dialogue"]]
    new_windows = [(d["start"], d["end"]) for d in build["dialogue"]]
    assert new_windows == [(s + TITLE_LEAD, e + TITLE_LEAD)
                           for s, e in flat_windows]


def test_unknown_effect_is_refused_not_silently_dropped():
    """An effect name outside the catalog is an error, never a skip."""
    bad = [dict(SCENES[0]), dict(SCENES[1])]
    bad[0] = dict(bad[0], effects=[{"name": "no_such_effect"}])
    with pytest.raises(ValueError, match="no_such_effect"):
        build_movie_project(TITLE, CHARACTERS, bad)


def test_unknown_speaker_or_set_is_refused():
    """A line from someone not in the cast, or a set that does not
    exist, is an error at build time — not a blank frame at render."""
    with pytest.raises(ValueError, match="not in the cast"):
        build_movie_project(TITLE, CHARACTERS, [dict(
            SCENES[0], lines=[{"speaker": "Zed", "text": "Hi."}])])
    with pytest.raises(ValueError, match="set"):
        build_movie_project(TITLE, CHARACTERS, [dict(SCENES[0], set="moon")])
