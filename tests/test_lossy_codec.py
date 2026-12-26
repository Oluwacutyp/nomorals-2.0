import unittest

from nomorals.agents.lossy_codec import ratchet, scan


def one(src, **kw):
    return scan({"a.py": src}, **kw)


class LossyCodecTests(unittest.TestCase):
    def kinds(self, result):
        return [f["kind"] for f in result["findings"]]

    # seed faults: red
    def test_seed_decode_ignore_red(self):
        r = one("x = raw.decode('utf-8', 'ignore')\n")
        self.assertEqual(r["status"], "findings")
        self.assertEqual(self.kinds(r), ["lossy_ignore"])

    def test_seed_strict_green(self):
        r = one("x = raw.decode('utf-8', 'strict')\n")
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["safe"], 1)

    def test_encode_replace_keyword(self):
        r = one("x = s.encode('ascii', errors='replace')\n")
        self.assertEqual(self.kinds(r), ["lossy_replace"])

    def test_open_errors_ignore(self):
        r = one("f = open(p, encoding='utf-8', errors='ignore')\n")
        self.assertEqual(self.kinds(r), ["lossy_ignore"])

    def test_open_positional_errors(self):
        r = one("f = open(p, 'r', -1, 'utf-8', 'replace')\n")
        self.assertEqual(self.kinds(r), ["lossy_replace"])

    def test_read_text_write_text(self):
        r = one("a = p.read_text('utf-8', 'ignore')\n"
                "p.write_text(t, 'utf-8', 'replace')\n")
        self.assertEqual(sorted(self.kinds(r)),
                         ["lossy_ignore", "lossy_replace"])

    def test_codecs_and_aliases(self):
        r = one("import codecs as c\n"
                "from codecs import decode as dec\n"
                "a = c.decode(raw, 'utf-8', 'ignore')\n"
                "b = dec(raw, 'utf-8', 'replace')\n"
                "f = c.open(p, 'r', 'utf-8', 'ignore')\n")
        self.assertEqual(len(r["findings"]), 3)

    def test_constructor_spellings(self):
        r = one("a = str(raw, 'utf-8', 'ignore')\n"
                "b = bytes(s, 'ascii', 'replace')\n")
        self.assertEqual(len(r["findings"]), 2)

    def test_subprocess_errors(self):
        r = one("import subprocess\n"
                "subprocess.run(cmd, text=True, errors='ignore')\n")
        self.assertEqual(self.kinds(r), ["lossy_ignore"])

    def test_typo_handler_unknown_kind(self):
        r = one("x = raw.decode('utf-8', 'ignroe')\n")
        self.assertEqual(self.kinds(r), ["unknown_error_handler"])

    def test_uppercase_handler_is_unknown(self):
        r = one("x = raw.decode('utf-8', 'IGNORE')\n")
        self.assertEqual(self.kinds(r), ["unknown_error_handler"])

    def test_nonstring_handler(self):
        r = one("x = raw.decode('utf-8', 123)\n")
        self.assertEqual(self.kinds(r), ["unknown_error_handler"])

    # safe shapes
    def test_safe_handlers(self):
        src = "".join(
            f"x{i} = raw.decode('utf-8', '{h}')\n"
            for i, h in enumerate(
                ["strict", "surrogateescape", "surrogatepass",
                 "backslashreplace", "xmlcharrefreplace",
                 "namereplace"]))
        r = one(src)
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["safe"], 6)

    def test_registered_custom_handler_safe(self):
        r = one("import codecs\n"
                "codecs.register_error('mine', handler)\n"
                "x = raw.decode('utf-8', 'mine')\n")
        self.assertEqual(r["status"], "clean")

    def test_provably_lossless_literal(self):
        r = one("a = 'abc'.encode('ascii', 'ignore')\n"
                "b = b'abc'.decode('utf-8', 'replace')\n"
                "c = 'héllo'.encode('utf-8', 'ignore')\n")
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["safe"], 3)

    def test_nonascii_literal_not_lossless(self):
        r = one("a = 'héllo'.encode('ascii', 'ignore')\n")
        self.assertEqual(self.kinds(r), ["lossy_ignore"])

    def test_default_strict_not_a_site(self):
        r = one("x = raw.decode('utf-8')\ny = s.encode()\n")
        self.assertEqual(r["status"], "no_sites")
        self.assertEqual(r["counts"]["default_strict"], 2)

    def test_plain_str_not_a_site(self):
        r = one("x = str(value)\n")
        self.assertEqual(r["status"], "no_sites")

    def test_unrecognised_errors_kwarg_ignored(self):
        r = one("df = read_csv(p, errors='ignore')\n")
        self.assertEqual(r["status"], "no_sites")

    # unknowns
    def test_dynamic_handler_unknown(self):
        r = one("x = raw.decode('utf-8', handler)\n")
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["counts"]["unknown"], 1)

    def test_kwargs_splat_unknown(self):
        r = one("x = raw.decode('utf-8', **opts)\n")
        self.assertEqual(r["status"], "unknown")

    def test_shadowed_open_unknown(self):
        r = one("def open(p, **kw):\n    pass\n"
                "f = open(p, errors='ignore')\n")
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["findings"], [])

    def test_dynamic_register_unknown(self):
        r = one("import codecs\n"
                "codecs.register_error(name, handler)\n"
                "x = raw.decode('utf-8', 'mine')\n")
        self.assertEqual(r["status"], "unknown")

    def test_parse_error_unknown(self):
        r = one("def broken(:\n")
        self.assertEqual(r["status"], "unknown")

    def test_unknown_blocks_clean(self):
        r = one("a = raw.decode('utf-8', 'strict')\n"
                "b = raw.decode('utf-8', handler)\n")
        self.assertEqual(r["status"], "unknown")

    # identity / denominator / plumbing
    def test_identity_stable_across_line_moves(self):
        a = one("x = raw.decode('utf-8', 'ignore')\n")
        b = one("\n\n\nx = raw.decode('utf-8', 'ignore')\n")
        self.assertEqual(a["findings"][0]["identity"],
                         b["findings"][0]["identity"])

    def test_duplicates_distinct(self):
        r = one("a = raw.decode('utf-8', 'ignore')\n"
                "b = raw.decode('utf-8', 'ignore')\n")
        ids = [f["identity"] for f in r["findings"]]
        self.assertEqual(len(set(ids)), 2)

    def test_qualname_recorded(self):
        r = one("class C:\n    def m(self):\n"
                "        return raw.decode('utf-8', 'ignore')\n")
        self.assertEqual(r["findings"][0]["qualname"], "C.m")

    def test_no_sites_never_clean(self):
        self.assertEqual(one("x = 1\n")["status"], "no_sites")

    def test_garbage_and_empty(self):
        self.assertEqual(scan("nope")["status"], "bad_input")
        self.assertEqual(scan({})["status"], "no_sources")
        self.assertEqual(
            scan({"a.py": 1})["status"], "bad_input")

    def test_exempt_tests_opt_in(self):
        src = {"tests/test_a.py":
               "x = raw.decode('utf-8', 'ignore')\n",
               "a.py": "y = raw.decode('utf-8', 'strict')\n"}
        r = scan(src, exempt_tests=True)
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["exempt_tests"], 1)
        self.assertEqual(scan(src)["status"], "findings")

    def test_exclusions_named(self):
        r = one("x = raw.decode('utf-8', 'ignore')\n")
        ident = r["findings"][0]["identity"]
        r2 = one("x = raw.decode('utf-8', 'ignore')\n",
                 exclusions=[ident, "deadbeef00"])
        self.assertEqual(r2["findings"], [])
        self.assertEqual(r2["counts"]["excluded"], 1)
        self.assertEqual(r2["unused_exclusions"], ["deadbeef00"])

    def test_denominator_counts_sites(self):
        r = one("a = raw.decode('utf-8', 'ignore')\n"
                "b = raw.decode('utf-8', 'strict')\n"
                "c = raw.decode('utf-8')\n")
        self.assertEqual(r["counts"]["sites"], 2)
        self.assertEqual(r["by_kind"], {"lossy_ignore": 1})

    # ratchet
    def test_ratchet_ok_and_stale(self):
        r = one("x = raw.decode('utf-8', 'ignore')\n")
        ident = r["findings"][0]["identity"]
        self.assertEqual(ratchet(r, [ident])["status"], "ok")
        self.assertEqual(
            ratchet(r, [ident, "deadbeef00"])["stale"],
            ["deadbeef00"])

    def test_ratchet_regression_falling_total(self):
        before = one("a = raw.decode('utf-8', 'ignore')\n"
                     "b = raw.decode('utf-8', 'ignore')\n")
        base = [f["identity"] for f in before["findings"]]
        after = scan({"a.py":
                      "a = raw.decode('utf-8', 'ignore')\n",
                      "b.py":
                      "c = raw.decode('utf-8', 'replace')\n"})
        self.assertEqual(ratchet(after, base)["status"],
                         "regression")

    def test_ratchet_unknown_cannot_pass(self):
        r = one("x = raw.decode('utf-8', handler)\n")
        self.assertEqual(ratchet(r, [])["status"], "unknown")
        self.assertEqual(
            ratchet(one("x = 1\n"), [])["status"], "unknown")

    def test_ratchet_bad_baseline(self):
        r = one("x = raw.decode('utf-8', 'ignore')\n")
        self.assertEqual(ratchet(r, "nope")["status"], "bad_input")


if __name__ == "__main__":
    unittest.main()
