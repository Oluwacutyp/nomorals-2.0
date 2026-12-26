"""Code review organ tests — fixture diffs, no network, no LLM."""

from __future__ import annotations

import json
import unittest

from nomorals.tools import code_review as review


def _diff(*added):
    lines = ["@@ -1,1 +1,%d @@" % (len(added) + 1), " context"]
    lines.extend("+" + line for line in added)
    return "\n".join(lines) + "\n"


FILES = [
    {"path": "src/app.py", "diff": _diff("x = eval(data)")},
    {"path": "src/app_test.py", "diff": _diff("assert True")},
    {"path": "i18n/message_en.properties", "diff": _diff("hi=Hello")},
    {"path": "i18n/message_zh.properties", "diff": _diff("hi=Nihao")},
    {"path": ".ssh/id_rsa", "diff": _diff("not-a-real-key")},
    {"path": "logo.png", "diff": "", "binary": True},
    {"path": "old.py", "diff": "", "status": "deleted"},
    {"path": "data.bin", "diff": _diff("0101")},
]


class SelectionTests(unittest.TestCase):
    def test_every_file_accounted_no_silent_skips(self):
        out = review.select_files(FILES)
        self.assertTrue(out["ok"])
        receipt = out["receipt"]
        self.assertEqual(receipt["accounted"], len(FILES))
        self.assertEqual(receipt["silent_skips"], 0)
        reasons = {e["path"]: e["reason"] for e in receipt["excluded"]}
        self.assertEqual(reasons[".ssh/id_rsa"], "secret_path")
        self.assertEqual(reasons["logo.png"], "binary")
        self.assertEqual(reasons["old.py"], "deleted")
        self.assertEqual(reasons["data.bin"], "unsupported_extension")
        self.assertIn("src/app.py", receipt["included"])

    def test_secret_content_excluded_without_echo(self):
        files = [{"path": "cfg.py",
                  "diff": _diff("api_key = 'supersecretvalue123'")}]
        out = review.select_files(files)
        self.assertEqual(out["receipt"]["excluded"][0]["reason"],
                         "secret_content")
        self.assertNotIn("supersecretvalue123", json.dumps(out))

    def test_caller_exclude_named(self):
        out = review.select_files(FILES, exclude=["i18n/*"])
        reasons = {e["path"]: e["reason"]
                   for e in out["receipt"]["excluded"]}
        self.assertEqual(reasons["i18n/message_en.properties"],
                         "caller_exclude")

    def test_caps_refuse_named(self):
        many = [{"path": f"f{i}.py", "diff": _diff("x=1")}
                for i in range(review.MAX_FILES + 1)]
        out = review.select_files(many)
        self.assertFalse(out["ok"])
        self.assertIn("cap", out["error"])


class GroupingTests(unittest.TestCase):
    def test_isolated_contexts_disjoint_union(self):
        selection = review.select_files(FILES)
        grouping = review.group_files(selection["decisions"])
        self.assertTrue(grouping["isolation"]["disjoint"])
        self.assertTrue(grouping["isolation"]["union_equals_included"])
        self.assertFalse(grouping["llm_grouping"])

    def test_family_bundle_locale_twins_and_test_pairs(self):
        big = [{"path": p, "diff": _diff(*["x = 1"] * 80)}
               for p in ("i18n/message_en.properties",
                         "i18n/message_zh.properties",
                         "src/app.py", "src/test_app.py",
                         "src/other.py")]
        selection = review.select_files(big)
        grouping = review.group_files(selection["decisions"])
        self.assertEqual(grouping["strategy"], "family_bundle")
        groups = [set(c["files"]) for c in grouping["contexts"]]
        self.assertIn({"i18n/message_en.properties",
                       "i18n/message_zh.properties"}, groups)
        self.assertIn({"src/app.py", "src/test_app.py"}, groups)


class RulesTests(unittest.TestCase):
    def test_first_match_caller_over_builtin_hash_pinned(self):
        caller = [{"id": "team:strict", "glob": "src/*.py",
                   "rule": "Team strictness."}]
        out = review.match_rules(["src/app.py", "docs/readme.md"],
                                 caller)
        self.assertEqual(out["matched"]["src/app.py"]["rule_id"],
                         "team:strict")
        self.assertEqual(out["matched"]["docs/readme.md"]["rule_id"],
                         "builtin:docs")
        again = review.match_rules(["src/app.py"], caller)
        self.assertEqual(out["rules_sha256"], again["rules_sha256"])
        changed = review.match_rules(
            ["src/app.py"],
            [{"id": "team:strict", "glob": "src/*.py",
              "rule": "Different."}])
        self.assertNotEqual(out["rules_sha256"],
                            changed["rules_sha256"])


class AnchorTests(unittest.TestCase):
    def test_exact_line_anchored_with_text_hash(self):
        out = review.anchor_comments(
            [{"path": "src/app.py", "line": 2, "body": "eval!"}],
            FILES, "abc123")
        self.assertEqual(len(out["anchored"]), 1)
        self.assertEqual(out["anchored"][0]["head_sha"], "abc123")
        self.assertTrue(out["anchored"][0]["line_text_sha256"])

    def test_drift_line_refused_not_relocated(self):
        out = review.anchor_comments(
            [{"path": "src/app.py", "line": 99, "body": "ghost"}],
            FILES, "abc123")
        self.assertEqual(out["anchored"], [])
        self.assertEqual(out["refused"][0]["reason"],
                         "line_not_in_diff_anchor_drift")

    def test_head_mismatch_refused(self):
        out = review.anchor_comments(
            [{"path": "src/app.py", "line": 2, "body": "eval!"}],
            FILES, "abc123", expected_head_sha="def456")
        self.assertFalse(out["ok"])
        self.assertIn("anchor drift", out["error"])


class CanaryMeasureTests(unittest.TestCase):
    def test_canary_all_seeded_defects_found(self):
        out = review.run_canary()
        self.assertTrue(out["fixture"])
        self.assertFalse(out["live"])
        self.assertEqual(out["measurement"]["recall"], 1.0)
        self.assertEqual(out["measurement"]["precision"], 1.0)
        self.assertEqual(out["refused"], [])
        self.assertFalse(out["gating_authorized"])

    def test_precision_recall_math_and_no_gating(self):
        expected = [{"path": "a.py", "line": 1, "check": "x"},
                    {"path": "a.py", "line": 2, "check": "y"}]
        actual = [{"path": "a.py", "line": 1, "check": "x"},
                  {"path": "a.py", "line": 3, "check": "z"}]
        out = review.measure_precision_recall(expected, actual)
        self.assertEqual(out["precision"], 0.5)
        self.assertEqual(out["recall"], 0.5)
        self.assertFalse(out["gating_authorized"])


class ReviewActionTests(unittest.TestCase):
    def test_review_end_to_end_receipt(self):
        out = review.code_review(action="review", files=FILES,
                                 head_sha="abc123")
        self.assertTrue(out["ok"])
        self.assertEqual(len(out["comments"]), 1)
        self.assertEqual(out["comments"][0]["check"], "eval_call")
        self.assertTrue(out["receipt"]["receipt_sha256"])
        self.assertTrue(out["receipt"]["isolation"]["disjoint"])
        self.assertFalse(out["gating_authorized"])
        self.assertFalse(out["live"])

    def test_status_plain_words_and_unknown(self):
        status = review.code_review()
        self.assertFalse(status["llm_picks_files"])
        canary = review.code_review(query="run the review canary")
        self.assertIn("measurement", canary)
        bad = review.code_review(action="nope", files=FILES)
        self.assertFalse(bad["ok"])

    def test_plan_hash_stable(self):
        one = review.code_review(action="plan", files=FILES,
                                 head_sha="abc123")
        two = review.code_review(action="plan", files=FILES,
                                 head_sha="abc123")
        self.assertEqual(one["plan_sha256"], two["plan_sha256"])


if __name__ == "__main__":
    unittest.main()


def _comment(path="src/app.py", line=2, check="eval_call",
             severity="high", body="eval is injection surface.",
             category="security"):
    return {"path": path, "line": line, "check": check,
            "severity": severity, "body": body, "category": category}


class ReflectionTests(unittest.TestCase):
    def test_exact_duplicates_merge_accounted(self):
        out = review.reflect_comments([_comment(), _comment(),
                                       _comment(line=3)])
        self.assertTrue(out["ok"])
        self.assertEqual(len(out["kept"]), 2)
        self.assertEqual(out["kept"][0]["duplicates_merged"], 1)
        receipt = out["receipt"]
        self.assertEqual(receipt["accounted"], 3)
        self.assertEqual(receipt["silent_drops"], 0)
        self.assertEqual(out["suppressed"][0]["reason"],
                         "duplicate_exact")
        self.assertFalse(out["gating_authorized"])

    def test_near_duplicate_keeps_highest_severity(self):
        out = review.reflect_comments([
            _comment(severity="low", body="maybe eval."),
            _comment(severity="critical", body="eval, confirmed.")])
        self.assertEqual(len(out["kept"]), 1)
        self.assertEqual(out["kept"][0]["severity"], "critical")
        self.assertEqual(out["kept"][0]["duplicates_merged"], 1)
        self.assertEqual(out["suppressed"][0]["reason"],
                         "duplicate_finding_lower_severity")

    def test_filter_reasons_named_no_silent_drops(self):
        comments = [
            _comment(),
            _comment(line=3, severity="low", body="nit."),
            _comment(line=4, body=""),
            _comment(line=5, body="key api_key = 'supersecret99'"),
            _comment(path="", line=6),
            _comment(line=None),
            _comment(line=7, severity="spicy"),
            _comment(line=8, category="style", check="style_x"),
        ]
        out = review.reflect_comments(comments, min_severity="medium",
                                      categories=["security"])
        reasons = {x["reason"] for x in out["suppressed"]}
        self.assertEqual(reasons, {
            "below_min_severity", "empty_body",
            "secret_content_in_body", "missing_path", "missing_line",
            "unknown_severity", "category_filtered"})
        self.assertEqual(out["receipt"]["accounted"], len(comments))
        self.assertEqual(out["receipt"]["silent_drops"], 0)
        self.assertNotIn("supersecret99", json.dumps(out))

    def test_unknown_min_severity_refused(self):
        out = review.reflect_comments([_comment()],
                                      min_severity="spicy")
        self.assertFalse(out["ok"])
        self.assertFalse(out["gating_authorized"])

    def test_review_action_reflects_before_anchor(self):
        out = review.code_review(action="review", files=FILES,
                                 head_sha="abc123")
        self.assertTrue(out["ok"])
        self.assertIn("reflection", out["receipt"])
        self.assertEqual(
            out["receipt"]["reflection"]["silent_drops"], 0)
        self.assertIn("suppressed", out)


def _entry(entry_id="e1", fixture=False, expected=None, **over):
    entry = {
        "id": entry_id, "source": "team-labelled-prs",
        "provenance": {"labelled_by": "striker",
                       "labelled_at": "2026-12-26"},
        "head_sha": "deadbeef", "split": "test", "fixture": fixture,
        "files": [{"path": "src/app.py",
                   "diff": _diff("x = eval(data)")}],
        "expected": expected if expected is not None else [
            {"path": "src/app.py", "line": 2, "check": "eval_call"}],
    }
    entry.update(over)
    return entry


class CorpusTests(unittest.TestCase):
    def test_valid_corpus_labelled_real_vs_fixture(self):
        out = review.validate_corpus([_entry(),
                                      _entry("e2", fixture=True)])
        self.assertTrue(out["valid"], out["errors"])
        self.assertEqual(out["real_entries"], 1)
        self.assertEqual(out["fixture_entries"], 1)
        self.assertEqual(out["by_split"], {"test": 2})
        self.assertEqual(out["expected_by_check"], {"eval_call": 2})
        self.assertTrue(out["corpus_sha256"])
        self.assertFalse(out["gating_authorized"])

    def test_invalid_corpus_names_every_defect(self):
        bad = _entry(fixture="yes", provenance={}, head_sha="",
                     split="mars",
                     expected=[{"path": "src/app.py"}])
        out = review.validate_corpus([bad, _entry()])
        self.assertFalse(out["valid"])
        reasons = {e["reason"] for e in out["errors"]}
        self.assertTrue({"fixture_label_must_be_bool",
                         "missing_provenance_field",
                         "missing_exact_head", "unknown_split",
                         "expected_missing_line",
                         "expected_missing_check",
                         "duplicate_id"} <= reasons)
        measured = review.measure_corpus([bad])
        self.assertFalse(measured["measured"])
        self.assertFalse(measured["gating_authorized"])

    def test_measure_corpus_real_fixture_split_gating_false(self):
        entries = [_entry(),
                   _entry("e2", fixture=True, expected=[
                       {"path": "src/app.py", "line": 2,
                        "check": "eval_call"},
                       {"path": "src/app.py", "line": 9,
                        "check": "bare_except"}])]
        out = review.measure_corpus(entries)
        self.assertTrue(out["measured"])
        self.assertEqual(out["real"]["precision"], 1.0)
        self.assertEqual(out["real"]["recall"], 1.0)
        self.assertEqual(out["fixture"]["recall"], 0.5)
        self.assertEqual(out["per_check"]["eval_call"]["recall"], 1.0)
        self.assertIsNone(out["thresholds"]["precision_min"])
        self.assertFalse(out["thresholds"]["team_agreed"])
        self.assertFalse(out["gating_authorized"])

    def test_corpus_action_and_plain_words(self):
        out = review.code_review(action="corpus",
                                 corpus=json.dumps([_entry()]))
        self.assertTrue(out["measured"])
        self.assertFalse(out["live"])
        plain = review.code_review(query="measure the corpus",
                                   corpus=json.dumps([_entry()]))
        self.assertTrue(plain["measured"])
        reflected = review.code_review(
            query="dedupe these comments",
            comments=json.dumps([_comment(), _comment()]))
        self.assertEqual(len(reflected["kept"]), 1)

    def test_status_lists_new_actions_and_caps(self):
        out = review.code_review(action="status")
        self.assertIn("reflect", out["actions"])
        self.assertIn("corpus", out["actions"])
        self.assertEqual(out["caps"]["corpus_entries"],
                         review.MAX_CORPUS_ENTRIES)
        self.assertFalse(out["gating_authorized"])
