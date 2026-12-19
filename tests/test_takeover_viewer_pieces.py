"""Takeover viewer pieces (2026-12-10).

The mining-notes additions: multi-tab strip, downloads list,
DevTools dock (console / network / evaluate / elements) and
session replay (record once → replay as a named flow), plus the
"Devon's browser" badge. These tests drive the Node routes
against a real Playwright browser and prove each one by
read-back, in the same style as test_takeover_viewer.py.
Skipped when Playwright/Chromium is not installed.
"""
from __future__ import annotations

import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from nomorals.browser.takeover import (
    TakeoverConfig,
    TakeoverManager,
    TakeoverTabAdapter,
)
from tests.test_takeover_node import _LiveTab, _read_mjpeg_frames
from tests.test_takeover_viewer import _free_port, _http, _mgr

_PAGE_A = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>page a</title></head><body>
<h1 id="title">page A</h1>
<p id="body">the quick brown fox</p>
<input id="q" value="">
<a id="go-b" href="/b">go to B</a>
<div id="tick">0</div>
<div style="height:2000px"></div>
<script>
let n = 0;
// The tick changes the DOM every 250ms so the damage-based
// screencast keeps producing frames (console.log alone does
// not repaint, and a static page stalls the MJPEG stream).
setInterval(() => { n += 1; document.getElementById('tick').textContent = String(n); console.log('tick-' + n); }, 250);
</script>
</body></html>
"""

_PAGE_B = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>page b</title></head><body>
<h1 id="title">page B</h1>
<p id="body">jumped over the lazy dog</p>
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
                session_id="user-session-pieces",
                url=page.url, task_label="user session pieces",
                signal_kind="user_session", attempts=[],
                resume_state={"step": 0, "url": page.url,
                              "started_by": "owner",
                              "user_session_id": "pieces"},
                tab=tab, owner_chat="telegram:111")
            yield {"mgr": mgr, "grant": grant, "page": page,
                   "page_url": page_url,
                   "b_url": f"http://127.0.0.1:{page_port}/b"}
    finally:
        httpd.shutdown()
        mgr.shutdown()


def _poll_tabs(grant_url, timeout_s=5.0):
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        status, _h, body = _http("GET", grant_url + "/tabs")
        if status == 200:
            payload = json.loads(body)
            if payload.get("tabs") and any(
                    t.get("active") for t in payload["tabs"]):
                return payload["tabs"]
        time.sleep(0.2)
    return []


def test_viewer_page_has_new_pieces(live):
    status, _h, body = _http("GET", live["grant"].url)
    assert status == 200
    html = body.decode()
    # Multi-tab strip.
    assert 'id="tabs"' in html
    assert "loadTabs()" in html
    assert "switchTab(" in html
    # Downloads / DevTools / Record / Flows.
    assert "Downloads" in html
    assert "DevTools" in html
    assert "Record" in html
    assert "Flows" in html
    assert 'id="downloadsPanel"' in html
    assert 'id="devtoolsPanel"' in html
    assert 'id="flowsPanel"' in html
    assert "loadDownloads()" in html
    assert "runEval()" in html
    assert "saveFlow()" in html
    # Devon's browser badge (whose browser this is).
    assert 'id="ownerBadge"' in html
    assert "Devon's browser" in html
    # The existing controls are still there.
    assert 'aria-label="Address bar"' in html
    assert "Screenshot" in html
    assert "Page text" in html
    assert "Hand to Devon" in html


def test_viewer_state_reports_browser_owner(live):
    mgr = live["mgr"]
    page = live["page"]
    grant = mgr.request_takeover(
        session_id="user-session-pieces-devon",
        url=page.url, task_label="user session pieces (Devon's browser)",
        signal_kind="user_session", attempts=[],
        resume_state={"step": 0, "url": page.url,
                      "started_by": "owner",
                      "user_session_id": "pieces-devon",
                      "browser": "devon",
                      "profile_id": "devon-main"},
        tab=live["grant"].tab, owner_chat="telegram:111")
    status, _h, body = _http("GET", grant.url + "/state")
    assert status == 200
    state = json.loads(body)
    assert state["browser"] == "devon"
    assert state["browserOwner"] == "devon"
    status, _h, body = _http("GET", live["grant"].url + "/state")
    assert json.loads(body)["browserOwner"] == "owner"


def test_viewer_tabs_new_switch_close(live):
    grant = live["grant"]
    # Trigger the eager attach, then wait for the active tab.
    _http("GET", grant.url)
    tabs = _poll_tabs(grant.url)
    assert len(tabs) == 1
    assert tabs[0]["active"] is True
    assert tabs[0]["url"] == live["page_url"]
    first_id = tabs[0]["id"]
    # New tab.
    status, _h, body = _http("POST", grant.url + "/tab",
                             {"action": "new", "url": "about:blank"})
    assert status == 200
    assert json.loads(body)["ok"] is True
    tabs = _poll_tabs(grant.url)
    assert len(tabs) == 2
    active = [t for t in tabs if t["active"]]
    assert len(active) == 1
    assert active[0]["url"] == "about:blank"
    new_id = active[0]["id"]
    # Switch back to the first tab.
    status, _h, body = _http("POST", grant.url + "/tab",
                             {"action": "switch", "targetId": first_id})
    assert status == 200
    tabs = _poll_tabs(grant.url)
    active = [t for t in tabs if t["active"]]
    assert [t["id"] for t in active] == [first_id]
    # The stream survives the switches: frames still flow.
    got = _read_mjpeg_frames(grant.url + "/frame", 2, timeout_s=10.0)
    assert len(got) >= 1
    assert all(f.startswith(b"\xff\xd8") for f, _t in got)
    # Close the new tab.
    status, _h, body = _http("POST", grant.url + "/tab",
                             {"action": "close", "targetId": new_id})
    assert status == 200
    tabs = _poll_tabs(grant.url)
    assert len(tabs) == 1
    assert tabs[0]["id"] == first_id


def test_viewer_devtools_console_network_eval_elements(live):
    grant = live["grant"]
    page = live["page"]
    _http("GET", grant.url)  # eager attach (enables the domains)
    page.wait_for_timeout(1500)
    # Console: the page logs a tick every second after attach.
    deadline = time.monotonic() + 5
    seen = ""
    while time.monotonic() < deadline:
        status, _h, body = _http("GET", grant.url + "/console")
        assert status == 200
        entries = json.loads(body).get("entries") or []
        seen = " ".join(e.get("text", "") for e in entries)
        if "tick-" in seen:
            break
        time.sleep(0.3)
    assert "tick-" in seen
    # Evaluate: read the title, then an error honestly reported.
    status, _h, body = _http("POST", grant.url + "/eval",
                             {"expression": "document.title"})
    assert status == 200
    out = json.loads(body)
    assert out["ok"] is True
    assert out["result"] == "page a"
    status, _h, body = _http("POST", grant.url + "/eval",
                             {"expression": "throw new Error('boom')"})
    assert status == 200
    out = json.loads(body)
    assert out["ok"] is False
    assert "boom" in out["error"]
    # Network: navigate through the viewer, then the request shows.
    status, _h, _b = _http("POST", grant.url + "/navigate",
                           {"url": live["b_url"]})
    assert status == 200
    page.wait_for_timeout(800)
    status, _h, body = _http("GET", grant.url + "/network")
    assert status == 200
    entries = json.loads(body).get("entries") or []
    assert any(e.get("url", "").endswith("/b")
               for e in entries)
    # Elements: a compact DOM outline.
    status, _h, body = _http("GET", grant.url + "/elements")
    assert status == 200
    outline = json.loads(body).get("outline") or ""
    assert "h1" in outline
    assert "body" in outline


def test_viewer_downloads_route_and_file_serve(live, tmp_path):
    mgr = live["mgr"]
    grant = live["grant"]
    # Unwired first: an honest error, never a faked list.
    mgr.downloads_handler = None
    status, _h, body = _http("GET", grant.url + "/downloads")
    assert status == 200
    assert json.loads(body)["ok"] is False
    assert "not wired" in json.loads(body)["error"]
    # Wired: one file in a real dir, served by name.
    (tmp_path / "a.txt").write_text("hello-download")
    mgr.downloads_handler = lambda g: {
        "ok": True,
        "downloads": [{"name": "a.txt", "filename": "a.txt",
                       "size": 14, "category": "documents",
                       "started_at": 1000.0, "url": ""}],
        "downloads_dir": str(tmp_path)}
    status, _h, body = _http("GET", grant.url + "/downloads")
    assert status == 200
    payload = json.loads(body)
    assert payload["ok"] is True
    assert payload["downloads"][0]["name"] == "a.txt"
    status, _h, body = _http("GET", grant.url + "/download/a.txt")
    assert status == 200
    assert body == b"hello-download"
    # Missing file: 404. Traversal: the WHATWG URL parser
    # normalises a bare ".." (or "%2E%2E") away before routing,
    # so the request never reaches the download handler — those
    # shapes cannot prove the guard. Prove it instead with an
    # encoded traversal against a real file that lives OUTSIDE
    # the downloads dir: the guard confines the name to the dir
    # (basename), so the outside file is never served — 404.
    status, _h, _b = _http("GET", grant.url + "/download/missing.txt")
    assert status == 404
    (tmp_path.parent / "outside.txt").write_text("outside-secret")
    status, _h, body = _http("GET", grant.url + "/download/..%2Foutside.txt")
    assert status == 404
    assert b"outside-secret" not in body
    status, _h, body = _http("GET", grant.url + "/download/%2E%2E%2Foutside.txt")
    assert status == 404
    assert b"outside-secret" not in body


def test_viewer_record_and_flows(live):
    mgr = live["mgr"]
    grant = live["grant"]
    # Unwired flows first.
    mgr.flows_handler = None
    status, _h, body = _http("GET", grant.url + "/flows")
    assert status == 200
    assert json.loads(body)["ok"] is False
    assert "not wired" in json.loads(body)["error"]
    # Record: navigate + click + type + key become flow steps.
    status, _h, body = _http("POST", grant.url + "/record",
                             {"action": "start"})
    assert status == 200
    assert json.loads(body)["recording"] is True
    status, _h, _b = _http("POST", grant.url + "/navigate",
                           {"url": live["b_url"]})
    assert status == 200
    status, _h, _b = _http("POST", grant.url + "/click",
                           {"x": 0.5, "y": 0.5})
    assert status == 200
    status, _h, _b = _http("POST", grant.url + "/type",
                           {"text": "hello"})
    assert status == 200
    status, _h, _b = _http("POST", grant.url + "/key",
                           {"key": "Enter"})
    assert status == 200
    status, _h, body = _http("POST", grant.url + "/record",
                             {"action": "stop"})
    assert status == 200
    stopped = json.loads(body)
    assert stopped["recording"] is False
    kinds = [s["kind"] for s in stopped["steps"]]
    assert kinds == ["navigate", "click_at", "type", "key"]
    assert stopped["steps"][0]["target"] == live["b_url"]
    # Save passes the recorded steps through to Python.
    seen = {}

    def _flows(g, action, body):
        seen[action] = body
        if action == "save":
            return {"ok": True, "flow": body.get("name"),
                    "steps": len(body.get("steps") or [])}
        if action == "list":
            return {"ok": True, "flows": [
                {"name": "my-flow", "steps": 4,
                 "last_run": {"status": "done", "error": ""}}]}
        if action == "replay":
            return {"ok": True, "flow": body.get("name"),
                    "note": "replaying"}
        return {"ok": False, "error": "unknown"}

    mgr.flows_handler = _flows
    status, _h, body = _http("POST", grant.url + "/flows",
                             {"action": "save", "name": "my-flow"})
    assert status == 200
    saved = json.loads(body)
    assert saved["ok"] is True
    assert saved["steps"] == 4
    assert [s["kind"] for s in seen["save"]["steps"]] == [
        "navigate", "click_at", "type", "key"]
    status, _h, body = _http("GET", grant.url + "/flows")
    assert status == 200
    flows = json.loads(body)["flows"]
    assert [f["name"] for f in flows] == ["my-flow"]
    assert flows[0]["last_run"]["status"] == "done"
    status, _h, body = _http("POST", grant.url + "/flows",
                             {"action": "replay", "name": "my-flow"})
    assert status == 200
    assert json.loads(body)["ok"] is True


def test_viewer_new_routes_need_a_live_token(live):
    grant = live["grant"]
    base = grant.url.rsplit("/takeover/", 1)[0]
    for action in ("tabs", "downloads", "console", "network",
                   "elements", "record", "flows"):
        status, _h, _b = _http("GET", f"{base}/takeover/nope/{action}")
        assert status == 403
    for action in ("tab", "record", "flows", "eval"):
        status, _h, _b = _http("POST", f"{base}/takeover/nope/{action}",
                               {"action": "switch"})
        assert status == 403
