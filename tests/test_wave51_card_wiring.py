"""Wave 51 builder B: Card Atelier packets wired into land /
rich-list / tournament delivery; arena_land_card /
arena_rich_list_card / arena_tournament_card declared in
control/catalog/parity/WA/runtime.

Fake legs only: arena state in tmp dirs, atelier fake
transport, no network, no live send.  The old needs_rasterize /
rasterization_required_for_live flags are replaced by a real
PNG (png_ready) or a labelled absence — asserted, not assumed.
Live photo/tap proof with Stephanie remains owed (parity
degraded).  Arena total 159 -> 162 (+3 card) -> 163 (+1 dice).
"""
from __future__ import annotations

import base64
import hashlib
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TENANT = "whatsapp:120363000000@g.us"
DAY = datetime(2026, 1, 5, 12,
               tzinfo=timezone.utc).timestamp()
CARD_KINDS = ["arena_land_card", "arena_rich_list_card",
              "arena_tournament_card"]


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
    def test_card_catalog_pinned_everywhere(self):
        from nomorals.arena import binding, departments
        from nomorals.arena.card_delivery import (
            CARD_COMMAND_INTENTS,
            card_integrator_bundle,
            catalog_entries,
            control_entries,
            parity_cells,
        )
        from nomorals.designux.card_atelier import atelier_integrator_bundle
        from nomorals.social.chat import control, parity, wa_routes

        self.assertEqual(
            [e["name"] for e in CARD_COMMAND_INTENTS], CARD_KINDS)
        self.assertEqual(
            [e["name"] for e in catalog_entries()], CARD_KINDS)
        self.assertEqual(
            [e["kind"] for e in control_entries()], CARD_KINDS)
        self.assertEqual(list(departments.CARD_KINDS), CARD_KINDS)
        self.assertEqual(list(binding.CARD_KINDS), CARD_KINDS)
        self.assertEqual(
            list(control.ARENA_CARD_COMMANDS), CARD_KINDS)
        self.assertEqual(
            list(wa_routes.ARENA_WA_CARD_COMMANDS), CARD_KINDS)
        self.assertEqual(set(parity.ARENA_CARD_KINDS),
                         set(CARD_KINDS))
        bundle = card_integrator_bundle()
        self.assertEqual(
            [e["name"] for e in bundle["catalog"]], CARD_KINDS)
        self.assertTrue(bundle["fake_legs"])
        atelier = atelier_integrator_bundle()
        self.assertEqual(
            [c["name"] for c in atelier["commands"]], CARD_KINDS)
        self.assertTrue(all(c["wired"]
                            for c in atelier["commands"]))
        # parity cells declared: numbered works, photo degraded
        cells = parity_cells()
        self.assertEqual(len(cells), 9)
        for cell in cells:
            self.assertEqual(
                cell["status"],
                "works" if cell["surface"] == "numbered"
                else "degraded")
        # arena totals: 159 -> 162 card -> 163 dice (+1) -> 203 (carnival/guild/motion/saga/seasonal/deep, w57 repin)
        self.assertEqual(len(binding.ALL_ARENA_KINDS), 203)
        self.assertEqual(len(control.ARENA_ALL_COMMANDS), 203)
        self.assertEqual(len(parity.ARENA_ALL_KINDS), 203)
        self.assertEqual(
            len(wa_routes.ARENA_WA_ALL_COMMANDS), 203)
        self.assertEqual(
            len(departments.all_catalog_entries()), 203)
        for kind in CARD_KINDS:
            self.assertIn(kind, binding.ARENA_MENU_KINDS)
            self.assertIn(kind, control.ARENA_MENU_COMMANDS)
            self.assertIn(kind, parity.ARENA_MENU_KINDS)
            self.assertIn(kind, wa_routes.ARENA_WA_MENU_COMMANDS)
            self.assertEqual(
                binding.classify_arena_verb(kind[6:]), kind)
        # bare verbs never stolen
        self.assertEqual(binding.classify_arena_verb("land"),
                         "arena_land")
        self.assertEqual(
            binding.classify_arena_verb("rich_list"),
            "arena_rich_list")
        self.assertEqual(
            binding.classify_arena_verb("tournament"),
            "arena_tournament")
        self.assertIsNone(
            binding.classify_arena_verb("card_nope"))

    def test_control_registry_public_scope(self):
        from nomorals.social.chat import control
        grouped = {k for _t, ks in control.LIST_GROUPS
                   for k in ks}
        for kind in CARD_KINDS:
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
        # quote-scoped land-card tap is public-surface authority
        self.assertTrue(control.callback_may_run(
            "arena:lc_buy_abc123", False))
        self.assertTrue(control.callback_may_run(
            "arena:rich_list_slots", False))
        catalog = control.list_catalog(public_only=True)
        for kind in CARD_KINDS:
            self.assertIn(f"/{kind}", catalog)

    def test_runtime_literal_dispatch_set_covers_cards(self):
        src = (REPO / "nomorals" / "agents" / "partner"
               / "runtime.py").read_text()
        for kind in CARD_KINDS:
            self.assertIn(f'"{kind}"', src, kind)

    def test_parity_matrix_missing_zero(self):
        from nomorals.social.chat import parity, wa_routes
        matrix = parity.build_matrix()
        self.assertEqual(matrix.completeness_errors(), ())
        self.assertEqual(matrix.counts()["missing"], 0)
        card = [c for c in matrix.cells
                if c.command in CARD_KINDS]
        self.assertEqual(len(card), 3 * len(matrix.surfaces))
        for cell in card:
            if cell.verdict.value != "works":
                self.assertTrue(cell.remedy.strip(), cell)
        # photo surfaces degraded until live proof, not works
        for kind, surface in (
                ("arena_land_card", "whatsapp-group"),
                ("arena_rich_list_card", "telegram-public"),
                ("arena_tournament_card", "telegram-personal")):
            self.assertEqual(
                matrix.cell(kind, surface).verdict.value,
                "degraded", (kind, surface))
        cells = wa_routes.arena_wa_card_cells()
        self.assertEqual(len(cells), 3 * len(wa_routes.WA_ROUTES))
        for kind in CARD_KINDS:
            route = wa_routes.arena_wa_route(kind)
            # wave 52: PNG photo lane heads the card reply
            self.assertEqual(
                route["render"],
                "photo+caption+buttons_or_list+numbered")
            self.assertIsNotNone(route["route"])


class PacketWiringTests(unittest.TestCase):
    def test_land_packet_atelier_png_no_flag(self):
        from nomorals.arena.land_card import (
            FakeLandCardTransport,
            audit_land_card,
            deliver_land_card,
            land_card_quote,
        )
        from nomorals.designux.card_atelier import pillow_status
        card = land_card_quote(
            tenant="t", member="ada",
            district={"id": "vi", "name": "Victoria Island",
                      "tier": "prime", "supply": 12,
                      "available": 3},
            list_prices=[50000], wallet=100000, theme="neon")
        self.assertNotIn("needs_rasterize", card["image"])
        self.assertNotIn("needs_rasterize", card["header"])
        self.assertTrue(audit_land_card(card)["ok"])
        # caption disclosure law rides the photo leg unchanged
        self.assertIn("List:", card["caption"])
        self.assertIn("You:", card["caption"])
        self.assertEqual(
            card["packets"]["whatsapp"]["caption"],
            card["caption"])
        self.assertEqual(
            card["packets"]["whatsapp"]["image"]["sha256"],
            card["image"]["sha256"])
        if pillow_status()["available"]:
            self.assertEqual(card["raster_status"], "png_ready")
            raw = base64.b64decode(card["image"]["b64"])
            self.assertEqual(raw[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(
                card["image"]["sha256"],
                hashlib.sha256(raw).hexdigest())
        else:
            self.assertTrue(card["raster_status"].startswith(
                "raster_unavailable"))
        # fake legs carry the atelier image, dedupe by quote
        transport = FakeLandCardTransport()
        receipts = deliver_land_card(card, transport)
        self.assertEqual(len(receipts), 3)
        self.assertTrue(all(r["ok"] for r in receipts))
        again = deliver_land_card(card, transport)
        self.assertTrue(all(r["duplicate"] for r in again))

    def test_rich_packet_atelier_png_no_flag(self):
        from nomorals.arena.rich_list import (
            audit_rich_list,
            build_rich_list_packet,
            deliver_rich_list_packet,
        )
        from nomorals.designux.card_atelier import pillow_status
        packet = build_rich_list_packet(
            [{"display_name": "Adaeze", "net_worth": 900000,
              "land_count": 12, "office": "president",
              "previous_rank": 3},
             {"display_name": "Bola", "net_worth": 700000,
              "land_count": 8}],
            tenant="t", now=DAY)
        self.assertNotIn("rasterization_required_for_live",
                         packet["image"])
        self.assertIsNotNone(packet["card_art"])
        self.assertTrue(packet["card_art"]["audit"]["ok"])
        if pillow_status()["available"]:
            self.assertEqual(packet["raster_status"], "png_ready")
            raw = base64.b64decode(packet["image"]["b64"])
            self.assertEqual(raw[:8], b"\x89PNG\r\n\x1a\n")
        # movement words, never invented arrows, in atelier alt
        self.assertIn("up 2", packet["card_art"]["alt_text"])
        sent = []
        ok = deliver_rich_list_packet(
            packet, surface="whatsapp",
            transport=lambda s, leg: sent.append((s, leg))
            or "msg-1")
        self.assertEqual(ok["status"], "sent")
        self.assertEqual(sent[0][1]["image"]["sha256"],
                         packet["image"]["sha256"])
        audit = audit_rich_list()
        self.assertTrue(audit["card_art_wired"])
        self.assertNotIn("rasterization_required_for_live", audit)
        # empty board: labelled absence, no invented card
        empty = build_rich_list_packet([], now=DAY)
        self.assertIsNone(empty["card_art"])
        self.assertTrue(empty["raster_status"].startswith(
            "no_entries_no_card"))

    def test_tournament_adapter_and_fake_legs(self):
        from nomorals.arena.card_delivery import (
            build_tournament_card_packet,
            deliver_card_packet,
            tournament_bracket_input,
        )
        from nomorals.designux.card_atelier import FakeCardArtTransport
        cup = {"name": "Empire Cup", "prize_pool": 250000,
               "champion": "e1",
               "entrants": [{"id": "e1", "name": "Ada"},
                            {"id": "e2", "name": "Bola"}],
               "matches": [
                   {"round": 1, "kind": "bracket",
                    "label": "Semifinal", "a_name": "Ada",
                    "b_name": "Bola", "winner_name": "Ada",
                    "score": "3-1"},
                   {"round": 2, "kind": "bracket",
                    "label": "Final", "a_name": "Ada",
                    "b_name": "TBD", "winner_name": "",
                    "score": ""}]}
        bracket = tournament_bracket_input(cup)
        self.assertEqual([r["name"] for r in bracket["rounds"]],
                         ["Semifinal", "Final"])
        self.assertEqual(bracket["champion"], "Ada")
        packet = build_tournament_card_packet(
            cup, tenant="t", theme="royal")
        self.assertIn("to play", packet["alt_text"])
        self.assertTrue(packet["audit"]["ok"])
        # registration cup: no bracket invented
        self.assertIsNone(build_tournament_card_packet(
            {"name": "Cup", "matches": []}, tenant="t"))
        # fake legs: pending / sent / deduped / failed
        pending = deliver_card_packet(packet, None)
        self.assertTrue(all(l["status"] == "pending"
                            for l in pending))
        transport = FakeCardArtTransport()
        sent = deliver_card_packet(packet, transport,
                                   recipient="g")
        self.assertTrue(all(l["status"] == "sent"
                            for l in sent))
        again = deliver_card_packet(packet, transport,
                                    recipient="g")
        self.assertTrue(all(l["status"] == "deduped"
                            for l in again))
        failing = FakeCardArtTransport(fail=("telegram",))
        legs = deliver_card_packet(packet, failing,
                                   recipient="g")
        by_channel = {l["channel"]: l["status"] for l in legs}
        self.assertEqual(by_channel["telegram"], "failed")
        self.assertEqual(by_channel["whatsapp"], "sent")


class DispatchTests(_ArenaCase):
    def test_every_card_primary_answers_with_menu(self):
        for kind in CARD_KINDS:
            result = self.handle(kind)
            self.assertIsNotNone(result, kind)
            self.assertTrue(result.reply.strip(), kind)
            self.assertIn("1.", result.reply, kind)
            self.assertIsNotNone(result.menu, kind)
            self.assertIn(result.menu["kind"],
                          ("buttons", "list"), kind)
            # wave 52: PNG photo lane heads the card reply
            self.assertEqual(
                result.wa_route["render"],
                "photo+caption+buttons_or_list+numbered", kind)
            self.assertTrue(result.result["delivery"], kind)
            self.assertTrue(all(
                leg["status"] == "pending"
                for leg in result.result["delivery"]), kind)
        # verb namespace + theme pin
        result = self.handle("arena", "land_card neon")
        self.assertEqual(result.command, "arena_land_card")
        self.assertEqual(result.result["theme"], "neon")
        self.assertIsNone(self.handle("arena", "card_nope"))
        self.assertIsNone(self.handle("arena_card_nope"))

    def test_land_card_unknown_district_and_usage(self):
        result = self.handle("arena_land_card", "nope_district")
        self.assertFalse(result.ok)
        self.assertIn("unknown_district", result.reply)
        self.assertIn("1.", result.reply)  # buttons, never silent
        usage = self.handle("arena_rich_list_card", "bogus")
        self.assertFalse(usage.ok)
        self.assertIn("Usage:", usage.reply)

    def test_rich_card_empty_then_published(self):
        result = self.handle("arena_rich_list_card")
        self.assertTrue(result.ok)
        self.assertIsNone(result.result["card_art"])
        self.assertTrue(result.result["raster_status"]
                        .startswith("no_entries_no_card"))
        self.assertIn("No tycoons ranked yet", result.reply)
        hub = self.hub()
        hub.markets.publish_lists(
            TENANT, now=DAY,
            externals={"adaeze": {"wallet": 900000},
                       "bola": {"wallet": 700000}})
        result = self.handle("arena_rich_list_card", "royal")
        self.assertTrue(result.ok)
        self.assertIsNotNone(result.result["card_art"])
        self.assertEqual(result.result["theme"], "royal")
        self.assertIn("adaeze", result.reply)
        # numbered pick 1 = Slots leaf
        picked = self.menu_text("1")
        self.assertEqual(picked.command, "arena_slots")
        self.assertTrue(picked.ok)

    def test_tournament_card_registration_then_seeded(self):
        result = self.handle("arena_tournament_card")
        self.assertTrue(result.ok)
        self.assertIsNone(result.result["card_art"])
        self.assertEqual(result.result["card_reason"],
                         "bracket_not_seeded")
        self.assertIn("No bracket card yet", result.reply)
        # card button tap enters the championship leaf
        tap = self.menu_text("arena:cup_enter")
        self.assertEqual(tap.command, "arena_tournament_enter")
        # seed the bracket (room owner force), card renders
        forced = self.handle(
            "arena_tournament_advance", "force",
            ctx=_ctx(message_id="force1", owner=True))
        self.assertTrue(forced.ok, forced.reply)
        result = self.handle("arena_tournament_card", "lagos_pop")
        self.assertTrue(result.ok)
        self.assertIsNotNone(result.result["card_art"])
        self.assertTrue(
            result.result["card_art"]["audit"]["ok"])
        self.assertIn("to play", result.reply)
        # telegram surface: inline keyboard, 64-byte callbacks
        tg = self.handle(
            "arena_tournament_card",
            ctx=_ctx(message_id="tg1", platform="telegram"))
        self.assertEqual(tg.menu["kind"], "inline_keyboard")
        for row in tg.menu["keyboard"]:
            for btn in row:
                self.assertLessEqual(
                    len(btn["callback_data"].encode()), 64)

    def test_duplicate_message_id_stands_down(self):
        first = self.handle(
            "arena_land_card", ctx=_ctx(message_id="dup1"))
        self.assertTrue(first.reply.strip())
        second = self.handle(
            "arena_land_card", ctx=_ctx(message_id="dup1"))
        self.assertTrue(second.duplicate)
        self.assertEqual(second.reply, "")


if __name__ == "__main__":
    unittest.main()
