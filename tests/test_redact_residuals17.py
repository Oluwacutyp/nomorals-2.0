import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    _redact_secret_text as R,
    _secret_query as Q,
)


class Residuals17(unittest.TestCase):
    def test_closed_vocab_categories(self):
        for t in ("secret pottery clay glaze kiln studio",
                  "secret surfing wave tide surfboard beach",
                  "secret painting canvas brush color gallery",
                  "secret painting canvas brush colour gallery",
                  "secret gardening seed soil flower garden",
                  "secret reading novel chapter page library",
                  "secret cycling bike wheel helmet road",
                  "secret pottery clay glaze kiln museum",
                  "secret surfing wave tide ocean beach"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_closed_vocab_abuse(self):
        for t in ("password pottery clay glaze kiln studio",
                  "password history clay",
                  "password history pottery",
                  "password history surfing",
                  "secret pottery clay clay kiln studio",
                  "secret pottery clay hunter kiln studio",
                  "secret clay.glaze.kiln studio",
                  "secret wave.tide.color"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_suffix_after_coherent(self):
        for t in ("secret garlic onion tomato kitchen msc",
                  "secret dance ballet salsa studio jr",
                  "secret society garlic onion tomato kitchen msc",
                  "token garlic onion tomato kitchen cpa",
                  "secret garlic onion tomato kitchen, msc"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_suffix_after_coherent_abuse(self):
        for t in ("password history garlic onion tomato kitchen msc",
                  "secret garlic onion tomato kitchen msc jr",
                  "secret garlic onion tomato kitchen hunter",
                  "secret garlic onion tomato pepper msc",
                  "secret banana coffee winter msc"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_surname_suffix_trailing(self):
        self.assertEqual(R("secret society hunter jr fox"),
                         "secret society hunter jr [redacted]")
        self.assertEqual(R("secret order hunter jr fox"),
                         "secret order hunter jr [redacted]")
        self.assertEqual(R("secret society hunter jr garlic"),
                         "secret society hunter jr [redacted]")
        self.assertEqual(R("secret society hunter jr attended"),
                         "secret society hunter jr attended")
        for t in ("secret society hunter jr fox",
                  "secret order hunter jr fox"):
            self.assertTrue(Q(t), t)

    def test_surname_suffix_trailing_abuse(self):
        # repeat surname redacts whole sequence (residuals16)
        t = "secret society hunter jr hunter"
        self.assertTrue(Q(t), t)
        self.assertNotIn("hunter", R(t), t)
        self.assertIn("[redacted]", R("secret order hunter"))

    def test_function_surname_tightened(self):
        for t in ("secret society is smith jr",
                  "secret society the smith jr",
                  "secret society was smith jr",
                  "secret society is the smith jr",
                  "secret society is smith, jr"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
            self.assertNotIn("smith", R(t), t)
        self.assertEqual(R("secret society is meeting today"),
                         "secret society is meeting today")

    def test_coherent_func_tail(self):
        t = "secret pottery clay glaze kiln studio today"
        self.assertEqual(R(t), t)

    def test_legit_preserved(self):
        for t in ("secret banana coffee winter",
                  "secret garlic onion tomato kitchen",
                  "secret society hunter jr",
                  "secret society meeting today",
                  "key lime pie",
                  "secret banana. Coffee today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        self.assertEqual(R("password Hunter Fox Wolf"),
                         "password Hunter Fox Wolf")
        self.assertEqual(R("Secret Society Hunter"),
                         "Secret Society Hunter")

    def test_within_cap_bound_tradeoffs(self):
        # named residuals: within-cap chosen names and
        # within-bound broad phrases render by design
        self.assertEqual(R("secret Hunter Fox"),
                         "secret Hunter Fox")
        self.assertFalse(Q("secret banana coffee winter"))
        t = "secret banana coffee winter summer"
        self.assertTrue(Q(t), t)
        self.assertIn("[redacted]", R(t), t)


if __name__ == "__main__":
    unittest.main()
