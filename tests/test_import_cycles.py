import unittest

from nomorals.agents.import_cycles import check_ratchet, scan_import_cycles


def kinds(result):
    return [s["kind"] for s in result["sites"]]


class ImportCycleTests(unittest.TestCase):
    def test_top_level_cycle_red_dag_green(self):
        bad = scan_import_cycles({
            "pkg/a.py": "import pkg.b\n",
            "pkg/b.py": "import pkg.a\n",
        })
        self.assertEqual(kinds(bad), ["top_level_cycle"])
        self.assertEqual(bad["sites"][0]["members"], ["pkg.a", "pkg.b"])
        good = scan_import_cycles({
            "pkg/a.py": "import pkg.b\n",
            "pkg/b.py": "import os\n",
        })
        self.assertEqual(good["verdict"], "acyclic")
        self.assertTrue(good["ok"])
        self.assertEqual(good["denominator"]["external_imports"], 1)

    def test_three_node_and_two_separate_cycles(self):
        r = scan_import_cycles({
            "p/a.py": "import p.b\n", "p/b.py": "import p.c\n",
            "p/c.py": "import p.a\n",
            "q/x.py": "import q.y\n", "q/y.py": "import q.x\n",
            "q/z.py": "import p.a\n",
        })
        self.assertEqual(kinds(r), ["top_level_cycle", "top_level_cycle"])
        self.assertEqual(r["modules"], 6)

    def test_deferred_breaker_counted_not_flagged(self):
        r = scan_import_cycles({
            "pkg/a.py": "import pkg.b\n",
            "pkg/b.py": "def f():\n    import pkg.a\n    return pkg.a\n",
        })
        self.assertEqual(r["verdict"], "acyclic")
        self.assertEqual(r["broken_cycles"], [["pkg.a", "pkg.b"]])
        self.assertEqual(r["denominator"]["edges"]["deferred"], 1)

    def test_type_checking_counted_not_flagged(self):
        r = scan_import_cycles({
            "pkg/a.py": "import pkg.b\n",
            "pkg/b.py": "from typing import TYPE_CHECKING\n"
                        "if TYPE_CHECKING:\n    import pkg.a\n",
        })
        self.assertEqual(r["verdict"], "acyclic")
        self.assertEqual(r["denominator"]["edges"]["type_only"], 1)
        # else-branch of TYPE_CHECKING still runs at load
        bad = scan_import_cycles({
            "pkg/a.py": "import pkg.b\n",
            "pkg/b.py": "if TYPE_CHECKING:\n    pass\nelse:\n    import pkg.a\n",
        })
        self.assertEqual(kinds(bad), ["top_level_cycle"])

    def test_conditional_cycle_named_separately(self):
        r = scan_import_cycles({
            "pkg/a.py": "import pkg.b\n",
            "pkg/b.py": "try:\n    import pkg.a\n"
                        "except ImportError:\n    pkg = None\n",
        })
        self.assertEqual(kinds(r), ["conditional_cycle"])
        # try catching an unrelated error does not soften the edge
        bad = scan_import_cycles({
            "pkg/a.py": "import pkg.b\n",
            "pkg/b.py": "try:\n    import pkg.a\n"
                        "except ValueError:\n    pass\n",
        })
        self.assertEqual(kinds(bad), ["top_level_cycle"])

    def test_self_import_top_vs_deferred(self):
        bad = scan_import_cycles({"pkg/a.py": "import pkg.a\n"})
        self.assertEqual(kinds(bad), ["self_import"])
        good = scan_import_cycles(
            {"pkg/a.py": "def f():\n    import pkg.a\n"})
        self.assertEqual(good["verdict"], "acyclic")

    def test_relative_and_from_imports(self):
        r = scan_import_cycles({
            "pkg/__init__.py": "",
            "pkg/a.py": "from . import b\n",
            "pkg/b.py": "from pkg.a import thing\n",
        })
        self.assertEqual(kinds(r), ["top_level_cycle"])
        self.assertEqual(r["sites"][0]["members"], ["pkg.a", "pkg.b"])
        up = scan_import_cycles({
            "pkg/sub/a.py": "from .. import b\n",
            "pkg/b.py": "import pkg.sub.a\n",
        })
        self.assertEqual(kinds(up), ["top_level_cycle"])

    def test_package_init_cycle(self):
        r = scan_import_cycles({
            "pkg/__init__.py": "from . import a\n",
            "pkg/a.py": "import pkg\n",
        })
        self.assertEqual(kinds(r), ["top_level_cycle"])
        self.assertEqual(r["sites"][0]["members"], ["pkg", "pkg.a"])

    def test_class_body_import_is_top_level(self):
        r = scan_import_cycles({
            "pkg/a.py": "class C:\n    import pkg.b\n",
            "pkg/b.py": "import pkg.a\n",
        })
        self.assertEqual(kinds(r), ["top_level_cycle"])

    def test_dynamic_literal_top_vs_deferred_and_unproven(self):
        bad = scan_import_cycles({
            "pkg/a.py": "import importlib\nimportlib.import_module('pkg.b')\n",
            "pkg/b.py": "import pkg.a\n",
        })
        self.assertEqual(kinds(bad), ["top_level_cycle"])
        good = scan_import_cycles({
            "pkg/a.py": "def f():\n    return __import__('pkg.b')\n",
            "pkg/b.py": "import pkg.a\n",
        })
        self.assertEqual(good["verdict"], "acyclic")
        unknown = scan_import_cycles({
            "pkg/a.py": "import importlib\nimportlib.import_module(name)\n",
            "pkg/b.py": "import os\n",
        })
        self.assertEqual(unknown["verdict"], "unknown")
        self.assertFalse(unknown["ok"])

    def test_identity_stable_across_line_moves_and_edge_adds(self):
        one = scan_import_cycles({"p/a.py": "import p.b\n",
                                  "p/b.py": "import p.a\n"})
        two = scan_import_cycles({
            "p/a.py": "\n\n# moved\nimport p.b\nimport p.b\n",
            "p/b.py": "x = 1\nimport p.a\n"})
        self.assertEqual([s["identity"] for s in one["sites"]],
                         [s["identity"] for s in two["sites"]])

    def test_unknowns_block_clean(self):
        parse = scan_import_cycles({"p/a.py": "def broken(:\n",
                                    "p/b.py": "import os\n"})
        self.assertEqual(parse["verdict"], "unknown")
        dup = scan_import_cycles({"p/a.py": "import os\n",
                                  "p/a/__init__.py": "import os\n"})
        self.assertEqual(dup["verdict"], "unknown")
        past = scan_import_cycles({"a.py": "from .. import b\n",
                                   "b.py": "import os\n"})
        self.assertEqual(past["verdict"], "unknown")
        nonpy = scan_import_cycles({"p/a.py": "import os\n",
                                    "notes.md": "hi\n"})
        self.assertEqual(nonpy["verdict"], "unknown")

    def test_garbage_empty_no_modules(self):
        self.assertEqual(scan_import_cycles("nope")["verdict"], "bad_input")
        self.assertEqual(scan_import_cycles({"a.py": 3})["verdict"],
                         "bad_input")
        self.assertEqual(scan_import_cycles({})["verdict"], "no_sources")
        self.assertEqual(
            scan_import_cycles({"tests/test_a.py": "import os\n"},
                               exempt_tests=True)["verdict"], "unknown")

    def test_test_exemption_opt_in_and_exclusions(self):
        src = {"pkg/a.py": "import pkg.b\n", "pkg/b.py": "import os\n",
               "tests/test_b.py": "import pkg.a\n"}
        # test module importing pkg.a does not cycle with a->b alone;
        # make the cycle through the test file explicit:
        src["pkg/b.py"] = "import tests.test_b\n"
        flagged = scan_import_cycles(src)
        self.assertEqual(kinds(flagged), ["top_level_cycle"])
        exempt = scan_import_cycles(src, exempt_tests=True)
        self.assertEqual(exempt["verdict"], "acyclic")
        self.assertEqual(exempt["exempt"], ["tests/test_b.py"])
        excl = scan_import_cycles(src, exclusions=["pkg/b.py", "nope.py"])
        self.assertEqual(excl["verdict"], "acyclic")
        self.assertEqual(excl["unused_exclusions"], ["nope.py"])

    def test_ratchet_tighten_only_falling_total(self):
        before = scan_import_cycles({
            "p/a.py": "import p.b\n", "p/b.py": "import p.a\n",
            "p/c.py": "import p.d\n", "p/d.py": "import p.c\n"})
        baseline = [s["identity"] for s in before["sites"]]
        after = scan_import_cycles({
            "p/a.py": "import os\n", "p/b.py": "import os\n",
            "p/c.py": "import p.d\n", "p/d.py": "import p.c\n",
            "p/e.py": "import p.f\n", "p/f.py": "import p.e\n"})
        r = check_ratchet(baseline, after)
        self.assertEqual(r["verdict"], "regression")  # same total, new site
        self.assertEqual(len(r["new"]), 1)
        self.assertEqual(len(r["stale"]), 1)
        ok = check_ratchet({"identities": baseline}, before)
        self.assertTrue(ok["ok"])
        unknown = check_ratchet(baseline, scan_import_cycles({}))
        self.assertEqual(unknown["verdict"], "unknown")
        self.assertEqual(check_ratchet("x", before)["verdict"], "bad_input")


    def test_runtime_flag_import_still_top(self):
        r = scan_import_cycles({
            "pkg/a.py": "import pkg.b\n",
            "pkg/b.py": "import os\nif os.environ.get('X'):\n"
                        "    import pkg.a\n",
        })
        self.assertEqual(kinds(r), ["top_level_cycle"])

    def test_star_and_name_from_imports(self):
        r = scan_import_cycles({
            "pkg/__init__.py": "VALUE = 1\n",
            "pkg/a.py": "from pkg import VALUE\nfrom pkg.b import *\n",
            "pkg/b.py": "import pkg.a\n",
        })
        self.assertEqual(kinds(r), ["top_level_cycle"])
        self.assertEqual(r["sites"][0]["members"], ["pkg.a", "pkg.b"])

    def test_async_and_nested_deferred(self):
        r = scan_import_cycles({
            "pkg/a.py": "import pkg.b\n",
            "pkg/b.py": "async def f():\n    import pkg.a\n"
                        "class C:\n    def g(self):\n        import pkg.a\n",
        })
        self.assertEqual(r["verdict"], "acyclic")
        self.assertEqual(r["denominator"]["edges"]["deferred"], 2)

    def test_typing_attribute_type_checking(self):
        r = scan_import_cycles({
            "pkg/a.py": "import pkg.b\n",
            "pkg/b.py": "import typing\nif typing.TYPE_CHECKING:\n"
                        "    import pkg.a\n",
        })
        self.assertEqual(r["verdict"], "acyclic")

    def test_conditional_self_import_counted_not_flagged(self):
        r = scan_import_cycles({
            "pkg/a.py": "try:\n    import pkg.a\n"
                        "except ImportError:\n    pass\n"})
        self.assertEqual(r["verdict"], "acyclic")
        self.assertEqual(r["denominator"]["edges"]["conditional"], 1)

    def test_long_chain_no_recursion_limit(self):
        n = 1500
        src = {f"p/m{i}.py": (f"import p.m{i + 1}\n" if i + 1 < n
                               else "import os\n") for i in range(n)}
        r = scan_import_cycles(src)
        self.assertEqual(r["verdict"], "acyclic")
        self.assertEqual(r["modules"], n)
        src[f"p/m{n - 1}.py"] = "import p.m0\n"
        r = scan_import_cycles(src)
        self.assertEqual(kinds(r), ["top_level_cycle"])
        self.assertEqual(len(r["sites"][0]["members"]), n)

    def test_denominator_counts_every_edge_class(self):
        r = scan_import_cycles({
            "pkg/a.py": "import pkg.b\nimport os\n"
                        "def f():\n    import pkg.b\n",
            "pkg/b.py": "from typing import TYPE_CHECKING\n"
                        "if TYPE_CHECKING:\n    import pkg.a\n"
                        "try:\n    import pkg.c\n"
                        "except ImportError:\n    pass\n",
            "pkg/c.py": "import json\n",
        })
        self.assertEqual(r["verdict"], "acyclic")
        self.assertEqual(r["denominator"]["edges"],
                         {"top": 1, "deferred": 1, "type_only": 1,
                          "conditional": 1})
        self.assertEqual(r["denominator"]["external_imports"], 3)


if __name__ == "__main__":
    unittest.main()
