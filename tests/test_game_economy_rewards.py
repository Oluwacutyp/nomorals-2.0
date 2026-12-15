"""Performance-based coin payouts: score scaling, difficulty multipliers,
win-streak bonuses, and the set-gear price sanity fix."""
import unittest

from nomorals.games.economy import GameEconomy
from nomorals.games.gear import GEAR_CATALOG


class CoinBreakdownTest(unittest.TestCase):
    def test_plain_win(self) -> None:
        total, why = GameEconomy.coin_breakdown(True)
        self.assertEqual(total, 40)
        self.assertIn("win 40", why)

    def test_score_bonus(self) -> None:
        total, _ = GameEconomy.coin_breakdown(True, score=20)
        self.assertEqual(total, 80)  # 40 + 20*2

    def test_score_bonus_capped(self) -> None:
        # slice 1: the score bonus is uncapped by default (no hard
        # caps) — the old +80 max is now an opt-in knob, not the law.
        total, _ = GameEconomy.coin_breakdown(True, score=100)
        self.assertEqual(total, 240)  # 40 + 100*2

    def test_score_bonus_cap_knob(self) -> None:
        old = GameEconomy.SCORE_BONUS_CAP
        try:
            GameEconomy.SCORE_BONUS_CAP = 40
            total, _ = GameEconomy.coin_breakdown(True, score=100)
            self.assertEqual(total, 120)  # 40 + min(100,40)*2
        finally:
            GameEconomy.SCORE_BONUS_CAP = old

    def test_negative_score_ignored(self) -> None:
        total, _ = GameEconomy.coin_breakdown(True, score=-5)
        self.assertEqual(total, 40)

    def test_difficulty_multipliers(self) -> None:
        self.assertEqual(
            GameEconomy.coin_breakdown(True, score=20, difficulty="hard")[0],
            120)   # (40+40) * 1.5
        self.assertEqual(
            GameEconomy.coin_breakdown(True, difficulty="expert")[0],
            80)    # 40 * 2.0
        self.assertEqual(
            GameEconomy.coin_breakdown(True, score=20, difficulty="easy")[0],
            64)    # (40+40) * 0.8

    def test_unknown_difficulty_falls_back_to_normal(self) -> None:
        total, _ = GameEconomy.coin_breakdown(True, difficulty="lunatic")
        self.assertEqual(total, 40)

    def test_streak_bonus(self) -> None:
        total, why = GameEconomy.coin_breakdown(True, streak_after=4)
        self.assertEqual(total, 70)  # 40 + 3*10 (tier 1)
        self.assertIn("streak +30", why)

    def test_streak_bonus_tiers_scale(self) -> None:
        # tiers are cap-based on levels (streak - 1): tier 1 pays +10/win
        # for the first 5 levels, tier 2 +15/win for the next 5, tier 3
        # +25/win for the next 5, then +40/win uncapped. Each milestone
        # pays strictly more than the last.
        _, why = GameEconomy.coin_breakdown(True, streak_after=5)
        self.assertIn("streak +40", why)    # 4*10
        _, why = GameEconomy.coin_breakdown(True, streak_after=10)
        self.assertIn("streak +110", why)   # 5*10 + 4*15
        _, why = GameEconomy.coin_breakdown(True, streak_after=15)
        self.assertIn("streak +225", why)   # 50 + 5*15 + 4*25
        _, why = GameEconomy.coin_breakdown(True, streak_after=20)
        self.assertIn("streak +410", why)   # 225 + 4*40... uncapped tier

    def test_streak_bonus_method(self) -> None:
        self.assertEqual(GameEconomy.streak_bonus(0), 0)
        self.assertEqual(GameEconomy.streak_bonus(1), 0)
        self.assertEqual(GameEconomy.streak_bonus(4), 30)
        self.assertEqual(GameEconomy.streak_bonus(10), 110)
        self.assertEqual(GameEconomy.streak_bonus(25), 610)

    def test_first_win_no_streak_bonus(self) -> None:
        total, why = GameEconomy.coin_breakdown(True, streak_after=1)
        self.assertEqual(total, 40)
        self.assertNotIn("streak", why)

    def test_loss_and_draw_flat(self) -> None:
        self.assertEqual(GameEconomy.coin_breakdown(False)[0], 15)
        self.assertEqual(GameEconomy.coin_breakdown(None)[0], 25)

    def test_reward_coins_backward_compatible(self) -> None:
        # old single-argument callers keep working
        self.assertEqual(GameEconomy.reward_coins(True), 40)
        self.assertEqual(GameEconomy.reward_coins(False), 15)
        self.assertEqual(GameEconomy.reward_coins(None), 25)

    def test_reward_coins_matches_breakdown(self) -> None:
        total, _ = GameEconomy.coin_breakdown(
            True, score=25, difficulty="hard", streak_after=3)
        self.assertEqual(
            GameEconomy.reward_coins(
                True, score=25, difficulty="hard", streak_after=3),
            total)


class SetGearPricingTest(unittest.TestCase):
    def test_set_pieces_carry_two_x_plain_epic(self) -> None:
        # regression: set bases were written as final prices, then the
        # epic x4 multiplier applied on top (5600c+ for one piece)
        self.assertEqual(GEAR_CATALOG["katana_epic"].cost, 1200)
        self.assertEqual(GEAR_CATALOG["storm_katana"].cost, 2400)
        self.assertEqual(GEAR_CATALOG["storm_plate"].cost, 3600)
        self.assertEqual(GEAR_CATALOG["shadow_rapier"].cost, 1600)
        self.assertEqual(GEAR_CATALOG["shadow_mail"].cost, 2400)

    def test_full_set_is_reachable(self) -> None:
        full_storm = (GEAR_CATALOG["storm_katana"].cost
                      + GEAR_CATALOG["storm_plate"].cost)
        self.assertEqual(full_storm, 6000)


if __name__ == "__main__":
    unittest.main()
