"""Lyric video — the production-team pipeline.

Shared job context, lyric script, and quality tiers — the
handoff every department reads and writes.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any

from ...core.limits import register_cap

#: Quality tiers: (width, height, fps, crf).  ``standard`` is the
#: default for chat delivery — a full song renders in minutes, not
#: half an hour, and stays under the Telegram 50 MB send limit.
#: ``hd`` is the full 1080x1920/30fps render for when it matters.
QUALITY_TIERS: dict[str, tuple[int, int, float, int]] = {
    "draft": (540, 960, 15.0, 26),
    "standard": (720, 1280, 24.0, 23),
    "hd": (1080, 1920, 30.0, 20),
}

#: Telegram Bot API file limit (a value to opt into, not a hard cap).
TELEGRAM_MAX_BYTES = 50 * 1024 * 1024


# Registration only (slice 33): lyric_video_max_bytes() already
# reads this knob at call time; 0 (the default) = no QA size gate.
register_cap("NM_LYRIC_VIDEO_MAX_BYTES", 0, area="music",
             what="largest lyric video allowed past QA, bytes (0 = unlimited)")


def lyric_video_max_bytes() -> int:
    """QA size gate in bytes; 0 = unlimited (the default).

    Set ``NM_LYRIC_VIDEO_MAX_BYTES=52428800`` to gate at the Telegram
    Bot API limit (oversize then reworks to a lower tier instead of
    shipping a file the chat cannot receive).
    """
    raw = (os.environ.get("NM_LYRIC_VIDEO_MAX_BYTES") or "").strip()
    try:
        return max(0, int(float(raw))) if raw else 0
    except ValueError:
        return 0


@dataclass
class TimedWord:
    text: str
    start: float
    end: float


@dataclass
class LyricScript:
    """The lyrics, timed, with their provenance."""

    title: str
    artist: str
    lines: list[str] = field(default_factory=list)
    words: list[TimedWord] = field(default_factory=list)
    #: "lrclib-synced" | "estimated" | "written" | "written-estimated"
    timing: str = "estimated"
    source: str = ""
    language: str = ""
    written: bool = False

    @property
    def duration_hint(self) -> float:
        return max((w.end for w in self.words), default=0.0)


@dataclass
class JobContext:
    """Shared job context — every department reads and writes here."""

    title: str
    artist: str = ""
    audio_path: str = ""
    out: str = ""
    quality: str = "standard"
    language: str = ""
    lighting: str = "neon"
    typography: str = "karaoke"
    performer: bool = False
    fmt: str = "9:16"
    allow_write: bool = True
    #: Caller-supplied lyrics (plain lines or LRC).  When set, the
    #: lyrics department uses them verbatim — no fetch, no write —
    #: so a user can render their own words / a corrected text.
    lyrics_text: str = ""
    context: Any = None
    brain: Any = None
    #: Max QA rework attempts for this job (None = the pipeline
    #: default: ``NM_LYRIC_VIDEO_MAX_REWORK``, unlimited when unset).
    max_rework: int | None = None
    #: Normalise the audio to -16 LUFS (two-pass loudnorm) before
    #: rendering, and gate the finished video on the measured
    #: loudness (+/- 1 LUFS).  Off by default: a song's own level
    #: is the artist's, and normalising it is the caller's choice.
    loudnorm: bool = False
    timings: dict[str, float] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def note(self, text: str) -> None:
        self.notes.append(text)

    def time(self, dept: str, seconds: float) -> None:
        self.timings[dept] = round(seconds, 2)
