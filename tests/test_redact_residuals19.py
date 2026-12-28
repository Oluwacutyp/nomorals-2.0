import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    _redact_secret_text as R,
    _secret_query as Q,
)


class Residuals19(unittest.TestCase):
    def test_bare_key_pin_combo(self):
        for t in ("key society", "pin society",
                  "key society today",
                  "pin society tonight",
                  "key bello", "pin menu",
                  "key club", "pin mascot",
                  "key society meeting today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("password society",
                  "key society hunter",
                  "pin society hunter fox"):
            self.assertTrue(Q(t), t)

    def test_predicate_sentence(self):
        for t in ("secret society is ready",
                  "secret society is meeting today",
                  "secret society is open",
                  "secret society is closed",
                  "secret society is fine",
                  "secret society is away",
                  "key society is ready",
                  "token society was open",
                  "pin society is meeting"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("secret society is smith",
                  "secret society is ready hunter"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        # residuals21 supersedes: strong legit sentence passes like free renders
        self.assertFalse(Q("password society is ready"))

    def test_surname_set_expanded(self):
        for t in ("secret society is james",
                  "secret society is james jr",
                  "secret society is price",
                  "secret society is page jr",
                  "secret society is black",
                  "secret society is bishop jr",
                  "secret society is knight",
                  "secret society is eagle jr"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_society_surname_query_align(self):
        for t in ("secret society smith",
                  "key society smith",
                  "secret society young",
                  "token society hill",
                  "pin society stone"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("secret society hunter",
                  "secret society fox",
                  "password society smith"):
            self.assertTrue(Q(t), t)

    def test_closed_vocab_categories(self):
        for t in ("secret book novel chapter library",
                  "secret running marathon training track",
                  "secret swimming laps pool goggles",
                  "secret cooking pasta basil kitchen",
                  "secret baking bread yeast oven",
                  "secret hiking trail boots summit",
                  "secret surfing wave board beach",
                  "secret skiing snow slope mountain",
                  "secret tennis racket ball court",
                  "secret football boots goal pitch",
                  "secret basketball hoop ball court",
                  "secret coffee beans roast shop",
                  "secret tea leaves kettle shop",
                  "secret pizza dough cheese oven",
                  "secret sushi rice seaweed kitchen",
                  "secret salad greens cucumber kitchen",
                  "secret soup broth vegetables kitchen"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_closed_vocab_abuse(self):
        for t in ("password history goal",
                  "password history slope",
                  "password history court",
                  "password history pitch",
                  "secret tennis racket hunter court",
                  "secret cooking pasta hunter kitchen"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_breaker_incorporated(self):
        for t in ("secret society is barnes jr",
                  "secret society is west",
                  "secret society is temple jr",
                  "password history trivia",
                  "password history lasagna"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in ("Key Society, Hunter attended",
                  "key society ready",
                  "key society club",
                  "secret society ready",
                  "secret society is open now",
                  "secret society is now open",
                  "secret society is quiet",
                  "secret society trivia night",
                  "secret society lasagna",
                  "secret trivia club"):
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
