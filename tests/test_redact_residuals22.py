import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    _redact_secret_text as R,
    _secret_query as Q,
)


class Residuals22(unittest.TestCase):
    def test_strong_twin_free_alignment(self):
        for t in ("otp society is ready",
                  "passcode society book club",
                  "credential society meeting today",
                  "otp society is ready today",
                  "credential society is ready jr",
                  "0tp society is ready",
                  "passwd society book club",
                  "passphrase society is closed"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in ("password society is ready",
                  "secret society is ready",
                  "token society is ready",
                  "key society book club"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_separator_legit_renders(self):
        for t in ("secret-society-opens-at-noon",
                  "secret-society-is-ready",
                  "secret_society_is_ready",
                  "secret.society.is.ready",
                  "secret-banana-coffee",
                  "p@ssword-society-is-ready",
                  "key-society-meeting-today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("secret-hunter-fox",
                  "secret-banana-coffee-winter-summer",
                  "otp-society-is-ready",
                  "secret/society/is/ready",
                  "secret.elephant.giraffe.zebra.zoo",
                  "secret-garlic-onion-tomato-kitchen"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_leet_strong_alignment(self):
        self.assertFalse(Q("p@ssword society is ready"))
        self.assertEqual(R("p@ssword society is ready"),
                         "p@ssword society is ready")
        for t in ("p@ssword society hunter jr",
                  "p@ssword society is tired"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_fox_opening_hours(self):
        for t in ("secret fox, coffee and winter "
                  "market opening hours",
                  "secret fox", "secret fox jr",
                  "key fox, coffee and winter "
                  "market opening hours"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        t = ("secret banana, coffee and winter "
             "market opening hours")
        self.assertFalse(Q(t), t)
        self.assertEqual(R(t), t, t)

    def test_verb_stacking_alignment(self):
        for t in ("secret society hosts and hosts",
                  "secret society hosts and "
                  "welcomes today"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        t = "secret society hosts and welcomes"
        self.assertFalse(Q(t), t)
        self.assertEqual(R(t), t, t)

    def test_opens_at_number_words(self):
        for w in ("one", "two", "three", "four",
                  "five", "six", "seven", "eight"):
            t = f"secret society opens at {w}"
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("secret society opens at hunter",
                  "password society opens at seven"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_verb_ring_widened(self):
        for w in ("studies", "paints", "cooks",
                  "writes", "draws", "knits",
                  "reads"):
            t = f"secret society {w} today"
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        t = "password society studies today"
        self.assertTrue(Q(t), t)
        self.assertIn("[redacted]", R(t), t)

    def test_strong_legit_weekday_tail(self):
        for t in ("password society is ready monday",
                  "password society meeting monday",
                  "password society book club today",
                  "password society book club friday"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("password society is ready hunter",
                  "otp society is ready monday"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_kept_tradeoffs(self):
        self.assertEqual(R("password Hunter Fox Wolf"),
                         "password Hunter Fox Wolf")
        self.assertEqual(R("secret banana coffee winter"),
                         "secret banana coffee winter")
        self.assertIn(
            "[redacted]",
            R("secret banana coffee winter summer"))

    def test_breaker_incorporated(self):
        for t in ("secret society opens at one-eight",
                  "secret society opens at seven thirty",
                  "api key society is ready",
                  "otp-society is ready",
                  "cr3dential society is ready",
                  "p@sscode society hunter jr",
                  "pa55word society is tired",
                  "o7p society is ready",
                  "credentia1 society hunter jr",
                  "password fox hunter jr",
                  "my secret is fox",
                  "secret society is ready is ready",
                  "secret society book club book club",
                  "secret society is ready jr",
                  "otp is 18", "password is 18"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in ("password manager is ready",
                  "credential manager is ready",
                  "otp app is ready",
                  "secret society-opens at noon",
                  "secret society-is-ready",
                  "secret society runs today",
                  "secret society talks today",
                  "secret society laughs today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)


if __name__ == "__main__":
    unittest.main()
