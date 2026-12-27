import unittest

from nomorals.agents.decorator_contract import check_ratchet, scan

IMP = "from functools import wraps, update_wrapper\n"
GOOD = ("def dec(func):\n @wraps(func)\n def wrapper(*a, **k):\n"
        "  return func(*a, **k)\n return wrapper\n")

def kinds(src, **kw):
    r = scan({"m.py": IMP + src}, **kw)
    return r, [f["kind"] for f in r["findings"]]

class T(unittest.TestCase):
    def test_good_decorator_safe(self):
        r, k = kinds(GOOD)
        self.assertEqual(k, []); self.assertEqual(r["safe"]["wraps_present"], 1)
        self.assertEqual(r["verdict"], "clean")
    def test_missing_wraps(self):
        _, k = kinds("def dec(func):\n def wrapper(*a, **k):\n"
                     "  return func(*a, **k)\n return wrapper\n")
        self.assertEqual(k, ["missing_wraps"])
    def test_wraps_wrong_target(self):
        _, k = kinds("def other(): pass\ndef dec(func):\n @wraps(other)\n"
                     " def wrapper(*a, **k):\n  return func(*a, **k)\n"
                     " return wrapper\n")
        self.assertEqual(k, ["wraps_wrong_target"])
    def test_wraps_no_arg_wrong(self):
        _, k = kinds("def dec(func):\n @wraps()\n def wrapper(*a, **k):\n"
                     "  return func(*a, **k)\n return wrapper\n")
        self.assertEqual(k, ["wraps_wrong_target"])
    def test_update_wrapper_safe(self):
        r, k = kinds("def dec(func):\n def wrapper(*a, **k):\n"
                     "  return func(*a, **k)\n"
                     " update_wrapper(wrapper, func)\n return wrapper\n")
        self.assertEqual(k, []); self.assertEqual(r["safe"]["wraps_present"], 1)
    def test_update_wrapper_wrong(self):
        _, k = kinds("def other(): pass\ndef dec(func):\n"
                     " def wrapper(*a, **k):\n  return func(*a, **k)\n"
                     " update_wrapper(wrapper, other)\n return wrapper\n")
        self.assertEqual(k, ["wraps_wrong_target"])
    def test_manual_wrapped_safe(self):
        _, k = kinds("def dec(func):\n def wrapper(*a, **k):\n"
                     "  return func(*a, **k)\n"
                     " wrapper.__wrapped__ = func\n return wrapper\n")
        self.assertEqual(k, [])
    def test_partial_metadata_unknown(self):
        r, k = kinds("def dec(func):\n def wrapper(*a, **k):\n"
                     "  return func(*a, **k)\n"
                     " wrapper.__name__ = func.__name__\n return wrapper\n")
        self.assertEqual(k, []); self.assertGreater(r["unknown"], 0)
    def test_shadowed_wraps_unknown(self):
        r = scan({"m.py": "def wraps(x): return x\n"
                          "def dec(func):\n @wraps(func)\n"
                          " def wrapper(*a, **k):\n  return func(*a, **k)\n"
                          " return wrapper\n"})
        self.assertEqual([f["kind"] for f in r["findings"]], [])
        self.assertGreater(r["unknown"], 0)
    def test_alias_import_safe(self):
        r = scan({"m.py": "from functools import wraps as w\n"
                          "def dec(func):\n @w(func)\n"
                          " def wrapper(*a, **k):\n  return func(*a, **k)\n"
                          " return wrapper\n"})
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["safe"]["wraps_present"], 1)
    def test_factory_inner_wrapper_judged(self):
        _, k = kinds("def fac(cfg):\n def deco(func):\n"
                     "  def wrapper(*a, **k):\n   return func(*a, **k)\n"
                     "  return wrapper\n return deco\n")
        self.assertEqual(k, ["missing_wraps"])
    def test_factory_good_safe(self):
        _, k = kinds("def fac(cfg):\n def deco(func):\n  @wraps(func)\n"
                     "  def wrapper(*a, **k):\n   return func(*a, **k)\n"
                     "  return wrapper\n return deco\n")
        self.assertEqual(k, [])
    def test_wrapper_drops_result(self):
        _, k = kinds("def dec(func):\n @wraps(func)\n"
                     " def wrapper(*a, **k):\n  func(*a, **k)\n"
                     " return wrapper\n")
        self.assertEqual(k, ["wrapper_drops_result"])
    def test_wrapper_returns_other_safe(self):
        r, k = kinds("def dec(func):\n @wraps(func)\n"
                     " def wrapper(*a, **k):\n  func(*a, **k)\n  return 0\n"
                     " return wrapper\n")
        self.assertEqual(k, [])
    def test_result_returned_counted(self):
        r, _ = kinds(GOOD)
        self.assertEqual(r["safe"]["result_returned"], 1)
    def test_duplicate_wrapper(self):
        _, k = kinds("def dec(func):\n @wraps(func)\n"
                     " def wrapper(*a, **k):\n  return func(*a, **k)\n"
                     " @wraps(func)\n def wrapper(*a, **k):\n"
                     "  return func(*a, **k)\n return wrapper\n")
        self.assertEqual(k, ["duplicate_wrapper_definition"])
    def test_conditional_return_unknown(self):
        r, k = kinds("def dec(func):\n def wrapper(*a, **k):\n"
                     "  return func(*a, **k)\n if func:\n  return wrapper\n"
                     " return func\n")
        self.assertEqual(k, []); self.assertGreater(r["unknown"], 0)
    def test_registration_not_judged(self):
        r, k = kinds("reg = []\ndef dec(func):\n def wrapper(*a, **k):\n"
                     "  return func(*a, **k)\n reg.append(wrapper)\n"
                     " return func\n")
        self.assertEqual(k, []); self.assertEqual(r["sites"], 0)
    def test_returns_none_applied(self):
        _, k = kinds("def dec(func):\n pass\n@dec\ndef f(): return 1\n")
        self.assertEqual(k, ["decorator_returns_none"])
    def test_returns_none_explicit(self):
        _, k = kinds("def dec(func):\n return None\n@dec\ndef f(): pass\n")
        self.assertEqual(k, ["decorator_returns_none"])
    def test_returns_param_safe(self):
        r, k = kinds("def dec(func):\n return func\n@dec\ndef f(): pass\n")
        self.assertEqual(k, [])
        self.assertEqual(r["safe"]["decorator_returns_callable"], 1)
    def test_raising_decorator_not_none(self):
        _, k = kinds("def dec(func):\n raise ValueError\n@dec\n"
                     "def f(): pass\n")
        self.assertEqual(k, [])
    def test_factory_returns_none(self):
        _, k = kinds("def fac(cfg):\n pass\n@fac(1)\ndef f(): pass\n")
        self.assertEqual(k, ["decorator_returns_none"])
    def test_arity_two_required(self):
        _, k = kinds("def dec(func, x):\n return func\n@dec\n"
                     "def f(): pass\n")
        self.assertEqual(k, ["decorator_arity"])
    def test_arity_zero_params(self):
        _, k = kinds("def dec():\n pass\n@dec\ndef f(): pass\n")
        self.assertEqual(k, ["decorator_arity"])
    def test_arity_kwonly_required(self):
        _, k = kinds("def dec(func, *, x):\n return func\n@dec\n"
                     "def f(): pass\n")
        self.assertEqual(k, ["decorator_arity"])
    def test_arity_default_safe(self):
        r, k = kinds("def dec(func, x=1):\n return func\n@dec\n"
                     "def f(): pass\n")
        self.assertEqual(k, [])
        self.assertEqual(r["safe"]["arity_correct_application"], 1)
    def test_factory_applied_bare(self):
        _, k = kinds("def fac(cfg):\n def deco(func):\n  @wraps(func)\n"
                     "  def wrapper(*a, **k):\n   return func(*a, **k)\n"
                     "  return wrapper\n return deco\n@fac\n"
                     "def f(): pass\n")
        self.assertEqual(k, ["decorator_arity"])
    def test_factory_applied_called_safe(self):
        _, k = kinds("def fac(cfg):\n def deco(func):\n  @wraps(func)\n"
                     "  def wrapper(*a, **k):\n   return func(*a, **k)\n"
                     "  return wrapper\n return deco\n@fac(1)\n"
                     "def f(): pass\n")
        self.assertEqual(k, [])
    def test_factory_too_few_args(self):
        _, k = kinds("def fac(a, b):\n def deco(func):\n  return func\n"
                     " return deco\n@fac(1)\ndef f(): pass\n")
        self.assertEqual(k, ["decorator_arity"])
    def test_factory_too_many_args(self):
        _, k = kinds("def fac(a):\n def deco(func):\n  return func\n"
                     " return deco\n@fac(1, 2)\ndef f(): pass\n")
        self.assertEqual(k, ["decorator_arity"])
    def test_factory_unknown_keyword(self):
        _, k = kinds("def fac(a=1):\n def deco(func):\n  return func\n"
                     " return deco\n@fac(nope=1)\ndef f(): pass\n")
        self.assertEqual(k, ["decorator_arity"])
    def test_factory_keyword_safe(self):
        _, k = kinds("def fac(a=1):\n def deco(func):\n  return func\n"
                     " return deco\n@fac(a=2)\ndef f(): pass\n")
        self.assertEqual(k, [])
    def test_factory_starred_unknown(self):
        r, k = kinds("def fac(a):\n def deco(func):\n  return func\n"
                     " return deco\nargs = (1,)\n@fac(*args)\n"
                     "def f(): pass\n")
        self.assertEqual(k, []); self.assertGreater(r["unknown"], 0)
    def test_plain_used_as_factory_arity(self):
        _, k = kinds(GOOD + "@dec()\ndef f(): pass\n")
        self.assertEqual(k, ["decorator_arity"])
    def test_async_decorator_def(self):
        _, k = kinds("async def dec(func):\n return func\n@dec\n"
                     "def f(): pass\n")
        self.assertEqual(k, ["async_decorator_mismatch"])
    def test_async_wrapper_sync_target(self):
        _, k = kinds("def dec(func):\n @wraps(func)\n"
                     " async def wrapper(*a, **k):\n"
                     "  return func(*a, **k)\n return wrapper\n@dec\n"
                     "def f(): return 1\n")
        self.assertEqual(k, ["async_decorator_mismatch"])
    def test_async_wrapper_async_target_safe(self):
        r, k = kinds("def dec(func):\n @wraps(func)\n"
                     " async def wrapper(*a, **k):\n"
                     "  return await func(*a, **k)\n return wrapper\n@dec\n"
                     "async def f(): return 1\n")
        self.assertEqual(k, []); self.assertEqual(r["safe"]["async_matched"], 1)
    def test_sync_wrapper_async_target_returning_safe(self):
        r, k = kinds(GOOD + "@dec\nasync def f(): return 1\n")
        self.assertEqual(k, []); self.assertEqual(r["safe"]["async_matched"], 1)
    def test_sync_wrapper_async_target_drops(self):
        _, k = kinds("def dec(func):\n @wraps(func)\n"
                     " def wrapper(*a, **k):\n  func(*a, **k)\n"
                     " return wrapper\n@dec\nasync def f(): return 1\n")
        self.assertEqual(k, ["wrapper_drops_result"])
    def test_class_target_no_async_judgement(self):
        _, k = kinds("def dec(cls):\n @wraps(cls)\n"
                     " async def wrapper(*a, **k):\n  return cls(*a, **k)\n"
                     " return wrapper\n@dec\nclass C: pass\n")
        self.assertEqual(k, [])
    def test_foreign_decorator_outside_denominator(self):
        r, k = kinds("@external\ndef f(): pass\n@mod.dec\ndef g(): pass\n")
        self.assertEqual(k, []); self.assertEqual(r["sites"], 0)
        self.assertEqual(r["verdict"], "no_sites")
    def test_ambiguous_duplicate_decorator_unknown(self):
        r, k = kinds("def dec(func):\n return func\n"
                     "def dec(func):\n pass\n@dec\ndef f(): pass\n")
        self.assertEqual(k, []); self.assertGreater(r["unknown"], 0)
    def test_conditional_decorator_unknown(self):
        r, k = kinds("if True:\n def dec(func):\n  pass\n@dec\n"
                     "def f(): pass\n")
        self.assertEqual(k, []); self.assertGreater(r["unknown"], 0)
    def test_no_sites(self):
        r = scan({"m.py": "x = 1\n"})
        self.assertEqual(r["verdict"], "no_sites")
    def test_parse_unknown(self):
        r = scan({"m.py": "def dec(:\n"})
        self.assertEqual(r["verdict"], "unknown"); self.assertGreater(r["unknown"], 0)
    def test_bad_input(self):
        self.assertEqual(scan("nope")["verdict"], "bad_input")
        self.assertEqual(scan({"m.py": 1})["verdict"], "bad_input")
    def test_empty(self):
        self.assertEqual(scan({})["verdict"], "no_sources")
    def test_identity_line_move_stable(self):
        src = ("def dec(func):\n def wrapper(*a, **k):\n"
               "  return func(*a, **k)\n return wrapper\n")
        a = scan({"m.py": src})["findings"][0]["id"]
        b = scan({"m.py": "\n\n" + src})["findings"][0]["id"]
        self.assertEqual(a, b)
    def test_duplicates_distinct(self):
        src = ("def dec(func):\n def wrapper(*a, **k):\n"
               "  return func(*a, **k)\n return wrapper\n"
               "def dec2(func):\n def wrapper(*a, **k):\n"
               "  return func(*a, **k)\n return wrapper\n")
        ids = [f["id"] for f in scan({"m.py": src})["findings"]]
        self.assertEqual(len(ids), 2); self.assertEqual(len(set(ids)), 2)
    def test_exempt_tests(self):
        src = ("def dec(func):\n def wrapper(*a, **k):\n"
               "  return func(*a, **k)\n return wrapper\n")
        r = scan({"tests/test_x.py": src}, exempt_tests=True)
        self.assertEqual(r["exempted"], 1); self.assertEqual(r["findings"], [])
    def test_exclusion_used_and_unused(self):
        src = ("def dec(func):\n def wrapper(*a, **k):\n"
               "  return func(*a, **k)\n return wrapper\n")
        r = scan({"m.py": src}, exclusions=["m.py:dec:missing_wraps", "nope"])
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["exclusions_used"], ["m.py:dec:missing_wraps"])
        self.assertEqual(r["exclusions_unused"], ["nope"])
    def test_ratchet_ok(self):
        r, _ = kinds("def dec(func):\n def wrapper(*a, **k):\n"
                     "  return func(*a, **k)\n return wrapper\n")
        out = check_ratchet([r["findings"][0]["id"]], r)
        self.assertTrue(out["passed"])
    def test_ratchet_regression_falling_total(self):
        base, _ = kinds("def dec(func):\n def wrapper(*a, **k):\n"
                        "  return func(*a, **k)\n return wrapper\n"
                        "def dec2(func):\n def wrapper(*a, **k):\n"
                        "  return func(*a, **k)\n return wrapper\n")
        cur, _ = kinds("def dec(func):\n @wraps(func)\n"
                       " def wrapper(*a, **k):\n  return func(*a, **k)\n"
                       " return wrapper\n"
                       "def dec3(func):\n def wrapper(*a, **k):\n"
                       "  return func(*a, **k)\n return wrapper\n")
        out = check_ratchet([f["id"] for f in base["findings"]], cur)
        self.assertFalse(out["passed"]); self.assertEqual(len(out["new"]), 1)
    def test_ratchet_unknown_scan_cannot_pass(self):
        out = check_ratchet([], scan({"m.py": "def dec(:\n"}))
        self.assertFalse(out["passed"])
    def test_denominator_sites(self):
        r, _ = kinds(GOOD + "@dec\ndef f(): pass\n")
        self.assertEqual(r["sites"], 2)

if __name__ == "__main__":
    unittest.main()
