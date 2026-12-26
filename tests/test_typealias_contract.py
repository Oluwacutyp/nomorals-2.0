import unittest

from nomorals.agents.typealias_contract import KINDS, check_ratchet, scan

IMP = "from typing import TypeAlias\n"


def kinds(src, **kw):
    r = scan({"m.py": src}, **kw)
    return r, [v["kind"] for v in r["violations"]]


class TypeAliasContract(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(len(KINDS), 11)

    def test_safe_module_alias(self):
        r, k = kinds(IMP + "X: TypeAlias = int\n")
        self.assertEqual((r["verdict"], r["denominator"], r["safe"], k),
                         ("clean", 1, 1, []))

    def test_safe_generic_union_none_class(self):
        src = IMP + "class C: pass\nA: TypeAlias = list[int]\n" \
              "B: TypeAlias = int | str\nD: TypeAlias = None\nE: TypeAlias = C\n"
        r, k = kinds(src)
        self.assertEqual((r["verdict"], r["safe"], k), ("clean", 4, []))

    def test_safe_class_scope(self):
        r, k = kinds(IMP + "class C:\n    X: TypeAlias = int\n")
        self.assertEqual((r["verdict"], r["safe"]), ("clean", 1))

    def test_non_type_literal(self):
        r, k = kinds(IMP + "X: TypeAlias = 5\n")
        self.assertEqual(k, ["alias_non_type_value"])

    def test_non_type_collection_tuple_lambda(self):
        for v in ["[int]", "(int, str)", "lambda: int", "{'a': int}"]:
            _, k = kinds(IMP + f"X: TypeAlias = {v}\n")
            self.assertEqual(k, ["alias_non_type_value"], v)

    def test_non_type_function_and_literal_bound(self):
        _, k = kinds(IMP + "def f(): pass\nX: TypeAlias = f\n")
        self.assertEqual(k, ["alias_non_type_value"])
        _, k = kinds(IMP + "Y = 5\nX: TypeAlias = Y\n")
        self.assertEqual(k, ["alias_non_type_value"])

    def test_no_value(self):
        _, k = kinds(IMP + "X: TypeAlias\n")
        self.assertEqual(k, ["alias_no_value"])

    def test_in_function(self):
        _, k = kinds(IMP + "def f():\n    X: TypeAlias = int\n")
        self.assertEqual(k, ["alias_in_function"])

    def test_target_shape(self):
        _, k = kinds(IMP + "class C: pass\nc = C()\nc.X: TypeAlias = int\n")
        self.assertIn("alias_target_shape", k)

    def test_duplicate(self):
        r, k = kinds(IMP + "X: TypeAlias = int\nX: TypeAlias = str\n")
        self.assertEqual(k, ["duplicate_alias"])
        self.assertEqual(r["denominator"], 2)

    def test_duplicate_other_scope_ok(self):
        src = IMP + "X: TypeAlias = int\nclass C:\n    X: TypeAlias = str\n"
        r, k = kinds(src)
        self.assertEqual((r["verdict"], k), ("clean", []))

    def test_subscript(self):
        _, k = kinds(IMP + "X = TypeAlias[int]\n")
        self.assertEqual(k, ["alias_subscript"])

    def test_call_form(self):
        _, k = kinds(IMP + "X = TypeAlias()\n")
        self.assertEqual(k, ["alias_call_form"])

    def test_as_base(self):
        _, k = kinds(IMP + "class C(TypeAlias): pass\n")
        self.assertEqual(k, ["alias_as_base"])

    def test_isinstance_issubclass(self):
        _, k = kinds(IMP + "y = isinstance(1, TypeAlias)\n")
        self.assertEqual(k, ["alias_isinstance"])
        _, k = kinds(IMP + "y = issubclass(int, (str, TypeAlias))\n")
        self.assertEqual(k, ["alias_isinstance"])

    def test_as_annotation_param_return(self):
        _, k = kinds(IMP + "def f(x: TypeAlias): pass\n")
        self.assertEqual(k, ["alias_as_annotation"])
        _, k = kinds(IMP + "def f() -> TypeAlias: pass\n")
        self.assertEqual(k, ["alias_as_annotation"])

    def test_bare(self):
        _, k = kinds(IMP + "y = TypeAlias\n")
        # simple alias-chain RHS is resolved, not bare misuse
        self.assertEqual(k, [])
        _, k = kinds(IMP + "print(TypeAlias)\n")
        self.assertEqual(k, ["bare_typealias"])

    def test_alias_chain_marker(self):
        r, k = kinds(IMP + "TA = TypeAlias\nX: TA = int\nY: TA = 5\n")
        self.assertEqual(k, ["alias_non_type_value"])
        self.assertEqual(r["denominator"], 2)

    def test_attribute_marker(self):
        r, k = kinds("import typing\nX: typing.TypeAlias = int\n"
                     "Y: typing.TypeAlias = 5\n")
        self.assertEqual(k, ["alias_non_type_value"])
        self.assertEqual(r["safe"], 1)

    def test_string_annotation_definition(self):
        r, k = kinds(IMP + "X: 'TypeAlias' = int\n")
        self.assertEqual((r["verdict"], r["safe"]), ("clean", 1))

    def test_string_annotation_param(self):
        _, k = kinds(IMP + "def f(x: 'TypeAlias'): pass\n")
        self.assertEqual(k, ["alias_as_annotation"])

    def test_dynamic_value_not_safe(self):
        r, k = kinds(IMP + "X: TypeAlias = SomeImported\n")
        self.assertEqual(k, [])
        self.assertEqual(r["dynamic_skipped"], 1)
        self.assertEqual(r["safe"], 0)

    def test_dynamic_forward_ref_and_call(self):
        for v in ["'int'", "make_type()", "mod.Thing"]:
            r, k = kinds(IMP + f"X: TypeAlias = {v}\n")
            self.assertEqual((k, r["safe"], r["dynamic_skipped"]),
                             ([], 0, 1), v)

    def test_foreign_outside_denominator(self):
        r, k = kinds("from other import TypeAlias\nX: TypeAlias = 5\n")
        self.assertEqual((r["denominator"], r["foreign_markers"], k),
                         (0, 1, []))
        self.assertEqual(r["verdict"], "no_sites")

    def test_unimported_unknown(self):
        r, _ = kinds("X: TypeAlias = int\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_star_unknown(self):
        r, _ = kinds("from typing import *\nX: TypeAlias = int\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_shadowed_unknown(self):
        r, _ = kinds(IMP + "TypeAlias = int\nX: TypeAlias = int\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_conditional_import_unknown(self):
        r, _ = kinds("if True:\n    from typing import TypeAlias\n"
                     "X: TypeAlias = int\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_parse_error_unknown(self):
        r = scan({"m.py": "def broken(:\n"})
        self.assertEqual(r["verdict"], "unknown")

    def test_no_sites_never_clean(self):
        r = scan({"m.py": "x = 1\n"})
        self.assertEqual(r["verdict"], "no_sites")

    def test_bad_input_and_no_sources(self):
        self.assertEqual(scan("nope")["verdict"], "bad_input")
        self.assertEqual(scan({})["verdict"], "no_sources")
        self.assertEqual(scan({"m.py": 1})["verdict"], "bad_input")

    def test_identity_line_move_stable_no_raw(self):
        a, _ = kinds(IMP + "X: TypeAlias = 5\n")
        b, _ = kinds("\n\n" + IMP + "X: TypeAlias = 5\n")
        self.assertEqual(a["violations"][0]["identity"],
                         b["violations"][0]["identity"])

    def test_test_exempt_and_opt_in(self):
        src = IMP + "X: TypeAlias = 5\n"
        r = scan({"tests/test_m.py": src})
        self.assertEqual((r["test_exempt"], r["denominator"]), (1, 0))
        r = scan({"tests/test_m.py": src}, include_tests=True)
        self.assertEqual(len(r["violations"]), 1)

    def test_exclusions_counted_unused_named(self):
        src = IMP + "X: TypeAlias = 5\n"
        r = scan({"pkg/m.py": src}, exclusions=("pkg", "nope"))
        self.assertEqual(r["excluded"], 1)
        self.assertEqual(r["unused_exclusions"], ["nope"])

    def test_ratchet_ok_regression_stale_unknown(self):
        r, _ = kinds(IMP + "X: TypeAlias = 5\n")
        ids = [v["identity"] for v in r["violations"]]
        self.assertEqual(check_ratchet(r, ids)["verdict"], "ok")
        self.assertEqual(check_ratchet(r, [])["verdict"], "regression")
        self.assertEqual(check_ratchet(r, ids + ["stale"])["stale_baseline"],
                         ["stale"])
        u = scan({"m.py": "X: TypeAlias = int\n"})
        self.assertEqual(check_ratchet(u, [])["verdict"], "unknown")

    def test_union_with_non_type(self):
        _, k = kinds(IMP + "X: TypeAlias = int | 5\n")
        self.assertEqual(k, ["alias_non_type_value"])

    def test_typing_extensions(self):
        r, k = kinds("from typing_extensions import TypeAlias\n"
                     "X: TypeAlias = int\n")
        self.assertEqual((r["verdict"], r["safe"]), ("clean", 1))


if __name__ == "__main__":
    unittest.main()
