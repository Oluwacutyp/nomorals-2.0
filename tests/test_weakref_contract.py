import unittest

from nomorals.agents.weakref_contract import check_ratchet, scan

HEAD = "import weakref\nfrom weakref import ref, proxy, WeakMethod, WeakKeyDictionary, WeakValueDictionary, WeakSet, finalize\nclass A:\n    pass\n"


def run(body, head=HEAD):
    return scan({"m.py": head + body})


def kinds(result):
    return [f["kind"] for f in result["findings"]]


class WeakrefContractTests(unittest.TestCase):
    def test_clean_ref(self):
        r = run("a = A()\nr = ref(a)\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["safe"]["ref"], 1)

    def test_ref_int_literal(self):
        r = run("r = ref(1)\n")
        self.assertEqual(kinds(r), ["non_weakrefable_target"])

    def test_ref_str_and_list_and_none(self):
        r = run("a = ref('x')\nb = ref([])\nc = ref(None)\n")
        self.assertEqual(kinds(r), ["non_weakrefable_target"] * 3)

    def test_ref_bound_bad_name(self):
        r = run("x = []\nr = ref(x)\n")
        self.assertEqual(kinds(r), ["non_weakrefable_target"])

    def test_ref_object_call(self):
        r = run("r = ref(object())\n")
        self.assertEqual(kinds(r), ["non_weakrefable_target"])

    def test_ref_set_ok(self):
        r = run("r = ref(set())\ns = ref({1, 2})\n")
        self.assertEqual(r["verdict"], "clean")

    def test_ref_function_and_class_ok(self):
        r = run("def f():\n    pass\nr = ref(f)\ns = ref(A)\n")
        self.assertEqual(r["verdict"], "clean")

    def test_slots_without_weakref(self):
        r = run("class S:\n    __slots__ = ('x',)\ns = S()\nr = ref(s)\n")
        self.assertEqual(kinds(r), ["non_weakrefable_target"])

    def test_slots_with_weakref_ok(self):
        r = run("class S:\n    __slots__ = ('x', '__weakref__')\n"
                "s = S()\nr = ref(s)\n")
        self.assertEqual(r["verdict"], "clean")

    def test_slots_child_of_normal_ok(self):
        r = run("class S(A):\n    __slots__ = ('x',)\n"
                "s = S()\nr = ref(s)\n")
        self.assertEqual(r["verdict"], "clean")

    def test_slots_direct_instance(self):
        r = run("class S:\n    __slots__ = ('x',)\nr = ref(S())\n")
        self.assertEqual(kinds(r), ["non_weakrefable_target"])

    def test_ref_shape(self):
        r = run("a = ref()\nb = ref(A(), lambda r: None, 1)\n"
                "c = ref(A(), callback=lambda r: None)\n")
        self.assertEqual(kinds(r), ["call_shape"] * 3)

    def test_proxy_bad_target_and_shape(self):
        r = run("p = proxy(1)\nq = proxy(A(), callback=lambda r: None)\n")
        self.assertEqual(kinds(r),
                         ["non_weakrefable_target", "call_shape"])

    def test_callback_non_callable(self):
        r = run("r = ref(A(), 1)\n")
        self.assertEqual(kinds(r), ["callback_contract"])

    def test_callback_zero_arity(self):
        r = run("def cb():\n    pass\nr = ref(A(), cb)\n")
        self.assertEqual(kinds(r), ["callback_contract"])

    def test_callback_two_arity(self):
        r = run("r = ref(A(), lambda a, b: None)\n")
        self.assertEqual(kinds(r), ["callback_contract"])

    def test_callback_ok_forms(self):
        r = run("def cb(r):\n    pass\na = ref(A(), cb)\n"
                "b = ref(A(), lambda *args: None)\n"
                "c = ref(A(), lambda r=None: None)\n")
        self.assertEqual(r["verdict"], "clean")

    def test_callback_async(self):
        r = run("async def cb(r):\n    pass\nr = ref(A(), cb)\n")
        self.assertEqual(kinds(r), ["callback_contract"])

    def test_callback_kwonly_required(self):
        r = run("def cb(r, *, flag):\n    pass\nr = ref(A(), cb)\n")
        self.assertEqual(kinds(r), ["callback_contract"])

    def test_weak_method_plain_function(self):
        r = run("def f():\n    pass\nw = WeakMethod(f)\n")
        self.assertEqual(kinds(r), ["weak_method_target"])

    def test_weak_method_literal_and_lambda(self):
        r = run("a = WeakMethod(1)\nb = WeakMethod(lambda: None)\n")
        self.assertEqual(kinds(r), ["weak_method_target"] * 2)

    def test_weak_method_attribute_dynamic(self):
        r = run("class B:\n    def m(self):\n        pass\n"
                "b = B()\nw = WeakMethod(b.m)\n")
        self.assertEqual(r["verdict"], "clean")

    def test_weak_method_shape(self):
        r = run("w = WeakMethod()\n")
        self.assertEqual(kinds(r), ["call_shape"])

    def test_finalize_bad_target(self):
        r = run("f = finalize(1, print)\n")
        self.assertEqual(kinds(r), ["non_weakrefable_target"])

    def test_finalize_non_callable(self):
        r = run("f = finalize(A(), 1)\n")
        self.assertEqual(kinds(r), ["callback_contract"])

    def test_finalize_async(self):
        r = run("async def clean():\n    pass\n"
                "f = finalize(A(), clean)\n")
        self.assertEqual(kinds(r), ["callback_contract"])

    def test_finalize_arity(self):
        r = run("def clean(x, y):\n    pass\n"
                "f = finalize(A(), clean, 1)\n")
        self.assertEqual(kinds(r), ["callback_contract"])

    def test_finalize_arity_ok(self):
        r = run("def clean(x):\n    pass\n"
                "f = finalize(A(), clean, 1)\n")
        self.assertEqual(r["verdict"], "clean")

    def test_finalize_shape(self):
        r = run("f = finalize(A())\n")
        self.assertEqual(kinds(r), ["call_shape"])

    def test_finalize_bound_method_of_target(self):
        r = run("class B:\n    def clean(self):\n        pass\n"
                "b = B()\nf = finalize(b, b.clean)\n")
        self.assertEqual(kinds(r), ["finalize_references_target"])

    def test_finalize_target_as_argument(self):
        r = run("a = A()\nf = finalize(a, print, a)\n")
        self.assertEqual(kinds(r), ["finalize_references_target"])

    def test_finalize_lambda_captures_target(self):
        r = run("a = A()\nf = finalize(a, lambda: print(a))\n")
        self.assertEqual(kinds(r), ["finalize_references_target"])

    def test_finalize_other_object_ok(self):
        r = run("a = A()\nb = A()\nf = finalize(a, print, b)\n")
        self.assertEqual(r["verdict"], "clean")

    def test_wkd_int_key(self):
        r = run("d = WeakKeyDictionary({1: 'x'})\n")
        self.assertEqual(kinds(r), ["collection_member"])

    def test_wkd_ok_key(self):
        r = run("a = A()\nd = WeakKeyDictionary({a: 'x'})\n")
        self.assertEqual(r["verdict"], "clean")

    def test_wkd_kwarg_key(self):
        r = run("d = WeakKeyDictionary(a=1)\n")
        self.assertEqual(kinds(r), ["collection_member"])

    def test_wkd_unhashable_eq(self):
        r = run("class E:\n    def __eq__(self, other):\n"
                "        return True\nd = WeakKeyDictionary({E(): 1})\n")
        self.assertEqual(kinds(r), ["collection_member"])

    def test_wkd_eq_with_hash_ok(self):
        r = run("class E:\n    def __eq__(self, other):\n"
                "        return True\n    __hash__ = object.__hash__\n"
                "d = WeakKeyDictionary({E(): 1})\n")
        self.assertEqual(r["verdict"], "clean")

    def test_wkd_pairs_int_key(self):
        r = run("d = WeakKeyDictionary([(1, 'x')])\n")
        self.assertEqual(kinds(r), ["collection_member"])

    def test_wvd_int_value(self):
        r = run("d = WeakValueDictionary({'a': 1})\n")
        self.assertEqual(kinds(r), ["collection_member"])

    def test_wvd_kwarg_value_bad_and_ok(self):
        r = run("a = A()\nd = WeakValueDictionary(x=a)\n"
                "e = WeakValueDictionary(y=1)\n")
        self.assertEqual(kinds(r), ["collection_member"])

    def test_weak_set_int_element(self):
        r = run("s = WeakSet([1])\n")
        self.assertEqual(kinds(r), ["collection_member"])

    def test_weak_set_unhashable_element(self):
        r = run("s = WeakSet([{1, 2}])\n")
        self.assertEqual(kinds(r), ["collection_member"])

    def test_weak_set_ok_and_shape(self):
        r = run("a = A()\ns = WeakSet([a])\nt = WeakSet([], [])\n")
        self.assertEqual(kinds(r), ["call_shape"])

    def test_collection_subscript_mutation(self):
        r = run("d = WeakKeyDictionary()\nd[1] = 'x'\n"
                "e = WeakValueDictionary()\ne['a'] = 1\n")
        self.assertEqual(kinds(r), ["collection_member"] * 2)

    def test_collection_mutation_ok(self):
        r = run("a = A()\nd = WeakKeyDictionary()\nd[a] = 'x'\n"
                "s = WeakSet()\ns.add(a)\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["safe"]["collection_mutation"], 2)

    def test_weak_set_add_bad(self):
        r = run("s = WeakSet()\ns.add(1)\n")
        self.assertEqual(kinds(r), ["collection_member"])

    def test_collection_update_bad(self):
        r = run("d = WeakKeyDictionary()\nd.update({1: 'x'})\n"
                "s = WeakSet()\ns.update([2])\n")
        self.assertEqual(kinds(r), ["collection_member"] * 2)

    def test_collection_setdefault_bad(self):
        r = run("d = WeakValueDictionary()\nd.setdefault('a', 1)\n")
        self.assertEqual(kinds(r), ["collection_member"])

    def test_foreign_mutation_outside_denominator(self):
        r = run("d = {}\nd[1] = 'x'\n")
        self.assertEqual(r["verdict"], "no_sites")

    def test_getweakref_shape(self):
        r = run("a = weakref.getweakrefcount(1)\n"
                "b = weakref.getweakrefs()\n"
                "c = weakref.getweakrefcount(object=1)\n")
        self.assertEqual(kinds(r), ["call_shape"] * 2)
        self.assertEqual(r["safe"]["getweakrefcount"], 1)

    def test_module_alias(self):
        r = scan({"m.py": "import weakref as wr\nr = wr.ref(1)\n"})
        self.assertEqual(kinds(r), ["non_weakrefable_target"])

    def test_proxy_type_subclass(self):
        r = scan({"m.py": "from weakref import ProxyType\n"
                          "class P(ProxyType):\n    pass\n"})
        self.assertEqual(kinds(r), ["proxy_type_subclass"])

    def test_callable_proxy_type_subclass(self):
        r = scan({"m.py": "import weakref\n"
                          "class P(weakref.CallableProxyType):\n"
                          "    pass\n"})
        self.assertEqual(kinds(r), ["proxy_type_subclass"])

    def test_nested_proxy_subclass_unknown(self):
        r = scan({"m.py": "from weakref import ProxyType\n"
                          "def f():\n    class P(ProxyType):\n"
                          "        pass\n"})
        self.assertEqual(r["verdict"], "unknown")

    def test_shadowed_marker_unknown(self):
        r = scan({"m.py": "from weakref import ref\nref = print\n"
                          "r = ref(1)\n"})
        self.assertEqual(r["verdict"], "unknown")

    def test_starred_unknown(self):
        r = run("args = (A(),)\nr = ref(*args)\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_dynamic_target_skipped_not_unknown(self):
        r = run("def f(obj):\n    return ref(obj)\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertGreaterEqual(r["dynamic_skipped"], 1)

    def test_dynamic_callback_skipped(self):
        r = run("def f(cb):\n    return ref(A(), cb)\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertGreaterEqual(r["dynamic_skipped"], 1)

    def test_parse_error_unknown(self):
        r = scan({"m.py": "def broken(:\n"})
        self.assertEqual(r["verdict"], "unknown")

    def test_no_sites_never_clean(self):
        r = scan({"m.py": "x = 1\n"})
        self.assertEqual(r["verdict"], "no_sites")

    def test_bad_input_and_empty(self):
        self.assertEqual(scan("nope")["verdict"], "bad_input")
        self.assertEqual(scan({})["verdict"], "no_sources")
        self.assertEqual(scan({"m.py": 1})["verdict"], "bad_input")

    def test_identity_line_move_stable(self):
        a = run("r = ref(1)\n")
        b = run("\n\nr = ref(1)\n")
        self.assertEqual(a["findings"][0]["id"], b["findings"][0]["id"])

    def test_no_raw_source_in_finding(self):
        r = run("r = ref('secret-value')\n")
        self.assertNotIn("secret-value", str(r["findings"]))

    def test_test_path_exempt_and_opt_in(self):
        src = {"tests/test_m.py": HEAD + "r = ref(1)\n"}
        r = scan(src)
        self.assertEqual(r["exempted"], 1)
        self.assertEqual(r["verdict"], "no_sites")
        r2 = scan(src, include_tests=True)
        self.assertEqual(kinds(r2), ["non_weakrefable_target"])

    def test_exclusions_counted_and_unused_named(self):
        r = run("r = ref(1)\n")
        fid = r["findings"][0]["id"]
        r2 = run("r = ref(1)\n")
        r2 = scan({"m.py": HEAD + "r = ref(1)\n"},
                  exclusions=(fid, "deadbeefdeadbeef"))
        self.assertEqual(r2["verdict"], "clean")
        self.assertEqual(r2["exclusions_used"], [fid])
        self.assertEqual(r2["exclusions_unused"], ["deadbeefdeadbeef"])

    def test_ratchet_ok_regression_unknown(self):
        clean = run("a = A()\nr = ref(a)\n")
        self.assertTrue(check_ratchet([], clean)["passed"])
        bad = run("r = ref(1)\n")
        reg = check_ratchet([], bad)
        self.assertEqual(reg["verdict"], "regression")
        self.assertFalse(reg["passed"])
        ok = check_ratchet([bad["findings"][0]["id"]], bad)
        self.assertTrue(ok["passed"])
        unknown = scan({"m.py": "def broken(:\n"})
        self.assertEqual(check_ratchet([], unknown)["verdict"],
                         "unknown_scan")

    def test_denominator_counts_sites(self):
        r = run("a = A()\nr = ref(a)\nd = WeakKeyDictionary()\n"
                "d[a] = 1\ns = WeakSet([a])\n")
        self.assertEqual(r["sites"], 4)
        self.assertEqual(r["verdict"], "clean")


if __name__ == "__main__":
    unittest.main()
