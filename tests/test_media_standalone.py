"""Media standalone round: registry, caps, façade, lyric QA, revivals."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

MEDIA_DIR = Path(__file__).resolve().parent.parent / "nomorals" / "media"


def test_subpackages_match_disk():
    from nomorals.media.standalone import SUBPACKAGES

    on_disk = {d.name for d in MEDIA_DIR.iterdir()
               if d.is_dir() and not d.name.startswith((".", "_"))
               and ((d / "__init__.py").exists()
                    or (d / "Cargo.toml").exists())}
    assert set(SUBPACKAGES) == on_disk


def test_status_honest_shape():
    from nomorals.media.standalone import status

    report = status()
    assert report["engine_count"] == len(report["engines"]) >= 35
    assert report["backends_present"] or report["backends_missing"]
    for miss in report["backends_missing"]:
        assert miss["fix"]
    assert all(c["unlimited"] for c in report["caps"].values())


def test_facade_lazy_engine_and_star_import():
    import nomorals.media as media

    assert media.engine("typography").__name__ == "nomorals.media.typography"
    assert media.typography.__name__ == "nomorals.media.typography"
    assert "dj_long" in dir(media)
    ns: dict = {}
    exec("from nomorals.media import *", ns)  # dj_long __all__ bug
    with pytest.raises(Exception):
        media.engine("nope-not-an-engine")


def test_write_caps_unlimited_default_and_env(monkeypatch):
    from nomorals.media import caps

    ok, _ = caps.check_write_size(10**12, caps.MAX_AUDIO_WRITE_BYTES)
    assert ok  # legacy constant no longer imposes itself
    monkeypatch.setenv("NM_MEDIA_MAX_AUDIO_WRITE_BYTES", "1000")
    ok, reason = caps.check_write_size(2000, caps.MAX_AUDIO_WRITE_BYTES)
    assert not ok and "NM_MEDIA_MAX" in reason
    ok, _ = caps.check_write_size(500, caps.MAX_AUDIO_WRITE_BYTES)
    assert ok
    # explicit non-legacy cap still honoured
    ok, _ = caps.check_write_size(2000, 1000)
    assert not ok


def test_lyric_supplied_lyrics_and_synced_dict_bug():
    from nomorals.music.lyric_video import JobContext, LyricsDept

    job = JobContext(title="T", artist="A",
                     lyrics_text="[00:01.00] hello brave world\n"
                                 "[00:03.00] second line here")
    script = LyricsDept.resolve(job)
    assert script.source == "supplied"
    assert script.timing == "supplied-synced"
    assert [w.text for w in script.words][:3] == ["hello", "brave", "world"]
    assert script.words[0].start == pytest.approx(1.0, abs=0.2)


def test_lyric_qa_size_gate_actually_gates(monkeypatch, tmp_path):
    from nomorals.music.lyric_video import QaDept, lyric_video_max_bytes

    assert lyric_video_max_bytes() == 0  # unlimited default
    monkeypatch.setenv("NM_LYRIC_VIDEO_MAX_BYTES", "10")
    assert lyric_video_max_bytes() == 10
    fake = tmp_path / "x.mp4"
    fake.write_bytes(b"0" * 100)
    report = QaDept.check(str(fake), expected_size=(540, 960),
                          expected_duration=6.0)
    assert not report.passed
    assert report.checks.get("size_ok") is False


def test_upgrade_pipeline_refuses_fabrication():
    from nomorals.media.upgrade import run_pipeline

    with pytest.raises(ValueError, match="fabricate"):
        run_pipeline("a red car", rung="preview")


def test_scene_intel_tracking_degrades(monkeypatch, tmp_path):
    from nomorals.media import scene_intel
    from nomorals.media.scene_intel.segment import Segmentation

    monkeypatch.setattr(scene_intel, "segment_movie",
                        lambda src: Segmentation(source=str(src),
                                                 segments=[]))
    monkeypatch.setattr(scene_intel, "score_segments",
                        lambda src, bounds: [])
    def boom(src):
        raise RuntimeError("no tracking models")
    monkeypatch.setattr(scene_intel, "track_characters", boom)
    analysis = scene_intel.analyze_movie("x.mp4")
    assert analysis.tracking_available is False
    assert "no tracking models" in analysis.tracking_error


def test_highlight_status_honest():
    from nomorals.media.highlight_model import status

    st = status()
    assert st["scorer"] in ("heuristic", "learned-mlp")
    assert st["weights_present"] == (st["scorer"] == "learned-mlp")


def test_craft_tools_map():
    from nomorals.media.standalone import CRAFT_TOOLS

    assert CRAFT_TOOLS["layout"] == "designcraft"  # naming trap pinned
    assert CRAFT_TOOLS["design"] == "figcraft"


@pytest.mark.skipif(not os.environ.get("NM_MEDIA_PROBE_RENDER"),
                    reason="render probe opt-in (ffmpeg, seconds)")
def test_lyric_render_probe(tmp_path):
    import subprocess

    from nomorals.music.lyric_video import build_lyric_video

    audio = tmp_path / "song.wav"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                    "-i", "sine=frequency=440:duration=4",
                    str(audio)], check=True)
    out, rec = build_lyric_video(
        str(audio), "Probe", out=str(tmp_path / "v.mp4"),
        quality="draft", backend="fast",
        lyrics_text="[00:00.50] hello brave world\n[00:02.00] again")
    assert Path(out).stat().st_size > 0
    assert rec["qa"]["size_ok"] and rec["timings"]["render"] >= 0
