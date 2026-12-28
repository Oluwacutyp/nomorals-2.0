import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    _redact_secret_text as R,
    _secret_query as Q,
)


class Residuals11(unittest.TestCase):
    def test_coherent_animal(self):
        for t in ("secret elephant giraffe zebra zoo",
                  "secret penguin flamingo peacock zoo",
                  "secret goat sheep chicken farm",
                  "secret elephant giraffe zebra habitat"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_coherent_transport_subject(self):
        for t in ("secret train plane boat airport",
                  "secret bus tram subway station",
                  "secret algebra geometry calculus class",
                  "secret biology chemistry physics school"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_coherent_five_and_tails(self):
        for t in ("secret elephant giraffe zebra hippo zoo",
                  "secret violin cello flute recital",
                  "secret soccer tennis golf stadium"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_repeats_and_credential_animals(self):
        for t in ("secret elephant elephant zebra zoo",
                  "secret lion tiger elephant zoo",
                  "secret banana coffee winter recital"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_vocab_widened(self):
        for t in ("secret elephant giraffe",
                  "key bicycle helmet",
                  "secret math textbook",
                  "secret soccer"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("password elephant", "password soccer"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_query_order_and_honorific(self):
        self.assertFalse(Q("secret order hunter jr"))
        self.assertEqual(R("secret order hunter jr"),
                         "secret order hunter jr")
        for q in ("secret society dr hunter jr",
                  "secret society mr hunter jr",
                  "secret society st hunter jr"):
            self.assertTrue(Q(q), q)
        self.assertFalse(Q("secret society al smith jr"))

    def test_breaker_cases(self):
        for t in ("secret elephant giraffe hunter farm",
                  "secret elephant giraffe zebra hunter zoo",
                  "secret pottery origami hunter gallery",
                  "password history textbook helmet",
                  "password history elephant",
                  "passphrase manager elephant",
                  "secret.elephant.giraffe.zebra.zoo",
                  "secret elephant,giraffe,zebra,zoo",
                  "secret society fr hunter jr"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in ("secret elephant giraffe habitat",
                  "secret elephant giraffe zebra habitats",
                  "secret violin cello and flute recital",
                  "secret trains planes boats airports",
                  "secret order elephant giraffe zoo",
                  "password history banana"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_legit_preserved(self):
        for t in ("secret banana coffee winter",
                  "password Hunter Fox Wolf",
                  "Secret Society Hunter"):
            self.assertEqual(R(t), t, t)


if __name__ == "__main__":
    unittest.main()
