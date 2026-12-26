"""Tests for slice B — real QA for code-driven video.

The lyric ``QaDept`` used to gate sync on a +/-1.5 s duration proxy
and typography/lighting on a 3-frame luminance-variance proxy,
while the edit-engine QC measured caption drift, exposure and
black frames properly.  These tests prove the unified measurement
path (:mod:`nomorals.media.edit_engine.qa_measure`) catches real
regressions: every check below is exercised once on a good render
(it passes) and once on a deliberately broken one (it fails).

OCR-backed checks skip when no OCR engine is installed
(RapidOCR or tesseract) — the check then reports ``measured:
False`` instead of passing silently, and the test says so.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from nomorals.media.edit_engine import qa_measure as qm  # noqa: E402
from nomorals.media.edit_engine.audio import detect_onsets, normalize_loudness  # noqa: E402
from nomorals.media.edit_engine.qc import measure_render  # noqa: E402
from nomorals.music.lyric_video import (  # noqa: E402
    JobContext,
    LyricScript,
    QaDept,
    QAReport,
    TimedWord,
    build_lyric_video,
)
from nomorals.music.lyric_video import benchmark as bench_mod  # noqa: E402
from nomorals.music.lyric_video.lyrics import LyricsDept  # noqa: E402
from nomorals.music.lyric_video.rendering import RenderingDept  # noqa: E402
from nomorals.music.lyric_video.timing import TimingDept  # noqa: E402

NEEDS_OCR = pytest.mark.skipif(
    qm.ocr_engine_name() is None,
    reason="no OCR engine (rapidocr-onnxruntime or tesseract) — "
           "OCR-backed QA reports unmeasured without one")
NEEDS_FFMPEG = pytest.mark.skipif(
    os.system("ffmpeg -hide_banner -version > /dev/null 2>&1") != 0,
    reason="ffmpeg not installed")


# ── helpers ──────────────────────────────────────────────────────────

def _sample(tmp_path):
    audio, lyrics = bench_mod.sample_song(str(tmp_path / "sample"))
    return audio, lyrics


def _words(tmp_path):
    """The pipeline's timed words for the sample song."""
    audio, lyrics = _sample(tmp_path)
    job = JobContext(title="Morning Light", artist="Test Song",
                     audio_path=audio, lyrics_text=lyrics)
    script = LyricsDept.resolve(job)
    TimingDept.time_script(script, audio)
    return audio, lyrics, script


def _render(tmp_path, name, *, backend="fast", words=None, shift=0.0):
    """Render the sample song with the given backend; ``shift``
    moves every word's timing (a deliberately-broken render)."""
    audio, lyrics, script = _words(tmp_path)
    if words is None:
        words = script.words
    if shift:
        words = [TimedWord(w.text, w.start + shift, w.end + shift)
                 for w in words]
    script = LyricScript(title="Morning Light", artist="Test Song",
                         lines=lyrics.splitlines(), words=list(words),
                         timing="estimated", source="supplied")
    job = JobContext(title="Morning Light", artist="Test Song",
                     audio_path=audio, lyrics_text=lyrics,
                     quality="draft")
    out = str(tmp_path / name)
    if backend == "fast":
        return RenderingDept.render_fast(job, script, audio, out,
                                         duration_s=6.0)
    return RenderingDept.render_python(job, script, audio, out,
                                       duration_s=6.0)


def _write_frames(path, frames, fps=15):
    """numpy RGB frames → mp4 (fixtures with exact frame content)."""
    import numpy as np
    h, w = frames[0].shape[:2]
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo",
           "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(fps),
           "-i", "-", "-c:v", "libx264", "-pix_fmt", "yuv420p",
           "-r", str(fps), str(path)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for fr in frames:
        proc.stdin.write(np.asarray(fr, dtype=np.uint8).tobytes())
    proc.stdin.close()
    proc.wait()
    assert proc.returncode == 0, f"ffmpeg fixture failed for {path}"
    return str(path)


def _bar_video(tmp_path, name, *, freeze_frames=()):
    """A white bar sliding across black: motion-expected footage.
    ``freeze_frames`` repeats one frame there (duplicated frames)."""
    import numpy as np
    frames = []
    for i in range(45):
        fr = np.zeros((160, 160, 3), dtype=np.uint8)
        x = (i * 3) % 120
        fr[60:100, x:x + 40] = (255, 255, 255)
        frames.append(fr)
    for idx in freeze_frames:
        frames[idx] = frames[idx - 1]
    return _write_frames(str(tmp_path / name), frames, fps=15)


def _pulse_video(tmp_path, name, *, onsets, shift=0.0, duration=4.0):
    """Brightness pulses at ``onsets`` (+ ``shift``): the picture
    moves on beats when shift is 0, off-beat when it is not."""
    import numpy as np
    fps = 15
    frames = []
    for i in range(int(duration * fps)):
        t = i / fps
        bright = any(abs(t - (o + shift)) < 0.05 for o in onsets)
        val = 200 if bright else 20
        frames.append(np.full((160, 160, 3), val, dtype=np.uint8))
    return _write_frames(str(tmp_path / name), frames, fps=fps)


def _text_video(tmp_path, name, *, text, color, bg, x=20, y=100):
    """One static text frame-sequence (typography fixture).

    ``y`` defaults inside the caption band (50-90% of the 180 px
    frame height) so the checks read the text where they look."""
    from PIL import Image, ImageDraw
    frames = []
    for _ in range(30):
        im = Image.new("RGB", (320, 180), bg)
        d = ImageDraw.Draw(im)
        d.text((x, y), text, fill=color)
        frames.append(im)
    import numpy as np
    return _write_frames(str(tmp_path / name),
                         [np.asarray(f) for f in frames], fps=15)


def _clicks_wav(tmp_path):
    """Clicks at 0.5 s intervals — onsets with known times."""
    import numpy as np

    from nomorals.audio.dsp import write_mono_wav
    sr = 22050
    t = np.arange(0, 4.0, 1 / sr)
    sig = np.zeros_like(t)
    for c in (0.5, 1.0, 1.5, 2.0, 2.5, 3.0):
        i = int(c * sr)
        sig[i:i + 200] = (np.sin(2 * np.pi * 1000
                                 * np.arange(200) / sr) * 0.8)
    out = str(tmp_path / "clicks.wav")
    write_mono_wav(out, list(sig), sr=sr)
    return out


def _loud_wav(tmp_path):
    import numpy as np

    from nomorals.audio.dsp import write_mono_wav
    sr = 22050
    t = np.arange(0, 4.0, 1 / sr)
    out = str(tmp_path / "loud.wav")
    write_mono_wav(out, list(0.95 * np.sin(2 * np.pi * 440 * t)),
                   sr=sr)
    return out


# ── 1. per-word sync (OCR-sampled caption sync) ──────────────────────

@NEEDS_OCR
@NEEDS_FFMPEG
def test_word_sync_passes_good_fast_render(tmp_path):
    path = _render(tmp_path, "good.mp4", backend="fast")
    _, _, script = _words(tmp_path)
    res = qm.check_word_sync(path, script.words, duration_s=6.0,
                             sample_words=6)
    assert res["measured"] is True
    assert res["ok"] is True, res
    assert res["median_abs_offset_s"] <= 0.15
    assert res["max_abs_offset_s"] <= 0.40
    assert res["missing"] == []


@NEEDS_OCR
@NEEDS_FFMPEG
def test_word_sync_fails_shifted_render(tmp_path):
    """Words sung 1.0 s late: the check must catch the regression
    the old duration proxy could never see (the duration is right,
    the words are wrong)."""
    path = _render(tmp_path, "shifted.mp4", backend="fast", shift=1.0)
    _, _, script = _words(tmp_path)
    res = qm.check_word_sync(path, script.words, duration_s=6.0,
                             sample_words=4)
    assert res["measured"] is True
    assert res["ok"] is False, res
    assert res["missing"], "shifted words must read as missing"


@NEEDS_OCR
@NEEDS_FFMPEG
def test_word_sync_missing_word_reported(tmp_path):
    path = _render(tmp_path, "good2.mp4", backend="fast")
    _, _, script = _words(tmp_path)
    words = list(script.words)
    words.insert(16, TimedWord("zebra", 2.7, 2.9))
    res = qm.check_word_sync(path, words, duration_s=6.0,
                             sample_words=16)
    assert res["measured"] is True
    assert res["ok"] is False, res
    assert "zebra" in res["missing"]


def test_word_sync_unmeasured_without_words():
    res = qm.check_word_sync("no-such-file.mp4", [], duration_s=6.0)
    assert res["measured"] is False
    assert res["ok"] is None


# ── 2. palette / lighting ────────────────────────────────────────────

@NEEDS_FFMPEG
def test_lighting_palette_matches_and_rejects_wrong(tmp_path):
    path = _render(tmp_path, "py.mp4", backend="python")
    ok = qm.check_lighting_palette(path, ("#0b0014", "#ff2e88"),
                                   gradient=True)
    assert ok["measured"] is True
    assert ok["ok"] is True, ok
    assert ok["top_dist"] <= 60 and ok["bottom_dist"] <= 60
    wrong = qm.check_lighting_palette(path, ("#1a0500", "#ff7a18"),
                                      gradient=True)
    assert wrong["measured"] is True
    assert wrong["ok"] is False, wrong
    assert wrong["bottom_dist"] > 60  # sunset accent, not neon


@NEEDS_FFMPEG
def test_signalstats_lighting_black_video_fails(tmp_path):
    black = str(tmp_path / "black.mp4")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                    "-i", "color=c=black:s=540x960:r=15:d=3",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", black],
                   check=True)
    stats = qm.measure_lighting_signalstats(black)
    assert stats["measured"] is True
    # Limited-range black is Y=16, not 0 — the black floor, not a
    # dark picture.
    assert stats["mean_yavg"] <= 17, stats
    assert stats["max_yavg"] <= 17, stats
    pal = qm.check_lighting_palette(black, ("#0b0014", "#ff2e88"),
                                    gradient=True)
    assert pal["ok"] is False, pal  # no neon accent anywhere


@NEEDS_FFMPEG
def test_signalstats_lighting_good_render_in_range(tmp_path):
    path = _render(tmp_path, "fast2.mp4", backend="fast")
    stats = qm.measure_lighting_signalstats(path)
    assert stats["measured"] is True
    assert stats["frames"] == 90, stats
    assert 10 <= stats["mean_yavg"] <= 250, stats
    assert stats["p99_yhigh"] < 250, stats


# ── 3. typography: clipped / safe area / contrast ────────────────────

@NEEDS_OCR
@NEEDS_FFMPEG
def test_typography_passes_good_renders(tmp_path):
    for backend in ("fast", "python"):
        path = _render(tmp_path, f"typo-{backend}.mp4",
                       backend=backend)
        res = qm.check_typography(path, duration_s=6.0)
        assert res["measured"] is True
        assert res["ok"] is True, (backend, res)
        assert res["clipped_text"] is False
        assert res["safe_area_violations"] == []
        assert res["min_contrast"] >= 4.5


@NEEDS_FFMPEG
def test_typography_catches_dark_on_dark(tmp_path):
    path = _text_video(tmp_path, "dark.mp4", text="hello world",
                       color=(60, 60, 60), bg=(0, 0, 0))
    res = qm.check_typography(path, duration_s=2.0)
    assert res["measured"] is True
    assert res["ok"] is False, res
    assert res["min_contrast"] < 4.5


@NEEDS_FFMPEG
def test_typography_catches_clipped_edge_text(tmp_path):
    """Text drawn half off the right edge: bright pixels in the
    outermost columns of the caption band.  ("hello world" at the
    default font is 52 px wide, so x=300 puts ~30 px past the
    320 px edge.)"""
    path = _text_video(tmp_path, "edge.mp4", text="hello world",
                       color=(255, 255, 255), bg=(10, 0, 20),
                       x=300, y=100)
    res = qm.check_typography(path, duration_s=2.0)
    assert res["measured"] is True
    assert res["clipped_text"] is True, res
    assert res["ok"] is False, res


# ── 4. judder / duplicated frames / motion smoothness ────────────────

@NEEDS_FFMPEG
def test_judder_zero_on_smooth_and_flags_frozen(tmp_path):
    good = _bar_video(tmp_path, "smooth.mp4")
    res = qm.detect_duplicated_frames(good)
    assert res["measured"] is True
    assert res["duplicated_frames"] == 0, res
    assert res["judder_events"] == 0
    assert res["judder_per_10s"] == 0.0
    frozen = _bar_video(tmp_path, "frozen.mp4",
                        freeze_frames=(21, 22, 23, 24, 25))
    bad = qm.detect_duplicated_frames(frozen)
    assert bad["measured"] is True
    assert bad["duplicated_frames"] > 0, bad
    assert bad["frozen_spans"], bad
    assert bad["judder_per_10s"] > 1.0, bad


@NEEDS_FFMPEG
def test_motion_smoothness_bar(tmp_path):
    good = _bar_video(tmp_path, "smooth2.mp4")
    assert qm.measure_motion_smoothness(good)["ok"] is True
    frozen = _bar_video(tmp_path, "frozen2.mp4",
                        freeze_frames=(21, 22, 23, 24, 25))
    assert qm.measure_motion_smoothness(frozen)["ok"] is False


# ── 5. loudnorm: measured, not asserted ──────────────────────────────

@NEEDS_FFMPEG
def test_loudnorm_measures_minus16(tmp_path):
    loud = _loud_wav(tmp_path)
    raw = qm.measure_loudness(loud, target_lufs=-16.0)
    assert raw["measured"] is True
    assert raw["ok"] is False, raw  # ~-4 LUFS, nowhere near -16
    assert abs(raw["integrated_lufs"] - (-4.15)) < 1.0, raw
    res = normalize_loudness(loud, out=str(tmp_path / "norm.m4a"),
                             target_lufs=-16.0)
    assert res["two_pass"] is True
    normed = qm.measure_loudness(res["output"], target_lufs=-16.0)
    assert normed["measured"] is True
    assert normed["ok"] is True, normed
    assert abs(normed["integrated_lufs"] + 16.0) <= 1.0


# ── 6. beat sync: onset detection + visual alignment ─────────────────

@NEEDS_FFMPEG
def test_detect_onsets_finds_clicks(tmp_path):
    clicks = _clicks_wav(tmp_path)
    onsets = detect_onsets(clicks)
    assert len(onsets) == 6, onsets
    for got, want in zip(onsets, (0.5, 1.0, 1.5, 2.0, 2.5, 3.0)):
        assert abs(got - want) <= 0.05, (got, want)
    # The lyric department's front door is the same measurement.
    assert TimingDept.detect_onsets(clicks) == onsets
    # A steady tone has no onsets — and says so with [].
    loud = _loud_wav(tmp_path)
    assert detect_onsets(loud) == []


@NEEDS_FFMPEG
def test_beat_sync_aligned_vs_shifted(tmp_path):
    # 1.0 s spacing: a 0.4 s shift cannot alias onto the next onset
    # (with 0.5 s spacing it would, and the "shifted" video would
    # still match — the fixture, not the detector, would be wrong).
    onsets = [0.5, 1.5, 2.5, 3.5]
    good = _pulse_video(tmp_path, "beat-good.mp4", onsets=onsets)
    res = qm.measure_beat_sync(good, onsets, duration_s=4.0)
    assert res["measured"] is True, res
    assert res["ok"] is True, res
    assert res["median_abs_offset_s"] <= 0.15
    assert res["matched_fraction"] >= 0.8
    bad = _pulse_video(tmp_path, "beat-bad.mp4", onsets=onsets,
                       shift=0.4)
    res2 = qm.measure_beat_sync(bad, onsets, duration_s=4.0)
    assert res2["measured"] is True, res2
    assert res2["ok"] is False, res2


def test_beat_sync_unmeasured_without_visual_peaks(tmp_path):
    black = str(tmp_path / "black2.mp4")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                    "-i", "color=c=black:s=160x160:r=15:d=3",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", black],
                   check=True)
    res = qm.measure_beat_sync(black, [0.5, 1.0, 1.5, 2.0],
                               duration_s=3.0)
    assert res["measured"] is False
    assert res["ok"] is None


# ── 7. rework loop: a failing real check still reworks, never ships ──

@NEEDS_OCR
@NEEDS_FFMPEG
def test_qa_rework_triggers_on_word_sync_failure(tmp_path, monkeypatch):
    """Deliberate word-sync failure → rework runs → a different
    renderer delivers the finished video."""
    audio, lyrics = _sample(tmp_path)
    out = str(tmp_path / "rework-sync.mp4")
    orig_check = QaDept.check
    calls = {"n": 0}

    def _fail_once(path, **kw):
        calls["n"] += 1
        if calls["n"] == 1:
            return QAReport(
                passed=False,
                checks={"has_video": True, "has_audio": True,
                        "resolution": (540, 960), "resolution_ok": True,
                        "duration": 6.0, "duration_ok": True,
                        "bytes": 1000, "size_ok": True,
                        "frames_vary": True,
                        "word_sync_ok": False, "passed": False},
                notes=["word sync failed (forced for the rework test)"],
                rework="other-backend")
        return orig_check(path, **kw)

    monkeypatch.setattr(QaDept, "check", staticmethod(_fail_once))
    path, record = build_lyric_video(
        audio, "Morning Light", "Test Song", out=out, quality="draft",
        lyrics_text=lyrics, backend="fast")
    assert calls["n"] == 2
    assert record["backend"] != "fast"  # rework switched renderer
    assert record["rework_attempts"] == 1
    assert record["rework_history"] == ["other-backend -> python"]
    assert record["qa"]["passed"] is True
    assert os.path.isfile(path) and os.path.getsize(path) > 1000


@NEEDS_FFMPEG
def test_failed_word_sync_never_ships(tmp_path, monkeypatch):
    audio, lyrics = _sample(tmp_path)
    out = str(tmp_path / "doomed-sync.mp4")

    def _always_fail(path, **kw):
        return QAReport(
            passed=False,
            checks={"has_video": True, "has_audio": True,
                    "resolution": (540, 960), "resolution_ok": True,
                    "duration": 6.0, "duration_ok": True,
                    "bytes": 1000, "size_ok": True,
                    "frames_vary": True,
                    "word_sync_ok": False, "passed": False},
            notes=["word sync failed (forced)"],
            rework="other-backend")

    monkeypatch.setattr(QaDept, "check", staticmethod(_always_fail))
    with pytest.raises(ValueError, match="not shipped"):
        build_lyric_video(audio, "Morning Light", "Test Song", out=out,
                          quality="draft", lyrics_text=lyrics,
                          backend="fast", max_rework=1)
    assert not os.path.isfile(out), "failed render delivered as finished"
    assert os.path.isfile(out + ".qa-failed")


# ── 8. unification: edit-engine QC measures the same axes ────────────

@NEEDS_FFMPEG
def test_measure_render_unifies_judder_and_lighting(tmp_path):
    good = _bar_video(tmp_path, "smooth3.mp4")
    doc = SimpleNamespace(text_layers=[], transcript=[],
                          identity_locks=[],
                          track=lambda name: SimpleNamespace(clips=[]))
    bundle = measure_render(doc, good, expected_duration=3.0)
    assert bundle["ok"] is True
    assert "judder" in bundle["measurements"], bundle["measurements"]
    assert bundle["measurements"]["judder"]["measured"] is True
    assert "lighting_signalstats" in bundle["measurements"]
    assert bundle["measurements"]["lighting_signalstats"][
        "measured"] is True
    assert "judder" in bundle["methods"]
    assert "lighting_signalstats" in bundle["methods"]


# ── 9. loudnorm pipeline option, end to end ──────────────────────────

@NEEDS_OCR
@NEEDS_FFMPEG
def test_loudnorm_pipeline_option(tmp_path):
    audio, lyrics = _sample(tmp_path)
    out = str(tmp_path / "loudnorm.mp4")
    path, record = build_lyric_video(
        audio, "Morning Light", "Test Song", out=out, quality="draft",
        lyrics_text=lyrics, backend="fast", loudnorm=True)
    assert record["qa"]["passed"] is True, record["qa"]
    loud = record["qa"]["loudness"]
    assert loud["measured"] is True
    assert loud["ok"] is True, loud
    assert abs(loud["integrated_lufs"] + 16.0) <= 1.0
    assert os.path.isfile(path)
