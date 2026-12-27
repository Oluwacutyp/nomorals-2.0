"""Wave 14C people: merge/export/doctor, insights, tools, concurrency."""

from __future__ import annotations

import json
import threading

import nomorals.people
import nomorals.people.department
import nomorals.people.insights
import nomorals.people.migrate
import nomorals.people.service
import nomorals.people.store
import nomorals.people.tools
from nomorals.people import PeopleService, PersonStore
from nomorals.people.insights import (
    closeness_distribution,
    duplicate_candidates,
    fresh_closeness,
    neighbours,
    path_between,
    reconnect_plan,
    relationship_graph,
)
from nomorals.people.migrate import (
    migrate_from_relationships,
    migration_preview,
)
from nomorals.people.tools import run_people_tool


def _store():
    store = PersonStore(":memory:")
    store.ensure("ada", "Ada Lovelace")
    store.ensure("grace", "Grace Hopper")
    store.ensure("alan", "Alan Turing")
    store.add_link("ada", "grace", "colleague")
    store.add_link("grace", "alan", "colleague")
    return store


def test_graph_neighbours_path():
    store = _store()
    graph = relationship_graph(store)
    assert graph["nodes"] == 3 and len(graph["edges"]) == 2
    assert graph["degree"]["grace"] == 2
    near = neighbours(store, "ada", depth=2)
    assert {n["person_id"] for n in near["neighbours"]} == {"grace", "alan"}
    path = path_between(store, "ada", "alan")
    assert path["ok"] and path["path"] == ["ada", "grace", "alan"]
    assert not path_between(store, "ada", "nobody")["ok"]


def test_merge_duplicates_and_candidates():
    store = _store()
    store.ensure("ada-2", "Ada Lovelace")
    store.add_note("ada-2", "duplicate note")
    store.record_inbound("ada-2")
    assert duplicate_candidates(store.all_people())
    merged = store.merge_people("ada", "ada-2")
    assert merged["ok"]
    assert "duplicate note" in merged["kept"]["notes"]
    assert merged["kept"]["inbound_count"] >= 1
    # Merged record stays, marked — history never deleted.
    assert "merged into ada" in store.get("ada-2")["notes"]


def test_export_import_round_trip_and_doctor(tmp_path):
    store = _store()
    store.add_note("ada", "met at the studio")
    gift_id = store.add_gift("ada", "book", "given", date="2026-12-01")
    obligation = store.link_obligation("ada", "c1", "send draft")
    assert store.set_obligation_status(obligation, "done")["status"] == "done"
    rows = store.export_rows()
    other = PersonStore(tmp_path / "people.sqlite")
    result = other.import_rows(rows)
    assert result["ok"] and result["inserted"] == 3
    again = other.import_rows(rows)
    assert again["inserted"] == 0
    assert other.get("ada")["notes"].count("met at the studio") == 1
    assert len(other.gifts_for("ada")) == 1
    assert other.doctor()["ok"]
    assert other.doctor()["integrity"] == "ok"
    assert gift_id >= 1


def test_fresh_closeness_and_reconnect():
    now = 1_800_000_000.0
    person = {"person_id": "ada", "display_name": "Ada",
              "closeness": 0.9, "warmth": 0.8, "inbound_count": 50,
              "outbound_count": 50, "owner_initiated_count": 5,
              "first_seen": now - 400 * 86400,
              "last_inbound": now - 120 * 86400,
              "last_outbound": now - 120 * 86400, "last_topic": "engines"}
    assert fresh_closeness(person, now=now) < 0.9
    plan = reconnect_plan([person], now=now)
    assert plan and plan[0]["days_quiet"] == 120.0
    dist = closeness_distribution([person], now=now)
    assert dist["total"] == 1 and sum(dist["bands"].values()) == 1


def test_concurrent_recording_lossless():
    store = _store()
    threads = [threading.Thread(
        target=lambda: store.record_inbound("ada")) for _ in range(24)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert store.get("ada")["inbound_count"] == 24


def test_migration_preview_and_run():
    store = PersonStore(":memory:")
    tracker = {"relationships": {
        "ada": {"person_id": "ada", "display_name": "Ada",
                "notes": ["first"]}}}
    preview = migration_preview(tracker, store)
    assert preview["would_insert"] == ["ada"]
    assert migrate_from_relationships(tracker, store) == 1
    assert migrate_from_relationships(tracker, store) == 0


def test_service_and_tools(tmp_path):
    service = PeopleService(store=_store())
    assert service.closeness()["ok"]
    assert service.status()["total"] == 3
    db = str(tmp_path / "people.sqlite")
    assert run_people_tool("add", db_path=db, name="Ada Lovelace")["ok"]
    assert run_people_tool("status", db_path=db)["total"] == 1
    assert run_people_tool("distribution", db_path=db)["total"] == 1
    assert run_people_tool("doctor", db_path=db)["ok"]
    assert run_people_tool("bogus", db_path=db)["ok"] is False
    dept = nomorals.people.department
    assert dept.tool_spec()["name"] == "people_department"
    assert dept.qa_self_check()["ok"]
    assert dept.self_proof()["ok"]
    assert json.dumps(dept.health(), default=str)
