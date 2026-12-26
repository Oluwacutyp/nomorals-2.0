"""Wave 265: anticipation parity query."""
import json
import os
from types import SimpleNamespace

import pytest

from nomorals.anticipation.query import (
    anticipation_is_write, anticipation_query,
    format_anticipation_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    yield


def test_status_and_catalog_absent_create_nothing(tmp_path):
    root = str(tmp_path / "home")
    out = anticipation_query("status", root=root)
    assert out["ok"] and out["stats"]["store_state"] == "missing"
    assert out["stats"]["mechanisms"] == 27
    assert out["stats"]["drillable"] == 27
    actions = anticipation_query("actions", root=root, limit=2)
    assert actions["total"] == 24 and len(actions["items"]) == 2
    assert "Anticipation actions" in format_anticipation_query(actions)
    mechs = anticipation_query("mechanisms", root=root, limit=3)
    assert mechs["total"] == 27 and mechs["has_more"]
    caps = anticipation_query("capabilities", root=root)
    assert caps["total"] == 7 and caps["mechanisms"] == 27
    assert not os.path.exists(tmp_path / "home")
    assert anticipation_is_write("pre-mortem")
    assert anticipation_is_write("tick")
    assert not anticipation_is_write("claims")
    assert not anticipation_is_write(123)


def test_scoped_reads_paged(tmp_path):
    root = str(tmp_path)
    unscoped = anticipation_query("claims", root=root)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    dims = anticipation_query("dimensions", root=root, limit=3, **WHO)
    assert dims["ok"] and dims["total"] == 12 and dims["has_more"]
    curr = anticipation_query("curriculum", root=root, **WHO)
    assert curr["ok"] and curr["total"] == 4
    held = anticipation_query("held_out", root=root, **WHO)
    assert held["ok"] and held["total"] == 10
    claims = anticipation_query("claims", root=root, limit=2, **WHO)
    assert claims["ok"] and claims["total"] == 27
    assert claims["claims"]["status_counts"] == {"never_drilled": 27}
    one = anticipation_query(
        "claim", root=root, mechanism="duplicate_delivery", **WHO)
    assert one["ok"] and one["claim"]["status"] == "never_drilled"
    idle = anticipation_query("idle", root=root, **WHO)
    assert idle["ok"] and idle["total"] == 5
    dumped = json.dumps(claims)
    assert "tenant-secret" not in dumped
    assert "alice-secret" not in dumped
    assert str(tmp_path) not in dumped


def test_pre_mortem_deploy_learn_no_echo(tmp_path):
    root = str(tmp_path)
    pm = anticipation_query(
        "pre_mortem", root=root, text="send sekrit-message to group",
        budget=0, limit=2, **WHO)
    assert pm["ok"] and pm["pre_mortem"]["verdict"] in (
        "proceed", "proceed_with_guards", "hold")
    assert pm["total"] > 2 and len(pm["items"]) == 2
    assert "sekrit-message" not in json.dumps(pm)
    deploy = anticipation_query(
        "deploy", root=root, text="sekrit deploy",
        components=["bridge"], budget=60, **WHO)
    assert deploy["ok"] and "sekrit" not in json.dumps(deploy)
    learned = anticipation_query(
        "learn", root=root, mechanism="duplicate_delivery",
        weight=0, detail="sekrit-detail", **WHO)
    assert learned["ok"] and learned["detail_chars"] == 13
    assert "sekrit-detail" not in json.dumps(learned)


def test_drill_evaluate_health_proof(tmp_path):
    root = str(tmp_path)
    drill = anticipation_query(
        "drill", root=root, mechanisms=["duplicate_delivery"], **WHO)
    assert drill["ok"] and drill["drill"]["proven_guards"] == [
        "duplicate_delivery"]
    ev = anticipation_query("evaluate", root=root, **WHO)
    assert ev["ok"] and ev["evaluate"]["after"]["cases"] == 10
    health = anticipation_query("health", root=root, **WHO)
    assert health["ok"] and health["health"]["ok"] is False
    assert "never_drilled" in health["reply"]
    assert str(tmp_path) not in json.dumps(health)
    proof = anticipation_query("proof", root=root, **WHO)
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
        ("pre_mortem", {"text": "x", "budget": -1, **WHO}),
        ("pre_mortem", {"text": "x", "budget": True, **WHO}),
        ("pre_mortem", {"guards": "duplicate_delivery",
                        "text": "x", **WHO}),
        ("drill", {"mechanisms": "duplicate_delivery", **WHO}),
        ("learn", {"mechanism": "duplicate_delivery",
                   "weight": "false", **WHO}),
        ("learn", {"mechanism": "duplicate_delivery",
                   "weight": -1, **WHO}),
        ("proof", {"full": "false", **WHO}),
        ("tick", {"profile": "huge", **WHO}),
        ("pre_mortem", {**WHO}),
        ("learn", {**WHO}),
        ("status", {"root": "   "}),
        ("status", {"unknown_field": 1}),
    ]
    for action, fields in cases:
        out = anticipation_query(action, **{"root": root, **fields})
        assert not out["ok"], (action, fields, out)
        assert out["error_kind"] == "bad_input", (action, fields)
    unknown = anticipation_query(
        "claim", root=root, mechanism="nope_mechanism", **WHO)
    assert not unknown["ok"] and unknown["error_kind"] == "not_found"
    # Sibling strictness in the organ itself.
    from nomorals.anticipation import AnticipationDepartment
    dept = AnticipationDepartment()
    with pytest.raises(TypeError):
        dept.learn_incident("duplicate_delivery", weight="false")
    with pytest.raises(TypeError):
        dept.pre_mortem("x", budget=True)
    with pytest.raises(TypeError):
        dept.pre_mortem("x", guards_in_place="duplicate_delivery")
    with pytest.raises(TypeError):
        dept.drill("duplicate_delivery")


def test_corrupt_and_symlink_store_refused_never_emptied(tmp_path):
    root = tmp_path / "home"
    store_dir = root / "state" / "anticipation"
    store_dir.mkdir(parents=True)
    store = store_dir / "drill_proofs.json"
    store.write_text(json.dumps({"scope": "owner", "proofs": {
        "x": {"at": True, "ladder": {}}}}), encoding="utf-8")
    before = store.read_text(encoding="utf-8")
    out = anticipation_query("health", root=str(root), **WHO)
    assert not out["ok"] and out["error_kind"] == "unavailable"
    named = anticipation_query("store", root=str(root), **WHO)
    assert named["ok"] and named["store"]["state"] == "corrupt"
    assert named["store"]["corrupt_rows"] == 1
    assert store.read_text(encoding="utf-8") == before
    assert list(store_dir.iterdir()) == [store]  # no quarantine move
    store.unlink()
    outside = tmp_path / "outside.json"
    outside.write_text("{}", encoding="utf-8")
    store.symlink_to(outside)
    out = anticipation_query("store", root=str(root), **WHO)
    assert not out["ok"] and out["error_kind"] == "refused"


def test_drill_live_and_tick_write_proofs(tmp_path):
    root = str(tmp_path)
    live = anticipation_query(
        "drill_live", root=root, mechanism="duplicate_delivery",
        **WHO)
    assert live["ok"]
    assert live["claim"]["status"] in (
        "guard_probe_passed", "proven_with_gap", "failed")
    assert live["claim"]["status"] != "proven"
    store = anticipation_query("store", root=root, **WHO)
    assert store["store"]["state"] == "ready"
    assert store["store"]["proofs"] == 1
    tick = anticipation_query(
        "tick", root=root, mechanisms=["silent_drop"], **WHO)
    assert tick["ok"] and tick["tick"]["drilled"] == ["silent_drop"]


def test_command_main_and_nm_home_seam(tmp_path, monkeypatch, capsys):
    root = str(tmp_path)
    plain = anticipation_query(
        "command", root=root, text="anticipation mechanisms", **WHO)
    assert plain["ok"] and plain["action"] == "mechanisms"
    assert plain["total"] == 27
    pm = anticipation_query(
        "command", root=root,
        text="anticipation pre_mortem send a group message", **WHO)
    assert pm["ok"] and pm["action"] == "pre_mortem"
    from nomorals.anticipation.__main__ import main
    assert main(["status", "--root", root]) == 0
    assert "Anticipation:" in capsys.readouterr().out
    assert main(["doctor", "--root", root]) == 0
    assert "Anticipation health" in capsys.readouterr().out
    assert main(["mechanisms", "--root", root, "--limit", "2"]) == 0
    assert "Anticipation mechanisms" in capsys.readouterr().out
    monkeypatch.setenv("NM_HOME", "   ")
    from nomorals.core.paths import nm_home
    assert nm_home().name == ".nomorals"


def test_endpoint_get_post_honesty(tmp_path, monkeypatch):
    from nomorals.api.devon_endpoints import (
        ROUTES, ROUTE_DOCS, DevonEndpoints, HttpError)
    assert ("GET", "/v1/devon/anticipation",
            "devon_anticipation") in ROUTES
    assert "GET /v1/devon/anticipation" in ROUTE_DOCS
    assert "POST /v1/devon/anticipation" in ROUTE_DOCS
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    service = object.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = service.h_devon_anticipation(
        req("GET", query={"action": "status"}))
    assert status == 200
    payload = json.loads(raw)
    assert payload["stats"]["mechanisms"] == 27
    assert "reply" not in payload and "items" not in payload
    with pytest.raises(HttpError) as exc:
        service.h_devon_anticipation(
            req("GET", query={"action": "pre_mortem"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_anticipation(
            req("GET", query={"action": "status", "text": "leak"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_anticipation(
            req("POST", body={"action": "claims"}))
    assert exc.value.status == 400  # unscoped
    status, _ct, raw = service.h_devon_anticipation(req(
        "POST", body={"action": "claims", "limit": 2, **WHO}))
    payload = json.loads(raw)
    assert status == 200 and payload["total"] == 27
    assert "tenant-secret" not in raw.decode()
