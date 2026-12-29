"""Wave 33 builder C: LifeSim + DesignUX command/boot wiring.

Isolated fakes only: arena state in tmp dirs, fake design sender,
no network, no live transport.  Catalogs are pinned across
departments/binding/control/parity/WA/runtime so a declared
intent that is not routed everywhere fails here, not silently
in a group.  Shared census counts are the integrator's — these
tests pin only this wave's own surfaces (13 life + 6 design).
"""
from __future__ import annotations

import json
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
NOW = 1766500000.0  # fixed injected clock


def _ctx(tenant=TENANT, member=MEMBER, message_id="",
         platform="whatsapp"):
    from nomorals.arena.binding import ArenaCommandContext
    return ArenaCommandContext(
        platform=platform, chat_id=tenant.split(":", 1)[1],
        chat_key=tenant, chat_kind="group", sender_id=member,
        message_id=message_id)


class _ArenaCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        from nomorals.arena.engine import Arena
        self.arena = Arena(
            data_dir=os.path.join(self._tmp.name, "a"),
            economy_dir=os.path.join(self._tmp.name, "e"))
        # fresh design wiring per test (sessions/receipts/sender)
        from nomorals.social.chat.design_wiring import DesignWiring
        self.design = DesignWiring()
        self.context = type("Ctx", (), {
            "extras": {"design_wiring": self.design}})()

    def handle(self, kind, tail="", ctx=None, now=NOW):
        from nomorals.arena.binding import handle_arena_command
        return handle_arena_command(
            kind, tail, ctx or _ctx(), arena=self.arena,
            context=self.context, now=now)

    def menu_text(self, text, ctx=None, now=NOW):
        from nomorals.arena.binding import handle_arena_menu_text
        return handle_arena_menu_text(
            text, ctx or _ctx(), arena=self.arena,
            context=self.context, now=now)


class CatalogPinningTests(unittest.TestCase):
    def test_life_catalog_pinned_everywhere(self):
        from nomorals.arena import binding, departments
        from nomorals.arena.life_sim import LIFE_SIM_INTENTS
        from nomorals.social.chat import control, parity, wa_routes

        kinds = [e["name"] for e in LIFE_SIM_INTENTS]
        self.assertEqual(len(kinds), 13)
        self.assertEqual(list(departments.LIFE_KINDS), kinds)
        self.assertEqual(list(binding.LIFE_KINDS), kinds)
        self.assertEqual(list(control.ARENA_LIFE_COMMANDS), kinds)
        self.assertEqual(
            list(wa_routes.ARENA_WA_LIFE_COMMANDS), kinds)
        self.assertEqual(set(parity.ARENA_LIFE_KINDS), set(kinds))
        self.assertEqual(len(binding.ALL_ARENA_KINDS), 203)  # +5 saga w55, +9 seasonal w56, +7 deep w57  # +19 empire w49, +8 championship +3 card w51, +1 dice
        self.assertEqual(len(control.ARENA_ALL_COMMANDS), 203)  # +5 saga w55, +9 seasonal w56, +7 deep w57
        self.assertEqual(len(parity.ARENA_ALL_KINDS), 203)  # +5 saga w55, +9 seasonal w56, +7 deep w57
        self.assertEqual(
            len(wa_routes.ARENA_WA_ALL_COMMANDS), 203)  # +5 saga w55, +9 seasonal w56, +7 deep w57
        self.assertIn("arena_life", control.ARENA_MENU_COMMANDS)
        self.assertIn("arena_life", parity.ARENA_MENU_KINDS)
        self.assertIn("arena_life",
                      wa_routes.ARENA_WA_MENU_COMMANDS)
        entries = departments.life_catalog_entries()
        self.assertEqual([e["name"] for e in entries], kinds)
        self.assertEqual(
            len(departments.all_catalog_entries()), 203)  # +5 saga w55, +9 seasonal w56, +7 deep w57
        for entry in entries:
            self.assertNotIn(
                entry["verb"], binding.PRESERVED_ARENA_VERBS)

    def test_design_catalog_pinned_everywhere(self):
        from nomorals.arena import binding
        from nomorals.designux import DECLARED_ACTIONS
        from nomorals.social.chat import control, parity, wa_routes
        from nomorals.social.chat.design_wiring import (
            DESIGN_INTENTS,
            DESIGN_KINDS,
            design_catalog_entries,
        )

        self.assertEqual(
            [e["action"] for e in DESIGN_INTENTS[1:]],
            list(DECLARED_ACTIONS))
        kinds = list(DESIGN_KINDS)
        self.assertEqual(len(kinds), 8)  # +tokens/checklist (House Marks)
        self.assertEqual(list(binding.DESIGN_KINDS), kinds)
        self.assertEqual(list(control.DESIGN_COMMANDS), kinds)
        self.assertEqual(
            list(wa_routes.DESIGN_WA_COMMANDS), kinds)
        self.assertEqual(set(parity.DESIGN_KINDS), set(kinds))
        self.assertEqual(set(parity.DESIGN_MENU_KINDS),
                         set(kinds))
        self.assertEqual(
            [e["name"] for e in design_catalog_entries()], kinds)

    def test_control_registry_complete(self):
        from nomorals.social.chat import control
        grouped = {k for _t, ks in control.LIST_GROUPS
                   for k in ks}
        for kind in (control.ARENA_LIFE_COMMANDS
                     + control.DESIGN_COMMANDS):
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

    def test_runtime_literal_dispatch_set_covers_wave33(self):
        from nomorals.arena.binding import DESIGN_KINDS, LIFE_KINDS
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
            [k for k in LIFE_KINDS + DESIGN_KINDS
             if k not in handled], [])

    def test_aliases_arena_namespace_only(self):
        from nomorals.arena.binding import classify_arena_verb
        from nomorals.social.chat import control
        self.assertEqual(classify_arena_verb("life"),
                         "arena_life")
        self.assertEqual(classify_arena_verb("needs"),
                         "arena_life_needs")
        self.assertEqual(classify_arena_verb("lifesim"),
                         "arena_life")
        self.assertEqual(classify_arena_verb("gemhunt"),
                         "arena_life_gems")
        for verb in ("challenge", "status", "run", "approve"):
            self.assertIsNone(classify_arena_verb(verb), verb)
        # bare colliding kinds are not stolen
        parsed = control.parse_control("/life")
        self.assertNotEqual(parsed.kind, "arena_life")
        parsed = control.parse_control("/market")
        self.assertNotEqual(parsed.kind, "arena_life_market")

    def test_parity_and_wa_cells(self):
        from nomorals.arena.binding import DESIGN_KINDS, LIFE_KINDS
        from nomorals.social.chat import parity, wa_routes
        matrix = parity.build_matrix()
        self.assertEqual(matrix.completeness_errors(), ())
        self.assertEqual(matrix.counts()["missing"], 0)
        for kind in LIFE_KINDS + DESIGN_KINDS:
            for surface in matrix.surfaces:
                cell = matrix.cell(kind, surface)
                self.assertTrue(cell.reason.strip())
                if cell.verdict is not parity.Verdict.WORKS:
                    self.assertTrue(cell.remedy.strip(),
                                    (kind, surface))
        cells = wa_routes.arena_wa_life_cells()
        self.assertEqual(
            len(cells), 13 * len(wa_routes.WA_ROUTES))
        dcells = wa_routes.design_wa_cells()
        self.assertEqual(
            len(dcells), 8 * len(wa_routes.WA_ROUTES))  # +tokens/checklist
        for cell in cells + dcells:
            self.assertTrue(cell["reason"].strip())
            if cell["verdict"] != "works":
                self.assertTrue(cell["remedy"].strip(), cell)
        self.assertEqual(
            wa_routes.arena_wa_route("arena_life")["render"],
            "buttons_or_list+numbered")
        self.assertIn("fake",
                      wa_routes.design_wa_route(
                          "design_card")["sender"])


class LifeDispatchTests(_ArenaCase):
    def test_every_life_primary_answers_with_buttons(self):
        from nomorals.arena.departments import LIFE_KINDS
        for kind in LIFE_KINDS:
            result = self.handle(
                kind, ctx=_ctx(message_id=f"m-{kind}"))
            self.assertIsNotNone(result, kind)
            self.assertEqual(result.command, kind)
            self.assertTrue((result.reply or "").strip(), kind)
            self.assertFalse(result.duplicate, kind)
            self.assertIsNotNone(result.menu, kind)
            self.assertTrue(
                result.result.get("menu_actions"), kind)
            self.assertTrue(result.result.get("whatsapp"), kind)
            self.assertTrue(result.result.get("telegram"), kind)

    def test_arena_namespace_forms(self):
        result = self.handle(
            "arena", "life", ctx=_ctx(message_id="a1"))
        self.assertEqual(result.command, "arena_life")
        result = self.handle(
            "arena", "life needs eat",
            ctx=_ctx(message_id="a2"), now=NOW + 60)
        self.assertEqual(result.command, "arena_life_needs")
        result = self.handle(
            "arena", "needs", ctx=_ctx(message_id="a3"),
            now=NOW + 120)
        self.assertEqual(result.command, "arena_life_needs")
        # preserved verbs still return None
        self.assertIsNone(self.handle("arena", "status"))

    def test_exactly_once_and_tenant_isolation(self):
        first = self.handle(
            "arena_life_bank", "deposit 100",
            ctx=_ctx(message_id="dup1"))
        self.assertIn("deposited", first.reply)
        again = self.handle(
            "arena_life_bank", "deposit 100",
            ctx=_ctx(message_id="dup1"), now=NOW + 10)
        self.assertTrue(again.duplicate)
        self.assertEqual(again.reply, "")
        other = self.handle(
            "arena_life_bank", "",
            ctx=_ctx(tenant=TENANT2, message_id="t2"))
        self.assertNotIn("savings=100", other.reply)

    def test_menu_number_tap_and_payload(self):
        self.handle("arena_life", ctx=_ctx(message_id="n1"))
        picked = self.menu_text(
            "1", ctx=_ctx(message_id="n2"), now=NOW + 10)
        self.assertEqual(picked.command, "arena_life_needs")
        # another member's number is never claimed
        self.handle("arena_life", ctx=_ctx(message_id="n3"),
                    now=NOW + 20)
        stranger = self.menu_text(
            "1", ctx=_ctx(member=MEMBER2, message_id="n4"),
            now=NOW + 30)
        self.assertIsNone(stranger)
        # native life: payload + arena: tap
        tapped = self.menu_text(
            "life:life_bank", ctx=_ctx(message_id="n5"),
            now=NOW + 40)
        self.assertEqual(tapped.command, "arena_life_bank")
        tapped = self.menu_text(
            "arena:life_gigs", ctx=_ctx(message_id="n6"),
            now=NOW + 50)
        self.assertEqual(tapped.command, "arena_life_gigs")
        # ordinary chat is never eaten
        self.assertIsNone(self.menu_text(
            "hello everyone", ctx=_ctx(message_id="n7"),
            now=NOW + 60))

    def test_snapshot_persist_and_restore(self):
        from nomorals.arena.departments import resolve_departments
        from nomorals.arena.tick_hooks import life_snapshot_path
        self.handle("arena_life_bank", "deposit 250",
                    ctx=_ctx(message_id="s1"))
        path = life_snapshot_path(self.arena.data_dir)
        self.assertTrue(path.exists())
        data = json.loads(path.read_text())
        self.assertIn(TENANT, data)
        # a fresh hub over the same store restores the balance
        hub = resolve_departments(arena=self.arena)
        self.assertEqual(
            hub.life.balance(TENANT, MEMBER)["savings"], 250)
        # wave 34: money lives in the canonical ledger, not the
        # snapshot — the persisted state carries no purse, and a
        # fresh department bound to the same economy restores
        # the balance from the ledger itself.
        self.assertNotIn("accounts", data[TENANT])
        self.assertNotIn("minted", data[TENANT])
        self.assertEqual(
            self.arena.economy.bank_balance(TENANT, MEMBER), 250)
        from nomorals.arena.life_sim import LifeSim
        from nomorals.arena.tick_hooks import load_life_snapshot
        fresh = LifeSim(economy=self.arena.economy)
        self.assertTrue(
            load_life_snapshot(fresh, self.arena.data_dir))
        self.assertEqual(
            fresh.balance(TENANT, MEMBER)["savings"], 250)
        self.assertTrue(fresh.conservation(TENANT)["ok"])

    def test_corrupt_snapshot_moved_aside_named(self):
        from nomorals.arena.life_sim import LifeSim
        from nomorals.arena.tick_hooks import life_snapshot_path, load_life_snapshot
        path = life_snapshot_path(self.arena.data_dir)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{not json")
        life = LifeSim()
        self.assertFalse(
            load_life_snapshot(life, self.arena.data_dir))
        self.assertTrue(life.snapshot_recovery["moved_to"])
        self.assertFalse(path.exists())


class LifeTickTests(_ArenaCase):
    def test_tick_advances_life_once(self):
        self.handle("arena_life", ctx=_ctx(message_id="t1"))
        later = NOW + 90000  # next tenant-local day (UTC default)
        tick = self.arena.tick(
            TENANT, now=later, op_id="tick-life-1")
        self.assertIn("life", tick["hooks"])
        self.assertTrue(tick["hooks"]["life"]["ok"])
        self.assertGreaterEqual(
            tick["hooks"]["life"]["events"], 1)
        # duplicate firing settles nothing twice
        again = self.arena.tick(
            TENANT, now=later, op_id="tick-life-1")
        self.assertEqual(again["hooks"]["life"]["events"], 0)
        # snapshot persisted by the tick
        from nomorals.arena.tick_hooks import life_snapshot_path
        data = json.loads(
            life_snapshot_path(self.arena.data_dir).read_text())
        self.assertTrue(data[TENANT]["processed_days"])

    def test_tick_skips_unused_tenant(self):
        tick = self.arena.tick(
            TENANT2, now=NOW, op_id="tick-unused")
        self.assertEqual(tick["hooks"]["life"]["skipped"],
                         "no_state")
        from nomorals.arena.tick_hooks import life_snapshot_path
        path = life_snapshot_path(self.arena.data_dir)
        if path.exists():
            self.assertNotIn(
                TENANT2, json.loads(path.read_text()))

    def test_life_policy_config_key(self):
        from nomorals.arena.config import validate_patch
        from nomorals.arena.life_sim import DEFAULT_LIFE_POLICY
        patch = validate_patch(
            {"life_sim": {"starting_grant": 5000}})
        self.assertEqual(
            patch["life_sim"]["starting_grant"], 5000)
        with self.assertRaises(ValueError):
            validate_patch({"life_sim": {"bogus": 1}})
        # key set pinned against the department policy
        import nomorals.arena.config as config_mod
        src = Path(config_mod.__file__).read_text()
        for key in DEFAULT_LIFE_POLICY:
            self.assertIn(f'"{key}"', src)


class DesignDispatchTests(_ArenaCase):
    def test_every_design_primary_answers_with_buttons(self):
        from nomorals.arena.binding import DESIGN_KINDS
        for kind in DESIGN_KINDS:
            result = self.handle(
                kind, ctx=_ctx(message_id=f"d-{kind}"))
            self.assertIsNotNone(result, kind)
            self.assertEqual(result.command, kind)
            self.assertTrue((result.reply or "").strip(), kind)
            self.assertIsNotNone(result.menu, kind)
            self.assertTrue(
                result.result.get("menu_actions"), kind)
            self.assertTrue(result.result.get("whatsapp"), kind)
            self.assertTrue(result.result.get("telegram"), kind)

    def test_design_verb_forms_and_usage(self):
        result = self.handle(
            "design", "card rainy Hello Room",
            ctx=_ctx(message_id="v1"))
        self.assertEqual(result.command, "design_card")
        self.assertIn("fake", result.reply)
        result = self.handle(
            "design", "bogus", ctx=_ctx(message_id="v2"))
        self.assertFalse(result.ok)
        self.assertIn("Usage", result.reply)
        result = self.handle(
            "design_identity", "bogus",
            ctx=_ctx(message_id="v3"))
        self.assertFalse(result.ok)
        self.assertIn("unknown season", result.reply)

    def test_compose_into_fake_sender(self):
        result = self.handle(
            "design_card", "quest rainy Hello",
            ctx=_ctx(message_id="f1"))
        self.assertEqual(len(self.design.sender.sent), 1)
        envelope = self.design.sender.sent[0]
        self.assertTrue(envelope["fake"])
        self.assertEqual(envelope["status"],
                         "recorded-not-sent")
        self.assertTrue(envelope["plain"])
        self.assertTrue(envelope["accessible"])
        self.assertTrue(envelope["alt_text"])
        self.assertTrue(envelope["card_svg"].startswith("<svg"))
        self.assertTrue(all(h["fake"]
                            for h in envelope["hooks"]))
        self.assertIn("recorded-not-sent", result.reply)
        # duplicate message id: no second send, empty reply
        again = self.handle(
            "design_card", "quest rainy Hello",
            ctx=_ctx(message_id="f1"), now=NOW + 10)
        self.assertTrue(again.duplicate)
        self.assertEqual(again.reply, "")
        self.assertEqual(len(self.design.sender.sent), 1)

    def test_preview_platforms_and_gaps(self):
        result = self.handle(
            "design_preview", "whatsapp rainy",
            ctx=_ctx(message_id="p1"))
        self.assertIn("Preview on whatsapp", result.reply)
        self.assertIn("plain twin", result.reply)
        self.assertIn("gaps:", result.reply)
        result = self.handle(
            "design_preview", "bogusplatform",
            ctx=_ctx(message_id="p2"))
        self.assertFalse(result.ok)

    def test_menu_number_tap_payload_and_recency(self):
        self.handle("design", ctx=_ctx(message_id="dm1"))
        picked = self.menu_text(
            "2", ctx=_ctx(message_id="dm2"), now=NOW + 10)
        self.assertEqual(picked.command, "design_card")
        tapped = self.menu_text(
            "design:design_audit", ctx=_ctx(message_id="dm3"),
            now=NOW + 20)
        self.assertEqual(tapped.command, "design_audit")
        tapped = self.menu_text(
            "arena:design_benchmark",
            ctx=_ctx(message_id="dm4"), now=NOW + 30)
        self.assertEqual(tapped.command, "design_benchmark")
        # recency: life menu opened after design wins the number
        self.handle("design", ctx=_ctx(message_id="dm5"),
                    now=NOW + 40)
        self.handle("arena_life", ctx=_ctx(message_id="dm6"),
                    now=NOW + 50)
        picked = self.menu_text(
            "1", ctx=_ctx(message_id="dm7"), now=NOW + 60)
        self.assertEqual(picked.command, "arena_life_needs")
        # and design opened last wins it back
        self.handle("design", ctx=_ctx(message_id="dm8"),
                    now=NOW + 70)
        picked = self.menu_text(
            "1", ctx=_ctx(message_id="dm9"), now=NOW + 80)
        self.assertEqual(picked.command, "design_identity")


if __name__ == "__main__":
    unittest.main()
