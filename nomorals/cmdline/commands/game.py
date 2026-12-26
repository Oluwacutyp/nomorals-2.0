"""``nm game`` — play the engine games from the terminal.

Thin CLI over :class:`nomorals.games.engine.GameEngine` on the local
chat key: the same rooms the chat games play, so a game started here
can be continued in chat and vice versa. Rooms persist in the context
database and are restored across invocations.
"""
from __future__ import annotations

__all__ = [
    "_cmd_game",
]

import argparse
import sys
from typing import Any

from ...games.engine import GameEngine
from ...games.players import Player
from ..emit import _emit

#: The CLI's table — one room, local play.
_CLI_CHAT = "local:cli"


def _engine(context: Any) -> GameEngine:
    return GameEngine(context, send=lambda chat, text: None)


def _player() -> Player:
    return Player.from_sender("local", "cli", "cli")


def _cmd_game(args: argparse.Namespace, context: Any) -> int:
    """Route `nm game` subcommands."""
    action = getattr(args, "game_action", "") or "list"
    eng = _engine(context)
    try:
        if action == "list":
            text = eng.list_games()
            _emit(args, {"games": sorted(eng.games)}, text)
            return 0

        if action == "start":
            name = (getattr(args, "game_name", "") or "").strip().lower()
            if not name:
                print("nm game start needs a game — nm game start laser",
                      file=sys.stderr)
                return 2
            try:
                _room, msgs = eng.start(_CLI_CHAT, name, _player(),
                                        kind="dm")
            except ValueError as exc:
                print(str(exc), file=sys.stderr)
                return 1
            _emit(args, {"game": name, "messages": msgs},
                  "\n".join(msgs))
            return 0

        if action == "move":
            text = " ".join(getattr(args, "game_move", []) or []).strip()
            if not text:
                print("nm game move needs a move — nm game move fire",
                      file=sys.stderr)
                return 2
            if eng.live(_CLI_CHAT) is None:
                print("no game live here — nm game start <name> first",
                      file=sys.stderr)
                return 1
            out = eng.move(_CLI_CHAT, text, _player())
            _emit(args, {"move": text, "messages": out}, "\n".join(out))
            return 0

        if action == "state":
            room = eng.live(_CLI_CHAT)
            if room is None:
                print("no game live here — nm game start <name> first",
                      file=sys.stderr)
                return 1
            game = eng.games.get(room.game)
            lines = []
            if game is not None:
                lines.append(game.status_line(room))
                extra = game.describe_state(room)
                if extra:
                    lines.append(extra)
            _emit(args, {"game": room.game, "state": room.state},
                  "\n".join(lines))
            return 0

        if action == "quit":
            out = eng.quit(_CLI_CHAT)
            _emit(args, {"messages": out}, "\n".join(out) or "no game live")
            return 0

        if action == "render":
            room = eng.live(_CLI_CHAT)
            if room is None:
                print("no game live here — nm game start <name> first",
                      file=sys.stderr)
                return 1
            game = eng.games.get(room.game)
            if game is None:
                print(f"unknown game {room.game!r}", file=sys.stderr)
                return 1
            png = (getattr(args, "png", "") or "").strip()
            lines = []
            if room.game == "laser":
                from ...games.laser import LaserGame
                laser = LaserGame.from_dict(room.state)
                if png:
                    laser.render_png(png)
                    lines.append(f"frame saved to {png}")
                lines.append(laser.render_text())
            else:
                describe = game.describe_state(room)
                if describe:
                    lines.append(describe)
            _emit(args, {"game": room.game, "png": png or None},
                  "\n".join(lines))
            return 0

        if action == "leaderboard":
            # The same board /game leaderboard renders (B4) —
            # read-only, over the chat handlers' store.
            gname = (getattr(args, "game_name", "") or "").strip().lower()
            rows = eng.board.top(10, game=gname)
            text = eng.board.render(10, game=gname)
            _emit(args, {"game": gname, "entries": rows}, text)
            return 0

        if action == "tournament":
            # The same bracket store the chat tournament action and
            # the engine's auto-advance write to (B4). No id → the
            # list of brackets; an id → that bracket's standings.
            from ...games.tournaments import (
                list_tournaments,
                load_tournament,
            )
            tid = (getattr(args, "tournament_id", "") or "").strip()
            if not tid:
                found = list_tournaments()
                text = ("\n".join(f"🏆 {t.name} ({t.id})" for t in found)
                        if found else "no tournaments yet.")
                _emit(args, {"tournaments": [t.to_dict() for t in found]},
                      text)
                return 0
            t = load_tournament(tid)
            if t is None:
                print(f"no tournament {tid!r}", file=sys.stderr)
                return 1
            _emit(args, {"tournament": t.to_dict()}, t.standings_text())
            return 0

        if action == "season":
            # The same season store /game season renders (B4). No
            # group → every group with a season board.
            from ...games.tournaments_seasons import (
                SeasonStore,
                current_season,
                seasons_root,
            )
            group = (getattr(args, "season_group", "") or "").strip()
            if not group:
                store = SeasonStore(root=seasons_root(context))
                groups = store.group_ids()
                if not groups:
                    print("no seasons yet — play a group game first.",
                          file=sys.stderr)
                    return 1
                lines = []
                for g in groups:
                    _season, board = current_season(g, context=context)
                    lines.append(board.render())
                text = "\n\n".join(lines)
                _emit(args, {"groups": groups}, text)
                return 0
            season, board = current_season(group, context=context)
            _emit(args, {"group": group, "season": season,
                         "standings": board.standings()},
                  board.render())
            return 0

        if action == "ratings":
            # The same ELO boards /game ratings renders (B4).
            from ...games.matchmaking import render_ratings
            gname = (getattr(args, "game_name", "") or "").strip().lower()
            text = render_ratings(eng.db, gname)
            _emit(args, {"game": gname}, text)
            return 0

        if action == "onboarding":
            # The same onboarding status /game onboarding renders
            # (B4) — boost, tutorial, earn paths, ledger totals.
            from ...games.onboarding import (
                complete_tutorial_step,
                normalize_step_id,
                onboarding_status,
                onboarding_status_text,
                start_boost,
            )
            from ...games.progression import award_xp
            sub = (getattr(args, "onboarding_action", "") or "status"
                   ).strip().lower()
            me = _player()
            if sub == "status":
                text = onboarding_status_text(eng.db, me.key)
                status = onboarding_status(eng.db, me.key)
                _emit(args, {"player": me.key, "onboarding": status}, text)
                return 0
            if sub == "start":
                res = start_boost(eng.db, me.key)
                if not res.get("ok"):
                    print(f"couldn't start your boost "
                          f"({res.get('reason', 'unknown')})",
                          file=sys.stderr)
                    return 1
                text = onboarding_status_text(eng.db, me.key)
                _emit(args, {"player": me.key, "already": bool(res.get("already")),
                             "boost": res.get("boost")}, text)
                return 0
            if sub == "done":
                step = normalize_step_id(
                    getattr(args, "onboarding_step", "") or "")
                if step is None:
                    print("nm game onboarding done needs a step — e.g. "
                          "nm game onboarding done math",
                          file=sys.stderr)
                    return 2

                def _reward(_key: str, _xp: int, _coins: int,
                            _reason: str) -> None:
                    try:
                        award_xp(eng.store, me, int(_xp), reason=_reason)
                    except Exception:  # noqa: BLE001
                        pass
                    try:
                        eng.store.add_coins(me, int(_coins), reason=_reason)
                    except Exception:  # noqa: BLE001
                        pass

                res = complete_tutorial_step(eng.db, me.key, step, _reward)
                if not res.get("ok"):
                    print(f"couldn't complete {step} "
                          f"({res.get('reason', 'unknown')})",
                          file=sys.stderr)
                    return 1
                _emit(args, {"player": me.key, "step": step,
                             "xp": res["xp"], "coins": res["coins"]},
                      f"📖 tutorial: {step} done — +{res['xp']} XP, "
                      f"+{res['coins']} 🪙")
                return 0
            print(f"game onboarding: unknown action {sub} — "
                  f"status | start | done <step>", file=sys.stderr)
            return 2

        print(f"game: unknown action {action}", file=sys.stderr)
        return 2
    finally:
        eng.shutdown()
