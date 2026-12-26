"""Workshop 21 seed faults: production asserts must go red, named
exemptions green, and a new site must regress despite a falling total."""

import unittest

from nomorals.agents.assert_ratchet import (
    check_ratchet,
    make_baseline,
    scan_asserts,
    validate_baseline_transition,
)

NOW = 1_800_000_000.0


def scan(text, path="nomorals/core/thing.py", **kw):
    return scan_asserts({path: text}, **kw)


class ScanTests(unittest.TestCase):
    def test_seeded_guard_assert_red_raise_green(self):
        red = scan("def f(x):\n    assert x > 0, 'positive'\n")
        self.assertEqual(red["verdict"], "asserts_found")
        self.assertEqual(red["sites"][0]["kind"], "guard_assert")
        self.assertTrue(red["sites"][0]["has_message"])
        green = scan(
            "def f(x):\n    if x <= 0:\n        raise ValueError('positive')\n"
            "    assert True\n"
        )
        # assert True is still a site; a module with no asserts at all
        # is no_assert_sites, never silently clean.
        self.assertEqual(green["sites"][0]["kind"], "constant_assert")
        none = scan("def f(x):\n    return x\n")
        self.assertEqual(none["verdict"], "no_assert_sites")
        self.assertEqual(none["denominator"]["files_scanned"], 1)

    def test_tuple_assert_never_fails_named(self):
        result = scan("def f(x):\n    assert (x > 0, 'positive')\n")
        self.assertEqual(result["sites"][0]["kind"], "tuple_assert")
        self.assertEqual(result["sites"][0]["tuple_length"], 2)

    def test_constant_and_false(self):
        result = scan("assert 1\ndef f():\n    assert False, 'unreachable'\n")
        kinds = [s["kind"] for s in result["sites"]]
        self.assertEqual(kinds, ["constant_assert", "assert_false"])
        self.assertEqual(result["sites"][0]["qualname"], "<module>")

    def test_side_effect_call_vanishes_under_optimize(self):
        result = scan("def f(db, row):\n    assert db.save(row)\n")
        site = result["sites"][0]
        self.assertEqual(site["kind"], "side_effect_assert")
        self.assertEqual(site["call_in"], "test")
        msg = scan("def f(x):\n    assert x, describe(x)\n")
        self.assertEqual(msg["sites"][0]["call_in"], "message")

    def test_isinstance_narrowing_named(self):
        result = scan("def f(x):\n    assert isinstance(x, str)\n")
        self.assertTrue(result["sites"][0]["isinstance_narrowing"])

    def test_test_files_exempt_counted_and_opt_in(self):
        sources = {"tests/test_thing.py": "def test_f():\n    assert 1 == 1\n"}
        result = scan_asserts(sources)
        self.assertEqual(result["verdict"], "clean")
        self.assertEqual(result["denominator"]["exempt_test_sites"], 1)
        included = scan_asserts(sources, include_test_files=True)
        self.assertEqual(included["verdict"], "asserts_found")

    def test_debug_and_type_checking_guards_exempt_else_flagged(self):
        text = (
            "from typing import TYPE_CHECKING\n"
            "if __debug__:\n    assert check()\n"
            "else:\n    assert fallback_ok\n"
            "if TYPE_CHECKING:\n    assert narrowed\n"
        )
        result = scan(text)
        self.assertEqual(result["denominator"]["exempt_debug_guarded"], 1)
        self.assertEqual(result["denominator"]["exempt_type_checking"], 1)
        self.assertEqual([s["kind"] for s in result["sites"]], ["guard_assert"])

    def test_identity_stable_across_line_moves(self):
        a = scan("def f(x):\n    assert x\n")
        b = scan("\n\n\ndef f(x):\n    assert x\n")
        self.assertEqual(a["sites"][0]["id"], b["sites"][0]["id"])
        self.assertNotEqual(a["sites"][0]["line"], b["sites"][0]["line"])

    def test_exclusions_counted_unused_named_all_excluded_unknown(self):
        result = scan_asserts(
            {"nomorals/a.py": "assert x\n", "nomorals/b.py": "assert y\n"},
            exclusions=("nomorals/a.py", "nomorals/nope.py"),
        )
        self.assertEqual(result["denominator"]["excluded_files"], 1)
        self.assertEqual(result["unused_exclusions"], ["nomorals/nope.py"])
        self.assertEqual(len(result["sites"]), 1)
        all_out = scan_asserts({"nomorals/a.py": "assert x\n"},
                                exclusions=("nomorals/",))
        self.assertEqual(all_out["verdict"], "unknown")

    def test_garbage_and_empty_and_parse(self):
        self.assertEqual(scan_asserts({})["verdict"], "no_sources")
        self.assertEqual(scan_asserts("nope")["verdict"], "bad_input")
        bad = scan_asserts({"a.py": "assert x\n"}, exclusions="a.py")
        self.assertEqual((bad["verdict"], bad["field"]), ("bad_input", "exclusions"))
        bad2 = scan_asserts({"a.py": 3})
        self.assertEqual(bad2["verdict"], "bad_input")
        bad3 = scan_asserts({"a.py": "assert x\n"}, include_test_files="yes")
        self.assertEqual(bad3["field"], "include_test_files")
        parse = scan("def broken(:\n")
        self.assertEqual(parse["verdict"], "unknown")
        self.assertEqual(parse["unknown_files"], ["nomorals/core/thing.py"])


class RatchetTests(unittest.TestCase):
    def _baseline(self, text="def f(x):\n    assert x\n    assert x > 1\n"):
        return make_baseline(scan(text), recorded_at=NOW)

    def test_new_site_regresses_despite_falling_total(self):
        baseline = self._baseline()
        self.assertEqual(baseline["total"], 2)
        # One old site removed, one different site added: total falls
        # from 2 to 2... use a smaller scan with a new qualname.
        current = scan("def g(x):\n    assert x\n")
        result = check_ratchet(current, baseline, now=NOW + 60)
        self.assertEqual(result["verdict"], "regression")
        self.assertEqual(len(result["new_sites"]), 1)
        self.assertLess(result["total"], result["baseline_total"])

    def test_same_sites_ok_removed_ok(self):
        baseline = self._baseline()
        same = scan("def f(x):\n    assert x\n    assert x > 1\n")
        self.assertEqual(check_ratchet(same, baseline, now=NOW)["verdict"],
                         "ratchet_ok")
        fewer = scan("def f(x):\n    assert x\n")
        result = check_ratchet(fewer, baseline, now=NOW)
        self.assertEqual(result["verdict"], "ratchet_ok")
        self.assertEqual(len(result["removed_sites"]), 1)

    def test_exclusion_widening_and_stale_and_future(self):
        baseline = self._baseline()
        widened = scan_asserts(
            {"nomorals/core/thing.py": "def f(x):\n    assert x\n"},
            exclusions=("nomorals/other.py",),
        )
        result = check_ratchet(widened, baseline, now=NOW)
        self.assertEqual(result["verdict"], "regression")
        self.assertEqual(result["widened_exclusions"], ["nomorals/other.py"])
        same = scan("def f(x):\n    assert x\n    assert x > 1\n")
        stale = check_ratchet(same, baseline, now=NOW + 200 * 86400)
        self.assertEqual(stale["verdict"], "stale_baseline")
        future = check_ratchet(same, baseline, now=NOW - 86400)
        self.assertEqual(future["verdict"], "stale_baseline")

    def test_unknown_scan_cannot_ratchet_and_garbage_baseline(self):
        baseline = self._baseline()
        unknown = scan("def broken(:\n")
        self.assertEqual(check_ratchet(unknown, baseline, now=NOW)["verdict"],
                         "unknown")
        bad = check_ratchet(scan("assert x\n"), {"sites": "nope"}, now=NOW)
        self.assertEqual(bad["verdict"], "bad_input")
        self.assertEqual(make_baseline(unknown, recorded_at=NOW)["verdict"],
                         "bad_input")

    def test_transition_tighten_only_blessing_refused(self):
        old = self._baseline()
        fewer = make_baseline(scan("def f(x):\n    assert x\n"),
                              recorded_at=NOW + 60)
        self.assertEqual(validate_baseline_transition(old, fewer)["verdict"],
                         "transition_ok")
        blessed = make_baseline(scan("def g(x):\n    assert x\n"),
                                recorded_at=NOW + 60)
        refused = validate_baseline_transition(old, blessed)
        self.assertEqual(refused["verdict"], "transition_refused")
        self.assertEqual(len(refused["blessed_sites"]), 1)
        widened = dict(fewer, exclusions=["nomorals/x.py"])
        self.assertEqual(validate_baseline_transition(old, widened)["verdict"],
                         "transition_refused")


if __name__ == "__main__":
    unittest.main()
