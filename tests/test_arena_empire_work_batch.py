"""Empire batch shifts + daily cap (benchmark slice 1).

One tap works every shift left today under the careers-parity
cap; single shifts share the same cap, so the hub cannot be
farmed tap-by-tap.  Partial batches, garbage counts, jail and
night refusals are named; replay is exactly-once; money is
conserved.  Opaque ids only.
"""
from __future__ import annotations

import unittest

from nomorals.arena.empire import WORK_DAILY_CAP, EmpireWorld

DAY = 1767225600.0 + 12 * 3600  # 2026-01-01 12:00 UTC
NIGHT = 1767225600.0 + 23 * 3600
T = "test:room-alpha"
M = "member-ada"


class EmpireWorkBatchTests(unittest.TestCase):
    def setUp(self):
        self.world = EmpireWorld()

    def test_work_all_one_receipt_exactly_once(self):
        r = self.world.work_batch(T, M, "all", op_id="b1",
                                  now=DAY)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["worked"], WORK_DAILY_CAP)
        self.assertEqual(r["requested"], "all")
        self.assertEqual(r["stopped_reason"], "")
        self.assertEqual(len(r["lines"]), WORK_DAILY_CAP)
        self.assertEqual(
            r["net"], sum(x["net"] for x in r["lines"]))
        self.assertEqual(
            r["tax"], sum(x["tax"] for x in r["lines"]))
        self.assertEqual(r["shifts_remaining"], 0)
        self.assertIn("Payslip:", r["reply"])
        wallet = self.world.balance(T, M)["wallet"]
        replay = self.world.work_batch(T, M, "all", op_id="b1",
                                       now=DAY)
        self.assertTrue(replay["duplicate"])
        self.assertEqual(
            self.world.balance(T, M)["wallet"], wallet)
        self.assertTrue(
            self.world.audit_conservation()["ok"])

    def test_single_shifts_share_the_cap(self):
        for i in range(WORK_DAILY_CAP):
            r = self.world.work(T, M, op_id=f"w{i}", now=DAY)
            self.assertTrue(r["ok"], r)
        fifth = self.world.work(T, M, op_id="w5", now=DAY)
        self.assertFalse(fifth["ok"])
        self.assertEqual(fifth["reason"], "daily_shift_limit")
        self.assertEqual(fifth["worked"], 0)
        batch = self.world.work_batch(T, M, "all", op_id="b1",
                                      now=DAY)
        self.assertFalse(batch["ok"])
        self.assertEqual(batch["reason"], "daily_shift_limit")

    def test_count_partial_at_cap_is_named(self):
        self.world.work(T, M, op_id="w0", now=DAY)
        r = self.world.work_batch(T, M, 10, op_id="b1", now=DAY)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["worked"], WORK_DAILY_CAP - 1)
        self.assertEqual(r["requested"], 10)
        self.assertEqual(r["stopped_reason"],
                         "daily_shift_limit")
        self.assertIn(f"{WORK_DAILY_CAP - 1} of 10", r["reply"])

    def test_garbage_counts_refuse_by_name(self):
        for i, bad in enumerate((0, -3, "many", True, None, "")):
            r = self.world.work_batch(T, M, bad,
                                      op_id=f"bad{i}", now=DAY)
            self.assertFalse(r["ok"], (bad, r))
            self.assertEqual(r["reason"], "bad_count")
        self.assertEqual(
            self.world.balance(T, M)["wallet"], 0)

    def test_night_and_next_day_reset(self):
        night = self.world.work_batch(T, M, "all", op_id="n1",
                                      now=NIGHT)
        self.assertFalse(night["ok"])
        self.assertEqual(night["reason"], "closed")
        self.world.work_batch(T, M, "all", op_id="b1", now=DAY)
        tomorrow = self.world.work_batch(
            T, M, "all", op_id="b2", now=DAY + 86400)
        self.assertTrue(tomorrow["ok"], tomorrow)
        self.assertEqual(tomorrow["worked"], WORK_DAILY_CAP)

    def test_menu_tap_and_dispatch_count(self):
        r = self.world.work(T, M, op_id="w0", now=DAY)
        self.assertEqual(
            r["action_args"].get("empire_work"), ["all"])
        labels = [b["text"] for row in
                  r["telegram"]["keyboard"] for b in row]
        self.assertIn("Work all shifts", labels)
        via = self.world.dispatch(
            T, M, "empire_work", {"count": "2"},
            op_id="d1", now=DAY)
        self.assertTrue(via["ok"], via)
        self.assertEqual(via["worked"], 2)
        self.assertTrue(
            self.world.audit_conservation()["ok"])


if __name__ == "__main__":
    unittest.main()
