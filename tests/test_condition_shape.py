import unittest

from nomorals.agents.condition_shape import ratchet, scan


def kinds(src, path="pkg/mod.py", **kw):
    r = scan({path: src}, **kw)
    return r, [f["kind"] for f in r["findings"]]

class ConditionShape(unittest.TestCase):
    def test_duplicate_elif_red_distinct_green(self):
        _, k = kinds("def f(x):\n if x>1: return 1\n elif x>1: return 2\n return 3\n")
        self.assertEqual(k, ["duplicate_branch_condition"])
        r, k = kinds("def f(x):\n if x>1: return 1\n elif x>2: return 2\n return 3\n")
        self.assertEqual((r["status"], k), ("clean", []))
    def test_impure_duplicate_unknown_not_flagged(self):
        r, k = kinds("def f(g):\n if g(): return 1\n elif g(): return 2\n")
        self.assertEqual(k, []); self.assertEqual(r["counts"]["impure_duplicate"], 1)
        self.assertEqual(r["status"], "unknown")
    def test_duplicate_bool_operand(self):
        _, k = kinds("def f(a,b):\n return a and b and a\n")
        self.assertEqual(k, ["duplicate_bool_operand"])
    def test_contradictory_bool(self):
        _, k = kinds("def f(a):\n return a and not a\n")
        self.assertIn("contradictory_bool", k)
        _, k = kinds("def f(a):\n return a or not a\n")
        self.assertIn("contradictory_bool", k)
    def test_constant_if_and_ternary(self):
        _, k = kinds("def f(x):\n if True: return 1\n return 2 if 0 else 3\n")
        self.assertEqual(k.count("constant_condition"), 2)
    def test_while_true_idiom_safe_while_false_flagged(self):
        r, k = kinds("def f():\n while True:\n  break\n")
        self.assertEqual(k, []); self.assertEqual(r["counts"]["while_true_idiom"], 1)
        _, k = kinds("def f():\n while False:\n  pass\n")
        self.assertEqual(k, ["constant_condition"])
    def test_empty_literal_condition(self):
        _, k = kinds("def f():\n if []: return 1\n")
        self.assertEqual(k, ["constant_condition"])
    def test_self_identity(self):
        _, k = kinds("def f(x):\n return x is x\n")
        self.assertEqual(k, ["self_identity"])
        _, k = kinds("def f(x):\n return x is not x\n")
        self.assertEqual(k, ["self_identity"])
    def test_nan_self_equality_never_flagged(self):
        r, k = kinds("def f(x):\n return x != x\n")
        self.assertEqual(k, []); self.assertEqual(r["counts"]["nan_self_compare"], 1)
        r, k = kinds("def f(x):\n return x <= x\n")
        self.assertEqual(k, [])
    def test_attribute_self_identity_not_flagged(self):
        _, k = kinds("def f(o):\n return o.p is o.p\n")
        self.assertEqual(k, [])
    def test_literal_comparison(self):
        _, k = kinds("def f():\n return 1 == 1\n")
        self.assertEqual(k, ["literal_comparison"])
        _, k = kinds("def f():\n return 'a' != 'b'\n")
        self.assertEqual(k, ["literal_comparison"])
    def test_empty_membership(self):
        _, k = kinds("def f(x):\n return x in []\n")
        self.assertEqual(k, ["empty_membership"])
        _, k = kinds("def f(x):\n return x not in ()\n")
        self.assertEqual(k, ["empty_membership"])
        r, k = kinds("def f(x):\n return x in [1,2]\n")
        self.assertEqual(k, [])
    def test_nested_qualname_and_identity_stable(self):
        src = "class C:\n def m(self,x):\n  return x is x\n"
        r1, _ = kinds(src); r2, _ = kinds("\n\n" + src)
        self.assertEqual(r1["findings"][0]["qualname"], "C.m")
        self.assertEqual(r1["findings"][0]["identity"], r2["findings"][0]["identity"])
    def test_garbage_empty_no_conditions_parse(self):
        self.assertEqual(scan("nope")["status"], "bad_input")
        self.assertEqual(scan({})["status"], "no_sources")
        self.assertEqual(scan({"a.py": "x = 1\n"})["status"], "no_conditions")
        r = scan({"a.py": "def f(:\n"})
        self.assertEqual(r["status"], "unknown"); self.assertEqual(r["counts"]["unknown"], 1)
    def test_test_exemption_opt_in(self):
        src = "def f(x):\n return x is x\n"
        r, k = kinds(src, path="tests/test_x.py")
        self.assertEqual(len(k), 1)
        r, k = kinds(src, path="tests/test_x.py", exempt_tests=True)
        self.assertEqual(k, []); self.assertEqual(r["counts"]["exempt_tests"], 1)
        self.assertEqual(r["status"], "unknown")
    def test_exclusions_counted_unused_named(self):
        src = "def f(x):\n return x is x\n"
        r, _ = kinds(src); ident = r["findings"][0]["identity"]
        r2 = scan({"pkg/mod.py": src}, exclusions=[ident, "bogus:1"])
        self.assertEqual(r2["findings"], []); self.assertEqual(r2["counts"]["excluded"], 1)
        self.assertEqual(r2["unused_exclusions"], ["bogus:1"])
    def test_ratchet_falling_total_regression(self):
        a = scan({"a.py": "def f(x):\n return x is x\n"})
        b = scan({"a.py": "def f(x):\n return 1 == 1\n"})
        base = [f["identity"] for f in a["findings"]] + ["stale:1", "stale:2"]
        out = ratchet(b, base)
        self.assertEqual(out["status"], "regression"); self.assertEqual(len(out["new"]), 1)
        self.assertEqual(len(out["stale"]), 3)
    def test_ratchet_ok_unknown_and_bad_baseline(self):
        a = scan({"a.py": "def f(x):\n return x is x\n"})
        self.assertEqual(ratchet(a, [a["findings"][0]["identity"]])["status"], "ok")
        self.assertEqual(ratchet(scan({"a.py": "def f(:\n"}), [])["status"], "unknown")
        self.assertEqual(ratchet(a, "identity-string")["status"], "bad_input")
    def test_denominator_counts(self):
        r, _ = kinds("def f(x,y):\n if x and y:\n  return x is y\n return x == y\n")
        self.assertGreaterEqual(r["counts"]["conditions"], 1)
        self.assertGreaterEqual(r["counts"]["comparisons"], 2)
        self.assertGreaterEqual(r["counts"]["bool_ops"], 1)
    def test_seed_red_green_pair(self):
        _, k = kinds("def f(x):\n if x>1: return 'a'\n elif x>1: return 'b'\n return 'c'\n")
        self.assertEqual(k, ["duplicate_branch_condition"])
        r, k = kinds("def f(x):\n if x>1: return 'a'\n elif x>0: return 'b'\n return 'c'\n")
        self.assertEqual((r["status"], k), ("clean", []))

if __name__ == "__main__":
    unittest.main()
