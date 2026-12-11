"""Same-tab hand-off tests (2026-12-10).

The lease rules (one holder, handover record, non-holder refused)
run against a fake tab — no browser needed. The live tests open a
real Chromium tab through SharedTab.open, hand it owner -> agent ->
owner, and prove the tab count never grows and the page state
survives the hand-off. Skipped when Playwright/Chromium is missing.
"""
from __future__ import annotations

import contextlib
import threading
import time

import pytest

from nomorals.browser.shared_tab import (
    ControlError,
    SharedTab,
    TabControlLease,
)


class _FakeTab:
    """A tab-like object that records which thread touched it."""

    def __init__(self, url="https://example.test/"):
        self.tab_id = "tab-fake-1"
        self.url = url
        self.title = "Example"
        self._threads: set[str] = set()
        self.closed = False
        self.cookies = {"session": "abc123"}

    def _touch(self):
        self._threads.add(threading.current_thread().name)

    def navigate(self, url):
        self._touch()
        self.url = url
        return {"ok": True, "url": url}

    def html(self):
        self._touch()
        return {"url": self.url, "html": "<b>x</b>"}

    def text(self, max_chars=40000):
        self._touch()
        return {"text": "hello"}

    def click(self, target):
        self._touch()
        return {"ok": True, "clicked": target}

    def snapshot(self):
        self._touch()
        return {"snapshot": "page snapshot"}

    def screenshot_bytes(self):
        self._touch()
        return b"PNG"

    def close(self):
        self._touch()
        self.closed = True


# -- lease -------------------------------------------------------------------

def test_lease_one_holder_and_handover_record():
    lease = TabControlLease(holder="owner", clock=lambda: 1000.0)
    assert lease.holder == "owner"
    # The agent cannot take a lease the owner holds.
    assert lease.acquire("agent", by="agent") is False
    assert lease.holder == "owner"
    # A hand-over is atomic: owner -> agent, one record row.
    assert lease.handover("owner", "agent", by="owner",
                          note="find the login form") is True
    assert lease.holder == "agent"
    # The owner cannot release Devon's lease, nor take it back
    # without her handing it over.
    assert lease.release("owner", by="owner") is False
    assert lease.holder == "agent"
    assert lease.handover("owner", "agent") is False
    assert lease.handover("agent", "owner", by="agent",
                          note="done") is True
    assert lease.holder == "owner"
    assert lease.release("owner", by="owner") is True
    assert lease.holder == "idle"
    rows = lease.handover_log
    assert rows[0]["from"] == "idle" and rows[0]["to"] == "owner"
    assert rows[1]["to"] == "agent"
    assert rows[1]["note"] == "find the login form"
    assert rows[-1]["to"] == "idle"
    with pytest.raises(ControlError):
        lease.require("agent")
    lease.require("idle")


def test_lease_rejects_bad_holders():
    with pytest.raises(ValueError):
        TabControlLease(holder="sideways")
    lease = TabControlLease()
    with pytest.raises(ValueError):
        lease.acquire("idle")
    with pytest.raises(ValueError):
        lease.handover("owner", "sideways")


# -- marshalling --------------------------------------------------------------

def test_shared_tab_calls_run_on_owner_thread():
    tab = _FakeTab()
    shared = SharedTab.wrap(tab)
    try:
        assert shared.url == "https://example.test/"
        assert shared.title == "Example"
        # Reads work while the owner holds the lease.
        assert shared.text()["text"] == "hello"
        assert shared.snapshot()["snapshot"] == "page snapshot"
        # A mutating call while the owner holds the lease is
        # refused — Devon must be handed the tab first.
        with pytest.raises(ControlError):
            shared.navigate("https://other.test/")
        with pytest.raises(ControlError):
            shared.click("submit")
        # Hand it over: owner -> agent, then Devon acts.
        assert shared.acquire_for_agent(by="owner",
                                        note="find the form") is True
        assert shared.lease.holder == "agent"
        assert shared.navigate("https://other.test/")["url"] == \
            "https://other.test/"
        assert shared.url == "https://other.test/"
        # State survived the hand-off: the same tab object, the
        # same cookies — nothing was re-opened.
        assert tab.cookies == {"session": "abc123"}
        assert shared.click("submit")["clicked"] == "submit"
        # Every mutating call ran on the owner thread, never on
        # the caller's thread.
        assert tab._threads == {shared._thread.name}
        # Hand it back: agent -> owner, one atomic hand-over.
        assert shared.release_from_agent(by="agent") is True
        assert shared.lease.holder == "owner"
        with pytest.raises(ControlError):
            shared.navigate("https://third.test/")
        # The handover record shows both directions.
        kinds = [(r["from"], r["to"])
                 for r in shared.lease.handover_log]
        assert ("owner", "agent") in kinds
        assert ("agent", "owner") in kinds
    finally:
        shared.close()
    assert tab.closed is True
    assert tab._threads == {shared._thread.name}
    # Reads after close degrade to "" (the verdict path must never
    # raise); a real call refuses honestly.
    assert shared.url == ""
    with pytest.raises(ControlError):
        shared.call("navigate", "https://x.test/")


def test_shared_tab_park_and_missing_attrs():
    tab = _FakeTab()
    shared = SharedTab.wrap(tab)
    try:
        assert shared.park(by="owner", note="parked") is True
        assert shared.lease.holder == "idle"
        # Reads still work while parked; writes still need a holder.
        assert shared.url == "https://example.test/"
        with pytest.raises(ControlError):
            shared.click("x")
        # A missing attribute is still AttributeError (the
        # takeover adapter probes for optional methods).
        with pytest.raises(AttributeError):
            shared.no_such_method  # noqa: B018
    finally:
        shared.close()


def test_acquire_for_agent_from_idle():
    """A parked (idle) tab can be handed to Devon without an
    owner handover — the owner tapped Done and nobody holds it.
    The hand-back path then moves it agent -> owner, and a second
    acquire from the owner refuses while Devon holds it."""
    tab = _FakeTab()
    shared = SharedTab.wrap(tab)
    try:
        assert shared.lease.holder == "owner"
        assert shared.park(by="owner", note="parked") is True
        assert shared.lease.holder == "idle"
        assert shared.acquire_for_agent(by="owner") is True
        assert shared.lease.holder == "agent"
        # Devon already holds it: a second acquire is a no-op True
        # (idempotent), never a second driver.
        assert shared.acquire_for_agent(by="owner") is False
        assert shared.lease.holder == "agent"
        assert shared.hand_back(by="owner") is True
        assert shared.lease.holder == "owner"
        # The handover record shows the whole trip.
        kinds = [(h["from"], h["to"])
                 for h in shared.lease.handover_log]
        assert ("owner", "idle") in kinds
        assert ("idle", "agent") in kinds
        assert ("agent", "owner") in kinds
    finally:
        shared.close()


def test_shared_tab_reraises_owner_exceptions():
    tab = _FakeTab()
    shared = SharedTab.wrap(tab)
    try:
        with pytest.raises(RuntimeError):
            shared.call(lambda: (_ for _ in ()).throw(
                RuntimeError("boom on the owner thread")))
    finally:
        shared.close()


# -- live: real Chromium, one tab, state preserved ---------------------------

pytest.importorskip("playwright")


def test_live_same_tab_handover_no_second_tab(tmp_path):
    """The acceptance proof: one tab, opened once; Devon drives
    it through the proxy while the owner holds the lease in
    between; the tab count never grows and the page state (URL,
    title, a cookie set by the owner) survives both hand-overs.
    """
    from nomorals.browser.service import BrowserService

    service = BrowserService(data_dir=str(tmp_path / "svc"))
    page_html = ("<!doctype html><html><head><title>live page</title>"
                 "</head><body><h1 id='t'>live</h1></body></html>")
    import http.server
    import socket
    import threading as _th

    class _H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            body = page_html.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = int(sock.getsockname()[1])
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), _H)
    _th.Thread(target=httpd.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{port}/"
    try:
        shared = SharedTab.open(service, "user-live-1", url)
        try:
            assert len(service._rendered_tabs) == 1
            first_id = shared.tab_id
            assert shared.url == url
            assert shared.title == "live page"
            # The owner "earns" state: a cookie set in the page.
            shared.call(lambda: shared._tab._page.evaluate(
                "document.cookie = 'owner-state=kept; path=/'"))
            # Hand to Devon: she drives the SAME tab.
            assert shared.acquire_for_agent(by="owner") is True
            assert shared.navigate(url)["url"] == url
            assert shared.url == url
            assert len(service._rendered_tabs) == 1
            assert shared.tab_id == first_id
            # Her read of the page sees the owner's cookie.
            assert shared.call(
                lambda: shared._tab._page.evaluate(
                    "document.cookie")).find("owner-state=kept") >= 0
            # Hand back: the owner drives again, same tab.
            assert shared.release_from_agent(by="agent") is True
            assert shared.url == url
            assert len(service._rendered_tabs) == 1
            assert shared.tab_id == first_id
        finally:
            # The Playwright driver lives on the owner thread, so
            # the service shutdown runs there too — shutting it
            # down from this thread would fail the thread check.
            with contextlib.suppress(Exception):
                shared.call(service.shutdown)
            shared.close()
        assert service._rendered_tabs == {} or \
            all(t.tab_id != first_id
                for t in service._rendered_tabs.values())
    finally:
        httpd.shutdown()
        try:
            service.shutdown()
        except Exception:
            pass
