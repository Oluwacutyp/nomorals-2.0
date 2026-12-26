import unittest
from nomorals.agents.isinstance_redundant import scan, ratchet

def one(src, **kw):
    return scan({"m.py": src}, **kw)
def kinds(src, **kw):
    return sorted(f["kind"] for f in one(src, **kw)["findings"])

class IsinstanceRedundant(unittest.TestCase):
    def test_seed_red_object(self):
        r = one("def f(x):\n    return isinstance(x, object)\n")
        self.assertEqual(r["status"], "findings")
        self.assertEqual(kinds("def f(x):\n    return isinstance(x, object)\n"),
                         ["always_true_isinstance"])
    def test_seed_green(self):
        r = one("def f(x):\n    return isinstance(x, int)\n")
        self.assertEqual(r["status"], "clean"); self.assertEqual(r["counts"]["safe"], 1)
    def test_object_in_tuple(self):
        self.assertEqual(kinds("x = isinstance(v, (int, object))\n"),
                         ["always_true_isinstance"])
    def test_object_in_union(self):
        self.assertEqual(kinds("x = isinstance(v, object | int)\n"),
                         ["always_true_isinstance"])
    def test_object_after_invalid_not_always_true(self):
        self.assertEqual(kinds("x = isinstance(v, (5, object))\n"),
                         ["invalid_isinstance_member"])
    def test_object_before_invalid_both(self):
        self.assertEqual(kinds("x = isinstance(v, (object, 5))\n"),
                         ["always_true_isinstance", "invalid_isinstance_member"])
    def test_always_false(self):
        self.assertEqual(kinds("x = isinstance(v, ())\n"),
                         ["always_false_isinstance"])
    def test_always_false_nested(self):
        self.assertEqual(kinds("x = isinstance(v, ((), ()))\n"),
                         ["always_false_isinstance"])
    def test_empty_member_beside_type_safe(self):
        self.assertEqual(one("x = isinstance(v, ((), int))\n")["status"], "clean")
    def test_duplicate_member(self):
        self.assertEqual(kinds("x = isinstance(v, (int, int))\n"),
                         ["redundant_isinstance_member"])
    def test_bool_under_int(self):
        for src in ("x = isinstance(v, (int, bool))\n",
                    "x = isinstance(v, (bool, int))\n",
                    "x = isinstance(v, int | bool)\n"):
            self.assertEqual(kinds(src), ["redundant_isinstance_member"], src)
    def test_exception_hierarchy(self):
        self.assertEqual(kinds("x = isinstance(e, (Exception, ValueError))\n"),
                         ["redundant_isinstance_member"])
    def test_base_exception_covers(self):
        self.assertEqual(kinds("x = isinstance(e, (BaseException, Exception))\n"),
                         ["redundant_isinstance_member"])
    def test_siblings_safe(self):
        r = one("x = isinstance(v, (int, str, bytes))\n")
        self.assertEqual(r["status"], "clean"); self.assertEqual(r["counts"]["safe"], 1)
    def test_float_not_under_complex(self):
        self.assertEqual(one("x = isinstance(v, (complex, float))\n")["status"],
                         "clean")
    def test_nested_tuple_flattened(self):
        self.assertEqual(kinds("x = isinstance(v, (int, (bool, str)))\n"),
                         ["redundant_isinstance_member"])
    def test_local_class_hierarchy(self):
        src = ("class A:\n    pass\nclass B(A):\n    pass\n"
               "x = isinstance(v, (A, B))\n")
        self.assertEqual(kinds(src), ["redundant_isinstance_member"])
    def test_local_class_under_builtin(self):
        src = ("class MyErr(ValueError):\n    pass\n"
               "x = isinstance(e, (Exception, MyErr))\n")
        self.assertEqual(kinds(src), ["redundant_isinstance_member"])
    def test_local_class_single_safe(self):
        src = "class A:\n    pass\nx = isinstance(v, A)\n"
        self.assertEqual(one(src)["status"], "clean")
    def test_local_unknown_base_pair_unknown(self):
        src = ("from other import Base\nclass A(Base):\n    pass\n"
               "x = isinstance(v, (int, A))\n")
        r = one(src)
        self.assertEqual(r["findings"], []); self.assertEqual(r["status"], "unknown")
    def test_invalid_literal_single(self):
        for lit in ('"int"', "5", "None", "True", "b'int'"):
            self.assertEqual(kinds(f"x = isinstance(v, {lit})\n"),
                             ["invalid_isinstance_member"], lit)
    def test_invalid_literal_in_tuple(self):
        self.assertEqual(kinds("x = isinstance(v, (int, 5))\n"),
                         ["invalid_isinstance_member"])
    def test_invalid_containers(self):
        for lit in ("[int]", "{int}", "{'a': int}"):
            self.assertEqual(kinds(f"x = isinstance(v, {lit})\n"),
                             ["invalid_isinstance_member"], lit)
    def test_invalid_builtin_non_type(self):
        self.assertEqual(kinds("x = isinstance(v, len)\n"),
                         ["invalid_isinstance_member"])
    def test_invalid_parameterized_generic(self):
        self.assertEqual(kinds("x = isinstance(v, list[int])\n"),
                         ["invalid_isinstance_member"])
    def test_invalid_call_arity(self):
        self.assertEqual(kinds("x = isinstance(v)\n"), ["invalid_isinstance_call"])
        self.assertEqual(kinds("x = isinstance(v, int, str)\n"),
                         ["invalid_isinstance_call"])
        self.assertEqual(kinds("x = isinstance()\n"), ["invalid_isinstance_call"])
    def test_invalid_call_keyword(self):
        self.assertEqual(kinds("x = isinstance(v, classinfo=int)\n"),
                         ["invalid_isinstance_call"])
    def test_issubclass_object(self):
        self.assertEqual(kinds("x = issubclass(c, object)\n"),
                         ["always_true_isinstance"])
    def test_issubclass_empty(self):
        self.assertEqual(kinds("x = issubclass(c, ())\n"),
                         ["always_false_isinstance"])
    def test_issubclass_redundant(self):
        self.assertEqual(kinds("x = issubclass(c, (int, bool))\n"),
                         ["redundant_isinstance_member"])
    def test_builtins_spelling(self):
        self.assertEqual(kinds("import builtins\nx = builtins.isinstance(v, object)\n"),
                         ["always_true_isinstance"])
        self.assertEqual(kinds("import builtins as b\nx = b.isinstance(v, (int, bool))\n"),
                         ["redundant_isinstance_member"])
        self.assertEqual(kinds("x = isinstance(v, __builtins__)\n"), [])
    def test_builtins_member(self):
        self.assertEqual(kinds("import builtins\nx = isinstance(v, builtins.object)\n"),
                         ["always_true_isinstance"])
    def test_from_builtins_import(self):
        src = "from builtins import isinstance\nx = isinstance(v, object)\n"
        self.assertEqual(kinds(src), ["always_true_isinstance"])
    def test_dynamic_skipped(self):
        for src in ("x = isinstance(v, SomeClass)\n",
                    "x = isinstance(v, mod.Custom)\n",
                    "x = isinstance(v, make_type())\n"):
            r = one(src)
            self.assertEqual(r["counts"]["dynamic_skipped"], 1, src)
            self.assertEqual(r["findings"], [], src)
    def test_unknown_member_blocks_clean(self):
        r = one("x = isinstance(v, (int, Custom))\n")
        self.assertEqual(r["status"], "unknown"); self.assertEqual(r["findings"], [])
    def test_unknown_member_with_provable_finding(self):
        r = one("x = isinstance(v, (int, bool, Custom))\n")
        self.assertEqual([f["kind"] for f in r["findings"]],
                         ["redundant_isinstance_member"])
        self.assertEqual(r["counts"]["unknown"], 1)
    def test_shadowed_isinstance_unknown(self):
        src = "def isinstance(a, b):\n    return True\nx = isinstance(v, object)\n"
        r = one(src)
        self.assertEqual(r["status"], "unknown"); self.assertEqual(r["findings"], [])
    def test_shadowed_member_unknown(self):
        src = "int = str\nx = isinstance(v, (int, bool))\n"
        r = one(src)
        self.assertEqual(r["findings"], []); self.assertEqual(r["status"], "unknown")
    def test_shadowed_object_unknown(self):
        src = "object = int\nx = isinstance(v, object)\n"
        self.assertEqual(one(src)["counts"]["dynamic_skipped"], 1)
    def test_param_shadow_unknown(self):
        src = "def f(isinstance, v):\n    return isinstance(v, object)\n"
        self.assertEqual(one(src)["status"], "unknown")
    def test_splat_unknown(self):
        r = one("x = isinstance(v, *types)\n")
        self.assertEqual(r["status"], "unknown")
    def test_parse_error_unknown(self):
        r = one("def broken(:\n")
        self.assertEqual(r["status"], "unknown"); self.assertEqual(r["counts"]["unknown"], 1)
    def test_no_sites_never_clean(self):
        r = one("x = 1\n")
        self.assertEqual(r["status"], "no_sites")
    def test_garbage_and_empty(self):
        self.assertEqual(scan("nope")["status"], "bad_input")
        self.assertEqual(scan({})["status"], "no_sources")
        self.assertEqual(scan({"m.py": 3})["status"], "bad_input")
    def test_identity_stable_across_line_moves(self):
        a = one("x = isinstance(v, object)\n")["findings"][0]["identity"]
        b = one("\n\n\nx = isinstance(v, object)\n")["findings"][0]["identity"]
        self.assertEqual(a, b)
    def test_duplicates_distinct(self):
        r = one("x = isinstance(v, object)\ny = isinstance(v, object)\n")
        ids = [f["identity"] for f in r["findings"]]
        self.assertEqual(len(ids), 2); self.assertEqual(len(set(ids)), 2)
    def test_qualname(self):
        src = "class C:\n    def m(self, v):\n        return isinstance(v, object)\n"
        self.assertEqual(one(src)["findings"][0]["qualname"], "C.m")
    def test_exempt_tests(self):
        r = scan({"tests/test_x.py": "x = isinstance(v, object)\n"},
                 exempt_tests=True)
        self.assertEqual(r["counts"]["exempt_tests"], 1)
        self.assertEqual(r["findings"], [])
    def test_exclusions_named(self):
        src = "x = isinstance(v, object)\n"
        ident = one(src)["findings"][0]["identity"]
        r = one(src, exclusions=[ident, "deadbeef00"])
        self.assertEqual(r["findings"], []); self.assertEqual(r["counts"]["excluded"], 1)
        self.assertEqual(r["unused_exclusions"], ["deadbeef00"])
    def test_ratchet_ok_and_stale(self):
        src = "x = isinstance(v, object)\n"
        ident = one(src)["findings"][0]["identity"]
        self.assertEqual(ratchet(one(src), [ident])["status"], "ok")
        r = ratchet(one("x = isinstance(v, int)\n"), [ident])
        self.assertEqual(r["status"], "ok"); self.assertEqual(r["stale"], [ident])
    def test_ratchet_regression_falling_total(self):
        base = [f["identity"] for f in one(
            "a = isinstance(v, object)\nb = isinstance(v, ())\n")["findings"]]
        r = ratchet(one("a = isinstance(v, (int, bool))\n"), base)
        self.assertEqual(r["status"], "regression"); self.assertEqual(len(r["new"]), 1)
    def test_ratchet_unknown_cannot_pass(self):
        self.assertEqual(ratchet(one("x = 1\n"), [])["status"], "unknown")
        self.assertEqual(ratchet(one("x = isinstance(v, (int, Custom))\n"),
                                 [])["status"], "unknown")
        self.assertEqual(ratchet("junk", [])["status"], "bad_input")
    def test_denominator_counts(self):
        src = ("a = isinstance(v, int)\nb = isinstance(v, object)\n"
               "c = isinstance(v, Custom)\nd = isinstance(v, (int, Other))\n")
        r = one(src)
        self.assertEqual(r["counts"]["sites"], 4)
        self.assertEqual(r["counts"]["safe"], 1)
        self.assertEqual(r["counts"]["dynamic_skipped"], 1)
        self.assertEqual(r["counts"]["unknown"], 1)
        self.assertEqual(r["by_kind"], {"always_true_isinstance": 1})

if __name__ == "__main__":
    unittest.main()
