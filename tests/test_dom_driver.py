"""Tests for the unified non-visual DOM driver (``browser/dom_driver.py``).

Unit tests drive a fake tab / a fake Playwright (injected into
``sys.modules`` / via the ``playwright_module=`` seam) — no real
browser. Live tests need a real Chromium and, for the public-page
ones, the sandbox MITM relay: set ``NM_DOM_DRIVER_LIVE=1`` (the
relay proxy is taken from ``NM_DOM_DRIVER_PROXY``, default
``http://127.0.0.1:18080``). Without the env var they skip; without
Playwright they skip via ``importorskip``. No test logs in anywhere.
"""

from __future__ import annotations

import contextlib
import json
import os
import socket
import threading
import types
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from nomorals.browser.agent import Action
from nomorals.browser.dom_driver import (
    DomDriver,
    DomDriverError,
    dom_driver_sync,
)

RELAY_PROXY = os.environ.get("NM_DOM_DRIVER_PROXY", "http://127.0.0.1:18080")
LIVE = bool(os.environ.get("NM_DOM_DRIVER_LIVE"))


def _live_or_skip():
    if not LIVE:
        pytest.skip("live dom-driver proof needs NM_DOM_DRIVER_LIVE=1 (see tests/SKIP_REGISTER.md)")
    pytest.importorskip("playwright.sync_api")


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


# ---------------------------------------------------------------------------
# Fake tab (duck-typed RenderedTab / AttachedPageTab)
# ---------------------------------------------------------------------------

ARIA_TEXT = """- generic "Example"
  - heading "Example Domain" [level=1]
  - link "More information" [ref=e1]
  - textbox "Name" [ref=e2]
  - button "Submit" [ref=e3]
  - checkbox "Agree" [ref=e4]
  - combobox "Size" [ref=e5]
"""

REVEALED_TEXT = ARIA_TEXT + '  - link "Revealed Link" [ref=e6]\n'

LOGIN_TEXT = """- generic "Sign in"
  - textbox "Password" [ref=e1]
  - button "Sign in" [ref=e2]
"""


class FakeTab:
    """A RenderedTab-shaped fake: aria snapshot + tab verbs."""

    def __init__(self, snapshot_text: str = ARIA_TEXT) -> None:
        self._page = None
        self.url = "https://example.com"
        self.title = "Example Domain"
        self.calls: list[tuple] = []
        self.values: dict[str, str] = {}
        self._snapshot_text = snapshot_text
        self._scrolls = 0
        self._wait_timeout = False
        self._added_cookies: list[dict] = []
        self.layout = {"w": 1280, "h": 800, "dpr": 2.0, "scale": 1.0,
                       "href": "https://example.com/"}
        self.occluded = False
        self._refs = {
            "e1": "aria-ref=e1",
            "e2": "aria-ref=e2",
            "e3": "aria-ref=e3",
            "e4": "aria-ref=e4",
            "e5": "aria-ref=e5",
            "e6": "aria-ref=e6",
        }

    # -- reads ---------------------------------------------------------
    def html(self):
        return {
            "url": self.url,
            "title": self.title,
            "html": "<html><head><title>Example Domain</title></head>"
            "<body>Example Domain</body></html>",
        }

    def snapshot(self, max_chars: int = 200000):
        text = self._snapshot_text
        if self._scrolls >= 1 and "Revealed" not in text:
            text = REVEALED_TEXT
        return {"snapshot": text, "refs": dict(self._refs), "source": "aria", "url": self.url}

    def resolve_ref(self, ref: str) -> str:
        key = (ref or "").strip()
        if key.lower().startswith("ref:"):
            key = key[4:]
        return self._refs.get(key, "")

    def _target_selector(self, target: str) -> str:
        return self.resolve_ref(target) or target

    # -- actions --------------------------------------------------------
    def navigate(self, url: str, wait_until: str = "domcontentloaded"):
        if "unreachable.invalid" in url:
            raise RuntimeError("net::ERR_NAME_NOT_RESOLVED")
        self.url = url
        self.calls.append(("navigate", url))

    def click(self, target: str):
        self.calls.append(("click", target))
        return {"ok": True, "target": target, "url": self.url}

    def fill(self, name: str, value: str, **kwargs):
        self.values[name] = value
        self.calls.append(("fill", name, value))
        return {"ok": True, "field": name, "verified": True}

    def select(self, name: str, value: str, **kwargs):
        self.calls.append(("select", name, value))
        return {"ok": True, "field": name, "picked": [value]}

    def check(self, name: str, checked: bool = True, **kwargs):
        self.calls.append(("check", name, checked))
        return {"ok": True, "field": name, "checked": checked}

    def submit(self, target: str = "", **kwargs):
        self.calls.append(("submit", target))
        return {"ok": True, "url": self.url}

    def type_text(self, target: str, text: str):
        self.values[target] = text
        self.calls.append(("type_text", target, text))

    def press(self, key: str, target: str = ""):
        self.calls.append(("press", key, target))
        return {"ok": True, "url": self.url}

    def press_key(self, key: str):
        self.calls.append(("press_key", key))

    def hover(self, target: str):
        self.calls.append(("hover", target))
        return {"ok": True, "target": target}

    def scroll(self, direction: str = "down", pixels: int = 600):
        self._scrolls += 1
        self.calls.append(("scroll", direction, pixels))
        return {"ok": True, "direction": direction}

    def wait_for(self, selector: str = "", *, state: str = "visible", timeout: int = 10000):
        if self._wait_timeout:
            raise TimeoutError("Timeout 10000ms exceeded")
        self.calls.append(("wait_for", selector, state))
        return {"ok": True, "selector": selector, "state": state}

    def wait_for_text(self, text: str = "", timeout: int = 10000):
        self.calls.append(("wait_for_text", text))
        return {"ok": True, "text": text}

    def wait_for_url(self, pattern: str = "", timeout: int = 10000):
        self.calls.append(("wait_for_url", pattern))
        return {"ok": True, "url": self.url}

    def click_at_px(self, x, y):
        self.calls.append(("click_at_px", x, y))

    def evaluate(self, js: str, arg=None):
        self.calls.append(("evaluate", str(js)[:40], arg))
        if "devicePixelRatio" in js:
            page = getattr(self, "_page", None)
            return dict(getattr(page, "layout", self.layout))
        if "elementFromPoint" in js:
            page = getattr(self, "_page", None)
            return {"hit": True,
                    "occluded": getattr(page, "occluded", self.occluded)}
        if "shadowRoot" in js:
            return {
                "elements": [
                    {
                        "ref": "js1",
                        "role": "button",
                        "name": "Shadow Action",
                        "value": "",
                        "checked": False,
                        "disabled": False,
                        "selected": False,
                        "selector": "div#host > button",
                        "frame": [],
                    },
                    {
                        "ref": "js2",
                        "role": "link",
                        "name": "Frame Link",
                        "value": "",
                        "checked": False,
                        "disabled": False,
                        "selected": False,
                        "selector": "a",
                        "frame": ["iframe#frame1"],
                    },
                ],
                "skipped": 0,
            }
        if "kind === 'tables'" in js:
            return [
                {
                    "caption": "",
                    "headers": ["Company", "Contact"],
                    "rows": [["Acme", "Ada"], ["Globex", "Bob"]],
                }
            ]
        return None

    def back(self):
        self.calls.append(("back",))
        return {"ok": True, "url": self.url}

    def forward(self):
        self.calls.append(("forward",))
        return {"ok": True, "url": self.url}

    def reload(self):
        self.calls.append(("reload",))
        return {"ok": True, "url": self.url}

    def element_box(self, selector: str):
        return {"x": 10.0, "y": 20.0, "width": 100.0, "height": 40.0}

    def cookies(self):
        return [
            {
                "name": "s",
                "value": "1",
                "domain": "example.com",
                "path": "/",
                "secure": False,
                "expires": -1,
                "http_only": False,
            }
        ]

    def storage_state(self):
        return {"cookies": self.cookies(), "origins": []}

    def add_cookies(self, cookies):
        self._added_cookies.extend(list(cookies or []))
        return {"ok": True, "added": len(cookies or [])}

    def extract(self, target: str = "", kind: str = ""):
        return {"kind": kind, "items": [], "count": 0}


# ---------------------------------------------------------------------------
# Fake Playwright (fresh-launch path)
# ---------------------------------------------------------------------------

AX_NODES = [
    {
        "nodeId": "1",
        "ignored": False,
        "role": {"type": "role", "value": "generic"},
        "name": {"type": "string", "value": ""},
        "childIds": ["2", "3"],
    },
    {
        "nodeId": "2",
        "ignored": False,
        "role": {"type": "role", "value": "button"},
        "name": {"type": "string", "value": "Search"},
        "childIds": [],
        "backendDOMNodeId": 10,
    },
    {
        "nodeId": "3",
        "ignored": False,
        "role": {"type": "role", "value": "textbox"},
        "name": {"type": "string", "value": "Name"},
        "value": {"type": "string", "value": "Ada"},
        "childIds": [],
        "backendDOMNodeId": 11,
    },
]

DOM_DOCUMENT = {
    "nodeId": 1,
    "backendNodeId": 1,
    "nodeType": 9,
    "nodeName": "#document",
    "children": [
        {
            "nodeId": 2,
            "backendNodeId": 2,
            "nodeType": 1,
            "nodeName": "HTML",
            "attributes": [],
            "children": [
                {
                    "nodeId": 3,
                    "backendNodeId": 3,
                    "nodeType": 1,
                    "nodeName": "BODY",
                    "attributes": [],
                    "children": [
                        {
                            "nodeId": 4,
                            "backendNodeId": 10,
                            "nodeType": 1,
                            "nodeName": "BUTTON",
                            "attributes": [],
                            "children": [],
                        },
                        {
                            "nodeId": 5,
                            "backendNodeId": 11,
                            "nodeType": 1,
                            "nodeName": "INPUT",
                            "attributes": ["type", "text"],
                            "children": [],
                        },
                    ],
                },
            ],
        },
    ],
}


class _FakeCDPSession:
    def __init__(self, page=None):
        self._page = page

    def send(self, method, params=None):
        if method == "Accessibility.getFullAXTree":
            nodes = getattr(self._page, "ax_nodes", AX_NODES)
            return {"nodes": nodes}
        if method == "DOM.getDocument":
            return {"root": DOM_DOCUMENT}
        raise RuntimeError(f"unknown CDP method {method}")


class _FakeKeyboard:
    def __init__(self, page):
        self._page = page

    def press(self, key):
        self._page.calls.append(("keyboard.press", key))

    def type(self, text):
        self._page.calls.append(("keyboard.type", text))


class _FakeMouse:
    def __init__(self, page):
        self._page = page

    def wheel(self, dx, dy):
        self._page.calls.append(("mouse.wheel", dx, dy))

    def click(self, x, y):
        self._page.calls.append(("mouse.click", x, y))

    def move(self, x, y):
        self._page.calls.append(("mouse.move", x, y))

    def down(self):
        self._page.calls.append(("mouse.down",))

    def up(self):
        self._page.calls.append(("mouse.up",))


class _FakeLocator:
    def __init__(self, page, selector):
        self._page = page
        self.selector = selector

    def aria_snapshot(self, mode="ai"):
        return ARIA_TEXT

    def bounding_box(self):
        return {"x": 10.0, "y": 20.0, "width": 100.0, "height": 40.0}

    def evaluate(self, js, arg=None):
        self._page.calls.append(("locator.evaluate", self.selector, arg))
        if "elementFromPoint" in js:
            self._page.hit_args = arg
            return {"hit": True, "occluded": self._page.occluded}
        if "getBoundingClientRect" in js:
            return {"x": 10.0, "y": 5.0}
        return None

    def click(self):
        self._page.calls.append(("locator.click", self.selector))

    def fill(self, value):
        self._page.calls.append(("locator.fill", self.selector, value))
        self._page.values[self.selector] = value

    def select_option(self, value=None, label=None):
        self._page.calls.append(("locator.select_option", self.selector, value, label))
        return [value or label or ""]

    def check(self):
        self._page.calls.append(("locator.check", self.selector))

    def uncheck(self):
        self._page.calls.append(("locator.uncheck", self.selector))

    def hover(self):
        self._page.calls.append(("locator.hover", self.selector))

    def press(self, key):
        self._page.calls.append(("locator.press", self.selector, key))

    def input_value(self):
        return self._page.values.get(self.selector, "")

    def wait_for(self, timeout=None):
        self._page.calls.append(("locator.wait_for", self.selector))


class _FakePage:
    def __init__(self, context):
        self.context = context
        self.url = "https://example.com"
        self.calls: list[tuple] = []
        self.values: dict[str, str] = {}
        self.keyboard = _FakeKeyboard(self)
        self.mouse = _FakeMouse(self)
        self.viewport_size = {"width": 1280, "height": 800}
        self._goto_error: Exception | None = None
        self.layout = {"w": 1280, "h": 800, "dpr": 2.0, "scale": 1.0,
                       "href": "https://example.com/"}
        self.occluded = False
        self.hit_args = None
        self.ax_nodes = json.loads(json.dumps(AX_NODES))

    def title(self):
        return "Example Domain"

    def content(self):
        return "<html><head><title>Example Domain</title></head><body>Example Domain</body></html>"

    def goto(self, url, wait_until="domcontentloaded", timeout=30000):
        if self._goto_error is not None:
            raise self._goto_error
        if "unreachable.invalid" in url:
            raise RuntimeError("net::ERR_NAME_NOT_RESOLVED")
        self.url = url
        self.calls.append(("goto", url))

    def go_back(self):
        self.calls.append(("go_back",))

    def go_forward(self):
        self.calls.append(("go_forward",))

    def reload(self, wait_until="domcontentloaded"):
        self.calls.append(("reload",))

    def locator(self, selector):
        return _FakeLocator(self, selector)

    def frame_locator(self, selector):
        return _FakeFrameLocator(self, selector)

    def evaluate(self, js, arg=None):
        self.calls.append(("evaluate", str(js)[:40], arg))
        if "devicePixelRatio" in js:
            return dict(self.layout)
        if "shadowRoot" in js:
            return {"elements": [], "skipped": 0}
        if "kind === 'tables'" in js:
            return [{"caption": "", "headers": ["Company"], "rows": [["Acme"]]}]
        return None

    def wait_for_selector(self, selector, state="visible", timeout=10000):
        if "never-appears" in selector:
            raise TimeoutError("Timeout 10000ms exceeded")
        self.calls.append(("wait_for_selector", selector, state))

    def wait_for_url(self, pattern, timeout=10000):
        self.calls.append(("wait_for_url", str(pattern)))

    def wait_for_load_state(self, state="load", timeout=15000):
        self.calls.append(("wait_for_load_state", state))

    def get_by_text(self, text):
        return _FakeTextLocator(self, text)


class _FakeFrameLocator:
    def __init__(self, page, selector):
        self._page = page
        self.selector = selector

    def frame_locator(self, selector):
        return _FakeFrameLocator(self._page, f"{self.selector} >> {selector}")

    def locator(self, selector):
        return _FakeLocator(self._page, f"{self.selector} >> {selector}")


class _FakeTextLocator:
    def __init__(self, page, text):
        self._page = page
        self.first = self

    def wait_for(self, timeout=None):
        self._page.calls.append(("text.wait_for", timeout))


class _FakeContext:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self._cookies = [
            {
                "name": "s",
                "value": "1",
                "domain": "example.com",
                "path": "/",
                "httpOnly": False,
                "secure": False,
                "sameSite": "Lax",
            }
        ]

    def new_page(self):
        page = _FakePage(self)
        self.page = page
        return page

    def new_cdp_session(self, page):
        return _FakeCDPSession(page)

    def storage_state(self):
        return {"cookies": list(self._cookies), "origins": []}

    def add_cookies(self, cookies):
        self._cookies.extend(list(cookies or []))

    def close(self):
        pass


class _FakeChromium:
    def __init__(self):
        self.launch_kwargs: dict = {}

    def launch(self, **kwargs):
        self.launch_kwargs = dict(kwargs)
        browser = types.SimpleNamespace()
        browser.new_context = lambda **ck: _FakeContext(**ck)
        browser.close = lambda: None
        self.browser = browser
        return browser


class _FakePlaywright:
    def __init__(self):
        self.chromium = _FakeChromium()

    def start(self):
        return self

    def stop(self):
        pass


class _FakeSyncPlaywrightModule:
    def __init__(self):
        self.playwright = _FakePlaywright()

    def sync_playwright(self):
        manager = types.SimpleNamespace()
        manager.start = lambda: self.playwright
        return manager


def _patched_launch(monkeypatch):
    """Patch the launch guard so fake-Playwright tests never touch it."""
    import nomorals.browser.provision as provision

    monkeypatch.setattr(provision, "browser_launch_guard", lambda name: contextlib.nullcontext())


# ---------------------------------------------------------------------------
# Unit tests — structured tree, fallback, shadow / iframe, scroll-reveal
# ---------------------------------------------------------------------------


def test_structured_ax_tree_read(monkeypatch):
    """CDP Accessibility.getFullAXTree + DOM.getDocument -> TextNodes
    with role, name, value and stable ax: refs (census gap 3)."""
    _patched_launch(monkeypatch)
    module = _FakeSyncPlaywrightModule()
    driver = DomDriver(playwright_module=module)
    try:
        observed = driver.observe()
        assert observed["source"] == "ax"
        assert observed["node_count"] >= 2
        assert observed["actionable_count"] >= 2
        names = [n.name for n in driver._last_nodes]
        assert "Search" in names and "Name" in names
        textbox = [n for n in driver._last_nodes if n.role == "textbox"][0]
        assert textbox.value == "Ada"
        assert textbox.ref == "ax3"
        assert "ax2" in observed["refs"] and "ax3" in observed["refs"]
    finally:
        driver.close()


def test_ax_ref_click_uses_dom_selector(monkeypatch):
    """An AX ref resolves through the DOM-computed CSS selector and
    clicks the locator (no tab ref map involved)."""
    _patched_launch(monkeypatch)
    driver = DomDriver(playwright_module=_FakeSyncPlaywrightModule())
    try:
        driver.observe()
        result = driver.click("ref:ax2")
        assert result["ok"] is True
        assert result["via"] == "locator"
        page = driver._page
        assert ("locator.click", "html > body > button") in page.calls
    finally:
        driver.close()


def test_aria_text_fallback():
    """No CDP session -> the tab's aria-snapshot text, parsed by
    navigator.observe_text (the RenderedTab.snapshot path)."""
    driver = DomDriver(tab=FakeTab())
    observed = driver.observe()
    # The shadow/iframe walker merges alongside the aria tree here
    # (the fake tab's walker reports nodes), so the source reads
    # "aria+js" — the tree itself still comes from the aria text.
    assert observed["source"] == "aria+js"
    # 7 aria nodes + 2 walker nodes (shadow button, iframe link).
    assert observed["node_count"] == 9
    assert observed["actionable_count"] == 7
    assert "More information" in observed["text"]
    assert "e1" in observed["refs"]


def test_shadow_dom_piercing():
    """The shadow/iframe walker merges nodes the aria tree missed:
    a shadow-root button and an iframe link both become findable."""
    driver = DomDriver(tab=FakeTab())
    observed = driver.observe()
    assert observed["source"] == "aria+js"
    names = [n.name for n in driver._last_nodes]
    assert "Shadow Action" in names
    assert "Frame Link" in names
    found = driver.find(name="Shadow Action")
    assert found is not None and found["role"] == "button"


def test_iframe_tree_ref_carries_frame_chain():
    """An iframe ref records its frame chain for frame_locator use."""
    driver = DomDriver(tab=FakeTab())
    driver.observe()
    spec = driver._refs.get("js2")
    assert spec is not None
    assert spec["frame"] == ["iframe#frame1"]
    assert spec["source"] == "js"


def test_scroll_reveal_finds_lazy_control():
    """Off-screen controls appear after scroll + re-snapshot
    (RenderedTab.scroll reused in the observe step)."""
    tab = FakeTab()
    driver = DomDriver(tab=tab)
    found = driver.find(name="Revealed Link")
    assert found is not None and found["role"] == "link"
    assert tab._scrolls >= 1
    assert ("scroll", "top", 600) in tab.calls or any(
        c[0] == "scroll" and c[1] == "top" for c in tab.calls
    )


def test_observe_scroll_reveal_flag():
    """observe(scroll_reveal=True) grows the tree, then scrolls back."""
    tab = FakeTab()
    driver = DomDriver(tab=tab)
    observed = driver.observe(scroll_reveal=True)
    names = [n.name for n in driver._last_nodes]
    assert "Revealed Link" in names
    assert observed["node_count"] >= 8


# ---------------------------------------------------------------------------
# Unit tests — actions by ref
# ---------------------------------------------------------------------------


def test_click_fill_select_submit_press_by_ref():
    """click / fill / select / submit / press resolve refs through the
    tab's resolve_ref machinery (census: extend, never duplicate)."""
    tab = FakeTab()
    driver = DomDriver(tab=tab)
    assert driver.click("ref:e1")["ok"] is True
    assert ("click", "ref:e1") in tab.calls
    assert driver.fill("ref:e2", "Ada Lovelace")["ok"] is True
    assert tab.values["ref:e2"] == "Ada Lovelace"
    assert driver.select("ref:e5", "large")["ok"] is True
    assert ("select", "ref:e5", "large") in tab.calls
    assert driver.check("ref:e4", True)["ok"] is True
    assert ("check", "ref:e4", True) in tab.calls
    assert driver.uncheck("ref:e4")["ok"] is True
    assert ("check", "ref:e4", False) in tab.calls
    assert driver.submit("ref:e3")["ok"] is True
    assert ("submit", "ref:e3") in tab.calls
    assert driver.press("Enter", "ref:e2")["ok"] is True
    assert ("press", "Enter", "ref:e2") in tab.calls
    assert driver.hover("ref:e1")["ok"] is True
    assert ("hover", "ref:e1") in tab.calls


def test_wait_for_timeout_is_a_coded_error():
    """wait_for on a selector that never appears raises
    DomDriverError('timeout') — never a silent pass."""
    tab = FakeTab()
    tab._wait_timeout = True
    driver = DomDriver(tab=tab)
    with pytest.raises(DomDriverError) as excinfo:
        driver.wait_for("ref:e1", timeout_ms=100)
    assert excinfo.value.code == "timeout"


def test_wait_for_selector_on_raw_page(monkeypatch):
    """wait_for on the fresh-launch path uses page.wait_for_selector."""
    _patched_launch(monkeypatch)
    driver = DomDriver(playwright_module=_FakeSyncPlaywrightModule())
    try:
        assert driver.wait_for("html > body > button")["ok"] is True
        with pytest.raises(DomDriverError) as excinfo:
            driver.wait_for("never-appears", timeout_ms=50)
        assert excinfo.value.code == "timeout"
    finally:
        driver.close()


def test_back_forward_reload():
    tab = FakeTab()
    driver = DomDriver(tab=tab)
    assert driver.back()["ok"] is True
    assert driver.forward()["ok"] is True
    assert driver.reload()["ok"] is True
    assert ("back",) in tab.calls and ("forward",) in tab.calls


def test_evaluate_js():
    tab = FakeTab()
    driver = DomDriver(tab=tab)
    driver.evaluate("() => 1 + 1")
    assert ("evaluate", "() => 1 + 1", None) in tab.calls


def test_extract_tables_from_live_dom(monkeypatch):
    """Structured extraction (a table) comes back as JSON rows."""
    _patched_launch(monkeypatch)
    driver = DomDriver(playwright_module=_FakeSyncPlaywrightModule())
    try:
        out = driver.extract("tables")
        assert out["ok"] is True and out["count"] == 1
        assert out["items"][0]["headers"] == ["Company"]
    finally:
        driver.close()


# ---------------------------------------------------------------------------
# Unit tests — ref -> box, session persistence, proxy, failure modes
# ---------------------------------------------------------------------------


def test_ref_to_box():
    """box_for_ref maps a snapshot ref to a viewport box + centre
    (the Clicky-join bridge; the join itself is NOT built here)."""
    driver = DomDriver(tab=FakeTab())
    driver.observe()
    box = driver.box_for_ref("ref:e3")
    assert box["x"] == 10.0 and box["y"] == 20.0
    assert box["width"] == 100.0 and box["height"] == 40.0
    assert box["center_x"] == 60.0 and box["center_y"] == 40.0
    assert box["visible"] is True
    with pytest.raises(DomDriverError) as excinfo:
        driver.box_for_ref("ref:zzz")
    assert excinfo.value.code == "stale_ref"


def test_session_persist_round_trip(tmp_path):
    """storage_state -> file -> load round-trips cookies; the
    accounts.Session interop round-trips too."""
    tab = FakeTab()
    driver = DomDriver(tab=tab)
    state_path = tmp_path / "state.json"
    saved = driver.save_storage_state(state_path)
    assert saved["ok"] is True and saved["cookies"] == 1
    assert state_path.is_file()
    loaded = json.loads(state_path.read_text(encoding="utf-8"))
    assert loaded["cookies"][0]["name"] == "s"
    result = driver.load_storage_state(state_path)
    assert result["ok"] is True and result["cookies_added"] == 1
    assert len(tab._added_cookies) == 1
    # accounts.Session interop (from/to_storage_state).
    session = driver.export_account_session(service="example", username="ada")
    assert session.cookies.get("s") == "1"
    assert session.metadata.get("imported_from") == "playwright_storage_state"
    result = driver.import_account_session(session)
    assert result["ok"] is True


def test_seed_estate_needs_injected_estate():
    """No estate injected -> an honest ok: False, never a silent
    no-op and never the home estate by default."""
    driver = DomDriver(tab=FakeTab())
    out = driver.seed_estate_cookies("example.com")
    assert out["ok"] is False
    assert "no cookie estate" in out["error"]


def test_seed_estate_cookies_from_injected_estate():
    """An injected estate seeds cookies through add_cookies."""

    class _Estate:
        def cookies_for(self, host="", *, source=""):
            return [
                {
                    "name": "devon",
                    "value": "x",
                    "domain": "example.com",
                    "path": "/",
                    "httpOnly": False,
                    "secure": False,
                    "expires": 0,
                    "sameSite": "Lax",
                }
            ]

    tab = FakeTab()
    driver = DomDriver(tab=tab, cookie_estate=_Estate())
    out = driver.seed_estate_cookies("example.com")
    assert out["ok"] is True and out["cookies_added"] == 1
    assert tab._added_cookies[0]["name"] == "devon"


def test_proxy_config_honored_at_launch(monkeypatch):
    """Fresh launch passes the Playwright proxy dict (with auth) to
    chromium.launch and ignore_https_errors to new_context."""
    _patched_launch(monkeypatch)
    proxy = {"server": "http://127.0.0.1:18080", "username": "u", "password": "p"}
    driver = DomDriver(
        playwright_module=_FakeSyncPlaywrightModule(), proxy=proxy, ignore_https_errors=True
    )
    try:
        chromium = driver._playwright.chromium
        assert chromium.launch_kwargs["proxy"] == proxy
        assert driver._context.kwargs["ignore_https_errors"] is True
        assert driver.proxy == proxy
    finally:
        driver.close()


def test_ca_bundle_recorded_and_default_validation_on(monkeypatch):
    """ignore_https_errors defaults to False (validation stays on);
    a ca_bundle is recorded for the launched browser process."""
    _patched_launch(monkeypatch)
    driver = DomDriver(
        playwright_module=_FakeSyncPlaywrightModule(),
        ca_bundle="/run/hatch/egress-tls/ca-bundle.pem",
    )
    try:
        assert driver.ignore_https_errors is False
        assert driver.ca_bundle.endswith("ca-bundle.pem")
        assert driver._context.kwargs["ignore_https_errors"] is False
    finally:
        driver.close()


def test_failure_modes_unreachable_page_stale_ref_moved_selector(monkeypatch):
    """Unreachable page -> page_load_failed; stale ref -> stale_ref;
    a selector that moved mid-run -> selector_moved."""
    tab = FakeTab()
    driver = DomDriver(tab=tab)
    with pytest.raises(DomDriverError) as excinfo:
        driver.goto("https://unreachable.invalid/")
    assert excinfo.value.code == "page_load_failed"
    with pytest.raises(DomDriverError) as excinfo:
        driver.wait_for("ref:nope")
    assert excinfo.value.code == "stale_ref"
    # Moved selector: the locator path raises a strict-mode error.
    _patched_launch(monkeypatch)
    driver2 = DomDriver(playwright_module=_FakeSyncPlaywrightModule())
    try:
        driver2.observe()
        real_click = _FakeLocator.click

        def _boom(self):
            raise RuntimeError("strict mode violation: locator resolved to 0 elements")

        _FakeLocator.click = _boom
        try:
            with pytest.raises(DomDriverError) as excinfo:
                driver2.click("ref:ax2")
            assert excinfo.value.code == "selector_moved"
        finally:
            _FakeLocator.click = real_click
    finally:
        driver2.close()


def test_login_wall_detected():
    """A password field + a Sign in button reads as a login wall."""
    driver = DomDriver(tab=FakeTab(snapshot_text=LOGIN_TEXT))
    observed = driver.observe()
    assert observed["wall"] == "login_wall"


def test_no_spoofing_by_default():
    """The driver lives on the non-spoofing side of the agent.py
    policy line: no spoof/stealth init script is ever injected, and
    the module says so in its docstring."""
    import nomorals.browser.dom_driver as module

    doc = (module.__doc__ or "").lower()
    assert "injects no stealth init script" in doc
    assert "fingerprint overrides stay off by default" in doc
    assert "not a moral boundary" in doc
    assert "spoof_overrides" not in (module.__doc__ or "")
    driver = DomDriver(tab=FakeTab())
    assert not hasattr(driver, "spoof_init_scripts")
    assert driver.humanize is False


def test_browser_driver_protocol_fetch_act():
    """DomDriver satisfies the BrowserDriver protocol: fetch returns
    a Page with tree fields; act drives Action kinds and re-reads."""
    tab = FakeTab()
    driver = DomDriver(tab=tab)
    page = driver.fetch("https://example.com")
    assert page.url == "https://example.com"
    assert page.tree_nodes and page.tree_text
    assert any(el.get("role") == "link" for el in page.elements)
    after = driver.act(Action(kind="click", target="ref:e1"), page)
    assert after.url == "https://example.com"
    assert ("click", "ref:e1") in tab.calls
    after = driver.act(Action(kind="fill", target="ref:e2", payload={"value": "Ada"}), page)
    assert tab.values["ref:e2"] == "Ada"
    with pytest.raises(DomDriverError):
        driver.act(Action(kind="teleport", target="x"), page)


def test_dom_driver_sync_never_raises():
    """dom_driver_sync returns {"ok": False, ...} dicts, never raises
    — unknown actions, unreachable pages, and stale refs included."""
    out = dom_driver_sync("teleport", tab=FakeTab())
    assert out["ok"] is False and out["code"] == "unsupported"
    out = dom_driver_sync("goto", url="https://unreachable.invalid/", tab=FakeTab())
    assert out["ok"] is False and out["code"] == "page_load_failed"
    out = dom_driver_sync("observe", tab=FakeTab())
    assert out["ok"] is True and out["node_count"] >= 7
    out = dom_driver_sync("box", target="ref:zzz", tab=FakeTab())
    assert out["ok"] is False and out["code"] == "stale_ref"
    out = dom_driver_sync("click", target="ref:e1", tab=FakeTab())
    assert out["ok"] is True


def test_dom_driver_sync_wraps_tab():
    """dom_driver_sync with a tab never closes it (caller owns it)."""
    tab = FakeTab()
    out = dom_driver_sync("fill", target="ref:e2", value="Ada", tab=tab)
    assert out["ok"] is True
    assert tab.values["ref:e2"] == "Ada"


# ---------------------------------------------------------------------------
# Live tests — real Chromium. Env-gated (NM_DOM_DRIVER_LIVE=1).
# ---------------------------------------------------------------------------


def _live_driver():
    return DomDriver(launch=True, proxy={"server": RELAY_PROXY}, ignore_https_errors=True)


def _live_attempts(fn, *, attempts: int = 2):
    """Run a live proof body, retrying once on sandbox-egress
    failures only (``page_load_failed`` / ``timeout``, or a
    navigation that landed on ``chrome-error://``).

    The MITM egress is host-flaky over time (a host that loads one
    minute returns ``ERR_EMPTY_RESPONSE`` the next -- verified with
    curl outside the driver, e.g. iana.org / httpbin.org /
    w3schools.com all 000 while example.com stayed 200). A single
    retry separates a transient route failure from a real driver
    bug, which fails the same way every time. If the route is still
    down after the retry, the test SKIPS with the reason -- a red
    test that only means "the sandbox internet is down" teaches
    nothing, and the proof runs that did pass are recorded in
    docs/BROWSER_NAV_DRIVER.md. Any other failure raises at once.
    """
    last: BaseException | None = None
    for _ in range(max(1, int(attempts))):
        try:
            return fn()
        except DomDriverError as exc:
            last = exc
            if exc.code not in {"page_load_failed", "timeout"}:
                raise
        except AssertionError as exc:
            last = exc
            if "chrome-error" not in str(exc):
                raise
    pytest.skip(
        f"sandbox egress cannot reach the live host right now (retried; last failure: {last})"
    )


def test_live_proxy_moves_traffic():
    """Live proxy proof, self-contained: a real Chromium launched
    through a local forward proxy reaches a local target, and the
    proxy log proves the traffic went through it (house pattern
    from tests/test_browser_proxy_live.py)."""
    pytest.importorskip("playwright.sync_api")

    class _Target(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            body = (
                b"<html><head><title>target</title></head><body><a href='/'>home</a></body></html>"
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    log: list[str] = []

    def _proxy(log):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                log.append(self.path)
                with urllib.request.urlopen(self.path, timeout=10) as resp:
                    body = resp.read()
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        return Handler

    def _serve(handler, port):
        server = ThreadingHTTPServer(("127.0.0.1", port), handler)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server

    target_port = _free_port()
    proxy_port = _free_port()
    target = _serve(_Target, target_port)
    proxy_server = _serve(_proxy(log), proxy_port)
    target_url = f"http://127.0.0.1:{target_port}/"
    try:
        try:
            driver = DomDriver(launch=True, proxy={"server": f"http://127.0.0.1:{proxy_port}"})
        except Exception as exc:  # noqa: BLE001 - no Chromium here
            pytest.skip(f"no Chromium build to launch: {exc}")
        try:
            page = driver.fetch(target_url)
            assert page.title == "target"
            assert log == [target_url]
        finally:
            driver.close()
    finally:
        target.shutdown()
        proxy_server.shutdown()


def test_live_navigate_and_read_content():
    """Live proof: example.com loads and the tree names its content."""
    _live_or_skip()

    def _run():
        driver = _live_driver()
        try:
            page = driver.fetch("https://example.com")
            assert page.title == "Example Domain"
            assert "Example Domain" in page.tree_text
            assert page.tree_nodes
        finally:
            driver.close()

    _live_attempts(_run)


def test_live_follow_link():
    """Live proof: follow the 'Learn more' link by ref to IANA."""
    _live_or_skip()

    def _run():
        driver = _live_driver()
        try:
            driver.fetch("https://example.com")
            found = driver.find(name="Learn more")
            assert found is not None and found["role"] == "link"
            driver.click(f"ref:{found['ref']}")
            assert "iana.org" in driver.url
        finally:
            driver.close()

    _live_attempts(_run)


def test_live_fill_form_httpbin():
    """Live proof: fill a real public form (httpbin) and submit it.

    The fill is proven by read-back (``verified: True``). The submit
    fires the POST and leaves the form page -- in this sandbox the
    egress proxy refuses POSTs (``curl -X POST https://httpbin.org/post``
    returns 000 while GET returns 200), so the result page is
    ``chrome-error://``, not the echo. On a box with direct internet
    the same flow lands on httpbin.org/post echoing the value back
    (see docs/BROWSER_NAV_DRIVER.md, Honest gaps).
    """
    _live_or_skip()

    def _run():
        driver = _live_driver()
        try:
            _fill_and_submit(driver)
        finally:
            driver.close()

    _live_attempts(_run)


def _fill_and_submit(driver):
    driver.goto("https://httpbin.org/forms/post")
    # The field's accessible name is its label ("Customer name:"),
    # not the input's name attribute ("custname").
    found = driver.find(role="textbox", name="Customer name")
    assert found is not None, "custname field not found"
    filled = driver.fill(f"ref:{found['ref']}", "Ada Lovelace")
    assert filled["ok"] is True and filled.get("verified") is True
    form_url = driver.url
    submitted = driver.submit(settle=True)
    assert submitted["ok"] is True
    assert driver.url != form_url


def test_live_extract_table():
    """Live proof: extract a structured table from a real page."""
    _live_or_skip()

    def _run():
        driver = _live_driver()
        try:
            driver.goto("https://www.w3schools.com/html/html_tables.asp")
            out = driver.extract("tables")
            assert out["ok"] is True and out["count"] >= 1
            headers = [h for table in out["items"] for h in table.get("headers", [])]
            assert any(h in {"Company", "Contact", "Country"} for h in headers)
        finally:
            driver.close()

    _live_attempts(_run)


# ---------------------------------------------------------------------------
# Clicky enforcement hooks on the real driver
# ---------------------------------------------------------------------------

def _hooked_driver():
    """DomDriver over a fake tab whose page serves AX + layout + hit."""
    tab = FakeTab()
    page = _FakePage(_FakeContext())
    tab._page = page
    driver = DomDriver(tab=tab)
    driver.observe()
    return driver, tab, page


def test_identity_for_ref_fresh_re_resolve_and_unknown():
    driver, _tab, page = _hooked_driver()
    assert driver.identity_for_ref("ref:ax2") == {
        "role": "button", "name": "Search", "frame": []}
    # Same slot, different element after a re-render: fresh identity.
    page.ax_nodes[1]["name"] = {"type": "string", "value": "Delete"}
    assert driver.identity_for_ref("ax2")["name"] == "Delete"
    assert driver.identity_for_ref("ref:ax99") is None
    with pytest.raises(DomDriverError) as exc:
        driver.identity_for_ref("")
    assert exc.value.code == "bad_input"


def test_layout_epoch_and_dpr_probe_no_href_echo():
    driver, _tab, page = _hooked_driver()
    epoch = driver.layout_epoch()
    assert epoch and driver.device_pixel_ratio() == 2.0
    page.layout["href"] = "https://example.com/?token=SECRETVALUE"
    moved = driver.layout_epoch()
    assert moved != epoch and "SECRETVALUE" not in moved
    page.layout["w"] = 900
    assert driver.layout_epoch() != moved
    page.layout = {"w": "big", "h": 800, "dpr": 2.0, "scale": 1.0,
                   "href": "https://example.com/"}
    assert driver.layout_epoch() is None
    assert driver.device_pixel_ratio() is None


def test_hit_test_clear_occluded_and_frame_offset():
    driver, _tab, page = _hooked_driver()
    assert driver.hit_test(60, 40, "ref:ax2") == {
        "ref": "ax2", "occluded": False}
    page.occluded = True
    assert driver.hit_test(60, 40, "ref:ax2") == {"occluded": True}
    assert driver.hit_test(60, 40, "ref:ax99") == {}
    assert driver.hit_test(60, 40) == {}
    # Frame refs hit-test in frame-local coordinates.
    page.occluded = False
    driver._refs["js2"] = {"selector": "a",
                           "frame": ["iframe#frame1", "iframe#inner"],
                           "source": "js"}
    assert driver.hit_test(60, 40, "ref:js2")["occluded"] is False
    assert page.hit_args == {"x": 40.0, "y": 30.0}
    with pytest.raises(DomDriverError) as exc:
        driver.hit_test("SECRETVALUE", 40, "ref:ax2")
    assert exc.value.code == "bad_input"
    assert "SECRETVALUE" not in str(exc.value)


def test_point_then_clicky_enforced_on_real_driver():
    from nomorals.browser.dom_clicky import click_ref_gated, point_at_ref

    driver, tab, page = _hooked_driver()
    pointed = point_at_ref(driver, "ref:ax2")
    assert pointed["identity"] == {
        "role": "button", "name": "search", "frame": []}
    assert pointed["layout"]["dpr"] == 2.0 and pointed["layout"]["epoch"]
    out = click_ref_gated(
        driver, "ref:ax2", pointed_box=pointed["box"],
        pointed_identity=pointed["identity"],
        pointed_layout=pointed["layout"])
    assert out["ok"] and out["actuated"] is True
    assert ("click_at_px", 60.0, 40.0) in tab.calls

    driver2, tab2, page2 = _hooked_driver()
    pointed2 = point_at_ref(driver2, "ref:ax2")
    page2.occluded = True
    out = click_ref_gated(
        driver2, "ref:ax2", pointed_identity=pointed2["identity"],
        pointed_layout=pointed2["layout"])
    assert out["code"] == "occluded"
    assert not any(c[0] == "click_at_px" for c in tab2.calls)

    driver3, tab3, page3 = _hooked_driver()
    pointed3 = point_at_ref(driver3, "ref:ax2")
    page3.layout["w"] = 900
    out = click_ref_gated(
        driver3, "ref:ax2", pointed_identity=pointed3["identity"],
        pointed_layout=pointed3["layout"])
    assert out["code"] == "stale_layout"
    assert not any(c[0] == "click_at_px" for c in tab3.calls)


def test_dom_driver_sync_point_then_clicky_pointed_kwargs():
    tab = FakeTab()
    page = _FakePage(_FakeContext())
    tab._page = page
    observed = dom_driver_sync("observe", tab=tab)
    assert observed["ok"]
    pointed = dom_driver_sync("point", target="ref:ax2", tab=tab,
                              url="https://example.com")
    assert pointed["ok"] and pointed["identity"]["name"] == "search"
    page.ax_nodes[1]["name"] = {"type": "string", "value": "Delete"}
    out = dom_driver_sync(
        "clicky_click", target="ref:ax2", tab=tab,
        url="https://example.com",
        pointed_box=pointed["box"],
        pointed_identity=pointed["identity"],
        pointed_layout=pointed["layout"])
    assert out["code"] == "identity_changed"
    assert not any(c[0] == "click_at_px" for c in tab.calls)
