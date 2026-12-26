import unittest
from nomorals.agents.no_type_check_contract import scan, check_ratchet, KINDS

H = "from typing import no_type_check\n"
HE = "from typing_extensions import no_type_check\n"

def one(src, **kw):
    return scan({"a.py": src}, **kw)

def kinds(r):
    return [v["kind"] for v in r["violations"]]

class NoTypeCheckContract(unittest.TestCase):
    def test_kinds(self): self.assertEqual(len(KINDS), 7)
    def test_safe_function(self):
        r = one(H + "@no_type_check\ndef f(): pass\n")
        self.assertEqual((r["verdict"], r["denominator"], r["safe"]), ("clean", 1, 1))
    def test_safe_class(self):
        self.assertEqual(one(H + "@no_type_check\nclass A: pass\n")["verdict"], "clean")
    def test_safe_async(self):
        self.assertEqual(one(H + "@no_type_check\nasync def f(): pass\n")["verdict"], "clean")
    def test_safe_method(self):
        self.assertEqual(one(H + "class A:\n    @no_type_check\n    def f(self): pass\n")["verdict"], "clean")
    def test_safe_extensions(self):
        self.assertEqual(one(HE + "@no_type_check\ndef f(): pass\n")["verdict"], "clean")
    def test_safe_alias(self):
        self.assertEqual(one("from typing import no_type_check as ntc\n@ntc\ndef f(): pass\n")["verdict"], "clean")
    def test_safe_attribute(self):
        self.assertEqual(one("import typing\n@typing.no_type_check\ndef f(): pass\n")["verdict"], "clean")
    def test_safe_attribute_alias_module(self):
        self.assertEqual(one("import typing as t\n@t.no_type_check\nclass A: pass\n")["verdict"], "clean")
    def test_safe_local_alias(self):
        self.assertEqual(one(H + "ntc = no_type_check\n@ntc\ndef f(): pass\n")["verdict"], "clean")
    def test_safe_stacked(self):
        r = one(H + "def deco(f): return f\n@deco\n@no_type_check\ndef f(): pass\n")
        self.assertEqual((r["verdict"], r["denominator"]), ("clean", 1))
    def test_call_decorator_empty(self):
        self.assertEqual(kinds(one(H + "@no_type_check()\ndef f(): pass\n")), ["no_type_check_call"])
    def test_call_decorator_arg(self):
        self.assertEqual(kinds(one(H + "@no_type_check(f)\ndef g(): pass\n")), ["no_type_check_call"])
    def test_call_decorator_class(self):
        self.assertEqual(kinds(one(H + "@no_type_check()\nclass A: pass\n")), ["no_type_check_call"])
    def test_call_decorator_alias(self):
        self.assertEqual(kinds(one("from typing import no_type_check as ntc\n@ntc()\ndef f(): pass\n")), ["no_type_check_call"])
    def test_shape_zero(self):
        self.assertEqual(kinds(one(H + "no_type_check()\n")), ["no_type_check_shape"])
    def test_shape_two(self):
        self.assertEqual(kinds(one(H + "no_type_check(f, g)\n")), ["no_type_check_shape"])
    def test_shape_keyword_other(self):
        self.assertEqual(kinds(one(H + "no_type_check(func=f)\n")), ["no_type_check_shape"])
    def test_shape_starred(self):
        self.assertEqual(kinds(one(H + "no_type_check(*f)\n")), ["no_type_check_shape"])
    def test_shape_kwargs(self):
        self.assertEqual(kinds(one(H + "no_type_check(**kw)\n")), ["no_type_check_shape"])
    def test_shape_pos_and_kw(self):
        self.assertEqual(kinds(one(H + "no_type_check(f, arg=g)\n")), ["no_type_check_shape"])
    def test_manual_dynamic(self):
        r = one(H + "def f(): pass\ng = no_type_check(f)\n")
        self.assertEqual((r["verdict"], r["dynamic_skipped"], r["safe"]), ("clean", 1, 0))
    def test_manual_arg_kw_dynamic(self):
        r = one(H + "def f(): pass\ng = no_type_check(arg=f)\n")
        self.assertEqual((r["verdict"], r["dynamic_skipped"], r["safe"]), ("clean", 1, 0))
    def test_subscript(self):
        self.assertEqual(kinds(one(H + "x = no_type_check[int]\n")), ["no_type_check_subscript"])
    def test_annotation_param(self):
        self.assertEqual(kinds(one(H + "def f(x: no_type_check): pass\n")), ["no_type_check_annotation"])
    def test_annotation_return(self):
        self.assertEqual(kinds(one(H + "def f() -> no_type_check: pass\n")), ["no_type_check_annotation"])
    def test_annotation_assign(self):
        self.assertEqual(kinds(one(H + "x: no_type_check = 1\n")), ["no_type_check_annotation"])
    def test_annotation_string(self):
        self.assertEqual(kinds(one(H + "def f(x: 'no_type_check'): pass\n")), ["no_type_check_annotation"])
    def test_annotation_nested(self):
        self.assertEqual(kinds(one(H + "from typing import List\ndef f(x: List[no_type_check]): pass\n")), ["no_type_check_annotation"])
    def test_annotation_subscript(self):
        self.assertEqual(kinds(one(H + "def f(x: no_type_check[int]): pass\n")), ["no_type_check_annotation"])
    def test_as_base(self):
        self.assertEqual(kinds(one(H + "class A(no_type_check): pass\n")), ["no_type_check_as_base"])
    def test_isinstance(self):
        self.assertEqual(kinds(one(H + "isinstance(1, no_type_check)\n")), ["no_type_check_isinstance"])
    def test_issubclass(self):
        self.assertEqual(kinds(one(H + "issubclass(int, no_type_check)\n")), ["no_type_check_isinstance"])
    def test_isinstance_tuple(self):
        self.assertEqual(kinds(one(H + "isinstance(1, (int, no_type_check))\n")), ["no_type_check_isinstance"])
    def test_bare(self):
        self.assertEqual(kinds(one(H + "def f():\n    return no_type_check\n")), ["bare_no_type_check"])
    def test_bare_in_list(self):
        self.assertEqual(kinds(one(H + "x = [no_type_check]\n")), ["bare_no_type_check"])
    def test_foreign(self):
        r = one("from other import no_type_check\n@no_type_check\ndef f(): pass\n")
        self.assertEqual((r["verdict"], r["denominator"], r["foreign_markers"]), ("no_sites", 0, 1))
    def test_foreign_attribute(self):
        r = one("import other\n@other.no_type_check\ndef f(): pass\n")
        self.assertEqual((r["denominator"], r["foreign_markers"]), (0, 1))
    def test_decorator_variant_foreign(self):
        r = one("from typing import no_type_check_decorator\n@no_type_check_decorator\ndef deco(f): return f\n")
        self.assertEqual(r["denominator"], 0)
    def test_unimported_unknown(self):
        r = one("@no_type_check\ndef f(): pass\n")
        self.assertEqual(r["verdict"], "unknown")
    def test_shadowed_unknown(self):
        r = one(H + "def no_type_check(f): return f\n@no_type_check\ndef g(): pass\n")
        self.assertEqual(r["verdict"], "unknown")
    def test_param_shadow_unknown(self):
        r = one(H + "def g(no_type_check):\n    return no_type_check\n")
        self.assertEqual(r["verdict"], "unknown")
    def test_conditional_import_unknown(self):
        r = one("if True:\n    from typing import no_type_check\n@no_type_check\ndef f(): pass\n")
        self.assertEqual(r["verdict"], "unknown")
    def test_star_import_unknown(self):
        r = one("from typing import *\n@no_type_check\ndef f(): pass\n")
        self.assertEqual(r["verdict"], "unknown")
    def test_parse_error_unknown(self):
        r = one(H + "def f(:\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["unknown"][0]["kind"], "parse_error")
    def test_no_sites(self):
        r = one("x = 1\n")
        self.assertEqual((r["verdict"], r["denominator"], r["safe"]), ("no_sites", 0, 0))
    def test_bad_input_type(self):
        self.assertEqual(scan("nope")["verdict"], "bad_input")
    def test_bad_input_value(self):
        self.assertEqual(scan({"a.py": 1})["verdict"], "bad_input")
    def test_bad_input_exclusions(self):
        self.assertEqual(scan({"a.py": "x=1\n"}, exclusions="a.py")["verdict"], "bad_input")
    def test_no_sources(self):
        self.assertEqual(scan({})["verdict"], "no_sources")
    def test_denominator_mixed(self):
        r = one(H + "@no_type_check\ndef f(): pass\n@no_type_check()\ndef g(): pass\n")
        self.assertEqual((r["denominator"], r["safe"], len(r["violations"])), (2, 1, 1))
    def test_identity_line_move(self):
        a = one(H + "@no_type_check()\ndef f(): pass\n")["violations"][0]["identity"]
        b = one("\n\n" + H + "@no_type_check()\ndef f(): pass\n")["violations"][0]["identity"]
        self.assertEqual(a, b)
    def test_no_raw_source(self):
        r = one(H + "secret_name = no_type_check\n")
        self.assertNotIn("secret_name", str(r["violations"]))
    def test_test_exempt(self):
        r = scan({"tests/test_a.py": H + "@no_type_check()\ndef f(): pass\n"})
        self.assertEqual((r["verdict"], r["test_exempt"]), ("no_sites", 1))
    def test_include_tests(self):
        r = scan({"tests/test_a.py": H + "@no_type_check()\ndef f(): pass\n"}, include_tests=True)
        self.assertEqual(kinds(r), ["no_type_check_call"])
    def test_exclusion(self):
        r = scan({"a.py": H + "@no_type_check()\ndef f(): pass\n"}, exclusions=["a.py", "nope.py"])
        self.assertEqual((r["excluded"], r["unused_exclusions"]), (1, ["nope.py"]))
    def test_exclusion_dir(self):
        r = scan({"pkg/a.py": H + "@no_type_check()\ndef f(): pass\n"}, exclusions=["pkg"])
        self.assertEqual(r["excluded"], 1)
    def test_ratchet_ok(self):
        r = one(H + "@no_type_check()\ndef f(): pass\n")
        ids = [v["identity"] for v in r["violations"]]
        self.assertEqual(check_ratchet(r, ids)["verdict"], "ok")
    def test_ratchet_regression(self):
        r = one(H + "@no_type_check()\ndef f(): pass\n")
        out = check_ratchet(r, [])
        self.assertEqual(out["verdict"], "regression"); self.assertEqual(len(out["regressions"]), 1)
    def test_ratchet_stale(self):
        r = one(H + "@no_type_check\ndef f(): pass\n")
        out = check_ratchet(r, ["a.py:gone:abc"])
        self.assertEqual((out["verdict"], out["stale_baseline"]), ("ok", ["a.py:gone:abc"]))
    def test_ratchet_unknown_cannot_pass(self):
        r = one("@no_type_check\ndef f(): pass\n")
        self.assertEqual(check_ratchet(r, [])["verdict"], "unknown")
    def test_ratchet_bad_input(self):
        self.assertEqual(check_ratchet(None, [])["verdict"], "bad_input")
        self.assertEqual(check_ratchet({"verdict": "clean"}, "x")["verdict"], "bad_input")

if __name__ == "__main__":
    unittest.main()
