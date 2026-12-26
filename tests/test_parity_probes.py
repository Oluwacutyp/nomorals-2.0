"""Wave-1 quality/reliability/speed parity probes tests.

Network is injected: every rung answer below is a fixture, and the
tests assert provenance labelling, SSRF refusal shapes, plan-not-
bytes honesty and elapsed reporting — never live third parties.
"""
import json
import unittest

from nomorals.tools.parity_probes import (
    classify_url, download_plan, parity_probes)


def fetcher_for(payload, status=200, headers=None):
    body = payload if isinstance(payload, bytes) else json.dumps(
        payload).encode()

    def fetch(url, timeout):
        return status, headers or {"Content-Type": "application/json"}, body

    return fetch


class QualityTests(unittest.TestCase):
    def test_dictionary_row_names_rung(self):
        out = parity_probes(
            "dictionary", "serendipity",
            fetcher=fetcher_for([{
                "word": "serendipity", "phonetic": "/s/",
                "meanings": [{"partOfSpeech": "noun", "definitions": [
                    {"definition": "happy chance"}]}]}]))
        self.assertTrue(out["ok"])
        self.assertEqual(out["rung"], "dictionaryapi.dev")
        self.assertIn("retrieved_at", out)

    def test_dictionary_rejects_phrase(self):
        out = parity_probes("dictionary", "two words",
                            fetcher=fetcher_for([]))
        self.assertFalse(out["ok"])

    def test_country_and_crypto(self):
        out = parity_probes("country", "Nigeria", fetcher=fetcher_for(
            [{"name": {"common": "Nigeria"}, "cca2": "NG",
              "capital": ["Abuja"]}]))
        self.assertEqual(out["data"]["matches"][0]["cca2"], "NG")
        out = parity_probes("crypto", "btc/usd", fetcher=fetcher_for(
            {"data": {"amount": "100", "currency": "USD"}}))
        self.assertEqual(out["data"]["pair"], "BTC-USD")
        self.assertIn("not a forecast", out["claim"])

    def test_manga_github_ipinfo(self):
        out = parity_probes("manga", "Berserk", fetcher=fetcher_for(
            {"data": [{"id": "x1", "attributes": {
                "title": {"en": "Berserk"}, "status": "ongoing"}}]}))
        self.assertEqual(out["data"]["matches"][0]["title"], "Berserk")
        out = parity_probes("github", "@octocat", fetcher=fetcher_for(
            {"login": "octocat", "public_repos": 8}))
        self.assertEqual(out["data"]["login"], "octocat")
        out = parity_probes("ipinfo", "127.0.0.1",
                            fetcher=fetcher_for({}))
        self.assertEqual(out["data"]["scope"], "non-public")
        out = parity_probes("ipinfo", "8.8.8.8", fetcher=fetcher_for(
            {"success": True, "ip": "8.8.8.8", "country": "US"}))
        self.assertEqual(out["rung"], "ipwho.is")

    def test_username_presence_scoped(self):
        def fetch(url, timeout):
            return (200 if "github" in url else 404), {}, b"{}"

        out = parity_probes("username", "octocat", fetcher=fetch)
        verdicts = {c["site"]: c["verdict"]
                    for c in out["data"]["checks"]}
        self.assertEqual(verdicts["github"], "present")
        self.assertEqual(verdicts["pypi"], "absent")
        self.assertIn("not claimed", out["claim"])

    def test_rung_down_named(self):
        out = parity_probes("country", "Nigeria",
                            fetcher=fetcher_for({}, status=503))
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "rung_down")


class ReliabilityTests(unittest.TestCase):
    def test_classify_families_and_ids(self):
        cases = [
            ("https://www.tiktok.com/@a/video/1234567890", "tiktok",
             "1234567890"),
            ("https://youtu.be/dQw4w9WgXcQ", "youtube", "dQw4w9WgXcQ"),
            ("https://www.instagram.com/reel/ABC123xyz/", "instagram",
             "ABC123xyz"),
            ("https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC",
             "spotify", "4uLU6hMCjMI75M1A2tKUQC"),
            ("https://www.bilibili.com/video/BV1xx411c7mD", "bilibili",
             "BV1xx411c7mD"),
            ("https://t.me/somechannel/42", "telegram", "somechannel"),
            ("https://example.com/video.mp4", "aio", None),
        ]
        for url, family, canonical in cases:
            out = classify_url(url)
            self.assertEqual(out["family"], family, url)
            self.assertEqual(out["canonical_id"], canonical, url)
            self.assertTrue(out["rungs"])

    def test_plan_is_not_bytes(self):
        out = download_plan("https://www.tiktok.com/@a/video/1234567")
        self.assertIn("plan only", out["claim"])
        self.assertNotIn("data", out)

    def test_bad_url_refused(self):
        self.assertFalse(classify_url("ftp://x/y")["ok"])
        self.assertFalse(download_plan("not a url")["ok"])


class SpeedTests(unittest.TestCase):
    def test_dns_email_subdomains(self):
        out = parity_probes("dns", "example.com", fetcher=fetcher_for(
            {"Answer": [{"data": "93.184.216.34"}]}))
        self.assertEqual(out["data"]["a_records"], ["93.184.216.34"])
        self.assertIn("elapsed_ms", out)
        out = parity_probes("email", "a@example.com",
                            fetcher=fetcher_for(
                                {"Answer": [{"data": "10 mx.example."}]}))
        self.assertTrue(out["data"]["deliverable_domain"])
        self.assertIn("not probed", out["claim"])
        out = parity_probes("subdomains", "example.com",
                            fetcher=fetcher_for(
                                [{"name_value": "www.example.com\n"
                                                "*.api.example.com\n"
                                                "evil.other.com"}]))
        self.assertEqual(out["data"]["subdomains"],
                         ["api.example.com", "www.example.com"])

    def test_curl_and_page_probes(self):
        html = (b"<html><head><title> Hi </title>"
                b'<meta name="description" content="desc"></head>'
                b'<body><a href="/x">x</a><img src="i">'
                b"<script src='s'></script></body></html>")
        out = parity_probes("page", "https://example.com/",
                            fetcher=fetcher_for(html))
        self.assertEqual(out["data"]["title"], "Hi")
        self.assertEqual(out["data"]["links"], 1)
        self.assertIn("not executed", out["claim"])
        out = parity_probes("curl", "https://example.com/",
                            fetcher=fetcher_for(b"ok"))
        self.assertEqual(out["data"]["status"], 200)
        self.assertIn("elapsed_ms", out)

    def test_status_and_unknown(self):
        out = parity_probes("status")
        self.assertEqual(set(out["families"]),
                         {"quality", "reliability", "speed"})
        self.assertFalse(parity_probes("nope")["ok"])
        self.assertFalse(parity_probes("dns", "x" * 3000)["ok"])


if __name__ == "__main__":
    unittest.main()


class LiveProofRegressionTests(unittest.TestCase):
    """Shapes captured live 2026-12-26 (see live-proof report)."""

    def test_country_deprecated_shape_named_not_crash(self):
        out = parity_probes("country", "Nigeria", fetcher=fetcher_for(
            {"success": False, "data": None, "errors": [
                {"message": "This API version has been deprecated."}]}))
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "rung_down")
        self.assertIn("deprecated", out["error"])

    def test_dictionary_404_is_not_found(self):
        out = parity_probes("dictionary", "zzqxnonexist",
                            fetcher=fetcher_for({}, status=404))
        self.assertEqual(out["error_kind"], "not_found")

    def test_null_mx_not_deliverable(self):
        out = parity_probes("email", "a@example.com",
                            fetcher=fetcher_for(
                                {"Answer": [{"data": "0 ."}]}))
        self.assertTrue(out["data"]["null_mx"])
        self.assertFalse(out["data"]["deliverable_domain"])
        self.assertIn("no mail", out["claim"])

    def test_manga_and_subdomains_shape_guards(self):
        out = parity_probes("manga", "Berserk",
                            fetcher=fetcher_for({"data": "nope"}))
        self.assertEqual(out["error_kind"], "rung_down")
        out = parity_probes("subdomains", "example.com",
                            fetcher=fetcher_for({"error": "x"}))
        self.assertEqual(out["error_kind"], "rung_down")
