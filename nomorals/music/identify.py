"""Identify a song from a voice note or a hum.

This is the music layer's front door to the recognition the system
already has — :mod:`nomorals.audio.songrecon`, the shared
"what is this audio?" pipeline:

1. **Devon's own fingerprint memory** — local match against her
   own productions and the indexed library.  Zero API, zero cost.
2. **Devon's melodic memory** — when no recording matches, the
   melody catalog answers the different question "is this that
   song": covers, re-performances and hummed voice notes get
   ranked *hypotheses*, never identifications.
3. **AudD** — the global commercial catalogue, only when the
   caller supplies a working connector.  Without one, the reply
   says so honestly instead of claiming a search that never
   happened.

Nothing here guesses.  An identification is only returned when a
stage actually matched; a hum only ever yields hypotheses; and
when nothing can name the track, the result says what was actually
heard (tempo, key, loudness) instead of shrugging.  The word
"confidence" never appears in user-facing copy — a local hit
reports its coherent-offset fraction, per the SongRecon rules.

Chat wiring (follow-up hook): reply to a voice note or audio
message with ``/identify`` — the handler downloads the message's
audio to a temp file and calls :func:`identify_audio`.  The
``/sham`` command already does the same job through SongRecon
directly; this module is the music-shaped result (a :class:`Track`
the play path can act on) for the new flow.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .track import Track

__all__ = ["Identification", "identify_audio", "identify_voice_note"]

#: Stages, in the order SongRecon runs them.
STAGES = ("local", "melodic", "external", "unmatched", "no_audio")


@dataclass
class Identification:
    """The structured answer to "what is this audio?"."""

    ok: bool
    stage: str
    text: str
    track: Track | None = None
    hypotheses: list[str] = field(default_factory=list)
    heard: str = ""
    reason: str = ""
    receipt: dict[str, Any] = field(default_factory=dict)

    @property
    def is_hypothesis_only(self) -> bool:
        """True when the melody matched but no recording did."""
        return self.stage == "melodic"

    def play_command(self) -> str:
        """``/play …`` for the identified track, or "" when unknown."""
        if self.track is None:
            return ""
        return f"/play {self.track.display}"


def _track_from(recognized: dict[str, Any]) -> Track | None:
    """Build the identified track, or None when nothing matched."""
    artist = (recognized.get("artist") or "").strip()
    title = (recognized.get("title") or "").strip()
    if not recognized.get("ok") or not title:
        return None
    receipt = recognized.get("receipt") or {}
    return Track(
        title=title, artist=artist,
        album=str(receipt.get("album") or ""),
        source="identify:" + str(recognized.get("stage") or ""),
        extra={"receipt": receipt,
               "stage": recognized.get("stage") or ""})


def _melodic_hypotheses(path: str) -> list[str]:
    """Structured hypotheses for a hummed/sung query.

    SongRecon's :func:`melodic_hypotheses` renders text; the
    catalog call underneath returns the ranked rows, which is
    what the music layer wants (so it can offer them as choices).
    Never raises — an empty list means "no hypothesis cleared".
    """
    try:
        from ..audio.melodic import match_melody_db
        res = match_melody_db(path)
    except Exception:  # noqa: BLE001 - hypotheses are best-effort
        return []
    if not isinstance(res, dict) or not res.get("ok"):
        return []
    out: list[str] = []
    for h in res.get("hypotheses") or []:
        if isinstance(h, dict):
            title = h.get("title") or ""
            artist = h.get("artist") or ""
            out.append(f"{title} — {artist}".strip(" —")
                       if title else str(h))
        else:
            out.append(str(h))
    return out


def identify_audio(path: str, *, audd: Any = None,
                   audd_unavailable: str = "") -> Identification:
    """Identify the song in the audio file at ``path``.

    ``path`` is a local audio file — a downloaded voice note
    (``.oga``/opus included; the fingerprint reader decodes via
    ffmpeg), a recorded song, or a hum.  ``audd`` is an AudD
    connector with a ``recognize(path)`` method; omit it and the
    external catalogue is simply not searched, honestly reported.

    Never raises and never guesses: ``ok`` is False with a reason
    when nothing matched, and a melodic stage returns hypotheses
    instead of a track.
    """
    from ..audio.songrecon import recognize

    result = recognize(path, audd=audd,
                       audd_unavailable=audd_unavailable)
    stage = str(result.get("stage") or "unmatched")
    text = str(result.get("text") or "")
    heard = ""
    try:
        from ..audio.fingerprint import describe_audio
        heard = describe_audio(path) if path else ""
    except Exception:  # noqa: BLE001 - "what I hear" is best-effort
        heard = ""
    if stage == "melodic":
        return Identification(
            ok=True, stage=stage, text=text,
            hypotheses=_melodic_hypotheses(str(path)),
            heard=heard, receipt=result.get("receipt") or {})
    if result.get("ok"):
        return Identification(
            ok=True, stage=stage, text=text,
            track=_track_from(result), heard=heard,
            receipt=result.get("receipt") or {})
    return Identification(
        ok=False, stage=stage, text=text, heard=heard,
        reason=str(result.get("reason") or "no match"),
        receipt=result.get("receipt") or {})


def identify_voice_note(path: str, *, audd: Any = None,
                        audd_unavailable: str = "") -> Identification:
    """Same as :func:`identify_audio`, for a voice-note file.

    Voice notes are the hum intake: a hummed, sung or covered
    query is matched by tune against the melody catalog when no
    recording matches.  The file is used as given — the caller
    owns downloading it from the chat and deleting it after.
    """
    return identify_audio(path, audd=audd,
                          audd_unavailable=audd_unavailable)
