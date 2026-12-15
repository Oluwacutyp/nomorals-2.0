"""Ambiguous titles — what to play when the user names a song but no artist.

A bare title ("play lose my mind") names many songs at once.  The
blind pick stays — fetching one without an artist is how new songs
and new artists get found — but the pick is a *choice the user can
see and change*, never a silent popularity contest.  Three modes,
chosen per command and per chat (never a single global setting the
owner sets once — the bot is public and used in groups, and
different people in a group want different modes for their own
request):

* ``popular`` (default) — play the top match, but ALWAYS carry the
  other versions found ("also found: Lose My Mind by X, by Y…") so
  the pick is visible and the user can switch with one tap.
* ``discover`` — pick a different version, rotated across
  *dimensions*, not just obscurity: different artists, genres,
  eras and sources, with a random weighted sample across the
  candidate pool.  A popular version can still be the discovery
  sometimes (if the user hasn't heard it); the least-known version
  is never the answer by default.  What was played recently in
  this chat is recorded and skipped, so repeated calls actually
  explore instead of landing on the same two songs.
* ``list`` — show all versions and let the user pick before
  anything plays.

The mode is chosen per command (``/play discover <title>``,
``/play list <title>``, or a button on a played message) and a
per-chat default may exist — but a command or a button always
overrides it for that request.  The env default is
``NM_MUSIC_AMBIGUOUS_MODE`` (``popular``).

Nothing here talks to the network: the caller hands in ranked
candidates (``MatchResult`` rows, ``Track`` objects, resolver
candidates, or plain dicts) and gets back a pick plus its
alternatives.  The recent-play memory is a small JSON store under
the home dir, in the same shape as the downloads registry.
"""

from __future__ import annotations

import json
import os
import random
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..core.limits import register_cap, tail
from .track import Track, track_key

__all__ = [
    "AMBIGUOUS_MODES", "DEFAULT_AMBIGUOUS_MODE",
    "parse_ambiguous_mode", "normalize_candidate",
    "AmbiguousChoice", "choose_ambiguous", "format_alternatives",
    "find_similar", "RecentPlays",
]

#: The three modes, in the order they are offered to the user.
AMBIGUOUS_MODES = ("popular", "discover", "list")

#: The default mode when nothing else says otherwise.
DEFAULT_AMBIGUOUS_MODE = "popular"

#: How many recent plays a chat remembers (a rotation window, not a
#: cap on anything the user owns; configurable, see RecentPlays).
#: ``NM_MUSIC_RECENT_LIMIT``; 0 = unlimited (keep every recent play).
DEFAULT_RECENT_LIMIT = register_cap(
    "NM_MUSIC_RECENT_LIMIT", 50, area="music",
    what="most recent plays remembered per chat/user")

#: Words that name a mode when they lead or trail a /play tail.
#: "surprise" is the discover alias the owner uses; "all" / "show
#: all" / "versions" name the list mode.
_MODE_WORDS: dict[str, str] = {
    "popular": "popular", "top": "popular",
    "discover": "discover", "surprise": "discover",
    "random": "discover", "surprising": "discover",
    "list": "list", "all": "list", "versions": "list",
}


def parse_ambiguous_mode(text: str) -> tuple[str | None, str]:
    """Split a mode word off a play query.

    ``/play discover lose my mind``, ``/play lose my mind list``,
    ``/play show all lose my mind`` all parse; a mode word in the
    MIDDLE of a title stays part of the title.  Returns
    ``(mode | None, clean_query)`` — the clean query keeps the
    user's own casing for display.  Never raises.
    """
    try:
        text = (text or "").strip()
        if not text:
            return None, text
        words = text.split()
        low = [w.lower().strip("+,") for w in words]

        def _mode_at(i: int) -> str | None:
            if i < 0 or i >= len(low):
                return None
            # "show all" is a two-word list flag.
            if low[i] == "show" and i + 1 < len(low) \
                    and low[i + 1] == "all":
                return "list"
            return _MODE_WORDS.get(low[i])

        # Leading mode words (one, or "show all").
        start = 0
        mode: str | None = None
        m = _mode_at(0)
        if m:
            mode = m
            start = 2 if low[0] == "show" and len(low) > 1 \
                and low[1] == "all" else 1
        # Trailing mode words — only when no leading mode was found,
        # so "/play discover X list" does not fight itself.  The
        # two-word "show all" is checked BEFORE the single word
        # "all", or "lose my mind show all" would keep "show" in
        # the title.
        end = len(words)
        if mode is None and len(low) >= 2:
            if len(low) >= 3 and low[-2] == "show" \
                    and low[-1] == "all":
                mode = "list"
                end = len(words) - 2
            else:
                m = _mode_at(len(low) - 1)
                if m:
                    mode = m
                    end = len(words) - 1
        if mode is None:
            return None, text
        clean = " ".join(words[start:end]).strip()
        return mode, clean or text
    except Exception:  # noqa: BLE001 - unparsable input is a plain query
        return None, (text or "")


def _attr(row: Any, *names: str, default: Any = "") -> Any:
    """First present attribute/key among *names* (objects or dicts)."""
    for name in names:
        if isinstance(row, dict):
            val = row.get(name, "")
        else:
            val = getattr(row, name, "")
        if val not in ("", None):
            return val
    return default


def normalize_candidate(row: Any) -> dict[str, Any]:
    """One candidate as a plain dict, whatever shape it arrived in.

    ``MatchResult`` rows, ``Track`` objects, resolver candidates and
    plain dicts all normalise to the same fields: title, artist,
    genre, year, source, uploader, duration, popularity (a
    play/like/view count when the source reported one), score (a
    match score when one was measured), url, path, and the original
    row under ``row``.
    """
    from .match import MatchResult

    raw: Any = row
    if isinstance(row, MatchResult):
        raw = dict(row.candidate or {})
        score = float(row.score or 0.0)
    else:
        score = 0.0
    if isinstance(raw, Track):
        extra = dict(raw.extra or {})
        return {
            "title": raw.title, "artist": raw.artist,
            "genre": raw.genre, "year": raw.year,
            "source": raw.source or _attr(extra, "source"),
            "uploader": _attr(extra, "uploader"),
            "duration": float(raw.duration_s or 0.0),
            "popularity": float(
                _attr(extra, "playback_count", "likes_count",
                      "view_count", default=0) or 0),
            "score": score,
            "url": raw.url, "path": raw.path,
            "key": raw.key, "row": row,
        }
    title = str(_attr(raw, "title") or "")
    artist = str(_attr(raw, "artist") or "")
    year = str(_attr(raw, "year") or "")
    genre = str(_attr(raw, "genre") or "")
    extra = _attr(raw, "extra", default={}) or {}
    if not isinstance(extra, dict):
        extra = {}
    popularity = _attr(raw, "playback_count", "likes_count",
                       "view_count")
    if popularity in ("", None):
        popularity = _attr(extra, "playback_count", "likes_count",
                            "view_count", default=0)
    try:
        popularity_f = float(popularity or 0)
    except (TypeError, ValueError):
        popularity_f = 0.0
    if not score:
        try:
            score = float(_attr(raw, "score", default=0) or 0)
        except (TypeError, ValueError):
            score = 0.0
    return {
        "title": title, "artist": artist,
        "genre": genre, "year": year,
        "source": str(_attr(raw, "source", "source_name", "kind")
                      or _attr(extra, "source") or ""),
        "uploader": str(_attr(raw, "uploader", "channel") or ""),
        "duration": float(_attr(raw, "duration", "duration_s",
                                default=0) or 0),
        "popularity": popularity_f,
        "score": score,
        "url": str(_attr(raw, "url", "path_or_url") or ""),
        "path": str(_attr(raw, "path") or ""),
        "key": track_key(title, artist),
        "row": row,
    }


def _decade(year: str) -> str:
    """``"1994"`` → ``"1990s"``; "" when the year is unknown."""
    year = (year or "").strip()[:4]
    if len(year) == 4 and year.isdigit():
        return f"{year[:3]}0s"
    return ""


@dataclass
class AmbiguousChoice:
    """The outcome of choosing among same-title candidates."""

    mode: str
    #: The picked candidate row (a MatchResult / Track / dict, as
    #: handed in), or None in list mode / when nothing was pickable.
    picked: Any = None
    #: Every candidate, best first, as evidence dicts (title,
    #: artist, genre, year, source, uploader, duration, score, url,
    #: key) — the list the user sees and switches from.
    alternatives: list[dict[str, Any]] = field(default_factory=list)
    reason: str = ""

    @property
    def picked_evidence(self) -> dict[str, Any] | None:
        if self.picked is None:
            return None
        for row in self.alternatives:
            if row.get("row") is self.picked:
                return row
        return normalize_candidate(self.picked)


def _ranked(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Candidates best first: measured score (+ learned-taste
    adjustment), then reported popularity, then arrival order.

    The preference reader hook (NM_PREFS_READER_MODE=boost|filter|off,
    default boost) nudges the measured score by what the owner taught
    Devon via /prefs like|dislike music … — genre/era taste moves
    which version of a bare-title request plays.  Failure-isolated:
    no learned taste (or any reader error) leaves the historic
    score/popularity order byte-for-byte."""
    try:
        from ..preferences.reader import score_adjustment

        adjusted = [(r, score_adjustment("music", r)) for r in rows]
        kept = [(r, adj) for r, adj in adjusted if adj is not None]
        pool = kept if kept else [(r, adj or 0.0) for r, adj in adjusted]
        return [r for r, _adj in sorted(
            pool,
            key=lambda ra: ((ra[0].get("score") or 0.0) + (ra[1] or 0.0),
                            ra[0].get("popularity") or 0.0),
            reverse=True)]
    except Exception:  # noqa: BLE001 - taste never breaks play
        return sorted(rows, key=lambda r: (r.get("score") or 0.0,
                                           r.get("popularity") or 0.0),
                      reverse=True)


def _discover_weights(rows: list[dict[str, Any]],
                      *, recent: list[dict[str, Any]]
                      ) -> list[float]:
    """One weight per candidate for the discover draw.

    Discovery rotates across dimensions, not just obscurity: a
    candidate earns weight for being *different from what this
    chat just heard* — a different artist, genre, era, source —
    and for being a good match at all.  The single most-popular
    candidate earns no popularity bonus, but it is NOT penalised
    either: when it is the one the user hasn't heard (a different
    artist/era from the recent plays) it can still win the draw.
    The least-known version never wins by default — obscurity
    alone is worth nothing here.
    """
    recent_artists = {str(r.get("artist") or "").strip().lower()
                      for r in recent if r.get("artist")}
    recent_genres = {str(r.get("genre") or "").strip().lower()
                     for r in recent if r.get("genre")}
    recent_decades = {_decade(str(r.get("year") or ""))
                      for r in recent if r.get("year")}
    recent_sources = {str(r.get("source") or "").strip().lower()
                      for r in recent if r.get("source")}
    recent_decades.discard("")
    weights: list[float] = []
    for row in rows:
        w = 1.0
        artist = str(row.get("artist") or "").strip().lower()
        if artist and artist not in recent_artists:
            w += 2.0
        genre = str(row.get("genre") or "").strip().lower()
        if genre and genre not in recent_genres:
            w += 1.0
        decade = _decade(str(row.get("year") or ""))
        if decade and decade not in recent_decades:
            w += 1.0
        source = str(row.get("source") or "").strip().lower()
        if source and source not in recent_sources:
            w += 1.0
        # Quality still matters: a junk candidate must not win on
        # novelty alone.  A measured score (0..1) adds up to 0.5.
        w += 0.5 * min(1.0, max(0.0, float(row.get("score") or 0.0)))
        weights.append(w)
    return weights


def choose_ambiguous(candidates: list[Any], *, mode: str = "popular",
                     memory: "RecentPlays | None" = None,
                     chat_key: str = "",
                     rng: random.Random | None = None
                     ) -> AmbiguousChoice:
    """Pick one candidate (or none) for a bare-title request.

    ``mode`` is ``popular`` / ``discover`` / ``list`` (anything else
    reads as ``popular``).  ``memory`` + ``chat_key`` feed the
    discover rotation: candidates this chat just played are
    skipped, so repeated calls explore.  ``rng`` is injectable
    (tests seed it); production uses a runtime-seeded Random.
    Never raises.
    """
    try:
        mode = (mode or "popular").strip().lower()
        if mode not in AMBIGUOUS_MODES:
            mode = "popular"
        rows = [normalize_candidate(c) for c in (candidates or [])]
        rows = [r for r in rows if (r.get("title") or "").strip()]
        if not rows:
            return AmbiguousChoice(mode=mode, reason="no candidates found")
        ranked = _ranked(rows)
        alternatives = [dict(r) for r in ranked]
        if mode == "list":
            return AmbiguousChoice(
                mode=mode, picked=None, alternatives=alternatives,
                reason=(f"{len(ranked)} versions found — "
                        "pick one before anything plays"))
        if mode == "discover":
            recent = memory.recent(chat_key) if memory and chat_key \
                else []
            recent_keys = {str(r.get("key") or "") for r in recent}
            pool = [r for r in ranked if r.get("key") not in recent_keys]
            if not pool:
                pool = ranked
            weights = _discover_weights(pool, recent=recent)
            pick = (rng or random.Random()).choices(
                pool, weights=weights, k=1)[0]
            return AmbiguousChoice(
                mode=mode, picked=pick["row"], alternatives=alternatives,
                reason=("discover pick — rotated across artists, "
                        "genres, eras and sources, skipping what "
                        "this chat just heard"))
        picked = ranked[0]
        return AmbiguousChoice(
            mode=mode, picked=picked["row"], alternatives=alternatives,
            reason="popular pick — the top match, with the other "
                   "versions shown alongside it")
    except Exception as exc:  # noqa: BLE001 - choosing never breaks play
        return AmbiguousChoice(mode="popular", picked=None,
                               alternatives=[],
                               reason=f"couldn't choose: {exc}")


def format_alternatives(choice: AmbiguousChoice, *,
                        limit: int = 5) -> str:
    """The "also found" line for a played pick.

    ``also found: Lose My Mind by TI Blaze, by Seyi Vibez, by
    Rema…`` — the pick itself is not repeated, and the line stays
    short enough to ride under a delivered song.
    """
    try:
        rows = list(choice.alternatives or [])[:max(1, limit)]
        picked_key = ""
        if choice.picked is not None:
            picked_key = normalize_candidate(choice.picked).get("key", "")
        others = [r for r in rows if r.get("key") != picked_key]
        if not others:
            return ""
        bits = []
        for r in others[:limit]:
            title = str(r.get("title") or "").strip()
            artist = str(r.get("artist") or "").strip()
            bits.append(f"{title} by {artist}" if artist else title)
        return "also found: " + ", ".join(bits)
    except Exception:  # noqa: BLE001 - formatting never breaks play
        return ""


def find_similar(track: Track, candidates: list[Any], *,
                 memory: "RecentPlays | None" = None,
                 chat_key: str = "",
                 rng: random.Random | None = None) -> AmbiguousChoice:
    """One track like ``track`` — "play similar".

    Same artist, other title first; then the same title by other
    artists; then the same genre; then anything in the pool.  The
    pick itself is a discover draw (rotated, recent plays skipped),
    so "similar" feeds discovery instead of looping one song.
    Never raises.
    """
    try:
        rows = [normalize_candidate(c) for c in (candidates or [])]
        me = track_key(track.title, track.artist)
        rows = [r for r in rows if r.get("key") != me
                and (r.get("title") or "").strip()]
        if not rows:
            return AmbiguousChoice(mode="discover", reason=(
                "nothing similar in the candidates"))
        want_artist = (track.artist or "").strip().lower()
        want_title = (track.title or "").strip().lower()
        want_genre = (track.genre or "").strip().lower()

        def _rank(row: dict[str, Any]) -> int:
            if want_artist and str(row.get("artist") or ""
                                   ).strip().lower() == want_artist:
                return 0
            if want_title and str(row.get("title") or ""
                                  ).strip().lower() == want_title:
                return 1
            if want_genre and str(row.get("genre") or ""
                                  ).strip().lower() == want_genre:
                return 2
            return 3

        rows.sort(key=_rank)
        # Keep the best tier only when it has anything in it, so a
        # same-artist pool is not diluted by unrelated tracks — but
        # never shrink to a single row when the tier is thin.
        best_tier = _rank(rows[0])
        tier = [r for r in rows if _rank(r) == best_tier]
        pool = tier if len(tier) >= 2 else rows
        choice = choose_ambiguous(
            [r["row"] for r in pool], mode="discover",
            memory=memory, chat_key=chat_key, rng=rng)
        choice.reason = ("similar pick — " + choice.reason) \
            if choice.picked is not None else choice.reason
        return choice
    except Exception as exc:  # noqa: BLE001
        return AmbiguousChoice(mode="discover",
                               reason=f"couldn't find similar: {exc}")


class RecentPlays:
    """Per-chat (and per-user) recent-play memory + per-chat mode.

    One JSON file under the home dir (``data/music/recent_plays.json``),
    in the same shape as the downloads registry: no migration, no
    schema to brick.  A chat remembers its last plays (title, artist,
    genre, year, source) so discover rotation skips them, and its
    default ambiguous mode.  A user remembers theirs too, so the
    personal-list shuffle ("heard it" memory) skips what just played.
    The window is a rotation memory, not a cap on anything the user
    owns — ``recent_limit`` is user-configurable
    (``NM_MUSIC_RECENT_LIMIT``), default 50.
    """

    def __init__(self, store_path: str | os.PathLike[str],
                 *, recent_limit: int = DEFAULT_RECENT_LIMIT) -> None:
        self.path = Path(store_path)
        # 0 = unlimited (keep every recent play); a negative limit
        # falls back to the default instead of keeping nothing.
        value = int(recent_limit)
        self.recent_limit = DEFAULT_RECENT_LIMIT if value < 0 else value
        self._lock = threading.Lock()
        self._data: dict[str, Any] = {"chats": {}, "users": {}}
        self._load()

    def _load(self) -> None:
        try:
            if not self.path.is_file():
                return
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                self._data = {"chats": dict(data.get("chats") or {}),
                              "users": dict(data.get("users") or {})}
        except Exception:
            self._data = {"chats": {}, "users": {}}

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
    def _entry(track: Any) -> dict[str, Any]:
        if isinstance(track, Track):
            row = {"title": track.title, "artist": track.artist,
                   "genre": track.genre, "year": track.year,
                   "source": track.source}
        elif isinstance(track, dict):
            row = normalize_candidate(track)
            row = {"title": row.get("title", ""),
                   "artist": row.get("artist", ""),
                   "genre": row.get("genre", ""),
                   "year": row.get("year", ""),
                   "source": row.get("source", "")}
        else:
            row = {"title": str(getattr(track, "title", "") or ""),
                   "artist": str(getattr(track, "artist", "") or ""),
                   "genre": str(getattr(track, "genre", "") or ""),
                   "year": str(getattr(track, "year", "") or ""),
                   "source": str(getattr(track, "source", "") or "")}
        row["key"] = track_key(str(row.get("title") or ""),
                               str(row.get("artist") or ""))
        row["at"] = time.time()
        return row

    def record(self, chat_key: str, track: Any) -> None:
        """Note that ``chat_key`` just played ``track``."""
        if not chat_key or track is None:
            return
        with self._lock:
            slot = self._data["chats"].setdefault(str(chat_key), {})
            plays = list(slot.get("plays") or [])
            entry = self._entry(track)
            plays = [p for p in plays if p.get("key") != entry["key"]]
            plays.append(entry)
            slot["plays"] = tail(plays, self.recent_limit)
            self._save()

    def record_user(self, user_key: str, track: Any) -> None:
        """Note that ``user_key`` just heard ``track`` (any chat)."""
        if not user_key or track is None:
            return
        with self._lock:
            slot = self._data["users"].setdefault(str(user_key), {})
            plays = list(slot.get("plays") or [])
            entry = self._entry(track)
            plays = [p for p in plays if p.get("key") != entry["key"]]
            plays.append(entry)
            slot["plays"] = tail(plays, self.recent_limit)
            self._save()

    def recent(self, chat_key: str,
               limit: int | None = None) -> list[dict[str, Any]]:
        """The chat's recent plays, oldest first."""
        try:
            slot = self._data["chats"].get(str(chat_key) or "", {})
            plays = list(slot.get("plays") or [])
            return plays[-int(limit)] if limit else plays
        except Exception:
            return []

    def recent_keys(self, chat_key: str,
                    limit: int | None = None) -> list[str]:
        return [str(p.get("key") or "")
                for p in self.recent(chat_key, limit=limit)]

    def recent_for_user(self, user_key: str,
                        limit: int | None = None) -> list[dict[str, Any]]:
        """The user's recent plays across chats ("heard it" memory)."""
        try:
            slot = self._data["users"].get(str(user_key) or "", {})
            plays = list(slot.get("plays") or [])
            return plays[-int(limit)] if limit else plays
        except Exception:
            return []

    def recent_keys_for_user(self, user_key: str,
                             limit: int | None = None) -> list[str]:
        return [str(p.get("key") or "")
                for p in self.recent_for_user(user_key, limit=limit)]

    def default_mode(self) -> str:
        """The env default mode (``NM_MUSIC_AMBIGUOUS_MODE``)."""
        raw = (os.environ.get("NM_MUSIC_AMBIGUOUS_MODE", "")
               or "").strip().lower()
        return raw if raw in AMBIGUOUS_MODES else DEFAULT_AMBIGUOUS_MODE

    def chat_mode(self, chat_key: str) -> str:
        """The chat's default mode (its own, else the env default)."""
        try:
            slot = self._data["chats"].get(str(chat_key) or "", {})
            mode = str(slot.get("mode") or "").strip().lower()
            return mode if mode in AMBIGUOUS_MODES else self.default_mode()
        except Exception:
            return self.default_mode()

    def set_chat_mode(self, chat_key: str, mode: str) -> bool:
        """Set the chat's default mode. False when the mode is unknown."""
        mode = (mode or "").strip().lower()
        if mode not in AMBIGUOUS_MODES:
            return False
        if not chat_key:
            return False
        with self._lock:
            slot = self._data["chats"].setdefault(str(chat_key), {})
            slot["mode"] = mode
            self._save()
        return True

    @classmethod
    def default(cls, home: str | os.PathLike[str] | None = None,
                *, recent_limit: int | None = None) -> "RecentPlays":
        """The store for a home dir (``$NM_HOME`` or ``~``)."""
        base = Path(home) if home else Path(
            os.environ.get("NM_HOME", "") or Path.home())
        limit = recent_limit
        if limit is None:
            try:
                limit = int(os.environ.get("NM_MUSIC_RECENT_LIMIT", "")
                            or DEFAULT_RECENT_LIMIT)
            except (TypeError, ValueError):
                limit = DEFAULT_RECENT_LIMIT
        return cls(base / "data" / "music" / "recent_plays.json",
                   recent_limit=limit)
