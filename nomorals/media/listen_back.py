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
  does the beat bury it?),
- the BEAT itself (slice 2): section lift (does the chorus actually
  lift above the verse on the bed?) and groove (is the bed a
  programmed groove — dense with drum hits — or a flat drone?). A
  bed with no lift and no groove fails to the beat department, the
  way a flat vocal fails to the vocal department.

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
    ITSELF: the first window where the RMS rises above the
    background (three times the silence floor), minus the written
    start. The attack is the note's ONSET — the moment its sound
    begins — not the half-peak of its vowel's body: a sung syllable
    starts with a consonant (near-silent) and the vowel opens
    100–250 ms later, so a half-peak threshold read every
    consonant-initial note late by the consonant's duration
    (measured on the slice-3 flagship: half-peak median +24 ms
    with a 150–260 ms late tail, while the true onset median is
    −7 ms). Per-note normalization is what makes this work — a
    global energy threshold cannot time a legato vocal (its onsets
    scatter ±150 ms around the written starts, because a sung
    syllable's attack is a phoneme change, not an energy jump; the
    earlier global-threshold check failed a good render at median
    124 ms). Without written spans, the 8th-note lattice from beat
    0 is the fallback.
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
        # the onset level: above the background, below any sung
        # note's body (the silent-note guard below keeps the peak
        # above 4x the floor, so this level is always crossable).
        level = max(floor * 3.0, 60.0)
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


def _check_section_lift(bed: array, sr_b: int,
                        sections: list[dict[str, Any]]) -> Finding | None:
    """Does the chorus actually lift above the verse — on the BED?

    A produced beat builds: the chorus is louder than the verse by
    arrangement (more layers, higher gain). A flat drone measures the
    same in every section. The slice-1 bed measured 1.07; the bar is
    1.15. No verse or no chorus in the spans → no finding (the axis
    only judges an arrangement that has both).
    """
    verse = [s for s in sections
             if "verse" in (s.get("name", "") or "").lower()]
    chorus = [s for s in sections
              if "chorus" in (s.get("name", "") or "").lower()]
    if not verse or not chorus:
        return None
    v_rms = max((_section_rms(bed, sr_b, s["start_s"], s["end_s"])
                 for s in verse), default=0.0)
    c_rms = max((_section_rms(bed, sr_b, s["start_s"], s["end_s"])
                 for s in chorus), default=0.0)
    if v_rms <= 0:
        return Finding("section_lift", False, 0.0,
                       "bed is silent in the verse — nothing to lift from")
    ratio = c_rms / v_rms
    ok = ratio >= 1.15
    return Finding(
        "section_lift", ok, ratio,
        (f"bed RMS chorus {c_rms:.0f} vs verse {v_rms:.0f} "
         f"(ratio {ratio:.2f}, needs ≥ 1.15 — the chorus must lift)"))


def _onsets_hf(samples: array, sr: int) -> list[float]:
    """Drum onsets: peaks of the HIGH-FREQUENCY flux.

    The full-band RMS envelope (``_onsets``) was built for vocals —
    on a produced bed the pad and bass hold the envelope up, so only
    the loudest kicks cross its threshold and the hats never count
    (a 160-hit groove measured 23 onsets). Drums live in the
    transients: a first difference is a high-pass, and the pad
    (lowpassed at 900 Hz) and the bass (sines) almost vanish from it
    while every kick click, snare crack and hat tick stands out.

    The peaks are picked on the FLUX (the envelope's positive
    rises), not on threshold crossings: a loud dense chorus holds a
    crossing detector's envelope above its threshold, so it counts
    FEWER onsets in the chorus than in the quieter verse — the
    measurement then contradicts the plan (the chorus has MORE hits
    by construction). Flux peaks are countable in every section
    because the flux drops between hits even when the level stays
    high. A flat drone has no HF flux peaks at all.
    """
    if len(samples) < 5:
        return []
    diff = array("h", [0] * len(samples))
    for i in range(1, len(samples)):
        v = int(samples[i]) - int(samples[i - 1])
        diff[i] = max(-32768, min(32767, v))
    wins = _win_rms(diff, sr, 0.02)
    if len(wins) < 5:
        return []
    flux = [0.0] * len(wins)
    for i in range(1, len(wins)):
        flux[i] = max(0.0, wins[i] - wins[i - 1])
    peak = max(flux)
    if peak <= 0:
        return []
    ordered = sorted(flux)
    med = ordered[len(ordered) // 2]
    thresh = max(med * 3.0, peak * 0.15, 60.0)
    refractory = max(1, int(0.08 / 0.02))
    out: list[float] = []
    last = -refractory
    for i in range(1, len(wins) - 1):
        if (flux[i] > thresh and flux[i] >= flux[i - 1]
                and flux[i] >= flux[i + 1] and i - last >= refractory):
            out.append(i * 0.02)
            last = i
    return out


def _crest(samples: array, sr: int, a: float, b: float) -> float:
    """Peak / RMS of a span — how punchy it is.

    A bed with real drum transients (kick thump, hat tick) peaks far
    above its own RMS; a drone sits near its RMS the whole time.
    A pure sine has a crest of 1.41. Measured on the beds:
    slice-1 flagship chorus 4.62, beat-producer chorus 8.44.
    """
    lo = max(0, int(a * sr))
    hi = min(len(samples), int(b * sr))
    if hi - lo < 100:
        return 0.0
    seg = [abs(int(v)) for v in samples[lo:hi]]
    rms = math.sqrt(sum(v * v for v in seg) / len(seg))
    if rms <= 0:
        return 0.0
    return max(seg) / rms


def _check_groove(bed: array, sr_b: int,
                  sections: list[dict[str, Any]]) -> Finding | None:
    """Is the bed a programmed groove, or a flat drone?

    Two measures, both on the bed alone (the vocal never hides a
    flat bed):
    * flux onset density in the chorus — HF flux peaks per second.
      A flat drone has none (0/s). Bar: chorus >= 3.0/s.
    * crest factor in the chorus — peak / RMS. A drone's pad and
      bass hold the RMS up, so its crest stays low even when its
      hats tick; a produced beat's kicks and hats peak far above
      the bed's own RMS. Bar: chorus crest >= 6.0. Measured:
      slice-1 flagship bed 4.62 (its hats tick — density 5.16/s —
      but they are buried under the drone, so the groove fails),
      beat-producer bed 8.44 (density 5.90/s), flat drone ~1.4.

    An earlier shape compared the chorus density to the verse
    density (chorus must be denser). That measured the detector,
    not the arrangement: the verse is already hat-dense by design
    (16th hats), so a produced bed scored verse 5.64/s vs chorus
    5.90/s and failed the ratio while a flat bed scored 5.48 vs
    5.16 — the ratio separates nothing. Section change is the
    lift axis's job (chorus RMS vs verse RMS); the groove axis
    proves the drums are there and audible. No verse or no
    chorus → no finding.
    """
    verse = [s for s in sections
             if "verse" in (s.get("name", "") or "").lower()]
    chorus = [s for s in sections
              if "chorus" in (s.get("name", "") or "").lower()]
    if not verse or not chorus:
        return None
    all_onsets = _onsets_hf(bed, sr_b)
    if not all_onsets:
        return Finding("groove", False, 0.0,
                       "no drum onsets heard in the bed at all")
    def density(spans: list[dict[str, Any]]) -> float:
        total_s = sum(s["end_s"] - s["start_s"] for s in spans)
        if total_s <= 0:
            return 0.0
        hits = sum(1 for t in all_onsets
                   if any(s["start_s"] - 0.05 <= t <= s["end_s"] + 0.05
                          for s in spans))
        return hits / total_s
    c_den = density(chorus)
    c = chorus[0]
    crest = _crest(bed, sr_b, float(c["start_s"]), float(c["end_s"]))
    if c_den < 3.0:
        return Finding("groove", False, c_den,
                       f"bed onsets chorus {c_den:.2f}/s (needs >= 3.0/s "
                       f"— a flat bed is a drone, not a groove)")
    if crest < 6.0:
        return Finding("groove", False, crest,
                       f"bed crest chorus {crest:.2f} (needs >= 6.0 — "
                       f"the drums are buried under the bed; density "
                       f"{c_den:.2f}/s but no punch)")
    return Finding("groove", True, c_den,
                   f"bed onsets chorus {c_den:.2f}/s, crest {crest:.2f}")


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
            lift = _check_section_lift(bed, sr_b, sections)
            if lift is not None:
                findings.append(lift)
            groove = _check_groove(bed, sr_b, sections)
            if groove is not None:
                findings.append(groove)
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
    the mix. Balance, section lift, groove → the beat (re-produce:
    sparser groove, lower bed, or a beat that actually lifts).
    Nothing failed → "".
    """
    axes = {f.axis for f in findings if not f.ok}
    if "presence" in axes or "on_beat" in axes:
        return "vocal"
    if "balance" in axes or "section_lift" in axes or "groove" in axes:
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
    if "balance" in axes or "section_lift" in axes or "groove" in axes:
        out.append("beat")
    if "clipping" in axes:
        out.append("mix")
    return out
