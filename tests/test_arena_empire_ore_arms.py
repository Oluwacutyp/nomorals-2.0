"""Ore mine->sell loop + gun/ammo rob/shoot defence unification."""
import unittest

from nomorals.arena.empire import EmpireWorld, ORES, day_phase

DAY = 1700000000.0


def _night(tz=1.0):
    now = DAY
    while day_phase(now, tz) != "night":
        now += 3600
    return now


class OreArmsTests(unittest.TestCase):
    def setUp(self):
        self.w = EmpireWorld()
        self.t = "room1"
        self.w.grant(self.t, "alice", 200_000, op_id="g1", now=DAY)
        self.w.grant(self.t, "bob", 200_000, op_id="g2", now=DAY)

    def test_mine_yields_ore_and_sell_loop_exactly_once(self):
        r = self.w.mine(self.t, "alice", op_id="m1", now=DAY)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["diamonds"], 1)
        self.assertGreaterEqual(r["ore_gained"].get("ember", 0), 2)
        dup = self.w.mine(self.t, "alice", op_id="m1", now=DAY)
        self.assertTrue(dup["duplicate"])
        board = self.w.ore_board(self.t, "alice", now=DAY)
        self.assertTrue(board["ok"])
        self.assertEqual(set(board["prices"]), set(ORES))
        self.assertGreater(board["ore_value"], 0)
        before = self.w.balance(self.t, "alice")["wallet"]
        sell = self.w.sell_ore(self.t, "alice", "all", "all",
                               op_id="s1", now=DAY)
        self.assertTrue(sell["ok"], sell)
        self.assertEqual(sell["total"], board["ore_value"])
        self.assertEqual(self.w.balance(self.t, "alice")["wallet"],
                         before + sell["total"])
        self.assertTrue(all(v == 0 for v in sell["ore"].values()))
        dup = self.w.sell_ore(self.t, "alice", "all", "all",
                              op_id="s1", now=DAY)
        self.assertTrue(dup["duplicate"])
        again = self.w.sell_ore(self.t, "alice", "all", "all",
                                op_id="s2", now=DAY)
        self.assertEqual(again["reason"], "no_ore")
        self.assertTrue(self.w.audit_conservation()["ok"])

    def test_sell_partial_shortfall_and_garbage_named(self):
        self.w.mine(self.t, "alice", op_id="m1", now=DAY)
        held = self.w.balance(self.t, "alice")["ore"]["ember"]
        r = self.w.sell_ore(self.t, "alice", "ember", held + 5,
                            op_id="s1", now=DAY)
        self.assertEqual(r["reason"], "ore_shortfall")
        self.assertEqual(
            self.w.balance(self.t, "alice")["ore"]["ember"], held)
        r = self.w.sell_ore(self.t, "alice", "unobtanium", 1,
                            op_id="s2", now=DAY)
        self.assertEqual(r["reason"], "unknown_ore")
        r = self.w.sell_ore(self.t, "alice", "ember", 1,
                            op_id="s3", now=DAY)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["sold"], {"ember": 1})

    def test_tenant_isolation_ore_and_ammo(self):
        self.w.mine(self.t, "alice", op_id="m1", now=DAY)
        other = self.w.balance("room2", "alice")
        self.assertTrue(all(v == 0 for v in other["ore"].values()))
        self.assertTrue(all(v == 0 for v in other["ammo"].values()))

    def test_gun_starter_rounds_ammo_and_shoot_defence(self):
        r = self.w.shoot(self.t, "alice", "bob",
                         op_id="sh0", now=DAY)
        self.assertEqual(r["reason"], "no_gun")
        gun = self.w.buy_gun(self.t, "alice", "rifle", op_id="bg1")
        self.assertTrue(gun["ok"], gun)
        self.assertEqual(gun["ammo"]["standard"], 3)
        ammo = self.w.buy_ammo(self.t, "alice", "ap", 2,
                               op_id="am1", now=DAY)
        self.assertTrue(ammo["ok"], ammo)
        self.assertEqual(ammo["rounds"], 20)
        self.assertEqual(self.w.buy_ammo(
            self.t, "alice", 9, op_id="am2", now=DAY)["reason"],
            "bad_ammo")
        # Bob defends: vest + fortress stance.
        self.assertTrue(self.w.buy_vest(
            self.t, "bob", 3, op_id="v1", now=DAY)["ok"])
        d = self.w.set_defence(self.t, "bob", "fortress",
                               op_id="d1", now=DAY)
        self.assertTrue(d["ok"], d)
        self.assertGreater(d["defence_power"], 0)
        self.assertEqual(self.w.set_defence(
            self.t, "bob", "nope", op_id="d2", now=DAY)["reason"],
            "bad_stance")
        before_ammo = self.w.balance(self.t, "alice")["ammo"]
        shot = self.w.shoot(self.t, "alice", "bob",
                            op_id="sh1", now=DAY)
        after_ammo = self.w.balance(self.t, "alice")["ammo"]
        spent = sum(before_ammo.values()) - sum(after_ammo.values())
        self.assertEqual(spent, 1)
        dup = self.w.shoot(self.t, "alice", "bob",
                           op_id="sh1", now=DAY)
        self.assertTrue(dup["duplicate"])
        self.assertEqual(
            sum(self.w.balance(self.t, "alice")["ammo"].values()),
            sum(after_ammo.values()))
        cool = self.w.shoot(self.t, "alice", "bob",
                            op_id="sh2", now=DAY + 60)
        self.assertEqual(cool["reason"], "shoot_cooldown")
        self.assertTrue(self.w.audit_conservation()["ok"])

    def test_shoot_hit_conserves_and_downs(self):
        self.w.buy_gun(self.t, "alice", "rifle", op_id="bg1")
        total_before = sum(
            self.w.balance(self.t, m)["wallet"]
            for m in ("alice", "bob"))
        hit = None
        for i in range(20):
            r = self.w.shoot(self.t, "alice", "bob",
                             op_id=f"sh{i}", now=DAY + i * 601)
            if r["ok"]:
                hit = r
                break
        self.assertIsNotNone(hit, "rifle vs undefended must hit")
        self.assertGreater(hit["fine"], 0)
        self.assertTrue(hit["vault_untouched"])
        self.assertTrue(self.w.audit_conservation()["ok"])
        downed = self.w.mine(self.t, "bob", op_id="mb",
                             now=DAY + 20 * 601)
        # downed only if still inside the 30m window
        if hit["downed_until"] > DAY + 20 * 601:
            self.assertEqual(downed["reason"], "downed")

    def test_armed_rob_spends_round_and_loots_ore(self):
        self.w.mine(self.t, "bob", op_id="mb", now=DAY)
        self.w.buy_gun(self.t, "alice", "rifle", op_id="bg1")
        night = _night()
        before = sum(self.w.balance(self.t, "alice")["ammo"]
                     .values())
        r = self.w.rob(self.t, "alice", "bob",
                       op_id="r1", now=night)
        after = sum(self.w.balance(self.t, "alice")["ammo"]
                    .values())
        self.assertEqual(before - after, 1)
        self.assertEqual(r["ammo_type"], "standard")
        if r["ok"]:
            self.assertIn("ore_loot", r)
        self.assertTrue(self.w.audit_conservation()["ok"])

    def test_dispatch_and_menu_parity(self):
        board = self.w.dispatch(self.t, "alice", "hub", now=DAY)
        self.assertTrue(board["ok"])
        for action in ("empire_mine", "empire_sell_ore",
                       "empire_ammo", "empire_gun",
                       "empire_defence"):
            self.assertIn(action, board["actions"])
        self.assertIn("whatsapp", board)
        self.assertIn("telegram", board)
        self.assertIn("numbered", board)
        mined = self.w.dispatch(self.t, "alice", "empire_mine",
                                op_id="dm1", now=DAY)
        self.assertTrue(mined["ok"], mined)
        sold = self.w.dispatch(
            self.t, "alice", "sell_ore",
            {"ore": "all", "qty": "all"}, op_id="ds1", now=DAY)
        self.assertTrue(sold["ok"], sold)
        ammo = self.w.dispatch(self.t, "alice", "ammo",
                               {"tier": 1}, op_id="da1", now=DAY)
        self.assertTrue(ammo["ok"], ammo)


if __name__ == "__main__":
    unittest.main()
