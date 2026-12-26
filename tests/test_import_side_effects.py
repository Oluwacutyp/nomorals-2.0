"""Workshop 20: import-time side-effect ratchet seed faults."""
import unittest

from nomorals.agents.import_side_effects import (
    check_ratchet, make_baseline, scan_import_side_effects,
    validate_baseline_transition)


def scan(src, **kw):
    return scan_import_side_effects({"m.py": src}, **kw)


class ImportSideEffects(unittest.TestCase):
    def test_seeded_print_red_clean_green(self):
        r = scan("print('boot')\n")
        self.assertEqual(r["verdict"], "side_effects_found")
        self.assertEqual(r["sites"][0]["kind"], "effectful_call")
        r = scan("import re\nP = re.compile('x')\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["counts"]["exempt_calls"], 1)

    def test_assigned_effectful_flagged(self):
        r = scan("DATA = open('f').read()\n")
        self.assertEqual([s["detail"] for s in r["sites"]], ["open"])
        r = scan("import requests\nR = requests.get('http://x')\n")
        self.assertEqual(r["sites"][0]["detail"], "requests.get")

    def test_function_body_deferred(self):
        r = scan("def f():\n    print('x')\n    return open('y')\n")
        self.assertEqual(r["verdict"], "no_top_level_calls")
        self.assertEqual(r["counts"]["deferred_bodies"], 1)

    def test_main_guard_deferred_else_scanned(self):
        r = scan("if __name__ == '__main__':\n    print('x')\n")
        self.assertEqual(r["verdict"], "no_top_level_calls")
        self.assertEqual(r["counts"]["main_guard_bodies"], 1)
        r = scan("if __name__ == '__main__':\n    pass\nelse:\n"
                 "    print('imported')\n")
        self.assertEqual(r["verdict"], "side_effects_found")

    def test_discarded_unknown_call_flagged_assigned_unknown_named(self):
        r = scan("register_everything()\n")
        self.assertEqual(r["sites"][0]["kind"],
                         "discarded_top_level_call")
        r = scan("X = compute()\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["unknown_calls"], ["compute"])
        self.assertEqual(r["sites"], [])

    def test_env_freeze_and_mutations(self):
        r = scan("import os\nH = os.getenv('HOME')\n")
        self.assertEqual(r["sites"][0]["kind"], "env_freeze")
        r = scan("import os\nH = os.environ['HOME']\n")
        self.assertEqual(r["sites"][0]["kind"], "env_freeze")
        r = scan("import os\nos.environ['X'] = '1'\n")
        self.assertEqual(r["sites"][0]["kind"], "environ_mutation")
        r = scan("import sys\nsys.path.append('/x')\n")
        self.assertEqual(r["sites"][0]["kind"], "path_mutation")

    def test_alias_and_from_import(self):
        r = scan("import subprocess as sp\nsp.run(['x'])\n")
        self.assertEqual(r["sites"][0]["detail"], "subprocess.run")
        r = scan("from os import system\nsystem('x')\n")
        self.assertEqual(r["sites"][0]["detail"], "os.system")

    def test_class_body_and_default_arg_execute(self):
        r = scan("class C:\n    print('class body')\n")
        self.assertEqual(r["sites"][0]["qualname"], "C")
        r = scan("def f(x=open('y')):\n    pass\n")
        self.assertEqual(r["sites"][0]["kind"], "effectful_call")
        r = scan("@register()\ndef f():\n    pass\n")
        self.assertEqual(r["sites"][0]["kind"],
                         "discarded_top_level_call")

    def test_conditional_and_try_bodies_scanned(self):
        r = scan("import os\nif os.name:\n    print('x')\n")
        self.assertEqual(r["verdict"], "side_effects_found")
        r = scan("try:\n    print('x')\nexcept Exception:\n    pass\n")
        self.assertEqual(r["verdict"], "side_effects_found")

    def test_shadowed_root_skipped_counted(self):
        r = scan("open = lambda p: p\nX = open('f')\n")
        self.assertEqual(r["counts"]["shadowed_skipped"], 1)
        self.assertEqual(r["sites"], [])

    def test_path_write_attr_and_get_logger_exempt(self):
        r = scan("from pathlib import Path\n"
                 "Path('x').write_text('y')\n")
        self.assertEqual(r["sites"][0]["kind"], "effectful_call")
        r = scan("import logging\nlog = logging.getLogger(__name__)\n")
        self.assertEqual(r["verdict"], "clean")

    def test_garbage_empty_parse_all_excluded(self):
        self.assertEqual(scan_import_side_effects("x")["verdict"],
                         "bad_input")
        self.assertEqual(scan("print(1)\n", exclusions="m.py")
                         ["verdict"], "bad_input")
        self.assertEqual(scan_import_side_effects({})["verdict"],
                         "no_sources")
        r = scan("def broken(:\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertTrue(r["parse_errors"])
        r = scan("print(1)\n", exclusions=["m.py", "nope.py"])
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["unused_exclusions"], ["nope.py"])
        self.assertEqual(r["counts"]["files_excluded"], 1)

    def test_identity_stable_across_line_moves(self):
        a = scan("print('x')\n")["sites"][0]["id"]
        b = scan("\n\n\nprint('x')\n")["sites"][0]["id"]
        self.assertEqual(a, b)

    def test_ratchet_falling_total_still_regresses(self):
        base = make_baseline(
            scan("print(1)\nprint(2)\n"), recorded_at=1000.0)
        now = scan("print(1)\nimport os\nos.system('x')\n")
        # same count, one new site identity (kind ordinal differs)
        r = check_ratchet(now, base, now_s=2000.0)
        self.assertEqual(r["verdict"], "regression")
        ok = check_ratchet(scan("print(1)\n"), base, now_s=2000.0)
        self.assertEqual(ok["verdict"], "ok")

    def test_ratchet_stale_future_widening_unknown(self):
        base = make_baseline(scan("print(1)\n"), recorded_at=1000.0)
        self.assertEqual(check_ratchet(scan("print(1)\n"), base,
                                       now_s=500.0)["verdict"],
                         "stale_baseline")
        self.assertEqual(check_ratchet(
            scan("print(1)\n"), base,
            now_s=1000.0 + 91 * 24 * 3600)["verdict"], "stale_baseline")
        widened = scan_import_side_effects(
            {"a.py": "print(1)\n", "b.py": "print(2)\n"},
            exclusions=["b.py"])
        self.assertEqual(check_ratchet(widened, base, now_s=2000.0)
                         ["verdict"], "regression")
        self.assertEqual(check_ratchet(scan("X = compute()\n"), base,
                                       now_s=2000.0)["verdict"],
                         "unknown_scan")

    def test_transition_tighten_only(self):
        old = make_baseline(scan("print(1)\n"), recorded_at=1000.0)
        blessed = make_baseline(scan("print(1)\nprint(2)\n"),
                                recorded_at=2000.0)
        self.assertEqual(validate_baseline_transition(old, blessed)
                         ["verdict"], "refused")
        tighter = make_baseline(scan("X = 1\n"), recorded_at=2000.0)
        self.assertEqual(validate_baseline_transition(old, tighter)
                         ["verdict"], "ok")


if __name__ == "__main__":
    unittest.main()
