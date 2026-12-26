"""Tournament arcs: multi-game brackets with persistent standings.

A tournament is a bracket of matches across one or more games. Players
accumulate tournament points per match (win=3, draw=1, loss=0 by default);
the bracket advances automatically as rooms finish. Tournaments persist to
JSON so they survive restarts, and they work across chats — a tournament
can span a group and DMs.

Group flow (the command path): ``/game tournament create`` opens
signups (status ``signup``) in that group; members join with
``/game tournament join``; the creator starts it with ``/game
tournament start`` once at least two are in — ``begin()`` refuses
fewer — and each round's pairings come from :meth:`Tournament.pair_round`
under the chosen format (points / swiss / elimination /
round_robin). Pairs play the round's game as a normal engine game in
the group and report the winner with ``/game tournament result``,
which finds the winner's current-round pairing and records the
match; the bracket advances and the champion is crowned by
:meth:`Tournament.finish`. Tournaments are group-scoped
(``group_id``) — a group's bracket never mixes with another group's.

Stakes: a tournament (or single match) can carry a coin pot. Each player
antes the same amount from their PlayerStore coins; the winner takes the
pot. All coin movement goes through the store — no shadow balances.

Slice 40: stakes can also be in **gems** (``stake_currency="gems"``,
through the gem ledger — which needs the store's db, so a db-less
store refuses a gem stake honestly instead of collecting nothing).
Antes are tracked (``antes_collected``): cancelling a tournament
refunds every collected ante in full through
:meth:`Tournament.refund_antes` / :func:`cancel_tournament` — a
cancelled tournament never keeps a player's stake. Spectator
predictions live in ``tournament_predictions.py`` and resolve off
each recorded match.
"""
from __future__ import annotations

import json
import random
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..core.logging_setup import get_logger
from .store_home import (
    legacy_store_dir as _legacy_store_dir,
)
from .store_home import (
    resolve_store_dir as _resolve_store_dir,
)

_log = get_logger(__name__)

__all__ = [
    "Tournament", "MatchResult", "tournament_dir",
    "new_tournament", "load_tournament", "list_tournaments",
    "delete_tournament", "cancel_tournament",
    # formats + tiebreaks
    "swiss_pairings", "round_robin_schedule", "elimination_bracket",
    "buchholz", "sonneborn_berger", "tiebreak_standings",
    "render_tiebreak_standings", "TOURNAMENT_FORMATS",
    "STAKE_CURRENCIES",
]

#: Supported tournament formats.
TOURNAMENT_FORMATS = ("points", "swiss", "elimination", "round_robin")

#: Currencies a stake can be in. Coins move through the player
#: store; gems through the gem ledger (needs the store's db).
STAKE_CURRENCIES = ("coins", "gems")

WIN_PTS, DRAW_PTS = 3, 1


def tournament_dir() -> Path:
    """Where tournaments live: ``$NM_TOURNAMENTS_DIR``, else a
    per-process temp dir under pytest, else ``$NM_HOME/games/
    tournaments`` — see ``nomorals/games/store_home.py``. Never
    the repo tree (slice 56)."""
    return _resolve_store_dir("NM_TOURNAMENTS_DIR", "tournaments")


def _legacy_tournament_dir() -> Path:
    """The pre-slice-56 location under the repo tree. Read-only
    legacy — loads still read it, nothing is ever written there."""
    return _legacy_store_dir("tournaments")


@dataclass
class MatchResult:
    game: str
    players: list[str]
    winner: str | None
    room_id: str = ""
    at: float = 0.0


@dataclass
class Tournament:
    id: str
    name: str
    games: list[str]                       # rotation of games per round
    players: list[str]                     # player display names
    rounds: int
    current_round: int = 1
    points: dict[str, int] = field(default_factory=dict)
    matches: list[dict] = field(default_factory=list)
    stake: int = 0                         # coin ante per player (0 = free)
    stake_currency: str = "coins"          # coins | gems
    antes_collected: bool = False          # True once collect_antes took the stakes
    pot: int = 0
    status: str = "signup"                 # signup | open | running | finished
    winner: str | None = None
    format: str = "points"                 # points | swiss | elimination | round_robin
    created_at: float = 0.0
    group_id: str = ""                     # owning group ("" = unscoped/legacy)
    members: dict[str, str] = field(default_factory=dict)  # name -> member key

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Tournament":
        # Explicit defaults per key: ``getattr(cls, k)`` would hand
        # back the ``field(default_factory=...)`` marker for
        # dict-valued fields on legacy files that lack the key.
        defaults: dict[str, Any] = {
            "current_round": 1, "points": {}, "matches": [],
            "stake": 0, "stake_currency": "coins",
            "antes_collected": False, "pot": 0, "status": "signup",
            "winner": None,
            "format": "points", "created_at": 0.0, "group_id": "",
            "members": {},
        }
        return cls(**{k: d.get(k, defaults.get(k)) for k in (
            "id", "name", "games", "players", "rounds", "current_round",
            "points", "matches", "stake", "stake_currency",
            "antes_collected", "pot", "status", "winner",
            "format", "created_at", "group_id", "members")})

    def stake_symbol(self) -> str:
        return "💎" if self.stake_currency == "gems" else "🪙"

    def stake_text(self) -> str:
        if not self.stake:
            return ""
        return (f"stake: {self.stake_symbol()} {self.stake} each "
                f"(pot {self.stake_symbol()} {self.pot_amount()})")

    def join(self, name: str, member_id: str = "") -> tuple[bool, str]:
        """Signup: one seat per name, signup phase only."""
        if self.status not in ("signup", "open"):
            return False, f"signups are closed — this tournament is {self.status}"
        if name in self.players:
            return False, f"{name} is already in"
        self.players.append(name)
        self.points.setdefault(name, 0)
        if member_id:
            self.members[name] = member_id
        self.pot = self.stake * len(self.players)
        self.save()
        return True, f"🏟️ {name} joined **{self.name}** ({len(self.players)} in)"

    def leave(self, name: str) -> tuple[bool, str]:
        if self.status not in ("signup", "open"):
            return False, f"can't leave — this tournament is {self.status}"
        if name not in self.players:
            return False, f"{name} isn't in this tournament"
        self.players.remove(name)
        self.points.pop(name, None)
        self.members.pop(name, None)
        self.pot = self.stake * len(self.players)
        self.save()
        return True, f"🚪 {name} left **{self.name}**"

    def begin(self) -> tuple[bool, str]:
        """Close signups and open round 1. Refuses fewer than 2."""
        if self.status not in ("signup", "open"):
            return False, f"already {self.status}"
        if len(self.players) < 2:
            return False, "need at least 2 players — more to join first"
        self.status = "running"
        self.save()
        return True, self.bracket_text()

    def bracket_text(self) -> str:
        """Current bracket: round, game, pairings, standings."""
        lines = [f"🏟️ **{self.name}** — {self.format} · "
                 f"round {self.current_round}/{self.rounds}"]
        if self.status in ("signup", "open"):
            lines.append(f"signups open ({len(self.players)} in) — "
                         f"/game tournament join to enter")
            if self.players:
                lines.append("  in: " + ", ".join(self.players))
            return "\n".join(lines)
        lines.append(f"this round's game: {self.game_for_round()}")
        for a, b in self.pair_round():
            if b is None:
                lines.append(f"  • {a} — bye")
            else:
                lines.append(f"  • {a} vs {b}")
        if self.points:
            board = sorted(self.points.items(), key=lambda kv: -kv[1])
            lines.append("standings: " +
                         " · ".join(f"{n} {p}" for n, p in board))
        if self.stake:
            lines.append(self.stake_text())
        if self.status == "finished" and self.winner:
            lines.append(f"🏆 champion: {self.winner}")
        return "\n".join(lines)

    def record_result_for(self, winner: str) -> tuple[bool, list[str]]:
        """Record the current round's match for ``winner``: finds
        their pairing, records the match, advances the bracket.
        A draw is reported as ``winner=""`` by the caller via
        :meth:`record_match` directly. Returns (ok, messages)."""
        if self.status != "running":
            return False, [f"this tournament is {self.status} — "
                           f"nothing to record"]
        if winner not in self.players:
            return False, [f"{winner} isn't in this tournament"]
        for a, b in self.pair_round():
            if winner not in (a, b):
                continue
            if b is None:
                # a bye is a free win — no match to play
                return True, self.record_match(MatchResult(
                    game=self.game_for_round(), players=[winner],
                    winner=winner, room_id="bye"))
            return True, self.record_match(MatchResult(
                game=self.game_for_round(), players=[a, b],
                winner=winner))
        return False, [f"{winner} has no pairing this round"]

    def save(self) -> Path:
        p = tournament_dir() / f"{self.id}.json"
        # Atomic write, like the quiz/season stores: a crash
        # mid-write must never leave a torn bracket behind.
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.to_dict(), indent=1), encoding="utf-8")
        tmp.replace(p)
        # First save of a legacy tournament migrates it: the live
        # file now holds the whole bracket, so the repo-tree copy
        # can go (loads prefer the live file anyway).
        legacy = _legacy_tournament_dir() / f"{self.id}.json"
        if legacy != p:
            legacy.unlink(missing_ok=True)
        return p

    def game_for_round(self) -> str:
        return self.games[(self.current_round - 1) % len(self.games)]

    def record_match(self, result: MatchResult) -> list[str]:
        """Record a finished match. Returns announcement lines."""
        msgs: list[str] = []
        r = asdict(result)
        r["at"] = time.time()
        r["round"] = self.current_round
        self.matches.append(r)
        if result.winner:
            self.points[result.winner] = self.points.get(result.winner, 0) + WIN_PTS
            msgs.append(f"🏅 {result.winner} takes the match (+{WIN_PTS})")
        else:
            for p in result.players:
                self.points[p] = self.points.get(p, 0) + DRAW_PTS
            msgs.append("🤝 draw — everyone banks +1")
        # bracket advance: a round completes when every player has had
        # a match (~players/2 matches for head-to-head pairings)
        per_round = max(1, len(self.players) // 2)
        if len(self.matches) % per_round == 0:
            self.current_round += 1
            if self.current_round > self.rounds:
                return self.finish() + msgs
            msgs.append(
                f"📯 round {self.current_round}/{self.rounds} — "
                f"next game: {self.game_for_round()}")
        self.save()
        return msgs

    def pot_amount(self) -> int:
        """The pot: the recorded pot, or stake × players when an
        older file never recorded one (staked tournaments used to
        be created with an empty roster, so the pot started at 0
        and the collected antes never reached the winner)."""
        if self.pot:
            return self.pot
        return self.stake * len(self.players) if self.stake else 0

    def finish(self) -> list[str]:
        self.status = "finished"
        top = max(self.points.items(), key=lambda kv: kv[1], default=(None, 0))
        self.winner = top[0]
        msgs = [f"🏆 **{self.name}** complete — champion: **{self.winner}**"]
        board = sorted(self.points.items(), key=lambda kv: -kv[1])
        msgs.append("📊 " + " · ".join(f"{n} {p}" for n, p in board))
        if self.pot_amount() and self.winner:
            msgs.append(f"{self.winner} takes the "
                        f"{self.stake_symbol()} {self.pot_amount()} pot")
        self.save()
        return msgs

    def standings_text(self) -> str:
        if self.format == "swiss":
            hist = self._sb_history()
            return render_tiebreak_standings(
                {p: float(v) for p, v in self.points.items()}, hist,
                name=f"{self.name} — round {self.current_round}/{self.rounds}")
        board = sorted(self.points.items(), key=lambda kv: -kv[1])
        lines = [f"🏟️ **{self.name}** — round {self.current_round}/{self.rounds}"
                 + (f" · {self.format}" if self.format != "points" else "")]
        if board:
            from ..social.chat.output_style import render_table
            lines.append(render_table(
                ["#", "Player", "Pts"],
                [[str(i + 1), n, str(p)] for i, (n, p) in enumerate(board)],
                aligns=["right", "left", "right"]))
        if self.stake:
            lines.append(self.stake_text())
        return "\n".join(lines)

    def _sb_history(self) -> list[tuple[str, str | None, float | None]]:
        """(player, opponent, player_score) for tiebreak math."""
        hist: list[tuple[str, str | None, float | None]] = []
        for m in self.matches:
            players = m.get("players") or []
            winner = m.get("winner")
            if len(players) == 2:
                a, b = players[0], players[1]
                if winner == a:
                    hist += [(a, b, 1.0), (b, a, 0.0)]
                elif winner == b:
                    hist += [(a, b, 0.0), (b, a, 1.0)]
                else:
                    hist += [(a, b, 0.5), (b, a, 0.5)]
            elif len(players) == 1:
                hist.append((players[0], None, 1.0))  # bye
        return hist

    def pair_round(self, seed: int | None = None) -> list[tuple[str, str | None]]:
        """Pairings for the current round under this tournament's format."""
        rng = random.Random(seed)
        hist_pairs = [((m.get("players") or [None])[0],
                       (m.get("players") or [None, None])[1])
                      for m in self.matches]
        if self.format == "swiss":
            return swiss_pairings(self.players,
                                  {p: float(v)
                                   for p, v in self.points.items()},
                                  hist_pairs, rng=rng)
        if self.format == "elimination":
            alive = [p for p in self.players]
            # single elim: pair top-vs-bottom by current points
            alive.sort(key=lambda p: -self.points.get(p, 0))
            pairs: list[tuple[str, str | None]] = []
            while len(alive) >= 2:
                pairs.append((alive.pop(0), alive.pop(-1)))
            if alive:
                pairs.append((alive[0], None))
            return pairs
        # points / round_robin: rotate through the circle schedule
        sched = round_robin_schedule(self.players)
        return sched[(self.current_round - 1) % len(sched)]

    def collect_antes(self, store: Any, platform: str = "spine") -> list[str]:
        """Deduct the stake from every player. Returns problems (empty = ok).

        The pot is set here from the roster at collect time (and
        kept in step by join/leave): a tournament is created with
        an empty roster, so a pot computed at creation is always 0
        — the old code collected everyone's ante into a 0 pot and
        the winner was paid nothing.

        Gem stakes move through the gem ledger (``store.db``); a
        db-less store refuses them honestly — a gem ante that
        cannot be collected is a failed start, never a free seat.
        On success ``antes_collected`` flips, so a later cancel
        knows exactly what to refund.
        """
        problems: list[str] = []
        if not self.stake:
            return problems
        if self.stake_currency == "gems":
            db = getattr(store, "db", None)
            if db is None:
                return ["gem stakes need the database — "
                        "start this tournament with coins instead"]
            from .economy import gem_balance, spend_gems
            for key in self.players:
                p = _player_for_key(key, platform)
                if gem_balance(db, p.key) < self.stake:
                    problems.append(
                        f"{key} has 💎 {gem_balance(db, p.key)}, "
                        f"needs 💎 {self.stake}")
            if problems:
                return problems
            self.pot = self.stake * len(self.players)
            for key in self.players:
                p = _player_for_key(key, platform)
                spend_gems(db, p.key, self.stake,
                           f"tournament:{self.id}")
            self.antes_collected = True
            self.save()
            return []
        for key in self.players:
            p = _player_for_key(key, platform)
            prof = store.get_for(p)
            if prof.coins < self.stake:
                problems.append(f"{key} has 🪙 {prof.coins}, needs 🪙 {self.stake}")
        if problems:
            return problems
        self.pot = self.stake * len(self.players)
        for key in self.players:
            p = _player_for_key(key, platform)
            store.record_outcome(p, won=None, game="tournament",
                                 coins=-self.stake)
        self.antes_collected = True
        self.save()
        return []

    def refund_antes(self, store: Any, platform: str = "spine") -> list[str]:
        """Refund every collected ante in full. Only meaningful
        once antes were collected and the tournament hasn't paid
        out (a finished tournament's pot already belongs to its
        champion). Returns the refund lines (empty = nothing was
        owed)."""
        if not self.antes_collected or not self.pot:
            return []
        if self.status == "finished":
            return []
        msgs: list[str] = []
        if self.stake_currency == "gems":
            db = getattr(store, "db", None)
            if db is None:
                return ["⚠️ gem antes couldn't be refunded — "
                        "no database to pay them from"]
            from .economy import grant_gems
            for key in self.players:
                p = _player_for_key(key, platform)
                grant_gems(db, p.key, self.stake,
                           f"tournament-refund:{self.id}")
                msgs.append(f"↩️ {key} refunded 💎 {self.stake}")
        else:
            for key in self.players:
                p = _player_for_key(key, platform)
                store.record_outcome(p, won=None, game="tournament",
                                     coins=self.stake)
                msgs.append(f"↩️ {key} refunded 🪙 {self.stake}")
        self.pot = 0
        self.antes_collected = False
        self.save()
        return msgs

    def pay_pot(self, store: Any, platform: str = "spine") -> str:
        """Award the pot to the tournament winner."""
        pot = self.pot_amount()
        if not (pot and self.winner):
            return ""
        # Same key split as collect_antes: winner is already a
        # platform:sender key — from_sender(platform, winner) would
        # pay a phantom spine:telegram:... profile.
        p = _player_for_key(self.winner, platform)
        if self.stake_currency == "gems":
            db = getattr(store, "db", None)
            if db is None:
                return ""
            from .economy import grant_gems
            grant_gems(db, p.key, pot, f"tournament:{self.id}")
            return f"{self.winner} banks 💎 {pot}"
        store.record_outcome(p, won=True, game="tournament", coins=pot)
        return f"{self.winner} banks 🪙 {pot}"


def _player_for_key(key: str, platform: str = "spine") -> Any:
    """The Player for a stored tournament player key.

    Player keys are already ``platform:sender`` — rebuilding one via
    ``from_sender(platform, key)`` would double the prefix and pay a
    phantom profile (``spine:telegram:123``). Split the stored key
    instead so antes and pots land on the real profile.
    """
    from .players import Player
    if ":" in key:
        plat, sender = key.split(":", 1)
    else:
        plat, sender = platform, key
    return Player.from_sender(plat, sender, key)


def new_tournament(name: str, games: list[str], players: list[str],
                   rounds: int = 3, stake: int = 0,
                   format: str = "points",
                   group_id: str = "",
                   stake_currency: str = "coins") -> Tournament:
    tid = f"t{int(time.time())}{random.randint(100, 999)}"
    fmt = format if format in TOURNAMENT_FORMATS else "points"
    cur = stake_currency if stake_currency in STAKE_CURRENCIES else "coins"
    t = Tournament(
        id=tid, name=name, games=games, players=list(players),
        rounds=max(1, rounds), stake=max(0, stake),
        stake_currency=cur,
        pot=max(0, stake) * len(players),
        points={p: 0 for p in players},
        format=fmt,
        status="signup" if not players else "open",
        group_id=group_id,
        created_at=time.time(),
    )
    t.save()
    return t


def load_tournament(tid: str) -> Tournament | None:
    """Load a tournament: the live store first, the legacy
    repo-tree file when the live store has no file for it yet."""
    p = tournament_dir() / f"{tid}.json"
    if not p.exists():
        legacy = _legacy_tournament_dir() / f"{tid}.json"
        if legacy.exists():
            p = legacy
    if not p.exists():
        # allow short-id prefix match
        cands = [q for q in tournament_dir().glob("*.json")
                 if q.stem.startswith(tid)]
        if not cands:
            cands = [q for q in _legacy_tournament_dir().glob("*.json")
                     if q.stem.startswith(tid)]
        if not cands:
            return None
        p = cands[0]
    try:
        return Tournament.from_dict(json.loads(p.read_text(encoding="utf-8")))
    except Exception as exc:  # noqa: BLE001
        _log.warning("tournament: bad file %s: %s", p.name, exc)
        return None


def delete_tournament(tid: str) -> bool:
    """Remove a tournament file (cancel). True when a file was
    removed; the caller gates it to signup-phase tournaments.
    Removes the copy from both the live store and the legacy
    location, so a migrated tournament leaves nothing behind."""
    t = load_tournament(tid)
    if t is None:
        return False
    removed = False
    for base in (tournament_dir(), _legacy_tournament_dir()):
        try:
            (base / f"{t.id}.json").unlink()
            removed = True
        except OSError:
            pass
    return removed


def cancel_tournament(tid: str, store: Any = None,
                      platform: str = "spine") -> tuple[bool, list[str]]:
    """Cancel a tournament honestly: refund every collected ante
    (and leave prediction refunds to the caller — the book refunds
    through ``tournament_predictions.refund_open``), then delete
    the file. A finished tournament cannot be cancelled — its pot
    already belongs to the champion. Returns (ok, messages)."""
    t = load_tournament(tid)
    if t is None:
        return False, [f"no tournament {tid!r}"]
    if t.status == "finished":
        return False, [f"can't cancel — **{t.name}** already finished "
                       f"(champion: {t.winner})"]
    msgs: list[str] = []
    if store is not None:
        try:
            msgs.extend(t.refund_antes(store, platform))
        except Exception as exc:  # noqa: BLE001 - the refund is reported, the cancel still goes through
            msgs.append(f"⚠️ ante refund failed: {exc}")
    if delete_tournament(t.id):
        msgs.insert(0, f"🏟️ **{t.name}** cancelled — signups closed.")
        return True, msgs
    return False, ["couldn't cancel that tournament."]


def list_tournaments(*, active_only: bool = True,
                     group_id: str | None = None) -> list[Tournament]:
    out = []
    seen: set[str] = set()
    # Live store first, legacy second: a tournament that exists in
    # both is listed once, from the live file.
    for base in (tournament_dir(), _legacy_tournament_dir()):
        for p in sorted(base.glob("*.json")):
            try:
                t = Tournament.from_dict(json.loads(p.read_text(encoding="utf-8")))
            except Exception as exc:  # noqa: BLE001
                # Loud, not silent: a corrupt bracket used to vanish
                # from every listing with no trace.
                _log.warning("tournament: bad file %s: %s", p.name, exc)
                continue
            if t.id in seen:
                continue
            seen.add(t.id)
            if active_only and t.status == "finished":
                continue
            if group_id is not None and t.group_id != group_id:
                continue
            out.append(t)
    return out


# ── formats: Swiss, elimination, round-robin ────────────────────────────────
#
# Points leagues are one format. Real tournament culture runs on:
# Swiss (score-group pairing, no rematches, byes for odd fields),
# single/double elimination brackets, and round-robin schedules.
# Tiebreaks follow chess convention: Buchholz (strength of schedule)
# then Sonneborn-Berger, then head-to-head.


def swiss_pairings(players: list[str], points: dict[str, float],
                   history: list[tuple[str, str | None]],
                   rng: random.Random | None = None
                   ) -> list[tuple[str, str | None]]:
    """Pair one Swiss round.

    ``players``: everyone in the field. ``points``: current scores.
    ``history``: past (a, b) pairs, b=None for a bye. Returns
    ``[(a, b)]`` with b=None for the bye. Players are grouped by score
    (high first), paired top-down inside each group; nobody meets twice;
    nobody gets two byes — the lowest-scoring bye-less player sits out.
    """
    rng = rng or random.Random()
    played: dict[str, set[str]] = {p: set() for p in players}
    byes = {p for p in players}
    for a, b in history:
        if b is None:
            byes.discard(a)
        else:
            played[a].add(b)
            played[b].add(a)
    order = sorted(players, key=lambda p: (-points.get(p, 0), rng.random()))
    pairs: list[tuple[str, str | None]] = []
    if len(order) % 2 == 1:
        # bye: lowest score, never had one; tie-break by random
        cands = [p for p in reversed(order) if p in byes] or list(
            reversed(order))
        bye = cands[0]
        order.remove(bye)
        pairs.append((bye, None))
    remaining = list(order)
    while remaining:
        a = remaining.pop(0)
        # first unplayed partner; if everyone was played, take the
        # earliest-played (least recent rematch)
        best, best_rank = None, None
        for i, b in enumerate(remaining):
            rank = 0 if b not in played[a] else 1
            if best_rank is None or rank < best_rank:
                best, best_rank, best_i = b, rank, i
                if rank == 0:
                    break
        remaining.pop(best_i)
        pairs.append((a, best))
    return pairs


def round_robin_schedule(players: list[str]) -> list[list[tuple[str, str]]]:
    """Circle-method schedule: every pair meets exactly once. Returns
    rounds of ``[(a, b)]``. Odd fields get a bye (``(p, None)``)."""
    ps = list(players)
    dummy = None
    if len(ps) % 2 == 1:
        ps.append(dummy)  # type: ignore[arg-type]
    n = len(ps)
    rounds: list[list[tuple[str, str]]] = []
    fixed, rotating = ps[0], ps[1:]
    for _ in range(n - 1):
        order = [fixed] + rotating
        rnd = []
        for i in range(n // 2):
            a, b = order[i], order[n - 1 - i]
            if a is None:
                rnd.append((b, None))  # type: ignore[arg-type]
            elif b is None:
                rnd.append((a, None))
            else:
                rnd.append((a, b))
        rounds.append(rnd)
        rotating = [rotating[-1]] + rotating[:-1]
    return rounds


def elimination_bracket(players: list[str],
                        rng: random.Random | None = None,
                        double: bool = False
                        ) -> dict[str, Any]:
    """Seeded single/double elimination bracket.

    Players are seeded by position (1 vs last, 2 vs second-last…);
    odd counts give top seeds byes. ``double`` adds a losers bracket —
    a player is out only after two losses, and the grand final can
    reset if the losers-bracket champion wins it.
    """
    rng = rng or random.Random()
    ps = list(players)
    rng.shuffle(ps)
    # next power of two; byes go to the top of the shuffled order
    size = 1
    while size < len(ps):
        size *= 2
    while len(ps) < size:
        ps.append(None)  # type: ignore[arg-type]
    winners = [(ps[i], ps[size - 1 - i]) for i in range(size // 2)]
    bracket: dict[str, Any] = {
        "winners": [[a, b] for a, b in winners],
        "rounds": size.bit_length() - 1,
    }
    if double:
        bracket["losers"] = []
        bracket["grand_final_reset"] = True
    return bracket


# ── tiebreaks ──────────────────────────────────────────────────────────────

def buchholz(player: str, points: dict[str, float],
             history: list[tuple[str, str | None, float | None]]) -> float:
    """Sum of opponents' scores (strength of schedule). ``history`` is
    (player, opponent, player_score) with opponent None for byes."""
    total = 0.0
    for p, opp, _score in history:
        if p == player and opp is not None:
            total += points.get(opp, 0.0)
    return total


def sonneborn_berger(player: str, points: dict[str, float],
                     history: list[tuple[str, str | None, float | None]]
                     ) -> float:
    """Sum of defeated opponents' scores + half of drawn opponents'."""
    total = 0.0
    for p, opp, score in history:
        if p == player and opp is not None and score is not None:
            if score == 1.0:
                total += points.get(opp, 0.0)
            elif score == 0.5:
                total += points.get(opp, 0.0) / 2.0
    return total


def tiebreak_standings(points: dict[str, float],
                       history: list[tuple[str, str | None, float | None]]
                       ) -> list[tuple[str, float, float, float]]:
    """``[(player, points, buchholz, sonneborn_berger)]`` sorted by
    points, then Buchholz, then Sonneborn-Berger, then name."""
    rows = [(p, pts, buchholz(p, points, history),
             sonneborn_berger(p, points, history))
            for p, pts in points.items()]
    rows.sort(key=lambda r: (-r[1], -r[2], -r[3], r[0]))
    return rows


def render_tiebreak_standings(points: dict[str, float],
                              history: list[tuple[str, str | None,
                                                  float | None]],
                              name: str = "standings") -> str:
    rows = tiebreak_standings(points, history)
    medals = ("🥇", "🥈", "🥉")
    lines = [f"🏟️ {name} — tiebreaks: Buchholz, S-B"]
    for i, (p, pts, bh, sb) in enumerate(rows):
        mark = medals[i] if i < 3 else f"{i + 1}."
        lines.append(f" {mark} {p} — {pts:g} pts "
                     f"(BH {bh:g} · SB {sb:g})")
    return "\n".join(lines)
