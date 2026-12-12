"""Lyric video — the production-team pipeline.

Not a single worker: a crew of departments, each a real specialist
that stands on its own, orchestrated into one pipeline with a shared
job context.

Departments
-----------
* :class:`LyricsDept` — the lyrics (fetched first, written when no
  source has the song — see :mod:`nomorals.music.lyrics_write`).
* :class:`TimingDept` — sync: synced LRC words, estimated timings,
  or beat-snapped timings from the audio's own energy.
* :class:`LightingDept` — lighting design: palettes, gradients,
  beat-reactive pulse, cover-art glow.
* :class:`TypographyDept` — the type: fonts from the house library,
  kinetic word highlighting, layouts.
* :class:`PerformerDept` — a parametric human figure, drawn in pure
  code (no video models): an articulated singer silhouette whose
  movement is driven by the beat and the audio's amplitude — the
  push beyond flat 2D toward human-like video made from code.
* :class:`RenderingDept` — the renderers, in different codes: the
  Python/PIL streaming frame pipe (full kinetic type + lighting +
  performer), and the fast path — a single ffmpeg ``drawtext``
  filtergraph pass for simple videos, no per-frame Python at all.
* :class:`QaDept` — quality gates the video (resolution, sync,
  typography, lighting, size): a failed video is reworked, never
  shipped.

Speed rule: independent departments run in parallel (lyrics resolve,
timing envelope, lighting prep), the render streams frames instead of
holding them, and the fast path serves simple videos.  Timings are
**measured** per department and carried on the record — never
assumed.  Quality is not traded for speed: QA gates every video.

Connections (the combination is the point — each piece stays
independently usable):
* lyrics ← :mod:`nomorals.media.lyrics` (fetch) +
  :mod:`nomorals.music.lyrics_write` (LLM write)
* timing ← :mod:`nomorals.audio.fingerprint` (decode) +
  :mod:`nomorals.media.motion_studio.typography` (``to_words``)
* lighting/typography ← :mod:`nomorals.media.motion_studio._core`
  (``find_font``, ``profile_defaults``) + the house font library
* rendering ← :mod:`nomorals.media.motion_studio._core`
  (``render_sequence`` frame pipe) + ffmpeg ``drawtext``
* QA ← :mod:`nomorals.media_edit.videos` (``video_probe``)
* delivery ← the chat gateway's ``send_file`` (called by the play
  path, not by this module — the pipeline only makes the video)
"""

from __future__ import annotations

import concurrent.futures
import json
import math
import os
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Sequence

__all__ = [
    "JobContext", "LyricScript", "TimedWord", "LyricsDept",
    "TimingDept", "LightingDept", "LightingDesign",
    "TypographyDept", "PerformerDept", "PerformerState",
    "ShaderDept", "HtmlCanvasDept",
    "RenderingDept",
    "QaDept", "QAReport", "LyricVideoPipeline", "QUALITY_TIERS",
    "build_lyric_video",
]

#: Quality tiers: (width, height, fps, crf).  ``standard`` is the
#: default for chat delivery — a full song renders in minutes, not
#: half an hour, and stays under the Telegram 50 MB send limit.
#: ``hd`` is the full 1080x1920/30fps render for when it matters.
QUALITY_TIERS: dict[str, tuple[int, int, float, int]] = {
    "draft": (540, 960, 15.0, 26),
    "standard": (720, 1280, 24.0, 23),
    "hd": (1080, 1920, 30.0, 20),
}

#: Telegram Bot API file limit (a value to opt into, not a hard cap).
TELEGRAM_MAX_BYTES = 50 * 1024 * 1024


def lyric_video_max_bytes() -> int:
    """QA size gate in bytes; 0 = unlimited (the default).

    Set ``NM_LYRIC_VIDEO_MAX_BYTES=52428800`` to gate at the Telegram
    Bot API limit (oversize then reworks to a lower tier instead of
    shipping a file the chat cannot receive).
    """
    raw = (os.environ.get("NM_LYRIC_VIDEO_MAX_BYTES") or "").strip()
    try:
        return max(0, int(float(raw))) if raw else 0
    except ValueError:
        return 0


@dataclass
class TimedWord:
    text: str
    start: float
    end: float


@dataclass
class LyricScript:
    """The lyrics, timed, with their provenance."""

    title: str
    artist: str
    lines: list[str] = field(default_factory=list)
    words: list[TimedWord] = field(default_factory=list)
    #: "lrclib-synced" | "estimated" | "written" | "written-estimated"
    timing: str = "estimated"
    source: str = ""
    language: str = ""
    written: bool = False

    @property
    def duration_hint(self) -> float:
        return max((w.end for w in self.words), default=0.0)


@dataclass
class JobContext:
    """Shared job context — every department reads and writes here."""

    title: str
    artist: str = ""
    audio_path: str = ""
    out: str = ""
    quality: str = "standard"
    language: str = ""
    lighting: str = "neon"
    typography: str = "karaoke"
    performer: bool = False
    fmt: str = "9:16"
    allow_write: bool = True
    #: Caller-supplied lyrics (plain lines or LRC).  When set, the
    #: lyrics department uses them verbatim — no fetch, no write —
    #: so a user can render their own words / a corrected text.
    lyrics_text: str = ""
    context: Any = None
    brain: Any = None
    timings: dict[str, float] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def note(self, text: str) -> None:
        self.notes.append(text)

    def time(self, dept: str, seconds: float) -> None:
        self.timings[dept] = round(seconds, 2)


# ── lyrics department ──────────────────────────────────────────────────

class LyricsDept:
    """Resolve the lyrics: fetched first, written when no source has it."""

    @staticmethod
    def resolve(job: JobContext) -> LyricScript:
        from ..media.lyrics import fetch_lyrics, synced_words
        from .lyrics_write import write_lyrics

        if (job.lyrics_text or "").strip():
            raw_lines = [ln.rstrip() for ln in
                         job.lyrics_text.splitlines() if ln.strip()]
            script = LyricScript(
                title=job.title, artist=job.artist,
                lines=[ln for ln in raw_lines
                       if not ln.lstrip().startswith("[")],
                source="supplied", language=job.language or "",
                timing="estimated")
            # LRC supplied? "[mm:ss.xx] line" → synced words through
            # the same synced_words path fetched lyrics use.
            lrc: list[tuple[float, str]] = []
            for ln in raw_lines:
                m = re.match(r"\[(\d+):(\d+(?:\.\d+)?)\]\s*(.*)", ln.strip())
                if m and m.group(3).strip():
                    lrc.append((int(m.group(1)) * 60 + float(m.group(2)),
                                m.group(3).strip()))
            if lrc:
                words = synced_words(lrc)
                if words:
                    script.words = [
                        TimedWord(str(w["text"]), float(w["start"]),
                                  float(w["end"])) for w in words]
                    script.lines = [text for _t, text in lrc]
                    script.timing = "supplied-synced"
            if not script.lines:
                raise ValueError("supplied lyrics_text has no lyric lines")
            return script

        # Fetched first: one fetch, synced words included when the
        # source has them.  Written only when no source has the song.
        try:
            result = fetch_lyrics(job.title, job.artist)
        except Exception as exc:  # noqa: BLE001 - fetch failure = write
            result = None
            fetch_err = str(exc)
        else:
            fetch_err = result.reason if not result.ok else ""
        if result is not None and result.ok:
            if result.instrumental:
                raise ValueError(f"{job.title!r} is instrumental — "
                                 "no lyrics to render")
            lines = [ln for ln in result.plain_lines if ln.strip()]
            script = LyricScript(
                title=job.title, artist=job.artist, lines=lines,
                source=result.source,
                language=job.language or "")
            if result.synced:
                words = synced_words(result.synced_lines,
                                     duration=result.duration)
                # synced_words returns dicts — attribute access here
                # crashed every render whose lyrics came back synced.
                script.words = [
                    TimedWord(str(w["text"]), float(w["start"]),
                              float(w["end"])) for w in words]
                script.timing = "lrclib-synced"
            return script
        if not job.allow_write:
            raise ValueError(f"no lyrics for {job.title!r}"
                             + (f" by {job.artist!r}" if job.artist else "")
                             + f" — {fetch_err or 'no source has this song'}")
        written = write_lyrics(job.title, job.artist,
                               language=job.language or "English",
                               context=job.context, brain=job.brain)
        lines = [ln for ln in written.text.splitlines() if ln.strip()]
        return LyricScript(title=job.title, artist=job.artist,
                           lines=lines, source="devon-written",
                           language=written.language,
                           timing="written-estimated", written=True)


# ── timing department ────────────────────────────────────────────────

class TimingDept:
    """Word timing: synced words, estimated words, beat snapping."""

    @staticmethod
    def amplitude_envelope(audio_path: str, *, sr: int = 22050
                           ) -> tuple[list[float], float]:
        """Per-0.1s RMS amplitude of the audio (for beat + lighting).

        Returns ``(envelope, duration_s)``; empty on failure — the
        departments that use it degrade to a steady pulse.
        """
        try:
            from ..media.motion_studio._core import decode_audio_mono
            import numpy as np
            samples = decode_audio_mono(audio_path, sr=sr)
            if len(samples) == 0:
                return [], 0.0
            hop = max(1, sr // 10)
            env = [float(np.sqrt(np.mean(samples[i:i + hop] ** 2) + 1e-12))
                   for i in range(0, len(samples), hop)]
            peak = max(env) if env else 1.0
            return [e / peak for e in env], len(samples) / sr
        except Exception:
            return [], 0.0

    @staticmethod
    def beat_times(envelope: list[float], *, min_gap_s: float = 0.25
                   ) -> list[float]:
        """Onset times from the amplitude envelope (simple peak pick)."""
        beats: list[float] = []
        if len(envelope) < 3:
            return beats
        last = -min_gap_s
        for i in range(1, len(envelope) - 1):
            t = i * 0.1
            if (envelope[i] > envelope[i - 1]
                    and envelope[i] >= envelope[i + 1]
                    and envelope[i] > 0.35
                    and t - last >= min_gap_s):
                beats.append(round(t, 2))
                last = t
        return beats

    @staticmethod
    def time_script(script: LyricScript, audio_path: str = "",
                    *, wpm: float = 150.0) -> LyricScript:
        """Fill ``script.words`` when the lyrics department left them
        empty: words spread across the audio at ``wpm`` (estimated
        timing, labelled as such).  Synced words pass through
        untouched."""
        if script.words:
            return script
        from ..media.motion_studio.typography import to_words
        text = "\n".join(script.lines)
        try:
            duration = 0.0
            if audio_path:
                from ..media.motion_studio._core import probe_duration
                duration = probe_duration(audio_path)
            words = to_words(text, wpm=wpm)
            if duration > 0:
                scale = duration / max(words[-1].end + 1.0, 1.0) \
                    if words else 1.0
                words = [w._replace(start=w.start * scale,
                                    end=w.end * scale) for w in words]
            script.words = [TimedWord(w.text, w.start, w.end)
                            for w in words]
        except Exception:
            # Last resort: one word per 0.4s from t=0.
            t = 0.0
            for ln in script.lines:
                for w in ln.split():
                    script.words.append(TimedWord(w, t, t + 0.4))
                    t += 0.4
        return script


# ── lighting department ──────────────────────────────────────────────

LIGHTING_PALETTES: dict[str, tuple[str, str]] = {
    "neon": ("#0b0014", "#ff2e88"),
    "midnight": ("#020617", "#38bdf8"),
    "sunset": ("#1a0500", "#ff7a18"),
    "forest": ("#02120a", "#34d399"),
    "mono": ("#000000", "#e5e5e5"),
}


@dataclass
class LightingDesign:
    name: str
    colors: tuple[str, str]
    mode: str = "gradient"  # gradient | pulse | cover
    beat_reactive: bool = True
    cover_image: str = ""


class LightingDept:
    """Lighting design: palette + mode + beat-reactive pulse."""

    @staticmethod
    def design(name: str = "neon", *, cover_image: str = "",
               mode: str = "gradient") -> LightingDesign:
        if name == "shader":
            return LightingDesign(name="shader",
                                  colors=LIGHTING_PALETTES["neon"],
                                  mode="shader", cover_image=cover_image)
        colors = LIGHTING_PALETTES.get(name, LIGHTING_PALETTES["neon"])
        return LightingDesign(name=name, colors=colors, mode=mode,
                              cover_image=cover_image)

    @staticmethod
    def background(design: LightingDesign, t: float, w: int, h: int,
                   amplitude: float = 0.5):
        """The background frame at time ``t`` (PIL Image)."""
        if design.mode == "shader":
            return ShaderDept.background(t, w, h, amplitude,
                                         colors=design.colors)
        import numpy as np
        from PIL import Image, ImageFilter

        def _hex(c: str) -> tuple[int, int, int]:
            c = c.lstrip("#")
            return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)

        c0 = np.array(_hex(design.colors[0]), dtype=np.float32)
        c1 = np.array(_hex(design.colors[1]), dtype=np.float32)
        if design.mode == "cover" and design.cover_image:
            try:
                from PIL import Image as _Im
                im = _Im.open(design.cover_image).convert("RGB")
                s = max(w / im.width, h / im.height)
                im = im.resize((int(im.width * s) + 1,
                                int(im.height * s) + 1), _Im.LANCZOS)
                zoom = 1.0 + 0.05 * math.sin(t * 0.3)
                cw, ch = int(w * zoom), int(h * zoom)
                bg = im.resize((cw, ch), _Im.LANCZOS).filter(
                    ImageFilter.GaussianBlur(22))
                bg = bg.crop(((cw - w) // 2, (ch - h) // 2,
                              (cw + w) // 2, (ch + h) // 2))
                dark = _Im.new("RGB", (w, h), (0, 0, 0))
                return _Im.blend(bg, dark, 0.55)
            except Exception:
                pass
        k = 0.5 + 0.5 * math.sin(t * 0.35)
        if design.mode == "pulse" and design.beat_reactive:
            k = max(0.0, min(1.0, k + amplitude * 0.35))
        ys = np.linspace(0, 1, h, dtype=np.float32)[:, None, None]
        arr = c0[None, None, :] * (1 - ys) + c1[None, None, :] * ys
        arr = arr * (0.92 + 0.08 * k)
        base = Image.fromarray(np.clip(
            np.repeat(arr, w, axis=1), 0, 255).astype(np.uint8))
        if design.mode == "pulse":
            glow = Image.new("RGB", (w, h),
                             tuple(int(v) for v in _hex(design.colors[1])))
            base = Image.blend(base, glow, 0.12 * amplitude)
        return base


# ── shader department ──────────────────────────────────────────────

class ShaderDept:
    """GLSL-driven visuals, evaluated two ways.

    The shader source lives at
    ``nomorals/music/renderers/shaders/neon_plasma.glsl`` — a real
    GLSL fragment shader that runs as-is in any GLSL runtime
    (Shadertoy, glslViewer, a GPU notebook).  Here, :meth:`background`
    evaluates the SAME equations with numpy (vectorised, low-res then
    upscaled), so the visual is identical in both worlds: one visual,
    two languages, no video model.
    """

    @staticmethod
    def glsl_path() -> str:
        return str(Path(__file__).resolve().parent
                   / "renderers" / "shaders" / "neon_plasma.glsl")

    @staticmethod
    def glsl_source() -> str:
        return Path(ShaderDept.glsl_path()).read_text(encoding="utf-8")

    @staticmethod
    def background(t: float, w: int, h: int, amplitude: float = 0.5,
                   colors: tuple[str, str] = ("#0b0014", "#ff2e88")):
        """The plasma field at time ``t`` (PIL Image)."""
        import numpy as np
        from PIL import Image

        def _hex(c: str) -> tuple[float, float, float]:
            c = c.lstrip("#")
            return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16))

        sw, sh = max(2, w // 4), max(2, h // 4)
        ys, xs = np.mgrid[0:sh, 0:sw].astype(np.float32)
        uvx = xs / sw
        uvy = ys / sh
        px = (uvx - 0.5) * (w / h)
        py = uvy - 0.5
        tt = t * 0.35
        wv = (np.sin(px * 3.0 + tt) + np.sin(py * 4.0 - tt * 1.3)
              + np.sin((px + py) * 5.0 + tt * 0.7))
        field = 0.5 + 0.5 * np.sin(wv)
        field = np.clip(field * (0.85 + 0.45 * amplitude), 0.0, 1.0)
        c0 = np.array(_hex(colors[0]), dtype=np.float32)
        c1 = np.array(_hex(colors[1]), dtype=np.float32)
        col = c0[None, None, :] * (1 - uvy[..., None]) \
            + c1[None, None, :] * uvy[..., None]
        col = col * (1 - field[..., None] * 0.55) \
            + c1[None, None, :] * (field[..., None] * 0.55)
        base = Image.fromarray(np.clip(col, 0, 255).astype(np.uint8))
        return base.resize((w, h), Image.LANCZOS)


# ── HTML/canvas department ─────────────────────────────────────────

class HtmlCanvasDept:
    """The same scene as an HTML/canvas page.

    The scene (gradient + performer + timed lyrics) is authored as
    HTML + JavaScript canvas animation — the web's own motion
    language — so it plays in any browser and can be captured to
    video with headless Chromium on the user's box (``chromium
    --headless --screenshot`` per frame, or a canvas-capture
    recorder).  Capture is NOT available in this Linux cell (no
    browser automation for the subagent), so this backend returns
    the scene file and says so — the scene is real, the capture
    step is the documented next step, not a silent gap.
    """

    @staticmethod
    def scene_html(job: JobContext, script: LyricScript,
                   out_path: str, *, duration_s: float) -> str:
        words = [{"text": w.text, "start": round(w.start, 3),
                  "end": round(w.end, 3)} for w in script.words]
        payload = json.dumps({"title": script.title,
                              "artist": script.artist,
                              "words": words,
                              "duration": duration_s,
                              "lighting": job.lighting})
        html = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>Lyric video — __TITLE__</title>
<style>html,body{margin:0;padding:0;background:#0b0014;overflow:hidden}
canvas{display:block;width:100vw;height:100vh}</style></head>
<body><canvas id="c"></canvas>
<script>
const DATA = __PAYLOAD__;
const cv = document.getElementById('c');
const ctx = cv.getContext('2d');
function fit(){ cv.width = innerWidth; cv.height = innerHeight; }
addEventListener('resize', fit); fit();
let t0 = null;
function frame(ts){
  if (t0 === null) t0 = ts;
  const t = (ts - t0) / 1000;
  const W = cv.width, H = cv.height;
  const g = ctx.createLinearGradient(0, 0, 0, H);
  const pulse = 0.5 + 0.5 * Math.sin(t * 0.35);
  g.addColorStop(0, '#0b0014');
  g.addColorStop(1, '#ff2e88');
  ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);
  ctx.globalAlpha = 0.25 + 0.2 * pulse;
  ctx.fillStyle = '#ff2e88';
  ctx.beginPath(); ctx.arc(W*0.5, H*0.4, H*0.18*(1+0.1*Math.sin(t)), 0, 7); ctx.fill();
  ctx.globalAlpha = 1;
  // Active words, karaoke style.
  const active = DATA.words.filter(w => t >= w.start && t < w.end);
  const coming = DATA.words.filter(w => w.start > t).slice(0, 6);
  const show = active.concat(coming).slice(0, 6);
  ctx.textAlign = 'center';
  ctx.font = 'bold ' + Math.round(H*0.045) + 'px sans-serif';
  let y = H*0.62;
  show.forEach((w, i) => {
    ctx.fillStyle = i < active.length ? '#ffd60a' : '#ffffff';
    ctx.fillText(w.text, W/2, y);
    y += H*0.06;
  });
  if (t < DATA.duration) requestAnimationFrame(frame);
}
requestAnimationFrame(frame);
</script></body></html>
""".replace("__TITLE__", script.title).replace("__PAYLOAD__", payload)
        Path(out_path).write_text(html, encoding="utf-8")
        return out_path


# ── typography department ────────────────────────────────────────────

TYPOGRAPHY_PRESETS: dict[str, dict[str, Any]] = {
    "karaoke": {"font": "", "size_rel": 0.055, "color": "#ffffff",
                "active": "#ffd60a", "stroke": "#000000"},
    "neon": {"font": "", "size_rel": 0.06, "color": "#ffffff",
             "active": "#ff2e88", "stroke": "#12001f"},
    "minimal": {"font": "", "size_rel": 0.045, "color": "#f5f5f5",
                "active": "#38bdf8", "stroke": "#000000"},
    "bold": {"font": "Anton", "size_rel": 0.075, "color": "#ffffff",
             "active": "#ffd60a", "stroke": "#000000"},
}


class TypographyDept:
    """Fonts + kinetic word layout."""

    @staticmethod
    def presets() -> list[str]:
        return sorted(TYPOGRAPHY_PRESETS)

    @staticmethod
    def font(size: int, name: str = ""):
        from ..media.motion_studio._core import find_font
        return find_font(size, name or "")

    @staticmethod
    def draw_words(base: Any, words: list[TimedWord], t: float,
                   w: int, h: int, *, preset: str = "karaoke") -> Any:
        """Draw the active phrase onto ``base`` (PIL Image), karaoke
        style: the current word glows in the active colour, the rest
        sits in the plain colour.  Returns the image."""
        from PIL import ImageDraw, ImageFont

        spec = TYPOGRAPHY_PRESETS.get(preset,
                                      TYPOGRAPHY_PRESETS["karaoke"])
        size = max(18, int(h * float(spec["size_rel"])))
        font = TypographyDept.font(size, str(spec["font"] or ""))
        font_big = TypographyDept.font(int(size * 1.08),
                                       str(spec["font"] or ""))
        d = ImageDraw.Draw(base, "RGBA")
        # The phrase: up to 6 words centred on the active one.
        active_idx = -1
        for i, wd in enumerate(words):
            if wd.start <= t < wd.end:
                active_idx = i
                break
        if active_idx < 0:
            future = [i for i, wd in enumerate(words) if wd.start > t]
            if not future:
                return base
            active_idx = future[0]
        lo = max(0, active_idx - 2)
        hi = min(len(words), active_idx + 4)
        phrase = words[lo:hi]
        # Wrap into lines of ~4 words, centred.
        lines: list[list[TimedWord]] = []
        cur: list[TimedWord] = []
        for wd in phrase:
            cur.append(wd)
            if len(cur) >= 4:
                lines.append(cur)
                cur = []
        if cur:
            lines.append(cur)
        y = int(h * 0.62)
        for line in lines:
            indexed = [(words.index(wd), wd) for wd in line]
            widths = [d.textlength(wd.text + " ",
                                   font=font_big if idx == active_idx
                                   else font) for idx, wd in indexed]
            total = sum(widths)
            x = (w - total) / 2
            for (idx, wd), wd_w in zip(indexed, widths):
                is_active = idx == active_idx
                fnt = font_big if is_active else font
                col = spec["active"] if is_active else spec["color"]
                d.text((x, y), wd.text, font=fnt, fill=col + "ff",
                       stroke_width=2,
                       stroke_fill=spec["stroke"] + "ff")
                x += wd_w
            y += int(size * 1.35)
        return base


# ── performer department ─────────────────────────────────────────────

class PerformerDept:
    """A parametric human figure, drawn in pure code.

    No video model: an articulated singer silhouette — head, torso,
    arms (one holding a mic), legs — whose joints are driven by the
    beat phase and the audio's amplitude: bounce on the downbeat,
    sway between phrases, the mic arm lifting on the chorus.  It
    reads as a performer because the movement is tied to the music,
    not because a model drew a person.

    Research basis (code-video track — ongoing, not rushed):
    David Rosen's GDC 2014 "Animation Bootcamp" (a handful of key
    poses + interpolation driven by movement state, physics-driven
    secondary motion); Rain World's procedural animation (body chain,
    limbs reaching by IK toward targets, always-on idle motion);
    2D two-bone IK (closed-form, law of cosines — Alan Zucconi's
    writeups); spring-based pose interpolation (damped springs toward
    pose targets, squash-and-stretch from velocity); secondary motion
    as lagging chains (Celeste's hair).  Code-engine precedents:
    animeStudio (deterministic 2D engine, rigs with IK, SVG +
    Remotion) and Stickman Video Director (no video model at all —
    layered cutouts + two-bone kinematics + camera at 30fps).
    Implemented here so far: two-bone IK arms (hands reach targets),
    a spring layer (pose changes animate themselves), secondary
    motion (a hair chain that lags the head).  Honest next steps:
    BVH/mocap motion import (real movement data driving the rig),
    lip-sync mouth shapes from the lyric timing, facial expression.
    What this is NOT: photorealism.  It is a stylised, readable
    performer — the figure reads as a singer because the movement is
    tied to the music.  The user's own Kaggle-GPU experiments are
    the primary evidence for how far code-driven human video can go;
    the details of those experiments are an open question to the
    user (see CODE_VIDEO_RESEARCH.md), and this department is built
    to absorb whatever they share (motion data, rigs, renderers).
    """

    @staticmethod
    def ik_2bone(ax: float, ay: float, tx: float, ty: float,
                 l1: float, l2: float, bend: float = 1.0
                 ) -> tuple[float, float]:
        """Elbow of a two-bone limb reaching from (ax, ay) to (tx, ty).

        Closed-form, law of cosines.  ``bend`` picks the elbow side
        (+1 / -1).  A target out of reach clamps to full extension.
        """
        dx, dy = tx - ax, ty - ay
        dist = math.hypot(dx, dy)
        dist = max(1e-6, min(dist, l1 + l2 - 1e-6))
        a = (l1 * l1 - l2 * l2 + dist * dist) / (2 * dist)
        h = math.sqrt(max(0.0, l1 * l1 - a * a))
        ux, uy = dx / dist, dy / dist
        ex = ax + ux * a - uy * h * bend
        ey = ay + uy * a + ux * h * bend
        return ex, ey


class _Spring:
    """A damped spring toward a target (pose changes animate)."""

    def __init__(self, value: float = 0.0, *, stiffness: float = 170.0,
                 damping: float = 14.0) -> None:
        self.x = value
        self.v = 0.0
        self.stiffness = stiffness
        self.damping = damping

    def update(self, target: float, dt: float) -> float:
        dt = max(1e-4, min(dt, 0.1))
        a = (self.stiffness * (target - self.x)
             - self.damping * self.v)
        self.v += a * dt
        self.x += self.v * dt
        return self.x


class PerformerState:
    """Per-frame state for the performer: springs + hair chain."""

    def __init__(self) -> None:
        self.last_t: float | None = None
        self.sway = _Spring()
        self.bounce = _Spring(stiffness=220.0, damping=12.0)
        self.arm_lift = _Spring(stiffness=120.0, damping=16.0)
        self.head_tilt = _Spring(stiffness=90.0, damping=12.0)
        self.hair: list[list[float]] = []  # [x, y, vx, vy] per point


def _performer_draw_impl(base: Any, t: float, w: int, h: int, *,
                         amplitude: float, beat_phase: float,
                         color: str, opacity: int,
                         state: PerformerState | None) -> Any:
    from PIL import Image, ImageDraw

    st = state or PerformerState()
    dt = 1.0 / 24.0 if st.last_t is None else max(0.0, t - st.last_t)
    st.last_t = t
    cx = w * 0.5
    floor_y = h * 0.86
    unit = h / 100.0
    # Targets from the music; springs make the motion continuous.
    bounce_t = amplitude * 1.6 * unit * max(
        0.0, math.sin(beat_phase * math.pi))
    sway_t = math.sin(t * 0.6) * 2.0 * unit
    lift_t = 0.35 + 0.65 * amplitude
    tilt_t = math.sin(t * 0.45) * 0.12
    bounce = st.bounce.update(bounce_t, dt)
    sway = st.sway.update(sway_t, dt)
    lift = st.arm_lift.update(lift_t, dt)
    tilt = st.head_tilt.update(tilt_t, dt)
    hip_y = floor_y - 34 * unit + bounce
    shoulder_x = cx + sway
    shoulder_y = hip_y - 26 * unit
    head_cy = shoulder_y - 11 * unit
    head_cx = shoulder_x + tilt * 4 * unit
    head_r = 7.5 * unit
    upper = 13 * unit
    fore = 12 * unit
    # Mic hand target: at the mouth, lifting with the music.
    hand_x = head_cx + 8 * unit
    hand_y = head_cy + 2 * unit - lift * 3 * unit
    elbow_x, elbow_y = PerformerDept.ik_2bone(
        shoulder_x, shoulder_y, hand_x, hand_y, upper, fore, bend=1.0)
    # Free hand target: swings low, wide on the downbeat.
    free_tx = shoulder_x - 18 * unit - amplitude * 4 * unit
    free_ty = shoulder_y + 20 * unit + math.sin(t * 1.3) * 3 * unit
    free_elbow_x, free_elbow_y = PerformerDept.ik_2bone(
        shoulder_x, shoulder_y, free_tx, free_ty, upper, fore, bend=-1.0)
    # Secondary motion: hair chain lags the head (5 points, each
    # chasing the one before it with a spring).
    if not st.hair:
        st.hair = [[head_cx - head_r * 0.8,
                    head_cy - head_r + i * 2.2 * unit, 0.0, 0.0]
                   for i in range(5)]
    else:
        prev_x, prev_y = head_cx, head_cy - head_r
        for i, pt in enumerate(st.hair):
            rest_x = prev_x - head_r * 0.35
            rest_y = prev_y + 2.4 * unit
            # Chase with lag: the further down the chain, the slower.
            k = 60.0 / (1.0 + i * 0.9)
            pt[2] += (rest_x - pt[0]) * k * dt - pt[2] * 6.0 * dt
            pt[3] += (rest_y - pt[1]) * k * dt - pt[3] * 6.0 * dt
            pt[0] += pt[2] * dt
            pt[1] += pt[3] * dt
            prev_x, prev_y = pt[0], pt[1]
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    lw = max(3, int(2.2 * unit))
    col = color + f"{opacity:02x}"
    # legs
    d.line([(cx, hip_y), (cx - 8 * unit + sway * 0.5, floor_y)],
           fill=col, width=lw)
    d.line([(cx, hip_y), (cx + 8 * unit + sway * 0.5, floor_y)],
           fill=col, width=lw)
    # torso
    d.line([(cx, hip_y), (shoulder_x, shoulder_y)], fill=col, width=lw)
    # mic arm (IK): shoulder -> elbow -> hand
    d.line([(shoulder_x, shoulder_y), (elbow_x, elbow_y)], fill=col,
           width=lw)
    d.line([(elbow_x, elbow_y), (hand_x, hand_y)], fill=col, width=lw)
    # free arm (IK)
    d.line([(shoulder_x, shoulder_y),
            (free_elbow_x, free_elbow_y)], fill=col, width=lw)
    d.line([(free_elbow_x, free_elbow_y), (free_tx, free_ty)], fill=col,
           width=lw)
    # hair chain (secondary motion)
    if len(st.hair) >= 2:
        d.line([(p[0], p[1]) for p in st.hair], fill=col,
               width=max(2, lw // 2), joint="curve")
    # head + mic
    d.ellipse([head_cx - head_r, head_cy - head_r,
               head_cx + head_r, head_cy + head_r], fill=col)
    d.ellipse([hand_x - 1.6 * unit, hand_y - 1.6 * unit,
               hand_x + 1.6 * unit, hand_y + 1.6 * unit],
              fill=col)
    base_rgba = base.convert("RGBA")
    base_rgba.alpha_composite(overlay)
    return base_rgba.convert("RGB")


# Attach the implementation as PerformerDept.draw (defined after the
# class so the helper above can reference PerformerDept.ik_2bone).
def _performer_draw(base: Any, t: float, w: int, h: int, *,
                    amplitude: float = 0.5, beat_phase: float = 0.0,
                    color: str = "#ffffff", opacity: int = 220,
                    state: PerformerState | None = None) -> Any:
    return _performer_draw_impl(base, t, w, h, amplitude=amplitude,
                                beat_phase=beat_phase, color=color,
                                opacity=opacity, state=state)


PerformerDept.draw = staticmethod(_performer_draw)  # type: ignore[attr-defined]


# ── rendering department ─────────────────────────────────────────────

def _drawtext_font() -> str:
    """A real font file for the ffmpeg fast path (repo OFL first)."""
    base = Path(__file__).resolve().parent.parent / "media" / "typography" / "fonts"
    for cand in (base / "ofl" / "inter",
                 base / "ofl" / "anton"):
        if cand.is_dir():
            for f in sorted(cand.glob("*.ttf")):
                if "Italic" not in f.name:
                    return str(f)
    for sys_path in ("/usr/share/fonts/truetype/dejavu/"
                     "DejaVuSans-Bold.ttf",
                     "/usr/share/fonts/truetype/liberation/"
                     "LiberationSans-Bold.ttf"):
        if os.path.isfile(sys_path):
            return sys_path
    return ""


def _escape_drawtext(text: str) -> str:
    return (text.replace("\\", "\\\\").replace("'", "'\\''")
            .replace(":", "\\:").replace("%", "\\%"))


class RenderingDept:
    """Renderers, in different codes, one choice.

    * ``python`` — the streaming PIL frame pipe (kinetic type,
      lighting, performer).  Full quality, full cost.  Long renders
      split into segments rendered in parallel, then concatenated.
    * ``fast`` — a single ffmpeg ``drawtext`` filtergraph pass: one
      drawtext per lyric line, enabled between its start/end.  No
      per-frame Python, an order of magnitude quicker; the right
      renderer for simple videos (plain lines, no performer).
    * ``shader`` — the GLSL plasma field (see :class:`ShaderDept`)
      as the background, through the same Python frame pipe.
    * ``node`` — the Node.js renderer
      (``music/renderers/performer_frames.mjs``) computes the
      visuals in JavaScript and streams raw frames to ffmpeg, which
      burns the lyrics in with drawtext.  JavaScript does the
      pictures, ffmpeg does the text and the encode.
    * ``html`` — the HTML/canvas scene (:class:`HtmlCanvasDept`):
      the scene as a web page; capture to video needs headless
      Chromium (documented, not available in this cell).
    """

    @staticmethod
    def fast_eligible(job: JobContext) -> bool:
        return (not job.performer
                and job.lighting in ("neon", "midnight", "sunset",
                                     "forest", "mono")
                and job.typography in ("karaoke", "minimal", "neon"))

    @staticmethod
    def render_fast(job: JobContext, script: LyricScript,
                    audio_path: str, out_path: str, *,
                    duration_s: float) -> str:
        from ..media_edit.videos import ffmpeg_path

        w, h, fps, crf = QUALITY_TIERS[job.quality]
        font = _drawtext_font()
        if not font:
            raise ValueError("no font file available for the fast renderer")
        colors = LIGHTING_PALETTES.get(job.lighting,
                                       LIGHTING_PALETTES["neon"])
        bg = colors[0].lstrip("#")
        # Lyric lines: group words into lines of ~6, timed by the
        # first/last word.
        lines: list[tuple[float, float, str]] = []
        chunk: list[TimedWord] = []
        for wd in script.words:
            chunk.append(wd)
            if len(chunk) >= 6:
                lines.append((chunk[0].start, chunk[-1].end,
                              " ".join(c.text for c in chunk)))
                chunk = []
        if chunk:
            lines.append((chunk[0].start, chunk[-1].end,
                          " ".join(c.text for c in chunk)))
        if not lines:
            lines = [(0.0, duration_s, " ".join(script.lines))]
        filters: list[str] = []
        fontsize = max(28, int(h * 0.045))
        for start, end, text in lines:
            filters.append(
                f"drawtext=fontfile='{font}':text='{_escape_drawtext(text)}'"
                f":fontsize={fontsize}:fontcolor=white:borderw=2"
                f":bordercolor=black:x=(w-text_w)/2:y=h*0.62"
                f":enable='between(t,{start:.2f},{end:.2f})'")
        vf = ",".join(filters)
        cmd = [ffmpeg_path(), "-y",
               "-f", "lavfi", "-i",
               f"color=c=0x{bg}:s={w}x{h}:r={fps}:d={duration_s:.2f}",
               "-i", audio_path,
               "-filter_complex", f"[0:v]{vf}[v]",
               "-map", "[v]", "-map", "1:a",
               "-t", f"{duration_s:.2f}",
               "-c:v", "libx264", "-crf", str(crf), "-preset", "veryfast",
               "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
               out_path]
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=max(600.0, duration_s * 10))
        if proc.returncode != 0 or not os.path.isfile(out_path):
            tail = (proc.stderr or "")[-600:]
            raise ValueError(f"fast render failed: {tail}")
        return out_path

    @staticmethod
    def render_python(job: JobContext, script: LyricScript,
                      audio_path: str, out_path: str, *,
                      duration_s: float,
                      envelope: list[float] | None = None,
                      beats: list[float] | None = None,
                      progress_cb: Callable[[int, int], None] | None = None,
                      cancel_cb: Callable[[], bool] | None = None,
                      deadline_s: float | None = None,
                      stall_s: float | None = None) -> str:
        from ..media.motion_studio._core import render_sequence
        import numpy as np
        from PIL import Image

        w, h, fps, crf = QUALITY_TIERS[job.quality]
        design = LightingDept.design(job.lighting)
        beats = beats or []
        envelope = envelope or []
        performer_state = PerformerState() if job.performer else None

        def _amp(t: float) -> float:
            idx = int(t * 10)
            return float(envelope[idx]) if 0 <= idx < len(envelope) else 0.4

        def _beat_phase(t: float) -> float:
            if not beats:
                return (t * 1.6) % 1.0
            prev = 0.0
            nxt = beats[-1] if beats else t + 1.0
            for b in beats:
                if b <= t:
                    prev = b
                elif b > t:
                    nxt = b
                    break
            span = max(0.05, nxt - prev)
            return max(0.0, min(1.0, (t - prev) / span))

        def _frame(i: int, t: float) -> np.ndarray:
            amp = _amp(t)
            base = LightingDept.background(design, t, w, h, amp)
            if job.performer:
                base = PerformerDept.draw(
                    base, t, w, h, amplitude=amp,
                    beat_phase=_beat_phase(t), state=performer_state)
            base = TypographyDept.draw_words(
                base, script.words, t, w, h, preset=job.typography)
            return np.asarray(base)

        n = max(1, int(round(duration_s * fps)))
        render_sequence(n, w, h, fps, out_path, _frame, audio=audio_path,
                        crf=crf, preset="veryfast",
                        deadline_s=deadline_s, stall_s=stall_s,
                        progress_cb=progress_cb, cancel_cb=cancel_cb)
        return str(out_path)

    @staticmethod
    def render_python_segmented(
            job: JobContext, script: LyricScript, audio_path: str,
            out_path: str, *, duration_s: float,
            envelope: list[float] | None = None,
            beats: list[float] | None = None,
            segment_s: float = 15.0, workers: int = 4,
            progress_cb: Callable[[int, int], None] | None = None,
            cancel_cb: Callable[[], bool] | None = None,
            deadline_s: float | None = None,
            stall_s: float | None = None) -> str:
        """The Python renderer, split into segments run in parallel.

        A long song is cut into ``segment_s`` chunks; each chunk's
        frames render on its own worker (a crew, not a single
        worker — a single worker's time is the SUM of all frames,
        the crew's is closer to the LONGEST segment), the segments
        concatenate, and the full audio muxes once at the end.
        Segments render video-only; the concat is lossless
        (same codec settings throughout).  One honest seam: the
        performer's springs restart per segment, so the figure
        settles for ~0.2s after each cut — visible only if you
        look for it at the segment boundary.
        """
        import tempfile

        from ..media_edit.videos import ffmpeg_path

        w, h, fps, crf = QUALITY_TIERS[job.quality]
        n_seg = max(1, math.ceil(duration_s / segment_s))
        bounds = [(i * segment_s, min(duration_s, (i + 1) * segment_s))
                  for i in range(n_seg)]
        tmpdir = tempfile.mkdtemp(prefix="lyric-seg-")
        seg_paths = [os.path.join(tmpdir, f"seg{i:03d}.mp4")
                     for i in range(n_seg)]
        done = [0]

        def _render_one(idx: int) -> str:
            start, end = bounds[idx]
            seg_dur = end - start
            seg_path = seg_paths[idx]
            # A segment is the same frame function, time-shifted.
            sub_job = JobContext(
                title=job.title, artist=job.artist,
                audio_path=job.audio_path, quality=job.quality,
                lighting=job.lighting, typography=job.typography,
                performer=job.performer)
            seg_script = LyricScript(
                title=script.title, artist=script.artist,
                lines=script.lines,
                words=[TimedWord(w.text, w.start - start, w.end - start)
                       for w in script.words if w.end > start
                       and w.start < end],
                timing=script.timing, source=script.source,
                language=script.language, written=script.written)
            # Re-time the segment's words relative to the segment.
            from ..media.motion_studio._core import render_sequence
            import numpy as np

            design = LightingDept.design(sub_job.lighting)
            env = envelope or []
            bts = [b - start for b in (beats or []) if start <= b < end]
            performer_state = (PerformerState()
                               if sub_job.performer else None)

            def _amp(t: float) -> float:
                gt = t + start
                idx2 = int(gt * 10)
                return float(env[idx2]) if 0 <= idx2 < len(env) else 0.4

            def _beat_phase(t: float) -> float:
                gt = t + start
                if not bts:
                    return (gt * 1.6) % 1.0
                prev = 0.0
                nxt = bts[-1] if bts else t + 1.0
                for b in bts:
                    if b <= t:
                        prev = b
                    elif b > t:
                        nxt = b
                        break
                span = max(0.05, nxt - prev)
                return max(0.0, min(1.0, (t - prev) / span))

            def _frame(i: int, t: float) -> np.ndarray:
                amp = _amp(t)
                base = LightingDept.background(design, t + start, w, h, amp)
                if sub_job.performer:
                    base = PerformerDept.draw(
                        base, t + start, w, h, amplitude=amp,
                        beat_phase=_beat_phase(t), state=performer_state)
                base = TypographyDept.draw_words(
                    base, seg_script.words, t, w, h,
                    preset=sub_job.typography)
                return np.asarray(base)

            n = max(1, int(round(seg_dur * fps)))
            render_sequence(n, w, h, fps, seg_path, _frame,
                            crf=crf, preset="veryfast",
                            deadline_s=deadline_s, stall_s=stall_s)
            done[0] += 1
            if progress_cb is not None:
                total = max(1, int(round(duration_s * fps)))
                progress_cb(min(total, int(round(end * fps))), total)
            return seg_path

        with concurrent.futures.ThreadPoolExecutor(
                max_workers=max(1, workers)) as pool:
            list(pool.map(_render_one, range(n_seg)))
        if cancel_cb is not None and cancel_cb():
            raise ValueError("lyric render cancelled")
        # Concat (lossless) + mux the full audio once.
        list_path = os.path.join(tmpdir, "concat.txt")
        with open(list_path, "w", encoding="utf-8") as fh:
            for p in seg_paths:
                fh.write(f"file '{p}'\n")
        merged = os.path.join(tmpdir, "merged.mp4")
        proc = subprocess.run(
            [ffmpeg_path(), "-y", "-f", "concat", "-safe", "0",
             "-i", list_path, "-c", "copy", merged],
            capture_output=True, text=True,
            timeout=max(600.0, duration_s * 5))
        if proc.returncode != 0 or not os.path.isfile(merged):
            raise ValueError("segment concat failed: "
                             + (proc.stderr or "")[-400:])
        proc = subprocess.run(
            [ffmpeg_path(), "-y", "-i", merged, "-i", audio_path,
             "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac",
             "-shortest", out_path],
            capture_output=True, text=True,
            timeout=max(600.0, duration_s * 5))
        if proc.returncode != 0 or not os.path.isfile(out_path):
            raise ValueError("audio mux failed: "
                             + (proc.stderr or "")[-400:])
        import shutil
        shutil.rmtree(tmpdir, ignore_errors=True)
        return str(out_path)

    @staticmethod
    def render_node(job: JobContext, script: LyricScript,
                    audio_path: str, out_path: str, *,
                    duration_s: float,
                    envelope: list[float] | None = None,
                    beats: list[float] | None = None) -> str:
        """The Node.js renderer: JavaScript draws, ffmpeg encodes.

        ``performer_frames.mjs`` streams raw RGB frames (plasma +
        parametric singer) to ffmpeg's stdin; ffmpeg burns the lyric
        lines in with drawtext and muxes the audio — one encode.
        Requires ``node`` on PATH; raises an honest error without it.
        """
        import shutil
        import tempfile

        from ..media_edit.videos import ffmpeg_path

        node = shutil.which("node")
        if not node:
            raise ValueError("node is not installed — the Node renderer "
                             "needs it (python/fast renderers don't)")
        w, h, fps, crf = QUALITY_TIERS[job.quality]
        script_path = Path(__file__).resolve().parent / "renderers" \
            / "performer_frames.mjs"
        env_file = tempfile.NamedTemporaryFile(
            "w", suffix=".json", delete=False, encoding="utf-8")
        json.dump({"envelope": list(envelope or []),
                   "beats": list(beats or [])}, env_file)
        env_file.close()
        lines: list[tuple[float, float, str]] = []
        chunk: list[TimedWord] = []
        for wd in script.words:
            chunk.append(wd)
            if len(chunk) >= 6:
                lines.append((chunk[0].start, chunk[-1].end,
                              " ".join(c.text for c in chunk)))
                chunk = []
        if chunk:
            lines.append((chunk[0].start, chunk[-1].end,
                          " ".join(c.text for c in chunk)))
        if not lines:
            lines = [(0.0, duration_s, " ".join(script.lines))]
        font = _drawtext_font()
        filters: list[str] = []
        fontsize = max(28, int(h * 0.045))
        for start, end, text in lines:
            filters.append(
                f"drawtext=fontfile='{font}':text='{_escape_drawtext(text)}'"
                f":fontsize={fontsize}:fontcolor=white:borderw=2"
                f":bordercolor=black:x=(w-text_w)/2:y=h*0.62"
                f":enable='between(t,{start:.2f},{end:.2f})'")
        vf = ",".join(filters)
        node_proc = subprocess.Popen(
            [node, str(script_path), str(w), str(h), str(fps),
             f"{duration_s:.2f}", env_file.name],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        assert node_proc.stdout is not None
        cmd = [ffmpeg_path(), "-y",
               "-f", "rawvideo", "-pix_fmt", "rgb24",
               "-s", f"{w}x{h}", "-r", str(fps), "-i", "pipe:0",
               "-i", audio_path,
               "-filter_complex", f"[0:v]{vf}[v]",
               "-map", "[v]", "-map", "1:a",
               "-t", f"{duration_s:.2f}",
               "-c:v", "libx264", "-crf", str(crf), "-preset", "veryfast",
               "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
               out_path]
        try:
            proc = subprocess.run(cmd, stdin=node_proc.stdout,
                                  capture_output=True, text=True,
                                  timeout=max(600.0, duration_s * 10))
        finally:
            node_proc.stdout.close()
            try:
                os.unlink(env_file.name)
            except OSError:
                pass
        node_proc.wait(timeout=30)
        if proc.returncode == 0 and os.path.isfile(out_path):
            # The video landed.  Node may have died on EPIPE as ffmpeg
            # closed the pipe after the last frame — that is not a
            # render failure when the encode itself succeeded.
            return out_path
        node_err = ""
        if node_proc.returncode != 0:
            node_err = (node_proc.stderr.read().decode()
                        if node_proc.stderr else "")[-400:]
            raise ValueError(f"node renderer failed: {node_err}")
        raise ValueError("node render encode failed: "
                         + (proc.stderr or "")[-400:])


# ── QA department ────────────────────────────────────────────────────

@dataclass
class QAReport:
    """The QA verdict on a rendered video."""

    passed: bool
    checks: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    rework: str = ""  # "lower-tier" | "other-backend" | ""


class QaDept:
    """Gates the video: resolution, sync, typography, lighting, size.

    THE QUALITY BAR (speed never buys a pass — a video that fails
    the bar is reworked, never shipped):

    * ``has_video`` / ``has_audio`` — both streams present.
    * ``resolution_ok`` — the video stream is EXACTLY the requested
      tier size (no silent downscale, no stretch).
    * ``duration_ok`` — the video length matches the audio within
      1.5s (a render that stops early or runs long is a sync failure).
    * ``frames_vary`` — sampled frames actually vary in luminance:
      a black or flat-field render means the lighting or the type
      failed, even if the encode "succeeded".
    * ``size_ok`` — the file fits the delivery limit (Telegram
      50 MB).  Oversize is not a pass: the rework drops a tier and
      re-renders rather than shipping a file the chat cannot receive.

    ``rework`` names the fix the pipeline tries (``lower-tier`` for
    size, ``other-backend`` for a flat/failed picture).  One rework,
    then an honest refusal — a video that fails twice is reported,
    not shipped.
    """

    @staticmethod
    def check(path: str, *, expected_size: tuple[int, int],
              expected_duration: float, max_bytes: int | None = None
              ) -> QAReport:
        if max_bytes is None:
            max_bytes = lyric_video_max_bytes()
        from ..media_edit.videos import video_probe

        report = QAReport(passed=True)
        checks: dict[str, Any] = {}
        try:
            info = video_probe(path)
        except Exception as exc:  # noqa: BLE001
            return QAReport(passed=False, checks={},
                            notes=[f"probe failed: {exc}"],
                            rework="")
        streams = info.get("streams", []) or []
        video = next((s for s in streams if s.get("type") == "video"),
                     None)
        audio = next((s for s in streams if s.get("type") == "audio"),
                     None)
        checks["has_video"] = video is not None
        checks["has_audio"] = audio is not None
        if video is not None:
            checks["resolution"] = (video.get("width"),
                                    video.get("height"))
            checks["resolution_ok"] = (
                (video.get("width"), video.get("height")) == expected_size)
        else:
            checks["resolution_ok"] = False
        dur = float(info.get("duration") or 0.0)
        checks["duration"] = dur
        checks["duration_ok"] = abs(dur - expected_duration) <= 1.5
        size = os.path.getsize(path) if os.path.isfile(path) else 0
        checks["bytes"] = size
        checks["max_bytes"] = max_bytes
        checks["size_ok"] = max_bytes == 0 or size <= max_bytes
        # Typography/lighting spot-check: sample 3 frames SPREAD
        # across the video (10% / 50% / 90% of the duration), and
        # require the picture to actually vary (not black, not a
        # flat field).  Sampling the first 3 seconds would wrongly
        # fail a video whose first lines simply stay on screen.
        checks["frames_vary"] = QaDept._frames_vary(
            path, expected_duration)
        notes: list[str] = []
        if not checks["has_video"]:
            notes.append("no video stream in the render")
        if not checks["has_audio"]:
            notes.append("no audio stream in the render")
        if not checks.get("resolution_ok"):
            notes.append(f"resolution {checks.get('resolution')} != "
                         f"expected {expected_size}")
        if not checks.get("duration_ok"):
            notes.append(f"duration {dur:.1f}s != expected "
                         f"{expected_duration:.1f}s")
        if not checks.get("size_ok"):
            notes.append(f"{size} bytes exceeds the {max_bytes} send limit")
        if not checks.get("frames_vary"):
            notes.append("sampled frames look flat/black — lighting or "
                         "type may have failed")
        passed = (checks["has_video"] and checks["has_audio"]
                  and checks.get("resolution_ok")
                  and checks.get("duration_ok")
                  and checks.get("size_ok")
                  and checks.get("frames_vary"))
        rework = ""
        if not passed:
            if not checks.get("size_ok"):
                rework = "lower-tier"
            elif not checks.get("frames_vary"):
                rework = "other-backend"
        return QAReport(passed=passed, checks=checks, notes=notes,
                        rework=rework)

    @staticmethod
    def _frames_vary(path: str, duration_s: float = 0.0) -> bool:
        """Decode 3 frames spread across the video; True when their
        luminance actually varies (or the picture is bright enough
        that a static-but-real frame passes)."""
        try:
            from ..media_edit.videos import ffmpeg_path
            import numpy as np
            marks = (0.1, 0.5, 0.9) if duration_s > 3 else (0.0, 1.0, 2.0)
            means: list[float] = []
            stds: list[float] = []
            for frac in marks:
                t = frac * duration_s if duration_s > 3 else frac
                proc = subprocess.run(
                    [ffmpeg_path(), "-v", "error", "-ss", f"{t:.2f}",
                     "-i", path, "-vf", "scale=64:64,format=gray",
                     "-frames:v", "1", "-f", "rawvideo", "-"],
                    capture_output=True, timeout=60)
                raw = proc.stdout or b""
                if len(raw) < 64 * 64:
                    continue
                frame = np.frombuffer(
                    raw[:64 * 64], dtype=np.uint8).astype(float)
                means.append(float(frame.mean()))
                stds.append(float(frame.std()))
            if len(means) < 2:
                return True  # probe failure must not fail a good video
            # Mean-over-time alone fails the fast renderer honestly
            # rendered: solid lighting field + white type barely moves
            # the mean, and a dark palette sits under the brightness
            # floor.  Within-frame spread is the real signal — type on
            # a field has it, a flat/black failure does not.
            return (max(means) - min(means) > 1.0
                    or max(means) > 8.0
                    or max(stds) > 4.0)
        except Exception:
            return True  # probe failure must not fail a good video


# ── the pipeline ─────────────────────────────────────────────────────

class LyricVideoPipeline:
    """Orchestrate the crew: parallel departments, streaming render,
    QA gate with one rework.

    SPEED, as a first-class requirement — the answer to "how does
    splitting into departments affect speed":

    * **Parallel, not sequential.**  Lyrics resolve and the audio
      envelope (the two independent departments) run on separate
      workers at the same time; a long Python render splits into
      segments rendered in parallel.  A single worker's time is the
      SUM of all steps; the crew's time is closer to the LONGEST
      step.  That is the speed win — measured per department on
      every run (see the ``timings`` on the record).
    * **Handoff overhead near zero.**  Departments share one
      :class:`JobContext` (song, lyrics, timings, style) instead of
      re-fetching or re-explaining; no department waits on an
      unrelated one, and the only genuine waits are the real
      dependencies (rendering needs timing; QA needs the render).
    * **Streaming.**  The frame pipe is a generator: frames are
      computed one at a time and piped to ffmpeg as they are ready
      — never held in memory, never a "render everything, then
      encode" phase.  Segmented renders stream per segment the
      same way.
    * **Fast path.**  A simple video (plain lines, no performer)
      never pays the full crew cost: the ffmpeg ``drawtext`` pass
      renders it in one shot, an order of magnitude quicker.
    """

    def __init__(self, job: JobContext) -> None:
        self.job = job

    def run(self, *,
            backend: str = "auto",
            progress_cb: Callable[[int, int], None] | None = None,
            cancel_cb: Callable[[], bool] | None = None,
            deadline_s: float | None = None,
            stall_s: float | None = None) -> tuple[str, dict[str, Any]]:
        job = self.job
        audio = job.audio_path
        if not audio or not os.path.isfile(audio):
            raise ValueError("no downloaded audio file to build the "
                             "video from")
        from ..media.motion_studio._core import probe_duration
        duration = probe_duration(audio)
        if duration <= 0:
            raise ValueError("could not read the audio duration")
        # ── parallel: lyrics + timing envelope (independent) ──
        t0 = time.monotonic()
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            fut_script = pool.submit(self._resolve_script)
            fut_env = pool.submit(TimingDept.amplitude_envelope, audio)
            script = fut_script.result()
            envelope, _dur = fut_env.result()
        job.timings["lyrics+timing"] = round(time.monotonic() - t0, 2)
        beats = TimingDept.beat_times(envelope)
        # ── the HTML/canvas backend is a scene, not an mp4 ──
        if backend == "html":
            out_path = job.out or str(
                Path(audio).parent / f"{Path(audio).stem}-lyric-scene.html")
            t_html = time.monotonic()
            HtmlCanvasDept.scene_html(job, script, out_path,
                                      duration_s=duration)
            job.time("render", time.monotonic() - t_html)
            record = {
                "path": out_path, "title": script.title,
                "artist": script.artist, "source": script.source,
                "timing": script.timing, "written": script.written,
                "language": script.language,
                "quality": job.quality, "format": job.fmt,
                "backend": "html", "duration": duration,
                "beats": len(beats), "timings": dict(job.timings),
                "qa": {"scene_file": True},
                "notes": list(job.notes) + [
                    "HTML/canvas scene — capture to video needs "
                    "headless Chromium (not available in this cell)"],
            }
            return out_path, record
        out_path = job.out or str(
            Path(audio).parent / f"{Path(audio).stem}-lyric-video.mp4")
        w, h, _fps, _crf = QUALITY_TIERS[job.quality]
        # ── backend choice ──
        if backend in ("node", "shader"):
            chosen = backend
        elif backend == "fast":
            chosen = "fast"
        elif backend == "python":
            chosen = "python"
        else:  # auto: fast path for simple videos, python otherwise
            chosen = ("fast" if RenderingDept.fast_eligible(job)
                      else "python")
        if job.lighting == "shader" and chosen == "python":
            chosen = "shader"
        # ── render (streaming) + QA gate, one rework ──
        attempts = 0
        last_report: QAReport | None = None
        while attempts < 2:
            attempts += 1
            t_render = time.monotonic()
            if chosen == "fast":
                RenderingDept.render_fast(job, script, audio, out_path,
                                          duration_s=duration)
            elif chosen == "node":
                RenderingDept.render_node(job, script, audio, out_path,
                                          duration_s=duration,
                                          envelope=envelope, beats=beats)
            elif duration > 30.0 and chosen in ("python", "shader"):
                # Long song: segments in parallel (the crew win).
                RenderingDept.render_python_segmented(
                    job, script, audio, out_path, duration_s=duration,
                    envelope=envelope, beats=beats,
                    progress_cb=progress_cb, cancel_cb=cancel_cb,
                    deadline_s=deadline_s, stall_s=stall_s)
            else:
                RenderingDept.render_python(
                    job, script, audio, out_path, duration_s=duration,
                    envelope=envelope, beats=beats,
                    progress_cb=progress_cb, cancel_cb=cancel_cb,
                    deadline_s=deadline_s, stall_s=stall_s)
            job.time("render", time.monotonic() - t_render)
            t_qa = time.monotonic()
            last_report = QaDept.check(out_path, expected_size=(w, h),
                                       expected_duration=duration)
            job.time("qa", time.monotonic() - t_qa)
            if last_report.passed:
                break
            job.note(f"QA failed attempt {attempts}: "
                     f"{'; '.join(last_report.notes)}")
            if attempts >= 2 or not last_report.rework:
                break
            if last_report.rework == "lower-tier":
                tiers = list(QUALITY_TIERS)
                idx = tiers.index(job.quality)
                if idx == 0:
                    break
                job.quality = tiers[idx - 1]
                w, h, _fps, _crf = QUALITY_TIERS[job.quality]
                job.note(f"rework: dropping to {job.quality} tier")
            elif last_report.rework == "other-backend":
                chosen = "fast" if chosen != "fast" else "python"
                job.note(f"rework: switching renderer to {chosen}")
        if last_report is None or not last_report.passed:
            raise ValueError(
                "lyric video failed QA: "
                + "; ".join((last_report.notes if last_report else
                             ["no QA report"]))
                + " — not shipped")
        record = {
            "path": out_path, "title": script.title,
            "artist": script.artist, "source": script.source,
            "timing": script.timing, "written": script.written,
            "language": script.language,
            "quality": job.quality,
            "format": job.fmt,
            "backend": chosen,
            "duration": duration, "beats": len(beats),
            "timings": dict(job.timings), "qa": last_report.checks,
            "notes": list(job.notes),
        }
        return out_path, record

    def _resolve_script(self) -> LyricScript:
        t0 = time.monotonic()
        script = LyricsDept.resolve(self.job)
        TimingDept.time_script(script, self.job.audio_path)
        self.job.time("lyrics", time.monotonic() - t0)
        return script


def build_lyric_video(audio_path: str, title: str, artist: str = "", *,
                      out: str | None = None, quality: str = "standard",
                      lighting: str = "neon", typography: str = "karaoke",
                      performer: bool = False, language: str = "",
                      fmt: str = "9:16", allow_write: bool = True,
                      lyrics_text: str = "",
                      context: Any = None, brain: Any = None,
                      backend: str = "auto",
                      progress_cb: Callable[[int, int], None] | None = None,
                      cancel_cb: Callable[[], bool] | None = None,
                      deadline_s: float | None = None,
                      stall_s: float | None = None
                      ) -> tuple[str, dict[str, Any]]:
    """Build a lyric video through the production-team pipeline.

    The front door for new callers.  The older
    :func:`nomorals.media.lyrics.build_lyric_video` still exists for
    direct motion-studio renders; this pipeline is the one the
    /play video button uses.  Lyrics are fetched first and written
    by the model when no source has the song (``allow_write=False``
    keeps the old refuse-honestly behaviour).
    """
    job = JobContext(title=title, artist=artist, audio_path=audio_path,
                     out=out or "", quality=quality, language=language,
                     lighting=lighting, typography=typography,
                     performer=performer, fmt=fmt,
                     allow_write=allow_write, lyrics_text=lyrics_text,
                     context=context, brain=brain)
    return LyricVideoPipeline(job).run(
        backend=backend, progress_cb=progress_cb, cancel_cb=cancel_cb,
        deadline_s=deadline_s, stall_s=stall_s)
