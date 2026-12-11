"""YouTube match scoring — the spotDL heart of the downloader.

Given a :class:`~nomorals.music.track.Track` (usually from Spotify
metadata, or from the user's own words: artist + title) and a search
candidate, score how likely the candidate *is* that track.  The
downloader only fetches a candidate above the accept threshold, and
records the score on the receipt so a wrong file is diagnosable
instead of silent.

Matching is on ARTIST + TITLE together.  The track does NOT have to
be posted by the artist: a repost of the same studio track by a
random uploader is the same song, and scores like one.  What the
score trusts, in order of weight:

* title similarity (difflib over normalized titles, artist stripped)
* artist present in the candidate title or channel — checked on the
  plain text AND on the punctuation-stripped compact form, so
  "T.I. Blaze" and "TI Blaze" are the same artist
* duration closeness (a 40-second clip is not the 4-minute song)
* penalties: live, remix, cover, lyric-only, "slowed/reverb" edit
  words — unless the request itself asked for that variant

What the score does NOT trust:

* the uploader.  "Official channel" is never points — it is only a
  tiebreak between two candidates that scored the same, so an
  official upload can never outrank a strong title + artist +
  duration match from a repost.  And no penalty ever reads the
  uploader/channel name: a channel called "covers" posting the
  plain studio track is a repost, not a cover — only the title
  (and the audio's shape) can say cover/live/remix.

Below the threshold nothing is downloaded blindly: callers get the
whole ranked list (:func:`rank_candidates`) with the evidence for
each candidate (:meth:`MatchResult.evidence`) so the user can pick.

Pure functions: no network, no yt-dlp, fully unit-testable.
"""

from __future__ import annotations

import difflib
import re
from typing import Any

from .track import Track, normalize_text

__all__ = [
    "ACCEPT_SCORE", "score_candidate", "best_match", "rank_candidates",
    "MatchResult", "EDIT_WORDS",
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


def _compact(text: str) -> str:
    """``text`` with every non-alphanumeric stripped.

    "T.I. Blaze" -> "tiblaze"; "TI Blaze" -> "tiblaze".  Artist
    names (and titles) that differ only by dots, spaces, dashes or
    case compare equal in compact form.
    """
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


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


def _compact_title_core(title: str, artist: str) -> str:
    """The title core in compact form, artist stripped compactly.

    The plain core above misses an artist whose spelling differs
    only by punctuation ("T.I. Blaze" in the title, "TI Blaze" on
    the track): the phrase never matches, so the artist's name
    stays in the core and drags the similarity down.  Stripping
    the compact artist from the compact title fixes that without
    ever loosening what counts as the same title.
    """
    text = _title_core(title, "")
    compact = _compact(text)
    artist_c = _compact(artist)
    if artist_c and artist_c in compact:
        compact = compact.replace(artist_c, "", 1)
    return compact


def _similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return difflib.SequenceMatcher(None, a, b).ratio()


class MatchResult:
    """One scored candidate."""

    def __init__(self, candidate: dict[str, Any], score: float,
                 reasons: list[str], *, is_official: bool = False,
                 signals: dict[str, Any] | None = None) -> None:
        self.candidate = candidate
        self.score = score
        self.reasons = reasons
        #: True when the channel looks official — tiebreak only, never points.
        self.is_official = is_official
        #: The measured signals behind the score (see :meth:`evidence`).
        self.signals = dict(signals or {})

    @property
    def accepted(self) -> bool:
        return self.score >= ACCEPT_SCORE

    def describe(self) -> str:
        title = self.candidate.get("title", "?")
        return (f"{self.score:.2f} {title} "
                f"({'; '.join(self.reasons) if self.reasons else 'no signal'})")

    def evidence(self) -> dict[str, Any]:
        """The ranked-list row for this candidate: identity + proof.

        Everything a user (or the chat surface) needs to pick between
        candidates without re-running the search: what it is, who
        posted it, how long it runs, how it scored and why.
        """
        cand = self.candidate
        return {
            "title": str(cand.get("title") or ""),
            "uploader": str(cand.get("uploader")
                            or cand.get("channel") or ""),
            "duration_s": float(cand.get("duration") or 0),
            "url": str(cand.get("url") or ""),
            "video_id": str(cand.get("video_id")
                            or cand.get("id") or ""),
            "score": round(self.score, 2),
            "accepted": self.accepted,
            "official_channel": self.is_official,
            "signals": dict(self.signals),
            "reasons": list(self.reasons),
        }

    def to_dict(self) -> dict[str, Any]:
        return self.evidence()


def score_candidate(track: Track, candidate: dict[str, Any],
                    *, want_variant: str = "") -> MatchResult:
    """Score one candidate against ``track`` (0.0–1.0).

    Artist + title + duration do the work; the uploader never adds
    points and never costs any.  Only the candidate's *title* can
    earn a live/remix/cover/edit penalty.
    """
    reasons: list[str] = []
    signals: dict[str, Any] = {}
    cand_title = str(candidate.get("title") or "")
    channel = str(candidate.get("uploader") or candidate.get("channel") or "")
    duration = float(candidate.get("duration") or 0)

    title_n = _title_core(cand_title, track.artist)
    want_n = _title_core(track.title, track.artist)
    title_sim = _similarity(title_n, want_n)
    compact_sim = _similarity(_compact_title_core(cand_title, track.artist),
                              _compact(want_n))
    title_sim = max(title_sim, compact_sim)
    signals["title_similarity"] = round(title_sim, 2)
    score = 0.55 * title_sim
    reasons.append(f"title {title_sim:.2f}")

    artist_n = normalize_text(track.artist)
    hay = normalize_text(cand_title) + " " + normalize_text(channel)
    artist_present = bool(artist_n) and (
        artist_n in hay or _compact(track.artist) in _compact(hay))
    signals["artist_present"] = artist_present
    if artist_present:
        score += 0.20
        reasons.append("artist present")
    elif artist_n:
        reasons.append("artist absent")

    signals["duration_s"] = duration
    signals["expected_duration_s"] = float(track.duration_s or 0)
    if track.has_duration and duration > 0:
        diff = abs(duration - track.duration_s)
        rel = diff / max(track.duration_s, 1.0)
        signals["duration_diff_s"] = round(diff, 1)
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
    is_official = any(h in channel_n for h in _OFFICIAL_HINTS)
    signals["official_channel"] = is_official
    if is_official:
        # Tiebreak only: recorded, never scored.  An official upload
        # must not outrank a repost that matched on title + artist
        # + duration.
        reasons.append("official channel (tiebreak only)")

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
    return MatchResult(candidate, max(0.0, min(1.0, score)), reasons,
                       is_official=is_official, signals=signals)


def rank_candidates(track: Track, candidates: list[dict[str, Any]],
                    *, want_variant: str = "") -> list[MatchResult]:
    """Every candidate scored, best first.

    Order is score first; the official-channel flag breaks exact
    ties only, so a repost that matched on title + artist +
    duration keeps its place ahead of a weaker official upload.
    """
    scored = [score_candidate(track, c, want_variant=want_variant)
              for c in (candidates or [])]
    scored.sort(key=lambda r: (r.score, r.is_official), reverse=True)
    return scored


def best_match(track: Track, candidates: list[dict[str, Any]],
               *, want_variant: str = "") -> MatchResult | None:
    """The best-scoring candidate, or None when there are no candidates.

    Callers check ``.accepted`` before downloading — a best match
    below the threshold is a refusal, not a download.  Use
    :func:`rank_candidates` when the refusal must show the list.
    """
    ranked = rank_candidates(track, candidates, want_variant=want_variant)
    return ranked[0] if ranked else None
