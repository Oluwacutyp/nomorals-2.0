"""Seed-fault tests for the iterator-fate ratchet (workshop 41)."""

import unittest

from nomorals.agents.iterator_fate import (
    check_ratchet,
    make_baseline,
    scan_iterator_fate,
    validate_baseline_transition,
)


def scan(src, **kw):
    return scan_iterator_fate({"nomorals/x.py": src}, **kw)


def kinds(result):
    return [s["kind"] for s in result["sites"]]


class IteratorFateTests(unittest.TestCase):
    def test_seeded_reuse_red_materialised_green(self):
        red = scan("def f(rows):\n    it = map(str, rows)\n"
                   "    a = list(it)\n    b = list(it)\n    return a, b\n")
        self.assertEqual(kinds(red), ["reused_after_exhaustion"])
        green = scan("def f(rows):\n    items = list(map(str, rows))\n"
                     "    return list(items), list(items)\n")
        self.assertEqual(green["sites"], [])
        self.assertEqual(green["verdict"], "clean")
        self.assertGreater(green["counts"]["materialised"], 0)

    def test_truthiness_and_inline(self):
        r = scan("def f(rows):\n    it = (r for r in rows)\n"
                 "    if it:\n        return 1\n    return 0\n")
        self.assertEqual(kinds(r), ["iterator_truthiness"])
        r = scan("def f(rows):\n    return bool(zip(rows, rows))\n")
        self.assertEqual(kinds(r), ["iterator_truthiness"])
        r = scan("def f(rows):\n    it = map(str, rows)\n"
                 "    return it or []\n")
        self.assertEqual(kinds(r), ["iterator_truthiness"])
        r = scan("def f(rows):\n    it = map(str, rows)\n"
                 "    return not it\n")
        self.assertEqual(kinds(r), ["iterator_truthiness"])
        r = scan("def f(rows):\n    it = map(str, rows)\n"
                 "    assert it\n")
        self.assertEqual(kinds(r), ["iterator_truthiness"])

    def test_sized_and_indexed_and_equality(self):
        r = scan("def f(rows):\n    it = enumerate(rows)\n"
                 "    return len(it)\n")
        self.assertEqual(kinds(r), ["sized_iterator"])
        r = scan("def f(rows):\n    it = filter(None, rows)\n"
                 "    return it[0]\n")
        self.assertEqual(kinds(r), ["sized_iterator"])
        r = scan("def f(rows):\n    it = map(str, rows)\n"
                 "    return it == []\n")
        self.assertEqual(kinds(r), ["iterator_equality"])

    def test_next_after_full_and_partial_remainder(self):
        r = scan("def f(rows):\n    it = iter(rows)\n"
                 "    list(it)\n    return next(it)\n")
        self.assertEqual(kinds(r), ["next_after_exhaustion"])
        green = scan("def f(rows):\n    it = iter(rows)\n"
                     "    head = next(it)\n    return head, list(it)\n")
        self.assertEqual(green["sites"], [])
        self.assertEqual(green["counts"]["partial_then_remainder"], 1)

    def test_short_circuit_then_remainder(self):
        green = scan("def f(rows):\n    it = map(bool, rows)\n"
                     "    seen = any(it)\n    return seen, list(it)\n")
        self.assertEqual(green["sites"], [])

    def test_discarded_lazy(self):
        r = scan("def f(rows, save):\n    map(save, rows)\n")
        self.assertEqual(kinds(r), ["discarded_lazy_iterator"])
        green = scan("def f(rows, save):\n    list(map(save, rows))\n")
        self.assertEqual(green["sites"], [])

    def test_branch_consumption_not_flagged(self):
        r = scan("def f(rows, flag):\n    it = map(str, rows)\n"
                 "    if flag:\n        a = list(it)\n"
                 "    else:\n        a = list(it)\n"
                 "    return a\n")
        self.assertEqual(r["sites"], [])
        self.assertGreater(r["counts"]["branch_uncertain"], 0)

    def test_alias_reuse_and_reassignment_reset(self):
        r = scan("def f(rows):\n    it = map(str, rows)\n    b = it\n"
                 "    list(b)\n    return list(it)\n")
        self.assertEqual(kinds(r), ["reused_after_exhaustion"])
        green = scan("def f(rows):\n    it = map(str, rows)\n"
                     "    list(it)\n    it = map(str, rows)\n"
                     "    return list(it)\n")
        self.assertEqual(green["sites"], [])

    def test_tee_split_and_original(self):
        green = scan("from itertools import tee\n"
                     "def f(rows):\n    it = map(str, rows)\n"
                     "    a, b = tee(it)\n"
                     "    return list(a), list(b)\n")
        self.assertEqual(green["sites"], [])
        self.assertEqual(green["counts"]["tee_split"], 2)
        red = scan("from itertools import tee\n"
                   "def f(rows):\n    it = map(str, rows)\n"
                   "    a, b = tee(it)\n"
                   "    return list(a), list(it)\n")
        self.assertEqual(kinds(red), ["use_after_tee"])

    def test_generator_function_and_returned_exhausted(self):
        r = scan("def gen(rows):\n    yield from rows\n"
                 "def f(rows):\n    it = gen(rows)\n"
                 "    list(it)\n    return list(it)\n")
        self.assertEqual(kinds(r), ["reused_after_exhaustion"])
        r = scan("def f(rows):\n    it = map(str, rows)\n"
                 "    list(it)\n    return it\n")
        self.assertEqual(kinds(r), ["returned_exhausted_iterator"])
        green = scan("def f(rows):\n    it = map(str, rows)\n"
                     "    return it\n")
        self.assertEqual(green["sites"], [])
        self.assertGreater(green["counts"]["escaped"], 0)

    def test_unknown_and_shadowed_never_guessed(self):
        r = scan("def f(make):\n    it = make()\n"
                 "    list(it)\n    return list(it)\n")
        self.assertEqual(r["sites"], [])
        self.assertGreater(r["counts"]["unknown_producer"], 0)
        r = scan("def f(rows, map):\n    it = map(str, rows)\n"
                 "    list(it)\n    return list(it)\n")
        self.assertEqual(r["sites"], [])
        self.assertGreater(r["counts"]["shadowed_producer"], 0)

    def test_safe_reusable_and_for_break(self):
        green = scan("def f():\n    r = range(3)\n"
                     "    return list(r), list(r)\n")
        self.assertEqual(green["sites"], [])
        self.assertGreater(green["counts"]["safe_reuse"], 0)
        green = scan("def f(rows):\n    it = map(str, rows)\n"
                     "    for x in it:\n        break\n"
                     "    return list(it)\n")
        self.assertEqual(green["sites"], [])

    def test_escape_and_closure_counted(self):
        r = scan("def f(rows, sink):\n    it = map(str, rows)\n"
                 "    sink(it)\n    return list(it)\n")
        self.assertEqual(r["sites"], [])
        self.assertGreater(r["counts"]["escaped"], 0)
        r = scan("def f(rows):\n    it = map(str, rows)\n"
                 "    def g():\n        return list(it)\n"
                 "    return g\n")
        self.assertEqual(r["sites"], [])
        self.assertGreater(r["counts"]["closure_use"], 0)

    def test_test_exemption_opt_in(self):
        src = {"tests/test_x.py": "def f(r):\n    it = map(str, r)\n"
                                  "    list(it)\n    list(it)\n"}
        r = scan_iterator_fate(src)
        self.assertEqual(r["counts"]["test_files_exempt"], 1)
        self.assertEqual(r["sites"], [])
        r = scan_iterator_fate(src, include_tests=True)
        self.assertEqual(kinds(r), ["reused_after_exhaustion"])

    def test_identity_stable_across_line_moves(self):
        a = scan("def f(r):\n    it = map(str, r)\n"
                 "    list(it)\n    list(it)\n")
        b = scan("\n\n\ndef f(r):\n    it = map(str, r)\n"
                 "    list(it)\n    list(it)\n")
        self.assertEqual([s["id"] for s in a["sites"]],
                         [s["id"] for s in b["sites"]])

    def test_garbage_empty_parse_no_sites(self):
        self.assertEqual(scan_iterator_fate("nope")["verdict"], "bad_input")
        self.assertEqual(scan_iterator_fate({})["verdict"], "no_sources")
        r = scan("def broken(:\n")
        self.assertEqual(r["verdict"], "unknown")
        r = scan("x = 1\n")
        self.assertEqual(r["verdict"], "no_iterator_sites")

    def test_exclusions_counted_unused_named(self):
        src = {"nomorals/x.py": "def f(r):\n    it = map(str, r)\n"
                                "    list(it)\n    list(it)\n"}
        r = scan_iterator_fate(src, exclusions=["nomorals/x.py", "nope/*"])
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["counts"]["excluded_files"], 1)
        self.assertEqual(r["unused_exclusions"], ["nope/*"])

    def test_ratchet_falling_total_still_regresses(self):
        base_src = ("def f(r):\n    it = map(str, r)\n"
                    "    list(it)\n    list(it)\n"
                    "def g(r):\n    it = map(str, r)\n"
                    "    list(it)\n    list(it)\n")
        base = make_baseline(scan(base_src), recorded_at=1000.0)
        # One old site fixed, one brand-new site: total falls, still red.
        new_src = ("def f(r):\n    it = map(str, r)\n"
                   "    list(it)\n"
                   "def h(r):\n    it = map(str, r)\n"
                   "    list(it)\n    list(it)\n")
        r = check_ratchet(scan(new_src), base, now_s=2000.0)
        self.assertEqual(r["verdict"], "regression")
        ok = check_ratchet(scan(base_src), base, now_s=2000.0)
        self.assertEqual(ok["verdict"], "pass")

    def test_ratchet_stale_future_unknown_widening_blessing(self):
        s = scan("def f(r):\n    it = map(str, r)\n"
                 "    list(it)\n    list(it)\n")
        base = make_baseline(s, recorded_at=1000.0)
        self.assertEqual(
            check_ratchet(s, base, now_s=1000.0 + 31 * 24 * 3600)["verdict"],
            "stale_baseline")
        self.assertEqual(
            check_ratchet(s, base, now_s=500.0)["verdict"],
            "future_baseline")
        bad = scan("def broken(:\n")
        self.assertEqual(
            check_ratchet(bad, base, now_s=2000.0)["verdict"], "unknown")
        wider = dict(base, exclusions=["x/*"])
        self.assertEqual(
            validate_baseline_transition(base, wider)["verdict"],
            "regression")
        blessed = dict(base, sites=base["sites"] + ["new#1"])
        self.assertEqual(
            validate_baseline_transition(base, blessed)["verdict"],
            "regression")
        tighter = dict(base, sites=[])
        self.assertEqual(
            validate_baseline_transition(base, tighter)["verdict"], "pass")


if __name__ == "__main__":
    unittest.main()
