import unittest
from nomorals.agents.mock_patch_targets import scan, ratchet

MOD = {"pkg/mod.py": "import os\nVALUE = 1\ndef real():\n    return 1\nclass Thing:\n    pass\n"}
IMP = "from unittest.mock import patch\n"

def run(test_src, extra=None, **kw):
    sources = dict(MOD)
    if extra:
        sources.update(extra)
    sources["tests/test_mod.py"] = test_src
    r = scan(sources, **kw)
    return r, [f["kind"] for f in r["findings"]]

class MockPatchTargets(unittest.TestCase):
    def test_missing_attribute_red_defined_green(self):
        _, k = run(IMP + "def t():\n    with patch('pkg.mod.nope'):\n        pass\n")
        self.assertEqual(k, ["missing_patch_attribute"])
        r, k = run(IMP + "def t():\n    with patch('pkg.mod.real'):\n        pass\n")
        self.assertEqual((r["status"], k), ("clean", []))
    def test_imported_and_assigned_attrs_safe(self):
        r, k = run(IMP + "def t():\n    with patch('pkg.mod.os'), patch('pkg.mod.VALUE'):\n        pass\n")
        self.assertEqual(k, []); self.assertEqual(r["counts"]["safe"], 2)
    def test_create_true_flagged_even_when_defined(self):
        _, k = run(IMP + "def t():\n    with patch('pkg.mod.real', create=True):\n        pass\n")
        self.assertEqual(k, ["patch_create_true"])
    def test_create_false_safe_dynamic_create_unknown(self):
        r, k = run(IMP + "def t():\n    with patch('pkg.mod.real', create=False):\n        pass\n")
        self.assertEqual(k, [])
        r, k = run(IMP + "def t(flag):\n    with patch('pkg.mod.real', create=flag):\n        pass\n")
        self.assertEqual(k, []); self.assertEqual(r["status"], "unknown")
    def test_never_applied_bare_and_bound(self):
        _, k = run(IMP + "def t():\n    patch('pkg.mod.real')\n")
        self.assertEqual(k, ["patch_never_applied"])
        _, k = run(IMP + "def t():\n    p = patch('pkg.mod.real')\n    return 1\n")
        self.assertEqual(k, ["patch_never_applied"])
    def test_applied_fates_safe(self):
        r, k = run(IMP + "@patch('pkg.mod.real')\ndef t(m):\n    pass\n")
        self.assertEqual(k, []); self.assertEqual(r["counts"]["applied"], 1)
        r, k = run(IMP + "def t():\n    p = patch('pkg.mod.real')\n    p.start()\n    p.stop()\n")
        self.assertEqual(k, [])
        r, k = run(IMP + "def t():\n    patch('pkg.mod.real').start()\n")
        self.assertEqual(k, [])
    def test_handed_off_not_flagged(self):
        r, k = run(IMP + "def t():\n    return patch('pkg.mod.real')\n")
        self.assertEqual(k, []); self.assertEqual(r["counts"]["handed_off"], 1)
        r, k = run(IMP + "class T:\n    def setup(self):\n        self.p = patch('pkg.mod.real')\n")
        self.assertEqual(k, [])
    def test_duplicate_in_decorator_stack_and_with(self):
        _, k = run(IMP + "@patch('pkg.mod.real')\n@patch('pkg.mod.real')\ndef t(a, b):\n    pass\n")
        self.assertEqual(k, ["duplicate_patch_target"])
        _, k = run(IMP + "def t():\n    with patch('pkg.mod.real'), patch('pkg.mod.real'):\n        pass\n")
        self.assertEqual(k, ["duplicate_patch_target"])
    def test_external_target_counted_not_flagged(self):
        r, k = run(IMP + "def t():\n    with patch('requests.get'):\n        pass\n")
        self.assertEqual(k, []); self.assertEqual(r["counts"]["external"], 1)
        self.assertEqual(r["status"], "clean")
    def test_star_and_getattr_module_unknown(self):
        extra = {"pkg/star.py": "from os import *\n",
                 "pkg/lazy.py": "def __getattr__(name):\n    return 1\n"}
        r, k = run(IMP + "def t():\n    with patch('pkg.star.whatever'):\n        pass\n", extra)
        self.assertEqual(k, []); self.assertEqual(r["status"], "unknown")
        r, k = run(IMP + "def t():\n    with patch('pkg.lazy.whatever'):\n        pass\n", extra)
        self.assertEqual(k, []); self.assertEqual(r["status"], "unknown")
    def test_patch_object_resolved_and_unproven(self):
        src = "from unittest.mock import patch\nimport pkg.mod as mod\n"
        _, k = run(src + "def t():\n    with patch.object(mod, 'nope'):\n        pass\n")
        self.assertEqual(k, ["missing_patch_attribute"])
        r, k = run(src + "def t():\n    with patch.object(mod, 'real'):\n        pass\n")
        self.assertEqual(k, [])
        r, k = run(IMP + "def t(obj):\n    with patch.object(obj, 'real'):\n        pass\n")
        self.assertEqual(k, []); self.assertEqual(r["status"], "unknown")
    def test_patch_multiple_and_dict(self):
        _, k = run(IMP + "def t():\n    with patch.multiple('pkg.mod', real=1, nope=2):\n        pass\n")
        self.assertEqual(k, ["missing_patch_attribute"])
        r, k = run(IMP + "def t():\n    with patch.dict('pkg.mod.VALUE', {}):\n        pass\n")
        self.assertEqual(k, []); self.assertEqual(r["counts"]["patch_dict"], 1)
    def test_mock_module_provenance_and_alias(self):
        src = "from unittest import mock\ndef t():\n    with mock.patch('pkg.mod.nope'):\n        pass\n"
        _, k = run(src)
        self.assertEqual(k, ["missing_patch_attribute"])
        src = "from unittest.mock import patch as p\ndef t():\n    with p('pkg.mod.nope'):\n        pass\n"
        _, k = run(src)
        self.assertEqual(k, ["missing_patch_attribute"])
    def test_unproven_and_shadowed_patch_unknown(self):
        r, k = run("def t():\n    with patch('pkg.mod.nope'):\n        pass\n")
        self.assertEqual(k, []); self.assertEqual(r["status"], "unknown")
        r, k = run(IMP + "def t(patch):\n    with patch('pkg.mod.nope'):\n        pass\n")
        self.assertEqual(k, []); self.assertEqual(r["status"], "unknown")
    def test_dynamic_target_unknown(self):
        r, k = run(IMP + "def t(name):\n    with patch(name):\n        pass\n")
        self.assertEqual(k, []); self.assertEqual(r["status"], "unknown")
    def test_submodule_attr_and_deep_target(self):
        extra = {"pkg/__init__.py": "", "pkg/sub.py": "def f():\n    pass\n"}
        r, k = run(IMP + "def t():\n    with patch('pkg.sub'):\n        pass\n", extra)
        self.assertEqual(k, [])
        r, k = run(IMP + "def t():\n    with patch('pkg.mod.Thing.method'):\n        pass\n")
        self.assertEqual(k, []); self.assertEqual(r["counts"]["deep_target"], 1)
    def test_conditional_definition_counts(self):
        extra = {"pkg/cond.py": "try:\n    def maybe():\n        pass\nexcept ImportError:\n    maybe = None\n"}
        r, k = run(IMP + "def t():\n    with patch('pkg.cond.maybe'):\n        pass\n", extra)
        self.assertEqual(k, [])
    def test_identity_stable_across_line_moves(self):
        src = IMP + "def t():\n    with patch('pkg.mod.nope'):\n        pass\n"
        r1, _ = run(src); r2, _ = run("\n\n" + src)
        self.assertEqual(r1["findings"][0]["identity"],
                         r2["findings"][0]["identity"])
        self.assertEqual(r1["findings"][0]["qualname"], "t")
    def test_garbage_empty_no_sites_parse(self):
        self.assertEqual(scan("nope")["status"], "bad_input")
        self.assertEqual(scan({})["status"], "no_sources")
        self.assertEqual(scan({"a.py": "x = 1\n"})["status"], "no_patch_sites")
        r = scan({"a.py": "def f(:\n"})
        self.assertEqual(r["status"], "unknown")
    def test_test_exemption_opt_in(self):
        src = IMP + "def t():\n    with patch('pkg.mod.nope'):\n        pass\n"
        _, k = run(src)
        self.assertEqual(len(k), 1)
        r, k = run(src, exempt_tests=True)
        self.assertEqual(k, []); self.assertEqual(r["counts"]["exempt_tests"], 1)
        self.assertEqual(r["status"], "unknown")
    def test_exclusions_counted_unused_named(self):
        src = IMP + "def t():\n    with patch('pkg.mod.nope'):\n        pass\n"
        r1, _ = run(src)
        ident = r1["findings"][0]["identity"]
        r, k = run(src, exclusions=[ident, "bogus:identity"])
        self.assertEqual(k, []); self.assertEqual(r["counts"]["excluded"], 1)
        self.assertEqual(r["unused_exclusions"], ["bogus:identity"])
    def test_ratchet_tighten_only(self):
        src = IMP + "def t():\n    with patch('pkg.mod.nope'):\n        pass\n"
        r, _ = run(src)
        ident = r["findings"][0]["identity"]
        self.assertEqual(ratchet(r, [ident])["status"], "ok")
        self.assertEqual(ratchet(r, [])["status"], "regression")
        # Falling total, new site: still regression.
        src2 = IMP + "def t():\n    with patch('pkg.mod.other'):\n        pass\n"
        r2, _ = run(src2)
        out = ratchet(r2, [ident, "stale:one", "stale:two"])
        self.assertEqual(out["status"], "regression")
        self.assertEqual(len(out["stale"]), 3)
    def test_ratchet_unknown_and_bad_baseline(self):
        r, _ = run(IMP + "def t(name):\n    with patch(name):\n        pass\n")
        self.assertEqual(ratchet(r, [])["status"], "unknown")
        r, _ = run(IMP + "def t():\n    with patch('pkg.mod.nope'):\n        pass\n")
        self.assertEqual(ratchet(r, "ident")["status"], "bad_input")
    def test_seed_red_green_pair_and_denominator(self):
        r, k = run(IMP + "def t():\n    with patch('pkg.mod.nope'):\n        pass\n")
        self.assertEqual(r["status"], "findings")
        self.assertEqual(r["counts"]["patch_calls"], 1)
        self.assertEqual(r["counts"]["modules"], 2)
        r, k = run(IMP + "def t():\n    with patch('pkg.mod.real'):\n        pass\n")
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["applied"], 1)

if __name__ == "__main__":
    unittest.main()
