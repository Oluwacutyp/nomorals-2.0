"""Stems mixing — the label's mix department.

Slice 1 mixed bed + vocal at fixed 0.7/0.7; slice 2's beat producer
renders REAL stems (drums / bass / chords) and the manifest records
them — but the mix still summed the pre-mixed bed with the vocal.
This module mixes the stems themselves, the way a mix engineer does:

- per-stem levels (drums / bass / chords / vocals) with a chorus
  lift on the vocal (and a smaller one on the chords),
- a one-pole high-pass on the vocal (rumble out, voice stays),
- sidechain ducking: the kick envelope from the drums stem ducks the
  bass and chords under each kick, so the low end breathes with the
  drums instead of fighting them,
- peak normalize + tanh soft clip, stereo 44.1 kHz out.

Also writes the beat-only mix (drums + bass + chords, same gains and
ducking, no vocal) — that is the bed the listen-back ears judge, so
the mix and the ears never drift apart.

All-crafts lane 2: the summing is the SoundCraft session's job now
(``media/sound`` — one DAW session for the whole system), and this
module is the label's mixer on top of it: it still owns every mix
decision above, but it expresses them as session data — per-stem
levels as track gains, the chorus lift + fader ride + sidechain
duck as one gain automation lane per track, the vocal high-pass as
an insert — and ``MixEngine`` renders the mix and the beat from the
same session. The record ``mix_stems`` returns still names the mix
it made, with "engine" now "soundcraft-session".

numpy + scipy (``lfilter``) do the DSP; the beat producer already
requires both, so this module fails honestly with the reason when
they are absent instead of pretending a stdlib mix is the same job.
"""

from __future__ import annotations

import math
import os
import wave
from array import array
from typing import Any

__all__ = ["mix_stems", "save_session", "load_session",
           "mix_stems_from_session", "blend_plan", "render_clip",
           "CLIP_KINDS"]

#: per-stem mix levels — the label's house balance. Drums lead, bass
#: sits under them, chords fill, the vocal rides on top.
_DEFAULT_GAINS = {"drums": 1.0, "bass": 0.85, "chords": 0.65, "vocals": 1.0}
#: chorus lift: the vocal steps forward where the song belts.
_CHORUS_VOCAL_GAIN = 1.25
_CHORUS_CHORD_GAIN = 1.10
#: sidechain: how far the bass/chords duck under each kick (0.30 = -3.1 dB).
_DUCK_DEPTH = 0.30
_TARGET_PEAK = 0.89


def _read_wav_stereo(path: str) -> tuple[int, Any]:
    """WAV → (sample_rate, float64 stereo array, shape (n, 2))."""
    import numpy as np
    with wave.open(path, "rb") as w:
        nch = w.getnchannels()
        sw = w.getsampwidth()
        sr = w.getframerate()
        frames = w.readframes(w.getnframes())
    if sw == 2:
        raw = array("h")
        raw.frombytes(frames)
        data = np.array(raw, dtype=np.float64) / 32768.0
    elif sw == 4:
        tmp = array("i")
        tmp.frombytes(frames)
        data = np.array(tmp, dtype=np.float64) / 2147483648.0
    else:
        raise ValueError(f"unsupported sample width {sw} in {path}")
    if nch == 2:
        stereo = np.empty((len(data) // 2, 2), dtype=np.float64)
        stereo[:, 0] = data[0::2]
        stereo[:, 1] = data[1::2]
        return sr, stereo
    if nch == 1:
        stereo = np.empty((len(data), 2), dtype=np.float64)
        stereo[:, 0] = data
        stereo[:, 1] = data
        return sr, stereo
    raise ValueError(f"unsupported channel count {nch} in {path}")


def _resample(stereo: Any, src_sr: int, dst_sr: int) -> Any:
    """Linear resample to the target rate (same shape as the chain's
    own ``_resample`` — honest linear interpolation, no claim of
    studio quality)."""
    import numpy as np
    if src_sr == dst_sr:
        return stereo
    n = len(stereo)
    new_n = max(1, int(round(n * dst_sr / src_sr)))
    idx = np.linspace(0, n - 1, new_n)
    out = np.empty((new_n, 2), dtype=np.float64)
    for c in range(2):
        out[:, c] = np.interp(idx, np.arange(n), stereo[:, c])
    return out


def _one_pole(data: Any, alpha: float, *, highpass: bool = False) -> Any:
    """One-pole filter via scipy lfilter (vectorized)."""
    from scipy.signal import lfilter
    if highpass:
        # y[n] = a * (y[n-1] + x[n] - x[n-1])
        b = [alpha, -alpha]
        a = [1.0, -alpha]
    else:
        # y[n] = (1-a) * x[n] + a * y[n-1]
        b = [1.0 - alpha]
        a = [1.0, -alpha]
    return lfilter(b, a, data, axis=0)


def _kick_envelope(drums: Any, sr: int) -> Any:
    """Kick hits as a 0..1 envelope: low-pass the drums stem (the kick
    lives under ~150 Hz), 20 ms RMS windows, normalized to the 95th
    percentile, smoothed with a ~120 ms release."""
    import numpy as np
    # one-pole low-pass at ~150 Hz
    dt = 1.0 / sr
    rc = 1.0 / (2 * math.pi * 150.0)
    alpha = dt / (rc + dt)
    lp = _one_pole(drums, 1.0 - alpha)
    mono = (lp[:, 0] + lp[:, 1]) / 2
    win = max(1, int(sr * 0.02))
    n_win = max(1, len(mono) // win)
    trimmed = mono[:n_win * win].reshape(n_win, win)
    rms = np.sqrt(np.mean(trimmed ** 2, axis=1))
    # release smoothing: one-pole, ~120 ms
    rel = math.exp(-0.02 / 0.12)
    env = np.empty_like(rms)
    acc = 0.0
    for i, v in enumerate(rms):
        acc = v if v > acc else acc * rel + v * (1.0 - rel)
        env[i] = acc
    p95 = float(np.percentile(env, 95)) if len(env) else 0.0
    if p95 <= 0:
        return np.zeros(len(drums))
    norm = np.clip(env / p95, 0.0, 1.0)
    # back to sample rate
    idx = np.arange(len(drums))
    win_idx = np.clip((idx // win), 0, len(norm) - 1)
    return norm[win_idx]


def _section_gain(n: int, sr: int, sections: list[dict[str, Any]],
                  gain: float) -> Any:
    """Per-sample gain array: ``gain`` inside chorus spans, 1.0 elsewhere."""
    import numpy as np
    g = np.ones(n)
    for s in sections or []:
        if "chorus" not in (s.get("name", "") or "").lower():
            continue
        a = max(0, int(float(s.get("start_s", 0)) * sr))
        b = min(n, int(float(s.get("end_s", 0)) * sr))
        if b > a:
            g[a:b] = gain
    return g


def _stem_gain(n: int, sr: int, sections: list[dict[str, Any]],
               stem: str, crossfade_s: float) -> Any:
    """Per-sample gain array for one stem: the chorus lift (vocals
    ×1.25, chords ×1.10 in chorus spans), overridden in any span
    where the section carries its own ``gains`` for that stem — the
    DAW session's fader ride — with linear crossfades at the
    section boundaries so the ride never clicks. With no section
    gains and no crossfade, this is byte-identical to the old
    chorus-lift array."""
    import numpy as np
    lift = 1.0
    if stem == "vocals":
        lift = _CHORUS_VOCAL_GAIN
    elif stem == "chords":
        lift = _CHORUS_CHORD_GAIN
    g = _section_gain(n, sr, sections, lift)
    # the session's fader ride: a section's gains override the lift
    # for the stems they name, over that span
    bounds: list[int] = []
    for s in sections or []:
        gains = s.get("gains") or {}
        if stem not in gains:
            continue
        a = max(0, int(float(s.get("start_s", 0)) * sr))
        b = min(n, int(float(s.get("end_s", 0)) * sr))
        if b > a:
            g[a:b] = float(gains[stem])
            bounds.extend([a, b])
    if crossfade_s > 0 and bounds:
        cf = max(1, int(float(crossfade_s) * sr))
        for bnd in sorted(set(bounds)):
            lo = max(0, bnd - cf // 2)
            hi = min(n, bnd + cf // 2)
            if hi <= lo + 1:
                continue
            before = float(g[max(0, lo - 1)]) if lo > 0 else float(g[lo])
            after = float(g[min(n - 1, hi)]) if hi < n else float(g[hi - 1])
            if before == after:
                continue
            g[lo:hi] = np.linspace(before, after, hi - lo)
    return g


def _write_wav_stereo(path: str, stereo: Any, sr: int) -> str:
    import numpy as np
    clipped = np.clip(stereo, -1.0, 1.0)
    ints = (clipped * 32767).astype(np.int16)
    interleaved = np.empty(ints.size, dtype=np.int16)
    interleaved[0::2] = ints[:, 0]
    interleaved[1::2] = ints[:, 1]
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(interleaved.tobytes())
    return path


def mix_stems(stems: dict[str, str], out_path: str, *,
              gains: dict[str, float] | None = None,
              sections: list[dict[str, Any]] | None = None,
              beat_gain: float = 1.0,
              beat_path: str = "",
              crossfade_s: float = 0.0,
              clips: list[dict[str, Any]] | None = None,
              clip_workdir: str = "",
              seed: int = 7) -> dict[str, Any]:
    """Mix real stems to one stereo WAV + the beat-only mix.

    ``stems`` maps drums / bass / chords / vocals to stereo WAV paths.
    Drums and vocals are required; bass and chords are optional (a
    sparse beat has no chords). ``sections`` are {name, start_s,
    end_s} spans; a span may carry ``gains`` {stem: multiplier} — the
    DAW session's fader ride over that span (overriding the chorus
    lift for the stems it names). ``crossfade_s`` ramps the gain at
    section boundaries so the ride never clicks (0 = hard switch,
    the old behaviour). ``clips`` are clip specs (see
    :func:`blend_plan`): risers, fills, loops and one-shots rendered
    deterministically from ``seed`` and mixed in on their own buses
    ("beat" clips land in the beat mix too, "mix" clips only in the
    full mix), each under its own gain_curve. Returns {"ok", "path",
    "beat_path", "gains", "duck_db", "chorus_vocal_gain", "peak",
    "stems_used", "crossfade_s", "clips"} — or {"ok": False,
    "reason"} naming the missing stem or the failed read. Never
    raises for a bad stem: a bad stem is a refused mix, not a crash.
    A bad clip refuses the whole mix with the clip named — a clip
    the mixer cannot render is a broken blend, not a silent gap.
    """
    import numpy as np
    try:
        import scipy  # noqa: F401 — lfilter does the DSP
    except Exception as exc:  # noqa: BLE001 — same bar as the beat producer
        return {"ok": False,
                "reason": f"stems mixing needs numpy+scipy: {exc}"}
    for req in ("drums", "vocals"):
        if not stems.get(req):
            return {"ok": False,
                    "reason": f"stems mix needs a {req} stem — got "
                    f"{sorted(k for k, v in stems.items() if v)}"}
    sr = 44100
    loaded: dict[str, Any] = {}
    try:
        for name, path in stems.items():
            if not path:
                continue
            file_sr, data = _read_wav_stereo(path)
            loaded[name] = _resample(data, file_sr, sr)
    except Exception as exc:  # noqa: BLE001 — unreadable stem refuses
        return {"ok": False, "reason": f"stems mix: unreadable stem: {exc}"}
    n = max(len(v) for v in loaded.values())
    g = dict(_DEFAULT_GAINS)
    if gains:
        for k, v in gains.items():
            if k in g:
                g[k] = float(v)
    # sidechain: the kick envelope ducks bass + chords
    duck = np.ones(n)
    duck_db = 0.0
    if "drums" in loaded and ("bass" in loaded or "chords" in loaded):
        env = _kick_envelope(loaded["drums"], sr)
        env = env[:n] if len(env) >= n else np.pad(
            env, (0, n - len(env)))
        duck = 1.0 - _DUCK_DEPTH * env
        engaged = duck < 0.98
        if bool(np.any(engaged)):
            duck_db = float(np.mean(-20 * np.log10(duck[engaged])))
    # the mix is a SoundCraft session now (all-crafts lane 2): the
    # summing loop that used to live here is MixEngine's job. The
    # label still owns the mix decisions — per-stem levels, the
    # chorus lift + fader ride, the sidechain duck, the vocal
    # high-pass — but they arrive as session data (track gains,
    # automation lanes, inserts), not as a second summing path.
    gain_arrs = {name: _stem_gain(n, sr, sections, name, crossfade_s)
                 for name in loaded}
    combined = {}
    for name in loaded:
        arr = gain_arrs[name]
        if name in ("bass", "chords"):
            arr = arr * duck
        combined[name] = arr
    # clip-level blending: risers, fills, loops, one-shots — each
    # rendered deterministically from (seed, id); the render is
    # session data (its own track pair, its gain curve a lane). A
    # clip that cannot render refuses the mix with the clip named.
    clip_recs: list[dict[str, Any]] = []
    clip_specs: list[dict[str, Any]] = []
    for clip in clips or []:
        rec = render_clip(clip, loaded, sr, seed=seed,
                          workdir=clip_workdir)
        if not rec.get("ok"):
            return {"ok": False,
                    "reason": "stems mix: " + str(rec.get("reason"))}
        clip_recs.append(rec)
        file_sr, data = _read_wav_stereo(str(rec["path"]))
        data = _resample(data, file_sr, sr)
        clip_specs.append({
            "id": str(clip.get("id") or rec.get("id") or rec.get("kind")),
            "stereo": data,
            "start_s": float(clip.get("start_s", 0) or 0),
            "bus": str(rec.get("bus") or "beat"),
            "gain_curve": clip.get("gain_curve") or [],
        })
    from .sound.label import build_label_session
    from .sound.mix import MixEngine
    doc, plan = build_label_session(
        loaded, sr=sr, gains=g, sections=sections,
        gain_arrays=combined, beat_gain=beat_gain, clips=clip_specs)
    engine = MixEngine(doc)
    left, right, _rep = engine.render(0, n)
    mix = np.empty((n, 2), dtype=np.float64)
    mix[:, 0] = left
    mix[:, 1] = right
    # the beat-only mix: the same session with the vocal and the
    # mix-bus clips muted — the beat the ears judge, from the same
    # session, never a second mix.
    from .sound.edit import SessionEditor
    ed = SessionEditor(doc)
    for tid in plan["vocal_track_ids"] + plan["mix_bus_track_ids"]:
        ed.mute_track(tid)
    bleft, bright, _rep2 = MixEngine(doc).render(0, n)
    beat = np.empty((n, 2), dtype=np.float64)
    beat[:, 0] = bleft
    beat[:, 1] = bright
    # peak normalize + tanh soft clip (headroom for the master)
    peak = float(np.max(np.abs(mix))) if n else 0.0
    if peak > 0:
        mix = mix * (_TARGET_PEAK / peak)
        beat = beat * (_TARGET_PEAK / peak)
    mix = np.tanh(mix * 1.0)
    beat = np.tanh(beat * 1.0)
    if not beat_path:
        base, ext = os.path.splitext(out_path)
        beat_path = f"{base}-beat{ext or '.wav'}"
    try:
        _write_wav_stereo(out_path, mix, sr)
        _write_wav_stereo(beat_path, beat, sr)
    except Exception as exc:  # noqa: BLE001 — unwritable out refuses
        return {"ok": False, "reason": f"stems mix: cannot write: {exc}"}
    return {"ok": True, "engine": "soundcraft-session",
            "path": out_path, "beat_path": beat_path,
            "gains": {k: g[k] for k in sorted(g)},
            "duck_db": round(duck_db, 2),
            "chorus_vocal_gain": _CHORUS_VOCAL_GAIN,
            "peak": round(float(np.max(np.abs(mix))), 3) if n else 0.0,
            "stems_used": sorted(loaded),
            "crossfade_s": float(crossfade_s),
            "clips": clip_recs}


# ── clip-level DAW blending ──────────────────────────────────────────
# Slice 4: the mix is a timeline of CLIPS, not just stems at levels.
# A clip is one blendable event on the timeline — a riser sweeping
# into a chorus, a drum fill landing on the downbeat, a looped motif
# crossfaded across a bridge/outro, a one-shot placed at a time —
# each with its own per-clip gain curve (the fader for that clip
# alone). Clips are session data: the session stores the clip SPECS
# (kind, span, curve, seed), and the mixer re-renders them
# deterministically — a changed number re-renders the mix, the way
# the section fader ride already does. That is the CapCut-style
# blending surface the owner asked for: stems stacked, clips
# blended, transitions you can hear.
#
# Clip dict:
#   id: str — stable id (the render seed derives from it)
#   kind: "riser" | "fill" | "loop" | "oneshot"
#   bus: "beat" (into the beat mix AND the full mix) | "mix" (full
#        mix only). Default "beat" for riser/fill/loop, "mix" for
#        oneshot.
#   start_s, end_s: float — where the clip sits on the timeline.
#   gain_curve: [[offset_s, gain], ...] — the clip's own fader,
#        linear between points, clamped at the ends. Default flat.
#   level: float — the clip's render level (default 1.0). Transition
#        clips (riser, fill) sit at 0.15 (-16 dB): clearly audible
#        by their shape (the sweep, the kick-to-crash), never louder
#        than the section they leave — a riser rendered at full mix
#        level doubles the verse RMS and breaks the ears'
#        section-lift gate (measured on the ears' whole-section
#        measure, one beat, three mixes: bare 0.84, levelled 0.81,
#        full-level 0.57 — the bare beat itself fails the 1.15 bar,
#        so the level keeps the blend neutral on the gate instead of
#        making it worse). At 0.25 the pair was still louder than
#        the verse bed itself and broke section_lift on a 2-bar
#        verse (verse RMS 402 -> 658, ratio 0.97); 0.15 keeps it
#        audible (riser peak 0.075, fill peak 0.09) with the verse
#        rising only ~1.2x on the short draft. The level is session
#        data, like the curve.
#   riser: sweep_hz [lo, hi] (default [400, 4000]).
#   fill: tempo (BPM, needed for the 16th grid).
#   loop: stem (which stem to loop), source_start_s, source_end_s
#        (the motif bar inside that stem), crossfade_s (default 0.25).
#   oneshot: source (wav path to place at start_s).
#
# Riser/fill/loop clips are SYNTHESIZED from the session's own
# material (the beat's own drum kit, the stem's own motif) — never
# pulled audio, never a copy of a reference. A oneshot is the only
# clip that carries a file, and the file is the label's own render.

#: the clip kinds the mixer knows how to render.
CLIP_KINDS = ("riser", "fill", "loop", "oneshot")


def _clip_gain_array(n: int, sr: int, clip: dict[str, Any]) -> Any:
    """Per-sample gain for one clip: its gain_curve interpolated
    over clip-relative time, clamped at the ends. Flat (1.0) with
    no curve. The layer is silent outside the clip span, so the
    gain there is irrelevant. This is the reference for the curve
    semantics: the session builder dense-samples the same linear
    curve into a dB lane, and the slice-4 fade test checks the
    rendered fade against this array."""
    import numpy as np
    g = np.ones(n)
    curve = clip.get("gain_curve") or []
    if not curve:
        return g
    try:
        pts = sorted((float(t), float(v)) for t, v in curve)
    except Exception:  # noqa: BLE001 — a bad curve is flat, not fatal
        return g
    if len(pts) < 2:
        return g
    start = int(float(clip.get("start_s", 0)) * sr)
    times = np.array([p[0] for p in pts])
    vals = np.array([p[1] for p in pts])
    rel = (np.arange(n) - start) / sr
    return np.interp(rel, times, vals)


def _clip_rng(seed: int, clip_id: str) -> Any:
    """Deterministic RNG for one clip: the same (seed, id) renders
    the same clip on every machine, so session re-renders match."""
    import zlib

    import numpy as np
    return np.random.default_rng(
        [int(seed) & 0xFFFFFFFF,
         zlib.crc32((clip_id or "").encode()) & 0xFFFFFFFF])


def _synth_riser(sr: int, dur_s: float, rng: Any,
                 sweep: tuple[float, float] = (400.0, 4000.0)) -> Any:
    """White noise swept up: windowed FFT, a gaussian bandpass whose
    centre rises log-wise from sweep[0] to sweep[1] across the clip,
    overlap-added, with a swell from 0.15 to full. The spectral
    centroid rises across the clip — that IS the riser."""
    import numpy as np
    n = max(1, int(dur_s * sr))
    noise = rng.standard_normal(n)
    win = 2048
    hop = 1024
    out = np.zeros(n)
    wsum = np.zeros(n)
    window = np.hanning(win)
    freqs = np.fft.rfftfreq(win, 1.0 / sr)
    lo, hi = float(sweep[0]), float(sweep[1])
    if hi <= lo:
        hi = lo * 10.0
    for start in range(0, max(1, n - win + 1), hop):
        frac = start / max(1, n - win)
        center = lo * (hi / lo) ** frac
        seg = noise[start:start + win] * window
        spec = np.fft.rfft(seg)
        with np.errstate(divide="ignore"):
            octaves = np.log2(np.maximum(freqs, 1.0) / center)
        mask = np.exp(-0.5 * (octaves / 0.5) ** 2)
        mask[0] = 0.0
        seg2 = np.fft.irfft(spec * mask, win)
        out[start:start + win] += seg2 * window
        wsum[start:start + win] += window ** 2
    out = out / np.maximum(wsum, 1e-6)
    out = out * np.linspace(0.15, 1.0, n)
    peak = float(np.max(np.abs(out))) if n else 0.0
    if peak > 0:
        out = out * (0.5 / peak)
    stereo = np.empty((n, 2), dtype=np.float64)
    stereo[:, 0] = out
    stereo[:, 1] = out
    return stereo


def _synth_fill(sr: int, dur_s: float, tempo: float, rng: Any) -> Any:
    """A drum fill over one bar: kick on beat 1, snare 16ths with
    rising velocity, crash ON the downbeat the fill lands on (the
    clip's end). The hits are the beat's own kit — the producer's
    drum synths, not a sample."""
    import numpy as np

    from .beat_producer import _crash, _kick, _snare
    n = max(1, int(dur_s * sr))
    out = np.zeros(n)
    beat_s = 60.0 / float(tempo) if tempo and tempo > 0 else 0.5
    # kick on beat 1
    k = _kick(sr, 110, rng)
    m = min(len(k), n)
    out[:m] += k[:m]
    # snare 16ths across the bar, velocity rising into the downbeat
    step_s = beat_s / 4.0
    i = 0
    while True:
        t = i * step_s
        if t >= dur_s:
            break
        vel = int(50 + 60 * (t / max(dur_s, 1e-6)))
        s = _snare(sr, vel, rng)
        a = int(t * sr)
        m = min(len(s), n - a)
        if m > 0:
            out[a:a + m] += s[:m]
        i += 1
    # crash on the downbeat (the clip's end): the tail rings past it
    c = _crash(sr, 110, rng)
    a = max(0, n - int(0.05 * sr))
    m = min(len(c), n - a)
    if m > 0:
        out[a:a + m] += c[:m]
    peak = float(np.max(np.abs(out))) if n else 0.0
    if peak > 0:
        out = out * (0.6 / peak)
    stereo = np.empty((n, 2), dtype=np.float64)
    stereo[:, 0] = out
    stereo[:, 1] = out
    return stereo


def _render_loop(clip: dict[str, Any], loaded: dict[str, Any],
                 sr: int) -> Any:
    """Tile a motif bar from one stem across the clip span, with
    equal-power (sin/cos) crossfades at every seam so the loop never
    clicks. Returns the tiled stereo array."""
    import numpy as np
    stem = str(clip.get("stem") or "")
    if stem not in loaded:
        raise ValueError(
            f"loop clip {clip.get('id', '?')!r} names stem {stem!r} — "
            f"the mix has {sorted(loaded)}")
    data = loaded[stem]
    a = int(float(clip.get("source_start_s", 0)) * sr)
    b = int(float(clip.get("source_end_s", 0)) * sr)
    if b <= a or a < 0 or b > len(data):
        raise ValueError(
            f"loop clip {clip.get('id', '?')!r} source "
            f"[{clip.get('source_start_s')}, {clip.get('source_end_s')}] "
            f"outside the {stem} stem ({len(data) / sr:.2f}s)")
    region = np.array(data[a:b], dtype=np.float64)
    span_n = max(1, int((float(clip.get("end_s", 0))
                         - float(clip.get("start_s", 0))) * sr))
    cf = int(float(clip.get("crossfade_s", 0.25) or 0.25) * sr)
    cf = max(0, min(cf, len(region) // 2))
    out = np.zeros((span_n, 2), dtype=np.float64)
    step = max(1, len(region) - cf)
    pos = 0
    first = True
    while pos < span_n:
        chunk = region[:max(1, min(len(region), span_n - pos))]
        if not first and cf > 0 and len(chunk) > cf:
            ov = min(cf, len(chunk))
            t = np.linspace(0, np.pi / 2, ov)
            out[pos:pos + ov] *= np.cos(t)[:, None]
            out[pos:pos + ov] += chunk[:ov] * np.sin(t)[:, None]
            if len(chunk) > ov:
                out[pos + ov:pos + len(chunk)] += chunk[ov:]
        else:
            out[pos:pos + len(chunk)] += chunk
        pos += step
        first = False
    return out


def render_clip(clip: dict[str, Any], loaded: dict[str, Any], sr: int,
                *, seed: int = 7,
                workdir: str = "") -> dict[str, Any]:
    """Render one clip to a stereo WAV (44.1 kHz) at unity gain — the
    clip's gain_curve is applied at MIX time, so the curve stays
    session data. Returns {"ok", "path", "peak", "rms", "dur_s",
    "kind", "id", "bus"} or {"ok": False, "reason"}. Never raises
    for a bad clip: a bad clip is a refused clip, not a crash."""
    import numpy as np
    kind = str(clip.get("kind") or "")
    cid = str(clip.get("id") or kind)
    if kind not in CLIP_KINDS:
        return {"ok": False, "reason": f"unknown clip kind {kind!r}"}
    start_s = float(clip.get("start_s", 0) or 0)
    end_s = float(clip.get("end_s", 0) or 0)
    if end_s <= start_s:
        return {"ok": False,
                "reason": f"clip {cid!r} ends before it starts "
                f"({start_s}–{end_s})"}
    dur_s = end_s - start_s
    try:
        rng = _clip_rng(seed, cid)
        if kind == "riser":
            sweep = clip.get("sweep_hz") or [400.0, 4000.0]
            arr = _synth_riser(sr, dur_s, rng,
                               (float(sweep[0]), float(sweep[1])))
        elif kind == "fill":
            arr = _synth_fill(sr, dur_s, float(clip.get("tempo", 0) or 0),
                              rng)
        elif kind == "loop":
            arr = _render_loop(clip, loaded, sr)
        else:  # oneshot
            source = str(clip.get("source") or "")
            if not source or not os.path.isfile(source):
                return {"ok": False,
                        "reason": f"oneshot clip {cid!r} source "
                        f"{source!r} is not a file"}
            file_sr, arr = _read_wav_stereo(source)
            arr = _resample(arr, file_sr, sr)
            need = int(dur_s * sr)
            if len(arr) > need:
                arr = arr[:need]
        # the render level: a transition clip sits below the mix,
        # never at it (see the clip dict docs). The gain_curve is
        # the clip's fader at mix time; the level is its intrinsic
        # loudness, baked into the render.
        level = float(clip.get("level", 1.0) or 1.0)
        if level != 1.0:
            arr = arr * max(0.0, level)
        if workdir:
            os.makedirs(workdir, exist_ok=True)
            path = os.path.join(workdir, f"clip-{cid}.wav")
        else:
            import tempfile
            fd, path = tempfile.mkstemp(prefix=f"clip-{cid}-",
                                        suffix=".wav")
            os.close(fd)
        _write_wav_stereo(path, arr, sr)
        peak = float(np.max(np.abs(arr))) if len(arr) else 0.0
        rms = float(np.sqrt(np.mean(arr ** 2))) if len(arr) else 0.0
        return {"ok": True, "path": path, "peak": round(peak, 3),
                "rms": round(rms, 4), "dur_s": round(dur_s, 3),
                "kind": kind, "id": cid, "level": level,
                "bus": str(clip.get("bus") or
                           ("mix" if kind == "oneshot" else "beat"))}
    except Exception as exc:  # noqa: BLE001 — a bad clip refuses
        return {"ok": False,
                "reason": f"clip {cid!r} ({kind}) failed: {exc}"}


def blend_plan(sections: list[dict[str, Any]], tempo: float, *,
               seed: int = 7, style: str = "") -> list[dict[str, Any]]:
    """The blend as data, from the arrangement alone: a riser
    sweeping into every chorus, a drum fill landing on every chorus
    downbeat, and the chorus chord motif looped across the outro as
    a fade bed. Deterministic — the same sections + tempo + seed
    plan the same clips, so send-back re-mixes match the first mix.
    A section the plan cannot place (chorus too early for a full
    bar of riser) gets a shortened clip, never a crash."""
    if not sections or not tempo or tempo <= 0:
        return []
    bar_s = 240.0 / float(tempo)
    clips: list[dict[str, Any]] = []
    choruses = [s for s in sections
                if "chorus" in (str(s.get("name") or "")).lower()]
    for i, ch in enumerate(choruses):
        cs = float(ch.get("start_s", 0) or 0)
        rs = max(0.0, cs - bar_s)
        if cs - rs < 0.25:
            continue
        clips.append({
            "id": f"riser-chorus-{i + 1}", "kind": "riser", "bus": "beat",
            "start_s": round(rs, 3), "end_s": round(cs, 3),
            # the transition level: a riser/fill is heard by its
            # SHAPE (the sweep, the kick-to-crash), not by being
            # louder than the bed. At 0.25 the pair was louder than
            # the verse bed itself — on a 2-bar verse (half the
            # measured span) it raised the verse RMS 402 -> 658 and
            # broke the ears' section_lift (ratio 0.97, bar 1.15).
            # At 0.15 the pair is clearly audible (riser peak 0.075,
            # fill peak 0.09) and the verse rises only ~1.2x on the
            # short draft, ~1.05x on the 8-bar flagship verse.
            "level": 0.15,
            "gain_curve": [[0.0, 1.0]], "sweep_hz": [400.0, 4000.0],
        })
        clips.append({
            "id": f"fill-chorus-{i + 1}", "kind": "fill", "bus": "beat",
            "start_s": round(rs, 3), "end_s": round(cs, 3),
            "level": 0.15,
            "tempo": float(tempo), "gain_curve": [[0.0, 1.0]],
        })
    # the loop: the first chorus bar of chords, tiled across the
    # outro as a fade bed — the motif beds the ending. Only when
    # there IS an outro: without one the loop would double the
    # chorus chords on top of themselves.
    outro = next((s for s in sections
                  if "outro" in (str(s.get("name") or "")).lower()), None)
    if choruses and outro:
        os_ = float(outro.get("start_s", 0) or 0)
        oe = float(outro.get("end_s", 0) or 0)
        cs = float(choruses[0].get("start_s", 0) or 0)
        if oe > os_:
            # the source bar lives in the chords stem; the render
            # refuses honestly if it falls outside it.
            dur = oe - os_
            clips.append({
                "id": "loop-outro-chords", "kind": "loop", "bus": "beat",
                "stem": "chords",
                "source_start_s": round(cs, 3),
                "source_end_s": round(cs + bar_s, 3),
                "start_s": round(os_, 3), "end_s": round(oe, 3),
                "crossfade_s": 0.25,
                "gain_curve": [[0.0, 0.0], [0.5, 0.8],
                               [max(0.5, dur - 0.5), 0.8],
                               [dur, 0.0]],
            })
    return clips


# ── the DAW session ───────────────────────────────────────────────────
# A mix session is the blend as data: which stems, at what levels,
# riding where, with what crossfades — saved as JSON next to the
# mix, re-renderable by changing a number and re-running. That is
# slice 3's piece of the CapCut-style blending surface the owner
# asked for: stems stacked, levels, blends, transitions — as a
# session you can edit and re-render, not a one-shot render.
# Slice 4's piece: clip-level blending (risers, fills, loop
# crossfades, per-clip gain curves) on top of this session shape.

#: the session format version — a loader that meets a newer version
#: refuses honestly instead of misreading it. Version 2 adds clips
#: (the clip-level blend); version 1 sessions still load, with an
#: empty clip list.
_SESSION_VERSION = 2
_SESSION_VERSIONS = (1, 2)


def save_session(session: dict[str, Any], path: str) -> str:
    """Write a mix session (stems, gains, sections, crossfade, clips)
    as JSON. Version 2 when the session carries clips, else version 1
    — a clip-less session stays byte-identical to the old shape.
    Returns the path. Raises on an unwritable path."""
    import json
    sess = dict(session)
    sess["version"] = _SESSION_VERSION if sess.get("clips") else 1
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(sess, fh, indent=2, ensure_ascii=False)
    return path


def load_session(path: str) -> dict[str, Any]:
    """Read a mix session back. Raises ValueError naming the problem
    (missing file, bad JSON, wrong version, no stems). Version 1
    sessions load with clips defaulting to []."""
    import json
    if not os.path.exists(path):
        raise ValueError(f"no mix session at {path}")
    try:
        with open(path, encoding="utf-8") as fh:
            sess = json.load(fh)
    except Exception as exc:  # noqa: BLE001 — bad JSON, named
        raise ValueError(f"mix session {path} is not JSON: {exc}") from exc
    if not isinstance(sess, dict):
        raise ValueError(f"mix session {path} is not an object")
    if int(sess.get("version", 0)) not in _SESSION_VERSIONS:
        raise ValueError(
            f"mix session {path} is version {sess.get('version')} — "
            f"this mixer reads versions {_SESSION_VERSIONS}")
    if not sess.get("stems"):
        raise ValueError(f"mix session {path} names no stems")
    sess.setdefault("clips", [])
    return sess


def mix_stems_from_session(session_path: str, *,
                           out_path: str = "") -> dict[str, Any]:
    """Re-render a mix from its saved session: the same stems, the
    same gains, the same ride, the same clips — a changed number in
    the session re-renders the mix. Clip specs re-render
    deterministically from the session's clip_seed, so the re-render
    matches the shipped mix. Returns the mix record + "session_path",
    or {"ok": False, "reason"} when the session cannot be read.
    Never raises for a bad session."""
    try:
        sess = load_session(session_path)
    except ValueError as exc:
        return {"ok": False, "reason": str(exc)}
    out = out_path or str(sess.get("out_path") or "")
    if not out:
        return {"ok": False,
                "reason": f"mix session {session_path} names no out path"}
    rec = mix_stems(dict(sess.get("stems") or {}), out,
                    gains=dict(sess.get("gains") or {}),
                    sections=list(sess.get("sections") or []),
                    beat_gain=float(sess.get("beat_gain", 1.0) or 1.0),
                    beat_path=str(sess.get("beat_path") or ""),
                    crossfade_s=float(sess.get("crossfade_s", 0.0) or 0.0),
                    clips=list(sess.get("clips") or []),
                    clip_workdir=str(sess.get("clip_workdir") or ""),
                    seed=int(sess.get("clip_seed", 7) or 7))
    if rec.get("ok"):
        rec["session_path"] = session_path
    return rec
