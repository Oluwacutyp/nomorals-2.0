"""Wave 269: capability_ladder parity query."""
import json
import os
import pathlib
from types import SimpleNamespace

import pytest

from nomorals.capability_ladder.query import (
    capability_ladder_is_write, capability_ladder_query,
    format_capability_ladder_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    yield


def test_status_and_catalog_absent_create_nothing(tmp_path):
    root = str(tmp_path / "home")
    out = capability_ladder_query("status", root=root)
    assert out["ok"] and out["stats"]["store_state"] == "missing"
    assert out["stats"]["missions"] == 24
    assert out["stats"]["specialists"] == 8
    actions = capability_ladder_query("actions", root=root, limit=2)
    assert actions["total"] == 29 and len(actions["items"]) == 2
    assert "Capability ladder actions" in \
        format_capability_ladder_query(actions)
    specialists = capability_ladder_query(
        "specialists", root=root, limit=2)
    assert specialists["total"] == 8 and specialists["has_more"]
    caps = capability_ladder_query("capabilities", root=root)
    assert caps["total"] == 7
    assert "Capability ladder:" in \
        format_capability_ladder_query(out)
    assert not os.path.exists(tmp_path / "home")
    assert capability_ladder_is_write("run")
    assert capability_ladder_is_write("record")
    assert not capability_ladder_is_write("velocity")
    assert not capability_ladder_is_write(123)


def test_scoped_missions_gates_no_identity_echo(tmp_path):
    root = str(tmp_path)
    unscoped = capability_ladder_query("missions", root=root)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    missions = capability_ladder_query(
        "missions", root=root, limit=3, **WHO)
    assert missions["ok"] and missions["total"] == 24
    assert len(missions["items"]) == 3 and missions["has_more"]
    filtered = capability_ladder_query(
        "missions", root=root, contains="sekrit-mission-zzz",
        **WHO)
    assert filtered["ok"] and filtered["total"] == 0
    assert "sekrit-mission-zzz" not in json.dumps(filtered)
    detail = capability_ladder_query(
        "mission", root=root, name="research_build_test", **WHO)
    assert detail["ok"]
    assert detail["mission_detail"]["mission"] == \
        "research_build_test"
    missing = capability_ladder_query(
        "mission", root=root, name="nope", **WHO)
    assert not missing["ok"]
    assert missing["error_kind"] == "not_found"
    gates = capability_ladder_query("gates", root=root, **WHO)
    assert gates["ok"]
    assert gates["gates"]["provider"]["status"] == "unverified"
    assert gates["gates"]["live_proof"]["claim_ceiling"] == \
        "local_slice_only"
    tiers = capability_ladder_query(
        "claim_tiers", root=root, limit=2, **WHO)
    assert tiers["ok"] and tiers["total"] == 4
    verdicts = capability_ladder_query(
        "verdicts", root=root, limit=2, **WHO)
    assert verdicts["ok"] and verdicts["total"] == 5
    dumped = json.dumps(gates)
    assert "tenant-secret" not in dumped
    assert "alice-secret" not in dumped
    assert str(tmp_path) not in dumped


def test_live_proof_never_minted_without_records(tmp_path):
    root = str(tmp_path)
    empty = capability_ladder_query("live_proof", root=root, **WHO)
    assert empty["ok"]
    assert empty["claim_ceiling"] == "local_slice_only"
    assert set(empty["live_proof"]["missing_kinds"]) == {
        "provider", "deployment", "surface"}
    fake = capability_ladder_query(
        "live_proof", root=root,
        live_proof_records={"provider": {
            "provider": "sekrit-provider", "model": "m",
            "ok": "false", "source": "live",
            "checked_at": 9999999999,
            "evidence_sha256": "a" * 64}}, **WHO)
    assert fake["ok"]
    assert fake["claim_ceiling"] == "local_slice_only"
    assert "sekrit-provider" not in json.dumps(fake)
    gate = capability_ladder_query(
        "provider_gate", root=root,
        provider_probe={"ok": "false",
                        "provider": "sekrit-provider",
                        "model": "m", "checked_at": 9999999999},
        **WHO)
    assert gate["ok"]
    assert gate["provider_gate"]["status"] == "unverified"
    assert "sekrit-provider" not in json.dumps(gate)


def test_run_record_velocity_history_ledger(tmp_path):
    root = str(tmp_path)
    run = capability_ladder_query(
        "run", root=root, seed=0,
        missions=["research_build_test"],
        department_score=0, stale_assumptions=0,
        adoption_lags_days=[0], **WHO)
    assert run["ok"] and run["total"] == 1
    assert run["claim_level"] == "local_slice_only"
    assert run["substrate_context"]["weight_in_capability"] == 0
    assert run["substrate_context"]["department_score"] == 0
    assert not run["recorded"]
    store = capability_ladder_query("store", root=root, **WHO)
    assert store["ok"] and store["store"]["state"] == "missing"
    recorded = capability_ladder_query(
        "record", root=root, seed=17,
        missions=["research_build_test"], **WHO)
    assert recorded["ok"] and recorded["recorded"]
    store = capability_ladder_query("store", root=root, **WHO)
    assert store["store"]["state"] == "ready"
    assert store["store"]["entries"] == 1
    history = capability_ladder_query(
        "history", root=root, limit=2, **WHO)
    assert history["ok"] and history["total"] == 1
    assert history["items"][0]["claim_level"] == \
        "local_slice_only"
    velocity = capability_ladder_query(
        "velocity", root=root, window_days=14,
        stale_assumptions=0, **WHO)
    assert velocity["ok"]
    assert velocity["verdict"] == "insufficient_history"
    assert velocity["velocity"]["stale_assumptions"] == 0
    health = capability_ladder_query("health", root=root, **WHO)
    assert health["ok"] and health["health"]["status"] == "ok"
    assert str(tmp_path) not in json.dumps(history)


def test_schedule_spec_install_and_daily_run(tmp_path):
    root = str(tmp_path)
    spec = capability_ladder_query(
        "schedule_spec", root=root, hour=0, minute=0, **WHO)
    assert spec["ok"]
    assert spec["schedule_spec"]["schedule"]["cron"] == "0 0 * * *"
    assert spec["schedule_spec"]["installed"] is False
    assert str(tmp_path) not in json.dumps(spec)
    radar = capability_ladder_query("tech_radar", root=root, **WHO)
    assert radar["ok"] and radar["tech_radar"]["present"] is False
    plan = capability_ladder_query(
        "schedule_install", root=root, **WHO)
    assert plan["ok"]
    assert plan["schedule_install"]["dry_run"] is True
    assert plan["schedule_install"]["written"] == []
    applied = capability_ladder_query(
        "schedule_install", root=root, apply=True, **WHO)
    assert applied["ok"]
    assert len(applied["schedule_install"]["written"]) == 3
    assert str(tmp_path) not in json.dumps(applied)
    daily = capability_ladder_query(
        "daily_run", root=root, seed=17,
        missions=["research_build_test"], **WHO)
    assert daily["ok"] and daily["exit_code"] == 2  # alert named
    assert daily["alert"] is True
    assert daily["daily_run"]["claim_level"] == \
        "local_slice_only"
    assert str(tmp_path) not in json.dumps(daily)


def test_qa_proof_and_run_mission(tmp_path):
    root = str(tmp_path)
    qa = capability_ladder_query("qa", root=root, limit=2, **WHO)
    assert qa["ok"] and qa["qa_ok"] and len(qa["items"]) == 2
    assert qa["total"] == 4
    proof = capability_ladder_query(
        "proof", root=root, name="research_build_test", **WHO)
    assert proof["ok"] and proof["total"] == 1
    assert proof["claim_level"] == "local_slice_only"
    one = capability_ladder_query(
        "run_mission", root=root, name="research_build_test",
        seed=0, **WHO)
    assert one["ok"]
    assert one["items"][0]["mission"] == "research_build_test"
    stats = capability_ladder_query("stats", root=root, **WHO)
    assert stats["ok"] and stats["stats"]["missions"] == 24


def test_garbage_named_before_touch(tmp_path):
    root = str(tmp_path)
    cases = [
        (123, {}),
        ("bogus", {}),
        ("status", {"limit": True}),
        ("status", {"limit": 0}),
        ("status", {"offset": -1}),
        ("run", {"missions": "research_build_test", **WHO}),
        ("run", {"missions": [123], **WHO}),
        ("run", {"missions": ["nope"], **WHO}),
        ("run", {"seed": True, **WHO}),
        ("run", {"seed": "false", **WHO}),
        ("run", {"record_history": "false", **WHO}),
        ("run", {"department_score": "false", **WHO}),
        ("velocity", {"window_days": 0, **WHO}),
        ("velocity", {"window_days": "false", **WHO}),
        ("velocity", {"stale_assumptions": True, **WHO}),
        ("velocity", {"adoption_lags_days": "0", **WHO}),
        ("schedule_spec", {"hour": 24, **WHO}),
        ("schedule_spec", {"hour": True, **WHO}),
        ("schedule_install", {"apply": "false", **WHO}),
        ("live_proof", {"live_proof_records": "false", **WHO}),
        ("provider_gate", {"provider_probe": "false", **WHO}),
        ("store", {"path": "/etc/ledger.jsonl", **WHO}),
        ("store", {"path": "../escape.jsonl", **WHO}),
        ("dispatch", {"text": "bogus", **WHO}),
        ("command", {"text": "ladder bogus", **WHO}),
        ("status", {"root": "   "}),
        ("status", {"unknown_field": 1}),
    ]
    for action, fields in cases:
        out = capability_ladder_query(
            action, **{"root": root, **fields})
        assert not out["ok"], (action, fields, out)
        assert out["error_kind"] in (
            "bad_input", "refused", "not_found"), (
            action, fields, out)
    # Sibling strictness in the organ itself.
    from nomorals.capability_ladder.core import provider_gate
    from nomorals.capability_ladder.evolution import (
        default_state_dir, velocity_report)
    from nomorals.capability_ladder.live_proof import (
        validate_live_proof)
    from nomorals.capability_ladder.runner import run_ladder
    from nomorals.capability_ladder.schedule import (
        build_daily_job_spec, install_schedule)
    assert provider_gate(
        {"ok": "false", "provider": "p", "model": "m",
         "checked_at": 9999999999})["status"] == "unverified"
    with pytest.raises(TypeError):
        provider_gate("false")
    with pytest.raises(TypeError):
        validate_live_proof("false")
    with pytest.raises(TypeError):
        run_ladder(missions="research_build_test")
    with pytest.raises(TypeError):
        run_ladder(seed=True)
    with pytest.raises(TypeError):
        build_daily_job_spec(hour=True)
    with pytest.raises(TypeError):
        install_schedule(build_daily_job_spec(), apply="false")
    with pytest.raises(Exception):
        velocity_report(window_days="false")
    assert default_state_dir("   ").name == "capability_ladder"
    assert not str(default_state_dir("   ")).startswith(
        str(pathlib.Path.cwd()) + "/state")


def test_corrupt_and_symlink_ledger_refused_never_emptied(tmp_path):
    root = tmp_path / "home"
    state = root / "state" / "capability_ladder"
    state.mkdir(parents=True)
    ledger = state / "capability_ladder_history.jsonl"
    ledger.write_text(
        '{"recorded_at": "false", "mission_scores": {}}\n'
        "not json\n", encoding="utf-8")
    before = ledger.read_text(encoding="utf-8")
    named = capability_ladder_query(
        "store", root=str(root), **WHO)
    assert named["ok"] and named["store"]["state"] == "corrupt"
    assert named["store"]["corrupt_lines"] == 2
    history = capability_ladder_query(
        "history", root=str(root), **WHO)
    assert history["ok"] and history["corrupt_lines"] == 2
    velocity = capability_ladder_query(
        "velocity", root=str(root), **WHO)
    assert velocity["ok"]
    assert velocity["velocity"]["integrity"]["trustworthy"] \
        is False
    out = capability_ladder_query(
        "record", root=str(root),
        missions=["research_build_test"], **WHO)
    assert not out["ok"] and out["error_kind"] == "unavailable"
    out = capability_ladder_query(
        "daily_run", root=str(root),
        missions=["research_build_test"], **WHO)
    assert not out["ok"] and out["error_kind"] == "unavailable"
    status = capability_ladder_query("status", root=str(root))
    assert status["ok"]
    assert status["stats"]["store_state"] == "corrupt"
    assert ledger.read_text(encoding="utf-8") == before
    assert not list(state.glob("*.corrupt-*"))
    ledger.unlink()
    outside = tmp_path / "outside.jsonl"
    outside.write_text("", encoding="utf-8")
    ledger.symlink_to(outside)
    out = capability_ladder_query(
        "store", root=str(root), **WHO)
    assert not out["ok"] and out["error_kind"] == "refused"


def test_command_main_legacy_shapes_and_endpoint(
        tmp_path, monkeypatch, capsys):
    root = str(tmp_path)
    plain = capability_ladder_query(
        "command", root=root, text="ladder missions", limit=2,
        **WHO)
    assert plain["ok"] and plain["action"] == "missions"
    assert plain["total"] == 24
    dispatched = capability_ladder_query(
        "dispatch", root=root, text="verdicts", limit=2, **WHO)
    assert dispatched["ok"] and dispatched["total"] == 5
    from nomorals.capability_ladder.__main__ import main
    assert main(["status", "--home", root]) == 0
    assert "Capability ladder:" in capsys.readouterr().out
    assert main(["missions", "--home", root, "--limit", "2"]) == 0
    assert "missions" in capsys.readouterr().out
    # Legacy shapes preserved.
    assert main(["history", "--state-dir",
                 str(tmp_path / "state")]) == 0
    legacy = json.loads(capsys.readouterr().out)
    assert legacy["entries"] == [] and legacy["corrupt"] == []
    assert main(["schedule-spec", "--state-dir",
                 str(tmp_path / "state")]) == 0
    legacy = json.loads(capsys.readouterr().out)
    assert legacy["installed"] is False
    monkeypatch.setenv("NM_HOME", "   ")
    from nomorals.core.paths import nm_home
    assert nm_home().name == ".nomorals"
    # Endpoint wiring.
    from nomorals.api.devon_endpoints import (
        ROUTES, ROUTE_DOCS, DevonEndpoints, HttpError)
    assert ("GET", "/v1/devon/capability-ladder",
            "devon_capability_ladder") in ROUTES
    assert "GET /v1/devon/capability-ladder" in ROUTE_DOCS
    assert "POST /v1/devon/capability-ladder" in ROUTE_DOCS
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    service = object.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = service.h_devon_capability_ladder(
        req("GET", query={"action": "status"}))
    assert status == 200
    payload = json.loads(raw)
    assert payload["stats"]["missions"] == 24
    assert "reply" not in payload and "items" not in payload
    with pytest.raises(HttpError) as exc:
        service.h_devon_capability_ladder(
            req("GET", query={"action": "run"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_capability_ladder(
            req("GET", query={"action": "status",
                              "contains": "leak"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_capability_ladder(
            req("POST", body={"action": "missions"}))
    assert exc.value.status == 400  # unscoped
    status, _ct, raw = service.h_devon_capability_ladder(req(
        "POST", body={"action": "missions", "limit": 2, **WHO}))
    payload = json.loads(raw)
    assert status == 200 and payload["total"] == 24
    assert "tenant-secret" not in raw.decode()
    assert str(tmp_path) not in raw.decode()
