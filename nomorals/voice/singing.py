"""Singing voice synthesis — DiffSinger, wired as a real backend.

The mined truth: DiffSinger (MIT, MoonInTheRiver/DiffSinger) is the
open-source singing-voice synthesis standard — diffusion acoustic model
conditioned on a music score (lyrics + pitch), shallow diffusion for
speed, NSF-HiFiGAN vocoder. Voicebanks ship in the OpenUtau DiffSinger
format: drop a bank into ``~/.nomorals/svs/`` and sing.

Pipeline (the mitystudio/songmaker pattern):
    melody (notes + lyrics)
      → phonemes (simple English g2p, bank dsdict-aware)
      → durations + f0 curve (midi→Hz, portamento, vibrato)
      → DiffSinger ONNX acoustic model → mel-spectrogram
      → NSF-HiFiGAN vocoder → waveform
      → optional RVC timbre swap (user's voice sings)

``DiffSingerBackend`` follows the tts.py backend contract
(``name``, ``synthesize``) so UniversalTTS can select it; ``sing()`` is
the dedicated entry. Without a voicebank or onnxruntime, everything
raises honest unavailability — the DSP "chant" fallback lives in
emotion_dsp, never pretends to be singing.
"""

from __future__ import annotations

import math
import os
import wave
from array import array
from dataclasses import dataclass, field
from typing import Any, Optional

from ..core.logging_setup import get_logger
from . import rvc_bridge
from .failures import record_failure

_log = get_logger(__name__)

__all__ = [
    "SVS_DIR",
    "Note",
    "parse_melody",
    "midi_to_hz",
    "humanize",
    "export_midi",
    "DiffSingerBackend",
    "sing",
]


def SVS_DIR() -> str:
    d = os.environ.get("NM_SVS_DIR",
                       os.path.expanduser("~/.nomorals/svs"))
    os.makedirs(d, exist_ok=True)
    return d


@dataclass
class Note:
    """One sung syllable — now with OpenUtau-style expression curves.

    - ``dynamics``: DYN — per-note loudness 0.0–1.0 (default 0.8).
    - ``breathiness``: BREC — airy mix 0.0–1.0 (default 0.0).
    - ``tension``: TENC — vocal tension 0.0–1.0 (default 0.5); raises
      vibrato depth and edge when high.
    - ``vibrato``: multiplier on the default vibrato depth (0 = straight
      tone, 2 = operatic).
    """
    midi: int            # MIDI note number (60 = middle C)
    duration_s: float    # how long the syllable lasts
    lyric: str = ""      # the sung text ("-" = sustain, "SP" = rest)
    dynamics: float = 0.8
    breathiness: float = 0.0
    tension: float = 0.5
    vibrato: float = 1.0


def midi_to_hz(midi: int) -> float:
    return 440.0 * (2.0 ** ((midi - 69) / 12.0))


def parse_melody(text: str) -> list[Note]:
    """Parse "C4:0.5:hello D4:0.5:world" or "60:0.5:hello" into Notes.

    Note names: C0..B8 with optional #/b (C#4, Bb3). Duration in seconds.
    Lyric "-" sustains the previous syllable; "SP"/"rest" is silence.
    A 4th colon-field carries expression modifiers, comma-separated::

        "E4:1.2:love:vib=1.4,dyn=0.9 bre=0.3 ten=0.7"
    """
    _NAMES = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
    notes: list[Note] = []
    for tok in text.strip().split():
        parts = tok.split(":")
        if len(parts) < 2:
            continue
        pitch_s, dur_s = parts[0], parts[1]
        lyric = parts[2] if len(parts) > 2 else ""
        mods: dict[str, float] = {}
        if len(parts) > 3:
            for kv in parts[3].split(","):
                if "=" in kv:
                    k, v = kv.split("=", 1)
                    try:
                        mods[k.strip().lower()] = float(v)
                    except ValueError as e:
                        record_failure('singing.parse_melody:105', e)
        try:
            dur = float(dur_s)
        except ValueError:
            continue
        try:
            midi = int(pitch_s)
        except ValueError:
            m = pitch_s.strip().upper()
            if not m or m[0] not in _NAMES:
                continue
            semi = _NAMES[m[0]]
            i = 1
            if i < len(m) and m[i] == "#":
                semi += 1
                i += 1
            elif i < len(m) and m[i] == "B":
                semi -= 1
                i += 1
            try:
                octave = int(m[i:])
            except ValueError:
                continue
            midi = (octave + 1) * 12 + semi
        def _mod(*names: str, default: float) -> float:
            for nm in names:
                if nm in mods:
                    return mods[nm]
            return default

        notes.append(Note(
            midi=midi, duration_s=max(0.05, dur), lyric=lyric,
            dynamics=min(1.0, max(0.0, _mod("dyn", "dynamics",
                                            default=0.8))),
            breathiness=min(1.0, max(0.0, _mod("bre", "breath",
                                               "breathiness", default=0.0))),
            tension=min(1.0, max(0.0, _mod("ten", "tension",
                                            default=0.5))),
            vibrato=max(0.0, _mod("vib", "vibrato", default=1.0)),
        ))
    return notes


# --- tiny English g2p (fallback when no phonemizer installed) --------------

_VOWELS = "aeiouy"


def _simple_g2p(word: str) -> list[str]:
    """Naive syllable-ish phonemization. Honest scope: approximate."""
    w = "".join(c for c in word.lower() if c.isalpha())
    if not w:
        return ["SP"]
    # Split into crude phoneme chunks: consonant clusters + vowel groups
    import re
    chunks = re.findall(r"[^aeiouy]+|[aeiouy]+", w)
    return chunks or [w]


def _english_phonemes(word: str) -> list[str]:
    """Arpabet phonemes for one lyric word via the English G2P rung.

    The rung (``nomorals/media/g2p_en.py``, Wave 3c) answers from its
    CMUdict-pattern lexicon or its letter-to-sound rules; stress
    digits are stripped (note phonemes carry no stress). The naive
    chunker above remains the per-word fallback when the rung
    cannot answer or is unavailable — the incumbent behavior, kept.
    """
    try:
        from ..media.g2p_en import base_phoneme, g2p_en

        result = g2p_en(word)
        if result.phonemes:
            return [base_phoneme(p) for p in result.phonemes]
    except Exception as exc:  # noqa: BLE001 — fallback is the chunker
        record_failure("singing._english_phonemes", exc)
    return _simple_g2p(word)


def _f0_curve(notes: list[Note], sr: int, hop: int = 256,
              vibrato_rate: float = 5.5,
              vibrato_depth: float = 0.6,
              vibrato_cap: float = 0.4,
              vibrato_ramp_s: float = 0.3,
              glide_max_s: float = 0.08) -> list[float]:
    """Per-frame f0 with portamento between notes and vibrato on sustains.

    Each note's ``vibrato`` scales the depth; ``tension`` deepens it
    further (tense voices wobble more) — the PEXP/TENC idea from
    OpenUtau's DiffSinger expression set, applied to our curve.

    Pitch stability (label slice 3): the old shape let a belted chorus
    note wobble ±30 cents (61c peak-to-peak in the body — the slice-2
    vocal measures chorus median 25 cents, 12/35 notes past 50). A
    real singer's vibrato sits around ±10–20 cents, and it RAMPS IN
    over the first beat of a sustained note instead of starting at
    full depth. So the depth is capped (``vibrato_cap`` semitones,
    ±20 cents at the default) and ramped in over ``vibrato_ramp_s``
    from the sustained part's start; the portamento glide is bounded
    to ``glide_max_s`` so a big interval jump cannot swoop through
    the note's whole attack. The curve's body median stays on the
    written pitch — the cap steadies the note, it never retunes it.

    Timing (label slice 3, measured): the frame count used to be
    floored PER NOTE (``int(duration * sr / hop)``) — each note lost
    its fractional frame, ~6 ms a note, ~0.5 s over a song. The
    render drifted early against the score (verse on time, chorus
    ~0.45 s early, outro ~0.8 s early), so the vocal sat ahead of
    the beat AND pitch windows landed on neighbouring notes. Frame
    boundaries now come from CUMULATIVE time, so the total is exact
    and the drift is gone.
    """
    f0: list[float] = []
    prev_hz: Optional[float] = None
    t_s = 0.0
    for n in notes:
        start = round(t_s * sr / hop)
        t_s += n.duration_s
        end = round(t_s * sr / hop)
        frames = max(1, end - start)
        if n.lyric.upper() in ("SP", "REST"):
            f0.extend([0.0] * frames)
            prev_hz = None
            continue
        hz = midi_to_hz(n.midi)
        # Portamento: glide from previous note over first 15% of frames,
        # bounded so a big jump cannot swoop the whole attack.
        glide = 0
        if prev_hz:
            glide = min(max(1, int(frames * 0.15)),
                        max(1, int(glide_max_s * sr / hop)))
        depth = min(vibrato_depth * n.vibrato * (0.7 + 0.6 * n.tension),
                    vibrato_cap)
        sustain_start = int(frames * 0.25)
        for i in range(frames):
            if i < glide and prev_hz:
                t = i / glide
                base = prev_hz + (hz - prev_hz) * (t * t * (3 - 2 * t))
            else:
                base = hz
            # Vibrato on sustained notes (not the attack), ramped in
            # from the sustained part's start — a short note stays
            # mostly straight, a long note grows into its wobble.
            if i > sustain_start and n.duration_s > 0.3 and depth > 0.01:
                ramp = min(1.0, (i - sustain_start) * hop / sr
                           / max(0.05, vibrato_ramp_s))
                vib = math.sin(2 * math.pi * vibrato_rate * i * hop / sr)
                base *= 2.0 ** (vib * depth * ramp / 12.0 / 2.0)
            f0.append(base)
        prev_hz = hz
    return f0


def humanize(notes: list[Note], seed: int = 0,
             timing_ms: float = 12.0, pitch_cents: float = 8.0) -> list[Note]:
    """Anti-robot pass: tiny timing + pitch jitter per note.

    Deterministic per seed. Returns NEW notes (input untouched).
    ``timing_ms`` jitters durations, ``pitch_cents`` detunes the f0
    curve seed — enough to kill the machine-gun effect, not enough to
    sound out of tune.
    """
    import random
    rng = random.Random(seed or 1)
    out: list[Note] = []
    for n in notes:
        jitter = rng.uniform(-timing_ms, timing_ms) / 1000.0
        detune = rng.uniform(-pitch_cents, pitch_cents) / 100.0
        out.append(Note(
            midi=n.midi, lyric=n.lyric,
            duration_s=max(0.05, n.duration_s + jitter),
            dynamics=min(1.0, max(0.0,
                                  n.dynamics + rng.uniform(-0.05, 0.05))),
            breathiness=n.breathiness, tension=n.tension,
            vibrato=n.vibrato * (1.0 + detune * 0.1),
        ))
    return out


def _apply_expression(samples: array, notes: list[Note],
                      sr: int) -> array:
    """DYN/BREC per-note expression on rendered audio (post-stage).

    Note boundaries come from durations (the render is sequential, so
    spans line up). Dynamics = per-note gain; breathiness = per-note
    airy noise mix. Honest DSP on the waveform — the neural
    DiffSinger bank renders the notes, this shapes their delivery.
    """
    from .emotion_dsp import add_breathiness
    out = array("h", samples)
    pos = 0
    for n in notes:
        span = int(n.duration_s * sr)
        end = min(len(out), pos + span)
        if end <= pos:
            pos = end
            continue
        if abs(n.dynamics - 0.8) > 0.01:
            gain = n.dynamics / 0.8
            for i in range(pos, end):
                out[i] = int(max(-32768, min(32767, out[i] * gain)))
        if n.breathiness > 0.01:
            seg = array("h", out[pos:end])
            seg = add_breathiness(seg, sr,
                                  amount=min(0.3, n.breathiness * 0.25))
            out[pos:end] = seg
        pos = end
    return out


def export_midi(notes: list[Note], path: str = "",
                tempo_bpm: float = 120.0) -> str:
    """Notes → Standard MIDI File (type 0), lyrics as meta events.

    Pure stdlib SMF writer — drop the result into any DAW. Rests become
    gaps; "-" sustains extend the previous note.
    """
    import struct as _struct
    tpq = 480
    us_per_beat = int(60_000_000 / max(20.0, tempo_bpm))
    timeline: list[tuple[int, int, bytes]] = []  # (tick, order, data)
    order = 0

    def _at(tick: int, data: bytes) -> None:
        nonlocal order
        timeline.append((tick, order, data))
        order += 1

    def _varlen(value: int) -> bytes:
        out = bytearray([value & 0x7F])
        value >>= 7
        while value:
            out.insert(0, (value & 0x7F) | 0x80)
            value >>= 7
        out[-1] &= 0x7F
        return bytes(out)

    _at(0, b"\xff\x51\x03" + _struct.pack(">I", us_per_beat)[1:])
    tick = 0
    last_off_idx = -1  # timeline index of the most recent note-off
    for n in notes:
        dur_ticks = max(1, int(n.duration_s * tempo_bpm / 60.0 * tpq))
        if n.lyric.upper() in ("SP", "REST"):
            tick += dur_ticks
            last_off_idx = -1
            continue
        if n.lyric == "-" and last_off_idx >= 0:
            # sustain: push the previous note's note-off later
            t, o, data = timeline[last_off_idx]
            timeline[last_off_idx] = (t + dur_ticks, o, data)
            tick += dur_ticks
            continue
        vel = int(40 + 80 * max(0.0, min(1.0, n.dynamics)))
        _at(tick, bytes([0x90, n.midi & 0x7F, vel]))
        lyric = n.lyric.encode("utf-8", "replace")[:127]
        _at(tick, b"\xff\x05" + _varlen(len(lyric)) + lyric)
        _at(tick + dur_ticks, bytes([0x80, n.midi & 0x7F, 0x40]))
        last_off_idx = len(timeline) - 1
        tick += dur_ticks
    _at(tick, b"\xff\x2f\x00")  # end of track
    timeline.sort(key=lambda e: (e[0], e[1]))
    events = bytearray()
    abs_tick = 0
    for t, _o, data in timeline:
        events.extend(_varlen(max(0, t - abs_tick)))
        events.extend(data)
        abs_tick = max(abs_tick, t)
    track = (b"MTrk" + _struct.pack(">I", len(events)) + bytes(events))
    header = (b"MThd" + _struct.pack(">IHHH", 6, 0, 1, tpq))
    dest = path or "melody.mid"
    with open(dest, "wb") as fh:
        fh.write(header + track)
    return dest


def _read_dsconfig(bank: str) -> dict[str, Any]:
    """Read a bank's dsconfig.yaml (tolerant: missing file → {})."""
    import os
    path = os.path.join(bank, "dsconfig.yaml")
    if not os.path.exists(path):
        return {}
    try:
        import yaml  # local import: only needed for DiffSinger banks
        with open(path, encoding="utf-8") as fh:
            return dict(yaml.safe_load(fh) or {})
    except Exception as exc:  # noqa: BLE001 — a bad config fails loudly below
        _log.warning("singing: unreadable dsconfig.yaml in %s: %s", bank, exc)
        return {}


def _resolve_bank_files(bank: str) -> dict[str, Any]:
    """Resolve a DiffSinger bank directory to its model files.

    Real banks (TIGER v102 and kin) ship the predictor-subfolder layout:
    ``dsacoustic/<name>.onnx`` (acoustic), ``dsvocoder/<name>.onnx``
    (vocoder), ``dsacoustic/phonemes.txt`` (token table), speaker
    ``.emb`` files, ``dsconfig.yaml`` (sample rate, hop, max depth,
    speakers). The older flat layout (``acoustic.onnx`` /
    ``vocoder.onnx`` / ``dsdict.yaml`` in the bank root) is accepted
    too. Returns the resolved paths + parameters; raises RuntimeError
    with the missing piece named.
    """
    import os
    cfg = _read_dsconfig(bank)

    def _pick(*cands: str) -> str:
        for c in cands:
            if c and os.path.exists(c):
                return c
        return ""

    acoustic = _pick(
        os.path.join(bank, str(cfg.get("acoustic", "") or "")),
        os.path.join(bank, "acoustic.onnx"))
    if not acoustic:
        # no dsconfig pointer: any model in the acoustic subfolder
        ac_dir = os.path.join(bank, "dsacoustic")
        if os.path.isdir(ac_dir):
            for n in sorted(os.listdir(ac_dir)):
                if n.endswith(".onnx"):
                    acoustic = os.path.join(ac_dir, n)
                    break
    if not acoustic:
        raise RuntimeError(
            f"voicebank {bank} has no acoustic model — expected "
            "dsacoustic/<name>.onnx (per dsconfig.yaml) or acoustic.onnx")
    phonemes = _pick(
        os.path.join(bank, str(cfg.get("phonemes", "") or "")),
        os.path.join(bank, "dsacoustic", "phonemes.txt"),
        os.path.join(bank, "phonemes.txt"))
    vocoder = ""
    voc_dir = str(cfg.get("vocoder", "") or "")
    if voc_dir:
        vd = os.path.join(bank, voc_dir)
        if os.path.isdir(vd):
            for n in sorted(os.listdir(vd)):
                if n.endswith(".onnx"):
                    vocoder = os.path.join(vd, n)
                    break
    vocoder = vocoder or _pick(
        os.path.join(bank, "dsvocoder", "tgm_hifigan.onnx"),
        os.path.join(bank, "vocoder.onnx"))
    if not vocoder:
        raise RuntimeError(
            f"voicebank {bank} has no vocoder — expected dsvocoder/*.onnx")
    speakers: list[str] = []
    for sp in (cfg.get("speakers") or []):
        sp_path = os.path.join(bank, str(sp))
        if os.path.exists(sp_path + ".emb"):
            speakers.append(sp_path + ".emb")
        elif os.path.exists(sp_path):
            speakers.append(sp_path)
    if not speakers:
        for root, _dirs, files in os.walk(bank):
            for f in sorted(files):
                if f.endswith(".emb"):
                    speakers.append(os.path.join(root, f))
            if speakers:
                break
    table: list[str] = []
    if phonemes:
        with open(phonemes, encoding="utf-8") as fh:
            table = [ln.strip() for ln in fh if ln.strip()]
    if not table:
        raise RuntimeError(
            f"voicebank {bank} has no phoneme table — expected "
            "dsacoustic/phonemes.txt (the token ids come from that file)")
    return {
        "acoustic": acoustic, "vocoder": vocoder, "phonemes": phonemes,
        "table": table,
        "sample_rate": int(cfg.get("sample_rate") or 44100),
        "hop_size": int(cfg.get("hop_size") or 512),
        "max_depth": int(cfg.get("max_depth") or 400),
        "speakers": speakers,
    }


class DiffSingerBackend:
    """DiffSinger singing backend (tts.py backend contract + sing())."""

    name = "diffsinger"
    supports_native_tags = False
    supports_cloning = False
    supports_streaming = False
    supports_singing = True
    sample_rate = 44100

    def __init__(self, voicebank: str = "", *, steps: int = 20,
                 voice_mode: str = "") -> None:
        self.voicebank = voicebank or self._default_bank()
        # a bare bank NAME ("TIGER") resolves against ~/.nomorals/svs/
        if self.voicebank and not os.path.isdir(self.voicebank):
            named = os.path.join(SVS_DIR(), self.voicebank)
            if os.path.isdir(named):
                self.voicebank = named
        if not self.voicebank:
            raise RuntimeError(
                "no DiffSinger voicebank found — drop an OpenUtau "
                f"DiffSinger bank into {SVS_DIR()}/")
        try:
            import onnxruntime as ort  # noqa
        except ImportError as exc:
            raise RuntimeError(
                "onnxruntime not installed — pip install onnxruntime "
                "for DiffSinger singing") from exc
        self._files = _resolve_bank_files(self.voicebank)
        self.sample_rate = self._files["sample_rate"]
        self.hop_size = self._files["hop_size"]
        self.steps = max(1, min(100, int(steps or 20)))
        self._spk_embed = self._load_spk_embed(voice_mode)
        self._sessions: dict[str, Any] | None = None

    def _default_bank(self) -> str:
        d = SVS_DIR()
        try:
            for n in sorted(os.listdir(d)):
                p = os.path.join(d, n)
                if not os.path.isdir(p):
                    continue
                # real banks carry dsconfig.yaml at the root (TIGER and
                # kin); the flat layout carries dsdict.yaml instead.
                if (os.path.exists(os.path.join(p, "dsconfig.yaml"))
                        or os.path.exists(os.path.join(p, "dsdict.yaml"))):
                    return p
        except OSError as e:
            record_failure('singing.DiffSingerBackend._default_bank:355', e)
        return ""

    def _load_spk_embed(self, voice_mode: str = "") -> Any:
        """The 256-float speaker embedding for the chosen voice mode."""
        import numpy as np
        speakers = self._files["speakers"]
        chosen = ""
        if voice_mode:
            for s in speakers:
                if voice_mode.lower() in os.path.basename(s).lower():
                    chosen = s
                    break
        chosen = chosen or (speakers[0] if speakers else "")
        if not chosen:
            return None
        with open(chosen, "rb") as fh:
            raw = fh.read()
        vals = np.frombuffer(raw, dtype=np.float32)
        if vals.size != 256:
            raise RuntimeError(
                f"speaker embedding {chosen} has {vals.size} floats, "
                "expected 256")
        return vals

    def _load_sessions(self):
        import onnxruntime as ort
        if self._sessions is not None:
            return self._sessions
        # No CPU memory arena: onnxruntime's arena holds the render's
        # peak (~3.3 GB on a full vocal) for reuse and never returns
        # it to the OS, so a later RVC conversion in the same process
        # (or a worker beside it) OOMs a small box. Without the
        # arena the memory is freed when the sessions are dropped
        # (see sing(): the sessions are released before the RVC
        # conversion). One-shot rendering, so the arena buys
        # nothing here.
        opts = ort.SessionOptions()
        opts.enable_cpu_mem_arena = False
        sess = {"acoustic": ort.InferenceSession(
            self._files["acoustic"], providers=["CPUExecutionProvider"],
            sess_options=opts)}
        sess["vocoder"] = ort.InferenceSession(
            self._files["vocoder"], providers=["CPUExecutionProvider"],
            sess_options=opts)
        self._sessions = sess
        return sess

    def _score_arrays(self, notes: list[Note]):
        """Notes → the acoustic model's inputs (score-driven, literal
        timing + literal pitch: durations and f0 come from the written
        score, not the dsdur/dspitch predictors).

        Returns (tokens, durations, f0, gender, velocity) as numpy
        arrays plus the frame count. Phonemes come from
        :func:`_english_phonemes` mapped through the bank's own
        phoneme table (line number = token id); unknown phonemes are
        dropped (their frames go to their siblings) and logged.
        """
        import numpy as np
        sr = self.sample_rate
        hop = self.hop_size
        table = self._files["table"]
        index = {p.lower(): i for i, p in enumerate(table)}
        sp_id = index.get("sp", 1)
        tokens: list[int] = []
        durations: list[int] = []
        velocity: list[float] = []  # per FRAME (expanded below)
        prev_phons: list[str] = []
        # Frame boundaries from CUMULATIVE time (label slice 3): the
        # old per-note floor (int(duration * sr / hop)) lost ~6 ms a
        # note and the render drifted early against the score. The
        # total now matches the score exactly, and _f0_curve uses the
        # same rule, so the two agree by construction.
        t_s = 0.0
        for n in notes:
            start = round(t_s * sr / hop)
            t_s += n.duration_s
            end = round(t_s * sr / hop)
            frames = max(1, end - start)
            if n.lyric.upper() in ("SP", "REST", ""):
                tokens.append(sp_id)
                durations.append(frames)
                velocity.extend([0.0] * frames)
                prev_phons = []
                continue
            if n.lyric == "-":
                # melisma: hold the previous vowel — repeat its last
                # phoneme rather than re-articulating a consonant.
                phons = prev_phons[-1:] if prev_phons else ["ah"]
            else:
                phons = _english_phonemes(n.lyric)
            phons = [p.lower() for p in phons]
            known = [p for p in phons if p in index]
            dropped = [p for p in phons if p not in index]
            if dropped:
                _log.info("singing: phonemes not in bank, dropped: %s",
                          ",".join(sorted(set(dropped))))
            if not known:
                known = ["ah"]
            prev_phons = known
            per = frames // len(known)
            rem = frames - per * len(known)
            for j, p in enumerate(known):
                tokens.append(index[p])
                durations.append(per + (1 if j < rem else 0))
            velocity.extend([max(0.0, min(1.0, n.dynamics))] * frames)
        n_frames = int(sum(durations))
        f0 = _f0_curve(notes, sr, hop)
        # _f0_curve uses the same cumulative-time rule, so its length
        # matches the token frames; pad/trim defensively.
        if len(f0) < n_frames:
            f0 = f0 + [f0[-1] if f0 else 0.0] * (n_frames - len(f0))
        elif len(f0) > n_frames:
            f0 = f0[:n_frames]
        gender = [0.0] * n_frames
        return (
            np.array([tokens], dtype=np.int64),
            np.array([durations], dtype=np.int64),
            np.array([f0], dtype=np.float32),
            np.array([gender], dtype=np.float32),
            np.array([velocity], dtype=np.float32),
            n_frames,
        )

    def sing(self, notes: list[Note] | str,
             rvc_model: str = "") -> dict[str, Any]:
        """Render notes to a sung wav. Returns {"path", ...}."""
        if isinstance(notes, str):
            notes = parse_melody(notes)
        if not notes:
            raise ValueError("no notes to sing")
        sessions = self._load_sessions()
        sr = self.sample_rate
        tokens, durations, f0, gender, velocity, n_frames = (
            self._score_arrays(notes))
        import numpy as np
        # speaker embedding tiled per frame
        if self._spk_embed is not None:
            spk = np.tile(self._spk_embed[None, None, :],
                          (1, n_frames, 1)).astype(np.float32)
        else:
            spk = np.zeros((1, n_frames, 256), dtype=np.float32)
        # classic export: depth = step count (clamped to the bank's
        # max_depth), speedup = stride through the 1000-step schedule
        # (depth // steps iterations).
        depth = int(self._files["max_depth"])
        speedup = max(1, depth // self.steps)
        acoustic_in = {
            "tokens": tokens, "durations": durations, "f0": f0,
            "gender": gender, "velocity": velocity, "spk_embed": spk,
            "depth": np.array(depth, dtype=np.int64),
            "speedup": np.array(speedup, dtype=np.int64),
        }
        mel = sessions["acoustic"].run(None, acoustic_in)[0]
        wav_f = sessions["vocoder"].run(
            None, {"mel": mel, "f0": f0})[0]
        wav_f = np.clip(wav_f.flatten(), -1.0, 1.0)
        samples = array("h", (wav_f * 32767).astype(np.int16).tolist())
        # DYN/BREC per-note expression (post-stage on the render)
        samples = _apply_expression(samples, notes, sr)
        import tempfile
        out = tempfile.mktemp(prefix="sing_", suffix=".wav")
        with wave.open(out, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(sr)
            w.writeframes(samples.tobytes())
        # Release the ONNX sessions before the RVC conversion: the
        # conversion loads torch + HuBERT + the RVC generator, and
        # holding both stacks at once OOMs a small box (measured
        # 2026-12-03 — the slice-5 prove died at 6 GB with both live).
        # The sessions reload lazily on the next sing() call
        # (_load_sessions), so nothing is lost — the wav is already
        # on disk.
        if rvc_model:
            self._sessions = None
            import gc
            gc.collect()
            # Return the freed heap to the OS before the RVC
            # workers spawn: the ONNX sessions' arenas can sit
            # in glibc's free lists after gc.collect() and the
            # stage child would otherwise hold ~1 GB while a
            # segment worker peaks beside it (measured 2026-12-03
            # — the flagship conversion died at 6 GB with the
            # stage child at 0.9 GB and a 4.7 GB worker).
            # Best-effort: a platform without malloc_trim just
            # keeps the memory.
            try:
                import ctypes
                ctypes.CDLL("libc.so.6").malloc_trim(0)
            except Exception:  # noqa: BLE001 - best effort only
                pass
        # Optional: user's timbre sings via RVC. The result says
        # honestly whether the timbre applied — the label refuses a
        # track whose named voice did not apply, instead of shipping
        # the base bank vocal in silence (the shared backend stays
        # lenient for the TTS path, which reads rvc_applied itself).
        rvc_applied = False
        rvc_index_fallback = False
        if rvc_model:
            try:
                models = rvc_bridge.list_models()
                model = next((m for m in models if m.name == rvc_model),
                             None)
                if model is not None:
                    conv = rvc_bridge.convert(out, model,
                                              resample_sr=sr)
                    out = conv["path"]
                    rvc_applied = True
                    rvc_index_fallback = bool(conv.get("index_fallback"))
            except Exception as exc:  # noqa: BLE001 — bank voice is fine
                _log.info("singing: RVC timbre unavailable: %s", exc)
        out_sr = sr
        if rvc_applied:
            try:
                with wave.open(out, "rb") as w:
                    out_sr = int(w.getframerate())
            except Exception:  # noqa: BLE001 — rate is a nicety
                out_sr = sr
        _log.info("diffsinger sing ok: %d notes -> %s", len(notes), out)
        return {"ok": True, "path": out, "backend": "diffsinger",
                "notes": len(notes), "sample_rate": out_sr,
                "rvc_applied": rvc_applied,
                "rvc_model": rvc_model if rvc_applied else "",
                "rvc_index_fallback": rvc_index_fallback}

    def synthesize(self, text: str, voice: Optional[Any],
                   *, instruct: str = "") -> Any:
        """tts.py contract: plain text → sung on a default melody.

        Honest scope: without a melody this is speech-shaped chanting, not
        composed song. Real songs go through sing().
        """
        # Simple default melody: gentle rise/fall across words
        words = [w for w in text.split() if w.strip()]
        base = 60  # C4
        contour = [0, 2, 4, 2, 0, -2, 0, 2]
        notes = []
        for i, w in enumerate(words):
            midi = base + contour[i % len(contour)]
            notes.append(Note(midi=midi, duration_s=0.45, lyric=w))
        result = self.sing(notes)
        import wave as _w
        with _w.open(result["path"], "rb") as fh:
            return array("h", fh.readframes(fh.getnframes()))


def sing(melody: str | list[Note], voicebank: str = "",
         rvc_model: str = "") -> dict[str, Any]:
    """One-call singing: melody string → wav path."""
    backend = DiffSingerBackend(voicebank=voicebank)
    return backend.sing(melody, rvc_model=rvc_model)
