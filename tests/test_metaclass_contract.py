import unittest

from nomorals.agents.metaclass_contract import check_ratchet, scan


def kinds(src):
    r = scan({"m.py": src})
    return r, [f["kind"] for f in r["findings"]]


class MetaclassContractTests(unittest.TestCase):
    def test_plain_class_clean(self):
        r, k = kinds("class C:\n pass\n")
        self.assertEqual((r["verdict"], k), ("clean", []))
        self.assertEqual(r["safe"]["plain_class"], 1)

    def test_object_base_clean(self):
        r, k = kinds("class C(object):\n pass\n")
        self.assertEqual(r["verdict"], "clean")

    def test_metaclass_literal_not_callable(self):
        r, k = kinds("class C(metaclass=1):\n pass\n")
        self.assertIn("metaclass_not_callable", k)

    def test_metaclass_string_literal(self):
        r, k = kinds("class C(metaclass='x'):\n pass\n")
        self.assertIn("metaclass_not_callable", k)

    def test_metaclass_object_not_callable(self):
        r, k = kinds("class C(metaclass=object):\n pass\n")
        self.assertIn("metaclass_not_callable", k)

    def test_metaclass_type_safe(self):
        r, k = kinds("class C(metaclass=type):\n pass\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["safe"]["metaclass_class"], 1)

    def test_metaclass_same_source_type_subclass_safe(self):
        r, k = kinds("class M(type):\n pass\nclass C(metaclass=M):\n pass\n")
        self.assertEqual(r["verdict"], "clean")

    def test_metaclass_non_type_class_not_callable(self):
        r, k = kinds("class M:\n pass\nclass C(metaclass=M):\n pass\n")
        self.assertIn("metaclass_not_callable", k)

    def test_metaclass_factory_class_safe(self):
        src = ("class M:\n def __init__(self, name, bases, ns):\n"
               "  pass\nclass C(metaclass=M):\n pass\n")
        r, k = kinds(src)
        self.assertNotIn("metaclass_not_callable", k)
        self.assertNotIn("metaclass_arity", k)

    def test_metaclass_factory_class_arity(self):
        src = ("class M:\n def __init__(self, name):\n  pass\n"
               "class C(metaclass=M):\n pass\n")
        r, k = kinds(src)
        self.assertIn("metaclass_arity", k)

    def test_metaclass_function_safe(self):
        src = ("def m(name, bases, ns):\n return type(name, bases, ns)\n"
               "class C(metaclass=m):\n pass\n")
        r, k = kinds(src)
        self.assertEqual(r["verdict"], "clean")

    def test_metaclass_function_arity(self):
        src = ("def m(name, bases):\n pass\n"
               "class C(metaclass=m):\n pass\n")
        r, k = kinds(src)
        self.assertIn("metaclass_arity", k)

    def test_metaclass_function_unknown_keyword(self):
        src = ("def m(name, bases, ns):\n return type(name, bases, ns)\n"
               "class C(metaclass=m, foo=1):\n pass\n")
        r, k = kinds(src)
        self.assertIn("metaclass_arity", k)

    def test_metaclass_lambda_safe(self):
        r, k = kinds("class C(metaclass=lambda n, b, ns: "
                     "type(n, b, ns)):\n pass\n")
        self.assertEqual(r["verdict"], "clean")

    def test_metaclass_lambda_arity(self):
        r, k = kinds("class C(metaclass=lambda n: n):\n pass\n")
        self.assertIn("metaclass_arity", k)

    def test_metaclass_async_function(self):
        src = ("async def m(name, bases, ns):\n pass\n"
               "class C(metaclass=m):\n pass\n")
        r, k = kinds(src)
        self.assertIn("metaclass_not_callable", k)

    def test_metaclass_foreign_unknown(self):
        r, k = kinds("class C(metaclass=ABCMeta):\n pass\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_metaclass_conflict_bases(self):
        src = ("class M1(type):\n pass\nclass M2(type):\n pass\n"
               "class A(metaclass=M1):\n pass\n"
               "class B(metaclass=M2):\n pass\n"
               "class C(A, B):\n pass\n")
        r, k = kinds(src)
        self.assertIn("metaclass_conflict", k)

    def test_metaclass_subclass_bases_safe(self):
        src = ("class M1(type):\n pass\nclass M2(M1):\n pass\n"
               "class A(metaclass=M1):\n pass\n"
               "class B(metaclass=M2):\n pass\n"
               "class C(A, B):\n pass\n")
        r, k = kinds(src)
        self.assertNotIn("metaclass_conflict", k)

    def test_explicit_less_derived_safe(self):
        src = ("class M1(type):\n pass\nclass M2(M1):\n pass\n"
               "class A(metaclass=M2):\n pass\n"
               "class C(A, metaclass=M1):\n pass\n")
        r, k = kinds(src)
        self.assertNotIn("metaclass_conflict", k)

    def test_explicit_unrelated_conflict(self):
        src = ("class M1(type):\n pass\nclass M2(type):\n pass\n"
               "class A(metaclass=M1):\n pass\n"
               "class C(A, metaclass=M2):\n pass\n")
        r, k = kinds(src)
        self.assertIn("metaclass_conflict", k)

    def test_init_subclass_hook_safe(self):
        src = ("class B:\n def __init_subclass__(cls, **kw):\n"
               "  super().__init_subclass__(**kw)\n"
               "class C(B):\n pass\n")
        r, k = kinds(src)
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["safe"]["init_subclass_hook"], 1)

    def test_init_subclass_no_receiver(self):
        src = ("class B:\n def __init_subclass__():\n  pass\n"
               "class C(B):\n pass\n")
        r, k = kinds(src)
        self.assertIn("init_subclass_arity", k)

    def test_init_subclass_classmethod_safe(self):
        src = ("class B:\n @classmethod\n"
               " def __init_subclass__(cls):\n  pass\n"
               "class C(B):\n pass\n")
        r, k = kinds(src)
        self.assertNotIn("init_subclass_arity", k)

    def test_init_subclass_staticmethod_safe(self):
        src = ("class B:\n @staticmethod\n"
               " def __init_subclass__():\n  pass\n"
               "class C(B):\n pass\n")
        r, k = kinds(src)
        self.assertEqual(r["verdict"], "clean")

    def test_init_subclass_static_required_supplied(self):
        src = ("class B:\n @staticmethod\n"
               " def __init_subclass__(req):\n  pass\n"
               "class C(B, req=1):\n pass\n")
        r, k = kinds(src)
        self.assertNotIn("class_keyword_mismatch", k)

    def test_init_subclass_static_required_missing(self):
        src = ("class B:\n @staticmethod\n"
               " def __init_subclass__(req):\n  pass\n"
               "class C(B):\n pass\n")
        r, k = kinds(src)
        self.assertIn("class_keyword_mismatch", k)

    def test_init_subclass_async(self):
        src = ("class B:\n async def __init_subclass__(cls):\n"
               "  pass\nclass C(B):\n pass\n")
        r, k = kinds(src)
        self.assertIn("async_metaclass_hook", k)

    def test_class_keyword_unknown(self):
        src = ("class B:\n def __init_subclass__(cls):\n  pass\n"
               "class C(B, foo=1):\n pass\n")
        r, k = kinds(src)
        self.assertIn("class_keyword_mismatch", k)

    def test_class_keyword_required_missing(self):
        src = ("class B:\n def __init_subclass__(cls, req):\n  pass\n"
               "class C(B):\n pass\n")
        r, k = kinds(src)
        self.assertIn("class_keyword_mismatch", k)

    def test_class_keyword_required_supplied(self):
        src = ("class B:\n def __init_subclass__(cls, req):\n  pass\n"
               "class C(B, req=1):\n pass\n")
        r, k = kinds(src)
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["safe"]["class_keyword_match"], 1)

    def test_class_keyword_kwonly_missing(self):
        src = ("class B:\n def __init_subclass__(cls, *, req):\n"
               "  pass\nclass C(B):\n pass\n")
        r, k = kinds(src)
        self.assertIn("class_keyword_mismatch", k)

    def test_class_keyword_kwargs_hook_safe(self):
        src = ("class B:\n def __init_subclass__(cls, **kw):\n  pass\n"
               "class C(B, foo=1):\n pass\n")
        r, k = kinds(src)
        self.assertNotIn("class_keyword_mismatch", k)

    def test_class_keyword_no_base(self):
        r, k = kinds("class C(foo=1):\n pass\n")
        self.assertIn("class_keyword_mismatch", k)

    def test_class_keyword_object_lineage(self):
        src = "class B:\n pass\nclass C(B, foo=1):\n pass\n"
        r, k = kinds(src)
        self.assertIn("class_keyword_mismatch", k)

    def test_class_keyword_inherited_hook(self):
        src = ("class B:\n def __init_subclass__(cls, req=1):\n  pass\n"
               "class C(B):\n pass\nclass D(C, foo=1):\n pass\n")
        r, k = kinds(src)
        self.assertIn("class_keyword_mismatch", k)

    def test_class_keyword_foreign_base_unknown(self):
        r, k = kinds("class C(Foreign, foo=1):\n pass\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertNotIn("class_keyword_mismatch", k)

    def test_prepare_safe(self):
        src = ("class M(type):\n @classmethod\n"
               " def __prepare__(cls, name, bases):\n  return {}\n"
               "class C(metaclass=M):\n pass\n")
        r, k = kinds(src)
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["safe"]["prepare_hook"], 1)

    def test_prepare_plain_safe(self):
        src = ("class M(type):\n def __prepare__(name, bases):\n"
               "  return {}\nclass C(metaclass=M):\n pass\n")
        # Plain form receives (name, bases) only.
        r, k = kinds(src)
        self.assertNotIn("prepare_arity", k)

    def test_prepare_wrong_arity(self):
        src = ("class M(type):\n @classmethod\n"
               " def __prepare__(cls):\n  return {}\n"
               "class C(metaclass=M):\n pass\n")
        r, k = kinds(src)
        self.assertIn("prepare_arity", k)

    def test_prepare_staticmethod_safe(self):
        src = ("class M(type):\n @staticmethod\n"
               " def __prepare__(name, bases):\n  return {}\n"
               "class C(metaclass=M):\n pass\n")
        r, k = kinds(src)
        self.assertNotIn("prepare_arity", k)

    def test_prepare_staticmethod_arity(self):
        src = ("class M(type):\n @staticmethod\n"
               " def __prepare__(cls, name, bases):\n  return {}\n"
               "class C(metaclass=M):\n pass\n")
        r, k = kinds(src)
        self.assertIn("prepare_arity", k)

    def test_prepare_async(self):
        src = ("class M(type):\n @classmethod\n"
               " async def __prepare__(cls, name, bases):\n"
               "  return {}\nclass C(metaclass=M):\n pass\n")
        r, k = kinds(src)
        self.assertIn("async_metaclass_hook", k)

    def test_prepare_in_plain_class_not_judged(self):
        src = ("class B:\n def __prepare__(cls):\n  return {}\n")
        r, k = kinds(src)
        self.assertNotIn("prepare_arity", k)

    def test_hook_overwritten_literal(self):
        src = ("class B:\n __init_subclass__ = 1\n"
               "class C(B):\n pass\n")
        r, k = kinds(src)
        self.assertIn("hook_overwritten", k)

    def test_hook_property_overwritten(self):
        src = ("class B:\n @property\n"
               " def __init_subclass__(cls):\n  pass\n"
               "class C(B):\n pass\n")
        r, k = kinds(src)
        self.assertIn("hook_overwritten", k)

    def test_duplicate_hook(self):
        src = ("class B:\n def __init_subclass__(cls):\n  pass\n"
               " def __init_subclass__(cls, x=1):\n  pass\n"
               "class C(B):\n pass\n")
        r, k = kinds(src)
        self.assertIn("hook_overwritten", k)

    def test_prepare_overwritten_literal(self):
        src = ("class M(type):\n __prepare__ = 1\n"
               "class C(metaclass=M):\n pass\n")
        r, k = kinds(src)
        self.assertIn("hook_overwritten", k)

    def test_decorated_class_unknown(self):
        r, k = kinds("@dataclass\nclass C:\n pass\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_nested_class_unknown(self):
        r, k = kinds("def f():\n class C(metaclass=1):\n  pass\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(k, [])

    def test_foreign_base_unknown(self):
        r, k = kinds("class C(Exception):\n pass\nclass D(Foreign):\n pass\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_builtin_exception_base_clean(self):
        r, k = kinds("class C(ValueError):\n pass\n")
        self.assertEqual(r["verdict"], "clean")

    def test_no_sites_never_clean(self):
        r = scan({"m.py": "x = 1\n"})
        self.assertEqual(r["verdict"], "no_sites")

    def test_parse_error_unknown(self):
        r = scan({"m.py": "class C(:\n"})
        self.assertEqual(r["verdict"], "unknown")

    def test_bad_input(self):
        self.assertEqual(scan("nope")["verdict"], "bad_input")
        self.assertEqual(scan({"m.py": 1})["verdict"], "bad_input")

    def test_no_sources(self):
        self.assertEqual(scan({})["verdict"], "no_sources")

    def test_test_path_exempt_counted(self):
        r = scan({"tests/test_x.py": "class C(metaclass=1):\n pass\n"})
        self.assertEqual((r["exempted"], r["findings"]), (1, []))
        r2 = scan({"tests/test_x.py": "class C(metaclass=1):\n pass\n"},
                  include_tests=True)
        self.assertEqual(len(r2["findings"]), 1)

    def test_identity_line_move_stable(self):
        a = scan({"m.py": "class C(metaclass=1):\n pass\n"})
        b = scan({"m.py": "\n\nclass C(metaclass=1):\n pass\n"})
        self.assertEqual(a["findings"][0]["id"], b["findings"][0]["id"])

    def test_duplicate_findings_distinct(self):
        src = ("class B:\n def __init_subclass__(cls):\n  pass\n"
               " def __init_subclass__(cls):\n  pass\n"
               " def __init_subclass__(cls):\n  pass\n")
        r, k = kinds(src)
        self.assertEqual(k.count("hook_overwritten"), 2)
        self.assertNotEqual(r["findings"][0]["id"],
                            r["findings"][1]["id"])

    def test_exclusions_counted_unused_named(self):
        src = "class C(metaclass=1):\n pass\n"
        fid = scan({"m.py": src})["findings"][0]["id"]
        r = scan({"m.py": src}, exclusions=(fid, "deadbeefdeadbeef"))
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["exclusions_used"], [fid])
        self.assertEqual(r["exclusions_unused"], ["deadbeefdeadbeef"])

    def test_ratchet_ok_and_regression(self):
        src = "class C(metaclass=1):\n pass\n"
        r = scan({"m.py": src})
        fid = r["findings"][0]["id"]
        self.assertTrue(check_ratchet([fid], r)["passed"])
        bad = check_ratchet([], r)
        self.assertEqual((bad["verdict"], bad["passed"]),
                         ("regression", False))

    def test_ratchet_falling_total_still_regression(self):
        src = ("class C(metaclass=1):\n pass\n"
               "class D(foo=1):\n pass\n")
        r = scan({"m.py": src})
        ids = [f["id"] for f in r["findings"]]
        bad = check_ratchet(ids[1:] + ["a" * 16, "b" * 16], r)
        self.assertEqual(bad["verdict"], "regression")
        self.assertGreater(bad["baseline_total"], bad["current_total"])

    def test_ratchet_unknown_scan_cannot_pass(self):
        r = scan({"m.py": "x = 1\n"})
        self.assertFalse(check_ratchet([], r)["passed"])

    def test_denominator_sites(self):
        r, _ = kinds("class A:\n pass\nclass B(A):\n pass\n"
                     "class C(metaclass=type):\n pass\n")
        self.assertEqual(r["sites"], 3)


if __name__ == "__main__":
    unittest.main()
