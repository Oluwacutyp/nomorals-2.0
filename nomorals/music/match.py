"""YouTube match scoring — the spotDL heart of the downloader.

Given a :class:`~nomorals.music.track.Track` (usually from Spotify
metadata) and a YouTube search candidate, score how likely the
candidate *is* that track.  The downloader only fetches a candidate
above the accept threshold, and records the score on the receipt so a
wrong file is diagnosable instead of silent.

Signals, in order of weight:

* title similarity (difflib over normalized titles, artist stripped)
* artist present in the candidate title or channel
* duration closeness (a 40-second clip is not the 4-minute song)
* official-channel / topic-channel bonus
* penalties: live, remix, cover, lyric-only, "slowed/reverb" edit
  words — unless the request itself asked for that variant

Pure functions: no network, no yt-dlp, fully unit-testable.
"""

from __future__ import annotations

import difflib
import re
from typing import Any

from .track import Track, normalize_text

__all__ = [
    "ACCEPT_SCORE", "score_candidate", "best_match", "MatchResult",
    "EDIT_WORDS",
]

#: A candidate at or above this score is the track (unless a better one
#: exists); below it the downloader refuses rather than fetching junk.
ACCEPT_SCORE = 0.62

#: Words that mark an edit/version of a song rather than the song itself.
EDIT_WORDS = (
    "slowed", "reverb", "nightcore", "sped up", "spedup", "speed up",
    "8d", "remix", "cover", "lyrics", "lyric video", "karaoke",
    "instrumental", "acoustic", "live", "remastered", "edit", "flip",
    "mashup", "bootleg", "daycore", "vaporwave",
)

_OFFICIAL_HINTS = ("official", "topic", "vevo", "records", "music")


#: Filler phrases YouTube appends to titles — not part of the song.
_TITLE_FILLER = (
    "official music video", "official video", "official audio",
    "music video", "lyric video", "official lyric video",
    "official", "audio", "video",
)


def _title_core(title: str, artist: str) -> str:
    """The title with the artist, bracketed tags and YouTube filler stripped."""
    text = normalize_text(title)
    if artist:
        text = text.replace(normalize_text(artist), " ")
    text = re.sub(r"\([^)]*\)", " ", text)
    text = re.sub(r"\[[^\]]*\]", " ", text)
    for filler in _TITLE_FILLER:
        text = text.replace(filler, " ")
    return re.sub(r"\s+", " ", text).strip()


def _similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return difflib.SequenceMatcher(None, a, b).ratio()


class MatchResult:
    """One scored candidate."""

    def __init__(self, candidate: dict[str, Any], score: float,
                 reasons: list[str]) -> None:
        self.candidate = candidate
        self.score = score
        self.reasons = reasons

    @property
    def accepted(self) -> bool:
        return self.score >= ACCEPT_SCORE

    def describe(self) -> str:
        title = self.candidate.get("title", "?")
        return (f"{self.score:.2f} {title} "
                f"({'; '.join(self.reasons) if self.reasons else 'no signal'})")


def score_candidate(track: Track, candidate: dict[str, Any],
                    *, want_variant: str = "") -> MatchResult:
    """Score one YouTube candidate against ``track`` (0.0–1.0)."""
    reasons: list[str] = []
    cand_title = str(candidate.get("title") or "")
    channel = str(candidate.get("uploader") or candidate.get("channel") or "")
    duration = float(candidate.get("duration") or 0)

    title_n = _title_core(cand_title, track.artist)
    want_n = _title_core(track.title, track.artist)
    title_sim = _similarity(title_n, want_n)
    score = 0.55 * title_sim
    reasons.append(f"title {title_sim:.2f}")

    artist_n = normalize_text(track.artist)
    hay = normalize_text(cand_title) + " " + normalize_text(channel)
    if artist_n and artist_n in hay:
        score += 0.20
        reasons.append("artist present")
    elif artist_n:
        reasons.append("artist absent")

    if track.has_duration and duration > 0:
        diff = abs(duration - track.duration_s)
        rel = diff / max(track.duration_s, 1.0)
        if rel <= 0.05:
            score += 0.15
            reasons.append("duration exact")
        elif rel <= 0.15:
            score += 0.08
            reasons.append("duration close")
        elif rel <= 0.35:
            reasons.append("duration off")
        else:
            score -= 0.15
            reasons.append(f"duration far ({duration:.0f}s vs "
                           f"{track.duration_s:.0f}s)")
    channel_n = normalize_text(channel)
    if any(h in channel_n for h in _OFFICIAL_HINTS):
        score += 0.05
        reasons.append("official channel")

    low_title = normalize_text(cand_title)
    want_variant_n = normalize_text(want_variant)
    for word in EDIT_WORDS:
        if word in low_title and word != want_variant_n:
            if word in ("live", "remix", "cover", "karaoke"):
                score -= 0.12
                reasons.append(f"penalty: {word}")
            else:
                score -= 0.06
                reasons.append(f"edit word: {word}")
    if "lyric" in low_title and "lyric video" not in low_title:
        score -= 0.04
        reasons.append("lyric-only upload")
    return MatchResult(candidate, max(0.0, min(1.0, score)), reasons)


def best_match(track: Track, candidates: list[dict[str, Any]],
               *, want_variant: str = "") -> MatchResult | None:
    """The best-scoring candidate, or None when there are no candidates.

    Callers check ``.accepted`` before downloading — a best match
    below the threshold is a refusal, not a download.
    """
    scored = [score_candidate(track, c, want_variant=want_variant)
              for c in (candidates or [])]
    if not scored:
        return None
    scored.sort(key=lambda r: r.score, reverse=True)
    return scored[0]
