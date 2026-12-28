import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    _redact_secret_text as R,
    _secret_query as Q,
)


class Residuals18(unittest.TestCase):
    def test_and_coherent_free(self):
        for t in ("secret pottery clay glaze and kiln studio",
                  "secret pottery clay and glaze kiln studio",
                  "secret garlic and onion tomato pepper kitchen",
                  "secret garlic onion tomato kitchen and",
                  "secret garlic onion tomato kitchen today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_bike_road_two_word(self):
        for t in ("secret bike road", "token bike road",
                  "secret bike road today", "secret road",
                  "token road"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("secret bike road hunter",
                  "secret bike road fox",
                  "password bike road",
                  "password history road"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_and_chain_suffix(self):
        for t in ("secret garlic and onion and tomato kitchen msc",
                  "secret garlic and onion tomato kitchen msc",
                  "secret garlic onion and tomato kitchen cpa",
                  "secret hiking trail summit camp msc",
                  "secret cycling bike wheel helmet road msc"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_key_pin_society_twin(self):
        for t in ("key society garlic onion tomato kitchen",
                  "pin society garlic onion tomato kitchen",
                  "key society hunter jr",
                  "pin mascot hunter jr",
                  "key society meeting today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("key society hunter fox",
                  "key society banana coffee winter summer",
                  "password society garlic onion tomato kitchen"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_phrase_chosen_words(self):
        for t in ("mnemonic phrase clay",
                  "mnemonic phrase elephant",
                  "mnemonic phrase hunter",
                  "mnemonic phrase xyzabc",
                  "recovery phrase hunter fox",
                  "recovery phrase garlic onion",
                  "seed phrase fox",
                  "seed phrase smith"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        self.assertEqual(R("mnemonic phrase banana"),
                         "mnemonic phrase banana")
        self.assertEqual(R("mnemonic phrase manager"),
                         "mnemonic phrase manager")
        self.assertEqual(R("recovery phrase manager"),
                         "recovery phrase manager")

    def test_is_surname_no_suffix(self):
        for t in ("secret society is smith",
                  "secret society is smith today",
                  "secret society was smith",
                  "secret bello is smith",
                  "secret society is baker jr",
                  "secret society is rose jr",
                  "secret society is green"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in ("secret society is ready",
                  "secret society is meeting today"):
            self.assertEqual(R(t), t, t)

    def test_closed_vocab(self):
        for t in ("secret knitting yarn wool sweater pattern",
                  "secret knitting needles wool scarf",
                  "secret yoga stretch breath mat studio",
                  "secret yoga pose breath meditation",
                  "secret baking sourdough flour oven loaf",
                  "secret baking flour sugar butter cake",
                  "secret hiking trail mountain summit camp",
                  "secret hiking boots backpack trail",
                  "secret hiking trail summit camp forest"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_closed_vocab_abuse(self):
        for t in ("password history wool",
                  "password history breath",
                  "password history camp",
                  "secret knitting yarn yarn sweater pattern",
                  "secret yoga stretch hunter mat studio"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_kept_tradeoffs(self):
        # Within-cap / within-bound render by design;
        # broad without coherent tail redacts.
        self.assertEqual(R("password Hunter Fox Wolf"),
                         "password Hunter Fox Wolf")
        self.assertEqual(R("secret banana coffee winter"),
                         "secret banana coffee winter")
        self.assertIn(
            "[redacted]",
            R("secret banana coffee winter summer"))


if __name__ == "__main__":
    unittest.main()
