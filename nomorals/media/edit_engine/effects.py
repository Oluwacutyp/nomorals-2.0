"""Style-agnostic video effect primitives → ffmpeg filter chains.

Each builder: ``(params, ctx) -> str`` where ``ctx`` is
``{"w","h","fps","duration","seed","beats"}``. Builders are pure
parameterized transforms — no aesthetic choices, no style names.

Proven ffmpeg truths (verified against ffmpeg 8.1.2, migrated):
- no ``rand()`` in crop exprs → seeded sin-hash pseudo-random offsets
  (deterministic per seed — a feature, not a workaround);
- ``rgbashift`` instead of ``mergeplanes`` for channel splits
  (mergeplanes rejects packed rgb24; gbrp mapping is fragile);
- crop w/h are init-evaluated (``t`` fails there) → all zoom motion
  uses ``scale=eval=frame`` (truly per-frame) + static center crop.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ...media_edit.videos import MediaEditError


def _seed_phases(seed: int) -> tuple[float, float]:
    """Deterministic pseudo-random phases from ``seed``."""
    s = int(seed) & 0xFFFFFFFF
    p1 = ((s * 2654435761) % 100000) / 100000.0 * 2 * math.pi
    p2 = ((s * 40503 + 17) % 100000) / 100000.0 * 2 * math.pi
    return p1, p2


def _fx_shake(params: dict[str, Any], ctx: dict[str, Any]) -> str:
    amp = float(params.get("amplitude", 14.0))
    w, h = ctx["w"], ctx["h"]
    margin = int(math.ceil(amp)) + 4
    s1, s2 = _seed_phases(int(ctx["seed"]) + int(params.get("seed_offset", 0)))
    return (
        f"crop={w - 2 * margin}:{h - 2 * margin}:"
        f"x='(iw-ow)/2+{amp:.1f}*sin(n*12.9898+{s1:.4f})':"
        f"y='(ih-oh)/2+{amp:.1f}*sin(n*78.233+{s2:.4f})',"
        f"scale={w}:{h}:flags=bilinear,setsar=1"
    )


def _fx_punch_zoom(params: dict[str, Any], ctx: dict[str, Any]) -> str:
    # zoom 1 → zmax across the segment. scale=eval=frame is the robust
    # primitive: crop w/h are init-evaluated in this ffmpeg build.
    zmax = float(params.get("zmax", 1.18))
    w, h, dur = ctx["w"], ctx["h"], max(ctx["duration"], 0.04)
    k = zmax - 1.0
    z = f"(1+{k:.4f}*min(t/{dur:.4f}\\,1))"
    return (
        f"scale=eval=frame:w='iw*{z}':h='ih*{z}':flags=bilinear,"
        f"crop={w}:{h}:x='(iw-ow)/2':y='(ih-oh)/2',setsar=1"
    )


def _fx_flash(params: dict[str, Any], ctx: dict[str, Any]) -> str:
    dur = ctx["duration"]
    at = params.get("time", params.get("at", dur / 2.0))
    d = float(params.get("duration", 0.12))
    level = float(params.get("level", 0.85))
    t0 = max(0.0, float(at) - d / 2.0)
    # triangular brightness pulse — a white blink without concat surgery.
    # eval=frame is REQUIRED: eq evaluates expressions once at init by
    # default, which would freeze the pulse at t=0 (no flash at all —
    # verified against ffmpeg 8.1.2; the pre-fix builder was a no-op).
    return (
        f"eq=brightness='if(between(t\\,{t0:.3f}\\,{t0 + d:.3f})\\,"
        f"{level:.2f}*(1-abs(t-{t0 + d / 2:.3f})/({d / 2:.3f}))\\,0)':"
        f"eval=frame"
    )


def _fx_glitch_burst(params: dict[str, Any], ctx: dict[str, Any]) -> str:
    """TikTok/CapCut glitch burst: channel split + moving noise +
    a fast seeded slice wobble (the crop-wobble primitive _fx_shake
    proved). Static shift — the wobble carries the motion, so the
    builder stays a single pure chain (no discretization needed)."""
    shift = float(params.get("shift", 12.0))
    strength = float(params.get("strength", 12.0))
    wobble = float(params.get("wobble", 6.0))
    w, h = ctx["w"], ctx["h"]
    margin = int(math.ceil(wobble)) + 4
    s1, s2 = _seed_phases(int(ctx["seed"]) + 3)
    return (
        f"rgbashift=rh={shift:.1f}:bh={-shift:.1f},"
        f"noise=alls={strength:.1f}:allf=t+u,"
        f"eq=saturation=1.25,"
        f"crop={w - 2 * margin}:{h - 2 * margin}:"
        f"x='(iw-ow)/2+{wobble:.1f}*sin(n*31.4159+{s1:.4f})':"
        f"y='(ih-oh)/2+{wobble:.1f}*sin(n*47.1239+{s2:.4f})',"
        f"scale={w}:{h}:flags=bilinear,setsar=1"
    )


def _fx_blur_in(params: dict[str, Any], ctx: dict[str, Any]) -> str:
    """Blur-in endpoint: heavy blur at the max radius.

    The builder alone is the static endpoint — boxblur's radius is
    init-evaluated on this ffmpeg build (no ``t``), so the time ramp
    lives in render.py's _chain_blur_ramp, which discretizes this
    effect into windowed constant-radius ``blur`` sub-effects (the
    same discretization animated rgb_split already uses). Direct
    builder use renders the fully-blurred frame.
    """
    radius = float(params.get("radius", 18.0))
    if radius <= 0:
        raise MediaEditError("blur_in radius must be > 0")
    return f"boxblur=luma_radius={radius:.1f}:luma_power=1"


def _fx_blur_out(params: dict[str, Any], ctx: dict[str, Any]) -> str:
    """Blur-out endpoint: heavy blur at the max radius (see _fx_blur_in —
    the ramp direction lives in render.py's _chain_blur_ramp)."""
    radius = float(params.get("radius", 18.0))
    if radius <= 0:
        raise MediaEditError("blur_out radius must be > 0")
    return f"boxblur=luma_radius={radius:.1f}:luma_power=1"


def _fx_spin(params: dict[str, Any], ctx: dict[str, Any]) -> str:
    """TikTok/CapCut spin: the frame rotates ``turns`` full turns
    across the clip (keyframed rotation in CapCut). Corners fill
    black — the look the trend uses."""
    turns = float(params.get("turns", 1.0))
    direction = str(params.get("direction", "cw")).strip().lower()
    if direction not in ("cw", "ccw"):
        raise MediaEditError(
            f"spin direction must be cw|ccw, got {direction!r}")
    dur = max(ctx["duration"], 0.04)
    sign = 1.0 if direction == "cw" else -1.0
    return (
        f"rotate='{sign:.0f}*2*PI*{turns:.4f}*t/{dur:.4f}:"
        f"ow=iw:oh=ih:c=black'"
    )


def _fx_vhs(params: dict[str, Any], ctx: dict[str, Any]) -> str:
    """VHS / retro camcorder look: chroma bleed + per-frame tape
    noise + slightly dulled contrast + vignette. One static chain —
    the noise filter's ``allf=t`` makes the grain move per frame."""
    shift = float(params.get("shift", 6.0))
    strength = float(params.get("strength", 8.0))
    return (
        f"rgbashift=rh={shift:.1f}:bh={-shift:.1f},"
        f"noise=alls={strength:.1f}:allf=t,"
        f"eq=saturation=0.9:contrast=1.05,"
        f"vignette=PI/4"
    )


def _fx_mirror(params: dict[str, Any], ctx: dict[str, Any]) -> str:
    """TikTok mirror effect: flip the frame horizontally (the
    front-camera mirror look) or vertically."""
    direction = str(params.get("direction", "horizontal")).strip().lower()
    if direction == "horizontal":
        return "hflip"
    if direction == "vertical":
        return "vflip"
    raise MediaEditError(
        f"mirror direction must be horizontal|vertical, "
        f"got {direction!r}")


def _fx_strobe(params: dict[str, Any], ctx: dict[str, Any]) -> str:
    """Strobe / flash-cut: a square-wave brightness pulse at
    ``rate`` Hz (the high-energy montage strobe). ``sign()`` does
    not exist in this ffmpeg's eval, so the square wave is built
    from ``gt(sin(...), 0)`` — the same expression shape _fx_flash
    already proved."""
    rate = float(params.get("rate", 6.0))
    level = float(params.get("level", 0.6))
    if rate <= 0:
        raise MediaEditError("strobe rate must be > 0")
    if not 0.0 <= level <= 1.0:
        raise MediaEditError("strobe level must be in [0, 1]")
    # eval=frame is REQUIRED (see _fx_flash): eq evaluates its
    # expressions once at init by default, which would freeze the
    # square wave at t=0 (no strobe at all).
    return (
        f"eq=brightness='if(gt(sin(2*PI*{rate:.3f}*t)\\,0)\\,"
        f"{level:.2f}\\,0)':eval=frame"
    )


def _fx_pixelate(params: dict[str, Any], ctx: dict[str, Any]) -> str:
    """CapCut pixelate: block-mosaic the frame (the glitch-category
    pixelation effect)."""
    block = int(params.get("block", 16))
    if block < 1:
        raise MediaEditError("pixelate block must be >= 1")
    return f"pixelize=w={block}:h={block}"


def _fx_grain(params: dict[str, Any], ctx: dict[str, Any]) -> str:
    strength = float(params.get("strength", 9.0))
    return f"noise=alls={strength:.1f}:allf=t+u"


def _fx_vignette(params: dict[str, Any], ctx: dict[str, Any]) -> str:
    angle = params.get("angle", "PI/4.2")
    return f"vignette={angle}"


def _fx_rgb_split(params: dict[str, Any], ctx: dict[str, Any]) -> str:
    shift = float(params.get("shift", 10.0))
    if params.get("animate"):
        # NOTE: per-frame expressions are rejected by rgbashift on some
        # ffmpeg builds — render.py intercepts animate=True and
        # discretizes via _chain_rgb_animated. This branch is only a
        # fallback for direct builder use.
        raise MediaEditError(
            "animated rgb_split must go through the chain builder "
            "(_chain_effect), not the raw filter builder")
    return f"rgbashift=rh={shift:.1f}:bh={-shift:.1f}"


def _fx_ken_burns(params: dict[str, Any], ctx: dict[str, Any]) -> str:
    zoom = float(params.get("zoom", 1.25))
    direction = str(params.get("direction", "in")).lower()
    pan_x = float(params.get("pan_x", 0.0))  # px/sec drift
    pan_y = float(params.get("pan_y", 0.0))
    w, h, dur = ctx["w"], ctx["h"], max(ctx["duration"], 0.04)
    k = zoom - 1.0
    if direction == "out":
        z = f"({zoom:.4f}-{k:.4f}*min(t/{dur:.4f}\\,1))"
    else:
        z = f"(1+{k:.4f}*min(t/{dur:.4f}\\,1))"
    return (
        f"scale=eval=frame:w='iw*{z}':h='ih*{z}':flags=bilinear,"
        f"crop={w}:{h}:x='(iw-ow)/2+{pan_x:.1f}*t':"
        f"y='(ih-oh)/2+{pan_y:.1f}*t',setsar=1"
    )


def _fx_beat_pulse(params: dict[str, Any], ctx: dict[str, Any]) -> str:
    beats = [float(b) for b in (params.get("beats") or ctx.get("beats") or [])]
    beats = beats[:10]  # keep the expression small
    if not beats:
        raise MediaEditError("beat_pulse needs beats= (or ctx beats)")
    strength = float(params.get("strength", 0.10))
    width = float(params.get("width", 0.14))
    w, h = ctx["w"], ctx["h"]
    terms = "+".join(
        f"max(0\\,1-abs(t-{b:.3f})/{width:.3f})" for b in beats)
    z = f"(1+{strength:.3f}*({terms}))"
    return (
        f"scale=eval=frame:w='iw*{z}':h='ih*{z}':flags=bilinear,"
        f"crop={w}:{h}:x='(iw-ow)/2':y='(ih-oh)/2',setsar=1"
    )


def _fx_blur(params: dict[str, Any], ctx: dict[str, Any]) -> str:
    radius = float(params.get("radius", 8.0))
    if radius <= 0:
        raise MediaEditError("blur radius must be > 0")
    return f"boxblur=luma_radius={radius:.1f}:luma_power=1"


def _fx_opacity(params: dict[str, Any], ctx: dict[str, Any]) -> str:
    """Constant alpha — the still point of an opacity keyframe curve.

    The stream gains an alpha channel at ``alpha`` opacity. On an
    overlay track the composite reads it directly; on the base track
    the renderer composites over black, so it reads as a fade.
    """
    alpha = float(params.get("alpha", 1.0))
    if not 0.0 <= alpha <= 1.0:
        raise MediaEditError("opacity alpha must be in [0, 1]")
    return f"format=yuva420p,colorchannelmixer=aa={alpha:.4f}"


# ── learned techniques (slice B: the universal learner's video
# plug-in). Each builder is a technique researched from a live source
# (see nomorals/media/edit_engine/learn.py for the mapping and
# examples/learned-video/ for the proof renders); each lands here as
# a builder + EFFECTS entry + EFFECT_PROPERTIES row, the same seam
# every other effect uses. ─────────────────────────────────────────

def _hex_to_0x(color: str) -> str:
    """``#RRGGBB`` (or ``0xRRGGBB``) → ffmpeg ``0xrrggbb``."""
    c = str(color or "").strip()
    if c.lower().startswith("0x"):
        c = c[2:]
    elif c.startswith("#"):
        c = c[1:]
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    if len(c) != 6 or any(
            ch not in "0123456789abcdefABCDEF" for ch in c):
        raise MediaEditError(
            f"bad hex colour {color!r}; use #RRGGBB")
    return f"0x{c.lower()}"


def _fx_green_screen(params: dict[str, Any], ctx: dict[str, Any]) -> str:
    """TikTok green screen: key the colour out, composite the subject
    over a new background.

    TikTok's effect segments the person from the room and drops a
    chosen picture behind them (removebg.ltd/blog/tiktok-green-screen-
    effect). Without a segmentation model the honest ffmpeg equivalent
    is chromakey: the key colour becomes transparent and the subject
    composites over ``background`` (a colour; a background *image*
    rides the ``remove_video_background`` mask path instead). The
    ``color`` source filter is a real source mid-graph — the same
    pattern render_timeline already uses for its black fold.
    """
    color = _hex_to_0x(params.get("color", "#00ff00"))
    sim = float(params.get("similarity", 0.10))
    blend = float(params.get("blend", 0.20))
    bg = _hex_to_0x(params.get("background", "#232946"))
    w, h, fps = ctx["w"], ctx["h"], ctx["fps"]
    return (
        f"chromakey={color}:{sim:.3f}:{blend:.3f},"
        f"format=yuva420p[gs_fg];"
        f"color=c={bg}:s={w}x{h}:r={fps}[gs_bg];"
        f"[gs_bg][gs_fg]overlay=0:0:shortest=1"
    )


def _fx_background_blur(params: dict[str, Any], ctx: dict[str, Any]) -> str:
    """TikTok portrait-mode background blur: blur everything except
    the keyed subject.

    The guides' advice is to blur the background slightly so the
    subject pops forward and a mismatched backdrop reads as
    intentional (removebg.ltd: "a blurred background makes you pop
    forward in the composite"). Same chromakey mask as
    :func:`_fx_green_screen`; the background branch is blurred with
    ``gblur`` and the keyed subject composited back over it.
    """
    color = _hex_to_0x(params.get("color", "#00ff00"))
    sim = float(params.get("similarity", 0.10))
    blend = float(params.get("blend", 0.20))
    radius = float(params.get("radius", 12.0))
    if radius <= 0:
        raise MediaEditError("background_blur radius must be > 0")
    return (
        "split=2[bb_bg][bb_key];"
        f"[bb_bg]gblur=sigma={radius:.1f}[bb_blurred];"
        f"[bb_key]chromakey={color}:{sim:.3f}:{blend:.3f},"
        f"format=yuva420p[bb_fg];"
        f"[bb_blurred][bb_fg]overlay=0:0:shortest=1"
    )


def _fx_vhs(params: dict[str, Any], ctx: dict[str, Any]) -> str:
    """VHS tracking: a rolling band of displaced noisy lines.

    The EditAtlas recipe (edit.trysometh.ing/techniques/vfx-vhs-
    tracking): a ``geq`` displacement that rolls a band vertically
    (``10*sin(Y/11+T*9)`` gated to the band by
    ``gt(mod(Y-T*150,H),H*0.88)``), ``noise`` grain and a saturation
    lift. The Gist recipe (gist.github.com/AARomanov1985/4d52d2b8…)
    is the same shape at lower fidelity (scale + ``eq`` saturation +
    ``noise alls=20``); the geq band is what makes this *tracking*
    rather than just grain.
    """
    tracking = float(params.get("tracking", 10.0))
    noise_s = float(params.get("noise", 10.0))
    saturation = float(params.get("saturation", 1.2))
    disp = (f"{tracking:.1f}*sin(Y/11+T*9)"
            f"*gt(mod(Y-T*150\\,H)\\,H*0.88)")
    return (
        "format=yuv444p,"
        f"geq=lum='lum(X+{disp}\\,Y)':"
        f"cb='cb(X+{disp}\\,Y)':cr='cr(X+{disp}\\,Y)',"
        f"format=yuv420p,noise=alls={noise_s:.1f}:allf=t+u,"
        f"eq=saturation={saturation:.2f}"
    )


def _fx_pixelate(params: dict[str, Any], ctx: dict[str, Any]) -> str:
    """Retro pixelation: nearest-neighbour blocks.

    The pixel-art look the tutorials get from ``scale`` with the
    ``neighbor`` flag (tutorialpedia.org/blog/ffmpeg-scale-video-
    without-filtering) is ffmpeg's own ``pixelize`` filter here —
    same blocks, one filter, no scale round-trip.
    """
    size = int(params.get("size", 12))
    if size < 1:
        raise MediaEditError("pixelate size must be >= 1")
    return f"pixelize=w={size}:h={size}"


def _fx_edge_glow(params: dict[str, Any], ctx: dict[str, Any]) -> str:
    """Edge-glow: the image redrawn as its own coloured edges.

    ``edgedetect`` in ``colormix`` mode (mode 1) mixes the detected
    edges back over the original colours — the neon-outline look
    TikTok's retro filters use. ``low``/``high`` are the Canny
    thresholds.
    """
    low = float(params.get("low", 0.08))
    high = float(params.get("high", 0.20))
    return f"edgedetect=mode=1:low={low:.3f}:high={high:.3f}"


def _fx_posterize(params: dict[str, Any], ctx: dict[str, Any]) -> str:
    """Posterize: quantize every channel to ``levels`` steps.

    This build has no plain ``posterize`` filter (only the ELBG
    clustering variant, which is far too slow for video), so the
    look is a ``geq`` quantize in RGB — the same math the stills
    registry's ``posterize`` does in PIL, translated to ffmpeg.
    """
    levels = int(params.get("levels", 4))
    if levels < 2:
        raise MediaEditError("posterize levels must be >= 2")
    step = max(1, int(256 / levels))
    return (
        "format=rgb24,"
        f"geq=r='floor(r(X\\,Y)/{step})*{step}':"
        f"g='floor(g(X\\,Y)/{step})*{step}':"
        f"b='floor(b(X\\,Y)/{step})*{step}',format=yuv420p"
    )


def _fx_hue_cycle(params: dict[str, Any], ctx: dict[str, Any]) -> str:
    """Hue cycle: the whole frame's hue rotates once per ``period``.

    The rainbow-shift half of CapCut's Style → Velocity presets
    ("Rainbow", shotkit.com/velocity-capcut) — a continuous colour
    rotation rather than a static grade.
    """
    period = float(params.get("period", 4.0))
    if period <= 0:
        raise MediaEditError("hue_cycle period must be > 0")
    saturation = float(params.get("saturation", 1.1))
    return (f"hue=h='360*mod(t\\,{period:.2f})/{period:.2f}'"
            f":s={saturation:.2f}")


def _fx_drop_flash(params: dict[str, Any], ctx: dict[str, Any]) -> str:
    """Drop flash: a white brightness pulse on every beat.

    CapCut beat-sync guides put "a small shake, a flash, or a quick
    blur at the moment the photo changes" on the strongest beats
    only (capcutproapps.com/how-to-make-beat-sync-video-in-capcut);
    the beat-pulse pattern is copied from :func:`_fx_beat_pulse`
    (same beat list, same triangular envelope) with brightness
    instead of zoom.
    """
    beats = [float(b) for b in (params.get("beats") or ctx.get("beats")
                                or [])]
    beats = beats[:10]  # keep the expression small
    if not beats:
        raise MediaEditError("drop_flash needs beats= (or ctx beats)")
    level = float(params.get("level", 0.85))
    width = float(params.get("width", 0.14))
    terms = "+".join(
        f"max(0\\,1-abs(t-{b:.3f})/{width:.3f})" for b in beats)
    return (f"eq=brightness='min(1\\,{level:.2f}*({terms}))'")


def _caption_ass_cache_dir() -> Path:
    """Content-addressed .ass cache (the .cube cache's pattern)."""
    import os
    import tempfile

    d = Path(tempfile.gettempdir()) / "devon-caption-ass"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _fx_caption_pop(params: dict[str, Any], ctx: dict[str, Any]) -> str:
    """CapCut auto-captions: word-by-word animated captions.

    The tutorials' method (vidpal.ai/blog/how-to-make-hormozi-style-
    captions-2026; tykytok.com kinetic typography; eadoz.com): auto
    captions split into 1–3 word blocks, heavy uppercase font, and a
    short pop/bounce/slide ``In`` animation on every block so the
    word lands with the voice. The ASS is the existing
    :mod:`nomorals.media_edit.captions` renderer (``words_to_ass``,
    which already had the pop) extended with bounce/slide/colour
    styles; this builder is only the engine seam — words in, an
    ``ass`` filter out, content-addressed like the .cube cache.
    """
    import hashlib

    from ...media_edit.captions import (
        Word, caption_animations, caption_styles, words_to_ass)

    raw = params.get("words") or []
    if not isinstance(raw, (list, tuple)) or not raw:
        raise MediaEditError(
            "caption_pop needs words= [{text, start, end}, ...]")
    words: list[Word] = []
    for w in raw:
        if not isinstance(w, dict):
            raise MediaEditError(
                f"caption_pop word must be a dict, got {w!r}")
        text = str(w.get("text") or w.get("word") or "").strip()
        if not text:
            continue
        try:
            start = float(w.get("start", 0.0))
            end = float(w.get("end", 0.0))
        except (TypeError, ValueError) as exc:
            raise MediaEditError(
                f"caption_pop word {w!r} has bad timing: {exc}") from exc
        if end > start:
            words.append(Word(start=start, end=end, text=text))
    if not words:
        raise MediaEditError(
            "caption_pop needs at least one word with end > start")
    style = str(params.get("style", "hormozi"))
    animate = str(params.get("animate", "pop"))
    if style not in caption_styles():
        raise MediaEditError(
            f"unknown caption style {style!r}; use: {caption_styles()}")
    if animate not in caption_animations():
        raise MediaEditError(
            f"unknown caption animation {animate!r}; use: "
            f"{caption_animations()}")
    ass = words_to_ass(words, style=style, animate=animate,
                       width=ctx["w"], height=ctx["h"])
    digest = hashlib.sha256(ass.encode("utf-8")).hexdigest()[:16]
    path = _caption_ass_cache_dir() / f"caption_{digest}.ass"
    if not path.exists():
        path.write_text(ass, encoding="utf-8")
    safe = str(path).replace("'", "\\'")
    return f"ass='{safe}'"


#: named color grades → ffmpeg filter chains. Grades are looks, not
#: styles: a documentary and a vlog can both ask for "warm".
_GRADES: dict[str, str] = {
    "warm": "eq=saturation=1.15,colorbalance=rs=0.08:gs=0.03:bs=-0.06",
    "cool": "eq=saturation=1.05,colorbalance=rs=-0.06:gs=0.00:bs=0.08",
    "teal_orange": ("colorbalance=rs=0.10:gs=0.02:bs=-0.02:"
                    "rm=0.06:gm=-0.02:bm=-0.08,eq=saturation=1.2:"
                    "contrast=1.05"),
    "noir": "eq=saturation=0:contrast=1.15:brightness=-0.02",
    "faded": "eq=saturation=0.75:contrast=0.90:brightness=0.04",
    "vibrant": "eq=saturation=1.35:contrast=1.08",
}


#: the scalar keyframe paths into a CDL decision (Wave 5 registry
#: extension closing the "animated CDL components" remainder): each
#: component of slope/offset/power is one scalar property, and
#: saturation is the tenth. A keyframe track binds ONE component;
#: the renderer samples every bound component jointly into
#: constant-value windowed sub-effects whose params carry all ten,
#: and the builder below composes them into the one CDL that gets
#: baked — components are never applied as sequential grades.
CDL_COMPONENT_PARAMS: dict[str, tuple[str, int | None]] = {
    "cdl_slope_r": ("slope", 0), "cdl_slope_g": ("slope", 1),
    "cdl_slope_b": ("slope", 2),
    "cdl_offset_r": ("offset", 0), "cdl_offset_g": ("offset", 1),
    "cdl_offset_b": ("offset", 2),
    "cdl_power_r": ("power", 0), "cdl_power_g": ("power", 1),
    "cdl_power_b": ("power", 2),
    "cdl_saturation": ("saturation", None),
}

_CDL_IDENTITY: dict[str, Any] = {
    "slope": (1.0, 1.0, 1.0), "offset": (0.0, 0.0, 0.0),
    "power": (1.0, 1.0, 1.0), "saturation": 1.0}


def compose_cdl(params: dict[str, Any]) -> dict[str, Any] | None:
    """The CDL decision a color_grade param set names, or None.

    Precedence: explicit ``cdl_*`` component params compose over
    the ``cdl`` dict (which composes over the CDL identity);
    a bare ``cdl`` dict stands alone; neither → None (a named
    ``grade`` applies instead). Component params and a named
    ``grade`` are two different decisions — carrying both raises,
    naming the conflict, instead of silently dropping one.
    """
    comps = {k: params[k] for k in CDL_COMPONENT_PARAMS
             if params.get(k) is not None}
    cdl = params.get("cdl")
    if comps:
        if params.get("grade") is not None:
            raise MediaEditError(
                "color_grade: cdl_* component params and a named "
                "grade are two different decisions — author one "
                "or the other (components compose over a cdl dict, "
                "never over a named grade)")
        out: dict[str, Any] = dict(_CDL_IDENTITY)
        if isinstance(cdl, dict):
            out.update({k: cdl[k] for k in
                        ("slope", "offset", "power", "saturation")
                        if k in cdl})
        vec: dict[str, list[float]] = {}
        for key, (field, idx) in CDL_COMPONENT_PARAMS.items():
            if key not in comps:
                continue
            if idx is None:
                out[field] = float(comps[key])
            else:
                if field not in vec:
                    vec[field] = [float(v) for v in out[field]]
                vec[field][idx] = float(comps[key])
        out.update(vec)
        return out
    if isinstance(cdl, dict) and cdl:
        return dict(cdl)
    return None


def _fx_color_grade(params: dict[str, Any], ctx: dict[str, Any]) -> str:
    cdl = compose_cdl(params)
    if cdl is not None:
        return color_grade_cdl_chain(cdl)
    return color_grade_chain(str(params.get("grade", "warm")))


def color_grade_cdl_chain(cdl: dict[str, Any], *,
                          cache_dir: str | None = None) -> str:
    """ffmpeg chain for an ASC-CDL grade carried as timeline state.

    A ``color_grade`` effect may carry ``params={"cdl": {...}}``
    (slope/offset/power/saturation, e.g. from a Document look_lock)
    instead of a named grade. The CDL is baked to a content-addressed
    .cube by the canonical color engine (``media/studio_color``) and
    applied via lut3d — the same single render path as every other
    grade surface, never a separate re-encode.
    """
    from ..studio_color import CDL, StudioColorError, bake_cdl_cube_file
    try:
        decision = CDL.from_dict(dict(cdl))
    except StudioColorError as exc:
        raise MediaEditError(f"bad cdl grade: {exc}") from exc
    path = bake_cdl_cube_file(decision, cache_dir=cache_dir)
    return f"lut3d='{path}'"


def list_color_grades() -> list[str]:
    """Canonical color-grade names (the single source of truth for the
    shared grade definitions — motion_studio.grading delegates here)."""
    return sorted(_GRADES)


def color_grade_chain(name: str) -> str:
    """ffmpeg filter chain for a canonical color grade.

    Raises MediaEditError on unknown names.
    """
    key = str(name or "").strip().lower()
    chain = _GRADES.get(key)
    if chain is None:
        raise MediaEditError(
            f"unknown color grade {name!r}; use: {sorted(_GRADES)}")
    return chain


#: effect name → filter builder. velocity_ramp is structural (rewrites
#: the chain via trim/setpts/concat) and handled in render.py.
EFFECTS: dict[str, Any] = {
    "shake": _fx_shake,
    "punch_zoom": _fx_punch_zoom,
    "flash": _fx_flash,
    "grain": _fx_grain,
    "vignette": _fx_vignette,
    "rgb_split": _fx_rgb_split,
    "ken_burns": _fx_ken_burns,
    "beat_pulse": _fx_beat_pulse,
    "blur": _fx_blur,
    "color_grade": _fx_color_grade,
    "opacity": _fx_opacity,
    # TikTok/CapCut pack (slice C): "glitch" is the old alias spelling
    # of rgb_split (timeline._EFFECT_ALIASES), so the burst effect
    # takes the unambiguous name glitch_burst.
    "glitch_burst": _fx_glitch_burst,
    "blur_in": _fx_blur_in,
    "blur_out": _fx_blur_out,
    "spin": _fx_spin,
    "vhs": _fx_vhs,
    "mirror": _fx_mirror,
    "strobe": _fx_strobe,
    "pixelate": _fx_pixelate,
    # learned (slice B — see the builders above for sources):
    "caption_pop": _fx_caption_pop,
    "green_screen": _fx_green_screen,
    "background_blur": _fx_background_blur,
    "edge_glow": _fx_edge_glow,
    "posterize": _fx_posterize,
    "hue_cycle": _fx_hue_cycle,
    "drop_flash": _fx_drop_flash,
}

#: ── the property registry (Echelon Wave 5 — EffectCraft's property
#: tree, Devon-shaped). Every effect is a set of Properties at paths
#: ``effects/<name>/<param>``; each param declares its kind, default,
#: range and whether a :class:`~.keyframes.KeyframeTrack` may animate
#: it (and through which application family). A param outside this
#: registry is an authoring error — :func:`validate_effect_params`
#: raises naming the path, never a silent no-op. ``KEYFRAMABLE_PARAMS``
#: below is DERIVED from this table (single source of truth).
#:
#: Application families: ``expression`` (one per-frame ffmpeg
#: expression — the zoom family), ``opacity`` (alpha windows over the
#: composite), ``position`` (overlay placement expressions) and
#: ``sampled`` (the renderer discretizes the curve into constant-
#: value windowed sub-effects — the doctrine this ffmpeg's
#: expression-rejecting filters already forced for animated
#: rgb_split and opacity). Params that are placement, identity or
#: shape rather than value curves (a flash's centre, a shake's seed)
#: declare ``keyframable=None`` and say why.
@dataclass(frozen=True)
class ParamSpec:
    """One declared property of one effect."""
    kind: str                    # number|int|bool|string|expr|enum|list|dict
    default: Any = None
    lo: float | None = None
    hi: float | None = None
    keyframable: str | None = None   # family name, or None
    choices: tuple = ()
    doc: str = ""


#: effect name → {param name: ParamSpec}. Covers every param every
#: builder reads (the builders' ``params.get`` defaults ARE the
#: registry defaults — the table describes the code, and
#: :func:`validate_effect_params` enforces it at the chain funnel).
EFFECT_PROPERTIES: dict[str, dict[str, ParamSpec]] = {
    "shake": {
        "amplitude": ParamSpec(
            "number", 14.0, 0.0, 500.0, "sampled",
            doc="peak displacement (px) of the seeded sine wobble"),
        "seed_offset": ParamSpec(
            "int", 0,
            doc="deterministic phase shift of the wobble — identity, "
                "not a value curve; not keyframable"),
    },
    "punch_zoom": {
        "zmax": ParamSpec(
            "number", 1.18, 1.0, 8.0, "expression",
            doc="end zoom factor; animates through the zoom "
                "expression family"),
    },
    "flash": {
        "time": ParamSpec(
            "number", None,
            doc="flash centre (s, clip-relative); placement, not a "
                "value curve — not keyframable"),
        "at": ParamSpec(
            "number", None,
            doc="alias of ``time`` (the older spelling)"),
        "duration": ParamSpec(
            "number", 0.12, 0.0, 10.0,
            doc="pulse width (s) — the shape of the blink, authored "
                "statically; the level carries the curve"),
        "level": ParamSpec(
            "number", 0.85, 0.0, 1.0, "sampled",
            doc="peak brightness of the triangular pulse"),
    },
    "grain": {
        "strength": ParamSpec(
            "number", 9.0, 0.0, 100.0, "sampled",
            doc="ffmpeg noise alls strength"),
    },
    "vignette": {
        "angle": ParamSpec(
            "expr", "PI/4.2",
            doc="ffmpeg angle expression (e.g. 'PI/4.2') — a string "
                "expression, not a scalar curve; not keyframable"),
    },
    "rgb_split": {
        "shift": ParamSpec(
            "number", 10.0, -200.0, 200.0, "sampled",
            doc="horizontal channel shift (px): red +, blue −"),
        "animate": ParamSpec(
            "bool", False,
            doc="sine-wobble mode — render.py discretizes it; a "
                "``shift`` keyframe track samples the static shift "
                "instead"),
        "period": ParamSpec(
            "number", 0.5, 0.0, 60.0,
            doc="wobble period (s); animate mode only"),
    },
    "ken_burns": {
        "zoom": ParamSpec(
            "number", 1.25, 1.0, 8.0, "expression",
            doc="end zoom factor over the clip (direction in) or "
                "start factor (out)"),
        "direction": ParamSpec(
            "enum", "in", choices=("in", "out"),
            doc="zoom direction"),
        "pan_x": ParamSpec(
            "number", 0.0, -1000.0, 1000.0, "sampled",
            doc="horizontal drift (px/sec)"),
        "pan_y": ParamSpec(
            "number", 0.0, -1000.0, 1000.0, "sampled",
            doc="vertical drift (px/sec)"),
    },
    "beat_pulse": {
        "beats": ParamSpec(
            "list", None,
            doc="beat times (s, clip-relative); falls back to the "
                "ctx beats — the grid is data, not a curve"),
        "strength": ParamSpec(
            "number", 0.10, 0.0, 2.0, "sampled",
            doc="zoom bump height per beat"),
        "width": ParamSpec(
            "number", 0.14, 0.0, 5.0, "sampled",
            doc="bump width (s)"),
    },
    "blur": {
        "radius": ParamSpec(
            "number", 8.0, 0.0, 200.0, "sampled",
            doc="boxblur luma radius (px); the builder additionally "
                "requires > 0"),
    },
    # TikTok/CapCut pack (slice C).
    "glitch_burst": {
        "shift": ParamSpec(
            "number", 12.0, -200.0, 200.0, "sampled",
            doc="horizontal channel shift (px): red +, blue −"),
        "strength": ParamSpec(
            "number", 12.0, 0.0, 100.0, "sampled",
            doc="ffmpeg noise alls strength (moving grain)"),
        "wobble": ParamSpec(
            "number", 6.0, 0.0, 500.0, "sampled",
            doc="peak slice displacement (px) of the seeded fast "
                "crop wobble"),
    },
    "blur_in": {
        "radius": ParamSpec(
            "number", 18.0, 0.0, 200.0,
            doc="max blur radius (px) at the clip start; the ramp "
                "itself is the effect's identity (heavy → sharp), "
                "not a value curve — not keyframable"),
        "steps": ParamSpec(
            "int", 8, 2, 32,
            doc="discretization steps of the ramp (render.py "
                "samples the radius into windowed blur sub-effects)"),
    },
    "blur_out": {
        "radius": ParamSpec(
            "number", 18.0, 0.0, 200.0,
            doc="max blur radius (px) at the clip end; the ramp "
                "itself is the effect's identity (sharp → heavy), "
                "not a value curve — not keyframable"),
        "steps": ParamSpec(
            "int", 8, 2, 32,
            doc="discretization steps of the ramp (render.py "
                "samples the radius into windowed blur sub-effects)"),
    },
    "spin": {
        "turns": ParamSpec(
            "number", 1.0, -8.0, 8.0,
            doc="full turns across the clip (negative spins the "
                "other way); the angle is time-driven, not a value "
                "curve — not keyframable"),
        "direction": ParamSpec(
            "enum", "cw", choices=("cw", "ccw"),
            doc="spin direction"),
    },
    "vhs": {
        "shift": ParamSpec(
            "number", 6.0, -200.0, 200.0, "sampled",
            doc="chroma-bleed channel shift (px): red +, blue −"),
        "strength": ParamSpec(
            "number", 8.0, 0.0, 100.0, "sampled",
            doc="tape-noise alls strength (moves per frame)"),
    },
    "mirror": {
        "direction": ParamSpec(
            "enum", "horizontal", choices=("horizontal", "vertical"),
            doc="flip axis — a cut, not a curve; not keyframable"),
    },
    "strobe": {
        "rate": ParamSpec(
            "number", 6.0, 0.1, 60.0, "sampled",
            doc="square-wave pulse rate (Hz)"),
        "level": ParamSpec(
            "number", 0.6, 0.0, 1.0, "sampled",
            doc="peak brightness of the bright half-cycle"),
    },
    "pixelate": {
        "block": ParamSpec(
            "int", 16, 1, 1024, "sampled",
            doc="mosaic block size (px, square)"),
    },
    "color_grade": {
        "grade": ParamSpec(
            "enum", "warm",
            choices=tuple(sorted(_GRADES)),
            doc="canonical grade name — resolved by "
                "color_grade_chain(), never re-implemented. A "
                "named grade is a cut, not a curve: not keyframable "
                "(animate the CDL components instead)"),
        "cdl": ParamSpec(
            "dict", None,
            doc="ASC-CDL decision dict — baked to a .cube by "
                "studio_color (the canonical chain) and applied via "
                "lut3d. The dict as a whole is a cut; its scalar "
                "components are keyframable through the cdl_* "
                "paths below"),
        # the per-component keyframe paths (the §1.2b remainder,
        # closed): each is one scalar of the CDL decision, bound
        # by one keyframe track and sampled jointly with its
        # siblings into windowed sub-effects (see render.py's
        # joint sampled binding). The ranges are the CDL's own
        # working domain; power's > 0 law stays in studio_color's
        # CDL constructor, which refuses by name at the bake.
        "cdl_slope_r": ParamSpec(
            "number", 1.0, 0.0, 10.0, "sampled",
            doc="CDL slope, red channel"),
        "cdl_slope_g": ParamSpec(
            "number", 1.0, 0.0, 10.0, "sampled",
            doc="CDL slope, green channel"),
        "cdl_slope_b": ParamSpec(
            "number", 1.0, 0.0, 10.0, "sampled",
            doc="CDL slope, blue channel"),
        "cdl_offset_r": ParamSpec(
            "number", 0.0, -2.0, 2.0, "sampled",
            doc="CDL offset, red channel"),
        "cdl_offset_g": ParamSpec(
            "number", 0.0, -2.0, 2.0, "sampled",
            doc="CDL offset, green channel"),
        "cdl_offset_b": ParamSpec(
            "number", 0.0, -2.0, 2.0, "sampled",
            doc="CDL offset, blue channel"),
        "cdl_power_r": ParamSpec(
            "number", 1.0, 0.0, 10.0, "sampled",
            doc="CDL power, red channel (the CDL constructor "
                "refuses 0 by name at the bake)"),
        "cdl_power_g": ParamSpec(
            "number", 1.0, 0.0, 10.0, "sampled",
            doc="CDL power, green channel"),
        "cdl_power_b": ParamSpec(
            "number", 1.0, 0.0, 10.0, "sampled",
            doc="CDL power, blue channel"),
        "cdl_saturation": ParamSpec(
            "number", 1.0, 0.0, 10.0, "sampled",
            doc="CDL saturation"),
    },
    "opacity": {
        "alpha": ParamSpec(
            "number", 1.0, 0.0, 1.0, "opacity",
            doc="constant alpha; keyframes render as alpha windows "
                "over the composite"),
    },
    # ── learned (slice B) ──────────────────────────────────────
    "caption_pop": {
        "words": ParamSpec(
            "list", None,
            doc="timed words [{text, start, end}, ...] — the caption "
                "blocks; required, end > start per word"),
        "style": ParamSpec(
            "enum", "hormozi",
            choices=("hormozi", "mrbeast", "karaoke", "minimal",
                     "neon", "podcast", "beast-bounce"),
            doc="caption look from media_edit.captions (the Hormozi "
                "bold-white default, MrBeast yellow, karaoke fill…)"),
        "animate": ParamSpec(
            "enum", "pop",
            choices=("none", "pop", "bounce", "slide", "color_cycle"),
            doc="entrance animation per block: pop (scale-in bounce), "
                "bounce (squash + overshoot), slide (up 40 px), "
                "color_cycle (palette colour + small pop)"),
    },
    "green_screen": {
        "color": ParamSpec(
            "string", "#00ff00",
            doc="key colour to remove, #RRGGBB (the physical screen "
                "colour; TikTok's own effect segments instead)"),
        "similarity": ParamSpec(
            "number", 0.10, 0.0, 1.0, "sampled",
            doc="chromakey similarity — how close a pixel must be to "
                "the key colour to go transparent"),
        "blend": ParamSpec(
            "number", 0.20, 0.0, 1.0, "sampled",
            doc="chromakey edge blend — softens the cutout edge"),
        "background": ParamSpec(
            "string", "#232946",
            doc="replacement background colour, #RRGGBB (a background "
                "image rides remove_video_background instead)"),
    },
    "background_blur": {
        "color": ParamSpec(
            "string", "#00ff00",
            doc="key colour whose subject stays sharp, #RRGGBB"),
        "similarity": ParamSpec(
            "number", 0.10, 0.0, 1.0, "sampled",
            doc="chromakey similarity for the subject mask"),
        "blend": ParamSpec(
            "number", 0.20, 0.0, 1.0, "sampled",
            doc="chromakey edge blend for the subject mask"),
        "radius": ParamSpec(
            "number", 12.0, 0.0, 200.0, "sampled",
            doc="gblur sigma (px) applied to the background branch"),
    },
    "vhs": {
        "tracking": ParamSpec(
            "number", 10.0, 0.0, 100.0, "sampled",
            doc="rolling-band displacement (px) in the geq formula"),
        "noise": ParamSpec(
            "number", 10.0, 0.0, 100.0, "sampled",
            doc="tape grain (ffmpeg noise alls)"),
        "saturation": ParamSpec(
            "number", 1.2, 0.0, 4.0, "sampled",
            doc="colour bleed lift after the band"),
    },
    "pixelate": {
        "size": ParamSpec(
            "number", 12, 1, 1024, "sampled",
            doc="pixel block size (px) — the retro grid"),
    },
    "edge_glow": {
        "low": ParamSpec(
            "number", 0.08, 0.0, 1.0, "sampled",
            doc="edgedetect low (Canny) threshold"),
        "high": ParamSpec(
            "number", 0.20, 0.0, 1.0, "sampled",
            doc="edgedetect high (Canny) threshold"),
    },
    "posterize": {
        "levels": ParamSpec(
            "number", 4, 2, 256, "sampled",
            doc="quantization steps per channel"),
    },
    "hue_cycle": {
        "period": ParamSpec(
            "number", 4.0, 0.1, 3600.0, "sampled",
            doc="seconds per full hue rotation"),
        "saturation": ParamSpec(
            "number", 1.1, 0.0, 4.0, "sampled",
            doc="saturation while the hue rotates"),
    },
    "drop_flash": {
        "beats": ParamSpec(
            "list", None,
            doc="beat times (s, clip-relative); falls back to the "
                "ctx beats — the grid is data, not a curve"),
        "level": ParamSpec(
            "number", 0.85, 0.0, 1.0, "sampled",
            doc="peak brightness of the beat pulse"),
        "width": ParamSpec(
            "number", 0.14, 0.0, 5.0, "sampled",
            doc="pulse width (s)"),
    },
    # Structural (render.py's _chain_freeze, not a filter builder):
    # hold one frame still for ``duration`` seconds at ``time`` —
    # the CapCut freeze-frame half of the speed-ramp technique
    # (the eased-curve half lives in velocity_ramp's ramps).
    "freeze_frame": {
        "time": ParamSpec(
            "number", None,
            doc="freeze instant (s, clip-relative); defaults to the "
                "effect window's start, else mid-clip — placement, "
                "not a value curve"),
        "at": ParamSpec(
            "number", None,
            doc="alias of ``time`` (the older spelling)"),
        "duration": ParamSpec(
            "number", 0.5, 0.0, 3600.0,
            doc="hold length (s) — the frozen frame is looped for "
                "exactly this long, then the clip resumes"),
    },
    # Structural (render.py's _chain_bg_replace, not a filter
    # builder): the video background-removal effect. The subject
    # mask arrives as the reserved ``mask`` param (a MaskRef,
    # kind "subject" via the bgremove ladder) with ``mask_track``
    # asking the renderer to follow it; the composite is the
    # subject over ``background`` (a #RRGGBB colour) or
    # ``background_image``. Not keyframable: the background is an
    # identity of the composite, not a value curve.
    "remove_video_background": {
        "background": ParamSpec(
            "string", "#00ff00",
            doc="replacement background as a #RRGGBB colour — the "
                "green-screen default; background_image wins over "
                "it when given"),
        "background_image": ParamSpec(
            "string", None,
            doc="image file to place behind the subject — wins "
                "over background when given"),
        "segmentation": ParamSpec(
            "enum", "auto", choices=("auto", "tracked", "per-frame"),
            doc="how the subject mask follows the clip: auto tries "
                "the tracked anchor mask and falls back to "
                "per-frame segmentation only when tracking holds "
                "nothing; tracked never segments per frame; "
                "per-frame segments every frame (bounded)"),
    },
    "velocity_ramp": {
        "speed": ParamSpec(
            "number", 2.0, 0.0, 16.0,
            doc="constant speed factor — structural: unmasked, "
                "render.py rewrites the chain (trim/setpts/concat); "
                "masked (regional), render.py's time-remap "
                "resampler retimes the branch back onto the base "
                "timeline (hold/cut absorbed at the window edge, "
                "inside the region only). No value curve to bind "
                "either way; not keyframable"),
        "ramps": ParamSpec(
            "list", None,
            doc="explicit ramp pieces — (start, end, speed) for a "
                "constant piece, (start, end, s0, s1) or (start, end, "
                "s0, s1, easing) for an eased curve between two speeds "
                "(easing: linear|smooth|ease_in|ease_out — the CapCut "
                "Curve tool's hill, not a staircase; eased pieces are "
                "subdivided into constant sub-pieces by render.py)"),
    },
}

#: Keyframe-layer pseudo-effects: animation targets that are not
#: chain builders. ``zoom`` is the keyframe layer's own zoom property
#: (the ``zoom_ramp`` helper's effect name); ``position`` addresses
#: an overlay clip's placement in the composite.
PROPERTY_EFFECTS: dict[str, dict[str, ParamSpec]] = {
    "zoom": {
        "z": ParamSpec(
            "number", 1.0, 0.05, 20.0, "expression",
            doc="zoom factor (the keyframe layer's own property)"),
    },
    "position": {
        "x": ParamSpec(
            "number", 0.0, -8192.0, 8192.0, "position",
            doc="overlay placement x (px)"),
        "y": ParamSpec(
            "number", 0.0, -8192.0, 8192.0, "position",
            doc="overlay placement y (px)"),
    },
}

#: Effects the plan carries as named deferrals. They are NOT in
#: EFFECTS and never render — naming one raises with the reason
#: (a named refusal, never a stub, never a silent unknown-effect).
DEFERRED_EFFECTS: dict[str, str] = {
    "camera3d": (
        "the 3D rung is the owner's unmade choice (plan §1.5e/§6.3: "
        "a Blender-class external engine vs a Rust rung is a "
        "hardware-bearing decision) — no 3D renderer exists in the "
        "engine and none is substituted"),
}


def effect_property_path(name: str, param: str) -> str:
    """EffectCraft-shaped property path: ``effects/<name>/<param>``."""
    return f"effects/{name}/{param}"


def _derive_keyframable() -> dict[str, tuple[str, ...]]:
    out: dict[str, tuple[str, ...]] = {}
    for src in (EFFECT_PROPERTIES, PROPERTY_EFFECTS):
        for name, params in src.items():
            ks = tuple(p for p, s in params.items() if s.keyframable)
            if ks:
                out[name] = ks
    return out


#: Keyframable params per effect — DERIVED from EFFECT_PROPERTIES +
#: PROPERTY_EFFECTS (Wave 1.2c declarations, Wave 5 registry).
KEYFRAMABLE_PARAMS: dict[str, tuple[str, ...]] = _derive_keyframable()


def keyframable_params() -> dict[str, tuple[str, ...]]:
    """Effect → keyframable params (derived from the registry)."""
    return dict(KEYFRAMABLE_PARAMS)


def keyframable_family(name: str, param: str) -> str | None:
    """The application family a keyframe on ``name.param`` renders
    through (``expression`` | ``opacity`` | ``position`` |
    ``sampled``), or None when the target is not keyframable."""
    for src in (EFFECT_PROPERTIES, PROPERTY_EFFECTS):
        spec = src.get(name, {}).get(param)
        if spec is not None:
            return spec.keyframable
    return None


def effect_rung(name: str) -> str:
    """The code rung that produces ``name``'s pixels (honesty
    records name it): the builder function, the structural chain
    builder, or the keyframe layer for pseudo-effects."""
    builder = EFFECTS.get(name)
    if builder is not None:
        return f"edit_engine.effects.{builder.__name__}"
    if name == "velocity_ramp":
        return "edit_engine.render._chain_velocity"
    if name == "freeze_frame":
        return "edit_engine.render._chain_freeze"
    if name == "remove_video_background":
        return "edit_engine.render._chain_bg_replace"
    if name in PROPERTY_EFFECTS:
        return "edit_engine.keyframes (keyframe layer)"
    return "unknown"


def validate_effect_params(name: str, params: dict[str, Any]) -> None:
    """Enforce the property registry for one effect's params.

    Raises MediaEditError naming the property path on: an undeclared
    param, a kind mismatch, an out-of-range number, an unlisted enum
    value. Reserved keys pass: ``mask`` (a MaskRef dict — the
    regional anchor, resolved by the renderer), ``mask_track``
    (the renderer's tracking switch for that anchor) and
    ``_``-prefixed renderer-internal keys. A param explicitly None
    is accepted only where the declared default is None.
    """
    specs = EFFECT_PROPERTIES.get(name)
    if specs is None:
        return  # unknown effect — the builder lookup raises its error
    for key, value in (params or {}).items():
        if key in ("mask", "mask_track") or key.startswith("_"):
            continue
        spec = specs.get(key)
        path = effect_property_path(name, key)
        if spec is None:
            raise MediaEditError(
                f"effect {name!r} has no property {path}; declared: "
                f"{sorted(specs)}")
        if value is None:
            if spec.default is None:
                continue
            raise MediaEditError(f"{path} may not be null")
        kind = spec.kind
        ok = True
        if kind == "number":
            ok = isinstance(value, (int, float)) \
                and not isinstance(value, bool)
        elif kind == "int":
            ok = isinstance(value, int) and not isinstance(value, bool)
        elif kind == "bool":
            ok = isinstance(value, bool)
        elif kind == "string":
            ok = isinstance(value, str)
        elif kind == "expr":
            ok = isinstance(value, (str, int, float)) \
                and not isinstance(value, bool)
        elif kind == "enum":
            ok = isinstance(value, str) \
                and value.strip().lower() in spec.choices
        elif kind == "list":
            ok = isinstance(value, (list, tuple))
        elif kind == "dict":
            ok = isinstance(value, dict)
        if not ok:
            raise MediaEditError(
                f"{path} must be {kind}"
                + (f" (one of {list(spec.choices)})"
                   if kind == "enum" else "")
                + f", got {value!r}")
        if kind in ("number", "int") and (
                spec.lo is not None or spec.hi is not None):
            v = float(value)
            if (spec.lo is not None and v < spec.lo) or (
                    spec.hi is not None and v > spec.hi):
                raise MediaEditError(
                    f"{path}={v} outside the declared range "
                    f"[{spec.lo}, {spec.hi}]")


def effect_properties() -> dict[str, Any]:
    """The whole property registry as comparable data (JSON-safe).

    The brain/QC surface over the registry: per effect, its rung and
    per param its path, kind, default, range, keyframable family and
    doc — the same discipline §1.1e gave the generation backends.
    Deferred effects are listed separately, with their reasons.
    """
    def dump(src: dict[str, dict[str, ParamSpec]], *,
             structural: bool = False) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for name, params in src.items():
            out[name] = {
                "rung": effect_rung(name),
                "params": {
                    p: {"path": effect_property_path(name, p),
                        "kind": s.kind, "default": s.default,
                        "min": s.lo, "max": s.hi,
                        "keyframable": s.keyframable,
                        "choices": list(s.choices),
                        "doc": s.doc}
                    for p, s in params.items()},
            }
        return out

    return {"effects": dump(EFFECT_PROPERTIES),
            "keyframe_targets": dump(PROPERTY_EFFECTS),
            "deferred": dict(DEFERRED_EFFECTS),
            "reserved_params": {
                "mask": "a MaskRef dict anchoring the effect to a "
                        "region (imggen.masks.MaskRef); resolved by "
                        "the renderer, which records the mask rung",
                "mask_track": "bool — ask the renderer to track the "
                        "resolved mask across the clip's frames "
                        "(edit_engine.mask_track, translation "
                        "only); the effect record states whether "
                        "the mask tracked, partially tracked or "
                        "held, and why held"}}


def deferred_effect_reason(name: str) -> str | None:
    """The named reason an effect name is a deferral, or None.

    Registry-aware (the §1.5e wiring): while no 3D rung is
    registered, ``camera3d``'s reason is the historical
    :data:`DEFERRED_EFFECTS` text, verbatim. Once a rung serves the
    ``scene3d`` surface, the reason becomes the accurate one — the
    rung exists, but ``camera3d`` is not a 2D chain effect: 3D
    composes as a Scene3D document (:mod:`.scene3d`) or a
    MotionProject ``camera3d`` group, both resolved through the
    same registry. Either way it stays a named refusal — no builder
    is substituted here.
    """
    reason = DEFERRED_EFFECTS.get(name)
    if reason is None or name != "camera3d":
        return reason
    from .scene3d import Scene3DError, registered_renderers, resolve_renderer
    if not registered_renderers():
        return reason
    try:
        renderer, _record = resolve_renderer(surface="scene3d")
    except Scene3DError:
        return reason
    return (f"the 3D rung is chosen ({renderer.name!r} serves "
            f"Scene3D documents through edit_engine.scene3d's "
            f"registry, plan §1.5e) — but 'camera3d' is not a 2D "
            f"chain effect and has no builder here; 3D composes "
            f"as a Scene3D document or a MotionProject camera3d "
            f"group")


def _effect_filter(name: str, params: dict[str, Any],
                   ctx: dict[str, Any]) -> str:
    from .timeline import canonical_effect
    name = canonical_effect(name)
    reason = deferred_effect_reason(name)
    if reason is not None:
        raise MediaEditError(
            f"effect {name!r} is deferred, not unknown: {reason}")
    builder = EFFECTS.get(name)
    if builder is None:
        raise MediaEditError(
            f"unknown effect {name!r}; use: {sorted(EFFECTS)}")
    validate_effect_params(name, params or {})
    return builder(params or {}, ctx)


def _ctx(w: int, h: int, fps: int, duration: float, seed: int,
         beats: list[float] | None = None) -> dict[str, Any]:
    return {"w": w, "h": h, "fps": fps, "duration": duration,
            "seed": seed, "beats": beats or []}


def list_effects() -> list[str]:
    """All registered effect names (plus the structural velocity_ramp,
    freeze_frame and remove_video_background)."""
    return sorted(EFFECTS) + [
        "velocity_ramp", "freeze_frame", "remove_video_background"]
