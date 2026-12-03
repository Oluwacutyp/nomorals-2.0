"""Arena boss fights fire every 10th bout.

The boss roll in ``BattleArenaGame._spawn_enemy`` fires when
``_arena_bouts % 10 == 0``, but the counter lived only in room state
— and a room ends after one bout, so it was always 1 at spawn and
the boss never fired in live play. The engine now seeds the room
counter from the durable ledger (``per_game["arena"]["played"]``)
at setup, so a rematch chain reaches bout 10 and the boss spawns.
"""

from __future__ import annotations

import unittest

from nomorals.games.engine import GameEngine
from nomorals.games.players import Player
from nomorals.storage.db import Database

ADA = Player.from_sender("telegram", "111", "Ada")
BOB = Player.from_sender("telegram", "222", "Bob")


def make_engine():
    db = Database(":memory:")
    db.migrate()
    engine = GameEngine(
        type("Ctx", (), {"db": db})(),
        send=lambda chat, text: None,
        suggest=lambda prompt: "The gate groans open.")
    return engine, db


def play_bout(engine, chat_key, player, max_moves=300):
    """Play one bout with real moves; return its setup-time state."""
    room, _ = engine.start(chat_key, "arena", player, kind="dm")
    snap = dict(room.state)
    moves = 0
    while engine.live(chat_key) is not None:
        engine.move(chat_key, "attack", player, kind="dm")
        moves += 1
        if moves > max_moves:
            raise AssertionError(
                f"bout did not finish within {max_moves} moves")
    return snap


class ArenaBossCounterTests(unittest.TestCase):
    def test_tenth_bout_spawns_a_boss(self):
        engine, _ = make_engine()
        try:
            for n in range(1, 10):
                snap = play_bout(engine, "test:boss-10", ADA)
                self.assertEqual(
                    int(snap.get("_arena_bouts", -1)), n,
                    f"bout {n} should seed _arena_bouts={n}")
                self.assertFalse(
                    snap.get("house_is_boss"),
                    f"bout {n} must not be a boss")
            snap = play_bout(engine, "test:boss-10", ADA)
            self.assertEqual(int(snap.get("_arena_bouts", -1)), 10)
            self.assertTrue(
                snap.get("house_is_boss"),
                "bout 10 must spawn a boss")
        finally:
            engine.shutdown()

    def test_counter_is_per_player(self):
        engine, _ = make_engine()
        try:
            for _ in range(9):
                play_bout(engine, "test:boss-ada", ADA)
            snap_bob = play_bout(engine, "test:boss-bob", BOB)
            self.assertEqual(int(snap_bob.get("_arena_bouts", -1)), 1)
            self.assertFalse(snap_bob.get("house_is_boss"))
            snap_ada = play_bout(engine, "test:boss-ada", ADA)
            self.assertEqual(int(snap_ada.get("_arena_bouts", -1)), 10)
            self.assertTrue(snap_ada.get("house_is_boss"))
        finally:
            engine.shutdown()
