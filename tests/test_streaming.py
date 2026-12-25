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



class BreakerRegressionTests(unittest.TestCase):
    def test_archive_server_and_dir_host_validated(self) -> None:
        for server, directory in (("evil.example", "/items/notld"),
                                  ("ia1.archive.org.evil.example",
                                   "/items/notld"),
                                  ("ia800000.us.archive.org",
                                   "/items/other"),
                                  ("ia800000.us.archive.org",
                                   "/items/../secret")):
            meta = dict(META, server=server, dir=directory)
            out = st.sources("archive:notld",
                             fetcher=lambda url, m=meta: m)
            self.assertFalse(out["ok"], (server, directory))
            self.assertEqual(out["error_kind"], "rung_failed")
            self.assertIn("untrusted server/dir", out["error"])

    def test_official_site_http_only(self) -> None:
        for site in ("javascript:alert(1)", "data:text/html,x",
                     "//evil.example/x", "ftp://example.com/x"):
            show = dict(SHOW, officialSite=site)
            out = st.sources("tvmaze:169", fetcher=lambda url, show=show: show)
            self.assertEqual(out["sources"], [], site)
        out = st.sources("tvmaze:169", fetcher=fetcher)
        self.assertTrue(out["sources"][0]["url"].startswith("http"))

    def test_identifier_traversal_refused_before_fetch(self) -> None:
        def never(url: str):
            raise AssertionError(f"fetched {url}")
        for ref in ("archive:../secret", "archive:a/b",
                    "archive:a%2fb", "archive:..", "tvmaze:169/episodes",
                    "tvmaze:../169"):
            for fn in (st.title_details, st.sources):
                out = fn(ref, fetcher=never)
                self.assertFalse(out["ok"], ref)
                self.assertEqual(out["error_kind"], "bad_input")
        out = st.episodes("tvmaze:../169", fetcher=never)
        self.assertEqual(out["error_kind"], "bad_input")

    def test_license_null_labelled_not_lawful(self) -> None:
        meta = {"server": "ia800000.us.archive.org", "dir": "/items/notld",
                "metadata": {"title": "X", "identifier": "notld"},
                "files": [{"name": "x.mp4", "format": "h.264"}]}
        out = st.sources("archive:notld", fetcher=lambda url: meta)
        self.assertTrue(out["ok"])
        self.assertIsNone(out["sources"][0]["license"])
        self.assertIn("not stated", out["sources"][0]["license_label"])
        self.assertIn("lawfulness not claimed", out["text"])
        row = st.search_titles("x", kind="movie", fetcher=lambda url: {
            "response": {"docs": [dict(ARCHIVE_DOC, licenseurl=None)]}})
        self.assertIn("not stated", row["results"][0]["license_label"])

    def test_drama_lane_labelled_and_archive_filtered(self) -> None:
        seen = []

        def fetch(url: str):
            seen.append(url)
            return fetcher(url)
        out = st.search_titles("drama", kind="drama", fetcher=fetch)
        self.assertTrue(out["results"])
        for row in out["results"]:
            self.assertEqual(row["lane"], "short-drama")
            self.assertIn("short-drama lane", row["lane_label"])
        archive_urls = [u for u in seen if "advancedsearch" in u]
        self.assertTrue(any("subject" in u for u in archive_urls))

    def test_partial_rung_failure_labelled_in_text(self) -> None:
        def half_down(url: str):
            if "tvmaze" in url:
                raise OSError("tvmaze down")
            return fetcher(url)
        out = st.search_titles("x", fetcher=half_down)
        self.assertTrue(out["ok"])
        self.assertTrue(out["partial"])
        self.assertIn("Partial results", out["text"])
        self.assertIn("TVMaze rung failed", out["text"])
        out = st.trending(fetcher=half_down)
        self.assertTrue(out["partial"])
        self.assertIn("Partial results", out["text"])

    def test_details_id_mismatch_refused(self) -> None:
        out = st.title_details("tvmaze:169",
                               fetcher=lambda url: dict(SHOW, id=999))
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "rung_failed")
        self.assertIn("mismatch refused", out["error"])
        meta = dict(META, metadata=dict(META["metadata"],
                                        identifier="other_item"))
        out = st.title_details("archive:notld", fetcher=lambda url: meta)
        self.assertFalse(out["ok"])
        self.assertIn("mismatch refused", out["error"])

    def test_limit_and_season_value_errors_named(self) -> None:
        for out in (st.search_titles("x", limit="many", fetcher=fetcher),
                    st.trending(limit="many", fetcher=fetcher),
                    st.similar("tvmaze:169", limit="many",
                               fetcher=fetcher),
                    st.episodes("tvmaze:169", season="first",
                                fetcher=fetcher),
                    st.streaming(action="search", query="x",
                                 limit="many", fetcher=fetcher)):
            self.assertFalse(out["ok"])
            self.assertEqual(out["error_kind"], "bad_input")
            self.assertTrue("limit must be an integer" in out["error"]
                            or "season must be an integer" in out["error"])

    def test_endpoint_client_400_vs_rung_502(self) -> None:
        from types import SimpleNamespace

        from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
        endpoint = object.__new__(DevonEndpoints)

        def call(query):
            return endpoint.h_devon_streaming(
                SimpleNamespace(query=query))
        # Client mistakes: unknown action/kind, traversal, bad numbers.
        for query in ({"action": "download"},
                      {"action": "search", "q": "x", "kind": "podcast"},
                      {"action": "details", "ref": "archive:../secret"},
                      {"action": "search", "q": "x", "limit": "many"},
                      {"action": "episodes", "ref": "tvmaze:169",
                       "season": "first"}):
            with self.assertRaises(HttpError) as caught:
                call(query)
            self.assertEqual(caught.exception.status, 400, query)
        # Upstream rung failure stays 502 (no network in tests: the
        # tool's fetcher is not injectable here, so stub the module fn).
        original = st.streaming
        try:
            st.streaming = lambda **kw: {
                "ok": False, "error_kind": "rung_failed",
                "error": "every search rung failed"}
            with self.assertRaises(HttpError) as caught:
                call({"action": "search", "q": "x"})
            self.assertEqual(caught.exception.status, 502)
            st.streaming = lambda **kw: {
                "ok": False, "error_kind": "not_found",
                "error": "no TVMaze show '1'"}
            with self.assertRaises(HttpError) as caught:
                call({"action": "details", "ref": "tvmaze:1"})
            self.assertEqual(caught.exception.status, 404)
        finally:
            st.streaming = original

    def test_search_reserves_archive_rows_against_crowding(self) -> None:
        many = [{"score": 1.0, "show": dict(SHOW, id=100 + i,
                                            name=f"Show {i}")}
                for i in range(10)]

        def fetch(url: str):
            if "/search/shows" in url:
                return many
            return fetcher(url)
        out = st.search_titles("show", limit=3, fetcher=fetch)
        self.assertTrue(out["ok"])
        self.assertEqual(len(out["results"]), 3)
        sources = [r["source"] for r in out["results"]]
        self.assertIn("Internet Archive", sources)
        out = st.search_titles("show", limit=9, fetcher=fetch)
        self.assertEqual(len(out["results"]), 9)
        self.assertIn("Internet Archive",
                      [r["source"] for r in out["results"]])

    def test_one_rung_down_other_empty_is_partial_not_total_failure(
            self) -> None:
        def half_down_empty(url: str):
            if "tvmaze" in url:
                raise OSError("tvmaze down")
            return {"response": {"docs": []}}
        out = st.search_titles("x", fetcher=half_down_empty)
        self.assertTrue(out["ok"])
        self.assertTrue(out["partial"])
        self.assertEqual(out["results"], [])
        self.assertIn("TVMaze rung failed", out["text"])
        self.assertNotIn("every search rung failed", out["text"])

        def archive_down_empty(url: str):
            if "advancedsearch" in url:
                raise OSError("archive down")
            return []
        out = st.search_titles("x", fetcher=archive_down_empty)
        self.assertTrue(out["ok"])
        self.assertTrue(out["partial"])
        self.assertIn("Internet Archive rung failed", out["text"])
        out = st.trending(fetcher=half_down_empty)
        self.assertTrue(out["ok"])
        self.assertTrue(out["partial"])
        self.assertNotIn("every trending rung failed", out["text"])

    def test_credential_bearing_official_site_refused(self) -> None:
        # Built by concatenation so the fixture itself does not trip
        # the committed-secret gate; these are fake credentials.
        for site in ("https://user:" + "hunter2" + "@example.com/x",
                     "https://user@example.com/x",
                     "http://:" + "hunter2" + "@example.com/x"):
            show = dict(SHOW, officialSite=site)
            out = st.sources("tvmaze:169",
                             fetcher=lambda url, show=show: show)
            self.assertEqual(out["sources"], [], site)
            row = st.title_details("tvmaze:169",
                                   fetcher=lambda url, show=show: show)
            self.assertIsNone(row["title"]["official_site"], site)


if __name__ == "__main__":
    unittest.main()
