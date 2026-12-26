import unittest
from nomorals.agents.annotated_contract import scan, check_ratchet

IMP = "from typing import Annotated\n"
def one(src, **kw):
    return scan({"m.py": IMP + src}, **kw)
def kinds(r):
    return [v["kind"] for v in r["violations"]]

class TestAnnotatedContract(unittest.TestCase):
    def test_well_shaped_clean(self):
        r = one("x: Annotated[int, 5]\n")
        self.assertEqual(r["verdict"], "clean"); self.assertEqual(r["denominator"], 1)
        self.assertEqual(r["safe"], 1)
    def test_generic_first_arg_safe(self):
        self.assertEqual(one("x: Annotated[list[int], 'm']\n")["verdict"], "clean")
    def test_none_first_arg_safe(self):
        self.assertEqual(one("x: Annotated[None, 5]\n")["verdict"], "clean")
    def test_union_first_arg_safe(self):
        self.assertEqual(one("x: Annotated[int | str, 5]\n")["verdict"], "clean")
    def test_same_source_class_safe(self):
        self.assertEqual(one("class C: pass\nx: Annotated[C, 5]\n")["verdict"], "clean")
    def test_too_few_one_arg(self):
        r = one("x: Annotated[int]\n"); self.assertEqual(kinds(r), ["too_few_arguments"])
    def test_too_few_empty(self):
        r = one("x: Annotated[()]\n"); self.assertEqual(kinds(r), ["too_few_arguments"])
    def test_bare(self):
        r = one("x: Annotated\n"); self.assertEqual(kinds(r), ["bare_annotated"])
    def test_call_form(self):
        r = one("x = Annotated(int, 5)\n"); self.assertEqual(kinds(r), ["annotated_call_form"])
    def test_literal_first_arg(self):
        r = one("x: Annotated[1, 'm']\n"); self.assertEqual(kinds(r), ["non_type_argument"])
    def test_ellipsis_first_arg(self):
        r = one("x: Annotated[..., 'm']\n"); self.assertEqual(kinds(r), ["non_type_argument"])
    def test_collection_first_arg(self):
        r = one("x: Annotated[[int], 'm']\n"); self.assertEqual(kinds(r), ["non_type_argument"])
    def test_function_first_arg(self):
        r = one("def f(): pass\nx: Annotated[f, 'm']\n")
        self.assertEqual(kinds(r), ["non_type_argument"])
    def test_literal_var_first_arg(self):
        r = one("v = 3\nx: Annotated[v, 'm']\n")
        self.assertEqual(kinds(r), ["non_type_argument"])
    def test_class_alias_var_safe(self):
        self.assertEqual(one("v = int\nx: Annotated[v, 'm']\n")["verdict"], "clean")
    def test_duplicate_metadata(self):
        r = one("x: Annotated[int, 5, 5]\n"); self.assertEqual(kinds(r), ["duplicate_metadata"])
    def test_duplicate_metadata_bool_int(self):
        r = one("x: Annotated[int, 1, True]\n"); self.assertEqual(kinds(r), ["duplicate_metadata"])
    def test_duplicate_metadata_nested(self):
        r = one("x: Annotated[Annotated[int, 5], 5]\n")
        self.assertEqual(kinds(r), ["duplicate_metadata"]); self.assertEqual(r["denominator"], 1)
    def test_nested_clean_flattened(self):
        r = one("x: Annotated[Annotated[int, 5], 6]\n")
        self.assertEqual(r["verdict"], "clean"); self.assertEqual(r["denominator"], 1)
    def test_unhashable_metadata_list(self):
        r = one("x: Annotated[int, [1]]\n"); self.assertEqual(kinds(r), ["unhashable_metadata"])
    def test_unhashable_metadata_dict(self):
        r = one("x: Annotated[int, {'a': 1}]\n"); self.assertEqual(kinds(r), ["unhashable_metadata"])
    def test_unhashable_metadata_nested_tuple(self):
        r = one("x: Annotated[int, (1, [2])]\n"); self.assertEqual(kinds(r), ["unhashable_metadata"])
    def test_as_base(self):
        r = one("class C(Annotated[int, 5]): pass\n")
        self.assertEqual(kinds(r), ["annotated_as_base"]); self.assertEqual(r["denominator"], 1)
    def test_isinstance(self):
        r = one("y = isinstance(1, Annotated[int, 5])\n")
        self.assertEqual(kinds(r), ["annotated_isinstance"])
    def test_isinstance_tuple(self):
        r = one("y = isinstance(1, (str, Annotated[int, 5]))\n")
        self.assertEqual(kinds(r), ["annotated_isinstance"])
    def test_issubclass(self):
        r = one("y = issubclass(int, Annotated[int, 5])\n")
        self.assertEqual(kinds(r), ["annotated_isinstance"])
    def test_alias_marker(self):
        r = scan({"m.py": "from typing import Annotated as A\nx: A[int]\n"})
        self.assertEqual(kinds(r), ["too_few_arguments"])
    def test_module_attribute_marker(self):
        r = scan({"m.py": "import typing\nx: typing.Annotated[int]\n"})
        self.assertEqual(kinds(r), ["too_few_arguments"])
    def test_typing_extensions_marker(self):
        r = scan({"m.py": "from typing_extensions import Annotated\nx: Annotated[int, 5]\n"})
        self.assertEqual(r["verdict"], "clean")
    def test_simple_alias_chain(self):
        r = one("A = Annotated\nx: A[int]\n"); self.assertEqual(kinds(r), ["too_few_arguments"])
    def test_foreign_outside_denominator(self):
        r = scan({"m.py": "from other import Annotated\nx: Annotated[int]\n"})
        self.assertEqual(r["verdict"], "no_sites"); self.assertEqual(r["foreign_markers"], 1)
        self.assertEqual(r["safe"], 0)
    def test_unimported_unknown_blocks_clean(self):
        r = scan({"m.py": "x: Annotated[int, 5]\n"})
        self.assertEqual(r["verdict"], "unknown"); self.assertTrue(r["unknown"])
    def test_star_import_unknown(self):
        r = scan({"m.py": "from typing import *\nx: Annotated[int, 5]\n"})
        self.assertEqual(r["verdict"], "unknown")
    def test_shadowed_unknown(self):
        r = one("Annotated = int\nx: Annotated[int, 5]\n")
        self.assertEqual(r["verdict"], "unknown")
    def test_conditional_import_unknown(self):
        r = scan({"m.py": "if True:\n    from typing import Annotated\nx: Annotated[int, 5]\n"})
        self.assertEqual(r["verdict"], "unknown")
    def test_parse_error_unknown(self):
        r = scan({"m.py": "def broken(:\n"})
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["unknown"][0]["kind"], "parse_error")
    def test_dynamic_first_arg_skipped_not_safe(self):
        r = one("x: Annotated[SomeImported, 5]\n")
        self.assertEqual(r["verdict"], "clean"); self.assertEqual(r["dynamic_skipped"], 1)
        self.assertEqual(r["safe"], 0); self.assertEqual(r["denominator"], 1)
    def test_starred_dynamic(self):
        r = one("meta = (5,)\nx: Annotated[int, *meta]\n")
        self.assertEqual(r["dynamic_skipped"], 1); self.assertEqual(r["violations"], [])
    def test_string_annotation_judged(self):
        r = one("x: 'Annotated[int]'\n"); self.assertEqual(kinds(r), ["too_few_arguments"])
    def test_no_sites_never_clean(self):
        r = scan({"m.py": "x = 1\n"}); self.assertEqual(r["verdict"], "no_sites")
    def test_bad_input(self):
        self.assertEqual(scan("nope")["verdict"], "bad_input")
        self.assertEqual(scan({"m.py": 3})["verdict"], "bad_input")
        self.assertEqual(scan({"m.py": "x=1"}, exclusions="m.py")["verdict"], "bad_input")
    def test_no_sources(self):
        self.assertEqual(scan({})["verdict"], "no_sources")
    def test_test_exempt_counted_and_opt_in(self):
        src = {"tests/test_m.py": IMP + "x: Annotated[int]\n"}
        r = scan(src); self.assertEqual(r["test_exempt"], 1); self.assertEqual(r["verdict"], "no_sites")
        r2 = scan(src, include_tests=True); self.assertEqual(kinds(r2), ["too_few_arguments"])
    def test_exclusions_counted_unused_named(self):
        r = scan({"gen/m.py": IMP + "x: Annotated[int]\n"}, exclusions=["gen", "nope.py"])
        self.assertEqual(r["excluded"], 1); self.assertEqual(r["unused_exclusions"], ["nope.py"])
    def test_identity_line_move_stable_no_raw_source(self):
        a = one("x: Annotated[int]\n")["violations"][0]["identity"]
        b = one("\n\n\nx: Annotated[int]\n")["violations"][0]["identity"]
        self.assertEqual(a, b); self.assertNotIn("Annotated[int]", a)
    def test_ratchet_ok_regression_unknown_stale(self):
        bad = one("x: Annotated[int]\n")
        ident = bad["violations"][0]["identity"]
        self.assertEqual(check_ratchet(bad, [ident])["verdict"], "ok")
        self.assertEqual(check_ratchet(bad, [])["verdict"], "regression")
        self.assertEqual(check_ratchet(one("x: Annotated[int, 5]\n"), [ident])["stale_baseline"], [ident])
        self.assertEqual(check_ratchet(scan({"m.py": "x: Annotated[int, 5]\n"}), [])["verdict"], "unknown")
        self.assertEqual(check_ratchet(bad, "x")["verdict"], "bad_input")

if __name__ == "__main__":
    unittest.main()
