"""Wave-89 streaming query composition: paging/status/genres over
the existing organ, plain /streaming verbs, honest errors.
Fixtures only, no network."""

from __future__ import annotations

from nomorals.tools.streaming import (
    format_streaming_query, streaming_query)
from tests.test_streaming import fetcher


def test_status_no_network():
    out = streaming_query("status", fetcher=lambda u: 1 / 0)
    assert out["ok"] and "trending" in out["actions"]
    assert "/streaming trending" in format_streaming_query(out)


def test_search_paging_honest():
    page1 = streaming_query("search", query="breaking", limit=2,
                            fetcher=fetcher)
    assert page1["ok"] and page1["count"] == 2
    assert page1["total"] >= 2 and page1["offset"] == 0
    page2 = streaming_query("search", query="breaking", limit=2,
                            offset=2, fetcher=fetcher)
    assert page2["ok"] and page2["offset"] == 2
    ids1 = {r["id"] for r in page1["results"]}
    assert not ids1 & {r["id"] for r in page2["results"]}


def test_kind_filter_and_bad_shapes():
    out = streaming_query("search", query="drama", kind="drama",
                          fetcher=fetcher)
    assert out["ok"]
    assert streaming_query("bogus")["error_kind"] == "bad_input"
    assert streaming_query("search", query="x", kind="podcast",
                           fetcher=fetcher)["error_kind"] == "bad_input"
    assert streaming_query("search", query="x", limit=0,
                           fetcher=fetcher)["error_kind"] == "bad_input"
    assert streaming_query("search", query="x", offset=-1,
                           fetcher=fetcher)["error_kind"] == "bad_input"
    assert streaming_query("search", query="",
                           fetcher=fetcher)["error_kind"] == "bad_input"


def test_episodes_and_details_ref():
    out = streaming_query("episodes", ref="tvmaze:169", season=1,
                          fetcher=fetcher)
    assert out["ok"] and out["episodes"]
    assert out["total"] == len(out["episodes"]) or out["has_more"]
    det = streaming_query("details", ref="tvmaze:169",
                          fetcher=fetcher)
    assert det["ok"] and det["title"]["title"] == "Breaking Bad"


def test_genres_from_trending_shelf():
    out = streaming_query("genres", fetcher=fetcher)
    assert out["ok"] and out["method"]
    assert any(g["genre"] == "Drama" for g in out["genres"])


def test_trending_and_format():
    out = streaming_query("trending", fetcher=fetcher)
    assert out["ok"] and out["results"]
    assert "Breaking Bad" in format_streaming_query(out)
    bad = streaming_query("details", ref="tvmaze:999999",
                          fetcher=lambda u: {})
    assert not bad["ok"]
    assert format_streaming_query(bad).startswith("🎬")


def test_plain_verbs_on_existing_command():
    from types import SimpleNamespace
    from nomorals.agents.partner.runtime_anime import (
        RuntimeAnimeMixin)

    class Host(RuntimeAnimeMixin):
        context = SimpleNamespace(
            extras={"streaming_fetcher": fetcher})

        def _group_gate(self, message, kind):
            return True

    host = Host()
    assert "Breaking Bad" in host._control_anime(
        "streaming", "trending")
    assert "Breaking Bad" in host._control_anime(
        "streaming", "search breaking")
    assert "Pilot" in host._control_anime(
        "streaming", "episodes tvmaze:169 1")
    assert "usage" in host._control_anime("streaming", "search")
    assert "/streaming trending" in host._control_anime(
        "streaming", "status")
