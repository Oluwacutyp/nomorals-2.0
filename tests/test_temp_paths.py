import unittest

from nomorals.agents.temp_paths import ratchet_verdict, scan_temp_paths


def scan(src, path="nomorals/x.py", **kw):
    return scan_temp_paths({path: src}, **kw)


class TempPaths(unittest.TestCase):
    def test_mktemp_red_mkdtemp_green(self):
        r = scan("import tempfile\np = tempfile.mktemp()\n")
        self.assertEqual(r["verdict"], "findings")
        self.assertEqual(r["counts"]["mktemp_call"], 1)
        r = scan("import tempfile\np = tempfile.mkdtemp()\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["counts"]["safe"], 1)

    def test_from_import_and_alias(self):
        r = scan("from tempfile import mktemp as mt\np = mt()\n")
        self.assertEqual(r["counts"]["mktemp_call"], 1)
        r = scan("import tempfile as tf\np = tf.mktemp()\n")
        self.assertEqual(r["counts"]["mktemp_call"], 1)

    def test_shadowed_tempfile_unknown_not_safe(self):
        r = scan("import tempfile\ndef f(tempfile):\n    return tempfile.mktemp()\n")
        self.assertEqual(r["counts"]["mktemp_call"], 0)
        self.assertGreaterEqual(r["counts"]["unknown"], 1)
        self.assertEqual(r["verdict"], "unknown")

    def test_unproven_receiver_unknown(self):
        r = scan("def f(thing):\n    return thing.mktemp()\n")
        self.assertEqual(r["counts"]["mktemp_call"], 0)
        self.assertEqual(r["counts"]["unknown"], 1)

    def test_hardcoded_tmp(self):
        r = scan("p = open('/tmp/out.txt', 'w')\n")
        self.assertEqual(r["counts"]["hardcoded_tmp_path"], 1)
        r = scan("from pathlib import Path\np = Path('/var/tmp/x.db')\n")
        self.assertEqual(r["counts"]["hardcoded_tmp_path"], 1)

    def test_validation_and_dir_safe(self):
        r = scan("def f(p):\n    return p.startswith('/tmp/')\n")
        self.assertEqual(r["verdict"], "clean")
        r = scan("import tempfile\nd = tempfile.mkdtemp(dir='/tmp/work')\n")
        self.assertEqual(r["counts"]["hardcoded_tmp_path"], 0)
        self.assertEqual(r["verdict"], "clean")

    def test_docstring_ignored(self):
        r = scan('"""Writes to /tmp/out.txt."""\nx = 1\n')
        self.assertEqual(r["verdict"], "no_temp_sites")

    def test_predictable_fstring_concat_join(self):
        r = scan("def f(n):\n    return f'/tmp/{n}.txt'\n")
        self.assertEqual(r["counts"]["predictable_temp_name"], 1)
        self.assertEqual(r["counts"]["hardcoded_tmp_path"], 0)
        r = scan("def f(n):\n    return '/tmp/' + n\n")
        self.assertEqual(r["counts"]["predictable_temp_name"], 1)
        r = scan("import os\ndef f(n):\n    return os.path.join('/tmp', n)\n")
        self.assertEqual(r["counts"]["predictable_temp_name"], 1)

    def test_gettempdir_fixed_vs_dynamic(self):
        r = scan("import os, tempfile\np = os.path.join(tempfile.gettempdir(), 'fixed.txt')\n")
        self.assertEqual(r["counts"]["predictable_temp_name"], 1)
        r = scan("import os, tempfile\ndef f(n):\n    return os.path.join(tempfile.gettempdir(), n)\n")
        self.assertEqual(r["counts"]["predictable_temp_name"], 0)
        self.assertGreaterEqual(r["counts"]["unknown"], 1)

    def test_mkstemp_fd_fate(self):
        r = scan("import tempfile\nfd, p = tempfile.mkstemp()\nuse(p)\n")
        self.assertEqual(r["counts"]["mkstemp_fd_unclosed"], 1)
        r = scan("import os, tempfile\nfd, p = tempfile.mkstemp()\nos.close(fd)\n")
        self.assertEqual(r["verdict"], "clean")
        r = scan("import os, tempfile\nfd, p = tempfile.mkstemp()\nf = os.fdopen(fd, 'w')\n")
        self.assertEqual(r["verdict"], "clean")
        r = scan("import tempfile\ntempfile.mkstemp()\n")
        self.assertEqual(r["counts"]["mkstemp_fd_unclosed"], 1)

    def test_mkstemp_returned_and_stored(self):
        r = scan("import tempfile\ndef f():\n    fd, p = tempfile.mkstemp()\n    return fd, p\n")
        self.assertEqual(r["verdict"], "clean")
        r = scan("import tempfile\ndef f(box):\n    fd, p = tempfile.mkstemp()\n    box.append(fd)\n")
        self.assertEqual(r["counts"]["mkstemp_fd_unclosed"], 0)
        self.assertGreaterEqual(r["counts"]["unknown"], 1)

    def test_named_temp_leak(self):
        r = scan("import tempfile\nf = tempfile.NamedTemporaryFile(delete=False)\nuse(f.name)\n")
        self.assertEqual(r["counts"]["named_temp_leak"], 1)
        r = scan("import os, tempfile\nf = tempfile.NamedTemporaryFile(delete=False)\nos.unlink(f.name)\n")
        self.assertEqual(r["verdict"], "clean")

    def test_named_temp_default_and_with_safe(self):
        r = scan("import tempfile\nwith tempfile.NamedTemporaryFile() as f:\n    use(f)\n")
        self.assertEqual(r["verdict"], "clean")
        r = scan("import tempfile\nf = tempfile.NamedTemporaryFile()\n")
        self.assertEqual(r["verdict"], "clean")

    def test_named_temp_returned_handed_off(self):
        r = scan("import tempfile\ndef f():\n    t = tempfile.NamedTemporaryFile(delete=False)\n    return t\n")
        self.assertEqual(r["verdict"], "clean")

    def test_nested_scope_no_double_count(self):
        src = ("import tempfile\ndef outer():\n    def inner():\n"
               "        return tempfile.mktemp()\n    return inner\n")
        r = scan(src)
        self.assertEqual(r["counts"]["mktemp_call"], 1)
        self.assertEqual(r["findings"][0]["qualname"], "outer.inner")

    def test_identity_stable_across_line_moves(self):
        a = scan("import tempfile\np = tempfile.mktemp()\n")
        b = scan("\n\n\nimport tempfile\np = tempfile.mktemp()\n")
        self.assertEqual(a["findings"][0]["identity"],
                         b["findings"][0]["identity"])

    def test_test_exemption_opt_in(self):
        src = "import tempfile\np = tempfile.mktemp()\n"
        r = scan(src, path="tests/test_x.py")
        self.assertEqual(r["counts"]["mktemp_call"], 1)
        r = scan(src, path="tests/test_x.py", exempt_tests=True)
        self.assertEqual(r["counts"]["exempt"], 1)
        self.assertEqual(r["verdict"], "unknown")

    def test_garbage_empty_parse_no_sites(self):
        self.assertEqual(scan_temp_paths("nope")["verdict"], "bad_input")
        self.assertEqual(scan_temp_paths({})["verdict"], "no_sources")
        self.assertEqual(scan("def broken(:\n")["verdict"], "unknown")
        self.assertEqual(scan("x = 1\n")["verdict"], "no_temp_sites")

    def test_exclusions_counted_unused_named(self):
        src = "import tempfile\np = tempfile.mktemp()\n"
        ident = scan(src)["findings"][0]["identity"]
        r = scan(src, exclusions=[ident, "bogus:identity"])
        self.assertEqual(r["counts"]["excluded"], 1)
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["unused_exclusions"], ["bogus:identity"])

    def test_ratchet_falling_total_new_identity_regression(self):
        src1 = "import tempfile\na = tempfile.mktemp()\nb = tempfile.mktemp(suffix='.x')\n"
        base = [f["identity"] for f in scan(src1)["findings"]]
        self.assertEqual(len(base), 2)
        src2 = "p = open('/tmp/new.txt')\n"
        r = ratchet_verdict(scan(src2), {"identities": base, "total": 2})
        self.assertEqual(r["verdict"], "regression")
        self.assertEqual(len(r["new"]), 1)

    def test_ratchet_pass_tighten_unknown(self):
        src = "import tempfile\np = tempfile.mktemp()\n"
        s = scan(src)
        base = [f["identity"] for f in s["findings"]]
        self.assertEqual(ratchet_verdict(s, base)["verdict"], "pass")
        clean = scan("import tempfile\np = tempfile.mkdtemp()\n")
        r = ratchet_verdict(clean, base)
        self.assertEqual(r["verdict"], "tighten")
        self.assertEqual(r["stale"], base)
        self.assertEqual(ratchet_verdict(scan("x = 1\n"), [])["verdict"],
                         "unknown")
        self.assertEqual(ratchet_verdict(s, "nope")["verdict"], "bad_input")

    def test_denominator_counts_safe_and_unknown(self):
        src = ("import tempfile\na = tempfile.mkdtemp()\n"
               "b = tempfile.mktemp()\ndef f(t):\n    return t.mkstemp()\n")
        r = scan(src)
        self.assertEqual(r["denominator"], 3)


if __name__ == "__main__":
    unittest.main()
