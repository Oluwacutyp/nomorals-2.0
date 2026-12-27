import unittest

from nomorals.agents.dynamic_access import ratchet, scan


def kinds(src, **kw):
    r = scan({"pkg/mod.py": src}, **kw)
    return r, [f["kind"] for f in r["findings"]]

class TestDynamicAccess(unittest.TestCase):
    def test_seed_red_green(self):
        r, k = kinds("def f(o):\n    return getattr(o, 'x', compute())\n")
        self.assertEqual(k, ["eager_getattr_default"])
        self.assertEqual(r["status"], "findings")
        r, k = kinds("def f(o):\n    return getattr(o, 'x', None)\n")
        self.assertEqual(k, []); self.assertEqual(r["status"], "clean")
    def test_eager_nested_call_in_default(self):
        _, k = kinds("def f(o):\n    return getattr(o, 'x', [compute()])\n")
        self.assertEqual(k, ["eager_getattr_default"])
    def test_lambda_default_safe(self):
        r, k = kinds("def f(o):\n    return getattr(o, 'x', lambda: compute())\n")
        self.assertEqual(k, []); self.assertEqual(r["status"], "clean")
    def test_cheap_constructor_safe(self):
        r, k = kinds("def f(o):\n    return getattr(o, 'x', list())\n")
        self.assertEqual(k, []); self.assertEqual(r["counts"]["safe"], 1)
    def test_cheap_constructor_with_call_arg_flagged(self):
        _, k = kinds("def f(o):\n    return getattr(o, 'x', list(compute()))\n")
        self.assertEqual(k, ["eager_getattr_default"])
    def test_no_default_dynamic(self):
        _, k = kinds("def f(o, name):\n    return getattr(o, name)\n")
        self.assertEqual(k, ["getattr_no_default_dynamic"])
    def test_no_default_literal_safe(self):
        r, k = kinds("def f(o):\n    return getattr(o, 'x')\n")
        self.assertEqual(k, []); self.assertEqual(r["status"], "clean")
    def test_dynamic_with_default_safe(self):
        r, k = kinds("def f(o, name):\n    return getattr(o, name, None)\n")
        self.assertEqual(k, []); self.assertEqual(r["status"], "clean")
    def test_hasattr_getattr_pair(self):
        src = ("def f(o, name):\n    if hasattr(o, name):\n"
               "        return getattr(o, name)\n")
        _, k = kinds(src)
        self.assertEqual(k, ["hasattr_getattr_pair"])
    def test_hasattr_alone_safe(self):
        r, k = kinds("def f(o):\n    return hasattr(o, 'x')\n")
        self.assertEqual(k, []); self.assertEqual(r["counts"]["hasattr_only"], 1)
    def test_hasattr_other_attr_no_pair(self):
        src = ("def f(o):\n    if hasattr(o, 'x'):\n"
               "        return getattr(o, 'y')\n")
        _, k = kinds(src)
        self.assertEqual(k, [])
    def test_dict_get_eager_bound(self):
        src = "def f():\n    d = {}\n    return d.get('k', compute())\n"
        _, k = kinds(src)
        self.assertEqual(k, ["eager_dict_get_default"])
    def test_dict_get_eager_annotated_param(self):
        src = "def f(d: dict):\n    return d.get('k', compute())\n"
        _, k = kinds(src)
        self.assertEqual(k, ["eager_dict_get_default"])
    def test_dict_get_literal_default_safe(self):
        src = "def f():\n    d = dict()\n    return d.get('k', 0)\n"
        r, k = kinds(src)
        self.assertEqual(k, []); self.assertEqual(r["status"], "clean")
    def test_setdefault_eager(self):
        src = "def f():\n    d = {}\n    return d.setdefault('k', compute())\n"
        _, k = kinds(src)
        self.assertEqual(k, ["eager_setdefault_default"])
    def test_unproven_receiver_unknown(self):
        r, k = kinds("def f(d):\n    return d.get('k', compute())\n")
        self.assertEqual(k, []); self.assertEqual(r["status"], "unknown")
    def test_rebound_dict_name_unknown(self):
        src = ("def f():\n    d = {}\n    d = load()\n"
               "    return d.get('k', compute())\n")
        r, k = kinds(src)
        self.assertEqual(k, []); self.assertEqual(r["status"], "unknown")
    def test_shadowed_getattr_unknown(self):
        r, k = kinds("def f(getattr, o):\n    return getattr(o, 'x', compute())\n")
        self.assertEqual(k, []); self.assertEqual(r["counts"]["unknown"], 1)
    def test_module_shadow_unknown(self):
        r, k = kinds("getattr = mine\ndef f(o):\n    return getattr(o, 'x', compute())\n")
        self.assertEqual(k, []); self.assertEqual(r["status"], "unknown")
    def test_star_args_unknown(self):
        r, k = kinds("def f(o, a):\n    return getattr(o, *a)\n")
        self.assertEqual(k, []); self.assertEqual(r["status"], "unknown")
    def test_bad_arity_unknown(self):
        r, k = kinds("def f(o):\n    return getattr(o)\n")
        self.assertEqual(k, []); self.assertEqual(r["status"], "unknown")
    def test_identity_stable_line_move(self):
        a, _ = kinds("def f(o):\n    return getattr(o, 'x', compute())\n")
        b, _ = kinds("\n\n\ndef f(o):\n    return getattr(o, 'x', compute())\n")
        self.assertEqual(a["findings"][0]["identity"],
                         b["findings"][0]["identity"])
    def test_garbage_empty_parse_no_sites(self):
        self.assertEqual(scan("nope")["status"], "bad_input")
        self.assertEqual(scan({})["status"], "no_sources")
        self.assertEqual(scan({"a.py": "def f(:\n"})["status"], "unknown")
        r = scan({"a.py": "x = 1\n"})
        self.assertEqual(r["status"], "no_sites")
    def test_exempt_tests(self):
        r = scan({"tests/test_x.py": "def f(o):\n    return getattr(o, 'x', c())\n"},
                 exempt_tests=True)
        self.assertEqual(r["counts"]["exempt_tests"], 1)
        self.assertEqual(r["status"], "unknown")
    def test_exclusions_named(self):
        src = "def f(o):\n    return getattr(o, 'x', compute())\n"
        r, _ = kinds(src)
        ident = r["findings"][0]["identity"]
        r2, k2 = kinds(src, exclusions=[ident, "bogus"])
        self.assertEqual(k2, []); self.assertEqual(r2["counts"]["excluded"], 1)
        self.assertEqual(r2["unused_exclusions"], ["bogus"])
    def test_ratchet(self):
        src = "def f(o):\n    return getattr(o, 'x', compute())\n"
        r, _ = kinds(src)
        ident = r["findings"][0]["identity"]
        self.assertEqual(ratchet(r, [ident])["status"], "ok")
        self.assertEqual(ratchet(r, [])["status"], "regression")
        # falling total with a new site still regresses
        r2, _ = kinds("def f(o):\n    return getattr(o, 'y', compute())\n")
        out = ratchet(r2, [ident, "stale:one", "stale:two"])
        self.assertEqual(out["status"], "regression")
        self.assertEqual(len(out["stale"]), 3)
        self.assertEqual(ratchet(scan({"a.py": "x=1\n"}), [])["status"],
                         "unknown")
        self.assertEqual(ratchet(r, "ident")["status"], "bad_input")
    def test_denominator(self):
        src = ("def f(o):\n    a = getattr(o, 'x', None)\n"
               "    b = hasattr(o, 'y')\n    return getattr(o, 'z', c())\n")
        r, k = kinds(src)
        self.assertEqual(r["counts"]["sites"], 3)
        self.assertEqual(r["counts"]["safe"], 2)
        self.assertEqual(k, ["eager_getattr_default"])

if __name__ == "__main__":
    unittest.main()
