"""Wave 14C careers: round-trip, merge/reopen, exact analytics, cohorts."""

from __future__ import annotations

import json
import time

import pytest

import nomorals.careers
import nomorals.careers.analytics
import nomorals.careers.department
import nomorals.careers.store
import nomorals.careers.surface
import nomorals.careers.tools
from nomorals.careers import CareerStore
from nomorals.careers.analytics import (
    analytics_parallel,
    cohort_analytics,
    export_csv,
    export_rows,
    import_csv,
    import_rows,
    pipeline_analytics,
)
from nomorals.careers.store import CareerError
from nomorals.careers.tools import run_careers_tool


def _store(tmp_path):
    store = CareerStore(tmp_path / "careers.json")
    app = store.add("Acme", "Engineer", source="referral")
    store.move(app.id, "applied")
    store.move(app.id, "interview")
    store.add_note(app.id, "panel went well")
    store.attach_cv(app.id, "cv-1")
    store.set_next_action(app.id, "send thank-you", time.time() + 86400)
    return store, app


def test_export_import_round_trip_fidelity(tmp_path):
    store, app = _store(tmp_path)
    rows = export_rows(store)
    other = CareerStore(tmp_path / "other.json")
    result = import_rows(other, rows)
    assert result["ok"] and len(result["added"]) == 1
    restored = other.list()[0]
    assert restored.id == app.id
    assert restored.stage == "interview"
    assert [h["stage"] for h in restored.history] == [
        "saved", "applied", "interview"]
    assert restored.notes and restored.cv_artifact_id == "cv-1"
    assert restored.next_action == "send thank-you"
    # CSV pair round-trips the flat fields.
    third = CareerStore(tmp_path / "third.json")
    csv_result = import_csv(third, export_csv(store))
    assert csv_result["ok"] and third.list()[0].company == "Acme"


def test_merge_duplicates_and_reopen(tmp_path):
    store, app = _store(tmp_path)
    dupe = store.add("Acme", "Engineer", source="board")
    store.move(dupe.id, "applied")
    assert store.find_duplicates()
    merged = store.merge_duplicates(app.id, dupe.id)
    assert merged["ok"] and len(store.list()) == 1
    assert merged["kept"]["stage"] == "interview"
    assert any("merged duplicate" in n["text"]
               for n in merged["kept"]["notes"])
    store.move(app.id, "rejected")
    with pytest.raises(CareerError):
        store.move(app.id, "applied")
    reopened = store.reopen(app.id, stage="applied")
    assert reopened.id != app.id and reopened.stage == "applied"
    assert store.get(app.id).stage == "rejected"  # outcome stays fact
    with pytest.raises(CareerError):
        store.reopen(reopened.id)


def test_parallel_analytics_exact_and_cohorts(tmp_path):
    store, _app = _store(tmp_path)
    for i in range(24):
        row = store.add(f"Co{i}", "Engineer", source=f"src{i % 3}")
        if i % 2:
            store.move(row.id, "applied")
        if i % 5 == 0:
            store.move(row.id, "screen")
    rows = store.list()
    serial = pipeline_analytics(rows)
    parallel = analytics_parallel(rows, workers=8)
    for key in ("total", "reached", "conversion", "sources",
                "time_in_stage_days", "submissions_last_4_weeks"):
        assert parallel[key] == serial[key], key
    assert parallel["parallel"] is True
    cohorts = cohort_analytics(rows)
    assert sum(c["total"] for c in cohorts["cohorts"].values()) == len(rows)


def test_store_cache_invalidation(tmp_path):
    store, app = _store(tmp_path)
    assert len(store.list()) == 1
    other = CareerStore(tmp_path / "careers.json")
    other.add("Globex", "Designer")
    # Fingerprint changed: the first instance sees the external write.
    assert len(store.list()) == 2
    assert store.doctor()["ok"]


def test_tools_and_department(tmp_path):
    path = str(tmp_path / "careers.json")
    added = run_careers_tool("add", path=path, company="Acme",
                             role="Engineer")
    assert added["ok"]
    app_id = added["application"]["id"]
    assert run_careers_tool("cohorts", path=path)["ok"]
    moved = run_careers_tool("move", path=path, ref=app_id,
                             stage="rejected")
    assert moved["ok"]
    reopened = run_careers_tool("reopen", path=path, ref=app_id)
    assert reopened["ok"] and reopened["reopened_from"] == app_id
    dept = nomorals.careers.department
    assert dept.tool_spec()["name"] == "careers_department"
    assert dept.qa_self_check()["ok"]
    assert json.dumps(dept.health(), default=str)
