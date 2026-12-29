import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    _redact_secret_text as R,
    _secret_query as Q,
)

VERBS = ("canters", "plunges", "surges", "rushes",
         "dashes", "sprints", "races", "hurries",
         "scurries", "bustles", "hovers", "cruises",
         "coasts", "slips")
PREDS = ("translucent", "diaphanous", "gossamer",
         "ethereal", "celestial", "astral", "lunar",
         "fluorescent", "bioluminescent", "sheeny",
         "satiny", "velvety")
S = "well-known mango-qux papaya-kiwi banana-walnut"


class Residuals34(unittest.TestCase):
    def test_verb_ring_widened(self):
        for w in VERBS:
            for pre in ("secret", "s3cret"):
                t = f"{pre} society {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        for t in ("password society canters today",
                  "secret society canters jr",
                  "secret society canters zigzags",
                  "secret society zigzags canters",
                  "secret society canters and canters"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_predicate_ring_widened(self):
        for w in PREDS:
            for pre in ("secret", "s3cret"):
                t = f"{pre} society is {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        for t in ("password society is translucent today",
                  "secret society is very translucent",
                  "secret society is translucent translucent",
                  "secret society is translucent jr",
                  "secret society is luminescent translucent"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_ten_word_pre_frame(self):
        for t in ("zebra mango papaya kiwi banana qux "
                  "walnut chestnut hazel juniper secret "
                  "society is ready",
                  "well-known zebra mango papaya kiwi "
                  "banana qux walnut chestnut secret "
                  "society is ready",
                  "zebra mango papaya kiwi banana qux "
                  "walnut chestnut hazel juniper secret "
                  "society canters today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("hunter mango papaya kiwi banana qux "
                  "walnut chestnut hazel juniper secret "
                  "society is ready",
                  "zebra mango papaya kiwi banana qux "
                  "walnut chestnut hazel juniper secret "
                  "society is tired"):
            self.assertTrue(Q(t), t)

    def test_eight_piece_post(self):
        for t in (f"secret society is ready, {S}",
                  f"secret society is ready ({S})",
                  f"secret society canters today, {S}",
                  f"zebra secret society is ready ({S})"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("secret society is ready mango papaya kiwi",
                  "secret society is ready, mango papaya "
                  "kiwi walnut",
                  "secret society is ready, hunter-known "
                  "mango-qux papaya-kiwi banana-walnut",
                  "secret society is ready, canters-known "
                  "mango-qux papaya-kiwi banana-walnut",
                  f"secret society is tired, {S}"):
            self.assertTrue(Q(t), t)

    def test_framed_new_vocab(self):
        for t in ("zebra mango secret society is "
                  "translucent papaya",
                  "secret society is translucent today, "
                  "mango papaya",
                  "zebra mango papaya secret society "
                  "canters today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_strong_twins_refuse(self):
        for t in ("otp society canters today",
                  "passcode society is translucent today",
                  "credential society canters today",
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

    def test_breaker34_seed(self):
        for t in (f"secret society is ready, {S} chestnut-hazel juniper-rowan alder-birch cedar-elm fig-ash oak",
                  f"secret society canters now, tired-known "
                  f"mango-qux papaya-kiwi banana-walnut",
                  f"secret society is ready, {S}-",
                  f"secret society is ready ({S}",
                  "secret society canters and",
                  "secret society canter now"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in (f"secret society farmers market now, {S}",
                  "secret society meeting and today",
                  "53cret society is translucent today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_breaker34_incorporated(self):
        for t in ("secret society farmers market now, "
                  "well-tired mango-qux papaya-kiwi "
                  "banana-walnut",
                  "secret society farmers market now, "
                  "canters-known mango-qux papaya-kiwi "
                  "banana-walnut",
                  "p@ssw0rd society is ready (tired-known "
                  "mango-qux papaya-kiwi banana-walnut)",
                  "secret society farmers market now "
                  "(hawk papaya)",
                  "secret society movie night now, "
                  "mango hunters",
                  "secret society canters now (ox papaya)",
                  "secret society farmers market now, "
                  "canters papaya",
                  "secret society canters now, well-known "
                  "mango---qux papaya-kiwi banana-walnut",
                  "secret society is ready now, "
                  f"({S}",
                  f"secret society farmers market now, {S})",
                  "secret society farmers market now, "
                  f"{S} mango2",
                  "secret society sprints ready",
                  "secret society races now very",
                  "secret society sprint now",
                  "secret society movie night and",
                  f"secret society is sad, {S}",
                  f"secret society hunter jr, {S}"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in (f"secret society canters now, {S}",
                  f"secret society is translucent now, {S}",
                  "secret society quiz night now, mango papaya",
                  f"secret society open mic now ({S})",
                  f"secret society is ready now, {S}",
                  "p@ssw0rd society is ready now, mango papaya",
                  "p@ssw0rd society book club, mango papaya",
                  "secret society canters and welcomes",
                  "secret society meeting and today, mango papaya",
                  "secret society is ready now translucent, "
                  "mango papaya",
                  f"secret society welcomes now, {S}"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)


if __name__ == "__main__":
    unittest.main()
