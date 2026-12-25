"""Human-realism rung — full-frame diffusion on a free GPU.

Failing-first: on a tree without nomorals/media/directed/realism.py
this file fails at collection (one ModuleNotFoundError). On the lane
tree it runs green; every Space call is stubbed or gated, so no test
needs a GPU, a token, or the network.

The rung: photo -> Wan 2.2 motion clip (free GPU Space) ->
LatentSync full-frame lip-sync (free GPU Space). When no free GPU
answers, the rung refuses honestly and the CPU talking head
delivers as the fallback, saying so.
"""

from __future__ import annotations

import math
import os
import struct
import subprocess
import wave

import pytest

from nomorals.media.directed import character_chain as cc
from nomorals.media.directed import realism
from nomorals.media.directed.lipsync import LipSyncResult

FACE_VIDEO = "tests/fixtures/facemesh/face-video.mp4"


def _tone_wav(path: str, seconds: float = 2.0,
              freq: float = 220.0) -> str:
    rate = 16000
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        for i in range(int(rate * seconds)):
            t = i / rate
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


def _mux_video(tmp_path, image: str, audio: str, out_name: str) -> str:
    out = str(tmp_path / out_name)
    proc = subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", image,
         "-i", audio, "-c:v", "libx264", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-shortest", out],
        capture_output=True, text=True, timeout=600)
    assert proc.returncode == 0, proc.stderr
    return out


def _stub_lip_sync(tmp_path):
    def fake(video: str, audio: str, *, face_box=None, prefer="auto",
             workdir=None, **_kw):
        out = str(tmp_path / "lipsync.mp4")
        proc = subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", video, "-i", audio,
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
             "-shortest", out],
            capture_output=True, text=True, timeout=600)
        assert proc.returncode == 0, proc.stderr
        return LipSyncResult(path=out, backend="stub",
                             note="stub lip sync for tests")
    return fake


def test_realism_stubbed_success(tmp_path, monkeypatch):
    """A Space that renders -> the talking head IS the realistic clip."""
    face = _frame_png(tmp_path)
    audio = _tone_wav(str(tmp_path / "voice.wav"))
    clip = _mux_video(tmp_path, face, audio, "wan-clip.mp4")
    synced = _mux_video(tmp_path, face, audio, "realistic.mp4")

    def fake_realistic(photo, audio_path, prompt, *, audio_len_s=0.0,
                       workdir=None, token=None):
        assert photo == face
        return {"ok": True, "path": synced, "i2v_path": clip,
                "i2v_backend": "wan-space",
                "lipsync_backend": "latentsync-space",
                "note": "full-frame realistic render"}

    monkeypatch.setattr(realism, "realistic_video", fake_realistic)
    res = cc.character_video(
        {"name": "Ana", "face_ref": face}, "hello there",
        diffusion="auto", realism="auto", tts_fn=_tts_fn(tmp_path),
        workdir=str(tmp_path / "wd"),
        out_path=str(tmp_path / "out.mp4"))
    assert os.path.isfile(res.path)
    assert res.realistic is True
    assert res.realism_backend == "wan-space+latentsync-space"
    assert res.lipsync_backend == "wan-space+latentsync-space"
    assert res.realism_refused == ""
    # the motion clip is inside the talking head, not prepended.
    assert res.diffusion_backend == "wan-space"
    assert res.diffusion_path == ""
    assert "realistic full-frame" in res.note
    assert res.meta["realistic"] is True
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "stream=codec_type,codec_name",
         "-of", "default=noprint_wrappers=1", res.path],
        capture_output=True, text=True, timeout=120)
    assert "video" in proc.stdout and "audio" in proc.stdout


def test_realism_refused_falls_back_to_cpu(tmp_path, monkeypatch):
    """Quota out on the Space -> CPU fallback delivers, says so."""
    face = _frame_png(tmp_path)

    def fake_refused(photo, audio_path, prompt, *, audio_len_s=0.0,
                     workdir=None, token=None):
        return {"ok": False,
                "reason": ("You have exceeded your ZeroGPU quota "
                           "(180s requested vs. 0s left). Authenticate "
                           "with a Hugging Face token for more quota")}

    monkeypatch.setattr(realism, "realistic_video", fake_refused)
    monkeypatch.setattr(cc, "lip_sync", _stub_lip_sync(tmp_path))
    res = cc.character_video(
        {"name": "Ana", "face_ref": face}, "hello there",
        diffusion="none", realism="auto", tts_fn=_tts_fn(tmp_path),
        workdir=str(tmp_path / "wd2"),
        out_path=str(tmp_path / "out2.mp4"))
    assert os.path.isfile(res.path)
    assert res.realistic is False
    assert "ZeroGPU quota" in res.realism_refused
    assert res.lipsync_backend == "stub"
    assert "CPU fallback" in res.note
    assert res.meta["realism_refused"] == res.realism_refused


def test_realism_none_skips_space(tmp_path, monkeypatch):
    """realism='none' never touches the Space client."""
    face = _frame_png(tmp_path)

    def spy(*_a, **_kw):
        raise AssertionError("the Space client must not be called")

    monkeypatch.setattr(realism, "realistic_video", spy)
    monkeypatch.setattr(cc, "lip_sync", _stub_lip_sync(tmp_path))
    res = cc.character_video(
        {"name": "Ana", "face_ref": face}, "hello there",
        diffusion="none", realism="none", tts_fn=_tts_fn(tmp_path),
        workdir=str(tmp_path / "wd3"),
        out_path=str(tmp_path / "out3.mp4"))
    assert os.path.isfile(res.path)
    assert res.realistic is False
    assert res.realism_refused == ""


def test_realism_skipped_for_video_face(tmp_path, monkeypatch):
    """A video face has no photo to diffuse — the rung stays out."""
    def spy(*_a, **_kw):
        raise AssertionError("the Space client must not be called")

    monkeypatch.setattr(realism, "realistic_video", spy)
    monkeypatch.setattr(cc, "lip_sync", _stub_lip_sync(tmp_path))
    res = cc.character_video(
        {"name": "Ana", "face_ref": FACE_VIDEO}, "hello there",
        diffusion="none", realism="auto", tts_fn=_tts_fn(tmp_path),
        workdir=str(tmp_path / "wd4"),
        out_path=str(tmp_path / "out4.mp4"))
    assert os.path.isfile(res.path)
    assert res.realistic is False
    assert res.realism_refused == ""


def test_space_calls_refuse_without_client(monkeypatch):
    """No gradio_client -> every Space entry point refuses honestly."""
    monkeypatch.setattr(realism, "space_client_available",
                        lambda: False)
    # the Kaggle fallback must stay out too: no kernel push in tests.
    from nomorals.media.directed import kaggle_gpu
    monkeypatch.setattr(kaggle_gpu, "kaggle_available", lambda: False)
    with pytest.raises(realism.RealismUnavailable,
                       match="gradio_client is not installed"):
        realism.wan_i2v_space("/tmp/face.png", "a person speaking")
    with pytest.raises(realism.RealismUnavailable,
                       match="gradio_client is not installed"):
        realism.latentsync_space("/tmp/clip.mp4", "/tmp/voice.wav")
    out = realism.realistic_video("/tmp/face.png", "/tmp/voice.wav",
                                  "a person speaking")
    assert out["ok"] is False
    assert "gradio_client is not installed" in out["reason"]


def test_wan_retries_with_last_image(tmp_path, monkeypatch):
    """A Space that needs last_image gets the same image as last."""
    face = _frame_png(tmp_path)
    audio = _tone_wav(str(tmp_path / "voice.wav"))
    clip = _mux_video(tmp_path, face, audio, "wan-clip.mp4")
    calls = []

    class _FakeClient:
        def predict(self, **kwargs):
            calls.append(set(kwargs))
            if "last_image" not in kwargs:
                raise Exception("No value provided for required "
                                "argument: last_image")
            return [clip]

    # The fake client is the leg; the availability gate must not
    # refuse before it on a box without gradio_client installed.
    monkeypatch.setattr(realism, "space_client_available",
                        lambda: True)
    import sys
    import types as _types

    fake_gradio = _types.ModuleType("gradio_client")
    fake_gradio.handle_file = lambda path: path
    monkeypatch.setitem(sys.modules, "gradio_client", fake_gradio)
    monkeypatch.setattr(realism, "_client",
                        lambda space, token: _FakeClient())
    out = realism.wan_i2v_space(face, "a person speaking")
    assert out.endswith(".mp4") and os.path.isfile(out)
    assert len(calls) == 2
    assert "last_image" not in calls[0]
    assert "last_image" in calls[1]


def test_refusal_names_empty_errors():
    """A Space failure with no message still names its type."""
    assert realism._refusal(Exception("boom")) == "Exception: boom"
    assert realism._refusal(Exception("")) == "Exception: (no message)"
    import asyncio
    assert realism._refusal(
        asyncio.CancelledError()) == "CancelledError: (no message)"


def test_hf_token_never_raises():
    """The credential fetch is a best effort — None when absent."""
    token = realism._hf_token()
    assert token is None or (isinstance(token, str) and token.strip())


def test_kaggle_fallback_renders_when_spaces_refuse(
        tmp_path, monkeypatch):
    """Spaces refuse (quota) -> the Kaggle GPU route renders instead.

    The kernel itself is never pushed here: the driver is stubbed,
    but the wiring is real — realistic_video falls through to it
    and the chain reports the Kaggle backends.
    """
    from nomorals.media.directed import kaggle_gpu

    face = _frame_png(tmp_path)
    audio = _tone_wav(str(tmp_path / "voice.wav"))
    clip = _mux_video(tmp_path, face, audio, "wan-clip.mp4")
    synced = _mux_video(tmp_path, face, audio, "realistic.mp4")

    def refuse(*_a, **_kw):
        raise realism.RealismUnavailable(
            "no free Wan 2.2 Space rendered the motion clip")

    def fake_kaggle(photo, audio_path, prompt, *, audio_len_s=0.0,
                    workdir=None, force=False, timeout_s=14400):
        assert photo == face
        return {"ok": True, "path": synced, "i2v_path": clip,
                "i2v_backend": "wan-kaggle",
                "lipsync_backend": "latentsync-kaggle",
                "note": "full-frame realistic render on a Kaggle GPU"}

    monkeypatch.setattr(realism, "space_client_available",
                        lambda: True)
    monkeypatch.setattr(realism, "wan_i2v_space", refuse)
    monkeypatch.setattr(kaggle_gpu, "kaggle_available", lambda: True)
    monkeypatch.setattr(kaggle_gpu, "render_kaggle", fake_kaggle)
    res = cc.character_video(
        {"name": "Ana", "face_ref": face}, "hello there",
        diffusion="none", realism="auto", tts_fn=_tts_fn(tmp_path),
        workdir=str(tmp_path / "wd-kg"),
        out_path=str(tmp_path / "out-kg.mp4"))
    assert os.path.isfile(res.path)
    assert res.realistic is True
    assert res.realism_backend == "wan-kaggle+latentsync-kaggle"
    assert res.realism_refused == ""
    assert "realistic full-frame" in res.note


def test_kaggle_unavailable_keeps_spaces_reason(
        tmp_path, monkeypatch):
    """Spaces refuse and no Kaggle token -> the Spaces reason stands,
    and the CPU fallback delivers (no kernel push attempted)."""
    from nomorals.media.directed import kaggle_gpu

    face = _frame_png(tmp_path)

    def refuse(*_a, **_kw):
        raise realism.RealismUnavailable(
            "no free Wan 2.2 Space rendered the motion clip")

    monkeypatch.setattr(realism, "space_client_available",
                        lambda: True)
    monkeypatch.setattr(realism, "wan_i2v_space", refuse)
    monkeypatch.setattr(kaggle_gpu, "kaggle_available", lambda: False)
    monkeypatch.setattr(cc, "lip_sync", _stub_lip_sync(tmp_path))
    res = cc.character_video(
        {"name": "Ana", "face_ref": face}, "hello there",
        diffusion="none", realism="auto", tts_fn=_tts_fn(tmp_path),
        workdir=str(tmp_path / "wd-kg2"),
        out_path=str(tmp_path / "out-kg2.mp4"))
    assert os.path.isfile(res.path)
    assert res.realistic is False
    assert "no free Wan 2.2 Space" in res.realism_refused
    assert "kaggle" not in res.realism_refused.lower()
    assert "CPU fallback" in res.note


class _FakeProc:
    def __init__(self, stdout="", returncode=0):
        self.stdout = stdout
        self.stderr = ""
        self.returncode = returncode


def test_wait_dataset_ready_waits_for_files(monkeypatch):
    """`datasets create` returns before the version is published —
    the driver must not push a kernel until the files are listable.

    Regression: the first real render kernel failed with "inputs not
    found under /kaggle/input" 6 s after the files landed.
    """
    from nomorals.media.directed import kaggle_gpu

    calls = {"n": 0}

    def fake_cli(argv, timeout=120):
        calls["n"] += 1
        if calls["n"] < 3:
            return _FakeProc("name  size\n")
        return _FakeProc("face.png  197330\nvoice.wav  338476\n")

    monkeypatch.setattr(kaggle_gpu, "_run_cli", fake_cli)
    monkeypatch.setattr(kaggle_gpu.time, "sleep", lambda _s: None)
    kaggle_gpu._wait_dataset_ready("cutyp1/realism-inputs-test")
    assert calls["n"] == 3


def test_wait_dataset_ready_raises_when_never_listed(monkeypatch):
    """A dataset that never publishes must fail loudly, not push a
    kernel against an empty mount."""
    from nomorals.media.directed import kaggle_gpu

    monkeypatch.setattr(
        kaggle_gpu, "_run_cli",
        lambda argv, timeout=120: _FakeProc("name  size\n"))
    with pytest.raises(RuntimeError, match="never became listable"):
        kaggle_gpu._wait_dataset_ready(
            "cutyp1/realism-inputs-test", timeout_s=0)


def test_tool_realism_passthrough(tmp_path, monkeypatch):
    """The character_video tool forwards realism and reports it."""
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

    import nomorals.tools.directed as directed
    directed.register(_Reg())
    tool = seen["character_video"]

    captured = {}

    def fake_chain(character, script, *, face="", voice="",
                   diffusion="auto", diffusion_prompt="", realism="auto",
                   workdir=None):
        captured["realism"] = realism
        return cc.CharacterVideoResult(
            path="/tmp/fake.mp4", note="fake", prompt=script,
            meta={}, voice="tone", voice_backend="tone-stub",
            rvc_applied=False, lipsync_backend="stub",
            diffusion_backend="", diffusion_path="",
            diffusion_refused="", duration_s=2.0,
            realistic=True, realism_backend="wan-space+latentsync-space",
            realism_refused="")

    monkeypatch.setattr(cc, "character_video", fake_chain)
    out = tool({"name": "Ana", "face_ref": "/tmp/face.png"}, "hello",
               realism="space")
    assert out["ok"] is True
    assert captured["realism"] == "space"
    assert out["realistic"] is True
    assert out["realism_backend"] == "wan-space+latentsync-space"
    assert out["realism_refused"] == ""
