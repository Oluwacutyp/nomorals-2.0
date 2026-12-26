import unittest
from nomorals.agents.float_equality import scan_sources, compare_ratchet

def scan(src, **kw):
    return scan_sources({"pkg/m.py": src}, **kw)
def kinds(r):
    return [f["kind"] for f in r["findings"]]

class T(unittest.TestCase):
    def test_seed_red_green(self):
        self.assertEqual(kinds(scan("def f(x):\n return x == 0.1\n")), ["float_literal_equality"])
        r = scan("import math\ndef f(x):\n return math.isclose(x, 0.1)\n")
        self.assertEqual(r["findings"], [])
    def test_literal_forms(self):
        self.assertEqual(len(scan("def f(x):\n return x != -1.5e9\n")["findings"]), 1)
        self.assertEqual(scan("def f():\n return 0.1 == 0.2\n")["findings"], [])
    def test_zero_inf_safe(self):
        self.assertEqual(scan("def f(x):\n return x == 0.0\n")["findings"], [])
        self.assertEqual(scan("import math\ndef f(x):\n return x == math.inf\n")["findings"], [])
        self.assertEqual(scan("def f(x):\n return x == float('inf')\n")["findings"], [])
    def test_nan(self):
        self.assertEqual(kinds(scan("def f(x):\n return x == float('nan')\n")), ["nan_equality"])
        self.assertEqual(scan("def f(x):\n return x != x\n")["findings"], [])
    def test_float_call(self):
        self.assertEqual(kinds(scan("def f(x,y):\n return float(x) == y\n")), ["float_call_equality"])
    def test_computed(self):
        self.assertEqual(kinds(scan("def f(a,b,c):\n return a / b == c\n")), ["computed_float_equality"])
        self.assertEqual(kinds(scan("import math\ndef f(x,y):\n return math.sqrt(x) == y\n")), ["computed_float_equality"])
        self.assertEqual(kinds(scan("from math import sqrt\ndef f(x,y):\n return sqrt(x) == y\n")), ["computed_float_equality"])
    def test_annotated(self):
        self.assertEqual(kinds(scan("def f(x: float, y):\n return x == y\n")), ["annotated_float_equality"])
        self.assertEqual(kinds(scan("x: float = g()\ndef f(y):\n return x == y\n")), ["annotated_float_equality"])
    def test_bound(self):
        self.assertEqual(kinds(scan("def f(y):\n x = 0.25\n return x == y\n")), ["bound_float_equality"])
        self.assertEqual(scan("def f(y):\n x = 0.25\n x = 's'\n return x == y\n")["findings"], [])
    def test_membership(self):
        self.assertEqual(kinds(scan("def f(x):\n return x in [0.1, 0.2]\n")), ["float_membership"])
        self.assertEqual(scan("def f(x):\n return x in [1, 2]\n")["findings"], [])
    def test_safe_shapes(self):
        for src in ["def f(x):\n return x == 1\n", "def f(x):\n return x == 'a'\n",
                    "def f(x):\n return x is None\n", "def f(x):\n return x < 0.1\n",
                    "def f(a,b):\n return abs(a-b) < 1e-9\n"]:
            self.assertEqual(scan(src)["findings"], [], src)
    def test_unknown_name_name(self):
        r = scan("def f(x,y):\n return x == y\n")
        self.assertEqual(r["verdict"], "unknown"); self.assertEqual(r["counts"]["unknown"], 1)
    def test_shadowed(self):
        r = scan("def f(float, x, y):\n return float(x) == y\n")
        self.assertEqual(r["findings"], []); self.assertGreaterEqual(r["counts"]["unknown"], 1)
    def test_chained(self):
        self.assertEqual(len(scan("def f(x,y):\n return x == 0.1 == y\n")["findings"]), 2)
    def test_identity_line_move(self):
        a = scan("def f(x):\n return x == 0.1\n")["findings"][0]["identity"]
        b = scan("\n\n\ndef f(x):\n return x == 0.1\n")["findings"][0]["identity"]
        self.assertEqual(a, b)
    def test_garbage_empty_parse(self):
        self.assertEqual(scan_sources("nope")["verdict"], "bad_input")
        self.assertEqual(scan_sources({})["verdict"], "no_sources")
        self.assertEqual(scan("def f(:\n")["verdict"], "no_comparisons")
        self.assertEqual(scan("x = 1\n")["verdict"], "no_comparisons")
    def test_exempt(self):
        r = scan_sources({"tests/test_m.py": "def f(x):\n return x == 0.1\n"}, exempt_tests=True)
        self.assertEqual(r["findings"], []); self.assertNotEqual(r["verdict"], "clean")
    def test_exclusions(self):
        r0 = scan("def f(x):\n return x == 0.1\n")
        ident = r0["findings"][0]["identity"]
        r = scan("def f(x):\n return x == 0.1\n", exclusions=[ident, "bogus"])
        self.assertEqual(r["findings"], []); self.assertEqual(r["counts"]["unused_exclusions"], ["bogus"])
    def test_ratchet(self):
        r = scan("def f(x):\n return x == 0.1\n")
        ident = r["findings"][0]["identity"]
        self.assertEqual(compare_ratchet([ident], r)["verdict"], "pass")
        self.assertEqual(compare_ratchet([], r)["verdict"], "regression")
        self.assertEqual(compare_ratchet([ident, "stale"], r)["stale"], ["stale"])
        self.assertEqual(compare_ratchet("x", r)["verdict"], "bad_input")
        u = scan("def f(x,y):\n return x == y\n")
        self.assertEqual(compare_ratchet([], u)["verdict"], "unknown")
    def test_denominator(self):
        r = scan("def f(x,y):\n a = x == 0.1\n b = x == 1\n c = x == y\n return a\n")
        self.assertEqual(r["counts"]["comparisons"], 3)
        self.assertEqual(r["counts"]["safe"], 1); self.assertEqual(r["counts"]["unknown"], 1)
    def test_async_nested(self):
        src = "async def f(x):\n async def g(y):\n  return y == 0.5\n return x == 0.5\n"
        self.assertEqual(len(scan(src)["findings"]), 2)
    def test_decimal_safe(self):
        self.assertEqual(scan("from decimal import Decimal\ndef f(x):\n return x == Decimal('0.1')\n")["findings"], [])
    def test_augassign_bound(self):
        self.assertEqual(kinds(scan("def f(x,y):\n x /= 2\n return x == y\n")), ["bound_float_equality"])

if __name__ == "__main__":
    unittest.main()
