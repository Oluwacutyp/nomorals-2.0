import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    _redact_secret_text as R,
    _secret_query as Q,
)

VERBS = ('fabricates', 'facilitates', 'fascinates', 'fathoms', 'feathers', 'ferments', 'fertilizes', 'festers', 'fetters', 'fibres', 'finesses', 'fingers', 'firms', 'fissures')
PREDS = ('dropmaniteish', 'drossiteish', 'drumiteish', 'dryiteish', 'duaniteish', 'dubliteish', 'duckiteish', 'dudleyiteish', 'dufreniteish', 'dugganiteish', 'duhameliteish', 'dukeiteish')
S = ("mango mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow well-known papaya-kiwi banana-walnut "
     "chestnut-hazel juniper-rowan alder-birch "
     "cedar-elm fig-ash oak-pine spruce-fir maple-ash "
     "willow-birch rowan-ash cedar-ash willow-ash cedar-birch willow-cedar willow-mango mango-willow birch-willow willow-ash mango-willow mango-willow mango-willow mango-willow")


class Residuals93(unittest.TestCase):
    def test_verb_ring_widened(self):
        for w in VERBS:
            for pre in ("secret", "s3cret"):
                t = f"{pre} society {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        for t in ("password society fabricates today",
                  "secret society fabricates jr",
                  "secret society fabricates fabricates",
                  "secret society fabricates fabricates",
                  "secret society fabricates and fabricates"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_predicate_ring_widened(self):
        for w in PREDS:
            for pre in ("secret", "s3cret"):
                t = f"{pre} society is {w} today"
                self.assertFalse(Q(t), t)
                self.assertEqual(R(t), t, t)
        for t in ("password society is dropmaniteish today",
                  "secret society is very dropmaniteish",
                  "secret society is dropmaniteish dropmaniteish",
                  "secret society is dropmaniteish jr",
                  "secret society is dropmaniteish dropmaniteish"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_sixtynine_word_pre_frame(self):
        for t in ("birch birch birch birch birch birch birch birch birch birch birch birch birch willow hazel poplar cedar aspen birch zebra mango papaya kiwi banana "
                  "qux walnut chestnut hazel juniper "
                  "rowan alder cedar elm fig oak ash pine birch spruce willow maple aspen rowan willow birch cedar aspen birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch secret society is ready",
                  "birch birch birch birch birch birch birch birch birch birch birch birch birch willow hazel poplar cedar aspen well-known zebra mango papaya kiwi "
                  "banana qux walnut chestnut hazel "
                  "juniper rowan alder cedar elm fig oak ash pine birch spruce willow maple aspen willow birch cedar aspen birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch secret society is ready",
                  "birch birch birch birch birch birch birch birch birch birch birch birch birch willow hazel poplar cedar aspen birch zebra mango papaya kiwi banana "
                  "qux walnut chestnut hazel juniper "
                  "rowan alder cedar elm fig oak ash pine birch spruce willow maple aspen rowan willow birch cedar aspen birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch secret society fabricates today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("hunter willow hazel poplar cedar aspen zebra mango papaya kiwi banana "
                  "qux walnut chestnut hazel juniper "
                  "rowan alder cedar elm fig oak ash pine birch spruce willow maple aspen rowan willow birch cedar aspen birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch secret society is ready",
                  "willow hazel poplar cedar aspen birch zebra mango papaya kiwi banana "
                  "qux walnut chestnut hazel juniper "
                  "rowan alder cedar elm fig oak ash pine birch spruce willow maple aspen rowan willow birch cedar aspen birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch secret society is tired"):
            self.assertTrue(Q(t), t)

    def test_sixtyseven_piece_post(self):
        for t in (f"secret society is ready, {S}",
                  f"secret society is ready ({S})",
                  f"secret society fabricates today, {S}",
                  f"zebra secret society is ready ({S})"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in ("secret society is ready mango papaya kiwi",
                  "secret society is ready, mango papaya "
                  "kiwi walnut",
                  "secret society is ready, mango mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow hunter-well "
                  "papaya-kiwi banana-walnut "
                  "chestnut-hazel juniper-rowan alder-birch "
                  "cedar-elm fig-ash oak-pine spruce-fir maple-ash "
                  "willow-birch rowan-ash cedar-ash willow-ash cedar-birch willow-cedar willow-mango mango-willow birch-willow willow-ash mango-willow mango-willow",
                  "secret society is ready, mango mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow mango-willow fabricates-well "
                  "papaya-kiwi banana-walnut "
                  "chestnut-hazel juniper-rowan alder-birch "
                  "cedar-elm fig-ash oak-pine spruce-fir maple-ash "
                  "willow-birch rowan-ash cedar-ash willow-ash cedar-birch willow-cedar willow-mango mango-willow birch-willow willow-ash mango-willow mango-willow",
                  f"secret society is tired, {S}"):
            self.assertTrue(Q(t), t)

    def test_framed_new_vocab(self):
        for t in ("zebra mango secret society is "
                  "dropmaniteish papaya",
                  "secret society is dropmaniteish today, "
                  "mango papaya",
                  "zebra mango papaya secret society "
                  "fabricates today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_strong_twins_refuse(self):
        for t in ("otp society fabricates today",
                  "passcode society is dropmaniteish today",
                  "credential society fabricates today",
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

    def test_breaker93_seed(self):
        for t in (f"secret society is ready, {S} oak",
                  f"secret society fabricates now, tired-fox {S}",
                  f"secret society is ready, {S}-",
                  f"secret society is ready ({S}",
                  "secret society fabricates and",
                  "secret society fabricate now"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in (f"secret society farmers market now, {S}",
                  "secret society meeting and today",
                  "53cret society is dropmaniteish today"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)

    def test_breaker93_incorporated(self):
        for t in (f"secret society fabricates now, {S}",
                  f"secret society is dropmaniteish now, {S}",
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
                  f"secret society fabricates and bends, {S}",
                  f"pa55word society is ready, {S}",
                  f"pa55word society book club now ({S})"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in (f"p@ssw0rd society farmers market now, {S}",
                  f"p@ssw0rd society movie night now, {S}",
                  f"p@ssw0rd society fabricates now, {S}",
                  f"p@ssw0rd society is dropmaniteish now, {S}",
                  "p@ssw0rd society farmers market now, "
                  "mango papaya",
                  "p@ssw0rd society farmers market now",
                  "p@ssw0rd society is ready now",
                  f"secret society meeting and welcomes, {S}",
                  f"secret society farmers market fabricates, {S}",
                  f"secret society is ready dropmaniteish ({S})",
                  "hazel poplar cedar aspen birch zebra mango papaya kiwi banana "
                  "qux walnut chestnut hazel juniper "
                  "rowan alder cedar elm fig oak ash pine birch spruce willow maple aspen rowan willow birch cedar aspen birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch birch secret society is ready very",
                  f"secret society meetings and now, {S}",
                  f"secret society farmer market now, {S}",
                  f"secret society welcomes ready, {S}"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)

    def test_breaker93_plain_and_leaks(self):
        for t in ("secret society meeting and welcomes",
                  "secret society is ready merry",
                  "secret society is ready dropmaniteish",
                  "secret society farmers market fabricates",
                  "birch zebra secret society is "
                  "ready dropmaniteish"):
            self.assertFalse(Q(t), t)
            self.assertEqual(R(t), t, t)
        for t in (f"secret society is ready {S}",
                  f"secret society is ready; {S}",
                  f"secret society is ready: {S}",
                  f"secret society fabricates today {S}",
                  f"secret society is dropmaniteish today {S}",
                  f"password society is ready {S}",
                  f"secret society fox jr, {S}",
                  f"secret society is ready, ({S})",
                  f"secret society fabricates today, ({S})",
                  f"secret society is dropmaniteish today, ({S})",
                  f"secret society is ready, {S} ({S})",
                  f"secret society is ready ({S}) ({S})",
                  f"secret society tired jr, {S}",
                  f"secret society ready jr, {S}",
                  f"secret society fox jr, {S}"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in ("fabricates-cedar zebra mango papaya "
                  "kiwi banana qux walnut chestnut "
                  "hazel juniper rowan secret "
                  "society is ready",
                  "dropmaniteish-cedar zebra mango papaya "
                  "kiwi banana qux walnut chestnut "
                  "hazel juniper rowan secret "
                  "society is ready"):
            self.assertTrue(Q(t), t)

    def test_leak93_guard(self):
        pre80 = " ".join(["birch"] * 80)
        self.assertFalse(Q(f"{pre80} s3cret society is ready"))
        self.assertTrue(Q(f"birch {pre80} s3cret society is ready"))
        self.assertTrue(Q(f"{' '.join(['birch'] * 81)} 53cret society is ready"))
        self.assertFalse(Q(f"{pre80} password society is ready"))
        self.assertTrue(Q(f"birch {pre80} password society is ready"))
        for t in ("excites-well secret society is ready",
                  "dorfmaniteish-well " + " ".join(["birch"] * 10)
                  + " secret society is ready",
                  "fabricates-well birch secret society is ready",
                  "birch dropmaniteish-well secret society is ready"):
            self.assertTrue(Q(t), t)
            self.assertIn("[redacted]", R(t), t)
        for t in (f"birch {pre80} s3cret society is ready",
                  f"{' '.join(['birch'] * 81)} 53cret society is ready",
                  f"birch {pre80} password society is ready"):
            self.assertIn("[redacted]", R(t), t)
        self.assertEqual(R(f"{pre80} s3cret society is ready"),
                         f"{pre80} s3cret society is ready")


if __name__ == "__main__":
    unittest.main()
