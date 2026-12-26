"""Wave 286: builders_proxy parity query."""
import json
import os
from types import SimpleNamespace

import pytest

from nomorals.builders_proxy.query import (
    builders_proxy_is_write, builders_proxy_query,
    format_builders_proxy_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}
ROUTES = [{"prefix": "/app", "backend_host": "127.0.0.1",
           "backend_port": 8000, "retries": 0},
          {"prefix": "/app/api", "backend_host": "127.0.0.1",
           "backend_port": 8001, "domain": "api.example.com"}]
DEPLOYMENT = {"name": "demo-app", "listen": "0.0.0.0:9000",
              "backend": "127.0.0.1:8000", "prefix": "/app",
              "tls": False, "cert": "/secret/cert.pem",
              "key": "/secret/key.pem", "retries": 0,
              "timeout": 0}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    yield


def test_status_and_catalog_absent_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    out = builders_proxy_query("status", home=home)
    assert out["ok"] and out["stats"]["store_state"] == "missing"
    assert out["stats"]["specialists"] >= 5
    actions = builders_proxy_query("actions", home=home, limit=2)
    assert actions["total"] == 24 and len(actions["items"]) == 2
    assert "Builders proxy actions" in format_builders_proxy_query(
        actions)
    specialists = builders_proxy_query("specialists", home=home,
                                       limit=2)
    assert specialists["total"] >= 5 and specialists["has_more"]
    caps = builders_proxy_query("capabilities", home=home, limit=2)
    assert caps["total"] >= 5
    assert "Builders proxy:" in format_builders_proxy_query(out)
    assert not os.path.exists(tmp_path / "home")
    assert builders_proxy_is_write("outcome_record")
    assert builders_proxy_is_write("proof")
    assert not builders_proxy_is_write("route_resolve")
    assert not builders_proxy_is_write(123)


def test_missing_ledger_reads_empty_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    unscoped = builders_proxy_query("health", home=home)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    store = builders_proxy_query("store", home=home, **WHO)
    assert store["store"]["state"] == "missing"
    metrics = builders_proxy_query("metrics", home=home, **WHO)
    assert metrics["ok"] and "metrics" in metrics
    strategies = builders_proxy_query("strategies", home=home,
                                      limit=2, **WHO)
    assert strategies["ok"] and strategies["total"] >= 2
    assert not os.path.exists(tmp_path / "home")


def test_route_resolve_longest_prefix(tmp_path):
    home = str(tmp_path / "home")
    out = builders_proxy_query("route_resolve", home=home,
                               routes=ROUTES, path="/app/api/x",
                               **WHO)
    assert out["ok"] and out["route"]["matched"] is True
    assert out["route"]["backend"] == "127.0.0.1:8001"
    assert out["route"]["target_path"] == "/x"
    assert out["total"] == 2
    miss = builders_proxy_query(
        "route_resolve", home=home,
        routes=[ROUTES[0]], path="/other", **WHO)
    assert miss["ok"] and miss["route"]["matched"] is False
    assert miss["route"]["status"] == 404
    dumped = json.dumps(out)
    assert "tenant-secret" not in dumped
    assert "alice-secret" not in dumped
    assert str(tmp_path / "home") not in dumped
    assert not os.path.exists(tmp_path / "home")


def test_breaker_check_zero_honoured(tmp_path):
    home = str(tmp_path / "home")
    out = builders_proxy_query("breaker_check", home=home,
                               failures=3, threshold=2,
                               cooldown_s=60, **WHO)
    assert out["ok"] and out["breaker"]["state"] == "open"
    assert out["breaker"]["allow"] is False
    assert out["breaker"]["failures"] == 3
    disabled = builders_proxy_query("breaker_check", home=home,
                                    failures=99, threshold=0,
                                    cooldown_s=0, **WHO)
    assert disabled["breaker"]["disabled"] is True
    assert disabled["breaker"]["allow"] is True
    assert disabled["breaker"]["cooldown_s"] == 0
    zero = builders_proxy_query("breaker_check", home=home,
                                failures=0, threshold=2, **WHO)
    assert zero["breaker"]["state"] == "closed"
    assert zero["breaker"]["failures"] == 0


def test_deployment_validate_and_deploy_preview(tmp_path):
    home = str(tmp_path / "home")
    out = builders_proxy_query("deployment_validate", home=home,
                               deployment=DEPLOYMENT, **WHO)
    assert out["ok"] and out["deployment"]["name"] == "demo-app"
    assert out["deployment"]["tls"] is False
    assert out["deployment"]["retries"] == 0
    assert out["deployment"]["cert_present"] is True
    dumped = json.dumps(out)
    assert "/secret/cert.pem" not in dumped
    assert "/secret/key.pem" not in dumped
    bad = builders_proxy_query(
        "deployment_validate", home=home,
        deployment={**DEPLOYMENT, "tls": "false"}, **WHO)
    assert not bad["ok"] and bad["error_kind"] == "bad_input"
    preview = builders_proxy_query(
        "deploy_preview", home=home, backend="127.0.0.1:8000",
        listen="0.0.0.0:9000", prefix="/app", tls=False, **WHO)
    assert preview["ok"]
    assert preview["preview"]["public_url"].endswith("/app")
    assert preview["preview"]["command"][:3] == [
        "python", "-m", "nomorals.builders_proxy"]
    assert "nothing launched" in preview["reply"]
    assert not os.path.exists(tmp_path / "home")


def test_sizing_department_health_qa_doctor(tmp_path):
    home = str(tmp_path / "home")
    sizing = builders_proxy_query("sizing", home=home, workers=0,
                                  **WHO)
    assert sizing["ok"] and sizing["sizing"]["workers"] >= 1
    assert sizing["sizing"]["capability_invariant"] is True
    dept = builders_proxy_query("department", home=home, limit=2,
                                **WHO)
    assert dept["ok"] and dept["total"] >= 5
    health = builders_proxy_query("health", home=home, **WHO)
    assert health["ok"] and health["health"]["status"] == "ok"
    doctor = builders_proxy_query("doctor", home=home, **WHO)
    assert doctor["ok"] and "doctor" in doctor
    qa = builders_proxy_query("qa", home=home, limit=2, **WHO)
    assert qa["ok"] and qa["total"] >= 1


def test_outcome_record_and_learning(tmp_path):
    home = str(tmp_path / "home")
    made = builders_proxy_query("outcome_record", home=home,
                                name="route_resolve",
                                success=False, detail="boom",
                                latency_ms=0, **WHO)
    assert made["ok"] and made["recorded"]
    learning = builders_proxy_query("learning", home=home, **WHO)
    assert learning["ok"] and "learning" in learning
    store = builders_proxy_query("store", home=home, **WHO)
    assert store["store"]["state"] in ("ready", "missing")


def test_garbage_named_before_touch(tmp_path):
    home = str(tmp_path / "home")
    cases = [
        ("status", {"limit": 0}), ("status", {"limit": True}),
        ("status", {"bogus": 1}),
        ("outcome_record", {"name": "x", "success": "false"}),
        ("outcome_record", {"name": "x"}),
        ("route_resolve", {"path": "/app"}),
        ("route_resolve", {"routes": "/app"}),
        ("route_resolve", {"routes": [ROUTES[0], "x"]}),
        ("route_resolve", {"routes": [
            {**ROUTES[0], "backend_port": 0}]}),
        ("route_resolve", {"routes": [
            {**ROUTES[0], "backend_port": True}]}),
        ("route_resolve", {"routes": ROUTES, "path": "app"}),
        ("breaker_check", {"failures": -1}),
        ("breaker_check", {"threshold": "false"}),
        ("breaker_check", {"cooldown_s": -1}),
        ("deployment_validate", {}),
        ("deployment_validate", {"deployment": "demo-app"}),
        ("deploy_preview", {"backend": "127.0.0.1:0",
                            "listen": "0.0.0.0:9000"}),
        ("deploy_preview", {"backend": "127.0.0.1:8000",
                            "listen": "0.0.0.0:9000",
                            "tls": "false"}),
        ("status", {"workers": -1}),
        ("status", {"home": "   "}),
        ("status", {"home": 123}),
    ]
    for action, fields in cases:
        out = builders_proxy_query(action,
                                   **{"home": home, **WHO,
                                      **fields})
        assert not out["ok"], (action, fields, out)
        assert out["error_kind"] == "bad_input", (action, fields)
    assert not builders_proxy_query(123, home=home)["ok"]
    assert not builders_proxy_query("nope", home=home)["ok"]
    assert not os.path.exists(tmp_path / "home")
    # Sibling strictness in the organ itself.
    from nomorals.builders_proxy.department import (
        CircuitBreaker, Deployment, Route, record_outcome)
    with pytest.raises(ValueError):
        record_outcome("resolve", "false")
    with pytest.raises(ValueError):
        Route("/app", "127.0.0.1", 0)
    with pytest.raises(ValueError):
        Route("/app", "127.0.0.1", True)
    with pytest.raises(ValueError):
        CircuitBreaker(failure_threshold="false")
    with pytest.raises(ValueError):
        Deployment.from_dict({**DEPLOYMENT, "tls": "false"})
    assert CircuitBreaker(failure_threshold=0).allow()


def test_corrupt_and_symlink_ledger_refused_never_emptied(tmp_path):
    home = tmp_path / "home"
    journal = home / "department_learning" / "journal.jsonl"
    journal.parent.mkdir(parents=True)
    journal.write_text("not json at all\n", encoding="utf-8")
    store = builders_proxy_query("store", home=str(home), **WHO)
    assert store["store"]["state"] == "corrupt"
    write = builders_proxy_query("outcome_record", home=str(home),
                                 name="x", success=True, **WHO)
    assert not write["ok"] and write["error_kind"] == "unavailable"
    assert journal.read_text(encoding="utf-8") == "not json at all\n"
    link_home = tmp_path / "link-home"
    link_home.symlink_to(home, target_is_directory=True)
    refused = builders_proxy_query("store", home=str(link_home),
                                   **WHO)
    assert refused["error_kind"] == "refused"


def test_command_main_legacy_tool_and_endpoint(tmp_path,
                                               monkeypatch,
                                               capsys):
    home = str(tmp_path / "home")
    plain = builders_proxy_query("command", home=home,
                                 text="builders_proxy health",
                                 **WHO)
    assert plain["ok"] and plain["action"] == "health"
    dispatched = builders_proxy_query("dispatch", home=home,
                                      text="specialists", **WHO)
    assert dispatched["ok"]
    from nomorals.builders_proxy.__main__ import _main
    assert _main(["status", "--home", home]) == 0
    assert "Builders proxy:" in capsys.readouterr().out
    assert _main(["breaker-check", "--home", home,
                  "--failures", "3", "--threshold", "2"]) == 0
    assert "open" in capsys.readouterr().out
    assert _main(["specialists", "--home", home, "--limit", "2",
                  "--json-out"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] and payload["action"] == "specialists"
    assert _main(["health"]) == 0
    legacy = json.loads(capsys.readouterr().out)
    assert legacy["department"] == "builders_proxy"
    # Brain tool parity delegation, legacy shapes preserved.
    from nomorals.tools.builders_proxy import register

    class _Registry:
        def __init__(self):
            self.fns = {}
            self.context = None

        def register(self, name, **kwargs):
            def deco(fn):
                self.fns[name] = fn
                return fn
            return deco

    registry = _Registry()
    register(registry)
    tool = registry.fns["builders_proxy_department"]
    tool_out = tool("breaker_check", failures=3, threshold=2,
                    home=home)
    assert tool_out["ok"] and tool_out["breaker"]["state"] == "open"
    legacy_tool = tool("metrics")
    assert legacy_tool["ok"] and "metrics" in legacy_tool
    assert "builders_proxy_traffic" in registry.fns
    monkeypatch.setenv("NM_HOME", "   ")
    from nomorals.core.paths import nm_home
    assert nm_home().name == ".nomorals"
    monkeypatch.setenv("NM_HOME", home)
    from nomorals.api.devon_endpoints import (
        ROUTE_DOCS, DevonEndpoints, HttpError)
    from nomorals.api.devon_endpoints import ROUTES as EP_ROUTES
    assert ("GET", "/v1/devon/builders-proxy",
            "devon_builders_proxy") in EP_ROUTES
    assert "GET /v1/devon/builders-proxy" in ROUTE_DOCS
    assert "POST /v1/devon/builders-proxy" in ROUTE_DOCS
    service = object.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = service.h_devon_builders_proxy(
        req("GET", query={"action": "status"}))
    assert status == 200
    payload = json.loads(raw)
    assert payload["stats"]["store_state"] in ("missing", "ready")
    assert "reply" not in payload and "items" not in payload
    with pytest.raises(HttpError) as exc:
        service.h_devon_builders_proxy(
            req("GET", query={"action": "route_resolve"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_builders_proxy(req("GET", query={
            "action": "status", "contains": "leak"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_builders_proxy(req("POST", body={
            "action": "health"}))
    assert exc.value.status == 400  # unscoped
    status, _ct, raw = service.h_devon_builders_proxy(req(
        "POST", body={"action": "route_resolve", "routes": ROUTES,
                      "path": "/app/api/x", **WHO}))
    payload = json.loads(raw)
    assert status == 200
    assert payload["route"]["backend"] == "127.0.0.1:8001"
    assert "tenant-secret" not in raw.decode()
