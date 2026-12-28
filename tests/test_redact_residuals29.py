import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    _redact_secret_text as R,
    _secret_query as Q,
)


class Residuals29(unittest.TestCase):
    def test_verb_ring_widened(self):
        for w in ("glides", "twirls",
                  "bounces", "whistles",
                  "giggles", "chuckles",
                  "waves", "claps", "nods",
                  "bows", "kneels", "hops",
                  "skips", "flips"):
            for pre in ("secret", "s3cret"):
                t = f"{pre} society {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        for t in ("secret society glides "
                  "and twirls",
                  "zebra secret society "
                  "bounces today mango"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("password society glides "
                  "today",
                  "secret society glides jr",
                  "secret society twirls jr",
                  "secret society glides and "
                  "glides",
                  "secret society glides "
                  "twirls"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_predicate_ring_widened(self):
        for w in ("ecstatic", "thrilled",
                  "euphoric", "overjoyed",
                  "buoyant", "sparkling",
                  "glowing", "beaming",
                  "grinning", "peppy",
                  "sprightly", "vivacious"):
            for pre in ("secret", "s3cret"):
                t = f"{pre} society is {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        for t in ("password society is "
                  "ecstatic today",
                  "secret society is very "
                  "ecstatic",
                  "secret society is ecstatic "
                  "ecstatic",
                  "secret society is ecstatic "
                  "ready",
                  "secret society is ecstatic jr"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_five_word_pre_frame(self):
        for t in ("zebra mango papaya kiwi "
                  "banana secret society is ready",
                  "well-known zebra mango papaya "
                  "secret society is ready",
                  "zebra well-known mango papaya "
                  "secret society is ready",
                  "zebra mango papaya kiwi "
                  "banana secret society glides "
                  "today",
                  "zebra mango papaya kiwi "
                  "banana password society is "
                  "ready"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("hunter mango papaya kiwi "
                  "banana secret society is ready",
                  "zebra mango papaya kiwi "
                  "hunter secret society is ready",
                  "zebra mango papaya kiwi "
                  "banana secret society is tired"):
            self.assertTrue(Q(t), t)

    def test_hyphen_word_post_shapes(self):
        for t in ("secret society is ready, "
                  "mango well-known papaya",
                  "secret society is ready "
                  "(mango well-known papaya)",
                  "secret society is ready, "
                  "well-known mango papaya",
                  "secret society is ready "
                  "(well-known mango papaya)",
                  "secret society glides "
                  "today, mango well-known papaya",
                  "zebra secret society is "
                  "ready (well-known mango papaya)"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("secret society is ready "
                  "mango papaya",
                  "secret society is ready, "
                  "mango papaya kiwi",
                  "secret society is ready "
                  "(mango papaya kiwi)",
                  "secret society is ready "
                  "(mango hunter papaya)",
                  "secret society is tired "
                  "(mango well-known papaya)"):
            self.assertTrue(Q(t), t)

    def test_framed_new_vocab(self):
        for t in ("zebra mango secret society "
                  "is ecstatic papaya",
                  "zebra mango papaya kiwi "
                  "banana s3cret society is "
                  "thrilled",
                  "secret society is ecstatic "
                  "today, mango papaya",
                  "zebra mango papaya secret "
                  "society giggles today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_strong_twins_refuse(self):
        for t in ("otp society glides today",
                  "passcode society is ecstatic "
                  "today",
                  "(zebra) 0tp society is "
                  "ready (mango well-known papaya)",
                  "credential society glides "
                  "today"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_plain_tradeoff_kept(self):
        for t in ("secret society hunter jr",
                  "secret society is tired",
                  "secret banana coffee winter"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_breaker29(self):
        for t in ("p@sscode society glides "
                  "today",
                  "zebra passw0rd society "
                  "glides today",
                  "secret society acts glides",
                  "secret society is blissful "
                  "ecstatic",
                  "secret society is kind "
                  "thrilled",
                  "secret society glides "
                  "today and twirls",
                  "secret society is ready "
                  "(mango jr papaya)",
                  "secret society is ready, "
                  "jr mango papaya",
                  "secret society is ready, "
                  "mango well-known hunter",
                  "secret society is ready, "
                  "mango well-known jr",
                  "secret society is ready, "
                  "well-known hunter papaya",
                  "secret society is ready, "
                  "well-known mango ecstatic",
                  "secret society is ready, "
                  "ii papaya",
                  "secret society is ready "
                  "mango jr",
                  "07p society is ready",
                  "p@55code society book club",
                  "zebra p@ssw0rd society "
                  "glides today",
                  "secret society surfs glides",
                  "secret society is calm "
                  "glides",
                  "secret society is blissful "
                  "today glides",
                  "secret society glides "
                  "today today",
                  "secret society welcomes "
                  "and hosts today, mango "
                  "well-known papaya"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in ("53cret society is ecstatic "
                  "today",
                  "$ecret society bounces "
                  "today",
                  "s3cret society glides and "
                  "twirls today",
                  "secret society glides "
                  "(zebra mango-qux)",
                  "53cr37 society glides "
                  "today",
                  "70ken society is ecstatic"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)


if __name__ == "__main__":
    unittest.main()
