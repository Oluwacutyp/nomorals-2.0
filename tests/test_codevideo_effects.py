"""Slice C proof tests — TikTok/CapCut effects, transitions, caption
animations, and the product-clip flow.

Every new registry row gets a real render that is QA-checked: the
output probes clean (duration/resolution), decodes with zero ffmpeg
errors, and the effect/transition/caption is *visible* in the pixels
(frame statistics move versus the source / across the boundary —
not just a registry row that exists).

Fixtures are generated (lavfi testsrc2 / solid colours / a PIL
product photo) — no committed media. Small canvases (320×240/480)
keep the suite fast; the product clip renders at 320×480 to prove
the flow, the production canvas is 1080×1920 by default.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import numpy as np
import pytest

from nomorals.media.edit_engine import (
    Clip,
    TextLayer,
    Transition,
    apply_effect,
    assemble_segments,
    is_overlap,
    list_effects,
    list_transitions,
)
from nomorals.media.edit_engine.text import layer_to_ass
from nomorals.media_edit.captions import (
    Word,
    animation_prefix,
    burn_captions,
    caption_animations,
    caption_styles,
    slide_move_tag,
    words_to_ass,
)
from nomorals.media_edit.productclip import product_clip
from nomorals.media_edit.videos import MediaEditError, run_ffmpeg, video_probe

NEEDS_FFMPEG = pytest.mark.skipif(
    os.system("ffmpeg -hide_banner -version > /dev/null 2>&1") != 0,
    reason="ffmpeg not installed",
)

# ---------------------------------------------------------------------------
# fixtures / pixel helpers
# ---------------------------------------------------------------------------


@pytest.fixture()
def workdir(tmp_path):
    d = tmp_path / "codevideo-c"
    d.mkdir()
    return d


def _src(workdir, name="src.mp4", seconds=2.0, w=320, h=240):
    """Moving, detailed source — every effect must visibly change it."""
    p = workdir / name
    run_ffmpeg(["-f", "lavfi", "-i",
                f"testsrc2=duration={seconds}:size={w}x{h}:rate=30",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", str(p)],
               duration=seconds)
    return p


def _solid(workdir, name, color, seconds=2.0, w=320, h=240):
    p = workdir / name
    run_ffmpeg(["-f", "lavfi", "-i",
                f"color=c={color}:s={w}x{h}:d={seconds}:r=30",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", str(p)],
               duration=seconds)
    return p


def _photo(workdir, name="product.png", w=540, h=960):
    """A fake product photo: gradient backdrop + a product block."""
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (w, h))
    px = img.load()
    for y in range(h):
        for x in range(w):
            px[x, y] = (20 + x * 180 // w, 40 + y * 120 // h, 90)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([w // 4, h // 3, 3 * w // 4, 2 * h // 3],
                        radius=30, fill=(240, 200, 60),
                        outline=(255, 255, 255), width=6)
    d.ellipse([w // 2 - 40, h // 3 + 40, w // 2 + 40, h // 3 + 120],
              fill=(30, 30, 30))
    p = workdir / name
    img.save(p)
    return p


def _frame(path, t, w=320, h=240):
    """One frame as an RGB numpy array (exact seek, single frame)."""
    r = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", str(path),
         "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24",
         "-s", f"{w}x{h}", "-"],
        capture_output=True, check=True)
    return np.frombuffer(r.stdout, dtype=np.uint8).reshape(h, w, 3)


def _mean_abs_diff(a, b):
    return float(np.mean(np.abs(a.astype(np.int16)
                                - b.astype(np.int16))))


def _decodes_clean(path):
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path),
                        "-f", "null", "-"], capture_output=True, text=True)
    assert r.returncode == 0, f"decode failed: {r.stderr[:300]}"
    assert r.stderr.strip() == "", f"decode errors: {r.stderr[:300]}"


def _qa_render(path, *, min_duration=1.5, width=320, height=240):
    """The shared QA proof: probe + decode + non-empty output."""
    info = video_probe(path)
    assert info["width"] == width and info["height"] == height
    assert info["duration"] >= min_duration
    assert Path(path).stat().st_size > 0
    _decodes_clean(path)
    return info


def _words():
    return [Word(0.0, 0.5, "hello"), Word(0.5, 1.0, "world"),
            Word(1.0, 1.5, "from"), Word(1.5, 2.0, "devon")]


# ---------------------------------------------------------------------------
# 1. TikTok-style effects — one render + pixel proof each
# ---------------------------------------------------------------------------

#: effect → (apply kwargs, frame time where the effect must be visible)
_NEW_EFFECTS = {
    "glitch_burst": ({}, 0.5),
    "blur_in": ({}, 0.1),    # heavy blur at the start
    "blur_out": ({}, 1.9),   # heavy blur at the end
    "spin": ({}, 1.0),       # half a turn in
    "vhs": ({}, 0.5),
    "mirror": ({}, 0.5),
    "strobe": ({}, 0.05),    # bright half-cycle at 6 Hz
    "pixelate": ({}, 0.5),
}


class TestTikTokEffectsRender:
    @NEEDS_FFMPEG
    @pytest.mark.parametrize("effect", sorted(_NEW_EFFECTS))
    def test_new_effect_renders_and_shows(self, workdir, effect):
        src = _src(workdir)
        params, t = _NEW_EFFECTS[effect]
        out = apply_effect(src, effect,
                           out=workdir / f"{effect}.mp4",
                           seed=5, **params)["output"]
        _qa_render(out)
        # the effect must be visible in the pixels at time t
        diff = _mean_abs_diff(_frame(src, t), _frame(out, t))
        assert diff > 2.0, f"{effect}: frame at {t}s barely differs " \
                           f"from source (mean abs diff {diff:.2f})"

    @NEEDS_FFMPEG
    def test_blur_in_fades_out_and_blur_out_fades_in(self, workdir):
        """The ramps go opposite ways: blur_in is sharp at the end,
        blur_out is sharp at the start."""
        src = _src(workdir)
        bi = apply_effect(src, "blur_in",
                          out=workdir / "bi.mp4")["output"]
        bo = apply_effect(src, "blur_out",
                          out=workdir / "bo.mp4")["output"]
        # blur_in: end frame ≈ source (sharp); start frame far off
        assert _mean_abs_diff(_frame(src, 1.9), _frame(bi, 1.9)) < 4.0
        assert _mean_abs_diff(_frame(src, 0.1), _frame(bi, 0.1)) > 2.0
        # blur_out: the mirror image
        assert _mean_abs_diff(_frame(src, 0.1), _frame(bo, 0.1)) < 4.0
        assert _mean_abs_diff(_frame(src, 1.9), _frame(bo, 1.9)) > 2.0

    @NEEDS_FFMPEG
    def test_velocity_ramp_still_covers_speed_ramp(self, workdir):
        """The brief's speed-ramp/velocity item is the existing
        structural velocity_ramp — proven here, not re-registered."""
        src = _src(workdir, seconds=4.0)
        out = apply_effect(src, "velocity_ramp",
                           out=workdir / "vr.mp4",
                           speed=2.0, at=(1.0, 3.0))["output"]
        assert abs(video_probe(out)["duration"] - 3.0) < 0.3

    @NEEDS_FFMPEG
    def test_flash_really_flashes(self, workdir):
        """Regression: the old flash builder evaluated its eq
        expression once at init (t=0) — the pulse never fired. The
        fix (eval=frame) must show a bright frame at the flash."""
        src = _src(workdir, seconds=4.0)
        out = apply_effect(src, "flash",
                           out=workdir / "flash.mp4",
                           time=2.0, duration=0.12)["output"]
        _qa_render(out, min_duration=3.5)
        bright = _frame(src, 2.0).mean()
        flashed = _frame(out, 2.0).mean()
        assert flashed - bright > 20, \
            f"flash did not fire: src mean {bright:.1f}, out {flashed:.1f}"
        # and the video is back to normal away from the flash
        assert _mean_abs_diff(_frame(src, 0.5), _frame(out, 0.5)) < 4.0

    def test_new_effects_registered_once(self):
        names = list_effects()
        for effect in _NEW_EFFECTS:
            assert effect in names
        # no fourth registry: the canonical EFFECTS holds them
        from nomorals.media.edit_engine.effects import EFFECTS
        assert set(_NEW_EFFECTS) <= set(EFFECTS)


# ---------------------------------------------------------------------------
# 2. CapCut-style transitions — one render + boundary proof each
# ---------------------------------------------------------------------------

#: new overlap kind → (params, what the mid-transition frame must be)
#: "blend" = neither pure endpoint colour; "dark"/"bright" = a dip;
#: "zoom" = a zoomed frame (needs moving sources — a zoomed solid
#: colour is indistinguishable from the colour, so it gets testsrc2).
_NEW_TRANSITIONS = {
    "zoom": ({}, "zoom"),
    "circle": ({}, "blend"),
    "wipe": ({"direction": "right"}, "blend"),
    "smooth_slide": ({"direction": "right"}, "blend"),
    "pixel": ({}, "blend"),
    "blur": ({}, "blend"),
    "radial": ({}, "blend"),
    "fadeblack": ({}, "dark"),
    "fadewhite": ({}, "bright"),
}


class TestCapCutTransitionsRender:
    @NEEDS_FFMPEG
    @pytest.mark.parametrize("kind", sorted(_NEW_TRANSITIONS))
    def test_new_transition_renders_and_blends(self, workdir, kind):
        params, expect = _NEW_TRANSITIONS[kind]
        if expect == "zoom":
            c0 = _src(workdir, "t0.mp4")
            c1 = _src(workdir, "t1.mp4", seconds=2.0)
        else:
            c0 = _solid(workdir, "t0.mp4", "red")
            c1 = _solid(workdir, "t1.mp4", "blue")
        tr = Transition(kind=kind, duration=0.5, params=params)
        rep = assemble_segments(
            [Clip(path=str(c0)), Clip(path=str(c1))],
            segments=[(0, 1.0), (1, 1.0)],
            transitions=tr,
            out=workdir / f"tr-{kind}.mp4",
            width=320, height=240, fps=30, seed=1)
        out = rep["output"]
        _qa_render(out, min_duration=1.4)
        # overlap kinds shorten the total by the overlap
        assert rep["duration"] < 2.0
        assert is_overlap(kind)
        # the mid-transition frame (t=0.75) must not be a pure
        # endpoint colour — the transition really blends / dips
        mid = _frame(out, 0.75)
        if expect == "zoom":
            # the mid frame is a zoomed A (or a blend) — it must
            # differ from both un-zoomed endpoint frames at their
            # own times (A@0.75, B@0.25 — B starts at the 0.5 offset)
            assert _mean_abs_diff(mid, _frame(c0, 0.75)) > 2.0
            assert _mean_abs_diff(mid, _frame(c1, 0.25)) > 2.0
            return
        mean = mid.mean(axis=(0, 1))
        if expect == "dark":
            assert mean.mean() < 60, f"{kind}: mid frame not dark: {mean}"
        elif expect == "bright":
            assert mean.mean() > 180, \
                f"{kind}: mid frame not bright: {mean}"
        else:
            red = np.array([255, 0, 0], dtype=float)
            blue = np.array([0, 0, 255], dtype=float)
            d_red = float(np.abs(mean - red).mean())
            d_blue = float(np.abs(mean - blue).mean())
            assert d_red > 15 and d_blue > 15, \
                (f"{kind}: mid frame is a pure endpoint, not a blend: "
                 f"{mean}")

    def test_new_transitions_registered_once(self):
        kinds = list_transitions()
        for kind in _NEW_TRANSITIONS:
            assert kind in kinds
        # borrowed from the media_edit xfade catalogue, not a copy
        from nomorals.media_edit.videos import _XFADE_TRANSITIONS
        assert "zoomin" in _XFADE_TRANSITIONS
        assert "circleopen" in _XFADE_TRANSITIONS


# ---------------------------------------------------------------------------
# 3. Caption animations + new viral styles — one burn + pixel proof each
# ---------------------------------------------------------------------------

#: animation → tag that must appear in the generated .ass
_ANIM_TAGS = {
    "karaoke": "\\kf",
    "typewriter": "\\fad(60,0)",
    "bounce": "\\fscx118",
    "slide": "\\move(",
    "glow": "\\blur2",
    "outline-pop": "\\bord7",
}


class TestCaptionAnimationsRender:
    @NEEDS_FFMPEG
    @pytest.mark.parametrize("animate", sorted(_ANIM_TAGS))
    def test_animation_burns_and_shows(self, workdir, animate):
        src = _src(workdir)
        ass = words_to_ass(_words(), style="hormozi", animate=animate)
        assert _ANIM_TAGS[animate] in ass, \
            f"{animate}: expected tag {_ANIM_TAGS[animate]!r} in .ass"
        if animate == "typewriter":
            # one Dialogue per word (words accumulate, not one event)
            assert ass.count("Dialogue:") == 4
        out = burn_captions(src, _words(), style="hormozi",
                            animate=animate,
                            out_dir=workdir, suffix=f"cap-{animate}")
        _qa_render(out["output"])
        # the caption is visible: frame at a word time differs
        diff = _mean_abs_diff(_frame(src, 0.75), _frame(out["output"], 0.75))
        assert diff > 0.5, f"{animate}: no caption visible at 0.75s " \
                           f"(diff {diff:.2f})"

    @NEEDS_FFMPEG
    @pytest.mark.parametrize("style", ["crimson-pop", "storyteller",
                                       "viral-glow"])
    def test_new_style_burns_and_shows(self, workdir, style):
        assert style in caption_styles()
        src = _src(workdir)
        out = burn_captions(src, _words(), style=style,
                            out_dir=workdir, suffix=f"sty-{style}")
        _qa_render(out["output"])
        diff = _mean_abs_diff(_frame(src, 0.75), _frame(out["output"], 0.75))
        assert diff > 0.5, f"{style}: no caption visible (diff {diff:.2f})"

    def test_karaoke_fill_works_on_any_style(self):
        ass = words_to_ass(_words(), style="minimal", animate="karaoke")
        assert "\\kf" in ass
        plain = words_to_ass(_words(), style="minimal")
        assert "\\kf" not in plain

    def test_animation_prefix_degrades_without_words(self):
        # static text (no word timings) never raises — it degrades
        assert "\\move(" in animation_prefix("slide", [], "hormozi")
        assert "\\fscx" in animation_prefix("bounce", [], "hormozi")
        assert animation_prefix("none", []) == ""

    def test_slide_move_tag_edges(self):
        bottom = slide_move_tag(2, 60, 68)
        assert bottom.startswith("\\move(640,730,640,660,")
        top = slide_move_tag(8, 40, 52)
        assert top.startswith("\\move(640,-30,640,40,")
        assert slide_move_tag(5, 60, 68) == "\\fad(0,120)"

    def test_textlayer_carries_animate(self):
        tl = TextLayer(text="SALE", position="top", animate="slide")
        ass = layer_to_ass(tl, width=1080, height=1920)
        assert "\\move(540,50,540,120,0,250)" in ass
        with pytest.raises(MediaEditError):
            TextLayer(text="x", animate="wobble")
        assert TextLayer.from_dict(tl.to_dict()).animate == "slide"
        assert set(caption_animations()) >= set(_ANIM_TAGS) | {"pop", "none"}


# ---------------------------------------------------------------------------
# 4. Product clip — the composed flow
# ---------------------------------------------------------------------------

class TestProductClip:
    @NEEDS_FFMPEG
    def test_product_clip_renders_six_seconds(self, workdir):
        photo = _photo(workdir)
        rep = product_clip(photo, name="Trail Runner", price="$49.99",
                           out=workdir / "promo.mp4",
                           duration=6.0, width=320, height=480,
                           workdir=workdir)
        out = rep["output"]
        _qa_render(out, min_duration=5.8, width=320, height=480)
        assert abs(rep["duration"] - 6.0) < 0.3
        assert rep["name"] == "Trail Runner" and rep["price"] == "$49.99"
        # motion + callouts: the name frame (1s) and the price frame
        # (5s) differ — the clip is not a frozen still, and it ends
        # on the price, not the name
        early = _frame(out, 1.0, w=320, h=480)
        late = _frame(out, 5.0, w=320, h=480)
        assert _mean_abs_diff(early, late) > 0.5

    def test_product_clip_validates_inputs(self, workdir):
        photo = _photo(workdir)
        with pytest.raises(MediaEditError):
            product_clip(workdir / "missing.png", name="x", price="$1")
        with pytest.raises(MediaEditError):
            product_clip(photo, name="", price="$1")
        with pytest.raises(MediaEditError):
            product_clip(photo, name="x", price="")
