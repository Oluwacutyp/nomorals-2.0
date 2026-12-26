import unittest

from nomorals.agents.suppression_ratchet import (
    check_ratchet, make_baseline, scan_suppressions,
    validate_baseline_transition)

TODAY = "2026-12-26"


def scan(src, path="nomorals/x.py", **kw):
    kw.setdefault("today", TODAY)
    return scan_suppressions({path: src}, **kw)


class SuppressionRatchetTests(unittest.TestCase):
    def test_seeded_bare_noqa_red_accountable_green(self):
        r = scan("x = eval(s)  # noqa\n")
        self.assertEqual(r["verdict"], "suppression_found")
        self.assertEqual(r["sites"][0]["kind"], "bare_noqa")
        r = scan("x = 1  # noqa: E501 -- long url in comment @striker #123\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["denominator"]["accountable"], 1)

    def test_coded_noqa_without_justification(self):
        r = scan("x = 1  # noqa: F401\n")
        self.assertEqual(r["sites"][0]["kind"], "noqa_without_justification")
        self.assertEqual(r["sites"][0]["codes"], ["F401"])
        r = scan("x = 1  # noqa: F401, E501\n")
        self.assertEqual(r["sites"][0]["codes"], ["F401", "E501"])

    def test_bare_and_coded_type_ignore(self):
        r = scan("x = f()  # type: ignore\n")
        self.assertEqual(r["sites"][0]["kind"], "bare_type_ignore")
        r = scan("x = f()  # type: ignore[attr-defined]\n")
        self.assertEqual(r["sites"][0]["kind"],
                         "type_ignore_without_justification")
        r = scan("x = f()  # type: ignore[attr-defined]  # stub lacks attr\n")
        self.assertEqual(r["verdict"], "clean")

    def test_pragma_no_cover(self):
        r = scan("if DEBUG:  # pragma: no cover\n    pass\n")
        self.assertEqual(r["sites"][0]["kind"],
                         "pragma_no_cover_without_justification")
        r = scan("if DEBUG:  # pragma: no cover - defensive branch only\n"
                 "    pass\n")
        self.assertEqual(r["verdict"], "clean")

    def test_file_level_suppressions(self):
        for src, kind in [("# ruff: noqa\nx = 1\n", "ruff_file_noqa"),
                          ("# flake8: noqa\nx = 1\n", "flake8_file_noqa"),
                          ("# mypy: ignore-errors\nx = 1\n",
                           "mypy_ignore_errors"),
                          ("# pylint: disable-all\nx = 1\n",
                           "pylint_disable_all"),
                          ("# pylint: disable=unused-import\nx = 1\n",
                           "pylint_disable")]:
            r = scan(src)
            self.assertEqual([s["kind"] for s in r["sites"]], [kind], src)

    def test_combined_comment_two_sites(self):
        r = scan("x = f()  # noqa  type: ignore\n")
        kinds = sorted(s["kind"] for s in r["sites"])
        self.assertEqual(kinds, ["bare_noqa", "bare_type_ignore"])

    def test_string_literal_not_counted(self):
        r = scan('s = "# noqa type: ignore pragma: no cover"\n')
        self.assertEqual(r["verdict"], "no_suppression_sites")
        self.assertEqual(r["sites"], [])

    def test_expired_suppression(self):
        r = scan("x = 1  # noqa: E501 -- long line here expires 2026-01-01\n")
        self.assertEqual(r["sites"][0]["kind"], "expired_suppression")
        r = scan("x = 1  # noqa: E501 -- long line here expires 2027-01-01\n")
        self.assertEqual(r["verdict"], "clean")

    def test_owner_or_issue_justifies(self):
        self.assertEqual(scan("x = 1  # noqa: E501 @striker\n")["verdict"],
                         "clean")
        self.assertEqual(scan("x = 1  # noqa: E501 #456\n")["verdict"],
                         "clean")

    def test_test_exemption_opt_in(self):
        src = "x = 1  # noqa\n"
        r = scan(src, path="tests/test_x.py")
        self.assertEqual(r["denominator"]["test_files_exempt"], 1)
        self.assertEqual(r["verdict"], "unknown")
        r = scan(src, path="tests/test_x.py", include_tests=True)
        self.assertEqual(r["verdict"], "suppression_found")

    def test_line_move_identity_stable(self):
        a = scan("x = 1  # noqa: F401\n")["sites"][0]["id"]
        b = scan("\n\n\nx = 1  # noqa: F401\n")["sites"][0]["id"]
        self.assertEqual(a, b)

    def test_garbage_empty_parse_no_sites(self):
        self.assertEqual(scan_suppressions("nope")["verdict"], "bad_input")
        self.assertEqual(scan_suppressions({})["verdict"], "no_sources")
        self.assertEqual(scan("x = 1\n")["verdict"], "no_suppression_sites")
        r = scan("def broken(:\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["denominator"]["parse_failures"], ["nomorals/x.py"])
        self.assertEqual(scan("x = 1\n", today="garbage")["verdict"],
                         "bad_input")

    def test_exclusions_counted_unused_all_excluded(self):
        r = scan_suppressions(
            {"nomorals/x.py": "x = 1  # noqa\n",
             "nomorals/y.py": "y = 2\n"},
            today=TODAY, exclusions=("nomorals/x.py", "nomorals/zzz.py"))
        self.assertEqual(r["denominator"]["sources_excluded"], 1)
        self.assertEqual(r["exclusions_unused"], ["nomorals/zzz.py"])
        self.assertEqual(r["verdict"], "no_suppression_sites")
        r = scan("x = 1  # noqa\n", exclusions=("nomorals/",))
        self.assertEqual(r["verdict"], "unknown")

    def test_ratchet_new_site_despite_falling_total(self):
        base = make_baseline(
            scan("a = 1  # noqa: F401\nb = 2  # noqa: E501\n"),
            recorded_at="2026-12-20T00:00:00+00:00")
        r = check_ratchet(scan("a = 1  # noqa: F401\nc = 3  # noqa\n"),
                          base, now=TODAY)
        self.assertEqual(r["verdict"], "regression")
        self.assertEqual(len(r["new_sites"]), 1)
        self.assertEqual(r["total"], r["baseline_total"])

    def test_ratchet_ok_stale_future_unknown(self):
        s = scan("a = 1  # noqa: F401\n")
        base = make_baseline(s, recorded_at="2026-12-20T00:00:00+00:00")
        self.assertEqual(check_ratchet(s, base, now=TODAY)["verdict"], "ok")
        old = make_baseline(s, recorded_at="2026-01-01T00:00:00+00:00")
        self.assertEqual(check_ratchet(s, old, now=TODAY)["verdict"],
                         "stale_baseline")
        fut = make_baseline(s, recorded_at="2027-01-01T00:00:00+00:00")
        self.assertEqual(check_ratchet(s, fut, now=TODAY)["verdict"],
                         "future_baseline")
        self.assertEqual(
            check_ratchet(scan("def broken(:\n"), base, now=TODAY)["verdict"],
            "unknown")
        self.assertEqual(check_ratchet(s, {"sites": "x"})["verdict"],
                         "bad_input")

    def test_transition_tighten_only(self):
        s = scan("a = 1  # noqa: F401\n")
        base = make_baseline(s, recorded_at="2026-12-20T00:00:00+00:00",
                             exclusions=("nomorals/old.py",))
        blessed = make_baseline(
            scan("a = 1  # noqa: F401\nb = 2  # noqa\n"),
            recorded_at="2026-12-21T00:00:00+00:00")
        r = validate_baseline_transition(base, blessed)
        self.assertEqual(r["verdict"], "regression")
        self.assertEqual(len(r["blessed_sites"]), 1)
        widened = dict(base, exclusions=["nomorals/old.py", "nomorals/new.py"])
        r = validate_baseline_transition(base, widened)
        self.assertEqual(r["widened_exclusions"], ["nomorals/new.py"])
        tighter = {"sites": [], "exclusions": [],
                   "recorded_at": "2026-12-21T00:00:00+00:00"}
        self.assertEqual(validate_baseline_transition(base, tighter)
                         ["verdict"], "ok")

    def test_non_python_line_comments(self):
        r = scan_suppressions({"web/x.js": "let a = 1; // noqa\n"},
                              today=TODAY)
        self.assertEqual(r["sites"][0]["kind"], "bare_noqa")


if __name__ == "__main__":
    unittest.main()
