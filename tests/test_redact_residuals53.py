import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    _redact_secret_text as R,
    _secret_query as Q,
)

VERBS = ("fulgurates", "sinuates", "crisscrosses",
         "leapfrogs", "seesaws", "pulsates",
         "palpitates", "phosphoresces",
         "iridesces", "opalesces", "effulges",
         "refulges", "incandesces", "luminesces")
PREDS = ("craterish", "calderaish", "cirqueish",
         "moraineish", "drumlinish", "eskerish",
         "kameish", "lochish", "firthish",
         "straitish", "channelish", "hummockish")
S = ("mango well-known papaya-kiwi banana-walnut "
     "chestnut-hazel juniper-rowan alder-birch "
     "cedar-elm fig-ash oak-pine spruce-fir maple-ash "
     "willow-birch rowan-ash")


class Residuals53(unittest.TestCase):
    def test_verb_ring_widened(self):
        for w in VERBS:
            for pre in ("secret", "s3cret"):
                t = f"{pre} society {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        for t in ("password society fulgurates today",
                  "secret society fulgurates jr",
                  "secret society fulgurates fulgurates",
                  "secret society fulgurates fulgurates",
                  "secret society fulgurates and fulgurates"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_predicate_ring_widened(self):
        for w in PREDS:
            for pre in ("secret", "s3cret"):
                t = f"{pre} society is {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        for t in ("password society is craterish today",
                  "secret society is very craterish",
                  "secret society is craterish craterish",
                  "secret society is craterish jr",
                  "secret society is craterish craterish"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_twentynine_word_pre_frame(self):
        for t in ("poplar cedar aspen birch zebra mango papaya kiwi banana "
                  "qux walnut chestnut hazel juniper "
                  "rowan alder cedar elm fig oak ash pine birch spruce willow maple aspen rowan willow secret society is ready",
                  "poplar cedar aspen well-known zebra mango papaya kiwi "
                  "banana qux walnut chestnut hazel "
                  "juniper rowan alder cedar elm fig oak ash pine birch spruce willow maple aspen willow secret society is ready",
                  "poplar cedar aspen birch zebra mango papaya kiwi banana "
                  "qux walnut chestnut hazel juniper "
                  "rowan alder cedar elm fig oak ash pine birch spruce willow maple aspen rowan willow secret society fulgurates today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("hunter poplar cedar aspen zebra mango papaya kiwi banana "
                  "qux walnut chestnut hazel juniper "
                  "rowan alder cedar elm fig oak ash pine birch spruce willow maple aspen rowan willow secret society is ready",
                  "poplar cedar aspen birch zebra mango papaya kiwi banana "
                  "qux walnut chestnut hazel juniper "
                  "rowan alder cedar elm fig oak ash pine birch spruce willow maple aspen rowan willow secret society is tired"):
            self.assertTrue(Q(t), t)

    def test_twentyseven_piece_post(self):
        for t in (f"secret society is ready, {S}",
                  f"secret society is ready ({S})",
                  f"secret society fulgurates today, {S}",
                  f"zebra secret society is ready ({S})"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("secret society is ready mango papaya kiwi",
                  "secret society is ready, mango papaya "
                  "kiwi walnut",
                  "secret society is ready, mango well-known hunter-well "
                  "papaya-kiwi banana-walnut "
                  "chestnut-hazel juniper-rowan alder-birch "
                  "cedar-elm fig-ash oak-pine spruce-fir maple-ash "
                  "willow-birch",
                  "secret society is ready, mango well-known fulgurates-well "
                  "papaya-kiwi banana-walnut "
                  "chestnut-hazel juniper-rowan alder-birch "
                  "cedar-elm fig-ash oak-pine spruce-fir maple-ash "
                  "willow-birch",
                  f"secret society is tired, {S}"):
            self.assertTrue(Q(t), t)

    def test_framed_new_vocab(self):
        for t in ("zebra mango secret society is "
                  "craterish papaya",
                  "secret society is craterish today, "
                  "mango papaya",
                  "zebra mango papaya secret society "
                  "fulgurates today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_strong_twins_refuse(self):
        for t in ("otp society fulgurates today",
                  "passcode society is craterish today",
                  "credential society fulgurates today",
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

    def test_breaker53_seed(self):
        for t in (f"secret society is ready, {S} oak",
                  "secret society fulgurates now, tired-fox "
                  "mango well-known papaya-kiwi banana-walnut "
                  "chestnut-hazel juniper-rowan alder-birch "
                  "cedar-elm fig-ash oak-pine spruce-fir maple-ash",
                  f"secret society is ready, {S}-",
                  f"secret society is ready ({S}",
                  "secret society fulgurates and",
                  "secret society fulgurate now"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in (f"secret society farmers market now, {S}",
                  "secret society meeting and today",
                  "53cret society is craterish today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_breaker53_incorporated(self):
        for t in (f"secret society fulgurates now, {S}",
                  f"secret society is craterish now, {S}",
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
                  f"secret society fulgurates and bends, {S}",
                  f"pa55word society is ready, {S}",
                  f"pa55word society book club now ({S})"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in (f"p@ssw0rd society farmers market now, {S}",
                  f"p@ssw0rd society movie night now, {S}",
                  f"p@ssw0rd society fulgurates now, {S}",
                  f"p@ssw0rd society is craterish now, {S}",
                  "p@ssw0rd society farmers market now, "
                  "mango papaya",
                  "p@ssw0rd society farmers market now",
                  "p@ssw0rd society is ready now",
                  f"secret society meeting and welcomes, {S}",
                  f"secret society farmers market fulgurates, {S}",
                  f"secret society is ready craterish ({S})",
                  "poplar cedar aspen birch zebra mango papaya kiwi banana "
                  "qux walnut chestnut hazel juniper "
                  "rowan alder cedar elm fig oak ash pine birch spruce willow maple aspen rowan willow secret society is ready very",
                  f"secret society meetings and now, {S}",
                  f"secret society farmer market now, {S}",
                  f"secret society welcomes ready, {S}"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_breaker53_plain_and_leaks(self):
        for t in ("secret society meeting and welcomes",
                  "secret society is ready merry",
                  "secret society is ready craterish",
                  "secret society farmers market fulgurates",
                  "birch zebra secret society is "
                  "ready craterish"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in (f"secret society is ready {S}",
                  f"secret society is ready; {S}",
                  f"secret society is ready: {S}",
                  f"secret society fulgurates today {S}",
                  f"secret society is craterish today {S}",
                  f"password society is ready {S}",
                  f"secret society fox jr, {S}",
                  f"secret society is ready, ({S})",
                  f"secret society fulgurates today, ({S})",
                  f"secret society is craterish today, ({S})",
                  f"secret society is ready, {S} ({S})",
                  f"secret society is ready ({S}) ({S})",
                  f"secret society tired jr, {S}",
                  f"secret society ready jr, {S}",
                  f"secret society fox jr, {S}"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in ("fulgurates-cedar zebra mango papaya "
                  "kiwi banana qux walnut chestnut "
                  "hazel juniper rowan secret "
                  "society is ready",
                  "craterish-cedar zebra mango papaya "
                  "kiwi banana qux walnut chestnut "
                  "hazel juniper rowan secret "
                  "society is ready"):
            self.assertTrue(Q(t), t)


if __name__ == "__main__":
    unittest.main()
