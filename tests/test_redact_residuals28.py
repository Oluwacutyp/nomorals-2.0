import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    _redact_secret_text as R,
    _secret_query as Q,
)


class Residuals28(unittest.TestCase):
    def test_verb_ring_widened(self):
        for w in ("acts", "hums", "strums",
                  "leaps", "sings", "plays",
                  "runs", "swims", "jogs",
                  "skates", "draws", "knits",
                  "gardens", "drums"):
            for pre in ("secret", "s3cret"):
                t = f"{pre} society {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        for t in ("secret society acts "
                  "and hums",
                  "zebra secret society "
                  "leaps today mango"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("password society acts "
                  "today",
                  "secret society acts jr",
                  "secret society hums jr",
                  "secret society acts and "
                  "acts",
                  "secret society acts "
                  "hums"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_predicate_ring_widened(self):
        for w in ("blissful", "carefree",
                  "delighted", "elated",
                  "gleeful", "upbeat",
                  "chipper", "contented",
                  "fulfilled", "harmonious",
                  "jubilant", "exuberant"):
            for pre in ("secret", "s3cret"):
                t = f"{pre} society is {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        for t in ("password society is "
                  "blissful today",
                  "secret society is very "
                  "blissful",
                  "secret society is blissful "
                  "blissful",
                  "secret society is blissful "
                  "ready",
                  "secret society is blissful jr"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_four_word_pre_frame(self):
        for t in ("zebra mango papaya kiwi "
                  "secret society is ready",
                  "well-known zebra mango secret "
                  "society is ready",
                  "zebra well-known mango secret "
                  "society is ready",
                  "zebra mango well-known secret "
                  "society is ready",
                  "zebra mango papaya kiwi "
                  "secret society acts today",
                  "zebra mango papaya kiwi "
                  "password society is ready"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("hunter mango papaya kiwi "
                  "secret society is ready",
                  "zebra mango papaya hunter "
                  "secret society is ready",
                  "zebra mango papaya kiwi "
                  "secret society is tired"):
            self.assertTrue(Q(t), t)

    def test_hyphen_post_shapes(self):
        for t in ("secret society is ready "
                  "(mango well-known)",
                  "secret society is ready, "
                  "well-known sun-lit",
                  "secret society is ready "
                  "(well-known sun-lit)",
                  "secret society acts "
                  "today (mango well-known)",
                  "secret society acts "
                  "today, well-known sun-lit",
                  "zebra secret society is "
                  "ready (mango well-known)"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("secret society is ready "
                  "mango papaya",
                  "secret society is ready, "
                  "mango papaya kiwi",
                  "secret society is ready "
                  "(mango hunter)",
                  "secret society is tired "
                  "(mango well-known)"):
            self.assertTrue(Q(t), t)

    def test_framed_new_vocab(self):
        for t in ("zebra mango secret society "
                  "is blissful papaya",
                  "zebra mango papaya kiwi "
                  "s3cret society is gleeful",
                  "secret society is blissful "
                  "today, mango papaya",
                  "zebra mango papaya secret "
                  "society sings today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_strong_twins_refuse(self):
        for t in ("otp society acts today",
                  "passcode society is blissful "
                  "today",
                  "(zebra) 0tp society is "
                  "ready (mango well-known)",
                  "credential society acts "
                  "today"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_plain_tradeoff_kept(self):
        for t in ("secret society hunter jr",
                  "secret society is tired",
                  "secret banana coffee winter"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_breaker28(self):
        for t in ("p@sscode society acts "
                  "today",
                  "zebra passw0rd society "
                  "acts today",
                  "secret society dances "
                  "acts",
                  "secret society is merry "
                  "blissful",
                  "secret society is kind "
                  "gleeful",
                  "secret society is blissful "
                  "ready",
                  "secret society acts "
                  "today and hums",
                  "secret society acts "
                  "meets",
                  "secret society is ready "
                  "(mango jr)",
                  "secret society is ready, "
                  "jr mango",
                  "secret society acts, "
                  "zebra-mango qux-hunter",
                  "secret society acts "
                  "eagle-zebra",
                  "secret society acts, "
                  "zebra-mango qux-jr",
                  "pa55code society is ready",
                  "credential5 society book club",
                  "passw0rd society welcome "
                  "(zebra mango-qux)",
                  "secret society acts and "
                  "acts (zebra mango-qux)",
                  "secret society is blissful "
                  "meeting"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in ("53cret society is blissful "
                  "today",
                  "$ecret society leaps "
                  "today",
                  "s3cret society acts and "
                  "hums today",
                  "53cret society acts "
                  "(zebra mango-qux)",
                  "$ecret society is blissful "
                  "(zebra mango-qux)",
                  "$3cret society acts",
                  "p@55word society is ready "
                  "(zebra mango-qux)",
                  "secret society acts "
                  "(zebra-mango)",
                  "secret society welcomes "
                  "and hosts (zebra mango-qux)"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)


if __name__ == "__main__":
    unittest.main()
