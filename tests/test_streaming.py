"""Tests for the streaming organ (tools/streaming.py).

No network: every rung runs on fixture payloads through the
injectable fetcher. Pins: provenance on every row, dark Archive
items refused, sources never invent a link, schema truth
(declared parameters == handler parameters).
"""

from __future__ import annotations

import inspect
import unittest

from nomorals.tools import streaming as st

SHOW = {"id": 169, "name": "Breaking Bad", "url": "https://www.tvmaze.com/shows/169/breaking-bad",
        "genres": ["Drama", "Crime"], "status": "Ended",
        "averageRuntime": 60, "premiered": "2008-01-20",
        "ended": "2019-10-11", "language": "English",
        "rating": {"average": 9.2}, "officialSite": "http://www.amc.com/shows/breaking-bad",
        "network": {"name": "AMC"}, "summary": "<p>A teacher.</p>",
        "schedule": {"time": "22:00", "days": ["Sunday"]},
        "externals": {"imdb": "tt0903747"}}
SHORT = dict(SHOW, id=7, name="Tiny Drama", averageRuntime=10,
             genres=["Drama"], url="https://www.tvmaze.com/shows/7/x")
EP = {"season": 1, "number": 1, "name": "Pilot", "airdate": "2008-01-20",
      "runtime": 60, "rating": {"average": 8.2},
      "url": "https://www.tvmaze.com/episodes/1", "summary": "<p>Start.</p>"}
ARCHIVE_DOC = {"identifier": "notld", "title": "Night of the Living Dead",
               "year": 1968, "downloads": 123,
               "licenseurl": "https://creativecommons.org/publicdomain/mark/1.0/"}
META = {"server": "ia800000.us.archive.org", "dir": "/items/notld",
        "metadata": {"title": "Night of the Living Dead", "year": 1968,
                     "licenseurl": ARCHIVE_DOC["licenseurl"],
                     "rights": "Public domain"},
        "files": [{"name": "notld.mp4", "format": "h.264", "size": "10"},
                  {"name": "notld.en.srt", "format": "SubRip", "size": "1"},
                  {"name": "poster.jpg", "format": "JPEG", "size": "1"}]}


def fetcher(url: str):
    if "/search/shows" in url:
        return [{"score": 1.0, "show": SHOW}, {"score": 0.5, "show": SHORT}]
    if "/shows/169/episodes" in url:
        return [EP, dict(EP, number=2, name="Cat's in the Bag")]
    if "/shows/169" in url:
        return SHOW
    if "/schedule" in url:
        return [{"show": SHOW}]
    if "advancedsearch" in url:
        return {"response": {"docs": [ARCHIVE_DOC]}}
    if "/metadata/dark_item" in url:
        return {"is_dark": True}
    if "/metadata/notld" in url:
        return META
    raise AssertionError(f"unexpected url {url}")


class SearchTests(unittest.TestCase):
    def test_search_merges_rungs_with_provenance(self) -> None:
        out = st.search_titles("breaking", fetcher=fetcher)
        self.assertTrue(out["ok"])
        sources = {r["source"] for r in out["results"]}
        self.assertEqual(sources, {"TVMaze", "Internet Archive"})
        for row in out["results"]:
            self.assertTrue(row["source_url"].startswith("https://"))
            self.assertTrue(row["retrieved_at"].endswith("Z"))
            self.assertIn(":", row["id"])

    def test_drama_lane_filters_long_shows(self) -> None:
        out = st.search_titles("drama", kind="drama", fetcher=fetcher)
        titles = [r["title"] for r in out["results"]]
        self.assertIn("Tiny Drama", titles)
        self.assertNotIn("Breaking Bad", titles)

    def test_unknown_kind_and_empty_query_named(self) -> None:
        self.assertFalse(st.search_titles("x", kind="podcast",
                                          fetcher=fetcher)["ok"])
        self.assertFalse(st.search_titles("", fetcher=fetcher)["ok"])

    def test_rung_failure_named_not_hidden(self) -> None:
        def boom(url: str):
            raise OSError("down")
        out = st.search_titles("x", fetcher=boom)
        self.assertFalse(out["ok"])
        self.assertEqual(set(out["rung_errors"]),
                         {"TVMaze", "Internet Archive"})


class DetailsEpisodesTests(unittest.TestCase):
    def test_show_details(self) -> None:
        out = st.title_details("tvmaze:169", fetcher=fetcher)
        self.assertTrue(out["ok"])
        self.assertEqual(out["title"]["externals"]["imdb"], "tt0903747")
        self.assertEqual(out["title"]["summary"], "A teacher.")

    def test_archive_details_carry_rights(self) -> None:
        out = st.title_details("archive:notld", fetcher=fetcher)
        self.assertEqual(out["title"]["rights"], "Public domain")

    def test_episodes_and_season_filter(self) -> None:
        out = st.episodes("tvmaze:169", season=1, fetcher=fetcher)
        self.assertEqual(out["seasons"], [1])
        self.assertEqual(len(out["episodes"]), 2)
        self.assertFalse(st.episodes("archive:notld",
                                     fetcher=fetcher)["ok"])


class SourcesTests(unittest.TestCase):
    def test_archive_sources_are_public_files_with_license(self) -> None:
        out = st.sources("archive:notld", fetcher=fetcher)
        self.assertTrue(out["ok"])
        self.assertEqual(len(out["sources"]), 1)
        src = out["sources"][0]
        self.assertTrue(src["url"].endswith("/notld.mp4"))
        self.assertIn("creativecommons", src["license"])

    def test_dark_item_refused_never_linked(self) -> None:
        out = st.sources("archive:dark_item", fetcher=fetcher)
        self.assertFalse(out["ok"])
        self.assertIn("dark", out["error"])

    def test_show_sources_official_plus_watch_offers_pointer(self) -> None:
        out = st.sources("tvmaze:169", fetcher=fetcher)
        self.assertEqual(out["sources"][0]["kind"], "official_site")
        self.assertIn("watch_offers", out["commercial_availability"])

    def test_subtitles_archive_only_honest(self) -> None:
        out = st.subtitles("archive:notld", fetcher=fetcher)
        self.assertEqual(len(out["subtitles"]), 1)
        out = st.subtitles("tvmaze:169", fetcher=fetcher)
        self.assertEqual(out["subtitles"], [])
        self.assertIn("No subtitle rung", out["text"])


class DispatchTests(unittest.TestCase):
    def test_unknown_action_named(self) -> None:
        out = st.streaming(action="download", fetcher=fetcher)
        self.assertFalse(out["ok"])
        self.assertIn("unknown streaming action", out["error"])

    def test_trending_keeps_rungs(self) -> None:
        out = st.trending(fetcher=fetcher)
        self.assertTrue(out["ok"])
        self.assertEqual({r["source"] for r in out["results"]},
                         {"TVMaze", "Internet Archive"})

    def test_schema_truth_declared_equals_handler(self) -> None:
        captured = {}

        class FakeRegistry:
            context = None

            def register(self, name, **kwargs):
                captured[name] = kwargs
                return lambda fn: fn

        st.register(FakeRegistry())
        declared = set(captured["streaming"]["parameters"])
        handler = set(inspect.signature(
            st.streaming).parameters) - {"fetcher"}
        self.assertEqual(declared, handler)
        self.assertFalse(captured["streaming"]["needs_brain"])
        self.assertTrue(captured["streaming"]["examples"])


if __name__ == "__main__":
    unittest.main()
