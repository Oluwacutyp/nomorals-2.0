import unittest

from nomorals.agents.property_contract import KINDS, check_ratchet, scan_sources


def scan(src, **kw):
    return scan_sources({"mod.py": src}, **kw)


def kinds(result):
    return [f["kind"] for f in result["findings"]]


COMPLETE = (
    "class C:\n"
    "    @property\n"
    "    def x(self):\n        return self._x\n"
    "    @x.setter\n"
    "    def x(self, v):\n        self._x = v\n"
    "    @x.deleter\n"
    "    def x(self):\n        del self._x\n"
)


class PropertyContractTests(unittest.TestCase):
    def test_complete_property_green(self):
        r = scan(COMPLETE)
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["counts"]["complete"], 1)
        self.assertEqual(r["denominator"], 3)

    def test_read_only_green(self):
        r = scan("class C:\n    @property\n    def x(self):\n        return 1\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["counts"]["read_only"], 1)

    def test_setter_name_mismatch_red(self):
        src = COMPLETE.replace("def x(self, v)", "def y(self, v)")
        r = scan(src)
        self.assertIn("accessor_name_mismatch", kinds(r))
        detail = [f["detail"] for f in r["findings"]
                  if f["kind"] == "accessor_name_mismatch"][0]
        self.assertIn("property=x", detail)
        self.assertIn("defined=y", detail)

    def test_deleter_name_mismatch(self):
        src = ("class C:\n    @property\n    def x(self):\n        return 1\n"
               "    @x.deleter\n    def z(self):\n        pass\n")
        self.assertEqual(kinds(scan(src)), ["accessor_name_mismatch"])

    def test_setter_before_getter_red(self):
        src = ("class C:\n    @x.setter\n    def x(self, v):\n        pass\n"
               "    @property\n    def x(self):\n        return 1\n")
        self.assertIn("accessor_without_property", kinds(scan(src)))

    def test_accessor_on_plain_attribute(self):
        src = "class C:\n    x = 5\n    @x.setter\n    def x(self, v):\n        pass\n"
        r = scan(src)
        self.assertEqual(kinds(r), ["accessor_without_property"])
        self.assertIn("prior=plain", r["findings"][0]["detail"])

    def test_accessor_on_cached_property(self):
        src = ("from functools import cached_property\n"
               "class C:\n    @cached_property\n    def x(self):\n        return 1\n"
               "    @x.setter\n    def x(self, v):\n        pass\n")
        r = scan(src)
        self.assertEqual(kinds(r), ["accessor_without_property"])
        self.assertIn("prior=cached", r["findings"][0]["detail"])

    def test_cached_property_alone_green(self):
        src = ("from functools import cached_property\n"
               "class C:\n    @cached_property\n    def x(self):\n        return 1\n")
        r = scan(src)
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["counts"]["cached"], 1)

    def test_accessor_on_module_name_unknown(self):
        src = ("x = make_property()\n"
               "class C:\n    @x.setter\n    def x(self, v):\n        pass\n")
        r = scan(src)
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["unknown"][0]["reason"], "accessor_on_module_name")

    def test_accessor_on_dynamic_unknown(self):
        src = ("class C:\n    x = make_property()\n"
               "    @x.setter\n    def x(self, v):\n        pass\n")
        r = scan(src)
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["unknown"][0]["reason"], "accessor_on_dynamic")

    def test_duplicate_getter_loses_setter(self):
        src = COMPLETE + "    @property\n    def x(self):\n        return 2\n"
        r = scan(src)
        self.assertEqual(kinds(r), ["duplicate_getter"])
        self.assertIn("lost=deleter,setter", r["findings"][0]["detail"])

    def test_duplicate_getter_no_loss_named(self):
        src = ("class C:\n    @property\n    def x(self):\n        return 1\n"
               "    @property\n    def x(self):\n        return 2\n")
        r = scan(src)
        self.assertEqual(kinds(r), ["duplicate_getter"])
        self.assertIn("lost=none", r["findings"][0]["detail"])

    def test_duplicate_setter_dead_accessor(self):
        src = COMPLETE + "    @x.setter\n    def x(self, v):\n        pass\n"
        self.assertEqual(kinds(scan(src)), ["duplicate_accessor"])

    def test_getter_accessor_replacement_is_duplicate(self):
        src = ("class C:\n    @property\n    def x(self):\n        return 1\n"
               "    @x.getter\n    def x(self):\n        return 2\n")
        self.assertEqual(kinds(scan(src)), ["duplicate_accessor"])

    def test_getter_arity_extra_required(self):
        src = "class C:\n    @property\n    def x(self, extra):\n        return extra\n"
        self.assertEqual(kinds(scan(src)), ["accessor_arity"])

    def test_getter_arity_no_self(self):
        src = "class C:\n    @property\n    def x():\n        return 1\n"
        self.assertEqual(kinds(scan(src)), ["accessor_arity"])

    def test_setter_arity_missing_value(self):
        src = ("class C:\n    @property\n    def x(self):\n        return 1\n"
               "    @x.setter\n    def x(self):\n        pass\n")
        self.assertEqual(kinds(scan(src)), ["accessor_arity"])

    def test_accessor_defaults_and_varargs_green(self):
        src = ("class C:\n    @property\n    def x(self, extra=1):\n        return extra\n"
               "    @x.setter\n    def x(self, *args):\n        pass\n")
        self.assertEqual(scan(src)["verdict"], "clean")

    def test_required_kwonly_arity_red(self):
        src = ("class C:\n    @property\n"
               "    def x(self, *, flag):\n        return flag\n")
        self.assertEqual(kinds(scan(src)), ["accessor_arity"])

    def test_async_getter_red(self):
        src = "class C:\n    @property\n    async def x(self):\n        return 1\n"
        self.assertEqual(kinds(scan(src)), ["async_accessor"])

    def test_async_setter_red(self):
        src = ("class C:\n    @property\n    def x(self):\n        return 1\n"
               "    @x.setter\n    async def x(self, v):\n        pass\n")
        self.assertEqual(kinds(scan(src)), ["async_accessor"])

    def test_property_overwritten_by_assignment(self):
        src = ("class C:\n    @property\n    def x(self):\n        return 1\n"
               "    x = 5\n")
        r = scan(src)
        self.assertEqual(kinds(r), ["property_overwritten"])
        self.assertIn("by=assignment", r["findings"][0]["detail"])

    def test_property_overwritten_by_method(self):
        src = ("class C:\n    @property\n    def x(self):\n        return 1\n"
               "    def x(self):\n        return 2\n")
        self.assertEqual(kinds(scan(src)), ["property_overwritten"])

    def test_annotation_only_does_not_overwrite(self):
        src = ("class C:\n    @property\n    def x(self):\n        return 1\n"
               "    x: int\n")
        self.assertEqual(scan(src)["verdict"], "clean")

    def test_property_call_form_green(self):
        src = ("def _get(self):\n    return 1\n"
               "def _set(self, v):\n    pass\n"
               "class C:\n    x = property(_get, _set)\n")
        r = scan(src)
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["counts"]["complete"], 1)

    def test_write_only_property_call_green(self):
        src = ("def _set(self, v):\n    pass\n"
               "class C:\n    x = property(fset=_set)\n")
        self.assertEqual(scan(src)["verdict"], "clean")

    def test_property_call_lambda_arity(self):
        src = "class C:\n    x = property(lambda self, extra: extra)\n"
        r = scan(src)
        self.assertEqual(kinds(r), ["accessor_arity"])
        self.assertIn("form=call", r["findings"][0]["detail"])

    def test_property_call_then_setter_green(self):
        src = ("class C:\n    x = property()\n"
               "    @x.setter\n    def x(self, v):\n        pass\n")
        self.assertEqual(scan(src)["verdict"], "clean")

    def test_property_call_splat_unknown(self):
        src = "class C:\n    x = property(*parts)\n"
        r = scan(src)
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["unknown"][0]["reason"], "property_call_splat")

    def test_subclass_override_not_duplicate(self):
        src = ("class A:\n    @property\n    def x(self):\n        return 1\n"
               "class B(A):\n    @property\n    def x(self):\n        return 2\n")
        self.assertEqual(scan(src)["verdict"], "clean")

    def test_subclass_setter_without_local_property_red(self):
        src = ("class A:\n    @property\n    def x(self):\n        return 1\n"
               "class B(A):\n    @x.setter\n    def x(self, v):\n        pass\n")
        self.assertEqual(kinds(scan(src)), ["accessor_without_property"])

    def test_shadowed_property_unknown(self):
        src = ("def property(fn):\n    return fn\n"
               "class C:\n    @property\n    def x(self):\n        return 1\n")
        r = scan(src)
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["unknown"][0]["reason"], "shadowed_property")

    def test_descriptor_combo_unknown(self):
        src = ("class C:\n    @staticmethod\n    @property\n"
               "    def x(self):\n        return 1\n")
        r = scan(src)
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["unknown"][0]["reason"], "descriptor_combo")

    def test_conditional_definition_unknown(self):
        src = ("class C:\n    if FLAG:\n        @property\n"
               "        def x(self):\n            return 1\n")
        r = scan(src)
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["counts"]["dynamic_skipped"], 1)

    def test_chained_accessor_unknown(self):
        src = "class C:\n    @A.x.setter\n    def x(self, v):\n        pass\n"
        r = scan(src)
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["unknown"][0]["reason"], "chained_accessor")

    def test_nested_class_qualname(self):
        src = ("class Outer:\n    class Inner:\n        @property\n"
               "        def x(self, extra):\n            return extra\n")
        r = scan(src)
        self.assertEqual(r["findings"][0]["qualname"], "Outer.Inner")

    def test_no_sites_never_clean(self):
        r = scan("class C:\n    def m(self):\n        return 1\n")
        self.assertEqual(r["verdict"], "no_sites")
        self.assertEqual(r["denominator"], 0)

    def test_parse_error_unknown(self):
        r = scan("class C:\n    @property\n    def x(:\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["unknown"][0]["reason"], "parse_error")

    def test_bad_input_and_empty(self):
        self.assertEqual(scan_sources("nope")["verdict"], "bad_input")
        self.assertEqual(scan_sources({})["verdict"], "no_sources")
        self.assertEqual(scan_sources({"a.py": 3})["verdict"], "bad_input")

    def test_identity_line_move_stable(self):
        src = "class C:\n    @property\n    def x(self, extra):\n        return extra\n"
        moved = "\n\n\n" + src
        a = scan(src)["findings"][0]["identity"]
        b = scan(moved)["findings"][0]["identity"]
        self.assertEqual(a, b)

    def test_duplicates_distinct_identities(self):
        src = ("class C:\n    @property\n    def x(self, extra):\n        return extra\n"
               "class D:\n    @property\n    def x(self, extra):\n        return extra\n")
        ids = [f["identity"] for f in scan(src)["findings"]]
        self.assertEqual(len(set(ids)), 2)

    def test_test_exemption_opt_in(self):
        src = "class C:\n    @property\n    def x(self, extra):\n        return extra\n"
        r = scan_sources({"tests/test_mod.py": src}, exempt_tests=True)
        self.assertEqual(r["counts"]["test_exempt"], 1)
        self.assertEqual(r["verdict"], "no_sites")
        r2 = scan_sources({"tests/test_mod.py": src})
        self.assertEqual(r2["verdict"], "findings")

    def test_exclusions_counted_and_unused_named(self):
        src = "class C:\n    @property\n    def x(self):\n        return 1\n"
        r = scan_sources({"a.py": src, "b.py": src},
                         exclusions=("b.py", "gone.py"))
        self.assertEqual(r["counts"]["excluded"], 1)
        self.assertEqual(r["unused_exclusions"], ["gone.py"])

    def test_findings_plus_unknown_blocks_clean(self):
        src = ("class C:\n    @property\n    def x(self, extra):\n        return extra\n"
               "    @staticmethod\n    @property\n"
               "    def y(self):\n        return 1\n")
        r = scan(src)
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(kinds(r), ["accessor_arity"])

    def test_kinds_complete(self):
        self.assertEqual(len(KINDS), 7)

    def test_ratchet_ok_tighten_regression_unknown(self):
        bad = scan("class C:\n    @property\n    def x(self, e):\n        return e\n")
        ids = [f["identity"] for f in bad["findings"]]
        self.assertEqual(check_ratchet(bad, ids)["verdict"], "ok")
        clean = scan(COMPLETE)
        self.assertEqual(check_ratchet(clean, ids)["removed"], 1)
        self.assertEqual(check_ratchet(bad, [])["verdict"], "regression")
        # falling total with a new identity is still a regression
        other = scan("class D:\n    @property\n    def y(self, e):\n        return e\n")
        self.assertEqual(check_ratchet(other, ids + ["extra"])["verdict"],
                         "regression")
        unknown = scan("class C:\n    x = property(*p)\n")
        self.assertEqual(check_ratchet(unknown, [])["verdict"], "unknown")
        self.assertEqual(check_ratchet("nope", [])["verdict"], "bad_input")


if __name__ == "__main__":
    unittest.main()
