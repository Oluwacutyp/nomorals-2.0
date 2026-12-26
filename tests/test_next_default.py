import unittest
from nomorals.agents.next_default import scan, ratchet

def one(src, **kw):
    return scan({"m.py": src}, **kw)
def kinds(src, **kw):
    return [f["kind"] for f in one(src, **kw)["findings"]]

class NextDefault(unittest.TestCase):
    def test_seed_red(self):
        r = one("def f(it):\n    return next(it)\n")
        self.assertEqual(r["status"], "findings")
        self.assertEqual(kinds("def f(it):\n    return next(it)\n"),
                         ["next_without_default"])
    def test_seed_green_default(self):
        r = one("def f(it):\n    return next(it, None)\n")
        self.assertEqual(r["status"], "clean"); self.assertEqual(r["counts"]["safe"], 1)
    def test_generator(self):
        self.assertEqual(kinds("def g(it):\n    yield next(it)\n"), ["next_in_generator"])
    def test_genexp(self):
        self.assertEqual(kinds("x = (next(it) for it in its)\n"), ["next_in_generator"])
    def test_nested_function_not_generator(self):
        src="def g(it):\n    def h():\n        return next(it)\n    yield h\n"
        self.assertEqual(kinds(src), ["next_without_default"])
    def test_anext(self):
        src="async def f(ait):\n    return await anext(ait)\n"
        self.assertEqual(kinds(src), ["anext_without_default"])
    def test_anext_default_safe(self):
        src="async def f(ait):\n    return await anext(ait, None)\n"
        self.assertEqual(one(src)["status"], "clean")
    def test_dunder(self):
        self.assertEqual(kinds("x = it.__next__()\n"), ["next_without_default"])
    def test_dunder_anext(self):
        self.assertEqual(kinds("async def f(a):\n    return await a.__anext__()\n"),
                         ["anext_without_default"])
    def test_builtins(self):
        self.assertEqual(kinds("import builtins\nx = builtins.next(it)\n"),
                         ["next_without_default"])
    def test_builtins_alias(self):
        self.assertEqual(kinds("import builtins as b\nx = b.next(it, 0)\n"), [])
    def test_invalid_zero(self):
        self.assertEqual(kinds("x = next()\n"), ["invalid_next_call"])
    def test_invalid_three(self):
        self.assertEqual(kinds("x = next(it, 1, 2)\n"), ["invalid_next_call"])
    def test_invalid_keyword(self):
        self.assertEqual(kinds("x = next(it, default=None)\n"), ["invalid_next_call"])
    def test_guarded(self):
        src="try:\n    x = next(it)\nexcept StopIteration:\n    x = None\n"
        self.assertEqual(one(src)["status"], "clean")
    def test_guarded_broad(self):
        for h in ("Exception", "BaseException", "(ValueError, StopIteration)"):
            src=f"try:\n    x = next(it)\nexcept {h}:\n    x = None\n"
            self.assertEqual(one(src)["status"], "clean", h)
    def test_guarded_bare(self):
        src="try:\n    x = next(it)\nexcept:\n    x = None\n"
        self.assertEqual(one(src)["status"], "clean")
    def test_wrong_guard(self):
        src="try:\n    x = next(it)\nexcept ValueError:\n    x = None\n"
        self.assertEqual(kinds(src), ["next_without_default"])
    def test_anext_wrong_guard(self):
        src=("async def f(a):\n    try:\n        return await anext(a)\n"
             "    except StopIteration:\n        return None\n")
        self.assertEqual(kinds(src), ["anext_without_default"])
    def test_guard_not_cross_function(self):
        src=("try:\n    def f():\n        return next(it)\n"
             "except StopIteration:\n    pass\n")
        self.assertEqual(kinds(src), ["next_without_default"])
    def test_guard_handler_body_not_guarded(self):
        src=("try:\n    pass\nexcept StopIteration:\n    x = next(it)\n")
        self.assertEqual(kinds(src), ["next_without_default"])
    def test_guarded_in_generator_safe(self):
        src=("def g(it):\n    try:\n        yield next(it)\n"
             "    except StopIteration:\n        return\n")
        self.assertEqual(one(src)["status"], "clean")
    def test_splat_unknown(self):
        r=one("x = next(*args)\n"); self.assertEqual(r["status"],"unknown")
        self.assertEqual(r["counts"]["unknown"],1)
    def test_splat_default_unknown(self):
        self.assertEqual(one("x = next(it, *rest)\n")["status"],"unknown")
    def test_shadowed_param_unknown(self):
        self.assertEqual(one("def f(next, it):\n    return next(it)\n")["status"],"unknown")
    def test_shadowed_assign_unknown(self):
        self.assertEqual(one("next = mine\nx = next(it)\n")["status"],"unknown")
    def test_dunder_args_unknown(self):
        self.assertEqual(one("x = it.__next__(1)\n")["status"],"unknown")
    def test_parse_unknown(self):
        self.assertEqual(one("def f(:\n")["status"],"unknown")
    def test_unknown_blocks_clean(self):
        r=one("x = next(it, None)\ny = next(*a)\n")
        self.assertEqual(r["status"],"unknown")
    def test_no_sites(self):
        r=one("x = len([1])\n"); self.assertEqual(r["status"],"no_sites")
    def test_garbage(self):
        self.assertEqual(scan("nope")["status"],"bad_input")
        self.assertEqual(scan({"m.py":1})["status"],"bad_input")
    def test_empty(self):
        self.assertEqual(scan({})["status"],"no_sources")
    def test_identity_line_move(self):
        a=one("x = next(it)\n")["findings"][0]["identity"]
        b=one("\n\n\nx = next(it)\n")["findings"][0]["identity"]
        self.assertEqual(a,b)
    def test_duplicates_distinct(self):
        r=one("x = next(it)\ny = next(it)\n")
        ids=[f["identity"] for f in r["findings"]]
        self.assertEqual(len(set(ids)),2)
    def test_qualname(self):
        r=one("class C:\n    def m(self, it):\n        return next(it)\n")
        self.assertEqual(r["findings"][0]["qualname"],"C.m")
    def test_exempt_tests(self):
        r=scan({"tests/test_m.py":"x = next(it)\n"}, exempt_tests=True)
        self.assertEqual(r["counts"]["exempt_tests"],1)
        self.assertEqual(r["status"],"unknown")
    def test_exclusions(self):
        r0=one("x = next(it)\n"); ident=r0["findings"][0]["identity"]
        r=one("x = next(it)\n", exclusions=[ident,"deadbeef00"])
        self.assertEqual(r["status"],"clean"); self.assertEqual(r["counts"]["excluded"],1)
        self.assertEqual(r["unused_exclusions"],["deadbeef00"])
    def test_ratchet_ok_stale(self):
        r=one("x = next(it)\n"); ident=r["findings"][0]["identity"]
        self.assertEqual(ratchet(r,[ident])["status"],"ok")
        self.assertEqual(ratchet(one("x = next(it, None)\n"),[ident])["stale"],[ident])
    def test_ratchet_regression_falling_total(self):
        r0=one("x = next(it)\ny = next(it)\n")
        base=[f["identity"] for f in r0["findings"]]
        r=one("def f(it):\n    return next(it)\n")
        self.assertEqual(ratchet(r,base)["status"],"regression")
    def test_ratchet_unknown_cannot_pass(self):
        self.assertEqual(ratchet(one("x = next(*a)\n"),[])["status"],"unknown")
        self.assertEqual(ratchet(one("x = 1\n"),[])["status"],"unknown")
    def test_ratchet_bad_baseline(self):
        self.assertEqual(ratchet(one("x = next(it)\n"),"abc")["status"],"bad_input")
    def test_denominator(self):
        r=one("a = next(it)\nb = next(it, None)\nc = len(x)\n")
        self.assertEqual(r["counts"]["sites"],2); self.assertEqual(r["counts"]["safe"],1)
        self.assertEqual(r["by_kind"],{"next_without_default":1})
if __name__=="__main__":
    unittest.main()
