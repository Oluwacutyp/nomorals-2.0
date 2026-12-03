"""Title pct effects apply in real fights (not just on the label).

``title_battle_effects`` returns ``combo_pct`` / ``boss_dmg_pct`` /
``xp_pct`` as well as the flat stats — but until this lane no fight
code read them, so Perfect Weave's +10% dual-cast did nothing even
when equipped. Each test runs a real fight through the real engine
on an in-memory DB and reads the real number; the only deterministic
harness is the RNG (fixed draws, so both arms of a comparison see
the same luck and only the title differs).
"""
from __future__ import annotations

import contextlib
import random
import re
import unittest
from types import SimpleNamespace

from nomorals.games.players import Player
from nomorals.games.seasons import apply_event
from nomorals.games.titles import TitleStore, equipped_title_effects
from nomorals.social.chat.design import plain
from tests import test_game_ux as t


class FixedRng:
    """Fixed draws: never crits (0.5 > the 10% crit line), a fixed
    damage die, a fixed weave roll."""

    def __init__(self, roll: float = 0.5, die: int = 0):
        self._roll = roll
        self._die = die

    def random(self) -> float:
        return self._roll

    def randint(self, a: int, b: int) -> int:
        return self._die


def _mind(roll: float = 0.5, die: int = 0):
    return SimpleNamespace(rng=FixedRng(roll, die))


def _setup_fighter(engine, stub, sender: str, name: str) -> Player:
    """Level 11 (30 stat points): int 5, mana 10 (pool 70 — the
    Judgment weave needs 44), stamina 10, strength 5. All three
    weave skills learned through the real handler."""
    from nomorals.games.stats import StatStore
    p = Player.from_sender("telegram", sender, name)
    engine.store.add_coins(p, 50000, "test")
    engine.store.add_xp(p.key, 3630)
    points, _stats = StatStore(engine.db).grant_level_points(p.key, 11)
    assert points == 30, f"expected 30 level points, got {points}"
    for stat, pts in (("intelligence", 5), ("mana", 10),
                     ("stamina", 10), ("strength", 5)):
        ok, _msg = StatStore(engine.db).spend(p.key, stat, pts)
        assert ok, f"{stat} spend failed"
    for slug in ("war_cry", "dragon_punch", "slaying_force"):
        reply = t.RuntimeGamesMixin._control_skills(
            stub, f"learn {slug}", player=p)
        assert "learned" in getattr(reply, "text", str(reply)), reply
    return p


def _chance_of(msg: str) -> float | None:
    # The message wears the design system (script words,
    # double-struck digits) — read it back through plain() first.
    m = re.search(r"\((\d+)% chance\)", plain(str(msg) or ""))
    return (int(m.group(1)) / 100.0) if m else None


class EquippedTitleEffectsTests(unittest.TestCase):
    def test_unknown_or_missing_title_grants_nothing(self):
        self.assertEqual(
            equipped_title_effects({"x": "No Such Title"}, "x"), {})
        self.assertEqual(equipped_title_effects(None, "x"), {})
        self.assertEqual(equipped_title_effects({}, "x"), {})
        self.assertEqual(
            equipped_title_effects({"x": "Novice"}, "x"), {})


class TitlePctEffectsTests(unittest.TestCase):
    def setUp(self):
        self.engine, self.db, self.stub = t._make()
        self.ada = _setup_fighter(self.engine, self.stub, "456", "Ada")
        self.bob = Player.from_sender("telegram", "222", "Bob")

    def tearDown(self):
        for key in (t.KEY, "test:pvp-pct", "test:raid-pct"):
            with contextlib.suppress(Exception):  # best-effort cleanup
                self.engine.quit(key)
        self.engine.shutdown()

    def _arena_weave_chance(self, title: str) -> float | None:
        TitleStore(self.db).unlock(self.ada.key, "perfect_weave")
        TitleStore(self.db).set_active(self.ada.key, "perfect_weave")
        if title == "Novice":
            TitleStore(self.db).set_active(self.ada.key, "novice")
        room, _ = self.engine.start(t.KEY, "arena", self.ada,
                                     kind="dm", difficulty="easy")
        try:
            msg = self.engine.games["arena"]._dual_cast(
                room, self.ada, "war_cry + slaying_force",
                _mind(roll=0.99))
        finally:
            self.engine.quit(t.KEY)
        assert msg is not None and "unravels" in plain(str(msg)), msg
        return _chance_of(msg)

    def test_arena_weave_chance_lifts_with_perfect_weave(self):
        # Judgment base 0.75 + 5 int = 0.80; the title lifts it to
        # 0.90. The 0.95 cap is not in play here.
        novice = self._arena_weave_chance("Novice")
        weave = self._arena_weave_chance("Perfect Weave")
        self.assertEqual(novice, 0.80)
        self.assertEqual(weave, 0.90)

    def test_duel_weave_chance_lifts_with_perfect_weave(self):
        game = self.engine.games["pvp"]
        chances = {}
        for title in ("Novice", "Perfect Weave"):
            TitleStore(self.db).unlock(self.ada.key, "perfect_weave")
            TitleStore(self.db).set_active(
                self.ada.key, "perfect_weave")
            if title == "Novice":
                TitleStore(self.db).set_active(self.ada.key, "novice")
            room, _ = self.engine.start("test:pvp-pct", "pvp",
                                        self.ada, kind="group")
            try:
                self.engine.join("test:pvp-pct", self.bob)
                live = self.engine.live("test:pvp-pct")
                assert live is not None, "duel room did not start"
                msg = game._dual_cast(
                    live, self.ada, self.ada.key, self.bob.key,
                    "war_cry + slaying_force", _mind(roll=0.99),
                    "Ada", "Bob")
            finally:
                self.engine.quit("test:pvp-pct")
            assert msg is not None and "unravels" in plain(str(msg)), msg
            chances[title] = _chance_of(msg)
        self.assertEqual(chances["Novice"], 0.80)
        self.assertEqual(chances["Perfect Weave"], 0.90)

    def test_arena_boss_hit_lifts_with_boss_hunter(self):
        # A boss fight is every 10th bout in one room, and rooms end
        # after one bout — so the counter is preset to 9 and the REAL
        # spawn function rolls the 10th-bout boss. That preset is the
        # only artificial step; the boss, the fighter and the hit are
        # the production paths.
        arena = self.engine.games["arena"]
        TitleStore(self.db).set_active(self.ada.key, "novice")
        room, _ = self.engine.start(t.KEY, "arena", self.ada,
                                     kind="dm", difficulty="easy")
        try:
            s = room.state
            s["_arena_bouts"] = 9
            arena._spawn_enemy(room, random.Random(11))
            self.assertTrue(s.get("house_is_boss"),
                            "the 10th-bout spawn was not a boss")
            house = s["house"]
            hp0 = int(house["hp"])
            # A 2.0x skill-grade mult on the hit: at the measured
            # base damage the +10% is invisible at mult 1.0 (int
            # truncation), while at 2.0x the ratio is exact for
            # every integer base and the bonus is measurable.
            arena._hit(room, "you", "house", _mind(), mult=2.0)
            d_novice = hp0 - int(house["hp"])
            house["hp"] = hp0
            s["titles"][self.ada.key] = "Boss Hunter"
            arena._hit(room, "you", "house", _mind(), mult=2.0)
            d_hunter = hp0 - int(house["hp"])
        finally:
            self.engine.quit(t.KEY)
        self.assertGreater(d_novice, 0)
        self.assertEqual(d_hunter, int(d_novice * 1.10))
        self.assertGreater(d_hunter, d_novice)

    def test_raid_boss_strike_lifts_with_boss_hunter(self):
        raid = self.engine.games["raid"]
        room, _ = self.engine.start("test:raid-pct", "raid", self.ada,
                                    kind="group")
        try:
            s = room.state
            boss = s.get("fighters", {}).get("boss")
            assert boss is not None, "raid room has no boss fighter"
            boss_name = boss.get("name", "the boss")
            deltas = {}
            for title in ("Novice", "Boss Hunter"):
                s["titles"][self.ada.key] = (
                    "Novice" if title == "Novice" else "Boss Hunter")
                hp0 = int(boss["hp"])
                raid._strike_msg(room, _mind(), self.ada.key, "boss",
                                 "Ada", boss_name, atk_key=self.ada.key,
                                 dfn_key=None)
                deltas[title] = hp0 - int(boss["hp"])
                boss["hp"] = hp0
        finally:
            self.engine.quit("test:raid-pct")
        self.assertGreater(deltas["Novice"], 0)
        self.assertEqual(deltas["Boss Hunter"],
                         int(deltas["Novice"] * 1.10))
        self.assertGreater(deltas["Boss Hunter"], deltas["Novice"])

    def test_loss_xp_lifts_with_giant_slayer(self):
        # A real arena loss pays the flat 40 XP, adjusted by the
        # week's season multiplier. Defend-only can never win, so
        # the atk the title also grants cannot leak into the result.
        gained = {}
        expected = {}
        for title in ("Novice", "Giant Slayer"):
            TitleStore(self.db).unlock(self.ada.key, "giant_slayer")
            TitleStore(self.db).set_active(self.ada.key, "giant_slayer")
            if title == "Novice":
                TitleStore(self.db).set_active(self.ada.key, "novice")
            base, _note = apply_event(self.db, "arena", "xp", 40)
            expected[title] = (
                base if title == "Novice" else int(round(base * 1.10)))
            before = self.engine.store.get_for(self.ada).xp
            # Normal difficulty: the house hits harder, so a
            # defend-only loss ends well inside the guard. (Easy can
            # stall past it when the house rolls weak — the loss
            # then never lands.)
            room, _ = self.engine.start(t.KEY, "arena", self.ada,
                                        kind="dm", difficulty="normal")
            guard = 0
            while self.engine.live(t.KEY) is not None and guard < 150:
                self.engine.move(t.KEY, "defend", self.ada, kind="dm")
                guard += 1
            self.assertIsNone(self.engine.live(t.KEY),
                              "arena did not finish")
            gained[title] = self.engine.store.get_for(self.ada).xp - before
        self.assertEqual(gained["Novice"], expected["Novice"])
        self.assertEqual(gained["Giant Slayer"],
                         expected["Giant Slayer"])

    def test_flat_stats_still_apply(self):
        champ = Player.from_sender("telegram", "957", "Bea2")
        TitleStore(self.db).unlock(champ.key, "immortal")
        TitleStore(self.db).set_active(champ.key, "immortal")
        room, _ = self.engine.start(t.KEY, "arena", champ, kind="dm",
                                    difficulty="easy")
        try:
            you = room.state["you"]
            fx = room.state.get("title_effects") or {}
        finally:
            self.engine.quit(t.KEY)
        self.assertEqual(fx, {"atk": 12, "max_hp": 20})
        self.assertEqual(int(you["atk"]), 22)
        self.assertEqual(int(you["max_hp"]), 70)


if __name__ == "__main__":
    unittest.main()
