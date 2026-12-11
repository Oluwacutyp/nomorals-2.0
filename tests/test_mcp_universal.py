"""MCP universal round: server + client end-to-end, no fakes where a
real protocol exchange is possible.

Our client talks to our server over a real stdio subprocess; HTTP
tests run the real API server handler stack via serve_mcp_http
semantics; OAuth runs against a fake authorization server on
localhost (real HTTP, real PKCE verification).
"""

from __future__ import annotations

import io
import json
import os
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import pytest

from nomorals.api.mcp_server import MCPServer
from nomorals.core.policy import Capability, CapabilitySet
from nomorals.tools.mcp_client import (
    MCPClient,
    MCPClientManager,
    MCPServerConfig,
    control_mcp,
)


def _principal(*caps: str, name: str = "test"):
    from nomorals.api.server import Principal
    return Principal(name=name, grant=CapabilitySet.of(*caps))


def _dispatch(server, method, params=None, msg_id=1, emit=None,
              session=None):
    notes = []
    response = server.dispatch(
        {"jsonrpc": "2.0", "id": msg_id, "method": method,
         "params": params or {}},
        emit or notes.append, session=session)
    return response, notes


class _FakeRegistry:
    def __init__(self):
        self._tools = {}
        self.context = None

    def register(self, name, fn, capability="net.out", confirm=False):
        from nomorals.tools.registry import ToolSpec
        self._tools[name] = ToolSpec(
            name=name, fn=fn, description=f"{name} tool",
            capability=capability, confirm=confirm,
            parameters={"x": {"type": "string", "required": True}})

    def names(self):
        return sorted(self._tools)

    def get(self, name):
        return self._tools.get(name)

    def call(self, name, actor="system", capabilities=None,
             confirmation=None, **kwargs):
        from nomorals.core.result import Err, Ok
        from nomorals.core.errors import ToolError
        spec = self._tools.get(name)
        if spec is None:
            return Err(ToolError(f"unknown tool {name!r}"))
        if capabilities is not None and spec.capability != "none" \
                and not capabilities.grants(spec.capability):
            return Err(ToolError("denied"))
        if spec.confirm and not confirmation:
            return Err(ToolError("requires a valid confirmation token"))
        kwargs.pop("idempotency_key", None)
        return Ok(spec.fn(**kwargs))


# ── server: grants, native tools, pagination ─────────────────────────

def test_empty_grant_cannot_read_memory():
    server = MCPServer(principal=_principal())
    response, _ = _dispatch(server, "tools/call",
                            {"name": "memory_query",
                             "arguments": {"query": "x"}})
    assert response["result"]["isError"] is True
    response, _ = _dispatch(server, "resources/read",
                            {"uri": "devon://memory/facts"})
    assert "error" in response


def test_native_tools_grant_filtered_and_callable():
    registry = _FakeRegistry()
    registry.register("echoer", lambda x: f"echo:{x}",
                      capability=Capability.NET_OUT)
    registry.register("secret", lambda x: "s",
                      capability=Capability.FS_DELETE)
    registry.register("__tick__", lambda x: "t",
                      capability=Capability.NET_OUT)
    server = MCPServer(registry=registry,
                       principal=_principal(Capability.NET_OUT))
    response, _ = _dispatch(server, "tools/list")
    names = [t["name"] for t in response["result"]["tools"]]
    assert "echoer" in names
    assert "secret" not in names       # grant-filtered
    assert "__tick__" not in names     # internal hidden
    assert "tool_call" in names        # both mode
    response, _ = _dispatch(server, "tools/call",
                            {"name": "echoer", "arguments": {"x": "hi"}})
    result = response["result"]
    assert result["isError"] is False
    assert result["structuredContent"]["result"] == "echo:hi"


def test_tools_pagination_cursor():
    registry = _FakeRegistry()
    for i in range(5):
        registry.register(f"tool{i}", lambda x: x)
    server = MCPServer(registry=registry,
                       principal=_principal(Capability.NET_OUT),
                       options={"server_page_size": 3})
    page1, _ = _dispatch(server, "tools/list")
    assert len(page1["result"]["tools"]) == 3
    cursor = page1["result"]["nextCursor"]
    page2, _ = _dispatch(server, "tools/list", {"cursor": cursor})
    assert len(page2["result"]["tools"]) == 3
    page3, _ = _dispatch(
        server, "tools/list",
        {"cursor": page2["result"]["nextCursor"]})
    assert len(page3["result"]["tools"]) == 3  # 4 builtins + 5 native
    assert "nextCursor" not in page3["result"]
    bad, _ = _dispatch(server, "tools/list", {"cursor": "!!!"})
    assert "error" in bad


def test_proxy_mode_hides_native():
    registry = _FakeRegistry()
    registry.register("echoer", lambda x: x)
    server = MCPServer(registry=registry,
                       principal=_principal(Capability.NET_OUT),
                       options={"server_tools": "proxy"})
    response, _ = _dispatch(server, "tools/list")
    names = [t["name"] for t in response["result"]["tools"]]
    assert names == ["memory_query", "memory_write", "tool_call",
                     "research_run"]


def test_argument_validation():
    server = MCPServer(principal=_principal(
        Capability.MEM_READ, Capability.MEM_WRITE, Capability.MODEL_CALL))
    for name, args in [
            ("memory_query", {"query": 123}),
            ("memory_query", {"query": "x", "limit": "lots"}),
            ("memory_write", {"text": ""}),
            ("research_run", {"topic": "x", "queries": [1, 2]})]:
        response, _ = _dispatch(server, "tools/call",
                                {"name": name, "arguments": args})
        assert response["result"]["isError"] is True, (name, args)
    response, _ = _dispatch(server, "prompts/get",
                            {"name": "devon-brief", "arguments": {}})
    assert "error" in response  # required topic, no silent default


def test_completion_total_and_hasmore(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    from nomorals.core.config import Settings
    settings = Settings(home=str(tmp_path))
    server = MCPServer(settings=settings,
                       principal=_principal(Capability.MEM_READ,
                                            Capability.MEM_WRITE))
    for i in range(105):
        server.two_tier.facts.add_fact(f"topic number {i}")
    response, _ = _dispatch(server, "completion/complete", {
        "ref": {"type": "ref/prompt", "name": "devon-brief"},
        "argument": {"name": "topic", "value": "topic"}})
    completion = response["result"]["completion"]
    assert len(completion["values"]) == 100
    assert completion["total"] == 105
    assert completion["hasMore"] is True


def test_subscribe_and_updated_notification(tmp_path):
    from nomorals.core.config import Settings
    settings = Settings(home=str(tmp_path))
    server = MCPServer(settings=settings,
                       principal=_principal(Capability.MEM_READ,
                                            Capability.MEM_WRITE))
    session = server._get_session(None, create=True)
    notes = []
    session.emit = notes.append
    _dispatch(server, "resources/subscribe",
              {"uri": "devon://memory/facts"}, session=session)
    _dispatch(server, "tools/call",
              {"name": "memory_write",
               "arguments": {"text": "my cat is named Miso"}},
              session=session)
    methods = [n["method"] for n in notes]
    assert "notifications/resources/updated" in methods


def test_cancellation_suppresses_response():
    registry = _FakeRegistry()
    started = threading.Event()

    def slow(x):
        started.set()
        time.sleep(0.4)
        return "done"

    registry.register("slow", slow)
    server = MCPServer(registry=registry,
                       principal=_principal(Capability.NET_OUT))
    session = server._get_session(None, create=True)
    out = {}

    def run():
        out["response"] = server.dispatch(
            {"jsonrpc": "2.0", "id": 9, "method": "tools/call",
             "params": {"name": "slow", "arguments": {"x": "1"}}},
            lambda n: None, session=session)

    thread = threading.Thread(target=run)
    thread.start()
    assert started.wait(timeout=5)
    server.dispatch(
        {"jsonrpc": "2.0", "method": "notifications/cancelled",
         "params": {"requestId": 9}}, lambda n: None, session=session)
    thread.join(timeout=5)
    assert out["response"] is None


def test_elicitation_confirmation_flow():
    registry = _FakeRegistry()
    registry.register("danger", lambda x: f"did {x}",
                      capability=Capability.FS_DELETE, confirm=True)
    policy = SimpleNamespace(
        issue_confirmation=lambda cap, args_digest=None: "tok-1")
    context = SimpleNamespace(tools=registry, policy=policy,
                              settings=None)
    registry.context = context
    server = MCPServer(context=context, registry=registry,
                       principal=_principal(Capability.FS_DELETE))
    session = server._get_session(None, create=True)
    session.client_capabilities = {"elicitation": {"form": {}}}

    def emit(frame):
        if frame.get("method") == "elicitation/create":
            server.handle_client_response(session, {
                "jsonrpc": "2.0", "id": frame["id"],
                "result": {"action": "accept",
                           "content": {"confirm": True}}})

    response = server.dispatch(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
         "params": {"name": "danger", "arguments": {"x": "it"}}},
        emit, session=session)
    assert response["result"]["isError"] is False
    assert response["result"]["structuredContent"]["result"] == "did it"


def test_stdio_blank_lines_and_concurrency():
    server = MCPServer(principal=_principal(Capability.MEM_READ),
                       options={"server_tools": "proxy"})
    stdin = io.BytesIO(
        b'{"jsonrpc":"2.0","id":1,"method":"ping"}\n'
        b'\n\n'
        b'{"jsonrpc":"2.0","id":2,"method":"ping"}\n')
    stdout = io.BytesIO()
    assert server.run_stdio(stdin=stdin, stdout=stdout) == 0
    lines = [json.loads(l) for l in stdout.getvalue().splitlines() if l]
    assert {m["id"] for m in lines} == {1, 2}
    assert server.serve(stdin=io.BytesIO(b""), stdout=io.BytesIO()) == 0


def test_http_session_lifecycle():
    server = MCPServer(principal=_principal(Capability.MEM_READ))
    status, headers, payload = server.handle_http_request({
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                   "clientInfo": {"name": "t", "version": "1"}}})
    assert status == 200
    session_id = headers["Mcp-Session-Id"]
    status, _, payload = server.handle_http_request(
        {"jsonrpc": "2.0", "id": 2, "method": "ping"},
        session_id=session_id)
    assert status == 200 and payload["result"] == {}
    status, _, _ = server.handle_http_request(
        {"jsonrpc": "2.0", "id": 3, "method": "ping"},
        session_id="nope")
    assert status == 404
    status, _, payload = server.handle_http_request(
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        session_id=session_id)
    assert status == 202 and payload is None
    assert server.terminate_session(session_id) is True


# ── client ↔ server, real subprocess ─────────────────────────────────

@pytest.mark.skipif(os.environ.get("NM_SKIP_SLOW_TESTS"),
                    reason="slow subprocess boot")
def test_client_against_own_server_stdio(tmp_path):
    env = dict(os.environ, NM_HOME=str(tmp_path))
    config = MCPServerConfig(
        name="devon-self", command=sys.executable,
        args=["-m", "nomorals.api.mcp_server", "--stdio",
              "--mode", "memory"],
        env_values={"NM_HOME": str(tmp_path)}, enabled=True)
    client = MCPClient(config, timeout_s=60,
                       roots=[str(tmp_path)])
    try:
        client.connect()
        assert client.protocol_version in (
            "2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
        tools = client.list_tools()
        names = [t["name"] for t in tools]
        assert "memory_query" in names
        result = client.call_tool(
            "memory_write", {"text": "my dog is named Pepper"})
        assert result["isError"] is False
        result = client.call_tool("memory_query",
                                  {"query": "my dog"})
        assert "Pepper" in result["content"][0]["text"]
        resources = client.list_resources()
        assert any(r["uri"] == "devon://memory/facts" for r in resources)
        read = client.read_resource("devon://memory/facts")
        assert "Pepper" in read["contents"][0]["text"]
        prompts = client.list_prompts()
        assert any(p["name"] == "devon-brief" for p in prompts)
        templates = client.list_resource_templates()
        assert templates and templates[0]["uriTemplate"].endswith("{id}")
        completion = client.complete(
            {"type": "ref/prompt", "name": "devon-brief"}, "topic", "my")
        assert "completion" in completion
        client.set_log_level("debug")
        assert client.ping() == {}
    finally:
        client.close()
    _ = env


def test_manager_shared_and_close_truthful(tmp_path):
    from nomorals.core.config import Settings
    settings = Settings(home=str(tmp_path))
    settings.mcp.enabled = True
    settings.mcp.servers = {}
    manager = MCPClientManager.shared(settings)
    assert MCPClientManager.shared(settings) is manager
    text = control_mcp("close", settings)
    assert "No MCP connections were open" in text
    text = control_mcp("status", settings)
    assert "client on" in text
    text = control_mcp("server", settings)
    assert "mcpServers" in text and "devon" in text


def test_caps_unlimited_by_default(tmp_path):
    from nomorals.core.config import Settings
    settings = Settings(home=str(tmp_path))
    assert settings.mcp.max_servers == 0
    assert settings.mcp.max_payload_bytes == 0
    assert settings.mcp.chat_text_cap == 0
    manager = MCPClientManager(settings)
    assert manager._max_servers == 0
    assert manager._max_payload == 0


def test_headers_env_and_notes_from_config(tmp_path, monkeypatch):
    from nomorals.core.config import Settings
    from nomorals.tools.mcp_client import effective_mcp_servers
    settings = Settings(home=str(tmp_path))
    settings.mcp.servers = {
        "ceki": {"enabled": True, "notes": "custom note",
                 "headers_env": {"X-Agent-Key": "MY_KEY"}}}
    # Re-run coercion the way config loading does.
    from nomorals.core.config import MCPSettings
    settings.mcp = MCPSettings(enabled=True, servers=settings.mcp.servers)
    servers = effective_mcp_servers(settings)
    assert servers["ceki"].notes == "custom note"
    assert servers["ceki"].headers_env == {"X-Agent-Key": "MY_KEY"}
    assert servers["ceki"].transport == "http"  # inherited, not flipped


# ── OAuth against a fake authorization server ────────────────────────

class _FakeAS(BaseHTTPRequestHandler):
    codes: dict = {}

    def log_message(self, *args):
        pass

    def _json(self, payload, status=200):
        raw = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):  # noqa: N802
        base = f"http://127.0.0.1:{self.server.server_address[1]}"
        if self.path.startswith("/.well-known/oauth-protected-resource"):
            self._json({"resource": base + "/mcp",
                        "authorization_servers": [base]})
        elif self.path == "/.well-known/oauth-authorization-server":
            self._json({
                "issuer": base,
                "authorization_endpoint": base + "/authorize",
                "token_endpoint": base + "/token",
                "registration_endpoint": base + "/register",
                "scopes_supported": ["mcp"]})
        elif self.path.startswith("/authorize"):
            query = {k: v[0] for k, v in urllib.parse.parse_qs(
                urllib.parse.urlparse(self.path).query).items()}
            code = "code-123"
            _FakeAS.codes[code] = query
            location = (query["redirect_uri"] + "?code=" + code
                        + "&state=" + query["state"])
            self.send_response(302)
            self.send_header("Location", location)
            self.end_headers()
        else:
            self._json({}, status=404)

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length)
        if self.path == "/register":
            self._json({"client_id": "devon-test"}, status=201)
        elif self.path == "/token":
            form = {k: v[0] for k, v in
                    urllib.parse.parse_qs(body.decode()).items()}
            if form.get("grant_type") == "refresh_token":
                self._json({"access_token": "tok-refreshed",
                            "expires_in": 3600})
                return
            import base64
            import hashlib
            challenge = base64.urlsafe_b64encode(hashlib.sha256(
                form["code_verifier"].encode()).digest()
            ).rstrip(b"=").decode()
            assert challenge == _FakeAS.codes[form["code"]][
                "code_challenge"], "PKCE mismatch"
            self._json({"access_token": "tok-1",
                        "refresh_token": "ref-1", "expires_in": 3600})
        else:
            self._json({}, status=404)


def test_oauth_flow_pkce_and_refresh(tmp_path, monkeypatch):
    httpd = HTTPServer(("127.0.0.1", 0), _FakeAS)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{httpd.server_address[1]}"
        from nomorals.tools import mcp_oauth

        # Simulate the browser: follow the authorize redirect.
        real_open = mcp_oauth.webbrowser.open

        def fake_open(url):
            import urllib.request
            with urllib.request.urlopen(url, timeout=10) as resp:
                resp.read()
            return True

        monkeypatch.setattr(mcp_oauth.webbrowser, "open", fake_open)
        store = mcp_oauth.TokenStore(tmp_path)
        token = mcp_oauth.bearer_token(base + "/mcp", store=store,
                                       timeout_s=30)
        assert token == "tok-1"
        assert (tmp_path / "mcp_oauth.json").exists()
        # Stored token reused; expired entry refreshes.
        entry = store.get(base + "/mcp")
        entry["expires_at"] = time.time() - 10
        store.put(base + "/mcp", entry)
        assert mcp_oauth.bearer_token(
            base + "/mcp", store=store, allow_flow=False) == "tok-refreshed"
        _ = real_open
    finally:
        httpd.shutdown()
