"""Wave 185: watch-offers parity composition."""
from __future__ import annotations

import json
import math
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.media.film_sources import (
    Offer,
    OfferAdapter,
    OfferStore,
    TMDBOfferAdapter,
    _resolve_home,
    normalize_title,
)
from nomorals.tools.watch_offers import (
    format_watch_offers_query,
    watch_offers,
    watch_offers_is_write,
    watch_offers_query,
)

NOW = 1795000000.0


class FixtureAdapter(OfferAdapter):
    name = "fixture"

    def __init__(self, catalogue=None, available=True):
        self.catalogue = catalogue or {}
        self._available = available
        self.calls = []

    def available(self):
        return (True, "") if self._available else (
            False, "fixture catalogue down")

    def fetch_offers(self, title, territory, *, now=None):
        self.calls.append((title, territory))
        key = (normalize_title(title), territory.upper())
        return [Offer.from_dict(o.to_dict())
                for o in self.catalogue.get(key, [])]


def _offer(title, service, kind="stream", **kw):
    return Offer(title_ref=title, service=service, kind=kind,
                 territory=kw.pop("territory", "NG"),
                 checked_at=kw.pop("checked_at", NOW), **kw)


def _catalogue():
    return {("dune part two", "NG"): [
        _offer("Dune: Part Two", "Netflix", quality="4K",
               note="included"),
        _offer("Dune: Part Two", "Prime Video", "rent",
               price=1500.0, currency="NGN"),
        _offer("Dune: Part Two", "Apple TV", "buy",
               price=4500.0, currency="NGN"),
    ]}


def test_catalogue_status_paged_reads_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    seen = []
    for offset in range(0, 10, 4):
        out = watch_offers_query("actions", limit=4, offset=offset,
                                 home=home, adapters=[])
        assert out["ok"] and out["total"] == 10
        seen += [r["name"] for r in out["catalogue"]]
    assert len(seen) == len(set(seen)) == 10
    assert out["post_only"] == ["where", "watch", "unwatch",
                                "reconcile", "changes"]
    assert watch_offers_is_write("alerts")
    assert watch_offers_is_write("check")
    assert not watch_offers_is_write("offers")
    status = watch_offers_query(
        "status", home=home,
        adapters=[FixtureAdapter(available=False)])
    assert status["store_present"] is False
    assert status["offers"] == 0 and status["watchlist"] == 0
    assert status["adapters"] == [{
        "name": "fixture", "available": False,
        "reason": "fixture catalogue down"}]
    assert watch_offers_query("list", home=home)["total"] == 0
    empty = watch_offers_query("offers", title="Dune", home=home)
    assert empty["ok"] and empty["total"] == 0
    assert "no stored offers" in empty["note"]
    assert not (tmp_path / "home").exists()  # reads touch nothing
    assert "Provenance:" in format_watch_offers_query(status)
    bad = watch_offers_query("dance", home=home)
    assert not bad["ok"] and bad["error_kind"] == "bad_input"
    assert not (tmp_path / "home").exists()


def test_validation_before_any_touch(tmp_path):
    home = str(tmp_path / "home")
    cases = [
        ("where", {"title": "Dune", "limit": True}),
        ("where", {"title": "Dune", "offset": -1}),
        ("where", {"title": 42}),
        ("where", {"title": "  "}),
        ("where", {"title": "!!!"}),
        ("where", {"title": "x" * 301}),
        ("where", {"title": "Dune", "territory": "Nigeria"}),
        ("watch", {"title": "Dune", "territory": "XX1"}),
        ("where", {"title": "Dune", "refresh": "false"}),
        ("list", {"query": 42}),
        ("status", {"adapters": "fixture"}),
        ("status", {"adapters": [object()]}),
        ("status", {"now": math.nan}),
        ("status", {"now": True}),
        (42, {}),
    ]
    for action, kw in cases:
        out = watch_offers_query(action, home=home, **kw)
        assert not out["ok"], (action, kw)
        assert out["error_kind"] == "bad_input", (action, kw)
    # Brain surface: garbage territory is refused, never NG by stealth.
    context = SimpleNamespace(
        settings=SimpleNamespace(home_path=home, home=None))
    refused = watch_offers(action="watch", title="Dune",
                           territory="Nigeria", context=context)
    assert not refused["ok"]
    assert refused["error_kind"] == "bad_input"
    assert not (tmp_path / "home").exists()


def test_where_watch_list_offers_flow_paged(tmp_path):
    home = str(tmp_path / "home")
    adapter = FixtureAdapter(_catalogue())
    watched = watch_offers_query(
        "watch", title="Dune: Part Two", territory="ng",
        home=home, now=NOW)
    assert watched["ok"] and "Watching" in watched["reply"]
    again = watch_offers_query("watch", title="dune part two",
                               home=home, now=NOW)
    assert not again["ok"] and again["error_kind"] == "refused"
    out = watch_offers_query(
        "where", title="Dune: Part Two", home=home, now=NOW,
        adapters=[adapter], limit=2, offset=0)
    assert out["ok"] and out["total"] == 3
    assert out["has_more"] is True and out["from_store"] is False
    assert adapter.calls == [("Dune: Part Two", "NG")]
    rest = watch_offers_query(
        "offers", title="Dune: Part Two", home=home, now=NOW,
        limit=2, offset=2)
    services = [o["service"] for o in out["offers"]]
    services += [o["service"] for o in rest["offers"]]
    assert sorted(services) == ["Apple TV", "Netflix", "Prime Video"]
    assert all(o["staleness"] == "fresh"
               for o in out["offers"] + rest["offers"])
    # Stored answer needs no catalogue call.
    adapter.calls.clear()
    stored = watch_offers_query(
        "where", title="Dune: Part Two", home=home, now=NOW,
        adapters=[adapter])
    assert stored["ok"] and stored["from_store"] is True
    assert adapter.calls == []
    assert "Netflix" in stored["reply"]
    assert "checked" in format_watch_offers_query(stored)
    listed = watch_offers_query("list", home=home, now=NOW)
    assert listed["total"] == 1
    assert listed["watchlist"][0]["offers"] == 3
    assert listed["watchlist"][0]["added_at"] == NOW
    missing = watch_offers_query("unwatch", title="Arrival",
                                 home=home)
    assert not missing["ok"]
    assert missing["error_kind"] == "not_found"
    gone = watch_offers_query("unwatch", title="Dune: Part Two",
                              home=home)
    assert gone["ok"] and "Stopped watching" in gone["reply"]


def test_no_offer_vs_unavailable_and_garbage_offers(tmp_path):
    home = str(tmp_path / "home")
    empty = FixtureAdapter({})
    out = watch_offers_query("where", title="Obscure Film",
                             home=home, now=NOW, adapters=[empty])
    assert not out["ok"] and out["error_kind"] == "not_found"
    down = FixtureAdapter({}, available=False)
    out = watch_offers_query("where", title="Obscure Film",
                             home=home, now=NOW, adapters=[down])
    assert not out["ok"] and out["error_kind"] == "unavailable"
    out = watch_offers_query("reconcile", title="Obscure Film",
                             home=home, now=NOW, adapters=[down])
    assert not out["ok"] and out["error_kind"] == "unavailable"
    # Adapter garbage (other title/territory/kind, no service) is
    # skipped, never stored or evented.
    garbage = FixtureAdapter({("dune", "NG"): [
        _offer("Arrival", "Netflix"),
        _offer("Dune", "Netflix", territory="US"),
        _offer("Dune", "", "stream"),
        _offer("Dune", "Netflix", "borrow"),
        _offer("Dune", "Netflix", "stream"),
    ]})
    out = watch_offers_query("reconcile", title="Dune", home=home,
                             now=NOW, adapters=[garbage])
    assert out["ok"] and out["total"] == 1
    assert out["skipped_offers"] == 4
    assert out["offers"][0]["service"] == "Netflix"


def test_changes_paged_consume_page_only_and_corrupt_store(tmp_path):
    home = tmp_path / "home"
    store_path = home / "data" / "film_offers.json"
    store_path.parent.mkdir(parents=True)
    store_path.write_text(json.dumps({
        "offers": {"x": {"title_ref": "Dune", "service": "Netflix",
                         "territory": "NG", "kind": "stream",
                         "price": "garbage", "checked_at": "soon"},
                   "y": "not-a-row"},
        "watchlist": [{"title": "Dune", "territory": "NG"},
                      "junk", {"title": "!!!", "territory": "NG"},
                      {"title": "Arrival", "territory": "Nigeria"}],
        "changes": [
            {"title": "Dune", "territory": "NG",
             "service": f"Service {i}", "kind": "new",
             "at": NOW + i, "seen": "false"} for i in range(5)
        ] + [{"title": "Dune", "territory": "NG",
              "service": "Seen", "kind": "new", "at": NOW,
              "seen": True},
             "junk",
             {"title": "Dune", "territory": "NG",
              "service": "Weird", "kind": "exploded", "at": NOW}],
        "last_tick": "garbage",
    }), encoding="utf-8")
    status = watch_offers_query("status", home=str(home),
                                adapters=[])
    assert status["ok"] and status["watchlist"] == 1
    assert status["unseen_changes"] == 5  # "false" is not seen
    assert status["last_tick"] is None
    offers = watch_offers_query("offers", title="Dune",
                                home=str(home), now=NOW)
    assert offers["ok"] and offers["total"] == 1
    assert offers["offers"][0]["price"] is None
    assert offers["offers"][0]["staleness"] == "never"
    seen_services = []
    for _ in range(3):
        page = watch_offers_query("changes", home=str(home),
                                  limit=2, offset=0)
        assert page["ok"]
        seen_services += [c["service"] for c in page["changes"]]
    assert seen_services == [f"Service {i}" for i in range(5)]
    assert page["has_more"] is False
    done = watch_offers_query("changes", home=str(home))
    assert done["total"] == 0
    assert "No new" in done["reply"]


def test_organ_root_fixes(tmp_path, monkeypatch):
    store = OfferStore(tmp_path)
    assert store.watch("Dune", "Nigeria") is False
    assert store.watch("!!!", "NG") is False
    assert store.list_watchlist() == []
    assert store.watch("Dune", "NG", now=NOW) is True
    assert store.is_watched("Dune", "XX1") is False
    assert store.offers_for("Dune", "XX1") == []
    assert store.unwatch("Dune", "Nigeria") is False
    assert store.is_watched("Dune", "NG") is True
    garbage = Offer.from_dict({"price": True, "checked_at": -5,
                               "territory": 42, "kind": None})
    assert garbage.price is None and garbage.checked_at == 0.0
    assert garbage.territory == "" and garbage.kind == ""
    future = _offer("Dune", "Netflix", checked_at=NOW + 30 * 86400)
    assert OfferStore.staleness(future, now=NOW) == "never"
    monkeypatch.setenv("NM_HOME", str(tmp_path / "nm-home"))
    assert _resolve_home(None, None) == tmp_path / "nm-home"
    assert _resolve_home("", None) == tmp_path / "nm-home"
    # TMDB rows that are not dicts / carry no id never crash.
    tmdb = TMDBOfferAdapter(
        api_key="k",
        fetcher=lambda url: json.dumps(
            {"results": ["junk", {"title": "Dune"}]}))
    assert tmdb.fetch_offers("Dune", "NG", now=NOW) == []
    assert "no movie id" in tmdb.last_note


def test_endpoint_get_reads_post_writes(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("NM_TMDB_API_KEY", raising=False)
    endpoints = DevonEndpoints.__new__(DevonEndpoints)

    def request(method, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=method),
            query=query or {}, json=lambda: body or {})

    status, _ctype, payload = endpoints.h_devon_watch_offers(
        request("GET", {"action": "status"}))
    out = json.loads(payload)
    assert status == 200 and out["store_present"] is False
    assert {a["name"] for a in out["adapters"]} == {
        "archive.org", "tmdb"}
    assert not (tmp_path / "home").exists()
    with pytest.raises(HttpError) as exc:
        endpoints.h_devon_watch_offers(
            request("GET", {"action": "where", "title": "Dune"}))
    assert exc.value.status == 400
    assert "POST-only" in str(exc.value)
    with pytest.raises(HttpError):
        endpoints.h_devon_watch_offers(
            request("POST", body={"action": "watch", "title": "Dune",
                                  "limit": True}))
    with pytest.raises(HttpError):
        endpoints.h_devon_watch_offers(
            request("POST", body={"action": "watch", "title": "Dune",
                                  "refresh": "yes"}))
    status, _ctype, payload = endpoints.h_devon_watch_offers(
        request("POST", body={"action": "watch", "title": "Dune",
                              "territory": "NG"}))
    assert status == 200 and json.loads(payload)["ok"]
    with pytest.raises(HttpError) as exc:
        endpoints.h_devon_watch_offers(
            request("POST", body={"action": "watch",
                                  "title": "Dune"}))
    assert exc.value.status == 403  # already watched: refused
    status, _ctype, payload = endpoints.h_devon_watch_offers(
        request("GET", {"action": "list", "limit": "1"}))
    out = json.loads(payload)
    assert status == 200 and out["total"] == 1
    with pytest.raises(HttpError) as exc:
        endpoints.h_devon_watch_offers(
            request("POST", body={"action": "unwatch",
                                  "title": "Arrival"}))
    assert exc.value.status == 404
