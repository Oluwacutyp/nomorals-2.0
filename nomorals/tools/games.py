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
            from ..games.invent import InventedGame, load_designs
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
            invented = _invented_names(eng)
            for gname, g in sorted(eng.games.items()):
                items.append({
                    "name": gname,
                    # title/blurb attrs exist but are None on the
                    # built-ins — fall through to the real
                    # description, never render null catalogue rows.
                    "title": getattr(g, "title", None) or gname,
                    "blurb": getattr(g, "blurb", None)
                    or getattr(g, "description", "") or "",
                    "min": getattr(g, "min_players", 1),
                    "max": getattr(g, "max_players", 8),
                    "invented": gname in invented,
                })
            return {"ok": True, "games": items, "count": len(items)}

        if action == "invent":
            if not theme:
                return {"ok": False, "error": "invent needs a theme"}
            from ..games.invent import InventedGame, design_game, save_design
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
                complete_tutorial_step,
                normalize_step_id,
                onboarding_status,
                start_boost,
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


# --- Wave 123: games parity composition ----------------------------
# games_query composes this organ (the GameEngine roster, rooms,
# player ledger, season/ELO boards, trivia bank, onboarding) into
# one validated query surface for endpoint / brain / plain-words
# parity. Reads are paged; mutations delegate to the exact
# registered ``games`` tool closure, so legacy result shapes and
# gates (trivia purge stays owner-only, games stay public) are the
# chat/brain ones, never a second implementation. Provenance names
# the ledger scope honestly: durable when the engine carries a db,
# in-memory for this process when it does not.

GAMES_QUERY_ACTIONS = (
    "status", "home", "list", "game", "leaderboard", "ratings",
    "profile", "season", "rooms", "state", "spectate", "start",
    "join", "move", "invent", "tournament", "onboarding",
    "trivia_bank")
_GAMES_ALIASES = {"catalogue": "list", "catalog": "list",
                  "detail": "game", "board": "leaderboard",
                  "live": "rooms"}
_GAMES_READ_ACTIONS = frozenset(
    ("status", "home", "list", "game", "leaderboard", "ratings",
     "profile", "season", "rooms", "state", "spectate"))
_DEFAULT_HOLDER: Any = None


def _gq_source(eng: Any) -> str:
    ledger = ("durable player ledger (engine db)"
              if getattr(eng, "db", None) is not None
              else "in-memory player ledger (this process only; "
                   "the chat engine owns the durable ledger)")
    return ("Devon games engine (built-in roster + invented "
            f"designs; {ledger})")


def _gq_err(message: str, kind: str = "bad_input",
            eng: Any = None) -> dict[str, Any]:
    return {"ok": False, "error": message, "error_kind": kind,
            "source": _gq_source(eng) if eng is not None
            else "Devon games engine"}


def _gq_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _gq_holder(engine: Any, context: Any) -> Any:
    """Registry-shaped holder so _engine caches one engine per
    context (rooms survive across calls); a module holder serves
    bare callers so ticker threads never leak per call."""
    global _DEFAULT_HOLDER
    from types import SimpleNamespace
    if engine is not None:
        holder = SimpleNamespace(context=context)
        holder._games_engine = engine
        return holder
    if context is not None:
        holder = getattr(context, "_games_query_holder", None)
        if holder is None:
            holder = SimpleNamespace(context=context)
            try:
                context._games_query_holder = holder
            except Exception:  # noqa: BLE001 - exotic context
                pass
        return holder
    if _DEFAULT_HOLDER is None:
        _DEFAULT_HOLDER = SimpleNamespace(context=None)
    return _DEFAULT_HOLDER


def _gq_tool(holder: Any, eng: Any):
    """The registered games tool itself, captured from register()
    bound to this holder's engine — mutations run the one real
    implementation, legacy shapes included."""
    captured: dict[str, Any] = {}

    class _Capture:
        context = holder.context
        _games_engine = eng

        def register(self, name: str, **_kw: Any):
            def deco(fn: Any) -> Any:
                captured[name] = fn
                return fn
            return deco

    register(_Capture())
    return captured["games"]


def _gq_row(name: str, g: Any, invented: set) -> dict[str, Any]:
    from ..games.engine import game_modes
    modes = game_modes(g)
    return {
        "name": name,
        "title": getattr(g, "title", None) or name,
        "blurb": getattr(g, "blurb", None)
        or getattr(g, "description", "") or "",
        "family": getattr(g, "family", "") or "",
        "min": getattr(g, "min_players", 1),
        "max": getattr(g, "max_players", 8),
        "min_humans": getattr(g, "min_humans", 0),
        "needs_group": bool(getattr(g, "needs_group", False)),
        "takes_wagers": bool(getattr(g, "takes_wagers", False)),
        "invented": name in invented,
        "modes": {"daily": bool(modes["daily"]),
                  "timed": bool(modes["timed"]),
                  "difficulty": bool(modes["difficulty"]),
                  "variants": sorted(modes["variants"])},
    }


def _gq_classify(action: str, out: dict[str, Any],
                 eng: Any) -> dict[str, Any]:
    """Legacy tool result -> query result: same keys, plus action,
    source, and an honest error_kind on failure."""
    if out.get("ok"):
        return {**out, "action": action, "source": _gq_source(eng)}
    msg = str(out.get("error") or "games failed")
    low = msg.lower()
    if "owner-only" in low:
        kind = "refused"
    elif ("unknown game" in low or "no player found" in low
          or "no live game" in low or "nothing live" in low):
        kind = "not_found"
    elif action == "invent":
        kind = "unavailable"
    else:
        kind = "bad_input"
    return {**out, "action": action, "error_kind": kind,
            "source": _gq_source(eng)}


def games_query(action: str = "status", *, game: str = "",
                q: str = "", players: str = "", move: str = "",
                room: str = "", theme: str = "", chat: str = "spine",
                name: str = "", rounds: Any = 3, stake: Any = 0,
                sub: str = "", tournament: str = "",
                daily: Any = False, timed: Any = False,
                difficulty: str = "normal", variant: str = "",
                step: str = "", limit: Any = 20, offset: Any = 0,
                engine: Any = None,
                context: Any = None) -> dict[str, Any]:
    """Compose the games organ. All validation runs before the
    engine (and therefore any store) is touched; unknown games and
    players are not_found, a db-less ratings board is unavailable,
    and the trivia-bank purge refusal is preserved exactly."""
    action = _GAMES_ALIASES.get(
        str(action or "").strip().lower(),
        str(action or "").strip().lower())
    if action not in GAMES_QUERY_ACTIONS:
        return _gq_err(f"unknown action {action!r} — one of "
                       f"{', '.join(GAMES_QUERY_ACTIONS)}")
    for label, value in (("limit", limit), ("offset", offset),
                         ("rounds", rounds), ("stake", stake)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _gq_err(f"{label} must be an integer")
    if not 1 <= limit <= 100 or offset < 0:
        return _gq_err("limit must be 1-100 and offset >= 0")
    if rounds < 1 or stake < 0:
        return _gq_err("rounds must be >= 1 and stake >= 0")
    for label, value in (("daily", daily), ("timed", timed)):
        if not isinstance(value, bool):
            return _gq_err(f"{label} must be a boolean")
    text = {}
    for label, value in (("game", game), ("q", q),
                         ("players", players), ("move", move),
                         ("room", room), ("theme", theme),
                         ("chat", chat), ("name", name),
                         ("sub", sub), ("tournament", tournament),
                         ("difficulty", difficulty),
                         ("variant", variant), ("step", step)):
        if not isinstance(value, str):
            return _gq_err(f"{label} must be a string")
        text[label] = value.strip()
    game = text["game"].lower()
    sub = text["sub"].lower()
    if action in ("game", "start", "join") and not game:
        return _gq_err(f"games {action} needs a game name")
    if action == "move" and not text["move"]:
        return _gq_err("games move needs move text")
    if action == "invent" and not text["theme"]:
        return _gq_err("games invent needs a theme")
    if action == "tournament" and not text["players"]:
        return _gq_err("games tournament needs players")
    if action == "trivia_bank":
        if sub not in ("", "status", "refill", "purge"):
            return _gq_err(f"unknown trivia_bank sub {sub!r} — "
                           "status|refill")
        if sub == "purge":
            return _gq_err(
                "trivia_bank purge is owner-only — refused on "
                "the public games surface. Purging the verified "
                "bank runs through the owner-gated "
                "trivia_bank_purge tool.", "refused")
    if action == "onboarding" and sub not in (
            "", "status", "start", "complete"):
        return _gq_err(f"unknown onboarding sub {sub!r} — "
                       "status|start|complete")
    if action == "onboarding" and sub == "complete" \
            and not text["step"]:
        return _gq_err("onboarding complete needs a tutorial step")

    holder = _gq_holder(engine, context)
    try:
        eng = _engine(holder)
    except Exception as exc:  # noqa: BLE001 - named, not faked
        return _gq_err(f"games engine unavailable: {exc}",
                       "unavailable")
    source = _gq_source(eng)
    invented = _invented_names(eng)
    catalogue = getattr(eng, "games", {}) or {}

    if action in ("status", "home"):
        rooms = getattr(eng, "_by_id", {}) or {}
        return {"ok": True, "action": action,
                "actions": list(GAMES_QUERY_ACTIONS),
                "games": len(catalogue),
                "invented": len([n for n in catalogue
                                 if n in invented]),
                "live_rooms": len(rooms),
                "ledger": ("durable" if getattr(eng, "db", None)
                           is not None else "in-memory"),
                "note": "games are public — anyone can play; "
                        "start one with action=start game=<name>",
                "source": source}
    if action == "list":
        rows = [_gq_row(n, g, invented)
                for n, g in sorted(catalogue.items())]
        needle = text["q"].lower()
        if needle:
            rows = [r for r in rows if needle in r["name"]
                    or needle in r["title"].lower()
                    or needle in r["blurb"].lower()
                    or needle in r["family"].lower()]
        page, meta = _gq_page(rows, limit, offset)
        return {"ok": True, "action": action, "games": page,
                **meta, "source": source}
    if action == "game":
        g = catalogue.get(game)
        if g is None:
            return _gq_err(f"unknown game {game!r} — action=list "
                           "shows the roster", "not_found", eng)
        from ..games.engine import game_modes
        modes = game_modes(g)
        return {"ok": True, "action": action,
                "game": {**_gq_row(game, g, invented),
                         "description": getattr(
                             g, "description", "") or "",
                         "howto": getattr(g, "howto", "") or "",
                         "rules": getattr(g, "rules", "") or "",
                         "channel_mode": getattr(
                             g, "channel_mode", "") or "",
                         "ai_seats": getattr(g, "ai_seats", 0),
                         "difficulties": list(modes["difficulties"]),
                         "variants": dict(modes["variants"])},
                "source": source}
    if action in ("leaderboard", "ratings") and game \
            and game not in catalogue:
        # Never an empty board dressed as a real one.
        return _gq_err(f"unknown game {game!r} — action=list "
                       "shows the roster", "not_found", eng)
    if action == "leaderboard":
        rows = eng.board.top(500, game=game)
        page, meta = _gq_page(rows, limit, offset)
        return {"ok": True, "action": action, "game": game,
                "entries": page, **meta,
                "note": eng.board.render(limit, game=game),
                "source": source}
    if action == "ratings" and getattr(eng, "db", None) is None:
        return _gq_err("ratings need the durable player ledger — "
                       "this engine has no db, so no ELO board "
                       "exists here", "unavailable", eng)
    if action == "rooms":
        by_id = getattr(eng, "_by_id", None) or {}
        live = list(by_id.values()) or list(
            (getattr(eng, "_rooms", {}) or {}).values())
        rows = [{"room_id": getattr(r, "id", ""),
                 "chat": getattr(r, "chat_key", ""),
                 "game": getattr(r, "game", ""),
                 "status": getattr(r, "status", ""),
                 "kind": getattr(r, "kind", ""),
                 "players": [p.name for p in
                             getattr(r, "players", [])]}
                for r in live]
        rows.sort(key=lambda r: (r["game"], r["room_id"]))
        page, meta = _gq_page(rows, limit, offset)
        return {"ok": True, "action": action, "rooms": page,
                **meta, "source": source}

    # Everything else delegates to the registered tool: profile,
    # season, ratings, state, spectate, start, join, move, invent,
    # tournament, onboarding, trivia_bank — one implementation.
    tool = _gq_tool(holder, eng)
    try:
        out = tool(action, game=game, players=text["players"],
                   move=text["move"], room=text["room"],
                   theme=text["theme"],
                   chat=text["chat"] or "spine", name=text["name"],
                   rounds=rounds, stake=stake, sub=sub,
                   tournament=text["tournament"], daily=daily,
                   timed=timed,
                   difficulty=text["difficulty"] or "normal",
                   variant=text["variant"], step=text["step"])
    except Exception as exc:  # noqa: BLE001 - named upstream
        return _gq_err(f"games {action} failed upstream: {exc}",
                       "upstream", eng)
    result = _gq_classify(action, dict(out), eng)
    if result.get("ok"):
        if action in ("state", "spectate") and isinstance(
                result.get("transcript"), list):
            page, meta = _gq_page(result["transcript"], limit,
                                  offset)
            result = {**result, "transcript": page, **meta}
        if action == "season" and isinstance(
                result.get("standings"), list):
            page, meta = _gq_page(result["standings"], limit,
                                  offset)
            result = {**result, "standings": page, **meta}
        if action == "ratings" and isinstance(
                result.get("note"), str):
            lines = result["note"].splitlines()
            page, meta = _gq_page(lines, limit, offset)
            result = {**result, "lines": page, **meta}
    return result


def format_games_query(out: dict[str, Any]) -> str:
    """Plain-words rendering for TG/WA parity."""
    if not out.get("ok"):
        return f"Games: {out.get('error', 'failed')}"
    action = out.get("action")
    if action in ("status", "home"):
        return (f"Games ready — {out['games']} games "
                f"({out['invented']} invented), "
                f"{out['live_rooms']} live room(s), "
                f"{out['ledger']} ledger. Say a game name to "
                f"play, or ask for the list. "
                f"Source: {out['source']}.")
    if action == "list":
        lines = [f"{r['name']} — {r['blurb'] or r['family']}"
                 for r in out["games"]]
        text = "Games: " + "; ".join(lines)
        if out.get("has_more"):
            text += f" … more ({out['total']} total)"
        return text
    if action == "game":
        g = out["game"]
        text = (f"{g['name']} ({g['min']}-{g['max']} players): "
                f"{g['description'] or g['blurb']}")
        if g.get("rules"):
            text += f" Rules: {g['rules']}"
        return text
    if action == "leaderboard":
        if not out["entries"]:
            return "Leaderboard is empty — play a game first."
        lines = [f"{i + 1}. {e['name']} — {e['points']} pts"
                 for i, e in enumerate(out["entries"])]
        text = "Leaderboard: " + "; ".join(lines)
        if out.get("has_more"):
            text += f" … more ({out['total']} total)"
        return text
    if action == "rooms":
        if not out["rooms"]:
            return "No live games right now — start one."
        lines = [f"{r['game']} ({', '.join(r['players'])})"
                 for r in out["rooms"]]
        text = "Live games: " + "; ".join(lines)
        if out.get("has_more"):
            text += f" … more ({out['total']} total)"
        return text
    if action in ("start", "join", "move"):
        msgs = out.get("messages") or []
        return "\n".join(str(m) for m in msgs) or "Game on."
    if action in ("state", "spectate"):
        head = out.get("watching") or (
            f"{out.get('game', 'game')} "
            f"({', '.join(out.get('players', []))})")
        tail = "\n".join(str(t) for t in out.get("transcript", []))
        return f"{head}\n{tail}".strip()
    if out.get("note"):
        return str(out["note"])
    if action == "invent":
        design = out.get("design") or {}
        return f"Invented {design.get('title', 'a new game')}."
    if action == "profile":
        return (f"{out.get('name')}: {out.get('wins')}W/"
                f"{out.get('losses')}L/{out.get('draws')}D, "
                f"{out.get('points')} pts, "
                f"{out.get('coins')} coins.")
    return "Games: done"
