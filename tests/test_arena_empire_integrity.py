"""Benchmark re-audit integrity: tax/promotion/transport/pass.

Proven breaks at 58036634: paytax garbage crashed and a
negative amount silently paid all; the seeded promotion
exam brute-forced in 61 unlimited guesses; transport rides
spammed same-instant and paid the rider their own fare
share; a garbage pass-checkout reply defaulted to pay, a
cancelled checkout revived, and silver overwrote diamond.
"""
import unittest
from datetime import datetime, timezone

from nomorals.arena.empire import EmpireWorld

DAY = datetime(2026, 1, 5, 12, tzinfo=timezone.utc).timestamp()
T = "room"


class IntegrityTests(unittest.TestCase):
    def setUp(self):
        self.w = EmpireWorld()
        self.w.grant(T, "ada", 5_000_000, name="Ada",
                     op_id="g1", now=DAY)

    def test_paytax_garbage_refuses_moves_nothing(self):
        self.w.work(T, "ada", op_id="w1", now=DAY)
        due = self.w.balance(T, "ada")["tax_due"]
        self.assertGreater(due, 0)
        for i, bad in enumerate([-5, "abc", True, 1.5, None]):
            r = self.w.paytax(T, "ada", bad,
                              op_id=f"bad{i}", now=DAY)
            self.assertFalse(r["ok"], bad)
            self.assertEqual(r["reason"], "bad_amount")
            self.assertEqual(
                self.w.balance(T, "ada")["tax_due"], due)
        part = self.w.paytax(T, "ada", 10, op_id="ok1", now=DAY)
        self.assertTrue(part["ok"])
        self.assertEqual(part["tax_due"], due - 10)
        rest = self.w.paytax(T, "ada", 0, op_id="ok2", now=DAY)
        self.assertTrue(rest["ok"])
        self.assertEqual(rest["tax_due"], 0)
        self.assertTrue(self.w.audit_conservation()["ok"])

    def test_promotion_exam_locks_after_three_wrong(self):
        m = self.w._member(self.w._tenant(T), "ada")
        m["xp"] = 500
        q = self.w.promotion(T, "ada", op_id="p1", now=DAY)
        self.assertEqual(q["reason"], "exam_required")
        for i in range(2):
            r = self.w.promotion(T, "ada", answer=-1,
                                 op_id="p1", now=DAY)
            self.assertEqual(r["reason"], "exam_wrong")
            self.assertEqual(r["tries_left"], 2 - i)
        r = self.w.promotion(T, "ada", answer=-1,
                             op_id="p1", now=DAY)
        self.assertEqual(r["reason"], "exam_locked")
        # Even the correct answer is held during the lock.
        expected = sum(map(int, q["question"].split(" + ")))
        held = self.w.promotion(T, "ada", answer=expected,
                                op_id="p1", now=DAY + 60)
        self.assertEqual(held["reason"], "exam_locked")
        self.assertEqual(self.w.balance(T, "ada")["rank"], 0)
        # Next day the exam opens again and a correct
        # answer ranks up exactly once.
        ok = self.w.promotion(T, "ada", answer=expected,
                              op_id="p1", now=DAY + 86401)
        self.assertTrue(ok["ok"])
        self.assertEqual(ok["rank"], 1)

    def test_transport_cooldown_and_no_self_fare_share(self):
        self.w.garage_buy(T, "ada", "truck",
                          op_id="gb1", now=DAY)
        ride = self.w.transport_ride(T, "ada",
                                     op_id="r1", now=DAY)
        self.assertTrue(ride["ok"])
        self.assertEqual(ride["fare_owners_paid"], 0)
        self.assertEqual(
            self.w.balance(T, "ada")["pending"], 0)
        again = self.w.transport_ride(T, "ada",
                                      op_id="r2", now=DAY)
        self.assertFalse(again["ok"])
        self.assertEqual(again["reason"], "ride_cooldown")
        self.assertGreater(again["retry_in_s"], 0)
        later = self.w.transport_ride(T, "ada", op_id="r3",
                                      now=DAY + 301)
        self.assertTrue(later["ok"])
        # Another rider still pays the owner a fare share.
        self.w.grant(T, "bola", 100_000, op_id="g2", now=DAY)
        other = self.w.transport_ride(T, "bola",
                                      op_id="r4", now=DAY)
        self.assertTrue(other["ok"])
        self.assertEqual(other["fare_owners_paid"], 1)
        self.assertGreater(
            self.w.balance(T, "ada")["pending"], 0)
        self.assertTrue(self.w.audit_conservation()["ok"])

    def test_pass_garbage_reply_never_pays(self):
        co = self.w.pass_checkout(T, "ada", "gold",
                                  op_id="c1", now=DAY)
        r = self.w.pass_confirm(T, co["ref"], member="ada", reply="banana",
                                op_id="f1", now=DAY)
        self.assertFalse(r["ok"])
        self.assertEqual(r["reason"], "bad_reply")
        self.assertEqual(self.w.balance(T, "ada")["pass"],
                         "free")
        paid = self.w.pass_confirm(T, co["ref"], member="ada", reply="1",
                                   op_id="f1", now=DAY)
        self.assertTrue(paid["ok"])
        self.assertEqual(self.w.balance(T, "ada")["pass"],
                         "gold")

    def test_pass_cancelled_never_revives_or_downgrades(self):
        co = self.w.pass_checkout(T, "ada", "diamond",
                                  op_id="c1", now=DAY)
        self.w.pass_confirm(T, co["ref"], member="ada", reply="1",
                            op_id="f1", now=DAY)
        self.assertEqual(self.w.balance(T, "ada")["pass"],
                         "diamond")
        down = self.w.pass_checkout(T, "ada", "silver",
                                    op_id="c2", now=DAY)
        self.assertFalse(down["ok"])
        self.assertEqual(down["reason"],
                         "pass_downgrade_refused")
        self.w.grant(T, "bola", 100_000, op_id="g2", now=DAY)
        co2 = self.w.pass_checkout(T, "bola", "silver",
                                   op_id="c3", now=DAY)
        cancelled = self.w.pass_confirm(
            T, co2["ref"], member="bola", reply="2",
            op_id="f2", now=DAY)
        self.assertEqual(cancelled["status"], "cancelled")
        revive = self.w.pass_confirm(
            T, co2["ref"], member="bola", reply="1",
            op_id="f3", now=DAY)
        self.assertFalse(revive["ok"])
        self.assertEqual(revive["reason"],
                         "checkout_cancelled")
        self.assertEqual(self.w.balance(T, "bola")["pass"],
                         "free")

    def test_pass_checkout_expires(self):
        co = self.w.pass_checkout(T, "ada", "silver",
                                  op_id="c1", now=DAY)
        r = self.w.pass_confirm(T, co["ref"], member="ada", reply="1",
                                op_id="f1", now=DAY + 3601)
        self.assertFalse(r["ok"])
        self.assertEqual(r["reason"], "checkout_expired")
        self.assertEqual(self.w.balance(T, "ada")["pass"],
                         "free")


    def test_tax_clearance_gates_promotion_and_land(self):
        m = self.w._member(self.w._tenant(T), "ada")
        m["tax_due"] = 10**9
        m["xp"] = 500
        r = self.w.promotion(T, "ada", op_id="p1", now=DAY)
        self.assertFalse(r["ok"])
        self.assertEqual(r["reason"], "tax_clearance_required")
        self.assertEqual(self.w.balance(T, "ada")["rank"], 0)
        land = self.w.land_buy(T, "ada", "surulere", 1,
                               op_id="l1", now=DAY)
        self.assertFalse(land["ok"])
        self.assertEqual(land["reason"],
                         "tax_clearance_required")
        ride = self.w.transport_ride(T, "ada", op_id="r1",
                                     now=DAY)
        self.assertFalse(ride["ok"])
        self.assertEqual(ride["reason"],
                         "tax_clearance_required")
        # Work and paytax are never gated: earn, pay, then
        # the same op ids still work (gate consumed nothing).
        self.assertTrue(self.w.work(T, "ada", op_id="w9",
                                    now=DAY)["ok"])
        m["tax_due"] = 100
        self.assertTrue(self.w.paytax(T, "ada", 0,
                                      op_id="t9", now=DAY)["ok"])
        q = self.w.promotion(T, "ada", op_id="p1", now=DAY)
        self.assertEqual(q["reason"], "exam_required")
        bought = self.w.land_buy(T, "ada", "surulere", 1,
                                 op_id="l1", now=DAY)
        self.assertTrue(bought["ok"], bought)
        self.assertTrue(self.w.transport_ride(
            T, "ada", op_id="r1", now=DAY)["ok"])
        self.assertTrue(self.w.audit_conservation()["ok"])

    def test_empire_pass_raises_shift_cap(self):
        free = self.w.work_batch(T, "ada", "all", op_id="b1",
                                 now=DAY)
        self.assertEqual(free["worked"], 4)
        self.assertEqual(free["daily_shift_limit"], 4)
        co = self.w.pass_checkout(T, "ada", "silver",
                                  op_id="c1", now=DAY)
        self.w.pass_confirm(T, co["ref"], member="ada",
                            reply="1", op_id="f1", now=DAY)
        more = self.w.work_batch(T, "ada", "all", op_id="b2",
                                 now=DAY)
        self.assertEqual(more["worked"], 4)
        self.assertEqual(more["daily_shift_limit"], 8)
        ninth = self.w.work(T, "ada", op_id="w9", now=DAY)
        self.assertFalse(ninth["ok"])
        self.assertEqual(ninth["reason"], "daily_shift_limit")
        self.assertEqual(ninth["daily_shift_limit"], 8)
        self.assertTrue(self.w.audit_conservation()["ok"])

    def test_pass_confirm_member_bound_at_world_door(self):
        co = self.w.pass_checkout(T, "ada", "gold",
                                  op_id="c1", now=DAY)
        empty = self.w.pass_confirm(T, co["ref"], reply="1",
                                    op_id="f1", now=DAY)
        self.assertFalse(empty["ok"])
        self.assertEqual(empty["reason"], "member_required")
        other = self.w.pass_confirm(T, co["ref"],
                                    member="bola", reply="1",
                                    op_id="f1", now=DAY)
        self.assertFalse(other["ok"])
        self.assertEqual(other["reason"], "not_your_checkout")
        self.assertEqual(self.w.balance(T, "ada")["pass"],
                         "free")
        # Owner with the same op id still pays: refusals
        # consumed nothing.
        paid = self.w.pass_confirm(T, co["ref"], member="ada",
                                   reply="1", op_id="f1",
                                   now=DAY)
        self.assertTrue(paid["ok"])
        self.assertEqual(self.w.balance(T, "ada")["pass"],
                         "gold")


if __name__ == "__main__":
    unittest.main()
