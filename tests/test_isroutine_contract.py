import unittest

from nomorals.agents.isroutine_contract import check_ratchet, scan_sources

IMP = "from inspect import isroutine\n"
MOD = "import inspect\n"


def scan(src, path="pkg/mod.py", **kw):
    return scan_sources({path: src}, **kw)


class IsroutineContractTests(unittest.TestCase):
    def assertKind(self, src, kind, **kw):
        result = scan(src, **kw)
        self.assertEqual(result["counts"][kind], 1, result)
        self.assertFalse(result["clean"])
        return result

    def assertClean(self, src, **kw):
        result = scan(src, **kw)
        self.assertTrue(result["clean"], result)
        self.assertEqual(result["status"], "clean")
        return result


CASES = []


def case(name):
    def deco(fn):
        CASES.append((name, fn))
        return fn
    return deco


@case("safe_positional")
def t(self): self.assertClean(IMP + "ok = isroutine(handler)\n")

@case("safe_keyword")
def t(self): self.assertClean(IMP + "ok = isroutine(object=handler)\n")

@case("safe_module_attr")
def t(self): self.assertClean(MOD + "ok = inspect.isroutine(handler)\n")

@case("safe_alias")
def t(self): self.assertClean("from inspect import isroutine as is_fn\nok = is_fn(handler)\n")

@case("safe_module_alias")
def t(self): self.assertClean("import inspect as ins\nok = ins.isroutine(handler)\n")

@case("safe_attribute_arg")
def t(self): self.assertClean(IMP + "ok = isroutine(obj.handler)\n")

@case("safe_call_arg")
def t(self): self.assertClean(IMP + "ok = isroutine(get_handler())\n")

@case("safe_lambda_arg")
def t(self): self.assertClean(IMP + "ok = isroutine(lambda: 1)\n")

@case("shape_int")
def t(self): self.assertKind(IMP + "ok = isroutine(1)\n", "isroutine_shape")

@case("shape_str")
def t(self): self.assertKind(IMP + "ok = isroutine('x')\n", "isroutine_shape")

@case("shape_none")
def t(self): self.assertKind(IMP + "ok = isroutine(None)\n", "isroutine_shape")

@case("shape_bool")
def t(self): self.assertKind(IMP + "ok = isroutine(True)\n", "isroutine_shape")

@case("shape_list")
def t(self): self.assertKind(IMP + "ok = isroutine([1])\n", "isroutine_shape")

@case("shape_dict")
def t(self): self.assertKind(IMP + "ok = isroutine({'a': 1})\n", "isroutine_shape")

@case("shape_tuple")
def t(self): self.assertKind(IMP + "ok = isroutine((1, 2))\n", "isroutine_shape")

@case("shape_negative")
def t(self): self.assertKind(IMP + "ok = isroutine(-1)\n", "isroutine_shape")

@case("shape_keyword_literal")
def t(self): self.assertKind(IMP + "ok = isroutine(object=1)\n", "isroutine_shape")

@case("shape_module_attr")
def t(self): self.assertKind(MOD + "ok = inspect.isroutine(1)\n", "isroutine_shape")

@case("call_no_args")
def t(self): self.assertKind(IMP + "ok = isroutine()\n", "isroutine_call")

@case("call_two_args")
def t(self): self.assertKind(IMP + "ok = isroutine(a, b)\n", "isroutine_call")

@case("call_unknown_keyword")
def t(self): self.assertKind(IMP + "ok = isroutine(handler, strict=True)\n", "isroutine_call")

@case("call_wrong_keyword")
def t(self): self.assertKind(IMP + "ok = isroutine(obj=handler)\n", "isroutine_call")

@case("call_duplicate_object")
def t(self): self.assertKind(IMP + "ok = isroutine(handler, object=handler)\n", "isroutine_call")

@case("decorator")
def t(self): self.assertKind(IMP + "@isroutine\ndef f(): pass\n", "isroutine_as_decorator")

@case("decorator_class")
def t(self): self.assertKind(IMP + "@isroutine\nclass C: pass\n", "isroutine_as_decorator")

@case("subscript")
def t(self): self.assertKind(IMP + "x = isroutine[int]\n", "isroutine_subscript")

@case("annotation_var")
def t(self): self.assertKind(IMP + "x: isroutine = handler\n", "isroutine_annotation")

@case("annotation_arg")
def t(self): self.assertKind(IMP + "def f(x: isroutine): pass\n", "isroutine_annotation")

@case("annotation_return")
def t(self): self.assertKind(IMP + "def f() -> isroutine: pass\n", "isroutine_annotation")

@case("base")
def t(self): self.assertKind(IMP + "class C(isroutine): pass\n", "isroutine_as_base")

@case("isinstance_arg")
def t(self): self.assertKind(IMP + "ok = isinstance(x, isroutine)\n", "isroutine_isinstance")

@case("issubclass_arg")
def t(self): self.assertKind(IMP + "ok = issubclass(x, isroutine)\n", "isroutine_isinstance")

@case("bare_assign")
def t(self): self.assertKind(IMP + "alias = isroutine\n", "bare_isroutine")

@case("bare_return")
def t(self): self.assertKind(IMP + "def f():\n    return isroutine\n", "bare_isroutine")

@case("bare_list")
def t(self): self.assertKind(IMP + "xs = [isroutine]\n", "bare_isroutine")

@case("dynamic_starred")
def t(self):
    r = scan(IMP + "ok = isroutine(*args)\n")
    self.assertEqual(r["dynamic_skipped"], 1); self.assertFalse(r["clean"])

@case("dynamic_kwargs")
def t(self):
    r = scan(IMP + "ok = isroutine(**kw)\n")
    self.assertEqual(r["dynamic_skipped"], 1); self.assertFalse(r["clean"])

@case("foreign_import")
def t(self):
    r = scan("from other import isroutine\nok = isroutine(1)\n")
    self.assertEqual(r["foreign_sites"], 1); self.assertEqual(r["denominator"], 0); self.assertFalse(r["clean"])

@case("foreign_attribute")
def t(self):
    r = scan("ok = other.isroutine(1)\n")
    self.assertEqual(r["foreign_sites"], 1); self.assertFalse(r["clean"])

@case("unimported_unknown")
def t(self):
    r = scan("ok = isroutine(handler)\n")
    self.assertEqual(r["status"], "unknown"); self.assertFalse(r["clean"])

@case("unimported_module_unknown")
def t(self):
    r = scan("ok = inspect.isroutine(handler)\n")
    self.assertEqual(r["status"], "unknown")

@case("star_unknown")
def t(self):
    r = scan("from inspect import *\nok = isroutine(handler)\n")
    self.assertEqual(r["status"], "unknown")

@case("conditional_unknown")
def t(self):
    r = scan("try:\n    from inspect import isroutine\nexcept ImportError:\n    pass\nok = isroutine(handler)\n")
    self.assertEqual(r["status"], "unknown"); self.assertFalse(r["clean"])

@case("shadowed_unknown")
def t(self):
    r = scan(IMP + "isroutine = other\nok = isroutine(handler)\n")
    self.assertEqual(r["status"], "unknown")

@case("parse_error_unknown")
def t(self):
    r = scan("def broken(:\n")
    self.assertEqual(r["status"], "unknown")

@case("no_sites_not_clean")
def t(self):
    r = scan("x = 1\n")
    self.assertEqual(r["status"], "no_sites"); self.assertFalse(r["clean"])

@case("bad_input_none")
def t(self): self.assertEqual(scan_sources(None)["status"], "bad_input")

@case("bad_input_value")
def t(self): self.assertEqual(scan_sources({"a.py": 1})["status"], "bad_input")

@case("bad_input_exclusions")
def t(self): self.assertEqual(scan(IMP + "ok = isroutine(handler)\n", exclusions="x")["status"], "bad_input")

@case("no_sources")
def t(self): self.assertEqual(scan_sources({})["status"], "no_sources")

@case("denominator_counts_safe_and_findings")
def t(self):
    r = scan(IMP + "a = isroutine(handler)\nb = isroutine(1)\n")
    self.assertEqual(r["denominator"], 2); self.assertEqual(r["safe"], 1)

@case("identity_line_move_stable")
def t(self):
    a = scan(IMP + "b = isroutine(1)\n")["findings"][0]["identity"]
    b = scan(IMP + "\n\n\nb = isroutine(1)\n")["findings"][0]["identity"]
    self.assertEqual(a, b)

@case("identity_path_sensitive")
def t(self):
    a = scan(IMP + "b = isroutine(1)\n", path="pkg/a.py")["findings"][0]["identity"]
    b = scan(IMP + "b = isroutine(1)\n", path="pkg/b.py")["findings"][0]["identity"]
    self.assertNotEqual(a, b)

@case("no_raw_source")
def t(self):
    r = scan(IMP + "secret_name = isroutine(1)\n")
    self.assertNotIn("secret_name", repr(r["findings"]))

@case("test_exempt_counted")
def t(self):
    r = scan(IMP + "ok = isroutine(1)\n", path="tests/test_x.py")
    self.assertEqual(r["exempt_sites"], 1); self.assertEqual(r["denominator"], 0)

@case("test_opt_in")
def t(self):
    r = scan(IMP + "ok = isroutine(1)\n", path="tests/test_x.py", include_tests=True)
    self.assertEqual(r["counts"]["isroutine_shape"], 1)

@case("exclusion_applies")
def t(self):
    src = IMP + "ok = isroutine(1)\n"
    ident = scan(src)["findings"][0]["identity"]
    r = scan(src, exclusions=[ident])
    self.assertEqual(r["excluded"], 1); self.assertEqual(r["findings"], []); self.assertTrue(r["clean"])

@case("exclusion_unused_named")
def t(self):
    r = scan(IMP + "ok = isroutine(handler)\n", exclusions=["deadbeef"])
    self.assertEqual(r["unused_exclusions"], ["deadbeef"])

@case("nested_target_in_foreign_call")
def t(self):
    r = scan(IMP + "ok = other.wrap(isroutine(1))\n")
    self.assertEqual(r["counts"]["isroutine_shape"], 1)

@case("nested_target_in_safe_arg")
def t(self):
    r = scan(IMP + "ok = isroutine(isroutine(1))\n")
    self.assertEqual(r["counts"]["isroutine_shape"], 1)

@case("ratchet_pass_same")
def t(self):
    src = IMP + "ok = isroutine(1)\n"
    self.assertTrue(check_ratchet(scan(src), scan(src))["passed"])

@case("ratchet_removed_passes")
def t(self):
    base = scan(IMP + "ok = isroutine(1)\n")
    cur = scan(IMP + "ok = isroutine(handler)\n")
    r = check_ratchet(base, cur)
    self.assertTrue(r["passed"]); self.assertEqual(len(r["removed"]), 1)

@case("ratchet_new_fails")
def t(self):
    base = scan(IMP + "ok = isroutine(handler)\n")
    cur = scan(IMP + "ok = isroutine(1)\n")
    r = check_ratchet(base, cur)
    self.assertFalse(r["passed"]); self.assertEqual(len(r["new"]), 1)

@case("ratchet_unknown_cannot_pass")
def t(self):
    base = scan(IMP + "ok = isroutine(handler)\n")
    cur = scan("ok = isroutine(handler)\n")
    self.assertFalse(check_ratchet(base, cur)["passed"])

@case("ratchet_bad_input")
def t(self): self.assertFalse(check_ratchet(None, {})["passed"])

@case("counts_all_kinds_present")
def t(self):
    r = scan(IMP + "ok = isroutine(handler)\n")
    self.assertEqual(len(r["counts"]), 8)


for _name, _fn in CASES:
    setattr(IsroutineContractTests, f"test_{_name}", _fn)

if __name__ == "__main__":
    unittest.main()
