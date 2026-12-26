"""Parity missing-slices organ: injected fixtures, no live third
parties. Plans must stay labelled plans; presence/absence honesty
and the shoob identity gap are pinned here."""

from __future__ import annotations

import json
import unittest

from nomorals.tools.parity_missing import (
    _public_host, classify_url, parity_missing)


def _fetcher(routes):
    def fetch(url, timeout):
        for needle, (status, body) in routes.items():
            if needle in url:
                if isinstance(body, (dict, list)):
                    body = json.dumps(body).encode()
                elif isinstance(body, str):
                    body = body.encode()
                return status, {"Content-Type": "application/json"}, body
        return 404, {}, b"{}"

    return fetch


def _arena(action="status", **kw):
    if action == "status":
        return {"ok": True, "action": "status",
                "actions": ["search", "collection", "profile"]}
    if action == "search":
        return {"ok": True, "action": "search", "cards": [
            {"name": "Luffy", "series": "One Piece"},
            {"name": "Zoro", "series": "One Piece"},
            {"name": "Naruto", "series": "Naruto"}]}
    if action == "collection":
        return {"ok": True, "action": "collection", "cards": [
            {"name": "Luffy", "series": "One Piece"},
            {"name": "Zoro", "series": "One Piece"}]}
    if action == "profile":
        return {"ok": True, "action": "profile",
                "player": kw.get("player"), "coins": 10}
    return {"ok": False, "error_kind": "bad_input", "error": "no"}


class PlanTests(unittest.TestCase):
    def test_apple_alias_plan(self):
        out = parity_missing(
            action="apple",
            url="https://music.apple.com/us/album/x/1234567890")
        self.assertTrue(out["ok"])
        self.assertEqual(out["family"], "apple")
        self.assertEqual(out["alias_of"], "applemusic")
        self.assertEqual(out["canonical_id"], "1234567890")
        self.assertIn("plan only", out["claim"])

    def test_xhs_alias_plan(self):
        out = parity_missing(
            action="plan",
            url="https://www.xiaohongshu.com/explore/64abc123def456")
        self.assertEqual(out["family"], "xhs")
        self.assertEqual(out["alias_of"], "rednote")
        self.assertEqual(out["canonical_id"], "64abc123def456")

    def test_drama_family_plans(self):
        cases = {
            "dramaboxshare":
                "https://dramaboxshare.com/drama/abc123",
            "dramafren": "https://dramafren.com/watch/xyz789",
            "flextv": "https://flextv.cc/episode/ep42",
            "flickreels": "https://flickreels.com/reel/r99",
        }
        for family, url in cases.items():
            out = parity_missing(action=family, url=url)
            self.assertTrue(out["ok"], family)
            self.assertEqual(out["family"], family)
            self.assertTrue(out["canonical_id"], family)
            self.assertEqual(out["rungs"][0], "streaming-discovery")
            self.assertNotIn("download_url", out)

    def test_family_mismatch_refused(self):
        out = parity_missing(action="flextv",
                             url="https://dramafren.com/watch/xyz789")
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "bad_input")

    def test_unknown_host_and_credentials_refused(self):
        self.assertFalse(classify_url("https://example.com/x")["ok"])
        self.assertFalse(
            classify_url("https://u:p@flextv.cc/watch/1")["ok"])
        self.assertFalse(classify_url("not a url")["ok"])

    def test_senthamil_search_plan_no_results_invented(self):
        out = parity_missing(action="senthamil", query="vikram",
                             page=2)
        self.assertTrue(out["ok"])
        self.assertEqual(out["data"]["results"], [])
        self.assertEqual(out["data"]["page"], 2)
        self.assertIn("plan only", out["claim"])

    def test_cinesubz_base_search_download(self):
        base = parity_missing(action="cinesubz", page=1)
        self.assertEqual(base["data"]["slices"],
                         ["base", "search", "download"])
        search = parity_missing(action="cinesubz_search",
                                query="dune")
        self.assertEqual(search["data"]["results"], [])
        plan = parity_missing(
            action="cinesubz_download",
            url="https://cinesubz.co/movies/dune-part-two-2024")
        self.assertEqual(plan["family"], "cinesubz")
        self.assertEqual(plan["canonical_id"], "dune-part-two-2024")


class PresenceAndAppsTests(unittest.TestCase):
    def test_snapinfo_present_only_when_proved(self):
        fetch = _fetcher({"snapchat.com/add/octocat":
                          (200, "<html>octocat on Snapchat</html>")})
        out = parity_missing(action="snapinfo", username="octocat",
                             fetcher=fetch)
        self.assertEqual(out["data"]["verdict"], "present")

    def test_snapinfo_absence_never_claimed(self):
        fetch = _fetcher({"snapchat.com/add/": (404, "nope")})
        out = parity_missing(action="snapinfo", username="ghost99",
                             fetcher=fetch)
        self.assertEqual(out["data"]["verdict"], "unknown")
        self.assertIn("absence is", out["claim"])

    def test_apkversions_fixture_shape(self):
        fetch = _fetcher({"f-droid.org/api/v1/packages/": (200, {
            "packageName": "org.example.app",
            "suggestedVersionCode": 12,
            "packages": [
                {"versionName": "1.2", "versionCode": 12},
                {"versionName": "1.1", "versionCode": 11}]})})
        out = parity_missing(action="apkversions",
                             package="org.example.app", fetcher=fetch)
        self.assertTrue(out["ok"])
        self.assertEqual(out["data"]["count"], 2)
        self.assertEqual(out["data"]["versions"][0]["version_code"],
                         12)

    def test_apkversions_not_found_named(self):
        out = parity_missing(action="apkversions",
                             package="org.missing.app",
                             fetcher=_fetcher({}))
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "not_found")

    def test_fdroid_search_parses_package_links(self):
        # Live search-host shape: absolute links, no trailing slash.
        html = ('<a href="https://f-droid.org/en/packages/'
                'org.example.app">x</a>'
                '<a href="https://f-droid.org/en/packages/'
                'org.other.app">y</a>'
                '<a href="https://f-droid.org/en/packages/'
                'org.example.app">dup</a>')
        seen = {}

        def fetch(url, timeout):
            seen["url"] = url
            return 200, {}, html.encode()
        out = parity_missing(action="fdroid", query="example",
                             fetcher=fetch)
        self.assertEqual(
            [p["package"] for p in out["data"]["packages"]],
            ["org.example.app", "org.other.app"])
        # Regression: the generic listing page ignores ?q= live.
        self.assertIn("search.f-droid.org/?q=example", seen["url"])

    def test_fdroid_package_query_delegates(self):
        fetch = _fetcher({"f-droid.org/api/v1/packages/": (200, {
            "suggestedVersionCode": 1,
            "packages": [{"versionName": "1.0", "versionCode": 1}]})})
        out = parity_missing(action="fdroid",
                             query="org.example.app", fetcher=fetch)
        self.assertEqual(out["action"], "apkversions")


class ShoobTests(unittest.TestCase):
    def test_shoob_base_series_inventory_user(self):
        base = parity_missing(action="shoob", arena=_arena)
        self.assertEqual(base["data"]["slice"], "base")
        series = parity_missing(action="shoob_series", query="luffy",
                                arena=_arena)
        names = [row["series"] for row in series["data"]["series"]]
        self.assertEqual(names, ["Naruto", "One Piece"])
        inventory = parity_missing(action="shoob_inventory",
                                   player="Anu", query="luffy",
                                   arena=_arena)
        self.assertEqual(inventory["data"]["count"], 1)
        user = parity_missing(action="shoob_user", player="Anu",
                              arena=_arena)
        self.assertEqual(user["data"]["profile"]["player"], "Anu")
        for out in (base, series, inventory, user):
            self.assertIn("not a shoob.gg account", out["claim"])

    def test_shoob_inventory_needs_user(self):
        out = parity_missing(action="shoob_inventory", arena=_arena)
        self.assertFalse(out["ok"])

    def test_status_names_proof_levels(self):
        out = parity_missing(action="status")
        self.assertTrue(out["ok"])
        self.assertIn("live proof", out["proof_level"])
        self.assertIn("snapinfo", out["families"]["presence"])


if __name__ == "__main__":
    unittest.main()


class DohGuardTests(unittest.TestCase):
    """Fake-IP egress: 198.18/15 only with DoH-verified global."""

    def test_fake_ip_with_public_doh_passes(self):
        self.assertIsNone(_public_host(
            "f-droid.org", resolver=lambda h: ["198.18.192.222"],
            doh=lambda h, t: ["185.199.108.153"]))

    def test_fake_ip_private_or_failed_doh_refused(self):
        self.assertIn("non-public", _public_host(
            "evil.example.com", resolver=lambda h: ["198.18.0.7"],
            doh=lambda h, t: ["172.16.0.9"]))
        def doh(host, timeout):
            raise ValueError("DoH lookup failed: URLError")
        self.assertIn("verification failed", _public_host(
            "f-droid.org", resolver=lambda h: ["198.18.0.7"], doh=doh))

    def test_private_local_and_literal_never_rescued(self):
        self.assertIn("non-public", _public_host(
            "internal.example.com",
            resolver=lambda h: ["10.1.2.3"],
            doh=lambda h, t: ["185.199.108.153"]))
        self.assertIn("non-public", _public_host("198.18.192.222"))
        self.assertIn("local", _public_host("localhost"))
