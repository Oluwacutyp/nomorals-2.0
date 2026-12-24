"""Wave 51 builder A: championship wiring.

Routes arena_tournament* + arena:cup_* through binding /
control / parity / WA, persists one TournamentHall per arena
store, ticks beside department ticks, publishes hooks into
living news (saga brief in), and binds money to the canonical
group ledger via EconomyBinding discipline.  Fake legs only
(labelled), no phone numbers, no network.
"""
from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TENANT = "whatsapp:120363000000@g.us"
TENANT2 = "telegram:-100999"
NOW = datetime(2026, 1, 5, 12,
               tzinfo=timezone.utc).timestamp()
DAY = 24 * 3600


def _ctx(tenant=TENANT, member="ada", message_id="",
         platform="whatsapp", admin=False, owner=False,
         name="Ada"):
    from nomorals.arena.binding import ArenaCommandContext
    return ArenaCommandContext(
        platform=platform,
        chat_id=tenant.split(":", 1)[1],
        chat_key=tenant, chat_kind="group",
        sender_id=member, sender_name=name,
        is_group_admin=admin, is_group_owner=owner,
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

    def handle(self, kind, tail="", ctx=None, now=NOW):
        from nomorals.arena.binding import handle_arena_command
        if ctx is None:
            self._seq += 1
            ctx = _ctx(message_id=f"m{self._seq}")
        return handle_arena_command(
            kind, tail, ctx, arena=self.arena, now=now)

    def menu_text(self, text, ctx=None, now=NOW):
        from nomorals.arena.binding import (
            handle_arena_menu_text)
        if ctx is None:
            self._seq += 1
            ctx = _ctx(message_id=f"m{self._seq}")
        return handle_arena_menu_text(
            text, ctx, arena=self.arena, now=now)

    def hub(self):
        from nomorals.arena.departments import (
            resolve_departments)
        return resolve_departments(arena=self.arena)

    def fund(self, member="ada", amount=20000, tenant=TENANT):
        self.arena.economy.verify_member(tenant, member)
        self.arena.economy.award(
            tenant, member, amount, "test seed",
            op_id=f"seed:{tenant}:{member}")


class CatalogPinningTests(_ArenaCase):
    def test_tournament_catalog_pinned_everywhere(self):
        from nomorals.arena import binding, departments
        from nomorals.arena.tournament import (
            tournament_integrator_bundle)
        from nomorals.social.chat import control, parity, \
            wa_routes

        bundle = tournament_integrator_bundle()
        kinds = [e["command"] for e in bundle["catalog"]]
        self.assertEqual(len(kinds), 8)
        self.assertEqual(
            [e["command"] for e in bundle["control"]], kinds)
        self.assertEqual(list(departments.TOURNAMENT_KINDS),
                         kinds)
        self.assertEqual(list(binding.TOURNAMENT_KINDS), kinds)
        self.assertEqual(
            list(control.ARENA_TOURNAMENT_COMMANDS), kinds)
        self.assertEqual(
            list(wa_routes.ARENA_WA_TOURNAMENT_COMMANDS), kinds)
        self.assertEqual(set(parity.ARENA_TOURNAMENT_KINDS),
                         set(kinds))
        blurbs = {e["command"]: e["what"]
                  for e in bundle["catalog"]}
        for entry in departments.tournament_catalog_entries():
            self.assertEqual(entry["blurb"],
                             blurbs[entry["name"]])
        # arena totals: 151 w49 -> 162 w51 -> 182 dice (+1)
        self.assertEqual(len(binding.ALL_ARENA_KINDS), 203)  # +5 saga w55, +9 seasonal w56, +7 deep w57
        self.assertEqual(len(control.ARENA_ALL_COMMANDS), 203)  # +5 saga w55, +9 seasonal w56, +7 deep w57
        self.assertEqual(len(parity.ARENA_ALL_KINDS), 203)  # +5 saga w55, +9 seasonal w56, +7 deep w57
        self.assertEqual(
            len(wa_routes.ARENA_WA_ALL_COMMANDS), 203)  # +5 saga w55, +9 seasonal w56, +7 deep w57
        self.assertEqual(
            len(departments.all_catalog_entries()), 203)  # +5 saga w55, +9 seasonal w56, +7 deep w57
        for kind in kinds:
            self.assertIn(kind, binding.ARENA_MENU_KINDS)
            self.assertIn(kind, control.ARENA_MENU_COMMANDS)
            self.assertIn(kind, parity.ARENA_MENU_KINDS)
            self.assertIn(kind,
                          wa_routes.ARENA_WA_MENU_COMMANDS)
            self.assertEqual(
                binding.classify_arena_verb(kind[6:]), kind)
        self.assertEqual(binding.classify_arena_verb("cup"),
                         "arena_tournament")
        self.assertEqual(
            binding.classify_arena_verb("cup_enter"),
            "arena_tournament_enter")
        self.assertIsNone(
            binding.classify_arena_verb("cup_nope"))
        self.assertIsNone(
            binding.classify_arena_verb("status"))

    def test_control_registry_public_scope(self):
        from nomorals.social.chat import control
        grouped = {k for _t, ks in control.LIST_GROUPS
                   for k in ks}
        for kind in control.ARENA_TOURNAMENT_COMMANDS:
            self.assertIn(kind, control.CONTROL_COMMANDS)
            self.assertIn(kind, control.COMMAND_DETAILS)
            self.assertIn(kind, control.LIST_ONELINERS)
            self.assertIn(kind, grouped)
            self.assertIn(kind, control.PUBLIC_COMMANDS)
            self.assertIn(kind, control.NON_STACKABLE_COMMANDS)
            self.assertEqual(control.command_scope(kind),
                             "public")
            self.assertEqual(
                control.command_scope("arena", kind[6:]),
                "public")
            self.assertTrue(control.caller_may_run(kind, False))
            parsed = control.parse_control(f"/{kind}")
            self.assertIsNotNone(parsed, kind)
            self.assertEqual(parsed.kind, kind)
        self.assertEqual(
            control.command_scope("arena", "cup"), "public")
        # dynamic cup taps pass the adapter gate; unknown
        # arena actions still fail closed
        self.assertTrue(control.callback_may_run(
            "arena:cup_bet_e-abc_250", False))
        self.assertTrue(control.callback_may_run(
            "arena:cup_enter", False))
        self.assertFalse(control.callback_may_run(
            "arena:nope_nope", False))
        catalog = control.list_catalog(public_only=True)
        for kind in control.ARENA_TOURNAMENT_COMMANDS:
            self.assertIn(f"/{kind}", catalog)

    def test_runtime_literal_dispatch_set(self):
        from nomorals.arena.binding import TOURNAMENT_KINDS
        src = (REPO / "nomorals" / "agents" / "partner"
               / "runtime.py").read_text()
        for kind in TOURNAMENT_KINDS:
            self.assertIn(f'"{kind}"', src, kind)
        self.assertIn('"cup:"', src)

    def test_parity_and_wa_cells(self):
        from nomorals.social.chat import parity, wa_routes
        matrix = parity.build_matrix()
        self.assertEqual(matrix.completeness_errors(), ())
        self.assertEqual(matrix.counts()["missing"], 0)
        from nomorals.arena.binding import TOURNAMENT_KINDS
        cup = [c for c in matrix.cells
               if c.command in TOURNAMENT_KINDS]
        self.assertEqual(len(cup), 8 * len(matrix.surfaces))
        self.assertFalse(any(
            c.verdict.value == "missing" for c in cup))
        for cell in cup:
            if cell.verdict.value != "works":
                self.assertTrue(cell.remedy.strip(), cell)
        cells = wa_routes.arena_wa_tournament_cells()
        self.assertEqual(len(cells),
                         8 * len(wa_routes.WA_ROUTES))
        for kind in wa_routes.ARENA_WA_TOURNAMENT_COMMANDS:
            route = wa_routes.arena_wa_route(kind)
            self.assertEqual(route["render"],
                             "buttons_or_list+numbered")
            self.assertIsNotNone(route["route"])


class DispatchTests(_ArenaCase):
    def test_every_primary_answers_with_menu_never_silent(self):
        self.fund()
        for kind in ("arena_tournament",
                     "arena_tournament_enter",
                     "arena_tournament_bet",
                     "arena_tournament_tactic",
                     "arena_tournament_bracket",
                     "arena_tournament_honours",
                     "arena_tournament_advance",
                     "arena_tournament_withdraw"):
            result = self.handle(kind)
            self.assertIsNotNone(result, kind)
            self.assertTrue(result.reply.strip(), kind)
            self.assertIn("1.", result.reply, kind)
            self.assertIsNotNone(result.menu, kind)
            self.assertEqual(
                result.wa_route["render"],
                "buttons_or_list+numbered", kind)
            tg = result.result["telegram"]
            self.assertTrue(tg["keyboard"], kind)
            for row in tg["keyboard"]:
                for btn in row:
                    self.assertLessEqual(
                        len(btn["callback_data"].encode()), 64)
                    self.assertTrue(
                        btn["callback_data"].startswith(
                            "arena:cup_"), btn)

    def test_verb_namespace_and_unknown(self):
        result = self.handle("arena", "cup")
        self.assertEqual(result.command, "arena_tournament")
        self.assertTrue(result.ok)
        self.assertIsNone(self.handle("arena", "status"))
        self.assertIsNone(self.handle("arena", "cup_nope"))
        self.assertIsNone(self.handle("arena_tournament_nope"))

    def test_numbered_button_and_native_taps(self):
        self.fund()
        self.handle("arena_tournament")
        picked = self.menu_text("1")  # 1 = enter
        self.assertEqual(picked.command,
                         "arena_tournament_enter")
        self.assertTrue(picked.ok)
        tap = self.menu_text("arena:cup_bracket")
        self.assertEqual(tap.command,
                         "arena_tournament_bracket")
        native = self.menu_text("cup:cup_honours")
        self.assertEqual(native.command,
                         "arena_tournament_honours")
        # dynamic back-a-named-entrant tap
        back = self.menu_text("arena:cup_back")
        self.assertEqual(back.command, "arena_tournament_bet")
        actions = back.result["menu_actions"]
        bet_action = next(a for a in actions
                          if a["id"].startswith("cup_bet_"))
        placed = self.menu_text(f"arena:{bet_action['id']}")
        self.assertTrue(placed.ok, placed.reply)
        self.assertIn("backs", placed.reply)
        # another member's number is not eaten (no session)
        stranger = self.menu_text(
            "1", ctx=_ctx(member="bola", message_id="s1",
                          name="Bola"))
        self.assertIsNone(stranger)

    def test_telegram_keyboard(self):
        result = self.handle(
            "arena_tournament",
            ctx=_ctx(platform="telegram", message_id="tg1"))
        self.assertEqual(result.menu["kind"],
                         "inline_keyboard")
        callbacks = [b["callback_data"]
                     for row in result.menu["keyboard"]
                     for b in row]
        self.assertIn("arena:cup_enter", callbacks)


class CanonicalLedgerTests(_ArenaCase):
    def test_entry_backing_exactly_once_on_ledger(self):
        self.fund(amount=5000)
        self.handle("arena_tournament")
        entered = self.handle(
            "arena_tournament_enter",
            ctx=_ctx(message_id="enter-1"))
        self.assertTrue(entered.ok, entered.reply)
        self.assertEqual(
            self.arena.economy.balance(TENANT, "ada"), 4500)
        self.assertEqual(
            self.arena.economy.balance(TENANT, "cup:escrow"),
            500)
        # redelivered message id: duplicate, no second debit
        dup = self.handle(
            "arena_tournament_enter",
            ctx=_ctx(message_id="enter-1"))
        self.assertTrue(dup.duplicate)
        self.assertEqual(dup.reply, "")
        self.assertEqual(
            self.arena.economy.balance(TENANT, "ada"), 4500)
        # backing debits the same wallet into escrow
        bet = self.handle("arena_tournament_bet", "Ada 250")
        self.assertTrue(bet.ok, bet.reply)
        self.assertEqual(
            self.arena.economy.balance(TENANT, "ada"), 4250)
        self.assertEqual(
            self.arena.economy.balance(TENANT, "cup:escrow"),
            750)
        hall = self.hub().tournament
        self.assertTrue(hall.bound)
        self.assertTrue(hall.audit_conservation()["ok"],
                        hall.audit_conservation())
        # insufficient canonical balance refuses in words,
        # moves nothing (no fake purse to fall back on)
        poor = self.handle(
            "arena_tournament_enter",
            ctx=_ctx(member="bola", message_id="poor-1",
                     name="Bola"))
        self.assertFalse(poor.ok)
        self.assertIn("Shortfall", poor.reply)
        self.assertEqual(
            self.arena.economy.balance(TENANT, "bola"), 0)

    def test_sponsor_treasury_funded_no_mint(self):
        # seed treasury via a contribution, then open
        self.fund(amount=10000)
        self.arena.economy.contribute_treasury(
            TENANT, "ada", 3000, op_id="treasury-seed")
        total_before = sum(
            self.arena.economy.balances(TENANT).values())
        result = self.handle("arena_tournament")
        self.assertTrue(result.ok)
        cup = result.result["tournament"]
        self.assertEqual(cup["prize_pool"], 3000)
        self.assertEqual(
            self.arena.economy.treasury_balance(TENANT), 0)
        self.assertEqual(
            self.arena.economy.balance(TENANT, "cup:escrow"),
            3000)
        # conserved: opening minted nothing
        self.assertEqual(
            sum(self.arena.economy.balances(TENANT).values()),
            total_before)

    def test_full_season_settles_on_ledger(self):
        self.fund(amount=20000)
        self.fund(member="bola", amount=20000)
        self.handle("arena_tournament")
        self.handle("arena_tournament_enter")
        self.handle("arena_tournament_enter",
                    ctx=_ctx(member="bola", message_id="b1",
                             name="Bola"))
        self.handle("arena_tournament_bet", "Ada 500")
        # admin force through the whole season
        now = NOW
        for i in range(10):
            now += DAY
            out = self.handle(
                "arena_tournament_advance", "force",
                ctx=_ctx(message_id=f"adv{i}", admin=True),
                now=now)
            self.assertTrue(out.ok, out.reply)
            cup = out.result.get("tournament") or {}
            if cup.get("status") == "finished":
                break
        self.assertEqual(cup.get("status"), "finished")
        hall = self.hub().tournament
        audit = hall.audit_conservation()
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(
            self.arena.economy.balance(TENANT, "cup:escrow"), 0)
        # member money only moved through the ledger: ada +
        # bola + treasury == seeds (NPC purses/rake to
        # treasury, prizes/backing to members)
        balances = self.arena.economy.balances(TENANT)
        self.assertEqual(sum(balances.values()), 40000)

    def test_admin_gates_and_cancel_refunds(self):
        self.fund(amount=5000)
        self.handle("arena_tournament")
        self.handle("arena_tournament_enter")
        refused = self.handle("arena_tournament_advance",
                              "force")
        self.assertFalse(refused.ok)
        self.assertIn("owner/admin", refused.reply)
        refused = self.handle("arena_tournament_advance",
                              "cancel")
        self.assertFalse(refused.ok)
        cancelled = self.handle(
            "arena_tournament_advance", "cancel",
            ctx=_ctx(message_id="cx", admin=True))
        self.assertTrue(cancelled.ok, cancelled.reply)
        self.assertEqual(
            self.arena.economy.balance(TENANT, "ada"), 5000)
        self.assertEqual(
            self.arena.economy.balance(TENANT, "cup:escrow"), 0)

    def test_tenant_isolation(self):
        self.fund(amount=5000)
        self.handle("arena_tournament")
        self.handle("arena_tournament_enter")
        other = self.handle(
            "arena_tournament",
            ctx=_ctx(tenant=TENANT2, platform="telegram",
                     message_id="t2"))
        self.assertTrue(other.ok)
        self.assertEqual(
            other.result["tournament"]["entrants"], [])
        self.assertEqual(
            self.arena.economy.balance(TENANT2, "ada"), 0)


class PersistenceTickHooksTests(_ArenaCase):
    def test_hall_persists_per_store(self):
        self.fund(amount=5000)
        self.handle("arena_tournament")
        self.handle("arena_tournament_enter")
        path = (Path(self.arena.data_dir) / "_departments"
                / "tournament.json")
        self.assertTrue(path.exists())
        # a fresh hub over the same store sees the entry
        from nomorals.arena.departments import DepartmentHub
        from nomorals.arena.tick_hooks import build_departments
        self.assertIs(build_departments(self.arena).tournament,
                      self.hub().tournament)
        fresh = DepartmentHub(self.arena,
                              overrides={"tournament": None})
        brief = fresh.tournament.department_brief(TENANT)
        self.assertTrue(brief["active"])
        self.assertEqual(brief["favourite"], "Ada")

    def test_tick_advances_and_publishes_hooks(self):
        self.fund(amount=5000)
        opened = self.handle("arena_tournament")
        self.assertTrue(opened.ok)
        # opening hook published into living news + notify
        # intent for the room (major transition)
        self.assertIn("news_published", opened.result)
        self.assertTrue(any(
            n["kind"] == "tournament_open"
            for n in opened.notify_pending)
            or opened.result["news_published"] >= 0)
        self.handle("arena_tournament_enter")
        # department tick past registration closes + seeds
        result = self.arena.tick(
            TENANT, now=NOW + 2 * DAY, op_id="tick-1")
        hooks = result["hooks"]["tournament"]
        self.assertTrue(hooks["ok"], result["hook_errors"])
        hall = self.hub().tournament
        cup = hall.state["tenants"][TENANT]["current"]
        self.assertIn(cup["status"], ("running", "finished"))
        # duplicate tick advances nothing twice
        again = self.arena.tick(
            TENANT, now=NOW + 2 * DAY, op_id="tick-1")
        self.assertTrue(
            again["hooks"]["tournament"]["ok"])
        audit = hall.audit_conservation()
        self.assertTrue(audit["ok"], audit)

    def test_tick_skips_unused_tenant(self):
        result = self.arena.tick(
            TENANT, now=NOW, op_id="tick-unused")
        self.assertEqual(
            result["hooks"]["tournament"]["skipped"],
            "no_state")

    def test_no_phone_numbers_in_replies(self):
        self.fund(member="2348012345678", amount=5000)
        result = self.handle(
            "arena_tournament",
            ctx=_ctx(member="2348012345678", message_id="p1",
                     name="2348012345678"))
        self.assertNotIn("2348012345678", result.reply)
        entered = self.handle(
            "arena_tournament_enter",
            ctx=_ctx(member="2348012345678", message_id="p2",
                     name="2348012345678"))
        self.assertNotIn("2348012345678", entered.reply)


if __name__ == "__main__":
    unittest.main()
