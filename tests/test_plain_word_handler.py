"""Telegram/WhatsApp /plain handler wiring + live parity shape."""
import unittest

from nomorals.social.chat.control import (
    COMMAND_DETAILS, CONTROL_COMMANDS, LIST_GROUPS,
    PUBLIC_COMMANDS, caller_may_run, parse_control)
from nomorals.social.chat.plain_word_handler import (
    handle_plain_command, surface_for_chat_key)
from tests.test_plain_word import SPECS

WORDS = "search memory for tide charts then summarise the results"


class PlainWordHandlerTests(unittest.TestCase):
    def test_surface_from_chat_key(self):
        self.assertEqual(surface_for_chat_key("telegram:123"), "telegram")
        self.assertEqual(surface_for_chat_key("whatsapp:123"), "whatsapp")
        self.assertEqual(surface_for_chat_key("wa:123"), "whatsapp")
        self.assertIsNone(surface_for_chat_key("discord:123"))
        self.assertIsNone(surface_for_chat_key(""))

    def test_telegram_whatsapp_parity_identical(self):
        tg = handle_plain_command(WORDS, "telegram:1", specs=SPECS)
        wa = handle_plain_command(WORDS, "whatsapp:1", specs=SPECS)
        for reply in (tg, wa):
            self.assertIn("search_memory", reply)
            self.assertIn("summarise_text", reply)
            self.assertIn("parity: telegram/whatsapp plan hashes "
                          "identical", reply)
            self.assertIn("Not executed", reply)
        # Same canonical hash named on both surfaces.
        self.assertEqual(tg.rsplit("(", 1)[-1], wa.rsplit("(", 1)[-1])

    def test_secret_redacted_on_both_surfaces(self):
        for key in ("telegram:1", "whatsapp:1"):
            reply = handle_plain_command(
                "search memory password=hunter2", key, specs=SPECS)
            self.assertNotIn("hunter2", reply)
            self.assertIn("Redacted", reply)

    def test_secret_shapes_redacted_both_surfaces(self):
        # Striker Break 1 shapes + PR50 F2 variants: label+space,
        # JSON-quoted, URL userinfo, punctuation variants.
        shapes = [
            ("search memory password hunter2x", "hunter2x"),
            ("search memory token hunter2x", "hunter2x"),
            ("search memory secret hunter2x", "hunter2x"),
            ("search memory authorization hunter2x", "hunter2x"),
            ('search memory "password": "hunter2x"', "hunter2x"),
            ("search memory https://user:hunter2x@example.com/p",
             "hunter2x"),
            ("search memory password is: hunter2x", "hunter2x"),
            ("search memory Bearer: hunter2x", "hunter2x"),
            ("search memory otp 123456", "123456"),
            ("search memory my password hunter2x", "hunter2x"),
            ('search memory password "hunter 2x"', "hunter"),
        ]
        for words, secret in shapes:
            for key in ("telegram:1", "whatsapp:1"):
                reply = handle_plain_command(words, key, specs=SPECS)
                self.assertNotIn(secret, reply, (words, key))
                self.assertIn("Redacted", reply, (words, key))

    def test_secret_recheck_shapes_both_surfaces(self):
        # Striker PR69 re-check families on both surfaces:
        # JSON numeric, Basic, non-https/token-only userinfo,
        # fullwidth colon, cookie header.
        shapes = [
            ('search memory {"otp": 123456}', "123456"),
            ('search memory {"token": 987654321}', "987654321"),
            ("search memory authorization: Basic "
             "dXNlcjpodW50ZXIyeA==", "dXNlcjpodW50ZXIyeA"),
            ("search memory postgres://user:hunter2x@host/db",
             "hunter2x"),
            ("search memory ftp://user:hunter2x@host/p",
             "hunter2x"),
            ("search memory https://hunter2x@example.com/p",
             "hunter2x"),
            ("search memory password\uff1ahunter2x", "hunter2x"),
            ("search memory cookie: session=hunter2x",
             "hunter2x"),
        ]
        for words, secret in shapes:
            for key in ("telegram:1", "whatsapp:1"):
                reply = handle_plain_command(words, key, specs=SPECS)
                self.assertNotIn(secret, reply, (words, key))
                self.assertIn("Redacted", reply, (words, key))

    def test_unknown_surface_prefix_bounded_sanitised(self):
        reply = handle_plain_command(
            WORDS, "x" * 500 + ":1", specs=SPECS)
        self.assertIn("not wired", reply)
        self.assertNotIn("x" * 33, reply)
        reply = handle_plain_command(
            WORDS, "dis<cord>!:1", specs=SPECS)
        self.assertNotIn("<", reply.split("surface", 1)[-1])

    def test_plain_in_list_groups_once_not_public(self):
        groups = [kinds for _title, kinds in LIST_GROUPS
                  if "plain" in kinds]
        self.assertEqual(len(groups), 1)
        self.assertNotIn("plain", PUBLIC_COMMANDS)
        self.assertFalse(caller_may_run("plain", is_owner=False))
        self.assertTrue(caller_may_run("plain", is_owner=True))

    def test_unknown_surface_named_not_defaulted(self):
        reply = handle_plain_command(WORDS, "discord:1", specs=SPECS)
        self.assertIn("not wired", reply)
        self.assertNotIn("search_memory", reply)

    def test_empty_words_usage(self):
        self.assertIn("usage: /plain",
                      handle_plain_command("", "telegram:1", specs=SPECS))

    def test_command_registered_owner_surface(self):
        self.assertIn("plain", CONTROL_COMMANDS)
        self.assertIn("plain", COMMAND_DETAILS)
        cmd = parse_control("/plain " + WORDS)
        self.assertEqual(cmd.kind, "plain")
        self.assertEqual(cmd.tail, WORDS)


if __name__ == "__main__":
    unittest.main()
