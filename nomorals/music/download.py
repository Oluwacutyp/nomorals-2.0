"""Downloading — the spotDL-shaped download department.

One job, one receipt: a :class:`~nomorals.music.track.Track` (from
Spotify, a search, a playlist, a URL) becomes a tagged audio file in
the library, with its cover art embedded and a record in the
downloads registry.

Pipeline per track (each step honest about failure):

1. **Resolve** — the track's audio source: a YouTube search for the
   track's title/artist, scored by
   :mod:`nomorals.music.match` on artist + title + duration together
   (the uploader never adds or costs points — a repost of the same
   studio track by a random uploader is the same song).  The best
   candidate downloads only above the confidence threshold; below
   it nothing is downloaded blindly — the ranked candidate list,
   with the match evidence for each row, comes back on the receipt
   (:attr:`DownloadOutcome.candidates`) so the user can pick, and
   :meth:`MusicDownloader.download_candidate` downloads the pick.
   A direct URL skips the search.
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
from .match import MatchResult, rank_candidates
from .settings import MusicSettings, music_settings
from .tagging import embed_art, filename_for, tag_file
from .track import Track

__all__ = [
    "MusicDownloader", "DownloadOutcome", "PlaylistOutcome",
    "extract_with_ytdlp",
]

#: yt-dlp format selector for "best audio, then convert".
_YTDLP_FORMAT = "bestaudio/best"

#: A title-only request (no artist named) may still fetch the best
#: candidate when it scores at least this far: the user welcomes a
#: blind fetch there — it is a chance to discover new songs and
#: artists.  Below this floor even a title-only request gets the
#: ranked list instead of junk: a candidate that does not resemble
#: the title at all is not a discovery, it is a wrong file.  (The
#: popularity bias this can carry — the best match may just be the
#: most popular upload — is a known open problem, not a settled
#: rule; see match.py.)
DISCOVERY_MIN_SCORE = 0.30

#: Audio file extensions a direct download URL may carry.
_DIRECT_AUDIO_EXTS = (".mp3", ".flac", ".ogg", ".oga", ".wav",
                      ".m4a", ".aac", ".opus")


def _looks_like_audio(data: bytes, url: str = "") -> bool:
    """Cheap sniff: is ``data`` plausibly an audio file, not an error page?"""
    if not data:
        return False
    if data[:1] == b"<":  # an HTML error page, never audio
        return False
    if data[:3] == b"ID3" or data[:2] in (b"\xff\xfb", b"\xff\xf3",
                                         b"\xff\xf2"):
        return True  # MP3
    if data[:4] in (b"fLaC", b"OggS", b"RIFF"):
        return True  # FLAC / Ogg / WAV
    if len(data) > 8 and data[4:8] == b"ftyp":
        return True  # M4A / MP4 audio
    return url.lower().endswith(_DIRECT_AUDIO_EXTS)


@dataclass
class DownloadOutcome:
    """The receipt for one downloaded track.

    When the download did not happen because no candidate was
    confident enough, ``candidates`` carries the ranked list with
    the match evidence for each row (title, uploader, duration,
    score, reasons) so the user can pick instead of the system
    guessing — see :meth:`MusicDownloader.download_candidate`.
    """

    ok: bool
    track: Track
    path: str = ""
    match_score: float = 0.0
    match_source: str = ""
    tagged: bool = False
    art: bool = False
    reason: str = ""
    seconds: float = 0.0
    candidates: list[dict[str, Any]] = field(default_factory=list)
    #: True when this download was a title-only discovery pick (see
    #: ``download_track``): the request named no artist, so the best
    #: candidate was fetched blindly instead of refused.
    discovery_pick: bool = False
    #: The ambiguous-title mode that produced this outcome
    #: (``popular`` / ``discover`` / ``list``), "" when the request
    #: was not an ambiguous title-only one.
    mode: str = ""

    def describe(self) -> str:
        if self.ok:
            return (f"downloaded {self.track.display} → {self.path} "
                    f"(match {self.match_score:.2f}"
                    f"{', tagged' if self.tagged else ''}"
                    f"{', art' if self.art else ''}"
                    f"{', title-only discovery pick'
                       if self.discovery_pick else ''})")
        if self.candidates:
            rows = "; ".join(
                f"{c['score']:.2f} {c['title']} "
                f"(by {c['uploader'] or 'unknown uploader'}, "
                f"{c['duration_s']:.0f}s — "
                f"{'; '.join(c['reasons'])})"
                for c in self.candidates[:5])
            return (f"could not download {self.track.display}: "
                    f"{self.reason} Candidates: {rows}")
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

    def resolve_candidates(self, track: Track, *,
                           want_variant: str = "") -> list[MatchResult]:
        """Search and rank candidates for ``track`` — no download.

        The ranked list the user picks from when no candidate is
        confident enough to download blindly.  Each row carries its
        evidence (:meth:`MatchResult.evidence`).
        """
        query = track.search_query
        if want_variant:
            query = f"{query} {want_variant}"
        candidates = self._search_fn(query, 8)
        return rank_candidates(track, candidates,
                               want_variant=want_variant)

    def _extract_and_record(self, track: Track, target_url: str,
                            *, match_score: float = 0.0,
                            match_source: str = "",
                            progress: Callable[[str], None] | None = None,
                            started: float = 0.0) -> DownloadOutcome:
        """Extract ``target_url`` to the library, tag it, record it."""
        if progress:
            progress(f"downloading {track.display}")
        dest = self._dest(track)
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

    def download_candidate(self, track: Track,
                           candidate: dict[str, Any] | MatchResult, *,
                           progress: Callable[[str], None] | None = None
                           ) -> DownloadOutcome:
        """Download a specific candidate the user picked from the list.

        The user chose this row, so the confidence threshold does
        not gate it — the pick itself is the decision.  The scored
        match is still recorded on the receipt, so a wrong pick is
        diagnosable instead of silent.
        """
        from .match import score_candidate

        started = time.monotonic()
        raw_in = candidate.candidate if isinstance(candidate, MatchResult) \
            else dict(candidate or {})
        # A pick may arrive as a ranked-list evidence row (see
        # MatchResult.evidence): same fields, ``duration_s`` instead
        # of ``duration``.  Normalise it back to candidate shape
        # before scoring, so the pick re-scores exactly as listed.
        raw = {
            "title": raw_in.get("title", ""),
            "uploader": raw_in.get("uploader", "")
            or raw_in.get("channel", ""),
            "channel": raw_in.get("channel", ""),
            "duration": raw_in.get("duration",
                                   raw_in.get("duration_s", 0)),
            "url": raw_in.get("url", ""),
            "video_id": raw_in.get("video_id", "")
            or raw_in.get("id", ""),
            "id": raw_in.get("id", ""),
        }
        match = score_candidate(track, raw)
        target_url = str(raw.get("url") or "")
        if not target_url:
            vid = str(raw.get("video_id") or raw.get("id") or "")
            target_url = (f"https://www.youtube.com/watch?v={vid}"
                          if vid else "")
        if not target_url:
            return DownloadOutcome(
                ok=False, track=track, match_score=match.score,
                match_source="youtube",
                reason="picked candidate has no playable URL",
                seconds=time.monotonic() - started)
        return self._extract_and_record(
            track, target_url, match_score=match.score,
            match_source="youtube", progress=progress, started=started)

    def _download_direct(self, track: Track, direct_url: str,
                         *, started: float = 0.0) -> DownloadOutcome | None:
        """Fetch a direct audio file URL into the library.

        Used for tracks whose source already resolved a real file
        (MP3.pm, Jamendo, Archive.org, ccMixter, IMSLP, Audius
        stream … — ``extra["direct_url"]`` with asset class
        ``full``).  Returns None when the fetch did not produce
        plausible audio, so the caller falls through to yt-dlp on
        the same URL instead of saving junk.
        """
        dest = self._dest(track)
        data = _fetch_bytes(direct_url)
        if not _looks_like_audio(data or b"", direct_url):
            return None
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data or b"")
        except Exception as exc:  # noqa: BLE001
            return None
        tagged, art = self._tag(str(dest), track)
        rec_track = Track.from_dict(track.to_dict())
        rec_track.path = str(dest)
        self.store.add(DownloadRecord(
            rec_track, str(dest), matched_from=track.source or "direct",
            match_score=0.0, match_source=track.source or "direct",
            tagged=tagged, art=art))
        return DownloadOutcome(ok=True, track=track, path=str(dest),
                               match_score=0.0,
                               match_source=track.source or "direct",
                               tagged=tagged, art=art,
                               seconds=time.monotonic() - started)

    def resolve_ambiguous(self, track: Track, *,
                          mode: str = "",
                          chat_key: str = "",
                          memory: Any = None,
                          rng: Any = None):
        """Rank + choose among same-title candidates — no download.

        The pick for a bare-title request under ``mode`` (see
        :mod:`nomorals.music.ambiguous`): ``popular`` takes the top
        match, ``discover`` rotates across artists/genres/eras/
        sources skipping what this chat just heard, ``list`` picks
        nothing.  Returns the ``AmbiguousChoice`` (picked row +
        ranked alternatives with evidence).
        """
        from .ambiguous import choose_ambiguous

        ranked = self.resolve_candidates(track)
        return choose_ambiguous(ranked, mode=mode or "popular",
                                memory=memory, chat_key=chat_key,
                                rng=rng)

    def download_track(self, track: Track, *,
                       url: str = "",
                       want_variant: str = "",
                       progress: Callable[[str], None] | None = None,
                       ambiguous_mode: str = "",
                       chat_key: str = "",
                       memory: Any = None,
                       rng: Any = None,
                       ) -> DownloadOutcome:
        """Download one track: resolve → extract → tag → record.

        The best candidate downloads only when it scores at or
        above the confidence threshold.  Below it, nothing is
        fetched: the outcome carries the ranked candidate list
        with the match evidence, so the user can pick.

        One exception: a request that names a title and NO artist
        is a discovery request — the best candidate is fetched
        blindly when it resembles the title at all (above the
        discovery floor), because that is how new songs and artists
        get found.  An artist + title request never downloads
        blindly.  The receipt marks a discovery pick.

        ``ambiguous_mode`` steers that discovery pick (see
        :mod:`nomorals.music.ambiguous`): ``popular`` (the default)
        takes the top match but carries the alternatives on the
        receipt; ``discover`` rotates the pick across artists /
        genres / eras / sources, skipping what ``chat_key`` just
        heard (``memory`` is the :class:`RecentPlays` store);
        ``list`` downloads nothing and returns the ranked list
        for the user to pick from.  A successful download is
        recorded in the memory, so the rotation actually explores.
        """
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
        # A resolved direct audio file skips search and extraction.
        direct_url = str((track.extra or {}).get("direct_url") or "")
        if (not url and direct_url
                and (track.extra or {}).get("asset_class") == "full"):
            got = self._download_direct(track, direct_url,
                                        started=started)
            if got is not None:
                return got
            # Not plausible audio (or the fetch failed): fall through
            # and let yt-dlp try the same URL before giving up.
            url = direct_url
        target_url = url or track.url
        match_score = 0.0
        match_source = ""
        discovery_pick = False
        mode = (ambiguous_mode or "").strip().lower()
        title_only = not (track.artist or "").strip()
        ranked: list = []
        if not target_url:
            if progress:
                progress(f"searching YouTube for {track.display}")
            ranked = self.resolve_candidates(track,
                                             want_variant=want_variant)
            match = ranked[0] if ranked else None
            if title_only and mode == "list":
                # List mode: show all versions, pick before playing
                # — nothing downloads, whatever the top score is.
                return DownloadOutcome(
                    ok=False, track=track,
                    match_score=match.score if match else 0.0,
                    match_source="youtube",
                    reason=(f"{len(ranked)} versions of "
                            f"{track.display} found — pick one"),
                    seconds=time.monotonic() - started,
                    candidates=[r.evidence() for r in ranked],
                    mode="list")
            if title_only and mode == "discover" and ranked:
                # Discover mode: rotate the pick across artists /
                # genres / eras / sources, skipping what this chat
                # just heard — never just "the most obscure".
                from .ambiguous import choose_ambiguous

                choice = choose_ambiguous(
                    ranked, mode="discover", memory=memory,
                    chat_key=chat_key, rng=rng)
                picked = choice.picked
                if picked is None or picked.score < DISCOVERY_MIN_SCORE:
                    return DownloadOutcome(
                        ok=False, track=track,
                        match_score=picked.score if picked else 0.0,
                        match_source="youtube",
                        reason=(f"no version of {track.display} "
                                "resembles the title enough to fetch "
                                "— pick from the ranked candidates"),
                        seconds=time.monotonic() - started,
                        candidates=[r.evidence() for r in ranked],
                        mode="discover")
                match = picked
                discovery_pick = True
            elif match is None or not match.accepted:
                if (match is not None and title_only
                        and match.score >= DISCOVERY_MIN_SCORE):
                    # Title-only request: fetch the best candidate
                    # blindly — a discovery pick, marked on the
                    # receipt.  (Artist + title requests never do this.)
                    discovery_pick = True
                else:
                    best = match.describe() if match else "no candidates"
                    return DownloadOutcome(
                        ok=False, track=track,
                        match_score=match.score if match else 0.0,
                        match_source="youtube",
                        reason=(f"no YouTube match scored high enough for "
                                f"{track.display} (best: {best}) — "
                                f"pick from the ranked candidates"),
                        seconds=time.monotonic() - started,
                        candidates=[r.evidence() for r in ranked])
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
                    seconds=time.monotonic() - started,
                    candidates=[r.evidence() for r in ranked])
        outcome = self._extract_and_record(
            track, target_url, match_score=match_score,
            match_source=match_source, progress=progress,
            started=started)
        if discovery_pick and outcome.ok:
            outcome.discovery_pick = True
            outcome.mode = mode or "popular"
            # The pick (popular or discover) always carries the
            # other versions on the receipt, so the user can switch.
            outcome.candidates = [r.evidence() for r in ranked]
        if outcome.ok and memory is not None and chat_key:
            # Record the play, so discover rotation in this chat
            # actually explores instead of re-picking the same song.
            try:
                memory.record(chat_key, track)
            except Exception:
                pass
        return outcome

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
