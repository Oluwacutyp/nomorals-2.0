import unittest
from nomorals.agents.path_join_absolute import scan, ratchet

def one(src, **kw):
    return scan({"m.py": src}, **kw)
def kinds(src, **kw):
    return [f["kind"] for f in one(src, **kw)["findings"]]

class PathJoinAbsolute(unittest.TestCase):
    def test_seed_red(self):
        src = "import os\nx = os.path.join(base, '/etc/passwd')\n"
        r = one(src)
        self.assertEqual(r["status"], "findings")
        self.assertEqual(kinds(src),
                         ["absolute_component_discards_prefix"])
    def test_seed_green_relative(self):
        src = "import os\nx = os.path.join(base, 'etc/passwd')\n"
        r = one(src)
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["safe"], 1)
    def test_absolute_first_safe(self):
        src = "import os\nx = os.path.join('/srv', 'data')\n"
        self.assertEqual(one(src)["status"], "clean")
    def test_third_component(self):
        src = "import os\nx = os.path.join(base, 'sub', '/etc')\n"
        f = one(src)["findings"]
        self.assertEqual(len(f), 1)
        self.assertIn("component 3", f[0]["detail"])
    def test_from_import_join(self):
        src = "from os.path import join\nx = join(base, '/etc')\n"
        self.assertEqual(kinds(src),
                         ["absolute_component_discards_prefix"])
    def test_from_import_alias(self):
        src = "from posixpath import join as pj\nx = pj(base, '/etc')\n"
        self.assertEqual(kinds(src),
                         ["absolute_component_discards_prefix"])
    def test_import_os_path(self):
        src = "import os.path\nx = os.path.join(base, '/etc')\n"
        self.assertEqual(kinds(src),
                         ["absolute_component_discards_prefix"])
    def test_import_os_path_alias(self):
        src = "import os.path as osp\nx = osp.join(base, '/etc')\n"
        self.assertEqual(kinds(src),
                         ["absolute_component_discards_prefix"])
    def test_from_os_import_path(self):
        src = "from os import path\nx = path.join(base, '/etc')\n"
        self.assertEqual(kinds(src),
                         ["absolute_component_discards_prefix"])
    def test_bytes_absolute(self):
        src = "import os\nx = os.path.join(base, b'/etc')\n"
        self.assertEqual(kinds(src),
                         ["absolute_component_discards_prefix"])
    def test_concat_literal(self):
        src = "import os\nx = os.path.join(base, '/' + 'etc')\n"
        self.assertEqual(kinds(src),
                         ["absolute_component_discards_prefix"])
    def test_path_constructor(self):
        src = "from pathlib import Path\nx = Path(base, '/etc')\n"
        self.assertEqual(kinds(src),
                         ["absolute_component_discards_prefix"])
    def test_path_constructor_relative_safe(self):
        src = "from pathlib import Path\nx = Path(base, 'etc')\n"
        self.assertEqual(one(src)["status"], "clean")
    def test_path_literal_component(self):
        src = "from pathlib import Path\nx = Path(base, Path('/etc'))\n"
        self.assertIn("absolute_component_discards_prefix", kinds(src))
    def test_division(self):
        src = "from pathlib import Path\nx = Path(base) / '/etc'\n"
        self.assertEqual(kinds(src),
                         ["absolute_component_discards_prefix"])
    def test_division_chain(self):
        src = "from pathlib import Path\nx = Path(base) / 'sub' / '/etc'\n"
        self.assertEqual(kinds(src),
                         ["absolute_component_discards_prefix"])
    def test_division_relative_safe(self):
        src = "from pathlib import Path\nx = Path(base) / 'etc'\n"
        self.assertEqual(one(src)["status"], "clean")
    def test_division_unproven_left_not_site(self):
        r = one("x = thing / '/etc'\n")
        self.assertEqual(r["status"], "no_sites")
    def test_joinpath(self):
        src = "x = base_path.joinpath('/etc')\n"
        self.assertEqual(kinds(src),
                         ["absolute_component_discards_prefix"])
    def test_joinpath_relative_safe(self):
        self.assertEqual(one("x = p.joinpath('etc')\n")["status"],
                         "clean")
    def test_windows_drive_ntpath(self):
        src = "import ntpath\nx = ntpath.join(base, 'C:\\\\data')\n"
        self.assertEqual(kinds(src), ["windows_drive_component"])
    def test_drive_relative(self):
        src = "import ntpath\nx = ntpath.join(base, 'C:data')\n"
        self.assertEqual(kinds(src), ["windows_drive_component"])
    def test_unc(self):
        src = "import ntpath\nx = ntpath.join(base, '\\\\\\\\srv\\\\share')\n"
        self.assertEqual(kinds(src), ["unc_component"])
    def test_drive_in_posix_safe(self):
        src = "import posixpath\nx = posixpath.join(base, 'C:/data')\n"
        self.assertEqual(one(src)["status"], "clean")
    def test_drive_in_host_flagged(self):
        src = "import os\nx = os.path.join(base, 'C:/data')\n"
        self.assertEqual(kinds(src), ["windows_drive_component"])
    def test_backslash_absolute_host(self):
        src = "import os\nx = os.path.join(base, '\\\\etc')\n"
        self.assertEqual(kinds(src),
                         ["absolute_component_discards_prefix"])
    def test_pure_windows_path(self):
        src = "from pathlib import PureWindowsPath\n" \
              "x = PureWindowsPath(base, 'D:/data')\n"
        self.assertEqual(kinds(src), ["windows_drive_component"])
    def test_pure_posix_path_drive_safe(self):
        src = "from pathlib import PurePosixPath\n" \
              "x = PurePosixPath(base, 'D:/data')\n"
        self.assertEqual(one(src)["status"], "clean")
    def test_dynamic_skipped_not_clean_claim(self):
        src = "import os\nx = os.path.join(base, name)\n"
        r = one(src)
        self.assertEqual(r["status"], "no_sites")
        self.assertEqual(r["counts"]["dynamic_skipped"], 1)
    def test_dynamic_plus_literal_absolute(self):
        src = "import os\nx = os.path.join(base, name, '/etc')\n"
        self.assertEqual(kinds(src),
                         ["absolute_component_discards_prefix"])
    def test_splat_unknown(self):
        src = "import os\nx = os.path.join(base, *parts)\n"
        r = one(src)
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["counts"]["unknown"], 1)
    def test_splat_then_absolute_still_red(self):
        src = "import os\nx = os.path.join(base, *parts, '/etc')\n"
        self.assertEqual(kinds(src),
                         ["absolute_component_discards_prefix"])
    def test_invalid_zero(self):
        src = "import os\nx = os.path.join()\n"
        self.assertEqual(kinds(src), ["invalid_join_call"])
    def test_invalid_keyword(self):
        src = "import os\nx = os.path.join(base, other='x')\n"
        self.assertEqual(kinds(src), ["invalid_join_call"])
    def test_single_arg_safe(self):
        src = "import os\nx = os.path.join(base)\n"
        self.assertEqual(one(src)["status"], "clean")
    def test_shadowed_os_unknown(self):
        src = "import os\ndef f(os):\n    return os.path.join(b, '/e')\n"
        self.assertEqual(one(src)["status"], "unknown")
    def test_shadowed_join_unknown(self):
        src = "from os.path import join\ndef f(join):\n" \
              "    return join(b, '/e')\n"
        self.assertEqual(one(src)["status"], "unknown")
    def test_shadowed_path_unknown(self):
        src = "from pathlib import Path\ndef Path(a, b):\n    pass\n" \
              "x = Path(base, '/etc')\n"
        self.assertEqual(one(src)["status"], "unknown")
    def test_bare_join_unimported_not_site(self):
        self.assertEqual(one("x = join(base, '/etc')\n")["status"],
                         "no_sites")
    def test_joinpath_literal_receiver_unknown(self):
        self.assertEqual(one("x = 'a'.joinpath('/etc')\n")["status"],
                         "unknown")
    def test_parse_error_unknown(self):
        self.assertEqual(one("def broken(:\n")["status"], "unknown")
    def test_no_sites_never_clean(self):
        self.assertEqual(one("x = 1\n")["status"], "no_sites")
    def test_garbage_and_empty(self):
        self.assertEqual(scan("nope")["status"], "bad_input")
        self.assertEqual(scan({})["status"], "no_sources")
        self.assertEqual(scan({"m.py": 3})["status"], "bad_input")
    def test_identity_stable_across_line_moves(self):
        a = one("import os\nx = os.path.join(b, '/etc')\n")
        b = one("\n\n\nimport os\nx = os.path.join(b, '/etc')\n")
        self.assertEqual(a["findings"][0]["identity"],
                         b["findings"][0]["identity"])
    def test_no_raw_literal_in_finding(self):
        src = "import os\nx = os.path.join(b, '/secret-place')\n"
        self.assertNotIn("secret-place", str(one(src)["findings"]))
    def test_duplicates_distinct(self):
        src = "import os\nx = os.path.join(b, '/e')\n" \
              "y = os.path.join(b, '/e')\n"
        ids = [f["identity"] for f in one(src)["findings"]]
        self.assertEqual(len(set(ids)), 2)
    def test_qualname(self):
        src = "import os\ndef f():\n    return os.path.join(b, '/e')\n"
        self.assertEqual(one(src)["findings"][0]["qualname"], "f")
    def test_exempt_tests(self):
        src = "import os\nx = os.path.join(b, '/etc')\n"
        r = scan({"tests/test_m.py": src}, exempt_tests=True)
        self.assertEqual(r["counts"]["exempt_tests"], 1)
        self.assertEqual(r["findings"], [])
    def test_exclusions(self):
        src = "import os\nx = os.path.join(b, '/etc')\n"
        ident = one(src)["findings"][0]["identity"]
        r = one(src, exclusions=[ident, "deadbeef00"])
        self.assertEqual(r["counts"]["excluded"], 1)
        self.assertEqual(r["unused_exclusions"], ["deadbeef00"])
    def test_ratchet_ok_and_stale(self):
        src = "import os\nx = os.path.join(b, '/etc')\n"
        r = one(src)
        ident = r["findings"][0]["identity"]
        self.assertEqual(ratchet(r, [ident])["status"], "ok")
        clean = one("import os\nx = os.path.join(b, 'etc')\n")
        out = ratchet(clean, [ident])
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["stale"], [ident])
    def test_ratchet_regression_falling_total(self):
        src = "import os\nx = os.path.join(b, '/e')\n" \
              "y = os.path.join(b, '/f')\n"
        base = [f["identity"] for f in one(src)["findings"]]
        smaller = one("import os\nz = os.path.join(b, '/g')\n"
                      "def g():\n    return os.path.join(b, '/e')\n")
        # new identities despite total not rising above baseline
        self.assertEqual(ratchet(smaller, base)["status"],
                         "regression")
    def test_ratchet_unknown_cannot_pass(self):
        r = one("import os\nx = os.path.join(b, *parts)\n")
        self.assertEqual(ratchet(r, [])["status"], "unknown")
    def test_ratchet_bad_baseline(self):
        r = one("import os\nx = os.path.join(b, 'etc')\n")
        self.assertEqual(ratchet(r, "nope")["status"], "bad_input")
    def test_denominator_counts(self):
        src = ("import os\n"
               "a = os.path.join(b, 'etc')\n"
               "c = os.path.join(b, name)\n"
               "d = os.path.join(b, '/etc')\n")
        r = one(src)
        self.assertEqual(r["counts"]["sites"], 2)
        self.assertEqual(r["counts"]["safe"], 1)
        self.assertEqual(r["counts"]["dynamic_skipped"], 1)
        self.assertEqual(r["by_kind"],
                         {"absolute_component_discards_prefix": 1})

if __name__ == "__main__":
    unittest.main()
