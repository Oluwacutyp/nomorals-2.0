"""Census #11: media_edit standalone — caps, status, smart-crop, avatar."""
import shutil
import subprocess
import wave

import pytest
from PIL import Image, ImageDraw

from nomorals.media_edit import limits
from nomorals.media_edit.images import (MediaEditError, edit_image,
                                       load_image, op_crop, smart_crop_info)
from nomorals.media_edit.standalone import media_edit_status, status_text
from nomorals.media_edit.studio import op_smart_crop

FFMPEG = shutil.which("ffmpeg")
needs_ffmpeg = pytest.mark.skipif(not FFMPEG, reason="ffmpeg missing")


def _subject_image():
    img = Image.new("RGB", (400, 200), (30, 30, 30))
    ImageDraw.Draw(img).ellipse([320, 60, 390, 130], fill=(255, 40, 40))
    return img


# ── caps: 0/unset = unlimited, env opts in ──────────────────────────

def test_limits_default_unlimited(monkeypatch):
    for var in ("NM_MEDIA_EDIT_MAX_VIDEO_BYTES",
                "NM_MEDIA_EDIT_MAX_IMAGE_BYTES",
                "NM_MEDIA_EDIT_FFMPEG_TIMEOUT_S"):
        monkeypatch.delenv(var, raising=False)
    assert limits.max_video_bytes() == 0
    assert limits.ffmpeg_timeout_s() == 0.0
    st = limits.limits_status()
    assert st["max_video_bytes"]["unlimited"] is True


def test_limits_env_opt_in_and_invalid(monkeypatch):
    monkeypatch.setenv("NM_MEDIA_EDIT_MAX_VIDEO_BYTES", "12345")
    assert limits.max_video_bytes() == 12345
    monkeypatch.setenv("NM_MEDIA_EDIT_MAX_VIDEO_BYTES", "0")
    assert limits.max_video_bytes() == 0  # explicit 0 = unlimited
    monkeypatch.setenv("NM_MEDIA_EDIT_MAX_VIDEO_BYTES", "banana")
    with pytest.raises(ValueError, match="NM_MEDIA_EDIT_MAX_VIDEO_BYTES"):
        limits.max_video_bytes()


def test_video_size_cap_only_when_owner_sets_it(tmp_path, monkeypatch):
    from nomorals.media_edit import cv_video, videos
    big = tmp_path / "big.mp4"
    big.write_bytes(b"\0" * 2048)
    monkeypatch.delenv("NM_MEDIA_EDIT_MAX_VIDEO_BYTES", raising=False)
    videos._check_size(big)      # no cap by default (was 500MB hard)
    cv_video._check_size(big)
    monkeypatch.setenv("NM_MEDIA_EDIT_MAX_VIDEO_BYTES", "1024")
    with pytest.raises(MediaEditError, match="owner-set"):
        videos._check_size(big)
    with pytest.raises(MediaEditError, match="owner-set"):
        cv_video._check_size(big)
    assert videos.MAX_VIDEO_BYTES == 0 and cv_video.MAX_VIDEO_BYTES == 0


def test_image_size_cap_only_when_owner_sets_it(tmp_path, monkeypatch):
    p = tmp_path / "x.png"
    _subject_image().save(p)
    monkeypatch.delenv("NM_MEDIA_EDIT_MAX_IMAGE_BYTES", raising=False)
    assert load_image(p).size == (400, 200)
    monkeypatch.setenv("NM_MEDIA_EDIT_MAX_IMAGE_BYTES", "10")
    with pytest.raises(MediaEditError, match="NM_MEDIA_EDIT_MAX_IMAGE_BYTES"):
        load_image(p)


def test_load_image_accepts_bytes_and_streams(monkeypatch):
    """Wave-27 queue root: the chat makers hand load_image a BytesIO
    of downloaded photo bytes; Path(BytesIO) raised TypeError, which
    removebg surfaced as "that file isn't an image" for every photo.
    Bytes and binary streams load exactly like paths, and the
    owner-set size cap binds them too."""
    import io

    buf = io.BytesIO()
    _subject_image().save(buf, "PNG")
    data = buf.getvalue()
    monkeypatch.delenv("NM_MEDIA_EDIT_MAX_IMAGE_BYTES", raising=False)
    assert load_image(data).size == (400, 200)
    assert load_image(bytearray(data)).size == (400, 200)
    assert load_image(io.BytesIO(data)).size == (400, 200)
    monkeypatch.setenv("NM_MEDIA_EDIT_MAX_IMAGE_BYTES", "10")
    with pytest.raises(MediaEditError, match="NM_MEDIA_EDIT_MAX_IMAGE_BYTES"):
        load_image(data)
    with pytest.raises(MediaEditError, match="NM_MEDIA_EDIT_MAX_IMAGE_BYTES"):
        load_image(io.BytesIO(data))
    monkeypatch.delenv("NM_MEDIA_EDIT_MAX_IMAGE_BYTES", raising=False)
    with pytest.raises(MediaEditError, match="could not load image"):
        load_image(b"not an image at all")
    with pytest.raises(MediaEditError, match="expected a path"):
        load_image(42)


def test_caption_grouping_configurable(monkeypatch):
    from nomorals.media_edit.captions import Word, _group_events
    words = [Word(i * 0.4, i * 0.4 + 0.3, f"w{i}") for i in range(9)]
    monkeypatch.delenv("NM_MEDIA_EDIT_CAPTION_MAX_WORDS", raising=False)
    monkeypatch.delenv("NM_MEDIA_EDIT_CAPTION_MAX_EVENT_S", raising=False)
    assert max(len(e) for e in _group_events(words)) <= 4
    monkeypatch.setenv("NM_MEDIA_EDIT_CAPTION_MAX_WORDS", "0")
    monkeypatch.setenv("NM_MEDIA_EDIT_CAPTION_MAX_EVENT_S", "0")
    assert len(_group_events(words)) == 1  # both rules disabled


def test_job_wait_and_list_no_hard_cap():
    from nomorals.media_edit.jobs import JobManager
    q = JobManager()
    assert q.list_jobs() == [] and q.list_jobs(limit=0) == []


# ── smart crop: edge | saliency | center ────────────────────────────

@pytest.mark.parametrize("mode", ["edge", "saliency", "center"])
def test_smart_crop_modes_find_subject(mode):
    img = _subject_image()
    info = smart_crop_info(img, 200, 200, mode)
    assert info["mode"] == mode and info["engine"]
    if mode in ("edge", "saliency"):
        assert info["box"][0] >= 150  # window covers right-side subject
    else:
        assert info["box"] == (100, 0, 300, 200)
    assert op_smart_crop(img, "1:1", mode=mode).size == (200, 200)
    assert op_crop(img, aspect="1:1", anchor="smart",
                   smart_mode=mode).size == (200, 200)


def test_smart_crop_env_default_and_bad_mode(monkeypatch):
    monkeypatch.setenv("NM_MEDIA_EDIT_SMART_CROP_MODE", "center")
    assert smart_crop_info(_subject_image(), 200, 200)["mode"] == "center"
    assert op_smart_crop(_subject_image(), "1:1").size == (200, 200)
    with pytest.raises((ValueError, MediaEditError)):
        op_smart_crop(_subject_image(), "1:1", mode="psychic")
    # thirds/faces still work; faces honestly falls back without a detector
    assert op_smart_crop(_subject_image(), "1:1", mode="thirds").size == (200, 200)
    assert op_smart_crop(_subject_image(), "1:1", mode="faces").size == (200, 200)


def test_real_image_op(tmp_path):
    src = tmp_path / "in.png"
    _subject_image().save(src)
    out = edit_image(src, [{"op": "crop", "aspect": "1:1",
                            "anchor": "smart", "smart_mode": "saliency"}],
                     out_dir=tmp_path / "edited")
    with Image.open(out["output"]) as img:
        assert img.size == (200, 200)
    assert out["bytes"] > 0


# ── standalone status + brain tool ──────────────────────────────────

def test_status_shape_and_honesty():
    st = media_edit_status()
    assert st["core"]["image"] is True  # Pillow present in test env
    for name, eng in st["engines"].items():
        assert "present" in eng
        if not eng["present"]:
            assert eng["fix"], name  # every missing engine names its fix
    assert st["smart_crop"]["saliency_engine"]
    backends = {b["name"]: b for b in st["avatar"]["backends"]}
    assert backends["echomimic"]["available"] is False
    assert backends["api"]["available"] is False
    assert "local" in backends
    assert st["limits"]["max_video_bytes"]["unlimited"] is True
    assert "media_edit" in status_text(st)


def test_brain_tool_registers():
    from nomorals.tools.media_edit_standalone import register
    tools = {}

    class FakeRegistry:
        context = None
        def register(self, name, description="", capability=None):
            def deco(fn):
                tools[name] = fn
                return fn
            return deco
    register(FakeRegistry())
    assert "media_edit_status" in tools
    result = tools["media_edit_status"]()
    assert "engines" in result and "limits" in result
    assert tools["media_edit_status"](format="text")["text"]


# ── real video op + local avatar (ffmpeg) ───────────────────────────

@needs_ffmpeg
def test_real_short_video_op(tmp_path):
    from nomorals.media_edit.videos import trim, video_probe
    src = tmp_path / "clip.mp4"
    subprocess.run([FFMPEG, "-hide_banner", "-y", "-f", "lavfi",
                    "-i", "testsrc=duration=2:size=160x120:rate=10",
                    "-pix_fmt", "yuv420p", str(src)],
                   check=True, capture_output=True)
    out = trim(src, 0, 1, out_dir=tmp_path / "edited")
    info = video_probe(out["output"])
    assert 0.5 < info["duration"] < 1.6
    assert info["width"] == 160


@needs_ffmpeg
def test_ffmpeg_timeout_env_enforced(tmp_path, monkeypatch):
    from nomorals.media_edit.videos import run_ffmpeg
    monkeypatch.setenv("NM_MEDIA_EDIT_FFMPEG_TIMEOUT_S", "0.2")
    with pytest.raises(MediaEditError, match="timed out"):
        run_ffmpeg(["-f", "lavfi", "-i",
                    "testsrc=duration=30:size=640x480:rate=30",
                    "-c:v", "libx264", str(tmp_path / "slow.mp4")])


@needs_ffmpeg
def test_avatar_local_backend_renders(tmp_path):
    from nomorals.media_edit.avatar import (avatar_backend_specs,
                                            list_backends, talking_head)
    photo = tmp_path / "face.png"
    _subject_image().save(photo)
    wav = tmp_path / "voice.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
        w.writeframes(b"\0\0" * 16000)  # 1s silence
    out = talking_head(photo, str(wav), backend="local",
                       workdir=tmp_path, out_path=tmp_path / "head.mp4")
    assert out.exists() and out.stat().st_size > 0
    out2 = talking_head(photo, str(wav), backend="auto",
                        workdir=tmp_path, out_path=tmp_path / "auto.mp4")
    assert out2.exists() and out2.stat().st_size > 0
    specs = avatar_backend_specs()
    assert specs["echomimic"]["status"] == "not_implemented"
    assert specs["echomimic"]["repo_url"]
    assert specs["api"]["env"]
    names = {b["name"] for b in list_backends()}
    assert {"latentsync", "wav2lip", "local", "echomimic", "api"} <= names
