"""CapCut-style edit templates — named, one-tap edit recipes.

Slice B (learned technique 6): CapCut's Templates tab is a pre-built
project — the speed ramps, beat-synced cuts, shakes and zooms already
timed out — where you just drop in your own clips and export
(capsapk.com/capcut-velocity-template). The same idea here: each
template is an :class:`~.spec.EditSpec`-producing function over the
caller's clips, validated by the engine's own registry and rendered
by the existing :func:`~.spec.render_report`. No new renderer, no
new effect — composition of the learned techniques, which is what
makes the other five actually reachable in one tap.

Sources (live web, Dec 2026):
* velocity styles + presets Montage/Hero/Bullet/Jump Cut/Flash In/
  Flash Out and Style presets Flash/Blur Shake/Fade Blur/Retro Zoom/
  Rainbow — shotkit.com/velocity-capcut
* template anatomy (speed ramps, beat-synced cuts, shakes, zooms
  timed out; 3–8 clip slots; styles smooth velocity / velocity shake
  / slow-zoom velocity / beat-sync velocity / photo velocity) —
  capsapk.com/capcut-velocity-template
* preset table + beat-sync method — editatease.com/blogs/how-to-do-
  velocity-edit-in-capcut
* AMV velocity (fast-paced clips, rapid 4-frame cuts on high-BPM
  trap) and Y2K glitch velocity — capcutpro-apks.com/top-10-
  velocity-slow-mo-capcut-templates-direct-links
"""

from __future__ import annotations

from typing import Any

from ...media_edit.videos import MediaEditError
from .spec import EditSpec, render_report
from .timeline import Clip, Effect, Transition

__all__ = [
    "EDIT_TEMPLATES",
    "list_templates",
    "build_template",
    "apply_template",
]

#: Template name → {description, source, build}. ``build`` takes
#: (clips, **kwargs) and returns an EditSpec. ``clips`` are paths
#: (video, or still images — the renderer materialises stills via
#: ``_materialize_stills``); ``beats`` is a beat grid in seconds;
#: ``words`` is timed caption words [{text, start, end}].
EDIT_TEMPLATES: dict[str, dict[str, Any]] = {}


def _velocity_ramps_for_beats(beats: list[float], dur: float,
                              *, slow: float = 0.4,
                              fast: float = 2.0) -> list[tuple]:
    """CapCut velocity curve around beats: slow ON the beat, fast
    between them (inkroy.com/learn/how-to-make-a-velocity-edit-in-
    capcut; editatease velocity guide). Each beat gets a ±0.25 s
    slow window with eased edges; the gaps run fast."""
    ramps: list[tuple] = []
    points = sorted(b for b in beats if 0.0 <= b <= dur)
    if not points:
        points = [dur / 3.0, 2.0 * dur / 3.0]
    cursor = 0.0
    for b in points:
        lo, hi = max(0.0, b - 0.25), min(dur, b + 0.25)
        # Beats closer than 0.5 s apart have overlapping slow windows:
        # never rewind — the window starts at the cursor (the end of
        # the previous window), so the ramps stay gapless and
        # non-overlapping. Overlapping entries render a wrong-length
        # clip (the pieces math double-counts the overlap while the
        # chain takes the first match), so the generator must not
        # emit them in the first place.
        lo = max(lo, cursor)
        if lo > cursor:
            ramps.append((cursor, lo, fast, fast, "smooth"))
        if hi > lo:
            ramps.append((lo, hi, fast, slow, "smooth"))
            rec_end = min(dur, hi + 0.25)
            if rec_end > hi:
                ramps.append((hi, rec_end, slow, fast, "smooth"))
            cursor = rec_end
        else:
            cursor = max(cursor, hi)
    if cursor < dur:
        ramps.append((cursor, dur, fast))
    return ramps


def _build_velocity_edit(clips: list[str], **kw: Any) -> EditSpec:
    """Velocity edit: eased speed ramps around the beats + shake on
    the peaks + drop flash on the beats (the capsapk template
    anatomy: speed ramps, beat-synced cuts, shakes, zooms timed
    out). One clip; beats default to thirds of the clip."""
    if not clips:
        raise MediaEditError("velocity_edit needs at least one clip")
    beats = [float(b) for b in (kw.get("beats") or [])]
    dur = float(kw.get("duration") or 3.0)
    ramps = _velocity_ramps_for_beats(beats, dur)
    fx = [
        Effect(name="velocity_ramp", params={"ramps": ramps}),
        Effect(name="shake", params={"amplitude": 10.0}),
        Effect(name="drop_flash",
               params={"beats": beats or [dur / 3.0, 2.0 * dur / 3.0]}),
    ]
    return EditSpec(
        clips=[Clip(path=clips[0], effects=fx)],
        fps=int(kw.get("fps") or 30),
        width=int(kw.get("width") or 640),
        height=int(kw.get("height") or 360),
        seed=int(kw.get("seed") or 0))


def _build_photo_dump(clips: list[str], **kw: Any) -> EditSpec:
    """Photo dump: stills/clips as a Ken Burns slideshow with flash
    boundaries (capsapk "photo velocity": Ken Burns pans with
    velocity ramps over stills). Each item gets an alternating
    ken_burns direction; ``still_duration`` sets the per-item hold
    for images (the renderer materialises them)."""
    if not clips:
        raise MediaEditError("photo_dump needs at least one clip")
    hold = float(kw.get("still_duration") or 1.0)
    made: list[Clip] = []
    for i, path in enumerate(clips):
        direction = "in" if i % 2 == 0 else "out"
        made.append(Clip(
            path=path, duration=hold,
            effects=[Effect(name="ken_burns", params={
                "zoom": 1.2, "direction": direction})]))
    return EditSpec(
        clips=made, transition=Transition(kind="flash", duration=0.06),
        fps=int(kw.get("fps") or 30),
        width=int(kw.get("width") or 640),
        height=int(kw.get("height") or 360),
        seed=int(kw.get("seed") or 0))


def _build_lyric_video(clips: list[str], **kw: Any) -> EditSpec:
    """Lyric-video template: caption_pop over the clip with a beat
    pulse on the grid (the word-by-word caption + beat-synced zoom
    pairing the beat-sync guides describe)."""
    if not clips:
        raise MediaEditError("lyric_video needs at least one clip")
    words = kw.get("words") or []
    beats = [float(b) for b in (kw.get("beats") or [])]
    fx = [Effect(name="caption_pop", params={
        "words": words,
        "style": str(kw.get("caption_style") or "hormozi"),
        "animate": str(kw.get("caption_animate") or "pop")})]
    if beats:
        fx.append(Effect(name="beat_pulse", params={
            "beats": beats, "strength": 0.08}))
    return EditSpec(
        clips=[Clip(path=clips[0], effects=fx)],
        fps=int(kw.get("fps") or 30),
        width=int(kw.get("width") or 640),
        height=int(kw.get("height") or 360),
        seed=int(kw.get("seed") or 0))


def _build_amv(clips: list[str], **kw: Any) -> EditSpec:
    """AMV: rapid cuts on the beat grid (4-frame-style short takes
    on high-BPM music, capcutpro-apks AMV velocity) with an rgb
    split burst and a drop flash on the grid."""
    if not clips:
        raise MediaEditError("amv needs at least one clip")
    beats = [float(b) for b in (kw.get("beats") or [])]
    fx = [Effect(name="rgb_split", params={"shift": 8.0}),
          Effect(name="drop_flash", params={"beats": beats})] \
        if beats else [Effect(name="rgb_split",
                              params={"shift": 8.0})]
    made = [Clip(path=p, effects=list(fx)) for p in clips]
    return EditSpec(
        clips=made, cut_points=beats or None,
        transition=Transition(kind="glitch_cut"),
        fps=int(kw.get("fps") or 30),
        width=int(kw.get("width") or 640),
        height=int(kw.get("height") or 360),
        seed=int(kw.get("seed") or 0))


def _build_talking_head(clips: list[str], **kw: Any) -> EditSpec:
    """Talking-head clean-up: caption_pop + a subtle punch zoom, so
    a static talking clip reads as edited (the caption-first half
    of the census's tighten + captions + reframe recipe; tighten
    and auto_reframe compose before/after this template, they are
    separate renders, not hidden inside it)."""
    if not clips:
        raise MediaEditError(
            "talking_head_cleanup needs at least one clip")
    words = kw.get("words") or []
    fx = [Effect(name="punch_zoom", params={"zmax": 1.08})]
    if words:
        fx.append(Effect(name="caption_pop", params={
            "words": words, "style": "hormozi", "animate": "pop"}))
    return EditSpec(
        clips=[Clip(path=clips[0], effects=fx)],
        fps=int(kw.get("fps") or 30),
        width=int(kw.get("width") or 640),
        height=int(kw.get("height") or 360),
        seed=int(kw.get("seed") or 0))


EDIT_TEMPLATES.update({
    "velocity_edit": {
        "description": ("CapCut velocity edit: eased speed ramps "
                        "around the beats (slow on the hit, fast "
                        "between), shake on the peaks, drop flash on "
                        "the beats."),
        "source": "https://capsapk.com/capcut-velocity-template/",
        "build": _build_velocity_edit,
    },
    "photo_dump": {
        "description": ("Photo velocity: stills/clips as a Ken Burns "
                        "slideshow with flash boundaries, alternating "
                        "zoom direction per item."),
        "source": "https://capsapk.com/capcut-velocity-template/",
        "build": _build_photo_dump,
    },
    "lyric_video": {
        "description": ("Lyric-video template: word-by-word caption "
                        "pop over the clip with a beat pulse on the "
                        "grid."),
        "source": ("https://www.vidpal.ai/blog/how-to-make-hormozi-"
                   "style-captions-2026"),
        "build": _build_lyric_video,
    },
    "amv": {
        "description": ("AMV velocity: rapid beat-grid cuts with an "
                        "rgb-split burst and drop flash on the grid."),
        "source": ("https://capcutpro-apks.com/top-10-velocity-slow-"
                   "mo-capcut-templates-direct-links/"),
        "build": _build_amv,
    },
    "talking_head_cleanup": {
        "description": ("Talking-head clean-up: caption pop + subtle "
                        "punch zoom over a static talking clip."),
        "source": ("https://www.tykytok.com/posts/how-to-style-your-"
                   "captions-to-match-the-viral-kinetic-typography-"
                   "look/"),
        "build": _build_talking_head,
    },
})


def list_templates() -> list[dict[str, Any]]:
    """Every template: name, description, source."""
    return [{"name": name,
             "description": spec["description"],
             "source": spec["source"]}
            for name, spec in sorted(EDIT_TEMPLATES.items())]


def build_template(name: str, clips: list[str],
                   **kw: Any) -> EditSpec:
    """Build the named template's EditSpec over ``clips``.

    ``kw``: beats (beat grid, seconds), words (timed caption
    words), still_duration (per-item hold for photo_dump),
    caption_style / caption_animate, duration (clip length hint
    for velocity_edit), fps / width / height / seed.
    Raises MediaEditError on an unknown template or missing clips.
    """
    key = str(name or "").strip().lower()
    spec = EDIT_TEMPLATES.get(key)
    if spec is None:
        raise MediaEditError(
            f"unknown edit template {name!r}; use: "
            f"{sorted(EDIT_TEMPLATES)}")
    return spec["build"]([str(c) for c in (clips or [])], **kw)


def apply_template(name: str, clips: list[str], out: str,
                   **kw: Any) -> dict[str, Any]:
    """Build + render a template → the render report dict."""
    spec = build_template(name, clips, **kw)
    spec.out = str(out)
    return render_report(spec)
