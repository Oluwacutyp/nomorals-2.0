"""Wave 229: preferences parity composition."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.preferences.query import (
    PREFERENCES_QUERY_ACTIONS, preferences_is_write,
    preferences_query)
from nomorals.preferences.store import PreferenceStore


def _ctx(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=str(tmp_path)))


def test_catalogue_missing_store_creates_nothing(
        tmp_path, monkeypatch):
    ctx = _ctx(tmp_path)
    out = preferences_query("actions", context=ctx, limit=5)
    assert out["ok"] and out["count"] == 5
    assert out["total"] == len(PREFERENCES_QUERY_ACTIONS) == 27
    names = []
    for offset in range(0, 27, 5):
        page = preferences_query("actions", context=ctx, limit=5,
                                 offset=offset)
        names += [r["name"] for r in page["catalogue"]]
    assert names == list(PREFERENCES_QUERY_ACTIONS)
    for write in ("like", "dislike", "record", "rank",
                  "reader_rank", "score", "learn", "clear",
                  "batch_record", "batch_rank"):
        assert preferences_is_write(write)
    assert not preferences_is_write("list")
    assert not preferences_is_write(42)
    status = preferences_query("status", context=ctx)
    assert status["ok"] and status["learned_weights"] == 0
    assert status["ready"] is False
    assert preferences_query("list", context=ctx)["total"] == 8
    assert preferences_query("weights", context=ctx)["total"] == 0
    assert preferences_query("signals", context=ctx)["total"] == 0
    assert preferences_query("adapters", context=ctx)["total"] == 8
    assert preferences_query("capabilities",
                             context=ctx)["ok"]
    assert preferences_query("config", context=ctx)["ok"]
    assert preferences_query("health", context=ctx)["ok"]
    missing = preferences_query("show", context=ctx,
                                domain="noscope")
    assert missing["error_kind"] == "not_found"
    assert "noscope" not in missing["error"]
    ambiguous = preferences_query("show", context=ctx, domain="m")
    assert ambiguous["error_kind"] == "refused"
    assert ambiguous["ambiguous"] and ambiguous["matches"] == 2
    # Rank/score are POST-only but read the store: over a missing
    # store they create nothing.
    assert preferences_query(
        "rank", context=ctx, domain="music",
        candidates=[{"genre": "jazz"}])["ok"]
    assert preferences_query(
        "score", context=ctx, domain="music",
        item={"genre": "jazz"})["ok"]
    assert list(tmp_path.iterdir()) == []
    monkeypatch.setenv("NM_HOME", str(tmp_path / "env"))
    monkeypatch.setenv("NOMORALS_HOME", str(tmp_path / "legacy"))
    monkeypatch.delenv("NM_PREFS_STORE", raising=False)
    assert preferences_query("home")["home"] == str(tmp_path / "env")
    monkeypatch.setenv("NM_HOME", "  ")
    assert preferences_query("home")["home"] == str(
        tmp_path / "legacy")
    assert list(tmp_path.iterdir()) == []


def test_validation_before_store_touched(tmp_path):
    class Exploding:
        path = None
        recovered_from_corruption = False

        def get_weights(self, *a, **k):
            raise AssertionError("store touched")

        def signals(self, *a, **k):
            raise AssertionError("store touched")

    bad = [
        dict(action=42), dict(action="explode"),
        dict(action="actions", limit=0),
        dict(action="actions", limit=True),
        dict(action="actions", limit="false"),
        dict(action="list", offset=-1),
        dict(action="status", domain="music"),
        dict(action="search"),
        dict(action="search", query=["jazz"]),
        dict(action="show"),
        dict(action="show", domain=42),
        dict(action="show", domain="m"),
        dict(action="weights", domain="music", axis="e"),
        dict(action="like", domain="music"),
        dict(action="like", domain="music", item="genre:jazz"),
        dict(action="like", domain="music", item={}),
        dict(action="like", domain="music",
             item={"genre": {"x": 1}}),
        dict(action="like", domain="music",
             item={"genre": True}),
        dict(action="record", domain="music",
             item={"genre": "jazz"}),
        dict(action="record", domain="music",
             item={"genre": "jazz"}, approve="false"),
        dict(action="rank", domain="music",
             candidates="genre:jazz"),
        dict(action="rank", domain="music",
             candidates=[{"genre": "jazz"}, "rock"]),
        dict(action="score", domain="music",
             item={"genre": "jazz"}, weight=True),
        dict(action="score", domain="music",
             item={"genre": "jazz"}, weight="false"),
        dict(action="score", domain="music",
             item={"genre": "jazz"}, mode="banana"),
        dict(action="learn", entries="music"),
        dict(action="clear", domain="music"),
        dict(action="clear", domain="music", confirm="false"),
        dict(action="batch_record", batch="nope"),
        dict(action="batch_record",
             batch=[{"domain": "music",
                     "item": {"genre": "jazz"},
                     "approve": "false"}]),
        dict(action="batch_rank",
             batch=[{"domain": "m", "candidates": []}]),
        dict(action="list", home="  "),
        dict(action="list", person_id="  "),
        dict(action="list", person_id=42),
    ]
    for kwargs in bad:
        out = preferences_query(store=Exploding(), **kwargs)
        assert not out["ok"], kwargs
        assert out["error_kind"] in ("bad_input", "refused"), kwargs
    # Organ garbage types refuse by name too.
    from nomorals.preferences import config
    from nomorals.preferences.feedback import (
        record_signal, suggest)
    from nomorals.preferences.service import PreferencesService

    store = PreferenceStore()
    with pytest.raises(ValueError):
        record_signal(store, "music", {"genre": "jazz"}, "false")
    with pytest.raises(ValueError):
        suggest(store, "music", "ab")
    with pytest.raises(ValueError):
        store.update_weight("music", "genre", "jazz", True)
    with pytest.raises(ValueError):
        store.update_weight("music", "genre", "jazz",
                            float("nan"))
    with pytest.raises(ValueError):
        PreferencesService(store=store, person_id="  ")
    service = PreferencesService(store=store)
    assert not service.record(
        "music", {"genre": "jazz"}, "false")["ok"]
    assert store.get_weights("music") == {}
    assert not service.rank("music", "ab")["ok"]
    assert not service.signals("music", limit=-1)["ok"]
    import os
    os.environ["NM_PREFS_APPROVE_WEIGHT"] = "nan"
    try:
        assert config.approve_weight() == 1.0
    finally:
        del os.environ["NM_PREFS_APPROVE_WEIGHT"]


def test_write_read_search_paged(tmp_path):
    ctx = _ctx(tmp_path)
    liked = preferences_query(
        "like", context=ctx, domain="music",
        item={"genre": "afrobeats", "era": "2010s"},
        source="test")
    assert liked["ok"] and liked["delta"] == 1.0
    assert liked["updates"]["genre"]["afrobeats"] == 1.0
    disliked = preferences_query(
        "dislike", context=ctx, domain="music",
        item={"genre": "rock"})
    assert disliked["delta"] == -1.5
    recorded = preferences_query(
        "record", context=ctx, domain="search",
        item={"source": "books"}, approve=False)
    assert recorded["ok"] and recorded["approve"] is False
    shown = preferences_query("show", context=ctx, domain="mus")
    assert shown["ok"] and shown["domain"] == "music"
    assert shown["weights"]["genre"]["afrobeats"] == 1.0
    page1 = preferences_query("weights", context=ctx, limit=2)
    assert page1["count"] == 2 and page1["total"] == 4
    assert page1["has_more"]
    page2 = preferences_query("weights", context=ctx, limit=2,
                              offset=2)
    keys = [(r["domain"], r["axis"], r["value"])
            for r in page1["weights"] + page2["weights"]]
    assert len(set(keys)) == 4
    found = preferences_query("search", context=ctx,
                              query="afrobeats")
    assert found["total"] == 1
    assert found["results"][0]["kind"] == "weight"
    ranked = preferences_query(
        "rank", context=ctx, domain="music",
        candidates=[{"title": "rock song", "genre": "rock"},
                    {"title": "afro song", "genre": "afrobeats",
                     "era": "2010s"}])
    assert [r["item"]["title"] for r in ranked["ranked"]] == [
        "afro song", "rock song"]
    scored = preferences_query(
        "score", context=ctx, domain="music",
        item={"genre": "afrobeats"}, weight=0)
    assert scored["learned_score"] == 1.0
    assert scored["adjustment"] == 0.0  # weight 0 is real
    reader = preferences_query(
        "reader_rank", context=ctx, domain="music", mode="filter",
        candidates=[{"title": "rock", "genre": "rock"},
                    {"title": "afro", "genre": "afrobeats"}])
    assert [r["item"]["title"] for r in reader["ranked"]] == ["afro"]
    assert reader["dropped"] == 1
    signals = preferences_query("signals", context=ctx,
                                domain="music")
    assert signals["total"] == 2
    learned = preferences_query(
        "learn", context=ctx,
        entries=[{"domain": "books", "owner_feedback": 1,
                  "item": {"genre": "fantasy"}},
                 {"domain": "books", "owner_feedback": None,
                  "item": {}}])
    assert learned["recorded"] == 1 and learned["skipped"] == 1
    batch = preferences_query(
        "batch_record", context=ctx,
        batch=[{"domain": "food", "item": {"spice": "hot"},
                "approve": True},
               {"domain": "food", "item": {"spice": "mild"},
                "approve": False}])
    assert batch["ok"] and batch["total"] == 2
    batch_rank = preferences_query(
        "batch_rank", context=ctx,
        batch=[{"domain": "food",
                "candidates": [{"spice": "mild"},
                               {"spice": "hot"}]}])
    assert batch_rank["results"][0]["ranked"][0]["item"] == {
        "spice": "hot"}
    for action in ("status", "list", "adapters", "capabilities",
                   "config", "health", "metrics", "learning",
                   "department", "qa", "doctor"):
        out = preferences_query(action, context=ctx)
        assert out["ok"], (action, out)
    cleared = preferences_query("clear", context=ctx,
                                domain="music", confirm=True)
    assert cleared["ok"] and cleared["removed"]["weights"] == 3
    assert preferences_query(
        "show", context=ctx, domain="music")["learned_weights"] == 0


def test_person_scoping_privacy(tmp_path):
    ctx = _ctx(tmp_path)
    mine = preferences_query(
        "like", context=ctx, domain="music",
        item={"genre": "secretgenre"})
    assert mine["ok"]
    other = preferences_query("weights", context=ctx,
                              person_id="tenant-2")
    assert other["total"] == 0
    assert preferences_query(
        "search", context=ctx, person_id="tenant-2",
        query="secretgenre")["total"] == 0
    assert preferences_query(
        "signals", context=ctx, person_id="tenant-2")["total"] == 0
    theirs = preferences_query(
        "like", context=ctx, person_id="tenant-2",
        domain="music", item={"genre": "jazz"})
    assert theirs["ok"]
    assert preferences_query("weights", context=ctx)["total"] == 1
    assert preferences_query(
        "weights", context=ctx,
        person_id="tenant-2")["total"] == 1
    # Clearing one person never wipes another's taste.
    preferences_query("clear", context=ctx, person_id="tenant-2",
                      domain="music", confirm=True)
    assert preferences_query("weights", context=ctx)["total"] == 1


def test_symlink_and_corrupt_store_named(tmp_path):
    outside = tmp_path / "outside.sqlite"
    outside.write_bytes(b"not a database")
    link_home = tmp_path / "linkhome"
    (link_home / "data").mkdir(parents=True)
    (link_home / "data" / "preferences.sqlite").symlink_to(outside)
    refused = preferences_query("list", context=_ctx(link_home))
    assert not refused["ok"]
    assert refused["error_kind"] == "refused"
    assert str(outside) not in refused["error"]
    refused = preferences_query(
        "like", context=_ctx(link_home), domain="music",
        item={"genre": "jazz"})
    assert refused["error_kind"] == "refused"
    assert outside.read_bytes() == b"not a database"
    # Corrupt SQLite: named unavailable, left byte-for-byte
    # untouched, never read as a fabricated empty store.
    corrupt_home = tmp_path / "corrupt"
    (corrupt_home / "data").mkdir(parents=True)
    (corrupt_home / "data" / "preferences.sqlite").write_bytes(
        b"\x00garbage" * 64)
    before = (corrupt_home / "data"
              / "preferences.sqlite").read_bytes()
    out = preferences_query("status", context=_ctx(corrupt_home))
    assert not out["ok"] and out["error_kind"] == "unavailable"
    out = preferences_query(
        "like", context=_ctx(corrupt_home), domain="music",
        item={"genre": "jazz"})
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert (corrupt_home / "data"
            / "preferences.sqlite").read_bytes() == before
    # Corrupt JSON: quarantined by name and named unavailable,
    # never silently emptied into fabricated zeros.
    json_path = tmp_path / "prefs.json"
    json_path.write_text("{corrupt")
    out = preferences_query("status", store_path=str(json_path))
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert "quarantined as prefs.json.corrupt-" in out["error"]
    assert str(tmp_path) not in out["error"]
    assert not json_path.exists()
    assert list(tmp_path.glob("prefs.json.corrupt-*"))
    # Wrong-shaped JSON is corrupt too, not an empty store.
    json_path.write_text("[1, 2]")
    out = preferences_query("status", store_path=str(json_path))
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert not json_path.exists()


def test_surfaces_delegate_legacy_shapes(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    monkeypatch.delenv("NM_PREFS_STORE", raising=False)
    # Brain tool.
    from nomorals.tools.preferences_standalone import register

    registered = {}

    class Registry:
        context = _ctx(tmp_path)

        def register(self, name, **kwargs):
            def deco(fn):
                registered[name] = fn
                return fn
            return deco

    register(Registry())
    brain = registered["preferences"]
    assert brain("status")["learned_weights"] == 0
    assert brain("like", domain="music",
                 pairs="genre:afrobeats,era:2010s")["ok"]
    shown = brain("show", domain="music")
    assert shown["weights"]["genre"]["afrobeats"] == 1.0
    ranked = brain("rank", domain="music", candidates_json=(
        '[{"title":"a","genre":"rock"},'
        '{"title":"b","genre":"afrobeats"}]'))
    assert ranked["ranked"][0]["item"]["title"] == "b"
    assert brain("search", query="afrobeats")["total"] == 1
    assert brain("weights")["total"] == 2
    assert not brain("bogus")["ok"]
    assert not brain("record", domain="music",
                     pairs="genre:jazz", approve="false")["ok"]
    assert not brain("list", limit="false")["ok"]
    assert not brain(42)["ok"]
    # Department tool.
    from nomorals.tools.preferences_department import (
        register as dept_register)

    dept = {}
    dept_register(SimpleNamespace(
        register=lambda name, **kw: (
            lambda fn: dept.setdefault(name, fn))))
    assert dept["preferences_department"]("health")["ok"]
    assert not dept["preferences_department"]("bogus-secret")["ok"]
    assert "bogus-secret" not in str(
        dept["preferences_department"]("bogus-secret"))
    # CLI.
    from nomorals.cmdline.commands.prefs import run_prefs

    code, text = run_prefs(["show", "music"])
    assert code == 0 and "genre:afrobeats" in text
    code, text = run_prefs(["dislike", "music", "genre:rock"])
    assert code == 0 and "-1.50" in text
    code, text = run_prefs(["rank", "music", "a=genre:rock",
                            "b=genre:afrobeats"])
    assert code == 0 and "1. b" in text
    code, text = run_prefs(["search", "afrobeats"])
    assert code == 0 and "afrobeats" in text
    code, text = run_prefs(["signals", "music"])
    assert code == 0 and "2 signal(s)" in text
    code, _ = run_prefs(["signals", "music", "0"])
    assert code == 2
    code, _ = run_prefs(["bogus"])
    assert code == 2
    # Chat board (Telegram + WhatsApp share this handler).
    from nomorals.agents.partner.runtime_reach import (
        RuntimeReachMixin)

    host = RuntimeReachMixin()
    host.context = _ctx(tmp_path)
    assert "afrobeats" in host._control_prefs("show music")
    assert "unknown domain" in host._control_prefs("show nope")
    assert "recorded" in host._control_prefs(
        "like food | spice:hot")
    assert "hot" in host._control_prefs("search hot")
    assert "Preferences" in host._control_prefs("status")
    assert "usage:" in host._control_prefs("frobnicate")
    assert "signals" in host._control_prefs("signals music")


def test_endpoint_get_post_only(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    monkeypatch.delenv("NM_PREFS_STORE", raising=False)
    ep = DevonEndpoints.__new__(DevonEndpoints)

    def call(command, src):
        request = SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=src if command == "GET" else {},
            json=lambda: src)
        return ep.h_devon_preferences(request)

    status, _ctype, body = call("GET", {"action": "status"})
    assert status == 200
    payload = json.loads(body)
    assert payload["learned_weights"] == 0
    assert payload["ready"] is False
    assert "person_id" not in payload
    assert list(tmp_path.iterdir()) == []
    assert str(tmp_path) not in body.decode()
    for command, src, want in (
            ("GET", {"action": "like", "domain": "music",
                     "item": {"genre": "secret"}}, 400),
            ("GET", {"action": "clear", "domain": "music",
                     "confirm": "true"}, 400),
            ("GET", {"action": "status", "bogus": "1"}, 400),
            ("GET", {"action": "show", "domain": "noscope"}, 404),
            ("GET", {"action": "show", "domain": "m"}, 403),
            ("GET", {"action": "list", "limit": "0"}, 400),
            ("GET", {"action": "weights",
                     "include_zero": "maybe"}, 400),
            ("POST", {"action": "like", "domain": "music",
                      "item": "genre:secret"}, 400),
            ("POST", {"action": "record", "domain": "music",
                      "item": {"genre": "jazz"},
                      "approve": "false"}, 400),
            ("POST", {"action": "rank", "domain": "music",
                      "candidates": "genre:jazz"}, 400),
            ("POST", {"action": "score", "domain": "music",
                      "item": {"genre": "jazz"},
                      "weight": "false"}, 400),
            ("POST", {"action": "clear", "domain": "music",
                      "confirm": "false"}, 400)):
        with pytest.raises(HttpError) as caught:
            call(command, src)
        assert caught.value.status == want, (command, src)
        assert "secret" not in str(caught.value)
    status, _ctype, body = call(
        "POST", {"action": "like", "domain": "music",
                 "item": {"genre": "afrobeats"}})
    assert status == 200
    payload = json.loads(body)
    assert payload["updates"]["genre"]["afrobeats"] == 1.0
    assert "person_id" not in payload
    assert str(tmp_path) not in body.decode()
    status, _ctype, body = call(
        "GET", {"action": "weights", "limit": "1"})
    payload = json.loads(body)
    assert payload["count"] == 1 and payload["total"] == 1
    status, _ctype, body = call(
        "POST", {"action": "score", "domain": "music",
                 "item": {"genre": "afrobeats"}, "weight": 0})
    assert status == 200
    assert json.loads(body)["adjustment"] == 0.0
