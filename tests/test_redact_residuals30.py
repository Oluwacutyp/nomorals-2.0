import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    _redact_secret_text as R,
    _secret_query as Q,
)


class Residuals30(unittest.TestCase):
    def test_verb_ring_widened(self):
        for w in ("prances", "gallops",
                  "frolics", "shimmers",
                  "glistens", "twinkles",
                  "flutters", "swoops",
                  "soars", "drifts",
                  "wanders", "roams",
                  "strolls", "cavorts"):
            for pre in ("secret", "s3cret"):
                t = f"{pre} society {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        for t in ("secret society prances "
                  "and gallops",
                  "zebra secret society "
                  "frolics today mango"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("password society prances "
                  "today",
                  "secret society prances jr",
                  "secret society gallops jr",
                  "secret society prances and "
                  "prances",
                  "secret society prances "
                  "gallops",
                  "secret society glides "
                  "prances"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_predicate_ring_widened(self):
        for w in ("luminous", "effervescent",
                  "incandescent",
                  "resplendent", "ebullient",
                  "effulgent", "scintillating",
                  "coruscating",
                  "phosphorescent",
                  "iridescent", "opalescent",
                  "pearlescent"):
            for pre in ("secret", "s3cret"):
                t = f"{pre} society is {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        for t in ("password society is "
                  "luminous today",
                  "secret society is very "
                  "luminous",
                  "secret society is luminous "
                  "luminous",
                  "secret society is luminous "
                  "ready",
                  "secret society is luminous jr",
                  "secret society is ecstatic "
                  "luminous"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_six_word_pre_frame(self):
        for t in ("zebra mango papaya kiwi "
                  "banana qux secret society "
                  "is ready",
                  "well-known zebra mango "
                  "papaya kiwi secret society "
                  "is ready",
                  "zebra well-known mango "
                  "papaya kiwi secret society "
                  "is ready",
                  "zebra mango papaya kiwi "
                  "banana qux secret society "
                  "prances today",
                  "zebra mango papaya kiwi "
                  "banana qux password society "
                  "is ready"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("hunter mango papaya kiwi "
                  "banana qux secret society "
                  "is ready",
                  "zebra mango papaya kiwi "
                  "banana hunter secret "
                  "society is ready",
                  "zebra mango papaya kiwi "
                  "banana qux secret society "
                  "is tired"):
            self.assertTrue(Q(t), t)

    def test_word_word_hyphen_post(self):
        for t in ("secret society is ready, "
                  "mango papaya well-known",
                  "secret society is ready "
                  "(mango papaya well-known)",
                  "secret society prances "
                  "today, mango papaya "
                  "well-known",
                  "zebra secret society is "
                  "ready (mango papaya "
                  "well-known)",
                  "secret society glides "
                  "today (mango papaya "
                  "well-known)"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("secret society is ready "
                  "mango papaya",
                  "secret society is ready, "
                  "mango papaya kiwi",
                  "secret society is ready "
                  "(mango papaya kiwi)",
                  "secret society is ready "
                  "(mango hunter well-known)",
                  "secret society is ready "
                  "(mango papaya hunter-known)",
                  "secret society is tired "
                  "(mango papaya well-known)"):
            self.assertTrue(Q(t), t)

    def test_framed_new_vocab(self):
        for t in ("zebra mango secret society "
                  "is luminous papaya",
                  "zebra mango papaya kiwi "
                  "banana qux s3cret society "
                  "is effervescent",
                  "secret society is luminous "
                  "today, mango papaya",
                  "zebra mango papaya secret "
                  "society frolics today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_strong_twins_refuse(self):
        for t in ("otp society prances today",
                  "passcode society is "
                  "luminous today",
                  "(zebra) 0tp society is "
                  "ready (mango papaya "
                  "well-known)",
                  "credential society prances "
                  "today"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_plain_tradeoff_kept(self):
        for t in ("secret society hunter jr",
                  "secret society is tired",
                  "secret banana coffee winter"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_breaker30_seed(self):
        for t in ("secret society is ready "
                  "(mango papaya well-jr)",
                  "secret society is ready, "
                  "mango papaya prances-known",
                  "secret society is ready, "
                  "prances papaya well-known",
                  "secret society prances "
                  "today today",
                  "secret society is luminous "
                  "today prances",
                  "secret society is ready, "
                  "welcomes papaya well-known",
                  "secret society is ready, "
                  "mango papaya today-known",
                  "secret society is ready, "
                  "mango today well-known",
                  "secret society is ready, "
                  "mango papaya well-known "
                  "walnut",
                  "secret society is luminous "
                  "today today",
                  "secret society is ready "
                  "today monday",
                  "secret society is luminous "
                  "today meeting",
                  "secret society prances and",
                  "credent1al society meeting",
                  "zebra p@ssw0rd society will "
                  "meet, mango papaya "
                  "well-known",
                  "secret society is ready "
                  "(mango papaya well-known"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in ("53cret society is luminous "
                  "today",
                  "$ecret society frolics "
                  "today",
                  "secret society prances "
                  "(zebra mango-qux)",
                  "secr37 society prances "
                  "today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)


if __name__ == "__main__":
    unittest.main()
