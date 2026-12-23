"""The ``games`` tool: Devon plays, hosts, and invents games through the spine.

This is how the brain reaches the game engine from plain language —
"let's play something" becomes a real game with real state, not a command
menu. Actions: list | start | move | state | join | spectate | invent |
tournament.

Games are PUBLIC: no owner gating here. Anyone in a group can play —
per the standing rule, games are never gated for outsiders. The one
exception is bank administration: wiping the verified trivia bank is
not a game action, so ``trivia_bank purge`` refuses on this surface
and the purge itself lives in the separate ``trivia_bank_purge``
tool, registered with the owner capability — the same gate the
codebase puts on every owner-only operation. Stat-point
reconciliation is the same shape: ``games_stat_points``
(backfill|ledger, owner capability) — granting owed points is
administration, not a public game action.
"""
from __future__ import annotations

from typing import Any

from ..core.logging_setup import get_logger
from ..core.policy import Capability

_log = get_logger(__name__)

def _engine(registry: Any) -> Any:
    """One GameEngine per registry (shared rooms, shared players).

    The engine lives ON the registry (``registry._games_engine``),
    not in a module-global dict: a global ``id()``-keyed cache never
    evicted dead registries — their engines (and ticker threads)
    leaked forever, and a new registry reusing an id inherited a
    stale engine bound to a dead context. Bound to the registry, the
    engine dies with it (``GameEngine.__del__`` shuts the ticker down).
    """
    eng = getattr(registry, "_games_engine", None)
    if eng is None:
        from ..games.engine import GameEngine
        context = getattr(registry, "context", None)
        suggest = getattr(context, "suggest", None) if context else None
        eng = GameEngine(context, send=lambda chat, text: None,
                         suggest=suggest)
        # invented games join the roster
        try:
            from ..games.invent import load_designs, InventedGame
            for design in load_designs():
                try:
                    eng.register(InventedGame(design, suggest=suggest))
                except Exception:  # noqa: BLE001 - one bad design can't block
                    pass
        except Exception:  # noqa: BLE001
            pass
        # character/brain agent seats play through the real engine
        try:
            from ..characters import CharacterStore, register_with_engine
            register_with_engine(eng, CharacterStore(), suggest=suggest)
        except Exception:  # noqa: BLE001
            pass
        try:
            registry._games_engine = eng
        except Exception:  # noqa: BLE001 - exotic registry without attrs
            pass
    return eng


def _player(platform: str, sender: str, name: str) -> Any:
    from ..games.players import Player
    if (sender or "").strip().lower() == "devon":
        # C-4: the brain plays as herself through her own wallet
        from .economy import devon_player
        return devon_player()
    return Player.from_sender(platform, sender, name or sender)


def _onboarding_target(eng: Any, name: str) -> Any | None:
    """Player for an onboarding action: ``name`` matches a player by
    name or key (the way the profile action does); empty means the
    caller themself (Devon). None when no player matches."""
    want = (name or "").strip().lower()
    if not want:
        return _player("spine", "devon", "Devon")
    for cand in eng.store.all():
        if want in cand.key.lower() or want in cand.name.lower():
            plat, _, sender = cand.key.partition(":")
            return _player(plat or "spine", sender or cand.key,
                           cand.name)
    return None


def register(registry: Any) -> None:
    @registry.register(
        "games",
        description=(
            "Play, host, and invent games. Actions: list (what's playable), "
            "start (open a game: game name, players; tournament=<id> "
            "links the table to a bracket so its result advances it; "
            "daily/timed/difficulty/variant flags are honoured only "
            "where the game supports them — the rest are named, never "
            "silently dropped), "
            "move (play a turn), "
            "state (current board/transcript), join (enter a live game), "
            "spectate (watch), invent (design a brand-new game from a theme), "
            "tournament (start a multi-game bracket), leaderboard (the "
            "points board, game= narrows it), season (this quarter's "
            "group board, chat= the group), ratings (the ELO boards, "
            "game= narrows it), profile (a player's record, name=), "
            "onboarding (a player's new-player boost + tutorial "
            "status: sub=status|start|complete, step= the tutorial "
            "step to complete — only the next step can complete, "
            "name= picks the player, empty means the caller), "
            "trivia_bank (the "
            "verified Library question bank behind trivia: sub=status "
            "(stock by source + admission rate) | refill (run one "
            "refiller tick)). Purging the bank is owner-only and is "
            "NOT an action of this tool — it runs through the "
            "owner-gated trivia_bank_purge tool. Games are public — "
            "anyone can play."
        ),
        capability="social.play",
    )
    def games(
        action: str,
        *,
        game: str = "",
        players: str = "",
        move: str = "",
        room: str = "",
        theme: str = "",
        chat: str = "spine",
        name: str = "",
        rounds: int = 3,
        stake: int = 0,
        sub: str = "",
        tournament: str = "",
        daily: bool = False,
        timed: bool = False,
        difficulty: str = "normal",
        variant: str = "",
        step: str = "",
    ) -> dict[str, Any]:
        """Run a game action and return the result."""
        action = (action or "").strip().lower()
        eng = _engine(registry)

        if action == "leaderboard":
            # Read-only standings — the same board /game leaderboard
            # renders (C1). No money moves, no writes.
            gname = (game or "").strip().lower()
            rows = eng.board.top(10, game=gname)
            return {"ok": True, "game": gname, "entries": rows,
                    "note": eng.board.render(10, game=gname)}

        if action == "season":
            # Read-only season board — the same store /game season
            # renders (C1). ``chat`` is the group the board belongs
            # to; the store rolls over first, so a stale quarter is
            # never rendered as the live one.
            from ..games.tournaments_seasons import current_season
            context = getattr(registry, "context", None)
            season, board = current_season(chat, context=context)
            return {"ok": True, "group": chat, "season": season,
                    "standings": board.standings(),
                    "note": board.render()}

        if action == "ratings":
            # Read-only ELO boards — the same text /game ratings
            # renders (C1).
            from ..games.matchmaking import render_ratings
            gname = (game or "").strip().lower()
            return {"ok": True, "game": gname,
                    "note": render_ratings(eng.db, gname)}

        if action == "profile":
            # Read-only player record — the same profile /game
            # profile renders (C1). ``name`` matches a player by
            # name or key, the way the chat handler does; empty
            # means the caller themself.
            from ..games.players import render_full_profile
            from ..games.titles import TitleStore
            want = (name or "").strip().lower()
            prof = None
            if want:
                for cand in eng.store.all():
                    if want in cand.key.lower() or want in cand.name.lower():
                        prof = cand
                        break
                if prof is None:
                    return {"ok": False,
                            "error": f"no player found matching {name!r}"}
            else:
                prof = eng.store.get_for(_player("spine", "devon", "Devon"))
            return {"ok": True, "player": prof.key, "name": prof.name,
                    "wins": prof.wins, "losses": prof.losses,
                    "draws": prof.draws, "points": prof.points,
                    "coins": prof.coins,
                    "note": render_full_profile(
                        prof,
                        title=TitleStore(eng.db).active(prof.key))}

        if action == "trivia_bank":
            forge = eng.forge
            sub_act = (sub or "status").strip().lower()
            if sub_act == "status":
                return {"ok": True, "bank": forge.bank_status(),
                        "note": forge.render_bank_status()}
            if sub_act == "refill":
                return {"ok": True, "refill": forge.refill_bank(),
                        "bank": forge.bank_status(),
                        "note": forge.render_bank_status()}
            if sub_act == "purge":
                return {"ok": False,
                        "error": "trivia_bank purge is owner-only — "
                                 "refused on the public games surface. "
                                 "Purging the verified bank runs "
                                 "through the owner-gated "
                                 "trivia_bank_purge tool."}
            return {"ok": False,
                    "error": f"unknown trivia_bank sub {sub_act!r} — "
                             "status|refill"}

        if action == "list":
            items = []
            for gname, g in sorted(eng.games.items()):
                items.append({
                    "name": gname,
                    "title": getattr(g, "title", gname),
                    "blurb": getattr(g, "blurb", ""),
                    "min": getattr(g, "min_players", 1),
                    "max": getattr(g, "max_players", 8),
                    "invented": gname in _invented_names(eng),
                })
            return {"ok": True, "games": items, "count": len(items)}

        if action == "invent":
            if not theme:
                return {"ok": False, "error": "invent needs a theme"}
            from ..games.invent import design_game, save_design, InventedGame
            context = getattr(registry, "context", None)
            suggest = getattr(context, "suggest", None) if context else None
            try:
                design = design_game(theme, suggest,
                                     n_players=max(2, len(players.split(",")) if players else 4))
            except RuntimeError as exc:
                return {"ok": False, "error": str(exc)}
            save_design(design)
            eng.register(InventedGame(design, suggest=suggest))
            return {"ok": True, "design": design,
                    "note": f"invented '{design['title']}' — start it with action=start game={design['name']}"}

        if action == "tournament":
            from ..games.tournaments import new_tournament
            plist = [p.strip() for p in players.split(",") if p.strip()]
            if not plist:
                return {"ok": False, "error": "tournament needs players"}
            glist = [g.strip() for g in game.split(",") if g.strip()] or ["wordchain"]
            # validate games exist
            bad = [g for g in glist if g.lower() not in eng.games]
            if bad:
                return {"ok": False, "error": f"unknown games: {', '.join(bad)}"}
            t = new_tournament(name or "Tournament", glist, plist,
                               rounds=rounds, stake=stake)
            note = t.standings_text()
            if stake:
                problems = t.collect_antes(eng.store)
                if problems:
                    return {"ok": False,
                            "error": "stake failed: " + "; ".join(problems)}
                note += f"\n🪙 {stake} anted from each player"
            return {"ok": True, "tournament": t.to_dict(), "note": note}

        if action in ("start", "join"):
            if not game:
                return {"ok": False, "error": "start needs a game name"}
            plist = [p.strip() for p in players.split(",") if p.strip()]
            host = _player("spine", plist[0] if plist else "devon",
                           plist[0] if plist else "Devon")
            try:
                # tournament=<id> links the table to a bracket (A4):
                # the finished game's result advances it, no
                # hand-reporting. Joining a tournament table seats
                # into the same bracket.
                # daily/timed/difficulty/variant ride the same
                # honesty rule as chat: only games that declare the
                # flag get it (engine.game_modes), the rest are
                # named in the reply instead of silently dropped.
                room_obj, msgs = eng.start(
                    chat, game.lower(), host, kind="group",
                    daily=bool(daily), timed=bool(timed),
                    difficulty=(difficulty or "normal"),
                    variant=(variant or "").strip(),
                    tournament_id=(tournament or "").strip())
            except ValueError as exc:
                return {"ok": False, "error": str(exc)}
            from ..games.engine import game_modes
            modes = game_modes(eng.games[game.lower()])
            ignored = [f for f, on in
                       (("daily", bool(daily)), ("timed", bool(timed)))
                       if on and not modes[f]]
            if (difficulty or "normal") != "normal" \
                    and not modes["difficulty"]:
                ignored.append("difficulty")
            if (variant or "").strip() \
                    and (variant or "").strip() not in modes["variants"]:
                ignored.append(f"variant {variant!r}")
            if ignored:
                msgs = list(msgs) + [
                    f"⚠️ {', '.join(ignored)} isn't a mode for "
                    f"{game.lower()} — played standard."]
            # seat extra players (characters / humans)
            joined = []
            for pname in plist[1:]:
                try:
                    p = _player("spine", pname, pname)
                    eng.join(chat, p)
                    joined.append(pname)
                except Exception as exc:  # noqa: BLE001
                    joined.append(f"{pname} (failed: {exc})")
            return {"ok": True, "room_id": room_obj.id, "chat": chat,
                    "messages": msgs, "joined": joined}

        if action == "move":
            if not move:
                return {"ok": False, "error": "move needs move text"}
            target = room or chat
            sender = _player("spine", name or "devon", name or "Devon")
            try:
                msgs = eng.move(target, move, sender)
            except Exception as exc:  # noqa: BLE001
                return {"ok": False, "error": str(exc)}
            return {"ok": True, "messages": msgs}

        if action == "state":
            target = room or chat
            rm = eng._rooms.get(target) or eng._by_id.get(target)
            if rm is None:
                return {"ok": False, "error": "no live game there"}
            return {"ok": True, "game": rm.game, "status": rm.status,
                    "players": [p.name for p in rm.players],
                    "transcript": rm.transcript(limit=20)}

        if action == "spectate":
            target = room or chat
            rm = eng._rooms.get(target) or eng._by_id.get(target)
            if rm is None:
                return {"ok": False, "error": "nothing live to watch"}
            return {"ok": True, "game": rm.game,
                    "watching": f"{rm.game} with " + ", ".join(p.name for p in rm.players),
                    "transcript": rm.transcript(limit=20)}

        if action == "onboarding":
            # New-player onboarding status: boost (day, multipliers,
            # cap state — None = uncapped), tutorial progress, earn
            # paths, ledger totals. sub=status (default) | start |
            # complete. name= picks the player by name/key; empty
            # means the caller themself. Completing a step pays out
            # through the engine stores, in order only.
            from ..games.onboarding import (
                complete_tutorial_step, normalize_step_id,
                onboarding_status, start_boost,
            )
            from ..games.progression import award_xp
            target = _onboarding_target(eng, name)
            if target is None:
                return {"ok": False,
                        "error": f"no player found matching {name!r}"}
            sub_act = (sub or "status").strip().lower()
            if sub_act == "start":
                res = start_boost(eng.db, target.key)
                if not res.get("ok"):
                    return {"ok": False, "error": res.get("reason", "unknown"),
                            "detail": res.get("detail", "")}
                status = onboarding_status(eng.db, target.key)
                return {"ok": True, "already": bool(res.get("already")),
                        "boost": res.get("boost"), "onboarding": status,
                        "note": status.get("status_text", "")}
            if sub_act == "complete":
                step = normalize_step_id(step)
                if step is None:
                    return {"ok": False,
                            "error": "complete needs a tutorial step — "
                                     "step=math|mix|duel|party|quest|"
                                     "starter_coins|daily_quiz (or the "
                                     "full tutorial_* id)"}

                def _reward(_key: str, _xp: int, _coins: int,
                            _reason: str) -> None:
                    try:
                        award_xp(eng.store, target, int(_xp),
                                 reason=_reason)
                    except Exception:  # noqa: BLE001
                        pass
                    try:
                        eng.store.add_coins(target, int(_coins),
                                            reason=_reason)
                    except Exception:  # noqa: BLE001
                        pass

                res = complete_tutorial_step(
                    eng.db, target.key, step, _reward)
                if not res.get("ok"):
                    return {"ok": False, "error": res.get("reason", "unknown"),
                            "expected": res.get("expected"),
                            "step": step}
                return {"ok": True, "step": step,
                        "xp": res["xp"], "coins": res["coins"],
                        "next": res.get("next"),
                        "remaining": res.get("remaining"),
                        "tutorial_done": res.get("tutorial_done")}
            if sub_act != "status":
                return {"ok": False,
                        "error": f"unknown onboarding sub {sub_act!r} — "
                                 "status|start|complete"}
            status = onboarding_status(eng.db, target.key)
            return {"ok": True, "player": target.key,
                    "onboarding": status,
                    "note": status.get("status_text", "")}

        return {"ok": False,
                "error": f"unknown action {action!r} — list/start/move/state/join/spectate/invent/tournament/leaderboard/season/ratings/profile/onboarding/trivia_bank"}

    @registry.register(
        "trivia_bank_purge",
        description=(
            "Purge the verified trivia bank behind the games tool: "
            "drop one banked question by its exact text (question=), "
            "or the whole bank when question is empty. OWNER ONLY — "
            "the bank is verified stock; wiping it is an owner "
            "operation, never a public game action."
        ),
        capability=Capability.DB_ADMIN,
        confirm=True,
    )
    def trivia_bank_purge(*, question: str = "") -> dict[str, Any]:
        """Run the bank purge (owner capability enforced by the
        registry at call time)."""
        forge = _engine(registry).forge
        return {"ok": True, **forge.purge_bank(question)}

    @registry.register(
        "games_stat_points",
        description=(
            "Owner stat-point reconciliation (wave-14M): action="
            "backfill applies pending keyed XP awards, then grants "
            "every player the attribute points their persisted XP "
            "level owes (exactly-once, idempotent rerun grants 0, "
            "never claws back); action=ledger renders one player's "
            "stat-point grant ledger (name= player name or key; "
            "empty means Devon). OWNER ONLY — administration, not "
            "a public game action; the public games tool never "
            "grants points."
        ),
        capability=Capability.DB_ADMIN,
    )
    def games_stat_points(*, action: str = "backfill",
                          name: str = "") -> dict[str, Any]:
        """Backfill owed points / read the ledger (owner capability
        enforced by the registry at call time)."""
        from ..games.stats import (
            backfill_owed_stat_points,
            describe_point_ledger,
        )

        eng = _engine(registry)
        if eng.db is None:
            return {"ok": False,
                    "error": "no database on this engine — stat "
                             "points have nowhere durable to land"}
        verb = (action or "backfill").strip().lower()
        if verb == "backfill":
            summary = backfill_owed_stat_points(
                eng.db, source="owner-tool")
            return {"ok": True, "action": "backfill", **summary,
                    "note": (
                        f"stat-point backfill: checked "
                        f"{summary['players_checked']} player(s), "
                        f"{summary['players_owed']} owed, granted "
                        f"{summary['points_granted']} point(s), "
                        f"applied {summary['xp_awards_applied']} "
                        f"pending XP award(s). Rerun is a no-op; "
                        f"nobody is clawed back.")}
        if verb in ("ledger", "describe", "status"):
            want = (name or "").strip().lower()
            key = ""
            if want:
                for cand in eng.store.all():
                    if want == cand.key.lower() or \
                            want in cand.key.lower() or \
                            want in cand.name.lower():
                        key = cand.key
                        break
                if not key:
                    return {"ok": False,
                            "error": f"no player found matching "
                                     f"{name!r}"}
            else:
                key = _player("spine", "devon", "Devon").key
            return {"ok": True, "action": "ledger", "player": key,
                    "note": describe_point_ledger(eng.db, key)}
        return {"ok": False,
                "error": f"unknown action {action!r} — "
                         f"backfill|ledger"}


def _invented_names(eng: Any) -> set[str]:
    try:
        from ..games.invent import load_designs
        return {d["name"] for d in load_designs()}
    except Exception:  # noqa: BLE001
        return set()
