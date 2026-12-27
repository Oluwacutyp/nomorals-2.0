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


class PostingPlanTests(unittest.TestCase):
    def test_root_cause_groups_accounted_unclassified_named(self):
        out = review.root_cause_groups([
            _comment(), _comment(line=3),
            _comment(check="", category="bug", line=4),
            {"path": "src/app.py", "line": 5, "severity": "low",
             "body": "mystery"}])
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["grouped"], 4)
        self.assertEqual(out["receipt"]["silent_drops"], 0)
        causes = {g["root_cause"]: g["count"] for g in out["groups"]}
        self.assertEqual(causes, {"eval_call": 2, "bug": 1,
                                  "unclassified": 1})
        self.assertFalse(out["gating_authorized"])

    def test_post_plan_summary_only_no_poster_plan_only(self):
        out = review.posting_summary_plan(
            [_comment(), _comment()], FILES, "head123")
        self.assertTrue(out["ok"])
        receipt = out["receipt"]
        self.assertTrue(receipt["summary_only"])
        self.assertEqual(receipt["inline_planned"], 0)
        self.assertEqual(receipt["findings"], 1)
        self.assertEqual(receipt["suppressed"], 1)
        self.assertFalse(receipt["posted_via_injected_poster"])
        self.assertFalse(receipt["external_post_claimed"])
        self.assertEqual(receipt["post_reason"],
                         "no_poster_injected_plan_only")
        self.assertIn("head123", out["summary"])
        self.assertIn("eval_call x1", out["summary"])
        self.assertFalse(out["gating_authorized"])

    def test_post_plan_drift_and_missing_head_refused(self):
        drift = review.posting_summary_plan(
            [_comment()], FILES, "head123",
            expected_head_sha="other456")
        self.assertFalse(drift["ok"])
        self.assertEqual(drift["error_kind"], "refused")
        missing = review.posting_summary_plan([_comment()], FILES, "")
        self.assertFalse(missing["ok"])
        self.assertIn("missing_exact_head", missing["error"])
        off_diff = review.posting_summary_plan(
            [_comment(line=99)], FILES, "head123")
        self.assertTrue(off_diff["ok"])
        self.assertEqual(off_diff["receipt"]["findings"], 0)
        self.assertEqual(off_diff["receipt"]["refused"], 1)

    def test_injected_poster_strict_bool_authorize_only(self):
        calls = []

        def poster(payload):
            calls.append(payload)
            return {"id": 7}

        for authorize in (False, "true", 1, None):
            out = review.posting_summary_plan(
                [_comment()], FILES, "head123", poster=poster,
                authorize=authorize)
            self.assertFalse(
                out["receipt"]["posted_via_injected_poster"])
        self.assertEqual(calls, [])
        out = review.posting_summary_plan(
            [_comment()], FILES, "head123", poster=poster,
            authorize=True)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["inline_comments"], [])
        self.assertTrue(out["receipt"]["posted_via_injected_poster"])
        self.assertFalse(out["receipt"]["external_post_claimed"])
        self.assertTrue(out["receipt"]["poster_receipt_sha256"])

    def test_summary_never_echoes_bodies_or_secrets(self):
        secret = _comment(
            body="api_key = 'supersecretvalue123' in code")
        out = review.posting_summary_plan(
            [secret, _comment()], FILES, "head123")
        self.assertTrue(out["ok"])
        self.assertNotIn("supersecretvalue123", out["summary"])
        self.assertNotIn("injection surface", out["summary"])
        self.assertEqual(out["receipt"]["suppressed"], 1)

    def test_posting_key_stable_and_head_bound(self):
        one = review.posting_summary_plan(
            [_comment()], FILES, "head123")
        two = review.posting_summary_plan(
            [_comment()], FILES, "head123")
        other = review.posting_summary_plan(
            [_comment()], FILES, "head999")
        self.assertEqual(one["receipt"]["posting_key"],
                         two["receipt"]["posting_key"])
        self.assertNotEqual(one["receipt"]["posting_key"],
                            other["receipt"]["posting_key"])

    def test_post_plan_and_root_cause_actions_plain_words(self):
        out = review.code_review(
            action="post_plan", files=json.dumps(FILES),
            comments=json.dumps([_comment()]), head_sha="head123")
        self.assertTrue(out["ok"])
        self.assertFalse(out["live"])
        plain = review.code_review(
            query="posting summary for this diff",
            files=json.dumps(FILES),
            comments=json.dumps([_comment()]), head_sha="head123")
        self.assertTrue(plain["receipt"]["summary_only"])
        grouped = review.code_review(
            query="group by root cause",
            comments=json.dumps([_comment(), _comment(line=3)]))
        self.assertEqual(grouped["receipt"]["grouped"], 2)

    def test_status_lists_posting_actions(self):
        out = review.code_review(action="status")
        self.assertIn("root_cause", out["actions"])
        self.assertIn("post_plan", out["actions"])
        self.assertFalse(out["gating_authorized"])


class DelegationTests(unittest.TestCase):
    def test_no_brain_route_rungs_down_named_no_calls(self):
        out = review.llm_delegation(FILES, "head123")
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["rung_down"],
                         "no_brain_route_named_rung_down")
        self.assertEqual(out["receipt"]["groups_reviewed"], 0)
        self.assertFalse(out["receipt"]["llm_picks_files"])
        self.assertFalse(out["gating_authorized"])
        self.assertTrue(
            out["receipt"]["isolation"]["union_equals_included"])

    def test_named_route_plan_only_and_caps_refuse(self):
        out = review.llm_delegation(FILES, "head123",
                                    brain_route="brain:review")
        self.assertEqual(
            out["receipt"]["rung_down"],
            "brain_route_named_no_reviewer_injected_plan_only")
        for kwargs in ({"concurrency": 9}, {"concurrency": True},
                       {"token_budget_per_group": 0},
                       {"total_token_budget": 10**9}):
            bad = review.llm_delegation(FILES, "head123", **kwargs)
            self.assertFalse(bad["ok"], kwargs)

    def test_injected_reviewer_isolated_scope_checked_anchored(self):
        seen = []

        def fake_reviewer(payload):
            seen.append(payload)
            first = payload["files"][0]["path"]
            return [
                {"path": first, "line": 2, "category": "bug",
                 "severity": "high", "check": "llm_eval",
                 "body": "eval on data"},
                {"path": "outside.py", "line": 2, "category": "bug",
                 "severity": "high", "body": "scope escape"},
            ]

        out = review.llm_delegation(
            FILES, "head123", brain_route="brain:review",
            reviewer=fake_reviewer, authorize=True)
        self.assertTrue(out["ok"])
        self.assertGreaterEqual(len(seen), 1)
        for payload in seen:
            self.assertFalse(payload["llm_picks_files"])
            paths = [f["path"] for f in payload["files"]]
            self.assertNotIn(".ssh/id_rsa", paths)
        self.assertEqual(out["receipt"]["scope_refused"], len(seen))
        self.assertTrue(all(
            r["reason"] == "llm_comment_outside_group"
            for r in out["scope_refused"]))
        self.assertFalse(out["receipt"]["live"])

    def test_authorize_strict_bool_and_budget_skip_named(self):
        calls = []
        out = review.llm_delegation(
            FILES, "head123", brain_route="brain:review",
            reviewer=lambda p: calls.append(p) or [],
            authorize="true")
        self.assertEqual(calls, [])
        self.assertEqual(
            out["receipt"]["rung_down"],
            "not_authorized_strict_bool_true_required")
        tiny = review.llm_delegation(
            FILES, "head123", brain_route="brain:review",
            token_budget_per_group=1)
        self.assertTrue(all(
            g["status"] == "skipped_per_group_budget_exceeded"
            for g in tiny["groups"]))

    def test_delegate_action_plain_words_status(self):
        out = review.code_review(
            query="delegate this review to the llm",
            files=json.dumps(FILES), head_sha="head123")
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["rung_down"],
                         "no_brain_route_named_rung_down")
        status = review.code_review(action="status")
        self.assertIn("delegate", status["actions"])
        self.assertEqual(status["caps"]["concurrency"], 8)


class AuditWatchTests(unittest.TestCase):
    def _outputs(self):
        rev = review.code_review(action="review",
                                 files=json.dumps(FILES),
                                 head_sha="head123")
        dele = review.code_review(action="delegate",
                                  files=json.dumps(FILES),
                                  head_sha="head123")
        plan = review.code_review(
            action="post_plan", files=json.dumps(FILES),
            head_sha="head123",
            comments=json.dumps(rev["comments"]))
        return [rev, dele, plan]

    def test_audit_recounts_zeroes_hashes(self):
        out = review.audit_receipts(self._outputs())
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["silent_skips_total"], 0)
        self.assertEqual(
            out["receipt"]["silent_skips_recounted_total"], 0)
        self.assertEqual(out["receipt"]["silent_drops_total"], 0)
        self.assertEqual(out["receipt"]["critical"], 0)
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])

    def test_audit_flags_silent_skip_and_tamper(self):
        rev = self._outputs()[0]
        rev["receipt"]["selection"]["silent_skips"] = 2
        out = review.audit_receipts([rev])
        kinds = {f["kind"] for f in out["findings"]}
        self.assertIn("silent_skip_present", kinds)
        self.assertIn("receipt_hash_mismatch", kinds)

    def test_audit_flags_claims_and_nulls_not_zero_filled(self):
        out = review.audit_receipts(
            [{"receipt": {"gating_authorized": True,
                          "external_post_claimed": True,
                          "live": True}}])
        kinds = {f["kind"] for f in out["findings"]}
        self.assertTrue({"gating_claimed", "external_post_claimed",
                         "live_claimed"} <= kinds)
        self.assertIsNone(out["receipt"]["silent_skips_total"])

    def test_watch_sealed_thresholds_and_plain_words(self):
        clean = review.code_review(
            query="watch these review receipts",
            receipts=json.dumps(self._outputs()))
        self.assertEqual(clean["events"][0]["kind"],
                         "within_thresholds")
        dirty = review.watch_receipts(
            [{"receipt": {"selection": {"silent_skips": 1},
                          "gating_authorized": True}}])
        kinds = {e["kind"] for e in dirty["events"]}
        self.assertIn("silent_skips_total_over_threshold", kinds)
        self.assertIn("critical_over_threshold", kinds)
        self.assertFalse(dirty["receipt"]["fixed_claimed"])
        status = review.code_review(action="status")
        self.assertIn("audit", status["actions"])
        self.assertIn("watch", status["actions"])

    def test_audit_caps_and_secret_refused_no_echo(self):
        many = [{"receipt": {}}] * (review.MAX_RECEIPTS + 1)
        self.assertFalse(review.audit_receipts(many)["ok"])
        secret = [{"receipt": {"note":
                    "api_key = 'supersecretvalue123'"}}]
        out = review.audit_receipts(secret)
        self.assertFalse(out["ok"])
        self.assertNotIn("supersecretvalue123", json.dumps(out))


class DeliveryTests(unittest.TestCase):
    def _outputs(self):
        return AuditWatchTests()._outputs()

    def test_deliver_plan_only_no_sender(self):
        out = review.deliver_receipts(self._outputs())
        self.assertTrue(out["ok"])
        self.assertTrue(out["envelope"]["summary_only"])
        self.assertEqual(out["envelope"]["inline_comments"], [])
        self.assertFalse(out["receipt"]["sent_via_injected_sender"])
        self.assertEqual(out["receipt"]["send_reason"],
                         "no_sender_injected_plan_only")
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])

    def test_deliver_injected_sender_strict_bool(self):
        calls = []
        out = review.deliver_receipts(
            self._outputs(), sender=lambda env: calls.append(env),
            authorize="yes")
        self.assertEqual(calls, [])
        self.assertEqual(
            out["receipt"]["send_reason"],
            "not_authorized_strict_bool_true_required")
        out = review.deliver_receipts(
            self._outputs(),
            sender=lambda env: calls.append(env) or {"id": 1},
            authorize=True, target="team")
        self.assertEqual(len(calls), 1)
        self.assertTrue(out["receipt"]["sent_via_injected_sender"])
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertIsNotNone(
            out["receipt"]["sender_receipt_sha256"])

    def test_deliver_dirty_watch_advisory_not_gate(self):
        out = review.deliver_receipts(
            [{"receipt": {"selection": {"silent_skips": 1},
                          "gating_authorized": True}}])
        self.assertTrue(out["ok"])
        self.assertIn("critical_over_threshold",
                      out["envelope"]["events"])
        self.assertTrue(out["envelope"]["advisory_only"])
        self.assertFalse(out["envelope"]["gating_authorized"])

    def test_deliver_verify_and_forgery_refused(self):
        out = review.deliver_receipts(self._outputs())
        self.assertTrue(review.verify_delivery(out)["verified"])
        forged = json.loads(json.dumps(out))
        forged["receipt"]["gating_authorized"] = True
        bad = review.verify_delivery(forged)
        self.assertFalse(bad["ok"])
        self.assertIn("gating_claimed", bad["findings"])
        self.assertIn("receipt_hash_mismatch", bad["findings"])

    def test_deliver_plain_words_status_caps(self):
        out = review.code_review(
            query="deliver these review receipts",
            receipts=json.dumps(self._outputs()))
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["send_reason"],
                         "no_sender_injected_plan_only")
        status = review.code_review(action="status")
        self.assertIn("deliver", status["actions"])
        self.assertIn("deliver_verify", status["actions"])
        many = [{"receipt": {}}] * (review.MAX_RECEIPTS + 1)
        self.assertFalse(review.deliver_receipts(many)["ok"])


class DeliveryAuditWatchTests(unittest.TestCase):
    def _deliveries(self):
        outputs = AuditWatchTests()._outputs()
        plan = review.deliver_receipts(outputs)
        sent = review.deliver_receipts(
            outputs, sender=lambda env: {"id": 1},
            authorize=True, target="team")
        return [plan, sent]

    def test_delivery_audit_recounts_sent_plan_only(self):
        out = review.audit_delivery(self._deliveries())
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        self.assertEqual(out["receipt"]["sent_recounted"], 1)
        self.assertEqual(out["receipt"]["plan_only_recounted"], 1)
        self.assertEqual(out["receipt"]["critical"], 0)
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])

    def test_delivery_audit_duplicate_key_counted(self):
        plan = self._deliveries()[0]
        out = review.audit_delivery([plan, plan])
        self.assertEqual(
            out["receipt"]["duplicate_delivery_keys"], 1)
        self.assertIn("duplicate_delivery_key",
                      [f["kind"] for f in out["findings"]])

    def test_delivery_audit_forgery_critical(self):
        forged = json.loads(json.dumps(self._deliveries()[0]))
        forged["receipt"]["external_send_claimed"] = True
        forged["receipt"]["fixed_claimed"] = True
        out = review.audit_delivery([forged])
        kinds = [f["kind"] for f in out["findings"]]
        self.assertIn("external_send_claimed", kinds)
        self.assertIn("fixed_claimed", kinds)
        self.assertGreater(out["receipt"]["critical"], 0)
        self.assertFalse(out["gating_authorized"])

    def test_delivery_watch_sealed_thresholds(self):
        clean = review.watch_delivery(self._deliveries())
        self.assertEqual(clean["events"][0]["kind"],
                         "within_thresholds")
        plan = self._deliveries()[0]
        dirty = review.watch_delivery([plan, plan])
        self.assertIn("duplicate_delivery_keys_over_threshold",
                      [e["kind"] for e in dirty["events"]])
        self.assertFalse(dirty["receipt"]["fixed_claimed"])

    def test_delivery_audit_plain_words_status_caps(self):
        out = review.code_review(
            query="audit delivery of these review receipts",
            receipts=json.dumps(self._deliveries()))
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        status = review.code_review(action="status")
        self.assertIn("delivery_audit", status["actions"])
        self.assertIn("delivery_watch", status["actions"])
        many = [{"receipt": {}}] * (review.MAX_RECEIPTS + 1)
        self.assertFalse(review.audit_delivery(many)["ok"])


class AuditDeliveryTests(unittest.TestCase):
    def _deliveries(self):
        return DeliveryAuditWatchTests()._deliveries()

    def test_deliver_audit_plan_only_summary(self):
        out = review.deliver_audit(self._deliveries())
        self.assertTrue(out["ok"])
        self.assertEqual(out["envelope"]["deliveries"], 2)
        self.assertEqual(out["envelope"]["sent_recounted"], 1)
        self.assertTrue(out["envelope"]["summary_only"])
        self.assertEqual(out["envelope"]["inline_comments"], [])
        self.assertFalse(out["receipt"]["sent_via_injected_sender"])
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])

    def test_deliver_audit_injected_sender_strict_bool(self):
        calls = []
        out = review.deliver_audit(
            self._deliveries(),
            sender=lambda env: calls.append(env), authorize=1)
        self.assertEqual(calls, [])
        out = review.deliver_audit(
            self._deliveries(),
            sender=lambda env: calls.append(env) or {"id": 2},
            authorize=True, target="team")
        self.assertEqual(len(calls), 1)
        self.assertTrue(out["receipt"]["sent_via_injected_sender"])
        self.assertFalse(out["external_send_claimed"])

    def test_deliver_audit_dirty_advisory_not_gate(self):
        plan = self._deliveries()[0]
        out = review.deliver_audit([plan, plan])
        self.assertIn("duplicate_delivery_keys_over_threshold",
                      out["envelope"]["events"])
        self.assertTrue(out["envelope"]["advisory_only"])
        self.assertFalse(out["envelope"]["gating_authorized"])

    def test_deliver_audit_verify_forgery_refused(self):
        out = review.deliver_audit(self._deliveries())
        self.assertTrue(
            review.verify_audit_delivery(out)["verified"])
        forged = json.loads(json.dumps(out))
        forged["receipt"]["external_send_claimed"] = True
        bad = review.verify_audit_delivery(forged)
        self.assertFalse(bad["ok"])
        self.assertIn("external_send_claimed", bad["findings"])

    def test_deliver_audit_plain_words_status_caps(self):
        out = review.code_review(
            query="deliver audit of these review receipts",
            receipts=json.dumps(self._deliveries()))
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        status = review.code_review(action="status")
        self.assertIn("deliver_audit", status["actions"])
        self.assertIn("deliver_audit_verify", status["actions"])
        many = [{"receipt": {}}] * (review.MAX_RECEIPTS + 1)
        self.assertFalse(review.deliver_audit(many)["ok"])


class DeliverySummaryAuditTests(unittest.TestCase):
    def _summaries(self):
        deliveries = DeliveryAuditWatchTests()._deliveries()
        return [review.deliver_audit(deliveries),
                review.deliver_audit(
                    deliveries, sender=lambda env: {"id": 3},
                    authorize=True, target="team")]

    def test_audit_delivery_summary_recount(self):
        out = review.audit_delivery_summary(self._summaries())
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["summaries"], 2)
        self.assertEqual(out["receipt"]["sent_recounted"], 1)
        self.assertEqual(
            out["receipt"]["plan_only_recounted"], 1)
        self.assertEqual(out["receipt"]["sent_unknown"], 0)
        self.assertEqual(out["receipt"]["deliveries_total"], 4)
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])

    def test_audit_delivery_summary_duplicates_forgery(self):
        one = self._summaries()[0]
        out = review.audit_delivery_summary([one, one])
        self.assertEqual(
            out["receipt"]["duplicate_delivery_keys"], 1)
        forged = json.loads(json.dumps(one))
        forged["receipt"]["gating_authorized"] = True
        bad = review.audit_delivery_summary([forged])
        self.assertGreaterEqual(bad["receipt"]["critical"], 1)
        self.assertIn("gating_claimed",
                      [f["kind"] for f in bad["findings"]])

    def test_audit_delivery_summary_envelope_mismatch(self):
        one = json.loads(json.dumps(self._summaries()[0]))
        one["envelope"]["critical"] = 99
        out = review.audit_delivery_summary([one])
        self.assertIn("envelope_delivery_key_mismatch",
                      [f["kind"] for f in out["findings"]])

    def test_watch_delivery_summary_thresholds(self):
        clean = review.watch_delivery_summary(self._summaries())
        self.assertEqual(clean["events"][0]["kind"],
                         "within_thresholds")
        one = self._summaries()[0]
        dirty = review.watch_delivery_summary([one, one])
        self.assertIn("duplicate_delivery_keys_over_threshold",
                      [e["kind"] for e in dirty["events"]])
        self.assertFalse(dirty["receipt"]["fixed_claimed"])
        self.assertFalse(dirty["receipt"]["gating_authorized"])

    def test_delivery_summary_plain_words_status_caps(self):
        out = review.code_review(
            query="audit the delivery summary",
            receipts=json.dumps(self._summaries()))
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["summaries"], 2)
        status = review.code_review(action="status")
        self.assertIn("delivery_summary_audit",
                      status["actions"])
        self.assertIn("delivery_summary_watch",
                      status["actions"])
        many = [{"receipt": {}}] * (review.MAX_RECEIPTS + 1)
        self.assertFalse(
            review.audit_delivery_summary(many)["ok"])


class DeliverDeliverySummaryTests(unittest.TestCase):
    def _summaries(self):
        return DeliverySummaryAuditTests()._summaries()

    def test_deliver_summary_plan_only(self):
        out = review.deliver_delivery_summary(self._summaries())
        self.assertTrue(out["ok"])
        self.assertEqual(out["envelope"]["summaries"], 2)
        self.assertEqual(out["envelope"]["sent_recounted"], 1)
        self.assertEqual(out["envelope"]["deliveries_total"], 4)
        self.assertTrue(out["envelope"]["summary_only"])
        self.assertEqual(out["envelope"]["inline_comments"], [])
        self.assertFalse(out["receipt"]["sent_via_injected_sender"])
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])

    def test_deliver_summary_injected_sender_strict_bool(self):
        calls = []
        out = review.deliver_delivery_summary(
            self._summaries(),
            sender=lambda env: calls.append(env), authorize="yes")
        self.assertEqual(calls, [])
        out = review.deliver_delivery_summary(
            self._summaries(),
            sender=lambda env: calls.append(env) or {"id": 4},
            authorize=True, target="team")
        self.assertEqual(len(calls), 1)
        self.assertTrue(out["receipt"]["sent_via_injected_sender"])
        self.assertFalse(out["external_send_claimed"])

    def test_deliver_summary_dirty_advisory_not_gate(self):
        one = self._summaries()[0]
        out = review.deliver_delivery_summary([one, one])
        self.assertIn("duplicate_delivery_keys_over_threshold",
                      out["envelope"]["events"])
        self.assertTrue(out["envelope"]["advisory_only"])
        self.assertFalse(out["envelope"]["gating_authorized"])

    def test_deliver_summary_verify_forgery_refused(self):
        out = review.deliver_delivery_summary(self._summaries())
        self.assertTrue(review.verify_delivery_summary_delivery(
            out)["verified"])
        forged = json.loads(json.dumps(out))
        forged["receipt"]["gating_authorized"] = True
        bad = review.verify_delivery_summary_delivery(forged)
        self.assertFalse(bad["ok"])
        self.assertIn("gating_claimed", bad["findings"])

    def test_deliver_summary_plain_words_status_caps(self):
        out = review.code_review(
            query="deliver the delivery summary",
            receipts=json.dumps(self._summaries()))
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["summaries"], 2)
        status = review.code_review(action="status")
        self.assertIn("deliver_delivery_summary",
                      status["actions"])
        self.assertIn("deliver_delivery_summary_verify",
                      status["actions"])
        many = [{"receipt": {}}] * (review.MAX_RECEIPTS + 1)
        self.assertFalse(
            review.deliver_delivery_summary(many)["ok"])

class SummaryDeliveryAuditTests(unittest.TestCase):
    def _deliveries(self):
        summaries = DeliverySummaryAuditTests()._summaries()
        return [review.deliver_delivery_summary(summaries),
                review.deliver_delivery_summary(
                    summaries, sender=lambda env: {"id": 5},
                    authorize=True, target="team")]

    def test_audit_summary_delivery_recount(self):
        out = review.audit_summary_delivery(self._deliveries())
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        self.assertEqual(out["receipt"]["sent_recounted"], 1)
        self.assertEqual(
            out["receipt"]["plan_only_recounted"], 1)
        self.assertEqual(out["receipt"]["sent_unknown"], 0)
        self.assertEqual(out["receipt"]["summaries_total"], 4)
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])

    def test_audit_summary_delivery_duplicates_forgery(self):
        one = self._deliveries()[0]
        out = review.audit_summary_delivery([one, one])
        self.assertEqual(
            out["receipt"]["duplicate_delivery_keys"], 1)
        forged = json.loads(json.dumps(one))
        forged["receipt"]["gating_authorized"] = True
        bad = review.audit_summary_delivery([forged])
        self.assertGreaterEqual(bad["receipt"]["critical"], 1)
        self.assertIn("gating_claimed",
                      [f["kind"] for f in bad["findings"]])

    def test_audit_summary_delivery_envelope_mismatch(self):
        one = json.loads(json.dumps(self._deliveries()[0]))
        one["envelope"]["critical"] = 99
        out = review.audit_summary_delivery([one])
        self.assertIn("envelope_delivery_key_mismatch",
                      [f["kind"] for f in out["findings"]])

    def test_watch_summary_delivery_thresholds(self):
        clean = review.watch_summary_delivery(self._deliveries())
        self.assertEqual(clean["events"][0]["kind"],
                         "within_thresholds")
        one = self._deliveries()[0]
        dirty = review.watch_summary_delivery([one, one])
        self.assertIn("duplicate_delivery_keys_over_threshold",
                      [e["kind"] for e in dirty["events"]])
        self.assertFalse(dirty["receipt"]["fixed_claimed"])
        self.assertFalse(dirty["receipt"]["gating_authorized"])

    def test_summary_delivery_plain_words_status_caps(self):
        out = review.code_review(
            query="audit the summary delivery",
            receipts=json.dumps(self._deliveries()))
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        status = review.code_review(action="status")
        self.assertIn("summary_delivery_audit",
                      status["actions"])
        self.assertIn("summary_delivery_watch",
                      status["actions"])
        many = [{"receipt": {}}] * (review.MAX_RECEIPTS + 1)
        self.assertFalse(
            review.audit_summary_delivery(many)["ok"])

class SummaryDeliveryAuditDeliveryTests(unittest.TestCase):
    def _deliveries(self):
        return SummaryDeliveryAuditTests()._deliveries()

    def test_deliver_audit_plan_only_named(self):
        out = review.deliver_summary_delivery_audit(
            self._deliveries())
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        self.assertFalse(
            out["receipt"]["sent_via_injected_sender"])
        self.assertEqual(out["receipt"]["send_reason"],
                         "no_sender_injected_plan_only")
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
        self.assertEqual(out["envelope"]["inline_comments"], [])

    def test_deliver_audit_injected_sender_once(self):
        seen = []
        out = review.deliver_summary_delivery_audit(
            self._deliveries(),
            sender=lambda env: seen.append(env) or {"id": 9},
            authorize=True, target="team")
        self.assertEqual(len(seen), 1)
        self.assertTrue(out["receipt"]["sent_via_injected_sender"])
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertIsInstance(
            out["receipt"]["sender_receipt_sha256"], str)

    def test_deliver_audit_strict_bool_and_callable(self):
        for authorize, sender in ((1, lambda env: {}),
                                  ("yes", lambda env: {}),
                                  (True, "not-callable")):
            out = review.deliver_summary_delivery_audit(
                self._deliveries(), sender=sender,
                authorize=authorize)
            self.assertFalse(
                out["receipt"]["sent_via_injected_sender"])

    def test_deliver_audit_verify_forgery_refused(self):
        out = review.deliver_summary_delivery_audit(
            self._deliveries())
        self.assertTrue(
            review.verify_summary_delivery_audit_delivery(
                out)["verified"])
        forged = json.loads(json.dumps(out))
        forged["receipt"]["external_send_claimed"] = True
        bad = review.verify_summary_delivery_audit_delivery(
            forged)
        self.assertFalse(bad["ok"])
        self.assertIn("external_send_claimed", bad["findings"])

    def test_deliver_audit_plain_words_status_caps(self):
        out = review.code_review(
            query="deliver the summary delivery audit",
            receipts=json.dumps(self._deliveries()))
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        status = review.code_review(action="status")
        self.assertIn("deliver_summary_delivery_audit",
                      status["actions"])
        self.assertIn("deliver_summary_delivery_audit_verify",
                      status["actions"])
        many = [{"receipt": {}}] * (review.MAX_RECEIPTS + 1)
        self.assertFalse(
            review.deliver_summary_delivery_audit(many)["ok"])

class SummaryDeliveryAuditDeliveryAuditTests(unittest.TestCase):
    def _audit_deliveries(self):
        base = SummaryDeliveryAuditTests()._deliveries()
        return [
            review.deliver_summary_delivery_audit(base),
            review.deliver_summary_delivery_audit(
                base, sender=lambda env: {"id": 1},
                authorize=True, target="team")]

    def test_audit_recount_clean(self):
        out = review.audit_summary_delivery_audit_delivery(
            self._audit_deliveries())
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        self.assertEqual(out["receipt"]["sent_recounted"], 1)
        self.assertEqual(
            out["receipt"]["plan_only_recounted"], 1)
        self.assertEqual(out["receipt"]["critical"], 0)
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])

    def test_audit_duplicate_and_forgery_critical(self):
        one = self._audit_deliveries()[0]
        dup = review.audit_summary_delivery_audit_delivery(
            [one, one])
        self.assertIn("duplicate_delivery_key",
                      [f["kind"] for f in dup["findings"]])
        forged = json.loads(json.dumps(one))
        forged["receipt"]["gating_authorized"] = True
        bad = review.audit_summary_delivery_audit_delivery(
            [forged])
        self.assertIn("gating_claimed",
                      [f["kind"] for f in bad["findings"]])

    def test_audit_envelope_mismatch(self):
        one = json.loads(json.dumps(self._audit_deliveries()[0]))
        one["envelope"]["critical"] = 99
        out = review.audit_summary_delivery_audit_delivery([one])
        self.assertIn("envelope_delivery_key_mismatch",
                      [f["kind"] for f in out["findings"]])

    def test_watch_thresholds(self):
        clean = review.watch_summary_delivery_audit_delivery(
            self._audit_deliveries())
        self.assertEqual(clean["events"][0]["kind"],
                         "within_thresholds")
        one = self._audit_deliveries()[0]
        dirty = review.watch_summary_delivery_audit_delivery(
            [one, one])
        self.assertIn("duplicate_delivery_keys_over_threshold",
                      [e["kind"] for e in dirty["events"]])
        self.assertFalse(dirty["receipt"]["fixed_claimed"])
        self.assertFalse(dirty["receipt"]["gating_authorized"])

    def test_plain_words_status_caps(self):
        out = review.code_review(
            query="audit the summary delivery audit delivery",
            receipts=json.dumps(self._audit_deliveries()))
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        status = review.code_review(action="status")
        self.assertIn("summary_delivery_audit_delivery_audit",
                      status["actions"])
        self.assertIn("summary_delivery_audit_delivery_watch",
                      status["actions"])
        many = [{"receipt": {}}] * (review.MAX_RECEIPTS + 1)
        self.assertFalse(
            review.audit_summary_delivery_audit_delivery(
                many)["ok"])


class SummaryDeliveryAuditDeliveryAuditDeliveryTests(
        unittest.TestCase):
    def _audit_deliveries(self):
        return SummaryDeliveryAuditDeliveryAuditTests(
            )._audit_deliveries()

    def test_deliver_plan_only_named(self):
        out = review.deliver_summary_delivery_audit_delivery_audit(
            self._audit_deliveries())
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        self.assertFalse(
            out["receipt"]["sent_via_injected_sender"])
        self.assertEqual(out["receipt"]["send_reason"],
                         "no_sender_injected_plan_only")
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
        self.assertEqual(out["envelope"]["inline_comments"], [])

    def test_deliver_injected_sender_once(self):
        seen = []
        out = review.deliver_summary_delivery_audit_delivery_audit(
            self._audit_deliveries(),
            sender=lambda env: seen.append(env) or {"id": 9},
            authorize=True, target="team")
        self.assertEqual(len(seen), 1)
        self.assertTrue(out["receipt"]["sent_via_injected_sender"])
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertIsInstance(
            out["receipt"]["sender_receipt_sha256"], str)

    def test_deliver_strict_bool_and_callable(self):
        for authorize, sender in ((1, lambda env: {}),
                                  ("yes", lambda env: {}),
                                  (True, "not-callable")):
            out = review.\
                deliver_summary_delivery_audit_delivery_audit(
                    self._audit_deliveries(), sender=sender,
                    authorize=authorize)
            self.assertFalse(
                out["receipt"]["sent_via_injected_sender"])

    def test_deliver_verify_forgery_refused(self):
        out = review.deliver_summary_delivery_audit_delivery_audit(
            self._audit_deliveries())
        self.assertTrue(review.
            verify_summary_delivery_audit_delivery_audit_delivery(
                out)["verified"])
        forged = json.loads(json.dumps(out))
        forged["receipt"]["gating_authorized"] = True
        bad = review.\
            verify_summary_delivery_audit_delivery_audit_delivery(
                forged)
        self.assertFalse(bad["ok"])
        self.assertIn("gating_claimed", bad["findings"])

    def test_deliver_plain_words_status_caps(self):
        out = review.code_review(
            query="deliver the summary delivery audit delivery",
            receipts=json.dumps(self._audit_deliveries()))
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        status = review.code_review(action="status")
        self.assertIn(
            "deliver_summary_delivery_audit_delivery_audit",
            status["actions"])
        self.assertIn(
            "deliver_summary_delivery_audit_delivery_audit_verify",
            status["actions"])
        many = [{"receipt": {}}] * (review.MAX_RECEIPTS + 1)
        self.assertFalse(review.
            deliver_summary_delivery_audit_delivery_audit(
                many)["ok"])


class SummaryDeliveryAuditDeliveryAuditDeliveryAuditTests(
        unittest.TestCase):
    def _deliveries(self):
        base = SummaryDeliveryAuditDeliveryAuditTests(
            )._audit_deliveries()
        return [
            review.deliver_summary_delivery_audit_delivery_audit(
                base),
            review.deliver_summary_delivery_audit_delivery_audit(
                base, sender=lambda env: {"id": 1},
                authorize=True, target="team")]

    def test_audit_recount_clean(self):
        out = review.\
            audit_summary_delivery_audit_delivery_audit_delivery(
                self._deliveries())
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        self.assertEqual(out["receipt"]["sent_recounted"], 1)
        self.assertEqual(
            out["receipt"]["plan_only_recounted"], 1)
        self.assertEqual(out["receipt"]["critical"], 0)
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])

    def test_audit_duplicate_and_forgery_critical(self):
        one = self._deliveries()[0]
        dup = review.\
            audit_summary_delivery_audit_delivery_audit_delivery(
                [one, one])
        self.assertIn("duplicate_delivery_key",
                      [f["kind"] for f in dup["findings"]])
        forged = json.loads(json.dumps(one))
        forged["receipt"]["gating_authorized"] = True
        bad = review.\
            audit_summary_delivery_audit_delivery_audit_delivery(
                [forged])
        self.assertIn("gating_claimed",
                      [f["kind"] for f in bad["findings"]])

    def test_audit_envelope_mismatch(self):
        one = json.loads(json.dumps(self._deliveries()[0]))
        one["envelope"]["critical"] = 99
        out = review.\
            audit_summary_delivery_audit_delivery_audit_delivery(
                [one])
        self.assertIn("envelope_delivery_key_mismatch",
                      [f["kind"] for f in out["findings"]])

    def test_watch_thresholds(self):
        clean = review.\
            watch_summary_delivery_audit_delivery_audit_delivery(
                self._deliveries())
        self.assertEqual(clean["events"][0]["kind"],
                         "within_thresholds")
        one = self._deliveries()[0]
        dirty = review.\
            watch_summary_delivery_audit_delivery_audit_delivery(
                [one, one])
        self.assertIn("duplicate_delivery_keys_over_threshold",
                      [e["kind"] for e in dirty["events"]])
        self.assertFalse(dirty["receipt"]["fixed_claimed"])
        self.assertFalse(dirty["receipt"]["gating_authorized"])
        self.assertFalse(
            dirty["receipt"]["external_send_claimed"])

    def test_plain_words_status_caps(self):
        out = review.code_review(
            query="audit the summary delivery audit delivery audit",
            receipts=json.dumps(self._deliveries()))
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        status = review.code_review(action="status")
        self.assertIn("summary_delivery_audit_delivery_audit_delivery_audit", status["actions"])
        self.assertIn("summary_delivery_audit_delivery_audit_delivery_watch", status["actions"])
        many = [{"receipt": {}}] * (review.MAX_RECEIPTS + 1)
        self.assertFalse(review.
            audit_summary_delivery_audit_delivery_audit_delivery(
                many)["ok"])


class SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryTests(
        unittest.TestCase):
    def _deliveries(self):
        return SummaryDeliveryAuditDeliveryAuditDeliveryAuditTests(
            )._deliveries()

    def test_deliver_plan_only_named(self):
        out = review.\
            deliver_summary_delivery_audit_delivery_audit_delivery(
                self._deliveries())
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        self.assertFalse(
            out["receipt"]["sent_via_injected_sender"])
        self.assertEqual(out["receipt"]["send_reason"],
                         "no_sender_injected_plan_only")
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
        self.assertEqual(out["envelope"]["inline_comments"], [])

    def test_deliver_injected_sender_once(self):
        seen = []
        out = review.\
            deliver_summary_delivery_audit_delivery_audit_delivery(
                self._deliveries(),
                sender=lambda env: seen.append(env) or {"id": 9},
                authorize=True, target="team")
        self.assertEqual(len(seen), 1)
        self.assertTrue(out["receipt"]["sent_via_injected_sender"])
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertIsInstance(
            out["receipt"]["sender_receipt_sha256"], str)

    def test_deliver_strict_bool_and_callable(self):
        for authorize, sender in ((1, lambda env: {}),
                                  ("yes", lambda env: {}),
                                  (True, "not-callable")):
            out = review.\
                deliver_summary_delivery_audit_delivery_audit_delivery(
                    self._deliveries(), sender=sender,
                    authorize=authorize)
            self.assertFalse(
                out["receipt"]["sent_via_injected_sender"])

    def test_deliver_verify_forgery_refused(self):
        out = review.\
            deliver_summary_delivery_audit_delivery_audit_delivery(
                self._deliveries())
        self.assertTrue(review.
            verify_summary_delivery_audit_delivery_audit_delivery_delivery(
                out)["verified"])
        forged = json.loads(json.dumps(out))
        forged["receipt"]["gating_authorized"] = True
        bad = review.\
            verify_summary_delivery_audit_delivery_audit_delivery_delivery(
                forged)
        self.assertFalse(bad["ok"])
        self.assertIn("gating_claimed", bad["findings"])

    def test_deliver_plain_words_status_caps(self):
        out = review.code_review(
            query="deliver the summary delivery audit delivery audit",
            receipts=json.dumps(self._deliveries()))
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        status = review.code_review(action="status")
        self.assertIn(
            "deliver_summary_delivery_audit_delivery_audit_delivery",
            status["actions"])
        self.assertIn(
            "deliver_summary_delivery_audit_delivery_audit_delivery_verify",
            status["actions"])
        many = [{"receipt": {}}] * (review.MAX_RECEIPTS + 1)
        self.assertFalse(review.
            deliver_summary_delivery_audit_delivery_audit_delivery(
                many)["ok"])


class SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryAuditTests(
        unittest.TestCase):
    def _deliveries(self):
        base = SummaryDeliveryAuditDeliveryAuditDeliveryAuditTests(
            )._deliveries()
        return [
            review.\
            deliver_summary_delivery_audit_delivery_audit_delivery(
                base),
            review.\
            deliver_summary_delivery_audit_delivery_audit_delivery(
                base, sender=lambda env: {"id": 1},
                authorize=True, target="team")]

    def test_audit_recount_clean(self):
        out = review.\
            audit_summary_delivery_audit_delivery_audit_delivery_delivery(
                self._deliveries())
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        self.assertEqual(out["receipt"]["sent_recounted"], 1)
        self.assertEqual(
            out["receipt"]["plan_only_recounted"], 1)
        self.assertEqual(out["receipt"]["critical"], 0)
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])

    def test_audit_duplicate_and_forgery_critical(self):
        one = self._deliveries()[0]
        dup = review.\
            audit_summary_delivery_audit_delivery_audit_delivery_delivery(
                [one, one])
        self.assertIn("duplicate_delivery_key",
                      [f["kind"] for f in dup["findings"]])
        forged = json.loads(json.dumps(one))
        forged["receipt"]["gating_authorized"] = True
        bad = review.\
            audit_summary_delivery_audit_delivery_audit_delivery_delivery(
                [forged])
        self.assertIn("gating_claimed",
                      [f["kind"] for f in bad["findings"]])

    def test_audit_envelope_mismatch(self):
        one = json.loads(json.dumps(self._deliveries()[0]))
        one["envelope"]["critical"] = 99
        out = review.\
            audit_summary_delivery_audit_delivery_audit_delivery_delivery(
                [one])
        self.assertIn("envelope_delivery_key_mismatch",
                      [f["kind"] for f in out["findings"]])

    def test_watch_thresholds(self):
        clean = review.\
            watch_summary_delivery_audit_delivery_audit_delivery_delivery(
                self._deliveries())
        self.assertEqual(clean["events"][0]["kind"],
                         "within_thresholds")
        one = self._deliveries()[0]
        dirty = review.\
            watch_summary_delivery_audit_delivery_audit_delivery_delivery(
                [one, one])
        self.assertIn("duplicate_delivery_keys_over_threshold",
                      [e["kind"] for e in dirty["events"]])
        self.assertFalse(dirty["receipt"]["fixed_claimed"])
        self.assertFalse(dirty["receipt"]["gating_authorized"])
        self.assertFalse(
            dirty["receipt"]["external_send_claimed"])

    def test_plain_words_status_caps(self):
        out = review.code_review(
            query="audit the summary delivery audit delivery "
                  "audit delivery",
            receipts=json.dumps(self._deliveries()))
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        status = review.code_review(action="status")
        self.assertIn(
            "summary_delivery_audit_delivery_audit_delivery_"
            "delivery_audit", status["actions"])
        self.assertIn(
            "summary_delivery_audit_delivery_audit_delivery_"
            "delivery_watch", status["actions"])
        many = [{"receipt": {}}] * (review.MAX_RECEIPTS + 1)
        self.assertFalse(review.
            audit_summary_delivery_audit_delivery_audit_delivery_delivery(
                many)["ok"])


class SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryTests(
        unittest.TestCase):
    def _deliveries(self):
        return SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryAuditTests(
            )._deliveries()

    def test_deliver_plan_only_named(self):
        out = review.\
            deliver_summary_delivery_audit_delivery_audit_delivery_delivery(
                self._deliveries())
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        self.assertFalse(
            out["receipt"]["sent_via_injected_sender"])
        self.assertEqual(out["receipt"]["send_reason"],
                         "no_sender_injected_plan_only")
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
        self.assertEqual(out["envelope"]["inline_comments"], [])

    def test_deliver_injected_sender_once(self):
        seen = []
        out = review.\
            deliver_summary_delivery_audit_delivery_audit_delivery_delivery(
                self._deliveries(),
                sender=lambda env: seen.append(env) or {"id": 9},
                authorize=True, target="team")
        self.assertEqual(len(seen), 1)
        self.assertTrue(out["receipt"]["sent_via_injected_sender"])
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertIsInstance(
            out["receipt"]["sender_receipt_sha256"], str)

    def test_deliver_strict_bool_and_callable(self):
        for authorize, sender in ((1, lambda env: {}),
                                  ("yes", lambda env: {}),
                                  (True, "not-callable")):
            out = review.\
                deliver_summary_delivery_audit_delivery_audit_delivery_delivery(
                    self._deliveries(), sender=sender,
                    authorize=authorize)
            self.assertFalse(
                out["receipt"]["sent_via_injected_sender"])

    def test_deliver_verify_forgery_refused(self):
        out = review.\
            deliver_summary_delivery_audit_delivery_audit_delivery_delivery(
                self._deliveries())
        self.assertTrue(review.
            verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery(
                out)["verified"])
        forged = json.loads(json.dumps(out))
        forged["receipt"]["gating_authorized"] = True
        bad = review.\
            verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery(
                forged)
        self.assertFalse(bad["ok"])
        self.assertIn("gating_claimed", bad["findings"])

    def test_deliver_plain_words_status_caps(self):
        out = review.code_review(
            query="deliver the summary delivery audit delivery "
                  "audit delivery",
            receipts=json.dumps(self._deliveries()))
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        status = review.code_review(action="status")
        self.assertIn(
            "deliver_summary_delivery_audit_delivery_audit_"
            "delivery_delivery", status["actions"])
        self.assertIn(
            "deliver_summary_delivery_audit_delivery_audit_"
            "delivery_delivery_verify", status["actions"])
        many = [{"receipt": {}}] * (review.MAX_RECEIPTS + 1)
        self.assertFalse(review.
            deliver_summary_delivery_audit_delivery_audit_delivery_delivery(
                many)["ok"])


class SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryAuditTests(
        unittest.TestCase):
    def _deliveries(self):
        base = SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryTests(
            )._deliveries()
        return [
            review.\
            deliver_summary_delivery_audit_delivery_audit_delivery_delivery(
                base),
            review.\
            deliver_summary_delivery_audit_delivery_audit_delivery_delivery(
                base, sender=lambda env: {"id": 1},
                authorize=True, target="team")]

    def test_audit_recount_clean(self):
        out = review.\
            audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery(
                self._deliveries())
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        self.assertEqual(out["receipt"]["sent_recounted"], 1)
        self.assertEqual(
            out["receipt"]["plan_only_recounted"], 1)
        self.assertEqual(out["receipt"]["critical"], 0)
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])

    def test_audit_duplicate_and_forgery_critical(self):
        one = self._deliveries()[0]
        dup = review.\
            audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery(
                [one, one])
        self.assertIn("duplicate_delivery_key",
                      [f["kind"] for f in dup["findings"]])
        forged = json.loads(json.dumps(one))
        forged["receipt"]["gating_authorized"] = True
        bad = review.\
            audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery(
                [forged])
        self.assertIn("gating_claimed",
                      [f["kind"] for f in bad["findings"]])

    def test_audit_envelope_mismatch(self):
        one = json.loads(json.dumps(self._deliveries()[0]))
        one["envelope"]["critical"] = 99
        out = review.\
            audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery(
                [one])
        self.assertIn("envelope_delivery_key_mismatch",
                      [f["kind"] for f in out["findings"]])

    def test_watch_thresholds(self):
        clean = review.\
            watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery(
                self._deliveries())
        self.assertEqual(clean["events"][0]["kind"],
                         "within_thresholds")
        one = self._deliveries()[0]
        dirty = review.\
            watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery(
                [one, one])
        self.assertIn("duplicate_delivery_keys_over_threshold",
                      [e["kind"] for e in dirty["events"]])
        self.assertFalse(dirty["receipt"]["fixed_claimed"])
        self.assertFalse(dirty["receipt"]["gating_authorized"])
        self.assertFalse(
            dirty["receipt"]["external_send_claimed"])

    def test_plain_words_status_caps(self):
        out = review.code_review(
            query="audit the summary delivery audit delivery "
                  "audit delivery delivery",
            receipts=json.dumps(self._deliveries()))
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        status = review.code_review(action="status")
        self.assertIn(
            "summary_delivery_audit_delivery_audit_delivery_"
            "delivery_delivery_audit", status["actions"])
        self.assertIn(
            "summary_delivery_audit_delivery_audit_delivery_"
            "delivery_delivery_watch", status["actions"])
        many = [{"receipt": {}}] * (review.MAX_RECEIPTS + 1)
        self.assertFalse(review.
            audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery(
                many)["ok"])


class SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryTests(
        unittest.TestCase):
    def _deliveries(self):
        base = SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryAuditTests(
            )._deliveries()
        return [
            review.\
            deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery(
                base),
            review.\
            deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery(
                base, sender=lambda env: {"id": 1},
                authorize=True, target="team")]

    def test_plan_only_named_no_external(self):
        out = self._deliveries()[0]
        self.assertTrue(out["ok"])
        self.assertFalse(
            out["receipt"]["sent_via_injected_sender"])
        self.assertEqual(out["receipt"]["send_reason"],
                         "no_sender_injected_plan_only")
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
        self.assertEqual(out["envelope"]["inline_comments"], [])

    def test_injected_sender_once_strict_bool(self):
        calls = []
        out = review.\
            deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery(
                SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryAuditTests(
                    )._deliveries(),
                sender=lambda env: calls.append(env) or {"id": 2},
                authorize=True, target="team")
        self.assertEqual(len(calls), 1)
        self.assertTrue(out["receipt"]["sent_via_injected_sender"])
        self.assertFalse(out["receipt"]["external_send_claimed"])
        refused = review.\
            deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery(
                SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryAuditTests(
                    )._deliveries(),
                sender=lambda env: {"id": 3}, authorize="yes")
        self.assertFalse(
            refused["receipt"]["sent_via_injected_sender"])

    def test_verify_forgery_refused(self):
        one = self._deliveries()[1]
        ok = review.\
            verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery(
                one["receipt"])
        self.assertTrue(ok["ok"])
        forged = json.loads(json.dumps(one["receipt"]))
        forged["gating_authorized"] = True
        bad = review.\
            verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery(
                forged)
        self.assertIn("gating_claimed", bad["findings"])

    def test_dirty_audit_advisory_not_gate(self):
        base = SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryAuditTests(
            )._deliveries()
        out = review.\
            deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery(
                [base[0], base[0]])
        self.assertTrue(out["ok"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertTrue(out["envelope"]["advisory_only"])

    def test_plain_words_status_caps(self):
        out = review.code_review(
            query="deliver the summary delivery audit delivery "
                  "audit delivery delivery",
            receipts=json.dumps(
                SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryAuditTests(
                    )._deliveries()))
        self.assertTrue(out["ok"])
        status = review.code_review(action="status")
        self.assertIn(
            "deliver_summary_delivery_audit_delivery_audit_"
            "delivery_delivery_delivery", status["actions"])
        many = [{"receipt": {}}] * (review.MAX_RECEIPTS + 1)
        self.assertFalse(review.
            deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery(
                many)["ok"])


class SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryAuditTests(
        unittest.TestCase):
    def _deliveries(self):
        base = SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryTests(
            )._deliveries()
        return [
            review.\
            deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery(
                base),
            review.\
            deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery(
                base, sender=lambda env: {"id": 1},
                authorize=True, target="team")]

    def test_audit_recount_clean(self):
        out = review.\
            audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery(
                self._deliveries())
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        self.assertEqual(out["receipt"]["sent_recounted"], 1)
        self.assertEqual(
            out["receipt"]["plan_only_recounted"], 1)
        self.assertEqual(out["receipt"]["critical"], 0)
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])

    def test_audit_duplicate_and_forgery_critical(self):
        one = self._deliveries()[0]
        dup = review.\
            audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery(
                [one, one])
        self.assertIn("duplicate_delivery_key",
                      [f["kind"] for f in dup["findings"]])
        forged = json.loads(json.dumps(one))
        forged["receipt"]["gating_authorized"] = True
        bad = review.\
            audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery(
                [forged])
        self.assertIn("gating_claimed",
                      [f["kind"] for f in bad["findings"]])

    def test_audit_envelope_mismatch(self):
        one = json.loads(json.dumps(self._deliveries()[0]))
        one["envelope"]["critical"] = 99
        out = review.\
            audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery(
                [one])
        self.assertIn("envelope_delivery_key_mismatch",
                      [f["kind"] for f in out["findings"]])

    def test_watch_thresholds(self):
        clean = review.\
            watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery(
                self._deliveries())
        self.assertEqual(clean["events"][0]["kind"],
                         "within_thresholds")
        one = self._deliveries()[0]
        dirty = review.\
            watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery(
                [one, one])
        self.assertIn("duplicate_delivery_keys_over_threshold",
                      [e["kind"] for e in dirty["events"]])
        self.assertFalse(dirty["receipt"]["fixed_claimed"])
        self.assertFalse(dirty["receipt"]["gating_authorized"])
        self.assertFalse(
            dirty["receipt"]["external_send_claimed"])

    def test_plain_words_status_caps(self):
        out = review.code_review(
            query="audit the summary delivery audit delivery "
                  "audit delivery delivery delivery",
            receipts=json.dumps(self._deliveries()))
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        status = review.code_review(action="status")
        self.assertIn(
            "summary_delivery_audit_delivery_audit_delivery_"
            "delivery_delivery_delivery_audit", status["actions"])
        self.assertIn(
            "summary_delivery_audit_delivery_audit_delivery_"
            "delivery_delivery_delivery_watch", status["actions"])
        many = [{"receipt": {}}] * (review.MAX_RECEIPTS + 1)
        self.assertFalse(review.
            audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery(
                many)["ok"])


class SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryTests(
        unittest.TestCase):
    def _deliveries(self):
        base = SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryAuditTests()._deliveries()
        return [
            review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery(base),
            review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery(
                base, sender=lambda env: {"id": 1},
                authorize=True, target="team")]

    def test_plan_only_named_no_external(self):
        out = self._deliveries()[0]
        self.assertTrue(out["ok"])
        self.assertFalse(out["receipt"]["sent_via_injected_sender"])
        self.assertEqual(out["receipt"]["send_reason"],
                         "no_sender_injected_plan_only")
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
        self.assertEqual(out["envelope"]["inline_comments"], [])

    def test_injected_sender_once_strict_bool(self):
        calls = []
        out = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery(
            SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryAuditTests()._deliveries(),
            sender=lambda env: calls.append(env) or {"id": 2},
            authorize=True, target="team")
        self.assertEqual(len(calls), 1)
        self.assertTrue(out["receipt"]["sent_via_injected_sender"])
        self.assertFalse(out["receipt"]["external_send_claimed"])
        refused = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery(
            SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryAuditTests()._deliveries(),
            sender=lambda env: {"id": 3}, authorize="yes")
        self.assertFalse(refused["receipt"]["sent_via_injected_sender"])
        noncallable = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery(
            SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryAuditTests()._deliveries(), sender="x", authorize=True)
        self.assertEqual(noncallable["receipt"]["send_reason"],
                         "sender_not_callable_plan_only")

    def test_verify_forgery_refused(self):
        one = self._deliveries()[1]
        self.assertTrue(review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery(one["receipt"])["ok"])
        via_action = review.code_review(
            action="deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_verify",
            receipts=json.dumps(one["receipt"]))
        self.assertTrue(via_action["ok"])
        forged = json.loads(json.dumps(one["receipt"]))
        forged["gating_authorized"] = True
        bad = review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery(forged)
        self.assertIn("gating_claimed", bad["findings"])

    def test_dirty_audit_advisory_not_gate(self):
        base = SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryAuditTests()._deliveries()
        out = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery([base[0], base[0]])
        self.assertTrue(out["ok"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertTrue(out["envelope"]["advisory_only"])

    def test_plain_words_status_caps(self):
        out = review.code_review(
            query="deliver the summary delivery audit delivery "
                  "audit delivery delivery delivery",
            receipts=json.dumps(SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryAuditTests()._deliveries()))
        self.assertTrue(out["ok"])
        status = review.code_review(action="status")
        self.assertIn("deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery", status["actions"])
        self.assertIn("deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_verify", status["actions"])
        many = [{"receipt": {}}] * (review.MAX_RECEIPTS + 1)
        self.assertFalse(review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery(many)["ok"])


class SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryAuditTests(
        unittest.TestCase):
    def _deliveries(self):
        base = SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryTests()._deliveries()
        return [review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery(base),
                review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery(base, sender=lambda env: {"id": 1},
                           authorize=True, target="team")]
    def test_audit_recount_clean(self):
        out = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery(self._deliveries())
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        self.assertEqual(out["receipt"]["sent_recounted"], 1)
        self.assertEqual(out["receipt"]["plan_only_recounted"], 1)
        self.assertEqual(out["receipt"]["critical"], 0)
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
    def test_audit_duplicate_and_forgery_critical(self):
        one = self._deliveries()[0]
        dup = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery([one, one])
        self.assertIn("duplicate_delivery_key", [f["kind"] for f in dup["findings"]])
        forged = json.loads(json.dumps(one)); forged["receipt"]["gating_authorized"] = True
        bad = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery([forged])
        self.assertIn("gating_claimed", [f["kind"] for f in bad["findings"]])
    def test_audit_envelope_mismatch(self):
        one = json.loads(json.dumps(self._deliveries()[0])); one["envelope"]["critical"] = 99
        out = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery([one])
        self.assertIn("envelope_delivery_key_mismatch", [f["kind"] for f in out["findings"]])
    def test_watch_thresholds(self):
        clean = review.watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery(self._deliveries())
        self.assertEqual(clean["events"][0]["kind"], "within_thresholds")
        one = self._deliveries()[0]; dirty = review.watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery([one, one])
        self.assertIn("duplicate_delivery_keys_over_threshold", [e["kind"] for e in dirty["events"]])
        self.assertFalse(dirty["receipt"]["fixed_claimed"])
        self.assertFalse(dirty["receipt"]["gating_authorized"])
        self.assertFalse(dirty["receipt"]["external_send_claimed"])
    def test_plain_words_status_caps(self):
        out = review.code_review(query="audit the summary delivery audit delivery audit delivery delivery delivery delivery",
                                 receipts=json.dumps(self._deliveries()))
        self.assertTrue(out["ok"]); self.assertEqual(out["receipt"]["deliveries"], 2)
        status = review.code_review(action="status")
        self.assertIn("summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_audit", status["actions"]); self.assertIn("summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_watch", status["actions"])
        many = [{"receipt": {}}] * (review.MAX_RECEIPTS + 1)
        self.assertFalse(review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery(many)["ok"])



class SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryTests(
        unittest.TestCase):
    def _deliveries(self):
        base = SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries()
        return [
            review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery(base),
            review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery(
                base, sender=lambda env: {"id": 1},
                authorize=True, target="team")]

    def test_plan_only_named_no_external(self):
        out = self._deliveries()[0]
        self.assertTrue(out["ok"])
        self.assertFalse(out["receipt"]["sent_via_injected_sender"])
        self.assertEqual(out["receipt"]["send_reason"],
                         "no_sender_injected_plan_only")
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
        self.assertEqual(out["envelope"]["inline_comments"], [])

    def test_injected_sender_once_strict_bool(self):
        calls = []
        out = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery(
            SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries(),
            sender=lambda env: calls.append(env) or {"id": 2},
            authorize=True, target="team")
        self.assertEqual(len(calls), 1)
        self.assertTrue(out["receipt"]["sent_via_injected_sender"])
        self.assertFalse(out["receipt"]["external_send_claimed"])
        refused = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery(
            SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries(),
            sender=lambda env: {"id": 3}, authorize="yes")
        self.assertFalse(refused["receipt"]["sent_via_injected_sender"])
        noncallable = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery(
            SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries(), sender="x", authorize=True)
        self.assertEqual(noncallable["receipt"]["send_reason"],
                         "sender_not_callable_plan_only")

    def test_verify_forgery_refused(self):
        one = self._deliveries()[1]
        self.assertTrue(review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery(one["receipt"])["ok"])
        via_action = review.code_review(
            action="deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_verify",
            receipts=json.dumps(one["receipt"]))
        self.assertTrue(via_action["ok"])
        forged = json.loads(json.dumps(one["receipt"]))
        forged["gating_authorized"] = True
        bad = review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery(forged)
        self.assertIn("gating_claimed", bad["findings"])

    def test_dirty_audit_advisory_not_gate(self):
        base = SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries()
        out = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery([base[0], base[0]])
        self.assertTrue(out["ok"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertTrue(out["envelope"]["advisory_only"])

    def test_plain_words_status_caps(self):
        out = review.code_review(
            query="deliver the summary delivery audit delivery audit delivery delivery delivery delivery",
            receipts=json.dumps(SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries()))
        self.assertTrue(out["ok"])
        status = review.code_review(action="status")
        self.assertIn("deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery", status["actions"])
        self.assertIn("deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_verify", status["actions"])
        many = [{"receipt": {}}] * (review.MAX_RECEIPTS + 1)
        self.assertFalse(review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery(many)["ok"])



class SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests(
        unittest.TestCase):
    def _deliveries(self):
        return SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryTests()._deliveries()
    def test_audit_recount_clean(self):
        out = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery(self._deliveries())
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        self.assertEqual(out["receipt"]["sent_recounted"], 1)
        self.assertEqual(out["receipt"]["plan_only_recounted"], 1)
        self.assertEqual(out["receipt"]["critical"], 0)
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
    def test_audit_duplicate_and_forgery_critical(self):
        one = self._deliveries()[0]
        dup = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery([one, one])
        self.assertIn("duplicate_delivery_key", [f["kind"] for f in dup["findings"]])
        forged = json.loads(json.dumps(one)); forged["receipt"]["gating_authorized"] = True
        bad = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery([forged])
        self.assertIn("gating_claimed", [f["kind"] for f in bad["findings"]])
        plan = json.loads(json.dumps(one)); plan["receipt"]["sender_receipt_sha256"] = "x"
        flagged = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery([plan])
        self.assertIn("plan_only_with_sender_receipt_hash", [f["kind"] for f in flagged["findings"]])
    def test_audit_envelope_mismatch(self):
        one = json.loads(json.dumps(self._deliveries()[0])); one["envelope"]["critical"] = 99
        out = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery([one])
        self.assertIn("envelope_delivery_key_mismatch", [f["kind"] for f in out["findings"]])
    def test_watch_thresholds(self):
        clean = review.watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery(self._deliveries())
        self.assertEqual(clean["events"][0]["kind"], "within_thresholds")
        one = self._deliveries()[0]; dirty = review.watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery([one, one])
        self.assertIn("duplicate_delivery_keys_over_threshold", [e["kind"] for e in dirty["events"]])
        self.assertFalse(dirty["receipt"]["fixed_claimed"])
        self.assertFalse(dirty["receipt"]["gating_authorized"])
        self.assertFalse(dirty["receipt"]["external_send_claimed"])
    def test_plain_words_status_caps(self):
        out = review.code_review(query="audit the summary delivery audit delivery audit delivery delivery delivery delivery delivery",
                                 receipts=json.dumps(self._deliveries()))
        self.assertTrue(out["ok"]); self.assertEqual(out["receipt"]["deliveries"], 2)
        status = review.code_review(action="status")
        self.assertIn("summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_audit", status["actions"]); self.assertIn("summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_watch", status["actions"])
        many = [{"receipt": {}}] * (review.MAX_RECEIPTS + 1)
        self.assertFalse(review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery(many)["ok"])



class SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryTests(
        unittest.TestCase):
    def _deliveries(self):
        base = SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries()
        return [
            review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery(base),
            review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery(
                base, sender=lambda env: {"id": 1},
                authorize=True, target="team")]

    def test_plan_only_named_no_external(self):
        out = self._deliveries()[0]
        self.assertTrue(out["ok"])
        self.assertFalse(out["receipt"]["sent_via_injected_sender"])
        self.assertEqual(out["receipt"]["send_reason"],
                         "no_sender_injected_plan_only")
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
        self.assertFalse(out["receipt"]["live"])
        self.assertTrue(out["receipt"]["fixture"])
        self.assertEqual(out["envelope"]["inline_comments"], [])
        self.assertTrue(out["envelope"]["summary_only"])

    def test_injected_sender_once_strict_bool(self):
        calls = []
        out = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery(
            SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries(),
            sender=lambda env: calls.append(env) or {"id": 2},
            authorize=True, target="team")
        self.assertEqual(len(calls), 1)
        self.assertTrue(out["receipt"]["sent_via_injected_sender"])
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
        refused = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery(
            SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries(),
            sender=lambda env: {"id": 3}, authorize="yes")
        self.assertFalse(refused["receipt"]["sent_via_injected_sender"])
        self.assertEqual(refused["receipt"]["send_reason"],
                         "not_authorized_strict_bool_true_required")
        noncallable = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery(
            SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries(), sender="x", authorize=True)
        self.assertEqual(noncallable["receipt"]["send_reason"],
                         "sender_not_callable_plan_only")

    def test_verify_forgery_refused(self):
        one = self._deliveries()[1]
        self.assertTrue(review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery(one["receipt"])["ok"])
        via_action = review.code_review(
            action="deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_verify",
            receipts=json.dumps(one["receipt"]))
        self.assertTrue(via_action["ok"])
        forged = json.loads(json.dumps(one["receipt"]))
        forged["gating_authorized"] = True
        bad = review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery(forged)
        self.assertIn("gating_claimed", bad["findings"])
        inline = json.loads(json.dumps(one["receipt"]))
        inline["inline_planned"] = 1
        self.assertIn("inline_planned_present",
                      review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery(inline)["findings"])
        no_hash = json.loads(json.dumps(one["receipt"]))
        no_hash["sender_receipt_sha256"] = None
        self.assertIn("sent_without_sender_receipt_hash",
                      review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery(no_hash)["findings"])
        plan = json.loads(json.dumps(self._deliveries()[0]["receipt"]))
        plan["sender_receipt_sha256"] = "x"
        self.assertIn("plan_only_with_sender_receipt_hash",
                      review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery(plan)["findings"])

    def test_dirty_audit_advisory_not_gate(self):
        base = SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries()
        out = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery([base[0], base[0]])
        self.assertTrue(out["ok"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertTrue(out["envelope"]["advisory_only"])

    def test_plain_words_status_caps(self):
        out = review.code_review(
            query="deliver the summary delivery audit delivery audit delivery delivery delivery delivery delivery",
            receipts=json.dumps(SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries()))
        self.assertTrue(out["ok"])
        status = review.code_review(action="status")
        self.assertIn("deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery", status["actions"])
        self.assertIn("deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_verify", status["actions"])
        many = [{"receipt": {}}] * (review.MAX_RECEIPTS + 1)
        self.assertFalse(review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery(many)["ok"])



class SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests(
        unittest.TestCase):
    def _deliveries(self):
        return SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryTests()._deliveries()

    def test_audit_recount_clean(self):
        out = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery(self._deliveries())
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        self.assertEqual(out["receipt"]["sent_recounted"], 1)
        self.assertEqual(out["receipt"]["plan_only_recounted"], 1)
        self.assertEqual(out["receipt"]["critical"], 0)
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
        self.assertFalse(out["receipt"]["live"])
        self.assertTrue(out["receipt"]["fixture"])

    def test_audit_duplicate_and_forgery_critical(self):
        one = self._deliveries()[0]
        dup = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery([one, one])
        self.assertIn("duplicate_delivery_key",
                      [f["kind"] for f in dup["findings"]])
        self.assertEqual(dup["receipt"]["duplicate_delivery_keys"], 1)
        for field, kind in (("gating_authorized", "gating_claimed"),
                            ("live", "live_claimed"),
                            ("external_send_claimed",
                             "external_send_claimed"),
                            ("fixed_claimed", "fixed_claimed")):
            forged = json.loads(json.dumps(one))
            forged["receipt"][field] = True
            bad = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery([forged])
            self.assertIn(kind, [f["kind"] for f in bad["findings"]])
            self.assertTrue(any(
                f["kind"] == kind and f["severity"] == "critical"
                for f in bad["findings"]))
        plan = json.loads(json.dumps(one))
        plan["receipt"]["sender_receipt_sha256"] = "x"
        flagged = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery([plan])
        self.assertIn("plan_only_with_sender_receipt_hash",
                      [f["kind"] for f in flagged["findings"]])

    def test_audit_envelope_mismatch_and_null_totals(self):
        one = json.loads(json.dumps(self._deliveries()[0]))
        one["envelope"]["critical"] = 99
        out = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery([one])
        self.assertIn("envelope_delivery_key_mismatch",
                      [f["kind"] for f in out["findings"]])
        self.assertTrue(any(
            f["kind"] == "envelope_delivery_key_mismatch"
            and f["severity"] == "critical" for f in out["findings"]))
        bare = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery([{"receipt": {
            "sent_via_injected_sender": False}}])
        self.assertIsNone(bare["receipt"]["deliveries_total"])
        self.assertIsNone(bare["receipt"]["events_total"])
        self.assertIsNone(bare["receipt"]["critical_total"])

    def test_watch_sealed_zero_thresholds(self):
        clean = review.watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery(self._deliveries())
        self.assertEqual(clean["events"][0]["kind"],
                         "within_thresholds")
        self.assertEqual(
            set(clean["receipt"]["thresholds"].values()), {0})
        one = self._deliveries()[0]
        dirty = review.watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery([one, one])
        self.assertIn("duplicate_delivery_keys_over_threshold",
                      [e["kind"] for e in dirty["events"]])
        self.assertFalse(dirty["receipt"]["fixed_claimed"])
        self.assertFalse(dirty["receipt"]["gating_authorized"])
        self.assertFalse(dirty["receipt"]["external_send_claimed"])
        self.assertFalse(dirty["receipt"]["live"])

    def test_plain_words_status_caps(self):
        out = review.code_review(
            query="audit the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery",
            receipts=json.dumps(self._deliveries()))
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        watched = review.code_review(
            query="watch the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery",
            receipts=json.dumps(self._deliveries()))
        self.assertTrue(watched["ok"])
        status = review.code_review(action="status")
        self.assertIn("summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit", status["actions"])
        self.assertIn("summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch", status["actions"])
        many = [{"receipt": {}}] * (review.MAX_RECEIPTS + 1)
        self.assertFalse(review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery(many)["ok"])


class SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryTests(
        unittest.TestCase):
    def _deliveries(self):
        base = SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries()
        return [
            review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery(base),
            review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery(
                base, sender=lambda env: {"id": 1},
                authorize=True, target="team")]

    def test_plan_only_named_no_external(self):
        out = self._deliveries()[0]
        self.assertTrue(out["ok"])
        self.assertFalse(out["receipt"]["sent_via_injected_sender"])
        self.assertEqual(out["receipt"]["send_reason"],
                         "no_sender_injected_plan_only")
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
        self.assertFalse(out["receipt"]["live"])
        self.assertTrue(out["receipt"]["fixture"])
        self.assertEqual(out["envelope"]["inline_comments"], [])
        self.assertTrue(out["envelope"]["summary_only"])

    def test_injected_sender_once_strict_bool(self):
        calls = []
        out = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery(
            SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries(),
            sender=lambda env: calls.append(env) or {"id": 2},
            authorize=True, target="team")
        self.assertEqual(len(calls), 1)
        self.assertTrue(out["receipt"]["sent_via_injected_sender"])
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
        refused = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery(
            SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries(),
            sender=lambda env: {"id": 3}, authorize="yes")
        self.assertFalse(refused["receipt"]["sent_via_injected_sender"])
        self.assertEqual(refused["receipt"]["send_reason"],
                         "not_authorized_strict_bool_true_required")
        noncallable = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery(
            SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries(), sender="x", authorize=True)
        self.assertEqual(noncallable["receipt"]["send_reason"],
                         "sender_not_callable_plan_only")

    def test_verify_forgery_refused(self):
        one = self._deliveries()[1]
        self.assertTrue(review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery(one["receipt"])["ok"])
        via_action = review.code_review(
            action="deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_verify",
            receipts=json.dumps(one["receipt"]))
        self.assertTrue(via_action["ok"])
        forged = json.loads(json.dumps(one["receipt"]))
        forged["gating_authorized"] = True
        bad = review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery(forged)
        self.assertIn("gating_claimed", bad["findings"])
        inline = json.loads(json.dumps(one["receipt"]))
        inline["inline_planned"] = 1
        self.assertIn("inline_planned_present",
                      review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery(inline)["findings"])
        no_hash = json.loads(json.dumps(one["receipt"]))
        no_hash["sender_receipt_sha256"] = None
        self.assertIn("sent_without_sender_receipt_hash",
                      review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery(no_hash)["findings"])
        plan = json.loads(json.dumps(self._deliveries()[0]["receipt"]))
        plan["sender_receipt_sha256"] = "x"
        self.assertIn("plan_only_with_sender_receipt_hash",
                      review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery(plan)["findings"])

    def test_dirty_audit_advisory_not_gate(self):
        base = SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries()
        out = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery([base[0], base[0]])
        self.assertTrue(out["ok"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertTrue(out["envelope"]["advisory_only"])

    def test_plain_words_status_caps(self):
        out = review.code_review(
            query="deliver the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery",
            receipts=json.dumps(SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries()))
        self.assertTrue(out["ok"])
        status = review.code_review(action="status")
        self.assertIn("deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery", status["actions"])
        self.assertIn("deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_verify", status["actions"])
        many = [{"receipt": {}}] * (review.MAX_RECEIPTS + 1)
        self.assertFalse(review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery(many)["ok"])


class SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests(
        unittest.TestCase):
    def _deliveries(self):
        return SummaryDeliveryAuditDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryTests()._deliveries()

    def test_audit_recount_clean(self):
        out = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(self._deliveries())
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        self.assertEqual(out["receipt"]["sent_recounted"], 1)
        self.assertEqual(out["receipt"]["plan_only_recounted"], 1)
        self.assertEqual(out["receipt"]["critical"], 0)
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
        self.assertFalse(out["receipt"]["live"])
        self.assertTrue(out["receipt"]["fixture"])

    def test_audit_duplicate_and_forgery_critical(self):
        one = self._deliveries()[0]
        dup = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([one, one])
        self.assertIn("duplicate_delivery_key",
                      [f["kind"] for f in dup["findings"]])
        self.assertEqual(dup["receipt"]["duplicate_delivery_keys"], 1)
        for field, kind in (("gating_authorized", "gating_claimed"),
                            ("live", "live_claimed"),
                            ("external_send_claimed",
                             "external_send_claimed"),
                            ("fixed_claimed", "fixed_claimed")):
            forged = json.loads(json.dumps(one))
            forged["receipt"][field] = True
            bad = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([forged])
            self.assertIn(kind, [f["kind"] for f in bad["findings"]])
            self.assertTrue(any(
                f["kind"] == kind and f["severity"] == "critical"
                for f in bad["findings"]))
        plan = json.loads(json.dumps(one))
        plan["receipt"]["sender_receipt_sha256"] = "x"
        flagged = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([plan])
        self.assertIn("plan_only_with_sender_receipt_hash",
                      [f["kind"] for f in flagged["findings"]])

    def test_audit_envelope_mismatch_and_null_totals(self):
        one = json.loads(json.dumps(self._deliveries()[0]))
        one["envelope"]["critical"] = 99
        out = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([one])
        self.assertIn("envelope_delivery_key_mismatch",
                      [f["kind"] for f in out["findings"]])
        self.assertTrue(any(
            f["kind"] == "envelope_delivery_key_mismatch"
            and f["severity"] == "critical" for f in out["findings"]))
        bare = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([{"receipt": {
            "sent_via_injected_sender": False}}])
        self.assertIsNone(bare["receipt"]["deliveries_total"])
        self.assertIsNone(bare["receipt"]["events_total"])
        self.assertIsNone(bare["receipt"]["critical_total"])

    def test_watch_sealed_zero_thresholds(self):
        clean = review.watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(self._deliveries())
        self.assertEqual(clean["events"][0]["kind"],
                         "within_thresholds")
        self.assertEqual(
            set(clean["receipt"]["thresholds"].values()), {0})
        one = self._deliveries()[0]
        dirty = review.watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([one, one])
        self.assertIn("duplicate_delivery_keys_over_threshold",
                      [e["kind"] for e in dirty["events"]])
        self.assertFalse(dirty["receipt"]["fixed_claimed"])
        self.assertFalse(dirty["receipt"]["gating_authorized"])
        self.assertFalse(dirty["receipt"]["external_send_claimed"])
        self.assertFalse(dirty["receipt"]["live"])

    def test_plain_words_status_caps(self):
        out = review.code_review(
            query="audit the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery",
            receipts=json.dumps(self._deliveries()))
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        watched = review.code_review(
            query="watch the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery",
            receipts=json.dumps(self._deliveries()))
        self.assertTrue(watched["ok"])
        status = review.code_review(action="status")
        self.assertIn("summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit", status["actions"])
        self.assertIn("summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch", status["actions"])
        many = [{"receipt": {}}] * (review.MAX_RECEIPTS + 1)
        self.assertFalse(review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(many)["ok"])



class SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryTests(
        unittest.TestCase):
    def _deliveries(self):
        base = SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries()
        return [
            review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(base),
            review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
                base, sender=lambda env: {"id": 1},
                authorize=True, target="team")]

    def test_plan_only_named_no_external(self):
        out = self._deliveries()[0]
        self.assertTrue(out["ok"])
        self.assertFalse(out["receipt"]["sent_via_injected_sender"])
        self.assertEqual(out["receipt"]["send_reason"],
                         "no_sender_injected_plan_only")
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
        self.assertFalse(out["receipt"]["live"])
        self.assertTrue(out["receipt"]["fixture"])
        self.assertEqual(out["envelope"]["inline_comments"], [])
        self.assertTrue(out["envelope"]["summary_only"])

    def test_injected_sender_once_strict_bool(self):
        calls = []
        out = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
            SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries(),
            sender=lambda env: calls.append(env) or {"id": 2},
            authorize=True, target="team")
        self.assertEqual(len(calls), 1)
        self.assertTrue(out["receipt"]["sent_via_injected_sender"])
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
        refused = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
            SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries(),
            sender=lambda env: {"id": 3}, authorize="yes")
        self.assertFalse(refused["receipt"]["sent_via_injected_sender"])
        self.assertEqual(refused["receipt"]["send_reason"],
                         "not_authorized_strict_bool_true_required")
        noncallable = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
            SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries(), sender="x", authorize=True)
        self.assertEqual(noncallable["receipt"]["send_reason"],
                         "sender_not_callable_plan_only")

    def test_verify_forgery_refused(self):
        one = self._deliveries()[1]
        self.assertTrue(review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(one["receipt"])["ok"])
        via_action = review.code_review(
            action="deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify",
            receipts=json.dumps(one["receipt"]))
        self.assertTrue(via_action["ok"])
        forged = json.loads(json.dumps(one["receipt"]))
        forged["gating_authorized"] = True
        bad = review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(forged)
        self.assertIn("gating_claimed", bad["findings"])
        inline = json.loads(json.dumps(one["receipt"]))
        inline["inline_planned"] = 1
        self.assertIn("inline_planned_present",
                      review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(inline)["findings"])
        no_hash = json.loads(json.dumps(one["receipt"]))
        no_hash["sender_receipt_sha256"] = None
        self.assertIn("sent_without_sender_receipt_hash",
                      review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(no_hash)["findings"])
        plan = json.loads(json.dumps(self._deliveries()[0]["receipt"]))
        plan["sender_receipt_sha256"] = "x"
        self.assertIn("plan_only_with_sender_receipt_hash",
                      review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(plan)["findings"])

    def test_dirty_audit_advisory_not_gate(self):
        base = SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries()
        out = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([base[0], base[0]])
        self.assertTrue(out["ok"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertTrue(out["envelope"]["advisory_only"])

    def test_plain_words_status_caps(self):
        out = review.code_review(
            query="deliver the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery",
            receipts=json.dumps(SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries()))
        self.assertTrue(out["ok"])
        status = review.code_review(action="status")
        self.assertIn("deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery", status["actions"])
        self.assertIn("deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify", status["actions"])
        many = [{"receipt": {}}] * (review.MAX_RECEIPTS + 1)
        self.assertFalse(review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(many)["ok"])


class SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests(
        unittest.TestCase):
    def _deliveries(self):
        return SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryTests()._deliveries()

    def test_audit_recount_clean(self):
        out = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(self._deliveries())
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        self.assertEqual(out["receipt"]["sent_recounted"], 1)
        self.assertEqual(out["receipt"]["plan_only_recounted"], 1)
        self.assertEqual(out["receipt"]["critical"], 0)
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
        self.assertFalse(out["receipt"]["live"])
        self.assertTrue(out["receipt"]["fixture"])
        self.assertTrue(out["receipt"]["sha256_consistency_only"])
        self.assertFalse(out["receipt"]["authenticity_claimed"])
        self.assertTrue(out["sha256_consistency_only"])
        self.assertFalse(out["authenticity_claimed"])

    def test_audit_duplicate_and_forgery_critical(self):
        one = self._deliveries()[0]
        dup = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([one, one])
        self.assertIn("duplicate_delivery_key",
                      [f["kind"] for f in dup["findings"]])
        self.assertEqual(dup["receipt"]["duplicate_delivery_keys"], 1)
        for field, kind in (("gating_authorized", "gating_claimed"),
                            ("live", "live_claimed"),
                            ("external_send_claimed",
                             "external_send_claimed"),
                            ("fixed_claimed", "fixed_claimed")):
            forged = json.loads(json.dumps(one))
            forged["receipt"][field] = True
            bad = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([forged])
            self.assertIn(kind, [f["kind"] for f in bad["findings"]])
            self.assertTrue(any(
                f["kind"] == kind and f["severity"] == "critical"
                for f in bad["findings"]))
        plan = json.loads(json.dumps(one))
        plan["receipt"]["sender_receipt_sha256"] = "x"
        flagged = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([plan])
        self.assertIn("plan_only_with_sender_receipt_hash",
                      [f["kind"] for f in flagged["findings"]])

    def test_audit_envelope_mismatch_and_null_totals(self):
        one = json.loads(json.dumps(self._deliveries()[0]))
        one["envelope"]["critical"] = 99
        out = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([one])
        self.assertIn("envelope_delivery_key_mismatch",
                      [f["kind"] for f in out["findings"]])
        self.assertTrue(any(
            f["kind"] == "envelope_delivery_key_mismatch"
            and f["severity"] == "critical" for f in out["findings"]))
        bare = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([{"receipt": {
            "sent_via_injected_sender": False}}])
        self.assertIsNone(bare["receipt"]["deliveries_total"])
        self.assertIsNone(bare["receipt"]["events_total"])
        self.assertIsNone(bare["receipt"]["critical_total"])

    def test_watch_sealed_zero_thresholds(self):
        clean = review.watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(self._deliveries())
        self.assertEqual(clean["events"][0]["kind"],
                         "within_thresholds")
        self.assertEqual(
            set(clean["receipt"]["thresholds"].values()), {0})
        one = self._deliveries()[0]
        dirty = review.watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([one, one])
        self.assertIn("duplicate_delivery_keys_over_threshold",
                      [e["kind"] for e in dirty["events"]])
        self.assertFalse(dirty["receipt"]["fixed_claimed"])
        self.assertFalse(dirty["receipt"]["gating_authorized"])
        self.assertFalse(dirty["receipt"]["external_send_claimed"])
        self.assertFalse(dirty["receipt"]["live"])

    def test_plain_words_status_caps(self):
        out = review.code_review(
            query="audit the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
            receipts=json.dumps(self._deliveries()))
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        watched = review.code_review(
            query="watch the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
            receipts=json.dumps(self._deliveries()))
        self.assertTrue(watched["ok"])
        status = review.code_review(action="status")
        self.assertIn("summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit", status["actions"])
        self.assertIn("summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch", status["actions"])
        many = [{"receipt": {}}] * (review.MAX_RECEIPTS + 1)
        refused = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(many)
        self.assertFalse(refused["ok"])
        self.assertIn("MAX_RECEIPTS", refused["error"])

    def test_secret_refused_no_echo(self):
        secret = "supersecretvalue123"
        out = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([{"receipt": {
            "note": "api_key = '" + secret + "'"}}])
        self.assertFalse(out["ok"])
        self.assertNotIn(secret, json.dumps(out))
        watched = review.watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([{"receipt": {
            "note": "api_key = '" + secret + "'"}}])
        self.assertFalse(watched["ok"])
        self.assertNotIn(secret, json.dumps(watched))



class SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryTests(
        unittest.TestCase):
    def _deliveries(self):
        base = SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries()
        return [
            review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(base),
            review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
                base, sender=lambda env: {"id": 1},
                authorize=True, target="team")]

    def test_plan_only_named_no_external(self):
        out = self._deliveries()[0]
        self.assertTrue(out["ok"])
        self.assertFalse(out["receipt"]["sent_via_injected_sender"])
        self.assertEqual(out["receipt"]["send_reason"],
                         "no_sender_injected_plan_only")
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
        self.assertFalse(out["receipt"]["live"])
        self.assertTrue(out["receipt"]["fixture"])
        self.assertTrue(out["receipt"]["sha256_consistency_only"])
        self.assertFalse(out["receipt"]["authenticity_claimed"])
        self.assertTrue(out["sha256_consistency_only"])
        self.assertFalse(out["authenticity_claimed"])
        self.assertEqual(out["envelope"]["inline_comments"], [])
        self.assertTrue(out["envelope"]["summary_only"])

    def test_injected_sender_once_strict_bool(self):
        calls = []
        out = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
            SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries(),
            sender=lambda env: calls.append(env) or {"id": 2},
            authorize=True, target="team")
        self.assertEqual(len(calls), 1)
        self.assertTrue(out["receipt"]["sent_via_injected_sender"])
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
        refused = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
            SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries(),
            sender=lambda env: {"id": 3}, authorize="yes")
        self.assertFalse(refused["receipt"]["sent_via_injected_sender"])
        self.assertEqual(refused["receipt"]["send_reason"],
                         "not_authorized_strict_bool_true_required")
        noncallable = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
            SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries(), sender="x", authorize=True)
        self.assertEqual(noncallable["receipt"]["send_reason"],
                         "sender_not_callable_plan_only")

    def test_verify_forgery_refused(self):
        one = self._deliveries()[1]
        self.assertTrue(review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(one["receipt"])["ok"])
        via_action = review.code_review(
            action="deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify",
            receipts=json.dumps(one["receipt"]))
        self.assertTrue(via_action["ok"])
        forged = json.loads(json.dumps(one["receipt"]))
        forged["gating_authorized"] = True
        bad = review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(forged)
        self.assertIn("gating_claimed", bad["findings"])
        inline = json.loads(json.dumps(one["receipt"]))
        inline["inline_planned"] = 1
        self.assertIn("inline_planned_present",
                      review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(inline)["findings"])
        no_hash = json.loads(json.dumps(one["receipt"]))
        no_hash["sender_receipt_sha256"] = None
        self.assertIn("sent_without_sender_receipt_hash",
                      review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(no_hash)["findings"])
        plan = json.loads(json.dumps(self._deliveries()[0]["receipt"]))
        plan["sender_receipt_sha256"] = "x"
        self.assertIn("plan_only_with_sender_receipt_hash",
                      review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(plan)["findings"])

    def test_dirty_audit_advisory_not_gate(self):
        base = SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries()
        out = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([base[0], base[0]])
        self.assertTrue(out["ok"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertTrue(out["envelope"]["advisory_only"])

    def test_plain_words_status_caps(self):
        out = review.code_review(
            query="deliver the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
            receipts=json.dumps(SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries()))
        self.assertTrue(out["ok"])
        status = review.code_review(action="status")
        self.assertIn("deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery", status["actions"])
        self.assertIn("deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify", status["actions"])
        many = [{"receipt": {}}] * (review.MAX_RECEIPTS + 1)
        refused = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(many)
        self.assertFalse(refused["ok"])
        self.assertIn("MAX_RECEIPTS", json.dumps(refused))

    def test_secret_refused_no_echo_authenticity(self):
        base = SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries()
        poisoned = json.loads(json.dumps(base))
        poisoned[0]["receipt"]["note"] = (
            "api_key = 'supersecretvalue123'")
        out = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(poisoned)
        self.assertFalse(out["ok"])
        self.assertNotIn("supersecretvalue123", json.dumps(out))
        forged = json.loads(json.dumps(self._deliveries()[0]["receipt"]))
        forged["authenticity_claimed"] = True
        self.assertIn("authenticity_claimed",
                      review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(forged)["findings"])


class SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests(
        unittest.TestCase):
    def _deliveries(self):
        return SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryTests()._deliveries()

    def test_audit_recount_clean(self):
        out = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(self._deliveries())
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        self.assertEqual(out["receipt"]["sent_recounted"], 1)
        self.assertEqual(out["receipt"]["plan_only_recounted"], 1)
        self.assertEqual(out["receipt"]["critical"], 0)
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
        self.assertFalse(out["receipt"]["live"])
        self.assertTrue(out["receipt"]["fixture"])
        self.assertTrue(out["receipt"]["sha256_consistency_only"])
        self.assertFalse(out["receipt"]["authenticity_claimed"])
        self.assertTrue(out["sha256_consistency_only"])
        self.assertFalse(out["authenticity_claimed"])

    def test_audit_duplicate_and_forgery_critical(self):
        one = self._deliveries()[0]
        dup = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([one, one])
        self.assertIn("duplicate_delivery_key",
                      [f["kind"] for f in dup["findings"]])
        self.assertEqual(dup["receipt"]["duplicate_delivery_keys"], 1)
        for field, kind in (("gating_authorized", "gating_claimed"),
                            ("live", "live_claimed"),
                            ("external_send_claimed",
                             "external_send_claimed"),
                            ("fixed_claimed", "fixed_claimed"),
                            ("authenticity_claimed",
                             "authenticity_claimed")):
            forged = json.loads(json.dumps(one))
            forged["receipt"][field] = True
            bad = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([forged])
            self.assertIn(kind, [f["kind"] for f in bad["findings"]])
            self.assertTrue(any(
                f["kind"] == kind and f["severity"] == "critical"
                for f in bad["findings"]))
        plan = json.loads(json.dumps(one))
        plan["receipt"]["sender_receipt_sha256"] = "x"
        flagged = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([plan])
        self.assertIn("plan_only_with_sender_receipt_hash",
                      [f["kind"] for f in flagged["findings"]])

    def test_audit_envelope_mismatch_and_null_totals(self):
        one = json.loads(json.dumps(self._deliveries()[0]))
        one["envelope"]["critical"] = 99
        out = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([one])
        self.assertIn("envelope_delivery_key_mismatch",
                      [f["kind"] for f in out["findings"]])
        self.assertTrue(any(
            f["kind"] == "envelope_delivery_key_mismatch"
            and f["severity"] == "critical" for f in out["findings"]))
        bare = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([{"receipt": {
            "sent_via_injected_sender": False}}])
        self.assertIsNone(bare["receipt"]["deliveries_total"])
        self.assertIsNone(bare["receipt"]["events_total"])
        self.assertIsNone(bare["receipt"]["critical_total"])

    def test_watch_sealed_zero_thresholds(self):
        clean = review.watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(self._deliveries())
        self.assertEqual(clean["events"][0]["kind"],
                         "within_thresholds")
        self.assertEqual(
            set(clean["receipt"]["thresholds"].values()), {0})
        one = self._deliveries()[0]
        dirty = review.watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([one, one])
        self.assertIn("duplicate_delivery_keys_over_threshold",
                      [e["kind"] for e in dirty["events"]])
        self.assertFalse(dirty["receipt"]["fixed_claimed"])
        self.assertFalse(dirty["receipt"]["gating_authorized"])
        self.assertFalse(dirty["receipt"]["external_send_claimed"])
        self.assertFalse(dirty["receipt"]["live"])

    def test_plain_words_status_caps(self):
        out = review.code_review(
            query="audit the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
            receipts=json.dumps(self._deliveries()))
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        watched = review.code_review(
            query="watch the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
            receipts=json.dumps(self._deliveries()))
        self.assertTrue(watched["ok"])
        status = review.code_review(action="status")
        self.assertIn("summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit", status["actions"])
        self.assertIn("summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch", status["actions"])
        many = [{"receipt": {}}] * (review.MAX_RECEIPTS + 1)
        refused = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(many)
        self.assertFalse(refused["ok"])
        self.assertIn("MAX_RECEIPTS", refused["error"])

    def test_secret_refused_no_echo(self):
        secret = "supersecretvalue123"
        out = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([{"receipt": {
            "note": "api_key = '" + secret + "'"}}])
        self.assertFalse(out["ok"])
        self.assertNotIn(secret, json.dumps(out))
        watched = review.watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([{"receipt": {
            "note": "api_key = '" + secret + "'"}}])
        self.assertFalse(watched["ok"])
        self.assertNotIn(secret, json.dumps(watched))



class SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryTests(
        unittest.TestCase):
    def _deliveries(self):
        base = SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries()
        return [
            review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(base),
            review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
                base, sender=lambda env: {"id": 1},
                authorize=True, target="team")]

    def test_plan_only_named_no_external(self):
        out = self._deliveries()[0]
        self.assertTrue(out["ok"])
        self.assertFalse(out["receipt"]["sent_via_injected_sender"])
        self.assertEqual(out["receipt"]["send_reason"],
                         "no_sender_injected_plan_only")
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
        self.assertFalse(out["receipt"]["live"])
        self.assertTrue(out["receipt"]["fixture"])
        self.assertTrue(out["receipt"]["sha256_consistency_only"])
        self.assertFalse(out["receipt"]["authenticity_claimed"])
        self.assertTrue(out["sha256_consistency_only"])
        self.assertFalse(out["authenticity_claimed"])
        self.assertEqual(out["envelope"]["inline_comments"], [])
        self.assertTrue(out["envelope"]["summary_only"])

    def test_injected_sender_once_strict_bool(self):
        calls = []
        out = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
            SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries(),
            sender=lambda env: calls.append(env) or {"id": 2},
            authorize=True, target="team")
        self.assertEqual(len(calls), 1)
        self.assertTrue(out["receipt"]["sent_via_injected_sender"])
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
        refused = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
            SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries(),
            sender=lambda env: {"id": 3}, authorize="yes")
        self.assertFalse(refused["receipt"]["sent_via_injected_sender"])
        self.assertEqual(refused["receipt"]["send_reason"],
                         "not_authorized_strict_bool_true_required")
        noncallable = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
            SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries(), sender="x", authorize=True)
        self.assertEqual(noncallable["receipt"]["send_reason"],
                         "sender_not_callable_plan_only")

    def test_verify_forgery_refused(self):
        one = self._deliveries()[1]
        self.assertTrue(review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(one["receipt"])["ok"])
        via_action = review.code_review(
            action="deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify",
            receipts=json.dumps(one["receipt"]))
        self.assertTrue(via_action["ok"])
        forged = json.loads(json.dumps(one["receipt"]))
        forged["gating_authorized"] = True
        bad = review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(forged)
        self.assertIn("gating_claimed", bad["findings"])
        inline = json.loads(json.dumps(one["receipt"]))
        inline["inline_planned"] = 1
        self.assertIn("inline_planned_present",
                      review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(inline)["findings"])
        no_hash = json.loads(json.dumps(one["receipt"]))
        no_hash["sender_receipt_sha256"] = None
        self.assertIn("sent_without_sender_receipt_hash",
                      review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(no_hash)["findings"])
        plan = json.loads(json.dumps(self._deliveries()[0]["receipt"]))
        plan["sender_receipt_sha256"] = "x"
        self.assertIn("plan_only_with_sender_receipt_hash",
                      review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(plan)["findings"])

    def test_dirty_audit_advisory_not_gate(self):
        base = SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries()
        out = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([base[0], base[0]])
        self.assertTrue(out["ok"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertTrue(out["envelope"]["advisory_only"])

    def test_plain_words_status_caps(self):
        out = review.code_review(
            query="deliver the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
            receipts=json.dumps(SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries()))
        self.assertTrue(out["ok"])
        status = review.code_review(action="status")
        self.assertIn("deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery", status["actions"])
        self.assertIn("deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify", status["actions"])
        many = [{"receipt": {}}] * (review.MAX_RECEIPTS + 1)
        refused = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(many)
        self.assertFalse(refused["ok"])
        self.assertIn("MAX_RECEIPTS", json.dumps(refused))

    def test_secret_refused_no_echo_authenticity(self):
        base = SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries()
        poisoned = json.loads(json.dumps(base))
        poisoned[0]["receipt"]["note"] = (
            "api_key = 'supersecretvalue123'")
        out = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(poisoned)
        self.assertFalse(out["ok"])
        self.assertNotIn("supersecretvalue123", json.dumps(out))
        forged = json.loads(json.dumps(self._deliveries()[0]["receipt"]))
        forged["authenticity_claimed"] = True
        self.assertIn("authenticity_claimed",
                      review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(forged)["findings"])


class SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests(
        unittest.TestCase):
    def _deliveries(self):
        return SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryTests()._deliveries()

    def test_audit_recount_clean(self):
        out = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(self._deliveries())
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        self.assertEqual(out["receipt"]["sent_recounted"], 1)
        self.assertEqual(out["receipt"]["plan_only_recounted"], 1)
        self.assertEqual(out["receipt"]["critical"], 0)
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
        self.assertFalse(out["receipt"]["live"])
        self.assertTrue(out["receipt"]["fixture"])
        self.assertTrue(out["receipt"]["sha256_consistency_only"])
        self.assertFalse(out["receipt"]["authenticity_claimed"])
        self.assertTrue(out["sha256_consistency_only"])
        self.assertFalse(out["authenticity_claimed"])

    def test_audit_duplicate_and_forgery_critical(self):
        one = self._deliveries()[0]
        dup = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([one, one])
        self.assertIn("duplicate_delivery_key",
                      [f["kind"] for f in dup["findings"]])
        self.assertEqual(dup["receipt"]["duplicate_delivery_keys"], 1)
        for field, kind in (("gating_authorized", "gating_claimed"),
                            ("live", "live_claimed"),
                            ("external_send_claimed",
                             "external_send_claimed"),
                            ("fixed_claimed", "fixed_claimed"),
                            ("authenticity_claimed",
                             "authenticity_claimed")):
            forged = json.loads(json.dumps(one))
            forged["receipt"][field] = True
            bad = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([forged])
            self.assertIn(kind, [f["kind"] for f in bad["findings"]])
            self.assertTrue(any(
                f["kind"] == kind and f["severity"] == "critical"
                for f in bad["findings"]))
        plan = json.loads(json.dumps(one))
        plan["receipt"]["sender_receipt_sha256"] = "x"
        flagged = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([plan])
        self.assertIn("plan_only_with_sender_receipt_hash",
                      [f["kind"] for f in flagged["findings"]])

    def test_audit_envelope_mismatch_and_null_totals(self):
        one = json.loads(json.dumps(self._deliveries()[0]))
        one["envelope"]["critical"] = 99
        out = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([one])
        self.assertIn("envelope_delivery_key_mismatch",
                      [f["kind"] for f in out["findings"]])
        self.assertTrue(any(
            f["kind"] == "envelope_delivery_key_mismatch"
            and f["severity"] == "critical" for f in out["findings"]))
        bare = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([{"receipt": {
            "sent_via_injected_sender": False}}])
        self.assertIsNone(bare["receipt"]["deliveries_total"])
        self.assertIsNone(bare["receipt"]["events_total"])
        self.assertIsNone(bare["receipt"]["critical_total"])

    def test_watch_sealed_zero_thresholds(self):
        clean = review.watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(self._deliveries())
        self.assertEqual(clean["events"][0]["kind"],
                         "within_thresholds")
        self.assertEqual(
            set(clean["receipt"]["thresholds"].values()), {0})
        one = self._deliveries()[0]
        dirty = review.watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([one, one])
        self.assertIn("duplicate_delivery_keys_over_threshold",
                      [e["kind"] for e in dirty["events"]])
        self.assertFalse(dirty["receipt"]["fixed_claimed"])
        self.assertFalse(dirty["receipt"]["gating_authorized"])
        self.assertFalse(dirty["receipt"]["external_send_claimed"])
        self.assertFalse(dirty["receipt"]["live"])

    def test_plain_words_status_caps(self):
        out = review.code_review(
            query="audit the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
            receipts=json.dumps(self._deliveries()))
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        watched = review.code_review(
            query="watch the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
            receipts=json.dumps(self._deliveries()))
        self.assertTrue(watched["ok"])
        status = review.code_review(action="status")
        self.assertIn("summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit", status["actions"])
        self.assertIn("summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch", status["actions"])
        many = [{"receipt": {}}] * (review.MAX_RECEIPTS + 1)
        refused = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(many)
        self.assertFalse(refused["ok"])
        self.assertIn("MAX_RECEIPTS", refused["error"])

    def test_secret_refused_no_echo(self):
        secret = "supersecretvalue123"
        out = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([{"receipt": {
            "note": "api_key = '" + secret + "'"}}])
        self.assertFalse(out["ok"])
        self.assertNotIn(secret, json.dumps(out))
        watched = review.watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([{"receipt": {
            "note": "api_key = '" + secret + "'"}}])
        self.assertFalse(watched["ok"])
        self.assertNotIn(secret, json.dumps(watched))



class SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryTests(
        unittest.TestCase):
    def _deliveries(self):
        base = SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries()
        return [
            review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(base),
            review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
                base, sender=lambda env: {"id": 1},
                authorize=True, target="team")]

    def test_plan_only_named_no_external(self):
        out = self._deliveries()[0]
        self.assertTrue(out["ok"])
        self.assertFalse(out["receipt"]["sent_via_injected_sender"])
        self.assertEqual(out["receipt"]["send_reason"],
                         "no_sender_injected_plan_only")
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
        self.assertFalse(out["receipt"]["live"])
        self.assertTrue(out["receipt"]["fixture"])
        self.assertTrue(out["receipt"]["sha256_consistency_only"])
        self.assertFalse(out["receipt"]["authenticity_claimed"])
        self.assertTrue(out["sha256_consistency_only"])
        self.assertFalse(out["authenticity_claimed"])
        self.assertEqual(out["envelope"]["inline_comments"], [])
        self.assertTrue(out["envelope"]["summary_only"])

    def test_injected_sender_once_strict_bool(self):
        calls = []
        out = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
            SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries(),
            sender=lambda env: calls.append(env) or {"id": 2},
            authorize=True, target="team")
        self.assertEqual(len(calls), 1)
        self.assertTrue(out["receipt"]["sent_via_injected_sender"])
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
        refused = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
            SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries(),
            sender=lambda env: {"id": 3}, authorize="yes")
        self.assertFalse(refused["receipt"]["sent_via_injected_sender"])
        self.assertEqual(refused["receipt"]["send_reason"],
                         "not_authorized_strict_bool_true_required")
        noncallable = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
            SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries(), sender="x", authorize=True)
        self.assertEqual(noncallable["receipt"]["send_reason"],
                         "sender_not_callable_plan_only")

    def test_verify_forgery_refused(self):
        one = self._deliveries()[1]
        self.assertTrue(review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(one["receipt"])["ok"])
        via_action = review.code_review(
            action="deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify",
            receipts=json.dumps(one["receipt"]))
        self.assertTrue(via_action["ok"])
        forged = json.loads(json.dumps(one["receipt"]))
        forged["gating_authorized"] = True
        bad = review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(forged)
        self.assertIn("gating_claimed", bad["findings"])
        inline = json.loads(json.dumps(one["receipt"]))
        inline["inline_planned"] = 1
        self.assertIn("inline_planned_present",
                      review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(inline)["findings"])
        no_hash = json.loads(json.dumps(one["receipt"]))
        no_hash["sender_receipt_sha256"] = None
        self.assertIn("sent_without_sender_receipt_hash",
                      review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(no_hash)["findings"])
        plan = json.loads(json.dumps(self._deliveries()[0]["receipt"]))
        plan["sender_receipt_sha256"] = "x"
        self.assertIn("plan_only_with_sender_receipt_hash",
                      review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(plan)["findings"])

    def test_dirty_audit_advisory_not_gate(self):
        base = SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries()
        out = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([base[0], base[0]])
        self.assertTrue(out["ok"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertTrue(out["envelope"]["advisory_only"])

    def test_plain_words_status_caps(self):
        out = review.code_review(
            query="deliver the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
            receipts=json.dumps(SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries()))
        self.assertTrue(out["ok"])
        status = review.code_review(action="status")
        self.assertIn("deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery", status["actions"])
        self.assertIn("deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify", status["actions"])
        many = [{"receipt": {}}] * (review.MAX_RECEIPTS + 1)
        refused = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(many)
        self.assertFalse(refused["ok"])
        self.assertIn("MAX_RECEIPTS", json.dumps(refused))

    def test_secret_refused_no_echo_authenticity(self):
        base = SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries()
        poisoned = json.loads(json.dumps(base))
        poisoned[0]["receipt"]["note"] = (
            "api_key = 'supersecretvalue123'")
        out = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(poisoned)
        self.assertFalse(out["ok"])
        self.assertNotIn("supersecretvalue123", json.dumps(out))
        forged = json.loads(json.dumps(self._deliveries()[0]["receipt"]))
        forged["authenticity_claimed"] = True
        self.assertIn("authenticity_claimed",
                      review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(forged)["findings"])


class SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests(
        unittest.TestCase):
    def _deliveries(self):
        return SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryTests()._deliveries()

    def test_audit_recount_clean(self):
        out = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(self._deliveries())
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        self.assertEqual(out["receipt"]["sent_recounted"], 1)
        self.assertEqual(out["receipt"]["plan_only_recounted"], 1)
        self.assertEqual(out["receipt"]["critical"], 0)
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
        self.assertFalse(out["receipt"]["live"])
        self.assertTrue(out["receipt"]["fixture"])
        self.assertTrue(out["receipt"]["sha256_consistency_only"])
        self.assertFalse(out["receipt"]["authenticity_claimed"])
        self.assertTrue(out["sha256_consistency_only"])
        self.assertFalse(out["authenticity_claimed"])

    def test_audit_duplicate_and_forgery_critical(self):
        one = self._deliveries()[0]
        dup = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([one, one])
        self.assertIn("duplicate_delivery_key",
                      [f["kind"] for f in dup["findings"]])
        self.assertEqual(dup["receipt"]["duplicate_delivery_keys"], 1)
        for field, kind in (("gating_authorized", "gating_claimed"),
                            ("live", "live_claimed"),
                            ("external_send_claimed",
                             "external_send_claimed"),
                            ("fixed_claimed", "fixed_claimed"),
                            ("authenticity_claimed",
                             "authenticity_claimed")):
            forged = json.loads(json.dumps(one))
            forged["receipt"][field] = True
            bad = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([forged])
            self.assertIn(kind, [f["kind"] for f in bad["findings"]])
            self.assertTrue(any(
                f["kind"] == kind and f["severity"] == "critical"
                for f in bad["findings"]))
        plan = json.loads(json.dumps(one))
        plan["receipt"]["sender_receipt_sha256"] = "x"
        flagged = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([plan])
        self.assertIn("plan_only_with_sender_receipt_hash",
                      [f["kind"] for f in flagged["findings"]])

    def test_audit_envelope_mismatch_and_null_totals(self):
        one = json.loads(json.dumps(self._deliveries()[0]))
        one["envelope"]["critical"] = 99
        out = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([one])
        self.assertIn("envelope_delivery_key_mismatch",
                      [f["kind"] for f in out["findings"]])
        self.assertTrue(any(
            f["kind"] == "envelope_delivery_key_mismatch"
            and f["severity"] == "critical" for f in out["findings"]))
        bare = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([{"receipt": {
            "sent_via_injected_sender": False}}])
        self.assertIsNone(bare["receipt"]["deliveries_total"])
        self.assertIsNone(bare["receipt"]["events_total"])
        self.assertIsNone(bare["receipt"]["critical_total"])

    def test_watch_sealed_zero_thresholds(self):
        clean = review.watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(self._deliveries())
        self.assertEqual(clean["events"][0]["kind"],
                         "within_thresholds")
        self.assertEqual(
            set(clean["receipt"]["thresholds"].values()), {0})
        one = self._deliveries()[0]
        dirty = review.watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([one, one])
        self.assertIn("duplicate_delivery_keys_over_threshold",
                      [e["kind"] for e in dirty["events"]])
        self.assertFalse(dirty["receipt"]["fixed_claimed"])
        self.assertFalse(dirty["receipt"]["gating_authorized"])
        self.assertFalse(dirty["receipt"]["external_send_claimed"])
        self.assertFalse(dirty["receipt"]["live"])

    def test_plain_words_status_caps(self):
        out = review.code_review(
            query="audit the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
            receipts=json.dumps(self._deliveries()))
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        watched = review.code_review(
            query="watch the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
            receipts=json.dumps(self._deliveries()))
        self.assertTrue(watched["ok"])
        status = review.code_review(action="status")
        self.assertIn("summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit", status["actions"])
        self.assertIn("summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch", status["actions"])
        many = [{"receipt": {}}] * (review.MAX_RECEIPTS + 1)
        refused = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(many)
        self.assertFalse(refused["ok"])
        self.assertIn("MAX_RECEIPTS", refused["error"])

    def test_secret_refused_no_echo(self):
        secret = "supersecretvalue123"
        out = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([{"receipt": {
            "note": "api_key = '" + secret + "'"}}])
        self.assertFalse(out["ok"])
        self.assertNotIn(secret, json.dumps(out))
        watched = review.watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([{"receipt": {
            "note": "api_key = '" + secret + "'"}}])
        self.assertFalse(watched["ok"])
        self.assertNotIn(secret, json.dumps(watched))


class SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryTests(
        unittest.TestCase):
    def _deliveries(self):
        base = SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries()
        return [
            review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(base),
            review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
                base, sender=lambda env: {"id": 1},
                authorize=True, target="team")]

    def test_plan_only_named_no_external(self):
        out = self._deliveries()[0]
        self.assertTrue(out["ok"])
        self.assertFalse(out["receipt"]["sent_via_injected_sender"])
        self.assertEqual(out["receipt"]["send_reason"],
                         "no_sender_injected_plan_only")
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
        self.assertFalse(out["receipt"]["live"])
        self.assertTrue(out["receipt"]["fixture"])
        self.assertTrue(out["receipt"]["sha256_consistency_only"])
        self.assertFalse(out["receipt"]["authenticity_claimed"])
        self.assertTrue(out["sha256_consistency_only"])
        self.assertFalse(out["authenticity_claimed"])
        self.assertEqual(out["envelope"]["inline_comments"], [])
        self.assertTrue(out["envelope"]["summary_only"])

    def test_injected_sender_once_strict_bool(self):
        calls = []
        out = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
            SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries(),
            sender=lambda env: calls.append(env) or {"id": 2},
            authorize=True, target="team")
        self.assertEqual(len(calls), 1)
        self.assertTrue(out["receipt"]["sent_via_injected_sender"])
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
        refused = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
            SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries(),
            sender=lambda env: {"id": 3}, authorize="yes")
        self.assertFalse(refused["receipt"]["sent_via_injected_sender"])
        self.assertEqual(refused["receipt"]["send_reason"],
                         "not_authorized_strict_bool_true_required")
        noncallable = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
            SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries(), sender="x", authorize=True)
        self.assertEqual(noncallable["receipt"]["send_reason"],
                         "sender_not_callable_plan_only")

    def test_verify_forgery_refused(self):
        one = self._deliveries()[1]
        self.assertTrue(review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(one["receipt"])["ok"])
        via_action = review.code_review(
            action="deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify",
            receipts=json.dumps(one["receipt"]))
        self.assertTrue(via_action["ok"])
        forged = json.loads(json.dumps(one["receipt"]))
        forged["gating_authorized"] = True
        bad = review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(forged)
        self.assertIn("gating_claimed", bad["findings"])
        inline = json.loads(json.dumps(one["receipt"]))
        inline["inline_planned"] = 1
        self.assertIn("inline_planned_present",
                      review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(inline)["findings"])
        no_hash = json.loads(json.dumps(one["receipt"]))
        no_hash["sender_receipt_sha256"] = None
        self.assertIn("sent_without_sender_receipt_hash",
                      review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(no_hash)["findings"])
        plan = json.loads(json.dumps(self._deliveries()[0]["receipt"]))
        plan["sender_receipt_sha256"] = "x"
        self.assertIn("plan_only_with_sender_receipt_hash",
                      review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(plan)["findings"])

    def test_dirty_audit_advisory_not_gate(self):
        base = SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries()
        out = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([base[0], base[0]])
        self.assertTrue(out["ok"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertTrue(out["envelope"]["advisory_only"])

    def test_plain_words_status_caps(self):
        out = review.code_review(
            query="deliver the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
            receipts=json.dumps(SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries()))
        self.assertTrue(out["ok"])
        status = review.code_review(action="status")
        self.assertIn("deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery", status["actions"])
        self.assertIn("deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify", status["actions"])
        many = [{"receipt": {}}] * (review.MAX_RECEIPTS + 1)
        refused = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(many)
        self.assertFalse(refused["ok"])
        self.assertIn("MAX_RECEIPTS", json.dumps(refused))

    def test_secret_refused_no_echo_authenticity(self):
        base = SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests()._deliveries()
        poisoned = json.loads(json.dumps(base))
        poisoned[0]["receipt"]["note"] = (
            "api_key = 'supersecretvalue123'")
        out = review.deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(poisoned)
        self.assertFalse(out["ok"])
        self.assertNotIn("supersecretvalue123", json.dumps(out))
        forged = json.loads(json.dumps(self._deliveries()[0]["receipt"]))
        forged["authenticity_claimed"] = True
        self.assertIn("authenticity_claimed",
                      review.verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(forged)["findings"])


class SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryAuditTests(
        unittest.TestCase):
    def _deliveries(self):
        return SummaryDeliveryAuditDeliveryAuditDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryDeliveryTests()._deliveries()

    def test_audit_recount_clean(self):
        out = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(self._deliveries())
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        self.assertEqual(out["receipt"]["sent_recounted"], 1)
        self.assertEqual(out["receipt"]["plan_only_recounted"], 1)
        self.assertEqual(out["receipt"]["critical"], 0)
        self.assertFalse(out["receipt"]["external_send_claimed"])
        self.assertFalse(out["receipt"]["gating_authorized"])
        self.assertFalse(out["receipt"]["fixed_claimed"])
        self.assertFalse(out["receipt"]["live"])
        self.assertTrue(out["receipt"]["fixture"])
        self.assertTrue(out["receipt"]["sha256_consistency_only"])
        self.assertFalse(out["receipt"]["authenticity_claimed"])
        self.assertTrue(out["sha256_consistency_only"])
        self.assertFalse(out["authenticity_claimed"])

    def test_audit_duplicate_and_forgery_critical(self):
        one = self._deliveries()[0]
        dup = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([one, one])
        self.assertIn("duplicate_delivery_key",
                      [f["kind"] for f in dup["findings"]])
        self.assertEqual(dup["receipt"]["duplicate_delivery_keys"], 1)
        for field, kind in (("gating_authorized", "gating_claimed"),
                            ("live", "live_claimed"),
                            ("external_send_claimed",
                             "external_send_claimed"),
                            ("fixed_claimed", "fixed_claimed"),
                            ("authenticity_claimed",
                             "authenticity_claimed")):
            forged = json.loads(json.dumps(one))
            forged["receipt"][field] = True
            bad = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([forged])
            self.assertIn(kind, [f["kind"] for f in bad["findings"]])
            self.assertTrue(any(
                f["kind"] == kind and f["severity"] == "critical"
                for f in bad["findings"]))
        plan = json.loads(json.dumps(one))
        plan["receipt"]["sender_receipt_sha256"] = "x"
        flagged = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([plan])
        self.assertIn("plan_only_with_sender_receipt_hash",
                      [f["kind"] for f in flagged["findings"]])

    def test_audit_envelope_mismatch_and_null_totals(self):
        one = json.loads(json.dumps(self._deliveries()[0]))
        one["envelope"]["critical"] = 99
        out = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([one])
        self.assertIn("envelope_delivery_key_mismatch",
                      [f["kind"] for f in out["findings"]])
        self.assertTrue(any(
            f["kind"] == "envelope_delivery_key_mismatch"
            and f["severity"] == "critical" for f in out["findings"]))
        bare = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([{"receipt": {
            "sent_via_injected_sender": False}}])
        self.assertIsNone(bare["receipt"]["deliveries_total"])
        self.assertIsNone(bare["receipt"]["events_total"])
        self.assertIsNone(bare["receipt"]["critical_total"])

    def test_watch_sealed_zero_thresholds(self):
        clean = review.watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(self._deliveries())
        self.assertEqual(clean["events"][0]["kind"],
                         "within_thresholds")
        self.assertEqual(
            set(clean["receipt"]["thresholds"].values()), {0})
        one = self._deliveries()[0]
        dirty = review.watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([one, one])
        self.assertIn("duplicate_delivery_keys_over_threshold",
                      [e["kind"] for e in dirty["events"]])
        self.assertFalse(dirty["receipt"]["fixed_claimed"])
        self.assertFalse(dirty["receipt"]["gating_authorized"])
        self.assertFalse(dirty["receipt"]["external_send_claimed"])
        self.assertFalse(dirty["receipt"]["live"])

    def test_plain_words_status_caps(self):
        out = review.code_review(
            query="audit the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
            receipts=json.dumps(self._deliveries()))
        self.assertTrue(out["ok"])
        self.assertEqual(out["receipt"]["deliveries"], 2)
        watched = review.code_review(
            query="watch the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
            receipts=json.dumps(self._deliveries()))
        self.assertTrue(watched["ok"])
        status = review.code_review(action="status")
        self.assertIn("summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit", status["actions"])
        self.assertIn("summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch", status["actions"])
        many = [{"receipt": {}}] * (review.MAX_RECEIPTS + 1)
        refused = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(many)
        self.assertFalse(refused["ok"])
        self.assertIn("MAX_RECEIPTS", refused["error"])

    def test_secret_refused_no_echo(self):
        secret = "supersecretvalue123"
        out = review.audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([{"receipt": {
            "note": "api_key = '" + secret + "'"}}])
        self.assertFalse(out["ok"])
        self.assertNotIn(secret, json.dumps(out))
        watched = review.watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery([{"receipt": {
            "note": "api_key = '" + secret + "'"}}])
        self.assertFalse(watched["ok"])
        self.assertNotIn(secret, json.dumps(watched))
