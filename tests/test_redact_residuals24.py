import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    _redact_secret_text as R,
    _secret_query as Q,
)


class Residuals24(unittest.TestCase):
    def test_framed_plain_tradeoff_aligns(self):
        for t in ("note secret society is tired "
                  "thanks",
                  "the secret society hunter jr "
                  "please",
                  "please secret society is tired",
                  "secret society is tired please",
                  "x secret society hunter jr y",
                  "note key society is angry "
                  "thanks"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_framed_strong_leet_refuse(self):
        for t in ("note password society is "
                  "tired thanks",
                  "note s3cret society is tired "
                  "thanks",
                  "the s3cret society hunter jr "
                  "please",
                  "x otp society is ready y",
                  "note password society hunter "
                  "jr thanks"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_unframed_embedded_legit(self):
        for t in ("x secret society is ready y",
                  "hello secret society is ready "
                  "world",
                  "friends secret society is "
                  "ready everyone",
                  "morning secret society is "
                  "ready evening",
                  "announcement secret society "
                  "book club friday",
                  "a secret society is ready b",
                  "news secret society is ready "
                  "update",
                  "x password society is ready y"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_embedded_chosen_refuses(self):
        for t in ("hunter secret society is "
                  "ready fox",
                  "xx secret society is ready yy",
                  "the secret society climbs jr "
                  "please"):
            self.assertTrue(Q(t), t)

    def test_verb_ring_widened(self):
        for w in ("climbs", "sails", "rows",
                  "skates", "jogs",
                  "volunteers"):
            t = f"secret society {w} today"
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
            t = f"s3cret society {w} today"
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("secret society climbs",
                  "secret society climbs and "
                  "sails",
                  "note secret society climbs "
                  "today thanks"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("password society climbs "
                  "today",
                  "secret society climbs jr",
                  "secret society climbs and "
                  "climbs"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_predicate_ring_widened(self):
        for w in ("grateful", "hopeful",
                  "thankful", "serene",
                  "merry"):
            for pre in ("secret", "s3cret"):
                t = f"{pre} society is {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        t = "secret society is grateful ready"
        self.assertTrue(Q(t), t)
        self.assertIn("[redacted]", R(t), t)

    def test_phrase_ring_widened(self):
        for t in ("secret society story time",
                  "secret society open mic today",
                  "note secret society story "
                  "time thanks"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        t = "password society story time"
        self.assertTrue(Q(t), t)
        self.assertIn("[redacted]", R(t), t)

    def test_breaker_incorporated(self):
        for t in ("note password society is "
                  "serene today thanks",
                  "x password society is serene "
                  "today y",
                  "note password society climbs "
                  "today thanks",
                  "note password society is "
                  "grateful today thanks",
                  "note password society story "
                  "time thanks",
                  "secret society is serene "
                  "ready",
                  "secret society story time jr"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in ("s3cret society open mic "
                  "today",
                  "secret society open-mic "
                  "today",
                  "announcement secret society "
                  "story time friday",
                  "friends secret society open "
                  "mic today everyone",
                  "hello s3cret society climbs "
                  "today world",
                  "announcement secret society "
                  "hunter jr friday"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_plain_tradeoff_kept(self):
        for t in ("secret society hunter jr",
                  "secret society is tired",
                  "secret banana coffee winter"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        self.assertEqual(
            R("password Hunter Fox Wolf"),
            "password Hunter Fox Wolf")


if __name__ == "__main__":
    unittest.main()
