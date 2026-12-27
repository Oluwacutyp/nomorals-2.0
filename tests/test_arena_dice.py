"""Dice table: the real leaf behind ``arena_dice``.

The Rich List card declared the intent and its Dice button
opened the casino floor labelled declared-only; these tests
pin the leaf that button now lands on: declared intent in
catalog/control/parity/WA/binding/departments, conserved
exactly-once multi-tenant economy on the casino house/ledger,
stake buttons, and the commit-reveal fair-RNG audit.

Fake legs only: injected ledger, arena state in tmp dirs, no
network, no live send.  Live tap proof on WA/TG remains owed
(parity degraded).  Arena total 162 -> 163 (+1 dice primary).
"""
from __future__ import annotations

import hashlib
import itertools
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TENANT = "whatsapp:group-alpha@g.us"
TENANT2 = "whatsapp:group-beta@g.us"
DAY = datetime(2026, 1, 5, 12,
               tzinfo=timezone.utc).timestamp()


def _ctx(tenant=TENANT, member="ada", message_id="",
         platform="whatsapp", admin=False):
    from nomorals.arena.binding import ArenaCommandContext
    return ArenaCommandContext(
        platform=platform,
        chat_id=tenant.split(":", 1)[1],
        chat_key=tenant, chat_kind="group",
        sender_id=member, is_group_admin=admin,
        message_id=message_id)


class _ArenaCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        from nomorals.arena.engine import Arena
        self.arena = Arena(
            data_dir=os.path.join(self._tmp.name, "a"),
            economy_dir=os.path.join(self._tmp.name, "e"))
        self._seq = 0

    def handle(self, kind, tail="", ctx=None, now=DAY):
        from nomorals.arena.binding import handle_arena_command
        if ctx is None:
            self._seq += 1
            ctx = _ctx(message_id=f"m{self._seq}")
        return handle_arena_command(
            kind, tail, ctx, arena=self.arena, now=now)

    def menu_text(self, text, ctx=None, now=DAY):
        from nomorals.arena.binding import handle_arena_menu_text
        if ctx is None:
            self._seq += 1
            ctx = _ctx(message_id=f"m{self._seq}")
        return handle_arena_menu_text(
            text, ctx, arena=self.arena, now=now)

    def hub(self):
        from nomorals.arena.departments import resolve_departments
        return resolve_departments(arena=self.arena)

    def fund(self, member="ada", amount=20000, tenant=TENANT):
        self.arena.economy.verify_member(tenant, member)
        self.arena.economy.award(
            tenant, member, amount, "test seed",
            op_id=f"seed:{tenant}:{member}")

    def fund_house(self, amount=100000, tenant=TENANT):
        self._seq += 1
        out = self.handle(
            "arena_casino", f"fund_house {amount}",
            ctx=_ctx(tenant=tenant, admin=True,
                     message_id=f"m{self._seq}"))
        self.assertTrue(out.ok, out.reply)


class CatalogPinningTests(_ArenaCase):
    def test_dice_catalog_pinned_everywhere(self):
        from nomorals.arena import binding, departments
        from nomorals.arena.dice import (
            DICE_COMMAND_INTENTS,
            catalog_entries,
            control_entries,
            dice_integrator_bundle,
            parity_cells,
        )
        from nomorals.social.chat import control, parity, wa_routes

        self.assertEqual(
            [e["name"] for e in DICE_COMMAND_INTENTS],
            ["arena_dice"])
        self.assertEqual(
            [e["name"] for e in catalog_entries()],
            ["arena_dice"])
        self.assertEqual(
            [e["kind"] for e in control_entries()],
            ["arena_dice"])
        self.assertEqual(list(departments.DICE_KINDS),
                         ["arena_dice"])
        self.assertEqual(list(binding.DICE_KINDS),
                         ["arena_dice"])
        self.assertEqual(list(control.ARENA_DICE_COMMANDS),
                         ["arena_dice"])
        self.assertEqual(list(wa_routes.ARENA_WA_DICE_COMMANDS),
                         ["arena_dice"])
        self.assertEqual(set(parity.ARENA_DICE_KINDS),
                         {"arena_dice"})
        bundle = dice_integrator_bundle()
        self.assertEqual(
            [e["name"] for e in bundle["catalog"]],
            ["arena_dice"])
        self.assertTrue(bundle["fake_legs"])
        cells = parity_cells()
        self.assertEqual(len(cells), 3)
        for cell in cells:
            self.assertEqual(
                cell["status"],
                "works" if cell["surface"] == "numbered"
                else "degraded")
        # arena totals: 162 before -> 163 after (+1 dice) -> 203 (carnival/guild/motion/saga/seasonal/deep, w57 repin)
        self.assertEqual(len(binding.ALL_ARENA_KINDS), 203)
        self.assertEqual(len(control.ARENA_ALL_COMMANDS), 203)
        self.assertEqual(len(parity.ARENA_ALL_KINDS), 203)
        self.assertEqual(
            len(wa_routes.ARENA_WA_ALL_COMMANDS), 203)
        self.assertEqual(
            len(departments.all_catalog_entries()), 203)
        self.assertIn("arena_dice", binding.ARENA_MENU_KINDS)
        self.assertIn("arena_dice", control.ARENA_MENU_COMMANDS)
        self.assertIn("arena_dice", parity.ARENA_MENU_KINDS)
        self.assertIn("arena_dice",
                      wa_routes.ARENA_WA_MENU_COMMANDS)
        self.assertEqual(binding.classify_arena_verb("dice"),
                         "arena_dice")
        self.assertEqual(
            binding.classify_arena_verb("dice_table"),
            "arena_dice")
        # neighbouring verbs never stolen
        self.assertEqual(binding.classify_arena_verb("casino"),
                         "arena_casino")
        self.assertEqual(binding.classify_arena_verb("slots"),
                         "arena_slots")
        self.assertIsNone(binding.classify_arena_verb("dicey"))

    def test_control_registry_public_scope(self):
        from nomorals.social.chat import control
        grouped = {k for _t, ks in control.LIST_GROUPS
                   for k in ks}
        self.assertIn("arena_dice", control.CONTROL_COMMANDS)
        self.assertIn("arena_dice", control.COMMAND_DETAILS)
        self.assertIn("arena_dice", control.LIST_ONELINERS)
        self.assertIn("arena_dice", grouped)
        self.assertIn("arena_dice", control.PUBLIC_COMMANDS)
        self.assertIn("arena_dice",
                      control.NON_STACKABLE_COMMANDS)
        self.assertEqual(control.command_scope("arena_dice"),
                         "public")
        self.assertEqual(control.command_scope("arena", "dice"),
                         "public")
        self.assertTrue(control.caller_may_run("arena_dice",
                                               False))
        parsed = control.parse_control("/arena_dice")
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.kind, "arena_dice")
        # stake taps (any stake id) are public-surface authority;
        # session + exactly-once enforce at dispatch
        self.assertTrue(control.callback_may_run(
            "arena:dice_high_37", False))
        self.assertTrue(control.callback_may_run(
            "arena:rich_list_dice", False))
        self.assertIn("/arena_dice",
                      control.list_catalog(public_only=True))

    def test_runtime_literal_dispatch_set_covers_dice(self):
        src = (REPO / "nomorals" / "agents" / "partner"
               / "runtime.py").read_text()
        self.assertIn('"arena_dice"', src)

    def test_parity_and_wa_cells(self):
        from nomorals.social.chat import parity, wa_routes
        matrix = parity.build_matrix()
        self.assertEqual(matrix.completeness_errors(), ())
        self.assertEqual(matrix.counts()["missing"], 0)
        dice = [c for c in matrix.cells
                if c.command == "arena_dice"]
        self.assertEqual(len(dice), len(matrix.surfaces))
        for cell in dice:
            if cell.verdict.value != "works":
                self.assertTrue(cell.remedy.strip(), cell)
        self.assertEqual(
            matrix.cell("arena_dice", "whatsapp-group")
            .verdict.value, "degraded")
        self.assertEqual(
            matrix.cell("arena_dice", "telegram-public")
            .verdict.value, "works")
        cells = wa_routes.arena_wa_dice_cells()
        self.assertEqual(len(cells), len(wa_routes.WA_ROUTES))
        route = wa_routes.arena_wa_route("arena_dice")
        self.assertEqual(route["render"],
                         "buttons_or_list+numbered")
        self.assertIsNotNone(route["route"])

    def test_rich_list_dice_button_lands_on_dice_leaf(self):
        from nomorals.arena import departments
        from nomorals.arena.card_delivery import rich_list_card_actions
        from nomorals.arena.rich_list import (
            RICH_LIST_ACTIONS,
            audit_rich_list,
            handle_rich_list_button,
        )
        from nomorals.arena.rich_list import catalog_entries as rich_catalog
        actions = {a["id"]: a
                   for a in rich_list_card_actions()}
        self.assertEqual(actions["rich_list_dice"]["command"],
                         "arena_dice")
        self.assertEqual(
            actions["rich_list_dice"]["target_status"],
            "existing")
        self.assertEqual(
            departments.DEPARTMENT_ACTIONS["rich_list_dice"],
            ("arena_dice", ""))
        spec = {a["id"]: a for a in RICH_LIST_ACTIONS}
        self.assertEqual(spec["rich_list_dice"]["command"],
                         "arena_dice")
        self.assertEqual(spec["rich_list_dice"]["target_status"],
                         "existing")
        tap = handle_rich_list_button("arena:rich_list_dice")
        self.assertEqual(tap["dispatch"]["command"],
                         "arena_dice")
        self.assertEqual(tap["target_status"], "existing")
        entry = {e["name"]: e for e in rich_catalog()}
        self.assertEqual(entry["arena_dice"]["target_status"],
                         "existing")
        self.assertEqual(
            audit_rich_list()["button_targets"]["rich_list_dice"],
            "existing")


class PriceTests(unittest.TestCase):
    def test_prices_exact_from_36_outcomes(self):
        from nomorals.arena.dice import dice_price, dice_prices, pick_wins
        outcomes = list(itertools.product(range(1, 7), repeat=2))
        self.assertEqual(len(outcomes), 36)
        for row in dice_prices():
            wins = sum(1 for dice in outcomes
                       if pick_wins(row["pick"], dice))
            self.assertEqual(row["win_outcomes"], wins, row)
            self.assertLess(row["rtp_pct"], 100, row)
            self.assertGreater(row["rtp_pct"], 90, row)
            self.assertGreater(row["house_edge_pct"], 0, row)
        self.assertEqual(dice_price("high")["payout_mult"], 2.32)
        self.assertEqual(dice_price("seven")["payout_mult"], 5.82)
        self.assertEqual(dice_price("total:2")["payout_mult"],
                         34.92)

    def test_parse_args_names_unknowns(self):
        from nomorals.arena.dice import parse_dice_args
        self.assertEqual(parse_dice_args([])["action"], "home")
        roll = parse_dice_args(["high", "50"])
        self.assertEqual((roll["action"], roll["pick"],
                          roll["stake"]), ("roll", "high", "50"))
        total = parse_dice_args(["total", "9", "25"])
        self.assertEqual(total["pick"], "total:9")
        self.assertEqual(parse_dice_args(["roll", "low", "10"])
                         ["pick"], "low")
        self.assertEqual(parse_dice_args(["banana"])["unknown"],
                         ["banana"])
        self.assertEqual(parse_dice_args(["high"])["unknown"],
                         ["<stake>"])
        self.assertEqual(
            parse_dice_args(["total", "13", "10"])["unknown"],
            ["total", "13", "10"])


class _FakeLedger:
    """Canonical-ledger stand-in: signed deltas, op-id
    exactly-once, optional credit-leg failure (fake leg)."""

    def __init__(self):
        self.balances = {}
        self.ops = set()
        self.fail_credits = False

    def seed(self, tenant, member, amount):
        self.balances[(tenant, member)] = amount

    def balance(self, tenant, member):
        return self.balances.get((tenant, member), 0)

    def __call__(self, tenant, member, delta, op_id, reason):
        if op_id in self.ops:
            return True
        if delta > 0 and self.fail_credits:
            return False
        if delta < 0 and self.balance(tenant, member) < -delta:
            return False
        self.ops.add(op_id)
        self.balances[(tenant, member)] = \
            self.balance(tenant, member) + delta
        return True


def _table(ledger=None):
    from nomorals.arena.casino import CasinoEngine
    from nomorals.arena.dice import DiceTable
    ledger = ledger or _FakeLedger()
    casino = CasinoEngine(seed="dice-test-seed", ledger=ledger,
                          balance_fn=ledger.balance)
    return DiceTable(casino), casino, ledger


class EconomyTests(unittest.TestCase):
    def test_conserved_across_rolls(self):
        table, casino, ledger = _table()
        ledger.seed(TENANT, "ada", 100000)
        casino.fund_house(TENANT, 100000, op_id="house-1")
        total_before = ledger.balance(TENANT, "ada") + \
            casino.export_state(TENANT)["house"]
        picks = ["high", "low", "seven", "doubles",
                 "total:9", "total:2"]
        for i in range(30):
            out = table.roll(TENANT, "ada", picks[i % len(picks)],
                             50, now=DAY + i, op_id=f"roll-{i}")
            self.assertTrue(out["ok"], out)
            self.assertEqual(out["net"],
                             out["payout"] - out["stake"])
            self.assertEqual(
                out["won"],
                out["payout"] > 0)
        state = casino.export_state(TENANT)
        self.assertEqual(
            ledger.balance(TENANT, "ada") + state["house"],
            total_before)
        self.assertEqual(state["house_stats"]["games"], 30)
        self.assertEqual(
            state["house_stats"]["wagered"]
            - state["house_stats"]["paid"],
            state["house"] - 100000)

    def test_exactly_once_and_multi_tenant(self):
        table, casino, ledger = _table()
        for tenant in (TENANT, TENANT2):
            ledger.seed(tenant, "ada", 10000)
            casino.fund_house(tenant, 50000,
                              op_id=f"house:{tenant}")
        first = table.roll(TENANT, "ada", "high", 50, now=DAY,
                           op_id="same-op")
        balance = ledger.balance(TENANT, "ada")
        replay = table.roll(TENANT, "ada", "high", 50, now=DAY,
                            op_id="same-op")
        self.assertTrue(replay.get("duplicate"))
        self.assertEqual(replay["dice"], first["dice"])
        self.assertEqual(ledger.balance(TENANT, "ada"), balance)
        # same op id in another tenant is its own roll
        other = table.roll(TENANT2, "ada", "high", 50, now=DAY,
                           op_id="same-op")
        self.assertTrue(other["ok"])
        self.assertFalse(other.get("duplicate"))
        self.assertEqual(
            casino.export_state(TENANT)["nonce"], 1)
        self.assertEqual(
            casino.export_state(TENANT2)["nonce"], 1)

    def test_failed_credit_leg_queues_pending_exactly_once(self):
        table, casino, ledger = _table()
        ledger.seed(TENANT, "ada", 100000)
        casino.fund_house(TENANT, 100000, op_id="house-1")
        ledger.fail_credits = True
        won = None
        for i in range(60):
            out = table.roll(TENANT, "ada", "high", 50,
                             now=DAY + i, op_id=f"pend-{i}")
            if out["won"]:
                won = out
                break
        self.assertIsNotNone(won)
        self.assertTrue(won["payout_pending"])
        state = casino.export_state(TENANT)
        pending = sum(p["amount"]
                      for p in state["pending_payouts"])
        self.assertEqual(pending, won["payout"])
        # conserved including the queue
        self.assertEqual(
            ledger.balance(TENANT, "ada") + state["house"]
            + pending, 200000)
        ledger.fail_credits = False
        paid = casino.retry_pending(TENANT, now=DAY + 100,
                                    op_id="retry-1")
        self.assertEqual(len(paid["paid"]), 1)
        balance = ledger.balance(TENANT, "ada")
        casino.retry_pending(TENANT, now=DAY + 101,
                             op_id="retry-2")
        self.assertEqual(ledger.balance(TENANT, "ada"), balance)
        self.assertEqual(
            casino.export_state(TENANT)["pending_payouts"], [])

    def test_refusals_before_debit_reveal_nothing(self):
        table, casino, ledger = _table()
        ledger.seed(TENANT, "ada", 20)
        # house empty: advertised win not payable
        out = table.roll(TENANT, "ada", "high", 10, now=DAY,
                         op_id="r-house")
        self.assertEqual(out["reason"],
                         "payout_exceeds_house_cap")
        casino.fund_house(TENANT, 100000, op_id="house-1")
        # insufficient funds
        out = table.roll(TENANT, "ada", "high", 50, now=DAY,
                         op_id="r-funds")
        self.assertEqual(out["reason"], "insufficient_funds")
        self.assertNotIn("dice", out)
        self.assertEqual(ledger.balance(TENANT, "ada"), 20)
        self.assertEqual(casino.export_state(TENANT)["nonce"], 0)
        # below min bet
        out = table.roll(TENANT, "ada", "high", 5, now=DAY,
                         op_id="r-min")
        self.assertEqual(out["reason"], "below_min_bet")

    def test_shared_limits_and_exclusion(self):
        table, casino, ledger = _table()
        ledger.seed(TENANT, "ada", 100000)
        casino.fund_house(TENANT, 100000, op_id="house-1")
        casino.set_limits(TENANT, "ada", daily_wager_cap=60,
                          now=DAY, op_id="lim-1")
        self.assertTrue(table.roll(
            TENANT, "ada", "high", 50, now=DAY,
            op_id="lim-roll-1")["ok"])
        out = table.roll(TENANT, "ada", "high", 50, now=DAY,
                         op_id="lim-roll-2")
        self.assertEqual(out["reason"], "daily_wager_cap")
        casino.self_exclude(TENANT, "bola", 1, now=DAY,
                            op_id="excl-1")
        ledger.seed(TENANT, "bola", 10000)
        out = table.roll(TENANT, "bola", "low", 50, now=DAY,
                         op_id="excl-roll")
        self.assertEqual(out["reason"], "self_excluded")


class FairRngTests(unittest.TestCase):
    def test_commit_reveal_verifies_every_roll(self):
        from nomorals.arena.dice import verify_dice
        table, casino, ledger = _table()
        ledger.seed(TENANT, "ada", 100000)
        casino.fund_house(TENANT, 100000, op_id="house-1")
        commitment = casino.commitment(TENANT, now=DAY)
        rolls = [table.roll(TENANT, "ada", pick, 50,
                            now=DAY + i, op_id=f"fair-{i}")
                 for i, pick in enumerate(
                     ["high", "seven", "doubles"])]
        audit = table.audit(TENANT, "ada", now=DAY)
        self.assertEqual(
            audit["commitment"]["seed_commitment"],
            commitment["seed_commitment"])
        self.assertEqual(len(audit["rolls"]), 3)
        epoch = commitment["epoch"]
        # reveal refused while the day is live
        early = casino.reveal_epoch(TENANT, epoch, now=DAY,
                                    op_id="reveal-early")
        self.assertEqual(early["reason"], "epoch_not_over")
        revealed = casino.reveal_epoch(
            TENANT, epoch, now=DAY + 86400, op_id="reveal-1")
        self.assertTrue(revealed["ok"], revealed)
        self.assertEqual(
            hashlib.sha256(revealed["seed"].encode())
            .hexdigest(), commitment["seed_commitment"])
        for roll in rolls:
            self.assertEqual(
                verify_dice(revealed["seed"], TENANT, "ada",
                            roll["nonce"]), roll["dice"])
            self.assertEqual(
                roll["audit"]["seed_commitment"],
                commitment["seed_commitment"])
        # play in the revealed epoch is refused, nothing moves
        balance = ledger.balance(TENANT, "ada")
        out = table.roll(TENANT, "ada", "high", 50, now=DAY,
                         op_id="fair-late")
        self.assertEqual(out["reason"], "epoch_revealed")
        self.assertEqual(ledger.balance(TENANT, "ada"), balance)


class HubDispatchTests(_ArenaCase):
    def test_home_roll_buttons_and_numbered_pick(self):
        self.fund()
        self.fund_house()
        home = self.handle("arena_dice")
        self.assertTrue(home.ok, home.reply)
        self.assertEqual(home.command, "arena_dice")
        self.assertIn("Dice table", home.reply)
        actions = home.result["menu_actions"]
        ids = [a["id"] for a in actions]
        self.assertIn("dice_high_50", ids)
        self.assertIn("dice_rules", ids)
        self.assertTrue(home.result["whatsapp"])
        self.assertTrue(home.result["telegram"])
        self.assertIn("1.", home.result["numbered"])
        # numbered pick 1 = High 50 stake tap
        before = self.arena.economy.balance(TENANT, "ada")
        house_before = self.hub().casino.export_state(
            TENANT)["house"]
        out = self.menu_text("1")
        self.assertTrue(out.ok, out.reply)
        self.assertEqual(out.command, "arena_dice")
        result = out.result
        self.assertEqual(result["pick"], "high")
        self.assertEqual(len(result["dice"]), 2)
        after = self.arena.economy.balance(TENANT, "ada")
        self.assertEqual(after - before,
                         result["payout"] - result["stake"])
        house_after = self.hub().casino.export_state(
            TENANT)["house"]
        self.assertEqual(house_after - house_before,
                         result["stake"] - result["payout"])

    def test_rich_list_card_dice_tap_lands_on_leaf(self):
        self.fund()
        self.fund_house()
        card = self.handle("arena_rich_list_card")
        self.assertTrue(card.ok, card.reply)
        out = self.menu_text("arena:rich_list_dice")
        self.assertIsNotNone(out)
        self.assertTrue(out.ok, out.reply)
        self.assertEqual(out.command, "arena_dice")
        self.assertIn("Dice table", out.reply)
        # casino floor Dice subverb lands on the same leaf
        floor = self.handle("arena_casino", "dice")
        self.assertEqual(floor.command, "arena_dice")
        self.assertIn("Dice table", floor.reply)

    def test_duplicate_message_and_expired_stake_tap(self):
        self.fund()
        self.fund_house()
        ctx = _ctx(message_id="dup-1")
        first = self.handle("arena_dice", "high 50", ctx=ctx)
        self.assertTrue(first.ok, first.reply)
        balance = self.arena.economy.balance(TENANT, "ada")
        replay = self.handle("arena_dice", "high 50", ctx=ctx)
        self.assertTrue(replay.result.get("duplicate")
                        or replay.duplicate)
        self.assertEqual(
            self.arena.economy.balance(TENANT, "ada"), balance)
        # expired session-bound stake tap: leaf, no money moves
        out = self.menu_text(
            "arena:dice_high_999",
            ctx=_ctx(member="bola", message_id="exp-1"))
        self.assertIsNotNone(out)
        self.assertEqual(out.command, "arena_dice")
        self.assertIn("Dice table", out.reply)
        self.assertEqual(
            self.arena.economy.balance(TENANT, "ada"), balance)

    def test_usage_rules_audit_in_words(self):
        self.fund()
        self.fund_house()
        usage = self.handle("arena_dice", "banana")
        self.assertFalse(usage.ok)
        self.assertIn("Usage:", usage.reply)
        self.assertIn("banana", usage.reply)
        rules = self.handle("arena_dice", "rules")
        self.assertTrue(rules.ok, rules.reply)
        self.assertIn("House edge 3.0%", rules.reply)
        self.assertIn("Exact total pays", rules.reply)
        audit = self.handle("arena_dice", "audit")
        self.assertTrue(audit.ok, audit.reply)
        self.assertIn("seed commitment", audit.reply)
        total = self.handle("arena_dice", "total 9 25")
        self.assertTrue(total.ok, total.reply)
        self.assertEqual(total.result["pick"], "total:9")


if __name__ == "__main__":
    unittest.main()
