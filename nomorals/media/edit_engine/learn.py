"""Video plug-in for the universal learner (slice B).

One registration call + one verify function — the pattern from
:mod:`nomorals.learning.demo`, with the video organ's own skill
kind: a technique becomes an edit-engine effect (a builder +
``ParamSpec`` row, rendered on a fixture clip) or an edit template
or a beat-cut assembly, and :func:`verify_video_skill` actually
RENDERS it and checks the output with ``self_review()`` + a
frames-vary check. A technique with no passing render is NOT
learned — the learner records it ``rejected``.

The research behind the techniques in this slice is named in
``examples/learned-video/`` (sources + proof renders); the mapping
from an extracted technique to a concrete recipe is
:func:`implement_video_technique` (keyword rules over the
technique's own words — the extractor is mechanical, so the hook
only ever maps what the sources actually said).

Sandbox note (this cell, 2026-12-14): the spine's keyless web
backends are unavailable here (``ddgs`` not installed, no Tavily/
Serper/Exa keys, no SearXNG instance) and the sandbox DNS resolves
every external host to CGNAT 198.18.0.0/15, which the HTTP client's
SSRF guard refuses — so the proof runs below used live
``browser.search`` discovery + ``web_extract`` through the
sanctioned egress proxy. The learner pipeline itself (extract →
implement → verify → record) is the real one; only the discovery
transport differs in this cell. On the user's box, where DNS is
normal, ``default_research`` is the path.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from ...media_edit.videos import MediaEditError
from ...learning.registry import register_module
from .effects import (
    EFFECT_PROPERTIES,
    EFFECTS,
    ParamSpec,
    effect_rung,
    list_effects,
    validate_effect_params,
)

__all__ = [
    "VIDEO_INTERESTS",
    "FIXTURE_WORDS",
    "FIXTURE_BEATS",
    "verify_video_skill",
    "implement_video_technique",
    "register_learned_effect",
    "beat_sync_cut",
    "make_fixture_clip",
    "make_green_fixture",
    "frames_vary",
    "register_video",
]

#: Capability areas the video module wants to keep learning. The
#: hourly tick picks from these, open-ended — no fixed topic list.
VIDEO_INTERESTS = [
    "TikTok video effects",
    "CapCut auto captions",
    "CapCut speed ramps",
    "CapCut beat sync editing",
    "CapCut edit templates",
    "TikTok retro filters",
    "ffmpeg video filters",
]

#: Fixture words for caption proofs ("Watch this pop now", timed to
#: a 3 s clip — one word per ~0.5 s, the word-by-word caption grid).
FIXTURE_WORDS: list[dict[str, Any]] = [
    {"text": "Watch", "start": 0.1, "end": 0.6},
    {"text": "this", "start": 0.6, "end": 1.1},
    {"text": "pop", "start": 1.1, "end": 1.6},
    {"text": "now", "start": 1.6, "end": 2.1},
]

#: Fixture beat grid for beat proofs (a 3 s clip, beats every 0.5 s).
FIXTURE_BEATS: list[float] = [0.5, 1.0, 1.5, 2.0, 2.5]

#: Fixture geometry for every proof render (small on purpose: the
#: proof is that the technique renders and passes QA, not a 4K
#: master — the proof script renders the same specs at 640x360).
FIXTURE_WIDTH = 320
FIXTURE_HEIGHT = 240
FIXTURE_FPS = 24
FIXTURE_DURATION = 3.0


# ── fixtures ────────────────────────────────────────────────────────

def _run(cmd: list[str]) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True,
                          timeout=300)
    if proc.returncode != 0:
        raise MediaEditError(
            f"fixture command failed ({proc.returncode}): "
            f"{' '.join(cmd)}\n{proc.stderr[-500:]}")


def make_fixture_clip(path: str | os.PathLike[str], *,
                      duration: float = FIXTURE_DURATION,
                      width: int = FIXTURE_WIDTH,
                      height: int = FIXTURE_HEIGHT,
                      fps: int = FIXTURE_FPS) -> str:
    """A moving test-pattern clip (``testsrc2`` — every frame differs,
    so frames-vary is meaningful). Returns the path."""
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    _run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
          "-f", "lavfi",
          "-i", f"testsrc2=size={width}x{height}:rate={fps}"
                f":duration={duration}",
          "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out)])
    return str(out)


def make_green_fixture(path: str | os.PathLike[str], *,
                       duration: float = FIXTURE_DURATION,
                       width: int = FIXTURE_WIDTH,
                       height: int = FIXTURE_HEIGHT,
                       fps: int = FIXTURE_FPS) -> str:
    """A green-screen fixture: a red box drifting over solid green —
    the subject the key effects must keep, the background they must
    replace or blur. Returns the path."""
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    _run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
          "-f", "lavfi",
          "-i", f"color=c=green:s={width}x{height}:d={duration}",
          "-f", "lavfi", "-i", "color=c=red:s=80x80:d=3",
          "-filter_complex",
          "[0:v][1:v]overlay='x=100+40*sin(t*2)':y=80",
          "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out)])
    return str(out)


def make_still(path: str | os.PathLike[str], *,
               color: tuple[int, int, int] = (200, 60, 60),
               width: int = FIXTURE_WIDTH,
               height: int = FIXTURE_HEIGHT) -> str:
    """A solid-colour still (photo_dump fixture). Returns the path."""
    from PIL import Image

    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (width, height), color).save(out)
    return str(out)


def frames_vary(path: str | os.PathLike[str], *,
                duration: float = 0.0) -> dict[str, Any]:
    """Sample 3 frames (10%/50%/90%) and check they actually vary.

    The lyric pipeline's ``_frames_vary`` idea, standalone: a render
    that is black, flat, or a single frozen frame fails even if
    ffprobe is happy. Returns {ok, distinct, hashes, detail}.
    """
    from ...media_edit.videos import video_probe

    p = Path(path)
    if not p.is_file():
        return {"ok": False, "distinct": 0, "hashes": [],
                "detail": f"no such file: {path}"}
    dur = duration or float(
        video_probe(str(p)).get("duration") or 0.0)
    if dur <= 0:
        return {"ok": False, "distinct": 0, "hashes": [],
                "detail": "could not probe duration"}
    hashes: list[str] = []
    tmp = Path(tempfile.mkdtemp(prefix="learn-video-frames-"))
    try:
        for frac in (0.1, 0.5, 0.9):
            frame = tmp / f"f{int(frac * 100)}.png"
            proc = subprocess.run(
                ["ffmpeg", "-hide_banner", "-loglevel", "error",
                 "-y", "-ss", f"{dur * frac:.3f}", "-i", str(p),
                 "-frames:v", "1", str(frame)],
                capture_output=True, text=True, timeout=120)
            if proc.returncode != 0 or not frame.is_file():
                return {"ok": False, "distinct": len(set(hashes)),
                        "hashes": hashes,
                        "detail": f"frame extract failed at {frac}"}
            hashes.append(hashlib.sha256(
                frame.read_bytes()).hexdigest()[:12])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    distinct = len(set(hashes))
    return {"ok": distinct >= 2, "distinct": distinct,
            "hashes": hashes,
            "detail": f"{distinct}/3 sampled frames distinct"}


# ── dynamic effects (the tick's future path) ───────────────────────

#: ffmpeg filters a learned recipe may name (single-filter recipes
#: only — no `;`, no labels, no second input). Anything else is a
#: refusal, not a render.
_LEARNED_FILTER_ALLOWLIST = frozenset({
    "negate", "hflip", "vflip", "unsharp", "eq", "hue", "noise",
    "gblur", "boxblur", "vignette", "colorbalance", "curves",
    "chromakey", "colorkey", "pixelize", "edgedetect", "lagfun",
    "tmix", "scale", "rotate", "fade", "format", "setsar",
})

_PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")


#: Recipes of runtime-learned effects, for idempotent re-registration:
#: verifying a skill twice (or after a restart that re-imports the
#: record) must not fail on "already exists" — the same recipe
#: re-registers as a no-op, a different recipe for the same name
#: still raises.
_LEARNED_EFFECT_RECIPES: dict[str, tuple[str, dict[str, Any]]] = {}


def register_learned_effect(name: str, filter_template: str, *,
                            param_specs: dict[str, dict[str, Any]]
                            | None = None) -> str:
    """Register a learned effect at runtime from its recipe.

    ``filter_template`` is one allowlisted ffmpeg filter with
    ``{param}`` placeholders (e.g. ``"negate"`` or
    ``"eq=saturation={saturation}"``); ``param_specs`` declares each
    placeholder's kind/default/range/doc as a :class:`ParamSpec`
    row. The effect then behaves like any registry effect — it
    renders through :func:`apply_effect` and is listed by
    ``studio_effect_properties``. The skill record carries the
    recipe, so re-verification re-registers from the record, never
    from memory. Raises :class:`MediaEditError` on a bad name, a
    non-allowlisted filter, or an undeclared placeholder.
    """
    key = str(name or "").strip()
    if not re.fullmatch(r"learned_[a-z][a-z0-9_]*", key):
        raise MediaEditError(
            f"learned effect name must be learned_<lower_snake>, "
            f"got {name!r}")
    template = str(filter_template or "").strip()
    recipe = (template, dict(param_specs or {}))
    if key in _LEARNED_EFFECT_RECIPES:
        if _LEARNED_EFFECT_RECIPES[key] == recipe:
            return key  # same recipe: idempotent re-registration
        raise MediaEditError(
            f"effect {key!r} already exists with a different recipe")
    if key in EFFECTS or key in EFFECT_PROPERTIES:
        raise MediaEditError(f"effect {key!r} already exists")
    if not template or ";" in template or "[" in template \
            or "]" in template:
        raise MediaEditError(
            "learned filter must be a single filter, no chains/labels")
    head = template.split("=", 1)[0].strip()
    if head not in _LEARNED_FILTER_ALLOWLIST:
        raise MediaEditError(
            f"filter {head!r} is not on the learned allowlist "
            f"({sorted(_LEARNED_FILTER_ALLOWLIST)})")
    specs: dict[str, ParamSpec] = {}
    for ph in sorted(set(_PLACEHOLDER_RE.findall(template))):
        raw = (param_specs or {}).get(ph)
        if raw is None:
            raise MediaEditError(
                f"learned filter placeholder {{{ph}}} has no "
                f"declared ParamSpec")
        kind = str(raw.get("kind") or "number")
        if kind not in ("number", "int", "bool", "string", "expr",
                        "enum", "list", "dict"):
            raise MediaEditError(f"bad ParamSpec kind {kind!r} for "
                                 f"{{{ph}}}")
        specs[ph] = ParamSpec(
            kind, raw.get("default"),
            raw.get("lo"), raw.get("hi"),
            raw.get("keyframable"),
            tuple(raw.get("choices") or ()),
            str(raw.get("doc") or ""))

    def _builder(params: dict[str, Any],
                 ctx: dict[str, Any]) -> str:
        values = {k: params.get(k, s.default)
                  for k, s in specs.items()}
        try:
            return template.format(**values)
        except (KeyError, ValueError) as exc:
            raise MediaEditError(
                f"learned effect {key!r} could not format its "
                f"filter: {exc}") from exc

    _builder.__name__ = f"_fx_{key}"
    EFFECTS[key] = _builder
    EFFECT_PROPERTIES[key] = specs
    keyframable = tuple(p for p, s in specs.items() if s.keyframable)
    if keyframable:
        from .effects import KEYFRAMABLE_PARAMS

        KEYFRAMABLE_PARAMS[key] = keyframable
    _LEARNED_EFFECT_RECIPES[key] = recipe
    return key


# ── beat-cut (learned technique 5, engine-level op) ───────────────

def beat_sync_cut(clips: list[str], beats: list[float], out: str, *,
                  fps: int = FIXTURE_FPS, width: int = FIXTURE_WIDTH,
                  height: int = FIXTURE_HEIGHT, seed: int = 0,
                  drop_flash: bool = True) -> dict[str, Any]:
    """CapCut Auto Cut / Beat Sync, engine-level: cut the clips on
    the beat grid (round-robin over the clips, frame-quantized via
    :func:`plan_from_cut_points`), then flash on the cut boundaries.

    The guides' method (editlogic.io beat-sync guide; capcut.com
    Auto Cut): Auto Beat places markers, Beat Sync trims each clip
    so its end lands on a marker, and a flash/shake sits on the
    strongest beats. ``beats`` is the marker grid in seconds (the
    production caller passes ``TimingDept.beat_times``; the fixture
    grid is :data:`FIXTURE_BEATS`). Returns the render report dict.
    """
    from .render import apply_effect, plan_from_cut_points, render_timeline
    from .timeline import Clip, Timeline, Track

    if not clips:
        raise MediaEditError("beat_sync_cut needs at least one clip")
    if len(beats) < 2:
        raise MediaEditError("beat_sync_cut needs at least 2 beats")
    plan = plan_from_cut_points(len(clips), [float(b) for b in beats],
                                fps=fps)
    total = sum(d for _ci, d in plan)
    tl = Timeline(
        video=Track(clips=[Clip(path=str(c)) for c in clips]),
        width=width, height=height, fps=fps, seed=seed)
    rep = render_timeline(tl, segments=plan, out=str(out))
    if not drop_flash:
        rep["beat_plan"] = plan
        rep["beat_total"] = round(total, 3)
        return rep
    # cut boundaries in program time (grid minus its first point)
    grid = sorted(float(b) for b in beats)
    boundaries = [round(b - grid[0], 3) for b in grid[1:]]
    flashed = apply_effect(
        rep["output"], "drop_flash",
        out=str(Path(out).with_name(Path(out).stem + ".flash.mp4")),
        beats=boundaries, fps=fps)
    rep["beat_plan"] = plan
    rep["beat_total"] = round(total, 3)
    rep["drop_flash"] = flashed
    rep["output"] = flashed["output"]
    rep["bytes"] = flashed["bytes"]
    return rep


# ── verify ──────────────────────────────────────────────────────────

def _self_review_output(output: str, *, expect_duration: float,
                        width: int, height: int,
                        fps: int) -> dict[str, Any]:
    """ffprobe assertions over a rendered file (RenderReport)."""
    from .render import RenderReport

    p = Path(output)
    report = RenderReport(
        output=str(p), bytes=p.stat().st_size if p.is_file() else 0,
        duration=float(expect_duration), width=width, height=height,
        fps=float(fps))
    report.self_review(expect_duration=float(expect_duration))
    return {"passed": bool(report.passed), "checks": report.checks,
            "duration": report.duration, "width": report.width,
            "height": report.height, "fps": report.fps}


def _expected_duration(impl: dict[str, Any],
                       fixture_duration: float) -> float:
    """The duration a correct render of this recipe must have."""
    effect = str(impl.get("effect") or "")
    params = impl.get("params") or {}
    if effect == "freeze_frame":
        return fixture_duration + float(params.get("duration", 0.5))
    if effect == "velocity_ramp":
        from .render import _velocity_pieces

        ramps = params.get("ramps")
        if ramps:
            pieces = _velocity_pieces(fixture_duration, ramps,
                                      fps=float(FIXTURE_FPS))
            return sum((x1 - x0) / s for x0, x1, s in pieces)
        speed = float(params.get("speed", 2.0))
        at = params.get("at") or (0.0, fixture_duration)
        a, b = float(at[0]), float(at[1])
        return (fixture_duration - (b - a)) + (b - a) / speed
    return fixture_duration


def verify_video_skill(skill: dict[str, Any]) -> dict[str, Any]:
    """Run a video skill's recipe; return ``{"ok", "evidence"}``.

    Kinds: ``edit_engine_effect`` (effect + params, rendered with
    :func:`apply_effect` on a fixture clip), ``edit_template``
    (template + clips, rendered with :func:`apply_template`),
    ``beat_cut`` (clips + beats, rendered with
    :func:`beat_sync_cut`), ``dynamic_effect`` (a learned filter
    recipe, registered then rendered like an effect). Anything else
    — including the generic ``recipe`` the learner records when the
    module has no mapping — is refused without a render: a skill
    that cannot run is NOT learned.
    """
    skill = skill or {}
    impl = skill.get("implementation") or {}
    kind = str(impl.get("kind") or "")
    name = str(skill.get("name") or impl.get("technique") or kind)
    if kind not in ("edit_engine_effect", "edit_template",
                    "beat_cut", "dynamic_effect"):
        return {"ok": False,
                "evidence": f"no runnable video recipe for {name!r} "
                            f"(kind {kind!r}) — refusing to claim it"}
    tmp = Path(tempfile.mkdtemp(prefix="learn-video-verify-"))
    t0 = time.monotonic()
    try:
        if kind == "dynamic_effect":
            effect = register_learned_effect(
                str(impl.get("effect") or ""),
                str(impl.get("filter") or ""),
                param_specs=impl.get("param_specs") or {})
            impl = {**impl, "kind": "edit_engine_effect",
                    "effect": effect}
            kind = "edit_engine_effect"
        if kind == "edit_engine_effect":
            effect = str(impl.get("effect") or "")
            params = dict(impl.get("params") or {})
            if effect not in EFFECTS and effect not in (
                    "velocity_ramp", "freeze_frame",
                    "remove_video_background"):
                filt = str(impl.get("filter") or "")
                if not filt:
                    return {"ok": False,
                            "evidence": f"unknown effect {effect!r} "
                                        f"and no filter recipe to "
                                        f"register — refusing"}
                effect = register_learned_effect(
                    f"learned_{effect}" if not effect.startswith(
                        "learned_") else effect, filt,
                    param_specs=impl.get("param_specs") or {})
                impl = {**impl, "effect": effect}
            validate_effect_params(effect, params)
            fixture = (make_green_fixture(tmp / "fixture.mp4")
                       if impl.get("fixture") == "green"
                       else make_fixture_clip(tmp / "fixture.mp4"))
            expect = _expected_duration(impl, FIXTURE_DURATION)
            from .render import apply_effect

            run = apply_effect(
                fixture, effect, out=str(tmp / "render.mp4"),
                fps=FIXTURE_FPS, **params)
            render_s = float(run.get("seconds") or 0.0)
            output = str(run["output"])
        elif kind == "edit_template":
            from .templates import apply_template

            template = str(impl.get("template") or "")
            if template == "photo_dump":
                # A photo dump is stills, not clips: the template
                # holds each still for ``still_duration`` (1 s), so
                # the expected duration is n_clips × 1 s. Verifying
                # it on video clips would render each clip in full
                # (3 s) and fail the duration check for the wrong
                # reason — the template is fine, the fixture is not.
                clips = [make_still(tmp / f"still{i}.png")
                         for i in range(int(impl.get("n_clips") or 1))]
            else:
                clips = [make_fixture_clip(tmp / f"clip{i}.mp4")
                         for i in range(int(impl.get("n_clips") or 1))]
            kw: dict[str, Any] = {
                "beats": list(FIXTURE_BEATS),
                "words": [dict(w) for w in FIXTURE_WORDS],
                "duration": FIXTURE_DURATION,
                "fps": FIXTURE_FPS,
                "width": FIXTURE_WIDTH, "height": FIXTURE_HEIGHT,
            }
            kw.update(impl.get("template_kw") or {})
            t_render = time.monotonic()
            rep = apply_template(template, clips,
                                 str(tmp / "render.mp4"), **kw)
            render_s = time.monotonic() - t_render
            output = str(rep["output"])
            expect = _template_expected_duration(
                template, clips, kw, rep)
        else:  # beat_cut
            clips = [make_fixture_clip(tmp / f"clip{i}.mp4")
                     for i in range(int(impl.get("n_clips") or 2))]
            beats = [float(b) for b in
                     (impl.get("beats") or FIXTURE_BEATS)]
            t_render = time.monotonic()
            rep = beat_sync_cut(
                clips, beats, str(tmp / "render.mp4"),
                fps=FIXTURE_FPS, width=FIXTURE_WIDTH,
                height=FIXTURE_HEIGHT)
            render_s = time.monotonic() - t_render
            output = str(rep["output"])
            expect = float(rep.get("beat_total") or FIXTURE_DURATION)
        review = _self_review_output(
            output, expect_duration=expect, width=FIXTURE_WIDTH,
            height=FIXTURE_HEIGHT, fps=FIXTURE_FPS)
        vary = frames_vary(output, duration=expect)
        ok = bool(review["passed"]) and bool(vary["ok"])
        evidence = (
            f"rendered {name} ({kind}) in {render_s:.2f}s "
            f"(wall {time.monotonic() - t0:.2f}s) → {output} "
            f"({review['width']}x{review['height']} @ "
            f"{review['fps']}fps, {review['duration']:.2f}s); "
            f"self_review passed={review['passed']} "
            f"[{', '.join(c['name'] + ':' + ('ok' if c['ok'] else 'FAIL') for c in review['checks'])}]; "
            f"frames_vary: {vary['detail']}")
        if not ok:
            evidence += (" — REJECTED: render did not pass QA")
        return {"ok": ok, "evidence": evidence}
    except Exception as exc:  # noqa: BLE001 - a raising verify fails
        return {"ok": False,
                "evidence": f"verify raised for {name!r}: "
                            f"{type(exc).__name__}: {exc}"}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _template_expected_duration(template: str, clips: list[str],
                                kw: dict[str, Any],
                                rep: dict[str, Any]) -> float:
    """The duration a correct template render must have."""
    if template == "velocity_edit":
        from .render import _velocity_pieces
        from .templates import _velocity_ramps_for_beats

        ramps = _velocity_ramps_for_beats(
            [float(b) for b in (kw.get("beats") or [])],
            float(kw.get("duration") or FIXTURE_DURATION))
        pieces = _velocity_pieces(
            float(kw.get("duration") or FIXTURE_DURATION), ramps,
            fps=float(kw.get("fps") or FIXTURE_FPS))
        return sum((x1 - x0) / s for x0, x1, s in pieces)
    if template == "photo_dump":
        return len(clips) * float(kw.get("still_duration") or 1.0)
    if template == "amv":
        # Beat-grid cuts: the render spans the cut grid (first beat
        # to last beat), not the whole clip — plan_from_cut_points
        # quantizes the grid differences, so the total is the span.
        beats = [float(b) for b in (kw.get("beats") or [])]
        if len(beats) >= 2:
            return max(beats) - min(beats)
    return FIXTURE_DURATION


# ── implement (extracted technique → concrete recipe) ──────────────

#: Keyword rules mapping an extracted technique's own words to a
#: recipe. Ordered: templates first (a "velocity template" is a
#: template, not a bare ramp), then the keyed looks, then the beat
#: grid, then captions, then speed, then freeze. A technique that
#: matches nothing gets the generic recipe — and the verifier
#: refuses it, so the registry never claims an unmapped technique.
def implement_video_technique(technique: dict[str, Any]
                              ) -> dict[str, Any]:
    technique = technique or {}
    text = " ".join([
        str(technique.get("name") or ""),
        str(technique.get("description") or ""),
    ]).lower()
    sources = technique.get("sources") or []

    def _recipe(kind: str, **kw: Any) -> dict[str, Any]:
        out: dict[str, Any] = {
            "kind": kind,
            "technique": str(technique.get("name") or ""),
            "sources": sources,
        }
        out.update(kw)
        return out

    if "template" in text:
        if "amv" in text or "anime" in text:
            template = "amv"
        elif "photo" in text:
            template = "photo_dump"
        elif "lyric" in text:
            template = "lyric_video"
        else:
            template = "velocity_edit"
        return _recipe("edit_template", template=template, n_clips=2)
    if "green screen" in text:
        return _recipe("edit_engine_effect", effect="green_screen",
                       params={}, fixture="green")
    if "background" in text and "blur" in text:
        return _recipe("edit_engine_effect",
                       effect="background_blur",
                       params={"radius": 12.0}, fixture="green")
    if "vhs" in text or "tracking" in text:
        return _recipe("edit_engine_effect", effect="vhs", params={})
    if "pixelate" in text or "pixel" in text:
        return _recipe("edit_engine_effect", effect="pixelate",
                       params={"size": 16})
    if "edge glow" in text or "edgedetect" in text \
            or "neon outline" in text:
        return _recipe("edit_engine_effect", effect="edge_glow",
                       params={})
    if "posterize" in text:
        return _recipe("edit_engine_effect", effect="posterize",
                       params={"levels": 4})
    if "hue" in text or "rainbow" in text:
        return _recipe("edit_engine_effect", effect="hue_cycle",
                       params={"period": 4.0})
    if "beat sync" in text or "auto cut" in text \
            or ("beat" in text and "cut" in text):
        return _recipe("beat_cut", beats=list(FIXTURE_BEATS),
                       n_clips=2)
    if "flash" in text and ("beat" in text or "drop" in text):
        return _recipe("edit_engine_effect", effect="drop_flash",
                       params={"beats": list(FIXTURE_BEATS)})
    if any(k in text for k in (
            "caption", "word-by-word", "word punch", "karaoke pop",
            "kinetic typography", "hormozi", "word pop")):
        if "bounce" in text:
            animate = "bounce"
        elif "slide" in text:
            animate = "slide"
        elif "color" in text or "keyword" in text:
            animate = "color_cycle"
        else:
            animate = "pop"
        return _recipe(
            "edit_engine_effect", effect="caption_pop",
            params={"words": [dict(w) for w in FIXTURE_WORDS],
                    "style": "hormozi", "animate": animate})
    if any(k in text for k in (
            "speed ramp", "velocity", "curve", "slow motion",
            "slow-mo")):
        return _recipe(
            "edit_engine_effect", effect="velocity_ramp",
            params={"ramps": [[0.0, 0.5, 1.0],
                              [0.5, 2.0, 1.0, 0.4, "smooth"],
                              [2.0, 3.0, 2.0]]})
    if "freeze" in text:
        return _recipe("edit_engine_effect", effect="freeze_frame",
                       params={"time": 1.0, "duration": 0.8})
    # No mapping — the generic recipe, which verify refuses.
    return {
        "kind": "recipe",
        "technique": str(technique.get("name") or ""),
        "description": str(technique.get("description") or ""),
        "sources": sources,
    }


# ── registration ────────────────────────────────────────────────────

def register_video(db: Any = None):
    """Register the video module (also runs at import, in memory)."""
    return register_module(
        "video",
        interests=list(VIDEO_INTERESTS),
        verify=verify_video_skill,
        implement=implement_video_technique,
        db=db,
    )


# The one registration call — runs at import, in memory only
# (the tick persists it when it has a DB).
register_video()
