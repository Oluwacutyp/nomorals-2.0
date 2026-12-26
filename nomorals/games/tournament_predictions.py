"""Tournament spectator predictions: the crowd bets on the bracket.

Slice 40 fills the second half of the tournament gap the census
left open (staked entry already existed — see ``tournaments.py``).
Spectators are not players: they watch a tournament's matches and
stake coins (or gems) on who wins each match. The book is one
``PredictionMarket`` per tournament (``extra_content.PredictionMarket``
— the parimutuel market the prediction arena already uses, with
injected balance/debit/credit functions), one market per pairing
per round, outcomes ``[a, b, "draw"]``:

* **Open** — markets open lazily for the tournament's current round
  the moment anyone looks (``ensure_open_markets``): a market exists
  exactly while its match is unplayed.
* **Predict** — a spectator stakes on a player in this round's
  pairings (or on ``draw`` for a named pairing). The stake is
  debited from the spectator's own wallet through the player store
  (coins) or the gem ledger (gems) before the bet is recorded — a
  bet that cannot be paid is refused, never recorded on credit.
* **Resolve** — when the match result lands (the engine's tournament
  hooks and the ``/game tournament result`` path both call
  ``resolve_match``), the market resolves parimutuel: the pool
  splits among the correct picks in proportion to stake, exactly
  like ``PredictionMarket.resolve``. A draw pays the ``draw`` picks.
* **Refund** — cancelling a tournament refunds every open bet in
  full (``refund_open``); a market whose match never happens never
  keeps a spectator's stake.
* **Leaderboard** — per-spectator staked / won / profit / hit rate,
  persisted on the book.

Money never moves except through the player store / gem ledger —
no shadow balances, same as tournament antes.
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..core.logging_setup import get_logger
from .extra_content import PredictionMarket
from .store_home import (
    legacy_store_dir as _legacy_store_dir,
)
from .store_home import (
    resolve_store_dir as _resolve_store_dir,
)
from .tournaments import Tournament, _player_for_key

_log = get_logger(__name__)

__all__ = [
    "PredictionBook", "prediction_dir", "load_book", "save_book",
    "book_for", "ensure_open_markets", "place_prediction",
    "resolve_match", "refund_open", "predictor_standings",
    "book_text", "market_id_for",
]

PREDICT_CURRENCIES = ("coins", "gems")


def prediction_dir() -> Path:
    """Where prediction books live: ``$NM_TOURNAMENT_PREDICTIONS_DIR``,
    else a per-process temp dir under pytest, else ``$NM_HOME/games/
    tournament_predictions`` — see ``nomorals/games/store_home.py``.
    Never the repo tree (slice 56)."""
    return _resolve_store_dir(
        "NM_TOURNAMENT_PREDICTIONS_DIR", "tournament_predictions")


def _legacy_prediction_dir() -> Path:
    """The pre-slice-56 location under the repo tree. Read-only
    legacy — loads still read it, nothing is ever written there."""
    return _legacy_store_dir("tournament_predictions")


def _market_id_for(tournament_id: str, rnd: int,
                   players: list[str]) -> str:
    a, b = sorted(players)[:2]
    return f"{tournament_id}:r{int(rnd)}:{a}__{b}"


def market_id_for(tournament_id: str, rnd: int,
                  players: list[str]) -> str:
    """The deterministic market id for one pairing in one round."""
    return _market_id_for(tournament_id, rnd, players)


@dataclass
class PredictionBook:
    """The spectator book for one tournament.

    ``markets`` is the ``PredictionMarket.markets`` dict itself, so
    a live market object and the persisted book share one structure:
    load → wrap in a ``PredictionMarket`` → bet/resolve → save.
    """

    tournament_id: str
    group_id: str = ""
    currency: str = "coins"              # coins | gems
    markets: dict[str, dict[str, Any]] = field(default_factory=dict)
    seq: int = 0
    leaderboard: dict[str, dict[str, Any]] = field(default_factory=dict)
    created_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "PredictionBook":
        return cls(
            tournament_id=str(d.get("tournament_id", "")),
            group_id=str(d.get("group_id", "")),
            currency=str(d.get("currency", "coins")),
            markets=dict(d.get("markets") or {}),
            seq=int(d.get("seq", 0)),
            leaderboard={str(k): dict(v)
                         for k, v in (d.get("leaderboard") or {}).items()},
            created_at=float(d.get("created_at", 0)))

    def _market(self) -> PredictionMarket:
        return PredictionMarket(markets=self.markets, _seq=self.seq)

    def _sync(self, market: PredictionMarket) -> None:
        self.markets = market.markets
        self.seq = market._seq

    def _ledger_row(self, key: str, name: str) -> dict[str, Any]:
        row = self.leaderboard.setdefault(
            key, {"name": name or key, "staked": 0, "won": 0, "wins": 0,
                  "bets": 0})
        # A real display name wins over a bare key — a resolve that
        # only knows the key must never clobber the name the bet
        # recorded.
        if name and name != key:
            row["name"] = name
        return row


def load_book(tournament_id: str) -> PredictionBook | None:
    """Load a tournament's book: the live store first, the legacy
    repo-tree file when the live store has no file for it yet."""
    p = prediction_dir() / f"{tournament_id}.json"
    if not p.exists():
        legacy = _legacy_prediction_dir() / f"{tournament_id}.json"
        if legacy.exists():
            p = legacy
    if not p.exists():
        return None
    try:
        return PredictionBook.from_dict(
            json.loads(p.read_text(encoding="utf-8")))
    except Exception as exc:  # noqa: BLE001
        _log.warning("predictions: bad book %s: %s", p.name, exc)
        return None


def save_book(book: PredictionBook) -> Path:
    p = prediction_dir() / f"{book.tournament_id}.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(book.to_dict(), indent=1, ensure_ascii=False),
                   encoding="utf-8")
    tmp.replace(p)
    # First save of a legacy book migrates it: the live file now
    # holds the whole book, so the repo-tree copy can go.
    legacy = _legacy_prediction_dir() / f"{book.tournament_id}.json"
    if legacy != p:
        legacy.unlink(missing_ok=True)
    return p


def book_for(tournament: Tournament, *,
             currency: str = "coins") -> PredictionBook:
    """The book for a tournament: loaded, or created fresh (a
    tournament's book is born in the currency its stakes use)."""
    book = load_book(tournament.id)
    if book is not None:
        return book
    return PredictionBook(
        tournament_id=tournament.id, group_id=tournament.group_id,
        currency=currency if currency in PREDICT_CURRENCIES else "coins",
        created_at=time.time())


def ensure_open_markets(book: PredictionBook,
                        tournament: Tournament) -> list[str]:
    """Open a market for every pairing of the tournament's current
    round that lacks an unresolved one. Returns the market ids
    opened (empty when everything is already open)."""
    if tournament.status != "running":
        return []
    market = book._market()
    opened: list[str] = []
    for a, b in tournament.pair_round():
        if b is None:
            continue  # a bye is not a match — nobody predicts it
        mid = _market_id_for(tournament.id, tournament.current_round, [a, b])
        existing = book.markets.get(mid)
        if existing is not None and existing.get("resolved") is None:
            continue
        if existing is not None:
            # a resolved market for this pairing already exists
            # (a replayed round) — leave it resolved, open none.
            continue
        # PredictionMarket.create assigns its own mkt-N id — re-key
        # the market to the deterministic pairing id, so resolve
        # can find it again from (round, players) alone.
        created = market.create(
            f"{tournament.name} R{tournament.current_round}: {a} vs {b}",
            [a, b, "draw"])
        if created != mid:
            book.markets[mid] = book.markets.pop(created)
        opened.append(mid)
    book._sync(market)
    if opened:
        save_book(book)
    return opened


def _debit(book: PredictionBook, store: Any, platform: str,
           key: str, stake: int) -> tuple[bool, str]:
    """Take the stake from the spectator's wallet. Coins go
    through the player store; gems through the gem ledger (which
    needs the store's db — a db-less store refuses gems honestly
    instead of recording a bet it cannot collect)."""
    if book.currency == "gems":
        db = getattr(store, "db", None)
        if db is None:
            return False, "gems need the database — try coins instead"
        from .economy import gem_balance, spend_gems
        if gem_balance(db, key) < stake:
            return False, (f"you have 💎 {gem_balance(db, key)}, "
                           f"need 💎 {stake}")
        if not spend_gems(db, key, stake, "tournament_predict"):
            return False, "the gems moved — try again"
        return True, ""
    player = _player_for_key(key, platform)
    prof = store.get_for(player)
    if prof.coins < stake:
        return False, (f"you have 🪙 {prof.coins}, need 🪙 {stake}")
    store.record_outcome(player, won=None, game="tournament_predict",
                         coins=-stake)
    return True, ""


def _credit(book: PredictionBook, store: Any, platform: str,
            key: str, amount: int) -> None:
    if book.currency == "gems":
        db = getattr(store, "db", None)
        if db is None:
            _log.warning("predictions: no db to pay gems to %s", key)
            return
        from .economy import grant_gems
        grant_gems(db, key, amount, "tournament_predict")
        return
    player = _player_for_key(key, platform)
    store.record_outcome(player, won=True, game="tournament_predict",
                         coins=amount)


def place_prediction(book: PredictionBook, store: Any, platform: str,
                     tournament: Tournament, spectator_key: str,
                     spectator_name: str, pick: str, stake: int, *,
                     vs: str = "") -> tuple[bool, str]:
    """Stake on a pick in the current round.

    ``pick`` is a player in one of this round's pairings, or
    ``"draw"`` — in which case ``vs`` names a player in the pairing
    the draw is predicted for. Returns ``(ok, message)``; the stake
    is debited before the bet is recorded.
    """
    if tournament.status != "running":
        return False, "this tournament isn't running — nothing to predict"
    stake = int(stake)
    if stake <= 0:
        return False, "the stake must be positive"
    ensure_open_markets(book, tournament)
    pick = (pick or "").strip()
    target_market: str | None = None
    canonical_pick: str | None = None
    for a, b in tournament.pair_round():
        if b is None:
            continue
        mid = _market_id_for(tournament.id, tournament.current_round, [a, b])
        m = book.markets.get(mid)
        if m is None or m.get("resolved") is not None:
            continue
        hit = next((p for p in (a, b) if p.lower() == pick.lower()), None)
        if hit is not None:
            target_market, canonical_pick = mid, hit
            break
        if pick.lower() == "draw" and vs \
                and any(p.lower() == vs.lower() for p in (a, b)):
            target_market, canonical_pick = mid, "draw"
            break
    if target_market is None:
        if pick.lower() == "draw":
            return False, ("to predict a draw, name the match: "
                           "/game tournament predict <id> draw <stake> "
                           "vs <player>")
        return False, (f"{pick!r} isn't playing this round — "
                       f"check /game tournament standings for the pairings")
    ok, why = _debit(book, store, platform, spectator_key, stake)
    if not ok:
        return False, why
    outcome = canonical_pick or pick
    market = book._market()
    try:
        market.bet(target_market, spectator_key, outcome, stake)
    except Exception as exc:  # noqa: BLE001 - a refused bet refunds the debit
        _credit(book, store, platform, spectator_key, stake)
        return False, f"that bet didn't land ({exc}) — stake refunded"
    book._sync(market)
    row = book._ledger_row(spectator_key, spectator_name)
    row["staked"] = int(row.get("staked", 0)) + stake
    row["bets"] = int(row.get("bets", 0)) + 1
    save_book(book)
    symbol = "💎" if book.currency == "gems" else "🪙"
    return True, (f"🔮 {spectator_name} staked {symbol} {stake} on "
                  f"{outcome} ({target_market.split(':')[-1]})")


def resolve_match(book: PredictionBook, store: Any, platform: str,
                  tournament: Tournament,
                  match: dict[str, Any]) -> list[str]:
    """Resolve the market for one recorded match. ``match`` is a
    tournament match dict (round, players, winner — None for a
    draw). Pays the correct picks parimutuel through the market and
    updates the predictor leaderboard. A match with no open market
    resolves nothing — spectators simply never bet on it."""
    players = list(match.get("players") or [])
    if len(players) < 2:
        return []
    mid = _market_id_for(tournament.id, int(match.get("round") or 0),
                         players)
    m = book.markets.get(mid)
    if m is None or m.get("resolved") is not None:
        return []
    winner = match.get("winner")
    outcome = winner if winner else "draw"
    if outcome not in (m.get("outcomes") or []):
        return []
    market = book._market()

    def _credit_fn(member: str, amount: int, reason: str) -> None:
        _credit(book, store, platform, member, amount)

    market.credit_fn = _credit_fn
    try:
        result = market.resolve(mid, outcome)
    except Exception as exc:  # noqa: BLE001 - a failed resolve never sinks the match
        _log.warning("predictions: resolve failed for %s: %s", mid, exc)
        return []
    book._sync(market)
    payouts = result.get("payouts") or {}
    pool = int(result.get("pool") or 0)
    for bet in m.get("bets") or []:
        if bet.get("outcome") != outcome:
            continue
        row = book._ledger_row(str(bet.get("member", "")),
                               str(bet.get("member", "")))
        row["won"] = int(row.get("won", 0)) + int(payouts.get(
            str(bet.get("member", "")), 0))
        row["wins"] = int(row.get("wins", 0)) + 1
    save_book(book)
    symbol = "💎" if book.currency == "gems" else "🪙"
    if not payouts:
        return [f"🔮 predictions: nobody backed {outcome} — "
                f"the {symbol} {pool} pool stands"]
    winners = sorted(payouts.items(), key=lambda kv: -kv[1])
    return [f"🔮 predictions: {outcome} pays {symbol} {pool} — "
            + ", ".join(f"{book.leaderboard.get(k, {}).get('name', k)} "
                        f"+{v}" for k, v in winners)]


def refund_open(book: PredictionBook, store: Any,
                platform: str) -> list[str]:
    """Refund every unresolved bet in full — the honest cancel:
    a match that never happens never keeps a spectator's stake."""
    refunded = 0
    bettors = 0
    for mid, m in list(book.markets.items()):
        if m.get("resolved") is not None:
            continue
        for bet in m.get("bets") or []:
            _credit(book, store, platform, str(bet.get("member", "")),
                    int(bet.get("stake", 0)))
            refunded += int(bet.get("stake", 0))
            bettors += 1
        m["bets"] = []
        m["resolved"] = "refunded"
    if refunded:
        save_book(book)
        symbol = "💎" if book.currency == "gems" else "🪙"
        return [f"🔮 predictions refunded: {symbol} {refunded} back to "
                f"{bettors} bet(s)"]
    return []


def predictor_standings(book: PredictionBook) -> list[dict[str, Any]]:
    """Spectator leaderboard: profit desc, wins desc, name asc."""
    rows = []
    for key, row in book.leaderboard.items():
        staked = int(row.get("staked", 0))
        won = int(row.get("won", 0))
        rows.append({"key": key, "name": str(row.get("name", key)),
                     "staked": staked, "won": won,
                     "profit": won - staked,
                     "wins": int(row.get("wins", 0)),
                     "bets": int(row.get("bets", 0))})
    rows.sort(key=lambda r: (-r["profit"], -r["wins"], r["name"]))
    for i, row in enumerate(rows, 1):
        row["rank"] = i
    return rows


def book_text(book: PredictionBook,
              tournament: Tournament | None = None) -> str:
    """Open markets with pools and implied odds, plus the
    predictor leaderboard."""
    symbol = "💎" if book.currency == "gems" else "🪙"
    lines = [f"🔮 **spectator predictions** — {book.tournament_id} "
             f"({book.currency})"]
    if tournament is not None:
        ensure_open_markets(book, tournament)
    open_markets = [(mid, m) for mid, m in book.markets.items()
                    if m.get("resolved") is None]
    if not open_markets:
        lines.append("  no open markets — the round's matches are all "
                     "decided, or the tournament isn't running")
    for mid, m in sorted(open_markets):
        bets = m.get("bets") or []
        pool = sum(int(b.get("stake", 0)) for b in bets)
        lines.append(f"  • {m.get('question', mid)} — pool {symbol} {pool}")
        for outcome in m.get("outcomes") or []:
            on = sum(int(b.get("stake", 0)) for b in bets
                     if b.get("outcome") == outcome)
            odds = f"{pool / on:.2f}" if on else "—"
            lines.append(f"      {outcome}: {symbol} {on} (odds {odds})")
    rows = predictor_standings(book)
    if rows:
        lines.append("predictor leaderboard:")
        for r in rows[:10]:
            lines.append(f"  {r['rank']}. {r['name']} — profit "
                         f"{'+' if r['profit'] >= 0 else ''}{r['profit']} "
                         f"({r['wins']}/{r['bets']} won)")
    return "\n".join(lines)
