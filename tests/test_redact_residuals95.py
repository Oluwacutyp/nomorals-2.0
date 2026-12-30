import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    _redact_secret_text as R,
    _secret_query as Q,
)

VERBS = ('fogs', 'fondles', 'fools', 'forces', 'fords', 'foregoes', 'foresees', 'foreshadows', 'forestalls', 'foretells', 'forgets', 'forgives', 'forgoes', 'formalizes')
PREDS = ('eboniteish', 'ecdemiteish', 'eckermanniteish', 'edeniteish', 'edgarbaileyiteish', 'edingtoniteish', 'edoyleriteish', 'edwardsiteish', 'effenbergeriteish', 'efremoviteish', 'eggletoniteish', 'eglestoniteish')
S = ("mango mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow well-known papaya-kiwi banana-walnut "
     "chestnut-hazel juniper-rowan alder-birch "
     "cedar-elm fig-ash oak-pine spruce-fir maple-ash "
     "willow-birch rowan-ash cedar-ash willow-ash cedar-birch willow-cedar willow-mango mango-willow birch-willow willow-ash mango-willow mango-willow mango-willow mango-willow")


class Residuals95(unittest.TestCase):
    def test_verb_ring_widened(self):
        for w in VERBS:
            for pre in ("secret", "s3cret"):
                t = f"{pre} society {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        for t in ("password society fogs today",
                  "secret society fogs jr",
                  "secret society fogs fogs",
                  "secret society fogs fogs",
                  "secret society fogs and fogs"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_predicate_ring_widened(self):
        for w in PREDS:
            for pre in ("secret", "s3cret"):
                t = f"{pre} society is {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        for t in ("password society is eboniteish today",
                  "secret society is very eboniteish",
                  "secret society is eboniteish eboniteish",
                  "secret society is eboniteish jr",
                  "secret society is eboniteish eboniteish"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_seventyone_word_pre_frame(self):
        for t in ("birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch willow hazel poplar cedar aspen birch zebra mango papaya kiwi banana "
                  "qux walnut chestnut hazel juniper "
                  "rowan alder cedar elm fig oak ash pine birch spruce willow maple aspen rowan willow birch cedar aspen birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch secret society is ready",
                  "birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch willow hazel poplar cedar aspen well-known zebra mango papaya kiwi "
                  "banana qux walnut chestnut hazel "
                  "juniper rowan alder cedar elm fig oak ash pine birch spruce willow maple aspen willow birch cedar aspen birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch secret society is ready",
                  "birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch willow hazel poplar cedar aspen birch zebra mango papaya kiwi banana "
                  "qux walnut chestnut hazel juniper "
                  "rowan alder cedar elm fig oak ash pine birch spruce willow maple aspen rowan willow birch cedar aspen birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch secret society fogs today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("hunter willow hazel poplar cedar aspen zebra mango papaya kiwi banana "
                  "qux walnut chestnut hazel juniper "
                  "rowan alder cedar elm fig oak ash pine birch spruce willow maple aspen rowan willow birch cedar aspen birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch secret society is ready",
                  "willow hazel poplar cedar aspen birch zebra mango papaya kiwi banana "
                  "qux walnut chestnut hazel juniper "
                  "rowan alder cedar elm fig oak ash pine birch spruce willow maple aspen rowan willow birch cedar aspen birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch secret society is tired"):
            self.assertTrue(Q(t), t)

    def test_sixtynine_piece_post(self):
        for t in (f"secret society is ready, {S}",
                  f"secret society is ready ({S})",
                  f"secret society fogs today, {S}",
                  f"zebra secret society is ready ({S})"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("secret society is ready mango papaya kiwi",
                  "secret society is ready, mango papaya "
                  "kiwi walnut",
                  "secret society is ready, mango mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow hunter-well "
                  "papaya-kiwi banana-walnut "
                  "chestnut-hazel juniper-rowan alder-birch "
                  "cedar-elm fig-ash oak-pine spruce-fir maple-ash "
                  "willow-birch rowan-ash cedar-ash willow-ash cedar-birch willow-cedar willow-mango mango-willow birch-willow willow-ash mango-willow mango-willow",
                  "secret society is ready, mango mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow fogs-well "
                  "papaya-kiwi banana-walnut "
                  "chestnut-hazel juniper-rowan alder-birch "
                  "cedar-elm fig-ash oak-pine spruce-fir maple-ash "
                  "willow-birch rowan-ash cedar-ash willow-ash cedar-birch willow-cedar willow-mango mango-willow birch-willow willow-ash mango-willow mango-willow",
                  f"secret society is tired, {S}"):
            self.assertTrue(Q(t), t)

    def test_framed_new_vocab(self):
        for t in ("zebra mango secret society is "
                  "eboniteish papaya",
                  "secret society is eboniteish today, "
                  "mango papaya",
                  "zebra mango papaya secret society "
                  "fogs today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_strong_twins_refuse(self):
        for t in ("otp society fogs today",
                  "passcode society is eboniteish today",
                  "credential society fogs today",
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

    def test_breaker95_seed(self):
        for t in (f"secret society is ready, {S} oak",
                  f"secret society fogs now, tired-fox {S}",
                  f"secret society is ready, {S}-",
                  f"secret society is ready ({S}",
                  "secret society fogs and",
                  "secret society fog now"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in (f"secret society farmers market now, {S}",
                  "secret society meeting and today",
                  "53cret society is eboniteish today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_breaker95_incorporated(self):
        for t in (f"secret society fogs now, {S}",
                  f"secret society is eboniteish now, {S}",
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
                  f"secret society fogs and bends, {S}",
                  f"pa55word society is ready, {S}",
                  f"pa55word society book club now ({S})"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in (f"p@ssw0rd society farmers market now, {S}",
                  f"p@ssw0rd society movie night now, {S}",
                  f"p@ssw0rd society fogs now, {S}",
                  f"p@ssw0rd society is eboniteish now, {S}",
                  "p@ssw0rd society farmers market now, "
                  "mango papaya",
                  "p@ssw0rd society farmers market now",
                  "p@ssw0rd society is ready now",
                  f"secret society meeting and welcomes, {S}",
                  f"secret society farmers market fogs, {S}",
                  f"secret society is ready eboniteish ({S})",
                  "hazel poplar cedar aspen birch zebra mango papaya kiwi banana "
                  "qux walnut chestnut hazel juniper "
                  "rowan alder cedar elm fig oak ash pine birch spruce willow maple aspen rowan willow birch cedar aspen birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch secret society is ready very",
                  f"secret society meetings and now, {S}",
                  f"secret society farmer market now, {S}",
                  f"secret society welcomes ready, {S}"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_breaker95_plain_and_leaks(self):
        for t in ("secret society meeting and welcomes",
                  "secret society is ready merry",
                  "secret society is ready eboniteish",
                  "secret society farmers market fogs",
                  "birch zebra secret society is "
                  "ready eboniteish"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in (f"secret society is ready {S}",
                  f"secret society is ready; {S}",
                  f"secret society is ready: {S}",
                  f"secret society fogs today {S}",
                  f"secret society is eboniteish today {S}",
                  f"password society is ready {S}",
                  f"secret society fox jr, {S}",
                  f"secret society is ready, ({S})",
                  f"secret society fogs today, ({S})",
                  f"secret society is eboniteish today, ({S})",
                  f"secret society is ready, {S} ({S})",
                  f"secret society is ready ({S}) ({S})",
                  f"secret society tired jr, {S}",
                  f"secret society ready jr, {S}",
                  f"secret society fox jr, {S}"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in ("fogs-cedar zebra mango papaya "
                  "kiwi banana qux walnut chestnut "
                  "hazel juniper rowan secret "
                  "society is ready",
                  "eboniteish-cedar zebra mango papaya "
                  "kiwi banana qux walnut chestnut "
                  "hazel juniper rowan secret "
                  "society is ready"):
            self.assertTrue(Q(t), t)

    def test_leak95_guard(self):
        pre76 = " ".join(["birch"] * 76)
        self.assertFalse(Q(f"{pre76} s3cret society is ready"))
        self.assertTrue(Q(f"birch {pre76} s3cret society is ready"))
        self.assertTrue(Q(f"{' '.join(['birch'] * 80)} 53cret society is ready"))
        self.assertFalse(Q(f"{pre76} password society is ready"))
        self.assertTrue(Q(f"birch {pre76} password society is ready"))
        for t in ("fabricates-well secret society is ready",
                  "dropmaniteish-well " + " ".join(["birch"] * 10)
                  + " secret society is ready",
                  "fixates-well birch secret society is ready",
                  "birch dumortieriteish-well secret society is ready"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in (f"birch {pre76} s3cret society is ready",
                  f"{' '.join(['birch'] * 80)} 53cret society is ready",
                  f"birch {pre76} password society is ready"):
            self.assertIn("[redacted]", R(t), t)
        self.assertEqual(R(f"{pre76} s3cret society is ready"),
                         f"{pre76} s3cret society is ready")


if __name__ == "__main__":
    unittest.main()
