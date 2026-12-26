import unittest

from nomorals.agents.encoding_ratchet import (
    check_ratchet, scan_encoding, validate_baseline_transition)


def scan(src, path="nomorals/x.py", **kw):
    return scan_encoding({path: src}, **kw)


class EncodingRatchetTests(unittest.TestCase):
    def test_seeded_missing_red_explicit_green(self):
        red = scan("def f(p):\n    return open(p).read()\n")
        self.assertEqual(red["verdict"], "encoding_found")
        self.assertEqual(red["sites"][0]["reason"],
                         "missing_encoding_locale")
        green = scan("def f(p):\n    return open(p, encoding='utf-8').read()\n")
        self.assertEqual(green["verdict"], "clean")
        self.assertEqual(green["explicit_encoding"], 1)

    def test_encoding_none_and_errors_only_flagged(self):
        r = scan("a = open('x', encoding=None)\n"
                 "b = open('y', errors='replace')\n")
        self.assertEqual(len(r["sites"]), 2)
        self.assertEqual(r["sites"][0]["reason"], "encoding_none_locale")

    def test_binary_exempt_counted(self):
        r = scan("a = open('x', 'rb')\nb = open('y', mode='wb')\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["binary_exempt"], 2)

    def test_read_write_text_and_positional(self):
        r = scan("def f(p):\n    p.read_text()\n    p.write_text('hi')\n"
                 "    p.read_text('utf-8')\n    p.write_text('hi', 'utf-8')\n")
        self.assertEqual([s["kind"] for s in r["sites"]],
                         ["read_text", "write_text"])
        self.assertEqual(r["explicit_encoding"], 2)

    def test_io_codecs_aliases(self):
        r = scan("import io as _io\nimport codecs\n"
                 "a = _io.open('x')\nb = codecs.open('y', 'r', 'utf-8')\n")
        self.assertEqual([s["kind"] for s in r["sites"]], ["io_open"])
        self.assertEqual(r["explicit_encoding"], 1)

    def test_subprocess_text(self):
        r = scan("import subprocess\n"
                 "subprocess.run(['x'], text=True)\n"
                 "subprocess.run(['x'], text=True, encoding='utf-8')\n"
                 "subprocess.run(['x'])\n")
        self.assertEqual([s["kind"] for s in r["sites"]],
                         ["subprocess_text"])
        self.assertEqual(r["examined"], 2)

    def test_kwargs_and_nonliteral_mode_unknown_never_clean(self):
        r = scan("def f(p, mode, kw):\n    open(p, **kw)\n    open(p, mode)\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(len(r["unknown_sites"]), 2)
        self.assertEqual(r["sites"], [])

    def test_shadowed_open_skipped_counted(self):
        r = scan("def open(p):\n    return p\n\na = open('x')\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["shadowed_skipped"], 1)
        r2 = scan("def f(open):\n    return open('x')\n")
        self.assertEqual(r2["shadowed_skipped"], 1)

    def test_unknown_receiver_open_not_guessed(self):
        r = scan("import av\nav.open('x.mp4')\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["examined"], 0)

    def test_garbage_empty_parse(self):
        self.assertEqual(scan_encoding("nope")["verdict"], "bad_input")
        self.assertEqual(scan_encoding({})["verdict"], "no_sources")
        self.assertEqual(scan("def f(:\n")["verdict"], "unknown")
        self.assertEqual(
            scan_encoding({"a.py": "x=1\n"}, exclusions="a.py")["verdict"],
            "bad_input")

    def test_exclusions_counted_unused_named(self):
        r = scan_encoding(
            {"nomorals/a.py": "open('x')\n", "nomorals/b.py": "x = 1\n"},
            exclusions=["nomorals/a.py", "nomorals/zzz/"])
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["files_excluded"], 1)
        self.assertEqual(r["unused_exclusions"], ["nomorals/zzz/"])
        all_out = scan_encoding({"nomorals/a.py": "open('x')\n"},
                                exclusions=["nomorals/"])
        self.assertEqual(all_out["verdict"], "unknown")

    def test_identity_stable_across_line_moves(self):
        a = scan("def f(p):\n    return open(p).read()\n")
        b = scan("\n\n\ndef f(p):\n    return open(p).read()\n")
        self.assertEqual(a["sites"][0]["id"], b["sites"][0]["id"])

    def test_ratchet_new_site_despite_falling_total(self):
        base = {"sites": ["nomorals/x.py:f:open#0",
                          "nomorals/x.py:g:open#0"],
                "exclusions": [], "recorded_at": 1000.0}
        now = scan("def h(p):\n    return open(p).read()\n")
        verdict = check_ratchet(now, base, now_s=2000.0)
        self.assertEqual(verdict["verdict"], "regression")
        self.assertEqual(verdict["new_sites"],
                         ["nomorals/x.py:h:open#0"])

    def test_ratchet_ok_stale_future_widening_unknown(self):
        src = "def f(p):\n    return open(p).read()\n"
        base = {"sites": ["nomorals/x.py:f:open#0"], "exclusions": [],
                "recorded_at": 1000.0}
        ok = check_ratchet(scan(src), base, now_s=2000.0)
        self.assertEqual(ok["verdict"], "ok")
        stale = check_ratchet(scan(src), base,
                              now_s=1000.0 + 181 * 24 * 3600)
        self.assertIn("stale_baseline", stale["notes"])
        future = check_ratchet(scan(src), base, now_s=500.0)
        self.assertIn("future_baseline", future["notes"])
        widened = check_ratchet(scan(src, exclusions=["nomorals/zzz/"]),
                                base, now_s=2000.0)
        self.assertEqual(widened["verdict"], "regression")
        unknown = check_ratchet(scan("def f(:\n"), base, now_s=2000.0)
        self.assertEqual(unknown["verdict"], "unknown")

    def test_transition_tighten_only(self):
        old = {"sites": ["a"], "exclusions": []}
        self.assertEqual(
            validate_baseline_transition(old, {"sites": [],
                                               "exclusions": []})["verdict"],
            "ok")
        self.assertEqual(
            validate_baseline_transition(
                old, {"sites": ["a", "b"], "exclusions": []})["verdict"],
            "regression")
        self.assertEqual(
            validate_baseline_transition(
                old, {"sites": ["a"], "exclusions": ["x/"]})["verdict"],
            "regression")
        self.assertEqual(
            validate_baseline_transition(old, {"sites": "a"})["verdict"],
            "bad_input")


if __name__ == "__main__":
    unittest.main()
