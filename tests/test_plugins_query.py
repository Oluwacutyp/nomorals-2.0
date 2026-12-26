"""Wave 284: plugins parity query."""
import json
import os
from types import SimpleNamespace

import pytest

from nomorals.plugins.query import format_plugins_query
from nomorals.plugins.query import plugins_is_write, plugins_query

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}
MANIFEST = {"name": "demo-plugin", "version": "1.2.0",
            "entry_points": {"main": "demo_plugin:run"},
            "permissions": ["storage.kv"],
            "dependencies": ["base-lib>=1.0"]}
BASE = {"name": "base-lib", "version": "1.1.0",
        "entry_points": {"main": "base_lib:run"}}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    yield


def test_status_and_catalog_absent_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    out = plugins_query("status", home=home)
    assert out["ok"] and out["stats"]["store_state"] == "missing"
    assert out["stats"]["specialists"] >= 5
    actions = plugins_query("actions", home=home, limit=2)
    assert actions["total"] == 24 and len(actions["items"]) == 2
    assert "Plugins actions" in format_plugins_query(actions)
    specialists = plugins_query("specialists", home=home, limit=2)
    assert specialists["total"] >= 5 and specialists["has_more"]
    caps = plugins_query("capabilities", home=home, limit=2)
    assert caps["total"] >= 5
    assert "Plugins:" in format_plugins_query(out)
    assert not os.path.exists(tmp_path / "home")
    assert plugins_is_write("outcome_record")
    assert plugins_is_write("proof")
    assert not plugins_is_write("manifest_validate")
    assert not plugins_is_write(123)


def test_missing_ledger_reads_empty_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    unscoped = plugins_query("health", home=home)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    store = plugins_query("store", home=home, **WHO)
    assert store["store"]["state"] == "missing"
    metrics = plugins_query("metrics", home=home, **WHO)
    assert metrics["ok"] and "metrics" in metrics
    assert not os.path.exists(tmp_path / "home")


def test_manifest_validate_and_render_card(tmp_path):
    home = str(tmp_path / "home")
    out = plugins_query("manifest_validate", home=home,
                        manifest=MANIFEST, **WHO)
    assert out["ok"] and out["manifest"]["name"] == "demo-plugin"
    assert out["manifest"]["permissions"] == ["storage.kv"]
    assert "not installed" in out["reply"]
    bad = plugins_query("manifest_validate", home=home,
                        manifest={**MANIFEST,
                                  "name": "Bad Name Secret"},
                        **WHO)
    assert not bad["ok"] and bad["error_kind"] == "bad_input"
    assert "Bad Name Secret" not in json.dumps(bad)
    card = plugins_query("render_card", home=home,
                         manifest=MANIFEST, theme="plain", **WHO)
    assert card["ok"] and "demo-plugin" in card["card"]
    bad_theme = plugins_query("render_card", home=home,
                              manifest=MANIFEST,
                              theme="nope-secret", **WHO)
    assert not bad_theme["ok"]
    assert "nope-secret" not in json.dumps(bad_theme)
    dumped = json.dumps(out)
    assert "tenant-secret" not in dumped
    assert "alice-secret" not in dumped
    assert str(tmp_path / "home") not in dumped
    assert not os.path.exists(tmp_path / "home")


def test_version_check_garbage_named_never_padded(tmp_path):
    home = str(tmp_path / "home")
    ok = plugins_query("version_check", home=home,
                       version="1.2.0", spec=">=1.0, <2.0", **WHO)
    assert ok["ok"] and ok["satisfied"] is True
    no = plugins_query("version_check", home=home,
                       version="2.0.0", spec="<2.0", **WHO)
    assert no["ok"] and no["satisfied"] is False
    for garbage in ("false", "garbage", "1.2.0.0", ""):
        out = plugins_query("version_check", home=home,
                            version=garbage, spec="", **WHO)
        assert not out["ok"], garbage
        assert out["error_kind"] == "bad_input"
    bad_spec = plugins_query("version_check", home=home,
                             version="1.2.0",
                             spec="=>secret", **WHO)
    assert not bad_spec["ok"]
    assert "secret" not in json.dumps(bad_spec)
    # Sibling strictness in the organ itself.
    from nomorals.plugins.manifest import (ManifestError,
                                           satisfies_version)
    with pytest.raises(ManifestError):
        satisfies_version("garbage", "")
    with pytest.raises(ManifestError):
        satisfies_version("false", ">=1.0")
    assert satisfies_version("1.2", ">=1.0")


def test_dependency_order_cycle_and_missing(tmp_path):
    home = str(tmp_path / "home")
    out = plugins_query("dependency_order", home=home,
                        manifests=[MANIFEST, BASE], **WHO)
    assert out["ok"] and out["report"]["ok"]
    assert [i["plugin"] for i in out["items"]] == [
        "base-lib", "demo-plugin"]
    missing = plugins_query("dependency_order", home=home,
                            manifests=[MANIFEST], **WHO)
    assert missing["ok"] and not missing["report"]["ok"]
    assert missing["report"]["missing"]
    cycle_a = {**BASE, "name": "aa-plugin",
               "dependencies": ["bb-plugin"]}
    cycle_b = {**BASE, "name": "bb-plugin",
               "dependencies": ["aa-plugin"]}
    cycle = plugins_query("dependency_order", home=home,
                          manifests=[cycle_a, cycle_b], **WHO)
    assert cycle["ok"] and cycle["report"]["cycle"]
    bad = plugins_query("dependency_order", home=home,
                        manifests=[BASE, {"name": "x"}], **WHO)
    assert not bad["ok"] and "manifests[1]" in bad["error"]


def test_sizing_and_posture_honest(tmp_path):
    home = str(tmp_path / "home")
    sizing = plugins_query("sizing", home=home, **WHO)
    assert sizing["ok"] and sizing["sizing"]["capabilities"]
    posture = plugins_query("posture", home=home, **WHO)
    assert posture["ok"] and "sandbox" in posture["posture"]
    assert "not a security boundary" in posture["posture"]["sandbox"]


def test_outcome_record_and_learning(tmp_path):
    home = str(tmp_path / "home")
    made = plugins_query("outcome_record", home=home,
                         name="manifest_validate", success=False,
                         detail="boom", latency_ms=0, **WHO)
    assert made["ok"] and made["recorded"]
    learning = plugins_query("learning", home=home, **WHO)
    assert learning["ok"] and "learning" in learning
    store = plugins_query("store", home=home, **WHO)
    assert store["store"]["state"] in ("ready", "missing")


def test_department_health_qa_doctor(tmp_path):
    home = str(tmp_path / "home")
    dept = plugins_query("department", home=home, limit=2, **WHO)
    assert dept["ok"] and dept["total"] >= 5
    health = plugins_query("health", home=home, **WHO)
    assert health["ok"] and health["health"]["ok"]
    doctor = plugins_query("doctor", home=home, **WHO)
    assert doctor["ok"] and "doctor" in doctor
    qa = plugins_query("qa", home=home, limit=2, **WHO)
    assert qa["ok"] and qa["total"] >= 1


def test_garbage_named_before_touch(tmp_path):
    home = str(tmp_path / "home")
    cases = [
        ("status", {"limit": 0}), ("status", {"limit": True}),
        ("status", {"bogus": 1}),
        ("outcome_record", {"name": "x", "success": "false"}),
        ("outcome_record", {"name": "x"}),
        ("manifest_validate", {}),
        ("manifest_validate", {"manifest": "demo-plugin"}),
        ("dependency_order", {"manifests": "demo-plugin"}),
        ("dependency_order", {"manifests": [MANIFEST, "x"]}),
        ("dependency_order", {"manifests": []}),
        ("version_check", {"version": 123}),
        ("status", {"workers": -1}),
        ("status", {"home": "   "}),
        ("status", {"home": 123}),
    ]
    for action, fields in cases:
        out = plugins_query(action,
                            **{"home": home, **WHO, **fields})
        assert not out["ok"], (action, fields, out)
        assert out["error_kind"] == "bad_input", (action, fields)
    assert not plugins_query(123, home=home)["ok"]
    assert not plugins_query("nope", home=home)["ok"]
    assert not os.path.exists(tmp_path / "home")
    from nomorals.plugins.department import record_plugins_outcome
    with pytest.raises(ValueError):
        record_plugins_outcome("validate", "false")


def test_corrupt_and_symlink_ledger_refused_never_emptied(tmp_path):
    home = tmp_path / "home"
    journal = home / "department_learning" / "journal.jsonl"
    journal.parent.mkdir(parents=True)
    journal.write_text("not json at all\n", encoding="utf-8")
    store = plugins_query("store", home=str(home), **WHO)
    assert store["store"]["state"] == "corrupt"
    write = plugins_query("outcome_record", home=str(home),
                          name="x", success=True, **WHO)
    assert not write["ok"] and write["error_kind"] == "unavailable"
    assert journal.read_text(encoding="utf-8") == "not json at all\n"
    link_home = tmp_path / "link-home"
    link_home.symlink_to(home, target_is_directory=True)
    refused = plugins_query("store", home=str(link_home), **WHO)
    assert refused["error_kind"] == "refused"


def test_command_main_legacy_tool_and_endpoint(tmp_path, monkeypatch,
                                               capsys):
    home = str(tmp_path / "home")
    plain = plugins_query("command", home=home,
                          text="plugins health", **WHO)
    assert plain["ok"] and plain["action"] == "health"
    plain_version = plugins_query(
        "command", home=home, text="plugins version-check 1.2.0",
        spec=">=1.0", **WHO)
    assert plain_version["ok"] and plain_version["satisfied"]
    dispatched = plugins_query("dispatch", home=home,
                               text="specialists", **WHO)
    assert dispatched["ok"]
    from nomorals.plugins.__main__ import main
    assert main(["status", "--home", home]) == 0
    assert "Plugins:" in capsys.readouterr().out
    assert main(["version-check", "--home", home,
                 "--version", "1.2.0", "--spec", ">=1.0"]) == 0
    assert "satisfies" in capsys.readouterr().out
    assert main(["specialists", "--home", home, "--limit", "2",
                 "--json-out"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] and payload["action"] == "specialists"
    assert main(["stats"]) == 0
    legacy = json.loads(capsys.readouterr().out)
    assert "metrics" in legacy
    # Brain tool parity delegation, legacy shape preserved.
    from nomorals.tools.plugins_department import register

    class _Registry:
        def __init__(self):
            self.fn = None

        def register(self, *a, **k):
            def deco(fn):
                self.fn = fn
                return fn
            return deco

    registry = _Registry()
    register(registry)
    tool_out = registry.fn("version_check", version="1.2.0",
                           spec=">=1.0", home=home)
    assert tool_out["ok"] and tool_out["satisfied"]
    legacy_tool = registry.fn("metrics")
    assert legacy_tool["ok"] and "metrics" in legacy_tool
    monkeypatch.setenv("NM_HOME", "   ")
    from nomorals.core.paths import nm_home
    assert nm_home().name == ".nomorals"
    monkeypatch.setenv("NM_HOME", home)
    from nomorals.api.devon_endpoints import (
        ROUTES, ROUTE_DOCS, DevonEndpoints, HttpError)
    assert ("GET", "/v1/devon/plugins", "devon_plugins") in ROUTES
    assert "GET /v1/devon/plugins" in ROUTE_DOCS
    assert "POST /v1/devon/plugins" in ROUTE_DOCS
    service = object.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = service.h_devon_plugins(
        req("GET", query={"action": "status"}))
    assert status == 200
    payload = json.loads(raw)
    assert payload["stats"]["store_state"] in ("missing", "ready")
    assert "reply" not in payload and "items" not in payload
    with pytest.raises(HttpError) as exc:
        service.h_devon_plugins(
            req("GET", query={"action": "manifest_validate"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_plugins(req("GET", query={
            "action": "status", "contains": "leak"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_plugins(req("POST", body={"action": "health"}))
    assert exc.value.status == 400  # unscoped
    status, _ct, raw = service.h_devon_plugins(req(
        "POST", body={"action": "manifest_validate",
                      "manifest": MANIFEST, **WHO}))
    payload = json.loads(raw)
    assert status == 200
    assert payload["manifest"]["name"] == "demo-plugin"
    assert "tenant-secret" not in raw.decode()
