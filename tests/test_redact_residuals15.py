import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    _redact_secret_text as R,
    _secret_query as Q,
)


class Residuals15(unittest.TestCase):
    def test_category_heads(self):
        for t in ("secret theater actor stage curtain",
                  "secret geography map globe atlas",
                  "secret reading novel chapter library",
                  "secret celebration birthday candle party",
                  "secret pets dog cat home",
                  "secret seasonal autumn harvest festival",
                  "secret craft pottery origami gallery",
                  "secret animal elephant giraffe zoo",
                  "secret garden rose tulip greenhouse",
                  "secret art canvas easel studio",
                  "secret wellness yoga mat studio"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_new_categories(self):
        for t in ("secret dance ballet salsa studio",
                  "secret textile quilting embroidery loom",
                  "secret birding robin sparrow forest",
                  "secret wintersport skiing skating snow",
                  "secret boardgames chess domino board",
                  "secret classroom algebra geometry textbook",
                  "secret quilting embroidery tapestry loom"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_bello_stacking(self):
        for t in ("secret society bello tent lantern forest",
                  "secret bello society tent lantern forest",
                  "secret society bello garlic onion kitchen"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        t = "secret society bello hunter fox"
        self.assertTrue(Q(t), t)
        self.assertIn("[redacted]", R(t), t)
        self.assertNotIn("hunter", R(t), t)

    def test_newline_coherent(self):
        for t in ("secret garlic\nonion\ntomato\nkitchen",
                  "secret dance\nballet\nsalsa\nstudio"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        t = "secret Hunter\nFox\nWolf"
        self.assertTrue(Q(t), t)
        self.assertIn("[redacted]", R(t), t)

    def test_kayak_order(self):
        for t in ("secret kayak paddle lake river",
                  "secret kayak paddle river forest",
                  "secret kayak paddle river beach"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_strong_single_common(self):
        for t in ("password birthday", "password camera",
                  "password dog", "password garden",
                  "password art", "otp birthday"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in ("password history", "password reset",
                  "password manager"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_title_appositive_query(self):
        for t in ("Secret Society, Hunter attended",
                  "Secret Society, Hunter and Fox attended",
                  "Token Bello, Hunter won",
                  "Secret Hunter, Fox attended"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        t = "secret society, hunter attended"
        self.assertTrue(Q(t), t)
        self.assertIn("[redacted]", R(t), t)

    def test_breaker_strong_new_categories(self):
        for t in ("password dance ballet salsa studio",
                  "password textile quilting embroidery loom",
                  "otp birding robin sparrow forest",
                  "password boardgames chess domino board",
                  "password classroom algebra geometry textbook",
                  "password theater actor stage curtain",
                  "password history dance",
                  "password history dog"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_breaker_repeats_hunter(self):
        for t in ("secret dance dance salsa studio",
                  "secret birding robin hunter forest",
                  "secret society bello tent tent forest",
                  "secret dance-ballet-salsa",
                  "secret kayak paddle hunter river"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_legit_preserved(self):
        for t in ("secret banana coffee winter",
                  "secret garlic onion tomato kitchen",
                  "secret tent lantern campfire forest",
                  "secret dog cat rabbit home"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        self.assertEqual(R("password Hunter Fox Wolf"),
                         "password Hunter Fox Wolf")
        self.assertEqual(R("Secret Society Hunter"),
                         "Secret Society Hunter")


if __name__ == "__main__":
    unittest.main()
