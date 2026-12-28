import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    _redact_secret_text as R,
    _secret_query as Q,
)


class Residuals16(unittest.TestCase):
    def test_combo_coherent_cap(self):
        for t in ("secret society dance ballet salsa tango studio",
                  "secret bello garlic onion tomato pepper kitchen",
                  "secret dance ballet salsa tango waltz studio",
                  "secret society bello dance ballet salsa tango studio"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_combo_coherent_abuse(self):
        for t in ("secret society dance dance salsa tango studio",
                  "secret society dance ballet hunter tango studio",
                  "secret society dance-ballet-salsa-tango-studio",
                  "password society dance ballet salsa tango studio",
                  "password dance ballet salsa tango waltz studio"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_closed_vocab_categories(self):
        for t in ("secret astronomy telescope comet observatory",
                  "secret knitting yarn sweater pattern",
                  "secret baking sourdough yeast oven",
                  "secret hiking trail summit camp",
                  "secret photography camera lens tripod",
                  "secret textile knitting yarn pattern"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_closed_vocab_strong_hunter(self):
        for t in ("password astronomy telescope comet observatory",
                  "password knitting yarn sweater pattern",
                  "password baking sourdough yeast oven",
                  "secret knitting yarn hunter pattern",
                  "secret astronomy telescope hunter observatory"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
            self.assertNotIn("hunter", R(t), t)

    def test_strong_tail_places(self):
        for t in ("password history pool", "password history party",
                  "password history beach", "password manager pool",
                  "password reset beach", "password pool",
                  "otp history pool"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in ("password history lesson", "password manager app",
                  "password reset email", "secret history pool"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_repeat_prefix(self):
        for t in ("secret society society tent lantern forest",
                  "secret bello bello tent lantern forest",
                  "secret dance dance salsa studio",
                  "secret garlic garlic onion kitchen",
                  "secret society bello bello dance ballet salsa studio"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_surname_suffix_free(self):
        for t in ("secret society hunter jr",
                  "token bello hunter sr",
                  "secret society van wolf jr",
                  "secret society hunter msc",
                  "secret society al smith jr",
                  "secret society hunter, jr",
                  "secret order hunter jr"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_surname_suffix_abuse(self):
        for t in ("secret society hunter fox jr",
                  "secret society hunter",
                  "password society hunter jr",
                  "secret society dr hunter jr",
                  "secret society hunter jr hunter"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
            self.assertNotIn("hunter", R(t), t)

    def test_breaker_separator_chains(self):
        for t in ("secret society dance,ballet,salsa,tango,studio",
                  "secret society dance ballet salsa tango tango studio",
                  "secret astronomy astronomy telescope observatory"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_legit_preserved(self):
        for t in ("secret banana coffee winter",
                  "secret garlic onion tomato kitchen",
                  "secret society meeting today",
                  "secret pool party today",
                  "password history lesson plan"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        self.assertEqual(R("password Hunter Fox Wolf"),
                         "password Hunter Fox Wolf")
        self.assertEqual(R("Secret Society Hunter"),
                         "Secret Society Hunter")


if __name__ == "__main__":
    unittest.main()
