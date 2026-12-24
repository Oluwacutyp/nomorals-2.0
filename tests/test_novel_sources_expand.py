"""Novel archive expansion: cross-source ranking/dedupe, the
expanded (unverified/descriptor) search pool, new archive
descriptors, and completed-novel status as a first-class field.

No network: fake adapters + canned pages only.  Live-probe
evidence (2026-12-11) lives in the descriptor notes.
"""

from __future__ import annotations

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from nomorals.books import sources as book_sources
from nomorals.books.descriptors import (
    DescriptorAdapter,
    descriptor_by_id,
)
from nomorals.books.sources import (
    SearchHit,
    SourceError,
    adapter_for_url,
    normalize_status,
    rank_search_hits,
    search_all,
)
from nomorals.tools.browser import parse_html


class _FakeAdapter:
    """A pool adapter returning canned hits (or raising)."""

    def __init__(self, name, hits=None, *, verified=True, exc=None):
        self.name = name
        self.verified = verified
        self.domains = (f"{name}.example",)
        self._hits = hits or []
        self._exc = exc
        self.calls = 0
        self._book_registry = None

    def search(self, query, *, limit=10):
        self.calls += 1
        if self._exc is not None:
            raise self._exc
        # Adapter contract (search_all's per-source ask): limit<=0
        # is unlimited, exactly as every real adapter reads it
        # ("if limit and len(hits) >= limit: break").
        return list(self._hits[:limit]) if limit else list(self._hits)


def _hit(title, source, **kw):
    slug = title.lower().replace(" ", "-")
    return SearchHit(title=title, url=f"https://{source}.example/{slug}",
                     source=source, **kw)


def _pool(adapters, descriptor_adapters=()):
    return (
        mock.patch.object(book_sources, "ADAPTERS", list(adapters)),
        mock.patch.object(book_sources, "_gutenberg_adapter",
                          return_value=None),
        mock.patch.object(book_sources, "_descriptor_pool_adapters",
                          return_value=list(descriptor_adapters)),
    )


class TestRankingDedupe(unittest.TestCase):
    def test_no_short_circuit_exact_match_on_later_source_wins(self):
        # regression: the old search_all stopped once `limit` hits
        # accumulated, hiding the exact match on the second source
        first = _FakeAdapter("first", [
            _hit("Cultivation Chat Group", "first"),
            _hit("Online Cultivation Tales", "first"),
        ])
        second = _FakeAdapter("second", [
            _hit("Cultivation Online", "second", status="ongoing",
                 latest_chapter=1600),
        ])
        patches = _pool([first, second])
        for p in patches:
            p.start()
        try:
            hits = search_all("Cultivation Online", limit=2)
        finally:
            for p in patches:
                p.stop()
        self.assertEqual(first.calls, 1)
        self.assertEqual(second.calls, 1)  # not short-circuited away
        self.assertEqual(hits[0].title, "Cultivation Online")
        self.assertEqual(hits[0].source, "second")
        self.assertEqual(hits[0].status, "ongoing")
        self.assertEqual(hits[0].latest_chapter, 1600)

    def test_ranking_exact_prefix_token_overlap(self):
        hits = [
            _hit("The Vampire System Returns", "a"),
            _hit("My Vampire System", "b", status="completed"),
            _hit("Vampire", "c"),
            _hit("My Vampire System: Extra", "d"),
        ]
        ranked = rank_search_hits("My Vampire System", hits)
        self.assertEqual(
            [h.title for h in ranked],
            ["My Vampire System", "My Vampire System: Extra",
             "The Vampire System Returns", "Vampire"])
        # completed is first-class: exact + completed stays on top
        self.assertEqual(ranked[0].status, "completed")

    def test_latest_chapter_tiebreak(self):
        hits = [
            _hit("Cultivation Online", "a", latest_chapter=100),
            _hit("Cultivation Online!", "b", latest_chapter=1600),
        ]
        ranked = rank_search_hits("Cultivation Online", hits)
        self.assertEqual(ranked[0].source, "b")

    def test_dedupe_title_author_and_url_merges_facts(self):
        hits = [
            _hit("My Vampire System", "a", author="JKS Manga"),
            _hit("My Vampire System", "b", author="JKS Manga",
                 status="Completed", latest_chapter=2535),
            SearchHit(title="Other", url="https://a.example/my-vampire-system",
                      source="c"),
        ]
        ranked = rank_search_hits("My Vampire System", hits)
        self.assertEqual(len(ranked), 1)
        self.assertEqual(ranked[0].status, "completed")  # merged
        self.assertEqual(ranked[0].latest_chapter, 2535)  # merged

    def test_failing_source_does_not_sink_others(self):
        bad = _FakeAdapter("bad", exc=RuntimeError("boom"))
        good = _FakeAdapter("good", [_hit("Alpha Tale", "good")])
        patches = _pool([bad, good])
        for p in patches:
            p.start()
        try:
            hits = search_all("Alpha Tale", limit=10)
        finally:
            for p in patches:
                p.stop()
        self.assertEqual([h.source for h in hits], ["good"])

    def test_limit_none_is_unlimited(self):
        many = _FakeAdapter("many", [
            _hit(f"Tale {i}", "many") for i in range(30)])
        patches = _pool([many])
        for p in patches:
            p.start()
        try:
            self.assertEqual(len(search_all("Tale", limit=None)), 30)
            self.assertEqual(len(search_all("Tale", limit=5)), 5)
            self.assertEqual(search_all("Tale", limit=0), [])
        finally:
            for p in patches:
                p.stop()

    def test_author_match_ranks(self):
        hits = [
            _hit("Some Book", "a", author="Someone Else"),
            _hit("Another Book", "b", author="JKS Manga"),
        ]
        ranked = rank_search_hits("JKS Manga", hits)
        self.assertEqual(ranked[0].source, "b")


class TestExpandedPoolGating(unittest.TestCase):
    def _run(self, **kw):
        verified = _FakeAdapter("verifiedsrc",
                                [_hit("Alpha Tale", "verifiedsrc")])
        unverified = _FakeAdapter(
            "novelbin", [_hit("Alpha Tale Returns", "novelbin")],
            verified=False)
        descriptor = _FakeAdapter(
            "scribblehub", [_hit("Alpha Tale Extra", "scribblehub")],
            verified=False)
        patches = _pool([verified, unverified], [descriptor])
        for p in patches:
            p.start()
        try:
            hits = search_all("Alpha Tale", limit=None, **kw)
        finally:
            for p in patches:
                p.stop()
        return hits, verified, unverified, descriptor

    def test_default_pool_is_verified_only(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NM_NOVEL_SOURCES", None)
            hits, _v, unverified, descriptor = self._run()
        self.assertEqual([h.source for h in hits], ["verifiedsrc"])
        self.assertEqual(unverified.calls, 0)
        self.assertEqual(descriptor.calls, 0)

    def test_include_unverified_opens_expanded_pool(self):
        hits, _v, unverified, descriptor = self._run(
            include_unverified=True)
        self.assertEqual({h.source for h in hits},
                         {"verifiedsrc", "novelbin", "scribblehub"})
        self.assertEqual(unverified.calls, 1)
        self.assertEqual(descriptor.calls, 1)

    def test_env_all_opens_expanded_pool(self):
        with mock.patch.dict(os.environ, {"NM_NOVEL_SOURCES": "all"}):
            hits, _v, _u, _d = self._run()
        self.assertEqual(len(hits), 3)

    def test_explicit_false_overrides_env(self):
        with mock.patch.dict(os.environ, {"NM_NOVEL_SOURCES": "all"}):
            hits, _v, _u, _d = self._run(include_unverified=False)
        self.assertEqual([h.source for h in hits], ["verifiedsrc"])

    def test_naming_a_source_is_explicit_request(self):
        hits, _v, _u, descriptor = self._run(sources=["scribblehub"])
        self.assertEqual([h.source for h in hits], ["scribblehub"])
        self.assertEqual(descriptor.calls, 1)


class TestNewArchiveDescriptors(unittest.TestCase):
    def test_adapter_for_url_routes_new_hosts(self):
        cases = {
            "https://novelbin.com/b/cultivation-online": "novelbin",
            "https://www.wuxiaworld.com/novel/martial-world":
                "wuxiaworld",
            "https://lightnovelworld.org/novel/cultivation-online":
                "lightnovelworld",
            "https://lightnovelworld.com/novel/cultivation-online":
                "lightnovelworld",
            "https://novelfire.net/book/cultivation-online": "novelfire",
            "https://www.scribblehub.com/series/1/x": "scribblehub",
            "https://www.webnovel.com/book/123_x": "webnovel",
            "https://archiveofourown.org/works/123": "ao3",
            "https://www.wattpad.com/story/123": "wattpad",
        }
        for url, name in cases.items():
            adapter = adapter_for_url(url)
            self.assertEqual(adapter.name, name, url)
            self.assertIsInstance(adapter, DescriptorAdapter, url)

    def test_verified_flags_are_honest(self):
        # only wuxiaworld earned verified (live search API +
        # chapter fetch 2026-12-11); the rest were walled/down
        self.assertTrue(descriptor_by_id("wuxiaworld").verified)
        for source_id in ("novelbin", "lightnovelworld", "novelfire",
                          "scribblehub", "ao3", "wattpad", "webnovel"):
            self.assertFalse(descriptor_by_id(source_id).verified,
                             source_id)

    def test_search_template_url_building(self):
        expected = {
            "novelbin":
                "https://novelbin.com/search?keyword=Cultivation+Online",
            "wuxiaworld":
                "https://www.wuxiaworld.com/api/novels/search"
                "?query=Cultivation+Online",
            "lightnovelworld":
                "https://lightnovelworld.org/search"
                "?query=Cultivation+Online",
            "novelfire":
                "https://novelfire.net/search?keyword=Cultivation+Online",
            "scribblehub":
                "https://www.scribblehub.com/?s=Cultivation+Online"
                "&post_type=series",
            "webnovel":
                "https://www.webnovel.com/search"
                "?keywords=Cultivation+Online",
            "wattpad":
                "https://www.wattpad.com/search/Cultivation%20Online"
                "/stories",
        }
        for source_id, url in expected.items():
            adapter = DescriptorAdapter(descriptor_by_id(source_id))
            self.assertEqual(
                adapter.search_url("Cultivation Online"), url, source_id)
        ao3 = DescriptorAdapter(descriptor_by_id("ao3"))
        self.assertIn("work_search%5Bquery%5D=Cultivation+Online",
                      ao3.search_url("Cultivation Online"))

    def test_chapter_url_templates(self):
        cases = {
            "novelbin": (
                "https://novelbin.com/b/cultivation-online",
                "https://novelbin.com/b/cultivation-online/chapter-7"),
            "lightnovelworld": (
                "https://lightnovelworld.org/novel/cultivation-online",
                "https://lightnovelworld.org/novel/cultivation-online"
                "/chapter-7"),
            "novelfire": (
                "https://novelfire.net/book/cultivation-online",
                "https://novelfire.net/book/cultivation-online/chapter-7"),
            "scribblehub": (
                "https://www.scribblehub.com/series/123/the-tale",
                "https://www.scribblehub.com/read/123/chapter-7"),
        }
        for source_id, (novel_url, chapter_url) in cases.items():
            adapter = DescriptorAdapter(descriptor_by_id(source_id))
            self.assertEqual(adapter.chapter_url(novel_url, 7),
                             chapter_url, source_id)
        # unpredictable chapter URLs stay honestly empty
        ww = DescriptorAdapter(descriptor_by_id("wuxiaworld"))
        self.assertEqual(
            ww.chapter_url("https://www.wuxiaworld.com/novel/x", 7), "")


class _FakeFetcher:
    def __init__(self, pages):
        self.pages = pages

    def get(self, url, **_):
        for key in sorted(self.pages, key=len, reverse=True):
            if url.startswith(key):
                return url, parse_html(self.pages[key]), self.pages[key]
        raise SourceError(f"no fixture for {url}")


class TestStatusCarrying(unittest.TestCase):
    def test_normalize_status(self):
        self.assertEqual(normalize_status("Completed"), "completed")
        self.assertEqual(normalize_status("ONGOING"), "ongoing")
        self.assertEqual(normalize_status("On-Going"), "ongoing")
        self.assertEqual(normalize_status("Hiatus"), "hiatus")
        self.assertEqual(normalize_status(""), "")
        self.assertEqual(normalize_status("unknown"), "")

    def test_search_hit_shape_is_additive(self):
        hit = _hit("My Vampire System", "a", status="completed",
                   latest_chapter=2535)
        data = hit.to_dict()
        self.assertEqual(data["status"], "completed")
        self.assertEqual(data["latest_chapter"], 2535)
        # pre-existing keys untouched
        for key in ("title", "url", "source", "author", "snippet"):
            self.assertIn(key, data)

    def test_descriptor_search_reads_card_status_and_chapter(self):
        page = """<html><body>
        <div class="card"><a href="/b/my-vampire-system">
        My Vampire System</a><span>Completed</span>
        <span>Chapter 2535</span></div>
        <a href="/search?keyword=x">Search</a>
        <a href="/genre/action">Action</a>
        </body></html>"""
        adapter = DescriptorAdapter(
            descriptor_by_id("novelbin"),
            fetcher=_FakeFetcher({"https://novelbin.com/search": page}))
        hits = adapter.search("My Vampire System")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].status, "completed")
        self.assertEqual(hits[0].latest_chapter, 2535)

    def test_wuxiaworld_json_search_shape(self):
        # the real 2026-12-11 API payload shape
        body = ('{"items":[{"id":36,"name":"Martial World",'
                '"slug":"martial-world","status":0,'
                '"chapterCount":2276,"tags":["Chinese","Completed"],'
                '"synopsis":"<p>In the Divine Realm...</p>"}],'
                '"result":true}')
        adapter = DescriptorAdapter(
            descriptor_by_id("wuxiaworld"),
            fetcher=_FakeFetcher(
                {"https://www.wuxiaworld.com/api/novels/search": body}))
        hits = adapter.search("Martial World")
        self.assertEqual(len(hits), 1)
        self.assertEqual(
            hits[0].url, "https://www.wuxiaworld.com/novel/martial-world")
        self.assertEqual(hits[0].status, "completed")
        self.assertEqual(hits[0].latest_chapter, 2276)

    def test_descriptor_novel_reads_status_meta(self):
        page = """<html><head>
        <meta property="og:title" content="My Vampire System">
        <meta property="og:novel:status" content="Completed">
        </head><body><h1>My Vampire System</h1></body></html>"""
        adapter = DescriptorAdapter(
            descriptor_by_id("novelfire"),
            fetcher=_FakeFetcher({"https://novelfire.net/book/": page}))
        meta = adapter.novel(
            "https://novelfire.net/book/my-vampire-system")
        self.assertEqual(meta.status, "completed")

    def test_wattpad_still_key_gated_in_expanded_pool(self):
        adapter = DescriptorAdapter(descriptor_by_id("wattpad"),
                                    fetcher=_FakeFetcher({}))
        with self.assertRaises(SourceError) as ctx:
            adapter.search("Cultivation Online")
        self.assertIn("WATTPAD_API_KEY", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
