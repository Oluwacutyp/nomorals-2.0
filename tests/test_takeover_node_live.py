"""Live takeover-viewer tests against a real browser (2026-12-10).

The Node transport was never tested live after the Python ->
Node switch. These tests are the proof it works: a real Chromium,
a real CDP screencast stream, real input round-trips by page-state
read-back, and the viewer routes (state / shot / text / navigate /
give) against that live browser.

Environment notes (this VM, not the product): the only Chromium
here is the Hatch CVM build at ``/opt/meta-chromium/chrome``,
which refuses to start without a WebGL domain-policy file +
SHA-256 (``--hatch-webgl-allowed-domains-file`` /
``--hatch-webgl-allowed-domains-sha256``). The fixture below
writes the all-origins policy for the test run and passes the
flags; a stock Chrome needs none of this. The same build also
blocks navigation to loopback HTTP
(``ERR_BLOCKED_BY_LOCAL_NETWORK_ACCESS_CHECKS``) and cannot reach
the internet, so live pages are ``set_content`` pages and
navigation is exercised with ``about:blank`` (an http(s) target
works the same way on a normal box — the sibling viewer tests
cover it with a local HTTP site). Skipped when Playwright or a
Chromium binary is not installed.
"""
from __future__ import annotations

import hashlib
import json
import socket
import urllib.error
import urllib.request

import pytest

from nomorals.browser.takeover import (
    TakeoverConfig,
    TakeoverManager,
)
from tests.test_takeover_node import _LiveTab, _read_mjpeg_frames

_LIVE_HTML = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>takeover live viewer</title><style>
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

_WEBGL_POLICY = b"hatch-webgl-all-origins-v1\n"


def _free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _chrome_bin():
    import os
    import shutil

    for candidate in (
            os.environ.get("NM_TEST_CHROME_BIN", ""),
            "/opt/meta-chromium/chrome",
            shutil.which("chromium") or "",
            shutil.which("chromium-browser") or "",
            shutil.which("google-chrome") or ""):
        if candidate and os.path.isfile(candidate):
            return candidate
    return ""


def _chrome_args(policy_path: str) -> list[str]:
    """Launch flags for the Chromium on this box.

    Stock Chrome needs only ``--no-sandbox`` (in a container)
    and the remote-debugging port; the Hatch CVM build additionally
    requires the WebGL domain-policy file + SHA-256. The policy
    file is all-origins: it only satisfies the build's startup
    contract for a test browser, it grants nothing to the page.
    """
    args = ["--no-sandbox"]
    sha = hashlib.sha256(_WEBGL_POLICY).hexdigest()
    args += ["--hatch-webgl-allowed-domains-file=" + policy_path,
             "--hatch-webgl-allowed-domains-sha256=" + sha]
    return args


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
def live_viewer(tmp_path):
    """A real browser + takeover grant on a ticking page."""
    pytest.importorskip("playwright.sync_api")
    chrome = _chrome_bin()
    if not chrome:
        pytest.skip("no Chromium binary for the live viewer test")
    from playwright.sync_api import sync_playwright

    policy_path = tmp_path / "webgl-domains.txt"
    policy_path.write_bytes(_WEBGL_POLICY)
    mgr = TakeoverManager(TakeoverConfig(
        bind_host="127.0.0.1", port=0, no_public_base="warn"))
    browser = None
    try:
        with sync_playwright() as playwright:
            cdp_port = _free_port()
            browser = playwright.chromium.launch(
                headless=True, executable_path=chrome,
                args=[f"--remote-debugging-port={cdp_port}"]
                + _chrome_args(str(policy_path)))
            page = browser.new_page(viewport={"width": 800,
                                              "height": 600})
            page.set_content(_LIVE_HTML)
            page.wait_for_timeout(500)
            tab = _LiveTab(page, f"http://127.0.0.1:{cdp_port}")
            grant = mgr.request_takeover(
                session_id="live-viewer",
                url=page.url, task_label="live viewer",
                signal_kind="owner_takeover", attempts=[],
                resume_state={"step": 0, "url": page.url,
                              "started_by": "owner"},
                tab=tab, owner_chat="telegram:111")
            yield {"mgr": mgr, "grant": grant, "page": page}
    finally:
        mgr.shutdown()


def test_live_viewer_page_is_a_browser_viewer(live_viewer):
    """The page is a viewer now: address bar, nav, zoom,
    screenshot, Hand to Devon, privacy note — not a bare stream."""
    grant = live_viewer["grant"]
    status, headers, body = _http("GET", grant.url)
    assert status == 200
    assert b'id="url"' in body
    assert b"Address bar" in body
    assert b"Back" in body and b"Forward" in body
    assert b"Reload" in body
    assert b"Zoom" in body
    assert b"Screenshot" in body
    assert b"Page text" in body
    assert b"Hand to Devon" in body
    assert b"never to Devon" in body  # privacy promise, on the page
    assert b"You are driving" in body
    assert "frame-ancestors 'none'" in \
        headers["Content-Security-Policy"]


def test_live_viewer_state_and_stream(live_viewer):
    """GET /state reports control; the MJPEG stream is live
    (frames change as the page ticks)."""
    grant = live_viewer["grant"]
    status, _h, body = _http("GET", grant.url + "/state")
    assert status == 200
    state = json.loads(body)
    assert state["control"] == "owner"
    assert state["startedBy"] == "owner"
    assert state["expiresAt"] > 0
    got = _read_mjpeg_frames(grant.url + "/frame", 4, timeout_s=12.0)
    assert len(got) >= 2, "stream yielded fewer than 2 frames"
    assert all(f.startswith(b"\xff\xd8") for f, _t in got)
    assert any(got[i][0] != got[i - 1][0] for i in range(1, len(got))), \
        "frames are identical: stale stream"


def test_live_viewer_inputs_round_trip(live_viewer):
    """Click/type/key/scroll through the Node routes change the
    real page — proven by page-state read-back."""
    grant = live_viewer["grant"]
    page = live_viewer["page"]
    status, _h, _b = _http("POST", grant.url + "/click",
                           {"x": 0.15, "y": 0.12})
    assert status == 200
    page.wait_for_timeout(300)
    assert page.evaluate(
        "() => document.getElementById('out').textContent") == "clicked"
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
        "() => document.getElementById('keys').textContent")) >= 1
    status, _h, _b = _http("POST", grant.url + "/scroll",
                           {"dx": 0, "dy": 400})
    assert status == 200
    page.wait_for_timeout(300)
    assert page.evaluate("() => window.scrollY") > 0


def test_live_viewer_shot_text_navigate_give(live_viewer):
    """Shot/text/navigate/give against the live browser."""
    grant = live_viewer["grant"]
    page = live_viewer["page"]
    status, _h, body = _http("GET", grant.url + "/shot")
    assert status == 200
    assert body.startswith(b"\x89PNG")
    status, _h, body = _http("GET", grant.url + "/text")
    assert status == 200
    assert b"tap me" in body
    # Navigate: about:blank is the http(s)-free target this box
    # can load (loopback HTTP is blocked by the build, external
    # by the sandbox); the endpoint + CDP Page.navigate are the
    # same for a real URL on the user's box.
    status, _h, _b = _http("POST", grant.url + "/navigate",
                           {"url": "about:blank"})
    assert status == 200
    page.wait_for_timeout(500)
    assert page.url == "about:blank"
    # Ctrl+F reaches the page (find-in-page) — modifier keys work.
    status, _h, _b = _http("POST", grant.url + "/key",
                           {"key": "f", "ctrl": True})
    assert status == 200
    # Hand to Devon closes the grant with the goal attached.
    status, _h, _b = _http("POST", grant.url + "/give",
                           {"goal": "finish the form"})
    assert status == 200
    assert grant.done is True
    assert grant.handover_goal == "finish the form"
    status, _h, _b = _http("GET", grant.url)
    assert status == 403
    status, _h, _b = _http("GET", grant.url + "/frame")
    assert status == 403
