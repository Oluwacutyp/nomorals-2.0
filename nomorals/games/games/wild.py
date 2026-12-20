"""The wild table: card, dice, and mind games.

Seven more games for the house, each a complete, real implementation —
not a stub of a game:

* poker    — texas hold'em vs the house: a real 7-card hand evaluator,
             blinds, betting rounds, all-ins, side pot
* ttt      — tic-tac-toe vs the house: perfect-play minimax on
             normal and up (unbeatable — the best you can do is a draw),
             a blundering house on easy (beatable: the legend is real)
* bulls    — bulls & cows: the house solves a 4-digit code with a real
             candidate-elimination algorithm, you solve its code
* craps    — full pass-bet craps: come-out roll, the point phase,
             seven-out, the house keeps a running bankroll
* memory   — 4×4 concentration: the house has perfect recall of
             everything that has ever been flipped
* mines    — 9×9 minesweeper, 10 mines: real number logic, flood-fill
             reveals, flags, a safe first click
* wordle   — 6 guesses at a 5-letter word with real green/yellow/gray
             feedback; answers come from the shared lexicon

Everything is pure state logic over ``room.state`` — the same contract
as the rest of the suite, the same unit-testability.
"""
from __future__ import annotations

import itertools
import random
import re
from functools import lru_cache
from typing import Any

from ..ai import GameMind
from ..fairness import draw_int
from ..fairness import shuffle as fair_shuffle
from ..players import Player
from .base import (DIFFICULTY_LEVELS, MultiGame, Room,
                   normalize_difficulty, spend_mirrored_item,
                   table_purse)

__all__ = ["WILD_GAMES"]


def _balance_line(room: Room) -> str:
    """The bettor's current purse balance, for the game panel — the
    number shown is the number that moves."""
    purse = table_purse(room)
    human = next((p for p in room.players if not p.is_ai), None)
    if purse is None or human is None:
        return ""
    return f"your balance: 🪙 {purse.balance(human)} ({purse.name})"

_WORD_RE = re.compile(r"[a-z]+")


def _word_of(text: str) -> str:
    m = _WORD_RE.search(text.strip().lower())
    return m.group(0) if m else ""


# ── shared card machinery ────────────────────────────────────────────────────

_SUITS = ("♠", "♥", "♦", "♣")
_RANKS = ("2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K", "A")
_RANK_VAL = {r: i + 2 for i, r in enumerate(_RANKS)}  # 2..14

#: 5-card hand ranks, highest first.
_HAND_NAMES = (
    "straight flush", "four of a kind", "full house", "flush",
    "straight", "three of a kind", "two pair", "one pair",
    "high card",
)


def make_deck(rng: random.Random, shuffled: bool = True) -> list[str]:
    deck = [r + s for r in _RANKS for s in _SUITS]
    if shuffled:
        rng.shuffle(deck)
    return deck


def eval5(cards: tuple[str, ...]) -> tuple[int, tuple[int, ...]]:
    """Score a 5-card hand.

    Returns (rank, tiebreakers) where rank 8 = straight flush down to
    0 = high card, and tiebreakers compare the hands that share a rank.
    """
    vals = sorted((_RANK_VAL[c[:-1]] for c in cards), reverse=True)
    suits = {c[-1] for c in cards}
    is_flush = len(suits) == 1
    uniq = sorted(set(vals), reverse=True)
    is_straight = len(uniq) == 5 and uniq[0] - uniq[4] == 4
    # the wheel: A-2-3-4-5
    if vals == [14, 5, 4, 3, 2]:
        is_straight, vals = True, [5, 4, 3, 2, 1]
    if is_straight and is_flush:
        return 8, tuple(vals)
    counts = {v: vals.count(v) for v in vals}
    shape = sorted(counts.values(), reverse=True)
    by_count = sorted(counts.items(), key=lambda kv: (-kv[1], -kv[0]))
    kick = tuple(v for v, n in by_count)
    if shape == [4, 1]:
        return 7, kick
    if shape == [3, 2]:
        return 6, kick
    if is_flush:
        return 5, tuple(vals)
    if is_straight:
        return 4, tuple(vals)
    if shape == [3, 1, 1]:
        return 3, kick
    if shape == [2, 2, 1]:
        return 2, kick
    if shape == [2, 1, 1, 1]:
        return 1, kick
    return 0, tuple(vals)


def best7(cards: list[str]) -> tuple[int, tuple[int, ...]]:
    """The best 5-card hand out of 7 cards."""
    best = None
    for combo in itertools.combinations(cards, 5):
        s = eval5(tuple(combo))
        if best is None or s > best:
            best = s
    return best


def _hand_name(score: tuple[int, tuple[int, ...]]) -> str:
    # rank 8 = straight flush … 0 = high card; names list is
    # highest-first, so the index is inverted
    return _HAND_NAMES[8 - score[0]]


# ── 1. poker (texas hold'em vs the house) ────────────────────────────────────

class PokerGame(MultiGame):
    name = "poker"
    description = "texas hold'em vs the house — a real 7-card evaluator"
    min_players = 1
    max_players = 1  # heads-up by design: one human, one house seat
    ai_seats = 1
    move_timeout = 120
    takes_wagers = True

    #: the buy-in: real coins escrowed from the purse at setup,
    #: cashed back out (stack + any unresolved stake) at the end.
    BUY_IN = 200
    #: provably fair: every hand's deck is drawn from the committed sequence
    fair = True
    rules = ("Hold'em heads-up. 200 chips each, blinds 2/4. You act "
             "first on every street: 'check' · 'bet <n>' (min-raise 4) · "
             "'call' · 'fold' · 'allin'. Then the house answers — it "
             "folds junk, calls medium, and bets when it's strong. When "
             "bets are even the next street deals: flop, turn, river, "
             "showdown. The best 5 of 7 cards wins, scored by a real "
             "evaluator. 'odds' runs 200 simulated runouts for your "
             "equity; 'history' shows your last hands.")

    def new_state(self, rng: random.Random) -> dict[str, Any]:
        return {"stacks": {}, "hand": 0, "deck": [], "hole": {},
                "board": [], "street": 0, "bets": {}, "pot": 0,
                "committed": {}, "to_act": None, "done": False,
                "blind": 2, "hand_history": [],
                # wager state: who bought in (key -> coins) and who
                # has been cashed out (key -> net)
                "buyin": {}, "wager_settled": {}}

    def setup(self, room, mind):
        s = room.state
        purse = table_purse(room)
        humans = [p for p in room.players if not p.is_ai]
        if purse is not None:
            # check everyone first, then debit: a short stack at
            # the table aborts the start with nobody charged.
            for p in humans:
                if purse.balance(p) < self.BUY_IN:
                    raise ValueError(
                        f"poker buys in for 🪙 {self.BUY_IN} — "
                        f"{p.name} has {purse.balance(p)} in the "
                        f"{purse.name}. Earn coins with no stake "
                        "first — /game rps, /game trivia, /game wordle "
                        "and /game bingo all pay coins — then come back. "
                        "First-timers get starter coins on their first "
                        "casino try.")
            for p in humans:
                purse.debit(p, self.BUY_IN, "poker buy-in")
                s["buyin"][p.key] = self.BUY_IN
        for p in room.players:
            s["stacks"][p.key] = self.BUY_IN
        out = ["poker — 200 chips each, blinds 2/4. I deal."]
        out.extend(self._deal(room))
        bal = _balance_line(room)
        if bal:
            out.append(bal)
        return " · ".join(out[:1]) + "\n" + "\n".join(out[1:])

    # ── dealing & streets ────────────────────────────────────────────
    def _deal(self, room: Room) -> list[str]:
        s = room.state
        s["hand"] += 1
        fair = s.get("fair")
        if fair is not None:
            deck = [r + su for r in _RANKS for su in _SUITS]
            fair_shuffle(fair, f"hand:{s['hand']}:deck", deck)
            s["deck"] = deck
        else:
            s["deck"] = make_deck(room.rng())
        s["board"] = []
        s["street"] = 0
        s["pot"] = 0
        s["bets"] = {p.key: 0 for p in room.players}
        s["committed"] = {p.key: 0 for p in room.players}
        s["hole"] = {}
        for p in room.players:
            if s["stacks"].get(p.key, 0) > 0:
                s["hole"][p.key] = [s["deck"].pop(), s["deck"].pop()]
        # one player left with chips → the table is theirs
        alive = [k for k in s["hole"]]
        if len(alive) <= 1:
            s["done"] = True
            out = [f"🏁 the table belongs to "
                   f"{room.player(alive[0]).name if alive else 'no one'}."]
            return out
        # blinds: house small, human big (human acts first)
        house = [p for p in room.players if p.is_ai][0]
        human = [p for p in room.players if not p.is_ai][0]
        for key, amt in ((house.key, s["blind"]), (human.key,
                                                   s["blind"] * 2)):
            if s["stacks"].get(key, 0) > 0:
                pay = min(amt, s["stacks"][key])
                s["stacks"][key] -= pay
                s["bets"][key] += pay
                s["pot"] += pay
                s["committed"][key] += pay
        out = [f"hand {s['hand']} — blinds 2/4. your cards: "
               f"**{human_hole(room)}**"]
        if s["stacks"].get(human.key, 0) <= 0:
            # the human went all-in posting the blinds — the house
            # answers immediately, no human move is possible
            out.append("you're all-in from the blinds.")
            out.extend(self._house_act(room))
            if house.key not in s["hole"]:
                s["stacks"][human.key] += s["pot"]
                out.append(f"you take the {s['pot']} pot.")
                s["pot"] = 0
                out.extend(self._deal(room))
                return out
            out.extend(self._advance_street(room))
            return out
        s["to_act"] = human.key
        return out

    def _everyone_all_in(self, s: dict) -> bool:
        return all(s["stacks"].get(k, 0) <= 0 for k in s["hole"])

    def _advance_street(self, room: Room) -> list[str]:
        s = room.state
        for p in room.players:
            s["bets"][p.key] = 0
        if s["street"] == 0:
            s["board"].extend([s["deck"].pop() for _ in range(3)])
            s["street"] = 1
            msgs = [f"the flop: {'  '.join(s['board'])}"]
        elif s["street"] == 1:
            s["board"].append(s["deck"].pop())
            s["street"] = 2
            msgs = [f"the turn: {s['board'][-1]}"]
        elif s["street"] == 2:
            s["board"].append(s["deck"].pop())
            s["street"] = 3
            msgs = [f"the river: {s['board'][-1]}"]
        else:
            return self._showdown(room)
        if self._everyone_all_in(s):
            # nobody can bet more — run the board out to showdown
            while len(s["board"]) < 5:
                s["board"].append(s["deck"].pop())
            msgs.append("everyone is all-in — the board runs out.")
            return self._showdown(room)
        human = [p for p in room.players if not p.is_ai][0]
        house = [p for p in room.players if p.is_ai][0]
        if s["stacks"].get(human.key, 0) <= 0:
            # the human is all-in: the house gets a free action on each
            # remaining street, then we roll on
            msgs.extend(self._house_act(room))
            return self._advance_street(room)
        s["to_act"] = human.key
        return msgs

    def _showdown(self, room: Room) -> list[str]:
        s = room.state
        out = ["— showdown —"]
        scores = {}
        for p in room.players:
            if p.key not in s["hole"]:
                continue
            cards = s["hole"][p.key] + s["board"]
            scores[p.key] = best7(cards)
            out.append(f"  {p.name}: [{ ' '.join(s['hole'][p.key]) }] "
                       f"→ {_hand_name(scores[p.key])}")
        top = max(scores.values())
        winners = [k for k, v in scores.items() if v == top]
        # achievement tracking: the human's best made hand this game
        # (rank 8 = straight flush … 4 = straight, 0 = high card)
        for p in room.players:
            if not p.is_ai and p.key in scores:
                best = max(s.get("human_best_rank", 0), scores[p.key][0])
                s["human_best_rank"] = best
        # side pots: each player only wins up to what they committed,
        # surplus returns to its owner
        pays: dict[str, int] = {}
        for k in s["committed"]:
            contested = min(s["committed"].values())
            pays[k] = s["committed"][k] - contested
        for k in winners:
            contested = min(s["committed"].values()) * len(s["committed"])
            pays[k] += contested // len(winners)
        for k, amt in pays.items():
            s["stacks"][k] += amt
        out.append(f"pot {s['pot']} → " + ", ".join(
            f"{room.player(k).name if room.player(k) else k} "
            f"(+{pays.get(k, 0)})" for k in s["committed"]))
        # hand history: hole, board, result and pot, kept for the
        # 'history' move — the table's memory of the night.
        humans = [p for p in room.players if not p.is_ai]
        if humans and humans[0].key in scores:
            hk = humans[0].key
            result = "won" if hk in winners and len(winners) == 1 else \
                ("split" if hk in winners else "lost")
            s.setdefault("hand_history", []).append({
                "hand": int(s["hand"]),
                "hole": list(s["hole"].get(hk, [])),
                "board": list(s["board"]),
                "made": _hand_name(scores[hk]),
                "result": result, "pot": int(s["pot"])})
        for p in room.players:
            if s["stacks"][p.key] <= 0:
                out.append(f"{p.name} is out of chips.")
        if all(s["stacks"][p.key] <= 0 for p in room.players):
            s["done"] = True
            out.append("🏁 the table is empty.")
        else:
            out.extend(self._deal(room))
        return out

    # ── betting ──────────────────────────────────────────────────────
    def _to_call(self, s: dict, key: str) -> int:
        return max(s["bets"].values()) - s["bets"].get(key, 0)

    def _house_strength(self, s: dict, key: str) -> float:
        if key not in s["hole"] or len(s["board"]) < 3:
            return 0.45  # pre-flop: unknown, play it tight
        sc = best7(s["hole"][key] + s["board"])
        # rank 0..8 → 0.2..0.95
        return 0.2 + sc[0] * 0.095

    def _house_act(self, room: Room) -> list[str]:
        s = room.state
        house = [p for p in room.players if p.is_ai][0]
        hk = house.key
        if s["stacks"][hk] <= 0 or hk not in s["hole"]:
            return []
        call = self._to_call(s, hk)
        strength = self._house_strength(s, hk)
        rng = room.rng()
        out = []
        if call <= 0:
            if strength >= 0.78 and s["stacks"][hk] >= 4:
                amt = min(4 + int(strength * 20), s["stacks"][hk])
                s["stacks"][hk] -= amt
                s["bets"][hk] += amt
                s["pot"] += amt
                s["committed"][hk] += amt
                out.append(f"the house bets {amt}.")
            else:
                out.append("the house checks.")
        else:
            # pot odds vs hand strength, with a little variance
            edge = strength - 0.5
            if edge < 0.05 and call > 6:
                out.append("the house folds.")
                s["hole"].pop(hk, None)
                return out
            pay = min(call, s["stacks"][hk])
            s["stacks"][hk] -= pay
            s["bets"][hk] += pay
            s["pot"] += pay
            s["committed"][hk] += pay
            if pay < call:
                out.append(f"the house is all-in for {pay}.")
            else:
                out.append(f"the house calls {pay}.")
        return out

    def _equity(self, room: Room) -> str:
        # Monte Carlo equity: 200 simulated runouts against a random
        # opponent hole, fixed seed so the number is stable for the
        # hand. The opponent's cards are unknown — that's the point.
        s = room.state
        humans = [p for p in room.players if not p.is_ai]
        if not humans:
            return "no hand in play."
        hole = s.get("hole", {}).get(humans[0].key) or []
        if len(hole) != 2:
            return "no hand in play — wait for the deal."
        deck = list(s.get("deck") or [])
        board = list(s.get("board") or [])
        rng = random.Random(1234)
        wins = ties = 0
        trials = 200
        for _ in range(trials):
            d = list(deck)
            rng.shuffle(d)
            if len(d) < 2:
                break
            opp = [d.pop(), d.pop()]
            b = list(board)
            while len(b) < 5 and d:
                b.append(d.pop())
            mine = best7(hole + b)
            theirs = best7(opp + b)
            if mine > theirs:
                wins += 1
            elif mine == theirs:
                ties += 1
        return (f"🎲 odds over {trials} runouts: you win "
                f"{wins / trials:.0%} · tie {ties / trials:.0%} · "
                f"lose {(trials - wins - ties) / trials:.0%}.")

    def _history_line(self, room: Room) -> list[str]:
        hist = room.state.get("hand_history") or []
        if not hist:
            return ["no hands finished yet — the history starts at the "
                    "first showdown."]
        lines = ["📜 hand history (latest first):"]
        for h in reversed(hist[-5:]):
            lines.append(f"  hand {h['hand']}: "
                         f"{' '.join(h['hole'])} on "
                         f"{' '.join(h['board'])} — {h['made']}, "
                         f"{h['result']}, pot {h['pot']}.")
        return lines

    def describe_options(self, room) -> list[str]:
        # amounts stay typed — a bare 'bet' button would bet the
        # whole stack, so the buttons are the three safe verbs.
        s = room.state
        call = self._to_call(s, room.current.key) \
            if room.current else 0
        if call > 0:
            return ["call", "fold", "allin", "odds", "history"]
        return ["check", "fold", "allin", "odds", "history"]

    def on_move(self, room, player, text, mind):
        s = room.state
        if s.get("done"):
            return ["the table is closed."]
        t0 = text.strip().lower()
        # informational moves: they never cost a turn.
        if t0 == "odds":
            return [self._equity(room)]
        if t0 == "history":
            return self._history_line(room)
        if s.get("to_act") != player.key:
            return ["wait for the house to answer."]
        human = player
        hk_human = human.key
        t = text.strip().lower()
        call = self._to_call(s, hk_human)
        out: list[str] = []
        if s["stacks"][hk_human] <= 0:
            return ["you're out of chips."]
        if t in {"check", "call", "c"} and call == 0:
            out.append("you check.")
        elif t in {"check", "call", "c"} and call > 0:
            pay = min(call, s["stacks"][hk_human])
            s["stacks"][hk_human] -= pay
            s["bets"][hk_human] += pay
            s["pot"] += pay
            s["committed"][hk_human] += pay
            out.append(f"you call {pay}.")
        elif t in {"fold", "f"}:
            out.append("you fold.")
            s["hole"].pop(hk_human, None)
            house = [p for p in room.players if p.is_ai][0]
            s["stacks"][house.key] += s["pot"]
            out.append(f"the house takes the {s['pot']} pot.")
            s["pot"] = 0
            out.extend(self._deal(room))
            return out
        else:
            m = re.match(r"^(?:bet|raise|b|r|allin|all-in)\s*(\d*)$", t)
            if not m:
                return ["'check' · 'bet <n>' · 'call' · 'fold' · 'allin'."]
            amt = int(m.group(1)) if m.group(1) else \
                s["stacks"][hk_human]
            add = amt - s["bets"].get(hk_human, 0)
            if add <= 0:
                return ["that's less than your current bet."]
            pay = min(add, s["stacks"][hk_human])
            s["stacks"][hk_human] -= pay
            s["bets"][hk_human] += pay
            s["pot"] += pay
            s["committed"][hk_human] += pay
            if s["stacks"][hk_human] <= 0:
                s["human_allin"] = True
            out.append(f"you bet {pay}." + (" all-in!" if s.get("human_allin") else ""))
        # house answers
        house = [p for p in room.players if p.is_ai][0]
        if house.key in s["hole"] and s["stacks"].get(house.key, 0) > 0:
            out.extend(self._house_act(room))
        # house folded?
        if house.key not in s["hole"]:
            s["stacks"][hk_human] += s["pot"]
            out.append(f"you take the {s['pot']} pot.")
            s["pot"] = 0
            out.extend(self._deal(room))
            return out
        # even bets, or the all-in side can't answer → next street
        even = len(set(s["bets"].values())) <= 1
        if even or self._everyone_all_in(s) or \
                s["stacks"].get(house.key, 0) <= 0:
            out.extend(self._advance_street(room))
        else:
            s["to_act"] = hk_human
            out.append("your move again.")
        return out

    def ai_turn(self, room, mind):
        return []  # the house acts inside every human move

    def is_over(self, room):
        return room.state.get("done", False)

    def winner(self, room):
        s = room.state
        stacks = {p.key: s["stacks"].get(p.key, 0) for p in room.players}
        alive = [k for k, v in stacks.items() if v > 0]
        if len(alive) == 1:
            return room.player(alive[0])
        if not alive:
            return "draw"
        return None

    def score(self, room, player):
        return int(room.state.get("stacks", {}).get(player.key, 0)) - 200

    def _cash_out(self, room, player, purse) -> tuple[int, int]:
        """Credit the player's live stack back to the purse.  A
        hand still in flight is voided: the player's own unresolved
        stake (their committed chips) comes back with the stack —
        the house's committed chips were never the player's money.
        Returns (cash, net)."""
        s = room.state
        cash = int(s.get("stacks", {}).get(player.key, 0))
        if not s.get("done"):
            cash += int(s.get("committed", {}).get(player.key, 0))
        if cash > 0:
            purse.credit(player, cash, "poker cash-out")
        net = cash - int(s["buyin"][player.key])
        s.setdefault("wager_settled", {})[player.key] = net
        # the reason rides with the per-player guard (slice 189):
        # it is computed here — the one place both wager_settle
        # and wager_leave cash out through — so a second settle
        # that hits the guard re-issues it instead of the
        # generic "poker wager".
        buyin = int(s["buyin"][player.key])
        if net > 0:
            why = f"poker cashed out {cash} on a {buyin} buy-in"
        elif net == 0:
            why = "poker — buy-in walked away even"
        else:
            why = "poker buy-in lost at the table"
        s.setdefault("wager_why", {})[player.key] = why
        return cash, net

    def wager_settle(self, room, player):
        s = room.state
        purse = table_purse(room)
        if purse is None or player.is_ai:
            return None
        settled = s.get("wager_settled", {})
        if player.key in settled:
            return (int(settled[player.key]),
                    (s.get("wager_why") or {}).get(player.key)
                    or "poker wager")
        if player.key not in s.get("buyin", {}):
            return None
        _cash, net = self._cash_out(room, player, purse)
        return (net, (s.get("wager_why") or {}).get(player.key)
                or "poker wager")

    def wager_leave(self, room, player):
        s = room.state
        purse = table_purse(room)
        if purse is None or player.is_ai:
            return None
        if player.key in s.get("wager_settled", {}):
            return None
        if player.key not in s.get("buyin", {}):
            return None
        cash, _net = self._cash_out(room, player, purse)
        return (f"💰 {player.name} cashes out {cash} chips from "
                "the poker table.")

    def describe_state(self, room):
        s = room.state
        board = " ".join(s.get("board", [])) or "— (pre-flop)"
        return (f"hand {s.get('hand', 0)} · pot {s.get('pot', 0)} · "
                f"board: {board} · "
                f"street {'preflop flop turn river'.split()[s.get('street', 0) % 4]}")


def human_hole(room: Room) -> str:
    s = room.state
    for p in room.players:
        if not p.is_ai and p.key in s.get("hole", {}):
            return " ".join(s["hole"][p.key])
    return "??"


# ── 2. tic-tac-toe (perfect-play house) ──────────────────────────────────────

def _ttt_win(board: tuple[str, ...], n: int = 3, k: int = 3) -> str:
    """The winner of an n×n board with k-in-a-row, or "".

    Lines are generated, not hard-coded, so the 4×4 variant (k=4)
    works with the same code as the 3×3 board."""
    lines: list[tuple[int, ...]] = []
    for r in range(n):
        for c in range(n - k + 1):
            lines.append(tuple(r * n + c + d for d in range(k)))
    for c in range(n):
        for r in range(n - k + 1):
            lines.append(tuple((r + d) * n + c for d in range(k)))
    for r in range(n - k + 1):
        for c in range(n - k + 1):
            lines.append(tuple((r + d) * n + c + d for d in range(k)))
            lines.append(tuple((r + d) * n + c + k - 1 - d
                               for d in range(k)))
    for line in lines:
        first = board[line[0]]
        if first and all(board[i] == first for i in line):
            return first
    return ""


def _ttt_minimax(board: list[str], turn: str, me: str,
                 depth: int, n: int = 3, k: int = 3) -> tuple[int, int]:
    """Return (score, move). score: +10-depth win for me, -10+depth loss,
    0 draw. The house plays ``me``; it never loses. True minimax: our
    nodes maximize, the opponent's nodes minimize."""
    winner = _ttt_win(tuple(board), n, k)
    if winner == me:
        return 10 - depth, -1
    if winner:
        return -10 + depth, -1
    if all(board):
        return 0, -1
    if turn == me:
        best = (-99, -1)
        for i, cell in enumerate(board):
            if cell:
                continue
            board[i] = turn
            sc, _ = _ttt_minimax(board, "O" if turn == "X" else "X",
                                 me, depth + 1, n, k)
            board[i] = ""
            if sc > best[0]:
                best = (sc, i)
        return best
    best = (99, -1)
    for i, cell in enumerate(board):
        if cell:
            continue
        board[i] = turn
        sc, _ = _ttt_minimax(board, "O" if turn == "X" else "X",
                             me, depth + 1, n, k)
        board[i] = ""
        if sc < best[0]:
            best = (sc, i)
    return best


class TicTacToeGame(MultiGame):
    name = "ttt"
    description = "tic-tac-toe vs the house — perfect on normal+"
    min_players = 1
    max_players = 2
    ai_seats = 1
    move_timeout = 60
    difficulties = DIFFICULTY_LEVELS
    rules = ("3×3, you are X, the house is O. Say a square 1–9 (or "
             "'c' center, 'c1'–'c3' corners, 'e1'–'e4' edges). On "
             "normal and up the house plays perfect minimax: the best "
             "you can do is a draw. On easy it blunders sometimes — "
             "beating it is the legend. /game ttt [easy|normal|hard|expert]. "
             "An Oracle (/game shop) suggests the best square; a "
             "Second Chance undoes your last move ('undo'). Variants: "
             "/game ttt 4x4 (4×4, 4-in-a-row), misere (completing a "
             "line LOSES), series (best of 3 boards, first to 2).")

    #: 4×4, misère and best-of-3 series.
    variants = {
        "4x4": "4×4 board, 4-in-a-row",
        "misere": "completing a line loses — force the house to do it",
        "series": "best of 3 boards, first to 2",
    }

    def new_state(self, rng: random.Random,
                  difficulty: str = "normal",
                  variant: str = "") -> dict[str, Any]:
        variant = (variant or "").strip().lower()
        n = 4 if variant == "4x4" else 3
        k = 4 if variant == "4x4" else 3
        board = [""] * (n * n)
        return {"board": board, "turn": "X", "over": False,
                "winner": "", "moves": 0,
                "difficulty": normalize_difficulty(difficulty),
                "history": [], "variant": variant, "n": n, "k": k,
                "series": {"X": 0, "O": 0, "target": 2,
                           "round": 1} if variant == "series" else None}

    def describe_options(self, room) -> list[str]:
        return [str(i + 1) for i, cell in
                enumerate(room.state["board"]) if not cell]

    def _snapshot(self, room) -> None:
        """Board snapshot before a placement — the take-back record
        for a Second Chance undo."""
        s = room.state
        s.setdefault("history", []).append({
            "board": list(s["board"]), "turn": s["turn"],
            "moves": s["moves"]})

    def _house_move(self, room: Room) -> int:
        """The house's square: perfect minimax on normal+, a blundering
        house on easy (35% random legal move — beatable, but it still
        takes its wins). On 4×4 minimax is too expensive, so the house
        plays win/block/centre heuristics; in misère it avoids
        completing a line and shrinks the opponent's safe replies."""
        s = room.state
        n = int(s.get("n", 3))
        k = int(s.get("k", 3))
        variant = s.get("variant") or ""
        open_squares = [i for i, c in enumerate(s["board"]) if not c]
        if not open_squares:
            return -1
        if (self.difficulty(room) == "easy"
                and self.rng(room).random() < 0.35):
            return self.rng(room).choice(open_squares)
        if variant == "misere":
            # avoid completing a line; among safe moves, pick the one
            # that leaves the opponent the fewest safe replies.
            def safe_moves(board):
                out = []
                for i, c in enumerate(board):
                    if c:
                        continue
                    board[i] = "X"
                    if _ttt_win(tuple(board), n, k) != "X":
                        out.append(i)
                    board[i] = ""
                return out

            best, best_safe = None, None
            for i in open_squares:
                trial = list(s["board"])
                trial[i] = "O"
                if _ttt_win(tuple(trial), n, k) == "O":
                    continue  # completing a line loses
                replies = safe_moves(trial)
                if best is None or len(replies) < best_safe:
                    best, best_safe = i, len(replies)
            if best is not None:
                return best
            return open_squares[0]
        if n == 4:
            # win if possible, block if needed, else take a centre
            # square, else a random open one.
            move = self._heuristic_move(list(s["board"]), "O", n, k)
            if move >= 0:
                return move
            return self.rng(room).choice(open_squares)
        _sc, move = _ttt_minimax(list(s["board"]), "O", "O", 0, n, k)
        return move

    @staticmethod
    def _heuristic_move(board: list[str], turn: str, n: int,
                        k: int) -> int:
        """Win/block/centre for the side to move — the 4×4 oracle
        and the house share it, so the Oracle suggests YOUR best
        square, not the house's."""
        open_squares = [i for i, c in enumerate(board) if not c]
        if not open_squares:
            return -1
        foe = "O" if turn == "X" else "X"
        for mark in (turn, foe):
            for i in open_squares:
                trial = list(board)
                trial[i] = mark
                if _ttt_win(tuple(trial), n, k) == mark:
                    return i
        if n == 4:
            centre = [i for i in (5, 6, 9, 10) if not board[i]]
            if centre:
                return centre[0]
        return open_squares[0]

    def setup(self, room, mind):
        variant = room.state.get("variant") or ""
        n = int(room.state.get("n", 3))
        tag = ""
        if variant == "4x4":
            tag = " — 4×4, 4-in-a-row (squares 1–16)"
        elif variant == "misere":
            tag = " — misère: completing a line LOSES"
        elif variant == "series":
            tag = " — series: best of 3 boards, first to 2"
        return (f"tic-tac-toe{tag} — you're ❌, the house is ⭕. "
                f"say a numbered square.\n" + self._board_text(room))

    def _board_text(self, room: Room) -> str:
        n = int(room.state.get("n", 3))
        if n != 3:
            b = room.state["board"]
            rows = []
            for r in range(n):
                cells = [b[r * n + j] or "·" for j in range(n)]
                rows.append(" | ".join(cells))
            return "  " + "\n  ".join(rows)
        from ..boards import render_board

        text = render_board("ttt", room.state)
        if text is not None:
            return text
        b = room.state["board"]
        rows = []
        for i in (0, 3, 6):
            cells = [b[i + j] or "·" for j in range(3)]
            rows.append(" | ".join(cells))
        return "  " + "\n  ".join(rows)

    @staticmethod
    def _seat_mark(room: Room, player: Player) -> str | None:
        """The mark a seat plays: seat 0 is X, seat 1 is O."""
        for i, seated in enumerate(room.players):
            if seated.key == player.key:
                return "X" if i == 0 else "O"
        return None

    def _duel_move(self, room: Room, p: Player, text: str) -> list[str]:
        """Two-human tic-tac-toe (relay duels, group tables): each
        seat plays its own mark and nobody plays for the other side
        — the solo flow's built-in house reply must NOT fire."""
        s = room.state
        if s["over"]:
            return ["the board is done."]
        mark = self._seat_mark(room, p)
        if mark is None:
            return ["you're not at this table."]
        if s["turn"] != mark:
            return [f"waiting on {'X' if mark == 'O' else 'O'}."]
        idx = self._parse_square(text)
        if idx is None or not 0 <= idx < len(s["board"]):
            return [f"a square 1–{len(s['board'])}."]
        if s["board"][idx]:
            return [f"square {idx+1} is taken."]
        self._snapshot(room)
        s["board"][idx] = mark
        s["moves"] += 1
        glyph = "❌" if mark == "X" else "⭕"
        out = [f"{p.name} takes {idx+1} {glyph}.", self._board_text(room)]
        if self._finish(room):
            if s.get("msg"):
                out.append(s["msg"])
            return out
        s["turn"] = "O" if mark == "X" else "X"
        return out

    @staticmethod
    def _parse_square(text: str) -> int | None:
        t = text.strip().lower()
        m = re.match(r"^(\d{1,2})$", t)
        if m:
            return int(m.group(1)) - 1
        if t in {"c", "center", "5"}:
            return 4
        if t in {"c1", "1"}:
            return 0
        if t in {"c3", "3"}:
            return 8
        return None

    def _human_move(self, room: Room, p: Player, text: str) -> list[str]:
        s = room.state
        t = text.strip().lower()
        if t == "oracle":
            # 🔮 Oracle: perfect minimax suggests the best square
            # for whoever is to move — a hint, not a move. On 4×4
            # minimax is too expensive, so the Oracle suggests the
            # win/block heuristic instead.
            if s.get("over"):
                return ["the board is done."]
            if not spend_mirrored_item(room, p, "oracle"):
                return ["no Oracle — buy one with "
                        "'/game shop buy oracle' (🪙 250)."]
            n = int(s.get("n", 3))
            k = int(s.get("k", 3))
            if n == 4:
                # the Oracle suggests the best square for whoever is
                # to move — on 4×4 that's the win/block heuristic,
                # played from the current turn's side, not the house's.
                move = self._heuristic_move(list(s["board"]),
                                            s["turn"], n, k)
                if move < 0:
                    return ["no move left to suggest."]
                return [f"🔮 the Oracle suggests square {move + 1}."]
            _sc, move = _ttt_minimax(list(s["board"]), s["turn"],
                                     s["turn"], 0, n, k)
            if move < 0:
                return ["no move left to suggest."]
            return [f"🔮 the Oracle suggests square {move + 1}."]
        if t == "undo":
            # Second Chance: rewind the last placement (in solo play
            # the snapshot is from before your move, so the house's
            # reply to it rewinds too).
            if not spend_mirrored_item(room, p, "second_chance"):
                return ["no Second Chance — buy one with "
                        "'/game shop buy second_chance' (🪙 150)."]
            hist = s.setdefault("history", [])
            if not hist:
                return ["nothing to undo yet — play a square first."]
            snap = hist.pop()
            s["board"] = list(snap["board"])
            s["turn"] = snap["turn"]
            s["moves"] = snap["moves"]
            s["over"] = False
            s["winner"] = ""
            return ["↩️ your last move is undone.",
                    self._board_text(room)]
        if len(room.humans) >= 2:
            return self._duel_move(room, p, text)
        if s["over"]:
            return ["the board is done."]
        if s["turn"] != "X":
            return ["the house is thinking."]
        idx = self._parse_square(text)
        if idx is None or not 0 <= idx < len(s["board"]):
            return [f"a square 1–{len(s['board'])}."]
        if s["board"][idx]:
            return [f"square {idx+1} is taken."]
        self._snapshot(room)
        s["board"][idx] = "X"
        s["moves"] += 1
        out = [f"you take {idx+1}.", self._board_text(room)]
        if self._finish(room):
            if s.get("msg"):
                out.append(s["msg"])
            return out
        # house replies
        move = self._house_move(room)
        s["board"][move] = "O"
        s["moves"] += 1
        out.append(f"house takes {move+1}.")
        out.append(self._board_text(room))
        if self._finish(room):
            if s.get("msg"):
                out.append(s["msg"])
            return out
        return out

    def _finish(self, room: Room) -> bool:
        s = room.state
        n = int(s.get("n", 3))
        k = int(s.get("k", 3))
        variant = s.get("variant") or ""
        w = _ttt_win(tuple(s["board"]), n, k)
        duel = len(room.humans) >= 2
        if w and variant == "misere":
            # misère: completing a line LOSES — the completer's
            # opponent takes the board.
            w = "O" if w == "X" else "X"
        if w:
            series = s.get("series")
            if series is not None and not s.get("over"):
                series[w] = int(series.get(w, 0)) + 1
                if series[w] < int(series.get("target", 2)):
                    # the board is won but the series isn't — reset
                    # the board and play the next round.
                    series["round"] = int(series.get("round", 1)) + 1
                    s["board"] = [""] * (n * n)
                    s["turn"] = "X"
                    s["moves"] = 0
                    s["winner"] = ""
                    s["msg"] = (f"🏁 board {series['round'] - 1} goes to "
                                f"{'X' if w == 'X' else 'O'} "
                                f"({series['X']}-{series['O']} in the "
                                "series). next board — "
                                f"{self._board_text(room)}")
                    return True
            s["over"] = True
            s["winner"] = w
            if duel:
                victor = room.players[0] if w == "X" else room.players[1]
                s["msg"] = f"🏁 {victor.name} wins."
            else:
                s["msg"] = "🏁 " + (
                    "you win. the legend is true." if w == "X"
                    else "the house wins. perfect play.")
            if series is not None:
                s["msg"] += (f" series {series['X']}-{series['O']}.")
            return True
        if all(s["board"]):
            series = s.get("series")
            if series is not None and not s.get("over"):
                # a drawn board in a series is a replay, not an end:
                # no point either way, fresh board, series continues.
                series["round"] = int(series.get("round", 1)) + 1
                s["board"] = [""] * (n * n)
                s["turn"] = "X"
                s["moves"] = 0
                s["winner"] = ""
                s["msg"] = (f"🏁 board {series['round'] - 1} is a draw "
                            f"({series['X']}-{series['O']} in the "
                            f"series). next board — "
                            f"{self._board_text(room)}")
                return True
            s["over"] = True
            s["winner"] = "draw"
            s["msg"] = ("🏁 a draw." if duel else
                        "🏁 a draw — the best the perfect house allows.")
            return True
        return False

    def on_move(self, room, player, text, mind):
        return self._human_move(room, player, text)

    def ai_turn(self, room, mind):
        return []

    def is_over(self, room):
        return room.state.get("over", False)

    def winner(self, room):
        s = room.state
        if not s.get("over"):
            return None
        if s.get("winner") == "draw":
            return "draw"
        if s.get("winner") == "X":
            humans = [p for p in room.players if not p.is_ai]
            return humans[0] if humans else None
        # O: in a duel the second seat is a human, not the house.
        if len(room.players) > 1 and not room.players[1].is_ai:
            return room.players[1]
        return Player(key="ai:ttt", platform="ai", name="The House",
                      is_ai=True)

    def score(self, room, player):
        s = room.state
        if player.is_ai:
            return 0
        if len(room.humans) >= 2:
            # duel: only the winning seat scores the win
            mark = self._seat_mark(room, player)
            if s.get("winner") == "draw":
                return 15
            if mark is not None and s.get("winner") == mark:
                base = 50
                # series: each board you took pays +25.
                series = s.get("series") or {}
                base += 25 * int(series.get(mark, 0) or 0)
                return base
            return 0
        if s.get("winner") == "X":
            # beating the perfect house (normal+) is legendary; on easy
            # it's still an achievement — faster wins pay more.
            base = 100 if self.difficulty(room) != "easy" else 25
            speed = max(0, 9 - s.get("moves", 9)) * 2
            series = s.get("series") or {}
            base += 25 * int(series.get("X", 0) or 0)
            return base + speed
        if s.get("winner") == "draw":
            # holding the perfect house to a draw is the ceiling on
            # normal+ — worth real points.
            return 15
        return 0

    def describe_state(self, room):
        s = room.state
        return f"move {s['moves']} · " + self._board_text(room)


# ── 3. bulls & cows ──────────────────────────────────────────────────────────

# all 4-digit codes with distinct digits: P(10,4) = 5040
_ALL_CODES: tuple[str, ...] = tuple(
    "".join(p) for p in itertools.permutations("0123456789", 4))


@lru_cache(maxsize=1)
def _bulls_opening_guess() -> str:
    """The single best first guess for a distinct-digit 4-digit code,
    found once by an information heuristic: the guess whose expected
    response distribution is flattest over a sample of the space."""
    sample = _ALL_CODES[::20]  # 252 evenly spaced candidates
    best, best_cost = "", float("inf")
    for g in _ALL_CODES:
        buckets: dict[tuple[int, int], int] = {}
        for c in sample:
            b, w = _score_pair(g, c)
            buckets[(b, w)] = buckets.get((b, w), 0) + 1
        cost = sum(v * v for v in buckets.values())
        if cost < best_cost:
            best, best_cost = g, cost
    return best


def _score_pair(guess: str, secret: str) -> tuple[int, int]:
    bulls = sum(1 for g, s in zip(guess, secret) if g == s)
    cows = sum(1 for g in guess if g in secret) - bulls
    return bulls, cows


def _bulls_solve(secret: str, max_guesses: int = 12) -> tuple[str, int]:
    """Crack ``secret`` with candidate elimination. Returns
    (final_guess, guesses_used). Deterministic: after the smart opening
    the house always plays the first remaining candidate."""
    candidates = list(_ALL_CODES)
    guess = _bulls_opening_guess()
    for n in range(1, max_guesses + 1):
        if guess == secret:
            return guess, n
        b, w = _score_pair(guess, secret)
        candidates = [c for c in candidates
                      if _score_pair(guess, c) == (b, w)]
        guess = candidates[0]
    return guess, max_guesses


class BullsCowsGame(MultiGame):
    name = "bulls"
    description = "bulls & cows — crack the house's code, it cracks yours"
    min_players = 1
    max_players = 2
    ai_seats = 1
    move_timeout = 90
    #: the daily code: the same code for everyone, all day.
    supports_daily = True
    rules = ("I'm thinking of a 4-digit code, no repeated digits. Guess "
             "with '1234'-style moves: a bull = right digit right "
             "place, a cow = right digit wrong place. 12 guesses. "
             "Optional: 'set <digits>' locks your code, and when the "
             "game ends the house cracks it with real "
             "candidate-elimination — fewest guesses wins. /game bulls "
             "daily is today's shared code — same code for everyone, "
             "and the daily streak is on the line.")

    def new_state(self, rng: random.Random,
                  daily: bool = False) -> dict[str, Any]:
        def code():
            return _ALL_CODES[rng.randrange(len(_ALL_CODES))]
        # daily: the code is deterministic from the day, so every
        # table cracks the same code.
        if daily:
            from ..deepening import daily_day, daily_seed
            day = daily_day()
            house_code = _ALL_CODES[daily_seed("bulls", day)
                                    % len(_ALL_CODES)]
            return {"house_code": house_code, "human_code": None,
                    "guesses": 0, "max_guesses": 12, "done": False,
                    "house_guesses": None, "settled": False,
                    "daily": True, "daily_day": day}
        return {"house_code": code(), "human_code": None,
                "guesses": 0, "max_guesses": 12, "done": False,
                "house_guesses": None, "settled": False, "daily": False}

    def setup(self, room, mind):
        daily = (" — today's shared code, same for everyone"
                 if room.state.get("daily") else "")
        return ("bulls & cows — a 4-digit code, no repeats. guess it "
                f"(12 tries){daily}. 'set <digits>' locks your code so "
                "I can crack it back.")

    def on_move(self, room, player, text, mind):
        s = room.state
        if s.get("settled"):
            return ["the game is settled."]
        if s.get("done"):
            return self._settle(room)
        t = text.strip().lower()
        m = re.match(r"^set\s+(\d{4})$", t)
        if m:
            if len(set(m.group(1))) != 4:
                return ["no repeated digits."]
            s["human_code"] = m.group(1)
            return [f"your code is locked: {m.group(1)}. crack mine "
                    "before I crack yours."]
        guess = re.sub(r"\D", "", t)
        if len(guess) != 4 or len(set(guess)) != 4:
            return ["a 4-digit number, no repeated digits."]
        s["guesses"] += 1
        bulls, cows = _score_pair(guess, s["house_code"])
        out = [f"guess {guess}: **{bulls} bulls, {cows} cows** "
               f"({s['guesses']}/{s['max_guesses']})"]
        if bulls == 4:
            s["done"] = True
        elif s["guesses"] >= s["max_guesses"]:
            s["done"] = True
            out.append(f"out of guesses — the code was "
                       f"**{s['house_code']}**.")
        if s["done"]:
            out.extend(self._settle(room))
        return out

    def _settle(self, room: Room) -> list[str]:
        s = room.state
        if s.get("settled"):
            return []
        s["settled"] = True
        out = []
        human_cracked = s["guesses"] < s["max_guesses"]
        if s.get("human_code"):
            _, used = _bulls_solve(s["human_code"])
            s["house_guesses"] = used
            out.append(f"the house cracks your code in **{used}** "
                       "guesses.")
            if human_cracked:
                if s["guesses"] < used:
                    out.append("🏁 you win — fewer guesses.")
                elif s["guesses"] > used:
                    out.append("🏁 the house wins — fewer guesses.")
                else:
                    out.append("🏁 dead heat — a draw.")
            else:
                out.append("🏁 the house wins — your code fell.")
        else:
            if human_cracked:
                out.append("🏁 you win — code cracked, and you never "
                           "gave me one.")
            else:
                out.append("🏁 the house wins — the code held.")
        return out

    def describe_options(self, room) -> list[str]:
        # real moves: fresh candidate codes from the same pool the
        # house's code was drawn from — a button IS a guess — plus
        # the lock-your-code move while no code is locked.
        s = room.state
        opts: list[str] = []
        if not s.get("human_code"):
            opts.append("set 1234")
        seen = set()
        rng = room.rng()
        for _ in range(5):
            code = _ALL_CODES[rng.randrange(len(_ALL_CODES))]
            if code not in seen:
                seen.add(code)
                opts.append(code)
        return opts[:6]

    def ai_turn(self, room, mind):
        return []

    def is_over(self, room):
        return room.state.get("settled", False) or \
            (room.state.get("done") and not room.state.get("human_code"))

    def winner(self, room):
        s = room.state
        if not (s.get("settled") or s.get("done")):
            return None
        human_cracked = s.get("guesses", 99) < s["max_guesses"]
        house_g = s.get("house_guesses")
        if house_g is not None:
            if human_cracked and s["guesses"] < house_g:
                humans = [p for p in room.players if not p.is_ai]
                return humans[0] if humans else None
            if house_g < (s["guesses"] if human_cracked else
                          s["max_guesses"] + 1):
                return Player(key="ai:bulls", platform="ai",
                              name="The House", is_ai=True)
            return "draw"
        if human_cracked:
            humans = [p for p in room.players if not p.is_ai]
            return humans[0] if humans else None
        return Player(key="ai:bulls", platform="ai", name="The House",
                      is_ai=True)

    def score(self, room, player):
        s = room.state
        if s.get("settled") or s.get("done"):
            return max(0, s["max_guesses"] - s["guesses"])
        return 0

    def describe_state(self, room):
        s = room.state
        extra = f" · your code locked" if s.get("human_code") else \
            " · no code locked"
        return f"guesses {s['guesses']}/{s['max_guesses']}{extra}"


# ── 4. craps (pass bet) ──────────────────────────────────────────────────────

class CrapsGame(MultiGame):
    name = "craps"
    description = "full pass-bet craps — come-out, the point, seven-out"
    min_players = 1
    max_players = 3
    ai_seats = 1
    move_timeout = 90
    takes_wagers = True

    #: the buy-in: real coins escrowed from the purse at setup (or
    #: on joining), cashed back out at the live bank when the table
    #: closes or the player leaves.
    BUY_IN = 100
    #: provably fair: every roll is drawn from the committed sequence
    fair = True
    rules = ("You and the house each bank 100 chips, 10 per roll. "
             "Come-out roll: 7 or 11 wins, 2/3/12 loses, anything else "
             "sets the point. Then the point must land before a 7. "
             "Say 'roll'. 20 rolls or a broke bankroll closes the "
             "table. A hot hand pays: every consecutive winning roll "
             "adds +10% to the next win. /game craps side adds field "
             "side bets — 'field <n>' stakes 5 chips on the next roll "
             "landing exactly n (2/12 pay double).")

    #: side variant: field bets on the next roll.
    variants = {
        "side": "field side bets — 'field <n>' stakes 5 on the next roll",
    }

    def new_state(self, rng: random.Random,
                  variant: str = "") -> dict[str, Any]:
        return {"bank": {}, "phase": "comeout", "point": None,
                "rolls": 0, "done": False, "bet": 10, "history": [],
                # wager state: who bought in (key -> coins) and who
                # has been cashed out (key -> net)
                "buyin": {}, "wager_settled": {},
                "variant": variant or "", "field": {}, "hot": 0}

    def setup(self, room, mind):
        s = room.state
        purse = table_purse(room)
        humans = [p for p in room.players if not p.is_ai]
        if purse is not None:
            # check everyone first, then debit: a short stack at
            # the table aborts the start with nobody charged.
            for p in humans:
                if purse.balance(p) < self.BUY_IN:
                    raise ValueError(
                        f"craps buys in for 🪙 {self.BUY_IN} — "
                        f"{p.name} has {purse.balance(p)} in the "
                        f"{purse.name}. Earn coins with no stake "
                        "first — /game rps, /game trivia, /game wordle "
                        "and /game bingo all pay coins — then come back. "
                        "First-timers get starter coins on their first "
                        "casino try.")
            for p in humans:
                purse.debit(p, self.BUY_IN, "craps buy-in")
                s["buyin"][p.key] = self.BUY_IN
        for p in room.players:
            s["bank"][p.key] = self.BUY_IN
        side = (" — side bets on: 'field <n>' stakes 5 on the next "
                "roll" if s.get("variant") == "side" else "")
        text = ("craps — 100 chips each, 10 per roll. say 'roll'. "
                "come-out: 7/11 win, 2/3/12 lose, else the point is "
                f"set.{side} hot hands pay +10% per win in a row.")
        bal = _balance_line(room)
        return text + (f"\n{bal}" if bal else "")

    def on_join(self, room, player, mind):
        s = room.state
        if player.is_ai or player.key in s.get("bank", {}):
            return None
        purse = table_purse(room)
        if purse is None:
            s["bank"][player.key] = self.BUY_IN
            return (f"🎲 {player.name} joins the craps table with "
                    f"{self.BUY_IN} chips.")
        if not purse.debit(player, self.BUY_IN, "craps buy-in"):
            # can't cover the buy-in: they watch — no bank entry,
            # so the rolls never move money for them either way.
            return (f"🎲 {player.name} is watching the craps table "
                    f"— the buy-in is 🪙 {self.BUY_IN} and their "
                    f"balance is {purse.balance(player)} in the "
                    f"{purse.name}. Earn coins with no stake first — "
                    "/game rps, /game trivia, /game wordle and "
                    "/game bingo all pay coins.")
        s["buyin"][player.key] = self.BUY_IN
        s["bank"][player.key] = self.BUY_IN
        return (f"🎲 {player.name} buys in for 🪙 {self.BUY_IN} "
                "and joins the craps table.")

    def describe_options(self, room) -> list[str]:
        if room.state.get("variant") == "side":
            return ["roll", "field 2", "field 7", "field 12"]
        return ["roll"]

    def on_move(self, room, player, text, mind):
        s = room.state
        if s.get("done"):
            return ["the table is closed."]
        # field side bet: stake 5 chips on the next roll landing
        # exactly n — resolved on the next roll, whatever the
        # main bet does.
        t = text.strip().lower()
        m = re.match(r"^field\s+(\d{1,2})$", t)
        if m:
            if s.get("variant") != "side":
                return ["field bets are on in /game craps side — "
                        "this table plays the plain pass bet."]
            n = int(m.group(1))
            if not 2 <= n <= 12:
                return ["field numbers are 2–12."]
            if s["bank"].get(player.key, 0) < 5:
                return ["a field bet stakes 5 chips — you're short."]
            s["bank"][player.key] -= 5
            s.setdefault("field", {})[player.key] = {"n": n, "stake": 5}
            return [f"🎲 {player.name} fields 5 on **{n}** — resolved "
                    "on the next roll. (2 and 12 pay double.)"]
        if t not in {"roll", "r", "go"}:
            return ["say 'roll' — or 'field <n>' on a side table."]
        fair = s.get("fair")
        if fair is not None:
            d1 = draw_int(fair, f"roll:{s['rolls'] + 1}:d1", 1, 6)
            d2 = draw_int(fair, f"roll:{s['rolls'] + 1}:d2", 1, 6)
        else:
            rng = room.rng()
            d1, d2 = rng.randint(1, 6), rng.randint(1, 6)
        total = d1 + d2
        s["rolls"] += 1
        s["history"].append(total)
        out = [f"🎲 {d1}+{d2} = **{total}**"]
        won = lost = False
        if s["phase"] == "comeout":
            if total in (7, 11):
                won = True
                out.append("natural — you win.")
            elif total in (2, 3, 12):
                lost = True
                out.append("craps — you lose.")
            else:
                s["point"] = total
                s["phase"] = "point"
                out.append(f"point is **{total}** — roll it again "
                           "before a 7.")
        else:
            if total == s["point"]:
                won = True
                out.append(f"point made — {s['point']} lands, you "
                           "win.")
            elif total == 7:
                lost = True
                out.append("seven-out — the table eats the bet.")
            else:
                out.append(f"neither — point {s['point']} still "
                           "stands.")
        if won:
            # hot hand: every consecutive winning roll adds +10%
            # to the next win — the streak is the multiplier.
            gain = round(s["bet"] * (1 + 0.1 * int(s.get("hot", 0))))
            for k in s["bank"]:
                s["bank"][k] += gain
            s["hot"] = int(s.get("hot", 0)) + 1
            if gain > s["bet"]:
                out.append(f"🔥 hot hand ×{1 + 0.1 * (s['hot'] - 1):.1f} — "
                           f"the win pays {gain}.")
        elif lost:
            for k in s["bank"]:
                s["bank"][k] = max(0, s["bank"][k] - s["bet"])
            s["hot"] = 0
        # field side bets resolve on this roll, whatever the main
        # bet did: hit the number and the stake comes back plus the
        # win (2 and 12 pay double).
        for key, fb in list((s.get("field") or {}).items()):
            if total == fb["n"]:
                mult = 2 if fb["n"] in (2, 12) else 1
                pay = fb["stake"] * (mult + 1)
                s["bank"][key] = int(s["bank"].get(key, 0)) + pay
                fp = room.player(key)
                out.append(f"🎲 field hit — {fp.name if fp else key} "
                           f"called {fb['n']} and banks {pay}.")
            s["field"].pop(key, None)
        if s["phase"] == "point" and (won or lost):
            s["phase"] = "comeout"
            s["point"] = None
        if s["rolls"] >= 20 or all(v <= 0 for v in s["bank"].values()):
            s["done"] = True
            out.append("🏁 the table closes — " + " · ".join(
                f"{room.player(k).name if room.player(k) else k}: "
                f"{v}" for k, v in s["bank"].items()))
        return out

    def ai_turn(self, room, mind):
        return []

    def is_over(self, room):
        return room.state.get("done", False)

    def winner(self, room):
        s = room.state
        if not s.get("done"):
            return None
        best = max(s["bank"].items(), key=lambda kv: kv[1])
        if best[1] <= 0:
            return "draw"
        return room.player(best[0])

    def score(self, room, player):
        bank = room.state.get("bank", {})
        if player.key not in bank:
            # a watcher who never bought in has no money on the
            # table — their result is zero, not a phantom loss
            return 0
        return int(bank[player.key]) - self.BUY_IN

    def _cash_out(self, room, player, purse) -> tuple[int, int]:
        """Credit the player's live bank back to the purse — the
        bank already reflects every resolved roll, so what stands
        is what's theirs.  Returns (cash, net)."""
        s = room.state
        cash = int(s.get("bank", {}).get(player.key, 0))
        if cash > 0:
            purse.credit(player, cash, "craps cash-out")
        net = cash - int(s["buyin"][player.key])
        s.setdefault("wager_settled", {})[player.key] = net
        # the reason rides with the per-player guard (slice 189):
        # computed here — the one place both wager_settle and
        # wager_leave cash out through — so a second settle that
        # hits the guard re-issues it instead of the generic
        # "craps wager".
        buyin = int(s["buyin"][player.key])
        if net > 0:
            why = f"craps cashed out {cash} on a {buyin} buy-in"
        elif net == 0:
            why = "craps — buy-in walked away even"
        else:
            why = "craps buy-in lost at the table"
        s.setdefault("wager_why", {})[player.key] = why
        return cash, net

    def wager_settle(self, room, player):
        s = room.state
        purse = table_purse(room)
        if purse is None or player.is_ai:
            return None
        settled = s.get("wager_settled", {})
        if player.key in settled:
            return (int(settled[player.key]),
                    (s.get("wager_why") or {}).get(player.key)
                    or "craps wager")
        if player.key not in s.get("buyin", {}):
            return None
        _cash, net = self._cash_out(room, player, purse)
        return (net, (s.get("wager_why") or {}).get(player.key)
                or "craps wager")

    def wager_leave(self, room, player):
        s = room.state
        purse = table_purse(room)
        if purse is None or player.is_ai:
            return None
        if player.key in s.get("wager_settled", {}):
            return None
        if player.key not in s.get("buyin", {}):
            return None
        cash, _net = self._cash_out(room, player, purse)
        # the seat leaves the table: later rolls no longer move a
        # bank that has already been paid out
        s.get("bank", {}).pop(player.key, None)
        return (f"💰 {player.name} cashes out {cash} chips from "
                "the craps table.")

    def describe_state(self, room):
        s = room.state
        phase = "come-out" if s["phase"] == "comeout" else \
            f"point {s['point']}"
        last = s["history"][-3:] if s["history"] else []
        return (f"rolls {s['rolls']}/20 · {phase} · last: "
                f"{last} · bank " + " · ".join(
                    f"{room.player(k).name if room.player(k) else k}: "
                    f"{v}" for k, v in s["bank"].items()))


# ── 5. memory (concentration, perfect-recall house) ──────────────────────────

_PAIRS = ("🍎", "🍌", "🍇", "🍉", "🍒", "🥑", "🌶", "🍔")


class ConcentrationGame(MultiGame):
    name = "memory"
    description = "4×4 concentration — the house remembers everything"
    min_players = 1
    max_players = 2
    ai_seats = 1
    move_timeout = 90
    rules = ("16 cards, 8 pairs, face down. One move = two cards: "
             "'flip 3 4 1 1'. A match is yours and stays up; a miss "
             "flips both back. The house has perfect recall — every "
             "card it has ever flipped is in its memory, so once it "
             "has seen a pair it takes it. Steal the pairs before it "
             "sees them. /game memory blitz: 12 moves max, then the "
             "table closes. /game memory animals|numbers|words plays a "
             "themed deck.")

    #: blitz (12 moves) + themed decks.
    variants = {
        "blitz": "12 moves max — then the table closes",
        "animals": "animal pairs 🐶🐱🐭🐹🐰🦊🐻🐼",
        "numbers": "number pairs ①②③④⑤⑥⑦⑧",
        "words": "word pairs — sun, moon, star, sea, sky, fire, wind, rain",
    }
    THEMES: dict[str, tuple[str, ...]] = {
        "animals": ("🐶", "🐱", "🐭", "🐹", "🐰", "🦊", "🐻", "🐼"),
        "numbers": ("①", "②", "③", "④", "⑤", "⑥", "⑦", "⑧"),
        "words": ("☀️", "🌙", "⭐", "🌊", "🌤️", "🔥", "💨", "🌧️"),
    }

    def new_state(self, rng: random.Random,
                  variant: str = "") -> dict[str, Any]:
        theme = (variant or "").strip().lower()
        pairs = self.THEMES.get(theme, _PAIRS)
        cards = list(pairs * 2)
        rng.shuffle(cards)
        return {"grid": cards, "found": {}, "moves": 0, "done": False,
                "seen": [], "variant": theme, "theme": theme,
                "max_moves": 12 if theme == "blitz" else 0}

    def setup(self, room, mind):
        variant = room.state.get("variant") or ""
        tag = ""
        if variant == "blitz":
            tag = " — ⚡ blitz: 12 moves max"
        elif variant in self.THEMES:
            tag = f" — {variant} deck"
        return (f"memory — 16 cards, 8 pairs{tag}. flip two: "
                "'flip <r> <c> <r> <c>'.\n" + self._face(room))

    def _face(self, room: Room) -> str:
        """The 4×4 board: found cards face up, the rest face down."""
        s = room.state
        found = {i for v in s.get("found", {}).values() for i in v}
        rows = []
        for r in range(4):
            cells = []
            for c in range(4):
                i = r * 4 + c
                cells.append(s["grid"][i] if i in found else "▫")
            rows.append(" ".join(cells))
        return "\n".join(rows)

    def _take(self, room: Room, who_name: str, i: int, j: int) -> list[str]:
        s = room.state
        s["moves"] += 1
        a, b = s["grid"][i], s["grid"][j]
        out = [f"{who_name} flips {i // 4 + 1},{i % 4 + 1} {a} and "
               f"{j // 4 + 1},{j % 4 + 1} {b}"]
        if a == b:
            s["found"].setdefault(who_name, []).extend([i, j])
            out.append("match! it stays up.")
            if sum(len(v) for v in s["found"].values()) == 16:
                s["done"] = True
                out.append("🏁 the table is clear.")
        else:
            out.append("no match — they flip back.")
        # blitz: the move budget closes the table.
        if s.get("max_moves") and s["moves"] >= s["max_moves"] \
                and not s.get("done"):
            s["done"] = True
            out.append("⚡ blitz — 12 moves, the table closes.")
        out.append(self._face(room))
        return out

    def on_move(self, room, player, text, mind):
        s = room.state
        if s.get("done"):
            return ["the table is clear."]
        nums = re.findall(r"[1-4]", text)
        if len(nums) < 4:
            return ["two cards: 'flip <r> <c> <r> <c>'."]
        i = (int(nums[0]) - 1) * 4 + (int(nums[1]) - 1)
        j = (int(nums[2]) - 1) * 4 + (int(nums[3]) - 1)
        if i == j:
            return ["two different cards."]
        found = set()
        for idxs in s["found"].values():
            found.update(idxs)
        if i in found or j in found:
            return ["that card is already matched."]
        return self._take(room, player.name, i, j)

    def describe_options(self, room) -> list[str]:
        # real moves: two-card flips over the cards still face
        # down — ``flip r c r c``, the move the rules name. Pairs
        # are offered in board order; the row builder shows six.
        s = room.state
        found = set()
        for idxs in (s.get("found") or {}).values():
            found.update(idxs)
        free = [i for i in range(16) if i not in found]
        opts = []
        for k in range(0, len(free) - 1, 2):
            i, j = free[k], free[k + 1]
            opts.append(f"flip {i // 4 + 1} {i % 4 + 1} "
                        f"{j // 4 + 1} {j % 4 + 1}")
        return opts[:6]

    def ai_turn(self, room, mind):
        s = room.state
        if s.get("done"):
            return []
        seen = set(s["seen"])
        found = set()
        for idxs in s["found"].values():
            found.update(idxs)
        # perfect recall: if two seen cards match, take the pair
        by_card: dict[str, list[int]] = {}
        for i, v in enumerate(s["grid"]):
            if i not in found:
                by_card.setdefault(v, []).append(i)
        for v, idxs in by_card.items():
            known = [i for i in idxs if i in seen]
            if len(known) >= 2:
                s["seen"] = list(seen | {known[0], known[1]})
                return self._take(room, "house", known[0], known[1])
        # otherwise flip two unseen cards (learning is the game)
        unseen = [i for i, v in enumerate(s["grid"])
                  if i not in found and i not in seen]
        if not unseen:
            s["done"] = True
            return ["the house has seen everything."]
        i, j = unseen[0], unseen[-1]
        s["seen"] = list(seen | {i, j})
        return self._take(room, "house", i, j)

    def is_over(self, room):
        s = room.state
        return s.get("done", False) or \
            sum(len(v) for v in s["found"].values()) == 16

    def winner(self, room):
        s = room.state
        if not (s.get("done") or
                sum(len(v) for v in s["found"].values()) == 16):
            return None
        counts = {k: len(v) // 2 for k, v in s["found"].items()}
        best = max(counts.items(), key=lambda kv: kv[1], default=("", 0))
        if best[1] == 0:
            return "draw"
        names = {p.name: p for p in room.players}
        return names.get(best[0])

    def score(self, room, player):
        return len(room.state.get("found", {}).get(player.name, [])) // 2

    def describe_state(self, room):
        s = room.state
        return f"pairs: " + " · ".join(
            f"{k} {len(v)//2}" for k, v in s["found"].items()) + \
            f" · moves {s['moves']}"


# ── 6. minesweeper (9×9, 10 mines) ───────────────────────────────────────────

class MinesweeperGame(MultiGame):
    name = "mines"
    description = "9×9 minesweeper, 10 mines — your first click is safe"
    min_players = 1
    max_players = 2
    ai_seats = 1
    move_timeout = 120
    rules = ("9×9 grid, 10 mines. Say 'open 4 5' to reveal a square "
             "(rows 1–9, cols 1–9). A number = that many mines next to "
             "it; 0 clears its whole neighborhood. 'flag 4 5' flags a "
             "square. Open every safe square to win. The first open is "
             "always safe. Fewer clicks pay more. /game mines big "
             "(10×10, 14 mines) or huge (12×12, 20 mines). /game mines "
             "daily is today's shared board — same mines for everyone.")

    #: size variants + the daily board.
    variants = {
        "big": "10×10, 14 mines",
        "huge": "12×12, 20 mines",
    }
    supports_daily = True

    N = 9
    MINES = 10

    def new_state(self, rng: random.Random, variant: str = "",
                  daily: bool = False) -> dict[str, Any]:
        variant = (variant or "").strip().lower()
        n, mines = (10, 14) if variant == "big" else \
            ((12, 20) if variant == "huge" else (9, 10))
        day = ""
        if daily:
            from ..deepening import daily_day
            day = daily_day()
        return {"grid": [], "mines": [], "open": [],
                "flag": [], "placed": False, "over": False,
                "win": False, "n": n, "mines_count": mines,
                "variant": variant, "daily": bool(daily),
                "daily_day": day}

    def setup(self, room, mind):
        s = room.state
        n = int(s.get("n", 9))
        mines = int(s.get("mines_count", 10))
        tag = ""
        if s.get("daily"):
            tag = " — today's daily board, seeded by the day and your first click"
        elif s.get("variant"):
            tag = f" — {s['variant']} board"
        return (f"minesweeper — {n}×{n}, {mines} mines{tag}. "
                f"'open <row> <col>' or 'flag <row> <col>'. first open "
                "is safe. fewer clicks pay more.")

    def _n(self, room: Room) -> int:
        return int(room.state.get("n", self.N))

    def _mines_count(self, room: Room) -> int:
        return int(room.state.get("mines_count", self.MINES))

    def _neighbors(self, room: Room, i: int) -> list[int]:
        n = self._n(room)
        r, c = divmod(i, n)
        out = []
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                nr, nc = r + dr, c + dc
                if 0 <= nr < n and 0 <= nc < n:
                    out.append(nr * n + nc)
        return out

    def _place(self, room: Room, safe: int) -> None:
        s = room.state
        n = self._n(room)
        if s.get("daily"):
            # the daily board is deterministic from the day and the
            # safe first click — every table plays the same mines.
            from ..deepening import daily_seed
            rng = random.Random(
                daily_seed("mines", f"{s['daily_day']}:{safe}"))
        else:
            rng = room.rng()
        options = [i for i in range(n * n)
                   if i != safe and i not in self._neighbors(room, safe)]
        s["mines"] = list(rng.sample(options, self._mines_count(room)))
        s["placed"] = True

    def _count(self, room: Room, i: int) -> int:
        return sum(1 for n in self._neighbors(room, i)
                   if n in room.state["mines"])

    def _board(self, room: Room) -> str:
        s = room.state
        n = self._n(room)
        lines = []
        for r in range(n):
            row = []
            for c in range(n):
                i = r * n + c
                if i in s["open"]:
                    if i in s["mines"]:
                        row.append("💥")
                    else:
                        num = self._count(room, i)
                        row.append("⬜" if num == 0 else str(num))
                elif i in s["flag"]:
                    row.append("🚩")
                else:
                    row.append("🟦")
            lines.append("  ".join(row))
        return "\n".join(lines)

    def _flood(self, room: Room, start: int, stack: list[int]) -> list[int]:
        s = room.state
        opened = []
        while stack:
            i = stack.pop()
            if i in s["open"] or i in s["mines"]:
                continue
            s["open"].append(i)
            opened.append(i)
            if self._count(room, i) == 0:
                stack.extend(self._neighbors(room, i))
        return opened

    def on_move(self, room, player, text, mind):
        s = room.state
        if s.get("over"):
            return ["the board is done."]
        t = text.strip().lower()
        n = self._n(room)
        m = re.match(r"^(open|flag)\s*(\d{1,2})\s*(\d{1,2})$", t)
        if not m:
            return [f"'open <row> <col>' or 'flag <row> <col>' "
                    f"(1–{n})."]
        kind, r, c = m.group(1), int(m.group(2)), int(m.group(3))
        if not (1 <= r <= n and 1 <= c <= n):
            return [f"rows and cols are 1–{n} on this board."]
        i = (r - 1) * n + (c - 1)
        if kind == "flag":
            if i in s["open"]:
                return ["you can't flag an open square."]
            if i in s["flag"]:
                s["flag"].remove(i)
                return [f"flag removed from {r},{c}."]
            s["flag"].append(i)
            return [f"flag at {r},{c}.", self._board(room)]
        # open
        if i in s["flag"]:
            s["flag"].remove(i)
        if i in s["open"]:
            return [f"{r},{c} is already open."]
        if not s["placed"]:
            self._place(room, i)
        if i in s["mines"]:
            s["open"].append(i)
            s["over"] = True
            s["win"] = False
            out = [f"💥 mine at {r},{c} — the board is done."]
            out.append(self._board(room))
            return out
        self._flood(room, i, [i])
        safe_left = self._n(room) * self._n(room) \
            - self._mines_count(room) - len(s["open"])
        out = [f"opened {r},{c}."]
        if safe_left <= 0:
            s["over"] = True
            s["win"] = True
            out.append("🏁 every safe square is open — you clear the "
                       "field.")
        else:
            out.append(self._board(room))
        return out

    def describe_options(self, room) -> list[str]:
        # real moves: ``open r c`` over the squares still covered
        # (not open, not flagged) — row-major, six at a time.
        s = room.state
        n = self._n(room)
        opened = set(s.get("open") or [])
        flagged = set(s.get("flag") or [])
        return [f"open {i // n + 1} {i % n + 1}"
                for i in range(n * n)
                if i not in opened and i not in flagged][:6]

    def ai_turn(self, room, mind):
        return []

    def is_over(self, room):
        return room.state.get("over", False)

    def winner(self, room):
        s = room.state
        if not s.get("over"):
            return None
        if s.get("win"):
            humans = [p for p in room.players if not p.is_ai]
            return humans[0] if humans else None
        return Player(key="ai:mines", platform="ai", name="The Mines",
                      is_ai=True)

    def score(self, room, player):
        s = room.state
        # fewest clicks wins the leaderboard: a win pays
        # max(10, 100 − opens) — clearing the field in fewer opens
        # is the skill, and the flood-fill rewards reading the board.
        if s.get("win") and not player.is_ai:
            return max(10, 100 - len(s.get("open") or []))
        return 0

    def describe_state(self, room):
        s = room.state
        n = self._n(room)
        safe = n * n - self._mines_count(room)
        return (f"open {len(s['open'])}/{safe} · flags "
                f"{len(s['flag'])} · mines {self._mines_count(room)}")


# ── 7. wordle ────────────────────────────────────────────────────────────────

class WordleGame(MultiGame):
    name = "wordle"
    description = "6 guesses at a 5-letter word, real green/yellow/gray"
    min_players = 1
    max_players = 4
    ai_seats = 0
    move_timeout = 120
    rules = ("I'm thinking of a 5-letter word from the lexicon. Guess a "
             "5-letter word each turn — 6 tries. Green = right letter "
             "right place, yellow = right letter wrong place, gray = "
             "not in the word. I count each letter only once, the real "
             "way. A Letter Reveal (/game shop) gives away one "
             "position for free — 'reveal'. /game wordle daily is "
             "today's shared word — same word for everyone, and the "
             "daily streak is on the line. /game wordle hard: every "
             "guess must use the greens and yellows you've revealed.")

    #: daily word + hard mode.
    variants = {
        "hard": "hard mode — guesses must use revealed greens/yellows",
    }
    supports_daily = True

    def new_state(self, rng: random.Random, variant: str = "",
                  daily: bool = False) -> dict[str, Any]:
        from ..lexicon import FIVE_LETTERS
        pool = FIVE_LETTERS()
        # daily: the word is deterministic from the day, so every
        # table plays the same word.
        if daily:
            from ..deepening import daily_day, daily_seed
            day = daily_day()
            secret = pool[daily_seed("wordle", day) % len(pool)]
            return {"secret": secret, "guesses": [], "done": False,
                    "max": 6, "revealed": [], "daily": True,
                    "daily_day": day, "variant": variant or "",
                    "hard": (variant or "") == "hard"}
        return {"secret": rng.choice(pool), "guesses": [],
                "done": False, "max": 6, "revealed": [],
                "daily": False, "variant": variant or "",
                "hard": (variant or "") == "hard"}

    def load_shared(self, db, room):
        # daily streak: the host's current streak, shown at setup.
        if not room.state.get("daily"):
            return
        try:
            from ..deepening import daily_streak
            host = room.players[0] if room.players else None
            if host is not None:
                info = daily_streak(db, host.key, "wordle")
                if info.get("streak"):
                    room.state["daily_streak"] = int(info["streak"])
        except Exception:  # noqa: BLE001
            pass

    def setup(self, room, mind):
        daily = room.state.get("daily")
        hard = room.state.get("hard")
        streak = room.state.get("daily_streak")
        tag = ""
        if daily:
            tag += " — today's shared word, same for everyone"
            if streak:
                tag += f" · 🔥 daily streak: {streak}"
        if hard:
            tag += " — hard mode: guesses must use revealed greens/yellows"
        return ("wordle — a 5-letter word, 6 guesses. say the word. "
                f"🟩 right place · 🟨 wrong place · ⬜ not in it.{tag}")

    @staticmethod
    def _feedback(guess: str, secret: str) -> list[str]:
        # per-position, counting each secret letter only once
        out = [""] * 5
        secret_counts = {ch: secret.count(ch) for ch in secret}
        for i, ch in enumerate(guess):
            if ch == secret[i]:
                out[i] = "g"
                secret_counts[ch] -= 1
        for i, ch in enumerate(guess):
            if out[i] == "g":
                continue
            if secret_counts.get(ch, 0) > 0:
                out[i] = "y"
                secret_counts[ch] -= 1
            else:
                out[i] = "b"
        return out

    @staticmethod
    def _render(word: str, marks: list[str]) -> str:
        glyph = {"g": "🟩", "y": "🟨", "b": "⬜"}
        return " ".join(f"{glyph[m]}{ch}" for ch, m in zip(word, marks))

    def on_move(self, room, player, text, mind):
        s = room.state
        if s.get("done"):
            return ["the word is found."]
        if text.strip().lower() in {"reveal", "letter", "hint"}:
            # 🔤 Letter Reveal: give away one position the table
            # hasn't already turned green — no guess spent. The
            # spend happens only when a letter is actually revealed.
            known = {i for _g, fb in s["guesses"]
                     for i, m in enumerate(fb) if m == "g"}
            known |= {pos for pos, _ch in s.get("revealed", [])}
            hidden = [i for i in range(5) if i not in known]
            if not hidden:
                return ["every letter is already known."]
            if not spend_mirrored_item(room, player, "letter_reveal"):
                return ["no Letter Reveal — buy one with "
                        "'/game shop buy letter_reveal' (🪙 120)."]
            pos = room.rng().choice(hidden)
            s.setdefault("revealed", []).append((pos, s["secret"][pos]))
            return [f"🔤 Letter Reveal: position {pos + 1} is "
                    f"'{s['secret'][pos]}'. (🔤 spent)"]
        from ..lexicon import FIVE_LETTERS
        guess = _word_of(text)
        if len(guess) != 5:
            return ["a 5-letter word."]
        if guess not in FIVE_LETTERS():
            return [f"“{guess}” is not in the word pool."]
        if guess in [g for g, _ in s["guesses"]]:
            return [f"you already tried {guess}."]
        # hard mode: every guess must use the greens and yellows
        # already revealed — a guess that ignores them is refused,
        # not spent.
        if s.get("hard"):
            greens = {}
            yellows = set()
            for g, fb in s["guesses"]:
                for i, m in enumerate(fb):
                    if m == "g":
                        greens[i] = g[i]
                    elif m == "y":
                        yellows.add(g[i])
            for i, ch in greens.items():
                if guess[i] != ch:
                    return [f"hard mode: position {i + 1} is already "
                            f"green '{ch}' — use it."]
            for ch in yellows:
                if ch not in guess:
                    return [f"hard mode: '{ch}' is yellow — the guess "
                            "has to use it."]
        s["guesses"].append((guess, self._feedback(guess, s["secret"])))
        out = [self._render(guess, s["guesses"][-1][1])]
        if guess == s["secret"]:
            s["done"] = True
            out.append(f"🏁 **{guess}** — solved in {len(s['guesses'])} "
                       "guesses.")
            return out
        left = s["max"] - len(s["guesses"])
        if left <= 0:
            s["done"] = True
            out.append(f"out of guesses — it was **{s['secret']}**.")
        else:
            out.append(f"{left} guesses left.")
        return out

    def describe_options(self, room) -> list[str]:
        # real moves: five-letter words from the same pool the
        # secret was drawn from, skipping the ones already tried —
        # a button IS a guess.
        from ..lexicon import FIVE_LETTERS
        tried = {g for g, _ in (room.state.get("guesses") or [])}
        pool = [w for w in FIVE_LETTERS() if w not in tried]
        rng = room.rng()
        rng.shuffle(pool)
        return pool[:6]

    def ai_turn(self, room, mind):
        return []

    def is_over(self, room):
        return room.state.get("done", False)

    def winner(self, room):
        s = room.state
        if not s.get("done"):
            return None
        solved = [g == s["secret"] for g, _ in s["guesses"]]
        if any(solved):
            humans = [p for p in room.players if not p.is_ai]
            return humans[0] if humans else None
        return Player(key="ai:wordle", platform="ai", name="The Word",
                      is_ai=True)

    def score(self, room, player):
        s = room.state
        if s.get("done"):
            for g, _ in s["guesses"]:
                if g == s["secret"]:
                    return s["max"] - s["guesses"].index((g, self._feedback(
                        g, s["secret"]))) + 1
        return 0

    def describe_state(self, room):
        s = room.state
        return f"guesses {len(s['guesses'])}/{s['max']}"


# ── 8. group bingo ─────────────────────────────────────────────────────────
#
# The scheduled-ritual game the catalogue lacked: a shared drum, a
# card per seat, and one shout. The drum is drawn from the room's
# seeded RNG so replays are deterministic; a "bingo" call is
# verified against the caller's card before it counts — shouting
# early just loses the turn.

class BingoGame(MultiGame):
    name = "bingo"
    description = ("group bingo — cards dealt, numbers drawn, "
                   "first full line shouts bingo")
    min_players = 1
    max_players = 8
    ai_seats = 1
    move_timeout = 120
    rules = ("Everyone gets a 5×5 card (B 1–15, I 16–30, N 31–45, "
             "G 46–60, O 61–75; the centre is FREE). On your turn say "
             "'draw' to pull the next number from the drum — every "
             "card marks it at once. The moment your card holds a "
             "full row, column or diagonal, shout 'bingo' — the call "
             "is checked against your card, and a false shout just "
             "loses the turn. 'card' shows your card, 'numbers' the "
             "numbers drawn so far. First true bingo takes the game. "
             "Every game feeds 🪙 10 into the progressive jackpot — a "
             "blackout win takes the whole pot. /game bingo x: only "
             "the X-pattern wins. /game bingo blackout: the full card "
             "wins.")

    #: pattern variants + the progressive jackpot.
    variants = {
        "x": "X-pattern wins — both diagonals",
        "blackout": "full card wins — takes the jackpot",
    }
    howto = ("🎱 Bingo is live — every seat has a card.\n"
             "On your turn say 'draw' to pull a number; say 'bingo' "
             "the moment you hold a full line.\n"
             "'card' shows your card, 'numbers' the drum so far.")

    COLUMNS: tuple[tuple[str, int, int], ...] = (
        ("B", 1, 15), ("I", 16, 30), ("N", 31, 45),
        ("G", 46, 60), ("O", 61, 75),
    )

    def new_state(self, rng: random.Random,
                  variant: str = "") -> dict[str, Any]:
        pool = list(range(1, 76))
        rng.shuffle(pool)
        return {"cards": {}, "drawn": [], "pool": pool,
                "done": False, "winner_key": None, "lines": {},
                "variant": (variant or "").strip().lower(),
                "jackpot_contrib": 10}

    def load_shared(self, db, room):
        # the progressive jackpot standing in this chat, shown at
        # setup so the blackout has a number on it.
        try:
            from ..deepening import jackpot_pot
            pot = jackpot_pot(db, room.chat_key, "bingo")
            if pot:
                room.state["jackpot"] = pot
        except Exception:  # noqa: BLE001
            pass

    @staticmethod
    def _pattern_complete(card: list[list[int | None]],
                          drawn: set[int], pattern: str) -> bool:
        if pattern == "x":
            return (all(BingoGame._is_marked(card, drawn, i, i)
                        for i in range(5))
                    and all(BingoGame._is_marked(card, drawn, i, 4 - i)
                            for i in range(5)))
        if pattern == "blackout":
            return all(BingoGame._is_marked(card, drawn, r, c)
                       for r in range(5) for c in range(5))
        return BingoGame._line_count(card, drawn) > 0

    def _pattern_progress(self, card, drawn, pattern: str) -> str:
        if pattern == "x":
            d1 = sum(1 for i in range(5)
                     if self._is_marked(card, drawn, i, i))
            d2 = sum(1 for i in range(5)
                     if self._is_marked(card, drawn, i, 4 - i))
            return f" — X: {d1}/5 + {d2}/5"
        if pattern == "blackout":
            marked = sum(1 for r in range(5) for c in range(5)
                         if self._is_marked(card, drawn, r, c))
            return f" — blackout: {marked}/25"
        lines = self._line_count(card, drawn)
        return f" — {lines} line{'s' if lines != 1 else ''} complete" \
            if lines else ""

    @classmethod
    def _make_card(cls, rng: random.Random) -> list[list[int | None]]:
        card: list[list[int | None]] = []
        for _ in range(5):
            card.append([None] * 5)
        for col, (_letter, lo, hi) in enumerate(cls.COLUMNS):
            nums = rng.sample(range(lo, hi + 1), 5)
            for row in range(5):
                card[row][col] = nums[row]
        card[2][2] = None  # FREE centre
        return card

    def setup(self, room, mind):
        s = room.state
        rng = room.rng()
        for p in room.players:
            s["cards"][p.key] = self._make_card(rng)
        cur = room.players[0] if room.players else None
        who = cur.name if cur is not None else "the table"
        variant = s.get("variant") or ""
        pattern = ""
        if variant == "x":
            pattern = " — X-pattern: both diagonals win"
        elif variant == "blackout":
            pattern = " — blackout: the full card wins"
        jackpot = s.get("jackpot")
        pot_line = (f" 💰 progressive jackpot: {jackpot} 🪙 "
                    "(blackout takes it)" if jackpot else "")
        return (f"🎱 bingo — {len(room.players)} cards dealt, drum "
                f"shuffled (75 numbers){pattern}.{pot_line} {who}, say "
                "'draw' to pull the first number. 'card' shows your "
                "card.")

    @staticmethod
    def _is_marked(card: list[list[int | None]], drawn: set[int],
                   row: int, col: int) -> bool:
        cell = card[row][col]
        return cell is None or cell in drawn

    @classmethod
    def _line_count(cls, card: list[list[int | None]],
                    drawn: set[int]) -> int:
        lines = 0
        for i in range(5):
            if all(cls._is_marked(card, drawn, i, c) for c in range(5)):
                lines += 1
            if all(cls._is_marked(card, drawn, r, i) for r in range(5)):
                lines += 1
        if all(cls._is_marked(card, drawn, i, i) for i in range(5)):
            lines += 1
        if all(cls._is_marked(card, drawn, i, 4 - i)
               for i in range(5)):
            lines += 1
        return lines

    def _render_card(self, room, player) -> str:
        card = room.state["cards"].get(player.key)
        if card is None:
            return "you have no card at this table."
        drawn = set(room.state.get("drawn", []))
        head = "  " + "  ".join(letter for letter, _, _ in self.COLUMNS)
        rows = [head]
        for r in range(5):
            cells = []
            for c in range(5):
                cell = card[r][c]
                if cell is None:
                    cells.append("★ ")
                elif cell in drawn:
                    cells.append(f"[{cell}]")
                else:
                    cells.append(f" {cell} ")
            rows.append(" ".join(cells))
        tail = self._pattern_progress(
            card, drawn, room.state.get("variant") or "")
        return (f"🎱 {player.name}'s card{tail}:\n" + "\n".join(rows))

    def _draw(self, room, player) -> list[str]:
        s = room.state
        if not s.get("pool"):
            s["done"] = True
            return ["the drum is empty — no bingo. the game is a draw."]
        num = s["pool"].pop()
        s["drawn"].append(num)
        letter = next(l for l, lo, hi in self.COLUMNS if lo <= num <= hi)
        out = [f"🎱 {letter}-{num} drawn "
               f"({len(s['drawn'])}/75)."]
        holders = [p for p in room.players
                   if self._pattern_complete(
                       s["cards"].get(p.key) or [],
                       set(s["drawn"]), s.get("variant") or "")]
        if holders:
            names = ", ".join(p.name for p in holders)
            out.append(f"👀 {names} hold{'s' if len(holders) == 1 else ''} "
                       "a line — shout 'bingo' on your turn!")
        if not s.get("pool"):
            s["done"] = True
            out.append("that was the last number in the drum.")
        return out

    def _call_bingo(self, room, player) -> list[str]:
        s = room.state
        card = s["cards"].get(player.key) or []
        pattern = s.get("variant") or ""
        complete = self._pattern_complete(card, set(s.get("drawn", [])),
                                          pattern)
        lines = self._line_count(card, set(s.get("drawn", [])))
        if not complete:
            need = ("full card" if pattern == "blackout" else
                    ("X-pattern" if pattern == "x" else
                     "full line"))
            return [f"{player.name} shouts bingo — but the card holds "
                    f"no {need} yet. False shout: the turn passes."]
        s["done"] = True
        s["winner_key"] = player.key
        s["lines"][player.key] = lines
        # blackout takes the progressive jackpot — the finish hook
        # pays the pot out of the shared pool.
        if pattern == "blackout":
            s["jackpot_win"] = True
        what = ("the full card" if pattern == "blackout" else
                ("the X-pattern" if pattern == "x" else
                 f"{lines} line{'s' if lines != 1 else ''}"))
        return [f"🎉 BINGO! {player.name} holds {what} — the game is "
                "theirs!"]

    def on_move(self, room, player, text, mind):
        s = room.state
        if s.get("done"):
            return ["the game is over — start a new one with /game bingo"]
        t = text.strip().lower()
        if t == "card":
            return [self._render_card(room, player)]
        if t in {"numbers", "drawn", "drum"}:
            drawn = s.get("drawn", [])
            if not drawn:
                return ["nothing drawn yet — say 'draw'."]
            return [f"numbers drawn ({len(drawn)}): "
                    + ", ".join(str(n) for n in drawn)]
        if t == "draw":
            return self._draw(room, player)
        if t == "bingo":
            return self._call_bingo(room, player)
        return ["say 'draw' to pull a number, 'bingo' to claim a line, "
                "'card' to see your card, 'numbers' for the drum."]

    def ai_turn(self, room, mind):
        s = room.state
        me = room.current
        if me is None or s.get("done"):
            return []
        card = s["cards"].get(me.key) or []
        # pattern-aware: the AI shouts only when the table's
        # pattern (line / X / blackout) is actually complete —
        # a line shout in a blackout game would be a false call.
        pattern = s.get("variant") or ""
        if self._pattern_complete(card, set(s.get("drawn", [])),
                                  pattern):
            return self._call_bingo(room, me)
        return self._draw(room, me)

    def describe_options(self, room) -> list[str]:
        if room.state.get("done"):
            return []
        return ["draw", "bingo", "card", "numbers"]

    def is_over(self, room):
        return room.state.get("done", False)

    def winner(self, room):
        key = room.state.get("winner_key")
        if not key:
            return "draw" if room.state.get("done") else None
        return room.player(key)

    def score(self, room, player):
        s = room.state
        card = s["cards"].get(player.key) or []
        lines = self._line_count(card, set(s.get("drawn", [])))
        pts = lines * 10
        if s.get("winner_key") == player.key:
            pts += 50
        return pts

    def describe_state(self, room):
        s = room.state
        drawn = s.get("drawn", [])
        last = f"last: {drawn[-1]} · " if drawn else ""
        return (f"bingo · {last}{len(drawn)}/75 drawn · "
                f"{len(s.get('pool', []))} left in the drum")


WILD_GAMES: tuple[MultiGame, ...] = (
    PokerGame(), TicTacToeGame(), BullsCowsGame(), CrapsGame(),
    ConcentrationGame(), MinesweeperGame(), WordleGame(), BingoGame(),
)
