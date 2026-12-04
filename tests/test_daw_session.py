"""One DAW session (all-crafts lane 2) — failing-first tests.

The label's stem mix and the movie's narration/bed mix both run
through the SoundCraft session (SessionDocument + MixEngine); the
label's second session model in stem_mix.py and the film path's
beside-the-session mix are gone. Run against pristine and these
fail — the session builder, the one-pole-HP insert and the movie
session mix do not exist there.
"""
import hashlib
import math
import os
import sys
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

SR = 44100


def _sine_stereo(path, freq, dur=2.0, amp=8000, pulses=None):
    """A synthetic stereo stem: sine at freq, or kick pulses."""
    n = int(dur * SR)
    t = np.arange(n) / SR
    if pulses is not None:
        sig = np.zeros(n)
        for p in pulses:
            i0 = int(p * SR)
            i1 = min(n, i0 + int(0.08 * SR))
            env = np.exp(-np.arange(i1 - i0) / (0.02 * SR))
            sig[i0:i1] += env * np.sin(2 * np.pi * 55 * np.arange(i1 - i0) / SR)
        sig = sig * amp
    else:
        sig = amp * np.sin(2 * np.pi * freq * t)
    stereo = np.empty(n * 2, dtype=np.int16)
    stereo[0::2] = sig.astype(np.int16)
    stereo[1::2] = sig.astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(stereo.tobytes())
    return path


def _sine_mono(path, freq, dur=2.0, sr=22050, amp=8000, windows=None):
    """A synthetic mono wav: sine at freq, or bursts in windows."""
    n = int(dur * sr)
    t = np.arange(n) / sr
    if windows is not None:
        sig = np.zeros(n)
        for a, b in windows:
            i0, i1 = int(a * sr), min(n, int(b * sr))
            sig[i0:i1] = np.sin(2 * np.pi * freq * np.arange(i1 - i0) / sr)
        sig = sig * amp
    else:
        sig = amp * np.sin(2 * np.pi * freq * t)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(sig.astype(np.int16).tobytes())
    return path


def _read_stereo(path):
    with wave.open(path, "rb") as w:
        n = w.getnframes()
        raw = w.readframes(n)
        data = np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768.0
        return data.reshape(-1, 2), w.getframerate()


def _read_mono(path):
    with wave.open(path, "rb") as w:
        n = w.getnframes()
        raw = w.readframes(n)
        data = np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768.0
        if w.getnchannels() == 2:
            data = data.reshape(-1, 2).mean(axis=1)
        return data, w.getframerate()


def _rms(x):
    x = np.asarray(x, dtype=np.float64)
    return float(np.sqrt(np.mean(x ** 2))) if len(x) else 0.0


def _stems(tmp_path):
    drums = _sine_stereo(str(tmp_path / "drums.wav"), 0,
                         pulses=[0.2, 0.7, 1.2, 1.7])
    bass = _sine_stereo(str(tmp_path / "bass.wav"), 55, dur=2.0)
    chords = _sine_stereo(str(tmp_path / "chords.wav"), 440, dur=2.0)
    voc = _sine_stereo(str(tmp_path / "voc.wav"), 660, dur=2.0)
    return {"drums": drums, "bass": bass, "chords": chords, "vocals": voc}


# ── the label session ────────────────────────────────────────────────

def test_label_session_has_one_track_pair_per_stem(tmp_path):
    """A stereo stem becomes two mono tracks panned hard L/R — the
    session carries stereo exactly through the mono-source engine."""
    from nomorals.media.sound.label import build_label_session
    from nomorals.media.stem_mix import _read_wav_stereo

    paths = _stems(tmp_path)
    loaded = {}
    for name, p in paths.items():
        _sr, data = _read_wav_stereo(p)
        loaded[name] = data
    doc, plan = build_label_session(loaded, sr=SR, sections=[])
    assert doc.sample_rate == SR
    assert len(doc.tracks) == 8, [t.name for t in doc.tracks]
    pans = {(t.name, t.pan) for t in doc.tracks}
    for stem in ("drums", "bass", "chords", "vocals"):
        assert (f"{stem} L", -1.0) in pans, pans
        assert (f"{stem} R", 1.0) in pans, pans
    assert doc.length_samples() == 2 * SR
    assert sorted(plan["vocal_track_ids"]) == sorted(
        t.id for t in doc.tracks if t.name.startswith("vocals"))


def test_label_session_vocal_tracks_carry_highpass_insert(tmp_path):
    """The vocal's one-pole rumble filter is an insert on the vocal
    tracks — not baked into the source, not a second DSP path."""
    from nomorals.media.sound.label import build_label_session
    from nomorals.media.stem_mix import _read_wav_stereo

    paths = _stems(tmp_path)
    loaded = {n: _read_wav_stereo(p)[1] for n, p in paths.items()}
    doc, _plan = build_label_session(loaded, sr=SR, sections=[])
    for track in doc.tracks:
        if track.name.startswith("vocals"):
            kinds = [s.get("kind") for s in track.inserts]
            assert "one-pole-highpass" in kinds, (track.name, kinds)
        else:
            kinds = [s.get("kind") for s in track.inserts]
            assert "one-pole-highpass" not in kinds, (track.name, kinds)


def test_one_pole_highpass_matches_stem_mix_filter():
    """The insert IS the label's vocal filter — same coefficients,
    same output, so the session mix keeps the vocal's rumble out
    exactly the way the old mixer did."""
    import numpy as np

    from nomorals.media.sound import OnePoleHighpass
    from nomorals.media.stem_mix import _one_pole

    rng = np.random.default_rng(7)
    sig = rng.standard_normal(44100) * 0.3
    sig += 0.4  # DC rumble the filter must remove
    plugin = OnePoleHighpass(alpha=0.995)
    out = plugin.process(sig, SR)
    expect = _one_pole(sig[:, None], 0.995, highpass=True)[:, 0]
    np.testing.assert_allclose(out, expect, atol=1e-12)
    assert abs(float(np.mean(out))) < 0.01, "DC survives the filter"


def test_session_editor_add_clip_samples(tmp_path):
    """Clips can be built from arrays, not only from files — the
    session builder needs no temp wavs to lay stems down."""
    import numpy as np

    from nomorals.media.sound import MixEngine, SessionDocument, SessionEditor

    doc = SessionDocument.create(sample_rate=SR)
    ed = SessionEditor(doc)
    tid = ed.add_track("tone")
    sig = (0.5 * np.sin(2 * np.pi * 440 * np.arange(SR) / SR))
    cid = ed.add_clip_samples(tid, "tone", sig, SR)
    assert doc.clip(cid).duration == SR
    engine = MixEngine(doc)
    left, right, _rep = engine.render(0, SR)
    # centre pan: each side gets 1/sqrt(2) of the mono source
    np.testing.assert_allclose(left, sig / math.sqrt(2.0), atol=2e-4)


def test_label_session_stems_survive_mute(tmp_path):
    """Every stem stays addressable after the mix: muting the drums
    removes exactly the drums — the session is a mix, not a bounce."""
    import numpy as np

    from nomorals.media.sound import MixEngine, SessionEditor
    from nomorals.media.sound.label import build_label_session
    from nomorals.media.stem_mix import _read_wav_stereo

    paths = _stems(tmp_path)
    loaded = {n: _read_wav_stereo(p)[1] for n, p in paths.items()}
    doc, plan = build_label_session(loaded, sr=SR, sections=[])
    engine = MixEngine(doc)
    left, _r, _rep = engine.render(0, doc.length_samples())
    full = left.copy()
    ed = SessionEditor(doc)
    for tid in plan["stem_track_ids"]["drums"]:
        ed.mute_track(tid)
    engine2 = MixEngine(doc)
    left2, _r2, _rep2 = engine2.render(0, doc.length_samples())
    drums_only = full - left2
    # the removed part is the drums stem at its track gain (1.0) —
    # it correlates ~1 with the drums source, left channel
    drums = loaded["drums"][:, 0]
    drums = drums[:len(drums_only)]
    corr = float(np.corrcoef(drums_only[:len(drums)], drums)[0, 1])
    assert corr > 0.99, f"muted drums removed something else: corr {corr}"
    assert _rms(left2) < _rms(full), "muting drums did not quiet the mix"


def test_label_mix_renders_bit_identical(tmp_path):
    """The same session renders byte-identical twice — the session
    is data, the render is deterministic."""
    from nomorals.media.stem_mix import mix_stems

    paths = _stems(tmp_path)
    out1 = str(tmp_path / "mix1.wav")
    out2 = str(tmp_path / "mix2.wav")
    rec1 = mix_stems(paths, out1, sections=[
        {"name": "verse", "start_s": 0.0, "end_s": 1.0},
        {"name": "chorus", "start_s": 1.0, "end_s": 2.0}])
    rec2 = mix_stems(paths, out2, sections=[
        {"name": "verse", "start_s": 0.0, "end_s": 1.0},
        {"name": "chorus", "start_s": 1.0, "end_s": 2.0}])
    assert rec1["ok"] and rec2["ok"], (rec1, rec2)
    h1 = hashlib.md5(Path(out1).read_bytes()).hexdigest()
    h2 = hashlib.md5(Path(out2).read_bytes()).hexdigest()
    assert h1 == h2, "same session rendered two different mixes"
    b1 = hashlib.md5(Path(rec1["beat_path"]).read_bytes()).hexdigest()
    b2 = hashlib.md5(Path(rec2["beat_path"]).read_bytes()).hexdigest()
    assert b1 == b2, "same session rendered two different beat mixes"


def test_label_mix_engine_is_session(tmp_path):
    """The mix record names the mixer that rendered it — the
    session now, not the retired stem-mix engine."""
    from nomorals.media.stem_mix import mix_stems

    paths = _stems(tmp_path)
    rec = mix_stems(paths, str(tmp_path / "mix.wav"))
    assert rec["ok"], rec
    assert rec.get("engine") == "soundcraft-session", f"mix record: {rec}"


# ── the movie session ────────────────────────────────────────────────

def _movie_inputs(tmp_path):
    narration = _sine_mono(str(tmp_path / "narr.wav"), 300, dur=4.0,
                           windows=[(0.5, 1.5), (2.5, 3.5)])
    bed = _sine_mono(str(tmp_path / "bed.wav"), 110, dur=4.0)
    return narration, bed


def test_movie_session_ducks_bed_under_speech(tmp_path):
    """The bed dips under the narration and comes back — the duck
    is a lane on the bed track now, not a beside-the-session mix."""
    from nomorals.media.sound.movie import mix_movie_audio

    narr, bed = _movie_inputs(tmp_path)
    res = mix_movie_audio(
        [{"path": narr, "at": 0.0, "gain": 1.0},
         {"path": bed, "at": 0.0, "gain": 0.5}],
        duration_s=4.0, workdir=str(tmp_path / "work"),
        ducking={"bed_index": 1, "speech": [(0.5, 1.5), (2.5, 3.5)],
                 "duck_gain": 0.25})
    assert res["ok"], res
    mono, sr = _read_mono(res["mixed_path"])
    # the bed is a 110 Hz tone, the narration a 300 Hz tone — measure
    # the bed's own band (FFT magnitude at 110 Hz) under speech vs
    # outside it: the duck is the bed dipping, not the mix going
    # quiet (the narration is loudest exactly where the bed dips).
    def _band(x, freq):
        spec = np.abs(np.fft.rfft(np.hanning(len(x)) * x))
        freqs = np.fft.rfftfreq(len(x), 1.0 / sr)
        return float(spec[int(np.argmin(np.abs(freqs - freq)))])
    under = mono[int(0.7 * sr):int(1.3 * sr)]
    outside = mono[int(1.8 * sr):int(2.4 * sr)]
    ratio = _band(under, 110.0) / max(_band(outside, 110.0), 1e-9)
    assert ratio < 0.5, (
        f"bed does not duck: 110 Hz band under speech is {ratio:.2f}x "
        "the outside level (duck_gain 0.25 should give ~0.25x)")
    assert res.get("duck_db", 0.0) > 3.0, (
        f"duck depth {res.get('duck_db')} dB — the bed barely dips")


def test_movie_session_loudness_normalized(tmp_path):
    """The session mix is normalised to broadcast loudness by the
    film loudness stage — the session calls it, it does not sit
    beside it."""
    from nomorals.media.sound.movie import mix_movie_audio

    narr, bed = _movie_inputs(tmp_path)
    res = mix_movie_audio(
        [{"path": narr, "at": 0.0, "gain": 1.0},
         {"path": bed, "at": 0.0, "gain": 0.5}],
        duration_s=4.0, workdir=str(tmp_path / "work"),
        ducking={"bed_index": 1, "speech": [(0.5, 1.5), (2.5, 3.5)],
                 "duck_gain": 0.25})
    assert res["ok"], res
    loud = res["loudness"]
    assert abs(float(loud["integrated"]) - (-14.0)) <= 1.0, (
        f"integrated loudness {loud}")
    assert float(loud["true_peak"]) <= -1.0, f"true peak {loud}"
