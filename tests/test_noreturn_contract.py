import unittest

from nomorals.agents.noreturn_contract import KINDS, check_ratchet, scan

H = "from typing import NoReturn\n"


def one(src, **kw):
    return scan({"m.py": H + src}, **kw)


def kinds(result):
    return [v["kind"] for v in result["violations"]]


class NoReturnContract(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(len(KINDS), 7)

    def test_return_annotation_clean(self):
        r = one("def f():\n    raise SystemExit\n"
                "def g() -> NoReturn:\n    raise SystemExit\n")
        self.assertEqual((r["verdict"], r["denominator"], r["safe"]),
                         ("clean", 1, 1))

    def test_async_return_clean(self):
        r = one("async def f() -> NoReturn:\n    raise SystemExit\n")
        self.assertEqual(r["verdict"], "clean")

    def test_string_return_clean(self):
        r = one("def f() -> 'NoReturn':\n    raise SystemExit\n")
        self.assertEqual(r["verdict"], "clean")

    def test_alias_marker(self):
        r = scan({"m.py": "from typing import NoReturn as NR\n"
                          "def f() -> NR:\n    raise SystemExit\n"})
        self.assertEqual(r["verdict"], "clean")

    def test_attribute_marker(self):
        r = scan({"m.py": "import typing\n"
                          "def f() -> typing.NoReturn:\n"
                          "    raise SystemExit\n"})
        self.assertEqual(r["verdict"], "clean")

    def test_typing_extensions(self):
        r = scan({"m.py": "from typing_extensions import NoReturn\n"
                          "def f() -> NoReturn:\n    raise SystemExit\n"})
        self.assertEqual(r["verdict"], "clean")

    def test_local_alias_return(self):
        r = one("NR = NoReturn\ndef f() -> NR:\n    raise SystemExit\n")
        self.assertEqual(r["verdict"], "clean")

    def test_callable_return_slot_clean(self):
        r = scan({"m.py": "from typing import Callable, NoReturn\n"
                          "def f(cb: Callable[[int], NoReturn]):\n"
                          "    pass\n"})
        self.assertEqual((r["verdict"], r["safe"]), ("clean", 1))

    def test_callable_alias_value_clean(self):
        r = scan({"m.py": "from collections.abc import Callable\n"
                          "from typing import NoReturn\n"
                          "F = Callable[..., NoReturn]\n"})
        self.assertEqual(r["verdict"], "clean")

    def test_callable_param_slot_flagged(self):
        r = scan({"m.py": "from typing import Callable, NoReturn\n"
                          "def f(cb: Callable[[NoReturn], int]):\n"
                          "    pass\n"})
        self.assertEqual(kinds(r), ["noreturn_nonreturn_annotation"])

    def test_param_annotation_flagged(self):
        r = one("def f(x: NoReturn):\n    pass\n")
        self.assertEqual(kinds(r), ["noreturn_nonreturn_annotation"])

    def test_var_annotation_flagged(self):
        r = one("x: NoReturn\n")
        self.assertEqual(kinds(r), ["noreturn_nonreturn_annotation"])

    def test_nested_return_flagged(self):
        r = one("def f() -> list[NoReturn]:\n    pass\n")
        self.assertEqual(kinds(r), ["noreturn_nonreturn_annotation"])

    def test_union_return_flagged(self):
        r = one("def f() -> int | NoReturn:\n    pass\n")
        self.assertEqual(kinds(r), ["noreturn_nonreturn_annotation"])

    def test_string_param_flagged(self):
        r = one("def f(x: 'NoReturn'):\n    pass\n")
        self.assertEqual(kinds(r), ["noreturn_nonreturn_annotation"])

    def test_call_flagged(self):
        self.assertEqual(kinds(one("x = NoReturn()\n")), ["noreturn_call"])

    def test_call_in_return_annotation_flagged(self):
        r = one("def f() -> NoReturn():\n    pass\n")
        self.assertEqual(kinds(r), ["noreturn_call"])

    def test_decorator(self):
        self.assertEqual(kinds(one("@NoReturn\ndef f():\n    pass\n")),
                         ["noreturn_as_decorator"])

    def test_decorator_call(self):
        r = one("@NoReturn(1)\ndef f():\n    pass\n")
        self.assertEqual(kinds(r), ["noreturn_as_decorator"])

    def test_subscript(self):
        self.assertEqual(kinds(one("x = NoReturn[int]\n")),
                         ["noreturn_subscript"])

    def test_subscript_in_return(self):
        r = one("def f() -> NoReturn[int]:\n    pass\n")
        self.assertEqual(kinds(r), ["noreturn_subscript"])

    def test_as_base(self):
        self.assertEqual(kinds(one("class C(NoReturn):\n    pass\n")),
                         ["noreturn_as_base"])

    def test_isinstance(self):
        r = one("y = isinstance(1, NoReturn)\n")
        self.assertEqual(kinds(r), ["noreturn_isinstance"])

    def test_issubclass_tuple(self):
        r = one("y = issubclass(int, (str, NoReturn))\n")
        self.assertEqual(kinds(r), ["noreturn_isinstance"])

    def test_bare(self):
        self.assertEqual(kinds(one("print(NoReturn)\n")), ["bare_noreturn"])

    def test_foreign_outside_denominator(self):
        r = scan({"m.py": "from other import NoReturn\n"
                          "def f(x: NoReturn):\n    pass\n"})
        self.assertEqual((r["verdict"], r["denominator"],
                          r["foreign_markers"]), ("no_sites", 0, 1))

    def test_foreign_attribute(self):
        r = scan({"m.py": "import other\nx = other.NoReturn()\n"})
        self.assertEqual(r["foreign_markers"], 1)

    def test_unimported_unknown(self):
        r = scan({"m.py": "def f() -> NoReturn:\n    pass\n"})
        self.assertEqual(r["verdict"], "unknown")

    def test_shadowed_unknown(self):
        r = one("class NoReturn:\n    pass\n"
                "def f() -> NoReturn:\n    pass\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_conditional_import_unknown(self):
        r = scan({"m.py": "if True:\n    from typing import NoReturn\n"
                          "def f() -> NoReturn:\n    pass\n"})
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
        a = one("x = NoReturn()\n")["violations"][0]["identity"]
        b = one("\n\nx = NoReturn()\n")["violations"][0]["identity"]
        self.assertEqual(a, b)

    def test_test_exempt_and_include(self):
        src = {"tests/test_m.py": H + "x = NoReturn()\n"}
        self.assertEqual(scan(src)["test_exempt"], 1)
        self.assertEqual(scan(src, include_tests=True)["verdict"],
                         "violations")

    def test_exclusions_counted_unused_named(self):
        r = scan({"a/m.py": H + "x = NoReturn()\n"},
                 exclusions=("a", "zzz"))
        self.assertEqual((r["excluded"], r["unused_exclusions"]),
                         (1, ["zzz"]))

    def test_ratchet_ok_regression_stale_unknown(self):
        bad = one("x = NoReturn()\n")
        ident = bad["violations"][0]["identity"]
        self.assertEqual(check_ratchet(bad, [ident])["verdict"], "ok")
        reg = check_ratchet(bad, [])
        self.assertEqual((reg["verdict"], reg["regressions"]),
                         ("regression", [ident]))
        stale = check_ratchet(
            one("def f() -> NoReturn:\n    raise SystemExit\n"), [ident])
        self.assertEqual(stale["stale_baseline"], [ident])
        unk = scan({"m.py": "def f() -> NoReturn:\n    pass\n"})
        self.assertEqual(check_ratchet(unk, [])["verdict"], "unknown")


if __name__ == "__main__":
    unittest.main()
