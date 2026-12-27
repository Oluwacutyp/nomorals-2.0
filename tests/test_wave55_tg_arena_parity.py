"""Wave 55: TG arena surface parity root audit + fix.

Live report: TG arena showed nothing carnival etc.  Root
causes pinned here (fake legs only, no network):

* arena home was the wave-26 core menu (9 actions) — no
  carnival/guild/saga/land/Rich List/board doors at all;
* saga (wave 46/47) was never integrated: /arena saga fell
  through to the content arena, /arena_saga did not parse;
* native carnival:/guild:/saga: taps were gated out by the
  runtime menu hook and callback_may_run;
* board replies (incl. refusals) carried no menu;
* carnival/guild dynamic menus and the land menu had no
  way back home; land numbered text rendered twice;
* WA route menu set missed carnival/guild/motion/saga.

TG and WA render from one menu model: inline keyboard vs
list/buttons, numbered fallback everywhere.
"""
from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime, timezone

NOW = datetime(2026, 1, 5, 12,
               tzinfo=timezone.utc).timestamp()
TG = ("telegram-bot", "telegram-bot:-100999")
WA = ("whatsapp", "whatsapp:120363000000@g.us")


def _ctx(platform, tenant, member="ada", message_id=""):
    from nomorals.arena.binding import ArenaCommandContext
    return ArenaCommandContext(
        platform=platform,
        chat_id=tenant.split(":", 1)[1], chat_key=tenant,
        chat_kind="group", sender_id=member,
        sender_name="Ada", message_id=message_id)


class _Case(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        from nomorals.arena.engine import Arena
        self.arena = Arena(
            data_dir=os.path.join(self._tmp.name, "a"),
            economy_dir=os.path.join(self._tmp.name, "e"))
        self._seq = 0

    def handle(self, kind, tail="", surface=TG, now=NOW):
        from nomorals.arena.binding import handle_arena_command
        self._seq += 1
        return handle_arena_command(
            kind, tail,
            _ctx(surface[0], surface[1],
                 message_id=f"m{self._seq}"),
            arena=self.arena, now=now)

    def menu_text(self, text, surface=TG, now=NOW):
        from nomorals.arena.binding import handle_arena_menu_text
        self._seq += 1
        return handle_arena_menu_text(
            text,
            _ctx(surface[0], surface[1],
                 message_id=f"m{self._seq}"),
            arena=self.arena, now=now)


class HomeDirectoryTests(_Case):
    def test_home_names_departments_both_surfaces(self):
        for surface, kind in ((TG, "inline_keyboard"),
                              (WA, "list")):
            res = self.handle("arena", "menu", surface)
            self.assertEqual(res.command, "arena_home")
            self.assertEqual(res.menu["kind"], kind)
            for word in ("Play", "carnival", "World",
                         "land", "guilds", "saga"):
                self.assertIn(word, res.reply)
            actions = res.result["actions"]
            self.assertLessEqual(len(actions), 10)
            self.assertIn("play_menu", actions)
            self.assertIn("world_menu", actions)

    def test_two_taps_home_to_carnival_guild_saga(self):
        self.handle("arena", "menu")
        play = self.menu_text("arena:play_menu")
        self.assertEqual(play.result["opened_menu"],
                         "play_menu")
        for word in ("Carnival", "Guild hall", "Saga",
                     "Board", "Casino", "Championship"):
            self.assertIn(word, play.reply)
        carnival = self.menu_text("arena:carnival")
        self.assertEqual(carnival.command, "arena_carnival")
        self.assertIn("Carnival", carnival.reply)
        self.assertEqual(carnival.menu["kind"],
                         "inline_keyboard")
        ids = [a["id"] for a in
               carnival.result["menu_actions"]]
        self.assertIn("dept_home", ids)

    def test_numbered_home_play_world_land(self):
        self.handle("arena_home", "", WA)
        world = self.menu_text("6", WA)  # World door
        self.assertEqual(world.result["opened_menu"],
                         "world_menu")
        for word in ("Land office", "Rich List",
                     "Guild hall", "Saga", "Empire"):
            self.assertIn(word, world.reply)
        land = self.menu_text("1", WA)
        self.assertEqual(land.command, "arena_land")
        self.assertEqual(land.menu["kind"], "list")
        # numbered land menu renders once, with a home door
        self.assertEqual(land.reply.count("Districts & plots"),
                         1)
        ids = [a["id"] for a in land.result["menu_actions"]]
        self.assertIn("dept_home", ids)

    def test_dept_home_tap_returns_home(self):
        self.handle("arena_carnival")
        home = self.menu_text("arena:dept_home")
        self.assertEqual(home.command, "arena_home")
        self.assertIn("Play", home.reply)


class SagaIntegrationTests(_Case):
    def test_saga_catalog_pinned_everywhere(self):
        from nomorals.arena import binding, departments
        from nomorals.social.chat import control, parity, wa_routes
        kinds = list(binding.SAGA_KINDS)
        self.assertEqual(len(kinds), 5)
        self.assertEqual(list(departments.SAGA_KINDS), kinds)
        self.assertEqual(list(control.ARENA_SAGA_COMMANDS),
                         kinds)
        self.assertEqual(
            list(wa_routes.ARENA_WA_SAGA_COMMANDS), kinds)
        self.assertEqual(len(binding.ALL_ARENA_KINDS), 511)  # +300 floor, +2 armoury/hire, +1 canary, +5 empire hub/index
        self.assertEqual(len(control.ARENA_ALL_COMMANDS), 511)  # +300 floor, +2 armoury/hire, +1 canary, +5 empire hub/index
        self.assertEqual(len(parity.ARENA_ALL_KINDS), 511)  # +300 floor, +2 armoury/hire, +1 canary, +5 empire hub/index
        self.assertEqual(
            len(wa_routes.ARENA_WA_ALL_COMMANDS), 511)  # +300 floor, +2 armoury/hire, +1 canary, +5 empire hub/index
        self.assertEqual(
            len(departments.all_catalog_entries()), 211)  # +2 armoury/hire, +1 canary, +5 empire hub/index
        for kind in kinds:
            self.assertIn(kind, control.PUBLIC_COMMANDS)
            self.assertIn(kind, control.ARENA_MENU_COMMANDS)
            self.assertIn(kind, binding.ARENA_MENU_KINDS)
            self.assertEqual(
                binding.classify_arena_verb(kind[6:]), kind)
            parsed = control.parse_control(f"/{kind}")
            self.assertEqual(parsed.kind, kind)
            self.assertTrue(
                control.caller_may_run(kind, False))
        self.assertEqual(control.command_scope("arena", "saga"),
                         "public")

    def test_saga_command_menu_both_surfaces(self):
        for surface, kind in ((TG, "inline_keyboard"),
                              (WA, "list")):
            res = self.handle("arena", "saga", surface)
            self.assertEqual(res.command, "arena_saga")
            self.assertTrue(res.ok)
            self.assertEqual(res.menu["kind"], kind)
            ids = [a["id"] for a in
                   res.result["menu_actions"]]
            self.assertIn("saga_choose_1", ids)
            self.assertIn("home", ids)
            self.assertEqual(res.result["menu"], "saga")

    def test_saga_nested_verb_and_stance_tap(self):
        res = self.handle("arena", "saga")
        self.assertTrue(res.ok)
        chosen = self.menu_text("arena:saga_choose_1")
        self.assertEqual(chosen.command, "arena_saga_choose")
        self.assertTrue(chosen.ok)
        rep = self.handle("arena", "saga rep")
        self.assertEqual(rep.command, "arena_saga_rep")
        native = self.menu_text("saga:history")
        self.assertEqual(native.command, "arena_saga_history")

    def test_saga_number_claims_most_recent_menu(self):
        self.handle("arena_saga", "", TG, now=NOW)
        picked = self.menu_text("4", TG, now=NOW + 5)
        # saga menu: 1-3 stances, 4 reputation
        self.assertEqual(picked.command, "arena_saga_rep")


class NativePayloadGateTests(_Case):
    def test_callback_gate_admits_native_payloads(self):
        from nomorals.social.chat.control import callback_may_run
        for payload in ("carnival:carnival_pass",
                        "guild:guild_board", "saga:choose_1",
                        "cup:cup_enter", "land:land_districts",
                        "arena:saga_choose_1", "arena:saga",
                        "arena:carnival", "arena:guild",
                        "arena:land", "arena:rich_list",
                        "arena:play_menu", "arena:world_menu"):
            self.assertTrue(callback_may_run(payload, False),
                            payload)
        self.assertFalse(
            callback_may_run("arena:nope_nope", False))

    def test_native_taps_dispatch(self):
        carnival = self.menu_text("carnival:carnival_board")
        self.assertEqual(carnival.command,
                         "arena_carnival_board")
        guild = self.menu_text("guild:guild_board")
        self.assertEqual(guild.command, "arena_guild_board")


class BoardMenuTests(_Case):
    def test_board_refusal_carries_menu_both_surfaces(self):
        for surface, kind in ((TG, "inline_keyboard"),
                              (WA, "list")):
            res = self.handle("arena", "board", surface)
            self.assertEqual(res.command, "arena_board")
            self.assertIsNotNone(res.menu)
            self.assertEqual(res.menu["kind"], kind)
            self.assertIn("Roll dice", res.reply)
        legacy = self.handle("arena", "monopoly")
        self.assertEqual(legacy.command, "arena_board")
        self.assertIsNotNone(legacy.menu)


class ParityRouteTests(unittest.TestCase):
    def test_wa_route_menu_render_for_departments(self):
        from nomorals.social.chat.wa_routes import arena_wa_route
        for kind in ("arena_carnival", "arena_guild",
                     "arena_saga", "arena_board",
                     "arena_land", "arena_rich_list"):
            route = arena_wa_route(kind, chat_kind="group")
            self.assertEqual(
                route["render"],
                "buttons_or_list+numbered", kind)

    def test_parity_cells_saga_board_home(self):
        from nomorals.social.chat.parity import REQUIRED_CELLS, Verdict
        cells = {(k, s): v for k, s, v in REQUIRED_CELLS}
        self.assertEqual(
            cells[("arena_saga", "telegram-public")],
            Verdict.WORKS)
        self.assertEqual(
            cells[("arena_board", "telegram-public")],
            Verdict.WORKS)


if __name__ == "__main__":
    unittest.main()
