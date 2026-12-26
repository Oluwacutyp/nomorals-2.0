"""Wave 266: tech_radar parity query."""
import json
import os
from types import SimpleNamespace

import pytest

from nomorals.tech_radar.query import (
    format_tech_radar_query, tech_radar_is_write, tech_radar_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    yield


def test_status_and_catalog_absent_create_nothing(tmp_path):
    root = str(tmp_path / "home")
    out = tech_radar_query("status", root=root)
    assert out["ok"] and out["stats"]["store_state"] == "missing"
    assert out["stats"]["departments"] == 7
    assert out["stats"]["producers"] == 4
    assert out["stats"]["watchlist_enabled"] is False
    actions = tech_radar_query("actions", root=root, limit=2)
    assert actions["total"] == 23 and len(actions["items"]) == 2
    assert "Tech radar actions" in format_tech_radar_query(actions)
    depts = tech_radar_query("departments", root=root, limit=3)
    assert depts["total"] == 7 and depts["has_more"]
    caps = tech_radar_query("capabilities", root=root)
    assert caps["total"] == 7 and caps["departments"] == 7
    assert not os.path.exists(tmp_path / "home")
    assert tech_radar_is_write("ingest")
    assert tech_radar_is_write("scan")
    assert not tech_radar_is_write("assumptions")
    assert not tech_radar_is_write(123)


def test_scoped_reads_paged(tmp_path):
    root = str(tmp_path)
    unscoped = tech_radar_query("assumptions", root=root)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    assumptions = tech_radar_query(
        "assumptions", root=root, limit=2, **WHO)
    assert assumptions["ok"] and assumptions["total"] == 3
    assert "statement" not in json.dumps(assumptions)
    producers = tech_radar_query("producers", root=root, **WHO)
    assert producers["ok"] and producers["total"] == 4
    watch = tech_radar_query("watchlist", root=root, limit=2, **WHO)
    assert watch["ok"] and watch["enabled"] is False
    assert watch["total"] > 2
    idle = tech_radar_query("idle", root=root, **WHO)
    assert idle["ok"] and idle["total"] >= 1 and idle["jobs"]
    ladder = tech_radar_query("ladder", root=root, **WHO)
    assert ladder["ok"] and "stale_assumptions" in ladder["ladder"]
    dumped = json.dumps(assumptions)
    assert "tenant-secret" not in dumped
    assert "alice-secret" not in dumped
    assert str(tmp_path) not in dumped


def test_ingest_dedupe_signals_events_no_echo(tmp_path):
    root = str(tmp_path)
    first = tech_radar_query(
        "ingest", root=root, name="Wave266 signal", kind="tool",
        summary="sekrit-summary", capabilities=["telegram"],
        departments=["community"], trust=0, **WHO)
    assert first["ok"] and first["duplicate"] is False
    assert first["evaluation"]["verdict"] in (
        "prototype", "watch", "ignore", "adopt_candidate")
    assert "sekrit-summary" not in json.dumps(first)
    again = tech_radar_query(
        "ingest", root=root, name="Wave266 signal", kind="tool",
        **WHO)
    assert again["ok"] and again["duplicate"] is True
    signals = tech_radar_query("signals", root=root, **WHO)
    assert signals["ok"] and signals["total"] == 1
    assert signals["items"][0]["verdict"] is not None
    events = tech_radar_query(
        "events", root=root, contains="signal", **WHO)
    assert events["ok"] and events["total"] == 1
    health = tech_radar_query("health", root=root, **WHO)
    assert health["ok"] and health["health"]["signals"] == 1
    assert str(tmp_path) not in json.dumps(health)


def test_assumption_register_retire_replay_and_mission(tmp_path):
    root = str(tmp_path)
    registered = tech_radar_query(
        "register_assumption", root=root,
        text="sekrit assumption statement", **WHO)
    assert registered["ok"] and registered["assumption_id"]
    assert "sekrit" not in json.dumps(registered)
    listed = tech_radar_query("assumptions", root=root, **WHO)
    assert listed["total"] == 4  # replayed from the ledger
    retired = tech_radar_query(
        "retire_assumption", root=root,
        assumption_id=registered["assumption_id"], **WHO)
    assert retired["ok"] and retired["status"] == "retired"
    audit = tech_radar_query("audit", root=root, **WHO)
    assert audit["ok"]
    mission = tech_radar_query(
        "mission", root=root, text="sekrit goal",
        department="core", **WHO)
    assert mission["ok"] and mission["mission_id"]
    assert "sekrit" not in json.dumps(mission)


def test_scan_local_budget_and_proof(tmp_path):
    root = str(tmp_path)
    scan = tech_radar_query(
        "scan_local", root=root, budget=1, **WHO)
    assert scan["ok"] and scan["scan"]["new"] >= 1
    assert "no network" in scan["reply"]
    assert str(tmp_path) not in json.dumps(scan)
    store = tech_radar_query("store", root=root, **WHO)
    assert store["store"]["state"] == "ready"
    assert store["store"]["signals"] >= 1
    proof = tech_radar_query("proof", root=root, **WHO)
    assert proof["ok"] and proof["proof"]["ok"]
    assert proof["proof"]["full"] is False


def test_garbage_named_before_touch(tmp_path):
    root = str(tmp_path)
    cases = [
        (123, {}),
        ("bogus", {}),
        ("status", {"limit": True}),
        ("status", {"limit": 0}),
        ("status", {"offset": -1}),
        ("ingest", {"name": "x", "breaking": "false", **WHO}),
        ("ingest", {"name": "x", "capabilities": "telegram",
                    **WHO}),
        ("ingest", {"name": "x", "kind": "spaceship", **WHO}),
        ("ingest", {"name": "x", "maturity": "ancient", **WHO}),
        ("ingest", {"name": "x", "trust": "high", **WHO}),
        ("ingest", {"name": "x", "cost": -1, **WHO}),
        ("ingest", {**WHO}),
        ("scan_local", {"budget": -1, **WHO}),
        ("scan_local", {"budget": True, **WHO}),
        ("proof", {"full": "false", **WHO}),
        ("mission", {**WHO}),
        ("retire_assumption", {**WHO}),
        ("status", {"root": "   "}),
        ("status", {"unknown_field": 1}),
    ]
    for action, fields in cases:
        out = tech_radar_query(action, **{"root": root, **fields})
        assert not out["ok"], (action, fields, out)
        assert out["error_kind"] == "bad_input", (action, fields)
    unknown = tech_radar_query(
        "retire_assumption", root=root,
        assumption_id="asm-nope", **WHO)
    assert not unknown["ok"] and unknown["error_kind"] == "not_found"
    # Sibling strictness in the organ itself.
    from nomorals.tech_radar.models import Signal
    with pytest.raises(TypeError):
        Signal.from_dict({"name": "x", "breaking": "false"})
    with pytest.raises(TypeError):
        Signal.from_dict({"name": "x", "trust": True})
    with pytest.raises(TypeError):
        Signal.from_dict({"name": "x", "capabilities": 7})


def test_corrupt_and_symlink_ledger_refused_never_emptied(tmp_path):
    root = tmp_path / "home"
    state = root / "state" / "tech_radar"
    state.mkdir(parents=True)
    store = state / "ledger.jsonl"
    store.write_text(json.dumps(
        {"seq": True, "type": "signal_seen", "payload": {}}) + "\n",
        encoding="utf-8")
    before = store.read_text(encoding="utf-8")
    out = tech_radar_query("health", root=str(root), **WHO)
    assert not out["ok"] and out["error_kind"] == "unavailable"
    named = tech_radar_query("store", root=str(root), **WHO)
    assert named["ok"] and named["store"]["state"] == "corrupt"
    assert named["store"]["corrupt_rows"] == 1
    assert store.read_text(encoding="utf-8") == before
    store.unlink()
    outside = tmp_path / "outside.jsonl"
    outside.write_text("", encoding="utf-8")
    store.symlink_to(outside)
    out = tech_radar_query("store", root=str(root), **WHO)
    assert not out["ok"] and out["error_kind"] == "refused"


def test_command_main_and_nm_home_seam(tmp_path, monkeypatch, capsys):
    root = str(tmp_path)
    plain = tech_radar_query(
        "command", root=root, text="tech radar departments", **WHO)
    assert plain["ok"] and plain["action"] == "departments"
    assert plain["total"] == 7
    from nomorals.tech_radar.__main__ import main
    assert main(["status", "--root", root]) == 0
    assert "Tech radar:" in capsys.readouterr().out
    assert main(["doctor", "--root", root]) == 0
    assert "Tech radar health" in capsys.readouterr().out
    assert main(["departments", "--root", root, "--limit", "2"]) == 0
    assert "Tech radar departments" in capsys.readouterr().out
    monkeypatch.setenv("NM_HOME", "   ")
    from nomorals.core.paths import nm_home
    assert nm_home().name == ".nomorals"


def test_endpoint_get_post_honesty(tmp_path, monkeypatch):
    from nomorals.api.devon_endpoints import (
        ROUTES, ROUTE_DOCS, DevonEndpoints, HttpError)
    assert ("GET", "/v1/devon/tech-radar", "devon_tech_radar") in ROUTES
    assert "GET /v1/devon/tech-radar" in ROUTE_DOCS
    assert "POST /v1/devon/tech-radar" in ROUTE_DOCS
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    service = object.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = service.h_devon_tech_radar(
        req("GET", query={"action": "status"}))
    assert status == 200
    payload = json.loads(raw)
    assert payload["stats"]["departments"] == 7
    assert "reply" not in payload and "items" not in payload
    with pytest.raises(HttpError) as exc:
        service.h_devon_tech_radar(
            req("GET", query={"action": "ingest"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_tech_radar(
            req("GET", query={"action": "status", "summary": "leak"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_tech_radar(
            req("POST", body={"action": "assumptions"}))
    assert exc.value.status == 400  # unscoped
    status, _ct, raw = service.h_devon_tech_radar(req(
        "POST", body={"action": "assumptions", "limit": 2, **WHO}))
    payload = json.loads(raw)
    assert status == 200 and payload["total"] == 3
    assert "tenant-secret" not in raw.decode()
