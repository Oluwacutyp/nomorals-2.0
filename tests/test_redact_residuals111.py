import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    _redact_secret_text as R,
    _secret_query as Q,
)

VERBS = ('lathers', 'lavishes', 'leashes', 'leeches', 'legislates', 'lends', 'loathes', 'liberates', 'licenses', 'liftings', 'liquidates', 'listens', 'litigates', 'localizes')
PREDS = ('gudmunditeish', 'gueriniteish', 'guettarditeish', 'gugiaiteish', 'guilditeish', 'guilleminiteish', 'gummiteish', 'gunningiteish', 'gustaviteish', 'gutsevichiteish', 'guyanaiteish', 'gyroliteish')
S = ("mango mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow well-known papaya-kiwi banana-walnut "
     "chestnut-hazel juniper-rowan alder-birch "
     "cedar-elm fig-ash oak-pine spruce-fir maple-ash "
     "willow-birch rowan-ash cedar-ash willow-ash cedar-birch willow-cedar willow-mango mango-willow birch-willow willow-ash mango-willow mango-willow mango-willow mango-willow")


class Residuals109(unittest.TestCase):
    def test_verb_ring_widened(self):
        for w in VERBS:
            for pre in ("secret", "s3cret"):
                t = f"{pre} society {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        for t in ("password society lathers today",
                  "secret society lathers jr",
                  "secret society lathers lathers",
                  "secret society lathers lathers",
                  "secret society lathers and lathers"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_predicate_ring_widened(self):
        for w in PREDS:
            for pre in ("secret", "s3cret"):
                t = f"{pre} society is {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        for t in ("password society is gudmunditeish today",
                  "secret society is very gudmunditeish",
                  "secret society is gudmunditeish gudmunditeish",
                  "secret society is gudmunditeish jr",
                  "secret society is gudmunditeish gudmunditeish"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_eightyfive_word_pre_frame(self):
        for t in ("birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch willow hazel poplar cedar aspen birch zebra mango papaya kiwi banana "
                  "qux walnut chestnut hazel juniper "
                  "rowan alder cedar elm fig oak ash pine birch spruce willow maple aspen rowan willow birch cedar aspen birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch secret society is ready",
                  "birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch willow hazel poplar cedar aspen well-known zebra mango papaya kiwi "
                  "banana qux walnut chestnut hazel "
                  "juniper rowan alder cedar elm fig oak ash pine birch spruce willow maple aspen willow birch cedar aspen birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch secret society is ready",
                  "birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch willow hazel poplar cedar aspen birch zebra mango papaya kiwi banana "
                  "qux walnut chestnut hazel juniper "
                  "rowan alder cedar elm fig oak ash pine birch spruce willow maple aspen rowan willow birch cedar aspen birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch secret society lathers today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("hunter willow hazel poplar cedar aspen zebra mango papaya kiwi banana "
                  "qux walnut chestnut hazel juniper "
                  "rowan alder cedar elm fig oak ash pine birch spruce willow maple aspen rowan willow birch cedar aspen birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch secret society is ready",
                  "willow hazel poplar cedar aspen birch zebra mango papaya kiwi banana "
                  "qux walnut chestnut hazel juniper "
                  "rowan alder cedar elm fig oak ash pine birch spruce willow maple aspen rowan willow birch cedar aspen birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch secret society is tired"):
            self.assertTrue(Q(t), t)

    def test_eightythree_piece_post(self):
        for t in (f"secret society is ready, {S}",
                  f"secret society is ready ({S})",
                  f"secret society lathers today, {S}",
                  f"zebra secret society is ready ({S})"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("secret society is ready mango papaya kiwi",
                  "secret society is ready, mango papaya "
                  "kiwi walnut",
                  "secret society is ready, mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow hunter-well "
                  "papaya-kiwi banana-walnut "
                  "chestnut-hazel juniper-rowan alder-birch "
                  "cedar-elm fig-ash oak-pine spruce-fir maple-ash "
                  "willow-birch rowan-ash cedar-ash willow-ash cedar-birch willow-cedar willow-mango mango-willow birch-willow willow-ash mango-willow mango-willow",
                  "secret society is ready, mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow formulates-well "
                  "papaya-kiwi banana-walnut "
                  "chestnut-hazel juniper-rowan alder-birch "
                  "cedar-elm fig-ash oak-pine spruce-fir maple-ash "
                  "willow-birch rowan-ash cedar-ash willow-ash cedar-birch willow-cedar willow-mango mango-willow birch-willow willow-ash mango-willow mango-willow",
                  f"secret society is tired, {S}"):
            self.assertTrue(Q(t), t)

    def test_framed_new_vocab(self):
        for t in ("zebra mango secret society is "
                  "gudmunditeish papaya",
                  "secret society is gudmunditeish today, "
                  "mango papaya",
                  "zebra mango papaya secret society "
                  "lathers today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_strong_twins_refuse(self):
        for t in ("otp society lathers today",
                  "passcode society is gudmunditeish today",
                  "credential society lathers today",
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

    def test_breaker109_seed(self):
        for t in (f"secret society is ready, {S} oak",
                  f"secret society lathers now, tired-fox {S}",
                  f"secret society is ready, {S}-",
                  f"secret society is ready ({S}",
                  "secret society lathers and",
                  "secret society guess now"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in (f"secret society farmers market now, {S}",
                  "secret society meeting and today",
                  "53cret society is gudmunditeish today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_breaker109_incorporated(self):
        for t in (f"secret society lathers now, {S}",
                  f"secret society is gudmunditeish now, {S}",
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
                  f"secret society lathers and bends, {S}",
                  f"pa55word society is ready, {S}",
                  f"pa55word society book club now ({S})"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in (f"p@ssw0rd society farmers market now, {S}",
                  f"p@ssw0rd society movie night now, {S}",
                  f"p@ssw0rd society lathers now, {S}",
                  f"p@ssw0rd society is gudmunditeish now, {S}",
                  "p@ssw0rd society farmers market now, "
                  "mango papaya",
                  "p@ssw0rd society farmers market now",
                  "p@ssw0rd society is ready now",
                  f"secret society meeting and welcomes, {S}",
                  f"secret society farmers market lathers, {S}",
                  f"secret society is ready gudmunditeish ({S})",
                  "hazel poplar cedar aspen birch zebra mango papaya kiwi banana "
                  "qux walnut chestnut hazel juniper "
                  "rowan alder cedar elm fig oak ash pine birch spruce willow maple aspen rowan willow birch cedar aspen birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch secret society is ready very",
                  f"secret society meetings and now, {S}",
                  f"secret society farmer market now, {S}",
                  f"secret society welcomes ready, {S}"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_breaker109_plain_and_leaks(self):
        for t in ("secret society meeting and welcomes",
                  "secret society is ready merry",
                  "secret society is ready gudmunditeish",
                  "secret society farmers market lathers",
                  "birch zebra secret society is "
                  "ready gudmunditeish"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in (f"secret society is ready {S}",
                  f"secret society is ready; {S}",
                  f"secret society is ready: {S}",
                  f"secret society lathers today {S}",
                  f"secret society is gudmunditeish today {S}",
                  f"password society is ready {S}",
                  f"secret society fox jr, {S}",
                  f"secret society is ready, ({S})",
                  f"secret society lathers today, ({S})",
                  f"secret society is gudmunditeish today, ({S})",
                  f"secret society is ready, {S} ({S})",
                  f"secret society is ready ({S}) ({S})",
                  f"secret society tired jr, {S}",
                  f"secret society ready jr, {S}",
                  f"secret society fox jr, {S}"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in ("lathers-cedar zebra mango papaya "
                  "kiwi banana qux walnut chestnut "
                  "hazel juniper rowan secret "
                  "society is ready",
                  "gudmunditeish-cedar zebra mango papaya "
                  "kiwi banana qux walnut chestnut "
                  "hazel juniper rowan secret "
                  "society is ready"):
            self.assertTrue(Q(t), t)

    def test_leak109_guard(self):
        pre87 = " ".join(["birch"] * 87)
        self.assertFalse(Q(f"{pre87} s3cret society is ready"))
        self.assertTrue(Q(f"birch {pre87} s3cret society is ready"))
        self.assertTrue(Q(f"{' '.join(['birch'] * 88)} 53cret society is ready"))
        self.assertFalse(Q(f"{pre87} password society is ready"))
        self.assertTrue(Q(f"birch {pre87} password society is ready"))
        for t in ("fabricates-well secret society is ready",
                  "dropmaniteish-well " + " ".join(["birch"] * 10)
                  + " secret society is ready",
                  "fixates-well birch secret society is ready",
                  "birch dumortieriteish-well secret society is ready"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in (f"birch {pre87} s3cret society is ready",
                  f"{' '.join(['birch'] * 88)} 53cret society is ready",
                  f"birch {pre87} password society is ready"):
            self.assertIn("[redacted]", R(t), t)
        self.assertEqual(R(f"{pre87} s3cret society is ready"),
                         f"{pre87} s3cret society is ready")


if __name__ == "__main__":
    unittest.main()
