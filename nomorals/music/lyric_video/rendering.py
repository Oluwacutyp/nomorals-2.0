"""Lyric video — the production-team pipeline.

Rendering department — the renderers, in different codes:
Python/PIL streaming pipe, fast ffmpeg drawtext, Node.js,
GLSL shader, HyperFrames, Remotion.
"""

from __future__ import annotations

import concurrent.futures
import json
import math
import os
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path

from .common import (
    QUALITY_TIERS,
    JobContext,
    LyricScript,
    TimedWord,
)
from .lighting import LIGHTING_PALETTES, LightingDept
from .performer import PerformerDept, PerformerState
from .typography import TypographyDept
from ...core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor


def _ffmpeg_thread_args(lanes: int = 1) -> list[str]:
    """Encoder thread budget (wave 70, shard5-chunk012 leaf).

    ffmpeg/x264 default to a thread per host core; under the suite
    campaign (3 lanes on a 1.5-CPU box) the fast/node lyric renders
    each claimed the whole host and the leaf timed out unnamed in
    ``test_lyric_video_fast_backend``'s QA rework.  Size to the
    usable-CPU budget (NM_CPU_BUDGET-aware via profile.cpu_count),
    split across parallel lanes when the caller runs several —
    same shape as videogen.comparison's QA budget (wave 69).
    Capability is identical; only sizing adapts.
    """
    try:
        from ...core.profile import cpu_count

        budget = cpu_count()
    except Exception as exc:  # sizing hint only, but never silent
        from ...core.failures import record_failure

        record_failure(
            "lyric_video.rendering._ffmpeg_thread_args:cpu_count", exc)
        budget = 2
    return ["-threads", str(max(1, budget // max(1, lanes)))]


def _drawtext_font() -> str:
    """A real font file for the ffmpeg fast path (repo OFL first)."""
    base = Path(__file__).resolve().parent.parent.parent / "media" / "typography" / "fonts"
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


def _wrap_text_lines(text: str, font_path: str, fontsize: int,
                     max_width: float) -> list[str]:
    """Wrap one lyric line to fit ``max_width`` pixels, measured
    with the same font drawtext will use.  Without this, any line
    wider than the frame starts off-screen and its first words are
    clipped (the fast and node renderers both drew 6-word lines
    this way; QA caught "Hello" never appearing on the draft
    render).  A single word wider than the frame is returned as-is
    — it cannot be wrapped, and QA will fail it honestly."""
    try:
        from PIL import ImageFont
        measure = ImageFont.truetype(font_path, fontsize).getlength
    except Exception:
        return [text]
    out: list[str] = []
    cur = ""
    for word in text.split():
        cand = f"{cur} {word}".strip()
        if measure(cand) <= max_width or not cur:
            cur = cand
        else:
            out.append(cur)
            cur = word
    if cur:
        out.append(cur)
    return out or [text]


def _drawtext_filters(lines: list[tuple[float, float, str]], font: str,
                      fontsize: int, width: int, height: int
                      ) -> list[str]:
    """One drawtext filter per visual line: each timed line is
    wrapped to 90% of the frame width, wrapped lines stack below
    the first and share the same time window."""
    filters: list[str] = []
    for start, end, text in lines:
        for li, visual in enumerate(
                _wrap_text_lines(text, font, fontsize, 0.90 * width)):
            y = f"h*0.62+{li * int(fontsize * 1.35)}" \
                if li else "h*0.62"
            filters.append(
                f"drawtext=fontfile='{font}':"
                f"text='{_escape_drawtext(visual)}'"
                f":fontsize={fontsize}:fontcolor=white:borderw=2"
                f":bordercolor=black:x=(w-text_w)/2:y={y}"
                f":enable='between(t,{start:.2f},{end:.2f})'")
    return filters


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
    * ``hyperframes`` — HyperFrames (HeyGen, Apache-2.0): the lyric
      video as an HTML composition, headless Chromium seeking a
      seekable timeline frame by frame, FFmpeg encoding; the audio
      rides on an ``<audio>`` element (see
      :mod:`nomorals.music.lyric_video.hyperframes`).
    * ``remotion`` — Remotion: the lyric video as a React
      composition, headless Chromium rendering frames, FFmpeg
      encoding; the audio muxes afterwards (see
      :mod:`nomorals.music.lyric_video.remotion`).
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
        from ...media_edit.videos import ffmpeg_path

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
        filters = _drawtext_filters(lines, font, fontsize, w, h)
        vf = ",".join(filters)
        cmd = [ffmpeg_path(), "-y", *_ffmpeg_thread_args(),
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
        import numpy as np

        from ...media.motion_studio._core import render_sequence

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
            segment_s: float = 15.0, workers: int | None = None,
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

        from ...media_edit.videos import ffmpeg_path

        if workers is None:
            # Crew sized to the usable-CPU budget, not a fixed 4:
            # on a 1.5-CPU lane four segment renders (each with its
            # own ffmpeg) thrash instead of parallelising (wave 70).
            try:
                from ...core.profile import cpu_count

                workers = cpu_count()
            except Exception as exc:  # sizing hint only, never silent
                from ...core.failures import record_failure

                record_failure(
                    "lyric_video.rendering.render_python_segmented"
                    ":cpu_count", exc)
                workers = 2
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
            import numpy as np

            from ...media.motion_studio._core import render_sequence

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

        with ThreadPoolExecutor(
                max_workers=max(1, workers), work_kind="unknown") as pool:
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
        import tempfile

        from ...media_edit.videos import ffmpeg_path

        node = shutil.which("node")
        if not node:
            raise ValueError("node is not installed — the Node renderer "
                             "needs it (python/fast renderers don't)")
        w, h, fps, crf = QUALITY_TIERS[job.quality]
        script_path = Path(__file__).resolve().parent.parent \
            / "renderers" / "performer_frames.mjs"
        with tempfile.NamedTemporaryFile(
                "w", suffix=".json", delete=False,
                encoding="utf-8") as env_file:
            json.dump({"envelope": list(envelope or []),
                       "beats": list(beats or [])}, env_file)
            env_path = env_file.name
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
        filters = _drawtext_filters(lines, font, fontsize, w, h)
        vf = ",".join(filters)
        node_proc = subprocess.Popen(
            [node, str(script_path), str(w), str(h), str(fps),
             f"{duration_s:.2f}", env_path],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        assert node_proc.stdout is not None
        cmd = [ffmpeg_path(), "-y", *_ffmpeg_thread_args(),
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
            with suppress(OSError):
                os.unlink(env_path)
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

    @staticmethod
    def render_hyperframes(job: JobContext, script: LyricScript,
                           audio_path: str, out_path: str, *,
                           duration_s: float,
                           envelope: list[float] | None = None,
                           beats: list[float] | None = None) -> str:
        """The HyperFrames renderer: HTML composition → headless
        Chromium → MP4 (see
        :mod:`nomorals.music.lyric_video.hyperframes`)."""
        from .hyperframes import render as _hf_render

        return _hf_render(job, script, audio_path, out_path,
                          duration_s=duration_s,
                          envelope=envelope, beats=beats)

    @staticmethod
    def render_remotion(job: JobContext, script: LyricScript,
                        audio_path: str, out_path: str, *,
                        duration_s: float,
                        envelope: list[float] | None = None,
                        beats: list[float] | None = None) -> str:
        """The Remotion renderer: React composition → headless
        Chromium → MP4, audio muxed after (see
        :mod:`nomorals.music.lyric_video.remotion`)."""
        from .remotion import render as _rem_render

        return _rem_render(job, script, audio_path, out_path,
                           duration_s=duration_s,
                           envelope=envelope, beats=beats)
