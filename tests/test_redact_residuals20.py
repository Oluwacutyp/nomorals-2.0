import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    _redact_secret_text as R,
    _secret_query as Q,
)


class Residuals20(unittest.TestCase):
    def test_broad_surnames_after_is(self):
        for t in ("secret society is amber",
                  "secret society is amber jr",
                  "secret society is apple",
                  "secret society is forest jr",
                  "secret society is silver today",
                  "secret society is spring jr",
                  "secret society is star",
                  "secret society is ruby jr",
                  "secret society is snow",
                  "secret society is willow jr"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in ("secret society is garden",
                  "secret society amber",
                  "secret amber necklace"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_society_a_hunter(self):
        for t in ("secret society a hunter jr",
                  "secret society a smith jr",
                  "secret society a hunter attended",
                  "secret society is a hunter",
                  "secret society was a hunter jr"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in ("secret society a meeting",
                  "secret society a meeting today",
                  "secret society is a meeting"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_and_chain_trailing(self):
        for t in ("secret garlic onion tomato and",
                  "secret garlic and onion and",
                  "secret society meeting and",
                  "secret banana coffee winter and"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        self.assertTrue(Q("secret hunter and"))
        self.assertIn("[redacted]",
                      R("secret hunter and"))

    def test_comma_surname_align(self):
        for t in ("key society, hunter jr",
                  "secret society, hunter jr",
                  "secret society, smith jr"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("secret society, hunter attended",
                  "secret society, hunter fox"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_opens_today(self):
        for t in ("secret society opens today",
                  "secret society closes tonight",
                  "key society opens today",
                  "secret society started today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("password society opens today",
                  "secret society opens hunter",
                  "secret society opens at noon"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_predicates_angry_tired(self):
        for t in ("secret society is angry",
                  "secret society is tired",
                  "secret society is tired today",
                  "secret society is hungry",
                  "secret society is sick",
                  "secret society is done",
                  "secret society is online",
                  "secret society is sleepy",
                  "secret society is calm"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("secret society is angry hunter",
                  "password society is tired"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_legit_phrases_vocab(self):
        for t in ("secret wine tasting",
                  "secret yard sale",
                  "secret happy hour",
                  "secret open house",
                  "secret society tennis court",
                  "secret court",
                  "secret football pitch"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("password history court",
                  "password history pitch",
                  "password history tasting"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_breaker_incorporated(self):
        for t in ("password society a hunter jr",
                  "password society is amber jr",
                  "otp society is amber jr",
                  "secret society and hunter jr",
                  "secret society and amber jr",
                  "secret society is ready and fox jr",
                  "secret society a meeting hunter",
                  "secret society a meeting and hunter jr",
                  "secret society is garden jr",
                  "secret society is cliff jr",
                  "secret society is winter jr",
                  "secret society opens cliff jr"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in ("secret society, amber jr",
                  "key society, amber jr",
                  "Secret Society, Smith Jr",
                  "secret society, hunter jr attended",
                  "key society wine tasting",
                  "secret society a wine tasting",
                  "secret society meets today",
                  "secret society gathers today",
                  "secret society opens monday",
                  "secret society is dead",
                  "secret society is glad",
                  "secret society is offline",
                  "secret society is young"):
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
