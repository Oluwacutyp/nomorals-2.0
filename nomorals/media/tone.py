"""The tone department — what sort of tone this song needs, and how it sings.

A song's tone is a decision, not a default. The draft carries a mood, an
energy arc, and lyrics; the tone department reads them and answers: soft /
raw / powerful / smooth — and then sets the voice and the per-note
expression (dynamics, breathiness, tension, vibrato) that make the vocal
actually sing in that tone.

Brain-directed first: the draft's mood, arc, lyrics and genre go to the
brain and it returns the tone + why. Deterministic fallback when no brain
is up: the energy arc decides — and raw is NEVER guessed (it comes only
from the brain or an explicit ask, because raw is a choice with teeth,
not a middle value).
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any

_log = logging.getLogger(__name__)

TONES = ("soft", "raw", "powerful", "smooth")

#: words that mark an intimate mood in the draft's own notes.
_INTIMATE_WORDS = (
    "intimate", "tender", "quiet", "whisper", "soft", "gentle", "lonely",
    "lullaby", "confession", "vulnerable", "fragile", "ache", "longing",
    "love", "heartbreak", "goodbye", "midnight", "alone",
)

#: per-tone expression shape, applied per note and scaled by the note's
#: section energy (0.0 whisper → 1.0 full belt). dynamics is a gain
#: target around the Note default 0.8; breathiness/tension/vibrato are
#: the Note fields of the same name.
_TONE_SHAPE = {
    # loud, tense, wide vibrato — the chorus belts. The arc is WIDE
    # on purpose: the tone must be audible in the WAV, not just in
    # the code. The bank's velocity input drives loudness hard (a
    # 0.45 dynamics spread measured 2.33x RMS), but pitch and lyric
    # content pull the other way — a narrow arc (0.73 vs 0.83) came
    # out chorus-quieter-than-verse. A real label's chorus HITS:
    # the verse confesses low, the chorus belts high.
    "powerful": {"dyn_base": 0.55, "dyn_span": 0.60, "breath": 0.03,
                 "tension": 0.70, "vibrato": 1.20},
    # close, airy, straight tone — the verse confesses.
    "soft": {"dyn_base": 0.25, "dyn_span": 0.70, "breath": 0.40,
             "tension": 0.28, "vibrato": 0.75},
    # even, warm, controlled — the default when the song neither belts
    # nor whispers. Still a real arc: verse 0.62, chorus 0.90.
    "smooth": {"dyn_base": 0.30, "dyn_span": 0.80, "breath": 0.10,
               "tension": 0.45, "vibrato": 1.00},
    # ragged edge on purpose — tension high, dynamics uneven by design.
    "raw": {"dyn_base": 0.40, "dyn_span": 0.75, "breath": 0.15,
            "tension": 0.80, "vibrato": 0.90},
}


@dataclass
class ToneVerdict:
    """What the tone department decided, and why."""
    tone: str = "smooth"
    why: str = ""
    voice: str = ""          # DiffSinger bank name ("" = default bank)
    rvc_model: str = ""      # only when a timbre model is named
    source: str = "deterministic"  # "brain" | "deterministic" | "explicit"
    # per-section energy the verdict was decided from (for the manifest)
    peak_energy: float = 0.0
    verse_energy: float = 0.0


def _mood_text(draft: Any) -> str:
    parts = [
        getattr(draft, "about", "") or "",
        getattr(draft, "energy_arc", "") or "",
        getattr(draft, "performance_notes", "") or "",
        getattr(draft, "style", "") or "",
    ]
    return " ".join(p for p in parts if p)


def _energies(draft: Any) -> tuple[float, float, float]:
    """(peak, verse-low, chorus) section energies from the draft."""
    secs = list(getattr(draft, "sections", []) or [])
    if not secs:
        return 0.5, 0.5, 0.5
    ens = [float(getattr(s, "energy", 0.5) or 0.5) for s in secs]
    verses = [float(getattr(s, "energy", 0.5) or 0.5) for s in secs
              if "verse" in (getattr(s, "name", "") or "").lower()]
    chorus = [float(getattr(s, "energy", 0.5) or 0.5) for s in secs
              if "chorus" in (getattr(s, "name", "") or "").lower()]
    return (max(ens), min(verses) if verses else min(ens),
            max(chorus) if chorus else max(ens))


def _deterministic_tone(draft: Any) -> ToneVerdict:
    """The energy arc decides. Raw is never guessed here."""
    peak, verse_low, _chorus = _energies(draft)
    mood = _mood_text(draft).lower()
    intimate = any(w in mood for w in _INTIMATE_WORDS)
    if peak >= 0.8:
        return ToneVerdict(
            tone="powerful",
            why=(f"energy arc peaks at {peak:.2f} — the chorus belts, "
                 "so the vocal belts with it"),
            source="deterministic", peak_energy=peak, verse_energy=verse_low)
    if verse_low <= 0.35 and intimate:
        hit = next((w for w in _INTIMATE_WORDS if w in mood), "intimate")
        return ToneVerdict(
            tone="soft",
            why=(f"verses sit at {verse_low:.2f} and the draft reads "
                 f"'{hit}' — the vocal stays close and airy"),
            source="deterministic", peak_energy=peak, verse_energy=verse_low)
    return ToneVerdict(
        tone="smooth",
        why=(f"energy arc {verse_low:.2f}–{peak:.2f} neither belts nor "
             "whispers — the vocal stays even and warm"),
        source="deterministic", peak_energy=peak, verse_energy=verse_low)


_TONE_PROMPT = """You are the tone department of a record label. A song draft
is in front of you — decide what sort of tone it needs to be sung in.

Style: {style}
About: {about}
Energy arc: {arc}
Performance notes: {notes}
Section energies: {energies}
Sample lyrics: {lyrics}

Answer with ONLY valid JSON (no markdown, no commentary):
{{"tone": "soft|raw|powerful|smooth", "why": "one sentence, naming what in the draft decides it", "voice": "bank or voice name if one fits, else empty string"}}

Tone guide: soft = close, intimate, airy (confession, lullaby, heartbreak).
raw = ragged edge, unpolished on purpose (defiance, grit, street truth).
powerful = full belt, high tension (anthem, triumph, release). smooth = even,
warm, controlled (groove, romance, cruising).
Pick raw only when the draft earns it — never as a safe middle.
"""


def _brain_tone(draft: Any, context: Any) -> ToneVerdict | None:
    """Ask the brain. Returns None on any failure (caller falls back)."""
    try:
        from ..llm.base import Message, SamplingParams
        from ..llm.brain import brain_for
    except Exception as exc:  # noqa: BLE001 — brain import, fall back
        _log.info("tone: brain import unavailable: %s", exc)
        return None
    try:
        secs = list(getattr(draft, "sections", []) or [])
        energies = ", ".join(
            f"{getattr(s, 'name', '?')}:{float(getattr(s, 'energy', 0.5) or 0.5):.2f}"
            for s in secs)
        sample = []
        for s in secs[:3]:
            for ln in (getattr(s, "lines", []) or [])[:2]:
                sample.append(getattr(ln, "text", "") or "")
        prompt = _TONE_PROMPT.format(
            style=getattr(draft, "style", "") or "",
            about=getattr(draft, "about", "") or "",
            arc=getattr(draft, "energy_arc", "") or "",
            notes=getattr(draft, "performance_notes", "") or "",
            energies=energies or "n/a",
            lyrics=" / ".join(sample) or "n/a")
        resp = brain_for(context).chat(
            [Message.user(prompt)],
            SamplingParams(temperature=0.4, max_tokens=256),
            task_kind="creative")
        text = (getattr(resp, "text", "") or "").strip()
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end <= start:
            return None
        data = json.loads(text[start:end + 1])
        tone = str(data.get("tone", "") or "").strip().lower()
        if tone not in TONES:
            return None
        peak, verse_low, _ = _energies(draft)
        return ToneVerdict(
            tone=tone,
            why=str(data.get("why", "") or "").strip() or "brain's call",
            voice=str(data.get("voice", "") or "").strip(),
            source="brain", peak_energy=peak, verse_energy=verse_low)
    except Exception as exc:  # noqa: BLE001 — any brain failure falls back
        _log.info("tone: brain verdict failed, falling back: %s", exc)
        return None


def pick_voicebank(preferred: str = "", *, svs_dir: str = "") -> str:
    """The DiffSinger bank to sing with: preferred name, else the default
    bank in ~/.nomorals/svs/ (a dir with dsdict.yaml or dsconfig.yaml).
    ``svs_dir`` overrides the bank root (the label voice resolver
    passes its own root through — it used to land in ``preferred``,
    where a directory path matched no bank name and silently fell
    back to the default root). Returns "" when no bank is
    installed — the caller refuses honestly.
    """
    import os

    from ..voice.singing import SVS_DIR
    try:
        base = svs_dir or SVS_DIR()
    except Exception:  # noqa: BLE001
        return ""
    try:
        names = sorted(n for n in os.listdir(base)
                       if os.path.isdir(os.path.join(base, n)))
    except OSError:
        return ""
    if not names:
        return ""
    if preferred:
        for n in names:
            if n.lower() == preferred.lower():
                return n
    for n in names:
        d = os.path.join(base, n)
        if (os.path.exists(os.path.join(d, "dsdict.yaml"))
                or os.path.exists(os.path.join(d, "dsconfig.yaml"))):
            return n
    return names[0]


def decide_tone(draft: Any, *, context: Any = None,
                explicit_tone: str = "") -> ToneVerdict:
    """Decide the tone for a draft.

    Explicit ask wins (raw comes only from here or the brain, never
    guessed). Then the brain. Then the deterministic energy-arc rule.
    The verdict always names its source, so the manifest can say how
    the tone was decided.
    """
    explicit = (explicit_tone or "").strip().lower()
    if explicit:
        if explicit not in TONES:
            raise ValueError(f"unknown tone {explicit!r} — {TONES}")
        peak, verse_low, _ = _energies(draft)
        return ToneVerdict(
            tone=explicit, why="explicitly asked for this tone",
            source="explicit", peak_energy=peak, verse_energy=verse_low)
    if context is not None:
        verdict = _brain_tone(draft, context)
        if verdict is not None:
            verdict.voice = verdict.voice or pick_voicebank()
            return verdict
    verdict = _deterministic_tone(draft)
    verdict.voice = pick_voicebank()
    return verdict


def apply_tone(notes: list[Any], verdict: ToneVerdict,
               energies: list[float] | None = None) -> list[Any]:
    """Set per-note expression from the tone verdict.

    ``energies`` is the section energy per note (parallel to ``notes``);
    without it every note is treated as mid-energy. Returns NEW notes —
    the input is untouched. The tone's shape scales with the section's
    energy, so a powerful chorus belts harder than a powerful verse.
    """
    from ..voice.singing import Note
    shape = _TONE_SHAPE.get(verdict.tone, _TONE_SHAPE["smooth"])
    out: list[Any] = []
    for i, n in enumerate(notes):
        e = float((energies or [0.5])[i]) if energies and i < len(energies) else 0.5
        e = max(0.0, min(1.0, e))
        dyn = shape["dyn_base"] + shape["dyn_span"] * e
        if verdict.tone == "raw":
            # ragged on purpose: alternate notes push and pull
            dyn += 0.06 if i % 2 == 0 else -0.06
        out.append(Note(
            midi=int(getattr(n, "midi", 60)),
            duration_s=float(getattr(n, "duration_s", 0.4)),
            lyric=str(getattr(n, "lyric", "") or ""),
            dynamics=max(0.05, min(1.0, dyn)),
            breathiness=max(0.0, min(1.0, shape["breath"]
                                     * (1.2 - 0.4 * e))),
            tension=max(0.0, min(1.0, shape["tension"])),
            vibrato=max(0.0, shape["vibrato"] * (0.9 + 0.2 * e)),
        ))
    return out


def tone_line(verdict: ToneVerdict) -> str:
    """One line for the reply / manifest."""
    src = {"brain": "the brain heard the draft",
           "deterministic": "energy arc decided (no brain up)",
           "explicit": "asked for directly"}[verdict.source]
    voice = f" · voice: {verdict.voice}" if verdict.voice else ""
    return f"🎙 tone: {verdict.tone} — {verdict.why} ({src}{voice})"
