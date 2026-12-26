"""Seed-fault tests for the debug-output ratchet (workshop 26)."""

import unittest

from nomorals.agents.debug_output import (
    check_ratchet,
    scan_debug_output,
    validate_baseline_transition,
)


def scan(text, path="nomorals/core/thing.py", **kw):
    return scan_debug_output({path: text}, **kw)


class DebugOutputTests(unittest.TestCase):
    def test_seeded_print_red_logging_green(self):
        red = scan("def f(x):\n    print(x)\n")
        self.assertEqual(red["verdict"], "debug_output_found")
        self.assertEqual(red["by_kind"], {"print_call": 1})
        green = scan("import logging\nlog = logging.getLogger(__name__)\ndef f(x):\n    log.info('%s', x)\n")
        self.assertEqual(green["verdict"], "clean")
        self.assertIn("1 files scanned", green["denominator"])

    def test_breakpoint_and_pdb_flagged_even_on_cli(self):
        result = scan("import pdb\ndef f():\n    breakpoint()\n    pdb.set_trace()\n",
                      path="nomorals/cmdline/commands/x.py")
        self.assertEqual(result["by_kind"], {"breakpoint_call": 1, "pdb_call": 1})

    def test_cli_print_counted_not_flagged(self):
        result = scan("def f():\n    print('hi')\n", path="nomorals/cmdline/commands/x.py")
        self.assertEqual(result["verdict"], "clean")
        self.assertEqual(result["counts"]["cli_surface"], 1)

    def test_main_guard_exempt_else_scanned(self):
        text = ("if __name__ == '__main__':\n    print('run')\n"
                 "else:\n    print('imported')\n")
        result = scan(text)
        self.assertEqual(result["counts"]["main_guard"], 1)
        self.assertEqual(len(result["sites"]), 1)

    def test_stdout_stderr_write_and_aliases(self):
        text = ("import sys as s\nfrom sys import stdout\n"
                 "def f():\n    s.stdout.write('x')\n    stdout.write('y')\n"
                 "    s.stderr.writelines(['z'])\n")
        result = scan(text)
        self.assertEqual(result["by_kind"], {"stdout_write": 2, "stderr_write": 1})

    def test_pprint_aliases(self):
        text = ("import pprint as pp\nfrom pprint import pprint\n"
                 "def f(x):\n    pp.pprint(x)\n    pprint(x)\n")
        self.assertEqual(scan(text)["by_kind"], {"pprint_call": 2})

    def test_print_file_targets(self):
        text = ("import sys, io\ndef f():\n    print('a', file=sys.stderr)\n"
                 "    print('b', file=io.StringIO())\n")
        result = scan(text)
        self.assertEqual(len(result["sites"]), 1)
        self.assertEqual(result["sites"][0]["detail"], "print(file=sys.stderr)")
        self.assertEqual(result["counts"]["redirected"], 1)

    def test_print_kwargs_unknown_never_clean(self):
        result = scan("def f(kw):\n    print('x', **kw)\n")
        self.assertEqual(result["verdict"], "unknown")
        self.assertEqual(result["counts"]["unknown_kwargs"], 1)

    def test_shadowed_print_counted_not_flagged(self):
        text = ("def f(print):\n    print('x')\n"
                 "def g():\n    print('y')\n")
        result = scan(text)
        self.assertEqual(result["counts"]["shadowed"], 1)
        self.assertEqual([s["qualname"] for s in result["sites"]], ["g"])

    def test_unknown_receiver_never_guessed(self):
        result = scan("def f(obj):\n    obj.print('x')\n    obj.write('y')\n")
        self.assertEqual(result["verdict"], "clean")
        self.assertEqual(result["counts"]["unknown_receiver"], 2)

    def test_test_files_exempt_opt_in(self):
        text = "def test_x():\n    print('x')\n"
        exempt = scan(text, path="tests/test_thing.py")
        self.assertEqual(exempt["counts"]["test_exempt"], 1)
        self.assertEqual(exempt["verdict"], "unknown")  # nothing scanned
        opted = scan(text, path="tests/test_thing.py", include_test_files=True)
        self.assertEqual(opted["verdict"], "debug_output_found")

    def test_identity_stable_across_line_moves(self):
        a = scan("def f():\n    print(1)\n")["sites"][0]["identity"]
        b = scan("\n\n\ndef f():\n    print(1)\n")["sites"][0]["identity"]
        self.assertEqual(a, b)

    def test_garbage_empty_parse(self):
        self.assertEqual(scan_debug_output("nope")["verdict"], "bad_input")
        self.assertEqual(scan_debug_output({})["verdict"], "no_sources")
        bad = scan("def f(:\n")
        self.assertEqual(bad["verdict"], "unknown")
        self.assertTrue(bad["parse_errors"])

    def test_exclusions_counted_unused_named(self):
        result = scan_debug_output(
            {"nomorals/a.py": "print(1)\n", "nomorals/b.py": "print(2)\n"},
            exclusions=["nomorals/a.py", "nomorals/nope.py"])
        self.assertEqual(result["counts"]["excluded_files"], 1)
        self.assertEqual(result["unused_exclusions"], ["nomorals/nope.py"])
        self.assertEqual(len(result["sites"]), 1)

    def test_ratchet_new_site_regresses_despite_falling_total(self):
        baseline = {"sites": ["nomorals/core/thing.py:f:print_call#1",
                              "nomorals/core/thing.py:g:print_call#1"],
                    "exclusions": [], "recorded_at": "2026-12-20"}
        result = scan("def h():\n    print(1)\n")
        verdict = check_ratchet(result, baseline, today="2026-12-26")
        self.assertEqual(verdict["verdict"], "regression")
        self.assertEqual(len(verdict["new_sites"]), 1)
        self.assertEqual(len(verdict["removed_sites"]), 2)

    def test_ratchet_ok_stale_and_unknown(self):
        baseline = {"sites": ["nomorals/core/thing.py:f:print_call#1"],
                    "exclusions": [], "recorded_at": "2026-01-01"}
        result = scan("def f():\n    print(1)\n")
        self.assertEqual(check_ratchet(result, baseline, today="2026-12-26")["verdict"],
                         "stale_baseline")
        fresh = dict(baseline, recorded_at="2026-12-20")
        self.assertEqual(check_ratchet(result, fresh, today="2026-12-26")["verdict"], "ok")
        unknown = scan("def f(:\n")
        self.assertEqual(check_ratchet(unknown, fresh)["verdict"], "unknown")

    def test_transition_tighten_only(self):
        old = {"sites": ["a"], "exclusions": [], "recorded_at": "2026-12-20"}
        blessed = {"sites": ["a", "b"], "exclusions": [], "recorded_at": "2026-12-21"}
        self.assertEqual(validate_baseline_transition(old, blessed)["verdict"], "refused")
        widened = {"sites": [], "exclusions": ["x/"], "recorded_at": "2026-12-21"}
        self.assertEqual(validate_baseline_transition(old, widened)["verdict"], "refused")
        tighter = {"sites": [], "exclusions": [], "recorded_at": "2026-12-21"}
        self.assertEqual(validate_baseline_transition(old, tighter)["verdict"], "ok")


if __name__ == "__main__":
    unittest.main()
