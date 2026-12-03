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
           "mix_stems_from_session"]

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
              crossfade_s: float = 0.0) -> dict[str, Any]:
    """Mix real stems to one stereo WAV + the beat-only mix.

    ``stems`` maps drums / bass / chords / vocals to stereo WAV paths.
    Drums and vocals are required; bass and chords are optional (a
    sparse beat has no chords). ``sections`` are {name, start_s,
    end_s} spans; a span may carry ``gains`` {stem: multiplier} — the
    DAW session's fader ride over that span (overriding the chorus
    lift for the stems it names). ``crossfade_s`` ramps the gain at
    section boundaries so the ride never clicks (0 = hard switch,
    the old behaviour). Returns {"ok", "path", "beat_path",
    "gains", "duck_db", "chorus_vocal_gain", "peak", "stems_used",
    "crossfade_s"} — or {"ok": False, "reason"} naming the missing
    stem or the failed read. Never raises for a bad stem: a bad stem
    is a refused mix, not a crash.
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
    # per-stem sums: the beat (no vocal) and the full mix
    beat = np.zeros((n, 2))
    mix = np.zeros((n, 2))
    gain_arrs = {name: _stem_gain(n, sr, sections, name, crossfade_s)
                 for name in loaded}
    for name, data in loaded.items():
        padded = np.zeros((n, 2))
        padded[:len(data)] = data
        level = g.get(name, 1.0) * beat_gain
        if name == "vocals":
            # high-pass the vocal (rumble out) + chorus lift / ride
            padded = _one_pole(padded, 0.995, highpass=True)
            padded = padded * gain_arrs[name][:, None]
            mix += padded * level
        elif name in ("bass", "chords"):
            padded = padded * duck[:, None]
            padded = padded * gain_arrs[name][:, None]
            beat += padded * level
            mix += padded * level
        else:  # drums
            padded = padded * gain_arrs[name][:, None]
            beat += padded * level
            mix += padded * level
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
    return {"ok": True, "engine": "stem-mix",
            "path": out_path, "beat_path": beat_path,
            "gains": {k: g[k] for k in sorted(g)},
            "duck_db": round(duck_db, 2),
            "chorus_vocal_gain": _CHORUS_VOCAL_GAIN,
            "peak": round(float(np.max(np.abs(mix))), 3) if n else 0.0,
            "stems_used": sorted(loaded),
            "crossfade_s": float(crossfade_s)}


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
#: refuses honestly instead of misreading it.
_SESSION_VERSION = 1


def save_session(session: dict[str, Any], path: str) -> str:
    """Write a mix session (stems, gains, sections, crossfade) as
    JSON. Returns the path. Raises on an unwritable path."""
    import json
    sess = dict(session)
    sess["version"] = _SESSION_VERSION
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(sess, fh, indent=2, ensure_ascii=False)
    return path


def load_session(path: str) -> dict[str, Any]:
    """Read a mix session back. Raises ValueError naming the problem
    (missing file, bad JSON, wrong version, no stems)."""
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
    if int(sess.get("version", 0)) != _SESSION_VERSION:
        raise ValueError(
            f"mix session {path} is version {sess.get('version')} — "
            f"this mixer reads version {_SESSION_VERSION}")
    if not sess.get("stems"):
        raise ValueError(f"mix session {path} names no stems")
    return sess


def mix_stems_from_session(session_path: str, *,
                           out_path: str = "") -> dict[str, Any]:
    """Re-render a mix from its saved session: the same stems, the
    same gains, the same ride — a changed number in the session
    re-renders the mix. Returns the mix record + "session_path",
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
                    crossfade_s=float(sess.get("crossfade_s", 0.0) or 0.0))
    if rec.get("ok"):
        rec["session_path"] = session_path
    return rec
