"""Workshop 17 seed faults: complexity-hotspot ratchet.

Seeded branchy/deep/wide functions go red with reasons named; the
same functions simplified go green; a new or worsened hotspot
regresses even when the total falls; loosening thresholds or
widening exclusions is refused by name.
"""

import unittest

from nomorals.agents.complexity_hotspots import (
    check_ratchet,
    make_baseline,
    scan_complexity,
    validate_baseline_transition,
)

BRANCHY = "def f(x):\n" + "".join(
    f"    if x == {i}:\n        return {i}\n" for i in range(20))
SIMPLE = "def f(x):\n    return x + 1\n"
DEEP = ("def f(a):\n    if a:\n        for i in a:\n"
        "            while i:\n                with open('x') as fh:\n"
        "                    try:\n                        if i > 1:\n"
        "                            return fh.read()\n"
        "                    except OSError:\n"
        "                        return ''\n")
WIDE = "def f(a,b,c,d,e,g,h,i,j,k):\n    return a\n"
NOW = 1_800_000_000


class ScanTest(unittest.TestCase):
    def test_seeded_branchy_red_simple_green(self):
        red = scan_complexity({"m.py": BRANCHY})
        self.assertEqual(red["verdict"], "hotspots_found")
        self.assertEqual(red["hotspots"][0]["id"], "m.py:f")
        self.assertTrue(any(r.startswith("cyclomatic=")
                            for r in red["hotspots"][0]["reasons"]))
        green = scan_complexity({"m.py": SIMPLE})
        self.assertEqual(green["verdict"], "clean")
        self.assertEqual(green["functions_scanned"], 1)

    def test_nesting_and_arguments_named(self):
        deep = scan_complexity({"m.py": DEEP},
                               thresholds={"nesting": 3})
        self.assertTrue(any(r.startswith("nesting=")
                            for r in deep["hotspots"][0]["reasons"]))
        wide = scan_complexity({"m.py": WIDE})
        self.assertTrue(any(r.startswith("arguments=10>8")
                            for r in wide["hotspots"][0]["reasons"]))

    def test_elif_is_not_deeper_and_self_not_counted(self):
        src = ("class C:\n    def m(self, a, b, c, d, e, g, h, i):\n"
               "        if a:\n            return 1\n"
               "        elif b:\n            return 2\n"
               "        elif c:\n            return 3\n"
               "        return 0\n")
        out = scan_complexity({"m.py": src},
                              thresholds={"nesting": 1})
        self.assertEqual(out["verdict"], "clean", out)

    def test_nested_scope_measured_separately(self):
        src = ("def outer(x):\n    def inner(y):\n"
               + "".join(f"        if y == {i}:\n"
                         f"            return {i}\n" for i in range(20))
               + "    return inner(x)\n")
        out = scan_complexity({"m.py": src})
        self.assertEqual([h["id"] for h in out["hotspots"]],
                         ["m.py:outer.inner"])
        self.assertEqual(out["functions_scanned"], 2)

    def test_boolop_comprehension_match_counted(self):
        src = ("def f(x, ys):\n"
               "    a = [y for y in ys if y and y > 1 or y < -1]\n"
               "    match x:\n"
               "        case 1:\n            return a\n"
               "        case _:\n            return []\n")
        out = scan_complexity({"m.py": src},
                              thresholds={"cyclomatic": 4})
        self.assertEqual(out["verdict"], "hotspots_found")
        self.assertGreaterEqual(
            out["hotspots"][0]["metrics"]["cyclomatic"], 7)

    def test_garbage_empty_parse_never_clean(self):
        self.assertEqual(scan_complexity("nope")["verdict"], "bad_input")
        self.assertEqual(scan_complexity({})["verdict"], "no_sources")
        self.assertEqual(scan_complexity({"m.py": "x = 1\n"})["verdict"],
                         "no_functions")
        bad = scan_complexity({"m.py": "def f(:\n"})
        self.assertEqual(bad["verdict"], "unknown")
        self.assertIn("m.py", bad["parse_errors"][0])
        self.assertEqual(scan_complexity(
            {"m.py": SIMPLE}, thresholds={"bogus": 1})["verdict"],
            "bad_input")
        self.assertEqual(scan_complexity(
            {"m.py": SIMPLE}, thresholds={"nesting": True})["verdict"],
            "bad_input")
        self.assertEqual(scan_complexity(
            {"m.py": SIMPLE}, exclusions="m.py")["verdict"], "bad_input")

    def test_exclusions_counted_unused_named(self):
        out = scan_complexity({"a.py": BRANCHY, "b.py": SIMPLE},
                              exclusions=["a.py", "zzz*.py"])
        self.assertEqual(out["verdict"], "clean")
        self.assertEqual(out["excluded_files"], ["a.py"])
        self.assertEqual(out["unused_exclusions"], ["zzz*.py"])
        self.assertIn("1 functions in 1 files (1 excluded)",
                      out["denominator"])

    def test_identity_stable_across_line_moves(self):
        moved = "\n\n\n" + BRANCHY
        a = scan_complexity({"m.py": BRANCHY})["hotspots"][0]["id"]
        b = scan_complexity({"m.py": moved})["hotspots"][0]["id"]
        self.assertEqual(a, b)


class RatchetTest(unittest.TestCase):
    def _baseline(self, sources):
        return make_baseline(scan_complexity(sources), recorded_at=NOW)

    def test_new_hotspot_regresses_despite_falling_total(self):
        base = self._baseline({"a.py": BRANCHY, "b.py": BRANCHY})
        now_scan = scan_complexity({"a.py": SIMPLE, "c.py": BRANCHY})
        out = check_ratchet(now_scan, base, now=NOW)
        self.assertEqual(out["verdict"], "regression")
        self.assertTrue(any("new hotspot c.py:f" in r
                            for r in out["regressions"]))
        self.assertLess(out["hotspots_now"], out["hotspots_baseline"])

    def test_worsened_known_hotspot_regresses(self):
        base = self._baseline({"a.py": BRANCHY})
        worse = BRANCHY + "    if x == 99:\n        return 99\n"
        # insert before final return-less tail: still same function
        out = check_ratchet(scan_complexity({"a.py": worse}), base,
                            now=NOW)
        self.assertEqual(out["verdict"], "regression")
        self.assertTrue(any("worsened hotspot a.py:f" in r
                            for r in out["regressions"]))

    def test_same_or_better_ok_and_stale_named(self):
        base = self._baseline({"a.py": BRANCHY})
        ok = check_ratchet(scan_complexity({"a.py": SIMPLE}), base,
                           now=NOW)
        self.assertEqual(ok["verdict"], "ratchet_ok")
        stale = check_ratchet(scan_complexity({"a.py": SIMPLE}), base,
                              now=NOW + 200 * 86400)
        self.assertTrue(any("stale_baseline" in r
                            for r in stale["regressions"]))
        future = check_ratchet(scan_complexity({"a.py": SIMPLE}), base,
                               now=NOW - 86400)
        self.assertTrue(any("future" in r for r in future["regressions"]))

    def test_loosening_and_exclusion_widening_refused(self):
        base = self._baseline({"a.py": BRANCHY})
        loose = scan_complexity({"a.py": BRANCHY},
                                thresholds={"cyclomatic": 99})
        out = check_ratchet(loose, base, now=NOW)
        self.assertTrue(any("threshold loosened" in r
                            for r in out["regressions"]))
        wide = scan_complexity({"a.py": BRANCHY, "b.py": SIMPLE},
                               exclusions=["a.py"])
        out = check_ratchet(wide, base, now=NOW)
        self.assertTrue(any("exclusion widening" in r
                            for r in out["regressions"]))

    def test_unknown_scan_cannot_ratchet(self):
        base = self._baseline({"a.py": BRANCHY})
        out = check_ratchet(scan_complexity({"a.py": "def f(:\n"}),
                            base, now=NOW)
        self.assertEqual(out["verdict"], "unknown")

    def test_transition_tighten_only(self):
        old = self._baseline({"a.py": BRANCHY})
        shrunk = make_baseline(scan_complexity({"a.py": SIMPLE}),
                               recorded_at=NOW + 10)
        self.assertEqual(validate_baseline_transition(old, shrunk)
                         ["verdict"], "transition_ok")
        blessed = self._baseline({"a.py": BRANCHY, "b.py": BRANCHY})
        out = validate_baseline_transition(old, blessed)
        self.assertEqual(out["verdict"], "transition_refused")
        self.assertTrue(any("blessed" in p for p in out["problems"]))
        loose = make_baseline(
            scan_complexity({"a.py": BRANCHY},
                            thresholds={"cyclomatic": 99}),
            recorded_at=NOW + 10)
        out = validate_baseline_transition(old, loose)
        self.assertTrue(any("loosened" in p for p in out["problems"]))


if __name__ == "__main__":
    unittest.main()
