"""Wave-4 living world organ tests (local simulation, tmp store)."""
from __future__ import annotations

import json

import pytest

from nomorals.tools.living_world import living_world


@pytest.fixture()
def store(tmp_path):
    return str(tmp_path / "world.json")


def make(store, seed=7):
    out = living_world(action="create", world="lagos-2", name="Lagos-2",
                       seed=seed, _store_path=store)
    assert out["ok"], out
    return out


def test_create_status_list_persist(store):
    out = make(store)
    assert out["world"]["tick"] == 0
    assert out["world"]["proof"] == "local-simulation"
    again = living_world(action="status", world="lagos-2",
                         _store_path=store)
    assert again["world"]["name"] == "Lagos-2"
    listed = living_world(action="list", _store_path=store)
    assert listed["total"] == 1
    dup = living_world(action="create", world="lagos-2",
                       _store_path=store)
    assert not dup["ok"] and dup["error_kind"] == "refused"


def test_tick_deterministic_replay(store, tmp_path):
    make(store)
    living_world(action="tick", world="lagos-2", steps=10,
                 _store_path=store)
    first = living_world(action="status", world="lagos-2",
                         _store_path=store)["world"]
    other = str(tmp_path / "other.json")
    make(other)
    living_world(action="tick", world="lagos-2", steps=10,
                 _store_path=other)
    second = living_world(action="status", world="lagos-2",
                          _store_path=other)["world"]
    assert first == second
    assert first["tick"] == 10


def test_tick_request_id_never_double_advances(store):
    make(store)
    living_world(action="tick", world="lagos-2", steps=3,
                 request_id="r1", _store_path=store)
    replay = living_world(action="tick", world="lagos-2", steps=3,
                          request_id="r1", _store_path=store)
    assert replay["replayed"] is True
    assert replay["world"]["tick"] == 3


def test_spawn_move_snapshot_map(store):
    make(store)
    out = living_world(action="spawn", world="lagos-2", entity="anu",
                       kind="person", name="Anu", x=10, y=10,
                       _store_path=store)
    assert out["ok"] and out["entity"]["x"] == 10
    moved = living_world(action="move", world="lagos-2", entity="anu",
                         x=50, y=50, _store_path=store)
    assert moved["entity"]["x"] == 50
    snap = living_world(action="snapshot", world="lagos-2",
                        _store_path=store)
    assert "P" in snap["map"] and "Lagos-2" in snap["text"]
    dup = living_world(action="spawn", world="lagos-2", entity="anu",
                       _store_path=store)
    assert not dup["ok"]


def test_event_effects_and_feed(store):
    make(store)
    before = living_world(action="status", world="lagos-2",
                          _store_path=store)["world"]
    out = living_world(action="event", world="lagos-2", kind="harvest",
                       text="big harvest", _store_path=store)
    assert out["world"]["resources"]["food"] == \
        before["resources"]["food"] + 120.0
    feed = living_world(action="feed", world="lagos-2", limit=2,
                        _store_path=store)
    assert feed["events"][0]["text"] == "big harvest"
    assert feed["total"] >= 2


def test_validation_refusals(store):
    assert not living_world(action="create", world="Bad Slug!",
                            _store_path=store)["ok"]
    assert living_world(action="status", world="nope",
                        _store_path=store)["error_kind"] == "not_found"
    make(store)
    for kwargs in ({"action": "tick", "steps": 0},
                   {"action": "tick", "steps": True},
                   {"action": "tick", "steps": -1},  # free-caps: 101 ticks is valid now
                   {"action": "spawn", "entity": "x", "kind": "dragon"},
                   {"action": "spawn", "entity": "x", "x": 100},
                   {"action": "event", "kind": "meteor"},
                   {"action": "bogus"}):
        out = living_world(world="lagos-2", _store_path=store, **kwargs)
        assert not out["ok"], kwargs


def test_delete_requires_exact_name(store):
    make(store)
    assert not living_world(action="delete", world="lagos-2",
                            name="wrong", _store_path=store)["ok"]
    out = living_world(action="delete", world="lagos-2", name="Lagos-2",
                       _store_path=store)
    assert out["ok"]
    assert living_world(action="list",
                        _store_path=store)["total"] == 0


def test_corrupt_store_refused_not_overwritten(store, tmp_path):
    path = tmp_path / "world.json"
    path.write_text(json.dumps({"schema": 99, "worlds": {}}))
    out = living_world(action="list", _store_path=store)
    assert not out["ok"] and out["error_kind"] == "refused"
    assert json.loads(path.read_text())["schema"] == 99


def test_seasons_and_invariants_over_long_run(store):
    make(store, seed=42)
    out = living_world(action="tick", world="lagos-2", steps=100,
                       _store_path=store)
    world = out["world"]
    assert world["tick"] == 100
    assert world["season"] in ("spring", "summer", "autumn", "winter")
    assert world["population"] >= 0
    assert 0 <= world["morale"] <= 100
    assert all(v >= 0 for v in world["resources"].values())
