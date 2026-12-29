import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    _redact_secret_text as R,
    _secret_query as Q,
)

VERBS = ("crows", "gobbles", "growls", "snarls",
         "meows", "tweets", "trumpets", "drones",
         "bangs", "pops", "cracks", "snaps",
         "burps", "weeps")
PREDS = ("foresty", "jungleish", "desertish",
         "tundraish", "prairieish", "savannaish",
         "steppeish", "alpineish", "coastalish",
         "islandish", "riverish", "lakeish")
S = ("well-known papaya-kiwi banana-walnut "
     "chestnut-hazel juniper-rowan alder-birch "
     "cedar-elm fig-ash oak-pine")


class Residuals44(unittest.TestCase):
    def test_verb_ring_widened(self):
        for w in VERBS:
            for pre in ("secret", "s3cret"):
                t = f"{pre} society {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        for t in ("password society crows today",
                  "secret society crows jr",
                  "secret society crows neighs",
                  "secret society neighs crows",
                  "secret society crows and crows"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_predicate_ring_widened(self):
        for w in PREDS:
            for pre in ("secret", "s3cret"):
                t = f"{pre} society is {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        for t in ("password society is foresty today",
                  "secret society is very foresty",
                  "secret society is foresty foresty",
                  "secret society is foresty jr",
                  "secret society is meadowy foresty"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_twenty_word_pre_frame(self):
        for t in ("birch zebra mango papaya kiwi banana "
                  "qux walnut chestnut hazel juniper "
                  "rowan alder cedar elm fig oak ash pine birch secret society is ready",
                  "well-known zebra mango papaya kiwi "
                  "banana qux walnut chestnut hazel "
                  "juniper rowan alder cedar elm fig oak ash pine secret society is ready",
                  "birch zebra mango papaya kiwi banana "
                  "qux walnut chestnut hazel juniper "
                  "rowan alder cedar elm fig oak ash pine birch secret society crows today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("hunter zebra mango papaya kiwi banana "
                  "qux walnut chestnut hazel juniper "
                  "rowan alder cedar elm fig oak ash pine birch secret society is ready",
                  "birch zebra mango papaya kiwi banana "
                  "qux walnut chestnut hazel juniper "
                  "rowan alder cedar elm fig oak ash pine birch secret society is tired"):
            self.assertTrue(Q(t), t)

    def test_eighteen_piece_post(self):
        for t in (f"secret society is ready, {S}",
                  f"secret society is ready ({S})",
                  f"secret society crows today, {S}",
                  f"zebra secret society is ready ({S})"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("secret society is ready mango papaya kiwi",
                  "secret society is ready, mango papaya "
                  "kiwi walnut",
                  "secret society is ready, hunter-fox "
                  "well-known papaya-kiwi banana-walnut "
                  "chestnut-hazel juniper-rowan alder-birch "
                  "cedar-elm fig-ash",
                  "secret society is ready, crows-fox "
                  "well-known papaya-kiwi banana-walnut "
                  "chestnut-hazel juniper-rowan alder-birch "
                  "cedar-elm fig-ash",
                  f"secret society is tired, {S}"):
            self.assertTrue(Q(t), t)

    def test_framed_new_vocab(self):
        for t in ("zebra mango secret society is "
                  "foresty papaya",
                  "secret society is foresty today, "
                  "mango papaya",
                  "zebra mango papaya secret society "
                  "crows today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_strong_twins_refuse(self):
        for t in ("otp society crows today",
                  "passcode society is foresty today",
                  "credential society crows today",
                  f"(zebra) 0tp society is ready, {S}"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_plain_tradeoff_kept(self):
        for t in ("secret society hunter jr",
                  "secret society is tired",
                  "secret banana coffee winter",
                  "secret society is ready merry"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_breaker44_seed(self):
        for t in (f"secret society is ready, {S} oak",
                  "secret society crows now, tired-fox "
                  "well-known papaya-kiwi banana-walnut "
                  "chestnut-hazel juniper-rowan alder-birch "
                  "cedar-elm fig-ash",
                  f"secret society is ready, {S}-",
                  f"secret society is ready ({S}",
                  "secret society crows and",
                  "secret society crow now"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in (f"secret society farmers market now, {S}",
                  "secret society meeting and today",
                  "53cret society is foresty today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_breaker44_incorporated(self):
        for t in (f"secret society crows now, {S}",
                  f"secret society is foresty now, {S}",
                  f"secret society is ready now, {S}",
                  f"secret society welcomes now, {S}",
                  "secret society meeting and now",
                  "secret society meeting and welcomes",
                  "secret society meeting and hosts",
                  "secret society meeting and jr",
                  f"secret society meeting and now, {S}",
                  "secret society meeting and now, "
                  "mango papaya",
                  f"p@ssw0rd society is ready now, {S}",
                  f"p@ssw0rd society book club now, {S}",
                  f"password society is ready, {S}",
                  f"password society is ready now ({S})",
                  f"password society book club, {S}",
                  f"password society book club now, {S}",
                  f"secret society crows and bends, {S}",
                  f"pa55word society is ready, {S}",
                  f"pa55word society book club now ({S})"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in (f"p@ssw0rd society farmers market now, {S}",
                  f"p@ssw0rd society movie night now, {S}",
                  f"p@ssw0rd society crows now, {S}",
                  f"p@ssw0rd society is foresty now, {S}",
                  "p@ssw0rd society farmers market now, "
                  "mango papaya",
                  "p@ssw0rd society farmers market now",
                  "p@ssw0rd society is ready now",
                  f"secret society meeting and welcomes, {S}",
                  f"secret society farmers market crows, {S}",
                  f"secret society is ready foresty ({S})",
                  "birch zebra mango papaya kiwi banana "
                  "qux walnut chestnut hazel juniper "
                  "rowan alder cedar elm fig oak ash pine birch secret society is ready very",
                  f"secret society meetings and now, {S}",
                  f"secret society farmer market now, {S}",
                  f"secret society welcomes ready, {S}"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_breaker44_plain_and_leaks(self):
        for t in ("secret society meeting and welcomes",
                  "secret society is ready merry",
                  "secret society is ready foresty",
                  "secret society farmers market crows",
                  "birch zebra secret society is "
                  "ready foresty"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in (f"secret society is ready {S}",
                  f"secret society is ready; {S}",
                  f"secret society is ready: {S}",
                  f"secret society crows today {S}",
                  f"secret society is foresty today {S}",
                  f"password society is ready {S}",
                  f"secret society fox jr, {S}",
                  f"secret society is ready, ({S})",
                  f"secret society crows today, ({S})",
                  f"secret society is foresty today, ({S})",
                  f"secret society is ready, {S} ({S})",
                  f"secret society is ready ({S}) ({S})",
                  f"secret society tired jr, {S}",
                  f"secret society ready jr, {S}",
                  "secret society is ready, (zebra "
                  "well-known papaya-kiwi banana-walnut "
                  "chestnut-hazel juniper-rowan alder-birch "
                  "cedar-elm fig-ash)"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in ("crows-cedar zebra mango papaya "
                  "kiwi banana qux walnut chestnut "
                  "hazel juniper rowan secret "
                  "society is ready",
                  "foresty-cedar zebra mango papaya "
                  "kiwi banana qux walnut chestnut "
                  "hazel juniper rowan secret "
                  "society is ready"):
            self.assertTrue(Q(t), t)


if __name__ == "__main__":
    unittest.main()
