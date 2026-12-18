"""Node transport tests for the browser takeover (2026-12-01).

The live view moved from a Python poll-a-JPEG server to a Node
process streaming CDP screencast (``nomorals/browser/takeover-node/
server.js``). Python still owns grants, tokens, expiry, supersede,
hand-back, audit and the HANDED pause; Node validates every request
against the manager's loopback control endpoint and never mints or
stores grants.

Retired pins (old Python server): 146 (frame throttle — a stream
has no poll interval) and 602 (frame_for — no per-second
screenshots); the "no frame faked" rule now reads as a live 502
from the Node frame stream when the tab has no CDP endpoint.

The live-session test at the bottom is the acceptance proof: a
real browser, a real stream, real input round-trips by page-state
read-back. It needs Playwright + Chromium and is skipped when the
engine is not installed.
"""
from __future__ import annotations

import json
import socket
import threading
import time
import urllib.error
import urllib.request
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from nomorals.browser.takeover import (
    TakeoverConfig,
    TakeoverManager,
    TakeoverTabAdapter,
)

# -- fakes ---------------------------------------------------------------------

class NoCdpTab(TakeoverTabAdapter):
    """A tab with no CDP endpoint: the stream must 502 honestly,
    never fake a frame."""

    def __init__(self, url: str = "https://example.test/") -> None:
        self._url = url
        self.clicks: list[tuple[float, float]] = []
        self.typed: list[str] = []
        self.keys: list[str] = []

    @property
    def url(self) -> str:
        return self._url

    @property
    def title(self) -> str:
        return "Example"

    @property
    def cdp_http_url(self) -> str:
        return ""

    def html(self) -> str:
        return "<html><body>fake</body></html>"

    def reload(self) -> None:
        pass

    def screenshot_png(self) -> bytes:
        return b"\x89PNG\r\n\x1a\nfake-png"

    def click_norm(self, x: float, y: float) -> None:
        self.clicks.append((x, y))

    def type_text(self, text: str) -> None:
        self.typed.append(text)

    def press_key(self, key: str) -> None:
        self.keys.append(key)

    def scroll_norm(self, dx: float, dy: float) -> None:
        pass


def _mgr(**cfg):
    return TakeoverManager(TakeoverConfig(bind_host="127.0.0.1", port=0,
                                          no_public_base="warn", **cfg))


def _grant(mgr, tab=None, **kw):
    return mgr.request_takeover(
        session_id=kw.pop("session_id", "s-node"),
        url=(tab.url if tab is not None else "https://example.test/"),
        task_label="t", signal_kind="cloudflare-challenge",
        attempts=[], resume_state={}, tab=tab, owner_chat="owner-1",
        **kw)


def _http(method, url, body=None, headers=None, timeout=10):
    """(status, headers-dict, body-bytes); HTTP errors included."""
    data = None
    hdrs = dict(headers or {})
    if body is not None:
        data = (body if isinstance(body, bytes)
                else json.dumps(body).encode())
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, method=method,
                                 headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read()


# -- spawn / lifecycle ---------------------------------------------------------

def test_node_server_spawns_and_reports_ready():
    mgr = _mgr()
    try:
        first = mgr.ensure_server()
        assert mgr.ensure_server() is first  # started once
        url = mgr.server_url
        assert url.startswith("http://127.0.0.1:")
        status, _headers, _body = _http("GET", url + "/health")
        assert status == 200
    finally:
        proc = first._proc
        mgr.shutdown()
    assert mgr._server is None
    assert proc is not None and proc.poll() is not None  # really dead


def test_node_missing_is_an_honest_error():
    mgr = _mgr(node_bin="definitely-not-node-xyz")
    try:
        with pytest.raises(RuntimeError, match="Node.js"):
            mgr.ensure_server()
    finally:
        mgr.shutdown()


def test_node_never_logs_the_token():
    mgr = _mgr()
    try:
        grant = _grant(mgr, NoCdpTab())
        mgr.ensure_server()
        _http("GET", grant.url)
        _http("GET", grant.url + "/frame")
        _http("POST", grant.url + "/done", {"note": "done"})
        tail = mgr._server.stderr_tail()
        assert all(grant.token not in line for line in tail)
    finally:
        mgr.shutdown()


# -- routes: token gating + the no-CDP 502 -------------------------------------

def test_routes_need_token_and_gate_on_cdp():
    mgr = _mgr()
    try:
        tab = NoCdpTab()
        grant = _grant(mgr, tab)
        base = mgr.server_url
        # No token -> 403, no frame bytes.
        status, _h, body = _http("GET", base + "/takeover/nope/frame")
        assert status == 403
        assert not body.startswith(b"\xff\xd8")
        # Page with token -> 200, same shell + security headers.
        status, headers, body = _http("GET", grant.url)
        assert status == 200
        assert b'<html lang="en">' in body
        assert b'aria-label="Text to send to the browser"' in body
        assert "frame-ancestors 'none'" in \
            headers["Content-Security-Policy"]
        assert headers["X-Content-Type-Options"] == "nosniff"
        assert headers["X-Frame-Options"] == "DENY"
        # Frame with token but no CDP -> explicit 502, no frame faked.
        status, _h, body = _http("GET", grant.url + "/frame")
        assert status == 502
        assert b"no frame" in body.lower()
        assert not body.startswith(b"\xff\xd8")
        # Click with token but no live page -> 502, nothing recorded.
        status, _h, _b = _http("POST", grant.url + "/click",
                               {"x": 0.5, "y": 0.25})
        assert status == 502
        assert tab.clicks == []
        # Done marks the grant done; the link dies after.
        status, _h, _b = _http("POST", grant.url + "/done",
                               {"note": "done"})
        assert status == 200
        assert grant.done is True
        status, _h, _b = _http("GET", grant.url)
        assert status == 403
        status, _h, _b = _http("GET", grant.url + "/frame")
        assert status == 403
    finally:
        mgr.shutdown()


def test_superseded_token_serves_nothing():
    mgr = _mgr()
    try:
        first = _grant(mgr, NoCdpTab())
        _grant(mgr, NoCdpTab())  # same session: supersedes the first
        status, _h, _b = _http("GET", first.url)
        assert status == 403
        status, _h, _b = _http("GET", first.url + "/frame")
        assert status == 403
    finally:
        mgr.shutdown()


def test_expired_token_serves_nothing():
    now = [time.time()]
    mgr = TakeoverManager(TakeoverConfig(bind_host="127.0.0.1", port=0,
                                         link_ttl_s=60, no_public_base="warn"),
                          clock=lambda: now[0])
    try:
        grant = _grant(mgr, NoCdpTab())
        mgr.ensure_server()
        status, _h, _b = _http("GET", grant.url)
        assert status == 200  # honest control: alive now
        now[0] += 61  # past the link TTL
        status, _h, body = _http("GET", grant.url)
        assert status == 403
        status, _h, body = _http("GET", grant.url + "/frame")
        assert status == 403
        assert not body.startswith(b"\xff\xd8")
    finally:
        mgr.shutdown()


# -- control endpoint ----------------------------------------------------------

def test_control_verdict_shapes():
    mgr = _mgr()
    try:
        tab = NoCdpTab()
        grant = _grant(mgr, tab)
        verdict = mgr.control_verdict(grant.token)
        assert verdict["valid"] is True
        assert verdict["tab_url"] == tab.url
        assert verdict["cdp_http_url"] == ""  # no CDP: honest empty
        assert verdict["token_hash_prefix"] == grant.token_hash[:8]
        assert verdict["expires_at"] == grant.expires_at
        assert mgr.control_verdict("nope")["valid"] is False
        assert mgr.control_verdict("")["valid"] is False
    finally:
        mgr.shutdown()


def test_control_rejects_wrong_secret():
    mgr = _mgr()
    try:
        grant = _grant(mgr, NoCdpTab())
        mgr.ensure_server()
        status, _h, _b = _http(
            "POST", mgr._control_url + "/validate",
            {"token": grant.token},
            headers={"X-Takeover-Control": "wrong-secret"})
        assert status == 403
        status, _h, body = _http(
            "POST", mgr._control_url + "/validate",
            {"token": grant.token},
            headers={"X-Takeover-Control": mgr._control_secret})
        assert status == 200
        assert json.loads(body)["valid"] is True
    finally:
        mgr.shutdown()


# -- CDP port on the browser launches ------------------------------------------

def test_rendered_tab_launches_with_cdp_port():
    pytest.importorskip("playwright.sync_api")
    from playwright.sync_api import sync_playwright

    from nomorals.browser.service import RenderedTab

    with sync_playwright() as playwright:
        tab = RenderedTab("t1", "s1", "/tmp/takeover-node-state.json",
                          playwright)
        try:
            tab._ensure_page()
            cdp = tab.cdp_http_url
            assert cdp.startswith("http://127.0.0.1:")
            status, _h, body = _http("GET", cdp + "/json/version")
            assert status == 200
            assert "Browser" in json.loads(body)
        finally:
            if tab._browser is not None:
                tab._browser.close()


def test_nav_session_launches_with_cdp_port():
    pytest.importorskip("playwright")
    from nomorals.social.chat.webnav import NavSession

    with NavSession(profile_dir=None) as session:
        cdp = session.cdp_http_url
        assert cdp.startswith("http://127.0.0.1:")
        status, _h, body = _http("GET", cdp + "/json/version")
        assert status == 200
        assert "Browser" in json.loads(body)


# -- live session against a real browser ---------------------------------------

_LIVE_HTML = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>takeover live</title><style>
body { height: 2000px; font-family: sans-serif; }
#tick { font-size: 48px; }
#btn { font-size: 32px; padding: 12px 24px; }
#box { width: 600px; height: 300px; font-size: 24px; }
</style></head><body>
<div id="tick">0</div>
<button id="btn" onclick="document.getElementById('out').textContent='clicked'">tap me</button>
<div id="out">not-clicked</div>
<input id="box" value="">
<div id="keys">0</div>
<script>
let n = 0;
setInterval(() => { n += 1; document.getElementById('tick').textContent = String(n); }, 250);
document.getElementById('box').addEventListener('keydown', () => {
  const el = document.getElementById('keys');
  el.textContent = String(Number(el.textContent) + 1);
});
</script></body></html>
"""


class _LivePageHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        body = _LIVE_HTML.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class _LiveTab(TakeoverTabAdapter):
    """The takeover tab protocol over a real Playwright page."""

    def __init__(self, page, cdp_http_url):
        self._page = page
        self._cdp = cdp_http_url

    @property
    def url(self):
        return self._page.url

    @property
    def title(self):
        return self._page.title()

    @property
    def cdp_http_url(self):
        return self._cdp

    def html(self):
        return self._page.content()

    def reload(self):
        self._page.reload()

    def screenshot_png(self):
        return self._page.screenshot()

    def click_norm(self, x, y):
        size = self._page.evaluate(
            "() => ({w: window.innerWidth, h: window.innerHeight})")
        self._page.mouse.click(
            int(size["w"] * max(0.0, min(1.0, x))),
            int(size["h"] * max(0.0, min(1.0, y))))

    def type_text(self, text):
        self._page.keyboard.type(text or "")

    def press_key(self, key):
        self._page.keyboard.press(key or "")

    def scroll_norm(self, dx, dy):
        self._page.mouse.wheel(float(dx or 0.0), float(dy or 0.0))


def _read_mjpeg_frames(url, want, timeout_s=10.0):
    """Read `want` JPEG frames off the MJPEG stream. Returns a list
    of (frame-bytes, arrival-time) pairs."""
    req = urllib.request.Request(url, method="GET")
    got = []
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        assert resp.status == 200
        buf = b""
        deadline = time.monotonic() + timeout_s
        while len(got) < want and time.monotonic() < deadline:
            chunk = resp.read(65536)
            if not chunk:
                break
            buf += chunk
            while True:
                start = buf.find(b"\xff\xd8")
                if start < 0:
                    buf = buf[-2:]
                    break
                end = buf.find(b"\xff\xd9", start + 2)
                if end < 0:
                    buf = buf[start:]
                    break
                got.append((buf[start:end + 2], time.time()))
                buf = buf[end + 2:]
    return got


def test_live_session_round_trip():
    """Acceptance: a real takeover session against a live browser.

    Frame loads on first open, updates sub-second (the ticking
    page yields distinct frames), click/type/key/scroll round-trip
    proven by page-state read-back, hand-back resumes Devon and
    the link dies after.
    """
    pytest.importorskip("playwright.sync_api")
    from playwright.sync_api import sync_playwright
    page_port = _free_port()
    httpd = ThreadingHTTPServer(("127.0.0.1", page_port),
                                _LivePageHandler)
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    page_url = f"http://127.0.0.1:{page_port}/"
    mgr = _mgr()
    browser = None
    try:
        with sync_playwright() as playwright:
            cdp_port = _free_port()
            browser = playwright.chromium.launch(
                headless=True,
                args=[f"--remote-debugging-port={cdp_port}"])
            page = browser.new_page(viewport={"width": 800,
                                              "height": 600})
            page.goto(page_url)
            page.wait_for_timeout(500)
            tab = _LiveTab(page, f"http://127.0.0.1:{cdp_port}")
            grant = _grant(mgr, tab)
            # Frame loads on first open, updates sub-second: the
            # tick changes every 250ms, so a live stream yields a
            # differing frame within ~2s; identical frames would
            # mean a stale stream. Read until a differing pair
            # arrives (frames inside one tick window may match).
            got = _read_mjpeg_frames(grant.url + "/frame", 6,
                                     timeout_s=10.0)
            assert len(got) >= 2, "stream yielded fewer than 2 frames"
            assert all(f.startswith(b"\xff\xd8") for f, _t in got)
            differing_at = None
            for i in range(1, len(got)):
                if got[i][0] != got[i - 1][0]:
                    differing_at = got[i][1] - got[0][1]
                    break
            assert differing_at is not None, \
                "frames are identical: stale stream"
            assert differing_at < 5.0, "frames slower than 5s apart"
            # Sub-second updates: consecutive frames arrive <1s
            # apart once the stream is flowing.
            gaps = [got[i][1] - got[i - 1][1]
                    for i in range(1, len(got))]
            assert min(gaps) < 1.0, "no sub-second frame gap seen"
            # Click the button (center-ish of the 800x600 viewport).
            status, _h, _b = _http("POST", grant.url + "/click",
                                   {"x": 0.15, "y": 0.12})
            assert status == 200
            page.wait_for_timeout(300)
            assert page.evaluate(
                "() => document.getElementById('out').textContent"
                ) == "clicked"
            # Type into the input (click it first to focus).
            status, _h, _b = _http("POST", grant.url + "/click",
                                   {"x": 0.15, "y": 0.35})
            assert status == 200
            status, _h, _b = _http("POST", grant.url + "/type",
                                   {"text": "hello"})
            assert status == 200
            status, _h, _b = _http("POST", grant.url + "/key",
                                   {"key": "Enter"})
            assert status == 200
            page.wait_for_timeout(300)
            assert page.evaluate(
                "() => document.getElementById('box').value") == "hello"
            assert int(page.evaluate(
                "() => document.getElementById('keys').textContent"
                )) >= 1
            # Scroll moves the page.
            status, _h, _b = _http("POST", grant.url + "/scroll",
                                   {"dx": 0, "dy": 400})
            assert status == 200
            page.wait_for_timeout(300)
            assert page.evaluate("() => window.scrollY") > 0
            # Hand-back: Done marks the grant done and the link dies.
            status, _h, _b = _http("POST", grant.url + "/done",
                                   {"note": "done"})
            assert status == 200
            assert grant.done is True
            status, _h, _b = _http("GET", grant.url)
            assert status == 403
            status, _h, _b = _http("GET", grant.url + "/frame")
            assert status == 403
    finally:
        if browser is not None:
            # Playwright stops (and closes the browser) when its
            # `with` block exits, which happens before this
            # `finally` runs — a close here only ever fires on the
            # already-stopped path, so it is best effort.
            with suppress(Exception):
                browser.close()
        httpd.shutdown()
        mgr.shutdown()
