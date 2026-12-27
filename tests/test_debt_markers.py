import tempfile
import unittest
from pathlib import Path

from nomorals.agents.debt_markers import (
    check_ratchet,
    make_baseline,
    scan_debt_markers,
    validate_baseline_transition,
)

T = "2026-12-26"
class Debt(unittest.TestCase):
    def scan(self, src, **kw): return scan_debt_markers(src, today=T, **kw)
    def test_unaccountable_red(self):
        r = self.scan({"a.py": "# TODO fix this\nx=1\n"})
        self.assertEqual(r["verdict"], "debt_found")
        self.assertEqual(r["markers"][0]["missing"], ["owner", "issue_or_due_date"])
    def test_accountable_green(self):
        r = self.scan({"a.py": "# TODO(@striker) #123 fix\n"})
        self.assertEqual(r["verdict"], "clean"); self.assertEqual(r["counts"]["accountable"], 1)
    def test_owner_and_due_date(self):
        r = self.scan({"a.py": "# FIXME @vrede due 2027-01-01 broken\n"})
        self.assertEqual(r["markers"][0]["status"], "accountable")
    def test_overdue_named(self):
        r = self.scan({"a.py": "# TODO(@merlin) 2026-01-01 old\n"})
        self.assertEqual(r["markers"][0]["status"], "overdue"); self.assertEqual(r["verdict"], "debt_found")
    def test_invalid_date(self):
        r = self.scan({"a.py": "# TODO(@a) 2026-13-40 nope\n"})
        self.assertEqual(r["markers"][0]["status"], "invalid_date")
    def test_string_not_counted(self):
        r = self.scan({"a.py": 'x = "TODO not a comment"\n'})
        self.assertEqual(r["denominator"]["markers_total"], 0); self.assertEqual(r["verdict"], "clean")
    def test_kinds_and_nonpy(self):
        r = self.scan({"a.js": "// HACK(@a) #9 x\n", "b.md": "<!-- XXX y -->\n"})
        self.assertEqual(r["counts"]["HACK"], 1); self.assertEqual(r["counts"]["XXX"], 1)
    def test_garbage_and_empty(self):
        self.assertEqual(scan_debt_markers("nope")["verdict"], "bad_input")
        self.assertEqual(scan_debt_markers({})["verdict"], "no_sources")
        self.assertEqual(self.scan({"a.py": 3})["verdict"], "bad_input")
        self.assertEqual(scan_debt_markers({"a.py": "# TODO x\n"}, today="junk")["verdict"], "bad_input")
    def test_exclusions_counted_unused_named(self):
        r = self.scan({"a.py": "# TODO x\n", "b.py": "x=1\n"}, exclusions=("a.py", "zzz/"))
        self.assertEqual(r["denominator"]["sources_excluded"], 1)
        self.assertEqual(r["exclusions_unused"], ["zzz/"]); self.assertEqual(r["verdict"], "clean")
    def test_all_excluded_unknown(self):
        r = self.scan({"a.py": "# TODO x\n"}, exclusions=("a.py",))
        self.assertEqual(r["verdict"], "unknown")
    def test_identity_stable_line_move(self):
        a = self.scan({"a.py": "# TODO(@a) #1 x\n"})["markers"][0]["id"]
        b = self.scan({"a.py": "\n\n\n# TODO(@a) #1 x\n"})["markers"][0]["id"]
        self.assertEqual(a, b)
    def test_ratchet_new_despite_falling(self):
        base = make_baseline(self.scan({"a.py": "# TODO(@a) #1 x\n# TODO(@a) #2 y\n"}), recorded_at=T)
        r = check_ratchet(self.scan({"a.py": "# TODO(@a) #3 z\n"}), base, today=T)
        self.assertEqual(r["verdict"], "regression"); self.assertEqual(len(r["new"]), 1)
        self.assertEqual(len(r["resolved"]), 2)
    def test_ratchet_ok_and_overdue_regresses(self):
        src = {"a.py": "# TODO(@a) 2027-06-01 x\n"}
        base = make_baseline(self.scan(src), recorded_at=T)
        self.assertEqual(check_ratchet(self.scan(src), base, today=T)["verdict"], "ok")
        later = scan_debt_markers(src, today="2027-07-01")
        self.assertEqual(check_ratchet(later, base, today="2027-07-01")["verdict"], "regression")
    def test_stale_baseline(self):
        src = {"a.py": "# TODO(@a) #1 x\n"}
        base = make_baseline(self.scan(src), recorded_at="2026-01-01")
        r = check_ratchet(self.scan(src), base, today=T)
        self.assertTrue(r["stale_baseline"]); self.assertEqual(r["verdict"], "regression")
    def test_transition_tighten_only(self):
        old = {"ids": ["a"], "recorded_at": T, "exclusions": []}
        self.assertEqual(validate_baseline_transition(old, {"ids": [], "recorded_at": T, "exclusions": []})["verdict"], "ok")
        bad = validate_baseline_transition(old, {"ids": ["a", "b"], "recorded_at": T, "exclusions": ["x/"]})
        self.assertEqual(bad["verdict"], "refused"); self.assertEqual(len(bad["problems"]), 2)
class AuditDoor(unittest.TestCase):
    def audit(self, files):
        from nomorals.security.audit_repo import RepoAuditor
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for name, text in files.items():
                p = root / name; p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(text)
            return RepoAuditor(osv_enabled=False).audit(
                root, target_label="fixture")
    def test_audit_door_flags_unaccountable_not_accountable(self):
        r = self.audit({"a.py": "# TODO fix this\nx = 1\n",
                        "b.py": "# TODO(@striker) #558 fix\ny = 2\n"})
        self.assertIn("debt_markers", r["checks_run"])
        debt = [f for f in r["findings"] if f["check"] == "debt_markers"]
        self.assertEqual(len(debt), 1, r["findings"])
        self.assertEqual(debt[0]["location"], "a.py:1")
        self.assertTrue(any("debt markers: 2 marker(s)" in n
                            for n in r["notes"]), r["notes"])
    def test_audit_door_secret_marker_never_echoed(self):
        secret = "ghp_" + "B" * 30
        r = self.audit({"a.py": f"# TODO token={secret} fix\nx = 1\n"})
        self.assertNotIn(secret, repr(r))
        scan = scan_debt_markers({"a.py": f"# TODO {secret}\n"}, today=T)
        self.assertNotIn(secret, repr(scan))
    def test_breaker_caps_refused_named(self):
        big = {"a.py": "x = 1\n" * 200000}
        self.assertEqual(scan_debt_markers(big, today=T)["verdict"],
                         "bad_input")
        many = {f"f{i}.py": "x = 1\n" for i in range(20001)}
        self.assertEqual(scan_debt_markers(many, today=T)["verdict"],
                         "bad_input")

if __name__ == "__main__":
    unittest.main()
