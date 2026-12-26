import unittest

from nomorals.agents.symlink_follow import ratchet, scan


def one(src, **kw):
    return scan({"m.py": src}, **kw)


def kinds(result):
    return sorted(f["kind"] for f in result["findings"])


class TestExplicit(unittest.TestCase):
    def test_seed_red_green(self):
        red = one("import shutil\n"
                  "shutil.copy(a, b, follow_symlinks=True)\n")
        self.assertEqual(kinds(red),
                         ["explicit_follow_symlinks"])
        self.assertEqual(red["findings"][0]["detail"],
                         "shutil.copy:follow_symlinks")
        green = one("import shutil\n"
                    "shutil.copy(a, b, follow_symlinks=False)\n")
        self.assertEqual(green["status"], "clean")
        self.assertEqual(green["counts"]["safe"], 1)

    def test_os_metadata_explicit_only(self):
        red = one("import os\n"
                  "os.chmod(p, 0o600, follow_symlinks=True)\n")
        self.assertEqual(kinds(red),
                         ["explicit_follow_symlinks"])
        # Implicit metadata following is a named residual.
        self.assertEqual(one("import os\nos.chmod(p, 0o600)\n")
                         ["status"], "no_sites")
        safe = one("import os\n"
                   "os.stat(p, follow_symlinks=False)\n")
        self.assertEqual(safe["status"], "clean")

    def test_truthy_falsy_literals_and_constant(self):
        red = one("import os\nF = True\n"
                  "os.chown(p, 1, 1, follow_symlinks=F)\n"
                  "os.access(p, 0, follow_symlinks=1)\n")
        self.assertEqual(len(red["findings"]), 2)
        safe = one("import os\n"
                   "os.utime(p, follow_symlinks=None)\n")
        self.assertEqual(safe["status"], "clean")

    def test_dynamic_follow_skipped_not_safe(self):
        r = one("import shutil\n"
                "shutil.copy(a, b, follow_symlinks=flag)\n")
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["counts"]["dynamic_skipped"], 1)
        self.assertEqual(r["status"], "unknown")

    def test_walk_and_glob(self):
        red = one("import os, glob\n"
                  "list(os.walk(d, followlinks=True))\n"
                  "glob.glob(pat, follow_symlinks=True)\n")
        self.assertEqual(kinds(red),
                         ["explicit_follow_symlinks"] * 2)
        safe = one("import os\nlist(os.walk(d))\n"
                   "list(os.walk(d, followlinks=False))\n")
        self.assertEqual(safe["status"], "clean")
        self.assertEqual(safe["counts"]["safe"], 2)
        positional = one("import os\n"
                         "list(os.walk(d, True, None, True))\n")
        self.assertEqual(kinds(positional),
                         ["explicit_follow_symlinks"])

    def test_path_glob_recurse(self):
        red = one("from pathlib import Path\n"
                  "list(Path(d).glob(pat, "
                  "recurse_symlinks=True))\n")
        self.assertEqual(kinds(red),
                         ["explicit_follow_symlinks"])
        safe = one("from pathlib import Path\n"
                   "p = Path(d)\n"
                   "list(p.rglob(pat, recurse_symlinks=False))\n")
        self.assertEqual(safe["status"], "clean")
        unknown = one("list(thing.glob(pat, "
                      "recurse_symlinks=True))\n")
        self.assertEqual(unknown["counts"]["unknown"], 1)
        self.assertEqual(unknown["status"], "unknown")

    def test_from_import_alias(self):
        red = one("from shutil import copy as cp\n"
                  "cp(a, b, follow_symlinks=True)\n")
        self.assertEqual(kinds(red),
                         ["explicit_follow_symlinks"])


class TestCopyDefault(unittest.TestCase):
    def test_copy_family_default(self):
        r = one("import shutil\nshutil.copy(a, b)\n"
                "shutil.copyfile(a, b)\n"
                "shutil.copystat(a, b)\n")
        self.assertEqual(kinds(r),
                         ["copy_follows_symlink"] * 3)
        self.assertEqual(r["findings"][0]["detail"]
                         .endswith(":default"), True)

    def test_copytree(self):
        self.assertEqual(kinds(one(
            "import shutil\nshutil.copytree(a, b)\n")),
            ["copy_follows_symlink"])
        self.assertEqual(kinds(one(
            "import shutil\n"
            "shutil.copytree(a, b, symlinks=False)\n")),
            ["copy_follows_symlink"])
        safe = one("import shutil\n"
                   "shutil.copytree(a, b, symlinks=True)\n")
        self.assertEqual(safe["status"], "clean")
        positional = one("import shutil\n"
                         "shutil.copytree(a, b, True)\n")
        self.assertEqual(positional["status"], "clean")
        dynamic = one("import shutil\n"
                      "shutil.copytree(a, b, symlinks=flag)\n")
        self.assertEqual(dynamic["status"], "unknown")


class TestWriteOpen(unittest.TestCase):
    def test_seed_red_green(self):
        red = one("import os\n"
                  "fd = os.open(p, os.O_WRONLY | os.O_CREAT)\n")
        self.assertEqual(kinds(red),
                         ["write_open_without_nofollow"])
        self.assertEqual(red["findings"][0]["detail"],
                         "os.open:O_WRONLY+O_CREAT")
        green = one("import os\n"
                    "fd = os.open(p, os.O_WRONLY | os.O_CREAT | "
                    "os.O_NOFOLLOW)\n")
        self.assertEqual(green["status"], "clean")

    def test_safe_shapes(self):
        safe = one("import os\n"
                   "a = os.open(p, os.O_RDONLY)\n"
                   "b = os.open(p, os.O_CREAT | os.O_EXCL | "
                   "os.O_WRONLY)\n")
        self.assertEqual(safe["status"], "clean")
        self.assertEqual(safe["counts"]["safe"], 2)

    def test_trunc_append_and_flag_constant(self):
        red = one("import os\nFLAGS = os.O_RDWR | os.O_TRUNC\n"
                  "fd = os.open(p, FLAGS)\n"
                  "fd2 = os.open(q, os.O_APPEND)\n")
        self.assertEqual(kinds(red),
                         ["write_open_without_nofollow"] * 2)

    def test_dynamic_and_literal_flags_skipped(self):
        r = one("import os\nfd = os.open(p, flags)\n"
                "fd2 = os.open(p, 0o777)\n")
        self.assertEqual(r["counts"]["dynamic_skipped"], 2)
        self.assertEqual(r["status"], "unknown")

    def test_from_import_flags(self):
        red = one("from os import open as os_open, O_WRONLY\n"
                  "fd = os_open(p, O_WRONLY)\n")
        self.assertEqual(kinds(red),
                         ["write_open_without_nofollow"])


class TestGuardToctou(unittest.TestCase):
    def test_seed_red_green(self):
        red = one("import os\n"
                  "if not os.path.islink(p):\n"
                  "    data = open(p).read()\n")
        self.assertEqual(kinds(red), ["symlink_guard_toctou"])
        self.assertEqual(red["findings"][0]["detail"], "open")
        self.assertEqual(red["counts"]["safe"], 0)
        green = one("import os\n"
                    "if not os.path.islink(p):\n"
                    "    fd = os.open(p, os.O_RDONLY | "
                    "os.O_NOFOLLOW)\n")
        self.assertEqual(green["status"], "clean")

    def test_is_symlink_method_and_write(self):
        red = one("if p.is_symlink():\n"
                  "    raise SystemExit\n"
                  "p.write_text(data)\n")
        self.assertEqual(kinds(red), ["symlink_guard_toctou"])
        self.assertEqual(red["findings"][0]["detail"],
                         "path.write_text")

    def test_sequential_after_if_and_assert(self):
        red = one("import os\n"
                  "if os.path.islink(p):\n"
                  "    log(p)\n"
                  "open(p)\n"
                  "assert not os.path.islink(q)\n"
                  "open(q)\n")
        self.assertEqual(kinds(red),
                         ["symlink_guard_toctou"] * 2)

    def test_guard_no_open_safe_and_other_path(self):
        safe = one("import os\n"
                   "if os.path.islink(p):\n"
                   "    log(p)\n"
                   "open(other)\n")
        self.assertEqual(safe["status"], "clean")
        self.assertEqual(safe["counts"]["safe"], 1)

    def test_reassignment_invalidates_guard(self):
        safe = one("import os\n"
                   "if os.path.islink(p):\n"
                   "    log(p)\n"
                   "p = other_path\n"
                   "open(p)\n")
        self.assertEqual(safe["findings"], [])
        self.assertEqual(safe["status"], "clean")

    def test_short_circuit_and_ternary(self):
        red = one("import os\n"
                  "x = not os.path.islink(p) and open(p)\n"
                  "y = open(q) if not os.path.islink(q) "
                  "else None\n")
        self.assertEqual(kinds(red),
                         ["symlink_guard_toctou"] * 2)

    def test_comprehension_guard(self):
        red = one("import os\n"
                  "xs = [open(p) for _ in items "
                  "if not os.path.islink(p)]\n")
        self.assertEqual(kinds(red), ["symlink_guard_toctou"])

    def test_branch_and_sequential_single_safe_decrement(self):
        red = one("import os\n"
                  "if not os.path.islink(p):\n"
                  "    open(p)\n"
                  "open(p)\n")
        self.assertEqual(kinds(red),
                         ["symlink_guard_toctou"] * 2)
        self.assertEqual(red["counts"]["safe"], 0)

    def test_unprovable_guard_path_unknown(self):
        r = one("import os\n"
                "if os.path.islink(make_path()):\n"
                "    log(1)\n")
        self.assertEqual(r["counts"]["unknown"], 1)
        self.assertEqual(r["status"], "unknown")


class TestInvalidAndUnknown(unittest.TestCase):
    def test_invalid_follow_keyword(self):
        r = one("import os, shutil\n"
                "open(p, follow_symlinks=True)\n"
                "os.listdir(d, follow_symlinks=True)\n"
                "shutil.rmtree(d, follow_symlinks=False)\n"
                "os.walk(d, follow_symlinks=True)\n"
                "shutil.copytree(a, b, follow_symlinks=True)\n")
        self.assertEqual(kinds(r),
                         ["invalid_call_shape"] * 5)

    def test_positional_keyword_only(self):
        r = one("import shutil\nshutil.copy(a, b, True)\n")
        self.assertEqual(kinds(r), ["invalid_call_shape"])

    def test_unrecognised_follow_keyword_unknown(self):
        r = one("thing.copy(a, b, follow_symlinks=True)\n")
        self.assertEqual(r["counts"]["unknown"], 1)
        self.assertEqual(r["status"], "unknown")

    def test_splat_unknown(self):
        r = one("import shutil\nshutil.copy(a, b, **kw)\n")
        self.assertEqual(r["counts"]["unknown"], 1)
        self.assertEqual(r["findings"], [])

    def test_shadowed_and_rebound_unknown(self):
        r = one("import shutil\nshutil = other\n"
                "shutil.copy(a, b)\n")
        self.assertEqual(r["counts"]["unknown"], 1)
        r2 = one("from shutil import copy\ncopy = other\n"
                 "copy(a, b)\n")
        self.assertEqual(r2["counts"]["unknown"], 1)

    def test_parse_error_unknown(self):
        r = one("def broken(:\n")
        self.assertEqual(r["counts"]["unknown"], 1)
        self.assertEqual(r["status"], "unknown")


class TestVerdictAndRatchet(unittest.TestCase):
    def test_no_sites_never_clean(self):
        r = one("x = 1\n")
        self.assertEqual(r["status"], "no_sites")
        self.assertEqual(ratchet(r, [])["status"], "unknown")

    def test_garbage_and_empty(self):
        self.assertEqual(scan("nope")["status"], "bad_input")
        self.assertEqual(scan({})["status"], "no_sources")
        self.assertEqual(scan({"m.py": 3})["status"],
                         "bad_input")
        self.assertEqual(one("x = 1\n", exclusions="abc")
                         ["status"], "bad_input")

    def test_denominator_counts(self):
        r = one("import os, shutil\n"
                "shutil.copy(a, b, follow_symlinks=False)\n"
                "shutil.copy(a, b)\n"
                "fd = os.open(p, flags)\n"
                "thing.copy(a, b, follow_symlinks=True)\n")
        self.assertEqual(r["counts"]["sites"], 4)
        self.assertEqual(r["counts"]["safe"], 1)
        self.assertEqual(r["counts"]["dynamic_skipped"], 1)
        self.assertEqual(r["counts"]["unknown"], 1)
        self.assertEqual(r["status"], "findings")

    def test_identity_line_move_and_duplicates(self):
        a = one("import shutil\nshutil.copy(a, b)\n")
        b = one("\n\nimport shutil\nshutil.copy(a, b)\n")
        self.assertEqual(a["findings"][0]["identity"],
                         b["findings"][0]["identity"])
        dup = one("import shutil\nshutil.copy(a, b)\n"
                  "shutil.copy(a, b)\n")
        ids = [f["identity"] for f in dup["findings"]]
        self.assertEqual(len(set(ids)), 2)

    def test_no_raw_path_in_detail(self):
        r = one("import shutil\n"
                "shutil.copy('/secret/path', b)\n")
        self.assertNotIn("secret", r["findings"][0]["detail"])

    def test_qualname(self):
        r = one("import shutil\nclass C:\n"
                "    def m(self):\n"
                "        shutil.copy(a, b)\n")
        self.assertEqual(r["findings"][0]["qualname"], "C.m")

    def test_exempt_tests_and_exclusions(self):
        src = {"tests/test_x.py":
               "import shutil\nshutil.copy(a, b)\n",
               "m.py": "import shutil\nshutil.copy(a, b)\n"}
        r = scan(src, exempt_tests=True)
        self.assertEqual(len(r["findings"]), 1)
        self.assertEqual(r["counts"]["exempt_tests"], 1)
        ident = r["findings"][0]["identity"]
        r2 = scan(src, exempt_tests=True,
                  exclusions=[ident, "unused-id"])
        self.assertEqual(r2["findings"], [])
        self.assertEqual(r2["counts"]["excluded"], 1)
        self.assertEqual(r2["unused_exclusions"],
                         ["unused-id"])

    def test_ratchet_ok_regression_falling_total(self):
        base = one("import shutil\nshutil.copy(a, b)\n"
                   "shutil.copyfile(a, b)\n")
        baseline = [f["identity"] for f in base["findings"]]
        self.assertEqual(ratchet(base, baseline)["status"],
                         "ok")
        # Total falls 2 -> 1 but the survivor is new.
        moved = one("import shutil\nshutil.copymode(a, b)\n")
        result = ratchet(moved, baseline)
        self.assertEqual(result["status"], "regression")
        self.assertEqual(len(result["new"]), 1)
        self.assertEqual(len(result["stale"]), 2)

    def test_ratchet_unknown_and_bad_input(self):
        unknown = one("thing.copy(a, b, follow_symlinks=True)\n")
        self.assertEqual(ratchet(unknown, [])["status"],
                         "unknown")
        self.assertEqual(ratchet("nope", [])["status"],
                         "bad_input")
        self.assertEqual(ratchet(unknown, "abc")["status"],
                         "bad_input")


if __name__ == "__main__":
    unittest.main()


class TestExtraShapes(unittest.TestCase):
    def test_attribute_path_and_from_import_guard(self):
        red = one("from os.path import islink\n"
                  "if not islink(self.p):\n"
                  "    open(self.p)\n")
        self.assertEqual(kinds(red), ["symlink_guard_toctou"])

    def test_os_open_arity_invalid(self):
        r = one("import os\nfd = os.open(p)\n")
        self.assertEqual(kinds(r), ["invalid_call_shape"])

    def test_mixed_dynamic_with_safe_is_clean_pin(self):
        # House pin: dynamic beside a judged safe site does
        # not block clean, but is counted, never safe itself.
        r = one("import os, shutil\n"
                "shutil.copy(a, b, follow_symlinks=False)\n"
                "fd = os.open(p, flags)\n")
        self.assertEqual(r["counts"]["dynamic_skipped"], 1)
        self.assertEqual(r["counts"]["safe"], 1)
        self.assertEqual(r["status"], "clean")
