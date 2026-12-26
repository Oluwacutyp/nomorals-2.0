import unittest

from nomorals.agents.isgenerator_contract import check_ratchet, scan_sources

IMP = "from inspect import isgenerator\n"
MOD = "import inspect\n"


def scan(src, path="pkg/mod.py", **kw):
    return scan_sources({path: src}, **kw)


class IsgeneratorContractTests(unittest.TestCase):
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
def t(self): self.assertClean(IMP + "ok = isgenerator(handler)\n")

@case("safe_keyword")
def t(self): self.assertClean(IMP + "ok = isgenerator(object=handler)\n")

@case("safe_module_attr")
def t(self): self.assertClean(MOD + "ok = inspect.isgenerator(handler)\n")

@case("safe_alias")
def t(self): self.assertClean("from inspect import isgenerator as is_fn\nok = is_fn(handler)\n")

@case("safe_module_alias")
def t(self): self.assertClean("import inspect as ins\nok = ins.isgenerator(handler)\n")

@case("safe_attribute_arg")
def t(self): self.assertClean(IMP + "ok = isgenerator(obj.handler)\n")

@case("safe_call_arg")
def t(self): self.assertClean(IMP + "ok = isgenerator(get_handler())\n")

@case("safe_lambda_arg")
def t(self): self.assertClean(IMP + "ok = isgenerator(lambda: 1)\n")

@case("shape_int")
def t(self): self.assertKind(IMP + "ok = isgenerator(1)\n", "isgenerator_shape")

@case("shape_str")
def t(self): self.assertKind(IMP + "ok = isgenerator('x')\n", "isgenerator_shape")

@case("shape_none")
def t(self): self.assertKind(IMP + "ok = isgenerator(None)\n", "isgenerator_shape")

@case("shape_bool")
def t(self): self.assertKind(IMP + "ok = isgenerator(True)\n", "isgenerator_shape")

@case("shape_list")
def t(self): self.assertKind(IMP + "ok = isgenerator([1])\n", "isgenerator_shape")

@case("shape_dict")
def t(self): self.assertKind(IMP + "ok = isgenerator({'a': 1})\n", "isgenerator_shape")

@case("shape_tuple")
def t(self): self.assertKind(IMP + "ok = isgenerator((1, 2))\n", "isgenerator_shape")

@case("shape_negative")
def t(self): self.assertKind(IMP + "ok = isgenerator(-1)\n", "isgenerator_shape")

@case("shape_keyword_literal")
def t(self): self.assertKind(IMP + "ok = isgenerator(object=1)\n", "isgenerator_shape")

@case("shape_module_attr")
def t(self): self.assertKind(MOD + "ok = inspect.isgenerator(1)\n", "isgenerator_shape")

@case("call_no_args")
def t(self): self.assertKind(IMP + "ok = isgenerator()\n", "isgenerator_call")

@case("call_two_args")
def t(self): self.assertKind(IMP + "ok = isgenerator(a, b)\n", "isgenerator_call")

@case("call_unknown_keyword")
def t(self): self.assertKind(IMP + "ok = isgenerator(handler, strict=True)\n", "isgenerator_call")

@case("call_wrong_keyword")
def t(self): self.assertKind(IMP + "ok = isgenerator(obj=handler)\n", "isgenerator_call")

@case("call_duplicate_object")
def t(self): self.assertKind(IMP + "ok = isgenerator(handler, object=handler)\n", "isgenerator_call")

@case("decorator")
def t(self): self.assertKind(IMP + "@isgenerator\ndef f(): pass\n", "isgenerator_as_decorator")

@case("decorator_class")
def t(self): self.assertKind(IMP + "@isgenerator\nclass C: pass\n", "isgenerator_as_decorator")

@case("subscript")
def t(self): self.assertKind(IMP + "x = isgenerator[int]\n", "isgenerator_subscript")

@case("annotation_var")
def t(self): self.assertKind(IMP + "x: isgenerator = handler\n", "isgenerator_annotation")

@case("annotation_arg")
def t(self): self.assertKind(IMP + "def f(x: isgenerator): pass\n", "isgenerator_annotation")

@case("annotation_return")
def t(self): self.assertKind(IMP + "def f() -> isgenerator: pass\n", "isgenerator_annotation")

@case("base")
def t(self): self.assertKind(IMP + "class C(isgenerator): pass\n", "isgenerator_as_base")

@case("isinstance_arg")
def t(self): self.assertKind(IMP + "ok = isinstance(x, isgenerator)\n", "isgenerator_isinstance")

@case("issubclass_arg")
def t(self): self.assertKind(IMP + "ok = issubclass(x, isgenerator)\n", "isgenerator_isinstance")

@case("bare_assign")
def t(self): self.assertKind(IMP + "alias = isgenerator\n", "bare_isgenerator")

@case("bare_return")
def t(self): self.assertKind(IMP + "def f():\n    return isgenerator\n", "bare_isgenerator")

@case("bare_list")
def t(self): self.assertKind(IMP + "xs = [isgenerator]\n", "bare_isgenerator")

@case("dynamic_starred")
def t(self):
    r = scan(IMP + "ok = isgenerator(*args)\n")
    self.assertEqual(r["dynamic_skipped"], 1); self.assertFalse(r["clean"])

@case("dynamic_kwargs")
def t(self):
    r = scan(IMP + "ok = isgenerator(**kw)\n")
    self.assertEqual(r["dynamic_skipped"], 1); self.assertFalse(r["clean"])

@case("foreign_import")
def t(self):
    r = scan("from other import isgenerator\nok = isgenerator(1)\n")
    self.assertEqual(r["foreign_sites"], 1); self.assertEqual(r["denominator"], 0); self.assertFalse(r["clean"])

@case("foreign_attribute")
def t(self):
    r = scan("ok = other.isgenerator(1)\n")
    self.assertEqual(r["foreign_sites"], 1); self.assertFalse(r["clean"])

@case("unimported_unknown")
def t(self):
    r = scan("ok = isgenerator(handler)\n")
    self.assertEqual(r["status"], "unknown"); self.assertFalse(r["clean"])

@case("unimported_module_unknown")
def t(self):
    r = scan("ok = inspect.isgenerator(handler)\n")
    self.assertEqual(r["status"], "unknown")

@case("star_unknown")
def t(self):
    r = scan("from inspect import *\nok = isgenerator(handler)\n")
    self.assertEqual(r["status"], "unknown")

@case("conditional_unknown")
def t(self):
    r = scan("try:\n    from inspect import isgenerator\nexcept ImportError:\n    pass\nok = isgenerator(handler)\n")
    self.assertEqual(r["status"], "unknown"); self.assertFalse(r["clean"])

@case("shadowed_unknown")
def t(self):
    r = scan(IMP + "isgenerator = other\nok = isgenerator(handler)\n")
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
def t(self): self.assertEqual(scan(IMP + "ok = isgenerator(handler)\n", exclusions="x")["status"], "bad_input")

@case("no_sources")
def t(self): self.assertEqual(scan_sources({})["status"], "no_sources")

@case("denominator_counts_safe_and_findings")
def t(self):
    r = scan(IMP + "a = isgenerator(handler)\nb = isgenerator(1)\n")
    self.assertEqual(r["denominator"], 2); self.assertEqual(r["safe"], 1)

@case("identity_line_move_stable")
def t(self):
    a = scan(IMP + "b = isgenerator(1)\n")["findings"][0]["identity"]
    b = scan(IMP + "\n\n\nb = isgenerator(1)\n")["findings"][0]["identity"]
    self.assertEqual(a, b)

@case("identity_path_sensitive")
def t(self):
    a = scan(IMP + "b = isgenerator(1)\n", path="pkg/a.py")["findings"][0]["identity"]
    b = scan(IMP + "b = isgenerator(1)\n", path="pkg/b.py")["findings"][0]["identity"]
    self.assertNotEqual(a, b)

@case("no_raw_source")
def t(self):
    r = scan(IMP + "secret_name = isgenerator(1)\n")
    self.assertNotIn("secret_name", repr(r["findings"]))

@case("test_exempt_counted")
def t(self):
    r = scan(IMP + "ok = isgenerator(1)\n", path="tests/test_x.py")
    self.assertEqual(r["exempt_sites"], 1); self.assertEqual(r["denominator"], 0)

@case("test_opt_in")
def t(self):
    r = scan(IMP + "ok = isgenerator(1)\n", path="tests/test_x.py", include_tests=True)
    self.assertEqual(r["counts"]["isgenerator_shape"], 1)

@case("exclusion_applies")
def t(self):
    src = IMP + "ok = isgenerator(1)\n"
    ident = scan(src)["findings"][0]["identity"]
    r = scan(src, exclusions=[ident])
    self.assertEqual(r["excluded"], 1); self.assertEqual(r["findings"], []); self.assertTrue(r["clean"])

@case("exclusion_unused_named")
def t(self):
    r = scan(IMP + "ok = isgenerator(handler)\n", exclusions=["deadbeef"])
    self.assertEqual(r["unused_exclusions"], ["deadbeef"])

@case("nested_target_in_foreign_call")
def t(self):
    r = scan(IMP + "ok = other.wrap(isgenerator(1))\n")
    self.assertEqual(r["counts"]["isgenerator_shape"], 1)

@case("nested_target_in_safe_arg")
def t(self):
    r = scan(IMP + "ok = isgenerator(isgenerator(1))\n")
    self.assertEqual(r["counts"]["isgenerator_shape"], 1)

@case("ratchet_pass_same")
def t(self):
    src = IMP + "ok = isgenerator(1)\n"
    self.assertTrue(check_ratchet(scan(src), scan(src))["passed"])

@case("ratchet_removed_passes")
def t(self):
    base = scan(IMP + "ok = isgenerator(1)\n")
    cur = scan(IMP + "ok = isgenerator(handler)\n")
    r = check_ratchet(base, cur)
    self.assertTrue(r["passed"]); self.assertEqual(len(r["removed"]), 1)

@case("ratchet_new_fails")
def t(self):
    base = scan(IMP + "ok = isgenerator(handler)\n")
    cur = scan(IMP + "ok = isgenerator(1)\n")
    r = check_ratchet(base, cur)
    self.assertFalse(r["passed"]); self.assertEqual(len(r["new"]), 1)

@case("ratchet_unknown_cannot_pass")
def t(self):
    base = scan(IMP + "ok = isgenerator(handler)\n")
    cur = scan("ok = isgenerator(handler)\n")
    self.assertFalse(check_ratchet(base, cur)["passed"])

@case("ratchet_bad_input")
def t(self): self.assertFalse(check_ratchet(None, {})["passed"])

@case("counts_all_kinds_present")
def t(self):
    r = scan(IMP + "ok = isgenerator(handler)\n")
    self.assertEqual(len(r["counts"]), 8)


for _name, _fn in CASES:
    setattr(IsgeneratorContractTests, f"test_{_name}", _fn)

if __name__ == "__main__":
    unittest.main()
