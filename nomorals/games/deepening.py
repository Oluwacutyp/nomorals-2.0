"""Slice-15 deepenings: shared persistence + daily/weekly clocks.

The per-game deepenings in the census all need the same three things
the pure game classes cannot reach on their own:

* a **shared daily seed** — digits, bulls, mines, wordle, sudoku and
  hangman all play the same puzzle for every player, every chat, on
  the same day (``daily_seed``);
* a **weekly world boss** — one rotating boss + affix every ISO week,
  shared by raid and arena (``weekly_boss``);
* **cross-game persistence** — champion belts (rps), king reigns,
  trivia champions, liar-of-the-week, progressive jackpots, daily
  streaks, rivalries, duel ratings, weekly boss kills, player-submitted
  content (cases, cryptograms, escape rooms, lies, word packs) and
  mayoral pledges. Games mark what happened in ``room.state`` (a
  ``belt_match`` flag, a ``jackpot_contrib`` amount, a ``submitted``
  list, …); the engine's finish hook (:func:`record_deepening_finish`)
  writes it, and ``load_shared``-style getters read it back at the
  next table open.

Everything here is fail-soft and DB-backed (SQLite, same shape as
``game_quests``): a deepening failure must never sink a game finish.
No hard caps anywhere in this module — streaks, pots, ratings and
defenses grow without a ceiling; any limit a game wants stays a
configurable knob on the game itself.
"""
from __future__ import annotations

import hashlib
import json
import time
from datetime import date, datetime, timedelta
from typing import Any

__all__ = [
    "daily_day", "daily_seed", "weekly_boss", "WEEKLY_BOSSES",
    "ensure_deepening_tables", "record_deepening_finish",
    "belt_holder", "reign_holder", "trivia_champion",
    "jackpot_pot", "jackpot_add", "jackpot_pay",
    "daily_streak", "liar_of_week", "rivalry_record", "duel_rating",
    "weekly_boss_kills", "submitted_pool", "save_submission",
    "pledges_for", "pledge_done", "office_holders", "season_pass_tiers",
    "hunt_chain_info", "clicker_load", "clicker_save",
]


def daily_day(now: float | None = None) -> str:
    """Today as ``YYYY-MM-DD`` (local time) — the daily clock."""
    return datetime.fromtimestamp(
        now if now is not None else time.time()).strftime("%Y-%m-%d")


def daily_seed(name: str, day: str | None = None) -> int:
    """Deterministic seed for ``name`` on ``day``.

    The same game on the same day draws the same puzzle for every
    player in every chat — the shared daily is the point. Different
    games get different seeds on the same day.
    """
    key = f"{(name or '').strip().lower()}:{day or daily_day()}"
    digest = hashlib.sha256(key.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big")


#: weekly world-boss rotation: (boss name, affix, one-line tell).
#: The affix is a real dial — raid and arena both read it.
WEEKLY_BOSSES: tuple[tuple[str, str, str], ...] = (
    ("Gorefang the Render", "molten",
     "molten — cleaves twice as often, burns on every slam."),
    ("Mama Brute", "frozen",
     "frozen — slower swings, thicker hide (+def)."),
    ("The Hollow King", "storm",
     "storm — enrages early, at 40% HP."),
    ("Rustmaw", "molten",
     "molten — cleaves twice as often, burns on every slam."),
    ("Vex the Unbroken", "storm",
     "storm — enrages early, at 40% HP."),
    ("The Hollow King", "frozen",
     "frozen — slower swings, thicker hide (+def)."),
)


def weekly_boss(now: float | None = None) -> dict[str, Any]:
    """This ISO week's world boss: ``{week, name, affix, blurb}``."""
    dt = datetime.fromtimestamp(now if now is not None else time.time())
    iso_year, iso_week, _ = dt.isocalendar()
    week = f"{iso_year}W{iso_week:02d}"
    idx = (iso_year * 53 + iso_week) % len(WEEKLY_BOSSES)
    name, affix, blurb = WEEKLY_BOSSES[idx]
    return {"week": week, "name": name, "affix": affix, "blurb": blurb}


# ── tables ─────────────────────────────────────────────────────────────────

def ensure_deepening_tables(db: Any) -> None:
    """Create every deepening table (idempotent, fail-soft)."""
    if db is None:
        return
    stmts = (
        "CREATE TABLE IF NOT EXISTS game_belts ("
        "group_id TEXT NOT NULL, game TEXT NOT NULL, "
        "holder_key TEXT NOT NULL, holder_name TEXT NOT NULL, "
        "defenses INTEGER NOT NULL DEFAULT 0, "
        "updated_at REAL NOT NULL, "
        "PRIMARY KEY (group_id, game))",
        "CREATE TABLE IF NOT EXISTS game_reigns ("
        "group_id TEXT NOT NULL, game TEXT NOT NULL, "
        "holder_key TEXT NOT NULL, holder_name TEXT NOT NULL, "
        "defenses INTEGER NOT NULL DEFAULT 0, "
        "updated_at REAL NOT NULL, "
        "PRIMARY KEY (group_id, game))",
        "CREATE TABLE IF NOT EXISTS game_champions ("
        "group_id TEXT NOT NULL, game TEXT NOT NULL, "
        "holder_key TEXT NOT NULL, holder_name TEXT NOT NULL, "
        "wins INTEGER NOT NULL DEFAULT 0, "
        "updated_at REAL NOT NULL, "
        "PRIMARY KEY (group_id, game))",
        "CREATE TABLE IF NOT EXISTS game_liar_week ("
        "group_id TEXT NOT NULL, week TEXT NOT NULL, "
        "holder_key TEXT NOT NULL, holder_name TEXT NOT NULL, "
        "fooled INTEGER NOT NULL DEFAULT 0, "
        "updated_at REAL NOT NULL, "
        "PRIMARY KEY (group_id, week))",
        "CREATE TABLE IF NOT EXISTS game_jackpots ("
        "group_id TEXT NOT NULL, game TEXT NOT NULL, "
        "pot INTEGER NOT NULL DEFAULT 0, "
        "updated_at REAL NOT NULL, "
        "PRIMARY KEY (group_id, game))",
        "CREATE TABLE IF NOT EXISTS game_daily_streaks ("
        "player_key TEXT NOT NULL, game TEXT NOT NULL, "
        "streak INTEGER NOT NULL DEFAULT 0, "
        "best INTEGER NOT NULL DEFAULT 0, "
        "last_day TEXT NOT NULL DEFAULT '', "
        "PRIMARY KEY (player_key, game))",
        "CREATE TABLE IF NOT EXISTS game_rivalries ("
        "group_id TEXT NOT NULL, game TEXT NOT NULL, "
        "a_key TEXT NOT NULL, b_key TEXT NOT NULL, "
        "a_name TEXT NOT NULL DEFAULT '', "
        "b_name TEXT NOT NULL DEFAULT '', "
        "a_wins INTEGER NOT NULL DEFAULT 0, "
        "b_wins INTEGER NOT NULL DEFAULT 0, "
        "updated_at REAL NOT NULL, "
        "PRIMARY KEY (group_id, game, a_key, b_key))",
        "CREATE TABLE IF NOT EXISTS game_ratings ("
        "player_key TEXT NOT NULL, game TEXT NOT NULL, "
        "rating INTEGER NOT NULL DEFAULT 1000, "
        "wins INTEGER NOT NULL DEFAULT 0, "
        "losses INTEGER NOT NULL DEFAULT 0, "
        "updated_at REAL NOT NULL, "
        "PRIMARY KEY (player_key, game))",
        "CREATE TABLE IF NOT EXISTS game_boss_weeks ("
        "group_id TEXT NOT NULL, week TEXT NOT NULL, "
        "game TEXT NOT NULL, boss TEXT NOT NULL, "
        "kills INTEGER NOT NULL DEFAULT 0, "
        "updated_at REAL NOT NULL, "
        "PRIMARY KEY (group_id, week, game))",
        "CREATE TABLE IF NOT EXISTS game_submissions ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "kind TEXT NOT NULL, group_id TEXT NOT NULL, "
        "author_key TEXT NOT NULL DEFAULT '', "
        "author_name TEXT NOT NULL DEFAULT '', "
        "payload TEXT NOT NULL DEFAULT '', "
        "used_count INTEGER NOT NULL DEFAULT 0, "
        "created_at REAL NOT NULL)",
        "CREATE TABLE IF NOT EXISTS game_pledges ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "group_id TEXT NOT NULL, mayor_key TEXT NOT NULL DEFAULT '', "
        "mayor_name TEXT NOT NULL DEFAULT '', "
        "pledge TEXT NOT NULL DEFAULT '', "
        "season_id TEXT NOT NULL DEFAULT '', "
        "done INTEGER NOT NULL DEFAULT 0, "
        "created_at REAL NOT NULL)",
        "CREATE TABLE IF NOT EXISTS game_clicker ("
        "player_key TEXT NOT NULL, group_id TEXT NOT NULL, "
        "bank INTEGER NOT NULL DEFAULT 0, "
        "taps INTEGER NOT NULL DEFAULT 0, "
        "upgrades TEXT NOT NULL DEFAULT '{}', "
        "prestige INTEGER NOT NULL DEFAULT 0, "
        "last_seen REAL NOT NULL DEFAULT 0, "
        "PRIMARY KEY (player_key, group_id))",
        "CREATE TABLE IF NOT EXISTS political_offices ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "group_id TEXT NOT NULL, office TEXT NOT NULL DEFAULT '', "
        "holder_key TEXT NOT NULL DEFAULT '', "
        "holder_name TEXT NOT NULL DEFAULT '', "
        "season_id TEXT NOT NULL DEFAULT '', "
        "created_at REAL NOT NULL)",
    )
    for stmt in stmts:
        try:
            db.execute(stmt)
        except Exception:  # noqa: BLE001 - one bad table never sinks
            pass


def _yesterday(day: str) -> str:
    try:
        d = datetime.strptime(day, "%Y-%m-%d") - timedelta(days=1)
        return d.strftime("%Y-%m-%d")
    except Exception:  # noqa: BLE001
        return ""


def _q1(db: Any, sql: str, params: tuple = ()) -> dict[str, Any]:
    try:
        row = db.query_one(sql, params)
        return dict(row) if row else {}
    except Exception:  # noqa: BLE001
        return {}


# ── getters (what the next table open reads) ───────────────────────────────

def belt_holder(db: Any, group_id: str,
                game: str = "rps") -> dict[str, Any]:
    ensure_deepening_tables(db)
    row = _q1(db, "SELECT holder_key, holder_name, defenses "
                   "FROM game_belts WHERE group_id = ? AND game = ?",
              (str(group_id or ""), game))
    # normalised aliases: the games read "key"/"name", the record
    # functions read "holder_key"/"holder_name" — both are here.
    if row:
        row["key"] = row.get("holder_key", "")
        row["name"] = row.get("holder_name", "")
    return row


def reign_holder(db: Any, group_id: str,
                 game: str = "king") -> dict[str, Any]:
    ensure_deepening_tables(db)
    row = _q1(db, "SELECT holder_key, holder_name, defenses "
                   "FROM game_reigns WHERE group_id = ? AND game = ?",
              (str(group_id or ""), game))
    if row:
        row["key"] = row.get("holder_key", "")
        row["name"] = row.get("holder_name", "")
    return row


def trivia_champion(db: Any, group_id: str) -> dict[str, Any]:
    ensure_deepening_tables(db)
    row = _q1(db, "SELECT holder_key, holder_name, wins "
                   "FROM game_champions "
                   "WHERE group_id = ? AND game = 'trivia'",
              (str(group_id or ""),))
    if row:
        row["key"] = row.get("holder_key", "")
        row["name"] = row.get("holder_name", "")
    return row


def jackpot_pot(db: Any, group_id: str, game: str) -> int:
    ensure_deepening_tables(db)
    row = _q1(db, "SELECT pot FROM game_jackpots "
                  "WHERE group_id = ? AND game = ?",
              (str(group_id or ""), game))
    return int(row.get("pot") or 0)


def jackpot_add(db: Any, group_id: str, game: str, amount: int) -> int:
    """Feed the progressive pot; returns the new pot. Never raises."""
    ensure_deepening_tables(db)
    try:
        db.execute(
            "INSERT INTO game_jackpots "
            "(group_id, game, pot, updated_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (group_id, game) DO UPDATE SET "
            "pot = pot + excluded.pot, updated_at = excluded.updated_at",
            (str(group_id or ""), game, max(0, int(amount)), time.time()))
    except Exception:  # noqa: BLE001
        pass
    return jackpot_pot(db, group_id, game)


def jackpot_pay(db: Any, group_id: str, game: str) -> int:
    """Take the whole pot (a jackpot win); returns what was paid."""
    pot = jackpot_pot(db, group_id, game)
    if pot <= 0:
        return 0
    try:
        db.execute(
            "UPDATE game_jackpots SET pot = 0, updated_at = ? "
            "WHERE group_id = ? AND game = ?",
            (time.time(), str(group_id or ""), game))
    except Exception:  # noqa: BLE001
        pass
    return pot


def daily_streak(db: Any, player_key: str, game: str) -> dict[str, Any]:
    ensure_deepening_tables(db)
    row = _q1(db, "SELECT streak, best, last_day "
                  "FROM game_daily_streaks "
                  "WHERE player_key = ? AND game = ?",
              (str(player_key or ""), game))
    return {"streak": int(row.get("streak") or 0),
            "best": int(row.get("best") or 0),
            "last_day": str(row.get("last_day") or "")}


def liar_of_week(db: Any, group_id: str,
                 week: str | None = None) -> dict[str, Any]:
    ensure_deepening_tables(db)
    wk = week or weekly_boss()["week"]
    return _q1(db, "SELECT holder_key, holder_name, fooled "
                    "FROM game_liar_week WHERE group_id = ? AND week = ?",
               (str(group_id or ""), wk))


def rivalry_record(db: Any, group_id: str, game: str,
                   a_key: str, b_key: str) -> dict[str, Any]:
    ensure_deepening_tables(db)
    lo, hi = sorted((str(a_key or ""), str(b_key or "")))
    row = _q1(db, "SELECT a_key, b_key, a_name, b_name, a_wins, b_wins "
                  "FROM game_rivalries "
                  "WHERE group_id = ? AND game = ? "
                  "AND a_key = ? AND b_key = ?",
              (str(group_id or ""), game, lo, hi))
    return {"a_key": row.get("a_key", lo), "b_key": row.get("b_key", hi),
            "a_name": row.get("a_name", ""), "b_name": row.get("b_name", ""),
            "a_wins": int(row.get("a_wins") or 0),
            "b_wins": int(row.get("b_wins") or 0)}


def duel_rating(db: Any, player_key: str,
                game: str = "duel") -> dict[str, Any]:
    ensure_deepening_tables(db)
    row = _q1(db, "SELECT rating, wins, losses FROM game_ratings "
                  "WHERE player_key = ? AND game = ?",
              (str(player_key or ""), game))
    return {"rating": int(row.get("rating") or 1000),
            "wins": int(row.get("wins") or 0),
            "losses": int(row.get("losses") or 0)}


DETECTIVE_RANKS: tuple[tuple[int, str], ...] = (
    (0, "Rookie Sleuth"),
    (1100, "Detective"),
    (1250, "Inspector"),
    (1400, "Chief Detective"),
)


def detective_rank(rating: int) -> str:
    """The detective title for a mystery rating."""
    rank = DETECTIVE_RANKS[0][1]
    for floor, name in DETECTIVE_RANKS:
        if int(rating) >= floor:
            rank = name
    return rank


def record_mystery_win(db: Any, player_key: str) -> dict[str, Any]:
    """A solved murder mystery raises the solver's detective
    rating (+16, like a ladder win) and their solve count."""
    try:
        ensure_deepening_tables(db)
        cur = duel_rating(db, player_key, "mystery")
        rating = cur["rating"] + 16
        db.execute(
            "INSERT INTO game_ratings "
            "(player_key, game, rating, wins, losses, updated_at) "
            "VALUES (?, 'mystery', ?, ?, ?, ?) "
            "ON CONFLICT (player_key, game) DO UPDATE SET "
            "rating = excluded.rating, wins = excluded.wins, "
            "losses = excluded.losses, "
            "updated_at = excluded.updated_at",
            (str(player_key or ""), rating, cur["wins"] + 1,
             cur["losses"], time.time()))
        return {"rating": rating, "wins": cur["wins"] + 1,
                "losses": cur["losses"],
                "rank": detective_rank(rating)}
    except Exception:  # noqa: BLE001
        return {"rating": 1000, "wins": 0, "losses": 0,
                "rank": detective_rank(1000)}


def weekly_boss_kills(db: Any, group_id: str, week: str,
                       game: str) -> int:
    ensure_deepening_tables(db)
    row = _q1(db, "SELECT kills FROM game_boss_weeks "
                  "WHERE group_id = ? AND week = ? AND game = ?",
              (str(group_id or ""), week, game))
    return int(row.get("kills") or 0)


def submitted_pool(db: Any, kind: str, group_id: str,
                   limit: int = 50) -> list[dict[str, Any]]:
    """Player-submitted content for a game kind, oldest first."""
    ensure_deepening_tables(db)
    try:
        rows = db.query(
            "SELECT id, author_key, author_name, payload, used_count "
            "FROM game_submissions WHERE kind = ? AND group_id = ? "
            "ORDER BY id ASC LIMIT ?",
            (kind, str(group_id or ""), max(1, int(limit))))
        out = []
        for row in rows or []:
            try:
                payload = json.loads(str(row.get("payload") or "{}"))
            except Exception:  # noqa: BLE001
                continue
            if isinstance(payload, dict):
                out.append({"id": row.get("id"),
                            "author_key": row.get("author_key", ""),
                            "author_name": row.get("author_name", ""),
                            "used_count": int(row.get("used_count") or 0),
                            **payload})
        return out
    except Exception:  # noqa: BLE001
        return []


def save_submission(db: Any, kind: str, group_id: str, author_key: str,
                    author_name: str, payload: dict[str, Any]) -> bool:
    ensure_deepening_tables(db)
    try:
        db.execute(
            "INSERT INTO game_submissions "
            "(kind, group_id, author_key, author_name, payload, "
            "used_count, created_at) VALUES (?, ?, ?, ?, ?, 0, ?)",
            (kind, str(group_id or ""), str(author_key or ""),
             str(author_name or ""), json.dumps(payload), time.time()))
        return True
    except Exception:  # noqa: BLE001
        return False


def pledges_for(db: Any, group_id: str,
                season_id: str = "") -> list[dict[str, Any]]:
    """Open mayoral pledges for a group (this season when given)."""
    ensure_deepening_tables(db)
    try:
        if season_id:
            rows = db.query(
                "SELECT id, mayor_key, mayor_name, pledge, done "
                "FROM game_pledges WHERE group_id = ? "
                "AND season_id = ? AND done = 0 ORDER BY id ASC",
                (str(group_id or ""), season_id))
        else:
            rows = db.query(
                "SELECT id, mayor_key, mayor_name, pledge, done "
                "FROM game_pledges WHERE group_id = ? AND done = 0 "
                "ORDER BY id ASC",
                (str(group_id or ""),))
        return [{"id": r.get("id"), "mayor_key": r.get("mayor_key", ""),
                 "mayor_name": r.get("mayor_name", ""),
                 "pledge": r.get("pledge", ""),
                 "done": bool(r.get("done"))} for r in (rows or [])]
    except Exception:  # noqa: BLE001
        return []


def pledge_done(db: Any, pledge_id: int) -> dict[str, Any]:
    """Mark a pledge done; returns the pledge row (or {})."""
    ensure_deepening_tables(db)
    try:
        row = db.query_one(
            "SELECT id, mayor_key, mayor_name, pledge, done "
            "FROM game_pledges WHERE id = ?", (int(pledge_id),))
        if not row or row.get("done"):
            return dict(row) if row else {}
        db.execute("UPDATE game_pledges SET done = 1 WHERE id = ?",
                   (int(pledge_id),))
        return dict(row)
    except Exception:  # noqa: BLE001
        return {}


def office_holders(db: Any, group_id: str,
                   season_id: str = "") -> list[dict[str, Any]]:
    """The political office holders for a group (this season when
    given) — the latest holder per office wins."""
    ensure_deepening_tables(db)
    try:
        if season_id:
            rows = db.query(
                "SELECT office, holder_key, holder_name "
                "FROM political_offices WHERE group_id = ? "
                "AND season_id = ? ORDER BY id ASC",
                (str(group_id or ""), season_id))
        else:
            rows = db.query(
                "SELECT office, holder_key, holder_name "
                "FROM political_offices WHERE group_id = ? ORDER BY id ASC",
                (str(group_id or ""),))
        latest: dict[str, dict[str, Any]] = {}
        for r in (rows or []):
            latest[str(r.get("office") or "")] = {
                "office": str(r.get("office") or ""),
                "holder_key": str(r.get("holder_key") or ""),
                "holder_name": str(r.get("holder_name") or "")}
        return [latest[k] for k in sorted(latest)]
    except Exception:  # noqa: BLE001
        return []


# ── season pass ────────────────────────────────────────────────────────────

#: season-pass tiers: (points, free-track reward, gem-track reward).
#: Free track pays coins; the gem track pays gems. No ceiling on the
#: points a season can hold — the tiers are milestones, not caps.
SEASON_PASS_TIERS: tuple[tuple[int, str, int], ...] = (
    (50, "coins", 100),
    (150, "coins", 250),
    (300, "coins", 500),
    (600, "coins", 1000),
    (100, "gems", 5),
    (400, "gems", 15),
    (1000, "gems", 30),
)


def season_pass_tiers(points: int) -> dict[str, Any]:
    """Which pass tiers ``points`` have reached, and the next one."""
    reached = [t for t in SEASON_PASS_TIERS if int(points) >= t[0]]
    upcoming = [t for t in SEASON_PASS_TIERS if int(points) < t[0]]
    upcoming.sort(key=lambda t: t[0])
    return {"points": int(points), "reached": reached,
            "next": upcoming[0] if upcoming else None,
            "total": len(SEASON_PASS_TIERS)}


# ── hunt chains ────────────────────────────────────────────────────────────

#: hunt-chain rungs: (consecutive hunt days, bonus coins, label).
#: Day 7 is the boss hunt — an arena boss fight, not a plain win.
HUNT_CHAIN_RUNGS: tuple[tuple[int, int, str], ...] = (
    (3, 150, "3-day hunt chain"),
    (5, 300, "5-day hunt chain"),
    (7, 500, "BOSS HUNT — 7-day chain"),
)


def hunt_chain_info(db: Any, player_key: str,
                    today: str | None = None) -> dict[str, Any]:
    """Consecutive daily-hunt days for a player, and the next rung.

    Reads the ``daily_hunts`` table (one row per completed day) —
    the chain is the run of consecutive days ending today/yesterday.
    """
    today = today or daily_day()
    try:
        db.execute(
            "CREATE TABLE IF NOT EXISTS daily_hunts ("
            "player_key TEXT NOT NULL, hunt_date TEXT NOT NULL, "
            "completed_at REAL NOT NULL DEFAULT 0, "
            "PRIMARY KEY (player_key, hunt_date))")
        rows = db.query(
            "SELECT hunt_date FROM daily_hunts WHERE player_key = ? "
            "ORDER BY hunt_date DESC LIMIT 30", (str(player_key or ""),))
        days = {str(r.get("hunt_date") or "") for r in (rows or [])}
    except Exception:  # noqa: BLE001
        return {"chain": 0, "next_rung": None, "boss_day": False}
    chain = 0
    cursor = today if today in days else _yesterday(today)
    if cursor not in days:
        return {"chain": 0, "next_rung": HUNT_CHAIN_RUNGS[0],
                "boss_day": False}
    while cursor in days:
        chain += 1
        cursor = _yesterday(cursor)
    nxt = next((r for r in HUNT_CHAIN_RUNGS if r[0] > chain), None)
    return {"chain": chain, "next_rung": nxt,
            "boss_day": chain >= 7 and chain % 7 == 0}


# ── clicker persistence ──────────────────────────────────────────────────

def clicker_load(db: Any, group_id: str,
                 player_key: str) -> dict[str, Any] | None:
    """The saved clicker for a player in a chat (bank, taps,
    upgrades, prestige, last_seen) — None when never played. The
    game restores it at the next table and accrues the idle income
    earned since ``last_seen``."""
    try:
        ensure_deepening_tables(db)
        row = _q1(db, "SELECT bank, taps, upgrades, prestige, "
                       "last_seen FROM game_clicker "
                       "WHERE player_key = ? AND group_id = ?",
                  (str(player_key or ""), str(group_id or "")))
        if not row:
            return None
        try:
            upgrades = json.loads(str(row.get("upgrades") or "{}"))
        except Exception:  # noqa: BLE001 - a bad blob is no upgrades
            upgrades = {}
        return {"bank": int(row.get("bank") or 0),
                "taps": int(row.get("taps") or 0),
                "upgrades": upgrades if isinstance(upgrades, dict) else {},
                "prestige": int(row.get("prestige") or 0),
                "last_seen": float(row.get("last_seen") or 0)}
    except Exception:  # noqa: BLE001 - persistence never sinks a game
        return None


def clicker_save(db: Any, group_id: str, player_key: str,
                 data: dict[str, Any]) -> None:
    """Persist one player's clicker. Never raises."""
    try:
        ensure_deepening_tables(db)
        db.execute(
            "INSERT INTO game_clicker (player_key, group_id, bank, "
            "taps, upgrades, prestige, last_seen) "
            "VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (player_key, group_id) DO UPDATE SET "
            "bank = excluded.bank, taps = excluded.taps, "
            "upgrades = excluded.upgrades, "
            "prestige = excluded.prestige, "
            "last_seen = excluded.last_seen",
            (str(player_key or ""), str(group_id or ""),
             max(0, int(data.get("bank") or 0)),
             max(0, int(data.get("taps") or 0)),
             json.dumps(dict(data.get("upgrades") or {})),
             max(0, int(data.get("prestige") or 0)),
             float(data.get("last_seen") or time.time())))
    except Exception:  # noqa: BLE001 - persistence never sinks a game
        pass


def _record_clicker(db: Any, group_id: str, game: str,
                    state: dict[str, Any], players: list) -> None:
    """Fold a finished clicker table into the persistent store.

    The bank is saved as the game left it: the settle's coin_payout
    zeroes the bank as it pays it into the wallet, so a cashed-out
    table saves an empty bank — never paid twice — while upgrades,
    prestige and tap counts carry on to the next table. A table
    that closed without a settle (idle expiry) saves the bank whole.
    """
    if game != "clicker":
        return
    for p in players:
        if getattr(p, "is_ai", False):
            continue
        key = str(getattr(p, "key", "") or "")
        if not key:
            continue
        clicker_save(db, group_id, key, {
            "bank": int((state.get("bank") or {}).get(key, 0)),
            "taps": int((state.get("taps") or {}).get(key, 0)),
            "upgrades": dict((state.get("upgrades") or {}).get(key, {})),
            "prestige": int((state.get("prestige") or {}).get(key, 0)),
            "last_seen": time.time()})


# ── the finish hook ────────────────────────────────────────────────────────

def _record_daily_streak(db: Any, group_id: str, game: str,
                         player: Any, won: bool | None,
                         state: dict[str, Any],
                         lines: list[str]) -> None:
    # A daily game counts when the room played the daily mode
    # (state["daily"]) or explicitly marked the solve — the hook
    # only credits a win, so a lost daily never extends a streak.
    if not (state.get("daily_solved") or state.get("daily")) \
            or won is not True:
        return
    day = str(state.get("daily_day") or daily_day())
    key = str(getattr(player, "key", "") or "")
    if not key:
        return
    cur = daily_streak(db, key, game)
    if cur["last_day"] == day:
        streak = cur["streak"]
    elif cur["last_day"] == _yesterday(day):
        streak = cur["streak"] + 1
    else:
        streak = 1
    try:
        db.execute(
            "INSERT INTO game_daily_streaks "
            "(player_key, game, streak, best, last_day) "
            "VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT (player_key, game) DO UPDATE SET "
            "streak = excluded.streak, best = excluded.best, "
            "last_day = excluded.last_day",
            (key, game, streak, max(cur["best"], streak), day))
    except Exception:  # noqa: BLE001
        return
    name = str(getattr(player, "name", "") or key)
    lines.append(f"📅 {name}'s {game} daily streak: {streak} day"
                 f"{'s' if streak != 1 else ''}"
                 f" (best {max(cur['best'], streak)}).")


def _record_belt(db: Any, group_id: str, state: dict[str, Any],
                 winner: Any, lines: list[str]) -> None:
    if not state.get("belt_match") or winner is None \
            or getattr(winner, "is_ai", False):
        return
    game = "rps"
    cur = belt_holder(db, group_id, game)
    key = str(getattr(winner, "key", "") or "")
    name = str(getattr(winner, "name", "") or key)
    if cur.get("holder_key") == key:
        defenses = int(cur.get("defenses") or 0) + 1
        try:
            db.execute(
                "UPDATE game_belts SET defenses = ?, updated_at = ? "
                "WHERE group_id = ? AND game = ?",
                (defenses, time.time(), str(group_id or ""), game))
        except Exception:  # noqa: BLE001
            pass
        lines.append(f"🥇 {name} defends the rps belt "
                     f"({defenses} defense{'s' if defenses != 1 else ''}).")
        return
    try:
        db.execute(
            "INSERT INTO game_belts "
            "(group_id, game, holder_key, holder_name, defenses, "
            "updated_at) VALUES (?, ?, ?, ?, 0, ?) "
            "ON CONFLICT (group_id, game) DO UPDATE SET "
            "holder_key = excluded.holder_key, "
            "holder_name = excluded.holder_name, defenses = 0, "
            "updated_at = excluded.updated_at",
            (str(group_id or ""), game, key, name, time.time()))
    except Exception:  # noqa: BLE001
        return
    prev = str(cur.get("holder_name") or "")
    if prev:
        lines.append(f"🥇 {name} takes the rps belt from {prev}!")
    else:
        lines.append(f"🥇 {name} claims the rps belt — first holder!")


def _record_reign(db: Any, group_id: str, state: dict[str, Any],
                  winner: Any, lines: list[str]) -> None:
    if not (state.get("reign_defense") or state.get("reign_takeover")):
        return
    if winner is None or getattr(winner, "is_ai", False):
        return
    key = str(getattr(winner, "key", "") or "")
    name = str(getattr(winner, "name", "") or key)
    if state.get("reign_defense"):
        cur = reign_holder(db, group_id, "king")
        defenses = int(cur.get("defenses") or 0) + 1
        try:
            db.execute(
                "UPDATE game_reigns SET defenses = ?, updated_at = ? "
                "WHERE group_id = ? AND game = 'king'",
                (defenses, time.time(), str(group_id or "")))
        except Exception:  # noqa: BLE001
            pass
        lines.append(f"👑 {name} holds the hill — reign defense "
                     f"#{defenses}.")
        return
    try:
        db.execute(
            "INSERT INTO game_reigns "
            "(group_id, game, holder_key, holder_name, defenses, "
            "updated_at) VALUES (?, 'king', ?, ?, 0, ?) "
            "ON CONFLICT (group_id, game) DO UPDATE SET "
            "holder_key = excluded.holder_key, "
            "holder_name = excluded.holder_name, defenses = 0, "
            "updated_at = excluded.updated_at",
            (str(group_id or ""), key, name, time.time()))
    except Exception:  # noqa: BLE001
        return
    lines.append(f"👑 {name} takes the hill — a new reign begins!")


def _record_champion(db: Any, group_id: str, state: dict[str, Any],
                     winner: Any, lines: list[str]) -> None:
    if not state.get("champion_match") or winner is None \
            or getattr(winner, "is_ai", False):
        return
    key = str(getattr(winner, "key", "") or "")
    name = str(getattr(winner, "name", "") or key)
    cur = trivia_champion(db, group_id)
    if cur.get("holder_key") == key:
        return
    try:
        db.execute(
            "INSERT INTO game_champions "
            "(group_id, game, holder_key, holder_name, wins, "
            "updated_at) VALUES (?, 'trivia', ?, ?, 1, ?) "
            "ON CONFLICT (group_id, game) DO UPDATE SET "
            "holder_key = excluded.holder_key, "
            "holder_name = excluded.holder_name, "
            "wins = game_champions.wins + 1, "
            "updated_at = excluded.updated_at",
            (str(group_id or ""), key, name, time.time()))
    except Exception:  # noqa: BLE001
        return
    prev = str(cur.get("holder_name") or "")
    if prev:
        lines.append(f"🏆 {name} dethrones {prev} — trivia champion!")
    else:
        lines.append(f"🏆 {name} is the first trivia champion!")


def _record_liar(db: Any, group_id: str, state: dict[str, Any],
                 lines: list[str]) -> None:
    cand = state.get("liar_week_candidate") or {}
    fooled = int(cand.get("fooled") or 0)
    key = str(cand.get("key") or "")
    name = str(cand.get("name") or key)
    if not key or fooled <= 0:
        return
    week = weekly_boss()["week"]
    cur = liar_of_week(db, group_id, week)
    if fooled <= int(cur.get("fooled") or 0):
        return
    try:
        db.execute(
            "INSERT INTO game_liar_week "
            "(group_id, week, holder_key, holder_name, fooled, "
            "updated_at) VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (group_id, week) DO UPDATE SET "
            "holder_key = excluded.holder_key, "
            "holder_name = excluded.holder_name, "
            "fooled = excluded.fooled, "
            "updated_at = excluded.updated_at",
            (str(group_id or ""), week, key, name, fooled, time.time()))
    except Exception:  # noqa: BLE001
        return
    lines.append(f"🎭 {name} is liar of the week — {fooled} table"
                 f"{'s' if fooled != 1 else ''} fooled!")


def _record_jackpot(db: Any, store: Any, group_id: str, game: str,
                    state: dict[str, Any], winner: Any,
                    lines: list[str]) -> None:
    contrib = int(state.get("jackpot_contrib") or 0)
    if contrib > 0:
        jackpot_add(db, group_id, game, contrib)
    if not state.get("jackpot_win") or winner is None \
            or getattr(winner, "is_ai", False):
        return
    pot = jackpot_pay(db, group_id, game)
    if pot <= 0:
        return
    name = str(getattr(winner, "name", "") or "")
    try:
        if store is not None:
            store.add_coins(winner, pot, reason=f"jackpot:{game}")
    except Exception:  # noqa: BLE001
        pass
    lines.append(f"🎰 JACKPOT! {name} takes the {game} pot — "
                 f"+{pot} 🪙!")


def _record_rivalry(db: Any, group_id: str, game: str,
                    state: dict[str, Any], winner: Any) -> None:
    riv = state.get("rivalry") or {}
    a_key, b_key = str(riv.get("a") or ""), str(riv.get("b") or "")
    if not a_key or not b_key or a_key == b_key:
        return
    if winner is None or getattr(winner, "is_ai", False):
        return
    w_key = str(getattr(winner, "key", "") or "")
    if w_key not in (a_key, b_key):
        return
    lo, hi = sorted((a_key, b_key))
    a_name = str(riv.get("a_name") or "")
    b_name = str(riv.get("b_name") or "")
    cur = rivalry_record(db, group_id, game, a_key, b_key)
    a_wins, b_wins = cur["a_wins"], cur["b_wins"]
    if w_key == lo:
        a_wins += 1
    else:
        b_wins += 1
    try:
        db.execute(
            "INSERT INTO game_rivalries "
            "(group_id, game, a_key, b_key, a_name, b_name, a_wins, "
            "b_wins, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (group_id, game, a_key, b_key) DO UPDATE SET "
            "a_name = excluded.a_name, b_name = excluded.b_name, "
            "a_wins = excluded.a_wins, b_wins = excluded.b_wins, "
            "updated_at = excluded.updated_at",
            (str(group_id or ""), game, lo, hi,
             a_name or cur["a_name"], b_name or cur["b_name"],
             a_wins, b_wins, time.time()))
    except Exception:  # noqa: BLE001
        pass


def _record_rating(db: Any, game: str, state: dict[str, Any],
                   players: list, winner: Any,
                   lines: list[str]) -> None:
    if not state.get("ladder"):
        return
    humans = [p for p in players if not getattr(p, "is_ai", False)]
    if winner is None:
        return
    if len(humans) >= 2 and not getattr(winner, "is_ai", False):
        loser = next((p for p in humans if p.key != winner.key), None)
        if loser is None:
            return
        pairs = ((winner, 16, True), (loser, -8, False))
    elif len(humans) == 1:
        # solo ladder games (quiz duel): the human's rating is
        # against the house — a win is +16, a loss is −8.
        solo = humans[0]
        if getattr(winner, "is_ai", False):
            pairs = ((solo, -8, False),)
        else:
            pairs = ((solo, 16, True),)
    else:
        return
    try:
        for p, delta, won in pairs:
            cur = duel_rating(db, p.key, game)
            rating = max(0, cur["rating"] + delta)
            db.execute(
                "INSERT INTO game_ratings "
                "(player_key, game, rating, wins, losses, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT (player_key, game) DO UPDATE SET "
                "rating = excluded.rating, wins = excluded.wins, "
                "losses = excluded.losses, "
                "updated_at = excluded.updated_at",
                (str(p.key), game, rating,
                 cur["wins"] + (1 if won else 0),
                 cur["losses"] + (0 if won else 1), time.time()))
        solo = humans[0] if len(humans) == 1 else winner
        w = duel_rating(db, solo.key, game)
        lines.append(f"📈 {solo.name}'s {game} rating: {w['rating']} "
                     f"({w['wins']}W–{w['losses']}L).")
    except Exception:  # noqa: BLE001
        pass


def _record_boss_week(db: Any, group_id: str, game: str,
                      state: dict[str, Any], won: bool | None,
                      lines: list[str]) -> None:
    mark = state.get("raid_boss_week") or state.get("weekly_boss_kill")
    if not mark or won is not True:
        return
    week = str(mark.get("week") or weekly_boss()["week"])
    boss = str(mark.get("boss") or "")
    if not boss:
        return
    try:
        db.execute(
            "INSERT INTO game_boss_weeks "
            "(group_id, week, game, boss, kills, updated_at) "
            "VALUES (?, ?, ?, ?, 1, ?) "
            "ON CONFLICT (group_id, week, game) DO UPDATE SET "
            "kills = game_boss_weeks.kills + 1, "
            "updated_at = excluded.updated_at",
            (str(group_id or ""), week, game, boss, time.time()))
    except Exception:  # noqa: BLE001
        return
    kills = weekly_boss_kills(db, group_id, week, game)
    lines.append(f"🐲 {boss} felled this week — {kills} kill"
                 f"{'s' if kills != 1 else ''} in this group.")


def _record_submissions(db: Any, group_id: str,
                        state: dict[str, Any], lines: list[str]) -> None:
    subs = state.get("submitted") or []
    if not isinstance(subs, list):
        return
    for sub in subs:
        if not isinstance(sub, dict):
            continue
        kind = str(sub.get("kind") or "")
        payload = sub.get("payload") or {}
        if not kind or not isinstance(payload, dict):
            continue
        if save_submission(db, kind, group_id,
                           str(sub.get("author_key") or ""),
                           str(sub.get("author_name") or ""), payload):
            lines.append(
                f"📝 {sub.get('author_name') or 'a player'}'s {kind} "
                "is now in the group's pool — it'll come up in a "
                "future game.")


def _record_pledges(db: Any, group_id: str, state: dict[str, Any],
                    lines: list[str]) -> None:
    pledges = state.get("pledges") or []
    if not isinstance(pledges, list):
        return
    try:
        from .game_quests import season_id_for
        season = season_id_for()
    except Exception:  # noqa: BLE001
        season = ""
    for pl in pledges:
        if not isinstance(pl, dict):
            continue
        text = str(pl.get("pledge") or "").strip()
        if not text:
            continue
        try:
            db.execute(
                "INSERT INTO game_pledges "
                "(group_id, mayor_key, mayor_name, pledge, season_id, "
                "done, created_at) VALUES (?, ?, ?, ?, ?, 0, ?)",
                (str(group_id or ""), str(pl.get("mayor_key") or ""),
                 str(pl.get("mayor_name") or ""), text, season,
                 time.time()))
            lines.append(
                f"📜 the mayor's pledge stands as a group quest: "
                f"“{text}” — mark it done with /game pledge done.")
        except Exception:  # noqa: BLE001
            pass


def _record_offices(db: Any, group_id: str, state: dict[str, Any],
                    lines: list[str]) -> None:
    """Persist a finished political game's office holders — the
    sheriff / treasurer / mayor the table just elected stand as the
    group's office holders until the next political game."""
    offices = state.get("offices") or []
    if not isinstance(offices, list):
        return
    try:
        from .game_quests import season_id_for
        season = season_id_for()
    except Exception:  # noqa: BLE001
        season = ""
    for rec in offices:
        if not isinstance(rec, dict):
            continue
        office = str(rec.get("office") or "").strip()
        holder = str(rec.get("holder_name") or "").strip()
        if not office or not holder:
            continue
        try:
            db.execute(
                "INSERT INTO political_offices "
                "(group_id, office, holder_key, holder_name, season_id, "
                "created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (str(group_id or ""), office,
                 str(rec.get("holder_key") or ""), holder, season,
                 time.time()))
        except Exception:  # noqa: BLE001
            pass


def record_deepening_finish(db: Any, store: Any, room: Any,
                            game_name: str, winner: Any) -> list[str]:
    """Fold one finished game into the slice-15 persistence.

    Reads only ``room.state`` markers the games set; never raises.
    Returns the lines for the finish message (may be empty).
    """
    lines: list[str] = []
    try:
        if db is None or room is None:
            return []
        ensure_deepening_tables(db)
        state = dict(getattr(room, "state", None) or {})
        group_id = str(getattr(room, "chat_key", "") or "")
        game = str(game_name or "")
        players = list(getattr(room, "players", None) or [])
        humans = [p for p in players if not getattr(p, "is_ai", False)]
        for p in humans:
            # won-ness is derived by the caller through finish_won;
            # the hook only knows the room winner, so a daily solve
            # counts for the winner (solo games) or every human in a
            # co-op "all" win.
            won_p = None
            if winner == "all":
                won_p = True
            elif winner is not None and not isinstance(winner, str):
                won_p = getattr(winner, "key", None) == getattr(
                    p, "key", None)
            _record_daily_streak(db, group_id, game, p, won_p, state,
                                 lines)
        _record_belt(db, group_id, state, winner, lines)
        _record_reign(db, group_id, state, winner, lines)
        _record_champion(db, group_id, state, winner, lines)
        _record_liar(db, group_id, state, lines)
        _record_jackpot(db, store, group_id, game, state, winner, lines)
        _record_rivalry(db, group_id, game, state, winner)
        _record_rating(db, game, state, players, winner, lines)
        # a boss kill counts only on a real win: co-op "all", or a
        # human winner — never on a wipe (raid names the boss as
        # winner then) or a draw.
        boss_won = winner == "all" or (
            winner is not None and not isinstance(winner, str)
            and not getattr(winner, "is_ai", False))
        _record_boss_week(db, group_id, game, state, boss_won, lines)
        _record_submissions(db, group_id, state, lines)
        _record_pledges(db, group_id, state, lines)
        _record_offices(db, group_id, state, lines)
        _record_clicker(db, group_id, game, state, players)
        return lines
    except Exception:  # noqa: BLE001 - deepenings never sink a finish
        return lines
