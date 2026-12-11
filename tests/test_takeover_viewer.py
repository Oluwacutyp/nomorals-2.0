"""Takeover viewer tests (2026-12-10).

The takeover page is a real browser viewer now, not a bare stream:
session bar (who holds control, expiry), address bar + back /
forward / reload, zoom, screenshot, page text, find-in-page, and
Hand to Devon. These tests drive the Node routes against a real
Playwright browser and prove each one by page-state read-back.
Skipped when Playwright/Chromium is not installed.
"""
from __future__ import annotations

import json
import socket
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from nomorals.browser.takeover import (
    TakeoverConfig,
    TakeoverManager,
    TakeoverTabAdapter,
)
from tests.test_takeover_node import _LiveTab, _read_mjpeg_frames

_PAGE_A = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>page a</title></head><body>
<h1 id="title">page A</h1>
<p id="body">the quick brown fox</p>
<div id="tick">0</div>
<a id="go-b" href="/b">go to B</a>
<div style="height:2000px"></div>
<script>
let n = 0;
setInterval(() => { n += 1; document.getElementById('tick').textContent = String(n); }, 250);
</script>
</body></html>
"""

_PAGE_B = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>page b</title></head><body>
<h1 id="title">page B</h1>
<p id="body">jumped over the lazy dog</p>
<div id="tick">0</div>
<script>
let n = 0;
setInterval(() => { n += 1; document.getElementById('tick').textContent = String(n); }, 250);
</script>
</body></html>
"""


class _PagesHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        body = (_PAGE_A if self.path in ("/", "/a") else _PAGE_B).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _mgr():
    return TakeoverManager(TakeoverConfig(
        bind_host="127.0.0.1", port=0, no_public_base="warn"))


def _http(method, url, body=None, timeout=10):
    data = None
    hdrs = {}
    if body is not None:
        data = json.dumps(body).encode()
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method,
                                 headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read()


@pytest.fixture()
def live():
    """A real browser + takeover grant on a two-page site."""
    pytest.importorskip("playwright.sync_api")
    from playwright.sync_api import sync_playwright
    page_port = _free_port()
    httpd = ThreadingHTTPServer(("127.0.0.1", page_port),
                                _PagesHandler)
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    page_url = f"http://127.0.0.1:{page_port}/a"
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
            page.wait_for_timeout(400)
            tab = _LiveTab(page, f"http://127.0.0.1:{cdp_port}")
            grant = mgr.request_takeover(
                session_id="user-session-viewer",
                url=page.url, task_label="user session viewer",
                signal_kind="user_session", attempts=[],
                resume_state={"step": 0, "url": page.url,
                              "started_by": "owner",
                              "user_session_id": "viewer"},
                tab=tab, owner_chat="telegram:111")
            yield {"mgr": mgr, "grant": grant, "page": page,
                   "page_url": page_url,
                   "b_url": f"http://127.0.0.1:{page_port}/b"}
    finally:
        httpd.shutdown()
        mgr.shutdown()


def test_viewer_page_is_a_browser_viewer(live):
    status, _h, body = _http("GET", live["grant"].url)
    assert status == 200
    html = body.decode()
    # Session bar: who holds control, expiry.
    assert "Devon Browser" in html
    assert "You are driving" in html
    assert "link expires in" in html
    # Route display: engine + proxy in the session bar.
    assert 'id="route"' in html
    assert '"chromium" + " via "' not in html  # filled from /state, not baked in
    # Address bar + navigation.
    assert 'aria-label="Address bar"' in html
    assert "goNav('back')" in html
    assert "goNav('forward')" in html
    assert "goNav('reload')" in html
    # Toolbar: zoom, screenshot, page text, find.
    assert "Screenshot" in html
    assert "Page text" in html
    assert "Find" in html
    # Agent powers + the privacy promise.
    assert "Hand to Devon" in html
    assert "Done" in html
    assert "goes to the page only" in html
    # The stream is still there.
    assert 'id="frame"' in html


def test_viewer_state_reports_control(live):
    status, _h, body = _http("GET", live["grant"].url + "/state")
    assert status == 200
    state = json.loads(body)
    assert state["control"] == "owner"
    assert state["startedBy"] == "owner"
    assert state["taskLabel"] == "user session viewer"
    assert state["tabUrl"] == live["page_url"]
    assert state["expiresAt"] > 0
    # Route: engine + proxy ride the verdict.
    assert state["browser"] == "chromium"
    assert state["proxy"] == ""
    assert state["proxyLabel"] == ""


def test_viewer_navigate_back_forward_reload(live):
    page = live["page"]
    grant = live["grant"]
    # Navigate to B through the viewer.
    status, _h, _b = _http("POST", grant.url + "/navigate",
                           {"url": live["b_url"]})
    assert status == 200
    page.wait_for_timeout(500)
    assert page.evaluate("() => document.getElementById('title').textContent") == "page B"
    status, _h, body = _http("GET", grant.url + "/state")
    assert json.loads(body)["tabUrl"] == live["b_url"]
    # Back to A.
    status, _h, _b = _http("POST", grant.url + "/back", {})
    assert status == 200
    page.wait_for_timeout(500)
    assert page.evaluate("() => document.getElementById('title').textContent") == "page A"
    # Forward to B again.
    status, _h, _b = _http("POST", grant.url + "/forward", {})
    assert status == 200
    page.wait_for_timeout(500)
    assert page.evaluate("() => document.getElementById('title').textContent") == "page B"
    # Reload keeps us on B.
    status, _h, _b = _http("POST", grant.url + "/reload", {})
    assert status == 200
    page.wait_for_timeout(500)
    assert page.evaluate("() => document.getElementById('title').textContent") == "page B"
    # A bad navigate is refused, not silently swallowed.
    status, _h, _b = _http("POST", grant.url + "/navigate",
                           {"url": "javascript:alert(1)"})
    assert status == 502


def test_viewer_shot_and_text(live):
    grant = live["grant"]
    status, headers, body = _http("GET", grant.url + "/shot")
    assert status == 200
    assert headers.get("Content-Type") == "image/png"
    assert body.startswith(b"\x89PNG")
    status, _h, body = _http("GET", grant.url + "/text")
    assert status == 200
    payload = json.loads(body)
    assert payload["ok"] is True
    assert "quick brown fox" in payload["text"]


def test_viewer_stream_still_flows(live):
    grant = live["grant"]
    got = _read_mjpeg_frames(grant.url + "/frame", 3, timeout_s=10.0)
    assert len(got) >= 2
    assert all(f.startswith(b"\xff\xd8") for f, _t in got)


def test_viewer_key_with_modifier(live):
    # Ctrl+F opens the page's find bar — the key route accepts
    # modifiers now; a plain 200 plus a live page proves the path.
    grant = live["grant"]
    status, _h, _b = _http("POST", grant.url + "/key",
                           {"key": "f", "ctrl": True})
    assert status == 200
    status, _h, body = _http("GET", grant.url + "/state")
    assert status == 200
    assert json.loads(body)["control"] == "owner"


def test_viewer_give_hands_to_devon(live):
    mgr = live["mgr"]
    grant = live["grant"]
    status, _h, _b = _http("POST", grant.url + "/give",
                           {"goal": "find the lazy dog"})
    assert status == 200
    assert grant.handover_goal == "find the lazy dog"
    assert grant.done is True
    # The link dies with the handover.
    assert mgr.validate_token(grant.token) is None
    assert mgr.grant_for_session("user-session-viewer") is None
    status, _h, _b = _http("GET", grant.url)
    assert status == 403


def test_viewer_routes_need_a_live_token(live):
    grant = live["grant"]
    base = grant.url.rsplit("/takeover/", 1)[0]
    for action in ("state", "shot", "text"):
        status, _h, _b = _http("GET", f"{base}/takeover/nope/{action}")
        assert status == 403
    for action in ("navigate", "back", "forward", "reload", "give"):
        status, _h, _b = _http("POST", f"{base}/takeover/nope/{action}",
                               {"url": "https://example.test/"})
        assert status == 403


# -- one-tap switcher (browser / proxy, mid-session) -------------------------

def test_viewer_page_has_switcher(live):
    status, _h, body = _http("GET", live["grant"].url)
    assert status == 200
    html = body.decode()
    assert 'id="switcher"' in html
    assert 'id="browserSel"' in html
    assert 'id="proxySel"' in html
    assert 'id="profileId"' in html
    assert 'id="switchBtn"' in html
    assert 'id="switchStatus"' in html
    assert "applySwitch()" in html
    assert "loadOptions()" in html
    assert "🔀 Switch" in html


def test_viewer_state_reports_profile_id(live):
    mgr = live["mgr"]
    page = live["page"]
    grant = mgr.request_takeover(
        session_id="user-session-viewer-octo",
        url=page.url, task_label="user session viewer octo",
        signal_kind="user_session", attempts=[],
        resume_state={"step": 0, "url": page.url,
                      "started_by": "owner",
                      "user_session_id": "viewer-octo",
                      "browser": "octo",
                      "profile_id": "octo-uuid-1",
                      "proxy": "", "proxy_label": "stored profile proxy"},
        tab=live["grant"].tab, owner_chat="telegram:111")
    status, _h, body = _http("GET", grant.url + "/state")
    assert status == 200
    state = json.loads(body)
    assert state["browser"] == "octo"
    assert state["profileId"] == "octo-uuid-1"
    assert state["proxyLabel"] == "stored profile proxy"


def _options_payload():
    return {
        "ok": True,
        "session": {"id": "viewer", "name": "viewer",
                    "browser": "chromium", "profile_id": "",
                    "proxy": "", "proxy_label": "direct",
                    "url": "http://127.0.0.1/"},
        "engines": [
            {"name": "chromium", "display": "Chromium (Playwright)",
             "available": True, "reason": "Playwright + Chromium present",
             "profile_hint": "no profile",
             "proxy_repoint": "api"},
            {"name": "octo", "display": "Octo Browser",
             "available": False,
             "reason": "Octo Browser is not running on this box",
             "profile_hint": "profile UUID",
             "proxy_repoint": "api"},
        ],
        "proxies": [{"ref": "http://1.2.3.4:8080",
                     "label": "http://1.2.3.4:8080", "country": "DE",
                     "freshness": "checked 10s ago", "latency_ms": 120,
                     "score": 90}],
        "last_used": {"browser": "chromium", "proxy": "",
                      "proxy_label": "direct"},
    }


def test_viewer_options_route(live):
    mgr = live["mgr"]
    mgr.options_handler = lambda grant: _options_payload()
    status, _h, body = _http("GET", live["grant"].url + "/options")
    assert status == 200
    opts = json.loads(body)
    assert opts["ok"] is True
    assert [e["name"] for e in opts["engines"]] == ["chromium", "octo"]
    assert opts["engines"][1]["available"] is False
    assert opts["proxies"][0]["country"] == "DE"
    assert opts["session"]["browser"] == "chromium"


def test_viewer_options_unwired(live):
    mgr = live["mgr"]
    mgr.options_handler = None
    mgr.switch_handler = None
    status, _h, body = _http("GET", live["grant"].url + "/options")
    assert status == 200
    assert json.loads(body)["ok"] is False
    assert "not wired" in json.loads(body)["error"]


def test_viewer_switch_route_redirects(live):
    mgr = live["mgr"]
    seen = {}
    new_url = "http://127.0.0.1:9/takeover/new-token"

    def _switch(grant, body):
        seen.update(body)
        return {"ok": True, "url": new_url}

    mgr.switch_handler = _switch
    status, _h, body = _http(
        "POST", live["grant"].url + "/switch",
        {"browser": "octo", "proxy": "http://1.2.3.4:8080",
         "profile_id": "octo-uuid-1"})
    assert status == 200
    result = json.loads(body)
    assert result["ok"] is True
    assert result["url"] == new_url
    assert seen["browser"] == "octo"
    assert seen["profile_id"] == "octo-uuid-1"


def test_viewer_switch_route_error(live):
    mgr = live["mgr"]
    mgr.switch_handler = lambda grant, body: {
        "ok": False, "error": "the profile would not start"}
    status, _h, body = _http(
        "POST", live["grant"].url + "/switch",
        {"browser": "octo", "profile_id": "octo-uuid-1"})
    assert status == 502
    assert "would not start" in json.loads(body)["error"]


def test_viewer_options_and_switch_need_a_live_token(live):
    grant = live["grant"]
    base = grant.url.rsplit("/takeover/", 1)[0]
    status, _h, _b = _http("GET", f"{base}/takeover/nope/options")
    assert status == 403
    status, _h, _b = _http("POST", f"{base}/takeover/nope/switch",
                           {"browser": "octo"})
    assert status == 403
