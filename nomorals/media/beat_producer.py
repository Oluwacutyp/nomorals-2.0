"""The beat producer — a real beat, designed to the song.

The old bed (``Producer.produce_from_spec``) is a MIDI synth rendering:
four-on-the-floor kick, backbeat snare, 8th hats, one mono 22050 Hz
mix, no section variation in the drums. It is the fallback rung, never
the default. This organ is the producer's desk:

* **It reads the song.** The SongSpec is the brief: key, tempo, groove
  (feel/swing/kick/snare/hat/percussion), per-section chords + energy.
  The beat is built to that brief — never to a genre tag alone. In a
  beat-first run the same spec is the brief the writer writes to.
* **Drum programming from per-genre pattern libraries** — afrobeats,
  trap, drill, amapiano, r&b, hiphop — kick/snare/clap, hats (open/
  closed, swing, velocity, ghost notes), genre percussion (shaker,
  conga, shekere), with fills at section boundaries and a drop cut
  before the chorus.
* **A bassline that follows the chords** — roots from the spec's own
  roman numerals (via ``songspec.normalize_roman`` +
  ``core.midi.chord_progression``, the same chain the Producer uses),
  envelope, slides, octave jumps in the chorus. Never a sine drone.
* **Harmony from real instruments where they exist** — the FluidSynth
  + SoundFont rung (``synth_backend.choose_synth``) renders the chord
  parts through the GM soundfont when the machine has one; otherwise
  the DSP engine renders pads/plucks/keys properly (detuned saws,
  Karplus-Strong plucks, never plain sines). ACE-Step is a third rung,
  FED the groove spec (see ``ace_step.make_bed(..., groove=...)``).
* **Arrangement + mix** — intro/verse/pre-chorus/chorus/bridge/outro,
  per-stem levels, EQ, sidechain feel (bass + chords duck under the
  kick), reverb/delay sends, stereo pans. Stereo 44.1 kHz out, with
  real stems (drums / bass / chords).
* **Measured facts** — the finished bed is measured with the DJ desk
  (``dj_engine.analyze_track``: detected BPM/key/energy) and checked
  against the stored sonic bible when one exists. The manifest says
  what the beat is, not what the code hoped it was.

numpy + scipy are required (the label already needs numpy for the
vocal); a box without them gets an honest refusal, never a silent
downgrade to the old bed.
"""

from __future__ import annotations

import logging
import math
import os
import random
import wave
from array import array
from dataclasses import dataclass, field, replace
from typing import Any

_log = logging.getLogger(__name__)

__all__ = ["BeatProducer", "BeatPlan", "GENRES", "SAMPLE_RATE",
           "produce_beat"]

SAMPLE_RATE = 44100

#: sections that carry a vocal, by role — the ears judge the beat
#: against the sung sections of the same names.
ROLE_GAIN = {"intro": 0.5, "verse": 0.85, "build": 0.95, "chorus": 1.15,
             "break": 0.6, "outro": 0.5}
ROLE_DENSITY = {"intro": 0.35, "verse": 1.0, "build": 1.1, "chorus": 1.25,
                "break": 0.4, "outro": 0.35}

#: section name → arrangement role.
_SECTION_ROLE = {
    "intro": "intro", "verse": "verse", "pre-chorus": "build",
    "chorus": "chorus", "post-chorus": "chorus", "bridge": "break",
    "drop": "chorus", "buildup": "build", "break": "break",
    "interlude": "intro", "outro": "outro", "hook": "chorus",
    "tag": "verse",
}

#: The default loop when a section carries no chords — the same loop
#: the label arranges for the draft (minor i–VI–III–VII, major
#: I–V–vi–IV). A section with no chords still gets a beat.
_DEFAULT_CHORDS = {
    "minor": ["i", "VI", "III", "VII"],
    "major": ["I", "V", "vi", "IV"],
}


@dataclass
class GenrePattern:
    """One genre's drum + bass + harmony language, as 16-step grids.

    Steps are 0–15 within a bar (4 beats × 4 16ths). Velocities are
    0–127. ``perc`` is [(instrument, steps)] — the genre's percussion.
    """
    name: str
    kick: list[tuple[int, int]]
    snare: list[tuple[int, int]]
    clap: list[tuple[int, int]] = field(default_factory=list)
    hat_closed: list[tuple[int, int]] = field(default_factory=list)
    hat_open: list[tuple[int, int]] = field(default_factory=list)
    perc: list[tuple[str, list[tuple[int, int]]]] = field(default_factory=list)
    bass_steps: list[tuple[int, int]] = field(default_factory=list)
    bass_style: str = "root"      # root | syncopated | 808 | logdrum | stab
    chord_style: str = "pad"      # pad | pluck | stab | keys
    swing: float = 0.12


def _v(steps: list[int], vel: int = 100) -> list[tuple[int, int]]:
    return [(s, vel) for s in steps]


def _hat16(vel: int = 72, accent: int = 88) -> list[tuple[int, int]]:
    """16th hats, accented on the beat."""
    return [(s, accent if s % 4 == 0 else vel) for s in range(16)]


#: The pattern libraries. These are the producer's vocabulary — a
#: genre is its pocket, not its name: the kick steps below are what
#: makes afrobeats not trap, and the tests pin them.
GENRES: dict[str, GenrePattern] = {
    "afrobeats": GenrePattern(
        name="afrobeats",
        # the pocket: downbeat + the off-beat syncopation (7, 10)
        kick=_v([0, 7, 10], 112),
        snare=_v([4, 12], 104),
        clap=_v([12], 90),
        hat_closed=_hat16(),
        hat_open=_v([14], 80),
        perc=[("shaker", _hat16(64, 76)),
              ("conga", _v([0, 3, 6, 10, 12], 84)),
              ("shekere", _v([2, 7, 10, 14], 70))],
        bass_steps=_v([0, 7, 10], 108),
        bass_style="syncopated", chord_style="pluck", swing=0.15),
    "trap": GenrePattern(
        name="trap",
        # sparse kick — the 808 carries the rhythm, not the kick
        kick=_v([0, 11], 118),
        snare=_v([8], 110),
        clap=_v([8], 96),
        hat_closed=_hat16(76, 92),
        hat_open=_v([4, 12], 84),
        perc=[("shaker", _v([2, 6, 10, 14], 60))],
        bass_steps=_v([0, 6, 11, 14], 116),
        bass_style="808", chord_style="pad", swing=0.10),
    "drill": GenrePattern(
        name="drill",
        kick=_v([0, 8, 11], 116),
        snare=_v([4, 12], 108),
        clap=_v([12], 92),
        hat_closed=_hat16(74, 90),
        hat_open=_v([14], 78),
        perc=[("shaker", _v([0, 4, 8, 12], 62))],
        bass_steps=_v([0, 8, 11], 112),
        bass_style="stab", chord_style="pad", swing=0.08),
    "amapiano": GenrePattern(
        name="amapiano",
        # soft four-floor kick; the log drum is the star
        kick=_v([0, 4, 8, 12], 96),
        snare=_v([4, 12], 88),
        clap=[],
        hat_closed=_hat16(66, 80),
        hat_open=_v([6, 14], 72),
        perc=[("shaker", _hat16(60, 70))],
        bass_steps=_v([0, 3, 6, 8, 11, 14], 110),
        bass_style="logdrum", chord_style="stab", swing=0.12),
    "rnb": GenrePattern(
        name="rnb",
        kick=_v([0, 8, 10], 100),
        snare=_v([4, 12], 96),
        clap=_v([12], 80),
        hat_closed=[(s, 84 if s % 4 == 0 else 68) for s in (0, 2, 4, 6,
                                                            8, 10, 12, 14)],
        hat_open=_v([14], 72),
        perc=[("shaker", _v([2, 6, 10, 14], 58))],
        bass_steps=_v([0, 8, 14], 104),
        bass_style="root", chord_style="keys", swing=0.12),
    "hiphop": GenrePattern(
        name="hiphop",
        kick=_v([0, 7, 10], 110),
        snare=_v([4, 12], 104),
        clap=_v([4, 12], 88),
        hat_closed=[(s, 86 if s % 4 == 0 else 70) for s in (0, 2, 4, 6,
                                                            8, 10, 12, 14)],
        hat_open=_v([14], 76),
        perc=[("shaker", _v([2, 6, 10, 14], 60))],
        bass_steps=_v([0, 7, 10], 106),
        bass_style="syncopated", chord_style="pluck", swing=0.12),
}

#: style words the label passes → genre library key.
_STYLE_ALIASES = {
    "afrobeats": "afrobeats", "afrobeat": "afrobeats", "afro": "afrobeats",
    "trap": "trap", "drill": "drill", "amapiano": "amapiano",
    "piano": "amapiano", "rnb": "rnb", "r&b": "rnb", "hiphop": "hiphop",
    "hip-hop": "hiphop", "rap": "hiphop", "pop": "hiphop",
    "dancehall": "afrobeats", "afropop": "afrobeats",
}


def genre_for(style: str) -> GenrePattern:
    """Style word → the pattern library that plays it."""
    key = _STYLE_ALIASES.get((style or "").strip().lower(), "")
    if key in GENRES:
        return GENRES[key]
    return GENRES["afrobeats"]


# ── harmony: the spec's own chords ────────────────────────────────────

def _chords_for_section(spec: Any, sec: Any) -> list[list[int]]:
    """Section chords → triads as MIDI lists (chord roots at octave 2).

    Uses the repo's own chain (``normalize_roman`` +
    ``chord_progression``) — the same chain the Producer renders from.
    A section with no chords gets the default loop for the key; a
    section with numerals the chain cannot parse gets the default loop
    too, never a crash.
    """
    from ..core.midi import chord_progression
    from .songspec import normalize_roman

    mode = (getattr(spec, "mode", "") or "minor").lower()
    key = (getattr(spec, "key", "") or "C").strip() or "C"
    numerals = list(getattr(sec, "chords", []) or [])
    if not numerals:
        numerals = list(_DEFAULT_CHORDS.get(mode, _DEFAULT_CHORDS["minor"]))
    try:
        prog = [normalize_roman(c, mode) for c in numerals]
        midi_mode = "natural_minor" if mode == "minor" else mode
        return chord_progression(key, midi_mode, prog, base_octave=2)
    except Exception:  # noqa: BLE001 — bad numerals fall back, never crash
        try:
            prog = [normalize_roman(c, mode) for c in
                    _DEFAULT_CHORDS.get(mode, _DEFAULT_CHORDS["minor"])]
            midi_mode = "natural_minor" if mode == "minor" else mode
            return chord_progression(key, midi_mode, prog, base_octave=2)
        except Exception:  # noqa: BLE001 — last resort: tonic triad
            return [[45, 48, 52]]


# ── planning ──────────────────────────────────────────────────────────

@dataclass
class BeatPlan:
    """The producer's plan: every hit, note and gain before a sample
    is rendered. Tests assert on the plan; the render executes it."""
    genre: str
    swing: float
    tempo: float
    key: str
    mode: str
    sections: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"genre": self.genre, "swing": self.swing,
                "tempo": self.tempo, "key": self.key, "mode": self.mode,
                "sections": self.sections}


def _role(name: str) -> str:
    return _SECTION_ROLE.get((name or "").strip().lower(), "verse")


def _swing_shift(step: int, swing: float, sixteenth_s: float) -> float:
    """8th-note swing: the off-beat 8th (steps 2, 6, 10, 14) lands
    later by swing × one 16th. Straight 16ths on the beat do not move.
    """
    if swing <= 0 or step % 4 != 2:
        return 0.0
    return swing * sixteenth_s


class _BeatPlanner:
    """Plan a beat to a SongSpec — the producer's desk, planning half."""

    def __init__(self, context: Any = None) -> None:
        self.context = context

    # ── plan ──

    def plan(self, spec: Any, *, seed: int = 7,
             sparse: bool = False,
             study: dict[str, Any] | None = None) -> dict[str, Any]:
        """SongSpec → the full plan (every event, gain and fill).

        Never raises for a thin spec: no sections → one verse; no
        chords → the default loop; unknown genre → afrobeats (named
        in the plan, never silent).

        ``study``: a beat-study record (``beat_study.study_beat``)
        — the pattern the plan composes FROM. The study's swing,
        drum steps, chord numerals, bass style and chord style
        replace the genre library's for the fields the study could
        actually hear; anything it could not hear stays on the
        genre library (``study_to_producer`` leaves those fields
        out). The plan records what the study contributed under
        ``"study"`` so the manifest can say which parts were
        learned and which fell back.
        """
        rng = random.Random(seed)
        tempo = float(getattr(spec, "tempo", 0) or 100)
        tempo = max(40.0, min(220.0, tempo))
        beat_s = 60.0 / tempo
        bar_s = 4 * beat_s
        sixteenth_s = beat_s / 4.0
        style = str(getattr(spec, "style", "") or "")
        genre = genre_for(style)
        groove = getattr(spec, "groove", None)
        swing = float(getattr(groove, "swing", 0.0) or 0.0)
        if swing <= 0:
            swing = genre.swing
        study_pat: dict[str, Any] = {}
        if study:
            from .beat_study import study_to_producer
            study_pat = study_to_producer(study)
            if "swing" in study_pat:
                swing = float(study_pat["swing"])
            overrides: dict[str, Any] = {}
            for key in ("kick", "snare", "clap", "hat_closed",
                        "hat_open", "bass_style", "chord_style"):
                if key in study_pat:
                    overrides[key] = study_pat[key]
            if overrides:
                genre = replace(genre, **overrides)
        swing = max(0.0, min(0.4, swing))
        mode = (getattr(spec, "mode", "") or "minor").lower()
        key = (getattr(spec, "key", "") or "C").strip() or "C"
        sections = list(getattr(spec, "sections", []) or [])
        if not sections:
            from .songspec import SectionSpec
            sections = [SectionSpec(name="verse", bars=8, energy=0.5)]

        plan = BeatPlan(genre=genre.name, swing=swing, tempo=tempo,
                        key=key, mode=mode)
        cursor_bars = 0
        for si, sec in enumerate(sections):
            name = (getattr(sec, "name", "") or "verse").lower()
            role = _role(name)
            bars = max(1, int(getattr(sec, "bars", 8) or 8))
            energy = float(getattr(sec, "energy", 0.5) or 0.5)
            gain = ROLE_GAIN[role] * (0.9 + 0.2 * energy)
            density = ROLE_DENSITY[role]
            if sparse:
                density *= 0.6
            start_s = cursor_bars * bar_s
            if "chords" in study_pat:
                # the studied progression, rendered in this song's key
                try:
                    sec = replace(sec, chords=list(study_pat["chords"]))
                except Exception:  # noqa: BLE001 — non-dataclass section
                    from types import SimpleNamespace
                    sec = SimpleNamespace(
                        name=getattr(sec, "name", "verse"),
                        bars=getattr(sec, "bars", 8),
                        energy=getattr(sec, "energy", 0.5),
                        chords=list(study_pat["chords"]))
            chords = _chords_for_section(spec, sec)
            events: list[dict[str, Any]] = []
            for b in range(bars):
                bar_start = start_s + b * bar_s
                triad = chords[b % len(chords)]
                root = triad[0]
                is_last_bar = b == bars - 1
                self._plan_bar(events, genre, role, density, bar_start,
                               beat_s, sixteenth_s, swing, triad, root,
                               energy, is_last_bar, rng, sparse)
                self._plan_chords(events, genre, role, bar_start, bar_s,
                                  triad, energy, sparse)
            # a crash on the section's first downbeat (not the first
            # section, not the intro/outro — the drop lands harder)
            if si > 0 and role in ("chorus", "verse", "build"):
                events.append({"inst": "crash", "time_s": round(start_s, 4),
                               "step": 0, "velocity": 84})
            # the drop cut: a build section that runs into a chorus
            # leaves its last 8th note silent — the hole the drop
            # lands in
            if role == "build" and si + 1 < len(sections):
                nxt = _role(getattr(sections[si + 1], "name", ""))
                if nxt == "chorus":
                    cut_from = start_s + bars * bar_s - 0.5 * beat_s
                    events = [e for e in events
                              if not (e["inst"] in ("kick", "snare", "hat",
                                                    "shaker", "conga",
                                                    "shekere", "clap")
                                      and e["time_s"] >= cut_from)]
            events.sort(key=lambda e: (e["time_s"], e["inst"]))
            plan.sections.append({
                "name": name, "role": role, "bars": bars,
                "start_s": round(start_s, 4),
                "end_s": round(start_s + bars * bar_s, 4),
                "energy": energy, "gain": round(gain, 3),
                "density": round(density, 3), "events": events})
            cursor_bars += bars
        out = plan.to_dict()
        if study_pat:
            # what the study contributed (and, by omission, what fell
            # back to the genre library) — the manifest reads this.
            out["study"] = {
                k: study_pat[k] for k in
                ("swing", "kick", "snare", "hat_closed", "chords",
                 "bass_style", "chord_style")
                if k in study_pat}
        return out

    def _plan_bar(self, events: list[dict[str, Any]], genre: GenrePattern,
                  role: str, density: float, bar_start: float,
                  beat_s: float, sixteenth_s: float, swing: float,
                  triad: list[int], root: int, energy: float,
                  is_last_bar: bool, rng: random.Random,
                  sparse: bool) -> None:
        """One bar of drums + bass, by role and density."""
        drums_on = role not in ("intro", "break", "outro")
        # fills live in the last bar: a snare roll over the last two
        # beats, rising velocity — the boundary you can hear
        if is_last_bar and role in ("verse", "build", "chorus"):
            for i in range(8):
                t = bar_start + (2 + i * 0.25) * beat_s
                events.append({"inst": "snare", "time_s": round(t, 4),
                               "step": 8 + i * 2, "velocity": 72 + i * 4,
                               "fill": True})
        for step, vel in genre.kick:
            if not drums_on:
                break
            if density < 1.0 and step not in (0,) and rng.random() > density:
                continue
            events.append({"inst": "kick",
                           "time_s": round(bar_start + step * sixteenth_s, 4),
                           "step": step, "velocity": vel})
        for step, vel in genre.snare:
            if not drums_on:
                break
            events.append({"inst": "snare",
                           "time_s": round(bar_start + step * sixteenth_s, 4),
                           "step": step, "velocity": vel})
        if role == "chorus" and not sparse:
            for step, vel in genre.clap:
                events.append({"inst": "clap",
                               "time_s": round(bar_start + step * sixteenth_s, 4),
                               "step": step, "velocity": vel})
        # hats: 16ths, swung; a thin section drops the off-beat 16ths
        for step, vel in genre.hat_closed:
            if role in ("intro", "outro") and step % 2 == 1:
                continue
            if density < 0.8 and step % 2 == 1 and rng.random() > density:
                continue
            t = (bar_start + step * sixteenth_s
                 + _swing_shift(step, swing, sixteenth_s))
            events.append({"inst": "hat",
                           "time_s": round(t, 4), "step": step,
                           "velocity": vel})
        if role in ("build", "chorus") and not sparse:
            for step, vel in genre.hat_open:
                t = (bar_start + step * sixteenth_s
                     + _swing_shift(step, swing, sixteenth_s))
                events.append({"inst": "hat_open",
                               "time_s": round(t, 4), "step": step,
                               "velocity": vel})
        # genre percussion, swung; sparse drops the second layer
        for pi, (inst, steps) in enumerate(genre.perc):
            if sparse and pi > 0:
                continue
            if role == "intro" and inst not in ("shaker",):
                continue
            for step, vel in steps:
                if density < 0.8 and step % 2 == 1 and rng.random() > density:
                    continue
                t = (bar_start + step * sixteenth_s
                     + _swing_shift(step, swing, sixteenth_s))
                events.append({"inst": inst, "time_s": round(t, 4),
                               "step": step, "velocity": vel})
        # bass: follows the bar's chord root, in the genre's rhythm
        if role not in ("outro",):
            octave_up = role == "chorus" and genre.bass_style in (
                "syncopated", "root")
            for bi, (step, vel) in enumerate(genre.bass_steps):
                midi = root
                if octave_up and bi % 2 == 1:
                    midi = root + 12
                dur = (0.9 * beat_s if genre.bass_style == "808"
                       else 0.25 * beat_s if genre.bass_style == "logdrum"
                       else 0.35 * beat_s)
                events.append({"inst": "bass",
                               "time_s": round(bar_start + step * sixteenth_s, 4),
                               "step": step, "velocity": vel, "midi": midi,
                               "duration_s": round(dur, 4),
                               "slide": genre.bass_style in ("808", "logdrum")})

    def _plan_chords(self, events: list[dict[str, Any]],
                     genre: GenrePattern, role: str, bar_start: float,
                     bar_s: float, triad: list[int], energy: float,
                     sparse: bool) -> None:
        """One bar of harmony: pad / pluck / stab / keys, by genre."""
        chord = [n + 12 for n in triad]  # octave 3 — sits above the bass
        if genre.chord_style == "pad":
            events.append({"inst": "pad", "time_s": round(bar_start, 4),
                           "step": 0, "velocity": 72,
                           "midis": chord, "duration_s": round(bar_s, 4)})
        elif genre.chord_style == "stab":
            for step in ((4, 88) if role == "chorus" else (4, 76), (12, 76)):
                events.append({"inst": "stab",
                               "time_s": round(bar_start + step[0] * bar_s / 16, 4),
                               "step": step[0], "velocity": step[1],
                               "midis": chord, "duration_s": 0.22})
            if role == "chorus":
                events.append({"inst": "pad", "time_s": round(bar_start, 4),
                               "step": 0, "velocity": 60,
                               "midis": chord, "duration_s": round(bar_s, 4)})
        elif genre.chord_style == "keys":
            events.append({"inst": "keys", "time_s": round(bar_start, 4),
                           "step": 0, "velocity": 78,
                           "midis": chord, "duration_s": round(bar_s, 4)})
        else:  # pluck — arpeggiated chord tones, 8th notes
            tones = chord + [chord[0] + 12]
            for i in range(8):
                if sparse and i % 2 == 1:
                    continue
                events.append({"inst": "pluck",
                               "time_s": round(bar_start + i * bar_s / 8, 4),
                               "step": i * 2, "velocity": 74,
                               "midis": [tones[i % len(tones)]],
                               "duration_s": 0.3})
            if role == "chorus":
                events.append({"inst": "pad", "time_s": round(bar_start, 4),
                               "step": 0, "velocity": 58,
                               "midis": chord, "duration_s": round(bar_s, 4)})


# ── DSP synthesis (numpy + scipy — the producer's sound design) ───────
# Every drum is synthesized, not sampled: a kick is a sine with a pitch
# envelope + a click, a hat is high-passed noise, a snare is noise +
# body. A plain sine is never an instrument.

def _np():
    import numpy as np
    return np


def _sos(sr: int, kind: str, freq: float, order: int = 4):
    from scipy.signal import butter
    return butter(order, freq, btype=kind, fs=sr, output="sos")


def _filt(sos, x):
    from scipy.signal import sosfilt
    return sosfilt(sos, x)


def _noise(rng, n: int):
    return rng.standard_normal(n)


def _midi_freq(midi: int) -> float:
    return 440.0 * 2.0 ** ((midi - 69) / 12.0)


def _kick(sr: int, vel: int, rng) -> Any:
    """Sine with a pitch envelope (160 → 48 Hz) + a click transient."""
    import numpy as np
    n = int(0.30 * sr)
    t = np.arange(n) / sr
    freq = 48.0 + 112.0 * np.exp(-t * 30.0)
    phase = np.cumsum(2.0 * np.pi * freq / sr)
    amp = np.exp(-t * 16.0)
    out = np.sin(phase) * amp
    click = _noise(rng, n) * np.exp(-t * 900.0) * 0.5
    out = out + click * (t < 0.004)
    return out * (vel / 127.0) * 0.95


def _snare(sr: int, vel: int, rng) -> Any:
    import numpy as np
    n = int(0.22 * sr)
    t = np.arange(n) / sr
    noise = _filt(_sos(sr, "bandpass", [1500.0, 2800.0], order=2),
                  _noise(rng, n))
    body = np.sin(2.0 * np.pi * 190.0 * t) * np.exp(-t * 30.0) * 0.5
    out = noise * np.exp(-t * 22.0) * 0.8 + body
    return out * (vel / 127.0)


def _clap(sr: int, vel: int, rng) -> Any:
    import numpy as np
    n = int(0.30 * sr)
    t = np.arange(n) / sr
    out = np.zeros(n)
    noise = _filt(_sos(sr, "bandpass", [1000.0, 2200.0], order=2),
                  _noise(rng, n))
    for start_ms in (0, 12, 24):
        s0 = int(start_ms / 1000.0 * sr)
        burst = noise[s0:] * np.exp(-np.arange(n - s0) / sr * 55.0)
        out[s0:] += burst * 0.7
    out = out * np.exp(-t * 12.0) + out * 0.3
    return out * (vel / 127.0)


def _hat(sr: int, vel: int, rng, open_: bool = False) -> Any:
    import numpy as np
    dur = 0.28 if open_ else 0.05
    n = int(dur * sr)
    t = np.arange(n) / sr
    noise = _filt(_sos(sr, "highpass", 7800.0), _noise(rng, n))
    decay = 14.0 if open_ else 90.0
    out = noise * np.exp(-t * decay)
    return out * (vel / 127.0) * (0.7 if open_ else 0.5)


def _shaker(sr: int, vel: int, rng) -> Any:
    import numpy as np
    n = int(0.12 * sr)
    t = np.arange(n) / sr
    noise = _filt(_sos(sr, "bandpass", [4200.0, 6500.0], order=2),
                  _noise(rng, n))
    attack = np.minimum(1.0, t / 0.008)
    out = noise * attack * np.exp(-t * 25.0)
    return out * (vel / 127.0) * 0.6


def _conga(sr: int, vel: int, rng, high: bool = True) -> Any:
    import numpy as np
    n = int(0.20 * sr)
    t = np.arange(n) / sr
    f0 = 235.0 if high else 175.0
    freq = f0 * (0.85 + 0.15 * np.exp(-t * 60.0))
    phase = np.cumsum(2.0 * np.pi * freq / sr)
    out = np.sin(phase) * np.exp(-t * 20.0)
    out = out + _noise(rng, n) * np.exp(-t * 200.0) * 0.15
    return out * (vel / 127.0) * 0.7


def _shekere(sr: int, vel: int, rng) -> Any:
    import numpy as np
    n = int(0.09 * sr)
    t = np.arange(n) / sr
    noise = _filt(_sos(sr, "bandpass", [3000.0, 6500.0], order=2),
                  _noise(rng, n))
    out = noise * np.exp(-t * 30.0)
    return out * (vel / 127.0) * 0.55


def _crash(sr: int, vel: int, rng) -> Any:
    import numpy as np
    n = int(1.2 * sr)
    t = np.arange(n) / sr
    noise = _filt(_sos(sr, "highpass", 5000.0), _noise(rng, n))
    out = noise * np.exp(-t * 3.5)
    return out * (vel / 127.0) * 0.4


def _bass(sr: int, midi: int, dur_s: float, vel: int,
          slide_to: int | None = None) -> Any:
    """808-style bass: sine + harmonics, pitch glide, tanh warmth.

    The glide runs from this note's pitch to the NEXT note's pitch
    when the plan marks a slide — the bass walks between chord roots
    instead of jumping.
    """
    import numpy as np
    n = max(1, int(dur_s * sr))
    t = np.arange(n) / sr
    f0 = _midi_freq(midi)
    if slide_to is not None and slide_to != midi:
        f1 = _midi_freq(slide_to)
        # glide over the note, in log-frequency
        freq = f0 * (f1 / f0) ** (t / max(dur_s, 1e-6))
    else:
        # punch: start a fourth sharp, settle onto the root
        freq = f0 * (1.0 + 0.35 * np.exp(-t * 40.0))
    phase = np.cumsum(2.0 * np.pi * freq / sr)
    env = np.minimum(1.0, t / 0.008)
    env = env * (0.75 + 0.25 * np.exp(-t * 3.0))
    rel = max(0.02, min(0.08, dur_s * 0.2))
    env = env * np.minimum(1.0, (dur_s - t) / rel + 1e-6)
    env = np.clip(env, 0.0, 1.0)
    out = (np.sin(phase) + 0.4 * np.sin(2.0 * phase)
           + 0.15 * np.sin(3.0 * phase))
    out = np.tanh(out * 1.2) * env
    return out * (vel / 127.0) * 0.85


def _pad(sr: int, midis: list[int], dur_s: float, vel: int) -> Any:
    """Detuned saws through a lowpass, slow attack — a real pad.

    Two voices, ±6 cents, panned apart: the stereo width is in the
    detune, not in a fake widener.
    """
    import numpy as np
    n = max(1, int(dur_s * sr))
    t = np.arange(n) / sr
    out_l = np.zeros(n)
    out_r = np.zeros(n)
    for detune, pan in ((-6.0, 0.25), (6.0, 0.75)):
        voice = np.zeros(n)
        for midi in midis:
            f = _midi_freq(midi) * 2.0 ** (detune / 1200.0)
            phase = (2.0 * np.pi * f * t) % (2.0 * np.pi)
            saw = 2.0 * (phase / (2.0 * np.pi)) - 1.0
            voice = voice + saw
        voice = _filt(_sos(sr, "lowpass", 900.0, order=2), voice)
        amp = np.minimum(1.0, t / 0.4)
        amp = amp * np.minimum(1.0, (dur_s - t) / 0.5 + 1e-6)
        amp = np.clip(amp, 0.0, 1.0)
        voice = voice * amp * (vel / 127.0) * 0.16
        if pan < 0.5:
            out_l += voice
        else:
            out_r += voice
    return out_l, out_r


def _pluck(sr: int, midi: int, dur_s: float, vel: int) -> Any:
    """Karplus-Strong plucked string (feedback comb via lfilter —
    C-speed, not a Python loop)."""
    import numpy as np
    from scipy.signal import lfilter
    n = max(1, int(dur_s * sr))
    freq = _midi_freq(midi)
    delay = max(2, int(round(sr / freq)))
    rng = np.random.default_rng(midi * 7919 + 13)
    excite = rng.standard_normal(delay)
    x = np.zeros(n)
    x[:delay] = excite
    # y[n] = x[n] + 0.498*y[n-N] + 0.498*y[n-N-1] — the string, with
    # a little loss per cycle so it decays instead of ringing forever
    a = np.zeros(delay + 2)
    a[0] = 1.0
    a[delay] = -0.498
    a[delay + 1] = -0.498
    y = lfilter([1.0], a, x)
    y = y * np.exp(-np.arange(n) / sr * 2.5)
    return y * (vel / 127.0) * 0.9


def _keys(sr: int, midi: int, dur_s: float, vel: int) -> Any:
    """Electric-piano-ish: sine + harmonics, fast attack, long decay."""
    import numpy as np
    n = max(1, int(dur_s * sr))
    t = np.arange(n) / sr
    f = _midi_freq(midi)
    out = (np.sin(2.0 * np.pi * f * t)
           + 0.5 * np.sin(2.0 * np.pi * 2 * f * t)
           + 0.2 * np.sin(2.0 * np.pi * 3 * f * t))
    env = np.minimum(1.0, t / 0.005) * np.exp(-t * 2.2)
    return out * env * (vel / 127.0) * 0.5


#: pan per instrument (0 = left, 1 = right, 0.5 = centre).
_PAN = {"kick": 0.5, "snare": 0.5, "clap": 0.5, "hat": 0.62,
        "hat_open": 0.60, "shaker": 0.35, "conga": 0.68, "shekere": 0.40,
        "crash": 0.5, "bass": 0.5, "pad": 0.5, "pluck": 0.5,
        "stab": 0.5, "keys": 0.5}

#: stem per instrument.
_STEM = {"kick": "drums", "snare": "drums", "clap": "drums",
         "hat": "drums", "hat_open": "drums", "shaker": "drums",
         "conga": "drums", "shekere": "drums", "crash": "drums",
         "bass": "bass", "pad": "chords", "pluck": "chords",
         "stab": "chords", "keys": "chords"}


def _add_pan(buf_l, buf_r, sig, at: int, pan: float, gain: float = 1.0):
    n = len(sig)
    end = min(len(buf_l), at + n)
    if end <= at:
        return
    seg = sig[:end - at] * gain
    gl = math.sqrt(1.0 - pan)
    gr = math.sqrt(pan)
    buf_l[at:end] += seg * gl
    buf_r[at:end] += seg * gr


def _write_wav_stereo(path: str, left, right, sr: int = SAMPLE_RATE) -> None:
    import numpy as np
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    n = max(len(left), len(right))
    inter = np.zeros(n * 2, dtype=np.float64)
    inter[0::2] = left[:n]
    inter[1::2] = right[:n]
    pcm = array("h", [max(-32767, min(32767, int(v * 32767)))
                      for v in inter])
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


# ── render: the plan → audio ──────────────────────────────────────────

def _render_plan(plan: dict[str, Any], *, seed: int = 7,
                 sr: int = SAMPLE_RATE) -> dict[str, Any]:
    """Execute a plan into stereo stems + a mixed bed (float64).

    Returns {mix_l, mix_r, stems: {drums, bass, chords: (l, r)},
    duration_s}. Per-stem levels, EQ, sidechain ducking, reverb/delay
    sends and stereo pans all happen here — the mix is a mix, not a
    sum at fixed gains.
    """
    import numpy as np

    rng = np.random.default_rng(seed)
    sections = plan["sections"]
    if not sections:
        raise ValueError("empty plan — nothing to render")
    total_s = sections[-1]["end_s"]
    n = int(total_s * sr) + sr  # one second of tail for the sends
    stems: dict[str, tuple] = {
        name: (np.zeros(n), np.zeros(n))
        for name in ("drums", "bass", "chords")}
    mix_l = np.zeros(n)
    mix_r = np.zeros(n)
    # sends: reverb (snare/clap/keys) + dotted-8th delay (pluck)
    rev_send = np.zeros(n)
    dly_send = np.zeros(n)
    kick_times: list[float] = []
    beat_s = 60.0 / plan["tempo"]
    dly_s = 0.75 * beat_s

    for sec in sections:
        gain = float(sec["gain"])
        events = sec["events"]
        # the next bass note per section, for slides
        bass_events = [e for e in events if e["inst"] == "bass"]
        for ei, ev in enumerate(events):
            inst = ev["inst"]
            at = int(float(ev["time_s"]) * sr)
            vel = int(ev.get("velocity", 100))
            stem = _STEM.get(inst)
            if stem is None:
                continue
            sl, sr_ = stems[stem]
            pan = _PAN.get(inst, 0.5)
            if inst == "kick":
                sig = _kick(sr, vel, rng)
                kick_times.append(float(ev["time_s"]))
                _add_pan(sl, sr_, sig, at, pan, gain)
            elif inst == "snare":
                sig = _snare(sr, vel, rng)
                _add_pan(sl, sr_, sig, at, pan, gain)
                _add_pan(rev_send, rev_send, sig, at, 0.5, gain * 0.5)
            elif inst == "clap":
                sig = _clap(sr, vel, rng)
                _add_pan(sl, sr_, sig, at, pan, gain)
                _add_pan(rev_send, rev_send, sig, at, 0.5, gain * 0.5)
            elif inst == "hat":
                _add_pan(sl, sr_, _hat(sr, vel, rng), at, pan, gain)
            elif inst == "hat_open":
                _add_pan(sl, sr_, _hat(sr, vel, rng, open_=True), at,
                         pan, gain)
            elif inst == "shaker":
                _add_pan(sl, sr_, _shaker(sr, vel, rng), at, pan, gain)
            elif inst == "conga":
                _add_pan(sl, sr_, _conga(sr, vel, rng,
                                         high=(ev.get("step", 0) % 8 < 4)),
                         at, pan, gain)
            elif inst == "shekere":
                _add_pan(sl, sr_, _shekere(sr, vel, rng), at, pan, gain)
            elif inst == "crash":
                _add_pan(sl, sr_, _crash(sr, vel, rng), at, pan, gain)
            elif inst == "bass":
                slide_to = None
                if ev.get("slide"):
                    nxt = bass_events[ei + 1] if ei + 1 < len(bass_events) else None
                    if nxt is not None and nxt.get("midi") != ev.get("midi"):
                        slide_to = int(nxt["midi"])
                sig = _bass(sr, int(ev["midi"]), float(ev["duration_s"]),
                            vel, slide_to)
                _add_pan(sl, sr_, sig, at, pan, gain)
            elif inst == "pad":
                midis = [int(m) for m in ev["midis"]]
                pl, pr = _pad(sr, midis, float(ev["duration_s"]), vel)
                sl[at:at + len(pl)] += pl * gain
                sr_[at:at + len(pr)] += pr * gain
            elif inst == "pluck":
                sig = _pluck(sr, int(ev["midis"][0]),
                             float(ev["duration_s"]), vel)
                pan = 0.35 if (ev.get("step", 0) // 2) % 2 == 0 else 0.65
                _add_pan(sl, sr_, sig, at, pan, gain)
                _add_pan(dly_send, dly_send, sig, at, 0.5, gain * 0.4)
            elif inst == "stab":
                sig = np.zeros(int(0.22 * sr))
                for midi in ev["midis"]:
                    sig = sig + _keys(sr, int(midi), 0.22, vel) * 0.5
                _add_pan(sl, sr_, sig, at, pan, gain)
            elif inst == "keys":
                sig = np.zeros(int(float(ev["duration_s"]) * sr))
                for midi in ev["midis"]:
                    sig = sig + _keys(sr, int(midi),
                                      float(ev["duration_s"]), vel) * 0.4
                _add_pan(sl, sr_, sig, at, pan, gain)
                _add_pan(rev_send, rev_send, sig, at, 0.5, gain * 0.25)

    # ── sidechain feel: bass + chords duck under every kick ──
    duck = np.ones(n)
    for kt in kick_times:
        s0 = int(kt * sr)
        s1 = min(n, s0 + int(0.18 * sr))
        if s1 <= s0:
            continue
        t = np.arange(s1 - s0) / sr
        duck[s0:s1] = np.minimum(duck[s0:s1],
                                 1.0 - 0.5 * np.exp(-t * 18.0))
    bass_l, bass_r = stems["bass"]
    bass_l = bass_l * duck
    bass_r = bass_r * duck
    ch_l, ch_r = stems["chords"]
    ch_l = ch_l * duck
    ch_r = ch_r * duck
    stems["bass"] = (bass_l, bass_r)
    stems["chords"] = (ch_l, ch_r)

    # ── per-stem levels + sends into the mix ──
    levels = {"drums": 1.0, "bass": 0.85, "chords": 0.55}
    for name, (left, right) in stems.items():
        mix_l += left * levels[name]
        mix_r += right * levels[name]
    # reverb: one generated stereo IR, convolved with the send bus
    if float(np.max(np.abs(rev_send))) > 0:
        from scipy.signal import fftconvolve
        ir_len = sr
        t = np.arange(ir_len) / sr
        decay = np.exp(-t * 4.0)
        ir_l = rng.standard_normal(ir_len) * decay
        ir_r = rng.standard_normal(ir_len) * decay
        rev_l = fftconvolve(rev_send, ir_l, mode="full")[:n] * 0.15
        rev_r = fftconvolve(rev_send, ir_r, mode="full")[:n] * 0.15
        mix_l += rev_l
        mix_r += rev_r
    # delay: dotted-8th, three repeats, feedback feel
    if float(np.max(np.abs(dly_send))) > 0:
        d0 = int(dly_s * sr)
        for k in (1, 2, 3):
            s0 = k * d0
            if s0 >= n:
                break
            mix_l[s0:] += dly_send[:n - s0] * (0.35 ** k)
            mix_r[s0:] += dly_send[:n - s0] * (0.35 ** k)
    # ── fades + peak normalize (headroom for the vocal) ──
    fade = int(0.025 * sr)
    if fade > 0 and n > 2 * fade:
        ramp = np.linspace(0.0, 1.0, fade)
        mix_l[:fade] *= ramp
        mix_r[:fade] *= ramp
        mix_l[-fade:] *= ramp[::-1]
        mix_r[-fade:] *= ramp[::-1]
    peak = max(float(np.max(np.abs(mix_l))) if n else 0.0,
               float(np.max(np.abs(mix_r))) if n else 0.0)
    scale = 0.85 / peak if peak > 0 else 1.0
    mix_l = mix_l * scale
    mix_r = mix_r * scale
    stems = {name: (left * scale, right * scale)
             for name, (left, right) in stems.items()}
    # trim to the plan length + the send tail, then cut the tail to
    # the last audible sample (never a second of digital silence)
    audible = np.maximum(np.abs(mix_l), np.abs(mix_r))
    last = int(np.max(np.nonzero(audible > 200.0 / 32767)[0])) \
        if np.any(audible > 200.0 / 32767) else n - 1
    end = min(n, last + int(0.1 * sr))
    return {"mix_l": mix_l[:end], "mix_r": mix_r[:end],
            "stems": {k: (left[:end], right[:end])
                      for k, (left, right) in stems.items()},
            "duration_s": end / sr}


# ── the FluidSynth harmony rung ───────────────────────────────────────

def _fluidsynth_harmony(plan: dict[str, Any], workdir: str,
                        context: Any) -> str | None:
    """Render the plan's chord parts through the GM soundfont.

    Returns the rendered stereo WAV path, or None when the machine has
    no fluidsynth/soundfont (the caller falls back to DSP harmony and
    records it — never a failure, never a silent downgrade either).
    """
    from ..core.midi import MidiBuilder, NoteEvent
    from .synth_backend import _render_fluidsynth, choose_synth

    choice = choose_synth(context)
    if choice.name != "fluidsynth":
        _log.info("beat harmony: DSP (fluidsynth unavailable: %s)",
                  choice.reason)
        return None
    os.makedirs(workdir, exist_ok=True)
    midi_path = os.path.join(workdir, "harmony.mid")
    out_path = os.path.join(workdir, "harmony-fluidsynth.wav")
    b = MidiBuilder(tempo=plan["tempo"], time_signature=(4, 4))
    b.set_program(88, channel=0)  # GM pad — the harmony voice
    b.set_program(0, channel=1)   # GM piano — the plucked arpeggio
    track = b.new_track("harmony")
    # NoteEvent times are BEATS, not seconds: the plan's times are
    # seconds, so convert (beats = seconds * tempo / 60). Passing
    # seconds as beats — the old code — compressed the harmony ~2x:
    # the chorus pads landed in the verse and the file ended at 21s
    # of a 39s song.
    beats_per_s = float(plan["tempo"]) / 60.0
    events: list[NoteEvent] = []
    for sec in plan["sections"]:
        for ev in sec["events"]:
            # the harmony is pad / keys / stab AND pluck: pluck is
            # the arpeggiated chord tone, and for most genres it is
            # most of the harmony (160 of 168 events in the flagship
            # plan). Dropping it — the old filter — left the
            # soundfont harmony with only the chorus pads.
            if ev["inst"] not in ("pad", "keys", "stab", "pluck"):
                continue
            channel = 1 if ev["inst"] == "pluck" else 0
            for midi in ev["midis"]:
                events.append(NoteEvent(
                    note=int(midi),
                    start=float(ev["time_s"]) * beats_per_s,
                    duration=float(ev["duration_s"]) * beats_per_s,
                    velocity=72, channel=channel))
    if not events:
        return None
    b.add_notes(track, events)
    b.write(midi_path)
    try:
        _render_fluidsynth(midi_path, out_path, choice.soundfont)
    except Exception as exc:  # noqa: BLE001 — DSP fallback, recorded
        _log.warning("beat harmony: fluidsynth render failed (%s) — DSP",
                     exc)
        return None
    if not os.path.exists(out_path):
        return None
    # level-match to the DSP chords the rung replaces: the soundfont
    # at velocity 72 renders ~3x hotter than the DSP synth (measured
    # on the flagship plan, 102 BPM: fluidsynth chorus RMS 0.059 vs
    # DSP 0.020, overall 0.045 vs 0.015). At full level the sustained
    # harmony raises the bed RMS and buries the drums — the ears'
    # groove crest falls to 4.72 (bar 6.0) on the beat-first path.
    # Scaling the render to the DSP level keeps the real-instrument
    # timbre at the level the mix was balanced for.
    _scale_wav(out_path, 0.34)
    return out_path if os.path.exists(out_path) else None


def _scale_wav(path: str, factor: float) -> None:
    """Scale a stereo 16-bit WAV's samples by ``factor`` in place."""
    import wave
    from array import array

    import numpy as np

    with wave.open(path, "rb") as w:
        n, ch, sr = w.getnframes(), w.getnchannels(), w.getframerate()
        raw = array("h")
        raw.frombytes(w.readframes(n))
    data = np.array(raw, dtype=np.float64) * float(factor)
    data = np.clip(data, -32768, 32767).astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(data.tobytes())


# ── the producer ──────────────────────────────────────────────────────

class BeatProducer(_BeatPlanner):
    """Produce a beat to a SongSpec — plan it, then render it."""

    def produce(self, spec: Any, *, seed: int = 7,
                workdir: str = "produced-beat", sparse: bool = False,
                engine: str = "auto", lora: str = "",
                study: dict[str, Any] | None = None) -> dict[str, Any]:
        """SongSpec → a finished stereo beat + real stems.

        ``engine``: "auto" (DSP, fluidsynth harmony when available),
        "dsp" (DSP only), "fluidsynth" (harmony MUST come from the
        soundfont — fails honestly when it cannot), "ace-step" (the
        neural bed, FED the groove spec — fails honestly when the
        model cannot run here). ``lora``: a style LoRA for the
        ACE-Step rung ("" = base model). ``study``: a beat-study
        record — the DSP plan composes FROM it (the ACE-Step rung
        takes the groove spec only; the study does not reach it yet).
        Never raises: a failure is {"ok": False, "reason": ...}.
        """
        try:
            import numpy as _np_check  # noqa: F401
            import scipy  # noqa: F401
        except Exception as exc:  # noqa: BLE001
            return {"ok": False,
                    "reason": f"beat producer needs numpy+scipy: {exc}"}
        engine = (engine or "auto").strip().lower()
        if engine == "fluidsynth":
            # Forced rung refuses BEFORE rendering a beat it would
            # throw away: no binary/soundfont, no track.
            from .synth_backend import choose_synth
            if choose_synth(self.context).name != "fluidsynth":
                return {"ok": False,
                        "reason": "fluidsynth harmony requested but no "
                        "fluidsynth binary or soundfont on this machine "
                        "(install: apt install fluidsynth + "
                        "nm music soundfont install)"}
        if engine == "ace-step":
            return self._produce_acestep(spec, seed=seed, workdir=workdir,
                                         lora=lora)
        plan = self.plan(spec, seed=seed, sparse=sparse, study=study)
        try:
            rendered = _render_plan(plan, seed=seed)
        except Exception as exc:  # noqa: BLE001 — produce never raises
            _log.exception("beat render failed: %s", exc)
            return {"ok": False, "reason": f"beat render failed: {exc}"}
        os.makedirs(workdir, exist_ok=True)
        slug = "".join(c if c.isalnum() else "-"
                       for c in (getattr(spec, "title", "") or "beat")
                       .lower()).strip("-") or "beat"
        bed_path = os.path.join(workdir, f"{slug}-beat.wav")
        _write_wav_stereo(bed_path, rendered["mix_l"], rendered["mix_r"])
        stems: dict[str, str] = {}
        for name, (left, right) in rendered["stems"].items():
            p = os.path.join(workdir, f"{slug}-{name}.wav")
            _write_wav_stereo(p, left, right)
            stems[name] = p
        # the harmony rung: fluidsynth replaces the DSP chords stem
        # when the machine has a soundfont (auto), or must (forced)
        harmony_engine = "dsp"
        if engine in ("auto", "fluidsynth"):
            fs_path = _fluidsynth_harmony(plan, workdir, self.context)
            if fs_path is not None:
                harmony_engine = "fluidsynth"
                stems["chords"] = fs_path
                # re-mix the bed with the real harmony: the DSP chords
                # come out, the soundfont chords go in at the same level
                self._remix_with_harmony(bed_path, rendered, fs_path)
            elif engine == "fluidsynth":
                return {"ok": False,
                        "reason": "fluidsynth harmony requested but no "
                        "fluidsynth binary or soundfont on this machine "
                        "(install: apt install fluidsynth + "
                        "nm music soundfont install)"}
        result = {
            "ok": True, "path": bed_path, "stems": stems,
            "engine": "dsp" if harmony_engine == "dsp" else "fluidsynth",
            "engine_detail": (
                "DSP drums/bass/harmony (no soundfont on this machine)"
                if harmony_engine == "dsp" else
                "DSP drums/bass + FluidSynth harmony (GM soundfont)"),
            "groove": {"genre": plan["genre"], "swing": plan["swing"],
                       "tempo": plan["tempo"], "key": plan["key"],
                       "mode": plan["mode"]},
            "sections": [{"name": s["name"], "role": s["role"],
                          "start_s": s["start_s"], "end_s": s["end_s"],
                          "energy": s["energy"], "gain": s["gain"]}
                         for s in plan["sections"]],
            "format": {"sample_rate": SAMPLE_RATE, "channels": 2},
            "duration_s": round(rendered["duration_s"], 3),
            "sparse": sparse,
            # what the study contributed to this plan (and, by
            # omission, what fell back to the genre library) — the
            # manifest reads this, never a rebuilt guess.
            "study": dict(plan.get("study", {})),
        }
        result["measured"] = self._measure(bed_path, spec)
        result["bible"] = self._bible_check(spec, result["measured"])
        return result

    @staticmethod
    def _remix_with_harmony(bed_path: str, rendered: dict[str, Any],
                            harmony_path: str) -> None:
        """Swap the DSP chords stem for the FluidSynth harmony in the
        mixed bed, at the same stem level. The bed keeps its drums,
        bass, sends and normalization."""
        from array import array as _array

        import numpy as np

        with wave.open(harmony_path, "rb") as w:
            sr = w.getframerate()
            raw = _array("h")
            raw.frombytes(w.readframes(w.getnframes()))
        harm = np.array(raw, dtype=np.float64) / 32767.0
        if w.getnchannels() == 2:
            h_l, h_r = harm[0::2], harm[1::2]
        else:
            h_l = h_r = harm
        # resample to the bed rate when needed (linear, documented)
        if sr != SAMPLE_RATE:
            idx = np.arange(int(len(h_l) * SAMPLE_RATE / sr))
            pos = idx * sr / SAMPLE_RATE
            j = np.clip(pos.astype(int), 0, len(h_l) - 2)
            frac = pos - j
            h_l = h_l[j] * (1 - frac) + h_l[j + 1] * frac
            h_r = h_r[j] * (1 - frac) + h_r[j + 1] * frac
        mix_l = rendered["mix_l"].copy()
        mix_r = rendered["mix_r"].copy()
        ch_l, ch_r = rendered["stems"]["chords"]
        n = min(len(mix_l), len(h_l))
        # remove the DSP chords (at their stem level), add the harmony
        mix_l[:n] = mix_l[:n] - ch_l[:n] * 0.55 + h_l[:n] * 0.55
        mix_r[:n] = mix_r[:n] - ch_r[:n] * 0.55 + h_r[:n] * 0.55
        peak = max(float(np.max(np.abs(mix_l))),
                   float(np.max(np.abs(mix_r))))
        scale = 0.85 / peak if peak > 0 else 1.0
        _write_wav_stereo(bed_path, mix_l * scale, mix_r * scale)

    def _produce_acestep(self, spec: Any, *, seed: int,
                         workdir: str, lora: str = "") -> dict[str, Any]:
        """The neural rung: ACE-Step, FED the song's groove spec.

        Fails honestly when the model cannot run here (no CUDA / no
        checkpoint) — the caller falls back to DSP and records it.
        A style LoRA rides the backend it was built for; with no
        LoRA the call stays exactly the shape make_bed's other
        callers use.
        """
        from .ace_step import ACEModelUnavailable, make_bed

        groove = getattr(spec, "groove", None)
        groove_dict = {
            "feel": getattr(groove, "feel", "") or "",
            "swing": float(getattr(groove, "swing", 0.0) or 0.0),
            "kick_style": getattr(groove, "kick_style", "") or "",
            "snare_style": getattr(groove, "snare_style", "") or "",
            "hat_style": getattr(groove, "hat_style", "") or "",
            "percussion": getattr(groove, "percussion", "") or "",
        } if groove is not None else None
        total_bars = sum(int(getattr(s, "bars", 8) or 8)
                         for s in (getattr(spec, "sections", []) or [])) or 16
        duration = max(15, min(240, int(total_bars * 4 * 60
                                         / max(40, float(getattr(
                                             spec, "tempo", 100) or 100)))))
        try:
            backend_kw: dict[str, Any] = {}
            if (lora or "").strip():
                from .ace_step import ACEStepBackend

                backend_kw["backend"] = ACEStepBackend(
                    lora_path=(lora or "").strip())
            res = make_bed(getattr(spec, "title", "") or "untitled",
                           style=getattr(spec, "style", "") or "afrobeats",
                           duration_s=duration, seed=seed,
                           context=self.context, workdir=workdir,
                           groove=groove_dict, **backend_kw)
        except ACEModelUnavailable as exc:
            return {"ok": False, "reason": f"ACE-Step unavailable: {exc}"}
        except Exception as exc:  # noqa: BLE001 — produce never raises
            return {"ok": False, "reason": f"ACE-Step failed: {exc}"}
        return {"ok": True, "path": res.audio_path, "stems": {},
                "engine": "ace-step",
                "engine_detail": f"ACE-Step 1.5 ({res.variant}) — "
                f"conditioned on the song's groove: {res.tags}",
                "groove": {"genre": getattr(spec, "style", ""),
                           "swing": groove_dict["swing"] if groove_dict else 0.0,
                           "tempo": float(getattr(spec, "tempo", 0) or 0),
                           "key": getattr(spec, "key", ""),
                           "mode": getattr(spec, "mode", "")},
                "sections": [],
                "format": {"sample_rate": 48000, "channels": 2},
                "duration_s": float(res.duration_s),
                "sparse": False,
                "measured": self._measure(res.audio_path, spec),
                "bible": None}

    @staticmethod
    def _measure(bed_path: str, spec: Any) -> dict[str, Any]:
        """The DJ desk measures the finished bed — detected BPM/key/
        energy are the song's measured facts, not the spec's claims."""
        try:
            from .dj_engine import analyze_track
            a = analyze_track(bed_path)
            tempo = float(getattr(spec, "tempo", 0) or 0)
            return {"bpm_detected": a.bpm, "bpm_source": a.bpm_source,
                    "key_detected": a.key, "mode_detected": a.mode,
                    "key_source": a.key_source,
                    "energy": round(a.energy, 3),
                    "duration_s": a.duration_s,
                    "bpm_matches_spec": bool(
                        a.bpm and tempo and abs(a.bpm - tempo) <= 2.0)}
        except Exception as exc:  # noqa: BLE001 — measurement is best-effort
            _log.info("beat measure failed: %s", exc)
            return {"bpm_detected": 0, "bpm_source": "unknown",
                    "key_detected": "", "mode_detected": "",
                    "key_source": "unknown", "energy": 0.0,
                    "duration_s": 0.0, "bpm_matches_spec": False}

    @staticmethod
    def _bible_check(spec: Any, measured: dict[str, Any]) -> Any:
        """The sonic bible is genre truth: score the produced bed
        against the stored bible when one exists. None when no bible
        is saved — the absence is recorded, not invented."""
        try:
            from .sonic_bible import TrackDescriptor, check_consistency, load_bible
            bible = load_bible()
            if bible is None:
                return None
            energy = 0.0
            sections = getattr(spec, "sections", []) or []
            if sections:
                energy = sum(float(getattr(s, "energy", 0.5) or 0.5)
                             for s in sections) / len(sections)
            track = TrackDescriptor(
                title=getattr(spec, "title", "") or "",
                key=getattr(spec, "key", "") or "C",
                mode=getattr(spec, "mode", "") or "minor",
                bpm=float(getattr(spec, "tempo", 0) or 0),
                genre=getattr(spec, "style", "") or "",
                energy=energy,
                palette=(genre_for(getattr(spec, "style", "")).name,
                         "drums", "bass"))
            return check_consistency(bible, track)
        except Exception as exc:  # noqa: BLE001 — bible is best-effort
            _log.info("beat bible check failed: %s", exc)
            return None


def produce_beat(spec: Any, *, seed: int = 7, workdir: str = "produced-beat",
                 sparse: bool = False, engine: str = "auto",
                 context: Any = None, lora: str = "",
                 study: dict[str, Any] | None = None) -> dict[str, Any]:
    """One-call beat production (the label path's seam)."""
    return BeatProducer(context).produce(
        spec, seed=seed, workdir=workdir, sparse=sparse, engine=engine,
        lora=lora, study=study)
