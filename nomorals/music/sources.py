"""External music sources wired into :class:`UnifiedSearch <nomorals.music.search.UnifiedSearch>`.

This is the layer the earlier "4 live sources" count missed: main
already wires a whole download chain in
:mod:`nomorals.media.sources` (MP3.pm included — the user was right),
plus a Radio Browser client in :mod:`nomorals.music_sources.radio`.
Those are adapted here, not duplicated.  On top of them this module
wires the sources main never had, each as a real search and/or
download path — never a registry row pretending to be one:

* free/keyless web sources: ccMixter, IMSLP, Audius, Mixcloud,
  TheAudioDB (metadata, public key), Radio Browser (streams)
* key/token-gated: Freesound, Last.fm, Discogs — registered only
  when their key is set; otherwise absent from search and named
  in :func:`source_status`
* account-gated stores/pools (Qobuz, Beatport, 7digital, Traxsource,
  Juno Download, HDtracks, DJcity, BPM Supreme, BeatSource): no
  public search API exists for these, so there is nothing honest to
  register — they stay purchase/membership plans in the registry
  and are listed in :func:`source_status` as gated, never faked

Every source fn is ``(query, limit) -> [Track]``, never raises, and
has its own timeout: a dead source contributes nothing and is named
in the search report instead of killing the search (the
UnifiedSearch pattern).  HTTP goes through injectable fetch
callables so tests run against stub transports.  No hard caps:
``limit`` is caller-controlled (``None`` = the source's own
default); the library and downloads are uncapped elsewhere.
"""

from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request
from typing import Any, Callable

from .track import Track, parse_artist_title

__all__ = [
    "external_sources", "source_status", "media_source_fn",
    "MEDIA_SOURCES", "NEW_SOURCES", "GATED_API_SOURCES",
    "GATED_STORES", "SOURCE_TIMEOUT",
    "ccmixter_search", "imslp_search", "theaudiodb_search",
    "audius_search", "mixcloud_search", "radio_browser_search",
    "freesound_search", "lastfm_search", "discogs_search",
]

#: Per-source HTTP timeout (seconds) for the sources owned here.
#: The media-chain adapters keep their own 20 s timeout.
SOURCE_TIMEOUT = 15.0

_BROWSER_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

#: ``nomorals.media.sources`` classes adapted into UnifiedSearch,
#: in fan-out order (mp3.pm first — the owner's pinned order on main).
MEDIA_SOURCES: tuple[str, ...] = (
    "mp3pm", "mp3juice", "netnaija", "loadedhitz", "notjustok",
    "tooxclusive", "mdundo", "audiomack", "bandcamp", "archiveorg",
    "jamendo", "fma", "jiosaavn", "boomplay", "itunes", "deezer",
    "musicbrainz", "openverse", "wikimedia",
)

#: Sources first wired here (not on main at all).
NEW_SOURCES: tuple[str, ...] = (
    "ccmixter", "imslp", "audius", "theaudiodb", "mixcloud",
    "radio-browser",
)

#: Key/token-gated API sources: registered only when configured.
#: (env var, setup hint)
GATED_API_SOURCES: dict[str, tuple[str, str]] = {
    "freesound": ("NM_FREESOUND_TOKEN",
                  "free token at freesound.org/apiv2/apply — "
                  "set NM_FREESOUND_TOKEN"),
    "lastfm": ("NM_LASTFM_API_KEY",
               "free API key at last.fm/api/account/create — "
               "set NM_LASTFM_API_KEY"),
    "discogs": ("NM_DISCOGS_TOKEN",
                "personal access token at discogs.com/settings/developers — "
                "set NM_DISCOGS_TOKEN"),
}

#: Account-gated stores / DJ pools: no public search API exists,
#: so there is nothing to register — purchase/membership plans in
#: the registry (see docs/MUSIC_SOURCES.md), listed here so the
#: status surface can name them instead of silently omitting them.
GATED_STORES: dict[str, str] = {
    "qobuz": "account + partner app id — no public search API",
    "beatport": "account — no public search API (partner only)",
    "7digital": "account + API key — partner API, no public signup",
    "traxsource": "account — no public search API",
    "juno_download": "account — no public search API",
    "hdtracks": "account — no public search API",
    "djcity": "DJ-pool membership — no public search API",
    "bpm_supreme": "DJ-pool membership — no public search API",
    "beatsource": "DJ-pool membership — no public search API",
}

_AUDIO_EXTS = (".mp3", ".flac", ".ogg", ".oga", ".wav", ".m4a",
               ".aac", ".opus")


# ── HTTP (injectable for tests) ──────────────────────────────────────

def _http_text(url: str, timeout: float = SOURCE_TIMEOUT) -> str:
    """GET ``url`` as text; ``""`` on any failure.  Never raises."""
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": _BROWSER_UA,
                          "Accept": "application/json, text/html"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except Exception:  # noqa: BLE001 - network is hostile
        return ""


def _http_json(url: str, timeout: float = SOURCE_TIMEOUT) -> Any | None:
    """GET ``url`` as JSON; ``None`` on any failure.  Never raises."""
    raw = _http_text(url, timeout=timeout)
    if not raw:
        return None
    try:
        return json.loads(raw)
    except Exception:  # noqa: BLE001
        return None


def _safe_text(fetch: Any, url: str) -> str:
    """Call an injected text fetch; ``""`` when it raises."""
    try:
        return fetch(url) or ""
    except Exception:  # noqa: BLE001 - a dead source degrades, never raises
        return ""


def _safe_json(fetch: Any, url: str) -> Any | None:
    """Call an injected JSON fetch; ``None`` when it raises."""
    try:
        return fetch(url)
    except Exception:  # noqa: BLE001 - a dead source degrades, never raises
        return None


def _limit_or(limit: int | None, default: int) -> int:
    if limit is None:
        return default
    return max(1, int(limit))


# ── media-chain adapters (main's already-wired sources) ──────────────

def _asset_class(candidate: Any, source_name: str) -> str:
    """What the candidate's audio actually is: full | preview | metadata | page.

    Read off the candidate itself, not the source's name: a direct
    media file is ``full``; a ~30 s preview field is ``preview``; a
    record with no downloadable audio is ``metadata``; a bare page
    URL (download depends on yt-dlp extraction) is ``page``.
    """
    extra = getattr(candidate, "extra", None) or {}
    if extra.get("preview_only") or source_name in ("itunes", "deezer"):
        return "preview"
    if not getattr(candidate, "downloadable", True):
        return "metadata"
    direct = str(getattr(candidate, "direct_url", "") or "")
    url = str(getattr(candidate, "url", "") or "")
    if direct and direct != url:
        return "full"
    if direct and (direct.lower().endswith(_AUDIO_EXTS)
                   or "/download/" in direct or "/stream/" in direct):
        return "full"
    if direct:
        return "full"
    return "page"


def _candidate_to_track(candidate: Any) -> Track:
    """One :class:`media.sources.SourceCandidate` -> :class:`Track`."""
    name = str(getattr(candidate, "source", "") or "")
    asset = _asset_class(candidate, name)
    extra_in = dict(getattr(candidate, "extra", None) or {})
    direct = str(getattr(candidate, "direct_url", "") or "")
    page = str(getattr(candidate, "url", "") or "")
    preview = direct if asset == "preview" else ""
    track = Track(
        title=str(getattr(candidate, "title", "") or ""),
        artist=str(getattr(candidate, "artist", "") or ""),
        album=str(extra_in.get("album") or ""),
        duration_s=float(getattr(candidate, "duration", 0) or 0),
        source=name,
        url=page,
        preview_url=preview,
        art_url=str(extra_in.get("image") or extra_in.get("art") or ""),
        extra={"asset_class": asset,
               "direct_url": direct if asset == "full" else "",
               "note": str(extra_in.get("note") or ""),
               "page": page,
               "licence": str(extra_in.get("license")
                              or extra_in.get("licence") or "")},
    )
    if asset == "full":
        # The downloader fetches direct_url first (see download.py);
        # keep the page as the track URL for identity.
        track.extra["direct_url"] = direct
    return track


def media_source_fn(source: Any) -> Callable[[str, int | None], list[Track]]:
    """Adapt one ``media.sources`` source instance (or zero-arg factory) to a SourceFn.

    A dead source returns [] — never raises, never blocks the fan-out.
    """
    def search(query: str, limit: int | None = None) -> list[Track]:
        try:
            inst = source() if callable(source) else source
            found = inst.search(query, _limit_or(limit, 8)) or []
        except Exception:  # noqa: BLE001 - one dead source
            return []
        out: list[Track] = []
        for cand in found:
            try:
                out.append(_candidate_to_track(cand))
            except Exception:  # noqa: BLE001 - one bad row
                continue
        return out

    return search


def _media_source_classes() -> dict[str, Any]:
    """Name -> media.sources class (lazy import: media is L4)."""
    from ..media import sources as media_sources

    return {
        "mp3pm": media_sources.MP3PMSource,
        "mp3juice": media_sources.MP3JuiceSource,
        "netnaija": media_sources.NetNaijaSource,
        "loadedhitz": media_sources.LoadedHitzSource,
        "notjustok": media_sources.NotJustOkSource,
        "tooxclusive": media_sources.TooXclusiveSource,
        "mdundo": media_sources.MdundoSource,
        "audiomack": media_sources.AudiomackSource,
        "bandcamp": media_sources.BandcampSource,
        "archiveorg": media_sources.ArchiveOrgSource,
        "jamendo": media_sources.JamendoSource,
        "fma": media_sources.FMASource,
        "jiosaavn": media_sources.JioSaavnSource,
        "boomplay": media_sources.BoomplaySource,
        "itunes": media_sources.ITunesSource,
        "deezer": media_sources.DeezerSource,
        "musicbrainz": media_sources.MusicBrainzSource,
        "openverse": media_sources.OpenverseSource,
        "wikimedia": media_sources.WikimediaSource,
    }


# ── new keyless sources ──────────────────────────────────────────────

def ccmixter_search(query: str, limit: int | None = None, *,
                    fetch_json: Any = None,
                    fetch_text: Any = None) -> list[Track]:
    """ccMixter — Creative Commons catalogue, keyless JSON API.

    Search returns upload rows; the direct MP3/FLAC link lives on
    the upload's file page, so the first few pages are fetched
    (capped at 3 per search) and the media link read off them.
    Verified live 2026-12-10.
    """
    fetch_json = fetch_json or _http_json
    fetch_text = fetch_text or _http_text
    q = (query or "").strip()
    if not q:
        return []
    n = _limit_or(limit, 8)
    url = ("https://ccmixter.org/api/query?f=json&search="
           + urllib.parse.quote_plus(q)
           + f"&limit={n}")
    payload = _safe_json(fetch_json, url)
    rows = payload if isinstance(payload, list) else []
    out: list[Track] = []
    fetched = 0
    for row in rows[:n]:
        if not isinstance(row, dict):
            continue
        user = str(row.get("user_name") or "")
        upload_id = row.get("upload_id")
        title = str(row.get("upload_name") or q)
        page = (f"https://ccmixter.org/files/{user}/{upload_id}"
                if user and upload_id else "")
        direct = ""
        if page and fetched < 3:
            # Page fetches are capped at 3 per search; rows past
            # the cap still identify the track via their page.
            fetched += 1
            html = _safe_text(fetch_text, page).replace("\\/", "/")
            m = re.search(r"https://ccmixter\.org/content/[^\"'\s<>]+"
                          r"\.(?:mp3|flac)", html or "")
            if m:
                direct = m.group(0)
        out.append(Track(
            title=title, artist=user, source="ccmixter", url=page,
            extra={"asset_class": "full" if direct else "page",
                   "direct_url": direct,
                   "licence": "Creative Commons — see upload page",
                   "page": page}))
    return out


def _imslp_split_title(raw: str) -> tuple[str, str]:
    """``"Work (Composer, First Last)"`` -> (title, composer)."""
    m = re.match(r"^(?P<title>.+?)\s*\((?P<artist>[^()]+)\)\s*$",
                 (raw or "").strip())
    if not m:
        return (raw or "").strip(), ""
    return m.group("title").strip(), m.group("artist").strip()


def imslp_search(query: str, limit: int | None = None, *,
                 fetch_json: Any = None,
                 fetch_text: Any = None) -> list[Track]:
    """IMSLP — public-domain scores/recordings, keyless MediaWiki API.

    Search finds work pages; the MP3 links live on the work page
    (``ks*.imslp.org/files/imglnks/...mp3``, JSON-escaped in the
    HTML), so the first few work pages are fetched (capped at 3
    per search).  Verified live 2026-12-10.
    """
    fetch_json = fetch_json or _http_json
    fetch_text = fetch_text or _http_text
    q = (query or "").strip()
    if not q:
        return []
    n = _limit_or(limit, 8)
    url = ("https://imslp.org/api.php?action=query&list=search"
           "&srsearch=" + urllib.parse.quote_plus(q)
           + "&srnamespace=0&format=json"
           + f"&srlimit={n}")
    payload = _safe_json(fetch_json, url) or {}
    rows = ((payload.get("query") or {}).get("search") or [])
    out: list[Track] = []
    fetched = 0
    for row in rows[:n]:
        if not isinstance(row, dict):
            continue
        raw_title = str(row.get("title") or "")
        if not raw_title:
            continue
        title, artist = _imslp_split_title(raw_title)
        page = ("https://imslp.org/wiki/"
                + urllib.parse.quote(raw_title))
        direct = ""
        if fetched < 3:
            fetched += 1
            html = _safe_text(fetch_text, page).replace("\\/", "/")
            m = re.search(
                r"https?://[a-z0-9]+\.imslp\.org/files/imglnks/"
                r"[^\"'\s<>]+\.mp3", html or "")
            if m:
                direct = m.group(0).replace("\\/", "/")
        out.append(Track(
            title=title, artist=artist, source="imslp", url=page,
            extra={"asset_class": "full" if direct else "page",
                   "direct_url": direct,
                   "licence": "Public domain",
                   "page": page}))
    return out


def theaudiodb_search(query: str, limit: int | None = None, *,
                      fetch_json: Any = None,
                      api_key: str | None = None) -> list[Track]:
    """TheAudioDB — metadata/identity, no audio.

    Public key ``123`` (the long-documented free key ``2`` is dead
    — verified 2026-12-10: it answers ``{"Message":"Not found"}``).
    Override with ``NM_THEAUDIODB_API_KEY``.  The query is split
    artist/title when it parses that way; otherwise the whole query
    is treated as the artist.
    """
    fetch_json = fetch_json or _http_json
    q = (query or "").strip()
    if not q:
        return []
    n = _limit_or(limit, 8)
    key = (api_key or os.environ.get("NM_THEAUDIODB_API_KEY")
           or "123").strip()
    artist, title = parse_artist_title(q)
    params = {"s": artist or q}
    if title and artist:
        params["t"] = title
    url = ("https://www.theaudiodb.com/api/v1/json/"
           + urllib.parse.quote_plus(key)
           + "/searchtrack.php?" + urllib.parse.urlencode(params))
    payload = _safe_json(fetch_json, url) or {}
    out: list[Track] = []
    for row in (payload.get("track") or [])[:n]:
        if not isinstance(row, dict):
            continue
        dur_ms = row.get("intDuration")
        out.append(Track(
            title=str(row.get("strTrack") or ""),
            artist=str(row.get("strArtist") or ""),
            album=str(row.get("strAlbum") or ""),
            duration_s=float(dur_ms) / 1000.0 if dur_ms else 0.0,
            genre=str(row.get("strGenre") or ""),
            source="theaudiodb",
            url="",
            art_url=str(row.get("strTrackThumb") or ""),
            extra={"asset_class": "metadata",
                   "direct_url": "",
                   "licence": "",
                   "note": "TheAudioDB — identity only, no audio"}))
    return out


def audius_search(query: str, limit: int | None = None, *,
                  fetch_json: Any = None) -> list[Track]:
    """Audius — artist-uploaded tracks, keyless discovery API.

    Search returns rows with a permalink page and a stream URL
    (``/v1/tracks/{id}/stream``); the stream is the full track.
    Verified live 2026-12-10.
    """
    fetch_json = fetch_json or _http_json
    q = (query or "").strip()
    if not q:
        return []
    n = _limit_or(limit, 8)
    base = "https://discoveryprovider.audius.co"
    url = (f"{base}/v1/tracks/search?query="
           + urllib.parse.quote_plus(q)
           + f"&limit={n}&app_name=nomorals")
    payload = _safe_json(fetch_json, url) or {}
    out: list[Track] = []
    for row in (payload.get("data") or [])[:n]:
        if not isinstance(row, dict):
            continue
        user = row.get("user") or {}
        artist = (str(user.get("handle") or "")
                  if isinstance(user, dict) else "")
        permalink = str(row.get("permalink") or "")
        page = ("https://audius.co" + permalink) if permalink else ""
        track_id = str(row.get("id") or "")
        streamable = bool(row.get("is_streamable", True))
        direct = ""
        if track_id and streamable:
            direct = (f"{base}/v1/tracks/{track_id}/stream"
                      "?app_name=nomorals")
        art = row.get("artwork") or {}
        art_url = ""
        if isinstance(art, dict):
            art_url = str(art.get("150x150") or art.get("480x480")
                          or art.get("1000x1000") or "")
        out.append(Track(
            title=str(row.get("title") or ""),
            artist=artist,
            duration_s=float(row.get("duration") or 0),
            genre=str(row.get("genre") or ""),
            source="audius",
            url=page,
            art_url=art_url,
            extra={"asset_class": "full" if direct else "page",
                   "direct_url": direct,
                   "licence": str(row.get("license") or ""),
                   "page": page}))
    return out


def mixcloud_search(query: str, limit: int | None = None, *,
                    fetch_json: Any = None) -> list[Track]:
    """Mixcloud — DJ mixes / radio shows, keyless search API.

    Cloudcasts, not single tracks: the page URL is the handle and
    yt-dlp's mixcloud extractor does the audio.  Verified live
    2026-12-10.
    """
    fetch_json = fetch_json or _http_json
    q = (query or "").strip()
    if not q:
        return []
    n = _limit_or(limit, 8)
    url = ("https://api.mixcloud.com/search/?q="
           + urllib.parse.quote_plus(q)
           + f"&type=cloudcast&limit={n}")
    payload = _safe_json(fetch_json, url) or {}
    out: list[Track] = []
    for row in (payload.get("data") or [])[:n]:
        if not isinstance(row, dict):
            continue
        user = row.get("user") or {}
        artist = (str(user.get("name") or "")
                  if isinstance(user, dict) else "")
        out.append(Track(
            title=str(row.get("name") or ""),
            artist=artist,
            duration_s=float(row.get("audio_length") or 0),
            source="mixcloud",
            url=str(row.get("url") or ""),
            extra={"asset_class": "page",
                   "direct_url": "",
                   "note": "Mixcloud cloudcast — audio via yt-dlp",
                   "page": str(row.get("url") or "")}))
    return out


def radio_browser_search(query: str, limit: int | None = None, *,
                         client: Any = None) -> list[Track]:
    """Radio Browser — live radio stations as playable tracks.

    Adapts the already-wired :class:`music_sources.radio.RadioBrowserClient`
    (community directory, keyless) into UnifiedSearch: a station is
    a track whose URL is its stream.  Search is by station name.
    """
    q = (query or "").strip()
    if not q:
        return []
    try:
        if client is None:
            from ..music_sources.radio import RadioBrowserClient
            client = RadioBrowserClient()
        stations = client.search(q, limit=_limit_or(limit, 20)) or []
    except Exception:  # noqa: BLE001 - one dead source
        return []
    out: list[Track] = []
    for st in stations:
        tags = ", ".join(getattr(st, "genres", None) or [])
        artist = " · ".join(p for p in
                            [getattr(st, "country", "") or "", tags]
                            if p)
        out.append(Track(
            title=getattr(st, "name", "") or "",
            artist=artist,
            source="radio-browser",
            url=getattr(st, "stream_url", "") or "",
            extra={"asset_class": "page",
                   "direct_url": getattr(st, "stream_url", "") or "",
                   "note": "Radio Browser — live stream",
                   "station_id": getattr(st, "id", "") or ""}))
    return out


# ── key/token-gated API sources ──────────────────────────────────────

def freesound_search(query: str, limit: int | None = None, *,
                     fetch_json: Any = None,
                     token: str | None = None) -> list[Track]:
    """Freesound — CC sounds, token-gated search, preview audio.

    Needs ``NM_FREESOUND_TOKEN`` (free at freesound.org/apiv2/apply).
    Returns preview clips; the full sound downloads from its page
    (yt-dlp's freesound extractor) or the apiv2 download endpoint.
    Unconfigured it returns [] — it is only registered when the
    token is set (see :func:`external_sources`).
    """
    fetch_json = fetch_json or _http_json
    tok = (token or os.environ.get("NM_FREESOUND_TOKEN") or "").strip()
    q = (query or "").strip()
    if not tok or not q:
        return []
    n = _limit_or(limit, 8)
    url = ("https://freesound.org/apiv2/search/text/?query="
           + urllib.parse.quote_plus(q)
           + "&token=" + urllib.parse.quote_plus(tok)
           + "&fields=id,name,username,duration,previews,url"
           + f"&page_size={n}")
    payload = _safe_json(fetch_json, url) or {}
    out: list[Track] = []
    for row in (payload.get("results") or [])[:n]:
        if not isinstance(row, dict):
            continue
        previews = row.get("previews") or {}
        preview = (str(previews.get("preview-hq-mp3") or "")
                   if isinstance(previews, dict) else "")
        out.append(Track(
            title=str(row.get("name") or ""),
            artist=str(row.get("username") or ""),
            duration_s=float(row.get("duration") or 0),
            source="freesound",
            url=str(row.get("url") or ""),
            preview_url=preview,
            extra={"asset_class": "preview",
                   "direct_url": "",
                   "licence": "Creative Commons — see sound page",
                   "note": "Freesound — preview; full sound via page"}))
    return out


def lastfm_search(query: str, limit: int | None = None, *,
                  fetch_json: Any = None,
                  api_key: str | None = None) -> list[Track]:
    """Last.fm — metadata/identity, API-key-gated.

    Needs ``NM_LASTFM_API_KEY`` (free at last.fm/api/account/create).
    No audio: Last.fm is a catalogue, never a download source.
    Unconfigured it returns [].
    """
    fetch_json = fetch_json or _http_json
    key = (api_key or os.environ.get("NM_LASTFM_API_KEY") or "").strip()
    q = (query or "").strip()
    if not key or not q:
        return []
    n = _limit_or(limit, 8)
    url = ("https://ws.audioscrobbler.com/2.0/?method=track.search"
           "&track=" + urllib.parse.quote_plus(q)
           + "&api_key=" + urllib.parse.quote_plus(key)
           + f"&format=json&limit={n}")
    payload = _safe_json(fetch_json, url) or {}
    matches = ((payload.get("results") or {}).get("trackmatches")
               or {})
    out: list[Track] = []
    for row in (matches.get("track") or [])[:n]:
        if not isinstance(row, dict):
            continue
        images = row.get("image") or []
        art = ""
        if isinstance(images, list) and images:
            last = images[-1]
            art = str(last.get("#text") or "") \
                if isinstance(last, dict) else ""
        out.append(Track(
            title=str(row.get("name") or ""),
            artist=str(row.get("artist") or ""),
            source="lastfm",
            url=str(row.get("url") or ""),
            art_url=art,
            extra={"asset_class": "metadata",
                   "direct_url": "",
                   "note": "Last.fm — identity only, no audio"}))
    return out


def discogs_search(query: str, limit: int | None = None, *,
                   fetch_json: Any = None,
                   token: str | None = None) -> list[Track]:
    """Discogs — release metadata/identity, token-gated.

    Needs ``NM_DISCOGS_TOKEN`` (personal access token at
    discogs.com/settings/developers).  No audio: a catalogue,
    never a download source.  Unconfigured it returns [].
    """
    fetch_json = fetch_json or _http_json
    tok = (token or os.environ.get("NM_DISCOGS_TOKEN") or "").strip()
    q = (query or "").strip()
    if not tok or not q:
        return []
    n = _limit_or(limit, 8)
    url = ("https://api.discogs.com/database/search?q="
           + urllib.parse.quote_plus(q)
           + "&type=release&token=" + urllib.parse.quote_plus(tok)
           + f"&per_page={n}")
    payload = _safe_json(fetch_json, url) or {}
    out: list[Track] = []
    for row in (payload.get("results") or [])[:n]:
        if not isinstance(row, dict):
            continue
        title = str(row.get("title") or "")
        artist, name = parse_artist_title(title)
        uri = str(row.get("uri") or "")
        page = ("https://www.discogs.com" + uri) if uri else ""
        out.append(Track(
            title=name or title,
            artist=artist,
            year=str(row.get("year") or ""),
            genre=", ".join(row.get("genre") or [])
            if isinstance(row.get("genre"), list) else "",
            source="discogs",
            url=page,
            art_url=str(row.get("cover_image") or ""),
            extra={"asset_class": "metadata",
                   "direct_url": "",
                   "note": "Discogs — release identity only"}))
    return out


# ── registry: what is wired, what is gated, what is not ──────────────

def external_sources(*, fetch_json: Any = None,
                     fetch_text: Any = None) -> dict[str, Callable]:
    """The source map this module adds to :func:`default_sources`.

    Gated API sources join only when their credential is set —
    the same pattern as Spotify unlinked.  Everything here never
    raises; a dead source just returns [].
    """
    sources: dict[str, Callable] = {}
    classes = _media_source_classes()
    for name in MEDIA_SOURCES:
        cls = classes.get(name)
        if cls is not None:
            sources[name] = media_source_fn(cls)

    def _ccmixter(q: str, limit: int | None) -> list[Track]:
        return ccmixter_search(q, limit, fetch_json=fetch_json,
                               fetch_text=fetch_text)

    def _imslp(q: str, limit: int | None) -> list[Track]:
        return imslp_search(q, limit, fetch_json=fetch_json,
                            fetch_text=fetch_text)

    def _theaudiodb(q: str, limit: int | None) -> list[Track]:
        return theaudiodb_search(q, limit, fetch_json=fetch_json)

    def _audius(q: str, limit: int | None) -> list[Track]:
        return audius_search(q, limit, fetch_json=fetch_json)

    def _mixcloud(q: str, limit: int | None) -> list[Track]:
        return mixcloud_search(q, limit, fetch_json=fetch_json)

    def _radio(q: str, limit: int | None) -> list[Track]:
        return radio_browser_search(q, limit)

    sources["ccmixter"] = _ccmixter
    sources["imslp"] = _imslp
    sources["theaudiodb"] = _theaudiodb
    sources["audius"] = _audius
    sources["mixcloud"] = _mixcloud
    sources["radio-browser"] = _radio

    gated = {"freesound": freesound_search, "lastfm": lastfm_search,
             "discogs": discogs_search}
    for name, fn in gated.items():
        env_var, _hint = GATED_API_SOURCES[name]
        if os.environ.get(env_var, "").strip():
            def _gated(q: str, limit: int | None, _fn=fn) -> list[Track]:
                return _fn(q, limit, fetch_json=fetch_json)
            sources[name] = _gated
    return sources


def source_status() -> list[dict[str, Any]]:
    """One row per wired or gated source: wired? configured? how?

    The honest count — no registry row counts here, only sources
    with a real search/download path, plus the gated ones with
    their exact setup step.
    """
    rows: list[dict[str, Any]] = []
    for name in MEDIA_SOURCES:
        detail = "live search + download (media chain)"
        configured = True
        if name == "jamendo":
            configured = bool(
                os.environ.get("NM_JAMENDO_CLIENT_ID", "").strip())
            detail = ("live search + full download — needs "
                      "NM_JAMENDO_CLIENT_ID (free at "
                      "devportal.jamendo.com)" if configured else
                      "UNCONFIGURED — needs NM_JAMENDO_CLIENT_ID "
                      "(free at devportal.jamendo.com)")
        if name in ("itunes", "deezer"):
            detail = "live search — 30 s previews only, no full track"
        if name in ("boomplay", "musicbrainz"):
            detail = "live search — identity only, no audio"
        if name == "fma":
            detail = "live search — identity only, no direct audio"
        if name == "jiosaavn":
            detail = ("live search — identity; full audio needs the "
                      "token exchange (yt-dlp jiosaavn extractor)")
        if name == "audiomack":
            detail = ("live search — identity; audio is login/premium, "
                      "yt-dlp audiomack extractor currently broken "
                      "per main's probe")
        rows.append({"id": name, "kind": "media-chain",
                     "wired": True, "configured": configured,
                     "detail": detail})
    for name in NEW_SOURCES:
        detail = {
            "ccmixter": "live search + full CC download",
            "imslp": "live search + full public-domain download",
            "audius": "live search + full stream",
            "theaudiodb": "live search — identity only (public key 123)",
            "mixcloud": "live search — mixes via yt-dlp",
            "radio-browser": "live station search + stream",
        }[name]
        rows.append({"id": name, "kind": "new",
                     "wired": True, "configured": True,
                     "detail": detail})
    for name, (env_var, hint) in GATED_API_SOURCES.items():
        configured = bool(os.environ.get(env_var, "").strip())
        rows.append({"id": name, "kind": "gated-api",
                     "wired": True, "configured": configured,
                     "detail": ("live search (gated)" if configured
                                else f"UNCONFIGURED — {hint}")})
    for name, why in GATED_STORES.items():
        rows.append({"id": name, "kind": "gated-store",
                     "wired": False, "configured": False,
                     "detail": f"not wired — {why}"})
    return rows
