"""Wave-14 builders_proxy: traffic wired into routed handler/QA."""

from __future__ import annotations

import http.client
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from nomorals.builders_proxy import department as dept
from nomorals.builders_proxy.traffic import (
    AccessJournal,
    Backend,
    BackendPool,
    TrafficPolicy,
)


class _Backend(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        body = json.dumps(
            {"backend": self.server.server_port}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):  # noqa: N802
        pass


def _serve(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def _get(port, path):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request("GET", path)
    resp = conn.getresponse()
    body = resp.read()
    conn.close()
    return resp.status, body


def test_pool_policy_journal_in_routed_handler(tmp_path):
    backend_a = _serve(_Backend)
    backend_b = _serve(_Backend)
    pool = BackendPool(
        [Backend("127.0.0.1", backend_a.server_port),
         Backend("127.0.0.1", backend_b.server_port)])
    journal = AccessJournal(tmp_path / "access.jsonl")
    table = dept.RouteTable([
        dept.Route("/app", "127.0.0.1", backend_a.server_port),
        dept.Route("/blocked", "127.0.0.1", backend_a.server_port),
    ])
    handler = dept.make_routed_handler(
        table, pools={"/app": pool},
        policies={"/blocked": TrafficPolicy(
            deny_ips=("127.0.0.0/8",))},
        journal=journal)
    proxy = _serve(handler)
    try:
        seen = set()
        for _ in range(4):
            status, body = _get(proxy.server_port, "/app/x")
            assert status == 200
            seen.add(json.loads(body)["backend"])
        assert seen == {backend_a.server_port,
                        backend_b.server_port}  # load balanced
        status, _ = _get(proxy.server_port, "/blocked/x")
        assert status == 403  # owner policy verdict honoured
        status, _ = _get(proxy.server_port, "/missing")
        assert status == 404
    finally:
        for server in (proxy, backend_a, backend_b):
            server.shutdown()
            server.server_close()
    agg = journal.aggregate()
    assert agg["total"] == 6
    assert agg["status_classes"] == {"2xx": 4, "4xx": 2}
    assert pool.stats()["active_connections"] == 0


def test_specialists_health_and_qa_cover_traffic():
    for name in ("balancing", "policy", "journal"):
        assert name in dept.SPECIALISTS
        assert dept.SPECIALISTS[name]["module"].startswith(
            "nomorals.builders_proxy.traffic.")
    health = dept.builders_proxy_health()
    assert health["traffic"]["specialists"] == [
        "balancing", "policy", "journal"]
    qa = dept.qa_self_check()
    assert qa["ok"], qa
    names = {c["check"] for c in qa["checks"]}
    assert {"traffic-weighted-canary", "traffic-policy-ip-denied",
            "traffic-journal-aggregate"} <= names
