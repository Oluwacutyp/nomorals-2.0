import json
import os
from types import SimpleNamespace

import pytest

from nomorals.compat.query import (compat_is_write, compat_query,
                                   format_compat_query)


def test_status_and_catalog_absent_create_nothing(tmp_path):
    root = str(tmp_path / "home")
    out = compat_query("status", root=root)
    assert out["ok"] and out["stats"]["features_total"] >= 40
    assert out["stats"]["snapshot_history"] == 0
    assert out["provenance"] == "compat organ"
    feats = compat_query("features", root=root, limit=2)
    assert feats["total"] >= 40 and len(feats["items"]) == 2
    assert feats["has_more"] is True
    assert "Compat features" in format_compat_query(feats)
    present = compat_query("features", root=root, present_only=True,
                           limit=100)
    assert all(i["available"] for i in present["items"])
    missing = compat_query("features", root=root, missing_only=True,
                           limit=100)
    assert all(not i["available"] and i["fallback"]
               for i in missing["items"])
    bins = compat_query("binaries", root=root, limit=3)
    assert bins["total"] >= 20 and "path" not in str(bins["items"])
    specs = compat_query("specialists", root=root, limit=2)
    assert specs["total"] >= 9
    assert compat_is_write("capture") and compat_is_write("command")
    assert not compat_is_write("features")
    assert not os.path.exists(tmp_path / "home")


def test_feature_binary_plan_environment_reads_create_nothing(tmp_path):
    root = str(tmp_path / "home")
    feat = compat_query("feature", root=root, name="json")
    assert feat["ok"] and feat["feature"]["available"] is True
    unknown = compat_query("feature", root=root,
                           name="nomorals_no_such_module_xyz")
    assert unknown["ok"] and unknown["feature"]["known"] is False
    assert unknown["feature"]["available"] is False
    binary = compat_query("binary", root=root, name="python3")
    if not binary["binary"]["present"]:
        binary = compat_query("binary", root=root, name="python")
    assert binary["binary"]["present"] is True
    plan = compat_query("plan", root=root, limit=2)
    assert plan["ok"] and plan["gap_count"] >= len(plan["items"])
    assert all(g["fallback"] or g["blocking"] for g in plan["items"])
    ready = compat_query("readiness", root=root)
    assert ready["readiness"]["verdict"] in (
        "complete", "degraded-complete", "incomplete")
    env = compat_query("environment", root=root,
                       extra_env=["NM_HOME"])
    assert env["ok"] and all(isinstance(v, bool)
                             for v in env["environment"]["env"].values())
    report = compat_query("report", root=root)
    assert report["report"]["summary"]["features_total"] >= 40
    assert str(tmp_path) not in report["reply"]
    cmd = compat_query("command", root=root, text="is json available")
    assert cmd["ok"] and cmd["action"] == "feature"
    cmd = compat_query("command", root=root, text="what's missing")
    assert cmd["ok"] and cmd["action"] == "plan"
    bad = compat_query("command", root=root, text="frobnicate secret")
    assert bad["error_kind"] == "bad_input"
    assert "secret" not in str(bad)
    assert not os.path.exists(tmp_path / "home")


def test_capture_history_diff_prune_round_trip(tmp_path):
    root = str(tmp_path)
    assert compat_query("history", root=root)["total"] == 0
    assert compat_query("diff", root=root)["error_kind"] == "not_found"
    first = compat_query("capture", root=root, label="first")
    assert first["ok"] and first["history"] == 1
    assert first["diff"] is None
    second = compat_query("capture", root=root, label="second")
    assert second["history"] == 2 and second["diff"]["ok"] is True
    assert second["diff"]["lost"] == []
    history = compat_query("history", root=root)
    assert history["total"] == 2
    assert [i["label"] for i in history["items"]] == ["first", "second"]
    diff = compat_query("diff", root=root)
    assert diff["ok"] and diff["diff"]["unchanged"] >= 60
    assert compat_query("diff", root=root, old_index=9)[
        "error_kind"] == "not_found"
    pruned = compat_query("prune", root=root, keep=1)
    assert pruned["before"] == 2 and pruned["after"] == 1
    assert compat_query("status", root=root)["stats"][
        "snapshot_history"] == 1


def test_register_load_refresh_and_unregister(tmp_path):
    root = str(tmp_path / "home")
    reg = compat_query("register_feature", root=root,
                       name="wave249_probe_json", module="json",
                       purpose="probe", install="pip install json",
                       fallback="stdlib json")
    assert reg["ok"]
    try:
        assert compat_query("feature", root=root,
                            name="wave249_probe_json")[
            "feature"]["available"] is True
        loaded = compat_query("load", root=root,
                              name="wave249_probe_json")
        assert loaded["ok"] and loaded["status"] == "loaded"
    finally:
        out = compat_query("unregister_feature", root=root,
                           name="wave249_probe_json")
        assert out["ok"] and out["removed"] is True
    assert compat_query("unregister_feature", root=root,
                        name="wave249_probe_json")[
        "error_kind"] == "not_found"
    assert compat_query("load", root=root,
                        name="nomorals_no_such_module_xyz")[
        "error_kind"] == "not_found"
    reg = compat_query("register_binary", root=root,
                       name="wave249-probe-sh", purpose="probe")
    assert reg["ok"]
    assert compat_query("unregister_binary", root=root,
                        name="wave249-probe-sh")["removed"] is True
    assert compat_query("refresh", root=root)["refreshed"] is True
    assert not os.path.exists(tmp_path / "home")


def test_garbage_types_refused_before_store(tmp_path):
    root = str(tmp_path / "home")
    cases = (
        {"action": "features", "present_only": "false"},
        {"action": "features", "limit": "false"},
        {"action": "features", "limit": True},
        {"action": "features", "workers": 1.5},
        {"action": "environment", "extra_env": "NM_HOME"},
        {"action": "environment", "extra_env": ["NM-HOME"]},
        {"action": "feature", "name": 123},
        {"action": "feature", "name": "../secret"},
        {"action": "feature"},
        {"action": "capture", "keep": "false"},
        {"action": "capture", "label": 42},
        {"action": "register_feature", "name": "x", "module": "a/b"},
        {"action": "register_feature", "name": "x",
         "min_version": "false"},
        {"action": "register_binary", "name": "/bin/sh"},
        {"action": "diff", "old_index": "0"},
        {"action": "status", "bogus": 1},
        {"action": "nope"},
        {"action": 123},
    )
    for kw in cases:
        out = compat_query(root=root, **kw)
        assert not out["ok"] and out["error_kind"] == "bad_input", kw
        assert "secret" not in str(out)
    assert not os.path.exists(tmp_path / "home")
    assert compat_query("status", root="   ")[
        "error_kind"] == "bad_input"


def test_corrupt_and_symlink_store_and_sibling_strictness(tmp_path):
    store_dir = tmp_path / "compat"
    store_dir.mkdir()
    store = store_dir / "snapshots.json"
    store.write_text("{corrupt", encoding="utf-8")
    for action in ("status", "history", "capture", "prune"):
        out = compat_query(action, root=str(tmp_path))
        assert out["error_kind"] == "unavailable", action
        assert "quarantined by name" in out["error"]
    # The damaged store is left exactly as found, never emptied.
    assert store.read_text(encoding="utf-8") == "{corrupt"
    # Catalog reads do not depend on the snapshot store.
    assert compat_query("features", root=str(tmp_path),
                        limit=1)["ok"]
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real)
    assert compat_query("status", root=str(link))[
        "error_kind"] == "refused"
    # Sibling strictness in the touched organ.
    from nomorals import compat
    from nomorals.compat import department, environment, snapshot

    with pytest.raises(TypeError):
        compat.available(123)
    with pytest.raises(ValueError):
        compat.which("../secret")
    with pytest.raises(TypeError):
        compat.register_binary(123, "probe")
    with pytest.raises(TypeError):
        compat.register_feature("not-a-feature")
    with pytest.raises(ValueError):
        compat.binary_version("python3", timeout="false")
    with pytest.raises(TypeError):
        compat.native_section({"built": "false"})
    with pytest.raises(TypeError):
        department.resolve_workers(True)
    with pytest.raises(TypeError):
        department.parallel_map(lambda n: n, "bare-string")
    with pytest.raises(TypeError):
        department.probe_all(versions="false")
    with pytest.raises(TypeError):
        environment.remediation_plan(
            {"features": [{"name": "x", "available": "false"}]})
    with pytest.raises(TypeError):
        environment.environment_report(extra_env="NM_HOME",
                                       record=False)
    with pytest.raises(ValueError):
        snapshot.store_path("   ")
    with pytest.raises(TypeError):
        snapshot.capture_snapshot(
            tmp_path / "s.json", census={"features": "bare"},
            record=False)
    with pytest.raises(TypeError):
        snapshot.diff_snapshots(
            {"rows": {"feature:x": {"name": "x", "kind": "feature",
                                    "present": "false"}}}, None)
    assert not (tmp_path / "s.json").exists()


def test_health_metrics_learning_qa_shapes(tmp_path):
    root = str(tmp_path / "home")
    health = compat_query("health", root=root)
    assert health["ok"] and health["health"]["status"] == "ok"
    assert str(tmp_path) not in str(health)
    metrics = compat_query("metrics", root=root)
    assert metrics["ok"] and "actions" in metrics["metrics"]
    learning = compat_query("learning", root=root)
    assert learning["ok"] and "shared" in learning["learning"]
    qa = compat_query("qa", root=root)
    assert qa["ok"] and qa["qa"]["ok"] is True
    assert not os.path.exists(tmp_path / "home")


def test_endpoint_post_only_cli_and_brain_shapes(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    monkeypatch.delenv("NM_COMPAT_SNAPSHOT", raising=False)
    from nomorals.api.devon_endpoints import (ROUTES, ROUTE_DOCS,
                                              DevonEndpoints, HttpError)
    assert ("GET", "/v1/devon/compat", "devon_compat") in ROUTES
    assert "GET /v1/devon/compat" in ROUTE_DOCS
    assert "POST /v1/devon/compat" in ROUTE_DOCS
    svc = object.__new__(DevonEndpoints)

    def req(method, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=method),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = svc.h_devon_compat(
        req("GET", {"action": "features", "limit": "2"}))
    payload = json.loads(raw)
    assert status == 200 and payload["total"] >= 40
    assert "reply" not in payload and "items" not in payload
    assert str(tmp_path) not in raw.decode()
    assert not os.path.exists(tmp_path / "compat")
    with pytest.raises(HttpError) as exc:
        svc.h_devon_compat(req("GET", {"action": "capture"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError):
        svc.h_devon_compat(req("GET", {"action": "feature",
                                       "name": "numpy"}))
    with pytest.raises(HttpError):
        svc.h_devon_compat(req("POST", body={
            "action": "features", "present_only": "false"}))
    status, _ct, raw = svc.h_devon_compat(req("POST", body={
        "action": "capture", "label": "endpoint"}))
    assert status == 200 and json.loads(raw)["history"] == 1
    assert str(tmp_path) not in raw.decode()
    from nomorals.compat.__main__ import main
    assert main(["status", "--root", str(tmp_path)]) == 0
    assert main(["features", "--root", str(tmp_path),
                 "--limit", "2"]) == 0
    assert main(["history", "--root", str(tmp_path), "--json"]) == 0
    assert main(["health"]) == 0  # legacy no-flag shape preserved
    # Brain tool: legacy shapes preserved, query actions delegated.
    from nomorals.tools.compat import register

    class _Registry:
        def register(self, *_a, **_k):
            return lambda fn: fn

    tool = register(_Registry())
    assert set(tool("health")) == {"ok", "health"}
    assert set(tool("metrics")) == {"ok", "metrics"}
    assert set(tool("learning")) == {"ok", "learning"}
    assert tool("qa")["ok"] is True
    assert tool("status")["ok"] is True
    unknown = tool("frobnicate-secret")
    assert unknown["ok"] is False and "secret" not in str(unknown)
