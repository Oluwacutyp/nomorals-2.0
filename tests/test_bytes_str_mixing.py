import unittest
from nomorals.agents.bytes_str_mixing import scan, ratchet

def s(src, **kw):
    return scan({"pkg/mod.py": src}, **kw)
def kinds(src, **kw):
    return [f["kind"] for f in s(src, **kw)["findings"]]

class BytesStrMixing(unittest.TestCase):
    def test_seed_concat_red_green(self):
        self.assertEqual(kinds('x = b"a" + "b"\n'), ["bytes_str_concat"])
        r = s('x = b"a" + b"b"\n')
        self.assertEqual((r["status"], r["counts"]["safe"]), ("clean", 1))
    def test_concat_reverse_and_fstring(self):
        self.assertEqual(kinds('x = "a" + b"b"\n'), ["bytes_str_concat"])
        self.assertEqual(kinds('x = f"{y}" + b"b"\n'), ["bytes_str_concat"])
        self.assertEqual(s('x = f"{y}" + "b"\n')["status"], "clean")
    def test_encode_decode_conversions(self):
        self.assertEqual(kinds('x = "a".encode() + "b"\n'), ["bytes_str_concat"])
        self.assertEqual(kinds('x = b"a".decode() + b"b"\n'), ["bytes_str_concat"])
        self.assertEqual(s('x = "a".encode() + b"b"\n')["status"], "clean")
        self.assertEqual(kinds('x = str(y) + b"b"\n'), ["bytes_str_concat"])
        self.assertEqual(kinds('x = bytes(y) + "b"\n'), ["bytes_str_concat"])
    def test_bound_name_and_chain(self):
        self.assertEqual(kinds('a = "x"\nb = a\nx = b + b"y"\n'), ["bytes_str_concat"])
        self.assertEqual(s('a = "x"\nx = a + "y"\n')["status"], "clean")
    def test_rebound_param_unknown_not_guessed(self):
        r = s('def f(a):\n    return a + b"y"\n')
        self.assertEqual(r["status"], "no_sites")
        r = s('a = "x"\na = other\nx = a + b"y"\n')
        self.assertEqual(r["findings"], [])
    def test_conflicted_name_unknown(self):
        r = s('a = "x"\na = b"x"\nx = a + "y"\n')
        self.assertEqual((r["status"], r["counts"]["unknown"]), ("unknown", 1))
    def test_conditional_str_bytes_unknown(self):
        r = s('x = ("a" if c else b"a") + "b"\n')
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(s('x = ("a" if c else "b") + "c"\n')["status"], "clean")
    def test_shadowed_builtin_unknown(self):
        r = s('str = make\nx = str(y) + b"b"\n')
        self.assertEqual(r["status"], "unknown")
    def test_augassign(self):
        self.assertEqual(kinds('a = "x"\na += b"y"\n'), ["bytes_str_concat"])
        self.assertEqual(s('a = "x"\na += "y"\n')["status"], "clean")
    def test_equality_and_ordering(self):
        self.assertEqual(kinds('x = "a" == b"a"\n'), ["bytes_str_equality"])
        self.assertEqual(kinds('x = "a" != b"a"\n'), ["bytes_str_equality"])
        self.assertEqual(kinds('x = "a" < b"b"\n'), ["bytes_str_ordering"])
        self.assertEqual(s('x = "a" == "a"\ny = b"a" < b"b"\n')["status"], "clean")
        self.assertEqual(s('x = name == "a"\n')["status"], "no_sites")
    def test_chained_compare(self):
        self.assertIn("bytes_str_equality", kinds('x = "a" == "b" == b"b"\n'))
    def test_membership(self):
        self.assertEqual(kinds('x = "a" in b"ab"\n'), ["bytes_str_membership"])
        self.assertEqual(kinds('x = b"a" in "ab"\n'), ["bytes_str_membership"])
        self.assertEqual(s('x = "a" in "ab"\ny = 1 in b"ab"\nz = b"ab"[0] in b"ab"\n')["status"], "clean")
    def test_join_display(self):
        self.assertEqual(kinds('x = "".join([b"a"])\n'), ["bytes_str_join"])
        self.assertEqual(kinds('x = b"".join(["a"])\n'), ["bytes_str_join"])
        self.assertEqual(s('x = "".join(["a", "b"])\ny = b"".join([b"a"])\n')["status"], "clean")
    def test_join_provable_arg(self):
        self.assertEqual(kinds('x = "".join(b"ab")\n'), ["bytes_str_join"])
        self.assertEqual(kinds('x = b"".join(b"ab")\n'), ["bytes_str_join"])
        self.assertEqual(kinds('x = b"".join("ab")\n'), ["bytes_str_join"])
        self.assertEqual(s('x = "".join("ab")\n')["status"], "clean")
        self.assertEqual(s('x = "".join(xs)\n')["status"], "no_sites")
    def test_join_partial_unknown(self):
        r = s('x = "".join(["a", y])\n')
        self.assertEqual(r["status"], "unknown")
    def test_wrong_type_method(self):
        self.assertEqual(kinds('x = b"a".encode()\n'), ["bytes_str_method"])
        self.assertEqual(kinds('x = "a".decode()\n'), ["bytes_str_method"])
        self.assertEqual(kinds('x = b"a".format()\n'), ["bytes_str_method"])
        self.assertEqual(kinds('x = "a".hex()\n'), ["bytes_str_method"])
        self.assertEqual(s('x = "a".encode()\ny = b"a".decode()\nz = b"a".hex()\n')["status"], "clean")
    def test_method_argument(self):
        self.assertEqual(kinds('x = "a".replace(b"a", b"b")\n'), ["bytes_str_method_argument"])
        self.assertEqual(kinds('x = b"a".split("a")\n'), ["bytes_str_method_argument"])
        self.assertEqual(kinds('x = "abc".startswith(b"a")\n'), ["bytes_str_method_argument"])
        self.assertEqual(kinds('x = "abc".startswith(("a", b"b"))\n'), ["bytes_str_method_argument"])
        self.assertEqual(s('x = "a".replace("a", "b")\ny = b"a".split()\nz = "a".strip(None)\nw = "abc".startswith(("a", "b"))\n')["status"], "clean")
    def test_percent_format(self):
        self.assertEqual(kinds('x = b"%s" % "a"\n'), ["bytes_str_percent_format"])
        self.assertEqual(kinds('x = b"%s %s" % (b"a", "b")\n'), ["bytes_str_percent_format"])
        self.assertEqual(s('x = b"%s" % b"a"\ny = "%s" % b"a"\n')["status"], "clean")
    def test_slice_and_preserve(self):
        self.assertEqual(kinds('x = "abc"[:1] + b"d"\n'), ["bytes_str_concat"])
        self.assertEqual(kinds('x = b"abc".upper() + "d"\n'), ["bytes_str_concat"])
        self.assertEqual(s('x = "abc".upper() + "d"\n')["status"], "clean")
    def test_identity_line_move_and_duplicates(self):
        a = s('x = b"a" + "b"\n')["findings"][0]["identity"]
        b = s('\n\n\nx = b"a" + "b"\n')["findings"][0]["identity"]
        self.assertEqual(a, b)
        ids = [f["identity"] for f in s('x = b"a" + "b"\ny = b"a" + "b"\n')["findings"]]
        self.assertEqual(len(set(ids)), 2)
    def test_qualname(self):
        f = s('class C:\n    def m(self):\n        return b"a" + "b"\n')["findings"][0]
        self.assertEqual(f["qual"], "C.m")
    def test_garbage_empty_parse_no_sites(self):
        self.assertEqual(scan("nope")["status"], "bad_input")
        self.assertEqual(scan({})["status"], "no_sources")
        self.assertEqual(s("def broken(:\n")["status"], "unknown")
        self.assertEqual(s("x = 1\n")["status"], "no_sites")
    def test_exempt_tests(self):
        src = {"tests/test_x.py": 'x = b"a" + "b"\n'}
        self.assertEqual(scan(src)["status"], "findings")
        r = scan(src, exempt_tests=True)
        self.assertEqual(r["counts"]["exempt_tests"], 1)
        self.assertEqual(r["findings"], [])
    def test_exclusions(self):
        src = 'x = b"a" + "b"\n'
        ident = s(src)["findings"][0]["identity"]
        r = s(src, exclusions=[ident, "unused:id"])
        self.assertEqual((r["findings"], r["counts"]["excluded"]), ([], 1))
        self.assertEqual(r["unused_exclusions"], ["unused:id"])
    def test_ratchet(self):
        r = s('x = b"a" + "b"\n')
        ident = r["findings"][0]["identity"]
        self.assertEqual(ratchet(r, [ident])["status"], "ok")
        self.assertEqual(ratchet(r, [])["status"], "regression")
        # falling total with a new site still regresses
        r2 = s('x = b"c" + "d"\n')
        self.assertEqual(ratchet(r2, [ident, "stale:1"])["status"], "regression")
        self.assertEqual(ratchet(s("x = 1\n"), [])["status"], "unknown")
        self.assertEqual(ratchet(r, "nope")["status"], "bad_input")
    def test_denominator(self):
        r = s('x = b"a" + b"b"\ny = "a" == "b"\nz = name == "c"\n')
        self.assertEqual((r["counts"]["sites"], r["counts"]["safe"]), (2, 2))
        self.assertEqual(r["status"], "clean")

if __name__ == "__main__":
    unittest.main()
