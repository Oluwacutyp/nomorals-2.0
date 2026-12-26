"""Wave 187: soundtrack parity composition."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.music_sources.placements import (
    SEED_PLACEMENTS,
    Placement,
    open_store,
)
from nomorals.tools import soundtrack as soundtrack_tool_module
from nomorals.tools.soundtrack import (
    format_soundtrack_query,
    soundtrack_is_write,
    soundtrack_query,
)


def test_catalogue_works_placements_paged_reads_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    seen = []
    for offset in range(0, 11, 4):
        out = soundtrack_query("actions", limit=4, offset=offset,
                               home=home)
        assert out["ok"] and out["total"] == 11
        seen += [r["name"] for r in out["catalogue"]]
    assert len(seen) == len(set(seen)) == 11
    assert out["post_only"] == ["clip", "add", "vote"]
    assert soundtrack_is_write("identify")
    assert soundtrack_is_write("add") and soundtrack_is_write("vote")
    assert not soundtrack_is_write("lookup")
    assert not soundtrack_is_write("catalogue")

    status = soundtrack_query("status", home=home)
    assert status["store_present"] is False
    assert status["placements"] == len(SEED_PLACEMENTS)
    assert status["works"] == 11
    assert "seed catalogue" in status["note"]

    works, offset = [], 0
    while True:
        page = soundtrack_query("works", limit=5, offset=offset,
                                home=home)
        assert page["ok"] and page["total"] == 11
        assert page["count"] == len(page["works"])
        works += [r["work_title"] for r in page["works"]]
        if not page["has_more"]:
            break
        offset += page["count"]
    assert len(works) == len(set(works)) == 11
    films = soundtrack_query("works", kind="FILM", home=home)
    assert films["ok"] and films["total"] == 9
    assert all(r["work_kind"] == "film" for r in films["works"])

    rows, offset = [], 0
    while True:
        page = soundtrack_query("catalogue", limit=6, offset=offset,
                                home=home)
        assert page["ok"] and page["total"] == len(SEED_PLACEMENTS)
        rows += [(r["work_title"], r["season"], r["episode"],
                  r["track_title"]) for r in page["placements"]]
        if not page["has_more"]:
            break
        offset += page["count"]
    assert len(rows) == len(set(rows)) == len(SEED_PLACEMENTS)
    filtered = soundtrack_query("placements", query="kate bush",
                                kind="tv", season=4, home=home)
    assert filtered["ok"] and filtered["total"] == 3
    assert all(r["provenance"] == "curated"
               and r["confidence"] == 0.8
               and r["verified"] is False
               and r["play"].startswith("/play ")
               for r in filtered["placements"])
    assert not (tmp_path / "home").exists()  # reads touch nothing


def test_lookup_and_song_real_organ_tmp_home(tmp_path):
    home = str(tmp_path / "home")
    out = soundtrack_query("lookup", query="Stranger Things S4E4",
                           home=home)
    assert out["ok"] and out["work"] == "Stranger Things"
    assert out["season"] == 4 and out["episode"] == 4
    row = out["placements"][0]
    assert row["track_artist"] == "Kate Bush"
    assert "Vecna" in row["scene_note"]
    assert row["provenance"] == "curated"
    assert row["confidence"] == 0.8 and row["verified"] is False
    assert "not supervisor-verified" in row["trust_label"]
    assert row["play"].startswith("/play Running Up That Hill")
    assert "Kate Bush" in out["reply"]
    # Season-only, episode-only and NxN asks answer exactly that
    # slice, never silently the whole work.
    season = soundtrack_query("lookup",
                              query="Stranger Things season 4",
                              home=home)
    assert season["ok"] and season["total"] == 4
    assert season["season"] == 4 and season["episode"] is None
    episode = soundtrack_query("lookup",
                               query="Stranger Things episode 9",
                               home=home)
    assert episode["ok"] and episode["total"] == 2
    assert {r["track_title"] for r in episode["placements"]} == {
        "Master of Puppets",
        "Running Up That Hill (A Deal with God)"}
    nxn = soundtrack_query("lookup", query="The Sopranos 6x21",
                           home=home)
    assert nxn["ok"] and nxn["placements"][0]["track_artist"] == \
        "Journey"
    by_work = soundtrack_query("lookup", work="Pulp Fiction",
                               home=home)
    assert by_work["ok"] and by_work["kind"] == "film"
    assert by_work["total"] == 2
    page = soundtrack_query("lookup", query="Stranger Things",
                            limit=3, offset=3, home=home)
    assert page["ok"] and page["total"] == 4
    assert page["count"] == 1 and page["has_more"] is False

    song = soundtrack_query(
        "song", track="Running Up That Hill (A Deal with God)",
        artist="Kate Bush", limit=2, home=home)
    assert song["ok"] and song["total"] == 3
    assert song["has_more"] is True
    rest = soundtrack_query(
        "song", track="Running Up That Hill (A Deal with God)",
        artist="Kate Bush", limit=2, offset=2, home=home)
    keys = [(r["season"], r["episode"])
            for r in song["placements"] + rest["placements"]]
    assert keys == [(4, 1), (4, 4), (4, 9)]
    assert "Where that song plays" in song["reply"]
    assert not (tmp_path / "home").exists()


def test_validation_before_any_touch(tmp_path):
    home = str(tmp_path / "home")
    cases = [
        ("explode", {}),
        (42, {}),
        ("lookup", {"query": "Pulp Fiction", "limit": True}),
        ("lookup", {"query": "Pulp Fiction", "offset": -1}),
        ("lookup", {"query": "Pulp Fiction", "limit": 0}),
        ("lookup", {}),
        ("lookup", {"query": 42}),
        ("song", {}),
        ("song", {"track": "  "}),
        ("clip", {}),
        ("clip", {"path": 42}),
        ("add", {"work": "Severance", "track": "T"}),
        ("add", {"work": "Severance", "track": "T",
                  "artist": "A"}),  # no scene
        ("add", {"track": "T", "artist": "A", "scene": "S"}),
        ("add", {"work": "W", "track": "T", "artist": "A",
                  "scene": "S", "kind": "banana"}),
        ("add", {"work": "W", "track": "T", "artist": "A",
                  "scene": "S", "kind": "film", "season": 1,
                  "episode": 2}),
        ("add", {"work": "W", "track": "T", "artist": "A",
                  "scene": "S", "season": True, "episode": 2}),
        ("add", {"work": "W", "track": "T", "artist": "A",
                  "scene": "S", "season": 1.5, "episode": 2}),
        ("add", {"work": "W", "track": "T", "artist": "A",
                  "scene": "S", "season": "1", "episode": 2}),
        ("add", {"work": "W", "track": "T", "artist": "A",
                  "scene": "S", "season": 1}),  # episode missing
        ("add", {"work": "W", "track": "T", "artist": "A",
                  "scene": "S", "season": -1, "episode": 2}),
        ("vote", {"work": "Pulp Fiction"}),
        ("vote", {"track": "Misirlou"}),
        ("vote", {"work": "Pulp Fiction", "track": "Misirlou",
                  "confirm": "false"}),
        ("placements", {"kind": "banana"}),
        ("placements", {"season": "4"}),
        ("status", {"home": 42}),
    ]
    for action, kw in cases:
        kw.setdefault("home", home)
        out = soundtrack_query(action, **kw)
        assert not out["ok"], (action, kw)
        assert out["error_kind"] == "bad_input", (action, kw)
    assert not (tmp_path / "home").exists()
    # Organ root-fixes: garbage is refused, case is normalised.
    assert Placement(work_kind="TV", work_title="X",
                     track_title="T").work_kind == "tv"
    with pytest.raises(ValueError):
        Placement(work_kind="banana", work_title="X",
                   track_title="T")
    with pytest.raises(TypeError):
        Placement(work_title="X", track_title="T", season=True)
    with pytest.raises(TypeError):
        Placement(work_title="X", track_title="T",
                   confidence="high")


def test_honest_not_found_refused_unavailable_upstream(tmp_path):
    home = str(tmp_path / "home")
    unknown = soundtrack_query(
        "lookup", query="Some Show That Does Not Exist S1E1",
        home=home)
    assert not unknown["ok"]
    assert unknown["error_kind"] == "not_found"
    assert "not in the catalogue" in unknown["error"]
    episode = soundtrack_query("lookup",
                               query="Stranger Things S4E2",
                               home=home)
    assert not episode["ok"]
    assert episode["error_kind"] == "not_found"
    assert "S4E4" in episode["error"]  # names what is recorded
    film_episode = soundtrack_query("lookup",
                                    query="Pulp Fiction S1E1",
                                    home=home)
    assert not film_episode["ok"]
    assert film_episode["error_kind"] == "bad_input"
    song = soundtrack_query("song", track="No Such Song Ever",
                            home=home)
    assert not song["ok"] and song["error_kind"] == "not_found"
    wrong_artist = soundtrack_query("song", track="Misirlou",
                                    artist="Kate Bush", home=home)
    assert not wrong_artist["ok"]
    assert wrong_artist["error_kind"] == "not_found"
    vote_work = soundtrack_query("vote", work="Nope Show",
                                 track="T", home=home)
    assert not vote_work["ok"]
    assert vote_work["error_kind"] == "not_found"
    vote_curated = soundtrack_query("vote", work="Pulp Fiction",
                                    track="Misirlou", home=home)
    assert not vote_curated["ok"]
    assert vote_curated["error_kind"] == "refused"
    assert "curated" in vote_curated["error"]
    no_identifier = soundtrack_query("clip", path="/tmp/x.wav",
                                     home=home, identify_fn=False)
    assert not no_identifier["ok"]
    assert no_identifier["error_kind"] == "unavailable"

    def boom(path):
        raise RuntimeError("fingerprint exploded")

    failed = soundtrack_query("clip", path="/tmp/x.wav", home=home,
                              identify_fn=boom)
    assert not failed["ok"] and failed["error_kind"] == "upstream"
    garbage = soundtrack_query(
        "clip", path="/tmp/x.wav", home=home,
        identify_fn=lambda p: {"ok": True, "title": 42})
    assert not garbage["ok"] and garbage["error_kind"] == "upstream"
    no_match = soundtrack_query(
        "clip", path="/tmp/x.wav", home=home,
        identify_fn=lambda p: {"ok": False,
                               "reason": "no match in library"})
    assert not no_match["ok"]
    assert no_match["error_kind"] == "not_found"
    assert "no match" in no_match["error"]


def test_add_vote_clip_honest_and_corrupt_store_recovers(tmp_path):
    home = str(tmp_path / "home")
    added = soundtrack_query(
        "add", work="Severance", kind="TV", season=2, episode=3,
        scene="closing credits", track="Unknown Song",
        artist="Unknown Artist", home=home)
    assert added["ok"] and added["added"] is True
    assert added["placement"]["provenance"] == "owner"
    assert added["placement"]["confidence"] == 0.95
    assert added["placement"]["verified"] is True
    assert added["store_present"] is True
    again = soundtrack_query(
        "add", work="Severance", kind="tv", season=2, episode=3,
        scene="closing credits", track="Unknown Song",
        artist="Unknown Artist", home=home)
    assert again["ok"] and again["added"] is False
    assert "already recorded" in again["reply"]
    found = soundtrack_query("lookup", query="Severance S2E3",
                             home=home)
    assert found["ok"] and found["total"] == 1
    assert "your own watching" in found["reply"]

    store = open_store(home)
    store.add(Placement(
        work_kind="tv", work_title="The Wire", season=1, episode=1,
        scene_note="opening montage",
        track_title="Way Down in the Hole",
        track_artist="The Blind Boys of Alabama",
        provenance="community", confidence=0.5))
    store.close()
    voted = soundtrack_query("vote", work="The Wire",
                             track="Way Down in the Hole",
                             confirm=True, home=home)
    assert voted["ok"] and voted["placement"]["confirms"] == 1
    assert voted["placement"]["confidence"] > 0.5
    denied = soundtrack_query("vote", work="The Wire",
                              track="Way Down in the Hole",
                              confirm=False, home=home)
    assert denied["ok"] and denied["placement"]["denies"] == 1

    clip = soundtrack_query(
        "clip", path="/tmp/eddie.wav", home=home,
        identify_fn=lambda p: {
            "ok": True, "title": "Master of Puppets",
            "artist": "Metallica", "score": 0.9})
    assert clip["ok"] and clip["track"] == "Master of Puppets"
    assert clip["placements"][0]["work_title"] == "Stranger Things"
    unplaced = soundtrack_query(
        "clip", path="/tmp/rick.wav", home=home,
        identify_fn=lambda p: {
            "ok": True, "title": "Never Gonna Give You Up",
            "artist": "Rick Astley", "score": 0.9})
    assert not unplaced["ok"]
    assert unplaced["error_kind"] == "not_found"
    assert "Never Gonna Give You Up" in unplaced["error"]

    corrupt_home = tmp_path / "corrupt"
    data = corrupt_home / "data"
    data.mkdir(parents=True)
    (data / "soundtrack_placements.sqlite").write_bytes(
        b"not a database" * 64)
    status = soundtrack_query("status", home=str(corrupt_home))
    assert status["ok"]
    assert status["recovered_from_corruption"] is True
    assert status["placements"] == len(SEED_PLACEMENTS)
    assert Path(status["corrupt_backup"]).is_file()


def test_format_plain_words_parity(tmp_path):
    home = str(tmp_path / "home")
    status_text = format_soundtrack_query(
        soundtrack_query("status", limit=3, home=home))
    assert "Soundtrack actions:" in status_text
    assert "clip (POST-only)" in status_text or \
        "…more" in status_text
    assert "Provenance:" in status_text
    lookup_text = format_soundtrack_query(soundtrack_query(
        "lookup", query="Pulp Fiction", home=home))
    assert "Misirlou — Dick Dale" in lookup_text
    assert "[curated, confidence 0.8]" in lookup_text
    assert "not supervisor-verified" in lookup_text
    assert "/play Misirlou — Dick Dale" in lookup_text
    song_text = format_soundtrack_query(soundtrack_query(
        "song", track="Misirlou", home=home))
    assert "Pulp Fiction" in song_text
    assert "Provenance:" in song_text
    works_text = format_soundtrack_query(soundtrack_query(
        "works", limit=2, home=home))
    assert "Soundtrack works (11):" in works_text
    assert "…more — ask for the next page." in works_text
    error_text = format_soundtrack_query(soundtrack_query(
        "lookup", query="Nope Show", home=home))
    assert error_text.startswith("Soundtrack:")
    assert "not in the catalogue" in error_text
    assert format_soundtrack_query({}) == "Soundtrack: failed"
    assert format_soundtrack_query(None) == "Soundtrack: failed"


def test_endpoint_get_reads_post_writes(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    endpoints = DevonEndpoints.__new__(DevonEndpoints)

    def request(method, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=method),
            query=query or {}, json=lambda: body or {})

    status, _ctype, payload = endpoints.h_devon_soundtrack(
        request("GET", {"action": "status"}))
    out = json.loads(payload)
    assert status == 200 and out["store_present"] is False
    assert out["placements"] == len(SEED_PLACEMENTS)
    status, _ctype, payload = endpoints.h_devon_soundtrack(
        request("GET", {"action": "lookup",
                        "query": "Stranger Things S4E4"}))
    out = json.loads(payload)
    assert status == 200
    assert out["placements"][0]["track_artist"] == "Kate Bush"
    status, _ctype, payload = endpoints.h_devon_soundtrack(
        request("GET", {"action": "placements", "limit": "2",
                        "offset": "2"}))
    out = json.loads(payload)
    assert status == 200 and out["count"] == 2
    assert out["total"] == len(SEED_PLACEMENTS)
    assert out["has_more"] is True
    assert not (tmp_path / "home").exists()  # GET created nothing

    for action in ("add", "vote", "clip"):
        with pytest.raises(HttpError) as exc:
            endpoints.h_devon_soundtrack(
                request("GET", {"action": action,
                                "path": "/tmp/x.wav"}))
        assert exc.value.status == 400
        assert "POST-only" in str(exc.value)
    with pytest.raises(HttpError) as exc:
        endpoints.h_devon_soundtrack(
            request("GET", {"action": "lookup",
                            "query": "Nope Show"}))
    assert exc.value.status == 404
    with pytest.raises(HttpError) as exc:
        endpoints.h_devon_soundtrack(
            request("GET", {"action": "lookup",
                            "query": "Pulp Fiction S1E1"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        endpoints.h_devon_soundtrack(
            request("POST", body={"action": "vote",
                                  "work": "Pulp Fiction",
                                  "track": "Misirlou",
                                  "confirm": "yes"}))
    assert exc.value.status == 400  # garbage confirm refused
    with pytest.raises(HttpError) as exc:
        endpoints.h_devon_soundtrack(
            request("POST", body={"action": "vote",
                                  "work": "Pulp Fiction",
                                  "track": "Misirlou",
                                  "confirm": True}))
    assert exc.value.status == 403  # curated takes no votes

    status, _ctype, payload = endpoints.h_devon_soundtrack(
        request("POST", body={
            "action": "add", "work": "Severance", "kind": "tv",
            "season": 2, "episode": 3, "scene": "closing credits",
            "track": "Unknown Song", "artist": "Unknown Artist"}))
    out = json.loads(payload)
    assert status == 200 and out["added"] is True
    # The write landed in the NM_HOME store the brain reads.
    status, _ctype, payload = endpoints.h_devon_soundtrack(
        request("GET", {"action": "lookup",
                        "query": "Severance S2E3"}))
    assert json.loads(payload)["total"] == 1

    monkeypatch.setattr(
        soundtrack_tool_module, "_identify_clip",
        lambda path: {"ok": True, "title": "Master of Puppets",
                      "artist": "Metallica", "score": 0.9})
    status, _ctype, payload = endpoints.h_devon_soundtrack(
        request("POST", body={"action": "clip",
                              "path": "/tmp/eddie.wav"}))
    out = json.loads(payload)
    assert status == 200 and out["track"] == "Master of Puppets"
    assert out["placements"][0]["work_title"] == "Stranger Things"
