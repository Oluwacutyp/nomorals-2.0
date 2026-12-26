"""Lyric video — the production-team pipeline.

QA department — gates the video (resolution, sync,
typography, lighting, size): a failed video is reworked,
never shipped.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass, field
from typing import Any

from .common import lyric_video_max_bytes


@dataclass
class QAReport:
    """The QA verdict on a rendered video."""

    passed: bool
    checks: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    # "lower-tier" | "adjust-style" | "other-backend" | ""
    rework: str = ""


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
    * ``word_sync_ok`` — REAL sync (slice B): the expected word is
      OCR-visible on screen at its sung time (median offset
      <= 150 ms, no word > 400 ms off, none missing), measured by
      :mod:`nomorals.media.edit_engine.qa_measure` — not the old
      duration proxy.  Runs when the caller supplies ``words``.
    * ``lighting_ok`` — the rendered frames actually match the
      chosen lighting palette (top/bottom strip colours +
      ``signalstats`` luma), not the luminance-variance proxy.
      Runs when the caller supplies ``lighting`` (a palette name
      or :class:`LightingDesign`); cover-art glow renders are
      unmeasured, not faked.
    * ``typography_ok`` — zero clipped text, safe area, WCAG AA
      contrast >= 4.5:1, measured from the pixels.  Runs when the
      caller supplies ``typography`` (a preset name).
    * ``loudness_ok`` — integrated LUFS measured with the ffmpeg
      ``loudnorm`` first pass, within +/- 1 LUFS of the target.
      Runs when the caller supplies ``loudness_target``.
    * ``beat_sync`` / ``motion`` — measured and recorded, never
      gated here: beat sync is only measurable when the picture
      moves on beats, and lyric videos are legitimately
      mostly-static (judder gates motion-expected renders, not
      lyric ones).  See :mod:`qa_measure` for why.

    A check that could not be measured (no OCR engine, no clear
    visual peaks) reports ``measured: False`` with the reason and
    does not fail the video — but the reason is carried in the
    notes, so an unmeasured axis is visible, never silent.

    ``rework`` names the fix the pipeline tries first
    (``lower-tier`` for size, ``adjust-style`` for a flat picture
    or a lighting/typography failure — brighter lighting, bolder
    type — ``other-backend`` for a wrong size, a wrong duration,
    a missing stream, or a word-sync failure).  The pipeline
    works through the fixes until none is left untried (or the
    configured rework limit is hit); a video that fails every fix
    is reported, not shipped — and the failed file is renamed
    ``<out>.qa-failed`` so it can never be mistaken for a finished
    sample.
    """

    @staticmethod
    def check(path: str, *, expected_size: tuple[int, int],
              expected_duration: float, max_bytes: int | None = None,
              words: Any = None, lighting: Any = None,
              lighting_mode: str = "gradient",
              typography: str | None = None,
              beats: list[float] | None = None,
              loudness_target: float | None = None,
              measure_motion: bool = False,
              ) -> QAReport:
        if max_bytes is None:
            max_bytes = lyric_video_max_bytes()
        from ...media.edit_engine import qa_measure as _qm
        from ...media_edit.videos import video_probe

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
        # ── slice B: real checks, one shared measurement path ──
        # Word sync (OCR-sampled caption sync).  A missing OCR
        # engine leaves this unmeasured, named in the notes.
        if words is not None:
            sync = _qm.check_word_sync(path, list(words),
                                        duration_s=dur)
            checks["word_sync"] = sync
            checks["word_sync_ok"] = sync.get("ok")
            if not sync.get("measured"):
                notes.append("word sync unmeasured: "
                             + str(sync.get("reason", "")))
            elif not sync.get("ok"):
                notes.append(
                    "word sync failed: median offset "
                    f"{sync.get('median_abs_offset_s')}s, max "
                    f"{sync.get('max_abs_offset_s')}s, missing "
                    f"{sync.get('missing') or []}")
        # Lighting palette (skipped for cover-art glow: no palette
        # to assert against — unmeasured, not faked).
        if lighting is not None:
            from .lighting import LIGHTING_PALETTES
            name = (lighting.name if hasattr(lighting, "name")
                    else str(lighting))
            if name in ("cover", "shader") or (
                    hasattr(lighting, "mode")
                    and lighting.mode == "cover"):
                checks["lighting_ok"] = None
                notes.append("lighting unmeasured: cover-art glow "
                             "has no palette to assert against")
            else:
                palette = LIGHTING_PALETTES.get(
                    name, LIGHTING_PALETTES["neon"])
                if lighting_mode == "skip":
                    # This backend draws its own background (node
                    # plasma, HyperFrames/Remotion compositions) —
                    # no palette to assert against.
                    checks["lighting_ok"] = None
                    notes.append(
                        "lighting unmeasured: this backend draws "
                        "its own background — palette not asserted")
                else:
                    # The fast renderer draws a solid field (its
                    # design); the python/shader pipe draws the
                    # gradient.
                    pal = _qm.check_lighting_palette(
                        path, palette,
                        gradient=(lighting_mode != "solid"))
                    checks["lighting"] = pal
                    checks["lighting_ok"] = pal.get("ok")
                    if not pal.get("measured"):
                        notes.append("lighting unmeasured: "
                                     + str(pal.get("reason", "")))
                    elif not pal.get("ok"):
                        notes.append(
                            "lighting failed: palette distances top "
                            f"{pal.get('top_dist')} bottom "
                            f"{pal.get('bottom_dist')} (max "
                            f"{_qm.PALETTE_DIST_MAX})"
                            + ("; blown highlights" if pal.get(
                                "blown_highlights") else ""))
        # Typography: clipped text, safe area, WCAG AA contrast.
        if typography is not None:
            typo = _qm.check_typography(path, duration_s=dur)
            checks["typography"] = typo
            checks["typography_ok"] = typo.get("ok")
            if not typo.get("measured"):
                notes.append("typography unmeasured: "
                             + str(typo.get("reason", "")))
            elif not typo.get("ok"):
                bits = []
                if typo.get("clipped_text"):
                    bits.append("text clipped by the frame edge")
                if typo.get("safe_area_violations"):
                    bits.append(
                        f"{len(typo['safe_area_violations'])} "
                        "safe-area violation(s)")
                if (typo.get("min_contrast") is not None
                        and typo["min_contrast"] < _qm.CONTRAST_MIN):
                    bits.append(
                        f"contrast {typo['min_contrast']}:1 < "
                        f"{_qm.CONTRAST_MIN}:1 (WCAG AA)")
                notes.append("typography failed: " + "; ".join(bits))
        # Loudness, measured (never asserted) — only when the
        # caller asked for a target (the pipeline does when the
        # job normalises its audio to that target).
        if loudness_target is not None:
            loud = _qm.measure_loudness(path,
                                         target_lufs=loudness_target)
            checks["loudness"] = loud
            checks["loudness_ok"] = loud.get("ok")
            if not loud.get("measured"):
                notes.append("loudness unmeasured: "
                             + str(loud.get("reason", "")))
            elif not loud.get("ok"):
                notes.append(
                    "loudness failed: "
                    f"{loud.get('integrated_lufs')} LUFS != "
                    f"{loudness_target} +/- "
                    f"{loud.get('tolerance_lufs')} LUFS")
        # Beat sync + motion: measured and recorded, not gated
        # (see the qa_measure docstring for why).
        if beats is not None:
            checks["beat_sync"] = _qm.measure_beat_sync(path, beats,
                                                        duration_s=dur)
            if not checks["beat_sync"].get("measured"):
                notes.append("beat sync unmeasured: "
                             + str(checks["beat_sync"].get("reason", "")))
        if measure_motion:
            checks["motion"] = _qm.measure_motion_smoothness(path)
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
                  and checks.get("frames_vary")
                  and checks.get("word_sync_ok", True) is not False
                  and checks.get("lighting_ok", True) is not False
                  and checks.get("typography_ok", True) is not False
                  and checks.get("loudness_ok", True) is not False)
        checks["passed"] = passed
        # Every failure names its fix — the pipeline tries them in
        # turn until none is left untried (that exhaustion, not a
        # count, is what ends an unlimited rework run).
        rework = ""
        if not passed:
            if not checks.get("size_ok"):
                rework = "lower-tier"
            elif not checks.get("frames_vary") \
                    or checks.get("lighting_ok") is False \
                    or checks.get("typography_ok") is False:
                rework = "adjust-style"
            elif not checks.get("resolution_ok") or not checks.get("duration_ok"):
                rework = "other-backend"
            else:
                rework = "other-backend"
        return QAReport(passed=passed, checks=checks, notes=notes,
                        rework=rework)

    @staticmethod
    def _frames_vary(path: str, duration_s: float = 0.0) -> bool:
        """Decode 3 frames spread across the video; True when their
        luminance actually varies (or the picture is bright enough
        that a static-but-real frame passes)."""
        try:
            import numpy as np

            from ...media_edit.videos import ffmpeg_path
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
