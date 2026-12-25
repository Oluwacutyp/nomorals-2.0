"""Wave-114 anime_query composition over a fake AnimeService."""

from nomorals.anime.service import Outcome
from nomorals.tools.anime import anime_query, format_anime_query


class _Svc:
    def __init__(self):
        self.calls = []

    def _out(self, title, n=12):
        return Outcome(
            ok=True, title=title, icon="🎌",
            lines=[f"line {i}" for i in range(n)],
            stats=[("score", 88)],
            picks=[(f"pick {i}", f"/anime open {i}")
                   for i in range(1, n + 1)],
            note="AniList")

    def search_title(self, kind, query, *, chat_key):
        self.calls.append(("title", kind, query, chat_key))
        return self._out(f"{query} ({kind})")

    def trending(self, kind, *, chat_key):
        self.calls.append(("trending", kind, chat_key))
        return self._out("Trending")

    def genres(self):
        self.calls.append(("genres",))
        return self._out("Genres", n=3)

    def season(self, name, year, *, chat_key):
        self.calls.append(("season", name, year, chat_key))
        return self._out(f"{name} {year}")

    def current_season(self):
        return "WINTER", 2027

    def search_character(self, query, *, chat_key):
        return Outcome.fail(f"no character named “{query}” found.")

    def top(self, kind, *, chat_key):
        return Outcome.fail("top list failed — AniList 503")


def test_status_home_no_network():
    for action in ("status", "home"):
        out = anime_query(action)
        assert out["ok"] and "trending" in out["actions"]
        assert "favorites" in out["chat_only"]
        assert "AniList" in out["source"]
    assert "Anime:" in format_anime_query(anime_query("status"))


def test_title_paged_lines_and_picks():
    svc = _Svc()
    out = anime_query("title", query="frieren", limit=5, offset=5,
                      service=svc)
    assert out["ok"] and out["lines"] == [f"line {i}"
                                          for i in range(5, 10)]
    assert (out["count"], out["total"], out["has_more"]) == (5, 12, True)
    assert out["picks"][0] == {"label": "pick 6",
                               "command": "/anime open 6"}
    assert out["picks_total"] == 12 and out["stats"] == {"score": 88}
    page2 = anime_query("title", query="frieren", limit=5, offset=10,
                        service=svc)
    assert page2["lines"] == ["line 10", "line 11"]
    assert not page2["has_more"]


def test_validation_before_service():
    svc = _Svc()
    for kwargs in ({"action": "bogus"},
                   {"action": "title"},
                   {"action": "trending", "kind": "novel"},
                   {"action": "trending", "limit": True},
                   {"action": "trending", "limit": 0},
                   {"action": "trending", "offset": -1},
                   {"action": "season", "query": "monsoon 2026"}):
        out = anime_query(service=svc, **kwargs)
        assert not out["ok"] and out["error_kind"] == "bad_input", kwargs
    assert svc.calls == []


def test_browse_and_genres_actions():
    svc = _Svc()
    out = anime_query("trending", kind="manga", limit=2, service=svc)
    assert out["ok"] and out["kind"] == "manga"
    assert svc.calls[0] == ("trending", "manga", "endpoint")
    out = anime_query("genres", service=svc)
    assert out["ok"] and out["total"] == 3 and not out["has_more"]


def test_season_named_and_current():
    svc = _Svc()
    out = anime_query("season", query="winter 2026", service=svc)
    assert out["ok"] and svc.calls[-1][1:3] == ("winter", 2026)
    out = anime_query("season", service=svc)
    assert out["ok"] and svc.calls[-1][1:3] == ("WINTER", 2027)


def test_failure_kinds_not_found_vs_upstream():
    svc = _Svc()
    out = anime_query("character", query="nobody", service=svc)
    assert not out["ok"] and out["error_kind"] == "not_found"
    out = anime_query("top", service=svc)
    assert not out["ok"] and out["error_kind"] == "upstream"
    assert "503" in format_anime_query(out)


def test_format_plain_words():
    svc = _Svc()
    out = anime_query("title", query="frieren", limit=2, service=svc)
    text = format_anime_query(out)
    assert "frieren (anime)" in text and "line 0" in text
    assert "2 of 12 lines" in text and "/anime open 1" in text
