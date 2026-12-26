import unittest

from nomorals.agents.archive_extract import ratchet, scan

TAR = "import tarfile\ntf = tarfile.open('a.tar')\n"
ZIP = "import zipfile\nzf = zipfile.ZipFile('a.zip')\n"


def kinds(src, **kw):
    r = scan({"m.py": src}, **kw)
    return r, [f["kind"] for f in r["findings"]]


class ArchiveExtractTests(unittest.TestCase):
    def test_seed_red_extractall_no_filter(self):
        r, k = kinds(TAR + "tf.extractall('out')\n")
        self.assertEqual(k, ["tar_extractall_no_filter"])
        self.assertEqual(r["status"], "findings")

    def test_seed_green_filter_data(self):
        r, k = kinds(TAR + "tf.extractall('out', filter='data')\n")
        self.assertEqual(k, [])
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["filtered"], 1)

    def test_extract_no_filter_and_tar_filter_safe(self):
        _, k = kinds(TAR + "tf.extract(m, 'out')\n")
        self.assertEqual(k, ["tar_extract_no_filter"])
        r, k = kinds(TAR + "tf.extract(m, 'out', filter='tar')\n")
        self.assertEqual((k, r["status"]), ([], "clean"))

    def test_unsafe_filter_spelled_out(self):
        for filt in ("None", "'fully_trusted'"):
            _, k = kinds(TAR + f"tf.extractall('out', filter={filt})\n")
            self.assertEqual(k, ["tar_unsafe_filter"])

    def test_nonliteral_filter_unknown(self):
        r, k = kinds(TAR + "tf.extractall('out', filter=chosen)\n")
        self.assertEqual(k, [])
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["counts"]["unknown"], 1)

    def test_zip_sanitized_safe(self):
        r, k = kinds(ZIP + "zf.extractall('out')\nzf.extract('x', 'out')\n")
        self.assertEqual(k, [])
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["zip_sanitized"], 2)

    def test_unpack_tar_flagged_zip_safe(self):
        _, k = kinds("import shutil\nshutil.unpack_archive('a.tar.gz', 'out')\n")
        self.assertEqual(k, ["unpack_archive_unchecked"])
        _, k = kinds("from shutil import unpack_archive\n"
                     "unpack_archive(src, 'out', format='gztar')\n")
        self.assertEqual(k, ["unpack_archive_unchecked"])
        r, k = kinds("import shutil\nshutil.unpack_archive('a.zip', 'out')\n")
        self.assertEqual((k, r["counts"]["zip_sanitized"]), ([], 1))

    def test_unpack_unproven_format_unknown(self):
        r, k = kinds("import shutil\nshutil.unpack_archive(src, 'out')\n")
        self.assertEqual((k, r["status"]), ([], "unknown"))

    def test_member_join_flagged(self):
        src = ("import os\n" + TAR +
               "for m in tf.getmembers():\n"
               "    p = os.path.join('out', m.name)\n")
        _, k = kinds(src)
        self.assertEqual(k, ["member_name_path_join"])

    def test_member_div_and_namelist_flagged(self):
        src = ("from pathlib import Path\n" + ZIP +
               "for n in zf.namelist():\n"
               "    p = Path('out') / n\n")
        _, k = kinds(src)
        self.assertEqual(k, ["member_name_path_join"])
        src = ("import os\n" + ZIP +
               "for i in zf.infolist():\n"
               "    p = os.path.join('out', i.filename)\n")
        _, k = kinds(src)
        self.assertEqual(k, ["member_name_path_join"])

    def test_basename_reduced_safe(self):
        src = ("import os\nfrom pathlib import Path\n" + TAR +
               "for m in tf.getmembers():\n"
               "    p = os.path.join('out', Path(m.name).name)\n")
        r, k = kinds(src)
        self.assertEqual((k, r["status"]), ([], "clean"))

    def test_join_outside_member_loop_not_site(self):
        r, k = kinds("import os\np = os.path.join('out', m.name)\n")
        self.assertEqual((k, r["status"]), ([], "no_sites"))

    def test_with_and_annotation_and_chained_receivers(self):
        src = ("import tarfile\n"
               "with tarfile.open('a.tar') as tf:\n"
               "    tf.extractall('out')\n")
        _, k = kinds(src)
        self.assertEqual(k, ["tar_extractall_no_filter"])
        src = ("import tarfile\n"
               "def f(tf: tarfile.TarFile):\n"
               "    tf.extractall('out')\n")
        _, k = kinds(src)
        self.assertEqual(k, ["tar_extractall_no_filter"])
        _, k = kinds("import tarfile\ntarfile.open('a.tar').extractall('o')\n")
        self.assertEqual(k, ["tar_extractall_no_filter"])

    def test_from_import_ctor(self):
        _, k = kinds("from tarfile import open as tar_open\n"
                     "tf = tar_open('a.tar')\ntf.extractall('out')\n")
        self.assertEqual(k, ["tar_extractall_no_filter"])

    def test_unproven_extractall_unknown_extract_ignored(self):
        r, k = kinds("thing.extractall('out')\n")
        self.assertEqual((k, r["status"]), ([], "unknown"))
        r, k = kinds("thing.extract('x')\n")
        self.assertEqual((k, r["status"]), ([], "no_sites"))

    def test_rebound_receiver_unknown(self):
        r, k = kinds(TAR + "tf = make_thing()\ntf.extractall('out')\n")
        self.assertEqual((k, r["status"]), ([], "unknown"))

    def test_shadowed_module_unknown(self):
        src = ("import tarfile\n"
               "def f(tarfile):\n"
               "    tf = tarfile.open('a.tar')\n"
               "    tf.extractall('out')\n")
        r, k = kinds(src)
        self.assertEqual(k, [])
        self.assertEqual(r["status"], "unknown")

    def test_star_shape_unknown(self):
        r, k = kinds(TAR + "tf.extractall(*args)\n")
        self.assertEqual((k, r["status"]), ([], "unknown"))

    def test_identity_stable_across_line_moves(self):
        a = scan({"m.py": TAR + "tf.extractall('out')\n"})
        b = scan({"m.py": "\n\n\n" + TAR + "\ntf.extractall('out')\n"})
        self.assertEqual(a["findings"][0]["identity"],
                         b["findings"][0]["identity"])
        self.assertNotEqual(a["findings"][0]["line"],
                            b["findings"][0]["line"])

    def test_garbage_empty_parse_no_sites(self):
        self.assertEqual(scan("nope")["status"], "bad_input")
        self.assertEqual(scan({})["status"], "no_sources")
        self.assertEqual(scan({"m.py": "def broken(:\n"})["status"],
                         "unknown")
        self.assertEqual(scan({"m.py": "x = 1\n"})["status"], "no_sites")

    def test_exempt_tests_counted(self):
        src = TAR + "tf.extractall('out')\n"
        r = scan({"tests/test_x.py": src, "m.py": "x = 1\n"},
                 exempt_tests=True)
        self.assertEqual(r["counts"]["exempt_tests"], 1)
        self.assertEqual(r["findings"], [])

    def test_exclusions_counted_unused_named(self):
        src = TAR + "tf.extractall('out')\n"
        ident = scan({"m.py": src})["findings"][0]["identity"]
        r = scan({"m.py": src}, exclusions=[ident, "m.py:nope:x:0"])
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["counts"]["excluded"], 1)
        self.assertEqual(r["unused_exclusions"], ["m.py:nope:x:0"])

    def test_ratchet_tighten_only(self):
        src = TAR + "tf.extractall('out')\n"
        r = scan({"m.py": src})
        ident = r["findings"][0]["identity"]
        self.assertEqual(ratchet(r, [ident])["status"], "ok")
        self.assertEqual(ratchet(r, [])["status"], "regression")
        # falling total with a new site still regresses
        r2 = scan({"m.py": TAR + "tf.extract(m, 'out')\n"})
        out = ratchet(r2, [ident, "m.py:<module>:old:0"])
        self.assertEqual(out["status"], "regression")
        self.assertEqual(len(out["stale"]), 2)

    def test_ratchet_unknown_and_bad_baseline_cannot_pass(self):
        r = scan({"m.py": "thing.extractall('out')\n"})
        self.assertEqual(ratchet(r, [])["status"], "unknown")
        self.assertEqual(ratchet(scan({"m.py": "x=1\n"}), [])["status"],
                         "unknown")
        self.assertEqual(ratchet({}, [])["status"], "bad_input")
        self.assertEqual(ratchet(r, "nope")["status"], "bad_input")

    def test_denominator_counts(self):
        src = (TAR + ZIP + "tf.extractall('out')\n"
               "tf.extractall('out', filter='data')\n"
               "zf.extractall('out')\nthing.extractall('out')\n")
        r = scan({"m.py": src})
        self.assertEqual(r["counts"]["sites"], 4)
        self.assertEqual(r["counts"]["safe"], 2)
        self.assertEqual(r["counts"]["unknown"], 1)
        self.assertEqual(r["by_kind"], {"tar_extractall_no_filter": 1})


if __name__ == "__main__":
    unittest.main()
