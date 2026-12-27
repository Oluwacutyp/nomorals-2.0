"""OCR slice 3: repo door building the deterministic-review
change set from GitHub compare / PR files / git diff payloads."""
import json
import unittest

from nomorals.agents.review_changeset import (
    build_review_request,
    changeset_from_git_diff,
    changeset_from_github_compare,
    changeset_from_pull_files,
    parse_patch_hunks,
)
from nomorals.tools.merge_gate import MERGE_GATE_ACTIONS, merge_gate

BASE = "a" * 40
HEAD = "b" * 40
RULES = {"rules": [{"id": "py", "pattern": "*.py",
                    "text": "python rules"}]}
PATCH = ("@@ -10,3 +10,4 @@ def f():\n"
         " x = 1\n"
         "-y = old(x)\n"
         "+y = compute(x)\n"
         "+z = y + 1\n"
         " return z\n")


def compare_payload(**over):
    payload = {
        "base_commit": {"sha": "c" * 40},
        "merge_base_commit": {"sha": BASE},
        "commits": [{"sha": HEAD}],
        "files": [
            {"filename": "src/a.py", "status": "modified",
             "additions": 2, "deletions": 1, "patch": PATCH},
            {"filename": "src/b.py", "status": "renamed",
             "previous_filename": "src/old_b.py",
             "additions": 0, "deletions": 0},
        ],
    }
    payload.update(over)
    return payload


class PatchHunkTests(unittest.TestCase):
    def test_new_file_lines_only(self):
        hunks = parse_patch_hunks(PATCH)
        self.assertEqual(hunks, [{
            "new_start": 10,
            "lines": ["x = 1", "y = compute(x)", "z = y + 1",
                      "return z"]}])

    def test_garbage_patch_empty(self):
        self.assertEqual(parse_patch_hunks(None), [])
        self.assertEqual(parse_patch_hunks("no hunks here"), [])


class CompareTests(unittest.TestCase):
    def test_merge_base_and_rename_carried(self):
        out = changeset_from_github_compare(
            compare_payload(), options=RULES)
        self.assertEqual(out["status"], "ready")
        change = out["change_set"]
        self.assertEqual(change["base_sha"], BASE)
        self.assertEqual(change["head_sha"], HEAD)
        renamed = [f for f in change["files"]
                   if f["path"] == "src/b.py"][0]
        self.assertEqual(renamed["previous_path"], "src/old_b.py")
        self.assertEqual(renamed["status"], "renamed")

    def test_head_disagreement_refused(self):
        out = changeset_from_github_compare(
            compare_payload(), head_sha="d" * 40)
        self.assertEqual(out["status"], "bad_input")
        self.assertEqual(out["field"], "head_sha")
        self.assertIsNone(out["change_set"])

    def test_patch_missing_named_incomplete(self):
        payload = compare_payload(files=[
            {"filename": "assets/logo.png", "status": "added",
             "additions": 0, "deletions": 0},
            {"filename": "src/big.py", "status": "modified",
             "additions": 900, "deletions": 10}])
        out = changeset_from_github_compare(payload)
        self.assertEqual(out["status"], "incomplete")
        self.assertEqual(
            [(i["path"], i["reason"]) for i in out["incomplete"]],
            [("src/big.py", "patch_missing")])

    def test_unknown_status_bad_input_not_echoed(self):
        payload = compare_payload(files=[
            {"filename": "src/a.py", "status": "exploded",
             "additions": 1, "deletions": 0, "patch": PATCH}])
        out = changeset_from_github_compare(payload)
        self.assertEqual(out["status"], "bad_input")
        self.assertNotIn("exploded", json.dumps(out))


class PullFilesTests(unittest.TestCase):
    def test_pagination_cap_named(self):
        pr = {"base": {"sha": BASE}, "head": {"sha": HEAD},
              "changed_files": 250}
        files = [{"filename": "src/a.py", "status": "modified",
                  "additions": 2, "deletions": 1,
                  "patch": PATCH}]
        out = changeset_from_pull_files(pr, files)
        self.assertEqual(out["status"], "incomplete")
        self.assertEqual(out["incomplete"][0]["reason"],
                         "files_pagination_cap")

    def test_connector_summary_shape(self):
        pr = {"base_sha": BASE, "head_sha": HEAD,
              "changed_files": 1}
        files = [{"filename": "src/a.py", "status": "removed",
                  "additions": 0, "deletions": 5}]
        out = changeset_from_pull_files(pr, files)
        self.assertEqual(out["status"], "ready")
        self.assertEqual(
            out["change_set"]["files"][0]["status"], "deleted")


GIT_DIFF = """diff --git a/src/a.py b/src/a.py
--- a/src/a.py
+++ b/src/a.py
@@ -10,3 +10,4 @@ def f():
 x = 1
-y = old(x)
+y = compute(x)
+z = y + 1
 return z
diff --git a/old.py b/new.py
similarity index 100%
rename from old.py
rename to new.py
diff --git a/logo.png b/logo.png
new file mode 100644
Binary files /dev/null and b/logo.png differ
"""


class GitDiffTests(unittest.TestCase):
    def test_diff_sections_status_churn_binary(self):
        out = changeset_from_git_diff(
            GIT_DIFF, base_sha=BASE, head_sha=HEAD,
            options=RULES)
        self.assertEqual(out["status"], "incomplete")
        by_path = {f["path"]: f
                   for f in out["change_set"]["files"]}
        self.assertEqual(by_path["src/a.py"]["additions"], 2)
        self.assertEqual(by_path["src/a.py"]["deletions"], 1)
        self.assertEqual(by_path["new.py"]["status"], "renamed")
        self.assertEqual(by_path["new.py"]["previous_path"],
                         "old.py")
        self.assertTrue(by_path["logo.png"]["binary"])
        self.assertEqual(
            [(i["path"], i["reason"]) for i in out["incomplete"]],
            [("logo.png", "binary_file")])


class MergeGateRepoPlanTests(unittest.TestCase):
    def test_action_registered_and_plan_ready(self):
        self.assertIn("review_repo_plan", MERGE_GATE_ACTIONS)
        out = merge_gate(
            action="review_repo_plan",
            request=json.dumps({"compare": compare_payload()}),
            constraints=json.dumps(RULES))
        self.assertTrue(out["ok"])
        self.assertEqual(out["result"]["status"], "ready")
        self.assertEqual(out["source"], "github_compare")
        packet_files = out["result"]["packets"][0]["files"]
        renamed = [f for f in packet_files
                   if f["path"] == "src/b.py"][0]
        self.assertEqual(renamed["previous_path"], "src/old_b.py")

    def test_anchor_uses_real_new_file_line(self):
        out = merge_gate(
            action="review_repo_plan",
            request=json.dumps({"compare": compare_payload()}),
            constraints=json.dumps(RULES))
        plan = out["result"]
        key = plan["packets"][0]["group_key"]
        anchored = merge_gate(
            action="review_anchor", plan=json.dumps(plan),
            comments=json.dumps([{
                "group_key": key, "path": "src/a.py",
                "existing_code": "y = compute(x)",
                "content": "check"}]),
            head_sha=HEAD)
        self.assertTrue(anchored["ok"])
        self.assertEqual(
            anchored["result"]["anchored"][0]["start_line"], 11)

    def test_incomplete_downgrades_ready_to_partial(self):
        payload = compare_payload(files=[
            {"filename": "src/big.py", "status": "modified",
             "additions": 900, "deletions": 10}])
        out = merge_gate(
            action="review_repo_plan",
            request=json.dumps({"compare": payload}),
            constraints=json.dumps(RULES))
        self.assertTrue(out["ok"])
        self.assertEqual(out["result"]["status"], "partial")
        self.assertEqual(out["incomplete"][0]["reason"],
                         "patch_missing")

    def test_secret_path_excluded_patch_never_echoed(self):
        secret = "sk-live-1234567890abcdef"
        payload = compare_payload(files=[
            {"filename": ".env", "status": "modified",
             "additions": 1, "deletions": 0,
             "patch": "@@ -1 +1 @@\n+KEY=" + secret + "\n"},
            {"filename": "src/a.py", "status": "modified",
             "additions": 2, "deletions": 1, "patch": PATCH}])
        out = merge_gate(
            action="review_repo_plan",
            request=json.dumps({"compare": payload}),
            constraints=json.dumps(RULES))
        self.assertNotIn(secret, json.dumps(out))
        self.assertIn(
            {"path": ".env", "reason": "secret_path"},
            out["result"]["excluded"])

    def test_stale_current_head_zero_packets(self):
        out = merge_gate(
            action="review_repo_plan",
            request=json.dumps({
                "compare": compare_payload(),
                "current_head_sha": "e" * 40}),
            constraints=json.dumps(RULES))
        self.assertFalse(out["ok"])
        self.assertEqual(out["result"]["status"], "stale_head")
        self.assertEqual(out["result"]["packets"], [])

    def test_garbage_shape_by_field(self):
        out = merge_gate(action="review_repo_plan",
                         request=json.dumps({"nope": {}}))
        self.assertFalse(out["ok"])
        self.assertEqual(out["result"]["field"], "request")
        built = build_review_request("not-a-dict")
        self.assertEqual(built["status"], "bad_input")


if __name__ == "__main__":
    unittest.main()
