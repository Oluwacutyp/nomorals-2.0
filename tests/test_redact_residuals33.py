import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    _redact_secret_text as R,
    _secret_query as Q,
)

VERBS = ("zigzags", "parades", "strides", "limps",
         "hobbles", "shuffles", "stomps", "tiptoes",
         "creeps", "crawls", "sways", "curtsies",
         "trots", "waltzes")
PREDS = ("luminescent", "phosphoric",
         "noctilucent", "selenic", "heliacal",
         "crepuscular", "vespertine",
         "matutinal", "aurorean", "opaline",
         "pearly", "nacreous")


class Residuals33(unittest.TestCase):
    def test_verb_ring_widened(self):
        for w in VERBS:
            for pre in ("secret", "s3cret"):
                t = f"{pre} society {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        for t in ("password society zigzags today",
                  "secret society zigzags jr",
                  "secret society zigzags springs",
                  "secret society gambols zigzags",
                  "secret society zigzags and zigzags"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_predicate_ring_widened(self):
        for w in PREDS:
            for pre in ("secret", "s3cret"):
                t = f"{pre} society is {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        for t in ("password society is luminescent today",
                  "secret society is very luminescent",
                  "secret society is luminescent luminescent",
                  "secret society is luminescent jr",
                  "secret society is fulgent luminescent"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_nine_word_pre_frame(self):
        for t in ("zebra mango papaya kiwi banana qux "
                  "walnut chestnut hazel secret society "
                  "is ready",
                  "well-known zebra mango papaya kiwi "
                  "banana qux walnut secret society is ready",
                  "zebra mango papaya kiwi banana qux "
                  "walnut chestnut hazel secret society "
                  "zigzags today",
                  "zebra mango papaya kiwi banana qux "
                  "walnut chestnut hazel password society "
                  "is ready"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("hunter mango papaya kiwi banana qux "
                  "walnut chestnut hazel secret society "
                  "is ready",
                  "zebra mango papaya kiwi banana qux "
                  "walnut chestnut hazel secret society "
                  "is tired"):
            self.assertTrue(Q(t), t)

    def test_seven_piece_post(self):
        for t in ("secret society is ready, mango "
                  "well-known papaya-kiwi banana-qux",
                  "secret society is ready (mango "
                  "well-known papaya-kiwi banana-qux)",
                  "secret society zigzags today, mango "
                  "well-known papaya-kiwi banana-qux",
                  "zebra secret society is ready "
                  "(mango well-known papaya-kiwi "
                  "banana-qux)"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("secret society is ready mango papaya "
                  "kiwi",
                  "secret society is ready, mango papaya "
                  "kiwi walnut",
                  "secret society is ready, hunter "
                  "well-known papaya-kiwi banana-qux",
                  "secret society is ready, zigzags "
                  "well-known papaya-kiwi banana-qux",
                  "secret society is tired, mango "
                  "well-known papaya-kiwi banana-qux"):
            self.assertTrue(Q(t), t)

    def test_framed_new_vocab(self):
        for t in ("zebra mango secret society is "
                  "luminescent papaya",
                  "zebra mango papaya kiwi banana qux "
                  "walnut chestnut s3cret society is "
                  "shining",
                  "secret society is luminescent today, "
                  "mango papaya",
                  "zebra mango papaya secret society "
                  "zigzags today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_strong_twins_refuse(self):
        for t in ("otp society zigzags today",
                  "passcode society is luminescent today",
                  "credential society zigzags today",
                  "(zebra) 0tp society is ready, "
                  "well-known mango-qux papaya-kiwi"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_plain_tradeoff_kept(self):
        for t in ("secret society hunter jr",
                  "secret society is tired",
                  "secret banana coffee winter",
                  "secret society is ready merry"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_breaker33_seed(self):
        for t in ("secret society zigzags today today",
                  "secret society is luminescent today "
                  "zigzags",
                  "secret society is ready, "
                  "welcomes-known mango-qux "
                  "papaya-kiwi",
                  "secret society is ready, well-known "
                  "mango-qux papaya-kiwi walnut",
                  "secret society zigzags and",
                  "secret society is ready, today-known "
                  "mango-qux papaya-kiwi",
                  "secret society zigzags today "
                  "(ready-known mango-qux "
                  "papaya-kiwi)",
                  "secret society is ready (well-known "
                  "mango-qux now-kiwi)",
                  "secret society is ready (well-known "
                  "mango-qux papaya-kiwi",
                  "secret society zigzags today,, "
                  "well-known mango-qux papaya-kiwi",
                  "secret society is ready, well--known "
                  "mango-qux papaya-kiwi",
                  "secret society zigzags today and",
                  "secret society zigzags meeting",
                  "secret society meeting today today",
                  "p@ssword society opens today",
                  "07p society opens today",
                  "secret society is ready, well-known "
                  "mango-secret papaya-kiwi",
                  "secret society is ready (well-known "
                  "mango-qux papaya-kiwi))",
                  "secret society zigzags now, "
                  "hunter-known mango-qux papaya-kiwi",
                  "secret society zigzags and, "
                  "well-known mango-qux papaya-kiwi",
                  "secret society zigzags and zigzags, "
                  "well-known mango-qux papaya-kiwi",
                  "pa55w0rd society zigzags",
                  "passw0rd society welcome, "
                  "well-known mango-qux papaya-kiwi"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in ("53cret society is luminescent today",
                  "secr37 society zigzags today",
                  "secret society welcomes now, "
                  "well-known mango-qux papaya-kiwi",
                  "secret society hosts now (well-known "
                  "mango-qux papaya-kiwi)",
                  "secret society is ready now, mango "
                  "papaya",
                  "secret society is ready now zigzags",
                  "secret society farmers market now, "
                  "well-known mango-qux papaya-kiwi",
                  "p@ssw0rd society is ready, "
                  "well-known mango-qux papaya-kiwi"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_breaker33_incorporated(self):
        S = "mango well-known papaya-kiwi banana-qux"
        for t in (f"secret society zigzags now, "
                  f"tired well-known papaya-kiwi "
                  f"banana-qux",
                  f"secret society zigzags now ({S}) "
                  f"walnut-chestnut",
                  f"secret society is ready, {S}-",
                  "secret society zigzags and "
                  "welcomes now",
                  "secret society will meet and",
                  "secret society parades ready",
                  f"secret society is ready, mango "
                  f"tiger-known papaya-kiwi "
                  f"banana-qux",
                  f"secret society is ready, mango "
                  f"well-known s3cret-kiwi "
                  f"banana-qux",
                  "secret society parade now",
                  f"secret society is ready, ({S}"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in (f"secret society farmers market "
                  f"now, {S}",
                  f"secret society movie night "
                  f"now ({S})",
                  "secret society farmers market "
                  "now, mango papaya",
                  "secret society meeting and "
                  "today",
                  "secret society is ready now "
                  "luminescent"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)


if __name__ == "__main__":
    unittest.main()
