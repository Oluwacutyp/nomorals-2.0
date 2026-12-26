import unittest

from nomorals.agents.bool_trap import ratchet, scan


def one(src, path="m.py", **kw):
    return scan({path: src}, **kw)


class BoolTrapTests(unittest.TestCase):
    def kinds(self, result):
        return sorted(f["kind"] for f in result["findings"])

    def test_seed_red_flag_param(self):
        r = one("def render(template, strict: bool):\n"
                "    return template\n")
        self.assertEqual(r["status"], "findings")
        self.assertEqual(self.kinds(r), ["bool_flag_param"])
        self.assertEqual(r["findings"][0]["param"], "strict")
        self.assertEqual(r["counts"]["sites"], 1)

    def test_seed_green_kwonly(self):
        r = one("def render(template, *, strict: bool):\n"
                "    return template\n")
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["safe"], 1)

    def test_adjacent_bool_params_swap_trap(self):
        r = one("def copy(src, overwrite: bool, follow: bool):\n"
                "    return src\n")
        self.assertEqual(self.kinds(r),
                         ["adjacent_bool_params"] * 2)
        self.assertEqual(sorted(f["param"] for f in r["findings"]),
                         ["follow", "overwrite"])

    def test_adjacent_via_defaults(self):
        r = one("def f(a=True, b=False):\n    return a\n")
        self.assertEqual(self.kinds(r),
                         ["adjacent_bool_params"] * 2)

    def test_sole_and_first_bool_safe(self):
        r = one("def set_enabled(enabled: bool):\n    return enabled\n"
                "def g(flag: bool, name):\n    return name\n")
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["safe"], 2)

    def test_default_bool_after_value(self):
        r = one("def fetch(url, cache=True):\n    return url\n")
        self.assertEqual(self.kinds(r), ["bool_flag_param"])

    def test_bool_call_default_provable(self):
        r = one("def fetch(url, cache=bool(1)):\n    return url\n")
        self.assertEqual(self.kinds(r), ["bool_flag_param"])

    def test_optional_bool_counts(self):
        r = one("from typing import Optional\n"
                "def fetch(url, cache: Optional[bool] = None):\n"
                "    return url\n"
                "def g(url, strict: bool | None = None):\n"
                "    return url\n")
        self.assertEqual(self.kinds(r), ["bool_flag_param"] * 2)

    def test_string_annotation_bool(self):
        r = one("def fetch(url, cache: 'bool'):\n    return url\n")
        self.assertEqual(self.kinds(r), ["bool_flag_param"])

    def test_name_only_not_guessed(self):
        r = one("def fetch(url, is_ready):\n    return url\n")
        self.assertEqual(r["status"], "no_sites")

    def test_positional_only_detail(self):
        r = one("def fetch(url, cache: bool, /):\n    return url\n")
        self.assertEqual(r["findings"][0]["detail"],
                         "positional_only")

    def test_method_receiver_skipped(self):
        r = one("class C:\n"
                "    def show(self, strict: bool):\n"
                "        return strict\n")
        # strict is first real parameter: safe
        self.assertEqual(r["status"], "clean")
        r2 = one("class C:\n"
                 "    def show(self, name, strict: bool):\n"
                 "        return name\n")
        self.assertEqual(self.kinds(r2), ["bool_flag_param"])
        self.assertEqual(r2["findings"][0]["qualname"], "C.show")

    def test_init_flag(self):
        r = one("class C:\n"
                "    def __init__(self, host, tls: bool):\n"
                "        self.host = host\n")
        self.assertEqual(self.kinds(r), ["bool_flag_param"])

    def test_lambda_flag(self):
        r = one("f = lambda url, cache=True: url\n")
        self.assertEqual(self.kinds(r), ["bool_flag_param"])

    def test_decorated_unknown(self):
        r = one("@route('/x')\n"
                "def handler(req, strict: bool):\n    return req\n")
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["counts"]["unknown"], 1)
        self.assertEqual(r["findings"], [])

    def test_bool_rebound_unknown(self):
        r = one("bool = int\n"
                "def fetch(url, cache: bool):\n    return url\n")
        self.assertEqual(r["status"], "unknown")

    def test_conflicting_annotation_default_unknown(self):
        r = one("def fetch(url, retries: int = True):\n"
                "    return url\n")
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["counts"]["unknown"], 1)

    def test_positional_bool_literal_call(self):
        r = one("render(template, True)\n")
        self.assertEqual(self.kinds(r), ["positional_bool_literal"])
        self.assertEqual(r["findings"][0]["param"], "render[1]")

    def test_two_bool_literals_both_named(self):
        r = one("copy(src, True, False)\n")
        self.assertEqual(self.kinds(r),
                         ["positional_bool_literal"] * 2)

    def test_first_arg_bool_literal_safe(self):
        r = one("set_enabled(True)\n")
        self.assertEqual(r["status"], "clean")

    def test_keyword_bool_literal_safe(self):
        r = one("render(template, strict=True)\n")
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["safe"], 1)

    def test_default_method_and_assert_safe(self):
        r = one("x = cfg.get('k', True)\n"
                "y = cfg.pop('k', False)\n"
                "assertEqual(a, True)\n")
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["safe"], 3)

    def test_attribute_callee_named(self):
        r = one("self.render(template, False)\n")
        self.assertEqual(r["findings"][0]["param"],
                         "self.render[1]")

    def test_nested_qualname(self):
        r = one("def outer():\n"
                "    def inner(url, cache: bool):\n"
                "        return url\n"
                "    return inner\n")
        self.assertEqual(r["findings"][0]["qualname"], "outer.inner")

    def test_identity_stable_across_line_moves(self):
        src = "def fetch(url, cache: bool):\n    return url\n"
        a = one(src)["findings"][0]["identity"]
        b = one("\n\n\n" + src)["findings"][0]["identity"]
        self.assertEqual(a, b)

    def test_duplicate_definitions_distinct(self):
        src = ("def fetch(url, cache: bool):\n    return url\n"
               "def fetch(url, cache: bool):\n    return url\n")
        r = one(src)
        ids = [f["identity"] for f in r["findings"]]
        self.assertEqual(len(set(ids)), 2)

    def test_garbage_empty_parse_no_sites(self):
        self.assertEqual(scan("nope")["status"], "bad_input")
        self.assertEqual(scan({})["status"], "no_sources")
        self.assertEqual(one("def broken(:\n")["status"], "unknown")
        self.assertEqual(one("x = 1\n")["status"], "no_sites")

    def test_exempt_tests_opt_in(self):
        src = "def fetch(url, cache: bool):\n    return url\n"
        r = scan({"tests/test_x.py": src}, exempt_tests=True)
        self.assertEqual(r["counts"]["exempt_tests"], 1)
        self.assertEqual(r["status"], "unknown")  # zero files scanned
        r2 = scan({"tests/test_x.py": src})
        self.assertEqual(r2["status"], "findings")

    def test_exclusions_counted_unused_named(self):
        src = "def fetch(url, cache: bool):\n    return url\n"
        ident = one(src)["findings"][0]["identity"]
        r = one(src, exclusions=[ident, "deadbeef00"])
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["excluded"], 1)
        self.assertEqual(r["unused_exclusions"], ["deadbeef00"])

    def test_ratchet(self):
        src = "def fetch(url, cache: bool):\n    return url\n"
        r = one(src)
        ident = r["findings"][0]["identity"]
        self.assertEqual(ratchet(r, [ident])["status"], "ok")
        self.assertEqual(ratchet(r, [])["status"], "regression")
        # falling total, new site: still regression
        r2 = one("def g(url, strict: bool):\n    return url\n")
        out = ratchet(r2, [ident, "aaaaaaaaaa"])
        self.assertEqual(out["status"], "regression")
        self.assertEqual(len(out["stale"]), 2)
        # unknown scan cannot pass
        self.assertEqual(ratchet(one("x = 1\n"), [])["status"],
                         "unknown")
        self.assertEqual(ratchet(r, "nope")["status"], "bad_input")


if __name__ == "__main__":
    unittest.main()
