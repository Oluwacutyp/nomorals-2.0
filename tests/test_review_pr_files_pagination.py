"""OCR PR-files pagination past the old 300 cap.

The PR files endpoint paginates; the review door and the
keyless connector used to stop at 300 (the compare ceiling),
so a >300-file PR was always named-incomplete.  Both routes
now page to a hard 3000 ceiling, garbage is refused before
any call without echo, and a PR past the ceiling stays
partial with the ceiling named.
"""
import json
import unittest

from nomorals.connectors.github import (
    PR_FILES_CEILING, GitHubConnector, GitHubError)
from nomorals.tools.merge_gate import review_live_plan

BASE = "a" * 40
HEAD = "b" * 40
RULES = json.dumps({"rules": [
    {"id": "py", "pattern": "*.py", "text": "python rules"}]})


def file_entry(path="src/a.py", patch=None):
    return {"filename": path, "status": "modified",
            "additions": 2, "deletions": 1,
            "patch": patch if patch is not None else
            "@@ -1,2 +1,3 @@\n x = 1\n+y = compute(x)\n z = 2"}


def many(n):
    return [file_entry(path=f"src/f{i}.py") for i in range(n)]


class FakeGitHub:
    """Both routes; records the limit each was asked for."""

    def __init__(self, changed, files):
        self.pull = {"number": 7, "base_sha": BASE,
                     "head_sha": HEAD, "changed_files": changed}
        self.files = files
        self.calls = []

    def get_compare(self, repo, base, head):
        raise AssertionError("compare unused")

    def get_public_compare(self, repo, base, head):
        raise AssertionError("public compare unused")

    def get_pull_request(self, repo, number):
        self.calls.append(("pull", repo, number))
        return self.pull

    def get_public_pull_request(self, repo, number):
        self.calls.append(("public_pull", repo, number))
        return self.pull

    def list_pull_files(self, repo, number, limit=100):
        self.calls.append(("files", repo, number, limit))
        return self.files

    def list_public_pull_files(self, repo, number, limit=100):
        self.calls.append(("public_files", repo, number, limit))
        return self.files


def plan(fake, keyless=False):
    request = {"repo": "owner/repo", "pull_number": 7}
    if keyless:
        request["fetch_mode"] = "keyless_public"
    return review_live_plan(
        request=json.dumps(request), constraints=RULES,
        connector=fake)


class DoorPaginationTests(unittest.TestCase):
    def test_450_file_pr_plans_ready_connected(self):
        fake = FakeGitHub(450, many(450))
        out = plan(fake)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["result"]["status"], "ready")
        self.assertEqual(fake.calls[1][3], 450)

    def test_450_file_pr_plans_ready_keyless(self):
        fake = FakeGitHub(450, many(450))
        out = plan(fake, keyless=True)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["fetch_route"], "keyless_public")
        self.assertEqual(out["result"]["status"], "ready")
        self.assertEqual(fake.calls[1][0], "public_files")
        self.assertEqual(fake.calls[1][3], 450)

    def test_past_ceiling_partial_ceiling_named(self):
        fake = FakeGitHub(3500, many(10))
        out = plan(fake)
        self.assertEqual(fake.calls[1][3], PR_FILES_CEILING)
        self.assertEqual(out["result"]["status"], "partial")
        caps = [i for i in out["incomplete"]
                if i["reason"] == "files_pagination_cap"]
        self.assertEqual(len(caps), 1)
        self.assertIn("3000", caps[0]["detail"])
        self.assertIn("3500", caps[0]["detail"])

    def test_secret_patch_never_echoed_past_300(self):
        secret = "SECRET-VALUE-301"
        files = many(300) + [file_entry(
            path=".env",
            patch=f"@@ -1 +1 @@\n+KEY={secret}")]
        fake = FakeGitHub(301, files)
        out = plan(fake)
        self.assertNotIn(secret, json.dumps(out))


class FakeResponse:
    def __init__(self, payload):
        self.status = 200
        self.headers = {}
        self._payload = payload

    @property
    def ok(self):
        return True

    @property
    def text(self):
        return json.dumps(self._payload)

    def json(self):
        return self._payload


class ConnectorPaginationTests(unittest.TestCase):
    def test_public_pages_past_300_no_authorization(self):
        pages = [many(100) for _ in range(4)] + [many(50)]
        calls = []

        class Http:
            def get(self, url, **kw):
                calls.append(kw)
                return FakeResponse(pages.pop(0))

        conn = GitHubConnector(None, http=Http())
        files = conn.list_public_pull_files(
            "owner/repo", 7, limit=450)
        self.assertEqual(len(files), 450)
        self.assertEqual(
            [c["params"]["page"] for c in calls],
            [1, 2, 3, 4, 5])
        for call in calls:
            self.assertNotIn(
                "Authorization", call.get("headers") or {})

    def test_connected_limit_capped_at_ceiling(self):
        conn = GitHubConnector(None)
        seen = {}

        def fake_list_all(path, params=None, *, limit=100):
            seen["path"] = path
            seen["limit"] = limit
            return many(3)

        conn._list_all = fake_list_all
        files = conn.list_pull_files(
            "owner/repo", 7, limit=99999)
        self.assertEqual(seen["limit"], PR_FILES_CEILING)
        self.assertEqual(len(files), 3)

    def test_garbage_refused_before_call_no_echo(self):
        conn = GitHubConnector(None)
        conn._list_all = lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("api called"))
        for method in (conn.list_pull_files,
                       conn.list_public_pull_files):
            for args, kw in (
                    (("no-slash", 7), {}),
                    (("owner/repo", 0), {}),
                    (("owner/repo", True), {}),
                    (("owner/repo", 7), {"limit": 0}),
                    (("owner/repo", 7), {"limit": -5}),
                    (("owner/repo", 7), {"limit": "SECRET"}),
                    (("owner/repo", 7), {"limit": True})):
                with self.assertRaises(GitHubError) as ctx:
                    method(*args, **kw)
                self.assertNotIn("SECRET", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
