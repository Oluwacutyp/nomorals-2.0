"""Ears on the finished audio — the label's listen-back, v1.

The draft critique reads lyrics and note lists; it never hears audio.
This module hears the render: it reads the finished WAVs (stdlib
``wave`` + ``array`` only, no new deps) and measures what a label
engineer would check before a track ships:

- vocal presence per sung section (is the vocal actually there, or
  did the render go silent?),
- vocal on-beat (do the vocal onsets land on the song's beat grid, or
  does the voice drift against the drums?),
- clipping (any sample at full scale in the finished mix?),
- vocal-vs-beat balance (does the chorus vocal sit above the bed, or
  does the beat bury it?).

Every finding carries its number. A failure sends the track back to
the department that owns the fault — never a silent pass. The caller
owns the send-back loop (max 2 send-backs, then an honest refusal
naming the measurement).
"""

from __future__ import annotations

import math
import wave
from array import array
from dataclasses import dataclass, field
from typing import Any

__all__ = ["Finding", "ListenBackResult", "listen_back",
           "send_back_target", "send_back_targets"]


@dataclass
class Finding:
    """One measured axis: pass/fail plus the number that decided it."""
    axis: str            # presence | on_beat | clipping | balance
    ok: bool
    value: float = 0.0   # the deciding number (RMS ratio, median ms, count…)
    detail: str = ""     # plain words with the numbers in them
    section: str = ""    # which section this finding is about ("" = whole track)


@dataclass
class ListenBackResult:
    ok: bool
    findings: list[Finding] = field(default_factory=list)
    # the department the failure belongs to: vocal | beat | mix | song
    send_back: str = ""

    def summary(self) -> str:
        lines = []
        for f in self.findings:
            mark = "✅" if f.ok else "❌"
            where = f" [{f.section}]" if f.section else ""
            lines.append(f"{mark} {f.axis}{where}: {f.detail}")
        return "\n".join(lines)


# ── wav reading (stdlib) ────────────────────────────────────────────────

def _read_wav_mono(path: str) -> tuple[int, array]:
    """WAV → (sample_rate, mono int16 samples). Stereo is averaged."""
    with wave.open(path, "rb") as w:
        nch = w.getnchannels()
        sw = w.getsampwidth()
        sr = w.getframerate()
        frames = w.readframes(w.getnframes())
    if sw == 2:
        raw = array("h")
        raw.frombytes(frames)
    elif sw == 1:
        raw = array("h", [(b - 128) * 256 for b in frames])
    elif sw == 4:
        tmp = array("i")
        tmp.frombytes(frames)
        raw = array("h", [max(-32768, min(32767, v // 65536))
                          for v in tmp])
    else:
        raise ValueError(f"unsupported sample width {sw} in {path}")
    if nch == 2:
        mono = array("h", [(raw[i] + raw[i + 1]) // 2
                           for i in range(0, len(raw) - 1, 2)])
        return sr, mono
    return sr, raw


def _win_rms(samples: array, sr: int, win_s: float = 0.05) -> list[float]:
    """RMS per window (stdlib sum — C-speed over array slices)."""
    win = max(1, int(sr * win_s))
    out: list[float] = []
    for i in range(0, len(samples), win):
        seg = samples[i:i + win]
        if not seg:
            break
        out.append(math.sqrt(sum(v * v for v in seg) / len(seg)))
    return out


def _section_rms(samples: array, sr: int, start_s: float,
                 end_s: float) -> float:
    a = max(0, int(start_s * sr))
    b = min(len(samples), int(end_s * sr))
    if b <= a:
        return 0.0
    seg = samples[a:b]
    return math.sqrt(sum(v * v for v in seg) / len(seg))


# ── the four axes ───────────────────────────────────────────────────────

def _check_presence(vocal: array, sr: int,
                    sections: list[dict[str, Any]]) -> list[Finding]:
    """Vocal RMS per sung section vs the silence floor."""
    wins = _win_rms(vocal, sr, 0.05)
    if not wins:
        return [Finding("presence", False, 0.0,
                        "vocal stem is empty — nothing to hear")]
    ordered = sorted(wins)
    floor = ordered[max(0, int(len(ordered) * 0.05))]
    out: list[Finding] = []
    for sec in sections:
        rms = _section_rms(vocal, sr, sec["start_s"], sec["end_s"])
        threshold = max(floor * 4.0, 80.0)
        ok = rms > threshold
        out.append(Finding(
            "presence", ok, rms,
            (f"vocal RMS {rms:.0f} vs silence floor {floor:.0f} "
             f"(needs > {threshold:.0f})"),
            section=sec["name"]))
    return out


def _refine_onset(wins: list[float], i: int, win_s: float = 0.02) -> float:
    """Refine a threshold-crossing onset to the attack's midpoint.

    A threshold crossing lags the true attack: the RMS must climb to
    1.8x the median, and a long note's portamento glide smears the
    climb over ~100 ms. The attack's midpoint — halfway between the
    local trough before the crossing and the local peak after it —
    is where the note actually starts, and it is what the beat grid
    should be judged against. Linearly interpolated between windows.
    """
    lo = max(0, i - 5)
    trough = min(wins[lo:i]) if i > lo else wins[max(0, i - 1)]
    trough_idx = lo + wins[lo:i].index(trough) if i > lo else max(0, i - 1)
    peak = max(wins[i:i + 5]) if i + 5 <= len(wins) else max(wins[i:])
    level = trough + 0.5 * (peak - trough)
    j = i
    while j > trough_idx and wins[j - 1] >= level:
        j -= 1
    if j <= trough_idx or wins[j] == wins[j - 1]:
        return j * win_s
    frac = (level - wins[j - 1]) / (wins[j] - wins[j - 1])
    return (j - 1 + frac) * win_s


def _onsets(vocal: array, sr: int) -> list[float]:
    """Syllable-ish onsets: rising edges of the 20 ms RMS envelope,
    refined to each attack's midpoint (see _refine_onset)."""
    wins = _win_rms(vocal, sr, 0.02)
    if len(wins) < 5:
        return []
    ordered = sorted(wins)
    floor = ordered[max(0, int(len(ordered) * 0.1))]
    med = ordered[len(ordered) // 2]
    thresh = max(med * 1.8, floor * 4.0, 60.0)
    refractory = max(1, int(0.08 / 0.02))
    out: list[float] = []
    last = -refractory
    # a note starting at 0.0 has no rising edge to catch — it is an
    # onset if the first window is already loud.
    if wins[0] > thresh:
        out.append(0.0)
        last = 0
    for i in range(1, len(wins)):
        if (wins[i] > thresh and wins[i - 1] <= thresh
                and i - last >= refractory):
            out.append(_refine_onset(wins, i))
            last = i
    return out


def _check_on_beat(vocal: array, sr: int, tempo_bpm: float,
                   sections: list[dict[str, Any]],
                   note_spans: list[tuple[float, float]] | None = None
                   ) -> Finding:
    """Vocal on-beat: do the sung notes attack where the score says?

    With the written note spans, each note is measured against
    ITSELF: the first window where the RMS reaches half that note's
    own peak, minus the written start. Per-note normalization is
    what makes this work — a global energy threshold cannot time a
    legato vocal (its onsets scatter ±150 ms around the written
    starts, because a sung syllable's attack is a phoneme change,
    not an energy jump; the earlier global-threshold check failed a
    good render at median 124 ms). Without written spans, the
    8th-note lattice from beat 0 is the fallback.
    """
    tempo = max(40.0, min(220.0, float(tempo_bpm or 100)))
    eighth = 60.0 / tempo / 2.0
    tol = min(0.12, 0.30 * eighth)
    if note_spans:
        wins = _win_rms(vocal, sr, 0.02)
        if not wins:
            return Finding("on_beat", False, 0.0, "vocal stem is empty")
        ordered = sorted(wins)
        floor = ordered[max(0, int(len(ordered) * 0.1))]
        lags: list[float] = []
        for a, b in note_spans:
            ia = max(0, int(a / 0.02))
            ib = min(len(wins), max(ia + 1, int(b / 0.02)))
            span = wins[ia:ib]
            if not span:
                continue
            peak = max(span)
            if peak < max(floor * 4.0, 60.0):
                continue  # silent note — presence already covers it
            level = 0.5 * peak
            j = ia
            while j < ib and wins[j] < level:
                j += 1
            if j >= ib:
                attack = ib * 0.02
            elif j == ia or wins[j] == wins[j - 1]:
                attack = j * 0.02
            else:
                frac = (level - wins[j - 1]) / (wins[j] - wins[j - 1])
                attack = (j - 1 + frac) * 0.02
            lags.append(attack - a)
        if len(lags) < 4:
            return Finding("on_beat", False, 0.0,
                           f"only {len(lags)} sung notes measurable — "
                           "too few to judge the grid")
        dists = sorted(abs(lag) for lag in lags)
        median = dists[len(dists) // 2]
        within = sum(1 for d in dists if d <= tol)
        frac = within / len(dists)
        ok = frac >= 0.70 and median <= tol
        return Finding(
            "on_beat", ok, median,
            (f"{within}/{len(dists)} note attacks within "
             f"{tol * 1000:.0f} ms of their written starts "
             f"(median {median * 1000:.0f} ms, tempo {tempo:.0f} BPM)"))
    onsets = [t for t in _onsets(vocal, sr)
              if any(sec["start_s"] - 0.05 <= t <= sec["end_s"] + 0.05
                     for sec in sections)]
    if len(onsets) < 4:
        return Finding("on_beat", False, 0.0,
                       f"only {len(onsets)} vocal onsets found — "
                       "too few to judge the grid")
    dists = sorted(abs(t - round(t / eighth) * eighth) for t in onsets)
    median = dists[len(dists) // 2]
    within = sum(1 for d in dists if d <= tol)
    frac = within / len(dists)
    ok = frac >= 0.70 and median <= tol
    return Finding(
        "on_beat", ok, median,
        (f"{within}/{len(onsets)} onsets within {tol * 1000:.0f} ms of "
         f"the 8th-note grid (median {median * 1000:.0f} ms, "
         f"tempo {tempo:.0f} BPM)"))


def _check_clipping(mixed: array) -> Finding:
    clipped = sum(1 for v in mixed if v >= 32767 or v <= -32768)
    return Finding(
        "clipping", clipped == 0, float(clipped),
        (f"{clipped} samples at full scale" if clipped else
         "zero samples at full scale"))


def _check_balance(mixed: array, sr_m: int, bed: array, sr_b: int,
                   sections: list[dict[str, Any]],
                   vocal: array | None = None, sr_v: int = 0) -> list[Finding]:
    """Chorus: does the vocal sit above the bed in the finished mix?

    Compares the VOCAL stem against the bed alone over the same
    chorus spans — that is what "sits above the bed" means. (An
    earlier shape compared the mix against the bed, but the mixer's
    fixed 0.7/0.7 gains make the mix quieter than the bed alone
    whenever the vocal is quieter than the bed — the comparison
    measured the gains, not the balance.)

    Each stem is sliced at its OWN sample rate: the bed renders at
    22050 Hz while the vocal renders at 44100 Hz, and slicing one
    at the other's rate halves or doubles every window.
    """
    chorus = [s for s in sections
              if "chorus" in (s.get("name", "") or "").lower()]
    spans = chorus or sections
    out: list[Finding] = []
    for sec in spans:
        bed_rms = _section_rms(bed, sr_b, sec["start_s"], sec["end_s"])
        if bed_rms <= 0:
            out.append(Finding("balance", False, 0.0,
                               "bed is silent in this span — nothing "
                               "to balance against", section=sec["name"]))
            continue
        if vocal is None:
            mix_rms = _section_rms(mixed, sr_m, sec["start_s"], sec["end_s"])
            ratio = mix_rms / bed_rms
            ok = ratio >= 1.10
            out.append(Finding(
                "balance", ok, ratio,
                (f"mix RMS {mix_rms:.0f} vs bed RMS {bed_rms:.0f} "
                 f"(ratio {ratio:.2f}, needs ≥ 1.10)"),
                section=sec["name"]))
            continue
        voc_rms = _section_rms(vocal, sr_v, sec["start_s"], sec["end_s"])
        ratio = voc_rms / bed_rms
        ok = ratio >= 0.9
        out.append(Finding(
            "balance", ok, ratio,
            (f"vocal RMS {voc_rms:.0f} vs bed RMS {bed_rms:.0f} "
             f"(ratio {ratio:.2f}, needs ≥ 0.90 — the vocal must sit "
             f"at least nearly as loud as the bed in the chorus)"),
            section=sec["name"]))
    return out


# ── entry ───────────────────────────────────────────────────────────────

def listen_back(mixed_path: str, vocal_path: str = "",
                bed_path: str = "", tempo_bpm: float = 100.0,
                sections: list[dict[str, Any]] | None = None,
                note_spans: list[tuple[float, float]] | None = None
                ) -> ListenBackResult:
    """Listen to the finished track and judge it. Never raises for a
    bad render — a bad render is a failed finding, not an exception.

    ``sections`` is [{name, start_s, end_s}] — the sung sections with
    their times in the render (beat 0 = 0 s). The vocal stem is
    measured for presence/on-beat; the mix is measured for clipping
    and balance against the bed. ``note_spans`` ([(start_s, end_s)],
    when the caller has the score) is what on-beat is judged
    against; without it the 8th-note lattice is the fallback.
    """
    sections = sections or []
    findings: list[Finding] = []
    try:
        sr_m, mixed = _read_wav_mono(mixed_path)
    except Exception as exc:  # noqa: BLE001 — unreadable mix fails loudly
        return ListenBackResult(
            ok=False,
            findings=[Finding("presence", False, 0.0,
                              f"finished mix unreadable: {exc}")],
            send_back="mix")
    findings.append(_check_clipping(mixed))

    vocal = None
    sr_v = 0
    if vocal_path:
        try:
            sr_v, vocal = _read_wav_mono(vocal_path)
        except Exception as exc:  # noqa: BLE001 — missing stem fails
            findings.append(Finding(
                "presence", False, 0.0,
                f"vocal stem unreadable: {exc}"))
    if vocal is not None and sections:
        # each stem at its OWN rate: the bed renders at 22050 Hz
        # while the vocal renders at 44100 Hz — slicing the vocal
        # at the mix's rate doubles every time (a 2x timing bug
        # that once passed a failing vocal by luck).
        findings.extend(_check_presence(vocal, sr_v, sections))
        findings.append(_check_on_beat(vocal, sr_v, tempo_bpm, sections,
                                       note_spans))
    elif not sections:
        findings.append(Finding(
            "presence", False, 0.0,
            "no sung sections given — cannot judge presence/on-beat"))

    if bed_path and sections:
        try:
            sr_b, bed = _read_wav_mono(bed_path)
            findings.extend(_check_balance(mixed, sr_m, bed, sr_b,
                                           sections, vocal, sr_v))
        except Exception as exc:  # noqa: BLE001 — missing bed fails
            findings.append(Finding(
                "balance", False, 0.0, f"bed unreadable: {exc}"))

    ok = all(f.ok for f in findings) and bool(findings)
    return ListenBackResult(ok=ok, findings=findings,
                            send_back=send_back_target(findings) if not ok else "")


def send_back_target(findings: list[Finding]) -> str:
    """Which department owns the failure (first by priority).

    Vocal presence/on-beat → the vocal (re-sing; if the stem is fine
    but the mix buries it, the balance finding says beat). Clipping →
    the mix. Balance → the beat (re-produce: sparser groove, lower
    bed). Nothing failed → "".
    """
    axes = {f.axis for f in findings if not f.ok}
    if "presence" in axes or "on_beat" in axes:
        return "vocal"
    if "balance" in axes:
        return "beat"
    if "clipping" in axes:
        return "mix"
    return ""


def send_back_targets(findings: list[Finding]) -> list[str]:
    """Every department that owns a failure, in priority order —
    the send-back loop works through these and never repeats one."""
    axes = {f.axis for f in findings if not f.ok}
    out: list[str] = []
    if "presence" in axes or "on_beat" in axes:
        out.append("vocal")
    if "balance" in axes:
        out.append("beat")
    if "clipping" in axes:
        out.append("mix")
    return out
