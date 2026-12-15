"""Laser Asteroids as a Devon engine game.

The arcade game from echelon/laser-asteroids, wired into the social game
engine as a single-player table: ``/game laser`` or ``/laser`` starts it,
then every message is a move — fly the ship, aim, shoot, watch the rocks
break. State is plain JSON-able dicts in ``room.state`` (the organ's
:class:`LaserGame` rehydrates per move), so the table survives restarts
like every other game.
"""
from __future__ import annotations

import random
import tempfile
from pathlib import Path
from typing import Any

from ..laser.game import COMMANDS, LaserGame
from ..players import Player
from .base import GAME_COMMANDS, MultiGame, Room

__all__ = ["LaserAsteroidsGame"]

#: Exact strings the brain may reply with as moves.
#: ("png" was dropped 2026-12-11: it saved a frame to a temp path on
#: the host that chat can never see — the engine's send is text-only,
#: so the field renders as text here. The PNG frame still exists for
#: the local CLI, see cmdline/commands/game.py.)
MOVE_OPTIONS = ("up", "down", "left", "right", "aim 90", "fire",
                "tick 10", "render")


class LaserAsteroidsGame(MultiGame):
    name = "laser"
    description = "laser asteroids — fly, shoot rocks, don't die"
    min_players = 1
    max_players = 2
    ai_seats = 0
    move_timeout = 0
    family = "arcade"
    rules = (
        "Fly the ship across the laser field and blast the rocks. "
        "Move: up / down / left / right. Aim: aim <degrees> (0 = east, "
        "90 = north). Fire: fire. Let the world run: tick [n]. "
        "Destroying a rock scores by size — small rocks pay 100, medium "
        "50, large 25 — and big rocks split into two smaller ones. "
        "A rock hit costs 10 health; at 0 the game is over. "
        "render shows the field again. The field renders as text in "
        "chat — score 100+ before you die and the run is a win. "
        "'upgrade <shield|laser|speed>' spends one Laser Upgrade "
        "(💎 10 in /shop): shield +20 health now, laser +5 damage "
        "per hit, speed +25% thrust. /game laser coop: two pilots, "
        "one ship — take turns flying, shared score."
    )

    #: coop: two pilots, one ship, alternating moves, shared score.
    variants = {
        "coop": "two pilots, one ship — take turns, shared score",
    }

    # ── state ────────────────────────────────────────────────────────────
    def new_state(self, rng: random.Random, variant: str = "",
                  **kw: Any) -> dict[str, Any]:
        state = LaserGame(rng).to_dict()
        state["variant"] = variant or ""
        state["coop"] = variant == "coop"
        state["upgrades"] = {"shield": 0, "laser": 0, "speed": 0}
        state["last_pilot"] = ""
        return state

    def _load(self, room: Room) -> LaserGame:
        return LaserGame.from_dict(room.state)

    def _save(self, room: Room, game: LaserGame) -> None:
        # Merge, don't replace: the engine stashes its own keys
        # (_difficulty, …) in the same blob and they must survive.
        room.state = {**room.state, **game.to_dict()}

    # ── lifecycle ────────────────────────────────────────────────────────
    def setup(self, room: Room, mind: Any) -> str:
        game = self._load(room)
        tag = ""
        if room.state.get("coop"):
            tag = ("\n👥 co-op: two pilots, one ship — take turns flying, "
                   "shared score.")
        return ("🔫 Laser Asteroids — the field is live." + tag + "\n"
                + game.render_text())

    def _pilot_turn(self, room: Room, player: Player) -> bool:
        """Co-op alternation: the same pilot can't fly twice in a
        row while the other is seated. Solo tables always pass.
        Views (render/png) and upgrades never consume a turn."""
        if not room.state.get("coop") or len(room.humans) < 2:
            return True
        last = room.state.get("last_pilot", "")
        if last and last == player.key:
            return False
        room.state["last_pilot"] = player.key
        return True

    def _pilot_note(self, room: Room, player: Player) -> str:
        other = next((p for p in room.humans
                      if p.key != player.key), None)
        if other is not None:
            return f"{other.name} flies next — take turns."
        return "not your turn."

    def on_move(self, room: Room, player: Player, text: str,
                mind: Any) -> list[str]:
        game = self._load(room)
        if game.game_over:
            return ["game over — start a new game to play again",
                    f"final score: {game.score}"]
        t = (text or "").strip().lower()
        if not t:
            return [game.render_text()]
        verb = t.split(None, 1)[0]
        if verb == "upgrade":
            # ship upgrades: one Laser Upgrade item (💎 10) per level.
            kind = t[8:].strip() if len(t) > 8 else ""
            if kind not in ("shield", "laser", "speed"):
                return ["'upgrade <shield|laser|speed>' — one Laser "
                        "Upgrade (💎 10 in /shop) per level."]
            from .base import spend_mirrored_item
            if not spend_mirrored_item(room, player, "laser_upgrade"):
                return ["no Laser Upgrade — buy one with '/game shop buy "
                        "laser_upgrade' (💎 10)."]
            ups = room.state.setdefault("upgrades", {})
            ups[kind] = int(ups.get(kind, 0)) + 1
            if kind == "shield":
                game.healthbar.health = int(game.healthbar.health) + 20
                line = (f"🛡️ shield upgrade {ups[kind]}: +20 health "
                        f"(now {game.healthbar.health}).")
            elif kind == "laser":
                game._damage_bonus = int(getattr(game, "_damage_bonus", 0)) + 5
                line = (f"🔫 laser upgrade {ups[kind]}: +5 damage per hit "
                        f"(now {10 + game._damage_bonus} per hit).")
            else:
                game._speed_mult = float(getattr(game, "_speed_mult", 1.0)) * 1.25
                line = (f"🚀 speed upgrade {ups[kind]}: thrust ×"
                        f"{game._speed_mult:.2f}.")
            self._save(room, game)
            return [line, game.render_text()]
        if verb == "render":
            return [game.render_text()]
        if verb == "png":
            path = Path(tempfile.gettempdir()) / f"laser-{room.id}.png"
            game.render_png(str(path))
            # the frame rides the gateway media path (the engine
            # drains ``_pending_media`` right after this move and
            # sends the picture) — never a bare temp path no chat
            # user can open. No-transport rigs fall back to naming
            # the file (see engine._drain_pending_media).
            room.state["_pending_media"] = {
                "path": str(path),
                "caption": f"🔫 laser — score {game.score}",
            }
            return [game.render_text()]
        if verb == "tick":
            parts = t.split()
            count = 1
            if len(parts) > 1:
                try:
                    count = int(parts[1])
                except ValueError:
                    return ["tick needs a number — tick 10"]
            if not self._pilot_turn(room, player):
                return [self._pilot_note(room, player)]
            events = game.tick_steps(count)
            self._save(room, game)
            return events + [game.render_text()]
        if verb in COMMANDS:
            if not self._pilot_turn(room, player):
                return [self._pilot_note(room, player)]
            events = game.step([t])
            self._save(room, game)
            return events + [game.render_text()]
        return ["move: up / down / left / right / aim <deg> / fire / "
                "tick [n] / render"]

    def ai_turn(self, room: Room, mind: Any) -> list[str]:
        return []

    def is_move_text(self, text: str) -> bool:
        """Only exact moves reach the table — casual chat like "fire
        that up" must not swallow a turn while a game is live. A move
        is one bare word (up, fire, render…), ``aim <deg>``,
        ``tick [n]``, or ``rotate left|right``."""
        words = (text or "").strip().lower().split()
        if not words:
            return False
        if words[0] in GAME_COMMANDS:
            return len(words) == 1
        if words[0] == "upgrade":
            return len(words) == 2 and words[1] in (
                "shield", "laser", "speed")
        if words[0] in ("up", "down", "left", "right", "fire", "render"):
            return len(words) == 1
        if words[0] == "aim":
            if len(words) != 2:
                return False
            try:
                float(words[1])
            except ValueError:
                return False
            return True
        if words[0] == "tick":
            if len(words) > 2:
                return False
            if len(words) == 2:
                try:
                    int(words[1])
                except ValueError:
                    return False
            return True
        if words[0] == "rotate":
            return len(words) == 2 and words[1] in ("left", "right")
        return False

    # ── outcome ──────────────────────────────────────────────────────────
    def is_over(self, room: Room) -> bool:
        return bool(room.state.get("game_over", False))

    def winner(self, room: Room) -> Player | str | None:
        # solo score-attack: 100+ (one small rock) is a win line the
        # player can see and aim for — below it, the rocks win.
        humans = [p for p in room.players if not p.is_ai]
        if int(room.state.get("score", 0)) >= 100:
            return humans[0] if humans else "draw"
        return Player(key="ai:laser", platform="ai",
                      name="The Rocks", is_ai=True)

    def score(self, room: Room, player: Player) -> int:
        return int(room.state.get("score", 0))

    # ── display ──────────────────────────────────────────────────────────
    def describe_options(self, room: Room) -> list[str]:
        return list(MOVE_OPTIONS) + ["upgrade shield", "upgrade laser",
                                     "upgrade speed"]

    def describe_state(self, room: Room) -> str:
        return self._load(room).describe()

    def status_line(self, room: Room) -> str:
        game = self._load(room)
        return (f"🔫 laser — score {game.score}, "
                f"health {game.healthbar.health}, "
                f"{len(game.asteroids)} rocks")
