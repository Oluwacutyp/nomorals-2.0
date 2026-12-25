"""Wave-83 news parity: query composition over composed rungs.

Fixture fetchers only — no network, no db. Pins the honesty
contract: every item labels its rung and freshness, dead feeds are
named never fatal, stored rows never dress as live, corroboration
composes instead of deduping away, paging never silently truncates,
and any topic passes through encoded (no screening).
"""

from __future__ import annotations

import time
import unittest

from nomorals.agents.news import (
    FEED_CATEGORIES, cluster_stories, news_query, news_sources)

NOW = 1_800_000_000.0  # fixed clock for age math


def _rss(items):
    body = "".join(
        f"<item><title>{t}</title><link>{u}</link>"
        f"<description>{d}</description>"
        f"<pubDate>{p}</pubDate>"
        + (f'<source url="https://{s}">{s}</source>' if s else "")
        + "</item>"
        for t, u, d, p, s in items)
    return f'<?xml version="1.0"?><rss><channel>{body}</channel></rss>'


def _date(ts):
    return time.strftime("%a, %d %b %Y %H:%M:%S GMT", time.gmtime(ts))


TECH_A = _rss([
    ("Quantum chip breaks speed record in lab test",
     "https://a.example/quantum", "A chip.", _date(NOW - 3600), ""),
    ("Old story from last week resurfaces again",
     "https://a.example/old", "Old.", _date(NOW - 7 * 86400), ""),
])
TECH_B = _rss([
    ("Quantum chip breaks speed record in lab trials",
     "https://b.example/quantum", "Same story.", _date(NOW - 1800), ""),
    ("Lone gadget launch draws small crowd downtown",
     "https://b.example/gadget", "Gadget.", _date(NOW - 600), ""),
])


def _tech_fetcher(url):
    feeds = dict(FEED_CATEGORIES["tech"])
    name = [n for n, u in FEED_CATEGORIES["tech"] if u == url]
    if not name:
        raise AssertionError(f"unexpected url {url}")
    if name[0] == FEED_CATEGORIES["tech"][0][0]:
        return TECH_A
    if name[0] == FEED_CATEGORIES["tech"][1][0]:
        return TECH_B
    raise OSError("feed down")


class HeadlinesTests(unittest.TestCase):
    def test_composes_rungs_labels_and_corroboration(self):
        out = news_query("headlines", category="tech", limit=10,
                         fetcher=_tech_fetcher, now=NOW)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["sources_tried"],
                         len(FEED_CATEGORIES["tech"]))
        self.assertEqual(len(out["sources_ok"]), 2)
        self.assertTrue(out["sources_failed"])  # dead feeds named
        self.assertIn("feed down", out["sources_failed"][0])
        titles = [i["title"] for i in out["items"]]
        self.assertIn("Quantum chip breaks speed record in lab test",
                      titles)
        quantum = [i for i in out["items"]
                   if i["title"].startswith("Quantum")]
        self.assertEqual(len(quantum), 2)  # composed, not deduped
        for item in quantum:
            self.assertEqual(item["rung"], "live-feed")
            self.assertEqual(item["corroboration"], 2)
            self.assertEqual(len(item["publishers"]), 2)
            self.assertEqual(item["freshness"], "current")
        old = [i for i in out["items"] if "Old story" in i["title"]][0]
        self.assertIn("stale", old["freshness"])

    def test_paging_never_silently_truncates(self):
        page1 = news_query("headlines", category="tech", limit=2,
                           fetcher=_tech_fetcher, now=NOW)
        self.assertEqual(page1["total"], 4)
        self.assertEqual(page1["count"], 2)
        self.assertTrue(page1["has_more"])
        page2 = news_query("headlines", category="tech", limit=2,
                           offset=2, fetcher=_tech_fetcher, now=NOW)
        self.assertEqual(page2["count"], 2)
        self.assertFalse(page2["has_more"])
        urls = {i["url"] for i in page1["items"] + page2["items"]}
        self.assertEqual(len(urls), 4)

    def test_since_hours_window(self):
        out = news_query("headlines", category="tech", since_hours=2,
                         fetcher=_tech_fetcher, now=NOW)
        self.assertTrue(all(i["age_hours"] <= 2 for i in out["items"]))
        self.assertNotIn("Old story",
                         " ".join(i["title"] for i in out["items"]))

    def test_unknown_category_and_bad_numbers_are_bad_input(self):
        out = news_query("headlines", category="atlantis",
                         fetcher=_tech_fetcher, now=NOW)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "bad_input")
        self.assertIn("tech", out["error"])
        out = news_query("headlines", limit=0, fetcher=_tech_fetcher)
        self.assertEqual(out["error_kind"], "bad_input")

    def test_alias_category(self):
        out = news_query("sources", category="naija")
        self.assertTrue(out["ok"])
        self.assertEqual(out["categories"][0]["category"], "nigeria")


class SearchTests(unittest.TestCase):
    def test_topic_rung_encoded_and_stored_merged_labelled(self):
        seen = []

        def fetch(url):
            seen.append(url)
            return _rss([
                ("Dangote refinery exports first cargo abroad",
                 "https://news.google.com/rss/articles/x",
                 "Cargo.", _date(NOW - 900), "punchng.com")])

        stored = [{
            "title": "Dangote refinery hiring engineers in Lagos",
            "url": "https://stored.example/dangote",
            "summary": "Jobs.", "source": "Punch",
            "publisher": "Punch", "published": NOW - 7200}, {
            "title": "Unrelated football result from yesterday",
            "url": "https://stored.example/footy",
            "summary": "Goals.", "source": "ESPN",
            "published": NOW - 7200}]
        out = news_query("search", query="Dangote refinery & exports",
                         fetcher=fetch, stored=stored, now=NOW)
        self.assertTrue(out["ok"], out)
        self.assertIn("Dangote%20refinery%20%26%20exports", seen[0])
        rungs = {i["url"]: i["rung"] for i in out["items"]}
        self.assertEqual(
            rungs["https://news.google.com/rss/articles/x"],
            "topic-rung")
        self.assertEqual(rungs["https://stored.example/dangote"],
                         "stored-ledger")
        self.assertNotIn("https://stored.example/footy", rungs)
        live = [i for i in out["items"] if i["rung"] == "topic-rung"][0]
        self.assertEqual(live["publisher"], "punchng.com")

    def test_search_needs_topic_any_topic_passes(self):
        out = news_query("search", query="", fetcher=lambda u: "")
        self.assertEqual(out["error_kind"], "bad_input")
        seen = []
        out = news_query(
            "search", query="anything at all, unscreened",
            fetcher=lambda u: seen.append(u) or _rss([]), now=NOW)
        self.assertTrue(out["ok"])  # empty match said plainly
        self.assertEqual(out["total"], 0)
        self.assertIn("anything%20at%20all", seen[0])


class TrendingAndSourcesTests(unittest.TestCase):
    def test_trending_ranks_corroboration_first(self):
        out = news_query("trending", category="tech",
                         fetcher=_tech_fetcher, now=NOW)
        self.assertTrue(out["ok"], out)
        top = out["clusters"][0]
        self.assertTrue(top["title"].startswith("Quantum"))
        self.assertEqual(top["corroboration"], 2)
        self.assertEqual(top["members"], 2)

    def test_sources_catalog_complete(self):
        out = news_sources()
        self.assertTrue(out["ok"])
        self.assertEqual(out["category_count"], len(FEED_CATEGORIES))
        self.assertGreaterEqual(out["feed_count"], 60)
        for region in ("americas", "europe", "asia", "africa",
                       "middle_east", "oceania"):
            self.assertIn(region, out["regions_covered"])

    def test_all_rungs_down_is_named_failure_not_empty_ok(self):
        def dead(url):
            raise OSError("network unreachable")

        out = news_query("headlines", category="tech", fetcher=dead,
                         now=NOW)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "rung_failed")
        self.assertIn("network unreachable", out["error"])

    def test_stored_fallback_when_live_down(self):
        def dead(url):
            raise OSError("down")

        stored = [{"title": "Stored tech story still answers query",
                   "url": "https://s.example/1", "summary": "",
                   "source": FEED_CATEGORIES["tech"][0][0],
                   "published": NOW - 3600}]
        out = news_query("headlines", category="tech", fetcher=dead,
                         stored=stored, now=NOW)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["items"][0]["rung"], "stored-ledger")
        self.assertTrue(out["sources_failed"])

    def test_cluster_never_merges_on_generic_words(self):
        items = [
            {"title": "President announces new policy today",
             "url": "https://x/1", "source": "A",
             "published_ts": NOW},
            {"title": "Governor announces new budget today",
             "url": "https://x/2", "source": "B",
             "published_ts": NOW}]
        self.assertEqual(len(cluster_stories(items)), 2)


class EndpointAndToolTests(unittest.TestCase):
    def test_endpoint_route_registered(self):
        from nomorals.api.devon_endpoints import ROUTES, ROUTE_DOCS
        self.assertIn(("GET", "/v1/devon/news", "devon_news"), ROUTES)
        self.assertIn("GET /v1/devon/news", ROUTE_DOCS)

    def test_tool_schema_carries_query_actions(self):
        import inspect

        from nomorals.agents import news as news_mod
        src = inspect.getsource(news_mod.register)
        for action in ("headlines", "search", "trending", "sources"):
            self.assertIn(action, src)


if __name__ == "__main__":
    unittest.main()
