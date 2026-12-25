"""Wave 131: audio_query composition over the TTS/STT organ."""
import wave

from nomorals.tools import audio
from nomorals.tools.audio import audio_query, format_audio_query


def test_status_no_engine_touch():
    out = audio_query("status")
    assert out["ok"] and "speak" in out["actions"]
    assert "espeak_ng" in out["tts_order"]
    assert "Audio ready" in format_audio_query(out)


def test_validation_before_organ():
    assert audio_query("bogus")["error_kind"] == "bad_input"
    assert audio_query("engines", limit=True)["ok"] is False
    assert audio_query("engines", offset=-1)["ok"] is False
    assert audio_query("speak", text="  ")["ok"] is False
    assert audio_query("speak", text="hi", engine="nope")["ok"] is False
    assert audio_query("speak", text="hi", pace="nope")["ok"] is False
    assert audio_query("speak", text="hi", speed=float("nan"))["ok"] is False
    assert audio_query("transcribe")["ok"] is False


def test_engines_paged():
    page = audio_query("engines", limit=3, offset=0)
    assert page["ok"] and page["count"] == 3
    assert page["total"] == 7 and page["has_more"] is True
    page2 = audio_query("engines", limit=4, offset=3)
    keys = [(r["kind"], r["name"])
            for r in page["engines"] + page2["engines"]]
    assert len(keys) == len(set(keys)) == 7
    assert "audio engines (7)" in format_audio_query(
        audio_query("engines"))


def test_paces_and_formats_paged():
    paces = audio_query("paces", limit=2)
    assert paces["ok"] and paces["total"] == 3
    assert paces["has_more"] is True
    assert "speech paces (3)" in format_audio_query(audio_query("paces"))
    fmts = audio_query("formats", limit=5)
    assert fmts["ok"] and fmts["total"] == 12
    assert fmts["has_more"] is True
    rest = audio_query("formats", limit=7, offset=5)
    exts = [r["extension"] for r in fmts["formats"] + rest["formats"]]
    assert len(exts) == len(set(exts)) == 12


def test_info_real_wav_and_not_found(tmp_path):
    path = tmp_path / "tone.wav"
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(8000)
        handle.writeframes(b"\x00\x00" * 8000)
    out = audio_query("info", path=str(path))
    assert out["ok"] and out["format"] == "wav"
    assert out["duration"] == 1.0 and out["sample_rate"] == 8000
    assert "wav audio" in format_audio_query(out)
    missing = audio_query("info", path=str(tmp_path / "nope.wav"))
    assert missing["error_kind"] == "not_found"


def test_speak_delegates_and_names_engine(tmp_path, monkeypatch):
    seen = {}

    def fake_tts(text, **kw):
        seen.update(kw)
        return {"path": str(tmp_path / "audio" / "x.wav"),
                "engine": "espeak_ng", "format": "wav", "bytes": 123,
                "seconds": 0.5}

    with monkeypatch.context() as m:
        m.setattr(audio, "tts", fake_tts)
        out = audio_query("speak", text="hello Devon",
                          home=str(tmp_path), pace="slow", speed=1.5)
    assert out["ok"] and out["engine"] == "espeak_ng"
    assert str(seen["out_dir"]).endswith("audio")
    assert seen["pace"] == "slow" and seen["speed"] == 1.5
    assert "spoke via espeak_ng" in format_audio_query(out)


def test_transcribe_unavailable_and_delegates(tmp_path, monkeypatch):
    path = tmp_path / "voice.ogg"
    path.write_bytes(b"OggS")
    with monkeypatch.context() as m:
        m.setattr(audio, "detect_stt", lambda *a, **kw: None)
        out = audio_query("transcribe", path=str(path))
    assert out["error_kind"] == "unavailable"
    assert "no STT backend" in format_audio_query(out)
    with monkeypatch.context() as m:
        m.setattr(audio, "detect_stt", lambda *a, **kw: "whisper_cpp")
        m.setattr(audio, "stt", lambda p, **kw: {
            "text": "hello", "provider": "whisper_cpp",
            "seconds": 0.1, "file": str(p), "bytes": 4})
        out = audio_query("transcribe", path=str(path),
                          api_key="secret-never-echoed")
    assert out["ok"] and out["text"] == "hello"
    assert "secret-never-echoed" not in str(out)
    assert "transcript via whisper_cpp" in format_audio_query(out)
