"""Radio mode — play one song, and it keeps going.

A radio station starts from a seed song and picks the next track
itself, like a DJ that never stops: same artist, same genre, same
album, or — when steered *different* — a new artist, style, or era.
It draws on what the music system already has:

* :mod:`nomorals.music.search` — the unified search, for finding
  the next track on any wired source;
* the user's personal list (when the in-flight ``mylist`` work
  lands — the station accepts any ``personal_list_fn`` and runs
  fine without one);
* the discover idea — rotation across artists/styles/eras, not
  just the most popular version, and a memory of what this chat
  already heard so the station does not repeat itself.

State is per chat (a group and a DM each get their own radio), held
in :class:`RadioManager`, with no cap on stations or on history.
Nothing here talks to the network itself — the caller injects the
search function, so tests run with fakes and production runs with
the real :class:`~nomorals.music.search.UnifiedSearch`.

Chat wiring (follow-up hook, not done here — see the module
footer): the ``/play`` dispatcher should send
``/play radio <seed>`` to :func:`parse_radio_command` and route the
result through :class:`RadioManager`; the button payloads come from
:meth:`RadioStation.actions`.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any, Callable

from .track import Track, normalize_text

__all__ = [
    "RadioStation", "RadioManager", "RadioCommand",
    "parse_radio_command", "similarity_score", "shared_radio_manager",
]

#: How many candidates each similarity query may bring back.
_SEARCH_LIMIT = 8

SearchFn = Callable[[str, int], list[Track]]
ListFn = Callable[[], list[Track]]


def similarity_score(seed: Track, cand: Track, *,
                     direction: str = "like") -> float:
    """How well ``cand`` follows ``seed`` on this station.

    Same artist is the strongest signal, then same album, then
    same genre, then a similar length.  ``direction="different"``
    flips the artist signal: a *new* artist scores instead, so
    steering away from the seed actually discovers instead of
    re-picking the same voice.  Scores are plain additive points,
    not a probability — the caller ranks on them.
    """
    score = 0.0
    seed_artist = normalize_text(seed.artist)
    cand_artist = normalize_text(cand.artist)
    if direction == "different":
        if cand_artist and seed_artist and cand_artist != seed_artist:
            score += 3.0
        elif cand_artist == seed_artist:
            score -= 2.0
    else:
        if cand_artist and cand_artist == seed_artist:
            score += 3.0
    if seed.album and cand.album \
            and normalize_text(seed.album) == normalize_text(cand.album):
        score += 2.0
    if seed.genre and cand.genre \
            and normalize_text(seed.genre) == normalize_text(cand.genre):
        score += 2.0
    if seed.duration_s > 0 and cand.duration_s > 0:
        ratio = cand.duration_s / seed.duration_s
        if 0.7 <= ratio <= 1.4:
            score += 1.0
    # A known-good source outranks a bare upload of the same song.
    if cand.source in ("library", "spotify", "soundcloud"):
        score += 0.5
    return score


@dataclass
class RadioCommand:
    """One parsed ``/play radio …`` command."""

    action: str  # start | skip | like | different | stop | status
    seed: str = ""
    ok: bool = True
    reason: str = ""

    @property
    def is_start(self) -> bool:
        return self.action == "start"


def parse_radio_command(text: str) -> RadioCommand:
    """Parse ``/play radio <seed> | skip | like | different | stop``.

    ``/play radio`` with no seed and no verb is a status request.
    Anything unrecognised is an error, never a silent default.
    """
    text = (text or "").strip()
    if not text.lower().startswith("radio"):
        return RadioCommand(action="", ok=False,
                            reason="not a radio command")
    rest = text[5:].strip()
    if not rest:
        return RadioCommand(action="status")
    first = rest.split(None, 1)[0].lower()
    if first in ("skip", "next"):
        return RadioCommand(action="skip")
    if first in ("like", "more"):
        return RadioCommand(action="like")
    if first in ("different", "other", "surprise"):
        return RadioCommand(action="different")
    if first in ("stop", "off", "end"):
        return RadioCommand(action="stop")
    if first == "status":
        return RadioCommand(action="status")
    return RadioCommand(action="start", seed=rest)


@dataclass
class RadioStation:
    """One chat's radio: a seed, a direction, and a memory.

    ``search`` is ``fn(query, limit) -> [Track]``; when omitted the
    production unified search is used (lazy import, so tests never
    pay for connectors).  ``personal_list`` is an optional
    ``fn() -> [Track]`` — the user's own saved songs, mixed into
    the candidate pool so the radio can play what they already
    liked.  History is never trimmed (no cap); repeats are only
    allowed once the whole candidate pool for the current seed has
    been heard, and then only with the pool-exhausted flag set.
    """

    chat_id: str
    search: SearchFn | None = None
    personal_list: ListFn | None = None

    seed: Track | None = None
    current: Track | None = None
    direction: str = "like"
    playing: bool = False
    history: list[str] = field(default_factory=list)
    pool_exhausted: bool = False

    # -- lifecycle -------------------------------------------------

    def start(self, seed_query: str) -> Track | None:
        """Resolve the seed and start the station.  None = not found."""
        found = self._search(seed_query, _SEARCH_LIMIT)
        if not found:
            return None
        self.seed = found[0]
        self.current = self.seed
        self.history = [self.seed.key]
        self.direction = "like"
        self.playing = True
        self.pool_exhausted = False
        return self.seed

    def stop(self) -> None:
        """Stop the station; the history is kept for the report."""
        self.playing = False
        self.current = None

    def steer(self, direction: str) -> str:
        """``like`` (more of the same) or ``different`` (discover)."""
        if direction not in ("like", "different"):
            raise ValueError(f"unknown radio direction: {direction!r}")
        self.direction = direction
        return direction

    # -- the DJ ----------------------------------------------------

    def next_track(self) -> Track | None:
        """Pick the next track.  None = nothing left to play."""
        if not self.playing or self.seed is None:
            return None
        pool = self._candidate_pool()
        ranked = sorted(
            ((similarity_score(self.current or self.seed, t,
                               direction=self.direction), t)
             for t in pool if t.key not in self.history),
            key=lambda st: (-st[0], st[1].display))
        if not ranked:
            # Every candidate has been heard: allow repeats rather
            # than going silent, and say so.
            ranked = sorted(
                ((similarity_score(self.current or self.seed, t,
                                   direction=self.direction), t)
                 for t in pool),
                key=lambda st: (-st[0], st[1].display))
            self.pool_exhausted = True
            if not ranked:
                return None
        pick = ranked[0][1]
        self.current = pick
        self.history.append(pick.key)
        return pick

    def skip(self) -> Track | None:
        """Skip the current track — same as picking the next one."""
        return self.next_track()

    # -- candidates ------------------------------------------------

    def _queries(self) -> list[str]:
        """What to ask the search for, given the current track."""
        cur = self.current or self.seed
        if cur is None:
            return []
        queries: list[str] = []
        if cur.artist:
            queries.append(cur.artist)
        if cur.genre:
            queries.append(cur.genre)
        if cur.album:
            queries.append(f"{cur.artist} {cur.album}".strip())
        if self.direction == "different" and cur.artist:
            # Discover: ask for the genre without the artist, so a
            # new voice in the same neighbourhood can surface.
            queries.append(cur.genre or "music")
        return queries

    def _candidate_pool(self) -> list[Track]:
        """Search + personal list, deduped by track key."""
        pool: dict[str, Track] = {}
        for q in self._queries():
            for t in self._search(q, _SEARCH_LIMIT):
                pool.setdefault(t.key, t)
        if self.personal_list is not None:
            try:
                for t in self.personal_list() or []:
                    pool.setdefault(t.key, t)
            except Exception:  # noqa: BLE001 - list is optional
                pass
        return list(pool.values())

    def _search(self, query: str, limit: int) -> list[Track]:
        if self.search is not None:
            return self.search(query, limit) or []
        from .search import UnifiedSearch, default_sources
        return UnifiedSearch(default_sources()).search(
            query, limit=limit).tracks

    # -- presentation ----------------------------------------------

    def now_playing_text(self) -> str:
        """One-line status for the chat."""
        if not self.playing or self.current is None:
            return "📻 radio is off — /play radio <song> to start it"
        seed = f" (seed: {self.seed.display})" if self.seed else ""
        note = " — pool heard through, repeats from here" \
            if self.pool_exhausted else ""
        return (f"📻 now playing: {self.current.display}{seed}\n"
                f"direction: {self.direction} · "
                f"heard this session: {len(self.history)}{note}")

    def actions(self) -> list[tuple[str, str]]:
        """Button payloads for the current screen (label, command)."""
        return [
            ("⏭ Skip", "play radio skip"),
            ("🎧 More like this", "play radio like"),
            ("🔀 Different", "play radio different"),
            ("⏹ Stop radio", "play radio stop"),
        ]


#: One radio per chat, shared by every surface that drives it —
#: ``/play radio``, the ``music_radio`` tool, and the listening
#: party (whose auto-DJ *is* a RadioStation, not a second session
#: class).  A group with a party radio and a ``/play radio`` must
#: hear ONE station, so all three call :func:`shared_radio_manager`
#: instead of building their own manager.
_SHARED_MANAGER: "RadioManager | None" = None
_SHARED_LOCK = threading.Lock()


def shared_radio_manager(search: SearchFn | None = None,
                         personal_list: ListFn | None = None) -> "RadioManager":
    """The process-wide radio manager (one station per chat)."""
    global _SHARED_MANAGER
    with _SHARED_LOCK:
        if _SHARED_MANAGER is None:
            _SHARED_MANAGER = RadioManager(
                search=search, personal_list=personal_list)
        return _SHARED_MANAGER


class RadioManager:
    """Every chat's radio, keyed by chat id.  No cap on stations."""

    def __init__(self, search: SearchFn | None = None,
                 personal_list: ListFn | None = None) -> None:
        self._search = search
        self._personal_list = personal_list
        self._stations: dict[str, RadioStation] = {}
        self._lock = threading.Lock()

    def station_for(self, chat_id: str) -> RadioStation:
        """The station for a chat, creating it on first use."""
        with self._lock:
            station = self._stations.get(str(chat_id))
            if station is None:
                station = RadioStation(
                    chat_id=str(chat_id), search=self._search,
                    personal_list=self._personal_list)
                self._stations[str(chat_id)] = station
            return station

    def stop(self, chat_id: str) -> bool:
        """Stop a chat's radio.  False = it was not playing."""
        station = self._stations.get(str(chat_id))
        if station is None or not station.playing:
            return False
        station.stop()
        return True

    def active_chats(self) -> list[str]:
        """Chat ids with a radio currently playing."""
        return [cid for cid, s in self._stations.items() if s.playing]


# ---------------------------------------------------------------------------
# Chat wiring — LANDED on feat/listening-party (was a pending hook):
#
# * tools.py ``register()`` — ``music_radio`` tool, dispatching
#   ``parse_radio_command`` through :func:`shared_radio_manager`.
# * runtime_media.py ``/play`` — ``/play radio <seed>`` routes to the
#   same shared manager; the station's ``actions()`` are the buttons.
# * ``/identify`` (see identify.py) is the voice-note reply flow:
#   reply to a voice note / audio message with ``/identify``.
# ---------------------------------------------------------------------------
