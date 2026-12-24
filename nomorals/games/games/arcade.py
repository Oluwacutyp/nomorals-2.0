"""Arcade games: grid-based, deterministic or simple AI, high-score oriented.

* **2048** — the sliding tile puzzle. 4×4 grid, merge equal tiles, reach 2048.
* **snake** — eat food, grow, don't hit yourself or the wall. Turn-based.
* **connect4** — drop discs into columns, align four in a row.
* **battleship** — hide your ships, hunt the AI's. Sinking all five wins.

All state is pure dicts in ``room.state``, all moves are scripted-testable.
"""
from __future__ import annotations

import random
import re
import time
from typing import Any

from ..ai import GameMind, battleship_shot, connect4_move
from ...core.limits import cap_value, register_cap
from ..players import Player
from .base import (DIFFICULTY_LEVELS, MultiGame, Room,
                   request_wallet_spend, spend_mirrored_item,
                   normalize_difficulty)
from .laser import LaserAsteroidsGame

__all__ = ["ARCADE_GAMES"]

#: Most hours of idle clicker income accrued on a return
#: (``NM_GAMES_CLICKER_OFFLINE_HOURS``; 0 = unlimited — the whole
#: time away pays out, however long). Registered so the cap census
#: sees it; read live via :func:`cap_value` so the knob stays live.
_OFFLINE_HOURS_CAP = register_cap(
    "NM_GAMES_CLICKER_OFFLINE_HOURS", 0, area="games",
    what="most hours of idle clicker income accrued per return "
         "(0 = unlimited)")

#: Banked coins a prestige costs (``NM_GAMES_CLICKER_PRESTIGE_COST``;
#: 0 = free). A prestige resets the bank and upgrades and grants a
#: permanent +25% earnings multiplier per prestige level, uncapped.
_PRESTIGE_COST_CAP = register_cap(
    "NM_GAMES_CLICKER_PRESTIGE_COST", 10000, area="games",
    what="banked coins a clicker prestige costs (0 = free)")


# ── 1. 2048 ─────────────────────────────────────────────────────────────────

class TwentyFortyEightGame(MultiGame):
    name = "2048"
    description = "slide tiles, merge equals, reach 2048"
    min_players = 1
    max_players = 1
    ai_seats = 0
    move_timeout = 0
    #: mastery-gated board: marathon 5×5 at tier 3 (Master+). More
    #: room to build, longer road to glory.
    variants = {
        "big": "marathon 5×5 board (Master mastery+)",
        "endless": "start endless — chase 4096 and 8192",
    }
    rules = ("Swipe u/d/l/r to slide all tiles. Equal tiles merge. "
             "Reach 2048 and choose: 'finish' banks the win, or "
             "'continue' keeps sliding for a high score (the win "
             "still counts when the board finally fills). "
             "The board is full and no moves left? Game over. "
             "/game 2048 big plays the 5×5 marathon (Master mastery+). "
             "/game 2048 endless starts endless — chase 4096 (+1000) "
             "and 8192 (+3000).")

    def new_state(self, rng: random.Random,
                  variant: str = "",
                  mastery: int = 0) -> dict[str, Any]:
        size = 4
        locked = ""
        if variant == "big":
            if mastery >= 3:
                size = 5
            else:
                locked = "big"
        grid = [[0] * size for _ in range(size)]
        self._spawn(grid, rng)
        self._spawn(grid, rng)
        return {"grid": grid, "score": 0, "won": False, "lost": False,
                "size": size, "locked": locked, "variant": variant,
                "started_at": time.time(), "done": False,
                "endless": variant == "endless",
                "won_announced": False, "tier_bonus": 0}

    def _spawn(self, grid: list[list[int]], rng: random.Random) -> None:
        n = len(grid)
        empty = [(r, c) for r in range(n) for c in range(n)
                 if grid[r][c] == 0]
        if not empty:
            return
        r, c = rng.choice(empty)
        grid[r][c] = 4 if rng.random() < 0.1 else 2

    def _slide_row(self, row: list[int]) -> tuple[list[int], int]:
        """Slide and merge one row leftward. Returns (new_row, points)."""
        n = len(row)
        filtered = [x for x in row if x]
        merged = []
        points = 0
        skip = False
        for i, val in enumerate(filtered):
            if skip:
                skip = False
                continue
            if i + 1 < len(filtered) and filtered[i + 1] == val:
                merged.append(val * 2)
                points += val * 2
                skip = True
            else:
                merged.append(val)
        merged += [0] * (n - len(merged))
        return merged, points

    def _move(self, grid: list[list[int]], direction: str) -> tuple[list[list[int]], int]:
        """Apply one move. Returns (new_grid, points_earned)."""
        n = len(grid)
        g = [row[:] for row in grid]
        points = 0
        if direction == "l":
            for i in range(n):
                g[i], p = self._slide_row(g[i])
                points += p
        elif direction == "r":
            for i in range(n):
                rev, p = self._slide_row(g[i][::-1])
                g[i] = rev[::-1]
                points += p
        elif direction == "u":
            for c in range(n):
                col = [g[r][c] for r in range(n)]
                col, p = self._slide_row(col)
                for r in range(n):
                    g[r][c] = col[r]
                points += p
        elif direction == "d":
            for c in range(n):
                col = [g[r][c] for r in range(n)][::-1]
                col, p = self._slide_row(col)
                col = col[::-1]
                for r in range(n):
                    g[r][c] = col[r]
                points += p
        return g, points

    def _can_move(self, grid: list[list[int]]) -> bool:
        n = len(grid)
        if any(grid[r][c] == 0 for r in range(n) for c in range(n)):
            return True
        for r in range(n):
            for c in range(n):
                val = grid[r][c]
                if c + 1 < n and grid[r][c + 1] == val:
                    return True
                if r + 1 < n and grid[r + 1][c] == val:
                    return True
        return False

    def _render(self, grid: list[list[int]], score: int) -> str:
        n = len(grid)
        top = "┌" + "────┬" * (n - 1) + "────┐"
        mid = "├" + "────┼" * (n - 1) + "────┤"
        bot = "└" + "────┴" * (n - 1) + "────┘"
        lines = [f"score: {score}", top]
        for ri, row in enumerate(grid):
            cells = "│".join(f"{x:^4}" if x else "    " for x in row)
            lines.append(f"│{cells}│")
            lines.append(mid if ri != n - 1 else bot)
        lines.append("swipe: u / d / l / r")
        return "\n".join(lines)

    def setup(self, room, mind):
        s = room.state
        out = self._render(s["grid"], s["score"])
        if s.get("locked"):
            out += ("\n🔒 the 5×5 marathon board needs Master mastery "
                    "(tier 3) — playing 4×4. (/mastery)")
        elif s.get("size", 4) == 5:
            out = "⬛ marathon 5×5 — more room, longer road.\n" + out
        elif s.get("endless"):
            out = ("♾️ endless mode — 2048 is just the start: 4096 "
                   "pays +1000, 8192 pays +3000.\n" + out)
        return out

    def describe_options(self, room) -> list[str]:
        s = room.state
        if s.get("won") and not s.get("endless") and not s.get("done"):
            return ["finish", "continue"]
        return ["u", "d", "l", "r"]

    def on_move(self, room, player, text, mind):
        s = room.state
        t = text.strip().lower()
        if s.get("won") and not s.get("endless") and not s.get("done"):
            if t in {"finish", "end", "stop", "bank"}:
                # banking the win ends the run — the win settles.
                s["done"] = True
                return [self._render(s["grid"], s["score"]),
                        f"🏆 2048 banked — final score {s['score']}."]
            if t in {"continue", "keep going", "keepgoing", "endless"}:
                s["endless"] = True
                return ["endless mode — keep sliding for a high score. "
                        "the 2048 win already counts.",
                        self._render(s["grid"], s["score"])]
        if t not in {"u", "d", "l", "r", "up", "down", "left", "right"}:
            return ["swipe u / d / l / r"]
        direction = t[0]
        new_grid, points = self._move(s["grid"], direction)
        if new_grid == s["grid"]:
            return ["no tiles moved. try another direction."]
        s["grid"] = new_grid
        s["score"] += points
        self._spawn(s["grid"], room.rng())
        n = len(s["grid"])
        hi = max(max(r) for r in s["grid"])
        # endless tiers: 4096 pays +1000, 8192 pays +3000 — each
        # tier pays once, when first reached.
        if hi >= 4096 and not s.get("tier_4096"):
            s["tier_4096"] = True
            s["tier_bonus"] = int(s.get("tier_bonus", 0)) + 1000
            out = [self._render(s["grid"], s["score"])]
            out.append("🎉 4096! +1000 tier bonus.")
            if hi >= 8192 and not s.get("tier_8192"):
                s["tier_8192"] = True
                s["tier_bonus"] = int(s.get("tier_bonus", 0)) + 3000
                out.append("🎉 8192! +3000 tier bonus.")
            if not self._can_move(s["grid"]):
                s["lost"] = True
                out.append(f"game over — final score {self.score(room, player)}.")
            return out
        if hi >= 8192 and not s.get("tier_8192"):
            s["tier_8192"] = True
            s["tier_bonus"] = int(s.get("tier_bonus", 0)) + 3000
        if any(s["grid"][r][c] >= 2048 for r in range(n) for c in range(n)):
            s["won"] = True
        if not self._can_move(s["grid"]):
            s["lost"] = True
        out = [self._render(s["grid"], s["score"])]
        if s["won"] and not s.get("won_announced"):
            out.append("🏆 you hit 2048! 'finish' banks the win, or "
                       "'continue' to keep sliding for a high score.")
            s["won_announced"] = True
        if s["lost"]:
            out.append(f"game over — final score {self.score(room, player)}.")
        return out

    def ai_turn(self, room, mind):
        return []

    def is_over(self, room):
        return bool(room.state.get("lost", False)
                    or room.state.get("done", False))

    def winner(self, room):
        # reaching 2048 IS the win — even if you keep sliding for a
        # high score afterwards and eventually fill the board.
        s = room.state
        if s.get("won"):
            humans = [p for p in room.players if not p.is_ai]
            return humans[0] if humans else "draw"
        if s.get("lost"):
            return Player(key="ai:2048", platform="ai",
                          name="The Board", is_ai=True)
        return None

    def final_message(self, room, mind):
        s = room.state
        elapsed = time.time() - float(s.get("started_at") or s.get("start") or time.time())
        mm, ss = int(elapsed // 60), int(elapsed % 60)
        size = s.get("size", 4)
        board = f" on the {size}×{size}" if size != 4 else ""
        hi = max(max(r) for r in s["grid"])
        # the final score is the tier-inclusive score — the same
        # number the leaderboard records, never the raw slide total.
        human = next((p for p in room.players if not p.is_ai), None)
        final = self.score(room, human) if human is not None \
            else int(s.get("score", 0)) + int(s.get("tier_bonus", 0))
        if s.get("won"):
            return (f"🏆 2048 reached{board} in {mm}:{ss:02d} — final "
                    f"score {final}, highest tile {hi}.")
        return (f"board's full{board} — final score {final}, "
                f"highest tile {hi}, {mm}:{ss:02d} played.")

    def score(self, room, player):
        # in-game score plus endless tier bonuses (4096 +1000,
        # 8192 +3000).
        return int(room.state.get("score", 0)) + \
            int(room.state.get("tier_bonus", 0))

    def describe_state(self, room):
        return f"score {room.state['score']}, highest tile {max(max(r) for r in room.state['grid'])}"


# ── 2. snake ────────────────────────────────────────────────────────────────

class SnakeGame(MultiGame):
    name = "snake"
    description = "eat food, grow, don't crash"
    min_players = 1
    max_players = 1
    ai_seats = 0
    move_timeout = 0
    rules = ("Move u/d/l/r. Eat food (+10 pts, +1 length). Don't hit "
             "the wall or yourself. The board is 10×10. Score 50+ "
             "before you crash and the run is a win. /game snake fast: "
             "food pays +20 and grows 2 (win line 100). /game snake "
             "insane: food pays +30, grows 3, on an 8×8 board (win "
             "line 150). /game snake daily is today's run — the daily "
             "streak is on the line.")

    #: fast/insane variants + the daily run.
    variants = {
        "fast": "food +20, grow 2 — win line 100",
        "insane": "food +30, grow 3, 8×8 board — win line 150",
    }
    supports_daily = True

    def new_state(self, rng: random.Random, variant: str = "",
                  daily: bool = False) -> dict[str, Any]:
        variant = (variant or "").strip().lower()
        if variant == "insane":
            size, food_pts, grow, win_line = 8, 30, 3, 150
        elif variant == "fast":
            size, food_pts, grow, win_line = 10, 20, 2, 100
        else:
            size, food_pts, grow, win_line = 10, 10, 1, 50
        snake = [(size // 2, size // 2)]
        food = self._place_food(snake, rng, size, size)
        return {"snake": snake, "food": food, "dir": "r",
                "score": 0, "alive": True, "size": size,
                "variant": variant, "food_pts": food_pts,
                "grow": grow, "win_line": win_line,
                "daily": bool(daily)}

    def _place_food(self, snake: list[tuple[int, int]], rng: random.Random,
                    w: int, h: int) -> tuple[int, int]:
        occupied = set(snake)
        while True:
            pos = (rng.randint(0, h - 1), rng.randint(0, w - 1))
            if pos not in occupied:
                return pos

    def _render(self, snake: list[tuple[int, int]], food: tuple[int, int],
                score: int, size: int) -> str:
        grid = [["·" for _ in range(size)] for _ in range(size)]
        for r, c in snake[1:]:
            grid[r][c] = "o"
        grid[snake[0][0]][snake[0][1]] = "@"
        grid[food[0]][food[1]] = "*"
        lines = [f"score: {score}"]
        for row in grid:
            lines.append(" ".join(row))
        lines.append("move: u / d / l / r")
        return "\n".join(lines)

    def setup(self, room, mind):
        s = room.state
        tag = ""
        if s.get("variant") == "fast":
            tag = " — fast: food +20, grow 2 (win line 100)"
        elif s.get("variant") == "insane":
            tag = " — insane: food +30, grow 3, 8×8 (win line 150)"
        if s.get("daily"):
            tag += " — today's daily run"
        out = self._render(s["snake"], s["food"], s["score"], s["size"])
        return out + (f"\n{tag.strip(' — ')}" if tag else "")

    def _place_food(self, snake: list[tuple[int, int]], rng: random.Random,
                    w: int, h: int) -> tuple[int, int]:
        occupied = set(snake)
        while True:
            pos = (rng.randint(0, h - 1), rng.randint(0, w - 1))
            if pos not in occupied:
                return pos

    def _render(self, snake: list[tuple[int, int]], food: tuple[int, int],
                score: int, size: int) -> str:
        grid = [["·" for _ in range(size)] for _ in range(size)]
        for r, c in snake[1:]:
            grid[r][c] = "o"
        grid[snake[0][0]][snake[0][1]] = "@"
        grid[food[0]][food[1]] = "*"
        lines = [f"score: {score}"]
        for row in grid:
            lines.append(" ".join(row))
        lines.append("move: u / d / l / r")
        return "\n".join(lines)

    def setup(self, room, mind):
        s = room.state
        return self._render(s["snake"], s["food"], s["score"], s["size"])

    def on_move(self, room, player, text, mind):
        s = room.state
        t = text.strip().lower()
        if t not in {"u", "d", "l", "r", "up", "down", "left", "right"}:
            return ["move u / d / l / r"]
        direction = t[0]
        opposites = {"u": "d", "d": "u", "l": "r", "r": "l"}
        if direction == opposites.get(s["dir"]):
            return ["can't reverse into yourself"]
        s["dir"] = direction
        head_r, head_c = s["snake"][0]
        deltas = {"u": (-1, 0), "d": (1, 0), "l": (0, -1), "r": (0, 1)}
        dr, dc = deltas[direction]
        new_head = (head_r + dr, head_c + dc)
        size = s["size"]
        if not (0 <= new_head[0] < size and 0 <= new_head[1] < size):
            s["alive"] = False
            return ["crashed into the wall. game over.",
                    f"final score: {s['score']}",
                    self._render(s["snake"], s["food"], s["score"], size)]
        if new_head in s["snake"]:
            s["alive"] = False
            return ["you bit yourself. game over.",
                    f"final score: {s['score']}",
                    self._render(s["snake"], s["food"], s["score"], size)]
        s["snake"].insert(0, new_head)
        if new_head == s["food"]:
            # food pays the variant rate and grows by the variant
            # amount: fast grows 2, insane grows 3.
            s["score"] += int(s.get("food_pts", 10))
            grow = int(s.get("grow", 1))
            for _ in range(grow - 1):
                s["snake"].append(s["snake"][-1])
            s["food"] = self._place_food(s["snake"], room.rng(), size, size)
        else:
            s["snake"].pop()
        return [self._render(s["snake"], s["food"], s["score"], size)]

    def describe_options(self, room) -> list[str]:
        return ["u", "d", "l", "r"]

    def ai_turn(self, room, mind):
        return []

    def is_over(self, room):
        return not room.state.get("alive", True)

    def winner(self, room):
        # solo score-attack: the win line is the variant's (50 /
        # 100 / 150) — below it, the walls win (same shape as the
        # other solo house games: a real loser, not a silent draw).
        s = room.state
        humans = [p for p in room.players if not p.is_ai]
        if s.get("score", 0) >= int(s.get("win_line", 50)):
            return humans[0] if humans else "draw"
        return Player(key="ai:snake", platform="ai",
                      name="The Walls", is_ai=True)

    def score(self, room, player):
        return room.state.get("score", 0)

    def describe_state(self, room):
        s = room.state
        return f"length {len(s['snake'])}, score {s['score']}"


# ── 3. connect four ─────────────────────────────────────────────────────────

class ConnectFourGame(MultiGame):
    name = "connect4"
    description = "drop discs, align four in a row"
    min_players = 2
    max_players = 2
    ai_seats = 1
    move_timeout = 60
    difficulties = DIFFICULTY_LEVELS
    howto = ("\U0001f534 Connect 4 — /game join to play (2 players).\n"
             "Drop a disc on your turn: just send a column number 1–7.\n"
             "First to line up four — across, down, or diagonal — wins.")
    rules = ("Drop a disc into columns 1–7. First to align four "
             "(horizontal, vertical, or diagonal) wins. The board "
             "is 6 rows × 7 columns. The house thinks ahead — deeper "
             "search on hard/expert; easy genuinely misses wins "
             "sometimes. Pick its strength with "
             "/game connect4 [easy|normal|hard|expert]. "
             "An Oracle (/game shop) suggests a column; a Second "
             "Chance undoes your last move ('undo'). Power discs: "
             "each seat has one 💣 bomb and one 🧱 blocker — 'bomb "
             "<col>' removes the bottom disc of a column, 'block "
             "<col>' drops a blocker no line can use. The house "
             "bombs your winning threats.")

    def new_state(self, rng: random.Random,
                  difficulty: str = "normal") -> dict[str, Any]:
        return {"board": [[0] * 7 for _ in range(6)], "turn": 1,
                "winner": 0, "moves": 0,
                "difficulty": normalize_difficulty(difficulty),
                "history": [],
                # power discs: one bomb + one blocker per seat.
                "power": {1: {"bomb": 1, "block": 1},
                          2: {"bomb": 1, "block": 1}}}

    def _power_for(self, s: dict, seat: int) -> dict:
        """A seat's power discs. Keys survive a JSON round-trip
        as strings (\"1\"/\"2\") but are ints in memory — read both."""
        power = s.get("power") or {}
        if seat in power:
            return power[seat]
        if str(seat) in power:
            return power[str(seat)]
        return {}

    def _snapshot(self, room) -> None:
        """Board snapshot before a drop — the take-back record for
        a Second Chance undo."""
        s = room.state
        s.setdefault("history", []).append({
            "board": [row[:] for row in s["board"]],
            "turn": s["turn"], "moves": s["moves"],
            "power": {k: dict(v) for k, v in
                      (s.get("power") or {}).items()}})

    def describe_options(self, room) -> list[str]:
        s = room.state
        opts = [str(c + 1) for c in range(7)
                if s["board"][0][c] == 0]
        power = self._power_for(s, s.get("turn", 1))
        if power.get("bomb"):
            opts.append("bomb 4")
        if power.get("block"):
            opts.append("block 4")
        return opts

    def _drop(self, board: list[list[int]], col: int, player: int) -> int:
        """Drop a disc into col. Returns the row it landed on, or -1 if full."""
        for r in range(5, -1, -1):
            if board[r][col] == 0:
                board[r][col] = player
                return r
        return -1

    def _check_win(self, board: list[list[int]], player: int) -> bool:
        for r in range(6):
            for c in range(7):
                if board[r][c] != player:
                    continue
                for dr, dc in [(0, 1), (1, 0), (1, 1), (1, -1)]:
                    count = 1
                    for i in range(1, 4):
                        nr, nc = r + dr * i, c + dc * i
                        if 0 <= nr < 6 and 0 <= nc < 7 and board[nr][nc] == player:
                            count += 1
                        else:
                            break
                    if count >= 4:
                        return True
        return False

    def _render(self, board: list[list[int]]) -> str:
        # a blocker (9) renders as 🧱 — the shared renderer would
        # show it as an empty cell, which would be a lie.
        if any(v == 9 for row in board for v in row):
            symbols = {0: "·", 1: "🔴", 2: "🟡", 9: "🧱"}
            lines = ["  1 2 3 4 5 6 7"]
            for row in board:
                lines.append(" ".join(symbols.get(x, "·") for x in row))
            return "\n".join(lines)
        from ..boards import render_board

        text = render_board("connect4", {"board": board})
        if text is not None:
            return text
        symbols = {0: "·", 1: "🔴", 2: "🟡"}
        lines = ["  1 2 3 4 5 6 7"]
        for row in board:
            lines.append(" ".join(symbols[x] for x in row))
        return "\n".join(lines)

    def _bomb(self, board: list[list[int]], col: int) -> bool:
        # remove the bottom disc of the column; gravity re-applies
        # to everything above it.
        for r in range(5, -1, -1):
            if board[r][col] != 0:
                for rr in range(r, 0, -1):
                    board[rr][col] = board[rr - 1][col]
                board[0][col] = 0
                return True
        return False

    def _block(self, board: list[list[int]], col: int) -> bool:
        # drop a blocker (9) — it occupies a cell, belongs to
        # nobody, and no line can use it.
        for r in range(5, -1, -1):
            if board[r][col] == 0:
                board[r][col] = 9
                return True
        return False

    def _power_move(self, room: Room, player: Player, kind: str,
                    col: int) -> list[str]:
        s = room.state
        seat = s["turn"]
        power = self._power_for(s, seat)
        if power.get(kind, 0) <= 0:
            return [f"no {kind} left — each seat gets one."]
        if not 0 <= col < 7:
            return [f"{kind} a column 1–7."]
        self._snapshot(room)
        if kind == "bomb":
            ok = self._bomb(s["board"], col)
        else:
            ok = self._block(s["board"], col)
        if not ok:
            s["history"].pop()
            return [f"nothing to {kind} in column {col + 1}."]
        power[kind] -= 1
        s["moves"] += 1
        s["turn"] = 3 - seat
        verb = ("💣 bombs column" if kind == "bomb"
                else "🧱 blocks column")
        return [self._render(s["board"]),
                f"{player.name} {verb} {col + 1}. "
                f"{room.players[s['turn'] - 1].name}'s turn."]

    def setup(self, room, mind):
        return f"{self._render(room.state['board'])}\n{room.players[0].name} (🔴) vs {room.players[1].name if len(room.players) > 1 else 'AI'} (🟡)\n{room.players[0].name}'s turn — drop in column 1–7."

    def on_move(self, room, player, text, mind):
        s = room.state
        t = text.strip()
        if t == "oracle":
            # 🔮 Oracle: the house's own search suggests the column
            # — a hint, not a move. The disc stays in your hand.
            if not spend_mirrored_item(room, player, "oracle"):
                return ["no Oracle — buy one with "
                        "'/game shop buy oracle' (🪙 250)."]
            col = connect4_move([row[:] for row in s["board"]],
                                s["turn"],
                                difficulty=self.difficulty(room),
                                rng=self.rng(room))
            if col < 0:
                return ["the board is full — no column to suggest."]
            return [f"🔮 the Oracle suggests column {col + 1}."]
        if t == "undo":
            # Second Chance: rewind to before YOUR last drop — the
            # board returns to how it was, and the other side moves
            # again (its reply to your undone move is rewound too).
            if not spend_mirrored_item(room, player, "second_chance"):
                return ["no Second Chance — buy one with "
                        "'/game shop buy second_chance' (🪙 150)."]
            me = room.players.index(player) + 1 \
                if player in room.players else s["turn"]
            hist = s.setdefault("history", [])
            snap = None
            for i in range(len(hist) - 1, -1, -1):
                if hist[i]["turn"] == me:
                    snap = hist[i]
                    del hist[i:]
                    break
            if snap is None:
                return ["nothing to undo yet — play a disc first."]
            s["board"] = [row[:] for row in snap["board"]]
            s["moves"] = snap["moves"]
            s["winner"] = 0
            s["power"] = {k: dict(v) for k, v in
                          (snap.get("power") or {}).items()}
            s["turn"] = 3 - me
            return [self._render(s["board"]),
                    "↩️ your last move is undone — the other side "
                    "moves again."]
        if not t.isdigit() or not (1 <= int(t) <= 7):
            # power discs: 'bomb <col>' / 'block <col>'.
            m = re.match(r"^(bomb|block)\s+(\d)$", t)
            if m:
                return self._power_move(room, player, m.group(1),
                                        int(m.group(2)) - 1)
            return ["pick a column 1–7 — or 'bomb <col>' / "
                    "'block <col>'."]
        col = int(t) - 1
        self._snapshot(room)
        row = self._drop(s["board"], col, s["turn"])
        if row < 0:
            # the column was full — the snapshot is meaningless now.
            s["history"].pop()
            return ["that column is full"]
        s["moves"] += 1
        if self._check_win(s["board"], s["turn"]):
            s["winner"] = s["turn"]
            return [self._render(s["board"]),
                    f"🏆 {player.name} wins!"]
        if s["moves"] >= 42:
            return [self._render(s["board"]), "draw — the board is full."]
        s["turn"] = 3 - s["turn"]
        return [self._render(s["board"]),
                f"{room.players[s['turn'] - 1].name}'s turn."]

    def ai_turn(self, room, mind):
        s = room.state
        me = s["turn"]
        # the house bombs a winning threat: if the human can win
        # by dropping in a column, the bomb takes the bottom disc
        # out of that column instead of playing a disc.
        power = self._power_for(s, me)
        if power.get("bomb"):
            human = 3 - me
            for col in range(7):
                trial = [row[:] for row in s["board"]]
                r = self._drop(trial, col, human)
                if r >= 0 and self._check_win(trial, human):
                    self._snapshot(room)
                    if self._bomb(s["board"], col):
                        power["bomb"] -= 1
                        s["moves"] += 1
                        s["turn"] = 3 - me
                        name = room.current.name \
                            if room.current else "the house"
                        return [f"💣 {name} bombs column {col + 1} — "
                                "your winning threat is gone.",
                                self._render(s["board"])]
                    s["history"].pop()
                    break
        col = connect4_move(s["board"], me,
                            difficulty=self.difficulty(room),
                            rng=self.rng(room))
        if col < 0:
            return ["no column left — the board is full."]
        self._snapshot(room)
        self._drop(s["board"], col, me)
        s["moves"] += 1
        name = room.current.name if room.current else "the house"
        out = [f"{name} drops in column {col + 1}",
               self._render(s["board"])]
        if self._check_win(s["board"], me):
            s["winner"] = me
            out.append(f"🏆 {name} aligns four!")
        elif s["moves"] >= 42:
            out.append("draw — the board is full.")
        else:
            s["turn"] = 3 - me
            nxt = room.players[s["turn"] - 1].name \
                if s["turn"] - 1 < len(room.players) else "?"
            out.append(f"{nxt}'s turn.")
        return out

    def is_over(self, room):
        return room.state.get("winner", 0) != 0 or room.state.get("moves", 0) >= 42

    def winner(self, room):
        w = room.state.get("winner", 0)
        if w == 0:
            return "draw"
        return room.players[w - 1] if w <= len(room.players) else None

    def score(self, room, player):
        idx = room.players.index(player) + 1 if player in room.players else 0
        return 10 if room.state.get("winner") == idx else 0


# ── 4. battleship ───────────────────────────────────────────────────────────

class BattleshipGame(MultiGame):
    name = "battleship"
    description = "hide your ships, hunt the AI's"
    min_players = 1
    max_players = 1
    ai_seats = 1
    move_timeout = 0
    difficulties = DIFFICULTY_LEVELS
    rules = ("10×10 grid. You have 5 ships (sizes 5,4,3,3,2). The AI "
             "has the same. Take turns firing coordinates (e.g. B5). "
             "Sink all five to win. The house's brain scales with "
             "difficulty — easy guesses the checkerboard, normal "
             "finishes damaged ships, hard hunts with probability "
             "maps, expert never wastes a shot. Set its strength with "
             "/game battleship [easy|normal|hard|expert]. "
             "/game battleship preset:harbor|wall|cross plays a named "
             "AI fleet layout. /game battleship fog: your hits are "
             "only revealed after every 3rd turn — you shoot blind "
             "between fog lifts.")

    #: named AI fleet layouts + the fog variant.
    variants = {
        "preset:harbor": "the harbor fleet — ships hug the edges",
        "preset:wall": "the wall fleet — horizontal rows",
        "preset:cross": "the cross fleet — one long cross",
        "fog": "hits revealed only after every 3rd turn",
    }
    PRESETS: dict[str, tuple[tuple[int, int, int, bool], ...]] = {
        # (row, col, size, horizontal) — five ships each.
        "harbor": ((0, 0, 5, True), (9, 5, 4, True), (2, 8, 3, False),
                   (5, 0, 3, False), (7, 9, 2, False)),
        "wall": ((2, 0, 5, True), (4, 3, 4, True), (6, 0, 3, True),
                 (8, 5, 3, True), (0, 7, 2, True)),
        "cross": ((4, 2, 5, True), (0, 5, 4, False), (7, 1, 3, False),
                  (1, 8, 3, False), (8, 7, 2, True)),
    }

    SHIP_SIZES = (5, 4, 3, 3, 2)

    def new_state(self, rng: random.Random,
                  difficulty: str = "normal",
                  variant: str = "") -> dict[str, Any]:
        variant = (variant or "").strip().lower()
        player_board = self._place_ships(rng)
        if variant.startswith("preset:"):
            name = variant[7:]
            ai_board = self._place_preset(name)
            if ai_board is None:
                ai_board = self._place_ships(rng)
        else:
            ai_board = self._place_ships(rng)
        return {"player": player_board, "ai": ai_board,
                "player_shots": [[0] * 10 for _ in range(10)],
                "ai_shots": [[0] * 10 for _ in range(10)],
                "turn": "player", "winner": "",
                "difficulty": normalize_difficulty(difficulty),
                "variant": variant, "preset": variant[7:]
                if variant.startswith("preset:") else "",
                "fog": variant == "fog", "fog_queue": [],
                "fog_turns": 0}

    @classmethod
    def _place_preset(cls, name: str) -> list[list[int]] | None:
        layout = cls.PRESETS.get(name)
        if not layout:
            return None
        board = [[0] * 10 for _ in range(10)]
        for r, c, size, horiz in layout:
            for i in range(size):
                board[r + (0 if horiz else i)][c + (i if horiz else 0)] = 1
        return board

    def _place_ships(self, rng: random.Random) -> list[list[int]]:
        board = [[0] * 10 for _ in range(10)]
        for size in self.SHIP_SIZES:
            placed = False
            for _ in range(1000):
                r = rng.randint(0, 9)
                c = rng.randint(0, 9)
                horiz = rng.choice([True, False])
                if horiz:
                    if c + size > 10:
                        continue
                    if any(board[r][c + i] for i in range(size)):
                        continue
                    for i in range(size):
                        board[r][c + i] = 1
                else:
                    if r + size > 10:
                        continue
                    if any(board[r + i][c] for i in range(size)):
                        continue
                    for i in range(size):
                        board[r + i][c] = 1
                placed = True
                break
            if not placed:
                pass  # rare, skip this ship
        return board

    def _parse_coord(self, text: str) -> tuple[int, int] | None:
        text = text.strip().upper()
        if len(text) < 2:
            return None
        col = ord(text[0]) - ord("A")
        if not (0 <= col < 10):
            return None
        try:
            row = int(text[1:]) - 1
        except ValueError:
            return None
        if not (0 <= row < 10):
            return None
        return row, col

    def _render_own(self, board: list[list[int]], shots: list[list[int]]) -> str:
        lines = ["  A B C D E F G H I J"]
        for r in range(10):
            cells = []
            for c in range(10):
                if shots[r][c] == 1:
                    cells.append("x")
                elif shots[r][c] == 2:
                    cells.append("o")
                elif board[r][c]:
                    cells.append("#")
                else:
                    cells.append("·")
            lines.append(f"{r + 1:<2}" + " ".join(cells))
        return "\n".join(lines)

    def _render_enemy(self, shots: list[list[int]]) -> str:
        lines = ["  A B C D E F G H I J"]
        for r in range(10):
            cells = []
            for c in range(10):
                if shots[r][c] == 1:
                    cells.append("x")
                elif shots[r][c] == 2:
                    cells.append("o")
                elif shots[r][c] == 3:
                    # fogged hit — known to have been fired, result
                    # hidden until the fog lifts.
                    cells.append("?")
                else:
                    cells.append("·")
            lines.append(f"{r + 1:<2}" + " ".join(cells))
        return "\n".join(lines)

    def _count_hits(self, shots: list[list[int]]) -> int:
        # fogged hits (3) count — the ship is hit even while the
        # fog hides the report.
        return sum(shots[r][c] in (1, 3)
                   for r in range(10) for c in range(10))

    def setup(self, room, mind):
        s = room.state
        tag = ""
        if s.get("preset"):
            tag = f" — preset fleet: {s['preset']}"
        elif s.get("fog"):
            tag = (" — 🌫️ fog: your hits are revealed only after "
                   "every 3rd turn")
        return ("battleship — your fleet:\n"
                f"{self._render_own(s['player'], s['player_shots'])}\n\n"
                "enemy waters:\n"
                f"{self._render_enemy(s['ai_shots'])}\n\n"
                f"fire at a coordinate (e.g. B5).{tag}")

    def on_move(self, room, player, text, mind):
        s = room.state
        coord = self._parse_coord(text)
        if coord is None:
            return ["fire at a coordinate like B5 or E10"]
        r, c = coord
        if s["ai_shots"][r][c]:
            return ["you already fired there"]
        s["fog_turns"] = int(s.get("fog_turns", 0)) + 1
        if s["ai"][r][c]:
            if s.get("fog"):
                # fog: the hit is recorded but hidden — the report
                # comes when the fog lifts (every 3rd turn).
                s["ai_shots"][r][c] = 3
                s.setdefault("fog_queue", []).append((r, c))
                result = "fired — 🌫️ the fog hides the result."
            else:
                s["ai_shots"][r][c] = 1
                result = "HIT!"
        else:
            s["ai_shots"][r][c] = 2
            result = "miss."
        out = [f"you fire at {text.upper()}: {result}"]
        # fog lifts every 3rd turn: all hidden hits are revealed.
        if s.get("fog") and s["fog_turns"] % 3 == 0 and s.get("fog_queue"):
            revealed = []
            for fr, fc in s["fog_queue"]:
                s["ai_shots"][fr][fc] = 1
                revealed.append(f"{chr(ord('A') + fc)}{fr + 1}")
            s["fog_queue"] = []
            out.append(f"🌫️ the fog lifts — hits at "
                       f"{', '.join(revealed)}.")
        if self._count_hits(s["ai_shots"]) >= sum(self.SHIP_SIZES):
            s["winner"] = "player"
            out.append("🏆 you sank all their ships!")
            return out
        # AI's turn
        ai_coord = self._ai_fire(room)
        if s["player"][ai_coord[0]][ai_coord[1]]:
            s["player_shots"][ai_coord[0]][ai_coord[1]] = 1
            ai_result = "HIT!"
        else:
            s["player_shots"][ai_coord[0]][ai_coord[1]] = 2
            ai_result = "miss."
        col_letter = chr(ord("A") + ai_coord[1])
        out.append(f"the AI fires at {col_letter}{ai_coord[0] + 1}: {ai_result}")
        if self._count_hits(s["player_shots"]) >= sum(self.SHIP_SIZES):
            s["winner"] = "ai"
            out.append("the AI sank all your ships. game over.")
            return out
        out.append("\nenemy waters:\n" + self._render_enemy(s["ai_shots"]))
        return out

    def describe_options(self, room) -> list[str]:
        # real moves: unfired coordinates on the enemy board, in
        # the checkerboard pattern the house itself hunts with —
        # a button IS a shot (``B5`` style, the move the rules name).
        # Once the checkerboard is exhausted the buttons fall back
        # to the remaining squares — a table must never run out of
        # buttons while ships are still afloat.
        s = room.state
        shots = s.get("ai_shots") or [[0] * 10 for _ in range(10)]
        opts = []
        for r in range(10):
            for c in range(10):
                if (r + c) % 2 == 0 and not shots[r][c]:
                    opts.append(f"{chr(ord('A') + c)}{r + 1}")
        if not opts:
            for r in range(10):
                for c in range(10):
                    if not shots[r][c]:
                        opts.append(f"{chr(ord('A') + c)}{r + 1}")
        return opts[:6]

    def _ai_fire(self, room: Room) -> tuple[int, int]:
        """The house's shot, graded by difficulty: easy checkerboards
        and pokes randomly at hits; normal checkerboards but finishes
        ships smartly; hard hunts with probability-density maps; expert
        is the hard brain with zero guessing among equals."""
        return battleship_shot(
            room.state["player_shots"], self.SHIP_SIZES,
            difficulty=self.difficulty(room), rng=self.rng(room))

    def ai_turn(self, room, mind):
        return []

    def is_over(self, room):
        return bool(room.state.get("winner"))

    def winner(self, room):
        w = room.state.get("winner")
        if w == "player":
            return room.players[0] if room.players else None
        return Player(key="ai:battleship", platform="ai", name="The AI", is_ai=True)

    def score(self, room, player):
        s = room.state
        if s.get("winner") == "player":
            return 100
        return self._count_hits(s.get("ai_shots", []))


# ── 6. clicker / idle ──────────────────────────────────────────────────────

#: What the bank buys: slug → (display name, base cost, cost growth,
#: tap power per level, coins/sec per level). Costs grow geometrically
#: per level owned; levels themselves are uncapped.
CLICKER_UPGRADES: dict[str, dict[str, Any]] = {
    "finger": {"name": "Stronger Finger", "base": 50, "growth": 1.6,
               "tap": 1, "rate": 0},
    "autoclicker": {"name": "Auto-Clicker", "base": 100, "growth": 1.6,
                    "tap": 0, "rate": 1},
    "factory": {"name": "Coin Factory", "base": 1000, "growth": 1.7,
                "tap": 0, "rate": 10},
    "mine": {"name": "Coin Mine", "base": 10000, "growth": 1.8,
             "tap": 0, "rate": 100},
}

#: Tap combo: taps inside this window build the combo; a pause
#: longer than the window resets it.
CLICKER_COMBO_WINDOW_S = 3.0
#: Each combo step adds this much tap power (multiplicative).
CLICKER_COMBO_STEP = 0.05
#: Each prestige level adds this much to ALL earnings.
CLICKER_PRESTIGE_STEP = 0.25


def clicker_upgrade_cost(slug: str, level: int) -> int:
    """Cost of the next level of ``slug`` at ``level`` owned."""
    spec = CLICKER_UPGRADES[slug]
    return int(spec["base"] * (float(spec["growth"]) ** max(0, int(level))))


def clicker_offline_hours() -> float:
    """Live offline-hours knob; 0 = unlimited."""
    try:
        return max(0.0, float(
            cap_value("NM_GAMES_CLICKER_OFFLINE_HOURS", 0) or 0))
    except Exception:  # noqa: BLE001 - a bad knob never breaks the game
        return 0.0


def clicker_prestige_cost() -> int:
    """Live prestige-cost knob; 0 = free."""
    try:
        return max(0, int(
            cap_value("NM_GAMES_CLICKER_PRESTIGE_COST", 10000) or 0))
    except Exception:  # noqa: BLE001
        return 10000


class ClickerGame(MultiGame):
    """Tap-to-earn idle game: tap for coins, buy upgrades, earn
    while away, prestige for a permanent multiplier, cash out.

    Every tap earns coins into the table bank; upgrades spend banked
    coins (never wallet coins) and pay for themselves in auto-income;
    income accrues in real time, so the bank grows between visits.
    'cashout' (or /game quit) ends the table and pays the whole bank
    into the wallet — that is the group-economy integration. The
    bank, upgrades and prestige persist across tables in the
    deepening store, so a clicker is a long game, not one sitting.
    In a group the table rotates: tap when it's your turn, income
    accrues for everyone regardless.

    Wallet spending: 'buy <upgrade> wallet' spends real wallet
    coins mid-game instead of banked ones — the engine mirrors
    the wallet into the table at setup, the purchase applies at
    once, and the engine deducts the wallet right after the move
    (a balance that moved since the mirror refunds the upgrade
    instead of keeping a purchase nobody paid for).
    """
    name = "clicker"
    description = "clicker / idle — tap for coins, upgrade, earn while away"
    min_players = 1
    max_players = 8
    ai_seats = 0
    move_timeout = 0  # no turn clock: taps are free-form, income is idle
    idle_ttl = 30 * 24 * 3600  # the table lives a month of quiet
    rules = (
        "'tap' earns coins (fast taps build a combo — each tap inside "
        "3s of the last adds +5% tap power, uncapped). 'buy <upgrade>' "
        "spends banked coins: finger (+1/tap), autoclicker (+1/sec), "
        "factory (+10/sec), mine (+100/sec) — costs grow per level, "
        "levels never cap. 'buy <upgrade> wallet' spends real wallet "
        "coins instead, mid-game, while the table runs — the wallet "
        "balance is the one the table opened with, refreshed by shop "
        "buys and every wallet purchase. 'collect' banks the idle "
        "income earned since your last move. 'prestige' resets the "
        "bank and upgrades for a permanent +25% on everything, per "
        "prestige level, forever. 'cashout' ends the table and pays "
        "the whole bank into your wallet. Income accrues while "
        "you're away — come back richer.")
    howto = ("clicker — 'tap' to earn, 'buy autoclicker' to earn "
             "while away, 'buy autoclicker wallet' to pay from your "
             "wallet mid-game, 'cashout' to bank it all into your "
             "wallet. Taps rotate around the table; income accrues "
             "for everyone.")
    variants = {}

    # ── per-player math ────────────────────────────────────────────
    @staticmethod
    def _prestige_mult(prestige: int) -> float:
        return 1.0 + CLICKER_PRESTIGE_STEP * max(0, int(prestige))

    def _upgrades(self, room: Room, key: str) -> dict[str, int]:
        # setdefault, never ``(get(...) or {})``: an empty upgrades
        # dict is falsy, and the ``or`` form writes levels into a
        # throwaway dict the room never sees.
        return room.state.setdefault("upgrades", {}).setdefault(key, {})

    def _tap_power(self, room: Room, key: str) -> float:
        ups = self._upgrades(room, key)
        base = 1 + int(ups.get("finger", 0))
        combo = (room.state.get("combo") or {}).get(key, {})
        mult = 1.0 + CLICKER_COMBO_STEP * int(combo.get("n", 0))
        prestige = int((room.state.get("prestige") or {}).get(key, 0))
        return base * mult * self._prestige_mult(prestige)

    def _rate(self, room: Room, key: str) -> float:
        ups = self._upgrades(room, key)
        per_sec = sum(
            int(ups.get(slug, 0)) * int(spec["rate"])
            for slug, spec in CLICKER_UPGRADES.items())
        prestige = int((room.state.get("prestige") or {}).get(key, 0))
        return per_sec * self._prestige_mult(prestige)

    def _accrue(self, room: Room, now: float | None = None) -> dict[str, int]:
        """Bank idle income for every human up to ``now``. Returns
        the coins accrued per player key (0 when nothing accrued)."""
        now = time.time() if now is None else float(now)
        s = room.state
        gained: dict[str, int] = {}
        for p in room.players:
            if p.is_ai:
                continue
            last = float((s.get("last_accrue") or {}).get(p.key, now))
            elapsed = max(0.0, now - last)
            gain = int(self._rate(room, p.key) * elapsed)
            if gain > 0:
                bank = s.setdefault("bank", {})
                bank[p.key] = int(bank.get(p.key, 0)) + gain
                peak = s.setdefault("peak_bank", {})
                peak[p.key] = max(int(peak.get(p.key, 0)),
                                  int(bank[p.key]))
            (s.setdefault("last_accrue", {}))[p.key] = now
            gained[p.key] = gain
        return gained

    # ── lifecycle ──────────────────────────────────────────────────
    def new_state(self, rng: random.Random) -> dict[str, Any]:
        return {"bank": {}, "taps": {}, "upgrades": {}, "prestige": {},
                "last_accrue": {}, "combo": {}, "peak_bank": {},
                "offline_gains": {}, "done": False}

    def load_shared(self, db: Any, room: Room) -> None:
        """Restore the persistent clicker (bank, upgrades, prestige)
        and pay out the idle income earned since the last table."""
        if db is None:
            return
        try:
            from ..deepening import clicker_load
        except Exception:  # noqa: BLE001 - no persistence, no restore
            return
        s = room.state
        now = time.time()
        hours = clicker_offline_hours()
        for p in room.players:
            if p.is_ai:
                continue
            try:
                saved = clicker_load(db, str(room.chat_key), p.key)
            except Exception:  # noqa: BLE001 - one bad row ≠ no game
                saved = None
            if not saved:
                (s.setdefault("last_accrue", {}))[p.key] = now
                continue
            (s.setdefault("bank", {}))[p.key] = int(saved.get("bank") or 0)
            (s.setdefault("taps", {}))[p.key] = int(saved.get("taps") or 0)
            ups = dict(saved.get("upgrades") or {})
            (s.setdefault("upgrades", {}))[p.key] = {
                k: int(v) for k, v in ups.items() if k in CLICKER_UPGRADES}
            (s.setdefault("prestige", {}))[p.key] = int(
                saved.get("prestige") or 0)
            last_seen = float(saved.get("last_seen") or now)
            elapsed = max(0.0, now - last_seen)
            if hours > 0:
                elapsed = min(elapsed, hours * 3600.0)
            gain = int(self._rate(room, p.key) * elapsed)
            if gain > 0:
                bank = s.setdefault("bank", {})
                bank[p.key] = int(bank.get(p.key, 0)) + gain
                (s.setdefault("offline_gains", {}))[p.key] = gain
                peak = s.setdefault("peak_bank", {})
                peak[p.key] = max(int(peak.get(p.key, 0)),
                                  int(bank[p.key]))
            (s.setdefault("last_accrue", {}))[p.key] = now

    def setup(self, room: Room, mind: GameMind) -> str:
        lines = ["👆 clicker — 'tap' to earn, 'buy <upgrade>' to earn "
                 "while away, 'cashout' to bank it all."]
        for p in room.players:
            if p.is_ai:
                continue
            gain = int((room.state.get("offline_gains") or {}).get(p.key, 0))
            bank = int((room.state.get("bank") or {}).get(p.key, 0))
            prestige = int((room.state.get("prestige") or {}).get(p.key, 0))
            if gain > 0:
                lines.append(f"💤 {p.name} earned {gain:,} 🪙 while away "
                             f"(bank {bank:,}).")
            elif bank > 0 or prestige > 0:
                lines.append(f"👋 {p.name} back — bank {bank:,} 🪙, "
                             f"prestige {prestige} "
                             f"(×{self._prestige_mult(prestige):.2f}).")
        return "\n".join(lines)

    # ── moves ──────────────────────────────────────────────────────
    def is_move_text(self, text: str) -> bool:
        t = (text or "").strip().lower()
        if not t:
            return False
        first = t.split(None, 1)[0]
        return first in ("tap", "click", "buy", "collect", "prestige",
                         "cashout", "status")

    def on_move(self, room: Room, player: Player, text: str,
                mind: GameMind) -> list[str]:
        s = room.state
        t = " ".join((text or "").strip().lower().split())
        now = time.time()
        gained = self._accrue(room, now)
        key = player.key
        if t in ("tap", "click"):
            combo = (s.setdefault("combo", {})).setdefault(
                key, {"n": 0, "at": 0.0})
            if now - float(combo.get("at", 0.0)) <= CLICKER_COMBO_WINDOW_S:
                combo["n"] = int(combo.get("n", 0)) + 1
            else:
                combo["n"] = 1
            combo["at"] = now
            gain = int(self._tap_power(room, key))
            bank = s.setdefault("bank", {})
            bank[key] = int(bank.get(key, 0)) + gain
            taps = s.setdefault("taps", {})
            taps[key] = int(taps.get(key, 0)) + 1
            peak = s.setdefault("peak_bank", {})
            peak[key] = max(int(peak.get(key, 0)), int(bank[key]))
            n = int(combo["n"])
            combo_note = (f" 🔥 combo ×{1 + CLICKER_COMBO_STEP * n:.2f}"
                          if n >= 5 else "")
            idle_note = ""
            if gained.get(key, 0) > 0:
                idle_note = f" (+{gained[key]:,} idle)"
            return [f"👆 {player.name} +{gain:,} 🪙{combo_note} — bank "
                    f"{bank[key]:,}{idle_note}."]
        if t.startswith("buy"):
            return self._buy(room, player, t[3:].strip())
        if t == "collect":
            gain = gained.get(key, 0)
            bank = int((s.get("bank") or {}).get(key, 0))
            rate = self._rate(room, key)
            return [f"💰 {player.name} collected {gain:,} 🪙 — bank "
                    f"{bank:,} · earning {rate:,.1f}/sec."]
        if t == "prestige":
            return self._prestige(room, player)
        if t == "cashout":
            bank = int((s.get("bank") or {}).get(key, 0))
            s["done"] = True
            return [f"🏦 {player.name} cashes out — the table closes "
                    f"and the bank pays into the wallet."]
        return ["tap to earn · buy <finger|autoclicker|factory|mine> · "
                "collect · prestige · cashout"]

    def _buy(self, room: Room, player: Player, rest: str) -> list[str]:
        s = room.state
        key = player.key
        bits = rest.split()
        # the wallet token rides anywhere: "buy autoclicker wallet",
        # "buy wallet autoclicker", "buy max autoclicker wallet".
        wallet = "wallet" in bits
        bits = [b for b in bits if b != "wallet"]
        # both orders work: "buy autoclicker max" and "buy max autoclicker".
        if len(bits) >= 2 and bits[0] == "max" \
                and bits[1] in CLICKER_UPGRADES:
            bits = [bits[1], "max"]
        if not bits or bits[0] not in CLICKER_UPGRADES:
            opts = ", ".join(
                f"{slug} ({clicker_upgrade_cost(slug, 0)} 🪙)"
                for slug in CLICKER_UPGRADES)
            return [f"buy what? {opts} — e.g. 'buy autoclicker' "
                    "(banked coins) or 'buy autoclicker wallet' "
                    "(wallet coins)."]
        slug = bits[0]
        ups = self._upgrades(room, key)
        level = int(ups.get(slug, 0))
        bank = int((s.get("bank") or {}).get(key, 0))
        funds = (int((s.get("wallet") or {}).get(key, 0)) if wallet
                 else bank)
        funds_name = "wallet" if wallet else "bank"
        if wallet and not isinstance(s.get("wallet"), dict):
            return ["no wallet on this table — it wasn't opened by "
                    "the engine, so wallet coins can't be spent here."]
        count = 1
        if len(bits) > 1:
            if bits[1] == "max":
                count = 0
                total = 0
                lvl = level
                while True:
                    cost = clicker_upgrade_cost(slug, lvl)
                    if total + cost > funds:
                        break
                    total += cost
                    lvl += 1
                    count += 1
                if count == 0:
                    return [f"not enough {funds_name} — {slug} "
                            f"{clicker_upgrade_cost(slug, level):,} 🪙, "
                            f"{funds_name} {funds:,}."]

                return self._apply_buy(room, player, slug, level, lvl,
                                       total, count, wallet)
            try:
                count = max(1, int(bits[1]))
            except ValueError:
                return [f"“{bits[1]}” isn't a count — 'buy {slug} 5' "
                        f"or 'buy max {slug}'."]
        total = sum(clicker_upgrade_cost(slug, level + i)
                    for i in range(count))
        if total > funds:
            return [f"not enough {funds_name} — {slug} ×{count} costs "
                    f"{total:,} 🪙, {funds_name} {funds:,}."]

        return self._apply_buy(room, player, slug, level, level + count,
                               total, count, wallet)

    def _apply_buy(self, room: Room, player: Player, slug: str,
                   old_level: int, new_level: int, total: int,
                   count: int, wallet: bool) -> list[str]:
        """Apply a priced purchase: the upgrade lands at once; the
        money leaves the bank now, or the wallet via the engine
        drain (recorded spend + rollback payload)."""
        s = room.state
        key = player.key
        ups = self._upgrades(room, key)
        if wallet:
            if not request_wallet_spend(
                    room, player, total, f"clicker:{slug}x{count}",
                    undo={"slug": slug, "level": old_level}):
                return [f"not enough wallet — {slug} ×{count} costs "
                        f"{total:,} 🪙, wallet "
                        f"{int((s.get('wallet') or {}).get(key, 0)):,}. "
                        "win games or cash out to top it up."]
            left = int((s.get("wallet") or {}).get(key, 0))
            funds_note = f"wallet {left:,}"
        else:
            bank = int((s.get("bank") or {}).get(key, 0))
            (s.setdefault("bank", {}))[key] = bank - total
            funds_note = f"bank {bank - total:,}"
        ups[slug] = new_level
        return [f"🛒 {player.name} bought {slug} ×{count} "
                f"(now lv {new_level}) for {total:,} 🪙 — "
                f"{funds_note}, earning "
                f"{self._rate(room, key):,.1f}/sec."]

    def rollback_wallet_spend(self, room: Room, player: Player,
                              record: dict[str, Any]) -> None:
        """The wallet moved since the mirror: the upgrade the spend
        bought is taken back, so nobody keeps a purchase unpaid."""
        undo = (record or {}).get("undo") or {}
        slug = str(undo.get("slug") or "")
        if slug not in CLICKER_UPGRADES:
            return
        ups = self._upgrades(room, player.key)
        old_level = int(undo.get("level") or 0)
        if old_level <= 0:
            ups.pop(slug, None)
        else:
            ups[slug] = old_level

    def _prestige(self, room: Room, player: Player) -> list[str]:
        s = room.state
        key = player.key
        cost = clicker_prestige_cost()
        bank = int((s.get("bank") or {}).get(key, 0))
        if bank < cost:
            return [f"prestige needs {cost:,} 🪙 banked — bank "
                    f"{bank:,}. Keep tapping."]
        prestige = s.setdefault("prestige", {})
        prestige[key] = int(prestige.get(key, 0)) + 1
        (s.setdefault("bank", {}))[key] = 0
        (s.setdefault("upgrades", {}))[key] = {}
        (s.setdefault("combo", {}))[key] = {"n": 0, "at": 0.0}
        (s.setdefault("last_accrue", {}))[key] = time.time()
        mult = self._prestige_mult(int(prestige[key]))
        return [f"🌟 {player.name} prestiges to level "
                f"{prestige[key]} — bank and upgrades reset, all "
                f"earnings now ×{mult:.2f} forever."]

    # ── outcome ────────────────────────────────────────────────────
    def is_over(self, room: Room) -> bool:
        return bool(room.state.get("done"))

    def winner(self, room: Room) -> Player | str | None:
        # nobody wins a clicker — the bank is the prize, paid out
        # per player through coin_payout.
        return None

    def finish_won(self, room: Room, player: Player) -> bool | None | str:
        return None  # a cashout is a draw: the bank pays, not a win

    def score(self, room: Room, player: Player) -> int:
        # the season-quest yardstick: the biggest bank this session.
        return int((room.state.get("peak_bank") or {}).get(player.key, 0))

    def coin_payout(self, room: Room, player: Player, won: bool | None,
                    score: int, difficulty: str, streak_after: int
                    ) -> tuple[int, str] | None:
        """The cashout: the whole bank lands in the wallet. The bank
        is zeroed here so the deepening finish-hook (which runs after
        the settle) saves an empty bank — never paid twice."""
        bank = int((room.state.get("bank") or {}).get(player.key, 0))
        (room.state.setdefault("bank", {}))[player.key] = 0
        if bank <= 0:
            return (0, "clicker cashout — empty bank")
        return (bank, f"clicker cashout — banked {bank:,} 🪙")

    def final_message(self, room: Room, mind: GameMind) -> str:
        return "clicker table closed — banks paid into wallets."

    def describe_options(self, room: Room) -> list[str]:
        return ["tap", "collect", "buy finger", "buy autoclicker",
                "buy factory", "buy mine",
                "buy finger wallet", "buy autoclicker wallet",
                "buy factory wallet", "buy mine wallet",
                "prestige", "cashout"]

    def describe_state(self, room: Room) -> str:
        s = room.state
        lines = ["👆 clicker:"]
        for p in room.players:
            if p.is_ai:
                continue
            bank = int((s.get("bank") or {}).get(p.key, 0))
            wallet = (s.get("wallet") or {}).get(p.key)
            wallet_note = (f" · wallet {int(wallet):,} 🪙"
                           if wallet is not None else "")
            rate = self._rate(room, p.key)
            prestige = int((s.get("prestige") or {}).get(p.key, 0))
            ups = self._upgrades(room, p.key)
            owned = ", ".join(f"{k} {v}" for k, v in ups.items()
                              if v) or "no upgrades"
            lines.append(f"  {p.name}: {bank:,} 🪙{wallet_note} · "
                         f"{rate:,.1f}/sec · prestige {prestige} · "
                         f"{owned}")
        return "\n".join(lines)


ARCADE_GAMES: tuple[MultiGame, ...] = (
    TwentyFortyEightGame(),
    SnakeGame(),
    ConnectFourGame(),
    BattleshipGame(),
    LaserAsteroidsGame(),
    ClickerGame(),
)
