import unittest
from nomorals.agents.exception_shape import scan, ratchet

def kinds(src, **kw):
    r = scan({"pkg/mod.py": src}, **kw)
    return r, [f["kind"] for f in r["findings"]]

class TestExceptionShape(unittest.TestCase):
    def test_seed_red_green(self):
        r, k = kinds("def f():\n    raise Exception('boom')\n")
        self.assertEqual(k, ["generic_exception_raise"]); self.assertEqual(r["status"], "findings")
        r, k = kinds("def f():\n    raise ValueError('boom')\n")
        self.assertEqual(k, []); self.assertEqual(r["status"], "clean")
    def test_generic_bare_class_and_base(self):
        _, k = kinds("def f():\n    raise BaseException\n")
        self.assertEqual(k, ["generic_exception_raise"])
    def test_bare_outside(self):
        _, k = kinds("def f():\n    raise\n")
        self.assertEqual(k, ["bare_raise_outside_except"])
    def test_bare_inside_safe(self):
        r, k = kinds("def f():\n    try:\n        g()\n    except ValueError:\n        raise\n")
        self.assertEqual(k, []); self.assertEqual(r["counts"]["bare_in_except"], 1)
    def test_bare_nested_function_resets(self):
        _, k = kinds("def f():\n    try:\n        g()\n    except ValueError:\n        def h():\n            raise\n")
        self.assertEqual(k, ["bare_raise_outside_except"])
    def test_from_none_in_except(self):
        _, k = kinds("def f():\n    try:\n        g()\n    except ValueError:\n        raise KeyError('x') from None\n")
        self.assertEqual(k, ["raise_from_none"])
    def test_from_none_outside_safe(self):
        r, k = kinds("def f():\n    raise KeyError('x') from None\n")
        self.assertEqual(k, []); self.assertEqual(r["status"], "clean")
    def test_chained_safe(self):
        r, k = kinds("def f():\n    try:\n        g()\n    except ValueError as e:\n        raise KeyError('x') from e\n")
        self.assertEqual(k, []); self.assertEqual(r["counts"]["chained"], 1)
    def test_raise_literal(self):
        for src in ["raise 'msg'\n", "raise 42\n", "raise None\n", "raise ['x']\n"]:
            _, k = kinds("def f():\n    " + src)
            self.assertEqual(k, ["raise_non_exception"], src)
    def test_local_non_exception_class(self):
        _, k = kinds("class Foo:\n    pass\ndef f():\n    raise Foo()\n")
        self.assertEqual(k, ["raise_non_exception"])
    def test_local_exception_subclass_safe(self):
        r, k = kinds("class MyErr(ValueError):\n    pass\ndef f():\n    raise MyErr('x')\n")
        self.assertEqual(k, []); self.assertEqual(r["counts"]["specific"], 1)
    def test_local_chain_subclass_safe(self):
        _, k = kinds("class A(Exception):\n    pass\nclass B(A):\n    pass\ndef f():\n    raise B\n")
        self.assertEqual(k, [])
    def test_local_unknown_base_unknown(self):
        r, k = kinds("class Foo(External):\n    pass\ndef f():\n    raise Foo()\n")
        self.assertEqual(k, []); self.assertEqual(r["status"], "unknown")
    def test_raise_in_finally(self):
        _, k = kinds("def f():\n    try:\n        g()\n    finally:\n        raise ValueError('x')\n")
        self.assertEqual(k, ["raise_in_finally"])
    def test_raise_in_inner_try_in_finally_not_flagged(self):
        _, k = kinds("def f():\n    try:\n        g()\n    finally:\n        try:\n            raise ValueError('x')\n        except ValueError:\n            pass\n")
        self.assertEqual(k, [])
    def test_caught_name_safe(self):
        _, k = kinds("def f():\n    try:\n        g()\n    except ValueError as e:\n        raise e\n")
        self.assertEqual(k, [])
    def test_shadowed_exception_unknown(self):
        r, k = kinds("class Exception(ValueError):\n    pass\ndef f():\n    raise Exception('x')\n")
        self.assertEqual(k, []); self.assertEqual(r["status"], "unknown")
    def test_param_shadow_unknown(self):
        r, k = kinds("def f(Exception):\n    raise Exception('x')\n")
        self.assertEqual(k, []); self.assertEqual(r["counts"]["unknown"], 1)
    def test_unproven_name_unknown(self):
        r, k = kinds("def f(err):\n    raise err\n")
        self.assertEqual(k, []); self.assertEqual(r["status"], "unknown")
    def test_attribute_unknown(self):
        r, k = kinds("def f():\n    raise errors.MyErr('x')\n")
        self.assertEqual(k, []); self.assertEqual(r["counts"]["unknown"], 1)
    def test_identity_stable_line_move(self):
        a, _ = kinds("def f():\n    raise Exception('x')\n")
        b, _ = kinds("\n\n\ndef f():\n    raise Exception('x')\n")
        self.assertEqual(a["findings"][0]["identity"], b["findings"][0]["identity"])
    def test_garbage_empty_no_raises_parse(self):
        self.assertEqual(scan("nope")["status"], "bad_input")
        self.assertEqual(scan({})["status"], "no_sources")
        self.assertEqual(scan({"a.py": "x = 1\n"})["status"], "no_raises")
        self.assertEqual(scan({"a.py": "def f(:\n"})["status"], "unknown")
    def test_exempt_and_exclusions(self):
        src = {"tests/test_x.py": "def f():\n    raise Exception('x')\n",
               "pkg/mod.py": "def f():\n    raise ValueError('x')\n"}
        r = scan(src, exempt_tests=True)
        self.assertEqual(r["findings"], []); self.assertEqual(r["counts"]["exempt_tests"], 1)
        r1, _ = kinds("def f():\n    raise Exception('x')\n")
        ident = r1["findings"][0]["identity"]
        r2 = scan({"pkg/mod.py": "def f():\n    raise Exception('x')\n"},
                  exclusions=[ident, "pkg/mod.py:f:generic_exception_raise:deadbeef00"])
        self.assertEqual(r2["findings"], []); self.assertEqual(r2["counts"]["excluded"], 1)
        self.assertEqual(len(r2["unused_exclusions"]), 1)
    def test_ratchet(self):
        r, _ = kinds("def f():\n    raise Exception('x')\n")
        ident = r["findings"][0]["identity"]
        self.assertEqual(ratchet(r, [ident])["status"], "ok")
        self.assertEqual(ratchet(r, [])["status"], "regression")
        clean, _ = kinds("def f():\n    raise ValueError('x')\n")
        out = ratchet(clean, [ident])
        self.assertEqual(out["status"], "ok"); self.assertEqual(out["stale"], [ident])
        unknown, _ = kinds("def f(err):\n    raise err\n")
        self.assertEqual(ratchet(unknown, [])["status"], "unknown")
        self.assertEqual(ratchet(r, "baseline")["status"], "bad_input")
    def test_denominator(self):
        r, k = kinds("def f():\n    raise ValueError('a')\n"
                     "def g():\n    raise Exception('b')\n"
                     "def h(err):\n    raise err\n")
        self.assertEqual(r["counts"]["raises"], 3)
        self.assertEqual(r["by_kind"], {"generic_exception_raise": 1})

if __name__ == "__main__":
    unittest.main()
