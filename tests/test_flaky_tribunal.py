import unittest

from nomorals.agents.flaky_tribunal import (
    TribunalError, classify_history, gate_verdict,
)

NOW = 1_000_000.0


def obs(test, outcome, commit="c1", ts=0):
    return {"test_id": test, "outcome": outcome, "commit": commit, "ts": ts}


def history(*rows):
    return [obs(t, o, c, i) for i, (t, o, c) in enumerate(rows)]


class ClassifyTests(unittest.TestCase):
    def test_stable_pass(self):
        r = classify_history(history(*[("a", "pass", "c1")] * 4), now=NOW)
        self.assertEqual(r["verdicts"]["a"]["classification"], "stable_pass")
        self.assertIsNone(r["verdicts"]["a"]["quarantine"])

    def test_stable_fail_is_broken_never_quarantined(self):
        r = classify_history(history(*[("a", "fail", "c1")] * 5), now=NOW)
        v = r["verdicts"]["a"]
        self.assertEqual(v["classification"], "stable_fail")
        self.assertIsNone(v["quarantine"])

    def test_same_commit_pass_fail_is_proven_flaky(self):
        r = classify_history(history(
            ("a", "pass", "c1"), ("a", "fail", "c1"), ("a", "pass", "c1")), now=NOW)
        v = r["verdicts"]["a"]
        self.assertEqual(v["classification"], "flaky_proven")
        self.assertEqual(v["proven_commits"], ["c1"])
        self.assertGreater(v["quarantine"]["until"], NOW)

    def test_cross_commit_mixed_is_only_suspect(self):
        r = classify_history(history(
            ("a", "fail", "c1"), ("a", "fail", "c1"),
            ("a", "pass", "c2"), ("a", "pass", "c2")), now=NOW)
        v = r["verdicts"]["a"]
        self.assertEqual(v["classification"], "flaky_suspect")
        self.assertIsNone(v["quarantine"])

    def test_too_few_observations_insufficient(self):
        r = classify_history(history(("a", "pass", "c1"), ("a", "pass", "c1")), now=NOW)
        self.assertEqual(r["verdicts"]["a"]["classification"], "insufficient_evidence")

    def test_proven_flake_below_min_still_proven(self):
        # Same-commit contradiction is proof even with 2 observations.
        r = classify_history(history(("a", "pass", "c1"), ("a", "fail", "c1")), now=NOW)
        self.assertEqual(r["verdicts"]["a"]["classification"], "flaky_proven")

    def test_errors_are_not_conclusive(self):
        r = classify_history(history(*[("a", "error", "c1")] * 6), now=NOW)
        v = r["verdicts"]["a"]
        self.assertEqual(v["classification"], "insufficient_evidence")
        self.assertEqual(v["counts"]["error"], 6)

    def test_no_commit_mixed_is_suspect_not_proven(self):
        r = classify_history([obs("a", "pass", "", 1), obs("a", "fail", "", 2),
                              obs("a", "pass", "", 3)], now=NOW)
        self.assertEqual(r["verdicts"]["a"]["classification"], "flaky_suspect")

    def test_flip_rate_and_interval(self):
        r = classify_history(history(
            ("a", "pass", "c1"), ("a", "fail", "c1"),
            ("a", "pass", "c1"), ("a", "fail", "c1")), now=NOW)
        v = r["verdicts"]["a"]
        self.assertEqual(v["flips"], 3)
        self.assertEqual(v["flip_rate"], 1.0)
        lo, hi = v["fail_rate_interval"]
        self.assertLess(lo, 0.5)
        self.assertGreater(hi, 0.5)

    def test_summary_counts(self):
        r = classify_history(history(
            *[("a", "pass", "c1")] * 3, *[("b", "fail", "c1")] * 3), now=NOW)
        self.assertEqual(r["summary"], {"stable_pass": 1, "stable_fail": 1})
        self.assertEqual(r["tests_judged"], 2)

    def test_empty_history_refused(self):
        with self.assertRaises(TribunalError):
            classify_history([], now=NOW)

    def test_garbage_refused_naming_field(self):
        for bad in ([{"test_id": "a", "outcome": "maybe"}],
                    [{"outcome": "pass"}],
                    [{"test_id": "a", "outcome": "pass", "ts": "soon"}],
                    [{"test_id": "a", "outcome": "pass", "commit": 7}],
                    "not-a-list"):
            with self.assertRaises(TribunalError):
                classify_history(bad, now=NOW)

    def test_bad_policy_refused(self):
        rows = history(*[("a", "pass", "c1")] * 3)
        for kw in ({"now": "x"}, {"now": NOW, "min_observations": 0},
                   {"now": NOW, "quarantine_seconds": -1}):
            with self.assertRaises(TribunalError):
                classify_history(rows, **kw)


class GateTests(unittest.TestCase):
    def setUp(self):
        self.tribunal = classify_history(history(
            ("flaky", "pass", "c1"), ("flaky", "fail", "c1"), ("flaky", "pass", "c1"),
            *[("broken", "fail", "c1")] * 3,
            ("suspect", "fail", "c1"), ("suspect", "pass", "c2"), ("suspect", "pass", "c2"),
        ), now=NOW)

    def test_proven_flaky_quarantined_not_blocking(self):
        g = gate_verdict(["flaky"], self.tribunal, now=NOW + 10)
        self.assertEqual(g["verdict"], "clear")
        self.assertEqual([q["test_id"] for q in g["quarantined"]], ["flaky"])

    def test_expired_quarantine_blocks_again(self):
        until = self.tribunal["verdicts"]["flaky"]["quarantine"]["until"]
        g = gate_verdict(["flaky"], self.tribunal, now=until)
        self.assertEqual(g["verdict"], "blocked")
        self.assertIn("expired", g["blocking"][0]["why"])

    def test_broken_and_suspect_and_unknown_block(self):
        g = gate_verdict(["broken", "suspect", "mystery"], self.tribunal, now=NOW)
        self.assertEqual(g["verdict"], "blocked")
        self.assertEqual({b["test_id"] for b in g["blocking"]},
                         {"broken", "suspect", "mystery"})
        self.assertEqual(g["failures_named"], 3)

    def test_no_failures_clear_and_named_zero(self):
        g = gate_verdict([], self.tribunal, now=NOW)
        self.assertEqual(g["verdict"], "clear")
        self.assertEqual(g["failures_named"], 0)

    def test_duplicates_named_once(self):
        g = gate_verdict(["broken", "broken"], self.tribunal, now=NOW)
        self.assertEqual(g["failures_named"], 1)

    def test_garbage_gate_refused(self):
        for args in ((["a"], {}), ("a", self.tribunal), ([7], self.tribunal)):
            with self.assertRaises(TribunalError):
                gate_verdict(args[0], args[1], now=NOW)


if __name__ == "__main__":
    unittest.main()
