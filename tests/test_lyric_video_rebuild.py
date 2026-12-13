"""Tests for the lyric-video rebuild (feat/lyric-video-rebuild).

The split into standalone departments, the renderer config, the
rework loop, the HyperFrames/Remotion backends, and the benchmark
harness.  Real renders use the generated sample song (no copyrighted
audio, original lyrics) — see
:mod:`nomorals.music.lyric_video.benchmark`.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from nomorals.music.lyric_video import (  # noqa: E402
    JobContext,
    LyricScript,
    QaDept,
    QAReport,
    TimedWord,
    build_lyric_video,
    lyric_video_max_rework,
    resolve_renderer,
)
from nomorals.music.lyric_video import benchmark as bench_mod  # noqa: E402
from nomorals.music.lyric_video import hyperframes as hf_mod  # noqa: E402
from nomorals.music.lyric_video import remotion as rem_mod  # noqa: E402
from nomorals.music.lyric_video.pipeline import LyricVideoPipeline  # noqa: E402

# ── helpers ──────────────────────────────────────────────────────────

def _sample(tmp_path):
    audio, lyrics = bench_mod.sample_song(str(tmp_path / "sample"))
    return audio, lyrics


def _job(tmp_path, **kw):
    audio, lyrics = _sample(tmp_path)
    job = JobContext(title="Morning Light", artist="Test Song",
                     audio_path=audio, lyrics_text=lyrics, **kw)
    return job, audio, lyrics


# ── the split: every department importable alone ─────────────────────

def test_departments_are_standalone_modules():
    from nomorals.music.lyric_video import common as common_mod
    from nomorals.music.lyric_video import config as cfg_mod
    from nomorals.music.lyric_video import html_canvas as html_mod
    from nomorals.music.lyric_video import lighting as lighting_mod
    from nomorals.music.lyric_video import lyrics as lyrics_mod
    from nomorals.music.lyric_video import performer as perf_mod
    from nomorals.music.lyric_video import pipeline as pipe_mod
    from nomorals.music.lyric_video import quality as qa_mod
    from nomorals.music.lyric_video import rendering as rend_mod
    from nomorals.music.lyric_video import shader as shader_mod
    from nomorals.music.lyric_video import timing as timing_mod
    from nomorals.music.lyric_video import typography as typo_mod

    assert lyrics_mod.LyricsDept is not None
    assert timing_mod.TimingDept is not None
    assert lighting_mod.LightingDept is not None
    assert shader_mod.ShaderDept is not None
    assert html_mod.HtmlCanvasDept is not None
    assert typo_mod.TypographyDept is not None
    assert perf_mod.PerformerDept is not None
    assert rend_mod.RenderingDept is not None
    assert qa_mod.QaDept is not None
    assert pipe_mod.LyricVideoPipeline is not None
    assert pipe_mod.build_lyric_video is not None
    assert cfg_mod.RENDERERS
    assert common_mod.QUALITY_TIERS["draft"] == (540, 960, 15.0, 26)


def test_old_import_path_still_works():
    import nomorals.music.lyric_video as lv

    for name in ("build_lyric_video", "LyricVideoPipeline", "LyricsDept",
                 "TimingDept", "LightingDept", "TypographyDept",
                 "PerformerDept", "ShaderDept", "HtmlCanvasDept",
                 "RenderingDept", "QaDept", "QAReport", "JobContext",
                 "LyricScript", "TimedWord", "QUALITY_TIERS"):
        assert hasattr(lv, name), name
    from nomorals.music import build_lyric_video as via_pkg

    assert via_pkg is lv.build_lyric_video


# ── renderer config ──────────────────────────────────────────────────

def test_resolve_renderer_explicit_env_auto(monkeypatch):
    assert resolve_renderer("fast") == "fast"
    assert resolve_renderer("hyperframes") == "hyperframes"
    assert resolve_renderer("remotion") == "remotion"
    assert resolve_renderer("nope") == "auto"  # unknown falls back
    monkeypatch.setenv("NM_LYRIC_VIDEO_RENDERER", "remotion")
    assert resolve_renderer("auto") == "remotion"
    assert resolve_renderer(None) == "remotion"
    assert resolve_renderer("fast") == "fast"  # explicit beats env
    monkeypatch.setenv("NM_LYRIC_VIDEO_RENDERER", "nope")
    assert resolve_renderer("auto") == "auto"


def test_resolve_renderer_strict_rejects_unknown(monkeypatch):
    from nomorals.music.lyric_video.config import resolve_renderer_strict

    assert resolve_renderer_strict("fast") == "fast"
    with pytest.raises(ValueError, match="unknown lyric-video renderer"):
        resolve_renderer_strict("nope")
    monkeypatch.setenv("NM_LYRIC_VIDEO_RENDERER", "nope")
    with pytest.raises(ValueError, match="NM_LYRIC_VIDEO_RENDERER"):
        resolve_renderer_strict("auto")


def test_lyric_video_max_rework_env(monkeypatch):
    monkeypatch.delenv("NM_LYRIC_VIDEO_MAX_REWORK", raising=False)
    assert lyric_video_max_rework() == 0  # unlimited default
    monkeypatch.setenv("NM_LYRIC_VIDEO_MAX_REWORK", "2")
    assert lyric_video_max_rework() == 2
    monkeypatch.setenv("NM_LYRIC_VIDEO_MAX_REWORK", "nonsense")
    assert lyric_video_max_rework() == 0


# ── typography: the repeated-word bug ────────────────────────────────

def test_typography_highlights_the_right_repeated_word():
    """Regression: words.index() highlighted the FIRST equal word.

    "the" appears twice; at the second "the" the active colour must
    actually be painted (with the bug, no word got the active style
    at all, because both occurrences indexed to the first one).
    """
    from PIL import Image

    from nomorals.music.lyric_video.typography import TypographyDept

    words = [TimedWord("the", 0.0, 0.5), TimedWord("cat", 0.5, 1.0),
             TimedWord("the", 1.0, 1.5), TimedWord("dog", 1.5, 2.0)]
    base = Image.new("RGB", (540, 960), (11, 0, 20))
    out = TypographyDept.draw_words(base, words, 1.2, 540, 960,
                                    preset="karaoke")
    import numpy as np

    arr = np.asarray(out).astype(int)
    # Active colour #ffd60a: high red+green, low blue.
    yellow = ((arr[:, :, 0] > 200) & (arr[:, :, 1] > 160)
              & (arr[:, :, 2] < 120))
    assert yellow.sum() > 20, "second 'the' got no active highlight"


# ── rework loop ──────────────────────────────────────────────────────

def test_rework_switches_renderer_on_qa_failure(tmp_path, monkeypatch):
    """Deliberate QA failure → rework runs → a different renderer
    delivers the finished video."""
    audio, lyrics = _sample(tmp_path)
    out = str(tmp_path / "rework.mp4")
    orig_check = QaDept.check
    calls = {"n": 0}

    def _fail_once(path, **kw):
        calls["n"] += 1
        if calls["n"] == 1:
            return QAReport(
                passed=False,
                checks={"has_video": True, "has_audio": True,
                        "resolution": (540, 960), "resolution_ok": False,
                        "duration": 6.0, "duration_ok": True,
                        "bytes": 1000, "size_ok": True,
                        "frames_vary": True, "passed": False},
                notes=["resolution (540, 960) != expected (540, 960) "
                       "(forced for the rework test)"],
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


def test_rework_adjusts_style_on_flat_frames(tmp_path, monkeypatch):
    audio, lyrics = _sample(tmp_path)
    out = str(tmp_path / "flat.mp4")
    orig_check = QaDept.check
    calls = {"n": 0}

    def _flat_once(path, **kw):
        calls["n"] += 1
        if calls["n"] == 1:
            return QAReport(
                passed=False,
                checks={"has_video": True, "has_audio": True,
                        "resolution": (540, 960), "resolution_ok": True,
                        "duration": 6.0, "duration_ok": True,
                        "bytes": 1000, "size_ok": True,
                        "frames_vary": False, "passed": False},
                notes=["sampled frames look flat/black (forced)"],
                rework="adjust-style")
        return orig_check(path, **kw)

    monkeypatch.setattr(QaDept, "check", staticmethod(_flat_once))
    path, record = build_lyric_video(
        audio, "Morning Light", "Test Song", out=out, quality="draft",
        lyrics_text=lyrics, backend="fast")
    assert calls["n"] == 2
    assert record["rework_history"] == ["adjust-style -> lighting sunset"]
    assert record["qa"]["passed"] is True
    assert os.path.isfile(path)


def test_failed_qa_is_never_delivered(tmp_path, monkeypatch):
    """QA fails every time: the build raises, the out path holds no
    finished video, and the failed render is renamed .qa-failed."""
    audio, lyrics = _sample(tmp_path)
    out = str(tmp_path / "doomed.mp4")

    def _always_fail(path, **kw):
        return QAReport(
            passed=False,
            checks={"has_video": True, "has_audio": True,
                    "resolution": (540, 960), "resolution_ok": True,
                    "duration": 6.0, "duration_ok": True,
                    "bytes": 1000, "size_ok": True,
                    "frames_vary": False, "passed": False},
            notes=["sampled frames look flat/black (forced)"],
            rework="adjust-style")

    monkeypatch.setattr(QaDept, "check", staticmethod(_always_fail))
    with pytest.raises(ValueError, match="not shipped"):
        build_lyric_video(audio, "Morning Light", "Test Song", out=out,
                          quality="draft", lyrics_text=lyrics,
                          backend="fast", max_rework=1)
    assert not os.path.isfile(out), "failed render delivered as finished"
    assert os.path.isfile(out + ".qa-failed")


def test_next_rework_exhausts_strategies():
    job = JobContext(title="T", quality="draft")
    tried: set[str] = set()
    seen: list[str] = []
    chosen = "fast"
    while True:
        report = QAReport(
            passed=False,
            checks={"size_ok": True, "frames_vary": False,
                    "resolution_ok": True, "duration_ok": True},
            notes=["flat"], rework="adjust-style")
        nxt = LyricVideoPipeline._next_rework(report, job, chosen, tried)
        if nxt is None:
            break
        chosen = LyricVideoPipeline._apply_rework(nxt, job, chosen,
                                                  tried, [])
        seen.append(nxt)
        assert len(seen) < 20, "rework loop does not terminate"
    # Style steps first, then every fallback renderer once.
    assert seen[0].startswith("adjust-style:lighting:")
    assert "other-backend:python" in seen
    assert "other-backend:remotion" in seen
    assert len(set(seen)) == len(seen)  # no strategy repeats


def test_apply_rework_lower_tier_drops_quality():
    job = JobContext(title="T", quality="standard")
    tried: set[str] = set()
    nxt = LyricVideoPipeline._next_rework(
        QAReport(passed=False, checks={"size_ok": False,
                                       "frames_vary": True},
                 notes=["oversize"], rework="lower-tier"),
        job, "fast", tried)
    assert nxt == "lower-tier:standard"
    chosen = LyricVideoPipeline._apply_rework(nxt, job, "fast", tried, [])
    assert job.quality == "draft" and chosen == "fast"


# ── HyperFrames backend ──────────────────────────────────────────────

def test_hyperframes_composition_is_self_contained(tmp_path):
    job, audio, lyrics = _job(tmp_path, quality="draft")
    script = LyricScript(title="Morning Light", artist="Test Song",
                         lines=lyrics.splitlines(),
                         words=[TimedWord("Hello", 0.0, 0.5),
                                TimedWord("world", 0.5, 1.0)],
                         timing="estimated", source="supplied")
    html_text = hf_mod.composition_html(job, script, duration_s=6.0)
    assert 'data-composition-id="lyric-video"' in html_text
    assert 'data-width="540"' in html_text and 'data-height="960"' in html_text
    assert "Hello" in html_text and "Morning Light" in html_text
    assert "<audio" in html_text and "data-duration=" in html_text
    assert "window.__timelines" in html_text
    # Self-contained: no external script (the comment names GSAP/CDN
    # only to say they are NOT used).
    assert "<script src=" not in html_text
    assert "cdn.jsdelivr" not in html_text
    assert "gsap.min.js" not in html_text
    assert "Date.now()" not in html_text and "Math.random()" not in html_text


def test_hyperframes_available_and_check(tmp_path):
    ok, reason = hf_mod.available()
    if not ok:
        pytest.skip(f"hyperframes not installed: {reason}")
    job, audio, lyrics = _job(tmp_path)
    script = LyricScript(title="Morning Light", artist="Test Song",
                         lines=lyrics.splitlines(),
                         words=[TimedWord("Hello", 0.0, 0.5),
                                TimedWord("world", 0.5, 1.0)],
                         timing="estimated", source="supplied")
    res = hf_mod.check(job, script, audio, duration_s=6.0)
    assert res["ok"], res.get("output", "")[-500:]


def test_hyperframes_render(tmp_path):
    ok, reason = hf_mod.available()
    if not ok:
        pytest.skip(f"hyperframes not installed: {reason}")
    audio, lyrics = _sample(tmp_path)
    out = str(tmp_path / "hf.mp4")
    path, record = build_lyric_video(
        audio, "Morning Light", "Test Song", out=out, quality="draft",
        lyrics_text=lyrics, backend="hyperframes")
    assert os.path.isfile(path) and os.path.getsize(path) > 1000
    assert record["backend"] == "hyperframes"
    assert record["qa"]["passed"] is True
    assert record["qa"]["has_audio"] and record["qa"]["has_video"]
    assert record["qa"]["resolution"] == (540, 960)


# ── Remotion backend ─────────────────────────────────────────────────

def test_remotion_props_for_song(tmp_path):
    job, audio, lyrics = _job(tmp_path)
    script = LyricScript(title="Morning Light", artist="Test Song",
                         lines=lyrics.splitlines(),
                         words=[TimedWord("Hello", 0.0, 0.5),
                                TimedWord("world", 0.5, 1.0)],
                         timing="estimated", source="supplied")
    props = rem_mod.props_for(job, script, duration_s=6.0)
    assert props["title"] == "Morning Light"
    assert props["lines"][0]["text"] == "Hello world"
    assert props["bg"] == "#0b0014" and props["accent"] == "#ff2e88"


def test_remotion_render(tmp_path):
    ok, reason = rem_mod.available()
    if not ok:
        pytest.skip(f"remotion not installed: {reason}")
    audio, lyrics = _sample(tmp_path)
    out = str(tmp_path / "rem.mp4")
    path, record = build_lyric_video(
        audio, "Morning Light", "Test Song", out=out, quality="draft",
        lyrics_text=lyrics, backend="remotion")
    assert os.path.isfile(path) and os.path.getsize(path) > 1000
    assert record["backend"] == "remotion"
    assert record["qa"]["passed"] is True
    assert record["qa"]["has_audio"] and record["qa"]["has_video"]
    assert record["qa"]["resolution"] == (540, 960)


# ── env renderer + benchmark harness ─────────────────────────────────

def test_env_renderer_drives_auto_backend(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_LYRIC_VIDEO_RENDERER", "fast")
    audio, lyrics = _sample(tmp_path)
    out = str(tmp_path / "env.mp4")
    path, record = build_lyric_video(
        audio, "Morning Light", "Test Song", out=out, quality="draft",
        lyrics_text=lyrics, backend="auto")
    assert record["backend"] == "fast"


def test_sample_song_is_generated_not_copyrighted(tmp_path):
    audio, lyrics = _sample(tmp_path)
    assert os.path.isfile(audio) and os.path.getsize(audio) > 1000
    assert len(lyrics.splitlines()) == 6
    assert "Morning Light" not in lyrics  # title is not in the lyrics
    assert bench_mod.SAMPLE_TITLE == "Morning Light"


def test_benchmark_harness_fast_renderer(tmp_path):
    audio, lyrics = _sample(tmp_path)
    report = bench_mod.run_benchmark(
        audio, str(tmp_path / "bench"), renderers=("fast",),
        quality="draft", lyrics_text=lyrics)
    assert report["conditions"]["resolution"] == [540, 960]
    assert report["conditions"]["fps"] == 15.0
    row = report["results"][0]
    assert row["renderer"] == "fast" and row["ok"] is True
    assert row["wall_s"] > 0 and row["per_second_s"] is not None
    assert row["qa"]["passed"] is True
    table = bench_mod.markdown_table(report)
    assert "| fast |" in table and "pass" in table


def test_benchmark_records_failed_renderer_honestly(tmp_path):
    audio, lyrics = _sample(tmp_path)
    report = bench_mod.run_benchmark(
        audio, str(tmp_path / "bench"), renderers=("nope",),
        quality="draft", lyrics_text=lyrics)
    row = report["results"][0]
    assert row["ok"] is False and "error" in row
    assert "FAILED" in bench_mod.markdown_table(report)
