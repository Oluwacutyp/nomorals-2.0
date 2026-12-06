"""Game-end card buttons (owner live defect, 2026-12-04).

The finish message of a game must keep its dynamic inline strip.
The action menu's hide verb used to ride on the same message, and
on Telegram one message carries one keyboard — so the strip
(Rematch / Leaderboard / View titles / Equip / Profile / Analysis,
plus the get-stronger row on a loss) vanished. The owner's arena
win unlocked "Legend Killer" and the card carried no Equip button.

The reproduction goes through the real path: _route_game_move ->
_game_move_reply_keyboard -> Gateway.send with the real
TelegramBotAdapter (its _api stubbed to capture reply_markup).
The adapter-only derivation test already passes and proves
nothing about this defect, so these tests assert on the captured
wire markup, not on buttons_for_text.
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

_TESTS_DIR = str(Path(__file__).resolve().parent)
if _TESTS_DIR not in sys.path:
    sys.path.insert(0, _TESTS_DIR)

from test_game_action_menu import DM_KEY, OWNER, _learned_engine, _mixin  # noqa: E402

from nomorals.social.chat.base import ChatRef  # noqa: E402
from nomorals.social.chat.gateway import ChatGateway  # noqa: E402
from nomorals.social.chat.telegram import TelegramBotAdapter  # noqa: E402


def _capturing_gateway():
    """A real Gateway over the real gated-bot adapter whose Bot API
    calls are captured instead of sent. Returns (gateway, captured)
    where captured is a list of (method, kwargs)."""
    captured: list = []
    adapter = TelegramBotAdapter(token="test-token",
                                 adapter_name="telegram-bot")

    def _fake_api(method, **kwargs):
        captured.append((method, kwargs))
        return {"message_id": "7"}

    adapter._api = _fake_api
    return ChatGateway({"telegram": adapter}), captured


def _inline_callbacks(captured):
    """(label, raw callback) pairs from the last inline keyboard
    sent, or [] when no inline keyboard was sent. The adapter
    HMAC-signs callback data as ``<data>|<sig>`` — strip the sig."""
    for _method, kwargs in reversed(captured):
        rows = (kwargs.get("reply_markup") or {}).get("inline_keyboard")
        if rows:
            out = []
            for row in rows:
                for btn in row:
                    data = str(btn.get("callback_data") or "")
                    out.append((str(btn.get("text") or ""),
                                data.rsplit("|", 1)[0]))
            return out
    return []


def _sent_remove_keyboard(captured):
    return any(
        (kwargs.get("reply_markup") or {}).get("remove_keyboard")
        for _method, kwargs in captured)


def _chat():
    return ChatRef(platform="telegram", chat_id="5478650254", kind="dm")


def _finish_arena(mixin, move="attack"):
    """One routed move; returns the reply text."""
    reply = mixin._route_game_move(DM_KEY, move, player=OWNER, kind="dm")
    assert reply is not None, "the live room must own the move"
    return reply


class WinFinishButtonsTests(unittest.TestCase):
    def test_win_finish_keeps_equip_button(self):
        engine, _db, _sent, room = _learned_engine()
        try:
            mixin = _mixin(engine)
            chat = _chat()
            room.state["house"]["hp"] = 1
            reply = _finish_arena(mixin)
            # A first arena win unlocks Gladiator — the settle's
            # headline title, and the Equip row's proof. The fight
            # can unlock several titles (first win + the weave);
            # the strip equips the LAST one unlocked, so read it
            # from the reply instead of hardcoding a name.
            self.assertIn("unlocked the title", reply)
            self.assertIn("Gladiator", reply)
            self.assertIn("— final", reply)
            from nomorals.games.titles import TITLE_CATALOG
            from nomorals.social.chat.design import plain
            unlocked = re.findall(r"unlocked the title “([^”]+)”",
                                  reply)
            self.assertTrue(unlocked)
            # The title rides Unicode bold in the reply — plain()
            # it back before the catalog lookup, as the
            # derivation does.
            last = plain(unlocked[-1].strip())
            match = next(x for x in TITLE_CATALOG if x.name == last)
            # The move path must NOT put a reply keyboard on the
            # finish: the inline strip owns this message.
            kb = mixin._game_move_reply_keyboard(chat, reply)
            self.assertIsNone(kb)
            gw, captured = _capturing_gateway()
            result = gw.send("telegram", chat, reply, reply_keyboard=kb)
            self.assertTrue(result.ok)
            cbs = _inline_callbacks(captured)
            self.assertIn((f"⚪ ⚔️ Equip {last}", f"title set {match.id}"),
                          cbs)
            self.assertIn(("🟢 🔁 Rematch arena", "game rematch"), cbs)
            self.assertIn(("🔵 🏆 Leaderboard", "game leaderboard"), cbs)
            self.assertIn(("⚪ 👤 Profile", "game profile"), cbs)
            self.assertFalse(_sent_remove_keyboard(captured))
        finally:
            engine.shutdown()

    def test_menu_hide_arrives_on_the_next_buttonless_reply(self):
        # The hide deferred by the finish must land on the next
        # control reply that carries no buttons — the menu must not
        # linger after the game ends.
        engine, _db, _sent, room = _learned_engine()
        try:
            mixin = _mixin(engine)
            chat = _chat()
            room.state["house"]["hp"] = 1
            reply = _finish_arena(mixin)
            self.assertIsNone(mixin._game_move_reply_keyboard(chat, reply))
            self.assertIn(DM_KEY, mixin._game_pending_menu_hides())
            # A buttonless plain reply consumes the deferred hide.
            message = SimpleNamespace(chat=chat, meta={})
            reply_keyboard = mixin._game_consume_pending_hide(
                message, None, None, "just chatting")
            self.assertEqual(reply_keyboard, [])
            self.assertNotIn(DM_KEY, mixin._game_pending_menu_hides())
            # A reply whose text derives buttons never consumes it.
            mixin._game_pending_menu_hides().add(DM_KEY)
            self.assertIsNone(mixin._game_consume_pending_hide(
                message, None, None,
                "🏁 arena — final · 👑 Peacethefirst\n"
                "📈 points and coins credited — /game leaderboard"))
            self.assertIn(DM_KEY, mixin._game_pending_menu_hides())
        finally:
            engine.shutdown()


class LossFinishButtonsTests(unittest.TestCase):
    def test_loss_finish_offers_get_stronger_row(self):
        engine, _db, _sent, room = _learned_engine()
        try:
            mixin = _mixin(engine)
            chat = _chat()
            # One HP, a featherweight swing: the house counter
            # lands the killing blow. The house's first act is a
            # setup ("settles in"), so keep swinging until the
            # settle lands — the house can never die at atk 1.
            room.state["you"]["hp"] = 1
            room.state["you"]["atk"] = 1
            room.state["house"]["hp"] = 350
            reply = ""
            for _ in range(10):
                reply = _finish_arena(mixin)
                if "The House wins" in reply:
                    break
            self.assertIn("The House wins", reply)
            self.assertIn("— final", reply)
            kb = mixin._game_move_reply_keyboard(chat, reply)
            self.assertIsNone(kb)
            gw, captured = _capturing_gateway()
            result = gw.send("telegram", chat, reply, reply_keyboard=kb)
            self.assertTrue(result.ok)
            cbs = _inline_callbacks(captured)
            # The loss leans to getting stronger, not titles.
            self.assertIn(("🔵 📚 Browse skills", "skill school"), cbs)
            self.assertIn(("⚪ 🛒 Shop gear", "game shop"), cbs)
            self.assertIn(("🟢 🔁 Rematch arena", "game rematch"), cbs)
            self.assertFalse(_sent_remove_keyboard(captured))
            # No Equip row on a loss: no title was unlocked.
            self.assertFalse(any("⚔️ Equip" in label
                                 for label, _data in cbs))
        finally:
            engine.shutdown()

    def test_loss_row_needs_the_card_head(self):
        # Without the card head the game is unknown — a bare
        # "The House wins" earns the plain strip, never the
        # combat-only skills row (the existing test's pin).
        from nomorals.social.chat.tgbot_buttons import buttons_for_text
        kb = buttons_for_text(
            "The House wins! 50 points and coins credited.")
        self.assertEqual(kb, [[("🟢 🔁 Rematch", "game rematch"),
                               ("🔵 🏆 Leaderboard", "game leaderboard")],
                              [("⚪ 👤 Profile", "game profile"),
                               ("⚪ 📊 Analysis", "game analysis from:final")]])


class QuitFinishButtonsTests(unittest.TestCase):
    def test_quit_settle_keeps_its_strip(self):
        # /game quit on a live table settles it and returns the
        # final card as plain text — the command path must not
        # hide the menu over the strip either.
        engine, _db, _sent, room = _learned_engine()
        try:
            mixin = _mixin(engine)
            chat = _chat()
            message = SimpleNamespace(chat=chat)
            quit_cmd = SimpleNamespace(kind="game", tail="quit", arg="")
            out = engine.quit(DM_KEY)
            text = "\n".join(out)
            self.assertIn("— final", text)
            kb = mixin._game_command_reply_keyboard(message, text, quit_cmd)
            self.assertIsNone(kb)
            self.assertIn(DM_KEY, mixin._game_pending_menu_hides())
        finally:
            engine.shutdown()


class ControlReplyHideTests(unittest.TestCase):
    def test_send_control_reply_consumes_deferred_hide(self):
        # The wiring test: a deferred hide from a finish lands on
        # the next plain control reply through the real
        # _send_control_reply, as reply_keyboard=[] on the wire.
        from nomorals.agents.partner_runtime import PartnerRuntime
        from nomorals.social.chat.base import SendResult
        from nomorals.storage.db import Database

        class _CapturingGateway:
            def __init__(self):
                self.sent = []

            def send(self, platform, chat, text, **kw):
                self.sent.append((platform, chat, text, kw))
                return SendResult(ok=True, platform=platform,
                                  message_id="777")

        rt = PartnerRuntime.__new__(PartnerRuntime)
        db = Database(":memory:")
        db.migrate()
        rt.context = SimpleNamespace(
            db=db,
            settings=SimpleNamespace(workspace_dir=".",
                                     typing_in_groups=False))
        rt.settings = SimpleNamespace(
            partner=SimpleNamespace(typing_in_groups=False))
        rt._typing_enabled = lambda chat: False
        rt._owner_chats = {DM_KEY}
        rt.gateway = _CapturingGateway()
        chat = SimpleNamespace(key=DM_KEY, platform="telegram",
                               kind="dm")
        msg = SimpleNamespace(chat=chat, text="/x", sender_id="u1",
                              sender="u1", message_id="10", meta={},
                              reply_to="")
        rt._game_pending_menu_hides().add(DM_KEY)
        result = rt._send_control_reply(msg, "just chatting")
        self.assertIsNotNone(result)
        self.assertTrue(result.ok)
        self.assertEqual(len(rt.gateway.sent), 1)
        _platform, _chat, _text, kw = rt.gateway.sent[0]
        self.assertEqual(kw.get("reply_keyboard"), [])
        self.assertNotIn(DM_KEY, rt._game_pending_menu_hides())


if __name__ == "__main__":
    unittest.main()
