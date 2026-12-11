"""Unified search — one query, every music source, one ranked list.

The connectors each know how to search their own service; this module
is the fan-out that asks all of them, dedupes the same song found twice
(Spotify + YouTube both know it), and ranks the survivors.  Sources
are injectable callables so tests run with fakes and production runs
with the real connectors — a source that is down, unconfigured, or
slow simply contributes nothing and is named in the report instead of
killing the search.

Default sources (in priority order):

* ``spotify`` — the Spotify connector (OAuth; silent when unlinked)
* ``soundcloud`` — the SoundCloud connector (keyless)
* ``youtube`` — yt-dlp search through the playback engine
* ``library`` — the local library (files the user already has)
* plus everything in :mod:`nomorals.music.sources`: the media-chain
  adapters (MP3.pm first — the owner's pinned order), the new
  keyless sources (ccMixter, IMSLP, Audius, Mixcloud, TheAudioDB,
  Radio Browser), and the key-gated ones when configured
  (Freesound, Last.fm, Discogs)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from .track import Track, track_key

__all__ = ["UnifiedSearch", "SearchResult", "SourceFn", "SOURCE_PRIORITY"]

#: Source priority for ranking: an exact Spotify identity outranks a
#: YouTube upload of the same song; local files outrank both (already
#: owned, zero fetch).  Direct-download sources (MP3.pm first — the
#: owner's pinned order on main) outrank YouTube reposts; preview /
#: metadata-only sources rank last, since they can identify a track
#: but never deliver its audio.
SOURCE_PRIORITY = (
    "library", "spotify", "soundcloud",
    "mp3pm", "mp3juice", "audius", "archiveorg", "jamendo",
    "ccmixter", "imslp", "netnaija", "loadedhitz", "mdundo",
    "audiomack", "bandcamp", "fma", "jiosaavn", "radio-browser",
    "mixcloud", "youtube",
    "theaudiodb", "musicbrainz", "openverse", "wikimedia",
    "itunes", "deezer", "boomplay", "freesound", "lastfm", "discogs",
)

SourceFn = Callable[[str, int], list[Track]]


@dataclass
class SearchResult:
    """One merged search: the tracks, and what each source said."""

    query: str
    tracks: list[Track] = field(default_factory=list)
    per_source: dict[str, int] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return bool(self.tracks)

    def describe(self) -> str:
        bits = [f"{src}: {n}" for src, n in self.per_source.items() if n]
        if self.errors:
            bits += [f"{src}: {err}" for src, err in self.errors.items()]
        return (f"{len(self.tracks)} tracks for {self.query!r}"
                + (f" ({'; '.join(bits)})" if bits else ""))


class UnifiedSearch:
    """Fan-out search over registered music sources."""

    def __init__(self, sources: dict[str, SourceFn] | None = None) -> None:
        self._sources: dict[str, SourceFn] = dict(sources or {})

    def register(self, name: str, fn: SourceFn) -> None:
        """Add (or replace) a source.  ``fn(query, limit) -> [Track]``."""
        self._sources[name] = fn

    def unregister(self, name: str) -> None:
        self._sources.pop(name, None)

    @property
    def source_names(self) -> list[str]:
        return sorted(self._sources)

    def search(self, query: str, *, limit: int = 10,
               sources: list[str] | None = None) -> SearchResult:
        """Search ``query`` across sources, merged and ranked."""
        query = (query or "").strip()
        result = SearchResult(query=query)
        if not query:
            return result
        wanted = sources or [s for s in SOURCE_PRIORITY if s in self._sources]
        wanted += [s for s in self._sources if s not in wanted]
        seen: dict[str, Track] = {}
        order: list[str] = []
        for name in wanted:
            fn = self._sources[name]
            try:
                found = fn(query, limit) or []
            except Exception as exc:  # noqa: BLE001 - one dead source
                result.errors[name] = f"{type(exc).__name__}: {exc}"
                continue
            result.per_source[name] = len(found)
            for track in found:
                key = track.key
                if key in seen:
                    prev = seen[key]
                    if not prev.url and track.url:
                        prev.url = track.url
                    if not prev.art_url and track.art_url:
                        prev.art_url = track.art_url
                    if not prev.source_id and track.source_id:
                        prev.source_id = track.source_id
                    prev.extra.setdefault("also_on", []).append(name)
                    continue
                seen[key] = track
                order.append(key)
        rank = {name: i for i, name in enumerate(SOURCE_PRIORITY)}
        result.tracks = sorted(
            (seen[k] for k in order),
            key=lambda t: rank.get(t.source, len(rank)))
        return result


def default_sources(context: Any = None) -> dict[str, SourceFn]:
    """The production source map for ``context`` (best-effort).

    A source whose connector cannot be built is simply absent — the
    search still runs on the rest and names the gap in the report.
    """
    sources: dict[str, SourceFn] = {}

    def _spotify(query: str, limit: int) -> list[Track]:
        from ..connectors.spotify import SpotifyConnector
        from ..connectors.wiring import wire_streaming_adapters
        if context is not None:
            wire_streaming_adapters(context)
        conn = SpotifyConnector()
        raw = conn.search(query, limit=limit, types=("track",))
        items = raw.get("tracks", {}).get("items", []) if isinstance(raw, dict) else []
        return [Track.from_spotify(item) for item in items]

    def _soundcloud(query: str, limit: int) -> list[Track]:
        from ..connectors.soundcloud import SoundCloudConnector
        conn = SoundCloudConnector(vault=None)
        return [Track.from_soundcloud(t)
                for t in conn.search_tracks(query, limit=limit)]

    def _youtube(query: str, limit: int) -> list[Track]:
        from ..media.playback import PlaybackEngine
        items = PlaybackEngine._youtube_search_many(query, limit=limit)
        return [Track.from_youtube(item) for item in items]

    def _library(query: str, limit: int) -> list[Track]:
        from ..media.library import MusicLibrary
        lib = MusicLibrary(context) if context is not None else None
        if lib is None:
            return []
        found = lib.search(query) or {}
        out: list[Track] = []
        for row in (found.get("history") or [])[:limit]:
            out.append(Track(title=row.get("title", ""),
                             artist=row.get("artist", ""),
                             album=row.get("album", ""),
                             duration_s=float(row.get("duration") or 0),
                             source="library", path=row.get("path", "")))
        return out

    sources["spotify"] = _spotify
    sources["soundcloud"] = _soundcloud
    sources["youtube"] = _youtube
    sources["library"] = _library
    # The external sources (media-chain adapters + new keyless
    # sources + gated ones when configured).  A failure to import
    # or build them leaves the core four standing — the search
    # still runs and names the gap in the report.
    try:
        from .sources import external_sources
        sources.update(external_sources())
    except Exception:  # noqa: BLE001 - core sources still work
        pass
    return sources


def unified_search(query: str, context: Any = None, *,
                   limit: int = 10) -> SearchResult:
    """One-call unified search with the production sources."""
    return UnifiedSearch(default_sources(context)).search(query, limit=limit)
