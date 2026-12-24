"""Wave 34 builder B: Lagos Life canonical-ledger binding.

Lagos money through the arena GroupEconomy canonical ledger:
cash = wallet, savings = bank vault, system/till/escrow =
lagos:* ledger accounts, paired legs, exactly-once, conserved,
no standalone purse in bound state.

Isolated fakes only: GroupEconomy/Arena in tmp dirs, injected
clocks, no network, no live transport.
"""
import copy
import os
import tempfile
import unittest

from nomorals.arena.lagos_life import LagosLife
from nomorals.community.group_economy import GroupEconomy

T = "whatsapp:120363000001@g.us"
T2 = "telegram:-100200300"
M = "12345678901"
M2 = "10987654321"
NOW = 1767225600.0  # 2026-01-01 00:00 UTC
DAY = 86400.0
HOUR = 3600.0
CFG = {T: {"preset": "nigeria_gta",
           "lagos_life": {"world_float": 400000,
                          "starting_grant": 20000}},
       T2: {"preset": "london",
            "lagos_life": {"world_float": 100000,
                           "starting_grant": 3000}}}


class BoundCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.econ = GroupEconomy(os.path.join(self._tmp.name, "e"))
        self.life = LagosLife(copy.deepcopy(CFG), economy=self.econ)

    def supply(self, tenant=T):
        return sum(self.econ.balances(tenant).values())

    def lagos_entries(self, tenant=T):
        return [e for e in self.econ.ledger_entries(tenant)
                if (e.op_id or "").startswith("arena:lagos:")]


class BindingTests(BoundCase):
    def test_cash_is_wallet_savings_is_vault_no_purse(self):
        joined = self.life.join(T, M, now=NOW, op_id="j")
        self.assertTrue(joined["ok"], joined)
        self.assertEqual(self.econ.balance(T, M), 20000)
        self.assertEqual(self.life.balance(T, M),
                         {"cash": 20000, "savings": 0})
        dep = self.life.deposit(T, M, 5000, now=NOW, op_id="d1")
        self.assertTrue(dep["ok"], dep)
        self.assertEqual(self.econ.balance(T, M), 15000)
        self.assertEqual(self.econ.bank_balance(T, M), 5000)
        # Arena-side money is Lagos cash and vice versa: one purse.
        self.econ.wager_credit(T, M, 700, "arena prize",
                               op_id="arena:prize:1")
        self.assertEqual(self.life.balance(T, M)["cash"], 15700)
        spent = self.life.needs_action(T, M, "eat", now=NOW,
                                       op_id="eat1")
        self.assertTrue(spent["ok"], spent)
        self.assertEqual(self.econ.balance(T, M), 15700 - 35)
        # Snapshot state carries no balances at all.
        snap = self.life.snapshot()
        self.assertNotIn("accounts", snap[T])
        self.assertNotIn("minted", snap[T])
        self.assertTrue(snap[T]["money"]["seeded"])
        # Conservation from the canonical ledger itself.
        cons = self.life.conservation(T)
        self.assertTrue(cons["ok"], cons)
        self.assertEqual(cons["minted"], 400000)
        self.assertFalse(cons["standalone_purse"])
        self.assertEqual(cons["unpaired_ops"], [])

    def test_seed_exactly_once_across_instances(self):
        self.life.join(T, M, now=NOW, op_id="j1")
        self.life.join(T, M2, now=NOW, op_id="j2")
        snap = self.life.snapshot()
        fresh = LagosLife(copy.deepcopy(CFG), economy=self.econ)
        fresh.restore(snap)
        fresh.join(T, M, now=NOW, op_id="j3")
        seed_legs = [e for e in self.lagos_entries()
                     if ":seed:" in e.op_id]
        self.assertEqual(len(seed_legs), 7)
        self.assertEqual(sum(e.amount for e in seed_legs), 400000)
        # Grant paid once per citizen, never on rejoin.
        self.assertEqual(self.econ.balance(T, M), 20000)
        self.assertEqual(self.econ.balance(T, M2), 20000)
        self.assertEqual(self.supply(), 400000)

    def test_grant_not_repaid_after_lost_snapshot(self):
        self.life.join(T, M, now=NOW, op_id="j1")
        # Snapshot lost entirely: a fresh department over the
        # same ledger re-creates the citizen record but the
        # deterministic grant leg stands.
        fresh = LagosLife(copy.deepcopy(CFG), economy=self.econ)
        fresh.join(T, M, now=NOW, op_id="j-other")
        self.assertEqual(self.econ.balance(T, M), 20000)
        self.assertTrue(fresh.conservation(T)["ok"])

    def test_tenant_isolation_on_one_ledger_store(self):
        self.life.join(T, M, now=NOW, op_id="j")
        self.life.join(T2, M, now=NOW, op_id="j")
        self.life.deposit(T, M, 1000, now=NOW, op_id="d")
        self.assertEqual(self.life.balance(T, M)["savings"], 1000)
        self.assertEqual(self.life.balance(T2, M),
                         {"cash": 3000, "savings": 0})
        self.assertTrue(self.life.conservation(T)["ok"])
        self.assertTrue(self.life.conservation(T2)["ok"])
        self.assertEqual(self.supply(T), 400000)
        self.assertEqual(self.supply(T2), 100000)


class ExactlyOnceTests(BoundCase):
    def test_duplicate_conflict_and_op_id_required(self):
        self.life.join(T, M, now=NOW, op_id="j")
        first = self.life.deposit(T, M, 400, now=NOW, op_id="d1")
        again = self.life.deposit(T, M, 400, now=NOW, op_id="d1")
        self.assertTrue(first["ok"])
        self.assertTrue(again["duplicate"])
        self.assertEqual(self.econ.bank_balance(T, M), 400)
        conflict = self.life.withdraw(T, M, 400, now=NOW,
                                      op_id="d1")
        self.assertEqual(conflict["reason"], "op_id_conflict")
        # Bound money movement without an op id never reaches
        # the ledger (tick_hooks binding discipline).
        before = len(self.econ.ledger_entries(T))
        refused = self.life.deposit(T, M, 10, now=NOW)
        self.assertEqual(refused["reason"], "op_id_required")
        self.assertEqual(len(self.econ.ledger_entries(T)), before)
        self.assertEqual(self.econ.bank_balance(T, M), 400)

    def test_refusal_commits_no_legs(self):
        self.life.join(T, M, now=NOW, op_id="j")
        before = len(self.econ.ledger_entries(T))
        bad = self.life.deposit(T, M, 999999, now=NOW, op_id="big")
        self.assertEqual(bad["reason"], "insufficient_funds")
        good = self.life.market(T, M)["goods"][0]
        bad2 = self.life.buy_good(T, M, good["id"], 100000,
                                  now=NOW, op_id="buy-big")
        self.assertFalse(bad2["ok"])
        self.assertEqual(len(self.econ.ledger_entries(T)), before)
        self.assertEqual(self.econ.balance(T, M), 20000)
        self.assertEqual(
            self.life.status(T, M, now=NOW)["inventory"], {})

    def test_crash_replay_after_lost_receipt_moves_money_once(self):
        self.life.join(T, M, now=NOW, op_id="j")
        self.life.apply_career(T, M, "tech", now=NOW, op_id="a")
        pre = self.life.snapshot()  # persisted before the shift
        shift = self.life.work_shift(T, M, now=NOW, op_id="w1")
        self.assertTrue(shift["ok"], shift)
        wallet = self.econ.balance(T, M)
        # Crash after ledger commit, before snapshot persist:
        # redelivery replays against the pre-op state.
        fresh = LagosLife(copy.deepcopy(CFG), economy=self.econ)
        fresh.restore(pre)
        replay = fresh.work_shift(T, M, now=NOW, op_id="w1")
        self.assertTrue(replay["ok"], replay)
        self.assertEqual(replay["net"], shift["net"])
        self.assertEqual(replay["balance"]["cash"], wallet)
        self.assertEqual(self.econ.balance(T, M), wallet)
        self.assertEqual(
            fresh.status(T, M, now=NOW)["career"]["track_shifts"],
            1)
        self.assertTrue(fresh.conservation(T)["ok"])
        self.assertEqual(self.supply(), 400000)

    def test_commit_failure_is_retryable_and_finishes_legs(self):
        class FlakyEconomy(GroupEconomy):
            def __init__(self, *a):
                super().__init__(*a)
                self.failures = 1
                self.lagos_moves = 0

            def _move(self, *a, **kw):
                if kw.get("op_id", "").startswith("arena:lagos:") \
                        and ":op:work:" in kw["op_id"]:
                    self.lagos_moves += 1
                    if self.lagos_moves == 2 and self.failures:
                        self.failures -= 1
                        return False  # tax leg fails mid-commit
                return super()._move(*a, **kw)

        econ = FlakyEconomy(os.path.join(self._tmp.name, "flaky"))
        life = LagosLife(copy.deepcopy(CFG), economy=econ)
        life.join(T, M, now=NOW, op_id="j")
        life.apply_career(T, M, "tech", now=NOW, op_id="a")
        failed = life.work_shift(T, M, now=NOW, op_id="w1")
        self.assertFalse(failed["ok"], failed)
        self.assertEqual(failed["reason"], "ledger_commit_failed")
        self.assertTrue(failed["retryable"])
        # Same op_id retry finishes the remaining leg; the net
        # wage leg already in the ledger is not paid twice.
        retried = life.work_shift(T, M, now=NOW, op_id="w1")
        self.assertTrue(retried["ok"], retried)
        self.assertEqual(econ.balance(T, M),
                         20000 + retried["net"])
        self.assertEqual(
            econ.balance(T, "lagos:treasury"),
            100000 - 20000 + retried["tax"])
        self.assertTrue(life.conservation(T)["ok"])
        self.assertEqual(sum(econ.balances(T).values()), 400000)


class TickAndConservationTests(BoundCase):
    def test_advance_day_keyed_exactly_once(self):
        self.life.join(T, M, now=NOW, op_id="j")
        self.life.deposit(T, M, 10000, now=NOW, op_id="d")
        pre = self.life.snapshot()
        tick = self.life.advance(T, now=NOW + DAY, op_id="slot-1")
        self.assertEqual(len(tick["settled_days"]), 1)
        self.assertGreater(tick["rent"], 0)
        self.assertGreater(tick["interest"], 0)
        self.assertTrue(tick["conservation"]["ok"], tick)
        balances = dict(self.econ.balances(T))
        # Duplicate firing under a new slot settles nothing.
        again = self.life.advance(T, now=NOW + DAY, op_id="slot-2")
        self.assertEqual(again["settled_days"], [])
        self.assertEqual(dict(self.econ.balances(T)), balances)
        # Lost snapshot + new slot: the day re-settles in state
        # but day-keyed ledger legs dedupe every payment.
        fresh = LagosLife(copy.deepcopy(CFG), economy=self.econ)
        fresh.restore(pre)
        replay = fresh.advance(T, now=NOW + DAY, op_id="slot-3")
        self.assertEqual(len(replay["settled_days"]), 1)
        self.assertEqual(dict(self.econ.balances(T)), balances)
        self.assertTrue(fresh.conservation(T)["ok"])
        self.assertEqual(self.supply(), 400000)

    def test_rich_sequence_conserved_on_canonical_ledger(self):
        life = self.life
        life.join(T, M, now=NOW, op_id="j1")
        life.join(T, M2, now=NOW, op_id="j2")
        life.apply_career(T, M, "trade", now=NOW, op_id="a")
        life.work_shift(T, M, now=NOW, op_id="w")
        board = life.gig_board(T, M, now=NOW)
        gig = next(g for g in board["gigs"]
                   if g["min_skill_level"] == 0)
        life.do_gig(T, M, gig["id"], now=NOW, op_id="g")
        posted = life.post_gig(T, M, "Move sofa", 300, now=NOW,
                               op_id="pg")
        life.take_posted_gig(T, M2, posted["gig"]["id"], now=NOW,
                             op_id="tg")
        good = life.market(T, M)["goods"][0]
        life.buy_good(T, M, good["id"], 3, now=NOW, op_id="b")
        life.sell_good(T, M, good["id"], 3, now=NOW + HOUR,
                       op_id="s")
        life.move_home(T, M, "room", now=NOW, op_id="mh")
        biz = life.found_business(T, M, "food_stall", "Mama Put",
                                  now=NOW, op_id="fb")
        self.assertTrue(biz["ok"], biz)
        life.hire_staff(T, M, 1, now=NOW, op_id="hs")
        life.serve_business(T, M, now=NOW, op_id="sv")
        life.collect_till(T, M, now=NOW, op_id="ct")
        here = life.status(T, M2, now=NOW)["district"]
        target = next(d for d in life.transport(T)["districts"]
                      if d["id"] != here)
        life.ride(T, M2, target["name"], now=NOW, op_id="ride")
        bond = life.buy_bond(T, M, 2000, 7, now=NOW, op_id="bond")
        life.redeem_bond(T, M, bond["bond"]["id"],
                         now=NOW + 8 * DAY, op_id="red")
        tick = life.advance(T, now=NOW + DAY, op_id="tick1")
        self.assertTrue(tick["ok"], tick)
        cons = life.conservation(T)
        self.assertTrue(cons["ok"], cons)
        self.assertEqual(cons["minted"], 400000)
        self.assertEqual(cons["accounts_total"], 400000)
        self.assertEqual(self.supply(), 400000)
        # Every transfer leg is a paired lagos-kind entry.
        kinds = {e.kind for e in self.lagos_entries()
                 if ":seed:" not in e.op_id}
        self.assertEqual(kinds, {"lagos"})

    def test_bank_blacklist_refuses_deposit_interest_to_cash(self):
        class BlacklistEconomy(GroupEconomy):
            def bank_blacklist(self, group_id, member, *,
                               now=None):
                if member == M:
                    return {"case_id": "case-1", "until": NOW + DAY}
                return None

        econ = BlacklistEconomy(os.path.join(self._tmp.name, "bl"))
        life = LagosLife(copy.deepcopy(CFG), economy=econ)
        life.join(T, M, now=NOW, op_id="j")
        # Pre-existing vault balance (arena-side) earns interest;
        # explicit Lagos deposit into the blacklisted vault is
        # refused by name and moves nothing.
        econ.wager_credit(T, f"bank:{M}", 10000, "vault seed",
                          op_id="vault-seed")
        dep = life.deposit(T, M, 100, now=NOW, op_id="d1")
        self.assertEqual(dep["reason"], "bank_blacklisted")
        self.assertEqual(econ.balance(T, M), 20000)
        wallet_before = econ.balance(T, M)
        tick = life.advance(T, now=NOW + DAY, op_id="tick1")
        self.assertTrue(tick["ok"], tick)
        self.assertGreater(tick["interest"], 0)
        # Interest landed in cash (rent left cash too); vault
        # received nothing.
        self.assertEqual(econ.bank_balance(T, M), 10000)
        self.assertEqual(econ.balance(T, M),
                         wallet_before - tick["rent"]
                         + tick["interest"])


class MigrationAndWiringTests(BoundCase):
    def test_legacy_purse_migrates_exactly_once(self):
        legacy = LagosLife(copy.deepcopy(CFG))  # standalone mirror
        legacy.join(T, M, now=NOW, op_id="j")
        legacy.deposit(T, M, 3000, now=NOW, op_id="d")
        legacy.needs_action(T, M, "eat", now=NOW, op_id="eat")
        cash = legacy.balance(T, M)["cash"]
        snap = legacy.snapshot()
        self.assertIn("accounts", snap[T])
        bound = LagosLife(copy.deepcopy(CFG), economy=self.econ)
        bound.restore(snap)
        self.assertEqual(self.econ.balance(T, M), cash)
        self.assertEqual(self.econ.bank_balance(T, M), 3000)
        self.assertNotIn("accounts", bound.snapshot()[T])
        cons = bound.conservation(T)
        self.assertTrue(cons["ok"], cons)
        self.assertEqual(cons["minted"], 400000)
        self.assertEqual(cons["accounts_total"], 400000)
        # Restoring the same legacy snapshot again (crash before
        # the migrated snapshot persisted) mints nothing twice.
        again = LagosLife(copy.deepcopy(CFG), economy=self.econ)
        again.restore(snap)
        self.assertEqual(self.econ.balance(T, M), cash)
        self.assertEqual(self.supply(), 400000)
        # And the migrated citizen keeps playing on the ledger.
        dep = bound.deposit(T, M, 500, now=NOW, op_id="d2")
        self.assertTrue(dep["ok"], dep)
        self.assertEqual(self.econ.bank_balance(T, M), 3500)

    def test_arena_departments_binding_report_proves_binding(self):
        from nomorals.arena.engine import Arena
        from nomorals.arena.tick_hooks import build_departments
        arena = Arena(data_dir=os.path.join(self._tmp.name, "a"),
                      economy_dir=os.path.join(self._tmp.name, "e2"))
        departments = build_departments(arena)
        self.assertIs(departments.life.economy, arena.economy)
        departments.life.join(T, M, now=NOW, op_id="j")
        report = departments.binding_report()
        self.assertTrue(report["life_bound"], report)
        self.assertTrue(report["life_economy_shared"], report)
        self.assertTrue(report["life_no_standalone_purse"], report)
        self.assertEqual(arena.economy.balance(T, M), 2000)

    def test_hub_no_message_id_still_serves_money_ops(self):
        from nomorals.arena.departments import DepartmentHub
        from nomorals.arena.engine import Arena
        arena = Arena(data_dir=os.path.join(self._tmp.name, "a3"),
                      economy_dir=os.path.join(self._tmp.name, "e3"))
        hub = DepartmentHub(arena)
        # No platform message id: each dispatch is a distinct
        # operation (never false-deduped, never refused).
        for _ in range(2):
            out = hub.dispatch("arena_life_bank", T, M,
                               ["deposit", "100"], now=NOW)
            self.assertTrue(out["result"]["ok"], out)
        self.assertEqual(arena.economy.bank_balance(T, M), 200)
        # With an id, redelivery dedupes at the hub.
        hub.dispatch("arena_life_bank", T, M, ["deposit", "50"],
                     op_id="msg-1", now=NOW)
        dup = hub.dispatch("arena_life_bank", T, M,
                           ["deposit", "50"], op_id="msg-1",
                           now=NOW)
        self.assertTrue(dup["duplicate"])
        self.assertEqual(arena.economy.bank_balance(T, M), 250)

    def test_collect_crash_replay_heals_from_applied_legs(self):
        life = self.life
        life.join(T, M, now=NOW, op_id="j")
        life.found_business(T, M, "food_stall", "Mama Put",
                            now=NOW, op_id="fb")
        life.serve_business(T, M, now=NOW, op_id="sv")
        pre = life.snapshot()
        collected = life.collect_till(T, M, now=NOW, op_id="ct")
        self.assertTrue(collected["ok"], collected)
        self.assertGreater(collected["collected"], 0)
        wallet = self.econ.balance(T, M)
        fresh = LagosLife(copy.deepcopy(CFG), economy=self.econ)
        fresh.restore(pre)
        replay = fresh.collect_till(T, M, now=NOW, op_id="ct")
        self.assertTrue(replay["ok"], replay)
        self.assertEqual(replay["collected"],
                         collected["collected"])
        self.assertEqual(self.econ.balance(T, M), wallet)
        self.assertTrue(fresh.conservation(T)["ok"])

    def test_unbound_mirror_still_stands_alone(self):
        life = LagosLife(copy.deepcopy(CFG))
        life.join(T, M, now=NOW, op_id="j")
        dep = life.deposit(T, M, 100, now=NOW)  # no op_id: mirror
        self.assertTrue(dep["ok"], dep)
        self.assertTrue(life.conservation(T)["ok"])
        self.assertFalse(life.conservation(T)["bound"])


if __name__ == "__main__":
    unittest.main()
