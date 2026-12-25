"""Wave 86 slice C: arena bound-payload budget + stale taps.

Breaker: carnival/masquerade/seasonal child action ids >31 chars
minted bound wire ids over the 47-byte signed-callback budget;
actionable() raised and the WHOLE Telegram keyboard fell back to
numbered text.  Native ``seasonal:`` payloads were gated out in
the runtime arena hook.  Unknown/expired button-shaped taps were
silently eaten on most paths (stale taps 3/10).

Root fix pinned here: long ids ride by token indirection
(``ix:<token>:~<index>``) resolved through the registration,
short ids keep the readable legacy wire, every direct tail
parser resolves indirection, seasonal: reaches binding, and
stale taps answer in words without moving money.
"""
from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime, timezone

TENANT = "telegram:-100999"
NOW = datetime(2026, 1, 5, 12, tzinfo=timezone.utc).timestamp()

LONG_IDS = [
    "carnival_stall_stall-0123456789ab",
    "carnival_play_game-0123456789ab_clever",
    "carnival_cheer_show-0123456789ab",
    "carnival_tip_show-0123456789ab_500",
    "carnival_ball_dance_guest-0123456789ab_graceful",
    "carnival_ball_whisper_guest-0123456789ab",
    "seasonal_join_orthodox_good_friday",
    "seasonal_equip_keeper_of_the_longest_night",
    "carnival_home",
    "dept_home",
]


def _menu(ids=LONG_IDS):
    from nomorals.arena.menus import Menu, MenuAction
    return Menu(id="carnival_home", title="Carnival",
                actions=[MenuAction(i, i, "arena_carnival")
                         for i in ids])


def _bound(menu=None, **kw):
    from nomorals.arena.menus import bind_menu
    return bind_menu(menu or _menu(), tenant=TENANT, room=TENANT,
                     member="42", platform="telegram-bot", **kw)


class BudgetTests(unittest.TestCase):
    def test_every_child_wire_fits_signed_budget(self):
        from nomorals.social.chat.interactive import (
            CALLBACK_PAYLOAD_LIMIT)
        bound = _bound()
        for action_id in LONG_IDS:
            wire = bound.wire_id(action_id)
            self.assertLessEqual(
                len(wire.encode()), CALLBACK_PAYLOAD_LIMIT, wire)

    def test_long_ids_indirect_short_ids_legacy(self):
        bound = _bound()
        self.assertRegex(
            bound.wire_id(LONG_IDS[0]), r"^ix:[0-9a-f]+:~0$")
        self.assertTrue(
            bound.wire_id("carnival_home").endswith(
                ":carnival_home"))

    def test_whole_keyboard_survives_actionable(self):
        # the exact last-mile that used to raise and drop every
        # button to numbered text
        from nomorals.social.chat.tgbot_buttons import actionable
        bound = _bound()
        pairs = [(i, "/" + bound.wire_id(i)) for i in LONG_IDS]
        msg = actionable(
            "reply", [pairs[i:i + 2]
                      for i in range(0, len(pairs), 2)])
        self.assertEqual(
            sum(len(row) for row in msg.buttons), len(LONG_IDS))

    def test_telegram_render_keeps_every_button(self):
        from nomorals.arena.menus import render_telegram
        menu = _menu()
        rendered = render_telegram(menu, bound=_bound(menu))
        buttons = [b for row in rendered["keyboard"] for b in row]
        self.assertEqual(len(buttons), len(LONG_IDS))
        for button in buttons:
            self.assertLessEqual(
                len(button["callback_data"].encode()), 47)

    def test_indirect_tap_dispatches_full_action(self):
        from nomorals.social.chat.interactive import (
            TapContext, dispatch_tap)
        bound = _bound()
        seen = []
        result = dispatch_tap(
            bound.wire_id(LONG_IDS[4]),
            TapContext(tenant=TENANT, room=TENANT, member="42",
                       message_id="tap-1",
                       platform="telegram-bot"),
            lambda command, args, params, ctx:
                seen.append(command) or command)
        self.assertTrue(result.ok, result.reason)
        self.assertEqual(result.action_id, LONG_IDS[4])
        self.assertEqual(seen, [f"arena:{LONG_IDS[4]}"])

    def test_direct_parsers_resolve_indirection(self):
        from nomorals.arena.menus import parse_reply
        menu = _menu()
        bound = _bound(menu)
        for action_id in LONG_IDS:
            self.assertEqual(
                parse_reply(bound.wire_id(action_id), menu),
                action_id)

    def test_legacy_wire_still_resolves(self):
        from nomorals.arena.menus import parse_reply
        from nomorals.social.chat.interactive import (
            resolve_wire_action_id)
        legacy = "ix:deadbeefcafe:carnival_home"
        self.assertEqual(resolve_wire_action_id(legacy),
                         "carnival_home")
        self.assertEqual(parse_reply(legacy, _menu()),
                         "carnival_home")

    def test_unknown_indirect_token_is_stale_not_guessed(self):
        from nomorals.social.chat.interactive import (
            resolve_wire_action_id, wire_binding_state)
        self.assertEqual(
            resolve_wire_action_id("ix:deadbeefcafe:~0"), "")
        self.assertEqual(
            wire_binding_state("ix:deadbeefcafe:~0"), "unknown")

    def test_control_gate_admits_indirect_and_seasonal(self):
        from nomorals.social.chat.control import callback_may_run
        bound = _bound()
        self.assertTrue(callback_may_run(
            bound.wire_id(LONG_IDS[6])))
        self.assertTrue(callback_may_run(
            "seasonal:seasonal_join_orthodox_good_friday"))
        self.assertTrue(callback_may_run(
            "arena:seasonal_join_orthodox_good_friday"))

    def test_very_long_action_id_binds(self):
        # seasonal equip slugs can pass the old 48-char id cap;
        # the id is registration-side, the wire stays short
        long_id = "seasonal_equip_" + "x" * 60
        from nomorals.arena.menus import Menu, MenuAction
        menu = Menu(id="seasonal_home", title="Titles", actions=[
            MenuAction(long_id, "Wear title", "arena_seasonal"),
            MenuAction("dept_home", "Home", "arena_home")])
        bound = _bound(menu)
        self.assertLessEqual(
            len(bound.wire_id(long_id).encode()), 47)


class _ArenaCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        from nomorals.arena.engine import Arena
        self.arena = Arena(
            data_dir=os.path.join(self._tmp.name, "a"),
            economy_dir=os.path.join(self._tmp.name, "e"))
        self._seq = 0
        self.arena.economy.verify_member(TENANT, "42")
        self.arena.economy.award(
            TENANT, "42", 50000, "test seed", op_id="seed:42")

    def ctx(self):
        from nomorals.arena.binding import ArenaCommandContext
        self._seq += 1
        return ArenaCommandContext(
            platform="telegram-bot", chat_id="-100999",
            chat_key=TENANT, chat_kind="group", sender_id="42",
            sender_name="Ada", message_id=f"m{self._seq}")

    def command(self, kind, tail=""):
        from nomorals.arena.binding import handle_arena_command
        return handle_arena_command(
            kind, tail, self.ctx(), arena=self.arena, now=NOW)

    def menu_text(self, text):
        from nomorals.arena.binding import handle_arena_menu_text
        return handle_arena_menu_text(
            text, self.ctx(), arena=self.arena, now=NOW)

    def assert_keyboard_survives(self, result):
        """Bind the reply's real menu_actions the way the
        runtime does and prove actionable() keeps every
        button inside the signed budget."""
        from nomorals.arena.menus import Menu, MenuAction, bind_menu
        from nomorals.social.chat.tgbot_buttons import actionable
        actions = (result.result or {}).get("menu_actions") or []
        self.assertTrue(actions, result.reply)
        menu = Menu(
            id="carnival_home", title="menu",
            actions=[MenuAction(a["id"], a["label"],
                                a.get("command") or "")
                     for a in actions])
        bound = bind_menu(menu, tenant=TENANT, room=TENANT,
                          member="42", platform="telegram-bot")
        pairs = [(a["label"], "/" + bound.wire_id(a["id"]))
                 for a in actions]
        msg = actionable(
            result.reply,
            [pairs[i:i + 2] for i in range(0, len(pairs), 2)])
        self.assertEqual(
            sum(len(row) for row in msg.buttons), len(actions))
        return bound, actions


class LastMileKeyboardTests(_ArenaCase):
    def test_carnival_children_keep_keyboard(self):
        self.command("arena_carnival")
        for kind in ("arena_carnival_stalls",
                     "arena_carnival_games",
                     "arena_carnival_shows"):
            result = self.command(kind)
            bound, actions = self.assert_keyboard_survives(result)
            # 31 chars is the exact legacy-wire ceiling
            # (ix:<12-hex>: + 31 = 47); stalls/shows pass it
            self.assertTrue(
                any(len(a["id"]) >= 31 for a in actions), kind)

    def test_carnival_game_approach_children(self):
        self.command("arena_carnival")
        games = self.command("arena_carnival_games")
        game_id = next(
            a["id"] for a in games.result["menu_actions"]
            if a["id"].startswith("carnival_game_"))
        result = self.menu_text(f"arena:{game_id}")
        _bound_menu, actions = self.assert_keyboard_survives(
            result)
        self.assertTrue(any(
            a["id"].startswith("carnival_play_")
            for a in actions))

    def test_masquerade_children_keep_keyboard(self):
        self.command("arena_carnival")
        self.menu_text("arena:carnival_ball")
        for tap in ("arena:carnival_ball_guests",
                    "arena:carnival_ball_whisper",
                    "arena:carnival_ball_guess",
                    "arena:carnival_ball_gift"):
            result = self.menu_text(tap)
            _bound_menu, actions = self.assert_keyboard_survives(
                result)
            self.assertTrue(
                any(len(a["id"]) > 31 for a in actions), tap)

    def test_indirect_tap_reaches_carnival_leaf(self):
        # full last mile: stalls menu -> bind -> indirect wire
        # -> dispatch_tap -> handle_arena_menu_text(arena:<id>)
        from nomorals.social.chat.interactive import (
            TapContext, dispatch_tap)
        self.command("arena_carnival")
        stalls = self.command("arena_carnival_stalls")
        bound, actions = self.assert_keyboard_survives(stalls)
        stall = next(a for a in actions
                     if a["id"].startswith("carnival_stall_"))
        seen = []

        def handler(command, args, params, ctx):
            seen.append(command)
            return self.menu_text(command)

        result = dispatch_tap(
            bound.wire_id(stall["id"]),
            TapContext(tenant=TENANT, room=TENANT, member="42",
                       message_id="tap-stall",
                       platform="telegram-bot"),
            handler)
        self.assertTrue(result.ok, result.reason)
        self.assertEqual(seen, [f"arena:{stall['id']}"])
        self.assertIsNotNone(result.value)
        self.assertTrue(result.value.reply)

    def test_seasonal_native_payload_claimed(self):
        result = self.menu_text(
            "seasonal:seasonal_join_orthodox_good_friday")
        self.assertIsNotNone(result)
        self.assertTrue(result.reply)
        self.assert_keyboard_survives(result)

    def test_runtime_gate_admits_seasonal_prefix(self):
        # the runtime arena hook's prefix gate is the one that
        # silently ate seasonal: taps; pin it beside its peers
        import inspect
        from nomorals.agents.partner import runtime
        source = inspect.getsource(
            runtime.PartnerRuntime._arena_menu_hook)
        self.assertIn('"seasonal:"', source)
        self.assertIn('"carnival:"', source)


class StaleTapTests(_ArenaCase):
    def test_stale_matrix_answers_in_words(self):
        self.command("arena_carnival")
        stale = [
            "arena:carnival_stall_stall-000000000000",
            "arena:carnival_play_game-000000000000_bold",
            "arena:carnival_cheer_show-000000000000",
            "arena:carnival_ball_dance_guest-000000000000"
            "_graceful",
            "arena:carnival_ball_whisper_guest-000000000000",
            "seasonal:seasonal_join_nope_nope_nope",
            "arena:seasonal_join_nope_nope_nope",
            "arena:seasonal_equip_no_such_title_here",
            "arena:nope_nope",
            "ix:deadbeefcafe:~0",
        ]
        for tap in stale:
            result = self.menu_text(tap)
            self.assertIsNotNone(result, tap)
            self.assertTrue(result.reply.strip(), tap)
            self.assertFalse(result.ok, tap)

    def test_expired_bound_tap_moves_no_money(self):
        from nomorals.arena.menus import Menu, MenuAction, bind_menu
        self.command("arena_carnival")
        stalls = self.command("arena_carnival_stalls")
        actions = stalls.result["menu_actions"]
        stall = next(a for a in actions
                     if a["id"].startswith("carnival_stall_"))
        menu = Menu(
            id="carnival_home", title="Stalls",
            actions=[MenuAction(a["id"], a["label"],
                                a.get("command") or "")
                     for a in actions])
        bound = bind_menu(menu, tenant=TENANT, room=TENANT,
                          member="42", platform="telegram-bot",
                          ttl_s=60, now=NOW - 3600)
        before = self.arena.economy.balance(TENANT, "42")
        result = self.menu_text(bound.wire_id(stall["id"]))
        self.assertIsNotNone(result)
        self.assertFalse(result.ok)
        self.assertEqual(
            (result.result or {}).get("reason"), "stale_action")
        self.assertEqual(
            self.arena.economy.balance(TENANT, "42"), before)

    def test_ordinary_chat_still_not_eaten(self):
        self.assertIsNone(self.menu_text("hello everyone"))
        self.assertIsNone(self.menu_text("7"))


if __name__ == "__main__":
    unittest.main()
