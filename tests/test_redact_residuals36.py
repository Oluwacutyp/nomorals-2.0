import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    _redact_secret_text as R,
    _secret_query as Q,
)

VERBS = ("sidesteps", "backtracks", "circles", "orbits",
         "spirals", "dodges", "ducks", "perches",
         "nests", "burrows", "tunnels", "slithers",
         "wriggles", "squirms")
PREDS = ("lacquered", "varnished", "silvered", "bronzed",
         "coppery", "brassy", "pewter", "chrome",
         "nickel", "tinny", "leaden", "zinc")
S = ("well-known papaya-kiwi banana-walnut "
     "chestnut-hazel juniper-rowan")


class Residuals36(unittest.TestCase):
    def test_verb_ring_widened(self):
        for w in VERBS:
            for pre in ("secret", "s3cret"):
                t = f"{pre} society {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        for t in ("password society sidesteps today",
                  "secret society sidesteps jr",
                  "secret society sidesteps swirls",
                  "secret society swirls sidesteps",
                  "secret society sidesteps and sidesteps"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_predicate_ring_widened(self):
        for w in PREDS:
            for pre in ("secret", "s3cret"):
                t = f"{pre} society is {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        for t in ("password society is lacquered today",
                  "secret society is very lacquered",
                  "secret society is lacquered lacquered",
                  "secret society is lacquered jr",
                  "secret society is prismatic lacquered"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_twelve_word_pre_frame(self):
        for t in ("zebra mango papaya kiwi banana qux "
                  "walnut chestnut hazel juniper rowan "
                  "alder secret society is ready",
                  "well-known zebra mango papaya kiwi "
                  "banana qux walnut chestnut hazel "
                  "juniper secret society is ready",
                  "zebra mango papaya kiwi banana qux "
                  "walnut chestnut hazel juniper rowan "
                  "alder secret society sidesteps today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("hunter mango papaya kiwi banana qux "
                  "walnut chestnut hazel juniper rowan "
                  "alder secret society is ready",
                  "zebra mango papaya kiwi banana qux "
                  "walnut chestnut hazel juniper rowan "
                  "alder secret society is tired"):
            self.assertTrue(Q(t), t)

    def test_ten_piece_post(self):
        for t in (f"secret society is ready, {S}",
                  f"secret society is ready ({S})",
                  f"secret society sidesteps today, {S}",
                  f"zebra secret society is ready ({S})"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("secret society is ready mango papaya kiwi",
                  "secret society is ready, mango papaya "
                  "kiwi walnut",
                  "secret society is ready, hunter-fox "
                  "papaya-kiwi banana-walnut "
                  "chestnut-hazel juniper-rowan",
                  "secret society is ready, sidesteps-fox "
                  "papaya-kiwi banana-walnut "
                  "chestnut-hazel juniper-rowan",
                  f"secret society is tired, {S}"):
            self.assertTrue(Q(t), t)

    def test_framed_new_vocab(self):
        for t in ("zebra mango secret society is "
                  "lacquered papaya",
                  "secret society is lacquered today, "
                  "mango papaya",
                  "zebra mango papaya secret society "
                  "sidesteps today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_strong_twins_refuse(self):
        for t in ("otp society sidesteps today",
                  "passcode society is lacquered today",
                  "credential society sidesteps today",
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

    def test_breaker36_seed(self):
        for t in (f"secret society is ready, {S} alder-birch cedar-elm fig-ash oak-ash oak",
                  "secret society sidesteps now, tired-fox "
                  "papaya-kiwi banana-walnut "
                  "chestnut-hazel juniper-rowan",
                  f"secret society is ready, {S}-",
                  f"secret society is ready ({S}",
                  "secret society sidesteps and",
                  "secret society sidestep now"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in (f"secret society farmers market now, {S}",
                  "secret society meeting and today",
                  "53cret society is lacquered today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_breaker36_incorporated(self):
        for t in (f"secret society sidesteps now, {S}",
                  f"secret society is lacquered now, {S}",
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
                  f"p@ssw0rd society book club now, {S}",
                  f"password society is ready, {S}",
                  f"password society is ready now ({S})"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in (f"p@ssw0rd society farmers market now, {S}",
                  f"p@ssw0rd society movie night now, {S}",
                  f"p@ssw0rd society sidesteps now, {S}",
                  f"p@ssw0rd society is lacquered now, {S}",
                  "p@ssw0rd society farmers market now, "
                  "mango papaya",
                  "p@ssw0rd society farmers market now",
                  "p@ssw0rd society is ready now",
                  f"secret society meeting and welcomes, {S}",
                  f"secret society farmers market sidesteps, {S}",
                  f"secret society is ready lacquered ({S})",
                  "zebra mango papaya kiwi banana qux "
                  "walnut chestnut hazel juniper rowan "
                  "alder secret society is ready very",
                  f"secret society meetings and now, {S}",
                  f"secret society farmer market now, {S}",
                  f"secret society welcomes ready, {S}"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)


if __name__ == "__main__":
    unittest.main()
