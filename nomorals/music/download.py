"""Downloading — the spotDL-shaped download department.

One job, one receipt: a :class:`~nomorals.music.track.Track` (from
Spotify, a search, a playlist, a URL) becomes a tagged audio file in
the library, with its cover art embedded and a record in the
downloads registry.

Pipeline per track (each step honest about failure):

1. **Resolve** — the track's audio source: a YouTube search for the
   track's title/artist, scored by
   :mod:`nomorals.music.match`; a direct URL skips the search.
2. **Extract** — yt-dlp pulls the best audio and converts it to the
   configured format (``mp3`` by default).
3. **Tag** — :mod:`nomorals.music.tagging` writes the metadata and
   embeds the cover art (Spotify art URL when the track has one).
4. **Record** — the downloads registry gets the receipt.

Playlists download track by track with a progress callback; there is
no cap on how many tracks a run may fetch (``max_tracks`` defaults to
unlimited — the standing rule).  The extractor is injectable so tests
run without yt-dlp or the network.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .library import DownloadRecord, DownloadStore
from .match import ACCEPT_SCORE, best_match
from .settings import MusicSettings, music_settings
from .tagging import embed_art, filename_for, tag_file
from .track import Track

__all__ = [
    "MusicDownloader", "DownloadOutcome", "PlaylistOutcome",
    "extract_with_ytdlp",
]

#: yt-dlp format selector for "best audio, then convert".
_YTDLP_FORMAT = "bestaudio/best"


@dataclass
class DownloadOutcome:
    """The receipt for one downloaded track."""

    ok: bool
    track: Track
    path: str = ""
    match_score: float = 0.0
    match_source: str = ""
    tagged: bool = False
    art: bool = False
    reason: str = ""
    seconds: float = 0.0

    def describe(self) -> str:
        if self.ok:
            return (f"downloaded {self.track.display} → {self.path} "
                    f"(match {self.match_score:.2f}"
                    f"{', tagged' if self.tagged else ''}"
                    f"{', art' if self.art else ''})")
        return f"could not download {self.track.display}: {self.reason}"


@dataclass
class PlaylistOutcome:
    """The receipt for a playlist run."""

    ok: bool
    total: int
    downloaded: list[DownloadOutcome] = field(default_factory=list)
    failed: list[DownloadOutcome] = field(default_factory=list)
    reason: str = ""

    @property
    def succeeded(self) -> int:
        return len(self.downloaded)

    def describe(self) -> str:
        return (f"playlist: {self.succeeded}/{self.total} downloaded"
                + (f" — {self.reason}" if self.reason else ""))


def extract_with_ytdlp(url: str, out_path: str, *,
                       audio_format: str = "mp3",
                       audio_quality: str = "0") -> dict[str, Any]:
    """Extract audio from ``url`` to ``out_path`` with yt-dlp.

    Returns ``{"ok", "path", "reason"}`` — never raises.  ``yt-dlp``
    missing is an honest failure, not a crash.
    """
    try:
        import yt_dlp  # type: ignore[import-not-found]
    except Exception:
        return {"ok": False, "path": "",
                "reason": "yt-dlp is not installed — cannot extract audio"}
    outtmpl = str(Path(out_path).with_suffix("")) + ".%(ext)s"
    opts: dict[str, Any] = {
        "format": _YTDLP_FORMAT,
        "outtmpl": outtmpl,
        "quiet": True,
        "no_warnings": True,
        "postprocessors": [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": audio_format,
            "preferredquality": audio_quality,
        }],
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([url])
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "path": "", "reason": f"yt-dlp failed: {exc}"}
    if os.path.isfile(out_path):
        return {"ok": True, "path": out_path, "reason": ""}
    # The converter may have kept another extension; take what landed.
    stem = Path(out_path).with_suffix("")
    for cand in stem.parent.glob(stem.name + ".*"):
        if cand.is_file():
            return {"ok": True, "path": str(cand), "reason": ""}
    return {"ok": False, "path": "",
            "reason": "yt-dlp finished but no audio file landed"}


def _fetch_bytes(url: str, timeout: float = 20.0) -> bytes | None:
    try:
        import urllib.request
        req = urllib.request.Request(
            url, headers={"User-Agent": "NoMorals-music/2.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except Exception:
        return None


class MusicDownloader:
    """Download tracks and playlists to the library."""

    def __init__(self, settings: MusicSettings | None = None, *,
                 context: Any = None,
                 store: DownloadStore | None = None,
                 extractor: Callable[..., dict[str, Any]] | None = None,
                 search_fn: Callable[[str, int], list[dict[str, Any]]] | None = None) -> None:
        self.settings = settings or music_settings(context)
        self.context = context
        self.store = store or DownloadStore.default(
            home=getattr(getattr(context, "settings", None), "home", None)
            if context is not None else None,
            max_entries=self.settings.max_library_entries)
        self._extractor = extractor or extract_with_ytdlp
        self._search_fn = search_fn or self._youtube_search

    def _youtube_search(self, query: str, limit: int) -> list[dict[str, Any]]:
        from ..media.playback import PlaybackEngine
        return PlaybackEngine._youtube_search_many(query, limit=limit)

    def _dest(self, track: Track) -> Path:
        base = self.settings.resolve_download_dir()
        base.mkdir(parents=True, exist_ok=True)
        return base / filename_for(track, self.settings.filename_template,
                                   ext=self.settings.audio_format)

    def _tag(self, path: str, track: Track) -> tuple[bool, bool]:
        art_bytes: bytes | None = None
        if track.art_url:
            art_bytes = _fetch_bytes(track.art_url)
        tagged = tag_file(path, track, art_bytes=art_bytes)
        art = bool(tagged.get("art")) or (
            bool(art_bytes) and embed_art(path, art_bytes))
        return bool(tagged.get("ok")), art

    def download_track(self, track: Track, *,
                       url: str = "",
                       want_variant: str = "",
                       progress: Callable[[str], None] | None = None
                       ) -> DownloadOutcome:
        """Download one track: resolve → extract → tag → record."""
        started = time.monotonic()
        dest = self._dest(track)
        if dest.is_file():
            rec = self.store.by_path(str(dest))
            if rec is not None:
                return DownloadOutcome(
                    ok=True, track=track, path=str(dest),
                    match_score=rec.match_score,
                    match_source=rec.match_source or "cache",
                    tagged=rec.tagged, art=rec.art,
                    reason="already downloaded",
                    seconds=time.monotonic() - started)
        target_url = url or track.url
        match_score = 0.0
        match_source = ""
        if not target_url:
            query = track.search_query
            if want_variant:
                query = f"{query} {want_variant}"
            if progress:
                progress(f"searching YouTube for {track.display}")
            candidates = self._search_fn(query, 8)
            match = best_match(track, candidates,
                               want_variant=want_variant)
            if match is None or not match.accepted:
                best = match.describe() if match else "no candidates"
                return DownloadOutcome(
                    ok=False, track=track,
                    reason=(f"no YouTube match scored high enough for "
                            f"{track.display} (best: {best})"),
                    seconds=time.monotonic() - started)
            target_url = str(match.candidate.get("url") or "")
            if not target_url:
                vid = str(match.candidate.get("video_id")
                          or match.candidate.get("id") or "")
                target_url = (f"https://www.youtube.com/watch?v={vid}"
                              if vid else "")
            match_score = match.score
            match_source = "youtube"
            if not target_url:
                return DownloadOutcome(
                    ok=False, track=track,
                    reason="best YouTube match has no playable URL",
                    seconds=time.monotonic() - started)
        if progress:
            progress(f"downloading {track.display}")
        ext = self._extractor(target_url, str(dest),
                              audio_format=self.settings.audio_format,
                              audio_quality=self.settings.audio_quality)
        if not ext.get("ok"):
            return DownloadOutcome(
                ok=False, track=track, match_score=match_score,
                match_source=match_source,
                reason=str(ext.get("reason", "extract failed")),
                seconds=time.monotonic() - started)
        landed = str(ext.get("path") or dest)
        tagged, art = self._tag(landed, track)
        rec_track = Track.from_dict(track.to_dict())
        rec_track.path = landed
        self.store.add(DownloadRecord(
            rec_track, landed, matched_from=track.source or "search",
            match_score=match_score, match_source=match_source,
            tagged=tagged, art=art))
        return DownloadOutcome(ok=True, track=track, path=landed,
                               match_score=match_score,
                               match_source=match_source or "direct",
                               tagged=tagged, art=art,
                               seconds=time.monotonic() - started)

    def spotify_playlist_tracks(self, playlist: str) -> list[Track]:
        """The tracks of a Spotify playlist (URL, URI, or id).

        Needs the Spotify connector linked (OAuth); raises ValueError
        with a plain reason otherwise.
        """
        from ..connectors.spotify import SpotifyConnector
        from ..media.spotify_meta import parse_spotify_ref

        ref = parse_spotify_ref(playlist)
        playlist_id = ref[1] if ref and ref[0] == "playlist" else playlist
        conn = SpotifyConnector()
        raw = conn.list_playlist_tracks(playlist_id)
        return [Track.from_spotify(item.get("track") or item)
                for item in raw]

    def download_playlist(self, playlist: str, *,
                          progress: Callable[[str], None] | None = None
                          ) -> PlaylistOutcome:
        """Download a whole Spotify playlist, track by track.

        No cap on track count unless the operator set
        ``max_tracks`` — unlimited is the default.
        """
        try:
            tracks = self.spotify_playlist_tracks(playlist)
        except Exception as exc:  # noqa: BLE001
            return PlaylistOutcome(ok=False, total=0, reason=str(exc))
        limit = self.settings.max_tracks
        if limit is not None:
            tracks = tracks[:limit]
        outcome = PlaylistOutcome(ok=True, total=len(tracks))
        for track in tracks:
            res = self.download_track(
                track, progress=progress)
            (outcome.downloaded if res.ok else outcome.failed).append(res)
            if progress:
                progress(f"{len(outcome.downloaded)} ok, "
                         f"{len(outcome.failed)} failed "
                         f"of {len(tracks)}")
        if outcome.failed and not outcome.downloaded:
            outcome.ok = False
            outcome.reason = "no tracks downloaded"
        return outcome
