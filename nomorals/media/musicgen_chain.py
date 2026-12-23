"""Music generation chain — the full pipeline, one call, honest stages.

Tier 0. Architecture (preserved, not reinvented):

    LYRICS + TONES → DRAFT score (notes) → BED (ACE-Step + LoRA)
    → VOCAL DiffSinger (notes + lyrics → phonemes → F0 → ONNX → HiFiGAN)
    → RVC timbre swap (preserves prosody/melody) → MASTER

Invariants enforced here:
* Melody is NOTES, not audio — stems + MIDI + spec are written for
  every song, so any song is reproducible from its spec.
* Tones never contradict melody (draft passes through tone_fix_melody).
* Stems always exist in the manifest (real paths when produced,
  ``missing`` otherwise — never a fake path).
* Licence is a LABEL, not a gate: the manifest records the
  ``commercial_use`` flag per model used (see
  :mod:`nomorals.media.model_license`). Everything is usable for
  personal AI; if a track ever goes public, "was any non-commercial?"
  is a query on the manifest, not an audit. Nothing here blocks a
  run on licence grounds.
* Scope is UNIVERSAL, Nigeria as DEFAULT (language "yo", genre
  "afrobeats" are the default pack — owner context, least-served,
  best place to start), never the boundary. N packs, nation-generic.

Every stage reports its real status: ``real`` (a model ran),
``fake`` (an injected test double ran — labelled as such in the
manifest and the result), or ``skipped`` (model absent, with the
reason). ``ok`` is True only when the draft AND at least one real
or fake audio stage produced audio. A chain with no audio at all
returns ``ok: False`` — never a fake pass.

Backends are injectable (``bed_fn``, ``vocal_fn``, ``rvc_fn``,
``master_fn``) so tests can run the whole chain with fakes while
production passes nothing and gets the real backends.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import wave
from array import array
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..core.logging_setup import get_logger
from .model_license import can_ship, licence_audit
from .tonal_g2p import profile_for, syllabify, tone_fix_melody

_log = get_logger(__name__)

__all__ = [
    "ChainRequest",
    "ChainStage",
    "ChainResult",
    "draft_melody",
    "write_midi",
    "write_sine_wav",
    "fake_bed",
    "fake_vocal",
    "run_chain",
    "route_stage_models",
    "register",
]

# Major-scale degrees for the deterministic draft contour.
_MAJOR = (0, 2, 4, 5, 7, 9, 11)
_KEY_ROOTS = {"C": 60, "D": 62, "E": 64, "F": 65, "G": 67, "A": 69, "B": 71,
              "C#": 61, "D#": 63, "F#": 66, "G#": 68, "A#": 70,
              "Bb": 70, "Eb": 63, "Ab": 68, "Db": 61, "Gb": 66}


@dataclass
class ChainRequest:
    title: str = "hello-world"
    lyrics: str = "Mo dé, ayọ dé"   # Yoruba hello-world line (default)
    language: str = "yo"
    genre: str = "afrobeats"
    key: str = "C"
    bpm: float = 100.0
    seed: int = 0
    voicebank: str = ""       # DiffSinger bank dir ("" = auto-detect)
    rvc_model: str = ""       # RVC model name ("" = skip RVC stage)
    audience: str = "private"  # "private" | "commercial" — LABEL only, never gates
    workdir: str = "musicgen_out"
    lora: str = ""            # LoRA adapter path ("" = base ACE-Step)
    reference_path: str = ""  # reference track for Matchering mastering
    bed_duration_s: int = 60
    quality_level: str = "standard"  # fidelity ladder rung: draft |
    # standard | high | master — the minimum model-quality bar route()
    # enforces per stage (QualityLadder min_quality).
    catalogue_path: str = ""  # label catalogue store ("" = the default
    # store — the chain is a label run, so its record lands on the shelf)


@dataclass
class ChainStage:
    name: str
    status: str               # "real" | "fake" | "skipped"
    path: str = ""
    detail: str = ""


@dataclass
class ChainResult:
    ok: bool
    title: str
    stages: list[ChainStage] = field(default_factory=list)
    master_path: str = ""
    midi_path: str = ""
    spec_path: str = ""
    manifest_path: str = ""
    note: str = ""
    error: str = ""

    def stage_status(self, name: str) -> str:
        for s in self.stages:
            if s.name == name:
                return s.status
        return "missing"


def draft_melody(lyrics: str, language: str = "yo", key: str = "C",
                 bpm: float = 100.0, seed: int = 0,
                 base_midi: int | None = None) -> list[tuple[int, float, float]]:
    """LYRICS+TONES → DRAFT score (notes).

    Deterministic: each syllable gets one note. The contour is a
    seeded stepwise walk on the major scale (phrase arch: rise to the
    middle, fall to the end), then :func:`tone_fix_melody` rewrites any
    note that contradicts the lyric's tone. The LLM-first path
    (composer_llm / SongSpec melody_abc) replaces this contour with
    the model's melody — but it still flows through the same tone fix.
    """
    import random
    rng = random.Random(seed)
    root = base_midi if base_midi is not None else _KEY_ROOTS.get(
        (key or "C").upper(), 60)
    beat_s = 60.0 / max(1.0, bpm)
    syllables: list[str] = []
    for word in (lyrics or "").split():
        syllables.extend(syllabify(word, language))
    if not syllables:
        syllables = ["la"]
    notes: list[tuple[int, float, float]] = []
    degree = 0
    n = len(syllables)
    for i, _syl in enumerate(syllables):
        # phrase arch: climb toward the middle, descend to the end.
        # The walk is biased toward the arch target — the bias term
        # used to be multiplied by 0, leaving a bare random walk.
        target = 2 if i < n / 2 else -2
        bias = 1 if degree < target else (-1 if degree > target else 0)
        degree += rng.choice([-1, 0, 0, 1]) + bias
        degree = max(-3, min(5, degree))
        octave, step = divmod(degree, len(_MAJOR))
        midi = root + octave * 12 + _MAJOR[step]
        notes.append((midi, round(i * beat_s * 0.9, 3), round(beat_s * 0.9, 3)))
    fixed = tone_fix_melody(" ".join(syllables), notes, language)
    return [(int(p), float(s), float(d)) for p, s, d in fixed]


def write_midi(notes: list[tuple[int, float, float]], path: str,
               bpm: float = 100.0) -> str:
    """Write a real Standard MIDI File (format 0) from notes. Stdlib only."""
    ticks_per_beat = 480
    tick_s = 60.0 / max(1.0, bpm) / ticks_per_beat
    events: list[tuple[int, bytes]] = []
    for midi, start, dur in notes:
        on = int(round(start / tick_s))
        off = int(round((start + dur) / tick_s))
        events.append((on, bytes([0x90, midi & 0x7F, 90])))
        events.append((off, bytes([0x80, midi & 0x7F, 0])))
    # tempo meta event at tick 0
    tempo = int(round(60_000_000 / max(1.0, bpm)))
    events.append((0, bytes([0xFF, 0x51, 0x03,
                             (tempo >> 16) & 0xFF, (tempo >> 8) & 0xFF,
                             tempo & 0xFF])))
    events.sort(key=lambda e: (e[0], e[1]))
    track = bytearray()
    last = 0
    for tick, payload in events:
        delta = tick - last
        last = tick
        # variable-length quantity
        vlq = bytearray([delta & 0x7F])
        delta >>= 7
        while delta:
            vlq.insert(0, (delta & 0x7F) | 0x80)
            delta >>= 7
        track.extend(vlq)
        track.extend(payload)
    track.extend(b"\x00\xff\x2f\x00")  # end of track
    header = (b"MThd" + (6).to_bytes(4, "big") + (0).to_bytes(2, "big")
              + (1).to_bytes(2, "big") + ticks_per_beat.to_bytes(2, "big"))
    chunk = b"MTrk" + len(track).to_bytes(4, "big") + bytes(track)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(header + chunk)
    return path


def write_sine_wav(path: str, freq: float = 440.0, duration_s: float = 1.0,
                   sample_rate: int = 24000, volume: float = 0.3) -> str:
    """Write a real (non-silent) sine WAV. Used by test doubles only."""
    n = int(duration_s * sample_rate)
    samples = array("h", (int(volume * 32767 * math.sin(
        2 * math.pi * freq * i / sample_rate)) for i in range(n)))
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(samples.tobytes())
    return path


def fake_bed(notes: list, lyrics: str, workdir: str, **_kw: Any) -> str:
    """Test double for the ACE-Step bed: a real sine WAV, labelled fake."""
    return write_sine_wav(os.path.join(workdir, "bed-fake.wav"),
                          freq=220.0, duration_s=2.0)


def fake_vocal(notes: list, lyrics: str, workdir: str, **_kw: Any) -> str:
    """Test double for the DiffSinger vocal: a real sine WAV, labelled fake."""
    return write_sine_wav(os.path.join(workdir, "vocal-fake.wav"),
                          freq=440.0, duration_s=2.0)


def _read_wav(path: str) -> tuple[int, int, int, array]:
    with wave.open(path, "rb") as w:
        return (w.getframerate(), w.getnchannels(), w.getsampwidth(),
                array("h", w.readframes(w.getnframes())))


def _resample(samples: array, src_sr: int, dst_sr: int) -> array:
    """Linear-interpolation resample (documented, simple, real)."""
    if src_sr == dst_sr:
        return samples
    ratio = dst_sr / src_sr
    out = array("h")
    for i in range(int(len(samples) * ratio)):
        pos = i / ratio
        j = int(pos)
        frac = pos - j
        a = samples[j] if j < len(samples) else 0
        b = samples[j + 1] if j + 1 < len(samples) else 0
        out.append(int(a + (b - a) * frac))
    return out


def _mix_wavs(bed_path: str, vocal_path: str, out_path: str) -> str:
    """Mix bed + vocal to one WAV (linear resample to the bed's rate)."""
    sr_b, _, _, bed = _read_wav(bed_path)
    sr_v, _, _, voc = _read_wav(vocal_path)
    voc = _resample(voc, sr_v, sr_b)
    n = max(len(bed), len(voc))
    mixed = array("h")
    for i in range(n):
        b = bed[i] if i < len(bed) else 0
        v = voc[i] if i < len(voc) else 0
        mixed.append(int(max(-32767, min(32767, b * 0.7 + v * 0.7))))
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with wave.open(out_path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr_b)
        w.writeframes(mixed.tobytes())
    return out_path


def _mix_stereo_wavs(bed_path: str, vocal_path: str, out_path: str) -> str:
    """Mix a stereo bed + a (mono or stereo) vocal to one stereo WAV.

    The vocal sits centred (the same vocal in both channels); the
    bed keeps its stereo image. The vocal is linearly resampled to
    the bed's rate, per channel when it is stereo. The mono helper
    above is untouched — pipeline B and the old label path still use
    it; the beat-producer label path uses this one when its bed is
    stereo (44.1 kHz), so the finished track is stereo, not a mono
    fold-down of a stereo beat.
    """
    sr_b, ch_b, _, bed = _read_wav(bed_path)
    sr_v, ch_v, _, voc = _read_wav(vocal_path)
    if ch_v == 2:
        voc_l = _resample(array("h", voc[0::2]), sr_v, sr_b)
        voc_r = _resample(array("h", voc[1::2]), sr_v, sr_b)
    else:
        voc_l = voc_r = _resample(voc, sr_v, sr_b)
    if ch_b == 2:
        bed_l, bed_r = bed[0::2], bed[1::2]
    else:
        bed_l = bed_r = bed
    n = max(len(bed_l), len(voc_l))
    mixed = array("h")
    for i in range(n):
        b_l = bed_l[i] if i < len(bed_l) else 0
        b_r = bed_r[i] if i < len(bed_r) else 0
        v_l = voc_l[i] if i < len(voc_l) else 0
        v_r = voc_r[i] if i < len(voc_r) else 0
        mixed.append(int(max(-32767, min(32767, b_l * 0.7 + v_l * 0.7))))
        mixed.append(int(max(-32767, min(32767, b_r * 0.7 + v_r * 0.7))))
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with wave.open(out_path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr_b)
        w.writeframes(mixed.tobytes())
    return out_path


def _master_wav(src_path: str, out_path: str) -> str:
    """Master one WAV through the real mastering chain (stdlib DSP)."""
    from ..voice.mastering import master as _master
    sr, _, _, samples = _read_wav(src_path)
    out_samples, _stages = _master(samples, sr, fade_ms=25.0)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with wave.open(out_path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(out_samples.tobytes())
    return out_path


def _master_stereo_wav(src_path: str, out_path: str, *,
                       target_peak: float = 0.89) -> str:
    """Master one stereo WAV: the same chain, per channel.

    The mastering chain is mono (one array in, one array out), so a
    stereo track is mastered channel by channel with the same
    settings — the image stays intact, the loudness matches. A mono
    source masters exactly like ``_master_wav``.
    """
    from ..voice.mastering import master as _master
    sr, ch, _, samples = _read_wav(src_path)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    if ch != 2:
        if target_peak == 0.89:
            return _master_wav(src_path, out_path)
        out_samples, _stages = _master(samples, sr,
                                       target_peak=target_peak,
                                       fade_ms=25.0)
        with wave.open(out_path, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(sr)
            w.writeframes(out_samples.tobytes())
        return out_path
    left, _stages = _master(array("h", samples[0::2]), sr,
                            target_peak=target_peak, fade_ms=25.0)
    right, _stages = _master(array("h", samples[1::2]), sr,
                             target_peak=target_peak, fade_ms=25.0)
    n = max(len(left), len(right))
    out = array("h")
    for i in range(n):
        out.append(left[i] if i < len(left) else 0)
        out.append(right[i] if i < len(right) else 0)
    with wave.open(out_path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(out.tobytes())
    return out_path


# ── fidelity routing: rent-best-model selection per stage ────────────────
#
# The card table is this pipeline's stated policy, aligned to the
# fidelity ladder's own bars: full is the complete DiT model (0.9 clears
# the master bar 0.85); turbo is the distilled fast variant, duration-
# capped by the ACE-Step code itself (0.6 clears high, not master); a
# sung vocal / RVC timbre is "good, not indistinguishable" per this
# chain's own honest_limits (0.7 clears high, not master). The RANKING
# is real (turbo is objectively the degraded variant); the numbers are
# explicit policy, like the ladder's bars — the code says so.
# The DSP beat producer is a real bed candidate too — stdlib-only,
# always present — but it is not a neural model: 0.45 clears the
# standard bar (0.3) and honestly fails high/master, so a master
# request on a model-less box skips the bed with the route reason
# instead of silently shipping DSP as master (wave 23).
_STAGE_QUALITY = {"acestep-full": 0.9, "acestep-turbo": 0.6,
                  "beat-producer": 0.45,
                  "diffsinger": 0.7, "rvc": 0.7}


def _bed_variants() -> list[str]:
    """ACE-Step variants this machine can run: ["full"], ["turbo"], or []."""
    try:
        from .ace_step import probe_acestep
        probe = probe_acestep()
    except Exception:  # noqa: BLE001 — a failed probe means unavailable
        return []
    return [probe.variant] if probe.available and probe.variant else []


def _vocal_available() -> bool:
    """A DiffSinger voicebank + onnxruntime — the backend's two gates."""
    try:
        from ..voice.singing import DiffSingerBackend
        DiffSingerBackend()
    except Exception:  # noqa: BLE001 — no bank / no runtime = unavailable
        return False
    return True


def _rvc_available(name: str) -> bool:
    """The named RVC model is installed."""
    try:
        from ..voice import rvc_bridge
        return any(m.name == name for m in rvc_bridge.list_models())
    except Exception:  # noqa: BLE001 — no models dir = unavailable
        return False


def route_stage_models(req: ChainRequest, *,
                      bed_probe: Callable[[], list[str]] | None = None,
                      vocal_probe: Callable[[], bool] | None = None,
                      rvc_probe: Callable[[str], bool] | None = None,
                      dsp_probe: Callable[[], bool] | None = None,
                      ) -> dict[str, dict[str, Any]]:
    """Route each model stage through :func:`fidelity.route`.

    One decision point per stage, over candidate cards built from
    PROBES — never a hardcoded favourite, never an invented model.
    ``min_quality`` is the requested ladder rung's bar, so asking for
    "master" on a turbo-only box routes the bed to no-candidate instead
    of silently shipping turbo as master. Probes are injectable so tests
    can pin routing without a GPU; production passes nothing.
    Returns {"bed"|"vocal"|"rvc": route() result dict}.
    """
    from .fidelity import QualityLadder, route

    bar = QualityLadder().rung(req.quality_level)["min_quality"]
    bed_cards = [{"id": f"acestep-{v}", "capabilities": ["bed"],
                  "quality": _STAGE_QUALITY[f"acestep-{v}"]}
                 for v in ((bed_probe or _bed_variants)() or [])]
    # The DSP beat producer rides the same routing as every other
    # candidate (default probe: present — it is stdlib). It used to
    # bypass routing entirely in run_chain, which shipped a
    # below-rung bed under a master request with no route reason.
    if (dsp_probe or (lambda: True))():
        bed_cards.append({"id": "beat-producer",
                          "capabilities": ["bed"],
                          "quality": _STAGE_QUALITY["beat-producer"]})
    vocal_cards = ([{"id": "diffsinger", "capabilities": ["vocal"],
                     "quality": _STAGE_QUALITY["diffsinger"]}]
                   if (vocal_probe or _vocal_available)() else [])
    rvc_cards = ([{"id": f"rvc:{req.rvc_model}", "capabilities": ["rvc"],
                   "quality": _STAGE_QUALITY["rvc"]}]
                 if req.rvc_model and (rvc_probe or _rvc_available)(req.rvc_model)
                 else [])
    rvc = (route("rvc", rvc_cards, min_quality=bar) if req.rvc_model
           else {"model_id": None, "quality": None, "source": "request",
                 "reason": "no RVC model requested"})
    return {"bed": route("bed", bed_cards, min_quality=bar),
            "vocal": route("vocal", vocal_cards, min_quality=bar),
            "rvc": rvc}


def _chain_draft_like(req: ChainRequest) -> Any:
    """The chain's lyrics as a tone draft: two sections (verse low,
    chorus high) so the tone department can read the energy arc.
    The chain writes no SongDraft — its lyrics ARE the draft."""
    from types import SimpleNamespace

    lines = [ln.strip() for ln in (req.lyrics or "").splitlines()
             if ln.strip()]
    if not lines:
        lines = [w for w in (req.lyrics or "").split() if w]
    half = max(1, len(lines) // 2)
    return SimpleNamespace(
        title=req.title, style=req.genre, tempo=req.bpm,
        sections=[
            SimpleNamespace(name="verse", energy=0.55,
                            lines=lines[:half]),
            SimpleNamespace(name="chorus", energy=0.8,
                            lines=lines[half:]),
        ])


def run_chain(req: ChainRequest,
              bed_fn: Callable[..., str] | None = None,
              vocal_fn: Callable[..., str] | None = None,
              rvc_fn: Callable[..., str] | None = None,
              master_fn: Callable[..., str] | None = None,
              *, bed_probe: Callable[[], list[str]] | None = None,
              vocal_probe: Callable[[], bool] | None = None,
              rvc_probe: Callable[[str], bool] | None = None,
              dsp_probe: Callable[[], bool] | None = None,
              ) -> ChainResult:
    """Run the full chain. ``*_fn`` inject test doubles; None = real backend.

    Real bed: ACEStepBackend.generate (fails closed when ACE-Step is
    absent — stage marked skipped with the reason). Real vocal:
    DiffSingerBackend.sing (same). Real RVC: rvc_bridge.convert.

    Model selection runs through :func:`route_stage_models` first: each
    stage runs its real backend only when routing picked a model for it.
    A stage routing to no-candidate is skipped with the route reason —
    never a fake model, never a silent downgrade. Injected ``*_fn``
    doubles bypass routing (labelled fake, as before) and their routing
    entry records that.
    """
    outdir = Path(req.workdir)
    outdir.mkdir(parents=True, exist_ok=True)
    stages: list[ChainStage] = []
    used_models: list[str] = []
    # ── 1. DRAFT ──
    notes = draft_melody(req.lyrics, req.language, req.key, req.bpm, req.seed)
    midi_path = write_midi(notes, str(outdir / f"{req.title}-melody.mid"), req.bpm)
    spec = {"title": req.title, "lyrics": req.lyrics,
            "language": req.language, "genre": req.genre, "key": req.key,
            "bpm": req.bpm, "seed": req.seed,
            "notes": [[p, s, d] for p, s, d in notes],
            "lora": req.lora, "voicebank": req.voicebank,
            "rvc_model": req.rvc_model}
    spec_path = str(outdir / f"{req.title}-spec.json")
    with open(spec_path, "w", encoding="utf-8") as fh:
        json.dump(spec, fh, indent=2, ensure_ascii=False)
    stages.append(ChainStage("draft", "real", midi_path,
                             f"{len(notes)} notes, tone-fixed ({req.language})"))
    # ── fidelity routing: one decision per model stage ───────────────
    # Raises ValueError on an unknown quality level — fail fast, before
    # any audio stage runs.
    routing = route_stage_models(req, bed_probe=bed_probe,
                                 vocal_probe=vocal_probe,
                                 rvc_probe=rvc_probe,
                                 dsp_probe=dsp_probe)
    for _task, _fn in (("bed", bed_fn), ("vocal", vocal_fn),
                       ("rvc", rvc_fn)):
        if _fn is not None:
            routing[_task] = {"model_id": None, "quality": None,
                              "source": "test double",
                              "reason": "test double injected",
                              "note": "test double — not routed"}
    # ── 2. BED ──
    bed_path = ""
    beat_stems: dict[str, str] = {}
    beat_engine = ""
    if bed_fn is not None:
        bed_path = bed_fn(notes, req.lyrics, str(outdir), req=req)
        stages.append(ChainStage("bed", "fake", bed_path,
                                 "test double — NOT a real ACE-Step bed"))
        used_models.append("acestep")  # fake stands in for the real model
    elif routing["bed"]["model_id"] is None:
        # No candidate clears the requested rung — not even the DSP
        # producer. Skipped with the route reason, never a silent
        # downgrade below the rung the caller asked for.
        stages.append(ChainStage(
            "bed", "skipped", "",
            str(routing["bed"]["reason"])[:300]))
    else:
        # the join: pipeline B's bed IS the label's beat stage — the
        # same department that beats pipeline A's songs. The engine
        # follows the routing: an acestep model routed -> the neural
        # rung (fed the song's groove spec); the beat-producer
        # routed -> the DSP producer. The routing decision is
        # recorded in the manifest's fidelity_routing, and the stage
        # detail names the routed model + engine rendered. Local
        # import: tools.music imports this module inside its own
        # functions, so a top-level import would be circular.
        try:
            from ..tools.music import _beat_brief_spec, _produce_beat

            beat_spec = _beat_brief_spec(style=req.genre, key=req.key,
                                         tempo=float(req.bpm), groove=None,
                                         seed=req.seed)
            engine = ("ace-step"
                      if str(routing["bed"]["model_id"]).startswith(
                          "acestep") else "auto")
            res = _produce_beat(None, beat_spec, req.seed,
                                workdir=str(outdir), engine=engine,
                                lora=req.lora)
            if not res.get("ok"):
                raise RuntimeError(str(res.get("reason", "beat failed")))
            bed_path = str(res["path"])
            beat_stems = dict(res.get("stems", {}) or {})
            beat_engine = str(res.get("engine", "?"))
            used_models.append("acestep" if beat_engine == "ace-step"
                               else "beat-producer")
            stages.append(ChainStage(
                "bed", "real", bed_path,
                (f"label beat ({beat_engine}, routed "
                 f"{routing['bed']['model_id']}): "
                 f"{res.get('engine_detail', '')}"
                 + (f" + LoRA {req.lora}" if req.lora else ""))[:300]))
        except Exception as exc:  # noqa: BLE001 — backend absence is data
            stages.append(ChainStage("bed", "skipped", "", str(exc)[:300]))
    # ── 3. VOCAL ──
    # the tone for this song, decided once from the lyrics' own
    # energy arc — the vocal stage sings it and A&R judges by it.
    # RVC stays the chain's own stage 4, so the vocal stage's tone
    # carries no RVC model.
    tone = None
    try:
        from .tone import decide_tone

        tone = decide_tone(_chain_draft_like(req), context=None)
        tone.voice = req.voicebank or tone.voice
        tone.rvc_model = ""
    except Exception:  # noqa: BLE001 — no tone is a flat vocal, not a crash
        tone = None
    vocal_path = ""
    if vocal_fn is not None:
        vocal_path = vocal_fn(notes, req.lyrics, str(outdir), req=req)
        stages.append(ChainStage("vocal", "fake", vocal_path,
                                 "test double — NOT a real DiffSinger vocal"))
        used_models.append("diffsinger")
    elif routing["vocal"]["model_id"] is None:
        stages.append(ChainStage("vocal", "skipped", "",
                                 str(routing["vocal"]["reason"])[:300]))
    else:
        # the join: pipeline B's vocal IS the label's vocal stage —
        # the same department that sings pipeline A's songs, toned
        # the same way. Local import: tools.music imports this
        # module inside its own functions, so a top-level import
        # would be circular.
        try:
            from ..tools.music import _sing_label_vocal
            from ..voice.singing import Note
            from .tone import apply_tone

            sung_notes = [Note(midi=int(p), duration_s=float(d),
                               lyric=req.lyrics.split()[0] if req.lyrics else "")
                          for p, _s, d in notes]
            # per-note lyric: one syllable per note
            syls: list[str] = []
            for word in (req.lyrics or "").split():
                syls.extend(syllabify(word, req.language))
            for i, nt in enumerate(sung_notes):
                nt.lyric = syls[i] if i < len(syls) else "-"
            toned = apply_tone(sung_notes, tone) if tone is not None \
                else sung_notes
            if tone is not None:
                res = _sing_label_vocal(toned, tone)
            else:
                # no tone decided — sing the plain notes rather than
                # refusing a vocal the bank could have sung.
                from ..voice.singing import DiffSingerBackend

                res = DiffSingerBackend(
                    voicebank=req.voicebank).sing(toned)
            vocal_path = res["path"]
            used_models.append("diffsinger")
            stages.append(ChainStage(
                "vocal", "real", vocal_path,
                f"DiffSinger vocal ({res.get('notes')} notes"
                + (f", tone {tone.tone})" if tone is not None else ")")))
        except Exception as exc:  # noqa: BLE001
            stages.append(ChainStage("vocal", "skipped", "", str(exc)[:300]))
    # ── 4. RVC ──
    rvc_path = ""
    if req.rvc_model and vocal_path:
        if rvc_fn is not None:
            rvc_path = rvc_fn(vocal_path, req.rvc_model, str(outdir))
            stages.append(ChainStage("rvc", "fake", rvc_path,
                                     "test double — NOT a real RVC conversion"))
            used_models.append("rvc")
            vocal_path = rvc_path
        elif routing["rvc"]["model_id"] is None:
            stages.append(ChainStage("rvc", "skipped", "",
                                     str(routing["rvc"]["reason"])[:300]))
        else:
            try:
                from ..voice import rvc_bridge
                models = rvc_bridge.list_models()
                model = next((m for m in models if m.name == req.rvc_model), None)
                if model is None:
                    raise RuntimeError(f"no RVC model named {req.rvc_model!r}")
                conv = rvc_bridge.convert(vocal_path, model)
                vocal_path = conv["path"]
                used_models.append("rvc")
                stages.append(ChainStage("rvc", "real", vocal_path,
                                         f"RVC timbre → {req.rvc_model}"))
            except Exception as exc:  # noqa: BLE001
                stages.append(ChainStage("rvc", "skipped", "", str(exc)[:300]))
    elif req.rvc_model and not vocal_path:
        stages.append(ChainStage("rvc", "skipped", "",
                                 "no vocal to convert — vocal stage skipped"))
    # ── 5. MASTER ──
    master_path = ""
    audio_sources = [p for p in (bed_path, vocal_path) if p]
    if master_fn is not None and audio_sources:
        master_path = master_fn(audio_sources, str(outdir), req=req)
        stages.append(ChainStage("master", "fake", master_path,
                                 "test double master"))
    elif bed_path and vocal_path:
        try:
            stems = dict(beat_stems)
            if stems.get("drums"):
                # the join: the chain's master is a STEMS mix when
                # the beat stage returned stems — the same mixer
                # pipeline A uses, chorus lift + sidechain included.
                from .stem_mix import mix_stems

                stems["vocals"] = vocal_path
                rec = mix_stems(
                    stems, str(outdir / f"{req.title}-mix.wav"),
                    sections=[],
                    beat_path=str(outdir / f"{req.title}-beat-mix.wav"))
                if not rec.get("ok"):
                    raise RuntimeError(str(rec.get("reason",
                                                   "stem mix failed")))
                mixed = str(outdir / f"{req.title}-mix.wav")
                master_path = _master_stereo_wav(
                    mixed, str(outdir / f"{req.title}-master.wav"))
                stages.append(ChainStage(
                    "master", "real", master_path,
                    "stems mixed (chorus lift + sidechain) + mastered"))
            else:
                mixed = _mix_wavs(bed_path, vocal_path,
                                  str(outdir / f"{req.title}-mix.wav"))
                master_path = _master_wav(mixed, str(outdir / f"{req.title}-master.wav"))
                stages.append(ChainStage("master", "real", master_path,
                                         "bed+vocal mixed + mastered"))
        except Exception as exc:  # noqa: BLE001
            stages.append(ChainStage("master", "skipped", "", str(exc)[:300]))
    elif vocal_path:
        try:
            master_path = _master_wav(vocal_path,
                                      str(outdir / f"{req.title}-master.wav"))
            stages.append(ChainStage("master", "real", master_path,
                                     "vocal-only master (no bed)"))
        except Exception as exc:  # noqa: BLE001
            stages.append(ChainStage("master", "skipped", "", str(exc)[:300]))
    elif bed_path:
        try:
            master_path = _master_wav(bed_path,
                                      str(outdir / f"{req.title}-master.wav"))
            stages.append(ChainStage("master", "real", master_path,
                                     "bed-only master (no vocal)"))
        except Exception as exc:  # noqa: BLE001
            stages.append(ChainStage("master", "skipped", "", str(exc)[:300]))
    else:
        stages.append(ChainStage("master", "skipped", "",
                                 "no audio to master — bed and vocal both skipped"))
    # ── licence label + provenance ──
    audit = licence_audit(used_models)
    # ── A&R + catalogue: the chain is a label run ──
    # The ears judge the finished master (the chain has no draft
    # critique — A&R scores what exists: ears + tone + taste) and
    # the record lands on the label's shelf, finished or shelved
    # as A&R says. A listen-back that cannot run is missing input,
    # never a faked pass: A&R judges without it and says so.
    anr: dict[str, Any] | None = None
    catalogue_id = ""
    if master_path:
        try:
            from .anr import judge_release
            from .listen_back import listen_back

            lb = None
            try:
                starts = [(float(s), float(s) + float(d))
                          for _p, s, d in notes]
                lb = listen_back(master_path, vocal_path or master_path,
                                 bed_path or master_path, float(req.bpm),
                                 [], starts)
            except Exception:  # noqa: BLE001 — ears missing is data
                lb = None
            anr = judge_release(
                listen_back=lb,
                tone=tone.tone if tone is not None else "",
                tone_source=tone.source if tone is not None else "",
                style=req.genre)
            slug = re.sub(r"[^a-z0-9]+", "-", req.title.lower()
                          ).strip("-") or "chain"
            catalogue_id = f"chain-{slug}-{req.seed}"
        except Exception:  # noqa: BLE001 — the song still ships
            anr = None
            catalogue_id = ""
    # stem manifest: the beat stage's real stems + the vocal are the
    # stems we actually have (a neural bed has none — its stems are
    # empty and stems_missing says so).
    stems = {"vocals": vocal_path,
             "drums": beat_stems.get("drums", ""),
             "bass": beat_stems.get("bass", ""),
             "chords": beat_stems.get("chords", ""),
             "other": bed_path}
    spec_hash = hashlib.sha256(
        json.dumps(spec, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]
    manifest = {
        "title": req.title, "spec_sha256_16": spec_hash,
        "spec_path": spec_path, "midi_path": midi_path,
        "stages": [{"name": s.name, "status": s.status, "path": s.path,
                    "detail": s.detail} for s in stages],
        "stems": stems,
        "stems_missing": [k for k, v in stems.items() if not v],
        "anr": anr,
        "catalogue_id": catalogue_id,
        "models_used": used_models,
        "fidelity_routing": routing,
        "audience": req.audience, "licence_audit": audit,
        "licenses": {m: can_ship(m, req.audience) for m in used_models},
        "provenance": ("FAKE stages are test doubles, not real models. "
                       "Do not present a fake-stage run as a real generation."),
        "honest_limits": ("Raw fidelity one-shot pop: Suno wins, don't fight "
                          "there. Singing realism: good, not indistinguishable. "
                          "Clone own voice safe; clone real artist = legal risk."),
    }
    manifest_path = str(outdir / f"{req.title}-manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2, ensure_ascii=False)
    if catalogue_id and anr is not None:
        try:
            from .label_catalogue import LabelCatalogue

            cat = (LabelCatalogue(req.catalogue_path)
                   if req.catalogue_path else LabelCatalogue())
            cat.record({
                "id": catalogue_id, "title": req.title,
                "topic": (req.lyrics or "")[:80], "style": req.genre,
                "key": req.key, "tempo": req.bpm,
                "tone": tone.tone if tone is not None else "",
                "direction": "beat-first",
                "state": ("shelved" if anr["decision"] == "shelve"
                          else "finished"),
                "critique_score": 0,
                "anr_score": anr["score"],
                "single": bool(anr["single"]),
                "wav_path": master_path, "manifest_path": manifest_path,
                "seed": req.seed})
        except Exception:  # noqa: BLE001 — the song still ships
            pass
    has_audio = bool(master_path)
    if not has_audio:
        skipped = [f"{s.name}: {s.detail}" for s in stages if s.status == "skipped"]
        return ChainResult(False, req.title, stages, "", midi_path,
                           spec_path, manifest_path,
                           error="no audio produced — " + "; ".join(skipped))
    return ChainResult(True, req.title, stages, master_path, midi_path,
                       spec_path, manifest_path,
                       note="chain complete: " + ", ".join(
                           f"{s.name}={s.status}" for s in stages)
                       + (f" · A&R {anr['decision']} ({anr['score']:.2f})"
                          if anr is not None else ""))


def register(registry: Any) -> None:
    """Tool registration: ``musicgen_chain`` — the full pipeline."""
    from ..core.policy import Capability

    @registry.register(
        "musicgen_chain",
        description=(
            "Full music generation chain: lyrics+tones → draft score → "
            "ACE-Step bed → DiffSinger vocal → RVC timbre → master. "
            "action=run (title, lyrics, language, genre, key, bpm, seed, "
            "lora, voicebank, rvc_model, audience, workdir, quality). "
            "quality is the fidelity ladder rung (draft|standard|high|"
            "master, default standard) — a stage whose best available "
            "model sits below the rung is skipped with the route reason, "
            "never silently downgraded. Stages report "
            "real/skipped honestly; ok=False when no audio was produced. "
            "Licence is a label in the manifest (commercial_use flag per "
            "model), never a gate — audience just records intent."
        ),
        capability=Capability.FS_WRITE,
    )
    def musicgen_chain(action: str = "run", title: str = "hello-world",
                       lyrics: str = "Mo dé, ayọ dé", language: str = "yo",
                       genre: str = "afrobeats", key: str = "C",
                       bpm: float = 100.0, seed: int = 0,
                       lora: str = "",
                       voicebank: str = "", rvc_model: str = "",
                       audience: str = "private",
                       workdir: str = "musicgen_out",
                       quality: str = "standard") -> dict:
        req = ChainRequest(title=title, lyrics=lyrics, language=language,
                           genre=genre, key=key, bpm=bpm, seed=seed,
                           lora=lora,
                           voicebank=voicebank, rvc_model=rvc_model,
                           audience=audience, workdir=workdir,
                           quality_level=quality or "standard")
        r = run_chain(req)
        return {"ok": r.ok, "title": r.title,
                "stages": [{"name": s.name, "status": s.status,
                            "path": s.path, "detail": s.detail}
                           for s in r.stages],
                "master_path": r.master_path, "midi_path": r.midi_path,
                "spec_path": r.spec_path, "manifest_path": r.manifest_path,
                "note": r.note, "error": r.error}
