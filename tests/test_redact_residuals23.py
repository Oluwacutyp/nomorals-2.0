import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    _redact_secret_text as R,
    _secret_query as Q,
)


class Residuals23(unittest.TestCase):
    def test_embedded_frame_passes(self):
        for t in ("the secret society is ready "
                  "today please",
                  "note secret society book club "
                  "friday thanks",
                  "please secret society is ready",
                  "secret society is ready please",
                  "the password society is ready "
                  "please"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_embedded_chosen_refuses(self):
        for t in ("please otp society is ready "
                  "thanks",
                  "the secret hunter fox please",
                  "please secret society hunter "
                  "fox thanks"):
            self.assertTrue(Q(t), t)

    def test_weak_leet_tails_refuse(self):
        for t in ("s3cret society hunter jr",
                  "s3cret society is tired",
                  "k3y society hunter jr",
                  "t0ken society is tired",
                  "p1n society hunter jr"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_weak_leet_legit_renders(self):
        for t in ("s3cret society is ready",
                  "s3cret society meeting today",
                  "s3cret society book club",
                  "k3y society is ready"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_plain_weak_tradeoff_kept(self):
        for t in ("secret society hunter jr",
                  "secret society is tired"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_verb_ring_widened(self):
        for w in ("fishes", "cycles",
                  "photographs", "bakes",
                  "gardens", "swims"):
            t = f"secret society {w} today"
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        t = "password society fishes today"
        self.assertTrue(Q(t), t)
        self.assertIn("[redacted]", R(t), t)

    def test_predicate_ring_widened(self):
        for w in ("joyful", "cheerful",
                  "peaceful"):
            t = f"secret society is {w} today"
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_strong_opens_at(self):
        for t in ("password society opens at nine",
                  "password society opens at noon",
                  "password society opens at noon "
                  "today",
                  "password society opens at "
                  "twelve friday"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("password society opens at "
                  "hunter",
                  "otp society opens at nine"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_phrase_ring_widened(self):
        for t in ("secret society farmers market",
                  "secret society craft fair today",
                  "secret society book sale",
                  "secret society music night"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_breaker_incorporated(self):
        for t in ("the s3cret society hunter jr "
                  "please",
                  "note k3y society is tired "
                  "thanks",
                  "s3cret society van hunter jr",
                  "s3cret society hunter jr today",
                  "s3crets society hunter jr",
                  "$ecret society hunter jr",
                  "53cret society hunter jr",
                  "s3cret s0ciety hunter jr",
                  "s3cret society was tired",
                  "s3cret-society is tired",
                  "s3cret society is ready jr",
                  "secret society fishes jr",
                  "secret society is joyful ready",
                  "password society farmers "
                  "market"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        # residuals25 superseded: proud is
        # now legit predicate vocab
        self.assertFalse(Q(
            "s3cret society is proud"))
        # residuals24 superseded: framed plain
        # tradeoff aligns with unframed plain
        self.assertFalse(Q(
            "note secret society is tired thanks"))
        self.assertFalse(Q(
            "the secret society hunter jr please"))
        for t in ("note: secret society is ready, "
                  "thanks",
                  "secret society fishes",
                  "key society cycles",
                  "secret society fishes and "
                  "dances",
                  "s3cret society fishes today",
                  "secret society was joyful",
                  "secret society is joyful "
                  "tomorrow",
                  "password society opens at nine "
                  "tomorrow",
                  "password society closes at "
                  "nine"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_kept_tradeoffs(self):
        self.assertEqual(
            R("password Hunter Fox Wolf"),
            "password Hunter Fox Wolf")
        self.assertEqual(
            R("secret banana coffee winter"),
            "secret banana coffee winter")
        # residuals24: single-letter frame passes
        self.assertFalse(
            Q("x secret society is ready y"))


if __name__ == "__main__":
    unittest.main()
