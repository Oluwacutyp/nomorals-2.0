"""Wave-1 quality/reliability/speed parity probes tests.

Network is injected: every rung answer below is a fixture, and the
tests assert provenance labelling, SSRF refusal shapes, plan-not-
bytes honesty and elapsed reporting — never live third parties.
"""
import json
import threading
import unittest

from nomorals.tools.parity_probes import (
    _doh_cache_clear, _doh_cache_stats, _public_host,
    _public_host_detail, classify_url, download_plan,
    parity_probes)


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
        def fetch(url, timeout):
            if "indicator/SP.POP.TOTL" in url:
                payload = [{"page": 1}, [
                    {"date": "2026", "value": None},
                    {"date": "2025", "value": 237527782}]]
            else:
                payload = [{"page": 1}, [
                    {"id": "NGA", "iso2Code": "NG", "name": "Nigeria",
                     "region": {"id": "SSF",
                                "value": "Sub-Saharan Africa "},
                     "adminregion": {"value": "SSA "},
                     "incomeLevel": {"value": "Lower middle income"},
                     "capitalCity": "Abuja", "latitude": "9.05804",
                     "longitude": "7.48906"},
                    {"id": "SSF", "iso2Code": "ZG",
                     "name": "Sub-Saharan Africa",
                     "region": {"id": "NA", "value": "Aggregates"}}]]
            return 200, {}, json.dumps(payload).encode()

        out = parity_probes("country", "Nigeria", fetcher=fetch)
        match = out["data"]["matches"][0]
        self.assertEqual(out["rung"], "worldbank.org")
        self.assertEqual(match["cca2"], "NG")
        self.assertEqual(match["cca3"], "NGA")
        self.assertEqual(match["capital"], ["Abuja"])
        self.assertEqual(match["population"], 237527782)
        self.assertEqual(match["population_year"], "2025")
        self.assertIsNone(match["languages"])
        out = parity_probes("country", "NG", fetcher=fetch)
        self.assertEqual(len(out["data"]["matches"]), 1)
        self.assertEqual(out["data"]["matches"][0]["name"], "Nigeria")
        out = parity_probes("country", "Sub-Saharan", fetcher=fetch)
        self.assertEqual(out["error_kind"], "not_found")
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
        self.assertEqual(out["doh_cache"]["max_entries"], 256)
        self.assertFalse(parity_probes("nope")["ok"])
        self.assertFalse(parity_probes("dns", "x" * 3000)["ok"])


if __name__ == "__main__":
    unittest.main()


class LiveProofRegressionTests(unittest.TestCase):
    """Shapes captured live 2026-12-26 (see live-proof report)."""

    def test_country_deprecated_shape_named_not_crash(self):
        # The old restcountries envelope must never crash the rung;
        # on the World Bank rung it is an unexpected shape, named.
        out = parity_probes("country", "Nigeria", fetcher=fetcher_for(
            {"success": False, "data": None, "errors": [
                {"message": "This API version has been deprecated."}]}))
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "rung_down")
        self.assertIn("worldbank.org", out["error"])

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


class DohGuardTests(unittest.TestCase):
    def setUp(self):
        _doh_cache_clear()

    """Fake-IP egress: 198.18/15 only with DoH-verified global."""

    def test_global_local_needs_no_doh(self):
        def doh(host, timeout):
            raise AssertionError("DoH must not be called")

        self.assertIsNone(_public_host(
            "example.com", resolver=lambda h: ["93.184.216.34"],
            doh=doh))

    def test_fake_ip_with_public_doh_passes(self):
        self.assertIsNone(_public_host(
            "example.com", resolver=lambda h: ["198.18.192.219"],
            doh=lambda h, t: ["93.184.216.34",
                              "2606:2800:21f:cb07::1"]))

    def test_fake_ip_with_private_doh_refused(self):
        problem = _public_host(
            "evil.example.com", resolver=lambda h: ["198.18.0.7"],
            doh=lambda h, t: ["10.0.0.5"])
        self.assertIn("DoH", problem)
        self.assertIn("non-public", problem)

    def test_fake_ip_with_doh_failure_refused(self):
        def doh(host, timeout):
            raise ValueError("DoH lookup failed: URLError")

        problem = _public_host(
            "example.com", resolver=lambda h: ["198.19.0.7"], doh=doh)
        self.assertIn("verification failed", problem)

    def test_private_local_never_rescued_by_doh(self):
        problem = _public_host(
            "internal.example.com",
            resolver=lambda h: ["192.168.1.10"],
            doh=lambda h, t: ["93.184.216.34"])
        self.assertIn("non-public", problem)

    def test_literal_fake_and_loopback_refused(self):
        self.assertIn("non-public", _public_host("198.18.192.219"))
        self.assertIn("non-public", _public_host("127.0.0.1"))
        self.assertIn("local", _public_host("localhost"))


class DohPinTests(unittest.TestCase):
    """Cache pinning over the DoH guard: fresh pin hits, expired
    re-verify, mismatch/private/failure negative caching, caps
    refused by name, pins never rescue local refusals. Mirrored
    verbatim in the sibling organ's suite to pin parity."""

    def setUp(self):
        _doh_cache_clear()
        self.now = [1000.0]
        self.clock = lambda: self.now[0]
        self.fake = lambda h: ["198.18.192.219"]
        self.calls = [0]

    def doh_returning(self, answers):
        def doh(host, timeout):
            self.calls[0] += 1
            return list(answers)
        return doh

    def guard(self, host="example.com", doh=None, resolver=None):
        return _public_host_detail(
            host, resolver=resolver or self.fake, doh=doh,
            clock=self.clock)

    def test_pin_hit_skips_doh_and_names_provenance(self):
        doh = self.doh_returning(
            ["93.184.216.34", "2606:2800:21f:cb07::1"])
        problem, prov = self.guard(doh=doh)
        self.assertIsNone(problem)
        self.assertEqual(prov["source"], "doh-verified")
        self.assertEqual(prov["families"], [4, 6])

        def forbidden(host, timeout):
            raise AssertionError("fresh pin must not re-query DoH")

        problem, prov = self.guard(doh=forbidden)
        self.assertIsNone(problem)
        self.assertEqual(prov["source"], "doh-cache-pin")
        self.assertIn("93.184.216.34", prov["addresses"])
        stats = _doh_cache_stats()
        self.assertEqual(
            (stats["hits"], stats["misses"], stats["entries"],
             stats["positive"], stats["negative"]),
            (1, 1, 2, 2, 0))

    def test_expired_pin_reverifies_same_set(self):
        doh = self.doh_returning(["93.184.216.34"])
        self.assertIsNone(self.guard(doh=doh)[0])
        self.now[0] += 61.0  # past the 60s default seam TTL
        problem, prov = self.guard(doh=doh)
        self.assertIsNone(problem)
        self.assertEqual(prov["source"], "doh-reverify")
        self.assertEqual(self.calls[0], 2)
        self.assertEqual(_doh_cache_stats()["expired_reverify"], 1)

    def test_mismatch_negative_cached_then_stable_repin(self):
        self.assertIsNone(self.guard(
            doh=self.doh_returning(["93.184.216.34"]))[0])
        self.now[0] += 61.0
        rotated = self.doh_returning(["93.184.216.35"])
        problem, prov = self.guard(doh=rotated)
        self.assertIn("pin mismatch", problem)
        self.assertEqual(prov["source"], "doh-pin-mismatch")
        calls = self.calls[0]

        def forbidden(host, timeout):
            raise AssertionError("negative cache must not re-query")

        problem, prov = self.guard(doh=forbidden)
        self.assertIn("negative cache", problem)
        self.assertEqual(prov["source"], "doh-negative-cache")
        self.assertEqual(self.calls[0], calls)
        self.now[0] += 31.0  # past the 30s negative TTL
        problem, prov = self.guard(doh=rotated)
        self.assertIsNone(problem)
        self.assertEqual(prov["source"],
                         "doh-repin-after-stable-mismatch")
        stats = _doh_cache_stats()
        self.assertEqual(
            (stats["pin_mismatches"], stats["repins"],
             stats["negative_hits"]), (1, 1, 1))

    def test_private_reanswer_refused_and_negative_cached(self):
        self.assertIsNone(self.guard(
            doh=self.doh_returning(["93.184.216.34"]))[0])
        self.now[0] += 61.0
        problem, prov = self.guard(
            doh=self.doh_returning(["10.0.0.5"]))
        self.assertIn("non-public", problem)
        self.assertEqual(prov["source"], "doh-private-reanswer")
        problem, prov = self.guard(
            doh=self.doh_returning(["93.184.216.34"]))
        self.assertIn("negative cache", problem)
        self.assertEqual(prov["source"], "doh-negative-cache")

    def test_doh_failure_negative_cached_then_recovers(self):
        def broken(host, timeout):
            self.calls[0] += 1
            raise ValueError("DoH lookup failed: URLError")

        problem, _prov = self.guard(doh=broken)
        self.assertIn("verification failed", problem)
        problem, prov = self.guard(doh=broken)
        self.assertIn("negative cache", problem)
        self.assertEqual(self.calls[0], 1)  # second call cached
        self.now[0] += 31.0
        problem, prov = self.guard(
            doh=self.doh_returning(["93.184.216.34"]))
        self.assertIsNone(problem)
        self.assertEqual(prov["source"], "doh-verified")

    def test_pin_never_rescues_private_local_or_literal(self):
        self.assertIsNone(self.guard(
            doh=self.doh_returning(["93.184.216.34"]))[0])
        problem, _prov = self.guard(
            doh=self.doh_returning(["93.184.216.34"]),
            resolver=lambda h: ["192.168.1.10"])
        self.assertIn("non-public", problem)
        self.assertIn("non-public", _public_host("198.18.192.219"))
        self.assertIn("local", _public_host("localhost"))

    def test_caps_refuse_named_not_clamped(self):
        many = [f"93.184.216.{n}" for n in range(1, 34)]  # 33 > 32
        problem, prov = self.guard(doh=self.doh_returning(many))
        self.assertIn("pin cap", problem)
        self.assertIn("not clamped", problem)
        self.assertEqual(prov["source"], "doh-pin-cap-refused")
        _doh_cache_clear()
        doh = self.doh_returning(
            ["93.184.216.34", "2606:2800:21f:cb07::1"])
        for n in range(128):  # 128 hosts x 2 families = 256 cap
            self.assertIsNone(self.guard(
                host=f"h{n}.example.com", doh=doh)[0])
        problem, prov = self.guard(host="overflow.example.com",
                                   doh=doh)
        self.assertIn("pin cache cap", problem)
        self.assertIn("not clamped or evicted", problem)
        self.assertEqual(prov["source"], "doh-cache-cap-refused")
        self.assertGreaterEqual(_doh_cache_stats()["cap_refusals"], 1)

    def test_ttl_bounded_and_family_keyed(self):
        doh = self.doh_returning(
            [("93.184.216.34", 100_000), ("2606:2800:21f:cb07::1", 10)])
        problem, prov = self.guard(doh=doh)
        self.assertIsNone(problem)
        self.assertEqual(prov["pin_ttl_s"], {"4": 300.0, "6": 10.0})
        self.now[0] += 11.0  # IPv6 pin expired, IPv4 still fresh
        problem, prov = self.guard(doh=doh)
        self.assertIsNone(problem)
        self.assertEqual(prov["source"], "doh-reverify")
        self.assertEqual(self.calls[0], 2)

    def test_thread_safe_concurrent_pin_hits(self):
        self.assertIsNone(self.guard(
            doh=self.doh_returning(["93.184.216.34"]))[0])
        results = []

        def hit():
            results.append(self.guard(
                doh=self.doh_returning(["93.184.216.34"]))[0])

        threads = [threading.Thread(target=hit) for _ in range(16)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(results, [None] * 16)
        self.assertEqual(_doh_cache_stats()["hits"], 16)
