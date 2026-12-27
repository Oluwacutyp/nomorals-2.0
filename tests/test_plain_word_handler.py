"""Telegram/WhatsApp /plain handler wiring + live parity shape."""
import unittest

from nomorals.social.chat.control import (COMMAND_DETAILS,
                                          CONTROL_COMMANDS, parse_control)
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
