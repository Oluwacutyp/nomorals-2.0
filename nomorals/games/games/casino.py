"""Casino games: card games, wheel spins, slot machines.

* **blackjack** — 21 or bust. Hit, stand, double, split. Dealer hits on 16, stands on 17.
* **roulette** — bet on numbers, colors, dozens. Spin the wheel, payouts 35:1 to 1:1.
* **slots** — 3 reels, match symbols. Cherries 2x, bars 5x, sevens 10x, jackpot 100x.

All games use the room's persistent RNG stream.  All betting uses
the player's REAL coin balance: a bet debits (escrows) from the
room's bound purse the moment it is placed, and the hand settles
from that escrow at the stated odds — win pays out of the escrow,
push returns it, loss keeps it.  ``score()`` is the player's NET
coin result everywhere in this module.
"""
from __future__ import annotations

import random
from typing import Any

from ..fairness import draw_int, draw_weighted
from ..fairness import shuffle as fair_shuffle
from ..gamemaster import feed
from ..players import Player
from .base import MultiGame, Room, table_purse
from ..ai import GameMind

__all__ = ["CASINO_GAMES"]


def _human(room: Room) -> Player | None:
    for p in room.players:
        if not p.is_ai:
            return p
    return None


def _balance_line(room: Room) -> str:
    """The bettor's current purse balance, for the game panel — the
    number shown is the number that moves."""
    purse = table_purse(room)
    human = _human(room)
    if purse is None or human is None:
        return ""
    return f"your balance: 🪙 {purse.balance(human)} ({purse.name})"


# ── 1. blackjack ────────────────────────────────────────────────────────────

class BlackjackGame(MultiGame):
    name = "blackjack"
    description = "21 or bust — beat the dealer without going over"
    min_players = 1
    max_players = 1
    ai_seats = 1
    move_timeout = 0
    takes_wagers = True
    #: provably fair: the deck order is committed before the deal
    fair = True
    rules = ("Get as close to 21 as you can without going over. "
             "Face cards = 10, Aces = 1 or 11. Hit (take a card), "
             "Stand (keep your hand), Double (double bet, one more card), "
             "Split (two hands if you have a pair). Dealer hits on 16, "
             "stands on 17. Blackjack pays 3:2, wins pay 1:1. "
             "🔒 the deck is provably fair — every draw locked in "
             "before the deal; the proof stays in my records. "
             "/game blackjack pairs: a 5-chip side bet on the deal — "
             "a perfect pair pays 5:1, three of a kind across your two "
             "cards and the dealer's upcard pays 30:1, a straight "
             "pays 10:1. /game blackjack trainer: Hi-Lo card counting "
             "— 'count <n>' guesses the running count (+10 when right).")

    #: pairs side bets + the Hi-Lo counting trainer.
    variants = {
        "pairs": "perfect-pairs + 21+3 side bet (5 chips)",
        "trainer": "Hi-Lo counting trainer — guess the count",
    }

    def new_state(self, rng: random.Random,
                  bet: int = 0, variant: str = "") -> dict[str, Any]:
        # the deck is ordered here; the engine opens the fair table right
        # after new_state, and setup() fair-shuffles + deals from the
        # committed sequence — nothing is drawn before the commitment.
        # ``bet`` is the one-command stake (/blackjack <amount>): the
        # hand setup() stakes and escrows before the deal; 0/absent
        # keeps the house default.
        deck = [v for v in range(2, 15) for _ in range(4)]
        return {"deck": deck, "player": [], "dealer": [],
                "bet": bet if bet > 0 else 10,
                "done": False, "result": "", "split": None,
                "dealt": False, "variant": variant or "",
                "side_stake": 0, "side_credit": 0, "side_escrow": 0,
                "count": 0, "count_bonus": 0,
                # wager state: coins escrowed from the purse for this
                # hand, the split hand's stake + result, the dealer's
                # original two cards (natural check), the dealt-
                # natural flag, and the settle guard.
                "escrow": 0, "split_bet": 0, "result2": "",
                "dealer_start": [], "natural": False,
                "wager_settled": False, "wager_net": 0}

    def _count_card(self, room: Room, card: int) -> None:
        # Hi-Lo: 2–6 is +1, 7–9 is 0, 10–A is −1. The trainer's
        # running count follows every card the table sees.
        if room.state.get("variant") != "trainer":
            return
        if 2 <= card <= 6:
            room.state["count"] = int(room.state.get("count", 0)) + 1
        elif card >= 10:
            room.state["count"] = int(room.state.get("count", 0)) - 1

    def _side_credit(self, player: list[int], dealer_up: int) -> int:
        # pairs side bet (5 chips): a perfect pair pays 5:1 (30
        # back), three of a kind across your two cards and the
        # dealer's upcard pays 30:1 (155 back), a straight pays
        # 10:1 (55 back) — best hand only.
        if len(player) != 2:
            return 0
        a, b, c = player[0], player[1], dealer_up
        if a == b == c:
            return 155
        ranks = sorted({a, b, c})
        if len(ranks) == 3 and ranks[2] - ranks[0] == 2:
            return 55
        if a == b:
            return 30
        return 0

    def _shuffle(self, rng: random.Random) -> list[int]:
        """52-card deck: 2–10, J=11, Q=12, K=13, A=14."""
        deck = [v for v in range(2, 15) for _ in range(4)]
        rng.shuffle(deck)
        return deck

    def _card_value(self, card: int) -> int:
        if card == 14:
            return 11  # Ace
        if card >= 10:
            return 10  # 10, J, Q, K
        return card

    def _hand_value(self, hand: list[int]) -> int:
        total = sum(self._card_value(c) for c in hand)
        aces = sum(1 for c in hand if c == 14)
        while total > 21 and aces > 0:
            total -= 10
            aces -= 1
        return total

    def _card_name(self, card: int) -> str:
        names = {11: "J", 12: "Q", 13: "K", 14: "A"}
        return names.get(card, str(card))

    def _render_hand(self, hand: list[int], hide_second: bool = False) -> str:
        if hide_second and len(hand) >= 2:
            return f"[{self._card_name(hand[0])}] [?]"
        return " ".join(f"[{self._card_name(c)}]" for c in hand)

    def setup(self, room, mind):
        s = room.state
        # fair deal: shuffle + deal from the committed sequence. setup
        # runs after the engine opens the fair table (see GameEngine.start).
        fair = s.get("fair")
        if not s["dealt"]:
            # the stake leaves the purse BEFORE any card is drawn —
            # a player who can't cover it never sits down to a hand.
            human = _human(room)
            purse = table_purse(room)
            if purse is not None and human is not None:
                if not purse.debit(human, int(s["bet"]),
                                   "blackjack bet"):
                    raise ValueError(
                        f"blackjack stakes 🪙 {s['bet']} — "
                        f"{human.name} has {purse.balance(human)} in "
                        f"the {purse.name}. Earn coins with no stake "
                        "first — /game rps, /game trivia, /game wordle "
                        "and /game bingo all pay coins — then come back. "
                        "First-timers get starter coins on their first "
                        "casino try.")
                s["escrow"] = int(s["bet"])
            if fair is not None:
                fair_shuffle(fair, "deck", s["deck"])
            else:  # pragma: no cover - engine always opens the table
                room.rng().shuffle(s["deck"])
            s["player"] = [s["deck"].pop(), s["deck"].pop()]
            s["dealer"] = [s["deck"].pop(), s["deck"].pop()]
            s["dealt"] = True
            s["dealer_start"] = list(s["dealer"])
            for c in s["player"] + s["dealer"]:
                self._count_card(room, c)
            # pairs side bet: 5 chips staked at the deal, decided
            # by the first two cards and the dealer's upcard.
            if s.get("variant") == "pairs" and purse is not None \
                    and human is not None:
                if purse.debit(human, 5, "blackjack pairs side bet"):
                    s["side_stake"] = 5
                    s["side_escrow"] = 5
                    s["side_credit"] = self._side_credit(
                        s["player"], s["dealer"][0])
            if self._hand_value(s["player"]) == 21:
                s["natural"] = True
                who = human.name if human is not None else "the player"
                feed(room, f"{who} is dealt a natural BLACKJACK",
                     big=True)
        bet_line = f"bet: 🪙 {s['bet']}"
        if s.get("escrow"):
            bet_line += " — staked from your balance"
        if s.get("side_stake"):
            side = s.get("side_credit", 0)
            bet_line += (f" · pairs side bet 🪙 5 — "
                         f"{'pays ' + str(side) if side else 'no pair'}")
        if s.get("variant") == "trainer":
            bet_line += (f" · 🧮 Hi-Lo count: {s.get('count', 0)} "
                         "(guess it with 'count <n>' for +10)")
        tail = "hit / stand / double / split"
        bal = _balance_line(room)
        if bal:
            tail += f"\n{bal}"
        return (f"dealer: {self._render_hand(s['dealer'], hide_second=True)}\n"
                f"you:    {self._render_hand(s['player'])} "
                f"({self._hand_value(s['player'])})\n"
                f"{bet_line}\n"
                f"{tail}")

    def describe_options(self, room) -> list[str]:
        s = room.state
        if s.get("done"):
            return []
        opts = ["hit", "stand"]
        if len(s.get("player", [])) == 2:
            opts.append("double")
            if len(set(s["player"])) == 1:
                opts.append("split")
        if s.get("variant") == "trainer":
            opts.append("count 0")
        return opts

    def on_move(self, room, player, text, mind):
        s = room.state
        t = text.strip().lower()
        if s["done"]:
            return ["game over — start a new one with /game blackjack"]
        if t.startswith("count "):
            # trainer: guess the Hi-Lo running count — right is +10.
            if s.get("variant") != "trainer":
                return ["the counting trainer is on in "
                        "/game blackjack trainer."]
            if s.get("count_bonus"):
                return ["you already called the count this hand."]
            digits = t[6:].strip().lstrip("-")
            if not digits.isdigit():
                return ["'count <n>' — guess the running count."]
            guess = -int(digits) if t[6:].strip().startswith("-") \
                else int(digits)
            if guess == int(s.get("count", 0)):
                s["count_bonus"] = 10
                return [f"🎯 the count IS {s['count']} — correct! +10."]
            return [f"the count is {s['count']}, not {guess} — "
                    "keep counting."]
        if t == "hit":
            s["natural"] = False  # a drawn card ends the dealt natural
            s["player"].append(s["deck"].pop())
            self._count_card(room, s["player"][-1])
            val = self._hand_value(s["player"])
            out = [f"you draw [{self._card_name(s['player'][-1])}] — "
                   f"{self._render_hand(s['player'])} ({val})"]
            if val > 21:
                s["done"] = True
                s["result"] = "bust"
                out.append("💥 bust — you lose.")
            elif val == 21:
                s["done"] = True
                out.extend(self._dealer_play(room))
            return out
        if t == "stand":
            s["done"] = True
            return self._dealer_play(room)
        if t == "double":
            if len(s["player"]) != 2:
                return ["can only double on the first two cards"]
            purse = table_purse(room)
            if purse is not None and not player.is_ai:
                add = int(s["bet"])
                if not purse.debit(player, add, "blackjack double"):
                    return [f"doubling stakes 🪙 {add} more — "
                            f"your balance is {purse.balance(player)} "
                            f"in the {purse.name}, not enough"]
                s["escrow"] = int(s.get("escrow", 0)) + add
            s["bet"] *= 2
            s["natural"] = False
            s["player"].append(s["deck"].pop())
            self._count_card(room, s["player"][-1])
            out = [f"doubled to 🪙 {s['bet']}, drew "
                   f"[{self._card_name(s['player'][-1])}]"]
            s["done"] = True
            out.extend(self._dealer_play(room))
            return out
        if t == "split":
            if len(s["player"]) != 2 or s["player"][0] != s["player"][1]:
                return ["can only split a pair"]
            purse = table_purse(room)
            if purse is not None and not player.is_ai:
                add = int(s["bet"])
                if not purse.debit(player, add, "blackjack split"):
                    return [f"splitting stakes 🪙 {add} more — "
                            f"your balance is {purse.balance(player)} "
                            f"in the {purse.name}, not enough"]
                s["escrow"] = int(s.get("escrow", 0)) + add
            s["split_bet"] = int(s["bet"])
            s["natural"] = False
            s["split"] = [s["player"][1]]
            s["player"] = [s["player"][0]]
            s["player"].append(s["deck"].pop())
            self._count_card(room, s["player"][-1])
            s["split"].append(s["deck"].pop())
            self._count_card(room, s["split"][-1])
            out = ["split into two hands:",
                   f"hand 1: {self._render_hand(s['player'])} "
                   f"({self._hand_value(s['player'])})",
                   f"hand 2: {self._render_hand(s['split'])} "
                   f"({self._hand_value(s['split'])})",
                   "playing hand 1 — hit / stand"]
            return out
        return ["hit / stand / double / split"]

    def _dealer_play(self, room: Room) -> list[str]:
        s = room.state
        out = [f"dealer reveals: {self._render_hand(s['dealer'])} "
               f"({self._hand_value(s['dealer'])})"]
        while self._hand_value(s["dealer"]) < 17:
            s["dealer"].append(s["deck"].pop())
            self._count_card(room, s["dealer"][-1])
            out.append(f"dealer draws [{self._card_name(s['dealer'][-1])}] — "
                       f"{self._hand_value(s['dealer'])}")
        dealer_val = self._hand_value(s["dealer"])
        player_val = self._hand_value(s["player"])
        if dealer_val > 21:
            s["result"] = "dealer_bust"
            out.append("🏆 dealer busts — you win!")
        elif player_val > dealer_val:
            s["result"] = "win"
            out.append("🏆 you win!")
        elif player_val < dealer_val:
            s["result"] = "lose"
            out.append("dealer wins.")
        else:
            s["result"] = "push"
            out.append("push — bet returned.")
        if s.get("split") is not None:
            # the second split hand stands as dealt and settles
            # against the same dealer hand
            v2 = self._hand_value(s["split"])
            if dealer_val > 21 or v2 > dealer_val:
                s["result2"] = "win"
                out.append(f"hand 2: {self._render_hand(s['split'])} "
                           f"({v2}) — 🏆 wins.")
            elif v2 < dealer_val:
                s["result2"] = "lose"
                out.append(f"hand 2: {self._render_hand(s['split'])} "
                           f"({v2}) — loses.")
            else:
                s["result2"] = "push"
                out.append(f"hand 2: {self._render_hand(s['split'])} "
                           f"({v2}) — push.")
        return out

    def ai_turn(self, room, mind):
        return []

    def is_over(self, room):
        return room.state.get("done", False)

    def winner(self, room):
        s = room.state
        if s.get("split") is not None and s.get("done"):
            # a split table is won on the combined money result
            net = self._wager_math(room)[1]
            if net > 0:
                return room.players[0] if room.players else None
            if net < 0:
                return Player(key="ai:dealer", platform="ai",
                              name="The Dealer", is_ai=True)
            return "draw"
        r = s.get("result", "")
        if r in {"win", "dealer_bust"}:
            return room.players[0] if room.players else None
        if r == "push":
            return "draw"
        return Player(key="ai:dealer", platform="ai", name="The Dealer", is_ai=True)

    # ── wager math: everything settles from the escrow ──

    @staticmethod
    def _hand_credit(result: str, bet: int, natural: bool = False) -> int:
        """Total credit for one hand on a win line: a plain win pays
        1:1 (stake + equal winnings), blackjack pays 3:2, a push
        returns the stake, anything else returns nothing."""
        if result in {"win", "dealer_bust"}:
            if natural:
                return bet + (3 * bet) // 2
            return 2 * bet
        if result == "push":
            return bet
        return 0

    def _wager_math(self, room: Room) -> tuple[int, int]:
        """(total credit, net) for the finished hand, from state
        alone — pure, so score() and the settle read the same truth."""
        s = room.state
        bet = int(s.get("bet", 0))
        natural = bool(s.get("natural")) \
            and len(s.get("player", [])) == 2 \
            and self._hand_value(s["player"]) == 21
        start = s.get("dealer_start") or []
        dealer_natural = len(start) == 2 \
            and self._hand_value(list(start)) == 21
        if natural and dealer_natural:
            credit = bet  # blackjack vs blackjack — push
        elif natural:
            credit = bet + (3 * bet) // 2
        else:
            credit = self._hand_credit(s.get("result", ""), bet)
        escrow = int(s.get("escrow", 0))
        if s.get("split") is not None:
            split_bet = int(s.get("split_bet", 0)) or bet
            credit += self._hand_credit(s.get("result2", ""), split_bet)
            if escrow <= 0:
                escrow = bet + split_bet
        elif escrow <= 0:
            escrow = bet
        # pairs side bet settles from its own escrow: the side
        # credit (0 when the deal missed) against the 5 staked.
        credit += int(s.get("side_credit", 0))
        escrow += int(s.get("side_escrow", 0))
        return credit, credit - escrow

    def score(self, room, player):
        # net coins, plus the trainer's count bonus when earned.
        return self._wager_math(room)[1] + \
            int(room.state.get("count_bonus", 0))

    def wager_settle(self, room, player):
        s = room.state
        purse = table_purse(room)
        if purse is None or player.is_ai:
            return None
        if s.get("wager_settled"):
            # the guard remembers the reason too (slice 189): a
            # retried settle — the group estate's credit survives a
            # rollback, so the retry short-circuits here — must
            # re-issue the original reason, not the generic one.
            # Rooms settled before this landed have no wager_why
            # and fall back to the old generic reason.
            return (int(s.get("wager_net", 0)),
                    s.get("wager_why") or "blackjack wager")
        escrow = int(s.get("escrow", 0))
        if not s.get("done"):
            # table closed mid-hand: the stake comes back whole
            if escrow > 0:
                purse.credit(player, escrow, "blackjack bet refund")
            s["wager_settled"] = True
            s["wager_net"] = 0
            s["wager_why"] = "blackjack bet refunded — table closed"
            return (0, "blackjack bet refunded — table closed")
        credit, net = self._wager_math(room)
        if credit > 0:
            purse.credit(player, credit, "blackjack payout")
        if net > 0:
            why = f"blackjack paid {credit} on {escrow} staked"
        elif net == 0:
            why = "blackjack push — stake returned"
        else:
            why = "blackjack wager lost"
        s["wager_settled"] = True
        s["wager_net"] = net
        s["wager_why"] = why
        return (net, why)

    def wager_leave(self, room, player):
        s = room.state
        purse = table_purse(room)
        if purse is None or player.is_ai or s.get("done"):
            return None
        escrow = int(s.get("escrow", 0))
        if escrow <= 0:
            return None
        purse.credit(player, escrow, "blackjack bet refund")
        s["escrow"] = 0
        s["wager_settled"] = True
        s["wager_net"] = 0
        # the leave refunds the stake: a later settle that hits
        # the guard re-issues this reason (slice 189).
        s["wager_why"] = "blackjack bet refunded"
        return (f"{player.name}'s 🪙 {escrow} blackjack bet "
                "was refunded.")


# ── 2. roulette ─────────────────────────────────────────────────────────────

class RouletteGame(MultiGame):
    name = "roulette"
    description = "bet on numbers, colors, dozens — spin the wheel"
    min_players = 1
    max_players = 6
    ai_seats = 0
    move_timeout = 0
    takes_wagers = True
    #: provably fair: the spin is drawn from the committed sequence
    fair = True
    rules = ("Bet on a number (0–36), color (red/black), or dozen "
             "(1st/2nd/3rd). The wheel spins, the ball lands, payouts: "
             "number 35:1, color 1:1, dozen 2:1. 0 is green, neither "
             "red nor black. 🔒 every spin is provably fair. "
             "'strategy <red|black|martingale|dozen1>' saves a betting "
             "strategy — it auto-bets at the next table (martingale "
             "doubles after a loss, back to base after a win). "
             "/game roulette night: a group shared wheel — everyone "
             "bets, anyone spins, one ball settles every bet.")

    RED = {1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36}

    #: saved betting strategies (see load_history / save_history).
    STRATEGIES = {
        "red": "always bet red",
        "black": "always bet black",
        "martingale": "double after a loss, base after a win (on red)",
        "dozen1": "always bet dozen 1",
    }
    #: the night variant — one wheel, many bettors.
    variants = {
        "night": "group shared wheel — everyone bets, anyone spins",
    }

    def load_history(self, store, player):
        prof = store.get(player.key)
        if prof is None:
            return {}
        return dict(prof.per_game.get("roulette", {}) or {})

    def save_history(self, store, player, state):
        prof = store.get(player.key)
        if prof is None:
            return
        data = dict(prof.per_game.get("roulette", {}) or {})
        if state.get("strategy"):
            data["strategy"] = state["strategy"]
        if state.get("strategy") == "martingale":
            # the next table's stake: base after a win, double
            # after a loss — uncapped, the balance is the only
            # limit, and a failed debit just means no auto-bet.
            data["next_bet"] = int(state.get("martingale_next", 10))
        prof.per_game["roulette"] = data
        store._upsert(prof)

    def new_state(self, rng: random.Random,
                  history: dict | None = None,
                  variant: str = "") -> dict[str, Any]:
        history = history or {}
        strategy = str(history.get("strategy", "") or "")
        amount = 10
        if strategy == "martingale":
            amount = int(history.get("next_bet", 10) or 10)
        return {"bet_type": "", "bet_value": None, "amount": amount,
                "result": None, "done": False,
                "strategy": strategy if strategy in self.STRATEGIES
                else "",
                "variant": variant or "",
                "night": variant == "night",
                # night mode: one bet + escrow + net per player key.
                "bets": {}, "night_escrow": {}, "night_payout": {},
                "martingale_next": amount,
                # wager state: the stake escrowed from the purse,
                # the total-credit multiplier on a win, the credit
                # itself, and the settle guard.
                "escrow": 0, "mult": 0, "credit": 0,
                "wager_settled": False, "wager_net": 0}

    def _apply_strategy(self, room, player) -> str:
        """Auto-place the saved strategy bet at table open."""
        s = room.state
        strategy = s.get("strategy", "")
        if not strategy or s.get("bet_type"):
            return ""
        if strategy == "red":
            return self._place_bet(room, player, "color", "red",
                                   "red (pays 1:1)")
        if strategy == "black":
            return self._place_bet(room, player, "color", "black",
                                   "black (pays 1:1)")
        if strategy == "dozen1":
            return self._place_bet(room, player, "dozen", 1,
                                   "dozen 1 (pays 2:1)")
        if strategy == "martingale":
            return self._place_bet(room, player, "color", "red",
                                   "red (pays 1:1)")
        return ""

    def _spin(self, rng: random.Random) -> int:
        return rng.randint(0, 36)

    def _fair_spin(self, room: Room) -> int:
        fair = (room.state or {}).get("fair")
        if fair is not None:
            return draw_int(fair, "spin", 0, 36)
        return room.rng().randint(0, 36)

    def _color(self, num: int) -> str:
        if num == 0:
            return "green"
        return "red" if num in self.RED else "black"

    def setup(self, room, mind):
        s = room.state
        if s.get("night"):
            text = ("🎡 roulette night — the shared wheel:\n"
                    "  everyone bets (bet red / black / dozen 1 / "
                    "number <n>), then anyone says 'spin' — one ball "
                    "settles every bet on the table.")
        else:
            text = ("roulette — place your bet:\n"
                    "  bet number <0-36> — pays 35:1\n"
                    "  bet red / black — pays 1:1\n"
                    "  bet dozen 1 / 2 / 3 — pays 2:1\n"
                    "then 'spin' to roll the wheel.")
        bal = _balance_line(room)
        if bal:
            text += f"\n{bal}"
        human = _human(room)
        if human is not None and s.get("strategy") \
                and not s.get("night"):
            auto = self._apply_strategy(room, human)
            if auto:
                text += (f"\n🎯 strategy {s['strategy']}: {auto}")
        return text

    def on_join(self, room, player, mind):
        if room.state.get("night"):
            return (f"{player.name} joins the shared wheel — bet, "
                    "then anyone spins.")
        return ""

    def _place_bet(self, room, player, kind, value, label):
        """Set the bet.  The first placement escrows the stake from
        the purse; moving the bet afterwards keeps the same stake.
        In night mode the bet is per-player: each bettor stakes
        their own coins into their own escrow."""
        s = room.state
        purse = table_purse(room)
        if s.get("night"):
            bets = s.setdefault("bets", {})
            esc = s.setdefault("night_escrow", {})
            key = player.key
            if purse is None or player.is_ai:
                bets[key] = {"type": kind, "value": value,
                             "amount": int(s.get("amount", 10)),
                             "name": player.name}
                return f"{player.name} bets on {label}"
            if key in bets and int(esc.get(key, 0)) > 0:
                bets[key] = {"type": kind, "value": value,
                             "amount": int(esc[key]),
                             "name": player.name}
                return (f"{player.name} moves their bet to {label} "
                        "(stake already taken)")
            amt = int(s.get("amount", 10))
            if not purse.debit(player, amt, "roulette night bet"):
                return (f"a bet stakes 🪙 {amt} — your balance is "
                        f"{purse.balance(player)} in the {purse.name}, "
                        "not enough")
            esc[key] = amt
            bets[key] = {"type": kind, "value": value, "amount": amt,
                         "name": player.name}
            return (f"{player.name} bets {amt} on {label} — taken "
                    "from your balance")
        if purse is None or player.is_ai:
            s["bet_type"] = kind
            s["bet_value"] = value
            return f"bet {s['amount']} on {label}"
        if int(s.get("escrow", 0)) <= 0:
            if not purse.debit(player, int(s["amount"]),
                               "roulette bet"):
                return (f"a bet stakes 🪙 {s['amount']} — your "
                        f"balance is {purse.balance(player)} in the "
                        f"{purse.name}, not enough")
            s["escrow"] = int(s["amount"])
            s["bet_type"] = kind
            s["bet_value"] = value
            return (f"bet {s['amount']} on {label} — taken from "
                    "your balance")
        s["bet_type"] = kind
        s["bet_value"] = value
        return (f"bet moved: {s['amount']} on {label} "
                "(stake already taken)")

    def describe_options(self, room) -> list[str]:
        # real moves: the bets the rules name — and, once a bet is
        # placed, the spin itself. A button IS the bet.
        s = room.state
        if s.get("night"):
            opts = ["bet red", "bet black", "bet dozen 1",
                    "bet number 7"]
            if s.get("bets"):
                opts.append("spin")
            return opts
        if s.get("bet_type"):
            return ["spin"]
        return ["bet red", "bet black", "bet dozen 1", "bet dozen 2",
                "bet dozen 3", "bet number 7"]

    def _resolve_bet(self, bet_type: str, bet_value: Any, num: int) -> int:
        """Total-credit multiplier for one bet against the landed
        number: 36 for a called number, 2 for a colour, 3 for a
        dozen, 0 for a miss."""
        if bet_type == "number" and bet_value == num:
            return 36
        if bet_type == "color" and bet_value == self._color(num):
            return 2
        if bet_type == "dozen":
            dozen = (num - 1) // 12 + 1 if num > 0 else 0
            if dozen == bet_value:
                return 3
        return 0

    def on_move(self, room, player, text, mind):
        s = room.state
        t = text.strip().lower()
        if s["done"]:
            return ["game over — start a new one with /game roulette"]
        if t.startswith("strategy "):
            name = t[9:].strip()
            if name in self.STRATEGIES:
                s["strategy"] = name
                out = [f"🎯 strategy saved: {name} — "
                       f"{self.STRATEGIES[name]}. It auto-bets at "
                       "your next table."]
                if not s.get("bet_type") and not s.get("night"):
                    auto = self._apply_strategy(room, player)
                    if auto:
                        out.append(auto)
                return out
            if name == "none":
                s["strategy"] = ""
                return ["strategy cleared — you bet by hand now."]
            return ["strategies: "
                    + ", ".join(sorted(self.STRATEGIES))
                    + " — or 'strategy none'."]
        if t.startswith("bet "):
            parts = t.split()
            if len(parts) < 2:
                return ["bet number <n> / bet red / bet black / bet dozen <1-3>"]
            kind = parts[1]
            if kind == "number" and len(parts) >= 3 and parts[2].isdigit():
                n = int(parts[2])
                if 0 <= n <= 36:
                    return [self._place_bet(
                        room, player, "number", n,
                        f"number {n} (pays 35:1)")]
            elif kind in {"red", "black"}:
                return [self._place_bet(
                    room, player, "color", kind,
                    f"{kind} (pays 1:1)")]
            elif kind == "dozen" and len(parts) >= 3 and parts[2] in {"1", "2", "3"}:
                return [self._place_bet(
                    room, player, "dozen", int(parts[2]),
                    f"dozen {parts[2]} (pays 2:1)")]
            return ["bet number <n> / bet red / bet black / bet dozen <1-3>"]
        if t == "spin":
            if s.get("night"):
                bets = s.get("bets") or {}
                if not bets:
                    return ["place a bet first"]
                num = self._fair_spin(room)
                color = self._color(num)
                s["result"] = num
                s["done"] = True
                out = [f"🎡 the wheel spins… **{num} {color}** — "
                       f"one ball settles {len(bets)} bet(s):"]
                for key, bet in bets.items():
                    mult = self._resolve_bet(bet["type"],
                                             bet["value"], num)
                    amt = int(bet["amount"])
                    net = amt * mult - amt if mult else -amt
                    s.setdefault("night_payout", {})[key] = net
                    if mult:
                        out.append(f"🏆 {bet['name']} wins "
                                   f"🪙 {amt * mult}.")
                    else:
                        out.append(f"{bet['name']} loses 🪙 {amt}.")
                return out
            if not s["bet_type"]:
                return ["place a bet first"]
            num = self._fair_spin(room)
            color = self._color(num)
            s["result"] = num
            s["done"] = True
            out = [f"the wheel spins… **{num} {color}**"]
            won = False
            # total-credit multipliers: the stated odds (35:1 / 1:1
            # / 2:1 profit) PLUS the stake back — that is what
            # actually lands in the purse.
            mult_total = self._resolve_bet(s["bet_type"],
                                           s["bet_value"], num)
            if mult_total:
                won = True
                if s["bet_type"] == "number":
                    feed(room,
                         f"{player.name} calls the number {num} — "
                         f"it lands, 🪙 {s['amount'] * 35}!",
                         big=True)
            if won:
                credit = s["amount"] * mult_total
                s["mult"] = mult_total
                s["credit"] = credit
                # score is the NET result: profit after the stake
                s["payout"] = credit - s["amount"]
                out.append(f"🏆 you win 🪙 {credit}!")
            else:
                out.append(f"you lose 🪙 {s['amount']}.")
                s["payout"] = -s["amount"]
            if s.get("strategy") == "martingale":
                # next table: base after a win, double after a
                # loss — uncapped, the balance is the only limit.
                s["martingale_next"] = 10 if won \
                    else int(s["amount"]) * 2
            return out
        return ["bet <type> then spin"]

    def ai_turn(self, room, mind):
        return []

    def is_over(self, room):
        return room.state.get("done", False)

    def winner(self, room):
        s = room.state
        if s.get("night"):
            payouts = s.get("night_payout") or {}
            if not payouts:
                return Player(key="ai:roulette", platform="ai",
                              name="The House", is_ai=True)
            best_key = max(payouts, key=lambda k: payouts[k])
            if payouts[best_key] <= 0:
                return Player(key="ai:roulette", platform="ai",
                              name="The House", is_ai=True)
            for p in room.players:
                if p.key == best_key:
                    return p
            return Player(key="ai:roulette", platform="ai",
                          name="The House", is_ai=True)
        payout = room.state.get("payout", 0)
        if payout > 0:
            return room.players[0] if room.players else None
        return Player(key="ai:roulette", platform="ai", name="The House", is_ai=True)

    def score(self, room, player):
        if room.state.get("night"):
            return int((room.state.get("night_payout") or {})
                       .get(player.key, 0))
        return room.state.get("payout", 0)

    def wager_settle(self, room, player):
        s = room.state
        purse = table_purse(room)
        if purse is None or player.is_ai:
            return None
        if s.get("wager_settled"):
            # the guard remembers the reason too (slice 189) —
            # see the blackjack early return for why.
            return (int(s.get("wager_net", 0)),
                    s.get("wager_why") or "roulette wager")
        if s.get("night"):
            # night mode: each bettor settles their own escrow.
            # Per-player settled guard — the engine may call settle
            # once per player, but a second call must never credit
            # the same escrow twice.
            settled = set(s.get("night_settled") or [])
            if player.key in settled:
                # the per-player reason rides with the per-player
                # guard (slice 189): a retried night settle
                # re-issues it instead of the generic reason.
                why = ((s.get("night_why") or {}).get(player.key)
                       or "roulette night wager")
                return (int((s.get("night_payout") or {})
                            .get(player.key, 0)), why)
            escrow = int((s.get("night_escrow") or {})
                         .get(player.key, 0))
            if not s.get("done"):
                if escrow > 0:
                    purse.credit(player, escrow, "roulette bet refund")
                settled.add(player.key)
                s["night_settled"] = sorted(settled)
                s.setdefault("night_why", {})[player.key] = \
                    "roulette bet refunded — table closed"
                return (0, "roulette bet refunded — table closed")
            net = int((s.get("night_payout") or {})
                      .get(player.key, 0))
            credit = escrow + net
            if credit > 0:
                purse.credit(player, credit, "roulette payout")
            settled.add(player.key)
            s["night_settled"] = sorted(settled)
            if net > 0:
                why = f"roulette night paid {credit} on {escrow} staked"
            elif escrow > 0:
                why = "roulette night wager lost"
            else:
                why = "roulette night — no wager"
            s.setdefault("night_why", {})[player.key] = why
            return (net, why)
        escrow = int(s.get("escrow", 0))
        if not s.get("done"):
            # table closed before the spin: the stake comes back
            if escrow > 0:
                purse.credit(player, escrow, "roulette bet refund")
            s["wager_settled"] = True
            s["wager_net"] = 0
            s["wager_why"] = "roulette bet refunded — table closed"
            return (0, "roulette bet refunded — table closed")
        net = int(s.get("payout", 0))
        credit = escrow + net
        if credit > 0:
            purse.credit(player, credit, "roulette payout")
        if net > 0:
            why = (f"roulette paid {credit} on a "
                   f"{int(s.get('amount', 0))} bet")
        elif escrow > 0:
            why = "roulette wager lost"
        else:
            why = "roulette — no wager"
        s["wager_settled"] = True
        s["wager_net"] = net
        s["wager_why"] = why
        return (net, why)

    def wager_leave(self, room, player):
        s = room.state
        purse = table_purse(room)
        if purse is None or player.is_ai or s.get("done"):
            return None
        escrow = int(s.get("escrow", 0))
        if escrow <= 0:
            return None
        purse.credit(player, escrow, "roulette bet refund")
        s["escrow"] = 0
        s["wager_settled"] = True
        s["wager_net"] = 0
        # the leave refunds the stake: a later settle that hits
        # the guard re-issues this reason (slice 189).
        s["wager_why"] = "roulette bet refunded"
        return (f"{player.name}'s 🪙 {escrow} roulette bet "
                "was refunded.")


# ── 3. slots ────────────────────────────────────────────────────────────────

class SlotsGame(MultiGame):
    name = "slots"
    description = "3 reels, match symbols — cherries, bars, sevens, jackpot"
    min_players = 1
    max_players = 1
    ai_seats = 0
    move_timeout = 0
    takes_wagers = True
    #: provably fair: the reels are drawn from the committed sequence
    fair = True
    rules = ("Spin the reels. Three matching symbols pays: cherries 2x, "
             "bars 5x, sevens 10x. Three diamonds = JACKPOT 100x — "
             "plus the progressive jackpot, which grows with every "
             "spin on the table and pays out on three diamonds. "
             "Two matching symbols pays 1x (break even). "
             "🔒 every spin is provably fair. "
             "/game slots music|fruit|space plays a themed machine "
             "with its own symbol set.")

    #: themed machines — each has its own symbol set and the same
    #: weight shape (common → rare). The top symbol is the jackpot.
    THEMES: dict[str, tuple[str, ...]] = {
        "fruit": ("🍒", "🍋", "🍊", "🔔", "⭐", "7️⃣", "💎"),
        "music": ("🎵", "🎶", "🎤", "🎧", "🎸", "🥁", "🎹"),
        "space": ("🌑", "⭐", "🪐", "☄️", "🚀", "👽", "🌟"),
    }
    #: per-theme triple multipliers, keyed by symbol index in the
    #: theme set: index 0 pays 2x, 1 pays 3x, 2 pays 3x, 3 pays 5x,
    #: 4 pays 3x, 5 pays 10x, 6 (top) pays 100x.
    THEME_MULTS = (2, 3, 3, 5, 3, 10, 100)

    SYMBOLS = ("🍒", "🍋", "🍊", "🔔", "⭐", "7️⃣", "💎")
    WEIGHTS = (30, 20, 20, 15, 10, 4, 1)  # diamonds rare, cherries common

    #: themed machine variants.
    variants = {
        "music": "the music machine — 🎵🎶🎤🎧🎸🥁🎹",
        "fruit": "the classic fruit machine",
        "space": "the space machine — 🌑⭐🪐☄️🚀👽🌟",
    }

    @classmethod
    def spin_frames(cls, reels: list[str]) -> list[str]:
        """The live-edit spin animation: frame 0 is the sent
        message (all reels still spinning); each later frame lands
        one more reel, and the settled result (built by
        :meth:`on_move`, not here) is the final frame.  At Telegram's
        ~1 edit/s per message the honest animation is 2–3 frames
        over ~2–3s, not a smooth reel — the frames are the spin the
        player actually sees, in place, on the same message."""
        spin = "🎰"
        return [
            f"[ {spin} ] [ {spin} ] [ {spin} ]\n🎰 spinning…",
            (f"[ {reels[0]} ] [ {spin} ] [ {spin} ]\n"
             "🎰 spinning…"),
            (f"[ {reels[0]} ] [ {reels[1]} ] [ {spin} ]\n"
             "🎰 almost…"),
        ]

    def new_state(self, rng: random.Random,
                  variant: str = "") -> dict[str, Any]:
        theme = (variant or "").strip().lower()
        if theme not in self.THEMES:
            theme = "fruit"
        return {"bet": 10, "reels": [], "done": False, "payout": 0,
                "variant": variant or "", "theme": theme,
                # progressive jackpot: 10% of every stake feeds
                # the group pot; three top symbols win it.
                "jackpot_contrib": 0, "jackpot_win": False,
                # wager state: the stake escrowed from the purse,
                # the winning multiplier, and the settle guard.
                # "payout" is the NET result (credit minus stake).
                "escrow": 0, "mult": 0,
                "wager_settled": False, "wager_net": 0}

    def load_shared(self, db, room):
        from ..deepening import jackpot_pot

        pot = jackpot_pot(db, room.chat_key, "slots")
        room.state["jackpot"] = pot

    def _theme_symbols(self, room: Room) -> tuple[str, ...]:
        return self.THEMES.get(room.state.get("theme", "fruit"),
                               self.THEMES["fruit"])

    def _spin_reel(self, rng: random.Random) -> str:
        return rng.choices(self.SYMBOLS, weights=self.WEIGHTS, k=1)[0]

    def _fair_reel(self, room: Room, i: int) -> str:
        symbols = self._theme_symbols(room)
        fair = (room.state or {}).get("fair")
        if fair is not None:
            return symbols[draw_weighted(fair, f"reel:{i}", self.WEIGHTS)]
        return room.rng().choices(symbols, weights=self.WEIGHTS, k=1)[0]

    def setup(self, room, mind):
        symbols = self._theme_symbols(room)
        theme = room.state.get("theme", "fruit")
        pot = room.state.get("jackpot")
        text = (f"slots — the {theme} machine:\n"
                "  bet <amount> — set your wager\n"
                "  spin — pull the lever\n"
                "  /slots <amount> — new table: bet + first spin in "
                "one command\n"
                f"pays: {symbols[0]}×3 2x, {symbols[3]}×3 5x, "
                f"{symbols[5]}×3 10x, {symbols[6]}×3 100x + the "
                "progressive jackpot")
        if pot:
            text += f"\n💰 progressive jackpot: 🪙 {pot}"
        bal = _balance_line(room)
        return text + (f"\n{bal}" if bal else "")

    def _place_bet(self, room, player, amt):
        """Set the wager: the amount is escrowed from the purse
        NOW.  Changing the bet refunds the old stake and takes the
        new one; a bet the balance can't cover changes nothing."""
        s = room.state
        purse = table_purse(room)
        if purse is None or player.is_ai:
            s["bet"] = amt
            return f"bet set to 🪙 {amt}"
        escrow = int(s.get("escrow", 0))
        bal = purse.balance(player)
        if bal + escrow < amt:
            return (f"bet is 🪙 {amt} — your balance is 🪙 {bal} "
                    f"in the {purse.name}, not enough")
        if escrow:
            purse.credit(player, escrow, "slots bet change")
            s["escrow"] = 0
        if not purse.debit(player, amt, "slots bet"):
            return (f"bet is 🪙 {amt} — your balance is "
                    f"{purse.balance(player)} in the {purse.name}, "
                    "not enough")
        s["bet"] = amt
        s["escrow"] = amt
        return (f"bet set to 🪙 {amt} — taken from your balance "
                f"({purse.balance(player)} left)")

    def _ensure_stake(self, room, player):
        """Spin stakes the standing bet if it isn't escrowed yet.
        Returns True, or the refusal line to show the player."""
        s = room.state
        if int(s.get("escrow", 0)) > 0:
            return True
        purse = table_purse(room)
        if purse is None or player.is_ai:
            return True
        bet = int(s.get("bet", 0))
        if bet <= 0:
            return "place a bet first — bet <amount>"
        if not purse.debit(player, bet, "slots bet"):
            return (f"spin stakes 🪙 {bet} — your balance is "
                    f"{purse.balance(player)} in the {purse.name}, "
                    "not enough")
        s["escrow"] = bet
        return True

    def describe_options(self, room) -> list[str]:
        # the bet amount stays typed — 'bet <amount>' — so the
        # only safe button is the spin itself.
        return [] if room.state.get("done") else ["spin"]

    def on_move(self, room, player, text, mind):
        s = room.state
        t = text.strip().lower()
        if s["done"]:
            return ["game over — start a new one with /game slots"]
        if t.startswith("bet "):
            parts = t.split()
            if len(parts) >= 2 and parts[1].isdigit():
                amt = int(parts[1])
                if amt > 0:
                    return [self._place_bet(room, player, amt)]
            return ["bet <amount>"]
        if t == "spin":
            stake = self._ensure_stake(room, player)
            if stake is not True:
                return [stake]
            reels = [self._fair_reel(room, i) for i in range(3)]
            s["reels"] = reels
            # The runtime's spin animator reads these: the sent
            # message is frame 0, then one reel lands per second
            # until the settled result (``out``) lands as the
            # final frame — same message, edited in place.
            s["_spin_frames"] = self.spin_frames(reels)
            s["done"] = True
            # progressive jackpot: 10% of the stake feeds the
            # group pot; three top symbols win it (hook pays).
            s["jackpot_contrib"] = max(1, int(s["bet"]) // 10)
            out = [f"[ {reels[0]} ] [ {reels[1]} ] [ {reels[2]} ]"]
            symbols = self._theme_symbols(room)
            if reels[0] == reels[1] == reels[2]:
                sym = reels[0]
                idx = symbols.index(sym) if sym in symbols else 0
                mult = self.THEME_MULTS[idx]
                if idx == len(symbols) - 1:
                    s["jackpot_win"] = True
                    out.append(f"{sym}{sym}{sym} JACKPOT! {sym}{sym}{sym}")
                    feed(room,
                         f"{player.name} hits the {sym} JACKPOT — "
                         f"🪙 {s['bet'] * mult} + the progressive "
                         "jackpot!",
                         big=True)
                payout = s["bet"] * mult
                s["mult"] = mult
                # score/settle read the NET: credit minus the stake
                s["payout"] = payout - s["bet"]
                out.append(f"🏆 three {sym} — you win 🪙 {payout}!")
            elif reels[0] == reels[1] or reels[1] == reels[2] or reels[0] == reels[2]:
                s["payout"] = 0  # break even
                out.append("two matching — bet returned.")
            else:
                s["payout"] = -s["bet"]
                out.append(f"no match — you lose 🪙 {s['bet']}.")
            return out
        return ["bet <amount> then spin"]

    def ai_turn(self, room, mind):
        return []

    def is_over(self, room):
        return room.state.get("done", False)

    def winner(self, room):
        payout = room.state.get("payout", 0)
        if payout > 0:
            return room.players[0] if room.players else None
        if payout == 0:
            return "draw"
        return Player(key="ai:slots", platform="ai", name="The House", is_ai=True)

    def score(self, room, player):
        return room.state.get("payout", 0)

    def wager_settle(self, room, player):
        s = room.state
        purse = table_purse(room)
        if purse is None or player.is_ai:
            return None
        if s.get("wager_settled"):
            # the guard remembers the reason too (slice 189) —
            # see the blackjack early return for why.
            return (int(s.get("wager_net", 0)),
                    s.get("wager_why") or "slots wager")
        escrow = int(s.get("escrow", 0))
        if not s.get("done"):
            # table closed mid-wager: the stake comes back whole
            if escrow > 0:
                purse.credit(player, escrow, "slots bet refund")
            s["wager_settled"] = True
            s["wager_net"] = 0
            s["wager_why"] = "slots bet refunded — table closed"
            return (0, "slots bet refunded — table closed")
        net = int(s.get("payout", 0))
        credit = escrow + net
        if credit > 0:
            purse.credit(player, credit, "slots payout")
        if net > 0:
            why = (f"slots paid {int(s.get('mult', 0))}x on "
                   f"{int(s.get('bet', 0))}")
        elif escrow > 0 and net == 0:
            why = "slots — bet returned"
        elif escrow > 0:
            why = "slots wager lost"
        else:
            why = "slots — no wager"
        s["wager_settled"] = True
        s["wager_net"] = net
        s["wager_why"] = why
        return (net, why)

    def wager_leave(self, room, player):
        s = room.state
        purse = table_purse(room)
        if purse is None or player.is_ai or s.get("done"):
            return None
        escrow = int(s.get("escrow", 0))
        if escrow <= 0:
            return None
        purse.credit(player, escrow, "slots bet refund")
        s["escrow"] = 0
        s["wager_settled"] = True
        s["wager_net"] = 0
        # the leave refunds the stake: a later settle that hits
        # the guard re-issues this reason (slice 189).
        s["wager_why"] = "slots bet refunded"
        return (f"{player.name}'s 🪙 {escrow} slots bet "
                "was refunded.")


CASINO_GAMES: tuple[MultiGame, ...] = (
    BlackjackGame(),
    RouletteGame(),
    SlotsGame(),
)
