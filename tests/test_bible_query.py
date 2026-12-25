"""Wave-94 bible parity: bible_query paging/status/honest errors.
Fixture service only — no network."""
import unittest
from nomorals.tools.bible import (BIBLE_QUERY_VERSIONS,
                                  format_bible_query, bible_query)

def _service(tail):
    if tail.startswith("search "):
        return {"ok": True, "mode": "search", "source": "bolls.life",
                "translation": "KJV",
                "hits": [{"reference": f"John 1:{i}",
                          "text": f"hit {i}"} for i in range(1, 13)]}
    if "Nowhere" in tail:
        return {"ok": False, "reason": "“Nowhere” isn't a book I know"}
    if "John 99" in tail:
        return {"ok": False,
                "reason": "no such passage — John 99:1"}
    return {"ok": True, "mode": "passage", "reference": "Psalms 23",
            "translation": "King James Version",
            "source": "bible-api.com",
            "verses": [{"verse": i, "text": f"verse {i}"}
                       for i in range(1, 7)]}

class BibleQueryTests(unittest.TestCase):
    def test_search_paging_never_repeats(self):
        pages = [bible_query("search", query="love", limit=5,
                             offset=o, service_fn=_service)
                 for o in (0, 5, 10)]
        refs = [h["reference"] for p in pages for h in p["hits"]]
        self.assertEqual(refs, [f"John 1:{i}" for i in range(1, 13)])
        self.assertEqual((pages[0]["count"], pages[0]["total"],
                          pages[0]["has_more"]), (5, 12, True))
        self.assertFalse(pages[2]["has_more"])
        self.assertIn("higher offset", format_bible_query(pages[0]))
    def test_passage_paging_past_opening(self):
        out = bible_query("passage", ref="Psalms 23", limit=2,
                          offset=4, service_fn=_service)
        self.assertTrue(out["ok"])
        self.assertEqual([v["verse"] for v in out["verses"]], [5, 6])
        self.assertEqual((out["total"], out["has_more"]), (6, False))
        self.assertIn("bible-api.com", out["text"])
    def test_status_no_service(self):
        def boom(tail): raise AssertionError("no service")
        out = bible_query("status", service_fn=boom)
        self.assertTrue(out["ok"])
        self.assertIn("kjv", out["versions"])
        self.assertIn("bolls.life", out["source"])
    def test_versions_match_makers(self):
        from nomorals.social.chat.makers import BIBLE_VERSIONS
        self.assertEqual(BIBLE_QUERY_VERSIONS, BIBLE_VERSIONS)
    def test_bad_input_before_service(self):
        def boom(tail): raise AssertionError("no service")
        for kwargs in ({"action": "bogus"},
                       {"action": "passage", "ref": ""},
                       {"action": "search", "query": "  "},
                       {"action": "passage", "ref": "John 3:16",
                        "version": "nope"},
                       {"action": "search", "query": "x",
                        "limit": True},
                       {"action": "search", "query": "x",
                        "offset": -1}):
            out = bible_query(service_fn=boom, **kwargs)
            self.assertFalse(out["ok"], kwargs)
            self.assertEqual(out["error_kind"], "bad_input", kwargs)
    def test_error_kinds_honest(self):
        out = bible_query("passage", ref="Nowhere 1:1",
                          service_fn=_service)
        self.assertEqual(out["error_kind"], "bad_input")
        out = bible_query("passage", ref="John 99:1",
                          service_fn=_service)
        self.assertEqual(out["error_kind"], "not_found")
        out = bible_query("passage", ref="John 3:16",
                          service_fn=lambda t: {
                              "ok": False,
                              "reason": "every bible source is down"})
        self.assertEqual(out["error_kind"], "upstream")
    def test_empty_search_honest(self):
        out = bible_query("search", query="zzz",
                          service_fn=lambda t: {
                              "ok": True, "hits": [],
                              "source": "bolls.life",
                              "translation": "KJV"})
        self.assertTrue(out["ok"]); self.assertEqual(out["hits"], [])
        self.assertEqual(out["total"], 0)
