"""Beat-grid cutting — the T3 rung (``edit_engine.beat_cut``).

Proves the gap the scored run left open is closed: the beat grid is
measured from the audio, the cuts are planned so each dissolve ends
on its beat, and the finished render measures as beat-synced through
the real QA measurer (median offset ≤ 0.15 s, matched ≥ 0.8). Fixtures
are the synthetic T3 ones (ffmpeg lavfi clips + generated music bed).
"""

from __future__ import annotations

import math
import os
import struct
import wave
from pathlib import Path

import pytest

from nomorals.media.edit_engine import (
    beat_cut_segments,
    beat_grid,
    cut_to_beats,
    plan_beat_cuts,
    snap_to_beat,
)
from nomorals.media.edit_engine.qa_measure import measure_beat_sync
from nomorals.media.edit_engine.timeline import Clip
from nomorals.media.videogen.comparison import probe_file
from nomorals.media_edit.videos import MediaEditError

REPO = Path(__file__).resolve().parent.parent
FIXTURES = REPO / "nomorals/media/videogen/comparison_fixtures"
MUSIC = FIXTURES / "t3-music.wav"
# Spectral-flux onsets of the T3 bed, minus the 0.012 s attack that
# no cut can land on (< min_segment_s from the start).
CUT_BEATS = [0.975, 1.974, 2.972, 3.971, 4.969]
DURATION = 6.0

NEEDS_FFMPEG = pytest.mark.skipif(
    os.system("ffmpeg -hide_banner -version > /dev/null 2>&1") != 0,
    reason="ffmpeg not installed")


def _write_wav(path: Path, *, freq: float = 440.0, seconds: float = 2.0,
               sr: int = 22050, amplitude: float = 0.5) -> Path:
    """Steady sine tone — no onsets by construction (the negative
    control for beat detection)."""
    frames = b"".join(
        struct.pack("<h", int(amplitude * 32767
                              * math.sin(2 * math.pi * freq * i / sr)))
        for i in range(int(seconds * sr)))
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sr)
        wav.writeframes(frames)
    return path


def _write_clicks(path: Path, *, times: list[float], seconds: float = 6.0,
                  sr: int = 22050) -> Path:
    """Short noise bursts at ``times`` — a grid with known onsets."""
    import random

    rng = random.Random(7)
    n = int(seconds * sr)
    samples = [0] * n
    for t in times:
        start = int(t * sr)
        for i in range(0, int(0.05 * sr)):
            if start + i < n:
                samples[start + i] = int(20000 * rng.uniform(-1, 1)
                                         * (1 - i / (0.05 * sr)))
    frames = b"".join(struct.pack("<h", s) for s in samples)
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sr)
        wav.writeframes(frames)
    return path


# ── grid measurement ──────────────────────────────────────────────────

def test_beat_grid_onsets_measured_from_music_bed():
    grid = beat_grid(MUSIC)
    assert len(grid) == 6, grid
    # ~1 s apart — the bed is a ~60 BPM melody.
    gaps = [b - a for a, b in zip(grid, grid[1:], strict=False)]
    assert all(0.9 <= g <= 1.05 for g in gaps), gaps
    assert grid[0] < 0.1  # first attack is at the very start


def test_beat_grid_envelope_is_the_coarse_grid():
    grid = beat_grid(MUSIC, method="envelope")
    assert grid == [0.5, 1.5, 2.4, 3.5, 4.4, 5.5], grid


def test_beat_grid_rejects_unknown_method():
    with pytest.raises(MediaEditError):
        beat_grid(MUSIC, method="aubio")


def test_beat_grid_empty_on_steady_tone_silence_and_missing(tmp_path):
    tone = _write_wav(tmp_path / "tone.wav")
    assert beat_grid(tone) == []
    assert beat_grid(tone, method="envelope") == []
    silent = _write_wav(tmp_path / "silent.wav", amplitude=0.0)
    assert beat_grid(silent) == []
    assert beat_grid(tmp_path / "no-such-file.wav") == []


def test_beat_grid_finds_known_click_grid(tmp_path):
    clicks = _write_clicks(tmp_path / "clicks.wav",
                           times=[0.5, 1.5, 2.5, 3.5, 4.5])
    grid = beat_grid(clicks)
    assert len(grid) == 5, grid
    for got, want in zip(grid, [0.5, 1.5, 2.5, 3.5, 4.5],
                            strict=True):
        assert abs(got - want) <= 0.05, (got, want)


# ── snapping ──────────────────────────────────────────────────────────

def test_snap_to_beat_snaps_inside_tolerance_and_not_outside():
    beats = [1.0, 2.0, 3.0]
    assert snap_to_beat(1.05, beats) == (1.0, True)
    assert snap_to_beat(1.15, beats) == (1.0, True)
    assert snap_to_beat(1.5, beats) == (1.5, False)
    assert snap_to_beat(2.5, beats, tolerance_s=0.4) == (2.5, False)
    assert snap_to_beat(1.0, []) == (1.0, False)


# ── planning ──────────────────────────────────────────────────────────

def test_plan_beat_cuts_keeps_beats_and_sums_to_duration_plus_folds():
    td = 0.15
    points = plan_beat_cuts(CUT_BEATS, duration_s=DURATION,
                            transition_duration_s=td)
    # Nominal boundary k sits k*td after its beat, so each dissolve
    # ends on its beat (see beat_cut module docstring).
    assert points[0] == 0.0
    assert points[-1] == pytest.approx(DURATION + 5 * td)
    for k, beat in enumerate(CUT_BEATS):
        assert points[1 + k] == pytest.approx(beat + k * td)
    segments = [b - a for a, b in zip(points, points[1:],
                                       strict=False)]
    assert len(segments) == 6
    assert all(d >= 0.5 for d in segments), segments
    assert sum(segments) == pytest.approx(DURATION + 5 * td)


def test_plan_beat_cuts_hard_cut_needs_no_shift():
    points = plan_beat_cuts(CUT_BEATS, duration_s=DURATION,
                            transition_duration_s=0.0)
    assert points == [0.0, 0.975, 1.974, 2.972, 3.971, 4.969, 6.0]
    assert sum(b - a for a, b in zip(points, points[1:],
                                       strict=False)) == pytest.approx(6.0)


def test_plan_beat_cuts_drops_beats_too_close_together():
    dense = [0.5, 0.6, 0.7, 1.5, 1.6, 2.5, 4.0, 5.5]
    points = plan_beat_cuts(dense, duration_s=DURATION,
                            transition_duration_s=0.0)
    kept = points[1:-1]
    assert kept == [0.5, 1.5, 2.5, 4.0, 5.5], kept
    assert all(b - a >= 0.5
               for a, b in zip([0.0] + kept, kept + [6.0],
                               strict=True))


def test_plan_beat_cuts_drops_beats_too_close_to_the_edges():
    points = plan_beat_cuts([0.05, 1.0, 2.0, 5.95], duration_s=DURATION,
                            transition_duration_s=0.0)
    assert points[1:-1] == [1.0, 2.0]


def test_plan_beat_cuts_every_takes_every_nth_beat():
    points = plan_beat_cuts(CUT_BEATS, duration_s=DURATION, every=2,
                            transition_duration_s=0.0)
    assert points[1:-1] == [0.975, 2.972, 4.969]


def test_plan_beat_cuts_max_segments_caps_and_unlimited_is_default():
    capped = plan_beat_cuts(CUT_BEATS, duration_s=DURATION,
                            max_segments=3, transition_duration_s=0.0)
    assert len(capped) - 1 == 3  # 3 segments
    assert capped[1:-1] == [0.975, 1.974]
    uncapped = plan_beat_cuts(CUT_BEATS, duration_s=DURATION,
                              max_segments=None,
                              transition_duration_s=0.0)
    assert len(uncapped) - 1 == 6
    with pytest.raises(MediaEditError):
        plan_beat_cuts(CUT_BEATS, duration_s=DURATION, max_segments=1)


def test_plan_beat_cuts_raises_without_usable_beats():
    with pytest.raises(MediaEditError):
        plan_beat_cuts([], duration_s=DURATION)
    with pytest.raises(MediaEditError):
        plan_beat_cuts([0.01], duration_s=DURATION)
    with pytest.raises(MediaEditError):
        plan_beat_cuts([5.99], duration_s=DURATION)
    with pytest.raises(MediaEditError):
        plan_beat_cuts(CUT_BEATS, duration_s=0)


def test_beat_cut_segments_round_robin_and_frame_exact():
    segments = beat_cut_segments(3, CUT_BEATS, duration_s=DURATION,
                                 transition_duration_s=0.15)
    assert [ci for ci, _ in segments] == [0, 1, 2, 0, 1, 2]
    # Frame-quantized: the plan total is the frame sum exactly, so
    # it lands within one frame of duration + n*td.
    assert sum(d for _, d in segments) == pytest.approx(6.0 + 5 * 0.15,
                                                       abs=1 / 30)
    assert all(d >= 0.5 for _, d in segments)
    with pytest.raises(MediaEditError):
        beat_cut_segments(0, CUT_BEATS, duration_s=DURATION)


# ── the rung end to end ───────────────────────────────────────────────

@NEEDS_FFMPEG
def test_cut_to_beats_renders_on_beats(tmp_path):
    clips = [Clip(path=str(FIXTURES / f"t3-clip-{c}.mp4"), duration=2.0)
             for c in ("a", "b", "c")]
    report = cut_to_beats(clips, MUSIC, duration_s=DURATION,
                          out=tmp_path / "beatcut.mp4",
                          transition="dissolve",
                          transition_duration_s=0.15,
                          fps=30, width=1080, height=1920)
    assert report["beat_grid_s"], report
    assert report["cut_beats_s"] == CUT_BEATS, report["cut_beats_s"]
    assert report["fallback"] is None
    assert report["transition"] == "dissolve"
    assert report["transition_duration_s"] == 0.15
    assert report["segments_plan"][0][0] == 0
    probe = probe_file(report["output"])
    assert (probe["width"], probe["height"]) == (1080, 1920)
    assert probe["fps"] == 30.0
    assert abs(probe["duration_s"] - 6.0) <= 0.1
    # The proof: the finished render measures as beat-synced through
    # the real QA measurer, with margin on both bars.
    sync = measure_beat_sync(report["output"], CUT_BEATS)
    assert sync["measured"] is True, sync
    assert sync["ok"] is True, sync
    assert sync["median_abs_offset_s"] <= 0.15, sync
    assert sync["matched_fraction"] >= 0.8, sync


@NEEDS_FFMPEG
def test_cut_to_beats_no_beats_raises_and_even_fallback_renders(tmp_path):
    tone = _write_wav(tmp_path / "tone.wav", seconds=6.0)
    clips = [Clip(path=str(FIXTURES / f"t3-clip-{c}.mp4"), duration=2.0)
             for c in ("a", "b", "c")]
    with pytest.raises(MediaEditError):
        cut_to_beats(clips, tone, duration_s=DURATION,
                     out=tmp_path / "nope.mp4")
    report = cut_to_beats(clips, tone, duration_s=DURATION,
                          out=tmp_path / "even.mp4",
                          on_no_beats="even",
                          transition="dissolve",
                          transition_duration_s=0.15,
                          fps=30, width=1080, height=1920)
    assert report["fallback"] == "even"
    assert report["beat_grid_s"] == [2.0, 4.0]  # one segment per clip
    probe = probe_file(report["output"])
    assert abs(probe["duration_s"] - 6.0) <= 0.1
    with pytest.raises(MediaEditError):
        cut_to_beats(clips, tone, duration_s=DURATION,
                     out=tmp_path / "nope2.mp4", on_no_beats="shrug")


@NEEDS_FFMPEG
def test_cut_to_beats_hard_cut_transition(tmp_path):
    clips = [Clip(path=str(FIXTURES / f"t3-clip-{c}.mp4"), duration=2.0)
             for c in ("a", "b", "c")]
    report = cut_to_beats(clips, MUSIC, duration_s=DURATION,
                          out=tmp_path / "hardcut.mp4",
                          transition="cut", fps=30,
                          width=1080, height=1920)
    assert report["transition"] == "cut"
    # A hard cut folds no time away, so the plan needs no td shift.
    assert report["transition_duration_s"] == 0.0
    assert report["cut_points_s"] == [0.0, 0.975, 1.974, 2.972, 3.971,
                                      4.969, 6.0]
    sync = measure_beat_sync(report["output"], CUT_BEATS)
    assert sync["ok"] is True, sync
    assert sync["median_abs_offset_s"] <= 0.05, sync
