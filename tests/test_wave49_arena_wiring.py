"""Wave 49 builder B: wave-48 Empire intents wired into the
shared registries (catalog/control/parity/runtime/WA), following
the wave-30/33 arena wiring patterns.

Isolated fakes only: arena state in tmp dirs, fake Paystack
labelled, no network, no live transport.  Catalogs are pinned
across departments/binding/control/parity/WA/runtime so a
declared intent that is not routed everywhere fails here, not
silently in a group.  Shared census/README counts are the
integrator's — these tests pin this wave's own surfaces
(19 empire primaries; arena total 132 -> 151 -> 162 (w51) -> 182 (dice)).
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
DAY = datetime(2026, 1, 5, 12,
               tzinfo=timezone.utc).timestamp()
NIGHT = datetime(2026, 1, 5, 23,
                 tzinfo=timezone.utc).timestamp()


def _ctx(tenant=TENANT, member="ada", message_id="",
         platform="whatsapp", admin=False, owner=False,
         chat_kind="group"):
    from nomorals.arena.binding import ArenaCommandContext
    return ArenaCommandContext(
        platform=platform,
        chat_id=tenant.split(":", 1)[1],
        chat_key=tenant, chat_kind=chat_kind,
        sender_id=member, is_group_admin=admin,
        is_group_owner=owner, message_id=message_id)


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


class CatalogPinningTests(_ArenaCase):
    def test_empire_catalog_pinned_everywhere(self):
        from nomorals.arena import binding, departments
        from nomorals.arena.empire import empire_integrator_bundle
        from nomorals.social.chat import control, parity, wa_routes

        bundle = empire_integrator_bundle()
        kinds = [e["command"] for e in bundle["catalog"]]
        self.assertEqual(len(kinds), 19)
        self.assertEqual(
            [e["command"] for e in bundle["control"]], kinds)
        self.assertEqual(list(departments.EMPIRE_KINDS), kinds)
        self.assertEqual(list(binding.EMPIRE_KINDS), kinds)
        self.assertEqual(
            list(control.ARENA_EMPIRE_COMMANDS), kinds)
        self.assertEqual(
            list(wa_routes.ARENA_WA_EMPIRE_COMMANDS), kinds)
        self.assertEqual(set(parity.ARENA_EMPIRE_KINDS),
                         set(kinds))
        # blurbs agree with the wave-48 bundle (no drift)
        blurbs = {e["command"]: e["what"]
                  for e in bundle["catalog"]}
        for entry in departments.empire_catalog_entries():
            self.assertEqual(entry["blurb"],
                             blurbs[entry["name"]])
            self.assertTrue(entry["fake_payment"])
        # arena totals: 151 w49 -> 162 w51 -> 182 dice (+1)
        self.assertEqual(len(binding.ALL_ARENA_KINDS), 203)  # +5 saga w55, +9 seasonal w56, +7 deep w57
        self.assertEqual(len(control.ARENA_ALL_COMMANDS), 203)  # +5 saga w55, +9 seasonal w56, +7 deep w57
        self.assertEqual(len(parity.ARENA_ALL_KINDS), 203)  # +5 saga w55, +9 seasonal w56, +7 deep w57
        self.assertEqual(
            len(wa_routes.ARENA_WA_ALL_COMMANDS), 203)  # +5 saga w55, +9 seasonal w56, +7 deep w57
        self.assertEqual(
            len(departments.all_catalog_entries()), 203)  # +5 saga w55, +9 seasonal w56, +7 deep w57
        # every empire reply is menu-opening, everywhere
        for kind in kinds:
            self.assertIn(kind, binding.ARENA_MENU_KINDS)
            self.assertIn(kind, control.ARENA_MENU_COMMANDS)
            self.assertIn(kind, parity.ARENA_MENU_KINDS)
            self.assertIn(kind, wa_routes.ARENA_WA_MENU_COMMANDS)
            self.assertNotIn(
                kind[6:], binding.PRESERVED_ARENA_VERBS)
            self.assertEqual(
                binding.classify_arena_verb(kind[6:]), kind)
        # bare verbs are never stolen from existing kinds
        self.assertEqual(binding.classify_arena_verb("work"),
                         "arena_work")
        self.assertEqual(binding.classify_arena_verb("land"),
                         "arena_land")
        self.assertIsNone(
            binding.classify_arena_verb("empire_nope"))

    def test_control_registry_public_scope(self):
        from nomorals.social.chat import control
        grouped = {k for _t, ks in control.LIST_GROUPS
                   for k in ks}
        for kind in control.ARENA_EMPIRE_COMMANDS:
            self.assertIn(kind, control.CONTROL_COMMANDS)
            self.assertIn(kind, control.COMMAND_DETAILS)
            self.assertIn(kind, control.LIST_ONELINERS)
            self.assertIn(kind, grouped)
            self.assertIn(kind, control.PUBLIC_COMMANDS)
            self.assertIn(kind, control.NON_STACKABLE_COMMANDS)
            # public-first: strangers in groups, not owner-only
            self.assertEqual(control.command_scope(kind),
                             "public")
            self.assertEqual(
                control.command_scope("arena", kind[6:]),
                "public")
            self.assertTrue(control.caller_may_run(kind, False))
            self.assertFalse(
                control.private_reply_required(kind))
            parsed = control.parse_control(f"/{kind}")
            self.assertIsNotNone(parsed, kind)
            self.assertEqual(parsed.kind, kind)
        catalog = control.list_catalog(public_only=True)
        for kind in control.ARENA_EMPIRE_COMMANDS:
            self.assertIn(f"/{kind}", catalog)

    def test_runtime_literal_dispatch_set_covers_wave49(self):
        from nomorals.arena.binding import EMPIRE_KINDS
        src = (REPO / "nomorals" / "agents" / "partner"
               / "runtime.py").read_text()
        for kind in EMPIRE_KINDS:
            self.assertIn(f'"{kind}"', src, kind)
        self.assertIn('"empire:"', src)

    def test_parity_matrix_missing_zero(self):
        from nomorals.social.chat import parity, wa_routes
        matrix = parity.build_matrix()
        self.assertEqual(matrix.completeness_errors(), ())
        self.assertEqual(matrix.counts()["missing"], 0)
        sept = [c for c in matrix.cells
                if c.command.startswith("arena_empire")]
        self.assertEqual(len(sept), 19 * len(matrix.surfaces))
        self.assertFalse(any(
            c.verdict.value == "missing" for c in sept))
        for cell in sept:
            if cell.verdict.value != "works":
                self.assertTrue(cell.remedy.strip(), cell)
        # WA route cells: 19 x routes, menu render everywhere
        cells = wa_routes.arena_wa_empire_cells()
        self.assertEqual(len(cells), 19 * len(wa_routes.WA_ROUTES))
        for kind in wa_routes.ARENA_WA_EMPIRE_COMMANDS:
            route = wa_routes.arena_wa_route(kind)
            self.assertEqual(route["render"],
                             "buttons_or_list+numbered")
            self.assertIsNotNone(route["route"])


class DispatchTests(_ArenaCase):
    def test_every_primary_answers_with_menu_never_silent(self):
        tails = {
            "arena_empire": "", "arena_empire_work": "",
            "arena_empire_paytax": "",
            "arena_empire_transport": "",
            "arena_empire_garage": "",
            "arena_empire_promotion": "",
            "arena_empire_quest": "",
            "arena_empire_collect": "",
            "arena_empire_deposit": "",
            "arena_empire_land": "",
            "arena_empire_auction": "",
            "arena_empire_rentinfo": "",
            "arena_empire_pass": "",
            "arena_empire_checkout": "",
            "arena_empire_bunker": "",
            "arena_empire_safe": "",
            "arena_empire_council": "",
            "arena_empire_decree": "",
            "arena_empire_bail": "",
        }
        for kind, tail in tails.items():
            result = self.handle(kind, tail)
            self.assertIsNotNone(result, kind)
            self.assertTrue(result.reply.strip(), kind)
            self.assertIn("1.", result.reply, kind)
            self.assertIsNotNone(result.menu, kind)
            self.assertIn(result.menu["kind"],
                          ("buttons", "list"), kind)
            self.assertEqual(
                result.wa_route["render"],
                "buttons_or_list+numbered", kind)
            tg = result.result["telegram"]
            self.assertTrue(tg["keyboard"], kind)
            for row in tg["keyboard"]:
                for btn in row:
                    self.assertLessEqual(
                        len(btn["callback_data"].encode()), 64)

    def test_verb_namespace_and_unknown(self):
        result = self.handle("arena", "empire_work")
        self.assertEqual(result.command, "arena_empire_work")
        self.assertTrue(result.ok)
        # preserved/unknown /arena verbs stay unclaimed
        self.assertIsNone(self.handle("arena", "status"))
        self.assertIsNone(self.handle("arena", "empire_nope"))
        self.assertIsNone(self.handle("arena_empire_nope"))

    def test_numbered_and_button_taps_dispatch_leaf(self):
        self.handle("arena_empire")
        picked = self.menu_text("1")  # 1 = work a shift
        self.assertEqual(picked.command, "arena_empire_work")
        self.assertTrue(picked.ok)
        tap = self.menu_text("arena:empire_land")
        self.assertEqual(tap.command, "arena_empire_land")
        self.assertIn("Global land", tap.reply)
        native = self.menu_text("empire:empire_quest")
        self.assertEqual(native.command, "arena_empire_quest")
        # another member's number is not eaten (no session)
        stranger = self.menu_text(
            "1", ctx=_ctx(member="bola", message_id="s1"))
        self.assertIsNone(stranger)

    def test_telegram_keyboard_and_callback_authority(self):
        from nomorals.social.chat import control
        result = self.handle(
            "arena_empire",
            ctx=_ctx(platform="telegram", message_id="tg1"))
        self.assertEqual(result.menu["kind"], "inline_keyboard")
        callbacks = [b["callback_data"]
                     for row in result.menu["keyboard"]
                     for b in row]
        self.assertIn("arena:empire_work", callbacks)
        for cb in callbacks:
            self.assertTrue(
                control.callback_may_run(cb, is_owner=False), cb)

    def test_exactly_once_message_id(self):
        ctx = _ctx(message_id="dup-1")
        first = self.handle("arena_empire_work", ctx=ctx)
        second = self.handle("arena_empire_work", ctx=ctx)
        self.assertTrue(first.ok)
        self.assertTrue(second.duplicate)
        self.assertEqual(second.reply, "")
        world = self.hub().empire
        wallet = world.balance(TENANT, "ada")["wallet"]
        self.assertEqual(
            wallet, first.result["wallet"])
        # menu-reply redelivery also stands down
        self.handle("arena_empire",
                    ctx=_ctx(message_id="home-1"))
        pick = _ctx(message_id="pick-1")
        one = self.menu_text("1", ctx=pick)
        two = self.menu_text("1", ctx=pick)
        self.assertTrue(one.ok)
        self.assertTrue(two.duplicate)

    def test_tenant_isolation_and_stranger_public(self):
        # a stranger (plain member, not owner/admin) plays
        self.handle("arena_empire_work",
                    ctx=_ctx(member="stranger", message_id="a1"))
        world = self.hub().empire
        self.assertGreater(
            world.balance(TENANT, "stranger")["wallet"], 0)
        # same member id in another tenant is a separate citizen
        self.assertEqual(
            world.balance(TENANT2, "stranger")["wallet"], 0)
        other = self.handle(
            "arena_empire",
            ctx=_ctx(tenant=TENANT2, member="stranger",
                     platform="telegram", message_id="a2"))
        self.assertIn("0 sparks", other.reply)
        self.assertTrue(world.audit_conservation()["ok"])


class AuthorityAndFakePaymentTests(_ArenaCase):
    def test_council_appoint_admin_only_then_decree(self):
        refused = self.handle("arena_empire_council", "appoint")
        self.assertFalse(refused.ok)
        self.assertIn("owner/admins", refused.reply)
        seated = self.handle(
            "arena_empire_council", "appoint",
            ctx=_ctx(admin=True, message_id="adm1"))
        self.assertTrue(seated.ok, seated.reply)
        # outsider decree refused in words; council proposes
        outsider = self.handle(
            "arena_empire_decree", "propose tax_rate 500",
            ctx=_ctx(member="bola", message_id="d0"))
        self.assertFalse(outsider.ok)
        proposed = self.handle(
            "arena_empire_decree", "propose tax_rate 500",
            ctx=_ctx(admin=True, message_id="d1"))
        self.assertTrue(proposed.ok, proposed.reply)
        # DM workspace: the sender owns their tenant
        dm = self.handle(
            "arena_empire_council", "appoint",
            ctx=_ctx(tenant="whatsapp:dm-ada", chat_kind="dm",
                     message_id="dm1"))
        self.assertTrue(dm.ok, dm.reply)

    def test_fake_checkout_numbered_confirm_owner_only(self):
        checkout = self.handle("arena_empire_checkout", "gold")
        self.assertTrue(checkout.ok)
        self.assertIn("FAKE", checkout.reply)
        self.assertTrue(checkout.result["fake_payment"])
        self.assertEqual(checkout.result["mode"], "fake")
        ref = checkout.result["ref"]
        # another member cannot confirm ada's checkout
        stolen = self.handle(
            "arena_empire_checkout", f"confirm {ref} 1",
            ctx=_ctx(member="bola", message_id="x1"))
        self.assertFalse(stolen.ok)
        self.assertIn("another member", stolen.reply)
        # numbered fallback: 1 = pay (fake), via the live menu
        paid = self.menu_text("1")
        self.assertTrue(paid.ok, paid.reply)
        self.assertIn("Fake Paystack", paid.reply)
        world = self.hub().empire
        self.assertEqual(
            world.balance(TENANT, "ada")["pass"], "gold")
        # replay is idempotent, never a second charge/pass flip
        replay = self.handle(
            "arena_empire_checkout", f"confirm {ref} 1")
        self.assertTrue(replay.ok)
        self.assertTrue(replay.result["duplicate_confirm"])
        # cancel path: 2 cancels, pass unchanged
        co2 = self.handle(
            "arena_empire_checkout", "silver",
            ctx=_ctx(member="bola", message_id="x2"))
        cancelled = self.menu_text(
            "2", ctx=_ctx(member="bola", message_id="x3"))
        self.assertEqual(cancelled.result["status"], "cancelled")
        self.assertEqual(
            world.balance(TENANT, "bola")["pass"], "free")
        self.assertTrue(co2.result["fake_payment"])

    def test_usage_and_refusals_never_silent(self):
        cases = [
            ("arena_empire_deposit", "lots", "Usage"),
            ("arena_empire_deposit", "100 pocket", "Personal Vault"),
            ("arena_empire_checkout", "platinum", "silver"),
            ("arena_empire_checkout", "confirm nope 1",
             "isn't live"),
            ("arena_empire_land", "buy atlantis", "atlantis"),
            ("arena_empire_auction", "bid nope 100", "nope"),
            ("arena_empire_decree", "propose vibes 1",
             "Decree kind"),
            ("arena_empire_bail", "pardon bola", "council"),
            ("arena_empire_quest", "dance", "Usage"),
        ]
        for kind, tail, needle in cases:
            result = self.handle(kind, tail)
            self.assertFalse(result.ok, (kind, tail))
            self.assertIn(needle, result.reply, (kind, tail))
            self.assertIn("1.", result.reply, (kind, tail))

    def test_money_flow_and_persistence_restart(self):
        world = self.hub().empire
        world.grant(TENANT, "ada", 5_000_000, op_id="seed",
                    now=DAY)
        self.hub().persist_empire()
        bought = self.handle(
            "arena_empire_land", "buy surulere 2 bulk")
        self.assertTrue(bought.ok, bought.reply)
        deposited = self.handle(
            "arena_empire_deposit", "10000 safe")
        self.assertTrue(deposited.ok, deposited.reply)
        auction = self.handle(
            "arena_empire_auction", "open lekki")
        self.assertTrue(auction.ok, auction.reply)
        # restart: a fresh hub over the same store sees the world
        from nomorals.arena.departments import DepartmentHub
        hub2 = DepartmentHub(self.arena)
        bal = hub2.empire.balance(TENANT, "ada")
        self.assertEqual(bal["bank"], 10_000)
        self.assertEqual(bal["vault"], 10_000)
        self.assertEqual(bal["safe"], bal["bank"])
        self.assertTrue(
            hub2.empire.audit_conservation()["ok"])
        board = hub2.dispatch(
            "arena_empire_land", TENANT, "ada", [],
            role="member", op_id="restart-1", now=DAY)
        surulere = [d for d in board["result"]["districts"]
                    if d["district"] == "surulere"][0]
        self.assertEqual(surulere["available"], 14)

    def test_daytime_gate_answers_in_words(self):
        night = self.handle("arena_empire_work", now=NIGHT)
        self.assertFalse(night.ok)
        self.assertTrue(night.reply.strip())
        self.assertIn("1.", night.reply)



class NamingLegacyAliasTests(_ArenaCase):
    """Wave-49 naming: Devon domain names are canonical; the
    pre-rename spellings resolve as hidden aliases to the same
    leaf and never appear in catalogs/help."""

    def test_old_command_names_resolve_same_leaf(self):
        from nomorals.social.chat.control import (
            ARENA_ALL_COMMANDS,
            ARENA_EMPIRE_COMMANDS,
            LEGACY_COMMAND_ALIASES,
            command_scope,
            parse_control,
        )
        self.assertEqual(len(LEGACY_COMMAND_ALIASES), 24)  # +5 wave-50
        for old, new in LEGACY_COMMAND_ALIASES.items():
            self.assertIn(new, ARENA_ALL_COMMANDS)
            self.assertNotIn(old, ARENA_EMPIRE_COMMANDS)
            parsed = parse_control("/" + old)
            self.assertIsNotNone(parsed, old)
            self.assertEqual(parsed.kind, new)
            self.assertEqual(command_scope(old), "public")
        # /arena <old verb> routes to the empire primary
        result = self.handle("arena", "septorch_work")
        self.assertTrue(result.ok, result.reply)
        self.assertEqual(result.command, "arena_empire_work")
        # direct old kind through binding
        result = self.handle("arena_septorch")
        self.assertTrue(result.ok, result.reply)
        self.assertEqual(result.command, "arena_empire")

    def test_old_names_absent_from_catalogs(self):
        from nomorals.arena.departments import all_catalog_entries, resolve_department_command
        names = [e["name"] for e in all_catalog_entries()]
        self.assertFalse(
            [n for n in names if "septorch" in n], names)
        entry = resolve_department_command("arena_septorch_work")
        self.assertEqual(entry["name"], "arena_empire_work")
        entry = resolve_department_command("septorch_land")
        self.assertEqual(entry["name"], "arena_empire_land")

    def test_legacy_state_file_migrates(self):
        import json

        from nomorals.arena.departments import DepartmentHub
        from nomorals.arena.empire import EmpireWorld
        hub = DepartmentHub(self.arena)
        hub.empire.grant(TENANT, "ada", 12345, op_id="seed",
                         now=DAY)
        # write only the pre-rename snapshot name
        state = hub.empire.state
        dept_dir = Path(self.arena.data_dir) / "_departments"
        dept_dir.mkdir(parents=True, exist_ok=True)
        (dept_dir / "septorch.json").write_text(
            json.dumps({"state": state}))
        (dept_dir / "empire.json").unlink(missing_ok=True)
        hub2 = DepartmentHub(self.arena)
        self.assertEqual(
            hub2.empire.balance(TENANT, "ada")["wallet"], 12345)
        hub2.persist_empire()
        self.assertTrue((dept_dir / "empire.json").exists())
        self.assertIsInstance(hub2.empire, EmpireWorld)

    def test_legacy_module_and_name_aliases(self):
        import nomorals.arena.empire as empire
        import nomorals.arena.life_sim as life_sim
        self.assertIs(empire.SeptorchWorld, empire.EmpireWorld)
        self.assertIs(life_sim.LagosLife, life_sim.LifeSim)
        import sys
        self.assertIs(
            sys.modules["nomorals.arena.wave48_septorch"], empire)
        self.assertIs(
            sys.modules["nomorals.arena.lagos_life"], life_sim)

    def test_legacy_life_config_and_snapshot(self):
        import json

        from nomorals.arena.config import resolve_config, validate_patch
        patch = validate_patch(
            {"lagos_life": {"starting_grant": 5000},
             "preset": "septorch_wat"})
        self.assertEqual(patch["life_sim"]["starting_grant"], 5000)
        self.assertEqual(patch["preset"], "empire_wat")
        cfg = resolve_config({"preset": "septorch_wat",
                              "lagos_life": {"starting_grant": 7}})
        self.assertEqual(cfg["preset"], "empire_wat")
        self.assertEqual(cfg["life_sim"]["starting_grant"], 7)
        from nomorals.arena.life_sim import LifeSim
        from nomorals.arena.tick_hooks import load_life_snapshot, save_life_snapshot
        life = LifeSim()
        path = save_life_snapshot(life, self._tmp.name)
        self.assertEqual(path.name, "life_sim.json")
        legacy_dir = Path(self._tmp.name) / "legacy"
        (legacy_dir / "_departments").mkdir(parents=True)
        (legacy_dir / "_departments" / "lagos_life.json"
         ).write_text(json.dumps(life.snapshot()))
        fresh = LifeSim()
        self.assertTrue(load_life_snapshot(fresh, legacy_dir))


if __name__ == "__main__":
    unittest.main()
