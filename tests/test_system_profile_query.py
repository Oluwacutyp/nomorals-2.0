"""Wave 268: system_profile parity query."""
import json
import os
from types import SimpleNamespace

import pytest

from nomorals.system_profile.query import (
    format_system_profile_query, system_profile_is_write,
    system_profile_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    monkeypatch.setenv("NM_SYSPROFILE_REFRESH_S", "0")
    monkeypatch.delenv("NM_SYSPROFILE_DEPT_STATE", raising=False)
    monkeypatch.delenv("NM_PROFILE", raising=False)
    yield


def test_status_and_catalog_absent_create_nothing(tmp_path):
    root = str(tmp_path / "home")
    out = system_profile_query("status", root=root)
    assert out["ok"] and out["stats"]["store_state"] == "missing"
    assert out["stats"]["specialists"] == 6
    assert out["stats"]["pipeline_stages"] == 6
    actions = system_profile_query("actions", root=root, limit=2)
    assert actions["total"] == 27 and len(actions["items"]) == 2
    assert "System profile actions" in \
        format_system_profile_query(actions)
    specialists = system_profile_query(
        "specialists", root=root, limit=2)
    assert specialists["total"] == 6 and specialists["has_more"]
    caps = system_profile_query("capabilities", root=root)
    assert caps["total"] == 7
    assert "System profile:" in format_system_profile_query(out)
    assert not os.path.exists(tmp_path / "home")
    assert system_profile_is_write("refresh")
    assert system_profile_is_write("invalidate")
    assert not system_profile_is_write("show")
    assert not system_profile_is_write(123)


def test_scoped_profile_reads_no_identity_echo(tmp_path):
    root = str(tmp_path)
    unscoped = system_profile_query("show", root=root)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    show = system_profile_query("show", root=root, **WHO)
    assert show["ok"] and show["profile"]["detected_kind"]
    assert show["line"]
    dumped = json.dumps(show)
    assert "tenant-secret" not in dumped
    assert "alice-secret" not in dumped
    assert str(tmp_path) not in dumped
    assert '"hostname"' not in dumped
    assert '"public_ip"' not in dumped
    assert '"local_ips"' not in dumped
    line = system_profile_query("line", root=root, **WHO)
    assert line["ok"] and line["detected_kind"]
    gaps = system_profile_query("gaps", root=root, limit=2, **WHO)
    assert gaps["ok"] and gaps["count"] == gaps["total"]
    assert len(gaps["items"]) <= 2
    cached = system_profile_query(
        "cached", root=root, max_age_s=0, **WHO)
    assert cached["ok"] and cached["profile"]["detected_kind"]
    pipeline = system_profile_query(
        "pipeline", root=root, limit=2, **WHO)
    assert pipeline["ok"] and pipeline["total"] == 6
    assert len(pipeline["items"]) == 2


def test_apps_paged_and_filtered(tmp_path):
    root = str(tmp_path)
    apps = system_profile_query("apps", root=root, limit=3, **WHO)
    assert apps["ok"] and len(apps["items"]) <= 3
    assert apps["total"] >= len(apps["items"])
    for row in apps["items"]:
        assert "executable_path" not in row
        assert "install_location" not in row
    missing = system_profile_query(
        "apps", root=root, query="sekrit-app-zzz", **WHO)
    assert missing["ok"] and missing["total"] == 0
    assert "sekrit-app-zzz" not in json.dumps(missing)
    assert str(tmp_path) not in json.dumps(apps)


def test_refresh_live_invalidate_and_ledger(tmp_path):
    root = str(tmp_path)
    refreshed = system_profile_query("refresh", root=root, **WHO)
    assert refreshed["ok"]
    assert isinstance(refreshed["changed_keys"], list)
    assert refreshed["profile"]["detected_kind"]
    live = system_profile_query("live", root=root, **WHO)
    assert live["ok"] and "live_status" in live
    assert live["changes_count"] >= 0
    store = system_profile_query("store", root=root, **WHO)
    assert store["ok"] and store["store"]["state"] in (
        "ready", "missing")
    history = system_profile_query(
        "history", root=root, limit=2, **WHO)
    assert history["ok"] and len(history["items"]) <= 2
    assert "public_ip" not in json.dumps(history)
    audit = system_profile_query("audit", root=root, limit=2, **WHO)
    assert audit["ok"] and len(audit["items"]) <= 2
    invalidated = system_profile_query(
        "invalidate", root=root, **WHO)
    assert invalidated["ok"] and invalidated["invalidated"]


def test_health_metrics_learning_qa_proof(tmp_path):
    root = str(tmp_path)
    health = system_profile_query("health", root=root, **WHO)
    assert health["ok"] and health["health"]["status"]
    assert str(tmp_path) not in json.dumps(health)
    metrics = system_profile_query("metrics", root=root, **WHO)
    assert metrics["ok"] and "actions" in metrics["metrics"]
    learning = system_profile_query("learning", root=root, **WHO)
    assert learning["ok"] and "shared" in learning["learning"]
    targets = system_profile_query(
        "targets", root=root, limit=2, **WHO)
    assert targets["ok"] and len(targets["items"]) <= 2
    stats = system_profile_query("stats", root=root, **WHO)
    assert stats["ok"] and "metrics" in stats
    qa = system_profile_query("qa", root=root, limit=3, **WHO)
    assert qa["ok"] and qa["qa_ok"] and len(qa["items"]) == 3
    proof = system_profile_query("proof", root=root, **WHO)
    assert proof["ok"] and proof["proof"]["ok"]
    assert "public_ip" not in json.dumps(proof)


def test_garbage_named_before_touch(tmp_path):
    root = str(tmp_path)
    cases = [
        (123, {}),
        ("bogus", {}),
        ("status", {"limit": True}),
        ("status", {"limit": 0}),
        ("status", {"offset": -1}),
        ("show", {"public_ip": "false", **WHO}),
        ("show", {"full": "false", **WHO}),
        ("show", {"workers": True, **WHO}),
        ("show", {"workers": "false", **WHO}),
        ("cached", {"max_age_s": "false", **WHO}),
        ("cached", {"max_age_s": -1, **WHO}),
        ("show", {"probe_timeout_s": -1, **WHO}),
        ("apps", {"query": 123, **WHO}),
        ("show", {"configured_kind": 123, **WHO}),
        ("store", {"path": "/etc/ledger.json", **WHO}),
        ("store", {"path": "../escape.json", **WHO}),
        ("dispatch", {"text": "bogus", **WHO}),
        ("command", {"text": "sysprofile bogus", **WHO}),
        ("status", {"root": "   "}),
        ("status", {"unknown_field": 1}),
    ]
    for action, fields in cases:
        out = system_profile_query(
            action, **{"root": root, **fields})
        assert not out["ok"], (action, fields, out)
        assert out["error_kind"] in ("bad_input", "refused"), (
            action, fields, out)
    # Sibling strictness in the organ itself.
    from nomorals.system_profile import apps_inventory, department
    from nomorals.system_profile.profile import (
        cached_system_profile, detect_system_profile)
    with pytest.raises(TypeError):
        apps_inventory(query=123)
    with pytest.raises(TypeError):
        apps_inventory(limit="false")
    with pytest.raises(TypeError):
        department.audit_trail(limit=True)
    with pytest.raises(TypeError):
        department.snapshot_history(limit=-1)
    with pytest.raises(TypeError):
        department.resolve_workers("false")
    with pytest.raises(TypeError):
        department.probe_timeout_s("false")
    bad = department.run_system_profile_department(123)
    assert not bad["ok"] and bad["error_kind"] == "bad_input"
    with pytest.raises(TypeError):
        detect_system_profile(include_public_ip="false")
    with pytest.raises(TypeError):
        cached_system_profile(max_age_s="false")
    from nomorals.tools.system_profile import system_profile_sync
    assert not system_profile_sync(
        action="show", public_ip="false")["ok"]
    assert not system_profile_sync(
        action="cached", max_age_s="false")["ok"]
    assert not system_profile_sync(action=123)["ok"]


def test_corrupt_and_symlink_ledger_refused_never_emptied(tmp_path):
    root = tmp_path / "home"
    ledger_dir = root / "system_profile"
    ledger_dir.mkdir(parents=True)
    ledger = ledger_dir / "department_state.json"
    ledger.write_text(json.dumps(
        {"schema": "nomorals.system_profile.department/v1",
         "actions": [], "audit": [], "snapshots": [],
         "recoveries": True}), encoding="utf-8")
    before = ledger.read_text(encoding="utf-8")
    named = system_profile_query("store", root=str(root), **WHO)
    assert named["ok"] and named["store"]["state"] == "corrupt"
    assert named["store"]["corrupt_files"] == 1
    out = system_profile_query("health", root=str(root), **WHO)
    assert not out["ok"] and out["error_kind"] == "unavailable"
    out = system_profile_query("refresh", root=str(root), **WHO)
    assert not out["ok"] and out["error_kind"] == "unavailable"
    # Catalog reads do not touch the ledger and still answer.
    status = system_profile_query("status", root=str(root))
    assert status["ok"]
    assert status["stats"]["store_state"] == "corrupt"
    assert ledger.read_text(encoding="utf-8") == before
    assert not list(ledger_dir.glob("*.corrupt-*"))
    ledger.unlink()
    outside = tmp_path / "outside.json"
    outside.write_text("{}", encoding="utf-8")
    ledger.symlink_to(outside)
    out = system_profile_query("store", root=str(root), **WHO)
    assert not out["ok"] and out["error_kind"] == "refused"


def test_command_main_legacy_shapes_and_nm_home_seam(
        tmp_path, monkeypatch, capsys):
    root = str(tmp_path)
    plain = system_profile_query(
        "command", root=root, text="/sysprofile gaps", **WHO)
    assert plain["ok"] and plain["action"] == "gaps"
    dispatched = system_profile_query(
        "dispatch", root=root, text="pipeline", limit=2, **WHO)
    assert dispatched["ok"] and dispatched["total"] == 6
    from nomorals.system_profile.__main__ import main
    assert main(["status", "--home", root]) == 0
    assert "System profile:" in capsys.readouterr().out
    assert main(["apps", "--home", root, "--limit", "2"]) == 0
    assert "Installed apps" in capsys.readouterr().out
    # Legacy department shapes preserved without query flags.
    assert main(["health"]) == 0
    legacy = json.loads(capsys.readouterr().out)
    assert legacy["department"] == "system_profile"
    assert "specialists" in legacy
    assert main(["doctor"]) == 0
    legacy = json.loads(capsys.readouterr().out)
    assert legacy["qa"]["ok"] and legacy["health"]["status"]
    monkeypatch.setenv("NM_HOME", "   ")
    from nomorals.core.paths import nm_home
    assert nm_home().name == ".nomorals"


def test_endpoint_and_brain_chat_delegation(tmp_path, monkeypatch):
    from nomorals.api.devon_endpoints import (
        ROUTES, ROUTE_DOCS, DevonEndpoints, HttpError)
    assert ("GET", "/v1/devon/system-profile",
            "devon_system_profile") in ROUTES
    assert "GET /v1/devon/system-profile" in ROUTE_DOCS
    assert "POST /v1/devon/system-profile" in ROUTE_DOCS
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    service = object.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = service.h_devon_system_profile(
        req("GET", query={"action": "status"}))
    assert status == 200
    payload = json.loads(raw)
    assert payload["stats"]["specialists"] == 6
    assert "reply" not in payload and "items" not in payload
    with pytest.raises(HttpError) as exc:
        service.h_devon_system_profile(
            req("GET", query={"action": "refresh"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_system_profile(
            req("GET", query={"action": "status",
                              "query": "leak"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_system_profile(
            req("POST", body={"action": "gaps"}))
    assert exc.value.status == 400  # unscoped
    status, _ct, raw = service.h_devon_system_profile(req(
        "POST", body={"action": "gaps", "limit": 2, **WHO}))
    payload = json.loads(raw)
    assert status == 200 and payload["count"] == payload["total"]
    assert "tenant-secret" not in raw.decode()
    assert str(tmp_path) not in raw.decode()
    # Brain/chat tool surfaces delegate here, legacy shapes kept.
    from nomorals.tools.system_profile import system_profile_sync
    line = system_profile_sync(action="line")
    assert line["ok"] and line["line"]
    show = system_profile_sync(action="show", public_ip=False)
    assert show["ok"] and show["profile"]["detected_kind"]
    assert "system profile" in show["text"].lower()
    scoped = system_profile_sync(action="gaps", limit=2, **WHO)
    assert scoped["ok"] and scoped["department"] == "system_profile"
    from nomorals.tools.system_profile_department import register
    captured = {}

    class _Registry:
        def register(self, name, **kwargs):
            def deco(fn):
                captured[name] = fn
                return fn
            return deco

    register(_Registry())
    tool = captured["system_profile_department"]
    assert tool("health")["ok"]
    refused = tool("refresh")
    assert not refused["ok"] and refused["error_kind"] == "refused"
    scoped = tool("gaps", limit=2, **WHO)
    assert scoped["ok"] and scoped["count"] == scoped["total"]
