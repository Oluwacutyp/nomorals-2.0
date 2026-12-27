"""Convergence lane: empire + floor canonical ledger, one
bank door/rule, one balance snapshot, bunker naming.

No second money supply: bound empire/floor pocket, Personal
Vault bank and treasury are mirrors of the one GroupEconomy
ledger; legacy balances migrate exactly once; a blacklisted
vault claim is held named and lands when the blacklist
lifts; dirty-money deposit and frozen-vault withdraw refuse
at every door; the treasury card counts bank once; Shelter
Bunker / Diamond Strongroom / Fallout Shelter are three
named things, old ids alias.
"""
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

from nomorals.arena.departments import DepartmentHub
from nomorals.arena.empire import EmpireWorld
from nomorals.arena.engine import Arena
from nomorals.arena.septorch_floor import Floor
from nomorals.community.group_economy import GroupEconomy

T = "whatsapp:converge"
DAY = datetime(2026, 1, 5, 12,
               tzinfo=timezone.utc).timestamp()


class ConvergenceTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.eco = GroupEconomy(self.dir / "econ")

    def test_empire_legacy_migrates_exactly_once(self):
        w = EmpireWorld()
        w.grant(T, "ada", 1000, op_id="g1", now=DAY)
        w.deposit(T, "ada", "half", op_id="d1", now=DAY)
        w.bind_economy(self.eco)
        self.assertEqual(self.eco.balance(T, "ada"), 500)
        self.assertEqual(self.eco.bank_balance(T, "ada"), 500)
        # Rebind same economy + fresh world over migrated
        # state: nothing migrates twice.
        w.bind_economy(self.eco)
        w2 = EmpireWorld(w.state)
        w2.bind_economy(self.eco)
        self.assertEqual(self.eco.balance(T, "ada"), 500)
        self.assertEqual(self.eco.bank_balance(T, "ada"), 500)
        bal = w2.balance(T, "ada")
        self.assertTrue(bal["canonical"])
        self.assertEqual(bal["safe"], bal["locked"],
                         bal["bank"])
        self.assertEqual(bal["total"], 1000)

    def test_empire_bound_ops_journal_to_ledger(self):
        self.eco.verify_member(T, "ada")
        self.eco.award(T, "ada", 5000, "fund", op_id="f1",
                       now=DAY)
        w = EmpireWorld(economy=self.eco)
        # Canonical money is empire money, no grant needed.
        self.assertEqual(w.balance(T, "ada")["wallet"], 5000)
        out = w.deposit(T, "ada", "all", op_id="d1", now=DAY)
        self.assertTrue(out["ok"])
        self.assertEqual(self.eco.balance(T, "ada"), 0)
        self.assertEqual(self.eco.bank_balance(T, "ada"), 5000)
        dup = w.deposit(T, "ada", "all", op_id="d1", now=DAY)
        self.assertTrue(dup["duplicate"])
        self.assertEqual(self.eco.bank_balance(T, "ada"), 5000)
        work = w.work(T, "ada", op_id="w1", now=DAY)
        self.assertTrue(work["ok"], work)
        self.assertGreater(self.eco.balance(T, "ada"), 0)
        self.assertTrue(w.audit_conservation()["ok"])
        self.assertTrue(w.audit_conservation()["canonical"])

    def test_empire_blacklist_refuses_deposit(self):
        self.eco.verify_member(T, "ada")
        self.eco.award(T, "ada", 1000, "fund", op_id="f1",
                       now=DAY)
        self.eco.open_heist_case(
            T, heist_id="h1",
            target={"kind": "bank", "id": "b1"},
            crew=["ada"],
            leader="ada",
            evidence={}, now=DAY)
        # Force an active blacklist window on the case book.
        book = self.eco._load_cases(T)
        for case in book["cases"].values():
            case["offenders"]["ada"]["blacklist_until"] = \
                DAY + 3600
        self.eco._save_cases(T, book)
        w = EmpireWorld(economy=self.eco)
        out = w.deposit(T, "ada", 100, op_id="d1", now=DAY)
        self.assertFalse(out["ok"])
        self.assertEqual(out["reason"], "bank_blacklisted")
        self.assertEqual(self.eco.balance(T, "ada"), 1000)
        self.assertEqual(self.eco.bank_balance(T, "ada"), 0)

    def test_floor_bound_wallet_and_bank_canonical(self):
        floor = Floor(self.dir / "floor", economy=self.eco)
        floor.dispatch(T, "ada", "grant", ["1000"],
                       role="group_admin", now=DAY, op_id="g1")
        self.assertEqual(self.eco.balance(T, "ada"), 1000)
        out = floor.dispatch(T, "ada", "safe",
                             ["deposit", "half"], now=DAY + 1,
                             op_id="d1")
        self.assertTrue(out["ok"], out)
        self.assertEqual(self.eco.balance(T, "ada"), 500)
        self.assertEqual(self.eco.bank_balance(T, "ada"), 500)
        wallet = floor.dispatch(T, "ada", "wallet", [],
                                now=DAY + 2)["result"]
        self.assertTrue(wallet["canonical"])
        self.assertEqual(wallet["safe"], wallet["bank"])
        self.assertEqual(wallet["total"], 1000)

    def test_floor_legacy_migrates_exactly_once(self):
        floor = Floor(self.dir / "floor")
        floor.dispatch(T, "ada", "grant", ["800"],
                       role="group_admin", now=DAY, op_id="g1")
        floor.dispatch(T, "ada", "deposit", ["300"],
                       now=DAY + 1, op_id="d1")
        bound = Floor(self.dir / "floor", economy=self.eco)
        bound.dispatch(T, "ada", "wallet", [], now=DAY + 2)
        self.assertEqual(self.eco.balance(T, "ada"), 500)
        self.assertEqual(self.eco.bank_balance(T, "ada"), 300)
        again = Floor(self.dir / "floor", economy=self.eco)
        again.dispatch(T, "ada", "wallet", [], now=DAY + 3)
        self.assertEqual(self.eco.balance(T, "ada"), 500)
        self.assertEqual(self.eco.bank_balance(T, "ada"), 300)

    def test_hub_one_snapshot_and_bank_rule(self):
        arena = Arena(data_dir=self.dir / "arena",
                      economy_dir=self.dir / "econ2")
        arena.economy.verify_member(T, "ada")
        arena.economy.award(T, "ada", 200000, "fund",
                            op_id="f1", now=DAY)
        hub = DepartmentHub(arena)
        self.assertTrue(hub.empire.bound)
        out = hub.dispatch("arena_empire_safe", T, "ada",
                           ["deposit", "5000"], op_id="e1",
                           now=DAY)
        self.assertTrue(out["ok"], out)
        self.assertEqual(
            arena.economy.bank_balance(T, "ada"), 5000)
        card = hub.treasury_card(T, "ada", now=DAY)
        snap = card["treasury_card"]["snapshot"]
        ids = {s["id"] for s in snap["sections"]}
        self.assertNotIn("empire_vault", ids)
        self.assertEqual(snap["net_worth"], 200000)
        # Frozen vault binds empire + engine doors alike.
        frozen = hub.vaults.freeze_account(
            T, "admin1", "group_admin", "ada", "safe",
            reason="test freeze", now=DAY, op_id="fr1")
        self.assertTrue(frozen.get("ok", True), frozen)
        refused = hub.dispatch("arena_empire_safe", T, "ada",
                               ["withdraw", "100"],
                               op_id="e2", now=DAY)
        self.assertFalse(refused["ok"], refused)
        self.assertEqual(
            arena.economy.bank_balance(T, "ada"), 5000)
        engine_out = arena.withdraw(T, "ada", 100, now=DAY,
                                    op_id="eng1")
        self.assertFalse(engine_out.get("ok", True),
                         engine_out)
        self.assertEqual(
            arena.economy.bank_balance(T, "ada"), 5000)

    def _blacklist(self, member, until):
        self.eco.open_heist_case(
            T, heist_id=f"h-{member}-{until}",
            target={"kind": "bank", "id": "b1"},
            crew=[member], leader=member,
            evidence={}, now=DAY)
        book = self.eco._load_cases(T)
        for case in book["cases"].values():
            if member in case["offenders"]:
                case["offenders"][member][
                    "blacklist_until"] = until
        self.eco._save_cases(T, book)

    def test_held_vault_claim_lands_when_blacklist_lifts(self):
        w = EmpireWorld()
        w.grant(T, "ada", 1000, op_id="g1", now=DAY)
        w.deposit(T, "ada", "half", op_id="d1", now=DAY)
        self._blacklist("ada", time.time() + 3600)
        w.bind_economy(self.eco)
        bal = w.balance(T, "ada")
        self.assertEqual(bal["wallet"], 500)
        self.assertEqual(bal["bank"], 0)
        self.assertEqual(bal["vault_held"], 500)
        self.assertEqual(self.eco.treasury_balance(T), 500)
        self._blacklist("ada", time.time() - 1)
        bal = w.balance(T, "ada")
        self.assertEqual(bal["bank"], 500)
        self.assertEqual(bal["vault_held"], 0)
        self.assertEqual(self.eco.treasury_balance(T), 0)
        # Release is exactly once.
        self.assertEqual(w.balance(T, "ada")["bank"], 500)

    def test_dirty_gate_refuses_empire_deposit(self):
        self.eco.verify_member(T, "ada")
        self.eco.award(T, "ada", 1000, "fund", op_id="f1",
                       now=DAY)
        gate = lambda t, m, verb, amount: (  # noqa: E731
            {"reason": "dirty_money", "clean": 100,
             "reply": "only clean"} if verb == "deposit"
            and amount > 100 else None)
        w = EmpireWorld(economy=self.eco, bank_gate=gate)
        out = w.deposit(T, "ada", 500, op_id="d1", now=DAY)
        self.assertFalse(out["ok"])
        self.assertEqual(out["reason"], "dirty_money")
        self.assertEqual(self.eco.bank_balance(T, "ada"), 0)
        ok = w.deposit(T, "ada", 100, op_id="d2", now=DAY)
        self.assertTrue(ok["ok"])
        self.assertEqual(self.eco.bank_balance(T, "ada"), 100)

    def test_bunker_naming_three_things(self):
        w = EmpireWorld()
        w.grant_diamonds(T, "ada", 5, op_id="gd1")
        out = w.bunker_stash(T, "ada", 3, op_id="b1")
        self.assertIn("Diamond Strongroom", out["reply"])
        self.assertEqual(out["strongroom_diamonds"], 3)
        self.assertEqual(out["bunker_diamonds"], 3)
        alias = w.strongroom_stash(T, "ada", -1, op_id="b2")
        self.assertEqual(alias["strongroom_diamonds"], 2)
        routed = w.dispatch(T, "ada", "strongroom",
                            args={"diamonds": -1}, op_id="b3")
        self.assertEqual(routed["strongroom_diamonds"], 1)
        from nomorals.arena.departments import _BY_NAME
        self.assertIn("Shelter Bunker",
                      _BY_NAME["arena_bunker"]["blurb"])
        self.assertIn("Diamond Strongroom",
                      _BY_NAME["arena_empire_bunker"]["blurb"])


if __name__ == "__main__":
    unittest.main()
