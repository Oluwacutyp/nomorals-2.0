"""The canonical track model for the music system.

Every music source — Spotify, SoundCloud, YouTube, the registry of
legal sources, the local library, a composed song — describes the same
thing: a track.  This module is the one shared shape they all convert
to and from, so search, download, matching, tagging, variants, lyric
video and delivery never re-derive "what a song is" from a dict.

A :class:`Track` is deliberately small: identity (title/artist/album),
timing, provenance (which source, which id, which URL), artwork, and
the file it landed as.  Everything else (lyrics, variants, play
history) lives in the module that owns it and points back at a track
by its :attr:`Track.key`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

__all__ = ["Track", "normalize_text", "track_key", "parse_artist_title"]


def normalize_text(text: str) -> str:
    """Lowercase, collapse whitespace/punctuation — for matching only."""
    text = (text or "").lower()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def track_key(title: str, artist: str = "") -> str:
    """Stable dedupe key for a track: normalized ``artist — title``."""
    artist_n = normalize_text(artist)
    title_n = normalize_text(title)
    return f"{artist_n} :: {title_n}" if artist_n else title_n


@dataclass
class Track:
    """One song, in the system's own shape.

    ``source`` names where the identity came from (``spotify``,
    ``soundcloud``, ``youtube``, ``library``, ``composed``, ``registry``,
    ``url``); ``source_id`` is that source's id for it.  ``duration_s``
    is 0.0 when unknown.  ``path`` is set once the track exists as a
    local file (downloaded, composed, or rendered).
    """

    title: str
    artist: str = ""
    album: str = ""
    duration_s: float = 0.0
    source: str = ""
    source_id: str = ""
    url: str = ""
    isrc: str = ""
    track_no: int = 0
    year: str = ""
    genre: str = ""
    art_url: str = ""
    art_path: str = ""
    path: str = ""
    preview_url: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def key(self) -> str:
        return track_key(self.title, self.artist)

    @property
    def display(self) -> str:
        """``Title — Artist`` (or just the title when no artist)."""
        return f"{self.title} — {self.artist}" if self.artist else self.title

    @property
    def search_query(self) -> str:
        """The query most likely to find this track on another source."""
        return self.display

    @property
    def has_duration(self) -> bool:
        return self.duration_s > 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title, "artist": self.artist, "album": self.album,
            "duration_s": self.duration_s, "source": self.source,
            "source_id": self.source_id, "url": self.url, "isrc": self.isrc,
            "track_no": self.track_no, "year": self.year, "genre": self.genre,
            "art_url": self.art_url, "art_path": self.art_path,
            "path": self.path, "preview_url": self.preview_url,
            "extra": dict(self.extra),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Track":
        known = {f for f in cls.__dataclass_fields__ if f != "extra"}
        init = {k: v for k, v in (data or {}).items() if k in known}
        extra = dict((data or {}).get("extra") or {})
        for k, v in (data or {}).items():
            if k not in known and k != "extra":
                extra[k] = v
        return cls(**init, extra=extra)  # type: ignore[arg-type]

    @classmethod
    def from_spotify(cls, raw: dict[str, Any]) -> "Track":
        """Build from a Spotify track object (API or summarised)."""
        artists = raw.get("artists") or []
        artist = ", ".join(
            a.get("name", "") if isinstance(a, dict) else str(a)
            for a in artists if a)
        album = raw.get("album") or {}
        album_name = album.get("name", "") if isinstance(album, dict) else ""
        images = album.get("images") or [] if isinstance(album, dict) else []
        art = images[0].get("url", "") if images else ""
        ext = raw.get("external_urls") or {}
        return cls(
            title=raw.get("name", "") or raw.get("title", ""),
            artist=artist or raw.get("artist", ""),
            album=album_name or raw.get("album", ""),
            duration_s=float(raw.get("duration_ms", 0) or 0) / 1000.0
            if raw.get("duration_ms") else float(raw.get("duration") or 0),
            source="spotify",
            source_id=str(raw.get("id", "") or ""),
            url=ext.get("spotify", "") or raw.get("url", "") or "",
            isrc=(raw.get("external_ids") or {}).get("isrc", "")
            if isinstance(raw.get("external_ids"), dict) else "",
            track_no=int(raw.get("track_number", 0) or 0),
            year=str(album.get("release_date", "") or "")[:4]
            if isinstance(album, dict) else "",
            art_url=art or raw.get("art_url", "") or "",
            preview_url=raw.get("preview_url", "") or "",
        )

    @classmethod
    def from_soundcloud(cls, raw: dict[str, Any]) -> "Track":
        """Build from a SoundCloud track object (API or summarised)."""
        user = raw.get("user") or {}
        artist = user.get("username", "") if isinstance(user, dict) else ""
        return cls(
            title=raw.get("title", ""),
            artist=artist or raw.get("artist", ""),
            duration_s=float(raw.get("duration", 0) or 0) / 1000.0,
            source="soundcloud",
            source_id=str(raw.get("id", "") or ""),
            url=raw.get("permalink_url", "") or raw.get("url", "") or "",
            genre=raw.get("genre", "") or "",
            art_url=raw.get("artwork_url", "") or "",
            extra={"playback_count": raw.get("playback_count", 0),
                   "likes_count": raw.get("likes_count", 0)},
        )

    @classmethod
    def from_youtube(cls, raw: dict[str, Any]) -> "Track":
        """Build from a yt-dlp info dict or a playback search item."""
        title = raw.get("title", "")
        artist = raw.get("artist") or raw.get("uploader", "") or ""
        vid = raw.get("video_id") or raw.get("id", "") or ""
        return cls(
            title=title, artist=artist,
            duration_s=float(raw.get("duration") or 0),
            source="youtube",
            source_id=str(vid),
            url=(f"https://www.youtube.com/watch?v={vid}" if vid
                 else raw.get("url", "") or ""),
            art_url=raw.get("thumbnail", "") or "",
        )


def parse_artist_title(text: str) -> tuple[str, str]:
    """Split ``"Artist - Title"`` / ``"Title by Artist"`` into (artist, title).

    Returns ``("", text)`` when no artist can be read — the caller then
    treats the whole string as the title.
    """
    text = (text or "").strip()
    m = re.match(r"^(?P<title>.+?)\s+by\s+(?P<artist>.+)$",
                 text, re.IGNORECASE)
    if m:
        return m.group("artist").strip(), m.group("title").strip()
    for sep in (" — ", " – ", " - ", " | "):
        if sep in text:
            left, right = text.split(sep, 1)
            if left.strip() and right.strip():
                return left.strip(), right.strip()
    return "", text
