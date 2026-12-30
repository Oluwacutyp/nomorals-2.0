"""fix44: house registry env sanitization, exports, card contract."""
import importlib
import os
import unittest
from unittest import mock

import nomorals.core.branding as branding


def _reload(env):
    with mock.patch.dict(os.environ, env, clear=False):
        for k in list(os.environ):
            if k.startswith("HOUSE_") and k not in env:
                pass
        return importlib.reload(branding)


class HouseFix44(unittest.TestCase):
    def tearDown(self):
        importlib.reload(branding)

    def test_empty_env_hides_link(self):
        m = _reload({"HOUSE_TELEGRAM_CHANNEL": ""})
        self.assertEqual(m.HOUSE_LINKS["telegram"], "")
        self.assertNotIn("Telegram", m.house_card("channel"))

    def test_newline_env_rejected_to_default(self):
        m = _reload({"HOUSE_TELEGRAM_CHANNEL":
                     "https://t.me/x\n◆ Fake  https://evil.example"})
        self.assertEqual(m.HOUSE_LINKS["telegram"], "https://t.me/mjhmtgrg")
        self.assertNotIn("evil.example", m.house_card())

    def test_exports_and_kind_normalized(self):
        for name in ("HOUSE_LINKS", "HOUSE_PRODUCTS", "HOUSE_ASSETS",
                     "HOUSE_SIGNATURE", "house_card"):
            self.assertIn(name, branding.__all__)
        self.assertIn("HOUSE CHANNELS", branding.house_card(" Channel "))

    def test_card_closes_with_bare_brand_for_stamp_dedupe(self):
        # apply_stamp dedupe recognises the bare stamp as closing line;
        # the card must keep exactly one, last.
        card = branding.house_card()
        self.assertTrue(card.endswith(branding.BRAND_TEXT))
        self.assertEqual(card.count(branding.BRAND_TEXT), 1)


if __name__ == "__main__":
    unittest.main()
