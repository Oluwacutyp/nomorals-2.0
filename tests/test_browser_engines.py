"""Anti-detect engine drivers (2026-12-10).

Each vendor's start/stop/proxy re-point is driven against a fake
local API server (in-process ``http.server``) — the drivers are
stdlib urllib, so a fake is a faithful stand-in for the app's
local API. Covered: AdsPower, Dolphin Anty, Octo Browser,
Kameleo, Multilogin, plus the error paths (app not running, bad
JSON, missing endpoint, 402 plan block, proxy_error) and the
vendor-agnostic attach against a real Chromium. GoLogin is
SDK-only by design: ``start_profile`` refuses it honestly.

The vendor API bases are env-overridable (``ADSPOWER_LOCAL_BASE``
etc.), so the fakes point the drivers at ephemeral ports.
"""
from __future__ import annotations

import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from nomorals.browser.engines import (
    EngineError,
    ExternalTabAdapter,
    connect_attached,
    engine_registry,
    http_base_from_ws,
    open_attached_page,
    parse_proxy_url,
    probe_engine,
    set_profile_proxy,
    start_profile,
    stop_profile,
)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class _FakeVendor:
    """One fake vendor API server.

    ``routes`` maps ``(method, path)`` (path without query) to a
    callable ``handler`` returning ``(status, payload)`` — payload
    is a dict (JSON) or bytes. Every request is recorded in
    ``seen`` as ``(method, path, headers, body_bytes)``.
    """

    def __init__(self, routes: dict):
        self.routes = routes
        self.seen: list[tuple[str, str, dict, bytes]] = []
        self._server: ThreadingHTTPServer | None = None
        self.port = _free_port()

    def __enter__(self):
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _handle(self, method):
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b""
                outer.seen.append(
                    (method, self.path, dict(self.headers), body))
                path = self.path.split("?", 1)[0]
                fn = outer.routes.get((method, path))
                if fn is None:
                    self.send_response(404)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(b'{"error": "not found"}')
                    return
                status, payload = fn(self)
                if isinstance(payload, dict):
                    raw = json.dumps(payload).encode()
                    ctype = "application/json"
                else:
                    raw = payload
                    ctype = "text/plain"
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                self._handle("GET")

            def do_POST(self):
                self._handle("POST")

            def do_PATCH(self):
                self._handle("PATCH")

            def do_PUT(self):
                self._handle("PUT")

        self._server = ThreadingHTTPServer(
            ("127.0.0.1", self.port), Handler)
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever,
                         daemon=True).start()
        return self

    def __exit__(self, *exc):
        if self._server is not None:
            self._server.shutdown()
        return False

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}"


# -- unit: URL helpers -------------------------------------------------------

def test_http_base_from_ws():
    assert http_base_from_ws(
        "ws://127.0.0.1:9222/devtools/browser/abc") == "http://127.0.0.1:9222"
    assert http_base_from_ws(
        "wss://example.test:443/devtools/browser/x") == "https://example.test:443"
    assert http_base_from_ws("ws://localhost:5050/playwright/k1") == "http://localhost:5050"
    assert http_base_from_ws("") == "http://127.0.0.1"


def test_parse_proxy_url():
    assert parse_proxy_url("") is None
    assert parse_proxy_url("direct") is None
    got = parse_proxy_url("http://user:pass@1.2.3.4:8080")
    assert got == {"type": "http", "host": "1.2.3.4", "port": 8080,
                   "username": "user", "password": "pass"}
    assert parse_proxy_url("socks://5.6.7.8:1080")["type"] == "socks5"
    assert parse_proxy_url("socks5://5.6.7.8:1080")["type"] == "socks5"
    assert parse_proxy_url("1.2.3.4:3128")["host"] == "1.2.3.4"
    with pytest.raises(EngineError):
        parse_proxy_url("http://no-port.example/")


# -- AdsPower ----------------------------------------------------------------

def test_adspower_start_stop_and_proxy(monkeypatch):
    ws = "ws://127.0.0.1:9222/devtools/browser/ads-1"
    routes = {
        ("GET", "/api/v1/browser/start"): lambda h: (200, {
            "code": 0, "msg": "success",
            "data": {"ws": {"puppeteer": ws,
                            "selenium": "http://127.0.0.1:9222"},
                     "debug_port": "9222"}}),
        ("GET", "/api/v1/browser/stop"): lambda h: (200, {
            "code": 0, "msg": "success"}),
        ("POST", "/api/v1/user/update"): lambda h: (200, {
            "code": 0, "msg": "success"}),
    }
    with _FakeVendor(routes) as fake:
        monkeypatch.setenv("ADSPOWER_LOCAL_BASE", fake.base)
        monkeypatch.setenv("ADSPOWER_API_KEY", "test-key")
        profile = start_profile("adspower", "user-42")
        assert profile.ws_url == ws
        assert profile.http_base == "http://127.0.0.1:9222"
        assert profile.profile_id == "user-42"
        # The start carried the API key as a Bearer header.
        start_req = [s for s in fake.seen
                     if s[1].startswith("/api/v1/browser/start")][0]
        assert start_req[2].get("Authorization") == "Bearer test-key"
        assert "user_id=user-42" in start_req[1]
        # Re-point: port must be a STRING (AdsPower's quirk).
        note = set_profile_proxy("adspower", "user-42",
                                 "http://1.2.3.4:8080")
        assert "1.2.3.4:8080" in note
        update_req = [s for s in fake.seen
                      if s[0] == "POST"][0]
        body = json.loads(update_req[3])
        assert body["user_id"] == "user-42"
        cfg = body["user_proxy_config"]
        assert cfg["proxy_soft"] == "other"
        assert cfg["proxy_type"] == "http"
        assert cfg["proxy_host"] == "1.2.3.4"
        assert cfg["proxy_port"] == "8080"  # string, not int
        assert isinstance(cfg["proxy_port"], str)
        # Direct: the documented "noproxy" value.
        set_profile_proxy("adspower", "user-42", "")
        update2 = [s for s in fake.seen if s[0] == "POST"][1]
        assert json.loads(update2[3])["user_proxy_config"] == {
            "proxy_soft": "noproxy"}
        assert stop_profile("adspower", "user-42") is True


def test_adspower_missing_key_refused(monkeypatch):
    monkeypatch.setenv("ADSPOWER_LOCAL_BASE", "http://127.0.0.1:9")
    monkeypatch.delenv("ADSPOWER_API_KEY", raising=False)
    with pytest.raises(EngineError, match="ADSPOWER_API_KEY"):
        start_profile("adspower", "user-42")


def test_adspower_start_error_surfaces(monkeypatch):
    routes = {("GET", "/api/v1/browser/start"): lambda h: (200, {
        "code": -1, "msg": "user does not exist"})}
    with _FakeVendor(routes) as fake:
        monkeypatch.setenv("ADSPOWER_LOCAL_BASE", fake.base)
        monkeypatch.setenv("ADSPOWER_API_KEY", "k")
        with pytest.raises(EngineError, match="user does not exist"):
            start_profile("adspower", "nope")


# -- Dolphin -----------------------------------------------------------------

def test_dolphin_start_and_401_retry(monkeypatch):
    calls = {"login": 0, "start": 0}
    ws_path = "/devtools/browser/dol-1"

    def login(h):
        calls["login"] += 1
        return 200, {"success": True, "token": "tok"}

    def start(h):
        calls["start"] += 1
        if calls["start"] == 1:
            return 401, {"success": False, "error": "unauthorized"}
        return 200, {"success": True,
                     "automation": {"port": 9333,
                                    "wsEndpoint": ws_path}}

    routes = {
        ("POST", "/v1.0/auth/login-with-token"): login,
        ("GET", "/v1.0/browser_profiles/7/start"): start,
    }
    with _FakeVendor(routes) as fake:
        monkeypatch.setenv("DOLPHIN_LOCAL_BASE", fake.base)
        monkeypatch.setenv("DOLPHIN_API_TOKEN", "tok-123")
        # Clear the per-base login cache so this test is hermetic.
        import nomorals.browser.engines as eng
        eng._DOLPHIN_AUTHED.discard(fake.base)
        profile = start_profile("dolphin", "7")
        assert profile.ws_url == f"ws://127.0.0.1:9333{ws_path}"
        assert profile.http_base == "http://127.0.0.1:9333"
        # First start 401'd, the driver re-logged-in and retried.
        assert calls["login"] == 2
        assert calls["start"] == 2
        assert stop_profile("dolphin", "7") is False  # no stop route


def test_dolphin_402_plan_block(monkeypatch):
    routes = {("POST", "/v1.0/auth/login-with-token"): lambda h: (
        402, {"success": False, "error": "payment required"})}
    with _FakeVendor(routes) as fake:
        monkeypatch.setenv("DOLPHIN_LOCAL_BASE", fake.base)
        monkeypatch.setenv("DOLPHIN_API_TOKEN", "tok-123")
        import nomorals.browser.engines as eng
        eng._DOLPHIN_AUTHED.discard(fake.base)
        with pytest.raises(EngineError, match="402"):
            start_profile("dolphin", "7")


def test_dolphin_proxy_repoint_is_manual(monkeypatch):
    with pytest.raises(EngineError, match="Dolphin app"):
        set_profile_proxy("dolphin", "7", "http://1.2.3.4:8080")


# -- Octo --------------------------------------------------------------------

def test_octo_start_and_proxy(monkeypatch):
    ws = "ws://127.0.0.1:9444/devtools/browser/octo-1"
    routes = {
        ("POST", "/api/profiles/start"): lambda h: (200, {
            "ws_endpoint": ws}),
        ("POST", "/api/profiles/stop"): lambda h: (200, {"ok": True}),
        ("POST", "/api/v2/automation/proxies"): lambda h: (200, {
            "data": {"uuid": "proxy-uuid-1"}}),
        ("PATCH", "/api/v2/automation/profiles/uuid-9"): lambda h: (
            200, {"ok": True}),
    }
    with _FakeVendor(routes) as fake:
        monkeypatch.setenv("OCTO_LOCAL_PORT", str(fake.port))
        monkeypatch.setenv("OCTO_API_BASE", fake.base + "/api/v2/automation")
        monkeypatch.setenv("OCTO_API_TOKEN", "octo-tok")
        profile = start_profile("octo", "uuid-9")
        assert profile.ws_url == ws
        assert profile.http_base == "http://127.0.0.1:9444"
        start_req = [s for s in fake.seen
                     if s[1] == "/api/profiles/start"][0]
        assert json.loads(start_req[3]) == {
            "uuid": "uuid-9", "debug_port": True}
        note = set_profile_proxy("octo", "uuid-9",
                                 "http://user:pw@1.2.3.4:8080")
        assert "Proxy Manager entry" in note
        created = [s for s in fake.seen
                   if s[1] == "/api/v2/automation/proxies"][0]
        assert created[2].get("X-Octo-Api-Token") == "octo-tok"
        assert json.loads(created[3])["host"] == "1.2.3.4"
        patched = [s for s in fake.seen if s[0] == "PATCH"][0]
        assert json.loads(patched[3]) == {
            "proxy": {"uuid": "proxy-uuid-1"}}
        assert stop_profile("octo", "uuid-9") is True


def test_octo_start_falls_back_to_api_v1(monkeypatch):
    ws = "ws://127.0.0.1:9555/devtools/browser/octo-2"
    routes = {
        ("POST", "/api/v1/profiles/start"): lambda h: (200, {
            "ws_endpoint": ws}),
    }
    with _FakeVendor(routes) as fake:
        monkeypatch.setenv("OCTO_LOCAL_PORT", str(fake.port))
        profile = start_profile("octo", "uuid-2")
        assert profile.ws_url == ws
        paths = [s[1] for s in fake.seen if s[0] == "POST"]
        assert paths == ["/api/profiles/start",
                         "/api/v1/profiles/start"]


def test_octo_proxy_error_surfaces(monkeypatch):
    routes = {("POST", "/api/profiles/start"): lambda h: (200, {
        "code": "profiles.proxy_error"})}
    with _FakeVendor(routes) as fake:
        monkeypatch.setenv("OCTO_LOCAL_PORT", str(fake.port))
        with pytest.raises(EngineError, match="proxy_error"):
            start_profile("octo", "uuid-3")


# -- Kameleo -----------------------------------------------------------------

def test_kameleo_start_and_proxy(monkeypatch):
    routes = {
        ("POST", "/profiles/k1/start"): lambda h: (200, {"id": "k1"}),
        ("POST", "/profiles/k1/stop"): lambda h: (200, {"ok": True}),
        ("PUT", "/profiles/k1"): lambda h: (200, {"ok": True}),
    }
    with _FakeVendor(routes) as fake:
        monkeypatch.setenv("KAMELEO_LOCAL_BASE", fake.base)
        profile = start_profile("kameleo", "k1")
        # No ws in the response: the documented per-profile
        # playwright endpoint is constructed.
        assert profile.ws_url == f"ws://127.0.0.1:{fake.port}/playwright/k1"
        assert profile.http_base == f"http://127.0.0.1:{fake.port}"
        note = set_profile_proxy("kameleo", "k1",
                                 "http://1.2.3.4:8080")
        assert "1.2.3.4:8080" in note
        put = [s for s in fake.seen if s[0] == "PUT"][0]
        body = json.loads(put[3])
        assert body["proxy"]["value"] == "http"
        extra = body["proxy"]["extra"]
        assert extra["host"] == "1.2.3.4"
        assert extra["port"] == 8080  # a NUMBER here (unlike AdsPower)
        assert isinstance(extra["port"], int)
        assert stop_profile("kameleo", "k1") is True


# -- Multilogin --------------------------------------------------------------

def test_multilogin_start_and_manual_proxy(monkeypatch):
    routes = {
        ("GET", "/api/v2/profile/f/fold1/p/p1/start"): lambda h: (
            200, {"data": {"port": 9223, "status": "success"}}),
        ("GET", "/api/v2/profile/f/fold1/p/p1/stop"): lambda h: (
            200, {"data": {"status": "success"}}),
    }
    with _FakeVendor(routes) as fake:
        monkeypatch.setenv("MULTILOGIN_LAUNCHER_URL", fake.base)
        profile = start_profile("multilogin", "fold1/p1")
        assert profile.http_base == "http://127.0.0.1:9223"
        assert profile.ws_url == "ws://127.0.0.1:9223"
        assert stop_profile("multilogin", "fold1/p1") is True
    with pytest.raises(EngineError, match="Multilogin app"):
        set_profile_proxy("multilogin", "fold1/p1",
                          "http://1.2.3.4:8080")


def test_multilogin_bare_profile_needs_folder(monkeypatch):
    monkeypatch.delenv("MULTILOGIN_FOLDER_ID", raising=False)
    with pytest.raises(EngineError, match="folder/profile"):
        start_profile("multilogin", "p1")


# -- error paths -------------------------------------------------------------

def test_start_connection_refused_is_actionable(monkeypatch):
    monkeypatch.setenv("ADSPOWER_LOCAL_BASE", "http://127.0.0.1:9")
    monkeypatch.setenv("ADSPOWER_API_KEY", "k")
    with pytest.raises(EngineError, match="is the app running"):
        start_profile("adspower", "u1")


def test_start_bad_json_is_actionable(monkeypatch):
    routes = {("GET", "/api/v1/browser/start"): lambda h: (
        200, b"this is not json")}
    with _FakeVendor(routes) as fake:
        monkeypatch.setenv("ADSPOWER_LOCAL_BASE", fake.base)
        monkeypatch.setenv("ADSPOWER_API_KEY", "k")
        with pytest.raises(EngineError, match="non-JSON"):
            start_profile("adspower", "u1")


def test_gologin_is_sdk_only():
    with pytest.raises(EngineError, match="no local REST API"):
        start_profile("gologin", "p1")
    ok, reason = probe_engine("gologin")
    assert ok is False and "SDK" in reason


def test_chromium_never_starts_a_profile():
    with pytest.raises(EngineError, match="browser service"):
        start_profile("chromium", "x")


def test_stop_never_raises():
    assert stop_profile("adspower", "u1") is False  # nothing listens
    assert stop_profile("chromium", "x") is False
    assert stop_profile("nope", "x") is False
    assert stop_profile("octo", "") is False


def test_registry_covers_the_picker():
    reg = engine_registry()
    assert set(reg) == {"chromium", "devon", "adspower", "dolphin",
                        "octo", "kameleo", "multilogin", "gologin"}
    assert reg["octo"].proxy_repoint == "api"
    assert reg["dolphin"].proxy_repoint == "manual"
    assert reg["gologin"].kind == "sdk"
    assert reg["devon"].kind == "builtin"
    assert reg["devon"].display == "Devon's browser"


# -- live attach -------------------------------------------------------------

def test_connect_attached_and_adapter_live():
    """Attach to a real Chromium over CDP the way a vendor start
    would hand one over — then prove the adapter reads its URL
    live from /json/list and its input methods refuse honestly."""
    pytest.importorskip("playwright.sync_api")
    from playwright.sync_api import sync_playwright

    cdp_port = _free_port()
    with sync_playwright() as playwright:
        launched = playwright.chromium.launch(
            headless=True,
            args=[f"--remote-debugging-port={cdp_port}"])
        try:
            http_base = f"http://127.0.0.1:{cdp_port}"
            browser = connect_attached(playwright, http_base)
            try:
                page = open_attached_page(
                    browser,
                    "data:text/html,<title>vendor</title><h1>hi</h1>")
                assert page.title() == "vendor"
                adapter = ExternalTabAdapter(http_base, "")
                assert adapter.url.startswith("data:text/html")
                assert adapter.title == "vendor"
                assert adapter.cdp_http_url == http_base
                with pytest.raises(EngineError, match="live view"):
                    adapter.click_norm(0.5, 0.5)
                with pytest.raises(EngineError, match="live view"):
                    adapter.type_text("x")
            finally:
                # Closing after connect_over_cdp only disconnects
                # — the launched browser must still be alive.
                browser.close()
            assert launched.is_connected()
        finally:
            launched.close()


# -- Devon's browser engine + vendor profile create/list ----------------------

def test_devon_engine_is_builtin_and_never_vendor_started():
    ok, reason = probe_engine("devon")
    if not ok:
        # No Chromium build on this box (suite shards run scrubbed):
        # the probe must say so by name, never claim usable. The
        # refusal paths below still pin the builtin law.
        assert "Chromium" in reason or "playwright" in reason
    with pytest.raises(EngineError, match="DevonBrowser"):
        start_profile("devon", "devon-main")
    from nomorals.browser.engines import create_profile, list_profiles

    with pytest.raises(EngineError, match="her store"):
        create_profile("devon", "x")
    with pytest.raises(EngineError, match="her store"):
        list_profiles("devon")


def test_gologin_sdk_start_attempted_when_installed(monkeypatch):
    """The SDK path is real wiring, not a refusal: with a fake
    pygologin module in sys.modules the start goes through it and
    returns the debugger endpoint; without the SDK it refuses
    honestly (covered by test_gologin_is_sdk_only)."""
    import sys
    import types

    from nomorals.browser import engines as eng

    class _FakeGoLogin:
        def __init__(self, opts):
            assert opts["token"] == "tok-1"
            assert opts["profile_id"] == "prof-9"

        def start(self):
            return "127.0.0.1:19999"

    class _FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return json.dumps({
                "webSocketDebuggerUrl":
                    "ws://127.0.0.1:19999/devtools/browser/abc",
            }).encode()

    def _fake_urlopen(url, timeout=None):
        assert url == "http://127.0.0.1:19999/json/version"
        return _FakeResp()

    mod = types.ModuleType("pygologin")
    mod.GoLogin = _FakeGoLogin
    monkeypatch.setitem(sys.modules, "pygologin", mod)
    monkeypatch.setattr(eng.urllib.request, "urlopen", _fake_urlopen)
    monkeypatch.setenv("GOLOGIN_API_TOKEN", "tok-1")
    prof = start_profile("gologin", "prof-9")
    assert prof.engine == "gologin"
    assert prof.http_base == "http://127.0.0.1:19999"
    assert prof.ws_url == \
        "ws://127.0.0.1:19999/devtools/browser/abc"


def test_gologin_sdk_start_failure_is_honest(monkeypatch):
    import sys
    import types

    class _BadGoLogin:
        def __init__(self, opts):
            pass

        def start(self):
            raise RuntimeError("profile is locked by another run")

    mod = types.ModuleType("pygologin")
    mod.GoLogin = _BadGoLogin
    monkeypatch.setitem(sys.modules, "pygologin", mod)
    monkeypatch.setenv("GOLOGIN_API_TOKEN", "tok-1")
    with pytest.raises(EngineError, match="locked by another run"):
        start_profile("gologin", "prof-9")


def test_create_profile_adspower_verified_call(monkeypatch):
    """AdsPower create: the verified payload shape (name /
    group_id / fingerprint_config, code==0, data.id)."""
    from nomorals.browser.engines import create_profile

    routes = {("POST", "/api/v1/user/create"): lambda h: (200, {
        "code": 0, "msg": "success", "data": {"id": "ads-new-1"}})}
    with _FakeVendor(routes) as fake:
        monkeypatch.setenv("ADSPOWER_LOCAL_BASE", fake.base)
        monkeypatch.setenv("ADSPOWER_API_KEY", "k")
        pid = create_profile(
            "adspower", "devon-ads-1",
            proxy_url="http://1.2.3.4:8080")
        assert pid == "ads-new-1"
        req = [s for s in fake.seen
               if s[1] == "/api/v1/user/create"][0]
        body = json.loads(req[3])
        assert body["name"] == "devon-ads-1"
        assert body["group_id"] == "0"
        assert body["fingerprint_config"]["automatic_timezone"] == "1"
        assert body["user_proxy_config"]["proxy_host"] == "1.2.3.4"
        assert body["user_proxy_config"]["proxy_port"] == "8080"
        assert isinstance(body["user_proxy_config"]["proxy_port"], str)


def test_create_profile_gaps_refuse_honestly():
    """No verified create call = no faked creation. Each refusal
    names the manual path (create in the app, then claim)."""
    from nomorals.browser.engines import create_profile

    for engine, needle in (
            ("dolphin", "CLOUD API"),
            ("octo", "public API"),
            ("kameleo", "not verified"),
            ("multilogin", "not verified"),
            ("gologin", "SDK")):
        with pytest.raises(EngineError, match=needle):
            create_profile(engine, "devon-x")
        with pytest.raises(EngineError, match="claim"):
            create_profile(engine, "devon-x")
    with pytest.raises(EngineError, match="no vendor profiles"):
        create_profile("chromium", "x")
    with pytest.raises(EngineError, match="unknown browser"):
        create_profile("nope", "x")


def test_list_profiles_adspower_and_gaps(monkeypatch):
    from nomorals.browser.engines import list_profiles

    routes = {("GET", "/api/v1/user/list"): lambda h: (200, {
        "code": 0, "msg": "success",
        "data": {"list": [
            {"id": "u1", "name": "one"},
            {"id": "u2", "name": "two"},
            {"id": "", "name": "nameless"},
        ]}})}
    with _FakeVendor(routes) as fake:
        monkeypatch.setenv("ADSPOWER_LOCAL_BASE", fake.base)
        monkeypatch.setenv("ADSPOWER_API_KEY", "k")
        rows = list_profiles("adspower")
        assert rows == [{"id": "u1", "name": "one"},
                        {"id": "u2", "name": "two"}]
    with pytest.raises(EngineError, match="no verified"):
        list_profiles("octo")
    with pytest.raises(EngineError, match="no verified"):
        list_profiles("dolphin")
