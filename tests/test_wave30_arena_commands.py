"""Wave 30 builder A: wave-29 arena department intents wired
into command/control/parity/WA/runtime, buttons included.

Isolated fakes only: arena state in tmp dirs, no network, no
live transport.  The catalog is pinned across every registry
so a new intent that is not routed everywhere fails here, not
silently in a group.
"""
from __future__ import annotations

import os
import re
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TENANT = "whatsapp:120363000000@g.us"
TENANT2 = "whatsapp:120363999999@g.us"
MEMBER = "12345678901"
MEMBER2 = "10987654321"


def _ctx(tenant=TENANT, member=MEMBER, message_id="",
         platform="whatsapp", role_admin=False):
    from nomorals.arena.binding import ArenaCommandContext
    chat_id = tenant.split(":", 1)[1]
    return ArenaCommandContext(
        platform=platform, chat_id=chat_id, chat_key=tenant,
        chat_kind="group", sender_id=member,
        is_group_admin=role_admin, message_id=message_id)


class _ArenaCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        from nomorals.arena.engine import Arena
        self.arena = Arena(
            data_dir=os.path.join(self._tmp.name, "a"),
            economy_dir=os.path.join(self._tmp.name, "e"))

    def handle(self, kind, tail="", ctx=None):
        from nomorals.arena.binding import handle_arena_command
        return handle_arena_command(
            kind, tail, ctx or _ctx(), arena=self.arena)

    def menu_text(self, text, ctx=None):
        from nomorals.arena.binding import handle_arena_menu_text
        return handle_arena_menu_text(
            text, ctx or _ctx(), arena=self.arena)


class CatalogPinningTests(unittest.TestCase):
    def test_department_catalog_pinned_everywhere(self):
        from nomorals.arena import binding, departments
        from nomorals.social.chat import control, parity, wa_routes

        kinds = list(departments.DEPARTMENT_KINDS)
        self.assertEqual(len(kinds), 58)
        self.assertEqual(len(set(kinds)), 58)
        self.assertEqual(list(binding.DEPARTMENT_KINDS), kinds)
        self.assertEqual(list(control.ARENA_DEPARTMENT_COMMANDS),
                         kinds)
        self.assertEqual(
            list(wa_routes.ARENA_WA_DEPARTMENT_COMMANDS), kinds)
        self.assertEqual(set(parity.ARENA_DEPARTMENT_KINDS),
                         set(kinds))
        self.assertEqual(len(binding.ALL_ARENA_KINDS), 243)  # +28 septorch floor  # +5 saga w55, +9 seasonal w56, +7 deep w57  # +19 empire w49, +8 championship +3 card w51, +1 dice
        self.assertEqual(len(control.ARENA_ALL_COMMANDS), 243)  # +28 septorch floor  # +5 saga w55, +9 seasonal w56, +7 deep w57
        self.assertEqual(len(wa_routes.ARENA_WA_ALL_COMMANDS),
                         243)  # +28 septorch floor w55, +9 seasonal w56, +7 deep w57
        self.assertEqual(len(parity.ARENA_ALL_KINDS), 243)  # +28 septorch floor  # +5 saga w55, +9 seasonal w56, +7 deep w57
        # menu kinds agree across binding/control/parity/WA
        menu = set(departments.DEPARTMENT_MENU_KINDS)
        self.assertEqual(set(binding.DEPARTMENT_MENU_KINDS), menu)
        self.assertTrue(menu <= set(control.ARENA_MENU_COMMANDS))
        self.assertTrue(menu <= set(parity.ARENA_MENU_KINDS))
        self.assertTrue(
            menu <= set(wa_routes.ARENA_WA_MENU_COMMANDS))
        # no collision with core or preserved verbs
        self.assertFalse(set(kinds) & set(binding.ARENA_KINDS))
        for entry in departments.department_catalog_entries():
            self.assertNotIn(
                entry["verb"], binding.PRESERVED_ARENA_VERBS)
            for alias in entry["aliases"]:
                self.assertNotIn(
                    alias, binding.PRESERVED_ARENA_VERBS)

    def test_control_registry_complete_for_departments(self):
        from nomorals.arena.departments import DEPARTMENT_KINDS
        from nomorals.social.chat import control

        grouped = {k for _t, ks in control.LIST_GROUPS
                   for k in ks}
        for kind in DEPARTMENT_KINDS:
            self.assertIn(kind, control.CONTROL_COMMANDS)
            self.assertIn(kind, control.COMMAND_DETAILS)
            self.assertIn(kind, control.LIST_ONELINERS)
            self.assertIn(kind, grouped)
            self.assertIn(kind, control.PUBLIC_COMMANDS)
            self.assertIn(kind, control.NON_STACKABLE_COMMANDS)
            self.assertEqual(control.command_scope(kind),
                             "public")
            self.assertTrue(control.caller_may_run(kind, False))
            parsed = control.parse_control(f"/{kind}")
            self.assertIsNotNone(parsed, kind)
            self.assertEqual(parsed.kind, kind)

    def test_runtime_literal_dispatch_set_covers_all(self):
        from nomorals.arena.binding import ALL_ARENA_KINDS
        src = (REPO / "nomorals" / "agents" / "partner"
               / "runtime.py").read_text()
        start = src.index("    def _handle_control_inner(")
        rest = src[start:]
        nxt = re.search(r"\n    def ", rest[1:])
        body = rest[: nxt.start() + 1] if nxt else rest
        handled = set(re.findall(r'if kind == "([^"]+)"', body))
        for m in re.finditer(r"if kind in \{([^}]+)\}", body):
            handled.update(re.findall(r'"([^"]+)"', m.group(1)))
        self.assertEqual(
            [k for k in ALL_ARENA_KINDS if k not in handled], [])

    def test_aliases_resolve_in_arena_namespace_only(self):
        from nomorals.arena.binding import classify_arena_verb
        from nomorals.social.chat import control

        self.assertEqual(classify_arena_verb("quest"),
                         "arena_quest")
        self.assertEqual(classify_arena_verb("quests"),
                         "arena_quest")
        self.assertEqual(classify_arena_verb("buyplot"),
                         "arena_buyland")
        self.assertEqual(classify_arena_verb("defence"),
                         "arena_defense")
        self.assertEqual(classify_arena_verb("checkin"),
                         "arena_checkin")
        # preserved PvP/content verbs untouched
        for verb in ("challenge", "raid", "accept", "status",
                     "run", "topics", "export", "approve"):
            self.assertIsNone(classify_arena_verb(verb), verb)
        # bare colliding verbs are not stolen from existing kinds
        for bare in ("build", "bail", "ticket", "bunker",
                     "slots", "news", "world", "appeal"):
            parsed = control.parse_control(f"/{bare}")
            if parsed is not None:
                self.assertNotEqual(parsed.kind,
                                    f"arena_{bare}", bare)

    def test_parity_matrix_missing_zero(self):
        from nomorals.arena.binding import ALL_ARENA_KINDS
        from nomorals.social.chat import parity

        matrix = parity.build_matrix()
        self.assertEqual(matrix.completeness_errors(), ())
        self.assertEqual(matrix.counts()["missing"], 0)
        # with the runtime handler set injected, still no
        # arena kind is missing on any surface
        from nomorals.social.chat import control
        handled = set(control.CONTROL_COMMANDS)
        matrix2 = parity.build_matrix(handler_kinds=handled)
        arena_missing = [
            c for c in matrix2.cells
            if c.command in ALL_ARENA_KINDS
            and c.verdict is parity.Verdict.MISSING]
        self.assertEqual(arena_missing, [])
        # every arena kind has a cell on every surface
        for kind in ALL_ARENA_KINDS:
            for surface in matrix.surfaces:
                cell = matrix.cell(kind, surface)
                self.assertTrue(cell.reason.strip())
                if cell.verdict is not parity.Verdict.WORKS:
                    self.assertTrue(cell.remedy.strip(),
                                    (kind, surface))

    def test_wa_cells_complete(self):
        from nomorals.social.chat import wa_routes
        cells = wa_routes.arena_wa_all_cells()
        self.assertEqual(
            len(cells),
            243 * len(wa_routes.WA_ROUTES))  # +28 septorch floor  # +19 w49, +11 w51, +1 dice, +5 saga w55, +9 seasonal w56, +7 deep w57
        self.assertEqual(
            len({(c["command"], c["surface"]) for c in cells}),
            len(cells))
        for cell in cells:
            self.assertIn(cell["verdict"],
                          ("works", "degraded",
                           "platform-limited"))
            self.assertTrue(cell["reason"].strip())
            if cell["verdict"] != "works":
                self.assertTrue(cell["remedy"].strip(), cell)
        route = wa_routes.arena_wa_route("arena_quest")
        self.assertEqual(route["render"],
                         "buttons_or_list+numbered")
        with self.assertRaises(KeyError):
            wa_routes.arena_wa_route("arena_nope")


class DispatchTests(_ArenaCase):
    def test_every_department_primary_answers(self):
        from nomorals.arena.departments import (
            DEPARTMENT_KINDS, DEPARTMENT_MENU_KINDS)
        for kind in DEPARTMENT_KINDS:
            result = self.handle(
                kind, ctx=_ctx(message_id=f"m-{kind}",
                               role_admin=True))
            self.assertIsNotNone(result, kind)
            self.assertEqual(result.command, kind)
            self.assertTrue(
                (result.reply or "").strip(),
                f"{kind} answered silently: {result}")
            self.assertFalse(result.duplicate, kind)
            if kind in DEPARTMENT_MENU_KINDS:
                self.assertIsNotNone(result.menu, kind)
                self.assertTrue(
                    result.result.get("menu_actions"), kind)
                self.assertTrue(
                    result.result.get("whatsapp"), kind)
                self.assertTrue(
                    result.result.get("telegram"), kind)

    def test_arena_verb_and_alias_forms(self):
        for tail, command in (
                ("quest", "arena_quest"),
                ("quests claim", "arena_quest"),
                ("land", "arena_land"),
                ("combat", "arena_combat"),
                ("ticket mine", "arena_ticket"),
                ("casino", "arena_casino"),
                ("world", "arena_world"),
                ("checkin", "arena_checkin")):
            result = self.handle(
                "arena", tail,
                ctx=_ctx(message_id=f"v-{tail}"))
            self.assertIsNotNone(result, tail)
            self.assertEqual(result.command, command, tail)
            self.assertTrue((result.reply or "").strip(), tail)
        # preserved + bare + unknown stay with existing handler
        for tail in ("", "challenge @x duel", "status",
                     "run some topic", "nosuchverb"):
            self.assertIsNone(
                self.handle("arena", tail), tail)

    def test_exactly_once_duplicate_message_id(self):
        ctx = _ctx(message_id="dup-1")
        first = self.handle("arena_quickstart", ctx=ctx)
        self.assertTrue((first.reply or "").strip())
        second = self.handle("arena_quickstart", ctx=ctx)
        self.assertTrue(second.duplicate)
        self.assertEqual(second.reply, "")
        self.assertEqual(second.notify_pending, [])

    def test_tenant_isolation(self):
        self.handle("arena_register", ctx=_ctx(
            message_id="reg-a"))
        other = self.handle(
            "arena_paycheck",
            ctx=_ctx(tenant=TENANT2, message_id="pay-b"))
        # tenant B never registered this member: the reply must
        # not carry tenant A's registration facts
        self.assertNotIn(TENANT, other.reply)
        world_b = self.handle(
            "arena_world",
            ctx=_ctx(tenant=TENANT2, message_id="world-b"))
        self.assertIn("registered: False", world_b.reply)

    def test_usage_errors_are_named_never_silent(self):
        for kind, tail in (("arena_troops", ""),
                           ("arena_relocate", ""),
                           ("arena_visa2", ""),
                           ("arena_quest", "bogus"),
                           ("arena_ticket", "bogus"),
                           ("arena_wire", "quote")):
            result = self.handle(
                kind, tail, ctx=_ctx(message_id=f"u-{kind}"))
            self.assertFalse(result.ok, (kind, result))
            self.assertTrue((result.reply or "").strip(), kind)

    def test_admin_law_in_room_not_owner(self):
        # a plain member cannot landconfig; system-owner identity
        # alone does not grant it either (role comes from room)
        result = self.handle(
            "arena_landconfig", '{"land": {"stamp_duty_pct": 3}}',
            ctx=_ctx(message_id="lc-1"))
        self.assertFalse(result.ok)
        self.assertTrue((result.reply or "").strip())


class ButtonTests(_ArenaCase):
    def test_numbered_pick_dispatches_leaf(self):
        opened = self.handle("arena_quest",
                             ctx=_ctx(message_id="q-open"))
        self.assertIn("1.", opened.reply)
        picked = self.menu_text(
            "2", ctx=_ctx(message_id="q-pick"))
        self.assertIsNotNone(picked)
        self.assertEqual(picked.command, "arena_quest")
        self.assertTrue((picked.reply or "").strip())

    def test_arena_action_tap_dispatches_leaf(self):
        self.handle("arena_quest", ctx=_ctx(message_id="q2"))
        tapped = self.menu_text(
            "arena:paycheck", ctx=_ctx(message_id="q2-tap"))
        self.assertIsNotNone(tapped)
        self.assertEqual(tapped.command, "arena_paycheck")

    def test_menu_session_bound_to_member_and_tenant(self):
        self.handle("arena_quest", ctx=_ctx(message_id="q3"))
        # another member's bare number is not claimed
        self.assertIsNone(self.menu_text(
            "2", ctx=_ctx(member=MEMBER2, message_id="q3-x")))
        # nor the same member in another tenant
        self.assertIsNone(self.menu_text(
            "2", ctx=_ctx(tenant=TENANT2, message_id="q3-y")))
        # ordinary chat is never eaten
        self.assertIsNone(self.menu_text(
            "hello everyone", ctx=_ctx(message_id="chat-1")))

    def test_land_and_combat_menu_actions(self):
        opened = self.handle("arena_land",
                             ctx=_ctx(message_id="land-open"))
        actions = opened.result.get("menu_actions") or []
        self.assertTrue(actions)
        picked = self.menu_text(
            "1", ctx=_ctx(message_id="land-pick"))
        self.assertIsNotNone(picked)
        self.assertTrue((picked.reply or "").strip())

        self.handle("arena_combat", ctx=_ctx(message_id="c-open"))
        tapped = self.menu_text(
            "arena:combat_boss_menu",
            ctx=_ctx(message_id="c-tap"))
        self.assertIsNotNone(tapped)
        self.assertTrue((tapped.reply or "").strip())

    def test_native_department_payloads(self):
        for payload, command in (
                ("justice:bail", "arena_bail"),
                ("vault:safe", "arena_safe")):
            result = self.menu_text(
                payload, ctx=_ctx(message_id=f"p-{payload}"))
            self.assertIsNotNone(result, payload)
            self.assertEqual(result.command, command, payload)
            self.assertTrue((result.reply or "").strip(), payload)
        # unknown justice action: honest line, not silence
        result = self.menu_text(
            "justice:nosuch", ctx=_ctx(message_id="p-bad"))
        self.assertIsNotNone(result)
        self.assertFalse(result.ok)
        self.assertTrue((result.reply or "").strip())

    def test_back_button_returns_to_core_home(self):
        self.handle("arena_quest", ctx=_ctx(message_id="q4"))
        back = self.menu_text(
            "arena:dept_home", ctx=_ctx(message_id="q4-back"))
        self.assertIsNotNone(back)
        self.assertEqual(back.command, "arena_home")
        self.assertTrue((back.reply or "").strip())


class PersistenceTests(_ArenaCase):
    def test_quest_book_survives_new_hub(self):
        self.handle("arena_quickstart",
                    ctx=_ctx(message_id="qs-1"))
        from nomorals.arena.departments import DepartmentHub
        from nomorals.arena.engine import Arena
        arena2 = Arena(
            data_dir=os.path.join(self._tmp.name, "a"),
            economy_dir=os.path.join(self._tmp.name, "e"))
        hub2 = DepartmentHub(arena2)
        status = hub2.dispatch(
            "arena_quest", TENANT, MEMBER, [],
            op_id="qs-2")
        self.assertTrue(status["ok"], status)
        self.assertTrue((status["reply"] or "").strip())


if __name__ == "__main__":
    unittest.main()
