"""Gameplay analysis — the player's career record and fight patterns.

A records surface, not a match-end message: career W/L, per-game
records, and arena fight-pattern aggregates, all computed from the
records that actually exist — the profile ledger, ``game_stats``,
and the finished-room rows. Nothing is invented: a number with no
record behind it is omitted, and the window is named (finished room
rows are pruned after 30 days, so the fight pattern covers the last
30 days of arena fights, while the career totals are permanent).

Pure render — never raises, never writes.
"""
from __future__ import annotations

import json
from typing import Any

from ..core.limits import register_cap, take

__all__ = ["build_analysis", "collect_usage"]

#: finished room rows older than this are pruned by the engine —
#: the fight-pattern window the analysis can honestly cover.
_HISTORY_DAYS = 30

#: how many finished arena rooms to scan for one player's pattern
#: ``NM_GAMES_ANALYSIS_SCAN_LIMIT``; 0 = unlimited (scan every
#: finished room — the SQL LIMIT is omitted, not set to 0).
_SCAN_LIMIT = register_cap(
    "NM_GAMES_ANALYSIS_SCAN_LIMIT", 200, area="games",
    what="most finished arena rooms scanned for one player's pattern")

#: fights kept for the pattern aggregates
#: ``NM_GAMES_ANALYSIS_PATTERN_LIMIT``; 0 = unlimited (keep every
#: fight the scan found).
_PATTERN_LIMIT = register_cap(
    "NM_GAMES_ANALYSIS_PATTERN_LIMIT", 50, area="games",
    what="most fights kept for arena pattern aggregates")

#: recent-form lines shown
#: ``NM_GAMES_ANALYSIS_FORM_LIMIT``; 0 = unlimited (show every
#: decisive fight).
_FORM_LIMIT = register_cap(
    "NM_GAMES_ANALYSIS_FORM_LIMIT", 8, area="games",
    what="most recent-form fights shown in arena analysis")


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _arena_fights(db: Any, player_key: str) -> list[dict[str, Any]]:
    """The player's finished arena fights, newest first.

    Each entry is the room's persisted state blob plus the result
    derived from it (house at 0 HP = win, you at 0 HP = loss,
    neither = abandoned — a quit, never a loss). A row whose state
    can't be read is skipped, never guessed.
    """
    if db is None:
        return []
    try:
        # 0 = unlimited: the LIMIT clause is omitted, never set to 0
        # (LIMIT 0 would return no rows at all).
        if _SCAN_LIMIT:
            rows = db.query(
                "SELECT players, state, updated_at FROM game_rooms "
                "WHERE game = 'arena' AND status = 'finished' "
                "ORDER BY updated_at DESC LIMIT ?",
                (_SCAN_LIMIT,))
        else:
            rows = db.query(
                "SELECT players, state, updated_at FROM game_rooms "
                "WHERE game = 'arena' AND status = 'finished' "
                "ORDER BY updated_at DESC")
    except Exception:  # noqa: BLE001 - no room history, no pattern
        return []
    fights: list[dict[str, Any]] = []
    for row in rows or []:
        try:
            players = json.loads(row["players"] or "[]")
        except Exception:  # noqa: BLE001
            continue
        keys = set()
        for p in players if isinstance(players, list) else []:
            if isinstance(p, dict):
                keys.add(str(p.get("key", "")))
            elif isinstance(p, str):
                keys.add(p)
        if player_key not in keys:
            continue
        try:
            state = json.loads(row["state"] or "{}")
        except Exception:  # noqa: BLE001
            continue
        if not isinstance(state, dict):
            continue
        you = state.get("you") or {}
        house = state.get("house") or {}
        if not isinstance(you, dict) or not isinstance(house, dict):
            continue
        you_hp = _safe_int(you.get("hp"), -1)
        house_hp = _safe_int(house.get("hp"), -1)
        if house_hp <= 0 and you_hp > 0:
            won: bool | None = True
        elif you_hp <= 0 and house_hp > 0:
            won = False
        else:
            won = None
        fights.append({
            "won": won,
            "house_name": str(state.get("house_name") or "the house"),
            "dmg_dealt": _safe_int(state.get("dmg_dealt")),
            "dmg_taken": _safe_int(state.get("dmg_taken")),
            "turns": _safe_int(state.get("turns")),
            "dual_casts": _safe_int(state.get("dual_casts")),
            "combo_triggers": _safe_int(state.get("combo_triggers")),
            "dodges_you": _safe_int(state.get("dodges_you")),
            "dodges_house": _safe_int(state.get("dodges_house")),
            "potions_used": _safe_int(state.get("potions_used")),
            "lowest_hp": state.get("lowest_hp"),
            "max_hp": _safe_int(you.get("max_hp"), 50),
            "brutal": str(state.get("brutal_finish") or "") == "you",
            "crit_kill": str(state.get("crit_kill_by") or "") == "you",
            "skills_used": state.get("skills_used")
            if isinstance(state.get("skills_used"), dict) else None,
            "combos_used": state.get("combos_used")
            if isinstance(state.get("combos_used"), dict) else None,
            "updated_at": row["updated_at"],
        })
        if _PATTERN_LIMIT and len(fights) >= _PATTERN_LIMIT:
            break
    return fights


def collect_usage(db: Any, player_key: str,
                   fights: list[dict[str, Any]] | None = None) -> tuple[
        dict[str, int], dict[str, int], int]:
    """Career skill/combo usage from finished arena rooms.

    Returns (skills by slug, combos by name, tracked-fight count).
    Only fights that recorded usage count — tracking starts with
    this build, so a fresh player gets empty dicts and 0. Pass the
    fights ``_arena_fights`` already fetched when the caller has
    them, so the room history is scanned once per render. Never
    raises: a missing record is an empty one.
    """
    try:
        if fights is None:
            fights = _arena_fights(db, player_key)
    except Exception:  # noqa: BLE001 - no room history, no usage
        return {}, {}, 0
    decisive = [f for f in fights if f["won"] is not None]
    tracked = [f for f in decisive if f["skills_used"] is not None]
    skill_tot: dict[str, int] = {}
    combo_tot: dict[str, int] = {}
    for f in tracked:
        for slug, c in (f["skills_used"] or {}).items():
            skill_tot[str(slug)] = skill_tot.get(str(slug), 0) \
                + _safe_int(c)
        for cname, c in (f["combos_used"] or {}).items():
            combo_tot[str(cname)] = combo_tot.get(str(cname), 0) \
                + _safe_int(c)
    return skill_tot, combo_tot, len(tracked)


def build_analysis(db: Any, player_key: str,
                   display_name: str = "") -> str:
    """The player's gameplay analysis, from the real records.

    Career (profile ledger) + per-game (``game_stats``) + arena
    fight pattern (finished room rows, last 30 days). Never raises:
    a missing record renders as its honest absence.
    """
    try:
        from ..social.chat.design import divider as _divider
        from ..social.chat.design import header as _header
        from ..social.chat.design import name as _name
        from ..social.chat.design import number as _number
        from ..social.chat.design import section as _section
        from ..social.chat.design import stat_block as _stat_block

        name = (display_name or "").strip() or player_key
        lines: list[str] = []
        # the player wears the title: BOLD on its own line, the name
        # directly under it, both centered, above the head — the head
        # then carries no inline name. Without a title the head keeps
        # the name, exactly as before. A dead title store never
        # breaks the analysis.
        try:
            from .titles import TitleStore, title_block, title_effect_line
            atitle = TitleStore(db).active(player_key)
        except Exception:  # noqa: BLE001
            atitle = ""
        if atitle:
            lines.append(title_block(atitle, name))
            _fx = title_effect_line(atitle, live=True)
            if _fx:
                lines.append(_fx)
            lines.append(f"📊 {_header('GAME ANALYSIS')}")
        else:
            lines.append(f"📊 {_header('GAME ANALYSIS')} — {_name(name)}")
        lines.append(_divider())
        # ── career: the permanent ledger ──
        prof = None
        try:
            from .players import PlayerStore
            prof = PlayerStore(db).get(player_key) if db is not None \
                else None
        except Exception:  # noqa: BLE001
            prof = None
        if prof is None or int(getattr(prof, "games_played", 0) or 0) <= 0:
            lines.append("no finished games on record yet — "
                         "/game arena to start one.")
            return "\n".join(lines)
        games = int(prof.games_played or 0)
        wins = int(prof.wins or 0)
        losses = int(prof.losses or 0)
        draws = int(prof.draws or 0)
        pct = round(100 * wins / games) if games else 0
        streak = int(prof.streak or 0)
        if streak > 0:
            streak_txt = f"🔥 {streak} win streak"
        elif streak < 0:
            streak_txt = f"🧊 {-streak} losing"
        else:
            streak_txt = "no streak"
        lines.append(_section("CAREER"))
        lines.append(_stat_block([
            ("Record", f"{_number(wins)}W {_number(losses)}L "
             f"{_number(draws)}D · {_number(pct)}%"),
            ("Games", _number(games)),
            ("Streak", streak_txt),
            ("Best streak", _number(prof.best_streak or 0)),
        ]))
        # ── per game: the game_stats ledger ──
        try:
            from .achievements import get_game_stats
            per_game = get_game_stats(db, player_key) if db is not None \
                else []
        except Exception:  # noqa: BLE001
            per_game = []
        if per_game:
            lines.append("")
            lines.append(_section("PER GAME"))
            rows = []
            for g in per_game:
                played = int(g.get("played") or 0)
                won_n = int(g.get("won") or 0)
                rate = round(100 * won_n / played) if played else 0
                rows.append((
                    str(g.get("game") or "?"),
                    f"{_number(played)} played · "
                    f"{_number(won_n)}W · {rate}% · "
                    f"best {_number(g.get('best_score') or 0)}",
                ))
            lines.append(_stat_block(rows))
        # ── arena fight pattern: the last 30 days of rooms ──
        fights = _arena_fights(db, player_key)
        lines.append("")
        lines.append(_section("ARENA FIGHT PATTERN"))
        if not fights:
            lines.append("no finished arena fights in the last "
                         f"{_HISTORY_DAYS} days — the room history "
                         "only keeps that window.")
            return "\n".join(lines)
        decisive = [f for f in fights if f["won"] is not None]
        abandoned = len(fights) - len(decisive)
        fw = sum(1 for f in decisive if f["won"] is True)
        fl = len(decisive) - fw
        n = len(decisive) or 1
        avg_dealt = sum(f["dmg_dealt"] for f in decisive) // n
        avg_taken = sum(f["dmg_taken"] for f in decisive) // n
        avg_turns = sum(f["turns"] for f in decisive) // n
        flawless = sum(1 for f in decisive
                       if f["won"] is True and f["dmg_taken"] == 0)
        brutal = sum(1 for f in decisive if f["brutal"])
        comeback = sum(
            1 for f in decisive
            if f["won"] is True and f["lowest_hp"] is not None
            and _safe_int(f["lowest_hp"]) <= max(1, f["max_hp"] // 5))
        lines.append(_stat_block([
            ("Fights", f"{_number(len(decisive))} decided"
             + (f" · {_number(abandoned)} abandoned"
                if abandoned else "")),
            ("Arena W/L", f"{_number(fw)}W {_number(fl)}L"),
            ("Damage dealt", f"avg {_number(avg_dealt)} / fight"),
            ("Damage taken", f"avg {_number(avg_taken)} / fight"),
            ("Turns", f"avg {_number(avg_turns)} / fight"),
            ("Dual-casts", _number(
                sum(f["dual_casts"] for f in decisive))),
            ("Set combos", _number(
                sum(f["combo_triggers"] for f in decisive))),
            ("You dodged", _number(
                sum(f["dodges_you"] for f in decisive))),
            ("House dodged", _number(
                sum(f["dodges_house"] for f in decisive))),
            ("Potions", _number(
                sum(f["potions_used"] for f in decisive))),
            ("Flawless wins", _number(flawless)),
            ("Brutal finishes", _number(brutal)),
            ("Comeback wins", _number(comeback)),
        ]))
        # skills + combos actually used (only fights that recorded
        # them — usage tracking starts with this build)
        skill_tot, combo_tot, _n_tracked = collect_usage(
            db, player_key, fights=fights)
        tracked = [f for f in decisive if f["skills_used"] is not None]
        if tracked:
            if skill_tot or combo_tot:
                lines.append("")
                lines.append(_section("MOST USED"))
                try:
                    from .skills import SKILL_CATALOG
                    top_skills = sorted(
                        skill_tot.items(), key=lambda kv: -kv[1])[:3]
                    for slug, c in top_skills:
                        sdef = SKILL_CATALOG.get(slug)
                        sname = sdef.name if sdef else slug
                        lines.append(f"   🥋 {_name(sname)} — "
                                     f"{_number(c)}× in "
                                     f"{_number(len(tracked))} tracked "
                                     "fights")
                except Exception:  # noqa: BLE001
                    pass
                for cname, c in sorted(
                        combo_tot.items(), key=lambda kv: -kv[1])[:3]:
                    lines.append(f"   ⚡ {_name(cname)} — "
                                 f"{_number(c)}×")
        else:
            lines.append("skill + combo usage is tracked from this "
                         "build on — fight more and it fills in.")
        # recent form: the last decisive fights, newest first
        lines.append("")
        lines.append(_section("RECENT FORM"))
        for f in take(decisive, _FORM_LIMIT):
            mark = "✅ W" if f["won"] is True else "❌ L"
            lines.append(f"   {mark} vs {_name(f['house_name'])} — "
                         f"{_number(f['dmg_dealt'])} dealt, "
                         f"{_number(f['dmg_taken'])} taken, "
                         f"{_number(f['turns'])} turns")
        # what the numbers say — rules over the aggregates, never
        # a guess about any single fight
        tips: list[str] = []
        if decisive:
            if avg_taken > avg_dealt:
                tips.append("you take more than you deal — guard or "
                            "focus more, or raise defense before "
                            "chasing damage.")
            if sum(f["dodges_you"] for f in decisive) == 0 \
                    and len(decisive) >= 3:
                tips.append("you never dodged in these fights — "
                            "shadow step keeps you standing when the "
                            "house winds up.")
            if tracked and not skill_tot:
                tips.append("you win on basics alone — learn a skill "
                            "and the arena opens up.")
            if avg_turns and avg_turns >= 15:
                tips.append("long fights — a dual-cast ends them "
                            "faster than trading blows.")
        if tips:
            lines.append("")
            lines.append(_section("WHAT THE NUMBERS SAY"))
            for tip in tips:
                lines.append(f"   ▸ {tip}")
        return "\n".join(lines)
    except Exception:  # noqa: BLE001 - analysis never eats a reply
        return ("game analysis isn't available right now — "
                "try again after your next fight.")
