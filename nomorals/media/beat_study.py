"""Beat study — learn how a real beat is composed, from the audio itself.

The owner asked (2026-12-02): pull real beats and SAMPLE them in the
study sense — figure out how they are composed, never replicate. A
real beat producer listens to records and learns the craft; this
module is the label's ears doing the same.

What it does:
- ``fetch_reference`` — pull a reference beat through the existing
  music resolver/download path (the same sweep /play uses) and decode
  it to WAV. Direct-audio candidates only (a YouTube hit has no file
  to study — reported honestly, never faked).
- ``study_beat`` — analyze the audio and extract the composition:
  tempo + time feel, drum pattern (kick/snare/hat placement, swing,
  ghost notes), bass line + chord progression (as scale degrees, so
  the craft travels to another key), arrangement (where the drops and
  lifts sit), sound choices (which textures, what brightness).
- ``study_to_producer`` — the extracted pattern in the shape
  ``BeatProducer`` composes FROM: swing, drum step lists, chord
  numerals, bass style, chord style, arrangement energies.

What it never does: ship the pulled audio, copy it, or train on it.
The fetched file is a study input only — it lives outside the repo
and is deleted after the study. The output is always an original
composition: the study's DEGREES and STEPS, rendered in the
flagship's own key, tempo and song — different audio, same learned
craft. The prove measures that difference (the composed beat's audio
correlates near zero with the reference).

numpy does the DSP (the beat producer already requires it); ffmpeg
decodes the download. Both missing → an honest {"ok": False}.
"""

from __future__ import annotations

import contextlib
import os
import subprocess
import tempfile
import urllib.request
import wave
from array import array
from typing import Any

__all__ = ["fetch_reference", "study_beat", "study_to_producer"]

#: analysis sample rate — enough for drums, bass and chroma, cheap
#: enough to study a 3-minute reference in seconds.
_SR = 22050
#: STFT frame / hop for the onset + chroma analysis.
_FRAME = 2048
_HOP = 512

#: Krumhansl-Schmuckler key profiles (major, minor) — the standard
#: way to hear a key from a chroma vector.
_KS_MAJOR = [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52,
             5.19, 2.39, 3.66, 2.29, 2.88]
_KS_MINOR = [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54,
             4.75, 3.98, 2.69, 3.34, 3.17]

#: degree (semitones above the tonic) + quality → the numeral the
#: repo's roman chain parses. Chromatic degrees fall to the nearest
#: diatonic numeral; the measured degree is kept on the study record
#: so the manifest shows what was actually heard.
_MINOR_NUMERALS = {
    (0, "minor"): "i", (0, "major"): "I",
    (1, "major"): "II", (1, "minor"): "ii",
    (2, "major"): "II", (2, "minor"): "ii",
    (3, "major"): "III", (3, "minor"): "iii",
    (4, "major"): "III", (4, "minor"): "iii",
    (5, "minor"): "iv", (5, "major"): "IV",
    (6, "major"): "V", (6, "minor"): "v",
    (7, "minor"): "v", (7, "major"): "V",
    (8, "major"): "VI", (8, "minor"): "vi",
    (9, "major"): "VI", (9, "minor"): "vi",
    (10, "major"): "VII", (10, "minor"): "vii",
    (11, "major"): "VII", (11, "minor"): "vii",
}
_MAJOR_NUMERALS = {
    (0, "major"): "I", (0, "minor"): "i",
    (1, "major"): "II", (1, "minor"): "ii",
    (2, "major"): "II", (2, "minor"): "ii",
    (3, "minor"): "iii", (3, "major"): "III",
    (4, "major"): "IV", (4, "minor"): "iv",
    (5, "major"): "V", (5, "minor"): "v",
    (6, "major"): "V", (6, "minor"): "v",
    (7, "major"): "V", (7, "minor"): "v",
    (8, "minor"): "vi", (8, "major"): "VI",
    (9, "minor"): "vi", (9, "major"): "VI",
    (10, "major"): "VII", (10, "minor"): "vii",
    (11, "major"): "VII", (11, "minor"): "vii",
}
_PC_NAMES = ["C", "C#", "D", "D#", "E", "F",
             "F#", "G", "G#", "A", "A#", "B"]


# ── audio in ──────────────────────────────────────────────────────────

def _decode_to_wav(path: str, workdir: str) -> str | None:
    """Any audio file → 16-bit mono WAV at the analysis rate, via
    ffmpeg. Returns the WAV path or None (ffmpeg missing / bad file)."""
    out = os.path.join(workdir, "study.wav")
    try:
        r = subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-i", path,
             "-ac", "1", "-ar", str(_SR), out],
            capture_output=True, timeout=120)
    except Exception:  # noqa: BLE001 — no ffmpeg / timeout
        return None
    if r.returncode != 0 or not os.path.exists(out):
        return None
    return out


def _read_wav_mono(path: str) -> tuple[int, Any] | None:
    """WAV → (sample_rate, float64 mono array). None on a bad file."""
    import numpy as np
    try:
        with wave.open(path, "rb") as w:
            nch = w.getnchannels()
            sw = w.getsampwidth()
            sr = w.getframerate()
            frames = w.readframes(w.getnframes())
    except Exception:  # noqa: BLE001 — not a WAV at all
        return None
    if sw == 2:
        raw = array("h")
        raw.frombytes(frames)
        data = np.array(raw, dtype=np.float64) / 32768.0
    elif sw == 4:
        raw = array("i")
        raw.frombytes(frames)
        data = np.array(raw, dtype=np.float64) / 2147483648.0
    else:
        return None
    if nch == 2:
        data = (data[0::2] + data[1::2]) / 2.0
    elif nch != 1:
        return None
    return sr, data


def _stft(x: Any, frame: int = _FRAME, hop: int = _HOP) -> Any:
    """Magnitude spectrogram (frames × bins), Hann window. The
    signal is padded by half a frame so frame i is CENTRED at
    i*hop — an onset at time t lands in the frame whose index is
    t/hop, not a frame early (the uncentred window put every onset
    ~one 16th early, and the drum pocket read one step off)."""
    import numpy as np
    win = np.hanning(frame)
    padded = np.pad(x, (frame // 2, frame // 2))
    n_frames = max(1, 1 + (len(padded) - frame) // hop)
    mag = np.empty((n_frames, frame // 2 + 1), dtype=np.float64)
    for i in range(n_frames):
        seg = padded[i * hop:i * hop + frame]
        if len(seg) < frame:
            seg = np.pad(seg, (0, frame - len(seg)))
        mag[i] = np.abs(np.fft.rfft(seg * win))
    return mag


def _onset_flux(mag: Any) -> Any:
    """Spectral-flux onset envelope: positive magnitude change,
    summed over frequency — the beat's pulse, without the sustain."""
    import numpy as np
    diff = np.diff(mag, axis=0)
    diff[diff < 0] = 0.0
    return np.sum(diff, axis=1)


# ── tempo + swing ─────────────────────────────────────────────────────

def _estimate_tempo(flux: Any, sr: int, hop: int) -> tuple[float, float]:
    """Tempo from the onset envelope's autocorrelation. Returns
    (bpm, confidence 0..1). Prefers a tempo in 90–150 when the peak
    sits at its half or double — the usual octave error."""
    import numpy as np
    if len(flux) < 8:
        return 0.0, 0.0
    env = flux - float(np.mean(flux))
    if float(np.std(env)) <= 0:
        return 0.0, 0.0
    env = env / float(np.std(env))
    n = len(env)
    ac = np.correlate(env, env, mode="full")[n - 1:]
    ac = ac / max(ac[0], 1e-9)
    frame_s = hop / sr
    # lags for 60–200 BPM
    lo = max(1, int(round(60.0 / 200.0 / frame_s)))
    hi = min(len(ac) - 1, int(round(60.0 / 60.0 / frame_s)))
    if hi <= lo:
        return 0.0, 0.0
    seg = ac[lo:hi + 1]
    best = int(np.argmax(seg)) + lo
    bpm = 60.0 / (best * frame_s)
    conf = float(min(1.0, max(0.0, ac[best] * 2.0)))
    # octave check: the flux is periodic at the bar and the half-bar
    # as well as the beat, and the longer lag often wins the argmax
    # outright (on a clean 120 BPM synth the 60 BPM lag reads 0.95
    # against the true 120's 0.53). A submultiple whose peak is at
    # least half as strong is the true beat — prefer the fastest
    # such tempo in 90–150.
    for mult in (2.0, 3.0):
        cand = bpm * mult
        if 60.0 <= cand <= 200.0:
            lag = int(round(60.0 / cand / frame_s))
            if (lo <= lag <= hi and ac[lag] >= 0.5 * ac[best]
                    and (90.0 <= cand <= 150.0 or mult == 3.0)):
                bpm, conf = cand, float(
                    min(1.0, max(0.0, ac[lag] * 2.0)))
                break
    return round(bpm, 1), round(conf, 2)


def _estimate_swing(flux: Any, sr: int, hop: int,
                    tempo: float) -> tuple[float, float]:
    """Swing: how late the off-beat 8ths land, as a fraction of one
    16th (0 = straight, 0.3 = hard swing). Median offset of onset
    peaks near steps 2, 6, 10, 14 — the off-beat 8ths, the same
    swing the BeatProducer applies (``_swing_shift`` delays exactly
    those steps). Returns (swing, confidence) — confidence is the
    share of off-beat-8th slots that actually carried an onset."""
    import numpy as np
    if tempo <= 0 or len(flux) < 16:
        return 0.0, 0.0
    frame_s = hop / sr
    sixteenth_s = 60.0 / tempo / 4.0
    frames_per_16th = sixteenth_s / frame_s
    frames_per_bar = frames_per_16th * 16
    n_bars = int(len(flux) // frames_per_bar)
    if n_bars < 2:
        return 0.0, 0.0
    offsets: list[float] = []
    slots = 0
    hits = 0
    for b in range(min(n_bars, 32)):
        base = b * frames_per_bar
        for step in (2, 6, 10, 14):
            slots += 1
            centre = base + step * frames_per_16th
            lo = int(max(0, centre - 0.5 * frames_per_16th))
            hi = int(min(len(flux), centre + 0.5 * frames_per_16th + 1))
            if hi <= lo:
                continue
            peak = lo + int(np.argmax(flux[lo:hi]))
            # an onset counts only if it stands out from its neighbours
            if flux[peak] <= 0.15 * float(np.max(flux)):
                continue
            hits += 1
            offsets.append((peak - centre) / frames_per_16th)
    if not offsets:
        return 0.0, 0.0
    swing = float(np.median(offsets))
    swing = max(0.0, min(0.4, swing))
    conf = hits / max(1, slots)
    return round(swing, 3), round(conf, 2)


# ── drums ─────────────────────────────────────────────────────────────

def _band_onsets(mag: Any, sr: int) -> dict[str, Any]:
    """Per-band onset envelopes from the magnitude spectrogram:
    kick < 150 Hz, snare 1–4 kHz, hat 6–11 kHz."""
    import numpy as np
    freqs = np.fft.rfftfreq(_FRAME, 1.0 / sr)
    bands = {"kick": (0.0, 150.0), "snare": (1000.0, 4000.0),
             "hat": (6000.0, 11000.0)}
    out: dict[str, Any] = {}
    for name, (lo, hi) in bands.items():
        cols = (freqs >= lo) & (freqs < hi)
        if not bool(np.any(cols)):
            out[name] = np.zeros(len(mag) - 1)
            continue
        energy = np.sum(mag[:, cols], axis=1)
        diff = np.diff(energy)
        diff[diff < 0] = 0.0
        out[name] = diff
    return out


def _spike(env: Any, window: int) -> Any:
    """The mix floor out: subtract a rolling median so only the
    ATTACKS stay. A mastered mix has energy in every band on every
    step — the raw band onset fires everywhere. The drums are the
    spikes above the floor, not the floor itself."""
    import numpy as np
    if len(env) < window or window < 3:
        return env
    med = np.empty_like(env)
    half = window // 2
    padded = np.pad(env, (half, half), mode="edge")
    for i in range(len(env)):
        med[i] = np.median(padded[i:i + window])
    out = env - med
    out[out < 0] = 0.0
    return out


def _drum_steps(band_onsets: dict[str, Any], tempo: float, sr: int,
                n_bars: int) -> tuple[dict[str, list[tuple[int, int]]],
                                      dict[str, float]]:
    """Band onsets → 16-step patterns, averaged over the loudest
    bars, plus a per-band pocket confidence (how far the strongest
    steps stand out from the band's own step median — a dense mix
    scores low, and the producer falls back to its genre library
    for that band instead of shipping noise). A step is a HIT at ≥
    the band's hit floor, a GHOST at 0.25–floor (low velocity —
    the ghost notes the brief names). Returns (patterns, confidences)."""
    import numpy as np
    if tempo <= 0 or n_bars < 1:
        return {}, {}
    frame_s = _HOP / sr
    sixteenth_s = 60.0 / tempo / 4.0
    frames_per_16th = max(1.0, sixteenth_s / frame_s)
    frames_per_bar = frames_per_16th * 16
    out: dict[str, list[tuple[int, int]]] = {}
    confs: dict[str, float] = {}
    for name, env in band_onsets.items():
        # the pocket confidence comes from the RAW step distribution
        # (how far the strongest steps stand out from the band's own
        # median step) — measured BEFORE the spike subtraction, whose
        # normalized steps would make the confidence meaningless
        # (the old code mixed the raw peak with the normalized median
        # and read 1.0 on every band).
        n_avail = int(len(env) // frames_per_bar)
        if n_avail < 1:
            out[name] = []
            confs[name] = 0.0
            continue
        raw_steps = np.zeros(16)
        for b in range(n_avail):
            for s in range(16):
                lo = int(b * frames_per_bar + s * frames_per_16th)
                hi = int(b * frames_per_bar + (s + 1) * frames_per_16th)
                hi = min(hi, len(env))
                if hi > lo:
                    raw_steps[s] += float(np.sum(env[lo:hi]))
        raw_peak = float(np.max(raw_steps)) if len(raw_steps) else 0.0
        if raw_peak > 0:
            confs[name] = round(
                float((raw_peak - float(np.median(raw_steps))) / raw_peak),
                2)
        else:
            confs[name] = 0.0
        if name in ("kick", "snare"):
            env = _spike(env, max(3, int(frames_per_bar)))
        # the hat keeps its raw onset envelope: hats play 16ths, so
        # a uniform hat pattern IS the signal — the spike
        # subtraction reads a uniform pattern as the floor and
        # erases it (the synth's 16-step hat read as 4 steps).
        # the loudest 8 bars — the intro and outro do not set the pocket
        bar_energy = [float(np.sum(env[int(b * frames_per_bar):
                                       int((b + 1) * frames_per_bar)]))
                      for b in range(n_avail)]
        loud = sorted(range(n_avail),
                      key=lambda b: bar_energy[b], reverse=True)[:8]
        steps = np.zeros(16)
        for b in loud:
            for s in range(16):
                lo = int(b * frames_per_bar + s * frames_per_16th)
                hi = int(b * frames_per_bar + (s + 1) * frames_per_16th)
                hi = min(hi, len(env))
                if hi > lo:
                    steps[s] += float(np.sum(env[lo:hi]))
        steps /= max(1, len(loud))
        peak = float(np.max(steps)) if len(steps) else 0.0
        if peak <= 0:
            out[name] = []
            continue
        steps /= peak
        if name == "hat" and "snare" in out:
            # the hat's own peak, not the snare's: the snare's
            # broadband burst is the loudest thing in the hat band,
            # so normalizing by it puts the real hat steps at
            # ~0.3 and half of them fall under the floor. Drop the
            # snare's steps, then re-normalize to the hat's own
            # loudest step — the accents are 1.0, the off-beats
            # ~0.6, and the 16th pattern survives.
            snare_hits = {s for s, v in out["snare"] if v >= 60}
            keep = [s for s in range(16) if s not in snare_hits]
            peak2 = max((float(steps[s]) for s in keep), default=0.0)
            if peak2 > 0:
                steps = steps / peak2
                for s in snare_hits:
                    steps[s] = 0.0
        # A full mix has an onset on every 16th in every band — the
        # pocket is the steps that STAND OUT, not every step above
        # an absolute floor. Kick and snare are sparse: a hit must
        # beat the 75th percentile of the step values. Hats play
        # 16ths, so a dense hat pattern is correct — they keep a
        # lower floor (0.3: the hat's steps are quieter than a
        # snare's broadband burst in the same band) and the
        # velocities carry the accents.
        hit_floor = 0.3 if name == "hat" else 0.45
        if name in ("kick", "snare"):
            hit_floor = max(0.45, float(np.percentile(steps, 75)))
        hits: list[tuple[int, int]] = []
        for s, v in enumerate(steps):
            if v >= hit_floor:
                hits.append((s, int(60 + 67 * min(1.0, v))))
            elif v >= 0.25:
                hits.append((s, int(35 + 30 * v)))
        out[name] = hits
    # the snare owns its steps: a snare's broadband burst is the
    # loudest thing in the hat band too, so the hat's steps that
    # coincide with a snare hit are the snare's, not the hat's —
    # drop them from the hat pattern (the producer plays the snare
    # there anyway).
    snare_hits = {s for s, v in out.get("snare", []) if v >= 60}
    if snare_hits and out.get("hat"):
        out["hat"] = [(s, v) for s, v in out["hat"] if s not in snare_hits]
    return out, confs


# ── harmony ───────────────────────────────────────────────────────────

def _chroma_per_bar(mag: Any, sr: int, tempo: float,
                    n_bars: int) -> tuple[Any, list[float], list[list[int]]]:
    """Per-bar chroma (12 pitch classes) + per-bar bass MIDI (the
    lowest strong pitch under 200 Hz, or -1) + per-HALF-bar bass
    MIDIs (two per bar — the bass line's movement lives at half-bar
    resolution; per-frame tracking jitters between the kick's tail
    and the bass on a real mix)."""
    import numpy as np
    frame_s = _HOP / sr
    bar_s = 60.0 / tempo * 4.0
    frames_per_bar = max(1.0, bar_s / frame_s)
    freqs = np.fft.rfftfreq(_FRAME, 1.0 / sr)
    with np.errstate(divide="ignore", invalid="ignore"):
        midi = np.where(freqs > 0, 69 + 12 * np.log2(freqs / 440.0), -1)
    pc = np.where(midi >= 0, np.round(midi).astype(int) % 12, -1)
    chroma = np.zeros((n_bars, 12))
    bass: list[float] = []
    bass_half: list[list[int]] = []
    for b in range(n_bars):
        lo = int(b * frames_per_bar)
        hi = min(int((b + 1) * frames_per_bar), len(mag))
        if hi <= lo:
            bass.append(-1)
            bass_half.append([-1, -1])
            continue
        # the 10th-PERCENTILE spectrum across the bar's frames, not
        # the mean or the median: a hat rings through most frames,
        # so the median still carries its broadband noise floor and
        # the chroma comes out flat (every pitch class ~8% on the
        # synth). The sustained tones — the bass and the chord pad —
        # are the per-bin FLOOR: they are there in every frame, so a
        # low percentile hears them and the ringing noise drops out.
        # The kick transient owns only a few frames, so it drops out
        # too (its 50 Hz fundamental read as the bass note before).
        spec = np.percentile(mag[lo:hi], 10, axis=0)
        for p in range(12):
            cols = pc == p
            if bool(np.any(cols)):
                chroma[b, p] = float(np.sum(spec[cols]))
        low = (freqs >= 30.0) & (freqs < 200.0)
        bass_midi = -1
        if bool(np.any(low)):
            sub = np.where(low, spec, 0.0)
            peak = float(np.max(sub)) if len(sub) else 0.0
            if peak > 0.3 * float(np.max(spec)):
                idx = int(np.argmax(sub))
                bass_midi = int(round(midi[idx])) if midi[idx] >= 0 else -1
        bass.append(bass_midi)
        halves: list[int] = []
        for h in range(2):
            hlo = int(lo + h * (hi - lo) / 2)
            hhi = int(lo + (h + 1) * (hi - lo) / 2)
            if hhi <= hlo:
                halves.append(-1)
                continue
            hspec = np.percentile(mag[hlo:hhi], 10, axis=0)
            if bool(np.any(low)):
                hsub = np.where(low, hspec, 0.0)
                hpeak = float(np.max(hsub)) if len(hsub) else 0.0
                if hpeak > 0.3 * float(np.max(hspec)):
                    hidx = int(np.argmax(hsub))
                    halves.append(int(round(midi[hidx]))
                                  if midi[hidx] >= 0 else -1)
                else:
                    halves.append(-1)
            else:
                halves.append(-1)
        bass_half.append(halves)
    return chroma, bass, bass_half


def _estimate_key(chroma: Any) -> tuple[int, str]:
    """Total chroma → (tonic pitch class, 'major' | 'minor') by
    Krumhansl-Schmuckler correlation."""
    import numpy as np
    total = np.sum(chroma, axis=0)
    if float(np.sum(total)) <= 0:
        return 0, "minor"
    total = total / float(np.sum(total))
    best_tonic, best_mode, best_corr = 0, "minor", -2.0
    for mode, profile in (("major", _KS_MAJOR), ("minor", _KS_MINOR)):
        prof = np.array(profile, dtype=np.float64)
        prof = prof / float(np.sum(prof))
        for tonic in range(12):
            rotated = np.roll(prof, tonic)
            corr = float(np.corrcoef(total, rotated)[0, 1])
            if corr > best_corr:
                best_tonic, best_mode, best_corr = tonic, mode, corr
    return best_tonic, best_mode


def _numeral(degree: int, quality: str, mode: str) -> str:
    table = _MINOR_NUMERALS if mode == "minor" else _MAJOR_NUMERALS
    return table.get((degree % 12, quality),
                     table.get((degree % 12, "major"), "i"))


def _chords_from_chroma(chroma: Any, bass: list[float], tonic: int,
                        mode: str) -> list[dict[str, Any]]:
    """Chords by TEMPLATE MATCHING over 4-bar blocks: for each root
    and quality, score the triad's chroma (root + third + fifth) and
    take the best. A block's harmony survives the melody — the
    per-bar root jumped every bar on the first live reference (the
    melody note, not the chord). Returns [{bar, root_pc, quality,
    degree, numeral}] — one entry per block, at its first bar."""
    import numpy as np
    out: list[dict[str, Any]] = []
    block = 4
    n_bars = len(chroma)
    for start in range(0, n_bars, block):
        rows = chroma[start:start + block]
        if len(rows) == 0 or float(np.sum(rows)) <= 0:
            continue
        total = np.sum(rows, axis=0)
        best_root, best_quality, best_share = -1, "major", -1.0
        total_sum = float(np.sum(total))
        for root in range(12):
            for quality, third in (("major", 4), ("minor", 3)):
                triad = [root, (root + third) % 12, (root + 7) % 12]
                share = (float(sum(total[p] for p in triad)) / total_sum
                         if total_sum > 0 else 0.0)
                # the triad's SHARE of the block's chroma — an
                # absolute score rejects every block on a noisy mix
                # (broadband hats/snare inflate the total while the
                # triad stays small; the first live reference's
                # blocks all scored below the old -1.0 floor).
                if share > best_share:
                    best_root, best_quality, best_share = (
                        root, quality, share)
        if best_root < 0:
            continue
        degree = (best_root - tonic) % 12
        out.append({"bar": start, "root_pc": best_root,
                    "quality": best_quality, "degree": degree,
                    "numeral": _numeral(degree, best_quality, mode)})
    return out


# ── arrangement + sound ───────────────────────────────────────────────

def _arrangement(x: Any, sr: int, tempo: float) -> list[dict[str, Any]]:
    """Bar energies → labelled sections. The highest-energy run is
    the chorus; the first low run is the intro; a low run between
    two fuller runs is a bridge; a decaying tail is the outro;
    everything else is a verse."""
    import numpy as np
    if tempo <= 0 or len(x) < sr:
        return []
    bar_s = 60.0 / tempo * 4.0
    n_bars = int(len(x) // (bar_s * sr))
    if n_bars < 4:
        return []
    energies = []
    for b in range(n_bars):
        lo = int(b * bar_s * sr)
        hi = int((b + 1) * bar_s * sr)
        energies.append(float(np.mean(np.abs(x[lo:hi]))))
    energies = np.array(energies)
    lo_q, hi_q = np.percentile(energies, 33), np.percentile(energies, 66)
    cls = ["low" if e < lo_q else "high" if e > hi_q else "mid"
           for e in energies]
    # runs of one class (a 1-bar run joins its louder neighbour)
    runs: list[list[int]] = []
    for i, c in enumerate(cls):
        if runs and runs[-1][0] == c:
            runs[-1][1].append(i)
        else:
            runs.append([c, [i]])
    merged: list[dict[str, Any]] = []
    for c, bars in runs:
        if len(bars) == 1 and merged:
            merged[-1]["bars"].append(bars[0])
            continue
        merged.append({"class": c, "bars": bars})
    mean_e = float(np.mean(energies))
    sections: list[dict[str, Any]] = []
    chorus_seen = False
    for i, run in enumerate(merged):
        bars = run["bars"]
        energy = float(np.mean(energies[bars])) / max(mean_e, 1e-9)
        if i == 0 and run["class"] == "low":
            name = "intro"
        elif run["class"] == "high":
            name = "chorus"
        elif (i > 0 and i < len(merged) - 1 and run["class"] == "low"
              and len(bars) >= 3 and chorus_seen):
            name = "bridge"
        elif i == len(merged) - 1 and energies[bars[-1]] < 0.5 * energies[bars[0]]:
            name = "outro"
        else:
            name = "verse"
        if name == "chorus":
            chorus_seen = True
        # adjacent runs with the same name are one section
        if sections and sections[-1]["name"] == name:
            sections[-1]["bars"] += len(bars)
            sections[-1]["energy"] = round(
                (sections[-1]["energy"] * (sections[-1]["bars"] - len(bars))
                 + energy * len(bars)) / sections[-1]["bars"], 2)
            continue
        sections.append({"name": name, "start_bar": bars[0],
                         "bars": len(bars),
                         "energy": round(energy, 2)})
    return sections


def _sound_choices(mag: Any, x: Any, sr: int,
                   flux: Any) -> dict[str, Any]:
    """What the record sounds like: brightness, sub-bass weight,
    sustain, onset density — the texture tags a producer hears."""
    import numpy as np
    freqs = np.fft.rfftfreq(_FRAME, 1.0 / sr)
    spec = np.mean(mag, axis=0)
    total = float(np.sum(spec))
    centroid = float(np.sum(freqs * spec) / total) if total > 0 else 0.0
    sub = float(np.sum(spec[freqs < 80.0])) / total if total > 0 else 0.0
    high = float(np.sum(spec[freqs > 8000.0])) / total if total > 0 else 0.0
    n_frames = max(1, len(x) // _HOP)
    rms = np.array([float(np.sqrt(np.mean(x[i * _HOP:(i + 1) * _HOP] ** 2)))
                    for i in range(n_frames)])
    med = float(np.median(rms)) if len(rms) else 0.0
    sustain = float(np.mean(rms > 0.5 * med)) if med > 0 else 0.0
    thresh = float(np.percentile(flux, 90)) if len(flux) else 0.0
    density = float(np.sum(flux > thresh)) / max(len(x) / sr, 1.0)
    tags: list[str] = []
    if sub > 0.20:
        tags.append("808-heavy")
    if centroid > 3000:
        tags.append("bright")
    elif centroid < 1200:
        tags.append("warm")
    if sustain > 0.6:
        tags.append("sustained pads")
    if density < 2.0:
        tags.append("sparse")
    elif density > 6.0:
        tags.append("dense")
    return {"centroid_hz": round(centroid),
            "sub_share": round(sub, 3), "high_share": round(high, 3),
            "sustain": round(sustain, 2),
            "onset_density_per_s": round(density, 2),
            "tags": tags}


# ── public: study ─────────────────────────────────────────────────────

def study_beat(path: str, *, title: str = "", source: str = "",
               workdir: str = "") -> dict[str, Any]:
    """Analyze one audio file and return the composition study.

    Returns {"ok": True, "title", "source", "duration_s", "tempo",
    "tempo_confidence", "swing", "swing_confidence", "key",
    "mode", "drums" {kick/snare/hat: [(step, velocity)]},
    "bass" {notes_per_bar, change_steps} (the bass line's own pocket),
    "chords"
    [{bar, root_pc, quality, degree, numeral}], "progression"
    (deduped numerals), "arrangement" [{name, start_bar, bars,
    energy}], "sound" {...}} — or {"ok": False, "reason"} naming
    what failed. Never raises."""
    import numpy as np
    try:
        import numpy  # noqa: F401 — the DSP needs it
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "reason": f"beat study needs numpy: {exc}"}
    tmp = workdir or tempfile.mkdtemp(prefix="beat-study-")
    wav = path if path.lower().endswith(".wav") else None
    if wav is None:
        wav = _decode_to_wav(path, tmp)
        if wav is None:
            return {"ok": False,
                    "reason": f"could not decode {os.path.basename(path)} "
                    "(need ffmpeg)"}
    read = _read_wav_mono(wav)
    if read is None:
        return {"ok": False,
                "reason": f"could not read {os.path.basename(path)} as audio"}
    sr, x = read
    if sr != _SR:
        # linear resample to the analysis rate
        n = max(1, int(round(len(x) * _SR / sr)))
        x = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x)
        sr = _SR
    if len(x) < sr * 4:
        return {"ok": False, "reason": "reference shorter than 4 seconds"}
    duration = len(x) / sr
    mag = _stft(x)
    flux = _onset_flux(mag)
    tempo, tempo_conf = _estimate_tempo(flux, sr, _HOP)
    if tempo <= 0:
        return {"ok": False, "reason": "no steady pulse found — "
                "the reference has no beat to study"}
    swing, swing_conf = _estimate_swing(flux, sr, _HOP, tempo)
    bands = _band_onsets(mag, sr)
    bar_s = 60.0 / tempo * 4.0
    n_bars = int(len(x) // (bar_s * sr))
    drums, drum_conf = _drum_steps(bands, tempo, sr, n_bars)
    chroma, bass, bass_half = _chroma_per_bar(mag, sr, tempo, n_bars)
    tonic, mode = _estimate_key(chroma)
    chords = _chords_from_chroma(chroma, bass, tonic, mode)
    # the bass line, from the half-bar notes: how many distinct bass
    # notes a bar carries, how often the bass moves inside a bar,
    # and how often it sits on the chord's root (a walking bass
    # leaves the root; a root bass does not).
    chord_root_by_bar: dict[int, int] = {}
    for c in chords:
        for b in range(c["bar"], min(c["bar"] + 4, n_bars)):
            chord_root_by_bar[b] = c["root_pc"]
    distinct_per_bar: list[int] = []
    moves = 0
    rooted = 0
    counted = 0
    for b in range(n_bars):
        halves = [h for h in bass_half[b] if h >= 0]
        distinct_per_bar.append(len(set(halves)))
        if len(halves) == 2 and halves[0] != halves[1]:
            moves += 1
        if bass[b] >= 0 and b in chord_root_by_bar:
            counted += 1
            if int(bass[b]) % 12 == chord_root_by_bar[b]:
                rooted += 1
    bass_line = {
        "notes_per_bar": round(
            sum(distinct_per_bar) / max(1, len(distinct_per_bar)), 2),
        "moves_within_bar": round(moves / max(1, n_bars), 2),
        "root_match": round(rooted / max(1, counted), 2),
    }
    progression: list[str] = []
    for c in chords:
        if not progression or progression[-1] != c["numeral"]:
            progression.append(c["numeral"])
    arrangement = _arrangement(x, sr, tempo)
    sound = _sound_choices(mag, x, sr, flux)
    return {
        "ok": True, "title": title or os.path.basename(path),
        "source": source or "", "duration_s": round(duration, 1),
        "tempo": tempo, "tempo_confidence": tempo_conf,
        "swing": swing, "swing_confidence": swing_conf,
        "key": f"{_PC_NAMES[tonic]} {'major' if mode == 'major' else 'minor'}",
        "mode": mode, "tonic_pc": tonic,
        "drums": {k: [[s, v] for s, v in vals]
                  for k, vals in drums.items()},
        "drum_confidence": drum_conf,
        "bass": bass_line,
        "chords": chords, "progression": progression,
        "arrangement": arrangement, "sound": sound,
    }


def _download_with_resume(url: str, raw: str, *, attempts: int = 3) -> None:
    """Download a file with resume. Some direct sources (MP3.pm)
    drop the connection mid-file — urllib raises IncompleteRead
    after ~half the bytes. Read in chunks and, on a short read,
    retry with a Range header from where the file stopped; if the
    server ignores Range (200 instead of 206) the retry restarts
    from zero. Raises the last error if every attempt fails."""
    ua = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 Chrome/120.0 Safari/537.36"}
    last_exc: Exception | None = None
    for _attempt in range(attempts):
        have = os.path.getsize(raw) if os.path.exists(raw) else 0
        headers = dict(ua)
        if have:
            headers["Range"] = f"bytes={have}-"
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=60) as resp:
                # a 200 after a Range ask means the server ignored
                # the range — the partial file is stale, restart.
                if have and resp.status != 206:
                    have = 0
                mode = "ab" if have else "wb"
                with open(raw, mode) as fh:
                    while True:
                        chunk = resp.read(1 << 20)
                        if not chunk:
                            break
                        fh.write(chunk)
            return
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            continue
    raise last_exc  # type: ignore[misc]


def fetch_reference(query: str, outdir: str, *,
                    limit: int = 8) -> dict[str, Any]:
    """Pull one reference beat through the existing music resolver
    sweep and decode it to WAV for study.

    Only DIRECT-audio candidates are fetchable (a YouTube or
    SoundCloud hit has no file to download — the sweep names it and
    moves on). Downloads with plain HTTP + a browser UA; yt-dlp is
    never needed for a direct file. Returns {"ok", "path" (WAV),
    "title", "artist", "source", "url", "tried"} — or {"ok": False,
    "reason", "tried"} naming every candidate that was passed over
    and why. The file is a STUDY INPUT: it lives in ``outdir``,
    outside the repo, and is never shipped, copied into a track, or
    trained on. Never raises."""
    os.makedirs(outdir, exist_ok=True)
    try:
        from .resolver import SourceResolver
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "reason": f"resolver unavailable: {exc}",
                "tried": []}
    try:
        cands = SourceResolver().search_candidates(query, limit=limit)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "reason": f"search failed: {exc}", "tried": []}
    tried: list[str] = []
    for c in cands:
        url = (getattr(c, "path_or_url", "") or "").strip()
        name = getattr(c, "source_name", "") or getattr(c, "kind", "")
        title = getattr(c, "title", "") or query
        if not getattr(c, "downloadable", True):
            tried.append(f"{name}: {title} — not downloadable "
                         f"({getattr(c, 'block_reason', '') or 'drm'})")
            continue
        if not url.lower().split("?")[0].endswith(
                (".mp3", ".wav", ".flac", ".ogg", ".m4a")):
            tried.append(f"{name}: {title} — no direct audio file "
                         f"(stream only, {url[:60]})")
            continue
        ext = os.path.splitext(url.split("?")[0])[1] or ".mp3"
        safe = "".join(ch if ch.isalnum() or ch in "._- " else "_"
                       for ch in title)[:60].strip() or "reference"
        raw = os.path.join(outdir, f"{safe}{ext}")
        try:
            _download_with_resume(url, raw)
        except Exception as exc:  # noqa: BLE001
            tried.append(f"{name}: {title} — download failed: {exc}")
            with contextlib.suppress(OSError):
                os.remove(raw)
            continue
        if os.path.getsize(raw) < 100_000:
            tried.append(f"{name}: {title} — file too small to be a track")
            with contextlib.suppress(OSError):
                os.remove(raw)
            continue
        wav = _decode_to_wav(raw, outdir)
        if wav is None:
            tried.append(f"{name}: {title} — ffmpeg could not decode it")
            continue
        return {"ok": True, "path": wav, "raw_path": raw,
                "title": title, "artist": getattr(c, "artist", "") or "",
                "source": name, "url": url, "tried": tried}
    return {"ok": False,
            "reason": f"no downloadable reference for {query!r}",
            "tried": tried}


def study_to_producer(study: dict[str, Any]) -> dict[str, Any]:
    """The study, in the shape BeatProducer composes FROM.

    Drum step lists replace the genre library's; the chord numerals
    become the progression (rendered in the flagship's own key);
    the swing replaces the genre's; the bass pocket decides the bass
    style; the sound tags decide the chord style; the arrangement
    energies decide where the mix lifts. Anything the study could
    not hear stays absent — the producer falls back to its genre
    library for that field, never to a guessed value."""
    if not study.get("ok"):
        return {}
    drums = study.get("drums") or {}
    conf = study.get("drum_confidence") or {}
    out: dict[str, Any] = {}
    if study.get("swing") is not None and study.get("swing_confidence", 0) >= 0.3:
        out["swing"] = float(study["swing"])
    for band, key in (("kick", "kick"), ("snare", "snare"),
                      ("hat", "hat_closed")):
        steps = drums.get(band) or []
        # a band the study could not isolate (pocket confidence low
        # — the mix was too dense) stays out: the producer falls
        # back to its genre library for that band, never to noise.
        if not steps or float(conf.get(band, 1.0)) < 0.25:
            continue
        if band in ("kick", "snare"):
            # hits only: a GHOST step (velocity < 60) is a step where
            # the band had some energy but no drum — handing it to
            # the producer would invent a kick that is not there.
            out[key] = [(int(s), int(v)) for s, v in steps if int(v) >= 60]
        else:
            # hats play 16ths: every step rides, the velocities ARE
            # the accent pattern.
            out[key] = [(int(s), int(v)) for s, v in steps]
    snare_steps = {s for s, _ in out.get("snare", [])}
    if 12 in snare_steps:
        out["clap"] = [(12, 90)]
    hat_steps = {s for s, _ in out.get("hat_closed", [])}
    if 14 in hat_steps:
        out["hat_open"] = [(14, 80)]
    prog = study.get("progression") or []
    if prog:
        out["chords"] = list(prog)
    bass = study.get("bass") or {}
    moves = float(bass.get("moves_within_bar", 0) or 0)
    notes = float(bass.get("notes_per_bar", 0) or 0)
    # root_match is recorded on the study but is NOT a decision
    # input: the low band's dominant pitch is often the kick's
    # fundamental, not the bass note, so a low root_match can mean
    # a tuned kick, not a walking bass.
    if moves >= 0.5 or notes >= 1.5:
        out["bass_style"] = "syncopated"
    else:
        out["bass_style"] = "root"
    tags = (study.get("sound") or {}).get("tags") or []
    if "sustained pads" in tags:
        out["chord_style"] = "pad"
    elif "bright" in tags:
        out["chord_style"] = "pluck"
    else:
        out["chord_style"] = "keys"
    arrangement = study.get("arrangement") or []
    if arrangement:
        out["arrangement"] = {a["name"]: a["energy"] for a in arrangement}
    return out
