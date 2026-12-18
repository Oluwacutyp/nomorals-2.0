"""Per-game season quests — the bridge between mastery and seasons.

Mastery already ranks a player per game (tiers, unlocks); seasons
already rank a group per quarter. Quests sit on top of both: small
per-game objectives for the current season (play N, win N, score
N in one game) that pay coins the moment they complete. The pattern
is defined per game for three games (trivia, rps, hangman) and a
generic play/win pair covers every other game, so any game gets
quests without a bespoke definition.

Progress lives in ``game_quest_progress`` (one row per
player × group × quest × season, keyed by the ISO quarter, the same
quarter the season board rolls on). Completion pays through the
player store, once ever per season — the row flips to completed in
the same write, so a replayed finish cannot pay twice. Everything
here is fail-soft: a quest failure must never sink a game finish.
"""
from __future__ import annotations

import time
from datetime import datetime
from typing import Any

__all__ = [
    "GAME_QUESTS", "GENERIC_QUESTS", "quests_for",
    "ensure_game_quest_tables", "record_game_finish",
    "quest_status_text", "season_id_for",
]

#: kind → how progress moves on one finished game.
#: "plays": +1 per finish. "wins": +1 per win. "score": the best
#: single-game score this season (a high-water mark, not a sum).
QUEST_KINDS = ("plays", "wins", "score")


def season_id_for(now: float | None = None) -> str:
    """The current season id — ISO quarter, e.g. ``2026Q4``."""
    dt = datetime.fromtimestamp(now if now is not None else time.time())
    return f"{dt.year}Q{(dt.month - 1) // 3 + 1}"


def _quest(quest_id: str, title: str, desc: str, kind: str,
           target: int, coins: int) -> dict[str, Any]:
    return {"id": quest_id, "title": title, "desc": desc,
            "kind": kind, "target": int(target), "coins": int(coins)}


#: The per-game quest pattern — three games carry bespoke quests;
#: every other game falls back to GENERIC_QUESTS.
GAME_QUESTS: dict[str, list[dict[str, Any]]] = {
    "trivia": [
        _quest("trivia-plays-3", "Quiz Night Regular",
               "Finish 3 trivia games this season", "plays", 3, 60),
        _quest("trivia-wins-2", "Quiz Champion",
               "Win 2 trivia games this season", "wins", 2, 120),
        _quest("trivia-score-100", "Century Brain",
               "Score 100+ in a single trivia game", "score", 100, 100),
    ],
    "rps": [
        _quest("rps-plays-5", "Rock Regular",
               "Finish 5 rock-paper-scissors games this season",
               "plays", 5, 50),
        _quest("rps-wins-3", "Throw Master",
               "Win 3 rock-paper-scissors games this season",
               "wins", 3, 100),
    ],
    "hangman": [
        _quest("hangman-plays-3", "Word Hunter",
               "Finish 3 hangman games this season", "plays", 3, 60),
        _quest("hangman-wins-2", "Word Sleuth",
               "Win 2 hangman games this season", "wins", 2, 120),
        _quest("hangman-score-100", "Clean Sheet",
               "Score 100+ in a single hangman game", "score", 100, 100),
    ],
    "wordle": [
        _quest("wordle-plays-3", "Daily Wordsmith",
               "Finish 3 wordle games this season", "plays", 3, 60),
        _quest("wordle-wins-2", "Five-Letter Star",
               "Win 2 wordle games this season", "wins", 2, 120),
        _quest("wordle-score-100", "Hard Mode Hero",
               "Score 100+ in a single wordle game", "score", 100, 100),
    ],
    "bingo": [
        _quest("bingo-plays-3", "Bingo Regular",
               "Finish 3 bingo games this season", "plays", 3, 60),
        _quest("bingo-wins-2", "Full House",
               "Win 2 bingo games this season", "wins", 2, 120),
        _quest("bingo-score-100", "Blackout Hunter",
               "Score 100+ in a single bingo game", "score", 100, 100),
    ],
    "arena": [
        _quest("arena-plays-5", "Arena Regular",
               "Finish 5 arena fights this season", "plays", 5, 60),
        _quest("arena-wins-3", "Gladiator",
               "Win 3 arena fights this season", "wins", 3, 150),
        _quest("arena-score-200", "Damage Dealer",
               "Score 200+ in a single arena fight", "score", 200, 120),
    ],
    "sudoku": [
        _quest("sudoku-plays-3", "Grid Regular",
               "Finish 3 sudoku puzzles this season", "plays", 3, 60),
        _quest("sudoku-wins-2", "Puzzle Master",
               "Win 2 sudoku puzzles this season", "wins", 2, 120),
        _quest("sudoku-score-500", "Speed Solver",
               "Score 500+ in a single sudoku puzzle", "score", 500, 100),
    ],
    "party": [
        _quest("party-plays-3", "Party Regular",
               "Finish 3 party games this season", "plays", 3, 50),
        _quest("party-wins-2", "Life of the Party",
               "Win 2 party games this season", "wins", 2, 100),
    ],
    "predict": [
        _quest("predict-plays-3", "Pundit",
               "Finish 3 prediction arenas this season", "plays", 3, 50),
        _quest("predict-wins-2", "Oracle",
               "Win 2 prediction arenas this season", "wins", 2, 100),
        _quest("predict-score-50", "Big Pot",
               "Score 50+ in a single prediction arena", "score", 50, 80),
    ],
    "uno": [
        _quest("uno-plays-3", "Card Shark Regular",
               "Finish 3 UNO games this season", "plays", 3, 50),
        _quest("uno-wins-2", "UNO Champion",
               "Win 2 UNO games this season", "wins", 2, 120),
        _quest("uno-score-200", "High Roller",
               "Score 200+ in a single UNO game", "score", 200, 100),
    ],
    "clicker": [
        _quest("clicker-plays-3", "Tap Regular",
               "Finish 3 clicker tables this season", "plays", 3, 50),
        _quest("clicker-bank-500", "First Fortune",
               "Bank 500+ coins in a single clicker session",
               "score", 500, 100),
        _quest("clicker-bank-5000", "Coin Tycoon",
               "Bank 5,000+ coins in a single clicker session",
               "score", 5000, 150),
    ],
    "guesssong": [
        _quest("guesssong-plays-3", "Ear Regular",
               "Finish 3 guess-the-song games this season",
               "plays", 3, 50),
        _quest("guesssong-wins-2", "Golden Ear",
               "Win 2 guess-the-song games this season", "wins", 2, 100),
        _quest("guesssong-score-300", "Name That Tune",
               "Score 300+ in a single guess-the-song game",
               "score", 300, 100),
    ],
    "spy": [
        _quest("spy-plays-3", "Undercover Regular",
               "Finish 3 spy games this season", "plays", 3, 50),
        _quest("spy-wins-2", "Master of Disguise",
               "Win 2 spy games this season (either side)",
               "wins", 2, 120),
        _quest("spy-score-150", "Sharp Eye",
               "Score 150+ in a single spy game", "score", 150, 100),
    ],
    "political": [
        _quest("political-plays-3", "Campaign Regular",
               "Finish 3 political games this season", "plays", 3, 50),
        _quest("political-wins-2", "Vote Winner",
               "Win 2 political games this season", "wins", 2, 120),
        _quest("political-score-30", "Power Broker",
               "Score 30+ in a single political game", "score", 30, 100),
    ],
}

#: The fallback every other game gets: show up, then win one.
GENERIC_QUESTS: list[dict[str, Any]] = [
    _quest("generic-plays-3", "Table Regular",
           "Finish 3 games this season", "plays", 3, 50),
    _quest("generic-wins-1", "First Blood",
           "Win 1 game this season", "wins", 1, 80),
]


def quests_for(game: str) -> list[dict[str, Any]]:
    """The quests for this game — bespoke where defined, generic
    otherwise. A copy: callers never mutate the catalogue."""
    quests = GAME_QUESTS.get((game or "").strip().lower())
    if quests:
        return [dict(q) for q in quests]
    return [dict(q, id=f"{(game or 'game').strip().lower()}-{q['id']}")
            for q in GENERIC_QUESTS]


def ensure_game_quest_tables(db: Any) -> None:
    """Create the quest progress table if it does not exist yet."""
    db.execute(
        "CREATE TABLE IF NOT EXISTS game_quest_progress ("
        "player_key TEXT NOT NULL, group_id TEXT NOT NULL, "
        "game TEXT NOT NULL, quest_id TEXT NOT NULL, "
        "season_id TEXT NOT NULL, progress INTEGER NOT NULL DEFAULT 0, "
        "completed INTEGER NOT NULL DEFAULT 0, "
        "updated_at REAL NOT NULL, "
        "PRIMARY KEY (player_key, group_id, game, quest_id, season_id))")


def record_game_finish(db: Any, store: Any, group_id: str, game: str,
                       player: Any, won: bool | None,
                       score: int, quest_coin_mult: float = 1.0) -> list[str]:
    """Fold one finished game into this player's season quests.

    Returns the quest-completion lines (already coin-paid) for the
    finish message, or [] when nothing completed / nothing could be
    recorded. Never raises. ``quest_coin_mult`` is the live
    election-policy multiplier for quest payouts (quest_boost) —
    1.0 when no policy is live.
    """
    try:
        if db is None or store is None or player is None:
            return []
        ensure_game_quest_tables(db)
        season = season_id_for()
        key = str(getattr(player, "key", "") or "")
        if not key:
            return []
        name = str(getattr(player, "name", "") or key)
        lines: list[str] = []
        for quest in quests_for(game):
            qid = str(quest["id"])
            kind = str(quest["kind"])
            target = int(quest["target"])
            row = db.query_one(
                "SELECT progress, completed FROM game_quest_progress "
                "WHERE player_key = ? AND group_id = ? AND game = ? "
                "AND quest_id = ? AND season_id = ?",
                (key, str(group_id or ""), str(game), qid, season))
            progress = int((row or {}).get("progress") or 0)
            completed = bool((row or {}).get("completed"))
            if completed:
                continue
            if kind == "plays":
                progress += 1
            elif kind == "wins":
                if won is True:
                    progress += 1
            elif kind == "score":
                progress = max(progress, max(0, int(score)))
            else:  # pragma: no cover - catalogue kinds are fixed
                continue
            now_done = progress >= target
            db.execute(
                "INSERT INTO game_quest_progress (player_key, group_id, "
                "game, quest_id, season_id, progress, completed, "
                "updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT (player_key, group_id, game, quest_id, "
                "season_id) DO UPDATE SET progress = excluded.progress, "
                "completed = excluded.completed, "
                "updated_at = excluded.updated_at",
                (key, str(group_id or ""), str(game), qid, season,
                 int(progress), 1 if now_done else 0, time.time()))
            if now_done:
                coins = int(round(int(quest["coins"])
                                  * max(1.0, float(quest_coin_mult or 1.0))))
                try:
                    store.add_coins(player, coins,
                                    reason=f"quest:{qid}")
                except Exception:  # noqa: BLE001 - quest still counts
                    pass
                lines.append(
                    f"🎯 {name} completed the {quest['title']} quest "
                    f"({game}) — +{coins} 🪙"
                    + (" (quest boost ×"
                       f"{float(quest_coin_mult or 1.0):g})"
                       if float(quest_coin_mult or 1.0) > 1.0 else ""))
                # tutorial (slice 4): finishing a quest is the quest
                # step, done for real — it completes only when it is
                # the next step, and pays out through the same store.
                try:
                    from .onboarding import note_onboarding_action
                    from .progression import award_xp

                    def _tut_reward(_key: str, _xp: int, _coins: int,
                                    _reason: str) -> None:
                        try:
                            award_xp(store, player, int(_xp),
                                     reason=_reason)
                        except Exception:  # noqa: BLE001
                            pass
                        try:
                            store.add_coins(player, int(_coins),
                                            reason=_reason)
                        except Exception:  # noqa: BLE001
                            pass

                    _tut = note_onboarding_action(
                        db, key, "quest", reward_fn=_tut_reward)
                    if _tut.get("ok"):
                        lines.append(
                            f"📖 tutorial: {_tut['step_id']} done — "
                            f"+{_tut['xp']} XP, +{_tut['coins']} 🪙")
                except Exception:  # noqa: BLE001 - quests never sink
                    pass
        return lines
    except Exception:  # noqa: BLE001 - quests never sink a finish
        return []


def quest_status_text(db: Any, group_id: str, game: str,
                      player_key: str) -> str:
    """One player's quest board for a game this season."""
    try:
        if db is None:
            return "quests need the game database — none available here."
        ensure_game_quest_tables(db)
        season = season_id_for()
        lines = [f"🎯 {game} quests — season {season}:"]
        for quest in quests_for(game):
            row = db.query_one(
                "SELECT progress, completed FROM game_quest_progress "
                "WHERE player_key = ? AND group_id = ? AND game = ? "
                "AND quest_id = ? AND season_id = ?",
                (str(player_key or ""), str(group_id or ""),
                 str(game), str(quest["id"]), season))
            progress = int((row or {}).get("progress") or 0)
            done = bool((row or {}).get("completed"))
            mark = "✅" if done else "▫️"
            lines.append(
                f"{mark} {quest['title']} — {quest['desc']} "
                f"({min(progress, int(quest['target']))}/"
                f"{quest['target']}) · +{quest['coins']} 🪙")
        return "\n".join(lines)
    except Exception:  # noqa: BLE001 - status never crashes the chat
        return "quests are unavailable right now."
