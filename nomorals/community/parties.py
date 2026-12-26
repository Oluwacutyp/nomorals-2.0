"""AI-run parties for group chats.

One party, end to end, driven by the bot inside the group:

    INVITE → START → MUSIC → GAMES → SCORE → WALL → END → NEXT DAY

* **INVITE** — a party is a recurring-able :mod:`nomorals.community.events`
  event with RSVPs, so a weekly Friday party is one ritual, not a new
  invite every week.
* **START** — the bot pings the group and the DJ opens (an injectable
  ``dj_opener`` callable; the default opener is an honest text opener,
  not a fake audio stream).
* **MUSIC** — members request tracks and vote; the queue is
  vote-ordered, ties break by earliest request. A request is a
  real track: ``next_track`` resolves it through the injected
  ``audio_resolver`` (unified music search + download) and delivers
  the audio file through the injected ``deliver_audio`` hook, so
  the group hears the song, not just its title. When the queue
  runs dry and the party radio is on, a :class:`RadioStation
  <nomorals.music.radio.RadioStation>` — the same endless-radio
  engine ``/play radio`` uses, shared per chat — keeps picking
  similar songs as the auto-DJ. The party owns the session; the
  radio is the engine inside it, never a second session class.
* **GAMES** — trivia rounds between tracks via an injectable
  ``trivia_provider`` (any callable returning a question dict, or
  ``None``). Quiz points + streaks live here.
* **SCORE** — achievements (first win, streaks, top voter, MVP) and an
  injectable ``economy_hook`` that credits group-economy points.
* **WALL** — members post text/photo/video moments; the wall feeds the recap.
* **END** — auto-recap: top tracks, top players, top wall moments.
* **NEXT DAY** — a "last night" card for the most recent ended party.

**Fail-soft is the whole contract.** A party is a live social moment;
one broken step (a trivia provider raising, a DJ opener timing out,
an economy hook failing) must never kill the party or raise into the
chat layer. Every step runs through :meth:`PartyManager._safe`:
failures are recorded on ``party.failures``, the party keeps going,
and the chat sees silence — never an exception, never a traceback.

**Rehearsals.** The first three parties in a group are flagged
``rehearsal=True``: they run the full show, but economy credits are
dry-run only (computed, reported, never credited) and the recap says
so. Rehearsals let a group learn the format before points are real.

**Isolation.** stdlib + ``nomorals.core`` + sibling community modules
only (``events``). No owner data, no memory, no connectors. The DJ,
trivia, and economy hooks are all injected callables — this module
never reaches outside the group boundary to find them.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..core.ids import new_short_id
from ..core.limits import cap_value, register_cap
from ..core.logging_setup import get_logger
from .events import EventStore

_log = get_logger("nomorals.community.parties")

__all__ = [
    "Party", "PartyManager", "PartyStore", "PartyRecap",
    "PARTY_STATES", "REHEARSAL_COUNT", "TRIVIA_POINTS", "STREAK_BONUS_CAP",
    "format_recap", "format_last_night_card",
    "control_party", "party_economy_hook", "party_buttons",
    "default_party_audio_resolver", "default_party_radio_pick",
    "dj_request_purchase_check", "grant_dj_request_token",
]

#: First N parties per group run as rehearsals (dry-run economy).
REHEARSAL_COUNT = 3

#: Points for a correct trivia answer, plus streak bonus.
TRIVIA_POINTS = 10
STREAK_BONUS_PER = 2
#: Most streak-bonus points one answer may earn.
#: ``NM_COMMUNITY_PARTIES_STREAK_BONUS_CAP``; 0 = unlimited (the
#: whole streak bonus is paid, however long the streak).
STREAK_BONUS_CAP = register_cap(
    "NM_COMMUNITY_PARTIES_STREAK_BONUS_CAP", 10, area="community",
    what="most streak-bonus points one trivia answer may earn")

PARTY_STATES = ("planned", "invited", "live", "paused", "ended")
#: Per-member queued-track limit per party. 0 = unlimited (the
#: default — no hard caps); a group that wants flood protection
#: sets NM_PARTY_TRACK_REQUEST_LIMIT to a positive number.
#: Registered cap (slice 33). The constant is only the import-time
#: default; track_request_limit() re-reads the env at call time, so
#: the knob stays live (the old frozen int() read at import time
#: meant a process that changed the env never saw the new value).
TRACK_REQUEST_LIMIT = register_cap(
    "NM_PARTY_TRACK_REQUEST_LIMIT", 0, area="community",
    what="most tracks one member may queue per party (0 = unlimited)")


def track_request_limit() -> int:
    """Live per-member queued-track limit; 0 = unlimited."""
    return max(0, int(cap_value("NM_PARTY_TRACK_REQUEST_LIMIT", 0) or 0))

#: Grace after a track's duration before auto-advance fires, so a
#: track that is a few seconds longer than its metadata says does
#: not get cut off mid-outro.
_AUTO_ADVANCE_GRACE_S = 5.0

#: Grace after a track's duration before auto-advance fires, so a
#: track that is a few seconds longer than its metadata says does
#: not get cut off mid-outro.
_AUTO_ADVANCE_GRACE_S = 5.0

#: Grace after a track's duration before auto-advance fires, so a
#: track that is a few seconds longer than its metadata says does
#: not get cut off mid-outro.
_AUTO_ADVANCE_GRACE_S = 5.0

_DATA_DIR = Path.home() / ".devon" / "community" / "parties"


def _theme_banner(theme: str) -> str:
    """The theme as the group sees it — emoji + the name in the
    theme's own font treatment from the shared style layer
    (``nomorals.music.themes.theme_banner``).  Never raises and
    never guesses: an unknown theme, or a missing themes module,
    renders as the plain theme text."""
    try:
        from ..music.themes import theme_banner

        return theme_banner(theme)
    except Exception:  # noqa: BLE001 - styling never eats a message
        return (theme or "").strip()


def _theme_seed(theme: str) -> str:
    """The query the radio opens ``theme``'s set from (first
    named artist, else first genre), or "" when the theme has no
    catalogue match."""
    try:
        from ..music.themes import resolve_theme
        from ..music.themes import theme_seed as _seed

        profile = resolve_theme(theme)
        return _seed(profile) if profile is not None else ""
    except Exception:  # noqa: BLE001 - no seed without the map
        return ""


def _theme_mapped(theme: str) -> bool:
    """Whether ``theme`` has a catalogue match the DJ can steer
    by.  An unmapped theme is never forced into a guess — the DJ
    plays open and says so (honest fallback)."""
    if not (theme or "").strip():
        return False
    try:
        from ..music.themes import resolve_theme

        return resolve_theme(theme) is not None
    except Exception:  # noqa: BLE001 - no map, no claim
        return False


#: One radio manager per injected search function: a party's
#: station survives across PartyManager instances built with the
#: same search (every ``/party`` command builds a fresh manager),
#: while the production path (no injected search) shares the
#: process-wide manager.  The manager holds its search function,
#: so a cached id can never be reused by another function.
_RADIO_MANAGERS: dict[int, Any] = {}


def _manager_for_search(search: Callable[[str, int], Any]) -> Any:
    """The RadioManager for ``search`` (one per function)."""
    from ..music.radio import RadioManager

    key = id(search)
    manager = _RADIO_MANAGERS.get(key)
    if manager is None:
        # Memory-only: the party persists through PartyStore, and a
        # second manager must never share the shared manager's state
        # file (two writers, last-writer-wins, stations lost).
        manager = RadioManager(search=search, state_path="")
        _RADIO_MANAGERS[key] = manager
    return manager


# ── data model ─────────────────────────────────────────────────────────────


@dataclass
class PartyRecap:
    """The auto-recap produced at END. Plain data, no side effects."""

    party_id: str = ""
    title: str = ""
    rehearsal: bool = False
    started_at: float = 0.0
    ended_at: float = 0.0
    attendees: list[str] = field(default_factory=list)
    top_tracks: list[dict[str, Any]] = field(default_factory=list)
    top_players: list[dict[str, Any]] = field(default_factory=list)
    top_wall: list[dict[str, Any]] = field(default_factory=list)
    achievements: list[dict[str, Any]] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)
    economy_credited: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PartyRecap":
        return cls(
            party_id=str(data.get("party_id", "")),
            title=str(data.get("title", "")),
            rehearsal=bool(data.get("rehearsal")),
            started_at=float(data.get("started_at") or 0.0),
            ended_at=float(data.get("ended_at") or 0.0),
            attendees=[str(x) for x in (data.get("attendees") or [])],
            top_tracks=list(data.get("top_tracks") or []),
            top_players=list(data.get("top_players") or []),
            top_wall=list(data.get("top_wall") or []),
            achievements=list(data.get("achievements") or []),
            failures=[str(x) for x in (data.get("failures") or [])],
            economy_credited={str(k): int(v)
                              for k, v in (data.get("economy_credited") or {}).items()},
        )


@dataclass
class Party:
    """One party: state machine + queue + scores + wall."""

    id: str = ""
    group_id: str = ""
    title: str = ""
    host: str = ""
    theme: str = ""
    starts_at: float = 0.0
    state: str = "planned"  # planned → invited → live → paused ↔ live → ended
    rehearsal: bool = False
    event_id: str = ""  # linked events.py event (INVITE + RSVP source of truth)
    created_at: float = 0.0
    started_at: float = 0.0
    ended_at: float = 0.0
    outbox: list[str] = field(default_factory=list)  # messages for the host to deliver
    queue: list[dict[str, Any]] = field(default_factory=list)  # track requests
    played: list[dict[str, Any]] = field(default_factory=list)  # played tracks
    current_track: dict[str, Any] | None = None
    # -- audio state (listening-party layer) --
    # ``playing_since`` is when the current track started being
    # delivered; with its duration it drives auto-advance.  Radio
    # state persists on the party (seed/direction/on) while the
    # RadioStation itself lives in the manager — a restart re-seeds
    # the station from these fields instead of losing the party.
    playing_since: float = 0.0
    radio_on: bool = False
    radio_seed: str = ""
    radio_direction: str = "like"
    votes: dict[str, list[str]] = field(default_factory=dict)  # track_id → voters
    trivia_scores: dict[str, int] = field(default_factory=dict)
    trivia_streaks: dict[str, int] = field(default_factory=dict)
    trivia_rounds: int = 0
    wall: list[dict[str, Any]] = field(default_factory=list)
    achievements: list[dict[str, Any]] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)
    economy_credited: dict[str, int] = field(default_factory=dict)
    recap: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Party":
        p = cls(
            id=str(data.get("id", "")),
            group_id=str(data.get("group_id", "")),
            title=str(data.get("title", "")),
            host=str(data.get("host", "")),
            theme=str(data.get("theme", "")),
            starts_at=float(data.get("starts_at") or 0.0),
            state=str(data.get("state", "planned")),
            rehearsal=bool(data.get("rehearsal")),
            event_id=str(data.get("event_id", "")),
            created_at=float(data.get("created_at") or 0.0),
            started_at=float(data.get("started_at") or 0.0),
            ended_at=float(data.get("ended_at") or 0.0),
            outbox=[str(x) for x in (data.get("outbox") or [])],
            queue=list(data.get("queue") or []),
            played=list(data.get("played") or []),
            current_track=data.get("current_track"),
            playing_since=float(data.get("playing_since") or 0.0),
            radio_on=bool(data.get("radio_on")),
            radio_seed=str(data.get("radio_seed") or ""),
            radio_direction=str(data.get("radio_direction") or "like"),
            votes={str(k): [str(v) for v in vs]
                   for k, vs in (data.get("votes") or {}).items()},
            trivia_scores={str(k): int(v)
                           for k, v in (data.get("trivia_scores") or {}).items()},
            trivia_streaks={str(k): int(v)
                            for k, v in (data.get("trivia_streaks") or {}).items()},
            trivia_rounds=int(data.get("trivia_rounds") or 0),
            wall=list(data.get("wall") or []),
            achievements=list(data.get("achievements") or []),
            failures=[str(x) for x in (data.get("failures") or [])],
            economy_credited={str(k): int(v)
                              for k, v in (data.get("economy_credited") or {}).items()},
            recap=data.get("recap"),
        )
        return p

    # ── derived ──
    def attendees(self) -> list[str]:
        seen: list[str] = []
        for src in (self.queue, self.wall):
            for item in src:
                who = str(item.get("by") or item.get("author") or "")
                if who and who not in seen:
                    seen.append(who)
        for who in list(self.trivia_scores) + list(self.votes_voters()):
            if who not in seen:
                seen.append(who)
        if self.host and self.host not in seen:
            seen.append(self.host)
        return seen

    def votes_voters(self) -> list[str]:
        out: list[str] = []
        for voters in self.votes.values():
            for v in voters:
                if v not in out:
                    out.append(v)
        return out

    def queue_ranked(self) -> list[dict[str, Any]]:
        """Queue ordered: priority (DJ Request) first, then votes
        desc, ties by earliest request."""

        def key(t: dict[str, Any]) -> tuple[int, int, float]:
            return (0 if t.get("priority") else 1,
                    -len(self.votes.get(str(t.get("id", "")), [])),
                    float(t.get("requested_at") or 0.0))

        return sorted(self.queue, key=key)


class PartyStore:
    """JSON persistence for parties, per group. Never raises."""

    def __init__(self, data_dir: Path | str | None = None) -> None:
        self.data_dir = Path(data_dir) if data_dir else _DATA_DIR

    def _path(self, group_id: str) -> Path:
        # Collision-proof stem (department.safe_group_stem); the
        # lossy original merged distinct groups into one file.
        from .department import safe_group_stem

        return self.data_dir / f"{safe_group_stem(str(group_id))}.json"

    def _legacy_path(self, group_id: str) -> Path:
        safe = "".join(c if c.isalnum() or c in ("_", "-", ".") else "_"
                       for c in str(group_id)).strip("_") or "group"
        return self.data_dir / f"{safe}.json"

    def load(self, group_id: str) -> list[Party]:
        path = self._path(group_id)
        if not path.exists():
            legacy = self._legacy_path(group_id)
            if legacy != path and legacy.exists():
                path = legacy
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        except (OSError, ValueError) as exc:
            # Corrupt is not empty: quarantine so the next save
            # cannot overwrite the only copy (storeguard rule).
            try:
                from ..core.storeguard import quarantine_file
                from .failures import record_failure

                quarantine_file(path, site="community.parties.load",
                                exc=exc, logger=_log,
                                record=record_failure)
            except Exception:  # noqa: BLE001 - never break load
                pass
            return []
        out: list[Party] = []
        for item in raw if isinstance(raw, list) else []:
            try:
                p = Party.from_dict(item)
                # Group filter: legacy shared files never leak a
                # colliding group's parties.
                if p.id and p.group_id == group_id:
                    out.append(p)
            except (TypeError, ValueError, AttributeError):
                continue
        return out

    def save(self, group_id: str, parties: list[Party]) -> None:
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            tmp = self._path(group_id).with_suffix(".tmp")
            tmp.write_text(json.dumps([p.to_dict() for p in parties],
                                     ensure_ascii=False, indent=1),
                           encoding="utf-8")
            tmp.replace(self._path(group_id))
        except OSError as exc:
            _log.warning("party save failed for %s: %s", group_id, exc)

    def get(self, group_id: str, party_id: str) -> Party | None:
        from .department import match_by_id

        return match_by_id(self.load(group_id), party_id)

    # ── theme votes: the next party's theme, voted in advance ──
    # One file per group, next to the party file: theme → voters +
    # weight. A bought party_theme_vote casts weight 2 (the
    # "counts double" the shop promises); a plain vote would be
    # weight 1. Votes are consumed when a party takes the winner
    # as its theme — never carried across two parties.
    # (Ported from feat/games-economy, 2026-12-11 — the theme
    # ballot, unchanged.)
    def _votes_path(self, group_id: str) -> Path:
        from .department import safe_group_stem

        return self.data_dir / f"{safe_group_stem(str(group_id))}_theme_votes.json"

    def load_theme_votes(self, group_id: str) -> dict[str, dict[str, Any]]:
        path = self._votes_path(group_id)
        if not path.exists():
            legacy = self._legacy_path(group_id).with_name(
                self._legacy_path(group_id).stem + "_theme_votes.json")
            if legacy != path and legacy.exists():
                path = legacy
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(raw, dict):
            return {}
        out: dict[str, dict[str, Any]] = {}
        for key, val in raw.items():
            if not isinstance(val, dict):
                continue
            out[str(key)] = {
                "name": str(val.get("name") or key),
                "voters": [str(v) for v in (val.get("voters") or [])],
                "weight": int(val.get("weight") or 0),
            }
        return out

    def save_theme_votes(self, group_id: str,
                         votes: dict[str, dict[str, Any]]) -> None:
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            tmp = self._votes_path(group_id).with_suffix(".tmp")
            tmp.write_text(json.dumps(votes, ensure_ascii=False,
                                      indent=1), encoding="utf-8")
            tmp.replace(self._votes_path(group_id))
        except OSError as exc:
            _log.warning("party theme votes save failed for %s: %s",
                         group_id, exc)

    def cast_theme_vote(self, group_id: str, member: str, theme: str,
                        weight: int = 1) -> dict[str, Any] | None:
        """Cast a (weighted) theme vote for the next party. Returns
        the theme's tally entry, or None when the theme is blank."""
        name = (theme or "").strip()[:80]
        if not name or not member:
            return None
        key = name.lower()
        votes = self.load_theme_votes(group_id)
        entry = votes.get(key) or {"name": name, "voters": [],
                                   "weight": 0}
        entry["name"] = str(entry.get("name") or name)
        voters = [str(v) for v in (entry.get("voters") or [])]
        if str(member) not in voters:
            voters.append(str(member))
        entry["voters"] = voters
        entry["weight"] = int(entry.get("weight") or 0) + max(1, int(weight))
        votes[key] = entry
        self.save_theme_votes(group_id, votes)
        return dict(entry)

    def theme_standings(self, group_id: str) -> list[dict[str, Any]]:
        """Theme tallies, leader first (weight desc, name asc)."""
        votes = self.load_theme_votes(group_id)
        return sorted((dict(v) for v in votes.values()),
                      key=lambda v: (-int(v.get("weight") or 0),
                                     str(v.get("name") or "").lower()))

    def leading_theme(self, group_id: str) -> str:
        standings = self.theme_standings(group_id)
        return str(standings[0]["name"]) if standings else ""

    def take_winning_theme(self, group_id: str) -> str:
        """Take the leading theme for a new party and clear the
        ballot — the votes picked ONE party's theme, never two."""
        winner = self.leading_theme(group_id)
        if winner:
            self.save_theme_votes(group_id, {})
        return winner

    def put(self, party: Party) -> None:
        parties = [p for p in self.load(party.group_id) if p.id != party.id]
        parties.append(party)
        self.save(party.group_id, parties)

    def live(self, group_id: str) -> Party | None:
        for p in self.load(group_id):
            if p.state == "live":
                return p
        return None

    # ── DJ Request tokens (group shop, ``dj_request``) ──────────
    # A bought DJ Request is banked here, per group — not on any
    # one party — so a token bought between parties survives to the
    # next one, and a party ending mid-buy never loses the purchase
    # (the token is the value; there is nothing to refund).  One
    # token is spent by its owner's next request, which jumps the
    # queue (see PartyManager.request_track).
    def _tokens_path(self, group_id: str) -> Path:
        safe = "".join(c if c.isalnum() or c in ("_", "-", ".") else "_"
                       for c in str(group_id)).strip("_") or "group"
        return self.data_dir / f"{safe}.dj_tokens.json"

    def dj_token_count(self, group_id: str, member: str) -> int:
        try:
            raw = json.loads(self._tokens_path(group_id).read_text(
                encoding="utf-8"))
            return int((raw or {}).get(str(member), 0))
        except (OSError, ValueError, TypeError, AttributeError):
            return 0

    def grant_dj_token(self, group_id: str, member: str) -> int:
        """Bank one DJ Request token. Returns the member's balance."""
        try:
            path = self._tokens_path(group_id)
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raw = {}
            if not isinstance(raw, dict):
                raw = {}
            raw[str(member)] = int(raw.get(str(member), 0)) + 1
            self.data_dir.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(raw, ensure_ascii=False),
                           encoding="utf-8")
            tmp.replace(path)
            return int(raw[str(member)])
        except OSError as exc:
            _log.warning("dj token grant failed for %s: %s", group_id, exc)
            return 0

    def take_dj_token(self, group_id: str, member: str) -> bool:
        """Spend one banked token. False = none banked."""
        try:
            path = self._tokens_path(group_id)
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return False
            if not isinstance(raw, dict):
                return False
            have = int(raw.get(str(member), 0))
            if have <= 0:
                return False
            raw[str(member)] = have - 1
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(raw, ensure_ascii=False),
                           encoding="utf-8")
            tmp.replace(path)
            return True
        except OSError as exc:
            _log.warning("dj token spend failed for %s: %s", group_id, exc)
            return False


# ── manager ────────────────────────────────────────────────────────────────


class PartyManager:
    """Runs parties. Hooks are injected; every step is fail-soft.

    ``dj_opener``: ``Callable[[dict], str | None]`` — called with the
    opening track, returns the opener line (or None to use the default).
    ``trivia_provider``: ``Callable[[Party], dict | None]`` — returns
    ``{question, options, answer_index}`` or None when out of questions.
    ``economy_hook``: ``Callable[[group_id, member, amount, reason], bool]``
    — credits group-economy points; its return is ignored on failure.
    ``emit``: ``Callable[[str], None]`` — delivers a message to the
    group. Default collects into ``party.outbox``.
    ``audio_resolver``: ``Callable[[str], dict | None]`` — resolves a
    track title/query to ``{path, title, artist, duration, source}``
    (a downloaded audio file) or None when it cannot be found.  The
    party never talks to the network itself; the production resolver
    is the unified music search + downloader (see
    :func:`default_party_audio_resolver`).  Without one, requests
    stay title-only and ``next_track`` says so honestly.
    ``deliver_audio``: ``Callable[[str, str], bool]`` — sends a
    downloaded audio file to the group: ``(path, caption)`` → True
    when the chat actually got it.  Without one, the track is
    marked played with its path recorded and the group is told
    the file could not be sent.
    ``radio_search``: the search function for the party's radio
    station (``fn(query, limit) -> [Track]``); defaults to the
    shared radio manager's production search.  The radio station
    is the shared per-chat :class:`RadioStation
    <nomorals.music.radio.RadioStation>` — the party never owns a
    second session class, and a group hears one station whether
    it is driven by the party or by ``/play radio``.
    """

    def __init__(self, store: PartyStore | None = None,
                 event_store: EventStore | None = None,
                 dj_opener: Callable[[dict[str, Any]], str | None] | None = None,
                 trivia_provider: Callable[[Party], dict[str, Any] | None] | None = None,
                 economy_hook: Callable[[str, str, int, str], bool] | None = None,
                 emit: Callable[[str], None] | None = None,
                 activity_hook: Callable[[str, str, str], Any] | None = None,
                 audio_resolver: Callable[[str], dict[str, Any] | None] | None = None,
                 deliver_audio: Callable[[str, str], bool] | None = None,
                 radio_search: Callable[[str, int], Any] | None = None) -> None:
        self.store = store or PartyStore()
        self.events = event_store or EventStore()
        self.dj_opener = dj_opener
        self.trivia_provider = trivia_provider
        self.economy_hook = economy_hook
        self._emit = emit
        # activity_hook: (group_id, member, kind) — records the
        # GroupEconomy earn-table activity (event_host, event_attend,
        # trivia_win). Separate from economy_hook (token credits);
        # fail-soft like everything else here.
        self.activity_hook = activity_hook
        self.audio_resolver = audio_resolver
        self.deliver_audio = deliver_audio
        self._radio_search = radio_search
        self._radio_mgr: Any = None  # lazy, shared per chat

    def _activity(self, party: Party, member: str, kind: str) -> None:
        if party.rehearsal or self.activity_hook is None:
            return
        self._safe(party, f"activity.{kind}",
                   lambda: self.activity_hook(party.group_id, member,
                                              kind))

    # ── fail-soft core ──
    def _safe(self, party: Party, step: str, fn: Callable[[], Any]) -> Any:
        """Run ``fn``; on failure record it and return None. Never raises."""
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001 — fail-soft is the contract
            _log.debug("party %s step %s failed: %s", party.id, step, exc)
            party.failures.append(f"{step}: {type(exc).__name__}")
            return None

    def _say(self, party: Party, text: str) -> None:
        if self._emit is not None:
            self._safe(party, "emit", lambda: self._emit(text))  # type: ignore[misc]
        else:
            party.outbox.append(text)

    # ── INVITE ──
    # ── THEME VOTES ──
    # (Ported from feat/games-economy, 2026-12-11 — the theme
    # ballot passthroughs, unchanged.)
    def cast_theme_vote(self, group_id: str, member: str, theme: str,
                        weight: int = 2) -> dict[str, Any] | None:
        """A theme vote for the next party. The shop's
        party_theme_vote buys weight 2 — the vote counts double."""
        return self.store.cast_theme_vote(group_id, member, theme,
                                          weight=weight)

    def theme_standings(self, group_id: str) -> list[dict[str, Any]]:
        return self.store.theme_standings(group_id)

    def take_winning_theme(self, group_id: str) -> str:
        """Take the ballot winner for a new party (ballot clears)."""
        return self.store.take_winning_theme(group_id)

    def create_party(self, group_id: str, title: str, starts_at: float,
                     host: str = "", theme: str = "",
                     recurrence: str = "") -> Party | None:
        """Create a party + its linked event (INVITE). Never raises."""
        try:
            title = (title or "").strip()[:120] or "Party"
            if not group_id or starts_at <= 0:
                return None
            past = self.store.load(group_id)
            rehearsal = len(past) < REHEARSAL_COUNT
            party = Party(
                id="pty_" + new_short_id(),
                group_id=group_id,
                title=title,
                host=(host or "").strip() or "host",
                theme=(theme or "").strip()[:80],
                starts_at=starts_at,
                state="planned",
                rehearsal=rehearsal,
                created_at=time.time(),
            )
            ev = self._safe(party, "event.create", lambda: self.events.create_event(
                group_id, f"🎉 {title}", starts_at,
                where="group chat", created_by=party.host,
                recurrence=recurrence,
                description=f"Party: {title}" + (f" · theme: {theme}" if theme else "")))
            if ev is not None:
                party.event_id = ev.id
            party.state = "invited"
            self.store.put(party)
            # the host earns the earn-table's event_host (40) — the
            # activity hook pays it through the GroupEconomy.
            self._activity(party, party.host, "event_host")
            flag = " 🧪 rehearsal — points are dry-run" if rehearsal else ""
            theme_bit = _theme_banner(theme) if theme else "open"
            self._say(party, f"🎉 **{title}** is on!{flag}\n"
                             f"Theme: {theme_bit} · "
                             f"RSVP: /cgroup event rsvp {party.event_id} yes")
            self.store.put(party)
            return party
        except Exception as exc:  # noqa: BLE001
            _log.warning("create_party failed: %s", exc)
            return None

    def rsvp(self, party: Party, member: str, choice: str) -> str:
        """RSVP through the linked event. '' when no linked event."""
        if not party.event_id:
            return ""
        result = self._safe(party, "rsvp",
                            lambda: self.events.rsvp(party.event_id, member, choice))
        if str(choice or "").strip().lower() in ("yes", "y", "going"):
            # showing up earns the earn-table's event_attend (10).
            self._activity(party, member, "event_attend")
        return str(result or "")

    # ── START ──
    def _theme_opener_line(self, party: Party) -> str:
        """The DJ opener for a themed party: the theme's set,
        cued from the theme so the radio opens on it — and an
        honest line when the theme has no catalogue match, instead
        of a forced bad one.  Starting a party never hits the
        network: the opener is the announcement + the cue, and
        the first themed pick plays when the radio starts."""
        try:
            from ..music.themes import resolve_theme, theme_seed
        except Exception:  # noqa: BLE001 - no themes module, plain opener
            return (f"🎧 DJ opens with a **{party.theme}** set — "
                    "the theme the group voted for. Let's go!")
        profile = resolve_theme(party.theme)
        if profile is None:
            return (f"🎧 DJ opens — “{party.theme}” has no match in "
                    "the catalogue, so tonight plays open. "
                    "/party theme <name> steers it.")
        if not party.radio_seed:
            party.radio_seed = theme_seed(profile)
        return (f"🎧 DJ opens with a {_theme_banner(party.theme)} set — "
                f"the radio is cued from {party.radio_seed}. "
                "/party radio starts the set, or request a track.")

    def start_party(self, party: Party, opener_track: dict[str, Any] | None = None) -> bool:
        """START: ping the group, DJ opens. Returns False when not startable."""
        if party.state not in ("invited", "planned", "paused"):
            return False
        party.state = "live"
        party.started_at = time.time()
        theme_bit = (f" · {_theme_banner(party.theme)}"
                     if party.theme else " · theme: open")
        self._say(party, f"🎉 **{party.title}** is LIVE!"
                         f"{theme_bit} — drop requests, vote, play.")
        opener = opener_track or {"id": "trk_opener", "title": "Party opener",
                                "by": party.host}
        line = self._safe(party, "dj.open", lambda: self.dj_opener(opener)
                          if self.dj_opener is not None else None)
        if not line:
            if opener_track is None and party.theme:
                line = self._theme_opener_line(party)
            else:
                line = (f"🎧 DJ opens with "
                        f"**{opener.get('title', 'the opener')}** — let's go!")
        self._say(party, str(line))
        party.current_track = dict(opener)
        self.store.put(party)
        return True

    def pause_party(self, party: Party) -> bool:
        if party.state != "live":
            return False
        party.state = "paused"
        self._say(party, "⏸️ Party paused — the music waits. Say go to resume.")
        self.store.put(party)
        return True

    def resume_party(self, party: Party) -> bool:
        if party.state != "paused":
            return False
        return self.start_party(party)

    # ── MUSIC (listening-party audio layer) ──
    def request_track(self, party: Party, member: str, title: str,
                      priority: bool = False) -> dict[str, Any] | None:
        """MUSIC: queue a track request. Per-member flood cap enforced.

        A request is a real track: the title is resolved to audio
        when it comes up in :meth:`next_track`, not here, so
        requesting stays instant.  ``priority`` (or one banked DJ
        Request token, spent automatically) puts the track at the
        front of the queue — that is what the group shop's
        ``dj_request`` buys.
        """
        if party.state != "live" or not (title or "").strip():
            return None
        mine = [t for t in party.queue if t.get("by") == member]
        limit = track_request_limit()
        if limit > 0 and len(mine) >= limit:
            self._say(party, f"@{member} — request cap reached ({limit}). "
                             "Vote on what's queued instead! 🗳️")
            return None
        if not priority and self.store.take_dj_token(party.group_id, member):
            priority = True
            self._say(party, f"🎧 @{member}'s DJ Request jumps the queue!")
        track = {"id": "trk_" + new_short_id(),
                 "title": title.strip()[:160],
                 "by": member,
                 "requested_at": time.time(),
                 "votes": 0,
                 "priority": bool(priority)}
        party.queue.append(track)
        party.votes.setdefault(track["id"], [])
        self.store.put(party)
        return track

    def vote_track(self, party: Party, member: str, track_id: str) -> bool:
        """Vote for a queued track. One vote per member per track.

        This is the LiveDJ vote-next behaviour, folded in here:
        highest-voted queued track wins, ties break by earliest
        request.  ``LiveDJ`` (``media/dj_long.py``) is dead — no
        caller ever drove it — so the party is the one live
        vote-next session; no third session class exists.
        A DJ Request (priority) track always outranks votes.
        """
        if party.state != "live":
            return False
        for t in party.queue:
            if t["id"] == track_id or t["id"].startswith(track_id):
                voters = party.votes.setdefault(t["id"], [])
                if member not in voters:
                    voters.append(member)
                    t["votes"] = len(voters)
                    self.store.put(party)
                return True
        return False

    def resolve_track(self, party: Party,
                      track: dict[str, Any]) -> dict[str, Any] | None:
        """Resolve a queued title to a real audio file, in place.

        Uses the injected ``audio_resolver``; returns the enriched
        track dict (``audio_path``/``artist``/``duration_s``/
        ``source`` filled in) or None when it cannot be found.
        Never raises — an unresolvable track is a failure the
        party records and moves past, never a crash.
        """
        if self.audio_resolver is None:
            return None
        title = str(track.get("title") or "").strip()
        if not title:
            return None
        query = title
        if track.get("artist"):
            query = f"{track['artist']} {title}"
        found = self._safe(party, "audio.resolve",
                           lambda: self.audio_resolver(query))
        if not isinstance(found, dict) or not found.get("path"):
            return None
        track["audio_path"] = str(found["path"])
        if found.get("artist"):
            track["artist"] = str(found["artist"])
        if found.get("title"):
            track["title"] = str(found["title"])
        if found.get("duration"):
            try:
                track["duration_s"] = float(found["duration"])
            except (TypeError, ValueError):
                pass
        if found.get("source"):
            track["source"] = str(found["source"])
        return track

    def _play_track(self, party: Party, track: dict[str, Any],
                    *, radio: bool = False) -> dict[str, Any]:
        """Make ``track`` the current track: resolve + deliver.

        Resolution failure does not stop the party — the caller
        decides whether to try the next candidate.
        """
        if party.current_track:
            party.played.append(party.current_track)
        party.current_track = dict(track)
        party.playing_since = time.time()
        resolved = self.resolve_track(party, party.current_track)
        # Announce the ENRICHED track (resolver may have corrected
        # the title/artist); ``track`` is the raw request.
        cur = party.current_track
        votes = len(party.votes.get(str(track.get("id", "")), []))
        who = str(track.get("by") or "radio")
        line = (f"🎵 Now playing: **{cur.get('title')}**"
                + (f" — {cur.get('artist')}" if cur.get("artist") else "")
                + f" (requested by {who}, {votes} vote(s))"
                + (" · 📻 radio" if radio else ""))
        if resolved is None:
            if self.audio_resolver is None:
                line += ("\n⚠ no audio resolver wired — the group hears "
                         "the title, not the song.")
            else:
                line += ("\n⚠ couldn't fetch that one — the title is "
                         "all we've got for it.")
            party.failures.append(
                f"audio.resolve: {track.get('title')}")
        else:
            # resolve_track enriched party.current_track in place;
            # do NOT re-copy the raw ``track`` over it (that would
            # drop audio_path).  ``track`` here is only read for
            # display below.
            if self.deliver_audio is not None:
                # The audio lives on the ENRICHED current track, not
                # the raw request dict.
                path = str(party.current_track.get("audio_path") or "")
                caption = (f"🎵 {cur.get('title')}"
                           + (f" — {cur.get('artist')}"
                              if cur.get("artist") else ""))
                sent = self._safe(
                    party, "audio.deliver",
                    lambda: self.deliver_audio(path, caption))  # type: ignore[misc]
                if sent is False:
                    line += "\n⚠ the audio file couldn't be sent to the group."
                    party.failures.append(
                        f"audio.deliver: {cur.get('title')}")
            else:
                line += (f"\n🎧 audio ready: "
                         f"{party.current_track.get('audio_path')} "
                         "(no chat delivery wired here)")
        if party.theme:
            # Theme-fitting variants for the track now playing —
            # suggestions, never forced: the track plays as-is,
            # and the group can ask for a variant by name.
            line += self._theme_variant_line(party)
        self._say(party, line)
        self.store.put(party)
        return dict(party.current_track)

    def _theme_variant_line(self, party: Party) -> str:
        """The variant suggestion for the current track in a
        themed party ("" when the theme has no fit or the track
        has no artist to build the command from).  Each variant
        is the exact ``/play <artist> <title> <variant>``
        command for the track now playing."""
        cur = party.current_track or {}
        if not cur.get("title") or not cur.get("artist"):
            return ""
        try:
            from ..music.themes import resolve_theme, theme_variants
            from ..music.variants import get_variant
        except Exception:  # noqa: BLE001 - no variants, no line
            return ""
        if resolve_theme(party.theme) is None:
            return ""
        bits: list[str] = []
        query = f"{cur.get('artist')} {cur.get('title')}".strip()
        for key in theme_variants(party.theme)[:2]:
            variant = get_variant(key)
            if variant is None:
                continue
            bits.append(f"{variant.label} — `play {query} {key}`")
        if not bits:
            return ""
        return "\n🎛️ Fits the night: try it " + "; ".join(bits)
    def next_track(self, party: Party) -> dict[str, Any] | None:
        """Advance the queue: highest-voted track plays next.

        Unresolvable tracks are skipped honestly (up to three in
        one advance) rather than stalling the party on a title
        nobody can hear.  When the queue is empty and the party
        radio is on, the radio picks the next song instead — the
        party never goes silent while the radio is running.
        """
        if party.state != "live":
            return None
        attempts = 0
        while attempts < 3:
            ranked = party.queue_ranked()
            if not ranked:
                break
            attempts += 1
            nxt = ranked[0]
            party.queue = [t for t in party.queue if t["id"] != nxt["id"]]
            played = self._play_track(party, nxt)
            if played.get("audio_path") or self.audio_resolver is None:
                return played
            # Resolvable setup but this title fetched nothing:
            # try the next candidate rather than playing silence.
            self._say(party, f"⏭️ Skipping **{nxt.get('title')}** — "
                             "couldn't fetch it. Next up…")
            if party.current_track:
                party.played.append(party.current_track)
                party.current_track = None
            self.store.put(party)
        if party.radio_on:
            return self._radio_next(party)
        if not party.queue:
            self._say(party, "Queue's empty — /party request a track"
                             + (" or /party radio <song> to keep the "
                                "music going" if not party.radio_on else ""))
        self.store.put(party)
        return None

    def skip_track(self, party: Party, member: str = "") -> dict[str, Any] | None:
        """Skip the current track — same as advancing.

        A skip is a choice, not a failure: it is not recorded in
        ``party.failures`` (which the recap reports).  The skipped
        track still lands in ``party.played`` via ``next_track``.
        """
        if party.state != "live":
            return None
        return self.next_track(party)

    def advance_if_due(self, party: Party,
                       now: float | None = None) -> dict[str, Any] | None:
        """Auto-advance when the current track has finished.

        The chat client never reports playback finishing, so the
        party advances on the track's own duration: once
        ``playing_since + duration`` has passed, the next track
        plays.  Returns the new track, or None when nothing was
        due.  Called on every ``/party`` command while a party is
        live, so the group sees the advance the moment anyone
        looks — and the now-playing line always shows how long is
        left.  Tracks with no known duration never auto-advance;
        the group skips them by hand.
        """
        if party.state != "live" or not party.current_track:
            return None
        duration = float(party.current_track.get("duration_s") or 0.0)
        if duration <= 0 or not party.playing_since:
            return None
        now = now if now is not None else time.time()
        if now - party.playing_since >= duration + _AUTO_ADVANCE_GRACE_S:
            return self.next_track(party)
        return None

    # ── RADIO (auto-DJ inside the party) ──
    def _radio_manager(self) -> Any:
        """The shared per-chat radio manager (one station per chat)."""
        if self._radio_mgr is None:
            if self._radio_search is not None:
                self._radio_mgr = _manager_for_search(self._radio_search)
            else:
                from ..music.radio import shared_radio_manager
                self._radio_mgr = shared_radio_manager()
        return self._radio_mgr

    def _radio_station(self, party: Party) -> Any:
        """This group's station, seeded from the party's radio state.

        A themed party with no radio seed yet opens from the theme
        — the station is the party's DJ, so it starts on the
        theme's set.  The station is always (re-)themed to the
        party's theme here, so a mid-party theme change steers
        from the next pick on."""
        station = self._radio_manager().station_for(party.group_id)
        if not station.playing:
            seed = party.radio_seed or _theme_seed(party.theme)
            if seed:
                station.start(seed)
        if party.theme:
            station.set_theme(party.theme)
        return station

    def radio_start(self, party: Party, seed: str) -> dict[str, Any] | None:
        """Turn the party radio on: seed it, and play now if the
        queue is empty.  Returns the playing track (if any).

        No seed named in a themed party opens the set from the
        theme instead — the DJ opens on the night's sound, not on
        nothing."""
        if party.state != "live":
            return None
        seed = (seed or "").strip()
        if not seed:
            seed = _theme_seed(party.theme)
        if not seed:
            return None
        seed = seed[:160]
        party.radio_on = True
        party.radio_seed = seed
        party.radio_direction = "like"
        station = self._radio_manager().station_for(party.group_id)
        started = station.start(seed)
        if started is None:
            party.radio_on = False
            party.radio_seed = ""
            self._say(party, f"📻 Couldn't find “{seed}” to seed the radio.")
            self.store.put(party)
            return None
        if party.theme:
            station.set_theme(party.theme)
        theme_bit = (f" · {_theme_banner(party.theme)}"
                     if party.theme else "")
        self._say(party, f"📻 Radio on — seeded with **{started.display}**."
                         f"{theme_bit} "
                         "It keeps playing when the queue runs dry.")
        self.store.put(party)
        if not party.queue:
            return self._radio_next(party)
        return None

    def radio_stop(self, party: Party) -> bool:
        """Turn the party radio off. False = it was not on."""
        if not party.radio_on:
            return False
        party.radio_on = False
        self._radio_manager().stop(party.group_id)
        self._say(party, "📻 Radio off — the queue carries the party now.")
        self.store.put(party)
        return True

    def radio_steer(self, party: Party, direction: str) -> bool:
        """Steer the radio: ``like`` (more of the same) or
        ``different`` (discover).  False = radio is off / bad input."""
        if not party.radio_on or direction not in ("like", "different"):
            return False
        party.radio_direction = direction
        station = self._radio_manager().station_for(party.group_id)
        station.steer(direction)
        self._say(party, "📻 Radio steered: "
                         + ("more like this 🎧" if direction == "like"
                            else "something different 🔀"))
        self.store.put(party)
        return True

    def radio_status(self, party: Party) -> str:
        """One-line radio status for the group."""
        if not party.radio_on:
            return "📻 radio is off — /party radio <song> starts it"
        station = self._radio_manager().station_for(party.group_id)
        return station.now_playing_text()

    # ── THEME (mid-party steering) ──
    def set_party_theme(self, party: Party, theme: str,
                        who: str = "") -> tuple[bool, str]:
        """Change the party's theme mid-party (host only).

        The DJ steers from the NEXT song on: the shared station
        is re-themed at once, and the radio seed re-cues to the
        new theme when the radio is off.  Returns ``(ok, how)``
        where ``how`` is ``"mapped"`` / ``"unmapped"`` /
        ``"cleared"`` — an unmapped theme never forces a bad
        match; the DJ keeps playing open and says so.
        """
        if party.state == "ended":
            return False, "that party is over — its theme is history."
        if party.host and who and who != party.host:
            return False, "only the host can change the party's theme."
        name = (theme or "").strip()[:80]
        if name.lower() in ("off", "open", "clear", "none"):
            name = ""
        party.theme = name
        station = self._radio_manager().station_for(party.group_id)
        if not name:
            station.set_theme("")
            party.radio_seed = ""
            self._say(party, "🎧 Theme cleared — the DJ plays open now.")
            self.store.put(party)
            return True, "cleared"
        try:
            from ..music.themes import resolve_theme, theme_seed
            profile = resolve_theme(name)
        except Exception:  # noqa: BLE001 - no map, treat as unmapped
            profile = None
        station.set_theme(name)
        if not party.radio_on and profile is not None:
            party.radio_seed = theme_seed(profile)
        if profile is not None:
            self._say(party,
                      f"🎧 Theme changed to {_theme_banner(name)} — "
                      "the next pick follows it.")
            self.store.put(party)
            return True, "mapped"
        self._say(party,
                  f"🎧 Theme changed to “{name}” — no match in the "
                  "catalogue, so the DJ keeps playing open.")
        self.store.put(party)
        return True, "unmapped"

    def suggest_tracks(self, party: Party,
                       n: int = 5) -> list[tuple[dict[str, Any], bool]]:
        """Theme-steered suggestions for the party: ``(track,
        on_theme)`` pairs from the shared station.  The seed is
        the current track, else the radio seed, else the theme —
        so a themed party suggests from inside the theme first,
        with one off-theme option marked, never hidden.  Never
        starts playback and never touches the queue; [] when
        there is nothing to suggest from."""
        station = self._radio_manager().station_for(party.group_id)
        if party.theme:
            station.set_theme(party.theme)
        if station.playing:
            return [(t.to_dict(), on)
                    for t, on in station.suggest_next(n)]
        seed = ""
        cur = party.current_track or {}
        if cur.get("artist"):
            seed = f"{cur.get('artist') or ''} {cur.get('title') or ''}".strip()
        if not seed:
            seed = party.radio_seed or _theme_seed(party.theme)
        if not seed and cur.get("title"):
            # Last resort: the current title, even unadorned — the
            # placeholder opener ("Party opener") finds nothing and
            # suggests nothing, honestly.
            seed = str(cur.get("title"))
        if not seed:
            return []
        return [(t.to_dict(), on)
                for t, on in station.suggest_from(seed, n)]
    def _radio_next(self, party: Party, _depth: int = 0) -> dict[str, Any] | None:
        """Play the radio's next pick as the party's current track."""
        if not party.radio_on or _depth >= 3:
            return None
        station = self._radio_station(party)
        if not station.playing:
            return None
        pick = station.next_track()
        if pick is None:
            return None
        track = {"id": "trk_radio_" + new_short_id(),
                 "title": pick.title,
                 "artist": pick.artist,
                 "album": pick.album,
                 "genre": pick.genre,
                 "duration_s": float(pick.duration_s or 0),
                 "by": "📻 radio",
                 "requested_at": time.time(),
                 "votes": 0,
                 "radio": True}
        if pick.path:
            track["audio_path"] = pick.path
        played = self._play_track(party, track, radio=True)
        if not played.get("audio_path") and self.audio_resolver is not None:
            # The radio pick resolved to nothing fetchable: try one
            # more pick rather than announcing silence (depth-capped
            # in _radio_next so a dead source cannot loop forever).
            return self._radio_next(party, _depth + 1)
        return played

    # ── GAMES ──
    def play_trivia_round(self, party: Party) -> dict[str, Any] | None:
        """GAMES: one trivia round between tracks. Fail-soft by design.

        Returns the question dict (with ``round`` + ``party_id``) or None
        when no provider / no question / provider failed. A raising
        provider is recorded in ``party.failures`` and the party lives on.
        """
        if party.state != "live":
            return None
        if self.trivia_provider is None:
            return None
        question = self._safe(party, "trivia.provide",
                              lambda: self.trivia_provider(party))
        if not isinstance(question, dict) or not question.get("question"):
            return None
        party.trivia_rounds += 1
        question = dict(question)
        question["round"] = party.trivia_rounds
        question["party_id"] = party.id
        self._say(party, f"🧠 Trivia round {party.trivia_rounds}: "
                         f"{question.get('question')}\n"
                         + "\n".join(f"  {i + 1}. {opt}" for i, opt in
                                     enumerate(question.get("options") or [])))
        self.store.put(party)
        return question

    def answer_trivia(self, party: Party, member: str,
                      question: dict[str, Any], choice: int) -> dict[str, Any]:
        """Score a trivia answer. Streak bonus, achievements, economy hook.

        ``question`` is the dict returned by :meth:`play_trivia_round`.
        Never raises; a bad question just scores nothing.
        """
        out: dict[str, Any] = {"correct": False, "points": 0, "streak": 0}
        if party.state != "live":
            return out
        try:
            correct_idx = question.get("answer_index")
            if correct_idx is None or int(choice) != int(correct_idx):
                party.trivia_streaks[member] = 0
                self._say(party, f"❌ Not quite, {member}.")
                self.store.put(party)
                return out
            streak = party.trivia_streaks.get(member, 0) + 1
            party.trivia_streaks[member] = streak
            bonus = ((streak - 1) * STREAK_BONUS_PER
                     if not STREAK_BONUS_CAP else
                     min(STREAK_BONUS_CAP, (streak - 1) * STREAK_BONUS_PER))
            points = TRIVIA_POINTS + bonus
            party.trivia_scores[member] = party.trivia_scores.get(member, 0) + points
            out = {"correct": True, "points": points, "streak": streak}
            msg = f"✅ {member} +{points} pts" + (f" 🔥 {streak} streak!" if streak >= 2 else "")
            self._say(party, msg)
            self._check_achievements(party, member, streak)
            # No _activity("trivia_win") here: the economy_hook below
            # already credits this win (streak-aware points) into the
            # same shared ledger, and the earn-table's trivia_win
            # would pay it a second time (main bug: balance 20 not
            # 10). One win, one credit.
            if not party.rehearsal and self.economy_hook is not None:
                credited = self._safe(party, "economy.credit", lambda: self.economy_hook(
                    party.group_id, member, points, f"party trivia: {party.title}"))
                if credited:
                    party.economy_credited[member] = \
                        party.economy_credited.get(member, 0) + points
            self.store.put(party)
            return out
        except Exception as exc:  # noqa: BLE001 — scoring never raises
            _log.debug("answer_trivia failed: %s", exc)
            party.failures.append(f"trivia.answer: {type(exc).__name__}")
            return out

    def _check_achievements(self, party: Party, member: str, streak: int) -> None:
        """SCORE: achievements from trivia play. Pure + fail-soft."""
        def _grant(kind: str, label: str) -> None:
            if not any(a.get("member") == member and a.get("kind") == kind
                       for a in party.achievements):
                party.achievements.append(
                    {"member": member, "kind": kind, "label": label,
                     "at": time.time()})
                self._say(party, f"🏅 {member} unlocked **{label}**!")

        try:
            # Any correct answer: first one in this party earns First Win.
            _grant("first_win", "First Win")
            if streak >= 3:
                _grant("streak_3", "On Fire — 3 streak")
            if streak >= 5:
                _grant("streak_5", "Unstoppable — 5 streak")
        except Exception as exc:  # noqa: BLE001
            party.failures.append(f"achievements: {type(exc).__name__}")

    # ── WALL ──
    def post_to_wall(self, party: Party, member: str, text: str = "",
                     kind: str = "text", media_ref: str = "") -> dict[str, Any] | None:
        """WALL: a moment for the recap. ``kind``: text | photo | video | voice."""
        if party.state not in ("live", "paused"):
            return None
        if not (text or "").strip() and not media_ref:
            return None
        post = {"id": "wall_" + new_short_id(),
                "author": member, "by": member,
                "kind": kind if kind in ("text", "photo", "video", "voice") else "text",
                "text": (text or "").strip()[:1000],
                "media_ref": (media_ref or "").strip()[:300],
                "reactions": {},
                "at": time.time()}
        party.wall.append(post)
        self.store.put(party)
        return post

    def react_to_wall(self, party: Party, member: str, post_id: str,
                      emoji: str = "❤️") -> bool:
        for post in party.wall:
            if post["id"] == post_id or post["id"].startswith(post_id):
                post.setdefault("reactions", {}).setdefault(emoji, [])
                if member not in post["reactions"][emoji]:
                    post["reactions"][emoji].append(member)
                self.store.put(party)
                return True
        return False

    # ── END + NEXT DAY ──
    def end_party(self, party: Party) -> PartyRecap:
        """END: auto-recap, achievements for MVP/top voter, then close."""
        if party.state == "ended" and party.recap:
            return PartyRecap.from_dict(party.recap)
        # MVP + top voter achievements (fail-soft: best effort)
        self._safe(party, "score.mvp", lambda: self._final_achievements(party))
        recap = PartyRecap(
            party_id=party.id,
            title=party.title,
            rehearsal=party.rehearsal,
            started_at=party.started_at,
            ended_at=time.time(),
            attendees=party.attendees(),
            top_tracks=[{"title": t.get("title"), "by": t.get("by"),
                         "votes": len(party.votes.get(t.get("id", ""), []))}
                        for t in sorted(party.played + ([party.current_track]
                                        if party.current_track else []),
                                        key=lambda t: -len(party.votes.get(t.get("id", ""), [])))[:5]],
            top_players=[{"member": m, "points": pts,
                          "streak": party.trivia_streaks.get(m, 0)}
                         for m, pts in sorted(party.trivia_scores.items(),
                                              key=lambda kv: -kv[1])[:5]],
            top_wall=[{"author": w.get("author"), "text": (w.get("text") or "")[:140],
                       "kind": w.get("kind"),
                       "reactions": sum(len(v) for v in (w.get("reactions") or {}).values())}
                      for w in sorted(party.wall,
                                      key=lambda w: -sum(len(v) for v in (w.get("reactions") or {}).values()))[:5]],
            achievements=list(party.achievements),
            failures=list(party.failures),
            economy_credited=dict(party.economy_credited),
        )
        party.state = "ended"
        party.ended_at = recap.ended_at
        party.recap = recap.to_dict()
        # The night is over: the party's theme stops steering the
        # shared station, so the next radio in this chat starts
        # unthemed.  (The radio itself is left alone — ending the
        # party is not stopping the music.)
        try:
            station = self._radio_manager().station_for(party.group_id)
            if station.theme == party.theme:
                station.set_theme("")
        except Exception:  # noqa: BLE001 - recap must not fail on this
            pass
        self._say(party, format_recap(recap))
        self.store.put(party)
        return recap

    def _final_achievements(self, party: Party) -> None:
        if party.trivia_scores:
            mvp = max(party.trivia_scores.items(), key=lambda kv: kv[1])[0]
            if not any(a.get("member") == mvp and a.get("kind") == "mvp"
                       for a in party.achievements):
                party.achievements.append({"member": mvp, "kind": "mvp",
                                           "label": "Party MVP", "at": time.time()})
        if party.votes:
            voter_counts: dict[str, int] = {}
            for voters in party.votes.values():
                for v in voters:
                    voter_counts[v] = voter_counts.get(v, 0) + 1
            if voter_counts:
                top = max(voter_counts.items(), key=lambda kv: kv[1])[0]
                if not any(a.get("member") == top and a.get("kind") == "top_voter"
                           for a in party.achievements):
                    party.achievements.append(
                        {"member": top, "kind": "top_voter",
                         "label": "Top Voter — the people's DJ", "at": time.time()})

    def last_night_card(self, group_id: str, now: float | None = None) -> str:
        """NEXT DAY: the last-night card for the most recent ended party."""
        now = now if now is not None else time.time()
        ended = [p for p in self.store.load(group_id) if p.state == "ended" and p.recap]
        if not ended:
            return "No party last night — the dance floor is waiting. 🪩"
        latest = max(ended, key=lambda p: p.ended_at or 0.0)
        if now - latest.ended_at > 36 * 3600:
            return "No party last night — the dance floor is waiting. 🪩"
        return format_last_night_card(PartyRecap.from_dict(latest.recap))


# ── formatting ─────────────────────────────────────────────────────────────


def format_recap(recap: PartyRecap) -> str:
    """The END message: top tracks, top players, top wall moments."""
    lines = [f"🎉 **{recap.title}** — that's a wrap!"]
    if recap.rehearsal:
        lines.append("🧪 Rehearsal — scores counted, points were dry-run.")
    if recap.top_tracks:
        lines.append("\n🎵 **Top tracks:**")
        for i, t in enumerate(recap.top_tracks, 1):
            lines.append(f"  {i}. {t.get('title')} — {t.get('by')} ({t.get('votes')} votes)")
    if recap.top_players:
        lines.append("\n🧠 **Top players:**")
        medals = ["🥇", "🥈", "🥉"]
        for i, pl in enumerate(recap.top_players, 1):
            medal = medals[i - 1] if i <= 3 else f"{i}."
            lines.append(f"  {medal} {pl.get('member')} — {pl.get('points')} pts")
    if recap.top_wall:
        lines.append("\n🧱 **Wall moments:**")
        for w in recap.top_wall:
            txt = (w.get("text") or f"[{w.get('kind')}]")[:120]
            lines.append(f"  {w.get('author')}: {txt} ({w.get('reactions')} ❤️)")
    if recap.achievements:
        lines.append("\n🏅 **Achievements:** " +
                     ", ".join(f"{a.get('member')} — {a.get('label')}"
                               for a in recap.achievements))
    if recap.attendees:
        lines.append(f"\n👥 {len(recap.attendees)} in the room.")
    # The recap is the party's loudest group surface: it renders in
    # the hype_man register (group_extras, AA-40) — greeting, emoji
    # frame, sign-off — while the recap body itself is untouched.
    from .group_extras import render_in_register

    return render_in_register("\n".join(lines), "hype_man")


def format_last_night_card(recap: PartyRecap) -> str:
    """The NEXT DAY card: one compact look back at last night."""
    when = time.strftime("%a %H:%M", time.localtime(recap.ended_at)) if recap.ended_at else ""
    lines = [f"🌅 **Last night: {recap.title}** ({when})"]
    if recap.top_players:
        top = recap.top_players[0]
        lines.append(f"🏆 MVP: {top.get('member')} — {top.get('points')} pts")
    if recap.top_tracks:
        lines.append(f"🎵 Most loved track: {recap.top_tracks[0].get('title')}")
    if recap.top_wall:
        lines.append(f"🧱 Moment of the night: {recap.top_wall[0].get('text') or '[media]'} "
                     f"— {recap.top_wall[0].get('author')}")
    lines.append(f"👥 {len(recap.attendees)} showed up. Next one soon? 🪩")
    return "\n".join(lines)


# ── chat surface: /party (AA-05) ─────────────────────────────────────────
#
# The PartyManager above (and the PartyQuick fast variant) shipped with
# no caller — this control is their production surface, following the
# community control contract (never raises, group-only, state under
# the community dir). Two production hooks are wired by default:
#
# * trivia — the group's OWN quiz mini-apps are the question bank
#   (a party round is a deterministic pick over the bank, so an
#   answer can be re-scored later without storing the question);
# * economy — trivia credits land in the ONE group economy (§36)
#   through the TokenEconomy policy facade, at the same data root
#   the runtime's economy surface uses. Rehearsal parties (the first
#   REHEARSAL_COUNT per group) stay dry-run, as the manager intends.

_PARTY_HELP = (
    "/party — group parties (DJ queue, votes, trivia, wall, recap)\n"
    "/party new <title> [| <theme>] [in 2h]   •   /party list\n"
    "/party show   •   /party rsvp yes|no|maybe   •   /party start\n"
    "/party pause   •   /party resume   •   /party end\n"
    "/party request <track title>   •   /party vote <track id>\n"
    "/party next   •   /party skip   •   /party trivia\n"
    "/party answer <number>\n"
    "/party radio <song>   •   /party radio skip|like|different|off|status\n"
    "/party themes — theme votes for the next party\n"
    "/party theme <name> — host changes the live party's theme\n"
    "/party suggest — DJ suggestions, theme first\n"
    "/party wall <text>   •   /party react <post id> <emoji>\n"
    "/party themes — theme votes for the next party\n"
    "/party lastnight\n"
    "Fast variant: /party quick new <title> · start · request · "
    "vote <n> · next · wall · end")


def _party_root(context: Any) -> Path | None:
    settings = getattr(context, "settings", None)
    root = getattr(settings, "community_dir", None)
    return Path(root) if root else None


def _economy_root(context: Any) -> Path | None:
    """Where THIS deployment's group economy lives (one purse, §36)."""
    root = _party_root(context)
    if root is not None:
        return root / "group_economy"
    settings = getattr(context, "settings", None)
    workspace = getattr(settings, "workspace_dir", None)
    if workspace:
        # The root GroupSurface itself uses: <workspace>/data/social.
        return Path(workspace) / "data" / "social" / "group_economy"
    return None


def party_economy_hook(context: Any = None):
    """The production economy hook for PartyManager / PartyQuick.

    Credits through :func:`persistent_token_economy` so party points
    are group-economy coins — same ledger, same caps, no parallel
    balance. Returns False (no credit) on any failure; the managers
    treat the hook as best-effort by design.
    """
    root = _economy_root(context)

    def hook(group_id: str, member: str, amount: int, reason: str) -> bool:
        try:
            from .token_economy import persistent_token_economy

            economy = persistent_token_economy(group_id, data_dir=root)
            return economy.earn(member, int(amount), "party",
                                reason=reason) is not None
        except Exception as exc:  # best-effort by the manager's design
            _log.warning("party economy hook failed: %s", exc)
            return False

    return hook


def party_activity_hook(context: Any = None):
    """The GroupEconomy activity hook for PartyManager.

    Records the earn-table activity (event_host, event_attend,
    trivia_win) so the sparks faucet actually pays for party life —
    the earn table's event rows were unwired before this. Best-effort
    like the token hook: a failure returns False and the party runs on.
    """
    root = _economy_root(context)

    def hook(group_id: str, member: str, kind: str) -> bool:
        try:
            from .group_economy import GroupEconomy

            economy = GroupEconomy(
                data_dir=root) if root else GroupEconomy()
            return economy.record_activity(group_id, member,
                                           kind) is not None
        except Exception as exc:  # noqa: BLE001 - best-effort by design
            _log.warning("party activity hook failed: %s", exc)
            return False

    return hook


def live_party(context: Any = None,
               group_id: str = "") -> tuple[Any, Any]:
    """The live party in a group, with its manager.

    Returns (manager, party) — either may be None. The DJ-request
    fulfilment (group shop) uses this to queue a bought track into
    the party that is actually playing.
    """
    try:
        mgr = _party_manager(context)
        return mgr, _active_party(mgr.store, group_id)
    except Exception:  # noqa: BLE001 - no party, no crash
        return None, None
def default_party_audio_resolver(context: Any = None):
    """The production audio resolver for PartyManager.

    Unified music search finds the track; the music downloader
    fetches it to a local file.  Returns ``{path, title, artist,
    duration, source}`` or None when the song cannot be found or
    fetched.  Never raises — a failed lookup is a missing song,
    not an exception in the chat layer.
    """

    def resolve(query: str) -> dict[str, Any] | None:
        try:
            from ..music.download import MusicDownloader
            from ..music.search import UnifiedSearch, default_sources

            found = UnifiedSearch(default_sources(context)).search(
                query, limit=5)
            if not found.tracks:
                return None
            track = found.tracks[0]
            out = MusicDownloader(context=context).download_track(track)
            if not out.ok or not out.path:
                return None
            return {"path": out.path, "title": track.title,
                    "artist": track.artist,
                    "duration": float(track.duration_s or 0),
                    "source": track.source}
        except Exception as exc:  # noqa: BLE001 — resolver never raises
            _log.debug("party audio resolve failed for %r: %s", query, exc)
            return None

    return resolve


def _deezer_fetch(url: str) -> str:
    """One keyless Deezer GET, returning text ("" on failure)."""
    import urllib.request

    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": "Devon/party-radio"})
        with urllib.request.urlopen(req, timeout=15.0) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except Exception as exc:  # noqa: BLE001 - network is hostile
        _log.debug("party radio fetch failed for %s: %s", url[:80], exc)
        return ""


def default_party_radio_pick(seed: str, played_titles: Any = None, *,
                             fetcher: Any = None) -> dict[str, Any] | None:
    """The party radio's next pick: Deezer artist radio, keyless.

    ``seed`` is a song or an artist; the artist is found by search,
    then ``/artist/<id>/radio`` returns the station's tracks and
    the first one not already played wins.  Returns
    ``{title, artist, duration}`` or None when nothing fetchable
    turns up.  Never raises.
    """
    fetch = fetcher or _deezer_fetch
    played = {str(t or "").strip().lower()
              for t in (played_titles or set())}
    try:
        import urllib.parse

        payload = json.loads(fetch(
            "https://api.deezer.com/search/artist?q="
            + urllib.parse.quote_plus(seed)) or "{}")
        artists = (payload or {}).get("data") or []
        if not artists or not isinstance(artists[0], dict):
            return None
        artist_id = str(artists[0].get("id") or "")
        if not artist_id:
            return None
        name = str(artists[0].get("name") or seed)
        payload = json.loads(fetch(
            f"https://api.deezer.com/artist/{artist_id}/radio"
            ) or "{}")
        for row in (payload or {}).get("data") or []:
            if not isinstance(row, dict):
                continue
            title = str(row.get("title") or "").strip()
            if not title or title.lower() in played:
                continue
            try:
                duration = float(row.get("duration") or 0)
            except (TypeError, ValueError):
                duration = 0.0
            return {"title": title, "artist": name,
                    "duration": duration}
        return None
    except Exception as exc:  # noqa: BLE001 - radio never raises
        _log.debug("party radio pick failed for %r: %s", seed, exc)
        return None


def dj_request_purchase_check(group_id: str, *,
                              store: PartyStore | None = None) -> tuple[bool, str]:
    """Refusal-before-spending for a DJ Request purchase.

    (True, "") when a party is live in the group — the token the
    purchase banks will be spendable.  (False, reason) when no
    party is live: the shop must refuse WITHOUT charging (the
    caller checks this before ``buy_status``).  A token banked by
    an earlier purchase survives a party ending, so a purchase
    made while a party is live is never lost when that party ends
    — there is nothing to refund; the token waits for the next one.
    """
    mgr_store = store or PartyStore()
    live = mgr_store.live(group_id)
    if live is None:
        return False, ("no party is live in this group right now — "
                       "a DJ Request only means something at a party. "
                       "Start one with /party new, then buy it.")
    return True, ""


def grant_dj_request_token(group_id: str, member: str, *,
                           store: PartyStore | None = None) -> int:
    """Bank one DJ Request token for ``member`` in ``group_id``.

    The shop calls this AFTER a successful ``buy_status`` for
    ``dj_request``; the token is what the member's next
    ``/party request`` spends to jump the queue.  Returns the
    member's token balance.
    """
    return (store or PartyStore()).grant_dj_token(group_id, member)
def _quiz_bank(context: Any, group_id: str) -> list[dict[str, Any]]:
    """The group's quiz mini-apps as a trivia bank (options + answer)."""
    try:
        from .miniapps import MiniAppStore

        root = _party_root(context)
        store = MiniAppStore(data_dir=root) if root else MiniAppStore()
        bank: list[dict[str, Any]] = []
        for app in store.load(group_id):
            if app.kind != "quiz":
                continue
            options = [str(o) for o in (app.state.get("options") or [])]
            correct = app.state.get("correct")
            if (len(options) >= 2 and isinstance(correct, int)
                    and 0 <= correct < len(options)):
                bank.append({"question": app.title, "options": options,
                             "answer_index": correct})
        return bank
    except Exception as exc:  # trivia is an enhancement, never a gate
        _log.debug("party quiz bank unavailable: %s", exc)
        return []


def _quiz_question(bank: list[dict[str, Any]], party_id: str,
                   round_no: int) -> dict[str, Any] | None:
    """Deterministic pick: the same (party, round) always re-derives
    the same question, so /party answer needs no stored question."""
    if not bank or round_no < 1:
        return None
    digest = hashlib.sha256(f"{party_id}:{round_no}".encode()).hexdigest()
    return bank[int(digest[:8], 16) % len(bank)]


def _party_manager(context: Any,
                   deliver_audio: Callable[[str, str], bool] | None = None,
                   chat: Any = None, store: Any = None,
                   radio_search: Callable[[str, int], Any] | None = None,
                   audio_resolver: Callable[[str], dict[str, Any] | None] | None = None,
                   ) -> PartyManager:
    root = _party_root(context)
    store = store or (PartyStore(root / "parties") if root else PartyStore())
    events = EventStore(root / "events") if root else EventStore()

    def trivia(party: Party) -> dict[str, Any] | None:
        bank = _quiz_bank(context, party.group_id)
        return _quiz_question(bank, party.id, party.trivia_rounds + 1)

    if deliver_audio is None and chat is not None:
        # Self-wire delivery from the live gateway the runtime
        # binds into context.extras["gateway"] — no runtime edit
        # needed for the group to actually hear the audio.
        deliver_audio = _gateway_deliver_audio(context, chat)

    return PartyManager(store=store, event_store=events,
                        trivia_provider=trivia,
                        economy_hook=party_economy_hook(context),
                        activity_hook=party_activity_hook(context),
                        audio_resolver=(audio_resolver
                                        if audio_resolver is not None
                                        else default_party_audio_resolver(context)),
                        deliver_audio=deliver_audio,
                        radio_search=radio_search)


def _gateway_deliver_audio(context: Any, chat: Any,
                           ) -> Callable[[str, str], bool] | None:
    """``(path, caption) -> bool`` sending an audio file to ``chat``
    through the live gateway, or None when there is no gateway
    (CLI contexts): the party then records the file path and says
    so honestly instead of claiming a send.  Never raises."""
    gateway = None
    try:
        extras = getattr(context, "extras", None)
        if isinstance(extras, dict):
            gateway = extras.get("gateway")
    except Exception:  # noqa: BLE001 - best-effort resolution
        gateway = None
    if gateway is None:
        gateway = getattr(context, "gateway", None)
    if gateway is None or chat is None:
        return None
    platform = str(getattr(chat, "platform", "") or "")
    chat_id = str(getattr(chat, "chat_id", "") or "")
    if not platform or not chat_id:
        return None
    target = f"{platform}:{chat_id}"

    def deliver(path: str, caption: str) -> bool:
        try:
            res = gateway.send_file(platform, target, path,
                                    caption=caption[:1024], kind="audio")
        except Exception as exc:  # noqa: BLE001 - a failed send is False
            _log.debug("party audio send failed: %s", exc)
            return False
        if res is not None and getattr(res, "ok", True) is False:
            return False
        return True

    return deliver
def party_buttons(party: Party) -> list:
    """Inline buttons for a party now-playing message.

    Every button names the exact thing it does, on the thing
    displayed: Skip advances this party's current track, Queue
    shows this party's queue, Request opens a track request, and
    the radio row only appears when the radio state it controls
    is real.
    """
    rows = [[("⏭ Skip", "party skip"), ("🎶 Queue", "party show"),
             ("🧠 Trivia", "party trivia")]]
    if party.radio_on:
        rows.append([("🔀 Different", "party radio different"),
                     ("⏹ Stop radio", "party radio off")])
    else:
        rows.append([("📻 Radio status", "party radio status")])
    cur = party.current_track or {}
    if party.theme and cur.get("title") and cur.get("artist"):
        try:
            from ..music.themes import theme_variants
            from ..music.variants import get_variant

            row = []
            query = f"{cur.get('artist')} {cur.get('title')}".strip()
            for key in theme_variants(party.theme)[:2]:
                variant = get_variant(key)
                if variant is None:
                    continue
                row.append((f"🎛️ {variant.label}",
                            f"play {query} {key}"))
            if row:
                rows.append(row)
        except Exception:  # noqa: BLE001 - buttons never eat a message
            pass
    return rows


def _active_party(store: PartyStore, group_id: str) -> Party | None:
    live = store.live(group_id)
    if live is not None:
        return live
    open_parties = [p for p in store.load(group_id) if p.state != "ended"]
    return open_parties[-1] if open_parties else None


def _drain(store: PartyStore, party: Party) -> list[str]:
    lines = [str(m) for m in party.outbox]
    if party.outbox:
        party.outbox = []
        store.put(party)
    return lines


def _render_party(party: Party,
                  theme_votes: list[dict[str, Any]] | None = None) -> str:
    lines = [f"🎉 **{party.title}** — {party.state}"
             + (" (rehearsal)" if party.rehearsal else ""),
             f"Host: {party.host}"
             + (f" · {_theme_banner(party.theme)}" if party.theme else "")]
    if theme_votes:
        top = " · ".join(f"{v['name']} ({v['weight']})"
                         for v in theme_votes[:3])
        lines.append(f"🗳️ Next-party theme votes: {top}")
    if party.current_track:
        now = f"🎵 Now: {party.current_track.get('title')}"
        if party.current_track.get("artist"):
            now += f" — {party.current_track['artist']}"
        duration = float(party.current_track.get("duration_s") or 0.0)
        if duration > 0 and party.playing_since:
            left = max(0.0, duration - (time.time() - party.playing_since))
            mins, secs = int(left // 60), int(left % 60)
            now += f" · {mins}:{secs:02d} left"
        lines.append(now)
    if party.radio_on:
        lines.append(f"📻 Radio on (seed: {party.radio_seed or '—'} · "
                     f"{party.radio_direction}) — it plays when the "
                     "queue runs dry."
                     + (f" Theme: {_theme_banner(party.theme)}"
                        if party.theme else ""))
    ranked = party.queue_ranked()
    if ranked:
        queue_head = "Queue:"
        if party.theme:
            queue_head = f"Queue: {_theme_banner(party.theme)} night"
        lines.append(queue_head)
        for track in ranked[:6]:
            votes = len(party.votes.get(track["id"], []))
            prio = " ⚡ DJ Request" if track.get("priority") else ""
            lines.append(f"• {track.get('title')} — {votes} vote(s)"
                         f"{prio} · `{track['id']}`")
    if party.trivia_scores:
        top = sorted(party.trivia_scores.items(), key=lambda kv: -kv[1])[:5]
        lines.append("🏆 Trivia: " + ", ".join(f"{m} {s}" for m, s in top))
    lines.append(f"🧱 Wall: {len(party.wall)} post(s) · `{party.id}`")
    return "\n".join(lines)


def control_party(tail: str = "", context: Any = None, chat: Any = None,
                  sender_id: str = "", sender: str = "",
                  deliver_audio: Callable[[str, str], bool] | None = None,
                  radio_search: Callable[[str, int], Any] | None = None,
                  audio_resolver: Callable[[str], dict[str, Any] | None] | None = None,
                  ) -> Any:
    """`/party …` — the community party surface. Never raises.

    ``deliver_audio`` (``(path, caption) -> bool``) is wired by
    the caller when it has a sender; otherwise the manager
    resolves the live gateway from the context itself, so the
    group hears the audio either way.  Without any gateway the
    party still runs, but tracks are title-only — the group is
    told so, never left guessing.
    """
    if chat is None or getattr(chat, "kind", "dm") != "group":
        return "Parties live in group chats — run /party in a group. 🎉"
    try:
        # Auto-advance first: a track whose duration has passed
        # advances before this command is answered, so the group
        # sees the new song in the same reply.  The advance's own
        # lines prepend the command's answer (on a buttoned reply,
        # they prepend its text — the buttons stay the command's).
        due_lines: list[str] = []
        try:
            from .miniapps import _group_key

            manager = _party_manager(context, deliver_audio=deliver_audio,
                                     chat=chat,
                                     radio_search=radio_search,
                                     audio_resolver=audio_resolver)
            party = _active_party(manager.store, _group_key(chat))
            if party is not None and manager.advance_if_due(party):
                due_lines = _drain(manager.store, party)
        except Exception as exc:  # noqa: BLE001 — advance is best-effort
            _log.debug("party auto-advance failed: %s", exc)
        result = _control_party((tail or "").strip(), context, chat,
                                sender_id, sender,
                                deliver_audio=deliver_audio,
                                radio_search=radio_search,
                                audio_resolver=audio_resolver)
        if not due_lines:
            return result
        prefix = "\n".join(due_lines)
        if isinstance(result, str):
            return prefix + "\n" + result
        if hasattr(result, "text"):
            result.text = prefix + "\n" + str(result.text)
            return result
        return prefix + "\n" + str(result)
    except Exception as exc:  # the surface never raises into chat
        _log.warning("party control failed: %s", exc)
        return "The party hit a snag — try again."


def _control_party(tail: str, context: Any, chat: Any,
                   sender_id: str, sender: str,
                   deliver_audio: Callable[[str, str], bool] | None = None,
                   radio_search: Callable[[str, int], Any] | None = None,
                   audio_resolver: Callable[[str], dict[str, Any] | None] | None = None,
                   ) -> Any:
    from ..social.chat.tgbot_buttons import actionable
    from .miniapps import _group_key

    group_id = _group_key(chat)
    who = sender_id or sender or "anon"
    words = tail.split()
    sub = words[0].lower() if words else "help"
    rest = words[1:]

    if sub in ("help", ""):
        return _PARTY_HELP
    if sub == "quick":
        return _control_party_quick(" ".join(rest), context, group_id, who)

    manager = _party_manager(context, deliver_audio=deliver_audio, chat=chat,
                             radio_search=radio_search,
                             audio_resolver=audio_resolver)
    store = manager.store

    def _now_playing_reply(party: Party, lines: list[str]) -> Any:
        """A now-playing answer with the party's own buttons."""
        text = "\n".join(lines) or "🎵"
        return actionable(text, party_buttons(party))

    if sub == "new":
        body = " ".join(rest)
        delay = 3600.0
        match = re.search(r"\bin\s+(\d+)\s*(h|m)\s*$", body, re.IGNORECASE)
        if match:
            delay = int(match.group(1)) * (3600 if match.group(2).lower() == "h" else 60)
            body = body[:match.start()].strip()
        title, _, theme = body.partition("|")
        title = title.strip()
        if not title:
            return "Name the party: /party new <title> [| <theme>] [in 2h]"
        theme = theme.strip()
        won_note = ""
        if not theme:
            # No theme named: the ballot picks this party's theme
            # and the votes are spent on this one party only.
            # (Ported from feat/games-economy, 2026-12-11.)
            won = manager.take_winning_theme(group_id)
            if won:
                theme = won
                won_note = (f"🗳️ Theme vote winner: **{won}** — "
                            "the votes picked this party's theme.")
        party = manager.create_party(group_id, title, time.time() + delay,
                                     who, theme=theme)
        if party is None:
            return "Couldn't create that party — try a different title."
        lines = _drain(store, party)
        if won_note:
            lines.append(won_note)
        return "\n".join(lines) or f"🎉 **{title}** is on the calendar."

    if sub == "themes":
        # The ballot for the NEXT party — needs no live party.
        # (Ported from feat/games-economy, 2026-12-11.)
        standings = manager.theme_standings(group_id)
        if not standings:
            return ("no theme votes yet — /gshop buy "
                    "party_theme_vote <theme> casts a double vote "
                    "for the next party.")
        lines = ["🗳️ Theme votes for the next party:"]
        for entry in standings:
            lines.append(
                f"• **{entry['name']}** — {entry['weight']} vote(s) "
                f"· {len(entry['voters'])} voter(s)")
        lines.append(
            f"Leader: **{standings[0]['name']}** — applied when the "
            "next party is created without a theme of its own. "
            "Vote: /gshop buy party_theme_vote <theme>.")
        return "\n".join(lines)

    if sub == "list":
        parties = store.load(group_id)
        if not parties:
            return "No parties here yet — /party new <title> starts one."
        lines = ["🎉 Parties in this group:"]
        for party in parties[-8:]:
            lines.append(f"• {party.title} — {party.state} · `{party.id}`")
        return "\n".join(lines)

    if sub == "lastnight":
        return manager.last_night_card(group_id)

    party = _active_party(store, group_id)
    if party is None:
        return "No party running here — /party new <title> starts one."

    if sub == "show":
        return _now_playing_reply(
            party, [_render_party(party, manager.theme_standings(group_id))])
    if sub == "rsvp":
        choice = rest[0].lower() if rest else ""
        if choice not in ("yes", "no", "maybe"):
            return "RSVP with: /party rsvp yes|no|maybe"
        result = manager.rsvp(party, who, choice)
        lines = _drain(store, party)
        return "\n".join(lines + ([result] if result else [])) or \
            f"RSVP noted: {choice}."
    if sub == "start":
        if not manager.start_party(party):
            return f"Can't start from '{party.state}' — see /party show."
        return _now_playing_reply(party, _drain(store, party))
    if sub == "pause":
        if not manager.pause_party(party):
            return "Only a live party can pause."
        return "\n".join(_drain(store, party))
    if sub == "resume":
        if not manager.resume_party(party):
            return "Only a paused party can resume."
        return "\n".join(_drain(store, party))
    if sub == "request":
        title = " ".join(rest).strip()
        if not title:
            return "Request what? /party request <track title>"
        track = manager.request_track(party, who, title)
        lines = _drain(store, party)
        if track is None:
            return "\n".join(lines) or "Requests open when the party is live."
        prio = " ⚡ jumps the queue (DJ Request)" \
            if track.get("priority") else ""
        return (f"🎶 Queued **{track['title']}**{prio} — vote with "
                f"/party vote {track['id']}")
    if sub == "vote":
        if not rest:
            return "Vote with: /party vote <track id> (ids in /party show)"
        if not manager.vote_track(party, who, rest[0]):
            return "No such queued track here — /party show lists them."
        return "🗳️ Vote counted."
    if sub in ("next", "skip"):
        track = manager.skip_track(party, who) if sub == "skip" \
            else manager.next_track(party)
        lines = _drain(store, party)
        if track is None:
            return "\n".join(lines) or "Queue's empty — /party request a track."
        return _now_playing_reply(party, lines)
    if sub == "radio":
        verb = (rest[0].lower() if rest else "")
        if verb in ("off", "stop"):
            if not manager.radio_stop(party):
                return "📻 Radio is already off."
            return "\n".join(_drain(store, party))
        if verb in ("like", "more"):
            if not manager.radio_steer(party, "like"):
                return "📻 Radio is off — /party radio <song> starts it."
            return "\n".join(_drain(store, party))
        if verb in ("different", "other", "surprise"):
            if not manager.radio_steer(party, "different"):
                return "📻 Radio is off — /party radio <song> starts it."
            return "\n".join(_drain(store, party))
        if verb == "skip":
            if not party.radio_on:
                return "📻 Radio is off — /party radio <song> starts it."
            track = manager.skip_track(party, who)
            lines = _drain(store, party)
            if track is None:
                return "\n".join(lines) or "Nothing to skip to."
            return _now_playing_reply(party, lines)
        if verb == "status":
            return manager.radio_status(party)
        if not verb and not party.theme:
            # Bare /party radio with no theme to open from: status.
            return manager.radio_status(party)
        seed = " ".join(rest).strip()
        track = manager.radio_start(party, seed)
        lines = _drain(store, party)
        if track is None and not party.radio_on:
            return "\n".join(lines) or f"📻 Couldn't find “{seed}”."
        if track is not None:
            return _now_playing_reply(party, lines)
        return "\n".join(lines) or manager.radio_status(party)
    if sub == "theme":
        name = " ".join(rest).strip()
        if not name:
            if party.theme:
                note = ("" if _theme_mapped(party.theme) else
                        " — no catalogue match, so the DJ plays "
                        "open until the host names a theme it "
                        "knows (afrobeats, throwback, chill…)")
                return (f"Tonight's theme: {_theme_banner(party.theme)}"
                        f"{note} — host changes it with "
                        "/party theme <name> "
                        "(or /party theme off to play open).")
            return ("No theme tonight — the DJ plays open. Host sets one "
                    "with /party theme <name>.")
        ok, how = manager.set_party_theme(party, name, who)
        lines = _drain(store, party)
        if not ok:
            return "\n".join(lines) or how
        return "\n".join(lines) or f"Theme: {party.theme or 'open'}."
    if sub == "suggest":
        picks = manager.suggest_tracks(party)
        if not picks:
            return ("Nothing to suggest from yet — request a track or "
                    "start the radio, then ask again.")
        lines = ["🎧 DJ suggests:"]
        for track, on_theme in picks:
            title = str(track.get("title") or "")
            artist = str(track.get("artist") or "")
            shown = f"{title} — {artist}" if artist else title
            mark = "" if on_theme else " (off-theme)"
            lines.append(f"• {shown}{mark}")
        if party.theme:
            if _theme_mapped(party.theme):
                lines.append(
                    f"Theme first: {_theme_banner(party.theme)} — "
                    "off-theme picks are marked, never hidden.")
            else:
                # Honest fallback: no catalogue match means these
                # suggestions play open — never claim a theme
                # steer that isn't happening.
                lines.append(
                    f"Theme “{party.theme}” has no catalogue "
                    "match, so these play open — /party theme "
                    "<name> steers them.")
        return "\n".join(lines)
    if sub == "trivia":
        question = manager.play_trivia_round(party)
        lines = _drain(store, party)
        if question is None:
            return ("No trivia bank here yet — party trivia draws on this "
                    "group's quiz mini-apps (/miniapp new quiz …).")
        return "\n".join(lines)
    if sub == "answer":
        if not rest or not rest[0].isdigit():
            return "Answer with: /party answer <number>"
        bank = _quiz_bank(context, group_id)
        question = _quiz_question(bank, party.id, party.trivia_rounds)
        if question is None:
            return "No trivia round is open — /party trivia starts one."
        result = manager.answer_trivia(party, who, question,
                                       int(rest[0]) - 1)
        lines = _drain(store, party)
        return "\n".join(lines) or ("✅ Correct!" if result.get("correct")
                                    else "❌ Not that one.")
    if sub == "wall":
        text = " ".join(rest).strip()
        if not text:
            return "Post with: /party wall <text>"
        post = manager.post_to_wall(party, who, text)
        if post is None:
            return "The wall opens when the party is live or paused."
        return f"🧱 Posted to the wall · `{post['id']}`"
    if sub == "react":
        if len(rest) < 2:
            return "React with: /party react <post id> <emoji>"
        if not manager.react_to_wall(party, who, rest[0], rest[1]):
            return "No wall post with that id here."
        return "❤️ Reaction added."
    if sub == "end":
        recap = manager.end_party(party)
        lines = _drain(store, party)
        return "\n".join(lines) or format_recap(recap)
    return _PARTY_HELP


def _control_party_quick(tail: str, context: Any, group_id: str,
                         who: str) -> str:
    """`/party quick …` — the PartyQuick fast variant, same surface."""
    from .parties_quick import PartyQuick, QuickPartyStore

    root = _party_root(context)
    store = QuickPartyStore(root / "parties_quick") if root else QuickPartyStore()
    outbox: list[str] = []
    cell: dict[str, Any] = {}

    def trivia() -> dict[str, Any] | None:
        party = cell.get("party")
        if party is None:
            return None
        bank = _quiz_bank(context, group_id)
        question = _quiz_question(bank, party.party_id,
                                  party.trivia_rounds + 1)
        if question is None:
            return None
        return {"q": question["question"], "options": question["options"]}

    quick = PartyQuick(trivia_provider=trivia,
                       economy_hook=party_economy_hook(context),
                       say=outbox.append)
    words = tail.split()
    sub = words[0].lower() if words else "help"
    rest = words[1:]

    if sub in ("help", ""):
        return ("Quick party: /party quick new <title> · start · "
                "request <track> · vote <number> · next · trivia · "
                "answer <number> · wall <text> · end")

    if sub == "new":
        title = " ".join(rest).strip()
        if not title:
            return "Name it: /party quick new <title>"
        rehearsal = len(store.load(group_id)) < REHEARSAL_COUNT
        party = quick.create(group_id, title, who, mixes=[],
                             rehearsal=rehearsal)
        # PartyQuick numbers parties per manager instance; the store
        # is the durable namespace, so the persisting caller allocates
        # a collision-free id (two chats must never overwrite parties).
        party.party_id = "qp-" + new_short_id()
        store.put(party)
        note = " (rehearsal — economy dry-run)" if rehearsal else ""
        return (f"⚡ Quick party **{title}** created{note} — "
                f"/party quick start when ready.")

    party = store.live(group_id)
    if party is None:
        return "No quick party here — /party quick new <title> starts one."
    cell["party"] = party

    if sub == "start":
        if not quick.start(party):
            return "That quick party can't start now."
        store.put(party)
        return f"⚡ **{party.title}** is LIVE — request tracks!"
    if sub == "request":
        title = " ".join(rest).strip()
        track = quick.request_track(party, who, title) if title else None
        if track is None:
            return "Requests open when the quick party is live."
        store.put(party)
        return (f"🎶 Queued **{title}** — it's #{len(party.queue)}; "
                f"vote with /party quick vote {len(party.queue)}")
    if sub == "vote":
        if not rest or not rest[0].isdigit():
            return "Vote with: /party quick vote <number> (queue order)"
        if not quick.vote_track(party, who, int(rest[0]) - 1):
            return "No track at that queue position."
        store.put(party)
        return "🗳️ Vote counted."
    if sub in ("next", "skip"):
        track = quick.next_track(party)
        if track is None:
            return "Queue's empty — /party quick request a track."
        store.put(party)
        lines = [f"🎵 Now playing: **{track['title']}**"]
        lines.extend(outbox)  # an auto trivia round announces itself here
        return "\n".join(lines)
    if sub == "trivia":
        question = quick.play_trivia_round(party)
        if question is None:
            return ("No trivia bank here yet — quick-party trivia draws on "
                    "this group's quiz mini-apps (/miniapp new quiz …).")
        store.put(party)
        opts = "\n".join(f"{i}. {o}" for i, o in
                         enumerate(question["options"], 1))
        return f"🧠 Round {question['round']}: {question['question']}\n{opts}"
    if sub == "answer":
        if not rest or not rest[0].isdigit():
            return "Answer with: /party quick answer <number>"
        bank = _quiz_bank(context, group_id)
        question = _quiz_question(bank, party.party_id, party.trivia_rounds)
        if question is None:
            return "No trivia round is open — /party quick trivia starts one."
        picked = int(rest[0]) - 1
        options = question["options"]
        answer_text = options[picked] if 0 <= picked < len(options) else ""
        correct_text = options[question["answer_index"]]
        result = quick.answer_trivia(party, who, answer_text, correct_text)
        store.put(party)
        if not result.get("ok"):
            return "The quick party isn't live."
        return ("✅ Correct! +10" if result.get("correct")
                else f"❌ It was: {correct_text}")
    if sub == "wall":
        text = " ".join(rest).strip()
        if not text:
            return "Post with: /party quick wall <text>"
        quick.post_to_wall(party, who, text)
        store.put(party)
        return "🧱 Posted to the wall."
    if sub == "end":
        recap = quick.end(party)
        store.put(party)
        lines = [f"⚡ **{recap.title}** — that's a wrap."]
        if recap.top_players:
            lines.append("🏆 Top players: " + ", ".join(
                f"{p['member']} {p['score']}" for p in recap.top_players))
        if recap.trivia_rounds:
            lines.append(f"🧠 {recap.trivia_rounds} trivia round(s) played.")
        if recap.economy_dry_run:
            lines.append("Rehearsal party — economy was dry-run.")
        return "\n".join(lines)
    return "Quick party: /party quick new <title> · start · request · end"
