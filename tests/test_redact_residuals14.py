import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    _redact_secret_text as R,
    _secret_query as Q,
)


class Residuals14(unittest.TestCase):
    def test_coherent_swimming_running(self):
        for t in ("secret swim goggles lane pool",
                  "secret sprint relay hurdle track"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_coherent_photography_theater(self):
        for t in ("secret camera lens tripod studio",
                  "secret actor stage curtain theater"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_coherent_geography_reading(self):
        for t in ("secret map compass globe atlas",
                  "secret novel chapter author library"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_coherent_celebration_kayak(self):
        for t in ("secret birthday candle balloon party",
                  "secret kayak paddle river lake"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_plural_and_society(self):
        for t in ("secret swims goggles lanes pools",
                  "secret swim and goggles and lane pool",
                  "secret society swim goggles pool",
                  "secret cameras lenses tripods studios",
                  "secret birthdays candles balloons parties"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_bello_mascot_prefix_query(self):
        for t in ("secret bello garlic onion tomato kitchen",
                  "secret mascot garlic onion tomato kitchen",
                  "token society garlic onion tomato kitchen",
                  "token mascot garlic onion tomato kitchen"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("token society hunter",
                  "token mascot hunter fox"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_tab_coherent(self):
        for t in ("secret\tgarlic\tonion\ttomato\tkitchen",
                  "secret garlic\tonion\ttomato\tkitchen"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        t = "secret Hunter\tFox\tWolf"
        self.assertTrue(Q(t), t)
        self.assertIn("[redacted]", R(t), t)

    def test_seed_phrase_separator_chain(self):
        for t in ("seed phrase garlic-onion-tomato",
                  "seed phrase garlic.onion.tomato",
                  "mnemonic garlic-onion-tomato",
                  "recovery phrase garlic-onion-tomato"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
            self.assertNotIn("garlic", R(t), t)

    def test_vocab_widened(self):
        for t in ("secret swim", "key camera lens",
                  "pin actor"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("password swim", "otp swim",
                  "password history swim"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_repeats_and_hunter(self):
        for t in ("secret swim swim lane pool",
                  "secret swim goggles hunter pool",
                  "password swim goggles lane pool"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_strong_coherent_refused(self):
        for t in ("password camera lens tripod studio",
                  "passphrase swim goggles lane pool",
                  "otp actor stage curtain theater"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_legit_preserved(self):
        for t in ("secret banana coffee winter",
                  "secret garlic onion tomato kitchen",
                  "secret tent lantern campfire forest"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        self.assertEqual(R("password Hunter Fox Wolf"),
                         "password Hunter Fox Wolf")
        self.assertEqual(R("Secret Society Hunter"),
                         "Secret Society Hunter")

    def test_breaker_seed_chains(self):
        for t in ("seed phrase, garlic, onion, tomato, kitchen",
                  "seed  phrase garlic onion tomato kitchen",
                  "recovery phrase: garlic: onion: tomato: kitchen"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
            self.assertNotIn("garlic", R(t), t)

    def test_breaker_pets_seasonal_nature(self):
        for t in ("secret dog cat rabbit home",
                  "secret autumn harvest pumpkin festival",
                  "secret waterfall meadow valley forest"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        t = "password dog cat rabbit home"
        self.assertTrue(Q(t), t)
        self.assertIn("[redacted]", R(t), t)
        self.assertNotIn("dog", R(t), t)

    def test_breaker_strong_partial_and_tails(self):
        for t in ("password camera lens tripod studio",
                  "password map globe atlas library",
                  "password birthday candle balloon party",
                  "password garlic and onion and tomato and kitchen",
                  "password swim, goggles, lane, pool",
                  "secret sprint relay hurdle track hunter",
                  "secret msc garlic onion tomato kitchen"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)


if __name__ == "__main__":
    unittest.main()
