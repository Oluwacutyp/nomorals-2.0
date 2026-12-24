"""Tests for the Devon Music Label slice 3.

The join (pipelines A+B become one label path), A&R judgement, a real
catalogue, stems mixing, and the chorus pitch-stability pass.

Failing-first: every test here names the slice-3 behaviour that does
not exist on the base — run against pristine and they fail.
"""
import math
import os
import sys
import wave
from array import array

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from nomorals.voice.singing import Note, _f0_curve  # noqa: E402

# ── pitch stability: the chorus wobble ──────────────────────────────
# The slice-2 vocal measures chorus median 25 cents (windowed F0) with
# 12/35 notes past 50 cents. The F0 curve the model is fed carries a
# ±30-cent vibrato on belted notes (61c peak-to-peak in the body) plus
# a 200-cent portamento scoop into every interval change. The curve's
# body median is already on pitch (±4c) — the wobble is the SWING, not
# the centre. The pass caps the swing and ramps the vibrato in.

def _belted_notes():
    """Chorus-like notes: 0.5 s each, vibrato 1.26, tension 0.70 — the
    flagship's smooth-chorus shape after apply_tone."""
    return [Note(midi=67, duration_s=0.52, lyric="we",
                 dynamics=0.9, tension=0.70, vibrato=1.26),
            Note(midi=65, duration_s=0.52, lyric="dance",
                 dynamics=0.9, tension=0.70, vibrato=1.26),
            Note(midi=67, duration_s=0.52, lyric="till",
                 dynamics=0.9, tension=0.70, vibrato=1.26),
            Note(midi=69, duration_s=0.52, lyric="light",
                 dynamics=0.9, tension=0.70, vibrato=1.26)]


def _body_swing(curve, notes, sr=44100, hop=512):
    """Peak-to-peak cents swing in the note bodies (25%-85%)."""
    out = []
    pos = 0
    for n in notes:
        frames = max(1, int(n.duration_s * sr / hop))
        body = curve[pos:pos + frames]
        pos += frames
        if n.lyric in ("SP", "-"):
            continue
        target = 440.0 * 2.0 ** ((n.midi - 69) / 12.0)
        a = int(len(body) * 0.25)
        b = max(a + 1, int(len(body) * 0.85))
        vals = [1200 * math.log2(f / target) for f in body[a:b] if f > 0]
        if vals:
            out.append(max(vals) - min(vals))
    return out


def test_pitch_body_swing_capped():
    curve = _f0_curve(_belted_notes(), 44100, 512)
    swings = _body_swing(curve, _belted_notes())
    assert swings, "no body frames measured"
    assert max(swings) <= 40.0, (
        f"chorus body swing {max(swings):.0f}c — the vibrato wobbles "
        "the note; the pass caps it at 40c peak-to-peak (±20c)")


def test_pitch_body_median_on_pitch():
    curve = _f0_curve(_belted_notes(), 44100, 512)
    pos = 0
    for n in _belted_notes():
        frames = max(1, int(n.duration_s * 44100 / 512))
        body = curve[pos:pos + frames]
        pos += frames
        target = 440.0 * 2.0 ** ((n.midi - 69) / 12.0)
        a = int(len(body) * 0.25)
        b = max(a + 1, int(len(body) * 0.85))
        vals = sorted(1200 * math.log2(f / target)
                      for f in body[a:b] if f > 0)
        med = vals[len(vals) // 2]
        assert abs(med) <= 10.0, f"body median {med:+.0f}c off pitch"


def test_pitch_vibrato_ramps_in():
    """Vibrato starts small and grows — a short note stays mostly
    straight instead of wobbling at full depth from its first frames."""
    notes = [Note(midi=67, duration_s=1.2, lyric="hold",
                  dynamics=0.9, tension=0.70, vibrato=1.26)]
    curve = _f0_curve(notes, 44100, 512)
    target = 440.0 * 2.0 ** ((67 - 69) / 12.0)
    cents = [1200 * math.log2(f / target) for f in curve if f > 0]
    # first 0.15 s of the sustained part vs the last 0.3 s: without a
    # ramp the vibrato is already at full depth at onset, so the early
    # swing equals the late swing; with a ramp it is half or less.
    early = cents[int(0.25 * len(cents)):int(0.375 * len(cents))]
    late = cents[int(0.75 * len(cents)):]
    early_swing = max(early) - min(early)
    late_swing = max(late) - min(late)
    assert early_swing <= 0.5 * late_swing, (
        f"vibrato does not ramp in: early swing {early_swing:.0f}c vs "
        f"late {late_swing:.0f}c")


def test_pitch_glide_bounded():
    """The portamento scoop into a note never spans more than 80 ms —
    a 600-cent jump does not swoop through the note's whole attack."""
    notes = [Note(midi=69, duration_s=0.5, lyric="a",
                  dynamics=0.9, tension=0.5, vibrato=0.5),
             Note(midi=63, duration_s=0.47, lyric="this",
                  dynamics=0.9, tension=0.70, vibrato=1.26)]
    curve = _f0_curve(notes, 44100, 512)
    # frames of the second note before it settles within 25 cents
    hop, sr = 512, 44100
    first = max(1, int(0.5 * sr / hop))
    second = curve[first:]
    target = 440.0 * 2.0 ** ((63 - 69) / 12.0)
    settle = None
    for i, f in enumerate(second):
        if f > 0 and abs(1200 * math.log2(f / target)) <= 25.0:
            settle = i
            break
    assert settle is not None, "second note never settles near its pitch"
    assert settle * hop / sr <= 0.08 + 1e-9, (
        f"glide lasts {settle * hop / sr * 1000:.0f} ms — over the 80 ms bound")


# ── stems mixing ────────────────────────────────────────────────────

def _sine_stem(path, freq, dur=2.0, sr=44100, amp=8000, pulses=None):
    """A synthetic stereo stem: sine at freq, or kick pulses."""
    import numpy as np
    n = int(dur * sr)
    t = np.arange(n) / sr
    if pulses is not None:
        sig = np.zeros(n)
        for p in pulses:
            i0 = int(p * sr)
            i1 = min(n, i0 + int(0.08 * sr))
            env = np.exp(-np.arange(i1 - i0) / (0.02 * sr))
            sig[i0:i1] += env * np.sin(2 * np.pi * 55 * np.arange(i1 - i0) / sr)
        sig = sig * amp
    else:
        sig = amp * np.sin(2 * np.pi * freq * t)
    stereo = np.empty(n * 2, dtype=np.int16)
    stereo[0::2] = sig.astype(np.int16)
    stereo[1::2] = sig.astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(stereo.tobytes())
    return path


def _stem_rms(path, a, b):
    with wave.open(path, "rb") as w:
        sr, ch = w.getframerate(), w.getnchannels()
        raw = array("h")
        raw.frombytes(w.readframes(w.getnframes()))
    import numpy as np
    s = np.array(raw, dtype=np.float64)
    if ch == 2:
        s = (s[0::2] + s[1::2]) / 2
    seg = s[int(a * sr):int(b * sr)]
    return float(np.sqrt(np.mean(seg ** 2))) if len(seg) else 0.0


def test_pitch_timing_total_matches_score():
    """The vocal's frame count matches the score's total duration.
    The old per-note floor (int(duration*sr/hop)) lost ~6 ms a note
    — ~0.5 s over a song — so the render drifted early against the
    beat (verse on time, chorus ~0.45 s early, outro ~0.8 s early)
    and pitch windows landed on neighbouring notes."""
    from nomorals.voice.singing import Note, _f0_curve
    notes = [Note(midi=60 + (i % 12), duration_s=0.47 + (i % 3) * 0.05,
                  lyric="la") for i in range(86)]
    sr, hop = 44100, 512
    total = sum(n.duration_s for n in notes)
    curve = _f0_curve(notes, sr, hop)
    assert abs(len(curve) - round(total * sr / hop)) <= 1, (
        f"curve {len(curve)} frames vs score "
        f"{round(total * sr / hop)} — the render would drift")


def test_pitch_score_arrays_match_curve_and_score():
    """The acoustic model's frame count matches the curve and the
    score — the two used to floor per note the same way, so they
    agreed with each other while both drifting off the score."""
    from nomorals.voice.singing import DiffSingerBackend, Note
    # _score_arrays is pure frame math over sample_rate/hop_size and
    # the bank's phoneme table; constructing the real backend would
    # gate this pin on an optional voicebank + onnxruntime being
    # provisioned (absent under an isolated HOME). Build the
    # instance without __init__ and give it exactly the state the
    # method reads, with the production defaults (44100/512).
    backend = DiffSingerBackend.__new__(DiffSingerBackend)
    backend.sample_rate = 44100
    backend.hop_size = 512
    backend._files = {"table": ["sp", "ah", "aa", "l", "la"]}
    notes = [Note(midi=60 + (i % 12), duration_s=0.47 + (i % 3) * 0.05,
                  lyric="la") for i in range(86)]
    _t, _d, f0, _g, _v, n_frames = backend._score_arrays(notes)
    sr, hop = backend.sample_rate, backend.hop_size
    total = sum(n.duration_s for n in notes)
    assert n_frames == f0.shape[1], (
        f"score arrays {n_frames} frames vs curve {f0.shape[1]}")
    assert abs(n_frames - round(total * sr / hop)) <= 1, (
        f"score arrays {n_frames} frames vs score "
        f"{round(total * sr / hop)}")


def test_stem_mix_reports_its_engine(tmp_path):
    """The stem mix record names its engine — the flagship prove
    reads it to say which mixer rendered the track."""
    from nomorals.media.stem_mix import mix_stems

    drums = _sine_stem(str(tmp_path / "drums.wav"), 0,
                       pulses=[0.2, 0.7, 1.2, 1.7])
    bass = _sine_stem(str(tmp_path / "bass.wav"), 55, dur=2.0)
    voc = _sine_stem(str(tmp_path / "voc.wav"), 440, dur=2.0)
    rec = mix_stems({"drums": drums, "bass": bass, "vocals": voc},
                    str(tmp_path / "mix.wav"))
    # the mixer is the SoundCraft session now (all-crafts lane 2):
    # the label's mix renders through media/sound's MixEngine, not
    # a second summing loop beside it — the engine pin names the
    # mixer that factually rendered the mix.
    assert rec.get("engine") == "soundcraft-session", f"mix record: {rec}"


def test_stem_mix_honors_per_stem_gains(tmp_path):
    from nomorals.media.stem_mix import mix_stems
    drums = _sine_stem(str(tmp_path / "drums.wav"), 0, pulses=[0.2, 0.7, 1.2, 1.7])
    bass = _sine_stem(str(tmp_path / "bass.wav"), 55)
    chords = _sine_stem(str(tmp_path / "chords.wav"), 440)
    vocal = _sine_stem(str(tmp_path / "vocal.wav"), 660)
    out = str(tmp_path / "mix.wav")
    rec = mix_stems({"drums": drums, "bass": bass, "chords": chords,
                     "vocals": vocal}, out,
                    gains={"drums": 1.0, "bass": 0.0, "chords": 0.0,
                           "vocals": 0.0})
    assert rec["ok"] and os.path.exists(out)
    # bass muted: the mix at a kick-free moment carries drums only —
    # the 55 Hz bass is absent (RMS near the kick gaps is ~0 outside
    # the 80 ms kick pulses)
    assert _stem_rms(out, 0.4, 0.6) < 300, (
        "muted bass still audible in the mix")
    assert _stem_rms(out, 0.2, 0.28) > 1000, "drums missing from the mix"


def test_stem_mix_ducks_bass_under_kicks(tmp_path):
    from nomorals.media.stem_mix import mix_stems
    drums = _sine_stem(str(tmp_path / "drums.wav"), 0, pulses=[0.5, 1.5])
    bass = _sine_stem(str(tmp_path / "bass.wav"), 55)
    vocal = _sine_stem(str(tmp_path / "vocal.wav"), 660, amp=2000)
    out = str(tmp_path / "mix.wav")
    rec = mix_stems({"drums": drums, "bass": bass, "vocals": vocal}, out)
    assert rec["ok"]
    assert rec.get("duck_db", 0.0) >= 1.0, (
        f"no sidechain duck measured (duck_db {rec.get('duck_db')}) — "
        "the bass must dip under each kick")


def test_stem_mix_chorus_vocal_lift(tmp_path):
    from nomorals.media.stem_mix import mix_stems
    drums = _sine_stem(str(tmp_path / "drums.wav"), 0, pulses=[0.2, 1.2])
    vocal = _sine_stem(str(tmp_path / "vocal.wav"), 660)
    out = str(tmp_path / "mix.wav")
    spans = [{"name": "verse", "start_s": 0.0, "end_s": 1.0},
             {"name": "chorus", "start_s": 1.0, "end_s": 2.0}]
    rec = mix_stems({"drums": drums, "vocals": vocal}, out, sections=spans)
    assert rec["ok"]
    # the mix carries the vocal; the record names the chorus lift
    assert rec.get("chorus_vocal_gain", 1.0) > 1.0


def test_stem_mix_stereo_no_clip(tmp_path):
    from nomorals.media.stem_mix import mix_stems
    drums = _sine_stem(str(tmp_path / "drums.wav"), 0, pulses=[0.2, 0.7, 1.2, 1.7])
    bass = _sine_stem(str(tmp_path / "bass.wav"), 55, amp=20000)
    chords = _sine_stem(str(tmp_path / "chords.wav"), 440, amp=20000)
    vocal = _sine_stem(str(tmp_path / "vocal.wav"), 660, amp=20000)
    out = str(tmp_path / "mix.wav")
    rec = mix_stems({"drums": drums, "bass": bass, "chords": chords,
                     "vocals": vocal}, out)
    assert rec["ok"]
    with wave.open(out, "rb") as w:
        assert w.getnchannels() == 2 and w.getframerate() == 44100
        raw = array("h")
        raw.frombytes(w.readframes(w.getnframes()))
    assert max(abs(int(v)) for v in raw) <= 32767
    assert max(abs(int(v)) for v in raw) < 32000, "mix hits full scale"


def test_stem_mix_missing_stem_refuses(tmp_path):
    from nomorals.media.stem_mix import mix_stems
    vocal = _sine_stem(str(tmp_path / "vocal.wav"), 660)
    rec = mix_stems({"vocals": vocal}, str(tmp_path / "mix.wav"))
    assert not rec["ok"], "a mix with no drums must refuse honestly"


# ── A&R ─────────────────────────────────────────────────────────────

def _strong_inputs():
    from nomorals.media.listen_back import Finding, ListenBackResult
    lb = ListenBackResult(ok=True, findings=[
        Finding("presence", True, 1000.0, "vocal present", "verse"),
        Finding("on_beat", True, 0.02, "on the grid"),
        Finding("clipping", True, 0.0, "zero clipped"),
        Finding("balance", True, 1.2, "vocal sits above the bed", "chorus"),
        Finding("section_lift", True, 1.4, "chorus lifts"),
        Finding("groove", True, 5.9, "groove dense"),
    ])
    return {"critique_score": 0.91, "critique_ship": True,
            "listen_back": lb, "tone": "smooth", "tone_source": "deterministic",
            "style": "afrobeats", "liked_styles": ["afrobeats"],
            "disliked_styles": []}


def test_anr_ships_a_strong_track():
    from nomorals.media.anr import judge_release
    v = judge_release(**_strong_inputs())
    assert v["decision"] == "ship", f"A&R refused a strong track: {v}"
    assert v["score"] >= 0.75


def test_anr_reworks_a_beat_failure():
    from nomorals.media.anr import judge_release
    from nomorals.media.listen_back import Finding, ListenBackResult
    inp = _strong_inputs()
    lb = ListenBackResult(ok=False, findings=[
        Finding("presence", True, 1000.0, "vocal present", "verse"),
        Finding("on_beat", True, 0.02, "on the grid"),
        Finding("clipping", True, 0.0, "zero clipped"),
        Finding("balance", False, 0.5, "vocal buried", "chorus"),
        Finding("section_lift", False, 1.05, "no lift"),
        Finding("groove", True, 5.9, "groove dense"),
    ], send_back="beat")
    inp["listen_back"] = lb
    v = judge_release(**inp)
    assert v["decision"] == "rework", f"A&R shipped a beat failure: {v}"
    assert v["rework_target"] == "beat"


def test_anr_shelves_a_refused_draft():
    from nomorals.media.anr import judge_release
    inp = _strong_inputs()
    inp["critique_score"] = 0.4
    inp["critique_ship"] = False
    v = judge_release(**inp)
    assert v["decision"] == "shelve", f"A&R kept a refused draft: {v}"


def test_anr_picks_the_single():
    from nomorals.media.anr import pick_single
    entries = [
        {"id": "a", "title": "A", "anr_score": 0.80, "state": "finished"},
        {"id": "b", "title": "B", "anr_score": 0.93, "state": "finished"},
        {"id": "c", "title": "C", "anr_score": 0.99, "state": "shelved"},
    ]
    assert pick_single(entries)["id"] == "b"


def test_anr_season_sound():
    from nomorals.media.anr import season_sound
    entries = [
        {"style": "afrobeats", "tone": "smooth", "state": "shipped"},
        {"style": "afrobeats", "tone": "powerful", "state": "shipped"},
        {"style": "rnb", "tone": "smooth", "state": "finished"},
    ]
    s = season_sound(entries)
    assert s["top_style"] == "afrobeats"
    assert s["shipped"] == 2


# ── catalogue ───────────────────────────────────────────────────────

def _entry(**kw):
    d = {"id": "lagos-nights-abc123", "title": "Lagos Nights",
         "topic": "lagos nights", "style": "afrobeats",
         "key": "A minor", "tempo": 102, "tone": "smooth",
         "direction": "song-first", "state": "finished",
         "critique_score": 0.91, "anr_score": 0.88, "single": True,
         "wav_path": "/tmp/x.wav", "manifest_path": "/tmp/x.json"}
    d.update(kw)
    return d


def test_catalogue_record_search_list(tmp_path):
    from nomorals.media.label_catalogue import LabelCatalogue
    cat = LabelCatalogue(str(tmp_path / "catalogue.json"))
    cat.record(_entry())
    cat.record(_entry(id="slow-dance-def456", title="Slow Dance",
                      topic="slow dance", style="rnb", tone="soft",
                      state="finished", single=False))
    assert cat.get("lagos-nights-abc123")["title"] == "Lagos Nights"
    assert len(cat.search("lagos")) == 1
    assert len(cat.search("", style="rnb")) == 1
    assert len(cat.search("", state="finished")) == 2
    assert len(cat.search("", tone="soft")) == 1
    assert cat.search("zzz") == []
    # re-recording the same id updates, never duplicates
    cat.record(_entry(state="shipped"))
    assert len(cat.list_all()) == 2
    assert cat.get("lagos-nights-abc123")["state"] == "shipped"


def test_catalogue_persists_across_instances(tmp_path):
    from nomorals.media.label_catalogue import LabelCatalogue
    p = str(tmp_path / "catalogue.json")
    LabelCatalogue(p).record(_entry())
    assert LabelCatalogue(p).get("lagos-nights-abc123") is not None


def test_catalogue_rejects_bad_state(tmp_path):
    from nomorals.media.label_catalogue import LabelCatalogue
    cat = LabelCatalogue(str(tmp_path / "catalogue.json"))
    with pytest.raises(ValueError):
        cat.set_state("lagos-nights-abc123", "banana")


# ── the join: pipeline B runs through the label's departments ──────

def test_produce_beat_ace_engine_feeds_groove(monkeypatch, tmp_path):
    """The ACE-Step rung inside the label's beat stage receives the
    song's groove spec — the neural bed is matched to the song, not
    to a genre tag alone."""
    seen = {}

    class _FakeBed:
        audio_path = str(tmp_path / "ace-bed.wav")
        variant = "turbo"
        tags = "afrobeats"
        duration_s = 30.0

    def _fake_make_bed(title, *, style, duration_s, seed, context,
                       workdir, groove=None, lyrics=None):
        seen["groove"] = groove
        seen["style"] = style
        _sine_stem(_FakeBed.audio_path, 440, dur=1.0)
        return _FakeBed()

    monkeypatch.setattr("nomorals.media.ace_step.make_bed", _fake_make_bed)
    from nomorals.media.song_draft import SongDraft
    from nomorals.tools.music import _produce_beat, _spec_from_draft
    draft = SongDraft.from_dict({
        "title": "T", "topic": "t", "style": "afrobeats", "tempo": 102,
        "key": "A minor", "mode": "minor", "about": "",
        "sections": [{"name": "verse", "bars": 2, "energy": 0.4,
                      "lines": [{"text": "x", "syllables": 1,
                                 "contour": ["hold"], "rhyme": "A"}]}]})
    spec = _spec_from_draft(draft, style="afrobeats")
    res = _produce_beat(None, spec, seed=7, workdir=str(tmp_path),
                        engine="ace-step")
    assert res.get("ok"), f"ace rung failed: {res}"
    assert res["engine"] == "ace-step"
    assert seen["groove"] and seen["groove"]["feel"] == "afrobeats", (
        f"groove never reached ACE-Step: {seen}")


def test_run_chain_delegates_bed_to_label_stage(monkeypatch, tmp_path):
    """Pipeline B's bed stage calls the label's beat stage (not its
    own ACE-Step construction) — one beat department, not two."""
    import nomorals.media.musicgen_chain as mc
    from nomorals.tools.music import _spec_from_draft  # noqa: F401
    called = {}

    def _fake_produce(ctx, spec, seed, workdir, **kw):
        called["engine"] = kw.get("engine", "auto")
        called["groove_feel"] = spec.groove.feel
        bed = _sine_stem(str(tmp_path / "bed.wav"), 440, dur=2.0)
        drums = _sine_stem(str(tmp_path / "drums.wav"), 0,
                           pulses=[0.2, 0.7, 1.2, 1.7])
        bass = _sine_stem(str(tmp_path / "bass.wav"), 55, dur=2.0)
        chords = _sine_stem(str(tmp_path / "chords.wav"), 440, dur=2.0)
        called["stems"] = {"drums": drums, "bass": bass, "chords": chords}
        return {"ok": True, "path": bed,
                "stems": dict(called["stems"]), "engine": "dsp",
                "engine_detail": "fake", "groove": {},
                "sections": [], "measured": {}}

    monkeypatch.setattr("nomorals.tools.music._produce_beat", _fake_produce)
    req = mc.ChainRequest(
        title="Chain Test", lyrics="hello world this is a test song",
        workdir=str(tmp_path), quality_level="high")
    # Hermetic routing: at "high" the DSP producer (0.45) honestly
    # fails the 0.6 bar, so without an ACE-Step install the bed
    # stage skips before delegating — the delegation pin must not
    # depend on this machine having ACE-Step/DiffSinger. Inject
    # the probes run_chain exposes for exactly this: ACE full
    # routed (engine ace-step), no vocal bank.
    res = mc.run_chain(req, bed_probe=lambda: ["full"],
                       vocal_probe=lambda: False)
    assert called.get("engine") in ("auto", "ace-step"), (
        f"chain bed stage never reached the label beat stage: {called}")
    assert res.ok, f"chain failed: {res.error}"
    import json
    with open(res.manifest_path, encoding="utf-8") as fh:
        man = json.loads(fh.read())
    assert man["stems"].get("drums") == called["stems"]["drums"], (
        f"chain manifest does not carry the label's beat stems: "
        f"{man['stems']}")


def test_run_chain_manifest_carries_label_blocks(tmp_path):
    """After the join, the chain's manifest carries the label's A&R
    verdict and catalogue record — the chain is a label run, not a
    parallel pipeline with its own paperwork."""
    import nomorals.media.musicgen_chain as mc
    req = mc.ChainRequest(
        title="Chain Blocks", lyrics="hello world this is a test song",
        workdir=str(tmp_path), quality_level="high",
        catalogue_path=str(tmp_path / "catalogue.json"))
    bed = _sine_stem(str(tmp_path / "bed.wav"), 440, dur=1.0)
    voc = _sine_stem(str(tmp_path / "vocal.wav"), 660, dur=1.0)
    res = mc.run_chain(
        req,
        bed_fn=lambda notes, lyrics, wd, req=None: bed,
        vocal_fn=lambda notes, lyrics, wd, req=None: voc,
        master_fn=lambda srcs, wd, req=None: bed)
    assert res.ok
    import json
    with open(res.manifest_path, encoding="utf-8") as fh:
        man = json.loads(fh.read())
    assert "anr" in man, "chain manifest has no A&R verdict"
    assert man.get("catalogue_id"), "chain manifest has no catalogue record"


# ── beat study ──────────────────────────────────────────────────────

def _synth_beat_wav(path, *, tempo=120, swing=0.0, bars=16,
                    chords=((57, 60, 64), (53, 57, 60),
                            (48, 52, 55), (55, 59, 62))):
    """A beat with KNOWN ground truth: kick [0, 7, 10], snare [4, 12],
    hats on 16ths, bass sustained on the chord root, one chord per
    4-bar block (Am, F, C, G = i, VI, III, VII in A minor). Swing
    delays the off-beat 8ths (steps 2, 6, 10, 14) by swing*16th —
    the same swing the producer applies."""
    import numpy as np
    sr = 22050
    beat_s = 60.0 / tempo
    sixteenth = beat_s / 4
    total = bars * 4 * beat_s
    n = int(total * sr)
    x = np.zeros(n)

    def _add(t0, sig):
        a = int(round(t0 * sr))
        b = min(n, a + len(sig))
        if b > a:
            x[a:b] += sig[:b - a]

    def _tone(freq, dur, amp=0.5, decay=4.0):
        t = np.arange(int(dur * sr)) / sr
        return amp * np.sin(2 * np.pi * freq * t) * np.exp(-t * decay)

    def _noise(dur, amp=0.4):
        t = np.arange(int(dur * sr)) / sr
        rng = np.random.RandomState(42)
        return amp * rng.standard_normal(len(t)) * np.exp(-t * 30)

    def _freq(midi):
        return 440.0 * 2.0 ** ((midi - 69) / 12.0)

    for b in range(bars):
        triad = chords[(b // 4) % len(chords)]
        root = triad[0] - 12
        bar_t = b * 4 * beat_s
        for step in range(16):
            t = bar_t + step * sixteenth
            if step in (2, 6, 10, 14):
                t += swing * sixteenth
            if step in (0, 7, 10):
                _add(t, _tone(50.0, 0.15, 0.9))
            if step in (4, 12):
                _add(t, _noise(0.12, 0.5) + _tone(180.0, 0.12, 0.3))
            _add(t, _noise(0.03, 0.25 if step % 4 == 0 else 0.15))
        # bass: sustained on the root for the whole bar (no onset
        # mid-bar, so the low band's steps are the kick's alone) —
        # a slow decay, the way a real bass sustains. The pad is
        # as loud as the bass: a pad quieter than the bass leaves
        # the chroma as bare roots, and the key detector reads the
        # roots' triad (F+A+C) instead of the song's key.
        _add(bar_t, _tone(_freq(root), 4 * beat_s, 0.3, decay=0.5))
        for m in triad:
            _add(bar_t, _tone(_freq(m), 4 * beat_s, 0.25, decay=0.5))
    ints = (np.clip(x, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(ints.tobytes())
    return str(path)


def _study_hits(study, band):
    """The study's HIT steps for a band (velocity >= 60 — the ghosts
    are evidence, not hits)."""
    return {int(s) for s, v in study["drums"].get(band, []) if v >= 60}


def test_study_recovers_tempo(tmp_path):
    """The study hears the tempo of a known beat."""
    from nomorals.media.beat_study import study_beat
    wav = _synth_beat_wav(str(tmp_path / "beat.wav"), tempo=120)
    s = study_beat(wav)
    assert s["ok"], f"study failed: {s}"
    assert abs(s["tempo"] - 120) <= 2, f"tempo {s['tempo']} != 120"
    assert s["tempo_confidence"] >= 0.5, s


def test_study_recovers_drum_pocket(tmp_path):
    """The study hears the kick/snare pocket it was rendered with —
    and the hats on 16ths."""
    from nomorals.media.beat_study import study_beat
    wav = _synth_beat_wav(str(tmp_path / "beat.wav"), tempo=120)
    s = study_beat(wav)
    assert s["ok"], f"study failed: {s}"
    assert _study_hits(s, "kick") == {0, 7, 10}, s["drums"]
    assert _study_hits(s, "snare") == {4, 12}, s["drums"]
    assert len(s["drums"]["hat"]) >= 12, s["drums"]


def test_study_recovers_chords_and_key(tmp_path):
    """The study hears the key and the progression (i–VI–III–VII
    in A minor) — template-matched over 4-bar blocks, so the
    melody cannot hijack the root bar by bar."""
    from nomorals.media.beat_study import study_beat
    wav = _synth_beat_wav(str(tmp_path / "beat.wav"), tempo=120)
    s = study_beat(wav)
    assert s["ok"], f"study failed: {s}"
    assert s["key"] == "A minor", s
    assert s["progression"] == ["i", "VI", "III", "VII"], s


def test_study_recovers_swing(tmp_path):
    """A swung beat reads swung, a straight beat reads straight —
    the swing the study measures is the off-beat-8th swing the
    producer applies, not a different convention."""
    from nomorals.media.beat_study import study_beat
    swung = _synth_beat_wav(str(tmp_path / "swung.wav"), tempo=120,
                            swing=0.25)
    s = study_beat(swung)
    assert s["ok"], f"study failed: {s}"
    assert 0.15 <= s["swing"] <= 0.35, s
    straight = _synth_beat_wav(str(tmp_path / "straight.wav"), tempo=120,
                               swing=0.0)
    s2 = study_beat(straight)
    assert s2["ok"], f"study failed: {s2}"
    assert s2["swing"] < 0.1, s2


def test_study_bass_sits_on_the_root(tmp_path):
    """The bass line the study hears: one note per bar, never
    moving inside the bar, on the chord's root."""
    from nomorals.media.beat_study import study_beat
    wav = _synth_beat_wav(str(tmp_path / "beat.wav"), tempo=120)
    s = study_beat(wav)
    assert s["ok"], f"study failed: {s}"
    assert s["bass"]["notes_per_bar"] == 1.0, s["bass"]
    assert s["bass"]["moves_within_bar"] == 0.0, s["bass"]
    assert s["bass"]["root_match"] == 1.0, s["bass"]


def test_study_short_file_refuses(tmp_path):
    """A file too short to hold a beat is refused, not guessed at."""
    from nomorals.media.beat_study import study_beat
    wav = _sine_stem(str(tmp_path / "short.wav"), 440, dur=1.0)
    s = study_beat(wav)
    assert not s["ok"] and "4 seconds" in s["reason"], s


def test_study_to_producer_uses_strong_bands_only():
    """A band the study could not isolate (pocket confidence low)
    stays out of the producer pattern — the genre library covers
    it, never noise. A strong band is composed from."""
    from nomorals.media.beat_study import study_to_producer
    weak = {"ok": True, "swing": 0.1, "swing_confidence": 0.9,
            "drums": {"kick": [[0, 100], [7, 100]],
                      "snare": [[4, 100]]},
            "drum_confidence": {"kick": 0.1, "snare": 0.1},
            "progression": ["i", "VI"], "bass": {"notes_per_bar": 1.0,
            "moves_within_bar": 0.0, "root_match": 1.0},
            "sound": {"tags": []}, "arrangement": []}
    pat = study_to_producer(weak)
    assert "kick" not in pat and "snare" not in pat, pat
    assert pat["chords"] == ["i", "VI"], pat
    strong = dict(weak)
    strong["drum_confidence"] = {"kick": 0.9, "snare": 0.9}
    pat2 = study_to_producer(strong)
    assert pat2["kick"] == [(0, 100), (7, 100)], pat2
    assert pat2["snare"] == [(4, 100)], pat2


def test_study_into_plan(tmp_path):
    """The producer's plan composes FROM the study: the kick steps,
    the swing and the chord numerals are the study's, rendered in
    the flagship's own key."""
    from nomorals.media.beat_producer import BeatProducer
    from nomorals.media.song_draft import SongDraft
    from nomorals.tools.music import _spec_from_draft
    draft = SongDraft.from_dict({
        "title": "T", "topic": "t", "style": "afrobeats", "tempo": 124,
        "key": "A minor", "mode": "minor", "about": "",
        "sections": [{"name": "verse", "bars": 2, "energy": 0.55,
                      "lines": [{"text": "x", "syllables": 1,
                                 "contour": ["hold"], "rhyme": "A"}]},
                     {"name": "chorus", "bars": 2, "energy": 0.9,
                      "lines": [{"text": "y", "syllables": 1,
                                 "contour": ["hold"], "rhyme": "A"}]}]})
    spec = _spec_from_draft(draft, style="afrobeats")
    study = {"ok": True, "swing": 0.2, "swing_confidence": 0.9,
             "drums": {"kick": [[0, 110], [7, 100], [10, 100]],
                       "snare": [[4, 100], [12, 100]],
                       "hat": [[s, 70] for s in range(16)]},
             "drum_confidence": {"kick": 0.9, "snare": 0.9, "hat": 0.9},
             "progression": ["i", "VI", "III", "VII"],
             "bass": {"notes_per_bar": 1.0, "moves_within_bar": 0.0,
                      "root_match": 1.0},
             "sound": {"tags": []}, "arrangement": []}
    plan = BeatProducer().plan(spec, seed=7, study=study)
    assert plan["swing"] == 0.2, plan
    assert plan["study"]["chords"] == ["i", "VI", "III", "VII"], plan
    verse = plan["sections"][0]
    kicks = sorted({e["step"] for e in verse["events"]
                    if e["inst"] == "kick"})
    assert kicks == [0, 7, 10], verse["events"]
    # the studied chords, rendered in the flagship's key (A minor):
    # the verse's first triad is the tonic Am
    triads = [e for e in verse["events"]
              if e["inst"] in ("pad", "stab", "keys", "pluck")]
    assert triads, "no harmony events in the plan"
    assert min(min(e["midis"]) for e in triads) % 12 == 9, triads[:3]


def test_fetch_reference_stream_only_reports_honestly(monkeypatch, tmp_path):
    """A reference with no direct audio file (stream-only) is
    reported honestly — the sweep names it and moves on, never a
    faked download."""
    from types import SimpleNamespace

    from nomorals.media.beat_study import fetch_reference

    def _fake_search(self, query, limit=8):
        return [SimpleNamespace(
            path_or_url="https://youtube.com/watch?v=xxxxxxxxxxx",
            source_name="youtube", title="Some Beat", artist="",
            kind="youtube", downloadable=True, block_reason="")]
    monkeypatch.setattr(
        "nomorals.media.resolver.SourceResolver.search_candidates",
        _fake_search)
    res = fetch_reference("afrobeats type beat", str(tmp_path))
    assert not res["ok"], res
    assert "no direct audio" in res["tried"][0], res


def test_fetch_reference_direct_file(monkeypatch, tmp_path):
    """The fetch path works end to end on a direct file URL: the
    resolver's candidate is downloaded and decoded to WAV."""
    from types import SimpleNamespace

    from nomorals.media.beat_study import fetch_reference
    ref = _synth_beat_wav(str(tmp_path / "ref.wav"), tempo=120)
    url = "file://" + ref

    def _fake_search(self, query, limit=8):
        return [SimpleNamespace(
            path_or_url=url, source_name="test", title="Test Beat",
            artist="", kind="url", downloadable=True, block_reason="")]
    monkeypatch.setattr(
        "nomorals.media.resolver.SourceResolver.search_candidates",
        _fake_search)
    res = fetch_reference("test beat", str(tmp_path / "out"))
    assert res["ok"], res
    assert res["path"].endswith(".wav") and res["title"] == "Test Beat", res
    assert os.path.getsize(res["path"]) > 1000, res


def test_mix_session_rides_and_rerenders(tmp_path):
    """The DAW session: per-section gains ride the mix (the chorus
    is louder than the verse by the session's ratio), and the saved
    session re-renders the same mix from its own numbers."""
    from nomorals.media.stem_mix import mix_stems, mix_stems_from_session, save_session
    drums = _sine_stem(str(tmp_path / "drums.wav"), 0,
                       pulses=[0.2, 0.7, 1.2, 1.7])
    bass = _sine_stem(str(tmp_path / "bass.wav"), 55, dur=4.0)
    voc = _sine_stem(str(tmp_path / "voc.wav"), 440, dur=4.0)
    sections = [{"name": "verse", "start_s": 0.0, "end_s": 2.0,
                 "gains": {"drums": 0.8, "bass": 0.8, "vocals": 0.8}},
                {"name": "chorus", "start_s": 2.0, "end_s": 4.0,
                 "gains": {"drums": 1.2, "bass": 1.2, "vocals": 1.2}}]
    out = str(tmp_path / "mix.wav")
    rec = mix_stems({"drums": drums, "bass": bass, "vocals": voc}, out,
                    sections=sections, crossfade_s=0.2)
    assert rec["ok"], rec
    # the chorus half is louder than the verse half by ~1.5x
    # (1.2 / 0.8), before the peak normalize
    import numpy as np

    from nomorals.media.stem_mix import _read_wav_stereo
    _sr, mix = _read_wav_stereo(out)
    half = len(mix) // 2
    v_rms = float(np.sqrt(np.mean(mix[:half] ** 2)))
    c_rms = float(np.sqrt(np.mean(mix[half:] ** 2)))
    assert c_rms > v_rms * 1.3, (v_rms, c_rms)
    sess_path = str(tmp_path / "session.json")
    save_session({"stems": {"drums": drums, "bass": bass, "vocals": voc},
                  "sections": sections, "crossfade_s": 0.2,
                  "out_path": str(tmp_path / "mix2.wav"),
                  "beat_path": str(tmp_path / "mix2-beat.wav")},
                 sess_path)
    rec2 = mix_stems_from_session(sess_path)
    assert rec2["ok"], rec2
    assert rec2["session_path"] == sess_path, rec2
    _sr2, mix2 = _read_wav_stereo(str(tmp_path / "mix2.wav"))
    assert np.allclose(mix, mix2, atol=1e-4), "re-render drifted"


def test_mix_session_bad_file_refuses(tmp_path):
    """A missing or broken session is refused with the reason
    named, never a crash and never a silent default mix."""
    from nomorals.media.stem_mix import load_session, mix_stems_from_session
    res = mix_stems_from_session(str(tmp_path / "nope.json"))
    assert not res["ok"] and "no mix session" in res["reason"], res
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    res2 = mix_stems_from_session(str(bad))
    assert not res2["ok"] and "not JSON" in res2["reason"], res2
    try:
        load_session(str(bad))
    except ValueError as exc:
        assert "not JSON" in str(exc)
    else:
        raise AssertionError("load_session did not raise on bad JSON")


def test_catalogue_tag_search(tmp_path, monkeypatch):
    """Genre tags are searchable: the owner's ear ("emo Afro")
    finds the track it was tagged on."""
    from nomorals.media.label_catalogue import LabelCatalogue
    cat = LabelCatalogue(str(tmp_path / "catalogue.json"))
    cat.record({"id": "a", "title": "Lagos Nights", "topic": "lagos",
                "style": "afrobeats", "key": "A minor", "tempo": 102,
                "tone": "smooth", "direction": "song-first",
                "state": "finished", "genre_tags": ["emo Afro"]})
    cat.record({"id": "b", "title": "Other", "topic": "other",
                "style": "trap", "key": "C minor", "tempo": 140,
                "tone": "raw", "direction": "beat-first",
                "state": "finished", "genre_tags": ["drill"]})
    assert [e["id"] for e in cat.search(tag="emo Afro")] == ["a"]
    assert [e["id"] for e in cat.search("emo Afro")] == ["a"]
    assert [e["id"] for e in cat.search(tag="drill")] == ["b"]


# ── beat study: download resume ─────────────────────────────────────

def test_fetch_download_resumes_after_a_dropped_connection(monkeypatch, tmp_path):
    """A source that drops the connection mid-file does not lose the
    reference: the download resumes with Range from where it
    stopped (MP3.pm dropped the connection halfway through three
    downloads in the live probe)."""
    import http.client

    from nomorals.media import beat_study

    full = bytes(range(256)) * 400  # ~100 KB of deterministic data
    calls = {"n": 0}

    class _Resp:
        """Returns the data in 10 KB chunks; drops the connection
        after 50 KB on the first attempt, serves the rest (206) on
        the resume."""

        def __init__(self, data, status):
            self._data = data
            self.status = status
            self._pos = 0
            self._reads = 0

        def read(self, n=-1):
            self._reads += 1
            if self.status == 200 and self._reads == 6:
                raise http.client.IncompleteRead(
                    self._data[: self._pos], self._pos)
            chunk = self._data[self._pos: self._pos + 10_240]
            self._pos += len(chunk)
            return chunk

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def _fake_urlopen(req, timeout=60):
        calls["n"] += 1
        if calls["n"] == 1:
            return _Resp(full, 200)
        assert req.get_header("Range") == "bytes=51200-"
        return _Resp(full[51200:], 206)

    monkeypatch.setattr(beat_study.urllib.request, "urlopen", _fake_urlopen)
    raw = str(tmp_path / "ref.mp3")
    beat_study._download_with_resume("http://example.invalid/ref.mp3", raw)
    with open(raw, "rb") as fh:
        assert fh.read() == full
    assert calls["n"] == 2


# ── listen-back: on-beat measures the onset ────────────────────────

def test_on_beat_measures_the_onset_not_the_vowel(tmp_path):
    """A sung note starts with a consonant (quiet) and the vowel
    opens ~150 ms later. The on-beat ear must judge the note by its
    onset — the first rise above the background — not by the
    vowel's half-peak, which reads every consonant-initial note
    late by the consonant's duration (the slice-3 flagship failed
    53/85 at the half-peak while its true onset median was -7 ms).
    A vocal shifted 150 ms late must still FAIL — the gate is not
    neutered."""
    import math
    from array import array

    from nomorals.media.listen_back import _check_on_beat

    sr = 44100
    tempo = 124.0
    beat = 60.0 / tempo
    # 8 notes, one per beat, each 0.30 s: a 0.15 s quiet consonant
    # (5% amplitude) then the vowel at full amplitude. The written
    # start is the consonant's start.
    starts = [i * beat for i in range(8)]
    freqs = [261.6, 293.7, 329.6, 392.0, 261.6, 293.7, 329.6, 392.0]

    def _vocal(delay: float) -> array:
        total = int((starts[-1] + 0.6) * sr)
        out = array("h", [0] * total)
        for f, st in zip(freqs, starts, strict=True):
            t0 = int((st + delay) * sr)
            n = int(0.30 * sr)
            for i in range(n):
                amp = 0.05 if i < int(0.15 * sr) else 0.6
                v = int(amp * 32767
                        * math.sin(2 * math.pi * f * i / sr))
                out[t0 + i] = max(-32767, min(32767, v))
        return out

    spans = [(round(s, 3), round(s + 0.30, 3)) for s in starts]
    sections = [{"name": "verse", "start_s": 0.0,
                 "end_s": starts[-1] + 0.6, "sung": True}]
    on_time = _check_on_beat(_vocal(0.0), sr, tempo, sections, spans)
    assert on_time.ok, on_time.detail
    assert on_time.value <= 0.073
    late = _check_on_beat(_vocal(0.15), sr, tempo, sections, spans)
    assert not late.ok, late.detail
