"""Wave-92 wikipedia parity: wikipedia_query paging/summary/status.
Fixture fetch only — no network."""
import unittest
import urllib.parse

from nomorals.tools.wikipedia import format_wikipedia_query, wikipedia_query


def _fetch(url):
    if "/page/summary/" in url:
        title = urllib.parse.unquote(url.rsplit("/", 1)[-1])
        if title == "Nope":
            return {}
        return {"title": title.replace("_", " "), "description": "city",
                "extract": "A real extract.",
                "content_urls": {"desktop": {"page": "https://en.wikipedia.org/wiki/" + title}}}
    qs = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    limit, offset = int(qs["srlimit"][0]), int(qs["sroffset"][0])
    hits = [{"title": f"Hit {i}", "snippet": f"<span>snip</span> {i} &amp; more"}
            for i in range(offset, min(offset + limit, 12))]
    return {"query": {"search": hits, "searchinfo": {"totalhits": 12}}}

class WikipediaQueryTests(unittest.TestCase):
    def test_paging_never_repeats(self):
        pages = [wikipedia_query("search", query="Lagos", limit=5, offset=o, fetch_fn=_fetch) for o in (0, 5, 10)]
        titles = [r["title"] for p in pages for r in p["results"]]
        self.assertEqual(titles, [f"Hit {i}" for i in range(12)])
        self.assertEqual((pages[0]["count"], pages[0]["total"], pages[0]["has_more"]), (5, 12, True))
        self.assertFalse(pages[2]["has_more"])
    def test_first_page_summary_and_snippet_clean(self):
        out = wikipedia_query("search", query="Lagos", fetch_fn=_fetch)
        self.assertEqual(out["summary"]["extract"], "A real extract.")
        self.assertEqual(out["results"][0]["snippet"], "snip 0 & more")
        self.assertEqual(out["source"], "en.wikipedia.org")
        self.assertIn("A real extract.", format_wikipedia_query(out))
    def test_summary_action(self):
        out = wikipedia_query("summary", query="Lagos", lang="simple", fetch_fn=_fetch)
        self.assertTrue(out["ok"]); self.assertEqual(out["lang"], "simple")
    def test_status_no_fetch(self):
        def boom(url): raise AssertionError("no fetch")
        out = wikipedia_query("status", fetch_fn=boom)
        self.assertTrue(out["ok"]); self.assertIn("search", out["actions"])
    def test_not_found_honest(self):
        out = wikipedia_query("summary", query="Nope", fetch_fn=_fetch)
        self.assertFalse(out["ok"]); self.assertEqual(out["error_kind"], "not_found")
    def test_empty_search_honest(self):
        out = wikipedia_query("search", query="zzz", fetch_fn=lambda u: {"query": {"search": [], "searchinfo": {"totalhits": 0}}})
        self.assertTrue(out["ok"]); self.assertEqual(out["results"], [])
        self.assertIn("No en Wikipedia hits", out["text"])
    def test_bad_input(self):
        self.assertEqual(wikipedia_query("bogus", fetch_fn=_fetch)["error_kind"], "bad_input")
        self.assertEqual(wikipedia_query("search", query="x", limit=True, fetch_fn=_fetch)["error_kind"], "bad_input")
        self.assertEqual(wikipedia_query("search", fetch_fn=_fetch)["error_kind"], "bad_input")
        self.assertEqual(wikipedia_query("search", query="x", lang="evil.example/x", fetch_fn=_fetch)["error_kind"], "bad_input")
        self.assertEqual(wikipedia_query("search", query="x", offset=-1, fetch_fn=_fetch)["error_kind"], "bad_input")
if __name__ == "__main__": unittest.main()
