import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    _redact_secret_text as R,
    _secret_query as Q,
)

VERBS = ("vaults", "springs", "whirls", "slides",
         "jiggles", "wiggles", "shakes", "trembles",
         "quivers", "shudders", "pulses", "throbs",
         "ticks", "chimes")
PREDS = ("gleaming", "shining", "blazing",
         "smoldering", "dazzling", "brilliant",
         "lustrous", "glossy", "polished",
         "burnished", "gilded", "silvery")


class Residuals32(unittest.TestCase):
    def test_verb_ring_widened(self):
        for w in VERBS:
            for pre in ("secret", "s3cret"):
                t = f"{pre} society {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        for t in ("password society vaults today",
                  "secret society vaults jr",
                  "secret society vaults springs",
                  "secret society gambols vaults",
                  "secret society vaults and vaults"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_predicate_ring_widened(self):
        for w in PREDS:
            for pre in ("secret", "s3cret"):
                t = f"{pre} society is {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        for t in ("password society is gleaming today",
                  "secret society is very gleaming",
                  "secret society is gleaming gleaming",
                  "secret society is gleaming jr",
                  "secret society is fulgent gleaming"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_eight_word_pre_frame(self):
        for t in ("zebra mango papaya kiwi banana qux "
                  "walnut chestnut secret society "
                  "is ready",
                  "well-known zebra mango papaya kiwi "
                  "banana qux secret society is ready",
                  "zebra mango papaya kiwi banana qux "
                  "walnut chestnut secret society "
                  "vaults today",
                  "zebra mango papaya kiwi banana qux "
                  "walnut chestnut password society "
                  "is ready"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("hunter mango papaya kiwi banana qux "
                  "walnut chestnut secret society "
                  "is ready",
                  "zebra mango papaya kiwi banana qux "
                  "walnut chestnut secret society "
                  "is tired"):
            self.assertTrue(Q(t), t)

    def test_six_piece_post(self):
        for t in ("secret society is ready, well-known "
                  "mango-qux papaya-kiwi",
                  "secret society is ready (well-known "
                  "mango-qux papaya-kiwi)",
                  "secret society vaults today, "
                  "well-known mango-qux papaya-kiwi",
                  "zebra secret society is ready "
                  "(well-known mango-qux "
                  "papaya-kiwi)"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("secret society is ready mango papaya "
                  "kiwi",
                  "secret society is ready, mango papaya "
                  "kiwi walnut",
                  "secret society is ready, hunter-known "
                  "mango-qux papaya-kiwi",
                  "secret society is ready, vaults-known "
                  "mango-qux papaya-kiwi",
                  "secret society is tired, well-known "
                  "mango-qux papaya-kiwi"):
            self.assertTrue(Q(t), t)

    def test_framed_new_vocab(self):
        for t in ("zebra mango secret society is "
                  "gleaming papaya",
                  "zebra mango papaya kiwi banana qux "
                  "walnut chestnut s3cret society is "
                  "shining",
                  "secret society is gleaming today, "
                  "mango papaya",
                  "zebra mango papaya secret society "
                  "vaults today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_strong_twins_refuse(self):
        for t in ("otp society vaults today",
                  "passcode society is gleaming today",
                  "credential society vaults today",
                  "(zebra) 0tp society is ready, "
                  "well-known mango-qux papaya-kiwi"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_plain_tradeoff_kept(self):
        for t in ("secret society hunter jr",
                  "secret society is tired",
                  "secret banana coffee winter",
                  "secret society is ready merry"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_breaker32_seed(self):
        for t in ("secret society vaults today today",
                  "secret society is gleaming today "
                  "vaults",
                  "secret society is ready, "
                  "welcomes-known mango-qux "
                  "papaya-kiwi",
                  "secret society is ready, well-known "
                  "mango-qux papaya-kiwi walnut",
                  "secret society vaults and",
                  "secret society is ready, today-known "
                  "mango-qux papaya-kiwi",
                  "secret society vaults today "
                  "(ready-known mango-qux "
                  "papaya-kiwi)",
                  "secret society is ready (well-known "
                  "mango-qux now-kiwi)",
                  "secret society is ready (well-known "
                  "mango-qux papaya-kiwi",
                  "secret society vaults today,, "
                  "well-known mango-qux papaya-kiwi",
                  "secret society is ready, well--known "
                  "mango-qux papaya-kiwi",
                  "secret society vaults today and",
                  "secret society vaults meeting",
                  "secret society meeting today today",
                  "p@ssword society opens today",
                  "07p society opens today",
                  "secret society is ready, well-known "
                  "mango-secret papaya-kiwi",
                  "secret society is ready (well-known "
                  "mango-qux papaya-kiwi))",
                  "secret society vaults now, "
                  "hunter-known mango-qux papaya-kiwi",
                  "secret society vaults and, "
                  "well-known mango-qux papaya-kiwi",
                  "secret society vaults and vaults, "
                  "well-known mango-qux papaya-kiwi",
                  "pa55w0rd society vaults",
                  "passw0rd society welcome, "
                  "well-known mango-qux papaya-kiwi"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in ("53cret society is gleaming today",
                  "secr37 society vaults today",
                  "secret society welcomes now, "
                  "well-known mango-qux papaya-kiwi",
                  "secret society hosts now (well-known "
                  "mango-qux papaya-kiwi)",
                  "secret society is ready now, mango "
                  "papaya",
                  "secret society is ready now vaults",
                  "secret society farmers market now, "
                  "well-known mango-qux papaya-kiwi",
                  "p@ssw0rd society is ready, "
                  "well-known mango-qux papaya-kiwi"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)


if __name__ == "__main__":
    unittest.main()
