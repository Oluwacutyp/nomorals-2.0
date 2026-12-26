import unittest

from nomorals.agents.cast_contract import KINDS, check_ratchet, scan

IMP = "from typing import cast\n"


def kinds(src, **kw):
    r = scan({"m.py": src}, **kw)
    return r, [v["kind"] for v in r["violations"]]


class CastContract(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(len(KINDS), 8)

    def test_safe_builtin_and_class(self):
        src = IMP + "class C: pass\nx = cast(int, '1')\ny = cast(C, x)\n"
        r, k = kinds(src)
        self.assertEqual((r["verdict"], r["denominator"], r["safe"], k),
                         ("clean", 2, 2, []))

    def test_safe_string_none_generic_union(self):
        src = IMP + "a = cast('int', 1)\nb = cast(None, 1)\n" \
                    "c = cast(list[int], [])\nd = cast(int | str, 1)\n"
        r, k = kinds(src)
        self.assertEqual((r["verdict"], r["safe"], k), ("clean", 4, []))

    def test_safe_keyword_form(self):
        r, k = kinds(IMP + "x = cast(typ=int, val=1)\ny = cast(int, val=2)\n")
        self.assertEqual((r["verdict"], r["safe"], k), ("clean", 2, []))

    def test_safe_nested_cast(self):
        r, k = kinds(IMP + "x = cast(str, cast(int, 1))\n")
        self.assertEqual((r["verdict"], r["denominator"], r["safe"]),
                         ("clean", 2, 2))

    def test_arity_too_few_and_many(self):
        _, k = kinds(IMP + "x = cast(int)\n")
        self.assertEqual(k, ["cast_arity"])
        _, k = kinds(IMP + "x = cast()\n")
        self.assertEqual(k, ["cast_arity"])
        _, k = kinds(IMP + "x = cast(int, 1, 2)\n")
        self.assertEqual(k, ["cast_arity"])

    def test_arity_duplicate_and_unknown_keyword(self):
        _, k = kinds(IMP + "x = cast(int, typ=str, val=1)\n")
        self.assertEqual(k, ["cast_arity"])
        _, k = kinds(IMP + "x = cast(int, value=1)\n")
        self.assertEqual(k, ["cast_arity"])

    def test_non_type_literals(self):
        for expr in ("5", "1.5", "True", "b'x'", "...", "[int]",
                     "{'a': int}", "(int, str)"):
            _, k = kinds(IMP + f"x = cast({expr}, 1)\n")
            self.assertEqual(k, ["cast_non_type"], expr)

    def test_non_type_function_and_literal_bound(self):
        _, k = kinds(IMP + "def f(): pass\nx = cast(f, 1)\n")
        self.assertEqual(k, ["cast_non_type"])
        _, k = kinds(IMP + "T = 5\nx = cast(T, 1)\n")
        self.assertEqual(k, ["cast_non_type"])

    def test_non_type_lambda_and_operator(self):
        _, k = kinds(IMP + "x = cast(lambda: int, 1)\n")
        self.assertEqual(k, ["cast_non_type"])
        _, k = kinds(IMP + "x = cast(int + str, 1)\n")
        self.assertEqual(k, ["cast_non_type"])
        _, k = kinds(IMP + "x = cast(5 | int, 1)\n")
        self.assertEqual(k, ["cast_non_type"])

    def test_dynamic_imported_attribute_param_starred(self):
        r, k = kinds(IMP + "from other import Thing\nx = cast(Thing, 1)\n")
        self.assertEqual((r["dynamic_skipped"], r["safe"], k), (1, 0, []))
        r, k = kinds(IMP + "import mod\nx = cast(mod.Thing, 1)\n")
        self.assertEqual((r["dynamic_skipped"], k), (1, []))
        r, k = kinds(IMP + "def f(T):\n    return cast(T, 1)\n")
        self.assertEqual((r["dynamic_skipped"], k), (1, []))
        r, k = kinds(IMP + "args = (int, 1)\nx = cast(*args)\n")
        self.assertEqual((r["dynamic_skipped"], r["denominator"], k),
                         (1, 1, []))

    def test_as_decorator(self):
        _, k = kinds(IMP + "@cast\ndef f(): pass\n")
        self.assertEqual(k, ["cast_as_decorator"])
        _, k = kinds(IMP + "@cast(int, 1)\nclass C: pass\n")
        self.assertEqual(k, ["cast_as_decorator"])

    def test_annotation(self):
        _, k = kinds(IMP + "x: cast\n")
        self.assertEqual(k, ["cast_annotation"])
        _, k = kinds(IMP + "def f() -> cast: pass\n")
        self.assertEqual(k, ["cast_annotation"])
        _, k = kinds(IMP + "x: 'cast'\n")
        self.assertEqual(k, ["cast_annotation"])

    def test_subscript(self):
        _, k = kinds(IMP + "x = cast[int, 1]\n")
        self.assertEqual(k, ["cast_subscript"])
        _, k = kinds(IMP + "x: cast[int]\n")
        self.assertEqual(k, ["cast_subscript"])

    def test_as_base_and_isinstance(self):
        _, k = kinds(IMP + "class C(cast): pass\n")
        self.assertEqual(k, ["cast_as_base"])
        _, k = kinds(IMP + "y = isinstance(1, cast)\n")
        self.assertEqual(k, ["cast_isinstance"])
        _, k = kinds(IMP + "y = issubclass(int, (str, cast))\n")
        self.assertEqual(k, ["cast_isinstance"])

    def test_bare_value(self):
        _, k = kinds(IMP + "print(cast)\n")
        self.assertEqual(k, ["bare_cast"])

    def test_alias_and_attribute_marker(self):
        r, k = kinds(IMP + "c = cast\nx = c(int, 1)\ny = c(5, 1)\n")
        self.assertEqual(k, ["cast_non_type"])
        self.assertEqual((r["denominator"], r["safe"]), (2, 1))
        r, k = kinds("import typing\nx = typing.cast(int, 1)\n"
                     "y = typing.cast(5, 1)\n")
        self.assertEqual(k, ["cast_non_type"])
        self.assertEqual(r["safe"], 1)

    def test_import_alias(self):
        r, k = kinds("from typing import cast as c\nx = c(int, 1)\n")
        self.assertEqual((r["verdict"], r["safe"], k), ("clean", 1, []))

    def test_foreign_outside_denominator(self):
        r, k = kinds("from other import cast\nx = cast(5, 1)\n")
        self.assertEqual((r["denominator"], r["foreign_markers"], k),
                         (0, 1, []))
        self.assertEqual(r["verdict"], "no_sites")

    def test_unimported_star_shadowed_conditional_unknown(self):
        self.assertEqual(kinds("x = cast(int, 1)\n")[0]["verdict"],
                         "unknown")
        self.assertEqual(
            kinds("from typing import *\nx = cast(int, 1)\n")[0]["verdict"],
            "unknown")
        self.assertEqual(
            kinds(IMP + "cast = int\nx = cast(int, 1)\n")[0]["verdict"],
            "unknown")
        self.assertEqual(
            kinds("if True:\n    from typing import cast\n"
                  "x = cast(int, 1)\n")[0]["verdict"], "unknown")

    def test_parse_no_sites_bad_input_no_sources(self):
        self.assertEqual(scan({"m.py": "def broken(:\n"})["verdict"],
                         "unknown")
        self.assertEqual(scan({"m.py": "x = 1\n"})["verdict"], "no_sites")
        self.assertEqual(scan("nope")["verdict"], "bad_input")
        self.assertEqual(scan({})["verdict"], "no_sources")
        self.assertEqual(scan({"m.py": 1})["verdict"], "bad_input")

    def test_identity_line_move_stable(self):
        a, _ = kinds(IMP + "x = cast(5, 1)\n")
        b, _ = kinds("\n\n" + IMP + "x = cast(5, 1)\n")
        self.assertEqual(a["violations"][0]["identity"],
                         b["violations"][0]["identity"])

    def test_test_exempt_and_exclusions(self):
        src = IMP + "x = cast(5, 1)\n"
        r = scan({"tests/test_m.py": src})
        self.assertEqual((r["test_exempt"], r["denominator"]), (1, 0))
        r = scan({"tests/test_m.py": src}, include_tests=True)
        self.assertEqual(len(r["violations"]), 1)
        r = scan({"pkg/m.py": src}, exclusions=("pkg", "nope"))
        self.assertEqual(r["excluded"], 1)
        self.assertEqual(r["unused_exclusions"], ["nope"])

    def test_ratchet(self):
        r, _ = kinds(IMP + "x = cast(5, 1)\n")
        ids = [v["identity"] for v in r["violations"]]
        self.assertEqual(check_ratchet(r, ids)["verdict"], "ok")
        self.assertEqual(check_ratchet(r, [])["verdict"], "regression")
        self.assertEqual(check_ratchet(r, ids + ["stale"])["stale_baseline"],
                         ["stale"])
        u = scan({"m.py": "x = cast(int, 1)\n"})
        self.assertEqual(check_ratchet(u, [])["verdict"], "unknown")

    def test_typing_extensions_and_async(self):
        src = "from typing_extensions import cast\n" \
              "async def f():\n    return cast(int, 1)\n"
        r, k = kinds(src)
        self.assertEqual((r["verdict"], r["safe"], k), ("clean", 1, []))


if __name__ == "__main__":
    unittest.main()
