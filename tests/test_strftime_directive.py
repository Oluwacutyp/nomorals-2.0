import unittest

from nomorals.agents.strftime_directive import KINDS, ratchet, scan


def one(src, **kw):
    return scan({"mod.py": src}, **kw)


def kinds(result):
    return [f["kind"] for f in result["findings"]]


class DirectiveTests(unittest.TestCase):
    def test_seed_invalid_directive_red(self):
        r = one("s = dt.strftime('%Y-%q')\n")
        self.assertEqual(r["status"], "findings")
        self.assertEqual(kinds(r), ["invalid_directive"])
        self.assertEqual(r["findings"][0]["detail"], "strftime:%q")

    def test_seed_portable_green(self):
        r = one("s = dt.strftime('%Y-%m-%d')\n")
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["safe"], 1)

    def test_percent_percent_safe(self):
        r = one("s = dt.strftime('100%%')\n")
        self.assertEqual(r["status"], "clean")

    def test_all_portable_safe(self):
        r = one("s = dt.strftime('%a %A %w %d %b %B %m %y %Y "
                "%H %I %p %M %S %f %z %Z %j %U %W %c %x %X "
                "%G %u %V')\n")
        self.assertEqual(r["status"], "clean")

    def test_strptime_invalid_red(self):
        r = one("d = datetime.strptime(s, '%Y-%q')\n")
        self.assertEqual(kinds(r), ["invalid_directive"])
        self.assertEqual(r["findings"][0]["detail"], "strptime:%q")

    def test_strptime_portable_green(self):
        r = one("d = datetime.strptime(s, '%Y-%m-%d')\n")
        self.assertEqual(r["status"], "clean")

    def test_platform_no_pad(self):
        r = one("s = dt.strftime('%-d %B')\n")
        self.assertEqual(kinds(r), ["platform_directive"])
        self.assertEqual(r["findings"][0]["detail"], "strftime:%-d")

    def test_platform_windows_hash(self):
        r = one("s = dt.strftime('%#d')\n")
        self.assertEqual(kinds(r), ["platform_directive"])

    def test_platform_epoch_and_iso(self):
        r = one("s = dt.strftime('%s %F')\n")
        self.assertEqual(kinds(r), ["platform_directive"] * 2)

    def test_platform_space_pad(self):
        r = one("s = dt.strftime('%e')\n")
        self.assertEqual(kinds(r), ["platform_directive"])

    def test_colon_z_strftime_platform(self):
        r = one("s = dt.strftime('%:z')\n")
        self.assertEqual(kinds(r), ["platform_directive"])

    def test_colon_z_strptime_invalid(self):
        r = one("d = datetime.strptime(s, '%:z')\n")
        self.assertEqual(kinds(r), ["invalid_directive"])

    def test_width_platform(self):
        r = one("s = dt.strftime('%5d')\n")
        self.assertEqual(kinds(r), ["platform_directive"])

    def test_era_modifier_platform(self):
        r = one("s = dt.strftime('%EY')\n")
        self.assertEqual(kinds(r), ["platform_directive"])

    def test_dangling_percent(self):
        r = one("s = dt.strftime('%Y-%')\n")
        self.assertEqual(kinds(r), ["dangling_percent"])

    def test_dangling_modifier(self):
        r = one("s = dt.strftime('%-')\n")
        self.assertEqual(kinds(r), ["dangling_percent"])

    def test_duplicate_bad_directive_once(self):
        r = one("s = dt.strftime('%q %q')\n")
        self.assertEqual(kinds(r), ["invalid_directive"])

    def test_two_distinct_bad(self):
        r = one("s = dt.strftime('%q %1x')\n")
        self.assertIn("invalid_directive", kinds(r))
        self.assertGreaterEqual(len(r["findings"]), 2)


class ShapeTests(unittest.TestCase):
    def test_format_int_bad_type(self):
        r = one("s = dt.strftime(123)\n")
        self.assertEqual(kinds(r), ["invalid_format_type"])

    def test_format_none_bad_type(self):
        r = one("d = datetime.strptime(s, None)\n")
        self.assertEqual(kinds(r), ["invalid_format_type"])

    def test_format_bytes_bad_type(self):
        r = one("s = dt.strftime(b'%Y')\n")
        self.assertEqual(kinds(r), ["invalid_format_type"])

    def test_strftime_no_args(self):
        r = one("s = dt.strftime()\n")
        self.assertEqual(kinds(r), ["invalid_call_shape"])

    def test_strftime_extra_arg(self):
        r = one("s = dt.strftime('%Y', tz)\n")
        self.assertEqual(kinds(r), ["invalid_call_shape"])

    def test_strptime_missing_format(self):
        r = one("d = datetime.strptime(s)\n")
        self.assertEqual(kinds(r), ["invalid_call_shape"])

    def test_keyword_shape(self):
        r = one("s = dt.strftime(format='%Y')\n")
        self.assertEqual(kinds(r), ["invalid_call_shape"])

    def test_splat_unknown(self):
        r = one("s = dt.strftime(*args)\n")
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["findings"], [])

    def test_bare_time_strftime(self):
        r = one("from time import strftime\n"
                "s = strftime('%q')\n")
        self.assertEqual(kinds(r), ["invalid_directive"])

    def test_bare_time_strptime_default_safe(self):
        r = one("from time import strptime\n"
                "d = strptime(s)\n")
        self.assertEqual(r["status"], "clean")

    def test_bare_unimported_not_site(self):
        r = one("s = strftime('%q')\n")
        self.assertEqual(r["status"], "no_sites")

    def test_module_receiver(self):
        r = one("import time\ns = time.strftime('%e')\n")
        self.assertEqual(kinds(r), ["platform_directive"])

    def test_shadowed_definition_unknown(self):
        r = one("class C:\n"
                "    def strftime(self, fmt):\n"
                "        return fmt\n"
                "s = obj.strftime('%q')\n")
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["findings"], [])


class ProofTests(unittest.TestCase):
    def test_constant_format_judged(self):
        r = one("FMT = '%Y-%q'\ns = dt.strftime(FMT)\n")
        self.assertEqual(kinds(r), ["invalid_directive"])

    def test_constant_portable_safe(self):
        r = one("FMT = '%Y-%m-%d'\ns = dt.strftime(FMT)\n")
        self.assertEqual(r["status"], "clean")

    def test_folded_concat_judged(self):
        r = one("s = dt.strftime('%Y-' + '%q')\n")
        self.assertEqual(kinds(r), ["invalid_directive"])

    def test_dynamic_format_skipped_not_safe(self):
        r = one("s = dt.strftime(fmt)\n")
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["counts"]["dynamic_skipped"], 1)
        self.assertEqual(r["counts"]["safe"], 0)

    def test_dynamic_beside_safe_clean(self):
        r = one("a = dt.strftime('%Y')\nb = dt.strftime(fmt)\n")
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["dynamic_skipped"], 1)

    def test_fstring_dynamic_skipped(self):
        r = one("s = dt.strftime(f'%Y-{x}')\n")
        self.assertEqual(r["counts"]["dynamic_skipped"], 1)

    def test_branch_disagreement_dynamic(self):
        r = one("if c:\n    FMT = '%Y'\nelse:\n"
                "    FMT = '%q'\ns = dt.strftime(FMT)\n")
        self.assertEqual(r["counts"]["dynamic_skipped"], 1)
        self.assertEqual(r["findings"], [])

    def test_rebound_constant_dynamic(self):
        r = one("FMT = '%q'\nFMT = other\n"
                "s = dt.strftime(FMT)\n")
        self.assertEqual(r["counts"]["dynamic_skipped"], 1)

    def test_param_shadows_constant(self):
        r = one("FMT = '%q'\n"
                "def f(FMT):\n"
                "    return dt.strftime(FMT)\n")
        self.assertEqual(r["counts"]["dynamic_skipped"], 1)

    def test_qualname_recorded(self):
        r = one("def f(dt):\n"
                "    return dt.strftime('%q')\n")
        self.assertEqual(r["findings"][0]["qualname"], "f")

    def test_no_raw_format_in_finding(self):
        r = one("s = dt.strftime('secret-%q')\n")
        self.assertNotIn("secret", str(r["findings"]))


class VerdictTests(unittest.TestCase):
    def test_no_sites_never_clean(self):
        r = one("x = 1\n")
        self.assertEqual(r["status"], "no_sites")

    def test_garbage_bad_input(self):
        self.assertEqual(scan("nope")["status"], "bad_input")
        self.assertEqual(scan({1: "x"})["status"], "bad_input")

    def test_empty_no_sources(self):
        self.assertEqual(scan({})["status"], "no_sources")

    def test_parse_error_unknown(self):
        r = one("def broken(:\n")
        self.assertEqual(r["status"], "unknown")

    def test_unknown_blocks_clean(self):
        r = one("a = dt.strftime('%Y')\n"
                "b = dt.strftime(*args)\n")
        self.assertEqual(r["status"], "unknown")

    def test_denominator_counts_sites(self):
        r = one("a = dt.strftime('%Y')\n"
                "b = dt.strftime('%q')\n"
                "c = dt.strftime(fmt)\n")
        self.assertEqual(r["counts"]["sites"], 3)
        self.assertEqual(r["counts"]["safe"], 1)

    def test_identity_stable_across_line_moves(self):
        a = one("s = dt.strftime('%q')\n")
        b = one("\n\n\ns = dt.strftime('%q')\n")
        self.assertEqual(a["findings"][0]["identity"],
                         b["findings"][0]["identity"])

    def test_duplicates_distinct(self):
        r = one("a = dt.strftime('%q')\n"
                "b = dt.strftime('%q')\n")
        ids = [f["identity"] for f in r["findings"]]
        self.assertEqual(len(set(ids)), 2)

    def test_exempt_tests_counted(self):
        r = scan({"tests/test_x.py": "s = dt.strftime('%q')\n"},
                 exempt_tests=True)
        self.assertEqual(r["counts"]["exempt_tests"], 1)
        self.assertEqual(r["findings"], [])

    def test_exclusions_counted_and_unused_named(self):
        r = one("s = dt.strftime('%q')\n")
        ident = r["findings"][0]["identity"]
        r2 = one("s = dt.strftime('%q')\n",
                 exclusions=[ident, "deadbeef00"])
        self.assertEqual(r2["counts"]["excluded"], 1)
        self.assertEqual(r2["unused_exclusions"], ["deadbeef00"])

    def test_ratchet_ok(self):
        r = one("s = dt.strftime('%q')\n")
        base = [f["identity"] for f in r["findings"]]
        self.assertEqual(ratchet(r, base)["status"], "ok")

    def test_ratchet_regression_falling_total(self):
        r = one("a = dt.strftime('%q')\n"
                "b = dt.strftime('%e')\n")
        base = [f["identity"] for f in r["findings"]]
        r2 = one("a = dt.strftime('%s')\n")
        out = ratchet(r2, base)
        self.assertEqual(out["status"], "regression")
        self.assertEqual(len(out["new"]), 1)

    def test_ratchet_unknown_cannot_pass(self):
        r = one("s = dt.strftime(fmt)\n")
        self.assertEqual(ratchet(r, [])["status"], "unknown")

    def test_ratchet_bad_input(self):
        self.assertEqual(ratchet({}, [])["status"], "bad_input")
        r = one("s = dt.strftime('%Y')\n")
        self.assertEqual(ratchet(r, "x")["status"], "bad_input")

    def test_kinds_exported(self):
        self.assertIn("invalid_directive", KINDS)
        self.assertEqual(len(KINDS), 5)


if __name__ == "__main__":
    unittest.main()
