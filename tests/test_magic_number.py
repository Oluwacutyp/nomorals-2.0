import unittest

from nomorals.agents.magic_number import KINDS, ratchet, scan


def one(src, path="pkg/mod.py", **kw):
    return scan({path: src}, **kw)


def kinds(result):
    return [f["kind"] for f in result["findings"]]


class MagicComparison(unittest.TestCase):
    def test_seed_red(self):
        r = one("def f(retries):\n    return retries > 3\n")
        self.assertEqual(r["status"], "findings")
        self.assertEqual(kinds(r), ["magic_comparison"])
        self.assertEqual(r["findings"][0]["detail"], ">:3")
        self.assertEqual(r["counts"]["sites"], 1)

    def test_named_green(self):
        r = one("def f(retries):\n"
                "    return retries > MAX_RETRIES\n")
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["safe"], 1)

    def test_named_attribute_green(self):
        r = one("def f(status):\n"
                "    return status == http.HTTP_OK\n")
        self.assertEqual(r["status"], "clean")

    def test_allowed_values_safe(self):
        for src in ("x > 0", "x == 1", "x == -1", "x < 0.0",
                    "len(xs) > 1", "x % 2 == 0"):
            r = one(f"def f(x, xs):\n    return {src}\n")
            self.assertEqual(r["status"], "clean", src)

    def test_magic_shapes(self):
        for src, detail in (
                ("status == 200", "==:200"),
                ("ratio < 0.5", "<:0.5"),
                ("age >= 18", ">=:18"),
                ("temp <= -5", "<=:-5"),
                ("elapsed > 60 * 60", ">:3600"),
                ("port != 8080", "!=:8080"),
                ("2 < count", "<:2")):
            r = one("def f(status, ratio, age, temp, elapsed,"
                    f" port, count):\n    return {src}\n")
            self.assertEqual(kinds(r), ["magic_comparison"], src)
            self.assertEqual(r["findings"][0]["detail"], detail)

    def test_chain_each_pair(self):
        r = one("def f(x):\n    return 0 < x < 100\n")
        self.assertEqual(kinds(r), ["magic_comparison"])
        self.assertEqual(r["counts"]["sites"], 2)
        self.assertEqual(r["counts"]["safe"], 1)

    def test_literal_vs_literal_not_site(self):
        r = one("def f():\n    return 2 < 3\n")
        self.assertEqual(r["status"], "no_sites")

    def test_bool_not_numeric(self):
        r = one("def f(x):\n    return x == True\n")
        self.assertEqual(r["status"], "no_sites")

    def test_identity_not_site(self):
        r = one("def f(x):\n    return x is None\n")
        self.assertEqual(r["status"], "no_sites")

    def test_complex_unknown(self):
        r = one("def f(x):\n    return x == 2j\n")
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["counts"]["unknown"], 1)

    def test_unfoldable_unknown(self):
        r = one("def f(x):\n    return x > 1 / 0\n")
        self.assertEqual(r["status"], "unknown")

    def test_oversized_power_unknown(self):
        r = one("def f(x):\n    return x > 10 ** 100\n")
        self.assertEqual(r["status"], "unknown")

    def test_lowercase_name_not_named_safe(self):
        r = one("def f(x, limit):\n    return x > limit\n")
        self.assertEqual(r["status"], "no_sites")

    def test_nested_compare_counted_once(self):
        r = one("def f(x):\n"
                "    return (x > 3) == (x < 9)\n")
        self.assertEqual(sorted(kinds(r)),
                         ["magic_comparison"] * 2)
        self.assertEqual(r["counts"]["sites"], 2)

    def test_qualname(self):
        r = one("class C:\n    def m(self, x):\n"
                "        return x > 7\n")
        self.assertEqual(r["findings"][0]["qualname"], "C.m")


class MagicMembership(unittest.TestCase):
    def test_seed_red(self):
        r = one("def f(status):\n"
                "    return status in (200, 201, 204)\n")
        self.assertEqual(kinds(r), ["magic_membership"])
        self.assertEqual(r["findings"][0]["detail"],
                         "in:200,201,204")

    def test_named_collection_green(self):
        r = one("def f(status):\n"
                "    return status in OK_STATUSES\n")
        self.assertEqual(r["status"], "clean")

    def test_named_members_green(self):
        r = one("def f(status):\n"
                "    return status in (HTTP_OK, HTTP_CREATED)\n")
        self.assertEqual(r["status"], "clean")

    def test_allowed_members_green(self):
        r = one("def f(x):\n    return x in (-1, 0, 1)\n")
        self.assertEqual(r["status"], "clean")

    def test_not_in_set(self):
        r = one("def f(status):\n"
                "    return status not in {400, 404}\n")
        self.assertEqual(r["findings"][0]["detail"],
                         "not in:400,404")

    def test_frozenset_call(self):
        r = one("def f(status):\n"
                "    return status in frozenset((200, 404))\n")
        self.assertEqual(kinds(r), ["magic_membership"])

    def test_dynamic_collection_skipped(self):
        r = one("def f(status, codes):\n"
                "    return status in codes\n")
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["counts"]["dynamic_skipped"], 1)

    def test_string_membership_dynamic(self):
        r = one("def f(ch):\n    return ch in 'abc'\n")
        self.assertEqual(r["counts"]["dynamic_skipped"], 1)


class ScanShape(unittest.TestCase):
    def test_bad_input(self):
        self.assertEqual(scan("nope")["status"], "bad_input")
        self.assertEqual(scan({1: "x"})["status"], "bad_input")
        self.assertEqual(
            scan({"a.py": "x = 1"}, exclusions="id")
            ["status"], "bad_input")

    def test_no_sources(self):
        self.assertEqual(scan({})["status"], "no_sources")

    def test_no_sites_never_clean(self):
        r = one("def f(x):\n    return x + 1\n")
        self.assertEqual(r["status"], "no_sites")

    def test_parse_error_unknown(self):
        r = one("def f(:\n")
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["counts"]["unknown"], 1)

    def test_identity_line_move_stable(self):
        a = one("def f(x):\n    return x > 3\n")
        b = one("\n\n\ndef f(x):\n    return x > 3\n")
        self.assertEqual(a["findings"][0]["identity"],
                         b["findings"][0]["identity"])

    def test_duplicates_distinct(self):
        r = one("def f(x):\n"
                "    return x > 3 or x > 3\n")
        ids = [f["identity"] for f in r["findings"]]
        self.assertEqual(len(ids), 2)
        self.assertEqual(len(set(ids)), 2)

    def test_no_raw_source(self):
        r = one("def f(secret_value):\n"
                "    return secret_value > 424242\n")
        self.assertNotIn("secret_value",
                         str(r["findings"][0]["detail"]))

    def test_exempt_tests_opt_in(self):
        src = {"tests/test_x.py":
               "def f(x):\n    return x > 3\n"}
        self.assertEqual(scan(src)["status"], "findings")
        r = scan(src, exempt_tests=True)
        self.assertEqual(r["counts"]["exempt_tests"], 1)
        self.assertEqual(r["status"], "unknown")

    def test_exclusions_counted_unused_named(self):
        src = "def f(x):\n    return x > 3\n"
        ident = one(src)["findings"][0]["identity"]
        r = one(src, exclusions=[ident, "deadbeef00"])
        self.assertEqual(r["counts"]["excluded"], 1)
        self.assertEqual(r["unused_exclusions"], ["deadbeef00"])
        self.assertEqual(r["status"], "clean")

    def test_by_kind(self):
        r = one("def f(x, s):\n"
                "    return x > 3 and s in (200, 404)\n")
        self.assertEqual(r["by_kind"],
                         {"magic_comparison": 1,
                          "magic_membership": 1})
        self.assertEqual(set(KINDS), set(r["by_kind"]))


class Ratchet(unittest.TestCase):
    def test_ok_and_stale(self):
        r = one("def f(x):\n    return x > 3\n")
        ident = r["findings"][0]["identity"]
        out = ratchet(r, [ident, "stale00000"])
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["stale"], ["stale00000"])

    def test_regression_falling_total(self):
        before = one("def f(x):\n"
                     "    return x > 3 or x > 4\n")
        baseline = [f["identity"] for f in before["findings"]]
        after = one("def f(x):\n    return x > 5\n")
        out = ratchet(after, baseline)
        self.assertEqual(out["status"], "regression")
        self.assertEqual(len(out["new"]), 1)

    def test_unknown_cannot_pass(self):
        r = one("def f(:\n")
        self.assertEqual(ratchet(r, [])["status"], "unknown")

    def test_no_sites_cannot_pass(self):
        r = one("def f(x):\n    return x\n")
        self.assertEqual(ratchet(r, [])["status"], "unknown")

    def test_bad_input(self):
        self.assertEqual(ratchet("x", [])["status"],
                         "bad_input")
        r = one("def f(x):\n    return x > 3\n")
        self.assertEqual(ratchet(r, "ident")["status"],
                         "bad_input")


if __name__ == "__main__":
    unittest.main()
