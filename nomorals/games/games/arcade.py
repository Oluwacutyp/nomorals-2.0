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
from ..players import Player
from .base import (DIFFICULTY_LEVELS, MultiGame, Room, spend_mirrored_item,
                   normalize_difficulty)
from .laser import LaserAsteroidsGame

__all__ = ["ARCADE_GAMES"]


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
                "start": time.time(), "done": False,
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
        elapsed = time.time() - s.get("start", time.time())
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


ARCADE_GAMES: tuple[MultiGame, ...] = (
    TwentyFortyEightGame(),
    SnakeGame(),
    ConnectFourGame(),
    BattleshipGame(),
    LaserAsteroidsGame(),
)
