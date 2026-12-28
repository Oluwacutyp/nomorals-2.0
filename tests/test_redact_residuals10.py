import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    _redact_secret_text as R,
    _secret_query as Q,
)


class Residuals10(unittest.TestCase):
    def test_query_name_suffix(self):
        for q in ("secret society hunter jr",
                  "secret society van wolf jr",
                  "token bello hunter sr"):
            self.assertFalse(Q(q), q)
        for q in ("secret hunter fox jr",
                  "secret hunter jr",
                  "password society hunter jr",
                  "secret society hunter"):
            self.assertTrue(Q(q), q)

    def test_coherent_new_categories(self):
        for t in ("secret pottery origami calligraphy market",
                  "secret river mountain forest trail",
                  "secret dentist doctor nurse clinic",
                  "secret kitchen bedroom bathroom tour"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_coherent_five_word(self):
        t = "secret river mountain forest lake trail"
        self.assertFalse(Q(t))
        self.assertEqual(R(t), t)
        t2 = "secret pottery origami calligraphy painting gallery"
        self.assertFalse(Q(t2))
        self.assertEqual(R(t2), t2)

    def test_coherent_repeats_refuse(self):
        for t in ("secret river river forest lake trail",
                  "secret art art art gallery",
                  "secret banana coffee winter garden"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_vocab_widened(self):
        for t in ("secret dentist clinic",
                  "key notebook pencil",
                  "secret river trail",
                  "pin umbrella backpack"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        self.assertTrue(Q("password dentist"))
        self.assertIn("[redacted]", R("password dentist"))

    def test_breaker_cases(self):
        for q in ("secret society hunter fox jr",
                  "secret jr hunter fox jr",
                  "secret and hunter fox jr",
                  "secret society river forest river trail"):
            self.assertTrue(Q(q), q)
        for t in ("secret society de la cruz jr",
                  "secret society hunter, jr",
                  "secret society hunter dds",
                  "secret society al smith jr",
                  "secret society river market fair",
                  "secret society river forest lake trail",
                  "secret river forest lake ocean and trail"):
            self.assertFalse(Q(t), t)
        self.assertIn("[redacted]", R(
            "secret pottery origami and calligraphy "
            "painting drawing gallery"))
        self.assertEqual(
            R("secret banana bread and coffee winter market"),
            "secret banana bread and coffee winter market")

    def test_legit_preserved(self):
        for t in ("secret banana coffee winter",
                  "password Hunter Fox Wolf",
                  "Secret Society Hunter"):
            self.assertEqual(R(t), t, t)


if __name__ == "__main__":
    unittest.main()
