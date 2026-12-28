import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    _redact_secret_text as R,
    _secret_query as Q,
)


class Residuals13(unittest.TestCase):
    def test_coherent_outdoors_garden(self):
        for t in ("secret tent lantern campfire forest",
                  "secret hydrangea peony iris garden",
                  "secret roses tulips daisies garden"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_coherent_art_baking(self):
        for t in ("secret canvas easel palette studio",
                  "secret flour sugar butter kitchen"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_coherent_games_fishing(self):
        for t in ("secret pawn knight bishop board",
                  "secret rod reel bait lake"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_coherent_wellness_cycling(self):
        for t in ("secret mat stretch breathing studio",
                  "secret pedal wheel saddle road",
                  "secret bicycle helmet pedal road",
                  "secret yoga mat stretch studio"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_plural_and_society(self):
        for t in ("secret tents lanterns campfires forests",
                  "secret tent and lantern and hammock forest",
                  "secret society tent lantern forest",
                  "secret chess pawn knight boards",
                  "secret hydrangeas peonies irises gardens"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_vocab_widened(self):
        for t in ("secret tent", "key iris violet",
                  "pin tent"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("password tent", "otp tent",
                  "password history tent"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_repeats_and_hunter(self):
        for t in ("secret tent tent campfire forest",
                  "secret tent lantern hunter forest",
                  "password tent lantern campfire forest"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_comma_semicolon_single(self):
        for t in ("password,garlic", "password;garlic",
                  "password, garlic onion",
                  "passphrase;tent lantern",
                  "secret,banana coffee winter",
                  "secret,tent lantern campfire forest"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        self.assertNotIn("garlic", R("password,garlic"))
        for t in ("secret,garlic", "secret,garlic onion"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_breaker_and_comma_separator(self):
        for t in ("secret banana and coffee and winter "
                  "and summer and autumn and spring",
                  "secret garlic onion tomato and potato",
                  "password history garlic and onion "
                  "and tomato",
                  "secret, hunter fox wolf",
                  "secret;tent lantern",
                  "secret banana, and coffee winter",
                  "secret garlic onion-tomato kitchen",
                  "secret garlic/onion tomato kitchen",
                  "secret garlic: onion: tomato: kitchen",
                  "secret garlic and and onion tomato "
                  "kitchen"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        self.assertEqual(
            R("secret banana, and coffee"),
            "secret banana, and coffee")

    def test_breaker_strong_query(self):
        for t in ("password history banana coffee winter",
                  "session id hunter fox wolf",
                  "recovery phrase hunter fox wolf",
                  "secret and garlic onion tomato kitchen",
                  "secret banana coffee winter clan",
                  "secret garlic onion tomato roasting"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_breaker_widen(self):
        for t in ("secret seeds soil compost garden",
                  "secret trout salmon bass lake",
                  "secret tent campfire lantern campsite",
                  "secret flour yeast dough oven",
                  "secret oboe bassoon harp concert",
                  "secret robin sparrow finch garden",
                  "secret whale dolphin shark ocean",
                  "secret drill saw level toolbox",
                  "secret jeans sneakers tshirt store",
                  "secret moon star sun observatory",
                  "secret rain snow wind storm",
                  "secret rice beans corn kitchen"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_legit_preserved(self):
        for t in ("secret banana coffee winter",
                  "secret garlic onion tomato kitchen",
                  "secret roasting"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        self.assertEqual(R("password Hunter Fox Wolf"),
                         "password Hunter Fox Wolf")
        self.assertEqual(R("Secret Society Hunter"),
                         "Secret Society Hunter")


if __name__ == "__main__":
    unittest.main()
