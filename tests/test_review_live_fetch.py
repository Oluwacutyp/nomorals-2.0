"""OCR live fetch: GitHub compare/PR fetched inside merge_gate.

The connector is injected (fake here, vault-connected in the
registered tool); the door validates repo/refs/PR before any
fetch, re-checks the PR head after listing files, names fetch
failures without echoing exception detail or patch text, and
plans through the same changeset builder as review_repo_plan.
"""
import json
import sys
import types
import unittest

from nomorals.tools import merge_gate as mg
from nomorals.tools.merge_gate import (
    MERGE_GATE_ACTIONS, merge_gate, review_live_plan)

BASE = "a" * 40
HEAD = "b" * 40
RULES = json.dumps({"rules": [
    {"id": "py", "pattern": "*.py", "text": "python rules"}]})


def file_entry(path="src/a.py", patch=None, **over):
    entry = {"filename": path, "status": "modified",
             "additions": 2, "deletions": 1,
             "patch": patch if patch is not None else
             "@@ -1,2 +1,3 @@\n x = 1\n+y = compute(x)\n z = 2"}
    entry.update(over)
    return entry


class FakeGitHub:
    def __init__(self, compare=None, pull=None, files=None,
                 pull_again=None, error=None):
        self.compare = compare
        self.pull = pull
        self.files = files
        self.pull_again = pull_again
        self.error = error
        self.calls = []

    def _maybe_raise(self):
        if self.error is not None:
            raise self.error

    def get_compare(self, repo, base, head):
        self.calls.append(("compare", repo, base, head))
        self._maybe_raise()
        return self.compare

    def get_pull_request(self, repo, number):
        self.calls.append(("pull", repo, number))
        self._maybe_raise()
        if self.pull_again is not None and \
                sum(1 for c in self.calls if c[0] == "pull") > 1:
            return self.pull_again
        return self.pull

    def list_pull_files(self, repo, number, limit=100):
        self.calls.append(("files", repo, number, limit))
        self._maybe_raise()
        return self.files


def compare_payload(files=None):
    return {"base_commit": {"sha": BASE},
            "merge_base_commit": {"sha": BASE},
            "commits": [{"sha": HEAD}],
            "files": files if files is not None
            else [file_entry()]}


def pull_payload(**over):
    pull = {"number": 7, "base_sha": BASE, "head_sha": HEAD,
            "changed_files": 1}
    pull.update(over)
    return pull


class LiveCompareTests(unittest.TestCase):
    def test_compare_fetch_plans_ready(self):
        fake = FakeGitHub(compare=compare_payload())
        out = review_live_plan(
            request=json.dumps({"repo": "owner/repo",
                                "base": "main", "head": "feat"}),
            constraints=RULES, connector=fake)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["fetched"], "compare")
        self.assertEqual(out["result"]["status"], "ready")
        self.assertEqual(out["result"]["head_sha"], HEAD)
        self.assertEqual(fake.calls,
                         [("compare", "owner/repo", "main", "feat")])

    def test_compare_incomplete_downgrades_partial(self):
        fake = FakeGitHub(compare=compare_payload(files=[
            file_entry(patch="", additions=50, deletions=0)]))
        out = review_live_plan(
            request=json.dumps({"repo": "owner/repo",
                                "base": BASE, "head": HEAD}),
            constraints=RULES, connector=fake)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["result"]["status"], "partial")
        self.assertEqual(out["incomplete"][0]["reason"],
                         "patch_missing")

    def test_secret_patch_never_echoed(self):
        secret = "AKIA-SECRET-PATCH-TEXT"
        fake = FakeGitHub(compare=compare_payload(files=[
            file_entry(path=".env",
                       patch=f"@@ -1 +1 @@\n+KEY={secret}")]))
        out = review_live_plan(
            request=json.dumps({"repo": "owner/repo",
                                "base": "main", "head": "feat"}),
            constraints=RULES, connector=fake)
        self.assertNotIn(secret, json.dumps(out))


class LivePullTests(unittest.TestCase):
    def test_pull_fetch_plans_and_rechecks_head(self):
        fake = FakeGitHub(pull=pull_payload(),
                          files=[file_entry()])
        out = review_live_plan(
            request=json.dumps({"repo": "owner/repo",
                                "pull_number": 7}),
            constraints=RULES, connector=fake)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["fetched"], "pull_request")
        self.assertEqual(out["result"]["status"], "ready")
        self.assertEqual([c[0] for c in fake.calls],
                         ["pull", "files", "pull"])

    def test_pull_head_moved_during_fetch_stale_zero_packets(self):
        fake = FakeGitHub(
            pull=pull_payload(), files=[file_entry()],
            pull_again=pull_payload(head_sha="c" * 40))
        out = review_live_plan(
            request=json.dumps({"repo": "owner/repo",
                                "pull_number": 7}),
            constraints=RULES, connector=fake)
        self.assertFalse(out["ok"])
        self.assertEqual(out["result"]["status"], "stale_head")
        self.assertEqual(out["result"]["packets"], [])

    def test_pull_pagination_cap_named_partial(self):
        fake = FakeGitHub(
            pull=pull_payload(changed_files=400),
            files=[file_entry()])
        out = review_live_plan(
            request=json.dumps({"repo": "owner/repo",
                                "pull_number": 7}),
            constraints=RULES, connector=fake)
        self.assertEqual(out["result"]["status"], "partial")
        self.assertIn("files_pagination_cap",
                      [i["reason"] for i in out["incomplete"]])
        self.assertEqual(fake.calls[1][3], 300)


class RefusalTests(unittest.TestCase):
    def test_garbage_refused_before_fetch_no_echo(self):
        fake = FakeGitHub(compare=compare_payload())
        for request, field in (
                ({"repo": "no-slash", "base": "main",
                  "head": "feat"}, "request.repo"),
                ({"repo": "owner/repo", "base": "../etc",
                  "head": "feat"}, "request.base"),
                ({"repo": "owner/repo", "base": "main",
                  "head": "-x"}, "request.head"),
                ({"repo": "owner/repo", "pull_number": 0},
                 "request.pull_number"),
                ({"repo": "owner/repo", "pull_number": True},
                 "request.pull_number"),
                ({"repo": "owner/repo", "base": "main",
                  "head": "feat", "pull_number": 7}, "request"),
                ({"repo": "owner/repo"}, "request"),
                ({"repo": "owner/repo", "pull_number": 7,
                  "token": "SECRET-VALUE"}, "request")):
            out = review_live_plan(
                request=json.dumps(request), connector=fake)
            self.assertFalse(out["ok"], request)
            self.assertEqual(out["field"], field, request)
            self.assertNotIn("SECRET-VALUE", json.dumps(out))
        self.assertEqual(fake.calls, [])

    def test_fetch_errors_named_detail_not_echoed(self):
        class Boom(Exception):
            def __init__(self, status):
                super().__init__("SECRET-DETAIL rate limit")
                self.status_code = status
        for status, kind in ((429, "github_rate_limited"),
                             (404, "github_not_found"),
                             (401, "github_not_connected"),
                             (403, "github_rate_limited"),
                             (500, "github_fetch_failed")):
            fake = FakeGitHub(error=Boom(status))
            out = review_live_plan(
                request=json.dumps({"repo": "owner/repo",
                                    "pull_number": 7}),
                connector=fake)
            self.assertFalse(out["ok"])
            self.assertEqual(out["error_kind"], kind, status)
            self.assertNotIn("SECRET-DETAIL", json.dumps(out))

    def test_pure_door_named_refusal_no_network(self):
        out = merge_gate(
            action="review_live_plan",
            request=json.dumps({"repo": "owner/repo",
                                "pull_number": 7}))
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"],
                         "github_not_connected")
        self.assertIn("review_live_plan", MERGE_GATE_ACTIONS)
        status = merge_gate(action="status")
        self.assertEqual(status["live_fetch_action"],
                         "review_live_plan")


class RegisterTests(unittest.TestCase):
    def test_register_net_out_only_for_live_action(self):
        policy = types.ModuleType("nomorals.core.policy")

        class Capability:
            NET_OUT = "net.out"
            VERIFY_RUN = "verify.run"
        policy.Capability = Capability
        saved = sys.modules.get("nomorals.core.policy")
        sys.modules["nomorals.core.policy"] = policy
        captured = {}

        class FakeRegistry:
            context = "CTX"

            def register(self, name, **kwargs):
                captured["name"] = name
                captured.update(kwargs)

                def deco(fn):
                    captured["fn"] = fn
                    return fn
                return deco
        try:
            mg.register(FakeRegistry())
        finally:
            if saved is None:
                sys.modules.pop("nomorals.core.policy", None)
            else:
                sys.modules["nomorals.core.policy"] = saved
        self.assertEqual(captured["capability"], "net.out")
        caps = captured["action_capabilities"]
        self.assertEqual(caps["review_live_plan"], "net.out")
        self.assertEqual(caps["review_repo_plan"], "verify.run")
        self.assertTrue(captured["annotations"]["open_world"])
        self.assertTrue(captured["annotations"]["read_only"])
        seen = {}
        original = mg.review_live_plan
        mg.review_live_plan = lambda **kw: seen.update(kw) or {
            "ok": True}
        try:
            out = captured["fn"](
                action="review_live_plan", request="{}",
                constraints="")
        finally:
            mg.review_live_plan = original
        self.assertTrue(out["ok"])
        self.assertEqual(seen["context"], "CTX")


if __name__ == "__main__":
    unittest.main()
