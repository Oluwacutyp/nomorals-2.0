import unittest

from nomorals.agents.contextmanager_contract import check_ratchet, scan_sources

H = "from contextlib import contextmanager, asynccontextmanager\nimport contextlib\n"


def scan(body, **kw):
    return scan_sources({"a.py": H + body}, **kw)


def kinds(result):
    return [f["kind"] for f in result["findings"]]


class ContextmanagerContract(unittest.TestCase):
    def test_single_yield_clean(self):
        r = scan("@contextmanager\ndef f():\n yield 1\n")
        self.assertEqual(r["verdict"], "clean"); self.assertEqual(r["denominator"], 1)
        self.assertEqual(r["counts"]["single_yield"], 1)

    def test_try_finally_yield_clean(self):
        r = scan("@contextmanager\ndef f():\n try:\n  yield 1\n finally:\n  pass\n")
        self.assertEqual(r["verdict"], "clean")

    def test_yield_from_clean(self):
        r = scan("def g():\n yield 1\n@contextmanager\ndef f():\n yield from g()\n")
        self.assertEqual(r["verdict"], "clean"); self.assertEqual(r["counts"]["yield_from"], 1)

    def test_no_yield_red(self):
        r = scan("@contextmanager\ndef f():\n return 1\n")
        self.assertEqual(kinds(r), ["contextmanager_no_yield"])

    def test_nested_yield_not_counted(self):
        r = scan("@contextmanager\ndef f():\n def g():\n  yield 1\n return g\n")
        self.assertEqual(kinds(r), ["contextmanager_no_yield"])

    def test_multiple_yield_red(self):
        r = scan("@contextmanager\ndef f():\n yield 1\n yield 2\n")
        self.assertEqual(kinds(r), ["contextmanager_multiple_yield"])

    def test_conditional_single_yield_unknown(self):
        r = scan("@contextmanager\ndef f(c):\n if c:\n  yield 1\n")
        self.assertEqual(r["verdict"], "unknown"); self.assertEqual(kinds(r), [])
        self.assertEqual(r["unknown"][0]["reason"], "conditional_yield")

    def test_branch_yields_unknown(self):
        r = scan("@contextmanager\ndef f(c):\n if c:\n  yield 1\n else:\n  yield 2\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["unknown"][0]["reason"], "multiple_conditional_yields")

    def test_loop_yield_unknown(self):
        r = scan("@contextmanager\ndef f(xs):\n for x in xs:\n  yield x\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_contextmanager_on_async_red(self):
        r = scan("@contextmanager\nasync def f():\n yield 1\n")
        self.assertEqual(kinds(r), ["decorator_async_mismatch"])

    def test_asynccontextmanager_on_sync_red(self):
        r = scan("@asynccontextmanager\ndef f():\n yield 1\n")
        self.assertEqual(kinds(r), ["decorator_async_mismatch"])

    def test_asynccontextmanager_clean(self):
        r = scan("@asynccontextmanager\nasync def f():\n yield 1\n")
        self.assertEqual(r["verdict"], "clean")

    def test_decorator_call_empty_red(self):
        r = scan("@contextmanager()\ndef f():\n yield 1\n")
        self.assertEqual(kinds(r), ["invalid_decorator_call"])

    def test_decorator_call_args_unknown(self):
        r = scan("@contextmanager(x)\ndef f():\n yield 1\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_attribute_decorator_clean(self):
        r = scan("@contextlib.contextmanager\ndef f():\n yield 1\n")
        self.assertEqual(r["verdict"], "clean")

    def test_alias_import_clean(self):
        r = scan_sources({"a.py": "from contextlib import contextmanager as cm\n"
                                   "@cm\ndef f():\n yield 1\n"})
        self.assertEqual(r["verdict"], "clean")

    def test_shadowed_decorator_unknown(self):
        r = scan_sources({"a.py": "from elsewhere import contextmanager\n"
                                   "@contextmanager\ndef f():\n yield 1\n"})
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["unknown"][0]["reason"], "shadowed_decorator")

    def test_foreign_attribute_unknown(self):
        r = scan("@other.contextmanager\ndef f():\n yield 1\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_complete_pair_clean(self):
        r = scan("class C:\n def __enter__(self): return self\n"
                 " def __exit__(self, *a): return False\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["counts"]["pairs_complete"], 1)

    def test_enter_without_exit_red(self):
        r = scan("class C:\n def __enter__(self): return self\n")
        self.assertEqual(kinds(r), ["enter_without_exit"])

    def test_exit_without_enter_red(self):
        r = scan("class C:\n def __exit__(self, *a): return False\n")
        self.assertEqual(kinds(r), ["exit_without_enter"])

    def test_aenter_without_aexit_red(self):
        r = scan("class C:\n async def __aenter__(self): return self\n")
        self.assertEqual(kinds(r), ["aenter_without_aexit"])

    def test_aexit_without_aenter_red(self):
        r = scan("class C:\n async def __aexit__(self, *a): return False\n")
        self.assertEqual(kinds(r), ["aexit_without_aenter"])

    def test_missing_half_with_base_unknown(self):
        r = scan("class C(Base):\n def __enter__(self): return self\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["unknown"][0]["reason"], "inherited_pair")

    def test_object_base_still_judged(self):
        r = scan("class C(object):\n def __enter__(self): return self\n")
        self.assertEqual(kinds(r), ["enter_without_exit"])

    def test_enter_arity_red(self):
        r = scan("class C:\n def __enter__(self, extra): return self\n"
                 " def __exit__(self, *a): return False\n")
        self.assertEqual(kinds(r), ["dunder_arity"])

    def test_exit_arity_red(self):
        r = scan("class C:\n def __enter__(self): return self\n"
                 " def __exit__(self, a): return False\n")
        self.assertEqual(kinds(r), ["dunder_arity"])

    def test_exit_defaults_clean(self):
        r = scan("class C:\n def __enter__(self): return self\n"
                 " def __exit__(self, a=None, b=None, c=None): return False\n")
        self.assertEqual(r["verdict"], "clean")

    def test_no_receiver_arity_red(self):
        r = scan("class C:\n def __enter__(): return 1\n"
                 " def __exit__(self, *a): return False\n")
        self.assertEqual(kinds(r), ["dunder_arity"])

    def test_staticmethod_pair_clean(self):
        r = scan("class C:\n @staticmethod\n def __enter__(): return 1\n"
                 " @staticmethod\n def __exit__(*a): return False\n")
        self.assertEqual(r["verdict"], "clean")

    def test_classmethod_pair_clean(self):
        r = scan("class C:\n @classmethod\n def __enter__(cls): return cls\n"
                 " @classmethod\n def __exit__(cls, *a): return False\n")
        self.assertEqual(r["verdict"], "clean")

    def test_kwonly_required_arity_red(self):
        r = scan("class C:\n def __enter__(self, *, flag): return self\n"
                 " def __exit__(self, *a): return False\n")
        self.assertEqual(kinds(r), ["dunder_arity"])

    def test_async_enter_mismatch_red(self):
        r = scan("class C:\n async def __enter__(self): return self\n"
                 " def __exit__(self, *a): return False\n")
        self.assertEqual(kinds(r), ["async_dunder_mismatch"])

    def test_sync_aenter_mismatch_red(self):
        r = scan("class C:\n def __aenter__(self): return self\n"
                 " async def __aexit__(self, *a): return False\n")
        self.assertEqual(kinds(r), ["async_dunder_mismatch"])

    def test_duplicate_dunder_red(self):
        r = scan("class C:\n def __enter__(self): return 1\n"
                 " def __enter__(self): return 2\n"
                 " def __exit__(self, *a): return False\n")
        self.assertEqual(kinds(r), ["duplicate_context_dunder"])

    def test_dunder_overwritten_red(self):
        r = scan("class C:\n def __enter__(self): return self\n"
                 " def __exit__(self, *a): return False\n __enter__ = None\n")
        self.assertEqual(kinds(r), ["context_dunder_overwritten"])

    def test_assignment_dunder_unknown(self):
        r = scan("class C:\n __enter__ = make_enter\n"
                 " def __exit__(self, *a): return False\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_conditional_dunder_unknown(self):
        r = scan("class C:\n if FLAG:\n  def __enter__(self): return self\n"
                 " def __exit__(self, *a): return False\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_property_dunder_unknown(self):
        r = scan("class C:\n @property\n def __enter__(self): return lambda: self\n"
                 " def __exit__(self, *a): return False\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertIn("descriptor_decorator",
                      [u["reason"] for u in r["unknown"]])

    def test_no_sites_never_clean(self):
        r = scan("def f():\n return 1\n")
        self.assertEqual(r["verdict"], "no_sites")

    def test_parse_error_unknown(self):
        r = scan_sources({"a.py": "def broken(:\n"})
        self.assertEqual(r["verdict"], "unknown")

    def test_bad_input_and_empty(self):
        self.assertEqual(scan_sources("nope")["verdict"], "bad_input")
        self.assertEqual(scan_sources({})["verdict"], "no_sources")

    def test_identity_line_move_stable(self):
        a = scan("@contextmanager\ndef f():\n return 1\n")
        b = scan("\n\n\n@contextmanager\ndef f():\n return 1\n")
        self.assertEqual(a["findings"][0]["identity"],
                         b["findings"][0]["identity"])

    def test_duplicates_distinct(self):
        r = scan("class C:\n def __enter__(self): return self\n"
                 "class D:\n def __enter__(self): return self\n")
        ids = [f["identity"] for f in r["findings"]]
        self.assertEqual(len(ids), 2); self.assertNotEqual(ids[0], ids[1])

    def test_test_exempt_opt_in(self):
        body = H + "@contextmanager\ndef f():\n return 1\n"
        r = scan_sources({"tests/test_x.py": body}, exempt_tests=True)
        self.assertEqual(r["counts"]["test_exempt"], 1)
        self.assertEqual(r["verdict"], "no_sites")

    def test_exclusions_counted_unused_named(self):
        r = scan_sources({"a.py": H, "b.py": H}, exclusions=("a.py", "zzz.py"))
        self.assertEqual(r["counts"]["excluded"], 1)
        self.assertEqual(r["unused_exclusions"], ["zzz.py"])

    def test_findings_plus_unknown_blocks_clean(self):
        r = scan("@contextmanager\ndef f():\n return 1\n"
                 "@contextmanager\ndef g(c):\n if c:\n  yield 1\n")
        self.assertEqual(r["verdict"], "unknown"); self.assertEqual(len(kinds(r)), 1)

    def test_ratchet_ok_and_tighten(self):
        r = scan("@contextmanager\ndef f():\n return 1\n")
        ids = [f["identity"] for f in r["findings"]]
        self.assertEqual(check_ratchet(r, ids)["verdict"], "ok")
        clean = scan("@contextmanager\ndef f():\n yield 1\n")
        out = check_ratchet(clean, ids)
        self.assertEqual(out["verdict"], "ok"); self.assertEqual(out["removed"], 1)

    def test_ratchet_regression_falling_total(self):
        r = scan("@contextmanager\ndef f():\n return 1\n"
                 "@contextmanager\ndef g():\n return 2\n")
        ids = [f["identity"] for f in r["findings"]]
        smaller = scan("@contextmanager\ndef h():\n return 3\n")
        out = check_ratchet(smaller, ids)
        self.assertEqual(out["verdict"], "regression")
        self.assertLess(out["current"], out["baseline"])

    def test_ratchet_unknown_cannot_pass(self):
        r = scan("@contextmanager\ndef f(c):\n if c:\n  yield 1\n")
        self.assertEqual(check_ratchet(r, [])["verdict"], "unknown")
        self.assertEqual(check_ratchet("nope", [])["verdict"], "bad_input")


if __name__ == "__main__":
    unittest.main()
