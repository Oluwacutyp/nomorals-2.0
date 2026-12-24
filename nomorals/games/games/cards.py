"""Card games: the table family beyond the casino.

* **uno** — full UNO: colours, numbers, skip/reverse/draw-2, wild and
  wild-draw-4, UNO calls, hand-point scoring, house AI opponents, and
  the ``stack`` (draw-stacking) and ``fast`` (5-card hands) variants.

All state is pure dicts in ``room.state`` — no I/O, no clocks, fixed
seed rng — so every rule is unit-testable by scripting moves.

Turn-order note: the engine always advances the table +1 after a
move, so this game pre-sets ``room.turn`` one seat behind its target
(:meth:`UnoGame._set_next`); direction (reverse) and skips are the
game's job, applied there. Timeouts own their own semantics too
(direction-aware pass, pending draws auto-taken).
"""
from __future__ import annotations

import random
import time
from typing import Any

from ...core.limits import cap_value, register_cap
from ..ai import GameMind
from ..players import Player
from .base import MultiGame, Room, normalize_difficulty

#: Race-to points target (``NM_GAMES_UNO_POINTS_TARGET``; default
#: 500, 0 = no target: the first hand-out wins the match, as UNO
#: played before the race). Points accumulate across hands; the
#: first player to reach the target wins the match.
_UNO_POINTS_TARGET_CAP = register_cap(
    "NM_GAMES_UNO_POINTS_TARGET", 500, area="games",
    what="UNO race-to points target (0 = no target: first hand-out "
         "wins the match)")

__all__ = ["CARDS_GAMES", "UnoGame", "build_uno_deck", "uno_card_points",
           "uno_points_target"]

#: the four colours, in deck order.
UNO_COLORS: tuple[str, ...] = ("red", "green", "blue", "yellow")

#: faces on a coloured card: numbers plus the three actions.
UNO_FACES: tuple[str, ...] = (
    "0", "1", "2", "3", "4", "5", "6", "7", "8", "9",
    "skip", "reverse", "draw2",
)

#: points a card is worth when a hand is scored at the end.
_UNO_ACTION_POINTS = 20
_UNO_WILD_POINTS = 50


def build_uno_deck() -> list[str]:
    """The standard 108-card UNO deck, unshuffled.

    Per colour: one 0, two of each 1–9, two of each action
    (skip/reverse/draw-2) — 25 cards × 4 colours — plus 4 wild and
    4 wild-draw-4.
    """
    deck: list[str] = []
    for color in UNO_COLORS:
        deck.append(f"{color} 0")
        for face in UNO_FACES[1:]:
            deck.extend([f"{color} {face}"] * 2)
    deck.extend(["wild"] * 4)
    deck.extend(["wild draw4"] * 4)
    return deck


def uno_card_points(card: str) -> int:
    """Hand points for one card: face value, 20 for an action, 50
    for a wild."""
    card = (card or "").strip().lower()
    if card in ("wild", "wild draw4"):
        return _UNO_WILD_POINTS
    parts = card.split(None, 1)
    if len(parts) < 2:
        return 0
    face = parts[1].replace(" ", "")
    if face in ("skip", "reverse", "draw2"):
        return _UNO_ACTION_POINTS
    try:
        return int(face)
    except ValueError:
        return 0


def _face_of(card: str) -> str:
    """The face of a card: ``"5"``, ``"skip"``, ``"wild"``…"""
    card = (card or "").strip().lower()
    if card == "wild":
        return "wild"
    if card == "wild draw4":
        return "draw4"
    parts = card.split(None, 1)
    if len(parts) < 2:
        return ""
    return parts[1].replace(" ", "")


def _color_of(card: str) -> str:
    card = (card or "").strip().lower()
    return card.split(None, 1)[0] if card else ""


def uno_points_target() -> int:
    """Live race-to target; 0 = no target (first hand-out wins)."""
    try:
        return max(0, int(cap_value("NM_GAMES_UNO_POINTS_TARGET", 500)
                          or 0))
    except Exception:  # noqa: BLE001 - a bad knob never breaks the game
        return 500


class UnoGame(MultiGame):
    """UNO — shed your whole hand first; the last card needs 'uno'.

    Play a card matching the top card's colour or face (wilds always
    play). Skip skips the next seat, reverse flips the table
    direction (in a 2-player game it acts as a skip), draw-2 makes
    the next seat draw 2, wild-draw-4 makes them draw 4 and picks the
    colour. Playing down to one card without saying 'uno' costs +2.
    The winner scores every other hand's points. ``/game uno stack``
    lets draw cards stack onto each other; ``/game uno fast`` deals
    5-card hands.

    The match is a race: hand points accumulate across hands and
    the first player to reach the points target (500 by default,
    ``NM_GAMES_UNO_POINTS_TARGET``, 0 = no target) wins the match;
    below the target the table redeals and plays another hand.
    A player who draws a single card may play it at once when it
    plays — 'pass' keeps it and ends the turn.
    """
    name = "uno"
    description = "UNO — shed your hand, call it, take the points"
    min_players = 1
    max_players = 8
    ai_seats = 2
    move_timeout = 120.0
    family = "cards"
    difficulties = ("easy", "normal", "hard")
    variants = {
        "stack": "draw-2 / wild-draw-4 stack onto each other",
        "fast": "5-card hands, quicker tables",
    }
    rules = (
        "Play a card matching the top card's colour or face — wilds "
        "always play (name the colour: 'wild red'). Skip skips the "
        "next seat; reverse flips the direction (in a 2-player game "
        "it acts as a skip); draw-2 / wild-draw-4 make the next seat "
        "draw that many and lose the turn. Play down to one card and "
        "say 'uno' in the same message ('red 5 uno') or take +2. "
        "'draw' takes a card (or the whole pending pile) and ends "
        "your turn — but a drawn card that plays can be played at "
        "once ('pass' keeps it instead). First hand empty scores "
        "every other hand's points (numbers face, actions 20, wilds "
        "50); points add up across hands and the first player to "
        "500 wins the match (target is a knob: "
        "NM_GAMES_UNO_POINTS_TARGET, 0 = first hand-out wins). "
        "/game uno stack allows draw-stacking; /game uno fast deals "
        "5-card hands.")
    howto = ("UNO — play a card matching the colour or face ('red 5', "
             "'wild red'), or 'draw'. A drawn card that plays can be "
             "played at once. Say 'uno' when you play down to "
             "one card! First to 500 points wins the match.")
    secret_state = {"hands": "per_player"}

    # ── setup ──────────────────────────────────────────────────────
    def new_state(self, rng: random.Random,
                  variant: str = "",
                  difficulty: str = "normal") -> dict[str, Any]:
        variant = (variant or "").strip().lower()
        if variant not in ("stack", "fast"):
            variant = "classic"
        return {
            "variant": variant,
            "difficulty": normalize_difficulty(difficulty),
            "hands": {}, "draw": [], "discard": [],
            "color": "", "direction": 1, "pending": 0,
            "stack_kind": None, "scores": {}, "winner_key": None,
            "done": False,
            # the race: hand points accumulate here across hands;
            # the target is read live so the knob stays live per
            # table (0 = no target: first hand-out wins).
            "points_target": uno_points_target(),
            "match_scores": {}, "round_no": 1,
            "just_drawn": None,
        }

    def setup(self, room: Room, mind: GameMind) -> str:
        s = room.state
        rng = room.rng()
        deck = build_uno_deck()
        rng.shuffle(deck)
        hand_size = 5 if s.get("variant") == "fast" else 7
        for p in room.players:
            s["hands"][p.key] = [deck.pop() for _ in range(hand_size)]
        # flip the opener: a number card starts the table; action and
        # wild openers go back in the pile and we flip again.
        s["draw"] = deck
        top = ""
        while s["draw"]:
            top = s["draw"].pop()
            if _face_of(top).isdigit():
                break
            s["draw"].insert(0, top)
            rng.shuffle(s["draw"])
            top = ""
        if not top:  # pragma: no cover - a 108-card deck always flips
            top = "red 0"
        s["discard"] = [top]
        s["color"] = _color_of(top)
        variant = s.get("variant", "classic")
        tag = f" — {variant} mode" if variant != "classic" else ""
        first = room.players[0] if room.players else None
        who = first.name if first else "the table"
        target = int(s.get("points_target") or 0)
        race = (f"first to {target} points wins the match"
                if target > 0 else "first hand-out wins the match")
        return (f"🃏 UNO{tag} — {hand_size} cards each, {race}.\n"
                f"Top card: **{top}** ({s['color']}). "
                f"{who}, play a matching card or 'draw'.")

    # ── turn plumbing ──────────────────────────────────────────────
    def _seat_ahead(self, room: Room, steps: int = 1) -> int:
        """The seat ``steps`` ahead of the current seat, following
        the table direction."""
        n = len(room.players)
        d = int(room.state.get("direction") or 1)
        return (room.turn + d * steps) % n

    def _set_next(self, room: Room, steps: int = 1) -> None:
        """Pre-set ``room.turn`` one seat behind the target: the
        engine adds +1 after every move (human or AI), so this lands
        the turn exactly ``steps`` seats ahead of the mover."""
        n = len(room.players)
        room.turn = (self._seat_ahead(room, steps) - 1) % n

    def _next_player(self, room: Room, steps: int = 1) -> Player | None:
        if not room.players:
            return None
        return room.players[self._seat_ahead(room, steps)]

    # ── deck ───────────────────────────────────────────────────────
    def _reshuffle(self, room: Room) -> None:
        """The draw pile ran out: the discard (minus its top card)
        becomes the new draw pile."""
        s = room.state
        if len(s.get("discard") or []) <= 1:
            return
        top = s["discard"][-1]
        rest = s["discard"][:-1]
        s["discard"] = [top]
        s["draw"] = rest
        room.rng().shuffle(s["draw"])

    def _draw_cards(self, room: Room, n: int) -> list[str]:
        out: list[str] = []
        for _ in range(max(0, int(n))):
            if not room.state.get("draw"):
                self._reshuffle(room)
            if not room.state.get("draw"):
                break
            out.append(room.state["draw"].pop())
        return out

    # ── parsing ────────────────────────────────────────────────────
    @staticmethod
    def _parse_move(text: str) -> tuple[str, str | None, str | None,
                                        bool]:
        """Parse a move into (kind, card, colour, uno_called).

        kind: ``"draw"`` | ``"card"`` | ``"bad"``. ``card`` is the
        canonical card string; ``colour`` the chosen colour for a
        wild (None otherwise)."""
        t = " ".join((text or "").strip().lower().split())
        uno_called = False
        if t.endswith(" uno"):
            uno_called = True
            t = t[:-4].strip()
        elif t == "uno":
            return "bad", None, None, True
        if t == "draw":
            return "draw", None, None, uno_called
        if t.startswith("play "):
            t = t[5:].strip()
        if t.startswith("wild"):
            rest = t[4:].strip()
            # wild [draw4|draw 4] [colour] | wild [colour]
            face = "wild"
            colour = None
            if rest:
                bits = rest.split()
                if bits[0] in ("draw4", "draw"):
                    face = "wild draw4"
                    bits = bits[1:]
                    if bits and bits[0] == "4":
                        bits = bits[1:]
                if bits:
                    colour = bits[0]
            return "card", face, colour, uno_called
        bits = t.split(None, 1)
        if len(bits) != 2:
            return "bad", None, None, uno_called
        colour, face = bits[0], bits[1].replace(" ", "")
        if colour not in UNO_COLORS or face not in UNO_FACES:
            return "bad", None, None, uno_called
        return "card", f"{colour} {face}", None, uno_called

    def _playable(self, room: Room, card: str) -> bool:
        """Can this card be played on the table right now?"""
        s = room.state
        pending = int(s.get("pending") or 0)
        if pending > 0:
            # a draw pile is owed: only a matching draw card stacks
            # (stack variant), nothing else plays.
            if s.get("variant") != "stack":
                return False
            kind = s.get("stack_kind")
            return _face_of(card) == kind
        if card in ("wild", "wild draw4"):
            return True
        if _color_of(card) == s.get("color"):
            return True
        top = (s.get("discard") or [""])[-1]
        return _face_of(card) == _face_of(top)

    def _playable_cards(self, room: Room, player: Player) -> list[str]:
        hand = (room.state.get("hands") or {}).get(player.key, [])
        return [c for c in hand if self._playable(room, c)]

    # ── the play itself ────────────────────────────────────────────
    def _apply_play(self, room: Room, player: Player, card: str,
                    colour: str | None, uno_called: bool) -> list[str]:
        """Play a validated card: effects, UNO call, win check.
        Sets the next turn; returns the messages."""
        s = room.state
        hand = s["hands"][player.key]
        hand.remove(card)
        s["discard"].append(card)
        if card in ("wild", "wild draw4"):
            s["color"] = colour or "red"
        else:
            s["color"] = _color_of(card)
        face = _face_of(card)
        steps = 1
        effect = ""
        n = len(room.players)
        if face == "skip":
            steps = 2
            effect = " — next seat skipped"
        elif face == "reverse":
            s["direction"] = -int(s.get("direction") or 1)
            steps = 2 if n == 2 else 1
            effect = (" — direction flips (2-player: acts as a skip)"
                      if n == 2 else " — direction flips")
        elif face == "draw2":
            s["pending"] = int(s.get("pending") or 0) + 2
            s["stack_kind"] = "draw2"
            effect = f" — next seat owes {s['pending']}"
        elif face == "draw4":
            s["pending"] = int(s.get("pending") or 0) + 4
            s["stack_kind"] = "draw4"
            effect = f" — next seat owes {s['pending']}"
        colour_note = (f" → {s['color']}" if card.startswith("wild")
                       else "")
        out = [f"{player.name} plays **{card}**{colour_note}{effect}."]
        # the just-drawn card is spent the moment it is played (or
        # any other card is — the flag only ever names the draw).
        if (s.get("just_drawn") or {}).get("key") == player.key:
            s["just_drawn"] = None
        if not hand:
            return out + self._finish_hand(room, player)
        if len(hand) == 1:
            if uno_called:
                out.append(f"☝️ {player.name}: UNO!")
            else:
                penalty = self._draw_cards(room, 2)
                hand.extend(penalty)
                out.append(f"🤫 {player.name} forgot to call UNO — +2 "
                           f"({len(hand)} cards now).")
        self._set_next(room, steps)
        return out

    def _redeal(self, room: Room, leader: Player) -> list[str]:
        """A hand ended below the race target: fresh hands, same
        match scores, the hand-winner leads the next hand."""
        s = room.state
        rng = room.rng()
        deck = build_uno_deck()
        rng.shuffle(deck)
        hand_size = 5 if s.get("variant") == "fast" else 7
        for p in room.players:
            s["hands"][p.key] = [deck.pop() for _ in range(hand_size)]
        s["draw"] = deck
        top = ""
        while s["draw"]:
            top = s["draw"].pop()
            if _face_of(top).isdigit():
                break
            s["draw"].insert(0, top)
            rng.shuffle(s["draw"])
            top = ""
        if not top:  # pragma: no cover - a 108-card deck always flips
            top = "red 0"
        s["discard"] = [top]
        s["color"] = _color_of(top)
        s["direction"] = 1
        s["pending"] = 0
        s["stack_kind"] = None
        s["just_drawn"] = None
        s["round_no"] = int(s.get("round_no") or 1) + 1
        # the hand-winner leads: _set_next(0) lands the engine's +1
        # back on the mover's seat (room.turn is still the winner's).
        self._set_next(room, 0)
        board = ", ".join(
            f"{p.name} {int((s.get('match_scores') or {}).get(p.key, 0))}"
            for p in room.players)
        return [f"🃏 hand {int(s['round_no']) - 1} done — match: "
                f"{board}. New hand: top card **{top}** "
                f"({s['color']}). {leader.name} leads."]

    def _finish_hand(self, room: Room, player: Player) -> list[str]:
        """The hand is empty: score every other hand, add it to the
        race total, and either close the match (target reached, or
        no target at all) or redeal the next hand. The deepening
        markers (rivalry, ladder, jackpot) ride the MATCH end only
        — a mid-race hand is not a win."""
        s = room.state
        total = 0
        for key, hand in (s.get("hands") or {}).items():
            if key == player.key:
                continue
            total += sum(uno_card_points(c) for c in hand)
        match = s.setdefault("match_scores", {})
        match[player.key] = int(match.get(player.key, 0)) + total
        s["scores"][player.key] = int(match[player.key])
        target = int(s.get("points_target") or 0)
        out = [f"🏁 {player.name} goes out — UNO! "
               f"{total} points from the table's hands "
               f"(match {match[player.key]}"
               + (f"/{target}" if target > 0 else "") + ")."]
        if target > 0 and int(match[player.key]) < target:
            return out + self._redeal(room, player)
        s["winner_key"] = player.key
        s["done"] = True
        humans = [p for p in room.players if not p.is_ai]
        if len(humans) == 2:
            a, b = humans
            s["rivalry"] = {"a": a.key, "b": b.key,
                            "a_name": a.name, "b_name": b.name}
        s["ladder"] = True
        s["jackpot_contrib"] = 5
        if not player.is_ai:
            s["jackpot_win"] = True
        return out

    def _do_draw(self, room: Room, player: Player) -> list[str]:
        """Draw the owed pile (or one card). A single voluntary
        draw that plays stays in the player's hands: the turn
        stays with them and they may play the just-drawn card at
        once, or 'pass' to keep it."""
        s = room.state
        pending = int(s.get("pending") or 0)
        n = pending if pending > 0 else 1
        drawn = self._draw_cards(room, n)
        hand = s["hands"].setdefault(player.key, [])
        # a hand is never empty at the start of a turn in real play
        # (emptying it wins the hand at once) — a zero-card hand
        # here is a rig artifact, and a drawn card must not let it
        # "go out" from nothing.
        held_before = len(hand)
        hand.extend(drawn)
        s["pending"] = 0
        s["stack_kind"] = None
        note = (f"draws the {pending} owed" if pending > 0
                else "draws a card")
        out = [f"{player.name} {note} ({len(hand)} cards now)."]
        if pending == 0 and len(drawn) == 1 and held_before >= 1 \
                and self._playable(room, drawn[0]):
            # the drawn card plays: the turn stays here (the
            # engine's +1 lands back on the drawer via _set_next
            # 0) and only that card — or 'pass' — is legal next.
            s["just_drawn"] = {"key": player.key, "card": drawn[0]}
            self._set_next(room, 0)
            out.append(f"🎴 the drawn **{drawn[0]}** plays — play it "
                       "now, or 'pass' to keep it and end the turn.")
            return out
        self._set_next(room, 1)
        return out

    # ── moves ──────────────────────────────────────────────────────
    def is_move_text(self, text: str) -> bool:
        t = (text or "").strip().lower()
        if t in ("draw", "uno", "pass") or t.startswith("play "):
            return True
        first = t.split(None, 1)[0] if t.split() else ""
        return first in UNO_COLORS or first == "wild"

    def on_move(self, room: Room, player: Player, text: str,
                mind: GameMind) -> list[str]:
        s = room.state
        hand = (s.get("hands") or {}).get(player.key, [])
        # ── just-drawn ──────────────────────────────────────────
        # A drawn card that plays holds the turn: only that card
        # (or 'pass' to keep it) is legal until it is spent.
        jd = s.get("just_drawn") or {}
        if jd.get("key") == player.key:
            t = " ".join((text or "").strip().lower().split())
            if t in ("pass", "skip"):
                s["just_drawn"] = None
                self._set_next(room, 1)
                return [f"{player.name} keeps the drawn "
                        f"**{jd.get('card')}** — turn passes."]
            kind, card, colour, uno_called = self._parse_move(text)
            if kind != "card" or card != jd.get("card"):
                return [f"you drew **{jd.get('card')}** — play it, or "
                        "'pass' to keep it and end the turn."]
            if card.startswith("wild") and not colour:
                return [f"a {card} needs a colour — 'wild red', "
                        "'wild draw4 blue'…"]
            if colour and colour not in UNO_COLORS:
                return [f"“{colour}” isn't a colour — red, green, "
                        "blue, yellow."]
            return self._apply_play(room, player, card, colour,
                                    uno_called)
        kind, card, colour, uno_called = self._parse_move(text)
        if kind == "bad":
            return ["that's not a card — play '<colour> <face>' "
                    "(e.g. 'red 5', 'blue skip'), 'wild red', or "
                    "'draw'. Your hand: "
                    + ", ".join(hand)]
        if kind == "draw":
            return self._do_draw(room, player)
        assert card is not None
        if card not in hand:
            return [f"you don't hold {card} — your hand: "
                    + ", ".join(hand)]
        if card.startswith("wild") and not colour:
            return [f"a {card} needs a colour — 'wild red', "
                    "'wild draw4 blue'…"]
        if colour and colour not in UNO_COLORS:
            return [f"“{colour}” isn't a colour — red, green, blue, "
                    "yellow."]
        if not self._playable(room, card):
            top = (s.get("discard") or [""])[-1]
            pending = int(s.get("pending") or 0)
            if pending > 0:
                return [f"you owe {pending} — 'draw' to take them"
                        + (" (stack variant: play a matching draw "
                           "card to pass it on)"
                           if s.get("variant") == "stack" else "")
                        + "."]
            return [f"{card} doesn't play on **{top}** ({s.get('color')})"
                    " — match the colour or the face, or play a wild."]
        return self._apply_play(room, player, card, colour, uno_called)

    def ai_turn(self, room: Room, mind: GameMind) -> list[str]:
        me = room.current
        if me is None:
            return []
        s = room.state
        rng = room.rng()
        # a just-drawn card that plays: the house plays it (the
        # same rule the humans get — draw, see it plays, play it).
        jd = s.get("just_drawn") or {}
        if jd.get("key") == me.key and jd.get("card"):
            card = str(jd["card"])
            if card in ((s.get("hands") or {}).get(me.key, [])) \
                    and self._playable(room, card):
                hand = (s.get("hands") or {}).get(me.key, [])
                colour = None
                if card.startswith("wild"):
                    rest = [c for c in hand if c != card]
                    counts: dict[str, int] = {}
                    for c in rest:
                        col = _color_of(c)
                        if col in UNO_COLORS:
                            counts[col] = counts.get(col, 0) + 1
                    colour = (max(counts, key=lambda k: counts[k])
                              if counts else "red")
                uno_called = len(hand) == 2
                return self._apply_play(room, me, card, colour,
                                        uno_called)
            s["just_drawn"] = None
        playable = self._playable_cards(room, me)
        if not playable:
            return self._do_draw(room, me)
        pending = int(s.get("pending") or 0)
        diff = self.difficulty(room)
        if pending > 0 and s.get("variant") == "stack":
            # stacking is a choice: easy stacks rarely, hard almost
            # always.
            p_stack = {"easy": 0.3, "normal": 0.6, "hard": 0.9}[diff]
            if rng.random() >= p_stack:
                return self._do_draw(room, me)
        if diff == "easy" and rng.random() < 0.35:
            # sloppy house: draws even holding a playable card.
            return self._do_draw(room, me)
        hand = (s.get("hands") or {}).get(me.key, [])
        nxt = self._next_player(room)
        nxt_cards = len((s.get("hands") or {}).get(
            nxt.key, [])) if nxt is not None else 99

        def _value(card: str) -> tuple[int, int]:
            face = _face_of(card)
            points = uno_card_points(card)
            # defensive: the next seat is about to go out — an
            # action card is worth far more than its points.
            defensive = 0
            if nxt_cards <= 1 and face in ("skip", "reverse",
                                           "draw2", "draw4"):
                defensive = 100
            # shed high-point cards first; wilds are saved for last.
            wild_penalty = -50 if card.startswith("wild") else 0
            return (defensive, points + wild_penalty)

        card = max(playable, key=_value)
        colour = None
        if card.startswith("wild"):
            rest = [c for c in hand if c != card]
            counts: dict[str, int] = {}
            for c in rest:
                col = _color_of(c)
                if col in UNO_COLORS:
                    counts[col] = counts.get(col, 0) + 1
            colour = (max(counts, key=lambda k: counts[k])
                      if counts else "red")
        uno_called = len(hand) == 2  # playing down to one: call it
        return self._apply_play(room, me, card, colour, uno_called)

    def on_timeout(self, room: Room, player: Player,
                   mind: GameMind) -> list[str]:
        """Direction-aware pass: a staller who owes a pile draws it
        first, then the turn moves on in the table direction. No
        forfeit — a stalled UNO seat just loses the turn."""
        s = room.state
        out: list[str] = []
        # a staller holding a just-drawn card keeps it — the flag
        # clears and the turn passes like any other stall.
        jd = s.get("just_drawn") or {}
        if jd.get("key") == player.key:
            s["just_drawn"] = None
            out.append(f"⏰ {player.name} took too long — the drawn "
                       "card stays in their hand, turn passes.")
            room.turn = self._seat_ahead(room, 1)
            room.turn_started_at = time.time()
            return out
        pending = int(s.get("pending") or 0)
        if pending > 0:
            drawn = self._draw_cards(room, pending)
            hand = s["hands"].setdefault(player.key, [])
            hand.extend(drawn)
            s["pending"] = 0
            s["stack_kind"] = None
            out.append(f"⏰ {player.name} stalled and drew the "
                       f"{pending} owed.")
        else:
            out.append(f"⏰ {player.name} took too long — turn passes.")
        # no +1 follows a timeout (unlike a move), so the turn goes
        # straight to the next seat in the table direction.
        room.turn = self._seat_ahead(room, 1)
        room.turn_started_at = time.time()
        return out

    def on_leave(self, room: Room, player: Player,
                 mind: GameMind) -> str | None:
        """A leaver's cards go back in the draw pile — the deck
        stays whole for the table that plays on."""
        s = room.state
        hand = (s.get("hands") or {}).pop(player.key, [])
        if (s.get("just_drawn") or {}).get("key") == player.key:
            s["just_drawn"] = None
        if hand:
            s.setdefault("draw", []).extend(hand)
            room.rng().shuffle(s["draw"])
            return (f"{player.name} leaves — their {len(hand)} cards "
                    "go back in the pile.")
        return None

    # ── outcome ────────────────────────────────────────────────────
    def is_over(self, room: Room) -> bool:
        return bool(room.state.get("done"))

    def winner(self, room: Room) -> Player | str | None:
        key = (room.state or {}).get("winner_key")
        if key:
            w = room.player(key)
            return w if w is not None else "draw"
        return "draw" if room.state.get("done") else None

    def score(self, room: Room, player: Player) -> int:
        return int((room.state.get("scores") or {}).get(player.key, 0))

    def final_message(self, room: Room, mind: GameMind) -> str:
        w = self.winner(room)
        if isinstance(w, Player):
            pts = self.score(room, w)
            target = int((room.state or {}).get("points_target") or 0)
            race = (f" — {pts}/{target} points, race won"
                    if target > 0 else f" — {pts} points")
            return f"🏁 {w.name} wins UNO{race}!"
        return "UNO over — it's a draw."

    def describe_options(self, room: Room) -> list[str]:
        cur = room.current
        if cur is None:
            return []
        jd = (room.state or {}).get("just_drawn") or {}
        if jd.get("key") == cur.key and jd.get("card"):
            card = str(jd["card"])
            if card.startswith("wild"):
                return [f"{card} {c}" for c in UNO_COLORS] + ["pass"]
            return [card, "pass"]
        opts = []
        for card in self._playable_cards(room, cur):
            if card.startswith("wild"):
                opts.extend(f"{card} {c}" for c in UNO_COLORS)
            else:
                opts.append(card)
        opts.append("draw")
        return opts

    def describe_state(self, room: Room) -> str:
        s = room.state
        top = (s.get("discard") or ["?"])[-1]
        arrow = "→" if int(s.get("direction") or 1) > 0 else "←"
        counts = ", ".join(
            f"{p.name}: {len((s.get('hands') or {}).get(p.key, []))}"
            for p in room.players)
        pending = int(s.get("pending") or 0)
        pend = f" · owes {pending}" if pending > 0 else ""
        target = int(s.get("points_target") or 0)
        match = s.get("match_scores") or {}
        race = ""
        if target > 0 and match:
            board = ", ".join(
                f"{p.name} {int(match.get(p.key, 0))}"
                for p in room.players)
            race = f" · race to {target} — {board}"
        elif target > 0:
            race = f" · race to {target}"
        jd = s.get("just_drawn") or {}
        jd_note = (f" · {room.player(jd['key']).name} drew "
                   f"**{jd['card']}** — play it or 'pass'"
                   if jd.get("key") and jd.get("card")
                   and room.player(jd["key"]) is not None else "")
        return (f"🃏 top: **{top}** ({s.get('color')}) {arrow}"
                f"{pend} · hands — {counts}{race}{jd_note}")


CARDS_GAMES: tuple[MultiGame, ...] = (UnoGame(),)
