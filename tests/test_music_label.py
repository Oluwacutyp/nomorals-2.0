"""Tests for the Devon Music Label first slice (/music label).

The label path is draft → beat → tone → sung vocal → critique →
listen-back → mix + master, with the match going both ways
(song-first and beat-first). The draft is faked (no model on this
box) and the vocal renderer is a hermetic double (no DiffSinger
voicebank in an isolated HOME — the real bank's absence must
refuse honestly, never fake a vocal; that refusal is pinned
separately). Everything else downstream is real: the Producer
bed, the tone verdict, the listen-back ears, the mix and the
master. The stage record names the vocal as a double.
"""
import math
import os
import sys
import wave
from array import array
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from nomorals.media.listen_back import listen_back  # noqa: E402
from nomorals.media.song_draft import SongDraft, judge_draft  # noqa: E402
from nomorals.media.tone import apply_tone, decide_tone  # noqa: E402
from nomorals.tools.music import (  # noqa: E402
    _label_guard,
    _notes_for_draft,
    _spec_from_draft,
    run_label,
)

# A short draft (2+2 bars ≈ 9.4s at 102 BPM) for the full-run tests —
# the same shape as the prove's fake draft, kept short so the vocal
# render stays fast. Every line's contour length equals its syllable
# count, line endings rhyme within each section, and the chorus
# peaks at 0.75 — the real judge ships this (score 0.91 in prove).
SHORT_DRAFT = {
    "title": "Lagos Nights", "topic": "lagos nights", "style": "afrobeats",
    "tempo": 102, "key": "A minor", "mode": "minor",
    "about": "coming home to the city that raised you, warm and restless",
    "rhyme_scheme": "verse AAAA, chorus AAAA hook",
    "why_melody_fits": "the walk rises where the words lift",
    "energy_arc": "verses low and close, chorus lifts to a belt",
    "performance_notes": "sing the verses close, belt the chorus",
    "sections": [
        {"name": "verse", "bars": 2, "energy": 0.4,
         "purpose": "set the scene low and close",
         "lines": [
             {"text": "Lagos nights are calling me home", "syllables": 8,
              "contour": ["hold", "up", "hold", "down", "hold", "up", "hold", "hold"], "rhyme": "A"},
             {"text": "the streetlights hum, the city feels free", "syllables": 9,
              "contour": ["up", "hold", "up", "down", "hold", "hold", "up", "down", "hold"], "rhyme": "A"},
         ]},
        {"name": "chorus", "bars": 2, "energy": 0.75,
         "purpose": "lift the hook, open the chest",
         "lines": [
             {"text": "Lagos nights, we dance till morning light", "syllables": 9,
              "contour": ["up", "up", "hold", "down", "hold", "up", "hold", "down", "hold"], "rhyme": "A"},
             {"text": "golden light on every face tonight", "syllables": 9,
              "contour": ["hold", "up", "hold", "up", "down", "hold", "up", "hold", "down"], "rhyme": "A"},
         ]},
    ],
}


def _fake_draft_fn(topic, *, style="afrobeats", tempo=0, key="", **kw):
    d = dict(SHORT_DRAFT)
    d["topic"] = topic
    d["style"] = style
    if tempo:
        d["tempo"] = tempo
    if key:
        d["key"] = key
    return SongDraft.from_dict(d)


def _fake_vocal_fn(notes, tone, steps=20):
    """Hermetic vocal double: pitched harmonic bursts per note.

    Renders the draft's actual notes (pitch, duration, dynamics;
    SP rests silent) to a real WAV the listen-back ears can judge
    — onsets, pitch movement and level are genuinely present.
    It is NOT a DiffSinger bank and never claims to be one.
    """
    import tempfile
    sr = 44100
    samples = array("h")
    for note in notes:
        n = max(1, int(float(note.duration_s) * sr))
        if str(getattr(note, "lyric", "")) == "SP" or not note.dynamics:
            samples.extend([0] * n)
            continue
        freq = 440.0 * (2.0 ** ((int(note.midi) - 69) / 12.0))
        gain = 0.95 * max(0.35, min(1.0, float(note.dynamics)))
        # Articulation gap: the last 35% of each note is silence —
        # real sung lines breathe between syllables, and the
        # listen-back silence floor/onset measurement needs those
        # quiet windows to judge against.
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
    _write_wav(path, samples, sr)
    return {"path": path, "sample_rate": sr}


def _ctx(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(workspace_dir=str(tmp_path)))


def _write_wav(path, samples, sr=44100):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(array("h", samples).tobytes())


def _sine_burst_note(path, *, freqs, note_s=0.45, gap_s=0.05, sr=44100,
                     gain=0.5):
    """A vocal-like stem: pitched bursts on the beat grid with gaps
    between notes (onsets the listen-back can hear)."""
    total = int(sum(note_s + gap_s for _ in freqs) * sr)
    out = array("h", [0] * total)
    t = 0
    for f in freqs:
        n = int(note_s * sr)
        for i in range(n):
            env = min(1.0, i / (0.02 * sr)) * min(1.0, (n - i) / (0.05 * sr))
            out[t + i] = int(gain * 32767 * env
                             * math.sin(2 * math.pi * f * i / sr))
        t += n + int(gap_s * sr)
    _write_wav(path, out, sr)
    return str(path)


# ── the lyrics guard ────────────────────────────────────────────────

class _LyricsHit:
    ok = True
    lyrics = "Yellow line one\nYellow line two"
    source = "lrclib"


class _LyricsMiss:
    ok = False
    lyrics = ""
    source = ""


def test_label_guard_refuses_named_style():
    for topic in ("in the style of Burna Boy",
                  "Burna Boy style",
                  "sounds like Wizkid"):
        action, reason = _label_guard(topic)
        assert action == "refuse"
        assert "style" in reason


def test_label_guard_redirects_known_track():
    action, payload = _label_guard(
        "Coldplay - Yellow",
        fetch_lyrics_fn=lambda title, artist: _LyricsHit())
    assert action == "redirect"
    assert payload["title"] == "Yellow"
    assert payload["artist"] == "Coldplay"
    assert "Yellow line one" in payload["lyrics"]


def test_label_guard_dash_miss_refuses():
    action, reason = _label_guard(
        "Coldplay - Yellow",
        fetch_lyrics_fn=lambda title, artist: _LyricsMiss())
    assert action == "refuse"
    assert "Yellow" in reason


def test_label_guard_by_shape_miss_stays_topic():
    # "by" is a weak shape — a topic can contain it.
    action, _ = _label_guard(
        "lagos nights by the river",
        fetch_lyrics_fn=lambda title, artist: _LyricsMiss())
    assert action == "compose"


# ── draft → spec → notes ────────────────────────────────────────────

def test_spec_from_draft_keeps_key_tempo_groove():
    draft = SongDraft.from_dict(SHORT_DRAFT)
    spec = _spec_from_draft(draft, style="afrobeats", seed=7)
    assert spec.key == "A" and spec.mode == "minor"
    assert spec.tempo == 102
    assert spec.groove.feel == "afrobeats"
    assert [s.name for s in spec.sections] == ["verse", "chorus"]
    assert spec.sections[0].lyrics[0] == "Lagos nights are calling me home"


def test_notes_for_draft_one_syllable_per_note():
    draft = SongDraft.from_dict(SHORT_DRAFT)
    notes = _notes_for_draft(draft)
    assert notes, "no notes from the draft"
    assert all(n.duration_s > 0 for n in notes)
    assert all(n.lyric and n.lyric != "" for n in notes)
    # the stream covers the whole song: 4 bars at 102 BPM ≈ 9.4 s
    total = sum(n.duration_s for n in notes)
    assert total == pytest.approx(4 * 4 * 60 / 102, abs=0.6)
    # verse notes carry the verse energy, chorus notes the chorus energy
    assert notes[0].dynamics == pytest.approx(0.4)
    assert notes[-1].dynamics == pytest.approx(0.75)


def test_fake_draft_ships_through_real_judge():
    draft = SongDraft.from_dict(SHORT_DRAFT)
    verdict = judge_draft(draft)
    assert verdict["critique"]["ship"] is True
    assert verdict["critique"]["score"] >= 0.7


# ── tone ────────────────────────────────────────────────────────────

def test_tone_deterministic_smooth_for_mid_arc():
    draft = SongDraft.from_dict(SHORT_DRAFT)
    verdict = decide_tone(draft, context=None)
    assert verdict.tone == "smooth"
    assert verdict.source == "deterministic"


def test_tone_powerful_for_high_peak():
    d = dict(SHORT_DRAFT)
    d["sections"] = [dict(s, energy=0.9) for s in SHORT_DRAFT["sections"]]
    verdict = decide_tone(SongDraft.from_dict(d), context=None)
    assert verdict.tone == "powerful"


def test_tone_explicit_raw_only_when_asked():
    draft = SongDraft.from_dict(SHORT_DRAFT)
    verdict = decide_tone(draft, context=None, explicit_tone="raw")
    assert verdict.tone == "raw" and verdict.source == "explicit"
    # and the deterministic path never guesses raw
    assert decide_tone(draft, context=None).tone != "raw"


def test_apply_tone_keeps_order_and_timing():
    # regression: apply_tone once rebuilt notes without their timing —
    # the vocal would pile every note at once. Notes are sequential,
    # so timing IS the order + the durations.
    draft = SongDraft.from_dict(SHORT_DRAFT)
    notes = _notes_for_draft(draft)
    verdict = decide_tone(draft, context=None)
    toned = apply_tone(notes, verdict,
                       energies=[n.dynamics for n in notes])
    assert len(toned) == len(notes)
    assert [n.midi for n in toned] == [n.midi for n in notes]
    assert [n.duration_s for n in toned] == [n.duration_s for n in notes]
    assert [n.lyric for n in toned] == [n.lyric for n in notes]
    assert sum(n.duration_s for n in toned) == pytest.approx(
        sum(n.duration_s for n in notes))
    # dynamics follow the section energy through the tone shape
    assert toned[-1].dynamics > toned[0].dynamics


# ── listen-back ─────────────────────────────────────────────────────

def test_listen_back_passes_a_good_mix(tmp_path):
    # The good mix's bed is a REAL produced beat (BeatProducer on the
    # SHORT_DRAFT spec: verse 2 bars, chorus 2 bars at 102 BPM) — the
    # label path produces its beats now, so a good mix is judged with
    # one. An earlier shape used a 110 Hz sine drone as the bed; the
    # ears judge the beat too now, and a drone is not a good mix
    # (no lift, no groove — it fails both beat axes).
    tempo = 102.0
    eighth = 60.0 / tempo / 2
    bar = 4 * 2 * eighth  # one bar = 8 eighths ≈ 2.35 s at 102 BPM
    from nomorals.media.beat_producer import BeatProducer
    from nomorals.media.musicgen_chain import _mix_stereo_wavs
    draft = SongDraft.from_dict(SHORT_DRAFT)
    spec = _spec_from_draft(draft, style="afrobeats", seed=7)
    beat = BeatProducer().produce(spec, seed=7,
                                  workdir=str(tmp_path / "beat"))
    assert beat["ok"], beat.get("reason", "?")
    bed = beat["path"]
    # staccato bursts on the 8th-note grid — each note sounds for
    # half an 8th and rests for half, so the median window sits well
    # below the burst peaks and the onsets cross the detector's
    # threshold; the bursts land exactly on grid positions.
    freqs = [261.6, 293.7, 329.6, 392.0] * 8
    vocal = _sine_burst_note(tmp_path / "vocal.wav", freqs=freqs,
                             note_s=eighth / 2, gap_s=eighth / 2)
    mixed = str(tmp_path / "mixed.wav")
    _mix_stereo_wavs(bed, vocal, mixed)
    # the draft is verse 2 bars, chorus 2 bars — the spans follow
    # the arrangement, not the vocal: a span that lands inside the
    # verse would judge the verse as the chorus.
    spans = [{"name": "verse", "start_s": 0.0, "end_s": 2 * bar,
              "sung": True},
             {"name": "chorus", "start_s": 2 * bar, "end_s": 4 * bar,
              "sung": True}]
    lb = listen_back(mixed, vocal, bed, tempo, spans)
    assert lb.ok, [(f.axis, f.detail) for f in lb.findings]
    assert lb.send_back == ""


def test_listen_back_on_beat_uses_written_starts(tmp_path):
    # the walk's even division is not 8th-quantized: bursts at
    # 0.47-beat spacing fail the 8th lattice but pass against the
    # written starts — the ears judge the render against the score.
    tempo = 102.0
    beat = 60.0 / tempo
    starts = [i * 0.33 * beat for i in range(8)]
    freqs = [261.6, 293.7, 329.6, 392.0, 261.6, 293.7, 329.6, 392.0]
    gains = [0.6, 0.3, 0.6, 0.3, 0.6, 0.3, 0.6, 0.3]
    vocal = tmp_path / "vocal.wav"
    total = int((starts[-1] + 0.3) * 44100)
    out = array("h", [0] * total)
    for f, g, st in zip(freqs, gains, starts, strict=True):
        n = int(0.12 * 44100)
        t0 = int(st * 44100)
        for i in range(n):
            # a consonant-like attack on each burst start (real sung
            # onsets have one — a flat sine does not, and the detector
            # rightly ignores level-flat sound)
            attack = 2.5 if i < int(0.04 * 44100) else 1.0
            v = int(g * attack * 32767
                    * math.sin(2 * math.pi * f * i / 44100))
            out[t0 + i] = max(-32767, min(32767, v))
    _write_wav(vocal, out)
    bed = tmp_path / "bed.wav"
    _write_wav(bed, array("h", [int(0.05 * 32767
                                    * math.sin(2 * math.pi * 110 * i / 44100))
                                for i in range(total)]))
    from nomorals.media.musicgen_chain import _mix_wavs
    mixed = str(tmp_path / "mixed.wav")
    _mix_wavs(str(bed), str(vocal), mixed)
    spans = [{"name": "verse", "start_s": 0.0,
              "end_s": starts[-1] + 0.3, "sung": True}]
    lb_grid = listen_back(mixed, str(vocal), str(bed), tempo, spans)
    assert not lb_grid.ok  # off the 8th lattice by construction
    note_spans = [(round(s, 3), round(s + 0.12, 3)) for s in starts]
    lb_score = listen_back(mixed, str(vocal), str(bed), tempo, spans,
                           note_spans)
    assert lb_score.ok, [(f.axis, f.detail) for f in lb_score.findings]


def test_ride_vocal_lifts_a_buried_vocal(tmp_path):
    from nomorals.tools.music import _ride_vocal
    sr = 44100
    dur = int(2.0 * sr)
    vocal = tmp_path / "vocal.wav"
    _write_wav(vocal, array("h", [int(0.08 * 32767
                                      * math.sin(2 * math.pi * 262 * i / sr))
                                  for i in range(dur)]))
    bed = tmp_path / "bed.wav"
    _write_wav(bed, array("h", [int(0.16 * 32767
                                    * math.sin(2 * math.pi * 110 * i / sr))
                                for i in range(dur)]))
    spans = [{"name": "chorus", "start_s": 0.0, "end_s": 2.0, "sung": True}]
    out = str(tmp_path / "ridden.wav")
    gain = _ride_vocal(str(vocal), str(bed), spans, out)
    assert gain > 1.0  # vocal was half the bed; the ride lifts it
    from nomorals.media.listen_back import _read_wav_mono, _section_rms
    _sr, ridden = _read_wav_mono(out)
    _sr2, bed_s = _read_wav_mono(str(bed))
    ratio = (_section_rms(ridden, sr, 0.0, 2.0)
             / _section_rms(bed_s, sr, 0.0, 2.0))
    assert ratio == pytest.approx(1.15, abs=0.05)


def test_ride_vocal_leaves_silence_alone(tmp_path):
    from nomorals.tools.music import _ride_vocal
    sr = 44100
    dur = int(2.0 * sr)
    vocal = tmp_path / "vocal.wav"
    _write_wav(vocal, array("h", [0] * dur))
    bed = tmp_path / "bed.wav"
    _write_wav(bed, array("h", [int(0.16 * 32767
                                    * math.sin(2 * math.pi * 110 * i / sr))
                                for i in range(dur)]))
    spans = [{"name": "chorus", "start_s": 0.0, "end_s": 2.0, "sung": True}]
    gain = _ride_vocal(str(vocal), str(bed), spans,
                       str(tmp_path / "ridden.wav"))
    assert gain == 1.0  # silence stays silent — presence still fails


def test_listen_back_fails_a_silent_vocal(tmp_path):
    # the negative check: a deliberately broken render must FAIL it.
    tempo = 102.0
    eighth = 60.0 / tempo / 2
    dur = int(8 * eighth * 44100)
    silent = tmp_path / "vocal.wav"
    _write_wav(silent, array("h", [0] * dur))
    bed = tmp_path / "bed.wav"
    _write_wav(bed, array("h", [int(0.05 * 32767
                                    * math.sin(2 * math.pi * 110 * i / 44100))
                                for i in range(dur)]))
    from nomorals.media.musicgen_chain import _mix_wavs
    mixed = str(tmp_path / "mixed.wav")
    _mix_wavs(str(bed), str(silent), mixed)
    spans = [{"name": "verse", "start_s": 0.0, "end_s": 4 * eighth,
              "sung": True},
             {"name": "chorus", "start_s": 4 * eighth, "end_s": 8 * eighth,
              "sung": True}]
    lb = listen_back(mixed, str(silent), str(bed), tempo, spans)
    assert not lb.ok
    assert lb.send_back == "vocal"


# ── the full run, both directions ───────────────────────────────────

@pytest.mark.slow
def test_run_label_song_first(tmp_path):
    res = run_label("lagos nights", style="afrobeats", ctx=_ctx(tmp_path),
                    workdir=tmp_path / "out", steps=8,
                    draft_fn=_fake_draft_fn, judge_fn=judge_draft,
                    vocal_fn=_fake_vocal_fn)
    assert res["ok"], res.get("reason")
    assert res["direction"] == "song-first"
    assert os.path.exists(res["path"]) and os.path.getsize(res["path"]) > 0
    assert os.path.exists(res["manifest_path"])
    import unicodedata
    card_folded = unicodedata.normalize("NFKC", res["card"])
    assert "Devon's original" in card_folded
    assert res["listen_back"].ok
    import json
    with open(res["manifest_path"], encoding="utf-8") as fh:
        manifest = json.load(fh)
    assert manifest["licence"] == "Devon's original"
    assert manifest["direction"] == "song-first"
    assert manifest["tone"]["tone"] == "smooth"
    vocal_stage = [s for s in manifest["stages"]
                   if s["name"] == "vocal"][0]
    assert vocal_stage["status"] == "double"
    assert "test double" in vocal_stage["detail"]


@pytest.mark.slow
def test_run_label_beat_first(tmp_path):
    res = run_label("lagos nights", style="afrobeats", ctx=_ctx(tmp_path),
                    workdir=tmp_path / "out", steps=8, beat_first=True,
                    beat_key="A minor", beat_tempo=102.0,
                    draft_fn=_fake_draft_fn, judge_fn=judge_draft,
                    vocal_fn=_fake_vocal_fn)
    assert res["ok"], res.get("reason")
    assert res["direction"] == "beat-first"
    # the beat-first draft's key/tempo equal the beat's
    assert res["spec"].key == "A" and res["spec"].mode == "minor"
    assert res["spec"].tempo == 102.0
    assert res["draft"].tempo == 102
    assert res["draft"].key == "A minor"
    assert res["listen_back"].ok
    assert os.path.exists(res["path"]) and os.path.getsize(res["path"]) > 0


def test_run_label_refuses_without_a_bank(tmp_path, monkeypatch):
    import nomorals.voice.singing as singing

    def _boom(*a, **kw):
        raise RuntimeError("no DiffSinger voicebank found — test double")

    monkeypatch.setattr(singing, "DiffSingerBackend", _boom)
    res = run_label("lagos nights", style="afrobeats", ctx=_ctx(tmp_path),
                    workdir=tmp_path / "out",
                    draft_fn=_fake_draft_fn, judge_fn=judge_draft)
    assert not res["ok"]
    assert "voicebank" in res["reason"]
    assert "never falls back" in res["reason"]


def test_run_label_refuses_named_style_without_a_brain(tmp_path):
    res = run_label("in the style of Burna Boy", style="afrobeats",
                    ctx=_ctx(tmp_path), workdir=tmp_path / "out")
    assert not res["ok"]
    assert "style" in res["reason"]


def test_label_tool_action_refuses_style(tmp_path):
    # the /music label tool wrapper: same guard, no brain touched.
    from nomorals.tools.music import _label
    out = _label("in the style of Burna Boy", "afrobeats",
                 _ctx(tmp_path))
    assert "couldn't finish" in out
    assert "style" in out
    assert _label("", "afrobeats", _ctx(tmp_path)).startswith("label what?")
