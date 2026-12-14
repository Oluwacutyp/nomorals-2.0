"""MCP stateless-era tests (protocol 2026-07-28, feat/mcp-stateless).

Covers: server/discover without initialize, modern _meta validation
(-32602 missing/incomplete, -32022 unknown version), resultType +
serverInfo stamping, ttlMs/cacheScope on list/read results, removed
methods in the modern era (-32601), resource-not-found code by era
(-32602 modern / -32002 legacy), MRTR elicitation round-trip
(input_required -> accept -> runs; decline -> refused; tampered
state -> re-ask; no elicitation capability -> -32021),
subscriptions/listen (ack, filter discipline, graceful teardown),
HTTP header validation (-32020), GET/DELETE 405 without a session,
legacy session flow still working, and the Dec-11 fetch/git fixes
(response caps, per-page deadline, concurrency cap, git option
injection). All offline.
"""
import json
import threading
import time

import pytest

from nomorals.api.mcp_server import (
    MCPServer, MCP_PROTOCOL_VERSION, LEGACY_PROTOCOL_VERSION,
    HEADER_MISMATCH, MISSING_CAPABILITY, UNSUPPORTED_VERSION,
    METHOD_NOT_FOUND, INVALID_PARAMS, RESOURCE_NOT_FOUND,
)
from nomorals.api.server import DEFAULT_PRINCIPAL

MODERN = "2026-07-28"
META_VERSION = "io.modelcontextprotocol/protocolVersion"
META_CAPS = "io.modelcontextprotocol/clientCapabilities"
META_INFO = "io.modelcontextprotocol/clientInfo"


def _meta(**extra):
    m = {META_VERSION: MODERN, META_CAPS: {"elicitation": {"form": {}}}}
    m.update(extra)
    return m


def _req(mid, method, params=None):
    msg = {"jsonrpc": "2.0", "id": mid, "method": method}
    if params is not None:
        msg["params"] = params
    return msg


@pytest.fixture()
def server():
    return MCPServer(memory=None, principal=DEFAULT_PRINCIPAL)


@pytest.fixture()
def mem_server(tmp_path):
    from nomorals.memory.tiers import TwoTierMemory
    mem = TwoTierMemory(db=str(tmp_path / "mcp.db"))
    return MCPServer(memory=mem, principal=DEFAULT_PRINCIPAL), mem


def _call(srv, mid, method, params=None, headers=None):
    return srv.dispatch(_req(mid, method, params), lambda n: None,
                        headers=headers)


def _err(reply):
    err = reply.get("error") or {}
    return err.get("code"), err.get("message"), err.get("data")


# ── discovery ────────────────────────────────────────────────────────

def test_modern_discover_without_initialize(server):
    r = _call(server, 1, "server/discover", {"_meta": _meta()})
    assert "error" not in r
    result = r["result"]
    assert result["resultType"] == "complete"
    assert result["supportedVersions"] == [MODERN]
    assert result["capabilities"]["tools"]["listChanged"] is True
    assert result["capabilities"]["resources"]["listChanged"] is True
    assert result["capabilities"]["prompts"]["listChanged"] is True
    assert result["capabilities"]["completions"] == {}
    assert isinstance(result["instructions"], str) and result["instructions"]
    assert result["cacheScope"] == "public"
    assert isinstance(result["ttlMs"], int)
    info = result["_meta"]["io.modelcontextprotocol/serverInfo"]
    assert info["name"] == "devon"
    assert info["protocolVersion"] == MODERN


def test_modern_discover_needs_meta(server):
    # _meta present but missing clientCapabilities -> -32602.
    r = _call(server, 1, "server/discover",
              {"_meta": {META_VERSION: MODERN}})
    code, _, _ = _err(r)
    assert code == INVALID_PARAMS


def test_modern_unknown_version(server):
    r = _call(server, 1, "tools/list", {"_meta": _meta(
        **{META_VERSION: "1999-01-01"})})
    code, _, data = _err(r)
    assert code == UNSUPPORTED_VERSION
    assert data["supported"] == [MODERN]
    assert data["requested"] == "1999-01-01"


def test_modern_missing_meta_key(server):
    r = _call(server, 1, "tools/list", {"_meta": {META_CAPS: {}}})
    code, _, _ = _err(r)
    assert code == INVALID_PARAMS


def test_modern_bad_log_level(server):
    r = _call(server, 1, "tools/list",
              {"_meta": _meta(**{"io.modelcontextprotocol/logLevel":
                                 "loud"})})
    code, _, _ = _err(r)
    assert code == INVALID_PARAMS


# ── result stamping ──────────────────────────────────────────────────

def test_modern_results_stamped(server):
    r = _call(server, 1, "tools/list", {"_meta": _meta()})
    result = r["result"]
    assert result["resultType"] == "complete"
    assert result["_meta"]["io.modelcontextprotocol/serverInfo"][
        "protocolVersion"] == MODERN
    assert result["cacheScope"] == "private"
    assert isinstance(result["ttlMs"], int)


def test_modern_tools_call_stamped(mem_server):
    srv, _ = mem_server
    r = _call(srv, 1, "tools/call",
              {"name": "memory_query", "arguments": {"query": "x"},
               "_meta": _meta()})
    result = r["result"]
    assert result["resultType"] == "complete"
    assert result["isError"] is False


def test_modern_resources_read_stamped(mem_server):
    srv, _ = mem_server
    r = _call(srv, 1, "resources/read",
              {"uri": "devon://system/status", "_meta": _meta()})
    result = r["result"]
    assert result["resultType"] == "complete"
    assert result["cacheScope"] == "private"
    assert isinstance(result["ttlMs"], int)


# ── removed methods / era routing ────────────────────────────────────

@pytest.mark.parametrize("method", [
    "initialize", "ping", "logging/setLevel",
    "resources/subscribe", "resources/unsubscribe",
])
def test_modern_removed_methods_refused(server, method):
    params = {"_meta": _meta()}
    if method == "initialize":
        params["protocolVersion"] = MODERN
    r = _call(server, 1, method, params)
    code, _, _ = _err(r)
    assert code == METHOD_NOT_FOUND


def test_legacy_initialize_still_negotiates(server):
    r = _call(server, 1, "initialize",
              {"protocolVersion": "2025-11-25",
               "clientInfo": {"name": "t"}})
    assert r["result"]["protocolVersion"] == LEGACY_PROTOCOL_VERSION
    assert r["result"]["serverInfo"]["name"] == "devon"


def test_legacy_ping_still_works(server):
    assert _call(server, 2, "ping")["result"] == {}


def test_legacy_discover_unknown(server):
    # Bare server/discover (no _meta) is a broken modern request:
    # the missing _meta is the error (-32602). In legacy mode with a
    # valid _meta it is an unknown method (-32601).
    r = _call(server, 1, "server/discover")
    code, _, _ = _err(r)
    assert code == INVALID_PARAMS
    legacy = MCPServer(memory=None, principal=DEFAULT_PRINCIPAL,
                       options={"server_legacy_mode": "legacy"})
    r = _call(legacy, 1, "server/discover", {"_meta": _meta()})
    code, _, _ = _err(r)
    assert code == METHOD_NOT_FOUND


def test_legacy_listen_unknown(server):
    r = _call(server, 1, "subscriptions/listen",
              {"notifications": {}})
    code, _, _ = _err(r)
    assert code == INVALID_PARAMS
    legacy = MCPServer(memory=None, principal=DEFAULT_PRINCIPAL,
                       options={"server_legacy_mode": "legacy"})
    r = _call(legacy, 1, "subscriptions/listen",
              {"notifications": {}, "_meta": _meta()})
    code, _, _ = _err(r)
    assert code == METHOD_NOT_FOUND


# ── resource-not-found by era ────────────────────────────────────────

def test_resource_not_found_modern(server):
    r = _call(server, 1, "resources/read",
              {"uri": "devon://nope", "_meta": _meta()})
    code, _, _ = _err(r)
    assert code == INVALID_PARAMS  # -32602, not -32002


def test_resource_not_found_legacy(server):
    r = _call(server, 1, "resources/read", {"uri": "devon://nope"})
    code, _, _ = _err(r)
    assert code == RESOURCE_NOT_FOUND


# ── MRTR elicitation ─────────────────────────────────────────────────

class _FakePolicy:
    def issue_confirmation(self, capability, args_digest=None):
        return f"token:{capability}:{args_digest}"


class _FakeSpec:
    def __init__(self, capability, confirm=True):
        self.capability = capability
        self.confirm = confirm


class _FakeRegistry:
    def __init__(self, spec):
        self._spec = spec
        self.calls = []

    def get(self, tool):
        return self._spec

    def call(self, tool, **kwargs):
        # Like the real registry: no confirmation token, no run.
        if kwargs.get("confirmation") is None:
            from types import SimpleNamespace
            return SimpleNamespace(
                error=SimpleNamespace(
                    message="confirmation required"))
        self.calls.append((tool, kwargs))
        from nomorals.core.result import Ok
        return Ok({"ran": tool, "confirmation": kwargs.get("confirmation")})


def _mrtr_server():
    srv = MCPServer(memory=None, principal=DEFAULT_PRINCIPAL)
    srv.context = type("Ctx", (), {"policy": _FakePolicy()})()
    srv.registry = _FakeRegistry(_FakeSpec("fs_write", confirm=True))
    return srv


def test_mrtr_first_attempt_is_input_required():
    srv = _mrtr_server()
    r = _call(srv, 1, "tools/call",
              {"name": "fs_write", "arguments": {"path": "x"},
               "_meta": _meta()})
    result = r["result"]
    assert result["resultType"] == "input_required"
    req = result["inputRequests"]["elicit-1"]
    assert req["method"] == "elicitation/create"
    assert req["params"]["mode"] == "form"
    assert "confirm" in req["params"]["requestedSchema"]["properties"]
    assert isinstance(result["requestState"], str)
    assert result["requestState"]
    assert srv.registry.calls == []  # never executed before confirm


def test_mrtr_retry_accept_runs():
    srv = _mrtr_server()
    first = _call(srv, 1, "tools/call",
                  {"name": "fs_write", "arguments": {"path": "x"},
                   "_meta": _meta()})
    state = first["result"]["requestState"]
    retry = _call(srv, 2, "tools/call",
                  {"name": "fs_write", "arguments": {"path": "x"},
                   "inputResponses": {
                       "elicit-1": {"action": "accept",
                                    "content": {"confirm": True}}},
                   "requestState": state,
                   "_meta": _meta()})
    result = retry["result"]
    assert result["resultType"] == "complete"
    assert result["isError"] is False
    assert len(srv.registry.calls) == 1
    assert srv.registry.calls[0][1]["confirmation"].startswith("token:")


def test_mrtr_retry_decline_refuses():
    srv = _mrtr_server()
    first = _call(srv, 1, "tools/call",
                  {"name": "fs_write", "arguments": {"path": "x"},
                   "_meta": _meta()})
    state = first["result"]["requestState"]
    retry = _call(srv, 2, "tools/call",
                  {"name": "fs_write", "arguments": {"path": "x"},
                   "inputResponses": {
                       "elicit-1": {"action": "decline",
                                    "content": {"confirm": False}}},
                   "requestState": state,
                   "_meta": _meta()})
    # Decline -> no token -> the registry refuses honestly.
    assert retry["result"]["isError"] is True
    assert srv.registry.calls == []


def test_mrtr_tampered_state_reasks():
    srv = _mrtr_server()
    first = _call(srv, 1, "tools/call",
                  {"name": "fs_write", "arguments": {"path": "x"},
                   "_meta": _meta()})
    state = first["result"]["requestState"]
    tampered = state[:-3] + "aaa"
    retry = _call(srv, 2, "tools/call",
                  {"name": "fs_write", "arguments": {"path": "x"},
                   "inputResponses": {
                       "elicit-1": {"action": "accept",
                                    "content": {"confirm": True}}},
                   "requestState": tampered,
                   "_meta": _meta()})
    # Tampered state is never trusted: a fresh input_required, no run.
    assert retry["result"]["resultType"] == "input_required"
    assert retry["result"]["requestState"] != tampered
    assert srv.registry.calls == []


def test_mrtr_no_elicitation_capability_is_32021():
    srv = _mrtr_server()
    meta = {META_VERSION: MODERN, META_CAPS: {}}
    r = _call(srv, 1, "tools/call",
              {"name": "fs_write", "arguments": {"path": "x"},
               "_meta": meta})
    code, _, data = _err(r)
    assert code == MISSING_CAPABILITY
    assert data["requiredCapabilities"]["elicitation"] == {"form": {}}


def test_mrtr_state_binds_args():
    """A retry that changes the arguments must not reuse the state:
    the digest differs, so the server re-asks instead of running."""
    srv = _mrtr_server()
    first = _call(srv, 1, "tools/call",
                  {"name": "fs_write", "arguments": {"path": "x"},
                   "_meta": _meta()})
    state = first["result"]["requestState"]
    retry = _call(srv, 2, "tools/call",
                  {"name": "fs_write",
                   "arguments": {"path": "y"},  # changed!
                   "inputResponses": {
                       "elicit-1": {"action": "accept",
                                    "content": {"confirm": True}}},
                   "requestState": state,
                   "_meta": _meta()})
    assert retry["result"]["resultType"] == "input_required"
    assert srv.registry.calls == []


def test_request_state_sign_verify_roundtrip(server):
    payload = {"tool": "t", "digest": "d", "principal": "p",
               "exp": time.time() + 60, "nonce": "n"}
    state = server._sign_request_state(payload)
    assert server._verify_request_state(state) == payload
    assert server._verify_request_state(state + "x") is None
    assert server._verify_request_state("garbage") is None
    expired = dict(payload, exp=time.time() - 1)
    assert server._verify_request_state(
        server._sign_request_state(expired)) is None


# ── subscriptions/listen ─────────────────────────────────────────────

def test_listen_ack_and_filter_discipline(mem_server):
    srv, mem = mem_server
    received: list[dict] = []

    def emit(note):
        received.append(note)

    # Dispatch listen in a worker: it blocks in the stream loop.
    outcome: dict = {}

    def _run():
        try:
            outcome["r"] = srv.dispatch(
                _req(77, "subscriptions/listen",
                     {"notifications": {"resourcesListChanged": True},
                      "_meta": _meta()}), emit)
        except Exception as exc:  # noqa: BLE001
            outcome["exc"] = exc

    worker = threading.Thread(target=_run, daemon=True)
    worker.start()
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not received:
        time.sleep(0.05)
    assert received, "no acknowledgement frame"
    ack = received[0]
    assert ack["method"] == "notifications/subscriptions/acknowledged"
    assert ack["params"]["_meta"][
        "io.modelcontextprotocol/subscriptionId"] == "77"
    # Trigger both a list_changed and a resources/updated: only the
    # subscribed one may arrive. Frames land in the subscription
    # queue (the transport loop drains it); drain it here the way
    # run_stdio / serve_mcp_http do.
    _call(srv, 78, "tools/call",
          {"name": "memory_write",
           "arguments": {"text": "listen test fact"},
           "_meta": _meta()})
    sub = srv._subscriptions["77"]
    frames: list[dict] = []
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            frames.append(sub.queue.get(timeout=0.2))
        except Exception:  # noqa: BLE001 - queue.Empty ends the drain
            pass
        if any(f.get("method") == "notifications/resources/list_changed"
               for f in frames):
            break
    methods = [f.get("method") for f in frames]
    assert "notifications/resources/list_changed" in methods
    assert "notifications/resources/updated" not in methods
    changed = [f for f in frames
               if f.get("method") == "notifications/resources/list_changed"]
    assert changed[0]["params"]["_meta"][
        "io.modelcontextprotocol/subscriptionId"] == "77"
    # Graceful teardown: the stream loop would now send the result.
    assert srv.close_subscription("77") is True
    assert srv.close_subscription("77") is False
    worker.join(timeout=5)


def test_listen_unsubscribed_types_never_sent(server):
    # Direct filter unit checks.
    from nomorals.api.mcp_server import _Subscription
    only_tools = _Subscription("1", {"toolsListChanged": True})
    assert server._subscription_wants(
        only_tools, "notifications/tools/list_changed", {})
    assert not server._subscription_wants(
        only_tools, "notifications/resources/list_changed", {})
    assert not server._subscription_wants(
        only_tools, "notifications/resources/updated",
        {"uri": "devon://memory/facts"})
    only_uri = _Subscription("2", {"resourceSubscriptions":
                                   ["devon://memory/facts"]})
    assert server._subscription_wants(
        only_uri, "notifications/resources/updated",
        {"uri": "devon://memory/facts"})
    assert not server._subscription_wants(
        only_uri, "notifications/resources/updated",
        {"uri": "devon://memory/other"})


# ── HTTP transport ───────────────────────────────────────────────────

def test_http_header_mismatch_32020(server):
    headers = {"MCP-Protocol-Version": MODERN, "Mcp-Method": "tools/list"}
    status, _, payload = server.handle_http_request(
        _req(1, "server/discover", {"_meta": _meta()}),
        headers=headers)
    assert status == 400
    assert payload["error"]["code"] == HEADER_MISMATCH


def test_http_header_version_mismatch_32020(server):
    headers = {"MCP-Protocol-Version": "2025-11-25",
               "Mcp-Method": "server/discover"}
    status, _, payload = server.handle_http_request(
        _req(1, "server/discover", {"_meta": _meta()}),
        headers=headers)
    assert status == 400
    assert payload["error"]["code"] == HEADER_MISMATCH


def test_http_header_name_mismatch_32020(server):
    headers = {"MCP-Protocol-Version": MODERN, "Mcp-Method": "tools/call",
               "Mcp-Name": "memory_query"}
    status, _, payload = server.handle_http_request(
        _req(1, "tools/call",
             {"name": "memory_write", "arguments": {"text": "x"},
              "_meta": _meta()}),
        headers=headers)
    assert status == 400
    assert payload["error"]["code"] == HEADER_MISMATCH


def test_http_modern_ignores_session_id(server):
    status, extra, payload = server.handle_http_request(
        _req(1, "server/discover", {"_meta": _meta()}),
        session_id="bogus-session-id",
        headers={"MCP-Protocol-Version": MODERN,
                 "Mcp-Method": "server/discover"})
    assert status == 200
    assert "Mcp-Session-Id" not in extra
    assert payload["result"]["resultType"] == "complete"


def test_http_legacy_initialize_issues_session(server):
    status, extra, payload = server.handle_http_request(
        _req(1, "initialize",
             {"protocolVersion": "2025-11-25", "capabilities": {},
              "clientInfo": {"name": "t"}}),
        headers={"MCP-Protocol-Version": "2025-11-25"})
    assert status == 200
    assert extra.get("Mcp-Session-Id")
    assert payload["result"]["protocolVersion"] == LEGACY_PROTOCOL_VERSION


def test_http_unknown_session_404(server):
    status, _, payload = server.handle_http_request(
        _req(1, "tools/list"), session_id="no-such-session")
    assert status == 404


def test_http_modern_initialize_gets_no_session(server):
    status, extra, payload = server.handle_http_request(
        _req(1, "initialize",
             {"protocolVersion": MODERN, "_meta": _meta()}),
        headers={"MCP-Protocol-Version": MODERN,
                 "Mcp-Method": "initialize"})
    assert status == 200
    assert "Mcp-Session-Id" not in extra
    assert payload["error"]["code"] == METHOD_NOT_FOUND


# ── legacy mode setting ──────────────────────────────────────────────

def test_legacy_mode_refuses_modern():
    srv = MCPServer(memory=None, principal=DEFAULT_PRINCIPAL,
                    options={"server_legacy_mode": "legacy"})
    r = _call(srv, 1, "server/discover", {"_meta": _meta()})
    code, _, _ = _err(r)
    assert code == METHOD_NOT_FOUND


def test_modern_mode_refuses_legacy():
    srv = MCPServer(memory=None, principal=DEFAULT_PRINCIPAL,
                    options={"server_legacy_mode": "modern"})
    r = _call(srv, 1, "initialize",
              {"protocolVersion": "2025-11-25", "capabilities": {},
               "_meta": _meta()})
    code, _, _ = _err(r)
    assert code == METHOD_NOT_FOUND


# ── Dec-11 fetch/git fixes ───────────────────────────────────────────

def test_fetch_clients_are_capped():
    """web_fetch/web_extract clients carry the Dec-11 bounds (encoded
    and decoded) instead of the old unlimited defaults."""
    from nomorals.tools.web import (
        FETCH_MAX_BODY_BYTES, FETCH_MAX_DECOMPRESSED_BYTES,
    )
    assert FETCH_MAX_BODY_BYTES == 5_308_416
    assert FETCH_MAX_DECOMPRESSED_BYTES == 5_242_880

    class _Reg:
        def __init__(self):
            self.context = None
            self._tools = {}

        def register(self, name, **kw):
            def deco(fn):
                self._tools[name] = fn
                return fn
            return deco

    from nomorals.tools import web as web_mod
    reg = _Reg()
    web_mod.register(reg)
    # The registered web_fetch closure holds the capped clients.
    fetch = reg._tools["web_fetch"]
    clients = [c.cell_contents for c in (fetch.__closure__ or [])
               if hasattr(c.cell_contents, "max_body_bytes")]
    assert clients, "web_fetch has no HttpClient in scope"
    for client in clients:
        assert client.max_body_bytes == FETCH_MAX_BODY_BYTES
        assert client.max_decompressed_bytes == \
            FETCH_MAX_DECOMPRESSED_BYTES


def test_fetch_oversized_body_refused():
    """A response past the encoded cap is refused, not downloaded
    and truncated after the fact."""
    import gzip
    import http.server
    import threading
    from nomorals.tools.web import web_extract

    big = b"x" * (5_308_416 + 100_000)

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path == "/big":
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(big)))
                self.end_headers()
                self.wfile.write(big)
            elif self.path == "/bomb":
                raw = gzip.compress(b"y" * (5_242_880 + 100_000))
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Encoding", "gzip")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        import pytest as _pytest
        with _pytest.raises(Exception):
            web_extract(f"http://127.0.0.1:{port}/big")
        with _pytest.raises(Exception):
            web_extract(f"http://127.0.0.1:{port}/bomb")
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_fetch_deadline_enforced():
    """A page whose fetch + simplification passes the deadline raises
    instead of returning late."""
    import http.server
    import threading
    import time as _time
    from nomorals.tools import web as web_mod

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            _time.sleep(2)
            body = b"<html><body>slow</body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        import pytest as _pytest
        with _pytest.raises(Exception):
            web_mod.web_extract(
                f"http://127.0.0.1:{port}/slow", deadline_s=0.5)
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_research_workers_capped_at_four():
    from nomorals.research.pipeline import _research_workers
    # Even with many calls, the Dec-11 bound caps extractions at 4.
    assert _research_workers(10) <= 4
    assert _research_workers(10, cap=0) >= 1  # 0 = no cap, profile value
    assert _research_workers(2) == 2


def test_git_option_injection_refused(tmp_path):
    import subprocess
    from nomorals.tools import git as git_mod
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True,
                   capture_output=True)
    import pytest as _pytest
    with _pytest.raises(Exception):
        git_mod.git_diff(ref="--output=/tmp/evil", repo=str(tmp_path))
    with _pytest.raises(Exception):
        git_mod.git_push(remote="--upload-pack=touch /tmp/evil",
                         repo=str(tmp_path))
    with _pytest.raises(Exception):
        git_mod.git_push(remote="origin", branch="-f",
                         repo=str(tmp_path))
    # A normal ref still works.
    assert git_mod.git_diff(repo=str(tmp_path))["diff"] == ""


def test_fleet_revision_option_injection_refused(tmp_path):
    import subprocess
    from nomorals.agents import fleet as fleet_mod
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True,
                   capture_output=True)
    import pytest as _pytest
    with _pytest.raises(Exception):
        fleet_mod._resolve_revision(str(tmp_path), "--verify")
