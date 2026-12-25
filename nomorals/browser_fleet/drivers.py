"""Driver legs: one interface, a fake for tests, a real adapter seam.

``BrowserDriver`` is the contract the planner speaks. ``FakeDriver`` is a
complete in-memory web (pages, links, forms) so the whole fleet is
provable with no network, no real browsing, and no credentials.
``PlaywrightCDPDriver`` adapts a real Playwright/CDP page object to the
same contract; it is labelled ``unverified_live`` until proven against a
real browser on the owner's host — the adapter mapping itself is tested
against a fake page object, live browsing is not claimed.
"""
from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlparse

from .perception import Node, PageSnapshot, perceive_ax_tree, perceive_html


class DriverError(Exception):
    def __init__(self, label: str, message: str):
        super().__init__(message)
        self.label = label


@dataclass
class SessionContext:
    """Everything a driver needs to open one isolated account session."""
    account_id: str
    fingerprint: object = None          # FingerprintProfile
    proxy: object = None                # ProxyEndpoint | None (direct)
    cookies: dict = field(default_factory=dict)   # this account only
    storage_state: dict = field(default_factory=dict)

    def __repr__(self):
        return (f"SessionContext(account={self.account_id!r}, "
                f"proxy={getattr(self.proxy, 'proxy_id', None)!r}, "
                f"cookies={len(self.cookies)} [values redacted])")


class BrowserDriver(ABC):
    """Contract. Implementations must keep sessions fully isolated."""

    name = "abstract"
    unverified_live = True

    @abstractmethod
    def open_session(self, ctx: SessionContext) -> str:
        ...

    @abstractmethod
    def close_session(self, session_id: str) -> None:
        ...

    @abstractmethod
    def goto(self, session_id: str, url: str) -> PageSnapshot:
        ...

    @abstractmethod
    def snapshot(self, session_id: str) -> PageSnapshot:
        ...

    @abstractmethod
    def click(self, session_id: str, node: Node) -> PageSnapshot:
        ...

    @abstractmethod
    def fill(self, session_id: str, node: Node, value: str) -> PageSnapshot:
        ...

    @abstractmethod
    def select(self, session_id: str, node: Node, value: str) -> PageSnapshot:
        ...

    @abstractmethod
    def cookies(self, session_id: str) -> dict:
        ...


# ---------------------------------------------------------------- fake web

@dataclass
class _FakeSession:
    ctx: SessionContext
    url: str = "about:blank"
    html: str = "<html><title>blank</title><body></body></html>"
    filled: dict = field(default_factory=dict)   # field key -> value (in-memory only)
    history: list = field(default_factory=list)


class FakeDriver(BrowserDriver):
    """In-memory web for tests/self-proof. No network, ever.

    ``pages``: url -> html. Links navigate by href; buttons with
    ``data-nav`` navigate there; a submit button inside a form navigates
    to the form action (or ``data-nav``) and sets cookies declared via
    ``data-set-cookie="name=value"`` on the destination page's body.
    """

    name = "fake"
    unverified_live = False   # fully proven by the test suite

    def __init__(self, pages: dict | None = None):
        self.pages = dict(pages or {})
        self.sessions: dict = {}
        self._seq = 0
        self.action_log: list = []     # (account, action, detail) — no secrets

    def open_session(self, ctx: SessionContext) -> str:
        self._seq += 1
        sid = f"fake-{ctx.account_id}-{self._seq}"
        self.sessions[sid] = _FakeSession(ctx=ctx)
        self.action_log.append((ctx.account_id, "open", sid))
        return sid

    def close_session(self, session_id: str) -> None:
        self.sessions.pop(session_id, None)

    def _session(self, session_id: str) -> _FakeSession:
        try:
            return self.sessions[session_id]
        except KeyError:
            raise DriverError("no_such_session", f"session {session_id!r} is not open")

    def goto(self, session_id: str, url: str) -> PageSnapshot:
        sess = self._session(session_id)
        if url not in self.pages:
            raise DriverError("navigation_failed",
                              f"fake web has no page at {url!r}")
        sess.history.append(sess.url)
        sess.url = url
        sess.html = self.pages[url]
        m = re.search(r'data-set-cookie="([^"=]+)=([^"]*)"', sess.html)
        if m:
            sess.ctx.cookies[m.group(1)] = m.group(2)
        self.action_log.append((sess.ctx.account_id, "goto", url))
        return self.snapshot(session_id)

    def snapshot(self, session_id: str) -> PageSnapshot:
        sess = self._session(session_id)
        return perceive_html(sess.html, url=sess.url)

    def click(self, session_id: str, node: Node) -> PageSnapshot:
        sess = self._session(session_id)
        if node.states.get("disabled"):
            raise DriverError("element_disabled", f"{node.describe()} is disabled")
        target = node.attrs.get("data-nav") or node.attrs.get("href") \
            or node.attrs.get("formaction")
        self.action_log.append((sess.ctx.account_id, "click", node.describe()))
        if target:
            return self.goto(session_id, urljoin(sess.url, target))
        # Non-navigating click: page may declare a state change.
        return self.snapshot(session_id)

    def fill(self, session_id: str, node: Node, value: str) -> PageSnapshot:
        sess = self._session(session_id)
        key = node.attrs.get("id") or node.attrs.get("name") or node.name
        sess.filled[key] = value
        # Log the field, never the value.
        self.action_log.append((sess.ctx.account_id, "fill", node.describe()))
        return self.snapshot(session_id)

    def select(self, session_id: str, node: Node, value: str) -> PageSnapshot:
        return self.fill(session_id, node, value)

    def cookies(self, session_id: str) -> dict:
        return dict(self._session(session_id).ctx.cookies)

    def filled(self, session_id: str) -> dict:
        """Test introspection: what was typed, per session."""
        return dict(self._session(session_id).filled)


# ------------------------------------------------------- real adapter seam

class PlaywrightCDPDriver(BrowserDriver):
    """Adapter over a Playwright-style page factory.

    ``page_factory(ctx) -> page`` must return an object with ``goto(url)``,
    ``content()``, ``url``, ``title()``, ``accessibility.snapshot()``,
    ``get_by_role(role, name=...)`` returning a locator with
    ``click()``/``fill(v)``, and ``context.cookies()``. Injecting the
    factory keeps this testable with a fake page and lets the integrator
    wire real Playwright/CDP (or Devon's existing browser daemon) without
    this package importing either.

    LIVE STATUS: unverified against a real browser. Do not claim live
    browsing until proven on the owner's host (see docs/BROWSER_FLEET.md).
    """

    name = "playwright-cdp"
    unverified_live = True

    def __init__(self, page_factory=None):
        self._factory = page_factory
        self._pages: dict = {}
        self._seq = 0

    def _require_factory(self):
        if self._factory is None:
            raise DriverError(
                "driver_unavailable",
                "no page factory wired; real browsing is unverified_live "
                "until the integrator connects Playwright/CDP")

    def open_session(self, ctx: SessionContext) -> str:
        self._require_factory()
        self._seq += 1
        sid = f"pw-{ctx.account_id}-{self._seq}"
        self._pages[sid] = (ctx, self._factory(ctx))
        return sid

    def close_session(self, session_id: str) -> None:
        entry = self._pages.pop(session_id, None)
        if entry is not None:
            close = getattr(entry[1], "close", None)
            if callable(close):
                close()

    def _page(self, session_id: str):
        try:
            return self._pages[session_id]
        except KeyError:
            raise DriverError("no_such_session", f"session {session_id!r} is not open")

    def goto(self, session_id: str, url: str) -> PageSnapshot:
        _, page = self._page(session_id)
        page.goto(url)
        return self.snapshot(session_id)

    def snapshot(self, session_id: str) -> PageSnapshot:
        _, page = self._page(session_id)
        ax = None
        accessibility = getattr(page, "accessibility", None)
        if accessibility is not None:
            try:
                ax = accessibility.snapshot()
            except Exception:
                ax = None
        if ax:
            snap = perceive_ax_tree(ax, url=page.url, title=page.title())
            snap.source = "ax"
            return snap
        return perceive_html(page.content(), url=page.url)

    def _locator(self, page, node: Node):
        return page.get_by_role(node.role, name=node.name or None)

    def click(self, session_id: str, node: Node) -> PageSnapshot:
        _, page = self._page(session_id)
        self._locator(page, node).click()
        return self.snapshot(session_id)

    def fill(self, session_id: str, node: Node, value: str) -> PageSnapshot:
        _, page = self._page(session_id)
        self._locator(page, node).fill(value)
        return self.snapshot(session_id)

    def select(self, session_id: str, node: Node, value: str) -> PageSnapshot:
        _, page = self._page(session_id)
        self._locator(page, node).select_option(value)
        return self.snapshot(session_id)

    def cookies(self, session_id: str) -> dict:
        _, page = self._page(session_id)
        raw = page.context.cookies()
        return {c["name"]: c["value"] for c in raw}


def host_of(url: str) -> str:
    return urlparse(url).netloc.lower()
