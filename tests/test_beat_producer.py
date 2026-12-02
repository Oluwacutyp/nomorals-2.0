"""Tests for the beat producer organ (Devon Music Label slice 2).

The beat producer reads the song (SongSpec: key/tempo/groove/sections)
and designs the beat to it — real drum programming from per-genre
pattern libraries, a bassline that follows the chords, harmony from
real instruments or proper DSP synthesis, section arrangement with
fills and drops, a per-stem mix in stereo 44.1 kHz. The old Producer
synth bed (four-on-the-floor + backbeat + 8th hats, mono 22050) is the
fallback rung, never the default.

These tests were written BEFORE the module (failing-first): they run
against ``nomorals.media.beat_producer`` and the new listen-back beat
axes, with short specs so the renders stay fast.
"""
import math
import os
import sys
import wave
from array import array

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from nomorals.media.beat_producer import GENRES, BeatProducer  # noqa: E402
from nomorals.media.listen_back import listen_back  # noqa: E402
from nomorals.media.songspec import (  # noqa: E402
    GrooveSpec,
    SectionSpec,
    SongSpec,
)


def _spec(style="afrobeats", tempo=102, key="A", mode="minor",
          sections=None, groove=None):
    return SongSpec(
        title="Test Track", style=style, key=key, mode=mode, tempo=tempo,
        groove=groove or GrooveSpec(
            feel=style, swing=0.15, kick_style="syncopated afrobeats",
            snare_style="backbeat", hat_style="16th shaker",
            percussion="congas and shaker"),
        sections=sections if sections is not None else [
            SectionSpec(name="verse", bars=2, energy=0.4,
                        chords=["i", "VI", "III", "VII"]),
            SectionSpec(name="chorus", bars=2, energy=0.75,
                        chords=["i", "VI", "III", "VII"]),
        ])


def _kick_steps(plan, section_name):
    """Kick step positions (0-15) in the first bar of a section."""
    for sec in plan["sections"]:
        if sec["name"] == section_name:
            return sorted({round(e["step"]) % 16
                           for e in sec["events"] if e["inst"] == "kick"})
    return []


def _events(plan, section_name, inst):
    for sec in plan["sections"]:
        if sec["name"] == section_name:
            return [e for e in sec["events"] if e["inst"] == inst]
    return []


# ── pattern libraries ───────────────────────────────────────────────

def test_afrobeats_kick_is_syncopated():
    plan = BeatProducer().plan(_spec())
    steps = _kick_steps(plan, "verse")
    # the afrobeats pocket: downbeat + the off-beat syncopation, never
    # four-on-the-floor (0, 4, 8, 12 would be the old bed's kick)
    assert steps != [0, 4, 8, 12]
    assert 0 in steps
    assert any(s in (6, 7, 10, 11) for s in steps)


def test_genres_have_different_kicks():
    afro = _kick_steps(BeatProducer().plan(_spec("afrobeats")), "verse")
    trap = _kick_steps(BeatProducer().plan(_spec("trap", tempo=140)), "verse")
    piano = _kick_steps(BeatProducer().plan(_spec("amapiano", tempo=112)),
                        "verse")
    assert afro != trap
    assert afro != piano
    assert trap != piano


def test_snare_on_the_backbeat():
    plan = BeatProducer().plan(_spec())
    snare = sorted({round(e["step"]) % 16
                    for e in _events(plan, "verse", "snare")})
    assert 4 in snare and 12 in snare


def test_percussion_present_for_afrobeats():
    plan = BeatProducer().plan(_spec())
    insts = {e["inst"] for sec in plan["sections"] for e in sec["events"]}
    assert "shaker" in insts
    assert "conga" in insts or "shekere" in insts


def test_swing_delays_offbeat_hats():
    straight = BeatProducer().plan(
        _spec(groove=GrooveSpec(feel="afrobeats", swing=0.0,
                                kick_style="syncopated afrobeats",
                                snare_style="backbeat",
                                hat_style="16th shaker",
                                percussion="shaker")))
    swung = BeatProducer().plan(
        _spec(groove=GrooveSpec(feel="afrobeats", swing=0.30,
                                kick_style="syncopated afrobeats",
                                snare_style="backbeat",
                                hat_style="16th shaker",
                                percussion="shaker")))
    # the off-beat 16th (step 2) lands later when swung — swing is a
    # time shift, not a label
    def hat_step2(plan):
        hats = [e for e in _events(plan, "verse", "hat")
                if round(e["step"]) % 4 == 2]
        return hats[0]["time_s"] if hats else None
    t0, t1 = hat_step2(straight), hat_step2(swung)
    assert t0 is not None and t1 is not None
    assert t1 - t0 > 0.02


# ── arrangement ─────────────────────────────────────────────────────

def test_chorus_denser_and_louder_than_verse():
    plan = BeatProducer().plan(_spec())
    verse = next(s for s in plan["sections"] if s["name"] == "verse")
    chorus = next(s for s in plan["sections"] if s["name"] == "chorus")
    assert len(chorus["events"]) > len(verse["events"])
    assert chorus["gain"] > verse["gain"]


def test_intro_has_no_kick_and_outro_strips_back():
    spec = _spec(sections=[
        SectionSpec(name="intro", bars=2, energy=0.3,
                    chords=["i", "VI", "III", "VII"]),
        SectionSpec(name="verse", bars=2, energy=0.4,
                    chords=["i", "VI", "III", "VII"]),
        SectionSpec(name="outro", bars=2, energy=0.3,
                    chords=["i", "VI", "III", "VII"]),
    ])
    plan = BeatProducer().plan(spec)
    assert _events(plan, "intro", "kick") == []
    outro = next(s for s in plan["sections"] if s["name"] == "outro")
    verse = next(s for s in plan["sections"] if s["name"] == "verse")
    assert len(outro["events"]) < len(verse["events"])


def test_fill_at_section_boundary():
    # the last bar of the verse carries a fill (snare roll / extra hits)
    plan = BeatProducer().plan(_spec())
    verse = next(s for s in plan["sections"] if s["name"] == "verse")
    bar_s = 4 * 60 / 102
    last_bar = [e for e in verse["events"]
                if e["time_s"] >= verse["start_s"] + bar_s]
    snares = [e for e in last_bar if e["inst"] == "snare"]
    assert len(snares) >= 4 or any(e.get("fill") for e in last_bar)


def test_sparse_produce_drops_layers():
    full = BeatProducer().plan(_spec())
    sparse = BeatProducer().plan(_spec(), sparse=True)
    full_n = sum(len(s["events"]) for s in full["sections"])
    sparse_n = sum(len(s["events"]) for s in sparse["sections"])
    assert sparse_n < full_n
    # the sparse beat still has a kick and a snare — it is thinner,
    # not empty
    insts = {e["inst"] for s in sparse["sections"] for e in s["events"]}
    assert "kick" in insts and "snare" in insts


# ── harmony ─────────────────────────────────────────────────────────

def test_empty_chords_default_loop_no_crash(tmp_path):
    spec = _spec(sections=[
        SectionSpec(name="verse", bars=1, energy=0.4, chords=[]),
        SectionSpec(name="chorus", bars=1, energy=0.75, chords=[]),
    ])
    res = BeatProducer().produce(spec, seed=7, workdir=str(tmp_path))
    assert res["ok"] is True
    assert os.path.exists(res["path"])


def test_bass_follows_chord_roots():
    # A minor loop i–VI–III–VII: roots A, F, C, G — the bass in each
    # bar is the root (or its octave/fifth), never a random note
    plan = BeatProducer().plan(_spec())
    verse = next(s for s in plan["sections"] if s["name"] == "verse")
    roots = {57, 53, 48, 55}  # A2 F2 C3 G2 (midi, any octave via %12)
    bass = [e for e in verse["events"] if e["inst"] == "bass"]
    assert bass
    for e in bass:
        assert (e["midi"] % 12) in {r % 12 for r in roots}


def test_unknown_genre_falls_back_honestly():
    res = BeatProducer().plan(_spec("hyperpop-xyz"))
    assert res["genre"] in GENRES  # a real genre is picked, recorded


# ── render ──────────────────────────────────────────────────────────

def test_render_is_stereo_44100_with_stems(tmp_path):
    res = BeatProducer().produce(_spec(), seed=7, workdir=str(tmp_path))
    assert res["ok"] is True
    with wave.open(res["path"], "rb") as w:
        assert w.getnchannels() == 2
        assert w.getframerate() == 44100
        dur = w.getnframes() / w.getframerate()
    # 4 bars at 102 BPM ≈ 9.4 s, plus the reverb tail (a real render
    # rings past the last bar — under 1.5 s of tail)
    assert 4 * 4 * 60 / 102 - 0.5 <= dur <= 4 * 4 * 60 / 102 + 1.5
    assert res["engine"] in ("dsp", "fluidsynth", "ace-step")
    for stem in ("drums", "bass", "chords"):
        assert os.path.exists(res["stems"][stem]), f"stem {stem} missing"


def test_render_has_real_transients(tmp_path):
    # a produced beat is dense with drum hits — the old bed measured
    # 2.18 HF onsets/s in the chorus; the new one must clear 3/s
    # (the ears' bar, measured the ears' way)
    from nomorals.media.listen_back import _onsets_hf, _read_wav_mono

    res = BeatProducer().produce(_spec(), seed=7, workdir=str(tmp_path))
    assert res["ok"] is True
    sr, mono = _read_wav_mono(res["path"])
    onsets = _onsets_hf(mono, sr)
    chorus = [t for t in onsets if 4.7 <= t <= 9.4]
    density = len(chorus) / 4.7
    assert density >= 3.0, f"chorus onset density {density:.2f}/s"


# ── ACE-Step groove feed ────────────────────────────────────────────

def test_ace_tags_carry_groove():
    from nomorals.media.ace_step import tags_for_style
    from nomorals.media.music import resolve_style

    spec = resolve_style("afrobeats")
    plain = tags_for_style(spec)
    grooved = tags_for_style(spec, groove={
        "kick_style": "syncopated afrobeats", "snare_style": "backbeat",
        "hat_style": "16th shaker", "swing": 0.15,
        "percussion": "congas and shaker"})
    assert grooved != plain
    assert "syncopated" in grooved
    assert "shaker" in grooved


# ── ears on the beat ────────────────────────────────────────────────

def _flat_bed(path, sr=44100, dur=9.4):
    """The old bed's shape: constant RMS, no onsets, no lift."""
    n = int(sr * dur)
    out = array("h", [int(4000 * math.sin(2 * math.pi * 110 * i / sr))
                      for i in range(n)])
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(out.tobytes())
    return str(path)


def _groovy_bed(path, sr=44100):
    """Chorus louder + dense clicks: a beat the ears should pass."""
    n = int(sr * 9.4)
    out = array("h", [0] * n)
    # verse 0–4.7 s: kick-ish thumps 2/bar; chorus 4.7–9.4 s: denser
    # + louder (chorus RMS lift) with 16th hats
    for start, step, amp in ((0.0, 0.588, 6000), (4.7, 0.147, 9000)):
        t = start
        while t < start + 4.7:
            ln = int(0.03 * sr)
            for i in range(ln):
                idx = int(t * sr) + i
                if idx < n:
                    out[idx] = int(amp * math.exp(-i / (0.008 * sr))
                                   * (1 if i % 2 == 0 else -1))
            t += step
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(out.tobytes())
    return str(path)


def _burst_vocal(path, sr=44100, dur=9.4):
    """A vocal-like stem: pitched bursts on the beat grid with gaps —
    presence and on-beat pass, so only the BEAT axes can fail it."""
    n = int(sr * dur)
    out = array("h", [0] * n)
    freqs = [440.0, 523.25, 659.25, 587.33]
    # one burst per beat (60/102 s at 102 BPM), 0.25 s on / 0.34 s off:
    # the envelope dips between notes, so the onsets are hearable
    step = 60.0 / 102.0
    t = 0.0
    i = 0
    while t < dur - 0.5:
        f = freqs[i % len(freqs)]
        ln = int(0.25 * sr)
        for j in range(ln):
            idx = int(t * sr) + j
            if idx >= n:
                break
            env = min(1.0, j / (0.02 * sr)) * min(1.0, (ln - j) / (0.05 * sr))
            out[idx] = int(0.5 * 32767 * env
                           * math.sin(2 * math.pi * f * j / sr))
        t += step
        i += 1
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(out.tobytes())
    return str(path)


def test_listen_back_beat_axes_catch_flat_bed(tmp_path):
    bed = _flat_bed(tmp_path / "flat.wav")
    vocal = _burst_vocal(tmp_path / "vocal.wav")
    spans = [{"name": "verse", "start_s": 0.0, "end_s": 4.7, "sung": True},
             {"name": "chorus", "start_s": 4.7, "end_s": 9.4, "sung": True}]
    lb = listen_back(bed, vocal, bed, 102.0, spans)
    axes = {f.axis: f for f in lb.findings}
    assert "section_lift" in axes
    assert "groove" in axes
    assert axes["section_lift"].ok is False
    assert axes["groove"].ok is False
    assert lb.send_back == "beat"


def test_listen_back_beat_axes_pass_groovy_bed(tmp_path):
    bed = _groovy_bed(tmp_path / "groovy.wav")
    vocal = _groovy_bed(tmp_path / "vocal2.wav")
    spans = [{"name": "verse", "start_s": 0.0, "end_s": 4.7, "sung": True},
             {"name": "chorus", "start_s": 4.7, "end_s": 9.4, "sung": True}]
    lb = listen_back(bed, vocal, bed, 102.0, spans)
    axes = {f.axis: f for f in lb.findings}
    assert axes["section_lift"].ok is True
    assert axes["groove"].ok is True


def test_old_flagship_bed_fails_beat_axes():
    # the slice-1 bed, measured as-is: no section lift (1.07), no
    # groove — its hats tick (density 5.16/s) but they are buried
    # under the drone, so the groove fails on crest (4.62 < 6.0).
    # The ears must call it what it is.
    bed = ("/home/hatch/workspace/devon-music-label-verify/prove-out/"
           "flagship/bed.wav")
    vocal = ("/home/hatch/workspace/devon-music-label-verify/prove-out/"
             "flagship/vocal.wav")
    mix = ("/home/hatch/workspace/devon-music-label-verify/prove-out/"
           "flagship/lagos-nights-master.wav")
    if not (os.path.exists(bed) and os.path.exists(vocal)
            and os.path.exists(mix)):
        pytest.skip("slice-1 flagship files not on this box")
    spans = [{"name": "verse", "start_s": 0.0, "end_s": 18.8, "sung": True},
             {"name": "chorus", "start_s": 18.8, "end_s": 37.6,
              "sung": True}]
    lb = listen_back(mix, vocal, bed, 102.0, spans)
    axes = {f.axis: f for f in lb.findings}
    assert axes["section_lift"].ok is False
    assert axes["groove"].ok is False
