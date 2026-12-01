"""Manim-class presets — write-on, axes-and-plot, transform, vector-arrows.

Lane 88. The preset registry already carried four named presets
(equation-walkthrough, diagram-build, code-trace, chart-build — lane
85); this file pins the four Manim-class additions and the engine
work under them: the Write reveal on equation lines, the axes
drawing themselves in on chart scenes, the transform kind (one shape
becoming the next), and the vector-arrow diagram.

When the engine is not usable here (no Pillow/numpy), the frame
tests fail honestly — these presets render through the PIL design
engine, never a browser, so there is no skip for a missing browser.
"""
from __future__ import annotations

import pytest
from PIL import Image

from nomorals.media.motion_studio._core import probe_duration
from nomorals.media.motion_studio.explainers import (
    frame_image,
    validate_design,
)
from nomorals.media.videogen import VideogenError
from nomorals.media.videogen.narration import scene_narration
from nomorals.media.videogen.presets import (
    PRESETS,
    build_preset,
    list_presets,
    render_preset,
)

SIZE = (640, 360)

NEW_NAMES = ("write-on", "axes-and-plot", "transform", "vector-arrows")
ALL_NAMES = ("equation-walkthrough", "diagram-build", "code-trace",
             "chart-build", *NEW_NAMES)


def _lit(img: Image.Image) -> int:
    """Pixels brighter than the dark board — lit content."""
    import numpy as np

    arr = np.asarray(img.convert("RGB")).astype(int)
    return int((arr.sum(axis=2) > 120).sum())


# -- the registry ---------------------------------------------------------------

def test_list_presets_names_all_eight():
    names = {p["name"] for p in list_presets()}
    assert names == set(ALL_NAMES)
    assert set(PRESETS) == set(ALL_NAMES)
    for entry in list_presets():
        assert entry["description"]
        assert entry["params"]


def test_build_preset_unknown_names_all_eight():
    with pytest.raises(VideogenError) as excinfo:
        build_preset("no-such-preset", lines="a | b")
    for name in ALL_NAMES:
        assert name in str(excinfo.value)


# -- write-on -------------------------------------------------------------------

def test_write_on_builds_valid_equation_with_write_flag():
    design = build_preset("write-on", equation="x^2 + 2x + 1",
                          result="(x + 1)^2",
                          title="Complete the square")
    spec = validate_design(design)
    assert spec["kind"] == "equation"
    assert spec["title"] == "Complete the square"
    assert spec["steps"] == 2
    assert spec["lines"][0]["text"] == "x^2 + 2x + 1"
    assert spec["lines"][0]["write"] is True
    assert spec["lines"][0]["box"] is False
    assert spec["lines"][1]["text"] == "(x + 1)^2"
    assert spec["lines"][1]["box"] is True


def test_write_on_without_result_is_one_step():
    design = build_preset("write-on", equation="E = mc^2")
    spec = validate_design(design)
    assert spec["steps"] == 1
    assert spec["lines"][0]["write"] is True


def test_write_on_needs_an_equation():
    with pytest.raises(VideogenError, match="write-on needs"):
        build_preset("write-on", equation="   ")


def test_write_on_reveals_character_by_character():
    """Early in the write window only a prefix is on screen."""
    design = build_preset("write-on", equation="x^2 + 2x + 1",
                          result="(x + 1)^2")
    early = frame_image(design, SIZE, 0.3, 5.0)
    late = frame_image(design, SIZE, 2.4, 5.0)
    assert early.tobytes() != late.tobytes()
    # The late frame (full equation written) carries more lit
    # content than the early frame (a few characters in).
    assert _lit(late) > _lit(early)


def test_write_on_narration_speaks_equation_then_result():
    design = build_preset("write-on", equation="x^2 + 2x + 1",
                          result="(x + 1)^2",
                          title="Complete the square")
    segments = scene_narration(design, duration=5.0)
    assert [s["step"] for s in segments] == [0, 1]
    assert "Complete the square" in segments[0]["text"]
    assert "x^2 + 2x + 1" in segments[0]["text"]
    assert "(x + 1)^2" in segments[1]["text"]


# -- axes-and-plot ---------------------------------------------------------------

def test_axes_and_plot_builds_valid_chart_with_axes_draw():
    design = build_preset("axes-and-plot",
                          series="Jan:3, Feb:5, Mar:4, Apr:8",
                          xlabel="month", ylabel="sales",
                          title="Sales")
    spec = validate_design(design)
    assert spec["kind"] == "chart"
    assert spec["chart"] == "line"
    assert spec.get("axes_draw") is True
    assert spec.get("xlabel") == "month"
    assert spec.get("ylabel") == "sales"
    # Step 0 is the axes drawing in; the four points build from
    # step 1 — five steps in all.
    assert spec["steps"] == 5
    assert [p["step"] for p in spec["series"]] == [1, 2, 3, 4]


def test_axes_and_plot_bar_is_allowed():
    design = build_preset("axes-and-plot", series="a:3, b:5",
                          chart="bar")
    assert validate_design(design)["chart"] == "bar"


def test_axes_and_plot_bad_chart_refused():
    with pytest.raises(VideogenError, match="axes-and-plot 'chart'"):
        build_preset("axes-and-plot", series="a:3", chart="pie")


def test_axes_and_plot_needs_a_series():
    with pytest.raises(VideogenError, match="non-empty 'series'"):
        build_preset("axes-and-plot", series="")


def test_axes_draw_in_before_the_curve():
    """The axes-only frame carries far less than the finished plot."""
    design = build_preset("axes-and-plot",
                          series="Jan:3, Feb:5, Mar:4, Apr:8")
    axes_only = frame_image(design, SIZE, 0.2, 5.0)
    full = frame_image(design, SIZE, 4.8, 5.0)
    assert axes_only.tobytes() != full.tobytes()
    assert _lit(full) > _lit(axes_only)


def test_axes_and_plot_narration_opens_with_the_title():
    """Step 0 is the axes (no labels) — the title still opens."""
    design = build_preset("axes-and-plot",
                          series="Jan:3, Feb:5", title="Sales")
    segments = scene_narration(design, duration=5.0)
    assert segments[0]["step"] == 0
    assert segments[0]["text"] == "Sales"
    assert [s["step"] for s in segments] == [0, 1, 2]


def test_static_chart_axes_are_unchanged():
    """A chart without axes_draw still bakes its axes at t=0."""
    design = build_preset("chart-build", series="a:3, b:5")
    spec = validate_design(design)
    assert spec.get("axes_draw") is False
    assert spec["steps"] == 2
    early = frame_image(design, SIZE, 0.05, 2.0)
    # The axes (grid + labels) are on screen from the first frame.
    assert _lit(early) > 500


# -- transform -------------------------------------------------------------------

def test_transform_builds_valid_scene():
    design = build_preset("transform",
                          stages="box:square | circle:circle",
                          title="Morph")
    spec = validate_design(design)
    assert spec["kind"] == "transform"
    assert spec["title"] == "Morph"
    assert spec["steps"] == 2
    assert [s["shape"] for s in spec["stages"]] == ["box", "circle"]
    assert [s["label"] for s in spec["stages"]] == ["square", "circle"]


def test_transform_needs_two_stages():
    with pytest.raises(VideogenError, match="at least two stages"):
        build_preset("transform", stages="box:square")


def test_transform_bad_shape_refused():
    with pytest.raises(VideogenError, match="shape must be"):
        build_preset("transform",
                     stages="triangle:tri | circle:circle")


def test_transform_frames_morph_hold_to_hold():
    """Hold, morph, hold — three distinct frames."""
    design = build_preset("transform",
                          stages="box:square | circle:circle")
    hold_a = frame_image(design, SIZE, 0.5, 5.0)
    morph = frame_image(design, SIZE, 2.4, 5.0)
    hold_b = frame_image(design, SIZE, 4.5, 5.0)
    assert hold_a.tobytes() != morph.tobytes()
    assert morph.tobytes() != hold_b.tobytes()
    assert hold_a.tobytes() != hold_b.tobytes()


def test_transform_narration_names_the_morph():
    design = build_preset("transform",
                          stages="box:square | circle:circle",
                          title="Morph")
    segments = scene_narration(design, duration=5.0)
    assert [s["step"] for s in segments] == [0, 1]
    assert "square" in segments[0]["text"]
    assert "becomes circle" in segments[1]["text"]


def test_transform_engine_refuses_one_stage():
    from nomorals.media.motion_studio._core import MotionStudioError

    # The message names the stage count — on the base this whole kind
    # is refused as "not an explainer engine", so this test fails
    # there (failing-first) and passes here for the right reason.
    with pytest.raises(MotionStudioError, match="at least two stages"):
        validate_design({"engine": "transform", "kind": "transform",
                         "stages": [{"shape": "box", "label": "one"}]})


# -- vector-arrows ---------------------------------------------------------------

def test_vector_arrows_builds_valid_diagram():
    design = build_preset("vector-arrows",
                          vectors="east:0 | north:90 | north-east:45",
                          title="Vectors")
    spec = validate_design(design)
    assert spec["kind"] == "diagram"
    assert spec["title"] == "Vectors"
    assert len(spec["nodes"]) == 4  # origin + three tips
    assert len(spec["edges"]) == 3
    assert spec["steps"] == 4
    origin = spec["nodes"][0]
    assert (origin["x"], origin["y"]) == (0.5, 0.5)
    tips = {n["label"]: (n["x"], n["y"]) for n in spec["nodes"][1:]}
    # East points right, north points up (screen y grows down).
    assert tips["east"][0] > 0.5 and abs(tips["east"][1] - 0.5) < 0.01
    assert tips["north"][1] < 0.5 and abs(tips["north"][0] - 0.5) < 0.01


def test_vector_arrows_needs_vectors():
    with pytest.raises(VideogenError, match="vector-arrows needs"):
        build_preset("vector-arrows", vectors="")


def test_vector_arrows_bad_angle_refused():
    with pytest.raises(VideogenError, match="could not read a number"):
        build_preset("vector-arrows", vectors="east:sideways")


def test_vector_arrows_frames_build_arrow_by_arrow():
    design = build_preset("vector-arrows",
                          vectors="east:0 | north:90")
    early = frame_image(design, SIZE, 0.2, 5.0)
    late = frame_image(design, SIZE, 4.8, 5.0)
    assert early.tobytes() != late.tobytes()
    assert _lit(late) > _lit(early)


# -- renders: real MP4s, preset named in the result ------------------------------

@pytest.mark.parametrize("name,kwargs", [
    ("write-on", {"equation": "x^2 + 2x + 1", "result": "(x + 1)^2",
                  "title": "Complete the square"}),
    ("axes-and-plot", {"series": "Jan:3, Feb:5, Mar:4, Apr:8",
                       "xlabel": "month", "ylabel": "sales",
                       "title": "Sales"}),
    ("transform", {"stages": "box:square | circle:circle",
                   "title": "Morph"}),
    ("vector-arrows", {"vectors": "east:0 | north:90",
                       "title": "Vectors"}),
])
def test_render_preset_renders_a_real_mp4(tmp_path, name, kwargs):
    out = tmp_path / f"{name}.mp4"
    res = render_preset(name, duration_s=2.0, fps=12.0, size=SIZE,
                        out=str(out), narrate=False, **kwargs)
    assert res.engine == "code"
    assert res.meta["preset"] == name
    assert name in res.note
    assert out.is_file() and out.stat().st_size > 1000
    assert abs(probe_duration(str(out)) - 2.0) < 0.4


# -- chat surface: /video explain -----------------------------------------------

def test_chat_video_explain_usage_lists_new_presets():
    from nomorals.agents.partner.runtime_media import RuntimeMediaMixin

    reply = RuntimeMediaMixin._control_video_explain(object(), "")
    assert "usage" in reply
    for name in NEW_NAMES:
        assert name in reply


def test_chat_video_explain_unknown_preset_names_all_eight():
    from nomorals.agents.partner.runtime_media import RuntimeMediaMixin

    reply = RuntimeMediaMixin._control_video_explain(
        object(), "no-such-preset something")
    assert "unknown" in reply
    for name in ALL_NAMES:
        assert name in reply


@pytest.mark.parametrize("tail", [
    "write-on x^2 + 2x + 1 --result \"(x + 1)^2\" --seconds 1 --silent",
    "axes-and-plot Jan:3, Feb:5 --seconds 1 --silent",
    "transform box:square | circle:circle --seconds 1 --silent",
    "vector-arrows east:0 | north:90 --seconds 1 --silent",
])
def test_chat_video_explain_renders_new_preset(tmp_path, monkeypatch,
                                               tail):
    from nomorals.agents.partner.runtime_media import RuntimeMediaMixin

    monkeypatch.setenv("HOME", str(tmp_path))
    reply = RuntimeMediaMixin._control_video_explain(object(), tail)
    assert "code" in reply
    path = reply.splitlines()[0][2:].strip()
    assert path.endswith(".mp4")
    assert (tmp_path / ".nomorals" / "videos"
            / path.split("/")[-1]).is_file()


# -- CLI surface: nm video explain -----------------------------------------------

@pytest.mark.parametrize("name,content,extra", [
    ("write-on", "x^2 + 2x + 1", {"result": "(x + 1)^2"}),
    ("axes-and-plot", "Jan:3, Feb:5", {}),
    ("transform", "box:square | circle:circle", {}),
    ("vector-arrows", "east:0 | north:90", {}),
])
def test_cli_explain_renders_real(tmp_path, name, content, extra):
    import argparse

    from nomorals.cmdline.commands.video import _cmd_explain

    out = tmp_path / f"cli-{name}.mp4"
    args = argparse.Namespace(
        preset=name, content=content, values="", title="",
        result=extra.get("result", ""), chart="", xlabel="",
        ylabel="", seconds=1.0, silent=True, out=str(out))
    assert _cmd_explain(args, None) == 0
    assert out.is_file() and out.stat().st_size > 1000


def test_cli_explain_unknown_preset_errors():
    import argparse

    from nomorals.cmdline.commands.video import _cmd_explain

    args = argparse.Namespace(
        preset="nope", content="x", values="", title="", result="",
        chart="", xlabel="", ylabel="", seconds=1.0, silent=True,
        out="")
    assert _cmd_explain(args, None) != 0
