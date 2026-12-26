"""Arena level-up fix tests (CR-1, CR-2, H-18, H-19, H-31, M-1..M-5).

Covers the 2026-12-09 arena level-up repair:
- a level-up survives a deferred ``add_xp`` (CR-1) and grants points
  from the persisted level, loudly on failure;
- level-up points follow the player's level-up mode — auto-spend
  (balanced / last-used / chosen attribute), manual, or prompt — and
  are surfaced in every mode (CR-2/P2);
- settlement receipts carry XP and a replay recovers it (H-18);
- gear shatter / equip refold keeps skill + stat bonuses (H-19);
- potion heals to max HP, not 50 (H-31);
- ``describe_level_up`` reports the per-level delta (M-1);
- the legacy merge re-derives unspent by level range (M-3);
- a stale absolute-snapshot retry never overwrites a later settle
  (M-4);
- XP is uncapped — multi-level jumps allowed — and the balance lives
  in stronger foes, with concurrent finishes announcing each level
  once (M-5).
"""
from __future__ import annotations

import os
import re
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace

from nomorals.agents.partner.runtime_games import RuntimeGamesMixin
from nomorals.games.ai import GameMind
from nomorals.games.engine import GameEngine
from nomorals.games.players import Player, PlayerStore, render_full_profile
from nomorals.games.progression import (
    award_xp,
    describe_level_up,
    level_for_xp,
    level_stat_bonus,
    xp_for_level,
)
from nomorals.games.stats import (
    LEVELUP_ALLOCS,
    STAT_NAMES,
    StatStore,
)
from nomorals.social.chat.design import header as styled_header
from nomorals.social.chat.design import number as styled_number
from nomorals.social.chat.tgbot_buttons import (
    ActionableMessage,
    buttons_for_text,
)
from nomorals.storage.db import Database


class Ctx:
    def __init__(self, db: Database) -> None:
        self.db = db


def make_engine():
    db = Database(":memory:")
    db.migrate()
    sent: list[str] = []
    engine = GameEngine(Ctx(db), send=lambda chat, text: sent.append(text))
    return engine, db, sent


ADA = Player.from_sender("telegram", "456", "Ada")


class ArenaLevelUpFixTests(unittest.TestCase):
    def setUp(self):
        self.engine, self.db, self.sent = make_engine()

    def tearDown(self):
        self.engine.shutdown()

    # ── helpers ────────────────────────────────────────────────────
    def _set_xp(self, xp: int) -> None:
        prof = self.engine.store.get(ADA.key)
        prof.xp = xp
        self.engine.store._upsert(prof)

    def _stats(self) -> StatStore:
        return StatStore(self.db)

    def _win_arena(self, chat_key: str) -> tuple[object, str]:
        room, _ = self.engine.start(chat_key, "arena", ADA)
        room.state["house"]["hp"] = 1
        game = self.engine.games["arena"]
        game.on_move(room, ADA, "attack", GameMind(seed=1))
        msgs = self.engine._finish(room)
        return room, "\n".join(msgs)

    def _xp_amount_in(self, text: str) -> int:
        m = re.search(r"\+(\d+) XP", text)
        return int(m.group(1)) if m else 0

    # ── CR-1 / CR-2: finish crossing a level ───────────────────────
    def test_finish_crossing_level_grants_and_autospends(self):
        self._set_xp(xp_for_level(2) - 1)  # one XP from level 2
        _room, text = self._win_arena("t:fix1")
        self.assertIn(styled_header("LEVEL UP"), text)
        self.assertIn("attribute points", text)
        self.assertIn("Auto-spent", text)
        final_xp = self.engine.store.get(ADA.key).xp
        final_level = level_for_xp(final_xp)
        self.assertGreaterEqual(final_level, 2)
        stats = self._stats().get(ADA.key)
        self.assertEqual(stats.level_applied, final_level)
        points = (final_level - 1) * 3
        self.assertEqual(stats.unspent, 0)  # default: auto/balanced
        self.assertEqual(stats.strength, (points + 1) // 2)
        self.assertEqual(stats.stamina, points // 2)

    def test_spent_points_reflected_in_next_battle(self):
        self._set_xp(xp_for_level(2) - 1)
        self._win_arena("t:fix2")
        final_level = level_for_xp(self.engine.store.get(ADA.key).xp)
        stats = self._stats().get(ADA.key)
        bonus = level_stat_bonus(final_level)
        room, _ = self.engine.start("t:fix2b", "arena", ADA)
        try:
            y = room.state["you"]
            self.assertEqual(y["atk"], 10 + bonus["atk"] + stats.strength)
            self.assertEqual(
                y["max_hp"],
                50 + bonus["max_hp"] + stats.stamina * 6)
            self.assertEqual(y["hp"], y["max_hp"])
        finally:
            self.engine.quit("t:fix2b")

    def test_deferred_add_xp_recovers_level_up(self):
        # CR-1: the writer is held, so add_xp defers (returns None)
        # and the XP does not land during the finish — the level-up
        # event must still fire, from the expected total.
        self._set_xp(xp_for_level(2) - 1)
        pre_xp = self.engine.store.get(ADA.key).xp
        store = self.engine.store
        orig = store._add_xp_once
        store._add_xp_once = lambda *a, **k: False
        try:
            _room, text = self._win_arena("t:fix3")
            self.assertIn(styled_header("LEVEL UP"), text)
            self.assertIn("Auto-spent", text)
            # the XP itself has not landed yet (deferred)
            self.assertEqual(self.engine.store.get(ADA.key).xp, pre_xp)
            amount = self._xp_amount_in(text)
            self.assertGreater(amount, 0)
            expected_level = level_for_xp(pre_xp + amount)
            stats = self._stats().get(ADA.key)
            self.assertEqual(stats.level_applied, expected_level)
            points = (expected_level - 1) * 3
            self.assertEqual(stats.strength + stats.stamina, points)
            self.assertEqual(stats.unspent, 0)
        finally:
            store._add_xp_once = orig

    # ── CR-2/P2: every level-up mode ───────────────────────────────
    def test_manual_mode_leaves_unspent_and_surfaces_it(self):
        self._stats().set_levelup_pref(ADA.key, mode="manual")
        self._set_xp(xp_for_level(2) - 1)
        _room, text = self._win_arena("t:fix4")
        final_level = level_for_xp(self.engine.store.get(ADA.key).xp)
        points = (final_level - 1) * 3
        stats = self._stats().get(ADA.key)
        self.assertEqual(stats.unspent, points)
        self.assertEqual(stats.strength, 0)
        self.assertEqual(stats.stamina, 0)
        self.assertIn("Unspent:", text)
        self.assertIn("/stats", text)
        # profile sheet surfaces the unspent balance too
        prof = self.engine.store.get(ADA.key)
        sheet = render_full_profile(prof, rpg_stats=stats)
        self.assertIn("Unspent points", sheet)
        self.assertIn(styled_number(points), sheet)

    def test_prompt_mode_prompts_to_choose(self):
        self._stats().set_levelup_pref(ADA.key, mode="prompt")
        self._set_xp(xp_for_level(2) - 1)
        _room, text = self._win_arena("t:fix5")
        final_level = level_for_xp(self.engine.store.get(ADA.key).xp)
        points = (final_level - 1) * 3
        stats = self._stats().get(ADA.key)
        self.assertEqual(stats.unspent, points)
        self.assertIn("Choose where they go", text)
        self.assertIn("/stats strength", text)

    def test_auto_alloc_last_used(self):
        # spend once by hand → last_used is stamina; the next
        # level-up's auto-spend puts everything there.
        store = self._stats()
        store.grant_level_points(ADA.key, 2)
        ok, _ = store.spend(ADA.key, "stamina", 3)
        self.assertTrue(ok)
        store.set_levelup_pref(ADA.key, mode="auto", alloc="last_used")
        self._set_xp(xp_for_level(3) - 1)
        self._win_arena("t:fix6")
        final_level = level_for_xp(self.engine.store.get(ADA.key).xp)
        new_points = (final_level - 2) * 3
        stats = store.get(ADA.key)
        self.assertEqual(stats.stamina, 3 + new_points)
        self.assertEqual(stats.strength, 0)
        self.assertEqual(stats.unspent, 0)

    def test_auto_alloc_chosen_attribute(self):
        self._stats().set_levelup_pref(
            ADA.key, mode="auto", alloc="mana")
        self._set_xp(xp_for_level(2) - 1)
        self._win_arena("t:fix7")
        final_level = level_for_xp(self.engine.store.get(ADA.key).xp)
        points = (final_level - 1) * 3
        stats = self._stats().get(ADA.key)
        self.assertEqual(stats.mana, points)
        self.assertEqual(stats.strength, 0)
        self.assertEqual(stats.stamina, 0)

    def test_levelup_pref_round_trip_and_validation(self):
        store = self._stats()
        self.assertEqual(store.get_levelup_pref(ADA.key)["mode"], "auto")
        self.assertEqual(store.get_levelup_pref(ADA.key)["alloc"],
                         "balanced")
        pref = store.set_levelup_pref(
            ADA.key, mode="manual", alloc="strength")
        self.assertEqual((pref["mode"], pref["alloc"]),
                         ("manual", "strength"))
        # invalid values are ignored, the current value stands
        pref = store.set_levelup_pref(ADA.key, mode="bogus",
                                      alloc="nope")
        self.assertEqual((pref["mode"], pref["alloc"]),
                         ("manual", "strength"))

    # ── H-19: refold on shatter / equip ────────────────────────────
    def _arena_with_stats(self, chat_key: str, strength: int = 5,
                          stamina: int = 2):
        room, _ = self.engine.start(chat_key, "arena", ADA)
        room.state["rpg_stats"][ADA.key] = {
            "strength": strength, "stamina": stamina, "mana": 0,
            "intelligence": 0, "unspent": 0, "level_applied": 2}
        return room

    def test_gear_shatter_keeps_stat_bonuses(self):
        room = self._arena_with_stats("t:fix8")
        game = self.engine.games["arena"]
        try:
            room.state["loadout"][ADA.key] = {"weapon": {
                "id": "w1", "slug": "test_blade", "name": "Test Blade",
                "slot": "weapon", "atk": 5, "def": 0, "durability": 1,
                "max_durability": 1, "set": None, "unbreakable": False}}
            game._refold_fighter(room)
            self.assertEqual(room.state["you"]["atk"], 10 + 5 + 5)
            room.state["you"]["hp"] = 40
            game._record_wear(room, ADA.key, "w1", 1)
            notes = game._break_check(room, ADA.key)
            # the shatter note is styled (italic serif), so the
            # plain word never appears — the piece leaving the
            # loadout is the assertion, plus the 💥 marker.
            self.assertNotIn("weapon", room.state["loadout"][ADA.key])
            self.assertTrue(any("💥" in n for n in notes))
            y = room.state["you"]
            # weapon gone, strength (+5 atk) and stamina HP kept,
            # current HP preserved through the refold
            self.assertEqual(y["atk"], 10 + 5)
            self.assertEqual(y["max_hp"], 50 + 2 * 6)
            self.assertEqual(y["hp"], 40)
        finally:
            self.engine.quit("t:fix8")

    def test_equip_keeps_stat_bonuses(self):
        room = self._arena_with_stats("t:fix9")
        game = self.engine.games["arena"]
        try:
            room.state["gear_closet"][ADA.key] = [{
                "id": "w2", "slug": "test_blade", "name": "Test Blade",
                "slot": "weapon", "atk": 7, "def": 0, "durability": 5,
                "max_durability": 5, "set": None, "unbreakable": False}]
            room.state["you"]["hp"] = 40
            msg = game._equip(room, ADA, "test_blade")
            self.assertIn("equipped", msg)
            y = room.state["you"]
            self.assertEqual(y["atk"], 10 + 7 + 5)
            self.assertEqual(y["hp"], 40)
        finally:
            self.engine.quit("t:fix9")

    # ── H-31: potion heals to max HP ───────────────────────────────
    def test_potion_heals_above_50_hp(self):
        self._set_xp(xp_for_level(4))  # flat bonus +12 max HP at L4
        room, _ = self.engine.start("t:fix10", "arena", ADA)
        game = self.engine.games["arena"]
        try:
            # the battle-start safety net auto-spends level 4's
            # points, so max HP is the flat bonus PLUS stamina HP —
            # the potion must heal to the real max, whatever it is.
            max_hp = int(room.state["you"]["max_hp"])
            self.assertGreater(max_hp, 50)
            before = max_hp - 7
            room.state["you"]["hp"] = before
            # the house answers after a potion, so make its reply
            # harmless (huge defense) — the assertion is that the
            # potion healed above the old 50 cap, not the exact
            # post-exchange HP.
            room.state["you"]["def"] = 1000
            game.on_move(room, ADA, "potion", GameMind(seed=1))
            self.assertEqual(room.state["you"]["potions"], 0)
            self.assertGreater(room.state["you"]["hp"], before)
            self.assertLessEqual(room.state["you"]["hp"], max_hp)
        finally:
            self.engine.quit("t:fix10")

    # ── H-18: settlement replay ────────────────────────────────────
    def test_settlement_replay_does_not_double_grant(self):
        self._set_xp(xp_for_level(2) - 1)
        room, text1 = self._win_arena("t:fix11")
        final_level = level_for_xp(self.engine.store.get(ADA.key).xp)
        stats_before = self._stats().get(ADA.key)
        self.assertIn(styled_header("LEVEL UP"), text1)
        # crash window: the room row never got its finished write,
        # so the finish runs again — receipts resolve it.
        room.status = "active"
        msgs2 = self.engine._finish(room)
        text2 = "\n".join(msgs2)
        self.assertNotIn(styled_header("LEVEL UP"), text2)
        stats_after = self._stats().get(ADA.key)
        self.assertEqual(stats_after.level_applied,
                         stats_before.level_applied)
        self.assertEqual(stats_after.strength, stats_before.strength)
        self.assertEqual(stats_after.stamina, stats_before.stamina)
        self.assertEqual(self.engine.store.get(ADA.key).xp,
                         xp_for_level(2) - 1 + self._xp_amount_in(text1))
        self.assertEqual(final_level,
                         level_for_xp(self.engine.store.get(ADA.key).xp))

    def test_settlement_replay_recovers_missing_xp(self):
        from nomorals.games.settlement import SettlementStore
        self._set_xp(xp_for_level(2) - 1)
        room, _ = self.engine.start("t:fix12", "arena", ADA)
        room.state["house"]["hp"] = 1
        game = self.engine.games["arena"]
        game.on_move(room, ADA, "attack", GameMind(seed=1))
        # a committed settle whose receipt says the XP never applied
        store = SettlementStore(self.db)
        store.begin(room.id, "arena", "t:fix12")
        store.mark_applied(room.id, {"players": {ADA.key: {
            "name": "Ada", "coins": 10, "why": "test", "points": 5,
            "score": 0, "won": True, "sink_done": False,
            "xp": 100, "xp_applied": False, "levels_gained": [2],
            "points_granted": 0}}})
        msgs = self.engine._finish(room)
        text = "\n".join(msgs)
        self.assertIn("Ada: +10", text)  # coin line re-issued verbatim
        self.assertIn(styled_header("LEVEL UP"), text)
        self.assertEqual(self.engine.store.get(ADA.key).xp,
                         xp_for_level(2) - 1 + 100)
        stats = self._stats().get(ADA.key)
        self.assertEqual(stats.level_applied, 2)
        self.assertEqual(stats.strength + stats.stamina, 3)

    def test_receipt_stores_xp_fields(self):
        from nomorals.games.settlement import SettlementStore
        self._set_xp(xp_for_level(2) - 1)
        room, text = self._win_arena("t:fix13")
        rec = SettlementStore(self.db).get(room.id)
        self.assertIsNotNone(rec)
        self.assertEqual(rec["status"], "applied")
        prec = (rec["receipts"].get("players") or {}).get(ADA.key) or {}
        self.assertEqual(prec.get("xp"), self._xp_amount_in(text))
        self.assertTrue(prec.get("xp_applied"))
        self.assertIn(2, prec.get("levels_gained") or [])
        self.assertGreater(prec.get("points_granted") or 0, 0)

    # ── M-1 / M-3 / M-4 ────────────────────────────────────────────
    def test_describe_level_up_delta(self):
        msg = describe_level_up(5)
        self.assertIn(f"+{styled_number(4)} max HP", msg)
        self.assertIn(f"+{styled_number(1)} atk", msg)
        self.assertIn("this level", msg)

    def test_legacy_merge_rederives_unspent_by_level(self):
        store = PlayerStore(self.db)
        id_key = "telegram:999"
        legacy_key = "telegram:Ada"
        for key in (id_key, legacy_key):
            store.get(key, name="Ada", platform="telegram")
        # game_attributes is created lazily by StatStore — ensure it
        # before seeding rows directly.
        self._stats()._ensure()
        # id row: level 5 applied, 12 points spent, none unspent.
        # legacy row: level 2 applied, 3 unspent — those 3 are for
        # levels the id row already covered. Old max() merge kept
        # unspent=3; the level-range merge re-derives 12-12=0.
        self.db.execute(
            "INSERT INTO game_attributes (id, player_key, strength, "
            "stamina, mana, intelligence, unspent, level_applied) "
            "VALUES (?, ?, 12, 0, 0, 0, 0, 5)",
            ("m1", id_key))
        self.db.execute(
            "INSERT INTO game_attributes (id, player_key, strength, "
            "stamina, mana, intelligence, unspent, level_applied) "
            "VALUES (?, ?, 0, 0, 0, 0, 3, 2)",
            ("m2", legacy_key))
        with store._lock:
            store._merge_one_legacy_key(id_key, legacy_key)
        merged = self._stats().get(id_key)
        self.assertEqual(merged.level_applied, 5)
        self.assertEqual(merged.strength, 12)
        self.assertEqual(merged.unspent, 0)

    def test_stale_snapshot_retry_is_dropped(self):
        store = self.engine.store
        prof = store.get(ADA.key)
        prof.xp = 100
        prof.updated_at = time.time()
        store._upsert(prof)
        stale = store.get(ADA.key)
        stale.xp = 0
        stale.updated_at = time.time() - 1000.0
        with store._lock:
            landed = store._write_once(stale, _retry=True)
        self.assertTrue(landed)  # superseded, not failed
        self.assertEqual(store.get(ADA.key).xp, 100)

    # ── M-5: uncapped XP, one announcement, stronger foes ──────────
    def test_xp_uncapped_multi_level_jump(self):
        new_level, gained = award_xp(self.engine.store, ADA, 100000,
                                     "test")
        self.assertEqual(new_level, level_for_xp(100000))
        self.assertGreater(len(gained), 5)
        self.assertEqual(gained, list(range(2, new_level + 1)))

    def test_concurrent_finishes_announce_each_level_once(self):
        self._set_xp(xp_for_level(2) - 1)
        rooms = []
        for chat in ("t:fix14a", "t:fix14b"):
            room, _ = self.engine.start(chat, "arena", ADA)
            room.state["house"]["hp"] = 1
            rooms.append(room)
        game = self.engine.games["arena"]
        texts: list[str] = []

        def _run(room):
            game.on_move(room, ADA, "attack", GameMind(seed=1))
            texts.append("\n".join(self.engine._finish(room)))

        threads = [threading.Thread(target=_run, args=(r,))
                   for r in rooms]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        combined = "\n".join(texts)
        final_level = level_for_xp(self.engine.store.get(ADA.key).xp)
        self.assertGreaterEqual(final_level, 2)
        # each level's fanfare printed exactly once across both
        self.assertEqual(
            combined.count(styled_header("LEVEL UP")), final_level - 1)
        # and the points granted exactly once per level
        stats = self._stats().get(ADA.key)
        self.assertEqual(stats.level_applied, final_level)
        self.assertEqual(stats.strength + stats.stamina + stats.unspent,
                         (final_level - 1) * 3)


class _TapStub(RuntimeGamesMixin):
    """A runtime with a real engine and no-op side channels, sharing
    the test's db — the same shape as test_stat_buttons_edit's stub,
    so a fanfare button tap runs the real ``/stats`` handler."""

    def __init__(self, db):
        self.context = SimpleNamespace(db=db)
        self.sent: list = []

    def _game_send(self, chat, text):
        self.sent.append((chat, text))

    def _game_suggest(self, name):
        return None

    def _group_system_blocked(self, chat_key):
        return False

    def _group_coin_sink(self, *args, **kwargs):
        return None

    def _group_wager_purse(self, *args, **kwargs):
        return None

    def _game_table_sink(self, room, event):
        return None

    def _live_session_registry(self):
        class _Registry:
            def lookup(self, *args, **kwargs):
                return None

        return _Registry()

    def _relay_send(self, chat_key, text, **kwargs):
        self.sent.append((chat_key, text))
        return True


def _flat_cmds(kb):
    return [(label, data) for row in (kb or [])
            for label, data in row]


class ArenaLevelUpRoundTests(unittest.TestCase):
    """Arena level-up round (feat/arena-levelup): the style-bonus cap
    knob, fanfare spend buttons, the balanced_all allocation, and
    the live level-up evidence (single / multi-level / large gain /
    restart persistence)."""

    def setUp(self):
        self.engine, self.db, self.sent = make_engine()

    def tearDown(self):
        self.engine.shutdown()

    # ── helpers ────────────────────────────────────────────────────
    def _set_xp(self, xp: int) -> None:
        prof = self.engine.store.get(ADA.key)
        prof.xp = xp
        self.engine.store._upsert(prof)

    def _stats(self) -> StatStore:
        return StatStore(self.db)

    def _win_arena(self, chat_key: str) -> tuple[object, str]:
        room, _ = self.engine.start(chat_key, "arena", ADA)
        room.state["house"]["hp"] = 1
        game = self.engine.games["arena"]
        game.on_move(room, ADA, "attack", GameMind(seed=1))
        msgs = self.engine._finish(room)
        return room, "\n".join(msgs)

    def _reset_player(self) -> None:
        """Clean slate for ADA: no XP, no stats row, no prefs."""
        self._set_xp(0)
        # the tables are created lazily — ensure them before the
        # DELETEs (the legacy-merge test uses the same pattern).
        self._stats()._ensure()
        self._stats()._ensure_prefs()
        self.db.execute(
            "DELETE FROM game_attributes WHERE player_key = ?",
            (ADA.key,))
        self.db.execute(
            "DELETE FROM game_levelup_prefs WHERE player_key = ?",
            (ADA.key,))

    def _xp_reward_with_style_bonus(self, chat_key: str) -> int:
        """A rank-0 win with flawless (+15) + killing crit (+10) +
        4 combos (+20): style bonus 45, above the old +30 cut."""
        game = self.engine.games["arena"]
        room, _ = self.engine.start(chat_key, "arena", ADA)
        try:
            room.state["you"]["hp"] = room.state["you"]["max_hp"]
            room.state["crit_kill_by"] = "you"
            room.state["combo_triggers"] = 4
            room.state["house_skill"] = 0
            room.state["player_power"] = 0
            room.state["house_power"] = 0
            # the start roll can make the house elite/a boss (x1.5 /
            # x2.5) — pin those off so the assertion reads the style
            # bonus only, not the roll.
            room.state["house_elite"] = False
            room.state["house_is_boss"] = False
            room.state["brutal_finish"] = None
            return game.xp_reward(True, room, ADA)
        finally:
            self.engine.quit(chat_key)

    # ── 1. the style-bonus cap is a knob, unlimited by default ─────
    def test_style_bonus_uncapped_by_default(self):
        # ARENA_WIN_XP 100 + full style bonus 45 (no +30 cut).
        self.assertEqual(self._xp_reward_with_style_bonus("t:sty1"),
                         145)

    def test_style_bonus_capped_when_knob_set(self):
        os.environ["NM_GAMES_ARENA_STYLE_BONUS_CAP"] = "30"
        try:
            self.assertEqual(
                self._xp_reward_with_style_bonus("t:sty2"), 130)
        finally:
            del os.environ["NM_GAMES_ARENA_STYLE_BONUS_CAP"]
        os.environ["NM_GAMES_ARENA_STYLE_BONUS_CAP"] = "10"
        try:
            self.assertEqual(
                self._xp_reward_with_style_bonus("t:sty3"), 110)
        finally:
            del os.environ["NM_GAMES_ARENA_STYLE_BONUS_CAP"]
        # and the knob is registered, so it shows in the caps
        # surfaces alongside the house-power knob.
        from nomorals.core.config import _ENV_MAP
        from nomorals.core.limits import registered_caps
        keys = {s.env_key for s in registered_caps()}
        self.assertIn("NM_GAMES_ARENA_STYLE_BONUS_CAP", keys)
        self.assertEqual(
            _ENV_MAP["NM_GAMES_ARENA_STYLE_BONUS_CAP"],
            "direct:nomorals/games/limits.py")

    # ── 2. fanfare spend buttons ───────────────────────────────────
    def test_fanfare_carries_spend_buttons_in_prompt_and_manual(self):
        for mode, chat in (("prompt", "t:btn1"), ("manual", "t:btn2")):
            with self.subTest(mode=mode):
                self._reset_player()
                self._stats().set_levelup_pref(ADA.key, mode=mode)
                self._set_xp(xp_for_level(2) - 1)
                _room, text = self._win_arena(chat)
                stats = self._stats().get(ADA.key)
                self.assertGreater(stats.unspent, 0)
                kb = buttons_for_text(text)
                self.assertIsNotNone(kb)
                cmds = _flat_cmds(kb)
                for attr in STAT_NAMES:
                    self.assertIn((f"+{attr}", f"stats {attr} 1"),
                                  cmds)
                self.assertIn(("🤖 Auto-spend", "stats mode auto"),
                              cmds)
                self.assertIn(("📊 My stats", "stats"), cmds)

    def test_fanfare_spend_button_spends_the_point(self):
        self._stats().set_levelup_pref(ADA.key, mode="prompt")
        self._set_xp(xp_for_level(2) - 1)
        _room, text = self._win_arena("t:btn3")
        kb = buttons_for_text(text)
        cmds = _flat_cmds(kb)
        # the derived spend pairs are the _stats_rows pairs verbatim
        # — a drift between the fanfare strip and the sheet's strip
        # fails here, not on a live tap.
        from nomorals.agents.partner.runtime_games import _stats_rows
        stats = self._stats().get(ADA.key)
        spend_pairs = [(f"+{a}", f"stats {a} 1") for a in STAT_NAMES]
        self.assertEqual(
            [p for row in (kb or []) for p in row if p in spend_pairs],
            [p for row in _stats_rows(stats.unspent)
             for p in row if p in spend_pairs])
        # tapping the +strength button runs the same /stats handler
        # the sheet's button reaches, on the same store.
        stub = _TapStub(self.db)
        try:
            before = self._stats().get(ADA.key)
            out = stub._control_stats("strength 1", player=ADA)
            self.assertIsInstance(out, ActionableMessage)
            # the spend message styles its digits — normalize it.
            from nomorals.social.chat.design import plain as plain_text
            self.assertIn("Strength +1", plain_text(out.text))
            after = self._stats().get(ADA.key)
            self.assertEqual(after.strength, before.strength + 1)
            self.assertEqual(after.unspent, before.unspent - 1)
        finally:
            stub._game_engine().shutdown()

    def test_fanfare_carries_no_spend_buttons_when_auto_spent(self):
        # default auto/balanced: nothing unspent, no spend strip —
        # the result strip still derives (Rematch / Leaderboard).
        self._set_xp(xp_for_level(2) - 1)
        _room, text = self._win_arena("t:btn4")
        self.assertEqual(self._stats().get(ADA.key).unspent, 0)
        cmds = _flat_cmds(buttons_for_text(text))
        self.assertNotIn(("+strength", "stats strength 1"), cmds)
        self.assertIn(("🔁 Rematch arena", "game rematch"), cmds)

    # ── 3. balanced_all ────────────────────────────────────────────
    def test_balanced_all_splits_across_all_four(self):
        self.assertIn("balanced_all", LEVELUP_ALLOCS)
        store = self._stats()
        store.set_levelup_pref(ADA.key, mode="auto",
                               alloc="balanced_all")
        # 6 points (level 3): 2/2/1/1 across all four attributes.
        pts, spent, stats = store.grant_and_auto_spend(ADA.key, 3)
        self.assertEqual(pts, 6)
        self.assertEqual(spent, {"strength": 2, "stamina": 2,
                                 "mana": 1, "intelligence": 1})
        self.assertEqual(stats.unspent, 0)
        # and the mode help picks it up automatically.
        pref = store.set_levelup_pref(ADA.key, mode="auto",
                                      alloc="balanced_all")
        self.assertEqual(pref["alloc"], "balanced_all")

    # ── live level-up evidence ─────────────────────────────────────
    def test_single_level_up_grants_stats(self):
        store = self._stats()
        new_level, gained = award_xp(self.engine.store, ADA,
                                     xp_for_level(2), "test")
        self.assertEqual((new_level, gained), (2, [2]))
        pts, spent, stats = store.grant_and_auto_spend(ADA.key,
                                                       new_level)
        self.assertEqual(pts, 3)
        self.assertEqual(spent, {"strength": 2, "stamina": 1})
        self.assertEqual(stats.level_applied, 2)
        self.assertEqual(stats.unspent, 0)

    def test_multi_level_jump_grants_stats_for_every_level(self):
        store = self._stats()
        new_level, gained = award_xp(self.engine.store, ADA,
                                     xp_for_level(6), "test")
        self.assertEqual(gained, [2, 3, 4, 5, 6])
        pts, spent, stats = store.grant_and_auto_spend(ADA.key,
                                                       new_level)
        self.assertEqual(new_level, 6)
        self.assertEqual(pts, 15)  # 5 levels x 3 points
        self.assertEqual(sum(spent.values()), 15)
        self.assertEqual(stats.level_applied, 6)
        self.assertEqual(stats.unspent, 0)

    def test_large_xp_gain_does_not_cap(self):
        new_level, gained = award_xp(self.engine.store, ADA,
                                     1_000_000, "test")
        self.assertEqual(new_level, level_for_xp(1_000_000))
        self.assertEqual(gained, list(range(2, new_level + 1)))
        self.assertGreater(len(gained), 100)
        pts, _spent, stats = self._stats().grant_and_auto_spend(
            ADA.key, new_level)
        self.assertEqual(pts, (new_level - 1) * 3)
        self.assertEqual(stats.level_applied, new_level)

    def test_level_up_reward_persists_across_restart(self):
        store = self._stats()
        store.set_levelup_pref(ADA.key, mode="auto", alloc="mana")
        pts, spent, before = store.grant_and_auto_spend(ADA.key, 4)
        self.assertEqual((pts, spent), (9, {"mana": 9}))
        # a restart: a fresh store over the same db still sees it.
        reloaded = StatStore(self.db).get(ADA.key)
        self.assertEqual(reloaded.to_dict(), before.to_dict())
        # and a fresh Database over the same file does too.
        path = os.path.join(tempfile.mkdtemp(), "restart.db")
        fdb = Database(path)
        try:
            fdb.migrate()
            fstore = StatStore(fdb)
            fstore.set_levelup_pref(ADA.key, mode="auto",
                                    alloc="balanced_all")
            fpts, fspent, _ = fstore.grant_and_auto_spend(ADA.key, 3)
            self.assertEqual((fpts, fspent),
                             (6, {"strength": 2, "stamina": 2,
                                  "mana": 1, "intelligence": 1}))
        finally:
            fdb.close()
        reopened = Database(path)
        try:
            reopened.migrate()
            after = StatStore(reopened).get(ADA.key)
            self.assertEqual(after.level_applied, 3)
            self.assertEqual((after.strength, after.stamina,
                              after.mana, after.intelligence),
                             (2, 2, 1, 1))
            self.assertEqual(after.unspent, 0)
        finally:
            reopened.close()
