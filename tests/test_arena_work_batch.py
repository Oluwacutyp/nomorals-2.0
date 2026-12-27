"""Work batch: arena_paycheck work all|<n>, one receipt,
promotion mid-batch, council-pool tax, pass shift-limit
consumer, dynamic button.  Opaque ids, fake ledger, tmp dirs.
"""
from __future__ import annotations

import os
import tempfile
import unittest

from nomorals.arena.careers import CareerBook
from nomorals.arena.config import resolve_config
from nomorals.arena.departments import department_quest_events

DAY = 1767225600.0 + 12 * 3600  # 2026-01-01 12:00 UTC
T = "test:room-alpha"
T2 = "test:room-beta"
M = "member-ada"


def cfg(**over):
    base = resolve_config({"regions": ["North", "South"]})
    base.update(over)
    return base


def book(policy=None):
    b = CareerBook()
    b.register(T, M, "North", cfg=cfg(), policy=policy,
               now=DAY, op_id="reg")
    return b


class WorkBatchTests(unittest.TestCase):
    def test_work_all_one_receipt_exactly_once(self):
        b = book()
        r = b.work_batch(T, M, "all", cfg=cfg(), now=DAY,
                         op_id="batch-1")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["worked"], 4)  # default policy limit
        self.assertEqual((r["gross"], r["tax"], r["net"]),
                         (120, 4, 116))
        self.assertEqual(r["shifts_remaining"], 0)
        self.assertEqual(r["pending_paycheck"]["net"], 116)
        # tax pooled once, with a council_pool ledger row
        self.assertEqual(r["council_pool"], 4)
        rows = [e for e in b.state(T)["ledger"]
                if e.get("account") == "council_pool"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["amount"], 4)
        self.assertEqual(rows[0]["tenant"], T)
        # replay: same receipt, nothing moves again
        replay = b.work_batch(T, M, "all", cfg=cfg(), now=DAY,
                              op_id="batch-1")
        self.assertTrue(replay["duplicate"])
        self.assertEqual(b.state(T)["council_pool"], 4)
        self.assertEqual(
            b.status(T, M, cfg=cfg())["pending_paycheck"]["net"],
            116)
        # a genuinely new batch hits the daily limit by name
        again = b.work_batch(T, M, "all", cfg=cfg(), now=DAY,
                             op_id="batch-2")
        self.assertEqual(again["reason"], "daily_shift_limit")
        # claim pays net once and does not re-move tax
        claim = b.claim_paycheck(T, M, cfg=cfg(), now=DAY,
                                 op_id="pay-1")
        self.assertEqual(claim["payslip"]["net"], 116)
        self.assertEqual(claim["council_pool"], 4)

    def test_count_partial_at_limit_is_named(self):
        b = book()
        r = b.work_batch(T, M, 10, cfg=cfg(), now=DAY, op_id="b1")
        self.assertEqual(r["worked"], 4)
        self.assertEqual(r["requested"], 10)
        self.assertEqual(r["stopped_reason"], "daily_shift_limit")

    def test_promotion_mid_batch_reprices_later_shifts(self):
        b = book(policy={"max_shifts_per_day": 10})
        record = b.state(T)["members"][M]
        record["career"]["shifts"] = 4
        record["career"]["xp"] = 50  # one shift: 5 shifts, lvl 4
        r = b.work_batch(T, M, 3, cfg=cfg(enforce_windows=False),
                         policy={"max_shifts_per_day": 10},
                         now=DAY, op_id="b1")
        self.assertTrue(r["ok"], r)
        self.assertEqual([p["id"] for p in r["promoted"]],
                         ["shop_assistant"])
        self.assertEqual(
            [(s["job"], s["shifts"]) for s in r["segments"]],
            [("errand_runner", 1), ("shop_assistant", 2)])
        # 30 + 45 + 45 gross; tax 1 + 2 + 2 to the council pool
        self.assertEqual((r["gross"], r["tax"], r["net"]),
                         (120, 5, 115))
        self.assertEqual(r["council_pool"], 5)
        self.assertEqual(r["job"]["id"], "shop_assistant")

    def test_pass_shift_limit_consumer_and_unbounded_all(self):
        b = book()
        # pass consumer limit overrides the careers default of 4
        r = b.work_batch(T, M, 10, cfg=cfg(enforce_windows=False),
                         shift_limit=35, now=DAY, op_id="b1")
        self.assertEqual(r["worked"], 10)
        self.assertEqual(r["daily_shift_limit"], 35)
        self.assertEqual(r["shifts_remaining"], 25)
        # unlimited pass: count works, "all" is refused by name
        b2 = book()
        unbounded = b2.work_batch(
            T, M, "all", cfg=cfg(enforce_windows=False),
            shift_limit=None, now=DAY, op_id="b1")
        self.assertEqual(unbounded["reason"], "batch_unbounded")
        counted = b2.work_batch(
            T, M, 3, cfg=cfg(enforce_windows=False),
            shift_limit=None, now=DAY, op_id="b2")
        self.assertEqual(counted["worked"], 3)
        self.assertIsNone(counted["shifts_remaining"])

    def test_daily_gross_cap_stops_batch_partially(self):
        b = book()
        r = b.work_batch(
            T, M, "all",
            cfg=cfg(enforce_windows=False,
                    daily_caps={"work": 40}),
            now=DAY, op_id="b1")
        self.assertEqual(r["worked"], 2)
        self.assertEqual(r["gross"], 40)
        self.assertTrue(r["capped"])
        self.assertEqual(r["stopped_reason"], "daily_cap")

    def test_single_shift_tax_pools_and_tenants_isolated(self):
        b = book()
        b.register(T2, M, "South", cfg=cfg(), now=DAY, op_id="r2")
        one = b.work_shift(T, M, cfg=cfg(), now=DAY, op_id="w1")
        self.assertEqual(one["council_pool"], 1)
        self.assertEqual(b.state(T2).get("council_pool", 0), 0)
        self.assertEqual(
            b.status(T2, M, cfg=cfg())["council_pool"], 0)

    def test_bad_count_and_locked_role_refuse(self):
        b = book()
        self.assertEqual(
            b.work_batch(T, M, 0, cfg=cfg(), now=DAY,
                         op_id="b0")["reason"], "bad_count")
        self.assertEqual(
            b.work_batch(T, M, "many", cfg=cfg(), now=DAY,
                         op_id="b1")["reason"], "bad_count")
        locked = b.work_batch(T, M, 2, "lead", cfg=cfg(), now=DAY,
                              op_id="b2")
        self.assertEqual(locked["reason"], "role_locked")

    def test_quest_events_for_work_batch(self):
        events, _ = department_quest_events(
            "arena_paycheck", ["work", "all"],
            {"ok": True, "worked": 35,
             "promoted": [{"id": "shop_assistant"}]})
        self.assertEqual(
            [(e["event"], e["amount"]) for e in events],
            [("work_shift", 35), ("promotion", 1)])
        reads, _ = department_quest_events(
            "arena_paycheck", [], {"ok": True})
        self.assertEqual(reads, [])


class PaycheckDoorTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        from nomorals.arena.engine import Arena
        self.arena = Arena(
            data_dir=os.path.join(self._tmp.name, "a"),
            economy_dir=os.path.join(self._tmp.name, "e"))
        from nomorals.arena.departments import resolve_departments
        self.hub = resolve_departments(arena=self.arena)

    def test_plain_door_pass_limit_and_dynamic_button(self):
        hub = self.hub
        reg = hub.dispatch("arena_register", T, M, [],
                           op_id="reg", now=DAY)
        self.assertTrue(reg["ok"], reg)
        # dynamic button: free pass = 35 shifts left today
        progress = hub.quest_progress(T, M, now=DAY)
        actions = hub._quest_actions(T, M, progress, now=DAY)
        button = next(a for a in actions
                      if a["id"] == "work_batch")
        self.assertEqual(button["command"], "arena_paycheck")
        self.assertEqual(button["args"], "work all")
        self.assertIn("35", button["label"])
        # plain door consumes the pass limit, not the default 4
        out = hub.dispatch("arena_paycheck", T, M,
                           ["work", "all"], op_id="work-1",
                           now=DAY)
        self.assertTrue(out["ok"], out)
        result = out["result"]
        self.assertEqual(result["worked"], 35)
        self.assertEqual(result["daily_shift_limit"], 35)
        self.assertGreater(result["council_pool"], 0)
        self.assertTrue(result["promoted"])
        # redelivery stands down; pool/pending do not double
        pool = hub.careers.state(T)["council_pool"]
        dupe = hub.dispatch("arena_paycheck", T, M,
                            ["work", "all"], op_id="work-1",
                            now=DAY)
        self.assertTrue(dupe.get("duplicate"))
        self.assertEqual(hub.careers.state(T)["council_pool"],
                         pool)
        # button gone once the day is worked out
        progress = hub.quest_progress(T, M, now=DAY)
        actions = hub._quest_actions(T, M, progress, now=DAY)
        self.assertNotIn("work_batch",
                         [a["id"] for a in actions])
        # usage door for a nonsense count
        bad = hub.dispatch("arena_paycheck", T, M,
                           ["work", "many"], op_id="work-2",
                           now=DAY)
        self.assertFalse(bad["ok"])
        self.assertIn("work", bad["reply"])

    def test_council_surface_exposes_council_pool(self):
        # Breaker: the careers council pool is connected to
        # the real council surface (arena_council), not just
        # buried in careers status; reader door is named and
        # tenant-isolated, member ids stay out of the view.
        hub = self.hub
        hub.dispatch("arena_register", T, M, [], op_id="reg",
                     now=DAY)
        out = hub.dispatch("arena_paycheck", T, M,
                           ["work", "all"], op_id="work-1",
                           now=DAY)
        self.assertTrue(out["ok"], out)
        pool = hub.careers.state(T)["council_pool"]
        self.assertGreater(pool, 0)
        reader = hub.careers.council_pool(T)
        self.assertEqual(reader["council_pool"], pool)
        self.assertGreaterEqual(
            reader["council_pool_ledger_entries"], 1)
        self.assertEqual(reader["council_pool_source"],
                         "paycheck_tax")
        self.assertNotIn(M, str(reader))
        for argv in ([], ["pool"], ["ledger"]):
            council = hub.dispatch("arena_council", T, M, argv,
                                   op_id=f"council-{argv}",
                                   now=DAY)
            self.assertTrue(council["ok"], council)
            self.assertEqual(
                council["result"]["council_pool"], pool)
            self.assertIn("council pool", council["reply"])
        # another tenant's council sees its own (empty) pool
        other = hub.dispatch("arena_council", T2, M, [],
                             op_id="council-other", now=DAY)
        self.assertEqual(other["result"]["council_pool"], 0)

    def test_explicit_tenant_cap_beats_pass_limit(self):
        found, limit = self.hub._pass_shift_limit(
            T, M, DAY, {"careers": {"max_shifts_per_day": 2}})
        self.assertTrue(found)
        self.assertEqual(limit, 2)


if __name__ == "__main__":
    unittest.main()
