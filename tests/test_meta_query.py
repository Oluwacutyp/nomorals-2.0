"""Wave 267: meta parity query."""
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.meta.query import (
    format_meta_query, meta_is_write, meta_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    monkeypatch.delenv("NM_META_SNAPSHOT", raising=False)
    monkeypatch.delenv("NM_META_WORKERS", raising=False)
    yield


def _tree(root: Path) -> Path:
    pkg = root / "nomorals"
    (pkg / "engines").mkdir(parents=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "engines" / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "engines" / "used.py").write_text(
        "def run():\n    return 1\n", encoding="utf-8")
    (pkg / "engines" / "orphan.py").write_text(
        "def run():\n    return 2\n", encoding="utf-8")
    (pkg / "main_mod.py").write_text(
        "from nomorals.engines import used\n", encoding="utf-8")
    return root


def test_status_and_catalog_absent_create_nothing(tmp_path):
    root = str(tmp_path / "home")
    out = meta_query("status", root=root)
    assert out["ok"] and out["stats"]["store_state"] == "missing"
    assert out["stats"]["catalogue_entries"] == 45
    assert out["stats"]["catalogue_counts"] == {
        "wired": 41, "dormant": 2, "partial": 2}
    actions = meta_query("actions", root=root, limit=2)
    assert actions["total"] == 22 and len(actions["items"]) == 2
    assert "Meta actions" in format_meta_query(actions)
    specialists = meta_query("specialists", root=root, limit=2)
    assert specialists["total"] == 6 and specialists["has_more"]
    caps = meta_query("capabilities", root=root)
    assert caps["total"] == 7
    assert "Meta:" in format_meta_query(out)
    assert not os.path.exists(tmp_path / "home")
    assert meta_is_write("scan")
    assert meta_is_write("snapshot")
    assert not meta_is_write("entries")
    assert not meta_is_write(123)


def test_scoped_catalogue_reads_paged_no_echo(tmp_path):
    root = str(tmp_path)
    unscoped = meta_query("entries", root=root)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    dormant = meta_query(
        "entries", root=root, status="dormant", **WHO)
    assert dormant["ok"] and dormant["total"] == 2
    assert {i["name"] for i in dormant["items"]} == {
        "integrations payments", "integrations MQTT"}
    page = meta_query("entries", root=root, limit=5, offset=5, **WHO)
    assert page["total"] == 45 and len(page["items"]) == 5
    found = meta_query("find", root=root, keyword="mqtt", **WHO)
    assert found["ok"] and found["total"] == 1
    missing = meta_query(
        "find", root=root, keyword="sekrit-keyword", **WHO)
    assert missing["ok"] and missing["total"] == 0
    assert "sekrit-keyword" not in json.dumps(missing)
    counts = meta_query("status_counts", root=root, **WHO)
    assert counts["counts"]["wired"] == 41
    verify = meta_query("verify", root=root, **WHO)
    assert verify["ok"] and verify["verified"] == 45
    assert verify["verify_ok"] and verify["total"] == 0
    dumped = json.dumps(dormant)
    assert "tenant-secret" not in dumped
    assert "alice-secret" not in dumped
    assert str(tmp_path) not in dumped


def test_scan_synthetic_bounded_and_full(tmp_path):
    root = str(tmp_path / "home")
    tree = str(_tree(tmp_path / "tree"))
    bounded = meta_query(
        "scan", root=root, scan_root=tree, scan_limit=2,
        workers=0, **WHO)
    assert bounded["ok"] and bounded["scan"]["truncated"] is True
    assert bounded["scan"]["complete"] is False
    assert "truncated" in bounded["reply"]
    full = meta_query(
        "scan", root=root, scan_root=tree, workers=1, **WHO)
    assert full["ok"] and full["scan"]["scanned"] == 3
    assert full["scan"]["dormant_total"] == 2
    assert {i["module"] for i in full["items"]} == {
        "nomorals.engines.orphan", "nomorals.main_mod"}
    assert all(not i["path"].startswith("/") for i in full["items"])
    filtered = meta_query(
        "scan", root=root, scan_root=tree, contains="orphan", **WHO)
    assert filtered["total"] == 1
    zero = meta_query(
        "scan", root=root, scan_root=tree, scan_limit=0, **WHO)
    assert zero["ok"] and zero["scan"]["scanned"] == 0
    assert zero["scan"]["truncated"] is True
    assert str(tmp_path) not in json.dumps(full)


def test_reconcile_snapshot_diff_store(tmp_path):
    root = str(tmp_path / "home")
    tree = str(_tree(tmp_path / "tree"))
    outcome = meta_query(
        "reconcile", root=root, scan_root=tree, **WHO)
    assert outcome["ok"]
    assert outcome["reconcile"]["catalogue_entries"] == 45
    assert outcome["reconcile"]["complete"] is True
    assert outcome["reconcile"]["dormant_but_referenced"] == 2
    early = meta_query("diff", root=root, **WHO)
    assert not early["ok"] and early["error_kind"] == "not_found"
    first = meta_query(
        "snapshot", root=root, scan_root=tree, **WHO)
    assert first["ok"] and first["snapshot"]["scanned"] == 3
    assert first["snapshot"]["dormant"] == 2
    assert str(tmp_path) not in json.dumps(first)
    second = meta_query(
        "snapshot", root=root, scan_root=tree, **WHO)
    assert second["ok"]
    store = meta_query("store", root=root, **WHO)
    assert store["store"]["state"] == "ready"
    assert store["store"]["prev"] is True
    drift = meta_query("diff", root=root, **WHO)
    assert drift["ok"] and drift["total"] == 0
    assert drift["diff"]["still_dormant"] == 2


def test_health_metrics_learning_qa_proof(tmp_path):
    root = str(tmp_path)
    health = meta_query("health", root=root, **WHO)
    assert health["ok"] and health["health"]["status"] == "ok"
    assert str(tmp_path) not in json.dumps(health)
    metrics = meta_query("metrics", root=root, **WHO)
    assert metrics["ok"] and "actions" in metrics["metrics"]
    learning = meta_query("learning", root=root, **WHO)
    assert learning["ok"] and "shared" in learning["learning"]
    qa = meta_query("qa", root=root, limit=3, **WHO)
    assert qa["ok"] and qa["qa_ok"] and len(qa["items"]) == 3
    proof = meta_query("proof", root=root, **WHO)
    assert proof["ok"] and proof["proof"]["ok"]


def test_garbage_named_before_touch(tmp_path):
    root = str(tmp_path)
    cases = [
        (123, {}),
        ("bogus", {}),
        ("status", {"limit": True}),
        ("status", {"limit": 0}),
        ("status", {"offset": -1}),
        ("scan", {"full": "false", **WHO}),
        ("scan", {"workers": True, **WHO}),
        ("scan", {"workers": "false", **WHO}),
        ("scan", {"scan_limit": -1, **WHO}),
        ("scan", {"scan_root": "   ", **WHO}),
        ("scan", {"scan_root": "../elsewhere", **WHO}),
        ("entries", {"status": "sorta-wired", **WHO}),
        ("entries", {"status": 123, **WHO}),
        ("find", {**WHO}),
        ("find", {"keyword": 123, **WHO}),
        ("snapshot", {"path": "/etc/snapshot.json", **WHO}),
        ("snapshot", {"path": "../escape.json", **WHO}),
        ("dispatch", {"text": "bogus", **WHO}),
        ("command", {"text": "organs bogus", **WHO}),
        ("status", {"root": "   "}),
        ("status", {"unknown_field": 1}),
    ]
    for action, fields in cases:
        out = meta_query(action, **{"root": root, **fields})
        assert not out["ok"], (action, fields, out)
        assert out["error_kind"] in ("bad_input", "refused"), (
            action, fields, out)
    # Sibling strictness in the organ itself.
    from nomorals.meta import department, expose_dormant
    from nomorals.meta.dormant_inventory import resolve_workers, scan
    with pytest.raises(TypeError):
        expose_dormant.entries(status=123)
    with pytest.raises(ValueError):
        expose_dormant.entries(status="sekrit-status")
    with pytest.raises(TypeError):
        expose_dormant.find(123)
    with pytest.raises(TypeError):
        scan(limit=True)
    with pytest.raises(TypeError):
        scan(use_cache="false")
    with pytest.raises(TypeError):
        resolve_workers("false")
    with pytest.raises(TypeError):
        department.diff_snapshots(
            {"scan": {"dormant": [{"module": 7}]}}, {"scan": {}})
    with pytest.raises(ValueError):
        department.snapshot_path("   ")
    with pytest.raises(TypeError):
        department.record_outcome("qa", "false")


def test_corrupt_and_symlink_snapshot_refused_never_emptied(tmp_path):
    root = tmp_path / "home"
    meta_dir = root / "meta"
    meta_dir.mkdir(parents=True)
    store = meta_dir / "inventory_snapshot.json"
    store.write_text(json.dumps(
        {"schema": "nomorals.meta.snapshot/v1", "taken_at": True,
         "scan": {"scanned": 1, "dormant": []},
         "catalogue_counts": {}}), encoding="utf-8")
    before = store.read_text(encoding="utf-8")
    named = meta_query("store", root=str(root), **WHO)
    assert named["ok"] and named["store"]["state"] == "corrupt"
    assert named["store"]["corrupt_files"] == 1
    tree = str(_tree(tmp_path / "tree"))
    out = meta_query(
        "snapshot", root=str(root), scan_root=tree, **WHO)
    assert not out["ok"] and out["error_kind"] == "unavailable"
    out = meta_query("diff", root=str(root), **WHO)
    assert not out["ok"] and out["error_kind"] == "unavailable"
    # Catalogue reads do not touch the snapshot and still answer.
    entries = meta_query("entries", root=str(root), limit=1, **WHO)
    assert entries["ok"] and entries["total"] == 45
    assert store.read_text(encoding="utf-8") == before
    store.unlink()
    outside = tmp_path / "outside.json"
    outside.write_text("{}", encoding="utf-8")
    store.symlink_to(outside)
    out = meta_query("store", root=str(root), **WHO)
    assert not out["ok"] and out["error_kind"] == "refused"


def test_command_main_legacy_shapes_and_nm_home_seam(
        tmp_path, monkeypatch, capsys):
    root = str(tmp_path)
    plain = meta_query(
        "command", root=root, text="/organs find context", **WHO)
    assert plain["ok"] and plain["action"] == "find"
    assert plain["total"] >= 1
    dispatched = meta_query(
        "dispatch", root=root, text="catalogue", status="dormant",
        **WHO)
    assert dispatched["ok"] and dispatched["total"] == 2
    from nomorals.meta.__main__ import main
    assert main(["status", "--home", root]) == 0
    assert "Meta:" in capsys.readouterr().out
    assert main(["entries", "--home", root, "--limit", "2"]) == 0
    assert "Organ catalogue" in capsys.readouterr().out
    # Legacy department shapes preserved without query flags.
    assert main(["catalogue", "--status", "dormant"]) == 0
    legacy = json.loads(capsys.readouterr().out)
    assert legacy["action"] == "catalogue" and legacy["count"] == 2
    assert main(["doctor"]) == 0
    legacy = json.loads(capsys.readouterr().out)
    assert legacy["qa"]["ok"] and legacy["health"]["status"] == "ok"
    monkeypatch.setenv("NM_HOME", "   ")
    from nomorals.core.paths import nm_home
    assert nm_home().name == ".nomorals"


def test_endpoint_and_brain_chat_delegation(tmp_path, monkeypatch):
    from nomorals.api.devon_endpoints import (
        ROUTES, ROUTE_DOCS, DevonEndpoints, HttpError)
    assert ("GET", "/v1/devon/meta", "devon_meta") in ROUTES
    assert "GET /v1/devon/meta" in ROUTE_DOCS
    assert "POST /v1/devon/meta" in ROUTE_DOCS
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    service = object.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = service.h_devon_meta(
        req("GET", query={"action": "status"}))
    assert status == 200
    payload = json.loads(raw)
    assert payload["stats"]["catalogue_entries"] == 45
    assert "reply" not in payload and "items" not in payload
    with pytest.raises(HttpError) as exc:
        service.h_devon_meta(req("GET", query={"action": "scan"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_meta(
            req("GET", query={"action": "status",
                              "keyword": "leak"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_meta(req("POST", body={"action": "entries"}))
    assert exc.value.status == 400  # unscoped
    status, _ct, raw = service.h_devon_meta(req(
        "POST", body={"action": "entries", "status": "dormant",
                      **WHO}))
    payload = json.loads(raw)
    assert status == 200 and payload["total"] == 2
    assert "tenant-secret" not in raw.decode()
    assert str(tmp_path) not in raw.decode()
    # Existing /organs chat surface + brain tool delegate here.
    from nomorals.tools.core_surfaces import organs_data
    listed = organs_data("list")
    assert listed["ok"] and listed["total"] == 45
    assert listed["counts"]["wired"] == 41
    assert len(listed["entries"]) == 4  # non-wired first
    verified = organs_data("verify")
    assert verified["ok"] and verified["verified"] == 45
    from nomorals.tools.meta_department import register
    captured = {}

    class _Registry:
        def register(self, name, **kwargs):
            def deco(fn):
                captured[name] = fn
                return fn
            return deco

    register(_Registry())
    tool = captured["meta_department"]
    assert tool("health")["ok"]
    refused = tool("scan")
    assert not refused["ok"] and refused["error_kind"] == "refused"
    scoped = tool("entries", status="dormant", **WHO)
    assert scoped["ok"] and scoped["total"] == 2
