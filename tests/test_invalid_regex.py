import unittest
from nomorals.agents.invalid_regex import scan, ratchet


def one(src, **kw):
    return scan({"m.py": src}, **kw)


def kinds(src, **kw):
    return [f["kind"] for f in one(src, **kw)["findings"]]


class InvalidRegex(unittest.TestCase):
    def test_seed_red(self):
        src = "import re\nx = re.compile('[')\n"
        r = one(src)
        self.assertEqual(r["status"], "findings")
        self.assertEqual(kinds(src), ["invalid_regex_literal"])

    def test_seed_green(self):
        src = "import re\nx = re.compile('[a-z]+')\n"
        r = one(src)
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["safe"], 1)

    def test_search_invalid(self):
        src = "import re\nx = re.search('(', text)\n"
        self.assertEqual(kinds(src), ["invalid_regex_literal"])

    def test_alias_module(self):
        src = "import re as rx\nx = rx.compile('*bad')\n"
        self.assertEqual(kinds(src), ["invalid_regex_literal"])

    def test_from_import(self):
        src = "from re import compile as rc\nx = rc('[')\n"
        self.assertEqual(kinds(src), ["invalid_regex_literal"])

    def test_bare_compile_not_site(self):
        src = "x = compile('[')\n"
        self.assertEqual(one(src)["status"], "no_sites")

    def test_concat_literal(self):
        src = "import re\nx = re.compile('[' + 'a')\n"
        self.assertEqual(kinds(src), ["invalid_regex_literal"])

    def test_bytes_pattern_safe(self):
        src = "import re\nx = re.compile(rb'\\d+')\n"
        self.assertEqual(one(src)["status"], "clean")

    def test_duplicate_group_name(self):
        src = "import re\nx = re.compile('(?P<n>a)(?P<n>b)')\n"
        r = one(src)
        self.assertEqual(kinds(src), ["invalid_regex_literal"])
        self.assertNotIn("'n'", r["findings"][0]["detail"])

    def test_global_flags_not_at_start(self):
        src = "import re\nx = re.compile('a(?i)b')\n"
        self.assertEqual(kinds(src), ["invalid_regex_literal"])

    def test_flags_ok(self):
        src = "import re\nx = re.compile('a b', re.VERBOSE | re.I)\n"
        self.assertEqual(one(src)["status"], "clean")

    def test_flags_from_import(self):
        src = "from re import compile, IGNORECASE\n" \
              "x = compile('a', IGNORECASE)\n"
        self.assertEqual(one(src)["status"], "clean")

    def test_flags_keyword(self):
        src = "import re\nx = re.search('a', t, flags=re.M)\n"
        self.assertEqual(one(src)["status"], "clean")

    def test_unicode_flag_bytes(self):
        src = "import re\nx = re.compile(b'a', re.UNICODE)\n"
        self.assertEqual(kinds(src), ["invalid_regex_flags"])

    def test_locale_flag_str(self):
        src = "import re\nx = re.compile('a', re.LOCALE)\n"
        self.assertEqual(kinds(src), ["invalid_regex_flags"])

    def test_ascii_unicode_incompatible(self):
        src = "import re\nx = re.compile('a', re.ASCII | re.UNICODE)\n"
        self.assertEqual(kinds(src), ["invalid_regex_flags"])

    def test_flags_string_literal(self):
        src = "import re\nx = re.compile('a', 'i')\n"
        self.assertEqual(kinds(src), ["invalid_regex_flags"])

    def test_dynamic_flags_unknown(self):
        src = "import re\nx = re.compile('[', flags)\n"
        r = one(src)
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["counts"]["unknown"], 1)

    def test_bytes_pattern_str_string(self):
        src = "import re\nx = re.search(b'a', 'text')\n"
        self.assertEqual(kinds(src), ["pattern_type_mismatch"])

    def test_str_pattern_bytes_string(self):
        src = "import re\nx = re.search('a', b'text')\n"
        self.assertEqual(kinds(src), ["pattern_type_mismatch"])

    def test_dynamic_string_safe(self):
        src = "import re\nx = re.search(b'a', text)\n"
        self.assertEqual(one(src)["status"], "clean")

    def test_repl_missing_group(self):
        src = "import re\nx = re.sub('(a)', r'\\2', text)\n"
        self.assertEqual(kinds(src), ["invalid_repl_reference"])

    def test_repl_unknown_name(self):
        src = "import re\nx = re.sub('(a)', r'\\g<nope>', text)\n"
        r = one(src)
        self.assertEqual(kinds(src), ["invalid_repl_reference"])
        self.assertNotIn("nope", r["findings"][0]["detail"])

    def test_repl_bad_escape(self):
        src = "import re\nx = re.sub('a', r'\\q', text)\n"
        self.assertEqual(kinds(src), ["invalid_repl_reference"])

    def test_repl_valid_group(self):
        src = "import re\nx = re.sub('(a)', r'\\1\\1', text)\n"
        self.assertEqual(one(src)["status"], "clean")

    def test_repl_type_mismatch(self):
        src = "import re\nx = re.sub('a', b'b', text)\n"
        self.assertEqual(kinds(src), ["pattern_type_mismatch"])

    def test_invalid_call_missing(self):
        src = "import re\nx = re.search('a')\n"
        self.assertEqual(kinds(src), ["invalid_regex_call"])

    def test_invalid_call_extra(self):
        src = "import re\nx = re.compile('a', 0, 1)\n"
        self.assertEqual(kinds(src), ["invalid_regex_call"])

    def test_invalid_call_keyword(self):
        src = "import re\nx = re.compile('a', flag=0)\n"
        self.assertEqual(kinds(src), ["invalid_regex_call"])

    def test_invalid_call_duplicate(self):
        src = "import re\nx = re.compile('a', 0, flags=0)\n"
        self.assertEqual(kinds(src), ["invalid_regex_call"])

    def test_dynamic_pattern_skipped(self):
        src = "import re\nx = re.compile(pattern)\n"
        r = one(src)
        self.assertEqual(r["status"], "no_sites")
        self.assertEqual(r["counts"]["dynamic_skipped"], 1)

    def test_splat_unknown(self):
        src = "import re\nx = re.compile(*args)\n"
        r = one(src)
        self.assertEqual(r["status"], "unknown")

    def test_kwargs_splat_unknown(self):
        src = "import re\nx = re.compile('a', **kw)\n"
        self.assertEqual(one(src)["status"], "unknown")

    def test_shadowed_re_unknown(self):
        src = "import re\nre = other\nx = re.compile('[')\n"
        self.assertEqual(one(src)["status"], "unknown")

    def test_shadowed_from_import_unknown(self):
        src = "from re import compile\ncompile = other\n" \
              "x = compile('[')\n"
        self.assertEqual(one(src)["status"], "unknown")

    def test_parse_error_unknown(self):
        r = one("import re\nx = re.compile('['\n")
        self.assertEqual(r["status"], "unknown")

    def test_no_sites_never_clean(self):
        self.assertEqual(one("x = 1\n")["status"], "no_sites")

    def test_garbage_and_empty(self):
        self.assertEqual(scan("nope")["status"], "bad_input")
        self.assertEqual(scan({})["status"], "no_sources")
        self.assertEqual(scan({"m.py": 3})["status"], "bad_input")

    def test_identity_line_move(self):
        a = one("import re\nx = re.compile('[')\n")
        b = one("\n\nimport re\nx = re.compile('[')\n")
        self.assertEqual(a["findings"][0]["identity"],
                         b["findings"][0]["identity"])
        self.assertNotEqual(a["findings"][0]["line"],
                            b["findings"][0]["line"])

    def test_no_raw_pattern(self):
        src = "import re\nx = re.compile('[secret-token')\n"
        self.assertNotIn("secret-token",
                         one(src)["findings"][0]["detail"])

    def test_duplicates_distinct(self):
        src = "import re\na = re.compile('[')\nb = re.compile('[')\n"
        ids = [f["identity"] for f in one(src)["findings"]]
        self.assertEqual(len(ids), 2)
        self.assertNotEqual(ids[0], ids[1])

    def test_qualname(self):
        src = "import re\ndef f():\n    return re.compile('[')\n"
        self.assertEqual(one(src)["findings"][0]["qualname"], "f")

    def test_exempt_tests(self):
        src = "import re\nx = re.compile('[')\n"
        r = scan({"tests/test_m.py": src}, exempt_tests=True)
        self.assertEqual(r["counts"]["exempt_tests"], 1)
        self.assertEqual(r["findings"], [])

    def test_exclusions(self):
        src = "import re\nx = re.compile('[')\n"
        ident = one(src)["findings"][0]["identity"]
        r = one(src, exclusions=[ident, "deadbeef00"])
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["counts"]["excluded"], 1)
        self.assertEqual(r["unused_exclusions"], ["deadbeef00"])

    def test_ratchet_ok_and_stale(self):
        src = "import re\nx = re.compile('[')\n"
        r = one(src)
        ident = r["findings"][0]["identity"]
        self.assertEqual(ratchet(r, [ident])["status"], "ok")
        out = ratchet(r, [ident, "deadbeef00"])
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["stale"], ["deadbeef00"])

    def test_ratchet_regression_falling_total(self):
        src = "import re\na = re.compile('[')\n" \
              "b = re.compile('(')\n"
        r = one(src)
        ids = [f["identity"] for f in r["findings"]]
        out = ratchet(r, [ids[0], "x", "y", "z"])
        self.assertEqual(out["status"], "regression")

    def test_ratchet_unknown_cannot_pass(self):
        r = one("import re\nre = o\nx = re.compile('[')\n")
        self.assertEqual(ratchet(r, [])["status"], "unknown")

    def test_ratchet_bad_baseline(self):
        r = one("import re\nx = re.compile('a')\n")
        self.assertEqual(ratchet(r, "nope")["status"], "bad_input")

    def test_denominator(self):
        src = "import re\na = re.compile('a')\n" \
              "b = re.compile('[')\nc = re.compile(pat)\n"
        r = one(src)
        self.assertEqual(r["counts"]["sites"], 2)
        self.assertEqual(r["counts"]["safe"], 1)
        self.assertEqual(r["counts"]["dynamic_skipped"], 1)
        self.assertEqual(r["by_kind"],
                         {"invalid_regex_literal": 1})


if __name__ == "__main__":
    unittest.main()
