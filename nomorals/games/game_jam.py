"""Invented game jam: the group invents, votes, play-tests, promotes.

The census left the jam open: invented games already exist
(``invent.py`` — an LLM-designed ``InventedGame`` that plays like a
first-class engine game) but there was no ritual around them. A jam
is that ritual, one per group at a time:

    submissions → voting → play-test → closed (+ promotion)

* **Submissions** — any member submits a game design (the same
  schema ``invent.validate_design`` checks: name, title, blurb,
  player counts, setup, turn, win). A bad design is refused with
  its problems named, never silently dropped.
* **Voting** — one vote per member (a re-vote replaces the old one),
  never for your own entry.
* **Play-test** — entries are registered on the engine in-memory
  (``register_entries``) so the group can actually *play* them with
  ``/game <name>`` during the phase; each play-test is a 1–5 star
  rating plus a note. Entries are NOT written to the invented
  catalogue yet — an unvoted draft must not pollute ``/game list``.
* **Promotion** — the winner (most votes, tie-broken by average
  play-test stars, then earliest submission) is saved into the
  invented catalogue with ``promoted: true`` via ``invent.save_design``,
  so it becomes a permanent engine game on the next boot *and* stays
  registered live; the author banks the jam prize in coins through
  the player store. The jam record keeps its ``promoted`` list, so
  a promoted game is never a dead list entry — it is a real game.

Persistence is JSON per group (``JamStore``, modelled on
``SeasonStore``). No hard caps: the prize and the votes-per-member
are configurable; the default prize is 500 coins.
"""

from __future__ import annotations

import json
import random
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..core.logging_setup import get_logger
from .invent import InventedGame, save_design, validate_design
from .store_home import (
    env_override as _env_override,
)
from .store_home import (
    legacy_store_dir as _legacy_store_dir,
)
from .store_home import (
    resolve_store_dir as _resolve_store_dir,
)

_log = get_logger(__name__)

__all__ = [
    "GameJam", "JamStore", "jam_store", "jams_root",
    "new_jam", "load_jam", "save_jam", "active_jam",
    "JAM_PRIZE_COINS",
]

#: Default jam prize for the winning author (coins).
JAM_PRIZE_COINS = 500

#: Jam phases, in order.
JAM_PHASES = ("submissions", "voting", "playtest", "closed")


def _jams_default_root() -> Path:
    """The module default: ``$NM_GAME_JAMS_DIR``, else a per-process
    temp dir under pytest, else ``$NM_HOME/games/game_jams`` — see
    ``nomorals/games/store_home.py``. Never the repo tree
    (slice 56)."""
    return _resolve_store_dir("NM_GAME_JAMS_DIR", "game_jams")


def _legacy_jams_root() -> Path:
    """The pre-slice-56 location under the repo tree. Read-only
    legacy — loads still read it, nothing is ever written there."""
    return _legacy_store_dir("game_jams")


def jams_root(context: Any = None) -> Path:
    """The jam store root: ``$NM_GAME_JAMS_DIR`` first, then the
    community dir's ``game_jams`` folder when the runtime context
    carries one, else the module default — the same resolution
    the season store uses."""
    override = _env_override("NM_GAME_JAMS_DIR")
    if override is not None:
        return override
    settings = getattr(context, "settings", None)
    root = getattr(settings, "community_dir", None)
    if root:
        return Path(root) / "game_jams"
    return _jams_default_root()


class JamStore:
    """JSON persistence for game jams, one file per group holding
    the group's jam history (latest first)."""

    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root) if root is not None else _jams_default_root()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, group_id: str) -> Path:
        safe = group_id.replace("/", "_").replace("\\", "_").strip() or "group"
        return self.root / f"{safe}.json"

    def _legacy_path(self, group_id: str) -> Path:
        safe = group_id.replace("/", "_").replace("\\", "_").strip() or "group"
        return _legacy_jams_root() / f"{safe}.json"

    def load_all(self, group_id: str) -> list[dict[str, Any]]:
        """Load a group's jams: the live store first, the legacy
        repo-tree file when the live store has no file for it yet."""
        path = self._path(group_id)
        if not path.exists():
            legacy = self._legacy_path(group_id)
            if legacy.exists():
                path = legacy
        if not path.exists():
            return []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            _log.warning("game jam: bad file %s: %s", path.name, exc)
            return []
        return list(data) if isinstance(data, list) else []

    def save_all(self, group_id: str, jams: list[dict[str, Any]]) -> None:
        path = self._path(group_id)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(jams, ensure_ascii=False, indent=1),
                       encoding="utf-8")
        tmp.replace(path)
        # First save of a legacy jam file migrates it: the live file
        # now holds the whole history, so the repo-tree copy can go.
        legacy = self._legacy_path(group_id)
        if legacy != path:
            legacy.unlink(missing_ok=True)


def jam_store(context: Any = None,
              root: Path | str | None = None) -> JamStore:
    if root is not None:
        return JamStore(root)
    return JamStore(jams_root(context))


@dataclass
class GameJam:
    """One invented-game jam for one group."""

    id: str
    group_id: str
    theme: str = ""
    status: str = "submissions"         # submissions | voting | playtest | closed
    entries: list[dict[str, Any]] = field(default_factory=list)
    votes: dict[str, str] = field(default_factory=dict)  # member key -> slug
    playtests: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    promoted: list[str] = field(default_factory=list)
    prize_coins: int = JAM_PRIZE_COINS
    created_at: float = 0.0
    closed_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "GameJam":
        return cls(
            id=str(d.get("id", "")),
            group_id=str(d.get("group_id", "")),
            theme=str(d.get("theme", "")),
            status=str(d.get("status", "submissions")),
            entries=list(d.get("entries", [])),
            votes={str(k): str(v) for k, v in (d.get("votes") or {}).items()},
            playtests={str(k): list(v)
                       for k, v in (d.get("playtests") or {}).items()},
            promoted=list(d.get("promoted", [])),
            prize_coins=int(d.get("prize_coins", JAM_PRIZE_COINS)),
            created_at=float(d.get("created_at", 0)),
            closed_at=float(d.get("closed_at", 0)))

    # -- helpers ---------------------------------------------------------
    def entry(self, slug: str) -> dict[str, Any] | None:
        for e in self.entries:
            if str(e.get("design", {}).get("name", "")) == slug:
                return e
        return None

    def vote_count(self, slug: str) -> int:
        return sum(1 for v in self.votes.values() if v == slug)

    def avg_stars(self, slug: str) -> float:
        tests = self.playtests.get(slug) or []
        if not tests:
            return 0.0
        return sum(float(t.get("stars", 0)) for t in tests) / len(tests)

    def winner(self) -> dict[str, Any] | None:
        """The winning entry: most votes, tie-broken by average
        play-test stars, then earliest submission. None when no
        entry has a vote (or no entries at all)."""
        if not self.entries or not self.votes:
            return None
        ranked = sorted(
            self.entries,
            key=lambda e: (
                -self.vote_count(str(e["design"]["name"])),
                -self.avg_stars(str(e["design"]["name"])),
                float(e.get("submitted_at", 0))))
        return ranked[0]

    # -- phase flow ------------------------------------------------------
    def submit(self, author: str, design: dict[str, Any], *,
               author_key: str = "") -> tuple[bool, str]:
        if self.status != "submissions":
            return False, f"submissions are closed — this jam is {self.status}"
        problems = validate_design(design)
        if problems:
            return False, ("that design doesn't hold up: "
                           + "; ".join(problems))
        slug = str(design.get("name", ""))
        if self.entry(slug) is not None:
            return False, f"there's already an entry called {slug!r}"
        self.entries.append({
            "design": dict(design), "author": author,
            "author_key": author_key, "submitted_at": time.time()})
        return True, (f"🎲 **{design.get('title')}** submitted to the jam "
                      f"({len(self.entries)} in)"
                      + (f" — theme: {self.theme}" if self.theme else ""))

    def start_voting(self) -> tuple[bool, str]:
        if self.status != "submissions":
            return False, f"can't open voting from {self.status}"
        if not self.entries:
            return False, "no entries yet — submit a game first"
        self.status = "voting"
        return True, (f"🗳️ voting is open — {len(self.entries)} entries, "
                      f"one vote each:\n" + "\n".join(
                          f"  • {e['design']['name']} — {e['design']['title']} "
                          f"(by {e['author']})" for e in self.entries))

    def vote(self, member_key: str, slug: str, *,
             member_name: str = "") -> tuple[bool, str]:
        if self.status != "voting":
            return False, f"voting isn't open (jam is {self.status})"
        entry = self.entry(slug)
        if entry is None:
            return False, f"no entry {slug!r} in this jam"
        if member_key and entry.get("author_key") == member_key:
            return False, "you can't vote for your own game"
        if member_name and entry.get("author") == member_name \
                and not member_key:
            return False, "you can't vote for your own game"
        previous = self.votes.get(member_key or member_name)
        self.votes[member_key or member_name] = slug
        if previous and previous != slug:
            return True, (f"🗳️ vote moved from {previous} to {slug} "
                          f"({self.vote_count(slug)} votes)")
        return True, (f"🗳️ voted for **{entry['design']['title']}** "
                      f"({self.vote_count(slug)} votes)")

    def start_playtest(self, engine: Any = None) -> tuple[bool, str]:
        if self.status != "voting":
            return False, f"can't open play-testing from {self.status}"
        if not self.entries:
            return False, "no entries to play-test"
        self.status = "playtest"
        registered = self.register_entries(engine) if engine is not None else []
        lines = ["🧪 play-testing is open — play each entry with "
                 "/game <name>, then rate it 1–5 stars:"]
        for e in self.entries:
            d = e["design"]
            mark = " ✅ live" if d["name"] in registered else ""
            lines.append(f"  • /game {d['name']} — {d['title']}{mark}")
        lines.append("rate with /game jam playtest <name> <stars> [note]")
        return True, "\n".join(lines)

    def register_entries(self, engine: Any) -> list[str]:
        """Register every entry on the engine in-memory so the group
        can play them during the play-test phase. Returns the names
        newly registered (already-registered names are skipped, not
        re-registered)."""
        registered: list[str] = []
        if engine is None:
            return registered
        games = getattr(engine, "games", {}) or {}
        for e in self.entries:
            design = e.get("design") or {}
            name = str(design.get("name", ""))
            if not name or name in games:
                continue
            try:
                engine.register(InventedGame(design))
                registered.append(name)
            except Exception as exc:  # noqa: BLE001 - one bad design can't sink the phase
                _log.warning("game jam: couldn't register %s: %s", name, exc)
        return registered

    def record_playtest(self, slug: str, player: str, stars: int, *,
                        player_key: str = "", note: str = ""
                        ) -> tuple[bool, str]:
        if self.status != "playtest":
            return False, f"play-testing isn't open (jam is {self.status})"
        if self.entry(slug) is None:
            return False, f"no entry {slug!r} in this jam"
        if not 1 <= int(stars) <= 5:
            return False, "stars must be 1–5"
        tests = self.playtests.setdefault(slug, [])
        for t in tests:
            if (player_key and t.get("player_key") == player_key) \
                    or (not player_key and t.get("player") == player):
                t["stars"] = int(stars)
                t["note"] = note
                t["at"] = time.time()
                return True, (f"🧪 {player} re-rated {slug}: "
                              f"{stars}★ (avg {self.avg_stars(slug):.1f})")
        tests.append({"player": player, "player_key": player_key,
                      "stars": int(stars), "note": note,
                      "at": time.time()})
        return True, (f"🧪 {player} rated {slug} {stars}★ "
                      f"(avg {self.avg_stars(slug):.1f} from {len(tests)})")

    def promote(self, store: Any = None, *,
                platform: str = "spine") -> tuple[bool, list[str]]:
        """Close the jam and promote the winner into the permanent
        invented catalogue. The design is saved via
        ``invent.save_design`` (so the next boot loads it as a real
        engine game) and the author banks the prize through the
        player store. A jam with no votes promotes nothing — it
        closes honestly instead of crowning a nobody."""
        if self.status == "closed":
            return False, ["this jam is already closed"]
        win = self.winner()
        self.status = "closed"
        self.closed_at = time.time()
        if win is None:
            return True, ["🏁 jam closed — no votes cast, nothing promoted."]
        design = dict(win["design"])
        slug = str(design.get("name", ""))
        design["promoted"] = True
        design["jam"] = self.id
        msgs = [f"🏆 jam winner: **{design.get('title')}** by {win['author']} "
                f"({self.vote_count(slug)} votes, "
                f"{self.avg_stars(slug):.1f}★ play-test avg)"]
        try:
            path = save_design(design)
            self.promoted.append(slug)
            msgs.append(f"🎲 promoted to the permanent catalogue "
                        f"— /game {slug} plays it now and forever "
                        f"({path.name})")
        except Exception as exc:  # noqa: BLE001 - promotion failure is reported, not hidden
            msgs.append(f"⚠️ couldn't save the winning design: {exc}")
            return True, msgs
        if store is not None and win.get("author_key"):
            try:
                # author_key is already platform:sender — split it,
                # never re-prefix it (the tournament module's
                # _player_for_key exists exactly for this).
                from .tournaments import _player_for_key
                author = _player_for_key(win["author_key"], platform)
                store.record_outcome(author, won=True, game="game_jam",
                                     coins=int(self.prize_coins))
                msgs.append(f"🪙 {win['author']} banks {self.prize_coins} "
                            f"coins for winning the jam")
            except Exception as exc:  # noqa: BLE001 - the prize never sinks the promotion
                _log.warning("game jam: prize payout failed: %s", exc)
                msgs.append("⚠️ the prize didn't land — the win still stands")
        return True, msgs

    def status_text(self) -> str:
        lines = [f"🎲 **game jam** {self.id} — {self.status}"
                 + (f" · theme: {self.theme}" if self.theme else "")]
        if not self.entries:
            lines.append("  no entries yet — submit a design with "
                         "/game jam submit <name> | <title> | <blurb> | "
                         "<min>–<max> players | <setup> | <turn> | <win>")
            return "\n".join(lines)
        for e in self.entries:
            d = e["design"]
            slug = str(d.get("name", ""))
            mark = " 🏆 promoted" if slug in self.promoted else ""
            lines.append(
                f"  • {slug} — {d.get('title')} (by {e.get('author')}) · "
                f"{self.vote_count(slug)} votes · "
                f"{self.avg_stars(slug):.1f}★"
                f" ({len(self.playtests.get(slug) or [])} play-tests){mark}")
        return "\n".join(lines)


def new_jam(group_id: str, theme: str = "", *,
            prize_coins: int = JAM_PRIZE_COINS) -> GameJam:
    return GameJam(
        id=f"jam-{int(time.time())}-{random.randint(100, 999)}",
        group_id=group_id, theme=(theme or "").strip(),
        status="submissions", prize_coins=max(0, int(prize_coins)),
        created_at=time.time())


def load_jam(store: JamStore, group_id: str,
             jam_id: str = "") -> GameJam | None:
    """The group's jam: by id, or the latest non-closed one (a
    closed jam stays in history — a new start never resumes it)."""
    jams = [GameJam.from_dict(d) for d in store.load_all(group_id)]
    if jam_id:
        for j in jams:
            if j.id == jam_id or j.id.startswith(jam_id):
                return j
        return None
    live = [j for j in jams if j.status != "closed"]
    if not live:
        return None
    return max(live, key=lambda j: j.created_at)


def save_jam(store: JamStore, jam: GameJam) -> None:
    jams = [GameJam.from_dict(d) for d in store.load_all(jam.group_id)]
    jams = [j for j in jams if j.id != jam.id] + [jam]
    jams.sort(key=lambda j: j.created_at)
    store.save_all(jam.group_id, [j.to_dict() for j in jams])


def active_jam(store: JamStore, group_id: str) -> GameJam | None:
    return load_jam(store, group_id)
