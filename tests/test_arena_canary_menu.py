"""Hack-mas canary departments menu: the tappable judge door.

The canary organ (tools.devon_canary) was wired as registry
tool + HTTP only; these tests pin its arena departments
primary: catalog/control/parity/WA/binding/runtime pinning,
canary_home menu taps, tenant+member-scoped artifact (one
member's sabotage tap never touches another's evidence),
garbage refusing by name and sealing nothing, and the judge
tap verdict.  Fake legs only: arena state in tmp dirs, no
network.  Live tap proof on WA/TG remains owed.
"""
from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TENANT = "whatsapp:group-alpha@g.us"
DAY = datetime(2026, 1, 5, 12,
               tzinfo=timezone.utc).timestamp()


def _ctx(member="ada", message_id=""):
    from nomorals.arena.binding import ArenaCommandContext
    return ArenaCommandContext(
        platform="whatsapp",
        chat_id=TENANT.split(":", 1)[1],
        chat_key=TENANT, chat_kind="group",
        sender_id=member, message_id=message_id)


class _CanaryCase(unittest.TestCase):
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


class CatalogPinningTests(_CanaryCase):
    def test_canary_catalog_pinned_everywhere(self):
        from nomorals.arena import binding, departments
        from nomorals.social.chat import control, parity, wa_routes

        self.assertEqual(list(departments.CANARY_KINDS),
                         ["arena_canary"])
        self.assertEqual(list(binding.CANARY_KINDS),
                         ["arena_canary"])
        self.assertEqual(list(control.ARENA_CANARY_COMMANDS),
                         ["arena_canary"])
        self.assertEqual(list(wa_routes.ARENA_WA_CANARY_COMMANDS),
                         ["arena_canary"])
        self.assertEqual(set(parity.ARENA_CANARY_KINDS),
                         {"arena_canary"})
        names = [e["name"]
                 for e in departments.all_catalog_entries()]
        self.assertEqual(names.count("arena_canary"), 1)
        self.assertIn("arena_canary", binding.ALL_ARENA_KINDS)
        self.assertIn("arena_canary", binding.ARENA_MENU_KINDS)
        self.assertIn("arena_canary", control.ARENA_MENU_COMMANDS)
        self.assertIn("arena_canary", parity.ARENA_MENU_KINDS)
        self.assertIn("arena_canary",
                      wa_routes.ARENA_WA_MENU_COMMANDS)
        self.assertEqual(binding.classify_arena_verb("canary"),
                         "arena_canary")
        self.assertIsNone(binding.classify_arena_verb("canaryy"))
        entry = departments.resolve_department_command("canary")
        self.assertEqual(entry["name"], "arena_canary")
        self.assertTrue(entry["menu_opening"])

    def test_control_registry_public_scope(self):
        from nomorals.social.chat import control
        grouped = {k for _t, ks in control.LIST_GROUPS
                   for k in ks}
        self.assertIn("arena_canary", control.CONTROL_COMMANDS)
        self.assertIn("arena_canary", control.COMMAND_DETAILS)
        self.assertIn("arena_canary", control.LIST_ONELINERS)
        self.assertIn("arena_canary", grouped)
        self.assertIn("arena_canary", control.PUBLIC_COMMANDS)
        self.assertIn("arena_canary",
                      control.NON_STACKABLE_COMMANDS)
        self.assertEqual(control.command_scope("arena_canary"),
                         "public")
        self.assertEqual(control.command_scope("arena", "canary"),
                         "public")
        self.assertTrue(control.caller_may_run("arena_canary",
                                               False))
        parsed = control.parse_control("/arena_canary")
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.kind, "arena_canary")
        self.assertTrue(control.callback_may_run(
            "arena:canary_judge_flip", False))
        self.assertIn("/arena_canary",
                      control.list_catalog(public_only=True))

    def test_runtime_literal_dispatch_set_covers_canary(self):
        src = (REPO / "nomorals" / "agents" / "partner"
               / "runtime.py").read_text()
        self.assertIn('"arena_canary"', src)

    def test_parity_and_wa_cells(self):
        from nomorals.social.chat import parity, wa_routes
        matrix = parity.build_matrix()
        self.assertEqual(matrix.completeness_errors(), ())
        self.assertEqual(matrix.counts()["missing"], 0)
        cells = [c for c in matrix.cells
                 if c.command == "arena_canary"]
        self.assertEqual(len(cells), len(matrix.surfaces))
        self.assertEqual(
            matrix.cell("arena_canary", "whatsapp-group")
            .verdict.value, "degraded")
        self.assertEqual(
            matrix.cell("arena_canary", "telegram-public")
            .verdict.value, "works")
        wa_cells = wa_routes.arena_wa_canary_cells()
        self.assertEqual(len(wa_cells), len(wa_routes.WA_ROUTES))
        route = wa_routes.arena_wa_route("arena_canary")
        self.assertEqual(route["render"],
                         "buttons_or_list+numbered")
        self.assertIsNotNone(route["route"])


class MenuTapTests(_CanaryCase):
    def test_bare_canary_opens_menu_and_judge_tap_verdict(self):
        out = self.handle("arena_canary")
        self.assertTrue(out.ok, out)
        result = out.result
        self.assertEqual(result["menu"], "canary_home")
        ids = [a["id"] for a in result["menu_actions"]]
        self.assertIn("canary_judge_flip", ids)
        self.assertIn("canary_verify", ids)
        self.assertIn("canary_quarantine", ids)
        self.assertTrue(result["whatsapp"])
        self.assertTrue(result["telegram"])
        self.assertIn("Judge: flip", result["numbered"])
        judged = self.handle("arena_canary", "judge flip_byte")
        self.assertTrue(judged.ok, judged)
        self.assertEqual(judged.result["verdict"],
                         "caught_repaired_identical")
        self.assertEqual(judged.result["menu"], "canary_home")
        self.assertIn("caught_repaired_identical",
                      judged.reply)

    def test_judge_vault_tap_named_refusal_not_green(self):
        out = self.handle("arena_canary", "judge tamper_vault")
        self.assertFalse(out.ok, out)
        self.assertEqual(out.result["verdict"],
                         "caught_repair_refused")
        self.assertEqual(out.result["menu"], "canary_home")

    def test_garbage_seals_nothing(self):
        out = self.handle("arena_canary", "judge garbage_mode")
        self.assertFalse(out.ok, out)
        self.assertEqual(out.result["error_kind"], "bad_input")
        status = self.handle("arena_canary", "status")
        self.assertFalse(status.result["sealed"], status)
        usage = self.handle("arena_canary", "explode now")
        self.assertFalse(usage.ok, usage)
        self.assertIn("Usage: /arena canary", usage.reply)

    def test_member_scope_isolation(self):
        ada = _ctx(member="ada", message_id="ada1")
        judged = self.handle("arena_canary", "judge swap",
                             ctx=ada)
        self.assertTrue(judged.ok, judged)
        bola = _ctx(member="bola", message_id="bola1")
        status = self.handle("arena_canary", "status", ctx=bola)
        self.assertFalse(status.result["sealed"], status)
        self.assertNotEqual(judged.result["name"],
                            status.result["name"])


class HomeDoorTests(_CanaryCase):
    """Arena home carries the canary door (slot 10); the
    passport door rides gov_menu so home stays at the WA
    10 cap with its legacy shape and no door is lost."""

    def menu_text(self, text, member="ada"):
        from nomorals.arena.binding import (
            handle_arena_menu_text)
        self._seq += 1
        return handle_arena_menu_text(
            text, _ctx(member=member,
                       message_id=f"m{self._seq}"),
            arena=self.arena, now=DAY)

    def test_home_door_pinned_and_passport_in_gov(self):
        from nomorals.arena import commands, menus
        from nomorals.social.chat import control
        home = menus.MENUS["home"]["actions"]
        self.assertEqual(len(home), 10)
        door = home[-1]
        self.assertEqual(
            (door.id, door.command, door.phase),
            ("canary_door", "arena_canary", "24/7"))
        self.assertIn("Canary", door.label)
        self.assertNotIn("passport_menu",
                         [a.id for a in home])
        gov = menus.MENUS["gov_menu"]["actions"]
        self.assertLessEqual(len(gov), 10)
        self.assertIn("passport_menu", [a.id for a in gov])
        self.assertIn("arena_canary",
                      commands._DELEGATE_MENU_COMMANDS)
        self.assertTrue(control.callback_may_run(
            "arena:canary_door", False))

    def test_home_tap_and_numbered_ten_open_canary(self):
        home = self.handle("arena_home")
        self.assertTrue(home.ok, home)
        self.assertIn("canary_door",
                      home.result["actions"])
        self.assertIn("10. 🐤 Canary judge demo",
                      home.reply)
        tapped = self.menu_text("arena:canary_door")
        self.assertEqual(tapped.command, "arena_canary")
        self.assertEqual(tapped.result["menu"],
                         "canary_home")
        self.handle("arena_home")
        numbered = self.menu_text("10")
        self.assertEqual(numbered.command, "arena_canary")
        self.assertEqual(numbered.result["menu"],
                         "canary_home")

    def test_passport_still_reachable_via_gov(self):
        self.handle("arena_home")
        gov = self.menu_text("arena:gov_menu")
        self.assertEqual(gov.result["opened_menu"],
                         "gov_menu")
        self.assertIn("passport", gov.reply.lower())
        passport = self.menu_text("arena:passport_menu")
        self.assertEqual(passport.result["opened_menu"],
                         "passport_menu")
        self.assertIn("Apply / renew", passport.reply)


if __name__ == "__main__":
    unittest.main()
