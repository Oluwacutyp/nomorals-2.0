import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    _redact_secret_text as R,
    _secret_query as Q,
)

VERBS = ("swirls", "swings", "buzzes", "flickers",
         "sparkles", "glitters", "gleams", "glows",
         "shines", "wafts", "billows", "ripples",
         "undulates", "oscillates")
PREDS = ("prismatic", "crystalline", "glassy", "hazy",
         "smoky", "silky", "velveteen", "fleecy",
         "woolly", "cottony", "papery", "waxy")
S = "mango well-known papaya-kiwi banana-walnut chestnut-hazel"


class Residuals35(unittest.TestCase):
    def test_verb_ring_widened(self):
        for w in VERBS:
            for pre in ("secret", "s3cret"):
                t = f"{pre} society {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        for t in ("password society swirls today",
                  "secret society swirls jr",
                  "secret society swirls canters",
                  "secret society canters swirls",
                  "secret society swirls and swirls"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_predicate_ring_widened(self):
        for w in PREDS:
            for pre in ("secret", "s3cret"):
                t = f"{pre} society is {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        for t in ("password society is prismatic today",
                  "secret society is very prismatic",
                  "secret society is prismatic prismatic",
                  "secret society is prismatic jr",
                  "secret society is translucent prismatic"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_eleven_word_pre_frame(self):
        for t in ("zebra mango papaya kiwi banana qux "
                  "walnut chestnut hazel juniper rowan "
                  "secret society is ready",
                  "well-known zebra mango papaya kiwi "
                  "banana qux walnut chestnut hazel "
                  "secret society is ready",
                  "zebra mango papaya kiwi banana qux "
                  "walnut chestnut hazel juniper rowan "
                  "secret society swirls today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("hunter mango papaya kiwi banana qux "
                  "walnut chestnut hazel juniper rowan "
                  "secret society is ready",
                  "zebra mango papaya kiwi banana qux "
                  "walnut chestnut hazel juniper rowan "
                  "secret society is tired"):
            self.assertTrue(Q(t), t)

    def test_nine_piece_post(self):
        for t in (f"secret society is ready, {S}",
                  f"secret society is ready ({S})",
                  f"secret society swirls today, {S}",
                  f"zebra secret society is ready ({S})"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("secret society is ready mango papaya kiwi",
                  "secret society is ready, mango papaya "
                  "kiwi walnut",
                  "secret society is ready, hunter "
                  "well-known papaya-kiwi banana-walnut "
                  "chestnut-hazel",
                  "secret society is ready, swirls "
                  "well-known papaya-kiwi banana-walnut "
                  "chestnut-hazel",
                  f"secret society is tired, {S}"):
            self.assertTrue(Q(t), t)

    def test_framed_new_vocab(self):
        for t in ("zebra mango secret society is "
                  "prismatic papaya",
                  "secret society is prismatic today, "
                  "mango papaya",
                  "zebra mango papaya secret society "
                  "swirls today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_strong_twins_refuse(self):
        for t in ("otp society swirls today",
                  "passcode society is prismatic today",
                  "credential society swirls today",
                  f"(zebra) 0tp society is ready, {S}"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_plain_tradeoff_kept(self):
        for t in ("secret society hunter jr",
                  "secret society is tired",
                  "secret banana coffee winter",
                  "secret society is ready merry"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_breaker35_seed(self):
        for t in (f"secret society is ready, {S} juniper-rowan alder-birch cedar-elm fig-ash oak oak",
                  "secret society swirls now, tired "
                  "well-known papaya-kiwi banana-walnut "
                  "chestnut-hazel",
                  f"secret society is ready, {S}-",
                  f"secret society is ready ({S}",
                  "secret society swirls and",
                  "secret society swirl now"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in (f"secret society farmers market now, {S}",
                  "secret society meeting and today",
                  "53cret society is prismatic today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_breaker35_incorporated(self):
        for t in (f"secret society swirls now, {S}",
                  f"secret society is prismatic now, {S}",
                  f"secret society is ready now, {S}",
                  f"secret society welcomes now, {S}",
                  "secret society meeting and now",
                  "secret society meeting and welcomes",
                  "secret society meeting and hosts",
                  "secret society meeting and jr",
                  f"secret society meeting and now, {S}",
                  "secret society meeting and now, "
                  "mango papaya",
                  f"p@ssw0rd society is ready now, {S}",
                  f"p@ssw0rd society book club now, {S}"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in (f"p@ssw0rd society farmers market now, {S}",
                  f"p@ssw0rd society movie night now, {S}",
                  f"p@ssw0rd society swirls now, {S}",
                  f"p@ssw0rd society is prismatic now, {S}",
                  "p@ssw0rd society farmers market now, "
                  "mango papaya",
                  "p@ssw0rd society farmers market now",
                  "p@ssw0rd society is ready now",
                  f"secret society meeting and welcomes, {S}"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)


if __name__ == "__main__":
    unittest.main()
