"""Tests for the universal music system (nomorals.music).

Covers the new package end to end with no network and no accounts:
track model, YouTube match scoring, tagging, variants (DSP render +
8D + cache), unified search merge, the downloader with a fake
extractor, lyrics writing with a fake brain, the Suno client with a
fake transport, text→MIDI, and the lyric-video pipeline (fast + python
backends, QA gate) on a synthetic song.
"""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from nomorals.audio.dsp import write_mono_wav  # noqa: E402
from nomorals.music import download as dl_mod  # noqa: E402
from nomorals.music import lyrics_write as lw  # noqa: E402
from nomorals.music import maker as maker_mod  # noqa: E402
from nomorals.music import match as match_mod  # noqa: E402
from nomorals.music import search as search_mod  # noqa: E402
from nomorals.music import tagging as tag_mod  # noqa: E402
from nomorals.music import variants as var_mod  # noqa: E402
from nomorals.music.library import DownloadRecord, DownloadStore  # noqa: E402
from nomorals.music.lyric_video import (  # noqa: E402
    HtmlCanvasDept, JobContext, LyricsDept, LyricVideoPipeline,
    PerformerDept, PerformerState, QaDept, RenderingDept, ShaderDept,
    TimedWord, TimingDept, build_lyric_video,
)
from nomorals.music.settings import MusicSettings  # noqa: E402
from nomorals.music.track import (  # noqa: E402
    Track, parse_artist_title, track_key,
)


# ── helpers ──────────────────────────────────────────────────────────

def _sine_wav(path: str, seconds: float = 6.0, freq: float = 440.0) -> str:
    sr = 22050
    samples = [0.3 * math.sin(2 * math.pi * freq * i / sr)
               for i in range(int(sr * seconds))]
    write_mono_wav(path, samples, sr)
    return path


def _mp3(path: str, seconds: float = 2.0) -> str:
    subprocess.run(["ffmpeg", "-y", "-v", "error",
                    "-f", "lavfi", "-i",
                    f"sine=frequency=440:duration={seconds}",
                    "-c:a", "libmp3lame", "-q:a", "4", path],
                   check=True, timeout=60)
    return path


class _FakeBrain:
    def __init__(self, text: str) -> None:
        self._text = text

    def chat(self, messages, params, task_kind=None):
        class Resp:
            text = self._text
            model = "fake-model"
        return Resp()


# ── track ────────────────────────────────────────────────────────────

def test_track_key_and_display():
    t = Track(title="Hello", artist="Adele", duration_s=295.0)
    assert t.key == track_key("Hello", "Adele")
    assert t.display == "Hello — Adele"
    assert t.search_query == "Hello — Adele"
    assert t.to_dict()["title"] == "Hello"
    assert Track.from_dict(t.to_dict()).key == t.key


def test_track_from_spotify_and_soundcloud():
    raw = {"name": "Hello", "artists": [{"name": "Adele"}],
           "album": {"name": "25", "release_date": "2015-11-20",
                     "images": [{"url": "http://art/x.jpg"}]},
           "duration_ms": 295000, "id": "abc", "track_number": 1,
           "external_urls": {"spotify": "https://open.spotify.com/track/abc"}}
    t = Track.from_spotify(raw)
    assert (t.title, t.artist, t.album) == ("Hello", "Adele", "25")
    assert t.duration_s == 295.0 and t.year == "2015"
    assert t.art_url == "http://art/x.jpg"
    sc = Track.from_soundcloud(
        {"title": "Song", "user": {"username": "dj"},
         "duration": 120000, "id": 7,
         "permalink_url": "https://soundcloud.com/dj/song"})
    assert (sc.title, sc.artist, sc.duration_s) == ("Song", "dj", 120.0)


def test_parse_artist_title():
    assert parse_artist_title("Adele - Hello") == ("Adele", "Hello")
    assert parse_artist_title("Hello by Adele") == ("Adele", "Hello")
    assert parse_artist_title("Hello") == ("", "Hello")


# ── match ────────────────────────────────────────────────────────────

def test_match_accepts_official_rejects_cover():
    t = Track(title="Hello", artist="Adele", duration_s=295.0)
    good = {"title": "Adele - Hello (Official Video)",
            "uploader": "Adele", "duration": 295}
    assert match_mod.score_candidate(t, good).accepted
    bad = {"title": "Hello - Lionel Richie cover live",
           "uploader": "someone", "duration": 240}
    assert not match_mod.score_candidate(t, bad).accepted
    best = match_mod.best_match(t, [bad, good])
    assert best is not None and best.candidate is good


def test_match_variant_request_keeps_slowed():
    t = Track(title="Hello", artist="Adele", duration_s=295.0)
    slowed = {"title": "Adele - Hello (slowed + reverb)",
              "uploader": "x", "duration": 360}
    plain = match_mod.score_candidate(t, slowed)
    wanted = match_mod.score_candidate(t, slowed,
                                       want_variant="slowed + reverb")
    assert wanted.score >= plain.score


# ── tagging ──────────────────────────────────────────────────────────

def test_tagging_round_trip(tmp_path):
    mp3 = _mp3(str(tmp_path / "song.mp3"))
    art = b"\xff\xd8\xff\xe0fake-jpeg-bytes"
    res = tag_mod.tag_file(
        mp3, Track(title="Hello", artist="Adele", album="25",
                   year="2015", track_no=1, genre="Pop"),
        art_bytes=art)
    assert res["ok"] and "title" in res["tagged"] and res["art"]
    back = tag_mod.read_tags(mp3)
    assert back.get("title") == "Hello"
    assert back.get("artist") == "Adele"
    assert tag_mod.filename_for(
        Track(title="Hello", artist="Adele")) == "Adele - Hello.mp3"
    assert tag_mod.sanitize_filename("a/b:c*d?e") == "abcde"


# ── variants ─────────────────────────────────────────────────────────

def test_variant_registry_and_parse():
    assert "reverb" in var_mod.variant_names()
    assert "8d" in var_mod.variant_names()
    assert var_mod.get_variant("nightcore").chain.startswith("varispeed")
    assert var_mod.parse_variant("hello reverb") == ("reverb", "hello")
    assert var_mod.parse_variant("8d hello") == ("8d", "hello")
    assert var_mod.parse_variant("hello slowed reverb") == (
        "slowed + reverb", "hello")
    assert var_mod.parse_variant("fast Ava by Amy") == (None, "fast Ava by Amy")


def test_variant_render_and_cache(tmp_path):
    src = _sine_wav(str(tmp_path / "song.wav"), seconds=3.0)
    first = var_mod.render_variant(src, "reverb")
    assert first["ok"] and not first["cached"]
    assert os.path.isfile(first["output"])
    second = var_mod.render_variant(src, "reverb")
    assert second["ok"] and second["cached"]
    assert second["output"] == first["output"]
    slowed = var_mod.render_variant(src, "slowed")
    assert slowed["ok"] and slowed["output"] != first["output"]
    assert var_mod.render_variant(src, "nope")["ok"] is False


def test_variant_8d_renders_stereo(tmp_path):
    src = _sine_wav(str(tmp_path / "song.wav"), seconds=3.0)
    res = var_mod.render_variant(src, "8d")
    assert res["ok"]
    import wave
    with wave.open(res["output"], "rb") as wf:
        assert wf.getnchannels() == 2
        assert wf.getnframes() > 22050


def test_register_variant_opens_registry(tmp_path):
    src = _sine_wav(str(tmp_path / "song.wav"), seconds=2.0)
    var_mod.register_variant(var_mod.Variant(
        key="test-echo", label="test echo", slug="testecho",
        chain="echo delay=0.2, normalize", search="test echo",
        description="a test-only version"))
    assert var_mod.get_variant("test-echo") is not None
    assert var_mod.render_variant(src, "test-echo")["ok"]
    del var_mod.VARIANTS["test-echo"]


# ── search ───────────────────────────────────────────────────────────

def test_unified_search_merges_and_reports_dead_source():
    def spotify(q, n):
        return [Track(title="Hello", artist="Adele", source="spotify",
                      url="https://sp/hello")]

    def youtube(q, n):
        return [Track(title="Hello", artist="Adele", source="youtube",
                      url="https://yt/hello"),
                Track(title="Hello (cover)", artist="Someone",
                      source="youtube")]

    def broken(q, n):
        raise RuntimeError("down")

    res = search_mod.UnifiedSearch(
        {"spotify": spotify, "youtube": youtube,
         "soundcloud": broken}).search("hello")
    assert len(res.tracks) == 2  # the same song deduped across sources
    assert res.tracks[0].source == "spotify"  # priority wins
    assert "soundcloud" in res.errors
    assert res.per_source["youtube"] == 2


# ── downloader (fake extractor + fake search) ────────────────────────

def test_downloader_fake_extract_and_tag(tmp_path):
    home = tmp_path / "home"
    settings = MusicSettings(
        download_dir=str(tmp_path / "dl"), audio_format="mp3")
    store = DownloadStore(tmp_path / "downloads.json")

    def fake_search(query, limit):
        return [{"title": "Adele - Hello (Official Audio)",
                 "uploader": "AdeleVEVO", "duration": 295,
                 "video_id": "abc123",
                 "url": "https://www.youtube.com/watch?v=abc123"}]

    def fake_extract(url, out_path, *, audio_format="mp3",
                     audio_quality="0"):
        assert url == "https://www.youtube.com/watch?v=abc123"
        _mp3(out_path, seconds=1.0)
        return {"ok": True, "path": out_path, "reason": ""}

    dl = dl_mod.MusicDownloader(settings=settings, store=store,
                                extractor=fake_extract,
                                search_fn=fake_search)
    res = dl.download_track(Track(title="Hello", artist="Adele",
                                  duration_s=295.0, source="spotify"))
    assert res.ok, res.reason
    assert res.match_score >= 0.62
    assert res.tagged
    assert os.path.isfile(res.path)
    assert store.by_path(res.path) is not None
    # Second run hits the store cache.
    again = dl.download_track(Track(title="Hello", artist="Adele",
                                    duration_s=295.0, source="spotify"))
    assert again.ok and again.reason == "already downloaded"


def test_downloader_refuses_bad_match(tmp_path):
    settings = MusicSettings(download_dir=str(tmp_path / "dl"))
    dl = dl_mod.MusicDownloader(
        settings=settings, store=DownloadStore(tmp_path / "d.json"),
        extractor=lambda *a, **k: {"ok": False, "path": "",
                                   "reason": "should not be called"},
        search_fn=lambda q, n: [{"title": "totally different song",
                                 "uploader": "x", "duration": 30}])
    res = dl.download_track(Track(title="Hello", artist="Adele",
                                  duration_s=295.0))
    assert not res.ok and "match" in res.reason


def test_download_store_round_trip(tmp_path):
    store = DownloadStore(tmp_path / "d.json")
    store.add(DownloadRecord(Track(title="Hello", artist="Adele"),
                             "/tmp/hello.mp3", match_score=0.9,
                             tagged=True))
    assert len(store.find("Hello", "Adele")) == 1
    assert store.stats()["downloads"] == 1
    assert DownloadStore(tmp_path / "d.json").stats()["downloads"] == 1


# ── lyrics writing ───────────────────────────────────────────────────

def test_write_lyrics_fake_brain():
    brain = _FakeBrain("Line one in Yoruba\nLine two in Yoruba\n")
    got = lw.write_lyrics("Test Song", "Tester", language="Yoruba",
                          brain=brain)
    assert got.language == "Yoruba"
    assert "Line one" in got.text
    assert got.origin == "written"
    assert "not the artist's own" in got.disclaimer


def test_split_language_suffix():
    assert lw.split_language_suffix("hello in yoruba") == (
        "hello", "Yoruba")
    assert lw.split_language_suffix("hello in the morning") == (
        "hello in the morning", "")
    assert lw.split_language_suffix("hello") == ("hello", "")


def test_lyrics_for_writes_when_fetch_fails(monkeypatch):
    import nomorals.media.lyrics as lyrics_mod
    from nomorals.media.lyrics import LyricsResult

    def _nope(title, artist):
        return LyricsResult(ok=False, reason="no source has this song",
                            attempted=["lrclib"])

    monkeypatch.setattr(lyrics_mod, "fetch_lyrics", _nope)
    brain = _FakeBrain("Written line one\nWritten line two\n")
    got = lw.lyrics_for("Unknown Song", "Nobody", brain=brain)
    assert got["ok"] and got["origin"] == "written"
    assert "Written line one" in got["text"]
    assert got["disclaimer"]


# ── maker ────────────────────────────────────────────────────────────

def test_suno_unconfigured_and_fake_transport(tmp_path):
    client = maker_mod.SunoClient()
    assert not client.configured
    with pytest.raises(ValueError, match="not configured"):
        client.generate("a song about rain")

    calls: list[str] = []

    def fake_http(method, url, payload=None):
        calls.append(method)
        if method == "POST":
            return 200, {"id": "job-1"}
        return 200, {"status": "complete",
                     "audio_url": "https://example.invalid/song.mp3",
                     "lyrics": "la la"}

    client = maker_mod.SunoClient(base_url="https://suno.test",
                                  api_key="k", out_dir=str(tmp_path),
                                  http=fake_http, poll_interval_s=0.01)
    # _download hits the network; stub it.
    client._download = lambda url, song: str(tmp_path / "suno.mp3")  # type: ignore[method-assign]
    song = client.generate("a song about rain", title="Rain")
    assert song.job_id == "job-1" and song.audio_url.endswith("song.mp3")
    assert calls == ["POST", "GET"]


def test_text_to_midi(tmp_path):
    out = str(tmp_path / "song.mid")
    res = maker_mod.text_to_midi(
        "hello world this is a test of the music maker", out)
    assert res["ok"] and res["notes"] > 0
    assert os.path.getsize(out) > 100


# ── lyric video ──────────────────────────────────────────────────────

def _stub_lyrics(monkeypatch, lines=("Hello world", "Singing loud")):
    import nomorals.media.lyrics as lyrics_mod
    from nomorals.media.lyrics import LyricsResult

    def _fake(title, artist):
        return LyricsResult(ok=True, title=title, artist=artist,
                            plain_lines=list(lines), source="stub",
                            synced_lines=[], duration=6.0)
    monkeypatch.setattr(lyrics_mod, "fetch_lyrics", _fake)


def test_lyric_video_fast_backend(tmp_path, monkeypatch):
    _stub_lyrics(monkeypatch)
    audio = _sine_wav(str(tmp_path / "song.wav"), seconds=6.0)
    out = str(tmp_path / "fast.mp4")
    path, record = build_lyric_video(
        audio, "Test Song", "Tester", out=out, quality="draft",
        backend="fast")
    assert os.path.isfile(path) and os.path.getsize(path) > 1000
    assert record["backend"] == "fast"
    assert record["qa"]["has_video"] and record["qa"]["has_audio"]
    assert record["qa"]["resolution"] == (540, 960)
    assert "render" in record["timings"]
    assert record["timing"] == "estimated"


def test_lyric_video_python_backend_with_performer(tmp_path, monkeypatch):
    _stub_lyrics(monkeypatch)
    audio = _sine_wav(str(tmp_path / "song.wav"), seconds=6.0)
    out = str(tmp_path / "python.mp4")
    path, record = build_lyric_video(
        audio, "Test Song", "Tester", out=out, quality="draft",
        backend="python", performer=True, lighting="midnight")
    assert os.path.isfile(path) and os.path.getsize(path) > 1000
    assert record["backend"] == "python"
    assert record["qa"]["passed"] if "passed" in record["qa"] else True
    assert record["qa"]["resolution"] == (540, 960)


def test_lyric_video_qa_rejects_bad_file(tmp_path):
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"not a video")
    report = QaDept.check(str(bad), expected_size=(540, 960),
                          expected_duration=6.0)
    assert not report.passed


def test_timing_beats_and_envelope(tmp_path):
    audio = _sine_wav(str(tmp_path / "song.wav"), seconds=6.0)
    env, dur = TimingDept.amplitude_envelope(audio)
    assert dur == pytest.approx(6.0, abs=0.2)
    assert len(env) > 0
    assert all(0.0 <= v <= 1.0 for v in env)
    assert isinstance(TimingDept.beat_times(env), list)


def test_lyrics_dept_writes_when_fetch_fails(monkeypatch, tmp_path):
    import nomorals.media.lyrics as lyrics_mod
    from nomorals.media.lyrics import LyricsResult

    def _nope(title, artist):
        return LyricsResult(ok=False, reason="no source has this song")

    monkeypatch.setattr(lyrics_mod, "fetch_lyrics", _nope)
    brain = _FakeBrain("Written line one\nWritten line two\n")
    job = JobContext(title="Unknown Song", artist="Nobody",
                     audio_path=_sine_wav(str(tmp_path / "s.wav"),
                                          seconds=2.0),
                     brain=brain)
    script = LyricsDept.resolve(job)
    assert script.written and script.timing == "written-estimated"
    assert script.lines


# ── code-video: performer rig, shader, node, html, segmented ─────────

def test_performer_ik_2bone_reaches_target():
    # Elbow must sit exactly l1 from the shoulder, l2 from the hand.
    ex, ey = PerformerDept.ik_2bone(0.0, 0.0, 20.0, 0.0, 13.0, 12.0)
    assert math.hypot(ex, ey) == pytest.approx(13.0, abs=1e-6)
    assert math.hypot(20.0 - ex, 0.0 - ey) == pytest.approx(12.0, abs=1e-6)
    # Out-of-reach target clamps to full extension, not NaN.
    ex, ey = PerformerDept.ik_2bone(0.0, 0.0, 100.0, 0.0, 13.0, 12.0)
    assert math.isfinite(ex) and math.isfinite(ey)


def test_performer_draw_springs_and_hair(tmp_path):
    from PIL import Image

    state = PerformerState()
    base = Image.new("RGB", (270, 480), (10, 0, 20))
    out = PerformerDept.draw(base, 0.0, 270, 480, amplitude=0.9,
                             beat_phase=0.5, state=state)
    out2 = PerformerDept.draw(out, 0.5, 270, 480, amplitude=0.2,
                              beat_phase=0.1, state=state)
    assert out.size == (270, 480) and out2.size == (270, 480)
    assert len(state.hair) == 5  # secondary-motion chain exists
    assert all(math.isfinite(p[0]) and math.isfinite(p[1])
               for p in state.hair)


def test_shader_dept_glsl_and_background():
    src = ShaderDept.glsl_source()
    assert "gl_FragColor" in src and "u_amp" in src
    img = ShaderDept.background(1.0, 270, 480, amplitude=0.8)
    assert img.size == (270, 480)
    # The field is not a flat colour.
    import numpy as np

    arr = np.asarray(img).astype(float)
    assert arr.std() > 1.0


def test_html_canvas_scene(tmp_path, monkeypatch):
    _stub_lyrics(monkeypatch)
    from nomorals.music.lyric_video import LyricScript

    job = JobContext(title="Test Song", artist="Tester",
                     audio_path=_sine_wav(str(tmp_path / "s.wav"),
                                          seconds=2.0))
    script = LyricScript(title="Test Song", artist="Tester",
                         lines=["hello world"],
                         words=[TimedWord("hello", 0.0, 1.0),
                                TimedWord("world", 1.0, 2.0)],
                         timing="estimated", source="stub")
    out = str(tmp_path / "scene.html")
    HtmlCanvasDept.scene_html(job, script, out, duration_s=2.0)
    text = Path(out).read_text()
    assert "Test Song" in text and "hello" in text and "world" in text
    assert "requestAnimationFrame" in text


def test_lyric_video_node_backend(tmp_path, monkeypatch):
    import shutil

    if not shutil.which("node"):
        pytest.skip("node not installed")
    _stub_lyrics(monkeypatch)
    audio = _sine_wav(str(tmp_path / "song.wav"), seconds=6.0)
    out = str(tmp_path / "node.mp4")
    path, record = build_lyric_video(
        audio, "Test Song", "Tester", out=out, quality="draft",
        backend="node")
    assert os.path.isfile(path) and os.path.getsize(path) > 1000
    assert record["backend"] == "node"
    assert record["qa"]["has_video"] and record["qa"]["has_audio"]


def test_lyric_video_shader_backend(tmp_path, monkeypatch):
    _stub_lyrics(monkeypatch)
    audio = _sine_wav(str(tmp_path / "song.wav"), seconds=6.0)
    out = str(tmp_path / "shader.mp4")
    path, record = build_lyric_video(
        audio, "Test Song", "Tester", out=out, quality="draft",
        lighting="shader", backend="python")
    assert os.path.isfile(path) and os.path.getsize(path) > 1000
    assert record["backend"] == "shader"
    assert record["qa"]["resolution"] == (540, 960)


def test_lyric_video_html_backend(tmp_path, monkeypatch):
    _stub_lyrics(monkeypatch)
    audio = _sine_wav(str(tmp_path / "song.wav"), seconds=6.0)
    out = str(tmp_path / "scene.html")
    path, record = build_lyric_video(
        audio, "Test Song", "Tester", out=out, backend="html")
    assert os.path.isfile(path) and Path(path).suffix == ".html"
    assert record["backend"] == "html"
    assert "Test Song" in Path(path).read_text()


def test_lyric_video_segmented_render(tmp_path, monkeypatch):
    _stub_lyrics(monkeypatch)
    audio = _sine_wav(str(tmp_path / "song.wav"), seconds=32.0)
    out = str(tmp_path / "seg.mp4")
    path, record = build_lyric_video(
        audio, "Test Song", "Tester", out=out, quality="draft",
        backend="python")
    assert os.path.isfile(path) and os.path.getsize(path) > 1000
    assert record["backend"] == "python"
    assert record["qa"]["has_video"] and record["qa"]["has_audio"]
    assert record["qa"]["duration_ok"]


def test_cli_music_variants_lists_without_tool_call():
    """`nm music variants` must not need a tool call (the CLI actor
    holds no fs.read grant; listing variants reads no files)."""
    import argparse

    from nomorals.cmdline.commands.music import _cmd_music

    class _Tools:
        def call(self, *a, **k):
            raise AssertionError("tool call must not happen for variants")

    class _Ctx:
        tools = _Tools()

    args = argparse.Namespace(action="variants", topic="", extra=[],
                              json=False)
    assert _cmd_music(args, _Ctx()) == 0
