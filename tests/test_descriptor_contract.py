import unittest

from nomorals.agents.descriptor_contract import check_ratchet, scan_sources


def scan(src, **kw):
    return scan_sources({"pkg/mod.py": src}, **kw)


def kinds(result):
    return [f["kind"] for f in result["findings"]]


COMPLETE = """
class D:
    def __get__(self, obj, objtype=None):
        return 1
    def __set__(self, obj, value):
        pass
    def __delete__(self, obj):
        pass
    def __set_name__(self, owner, name):
        pass
"""


class DescriptorContractTests(unittest.TestCase):
    def test_complete_clean(self):
        r = scan(COMPLETE)
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["counts"]["complete_descriptors"], 1)
        self.assertEqual(r["denominator"], 1)

    def test_read_only_counted_safe(self):
        r = scan("class D:\n    def __get__(self, obj, objtype=None):\n        return 1\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["counts"]["read_only_descriptors"], 1)

    def test_write_only_counted_safe(self):
        r = scan("class D:\n    def __set__(self, obj, value):\n        pass\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["counts"]["write_only_descriptors"], 1)

    def test_set_name_only_safe(self):
        r = scan("class D:\n    def __set_name__(self, owner, name):\n        pass\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["counts"]["set_name_only_descriptors"], 1)

    def test_get_arity_short(self):
        r = scan("class D:\n    def __get__(self, obj):\n        return 1\n")
        # objtype has no default in CPython call: 3 args delivered,
        # signature accepts only 2 -> TypeError. Wait: accepts check
        # is max positional 2 < argc 3.
        self.assertEqual(kinds(r), ["descriptor_arity"])

    def test_get_arity_extra_required(self):
        r = scan("class D:\n    def __get__(self, obj, objtype, extra):\n        return 1\n")
        self.assertEqual(kinds(r), ["descriptor_arity"])

    def test_get_varargs_safe(self):
        r = scan("class D:\n    def __get__(self, *args):\n        return 1\n")
        self.assertEqual(r["verdict"], "clean")

    def test_get_kwonly_required(self):
        r = scan("class D:\n    def __get__(self, obj, objtype=None, *, extra):\n        return 1\n")
        self.assertEqual(kinds(r), ["descriptor_arity"])

    def test_set_arity(self):
        r = scan("class D:\n    def __set__(self, obj):\n        pass\n")
        self.assertEqual(kinds(r), ["descriptor_arity"])

    def test_delete_arity(self):
        r = scan("class D:\n    def __delete__(self):\n        pass\n")
        self.assertEqual(kinds(r), ["descriptor_arity"])

    def test_set_name_arity(self):
        r = scan("class D:\n    def __set_name__(self, owner):\n        pass\n")
        self.assertEqual(kinds(r), ["descriptor_arity"])

    def test_static_get_needs_three(self):
        r = scan("class D:\n    @staticmethod\n    def __get__(obj, objtype=None):\n        return 1\n")
        self.assertEqual(kinds(r), ["descriptor_arity"])

    def test_static_get_three_safe(self):
        r = scan("class D:\n    @staticmethod\n    def __get__(desc, obj, objtype=None):\n        return 1\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["counts"]["staticmethod_descriptors"], 1)

    def test_static_set_two_safe(self):
        r = scan("class D:\n    @staticmethod\n    def __set__(obj, value):\n        pass\n")
        self.assertEqual(r["verdict"], "clean")

    def test_static_set_three_bad(self):
        r = scan("class D:\n    @staticmethod\n    def __set__(desc, obj, value):\n        pass\n")
        self.assertEqual(kinds(r), ["descriptor_arity"])

    def test_static_delete_one_safe(self):
        r = scan("class D:\n    @staticmethod\n    def __delete__(obj):\n        pass\n")
        self.assertEqual(r["verdict"], "clean")

    def test_static_set_name_two_safe(self):
        r = scan("class D:\n    @staticmethod\n    def __set_name__(owner, name):\n        pass\n")
        self.assertEqual(r["verdict"], "clean")

    def test_classmethod_get_not_callable(self):
        r = scan("class D:\n    @classmethod\n    def __get__(cls, obj, objtype=None):\n        return 1\n")
        self.assertEqual(kinds(r), ["descriptor_decorator"])

    def test_classmethod_set_not_callable(self):
        r = scan("class D:\n    @classmethod\n    def __set__(cls, obj, value):\n        pass\n")
        self.assertEqual(kinds(r), ["descriptor_decorator"])

    def test_classmethod_set_name_safe(self):
        r = scan("class D:\n    @classmethod\n    def __set_name__(cls, owner, name):\n        pass\n")
        self.assertEqual(r["verdict"], "clean")

    def test_async_get(self):
        r = scan("class D:\n    async def __get__(self, obj, objtype=None):\n        return 1\n")
        self.assertEqual(kinds(r), ["async_descriptor"])

    def test_async_set(self):
        r = scan("class D:\n    async def __set__(self, obj, value):\n        pass\n")
        self.assertEqual(kinds(r), ["async_descriptor"])

    def test_async_set_name(self):
        r = scan("class D:\n    async def __set_name__(self, owner, name):\n        pass\n")
        self.assertEqual(kinds(r), ["async_descriptor"])

    def test_duplicate_get(self):
        src = ("class D:\n"
               "    def __get__(self, obj, objtype=None):\n        return 1\n"
               "    def __get__(self, obj, objtype=None):\n        return 2\n")
        r = scan(src)
        self.assertEqual(kinds(r), ["duplicate_descriptor"])

    def test_overwritten_none(self):
        src = ("class D:\n"
               "    def __get__(self, obj, objtype=None):\n        return 1\n"
               "    __get__ = None\n")
        r = scan(src)
        self.assertEqual(kinds(r), ["descriptor_overwritten"])

    def test_constant_only(self):
        r = scan("class D:\n    __get__ = None\n")
        self.assertEqual(kinds(r), ["descriptor_overwritten"])

    def test_lambda_safe(self):
        r = scan("class D:\n    __get__ = lambda self, obj, objtype=None: 1\n")
        self.assertEqual(r["verdict"], "clean")

    def test_lambda_arity(self):
        r = scan("class D:\n    __get__ = lambda self, obj: 1\n")
        self.assertEqual(kinds(r), ["descriptor_arity"])

    def test_assignment_name_unknown(self):
        r = scan("class D:\n    __get__ = other\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["counts"]["dynamic_skipped"], 1)

    def test_unknown_decorator_unknown(self):
        r = scan("class D:\n    @wrap\n    def __get__(self, obj, objtype=None):\n        return 1\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_property_combination_unknown(self):
        r = scan("class D:\n    @property\n    def __get__(self):\n        return 1\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_shadowed_staticmethod_unknown(self):
        src = ("staticmethod = wrap\nclass D:\n    @staticmethod\n"
               "    def __get__(a, b, c=None):\n        return 1\n")
        r = scan(src)
        self.assertEqual(r["verdict"], "unknown")

    def test_conditional_unknown(self):
        src = ("class D:\n    if FLAG:\n"
               "        def __get__(self, obj, objtype=None):\n"
               "            return 1\n")
        r = scan(src)
        self.assertEqual(r["verdict"], "unknown")

    def test_no_descriptor_no_sites(self):
        r = scan("class D:\n    def method(self):\n        pass\n")
        self.assertEqual(r["verdict"], "no_sites")
        self.assertEqual(r["denominator"], 0)

    def test_nested_class_judged(self):
        src = ("class Outer:\n    class Inner:\n"
               "        def __get__(self, obj):\n            return 1\n")
        r = scan(src)
        self.assertEqual(kinds(r), ["descriptor_arity"])
        self.assertEqual(r["findings"][0]["qualname"], "Outer.Inner")

    def test_parse_error_unknown(self):
        r = scan("class D(:\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_bad_input(self):
        self.assertEqual(scan_sources("nope")["verdict"], "bad_input")
        self.assertEqual(scan_sources({"a.py": 1})["verdict"],
                         "bad_input")

    def test_no_sources(self):
        self.assertEqual(scan_sources({})["verdict"], "no_sources")

    def test_identity_line_move_stable(self):
        src = "class D:\n    def __get__(self, obj):\n        return 1\n"
        a = scan(src)["findings"][0]["identity"]
        b = scan("\n\n" + src)["findings"][0]["identity"]
        self.assertEqual(a, b)

    def test_duplicates_distinct(self):
        src = ("class D:\n    def __get__(self, obj):\n        return 1\n"
               "class E:\n    def __get__(self, obj):\n        return 1\n")
        ids = [f["identity"] for f in scan(src)["findings"]]
        self.assertEqual(len(set(ids)), 2)

    def test_exempt_tests(self):
        r = scan_sources(
            {"tests/test_x.py":
             "class D:\n    def __get__(self, obj):\n        return 1\n"},
            exempt_tests=True)
        self.assertEqual(r["counts"]["test_exempt"], 1)
        self.assertEqual(r["verdict"], "no_sites")

    def test_exclusions_counted_unused_named(self):
        r = scan_sources({"pkg/mod.py": COMPLETE},
                         exclusions=("pkg/mod.py", "pkg/gone.py"))
        self.assertEqual(r["counts"]["excluded"], 1)
        self.assertEqual(r["unused_exclusions"], ["pkg/gone.py"])

    def test_findings_plus_unknown_blocks_clean(self):
        r = scan_sources({
            "a.py": "class D:\n    def __get__(self, obj):\n        return 1\n",
            "b.py": "class E:\n    __get__ = other\n"})
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(len(r["findings"]), 1)

    def test_ratchet_ok_and_tighten(self):
        r = scan("class D:\n    def __get__(self, obj):\n        return 1\n")
        ids = [f["identity"] for f in r["findings"]]
        self.assertEqual(check_ratchet(r, ids)["verdict"], "ok")
        clean = scan(COMPLETE)
        out = check_ratchet(clean, ids)
        self.assertEqual(out["verdict"], "ok")
        self.assertEqual(out["removed"], 1)

    def test_ratchet_regression_falling_total(self):
        two = scan("class D:\n    def __get__(self, obj):\n        return 1\n"
                   "class E:\n    def __set__(self, obj):\n        pass\n")
        ids = [f["identity"] for f in two["findings"]]
        one_new = scan("class F:\n    def __delete__(self):\n        pass\n")
        out = check_ratchet(one_new, ids)
        self.assertEqual(out["verdict"], "regression")

    def test_ratchet_unknown_never_passes(self):
        r = scan("class D:\n    __get__ = other\n")
        self.assertEqual(check_ratchet(r, [])["verdict"], "unknown")

    def test_ratchet_bad_input(self):
        self.assertEqual(check_ratchet({}, [])["verdict"], "bad_input")

    def test_denominator_judged_only(self):
        r = scan_sources({
            "a.py": COMPLETE,
            "b.py": "class E:\n    __get__ = other\n"})
        self.assertEqual(r["denominator"], 1)
        self.assertEqual(r["counts"]["sites"], 2)


if __name__ == "__main__":
    unittest.main()
