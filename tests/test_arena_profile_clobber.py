"""Arena profile clobber (owner-reported 2026-12-04): an arena move hit
a StorageError (writer lock held by an idle transaction on thread
``partner-chat_0``) and afterwards the owner's profile was reset to
level 1 with coins and fight history gone, while bought skills and
stats survived.

Covers:
- ``PlayerStore.record_outcome`` must never persist a freshly
  fabricated profile over an existing row: when the profile read
  fails behind a held writer, the outcome is rebased onto the real
  row (delta replay) instead of landing a fresh snapshot that zeroes
  coins / XP / wins / fight history.
- A profile read failure is LOUD (``record_failure``), never a
  debug-log swallow.
- A finishing move survives an idle holder (prompt reap of the
  provably-idle transaction) instead of raising StorageError out of
  ``engine.move``, and the game session stays alive: the room is
  never stranded ``finished``-in-memory (a state ``move()`` answers
  with ``[]`` for, which is the "okay. i'm here." fall-through the
  owner saw on the next combo).
"""
from __future__ import annotations

import json
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from nomorals.games.engine import GameEngine
from nomorals.games.players import Player, PlayerStore
from nomorals.games.progression import xp_for_level
from nomorals.storage.db import Database

OWNER = Player.from_sender("telegram", "5478650254", "Peacethefirst")
KEY = "telegram:5478650254"
ARENA_KEY = "test:arena-clobber"

# The owner's pre-clobber shape (probe seed): level 27, Grandmaster,
# 5,080 arena points. Values are the seeded row's, not his live ones.
SEED = {
    "coins": 5000,
    "xp": xp_for_level(27),
    "wins": 40,
    "losses": 12,
    "games_played": 52,
    "per_game": {"arena": {"played": 52, "wins": 40, "points": 5080,
                            "best": 300}},
}


def seed_profile(db: Database) -> None:
    db.execute(
        "INSERT INTO game_players (player_key, platform, display, "
        "username, deleted_at, coins, points, wins, losses, draws, "
        "streak, best_streak, games_played, xp, per_game, items, "
        "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
        "?, ?, ?, ?, ?, ?, ?, ?)",
        (KEY, "telegram", "Peacethefirst", "Peacethefirst", 0.0,
         SEED["coins"], 5080, SEED["wins"], SEED["losses"], 0, 0, 0,
         SEED["games_played"], SEED["xp"], json.dumps(SEED["per_game"]),
         json.dumps({}), time.time(), time.time()),
    )
    db.execute(
        "INSERT INTO game_skills (id, player_key, slug, learned_at) "
        "VALUES (?, ?, ?, ?)",
        ("seed-dragon-punch", KEY, "dragon_punch", time.time()),
    )


def read_profile_row(db: Database) -> dict:
    return db.query_one(
        "SELECT coins, xp, wins, losses, games_played, per_game "
        "FROM game_players WHERE player_key = ?", (KEY,))


def make_engine(db: Database):
    sent: list[str] = []
    engine = GameEngine(
        SimpleNamespace(db=db),
        send=lambda chat, text: sent.append((chat, text)))
    return engine, sent


class _Holder(threading.Thread):
    """Hold an idle (or busy) writer transaction on a named thread,
    the live shape: thread ``partner-chat_0`` holding the writer
    while the game waits behind it."""

    def __init__(self, db: Database, *, active: bool,
                 release: threading.Event) -> None:
        super().__init__(daemon=True, name="partner-chat_0")
        self._db = db
        self._active = active
        self._release = release
        self.error: str | None = None

    def run(self) -> None:  # noqa: D102
        try:
            with self._db.transaction():
                while not self._release.wait(0.3):
                    if self._active:
                        # A statement in flight every ~0.3s: the
                        # transaction is never idle, so the reaper's
                        # idle trigger must never fire for it.
                        self._db.execute("SELECT 1")
        except Exception as exc:  # noqa: BLE001 - recorded, not raised
            self.error = f"{type(exc).__name__}: {exc}"


class ProfileClobberTests(unittest.TestCase):
    def test_record_outcome_never_clobbers_on_read_failure(self):
        db = Database(":memory:")
        db.migrate()
        try:
            seed_profile(db)
            store = PlayerStore(db)
            release = threading.Event()
            holder = _Holder(db, active=True, release=release)
            holder.start()
            time.sleep(0.5)  # holder's transaction is open + busy
            with mock.patch(
                    "nomorals.games.players.record_failure") as failures:
                # The settle runs under the engine's 0.5s write bound
                # (_finish's wrapper): the same bound applies here, or
                # each routed call in get()'s merge burns the 30s
                # default behind the holder and the test takes minutes.
                with db.write_timeout(0.5):
                    store.record_outcome(
                        OWNER, won=True, game="arena", points=305,
                        coins=340, score=51)
                read_failures = [
                    c for c in failures.call_args_list
                    if c.args and c.args[0] == "players.get_read"
                ]
            release.set()
            holder.join(timeout=10)
            # The background retry has a 1s cadence: give it time to
            # land the rebased delta after the holder releases.
            time.sleep(3.0)
            row = read_profile_row(db)
            self.assertEqual(row["coins"], SEED["coins"] + 340)
            self.assertEqual(row["xp"], SEED["xp"])
            self.assertEqual(row["wins"], SEED["wins"] + 1)
            self.assertEqual(row["losses"], SEED["losses"])
            self.assertEqual(row["games_played"], SEED["games_played"] + 1)
            per_game = json.loads(row["per_game"])
            self.assertEqual(per_game["arena"]["played"],
                             SEED["games_played"] + 1)
            self.assertEqual(per_game["arena"]["wins"], SEED["wins"] + 1)
            self.assertEqual(per_game["arena"]["points"], 5080 + 305)
            # Bought skills survive the settle (separate table).
            skill = db.query_one(
                "SELECT 1 FROM game_skills WHERE player_key = ? "
                "AND slug = ?", (KEY, "dragon_punch"))
            self.assertIsNotNone(skill)
            # The read failure was LOUD, not a debug-log swallow.
            self.assertTrue(read_failures,
                            "players.get_read was never recorded")
        finally:
            db.close()

    def test_finishing_move_survives_idle_holder_and_session_lives(self):
        db = Database(":memory:")
        db.migrate()
        engine = None
        try:
            seed_profile(db)
            engine, _sent = make_engine(db)
            # Pre-warm the settlement ledger so the finishing move's
            # pre-settle read runs against the live table (the store
            # is cached on the engine; without the warm-up the ledger
            # reads as unavailable and the wedged read never happens).
            store = engine._settlement_store()
            deadline = time.monotonic() + 2.0
            while not store.available and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertTrue(store.available,
                            "settlement ledger never became available")
            room, _ = engine.start(ARENA_KEY, "arena", OWNER, kind="dm")
            self.assertIsNotNone(room)
            room.state["house"]["hp"] = 1  # next attack ends the fight
            release = threading.Event()
            holder = _Holder(db, active=False, release=release)
            holder.start()
            # Idle past the waiter-aware reap threshold before moving.
            time.sleep(1.5)
            try:
                msgs = engine.move(ARENA_KEY, "attack", OWNER, kind="dm")
            finally:
                release.set()
                holder.join(timeout=10)
            self.assertIsInstance(msgs, list)
            # Never stranded finished-in-memory: the room is either
            # settled and popped, or still active (sweep-recoverable).
            stranded = engine._rooms.get(ARENA_KEY)
            self.assertTrue(
                stranded is None or stranded.status == "active",
                f"room stranded with status "
                f"{getattr(stranded, 'status', None)}")
            time.sleep(3.0)
            row = read_profile_row(db)
            self.assertGreaterEqual(row["coins"], SEED["coins"])
            self.assertGreaterEqual(row["xp"], SEED["xp"])
            self.assertGreaterEqual(row["wins"], SEED["wins"])
            self.assertGreaterEqual(row["games_played"],
                                    SEED["games_played"])
            per_game = json.loads(row["per_game"])
            self.assertGreaterEqual(per_game["arena"]["played"],
                                    SEED["games_played"])
            # The session stays alive: a new fight starts on the key.
            room2, _ = engine.start(ARENA_KEY, "arena", OWNER, kind="dm")
            self.assertIsNotNone(room2)
            self.assertEqual(room2.status, "active")
        finally:
            if engine is not None:
                engine.shutdown()
            db.close()


if __name__ == "__main__":
    unittest.main()
