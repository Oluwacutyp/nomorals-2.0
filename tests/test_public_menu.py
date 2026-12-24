"""Part 2d: public bottom menu — bare /start and bare /menu.

* The keyboard is 5 named rows + game rows, every button a
  PUBLIC_COMMAND, no owner-only command anywhere on it.
* The menu text lists the public commands (grouped names, no
  descriptions) and never owner-only ones.
* handle_control: bare /start and bare /menu return the menu text
  (before the grant check — the menu is public). /menu <group> is
  catalog navigation: public scope, audience-filtered render (a
  stranger sees the public catalog only — no owner leak, no dead
  menu buttons). /start <platform> is the owner's hot-start:
  grant deny for strangers.
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from nomorals.agents.partner_runtime import PartnerRuntime
from nomorals.social.chat.control import (
    PUBLIC_COMMANDS, PUBLIC_GAME_COMMANDS, public_menu_text)
from nomorals.social.chat.tgbot_buttons import public_menu_keyboard
from nomorals.storage.db import Database

OWNER_CHAT = SimpleNamespace(key="telegram:1")
STRANGER_CHAT = SimpleNamespace(key="telegram:999")
OWNER_DENY = "that one's just for the owner."


def _bare_runtime():
    rt = PartnerRuntime.__new__(PartnerRuntime)
    rt.context = SimpleNamespace(db=Database(":memory:"))
    rt._owner_chats = {"telegram:1"}
    return rt


def _msg(chat, text):
    return SimpleNamespace(chat=chat, text=text, meta={})


class PublicMenuKeyboardTests(unittest.TestCase):
    def test_shape(self):
        kb = public_menu_keyboard()
        game_rows = -(-len(PUBLIC_GAME_COMMANDS) // 4)
        self.assertEqual(len(kb), 5 + game_rows)
        flat = [b for row in kb for b in row]
        self.assertEqual(len(flat), 20 + len(PUBLIC_GAME_COMMANDS))
        self.assertEqual(len(set(flat)), len(flat))  # no dupes
        for button in flat:
            self.assertTrue(button.startswith("/"), button)
            self.assertIn(button[1:], PUBLIC_COMMANDS, button)

    def test_named_rows(self):
        kb = public_menu_keyboard()
        self.assertEqual(kb[0], ["/help", "/search", "/news", "/book"])
        self.assertEqual(kb[1], ["/music", "/play", "/video", "/podcast"])
        self.assertEqual(kb[2], ["/tts", "/stt", "/look", "/image"])
        self.assertEqual(kb[3], ["/lens", "/decode", "/dns", "/whois"])
        self.assertEqual(kb[4], ["/cipher", "/wisdom", "/think", "/game"])
        # Games: every PUBLIC_GAME_COMMAND, 4 per row.
        self.assertEqual(
            [b[1:] for row in kb[5:] for b in row],
            list(PUBLIC_GAME_COMMANDS))

    def test_no_owner_only_on_menu(self):
        flat = {b for row in public_menu_keyboard() for b in row}
        # /pvp /raid /blackjack are public games now (in
        # PUBLIC_GAME_COMMANDS); owner-only means not public.
        for owner_only in ("/quit", "/exec", "/status", "/db", "/power",
                           "/say", "/trial", "/start", "/menu",
                           "/list"):
            self.assertNotIn(owner_only, flat, owner_only)


class PublicMenuTextTests(unittest.TestCase):
    def test_lists_public_commands(self):
        text = public_menu_text()
        for kind in PUBLIC_COMMANDS:
            self.assertIn(f"/{kind}", text, kind)
        self.assertIn("tap a button below", text)

    def test_no_owner_only_in_text(self):
        text = public_menu_text()
        # /arena is a public command (content arena + living
        # world); owner-only means not in PUBLIC_COMMANDS.
        for owner_only in ("/quit", "/exec", "/status", "/db", "/power",
                           "/say", "/trial", "/platforms"):
            self.assertNotIn(f"{owner_only} ", text + " ", owner_only)


class HandleControlMenuTests(unittest.TestCase):
    def setUp(self):
        self.rt = _bare_runtime()

    def test_bare_start_returns_menu_for_stranger(self):
        out = self.rt.handle_control(
            "/start", "telegram:999",
            message=_msg(STRANGER_CHAT, "/start"))
        # menu text + first-run onboarding note (public wins)
        self.assertTrue(str(out).startswith(public_menu_text()))
        self.assertIn("new here?", str(out))

    def test_bare_menu_returns_menu_for_stranger(self):
        out = self.rt.handle_control(
            "/menu", "telegram:999",
            message=_msg(STRANGER_CHAT, "/menu"))
        self.assertEqual(out, public_menu_text())

    def test_bare_start_returns_menu_for_owner(self):
        out = self.rt.handle_control(
            "/start", "telegram:1",
            message=_msg(OWNER_CHAT, "/start"))
        self.assertTrue(str(out).startswith(public_menu_text()))
        self.assertIn("new here?", str(out))

    def test_menu_with_group_is_public_catalog_navigation(self):
        # /menu <group> is catalog navigation (the menu's own
        # section buttons): a stranger runs it and sees the PUBLIC
        # catalog only — owner commands never leak, buttons work.
        out = self.rt.handle_control(
            "/menu games", "telegram:999",
            message=_msg(STRANGER_CHAT, "/menu games"))
        text = str(getattr(out, "text", out) or "")
        self.assertNotEqual(text, OWNER_DENY)
        self.assertTrue(text.strip())
        self.assertNotIn("/status", text)

    def test_start_with_platform_is_not_the_menu(self):
        # /start <platform> is the owner-only hot-start.
        out = self.rt.handle_control(
            "/start telegram", "telegram:999",
            message=_msg(STRANGER_CHAT, "/start telegram"))
        self.assertEqual(out, OWNER_DENY)
