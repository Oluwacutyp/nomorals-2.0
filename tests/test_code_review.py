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
