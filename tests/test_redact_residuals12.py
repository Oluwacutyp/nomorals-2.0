import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    _redact_secret_text as R,
    _secret_query as Q,
)


class Residuals12(unittest.TestCase):
    def test_coherent_cooking_weather(self):
        for t in ("secret garlic onion tomato kitchen",
                  "secret basil oregano thyme garden",
                  "secret roasting grilling frying kitchen",
                  "secret thunder lightning rainfall storm",
                  "secret thunder lightning rainfall forecast"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_coherent_space_clothing_tools(self):
        for t in ("secret comet asteroid meteor observatory",
                  "secret planet orbit galaxy planetarium",
                  "secret jacket sweater scarf shop",
                  "secret hammer wrench screwdriver toolbox"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_roasting_vocab(self):
        for t in ("secret roasting", "key roasting pan",
                  "secret frying pan"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("password roasting",
                  "password history roasting",
                  "password comet", "password sweater"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_repeats_and_hunter(self):
        for t in ("secret garlic garlic tomato kitchen",
                  "secret garlic onion tomato hunter kitchen",
                  "secret comet comet meteor observatory"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_strong_phrase_tail(self):
        for t in ("password garlic onion tomato kitchen",
                  "password history garlic onion tomato kitchen"):
            self.assertTrue(Q(t), t)
            self.assertNotIn("garlic", R(t), t)
            self.assertNotIn("onion", R(t), t)
        self.assertEqual(R("password history banana"),
                         "password history banana")
        self.assertNotIn(
            "banana",
            R("password history banana coffee winter"))

    def test_separator_chains(self):
        for t in ("secret garlic, onion, tomato kitchen",
                  "secret garlic-onion-tomato-kitchen",
                  "secret comet.asteroid.meteor.observatory",
                  "secret hammer/wrench/screwdriver/toolbox"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_plural_and_tails(self):
        for t in ("secret violin and cello and flute recital",
                  "secret violin and cello and flute recitals",
                  "secret elephant and giraffe and zebra habitats",
                  "secret train and plane and boat depots",
                  "secret thunder and lightning and rainfall storms",
                  "secret comets asteroids meteors observatories",
                  "secret sweaters jackets scarves shops",
                  "secret scarves gloves mittens shop",
                  "secret hammers wrenches chisels toolboxes"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_breaker_strong_and_chains(self):
        for t in ("password manager garlic onion tomato kitchen",
                  "password guide garlic onion tomato kitchen",
                  "password history garlic-onion-tomato",
                  "password history garlic.onion.tomato",
                  "secret society garlic-onion-tomato",
                  "secret,garlic,onion,tomato",
                  "secret elephant elephant and zebra zoo",
                  "secret garlic onion and elephant kitchen"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        self.assertNotIn(
            "garlic",
            R("password manager garlic onion tomato kitchen"))
        for t in ("password manager garlic onion kitchen",
                  "secret garlic onion tomato and kitchen",
                  "secret storm", "secret recital",
                  "secret galaxies nebulae comets observatory",
                  "secret shirt jacket hat wardrobe",
                  "secret glove mitten boot shop"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_singular_decision_and_legit(self):
        # ss/us endings are not singularized into
        # legit words; exact broad forms still pass.
        for t in ("secret glass bus tennis stadium",
                  "secret status bonus tennis stadium"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in ("secret buses trams trains stations",
                  "secret banana coffee winter",
                  "secret elephant giraffe zebra zoo"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        self.assertEqual(R("password Hunter Fox Wolf"),
                         "password Hunter Fox Wolf")


if __name__ == "__main__":
    unittest.main()
