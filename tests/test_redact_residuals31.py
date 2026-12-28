import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    _redact_secret_text as R,
    _secret_query as Q,
)

VERBS = ("gambols", "capers", "romps", "frisks",
         "pirouettes", "somersaults", "cartwheels",
         "moonwalks", "sashays", "struts", "ambles",
         "meanders", "saunters", "promenades")
PREDS = ("fulgent", "lucent", "lambent", "refulgent",
         "nitid", "splendent", "glimmering",
         "coruscant", "fulgid", "auroral", "stellar",
         "scintillant")


class Residuals31(unittest.TestCase):
    def test_verb_ring_widened(self):
        for w in VERBS:
            for pre in ("secret", "s3cret"):
                t = f"{pre} society {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        for t in ("password society gambols today",
                  "secret society gambols jr",
                  "secret society gambols capers",
                  "secret society prances gambols",
                  "secret society gambols and gambols"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_predicate_ring_widened(self):
        for w in PREDS:
            for pre in ("secret", "s3cret"):
                t = f"{pre} society is {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        for t in ("password society is fulgent today",
                  "secret society is very fulgent",
                  "secret society is fulgent fulgent",
                  "secret society is fulgent jr",
                  "secret society is luminous fulgent"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_seven_word_pre_frame(self):
        for t in ("zebra mango papaya kiwi banana qux "
                  "walnut secret society is ready",
                  "well-known zebra mango papaya kiwi "
                  "banana secret society is ready",
                  "zebra mango papaya kiwi banana qux "
                  "walnut secret society gambols today",
                  "zebra mango papaya kiwi banana qux "
                  "walnut password society is ready"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("hunter mango papaya kiwi banana qux "
                  "walnut secret society is ready",
                  "zebra mango papaya kiwi banana qux "
                  "walnut secret society is tired"):
            self.assertTrue(Q(t), t)

    def test_five_piece_post(self):
        for t in ("secret society is ready, well-known "
                  "mango-qux papaya",
                  "secret society is ready (well-known "
                  "mango-qux papaya)",
                  "secret society is ready, well-known "
                  "papaya mango-qux",
                  "secret society is ready (mango "
                  "well-known papaya-qux)",
                  "secret society gambols today, "
                  "well-known mango-qux papaya",
                  "zebra secret society is ready "
                  "(well-known mango-qux papaya)"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("secret society is ready mango papaya "
                  "kiwi",
                  "secret society is ready, mango papaya "
                  "kiwi walnut chestnut",
                  "secret society is ready, hunter-known "
                  "mango-qux papaya",
                  "secret society is ready, gambols-known "
                  "mango-qux papaya",
                  "secret society is tired, well-known "
                  "mango-qux papaya"):
            self.assertTrue(Q(t), t)

    def test_framed_new_vocab(self):
        for t in ("zebra mango secret society is fulgent "
                  "papaya",
                  "zebra mango papaya kiwi banana qux "
                  "walnut s3cret society is lucent",
                  "secret society is fulgent today, mango "
                  "papaya",
                  "zebra mango papaya secret society "
                  "gambols today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_strong_twins_refuse(self):
        for t in ("otp society gambols today",
                  "passcode society is fulgent today",
                  "credential society gambols today",
                  "(zebra) 0tp society is ready, "
                  "well-known mango-qux papaya"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_plain_tradeoff_kept(self):
        for t in ("secret society hunter jr",
                  "secret society is tired",
                  "secret banana coffee winter",
                  "secret society is ready merry"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_breaker31_seed(self):
        for t in ("secret society gambols today today",
                  "secret society is fulgent today "
                  "gambols",
                  "secret society is ready, "
                  "welcomes-known mango-qux papaya",
                  "secret society is ready, well-known "
                  "mango-qux papaya walnut",
                  "secret society gambols and",
                  "secret society is ready, today-known "
                  "mango-qux papaya",
                  "secret society gambols today "
                  "(ready-known mango-qux papaya)",
                  "secret society is ready (well-known "
                  "mango-qux now)",
                  "secret society is ready (well-known "
                  "mango-qux papaya",
                  "secret society gambols today,, "
                  "well-known mango-qux papaya",
                  "secret society is ready, well--known "
                  "mango-qux papaya",
                  "secret society gambols today and",
                  "secret society gambols meeting",
                  "secret society meeting today today",
                  "p@ssword society opens today",
                  "07p society opens today"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in ("53cret society is fulgent today",
                  "secr37 society gambols today",
                  "secret society welcomes now, "
                  "well-known mango-qux papaya",
                  "secret society hosts now (well-known "
                  "mango-qux papaya)",
                  "secret society is ready now, mango "
                  "papaya",
                  "secret society is ready now gambols"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)


if __name__ == "__main__":
    unittest.main()
