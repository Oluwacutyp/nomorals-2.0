import unittest
from nomorals.agents.type_check_only_contract import scan, check_ratchet, KINDS

H = "from typing import type_check_only\n"
HE = "from typing_extensions import type_check_only\n"

def one(src, **kw):
    return scan({"a.py": src}, **kw)

def kinds(r):
    return [v["kind"] for v in r["violations"]]

class TypeCheckOnlyContract(unittest.TestCase):
    def test_kinds(self): self.assertEqual(len(KINDS), 8)
    def test_on_function(self):
        r = one(H + "@type_check_only\ndef f(): pass\n")
        self.assertEqual((r["verdict"], r["denominator"], r["safe"]), ("violations", 1, 0))
        self.assertEqual(kinds(r), ["type_check_only_on_function"])
    def test_safe_class(self):
        self.assertEqual(one(H + "@type_check_only\nclass A: pass\n")["verdict"], "clean")
    def test_on_async(self):
        self.assertEqual(kinds(one(H + "@type_check_only\nasync def f(): pass\n")), ["type_check_only_on_function"])
    def test_on_method(self):
        self.assertEqual(kinds(one(H + "class A:\n    @type_check_only\n    def f(self): pass\n")), ["type_check_only_on_function"])
    def test_safe_extensions(self):
        self.assertEqual(one(HE + "@type_check_only\nclass A: pass\n")["verdict"], "clean")
    def test_safe_alias(self):
        self.assertEqual(one("from typing import type_check_only as tco\n@tco\nclass A: pass\n")["verdict"], "clean")
    def test_safe_attribute(self):
        self.assertEqual(one("import typing\n@typing.type_check_only\nclass A: pass\n")["verdict"], "clean")
    def test_safe_attribute_alias_module(self):
        self.assertEqual(one("import typing as t\n@t.type_check_only\nclass A: pass\n")["verdict"], "clean")
    def test_safe_local_alias(self):
        self.assertEqual(one(H + "tco = type_check_only\n@tco\nclass A: pass\n")["verdict"], "clean")
    def test_safe_stacked(self):
        r = one(H + "def deco(f): return f\n@deco\n@type_check_only\nclass A: pass\n")
        self.assertEqual((r["verdict"], r["denominator"]), ("clean", 1))
    def test_call_decorator_empty(self):
        self.assertEqual(kinds(one(H + "@type_check_only()\ndef f(): pass\n")), ["type_check_only_call"])
    def test_call_decorator_arg(self):
        self.assertEqual(kinds(one(H + "@type_check_only(f)\ndef g(): pass\n")), ["type_check_only_call"])
    def test_call_decorator_class(self):
        self.assertEqual(kinds(one(H + "@type_check_only()\nclass A: pass\n")), ["type_check_only_call"])
    def test_call_decorator_alias(self):
        self.assertEqual(kinds(one("from typing import type_check_only as tco\n@tco()\nclass A: pass\n")), ["type_check_only_call"])
    def test_shape_zero(self):
        self.assertEqual(kinds(one(H + "type_check_only()\n")), ["type_check_only_shape"])
    def test_shape_two(self):
        self.assertEqual(kinds(one(H + "type_check_only(f, g)\n")), ["type_check_only_shape"])
    def test_shape_keyword_other(self):
        self.assertEqual(kinds(one(H + "type_check_only(func=f)\n")), ["type_check_only_shape"])
    def test_shape_starred(self):
        self.assertEqual(kinds(one(H + "type_check_only(*f)\n")), ["type_check_only_shape"])
    def test_shape_kwargs(self):
        self.assertEqual(kinds(one(H + "type_check_only(**kw)\n")), ["type_check_only_shape"])
    def test_shape_pos_and_kw(self):
        self.assertEqual(kinds(one(H + "type_check_only(f, cls=g)\n")), ["type_check_only_shape"])
    def test_manual_dynamic(self):
        r = one(H + "def f(): pass\ng = type_check_only(f)\n")
        self.assertEqual((r["verdict"], r["dynamic_skipped"], r["safe"]), ("clean", 1, 0))
    def test_manual_cls_kw_dynamic(self):
        r = one(H + "def f(): pass\ng = type_check_only(cls=f)\n")
        self.assertEqual((r["verdict"], r["dynamic_skipped"], r["safe"]), ("clean", 1, 0))
    def test_subscript(self):
        self.assertEqual(kinds(one(H + "x = type_check_only[int]\n")), ["type_check_only_subscript"])
    def test_annotation_param(self):
        self.assertEqual(kinds(one(H + "def f(x: type_check_only): pass\n")), ["type_check_only_annotation"])
    def test_annotation_return(self):
        self.assertEqual(kinds(one(H + "def f() -> type_check_only: pass\n")), ["type_check_only_annotation"])
    def test_annotation_assign(self):
        self.assertEqual(kinds(one(H + "x: type_check_only = 1\n")), ["type_check_only_annotation"])
    def test_annotation_string(self):
        self.assertEqual(kinds(one(H + "def f(x: 'type_check_only'): pass\n")), ["type_check_only_annotation"])
    def test_annotation_nested(self):
        self.assertEqual(kinds(one(H + "from typing import List\ndef f(x: List[type_check_only]): pass\n")), ["type_check_only_annotation"])
    def test_annotation_subscript(self):
        self.assertEqual(kinds(one(H + "def f(x: type_check_only[int]): pass\n")), ["type_check_only_annotation"])
    def test_as_base(self):
        self.assertEqual(kinds(one(H + "class A(type_check_only): pass\n")), ["type_check_only_as_base"])
    def test_isinstance(self):
        self.assertEqual(kinds(one(H + "isinstance(1, type_check_only)\n")), ["type_check_only_isinstance"])
    def test_issubclass(self):
        self.assertEqual(kinds(one(H + "issubclass(int, type_check_only)\n")), ["type_check_only_isinstance"])
    def test_isinstance_tuple(self):
        self.assertEqual(kinds(one(H + "isinstance(1, (int, type_check_only))\n")), ["type_check_only_isinstance"])
    def test_bare(self):
        self.assertEqual(kinds(one(H + "def f():\n    return type_check_only\n")), ["bare_type_check_only"])
    def test_bare_in_list(self):
        self.assertEqual(kinds(one(H + "x = [type_check_only]\n")), ["bare_type_check_only"])
    def test_foreign(self):
        r = one("from other import type_check_only\n@type_check_only\ndef f(): pass\n")
        self.assertEqual((r["verdict"], r["denominator"], r["foreign_markers"]), ("no_sites", 0, 1))
    def test_foreign_attribute(self):
        r = one("import other\n@other.type_check_only\ndef f(): pass\n")
        self.assertEqual((r["denominator"], r["foreign_markers"]), (0, 1))
    def test_no_type_check_foreign(self):
        r = one("from typing import no_type_check\n@no_type_check\ndef f(): pass\n")
        self.assertEqual(r["denominator"], 0)
    def test_unimported_unknown(self):
        r = one("@type_check_only\ndef f(): pass\n")
        self.assertEqual(r["verdict"], "unknown")
    def test_shadowed_unknown(self):
        r = one(H + "def type_check_only(f): return f\n@type_check_only\ndef g(): pass\n")
        self.assertEqual(r["verdict"], "unknown")
    def test_param_shadow_unknown(self):
        r = one(H + "def g(type_check_only):\n    return type_check_only\n")
        self.assertEqual(r["verdict"], "unknown")
    def test_conditional_import_unknown(self):
        r = one("if True:\n    from typing import type_check_only\n@type_check_only\ndef f(): pass\n")
        self.assertEqual(r["verdict"], "unknown")
    def test_star_import_unknown(self):
        r = one("from typing import *\n@type_check_only\ndef f(): pass\n")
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
        r = one(H + "@type_check_only\nclass A: pass\n@type_check_only()\nclass B: pass\n")
        self.assertEqual((r["denominator"], r["safe"], len(r["violations"])), (2, 1, 1))
    def test_identity_line_move(self):
        a = one(H + "@type_check_only()\ndef f(): pass\n")["violations"][0]["identity"]
        b = one("\n\n" + H + "@type_check_only()\ndef f(): pass\n")["violations"][0]["identity"]
        self.assertEqual(a, b)
    def test_no_raw_source(self):
        r = one(H + "secret_name = type_check_only\n")
        self.assertNotIn("secret_name", str(r["violations"]))
    def test_test_exempt(self):
        r = scan({"tests/test_a.py": H + "@type_check_only()\ndef f(): pass\n"})
        self.assertEqual((r["verdict"], r["test_exempt"]), ("no_sites", 1))
    def test_include_tests(self):
        r = scan({"tests/test_a.py": H + "@type_check_only()\ndef f(): pass\n"}, include_tests=True)
        self.assertEqual(kinds(r), ["type_check_only_call"])
    def test_exclusion(self):
        r = scan({"a.py": H + "@type_check_only()\ndef f(): pass\n"}, exclusions=["a.py", "nope.py"])
        self.assertEqual((r["excluded"], r["unused_exclusions"]), (1, ["nope.py"]))
    def test_exclusion_dir(self):
        r = scan({"pkg/a.py": H + "@type_check_only()\ndef f(): pass\n"}, exclusions=["pkg"])
        self.assertEqual(r["excluded"], 1)
    def test_ratchet_ok(self):
        r = one(H + "@type_check_only()\ndef f(): pass\n")
        ids = [v["identity"] for v in r["violations"]]
        self.assertEqual(check_ratchet(r, ids)["verdict"], "ok")
    def test_ratchet_regression(self):
        r = one(H + "@type_check_only()\ndef f(): pass\n")
        out = check_ratchet(r, [])
        self.assertEqual(out["verdict"], "regression"); self.assertEqual(len(out["regressions"]), 1)
    def test_ratchet_stale(self):
        r = one(H + "@type_check_only\nclass A: pass\n")
        out = check_ratchet(r, ["a.py:gone:abc"])
        self.assertEqual((out["verdict"], out["stale_baseline"]), ("ok", ["a.py:gone:abc"]))
    def test_ratchet_unknown_cannot_pass(self):
        r = one("@type_check_only\ndef f(): pass\n")
        self.assertEqual(check_ratchet(r, [])["verdict"], "unknown")
    def test_ratchet_bad_input(self):
        self.assertEqual(check_ratchet(None, [])["verdict"], "bad_input")
        self.assertEqual(check_ratchet({"verdict": "clean"}, "x")["verdict"], "bad_input")

if __name__ == "__main__":
    unittest.main()
