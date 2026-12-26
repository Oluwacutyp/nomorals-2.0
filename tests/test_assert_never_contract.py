import unittest

from nomorals.agents.assert_never_contract import KINDS, check_ratchet, scan

H = "from typing import assert_never\n"


def one(src, **kw):
    return scan({"m.py": H + src}, **kw)


def kinds(result):
    return [v["kind"] for v in result["violations"]]


class AssertNeverContract(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(len(KINDS), 7)

    def test_well_shaped_clean(self):
        r = one("def f(x):\n    return assert_never(x)\n")
        self.assertEqual((r["verdict"], r["denominator"], r["safe"]),
                         ("clean", 1, 1))

    def test_alias_marker(self):
        r = scan({"m.py": "from typing import assert_never as an\n"
                          "def f(x):\n    an(x)\n"})
        self.assertEqual(r["verdict"], "clean")

    def test_attribute_marker(self):
        r = scan({"m.py": "import typing\ndef f(x):\n"
                          "    typing.assert_never(x)\n"})
        self.assertEqual(r["verdict"], "clean")

    def test_typing_extensions(self):
        r = scan({"m.py": "from typing_extensions import assert_never\n"
                          "def f(x):\n    assert_never(x)\n"})
        self.assertEqual(r["verdict"], "clean")

    def test_local_alias(self):
        r = one("an = assert_never\ndef f(x):\n    an(x)\n")
        self.assertEqual(r["verdict"], "clean")

    def test_arity_zero(self):
        self.assertEqual(kinds(one("assert_never()\n")),
                         ["assert_never_arity"])

    def test_arity_two(self):
        self.assertEqual(kinds(one("assert_never(1, 2)\n")),
                         ["assert_never_arity"])

    def test_keyword_arg_positional_only(self):
        self.assertEqual(kinds(one("assert_never(arg=1)\n")),
                         ["assert_never_arity"])

    def test_keyword_unknown(self):
        self.assertEqual(kinds(one("assert_never(x=1)\n")),
                         ["assert_never_arity"])

    def test_starred_dynamic(self):
        r = one("def f(xs):\n    assert_never(*xs)\n")
        self.assertEqual((r["verdict"], r["dynamic_skipped"], r["safe"]),
                         ("clean", 1, 0))

    def test_kwargs_dynamic(self):
        r = one("def f(kw):\n    assert_never(**kw)\n")
        self.assertEqual(r["dynamic_skipped"], 1)

    def test_decorator(self):
        self.assertEqual(kinds(one("@assert_never\ndef f():\n    pass\n")),
                         ["assert_never_as_decorator"])

    def test_decorator_call(self):
        r = one("@assert_never(1)\ndef f():\n    pass\n")
        self.assertEqual(kinds(r), ["assert_never_as_decorator"])

    def test_annotation_param(self):
        r = one("def f(x: assert_never):\n    pass\n")
        self.assertEqual(kinds(r), ["assert_never_annotation"])

    def test_annotation_return(self):
        r = one("def f(x) -> assert_never:\n    pass\n")
        self.assertEqual(kinds(r), ["assert_never_annotation"])

    def test_annotation_string(self):
        r = one("def f(x: 'assert_never'):\n    pass\n")
        self.assertEqual(kinds(r), ["assert_never_annotation"])

    def test_subscript(self):
        self.assertEqual(kinds(one("x = assert_never[int]\n")),
                         ["assert_never_subscript"])

    def test_as_base(self):
        self.assertEqual(kinds(one("class C(assert_never):\n    pass\n")),
                         ["assert_never_as_base"])

    def test_isinstance(self):
        r = one("y = isinstance(1, assert_never)\n")
        self.assertEqual(kinds(r), ["assert_never_isinstance"])

    def test_issubclass_tuple(self):
        r = one("y = issubclass(int, (str, assert_never))\n")
        self.assertEqual(kinds(r), ["assert_never_isinstance"])

    def test_bare(self):
        self.assertEqual(kinds(one("print(assert_never)\n")),
                         ["bare_assert_never"])

    def test_nested_call_arg_judged(self):
        r = one("assert_never(assert_never())\n")
        self.assertEqual(kinds(r), ["assert_never_arity"])
        self.assertEqual(r["denominator"], 2)

    def test_foreign_outside_denominator(self):
        r = scan({"m.py": "from other import assert_never\n"
                          "assert_never()\n"})
        self.assertEqual((r["verdict"], r["denominator"],
                          r["foreign_markers"]), ("no_sites", 0, 1))

    def test_foreign_attribute(self):
        r = scan({"m.py": "import other\nother.assert_never()\n"})
        self.assertEqual(r["foreign_markers"], 1)

    def test_unimported_unknown(self):
        r = scan({"m.py": "assert_never(1)\n"})
        self.assertEqual(r["verdict"], "unknown")

    def test_shadowed_unknown(self):
        r = one("def assert_never(x):\n    pass\nassert_never(1)\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_conditional_import_unknown(self):
        r = scan({"m.py": "if True:\n    from typing import assert_never\n"
                          "assert_never(1)\n"})
        self.assertEqual(r["verdict"], "unknown")

    def test_parse_error_unknown(self):
        r = scan({"m.py": "def broken(:\n"})
        self.assertEqual(r["verdict"], "unknown")

    def test_no_sites_never_clean(self):
        self.assertEqual(scan({"m.py": "x = 1\n"})["verdict"], "no_sites")

    def test_bad_input_and_empty(self):
        self.assertEqual(scan("nope")["verdict"], "bad_input")
        self.assertEqual(scan({})["verdict"], "no_sources")

    def test_identity_line_move_stable(self):
        a = one("assert_never()\n")["violations"][0]["identity"]
        b = one("\n\nassert_never()\n")["violations"][0]["identity"]
        self.assertEqual(a, b)

    def test_test_exempt_and_include(self):
        src = {"tests/test_m.py": H + "assert_never()\n"}
        self.assertEqual(scan(src)["test_exempt"], 1)
        self.assertEqual(scan(src, include_tests=True)["verdict"],
                         "violations")

    def test_exclusions_counted_unused_named(self):
        r = scan({"a/m.py": H + "assert_never()\n"},
                 exclusions=("a", "zzz"))
        self.assertEqual((r["excluded"], r["unused_exclusions"]),
                         (1, ["zzz"]))

    def test_ratchet_ok_regression_stale_unknown(self):
        bad = one("assert_never()\n")
        ident = bad["violations"][0]["identity"]
        self.assertEqual(check_ratchet(bad, [ident])["verdict"], "ok")
        reg = check_ratchet(bad, [])
        self.assertEqual((reg["verdict"], reg["regressions"]),
                         ("regression", [ident]))
        stale = check_ratchet(one("assert_never(1)\n"), [ident])
        self.assertEqual(stale["stale_baseline"], [ident])
        unk = scan({"m.py": "assert_never(1)\n"})
        self.assertEqual(check_ratchet(unk, [])["verdict"], "unknown")


if __name__ == "__main__":
    unittest.main()
