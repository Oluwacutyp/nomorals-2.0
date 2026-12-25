"""Lyrics for played tracks — fetched live, never generated.

Sources, in order (first hit wins):

* lrclib (https://lrclib.net) — the open synced-lyrics service: one
  ``GET /api/get?artist_name=…&track_name=…`` returns the track's
  plain lyrics AND its synced lyrics (``[mm:ss.xx]`` line
  timestamps) in a single JSON record. No key, no auth, no account.
* lyrics.ovh (https://api.lyrics.ovh) — ``GET /v1/{artist}/{title}``
  returns ``{"lyrics": "..."}`` for the track. No key, no auth.
  Plain lyrics only (no synced lines) — the lyric video falls back
  to estimated, beat-snapped timings for these, labelled as such.
* Genius (https://api.genius.com) — KEYED (``NM_GENIUS_API_KEY``,
  the client access token from genius.com/api-clients): the search
  API finds the track, then the song page is read for its lyrics
  (the API itself never returns lyric text). The page is
  Cloudflare-gated from some boxes — a found track whose page
  cannot be read is reported honestly, never faked.
* Musixmatch (https://api.musixmatch.com) — KEYED
  (``NM_MUSIXMATCH_API_KEY``): ``matcher.lyrics.get`` returns the
  full lyric body; the commercial-use disclaimer footer is stripped.
* Vagalume (https://api.vagalume.com.br) — KEYED
  (``NM_VAGALUME_API_KEY``): ``search.php`` returns the lyric text.
* notjustok (https://notjustok.com) — Naija lyrics pages, no key:
  the lyrics live in centred ``<p>`` blocks after the
  "<Artist> - <Title> Lyrics" header, ``<br>``-separated. The page
  is only accepted when its ``<title>`` says it is this song's
  lyrics. Verified live 2026-12-02 (T.I Blaze "Lose My Mind",
  2Baba "Kogbagidi").

Keyed sources are rungs that activate when the owner provisions
the key and degrade honestly without it: a missing key skips the
source with no HTTP call, and the skip is recorded — the all-miss
answer names what was tried AND which keys are missing, never
silently pretending the source was tried. Two web pages were
checked and NOT wired: genius.com and musixmatch.com song pages
both answer 403 (bot wall) from this box, and afrobeatsglobal
answers 403 too — the keyed APIs above are the working routes
to those catalogues.

The registry lists lrclib as metadata-only
(`nomorals/music_sources/registry.py:582`) — the fetch itself lives
here, because nothing in the repo fetched lyrics for a played track
before this module.

``fetch_lyrics`` never raises: a dead network, a 404, or an
instrumental track all come back as an honest ``LyricsResult`` with
``ok=False`` and the reason, never a crash and never placeholder
lyrics. Lyrics come ONLY from these real sources — never invented:
the owner requires zero mistakes across languages, and generation
cannot guarantee that. When no source has them, the answer says so.
Synced lines convert to timed word dicts
(:func:`synced_words`) for the motion-studio lyric renderer — each
word splits its line's synced window evenly, and the words carry
``timing_source="lrclib-synced"`` so the provenance is visible in
the render ledger (the LINE window is synced; the within-line word
split is an even split of that window — the sync spot-check is at
line level).
"""

from __future__ import annotations

import html
import json
import os
import re
import time
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field

from ..core.limits import register_cap

LRCLIB_BASE = "https://lrclib.net/api"
LYRICS_OVH_BASE = "https://api.lyrics.ovh/v1"
GENIUS_API_BASE = "https://api.genius.com"
MUSIXMATCH_API_BASE = "https://api.musixmatch.com/ws/1.1"
VAGALUME_API_BASE = "https://api.vagalume.com.br"
NOTJUSTOK_BASE = "https://notjustok.com/lyrics"
_USER_AGENT = "Devon/devon-music-engine (lyrics lookup)"
_BROWSER_UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
               "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
_TIMEOUT_S = 15.0
_CACHE_TTL_S = 3600.0
#: Lyrics cached in memory. Registered cap (slice 24);
#: 0 = unlimited (unbounded cache).
_CACHE_MAX = register_cap(
    "NM_MEDIA_LYRICS_CACHE_MAX", 200, area="media",
    what="most lyrics cached in memory (0 = unlimited)",
)
_MUSIXMATCH_DISCLAIMER = ("******* This Lyrics is NOT for Commercial use *******")

_LRC_RE = re.compile(
    r"^\s*\[(?P<mm>\d+):(?P<ss>\d{1,2})(?:[.:](?P<frac>\d{1,3}))?\]\s*(?P<text>.*)$"
)

_cache: dict[tuple[str, str], tuple[float, LyricsResult]] = {}


@dataclass
class LyricsResult:
    """One lyrics lookup. ``ok`` is False when nothing usable came back."""

    ok: bool = False
    title: str = ""
    artist: str = ""
    plain_lines: list[str] = field(default_factory=list)
    synced_lines: list[tuple[float, str]] = field(default_factory=list)
    duration: float = 0.0
    instrumental: bool = False
    source: str = "lrclib"
    reason: str = ""
    attempted: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)

    @property
    def synced(self) -> bool:
        """True when timed lines exist — the lyric video can sync to them."""
        return bool(self.synced_lines)

    @property
    def plain_text(self) -> str:
        """The plain lyrics as one text (empty when none)."""
        return "\n".join(self.plain_lines)


def parse_lrc(text: str) -> list[tuple[float, str]]:
    """Parse LRC ``[mm:ss.xx] line`` text → ``[(start_seconds, line)]``.

    Lines without a timestamp, empty lines, and metadata tags
    (``[ti:…]``, ``[ar:…]``, …) are skipped. Duplicate timestamps
    keep their order; the result is sorted by start time. Never raises.
    """
    out: list[tuple[float, str]] = []
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        m = _LRC_RE.match(line)
        if not m:
            continue
        try:
            start = (int(m.group("mm")) * 60 + int(m.group("ss"))
                     + int((m.group("frac") or "0").ljust(3, "0")) / 1000.0)
        except ValueError:
            continue
        text = (m.group("text") or "").strip()
        if not text:
            continue
        out.append((start, text))
    out.sort(key=lambda item: item[0])
    return out


def _get_json(url: str) -> tuple[int, dict | list | None]:
    """One GET → (status, parsed JSON or None). Never raises."""
    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=_TIMEOUT_S) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        return exc.code, None
    except Exception:  # noqa: BLE001 - any network failure is a lookup miss
        return 0, None


def _get_text(url: str) -> tuple[int, str]:
    """One GET of a web page → (status, decoded body or ""). Never raises.

    Pages are built for browsers, so this one carries a browser
    user-agent (the Genius and notjustok pages are read through it).
    """
    req = urllib.request.Request(url, headers={"User-Agent": _BROWSER_UA})
    try:
        with urllib.request.urlopen(req, timeout=_TIMEOUT_S) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, ""
    except Exception:  # noqa: BLE001 - any network failure is a lookup miss
        return 0, ""


def _get_json_auth(url: str, token: str) -> tuple[int, dict | list | None]:
    """One GET with a Bearer token → (status, parsed JSON or None).

    Kept separate from :func:`_get_json` on purpose: the existing
    tests stub ``_get_json`` with a one-argument fake, and a
    ``headers=`` keyword would break them. Never raises.
    """
    req = urllib.request.Request(
        url, headers={"User-Agent": _USER_AGENT,
                      "Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=_TIMEOUT_S) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        return exc.code, None
    except Exception:  # noqa: BLE001 - any network failure is a lookup miss
        return 0, None


def _genius_token() -> str:
    """The Genius client access token, when the owner provisioned it.

    Same shape as the repo's other keyed rungs (``NM_TENOR_API_KEY``,
    ``NM_GIPHY_API_KEY``): the key lives in the environment, never
    in source. Empty when not provisioned — the caller skips the
    rung and records the skip.
    """
    return os.environ.get("NM_GENIUS_API_KEY", "").strip()


def _musixmatch_key() -> str:
    """The Musixmatch API key, when the owner provisioned it."""
    return os.environ.get("NM_MUSIXMATCH_API_KEY", "").strip()


def _vagalume_key() -> str:
    """The Vagalume API key, when the owner provisioned it."""
    return os.environ.get("NM_VAGALUME_API_KEY", "").strip()


def _result_from_record(record: dict, title: str, artist: str) -> LyricsResult:
    plain = str(record.get("plainLyrics") or "")
    synced = str(record.get("syncedLyrics") or "")
    plain_lines = [ln for ln in plain.splitlines()]
    synced_lines = parse_lrc(synced)
    if not plain_lines and not synced_lines:
        return LyricsResult(ok=False, title=title, artist=artist,
                            reason="lrclib has no lyrics for this track")
    return LyricsResult(
        ok=True, title=str(record.get("trackName") or title),
        artist=str(record.get("artistName") or artist),
        plain_lines=plain_lines, synced_lines=synced_lines,
        duration=float(record.get("duration") or 0.0),
        instrumental=bool(record.get("instrumental")),
        reason="")


def _lrclib_attempt(title: str, artist: str) -> LyricsResult | None:
    """One lrclib round (exact get, then search) → result or None.

    None is a miss for THIS source, never a verdict: the caller
    tries the next source. A non-404 HTTP answer is a miss too —
    a 500 on one source must not veto the others.
    """
    query = urllib.parse.urlencode(
        {"artist_name": artist, "track_name": title})
    status, data = _get_json(f"{LRCLIB_BASE}/get?{query}")
    if status == 200 and isinstance(data, dict):
        result = _result_from_record(data, title, artist)
        return result if result.ok else None
    if status not in (404, 0):
        return None
    search_q = urllib.parse.urlencode(
        {"track_name": title, "artist_name": artist})
    status, data = _get_json(f"{LRCLIB_BASE}/search?{search_q}")
    if status != 200 or not isinstance(data, list) or not data:
        return None
    best: dict | None = None
    for record in data:
        if not isinstance(record, dict):
            continue
        if (str(record.get("trackName") or "").casefold() == title.casefold()
                and (not artist or str(record.get("artistName") or "")
                     .casefold() == artist.casefold())):
            best = record
            break
    if best is None:
        best = data[0] if isinstance(data[0], dict) else None
    if best is None:
        return None
    result = _result_from_record(best, title, artist)
    return result if result.ok else None


def _lyrics_ovh_attempt(title: str, artist: str) -> LyricsResult | None:
    """One lyrics.ovh round → result or None.

    ``GET /v1/{artist}/{title}`` returns ``{"lyrics": "..."}``.
    Plain lyrics only — no synced lines, so a lyric video built
    from these falls back to estimated timings, labelled as such.
    Without an artist the path has no second segment and cannot
    answer, so the attempt is skipped (lrclib-only for that
    track). A 404 body (``{"error": "No lyrics found"}``) is a
    miss, never an error.
    """
    artist = (artist or "").strip()
    if not artist:
        return None
    url = (f"{LYRICS_OVH_BASE}/"
           f"{urllib.parse.quote(artist)}/{urllib.parse.quote(title)}")
    status, data = _get_json(url)
    if status != 200 or not isinstance(data, dict):
        return None
    text = str(data.get("lyrics") or "").strip()
    if not text:
        return None
    return LyricsResult(ok=True, title=title, artist=artist,
                        plain_lines=text.splitlines(),
                        source="lyrics.ovh")


def _parse_genius_page(page: str) -> list[str]:
    """A Genius song page → lyric lines.

    The lyrics live in ``<div data-lyrics-container="true">`` blocks
    (one per section), lines separated by ``<br>``, with annotation
    links and section spans inline — tags are stripped, entities
    unescaped. A page with no such blocks yields []. Never raises.
    """
    lines: list[str] = []
    try:
        blocks = re.findall(
            r'<div[^>]*data-lyrics-container="true"[^>]*>(.*?)</div>',
            page or "", re.S | re.I)
    except Exception:  # noqa: BLE001 - a bad page is a miss, never a crash
        return []
    for block in blocks:
        chunk = re.sub(r"<br\s*/?>", "\n", block, flags=re.I)
        chunk = re.sub(r"<[^>]+>", "", chunk)
        chunk = html.unescape(chunk)
        for ln in chunk.splitlines():
            ln = ln.strip()
            if ln:
                lines.append(ln)
    return lines


def _genius_attempt(title: str, artist: str) -> LyricsResult | None:
    """One Genius round → result or None.

    Keyed: the search API (Bearer token) finds the track, then the
    song page is read for its lyrics — the API itself never returns
    lyric text. A hit is only accepted when the search result's
    title matches (case-insensitive); the first title match whose
    artist also matches wins. When the search finds the track but
    the page cannot be read (Cloudflare-gated from some boxes),
    the attempt returns a non-ok result carrying that note — the
    caller records it and tries the next source, never faking
    lyrics it could not read. No token → None (the caller records
    the skip before calling).
    """
    token = _genius_token()
    if not token:
        return None
    query = urllib.parse.urlencode(
        {"q": f"{artist} {title}".strip() or title})
    status, data = _get_json_auth(f"{GENIUS_API_BASE}/search?{query}", token)
    if status != 200 or not isinstance(data, dict):
        return None
    hits = ((data.get("response") or {}).get("hits") or [])
    pick: dict | None = None
    for hit in hits:
        res = (hit or {}).get("result") or {}
        if str(res.get("title") or "").casefold() != title.casefold():
            continue
        if pick is None:
            pick = res
        if (str((res.get("primary_artist") or {}).get("name") or "")
                .casefold() == artist.casefold()):
            pick = res
            break
    if pick is None:
        return None
    url = str(pick.get("url") or "")
    if not url:
        return None
    status, page = _get_text(url)
    if status != 200 or not page:
        return LyricsResult(ok=False, title=title, artist=artist,
                            source="genius",
                            reason=("found on Genius but the lyrics page "
                                    "could not be read from this box"))
    lines = _parse_genius_page(page)
    if not lines:
        return LyricsResult(ok=False, title=title, artist=artist,
                            source="genius",
                            reason=("found on Genius but the lyrics page "
                                    "had no readable lyric text"))
    return LyricsResult(ok=True, title=title, artist=artist,
                        plain_lines=lines, source="genius")


def _musixmatch_attempt(title: str, artist: str) -> LyricsResult | None:
    """One Musixmatch round → result or None.

    Keyed: ``matcher.lyrics.get`` returns the full lyric body; the
    commercial-use disclaimer footer is stripped. A non-200
    ``status_code`` inside the message header is a miss. No key →
    None (the caller records the skip before calling).
    """
    key = _musixmatch_key()
    if not key:
        return None
    query = urllib.parse.urlencode(
        {"format": "json", "q_track": title, "q_artist": artist,
         "apikey": key})
    status, data = _get_json(
        f"{MUSIXMATCH_API_BASE}/matcher.lyrics.get?{query}")
    if status != 200 or not isinstance(data, dict):
        return None
    message = data.get("message") or {}
    if (message.get("header") or {}).get("status_code") != 200:
        return None
    body = ((message.get("body") or {}).get("lyrics") or {})
    text = str(body.get("lyrics_body") or "").strip()
    if not text:
        return None
    if _MUSIXMATCH_DISCLAIMER in text:
        text = text.split(_MUSIXMATCH_DISCLAIMER)[0].rstrip()
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return None
    return LyricsResult(ok=True, title=title, artist=artist,
                        plain_lines=lines, source="musixmatch")


def _vagalume_attempt(title: str, artist: str) -> LyricsResult | None:
    """One Vagalume round → result or None.

    Keyed: ``search.php`` returns the lyric text under ``mus[0].text``.
    The first entry whose name matches the title wins; a type of
    anything but ``exact``/``aprox`` (or no entries) is a miss.
    No key → None (the caller records the skip before calling).
    """
    key = _vagalume_key()
    if not key:
        return None
    query = urllib.parse.urlencode(
        {"art": artist, "mus": title, "apikey": key})
    status, data = _get_json(f"{VAGALUME_API_BASE}/search.php?{query}")
    if status != 200 or not isinstance(data, dict):
        return None
    if str(data.get("type") or "") not in ("exact", "aprox"):
        return None
    songs = data.get("mus") or []
    pick: dict | None = None
    for song in songs:
        if not isinstance(song, dict):
            continue
        if str(song.get("name") or "").casefold() == title.casefold():
            pick = song
            break
    if pick is None and songs and isinstance(songs[0], dict):
        pick = songs[0]
    if pick is None:
        return None
    text = str(pick.get("text") or "").strip()
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return None
    return LyricsResult(ok=True, title=title, artist=artist,
                        plain_lines=lines, source="vagalume")


def _slug(text: str) -> str:
    """A title/artist → URL slug the way notjustok builds permalinks:
    lowercased, punctuation dropped (``T.I Blaze`` → ``ti-blaze``),
    spaces collapsed to single hyphens."""
    text = (text or "").casefold()
    text = re.sub(r"[^a-z0-9\s-]", "", text)
    text = re.sub(r"[\s-]+", "-", text.strip())
    return text.strip("-")


def _notjustok_from_page(page: str, title: str,
                         artist: str) -> LyricsResult | None:
    """A notjustok lyrics page → result or None.

    The page must say it is this song's lyrics (its ``<title>``
    carries the title and the artist); the lyrics live in centred
    ``<p>`` blocks after the "<Artist> - <Title> Lyrics" header,
    ``<br>``-separated. Collection stops at the first block with a
    link or the "Check Lyrics" footer. Fewer than 4 lines is a miss
    — a header with no lyric body is not lyrics. Never raises.
    """
    try:
        m = re.search(r"<title>(.*?)</title>", page or "", re.S | re.I)
        page_title = html.unescape(m.group(1)).strip() if m else ""
        if (title.casefold() not in page_title.casefold()
                or artist.casefold() not in page_title.casefold()):
            return None
        hdr = re.search(
            r"<p[^>]*>\s*<strong>\s*([^<]*?Lyrics)\s*</strong>\s*</p>",
            page, re.I)
        if not hdr:
            return None
        rest = page[hdr.end():]
        lines: list[str] = []
        for pm in re.finditer(r"<p[^>]*>(.*?)</p>", rest, re.S | re.I):
            inner = pm.group(1)
            if "<a " in inner or "Check Lyrics" in inner:
                break
            chunk = re.sub(r"<br\s*/?>", "\n", inner, flags=re.I)
            chunk = re.sub(r"<[^>]+>", "", chunk)
            chunk = html.unescape(chunk)
            for ln in chunk.splitlines():
                ln = ln.strip()
                if ln:
                    lines.append(ln)
            if len(lines) > 300:
                break
    except Exception:  # noqa: BLE001 - a bad page is a miss, never a crash
        return None
    if len(lines) < 4:
        return None
    return LyricsResult(ok=True, title=title, artist=artist,
                        plain_lines=lines, source="notjustok")


def _notjustok_attempt(title: str, artist: str) -> LyricsResult | None:
    """One notjustok round → result or None.

    The lyrics permalink is built from the title and artist
    (``/lyrics/<title>-lyrics-by-<artist>/``) and fetched; the page
    itself verifies it is the right song's lyrics, so a wrong guess
    is a miss, never a wrong song's lyrics. Without an artist the
    permalink cannot be built, so the attempt is skipped.
    """
    artist = (artist or "").strip()
    if not artist:
        return None
    url = (f"{NOTJUSTOK_BASE}/{_slug(title)}-lyrics-by-{_slug(artist)}/")
    status, page = _get_text(url)
    if status != 200 or not page:
        return None
    return _notjustok_from_page(page, title, artist)


# The chain, in order. Each entry is (display name, key reader or
# None, attempt, needs-artist). A key reader that returns "" means
# the rung is skipped with no HTTP call, and the skip is recorded.
# A rung that needs an artist is not attempted at all when the
# artist is empty — it is inapplicable, not skipped, so it is named
# in neither list.
_CHAIN = [
    ("lrclib", None, _lrclib_attempt, False),
    ("lyrics.ovh", None, _lyrics_ovh_attempt, True),
    ("genius", _genius_token, _genius_attempt, False),
    ("musixmatch", _musixmatch_key, _musixmatch_attempt, False),
    ("vagalume", _vagalume_key, _vagalume_attempt, False),
    ("notjustok", None, _notjustok_attempt, True),
]


def fetch_lyrics(title: str, artist: str) -> LyricsResult:
    """Fetch lyrics for a track — lrclib, lyrics.ovh, Genius,
    Musixmatch, Vagalume, then notjustok (first hit wins).

    Keyed sources (Genius, Musixmatch, Vagalume) are skipped when
    their key is not set — the skip is recorded on the result, never
    silent: the all-miss answer names what was tried and which keys
    are missing. A source that finds the track but cannot read its
    lyrics (Genius's page, blocked from this box) records its note
    the same way. Results are cached in-process for an hour.
    Never raises — every failure is an honest ``LyricsResult``.
    """
    title = (title or "").strip()
    artist = (artist or "").strip()
    if not title:
        return LyricsResult(ok=False, reason="no title to look lyrics up for")
    key = (title.casefold(), artist.casefold())
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < _CACHE_TTL_S:
        return hit[1]

    def _store(result: LyricsResult) -> LyricsResult:
        if _CACHE_MAX and len(_cache) >= _CACHE_MAX:
            _cache.pop(next(iter(_cache)))
        _cache[key] = (time.monotonic(), result)
        return result

    attempted: list[str] = []
    skipped: list[str] = []
    notes: list[str] = []
    for name, key_fn, fn, needs_artist in _CHAIN:
        if needs_artist and not artist:
            continue
        if key_fn is not None and not key_fn():
            skipped.append(name)
            continue
        attempted.append(name)
        try:
            result = fn(title, artist)
        except Exception:  # noqa: BLE001 - one dead source never vetoes the rest
            continue
        if result is None:
            continue
        if result.ok:
            result.attempted = attempted
            result.skipped = skipped
            return _store(result)
        if result.reason:
            notes.append(result.reason)
    tried = ", ".join(attempted)
    reason = (f"no lyrics found on {tried} for {title!r}"
              + (f" by {artist!r}" if artist else ""))
    if skipped:
        reason += " — " + ", ".join(skipped) + " need API keys (not set)"
    if notes:
        reason += " — " + "; ".join(notes)
    return _store(LyricsResult(
        ok=False, title=title, artist=artist, reason=reason,
        attempted=attempted, skipped=skipped))


LYRICS_QUERY_ACTIONS = ("get", "synced", "chunks", "status", "home")


def _lyrics_err(kind, message, **extra):
    return {"ok": False, "error": message, "error_kind": kind, **extra}


def lyrics_query(action="get", *, title="", artist="", limit=50,
                 offset=0, fetch_fn=None):
    """Query composition over the lyrics organ (wave 91).

    Same rungs/provenance as :func:`fetch_lyrics` (lrclib ->
    lyrics.ovh -> Genius/Musixmatch/Vagalume keyed -> notjustok;
    attempted/skipped named, lyrics never invented), plus what a
    phone surface needs: validated line paging (``limit``/
    ``offset`` with ``count``/``total``/``has_more`` over the full
    lyric, so pages never repeat/skip), ``synced`` timed lines,
    ``chunks`` chat-sized pieces, a no-network ``status`` naming
    rungs/actions, and ``home`` plain-words entry. Instrumental
    and not-found stay honest named outcomes. ``fetch_fn``
    injectable: provable on fixtures, no network.
    """
    act = (action or "get").strip().lower()
    act = {"lyrics": "get", "plain": "get", "timed": "synced",
           "chunk": "chunks"}.get(act, act)
    if act not in LYRICS_QUERY_ACTIONS:
        return _lyrics_err("bad_input",
                           f"unknown action {action!r}; actions are "
                           + ", ".join(LYRICS_QUERY_ACTIONS))
    for name, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool):
            return _lyrics_err("bad_input",
                               f"{name} must be an integer, got {value!r}")
    try:
        limit, offset = int(limit), int(offset)
    except (TypeError, ValueError):
        return _lyrics_err("bad_input", "limit/offset must be integers")
    if limit < 1 or offset < 0:
        return _lyrics_err("bad_input", "limit >= 1, offset >= 0")
    limit = min(limit, 200)
    rungs = [name for name, _k, _f, _n in _CHAIN]
    if act in ("status", "home"):
        return {"ok": True, "action": act, "rungs": rungs,
                "actions": list(LYRICS_QUERY_ACTIONS),
                "text": ("🎤 Lyrics: fetched live, never invented — "
                         + " → ".join(rungs) + ". Try: 'lyrics for "
                         "<title> by <artist>' · synced lines when "
                         "lrclib has them, plain otherwise, "
                         "not-found said plainly")}
    title, artist = (title or "").strip(), (artist or "").strip()
    if not title:
        return _lyrics_err("bad_input", "title is required")
    result = (fetch_fn or fetch_lyrics)(title, artist)
    base = {"action": act, "title": result.title or title,
            "artist": result.artist or artist,
            "source": result.source, "attempted": list(result.attempted),
            "skipped": list(result.skipped),
            "instrumental": bool(result.instrumental),
            "duration": result.duration, "synced": result.synced}
    if not result.ok:
        return _lyrics_err("not_found",
                           result.reason or f"no lyrics for {title!r}",
                           **base)
    if result.instrumental:
        return {"ok": True, **base, "lines": [], "count": 0,
                "total": 0, "limit": limit, "offset": offset,
                "has_more": False,
                "text": f"🎤 {base['title']} is instrumental "
                        f"({result.source}) — no lyrics to show"}
    if act == "chunks":
        chunks = chunk_lyrics(result.plain_text)
        page = chunks[offset:offset + limit]
        return {"ok": True, **base, "chunks": page,
                "count": len(page), "total": len(chunks),
                "limit": limit, "offset": offset,
                "has_more": offset + limit < len(chunks),
                "text": page[0] if page else ""}
    if act == "synced":
        rows = [{"start": float(t), "text": text}
                for t, text in result.synced_lines]
        if not rows:
            return {"ok": True, **base, "lines": [], "count": 0,
                    "total": 0, "limit": limit, "offset": offset,
                    "has_more": False,
                    "text": (f"🎤 No synced lines from "
                             f"{result.source} for {base['title']} — "
                             "plain lyrics exist, timings do not; "
                             "not estimated here")}
    else:
        rows = list(result.plain_lines)
    page = rows[offset:offset + limit]
    label = "synced line" if act == "synced" else "line"
    return {"ok": True, **base, "lines": page,
            "count": len(page), "total": len(rows),
            "limit": limit, "offset": offset,
            "has_more": offset + limit < len(rows),
            "text": (f"🎤 {base['title']}"
                     + (f" — {base['artist']}" if base["artist"] else "")
                     + f" ({result.source}, {len(rows)} {label}s)")}


def format_lyrics_query(report):
    """Plain-words rendering for every chat surface."""
    if not report.get("ok"):
        return f"🎤 {report.get('error') or 'lyrics failed'}"
    lines = report.get("lines") or []
    if lines and isinstance(lines[0], str):
        text = "\n".join(lines)
    elif lines:
        text = "\n".join(f"[{r['start']:.1f}s] {r['text']}"
                          for r in lines)
    else:
        text = str(report.get("text") or "").strip()
    if report.get("has_more"):
        text += "\n…more available — ask with a higher offset/page."
    return text or "🎤 Nothing came back for that."


def synced_words(synced_lines: list[tuple[float, str]],
                 *, duration: float = 0.0) -> list[dict]:
    """Synced lines → timed word dicts for the lyric renderer.

    Each line's window runs from its start to the next line's start
    (or ``duration`` for the last line); its words split the window
    evenly. Words carry ``timing_source="lrclib-synced"`` — the LINE
    window is synced from lrclib; the within-line split is even.
    Empty lines are skipped. Never raises.
    """
    lines = [(float(start), str(text)) for start, text in (synced_lines or [])
             if str(text).strip()]
    if not lines:
        return []
    words: list[dict] = []
    for i, (start, text) in enumerate(lines):
        tokens = [t for t in text.split() if t]
        if not tokens:
            continue
        if i + 1 < len(lines):
            end = lines[i + 1][0]
        elif duration and duration > start:
            end = duration
        else:
            end = start + max(2.0, 0.6 * len(tokens))
        if end <= start:
            end = start + 0.6 * len(tokens)
        span = (end - start) / len(tokens)
        for j, token in enumerate(tokens):
            words.append({"text": token,
                          "start": round(start + j * span, 3),
                          "end": round(start + (j + 1) * span, 3),
                          "timing_source": "lrclib-synced"})
    return words


def chunk_lyrics(text: str, *, limit: int = 3500) -> list[str]:
    """Split lyrics into chat-sized chunks on line boundaries.

    A chunk never splits a line; a single line longer than the limit
    is hard-split. Empty input returns []. Never raises.
    """
    chunks: list[str] = []
    current = ""
    for line in (text or "").splitlines():
        piece = line if not current else current + "\n" + line
        if len(piece) <= limit:
            current = piece
            continue
        if current:
            chunks.append(current)
        while len(line) > limit:
            chunks.append(line[:limit])
            line = line[limit:]
        current = line
    if current:
        chunks.append(current)
    return chunks


#: Bound (seconds) on one lyric-video render. A full song at the old
#: full-resolution blobs background rendered ~0.84s/frame in pure
#: Python — 75+ minutes a song — with no bound at all, while the job
#: kept heartbeating so nothing ever reported it (the lyric-video
#: hang: "making your lyric video…" for 8+ hours). The background now
#: renders at quarter resolution (visually identical, max diff
#: 2/255), so a frame costs ~0.42s — still ~13s of render per second
#: of song at 30fps, so a flat budget cannot fit every song: the
#: deadline SCALES with the song (``lyric_render_deadline_s``: floor
#: ``LYRIC_RENDER_DEADLINE_S``, else duration x
#: ``LYRIC_RENDER_SECONDS_PER_SONG_SECOND``). A render past it is
#: killed and fails loudly instead of running forever.
#: ``LYRIC_RENDER_STALL_S`` bounds the silence between two frames
#: the same way — and the stall is what catches a stuck render
#: within minutes, whatever the song length.
LYRIC_RENDER_DEADLINE_S = 1800.0
LYRIC_RENDER_STALL_S = 300.0
#: Render seconds allowed per second of song, past the floor above.
#: Measured: ~0.42s/frame at 30fps is ~12.6s of render per second
#: of song, plus the encode tail; 18x leaves headroom for a loaded
#: box. A 3-minute song gets 54 minutes; a 30-second clip keeps the
#: 30-minute floor.
LYRIC_RENDER_SECONDS_PER_SONG_SECOND = 18.0


def lyric_render_deadline_s(duration_s: float | None,
                           deadline_s: float | None = None) -> float:
    """The render deadline for a song of ``duration_s`` seconds.

    An explicit ``deadline_s`` always wins (tests, callers that know
    better). Otherwise the floor ``LYRIC_RENDER_DEADLINE_S``, or the
    duration scaled by ``LYRIC_RENDER_SECONDS_PER_SONG_SECOND`` —
    whichever is larger — so a full song is never killed for being
    long while a stuck render still dies on the stall bound.
    """
    if deadline_s is not None:
        return float(deadline_s)
    if duration_s is None or duration_s <= 0:
        return LYRIC_RENDER_DEADLINE_S
    return max(LYRIC_RENDER_DEADLINE_S,
               float(duration_s) * LYRIC_RENDER_SECONDS_PER_SONG_SECOND)


def lyric_job_bound_s(audio_path: str) -> float:
    """The job-registry bound for a lyric-video render of this audio.

    The render deadline for the song's probed duration, plus a 300s
    margin for the fetch/send around it. Falls back to the flat
    bound when the probe fails — never fail a tap for a probe.
    """
    try:
        from .motion_studio._core import probe_duration
        duration = probe_duration(audio_path)
    except Exception:  # noqa: BLE001 - probe failure falls back
        duration = None
    return lyric_render_deadline_s(duration) + 300.0


def list_lyric_video_presets() -> list[dict[str, str]]:
    """The lyric-video typography presets chat can choose from."""
    from .motion_studio.typography import list_presets

    return [{"name": str(p["name"]), "label": str(p["label"])}
            for p in list_presets()]


def list_lyric_video_grades() -> list[dict[str, str]]:
    """The lyric-video colour grades chat can choose from."""
    from .motion_studio.grading import list_grades

    return [{"name": str(p["name"]), "label": str(p["label"])}
            for p in list_grades()]


def lyric_video_look(preset: str = "", grade_preset: str = ""
                     ) -> tuple[str, str]:
    """Validate a preset/grade pair from chat: unknown names fall
    back to the defaults (``neon_pop`` / no grade) and the fallback
    is reported by the caller.  Returns ``(preset, grade)``."""
    presets = {p["name"] for p in list_lyric_video_presets()}
    grades = {p["name"] for p in list_lyric_video_grades()}
    preset = (preset or "neon_pop").strip()
    if preset not in presets:
        preset = "neon_pop"
    grade = (grade_preset or "").strip()
    if grade and grade not in grades:
        grade = ""
    return preset, grade


def build_lyric_video(audio_path: str, title: str, artist: str, *,
                      out: str | None = None,
                      preset: str = "neon_pop",
                      grade_preset: str = "",
                      size: tuple[int, int] | None = None,
                      fps: float | None = None,
                      deadline_s: float | None = None,
                      stall_s: float | None = None,
                      progress_cb: Callable[[int, int], None] | None = None,
                      cancel_cb: Callable[[], bool] | None = None,
                      ) -> tuple[str, dict]:
    """Render the lyric-video edit for a downloaded song.

    Fetches the lyrics through the lyric sources (lrclib first,
    then lyrics.ovh, Genius, Musixmatch, Vagalume, notjustok),
    converts synced lines to timed words (or falls back to plain
    timings — labelled as such in the record), and renders through
    the motion-studio lyric seam (``studio.make_lyric_video``): the
    song's audio muxed, the lyrics animated on screen in time with
    it, 9:16 vertical edit shape.

    The render is BOUNDED (``deadline_s``, default
    ``LYRIC_RENDER_DEADLINE_S``; ``stall_s``, default
    ``LYRIC_RENDER_STALL_S``): past either bound the render is
    killed and raises instead of running forever. ``progress_cb``
    fires per frame (callers throttle); ``cancel_cb`` is polled per
    frame. The record carries the render seconds.

    Returns ``(path, record)``. Raises ``ValueError`` with an honest
    reason when there is no audio file or no lyrics at all — the
    caller turns that into the honest refusal, never a video that
    pretends to have lyrics it does not.
    """
    import os
    import time

    from .motion_studio import studio

    audio = (audio_path or "").strip()
    if not audio or not os.path.isfile(audio):
        raise ValueError("no downloaded audio file to build the video from")
    result = fetch_lyrics(title, artist)
    if not result.ok:
        raise ValueError(f"no lyrics for {title!r}"
                         + (f" by {artist!r}" if artist else "")
                         + f" — {result.reason}")
    if result.instrumental:
        raise ValueError(f"{title!r} is instrumental — no lyrics to render")
    if result.synced:
        words = synced_words(result.synced_lines, duration=result.duration)
        lyrics_arg: str | list[dict] = words
        timing = "lrclib-synced"
    else:
        lyrics_arg = result.plain_text
        timing = "estimated"
    started = time.monotonic()
    # The deadline scales with the song (see lyric_render_deadline_s):
    # a flat 1800s cannot fit a full song at ~0.42s/frame. The probe
    # is cheap; a probe failure falls back to the lyrics duration,
    # then the floor.
    try:
        from .motion_studio._core import probe_duration
        song_duration = probe_duration(audio)
    except Exception:  # noqa: BLE001 - probe failure falls back
        song_duration = result.duration or None
    path = studio.make_lyric_video(audio, lyrics_arg, out=out,
                                   preset=preset,
                                   grade_preset=grade_preset,
                                   size=size, fps=fps,
                                   deadline_s=lyric_render_deadline_s(
                                       song_duration, deadline_s),
                                   stall_s=(LYRIC_RENDER_STALL_S
                                            if stall_s is None
                                            else stall_s),
                                   progress_cb=progress_cb,
                                   cancel_cb=cancel_cb)
    render_s = round(time.monotonic() - started, 2)
    record = {"path": path, "title": result.title, "artist": result.artist,
              "source": result.source, "timing": timing,
              "preset": preset, "grade_preset": grade_preset,
              "synced_lines": len(result.synced_lines),
              "plain_lines": len(result.plain_lines),
              "duration": result.duration, "render_s": render_s}
    return path, record
