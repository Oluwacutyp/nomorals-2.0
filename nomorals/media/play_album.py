"""``/play L <artist>`` — a random album from the artist, every track sent.

Metadata layer: iTunes Search/Lookup (keyless, official Apple endpoint)
for the album list + the album's track list, Deezer public API as the
fallback, plus MusicBrainz and TheAudioDB merged in (both keyless —
MusicBrainz is the one that covers the artists iTunes covers thinly,
Afrobeats included) and Discogs when ``NM_DISCOGS_TOKEN`` is set.
All of them are identification-only here — they name the album and
its tracks and never supply audio (their only audio field is a 30s
preview, which the resolver already refuses to deliver). The AUDIO for
each track comes from the normal music chain (``SourceResolver.resolve``
+ the chat fall-through), mp3.pm first, mdundo last — the same path a
single ``/play`` uses, so an album track lands exactly like a ``/play``
track.

Randomness: :func:`pick_random_album` draws from a runtime-seeded
``random.Random()`` — a fresh pick per invocation, never a fixed seed.

Order: tracks go out IN ALBUM ORDER by default (that is what "in
sequence" means); ``order="shuffled"`` keeps the old shuffled listen
as an option (``/play L <artist> shuffle``).

Never raises: every public function returns ``[]`` / ``None`` / an
error string on failure. The fetcher is injectable (``url -> str``) so
tests run offline against canned payloads; the default fetcher is plain
urllib with the sources' browser UA and a 15s timeout.
"""

from __future__ import annotations

import json
import os
import random
import threading
import time
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..core.limits import register_cap, take
from ..core.logging_setup import get_logger
from .sources import BROWSER_UA

_log = get_logger(__name__)

_FETCH_TIMEOUT = 15.0
#: Albums fetched per source when searching. Registered cap
#: (slice 24); 0 = unlimited (each API's own max per request).
_ALBUM_SEARCH_LIMIT = register_cap(
    "NM_MEDIA_PLAY_ALBUM_SEARCH_LIMIT", 50, area="media",
    what="most albums fetched per source when searching (0 = unlimited)",
)
#: Tracks fetched per album lookup. Registered cap (slice 24);
#: 0 = unlimited (each API's own max per request).
_TRACK_LOOKUP_LIMIT = register_cap(
    "NM_MEDIA_PLAY_ALBUM_TRACK_LOOKUP_LIMIT", 200, area="media",
    what="most tracks fetched per album lookup (0 = unlimited)",
)


def _api_limit(cap: int, api_max: int) -> int:
    """URL limit for one API: the cap when set, else that API's
    own documented max (0 = unlimited → ask for the API max).
    Probed 2026-12-14: iTunes clamps an oversized limit to 200;
    MusicBrainz answers 100 and errors above it, so its max
    here is 100."""
    return cap if cap > 0 else api_max

#: TheAudioDB public key (the same one the music sources use; the
#: free key ``2`` is dead, ``123`` works).
_THEAUDIODB_KEY = "123"

# Last album picked per artist (normalised artist -> (title, artist)
# key). /play L never repeats the album it just played for the same
# artist: the pick excludes the last one, so a small pool (3 albums
# at the old 25-result cap) stops feeling stuck on one album. The
# store is in-memory, like PickCache — and :class:`AlbumMemory`
# persists the same fact to disk, so a restart forgets nothing
# either: the exclusion guards back-to-back repeats across restarts.
_LAST_PICKED_BY_ARTIST: dict[str, tuple[str, str]] = {}


class AlbumMemory:
    """The last album picked per artist, persisted to disk.

    ``data/music/play_album_last.json``: ``"<chat>|<artist>":
    {"title", "artist", "at"}`` — keyed per chat when the caller
    knows the chat (a group and a DM do not share a "last album"),
    with an artist-only fallback key for callers that don't.  The
    in-memory dict above is still the fast path; this store is the
    durable one.  Thread-safe, never raises.
    """

    def __init__(self, store_path: str | os.PathLike[str]) -> None:
        self.path = Path(store_path)
        self._lock = threading.Lock()
        self._data: dict[str, dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        try:
            if not self.path.is_file():
                return
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                self._data = {str(k): dict(v)
                              for k, v in data.items()
                              if isinstance(v, dict)}
        except Exception:
            self._data = {}

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._data, indent=2,
                                      ensure_ascii=False),
                           encoding="utf-8")
            os.replace(tmp, self.path)
        except Exception:
            pass

    @staticmethod
    def _key(artist: str, chat_key: str = "") -> str:
        norm = _norm(artist)
        return f"{chat_key}|{norm}" if chat_key else norm

    def last(self, artist: str,
             chat_key: str = "") -> tuple[str, str] | None:
        """The last-picked album key for the artist, or None."""
        try:
            with self._lock:
                row = self._data.get(self._key(artist, chat_key))
                if row is None and chat_key:
                    row = self._data.get(self._key(artist))
                if not row:
                    return None
                return (str(row.get("title", "")),
                        str(row.get("artist", "")))
        except Exception:
            return None

    def record(self, artist: str, album: "Album",
               chat_key: str = "") -> None:
        """Remember that ``album`` was just picked for ``artist``."""
        if album is None:
            return
        with self._lock:
            self._data[self._key(artist, chat_key)] = {
                "title": _norm(album.title),
                "artist": _norm(album.artist),
                "at": time.time(),
            }
            self._save()

    @classmethod
    def default(cls, home: str | os.PathLike[str] | None = None
                ) -> "AlbumMemory":
        """The store for a home dir (``$NM_HOME`` or ``~``)."""
        base = Path(home) if home else Path(
            os.environ.get("NM_HOME", "") or Path.home())
        return cls(base / "data" / "music" / "play_album_last.json")


_MEMORY_SINGLETON: AlbumMemory | None = None


def _default_memory() -> AlbumMemory:
    """The process-wide durable memory (lazy, so imports stay cheap)."""
    global _MEMORY_SINGLETON
    if _MEMORY_SINGLETON is None:
        _MEMORY_SINGLETON = AlbumMemory.default()
    return _MEMORY_SINGLETON


def _last_pick_for(artist: str, chat_key: str = "",
                   memory: AlbumMemory | None = None
                   ) -> tuple[str, str] | None:
    """Last-picked album for the artist: durable memory first, the
    in-memory dict as fallback. Never raises."""
    try:
        mem = memory or _default_memory()
        hit = mem.last(artist, chat_key=chat_key)
        if hit is not None:
            return hit
    except Exception:
        pass
    return _LAST_PICKED_BY_ARTIST.get(_norm(artist))


def _record_pick(artist: str, album: "Album", chat_key: str = "",
                 memory: AlbumMemory | None = None) -> None:
    """Record a pick in both stores. Never raises."""
    _LAST_PICKED_BY_ARTIST[_norm(artist)] = _album_key(album)
    try:
        (memory or _default_memory()).record(artist, album,
                                             chat_key=chat_key)
    except Exception:
        pass
@dataclass
class AlbumTrack:
    """One track of an album, in album order."""

    number: int = 0
    title: str = ""


@dataclass
class Album:
    """One album (or single/EP) from an artist search."""

    title: str = ""
    artist: str = ""
    source: str = ""          # "itunes" | "deezer" | "musicbrainz" |
                              # "theaudiodb" | "discogs"
    source_id: str = ""
    kind: str = "album"       # "album" | "single" (singles + EPs)
    track_count: int = 0
    year: int = 0             # release year when the source reports one


@dataclass
class AlbumResult:
    """The outcome of :func:`find_album_for_artist` — never raises."""

    album: Album | None = None
    tracks: list[AlbumTrack] = field(default_factory=list)
    error: str = ""           # "" on success, plain words otherwise


def _default_fetch(url: str) -> str:
    """GET *url*, return text. Empty string on any failure."""
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": BROWSER_UA,
                          "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=_FETCH_TIMEOUT) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except Exception as exc:  # noqa: BLE001 - network is hostile
        _log.info("play_album: GET failed for %s: %s", url[:80], exc)
        return ""


def _norm(text: str) -> str:
    return " ".join((text or "").strip().lower().split())


def _artist_matches(candidate_artist: str, wanted: str) -> bool:
    """Does the result's artist name name the wanted artist?"""
    got, want = _norm(candidate_artist), _norm(wanted)
    if not got or not want:
        return False
    if len(want) < 3:
        return got == want
    return want in got or got in want


def _kind_for_title(title: str) -> str:
    """iTunes marks singles/EPs as collectionType Album with a name
    suffix — a " - Single" / " - EP" is not a full album."""
    low = (title or "").strip().lower()
    if low.endswith(" - single") or low.endswith(" - ep"):
        return "single"
    return "album"


def _year_of(value: Any) -> int:
    """The release year from a source's date/int field ("2020",
    "2020-05-01", 2020) — 0 when the source reports none.  Never
    raises."""
    try:
        text = str(value or "").strip()
        if not text:
            return 0
        year = int(text[:4])
        return year if 1900 <= year <= 2100 else 0
    except (TypeError, ValueError):
        return 0


def _dedupe(albums: list[Album]) -> list[Album]:
    seen: set[tuple[str, str]] = set()
    out: list[Album] = []
    for album in albums:
        key = (_norm(album.title), _norm(album.artist))
        if not key[0] or key in seen:
            continue
        seen.add(key)
        out.append(album)
    return out


def _search_albums_itunes(artist: str,
                          fetcher: Callable[[str], str]) -> list[Album]:
    url = ("https://itunes.apple.com/search?term="
           + urllib.parse.quote_plus(artist)
           + "&media=music&entity=album&attribute=artistTerm&limit="
           + str(_api_limit(_ALBUM_SEARCH_LIMIT, 200)))
    try:
        payload = json.loads(fetcher(url) or "{}")
    except Exception:  # noqa: BLE001 - fetcher/network is hostile
        return []
    out: list[Album] = []
    for row in (payload or {}).get("results") or []:
        if not isinstance(row, dict):
            continue
        if row.get("wrapperType") != "collection":
            continue
        title = str(row.get("collectionName") or "")
        name = str(row.get("artistName") or "")
        if not title or not _artist_matches(name, artist):
            continue
        try:
            count = int(row.get("trackCount") or 0)
        except (TypeError, ValueError):
            count = 0
        out.append(Album(title=title, artist=name, source="itunes",
                         source_id=str(row.get("collectionId") or ""),
                         kind=_kind_for_title(title), track_count=count,
                         year=_year_of(row.get("releaseDate"))))
    return _dedupe(out)


def _search_albums_deezer(artist: str,
                          fetcher: Callable[[str], str]) -> list[Album]:
    url = ("https://api.deezer.com/search/album?q="
           + urllib.parse.quote_plus(f'artist:"{artist}"')
           + "&limit=" + str(_api_limit(_ALBUM_SEARCH_LIMIT, 100)))
    try:
        payload = json.loads(fetcher(url) or "{}")
    except Exception:  # noqa: BLE001 - fetcher/network is hostile
        return []
    out: list[Album] = []
    for row in (payload or {}).get("data") or []:
        if not isinstance(row, dict):
            continue
        title = str(row.get("title") or "")
        name = str((row.get("artist") or {}).get("name") or "")
        if not title or not _artist_matches(name, artist):
            continue
        try:
            count = int(row.get("nb_tracks") or 0)
        except (TypeError, ValueError):
            count = 0
        out.append(Album(title=title, artist=name, source="deezer",
                         source_id=str(row.get("id") or ""),
                         kind=_kind_for_title(title), track_count=count,
                         year=_year_of(row.get("release_date"))))
    return _dedupe(out)


def _search_albums_musicbrainz(artist: str,
                               fetcher: Callable[[str], str]
                               ) -> list[Album]:
    """Release groups for the artist — the source that covers the
    artists iTunes covers thinly (Afrobeats included). Keyless."""
    url = ("https://musicbrainz.org/ws/2/release-group/?query="
           + urllib.parse.quote_plus(f'artist:"{artist}"')
           + "&fmt=json&limit=" + str(_api_limit(_ALBUM_SEARCH_LIMIT, 100)))
    try:
        payload = json.loads(fetcher(url) or "{}")
    except Exception:  # noqa: BLE001 - fetcher/network is hostile
        return []
    out: list[Album] = []
    for row in (payload or {}).get("release-groups") or []:
        if not isinstance(row, dict):
            continue
        title = str(row.get("title") or "")
        credit = row.get("artist-credit") or []
        name = ""
        if isinstance(credit, list) and credit:
            first = credit[0] or {}
            name = str((first.get("artist") or {}).get("name") or "")
        if not title or not _artist_matches(name, artist):
            continue
        primary = str(row.get("primary-type") or "")
        kind = "album" if primary.lower() == "album" else "single"
        try:
            count = int(row.get("count") or 0)
        except (TypeError, ValueError):
            count = 0
        out.append(Album(title=title, artist=name,
                         source="musicbrainz",
                         source_id=str(row.get("id") or ""),
                         kind=kind, track_count=count,
                         year=_year_of(row.get("first-release-date"))))
    return _dedupe(out)


def _search_albums_theaudiodb(artist: str,
                              fetcher: Callable[[str], str]
                              ) -> list[Album]:
    """TheAudioDB album search — keyless on the public key."""
    url = ("https://www.theaudiodb.com/api/v1/json/"
           + _THEAUDIODB_KEY + "/searchalbum.php?s="
           + urllib.parse.quote_plus(artist))
    try:
        payload = json.loads(fetcher(url) or "{}")
    except Exception:  # noqa: BLE001 - fetcher/network is hostile
        return []
    out: list[Album] = []
    for row in (payload or {}).get("album") or []:
        if not isinstance(row, dict):
            continue
        title = str(row.get("strAlbum") or "")
        name = str(row.get("strArtist") or "")
        if not title or not _artist_matches(name, artist):
            continue
        try:
            count = int(row.get("intTracks") or 0)
        except (TypeError, ValueError):
            count = 0
        out.append(Album(title=title, artist=name,
                         source="theaudiodb",
                         source_id=str(row.get("idAlbum") or ""),
                         kind=_kind_for_title(title), track_count=count,
                         year=_year_of(row.get("intYearReleased"))))
    return _dedupe(out)


def _discogs_fetch(url: str, token: str) -> str:
    """GET a Discogs URL with the token (the public API wants one)."""
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": BROWSER_UA,
                          "Accept": "application/json",
                          "Authorization": f"Discogs token={token}"})
        with urllib.request.urlopen(req, timeout=_FETCH_TIMEOUT) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except Exception as exc:  # noqa: BLE001 - network is hostile
        _log.info("play_album: Discogs GET failed for %s: %s",
                  url[:80], exc)
        return ""


def _search_albums_discogs(artist: str,
                           fetcher: Callable[[str], str]
                           ) -> list[Album]:
    """Discogs release search — only called when a token is set
    (the public API wants one); the fetcher carries the auth."""
    url = ("https://api.discogs.com/database/search?q="
           + urllib.parse.quote_plus(artist)
           + "&type=release&per_page=" + str(_api_limit(_ALBUM_SEARCH_LIMIT, 100)))
    try:
        payload = json.loads(fetcher(url) or "{}")
    except Exception:  # noqa: BLE001 - fetcher/network is hostile
        return []
    out: list[Album] = []
    for row in (payload or {}).get("results") or []:
        if not isinstance(row, dict):
            continue
        title = str(row.get("title") or "")
        if " - " in title:
            name, _, title = title.partition(" - ")
        else:
            name = ""
        if not title or not _artist_matches(name, artist):
            continue
        out.append(Album(title=title, artist=name.strip(),
                         source="discogs",
                         source_id=str(row.get("id") or ""),
                         kind=_kind_for_title(title),
                         track_count=0,
                         year=_year_of(row.get("year"))))
    return _dedupe(out)


def search_albums(artist: str, *,
                  fetcher: Callable[[str], str] | None = None,
                  limit: int = _ALBUM_SEARCH_LIMIT,
                  discogs_token: str | None = None) -> list[Album]:
    """The artist's albums, full albums first in the list order the
    pick draws from — iTunes, Deezer, MusicBrainz and TheAudioDB
    merged and deduped (a source that finds nothing contributes
    nothing), Discogs merged in too when a token is set.  Never
    raises; [] when nothing is found or every fetch fails."""
    artist = (artist or "").strip()
    if not artist:
        return []
    fetch = fetcher or _default_fetch
    albums: list[Album] = []
    albums += _search_albums_itunes(artist, fetch)
    albums += _search_albums_deezer(artist, fetch)
    albums += _search_albums_musicbrainz(artist, fetch)
    albums += _search_albums_theaudiodb(artist, fetch)
    token = (discogs_token or os.environ.get("NM_DISCOGS_TOKEN", "")
             or "").strip()
    if token:
        discogs_fetch: Callable[[str], str] = fetch
        if fetcher is None:
            discogs_fetch = lambda url: _discogs_fetch(url, token)  # noqa: E731
        albums += _search_albums_discogs(artist, discogs_fetch)
    albums = _dedupe(albums)
    full = [a for a in albums if a.kind == "album"]
    singles = [a for a in albums if a.kind != "album"]
    eff_limit = int(limit) if limit else _ALBUM_SEARCH_LIMIT
    return take(full + singles, eff_limit)


def list_albums(artist: str, *,
                fetcher: Callable[[str], str] | None = None,
                discogs_token: str | None = None) -> list[Album]:
    """The artist's albums for a "list the albums" choice — the
    same merged search as :func:`search_albums`, unpicked.  Never
    raises."""
    return search_albums(artist, fetcher=fetcher,
                         discogs_token=discogs_token)


def _album_tracks_itunes(album: Album,
                         fetcher: Callable[[str], str]) -> list[AlbumTrack]:
    url = ("https://itunes.apple.com/lookup?id="
           + urllib.parse.quote_plus(album.source_id)
           + "&entity=song&limit=" + str(_api_limit(_TRACK_LOOKUP_LIMIT, 200)))
    try:
        payload = json.loads(fetcher(url) or "{}")
    except Exception:  # noqa: BLE001 - fetcher/network is hostile
        return []
    rows: list[AlbumTrack] = []
    for row in (payload or {}).get("results") or []:
        if not isinstance(row, dict):
            continue
        if row.get("wrapperType") != "track":
            continue
        title = str(row.get("trackName") or "")
        if not title:
            continue
        try:
            number = int(row.get("trackNumber") or 0)
        except (TypeError, ValueError):
            number = 0
        rows.append(AlbumTrack(number=number, title=title))
    rows.sort(key=lambda t: (t.number if t.number > 0 else 10 ** 6,
                             t.title))
    return rows


def _album_tracks_deezer(album: Album,
                         fetcher: Callable[[str], str]) -> list[AlbumTrack]:
    url = ("https://api.deezer.com/album/"
           + urllib.parse.quote_plus(album.source_id)
           + "/tracks?limit=" + str(_api_limit(_TRACK_LOOKUP_LIMIT, 100)))
    try:
        payload = json.loads(fetcher(url) or "{}")
    except Exception:  # noqa: BLE001 - fetcher/network is hostile
        return []
    rows: list[AlbumTrack] = []
    for row in (payload or {}).get("data") or []:
        if not isinstance(row, dict):
            continue
        title = str(row.get("title") or "")
        if not title:
            continue
        try:
            number = int(row.get("track_position") or 0)
        except (TypeError, ValueError):
            number = 0
        rows.append(AlbumTrack(number=number, title=title))
    rows.sort(key=lambda t: (t.number if t.number > 0 else 10 ** 6,
                             t.title))
    return rows




def album_tracks(album: Album, *,
                 fetcher: Callable[[str], str] | None = None
                 ) -> list[AlbumTrack]:
    """The album's tracks in album order. Never raises; [] when the
    lookup fails or the album comes back with no track list."""
    if album is None or not album.source_id:
        return []
    fetch = fetcher or _default_fetch
    if album.source == "deezer":
        return _album_tracks_deezer(album, fetch)
    if album.source == "musicbrainz":
        return _album_tracks_musicbrainz(album, fetch)
    if album.source == "theaudiodb":
        return _album_tracks_theaudiodb(album, fetch)
    if album.source == "discogs":
        token = os.environ.get("NM_DISCOGS_TOKEN", "").strip()
        discogs_fetch = (lambda url: _discogs_fetch(url, token)
                         if token and fetcher is None else fetch(url))
        return _album_tracks_discogs(album, discogs_fetch)
    return _album_tracks_itunes(album, fetch)


def _album_tracks_musicbrainz(album: Album,
                              fetcher: Callable[[str], str]
                              ) -> list[AlbumTrack]:
    """A MusicBrainz release-group's tracks: the group's first
    release, with its recordings.  The group id names the album;
    the release (with recordings) names the tracks."""
    url = ("https://musicbrainz.org/ws/2/release-group/"
           + urllib.parse.quote_plus(album.source_id)
           + "?inc=releases&fmt=json")
    try:
        payload = json.loads(fetcher(url) or "{}")
    except Exception:  # noqa: BLE001 - fetcher/network is hostile
        return []
    releases = (payload or {}).get("releases") or []
    release_id = ""
    if isinstance(releases, list) and releases:
        first = releases[0] or {}
        release_id = str(first.get("id") or "")
    if not release_id:
        return []
    url = ("https://musicbrainz.org/ws/2/release/"
           + urllib.parse.quote_plus(release_id)
           + "?inc=recordings&fmt=json")
    try:
        payload = json.loads(fetcher(url) or "{}")
    except Exception:  # noqa: BLE001 - fetcher/network is hostile
        return []
    rows: list[AlbumTrack] = []
    for medium in (payload or {}).get("media") or []:
        if not isinstance(medium, dict):
            continue
        for track in medium.get("tracks") or []:
            if not isinstance(track, dict):
                continue
            title = str((track.get("recording") or {}).get("title")
                        or track.get("title") or "")
            if not title:
                continue
            try:
                number = int(track.get("position") or 0)
            except (TypeError, ValueError):
                number = 0
            rows.append(AlbumTrack(number=number, title=title))
    rows.sort(key=lambda t: (t.number if t.number > 0 else 10 ** 6,
                             t.title))
    return rows


def _album_tracks_theaudiodb(album: Album,
                             fetcher: Callable[[str], str]
                             ) -> list[AlbumTrack]:
    url = ("https://www.theaudiodb.com/api/v1/json/"
           + _THEAUDIODB_KEY + "/track.php?m="
           + urllib.parse.quote_plus(album.source_id))
    try:
        payload = json.loads(fetcher(url) or "{}")
    except Exception:  # noqa: BLE001 - fetcher/network is hostile
        return []
    rows: list[AlbumTrack] = []
    for row in (payload or {}).get("track") or []:
        if not isinstance(row, dict):
            continue
        title = str(row.get("strTrack") or "")
        if not title:
            continue
        try:
            number = int(row.get("intTrackNumber") or 0)
        except (TypeError, ValueError):
            number = 0
        rows.append(AlbumTrack(number=number, title=title))
    rows.sort(key=lambda t: (t.number if t.number > 0 else 10 ** 6,
                             t.title))
    return rows


def _album_tracks_discogs(album: Album,
                          fetcher: Callable[[str], str]
                          ) -> list[AlbumTrack]:
    url = ("https://api.discogs.com/releases/"
           + urllib.parse.quote_plus(album.source_id))
    try:
        payload = json.loads(fetcher(url) or "{}")
    except Exception:  # noqa: BLE001 - fetcher/network is hostile
        return []
    keyed: list[tuple[tuple[str, int], AlbumTrack]] = []
    for row in (payload or {}).get("tracklist") or []:
        if not isinstance(row, dict):
            continue
        if str(row.get("type_") or "").lower() == "heading":
            continue
        title = str(row.get("title") or "")
        if not title:
            continue
        # Discogs positions are side + number ("A1", "B1"): the
        # side letter orders first, or B1 sorts before A2.
        pos = str(row.get("position") or "").strip().upper()
        side = "".join(c for c in pos if c.isalpha()) or "A"
        try:
            num = int("".join(c for c in pos if c.isdigit()) or 0)
        except ValueError:
            num = 0
        keyed.append(((side, num), AlbumTrack(number=num, title=title)))
    keyed.sort(key=lambda kv: (kv[0][0], kv[0][1], kv[1].title))
    rows = [t for _, t in keyed]
    for i, track in enumerate(rows, 1):
        if not track.number:
            track.number = i
    return rows


def _album_key(album: Album) -> tuple[str, str]:
    return (_norm(album.title), _norm(album.artist))


def pick_random_album(albums: list[Album], *,
                      rng: random.Random | None = None,
                      exclude: tuple[str, str] | None = None,
                      prefer_full: bool = True) -> Album | None:
    """A random album from *albums* — full albums preferred, singles
    only when the artist has no full album in the list (or when
    ``prefer_full`` is False, in which case singles join the pool
    on equal footing). The draw uses a runtime-seeded
    ``random.Random()`` unless the caller injects one (tests inject
    a seeded rng for determinism). Never a fixed seed in production:
    the same artist twice must be able to land on two different
    albums. *exclude* is one album key the draw must not return
    (the last-picked album for the artist) — when every album in
    the pool is excluded the pool is used whole, so a one-album
    artist still plays. None when the list is empty."""
    full = [a for a in (albums or []) if a.kind == "album"]
    pool = (full or list(albums or [])) if prefer_full \
        else list(albums or [])
    if not pool:
        return None
    if exclude is not None:
        rest = [a for a in pool if _album_key(a) != exclude]
        if rest:
            pool = rest
    return (rng or random.Random()).choice(pool)


def find_album_for_artist(artist: str, *,
                          fetcher: Callable[[str], str] | None = None,
                          rng: random.Random | None = None,
                          order: str = "in-order",
                          chat_key: str = "",
                          memory: AlbumMemory | None = None,
                          prefer_full: bool = True,
                          discogs_token: str = "") -> AlbumResult:
    artist = (artist or "").strip()
    if not artist:
        return AlbumResult(
            error="usage: /play L <artist> — pick a random album from "
                  "the artist and send every track in it.")
    albums = search_albums(artist, fetcher=fetcher,
                           discogs_token=discogs_token)
    if not albums:
        return AlbumResult(
            error=f"no albums found for {artist!r} — nothing to pick "
                  "from. Check the spelling, or try another artist.")
    last = _last_pick_for(artist, chat_key=chat_key, memory=memory)
    album = pick_random_album(albums, rng=rng, exclude=last,
                              prefer_full=prefer_full)
    if album is None:
        return AlbumResult(
            error=f"no albums found for {artist!r} — nothing to pick "
                  "from. Check the spelling, or try another artist.")
    _record_pick(artist, album, chat_key=chat_key, memory=memory)
    tracks = album_tracks(album, fetcher=fetcher)
    if not tracks:
        return AlbumResult(
            album=album,
            error=f"{album.title} by {album.artist} came back with no "
                  "track list — I won't guess the tracks. Try again "
                  "and I'll pick another album.")
    if (order or "in-order").strip().lower() in ("shuffled", "shuffle",
                                                 "random"):
        shuffled = list(tracks)
        (rng or random.Random()).shuffle(shuffled)
        tracks = shuffled
    return AlbumResult(album=album, tracks=tracks)


def order_tracks(tracks: list[AlbumTrack], *,
                order: str = "in-order",
                rng: random.Random | None = None) -> list[AlbumTrack]:
    """Tracks in the requested order: album order by default,
    shuffled when ``order`` is ``"shuffled"``. Never raises."""
    if (order or "in-order").strip().lower() in ("shuffled", "shuffle",
                                                 "random"):
        out = list(tracks)
        (rng or random.Random()).shuffle(out)
        return out
    return list(tracks)


def format_album_summary(album: Album, delivered: list[str],
                         missing: list[tuple[str, str]], *,
                         order: str = "in-order",
                         variant: str = "") -> str:
    """The final line for the album: what it is, how many tracks
    landed, and — for every track that didn't — its name and why."""
    total = len(delivered) + len(missing)
    order_word = ("shuffled" if (order or "").strip().lower()
                  in ("shuffled", "shuffle", "random")
                  else "in album order")
    lines = [f"🎵 {album.title} — {album.artist}",
             f"{len(delivered)} of {total} track"
             f"{'s' if total != 1 else ''} sent, {order_word}."
             + (f" ({variant} version)" if variant else "")]
    if missing:
        lines.append(f"missing ({len(missing)}):")
        for title, why in missing:
            why = " ".join((why or "couldn't download it").split())[:120]
            lines.append(f"  - {title} — {why}")
    return "\n".join(lines)
