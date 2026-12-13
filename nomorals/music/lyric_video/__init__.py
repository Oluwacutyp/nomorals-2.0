"""Lyric video — the production-team pipeline.

Not a single worker: a crew of departments, each a real specialist
that stands on its own, orchestrated into one pipeline with a shared
job context.  Each department lives in its own module in this
package, importable and usable alone, with its own tests — the
pipeline in :mod:`nomorals.music.lyric_video.pipeline` only
orchestrates them.

Departments
-----------
* :mod:`nomorals.music.lyric_video.lyrics` — the lyrics (fetched
  first, written when no source has the song — see
  :mod:`nomorals.music.lyrics_write`).
* :mod:`nomorals.music.lyric_video.timing` — sync: synced LRC
  words, estimated timings, or beat-snapped timings from the
  audio's own energy.
* :mod:`nomorals.music.lyric_video.lighting` — lighting design:
  palettes, gradients, beat-reactive pulse, cover-art glow.
* :mod:`nomorals.music.lyric_video.shader` — the GLSL plasma
  field, evaluated as real GLSL and with numpy.
* :mod:`nomorals.music.lyric_video.html_canvas` — the same scene
  as an HTML/canvas page.
* :mod:`nomorals.music.lyric_video.typography` — the type: fonts
  from the house library, kinetic word highlighting, layouts.
* :mod:`nomorals.music.lyric_video.performer` — a parametric human
  figure, drawn in pure code (no video models): an articulated
  singer silhouette whose movement is driven by the beat and the
  audio's amplitude — the push beyond flat 2D toward human-like
  video made from code.
* :mod:`nomorals.music.lyric_video.rendering` — the renderers, in
  different codes: the Python/PIL streaming frame pipe (full
  kinetic type + lighting + performer), the fast path — a single
  ffmpeg ``drawtext`` filtergraph pass for simple videos, no
  per-frame Python at all — the Node.js renderer, HyperFrames
  (HTML compositions rendered by headless Chromium), and Remotion
  (React compositions rendered by headless Chromium).
* :mod:`nomorals.music.lyric_video.quality` — quality gates the
  video (resolution, sync, typography, lighting, size): a failed
  video is reworked, never shipped.
* :mod:`nomorals.music.lyric_video.config` — renderer choice
  (``NM_LYRIC_VIDEO_RENDERER``) and the rework limit
  (``NM_LYRIC_VIDEO_MAX_REWORK``, unlimited by default).
* :mod:`nomorals.music.lyric_video.benchmark` — the benchmark
  harness: same song, same settings, measured timings per
  renderer, QA verdicts from the same department.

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
  (``render_sequence`` frame pipe) + ffmpeg ``drawtext`` +
  ``nomorals/music/renderers/performer_frames.mjs`` (Node) +
  ``nomorals/music/renderers/hyperframes`` (HyperFrames) +
  ``nomorals/music/renderers/remotion`` (Remotion)
* QA ← :mod:`nomorals.media_edit.videos` (``video_probe``)
* delivery ← the chat gateway's ``send_file`` (called by the play
  path, not by this module — the pipeline only makes the video)
"""

from __future__ import annotations

from .common import (
    QUALITY_TIERS,
    TELEGRAM_MAX_BYTES,
    JobContext,
    LyricScript,
    TimedWord,
    lyric_video_max_bytes,
)
from .config import (
    RENDERERS,
    lyric_video_max_rework,
    resolve_renderer,
)
from .html_canvas import HtmlCanvasDept
from .lighting import LIGHTING_PALETTES, LightingDept, LightingDesign
from .lyrics import LyricsDept
from .performer import PerformerDept, PerformerState
from .pipeline import LyricVideoPipeline, build_lyric_video
from .quality import QaDept, QAReport
from .rendering import RenderingDept
from .shader import ShaderDept
from .timing import TimingDept
from .typography import TYPOGRAPHY_PRESETS, TypographyDept

__all__ = [
    "JobContext", "LyricScript", "TimedWord", "LyricsDept",
    "TimingDept", "LightingDept", "LightingDesign",
    "TypographyDept", "PerformerDept", "PerformerState",
    "ShaderDept", "HtmlCanvasDept",
    "RenderingDept",
    "QaDept", "QAReport", "LyricVideoPipeline", "QUALITY_TIERS",
    "LIGHTING_PALETTES", "TYPOGRAPHY_PRESETS",
    "TELEGRAM_MAX_BYTES", "lyric_video_max_bytes",
    "RENDERERS", "resolve_renderer", "lyric_video_max_rework",
    "build_lyric_video",
]
