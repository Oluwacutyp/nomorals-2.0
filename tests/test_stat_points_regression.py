"""Stat-points regression (wave-14K): Stephanie's live bug.

Root cause: slice 190 (merge e0222db3) made a failed XP write
inside the atomic settle abort the whole finish, so the level-up
fanfare and its stat points never fired in the reply; the recovery
sweep then settled silently (its messages were discarded) — level
up, no points shown. The fix gives each settle XP award a durable
exactly-once ledger identity (``game_xp_awards``), restores the
CR-1 deferred-award level-up, makes recovery announce, and adds an
owed-points backfill with an owner-visible ledger.

Covers: level-up grants points, multi-level jump grants all,
deferred XP still grants + applies exactly once, backfill
exactly-once/idempotent, never claw back, recovery announces.
"""
from __future__ import annotations

import unittest

from nomorals.games.ai import GameMind
from nomorals.games.engine import GameEngine
from nomorals.games.players import Player
from nomorals.games.progression import (
    apply_pending_xp_award,
    award_xp,
    level_for_xp,
    pending_xp_awards,
    xp_for_level,
)
from nomorals.games.stats import (
    POINTS_PER_LEVEL,
    StatStore,
    backfill_owed_stat_points,
    describe_point_ledger,
)
from nomorals.social.chat.design import header as styled_header
from nomorals.storage.db import Database

ADA = Player.from_sender("telegram", "456", "Ada")


class Ctx:
    def __init__(self, db: Database) -> None:
        self.db = db


class StatPointsRegressionTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.db.migrate()
        self.sent: list[str] = []
        self.engine = GameEngine(
            Ctx(self.db),
            send=lambda chat, text: self.sent.append(text))

    def tearDown(self):
        self.engine.shutdown()

    def _set_xp(self, xp: int) -> None:
        prof = self.engine.store.get(ADA.key)
        prof.xp = xp
        self.engine.store._upsert(prof)

    def _stats(self) -> StatStore:
        return StatStore(self.db)

    def _win_arena(self, chat_key: str) -> str:
        room, _ = self.engine.start(chat_key, "arena", ADA)
        room.state["house"]["hp"] = 1
        game = self.engine.games["arena"]
        game.on_move(room, ADA, "attack", GameMind(seed=1))
        return "\n".join(self.engine._finish(room))

    # ── the award path itself ─────────────────────────────────────
    def test_level_up_grants_points(self):
        self._stats().set_levelup_pref(ADA.key, mode="manual")
        self._set_xp(xp_for_level(2) - 1)
        text = self._win_arena("t:sp1")
        self.assertIn(styled_header("LEVEL UP"), text)
        self.assertIn("attribute points", text)
        level = level_for_xp(self.engine.store.get(ADA.key).xp)
        stats = self._stats().get(ADA.key)
        self.assertEqual(stats.level_applied, level)
        self.assertEqual(stats.unspent,
                         (level - 1) * POINTS_PER_LEVEL)
        ledger = self._stats().point_ledger(ADA.key)
        self.assertTrue(any(r["kind"] == "level_up"
                            for r in ledger), ledger)

    def test_multi_level_jump_grants_all_points(self):
        self._stats().set_levelup_pref(ADA.key, mode="manual")
        self._set_xp(0)
        new_level, gained = award_xp(
            self.engine.store, ADA, xp_for_level(6),
            reason="test:jump", award_key="test:jump:ada")
        self.assertEqual(new_level, 6)
        self.assertEqual(gained, [2, 3, 4, 5, 6])
        pts, spent, stats = self._stats().grant_and_auto_spend(
            ADA.key, new_level)
        self.assertEqual(pts, 5 * POINTS_PER_LEVEL)
        self.assertEqual(spent, {})  # manual: all stay unspent
        self.assertEqual(stats.unspent, 5 * POINTS_PER_LEVEL)
        # rerun grants nothing twice
        pts2, _spent2, stats2 = self._stats().grant_and_auto_spend(
            ADA.key, new_level)
        self.assertEqual(pts2, 0)
        self.assertEqual(stats2.unspent, 5 * POINTS_PER_LEVEL)

    # ── the regression: deferred XP must not eat the level-up ────
    def test_deferred_xp_grants_points_and_applies_exactly_once(self):
        self._stats().set_levelup_pref(ADA.key, mode="manual")
        self._set_xp(xp_for_level(2) - 1)
        pre_xp = self.engine.store.get(ADA.key).xp
        store = self.engine.store
        orig = store._add_xp_once
        store._add_xp_once = lambda *a, **k: False
        try:
            text = self._win_arena("t:sp2")
            # level-up + points fire in THIS reply (CR-1 restored)
            self.assertIn(styled_header("LEVEL UP"), text)
            self.assertIn("attribute points", text)
            stats = self._stats().get(ADA.key)
            self.assertGreater(stats.unspent, 0)
            # XP itself is pending in the ledger, not lost, not
            # applied. Asserted while the write seam is still
            # held down: the background retry thread applies the
            # award the moment the seam recovers (that is its
            # job), so restoring first races the pending state.
            self.assertEqual(self.engine.store.get(ADA.key).xp, pre_xp)
            pending = pending_xp_awards(self.db, ADA.key)
            self.assertEqual(len(pending), 1, pending)
            amount = int(pending[0]["amount"])
            self.assertGreater(amount, 0)
        finally:
            store._add_xp_once = orig
        # applying lands it exactly once — second apply is a no-op
        self.assertTrue(apply_pending_xp_award(
            store, pending[0]["award_key"]))
        self.assertEqual(self.engine.store.get(ADA.key).xp,
                         pre_xp + amount)
        self.assertTrue(apply_pending_xp_award(
            store, pending[0]["award_key"]))
        self.assertEqual(self.engine.store.get(ADA.key).xp,
                         pre_xp + amount)
        self.assertEqual(pending_xp_awards(self.db, ADA.key), [])

    def test_duplicate_award_key_never_double_awards(self):
        self._set_xp(0)
        first = award_xp(self.engine.store, ADA, xp_for_level(3),
                         reason="test:dup", award_key="test:dup:ada")
        xp_after_first = self.engine.store.get(ADA.key).xp
        second = award_xp(self.engine.store, ADA, xp_for_level(3),
                          reason="test:dup", award_key="test:dup:ada")
        self.assertEqual(first, second)
        self.assertEqual(self.engine.store.get(ADA.key).xp,
                         xp_after_first)

    def test_recovery_sweep_announces_recovered_level_up(self):
        self._stats().set_levelup_pref(ADA.key, mode="manual")
        self._set_xp(xp_for_level(2) - 1)
        room, _ = self.engine.start("t:sp3", "arena", ADA)
        room.state["house"]["hp"] = 1
        game = self.engine.games["arena"]
        game.on_move(room, ADA, "attack", GameMind(seed=1))
        # as after an aborted settle: room active, abort flag set
        room._settle_aborted = True
        self.sent.clear()
        self.engine._sweep_count = 4  # next sweep runs recovery
        self.engine._maybe_recover_settlements()
        joined = "\n".join(self.sent)
        self.assertIn("attribute points", joined)
        self.assertGreater(self._stats().get(ADA.key).unspent, 0)

    # ── owed-points backfill ──────────────────────────────────────
    def test_backfill_grants_owed_exactly_once(self):
        self._stats().set_levelup_pref(ADA.key, mode="manual")
        # level 5 reached while the award path was broken:
        # level_applied never moved past 1
        self._set_xp(xp_for_level(5))
        summary = backfill_owed_stat_points(self.db,
                                            source="test-backfill")
        self.assertEqual(summary["points_granted"],
                         4 * POINTS_PER_LEVEL)
        stats = self._stats().get(ADA.key)
        self.assertEqual(stats.level_applied, 5)
        self.assertEqual(stats.unspent, 4 * POINTS_PER_LEVEL)
        ledger_before = self._stats().point_ledger(ADA.key)
        self.assertTrue(any(
            r["kind"] == "backfill" and r["status"] == "applied"
            and r["points"] == 4 * POINTS_PER_LEVEL
            for r in ledger_before), ledger_before)
        self.assertIn("backfill", describe_point_ledger(
            self.db, ADA.key))
        # idempotent rerun: no points, no new ledger rows
        summary2 = backfill_owed_stat_points(self.db,
                                             source="test-backfill")
        self.assertEqual(summary2["points_granted"], 0)
        self.assertEqual(self._stats().get(ADA.key).unspent,
                         4 * POINTS_PER_LEVEL)
        self.assertEqual(self._stats().point_ledger(ADA.key),
                         ledger_before)

    def test_backfill_never_claws_back(self):
        self._stats().set_levelup_pref(ADA.key, mode="manual")
        self._stats().grant_level_points(ADA.key, 5)  # owner-ahead
        before = self._stats().get(ADA.key)
        self._set_xp(xp_for_level(2))  # persisted level now lower
        res = self._stats().reconcile_owed_points(ADA.key, 2)
        self.assertEqual(res["granted_points"], 0)
        self.assertEqual(res["ahead_levels"], 3)
        after = self._stats().get(ADA.key)
        self.assertEqual(after.unspent, before.unspent)
        self.assertEqual(after.level_applied, 5)

    def test_backfill_applies_pending_xp_first(self):
        self._stats().set_levelup_pref(ADA.key, mode="manual")
        self._set_xp(xp_for_level(2) - 1)
        store = self.engine.store
        orig = store._add_xp_once
        store._add_xp_once = lambda *a, **k: False
        try:
            award_xp(store, ADA, 100, reason="test:pending",
                     award_key="test:pending:ada")
        finally:
            store._add_xp_once = orig
        self.assertEqual(len(pending_xp_awards(self.db, ADA.key)), 1)
        summary = backfill_owed_stat_points(self.db)
        self.assertEqual(summary["xp_awards_applied"], 1)
        level = level_for_xp(self.engine.store.get(ADA.key).xp)
        self.assertGreaterEqual(level, 2)
        self.assertEqual(self._stats().get(ADA.key).level_applied,
                         level)


if __name__ == "__main__":
    unittest.main()
