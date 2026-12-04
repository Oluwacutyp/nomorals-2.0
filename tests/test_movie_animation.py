"""The movie's motion is an AniCraft document, not hand-rolled tracks.

movie_animation builds one AnimationDocument per character (motion
tweens for walk-in / walk cycle / breathing / gestures / nods,
shape tweens for the mouths) plus a camera document per scene,
and evaluates them per frame into the table the scene page applies.
These tests pin that: the document builds, the table carries the
new mid-take motion (approach + walk cycle), the camera eases, the
mouths morph, and the film path's keyframed camera agrees with the
flat path's baked camera by construction.
"""
from __future__ import annotations

from nomorals.media.animation.eval import _camera_at
from nomorals.media.animation.model import Easing
from nomorals.media.edit_engine.keyframes import _ease_in_out
from nomorals.media.videogen.movie_animation import (
    _camera_value,
    build_camera_table,
    build_character_document,
    evaluate_character_document,
)
from nomorals.media.videogen.movie_film import _camera_tracks

LINES = [
    {"speaker": "Ana", "text": "Hello Ben.", "expression": "smile",
     "pose": "pointing", "start": 1.5, "end": 4.5, "speak": 1.6},
    {"speaker": "Ben", "text": "Hello Ana.", "expression": "neutral",
     "pose": "standing", "start": 4.5, "end": 7.5, "speak": 1.6},
]


def _ana_doc(other_x: float | None = 853.0):
    return build_character_document(
        "ana", lines=LINES, fps=12.0, duration=7.5, lead=1.5,
        home_x=427.0, enter_from="left", facing="right",
        other_x=other_x)


def _ana_table(other_x: float | None = 853.0):
    return evaluate_character_document(_ana_doc(other_x),
                                       int(7.5 * 12) + 1)


def test_document_carries_motion_tweens_and_shape_tweens():
    doc = _ana_doc()
    scene = doc.scene()
    names = [ly.name for ly in scene.timeline.layers]
    assert "root" in names
    assert "leg-l-thigh" in names and "arm-r-upper" in names
    assert "mouth-curve" in names and "mouth-open" in names
    root = next(ly for ly in scene.timeline.layers if ly.name == "root")
    assert root.keyframes[0].motion is not None
    assert root.keyframes[0].motion.target == \
        root.keyframes[0].elements[0].id
    curve = next(ly for ly in scene.timeline.layers
                 if ly.name == "mouth-curve")
    assert curve.keyframes[0].tween is not None
    assert curve.keyframes[0].tween.kind == "shape"


def test_speaker_steps_toward_the_listener_mid_line():
    table = _ana_table()
    root = table["root"]
    # Home through the lead, then a step toward Ben (home 427 ->
    # 475) while Ana speaks, and back home after.
    assert root[18][0] == 427.0
    assert max(r[0] for r in root[19:]) == 475.0
    assert root[-1][0] == 427.0
    # No listener, no step: the same document without other_x stands.
    still = _ana_table(other_x=None)
    assert all(r[0] == 427.0 for r in still["root"][18:])


def test_legs_cycle_while_approaching():
    table = _ana_table()
    thigh = table["rot"]["leg-l-thigh"]
    # Walk peaks during the approach transit (frames 19-24), not
    # just during the lead-in.
    assert any(abs(v) > 5 for v in thigh[19:25])
    # And they settle again once home — the return transit ends at
    # frame 43 with its settle at 47.
    assert all(v == 0.0 for v in thigh[48:])


def test_pointing_peak_and_head_tilt():
    table = _ana_table()
    assert min(table["rot"]["arm-r-upper"][19:40]) == -52.0
    # Pointing brings the forearm to -18, not to the chin.
    assert min(table["rot"]["arm-r-fore"][19:40]) <= -15.0
    assert max(table["rot"]["head"][19:40]) == 4.0


def test_thinking_pose_brings_hand_to_chin():
    lines = [{"speaker": "Ana", "text": "Hmm, let me think.",
              "expression": "neutral", "pose": "thinking",
              "start": 1.5, "end": 4.5, "speak": 1.6}]
    doc = build_character_document(
        "ana", lines=lines, fps=12.0, duration=4.5, lead=1.5,
        home_x=427.0, enter_from="left", facing="right", other_x=853.0)
    table = evaluate_character_document(doc, int(4.5 * 12) + 1)
    assert min(table["rot"]["arm-r-fore"][19:40]) <= -90.0


def test_mouth_morphs_instead_of_popping():
    table = _ana_table()
    mouth = table["mouth"]
    curves = {m["curve"] for m in mouth}
    opens = {m["open"] for m in mouth}
    # Many distinct paths: the mouth is interpolated, not swapped.
    assert len(curves) > 1
    assert len(opens) > 1
    # A mid-morph frame exists: partway open, both opacities partial.
    assert any(0.0 < m["curve_op"] < 1.0
               and 0.0 < m["open_op"] < 1.0 for m in mouth)
    # The smile shows on the curve once Ana stops speaking but her
    # line still runs — frame 38 is the smile keyframe itself, so
    # the path is exact there; later frames morph toward the next
    # state, which is the tween working, not a pop.
    assert mouth[38]["curve"].startswith("M-8.0,-22.0")
    # The closed mouth is still a straight line at y=-20.
    assert mouth[0]["curve"].startswith("M-7.0,-20.0")
    assert mouth[0]["curve_op"] == 1.0
    assert mouth[0]["open_op"] == 0.0


def test_character_with_nothing_to_say_stands():
    doc = build_character_document(
        "ana", lines=[], fps=12.0, duration=3.0, lead=0.0,
        home_x=427.0, enter_from="none", facing="right")
    table = evaluate_character_document(doc, int(3.0 * 12) + 1)
    assert all(r[0] == 427.0 for r in table["root"])
    assert all(v == 0.0 for v in table["rot"]["leg-l-thigh"])
    assert all(v == 0.0 for v in table["rot"]["arm-r-upper"])
    assert all(m["curve_op"] == 1.0 and m["open_op"] == 0.0
               for m in table["mouth"])


def test_camera_table_eases_in_and_out():
    table = build_camera_table([(1.0, 320.0, 180.0, 640.0, 360.0)],
                               duration=7.5, fps=12.0)
    assert table[0] == [0.0, 0.0, 1280.0, 720.0]
    assert table[12] == [320.0, 180.0, 640.0, 360.0]
    # Quad-in-out at local 0.25 is 0.125, not linear 0.25: the pan
    # starts slow (wide box) and ends slow (narrow box).
    assert table[3][2] == 1137.8
    assert table[9][2] == 682.7
    # A scene with no keys opens wide the whole time.
    assert build_camera_table([], duration=1.0, fps=12.0)[0] == [
        0.0, 0.0, 1280.0, 720.0]


def test_camera_easing_matches_the_edit_engine_curve():
    # The flat path bakes AniCraft quad-in-out; the film path keys
    # the edit engine's ease_in_out — the two curves must be the
    # same function, or the paths would disagree mid-pan.
    ani = Easing.named("quad-in-out")
    for i in range(21):
        t = i / 20
        assert ani.apply(t) == _ease_in_out(t)


def test_camera_helper_matches_the_organ():
    # _camera_value mirrors eval._camera_at; if the organ changes,
    # this fails loudly instead of silently diverging.
    from nomorals.media.animation.model import AnimationDocument

    doc = AnimationDocument.create("cam", width=1280, height=720,
                                   fps=12.0)
    layer = doc.scene().timeline.add_layer("camera", kind="camera")
    kf0 = layer.add_keyframe(0, 12)
    kf0.camera = {"x": 0.0, "y": 0.0, "zoom": 1.0}
    kf1 = layer.add_keyframe(12, 12)
    kf1.camera = {"x": 320.0, "y": 180.0, "zoom": 2.0}
    kf0.tween_to(kf1, easing=Easing.named("quad-in-out"))
    for f in (0, 3, 6, 9, 12, 18, 24):
        assert _camera_value(layer, f) == _camera_at(layer, f)


def test_film_camera_tracks_agree_with_the_baked_table():
    scene = {"camera": [(1.0, 320.0, 180.0, 640.0, 360.0)]}
    tracks = _camera_tracks(scene, 640, 360)
    baked = build_camera_table([(1.0, 320.0, 180.0, 640.0, 360.0)],
                               duration=7.5, fps=12.0)
    # Endpoints agree exactly; mid-pan the film track's eased scale
    # equals the baked table's scale (1280 / w) at the same frame.
    for f in (0, 3, 6, 9, 12):
        t = f / 12.0
        scale = tracks["scale"].sample(t)
        assert abs(scale - 1280.0 / baked[f][2]) < 0.01, (f, scale)
    # The film tracks ease, they do not lerp linearly.
    assert all(k.easing == "ease_in_out" for k in tracks["scale"].keys)
