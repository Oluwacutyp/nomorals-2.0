"""Unified non-visual DOM / accessibility-tree browser driver.

One driver class, :class:`DomDriver`, implementing the
:class:`browser.agent.BrowserDriver` protocol (``fetch`` / ``act``),
constructible EITHER around an existing tab (a ``RenderedTab`` from
``browser/service.py``, or an ``AttachedPageTab`` from
``browser/attached_page.py`` for vendor / CDP-attached tabs) OR a fresh
Playwright launch. The fresh-launch path is deliberately thin: it
launches Chromium and wraps the raw page in an ``AttachedPageTab``,
and the existing ``browser/agent.py`` ``CdpDriver`` stays the
fresh-launch fallback for callers that only need its narrow verbs —
this module does not duplicate it.

This driver reads the accessibility tree and acts on the controls
the tree names; it injects no stealth init script of its own and
fingerprint overrides stay off by default — a capability default,
not a moral boundary (wave 57 audit): the owner can enable stealth/
fingerprint shaping through ``browser/service.py`` or the browser
fleet whenever they direct it. Humanized timing
(``browser/pacing.py``, ``browser/humanize.py``) is likewise off
unless the caller opts in.

Observation, in order (first success wins):

1. **Structured AX tree** — CDP ``Accessibility.getFullAXTree`` +
   ``DOM.getDocument`` through the Playwright CDP session when one
   is available. Nodes carry role, accessible name, value, and
   checked / disabled / selected state, plus a stable ref
   (``ax:<nodeId>``). Selectors for AX refs are computed from the
   DOM document tree (tag + ``#id`` / ``:nth-of-type`` path), so an
   AX ref is directly actionable.
2. **Aria-snapshot text** — the existing ``RenderedTab.snapshot()``
   (Playwright ``aria_snapshot(mode="ai")``, JS fallback walker
   when that is unavailable), parsed with the existing
   ``browser/navigator.py`` (``parse_aria_snapshot`` /
   ``observe_text`` / ``TextDecider``) — no second parser lives here.
3. **JS walker** — the same fallback-walker shape, extended to
   pierce shadow roots and same-origin iframes, run through
   ``evaluate`` when the tab exposes it.

Sources 1–3 are unified: the shadow / iframe walker runs alongside
the primary source and its nodes are merged in (deduped by
role + name), so a control living in a shadow root or an iframe is
visible to the decider whichever path produced the tree.

Scroll-to-reveal is part of the observe step: ``observe(...,
scroll_reveal=True)`` (and ``find``) scrolls the page in steps and
re-snapshots until the tree stops growing, so off-screen /
lazily-rendered controls are found instead of reported absent.

The ref → coordinates bridge is :meth:`DomDriver.box_for_ref`:
a snapshot ref maps to a viewport bounding box / centre point
(reusing ``RenderedTab.element_box()`` / the raw page locator's
``bounding_box()``). That is the missing link to the Clicky join
and to canvas / pixel-only controls. The enforcement hooks the
join checks at click time live here too: ``identity_for_ref``
(fresh re-observe), ``hit_test`` (elementFromPoint against the
ref's element), and ``layout_epoch`` / ``device_pixel_ratio``.

Session persistence reuses Playwright ``storage_state`` per service
session and the existing cookie estate
(``accounts/sessions.py`` ``from_storage_state`` /
``to_storage_state``; a ``CookieEstate`` may be injected for
seeding, e.g. Devon's own ``data/devon-browser/cookies.sqlite3``) —
never the user's home browser. A driver that wraps a
``RenderedTab`` inherits that tab's estate seeding; a fresh launch
starts from the ``storage_state`` it is given and nothing else.

Transport: ``proxy`` is a Playwright proxy dict
(``{server, username, password}``) honoured at fresh launch (a
live tab's proxy is fixed at its own launch — this driver never
re-points a live tab); ``ca_bundle`` is a CA bundle path handed to
the launched browser process (``SSL_CERT_FILE``); ``ignore_https_errors``
defaults to False and is True only for sandbox / MITM testing.

Sandbox-only test scaffolding (NOT product code): on this dev VM
egress goes through a MITM proxy Chromium cannot talk to directly,
so proof runs point Playwright's proxy at a local CONNECT relay
(``127.0.0.1:18080``) with ``ignore_https_errors=True``. On the
user's Windows box Chromium uses direct internet. See
``docs/BROWSER_NAV_DRIVER.md``.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import math
import os
import re
import time
from pathlib import Path
from typing import Any

from ..core.logging_setup import get_logger
from .agent import Action, Page
from .limits import limit as _browser_limit
from .navigator import (
    TextNode,
    elements_from_snapshot_text,
    observe_text,
    render_text_tree,
)
from .pacing import Pacing, pacing_from_env

_log = get_logger(__name__)

__all__ = [
    "DomDriver",
    "DomDriverError",
    "dom_driver_sync",
    "session_from_storage_state",
    "session_to_storage_state",
]

#: Stable error codes. Callers match on ``code``, never on text.
ERROR_CODES = frozenset(
    {
        "action_failed",
        "bad_input",
        "challenge_wall",
        "login_wall",
        "no_playwright",
        "not_attached",
        "page_load_failed",
        "selector_moved",
        "stale_ref",
        "tab_dead",
        "timeout",
        "unsupported",
    }
)

#: Titles that mean "this page is a sign-in page, not content".
_LOGIN_TITLES = {
    "sign in",
    "log in",
    "login",
    "sign-in",
    "log-in",
    "sign in to continue",
    "log in to continue",
}


class DomDriverError(Exception):
    """A driver failure with a stable machine-readable code."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code if code in ERROR_CODES else "action_failed"
        self.message = str(message or self.code)
        super().__init__(f"[{self.code}] {self.message}")

    def to_dict(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "error": self.message}


def _wrap_error(exc: BaseException, action: str, detail: str = "") -> DomDriverError:
    """Classify a raw tab / Playwright exception into a coded error."""
    if isinstance(exc, DomDriverError):
        return exc
    text = str(exc or "")
    low = text.lower()
    where = f" ({detail})" if detail else ""
    if "unknown snapshot ref" in low or "unknown ref" in low:
        return DomDriverError("stale_ref", f"{action}: unknown snapshot ref{where}: {text}")
    if "timeout" in low or "timed out" in low:
        return DomDriverError("timeout", f"{action} timed out{where}: {text}")
    if (
        "target closed" in low
        or "page closed" in low
        or "browser closed" in low
        or "target page" in low
        and "closed" in low
    ):
        return DomDriverError("tab_dead", f"{action}: the tab died{where}: {text}")
    if (
        "err_name_not_resolved" in low
        or "err_internet_disconnected" in low
        or "err_connection" in low
        or "net::err_" in low
        or "navigation failed" in low
        or "page.goto" in low
        and "timeout" in low
    ):
        return DomDriverError("page_load_failed", f"{action}: the page never loaded{where}: {text}")
    if (
        "strict mode violation" in low
        or "resolved to 0 elements" in low
        or "resolved to 2 elements" in low
        or "selector" in low
        and ("moved" in low or "not found" in low)
    ):
        return DomDriverError("selector_moved", f"{action}: the selector moved{where}: {text}")
    return DomDriverError("action_failed", f"{action} failed{where}: {text}")


# ---------------------------------------------------------------------------
# JS helpers (run in the page; return plain JSON)
# ---------------------------------------------------------------------------

#: Shadow-DOM / iframe-aware walker. Returns interactive elements
#: with a document-rooted CSS path (Playwright pierces open shadow
#: roots, so a path through a shadow host resolves) and, for
#: elements inside an iframe, the chain of iframe selectors that
#: owns them. Cross-origin iframes throw on ``contentDocument``
#: access and are skipped — the walker says so in ``skipped``.
_SHADOW_IFRAME_WALKER_JS = """() => {
  const out = []; let n = 0; const seen = new Set(); let skipped = 0;
  const roleOf = (el) => {
    const r = el.getAttribute('role'); if (r) return r;
    const tag = (el.tagName || '').toUpperCase();
    const type = (el.getAttribute('type') || '').toLowerCase();
    if (tag === 'A') return 'link';
    if (tag === 'BUTTON') return 'button';
    if (tag === 'INPUT') {
      if (type === 'checkbox') return 'checkbox';
      if (type === 'radio') return 'radio';
      if (type === 'submit' || type === 'button') return 'button';
      return 'textbox';
    }
    if (tag === 'TEXTAREA') return 'textbox';
    if (tag === 'SELECT') return 'combobox';
    if (/^H[1-6]$/.test(tag)) return 'heading';
    if (tag === 'IMG') return 'img';
    return '';
  };
  const nameOf = (el) => {
    const aria = el.getAttribute('aria-label');
    if (aria) return aria.trim().slice(0, 80);
    const tag = (el.tagName || '').toUpperCase();
    if (tag === 'INPUT' || tag === 'TEXTAREA') {
      const ph = el.getAttribute('placeholder');
      if (ph) return ph.trim().slice(0, 80);
      if (el.value && !/password/i.test(el.type || '')) return String(el.value).slice(0, 40);
    }
    if (tag === 'IMG') return (el.getAttribute('alt') || '').slice(0, 80);
    return (el.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 80);
  };
  const part = (el) => {
    let s = el.tagName.toLowerCase();
    if (el.id) return s + '#' + el.id;
    const parent = el.parentElement;
    if (parent) {
      const sibs = Array.from(parent.children).filter((x) => x.tagName === el.tagName);
      if (sibs.length > 1) s += ':nth-of-type(' + (sibs.indexOf(el) + 1) + ')';
    }
    return s;
  };
  const fullPath = (el) => {
    const parts = []; let cur = el;
    while (cur && cur.nodeType === 1) {
      parts.unshift(part(cur));
      const root = cur.getRootNode();
      cur = (root instanceof ShadowRoot) ? root.host : cur.parentElement;
    }
    return parts.join(' > ');
  };
  const walk = (root, frameChain, depth) => {
    if (depth > 12 || out.length >= 500) return;
    let kids = [];
    try { kids = root.children || root.childNodes || []; } catch (e) { return; }
    for (const el of kids) {
      if (!el || el.nodeType !== 1) continue;
      if (seen.has(el)) continue;
      seen.add(el);
      try { if (el.shadowRoot) walk(el.shadowRoot, frameChain, depth + 1); } catch (e) {}
      if ((el.tagName || '').toUpperCase() === 'IFRAME') {
        try {
          const doc = el.contentDocument;
          if (doc && doc.documentElement) walk(doc.documentElement, frameChain.concat([fullPath(el)]), depth + 1);
          else skipped += 1;
        } catch (e) { skipped += 1; }
      }
      const role = roleOf(el);
      if (!role || role === 'heading' || role === 'img') continue;
      n += 1;
      const ref = 'js' + n;
      out.push({ref, role, name: nameOf(el),
                value: (el.value !== undefined && el.value !== null) ? String(el.value).slice(0, 80) : '',
                checked: !!el.checked, disabled: !!el.disabled,
                selected: !!el.selected,
                selector: fullPath(el), frame: frameChain.slice()});
    }
  };
  walk(document.documentElement || document.body, [], 0);
  return {elements: out, skipped};
}"""

#: Structured extraction without a new dependency: tables, headings,
#: links and forms come back as plain JSON from the live DOM.
_EXTRACT_JS = """(kind) => {
  const text = (el) => (el.innerText || el.textContent || '').trim().replace(/\\s+/g, ' ');
  if (kind === 'tables') {
    return [...document.querySelectorAll('table')].slice(0, 20).map((t) => ({
      caption: text(t.querySelector('caption') || {innerText: ''}),
      headers: [...t.querySelectorAll('th')].map((h) => text(h).slice(0, 80)),
      rows: [...t.querySelectorAll('tr')].slice(0, 100).map((r) =>
        [...r.querySelectorAll('td, th')].map((c) => text(c).slice(0, 200))),
    }));
  }
  if (kind === 'headings') {
    return [...document.querySelectorAll('h1, h2, h3, h4, h5, h6')].slice(0, 100)
      .map((h) => ({level: h.tagName.toLowerCase(), text: text(h).slice(0, 200)}));
  }
  if (kind === 'links') {
    return [...document.querySelectorAll('a[href]')].slice(0, 200)
      .map((a) => ({text: text(a).slice(0, 80), url: a.href}));
  }
  if (kind === 'forms') {
    return [...document.querySelectorAll('form')].slice(0, 20).map((f) => ({
      action: f.action || '', method: (f.method || 'get').toLowerCase(),
      fields: [...f.querySelectorAll('input, select, textarea')].map((el) => ({
        name: el.name || el.id || '', type: (el.type || el.tagName.toLowerCase()),
        value: (el.value || '').slice(0, 80), placeholder: el.placeholder || ''})),
    }));
  }
  return {text: (document.body ? document.body.innerText : '').slice(0, 40000)};
}"""


def _ax_prop(node: dict[str, Any], name: str) -> Any:
    """One named property out of a CDP AX node's ``properties`` list."""
    for prop in node.get("properties") or []:
        if str(prop.get("name") or "") == name:
            value = prop.get("value") or {}
            return value.get("value")
    return None


def _dom_selector_map(root: dict[str, Any]) -> dict[int, tuple[str, list[str]]]:
    """DOM.getDocument tree -> backendNodeId -> (CSS path, iframe chain).

    Shadow roots (``#shadow-root``) continue the host's path — the
    Playwright CSS engine pierces open shadow roots. Iframe
    ``contentDocument`` subtrees continue under that iframe's path,
    recorded as the frame chain.
    """
    out: dict[int, tuple[str, list[str]]] = {}

    def _part(node: dict[str, Any], siblings: list[dict[str, Any]]) -> str:
        tag = str(node.get("nodeName") or "").lower()
        attrs = node.get("attributes") or []
        attr_map = {str(attrs[i]): str(attrs[i + 1]) for i in range(0, len(attrs) - 1, 2)}
        if attr_map.get("id"):
            return f"{tag}#{attr_map['id']}"
        # Only element siblings count (:nth-of-type is an element
        # rule -- the doctype node is also named "html" and must not
        # turn the real <html> into html:nth-of-type(2), a selector
        # that matches nothing on the live page).
        same = [
            s
            for s in siblings
            if s.get("nodeType") == 1 and str(s.get("nodeName") or "").lower() == tag
        ]
        if len(same) > 1:
            idx = same.index(node) + 1
            return f"{tag}:nth-of-type({idx})"
        return tag

    def _walk(node: dict[str, Any], path: str, frames: list[str]) -> None:
        # Only the document root reaches here; elements go through
        # _walk_child so sibling order (for :nth-of-type) is known.
        for child in node.get("children") or []:
            _walk_child(child, node.get("children") or [], path, frames)

    def _walk_child(
        child: dict[str, Any], siblings: list[dict[str, Any]], parent_path: str, frames: list[str]
    ) -> None:
        name = str(child.get("nodeName") or "")
        if name == "#shadow-root":
            for grand in child.get("children") or []:
                _walk_child(grand, child.get("children") or [], parent_path, frames)
            return
        if child.get("nodeType") == 1:
            part = _part(child, siblings)
            path = f"{parent_path} > {part}" if parent_path else part
            backend = child.get("backendNodeId")
            if isinstance(backend, int):
                out[backend] = (path, list(frames))
            content = child.get("contentDocument")
            if name.lower() == "iframe" and isinstance(content, dict):
                _walk(content, path, frames + [path])
                return
            for grand in child.get("children") or []:
                _walk_child(grand, child.get("children") or [], path, frames)
        else:
            for grand in child.get("children") or []:
                _walk_child(grand, child.get("children") or [], parent_path, frames)

    _walk(root, "", [])
    return out


# ---------------------------------------------------------------------------
# Session helpers (accounts/sessions.py interop)
# ---------------------------------------------------------------------------


def session_from_storage_state(state: dict[str, Any], *, service: str, username: str) -> Any:
    """Playwright ``storage_state`` dict -> ``accounts.Session``.

    Thin wrapper over ``accounts/sessions.py`` ``Session.from_storage_state``
    (cookies + per-origin localStorage ride along). Imported lazily so
    this module never requires the accounts package at load time.
    """
    from ..accounts.sessions import Session

    return Session.from_storage_state(state, service=service, username=username)


def session_to_storage_state(session: Any) -> dict[str, Any]:
    """``accounts.Session`` -> Playwright ``storage_state`` dict."""
    to_state = getattr(session, "to_storage_state", None)
    if not callable(to_state):
        raise DomDriverError(
            "unsupported",
            "session_to_storage_state needs an accounts.Session (with to_storage_state())",
        )
    return dict(to_state())


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------


class DomDriver:
    """One unified non-visual driver over a live tab or a fresh launch.

    Constructible in three ways (first match wins):

    * ``DomDriver(tab=<RenderedTab | AttachedPageTab>)`` — wrap an
      existing tab. The tab keeps owning its browser lifecycle;
      closing the driver never closes the tab.
    * ``DomDriver(page=<raw Playwright page>)`` — wrap a raw page
      (vendor attach, ``connect_over_cdp``); the page is wrapped in
      an ``AttachedPageTab`` for its tab-shaped verbs.
    * ``DomDriver(launch=True, ...)`` (or no tab/page at all) — a
      fresh Playwright launch through ``browser/provision.py``
      (``ensure_playwright`` / ``browser_launch_guard``), with the
      given ``proxy`` / ``storage_state`` / ``ignore_https_errors``.
      The driver owns that browser and closes it.

    ``BrowserDriver`` protocol: :meth:`fetch` / :meth:`act`.
    """

    def __init__(
        self,
        tab: Any = None,
        page: Any = None,
        *,
        session_name: str = "dom-driver",
        launch: bool = False,
        proxy: dict[str, Any] | None = None,
        ignore_https_errors: bool = False,
        ca_bundle: str | os.PathLike[str] | None = None,
        storage_state_path: str | os.PathLike[str] | None = None,
        storage_state: dict[str, Any] | None = None,
        headless: bool = True,
        args: list[str] | None = None,
        pacing: Pacing | None = None,
        humanize: bool = False,
        cookie_estate: Any = None,
        estate_source: str = "",
        playwright_module: Any = None,
    ) -> None:
        self.session_name = (session_name or "dom-driver").strip() or "dom-driver"
        self.proxy = dict(proxy) if proxy else None
        self.ignore_https_errors = bool(ignore_https_errors)
        self.ca_bundle = str(ca_bundle) if ca_bundle else ""
        self.storage_state_path = (
            Path(storage_state_path).expanduser() if storage_state_path else None
        )
        self._storage_state_arg = dict(storage_state) if storage_state else None
        self.headless = bool(headless)
        self.args = list(args) if args else []
        self.humanize = bool(humanize)
        self.cookie_estate = cookie_estate
        self.estate_source = (estate_source or "").strip()
        self._playwright_module = playwright_module
        try:
            self._pacing = pacing if pacing is not None else pacing_from_env()
        except ValueError:
            self._pacing = None
        if self._pacing is None:
            self._pacing = Pacing(enabled=False)

        self._tab: Any = None
        self._page: Any = None  # raw Playwright page, if any
        self._browser: Any = None  # owned fresh-launch browser
        self._playwright: Any = None  # owned fresh-launch playwright
        self._context: Any = None  # owned fresh-launch context
        self._owns_browser = False
        self._cdp: Any = None  # cached CDP session, if any
        self._cdp_dead = False
        #: ref -> {"selector": str, "frame": [iframe selectors], "source": str}
        self._refs: dict[str, dict[str, Any]] = {}
        self._last_nodes: list[TextNode] = []
        self._last_text: str = ""
        self._last_source: str = ""
        self._last_wall: str = ""
        self.url: str = ""
        self.title: str = ""

        if tab is not None:
            self._tab = tab
            self._page = getattr(tab, "_page", None)
            self._refresh_url_title()
        elif page is not None:
            from .attached_page import AttachedPageTab

            self._tab = AttachedPageTab(page, session_name=self.session_name)
            self._page = page
            self._refresh_url_title()
        else:
            # No tab and no page: a fresh launch (``launch=True`` is
            # the explicit spelling; the default is the same path).
            self._launch_fresh()
        # A fresh launch starts from the given storage_state; a
        # wrapped tab inherits its own session (estate seeding is
        # the tab's job — see the module docstring).

    # -- construction ------------------------------------------------------

    def _launch_fresh(self) -> None:
        """Fresh Playwright launch (the only place that launches)."""
        from .provision import (
            browser_launch_guard,
            ensure_playwright,
        )

        module = self._playwright_module
        if module is None:
            try:
                import playwright.sync_api as module  # type: ignore
            except ImportError:
                # Self-provision (owner doctrine): a missing engine is
                # Devon's job to fix — one bounded install attempt,
                # then the import is retried before the honest error
                # stands. (Under a test runner ensure_playwright
                # refuses to install; the import above is what a
                # test environment with Playwright already has.)
                if not ensure_playwright():
                    raise DomDriverError(
                        "no_playwright",
                        "DomDriver needs Playwright: the package and its "
                        "chromium build are missing, and self-provisioning "
                        "could not install them on this host/profile",
                    ) from None
                import playwright.sync_api as module  # type: ignore
        launch_env: dict[str, str] = {}
        if self.ca_bundle:
            # Chromium honours SSL_CERT_FILE on Linux; on other hosts
            # this is best-effort and ignore_https_errors remains the
            # sandbox escape hatch (default False — validation stays on).
            launch_env["SSL_CERT_FILE"] = self.ca_bundle
        state = self._storage_state_arg
        if (
            state is None
            and self.storage_state_path is not None
            and self.storage_state_path.is_file()
        ):
            with contextlib.suppress(Exception):
                state = json.loads(self.storage_state_path.read_text(encoding="utf-8"))
        with browser_launch_guard("dom-driver"):
            playwright = module.sync_playwright().start()
            try:
                launch_kwargs: dict[str, Any] = {"headless": self.headless}
                if self.proxy is not None:
                    launch_kwargs["proxy"] = dict(self.proxy)
                if self.args:
                    launch_kwargs["args"] = list(self.args)
                if launch_env:
                    launch_kwargs["env"] = {**os.environ, **launch_env}
                browser = playwright.chromium.launch(**launch_kwargs)
                context_kwargs: dict[str, Any] = {"ignore_https_errors": self.ignore_https_errors}
                if state is not None:
                    context_kwargs["storage_state"] = dict(state)
                context = browser.new_context(**context_kwargs)
                raw_page = context.new_page()
            except BaseException:
                with contextlib.suppress(Exception):
                    playwright.stop()
                raise
        self._playwright = playwright
        self._browser = browser
        self._context = context
        self._owns_browser = True
        from .attached_page import AttachedPageTab

        self._tab = AttachedPageTab(raw_page, session_name=self.session_name)
        self._page = raw_page

    # -- small helpers -------------------------------------------------------

    def _refresh_url_title(self) -> None:
        tab = self._tab
        if tab is None:
            return
        # The raw page's URL is authoritative: a tab object caches
        # its URL at navigate() time, so after a click-driven
        # navigation the tab's copy is stale and the page's is live.
        page = self._raw_page()
        if page is not None:
            with contextlib.suppress(Exception):  # noqa: BLE001
                live_url = page.url
                if isinstance(live_url, str) and live_url:
                    self.url = live_url
            with contextlib.suppress(Exception):  # noqa: BLE001
                title = page.title()
                if isinstance(title, str):
                    self.title = title
                    return
        with contextlib.suppress(Exception):  # noqa: BLE001 - best-effort
            self.url = str(getattr(tab, "url", "") or self.url)
        with contextlib.suppress(Exception):  # noqa: BLE001 - best-effort
            title = getattr(tab, "title", "")
            if isinstance(title, str) and title:
                self.title = title

    def _pace(self, action: str) -> None:
        pacing = self._pacing
        if pacing is None or not getattr(pacing, "enabled", False):
            return
        try:
            pacing.pause(action)
        except Exception:  # noqa: BLE001 - pacing never gates
            _log.debug("dom driver pacing failed", exc_info=True)

    def _html(self) -> str:
        tab = self._tab
        if tab is not None:
            html_fn = getattr(tab, "html", None)
            if callable(html_fn):
                try:
                    raw = html_fn()
                    if isinstance(raw, dict):
                        return str(raw.get("html") or "")
                    return str(raw or "")
                except Exception:  # noqa: BLE001 - html is data
                    pass
        page = self._page
        if page is not None:
            try:
                return str(page.content())
            except Exception:  # noqa: BLE001 - html is data
                pass
        return ""

    def _raw_page(self) -> Any:
        """The live Playwright page, from any construction path."""
        if self._page is not None:
            return self._page
        if self._tab is not None:
            page = getattr(self._tab, "_page", None)
            if page is not None:
                self._page = page
                return page
        return None

    def _cdp_session(self) -> Any:
        """A CDP session over the live page, or None when unavailable."""
        if self._cdp_dead:
            return None
        if self._cdp is not None:
            return self._cdp
        page = self._raw_page()
        if page is None:
            return None
        context = getattr(page, "context", None)
        maker = getattr(context, "new_cdp_session", None) if context is not None else None
        try:
            if callable(maker):
                self._cdp = maker(page)
            else:
                self._cdp = getattr(page, "cdp_session", None)
        except Exception:  # noqa: BLE001 - no CDP is not fatal
            self._cdp = None
            self._cdp_dead = True
            return None
        return self._cdp

    def _cdp_send(self, method: str, params: dict[str, Any] | None = None) -> Any:
        session = self._cdp_session()
        if session is None:
            raise DomDriverError("unsupported", "no CDP session on this tab")
        send = getattr(session, "send", None)
        if not callable(send):
            raise DomDriverError("unsupported", "this CDP session cannot send")
        try:
            return send(method, params or {})
        except Exception as exc:  # noqa: BLE001 - CDP is best-effort
            self._cdp = None
            self._cdp_dead = True
            raise DomDriverError("unsupported", f"CDP {method} failed: {exc}") from exc

    def _detect_wall(self, html: str = "", title: str = "") -> str:
        """``""`` | ``login_wall`` | ``challenge_wall`` (heuristic)."""
        try:
            from .errors import detect_challenge

            if detect_challenge(html or "", title=title or ""):
                return "challenge_wall"
        except Exception:  # noqa: BLE001 - detection never gates
            pass
        if (title or "").strip().lower() in _LOGIN_TITLES:
            return "login_wall"
        flat = self._last_nodes
        has_password = any(
            n.role == "textbox" and "password" in (n.name or "").lower() for n in flat
        )
        has_signin = any(
            n.role in {"button", "link"}
            and (n.name or "").strip().lower()
            in {"sign in", "log in", "login", "sign-in", "continue"}
            for n in flat
        )
        if has_password and has_signin:
            return "login_wall"
        return ""

    # -- observation ---------------------------------------------------------

    def _ax_observe(self) -> tuple[list[TextNode], dict[str, dict[str, Any]]] | None:
        """Structured AX tree via CDP, or None when CDP is unavailable.

        Returns ``(roots, refs)`` — refs map ``ax:<nodeId>`` to the
        CSS selector computed from ``DOM.getDocument``.
        """
        try:
            ax = self._cdp_send("Accessibility.getFullAXTree", {})
            doc = self._cdp_send("DOM.getDocument", {"depth": -1, "pierce": True})
        except DomDriverError:
            return None
        except Exception:  # noqa: BLE001 - AX failure falls back
            return None
        nodes = (ax or {}).get("nodes") or []
        if not nodes:
            return None
        selector_map: dict[int, tuple[str, list[str]]] = {}
        root = (doc or {}).get("root") or {}
        if root:
            try:
                selector_map = _dom_selector_map(root)
            except Exception:  # noqa: BLE001 - selectors are best-effort
                selector_map = {}
        by_id: dict[str, dict[str, Any]] = {}
        for node in nodes:
            by_id[str(node.get("nodeId") or "")] = node
        child_ids: set[str] = set()
        for node in nodes:
            for child in node.get("childIds") or []:
                child_ids.add(str(child))
        refs: dict[str, dict[str, Any]] = {}

        def _build(node: dict[str, Any]) -> list[TextNode]:
            """One AX node -> TextNodes (ignored nodes flatten away:
            they are layout containers -- their children ARE the
            content, and dropping them prunes the whole subtree,
            which is how the live tree once read as a single root)."""
            if node.get("ignored"):
                out: list[TextNode] = []
                for child_id in node.get("childIds") or []:
                    child = by_id.get(str(child_id))
                    if child is not None:
                        out.extend(_build(child))
                return out
            role = node.get("role") or {}
            role_name = str(role.get("value") or "generic").lower()
            name = node.get("name") or {}
            value = node.get("value") or {}
            checked = _ax_prop(node, "checked")
            disabled = _ax_prop(node, "disabled")
            selected = _ax_prop(node, "selected")
            node_id = str(node.get("nodeId") or "")
            ref = f"ax{node_id}" if node_id else ""
            text_node = TextNode(
                role=role_name,
                name=str(name.get("value") or ""),
                ref=ref,
                disabled=bool(disabled),
                checked=checked is True or str(checked or "") == "true",
                selected=bool(selected),
                value=str(value.get("value") or ""),
            )
            backend = node.get("backendDOMNodeId")
            if ref and isinstance(backend, int) and backend in selector_map:
                selector, frames = selector_map[backend]
                if selector:
                    refs[ref] = {"selector": selector, "frame": list(frames), "source": "ax"}
            for child_id in node.get("childIds") or []:
                child = by_id.get(str(child_id))
                if child is not None:
                    text_node.children.extend(_build(child))
            return [text_node]

        roots: list[TextNode] = []
        for node in nodes:
            node_id = str(node.get("nodeId") or "")
            if node_id in child_ids:
                continue
            roots.extend(_build(node))
        if not roots:
            return None
        return roots, refs

    def _aria_observe(self) -> tuple[list[TextNode], dict[str, dict[str, Any]], str] | None:
        """Aria-snapshot text from the tab, parsed by navigator.py."""
        tab = self._tab
        if tab is None:
            return None
        snapshot_fn = getattr(tab, "snapshot", None)
        text = ""
        if callable(snapshot_fn):
            try:
                snap = snapshot_fn()
                if isinstance(snap, dict):
                    text = str(snap.get("snapshot") or "")
                    # The tab's own refs: recorded as "tab" so actions
                    # route through the tab's resolve_ref / click /
                    # fill (its _target_selector only treats a bare
                    # "aria-ref=..." as a selector in some paths — the
                    # tab owns that decision, not this driver).
                    for ref, selector in (snap.get("refs") or {}).items():
                        self._refs[str(ref)] = {
                            "selector": str(selector),
                            "frame": [],
                            "source": "tab",
                        }
                else:
                    text = str(snap or "")
            except Exception as exc:  # noqa: BLE001 - snapshot is data
                _log.debug("dom driver aria snapshot failed: %s", exc)
                return None
        if not text:
            page = self._raw_page()
            locator_fn = getattr(page, "locator", None) if page is not None else None
            if not callable(locator_fn):
                return None
            try:
                aria_fn = getattr(locator_fn("body"), "aria_snapshot", None)
                if not callable(aria_fn):
                    return None
                try:
                    text = str(aria_fn(mode="ai") or "")
                except TypeError:
                    text = str(aria_fn() or "")
                for match in re.finditer(r"\[ref=([^\]]+)\]", text):
                    ref = match.group(1)
                    self._refs[ref] = {"selector": f"aria-ref={ref}", "frame": [], "source": "tab"}
            except Exception:  # noqa: BLE001 - aria is best-effort
                return None
        if not text:
            return None
        # The existing navigator parser (never a second parser here):
        # observe_text gives the node tree; the render/budget pass
        # happens once, in observe(), over the merged tree.
        nodes = observe_text(text).get("nodes") or []
        refs: dict[str, dict[str, Any]] = {}
        for root in nodes:
            for node in root.flat():
                if node.ref and node.ref in self._refs:
                    refs[node.ref] = self._refs[node.ref]
        return nodes, refs, text

    def _evaluate(self, js: str, arg: Any = None) -> Any:
        """JS evaluation through the tab, else the raw page."""
        tab = self._tab
        evaluate = getattr(tab, "evaluate", None) if tab is not None else None
        if callable(evaluate):
            try:
                return evaluate(js) if arg is None else evaluate(js, arg)
            except TypeError:
                return evaluate(js)
        page = self._raw_page()
        if page is None:
            raise DomDriverError("unsupported", "this tab cannot evaluate JavaScript")
        evaluate = getattr(page, "evaluate", None)
        if not callable(evaluate):
            raise DomDriverError("unsupported", "this tab cannot evaluate JavaScript")
        return evaluate(js) if arg is None else evaluate(js, arg)

    def _js_observe(self) -> tuple[list[TextNode], dict[str, dict[str, Any]]] | None:
        """Shadow / iframe walker: JSON elements -> nodes + refs."""
        try:
            data = self._evaluate(_SHADOW_IFRAME_WALKER_JS)
        except DomDriverError:
            return None
        except Exception as exc:  # noqa: BLE001 - walker is best-effort
            _log.debug("dom driver shadow/iframe walker failed: %s", exc)
            return None
        if not isinstance(data, dict):
            return None
        nodes: list[TextNode] = []
        refs: dict[str, dict[str, Any]] = {}
        for element in data.get("elements") or []:
            if not isinstance(element, dict):
                continue
            ref = str(element.get("ref") or "")
            node = TextNode(
                role=str(element.get("role") or "generic"),
                name=str(element.get("name") or ""),
                ref=ref,
                disabled=bool(element.get("disabled")),
                checked=bool(element.get("checked")),
                selected=bool(element.get("selected")),
                value=str(element.get("value") or ""),
            )
            nodes.append(node)
            if ref:
                refs[ref] = {
                    "selector": str(element.get("selector") or ""),
                    "frame": [str(f) for f in (element.get("frame") or [])],
                    "source": "js",
                }
        return nodes, refs

    def observe(
        self,
        *,
        scroll_reveal: bool = False,
        max_rounds: int | None = None,
        max_nodes: int | None = None,
        max_chars: int | None = None,
    ) -> dict[str, Any]:
        """Read the page as a structured accessibility tree.

        Returns the ``navigator.observe_text`` shape plus ``source``
        (``ax`` | ``aria`` | ``js`` | ``ax+js`` | ``aria+js``),
        ``refs`` (stable ref strings) and ``wall`` (``""`` |
        ``login_wall`` | ``challenge_wall``). Never raises for a
        missing tree — an empty tree is returned honestly.
        """
        if max_rounds is None:
            try:
                max_rounds = int(_browser_limit("dom_scroll_rounds"))
            except Exception:  # noqa: BLE001 - a bad limit is a default
                max_rounds = 5
        max_rounds = max(0, int(max_rounds)) if max_rounds else 5
        # Driver-owned refs (AX / JS walker) belong to the last page:
        # drop them before rebuilding, so a ref from a previous page
        # can never shadow the fresh tree. Tab-owned refs are rebuilt
        # by the tab's own snapshot() call below.
        self._refs = {}
        nodes: list[TextNode] = []
        source = ""
        try:
            ax = self._ax_observe()
        except Exception:  # noqa: BLE001 - AX failure falls back
            ax = None
        if ax is not None:
            nodes, ax_refs = ax
            self._refs.update(ax_refs)
            source = "ax"
        else:
            try:
                aria = self._aria_observe()
            except Exception:  # noqa: BLE001 - aria failure falls back
                aria = None
            if aria is not None:
                nodes, _aria_refs, _text = aria
                source = "aria"
            else:
                js_only = self._js_observe()
                if js_only is not None:
                    nodes, js_refs = js_only
                    self._refs.update(js_refs)
                    source = "js"
        # Unify: the shadow/iframe walker runs alongside the primary
        # source and contributes the nodes the primary tree missed
        # (deduped by role + name, so an overlap never double-counts).
        if source in {"ax", "aria"}:
            try:
                extra = self._js_observe()
            except Exception:  # noqa: BLE001 - walker is best-effort
                extra = None
            if extra is not None:
                extra_nodes, extra_refs = extra
                seen = {(n.role, n.name) for root in nodes for n in root.flat()}
                added = 0
                for node in extra_nodes:
                    if (node.role, node.name) in seen:
                        continue
                    seen.add((node.role, node.name))
                    nodes.append(node)
                    added += 1
                if added:
                    self._refs.update(extra_refs)
                    source = f"{source}+js"
        if scroll_reveal:
            nodes, source = self._scroll_reveal(
                nodes, source, max_rounds=max_rounds, max_nodes=max_nodes, max_chars=max_chars
            )
        flat: list[TextNode] = []
        for root in nodes:
            flat.extend(root.flat())
        self._last_nodes = flat
        text, pruned, truncated = render_text_tree(nodes, max_nodes=max_nodes, max_chars=max_chars)
        self._last_text = text
        self._last_source = source
        self._refresh_url_title()
        wall = self._detect_wall(self._html(), self.title)
        self._last_wall = wall
        return {
            "nodes": nodes,
            "text": text,
            "pruned": pruned,
            "truncated": truncated,
            "node_count": len(flat),
            "actionable_count": sum(1 for n in flat if n.actionable),
            "source": source,
            "refs": [n.ref for n in flat if n.ref],
            "wall": wall,
            "url": self.url,
            "title": self.title,
        }

    def _scroll_reveal(
        self,
        nodes: list[TextNode],
        source: str,
        *,
        max_rounds: int,
        max_nodes: int | None,
        max_chars: int | None,
    ) -> tuple[list[TextNode], str]:
        """Scroll down in steps, re-snapshotting until the tree stops growing.

        Reuses the tab's ``scroll()`` (``RenderedTab.scroll``) when it
        exists, else the raw page's mouse wheel. Ends back at the top
        so the next snapshot reads the page from its start.
        """

        def _count(current: list[TextNode]) -> int:
            return sum(1 for root in current for _ in root.flat())

        previous = _count(nodes)
        for _round in range(max(0, int(max_rounds))):
            try:
                self.scroll("down", pixels=800)
            except DomDriverError:
                break
            with contextlib.suppress(Exception):  # noqa: BLE001 - sleep
                time.sleep(0.15)
            fresh = self._observe_once(max_nodes=max_nodes, max_chars=max_chars)
            if fresh is None:
                break
            fresh_nodes, fresh_source = fresh
            current = _count(fresh_nodes)
            nodes, source = fresh_nodes, fresh_source
            if current <= previous:
                break
            previous = current
        with contextlib.suppress(Exception):
            self.scroll("top")
        return nodes, source

    def _observe_once(
        self, *, max_nodes: int | None = None, max_chars: int | None = None
    ) -> tuple[list[TextNode], str] | None:
        """One observe pass without scroll-reveal (used by the loop)."""
        ax = None
        with contextlib.suppress(Exception):
            ax = self._ax_observe()
        if ax is not None:
            nodes, ax_refs = ax
            self._refs.update(ax_refs)
            return nodes, "ax"
        aria = None
        with contextlib.suppress(Exception):
            aria = self._aria_observe()
        if aria is not None:
            nodes, _refs, _text = aria
            return nodes, "aria"
        js_only = None
        with contextlib.suppress(Exception):
            js_only = self._js_observe()
        if js_only is not None:
            nodes, js_refs = js_only
            self._refs.update(js_refs)
            return nodes, "js"
        return None

    def find(
        self, role: str = "", name: str = "", *, scroll_reveal: bool = True, max_rounds: int = 5
    ) -> dict[str, Any] | None:
        """Find one node by role and/or (substring) name.

        Observes, and when ``scroll_reveal`` is on and the node is
        not in the first snapshot, scrolls and re-snapshots until it
        appears or the rounds run out. Returns the node's dict, or
        None — never a guess.
        """
        want_role = (role or "").strip().lower()
        want_name = (name or "").strip().lower()

        def _match(nodes: list[TextNode]) -> TextNode | None:
            for node in nodes:
                if want_role and node.role != want_role:
                    continue
                if want_name and want_name not in (node.name or "").lower():
                    continue
                return node
            return None

        self.observe(scroll_reveal=False)
        found = _match(self._last_nodes)
        if found is not None or not scroll_reveal:
            return found.to_dict() if found is not None else None
        for _round in range(max(0, int(max_rounds))):
            with contextlib.suppress(DomDriverError):
                self.scroll("down", pixels=800)
            self.observe(scroll_reveal=False)
            found = _match(self._last_nodes)
            if found is not None:
                break
        with contextlib.suppress(Exception):
            self.scroll("top")
        return found.to_dict() if found is not None else None

    # -- ref resolution ------------------------------------------------------

    def _ref_key(self, target: str) -> str:
        """``ref:e7`` / ``[ref=e7]`` / ``e7`` -> the bare ref id."""
        key = (target or "").strip()
        if key.lower().startswith("ref:"):
            key = key[4:]
        elif re.fullmatch(r"\[ref=[^\]]+\]", key):
            key = key[5:-1]
        return key

    def _is_ref(self, target: str) -> bool:
        key = (target or "").strip()
        if not key:
            return False
        if key.lower().startswith("ref:") or re.fullmatch(r"\[ref=[^\]]+\]", key):
            return True
        return key in self._refs

    def _resolve_spec(self, target: str) -> dict[str, Any] | None:
        """A target -> ``{selector, frame, source}`` or None.

        DomDriver-owned refs first (AX / JS walker); then the tab's
        own ref map via its ``resolve_ref()``; a bare ``e7``-style id
        is tried the same way. Plain CSS / text targets return None
        here — they go straight to the tab's own resolution.
        """
        key = self._ref_key(target)
        if key in self._refs:
            return dict(self._refs[key])
        tab = self._tab
        resolve = getattr(tab, "resolve_ref", None) if tab is not None else None
        if callable(resolve):
            try:
                selector = resolve(key)
            except Exception:  # noqa: BLE001 - unknown ref is not fatal
                selector = ""
            if selector:
                return {"selector": str(selector), "frame": [], "source": "tab"}
        return None

    def _locator(self, spec: dict[str, Any]) -> Any:
        """A Playwright locator for a resolved ref spec, or None."""
        page = self._raw_page()
        if page is None:
            return None
        locator_fn = getattr(page, "locator", None)
        if not callable(locator_fn):
            return None
        selector = str(spec.get("selector") or "")
        if not selector:
            return None
        frames = [str(f) for f in (spec.get("frame") or [])]
        try:
            if not frames:
                return locator_fn(selector)
            frame_locator_fn = getattr(page, "frame_locator", None)
            if not callable(frame_locator_fn):
                return None
            current = frame_locator_fn(frames[0])
            for frame_selector in frames[1:]:
                current = current.frame_locator(frame_selector)
            return current.locator(selector)
        except Exception:  # noqa: BLE001 - locator build is best-effort
            return None

    def _tab_call(self, name: str, *args: Any) -> Any:
        """Call a tab method, or raise an honest unsupported error."""
        tab = self._tab
        fn = getattr(tab, name, None) if tab is not None else None
        if not callable(fn):
            raise DomDriverError("unsupported", f"this tab has no {name}() for this action")
        return fn(*args)

    def _act_locator(
        self, kind: str, locator: Any, *, value: str = "", key: str = "", checked: bool = True
    ) -> dict[str, Any]:
        """One action against a raw Playwright locator."""
        try:
            if kind == "click":
                locator.click()
            elif kind == "fill":
                locator.fill(str(value))
            elif kind == "select":
                picked = locator.select_option(value=str(value))
                if not picked:
                    picked = locator.select_option(label=str(value))
                if not picked:
                    raise DomDriverError("selector_moved", f"select: no option matching {value!r}")
            elif kind == "check":
                if checked:
                    locator.check()
                else:
                    locator.uncheck()
            elif kind == "hover":
                locator.hover()
            elif kind == "press":
                locator.press(str(key))
            else:  # pragma: no cover - dispatch guards the kinds
                raise DomDriverError("unsupported", f"locator cannot do {kind!r}")
        except DomDriverError:
            raise
        except Exception as exc:  # noqa: BLE001 - locator errors opaque
            raise _wrap_error(exc, kind) from exc
        return {"ok": True, "kind": kind}

    # -- actions ---------------------------------------------------------------

    def goto(
        self, url: str, *, wait_until: str = "domcontentloaded", timeout_ms: int = 30000
    ) -> dict[str, Any]:
        """Navigate to ``url`` and return the fresh observation."""
        url = (url or "").strip()
        if not url:
            raise DomDriverError("page_load_failed", "goto needs a url")
        self._pace("navigate")
        tab = self._tab
        navigate = getattr(tab, "navigate", None) if tab is not None else None
        try:
            if callable(navigate):
                try:
                    navigate(url, wait_until=wait_until, timeout=int(timeout_ms))
                except TypeError:
                    try:
                        navigate(url, wait_until=wait_until)
                    except TypeError:
                        navigate(url)
            else:
                page = self._raw_page()
                if page is None:
                    raise DomDriverError("not_attached", "no tab or page to navigate")
                page.goto(url, wait_until=wait_until, timeout=int(timeout_ms))
        except DomDriverError:
            raise
        except Exception as exc:  # noqa: BLE001 - goto errors opaque
            err = _wrap_error(exc, "goto", url)
            if err.code == "timeout":
                # A navigation timeout is the page never loading, not
                # a wait expiring -- the failure mode the caller
                # matches on is page_load_failed.
                raise DomDriverError(
                    "page_load_failed",
                    f"goto: the page never loaded ({url}): {exc}",
                ) from exc
            raise err from exc
        self._refresh_url_title()
        observed = self.observe()
        return {
            "ok": True,
            "url": self.url,
            "title": self.title,
            "wall": observed.get("wall", ""),
            "node_count": observed.get("node_count", 0),
            "source": observed.get("source", ""),
        }

    def click(self, target: str) -> dict[str, Any]:
        """Click a control by ref (``ref:e7``), CSS selector, or text."""
        target = (target or "").strip()
        if not target:
            raise DomDriverError("action_failed", "click needs a target")
        self._pace("click")
        spec = self._resolve_spec(target) if self._is_ref(target) else None
        if spec is not None and spec.get("source") == "tab":
            try:
                self._tab_call("click", target)
            except DomDriverError:
                raise
            except Exception as exc:  # noqa: BLE001 - tab errors opaque
                raise _wrap_error(exc, "click", target) from exc
            self._refresh_url_title()
            return {"ok": True, "target": target, "url": self.url, "via": "tab"}
        if spec is not None:
            locator = self._locator(spec)
            if locator is not None:
                if self.humanize:
                    self._human_click(spec)
                else:
                    self._act_locator("click", locator)
                self._refresh_url_title()
                return {"ok": True, "target": target, "url": self.url, "via": "locator"}
            # No raw page: the tab gets the plain CSS selector
            # (Playwright pierces open shadow roots, so shadow refs
            # still resolve; iframe refs honestly cannot).
            if spec.get("frame"):
                raise DomDriverError(
                    "unsupported", f"click of iframe ref {target!r} needs the raw page"
                )
            try:
                self._tab_call("click", str(spec.get("selector") or target))
            except DomDriverError:
                raise
            except Exception as exc:  # noqa: BLE001 - tab errors opaque
                raise _wrap_error(exc, "click", target) from exc
            self._refresh_url_title()
            return {"ok": True, "target": target, "url": self.url, "via": "tab-selector"}
        try:
            self._tab_call("click", target)
        except DomDriverError:
            raise
        except Exception as exc:  # noqa: BLE001 - tab errors opaque
            raise _wrap_error(exc, "click", target) from exc
        self._refresh_url_title()
        return {"ok": True, "target": target, "url": self.url, "via": "tab"}

    def _human_click(self, spec: dict[str, Any]) -> None:
        """Humanized click at the ref's centre via CDP Input events."""
        try:
            from .humanize import Humanizer

            box = self.box_for_ref_spec(spec)
            page = self._raw_page()
            if page is None:
                raise DomDriverError("not_attached", "no raw page")
            Humanizer(page).click(float(box["center_x"]), float(box["center_y"]))
        except DomDriverError:
            raise
        except Exception as exc:  # noqa: BLE001 - fall back to plain click
            _log.debug("humanized click fell back: %s", exc)
            locator = self._locator(spec)
            if locator is None:
                raise DomDriverError("action_failed", "humanized click had no locator") from exc
            self._act_locator("click", locator)

    def fill(self, target: str, value: str) -> dict[str, Any]:
        """Fill a field by ref, name, or selector; verifies by read-back."""
        target = (target or "").strip()
        if not target:
            raise DomDriverError("action_failed", "fill needs a target")
        self._pace("fill")
        spec = self._resolve_spec(target) if self._is_ref(target) else None
        if spec is not None and spec.get("source") == "tab":
            try:
                result = self._tab_call("fill", target, str(value))
            except DomDriverError:
                raise
            except Exception as exc:  # noqa: BLE001 - tab errors opaque
                raise _wrap_error(exc, "fill", target) from exc
            self._refresh_url_title()
            out = {"ok": True, "target": target, "url": self.url, "via": "tab"}
            if isinstance(result, dict):
                out["verified"] = bool(result.get("verified", False))
            return out
        if spec is not None:
            locator = self._locator(spec)
            if locator is not None:
                if self.humanize:
                    self._human_fill(locator, str(value))
                else:
                    self._act_locator("fill", locator, value=str(value))
                verified = self._verify_fill(locator, str(value))
                self._refresh_url_title()
                return {
                    "ok": True,
                    "target": target,
                    "url": self.url,
                    "via": "locator",
                    "verified": verified,
                }
            if spec.get("frame"):
                raise DomDriverError(
                    "unsupported", f"fill of iframe ref {target!r} needs the raw page"
                )
            try:
                self._tab_call("fill", str(spec.get("selector") or target), str(value))
            except DomDriverError:
                raise
            except Exception as exc:  # noqa: BLE001 - tab errors opaque
                raise _wrap_error(exc, "fill", target) from exc
            self._refresh_url_title()
            return {
                "ok": True,
                "target": target,
                "url": self.url,
                "via": "tab-selector",
                "verified": False,
            }
        try:
            result = self._tab_call("fill", target, str(value))
        except DomDriverError:
            raise
        except Exception as exc:  # noqa: BLE001 - tab errors opaque
            raise _wrap_error(exc, "fill", target) from exc
        self._refresh_url_title()
        out = {"ok": True, "target": target, "url": self.url, "via": "tab"}
        if isinstance(result, dict):
            out["verified"] = bool(result.get("verified", False))
        return out

    def _human_fill(self, locator: Any, value: str) -> None:
        """Humanized fill: focus the field, type with digraph pacing."""
        try:
            from .humanize import Humanizer

            page = self._raw_page()
            if page is None:
                raise DomDriverError("not_attached", "no raw page")
            locator.click()
            keyboard = getattr(page, "keyboard", None)
            if keyboard is not None and hasattr(keyboard, "press"):
                keyboard.press("Control+A")
            Humanizer(page).type_text(str(value))
        except DomDriverError:
            raise
        except Exception as exc:  # noqa: BLE001 - fall back to plain fill
            _log.debug("humanized fill fell back: %s", exc)
            self._act_locator("fill", locator, value=str(value))

    def _verify_fill(self, locator: Any, value: str) -> bool:
        """Read the field's live value back; True when it stuck."""
        try:
            actual = locator.input_value()
            return str(actual or "") == str(value)
        except Exception:  # noqa: BLE001 - read-back is best-effort
            return False

    def select(self, target: str, value: str, *, by: str = "auto") -> dict[str, Any]:
        """Pick an option of a ``<select>`` by ref or name."""
        target = (target or "").strip()
        if not target:
            raise DomDriverError("action_failed", "select needs a target")
        self._pace("select")
        spec = self._resolve_spec(target) if self._is_ref(target) else None
        if spec is not None and spec.get("source") == "tab":
            try:
                self._tab_call("select", target, str(value))
            except DomDriverError:
                raise
            except Exception as exc:  # noqa: BLE001 - tab errors opaque
                raise _wrap_error(exc, "select", target) from exc
            return {"ok": True, "target": target, "via": "tab"}
        if spec is not None:
            locator = self._locator(spec)
            if locator is not None:
                if (by or "auto").lower() == "label":
                    try:
                        locator.select_option(label=str(value))
                    except Exception as exc:  # noqa: BLE001 - opaque
                        raise _wrap_error(exc, "select", target) from exc
                else:
                    self._act_locator("select", locator, value=str(value))
                return {"ok": True, "target": target, "via": "locator"}
            if spec.get("frame"):
                raise DomDriverError(
                    "unsupported", f"select of iframe ref {target!r} needs the raw page"
                )
            try:
                self._tab_call("select", str(spec.get("selector") or target), str(value))
            except DomDriverError:
                raise
            except Exception as exc:  # noqa: BLE001 - tab errors opaque
                raise _wrap_error(exc, "select", target) from exc
            return {"ok": True, "target": target, "via": "tab-selector"}
        try:
            self._tab_call("select", target, str(value))
        except DomDriverError:
            raise
        except Exception as exc:  # noqa: BLE001 - tab errors opaque
            raise _wrap_error(exc, "select", target) from exc
        return {"ok": True, "target": target, "via": "tab"}

    def check(self, target: str, checked: bool = True) -> dict[str, Any]:
        """Check (or uncheck) a checkbox / radio by ref or name."""
        target = (target or "").strip()
        if not target:
            raise DomDriverError("action_failed", "check needs a target")
        self._pace("check")
        spec = self._resolve_spec(target) if self._is_ref(target) else None
        if spec is not None and spec.get("source") == "tab":
            try:
                self._tab_call("check", target, bool(checked))
            except DomDriverError:
                raise
            except Exception as exc:  # noqa: BLE001 - tab errors opaque
                raise _wrap_error(exc, "check", target) from exc
            return {"ok": True, "target": target, "checked": bool(checked), "via": "tab"}
        if spec is not None:
            locator = self._locator(spec)
            if locator is not None:
                self._act_locator("check", locator, checked=bool(checked))
                return {"ok": True, "target": target, "checked": bool(checked), "via": "locator"}
            if spec.get("frame"):
                raise DomDriverError(
                    "unsupported", f"check of iframe ref {target!r} needs the raw page"
                )
            try:
                self._tab_call("check", str(spec.get("selector") or target), bool(checked))
            except DomDriverError:
                raise
            except Exception as exc:  # noqa: BLE001 - tab errors opaque
                raise _wrap_error(exc, "check", target) from exc
            return {"ok": True, "target": target, "checked": bool(checked), "via": "tab-selector"}
        try:
            self._tab_call("check", target, bool(checked))
        except DomDriverError:
            raise
        except Exception as exc:  # noqa: BLE001 - tab errors opaque
            raise _wrap_error(exc, "check", target) from exc
        return {"ok": True, "target": target, "checked": bool(checked), "via": "tab"}

    def uncheck(self, target: str) -> dict[str, Any]:
        """Uncheck a checkbox by ref or name."""
        return self.check(target, checked=False)

    def submit(self, target: str = "", *, settle: bool = False) -> dict[str, Any]:
        """Submit a form: click ``target`` when given, else submit the
        page's first form (Enter on the focused control first, so
        validation still runs)."""
        target = (target or "").strip()
        self._pace("submit")
        try:
            if target:
                # The tab's submit clicks the target itself
                # (RenderedTab / AttachedPageTab both do); fall back
                # to a plain click when the tab has no submit.
                submit = getattr(self._tab, "submit", None) if self._tab is not None else None
                if callable(submit):
                    submit(target)
                else:
                    self.click(target)
            else:
                submit = getattr(self._tab, "submit", None) if self._tab is not None else None
                if callable(submit):
                    submit("")
                else:
                    page = self._raw_page()
                    if page is None:
                        raise DomDriverError("not_attached", "no tab or page to submit")
                    keyboard = getattr(page, "keyboard", None)
                    if keyboard is None:
                        raise DomDriverError("unsupported", "this page cannot press keys")
                    keyboard.press("Enter")
        except DomDriverError:
            raise
        except Exception as exc:  # noqa: BLE001 - submit errors opaque
            raise _wrap_error(exc, "submit", target) from exc
        if settle:
            with contextlib.suppress(Exception):
                self.wait_for_network_idle()
        self._refresh_url_title()
        observed = self.observe()
        return {
            "ok": True,
            "url": self.url,
            "title": self.title,
            "wall": observed.get("wall", ""),
            "node_count": observed.get("node_count", 0),
        }

    def press(self, key: str, target: str = "") -> dict[str, Any]:
        """Press a keyboard key, optionally focused on ``target`` first."""
        key = (key or "").strip()
        if not key:
            raise DomDriverError("action_failed", "press needs a key")
        target = (target or "").strip()
        self._pace("press")
        spec = self._resolve_spec(target) if target and self._is_ref(target) else None
        if spec is not None:
            locator = self._locator(spec)
            if locator is not None:
                self._act_locator("press", locator, key=key)
                return {"ok": True, "key": key, "target": target, "via": "locator"}
        press = getattr(self._tab, "press", None) if self._tab is not None else None
        if callable(press):
            try:
                press(key, target) if target else press(key)
            except TypeError:
                press(key)
            except DomDriverError:
                raise
            except Exception as exc:  # noqa: BLE001 - press errors opaque
                raise _wrap_error(exc, "press", key) from exc
            return {"ok": True, "key": key, "target": target, "via": "tab"}
        page = self._raw_page()
        keyboard = getattr(page, "keyboard", None) if page is not None else None
        if keyboard is None:
            raise DomDriverError("unsupported", "this page cannot press keys")
        try:
            if target and spec is not None:
                locator = self._locator(spec)
                if locator is not None:
                    locator.click()
            keyboard.press(key)
        except DomDriverError:
            raise
        except Exception as exc:  # noqa: BLE001 - press errors opaque
            raise _wrap_error(exc, "press", key) from exc
        return {"ok": True, "key": key, "target": target, "via": "keyboard"}

    def hover(self, target: str) -> dict[str, Any]:
        """Hover over a control by ref, selector, or text."""
        target = (target or "").strip()
        if not target:
            raise DomDriverError("action_failed", "hover needs a target")
        self._pace("hover")
        spec = self._resolve_spec(target) if self._is_ref(target) else None
        if spec is not None and spec.get("source") != "tab":
            locator = self._locator(spec)
            if locator is not None:
                self._act_locator("hover", locator)
                return {"ok": True, "target": target, "via": "locator"}
        try:
            self._tab_call("hover", target)
        except DomDriverError:
            raise
        except Exception as exc:  # noqa: BLE001 - hover errors opaque
            raise _wrap_error(exc, "hover", target) from exc
        return {"ok": True, "target": target, "via": "tab"}

    def scroll(self, direction: str = "down", pixels: int = 600) -> dict[str, Any]:
        """Scroll the page: down | up | top | bottom (tab's scroll first)."""
        direction = (direction or "down").strip().lower()
        if direction not in {"down", "up", "top", "bottom"}:
            raise DomDriverError(
                "action_failed", f"unknown scroll direction {direction!r} (want down|up|top|bottom)"
            )
        scroll = getattr(self._tab, "scroll", None) if self._tab is not None else None
        if callable(scroll):
            try:
                scroll(direction, pixels)
            except TypeError:
                scroll(direction)
            except DomDriverError:
                raise
            except Exception as exc:  # noqa: BLE001 - scroll errors opaque
                raise _wrap_error(exc, "scroll", direction) from exc
            return {"ok": True, "direction": direction, "via": "tab"}
        page = self._raw_page()
        if page is None:
            raise DomDriverError("not_attached", "no tab or page to scroll")
        try:
            if direction in {"top", "bottom"}:
                self._evaluate(
                    "(toBottom) => window.scrollTo({top: toBottom ? "
                    "document.body.scrollHeight : 0});",
                    direction == "bottom",
                )
            else:
                mouse = getattr(page, "mouse", None)
                delta = abs(int(pixels or 600))
                if direction == "up":
                    delta = -delta
                if mouse is not None and callable(getattr(mouse, "wheel", None)):
                    mouse.wheel(0, delta)
                else:
                    self._evaluate("(d) => window.scrollBy({top: d});", delta)
        except DomDriverError:
            raise
        except Exception as exc:  # noqa: BLE001 - scroll errors opaque
            raise _wrap_error(exc, "scroll", direction) from exc
        return {"ok": True, "direction": direction, "via": "page"}

    def wait_for(
        self,
        selector: str = "",
        *,
        text: str = "",
        state: str = "visible",
        timeout_ms: int = 10000,
        url_pattern: str = "",
    ) -> dict[str, Any]:
        """Wait for a selector / text / URL, with a timeout.

        ``selector`` may be a snapshot ref (resolved first), a CSS
        selector, or ``""`` when waiting on ``text`` / ``url_pattern``
        instead. A timeout raises ``DomDriverError("timeout")`` —
        never a silent pass.
        """
        selector = (selector or "").strip()
        text = (text or "").strip()
        url_pattern = (url_pattern or "").strip()
        state = (state or "visible").strip().lower()
        if state not in {"visible", "hidden", "attached", "detached"}:
            raise DomDriverError(
                "action_failed",
                f"unknown wait state {state!r} (want visible|hidden|attached|detached)",
            )
        if not selector and not text and not url_pattern:
            raise DomDriverError("action_failed", "wait_for needs a selector, text, or url")
        if selector and self._is_ref(selector):
            spec = self._resolve_spec(selector)
            if spec is None:
                raise DomDriverError("stale_ref", f"wait_for: unknown ref {selector!r}")
            selector = str(spec.get("selector") or "")
        page = self._raw_page()
        try:
            if url_pattern:
                wait_url = (
                    getattr(self._tab, "wait_for_url", None) if self._tab is not None else None
                )
                if callable(wait_url):
                    # Glob-wrapped: RenderedTab wraps again (harmless
                    # "**...**"), AttachedPageTab passes through -- a
                    # bare "httpbin.org/post" glob matches no URL.
                    wait_url(f"*{url_pattern}*", timeout=int(timeout_ms))
                elif page is not None:
                    page.wait_for_url(f"*{url_pattern}*", timeout=int(timeout_ms))
                else:
                    raise DomDriverError("unsupported", "cannot wait for a URL here")
                self._refresh_url_title()
                return {"ok": True, "url_pattern": url_pattern, "url": self.url}
            if text:
                wait_text = (
                    getattr(self._tab, "wait_for_text", None) if self._tab is not None else None
                )
                if callable(wait_text):
                    wait_text(text, timeout=int(timeout_ms))
                elif page is not None:
                    page.get_by_text(text).first.wait_for(timeout=int(timeout_ms))
                else:
                    raise DomDriverError("unsupported", "cannot wait for text here")
                return {"ok": True, "text": text}
            if page is not None:
                page.wait_for_selector(selector, state=state, timeout=int(timeout_ms))
            else:
                wait = getattr(self._tab, "wait_for", None) if self._tab is not None else None
                if not callable(wait):
                    raise DomDriverError("unsupported", "cannot wait for a selector here")
                wait(selector, state=state, timeout=int(timeout_ms))
        except DomDriverError:
            raise
        except Exception as exc:  # noqa: BLE001 - wait errors opaque
            raise _wrap_error(exc, "wait_for", selector or text) from exc
        return {"ok": True, "selector": selector, "state": state}

    def wait_for_network_idle(self, timeout_ms: int = 15000) -> dict[str, Any]:
        """Wait until the network is idle (best-effort settle after submit)."""
        wait_idle = (
            getattr(self._tab, "wait_for_network_idle", None) if self._tab is not None else None
        )
        if callable(wait_idle):
            try:
                wait_idle(timeout=int(timeout_ms))
            except Exception as exc:  # noqa: BLE001 - settle is best-effort
                raise _wrap_error(exc, "wait_for_network_idle") from exc
            return {"ok": True}
        page = self._raw_page()
        if page is None:
            raise DomDriverError("not_attached", "no tab or page to wait on")
        try:
            page.wait_for_load_state("networkidle", timeout=int(timeout_ms))
        except Exception as exc:  # noqa: BLE001 - settle is best-effort
            raise _wrap_error(exc, "wait_for_network_idle") from exc
        return {"ok": True}

    def evaluate(self, js: str, arg: Any = None) -> Any:
        """Run JavaScript in the page and return its result."""
        if not (js or "").strip():
            raise DomDriverError("action_failed", "evaluate needs JavaScript source")
        try:
            return self._evaluate(js, arg)
        except DomDriverError:
            raise
        except Exception as exc:  # noqa: BLE001 - eval errors opaque
            raise _wrap_error(exc, "evaluate") from exc

    def back(self) -> dict[str, Any]:
        """Go back in the tab's history."""
        self._pace("back")
        back = getattr(self._tab, "back", None) if self._tab is not None else None
        try:
            if callable(back):
                back()
            else:
                page = self._raw_page()
                if page is None:
                    raise DomDriverError("not_attached", "no tab or page to go back on")
                page.go_back()
        except DomDriverError:
            raise
        except Exception as exc:  # noqa: BLE001 - history errors opaque
            raise _wrap_error(exc, "back") from exc
        self._refresh_url_title()
        observed = self.observe()
        return {"ok": True, "url": self.url, "title": self.title, "wall": observed.get("wall", "")}

    def forward(self) -> dict[str, Any]:
        """Go forward in the tab's history."""
        self._pace("forward")
        forward = getattr(self._tab, "forward", None) if self._tab is not None else None
        try:
            if callable(forward):
                forward()
            else:
                page = self._raw_page()
                if page is None:
                    raise DomDriverError("not_attached", "no tab or page to go forward on")
                page.go_forward()
        except DomDriverError:
            raise
        except Exception as exc:  # noqa: BLE001 - history errors opaque
            raise _wrap_error(exc, "forward") from exc
        self._refresh_url_title()
        observed = self.observe()
        return {"ok": True, "url": self.url, "title": self.title, "wall": observed.get("wall", "")}

    def reload(self) -> dict[str, Any]:
        """Reload the current page."""
        reload = getattr(self._tab, "reload", None) if self._tab is not None else None
        try:
            if callable(reload):
                reload()
            else:
                page = self._raw_page()
                if page is None:
                    raise DomDriverError("not_attached", "no tab or page to reload")
                page.reload()
        except DomDriverError:
            raise
        except Exception as exc:  # noqa: BLE001 - reload errors opaque
            raise _wrap_error(exc, "reload") from exc
        self._refresh_url_title()
        observed = self.observe()
        return {"ok": True, "url": self.url, "title": self.title, "wall": observed.get("wall", "")}

    def extract(self, kind: str = "tables", *, target: str = "") -> dict[str, Any]:
        """Structured data from the live DOM: tables | headings |
        links | forms (JSON via in-page JS), or plain ``text``.

        ``target`` (a tag / ``#id`` / ``.class``) is honoured by the
        tab's own ``extract`` when this driver has no raw page;
        the JS path ignores it and reads the whole document.
        """
        kind = (kind or "tables").strip().lower()
        if kind not in {"tables", "headings", "links", "forms", "text"}:
            raise DomDriverError(
                "action_failed",
                f"unknown extract kind {kind!r} (want tables|headings|links|forms|text)",
            )
        page = self._raw_page()
        if page is not None:
            try:
                data = self._evaluate(_EXTRACT_JS, kind)
            except DomDriverError:
                raise
            except Exception as exc:  # noqa: BLE001 - extract opaque
                raise _wrap_error(exc, "extract", kind) from exc
            if kind == "text":
                return {
                    "ok": True,
                    "kind": kind,
                    "text": str((data or {}).get("text") or ""),
                    "url": self.url,
                }
            return {
                "ok": True,
                "kind": kind,
                "items": list(data or []),
                "count": len(data or []),
                "url": self.url,
            }
        extract = getattr(self._tab, "extract", None) if self._tab is not None else None
        if not callable(extract):
            raise DomDriverError("unsupported", "this tab cannot extract structured data")
        try:
            result = extract(target, kind)
        except Exception as exc:  # noqa: BLE001 - extract opaque
            raise _wrap_error(exc, "extract", kind) from exc
        out = {"ok": True, "kind": kind, "url": self.url}
        if isinstance(result, dict):
            out.update(result)
        return out

    # -- ref -> coordinates bridge ---------------------------------------------

    def box_for_ref_spec(self, spec: dict[str, Any]) -> dict[str, Any]:
        """Viewport box for a resolved ref spec (the Clicky bridge)."""
        locator = self._locator(spec)
        if locator is not None:
            try:
                box = locator.bounding_box()
            except Exception as exc:  # noqa: BLE001 - box errors opaque
                raise _wrap_error(exc, "box_for_ref") from exc
            if not box:
                raise DomDriverError(
                    "selector_moved",
                    "box_for_ref: the element has no bounding box (detached or invisible)",
                )
            return {
                "x": float(box["x"]),
                "y": float(box["y"]),
                "width": float(box["width"]),
                "height": float(box["height"]),
                "center_x": float(box["x"]) + float(box["width"]) / 2.0,
                "center_y": float(box["y"]) + float(box["height"]) / 2.0,
                "visible": True,
            }
        element_box = getattr(self._tab, "element_box", None) if self._tab is not None else None
        if callable(element_box):
            try:
                box = element_box(str(spec.get("selector") or ""))
            except Exception as exc:  # noqa: BLE001 - box errors opaque
                raise _wrap_error(exc, "box_for_ref") from exc
            if not isinstance(box, dict) or "x" not in box:
                raise DomDriverError(
                    "selector_moved", "box_for_ref: the element has no bounding box"
                )
            return {
                "x": float(box["x"]),
                "y": float(box["y"]),
                "width": float(box["width"]),
                "height": float(box["height"]),
                "center_x": float(box["x"]) + float(box["width"]) / 2.0,
                "center_y": float(box["y"]) + float(box["height"]) / 2.0,
                "visible": True,
            }
        raise DomDriverError("unsupported", "this tab cannot report element boxes")

    def box_for_ref(self, ref: str) -> dict[str, Any]:
        """Viewport box + centre point for a snapshot ref.

        ``{x, y, width, height, center_x, center_y, visible}`` in
        CSS pixels — the missing link between a tree ref and a
        pixel click (Clicky join, canvas controls). Raises
        ``DomDriverError("stale_ref")`` for an unknown ref.
        """
        ref = (ref or "").strip()
        if not ref:
            raise DomDriverError("stale_ref", "box_for_ref needs a ref")
        spec = self._resolve_spec(ref) if self._is_ref(ref) else None
        if spec is None:
            raise DomDriverError(
                "stale_ref", f"box_for_ref: unknown ref {ref!r} — take a fresh snapshot first"
            )
        box = self.box_for_ref_spec(spec)
        box["ref"] = self._ref_key(ref)
        return box

    # -- Clicky enforcement hooks ---------------------------------------------
    # dom_clicky enforces identity/layout/occlusion when the driver
    # exposes these hooks; without them a pointed identity/layout
    # refuses unverifiable and occlusion goes unchecked. These are
    # the real-driver implementations: fresh re-resolve, never a
    # cached snapshot slot assumed to still mean the same element.

    def identity_for_ref(self, ref: str) -> dict[str, Any] | None:
        """Fresh ``{role, name, frame}`` for a ref, or None.

        Re-observes first: a ref is a snapshot slot, and the same
        slot/box can be reused by a different element after a
        re-render. Unknown or unnamed refs return None (identity
        unverifiable, named by the click verb) — never a guess.
        """
        key = self._ref_key(ref) if isinstance(ref, str) else ""
        if not key:
            raise DomDriverError("bad_input", "identity_for_ref needs a ref")
        self.observe(scroll_reveal=False)
        for node in self._last_nodes:
            if str(getattr(node, "ref", "") or "") != key:
                continue
            name = str(getattr(node, "name", "") or "").strip()
            if not name:
                return None
            spec = self._refs.get(key) or {}
            return {
                "role": str(getattr(node, "role", "") or "").strip().lower(),
                "name": name,
                "frame": [str(f) for f in (spec.get("frame") or [])],
            }
        return None

    def _layout_probe(self) -> dict[str, Any] | None:
        """Viewport/DPR/scale/href from the live page, or None."""
        try:
            data = self._evaluate(
                "() => ({w: window.innerWidth, h: window.innerHeight,"
                " dpr: window.devicePixelRatio,"
                " scale: window.visualViewport"
                " ? window.visualViewport.scale : 1,"
                " href: String(location.href || '')})"
            )
        except Exception:  # noqa: BLE001 - no probe, no claim
            return None
        if not isinstance(data, dict):
            return None
        out: dict[str, Any] = {}
        for field in ("w", "h", "dpr", "scale"):
            val = data.get(field)
            if (isinstance(val, bool) or not isinstance(val, (int, float))
                    or not math.isfinite(val) or val <= 0):
                return None
            out[field] = float(val)
        out["href"] = str(data.get("href") or "")
        return out

    def layout_epoch(self) -> str | None:
        """Layout epoch: hashed page + viewport + visual scale.

        Changes when the page navigates, the viewport resizes, or
        pinch-zoom scale moves — everything that silently changes
        what a CSS-pixel centre means. The href is hashed, never
        echoed (query strings can carry secrets). None when the
        page cannot be probed: epoch unverifiable, never invented.
        """
        probe = self._layout_probe()
        if probe is None:
            return None
        raw = (f"{probe['href']}\n{probe['w']:.0f}x{probe['h']:.0f}"
               f"\n{probe['scale']:.4f}")
        return hashlib.sha256(raw.encode("utf-8", "replace")).hexdigest()[:16]

    def device_pixel_ratio(self) -> float | None:
        """Live ``window.devicePixelRatio``, or None unprobeable."""
        probe = self._layout_probe()
        return probe["dpr"] if probe is not None else None

    def _frame_offset(self, frames: list[str]) -> tuple[float, float] | None:
        """Cumulative iframe content offset in main-viewport pixels."""
        page = self._raw_page()
        if page is None:
            return None
        js = ("(el) => { const r = el.getBoundingClientRect();"
              " return {x: r.left + el.clientLeft,"
              " y: r.top + el.clientTop}; }")
        ox = oy = 0.0
        try:
            for depth, selector in enumerate(frames):
                if depth == 0:
                    locator = page.locator(selector)
                else:
                    current = page.frame_locator(frames[0])
                    for inner in frames[1:depth]:
                        current = current.frame_locator(inner)
                    locator = current.locator(selector)
                data = locator.evaluate(js)
                if not isinstance(data, dict):
                    return None
                x, y = data.get("x"), data.get("y")
                if (isinstance(x, bool) or isinstance(y, bool)
                        or not isinstance(x, (int, float))
                        or not isinstance(y, (int, float))
                        or not math.isfinite(x) or not math.isfinite(y)):
                    return None
                ox += float(x)
                oy += float(y)
        except Exception:  # noqa: BLE001 - offset unverifiable
            return None
        return ox, oy

    def hit_test(self, x: float, y: float, ref: str = "") -> dict[str, Any]:
        """elementFromPoint at (x, y) against the ref's element.

        Returns ``{ref, occluded: False}`` only when the topmost
        element at the point is the target or inside it (a child
        span of a button is the button hit); ``{occluded: True}``
        when something else covers the point; ``{}`` when it
        cannot be verified (unknown ref, no locator/evaluate,
        cross-origin frame) — the click verb names that
        ``occlusion_unverifiable`` rather than guessing. Garbage
        coordinates are ``bad_input``, never echoed or clamped.
        """
        for val in (x, y):
            if (isinstance(val, bool) or not isinstance(val, (int, float))
                    or not math.isfinite(val)):
                raise DomDriverError(
                    "bad_input", "hit_test needs finite coordinates")
        if not isinstance(ref, str):
            raise DomDriverError("bad_input", "hit_test ref must be text")
        key = self._ref_key(ref) if ref.strip() else ""
        if not key:
            return {}
        spec = self._resolve_spec(ref) if self._is_ref(ref) else None
        if spec is None:
            return {}
        frames = [str(f) for f in (spec.get("frame") or [])]
        locator = self._locator(spec)
        evaluate = getattr(locator, "evaluate", None) if locator else None
        if callable(evaluate):
            local_x, local_y = float(x), float(y)
            if frames:
                offset = self._frame_offset(frames)
                if offset is None:
                    return {}
                local_x -= offset[0]
                local_y -= offset[1]
            try:
                data = evaluate(
                    "(el, arg) => {"
                    " const hit = document.elementFromPoint(arg.x, arg.y);"
                    " if (!hit) return {hit: false, occluded: true};"
                    " const inside = hit === el || el.contains(hit)"
                    " || (hit.shadowRoot && hit.shadowRoot.contains(el));"
                    " return {hit: true, occluded: !inside,"
                    " tag: String(hit.tagName || '').toLowerCase()}; }",
                    {"x": local_x, "y": local_y},
                )
            except Exception:  # noqa: BLE001 - unverifiable, named upstream
                return {}
            if not isinstance(data, dict) or not isinstance(
                    data.get("occluded"), bool):
                return {}
            if data["occluded"]:
                return {"occluded": True}
            return {"ref": key, "occluded": False}
        selector = str(spec.get("selector") or "")
        if not selector or selector.startswith(("aria-ref=", "text=")):
            return {}
        try:
            data = self._evaluate(
                "(arg) => { let doc = document;"
                " let x = arg.x, y = arg.y;"
                " for (const sel of arg.frames) {"
                " const frame = doc.querySelector(sel);"
                " if (!frame || !frame.contentDocument) return null;"
                " const r = frame.getBoundingClientRect();"
                " x -= r.left + frame.clientLeft;"
                " y -= r.top + frame.clientTop;"
                " doc = frame.contentDocument; }"
                " const target = doc.querySelector(arg.selector);"
                " if (!target) return null;"
                " const hit = doc.elementFromPoint(x, y);"
                " if (!hit) return {hit: false, occluded: true};"
                " const inside = hit === target || target.contains(hit)"
                " || (hit.shadowRoot && hit.shadowRoot.contains(target));"
                " return {hit: true, occluded: !inside}; }",
                {"selector": selector, "frames": frames,
                 "x": float(x), "y": float(y)},
            )
        except Exception:  # noqa: BLE001 - unverifiable, named upstream
            return {}
        if not isinstance(data, dict) or not isinstance(
                data.get("occluded"), bool):
            return {}
        if data["occluded"]:
            return {"occluded": True}
        return {"ref": key, "occluded": False}

    def click_at(self, x: float, y: float) -> dict[str, Any]:
        """Click at viewport CSS pixels (the Clicky hand)."""
        page = self._raw_page()
        click_at = getattr(self._tab, "click_at_px", None) if self._tab is not None else None
        try:
            if callable(click_at):
                click_at(float(x), float(y))
            elif page is not None:
                page.mouse.click(float(x), float(y))
            else:
                raise DomDriverError("unsupported", "this tab cannot click at pixels")
        except DomDriverError:
            raise
        except Exception as exc:  # noqa: BLE001 - click errors opaque
            raise _wrap_error(exc, "click_at") from exc
        return {"ok": True, "x": float(x), "y": float(y)}

    def click_norm(self, x: float, y: float) -> dict[str, Any]:
        """Click at normalized (0..1) viewport coordinates."""
        page = self._raw_page()
        viewport = None
        if page is not None:
            viewport = getattr(page, "viewport_size", None)
        if isinstance(viewport, dict):
            width = float(viewport.get("width") or 1280)
            height = float(viewport.get("height") or 800)
        else:
            width, height = 1280.0, 800.0
        return self.click_at(float(x) * width, float(y) * height)

    # -- BrowserDriver protocol --------------------------------------------------

    def _read_page(self) -> Page:
        """Current page as a ``browser.agent.Page`` (tree + elements)."""
        observed = self.observe()
        nodes = observed.get("nodes") or []
        flat: list[TextNode] = []
        for root in nodes:
            flat.extend(root.flat())
        elements = [
            {
                "id": f"ref:{n.ref}" if n.ref else "",
                "label": n.name,
                "role": n.role,
                "selector": f"ref:{n.ref}" if n.ref else "",
                "value": n.value,
                "checked": n.checked,
                "disabled": n.disabled,
            }
            for n in flat
            if n.actionable or n.ref
        ]
        if not elements:
            elements = elements_from_snapshot_text(observed.get("text") or "")
        return Page(
            url=self.url,
            status=200,
            html=self._html(),
            title=self.title,
            elements=elements,
            tree_text=str(observed.get("text") or ""),
            tree_pruned=int(observed.get("pruned") or 0),
            tree_truncated=bool(observed.get("truncated", False)),
            tree_nodes=tuple(nodes),
        )

    def fetch(self, url: str) -> Page:
        """``BrowserDriver.fetch``: navigate (unless already there) + read."""
        url = (url or "").strip()
        if not url:
            raise DomDriverError("page_load_failed", "fetch needs a url")
        if self.url.rstrip("/") == url.rstrip("/") and self.url:
            return self._read_page()
        self.goto(url)
        return self._read_page()

    def act(self, action: Action, page: Page) -> Page:
        """``BrowserDriver.act``: one ``Action`` -> fresh ``Page``."""
        kind = (action.kind or "").lower()
        target = action.target or ""
        payload = action.payload or {}
        if kind == "goto":
            self.goto(target or payload.get("url", ""))
        elif kind == "click":
            self.click(target)
        elif kind == "fill":
            self.fill(target, payload.get("value", ""))
        elif kind == "submit":
            self.submit(target)
        elif kind == "select":
            self.select(target, payload.get("value", ""))
        elif kind == "check":
            self.check(target, True)
        elif kind == "uncheck":
            self.check(target, False)
        elif kind == "press":
            self.press(payload.get("key", "") or target, target if payload.get("key") else "")
        elif kind == "hover":
            self.hover(target)
        elif kind == "scroll":
            self.scroll(payload.get("direction", "down"), int(payload.get("pixels", 600) or 600))
        elif kind == "wait":
            self.wait_for(
                target,
                text=payload.get("text", ""),
                timeout_ms=int(payload.get("timeout_ms", 10000) or 10000),
            )
        elif kind == "back":
            self.back()
        elif kind == "forward":
            self.forward()
        elif kind == "evaluate":
            self.evaluate(payload.get("js", "") or target)
        else:
            raise DomDriverError("unsupported", f"driver cannot perform action {kind!r}")
        return self._read_page()

    # -- session persistence -----------------------------------------------------

    def storage_state(self) -> dict[str, Any]:
        """This session's Playwright storage state (cookies + origins)."""
        storage = getattr(self._tab, "storage_state", None) if self._tab is not None else None
        if callable(storage):
            try:
                state = storage()
            except Exception as exc:  # noqa: BLE001 - state errors opaque
                raise _wrap_error(exc, "storage_state") from exc
            if isinstance(state, dict):
                return {
                    "cookies": state.get("cookies") or [],
                    "origins": state.get("origins") or [],
                }
            return {"cookies": [], "origins": []}
        if self._context is not None:
            try:
                state = self._context.storage_state()
            except Exception as exc:  # noqa: BLE001 - state errors opaque
                raise _wrap_error(exc, "storage_state") from exc
            if isinstance(state, dict):
                return {
                    "cookies": state.get("cookies") or [],
                    "origins": state.get("origins") or [],
                }
        return {"cookies": [], "origins": []}

    def save_storage_state(self, path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
        """Write the session's storage state to ``path`` (or the
        construction-time path). Returns ``{ok, path, cookies}``."""
        dest = Path(path).expanduser() if path is not None else self.storage_state_path
        if dest is None:
            raise DomDriverError(
                "unsupported", "save_storage_state needs a path (none was configured)"
            )
        state = self.storage_state()
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(state, indent=2), encoding="utf-8")
        self.storage_state_path = dest
        return {"ok": True, "path": str(dest), "cookies": len(state.get("cookies") or [])}

    def load_storage_state(self, state: dict[str, Any] | str | os.PathLike[str]) -> dict[str, Any]:
        """Load a storage state (dict or JSON path) into this session.

        Cookies go through the tab's ``add_cookies`` when it has one,
        else the owned context's ``add_cookies``. LocalStorage origins
        ride along only when the context accepts the full state at
        launch — a live tab cannot retro-apply origins, and this
        says so in the result instead of pretending.
        """
        if isinstance(state, (str, os.PathLike)):
            path = Path(state).expanduser()
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
            except Exception as exc:  # noqa: BLE001 - read errors opaque
                raise DomDriverError(
                    "action_failed", f"load_storage_state: cannot read {path}: {exc}"
                ) from exc
        elif isinstance(state, dict):
            loaded = dict(state)
        else:
            raise DomDriverError(
                "action_failed", "load_storage_state needs a state dict or a JSON path"
            )
        cookies = list(loaded.get("cookies") or [])
        origins = list(loaded.get("origins") or [])
        added = 0
        add = getattr(self._tab, "add_cookies", None) if self._tab is not None else None
        if callable(add):
            try:
                add(cookies)
                added = len(cookies)
            except Exception as exc:  # noqa: BLE001 - cookie errors opaque
                raise _wrap_error(exc, "load_storage_state") from exc
        elif self._context is not None:
            try:
                self._context.add_cookies(cookies)
                added = len(cookies)
            except Exception as exc:  # noqa: BLE001 - cookie errors opaque
                raise _wrap_error(exc, "load_storage_state") from exc
        else:
            raise DomDriverError(
                "unsupported", "this session cannot accept cookies (no tab or context)"
            )
        return {
            "ok": True,
            "cookies_added": added,
            "origins_noted": len(origins),
            "origins_applied": False,
            "note": "origins (localStorage) apply at context launch "
            "only; pass storage_state at construction to "
            "resume them",
        }

    def export_account_session(self, *, service: str, username: str) -> Any:
        """This session's storage state as an ``accounts.Session``."""
        return session_from_storage_state(self.storage_state(), service=service, username=username)

    def import_account_session(self, session: Any) -> dict[str, Any]:
        """Load an ``accounts.Session`` (via ``to_storage_state``)."""
        return self.load_storage_state(session_to_storage_state(session))

    def seed_estate_cookies(self, host: str = "") -> dict[str, Any]:
        """Seed this session from the injected cookie estate.

        The estate is injected at construction (``cookie_estate=`` —
        e.g. Devon's own ``data/devon-browser/cookies.sqlite3`` via
        ``storage.cookie_estate``), optionally narrowed by
        ``estate_source`` (``devon-profile:<name>``). Nothing is
        read from the user's home estate unless the caller injected
        exactly that — Devon's cookies never mix with the home
        browser's. No estate injected -> ``ok: False`` with the
        reason, never a silent no-op.
        """
        estate = self.cookie_estate
        if estate is None:
            return {
                "ok": False,
                "error": "no cookie estate injected (pass cookie_estate= to DomDriver)",
            }
        try:
            from ..storage.cookie_estate import playwright_cookie_payload

            records = estate.cookies_for(host or "", source=self.estate_source)
            payload = playwright_cookie_payload(records)
        except Exception as exc:  # noqa: BLE001 - estate errors are data
            return {"ok": False, "error": f"estate read failed: {exc}"}
        if not payload:
            return {
                "ok": True,
                "cookies_added": 0,
                "note": "estate holds no cookies for this host/source",
            }
        try:
            result = self.load_storage_state({"cookies": payload, "origins": []})
        except DomDriverError as exc:
            return {"ok": False, "error": str(exc), "code": exc.code}
        return {"ok": True, "cookies_added": result.get("cookies_added", 0)}

    # -- lifecycle ---------------------------------------------------------------

    def close(self) -> None:
        """Close what this driver owns.

        A wrapped tab is never closed — its owner (the service, the
        vendor app) keeps it. A fresh launch closes its context,
        browser, and Playwright session, and persists the storage
        state when a path was configured.
        """
        if self._owns_browser and self.storage_state_path is not None:
            with contextlib.suppress(Exception):
                self.save_storage_state()
        if self._owns_browser:
            with contextlib.suppress(Exception):
                if self._context is not None:
                    self._context.close()
            with contextlib.suppress(Exception):
                if self._browser is not None:
                    self._browser.close()
            with contextlib.suppress(Exception):
                if self._playwright is not None:
                    self._playwright.stop()
            self._owns_browser = False
        self._cdp = None

    def __enter__(self) -> DomDriver:
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def __repr__(self) -> str:  # pragma: no cover - cosmetic
        return (
            f"DomDriver(session={self.session_name!r} "
            f"url={self.url!r} source={self._last_source!r} "
            f"owns_browser={self._owns_browser})"
        )


# ---------------------------------------------------------------------------
# Plain sync entry point (tool / CLI slices wrap this later)
# ---------------------------------------------------------------------------

#: Actions ``dom_driver_sync`` accepts.
SYNC_ACTIONS = frozenset(
    {
        "observe",
        "navigate",
        "goto",
        "click",
        "fill",
        "select",
        "check",
        "uncheck",
        "submit",
        "press",
        "hover",
        "scroll",
        "wait_for",
        "evaluate",
        "back",
        "forward",
        "reload",
        "box",
        "point",
        "clicky_click",
        "ground",
        "snap",
        "clicky_a11y",
        "extract",
        "find",
        "save_state",
        "load_state",
        "seed_estate",
    }
)


def dom_driver_sync(
    action: str,
    *,
    url: str = "",
    target: str = "",
    value: str = "",
    tab: Any = None,
    session_name: str = "dom-driver",
    storage_state_path: str | os.PathLike[str] | None = None,
    proxy: dict[str, Any] | None = None,
    ignore_https_errors: bool = False,
    ca_bundle: str | os.PathLike[str] | None = None,
    timeout_ms: int = 10000,
    scroll_reveal: bool = False,
    **kwargs: Any,
) -> dict[str, Any]:
    """One driver call, as a plain sync function that never raises.

    Returns ``{"ok": True, ...}`` on success, or
    ``{"ok": False, "error": ..., "code": ...}`` on failure — the
    shape the tool / CLI slices wrap later. ``tab=`` wraps an
    existing tab (never closed by this call); without it a fresh
    Playwright launch is made for the call and closed afterwards.
    ``action`` is one of :data:`SYNC_ACTIONS`; ``url`` is the page
    for ``navigate``/``goto``/``observe`` (navigates first when
    given), ``target`` the ref / selector / text, ``value`` the
    fill / select value, and ``kwargs`` carries the per-action
    extras (``key``, ``checked``, ``kind``, ``text``, ``state``,
    ``direction``, ``pixels``, ``role``, ``name``, ``js``,
    ``url_pattern``, ``host``).
    """
    kind = (action or "").strip().lower()
    if kind not in SYNC_ACTIONS:
        return {
            "ok": False,
            "code": "unsupported",
            "error": f"unknown dom_driver action {action!r} (want one of {sorted(SYNC_ACTIONS)})",
        }
    driver: DomDriver | None = None
    owns_driver = tab is None
    try:
        driver = DomDriver(
            tab=tab,
            session_name=session_name,
            launch=owns_driver,
            proxy=proxy,
            ignore_https_errors=ignore_https_errors,
            ca_bundle=ca_bundle,
            storage_state_path=storage_state_path,
        )
        if url and kind in {"navigate", "goto", "observe"}:
            driver.goto(url)
        if kind in {"navigate", "goto"}:
            out: dict[str, Any] = {"ok": True, "url": driver.url, "title": driver.title}
        elif kind == "observe":
            observed = driver.observe(scroll_reveal=scroll_reveal)
            out = {
                "ok": True,
                **observed,
                "nodes": [n.to_dict() for n in (observed.get("nodes") or [])],
            }
        elif kind == "click":
            out = driver.click(target)
        elif kind == "fill":
            out = driver.fill(target, value)
        elif kind == "select":
            out = driver.select(target, value, by=str(kwargs.get("by", "auto")))
        elif kind == "check":
            out = driver.check(target, bool(kwargs.get("checked", True)))
        elif kind == "uncheck":
            out = driver.uncheck(target)
        elif kind == "submit":
            out = driver.submit(target, settle=bool(kwargs.get("settle", False)))
        elif kind == "press":
            out = driver.press(str(kwargs.get("key", "") or value), target)
        elif kind == "hover":
            out = driver.hover(target)
        elif kind == "scroll":
            out = driver.scroll(
                str(kwargs.get("direction", "down")), int(kwargs.get("pixels", 600) or 600)
            )
        elif kind == "wait_for":
            out = driver.wait_for(
                target,
                text=str(kwargs.get("text", "")),
                state=str(kwargs.get("state", "visible")),
                timeout_ms=int(kwargs.get("timeout_ms", timeout_ms) or timeout_ms),
                url_pattern=str(kwargs.get("url_pattern", "")),
            )
        elif kind == "evaluate":
            out = {"ok": True, "value": driver.evaluate(str(kwargs.get("js", "") or target))}
        elif kind == "back":
            out = driver.back()
        elif kind == "forward":
            out = driver.forward()
        elif kind == "reload":
            out = driver.reload()
        elif kind == "box":
            out = driver.box_for_ref(target)
            out = {"ok": True, **out}
        elif kind in {"point", "clicky_click", "ground", "snap",
                      "clicky_a11y"}:
            from .dom_clicky import (
                click_a11y_gated, click_ref_gated, point_at_a11y,
                point_at_ref, snap_point_to_a11y)

            if url:
                driver.goto(url)
                driver.observe()
            page = driver._raw_page()
            vp = getattr(page, "viewport_size", None)
            if kind == "point":
                out = point_at_ref(driver, target, viewport=vp,
                                   label=str(kwargs.get("label", "") or ""))
            elif kind == "ground":
                out = point_at_a11y(
                    driver, str(kwargs.get("name", "") or target),
                    role=str(kwargs.get("role", "") or ""), viewport=vp)
            elif kind == "snap":
                out = snap_point_to_a11y(
                    driver, kwargs.get("x"), kwargs.get("y"),
                    max_distance=float(kwargs.get("max_distance", 48.0)),
                    viewport=vp)
            elif kind == "clicky_a11y":
                out = click_a11y_gated(
                    driver, str(kwargs.get("name", "") or target),
                    role=str(kwargs.get("role", "") or ""), viewport=vp,
                    pointed_layout=kwargs.get("pointed_layout"),
                    degraded=bool(kwargs.get("degraded", False)),
                    owner_stop=bool(kwargs.get("owner_stop", False)))
            else:
                out = click_ref_gated(
                    driver, target, viewport=vp,
                    label=str(kwargs.get("label", "") or ""),
                    pointed_box=kwargs.get("pointed_box"),
                    pointed_identity=kwargs.get("pointed_identity"),
                    pointed_layout=kwargs.get("pointed_layout"),
                    degraded=bool(kwargs.get("degraded", False)),
                    owner_stop=bool(kwargs.get("owner_stop", False)))
        elif kind == "extract":
            out = driver.extract(str(kwargs.get("kind", "tables")), target=target)
        elif kind == "find":
            found = driver.find(
                str(kwargs.get("role", "")),
                str(kwargs.get("name", "")),
                scroll_reveal=scroll_reveal,
            )
            out = {"ok": True, "found": found}
        elif kind == "save_state":
            out = driver.save_storage_state(kwargs.get("path", storage_state_path))
        elif kind == "load_state":
            state = kwargs.get("state", kwargs.get("path", ""))
            out = driver.load_storage_state(state)
        elif kind == "seed_estate":
            out = driver.seed_estate_cookies(str(kwargs.get("host", "")))
        else:  # pragma: no cover - SYNC_ACTIONS guards this
            out = {
                "ok": False,
                "code": "unsupported",
                "error": f"unhandled dom_driver action {kind!r}",
            }
        out.setdefault("url", driver.url)
        return out
    except DomDriverError as exc:
        return exc.to_dict()
    except Exception as exc:  # noqa: BLE001 - sync entry never raises
        return {"ok": False, "code": "action_failed", "error": str(exc)}
    finally:
        if driver is not None and owns_driver:
            with contextlib.suppress(Exception):
                driver.close()
