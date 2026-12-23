"""Lyric video — the production-team pipeline.

The pipeline — orchestrate the crew: parallel departments,
streaming render, QA gate with rework.
"""

from __future__ import annotations

import concurrent.futures
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .common import QUALITY_TIERS, JobContext, LyricScript
from .config import lyric_video_max_rework, resolve_renderer
from .html_canvas import HtmlCanvasDept
from .lyrics import LyricsDept
from .quality import QaDept, QAReport
from .rendering import RenderingDept
from .timing import TimingDept
from ...core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

#: Fallback renderers the rework loop cycles through, in order.
#: ``shader`` is not a separate renderer — it is the python pipe
#: with the GLSL background — so it never appears here.
REWORK_RENDERERS: tuple[str, ...] = (
    "fast", "python", "node", "hyperframes", "remotion",
)

#: Style adjustments the rework loop tries for a flat picture
#: (``adjust-style``): a brighter palette, then bolder type.
REWORK_LIGHTING: tuple[str, ...] = ("sunset", "mono", "midnight")
REWORK_TYPOGRAPHY: tuple[str, ...] = ("bold", "neon")


class LyricVideoPipeline:
    """Orchestrate the crew: parallel departments, streaming render,
    QA gate with rework until the fixes run out.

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
            max_rework: int | None = None,
            progress_cb: Callable[[int, int], None] | None = None,
            cancel_cb: Callable[[], bool] | None = None,
            deadline_s: float | None = None,
            stall_s: float | None = None) -> tuple[str, dict[str, Any]]:
        job = self.job
        audio = job.audio_path
        if not audio or not os.path.isfile(audio):
            raise ValueError("no downloaded audio file to build the "
                             "video from")
        from ...media.motion_studio._core import probe_duration
        duration = probe_duration(audio)
        if duration <= 0:
            raise ValueError("could not read the audio duration")
        # Loudnorm (opt-in): normalise the audio to -16 LUFS
        # (two-pass loudnorm) and gate the finished video on the
        # measured loudness.  The render then uses the normalised
        # file; the original is untouched.
        loudness_target: float | None = None
        if job.loudnorm:
            from ...media.edit_engine.audio import normalize_loudness
            norm_out = str(Path(job.out or audio).with_name(
                f"{Path(audio).stem}.loudnorm-16.m4a"))
            try:
                res = normalize_loudness(audio, out=norm_out,
                                         target_lufs=-16.0)
                audio = res["output"]
                loudness_target = -16.0
                job.note("audio normalised to -16 LUFS "
                         f"(two-pass: {res['two_pass']})")
            except Exception as exc:  # noqa: BLE001 - loudnorm is opt-in
                job.note(f"loudnorm normalisation failed ({exc}) — "
                         "rendering the original audio, loudness "
                         "not gated")
        # ── parallel: lyrics + timing envelope (independent) ──
        t0 = time.monotonic()
        with ThreadPoolExecutor(max_workers=2, work_kind="unknown") as pool:
            fut_script = pool.submit(self._resolve_script)
            fut_env = pool.submit(TimingDept.amplitude_envelope, audio)
            script = fut_script.result()
            envelope, _dur = fut_env.result()
        job.timings["lyrics+timing"] = round(time.monotonic() - t0, 2)
        beats = TimingDept.beat_times(envelope)
        # Finer onset grid for the beat-sync measurement (spectral
        # flux, ~12 ms — the envelope peak-pick above is 0.1 s).
        try:
            onsets = TimingDept.detect_onsets(audio)
        except Exception:
            onsets = []
        # ── renderer choice: explicit > NM_LYRIC_VIDEO_RENDERER > auto
        chosen_backend = resolve_renderer(backend)
        if (backend or "").strip().lower() not in ("", "auto"):
            raw = (backend or "").strip().lower()
            from .config import RENDERERS
            if raw not in RENDERERS:
                job.note(f"unknown renderer {backend!r} — fell back "
                         f"to {chosen_backend}")
        backend = chosen_backend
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
        # ── backend choice (auto: fast path for simple videos) ──
        if backend == "auto":
            chosen = ("fast" if RenderingDept.fast_eligible(job)
                      else "python")
        else:
            chosen = backend
        if job.lighting == "shader" and chosen == "python":
            chosen = "shader"
        # ── render (streaming) + QA gate, rework until the fixes
        # run out (or the configured limit is hit) ──
        limit = (job.max_rework if job.max_rework is not None
                 else max_rework)
        if limit is None:
            limit = lyric_video_max_rework()
        tried: set[str] = set()
        history: list[str] = []
        attempts = 0
        rework_attempts = 0
        last_report: QAReport | None = None
        while True:
            attempts += 1
            t_render = time.monotonic()
            try:
                self._render_once(chosen, job, script, audio, out_path,
                                  duration, envelope, beats,
                                  progress_cb=progress_cb,
                                  cancel_cb=cancel_cb,
                                  deadline_s=deadline_s, stall_s=stall_s)
            except Exception as exc:  # noqa: BLE001 - rework may fix it
                if attempts == 1:
                    raise
                job.note(f"rework render with {chosen} failed: {exc}")
                history.append(f"{chosen}: render error ({exc})")
                nxt = self._next_rework(None, job, chosen, tried)
                if nxt is None or (limit and rework_attempts >= limit):
                    break
                chosen = self._apply_rework(nxt, job, chosen, tried, history)
                rework_attempts += 1
                continue
            job.time("render", time.monotonic() - t_render)
            t_qa = time.monotonic()
            # The real QA: per-word sync (OCR), palette, typography,
            # loudness (when the job normalised), beat sync
            # (measured, not gated).  The lighting mode follows the
            # renderer: fast draws a solid field, python/shader the
            # gradient, node/HyperFrames/Remotion their own
            # background (palette not asserted there).
            if chosen in ("fast",):
                lighting_mode = "solid"
            elif chosen in ("python", "shader"):
                lighting_mode = "gradient"
            else:
                lighting_mode = "skip"
            last_report = QaDept.check(
                out_path, expected_size=(w, h),
                expected_duration=duration, words=script.words,
                lighting=job.lighting, lighting_mode=lighting_mode,
                typography=job.typography, beats=onsets,
                loudness_target=loudness_target)
            job.time("qa", time.monotonic() - t_qa)
            if last_report.passed:
                break
            job.note(f"QA failed attempt {attempts}: "
                     f"{'; '.join(last_report.notes)}")
            if limit and rework_attempts >= limit:
                break
            nxt = self._next_rework(last_report, job, chosen, tried)
            if nxt is None:
                break
            chosen = self._apply_rework(nxt, job, chosen, tried, history)
            rework_attempts += 1
            w, h, _fps, _crf = QUALITY_TIERS[job.quality]
        if last_report is None or not last_report.passed:
            # The failed render is NOT delivered: rename it out of
            # the way so it can never be mistaken for a finished
            # sample, and report honestly.
            failed_path = ""
            if os.path.isfile(out_path):
                failed_path = out_path + ".qa-failed"
                try:
                    os.replace(out_path, failed_path)
                except OSError:
                    failed_path = out_path
            raise ValueError(
                "lyric video failed QA: "
                + "; ".join(last_report.notes if last_report else
                             ["no QA report"])
                + (f" — failed render kept at {failed_path}"
                   if failed_path else "")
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
            "rework_attempts": rework_attempts,
            "rework_history": history,
            "notes": list(job.notes),
        }
        return out_path, record

    @staticmethod
    def _render_once(chosen: str, job: JobContext, script: LyricScript,
                     audio: str, out_path: str, duration: float,
                     envelope: list[float], beats: list[float], *,
                     progress_cb: Callable[[int, int], None] | None = None,
                     cancel_cb: Callable[[], bool] | None = None,
                     deadline_s: float | None = None,
                     stall_s: float | None = None) -> str:
        """One render with the chosen backend (no QA, no rework)."""
        if chosen == "fast":
            return RenderingDept.render_fast(
                job, script, audio, out_path, duration_s=duration)
        if chosen == "node":
            return RenderingDept.render_node(
                job, script, audio, out_path, duration_s=duration,
                envelope=envelope, beats=beats)
        if chosen == "hyperframes":
            return RenderingDept.render_hyperframes(
                job, script, audio, out_path, duration_s=duration,
                envelope=envelope, beats=beats)
        if chosen == "remotion":
            return RenderingDept.render_remotion(
                job, script, audio, out_path, duration_s=duration,
                envelope=envelope, beats=beats)
        if duration > 30.0 and chosen in ("python", "shader"):
            # Long song: segments in parallel (the crew win).
            return RenderingDept.render_python_segmented(
                job, script, audio, out_path, duration_s=duration,
                envelope=envelope, beats=beats,
                progress_cb=progress_cb, cancel_cb=cancel_cb,
                deadline_s=deadline_s, stall_s=stall_s)
        return RenderingDept.render_python(
            job, script, audio, out_path, duration_s=duration,
            envelope=envelope, beats=beats,
            progress_cb=progress_cb, cancel_cb=cancel_cb,
            deadline_s=deadline_s, stall_s=stall_s)

    @staticmethod
    def _next_rework(report: QAReport | None, job: JobContext,
                     chosen: str, tried: set[str]) -> str | None:
        """The next untried rework strategy, or None when the fixes
        have run out.  The QA hint goes first; every other fix that
        matches the failure follows, so a video is reworked until
        there is genuinely nothing left to try."""
        candidates: list[str] = []
        hint = report.rework if report is not None else "other-backend"
        checks = report.checks if report is not None else {}
        if hint == "lower-tier":
            candidates.append("lower-tier")
        elif hint == "adjust-style":
            candidates.append("adjust-style")
        elif hint == "other-backend":
            candidates.append("other-backend")
        if not checks.get("size_ok", True):
            candidates.append("lower-tier")
        if not checks.get("frames_vary", True):
            candidates.append("adjust-style")
        if checks.get("lighting_ok") is False:
            candidates.append("adjust-style")
        if checks.get("typography_ok") is False:
            candidates.append("adjust-style")
        if checks.get("word_sync_ok") is False:
            candidates.append("other-backend")
        if checks.get("loudness_ok") is False:
            candidates.append("other-backend")
        candidates.append("other-backend")
        if not checks.get("size_ok", True):
            candidates.append("lower-tier")
        for cand in candidates:
            if cand == "lower-tier":
                tiers = list(QUALITY_TIERS)
                if tiers.index(job.quality) == 0:
                    continue
                key = f"lower-tier:{job.quality}"
                if key not in tried:
                    return key
            elif cand == "adjust-style":
                # Brighter palettes first, then bolder type — each
                # step is its own strategy, so a second flat frame
                # tries the next one instead of giving up.
                for name in REWORK_LIGHTING:
                    if name == job.lighting:
                        continue
                    key = f"adjust-style:lighting:{name}"
                    if key not in tried:
                        return key
                for name in REWORK_TYPOGRAPHY:
                    if name == job.typography:
                        continue
                    key = f"adjust-style:typography:{name}"
                    if key not in tried:
                        return key
            else:  # other-backend: cycle the fallback renderers
                for name in REWORK_RENDERERS:
                    if name == chosen or name == "shader":
                        continue
                    key = f"other-backend:{name}"
                    if key not in tried:
                        return key
        return None

    @staticmethod
    def _apply_rework(strategy: str, job: JobContext, chosen: str,
                      tried: set[str], history: list[str]) -> str:
        """Apply a rework strategy; returns the renderer to use next
        (the current one, unless the strategy switches it)."""
        tried.add(strategy)
        if strategy.startswith("lower-tier:"):
            tiers = list(QUALITY_TIERS)
            idx = tiers.index(job.quality)
            job.quality = tiers[idx - 1]
            job.note(f"rework: dropping to {job.quality} tier")
            history.append(f"lower-tier -> {job.quality}")
            return chosen
        if strategy.startswith("adjust-style:lighting:"):
            name = strategy.rsplit(":", 1)[1]
            job.lighting = name
            job.note(f"rework: brighter lighting ({name})")
            history.append(f"adjust-style -> lighting {name}")
            return chosen
        if strategy.startswith("adjust-style:typography:"):
            name = strategy.rsplit(":", 1)[1]
            job.typography = name
            job.note(f"rework: bolder typography ({name})")
            history.append(f"adjust-style -> typography {name}")
            return chosen
        if strategy.startswith("other-backend:"):
            name = strategy.rsplit(":", 1)[1]
            job.note(f"rework: switching renderer to {name}")
            history.append(f"other-backend -> {name}")
            return name
        return chosen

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
                      max_rework: int | None = None,
                      loudnorm: bool = False,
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

    ``backend`` is the renderer (``auto`` | ``fast`` | ``python`` |
    ``node`` | ``shader`` | ``html`` | ``hyperframes`` |
    ``remotion``); ``auto`` also honours ``NM_LYRIC_VIDEO_RENDERER``.
    ``max_rework`` caps QA rework attempts (None = the env default,
    unlimited when unset) — a video that fails every fix is reported,
    never shipped, and its failed file is renamed ``<out>.qa-failed``.
    ``loudnorm`` normalises the audio to -16 LUFS before rendering
    and gates the finished video on the measured loudness.
    """
    job = JobContext(title=title, artist=artist, audio_path=audio_path,
                     out=out or "", quality=quality, language=language,
                     lighting=lighting, typography=typography,
                     performer=performer, fmt=fmt,
                     allow_write=allow_write, lyrics_text=lyrics_text,
                     context=context, brain=brain, max_rework=max_rework,
                     loudnorm=loudnorm)
    return LyricVideoPipeline(job).run(
        backend=backend, max_rework=max_rework,
        progress_cb=progress_cb, cancel_cb=cancel_cb,
        deadline_s=deadline_s, stall_s=stall_s)
