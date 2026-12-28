import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    _redact_secret_text as R,
    _secret_query as Q,
)


class Residuals26(unittest.TestCase):
    def test_verb_ring_widened(self):
        for w in ("dives", "jumps", "meets",
                  "gathered", "met"):
            for pre in ("secret", "s3cret"):
                t = f"{pre} society {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        for t in ("secret society will meet "
                  "today",
                  "secret society meets at noon",
                  "secret society dives and "
                  "jumps"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("password society dives "
                  "today",
                  "secret society dives jr",
                  "secret society meets jr",
                  "secret society dives and "
                  "dives",
                  "secret society dives jumps"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_predicate_ring_widened(self):
        for w in ("wise", "bold", "jolly",
                  "sunny", "lively", "steady",
                  "sturdy", "tender", "vivid",
                  "eager", "earnest", "modest",
                  "noble", "sincere", "welcome"):
            for pre in ("secret", "s3cret"):
                t = f"{pre} society is {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        for t in ("secret society welcome "
                  "today",):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("password society is wise "
                  "today",
                  "p@ssword society is wise "
                  "today",
                  "secret society is wise jr",
                  "secret society is very wise",
                  "secret society is wise wise"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_two_word_pre_frame(self):
        for t in ("zebra mango secret society "
                  "is ready",
                  "zebra mango secret society "
                  "dives today papaya",
                  "zebra mango password society "
                  "is ready",
                  "purple orange secret society "
                  "book club"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("hunter mango secret "
                  "society is ready",
                  "zebra fox secret society "
                  "is ready",
                  "alpha beta secret society "
                  "is ready gamma delta",
                  "secret society is ready "
                  "mango papaya",
                  "zebra mango secret society "
                  "is tired",
                  "zebra mango secret society "
                  "hunter jr"):
            self.assertTrue(Q(t), t)

    def test_hyphen_paren_comma_frame(self):
        for t in ("well-known secret society "
                  "is ready",
                  "secret society is ready "
                  "well-known",
                  "(zebra) secret society "
                  "is ready",
                  "secret society is ready "
                  "(mango)",
                  "zebra secret society is "
                  "ready, mango",
                  "secret society dives today, "
                  "mango",
                  "zebra mango secret society "
                  "surfs today",
                  "secret society surfs today "
                  "(mango)",
                  "zebra secret society is "
                  "ready,mango",
                  "zebra p@ssword society is "
                  "ready, mango"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_framed_new_vocab(self):
        for t in ("zebra secret society dives "
                  "today mango",
                  "zebra mango s3cret society "
                  "is wise papaya",
                  "well-known secret society "
                  "dives today",
                  "secret society dives today "
                  "well-known"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("zebra password society "
                  "dives today mango",
                  "secret society is wise "
                  "hunter"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_strong_twins_refuse(self):
        for t in ("secret society is sunny "
                  "ready",
                  "secret society meets and "
                  "meets",
                  "secret society will meets",
                  "(zebra) 0tp society is "
                  "ready",
                  "(zebra) credentia1 society "
                  "is ready",
                  "otp society meets today",
                  "passcode society is bold "
                  "today",
                  "credential society will "
                  "meet today"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_plain_tradeoff_kept(self):
        for t in ("secret society hunter jr",
                  "secret society is tired",
                  "secret banana coffee winter"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)


if __name__ == "__main__":
    unittest.main()
