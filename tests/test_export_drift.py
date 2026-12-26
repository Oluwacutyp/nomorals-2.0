import unittest

from nomorals.agents.export_drift import ratchet, scan


def kinds(result):
    return sorted((f["kind"], f["name"]) for f in result["findings"])


class ExportDriftTests(unittest.TestCase):
    def test_missing_export_red_defined_green(self):
        bad = scan({"m.py": '__all__ = ["gone"]\n'})
        self.assertEqual(kinds(bad), [("missing_export", "gone")])
        good = scan({"m.py": '__all__ = ["f"]\ndef f():\n    pass\n'})
        self.assertEqual(good["status"], "clean")

    def test_duplicate_and_non_string(self):
        r = scan({"m.py": '__all__ = ["f", "f", 3]\ndef f():\n    pass\n'})
        self.assertEqual(kinds(r), [("duplicate_export", "f"),
                                    ("non_string_export", "3")])

    def test_private_vs_dunder(self):
        src = ('__all__ = ["_helper", "__version__"]\n'
               '_helper = 1\n__version__ = "1"\n')
        self.assertEqual(kinds(scan({"m.py": src})),
                         [("private_export", "_helper")])

    def test_unexported_public_def_class_only(self):
        src = ('__all__ = ["f"]\ndef f():\n    pass\n'
               'def helper():\n    pass\nclass Widget:\n    pass\n'
               'CONST = 1\ndef _priv():\n    pass\n')
        self.assertEqual(kinds(scan({"m.py": src})),
                         [("unexported_public", "Widget"),
                          ("unexported_public", "helper")])

    def test_no_all_counted_not_judged(self):
        r = scan({"m.py": "def f():\n    pass\n"})
        self.assertEqual(r["status"], "no_exports")
        self.assertEqual(r["counts"]["modules"], 1)

    def test_reexport_import_safe(self):
        src = '__all__ = ["join"]\nfrom os.path import join\n'
        self.assertEqual(scan({"m.py": src})["status"], "clean")

    def test_assignment_and_tuple_binding_safe(self):
        src = '__all__ = ["a", "b"]\na, b = 1, 2\n'
        self.assertEqual(scan({"m.py": src})["status"], "clean")

    def test_augassign_literal_extends(self):
        src = ('__all__ = ["f"]\n__all__ += ["g"]\n'
               'def f():\n    pass\ndef g():\n    pass\n')
        self.assertEqual(scan({"m.py": src})["status"], "clean")

    def test_dynamic_all_unknown_never_clean(self):
        for src in ('__all__ = list(NAMES)\n',
                    '__all__ = ["f"] + EXTRA\ndef f():\n    pass\n',
                    '__all__ += ["f"]\ndef f():\n    pass\n'):
            r = scan({"m.py": src})
            self.assertEqual(r["status"], "unknown", src)
            self.assertEqual(r["findings"], [])

    def test_star_import_supplies_missing_unknown(self):
        src = '__all__ = ["thing"]\nfrom other import *\n'
        r = scan({"m.py": src})
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["findings"], [])

    def test_module_getattr_supplies_missing_unknown(self):
        src = ('__all__ = ["thing"]\n'
               'def __getattr__(name):\n    raise AttributeError(name)\n')
        self.assertEqual(scan({"m.py": src})["status"], "unknown")

    def test_conditional_definition_unknown(self):
        src = ('__all__ = ["f"]\ntry:\n    from fast import f\n'
               'except ImportError:\n    pass\n')
        r = scan({"m.py": src})
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["findings"], [])

    def test_type_checking_import_conditional(self):
        src = ('__all__ = ["T"]\nfrom typing import TYPE_CHECKING\n'
               'if TYPE_CHECKING:\n    from x import T\n')
        self.assertEqual(scan({"m.py": src})["status"], "unknown")

    def test_last_literal_assignment_wins(self):
        src = ('__all__ = ["gone"]\n__all__ = ["f"]\n'
               'def f():\n    pass\n')
        self.assertEqual(scan({"m.py": src})["status"], "clean")

    def test_nested_def_does_not_define_export(self):
        src = ('__all__ = ["inner"]\ndef outer():\n'
               '    def inner():\n        pass\n')
        self.assertIn(("missing_export", "inner"),
                      kinds(scan({"m.py": src})))

    def test_walrus_module_vs_lambda_scope(self):
        good = '__all__ = ["x"]\nif (x := 1):\n    pass\n'
        self.assertEqual(scan({"m.py": good})["status"], "clean")
        bad = '__all__ = ["x"]\nf = lambda: (x := 1)\n'
        self.assertIn(("missing_export", "x"),
                      kinds(scan({"m.py": bad})))

    def test_identity_stable_across_line_moves(self):
        a = scan({"m.py": '__all__ = ["gone"]\n'})
        b = scan({"m.py": '\n\n\n__all__ = ["gone"]\n'})
        self.assertEqual([f["identity"] for f in a["findings"]],
                         [f["identity"] for f in b["findings"]])

    def test_garbage_empty_parse(self):
        self.assertEqual(scan("nope")["status"], "bad_input")
        self.assertEqual(scan({})["status"], "no_sources")
        self.assertEqual(scan({"m.py": "def (:"})["status"], "unknown")
        self.assertEqual(scan({"m.py": 3})["status"], "bad_input")

    def test_exempt_tests_blocks_clean(self):
        src = {"tests/test_m.py": '__all__ = ["gone"]\n',
               "m.py": '__all__ = ["f"]\ndef f():\n    pass\n'}
        r = scan(src, exempt_tests=True)
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["counts"]["exempt_tests"], 1)

    def test_exclusions_counted_unused_named(self):
        src = {"m.py": '__all__ = ["gone"]\n'}
        r = scan(src, exclusions=["m.py:missing_export:gone",
                                  "m.py:missing_export:nope"])
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["counts"]["excluded"], 1)
        self.assertEqual(r["unused_exclusions"],
                         ["m.py:missing_export:nope"])

    def test_ratchet_falling_total_new_site_regression(self):
        before = scan({"m.py": '__all__ = ["a", "b"]\n'})
        base = [f["identity"] for f in before["findings"]]
        after = scan({"m.py": '__all__ = ["c"]\n'})
        r = ratchet(after, base)
        self.assertEqual(r["status"], "regression")
        self.assertEqual(r["new"], ["m.py:missing_export:c"])
        self.assertEqual(len(r["stale"]), 2)

    def test_ratchet_unknown_and_bad_baseline(self):
        unknown = scan({"m.py": "__all__ = list(NAMES)\n"})
        self.assertEqual(ratchet(unknown, [])["status"], "unknown")
        clean = scan({"m.py": '__all__ = ["f"]\ndef f():\n    pass\n'})
        self.assertEqual(ratchet(clean, "m.py:x")["status"], "bad_input")
        self.assertEqual(ratchet(clean, [])["status"], "ok")

    def test_denominator_counts(self):
        src = {"a.py": '__all__ = ["f", "gone"]\ndef f():\n    pass\n',
               "b.py": "def g():\n    pass\n"}
        r = scan(src)
        self.assertEqual(r["counts"]["modules"], 2)
        self.assertEqual(r["counts"]["with_all"], 1)
        self.assertEqual(r["counts"]["exports"], 2)
        self.assertEqual(r["by_kind"], {"missing_export": 1})


if __name__ == "__main__":
    unittest.main()
