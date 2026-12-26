import unittest

from nomorals.agents.typevar_contract import check_ratchet, scan

H = "from typing import TypeVar, ParamSpec, TypeVarTuple, Generic\n"


def kinds(src, **kw):
    r = scan({"m.py": src}, **kw)
    return r, [f["kind"] for f in r["findings"]]


class ConstructionTests(unittest.TestCase):
    def test_clean(self):
        r, k = kinds(H + "T = TypeVar('T')\n")
        self.assertEqual(r["verdict"], "clean"); self.assertEqual(k, [])
        self.assertEqual(r["safe"]["construction"], 1)

    def test_bound_and_constraints_clean(self):
        r, _ = kinds(H + "T = TypeVar('T', bound=int)\n"
                         "S = TypeVar('S', int, str)\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["safe"]["construction"], 2)

    def test_name_mismatch(self):
        r, k = kinds(H + "X = TypeVar('Y')\n")
        self.assertEqual(k, ["name_mismatch"])

    def test_name_not_str_and_empty(self):
        _, k = kinds(H + "T = TypeVar(1)\n")
        self.assertIn("name_not_str", k)
        _, k = kinds(H + "T = TypeVar('')\n")
        self.assertIn("name_not_str", k)

    def test_no_name_and_unknown_kwarg(self):
        _, k = kinds(H + "T = TypeVar()\n")
        self.assertIn("construction_shape", k)
        _, k = kinds(H + "T = TypeVar('T', foo=1)\n")
        self.assertIn("construction_shape", k)

    def test_single_constraint(self):
        _, k = kinds(H + "T = TypeVar('T', int)\n")
        self.assertEqual(k, ["single_constraint"])

    def test_bound_with_constraints(self):
        _, k = kinds(H + "T = TypeVar('T', int, str, bound=float)\n")
        self.assertIn("bound_with_constraints", k)

    def test_duplicate_constraint(self):
        _, k = kinds(H + "T = TypeVar('T', int, int)\n")
        self.assertIn("duplicate_constraint", k)

    def test_constraint_and_bound_not_type(self):
        _, k = kinds(H + "T = TypeVar('T', int, 1)\n")
        self.assertIn("constraint_not_type", k)
        _, k = kinds(H + "T = TypeVar('T', bound=[int])\n")
        self.assertIn("bound_not_type", k)
        r, _ = kinds(H + "T = TypeVar('T', bound='int')\n"
                         "S = TypeVar('S', bound=None)\n")
        self.assertEqual(r["verdict"], "clean")

    def test_variance_conflicts(self):
        _, k = kinds(H + "T = TypeVar('T', covariant=True,"
                         " contravariant=True)\n")
        self.assertIn("variance_conflict", k)
        _, k = kinds(H + "T = TypeVar('T', covariant=True,"
                         " infer_variance=True)\n")
        self.assertIn("variance_conflict", k)
        r, _ = kinds(H + "T = TypeVar('T', covariant=True,"
                         " contravariant=False)\n"
                         "S = TypeVar('S', infer_variance=True)\n")
        self.assertEqual(r["verdict"], "clean")

    def test_variance_not_bool(self):
        _, k = kinds(H + "T = TypeVar('T', covariant=1)\n")
        self.assertIn("variance_not_bool", k)

    def test_paramspec_and_tuple_shape(self):
        r, _ = kinds(H + "P = ParamSpec('P')\nTs = TypeVarTuple('Ts')\n")
        self.assertEqual(r["verdict"], "clean")
        _, k = kinds(H + "P = ParamSpec('P', int, str)\n")
        self.assertIn("construction_shape", k)
        _, k = kinds(H + "Ts = TypeVarTuple('Ts', bound=int)\n")
        self.assertIn("construction_shape", k)

    def test_alias_and_attribute_markers(self):
        r, _ = kinds("from typing_extensions import TypeVar as TV\n"
                     "T = TV('T')\n")
        self.assertEqual(r["verdict"], "clean")
        r, _ = kinds("import typing as t\nT = t.TypeVar('T')\n")
        self.assertEqual(r["verdict"], "clean")
        _, k = kinds("import typing\nX = typing.TypeVar('Y')\n")
        self.assertIn("name_mismatch", k)

    def test_definition_position(self):
        _, k = kinds(H + "def f():\n    T = TypeVar('T')\n")
        self.assertIn("definition_position", k)
        _, k = kinds(H + "class C:\n    T = TypeVar('T')\n")
        self.assertIn("definition_position", k)

    def test_redefinition(self):
        _, k = kinds(H + "T = TypeVar('T')\nT = TypeVar('T')\n")
        self.assertIn("typevar_redefinition", k)

    def test_dynamic_name_skipped(self):
        r, k = kinds(H + "name = 'T'\nT = TypeVar(name)\n")
        self.assertEqual(r["dynamic_skipped"], 1)
        self.assertNotIn("name_mismatch", k)

    def test_starred_unknown_blocks_clean(self):
        r, _ = kinds(H + "args = ('T',)\nT = TypeVar(*args)\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_conditional_unknown(self):
        r, _ = kinds(H + "if True:\n    T = TypeVar('T')\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_unimported_and_shadowed_unknown(self):
        r, _ = kinds("T = TypeVar('T')\n")
        self.assertEqual(r["verdict"], "unknown")
        r, _ = kinds(H + "def TypeVar(x):\n    return x\n"
                         "T = TypeVar('T')\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_foreign_outside_denominator(self):
        r, _ = kinds("from other import TypeVar\nT = TypeVar('X')\n")
        self.assertEqual(r["verdict"], "no_sites")
        self.assertEqual(r["sites"], 0)


class GenericAndUseTests(unittest.TestCase):
    def test_generic_clean(self):
        r, _ = kinds(H + "T = TypeVar('T')\nP = ParamSpec('P')\n"
                         "Ts = TypeVarTuple('Ts')\n"
                         "class C(Generic[T, P, *Ts]):\n    pass\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["safe"]["generic_params"], 1)

    def test_generic_duplicate_and_builtin_and_literal(self):
        _, k = kinds(H + "T = TypeVar('T')\n"
                         "class C(Generic[T, T]):\n    pass\n")
        self.assertIn("generic_params", k)
        _, k = kinds(H + "class C(Generic[int]):\n    pass\n")
        self.assertIn("generic_params", k)
        _, k = kinds(H + "class C(Generic[1]):\n    pass\n")
        self.assertIn("generic_params", k)

    def test_generic_empty(self):
        _, k = kinds(H + "class C(Generic[()]):\n    pass\n")
        self.assertIn("generic_params", k)

    def test_generic_tuple_unpack_rules(self):
        _, k = kinds(H + "Ts = TypeVarTuple('Ts')\n"
                         "class C(Generic[Ts]):\n    pass\n")
        self.assertIn("generic_params", k)
        _, k = kinds(H + "T = TypeVar('T')\n"
                         "class C(Generic[*T]):\n    pass\n")
        self.assertIn("generic_params", k)

    def test_local_builtin_shadow_not_judged(self):
        r, k = kinds(H + "class int:\n    pass\n"
                         "class C(Generic[int]):\n    pass\n")
        self.assertNotIn("generic_params", k)

    def test_typevar_as_base(self):
        _, k = kinds(H + "T = TypeVar('T')\nclass C(T):\n    pass\n")
        self.assertIn("typevar_as_base", k)

    def test_typevar_isinstance(self):
        _, k = kinds(H + "T = TypeVar('T')\nx = isinstance(1, T)\n")
        self.assertIn("typevar_isinstance", k)
        _, k = kinds(H + "T = TypeVar('T')\nx = issubclass(int, (T,))\n")
        self.assertIn("typevar_isinstance", k)
        r, _ = kinds(H + "T = TypeVar('T')\nx = isinstance(1, int)\n")
        self.assertEqual(r["verdict"], "clean")


class RatchetTests(unittest.TestCase):
    def test_bad_input_and_empty_and_no_sites(self):
        self.assertEqual(scan("nope")["verdict"], "bad_input")
        self.assertEqual(scan({})["verdict"], "no_sources")
        self.assertEqual(scan({"m.py": "x = 1\n"})["verdict"],
                         "no_sites")

    def test_parse_error_unknown(self):
        r, _ = kinds("def broken(:\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_identity_line_move_stable(self):
        a, _ = kinds(H + "X = TypeVar('Y')\n")
        b, _ = kinds(H + "\n\n\nX = TypeVar('Y')\n")
        self.assertEqual(a["findings"][0]["id"],
                         b["findings"][0]["id"])

    def test_exclusions_named(self):
        r, _ = kinds(H + "X = TypeVar('Y')\n")
        fid = r["findings"][0]["id"]
        r2, _ = kinds(H + "X = TypeVar('Y')\n", exclusions=(fid, "zzz"))
        self.assertEqual(r2["findings"], [])
        self.assertEqual(r2["exclusions_used"], [fid])
        self.assertEqual(r2["exclusions_unused"], ["zzz"])

    def test_test_files_exempt_opt_in(self):
        r = scan({"tests/test_m.py": H + "X = TypeVar('Y')\n"})
        self.assertEqual(r["exempted"], 1)
        r = scan({"tests/test_m.py": H + "X = TypeVar('Y')\n"},
                 include_tests=True)
        self.assertEqual(r["verdict"], "findings")

    def test_ratchet(self):
        r, _ = kinds(H + "X = TypeVar('Y')\n")
        fid = r["findings"][0]["id"]
        self.assertTrue(check_ratchet([fid], r)["passed"])
        self.assertFalse(check_ratchet([], r)["passed"])
        clean, _ = kinds(H + "T = TypeVar('T')\n")
        out = check_ratchet([fid], clean)
        self.assertTrue(out["passed"]); self.assertEqual(out["fixed"],
                                                        [fid])
        unknown, _ = kinds("T = TypeVar('T')\n")
        self.assertEqual(check_ratchet([], unknown)["verdict"],
                         "unknown_scan")
        self.assertEqual(check_ratchet("x", r)["verdict"], "bad_input")

    def test_denominator_counts_sites(self):
        r, _ = kinds(H + "T = TypeVar('T')\n"
                         "class C(Generic[T]):\n    pass\n")
        self.assertEqual(r["sites"], 2)


class ExtraSeedTests(unittest.TestCase):
    def test_annotated_assignment_mismatch(self):
        _, k = kinds(H + "X: TypeVar = TypeVar('Y')\n")
        self.assertIn("name_mismatch", k)

    def test_default_kwarg_allowed(self):
        r, _ = kinds("from typing_extensions import TypeVar, ParamSpec,"
                     " TypeVarTuple\nT = TypeVar('T', default=int)\n"
                     "P = ParamSpec('P', default=[int])\n"
                     "Ts = TypeVarTuple('Ts', default=tuple[int, ...])\n")
        self.assertEqual(r["verdict"], "clean")

    def test_paramspec_variance_conflict(self):
        _, k = kinds(H + "P = ParamSpec('P', covariant=True,"
                         " contravariant=True)\n")
        self.assertIn("variance_conflict", k)

    def test_infer_with_contravariant(self):
        _, k = kinds(H + "T = TypeVar('T', contravariant=True,"
                         " infer_variance=True)\n")
        self.assertIn("variance_conflict", k)

    def test_bound_lambda_and_constraint_set(self):
        _, k = kinds(H + "T = TypeVar('T', bound=lambda: int)\n")
        self.assertIn("bound_not_type", k)
        _, k = kinds(H + "T = TypeVar('T', int, {str})\n")
        self.assertIn("constraint_not_type", k)

    def test_paramspec_name_mismatch(self):
        _, k = kinds(H + "Q = ParamSpec('P')\n")
        self.assertIn("name_mismatch", k)

    def test_isinstance_construction_call(self):
        _, k = kinds(H + "x = isinstance(1, TypeVar('T'))\n")
        self.assertIn("typevar_isinstance", k)

    def test_base_construction_call(self):
        _, k = kinds(H + "class C(TypeVar('T')):\n    pass\n")
        self.assertIn("typevar_as_base", k)

    def test_multiple_files_aggregate(self):
        r = scan({"a.py": H + "T = TypeVar('T')\n",
                  "b.py": H + "X = TypeVar('Y')\n"})
        self.assertEqual(r["sites"], 2)
        self.assertEqual(len(r["findings"]), 1)
        self.assertEqual(r["findings"][0]["path"], "b.py")

    def test_no_raw_source_in_finding(self):
        r, _ = kinds(H + "X = TypeVar('Y')  # secret comment\n")
        self.assertNotIn("secret", str(r["findings"]))


if __name__ == "__main__":
    unittest.main()
