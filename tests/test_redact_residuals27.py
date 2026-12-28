import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    _redact_secret_text as R,
    _secret_query as Q,
)


class Residuals27(unittest.TestCase):
    def test_verb_ring_widened(self):
        for w in ("dances", "paints", "cooks",
                  "bakes", "fishes", "sails",
                  "climbs", "rows", "cycles",
                  "writes", "reads", "laughs",
                  "gathers"):
            for pre in ("secret", "s3cret"):
                t = f"{pre} society {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        for t in ("secret society dances "
                  "and paints",
                  "zebra secret society "
                  "dances today mango"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("password society dances "
                  "today",
                  "secret society dances jr",
                  "secret society paints jr",
                  "secret society dances and "
                  "dances",
                  "secret society dances "
                  "paints"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_predicate_ring_widened(self):
        for w in ("merry", "bright",
                  "cheerful", "graceful",
                  "hopeful", "joyful",
                  "mindful", "peaceful",
                  "radiant", "serene",
                  "vibrant", "golden"):
            for pre in ("secret", "s3cret"):
                t = f"{pre} society is {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        for t in ("password society is "
                  "merry today",
                  "secret society is very "
                  "merry",
                  "secret society is merry "
                  "merry",
                  "secret society is merry "
                  "ready",
                  "secret society is merry jr"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_three_word_pre_frame(self):
        for t in ("zebra mango papaya secret "
                  "society is ready",
                  "well-known zebra secret "
                  "society is ready",
                  "zebra well-known secret "
                  "society is ready",
                  "zebra mango papaya secret "
                  "society dances today",
                  "zebra mango papaya password "
                  "society is ready"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("hunter mango papaya secret "
                  "society is ready",
                  "zebra mango hunter secret "
                  "society is ready",
                  "zebra mango papaya secret "
                  "society is tired"):
            self.assertTrue(Q(t), t)

    def test_comma_paren_two_post(self):
        for t in ("secret society is ready, "
                  "mango papaya",
                  "secret society is ready "
                  "(mango papaya)",
                  "secret society dances "
                  "today, mango papaya",
                  "secret society dances "
                  "today (mango papaya)",
                  "secret society is ready, "
                  "well-known mango",
                  "zebra secret society is "
                  "ready (mango papaya)"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("secret society is ready "
                  "mango papaya",
                  "secret society is ready, "
                  "mango hunter",
                  "secret society is ready, "
                  "mango papaya kiwi",
                  "secret society is tired, "
                  "mango papaya"):
            self.assertTrue(Q(t), t)

    def test_framed_new_vocab(self):
        for t in ("zebra mango secret society "
                  "is golden papaya",
                  "zebra mango papaya s3cret "
                  "society is merry",
                  "secret society is merry "
                  "today, mango papaya"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_strong_twins_refuse(self):
        for t in ("otp society dances today",
                  "passcode society is merry "
                  "today",
                  "(zebra) 0tp society is "
                  "ready, mango papaya",
                  "credential society dances "
                  "today"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_plain_tradeoff_kept(self):
        for t in ("secret society hunter jr",
                  "secret society is tired",
                  "secret banana coffee winter"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_breaker27(self):
        for t in ("p@sscode society dances "
                  "today",
                  "zebra passw0rd society "
                  "dances today",
                  "secret society dives "
                  "dances",
                  "secret society is wise "
                  "merry",
                  "secret society is kind "
                  "golden",
                  "secret society is bright "
                  "ready",
                  "secret society dances "
                  "today and paints",
                  "secret society dances "
                  "meets",
                  "secret society is ready "
                  "(mango jr)",
                  "secret society is ready, "
                  "jr mango"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in ("53cret society is merry "
                  "today",
                  "$ecret society fishes "
                  "today",
                  "s3cret society dances and "
                  "paints today",
                  "secret society dances "
                  "today, mango well-known",
                  "secret society dances "
                  "today (well-known mango)"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)


if __name__ == "__main__":
    unittest.main()
