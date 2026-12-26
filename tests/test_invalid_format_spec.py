import unittest

from nomorals.agents.invalid_format_spec import ratchet, scan


def one(src, **kw):
    return scan({"m.py": src}, **kw)


def kinds(result):
    return sorted(f["kind"] for f in result["findings"])


class TestPresentation(unittest.TestCase):
    def test_seed_red_green(self):
        red = one("x = f'{1:s}'\n")
        self.assertEqual(kinds(red),
                         ["invalid_presentation_type"])
        self.assertEqual(red["findings"][0]["detail"],
                         "fstring:int:s")
        green = one("x = f'{1:d}'\n")
        self.assertEqual(green["status"], "clean")
        self.assertEqual(green["counts"]["safe"], 1)

    def test_float_str_bool(self):
        self.assertEqual(kinds(one("x = format(1.5, 'd')\n")),
                         ["invalid_presentation_type"])
        self.assertEqual(kinds(one("x = '{:d}'.format('a')\n")),
                         ["invalid_presentation_type"])
        self.assertEqual(kinds(one("x = f'{True:s}'\n")),
                         ["invalid_presentation_type"])
        self.assertEqual(one("x = f'{True:d}'\n")["status"],
                         "clean")

    def test_unknown_type_char(self):
        r = one("x = format(1, 'q')\n")
        self.assertEqual(kinds(r),
                         ["invalid_presentation_type"])
        self.assertEqual(r["findings"][0]["detail"],
                         "format:int:q")

    def test_bytes_none_nonempty(self):
        self.assertEqual(kinds(one("x = format(b'a', '5')\n")),
                         ["invalid_presentation_type"])
        self.assertEqual(kinds(one("x = f'{None:>5}'\n")),
                         ["invalid_presentation_type"])
        self.assertEqual(one("x = format(b'a', '')\n")
                         ["status"], "clean")

    def test_provable_sources(self):
        src = ("n = 3\nx = f'{n:s}'\ny = f'{len([1]):s}'\n"
               "z = f'{int(v):s}'\nw = f'{-1.5:d}'\n")
        self.assertEqual(len(one(src)["findings"]), 4)

    def test_unprovable_skipped_not_safe(self):
        r = one("x = f'{thing:q}'\n")
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["counts"]["dynamic_skipped"], 1)
        self.assertEqual(r["status"], "unknown")

    def test_rebound_unproves(self):
        src = "n = 3\nn = thing\nx = f'{n:s}'\n"
        r = one(src)
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["counts"]["dynamic_skipped"], 1)

    def test_branch_disagreement_unproves(self):
        src = ("if c:\n    n = 3\nelse:\n    n = 'a'\n"
               "x = f'{n:s}'\n")
        self.assertEqual(one(src)["findings"], [])

    def test_param_shadows(self):
        src = "n = 3\ndef f(n):\n    return f'{n:s}'\n"
        self.assertEqual(one(src)["findings"], [])


class TestSyntaxAndOptions(unittest.TestCase):
    def test_syntax(self):
        for spec in ("..2f", "10.2.3f", ".f", "ff", "5dd"):
            r = one(f"x = format(1, {spec!r})\n")
            self.assertEqual(kinds(r), ["invalid_spec_syntax"],
                             spec)

    def test_string_options(self):
        for spec in ("+s", "#s", ",s", "_s", "zs", "=5s"):
            r = one(f"x = format('a', {spec!r})\n")
            self.assertEqual(kinds(r), ["invalid_spec_option"],
                             spec)
        self.assertEqual(one("x = format('a', '05s')\n")
                         ["status"], "clean")
        self.assertEqual(one("x = format('a', '.2s')\n")
                         ["status"], "clean")

    def test_int_options(self):
        for spec in (".2d", "zd", ",x", ",b", ",n", "_n",
                     "+c", "#c", ",c", ".2c"):
            r = one(f"x = format(65, {spec!r})\n")
            self.assertEqual(kinds(r), ["invalid_spec_option"],
                             spec)
        for spec in ("#x", "_x", ",d", "#d", "zf", "=5c"):
            self.assertEqual(
                one(f"x = format(65, {spec!r})\n")["status"],
                "clean", spec)

    def test_float_options(self):
        self.assertEqual(kinds(one("x = format(1.5, ',n')\n")),
                         ["invalid_spec_option"])
        for spec in (".2%", ",f", "zf", "#f", ".2n"):
            self.assertEqual(
                one(f"x = format(1.5, {spec!r})\n")["status"],
                "clean", spec)

    def test_fill_align(self):
        self.assertEqual(one("x = f'{1:*>5d}'\n")["status"],
                         "clean")
        self.assertEqual(one("x = f'{1:<<5}'\n")["status"],
                         "clean")
        self.assertEqual(kinds(one("x = format(1, '**>5d')\n")),
                         ["invalid_spec_syntax"])

    def test_no_raw_spec_in_detail(self):
        r = one("x = format(1, '10.2.3f')\n")
        self.assertNotIn("10.2.3f",
                         r["findings"][0]["detail"])


class TestCallsAndTemplates(unittest.TestCase):
    def test_format_shape(self):
        self.assertEqual(kinds(one("x = format()\n")),
                         ["invalid_call_shape"])
        self.assertEqual(kinds(one("x = format(1, 'd', 2)\n")),
                         ["invalid_call_shape"])
        self.assertEqual(
            kinds(one("x = format(1, spec='d')\n")),
            ["invalid_call_shape"])
        self.assertEqual(one("x = format(1)\n")["status"],
                         "clean")

    def test_spec_type(self):
        self.assertEqual(kinds(one("x = format(1, 123)\n")),
                         ["invalid_spec_type"])
        self.assertEqual(kinds(one("x = format(1, None)\n")),
                         ["invalid_spec_type"])

    def test_dynamic_spec_skipped(self):
        r = one("x = format(1, spec)\n")
        self.assertEqual(r["counts"]["dynamic_skipped"], 1)
        self.assertEqual(r["status"], "unknown")

    def test_constant_spec(self):
        src = "SPEC = 's'\nx = format(1, SPEC)\n"
        self.assertEqual(kinds(one(src)),
                         ["invalid_presentation_type"])
        src = "x = format(1, 's' + '')\n"
        self.assertEqual(kinds(one(src)),
                         ["invalid_presentation_type"])

    def test_nested_fstring_spec_dynamic(self):
        r = one("w = 5\nx = f'{1:{w}d}'\n")
        self.assertEqual(r["findings"], [])
        self.assertGreaterEqual(
            r["counts"]["dynamic_skipped"], 1)

    def test_shadowed_format_unknown(self):
        src = "def format(a, b):\n    return ''\n" \
              "x = format(1, 's')\n"
        r = one(src)
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["counts"]["unknown"], 1)
        self.assertEqual(r["status"], "unknown")

    def test_builtins_format(self):
        src = "import builtins\nx = builtins.format(1, 's')\n"
        self.assertEqual(kinds(one(src)),
                         ["invalid_presentation_type"])

    def test_splat_unknown(self):
        r = one("x = format(*args)\n")
        self.assertEqual(r["counts"]["unknown"], 1)
        r = one("x = '{:d}'.format(*args)\n")
        self.assertEqual(r["counts"]["unknown"], 1)

    def test_template_fields(self):
        self.assertEqual(kinds(one("x = '{1}'.format(1)\n")),
                         ["invalid_template_field"])
        self.assertEqual(kinds(one("x = '{name}'.format(1)\n")),
                         ["invalid_template_field"])
        self.assertEqual(
            kinds(one("x = '{0} {}'.format(1, 2)\n")),
            ["invalid_template_field"])
        self.assertEqual(
            kinds(one("x = '{} {0}'.format(1, 2)\n")),
            ["invalid_template_field"])
        self.assertEqual(kinds(one("x = '{0!q}'.format(1)\n")),
                         ["invalid_template_field"])
        self.assertEqual(kinds(one("x = '{'.format()\n")),
                         ["invalid_template_field"])
        self.assertEqual(kinds(one("x = '}'.format()\n")),
                         ["invalid_template_field"])

    def test_template_safe_and_spec(self):
        r = one("x = '{:.2f} {:d}'.format(1.5, 2)\n")
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["safe"], 1)
        self.assertEqual(r["counts"]["sites"], 1)
        self.assertEqual(
            kinds(one("x = '{name:d}'.format(name='a')\n")),
            ["invalid_presentation_type"])
        self.assertEqual(one("x = 'plain'.format()\n")
                         ["status"], "clean")

    def test_template_receiver(self):
        self.assertEqual(kinds(one("x = (1).format()\n")),
                         ["invalid_call_shape"])
        r = one("x = tpl.format(1)\n")
        self.assertEqual(r["counts"]["dynamic_skipped"], 1)
        src = "TPL = '{:d}'\nx = TPL.format('a')\n"
        self.assertEqual(kinds(one(src)),
                         ["invalid_presentation_type"])

    def test_template_suffix_and_nested_dynamic(self):
        r = one("x = '{0.x:d}'.format(thing)\n")
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["counts"]["dynamic_skipped"], 1)
        r = one("x = '{0:{1}}'.format(1, '.2f')\n")
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["counts"]["dynamic_skipped"], 1)

    def test_format_map(self):
        self.assertEqual(
            kinds(one("x = '{n:d}'.format_map({'n': 'a'})\n")),
            ["invalid_presentation_type"])
        self.assertEqual(
            kinds(one("x = '{n}'.format_map({'m': 1})\n")),
            ["invalid_template_field"])
        r = one("x = '{n:d}'.format_map(mapping)\n")
        self.assertEqual(r["counts"]["dynamic_skipped"], 1)


class TestVerdictAndRatchet(unittest.TestCase):
    def test_no_sites_never_clean(self):
        self.assertEqual(one("x = 1\n")["status"], "no_sites")

    def test_garbage_and_empty(self):
        self.assertEqual(scan("nope")["status"], "bad_input")
        self.assertEqual(scan({"m.py": 1})["status"],
                         "bad_input")
        self.assertEqual(scan({})["status"], "no_sources")
        self.assertEqual(
            scan({"m.py": "x=1\n"}, exclusions="abc")
            ["status"], "bad_input")

    def test_parse_error_unknown_blocks_clean(self):
        r = scan({"a.py": "x = f'{1:d}'\n",
                  "b.py": "def broken(:\n"})
        self.assertEqual(r["counts"]["unknown"], 1)
        self.assertEqual(r["status"], "unknown")

    def test_denominator(self):
        src = ("a = f'{1:d}'\nb = f'{thing:q}'\n"
               "c = format(1, 's')\n")
        r = one(src)
        self.assertEqual(r["counts"]["sites"], 3)
        self.assertEqual(r["counts"]["safe"], 1)
        self.assertEqual(r["counts"]["dynamic_skipped"], 1)
        self.assertEqual(len(r["findings"]), 1)

    def test_identity_line_move_and_duplicates(self):
        a = one("x = f'{1:s}'\n")
        b = one("\n\n\nx = f'{1:s}'\n")
        self.assertEqual(a["findings"][0]["identity"],
                         b["findings"][0]["identity"])
        dup = one("x = f'{1:s}'\ny = f'{2:s}'\n")
        ids = [f["identity"] for f in dup["findings"]]
        self.assertEqual(len(set(ids)), 2)

    def test_qualname(self):
        src = "def f():\n    return f'{1:s}'\n"
        self.assertEqual(one(src)["findings"][0]["qualname"],
                         "f")

    def test_exempt_tests_counted(self):
        r = scan({"tests/test_m.py": "x = f'{1:s}'\n"},
                 exempt_tests=True)
        self.assertEqual(r["counts"]["exempt_tests"], 1)
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["status"], "unknown")

    def test_exclusions_named(self):
        first = one("x = f'{1:s}'\n")
        ident = first["findings"][0]["identity"]
        r = one("x = f'{1:s}'\n",
                exclusions=[ident, "deadbeef00"])
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["counts"]["excluded"], 1)
        self.assertEqual(r["unused_exclusions"], ["deadbeef00"])

    def test_ratchet(self):
        base = one("x = f'{1:s}'\n")
        ids = [f["identity"] for f in base["findings"]]
        self.assertEqual(ratchet(base, ids)["status"], "ok")
        grown = one("x = f'{1:s}'\ny = f'{1.5:d}'\n")
        self.assertEqual(ratchet(grown, ids)["status"],
                         "regression")
        # Falling total, new identity: still regression.
        moved = one("x = f'{1.5:d}'\n")
        self.assertEqual(ratchet(moved, ids)["status"],
                         "regression")
        self.assertEqual(ratchet(one("x = f'{t:q}'\n"), [])
                         ["status"], "unknown")
        self.assertEqual(ratchet(base, "nope")["status"],
                         "bad_input")
        self.assertEqual(ratchet("nope", [])["status"],
                         "bad_input")


if __name__ == "__main__":
    unittest.main()
