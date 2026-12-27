"""OCR keyless public fetch: public-repo review without a token.

The connector public methods ride ``_public_api`` (api.github.com
pinned, no Authorization, no vault read); the merge_gate door
names ``fetch_mode=keyless_public`` vs ``connected`` in every
result/refusal (``fetch_route`` provenance), refuses garbage
before any fetch, and names private-or-missing / rate-limit /
moved-head / incomplete instead of faking a plan.
"""
import json
import unittest

from nomorals.connectors.github import GitHubConnector, GitHubError
from nomorals.tools.merge_gate import review_live_plan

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


class FakePublicGitHub:
    """Public methods only: connected methods must not be called."""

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

    def get_public_compare(self, repo, base, head):
        self.calls.append(("public_compare", repo, base, head))
        self._maybe_raise()
        return self.compare

    def get_public_pull_request(self, repo, number):
        self.calls.append(("public_pull", repo, number))
        self._maybe_raise()
        if self.pull_again is not None and \
                sum(1 for c in self.calls
                    if c[0] == "public_pull") > 1:
            return self.pull_again
        return self.pull

    def list_public_pull_files(self, repo, number, limit=100):
        self.calls.append(("public_files", repo, number, limit))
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


def keyless(request):
    return json.dumps({**request, "fetch_mode": "keyless_public"})


class KeylessDoorTests(unittest.TestCase):
    def test_keyless_compare_plans_with_provenance(self):
        fake = FakePublicGitHub(compare=compare_payload())
        out = review_live_plan(
            request=keyless({"repo": "owner/repo", "base": "main",
                             "head": "feat"}),
            constraints=RULES, connector=fake)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["fetch_route"], "keyless_public")
        self.assertEqual(out["result"]["status"], "ready")
        self.assertEqual(fake.calls, [(
            "public_compare", "owner/repo", "main", "feat")])

    def test_keyless_pull_rechecks_head(self):
        fake = FakePublicGitHub(pull=pull_payload(),
                                files=[file_entry()])
        out = review_live_plan(
            request=keyless({"repo": "owner/repo",
                             "pull_number": 7}),
            constraints=RULES, connector=fake)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["fetch_route"], "keyless_public")
        self.assertEqual([c[0] for c in fake.calls],
                         ["public_pull", "public_files",
                          "public_pull"])

    def test_keyless_moved_head_stale_zero_packets(self):
        fake = FakePublicGitHub(
            pull=pull_payload(), files=[file_entry()],
            pull_again=pull_payload(head_sha="c" * 40))
        out = review_live_plan(
            request=keyless({"repo": "owner/repo",
                             "pull_number": 7}),
            constraints=RULES, connector=fake)
        self.assertFalse(out["ok"])
        self.assertEqual(out["fetch_route"], "keyless_public")
        self.assertEqual(out["result"]["status"], "stale_head")
        self.assertEqual(out["result"]["packets"], [])

    def test_keyless_incomplete_downgrades_partial(self):
        fake = FakePublicGitHub(compare=compare_payload(files=[
            file_entry(patch="", additions=50, deletions=0)]))
        out = review_live_plan(
            request=keyless({"repo": "owner/repo", "base": BASE,
                             "head": HEAD}),
            constraints=RULES, connector=fake)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["result"]["status"], "partial")

    def test_keyless_secret_patch_never_echoed(self):
        secret = "sk-live-KEYLESSCANARY"
        fake = FakePublicGitHub(compare=compare_payload(files=[
            file_entry(path=".env",
                       patch=f"@@ -1 +1 @@\n+KEY={secret}")]))
        out = review_live_plan(
            request=keyless({"repo": "owner/repo", "base": "main",
                             "head": "feat"}),
            constraints=RULES, connector=fake)
        self.assertNotIn(secret, json.dumps(out))

    def test_garbage_fetch_mode_refused_pre_fetch_no_echo(self):
        fake = FakePublicGitHub(compare=compare_payload())
        out = review_live_plan(
            request=json.dumps(
                {"repo": "owner/repo", "base": "main",
                 "head": "feat", "fetch_mode": "token-please"}),
            constraints=RULES, connector=fake)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "bad_input")
        self.assertEqual(out["field"], "request.fetch_mode")
        self.assertNotIn("token-please", json.dumps(out))
        self.assertEqual(fake.calls, [])

    def test_garbage_repo_keyless_zero_calls(self):
        fake = FakePublicGitHub(compare=compare_payload())
        out = review_live_plan(
            request=keyless({"repo": "https://evil.example/x",
                             "base": "main", "head": "feat"}),
            constraints=RULES, connector=fake)
        self.assertEqual(out["error_kind"], "bad_input")
        self.assertEqual(out["field"], "request.repo")
        self.assertEqual(fake.calls, [])

    def test_keyless_404_named_not_found_or_private(self):
        fake = FakePublicGitHub(
            error=GitHubError("not found", status_code=404))
        out = review_live_plan(
            request=keyless({"repo": "owner/private",
                             "pull_number": 7}),
            constraints=RULES, connector=fake)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"],
                         "github_not_found_or_private")
        self.assertEqual(out["fetch_route"], "keyless_public")

    def test_keyless_rate_limit_named(self):
        for status in (403, 429):
            fake = FakePublicGitHub(error=GitHubError(
                "github unauthenticated rate limit hit",
                status_code=status))
            out = review_live_plan(
                request=keyless({"repo": "owner/repo",
                                 "base": "main", "head": "feat"}),
                constraints=RULES, connector=fake)
            self.assertEqual(out["error_kind"],
                             "github_rate_limited", out)

    def test_connected_provenance_unchanged(self):
        class FakeConnected(FakePublicGitHub):
            def get_compare(self, repo, base, head):
                self.calls.append(("compare", repo, base, head))
                return self.compare

            def get_pull_request(self, repo, number):
                raise AssertionError("connected pull unused")

            def list_pull_files(self, repo, number, limit=100):
                raise AssertionError("connected files unused")

        fake = FakeConnected(compare=compare_payload())
        out = review_live_plan(
            request=json.dumps({"repo": "owner/repo",
                                "base": "main", "head": "feat"}),
            constraints=RULES, connector=fake)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["fetch_route"], "connected")
        self.assertEqual(fake.calls[0][0], "compare")


class FakeResponse:
    def __init__(self, status=200, payload=None):
        self.status = status
        self.headers = {}
        self._payload = payload if payload is not None else {}

    @property
    def ok(self):
        return 200 <= self.status < 300

    @property
    def text(self):
        return json.dumps(self._payload)

    def json(self):
        return self._payload


class FakeHttp:
    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def get(self, url, **kw):
        self.calls.append({"url": url,
                           "headers": dict(kw.get("headers")
                                           or {}),
                           "params": kw.get("params")})
        for fragment, resp in self.routes:
            if fragment in url:
                return resp
        return FakeResponse(404, {"message": "not mocked"})


def public_connector(routes):
    http = FakeHttp(routes)
    # Vault-free by construction: public path never reads it.
    return GitHubConnector(None, http=http), http


class PublicConnectorTests(unittest.TestCase):
    def test_public_compare_no_authorization_host_pinned(self):
        raw = {"base_commit": {"sha": BASE},
               "merge_base_commit": {"sha": BASE},
               "commits": [{"sha": HEAD}],
               "files": [file_entry()]}
        conn, http = public_connector(
            [("/compare/main...feat", FakeResponse(200, raw))])
        out = conn.get_public_compare("owner/repo", "main", "feat")
        self.assertEqual(out["files"][0]["filename"], "src/a.py")
        self.assertFalse(out["files_at_ceiling"])
        self.assertEqual(len(http.calls), 1)
        self.assertTrue(http.calls[0]["url"].startswith(
            "https://api.github.com/repos/owner/repo/compare/"))
        self.assertNotIn("Authorization", http.calls[0]["headers"])

    def test_public_pull_and_files_paginate(self):
        page1 = [file_entry(path=f"src/f{i}.py")
                 for i in range(100)]
        page2 = [file_entry(path="src/last.py")]
        conn, http = public_connector([
            ("/pulls/7/files", FakeResponse(200, page1)),
        ])
        # Second page needs its own scripted answer.
        answers = [FakeResponse(200, page1),
                   FakeResponse(200, page2)]
        http.get = lambda url, **kw: (
            http.calls.append({"url": url,
                               "headers": kw.get("headers") or {},
                               "params": kw.get("params")}),
            answers.pop(0))[1]
        files = conn.list_public_pull_files(
            "owner/repo", 7, limit=300)
        self.assertEqual(len(files), 101)
        self.assertEqual([c["params"]["page"]
                          for c in http.calls], [1, 2])
        for call in http.calls:
            self.assertNotIn("Authorization", call["headers"])

    def test_public_garbage_never_calls_api_no_echo(self):
        conn, http = public_connector([])
        for call in (
                lambda: conn.get_public_compare(
                    "https://evil.example/x", "main", "feat"),
                lambda: conn.get_public_compare(
                    "owner/repo", "--upload-pack=x", "feat"),
                lambda: conn.get_public_pull_request(
                    "owner/repo", True),
                lambda: conn.list_public_pull_files(
                    "owner/repo", 0)):
            with self.assertRaises(GitHubError):
                call()
        self.assertEqual(http.calls, [])

    def test_public_404_and_rate_limit_named(self):
        conn, _ = public_connector(
            [("/pulls/7", FakeResponse(404, {}))])
        with self.assertRaises(GitHubError) as ctx:
            conn.get_public_pull_request("owner/private", 7)
        self.assertEqual(ctx.exception.status_code, 404)
        conn, _ = public_connector([(
            "/compare/",
            FakeResponse(429, {"message": "rate limit"}))])
        with self.assertRaises(GitHubError) as ctx:
            conn.get_public_compare("owner/repo", "main", "feat")
        self.assertEqual(ctx.exception.status_code, 429)
        self.assertIn("rate limit", str(ctx.exception))

    def test_public_actions_registered(self):
        for action in ("get_public_compare",
                       "get_public_pull_request",
                       "list_public_pull_files"):
            self.assertIn(action, GitHubConnector.PUBLIC_ACTIONS)
        self.assertNotIn("get_compare",
                         GitHubConnector.PUBLIC_ACTIONS)


if __name__ == "__main__":
    unittest.main()
