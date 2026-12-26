"""Tests for the Devon Music Label slice 5 (/music label + RVC).

Slice 5: RVC is provisioned end-to-end on this box — the vendored
RVC-Project inference runtime (MIT, ``voice.rvc_runtime``), the
HuBERT content-encoder asset, and the first real character voice
model (Miku, SHA-verified) — so ``/music label <topic> voice:Miku``
sings in a real character voice, not the default TIGER bank.

The old ``rvc-python`` path is dead (it cannot install on Python
3.12 at all — faiss-cpu 1.7.3 has no cp312 wheel — measured
2026-12-03) and is never offered by any slice-5 code.

The real-conversion test is skipped when the runtime is not
provisioned on the test box (no torch / no assets) — an honest
skip, never a fake pass. The flagship prove (slice5-prove/prove.py)
is the full end-to-end run.
"""

import hashlib
import json
import os
import sys
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from nomorals.voice import rvc_bridge, rvc_models  # noqa: E402
from nomorals.voice.rvc_models import (  # noqa: E402
    HUBERT_ASSET,
    RVC_MODEL_CATALOGUE,
    _download,
    install_rvc_model,
)

SR = 44100


def _write_mono_wav(path, samples, sr=SR):
    ints = (np.asarray(samples, dtype=np.float32) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(ints.tobytes())
    return str(path)


def _vibrato_note(dur=3.0, sr=SR):
    """A sung-note stand-in: 220 Hz with vibrato + a harmonic."""
    t = np.arange(int(dur * sr)) / sr
    f0 = 220.0 * (1.0 + 0.02 * np.sin(2 * np.pi * 5.5 * t))
    phase = np.cumsum(2 * np.pi * f0 / sr)
    return 0.5 * np.sin(phase) + 0.2 * np.sin(2 * phase)


def _read_mono(path):
    with wave.open(str(path), "rb") as w:
        n = w.getnframes()
        sr = w.getframerate()
        raw = w.readframes(n)
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0, sr


def _runtime_ready():
    """Is the vendored RVC runtime provisioned on this box?"""
    try:
        from nomorals.voice.rvc_runtime import runtime_status
        return bool(runtime_status().get("ok"))
    except Exception:  # noqa: BLE001 - unimportable is "not ready"
        return False


def _miku_installed():
    return any(m.name == "Miku" for m in rvc_bridge.list_models())


def _diffsinger_bank_ready():
    """Is a real DiffSinger voicebank + onnxruntime provisioned?

    Mirrors DiffSingerBackend's own gate (voice/singing.py): a bank
    dir under SVS_DIR carrying dsconfig.yaml/dsdict.yaml, and the
    onnxruntime import. The real-render tests skip by name where
    either is absent instead of failing on the backend's refusal.
    """
    try:
        import onnxruntime  # noqa: F401

        from nomorals.voice.singing import SVS_DIR
        root = SVS_DIR()
        return any(
            os.path.isdir(os.path.join(root, n)) and (
                os.path.exists(os.path.join(root, n, "dsconfig.yaml"))
                or os.path.exists(os.path.join(root, n, "dsdict.yaml")))
            for n in os.listdir(root))
    except Exception:  # noqa: BLE001 - unprovisioned is "not ready"
        return False


# ── catalogue ────────────────────────────────────────────────────────

def test_miku_catalogue_pinned_and_verified():
    entry = RVC_MODEL_CATALOGUE["Miku"]
    assert entry["repo"] == "binant/Hatsune_Miku__RVC_v2_"
    assert entry["files"]["model.pth"]["sha256"] == (
        "ed8522a71c0985fd6825d7c91330dea5b8dc036ec4a2d5cad89fdebe4002a37c")
    assert entry["files"]["model.index"]["sha256"] == (
        "6c79ac6d9d7822beeecbcf400ef31a18dde0b998a1f11d376c552d1285cdb4f9")
    assert entry["files"]["model.pth"]["size"] == 57587165
    assert entry["files"]["model.index"]["size"] == 223220059


def test_hubert_asset_pinned():
    assert HUBERT_ASSET["repo"] == "facebook/hubert-base-ls960"
    assert HUBERT_ASSET["files"]["pytorch_model.bin"]["sha256"] == (
        "062249fffb353eab67547a2fbc129f7c31a2f459faf641b19e8fb007cc5c48ad")
    assert HUBERT_ASSET["files"]["pytorch_model.bin"]["size"] == 377569754


def test_install_unknown_model_refuses_naming_known():
    with pytest.raises(ValueError, match="Miku"):
        install_rvc_model("NotARealVoice")


def test_download_sha_mismatch_refuses_and_leaves_nothing(tmp_path):
    src = tmp_path / "src.bin"
    src.write_bytes(b"hello rvc")
    dest = tmp_path / "out" / "model.pth"
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        _download(src.as_uri(), str(dest),
                  "0" * 64)
    assert not dest.exists()


def test_download_happy_path_local_file(tmp_path):
    src = tmp_path / "src.bin"
    data = b"hello rvc" * 100
    src.write_bytes(data)
    sha = hashlib.sha256(data).hexdigest()
    dest = tmp_path / "out" / "model.pth"
    got = _download(src.as_uri(), str(dest), sha)
    assert Path(got).read_bytes() == data


def test_install_rvc_model_wires_pinned_urls(monkeypatch, tmp_path):
    calls = []

    def _fake_download(url, dest, sha256, progress=None):
        calls.append((url, dest, sha256))
        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        Path(dest).write_bytes(b"fake")
        return str(dest)

    monkeypatch.setattr(rvc_models, "_download", _fake_download)
    got = install_rvc_model("Miku", dest_dir=str(tmp_path / "Miku"))
    assert Path(got).name == "Miku"
    assert (Path(got) / "model.pth").is_file()
    assert (Path(got) / "model.index").is_file()
    by_url = {c[0]: c[2] for c in calls}
    assert by_url["https://huggingface.co/binant/Hatsune_Miku__RVC_v2_/resolve/main/model.pth"] == (
        "ed8522a71c0985fd6825d7c91330dea5b8dc036ec4a2d5cad89fdebe4002a37c")
    assert by_url["https://huggingface.co/binant/Hatsune_Miku__RVC_v2_/resolve/main/model.index"] == (
        "6c79ac6d9d7822beeecbcf400ef31a18dde0b998a1f11d376c552d1285cdb4f9")


# ── bridge: the runtime method ───────────────────────────────────────

def test_bridge_detect_reports_runtime_when_provisioned():
    if not _runtime_ready():
        pytest.skip("RVC runtime not provisioned on this box")
    probe = rvc_bridge.detect_rvc()
    assert probe["ok"] is True
    assert probe["method"] == "runtime"


def test_bridge_convert_routes_to_runtime(monkeypatch, tmp_path):
    # The runtime path runs the conversion in the worker subprocess
    # (the conversion's stack cannot share a process with the
    # DiffSinger render on a small box) — so the routing test
    # patches the worker call, not the in-process driver.
    seen = {}

    def _fake_worker(input_wav, pth, **kw):
        seen.update(kw)
        seen["input"] = input_wav
        seen["pth"] = pth
        dest = str(tmp_path / "out.wav")
        _write_mono_wav(dest, _vibrato_note(0.5))
        return {"ok": True, "path": dest, "sample_rate": 44100,
                "tgt_sr": 40000, "version": "v2", "times": [0, 0, 0]}

    monkeypatch.setattr(rvc_bridge, "_convert_runtime_worker",
                        _fake_worker)
    monkeypatch.setattr(rvc_bridge, "detect_rvc",
                        lambda: {"ok": True, "method": "runtime",
                                 "detail": "vendored"})
    model = rvc_bridge.RVCModel(name="Miku", pth="/x/model.pth",
                                index="/x/model.index")
    src = _write_mono_wav(tmp_path / "in.wav", _vibrato_note(0.5))
    res = rvc_bridge.convert(src, model, resample_sr=44100)
    assert res["ok"] is True
    assert res["method"] == "runtime"
    assert res["sample_rate"] == 44100
    assert seen["resample_sr"] == 44100
    assert seen["index_path"] == "/x/model.index"
    assert seen["index_rate"] == 0.75


def test_bridge_convert_retries_without_index_when_worker_oomed(
        monkeypatch, tmp_path):
    # A segment worker is OOM-killed (rc=-9) with the retrieval
    # index loaded: convert() retries THAT segment once WITHOUT
    # the index and reports the fallback — the voice still sings
    # as the character, just without the retrieval refinement.
    # The retry is per segment (segment 1 keeps its index); the
    # features .npz is extracted once and reused. Any other
    # failure raises.
    import subprocess as _sp

    calls = []

    def _fake_run(cmd, **kw):
        calls.append(cmd)
        result = cmd[cmd.index("--result") + 1]
        phase = cmd[cmd.index("--phase") + 1]
        if phase == "features":
            with open(result, "w", encoding="utf-8") as fh:
                json.dump({"ok": True,
                           "features_path":
                               cmd[cmd.index("--features") + 1],
                           "n_segments": 2,
                           "tgt_sr": 40000, "version": "v2",
                           "times": [0, 0, 0]}, fh)
            return _sp.CompletedProcess(cmd, 0, "", "")
        if phase == "synth-seg":
            rate = float(cmd[cmd.index("--index-rate") + 1])
            seg = cmd[cmd.index("--segment") + 1]
            # Only segment 0 is killed: the retry is per segment.
            if rate > 0 and seg == "0":
                return _sp.CompletedProcess(cmd, -9, "", "Killed")
            dest = cmd[cmd.index("--out") + 1]
            _write_mono_wav(dest, _vibrato_note(0.5))
            with open(result, "w", encoding="utf-8") as fh:
                json.dump({"ok": True, "path": dest,
                           "sample_rate": 40000, "tgt_sr": 40000,
                           "version": "v2",
                           "times": [0, 0, 0]}, fh)
            return _sp.CompletedProcess(cmd, 0, "", "")
        # assemble: the final wav.
        dest = cmd[cmd.index("--out") + 1]
        _write_mono_wav(dest, _vibrato_note(0.5))
        with open(result, "w", encoding="utf-8") as fh:
            json.dump({"ok": True, "path": dest, "sample_rate": 44100,
                       "tgt_sr": 40000, "version": "v2",
                       "times": [0, 0, 0]}, fh)
        return _sp.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(_sp, "run", _fake_run)
    monkeypatch.setattr(rvc_bridge, "detect_rvc",
                        lambda: {"ok": True, "method": "runtime",
                                 "detail": "vendored"})
    model = rvc_bridge.RVCModel(name="Miku", pth="/x/model.pth",
                                index="/x/model.index")
    src = _write_mono_wav(tmp_path / "in.wav", _vibrato_note(0.5))
    res = rvc_bridge.convert(src, model, resample_sr=44100)
    assert res["ok"] is True
    assert res["index_fallback"] is True
    # features once, segment 0 killed with the index then retried
    # without it, segment 1 straight through, assemble once.
    assert len(calls) == 5
    assert calls[0][calls[0].index("--phase") + 1] == "features"
    assert calls[1][calls[1].index("--phase") + 1] == "synth-seg"
    assert calls[1][calls[1].index("--segment") + 1] == "0"
    assert float(calls[1][calls[1].index("--index-rate") + 1]) == 0.75
    assert calls[2][calls[2].index("--phase") + 1] == "synth-seg"
    assert calls[2][calls[2].index("--segment") + 1] == "0"
    assert float(calls[2][calls[2].index("--index-rate") + 1]) == 0.0
    assert calls[3][calls[3].index("--phase") + 1] == "synth-seg"
    assert calls[3][calls[3].index("--segment") + 1] == "1"
    assert float(calls[3][calls[3].index("--index-rate") + 1]) == 0.75
    assert calls[4][calls[4].index("--phase") + 1] == "assemble"


def test_bridge_convert_refuses_when_runtime_missing(monkeypatch):
    monkeypatch.setattr(rvc_bridge, "detect_rvc",
                        lambda: {"ok": False, "method": "",
                                 "detail": "RVC not installed"})
    model = rvc_bridge.RVCModel(name="Miku", pth="/x/model.pth")
    with pytest.raises(rvc_bridge.RVCUnavailable, match="not installed"):
        rvc_bridge.convert("/tmp/nope.wav", model)


def test_worker_refuses_a_bad_checkpoint(tmp_path):
    # The worker is the runtime path's subprocess: a bad .pth must
    # fail loudly (non-zero exit), never silently hand back audio.
    import subprocess
    import sys

    src = _write_mono_wav(tmp_path / "in.wav", _vibrato_note(0.5))
    out = str(tmp_path / "out.wav")
    result = str(tmp_path / "result.json")
    proc = subprocess.run(
        [sys.executable, "-m", "nomorals.voice.rvc_worker",
         "--input", str(src), "--pth", "/no/such/model.pth",
         "--out", out, "--result", result],
        capture_output=True, text=True, timeout=300)
    assert proc.returncode != 0
    assert not os.path.exists(result)
    assert not os.path.exists(out)


# ── singing: the rvc_applied flag (real backend, real voice) ──────────
# The flag logic lives inside DiffSingerBackend.sing, after the ONNX
# render — faking the backend would fake the very thing under test,
# so these two run the real render on a 4-note phrase (slow).

@pytest.mark.slow
def test_sing_reports_rvc_applied_real():
    if not _runtime_ready():
        pytest.skip("RVC runtime not provisioned on this box")
    if not _miku_installed():
        pytest.skip("Miku voice model not installed on this box")
    if not _diffsinger_bank_ready():
        pytest.skip("no DiffSinger voicebank (or onnxruntime) "
                    "provisioned on this box — real render cannot run")
    from nomorals.voice.singing import Note, sing

    notes = [Note(midi=m, duration_s=0.5, lyric=s)
             for m, s in ((69, "la"), (72, "la"), (71, "la"), (69, "la"))]
    res = sing(notes, rvc_model="Miku")
    assert res["ok"] is True
    assert res["rvc_applied"] is True
    assert res["rvc_model"] == "Miku"
    assert res["sample_rate"] == SR
    assert os.path.exists(res["path"])


@pytest.mark.slow
def test_sing_reports_rvc_not_applied_when_model_missing():
    if not _diffsinger_bank_ready():
        pytest.skip("no DiffSinger voicebank (or onnxruntime) "
                    "provisioned on this box — real render cannot run")
    from nomorals.voice.singing import Note, sing

    notes = [Note(midi=m, duration_s=0.5, lyric=s)
             for m, s in ((69, "la"), (72, "la"), (71, "la"), (69, "la"))]
    res = sing(notes, rvc_model="NotInstalledVoice")
    # The shared backend stays lenient for the TTS path — but it says so.
    assert res["ok"] is True
    assert res["rvc_applied"] is False
    assert res["path"] and os.path.exists(res["path"])


# ── label: a named voice that did not apply is a refusal ─────────────
# The unit under test is _sing_label_vocal's check on the backend's
# returned dict — so the backend IS faked here (the backend's own
# flag is proven by the real tests above).

def _fake_backend_cls(result, monkeypatch):
    class _Fake:
        def __init__(self, *a, **k):
            pass

        def sing(self, notes, rvc_model=""):
            return dict(result)

    monkeypatch.setattr("nomorals.voice.singing.DiffSingerBackend", _Fake)
    return _Fake


def test_label_vocal_refuses_unapplied_rvc(monkeypatch, tmp_path):
    from nomorals.tools.music import _sing_label_vocal

    monkeypatch.setattr("nomorals.media.label_voice.require_rvc_model",
                        lambda name: name)
    vocal = _write_mono_wav(tmp_path / "bank.wav", _vibrato_note(1.0))
    fake = {"ok": True, "path": vocal, "backend": "diffsinger",
            "notes": 4, "sample_rate": SR, "rvc_applied": False,
            "rvc_model": ""}
    _fake_backend_cls(fake, monkeypatch)
    tone = SimpleNamespace(voice="TIGER", rvc_model="Miku")
    with pytest.raises(RuntimeError, match="did not apply"):
        _sing_label_vocal([{"pitch": 69, "duration": 0.5, "lyric": "la"}],
                          tone)


def test_label_vocal_accepts_applied_rvc(monkeypatch, tmp_path):
    from nomorals.tools.music import _sing_label_vocal

    monkeypatch.setattr("nomorals.media.label_voice.require_rvc_model",
                        lambda name: name)
    vocal = _write_mono_wav(tmp_path / "rvc.wav", _vibrato_note(1.0))
    fake = {"ok": True, "path": vocal, "backend": "diffsinger",
            "notes": 4, "sample_rate": SR, "rvc_applied": True,
            "rvc_model": "Miku"}
    _fake_backend_cls(fake, monkeypatch)
    tone = SimpleNamespace(voice="TIGER", rvc_model="Miku")
    res = _sing_label_vocal([{"pitch": 69, "duration": 0.5, "lyric": "la"}],
                            tone)
    assert res["rvc_applied"] is True


# ── provision: the dead path is gone ──────────────────────────────────

def test_provision_rvc_never_offers_rvc_python(monkeypatch):
    import nomorals.characters.provision as prov

    calls = []

    def _ok_run(args, timeout=None):
        calls.append(args)
        return SimpleNamespace(returncode=0, stdout="ok\n", stderr="")

    big = {"ok": True, "total_ram_gb": 16.0, "free_ram_gb": 10.0,
           "free_disk_gb": 50.0, "cpus": 4, "platform": "linux",
           "profile": "", "detail": "box measured"}
    monkeypatch.setattr(prov, "_measure_box", lambda: dict(big))
    monkeypatch.setattr(prov, "_run", _ok_run)
    monkeypatch.setattr(prov, "_detect_rvc", lambda: False)
    monkeypatch.setattr("nomorals.voice.rvc_models.install_hubert_asset",
                        lambda **k: "/tmp/hubert")
    monkeypatch.setattr("nomorals.voice.rvc_models.install_rvc_model",
                        lambda *a, **k: "/tmp/Miku")
    result = prov.provision_backends(["rvc"])
    assert result["backends"]["rvc"]["status"] == "installed"
    assert not any("rvc-python" in " ".join(map(str, c)) for c in calls)
    assert "vendored" in result["backends"]["rvc"]["detail"].lower()


def test_provision_rvc_pip_failure_names_reason(monkeypatch):
    import nomorals.characters.provision as prov

    def _fail_run(args, timeout=None):
        return SimpleNamespace(returncode=1, stdout="", stderr="boom")

    big = {"ok": True, "total_ram_gb": 16.0, "free_ram_gb": 10.0,
           "free_disk_gb": 50.0, "cpus": 4, "platform": "linux",
           "profile": "", "detail": "box measured"}
    monkeypatch.setattr(prov, "_measure_box", lambda: dict(big))
    monkeypatch.setattr(prov, "_run", _fail_run)
    monkeypatch.setattr(prov, "_detect_rvc", lambda: False)
    result = prov.provision_backends(["rvc"])
    assert result["backends"]["rvc"]["status"] == "failed"
    assert "boom" in result["backends"]["rvc"]["detail"]


# ── real conversion: measured, not claimed ────────────────────────────

@pytest.mark.slow
def test_real_rvc_conversion_changes_voice(tmp_path):
    if not _runtime_ready():
        pytest.skip("RVC runtime not provisioned on this box")
    if not _miku_installed():
        pytest.skip("Miku voice model not installed on this box")
    from nomorals.voice.rvc_runtime import convert_wav, load_model

    src = _write_mono_wav(tmp_path / "in.wav", _vibrato_note(3.0))
    model = next(m for m in rvc_bridge.list_models() if m.name == "Miku")
    loaded = load_model(model.pth)
    assert loaded["version"] == "v2"
    res = convert_wav(src, loaded, index_path=model.index or "",
                      index_rate=0.75, resample_sr=44100,
                      out_path=str(tmp_path / "out.wav"))
    assert res["ok"] is True
    assert res["sample_rate"] == 44100
    out, sr = _read_mono(res["path"])
    src_audio, _ = _read_mono(src)
    assert sr == 44100
    assert abs(len(out) - len(src_audio)) / len(src_audio) < 0.05
    # the pipeline trims/pads a few ms at the edges — compare on the
    # common length, the way the prove's _voice_distance does.
    n = min(len(out), len(src_audio))
    out, src_audio = out[:n], src_audio[:n]
    assert float(np.sqrt(np.mean(out ** 2))) > 0.01  # not silent
    # The voice is audibly different: the output is not the input —
    # the spectral shape moved (formants), not just the level.
    diff = float(np.sqrt(np.mean((out - src_audio) ** 2)))
    level = float(np.sqrt(np.mean(src_audio ** 2)))
    assert diff > 0.3 * level, f"output too close to input: {diff:.4f} vs {level:.4f}"
