"""Wave 123: games_query composition over the GameEngine organ."""
from __future__ import annotations

from types import SimpleNamespace

from nomorals.tools import games as G
from nomorals.tools.games import format_games_query, games_query


def _fake_game(name, description):
    return SimpleNamespace(
        title=None, blurb=None, description=description,
        family="table", min_players=1, max_players=8,
        min_humans=0, needs_group=False, takes_wagers=False,
        howto="", rules=f"rules of {name}", channel_mode="house",
        ai_seats=1, difficulties=(), variants={},
        supports_daily=False, supports_timed=False,
        new_state=lambda **kw: {})


class _Board:
    def __init__(self, rows):
        self._rows = rows

    def top(self, limit=10, *, game=""):
        rows = [r for r in self._rows
                if not game or r.get("game") == game]
        return rows[:limit]

    def render(self, limit=10, *, game=""):
        return "board note"


def _fake_engine():
    rows = [{"name": f"p{i}", "points": 100 - i, "game": "alpha"}
            for i in range(7)]
    return SimpleNamespace(
        games={n: _fake_game(n, f"the {n} game")
               for n in ("alpha", "beta", "gamma")},
        board=_Board(rows), db=None, _by_id={}, _rooms={})


def test_status_list_paged_catalogue_no_null_rows():
    eng = _fake_engine()
    out = games_query("status", engine=eng)
    assert out["ok"] and out["games"] == 3
    assert out["ledger"] == "in-memory"
    assert "in-memory" in out["source"]  # scope named, not faked
    assert "Games ready" in format_games_query(out)
    p1 = games_query("list", limit=2, engine=eng)
    p2 = games_query("list", limit=2, offset=2, engine=eng)
    assert p1["count"] == 2 and p1["has_more"] is True
    names = [r["name"] for r in p1["games"] + p2["games"]]
    assert names == ["alpha", "beta", "gamma"]  # no repeat/skip
    # Root fix: built-ins carry title/blurb=None — rows must fall
    # through to name/description, never render nulls.
    assert all(r["title"] and r["blurb"] for r in p1["games"])
    assert "more" in format_games_query(p1)
    found = games_query("list", q="beta", engine=eng)
    assert [r["name"] for r in found["games"]] == ["beta"]


def test_game_detail_and_unknown_not_found():
    eng = _fake_engine()
    out = games_query("game", game="Alpha", engine=eng)
    assert out["ok"] and out["game"]["rules"] == "rules of alpha"
    assert "rules of alpha" in format_games_query(out)
    missing = games_query("game", game="nope99", engine=eng)
    assert not missing["ok"]
    assert missing["error_kind"] == "not_found"


def test_leaderboard_paged_unknown_game_never_empty_board():
    eng = _fake_engine()
    p1 = games_query("leaderboard", game="alpha", limit=3,
                     engine=eng)
    p2 = games_query("leaderboard", game="alpha", limit=3,
                     offset=3, engine=eng)
    assert p1["total"] == 7 and p1["has_more"] is True
    names = [e["name"] for e in p1["entries"] + p2["entries"]]
    assert len(names) == len(set(names)) == 6
    assert p1["note"] == "board note"  # legacy shape kept
    assert "p0" in format_games_query(p1)
    # Root fix: an unknown game used to render as an empty board.
    bad = games_query("leaderboard", game="nope99", engine=eng)
    assert not bad["ok"] and bad["error_kind"] == "not_found"
    ratings = games_query("ratings", engine=eng)
    assert not ratings["ok"]
    assert ratings["error_kind"] == "unavailable"  # no db, no ELO


def test_validation_before_engine_touch(monkeypatch):
    def boom(holder):
        raise AssertionError("engine built during validation")
    monkeypatch.setattr(G, "_engine", boom)
    assert not games_query("nope")["ok"]
    assert not games_query("list", limit=True)["ok"]
    assert not games_query("list", limit=0)["ok"]
    assert not games_query("list", offset=-1)["ok"]
    assert not games_query("start")["ok"]
    assert not games_query("move")["ok"]
    assert not games_query("invent")["ok"]
    assert not games_query("tournament")["ok"]
    assert not games_query("start", game="alpha",
                           daily="yes")["ok"]
    assert not games_query("tournament", players="a",
                           stake=-1)["ok"]
    purge = games_query("trivia_bank", sub="purge")
    assert not purge["ok"] and purge["error_kind"] == "refused"


def test_real_engine_start_rooms_state_move():
    ctx = SimpleNamespace()
    out = games_query("start", game="wordchain", players="Ada",
                      chat="wave123-phone", context=ctx)
    assert out["ok"] and out["room_id"] and out["messages"]
    assert out["joined"] == []  # legacy start shape kept
    rooms = games_query("rooms", context=ctx)
    assert rooms["total"] == 1
    assert rooms["rooms"][0]["game"] == "wordchain"
    assert "Ada" in format_games_query(rooms)
    state = games_query("state", chat="wave123-phone", context=ctx)
    assert state["ok"] and state["game"] == "wordchain"
    assert "Ada" in state["players"]
    missing = games_query("state", chat="no-such-chat", context=ctx)
    assert not missing["ok"]
    assert missing["error_kind"] == "not_found"
    bad = games_query("start", game="nope99", chat="wave123-x",
                      context=ctx)
    assert not bad["ok"] and bad["error_kind"] == "not_found"


def test_real_engine_trivia_profile_onboarding():
    ctx = SimpleNamespace()
    bank = games_query("trivia_bank", sub="status", context=ctx)
    assert bank["ok"] and "stock" in bank["bank"]
    assert bank["note"]  # legacy shape kept
    prof = games_query("profile", name="zzzz-nope", context=ctx)
    assert not prof["ok"] and prof["error_kind"] == "not_found"
    onboard = games_query("onboarding", sub="status", context=ctx)
    assert onboard["ok"] and "onboarding" in onboard
    assert format_games_query(onboard)


def test_endpoint_get_reads_post_mutations():
    from nomorals.api.devon_endpoints import DevonEndpoints, Request
    ep = DevonEndpoints.__new__(DevonEndpoints)

    def call(method, query=None, body=None):
        req = Request.__new__(Request)
        req.query = query or {}
        req.handler = SimpleNamespace(command=method)
        req.json = lambda: body or {}
        return ep.h_devon_games(req)

    import json
    status, _ct, payload = call("GET", {"action": "list",
                                        "limit": "2"})
    out = json.loads(payload)
    assert status == 200 and out["count"] == 2 and out["has_more"]
    # Mutations refuse on GET before any engine work.
    try:
        call("GET", {"action": "start", "game": "wordchain"})
        raise AssertionError("GET start must refuse")
    except Exception as exc:
        assert getattr(exc, "status", None) == 400
    status, _ct, payload = call(
        "POST", body={"action": "start", "game": "wordchain",
                      "players": "Ada", "chat": "wave123-ep"})
    out = json.loads(payload)
    assert status == 200 and out["room_id"]
    status, _ct, payload = call("GET", {"action": "rooms"})
    out = json.loads(payload)
    assert out["total"] == 1  # same cached engine across calls
