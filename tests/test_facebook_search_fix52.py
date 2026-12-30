"""Fix52: Facebook Search API breaker — Devon-native parity slice.

pakidev's facebook search is a key-gated scraper endpoint; Devon
never wraps it and never scrapes Facebook. The native slice is a
labelled lawful-rung plan: Graph Pages Search named as the gated
rung (Meta app review + token, never accepted here), a public
facebook.com search deep link the user opens themselves, and web
discovery. No results are invented, no source is queried.
"""

from __future__ import annotations

import unittest

from nomorals.tools.parity_missing import parity_missing


class FacebookSearchFix52Tests(unittest.TestCase):
    def test_pages_plan_no_results_invented(self):
        out = parity_missing(action="facebook_search",
                             query="Lagos bakery")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], "facebook_search")
        self.assertEqual(out["data"]["kind"], "pages")
        self.assertEqual(out["data"]["results"], [])
        self.assertIn("facebook.com/search/pages/",
                      out["data"]["search_url"])
        self.assertIn("Lagos%20bakery", out["data"]["search_url"])
        rungs = [r["rung"] for r in out["data"]["rungs"]]
        self.assertEqual(rungs, ["graph-pages-search",
                                 "facebook-public-search-url",
                                 "web-discovery"])
        self.assertIn("plan only", out["claim"])
        self.assertIn("not scraped", out["claim"])

    def test_kinds_and_alias(self):
        for kind in ("people", "posts", "videos", "groups",
                     "events"):
            out = parity_missing(action="facebook_search",
                                 query="anu", kind=kind)
            self.assertTrue(out["ok"], (kind, out))
            self.assertEqual(out["data"]["kind"], kind)
            self.assertIn(f"facebook.com/search/{kind}/",
                          out["data"]["search_url"])
        alias = parity_missing(action="facebook", query="anu")
        self.assertTrue(alias["ok"], alias)
        self.assertEqual(alias["action"], "facebook_search")

    def test_garbage_refused_by_name(self):
        for kwargs in ({"query": ""},
                       {"query": "x" * 161},
                       {"query": "anu", "kind": "marketplace"},
                       {"query": "https://facebook.com/somepage"},
                       {"query": "access_token=abc123"}):
            out = parity_missing(action="facebook_search", **kwargs)
            self.assertFalse(out["ok"], kwargs)
            self.assertEqual(out["error_kind"], "bad_input", kwargs)

    def test_status_names_facebook_search(self):
        out = parity_missing(action="status")
        self.assertIn("facebook_search", out["actions"])
        self.assertIn("facebook_search",
                      out["families"]["search_plan"])


if __name__ == "__main__":
    unittest.main()
