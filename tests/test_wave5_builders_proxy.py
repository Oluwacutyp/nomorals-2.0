"""Wave-5 builders_proxy department corporation: routing table,
circuit breaker, supervisor, deployment store, parallel lanes,
learning success+failure, health/QA, standalone proof, compat."""

from __future__ import annotations

import http.client
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import nomorals.builders_proxy as bp
from nomorals.builders_proxy import department as dept


# ── import compatibility ─────────────────────────────────────────────

def test_original_surface_preserved():
    for name in ("ReverseProxyHandler", "run", "main",
                 "ensure_self_signed_cert", "verify_tls_cert",
                 "route_request", "build_proxy_command", "deploy_story"):
        assert callable(getattr(bp, name)), name
    cmd = bp.build_proxy_command(backend="127.0.0.1:8002",
                                 listen="0.0.0.0:9000", retries=2,
                                 timeout=5)
    assert cmd[1:3] == ["-m", "nomorals.builders_proxy"]
    assert "--retries" in cmd and "--timeout" in cmd


def test_corporation_surface_reexported():
    for name in ("RouteTable", "CircuitBreaker", "DeploymentStore",
                 "ProxySupervisor", "probe_backend", "parallel_probes",
                 "builders_proxy_health", "builders_proxy_self_proof",
                 "BUILDERS_PROXY_SPECIALISTS"):
        assert hasattr(bp, name), name
    assert set(dept.SPECIALISTS) >= {
        "proxy", "routing", "tls", "deploy", "supervision", "state",
        "pipeline", "metrics", "learning", "qa", "corporation"}


# ── routing department ───────────────────────────────────────────────

def test_route_table_longest_prefix_and_policy():
    table = dept.RouteTable([
        dept.Route("", "127.0.0.1", 8000),
        dept.Route("/api", "127.0.0.1", 8001, domain="api.example.com"),
        dept.Route("/api/v2", "127.0.0.1", 8002, retries=3),
    ])
    assert table.resolve("/api/v2/x").backend_port == 8002
    assert table.resolve("/api/x").domain == "api.example.com"
    assert table.resolve("/elsewhere").backend_port == 8000
    assert table.describe("/api/v2/items?y=1")["target_path"] == \
        "/items?y=1"
    assert table.remove("/api/v2")
    assert table.resolve("/api/v2/x").backend_port == 8001
    assert not table.remove("/nope")
    empty = dept.RouteTable()
    assert empty.resolve("/x") is None
    assert empty.describe("/x") == {"path": "/x", "matched": False,
                                    "status": 404}


class _Backend(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    delay_s = 0.0

    def do_GET(self):  # noqa: N802
        if self.delay_s:
            time.sleep(self.delay_s)
        body = json.dumps({"port": self.server.server_port,
                           "path": self.path}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        pass


def _serve(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def _get(port, path):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("GET", path)
        resp = conn.getresponse()
        return resp.status, resp.read()
    finally:
        conn.close()


@pytest.fixture()
def routed():
    a, b = _serve(_Backend), _serve(_Backend)
    table = dept.RouteTable([
        dept.Route("/a", "127.0.0.1", a.server_port),
        dept.Route("/b", "127.0.0.1", b.server_port),
    ])
    proxy = _serve(dept.make_routed_handler(table))
    yield a, b, proxy
    for server in (proxy, a, b):
        server.shutdown()
        server.server_close()


def test_routed_proxy_dispatch_and_404(routed):
    a, b, proxy = routed
    status, body = _get(proxy.server_port, "/a/hello")
    assert status == 200
    assert json.loads(body) == {"port": a.server_port, "path": "/hello"}
    status, body = _get(proxy.server_port, "/b/world")
    assert json.loads(body)["port"] == b.server_port
    status, _ = _get(proxy.server_port, "/missing")
    assert status == 404


def test_circuit_breaker_opens_and_recovers():
    breaker = dept.CircuitBreaker(failure_threshold=2, cooldown_s=0.05)
    assert breaker.allow() and breaker.state == "closed"
    breaker.record_failure()
    assert breaker.allow()
    breaker.record_failure()
    assert breaker.state == "open" and not breaker.allow()
    assert breaker.trips == 1
    time.sleep(0.06)
    assert breaker.state == "half-open"
    assert breaker.allow() and not breaker.allow()  # single trial
    breaker.record_failure()  # trial fails -> re-open
    assert breaker.state == "open"
    time.sleep(0.06)
    assert breaker.allow()
    breaker.record_success()
    assert breaker.state == "closed" and breaker.allow()
    # Owner override: threshold 0 disables entirely.
    assert dept.CircuitBreaker(failure_threshold=0).allow()


def test_open_circuit_answers_503_fast(routed):
    a, _b, _proxy = routed
    breaker = dept.CircuitBreaker(failure_threshold=1, cooldown_s=60)
    breaker.record_failure()
    table = dept.RouteTable([dept.Route("/a", "127.0.0.1", a.server_port)])
    proxy = _serve(dept.make_routed_handler(
        table, {f"127.0.0.1:{a.server_port}": breaker}))
    try:
        status, _ = _get(proxy.server_port, "/a/x")
        assert status == 503
    finally:
        proxy.shutdown()
        proxy.server_close()


# ── retry recovery (opt-in, idempotent only) ─────────────────────────

def test_idempotent_retry_recovers(monkeypatch):
    attempts = {"n": 0}

    class FlakyConn:
        def __init__(self, *a, **kw):
            pass

        def request(self, *a, **kw):
            attempts["n"] += 1
            if attempts["n"] < 3:
                raise ConnectionRefusedError("warming up")

        def getresponse(self):
            class Resp:
                status, reason = 200, "OK"

                def read(self):
                    return b"ok"

                def getheaders(self):
                    return []
            return Resp()

        def close(self):
            pass

    monkeypatch.setattr(http.client, "HTTPConnection", FlakyConn)
    import email.message
    import io
    h = bp.ReverseProxyHandler.__new__(bp.ReverseProxyHandler)
    h.command, h.path = "GET", "/x"
    h.headers = email.message.Message()
    h.rfile, h.wfile = io.BytesIO(b""), io.BytesIO()
    h.retries, h.retry_backoff_s = 3, 0.001
    sent = {}
    h.send_response = lambda s, r=None: sent.update(status=s)
    h.send_header = lambda k, v: None
    h.end_headers = lambda: None
    h.send_error = lambda s, m=None: sent.update(status=s)
    h._do()
    assert attempts["n"] == 3 and sent["status"] == 200
    assert h.wfile.getvalue() == b"ok"


# ── state department ─────────────────────────────────────────────────

def test_deployment_store_migration_quarantine_roundtrip(tmp_path):
    path = tmp_path / "deployments.json"
    path.write_text(json.dumps([{"name": "legacy",
                                 "listen": "127.0.0.1:9000",
                                 "backend": "127.0.0.1:8000"}]))
    store = dept.DeploymentStore(path)
    assert store.get("legacy") is not None
    assert any("migrat" in r for r in store.recovery)
    assert json.loads(path.read_text())["schema"] == 1
    store.register(dept.Deployment("app", "127.0.0.1:9001",
                                   "127.0.0.1:8001", prefix="/app",
                                   tls=True))
    store.mark("app", "running", restart=True)
    again = dept.DeploymentStore(path)
    assert again.get("app").prefix == "/app"
    assert again.get("app").restarts == 1
    assert again.remove("app") and again.get("app") is None
    path.write_text("{corrupt")
    rebuilt = dept.DeploymentStore(path)
    assert rebuilt.list() == [] and rebuilt.recovery
    assert any("corrupt" in p.name for p in tmp_path.iterdir())
    assert rebuilt.stats()["schema"] == 1


# ── supervision department (mock builder process) ────────────────────

class _MockProcess:
    def __init__(self):
        self.pid = 1234
        self.alive = True
        self.terminated = False

    def poll(self):
        return None if self.alive else 1

    def terminate(self):
        self.terminated = True
        self.alive = False

    def kill(self):
        self.alive = False

    def wait(self, timeout=None):
        self.alive = False
        return 0


def test_supervisor_lifecycle_and_watchdog(tmp_path):
    store = dept.DeploymentStore(tmp_path / "d.json")
    dep = dept.Deployment("app", "127.0.0.1:19090", "127.0.0.1:18080",
                          prefix="/app", retries=2)
    store.register(dep)
    procs = []

    def popen(cmd, **kw):
        assert cmd[1:3] == ["-m", "nomorals.builders_proxy"]
        proc = _MockProcess()
        procs.append(proc)
        return proc

    sup = dept.ProxySupervisor(dep, popen=popen, store=store,
                               backoff_s=0.001)
    assert sup.start()["alive"] and len(procs) == 1
    assert sup.start()["alive"] and len(procs) == 1  # idempotent
    procs[0].alive = False
    assert sup.ensure_running()["alive"]
    assert sup.restarts == 1 and len(procs) == 2
    assert store.get("app").restarts == 1
    sup.stop()
    assert procs[1].terminated
    assert store.get("app").last_status == "stopped"


def test_supervisor_start_failure_recorded():
    dep = dept.Deployment("bad", "127.0.0.1:1", "127.0.0.1:2")

    def popen(cmd, **kw):
        raise OSError("cannot spawn")

    sup = dept.ProxySupervisor(dep, popen=popen)
    status = sup.start()
    assert not status["alive"] and "cannot spawn" in status["last_error"]
    assert dept.metrics()["actions"]["proxy_supervisor_start"]["failure"] >= 1


# ── lanes / probes / speed ───────────────────────────────────────────

def test_lanes_ordered_isolated_unlimited(monkeypatch):
    assert dept.parallel_map(lambda n: n * n, range(40), workers=8) == \
        [n * n for n in range(40)]
    out = dept.parallel_map(lambda n: 1 // n, [1, 0, 2], workers=3,
                            capture_errors=True)
    assert out[0] == 1 and out[1]["ok"] is False and out[2] == 0
    assert dept.resolve_workers(0, items=500) >= 500
    monkeypatch.setenv("NM_BUILDERS_PROXY_WORKERS", "0")
    assert dept.resolve_workers(items=64) >= 64
    monkeypatch.setenv("NM_BUILDERS_PROXY_WORKERS", "3")
    assert dept.resolve_workers(items=64) == 3


def test_parallel_probes_run_concurrently():
    # Concurrency is proven at the server (max in-flight), not
    # by a wall-clock ratio: under shard contention a ratio
    # flakes even when the lanes are truly parallel (wave-20:
    # parallel 1.15s vs serial 1.02s on a throttled cell).
    class Slow(_Backend):
        delay_s = 0.1
        lock = threading.Lock()
        in_flight = 0
        max_in_flight = 0

        def do_GET(self):  # noqa: N802
            with Slow.lock:
                Slow.in_flight += 1
                Slow.max_in_flight = max(Slow.max_in_flight,
                                         Slow.in_flight)
            try:
                super().do_GET()
            finally:
                with Slow.lock:
                    Slow.in_flight -= 1

    backend = _serve(Slow)
    try:
        targets = [("127.0.0.1", backend.server_port)] * 12
        serial = [dept.probe_backend(h, p) for h, p in targets]
        assert Slow.max_in_flight == 1
        Slow.max_in_flight = 0
        parallel = dept.parallel_probes(targets, workers=8)
        assert all(r["ok"] for r in serial + parallel)
        # 8 lanes against a 100ms backend: several probes must
        # overlap in flight (a serialized lane pool shows 1).
        assert Slow.max_in_flight >= 4, Slow.max_in_flight
    finally:
        backend.shutdown()
        backend.server_close()


def test_probe_dead_backend_is_fact_not_raise():
    dead = _serve(_Backend)
    port = dead.server_port
    dead.shutdown()
    dead.server_close()
    result = dept.probe_backend("127.0.0.1", port, timeout_s=1.0)
    assert result["ok"] is False and result["error"]


# ── TLS watch ────────────────────────────────────────────────────────

def test_tls_status_and_parallel_verify(tmp_path):
    certs = []
    for i in range(3):
        cert, key = str(tmp_path / f"c{i}.crt"), str(tmp_path / f"c{i}.key")
        bp.ensure_self_signed_cert(cert, key, common_name=f"p{i}.test")
        certs.append(cert)
    verdicts = dept.parallel_tls_verify(certs, workers=3)
    assert all(v["ok"] and not v["renewal_needed"] for v in verdicts)
    missing = dept.tls_status(str(tmp_path / "nope.crt"))
    assert not missing["ok"] and missing["renewal_needed"]


# ── learning / health / QA / proof ───────────────────────────────────

def test_learning_records_success_and_failure():
    before = dept.metrics()["actions"].get("wave5_probe", {})
    dept.record_outcome("wave5_probe", True, detail="ok",
                        force_shared=True)
    dept.record_outcome("wave5_probe", False, detail="errored: boom",
                        force_shared=True)
    after = dept.metrics()["actions"]["wave5_probe"]
    assert after["success"] == before.get("success", 0) + 1
    assert after["failure"] == before.get("failure", 0) + 1
    assert "boom" in after["last_error"]
    stats = dept.learning_stats()
    assert stats["department"] == "builders_proxy"
    assert "shared" in stats and "evolution_targets" in stats


def test_health_and_qa():
    health = dept.builders_proxy_health()
    assert health["status"] == "ok"
    assert health["lanes"]["owner_override_env"] == \
        "NM_BUILDERS_PROXY_WORKERS"
    qa = dept.qa_self_check()
    assert qa["ok"], qa["checks"]


def test_register_tool_surface():
    registered = {}

    class FakeRegistry:
        def register(self, name, **kw):
            def deco(fn):
                registered[name] = fn
                return fn
            return deco

    dept.register(FakeRegistry())
    assert set(registered) == {"builders_proxy_health",
                               "builders_proxy_route",
                               "builders_proxy_traffic",
                               "builders_proxy_probe"}
    assert registered["builders_proxy_route"](
        path="/app/x", prefix="/app")["target_path"] == "/x"


def test_standalone_proof_and_cli(capsys):
    proof = dept.self_proof(probes=12)
    assert proof["ok"] and proof["qa"]["ok"]
    assert proof["speed"]["parallel_probe_s"] < \
        proof["speed"]["serial_probe_s"]
    assert proof["speed"]["speedup"] > 1
    assert dept.main(["demo"]) == 0
    assert "standalone proof: ok" in capsys.readouterr().out
    assert dept.main(["health"]) == 0
    assert dept.main(["doctor"]) == 0


def test_main_module_dispatch(capsys):
    from nomorals.builders_proxy.__main__ import _main

    assert _main(["health"]) == 0
    assert '"department": "builders_proxy"' in capsys.readouterr().out
