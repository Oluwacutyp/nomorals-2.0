import unittest

from nomorals.agents.permissive_mode import KINDS, ratchet, scan


def one(src, **kw):
    return scan({"pkg/mod.py": src}, **kw)


class PermissiveModeTests(unittest.TestCase):
    def kinds(self, result):
        return sorted(f["kind"] for f in result["findings"])

    def test_seed_red_chmod_world_writable(self):
        r = one("import os\nos.chmod('f', 0o777)\n")
        self.assertEqual(r["status"], "findings")
        self.assertEqual(self.kinds(r), ["chmod_world_writable"])

    def test_seed_green_chmod_owner_only(self):
        r = one("import os\nos.chmod('f', 0o600)\n")
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["safe"], 1)

    def test_chmod_666_and_757_flagged_644_755_safe(self):
        r = one("import os\n"
                "os.chmod('a', 0o666)\nos.chmod('b', 0o757)\n"
                "os.chmod('c', 0o644)\nos.chmod('d', 0o755)\n")
        self.assertEqual(self.kinds(r), ["chmod_world_writable"] * 2)
        self.assertEqual(r["counts"]["safe"], 2)
        self.assertEqual(r["counts"]["sites"], 4)

    def test_group_writable_counted_safe_separately(self):
        r = one("import os\nos.chmod('f', 0o664)\n")
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["group_writable"], 1)

    def test_setuid_setgid_flagged(self):
        r = one("import os\nos.chmod('a', 0o4755)\n"
                "os.chmod('b', 0o2755)\n")
        self.assertEqual(self.kinds(r), ["chmod_setuid_setgid"] * 2)

    def test_stat_constants_evaluated(self):
        r = one("import os, stat\n"
                "os.chmod('a', stat.S_IRWXU | stat.S_IWOTH)\n"
                "os.chmod('b', stat.S_IRUSR | stat.S_IWUSR)\n")
        self.assertEqual(self.kinds(r), ["chmod_world_writable"])
        self.assertEqual(r["counts"]["safe"], 1)

    def test_from_imports(self):
        r = one("from os import chmod, umask\n"
                "from stat import S_IWOTH, S_IRWXU\n"
                "chmod('a', S_IRWXU | S_IWOTH)\numask(0)\n")
        self.assertEqual(self.kinds(r), ["chmod_world_writable",
                                         "umask_leaves_world_write"])

    def test_masked_expression_safe(self):
        r = one("import os\nos.chmod('f', 0o777 & ~0o022)\n")
        self.assertEqual(r["status"], "clean")

    def test_umask_zero_and_partial_flagged_masking_safe(self):
        r = one("import os\nos.umask(0)\nos.umask(0o020)\n"
                "os.umask(0o022)\nos.umask(0o077)\n")
        self.assertEqual(self.kinds(r),
                         ["umask_leaves_world_write"] * 2)
        self.assertEqual(r["counts"]["safe"], 2)

    def test_open_mode(self):
        r = one("import os\n"
                "os.open('a', os.O_CREAT, 0o666)\n"
                "os.open('b', os.O_CREAT, 0o600)\n"
                "os.open('c', os.O_CREAT)\n")
        self.assertEqual(self.kinds(r), ["open_world_writable_mode"])
        self.assertEqual(r["counts"]["default_mode"], 1)
        self.assertEqual(r["counts"]["sites"], 3)

    def test_mkdir_and_makedirs_modes(self):
        r = one("import os\nos.mkdir('a', 0o777)\n"
                "os.makedirs('b', mode=0o777)\n"
                "os.makedirs('c', mode=0o750)\nos.mkdir('d')\n")
        self.assertEqual(self.kinds(r),
                         ["mkdir_world_writable_mode"] * 2)
        self.assertEqual(r["counts"]["default_mode"], 1)

    def test_path_chmod_and_mkdir(self):
        r = one("from pathlib import Path\n"
                "Path('a').chmod(0o666)\nPath('b').chmod(0o640)\n"
                "Path('c').mkdir(mode=0o777)\nPath('d').mkdir()\n")
        self.assertEqual(self.kinds(r), ["chmod_world_writable",
                                         "mkdir_world_writable_mode"])
        self.assertEqual(r["counts"]["sites"], 4)

    def test_string_mode_flagged(self):
        r = one("import os\nos.chmod('f', '777')\n")
        self.assertEqual(self.kinds(r), ["mode_string_literal"])

    def test_nonliteral_mode_unknown_blocks_clean(self):
        r = one("import os\nmode = 0o777\nos.chmod('f', mode)\n"
                "os.chmod('g', compute())\nos.chmod('h', True)\n")
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["counts"]["unknown"], 3)
        self.assertEqual(r["findings"], [])

    def test_shadowed_os_unknown(self):
        r = one("def f(os):\n    os.chmod('f', 0o777)\n")
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["counts"]["unknown"], 1)

    def test_unproven_os_unknown(self):
        r = one("os.chmod('f', 0o777)\n")
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["counts"]["sites"], 1)

    def test_unproven_receiver_chmod_unknown(self):
        r = one("thing.chmod(0o777)\n")
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["counts"]["unknown"], 1)

    def test_star_and_bad_arity_unknown(self):
        r = one("import os\nos.chmod('f', *rest)\nos.umask()\n"
                "os.chmod('g')\n")
        self.assertEqual(r["counts"]["unknown"], 3)
        self.assertEqual(r["status"], "unknown")

    def test_no_sites_never_clean(self):
        r = one("x = 1\n")
        self.assertEqual(r["status"], "no_sites")

    def test_garbage_empty_parse(self):
        self.assertEqual(scan("nope")["status"], "bad_input")
        self.assertEqual(scan({})["status"], "no_sources")
        self.assertEqual(one("def broken(:\n")["status"], "unknown")

    def test_identity_stable_across_line_moves(self):
        a = one("import os\nos.chmod('f', 0o777)\n")
        b = one("import os\n\n\n\nos.chmod('f', 0o777)\n")
        self.assertEqual(a["findings"][0]["identity"],
                         b["findings"][0]["identity"])
        self.assertNotEqual(a["findings"][0]["line"],
                            b["findings"][0]["line"])

    def test_duplicate_sites_distinct_identities(self):
        r = one("import os\nos.chmod('f', 0o777)\n"
                "os.chmod('f', 0o777)\n")
        ids = [f["identity"] for f in r["findings"]]
        self.assertEqual(len(set(ids)), 2)

    def test_exempt_tests_opt_in_counted(self):
        srcs = {"tests/test_x.py": "import os\nos.chmod('f', 0o777)\n",
                "pkg/mod.py": "import os\nos.chmod('f', 0o600)\n"}
        r = scan(srcs, exempt_tests=True)
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["exempt_tests"], 1)
        r2 = scan(srcs)
        self.assertEqual(r2["status"], "findings")

    def test_exclusions_counted_unused_named(self):
        src = "import os\nos.chmod('f', 0o777)\n"
        ident = one(src)["findings"][0]["identity"]
        r = one(src, exclusions=[ident, "pkg/mod.py:<module>:nope:0"])
        self.assertEqual(r["counts"]["excluded"], 1)
        self.assertEqual(r["unused_exclusions"],
                         ["pkg/mod.py:<module>:nope:0"])
        self.assertEqual(r["status"], "clean")

    def test_ratchet_tighten_only_falling_total_regression(self):
        base = one("import os\nos.chmod('a', 0o777)\n"
                   "os.chmod('b', 0o666)\n")
        baseline = [f["identity"] for f in base["findings"]]
        self.assertEqual(ratchet(base, baseline)["status"], "ok")
        moved = one("import os\nos.chmod('c', 0o777)\n")
        r = ratchet(moved, baseline)
        self.assertEqual(r["status"], "regression")
        self.assertEqual(len(r["new"]), 1)
        self.assertEqual(len(r["stale"]), 2)

    def test_ratchet_unknown_cannot_pass_bad_baseline(self):
        r = one("import os\nos.chmod('f', mode)\n")
        self.assertEqual(ratchet(r, [])["status"], "unknown")
        ok = one("import os\nos.chmod('f', 0o600)\n")
        self.assertEqual(ratchet(ok, "nope")["status"], "bad_input")
        self.assertEqual(ratchet(ok, [])["status"], "ok")

    def test_kinds_denominator(self):
        r = one("import os\nos.chmod('a', 0o777)\nos.umask(0)\n"
                "os.chmod('b', 0o600)\n")
        self.assertEqual(r["by_kind"], {"chmod_world_writable": 1,
                                        "umask_leaves_world_write": 1})
        self.assertEqual(r["counts"]["sites"], 3)
        self.assertTrue(set(r["by_kind"]) <= set(KINDS))


if __name__ == "__main__":
    unittest.main()
