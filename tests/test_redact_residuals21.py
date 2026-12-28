import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    _redact_secret_text as R,
    _secret_query as Q,
)


class Residuals21(unittest.TestCase):
    def test_society_phrase_tail(self):
        for t in ("secret society wine tasting today",
                  "secret society wine tasting club",
                  "secret society garden party sunday",
                  "secret society book club today",
                  "secret society charity gala tonight",
                  "key society awards ceremony friday"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("secret society wine tasting hunter",
                  "secret society book club hunter jr",
                  "password society charity gala"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_opens_at_noon(self):
        for t in ("secret society opens at noon",
                  "secret society opens at nine",
                  "secret society opens at dawn",
                  "secret society closes at dusk",
                  "secret society meets at noon",
                  "secret society opens its doors",
                  "secret society opens the garden",
                  "key society starts at midnight"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("secret society opens at hunter",
                  "secret society opens its hunter",
                  "secret society opens the hunter jr",
                  # residuals23 supersedes: strong
                  # opens-at legit now passes
                  "otp society opens at noon"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_predicates_ring(self):
        for t in ("secret society is loud",
                  "secret society is dark",
                  "secret society is bright",
                  "secret society is warm",
                  "secret society is cool",
                  "secret society is fresh",
                  "secret society is new",
                  "secret society is old",
                  "secret society is excited",
                  "secret society is worried",
                  "secret society is closed sunday"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("secret society is loud jr",
                  "secret society is excited hunter",
                  "password society is excited"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_verbs_ring(self):
        for t in ("secret society hosts today",
                  "secret society welcomes today",
                  "secret society performs today",
                  "secret society marches today",
                  "secret society exhibits today",
                  "secret society debates today",
                  "secret society elects today",
                  "secret society rehearses today",
                  "secret society celebrates today",
                  "secret society votes today",
                  "secret society announces today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        self.assertTrue(Q("secret society hosts hunter jr"))
        self.assertIn("[redacted]",
                      R("secret society hosts hunter jr"))

    def test_legit_phrases(self):
        for t in ("secret block party",
                  "secret flea market",
                  "secret talent show",
                  "secret fashion show",
                  "secret bake sale",
                  "secret garage sale",
                  "secret charity gala",
                  "secret awards ceremony",
                  "secret job fair"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("password charity gala",
                  "password awards ceremony",
                  "password block party"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_strong_legit_sentence(self):
        for t in ("password society is ready",
                  "password society is ready today",
                  "password society meeting today",
                  "password society book club"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("password society is tired",
                  "password society is ready hunter",
                  "password society opens today",
                  "password wine tasting"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_opening_hours_comma(self):
        t = ("secret banana, coffee and winter "
             "market opening hours")
        self.assertFalse(Q(t), t)
        self.assertEqual(R(t), t, t)
        t2 = ("secret hunter, coffee and winter "
              "market opening hours")
        self.assertTrue(Q(t2), t2)
        self.assertIn("[redacted]", R(t2), t2)

    def test_breaker_incorporated(self):
        for t in ("otp society is ready",
                  "passcode society book club",
                  "credential society meeting today",
                  "secret society hosts and hosts"):
            # query gate refuses; free renders
            # event words (named asymmetry)
            self.assertTrue(Q(t), t)
        for t in ("password society is open",
                  "secret block party book club",
                  "secret society hosts today jr",
                  "secret society hosts jr",
                  "secret society flea market jr",
                  "secret loud, dark and bright "
                  "warm opening hours"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in ("secret society is loud sunday",
                  "secret society opens at noon today",
                  "secret society a bake sale",
                  "key book club",
                  "key society meeting tonight"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_kept_tradeoffs(self):
        self.assertEqual(R("password Hunter Fox Wolf"),
                         "password Hunter Fox Wolf")
        self.assertEqual(R("secret banana coffee winter"),
                         "secret banana coffee winter")
        self.assertIn(
            "[redacted]",
            R("secret banana coffee winter summer"))


if __name__ == "__main__":
    unittest.main()
