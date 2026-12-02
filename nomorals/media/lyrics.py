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

import json
import re
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

LRCLIB_BASE = "https://lrclib.net/api"
LYRICS_OVH_BASE = "https://api.lyrics.ovh/v1"
_USER_AGENT = "Devon/devon-music-engine (lyrics lookup)"
_TIMEOUT_S = 15.0
_CACHE_TTL_S = 3600.0
_CACHE_MAX = 200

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


def fetch_lyrics(title: str, artist: str) -> LyricsResult:
    """Fetch lyrics for a track — lrclib first, then lyrics.ovh.

    Exact ``/api/get`` first; on a 404, ``/api/search`` and the first
    result whose title and artist match (case-insensitive), else the
    first result at all. When lrclib has nothing, lyrics.ovh gets
    the same question. Results are cached in-process for an hour.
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
        if len(_cache) >= _CACHE_MAX:
            _cache.pop(next(iter(_cache)))
        _cache[key] = (time.monotonic(), result)
        return result

    result = (_lrclib_attempt(title, artist)
              or _lyrics_ovh_attempt(title, artist))
    if result is not None:
        return _store(result)
    return _store(LyricsResult(
        ok=False, title=title, artist=artist,
        reason=("no lyrics found on lrclib or lyrics.ovh for "
                f"{title!r}" + (f" by {artist!r}" if artist else ""))))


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


def build_lyric_video(audio_path: str, title: str, artist: str, *,
                      out: str | None = None,
                      preset: str = "neon_pop",
                      size: tuple[int, int] | None = None,
                      fps: float | None = None,
                      ) -> tuple[str, dict]:
    """Render the lyric-video edit for a downloaded song.

    Fetches the lyrics from lrclib, converts synced lines to timed
    words (or falls back to plain lyrics with estimated, beat-snapped
    timings — labelled as such in the record), and renders through
    the motion-studio lyric seam (``studio.make_lyric_video``): the
    song's audio muxed, the lyrics animated on screen in time with
    it, 9:16 vertical edit shape.

    Returns ``(path, record)``. Raises ``ValueError`` with an honest
    reason when there is no audio file or no lyrics at all — the
    caller turns that into the honest refusal, never a video that
    pretends to have lyrics it does not.
    """
    import os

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
    path = studio.make_lyric_video(audio, lyrics_arg, out=out,
                                   preset=preset, size=size, fps=fps)
    record = {"path": path, "title": result.title, "artist": result.artist,
              "source": result.source, "timing": timing,
              "synced_lines": len(result.synced_lines),
              "plain_lines": len(result.plain_lines),
              "duration": result.duration}
    return path, record
