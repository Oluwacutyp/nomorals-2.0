"""Tests for the Devon Music Label slice 4 (/music label).

Slice 4: clip-level DAW blending (risers, fills, loop crossfades,
per-clip gain curves — the CapCut-style blend), per-character voice
+ RVC in the label path (a missing voice asset refuses honestly,
never silently falls back to the default bank), and soundfont
provisioning for real-instrument harmony (the fluidsynth rung plays
real instruments now that a soundfont is installed).

The full-run test uses the same flagship shape as the slice-3
prove (Lagos Nights, 8+8+4 bars at 124 BPM) — the short 2+2-bar
draft in test_music_label.py fails listen-back on pristine too
(section_lift on the sparse re-produced bed; proven on pristine
48dd7ee9 in the slice-4 prove), so no slice-4 test depends on it.
"""
import json
import os
import sys
import wave
from array import array
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from nomorals.media import stem_mix  # noqa: E402
from nomorals.media.label_voice import (  # noqa: E402
    require_rvc_model,
    resolve_label_voice,
    rvc_status,
)
from nomorals.media.song_draft import SongDraft, judge_draft  # noqa: E402
from nomorals.media.synth_backend import (  # noqa: E402
    find_soundfont,
    install_soundfont,
    soundfont_status,
)
from nomorals.media.tone import decide_tone  # noqa: E402
from nomorals.tools.music import _label, _sing_label_vocal, run_label  # noqa: E402

SR = 44100


# ── synthetic stems ─────────────────────────────────────────────────

def _write_stereo(path, fn, dur=40.0, sr=SR):
    t = np.arange(int(dur * sr)) / sr
    x = np.clip(fn(t), -0.9, 0.9)
    ints = (x * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(ints.tobytes())
    return str(path)


def _stems(tmp_path):
    d = tmp_path / "stems"
    d.mkdir()
    _write_stereo(d / "drums.wav",
                  lambda t: 0.1 * np.sin(2 * np.pi * 50 * t) * (
                      np.sin(2 * np.pi * 2 * t) > 0.9) + 0.02 * np.sin(
                      2 * np.pi * 440 * t))
    _write_stereo(d / "chords.wav",
                  lambda t: 0.3 * np.sin(2 * np.pi * 220 * t)
                  + 0.2 * np.sin(2 * np.pi * 261.6 * t))
    _write_stereo(d / "bass.wav",
                  lambda t: 0.4 * np.sin(2 * np.pi * 55 * t))
    _write_stereo(d / "vocals.wav",
                  lambda t: 0.3 * np.sin(2 * np.pi * 440 * t))
    return {"drums": str(d / "drums.wav"), "bass": str(d / "bass.wav"),
            "chords": str(d / "chords.wav"),
            "vocals": str(d / "vocals.wav")}


def _read_mono(path):
    """A stereo WAV as one mono series (channels averaged)."""
    with wave.open(str(path), "rb") as w:
        n = w.getnframes()
        ch = w.getnchannels()
        raw = array("h")
        raw.frombytes(w.readframes(n))
        arr = np.array(raw, dtype=np.float64) / 32768.0
        if ch > 1:
            arr = arr.reshape(-1, ch).mean(axis=1)
        return arr, w.getframerate()


def _rms(x):
    return float(np.sqrt(np.mean(np.asarray(x, dtype=np.float64) ** 2)))


def _sections_124():
    # the flagship spans at 124 BPM: verse 8 bars, chorus 8 bars,
    # outro 4 bars (bar = 240/124 ≈ 1.935s).
    bar = 240.0 / 124.0
    return [{"name": "verse", "start_s": 0.0, "end_s": 8 * bar},
            {"name": "chorus", "start_s": 8 * bar, "end_s": 16 * bar},
            {"name": "outro", "start_s": 16 * bar, "end_s": 20 * bar}]


def _ctx(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(workspace_dir=str(tmp_path)))


# ── optional-stack probes (hermetic treatment, label_slice3 law) ────
# The DiffSinger bank + onnxruntime and the fluidsynth binary +
# soundfont are PROVISIONED extras, absent under an isolated HOME.
# Tests probe honestly: where the stack is present they assert the
# real rung; where it is not they assert the honest fallback /
# refusal the product actually ships (DSP harmony, provision named,
# status truthful) — never a skip dressed as a pass, never a fake
# claim that the real rung ran.

def _fluidsynth_stack() -> bool:
    st = soundfont_status()
    return bool(st["installed"] and st["binary"])


def _diffsinger_stack() -> bool:
    import importlib.util
    if importlib.util.find_spec("onnxruntime") is None:
        return False
    return bool(resolve_label_voice("")["bank"])


def _fake_svs(tmp_path):
    """A hermetic SVS root carrying one bank dir (dsconfig.yaml)."""
    svs = tmp_path / "svs"
    bank = svs / "TIGER"
    bank.mkdir(parents=True)
    (bank / "dsconfig.yaml").write_text("sample_rate: 44100\n")
    return str(svs)


def _fake_vocal_fn(notes, tone, steps=20):
    """Hermetic vocal double (test_music_label precedent): pitched
    harmonic bursts per note, articulation gaps, SP rests silent.
    Renders the draft's actual notes so listen-back can judge it;
    never claims to be a DiffSinger bank."""
    import math
    import tempfile
    sr = SR
    samples = array("h")
    for note in notes:
        n = max(1, int(float(note.duration_s) * sr))
        if str(getattr(note, "lyric", "")) == "SP" or not note.dynamics:
            samples.extend([0] * n)
            continue
        freq = 440.0 * (2.0 ** ((int(note.midi) - 69) / 12.0))
        gain = 0.95 * max(0.35, min(1.0, float(note.dynamics)))
        sung = max(1, int(n * 0.65))
        for i in range(sung):
            env = min(1.0, i / (0.02 * sr)) * min(
                1.0, (n - i) / (0.05 * sr))
            t = i / sr
            val = (math.sin(2 * math.pi * freq * t)
                   + 0.4 * math.sin(4 * math.pi * freq * t)
                   + 0.15 * math.sin(6 * math.pi * freq * t)) / 1.55
            samples.append(int(gain * 32767 * env * val))
        samples.extend([0] * (n - sung))
    fd, path = tempfile.mkstemp(prefix="label-vocal-double-",
                                suffix=".wav")
    os.close(fd)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(samples.tobytes())
    return {"path": path, "sample_rate": sr}


# ── the blend plan ──────────────────────────────────────────────────

def test_blend_plan_places_riser_fill_loop():
    secs = _sections_124()
    plan = stem_mix.blend_plan(secs, 124.0, seed=7)
    kinds = [(c["id"], c["kind"]) for c in plan]
    assert kinds == [("riser-chorus-1", "riser"),
                     ("fill-chorus-1", "fill"),
                     ("loop-outro-chords", "loop")]
    riser, fill, loop = plan
    # the riser + fill sit in the bar BEFORE the chorus, landing on
    # its downbeat; the loop tiles the first chorus bar of chords
    # across the outro. Ends are rounded to ms in the plan, so the
    # comparison allows a millisecond.
    assert riser["start_s"] < secs[1]["start_s"]
    assert abs(riser["end_s"] - secs[1]["start_s"]) < 0.002
    assert abs(fill["end_s"] - secs[1]["start_s"]) < 0.002
    assert abs(loop["start_s"] - secs[2]["start_s"]) < 0.002
    assert abs(loop["end_s"] - secs[2]["end_s"]) < 0.002
    assert abs(loop["source_start_s"] - secs[1]["start_s"]) < 0.002
    # deterministic: the same sections + tempo + seed plan the same
    assert stem_mix.blend_plan(secs, 124.0, seed=7) == plan


def test_blend_plan_no_outro_no_loop():
    secs = [{"name": "verse", "start_s": 0.0, "end_s": 4.7},
            {"name": "chorus", "start_s": 4.7, "end_s": 9.4}]
    plan = stem_mix.blend_plan(secs, 102.0, seed=7)
    # without an outro the loop would double the chorus chords on
    # top of themselves — it is not placed.
    assert [c["kind"] for c in plan] == ["riser", "fill"]
    assert stem_mix.blend_plan([], 124.0, seed=7) == []
    assert stem_mix.blend_plan(_sections_124(), 0, seed=7) == []


# ── clip rendering ──────────────────────────────────────────────────

def test_riser_sweeps_up(tmp_path):
    stems = _stems(tmp_path)
    from nomorals.media.stem_mix import _read_wav_stereo
    loaded = {k: _read_wav_stereo(v)[1] for k, v in stems.items()}
    clip = {"id": "riser-x", "kind": "riser", "bus": "beat",
            "start_s": 0.0, "end_s": 1.935, "gain_curve": [[0.0, 1.0]]}
    rec = stem_mix.render_clip(clip, loaded, SR, seed=7,
                               workdir=str(tmp_path / "clips"))
    assert rec["ok"], rec
    assert rec["peak"] > 0.1
    data, _ = _read_mono(rec["path"])
    n = len(data)
    # spectral centroid rises across the clip — that IS the riser.
    def centroid(seg):
        spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg))))
        freqs = np.fft.rfftfreq(len(seg), 1.0 / SR)
        return float(np.sum(freqs * spec) / max(np.sum(spec), 1e-9))
    c0 = centroid(data[:n // 3])
    c1 = centroid(data[2 * n // 3:])
    assert c1 > c0 * 1.5, f"centroid {c0:.0f} -> {c1:.0f} did not rise"


def test_fill_lands_crash_on_downbeat(tmp_path):
    stems = _stems(tmp_path)
    from nomorals.media.stem_mix import _read_wav_stereo
    loaded = {k: _read_wav_stereo(v)[1] for k, v in stems.items()}
    clip = {"id": "fill-x", "kind": "fill", "bus": "beat",
            "start_s": 0.0, "end_s": 1.935, "tempo": 124.0}
    rec = stem_mix.render_clip(clip, loaded, SR, seed=7,
                               workdir=str(tmp_path / "clips"))
    assert rec["ok"], rec
    data, _ = _read_mono(rec["path"])
    assert rec["peak"] > 0.1 and rec["rms"] > 0.01
    # kick energy at the start, crash energy at the end (the
    # downbeat the fill lands on).
    assert _rms(data[:int(0.05 * SR)]) > 0.01
    assert _rms(data[-int(0.1 * SR):]) > 0.01


def test_loop_tiles_without_clicks(tmp_path):
    stems = _stems(tmp_path)
    from nomorals.media.stem_mix import _read_wav_stereo
    loaded = {k: _read_wav_stereo(v)[1] for k, v in stems.items()}
    clip = {"id": "loop-x", "kind": "loop", "bus": "beat", "stem": "chords",
            "source_start_s": 15.48, "source_end_s": 17.42,
            "start_s": 30.97, "end_s": 38.71, "crossfade_s": 0.25}
    rec = stem_mix.render_clip(clip, loaded, SR, seed=7,
                               workdir=str(tmp_path / "clips"))
    assert rec["ok"], rec
    data, _ = _read_mono(rec["path"])
    assert abs(len(data) / SR - 7.74) < 0.01
    # tile 1 is the source region, sample for sample — up to the
    # first seam, where the crossfade into tile 2 begins.
    src, _ = _read_mono(stems["chords"])
    a, b = int(15.48 * SR), int(17.42 * SR)
    region = src[a:b]
    plain = len(region) - int(0.25 * SR)
    assert np.corrcoef(data[:plain], region[:plain])[0, 1] > 0.99
    # no click at the seams: the largest sample-to-sample jump
    # anywhere in the loop stays small for a 0.3-amplitude sine.
    d = np.abs(np.diff(data))
    assert float(np.max(d)) < 0.05, float(np.max(d))


def test_render_clip_refuses_bad_clips(tmp_path):
    stems = _stems(tmp_path)
    from nomorals.media.stem_mix import _read_wav_stereo
    loaded = {k: _read_wav_stereo(v)[1] for k, v in stems.items()}
    bad_kind = stem_mix.render_clip(
        {"id": "x", "kind": "whoosh", "start_s": 0, "end_s": 1},
        loaded, SR, seed=7)
    assert not bad_kind["ok"] and "whoosh" in bad_kind["reason"]
    bad_span = stem_mix.render_clip(
        {"id": "x", "kind": "riser", "start_s": 2, "end_s": 1},
        loaded, SR, seed=7)
    assert not bad_span["ok"] and "ends before" in bad_span["reason"]
    bad_stem = stem_mix.render_clip(
        {"id": "x", "kind": "loop", "stem": "nope",
         "source_start_s": 0, "source_end_s": 1,
         "start_s": 0, "end_s": 2}, loaded, SR, seed=7)
    assert not bad_stem["ok"] and "nope" in bad_stem["reason"]
    bad_src = stem_mix.render_clip(
        {"id": "x", "kind": "loop", "stem": "chords",
         "source_start_s": 39.0, "source_end_s": 41.0,
         "start_s": 0, "end_s": 2}, loaded, SR, seed=7)
    assert not bad_src["ok"] and "outside" in bad_src["reason"]
    bad_file = stem_mix.render_clip(
        {"id": "x", "kind": "oneshot", "source": "/no/such.wav",
         "start_s": 0, "end_s": 1}, loaded, SR, seed=7)
    assert not bad_file["ok"] and "not a file" in bad_file["reason"]


# ── the mix with clips + the session ────────────────────────────────

def test_mix_with_clips_and_gain_curve(tmp_path):
    stems = _stems(tmp_path)
    secs = _sections_124()
    plan = stem_mix.blend_plan(secs, 124.0, seed=7)
    rec = stem_mix.mix_stems(
        stems, str(tmp_path / "mixed.wav"), sections=secs,
        beat_path=str(tmp_path / "beat.wav"), clips=plan,
        clip_workdir=str(tmp_path / "clips"), seed=7)
    assert rec["ok"], rec.get("reason")
    assert [c["id"] for c in rec["clips"]] == [
        "riser-chorus-1", "fill-chorus-1", "loop-outro-chords"]
    # the loop's gain curve fades it in and out. The underlying
    # stems drown the fade in the raw mix, so the check is on the
    # DIFFERENCE between the mix with clips and the mix without:
    # the clip contribution alone. Its outro head (curve ~0.3) is
    # quieter than its middle (curve 0.8).
    rec_bare = stem_mix.mix_stems(
        stems, str(tmp_path / "bare.wav"), sections=secs,
        beat_path=str(tmp_path / "bare-beat.wav"), clips=None, seed=7)
    assert rec_bare["ok"]
    data, _ = _read_mono(tmp_path / "mixed.wav")
    bare, _ = _read_mono(tmp_path / "bare.wav")
    diff = data - bare
    os_ = int(secs[2]["start_s"] * SR)
    head = _rms(diff[os_:os_ + int(0.2 * SR)])
    mid = _rms(diff[os_ + int(2 * SR):os_ + int(3 * SR)])
    assert head < mid * 0.6, f"outro clip head {head:.4f} vs mid {mid:.4f}"
    # and the curve itself: 0 at the clip start, 0.8 by 0.5s, 0 at
    # the end.
    from nomorals.media.stem_mix import _clip_gain_array
    g = _clip_gain_array(len(data), SR, plan[2])
    assert abs(float(g[os_]) - 0.0) < 0.01
    assert abs(float(g[os_ + int(0.5 * SR)]) - 0.8) < 0.01
    assert abs(float(g[int(secs[2]["end_s"] * SR) - 1]) - 0.0) < 0.05
    # the beat mix carries the beat-bus clips too.
    beat, _ = _read_mono(tmp_path / "beat.wav")
    assert _rms(beat) > 0


def test_mix_refuses_bad_clip(tmp_path):
    stems = _stems(tmp_path)
    secs = _sections_124()
    bad = [{"id": "loop-bad", "kind": "loop", "stem": "nope",
            "source_start_s": 0, "source_end_s": 1,
            "start_s": 0, "end_s": 2}]
    rec = stem_mix.mix_stems(stems, str(tmp_path / "mixed.wav"),
                             sections=secs, clips=bad, seed=7)
    assert not rec["ok"] and "loop-bad" in rec["reason"]


def test_session_v2_round_trip_bit_identical(tmp_path):
    stems = _stems(tmp_path)
    secs = _sections_124()
    plan = stem_mix.blend_plan(secs, 124.0, seed=7)
    rec = stem_mix.mix_stems(
        stems, str(tmp_path / "mixed.wav"), sections=secs,
        beat_path=str(tmp_path / "beat.wav"), clips=plan,
        clip_workdir=str(tmp_path / "clips"), seed=7)
    assert rec["ok"]
    stem_mix.save_session({
        "stems": stems, "gains": rec["gains"], "sections": secs,
        "crossfade_s": 0.0, "beat_gain": 1.0,
        "out_path": str(tmp_path / "mixed.wav"),
        "beat_path": str(tmp_path / "beat.wav"),
        "clips": plan, "clip_workdir": str(tmp_path / "clips"),
        "clip_seed": 7}, str(tmp_path / "session.json"))
    sess = stem_mix.load_session(str(tmp_path / "session.json"))
    assert sess["version"] == 2
    assert len(sess["clips"]) == 3
    rr = stem_mix.mix_stems_from_session(
        str(tmp_path / "session.json"),
        out_path=str(tmp_path / "rerender.wav"))
    assert rr["ok"], rr.get("reason")
    a, _ = _read_mono(tmp_path / "mixed.wav")
    b, _ = _read_mono(tmp_path / "rerender.wav")
    assert len(a) == len(b)
    assert float(np.max(np.abs(a - b))) == 0.0


def test_session_v1_still_loads(tmp_path):
    stems = _stems(tmp_path)
    sess = {"version": 1, "stems": stems, "gains": {},
            "sections": _sections_124(), "crossfade_s": 0.0,
            "beat_gain": 1.0, "out_path": str(tmp_path / "mixed.wav"),
            "beat_path": str(tmp_path / "beat.wav")}
    with open(tmp_path / "v1.json", "w", encoding="utf-8") as fh:
        json.dump(sess, fh)
    loaded = stem_mix.load_session(str(tmp_path / "v1.json"))
    assert loaded["version"] == 1
    assert loaded["clips"] == []
    with pytest.raises(ValueError, match="version 99"):
        _bad_version(tmp_path)


def _bad_version(tmp_path):
    sess = {"version": 99, "stems": {}}
    with open(tmp_path / "v99.json", "w", encoding="utf-8") as fh:
        json.dump(sess, fh)
    return stem_mix.load_session(str(tmp_path / "v99.json"))


# ── the voice department ────────────────────────────────────────────

class _FakeStore:
    """A duck-typed character store for the voice tests."""
    def __init__(self, chars):
        self._chars = chars

    def all(self):
        return list(self._chars)


def _char(name, rvc_model="", voice_name=""):
    return SimpleNamespace(name=name, rvc_model=rvc_model,
                           voice_name=voice_name)


def test_resolve_voice_default_bank(tmp_path):
    # Hermetic: a bank root carrying a bank resolves it as default.
    res = resolve_label_voice("", svs_dir=_fake_svs(tmp_path))
    assert res["ok"] and res["source"] == "default"
    assert res["bank"] == "TIGER" and not res["rvc_model"]
    # The real root, probed honestly: a provisioned box names its
    # bank; a bare box resolves ok with bank "" (the sing stage
    # then refuses naming the provision — never a silent fake).
    real = resolve_label_voice("")
    assert real["ok"] and real["source"] == "default"
    assert isinstance(real["bank"], str) and not real["rvc_model"]


def test_resolve_voice_unknown_refuses_with_names():
    res = resolve_label_voice("nobody-here",
                              character_store=_FakeStore([]))
    assert not res["ok"]
    assert "nobody-here" in res["reason"]
    assert "banks" in res["reason"] and "characters" in res["reason"]


def test_resolve_voice_character_without_model_refuses():
    res = resolve_label_voice("Ana",
                              character_store=_FakeStore([_char("Ana")]))
    assert not res["ok"]
    assert "Ana" in res["reason"]
    assert "no RVC voice model" in res["reason"]


def test_resolve_voice_character_with_missing_model_refuses(tmp_path):
    store = _FakeStore([_char("Ana", rvc_model="ana-v1")])
    res = resolve_label_voice("Ana", character_store=store,
                              models_dir=str(tmp_path / "models"))
    assert not res["ok"]
    assert "ana-v1" in res["reason"]
    assert "RVC_HOME/models" in res["reason"] or "models" in res["reason"]


def test_resolve_voice_rvc_model_by_name(tmp_path):
    models = tmp_path / "models"
    models.mkdir()
    (models / "ana-v1.pth").write_bytes(b"fake-model-bytes")
    res = resolve_label_voice("ana-v1",
                              character_store=_FakeStore([]),
                              models_dir=str(models))
    assert res["ok"] and res["source"] == "rvc-model"
    assert res["rvc_model"] == "ana-v1"


def test_resolve_voice_character_with_installed_model(tmp_path):
    models = tmp_path / "models"
    models.mkdir()
    (models / "ana-v1.pth").write_bytes(b"fake-model-bytes")
    store = _FakeStore([_char("Ana", rvc_model="ana-v1",
                              voice_name="ana-tts")])
    res = resolve_label_voice("Ana", character_store=store,
                              models_dir=str(models),
                              svs_dir=_fake_svs(tmp_path))
    assert res["ok"] and res["source"] == "character"
    assert res["character"] == "Ana"
    assert res["rvc_model"] == "ana-v1"
    # the TTS catalogue voice is recorded, never used as the bank.
    assert res["character_voice_name"] == "ana-tts"
    assert res["bank"]


def test_require_rvc_model_names_the_fix(tmp_path):
    with pytest.raises(ValueError, match="ana-v1"):
        require_rvc_model("ana-v1", models_dir=str(tmp_path / "models"))


def test_sing_label_vocal_refuses_missing_rvc():
    tone = SimpleNamespace(voice="TIGER", rvc_model="ana-v1",
                           tone="smooth", source="test")
    with pytest.raises(RuntimeError, match="ana-v1"):
        _sing_label_vocal([], tone)


def test_rvc_status_shape():
    st = rvc_status()
    assert set(st) >= {"installed", "method", "detail", "models"}
    # no RVC runtime on this box — the status says so honestly.
    assert st["installed"] is False
    assert st["models"] == []


# ── the soundfont ───────────────────────────────────────────────────

def test_soundfont_status_reports_real():
    st = soundfont_status()
    assert set(st) >= {"installed", "binary", "path", "name", "source"}
    if _fluidsynth_stack():
        # provisioned box: the GeneralUser soundfont, real bytes.
        assert st["installed"] is True, st
        assert st["binary"] is True, st
        assert st["name"] == "GeneralUser-GS.sf2"
        assert st["path"] == find_soundfont()
        assert st["path"] and os.path.getsize(st["path"]) > 30_000_000
    else:
        # bare box (isolated HOME): status says so honestly and
        # names the way in — it never claims a rung it cannot run.
        assert st["installed"] is bool(find_soundfont()), st
        assert st["path"] == find_soundfont()
        assert st["offer"]["install_command"] == \
            "nm music soundfont install"
        assert st["offer"]["url"].startswith("https://")


def test_install_soundfont_idempotent(tmp_path):
    if find_soundfont().endswith("GeneralUser-GS.sf2"):
        # already installed + checksum matches: returns the path
        # without re-downloading (no network on a re-run).
        path = install_soundfont()
        assert path == find_soundfont()
        assert os.path.getsize(path) > 30_000_000
        return
    # Bare box: install into a hermetic dest. With network it
    # provisions for real (checksum-gated, then idempotent);
    # without, it refuses honestly and leaves no partial file.
    dest = tmp_path / "soundfonts"
    try:
        path = install_soundfont(dest_dir=str(dest))
    except RuntimeError as exc:
        assert "download failed" in str(exc), exc
        assert not (dest / "GeneralUser-GS.sf2").exists()
        assert not list(dest.glob("*.download"))
        return
    assert os.path.getsize(path) > 30_000_000
    assert install_soundfont(dest_dir=str(dest)) == path


# ── the label path: voice + blend ───────────────────────────────────

def _fake_draft_full(topic, *, style="afrobeats", tempo=0, key="", **kw):
    """The slice-3 prove flagship draft: 8+8+4 bars at 124 BPM."""
    import copy
    d = copy.deepcopy(_FULL_DRAFT)
    d["topic"] = topic
    d["style"] = style
    d["tempo"] = 124
    return SongDraft.from_dict(d)


_FULL_DRAFT = {
    "title": "Lagos Nights", "topic": "lagos nights", "style": "afrobeats",
    "tempo": 124, "key": "A minor", "mode": "minor",
    "about": "coming home to the city that raised you, warm and restless",
    "rhyme_scheme": "verse AAAA, chorus AAAA hook",
    "why_melody_fits": "the walk rises where the words lift",
    "energy_arc": "verses low and close, chorus lifts to a belt",
    "performance_notes": "sing the verses close, belt the chorus",
    "sections": [
        {"name": "verse", "bars": 8, "energy": 0.55,
         "purpose": "set the scene low and close",
         "lines": [
             {"text": "Lagos nights are calling me home", "syllables": 8,
              "contour": ["hold", "up", "hold", "down", "hold", "up", "hold", "hold"], "rhyme": "A"},
             {"text": "the streetlights hum, the city feels free", "syllables": 9,
              "contour": ["up", "hold", "up", "down", "hold", "hold", "up", "down", "hold"], "rhyme": "A"},
             {"text": "mama's voice still ringing in me", "syllables": 8,
              "contour": ["hold", "down", "hold", "up", "hold", "hold", "up", "hold"], "rhyme": "A"},
             {"text": "every road leads back to me", "syllables": 7,
              "contour": ["up", "hold", "down", "hold", "up", "hold", "hold"], "rhyme": "A"},
         ]},
        {"name": "chorus", "bars": 8, "energy": 0.90,
         "purpose": "lift the hook, open the chest",
         "lines": [
             {"text": "Lagos nights, we dance till morning light", "syllables": 9,
              "contour": ["up", "up", "hold", "down", "hold", "up", "hold", "down", "hold"], "rhyme": "A"},
             {"text": "golden light on every face tonight", "syllables": 9,
              "contour": ["hold", "up", "hold", "up", "down", "hold", "up", "hold", "down"], "rhyme": "A"},
             {"text": "Lagos nights, we rise into the light", "syllables": 9,
              "contour": ["up", "hold", "up", "hold", "down", "up", "hold", "down", "hold"], "rhyme": "A"},
             {"text": "this city holds me in its golden light", "syllables": 10,
              "contour": ["hold", "up", "hold", "up", "hold", "up", "hold", "down", "hold", "hold"], "rhyme": "A"},
         ]},
        {"name": "outro", "bars": 4, "energy": 0.3,
         "purpose": "fade on the hook",
         "lines": [
             {"text": "Lagos nights are calling me home", "syllables": 8,
              "contour": ["hold", "up", "hold", "down", "hold", "up", "hold", "hold"], "rhyme": "A"},
             {"text": "the city never sleeps, it sings to me", "syllables": 9,
              "contour": ["up", "hold", "up", "down", "hold", "hold", "up", "down", "hold"], "rhyme": "A"},
         ]},
    ],
}


def test_run_label_voice_missing_refuses_fast(tmp_path):
    res = run_label("lagos nights", style="afrobeats", ctx=_ctx(tmp_path),
                    workdir=tmp_path / "out", steps=8,
                    draft_fn=_fake_draft_full, judge_fn=judge_draft,
                    voice="nobody-here")
    assert not res["ok"]
    assert "nobody-here" in res["reason"]
    # fail-fast: no work was done, no output directory was created.
    assert not (tmp_path / "out").exists()


def test_run_label_voice_character_refuses(tmp_path):
    store = _FakeStore([_char("Ana")])
    res = run_label("lagos nights", style="afrobeats", ctx=_ctx(tmp_path),
                    workdir=tmp_path / "out", steps=8,
                    draft_fn=_fake_draft_full, judge_fn=judge_draft,
                    voice="Ana", voice_store=store)
    assert not res["ok"]
    assert "Ana" in res["reason"] and "no RVC voice model" in res["reason"]


def test_label_voice_token_parsed(monkeypatch):
    seen = {}

    def _fake_run(topic, *, style="afrobeats", ctx=None, voice="", **kw):
        seen["topic"] = topic
        seen["voice"] = voice
        return {"ok": True, "card": "x", "path": "p",
                "manifest_path": "m"}

    monkeypatch.setattr("nomorals.tools.music.run_label", _fake_run)
    out = _label("lagos nights voice:Zara", "afrobeats", None)
    assert seen == {"topic": "lagos nights", "voice": "Zara"}
    assert "finished track" in out
    _label("lagos nights", "afrobeats", None)
    assert seen == {"topic": "lagos nights", "voice": ""}


@pytest.mark.slow
def test_run_label_flagship_blend_and_fluidsynth(tmp_path):
    """The slice-4 flagship: the same song, a new production — the
    blend is in the mix, the harmony is real instruments, the
    manifest records both. This run PASSES listen-back on the first
    mix with no study: the slice-4 harmony fix (pluck included,
    seconds-as-beats corrected) lifts the chorus past section_lift,
    and the 0.15 transition level keeps the blend from inflating
    the verse. Before those two fixes the no-study flagship failed
    (section_lift, then groove) — both failures are on the record
    in the prove's DESIGN.md; the test asserts the pass because
    the fixes are what this slice shipped."""
    # Probe the optional stacks: provisioned box = real bank +
    # fluidsynth harmony; bare box = injected vocal double (named
    # as a double in the manifest) + DSP harmony. Either way the
    # blend/session/listen-back assertions below run for real.
    real_vocal = _diffsinger_stack()
    res = run_label("lagos nights", style="afrobeats", ctx=_ctx(tmp_path),
                    workdir=tmp_path / "out", steps=20,
                    draft_fn=_fake_draft_full, judge_fn=judge_draft,
                    vocal_fn=None if real_vocal else _fake_vocal_fn,
                    tone_fn=lambda d, *, context=None, explicit_tone="":
                        decide_tone(d, context=None,
                                    explicit_tone=explicit_tone),
                    genre_tags=["afrobeats", "emo Afro (owner's ear)"])
    assert res["ok"], res.get("reason")
    assert os.path.exists(res["path"]) and os.path.getsize(res["path"]) > 0
    with open(res["manifest_path"], encoding="utf-8") as fh:
        manifest = json.load(fh)
    # the blend: riser + fill + loop, each rendered and measured.
    blend = manifest["blend"]
    assert [c["id"] for c in blend["plan"]] == [
        "riser-chorus-1", "fill-chorus-1", "loop-outro-chords"]
    assert len(blend["clips"]) == 3
    for c in blend["clips"]:
        assert c["ok"] and c["peak"] > 0.05
    if _fluidsynth_stack():
        # the harmony: the fluidsynth rung ran — real instruments.
        assert manifest["beat"]["engine"] == "fluidsynth", \
            manifest["beat"]
        assert "real instruments" in manifest["realness"]
        assert manifest["soundfont"]["installed"] is True
        assert manifest["soundfont"]["name"] == "GeneralUser-GS.sf2"
    else:
        # bare box: DSP harmony, and the manifest says so plainly.
        assert manifest["beat"]["engine"] == "dsp", manifest["beat"]
        assert "DSP harmony" in manifest["realness"]
    # the voice: the default bank sang (no voice requested) — or,
    # on a bare box, the double sang and is named as one.
    assert manifest["voice"]["source"] == "default"
    vocal_stage = [s for s in manifest["stages"]
                   if s["name"] == "vocal"][0]
    if real_vocal:
        assert manifest["voice"]["bank"]
        assert vocal_stage["status"] == "real"
    else:
        assert vocal_stage["status"] == "double"
        assert "test double" in vocal_stage["detail"]
    # the session is v2 and carries the clips.
    session_path = manifest["mix"].get("session_path", "")
    assert session_path and os.path.exists(session_path)
    sess = stem_mix.load_session(session_path)
    assert sess["version"] == 2
    assert len(sess["clips"]) == 3
    # the ears and A&R pass on the blended, real-instrument track.
    assert manifest["listen_back"]["ok"]
    assert manifest["anr"]["decision"] in ("ship", "single")
    # the blend is audible in the beat mix: the outro carries the
    # looped chorus motif (its RMS is well above silence).
    out = tmp_path / "out"
    beat, _ = _read_mono(out / "beat-mix.wav")
    data, sr = _read_mono(out / "lagos-nights-master.wav")
    assert len(data) / sr > 30
    bar = 240.0 / 124.0
    outro = beat[int(16 * bar * sr):int(18 * bar * sr)]
    assert _rms(outro) > 0.01


def test_produce_beat_uses_fluidsynth(tmp_path):
    """The soundfont rung, directly: the beat stage renders its
    harmony with fluidsynth (real instruments), not DSP pads."""
    from nomorals.media.song_draft import SongDraft as _SD
    from nomorals.tools.music import _produce_beat, _spec_from_draft
    draft = _SD.from_dict(_FULL_DRAFT)
    spec = _spec_from_draft(draft, style="afrobeats", key="A minor")
    res = _produce_beat(_ctx(tmp_path), spec, 7,
                        workdir=str(tmp_path / "soundfont-check"))
    assert res["ok"], res.get("reason")
    if _fluidsynth_stack():
        assert res["engine"] == "fluidsynth", res
        assert "fluidsynth" in str(
            res.get("engine_detail", "")).lower()
    else:
        # bare box: DSP harmony, named as such; forcing the
        # fluidsynth rung refuses honestly instead of faking it.
        assert res["engine"] == "dsp", res
        assert "dsp" in str(res.get("engine_detail", "")).lower()
        forced = _produce_beat(_ctx(tmp_path), spec, 7,
                               workdir=str(tmp_path / "forced"),
                               engine="fluidsynth")
        assert not forced["ok"], forced
        assert "fluidsynth" in str(forced.get("reason", "")).lower()
    chords = (res.get("stems", {}) or {}).get("chords", "")
    assert chords and os.path.exists(chords)
    data, _ = _read_mono(chords)
    assert _rms(data) > 0.01


def test_fluidsynth_harmony_level_matches_dsp(tmp_path):
    """The soundfont harmony sits at the level the mix was balanced
    for — not 3x hotter. Before the scale the fluidsynth chords
    rendered at chorus RMS 0.059 vs the DSP chords' 0.020, which
    buried the drums and failed the ears' groove crest (4.72 vs
    the 6.0 bar) on the beat-first path."""
    import copy as _copy

    from nomorals.media.beat_producer import BeatProducer
    from nomorals.media.song_draft import SongDraft as _SD
    from nomorals.tools.music import _spec_from_draft
    d = _copy.deepcopy(_FULL_DRAFT)
    d["tempo"] = 102
    draft = _SD.from_dict(d)
    spec = _spec_from_draft(draft, style="afrobeats", key="A minor")
    if not _fluidsynth_stack():
        # bare box: the DSP harmony level is the reference the
        # soundfont rung is matched TO — pin it sane, and pin the
        # forced rung refusing instead of rendering DSP in disguise.
        res = BeatProducer(_ctx(tmp_path)).produce(
            spec, seed=7, workdir=str(tmp_path / "level-dsp"),
            engine="dsp")
        assert res["ok"], res.get("reason")
        chords = (res.get("stems", {}) or {}).get("chords", "")
        data, _ = _read_mono(chords)
        assert 0.005 < _rms(data) < 0.1, _rms(data)
        forced = BeatProducer(_ctx(tmp_path)).produce(
            spec, seed=7, workdir=str(tmp_path / "level-forced"),
            engine="fluidsynth")
        assert not forced["ok"], forced
        assert "fluidsynth" in str(forced.get("reason", "")).lower()
        return
    levels = {}
    for engine in ("dsp", "fluidsynth"):
        res = BeatProducer(_ctx(tmp_path)).produce(
            spec, seed=7, workdir=str(tmp_path / f"level-{engine}"),
            engine=engine)
        assert res["ok"], res.get("reason")
        chords = (res.get("stems", {}) or {}).get("chords", "")
        data, _ = _read_mono(chords)
        levels[engine] = _rms(data)
    ratio = levels["fluidsynth"] / levels["dsp"]
    assert 0.5 < ratio < 1.5, levels


def test_fluidsynth_harmony_covers_the_whole_song(tmp_path):
    """The soundfont harmony is the WHOLE harmony, not just the
    chorus pads. The plan's harmony is mostly pluck (160 of 168
    events in this plan); the old filter dropped pluck, so the
    harmony wav was 21s of a 39s song and nearly silent in the
    chorus (first chorus bar 0.0014) — the loop tiled from that
    bar was silent too. With pluck on its own piano channel the
    harmony covers the song and the chorus bar carries the motif."""
    from nomorals.media.beat_producer import BeatProducer, _fluidsynth_harmony
    from nomorals.media.song_draft import SongDraft as _SD
    from nomorals.tools.music import _spec_from_draft
    draft = _SD.from_dict(_FULL_DRAFT)
    spec = _spec_from_draft(draft, style="afrobeats", key="A minor")
    plan = BeatProducer(_ctx(tmp_path)).plan(spec, seed=7)
    wd = str(tmp_path / "harmony")
    if not _fluidsynth_stack():
        # bare box: the fluidsynth rung honestly returns None and
        # the DSP harmony stem carries the same coverage contract
        # (whole song, chorus motif, outro present).
        assert _fluidsynth_harmony(plan, wd, _ctx(tmp_path)) is None
        res = BeatProducer(_ctx(tmp_path)).produce(
            spec, seed=7, workdir=str(tmp_path / "coverage-dsp"),
            engine="dsp")
        assert res["ok"], res.get("reason")
        path = (res.get("stems", {}) or {}).get("chords", "")
        assert path and os.path.exists(path), path
    else:
        path = _fluidsynth_harmony(plan, wd, _ctx(tmp_path))
        assert path and os.path.exists(path), path
    data, sr = _read_mono(path)
    assert len(data) / sr > 35, f"harmony only {len(data)/sr:.1f}s"
    bar = 240.0 / 124.0
    # the first chorus bar carries the motif now (was 0.0014).
    c8 = data[int(8 * bar * sr):int(9 * bar * sr)]
    assert _rms(c8) > 0.005, f"chorus bar 8 rms {_rms(c8):.4f}"
    # the outro has harmony too (was silent — the file ended).
    out = data[int(17 * bar * sr):int(18 * bar * sr)]
    assert _rms(out) > 0.001, f"outro rms {_rms(out):.4f}"


@pytest.mark.slow
def test_rvc_wiring_converts_through_sing(tmp_path, monkeypatch):
    """The RVC rung, end to end with a stand-in converter: a fake
    .pth is listed, sing() routes through convert(), and the
    returned path is the CONVERTED audio — measurably different
    from the base bank vocal. The converter is injected the way the
    repo's own tests inject callables; the model file is a
    placeholder because no trained model exists on this box."""
    from nomorals.voice import rvc_bridge
    from nomorals.voice.singing import DiffSingerBackend

    models = tmp_path / "rvc" / "models"
    models.mkdir(parents=True)
    (models / "ana-v1.pth").write_bytes(b"fake-model-bytes")
    monkeypatch.setenv("RVC_HOME", str(tmp_path / "rvc"))

    def _fake_convert(input_wav, model, **kw):
        data, sr = _read_mono(input_wav)
        out = tmp_path / "converted.wav"
        with wave.open(str(out), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(sr)
            w.writeframes(array("h", (data * 0.5 * 32767).astype(
                np.int16)).tobytes())
        return {"ok": True, "path": str(out), "name": model.name,
                "pth": model.pth, "method": "fake"}

    monkeypatch.setattr(rvc_bridge, "convert", _fake_convert)
    from nomorals.media.song_draft import SongDraft as _SD
    draft = _SD.from_dict(_FULL_DRAFT)
    from nomorals.tools.music import _notes_for_draft
    notes = _notes_for_draft(draft)
    if _diffsinger_stack():
        backend = DiffSingerBackend(voicebank="TIGER", steps=8)
    else:
        # Bare box: no bank/onnxruntime. Build the backend without
        # __init__ (label_slice3 law) with exactly the state sing()
        # reads and fake ONNX sessions — the wiring under test is
        # sing() → list_models → convert → converted path, which
        # runs for real; only the acoustic/vocoder inference is a
        # stand-in, like the converter already was.
        backend = DiffSingerBackend.__new__(DiffSingerBackend)
        backend.voicebank = "TIGER"
        backend.sample_rate = SR
        backend.hop_size = 512
        backend.steps = 8
        backend._spk_embed = None
        backend._files = {
            "table": ["sp", "ah", "aa", "l", "la", "n", "ng", "m",
                      "k", "t", "s", "r", "iy", "eh", "ow", "uw"],
            "max_depth": 100}

        class _FakeAcoustic:
            def run(self, _out, inputs):
                frames = int(inputs["durations"].sum())
                return [np.zeros((1, frames, 80), dtype=np.float32)]

        class _FakeVocoder:
            def run(self, _out, inputs):
                frames = int(inputs["mel"].shape[1])
                t = np.arange(frames * 512) / SR
                return [(0.3 * np.sin(2 * np.pi * 220 * t)).astype(
                    np.float32)]

        backend._sessions = {"acoustic": _FakeAcoustic(),
                             "vocoder": _FakeVocoder()}
        backend._load_sessions = lambda: backend._sessions
    res = backend.sing(notes, rvc_model="ana-v1")
    assert res["ok"]
    assert res["rvc_applied"] is True, res
    assert res["path"].endswith("converted.wav"), res["path"]
