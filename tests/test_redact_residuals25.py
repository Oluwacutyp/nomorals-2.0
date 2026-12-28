import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    _redact_secret_text as R,
    _secret_query as Q,
)


class Residuals25(unittest.TestCase):
    def test_arbitrary_frame_legit(self):
        for t in ("zebra secret society is "
                  "ready mango",
                  "purple secret society book "
                  "club orange",
                  "zebra secret society is ready",
                  "secret society is ready mango",
                  "zebra password society is "
                  "ready mango",
                  "zebra s3cret society is "
                  "ready mango",
                  "zebra secret society surfs "
                  "mango",
                  "good evening secret society "
                  "is ready good night",
                  "hello there secret society "
                  "is ready world"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_arbitrary_frame_chosen_refuses(self):
        for t in ("hunter secret society is "
                  "ready fox",
                  "xx secret society is ready yy",
                  "alpha beta secret society "
                  "book club gamma delta",
                  "zebra secret society is "
                  "tired mango",
                  "zebra secret society hunter "
                  "jr mango",
                  "zebra password society is "
                  "serene mango",
                  "zebra password society surfs "
                  "today mango"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_verb_ring_widened(self):
        for w in ("surfs", "skis", "wrestles",
                  "meditates", "explores",
                  "sews", "quilts", "weaves",
                  "spins", "dyes", "carves",
                  "sculpts", "prints", "binds",
                  "folds", "travels", "builds"):
            for pre in ("secret", "s3cret"):
                t = f"{pre} society {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        for t in ("secret society skis",
                  "secret society wrestles and "
                  "meditates",
                  "note secret society surfs "
                  "today thanks"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("password society surfs "
                  "today",
                  "secret society surfs jr",
                  "secret society surfs and "
                  "surfs"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_predicate_ring_widened(self):
        for w in ("calm", "proud", "kind",
                  "brave", "gentle", "patient",
                  "honest", "loyal", "humble",
                  "witty", "clever", "curious",
                  "playful", "content",
                  "relaxed", "confident",
                  "focused", "determined",
                  "optimistic", "generous",
                  "thoughtful"):
            for pre in ("secret", "s3cret"):
                t = f"{pre} society is {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        for t in ("password society is kind "
                  "today",
                  "secret society is kind ready",
                  "secret society is kind jr"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_phrase_ring_widened(self):
        for t in ("secret society movie night",
                  "secret society game night",
                  "secret society poetry night",
                  "secret society quiz night",
                  "s3cret society movie night "
                  "today",
                  "note secret society movie "
                  "night thanks"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("password society movie "
                  "night",
                  "note password society movie "
                  "night thanks",
                  "secret society movie night "
                  "jr"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_breaker_incorporated(self):
        for t in ("zebra p@ssword society "
                  "surfs today mango",
                  "zebra 0tp society is ready "
                  "mango",
                  "zebra credentia1 society "
                  "movie night mango",
                  "zebra s3cret society hunter "
                  "fox mango",
                  "password society was kind",
                  "pa55word society is kind "
                  "today",
                  "secret society is ready "
                  "surfs",
                  "secret society surfs iii",
                  "secret society is ready "
                  "secrets",
                  "secret society is ready "
                  "sixty",
                  "secret society is kind kind",
                  "secret society is kind "
                  "tomorrow jr",
                  "secret society surfs skis",
                  "secret society is very kind",
                  "secret society is ready "
                  "ready",
                  "secret society movie night "
                  "night"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in ("secret society is kind "
                  "mango",
                  "zebra secret society meeting "
                  "today mango",
                  "secret society surfs and "
                  "skis mango",
                  "secret society m0vie night",
                  "secret society opens-at "
                  "nine"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_plain_tradeoff_kept(self):
        for t in ("secret society hunter jr",
                  "secret society is tired",
                  "secret banana coffee winter"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)


if __name__ == "__main__":
    unittest.main()
