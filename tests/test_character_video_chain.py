"""Human-character video chain — the model path.

Failing-first: on a tree without nomorals/media/directed/
character_chain.py this file fails at collection (one
ModuleNotFoundError). On the lane tree it runs green; the real
Wav2Lip render test runs only when the backend is actually
provisioned and skips honestly otherwise.

The chain calls below pin realism="none": these are the CPU-path
tests. The realism rung (free-GPU Space) has its own file,
test_gapfix_human_realism.py, where its success and refusal paths
are stubbed; pinning it off here keeps this battery offline-fast
instead of burning a Space call (and its quota) per test.
"""

from __future__ import annotations

import math
import os
import struct
import subprocess
import wave

import pytest

from nomorals.media.directed import character_chain as cc
from nomorals.media.directed.lipsync import LipSyncResult, wav2lip_status
from nomorals.voice.tts import UniversalTTS, available_backends

FACE_VIDEO = "tests/fixtures/facemesh/face-video.mp4"

# The face in the fixture video, as a still the chain can animate.
SCRIPT = ("Hello, I'm Ana. Devon built me to speak, not just to pose — "
          "every word you hear is my own voice, and every move of my "
          "mouth follows it.")


def _tone_wav(path: str, seconds: float = 2.0,
              freq: float = 220.0) -> str:
    rate = 16000
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        for i in range(int(rate * seconds)):
            t = i / rate
            # a voiced tone with a slow wobble, so lip motion is
            # visible in the render (not silence).
            amp = 0.5 * (0.7 + 0.3 * math.sin(2 * math.pi * 3 * t))
            v = int(32767 * amp * math.sin(2 * math.pi * freq * t))
            w.writeframes(struct.pack("<h", v))
    return path


def _frame_png(tmp_path, out_name: str = "face.png") -> str:
    out = str(tmp_path / out_name)
    proc = subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", FACE_VIDEO,
         "-vf", "select=eq(n\\,30)", "-frames:v", "1", out],
        capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, proc.stderr
    assert os.path.isfile(out)
    return out


def _tts_fn(tmp_path, seconds: float = 2.0):
    def speak(text: str, out_path: str) -> dict:
        _tone_wav(out_path, seconds=seconds)
        return {"ok": True, "path": out_path, "backend": "tone-stub"}
    return speak


def _stub_lip_sync(tmp_path):
    def fake(video: str, audio: str, *, face_box=None, prefer="auto",
             workdir=None, **_kw):
        out = str(tmp_path / "lipsync.mp4")
        # the talking head is the face video, muxed with the audio.
        proc = subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", video, "-i", audio,
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
             "-shortest", out],
            capture_output=True, text=True, timeout=600)
        assert proc.returncode == 0, proc.stderr
        return LipSyncResult(path=out, backend="stub",
                             note="stub lip sync for tests")
    return fake


def test_resolve_character_dict():
    spec = cc.resolve_character({
        "name": "Ana", "voice_name": "ana", "rvc_model": "ana-rvc",
        "face_ref": "/tmp/face.png", "persona": "warm host"})
    assert spec["name"] == "Ana"
    assert spec["voice_name"] == "ana"
    assert spec["rvc_model"] == "ana-rvc"
    assert spec["face_ref"] == "/tmp/face.png"


def test_resolve_character_object():
    from nomorals.characters.character import Character
    ch = Character(name="Ana", voice_name="ana",
                   face_ref="/tmp/face.png")
    spec = cc.resolve_character(ch)
    assert spec["name"] == "Ana"
    assert spec["voice_name"] == "ana"
    assert spec["face_ref"] == "/tmp/face.png"


def test_resolve_character_unknown_name():
    with pytest.raises(ValueError, match="no character named"):
        cc.resolve_character("definitely-not-a-character-xyz")


def test_chain_needs_script_and_face(tmp_path):
    face = _frame_png(tmp_path)
    with pytest.raises(ValueError, match="needs a script"):
        cc.character_video({"name": "Ana", "face_ref": face}, "",
                           tts_fn=_tts_fn(tmp_path))
    with pytest.raises(ValueError, match="needs a face"):
        cc.character_video({"name": "Ana"}, "hello",
                           tts_fn=_tts_fn(tmp_path))


def test_chain_stubbed_talking_head_photo(tmp_path, monkeypatch):
    """Photo + tone voice -> a real MP4, diffusion honestly refused."""
    face = _frame_png(tmp_path)
    monkeypatch.setattr(cc, "lip_sync", _stub_lip_sync(tmp_path))
    res = cc.character_video(
        {"name": "Ana", "face_ref": face}, "hello there",
        diffusion="auto", realism="none", tts_fn=_tts_fn(tmp_path),
        workdir=str(tmp_path / "wd"),
        out_path=str(tmp_path / "out.mp4"))
    assert os.path.isfile(res.path)
    assert res.lipsync_backend == "stub"
    assert res.voice_backend == "tone-stub"
    assert res.diffusion_backend == ""
    # no GPU on this box: the refusal is recorded, not hidden.
    assert res.diffusion_refused, "diffusion must refuse honestly " \
        "when no backend is available"
    assert "wan" in res.diffusion_refused.lower()
    assert res.meta["narration"]["status"] == "spoken"
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "stream=codec_type,codec_name,width,height",
         "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1", res.path],
        capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0
    assert "video" in proc.stdout and "audio" in proc.stdout
    assert "h264" in proc.stdout


def test_chain_diffusion_none_skips_clip(tmp_path, monkeypatch):
    face = _frame_png(tmp_path)
    monkeypatch.setattr(cc, "lip_sync", _stub_lip_sync(tmp_path))
    res = cc.character_video(
        {"name": "Ana", "face_ref": face}, "hello there",
        diffusion="none", realism="none", tts_fn=_tts_fn(tmp_path),
        workdir=str(tmp_path / "wd2"),
        out_path=str(tmp_path / "out2.mp4"))
    assert os.path.isfile(res.path)
    assert res.diffusion_backend == ""
    assert res.diffusion_refused == ""


def test_chain_video_face_used_directly(tmp_path, monkeypatch):
    monkeypatch.setattr(cc, "lip_sync", _stub_lip_sync(tmp_path))
    res = cc.character_video(
        {"name": "Ana", "face_ref": FACE_VIDEO}, "hello there",
        diffusion="none", realism="none", tts_fn=_tts_fn(tmp_path),
        workdir=str(tmp_path / "wd3"),
        out_path=str(tmp_path / "out3.mp4"))
    assert os.path.isfile(res.path)


def test_chain_rvc_unavailable_falls_back(tmp_path, monkeypatch):
    """An RVC model the bridge cannot run must not kill the voice."""
    face = _frame_png(tmp_path)
    monkeypatch.setattr(cc, "lip_sync", _stub_lip_sync(tmp_path))
    res = cc.character_video(
        {"name": "Ana", "face_ref": face, "rvc_model": "no-such-model"},
        "hello there", diffusion="none", realism="none", tts_fn=_tts_fn(tmp_path),
        workdir=str(tmp_path / "wd4"),
        out_path=str(tmp_path / "out4.mp4"))
    assert os.path.isfile(res.path)
    assert res.rvc_applied is False
    assert "RVC" in res.note


def test_tool_registered():
    seen = {}

    class _Reg:
        def register(self, name, description="", capability=None,
                     **kwargs):
            def deco(fn):
                seen[name] = fn
                return fn
            return deco

        def context(self, name):
            return None

    cc_module = cc
    # the registration lives in tools/directed.py — exercise it
    # against a stub registry so the tool seam is proven without
    # booting the whole bot.
    import nomorals.tools.directed as directed
    directed.register(_Reg())
    assert "character_video" in seen
    tool = seen["character_video"]
    out = tool({"name": "Ana", "face_ref": "/nonexistent.png"},
               "hello")
    assert out["ok"] is False
    assert "face" in out["error"]
    assert cc_module is not None


@pytest.mark.skipif(
    not wav2lip_status()["available"],
    reason="Wav2Lip not provisioned on this box — the real render "
           "cannot run; the stubbed tests cover the chain")
def test_real_wav2lip_talking_head(tmp_path, monkeypatch):
    """Real proof: real photo + real Piper voice + real Wav2Lip."""
    face = _frame_png(tmp_path)
    engine = UniversalTTS(backend="auto", audience="private")
    backends = available_backends()
    if backends == []:
        pytest.skip("no TTS backend on this box — cannot speak")
    # speak first (real voice), then hand the wav to the chain so
    # the test isolates the lip-sync render.
    wav = str(tmp_path / "real_voice.wav")
    spoken = engine.speak(SCRIPT, out_path=wav)
    if isinstance(spoken, dict) and spoken.get("ok") is False:
        pytest.skip(f"TTS unavailable: {spoken.get('reason')}")
    assert os.path.isfile(wav)

    def real_tts(text: str, out_path: str) -> dict:
        import shutil
        shutil.copyfile(wav, out_path)
        return {"ok": True, "path": out_path,
                "backend": backends[0]}

    out = str(tmp_path / "real.mp4")
    res = cc.character_video(
        {"name": "Ana", "face_ref": face}, SCRIPT,
        diffusion="none", realism="none", tts_fn=real_tts,
        workdir=str(tmp_path / "wd-real"), out_path=out)
    assert os.path.isfile(res.path)
    assert res.lipsync_backend == "wav2lip"
    assert res.duration_s >= 2.0
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "stream=codec_type,codec_name,width,height",
         "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1", res.path],
        capture_output=True, text=True, timeout=120)
    assert "video" in proc.stdout and "audio" in proc.stdout
    # the mouth must move: frames 1s apart differ in the mouth
    # region (lower-centre of the frame). A full-frame mean is the
    # wrong metric here — the rest of the face is a still photo, so
    # the whole-frame diff of a real lip-sync is only ~0.3-0.5; the
    # mouth box moves ~2-3 per second on a real render.
    frames = str(tmp_path / "frame_%d.png")
    proc = subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", res.path,
         "-vf", "fps=1", frames],
        capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0
    import numpy as np
    from PIL import Image
    imgs = [np.asarray(Image.open(str(tmp_path / f"frame_{i}.png"))
                        .convert("L"), dtype=np.float64)
            for i in range(1, 4)
            if os.path.exists(str(tmp_path / f"frame_{i}.png"))]
    assert len(imgs) >= 2
    h, w = imgs[0].shape
    mouth = [a[int(h * 0.55):int(h * 0.75),
               int(w * 0.35):int(w * 0.65)] for a in imgs]
    diffs = [abs(mouth[i + 1] - mouth[i]).mean()
             for i in range(len(mouth) - 1)]
    assert max(diffs) > 1.0, f"mouth did not move: {diffs}"
