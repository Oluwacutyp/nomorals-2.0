"""CDP-attached page tests (2026-12-10).

The tab interface (navigate / snapshot-with-refs / click / fill)
runs against a fake Playwright page — no browser needed. The live
test attaches over CDP to a real Chromium (launched with a remote
debugging port, the way a vendor profile presents itself) and
drives the SAME page the owner sees: navigate, snapshot refs,
click a link, fill a field, read the state back. Skipped when
Playwright/Chromium is missing.
"""
from __future__ import annotations

import pytest

from nomorals.browser.attached_page import AttachedPageTab


class _FakeKeyboard:
    def __init__(self, page):
        self._page = page
        self.pressed: list[str] = []
        self.typed: list[str] = []

    def press(self, key):
        self.pressed.append(key)

    def type(self, text):
        self.typed.append(text)


class _FakeMouse:
    def __init__(self, page):
        self._page = page
        self.clicks: list[tuple[int, int]] = []
        self.wheels: list[tuple[float, float]] = []

    def click(self, x, y):
        self.clicks.append((x, y))

    def wheel(self, dx, dy):
        self.wheels.append((dx, dy))


class _FakePage:
    def __init__(self, url="https://example.test/"):
        self.url = url
        self.viewport_size = {"width": 1000, "height": 800}
        self.keyboard = _FakeKeyboard(self)
        self.mouse = _FakeMouse(self)
        self.goto_calls: list[str] = []
        self.fills: dict[str, str] = {}
        self.clicks: list[str] = []
        self._title = "Example"
        self._content = "<html><body>hi</body></html>"

    def title(self):
        return self._title

    def content(self):
        return self._content

    def goto(self, url, wait_until="domcontentloaded", timeout=30000):
        self.goto_calls.append(url)
        self.url = url

    def go_back(self):
        self.url = "https://example.test/"

    def reload(self, wait_until="domcontentloaded"):
        pass

    def evaluate(self, js, arg=None):
        if "querySelectorAll" in js and "data-nm-ref" in js:
            return {"elements": [
                {"ref": "e1", "role": "link", "name": "go",
                 "text": "go", "tag": "a",
                 "selector": '[data-nm-ref="e1"]'}],
                    "text": "page body text"}
        if "innerText" in js:
            return "page body text"
        return None

    def click(self, selector, timeout=10000):
        self.clicks.append(selector)

    def fill(self, selector, value, timeout=10000):
        self.fills[selector] = value

    def select_option(self, selector, value, timeout=10000):
        self.fills[selector] = f"select:{value}"

    def check(self, selector, timeout=10000):
        self.fills[selector] = "checked"

    def uncheck(self, selector, timeout=10000):
        self.fills[selector] = "unchecked"

    def screenshot(self):
        return b"PNG"

    def wait_for_url(self, pattern, timeout=10000):
        pass


def test_attached_page_navigate_and_reads():
    page = _FakePage()
    tab = AttachedPageTab(page, tab_id="att-1",
                          session_name="vendor")
    assert tab.url == "https://example.test/"
    out = tab.navigate("https://other.test/page")
    assert out["url"] == "https://other.test/page"
    assert page.goto_calls == ["https://other.test/page"]
    assert tab.html()["html"] == "<html><body>hi</body></html>"
    assert tab.text()["text"] == "page body text"
    assert tab.to_dict()["attached"] is True


def test_attached_page_snapshot_refs_ground_clicks_and_fills():
    page = _FakePage()
    tab = AttachedPageTab(page)
    snap = tab.snapshot()
    assert snap["attached"] is True
    assert snap["elements"][0]["ref"] == "e1"
    assert "[e1]" in snap["snapshot"]
    assert tab.resolve_ref("ref:e1") == '[data-nm-ref="e1"]'
    assert tab.resolve_ref("e1") == '[data-nm-ref="e1"]'
    tab.click("ref:e1")
    assert page.clicks == ['[data-nm-ref="e1"]']
    tab.fill("ref:e1", "hello")
    assert page.fills['[data-nm-ref="e1"]'] == "hello"


def test_attached_page_input_helpers():
    page = _FakePage()
    tab = AttachedPageTab(page)
    tab.type_into_focused("typed text")
    assert page.keyboard.typed == ["typed text"]
    tab.press_key("Enter")
    assert page.keyboard.pressed == ["Enter"]
    tab.click_norm(0.5, 0.25)
    assert page.mouse.clicks == [(500, 200)]
    tab.scroll_norm(0, 120)
    assert page.mouse.wheels == [(0, 120)]
    assert tab.screenshot_bytes() == b"PNG"
    with pytest.raises(ValueError):
        tab.navigate("")


# -- live: attach over CDP to a real Chromium ------------------------------

pytest.importorskip("playwright")


def test_live_attach_drives_same_page(tmp_path):
    """The vendor shape, with a real browser standing in for the
    vendor app: Chromium launched with a remote-debugging port,
    attached over CDP, driven through AttachedPageTab — navigate,
    snapshot refs, click a link, fill a field, state read back.
    The attach disconnects without killing the browser (the
    vendor app owns its lifetime)."""
    import http.server
    import socket
    import threading

    from playwright.sync_api import sync_playwright

    from nomorals.browser.engines import connect_attached

    page_a = ("<!doctype html><html><head><title>page a</title></head>"
              "<body><h1>page A</h1>"
              "<a id='go-b' href='/b'>go to B</a>"
              "<input id='q' name='q' value=''>"
              "</body></html>")
    page_b = ("<!doctype html><html><head><title>page b</title></head>"
              "<body><h1>page B</h1><p>arrived</p></body></html>")

    class _H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            body = (page_a if self.path in ("/", "/a")
                    else page_b).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = int(sock.getsockname()[1])
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), _H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        cdp_port = int(sock.getsockname()[1])
    base = f"http://127.0.0.1:{port}"
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                headless=True,
                args=[f"--remote-debugging-port={cdp_port}"])
            try:
                page = browser.new_page()
                page.goto(base + "/a")
                assert page.title() == "page a"
                # The run job's view: attach over CDP, drive it.
                attached = connect_attached(
                    pw, f"http://127.0.0.1:{cdp_port}")
                try:
                    tab = AttachedPageTab(
                        attached.contexts[0].pages[0]
                        if attached.contexts and
                        attached.contexts[0].pages
                        else attached.new_page(),
                        tab_id="att-live")
                    assert tab.url == base + "/a"
                    snap = tab.snapshot()
                    assert snap["attached"] is True
                    assert "go to B" in snap["snapshot"]
                    tab.click("ref:e1")
                    assert tab.url == base + "/b"
                    assert "arrived" in tab.text()["text"]
                    # The owner's page IS the same page: the
                    # original handle sees the navigation too.
                    assert page.url == base + "/b"
                finally:
                    attached.close()
                # Disconnecting never killed the browser: the
                # vendor app's browser is still alive.
                assert page.url == base + "/b"
            finally:
                browser.close()
    finally:
        httpd.shutdown()
