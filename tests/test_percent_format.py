import unittest

from nomorals.agents.percent_format import check_ratchet, scan_sources


def scan(src, **kw):
    return scan_sources({"pkg/mod.py": src}, **kw)


def kinds(result):
    return [f["kind"] for f in result["findings"]]


class PercentFormatTests(unittest.TestCase):
    def test_seed_too_few_red(self):
        r = scan("x = '%s %s' % (a,)\n")
        self.assertEqual(r["verdict"], "findings")
        self.assertEqual(kinds(r), ["argument_count_mismatch"])
        self.assertEqual(r["findings"][0]["detail"], "needed=2 given=1")

    def test_seed_exact_green(self):
        r = scan("x = '%s %s' % (a, b)\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["counts"]["safe"], 1)
        self.assertEqual(r["denominator"], 1)

    def test_too_many(self):
        self.assertEqual(kinds(scan("x = '%s' % (a, b)\n")),
                         ["argument_count_mismatch"])

    def test_no_conversion_extra_arg(self):
        self.assertEqual(kinds(scan("x = 'hello' % (a,)\n")),
                         ["argument_count_mismatch"])
        self.assertEqual(scan("x = 'hello' % ()\n")["verdict"], "clean")
        self.assertEqual(scan("x = 'hello' % {}\n")["verdict"], "clean")
        # CPython quirk: conversion-free template tolerates list/bytes RHS.
        self.assertEqual(scan("x = 'hello' % [1]\n")["verdict"], "clean")
        self.assertEqual(kinds(scan("x = 'hello' % 1\n")),
                         ["argument_count_mismatch"])

    def test_bare_percent_escape_safe(self):
        self.assertEqual(scan("x = '100%%' % ()\n")["verdict"], "clean")
        self.assertEqual(kinds(scan("x = '100%%' % (a,)\n")),
                         ["argument_count_mismatch"])

    def test_invalid_conversion(self):
        r = scan("x = '%q' % (a,)\n")
        self.assertEqual(kinds(r), ["invalid_conversion"])
        self.assertEqual(r["findings"][0]["detail"], "conversion=q")

    def test_dangling_percent(self):
        r = scan("x = 'abc%' % ()\n")
        self.assertEqual(kinds(r), ["invalid_conversion"])
        self.assertEqual(r["findings"][0]["detail"], "dangling_percent")

    def test_unclosed_mapping_key(self):
        r = scan("x = '%(a' % {'a': 1}\n")
        self.assertEqual(kinds(r), ["invalid_conversion"])
        self.assertEqual(r["findings"][0]["detail"], "unclosed_mapping_key")

    def test_width_percent_is_invalid_not_escape(self):
        self.assertEqual(kinds(scan("x = '%5%' % (a,)\n")),
                         ["invalid_conversion"])

    def test_bytes_only_conversion_b(self):
        self.assertEqual(kinds(scan("x = '%b' % (b'a',)\n")),
                         ["invalid_conversion"])
        self.assertEqual(scan("x = b'%b' % (b'a',)\n")["verdict"], "clean")

    def test_star_width_consumes_arg(self):
        self.assertEqual(scan("x = '%*s' % (5, a)\n")["verdict"], "clean")
        self.assertEqual(kinds(scan("x = '%*s' % (a,)\n")),
                         ["argument_count_mismatch"])

    def test_star_precision_consumes_arg(self):
        self.assertEqual(scan("x = '%.*f' % (2, 1.5)\n")["verdict"], "clean")
        self.assertEqual(kinds(scan("x = '%.*f' % (1.5,)\n")),
                         ["argument_count_mismatch"])

    def test_star_arg_must_be_int(self):
        r = scan("x = '%*s' % ('5', a)\n")
        self.assertEqual(kinds(r), ["conversion_type_mismatch"])
        self.assertEqual(r["findings"][0]["detail"], "conversion=* arg=str")

    def test_mapping_ok_and_extra_keys_safe(self):
        r = scan("x = '%(a)s %(a)s' % {'a': 1, 'b': 2}\n")
        self.assertEqual(r["verdict"], "clean")

    def test_mapping_key_missing(self):
        r = scan("x = '%(a)s %(b)s' % {'a': 1}\n")
        self.assertEqual(kinds(r), ["mapping_key_missing"])
        self.assertEqual(r["findings"][0]["detail"], "missing_keys=1")

    def test_mapping_required_tuple_and_single(self):
        self.assertEqual(kinds(scan("x = '%(a)s' % (1,)\n")),
                         ["mapping_required"])
        self.assertEqual(kinds(scan("x = '%(a)s' % 1\n")),
                         ["mapping_required"])

    def test_mapping_star_needs_positional(self):
        self.assertEqual(kinds(scan("x = '%(a)*s' % {'a': 1}\n")),
                         ["argument_count_mismatch"])

    def test_mixed_leading_positional_consumes_dict(self):
        self.assertEqual(scan("x = '%s %(a)s' % {'a': 1}\n")["verdict"],
                         "clean")
        self.assertEqual(kinds(scan("x = '%(a)s %s' % {'a': 1}\n")),
                         ["argument_count_mismatch"])

    def test_dict_as_single_positional(self):
        self.assertEqual(scan("x = '%s' % {'a': 1}\n")["verdict"], "clean")
        self.assertEqual(kinds(scan("x = '%s %s' % {'a': 1}\n")),
                         ["argument_count_mismatch"])
        self.assertEqual(kinds(scan("x = '%d' % {'a': 1}\n")),
                         ["conversion_type_mismatch"])

    def test_single_arg_shape(self):
        self.assertEqual(scan("x = '%s' % [1]\n")["verdict"], "clean")
        self.assertEqual(kinds(scan("x = '%s %s' % [1]\n")),
                         ["argument_count_mismatch"])

    def test_type_mismatch_int_conversion(self):
        r = scan("x = '%d' % ('1',)\n")
        self.assertEqual(kinds(r), ["conversion_type_mismatch"])
        self.assertEqual(r["findings"][0]["detail"], "conversion=d arg=str")
        self.assertEqual(scan("x = '%d' % (1.9,)\n")["verdict"], "clean")
        self.assertEqual(scan("x = '%d' % (True,)\n")["verdict"], "clean")

    def test_type_mismatch_hex_float_and_float_str(self):
        self.assertEqual(kinds(scan("x = '%x' % (1.0,)\n")),
                         ["conversion_type_mismatch"])
        self.assertEqual(kinds(scan("x = '%f' % ('1',)\n")),
                         ["conversion_type_mismatch"])
        self.assertEqual(scan("x = '%f' % (1,)\n")["verdict"], "clean")

    def test_char_conversion(self):
        self.assertEqual(scan("x = '%c' % (65,)\n")["verdict"], "clean")
        self.assertEqual(scan("x = '%c' % ('a',)\n")["verdict"], "clean")
        self.assertEqual(kinds(scan("x = '%c' % ('ab',)\n")),
                         ["conversion_type_mismatch"])
        self.assertEqual(kinds(scan("x = '%c' % (1114112,)\n")),
                         ["conversion_type_mismatch"])
        self.assertEqual(kinds(scan("x = '%c' % (-1,)\n")),
                         ["conversion_type_mismatch"])

    def test_bytes_template_types(self):
        self.assertEqual(scan("x = b'%s' % (b'a',)\n")["verdict"], "clean")
        self.assertEqual(kinds(scan("x = b'%s' % ('a',)\n")),
                         ["conversion_type_mismatch"])
        r = scan("x = b'%(a)b' % {'a': b'x'}\n")
        self.assertEqual(kinds(r), ["mapping_key_missing"])
        self.assertTrue(r["findings"][0]["bytes_template"])

    def test_flags_width_precision_length_safe(self):
        self.assertEqual(
            scan("x = '%-05.2f %+d %#x %ld' % (1.2, 3, 4, 5)\n")["verdict"],
            "clean")

    def test_folded_concat_template(self):
        self.assertEqual(kinds(scan("x = '%s' ' %s' % (a,)\n")),
                         ["argument_count_mismatch"])
        self.assertEqual(kinds(scan("x = ('%s' + ' %s') % (a,)\n")),
                         ["argument_count_mismatch"])

    def test_module_constant_template(self):
        src = "TPL = '%s %s'\nx = TPL % (a,)\n"
        self.assertEqual(kinds(scan(src)), ["argument_count_mismatch"])

    def test_rebound_constant_not_a_site(self):
        src = "TPL = '%s %s'\nTPL = other\nx = TPL % (a,)\n"
        r = scan(src)
        self.assertEqual(r["verdict"], "no_sites")
        self.assertEqual(r["counts"]["sites"], 0)

    def test_numeric_modulo_not_a_site(self):
        r = scan("x = 10 % 3\ny = a % b\n")
        self.assertEqual(r["verdict"], "no_sites")
        self.assertEqual(r["denominator"], 0)

    def test_dynamic_rhs_skipped_never_safe(self):
        r = scan("x = '%s %s' % args\n")
        self.assertEqual(r["verdict"], "unknown")  # all-dynamic
        self.assertEqual(r["counts"]["dynamic_skipped"], 1)
        self.assertEqual(r["counts"]["safe"], 0)

    def test_dynamic_beside_judged_counted(self):
        r = scan("x = '%s' % (a,)\ny = '%s %s' % args\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["counts"]["dynamic_skipped"], 1)
        self.assertEqual(r["denominator"], 1)

    def test_invalid_template_judged_despite_dynamic_rhs(self):
        self.assertEqual(kinds(scan("x = '%q' % args\n")),
                         ["invalid_conversion"])

    def test_starred_tuple_unknown(self):
        r = scan("x = '%s %s' % (*args,)\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["unknown"][0]["reason"], "starred_tuple")

    def test_dict_unpack_unknown(self):
        r = scan("x = '%(a)s' % {**d}\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["unknown"][0]["reason"], "dict_unpack")

    def test_non_literal_key_unknown(self):
        r = scan("x = '%(a)s' % {k: 1}\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["unknown"][0]["reason"], "non_literal_key")

    def test_parse_error_unknown(self):
        r = scan("def broken(:\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["unknown"][0]["reason"], "parse_error")

    def test_qualname_and_identity_line_move_stable(self):
        a = scan("def f():\n    return '%s %s' % (x,)\n")
        b = scan("\n\ndef f():\n    return '%s %s' % (x,)\n")
        self.assertEqual(a["findings"][0]["qualname"], "f")
        self.assertEqual(a["findings"][0]["identity"],
                         b["findings"][0]["identity"])

    def test_duplicate_sites_distinct_identities(self):
        r = scan("x = '%q' % (a,)\ny = '%q' % (b,)\n")
        ids = [f["identity"] for f in r["findings"]]
        self.assertEqual(len(ids), 2)
        self.assertEqual(len(set(ids)), 2)

    def test_no_raw_template_in_findings(self):
        r = scan("x = 'secret-token %s %s' % (a,)\n")
        self.assertNotIn("secret-token", repr(r["findings"]))

    def test_bad_input_and_empty(self):
        self.assertEqual(scan_sources("nope")["verdict"], "bad_input")
        self.assertEqual(scan_sources({"a.py": 1})["verdict"], "bad_input")
        self.assertEqual(scan_sources({})["verdict"], "no_sources")

    def test_test_exemption_opt_in_counted(self):
        sources = {"tests/test_x.py": "x = '%q' % (a,)\n"}
        self.assertEqual(scan_sources(sources)["verdict"], "findings")
        r = scan_sources(sources, exempt_tests=True)
        self.assertEqual(r["counts"]["test_exempt"], 1)
        self.assertEqual(r["findings"], [])

    def test_exclusions_counted_unused_named(self):
        r = scan_sources({"pkg/mod.py": "x = '%q' % (a,)\n"},
                         exclusions=("pkg/mod.py", "pkg/gone.py"))
        self.assertEqual(r["counts"]["excluded"], 1)
        self.assertEqual(r["unused_exclusions"], ["pkg/gone.py"])

    def test_ratchet_ok_tighten_regression_falling_total(self):
        base = scan("x = '%q' % (a,)\ny = '%z' % (b,)\n")
        ids = [f["identity"] for f in base["findings"]]
        self.assertEqual(check_ratchet(base, ids)["verdict"], "ok")
        fewer = scan("x = '%q' % (a,)\n")
        tightened = check_ratchet(fewer, ids)
        self.assertEqual(tightened["verdict"], "ok")
        self.assertEqual(tightened["removed"], 1)
        swapped = scan("def g():\n    return '%w' % (a,)\n")  # total falls, new id
        self.assertEqual(check_ratchet(swapped, ids)["verdict"], "regression")

    def test_ratchet_unknown_never_passes(self):
        r = scan("x = '%s %s' % args\n")
        self.assertEqual(check_ratchet(r, [])["verdict"], "unknown")
        self.assertEqual(check_ratchet("junk", [])["verdict"], "bad_input")


if __name__ == "__main__":
    unittest.main()
