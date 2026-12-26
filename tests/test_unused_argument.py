import unittest

from nomorals.agents.unused_argument import ratchet, scan


def one(src, path="m.py", **kw):
    return scan({path: src}, **kw)


class UnusedArgumentTests(unittest.TestCase):
    def kinds(self, result):
        return sorted(f["kind"] for f in result["findings"])

    def test_seed_red_private(self):
        r = one("def _render(template, ctx):\n    return template\n")
        self.assertEqual(r["status"], "findings")
        self.assertEqual(self.kinds(r), ["unused_private_argument"])
        self.assertEqual(r["findings"][0]["param"], "ctx")
        self.assertEqual(r["counts"]["sites"], 2)
        self.assertEqual(r["counts"]["safe"], 1)

    def test_seed_green_used(self):
        r = one("def _render(template, ctx):\n"
                "    return template.format(**ctx)\n")
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["safe"], 2)

    def test_public_interface_skipped(self):
        r = one("def render(template, ctx):\n    return template\n"
                "class V:\n    def show(self, ctx):\n"
                "        return 1\n")
        self.assertEqual(r["status"], "no_sites")
        self.assertEqual(r["counts"]["interface_skipped"], 3)

    def test_dropped_init(self):
        r = one("class C:\n    def __init__(self, host, timeout):\n"
                "        self.host = host\n")
        self.assertEqual(self.kinds(r), ["dropped_init_argument"])
        self.assertEqual(r["findings"][0]["param"], "timeout")
        self.assertEqual(r["findings"][0]["qualname"], "C.__init__")

    def test_init_stored_and_super_forwarded_safe(self):
        r = one("class C(B):\n"
                "    def __init__(self, host, timeout):\n"
                "        super().__init__(timeout)\n"
                "        self.host = host\n")
        self.assertEqual(r["status"], "clean")

    def test_nested_unused(self):
        r = one("def outer():\n"
                "    def helper(a, b):\n        return a\n"
                "    return helper(1, 2)\n")
        self.assertEqual(self.kinds(r), ["unused_nested_argument"])

    def test_varargs_kwargs_swallowed(self):
        r = one("def _f(a, *args, **kwargs):\n    return a\n")
        self.assertEqual(self.kinds(r),
                         ["unused_kwargs", "unused_varargs"])

    def test_varargs_used_safe(self):
        r = one("def _f(a, *args, **kwargs):\n"
                "    return a, args, kwargs\n")
        self.assertEqual(r["status"], "clean")

    def test_underscore_param_intentional(self):
        r = one("def _f(a, _ctx, *_rest, **_kw):\n    return a\n")
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["safe"], 4)

    def test_closure_load_counts(self):
        r = one("def _f(a, b):\n"
                "    def g():\n        return b\n"
                "    return a + g()\n")
        self.assertEqual(r["status"], "clean")

    def test_shadowed_closure_load_does_not_count(self):
        r = one("def _f(a, b):\n"
                "    def g(b):\n        return b\n"
                "    return a + g(1)\n")
        self.assertEqual(self.kinds(r), ["unused_private_argument"])
        self.assertEqual(r["findings"][0]["param"], "b")

    def test_nonlocal_load_counts(self):
        r = one("def _f(a, b):\n"
                "    def g():\n        nonlocal b\n"
                "        b += 1\n        return b\n"
                "    return a + g()\n")
        self.assertEqual(r["status"], "clean")

    def test_nested_default_counts(self):
        r = one("def _f(a, b):\n"
                "    def g(x=b):\n        return x\n"
                "    return a + g()\n")
        self.assertEqual(r["status"], "clean")

    def test_comprehension_shadow(self):
        r = one("def _f(a, b):\n"
                "    return a + sum(b for b in range(3))\n")
        self.assertEqual(self.kinds(r), ["unused_private_argument"])

    def test_augassign_and_fstring_count(self):
        r = one("def _f(a, b):\n    a += 1\n    return f'{a}{b}'\n")
        self.assertEqual(r["status"], "clean")

    def test_rebound_before_use_named(self):
        r = one("def _f(a, b):\n    b = 3\n    return a\n")
        self.assertEqual(r["findings"][0]["detail"],
                         "rebound_before_use")
        # Loaded after rebinding: name used, counted safe
        # (conservative), never a finding.
        r2 = one("def _f(a, b):\n    b = 3\n    return a + b\n")
        self.assertEqual(r2["status"], "clean")

    def test_kwonly_and_posonly(self):
        r = one("def _f(a, /, b, *, c, d):\n    return a + c\n")
        self.assertEqual(sorted(f["param"] for f in r["findings"]),
                         ["b", "d"])

    def test_private_method_and_receiver(self):
        r = one("class C:\n    def _show(self, ctx, mode):\n"
                "        return ctx\n")
        self.assertEqual(self.kinds(r), ["unused_private_argument"])
        self.assertEqual(r["findings"][0]["param"], "mode")

    def test_decorated_unknown(self):
        r = one("@register\ndef _f(a, b):\n    return a\n")
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["counts"]["unknown"], 1)
        self.assertEqual(r["findings"], [])

    def test_escaped_callback_unknown(self):
        r = one("def _f(a, b):\n    return a\n"
                "handlers = [_f]\n")
        self.assertEqual(r["status"], "unknown")

    def test_direct_call_not_escape(self):
        r = one("def _f(a, b):\n    return a\n"
                "x = _f(1, 2)\n")
        self.assertEqual(r["status"], "findings")

    def test_all_export_unknown(self):
        r = one("__all__ = ['_f']\n"
                "def _f(a, b):\n    return a\n")
        self.assertEqual(r["status"], "unknown")

    def test_dynamic_body_unknown(self):
        r = one("def _f(a, b):\n    return eval('a')\n")
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["findings"], [])

    def test_async_private(self):
        r = one("async def _f(a, b):\n    return a\n")
        self.assertEqual(self.kinds(r), ["unused_private_argument"])

    def test_identity_stable_across_line_moves(self):
        a = one("def _f(a, b):\n    return a\n")
        b = one("\n\n\ndef _f(a, b):\n    return a\n")
        self.assertEqual(a["findings"][0]["identity"],
                         b["findings"][0]["identity"])
        self.assertNotEqual(a["findings"][0]["line"],
                            b["findings"][0]["line"])

    def test_duplicate_definitions_distinct(self):
        r = one("def _f(a, b):\n    return a\n"
                "def _f(a, b):\n    return a\n")
        ids = [f["identity"] for f in r["findings"]]
        self.assertEqual(len(ids), 2)
        self.assertEqual(len(set(ids)), 2)

    def test_garbage_empty_parse_no_sites(self):
        self.assertEqual(scan("nope")["status"], "bad_input")
        self.assertEqual(scan({})["status"], "no_sources")
        self.assertEqual(one("def broken(:\n")["status"], "unknown")
        self.assertEqual(one("x = 1\n")["status"], "no_sites")

    def test_exempt_tests_opt_in(self):
        src = "def _f(a, b):\n    return a\n"
        r = scan({"tests/test_x.py": src}, exempt_tests=True)
        self.assertEqual(r["counts"]["exempt_tests"], 1)
        self.assertEqual(r["status"], "unknown")  # no files scanned
        r2 = scan({"tests/test_x.py": src})
        self.assertEqual(r2["status"], "findings")

    def test_exclusions_counted_and_unused_named(self):
        src = "def _f(a, b):\n    return a\n"
        ident = one(src)["findings"][0]["identity"]
        r = one(src, exclusions=[ident, "deadbeef00"])
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["excluded"], 1)
        self.assertEqual(r["unused_exclusions"], ["deadbeef00"])

    def test_ratchet_tighten_only(self):
        src = "def _f(a, b):\n    return a\n"
        ident = one(src)["findings"][0]["identity"]
        self.assertEqual(ratchet(one(src), [ident])["status"], "ok")
        self.assertEqual(ratchet(one(src), [])["status"],
                         "regression")
        # Falling total with a new identity is still a regression.
        other = one("def _g(a, b):\n    return a\n")
        self.assertEqual(
            ratchet(other, [ident, "aaaaaaaaaa"])["status"],
            "regression")

    def test_ratchet_unknown_and_bad_baseline(self):
        r = one("@register\ndef _f(a, b):\n    return a\n")
        self.assertEqual(ratchet(r, [])["status"], "unknown")
        self.assertEqual(ratchet(one("x = 1\n"), "nope")["status"],
                         "bad_input")


if __name__ == "__main__":
    unittest.main()
