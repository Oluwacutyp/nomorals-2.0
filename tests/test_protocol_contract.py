import unittest
from nomorals.agents.protocol_contract import scan, check_ratchet

IMP = "from typing import Protocol, runtime_checkable\n"

def kinds(src, **kw):
    r = scan({"m.py": IMP + src}, **kw)
    return r, [f["kind"] for f in r["findings"]]

class T(unittest.TestCase):
    def test_plain_protocol_safe(self):
        r, k = kinds("class P(Protocol):\n def m(self): ...\n")
        self.assertEqual(k, []); self.assertEqual(r["safe"]["plain_protocol"], 1)
        self.assertEqual(r["verdict"], "clean")
    def test_runtime_protocol_safe(self):
        r, k = kinds("@runtime_checkable\nclass P(Protocol):\n def m(self): ...\n")
        self.assertEqual(k, []); self.assertEqual(r["safe"]["runtime_protocol"], 1)
    def test_non_protocol_base(self):
        _, k = kinds("class B: pass\nclass P(B, Protocol):\n def m(self): ...\n")
        self.assertEqual(k, ["protocol_non_protocol_base"])
    def test_object_base(self):
        _, k = kinds("class P(object, Protocol):\n def m(self): ...\n")
        self.assertEqual(k, ["protocol_non_protocol_base"])
    def test_generic_base_safe(self):
        src = ("from typing import Generic, TypeVar\nT = TypeVar('T')\n"
               "class P(Generic[T], Protocol):\n def m(self): ...\n")
        _, k = kinds(src); self.assertEqual(k, [])
    def test_protocol_subscript_safe(self):
        src = ("from typing import TypeVar\nT = TypeVar('T')\n"
               "class P(Protocol[T]):\n def m(self): ...\n")
        _, k = kinds(src); self.assertEqual(k, [])
    def test_protocol_parent_safe(self):
        _, k = kinds("class P(Protocol):\n def m(self): ...\n"
                     "class Q(P, Protocol): pass\n")
        self.assertEqual(k, [])
    def test_unknown_base_unknown(self):
        r, k = kinds("class P(Imported, Protocol):\n def m(self): ...\n")
        self.assertEqual(k, []); self.assertGreater(r["unknown"], 0)
    def test_runtime_on_plain(self):
        _, k = kinds("@runtime_checkable\nclass P:\n def m(self): ...\n")
        self.assertEqual(k, ["runtime_checkable_non_protocol"])
    def test_runtime_on_concrete_subclass(self):
        _, k = kinds("class P(Protocol):\n def m(self): ...\n"
                     "@runtime_checkable\nclass S(P):\n def m(self): pass\n")
        self.assertEqual(k, ["runtime_checkable_non_protocol"])
    def test_runtime_unknown_base_unknown(self):
        r, k = kinds("@runtime_checkable\nclass P(Imported): pass\n")
        self.assertEqual(k, []); self.assertGreater(r["unknown"], 0)
    def test_runtime_call_form(self):
        _, k = kinds("@runtime_checkable()\nclass P(Protocol):\n def m(self): ...\n")
        self.assertEqual(k, ["invalid_runtime_checkable_call"])
    def test_runtime_on_function(self):
        _, k = kinds("@runtime_checkable\ndef f(): pass\n")
        self.assertEqual(k, ["runtime_checkable_non_protocol"])
    def test_instantiation(self):
        _, k = kinds("class P(Protocol):\n def m(self): ...\nP()\n")
        self.assertEqual(k, ["protocol_instantiation"])
    def test_instantiation_assigned(self):
        _, k = kinds("class P(Protocol):\n def m(self): ...\nx = P()\n")
        self.assertEqual(k, ["protocol_instantiation"])
    def test_instantiation_with_init_safe(self):
        r, k = kinds("class P(Protocol):\n def __init__(self, x=1): pass\n"
                     " def m(self): ...\nP()\n")
        self.assertEqual(k, [])
        self.assertEqual(r["safe"]["init_protocol_instantiation"], 1)
    def test_instantiation_inherited_init_safe(self):
        src = ("class P(Protocol):\n def __init__(self, x=1): pass\n"
               " def m(self): ...\nclass Q(P, Protocol): pass\nQ()\n")
        _, k = kinds(src); self.assertEqual(k, [])
    def test_concrete_subclass_instantiation_safe(self):
        r, k = kinds("class P(Protocol):\n def m(self): ...\n"
                     "class S(P):\n def m(self): pass\nS()\n")
        self.assertEqual(k, []); self.assertEqual(r["safe"]["concrete_subclass"], 1)
    def test_isinstance_non_runtime(self):
        _, k = kinds("class P(Protocol):\n def m(self): ...\n"
                     "ok = isinstance(x, P)\n")
        self.assertEqual(k, ["runtime_check_non_runtime_protocol"])
    def test_issubclass_non_runtime(self):
        _, k = kinds("class P(Protocol):\n def m(self): ...\n"
                     "ok = issubclass(C, P)\n")
        self.assertEqual(k, ["runtime_check_non_runtime_protocol"])
    def test_isinstance_runtime_safe(self):
        _, k = kinds("@runtime_checkable\nclass P(Protocol):\n def m(self): ...\n"
                     "ok = isinstance(x, P)\n")
        self.assertEqual(k, [])
    def test_isinstance_inherited_runtime_safe(self):
        src = ("@runtime_checkable\nclass P(Protocol):\n def m(self): ...\n"
               "class Q(P, Protocol): pass\nok = isinstance(x, Q)\n")
        _, k = kinds(src); self.assertEqual(k, [])
    def test_isinstance_tuple_target(self):
        _, k = kinds("class P(Protocol):\n def m(self): ...\n"
                     "ok = isinstance(x, (int, P))\n")
        self.assertEqual(k, ["runtime_check_non_runtime_protocol"])
    def test_issubclass_data_member(self):
        src = ("@runtime_checkable\nclass P(Protocol):\n x: int\n"
               " def m(self): ...\nok = issubclass(C, P)\n")
        _, k = kinds(src); self.assertEqual(k, ["protocol_issubclass_data_member"])
    def test_isinstance_data_member_safe(self):
        r, k = kinds("@runtime_checkable\nclass P(Protocol):\n x: int\n"
                     "ok = isinstance(x, P)\n")
        self.assertEqual(k, [])
        self.assertEqual(r["safe"]["data_protocol_isinstance"], 1)
    def test_issubclass_property_member(self):
        src = ("@runtime_checkable\nclass P(Protocol):\n @property\n"
               " def x(self): ...\nok = issubclass(C, P)\n")
        _, k = kinds(src); self.assertEqual(k, ["protocol_issubclass_data_member"])
    def test_issubclass_assigned_data(self):
        src = ("@runtime_checkable\nclass P(Protocol):\n x = 1\n"
               "ok = issubclass(C, P)\n")
        _, k = kinds(src); self.assertEqual(k, ["protocol_issubclass_data_member"])
    def test_issubclass_method_only_safe(self):
        r, k = kinds("@runtime_checkable\nclass P(Protocol):\n def m(self): ...\n"
                     "ok = issubclass(C, P)\n")
        self.assertEqual(k, [])
        self.assertEqual(r["safe"]["method_protocol_issubclass"], 1)
    def test_issubclass_staticmethod_safe(self):
        src = ("@runtime_checkable\nclass P(Protocol):\n @staticmethod\n"
               " def s(): ...\nok = issubclass(C, P)\n")
        _, k = kinds(src); self.assertEqual(k, [])
    def test_issubclass_lambda_member_safe(self):
        src = ("@runtime_checkable\nclass P(Protocol):\n m = lambda self: 1\n"
               "ok = issubclass(C, P)\n")
        _, k = kinds(src); self.assertEqual(k, [])
    def test_issubclass_inherited_data(self):
        src = ("@runtime_checkable\nclass P(Protocol):\n x: int\n"
               "class Q(P, Protocol): pass\nok = issubclass(C, Q)\n")
        _, k = kinds(src); self.assertEqual(k, ["protocol_issubclass_data_member"])
    def test_issubclass_data_overwritten_by_method_safe(self):
        src = ("@runtime_checkable\nclass P(Protocol):\n m: int\n"
               " def m(self): ...\nok = issubclass(C, P)\n")
        _, k = kinds(src)
        self.assertNotIn("protocol_issubclass_data_member", k)
        self.assertIn("duplicate_protocol_member", k)
    def test_duplicate_member(self):
        _, k = kinds("class P(Protocol):\n def m(self): ...\n def m(self): ...\n")
        self.assertEqual(k, ["duplicate_protocol_member"])
    def test_alias_import(self):
        src = ("from typing import Protocol as Proto\n"
               "class P(Proto):\n def m(self): ...\nP()\n")
        r = scan({"m.py": src})
        self.assertEqual([f["kind"] for f in r["findings"]],
                         ["protocol_instantiation"])
    def test_shadowed_protocol_not_judged(self):
        src = "class Protocol: pass\nclass P(Protocol):\n def m(self): ...\nP()\n"
        r = scan({"m.py": src})
        self.assertEqual(r["findings"], [])
    def test_shadowed_isinstance_not_judged(self):
        src = (IMP + "def isinstance(a, b): return True\n"
               "class P(Protocol):\n def m(self): ...\nok = isinstance(x, P)\n")
        r = scan({"m.py": src})
        self.assertEqual(r["findings"], [])
    def test_unknown_member_kind_unknown(self):
        src = ("@runtime_checkable\nclass P(Protocol):\n x = make()\n"
               "ok = issubclass(C, P)\n")
        r, k = kinds(src)
        self.assertEqual(k, []); self.assertGreater(r["unknown"], 0)
    def test_conditional_class_unknown(self):
        r, k = kinds("if FLAG:\n class P(Protocol):\n  def m(self): ...\n")
        self.assertGreater(r["unknown"], 0)
    def test_ambiguous_duplicate_class_unknown(self):
        src = ("class P(Protocol):\n def m(self): ...\n"
               "class P(Protocol):\n def m(self): ...\nP()\n")
        r, k = kinds(src)
        self.assertNotIn("protocol_instantiation", k)
        self.assertGreater(r["unknown"], 0)
    def test_nested_protocol(self):
        _, k = kinds("class Outer:\n class P(Protocol):\n  def m(self): ...\n")
        self.assertEqual(k, [])
    def test_no_sites(self):
        r, _ = kinds("x = 1\n"); self.assertEqual(r["verdict"], "no_sites")
    def test_parse_unknown(self):
        r = scan({"m.py": "class P(:\n"}); self.assertEqual(r["verdict"], "unknown")
    def test_bad_input(self):
        self.assertEqual(scan("nope")["verdict"], "bad_input")
        self.assertEqual(scan({"m.py": 3})["verdict"], "bad_input")
    def test_empty(self):
        self.assertEqual(scan({})["verdict"], "no_sources")
    def test_identity_line_move_stable(self):
        a = scan({"m.py": IMP + "class P(Protocol):\n def m(self): ...\nP()\n"})
        b = scan({"m.py": "\n\n" + IMP + "class P(Protocol):\n def m(self): ...\nP()\n"})
        self.assertEqual(a["findings"][0]["id"], b["findings"][0]["id"])
    def test_duplicates_distinct(self):
        src = (IMP + "class P(Protocol):\n def m(self): ...\nP()\n"
               "class Q(Protocol):\n def m(self): ...\nQ()\n")
        r = scan({"m.py": src})
        self.assertEqual(len({f["id"] for f in r["findings"]}), 2)
    def test_exempt_tests(self):
        r = scan({"tests/test_x.py": IMP + "class P(Protocol):\n def m(self): ...\nP()\n"},
                 exempt_tests=True)
        self.assertEqual(r["exempted"], 1); self.assertEqual(r["findings"], [])
    def test_exclusion_used_and_unused(self):
        src = IMP + "class P(Protocol):\n def m(self): ...\nP()\n"
        r = scan({"m.py": src},
                 exclusions=("m.py:P:protocol_instantiation", "nope"))
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["exclusions_unused"], ["nope"])
    def test_ratchet_ok(self):
        r = scan({"m.py": IMP + "class P(Protocol):\n def m(self): ...\nP()\n"})
        out = check_ratchet([r["findings"][0]["id"]], r)
        self.assertTrue(out["passed"])
    def test_ratchet_regression_falling_total(self):
        base = scan({"m.py": IMP + "class P(Protocol):\n def m(self): ...\nP()\n"
                     "class Q(Protocol):\n def m(self): ...\nQ()\n"})
        cur = scan({"m.py": IMP + "class R(Protocol):\n def m(self): ...\nR()\n"})
        out = check_ratchet([f["id"] for f in base["findings"]], cur)
        self.assertFalse(out["passed"]); self.assertEqual(out["verdict"], "regression")
    def test_ratchet_unknown_scan_cannot_pass(self):
        out = check_ratchet([], scan({"m.py": "class P(:\n"}))
        self.assertFalse(out["passed"])
    def test_denominator_sites(self):
        r, _ = kinds("class P(Protocol):\n def m(self): ...\nclass B: pass\n")
        self.assertEqual(r["sites"], 1)

if __name__ == "__main__":
    unittest.main()
