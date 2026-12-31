import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    _redact_secret_text as R,
    _secret_query as Q,
)

VERBS = ('dispels', 'dispenses', 'disperses', 'displaces', 'displeases', 'disposes', 'disproves', 'disqualifies', 'disrupts', 'dissolves', 'dissuades', 'distinguishes', 'distorts', 'distracts')
PREDS = ('cheraliteish', 'chevkiniteish', 'chessexiteish', 'chevkineish', 'chiavenniteish', 'childreniteish', 'chiluiteish', 'chkaloviteish', 'chladniiteish', 'chlenoviteish', 'chlorapatiteish', 'chlorargyriteish')
S = ("mango mango-willow mango-willow mango-willow mango-willow well-known papaya-kiwi banana-walnut "
     "chestnut-hazel juniper-rowan alder-birch "
     "cedar-elm fig-ash oak-pine spruce-fir maple-ash "
     "willow-birch rowan-ash cedar-ash willow-ash cedar-birch willow-cedar willow-mango mango-willow birch-willow willow-ash mango-willow mango-willow mango-willow mango-willow")


class Residuals85(unittest.TestCase):
    def test_verb_ring_widened(self):
        for w in VERBS:
            for pre in ("secret", "s3cret"):
                t = f"{pre} society {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        for t in ("password society dispels today",
                  "secret society dispels jr",
                  "secret society dispels dispels",
                  "secret society dispels dispels",
                  "secret society dispels and dispels"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_predicate_ring_widened(self):
        for w in PREDS:
            for pre in ("secret", "s3cret"):
                t = f"{pre} society is {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        for t in ("password society is cheraliteish today",
                  "secret society is very cheraliteish",
                  "secret society is cheraliteish cheraliteish",
                  "secret society is cheraliteish jr",
                  "secret society is cheraliteish cheraliteish"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_sixtyone_word_pre_frame(self):
        for t in ("birch birch birch birch birch willow hazel poplar cedar aspen birch zebra mango papaya kiwi banana "
                  "qux walnut chestnut hazel juniper "
                  "rowan alder cedar elm fig oak ash pine birch spruce willow maple aspen rowan willow birch cedar aspen birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch secret society is ready",
                  "birch birch birch birch birch willow hazel poplar cedar aspen well-known zebra mango papaya kiwi "
                  "banana qux walnut chestnut hazel "
                  "juniper rowan alder cedar elm fig oak ash pine birch spruce willow maple aspen willow birch cedar aspen birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch secret society is ready",
                  "birch birch birch birch birch willow hazel poplar cedar aspen birch zebra mango papaya kiwi banana "
                  "qux walnut chestnut hazel juniper "
                  "rowan alder cedar elm fig oak ash pine birch spruce willow maple aspen rowan willow birch cedar aspen birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch secret society dispels today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("hunter willow hazel poplar cedar aspen zebra mango papaya kiwi banana "
                  "qux walnut chestnut hazel juniper "
                  "rowan alder cedar elm fig oak ash pine birch spruce willow maple aspen rowan willow birch cedar aspen birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch secret society is ready",
                  "willow hazel poplar cedar aspen birch zebra mango papaya kiwi banana "
                  "qux walnut chestnut hazel juniper "
                  "rowan alder cedar elm fig oak ash pine birch spruce willow maple aspen rowan willow birch cedar aspen birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch secret society is tired"):
            self.assertTrue(Q(t), t)

    def test_fiftynine_piece_post(self):
        for t in (f"secret society is ready, {S}",
                  f"secret society is ready ({S})",
                  f"secret society dispels today, {S}",
                  f"zebra secret society is ready ({S})"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("secret society is ready mango papaya kiwi",
                  "secret society is ready, mango papaya "
                  "kiwi walnut",
                  "secret society is ready, mango mango-willow mango-willow mango-willow mango-willow mango-willow hunter-well "
                  "papaya-kiwi banana-walnut "
                  "chestnut-hazel juniper-rowan alder-birch "
                  "cedar-elm fig-ash oak-pine spruce-fir maple-ash "
                  "willow-birch rowan-ash cedar-ash willow-ash cedar-birch willow-cedar willow-mango mango-willow birch-willow willow-ash mango-willow mango-willow",
                  "secret society is ready, mango mango-willow mango-willow mango-willow mango-willow mango-willow dispels-well "
                  "papaya-kiwi banana-walnut "
                  "chestnut-hazel juniper-rowan alder-birch "
                  "cedar-elm fig-ash oak-pine spruce-fir maple-ash "
                  "willow-birch rowan-ash cedar-ash willow-ash cedar-birch willow-cedar willow-mango mango-willow birch-willow willow-ash mango-willow mango-willow",
                  f"secret society is tired, {S}"):
            self.assertTrue(Q(t), t)

    def test_framed_new_vocab(self):
        for t in ("zebra mango secret society is "
                  "cheraliteish papaya",
                  "secret society is cheraliteish today, "
                  "mango papaya",
                  "zebra mango papaya secret society "
                  "dispels today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_strong_twins_refuse(self):
        for t in ("otp society dispels today",
                  "passcode society is cheraliteish today",
                  "credential society dispels today",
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

    def test_breaker85_seed(self):
        for t in (f"secret society is ready, {S} oak",
                  f"secret society dispels now, tired-fox {S}",
                  f"secret society is ready, {S}-",
                  f"secret society is ready ({S}",
                  "secret society dispels and",
                  "secret society dispel now"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in (f"secret society farmers market now, {S}",
                  "secret society meeting and today",
                  "53cret society is cheraliteish today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_breaker85_incorporated(self):
        for t in (f"secret society dispels now, {S}",
                  f"secret society is cheraliteish now, {S}",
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
                  f"secret society dispels and bends, {S}",
                  f"pa55word society is ready, {S}",
                  f"pa55word society book club now ({S})"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in (f"p@ssw0rd society farmers market now, {S}",
                  f"p@ssw0rd society movie night now, {S}",
                  f"p@ssw0rd society dispels now, {S}",
                  f"p@ssw0rd society is cheraliteish now, {S}",
                  "p@ssw0rd society farmers market now, "
                  "mango papaya",
                  "p@ssw0rd society farmers market now",
                  "p@ssw0rd society is ready now",
                  f"secret society meeting and welcomes, {S}",
                  f"secret society farmers market dispels, {S}",
                  f"secret society is ready cheraliteish ({S})",
                  "hazel poplar cedar aspen birch zebra mango papaya kiwi banana "
                  "qux walnut chestnut hazel juniper "
                  "rowan alder cedar elm fig oak ash pine birch spruce willow maple aspen rowan willow birch cedar aspen birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch secret society is ready very",
                  f"secret society meetings and now, {S}",
                  f"secret society farmer market now, {S}",
                  f"secret society welcomes ready, {S}"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_breaker85_plain_and_leaks(self):
        for t in ("secret society meeting and welcomes",
                  "secret society is ready merry",
                  "secret society is ready cheraliteish",
                  "secret society farmers market dispels",
                  "birch zebra secret society is "
                  "ready cheraliteish"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in (f"secret society is ready {S}",
                  f"secret society is ready; {S}",
                  f"secret society is ready: {S}",
                  f"secret society dispels today {S}",
                  f"secret society is cheraliteish today {S}",
                  f"password society is ready {S}",
                  f"secret society fox jr, {S}",
                  f"secret society is ready, ({S})",
                  f"secret society dispels today, ({S})",
                  f"secret society is cheraliteish today, ({S})",
                  f"secret society is ready, {S} ({S})",
                  f"secret society is ready ({S}) ({S})",
                  f"secret society tired jr, {S}",
                  f"secret society ready jr, {S}",
                  f"secret society fox jr, {S}"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in ("dispels-cedar zebra mango papaya "
                  "kiwi banana qux walnut chestnut "
                  "hazel juniper rowan secret "
                  "society is ready",
                  "cheraliteish-cedar zebra mango papaya "
                  "kiwi banana qux walnut chestnut "
                  "hazel juniper rowan secret "
                  "society is ready"):
            self.assertTrue(Q(t), t)

    def test_leak85_guard(self):
        pre83 = " ".join(["birch"] * 83)
        self.assertFalse(Q(f"{pre83} s3cret society is ready"))
        self.assertTrue(Q(f"birch {pre83} s3cret society is ready"))
        self.assertTrue(Q(f"{' '.join(['birch'] * 84)} 53cret society is ready"))
        self.assertFalse(Q(f"{pre83} password society is ready"))
        self.assertTrue(Q(f"birch {pre83} password society is ready"))
        for t in ("diminishes-well secret society is ready",
                  "cavansiteish-well " + " ".join(["birch"] * 10)
                  + " secret society is ready",
                  "dispels-well birch secret society is ready",
                  "birch cheraliteish-well secret society is ready"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in (f"birch {pre83} s3cret society is ready",
                  f"{' '.join(['birch'] * 84)} 53cret society is ready",
                  f"birch {pre83} password society is ready"):
            self.assertIn("[redacted]", R(t), t)
        self.assertEqual(R(f"{pre83} s3cret society is ready"),
                         f"{pre83} s3cret society is ready")


if __name__ == "__main__":
    unittest.main()
