"""Browser service (layer 4): multi-session, multi-tab browsing over
``nomorals.tools.browser.BrowserSession``.

A :class:`BrowserService` owns named sessions. Each session holds tabs;
each :class:`Tab` wraps exactly one ``tools.browser.BrowserSession`` and
adds per-tab navigation history on top of it. State persists to disk
(``sessions.json``) and cookie jars persist per session, so logins survive
restarts. Downloads stream through the owning tab's cookie jar and are
tracked in a registry (``downloads.json``); screenshots use headless
Chromium via playwright when it is installed. Sessions can route traffic
through a proxy pool (duck-typed — see :meth:`BrowserService.attach_proxy_pool`);
cookies can be inspected/exported/imported; forms support multipart file
uploads; rendered (playwright) tabs support fill/click/submit/wait/
extract/upload/download on the live DOM.
"""

from __future__ import annotations

import base64
import http.cookiejar
import importlib.util
import json
import mimetypes
import os
import random
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..core.errors import ToolError
from ..core.events import Event, global_bus
from ..core.ids import ulid_now
from ..core.proxy_tiers import TierGate, normalize_tier
from ..core.logging_setup import get_logger
from ..storage.artifacts import Provenance
from . import errors
from .failures import record_failure
from . import forms
from .errors import (
    BrowserBotDetectedError,
    BrowserError,
    BrowserNetworkError,
    BrowserSiteError,
)
from .pacing import Pacing, pacing_from_env
from ..tools.browser import (
    BrowserSession,
    record_from_cookie,
    dom_forms,
    dom_headings,
    dom_meta,
    dom_nav,
    dom_tables,
    parse_html,
)

__all__ = [
    "BrowserError",
    "BrowserBotDetectedError",
    "BrowserNetworkError",
    "BrowserSiteError",
    "Tab",
    "RenderedTab",
    "SessionHandle",
    "BrowserService",
    "DownloadResult",
    "ScreenshotResult",
    "detect_retailer",
    "open_shopping_tab",
    "shop_add_to_cart",
    "shop_checkout_to_payment",
    "shop_place_order",
]

_log = get_logger(__name__)


def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> None:
    """Record one browser outcome into department learning.

    Success AND failure both teach under their true label via the
    shared contract (``core.department_learning``); lazy import,
    fail-open, never blocks or breaks browsing.  Detail carries
    host/status only — never a full URL with its query string.
    """
    try:
        from ..core.department_learning import record_outcome as _shared

        _shared("browser", action, success, detail=detail,
                latency_ms=latency_ms, status=status)
    except Exception:  # noqa: BLE001 — learning never breaks work
        pass


def _emit(topic: str, data: dict[str, Any]) -> None:
    """Publish a telemetry event. Best-effort: a broken bus or subscriber
    must never break browsing (fail-open telemetry, fail-closed function)."""
    try:
        global_bus.publish(Event(topic=topic, data=data, source=__name__))
    except Exception:  # noqa: BLE001 - telemetry is fail-open
        _log.debug("event %s failed", topic, exc_info=True)

_SESSIONS_FILE = "sessions.json"
_DOWNLOADS_FILE = "downloads.json"
_SAVE_VERSION = 1

#: MIME top-type -> download subfolder used when organize=True.
_MIME_CATEGORIES = {
    "image": "images",
    "video": "videos",
    "audio": "audio",
}


def _mime_category(mime: str) -> str:
    mime = (mime or "").split(";", 1)[0].strip().lower()
    if mime == "application/octet-stream":
        # generic binary bucket — unknown content, not a document
        return "other"
    top = mime.split("/", 1)[0].strip().lower()
    if top in _MIME_CATEGORIES:
        return _MIME_CATEGORIES[top]
    if top in {"text", "application"}:
        return "documents"
    return "other"


def _mask_proxy(proxy_url: str) -> str:
    """Hide the proxy password for logs/events/results."""
    try:
        parsed = urllib.parse.urlparse(proxy_url)
        if parsed.password:
            netloc = parsed.hostname or ""
            if parsed.username:
                netloc = f"{parsed.username}:***@{netloc}"
            if parsed.port:
                netloc += f":{parsed.port}"
            return urllib.parse.urlunparse(
                (parsed.scheme, netloc, parsed.path, "", "", ""))
    except Exception as exc:  # noqa: BLE001 - masking must never raise
        record_failure("service._mask_proxy", exc)
    return proxy_url


#: BrowserError lives in nomorals.browser.errors (the error taxonomy);
#: re-exported here so ``from nomorals.browser.service import BrowserError``
#: keeps working unchanged.
assert BrowserError is errors.BrowserError


# ── result dataclasses ───────────────────────────────────────────────────────


@dataclass
class DownloadResult:
    path: str
    size: int
    mime: str
    artifact_uri: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "size": self.size,
            "mime": self.mime,
            "artifact_uri": self.artifact_uri,
        }


@dataclass
class ScreenshotResult:
    path: str
    artifact_uri: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"path": self.path, "artifact_uri": self.artifact_uri}


def _ring_cap(name: str) -> int:
    from .limits import limit as _limit
    return int(_limit(name))


class _HistoryList(list):
    """Tab history: unlimited by default; NM_BROWSER_HISTORY_PER_TAB
    trims oldest entries when the owner sets it. A list subclass so
    every append site honours the cap without each remembering to."""

    def append(self, item: Any) -> None:  # type: ignore[override]
        super().append(item)
        from .limits import limit as _limit
        cap = int(_limit("history_per_tab"))
        while cap > 0 and len(self) > cap:
            del self[0]


# ── tab ──────────────────────────────────────────────────────────────────────


def _notify_action(tab: Any, description: str) -> None:
    """Fire a tab's ``on_action`` hook (live agent window). Never raises —
    a broken hook must never kill the browser task."""
    try:
        hook = getattr(tab, "on_action", None)
        if hook is not None:
            hook(description)
    except Exception:  # noqa: BLE001 - hook failures are never fatal
        _log.debug("tab on_action hook failed", exc_info=True)


class Tab:
    """One browser tab: exactly one ``tools.browser.BrowserSession`` plus the
    tab's own navigation history."""

    def __init__(self, tab_id: str, session_name: str, session: BrowserSession) -> None:
        self.tab_id = tab_id
        self.session_name = session_name
        self.session = session
        self.url: str = ""
        self.title: str = ""
        self.history: list[dict[str, Any]] = _HistoryList()
        #: last load failure that did not kill the tab (set by restore);
        #: empty when the tab loaded cleanly.
        self.error: str = ""
        #: Optional live-view hook: called with a short description after
        #: each major action (navigate/click/fill/select/check/back).
        #: ``None`` (default) = no live view; set by
        #: ``nomorals.browser.liveview.LiveView.attach``.
        self.on_action: Any = None
        #: Pacing between actions (set by the owning BrowserService).
        #: None = no pacing.
        self.pacing: Pacing | None = None

    def _pace(self, action: str) -> None:
        """Sleep the pacing cadence before an action (no-op when pacing
        is unset or disabled)."""
        if self.pacing is not None:
            self.pacing.pause(action)

    # -- navigation ----------------------------------------------------------
    def _load_page(self, url: str) -> dict[str, Any]:
        """Open the page in the wrapped session; update url/title. Raises
        a classified BrowserError on any failure (fail fast — never a
        half-loaded tab)."""
        url = (url or "").strip()
        if not url:
            raise BrowserError("navigate needs a url")
        try:
            result = self.session.open(url)
        except ToolError as exc:
            # tools.browser wraps urllib failures in ToolError — classify
            # the underlying signal, never misreport it as generic.
            raise errors.classify_exception(exc, url=url) from exc
        status = int(result.get("status") or 0)
        if status >= 400 or not result.get("ok", True):
            if status >= 400:
                raise errors.classify_http_status(
                    status, url=url,
                    html=(self.session._raw or "")[:200_000],
                    title=self.session.title or "")
            raise BrowserError(
                f"navigate {url} failed: {result.get('error') or 'unknown error'}")
        self.url = self.session.url
        self.title = self.session.title
        self.error = ""
        return result

    def navigate(self, url: str, *, retries: int = 0) -> dict[str, Any]:
        """Navigate and append to history AFTER the load succeeded.

        ``retries`` re-attempts a failed load with linear backoff (0 =
        try once). The final failure raises BrowserError — never a
        half-loaded tab.
        """
        url = (url or "").strip()
        if not url:
            raise BrowserError("navigate needs a url")
        started = time.monotonic()
        host = urllib.parse.urlsplit(url).hostname or ""
        self._pace("navigate")
        attempts = 1 + max(0, int(retries))
        last_exc: BrowserError | None = None
        result: dict[str, Any] = {}
        for attempt in range(attempts):
            try:
                result = self._load_page(url)
                last_exc = None
                break
            except BrowserError as exc:
                last_exc = exc
                if attempt < attempts - 1:
                    time.sleep(min(2.0 * (attempt + 1), 8.0))
        if last_exc is not None:
            # Bot-wall / HTTP-denial shapes are access-path slices,
            # not browser incompetence; the rest is true failure.
            denied = isinstance(last_exc, BrowserBotDetectedError) \
                or getattr(last_exc, "status", 0) in (401, 403, 429)
            record_outcome(
                "navigate", False,
                status="denied" if denied else "errored",
                detail=f"host={host} attempts={attempts} "
                       f"{type(last_exc).__name__}: {last_exc}",
                latency_ms=(time.monotonic() - started) * 1000.0)
            raise last_exc
        record_outcome(
            "navigate", True,
            detail=f"host={host} status={result.get('status', '')}",
            latency_ms=(time.monotonic() - started) * 1000.0)
        self.history.append(
            {"url": self.url, "title": self.title, "ts": time.time()})
        _emit("browser.tab.navigated", {
            "session": self.session_name,
            "tab_id": self.tab_id,
            "url": self.url,
            "title": self.title,
        })
        _notify_action(self, f"opened {self.url or url}")
        return result

    def back(self) -> dict[str, Any]:
        """Re-navigate the previous history entry. The current entry is
        dropped; the previous one is refreshed in place."""
        if len(self.history) < 2:
            raise BrowserError("no previous page in tab history")
        self.history.pop()
        prev = self.history[-1]
        result = self._load_page(prev["url"])
        prev["ts"] = time.time()
        prev["title"] = self.title
        _notify_action(self, f"went back to {self.url}")
        return result

    # -- page work (delegated to the wrapped BrowserSession) -----------------
    def _delegate(self, name: str, *args: Any, **kwargs: Any) -> Any:
        try:
            return getattr(self.session, name)(*args, **kwargs)
        except ToolError as exc:
            raise BrowserError(f"{name} on {self.url or '(no page)'} failed: {exc}") from exc

    def text(self, max_chars: int = 40000) -> dict[str, Any]:
        return self._delegate("text", max_chars=max_chars)

    def markdown(self, max_chars: int = 40000) -> dict[str, Any]:
        return self._delegate("markdown", max_chars=max_chars)

    def html(self, max_chars: int = 2_000_000) -> dict[str, Any]:
        """Raw page HTML (un-parsed markup; includes ld+json scripts)."""
        return self._delegate("html", max_chars=max_chars)

    def links(self) -> dict[str, Any]:
        return self._delegate("links")

    def click(self, target: str) -> dict[str, Any]:
        result = self._delegate("click", target=target)
        self.url = self.session.url
        self.title = self.session.title
        self.history.append(
            {"url": self.url, "title": self.title, "ts": time.time()})
        _notify_action(self, f"clicked {target!r}")
        return result

    def fill(self, name: str, value: str) -> dict[str, Any]:
        result = self._delegate("fill", name, value)
        _notify_action(self, f"filled {name!r}")
        return result

    def select(self, name: str, value: str) -> dict[str, Any]:
        """Pick a ``<select>`` dropdown option (submitted on next submit)."""
        result = self._delegate("select", name, value)
        _notify_action(self, f"selected {value!r} in {name!r}")
        return result

    def check(self, name: str, checked: bool = True) -> dict[str, Any]:
        """Check/uncheck a checkbox, or pick a radio button."""
        result = self._delegate("check", name, checked)
        _notify_action(self, f"{'checked' if checked else 'unchecked'} {name!r}")
        return result

    def check_captcha(self, *, fetch_bytes: bool = False) -> dict[str, Any]:
        """One-call captcha scan of this tab's current page HTML."""
        from ..tools.captcha import detect
        raw = getattr(self.session, "_raw", "") or ""
        found = detect(raw, self.url, fetch_bytes=fetch_bytes)
        return {"url": self.url, "count": len(found),
                "challenges": [c.summary() for c in found]}

    def upload(self, field_name: str, file_path: str) -> dict[str, Any]:
        """Stage a file for a ``<input type="file">`` field, then submit.

        This only *stages* the path (like :meth:`fill`); the multipart
        upload happens on the next :meth:`submit`. The file must exist and
        be readable — otherwise this fails fast here, not at submit time.
        """
        field_name = (field_name or "").strip()
        path = os.path.abspath(os.path.expanduser((file_path or "").strip()))
        if not field_name:
            raise BrowserError("upload needs a field name")
        if not os.path.isfile(path):
            raise BrowserError(f"upload: not a file: {file_path!r}")
        try:
            with open(path, "rb"):
                pass
        except OSError as exc:
            raise BrowserError(
                f"upload: cannot read {file_path!r}: {exc}") from exc
        return self._delegate("fill", field_name, path)

    def submit(self, target: str = "",
               uploads: dict[str, str] | None = None) -> dict[str, Any]:
        result = self._delegate("submit", target=target, uploads=uploads)
        self.url = self.session.url
        self.title = self.session.title
        self.history.append(
            {"url": self.url, "title": self.title, "ts": time.time()})
        return result

    def cookies(self) -> list[dict[str, Any]]:
        """This tab's live cookie jar as plain dicts (inspection, not just
        persistence)."""
        out: list[dict[str, Any]] = []
        for cookie in self.session.cookie_jar:
            out.append({
                "name": cookie.name,
                "value": cookie.value,
                "domain": cookie.domain,
                "path": cookie.path,
                "secure": bool(cookie.secure),
                "expires": cookie.expires,
                "http_only": bool(cookie.has_nonstandard_attr("HttpOnly")),
            })
        out.sort(key=lambda c: (c["domain"], c["path"], c["name"]))
        return out

    def set_proxy(self, proxy_url: str = "") -> dict[str, Any]:
        """Route this tab's session through ``proxy_url`` ("" = direct).

        The tab's cookie jar survives the switch."""
        return self.session.set_proxy(proxy_url)

    def extract(self, target: str = "", kind: str = "") -> dict[str, Any]:
        return self._delegate("extract", target=target, kind=kind)

    def task(self, steps: Any = None, **kwargs: Any) -> dict[str, Any]:
        """Run a multi-step task program on this tab's session."""
        return self._delegate("task", steps=steps, **kwargs)

    def state(self) -> dict[str, Any]:
        base = self._delegate("state")
        base.update({
            "tab_id": self.tab_id,
            "url": self.url,
            "title": self.title,
            "history": [dict(h) for h in self.history],
            "error": self.error,
        })
        return base

    def close(self) -> None:
        """Persist cookies and release the wrapped session."""
        self.session.close()

    def to_dict(self) -> dict[str, Any]:
        return {
            "tab_id": self.tab_id,
            "url": self.url,
            "title": self.title,
            "history": [dict(h) for h in self.history],
        }


# ── session handle ───────────────────────────────────────────────────────────

# Playwright install hint, same shape as the screenshot() fail-fast.
_PLAYWRIGHT_HINT = (
    "rendered tabs require the 'playwright' package and a chromium build: "
    "pip install playwright && playwright install chromium"
)

#: goto timeout for rendered tabs (Cloudflare-guarded pages can be slow).
_RENDERED_GOTO_TIMEOUT_MS = 60_000

#: sentinel for "no arg passed" (None is a legitimate JS arg).
_MISSING: Any = object()

#: wait_until values playwright accepts for page.goto().
_GOTO_WAIT_UNTIL = frozenset({"load", "domcontentloaded", "networkidle", "commit"})

#: Basic anti-detection for rendered tabs. Realistic user agent, viewport,
#: locale, timezone, the AutomationControlled blink flag disabled, and
#: navigator.webdriver hidden — enough to stop flagging the obvious
#: headless-Chromium tells, without fingerprint-spoofing rabbit holes.
_DEFAULT_STEALTH: dict[str, Any] = {
    "enabled": True,
    "user_agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "viewport": {"width": 1366, "height": 768},
    "locale": "en-US",
    "timezone_id": "Africa/Lagos",
    # Device shape (Track A item 6): applied to the Playwright
    # context, so a mobile preset is actually mobile (touch,
    # device scale factor) instead of a desktop context wearing
    # a mobile UA.
    "is_mobile": False,
    "has_touch": False,
    "device_scale_factor": 1.0,
}
_STEALTH_KEYS = frozenset(_DEFAULT_STEALTH)

#: init script hiding the classic headless tell.
_WEBDRIVER_HIDE_JS = (
    "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
)

#: window.chrome runtime stub — real Chrome exposes this; headless
#: Chromium's object is missing or incomplete, and bot scripts check.
_CHROME_RUNTIME_JS = """(() => {
  if (window.chrome && window.chrome.runtime) return;
  window.chrome = window.chrome || {};
  window.chrome.runtime = {
    onMessage: { addListener: function () {}, removeListener: function () {} },
    onConnect: { addListener: function () {} },
    sendMessage: function () {},
    connect: function () {
      return { onMessage: { addListener: function () {} }, postMessage: function () {} };
    },
  };
  window.chrome.loadTimes = window.chrome.loadTimes || function () { return {}; };
  window.chrome.csi = window.chrome.csi || function () { return {}; };
  window.chrome.app = window.chrome.app || {};
})();"""

#: Realistic plugin list — headless Chromium reports zero plugins.
_PLUGINS_SPOOF_JS = """(() => {
  const makePlugin = (name, filename, description) => {
    const p = { name, filename, description, length: 1,
                item: function () { return null; },
                namedItem: function () { return null; } };
    return p;
  };
  const plugins = [
    makePlugin('PDF Viewer', 'internal-pdf-viewer', 'Portable Document Format'),
    makePlugin('Chrome PDF Viewer', 'mhjfbmdgcfjbbpaeojofohoefgiehjai', ''),
    makePlugin('Native Client', 'internal-nacl-plugin', ''),
  ];
  plugins.item = function (i) { return this[i] || null; };
  plugins.namedItem = function (n) {
    return this.find((p) => p.name === n) || null;
  };
  Object.defineProperty(navigator, 'plugins', { get: () => plugins });
  Object.defineProperty(navigator, 'mimeTypes', {
    get: () => ({ length: 0, item: function () { return null; },
                  namedItem: function () { return null; } }),
  });
})();"""

#: Permissions override — headless denies everything; real browsers vary.
_PERMISSIONS_SPOOF_JS = """(() => {
  try {
    const original = navigator.permissions && navigator.permissions.query;
    if (!original) return;
    const grants = { notifications: 'granted', geolocation: 'prompt',
                     camera: 'prompt', microphone: 'prompt' };
    navigator.permissions.query = function (params) {
      const name = params && params.name;
      if (name && Object.prototype.hasOwnProperty.call(grants, name)) {
        return Promise.resolve({ state: grants[name] });
      }
      return original.call(this, params);
    };
  } catch (e) {}
})();"""

#: chromium flags for rendered tabs (stealth).
_STEALTH_CHROME_ARGS = ["--disable-blink-features=AutomationControlled"]

#: chromium flags every rendered-tab launch carries.  The live box
#: is 2 vCPU / 2 GB: ``--disable-dev-shm-usage`` keeps the renderer
#: out of the tiny /dev/shm, ``--no-sandbox`` drops the sandbox
#: (the tab runs as the owner's own process), ``--disable-gpu``
#: skips GPU process bring-up on a box with no GPU.  A launch that
#: cannot complete in 60 s on this box is not going to complete in
#: 180 s either — the launch timeout fails fast instead of burning
#: the whole download attempt on a dead launch.
_LAUNCH_TIMEOUT_MS = 60_000
_LOW_RESOURCE_CHROME_ARGS = [
    "--no-sandbox",
    "--disable-dev-shm-usage",
    "--disable-gpu",
]


def _free_loopback_port() -> int:
    """A free 127.0.0.1 port for the browser's CDP endpoint
    (bind 0, read, close). Best effort: the launcher binds it
    promptly; a race is an honest launch error."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


#: Fallback accessibility-tree walker for snapshot() when the driver has
#: no aria_snapshot (older playwright). Produces the same ref-handle
#: shape as playwright's tree — ``- role "name" [ref=fN]`` — so agents
#: interact identically either way.
_SNAPSHOT_FALLBACK_JS = """() => {
  const lines = [];
  let n = 0;
  const seen = new Set();
  const nameOf = (el) => {
    const aria = el.getAttribute('aria-label');
    if (aria) return aria.trim().slice(0, 80);
    const tag = (el.tagName || '').toUpperCase();
    if (tag === 'INPUT' || tag === 'TEXTAREA') {
      const ph = el.getAttribute('placeholder');
      if (ph) return ph.trim().slice(0, 80);
      if (el.value && !/password/i.test(el.type || ''))
        return String(el.value).slice(0, 40);
    }
    if (tag === 'IMG') return (el.getAttribute('alt') || '').slice(0, 80);
    const t = (el.innerText || '').trim().replace(/\\s+/g, ' ');
    return t.slice(0, 80);
  };
  const roleOf = (el) => {
    const r = el.getAttribute('role');
    if (r) return r;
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
    if (tag === 'FORM') return 'form';
    return '';
  };
  const walk = (node, depth) => {
    if (depth > 10 || lines.length >= 500) return;
    let kids = [];
    try { kids = node.children || []; } catch (e) { return; }
    for (const el of kids) {
      if (seen.has(el)) continue;
      seen.add(el);
      try { if (el.shadowRoot) walk(el.shadowRoot, depth + 1); } catch (e) {}
      const role = roleOf(el);
      const interactive = role && role !== 'heading' && role !== 'img'
        && role !== 'form';
      const ref = interactive ? ('f' + (++n)) : '';
      if (role) {
        const nm = nameOf(el);
        lines.push('  '.repeat(Math.min(depth, 6)) + '- ' + role
          + (nm ? ' "' + nm.replace(/"/g, "'") + '"' : '')
          + (ref ? ' [ref=' + ref + ']' : ''));
        if (ref) {
          let sel = el.tagName.toLowerCase();
          if (el.id) sel += '#' + el.id;
          else {
            const parent = el.parentElement;
            if (parent) {
              const sibs = Array.from(parent.children).filter(
                (s) => s.tagName === el.tagName);
              if (sibs.length > 1) sel += ':nth-of-type(' + (sibs.indexOf(el) + 1) + ')';
            }
          }
          lines.push('__REF__' + ref + '__SEL__' + sel);
        }
      }
      walk(el, depth + 1);
    }
  };
  walk(document.body || document.documentElement, 0);
  return lines.join('\\n');
}"""

#: snapshot() caps the tree so one call cannot flood the caller.


def _merge_stealth(base: dict[str, Any] | None,
                  override: dict[str, Any] | None) -> dict[str, Any]:
    """Merge stealth profiles over the defaults. Unknown keys fail fast —
    a silently ignored profile entry is a lie about what's applied."""
    merged = dict(_DEFAULT_STEALTH)
    for profile in (base, override):
        if not profile:
            continue
        unknown = set(profile) - _STEALTH_KEYS
        if unknown:
            raise BrowserError(
                f"unknown stealth profile keys: {sorted(unknown)} "
                f"(known: {sorted(_STEALTH_KEYS)})")
        merged.update(profile)
    viewport = merged.get("viewport")
    if merged.get("enabled") and not (
            isinstance(viewport, dict) and viewport.get("width")
            and viewport.get("height")):
        raise BrowserError("stealth viewport must be {width, height}")
    return merged


def _require_playwright_sync():
    """The playwright sync API factory, or a BrowserError that says exactly
    how to get it. Never imports playwright at module load.

    A missing engine is self-provisioned first (owner doctrine,
    :mod:`nomorals.browser.provision`): one bounded install attempt
    per process, and the hint below stands only when provisioning
    could not land the engine on this host/profile.
    """
    from .provision import ensure_playwright, playwright_usable

    if not playwright_usable():
        ensure_playwright()
    if importlib.util.find_spec("playwright") is None:
        raise BrowserError(_PLAYWRIGHT_HINT)
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise BrowserError(_PLAYWRIGHT_HINT) from exc
    return sync_playwright


def _playwright_proxy_config(proxy_url: str) -> dict[str, Any] | None:
    """Playwright's ``launch(proxy=...)`` dict from a proxy URL (userinfo
    becomes username/password). None when no proxy is configured."""
    proxy_url = (proxy_url or "").strip()
    if not proxy_url:
        return None
    parsed = urllib.parse.urlparse(
        proxy_url if "://" in proxy_url else f"http://{proxy_url}")
    if not parsed.hostname:
        raise BrowserError(f"bad proxy URL {proxy_url!r}")
    server = f"{parsed.scheme or 'http'}://{parsed.hostname}"
    if parsed.port:
        server += f":{parsed.port}"
    cfg: dict[str, Any] = {"server": server}
    if parsed.username:
        cfg["username"] = urllib.parse.unquote(parsed.username)
    if parsed.password:
        cfg["password"] = urllib.parse.unquote(parsed.password)
    return cfg


class RenderedTab:
    """A playwright-backed tab with the same navigate/text/links shape as
    :class:`Tab`, rendered through real headless Chromium.

    Plain-HTTP tabs cannot pass Cloudflare managed challenges ("Just a
    moment..."); a rendered tab executes the page's JavaScript and keeps
    cookies via playwright's ``storage_state``, persisted to the session's
    cookie directory so logins survive restarts. ``storage_state`` also
    carries the page's ``localStorage``/``sessionStorage`` origins, so
    sites that stash tokens in localStorage resume logged-in too.

    Stealth: unless disabled via the ``stealth`` profile, the tab launches
    chromium with a realistic user agent, viewport, locale, and timezone,
    disables the AutomationControlled blink feature, and hides
    ``navigator.webdriver`` — plus a ``window.chrome`` runtime stub, a
    realistic ``navigator.plugins`` list, and a permissions override. These
    hide the cheap, obvious headless tells; they do not forge a different
    device's fingerprint.

    Telemetry: console messages, network requests/responses, and dialogs
    are captured from page creation into ring buffers (see
    :meth:`console_messages`, :meth:`network_requests`, :meth:`dialogs`) —
    the evidence trio for debugging agent runs. Unexpected dialogs
    (alert/confirm/prompt) are auto-accepted by default and recorded, so
    a stray ``alert()`` never hangs automation; :meth:`set_dialog_policy`
    changes that.

    Error recovery: ``navigate`` retries with backoff; when
    ``shot_on_error`` is true (default), a failed navigate/fill/click/
    submit/select/check captures a screenshot AND a DOM dump into the
    session's screenshots dir and the error message names both paths, so
    the failure is debuggable instead of a bare timeout.
    """

    def __init__(
        self,
        tab_id: str,
        session_name: str,
        storage_state_path: str | os.PathLike[str],
        playwright: Any,
        proxy: str = "",
        *,
        stealth: dict[str, Any] | None = None,
        shot_on_error: bool = True,
        retries: int = 2,
        cookie_estate: Any = None,
        extra_init_scripts: list[str] | None = None,
        extra_launch_args: list[str] | None = None,
        geolocation: dict[str, Any] | None = None,
        estate_fail_closed: bool = False,
        estate_source: str | None = None,
    ) -> None:
        self.tab_id = tab_id
        self.session_name = session_name
        self.url: str = ""
        self.title: str = ""
        self.history: list[dict[str, Any]] = _HistoryList()
        #: last load failure (set by navigate); empty when the tab is clean.
        self.error: str = ""
        #: Optional live-view hook — see ``Tab.on_action``.
        self.on_action: Any = None
        self._storage_state_path = Path(storage_state_path)
        #: started driver object (owns .chromium); owned by the service.
        self._playwright = playwright
        #: proxy URL for this tab's chromium ("" = direct).
        self._proxy = (proxy or "").strip()
        #: merged stealth profile (see _merge_stealth).
        self._stealth = _merge_stealth(None, stealth)
        #: capture screenshot+DOM on action failure.
        self.shot_on_error = bool(shot_on_error)
        #: navigate retries after the first attempt (0 = try once).
        self.retries = max(0, int(retries))
        #: pacing between mutating actions (shared with the service).
        self.pacing: Pacing | None = None
        #: directory auto-captured downloads are saved to (None disables).
        self._download_dir: Path | None = None
        #: sink called with each auto-captured download record dict.
        self._on_auto_download: Any = None
        #: True while trigger_download() runs its explicit expect_download
        #: click — the context-level auto-capture must not double-save it.
        self._auto_suppress = False
        #: ring buffers for page telemetry (capped; oldest dropped first).
        self._console_log: list[dict[str, Any]] = []
        self._network_log: list[dict[str, Any]] = []
        self._dialog_log: list[dict[str, Any]] = []
        #: dialog policy: accept (default) | dismiss | record. "record"
        #: leaves the dialog open and only logs it — the caller must
        #: handle it, or the page will hang on the modal.
        self._dialog_policy = "accept"
        #: ref -> playwright selector from the last snapshot() call, so
        #: click/fill/hover accept "ref:e7" targets.
        self._snap_refs: dict[str, str] = {}
        #: The unified cookie estate (Navigator A6), injected
        #: by the service; None = opened lazily from the home
        #: DB on first use (failure cached, file fallback) —
        #: unless ``estate_fail_closed`` (Devon's tabs), where
        #: a missing estate raises instead of falling back to
        #: the home DB.
        self._cookie_estate = cookie_estate
        self._estate_failed = False
        self._estate_fail_closed = bool(estate_fail_closed)
        #: The estate ``source`` this tab writes as and seeds
        #: from (``devon-profile:<name>`` for a Devon profile
        #: tab — per-profile scoping; None = the shared
        #: ``service`` source, the old unscoped behaviour).
        from ..storage.cookie_estate import SOURCE_SERVICE

        self._estate_source = (
            (estate_source or "").strip() or SOURCE_SERVICE)
        self._browser: Any = None
        self._context: Any = None
        self._page: Any = None
        #: Extra init scripts for the context (Devon's per-profile
        #: canvas-noise script, ...). Shipped with the stealth
        #: script below; [] = none. A script that throws never
        #: breaks the launch — the join is best-effort.
        self._extra_init_scripts = [
            str(s) for s in (extra_init_scripts or []) if str(s).strip()
        ]
        #: Extra Chromium launch flags for this tab (Devon's
        #: WebRTC policy, ...). Flag-only: a proxy password must
        #: NEVER appear here — the proxy travels in Playwright's
        #: launch(proxy=...) dict, not in argv.
        self._extra_launch_args = [
            str(a) for a in (extra_launch_args or []) if str(a).strip()
        ]
        #: Geolocation for the context (Devon's proxy alignment:
        #: exit-country lat/lon). None = the context reports no
        #: geolocation override.
        self._geolocation = (dict(geolocation) if isinstance(
            geolocation, dict) else None)
        #: CDP port this tab's chromium listens on (loopback), or
        #: None before the browser is launched. The takeover
        #: transport attaches its screencast here; the port is
        #: loopback-only, never exposed by the takeover link.
        self._cdp_port: int | None = None

    @property
    def cdp_http_url(self) -> str:
        """This tab's CDP HTTP endpoint (``http://127.0.0.1:<port>``),
        or ``""`` before the browser is launched. Loopback-only."""
        if self._cdp_port is None:
            return ""
        return f"http://127.0.0.1:{self._cdp_port}"

    # -- page telemetry ------------------------------------------------------
    def _remember(self, buf: list[dict[str, Any]], entry: dict[str, Any],
                  cap: int) -> None:
        buf.append(entry)
        if cap > 0 and len(buf) > cap:
            del buf[: len(buf) - cap]

    def _on_console_msg(self, msg: Any) -> None:
        try:
            text = msg.text if isinstance(msg.text, str) else str(msg.text())
        except Exception as exc:  # noqa: BLE001 - cosmetic
            record_failure("service._on_console_msg.text", exc)
            text = ""
        try:
            kind = msg.type if isinstance(msg.type, str) else str(msg.type())
        except Exception as exc:  # noqa: BLE001 - cosmetic
            record_failure("service._on_console_msg.kind", exc)
            kind = ""
        try:
            loc = msg.location or {}
        except Exception as exc:  # noqa: BLE001 - cosmetic
            record_failure("service._on_console_msg.loc", exc)
            loc = {}
        self._remember(self._console_log, {
            "type": kind or "log",
            "text": (text or "")[:2000],
            "location": {k: loc.get(k) for k in ("url", "lineNumber",
                                                "columnNumber")
                         if isinstance(loc, dict)},
            "ts": time.time(),
        }, _ring_cap("ring_console"))

    def _on_request(self, request: Any) -> None:
        try:
            url = request.url
            method = request.method
        except Exception as exc:  # noqa: BLE001 - cosmetic
            record_failure("service._on_request", exc)
            return
        self._remember(self._network_log, {
            "kind": "request",
            "method": method if isinstance(method, str) else str(method),
            "url": url if isinstance(url, str) else str(url),
            "ts": time.time(),
        }, _ring_cap("ring_network"))

    def _on_response(self, response: Any) -> None:
        try:
            url = response.url
            status = response.status
        except Exception as exc:  # noqa: BLE001 - cosmetic
            record_failure("service._on_response", exc)
            return
        try:
            request = response.request
            method = request.method if request else ""
        except Exception as exc:  # noqa: BLE001 - cosmetic
            record_failure("service._on_response.method", exc)
            method = ""
        entry: dict[str, Any] = {
            "kind": "response",
            "method": method if isinstance(method, str) else str(method),
            "url": url if isinstance(url, str) else str(url),
            "status": int(status) if isinstance(status, int) else status,
            "ts": time.time(),
        }
        # Media evidence for the download ladder's capture stage:
        # what the response SAYS it is (content type / length) is
        # how a media request is told from page furniture in the
        # log.  Headers are best-effort — a response that won't
        # give them up still logs its URL/status as before.
        try:
            headers = response.headers or {}
            ctype = str(headers.get("content-type") or "")
            if ctype:
                entry["content_type"] = ctype
            clen = headers.get("content-length")
            if clen is not None:
                entry["content_length"] = int(clen)
        except Exception as exc:  # noqa: BLE001 - cosmetic
            record_failure("service._on_response.headers", exc)
        self._remember(self._network_log, entry, _ring_cap("ring_network"))

    def _on_dialog(self, dialog: Any) -> None:
        try:
            kind = dialog.type
            message = dialog.message
        except Exception as exc:  # noqa: BLE001 - cosmetic
            record_failure("service._on_dialog", exc)
            kind, message = "", ""
        record = {
            "type": kind if isinstance(kind, str) else str(kind),
            "message": (message if isinstance(message, str)
                        else str(message))[:2000],
            "policy": self._dialog_policy,
            "ts": time.time(),
        }
        self._remember(self._dialog_log, record, _ring_cap("ring_dialogs"))
        if self._dialog_policy == "record":
            return  # caller handles it; the page stays on the modal
        try:
            if self._dialog_policy == "dismiss":
                dialog.dismiss()
            else:
                dialog.accept()
        except Exception as exc:  # noqa: BLE001 - dialog handling best-effort
            _log.debug("rendered tab %s: dialog %s failed: %r",
                       self.tab_id, self._dialog_policy, exc)

    def _pace(self, action: str) -> None:
        """Sleep the pacing cadence before an action (no-op when pacing
        is unset or disabled)."""
        if self.pacing is not None:
            self.pacing.pause(action)

    def _can_evaluate(self) -> bool:
        """True when the page driver can run JavaScript (duck-typed
        drivers may not — verification then degrades to unverified
        instead of raising)."""
        page = self._page
        return page is not None and callable(getattr(page, "evaluate", None))

    # -- browser lifecycle ---------------------------------------------------
    def _estate(self) -> Any:
        """The tab's cookie estate, or None when the home DB
        cannot be opened.  Never raises — the storage-state
        file is the fallback, never a launch failure — EXCEPT
        for a fail-closed tab (Devon's): there a missing
        estate raises :class:`BrowserError` instead of
        silently opening the home estate (Track A L1). The
        fail-closed raise is what stops a Devon tab seeding
        from the user's cookies; the plain service keeps the
        old fallback, because the home estate IS its estate."""
        if self._cookie_estate is not None:
            return self._cookie_estate
        if self._estate_failed:
            if self._estate_fail_closed:
                raise BrowserError(
                    "this tab's cookie estate cannot be opened — "
                    "refusing to fall back to the home estate")
            return None
        try:
            from ..storage.cookie_estate import home_estate

            # <service data dir>/cookies/<session>/playwright-storage.json
            data_dir = self._storage_state_path.parent.parent.parent
            self._cookie_estate = home_estate(
                legacy_roots={"service_data_dir": str(data_dir)})
            return self._cookie_estate
        except Exception as exc:  # noqa: BLE001 - estate is an enhancement
            self._estate_failed = True
            if self._estate_fail_closed:
                raise BrowserError(
                    "this tab's cookie estate cannot be opened — "
                    f"refusing to fall back to the home estate: {exc}"
                ) from exc
            return None

    def _origins_only_state(self) -> dict[str, Any] | None:
        """The saved storage state with its cookies STRIPPED —
        origins (localStorage) only.  Cookies live in the
        unified estate since A6; the file is no longer a
        cookie store, and a stale file cookie must never
        resurrect a cleared login.  None when no state
        file exists or it cannot be read."""
        if not self._storage_state_path.is_file():
            return None
        try:
            payload = json.loads(
                self._storage_state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(payload, dict):
            return None
        return {"cookies": [], "origins": payload.get("origins") or []}

    def _seed_estate_cookies(self) -> None:
        """Seed the fresh context from the unified estate (all
        domains — the browser itself scopes cookies per
        domain, so a webnav login is live in a rendered tab
        with no per-site wiring).  A tab with a per-profile
        estate source (a Devon profile tab) seeds ONLY its
        own source's rows — profile A's login is never live
        in profile B's tab (Track A L2); unscoped rows
        (``source="service"``, written before scoping) seed
        into no profile.  Best-effort for the plain service:
        a seeding failure leaves the tab working logged-out,
        never a launch failure.  Fail-closed tabs raise
        instead: refusing to seed is the whole point there."""
        if self._context is None:
            return
        estate = self._estate()
        if estate is None:
            if self._estate_fail_closed:
                raise BrowserError(
                    "refusing to open this tab: its cookie estate "
                    "cannot be opened, and falling back to the "
                    "home estate (or to no cookies) would hide "
                    "whose logins the tab carries")
            return
        try:
            from ..storage.cookie_estate import (
                SOURCE_SERVICE, playwright_cookie_payload)

            if self._estate_source == SOURCE_SERVICE:
                # Unscoped tabs keep the old behaviour: every
                # live record seeds (the shared estate is
                # theirs by design).
                records = estate.cookies_for()
            else:
                try:
                    records = estate.cookies_for(
                        source=self._estate_source)
                except TypeError:
                    # A duck-typed estate without the source
                    # filter: filter here instead.
                    records = [r for r in estate.cookies_for()
                               if str(r.get("source") or "")
                               == self._estate_source]
            if not records:
                return
            add = getattr(self._context, "add_cookies", None)
            if callable(add):
                add(playwright_cookie_payload(records))
        except BrowserError:
            raise
        except Exception as exc:  # noqa: BLE001 - seeding best effort
            if self._estate_fail_closed:
                raise BrowserError(
                    "refusing to open this tab: estate cookie "
                    f"seeding failed: {exc}") from exc
            _log.debug("rendered tab %s: estate cookie seed failed: %s",
                       self.tab_id, exc)

    def _ensure_page(self) -> Any:
        """Launch this tab's browser (once) and return the page. Fail fast:
        a launch failure raises BrowserError, never None."""
        if self._page is not None:
            return self._page
        try:
            launch_kwargs: dict[str, Any] = {
                "headless": True,
                "timeout": _LAUNCH_TIMEOUT_MS,
                "args": list(_LOW_RESOURCE_CHROME_ARGS),
            }
            if self._stealth.get("enabled"):
                launch_kwargs["args"].extend(_STEALTH_CHROME_ARGS)
            if self._extra_launch_args:
                launch_kwargs["args"].extend(self._extra_launch_args)
            # CDP on a free loopback port: the takeover transport
            # attaches its screencast here (no per-second
            # screenshots). The port is loopback-only.
            self._cdp_port = _free_loopback_port()
            launch_kwargs["args"].append(
                f"--remote-debugging-port={self._cdp_port}")
            proxy_cfg = _playwright_proxy_config(self._proxy)
            if proxy_cfg:
                launch_kwargs["proxy"] = proxy_cfg
            self._browser = self._playwright.chromium.launch(**launch_kwargs)
            ctx_kwargs: dict[str, Any] = {}
            state = self._origins_only_state()
            if state is not None and self._estate() is None:
                # Estate unreachable: the file stays the cookie
                # store for this tab (the legacy fallback), so a
                # login earned earlier is not dropped.
                ctx_kwargs["storage_state"] = str(
                    self._storage_state_path)
            elif state is not None:
                # Origins only — cookies arrive from the estate
                # via _seed_estate_cookies below.
                ctx_kwargs["storage_state"] = state
            if self._stealth.get("enabled"):
                ctx_kwargs.update({
                    "user_agent": self._stealth["user_agent"],
                    "viewport": dict(self._stealth["viewport"]),
                    "locale": self._stealth["locale"],
                    "timezone_id": self._stealth["timezone_id"],
                    # Device shape (Track A item 6): a mobile
                    # preset gets a mobile context, not a
                    # desktop one wearing a mobile UA.
                    "is_mobile": bool(self._stealth.get("is_mobile")),
                    "has_touch": bool(self._stealth.get("has_touch")),
                    "device_scale_factor": float(
                        self._stealth.get("device_scale_factor") or 1.0),
                })
            if self._geolocation:
                ctx_kwargs["geolocation"] = dict(self._geolocation)
            self._context = self._browser.new_context(**ctx_kwargs)
            if self._geolocation:
                grant = getattr(self._context, "grant_permissions", None)
                if callable(grant):
                    grant(["geolocation"])
            self._seed_estate_cookies()
            add_init = getattr(self._context, "add_init_script", None)
            if callable(add_init) and self._stealth.get("enabled"):
                # Every stealth script is a passive property stub that
                # hides the automation tell — none forges a device's
                # fingerprint. The languages stub follows the locale so
                # navigator.languages agrees with Accept-Language. All
                # stubs ship as ONE init script.
                locale = str(self._stealth.get("locale") or "en-US")
                stealth_script = "\n".join([
                    _WEBDRIVER_HIDE_JS,
                    _CHROME_RUNTIME_JS,
                    _PLUGINS_SPOOF_JS,
                    ("Object.defineProperty(navigator, 'languages', "
                     f"{{ get: () => [{locale!r}, 'en'] }});"),
                    _PERMISSIONS_SPOOF_JS,
                    *self._extra_init_scripts,
                ])
                try:
                    add_init(stealth_script)
                except Exception as exc:  # noqa: BLE001 - best effort
                    _log.debug("rendered tab %s: stealth init failed: %r",
                               self.tab_id, exc)
            self._page = self._context.new_page()
            # Page telemetry: console, network, and dialogs from creation.
            on_page = getattr(self._page, "on", None)
            if callable(on_page):
                for event, handler in (
                        ("console", self._on_console_msg),
                        ("request", self._on_request),
                        ("response", self._on_response),
                        ("dialog", self._on_dialog)):
                    try:
                        on_page(event, handler)
                    except Exception as exc:  # noqa: BLE001 - best effort
                        _log.debug("rendered tab %s: %s listener failed: %r",
                                   self.tab_id, event, exc)
            # Intercept download events at the context level: any download
            # the page triggers (JS blob saves, location-href file hits,
            # not just explicit trigger_download clicks) is auto-captured
            # into the session download dir and reported to the service.
            on_event = getattr(self._context, "on", None)
            if callable(on_event):
                try:
                    on_event("download", self._handle_auto_download)
                except Exception as exc:  # noqa: BLE001 - best effort
                    _log.debug("rendered tab %s: download listener failed: %r",
                               self.tab_id, exc)
            # NOTE: the page created above (with the telemetry
            # listeners attached) IS the tab's page.  A second
            # new_page() here would orphan it — a leaked renderer
            # process per launch, and a returned page with no
            # listeners, so _network_log stays empty and the
            # downloader's rendered capture can never find media.
        except Exception as exc:  # noqa: BLE001 - launch errors are opaque
            self._teardown_quiet()
            raise BrowserError(
                f"rendered tab could not launch chromium: {exc}. "
                f"{_PLAYWRIGHT_HINT}"
            ) from exc
        return self._page

    def _teardown_quiet(self) -> None:
        for attr in ("_page", "_context", "_browser"):
            obj = getattr(self, attr)
            setattr(self, attr, None)
            if obj is None:
                continue
            close = getattr(obj, "close", None)
            if callable(close):
                try:
                    close()
                except Exception as exc:  # noqa: BLE001 - teardown best effort
                    record_failure("service._teardown_quiet.close", exc)
                    _log.debug("rendered tab teardown %s.close failed", attr)

    def _handle_auto_download(self, download: Any) -> None:
        """Context-level download handler: save the file and report it.

        Never raises — a broken capture must not kill the page. Downloads
        triggered via :meth:`trigger_download` set ``_auto_suppress`` so
        they are saved exactly once (through the explicit path).
        """
        if self._auto_suppress:
            return
        if self._download_dir is None:
            _log.debug("rendered tab %s: download ignored (no download dir)",
                       self.tab_id)
            return
        try:
            suggested = str(
                getattr(download, "suggested_filename", "") or "download.bin")
            safe = "".join(c if (c.isalnum() or c in "._-") else "_"
                           for c in suggested).strip("._") or "download.bin"
            dest = self._download_dir
            dest.mkdir(parents=True, exist_ok=True)
            out = dest / f"{int(time.time() * 1000)}-{safe}"
            download.save_as(str(out))
            size = out.stat().st_size if out.is_file() else 0
            if size == 0:
                _log.warning("rendered tab %s: auto-captured download %r "
                             "produced no file", self.tab_id, suggested)
                return
            record = {
                "path": str(out),
                "size": size,
                "suggested_filename": suggested,
                "url": self.url,
                "trigger": "auto",
            }
            sink = self._on_auto_download
            if callable(sink):
                try:
                    sink(record)
                except Exception as exc:  # noqa: BLE001 - sink is bookkeeping
                    _log.warning("rendered tab %s: download sink failed: %r",
                                 self.tab_id, exc)
            _log.info("rendered tab %s: auto-captured download %r -> %s "
                      "(%d bytes)", self.tab_id, suggested, out, size)
        except Exception as exc:  # noqa: BLE001 - capture never kills the page
            _log.warning("rendered tab %s: auto-capture of download failed: %r",
                         self.tab_id, exc)

    # -- error recovery --------------------------------------------------------
    def _fail_snapshot(self, action: str) -> dict[str, str]:
        """Capture a screenshot AND a DOM dump of the current page into the
        session's screenshots dir. Best-effort (never raises); returns the
        paths that were actually written, so the caller can name them in
        the error message."""
        paths: dict[str, str] = {}
        if not self.shot_on_error or self._page is None:
            return paths
        dest_dir = (Path(self._storage_state_path).parent.parent
                    / "screenshots" / self.session_name)
        try:
            dest_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            return paths
        stamp = int(time.time() * 1000)
        shot = dest_dir / f"error-{self.tab_id}-{stamp}.png"
        try:
            self._page.screenshot(path=str(shot))
        except Exception as exc:  # noqa: BLE001 - snapshot best effort
            _log.debug("error snapshot screenshot failed: %s", exc)
        else:
            if shot.is_file() and shot.stat().st_size:
                paths["screenshot"] = str(shot)
        dom_path = dest_dir / f"error-{self.tab_id}-{stamp}.html"
        try:
            dom = self._page.content()
        except Exception as exc:  # noqa: BLE001 - snapshot best effort
            _log.debug("error snapshot DOM dump failed: %s", exc)
        else:
            try:
                dom_path.write_text(dom or "", encoding="utf-8")
            except OSError as exc:
                _log.debug("error snapshot DOM write failed: %s", exc)
            else:
                paths["dom"] = str(dom_path)
        return paths

    def _action_error(self, action: str, exc: Exception,
                      detail: str = "") -> BrowserError:
        """Wrap an action failure: snapshot the page, classify the cause,
        then raise a typed BrowserError that names exactly what failed,
        which taxonomy bucket it falls in, and where the evidence is.

        Classification never misreports: already-typed errors keep their
        type; network signals become BrowserNetworkError; anything else
        stays a plain BrowserError with the raw message.
        """
        paths = self._fail_snapshot(action)
        where = ""
        if paths:
            where = " (evidence: " + ", ".join(
                f"{k}={v}" for k, v in paths.items()) + ")"
        typed = errors.classify_exception(exc, url=self.url or "",
                                          evidence=paths)
        msg = (f"rendered {action} on {self.url or '(no page)'} failed"
               + (f" — {detail}" if detail else "")
               + f": {typed}{where}")
        return typed.with_message(msg)

    def _persist_state(self) -> dict[str, Any]:
        """Write the session's state: cookies land in the
        unified estate, the storage file keeps origins only
        (it is no longer a cookie store).  When the estate
        cannot be reached, the file keeps the full state —
        the legacy fallback — so the login is never dropped.
        Drivers that only honour the path form of
        ``storage_state`` keep the legacy call shape.
        Returns the path plus how many cookies were
        harvested into the estate."""
        if self._context is None:
            raise BrowserError("rendered tab has no browser context yet — "
                               "navigate first")
        self._storage_state_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            state = self._context.storage_state()
        except Exception as exc:  # noqa: BLE001 - persistence errors opaque
            raise BrowserError(
                f"could not persist rendered session state: {exc}") from exc
        if not isinstance(state, dict):
            # The driver did not return a state dict (a fake
            # that only records the path call): keep the
            # legacy call shape so its contract holds.
            try:
                self._context.storage_state(
                    path=str(self._storage_state_path))
            except Exception as exc:  # noqa: BLE001 - opaque
                raise BrowserError(
                    f"could not persist rendered session state: {exc}"
                ) from exc
            return {"path": str(self._storage_state_path),
                    "harvested": False, "cookies": 0}
        cookies = state.get("cookies") or []
        origins = state.get("origins") or []
        harvested = False
        if cookies:
            try:
                estate = self._estate()
            except BrowserError:
                # Fail-closed tab whose estate cannot be
                # opened: the cookies stay in this tab's own
                # per-session file below (they are this
                # profile's, never the home estate's) — the
                # harvest is skipped, the login is not lost,
                # and nothing is written to the home estate.
                estate = None
            if estate is not None:
                try:
                    # Harvest under this tab's source, so the
                    # next tab on the same profile seeds them
                    # back — and no other profile does.
                    estate.upsert(cookies,
                                  source=self._estate_source)
                    harvested = True
                except Exception as exc:  # noqa: BLE001 - estate
                    # failure falls back to the file below
                    _log.debug("rendered tab %s: estate harvest failed: %s",
                               self.tab_id, exc)
        payload = {"cookies": [] if harvested else cookies,
                   "origins": origins}
        try:
            self._storage_state_path.write_text(
                json.dumps(payload), encoding="utf-8")
        except Exception as exc:  # noqa: BLE001 - persistence errors opaque
            raise BrowserError(
                f"could not persist rendered session state: {exc}") from exc
        return {"path": str(self._storage_state_path),
                "harvested": harvested,
                "cookies": len(cookies)}

    def persist(self) -> dict[str, Any]:
        """Flush cookies AND localStorage to the session's storage file
        right now (close() also does this). Returns the path written."""
        return self._persist_state()

    # -- navigation ----------------------------------------------------------
    def navigate(self, url: str, *, wait_until: str = "domcontentloaded",
                 retries: int | None = None) -> dict[str, Any]:
        """Render the page and append to history AFTER the load succeeded.

        ``wait_until``: load|domcontentloaded|networkidle|commit —
        "networkidle" for JS-heavy pages whose content arrives after the
        DOM is parsed. Failed loads retry ``retries`` times (default: the
        tab's ``retries``) with linear backoff; the final failure raises a
        BrowserError naming the captured screenshot/DOM evidence.
        """
        url = (url or "").strip()
        if not url:
            raise BrowserError("navigate needs a url")
        if wait_until not in _GOTO_WAIT_UNTIL:
            raise BrowserError(
                f"unknown wait_until {wait_until!r} "
                f"(want one of {sorted(_GOTO_WAIT_UNTIL)})")
        page = self._ensure_page()
        self._pace("navigate")
        attempts = 1 + max(0, self.retries if retries is None else retries)
        last_exc: Exception | None = None
        for attempt in range(attempts):
            try:
                self._goto_once(page, url, wait_until)
                last_exc = None
                break
            except BrowserNetworkError as exc:
                # Network blips are the only failures worth retrying.
                last_exc = exc
                if attempt < attempts - 1:
                    time.sleep(min(2.0 * (attempt + 1), 8.0))
            except BrowserError as exc:
                # Classified site errors and bot blocks do not heal on
                # immediate retry — hammering a block can extend it.
                # One snapshot, one wrapped message, via _action_error.
                raise self._action_error(
                    "navigate", exc, detail=url) from exc
            except Exception as exc:  # noqa: BLE001 - goto errors opaque
                last_exc = exc
                if attempt < attempts - 1:
                    time.sleep(min(2.0 * (attempt + 1), 8.0))
        if last_exc is not None:
            typed = self._action_error(
                "navigate", last_exc, detail=f"{url} ({attempts} attempts)")
            self.error = str(typed)
            raise typed
        self.url = page.url
        try:
            self.title = page.title()
        except Exception as exc:  # noqa: BLE001 - title is cosmetic
            record_failure("service.navigate.title", exc)
            self.title = ""
        self.error = ""
        entry = {"url": self.url, "title": self.title, "ts": time.time()}
        self.history.append(entry)
        _notify_action(self, f"opened {self.url}")
        return dict(entry)

    def _require_loaded(self) -> Any:
        if self._page is None or not self.url:
            raise BrowserError("rendered tab has no loaded page — navigate first")
        return self._page

    def _content_sample(self, limit: int = 200_000) -> str:
        """Bounded read of the current page HTML (best-effort, "").

        Used for challenge-marker scans — never for content extraction.
        """
        page = self._page
        if page is None:
            return ""
        try:
            content = page.content()
        except Exception as exc:  # noqa: BLE001 - cosmetic read
            record_failure("service._content_sample", exc)
            return ""
        return (content or "")[:limit]

    def _goto_once(self, page: Any, url: str, wait_until: str) -> None:
        """One navigation attempt with failure classification.

        Raises a typed :class:`BrowserError` subclass: HTTP error
        statuses and challenge interstitials are classified immediately
        (no pointless retries); transport failures surface as
        :class:`BrowserNetworkError` for the caller's retry decision.
        Snapshots/evidence are attached by the caller's _action_error —
        this method only classifies.
        """
        try:
            response = page.goto(url, wait_until=wait_until,
                                 timeout=_RENDERED_GOTO_TIMEOUT_MS)
        except Exception as exc:  # noqa: BLE001 - goto errors opaque
            raise errors.classify_exception(exc, url=url) from exc
        status: int | None = None
        headers: dict[str, Any] = {}
        try:
            if response is not None:
                status = response.status
                headers = dict(response.headers or {})
        except Exception as exc:  # noqa: BLE001 - response introspection is cosmetic
            record_failure("service._goto_once.response", exc)
            status = None
        if status is not None and status >= 400:
            raise errors.classify_http_status(
                status, url=url, html=self._content_sample(),
                title=self._page_title(), headers=headers)
        # Challenge interstitials can ship HTTP 200: scan the title
        # (cheap), confirm with a marker sweep before calling it a block.
        title = self._page_title()
        if errors.detect_challenge("", title=title):
            html = self._content_sample()
            challenge = errors.detect_challenge(html, title=title)
            if challenge:
                label = challenge.replace("-", " ")
                raise BrowserBotDetectedError(
                    f"blocked by {label} on {url} — the page is a "
                    f"{label} interstitial (HTTP 200), not the site",
                    detection=challenge, url=url)

    def _page_title(self) -> str:
        page = self._page
        if page is None:
            return ""
        try:
            return page.title() or ""
        except Exception as exc:  # noqa: BLE001 - title is cosmetic
            record_failure("service._page_title", exc)
            return ""

    def wait_for_load_state(self, state: str = "load",
                            timeout: int = 30_000) -> dict[str, Any]:
        """Wait for the page's load state: load|domcontentloaded|networkidle.

        The dynamic-site primitive: after a click that triggers XHR,
        ``wait_for_load_state("networkidle")`` waits until the network
        settles instead of a blind sleep. Fail fast on timeout.
        """
        page = self._require_loaded()
        state = (state or "").strip().lower()
        if state not in {"load", "domcontentloaded", "networkidle"}:
            raise BrowserError(
                f"unknown load state {state!r} "
                "(want load|domcontentloaded|networkidle)")
        try:
            page.wait_for_load_state(state, timeout=int(timeout))
        except Exception as exc:  # noqa: BLE001 - timeout errors opaque
            raise self._action_error(
                f"wait_for_load_state({state})", exc,
                detail=f"timeout after {timeout}ms")
        return {"ok": True, "state": state, "url": self.url}

    def wait_for_network_idle(self, timeout: int = 15_000) -> dict[str, Any]:
        """Shorthand for ``wait_for_load_state("networkidle")`` — the wait
        to use after actions on JS-heavy pages."""
        return self.wait_for_load_state("networkidle", timeout=timeout)

    # -- page work (same result shapes as Tab) --------------------------------
    def text(self, max_chars: int = 40000) -> dict[str, Any]:
        """Rendered DOM inner text of <body>."""
        page = self._require_loaded()
        try:
            content = page.inner_text("body")
        except Exception as exc:  # noqa: BLE001 - extraction errors are opaque
            raise BrowserError(f"text on {self.url} failed: {exc}") from exc
        return {"url": self.url, "title": self.title, "chars": len(content),
                "text": content[:max_chars],
                "truncated": len(content) > max_chars}

    def links(self, max_links: int = 100) -> dict[str, Any]:
        """Rendered links; ``el.href`` is already absolute per the DOM."""
        page = self._require_loaded()
        try:
            raw = page.eval_on_selector_all(
                "a[href]",
                "els => els.map(e => ({text: (e.innerText || '').trim(), "
                "href: e.href}))",
            )
        except Exception as exc:  # noqa: BLE001 - extraction errors are opaque
            raise BrowserError(f"links on {self.url} failed: {exc}") from exc
        out: list[dict[str, str]] = []
        seen: set[str] = set()
        for item in raw or []:
            href = str((item or {}).get("href", ""))
            parsed = urllib.parse.urlparse(href)
            if parsed.scheme not in {"http", "https"}:
                continue
            key = href.split("#", 1)[0]
            if key in seen:
                continue
            seen.add(key)
            out.append({"text": str((item or {}).get("text", "")),
                        "url": href})
            if len(out) >= max_links:
                break
        return {"url": self.url, "count": len(out), "links": out}

    def html(self, max_chars: int = 2_000_000) -> dict[str, Any]:
        """Full rendered HTML (post-JavaScript DOM) for structured parsing."""
        page = self._require_loaded()
        try:
            content = page.content()
        except Exception as exc:  # noqa: BLE001 - extraction errors are opaque
            raise BrowserError(f"html on {self.url} failed: {exc}") from exc
        return {"url": self.url, "title": self.title, "chars": len(content),
                "html": content[:max_chars],
                "truncated": len(content) > max_chars}

    # -- interaction (same verbs as Tab.fill/click/submit, on the live DOM) --
    @staticmethod
    def _field_selector(name: str) -> str:
        """Legacy match: a form field by name, then id — whichever the page
        uses. Only used when the page driver cannot run JavaScript."""
        escaped = (name or "").replace('"', '\\"')
        return f'input[name="{escaped}"], textarea[name="{escaped}"], select[name="{escaped}"], [id="{escaped}"]'

    def _resolve_field(self, name: str) -> tuple[str, dict[str, Any] | None]:
        """Resolve ``name`` to ``(selector, info)`` via the smart field
        resolver (label/placeholder/aria/name/id scoring — see
        ``nomorals.browser.forms``).

        Fail fast with a field inventory: when nothing matches, the error
        lists the controls the page actually has instead of a bare name.
        """
        page = self._require_loaded()
        name = (name or "").strip()
        if not name:
            raise BrowserError("a field name is required")
        try:
            return forms.resolve(page, name)
        except forms.FieldNotFound:
            fields = forms.describe_fields(page)
            detail = ""
            if fields:
                detail = ("\nfields on this page:\n"
                          + forms.format_field_list(fields))
            paths = self._fail_snapshot("field resolution")
            where = ""
            if paths:
                where = " (evidence: " + ", ".join(
                    f"{k}={v}" for k, v in paths.items()) + ")"
            raise BrowserError(
                f"no form field {name!r} on {self.url or '(no page)'}"
                f"{detail}{where}")

    def _kind_of(self, name: str,
                 info: dict[str, Any] | None) -> dict[str, str] | None:
        """{"tag", "type"} from resolver info, or the legacy DOM inspect
        when the driver cannot run the resolver. None when the type cannot
        be inspected at all (duck-typed driver)."""
        if info is not None:
            return {"tag": info.get("tag", ""), "type": info.get("type", "")}
        return self._field_kind(name)

    def _field_kind(self, name: str) -> dict[str, str] | None:
        """Inspect the first matching field's tag/type via the live DOM.

        Returns {"tag": ..., "type": ...} (lowercased), or None when the
        page object cannot evaluate JS (duck-typed drivers) — callers
        then fall back to the untyped behavior. Raises BrowserError when
        nothing matches, so callers fail fast instead of guessing.
        """
        page = self._require_loaded()
        evaluate = getattr(page, "evaluate", None)
        if evaluate is None:
            return None
        selector = self._field_selector(name)
        js = """(sel) => {
            const el = document.querySelector(sel);
            if (!el) return null;
            return {tag: (el.tagName || '').toLowerCase(),
                    type: ((el.getAttribute('type') || '')).toLowerCase()};
        }"""
        try:
            info = evaluate(js, selector)
        except Exception as exc:  # noqa: BLE001 - eval errors are opaque
            raise BrowserError(
                f"rendered field inspection of {name!r} on {self.url} "
                f"failed: {exc}") from exc
        if not info:
            raise BrowserError(
                f"no form field {name!r} on {self.url}")
        return {"tag": info.get("tag", ""), "type": info.get("type", "")}

    def _resolve_field_wait(self, name: str, *, timeout: int,
                            poll_ms: int) -> tuple[str, dict[str, Any] | None]:
        """Poll the label-aware resolver until the field appears.

        For dynamic/AJAX forms whose fields render after XHR. Fail fast
        with a field inventory when the timeout expires.
        """
        page = self._require_loaded()
        name = (name or "").strip()
        if not name:
            raise BrowserError("a field name is required")
        timeout = max(0, int(timeout))
        poll = max(50, int(poll_ms)) / 1000.0
        deadline = time.monotonic() + timeout / 1000.0
        last_err: Exception | None = None
        while True:
            try:
                return forms.resolve(page, name)
            except forms.FieldNotFound as exc:
                last_err = exc
            if time.monotonic() >= deadline:
                break
            time.sleep(poll)
        fields = forms.describe_fields(page)
        detail = ""
        if fields:
            detail = ("\nfields on this page:\n"
                      + forms.format_field_list(fields))
        paths = self._fail_snapshot("wait_for_field")
        where = ""
        if paths:
            where = " (evidence: " + ", ".join(
                f"{k}={v}" for k, v in paths.items()) + ")"
        raise BrowserError(
            f"field {name!r} did not appear on {self.url or '(no page)'} "
            f"within {timeout}ms{detail}{where}") from last_err

    def wait_for_field(self, name: str, *, timeout: int = 10_000,
                       poll_ms: int = 250) -> dict[str, Any]:
        """Wait until a form field matching ``name`` appears in the DOM.

        The dynamic-form counterpart to :meth:`wait_for`: fields that
        render after AJAX/XHR never exist for the resolver to find on the
        first pass. Polls the label-aware resolver (label, placeholder,
        aria-label, name, id); fail fast with a field inventory on
        timeout — never a silent pass.
        """
        _selector, info = self._resolve_field_wait(
            name, timeout=timeout, poll_ms=poll_ms)
        _notify_action(self, f"field {name!r} appeared")
        return {"ok": True, "field": name, "tab_id": self.tab_id,
                "matched_via": (info or {}).get("by", "") or "name/id"}

    def _verify_field_value(self, name: str, expected: str) -> bool:
        """Confirm the marker-pinned field really holds ``expected``.

        Reads the live DOM back; on mismatch retries once through the
        React-compatible JS setter (framework-swallowed fills happen).
        Returns True when the value is confirmed, False when the driver
        cannot read the field back (duck-typed drivers) — an
        unverifiable fill reports ``verified: False`` instead of a false
        failure. Raises BrowserError naming expected vs actual only when
        the read-back positively shows the value did not stick.
        """
        page = self._require_loaded()
        if not self._can_evaluate():
            return False
        try:
            readback = forms.read_value_js(page)
        except Exception as exc:  # noqa: BLE001 - eval errors are opaque
            raise self._action_error(
                "fill-verify", exc, detail=f"field {name!r}") from exc
        if readback is None:
            return False
        if readback.get("value") == expected:
            return True
        # Framework-controlled inputs swallow native fills: go through
        # the native property setter + input/change events, then re-read.
        try:
            forms.set_value_js(page, expected)
            readback = forms.read_value_js(page)
        except Exception as exc:  # noqa: BLE001 - eval errors are opaque
            raise self._action_error(
                "fill-verify", exc, detail=f"field {name!r}") from exc
        if readback is None:
            return False
        actual = readback.get("value")
        if actual != expected:
            paths = self._fail_snapshot("fill-verify")
            where = ""
            if paths:
                where = " (evidence: " + ", ".join(
                    f"{k}={v}" for k, v in paths.items()) + ")"
            raise BrowserError(
                f"fill of {name!r} did not stick on "
                f"{self.url or '(no page)'}: expected {expected!r}, "
                f"the field holds {actual!r}{where}. The page's JS is "
                f"overwriting the value — try set_date/evaluate, or fill "
                f"the field and submit without re-reading.")
        return True

    def fill(self, name: str, value: str, *, verify: bool = True,
             wait_ms: int = 0) -> dict[str, Any]:
        """Fill a form field by label, placeholder, aria-label, name, or id.

        Type-aware: ``<select>`` fields route to :meth:`select`,
        checkboxes/radios route to :meth:`check`, file inputs route to
        :meth:`upload` when ``value`` is an existing file path (otherwise
        fail fast with a pointer to :meth:`upload`) — plain ``page.fill``
        only ever touches real text-like inputs, so a select no longer
        dies with an opaque playwright error.

        ``verify`` (default True) reads the field's live value back after
        the fill and retries through a framework-compatible JS setter when
        the value did not stick; a fill that will not stick raises instead
        of silently submitting the wrong data. ``wait_ms`` waits up to
        that long for the field to appear first (dynamic/AJAX forms).

        The result names which identity matched (``matched_via``:
        aria-label|label|placeholder|name|id|...), so a surprising match
        is visible instead of silent.
        """
        page = self._require_loaded()
        self._pace("fill")
        ref_name = (name or "").strip()
        if ref_name.lower().startswith("ref:") or re.fullmatch(
                r"\[ref=[^\]]+\]", ref_name):
            # Snapshot-ref fill: the agent already picked the element in
            # snapshot(); no name resolution, no type routing — a direct
            # fill of the resolved selector.
            selector = self.resolve_ref(
                ref_name[4:] if ref_name.lower().startswith("ref:")
                else ref_name[5:-1])
            try:
                page.fill(selector, str(value))
            except Exception as exc:  # noqa: BLE001 - selector errors opaque
                raise self._action_error(
                    "fill", exc, detail=f"field {name!r}") from exc
            _notify_action(self, f"filled {name!r}")
            return {"ok": True, "field": name, "tab_id": self.tab_id,
                    "verified": False, "matched_via": "snapshot-ref"}
        if wait_ms > 0:
            selector, info = self._resolve_field_wait(
                name, timeout=wait_ms, poll_ms=250)
        else:
            selector, info = self._resolve_field(name)
        kind = self._kind_of(name, info)
        tag = (kind or {}).get("tag", "")
        ftype = (kind or {}).get("type", "")
        try:
            if tag == "select":
                return self.select(name, value, verify=verify)
            if tag == "input" and ftype in {"checkbox", "radio"}:
                truthy = str(value).strip().lower() not in {
                    "", "0", "false", "no", "off", "unchecked"}
                return self.check(name, checked=truthy)
            if tag == "input" and ftype == "file":
                candidate = os.path.abspath(
                    os.path.expanduser(str(value or "").strip()))
                if candidate and os.path.isfile(candidate):
                    return self.upload(forms.MARKER_SELECTOR, candidate,
                                       verify=verify)
                raise BrowserError(
                    f"field {name!r} is a file input and {value!r} is not "
                    f"an existing file — use rendered upload with a real "
                    f"file path, not fill")
            page.fill(selector, str(value))
            verified = self._verify_field_value(name, str(value)) \
                if verify else False
        except BrowserError:
            raise
        except Exception as exc:  # noqa: BLE001 - selector errors opaque
            raise self._action_error(
                "fill", exc, detail=f"field {name!r}") from exc
        finally:
            forms.clear_marker(page)
        _notify_action(self, f"filled {name!r}")
        return {"ok": True, "field": name, "tab_id": self.tab_id,
                "verified": verified,
                "matched_via": (info or {}).get("by", "") or "name/id"}

    def fill_form(self, fields: dict[str, Any], *,
                  stop_on_error: bool = True,
                  verify: bool = True) -> dict[str, Any]:
        """Fill many fields in one call: ``{"Email address": "...",
        "country": "ng", "agree": True}``.

        Each value goes through :meth:`fill`, so selects/checkboxes/file
        inputs are handled per field and every fill is verified by
        reading the DOM back (``verify=False`` skips the read-back).
        Fail fast by default (``stop_on_error``); otherwise every field
        is attempted and failures are collected in the result's
        ``failed`` map.
        """
        if not isinstance(fields, dict) or not fields:
            raise BrowserError("fill_form needs a non-empty {field: value} mapping")
        filled: list[str] = []
        verified: list[str] = []
        failed: dict[str, str] = {}
        for name, value in fields.items():
            try:
                result = self.fill(str(name),
                                   "" if value is None else str(value),
                                   verify=verify)
            except BrowserError as exc:
                if stop_on_error:
                    raise
                failed[str(name)] = str(exc)
                continue
            filled.append(str(name))
            if result.get("verified"):
                verified.append(str(name))
        return {"ok": not failed, "filled": filled, "failed": failed,
                "verified": verified, "tab_id": self.tab_id}

    def set_date(self, name: str, value: str) -> dict[str, Any]:
        """Set a date field — native ``<input type="date">`` pickers and
        JS-driven text pickers alike.

        ``value`` accepts "2026-10-04", "04/10/2026", "10/04/2026",
        "4 Oct 2026" (see :func:`nomorals.browser.forms.normalize_date`).
        Native date inputs are filled directly; other inputs get the ISO
        date typed + Enter, with a React-compatible JS setter as fallback
        when the typed value doesn't stick. Fail fast on unparseable
        dates — never a silently wrong date.
        """
        page = self._require_loaded()
        try:
            iso = forms.normalize_date(value)
        except ValueError as exc:
            raise BrowserError(str(exc)) from exc
        self._pace("set_date")
        selector, info = self._resolve_field(name)
        kind = self._kind_of(name, info)
        tag = (kind or {}).get("tag", "")
        ftype = (kind or {}).get("type", "")
        try:
            if tag == "input" and ftype in {
                    "date", "datetime-local", "month", "time", "week"}:
                page.fill(selector, iso)
            elif tag in {"input", "textarea"} or tag == "":
                page.fill(selector, iso)
                press = getattr(page, "press", None)
                if callable(press):
                    try:
                        press(selector, "Enter")
                    except Exception as exc:  # noqa: BLE001 - Enter is best effort
                        record_failure("service.set_date.enter", exc)
                        _log.debug("set_date Enter press failed")
                if info is not None:
                    readback = self.evaluate(
                        "() => { const el = document.querySelector("
                        "'[data-nm-field=\"1\"]'); "
                        "return el ? el.value : null; }")
                    if readback != iso:
                        forms.set_value_js(page, iso)
            else:
                raise BrowserError(
                    f"field {name!r} is a <{tag}> (type={ftype or 'n/a'}) — "
                    "not a date-settable control")
        except BrowserError:
            raise
        except Exception as exc:  # noqa: BLE001 - picker errors opaque
            raise self._action_error(
                "set_date", exc, detail=f"field {name!r} = {value!r}") from exc
        finally:
            forms.clear_marker(page)
        return {"ok": True, "field": name, "date": iso, "tab_id": self.tab_id}

    def describe_fields(self, limit: int = 100) -> dict[str, Any]:
        """Every fillable control on the current page with its visible
        identity (label, placeholder, aria-label, name, id). What to call
        a field when writing a fill/fill_form call — or when a "field not
        found" error needs context."""
        page = self._require_loaded()
        fields = forms.describe_fields(page)
        return {"url": self.url, "count": len(fields),
                "fields": fields[: max(1, int(limit))]}

    def evaluate(self, js: str, arg: Any = _MISSING) -> Any:
        """Run ``js`` in the page and return its result.

        The escape hatch for token injection (CAPTCHA solvers),
        localStorage reads, and anything the verbs don't cover. Fail fast
        when the driver cannot evaluate JavaScript.
        """
        page = self._require_loaded()
        if not (js or "").strip():
            raise BrowserError("evaluate needs JavaScript source")
        evaluate = getattr(page, "evaluate", None)
        if evaluate is None:
            raise BrowserError(
                "this page driver cannot evaluate JavaScript")
        try:
            if arg is _MISSING:
                return evaluate(js)
            return evaluate(js, arg)
        except Exception as exc:  # noqa: BLE001 - eval errors opaque
            raise self._action_error("evaluate", exc) from exc

    def local_storage(self, action: str = "get", key: str = "",
                      value: Any = None) -> dict[str, Any]:
        """Read/write the page's ``localStorage`` (the token stash most
        SPAs use for sessions).

        ``action``: get|set|remove|clear. ``get`` returns the value (None
        when the key is absent); ``set`` stores ``str(value)``; ``remove``
        deletes one key; ``clear`` wipes the origin's storage. Changes
        persist across restarts — ``localStorage`` is part of the
        persisted ``storage_state`` saved by :meth:`persist`/:meth:`close`.
        """
        page = self._require_loaded()
        action = (action or "get").strip().lower()
        if action not in {"get", "set", "remove", "clear"}:
            raise BrowserError(
                f"unknown localStorage action {action!r} "
                "(want get|set|remove|clear)")
        key = (key or "").strip()
        if action in {"get", "set", "remove"} and not key:
            raise BrowserError(
                f"localStorage {action} needs a key")
        snippets = {
            "get": ("(k) => window.localStorage.getItem(k)", key),
            "set": ("([k, v]) => { window.localStorage.setItem(k, String(v));"
                    " return true; }", [key, value]),
            "remove": ("(k) => { window.localStorage.removeItem(k);"
                       " return true; }", key),
            "clear": ("() => { window.localStorage.clear(); return true; }",
                      None),
        }
        js, arg = snippets[action]
        result = self.evaluate(js, arg)
        return {"action": action, "key": key, "value": result,
                "url": self.url}

    def select(self, name: str, value: str, *,
               by: str = "auto", verify: bool = True) -> dict[str, Any]:
        """Pick an option of a ``<select>`` dropdown by name or id.

        ``by``: "auto" (default) tries the option *value* first, then the
        visible *label*; "value" and "label" pin the match. ``verify``
        (default True) reads the selected value back from the live DOM —
        a select that reports success but shows another option raises
        instead of silently submitting the wrong choice. Fail fast when
        the field is not a ``<select>`` or the option does not exist.
        """
        page = self._require_loaded()
        name = (name or "").strip()
        if not name:
            raise BrowserError("rendered select needs a field name")
        by = (by or "auto").strip().lower()
        if by not in {"auto", "value", "label"}:
            raise BrowserError(
                f"unknown select match {by!r} (want auto|value|label)")
        self._pace("select")
        selector, info = self._resolve_field(name)
        kind = self._kind_of(name, info)
        if kind is None:
            raise BrowserError(
                f"cannot inspect field {name!r} on this page driver — "
                "select needs a live DOM with JS evaluation")
        if kind["tag"] != "select":
            raise BrowserError(
                f"field {name!r} is a <{kind['tag']}> "
                f"(type={kind['type'] or 'n/a'}), not a <select>")
        attempts = ([{"value": value}, {"label": value}] if by == "auto"
                    else [{"value": value}] if by == "value"
                    else [{"label": value}])
        last_exc: Exception | None = None
        picked: list[str] = []
        try:
            for kw in attempts:
                try:
                    picked = page.select_option(selector, **kw)
                except Exception as exc:  # noqa: BLE001 - opaque
                    last_exc = exc
                    continue
                if picked:
                    break
                last_exc = BrowserError(
                    f"no option matching {value!r} in select {name!r}")
            if not picked:
                raise self._action_error(
                    "select",
                    last_exc or BrowserError("unknown select failure"),
                    detail=f"field {name!r}, option {value!r}") from last_exc
            verified = self._verify_select_value(name, picked) \
                if verify else False
        except BrowserError:
            raise
        except Exception as exc:  # noqa: BLE001 - opaque
            raise self._action_error(
                "select", exc,
                detail=f"field {name!r}, option {value!r}") from exc
        finally:
            forms.clear_marker(page)
        return {"ok": True, "field": name, "picked": picked,
                "verified": verified, "tab_id": self.tab_id}

    def _verify_select_value(self, name: str, picked: list[str]) -> bool:
        """Read the marker-pinned ``<select>``'s live value back and make
        sure it is one of the options playwright reported as selected.

        Returns True when confirmed, False when the driver cannot read
        the value back. Raises only when the read-back positively shows
        a different option selected.
        """
        if not self._can_evaluate():
            return False
        try:
            actual = self.evaluate(
                "() => { const el = document.querySelector("
                "'[data-nm-field=\"1\"]'); "
                "return el ? el.value : null; }")
        except Exception as exc:  # noqa: BLE001 - eval errors are opaque
            raise self._action_error(
                "select-verify", exc, detail=f"field {name!r}") from exc
        if actual is None:
            return False
        if actual not in (picked or []):
            paths = self._fail_snapshot("select-verify")
            where = ""
            if paths:
                where = " (evidence: " + ", ".join(
                    f"{k}={v}" for k, v in paths.items()) + ")"
            raise BrowserError(
                f"select of {name!r} did not stick on "
                f"{self.url or '(no page)'}: picked {picked!r}, the field "
                f"shows {actual!r}{where}")
        return True

    def check(self, name: str, checked: bool = True,
              *, verify: bool = True) -> dict[str, Any]:
        """Check/uncheck a checkbox (or pick a radio) by name or id.

        ``verify`` (default True) reads the control's live ``checked``
        state back — a check the page's JS immediately undoes raises
        instead of silently submitting the wrong state. Fail fast when
        the field is not a checkable input.
        """
        page = self._require_loaded()
        name = (name or "").strip()
        if not name:
            raise BrowserError("rendered check needs a field name")
        self._pace("check")
        selector, info = self._resolve_field(name)
        kind = self._kind_of(name, info)
        if kind is None:
            raise BrowserError(
                f"cannot inspect field {name!r} on this page driver — "
                "check needs a live DOM with JS evaluation")
        if kind["tag"] != "input" or kind["type"] not in {"checkbox",
                                                          "radio"}:
            raise BrowserError(
                f"field {name!r} is a <{kind['tag']}> "
                f"(type={kind['type'] or 'n/a'}), not a checkbox/radio")
        if kind["type"] == "radio" and not checked:
            raise BrowserError(
                f"field {name!r} is a radio button — radios cannot be "
                "unchecked, pick another option in the group instead")
        try:
            if checked:
                page.check(selector)
            else:
                page.uncheck(selector)
            verified = False
            if verify and self._can_evaluate():
                readback = forms.read_value_js(page)
                actual = (readback or {}).get("checked")
                if actual is not None and bool(actual) != bool(checked):
                    paths = self._fail_snapshot("check-verify")
                    where = ""
                    if paths:
                        where = " (evidence: " + ", ".join(
                            f"{k}={v}" for k, v in paths.items()) + ")"
                    raise BrowserError(
                        f"{'check' if checked else 'uncheck'} of "
                        f"{name!r} did not stick on "
                        f"{self.url or '(no page)'}: the control still "
                        f"shows checked={actual!r}{where}")
                verified = actual is not None
        except BrowserError:
            raise
        except Exception as exc:  # noqa: BLE001 - opaque
            raise self._action_error(
                f"{'check' if checked else 'uncheck'}", exc,
                detail=f"field {name!r}") from exc
        finally:
            forms.clear_marker(page)
        return {"ok": True, "field": name, "checked": bool(checked),
                "verified": verified, "tab_id": self.tab_id}

    def click(self, target: str) -> dict[str, Any]:
        """Click a link/button: ``ref:<id>`` from the last :meth:`snapshot`,
        CSS selector when it looks like one (starts with ``#``, ``.``,
        ``[``, or contains ``>>``), otherwise visible text match. The
        tab's URL/title/history refresh after the click, like
        :meth:`Tab.click`."""
        page = self._require_loaded()
        selector = self._target_selector(target, "click")
        self._pace("click")
        before = page.url
        try:
            page.click(selector)
        except Exception as exc:  # noqa: BLE001 - click errors are opaque
            raise self._action_error(
                "click", exc, detail=f"target {target!r}") from exc
        try:
            after = page.url
        except Exception as exc:  # noqa: BLE001 - url read is cosmetic
            record_failure("service.click.url", exc)
            after = before
        if after != before:
            self.url = after
            try:
                self.title = page.title()
            except Exception as exc:  # noqa: BLE001 - title is cosmetic
                record_failure("service.click.title", exc)
            self.history.append(
                {"url": self.url, "title": self.title, "ts": time.time()})
        _notify_action(self, f"clicked {target!r}")
        return {"ok": True, "target": target, "url": self.url,
                "title": self.title, "navigated": after != before}

    def submit(self, target: str = "", *,
               settle: bool = False) -> dict[str, Any]:
        """Submit a form: click ``target`` when given (button text/selector),
        else submit the page's first form directly. URL/title/history
        refresh after the submit.

        ``settle`` waits for network idle after the submit (best-effort)
        — for AJAX forms that never navigate, so the caller can read the
        result instead of racing it. The result reports ``settled``.
        """
        page = self._require_loaded()
        target = (target or "").strip()
        self._pace("submit")
        try:
            if target:
                self.click(target)
            else:
                page.eval_on_selector("form", "f => f.submit()")
        except BrowserError:
            raise
        except Exception as exc:  # noqa: BLE001 - submit errors are opaque
            raise self._action_error("submit", exc) from exc
        settled = False
        if settle:
            try:
                self.wait_for_network_idle(timeout=15_000)
                settled = True
            except BrowserError as exc:
                _log.debug("submit settle: network never went idle: %s", exc)
        try:
            self.url = page.url
            self.title = page.title()
        except Exception as exc:  # noqa: BLE001 - cosmetic
            record_failure("service.submit.refresh", exc)
        self.history.append(
            {"url": self.url, "title": self.title, "ts": time.time()})
        _notify_action(self, f"submitted form{f' via {target!r}' if target else ''}")
        return {"ok": True, "url": self.url, "title": self.title,
                "settled": settled}

    def wait_for(self, selector: str = "", *, state: str = "visible",
                 timeout: int = 10_000) -> dict[str, Any]:
        """Wait for a selector to reach ``state`` (visible|hidden|attached|
        detached). Fail fast on timeout — never a silent pass."""
        page = self._require_loaded()
        selector = (selector or "").strip()
        if not selector:
            raise BrowserError("rendered wait_for needs a selector")
        try:
            page.wait_for_selector(selector, state=state, timeout=int(timeout))
        except Exception as exc:  # noqa: BLE001 - timeout errors are opaque
            raise BrowserError(
                f"rendered wait_for {selector!r} ({state}) on {self.url} "
                f"timed out after {timeout}ms: {exc}") from exc
        return {"ok": True, "selector": selector, "state": state}

    def wait_for_url(self, pattern: str = "",
                     timeout: int = 10_000) -> dict[str, Any]:
        """Wait until the page URL matches ``pattern`` (substring or
        ``re:``-prefixed regex). Built for SPAs, where navigation happens
        without a page load after a click/submit. Fail fast on timeout."""
        page = self._require_loaded()
        pattern = (pattern or "").strip()
        if not pattern:
            raise BrowserError("rendered wait_for_url needs a pattern")
        try:
            if pattern.startswith("re:"):
                page.wait_for_url(re.compile(pattern[3:]),
                                  timeout=int(timeout))
            else:
                page.wait_for_url(f"*{pattern}*", timeout=int(timeout))
        except Exception as exc:  # noqa: BLE001 - timeout errors are opaque
            raise BrowserError(
                f"rendered wait_for_url {pattern!r} on {self.url} timed "
                f"out after {timeout}ms: {exc}") from exc
        try:
            self.url = page.url
            self.title = page.title()
        except Exception as exc:  # noqa: BLE001 - cosmetic
            record_failure("service.wait_for_url.refresh", exc)
        return {"ok": True, "pattern": pattern, "url": self.url}

    def wait_for_text(self, text: str = "",
                      timeout: int = 10_000) -> dict[str, Any]:
        """Wait until ``text`` appears anywhere in the rendered page.

        The dynamic-content counterpart to :meth:`wait_for`: SPAs that
        fetch content via XHR never add new selectors, but the text shows
        up. Fail fast on timeout.
        """
        page = self._require_loaded()
        text = (text or "").strip()
        if not text:
            raise BrowserError("rendered wait_for_text needs text")
        try:
            page.get_by_text(text).first.wait_for(timeout=int(timeout))
        except Exception as exc:  # noqa: BLE001 - timeout errors are opaque
            raise BrowserError(
                f"rendered wait_for_text {text!r} on {self.url} timed out "
                f"after {timeout}ms: {exc}") from exc
        return {"ok": True, "text": text}

    def check_captcha(self, *, fetch_bytes: bool = False) -> dict[str, Any]:
        """One-call captcha scan of the live rendered page.

        Runs :func:`nomorals.tools.captcha.detect` over the current DOM —
        the bot asks "is there a captcha on this page?" without scraping
        HTML itself. Returns the same challenge summaries the captcha
        tool reports (kind, sitekey, domain, image info).
        """
        from ..tools.captcha import detect
        page = self._require_loaded()
        try:
            html = page.content()
            url = page.url
        except Exception as exc:  # noqa: BLE001 - read errors are opaque
            raise BrowserError(
                f"rendered check_captcha on {self.url} failed: {exc}") from exc
        found = detect(html, url, fetch_bytes=fetch_bytes)
        self.url = url
        return {"url": url, "count": len(found),
                "challenges": [c.summary() for c in found]}

    def screenshot(self, *, full_page: bool = False,
                   path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
        """Screenshot THIS tab's live rendered page (unlike
        :meth:`BrowserService.screenshot`, this does not reload the URL in
        a fresh context — logged-in state and JS mutations are captured).
        """
        page = self._require_loaded()
        dest_dir = Path(self._storage_state_path).parent.parent / "screenshots" / self.session_name
        dest_dir.mkdir(parents=True, exist_ok=True)
        out = Path(path) if path else dest_dir / f"rendered-{int(time.time() * 1000)}.png"
        try:
            page.screenshot(path=str(out), full_page=full_page)
        except Exception as exc:  # noqa: BLE001 - capture errors are opaque
            raise BrowserError(
                f"rendered screenshot of {self.url} failed: {exc}") from exc
        if not out.is_file() or out.stat().st_size == 0:
            raise BrowserError(
                f"rendered screenshot of {self.url} produced no image")
        return {"path": str(out), "url": self.url, "tab_id": self.tab_id}

    # -- takeover input (owner drives THIS live tab) ------------------------
    # These are the TakeoverTabAdapter surface: normalized 0..1 coords
    # for clicks, plain text/keys for typing. They act on the live
    # Playwright page — the same session the agent drives.
    def screenshot_bytes(self) -> bytes:
        """Raw PNG bytes of the live page (takeover frame source)."""
        page = self._require_loaded()
        try:
            raw = page.screenshot()
        except Exception as exc:  # noqa: BLE001 - capture errors are opaque
            raise BrowserError(
                f"rendered screenshot of {self.url} failed: {exc}") from exc
        if not raw:
            raise BrowserError(
                f"rendered screenshot of {self.url} produced no image")
        return bytes(raw)

    def click_at(self, x: float, y: float) -> None:
        """Click at NORMALIZED (0..1) viewport coords — takeover input."""
        page = self._require_loaded()
        try:
            size = page.evaluate(
                "() => ({w: window.innerWidth, h: window.innerHeight})")
            page.mouse.click(int(float(size["w"]) * max(0.0, min(1.0, x))),
                             int(float(size["h"]) * max(0.0, min(1.0, y))))
        except Exception as exc:  # noqa: BLE001 - input errors are opaque
            raise BrowserError(f"rendered click_at failed: {exc}") from exc

    def click_norm(self, x: float, y: float) -> None:
        """TakeoverTabAdapter alias for :meth:`click_at`."""
        self.click_at(x, y)

    def type_into_focused(self, text: str) -> None:
        """Type into the focused field — takeover input.

        Named distinctly from :meth:`type_text` (target, text): the
        later definition used to shadow this one, so the takeover
        adapter's single-arg typing raised TypeError on a real tab
        instead of typing. The adapter calls this method.
        """
        page = self._require_loaded()
        try:
            page.keyboard.type(text or "")
        except Exception as exc:  # noqa: BLE001 - input errors are opaque
            raise BrowserError(f"rendered type_text failed: {exc}") from exc

    def press_key(self, key: str) -> None:
        """Press one key (e.g. Enter, Tab, Escape) — takeover input."""
        page = self._require_loaded()
        try:
            page.keyboard.press(key or "")
        except Exception as exc:  # noqa: BLE001 - input errors are opaque
            raise BrowserError(f"rendered press_key failed: {exc}") from exc

    def scroll_norm(self, dx: float, dy: float) -> None:
        """Mouse-wheel scroll — takeover input (pixels, not normalized)."""
        page = self._require_loaded()
        try:
            page.mouse.wheel(float(dx or 0.0), float(dy or 0.0))
        except Exception as exc:  # noqa: BLE001 - input errors are opaque
            raise BrowserError(f"rendered scroll failed: {exc}") from exc

    # -- accessibility snapshot (agent interaction model) ----------------------
    def snapshot(self, max_chars: int | None = None) -> dict[str, Any]:
        """The page as an accessibility tree with ``[ref=..]`` handles —
        the browser-use / Playwright-MCP interaction model.

        Token-efficient and deterministic: the agent picks an element by
        ref and passes ``ref:<id>`` to :meth:`click`, :meth:`fill`,
        :meth:`hover`, :meth:`dblclick` or :meth:`press` instead of
        guessing selectors. Uses playwright's ``aria_snapshot`` when the
        driver has it, else a JS walker producing the same ref shape
        (source is reported). Refs expire on navigation — take a fresh
        snapshot after the DOM changes.
        """
        page = self._require_loaded()
        if max_chars is None:
            from .limits import limit as _limit
            max_chars = int(_limit("snapshot_chars"))
        max_chars = max(0, int(max_chars))  # 0 = unlimited
        text: Any = ""
        source = "fallback"
        locator_fn = getattr(page, "locator", None)
        if callable(locator_fn):
            try:
                aria_fn = getattr(locator_fn("body"), "aria_snapshot", None)
                if callable(aria_fn):
                    try:
                        # mode="ai" is the ref-bearing snapshot
                        # (stable [ref=..] handles); older Playwright
                        # takes no mode kwarg — fall back plain.
                        text = aria_fn(mode="ai")
                    except TypeError:
                        text = aria_fn()
                    source = "aria"
            except Exception as exc:  # noqa: BLE001 - fall back to JS
                _log.debug("rendered tab %s: aria_snapshot failed: %r",
                           self.tab_id, exc)
                text = ""
        if not text and self._can_evaluate():
            try:
                text = self.evaluate(_SNAPSHOT_FALLBACK_JS)
            except Exception as exc:  # noqa: BLE001 - honest failure
                raise BrowserError(
                    f"rendered snapshot of {self.url} failed: {exc}"
                ) from exc
        if not text:
            raise BrowserError(
                "rendered snapshot needs a page driver with aria_snapshot "
                "or JS evaluation")
        text = str(text)
        refs: dict[str, str] = {}
        if source == "aria":
            for match in re.finditer(r"\[ref=([^\]]+)\]", text):
                ref = match.group(1)
                refs[ref] = f"aria-ref={ref}"
        else:
            cleaned: list[str] = []
            for line in text.splitlines():
                match = re.match(r"__REF__(.+)__SEL__(.+)", line)
                if match:
                    refs[match.group(1)] = match.group(2)
                else:
                    cleaned.append(line)
            text = "\n".join(cleaned)
        truncated = max_chars > 0 and len(text) > max_chars
        self._snap_refs = refs
        return {
            "snapshot": text[:max_chars] if max_chars > 0 else text,
            "refs": dict(refs),
            "source": source,
            "truncated": truncated,
            "url": self.url,
            "tab_id": self.tab_id,
        }

    def resolve_ref(self, ref: str) -> str:
        """A snapshot ``[ref=..]`` handle (or ``ref:<id>``) to the
        playwright selector it maps to. Raises BrowserError listing the
        live refs when the handle is unknown or no snapshot was taken."""
        key = (ref or "").strip()
        if key.lower().startswith("ref:"):
            key = key[4:]
        selector = self._snap_refs.get(key)
        if selector is None:
            known = ", ".join(sorted(self._snap_refs)[:20])
            raise BrowserError(
                f"unknown snapshot ref {ref!r} on tab {self.tab_id} — "
                f"{'take snapshot() first' if not self._snap_refs else 'known refs: ' + known}")
        return selector

    def _target_selector(self, target: str, action: str) -> str:
        """A click/fill/hover-style target to a playwright selector.

        ``ref:<id>`` (or a bare ``[ref=..]`` handle from the last
        :meth:`snapshot`) resolves through the snapshot's ref map;
        otherwise the existing convention holds: CSS when it looks like
        a selector, visible-text match otherwise.
        """
        target = (target or "").strip()
        if not target:
            raise BrowserError(f"rendered {action} needs a target")
        low = target.lower()
        if low.startswith("ref:") or re.fullmatch(r"\[ref=[^\]]+\]", target):
            ref = (target[4:] if low.startswith("ref:")
                   else target[5:-1])
            return self.resolve_ref(ref)
        if target[:1] in {"#", ".", "["} or ">>" in target:
            return target
        return f"text={target}"

    # -- evidence: console, network, dialogs -----------------------------------
    def console_messages(self, limit: int = 100,
                         level: str = "") -> dict[str, Any]:
        """Console messages captured since the page was created (the
        Playwright-MCP ``console_messages`` evidence). ``level`` filters
        to one type: log|info|warning|error|debug."""
        level = (level or "").strip().lower()
        if level and level not in {"log", "info", "warning", "error",
                                   "debug"}:
            raise BrowserError(
                f"unknown console level {level!r} "
                "(want log|info|warning|error|debug)")
        msgs = [m for m in self._console_log
                if not level or m.get("type") == level]
        return {"messages": msgs[-max(1, int(limit or 100)):],
                "count": len(msgs), "tab_id": self.tab_id}

    def network_requests(self, limit: int = 100,
                         failed_only: bool = False) -> dict[str, Any]:
        """Network requests/responses captured since the page was created
        (the Playwright-MCP ``network_requests`` evidence). A console
        with no errors proves nothing about network failures — this is
        where non-2xx responses on the page's own origin show up.
        ``failed_only`` keeps just responses with status >= 400."""
        entries = self._network_log
        if failed_only:
            entries = [e for e in entries
                       if e.get("kind") == "response"
                       and isinstance(e.get("status"), int)
                       and e["status"] >= 400]
        return {"requests": entries[-max(1, int(limit or 100)):],
                "count": len(entries), "tab_id": self.tab_id}

    def dialogs(self, limit: int = 20,
                clear: bool = False) -> dict[str, Any]:
        """Dialogs (alert/confirm/prompt) seen since page creation, with
        the policy that handled each one."""
        out = list(self._dialog_log[-max(1, int(limit or 20)):])
        if clear:
            del self._dialog_log[:]
        return {"dialogs": out, "count": len(self._dialog_log),
                "policy": self._dialog_policy, "tab_id": self.tab_id}

    def set_dialog_policy(self, policy: str = "accept") -> dict[str, Any]:
        """How unexpected dialogs are handled: ``accept`` (default — a
        stray alert() never hangs automation), ``dismiss``, or
        ``record`` (leave the modal open for manual handling; the page
        will block until it is handled)."""
        policy = (policy or "accept").strip().lower()
        if policy not in {"accept", "dismiss", "record"}:
            raise BrowserError(
                f"unknown dialog policy {policy!r} "
                "(want accept|dismiss|record)")
        self._dialog_policy = policy
        return {"policy": policy, "tab_id": self.tab_id}

    # -- richer interaction ------------------------------------------------------
    def hover(self, target: str) -> dict[str, Any]:
        """Hover over an element (reveals tooltips, opens hover menus)."""
        page = self._require_loaded()
        selector = self._target_selector(target, "hover")
        self._pace("hover")
        try:
            page.hover(selector)
        except Exception as exc:  # noqa: BLE001 - hover errors are opaque
            raise self._action_error(
                "hover", exc, detail=f"target {target!r}") from exc
        _notify_action(self, f"hovered {target!r}")
        return {"ok": True, "target": target, "tab_id": self.tab_id}

    def dblclick(self, target: str) -> dict[str, Any]:
        """Double-click an element (text selection, zoom, edit-in-place)."""
        page = self._require_loaded()
        selector = self._target_selector(target, "dblclick")
        self._pace("dblclick")
        try:
            page.dblclick(selector)
        except Exception as exc:  # noqa: BLE001 - opaque
            raise self._action_error(
                "dblclick", exc, detail=f"target {target!r}") from exc
        _notify_action(self, f"double-clicked {target!r}")
        return {"ok": True, "target": target, "tab_id": self.tab_id}

    def press(self, key: str, target: str = "") -> dict[str, Any]:
        """Press a keyboard key — Enter, Escape, Tab, arrows, F-keys.

        With ``target`` the key goes to that element (focused first);
        without it, to the page itself. This is keyboard navigation the
        way a human does it, not a form fill.
        """
        page = self._require_loaded()
        key = (key or "").strip()
        if not key:
            raise BrowserError("rendered press needs a key")
        self._pace("press")
        try:
            keyboard = getattr(page, "keyboard", None)
            if target.strip():
                selector = self._target_selector(target, "press")
                press_fn = getattr(page, "press", None)
                if callable(press_fn):
                    press_fn(selector, key)
                elif keyboard is not None:
                    page.click(selector)
                    keyboard.press(key)
                else:
                    raise BrowserError(
                        "this page driver cannot press keys")
            else:
                if keyboard is None:
                    raise BrowserError(
                        "this page driver cannot press keys")
                keyboard.press(key)
        except BrowserError:
            raise
        except Exception as exc:  # noqa: BLE001 - press errors are opaque
            raise self._action_error(
                "press", exc, detail=f"key {key!r}") from exc
        _notify_action(self, f"pressed {key!r}")
        return {"ok": True, "key": key, "tab_id": self.tab_id}

    def drag(self, source: str, target: str) -> dict[str, Any]:
        """Drag ``source`` onto ``target`` (sliders, kanban, file drops)."""
        page = self._require_loaded()
        src_sel = self._target_selector(source, "drag source")
        tgt_sel = self._target_selector(target, "drag target")
        self._pace("drag")
        drag_fn = getattr(page, "drag_and_drop", None)
        if not callable(drag_fn):
            raise BrowserError("this page driver cannot drag and drop")
        try:
            drag_fn(src_sel, tgt_sel)
        except Exception as exc:  # noqa: BLE001 - opaque
            raise self._action_error(
                "drag", exc,
                detail=f"{source!r} -> {target!r}") from exc
        _notify_action(self, f"dragged {source!r} onto {target!r}")
        return {"ok": True, "source": source, "target": target,
                "tab_id": self.tab_id}

    def type_text(self, target: str, text: str,
                  delay_ms: int = 40) -> dict[str, Any]:
        """Type into a field character-by-character, like a human.

        Unlike :meth:`fill` (instant value set), this clicks into the
        field and types with per-character timing plus occasional
        "thinking" pauses between word groups — the behavioral-mimicry
        shape sites' bot checks actually measure. ``delay_ms`` is the
        per-character delay (0 = as fast as the driver goes).
        """
        page = self._require_loaded()
        selector = self._target_selector(target, "type")
        text = str(text or "")
        delay_ms = max(0, int(delay_ms))
        if not text:
            raise BrowserError("rendered type_text needs text to type")
        self._pace("type")
        keyboard = getattr(page, "keyboard", None)
        locator_fn = getattr(page, "locator", None)
        if keyboard is None or not callable(locator_fn):
            raise BrowserError("this page driver cannot type text")
        try:
            locator_fn(selector).click()
            # word-group chunks with thinking pauses between them read as
            # human cadence; a flat delay reads as a metronome.
            chunks: list[str] = []
            current = ""
            for word in text.split(" "):
                current = f"{current} {word}".strip()
                if len(current) >= 14:
                    chunks.append(current + " ")
                    current = ""
            if current:
                chunks.append(current)
            if not chunks:
                chunks = [text]
            for i, chunk in enumerate(chunks):
                keyboard.type(chunk, delay=delay_ms)
                if i < len(chunks) - 1:
                    time.sleep(random.uniform(0.15, 0.6))
            verified = False
            if self._can_evaluate():
                try:
                    readback = page.evaluate(
                        "(sel) => { const el = document.querySelector(sel);"
                        " return el ? el.value : null; }", selector)
                    verified = readback == text
                except Exception as exc:  # noqa: BLE001 - verification best-effort
                    record_failure("service.type_text.verify", exc)
                    verified = False
        except BrowserError:
            raise
        except Exception as exc:  # noqa: BLE001 - type errors are opaque
            raise self._action_error(
                "type", exc, detail=f"target {target!r}") from exc
        _notify_action(self, f"typed into {target!r}")
        return {"ok": True, "target": target, "chars": len(text),
                "verified": verified, "tab_id": self.tab_id}

    def scroll(self, direction: str = "down",
               pixels: int = 600) -> dict[str, Any]:
        """Scroll the page in natural stepped chunks (accelerate-feel via
        small wheel steps, not one jump). ``direction``: down|up|top|
        bottom; ``pixels`` per scroll for down/up."""
        page = self._require_loaded()
        direction = (direction or "down").strip().lower()
        if direction not in {"down", "up", "top", "bottom"}:
            raise BrowserError(
                f"unknown scroll direction {direction!r} "
                "(want down|up|top|bottom)")
        pixels = max(50, int(pixels or 600))
        mouse = getattr(page, "mouse", None)
        evaluate = getattr(page, "evaluate", None)
        try:
            if direction in {"top", "bottom"} and callable(evaluate):
                evaluate(
                    "(toBottom) => window.scrollTo({top: toBottom ? "
                    "document.body.scrollHeight : 0, behavior: 'smooth'});",
                    direction == "bottom")
            elif mouse is not None and callable(getattr(mouse, "wheel", None)):
                signed = pixels if direction == "down" else -pixels
                # stepped wheel: cruise in chunks, ease the last one
                remaining = abs(signed)
                step_sign = 1 if signed > 0 else -1
                while remaining > 0:
                    step = min(220, remaining)
                    mouse.wheel(0, step_sign * step)
                    remaining -= step
                    time.sleep(random.uniform(0.03, 0.09))
            elif callable(evaluate):
                evaluate("(d) => window.scrollBy({top: d, behavior: 'smooth'});",
                         pixels if direction == "down" else -pixels)
            else:
                raise BrowserError("this page driver cannot scroll")
        except BrowserError:
            raise
        except Exception as exc:  # noqa: BLE001 - scroll errors are opaque
            raise self._action_error("scroll", exc) from exc
        _notify_action(self, f"scrolled {direction}")
        return {"ok": True, "direction": direction, "tab_id": self.tab_id}

    def element_shot(self, selector: str,
                     path: str | os.PathLike[str] | None = None
                     ) -> dict[str, Any]:
        """Screenshot one element (a chart, a captcha widget, a price
        card) instead of the whole page."""
        page = self._require_loaded()
        selector = (selector or "").strip()
        if not selector:
            raise BrowserError("rendered element_shot needs a selector")
        locator_fn = getattr(page, "locator", None)
        if not callable(locator_fn):
            raise BrowserError("this page driver cannot screenshot elements")
        dest_dir = (Path(self._storage_state_path).parent.parent
                    / "screenshots" / self.session_name)
        dest_dir.mkdir(parents=True, exist_ok=True)
        out = (Path(path) if path
               else dest_dir / f"element-{int(time.time() * 1000)}.png")
        try:
            locator_fn(selector).screenshot(path=str(out))
        except Exception as exc:  # noqa: BLE001 - capture errors are opaque
            raise self._action_error(
                "element_shot", exc, detail=f"selector {selector!r}") from exc
        if not out.is_file() or out.stat().st_size == 0:
            raise BrowserError(
                f"rendered element_shot of {selector!r} produced no image")
        return {"path": str(out), "selector": selector,
                "tab_id": self.tab_id}

    # -- slider-solver primitives -------------------------------------
    # The session side of nomorals.browser.slider_solver's tab
    # protocol: pure element pixels, element geometry, and a stepwise
    # mouse path (the trajectory itself is the solver's business).

    def element_image_bytes(self, selector: str) -> bytes:
        """Raw bytes of ONE element's own pixels.

        A ``<canvas>`` exports itself (``toDataURL`` — its own pixels,
        never composited with whatever overlaps it). An ``<img>``
        fetches its source bytes in-page (session cookies included),
        so a puzzle background comes back WITHOUT the piece element
        that overlaps it on screen. Anything else — or any failure
        above — falls back to a locator screenshot of the element.
        """
        page = self._require_loaded()
        selector = (selector or "").strip()
        if not selector:
            raise BrowserError("rendered element_image_bytes needs a "
                               "selector")
        try:
            data_url = page.evaluate(
                "(sel) => { const el = document.querySelector(sel); "
                "return (el && el.tagName === 'CANVAS') "
                "? el.toDataURL('image/png') : ''; }", selector)
        except Exception:  # noqa: BLE001 - fall through to screenshot
            data_url = ""
        if data_url:
            return base64.b64decode(str(data_url).split(",", 1)[1])
        try:
            b64 = page.evaluate(
                "async (sel) => { const el = document.querySelector(sel); "
                "if (!el || el.tagName !== 'IMG' || !el.currentSrc) "
                "return ''; "
                "try { const r = await fetch(el.currentSrc, "
                "{credentials: 'include'}); if (!r.ok) return ''; "
                "const buf = await r.arrayBuffer(); "
                "const bytes = new Uint8Array(buf); let s = ''; "
                "for (let i = 0; i < bytes.length; i += 32768) { "
                "s += String.fromCharCode.apply(null, "
                "bytes.subarray(i, i + 32768)); } "
                "return btoa(s); } catch (e) { return ''; } }",
                selector)
        except Exception:  # noqa: BLE001 - fall through to screenshot
            b64 = ""
        if b64:
            return base64.b64decode(str(b64))
        locator_fn = getattr(page, "locator", None)
        if not callable(locator_fn):
            raise BrowserError("this page driver cannot capture elements")
        try:
            raw = locator_fn(selector).screenshot()
        except Exception as exc:  # noqa: BLE001 - opaque
            raise self._action_error(
                "element_image_bytes", exc,
                detail=f"selector {selector!r}") from exc
        if not raw:
            raise BrowserError(
                f"element capture of {selector!r} produced no image")
        return bytes(raw)

    def element_box(self, selector: str) -> dict[str, Any]:
        """Viewport CSS-pixel box ``{x, y, width, height}`` of an element."""
        page = self._require_loaded()
        selector = (selector or "").strip()
        if not selector:
            raise BrowserError("rendered element_box needs a selector")
        locator_fn = getattr(page, "locator", None)
        if not callable(locator_fn):
            raise BrowserError("this page driver cannot locate elements")
        try:
            box = locator_fn(selector).bounding_box()
        except Exception as exc:  # noqa: BLE001 - opaque
            raise self._action_error(
                "element_box", exc, detail=f"selector {selector!r}"
            ) from exc
        if not box:
            raise BrowserError(
                f"element {selector!r} has no bounding box "
                "(detached or invisible)")
        return {"x": float(box["x"]), "y": float(box["y"]),
                "width": float(box["width"]),
                "height": float(box["height"])}

    def mouse_drag_path(self, points: Any) -> None:
        """Walk a mouse path: press at the first point, move through
        the rest honouring per-point delays, release at the last.

        ``points`` are ``(x, y, delay_ms)`` in viewport CSS pixels —
        the trajectory (easing, overshoot, jitter) is synthesized by
        the caller (the slider solver); this is only the hand.
        """
        page = self._require_loaded()
        pts = [(float(p[0]), float(p[1]), int(p[2]) if len(p) > 2 else 0)
               for p in (points or [])]
        if not pts:
            raise BrowserError("mouse_drag_path needs at least one point")
        try:
            page.mouse.move(pts[0][0], pts[0][1])
            page.mouse.down()
            for x, y, delay in pts[1:]:
                if delay > 0:
                    time.sleep(delay / 1000.0)
                page.mouse.move(x, y)
            page.mouse.up()
        except Exception as exc:  # noqa: BLE001 - input errors are opaque
            try:
                page.mouse.up()
            except Exception as rel_exc:  # noqa: BLE001 - best effort release
                record_failure("service.mouse_drag_path.release", rel_exc)
            raise BrowserError(
                f"rendered mouse_drag_path failed: {exc}") from exc

    # -- captcha-estate primitives (Pass #79) ------------------------------
    # The session side of the per-kind solvers in browser/{ocr,audio,
    # click,question,cloudflare}_solver.py: a CSS-pixel click, a
    # session-authenticated subresource fetch, and frame reads. The
    # frame story, honestly: Playwright reaches every frame on the
    # page (the automation layer the owner controls), so frames are
    # READ here — but in-page JS walkers (browser/forms.py) still
    # skip cross-origin frames, and nothing here pretends otherwise.

    def click_at_px(self, x: float, y: float) -> None:
        """Click at viewport CSS pixels (the click solver's hand).

        Unlike :meth:`click_at` (normalized 0..1 takeover coords),
        this takes the raw CSS-pixel point the solvers compute from
        element boxes. Mouse events land in whatever frame occupies
        that point — no frame switching needed for clicks.
        """
        page = self._require_loaded()
        try:
            page.mouse.click(float(x), float(y))
        except Exception as exc:  # noqa: BLE001 - input errors are opaque
            raise BrowserError(f"rendered click_at_px failed: {exc}") from exc

    def session_fetch_bytes(self, url: str) -> bytes:
        """Fetch ``url`` through the browser CONTEXT's request stack.

        Cookies from the live session ride along and there is no
        CORS gate (this is the context's own request context, not an
        in-page fetch) — the way an audio-captcha payload or any
        session-bound subresource is pulled down. Raises
        :class:`BrowserError` on transport failure or HTTP >= 400.
        """
        self._require_loaded()
        url = (url or "").strip()
        if not url:
            raise BrowserError("session_fetch_bytes needs a URL")
        request = getattr(self._context, "request", None)
        if request is None:
            raise BrowserError(
                "this browser context cannot fetch subresources")
        try:
            resp = request.get(url)
        except Exception as exc:  # noqa: BLE001 - transport errors opaque
            raise BrowserError(
                f"session fetch of {url} failed: {exc}") from exc
        status = int(getattr(resp, "status", 0) or 0)
        if status >= 400:
            raise BrowserError(
                f"session fetch of {url} returned HTTP {status}")
        try:
            body = resp.body()
        except Exception as exc:  # noqa: BLE001
            raise BrowserError(
                f"session fetch of {url} produced no body: {exc}") from exc
        if not body:
            raise BrowserError(f"session fetch of {url} produced no body")
        return bytes(body)

    def frames_html(self) -> list[dict[str, str]]:
        """Every frame's ``{"url", "html"}`` — main frame first.

        Challenge widgets live in iframes (reCAPTCHA, hCaptcha) whose
        DOM the main frame's ``html()`` never shows. A frame whose
        content cannot be read is skipped, never faked.
        """
        page = self._require_loaded()
        frames = getattr(page, "frames", None) or []
        out: list[dict[str, str]] = []
        for frame in frames:
            try:
                html = frame.content()
            except Exception as exc:  # noqa: BLE001 - unreadable frame skips
                record_failure("service.frames_html", exc)
                continue
            out.append({"url": str(getattr(frame, "url", "") or ""),
                        "html": str(html or "")})
        return out

    def frame_evaluate(self, url_substr: str, js: str,
                       arg: Any = _MISSING) -> Any:
        """Run ``js`` in the first frame whose URL contains ``url_substr``.

        The per-frame sibling of :meth:`evaluate` — the seam the
        audio/click solvers use to read a challenge frame's payload
        URL, set its response input, or press its verify button.
        Raises :class:`BrowserError` when no frame matches or the
        driver cannot evaluate there.
        """
        page = self._require_loaded()
        if not (js or "").strip():
            raise BrowserError("frame_evaluate needs JavaScript source")
        needle = (url_substr or "").strip()
        frames = getattr(page, "frames", None) or []
        for frame in frames:
            if needle and needle not in str(getattr(frame, "url", "") or ""):
                continue
            evaluate = getattr(frame, "evaluate", None)
            if evaluate is None:
                raise BrowserError(
                    "this page driver cannot evaluate in frames")
            try:
                if arg is _MISSING:
                    return evaluate(js)
                return evaluate(js, arg)
            except Exception as exc:  # noqa: BLE001 - eval errors opaque
                raise self._action_error("frame_evaluate", exc) from exc
        raise BrowserError(
            f"no frame URL contains {url_substr!r} on this page")

    def pdf(self, path: str | os.PathLike[str] | None = None
            ) -> dict[str, Any]:
        """Save the current page as a PDF (receipts, articles, invoices —
        the Playwright-MCP ``pdf`` evidence)."""
        page = self._require_loaded()
        dest_dir = (Path(self._storage_state_path).parent.parent
                    / "pdfs" / self.session_name)
        dest_dir.mkdir(parents=True, exist_ok=True)
        out = (Path(path) if path
               else dest_dir / f"rendered-{int(time.time() * 1000)}.pdf")
        pdf_fn = getattr(page, "pdf", None)
        if not callable(pdf_fn):
            raise BrowserError("this page driver cannot save PDFs")
        try:
            pdf_fn(path=str(out))
        except Exception as exc:  # noqa: BLE001 - capture errors are opaque
            raise BrowserError(
                f"rendered pdf of {self.url} failed: {exc}") from exc
        if not out.is_file() or out.stat().st_size == 0:
            raise BrowserError(
                f"rendered pdf of {self.url} produced no document")
        return {"path": str(out), "url": self.url, "tab_id": self.tab_id}

    # -- history navigation ------------------------------------------------------
    def _after_navigation(self, page: Any, before: str,
                          action: str) -> dict[str, Any]:
        """Refresh url/title/history after a navigation action and
        notify the live view. Shared by reload/forward/back."""
        try:
            after = page.url
        except Exception as exc:  # noqa: BLE001 - url read is cosmetic
            record_failure("service._after_navigation.url", exc)
            after = before
        if after != before:
            self.url = after
            try:
                self.title = page.title()
            except Exception as exc:  # noqa: BLE001 - title is cosmetic
                record_failure("service._after_navigation.title", exc)
            self.history.append(
                {"url": self.url, "title": self.title, "ts": time.time()})
        _notify_action(self, action)
        return {"ok": True, "url": self.url, "title": self.title,
                "navigated": after != before, "tab_id": self.tab_id}

    def reload(self, *, wait_until: str = "domcontentloaded",
               timeout: int = 60_000) -> dict[str, Any]:
        """Reload the current page (retries a flaky load, refreshes
        session-gated content).

        THE reload for this class (audit F13): a second, simpler
        definition once shadowed this one, so keyword callers (the
        daemon's r_reload op) raised TypeError and no-arg callers got
        a navigate instead of a reload. No-arg callers — the challenge
        ladder's retry rung, the takeover adapter — use the defaults.
        """
        page = self._require_loaded()
        wait_until = (wait_until or "domcontentloaded").strip().lower()
        if wait_until not in _GOTO_WAIT_UNTIL:
            raise BrowserError(
                f"unknown wait_until {wait_until!r} "
                f"(want {'|'.join(sorted(_GOTO_WAIT_UNTIL))})")
        self._pace("reload")
        before = self.url
        try:
            page.reload(wait_until=wait_until, timeout=int(timeout))
        except Exception as exc:  # noqa: BLE001 - reload errors are opaque
            raise self._action_error("reload", exc) from exc
        return self._after_navigation(page, before, "reloaded the page")

    def forward(self) -> dict[str, Any]:
        """Go forward in the tab's history."""
        page = self._require_loaded()
        go_forward = getattr(page, "go_forward", None)
        if not callable(go_forward):
            raise BrowserError("this page driver cannot go forward")
        self._pace("forward")
        before = self.url
        try:
            go_forward()
        except Exception as exc:  # noqa: BLE001 - opaque
            raise self._action_error("forward", exc) from exc
        return self._after_navigation(page, before, "went forward")

    def back(self) -> dict[str, Any]:
        """Go back in the tab's history (the rendered counterpart of
        :meth:`Tab.back`)."""
        page = self._require_loaded()
        go_back = getattr(page, "go_back", None)
        if not callable(go_back):
            raise BrowserError("this page driver cannot go back")
        self._pace("back")
        before = self.url
        try:
            go_back()
        except Exception as exc:  # noqa: BLE001 - opaque
            raise self._action_error("back", exc) from exc
        return self._after_navigation(page, before,
                                      f"went back to {self.url}")

    # -- form intelligence ---------------------------------------------------------
    def candidates(self, name: str, limit: int = 5) -> dict[str, Any]:
        """Ranked candidate controls for ``name`` — the diagnosis half of
        form filling. When a fill fails, this shows what the page
        actually has (with shadow-DOM / iframe flags) so the caller can
        pick the right one instead of guessing."""
        page = self._require_loaded()
        name = (name or "").strip()
        if not name:
            raise BrowserError("rendered candidates needs a field name")
        found = forms.resolve_candidates(page, name, limit=limit)
        return {"field": name, "candidates": found,
                "tab_id": self.tab_id}

    def form_groups(self) -> dict[str, Any]:
        """The page's forms: fields grouped by owning ``<form>`` with each
        form's submit control. Pick the right form before a multi-field
        fill; find the submit target without guessing."""
        page = self._require_loaded()
        return {"forms": forms.describe_forms(page), "tab_id": self.tab_id}

    def extract(self, target: str = "", kind: str = "") -> dict[str, Any]:
        """Structured extraction from the rendered DOM: ``kind`` selects
        headings|tables|forms|meta|nav (same shapes as Tab.extract), or a
        ``target`` tag/#id/.class for plain text."""
        page = self._require_loaded()
        kind = (kind or "").strip().lower()
        if kind and kind not in {"headings", "h", "tables", "table", "forms",
                                 "form", "meta", "head", "nav", "links-structured",
                                 "sitemap"}:
            raise BrowserError(
                f"unknown extract kind {kind!r}; use headings|tables|forms|meta|nav")
        try:
            content = page.content()
        except Exception as exc:  # noqa: BLE001 - extraction errors are opaque
            raise BrowserError(f"rendered extract on {self.url} failed: {exc}") from exc
        dom = parse_html(content)
        if kind in {"headings", "h"}:
            return dom_headings(dom, self.url)
        if kind in {"tables", "table"}:
            return dom_tables(dom, self.url)
        if kind in {"forms", "form"}:
            return dom_forms(dom, self.url)
        if kind in {"meta", "head"}:
            return dom_meta(dom, self.url, self.title)
        if kind in {"nav", "links-structured", "sitemap"}:
            return dom_nav(dom, self.url)
        # selector mode: reuse the plain-tab text-of-elements shape
        wanted = (target or "body").strip()
        nodes = []
        if wanted.startswith("#"):
            ident = wanted[1:]
            nodes = [n for n in dom.walk()
                     if not n.is_text and n.attrs.get("id") == ident]
        elif wanted.startswith("."):
            cls = wanted[1:]
            nodes = [n for n in dom.walk()
                     if not n.is_text and cls in (n.attrs.get("class") or "").split()]
        else:
            nodes = dom.find_all(wanted or "body")
        matches = [n.inner_text().strip()[:2000] for n in nodes[:50]
                   if n.inner_text().strip()]
        return {"url": self.url, "count": len(matches), "matches": matches}

    def cookies(self) -> list[dict[str, Any]]:
        """This tab's live cookie jar (playwright context cookies) as dicts."""
        page = self._require_loaded()
        try:
            raw = self._context.cookies()
        except Exception as exc:  # noqa: BLE001 - cookie errors are opaque
            raise BrowserError(
                f"rendered cookies on {self.url} failed: {exc}") from exc
        out = [{
            "name": c.get("name", ""),
            "value": c.get("value", ""),
            "domain": c.get("domain", ""),
            "path": c.get("path", "/"),
            "secure": bool(c.get("secure")),
            "expires": c.get("expires", -1),
            "http_only": bool(c.get("httpOnly")),
        } for c in (raw or [])]
        out.sort(key=lambda c: (c["domain"], c["path"], c["name"]))
        return out

    def storage_state(self) -> dict[str, Any]:
        """This tab's full storage state (cookies + origins) as a dict.

        Same shape as Playwright's ``context.storage_state()``. Used to
        persist a solved session when a wall clears — the clearance
        cookie plus any storage the wall set.
        """
        page = self._require_loaded()
        try:
            state = self._context.storage_state()
        except Exception as exc:  # noqa: BLE001 - cookie errors are opaque
            raise BrowserError(
                f"rendered storage_state on {self.url} failed: {exc}"
            ) from exc
        if not isinstance(state, dict):
            return {"cookies": [], "origins": []}
        return {"cookies": state.get("cookies") or [],
                "origins": state.get("origins") or []}

    def add_cookies(self, cookies) -> dict[str, Any]:
        """Add cookies to this tab's context (restore a solved session).

        Accepts the stored cookie shape (``http_only`` / ``same_site``)
        or Playwright's (``httpOnly`` / ``sameSite``); entries without
        a name or domain are skipped. Session cookies (no positive
        ``expires``) stay session cookies.
        """
        page = self._require_loaded()
        prepared: list[dict[str, Any]] = []
        for cookie in (cookies or []):
            if not isinstance(cookie, dict):
                continue
            name = str(cookie.get("name") or "")
            domain = str(cookie.get("domain") or "")
            if not name or not domain:
                continue
            entry: dict[str, Any] = {
                "name": name,
                "value": str(cookie.get("value") or ""),
                "domain": domain,
                "path": str(cookie.get("path") or "/") or "/",
            }
            expires = cookie.get("expires")
            if isinstance(expires, (int, float)) and expires > 0:
                entry["expires"] = float(expires)
            if cookie.get("secure"):
                entry["secure"] = True
            http_only = cookie.get("httpOnly", cookie.get("http_only"))
            if http_only:
                entry["httpOnly"] = True
            same_site = cookie.get("sameSite", cookie.get("same_site"))
            if same_site in ("Strict", "Lax", "None"):
                entry["sameSite"] = same_site
            prepared.append(entry)
        try:
            self._context.add_cookies(prepared)
        except Exception as exc:  # noqa: BLE001 - cookie errors are opaque
            raise BrowserError(
                f"rendered add_cookies on {self.url} failed: {exc}"
            ) from exc
        return {"ok": True, "added": len(prepared)}

    def upload(self, selector: str, file_path: str, *,
               verify: bool = True) -> dict[str, Any]:
        """Set a ``<input type="file">`` to a real local file (playwright
        set_input_files). The file must exist — fail fast otherwise.

        ``verify`` (default True) reads the input's ``files`` list back:
        an upload the page's JS clears or rejects raises instead of a
        silent empty submit. The result reports the attached file name.
        """
        page = self._require_loaded()
        selector = (selector or "").strip()
        path = os.path.abspath(os.path.expanduser((file_path or "").strip()))
        if not selector:
            raise BrowserError("rendered upload needs a selector")
        if not os.path.isfile(path):
            raise BrowserError(f"rendered upload: not a file: {file_path!r}")
        self._pace("upload")
        try:
            page.set_input_files(selector, path)
        except Exception as exc:  # noqa: BLE001 - upload errors are opaque
            raise self._action_error(
                "upload", exc,
                detail=f"{file_path!r} -> {selector!r}") from exc
        attached = ""
        verified = False
        if verify and self._can_evaluate():
            try:
                state = page.evaluate(
                    """(sel) => {
                        const el = document.querySelector(sel);
                        if (!el || !el.files) return null;
                        return {n: el.files.length,
                                name: el.files[0] ? el.files[0].name : ''};
                    }""", selector)
            except Exception as exc:  # noqa: BLE001 - eval errors opaque
                raise self._action_error(
                    "upload-verify", exc,
                    detail=f"{file_path!r} -> {selector!r}") from exc
            if state is None:
                verified = False  # driver cannot read back; not a failure
            elif not state.get("n"):
                paths = self._fail_snapshot("upload-verify")
                where = ""
                if paths:
                    where = " (evidence: " + ", ".join(
                        f"{k}={v}" for k, v in paths.items()) + ")"
                raise BrowserError(
                    f"rendered upload of {file_path!r} did not attach on "
                    f"{self.url or '(no page)'}: the file input holds "
                    f"0 file(s){where}")
            else:
                attached = str(state.get("name") or "")
                verified = True
        _notify_action(self, f"uploaded {path!r}")
        return {"ok": True, "selector": selector, "path": path,
                "attached": attached, "verified": verified,
                "tab_id": self.tab_id}

    def trigger_download(self, target: str,
                         dest_dir: str | os.PathLike[str]) -> dict[str, Any]:
        """Click ``target`` and capture the download it triggers
        (playwright expect_download). Returns the saved path; the caller
        (the service) registers it in the download registry."""
        page = self._require_loaded()
        target = (target or "").strip()
        if not target:
            raise BrowserError("trigger_download needs a target")
        dest = Path(dest_dir)
        dest.mkdir(parents=True, exist_ok=True)
        selector = (target if target[:1] in {"#", ".", "["} or ">>" in target
                    else f"text={target}")
        self._pace("download")
        # Suppress the context-level auto-capture while the explicit
        # expect_download runs — the file must be saved exactly once.
        self._auto_suppress = True
        try:
            with page.expect_download() as download_info:
                page.click(selector)
            download = download_info.value
        except Exception as exc:  # noqa: BLE001 - download errors are opaque
            raise self._action_error(
                "download", exc, detail=f"trigger {target!r}") from exc
        finally:
            self._auto_suppress = False
        suggested = str(getattr(download, "suggested_filename", "") or "download.bin")
        safe = "".join(c if (c.isalnum() or c in "._-") else "_"
                       for c in suggested).strip("._") or "download.bin"
        out = dest / f"{int(time.time() * 1000)}-{safe}"
        try:
            download.save_as(str(out))
        except Exception as exc:  # noqa: BLE001 - save errors are opaque
            raise BrowserError(f"could not save download to {out}: {exc}") from exc
        if not out.is_file() or out.stat().st_size == 0:
            raise BrowserError(f"download from {self.url} produced no file")
        return {"path": str(out), "url": self.url,
                "suggested_filename": suggested, "tab_id": self.tab_id}

    def state(self) -> dict[str, Any]:
        return {
            "tab_id": self.tab_id,
            "session_name": self.session_name,
            "url": self.url,
            "title": self.title,
            "history": [dict(h) for h in self.history],
            "error": self.error,
            "rendered": True,
        }

    def close(self) -> None:
        """Persist cookies (storage_state) to the session dir, then tear the
        browser down. A state-save failure is logged, never masks teardown."""
        if self._context is not None:
            try:
                self._persist_state()
            except Exception as exc:  # noqa: BLE001 - persistence best effort
                _log.warning("rendered tab %s: could not persist cookies: %s",
                             self.tab_id, exc)
        self._teardown_quiet()

    def to_dict(self) -> dict[str, Any]:
        return {
            "tab_id": self.tab_id,
            "url": self.url,
            "title": self.title,
            "history": [dict(h) for h in self.history],
            "rendered": True,
        }


class SessionHandle:
    """The tabs of one named browsing session."""

    def __init__(self, name: str, service: BrowserService) -> None:
        self.name = name
        self._service = service
        self._tabs: dict[str, Tab] = {}
        self._active_tab_id: str = ""
        #: Plain-HTTP identity profile for this session's tabs
        #: (a BrowserProfile, or None) — set by
        #: BrowserService.open_session(profile=...).
        self.browser_profile: Any = None

    # -- tabs ----------------------------------------------------------------
    def open_tab(self, url: str = "") -> Tab:
        from .limits import limit as _limit
        _cap = int(_limit("tabs_per_session"))
        if _cap > 0 and len(self._tabs) >= _cap:
            raise BrowserError(
                f"tab cap reached for session {self.name!r} "
                f"({_cap}, NM_BROWSER_MAX_TABS_PER_SESSION; "
                "0 = unlimited)")
        tab_id = ulid_now()
        tab = self._service._make_tab(self, tab_id)
        self._tabs[tab_id] = tab
        self._active_tab_id = tab_id
        if (url or "").strip():
            try:
                tab.navigate(url)
            except BrowserError:
                # an un-navigable tab is still a tab (mirrors restore
                # tolerance); the error is recorded on the tab.
                tab.error = f"open_tab navigate failed for {url}"
                _log.warning("open_tab %s: initial navigate failed", url)
        return tab

    def close_tab(self, tab_id: str) -> None:
        tab = self._tabs.get(tab_id)
        if tab is None:
            raise BrowserError(f"unknown tab {tab_id!r} in session {self.name!r}")
        tab.close()
        del self._tabs[tab_id]
        if self._active_tab_id == tab_id:
            self._active_tab_id = next(iter(self._tabs), "")

    def switch_tab(self, tab_id: str) -> Tab:
        tab = self._tabs.get(tab_id)
        if tab is None:
            raise BrowserError(f"unknown tab {tab_id!r} in session {self.name!r}")
        self._active_tab_id = tab_id
        return tab

    @property
    def active_tab(self) -> Tab:
        tab = self._tabs.get(self._active_tab_id)
        if tab is None:
            raise BrowserError(f"session {self.name!r} has no active tab")
        return tab

    def list_tabs(self) -> list[dict[str, str]]:
        return [
            {"tab_id": t.tab_id, "url": t.url, "title": t.title}
            for t in self._tabs.values()
        ]

    def navigate(self, url: str) -> dict[str, Any]:
        return self.active_tab.navigate(url)

    def history(self) -> list[dict[str, Any]]:
        """Merged history of all tabs, oldest first."""
        merged: list[dict[str, Any]] = []
        for tab in self._tabs.values():
            for entry in tab.history:
                merged.append({"tab_id": tab.tab_id, **entry})
        merged.sort(key=lambda e: e.get("ts", 0.0))
        return merged

    # -- persistence -----------------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        return {
            "tabs": [t.to_dict() for t in self._tabs.values()],
            "active_tab_id": self._active_tab_id,
        }


# ── service ──────────────────────────────────────────────────────────────────


class RenderedTabTakeoverAdapter:
    """Bridge a :class:`RenderedTab` to the takeover tab protocol.

    RenderedTab's shape differs in two places: ``html()`` returns a
    dict (``{"html": ...}``) where the protocol wants ``str``, and the
    frame source is ``screenshot_bytes()`` where the protocol wants
    ``screenshot_png()``. Everything else (click/type/key/scroll/reload)
    delegates directly — the owner drives the same live Playwright page.
    """

    def __init__(self, tab: Any) -> None:
        self._tab = tab

    @property
    def url(self) -> str:
        return str(getattr(self._tab, "url", "") or "")

    @property
    def title(self) -> str:
        return str(getattr(self._tab, "title", "") or "")

    @property
    def cdp_http_url(self) -> str:
        """The tab's CDP HTTP endpoint (loopback) for the Node
        transport's screencast, or "" when the tab has none."""
        getter = getattr(self._tab, "cdp_http_url", None)
        try:
            value = getter() if callable(getter) else getter
        except Exception:  # noqa: BLE001 - tab reads are data
            return ""
        return str(value or "")

    def html(self) -> str:
        raw = self._tab.html()
        if isinstance(raw, dict):
            return str(raw.get("html") or "")
        return str(raw or "")

    def reload(self) -> None:
        self._tab.reload()

    def screenshot_png(self) -> bytes:
        shot = getattr(self._tab, "screenshot_png", None)
        if callable(shot):
            return bytes(shot())
        return bytes(self._tab.screenshot_bytes())

    def click_norm(self, x: float, y: float) -> None:
        self._tab.click_norm(x, y)

    def type_text(self, text: str) -> None:
        # Focused typing lives on type_into_focused (see RenderedTab):
        # the (target, text) type_text would raise TypeError on a real
        # tab. Duck-typed tabs without it fall back to legacy
        # single-arg type_text.
        focused = getattr(self._tab, "type_into_focused", None)
        if callable(focused):
            focused(text)
            return
        self._tab.type_text(text)

    def cookies(self) -> list[dict[str, Any]]:
        """Solved-session save needs cookies; delegate, [] when absent."""
        getter = getattr(self._tab, "cookies", None)
        if not callable(getter):
            return []
        try:
            return list(getter() or [])
        except Exception as exc:  # noqa: BLE001 - save is best effort
            record_failure("service.cookies", exc)
            return []

    def storage_state(self) -> dict[str, Any]:
        """Solved-session save prefers storage_state; {} when absent."""
        getter = getattr(self._tab, "storage_state", None)
        if not callable(getter):
            return {}
        try:
            state = getter()
            return dict(state) if isinstance(state, dict) else {}
        except Exception as exc:  # noqa: BLE001 - save is best effort
            record_failure("service.storage_state", exc)
            return {}

    def add_cookies(self, cookies: list[dict[str, Any]]) -> dict[str, Any]:
        """Solved-session restore; no-op when the tab cannot take them."""
        adder = getattr(self._tab, "add_cookies", None)
        if not callable(adder):
            return {"ok": False, "reason": "tab cannot take cookies"}
        return adder(cookies)

    def press_key(self, key: str) -> None:
        self._tab.press_key(key)

    def scroll_norm(self, dx: float, dy: float) -> None:
        self._tab.scroll_norm(dx, dy)

    # -- slider-solver protocol (delegate; fail loudly when absent) ---

    def element_image_bytes(self, selector: str) -> bytes:
        fn = getattr(self._tab, "element_image_bytes", None)
        if not callable(fn):
            raise BrowserError("this tab cannot capture element images")
        return bytes(fn(selector))

    def element_box(self, selector: str) -> dict[str, Any]:
        fn = getattr(self._tab, "element_box", None)
        if not callable(fn):
            raise BrowserError("this tab cannot report element boxes")
        return dict(fn(selector))

    def mouse_drag_path(self, points: Any) -> None:
        fn = getattr(self._tab, "mouse_drag_path", None)
        if not callable(fn):
            raise BrowserError("this tab cannot perform mouse drags")
        fn(points)

    # -- captcha-estate protocol (delegate; fail loudly when absent) --

    def click_at_px(self, x: float, y: float) -> None:
        fn = getattr(self._tab, "click_at_px", None)
        if not callable(fn):
            raise BrowserError("this tab cannot click at CSS pixels")
        fn(x, y)

    def session_fetch_bytes(self, url: str) -> bytes:
        fn = getattr(self._tab, "session_fetch_bytes", None)
        if not callable(fn):
            raise BrowserError(
                "this tab cannot fetch subresources through its session")
        return bytes(fn(url))

    def frames_html(self) -> list[dict[str, str]]:
        fn = getattr(self._tab, "frames_html", None)
        if not callable(fn):
            raise BrowserError("this tab cannot read its frames")
        return list(fn())

    def frame_evaluate(self, url_substr: str, js: str,
                       arg: Any = None) -> Any:
        fn = getattr(self._tab, "frame_evaluate", None)
        if not callable(fn):
            raise BrowserError("this tab cannot evaluate in frames")
        return fn(url_substr, js, arg)


class BrowserService:
    """Multi-session, multi-tab browsing built on ``tools.browser``.

    * sessions map to cookie directories (logins persist across restarts);
    * tabs track their own history;
    * downloads reuse the owning tab's cookies;
    * screenshots use real headless Chromium via playwright — never faked.
    """

    def __init__(
        self,
        *,
        data_dir: str | os.PathLike[str] | None = None,
        artifact_store: Any = None,
        mission_id: str = "",
        stealth: dict[str, Any] | None = None,
        cookie_estate: Any = None,
        estate_fail_closed: bool = False,
    ) -> None:
        self.data_dir = Path(
            data_dir if data_dir is not None
            else Path.home() / ".nomorals" / "browser-service"
        ).expanduser()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        #: The unified cookie estate (Navigator A6), injected
        #: by the caller; None = opened lazily from the home
        #: DB on first use (failure cached, legacy jars).
        #: ``estate_fail_closed`` (Devon's service): a missing
        #: estate raises instead of falling back to the home
        #: DB — see :attr:`cookie_estate` (Track A L1).
        self._cookie_estate = cookie_estate
        self._estate_failed = False
        self._estate_fail_closed = bool(estate_fail_closed)
        self._sessions: dict[str, SessionHandle] = {}
        self._rendered_tabs: dict[str, RenderedTab] = {}
        #: playwright driver for rendered tabs: started once, lazily, and
        #: kept for the service's lifetime — the sync API cannot be
        #: stopped and restarted in one thread.
        self._pw_cm: Any = None
        self._playwright: Any = None
        self._artifact_store = artifact_store
        self._mission_id = mission_id or ""
        #: default stealth profile for rendered tabs (merged over the
        #: built-in defaults; per-tab overrides in open_rendered_tab).
        #: Fail fast on unknown keys — a silently ignored profile is a lie.
        self._stealth = _merge_stealth(None, stealth)
        #: per-session proxy URL (in-memory only — never persisted to
        #: sessions.json, since URLs can carry credentials).
        self._session_proxies: dict[str, str] = {}
        #: per-session proxy trust tier, parallel to _session_proxies.
        #: The tier gate consults this before credential-carrying work.
        self._session_proxy_tiers: dict[str, str] = {}
        #: proxy pool (duck-typed — see attach_proxy_pool). The pool lives
        #: at L5 (nomorals/connectors), which L4 must not import, so the
        #: service talks to any object with a conforming rotate().
        self._proxy_pool: Any = None
        #: download registry: id -> record (persisted to downloads.json).
        self._downloads: dict[str, dict[str, Any]] = {}
        self._load_downloads()
        #: pacing between browser actions, shared by every tab this
        #: service opens. NOMORALS_BROWSER_PACING pins it at startup
        #: ("delay_ms,jitter_ms"); otherwise starts disabled — pacing is
        #: an explicit owner setting, never a silent default.
        try:
            self._pacing = pacing_from_env() or Pacing.disabled()
        except ValueError as exc:
            raise BrowserError(str(exc)) from exc
        #: session name -> active rendered tab id (for tab switching).
        self._active_rendered: dict[str, str] = {}
        #: Viewable browser (gapfix124): every service registers its
        #: live tabs in the process-wide session registry, so
        #: /browser watch can see per-job services too — not just the
        #: two objects the old probe knew. Weak refs: a collected
        #: service drops out by itself; registration never raises.
        try:
            from .sessions import register_service

            register_service(self, label=self._mission_id)
        except Exception:  # noqa: BLE001 - registration never breaks init
            pass

    # -- pacing ------------------------------------------------------------------
    @property
    def pacing(self) -> Pacing:
        """The pacing shared by this service's tabs."""
        return self._pacing

    @property
    def cookie_estate(self) -> Any:
        """The service's unified cookie estate (Navigator A6),
        or None when the home DB cannot be opened.  The
        estate is opened lazily so a service that never
        touches cookies never touches the home DB; the
        failure is cached and every tab falls back to its
        legacy jar instead of raising — UNLESS the service
        is fail-closed (Devon's): then the failure raises
        :class:`BrowserError` instead of returning None, so
        no tab is ever built on the home estate by accident
        (Track A L1). Callers that only need the estate
        opportunistically should catch that raise."""
        if self._cookie_estate is not None:
            return self._cookie_estate
        if self._estate_failed:
            if self._estate_fail_closed:
                raise BrowserError(
                    "this service's cookie estate cannot be "
                    "opened — refusing to fall back to the home "
                    "estate")
            return None
        try:
            from ..storage.cookie_estate import home_estate

            self._cookie_estate = home_estate(
                legacy_roots={"service_data_dir": str(self.data_dir)})
            return self._cookie_estate
        except Exception as exc:  # noqa: BLE001 - estate is an enhancement
            self._estate_failed = True
            if self._estate_fail_closed:
                raise BrowserError(
                    "this service's cookie estate cannot be "
                    "opened — refusing to fall back to the home "
                    f"estate: {exc}") from exc
            return None

    def set_pacing(self, pacing: Pacing | None = None, *,
                   enabled: bool | None = None,
                   delay_ms: int | None = None,
                   jitter_ms: int | None = None,
                   per_action: dict[str, Any] | None = None) -> dict[str, Any]:
        """Configure pacing between browser actions.

        Pass a :class:`Pacing` outright, or keyword tweaks applied over
        the current one (``per_action`` maps action names to
        ``[delay_ms, jitter_ms]`` pairs overriding the global cadence).
        Because tabs hold a reference to this same object, live tabs pick
        the change up immediately. Returns the active configuration.
        """
        # Mutate in place: tabs hold a reference to this same object, so
        # live tabs pick the change up immediately.
        if pacing is not None:
            if not isinstance(pacing, Pacing):
                raise BrowserError(
                    f"set_pacing needs a Pacing, got {type(pacing).__name__}")
            self._pacing.enabled = pacing.enabled
            self._pacing.delay_ms = pacing.delay_ms
            self._pacing.jitter_ms = pacing.jitter_ms
            self._pacing.per_action = dict(pacing.per_action)
        else:
            if enabled is not None:
                self._pacing.enabled = bool(enabled)
            if delay_ms is not None:
                self._pacing.delay_ms = max(0, int(delay_ms))
            if jitter_ms is not None:
                self._pacing.jitter_ms = max(0, int(jitter_ms))
            if per_action is not None:
                if not isinstance(per_action, dict):
                    raise BrowserError(
                        "set_pacing per_action must be a "
                        "{action: [delay_ms, jitter_ms]} mapping")
                cleaned: dict[str, tuple[int, int]] = {}
                for act, pair in per_action.items():
                    try:
                        cleaned[str(act).strip().lower()] = (
                            max(0, int(pair[0])), max(0, int(pair[1])))
                    except (TypeError, ValueError, IndexError) as exc:
                        raise BrowserError(
                            f"set_pacing per_action[{act!r}] must be "
                            f"[delay_ms, jitter_ms]: {exc}") from exc
                self._pacing.per_action = cleaned
            if ((self._pacing.delay_ms or self._pacing.jitter_ms
                 or self._pacing.per_action)
                    and not self._pacing.enabled):
                raise BrowserError(
                    "pacing has delay/jitter configured but enabled=False — "
                    "pass enabled=True or clear the delays")
        _emit("browser.pacing.configured", dict(self._pacing.describe()))
        return self._pacing.describe()

    # -- proxies -----------------------------------------------------------------
    def attach_proxy_pool(self, pool: Any) -> dict[str, Any]:
        """Attach a proxy pool for traffic rotation.

        ``pool`` is duck-typed (the pool connector lives at L5, which this
        L4 service must not import): any object whose ``rotate()`` returns
        a mapping carrying the proxy's connection URL under
        ``"url_with_auth"`` (exactly what
        ``nomorals.connectors.proxypool.ProxyPoolConnector.rotate()``
        returns). The pool is live-probed once at attach time — a dead
        pool fails here, not on the first download.
        """
        rotate = getattr(pool, "rotate", None)
        if not callable(rotate):
            raise BrowserError(
                "proxy pool needs a rotate() method returning "
                "{'url_with_auth': ...}")
        try:
            probe = rotate()
        except Exception as exc:
            raise BrowserError(f"proxy pool rotate() failed: {exc}") from exc
        if not isinstance(probe, dict) or not probe.get("url_with_auth"):
            raise BrowserError(
                "proxy pool rotate() must return a mapping with 'url_with_auth'")
        self._proxy_pool = pool
        _emit("browser.proxy.attached", {"pool": type(pool).__name__})
        _log.info("browser service: proxy pool attached (%s)",
                  type(pool).__name__)
        return {"attached": True, "pool": type(pool).__name__}

    def detach_proxy_pool(self) -> None:
        """Detach the pool and clear every session/tab proxy (direct traffic)."""
        self._proxy_pool = None
        self._session_proxies = {}
        self._session_proxy_tiers = {}
        for handle in self._sessions.values():
            for tab in handle._tabs.values():
                tab.session.set_proxy("")
        _emit("browser.proxy.detached", {})

    def proxy_pool_attached(self) -> bool:
        return self._proxy_pool is not None

    def rotate_proxy(self, session_name: str = "", *,
                    require_tier: str | None = None,
                    carries_credentials: bool = False) -> dict[str, Any]:
        """Pull the next healthy proxy from the pool and apply it.

        With ``session_name`` given, only that session's tabs (and future
        tabs — new tabs inherit the session proxy); empty applies to every
        open session. Returns the masked proxy URL and what it covered.

        Tier gate: the pool is asked through ``select()`` when it has
        one (the real proxypool enforces the gate); pools exposing only
        ``rotate()`` get the picked proxy's tier checked here.
        ``carries_credentials=True`` refuses a ``free`` proxy with a
        typed ``TierGateRefusal`` — free tier is never on an
        authenticated path.
        """
        if self._proxy_pool is None:
            raise BrowserError(
                "no proxy pool attached — attach_proxy_pool() first")
        try:
            # The decision is minted by the one route authority
            # (doc 17 P2): it delegates to the pool's select() when
            # the pool has one (the real proxypool enforces the
            # gate); a rotate-only pool gets rotate() + the gate
            # composed inside the authority.  Either way the decision
            # is journaled as a route receipt.  The post-check below
            # still runs: the service never trusts the pool's word
            # alone.
            from ..core.proxy_routing import (
                RouteAuthority,
                RouteReceiptJournal,
                default_receipts_path,
            )

            details = RouteAuthority(
                RouteReceiptJournal(default_receipts_path())).decide_pool(
                    self._proxy_pool, consumer="browser",
                    require_tier=require_tier,
                    carries_credentials=carries_credentials)
        except BrowserError:
            raise
        except Exception as exc:
            # A typed tier refusal propagates as-is — it is the gate
            # doing its job, not a pool failure.
            from ..core.proxy_tiers import TierGateRefusal

            if isinstance(exc, TierGateRefusal):
                raise
            raise BrowserError(f"proxy pool rotate() failed: {exc}") from exc
        proxy_url = (details or {}).get("url_with_auth", "") \
            if isinstance(details, dict) else ""
        if not proxy_url:
            raise BrowserError(
                "proxy pool rotate() returned no url_with_auth")
        tier = normalize_tier(
            (details or {}).get("tier", "free")
            if isinstance(details, dict) else "free")
        # Verify here too: a duck-typed pool's select() may not enforce
        # the gate, so the service never trusts the pool's word alone.
        TierGate.require(tier, carries_credentials=carries_credentials,
                         require_tier=require_tier)
        if session_name:
            names = [session_name]
        else:
            # Every session, plain or rendered-only (rendered
            # tabs live in _rendered_tabs, not in _sessions).
            names = sorted(set(self._sessions)
                           | {t.session_name
                              for t in self._rendered_tabs.values()})
        applied = 0
        relaunched = 0
        failures: list[str] = []
        for name in names:
            handle = self._sessions.get(name)
            rendered_here = [
                t for t in self._rendered_tabs.values()
                if t.session_name == name]
            if handle is None and not rendered_here:
                raise BrowserError(f"unknown session {name!r}")
            self._session_proxies[name] = proxy_url
            self._session_proxy_tiers[name] = tier
            if handle is not None:
                for tab in handle._tabs.values():
                    tab.session.set_proxy(proxy_url)
                    applied += 1
            for tab in rendered_here:
                # A rendered tab's proxy is bound at Chromium
                # launch — it cannot be set live. Relaunch it
                # through the new proxy (new tab first, old
                # tab closed only after) instead of silently
                # skipping it, which the old code did.
                try:
                    self.relaunch_rendered_tab(
                        tab.tab_id, proxy=proxy_url)
                    relaunched += 1
                except Exception as exc:  # noqa: BLE001 - per-tab
                    failures.append(f"{tab.tab_id}: {exc}")
        _emit("browser.proxy.rotated", {
            "session": session_name or "*",
            "proxy": _mask_proxy(proxy_url),
            "tabs": applied,
            "rendered_relaunched": relaunched,
            "tier": tier,
        })
        result: dict[str, Any] = {
            "proxy": _mask_proxy(proxy_url), "sessions": names,
            "tabs": applied, "rendered_relaunched": relaunched,
            "tier": tier}
        if failures:
            result["rendered_failures"] = failures
        return result

    def set_session_proxy(self, session_name: str,
                          proxy_url: str = "", *,
                          tier: str = "direct",
                          carries_credentials: bool = False) -> dict[str, Any]:
        """Pin a session to an explicit proxy URL ("" = direct traffic).

        ``tier`` declares the proxy's trust tier (default ``direct`` —
        an explicit URL with no tier claim is treated as the caller's
        own direct route, not a scraped free proxy).  The tier gate
        runs before the pin: ``tier="free"`` +
        ``carries_credentials=True`` refuses with a typed
        ``TierGateRefusal``.  Callers that know the session will carry
        a login must pass ``carries_credentials=True``.
        """
        handle = self._sessions.get(session_name)
        rendered_here = [t for t in self._rendered_tabs.values()
                         if t.session_name == session_name]
        if handle is None and not rendered_here:
            raise BrowserError(f"unknown session {session_name!r}")
        proxy_url = (proxy_url or "").strip()
        tier = normalize_tier(tier) if proxy_url else "direct"
        TierGate.require(tier, carries_credentials=carries_credentials)
        self._session_proxies[session_name] = proxy_url
        self._session_proxy_tiers[session_name] = tier
        applied = 0
        relaunched = 0
        failures: list[str] = []
        if handle is not None:
            for tab in handle._tabs.values():
                tab.session.set_proxy(proxy_url)
                applied += 1
        for tab in rendered_here:
            # Rendered tabs relaunch through the new proxy
            # (launch-bound, never live-set) — see
            # relaunch_rendered_tab. New tab first, old tab
            # closed only after it loads.
            try:
                self.relaunch_rendered_tab(tab.tab_id,
                                           proxy=proxy_url)
                relaunched += 1
            except Exception as exc:  # noqa: BLE001 - per-tab
                failures.append(f"{tab.tab_id}: {exc}")
        _emit("browser.proxy.set", {
            "session": session_name,
            "proxy": _mask_proxy(proxy_url) if proxy_url else "direct",
            "tier": tier,
        })
        result: dict[str, Any] = {
            "session": session_name,
            "proxy": _mask_proxy(proxy_url) if proxy_url else "direct",
            "tier": tier,
            "tabs": applied,
            "rendered_relaunched": relaunched}
        if failures:
            result["rendered_failures"] = failures
        return result

    def session_proxy_tier(self, session_name: str) -> str:
        """The trust tier of a session's proxy (``direct`` = no proxy)."""
        return self._session_proxy_tiers.get(session_name, "direct")

    def require_session_tier(self, session_name: str, *,
                             carries_credentials: bool = False,
                             require_tier: str | None = None) -> str:
        """Gate a session's current proxy for the work about to run.

        Raises a typed ``TierGateRefusal`` when the session's proxy tier
        may not carry it — the check login flows run before touching a
        credential.  Returns the session's tier when allowed.
        """
        tier = self.session_proxy_tier(session_name)
        TierGate.require(tier, carries_credentials=carries_credentials,
                         require_tier=require_tier)
        return tier

    def session_proxy(self, session_name: str) -> str:
        """The proxy URL configured for a session ("" = direct). Masked? No —
        this is the real URL; callers that display it must mask it."""
        return self._session_proxies.get(session_name, "")

    # -- sessions --------------------------------------------------------------
    def _cookie_dir(self, name: str) -> str:
        return str(self.data_dir / "cookies" / name)

    def _make_tab(self, handle: SessionHandle, tab_id: str) -> Tab:
        session = BrowserSession(
            name=f"{handle.name}:{tab_id}",
            session_dir=self._cookie_dir(handle.name),
            cookie_estate=self.cookie_estate,
        )
        # A plain-HTTP identity profile on the session (item 7:
        # BrowserProfile is wired here, not a parallel dead
        # system): its UA, headers, proxy and cookies ride on
        # every tab the session opens.
        profile = getattr(handle, "browser_profile", None)
        if profile is not None:
            session.apply_profile(profile)
        # new tabs inherit the session's proxy (rotation applies live)
        proxy = self._session_proxies.get(handle.name, "")
        if proxy:
            session.set_proxy(proxy)
        tab = Tab(tab_id=tab_id, session_name=handle.name, session=session)
        tab.pacing = self._pacing
        return tab

    def open_session(self, name: str, *,
                     profile: Any = None) -> SessionHandle:
        """Open a plain-HTTP session, optionally under a
        :class:`BrowserProfile` identity (``profile`` is a
        profile object, a stored profile name, or None).
        A stored name is loaded from the service's
        ``profiles/`` dir (``ProfileStore``); the profile's
        user agent, headers, proxy and cookies then apply to
        every tab in the session (see
        :meth:`BrowserSession.apply_profile`). This is the
        plain-HTTP tab path the parallel profile system was
        wired into (Track A item 7) — Devon profiles are a
        separate system (``devon_browser``) and are untouched.
        """
        name = (name or "").strip()
        if not name:
            raise BrowserError("session name must not be empty")
        if name in self._sessions:
            raise BrowserError(f"session {name!r} is already open")
        from .limits import limit as _limit
        _cap = int(_limit("sessions"))
        if _cap > 0 and len(self._sessions) >= _cap:
            raise BrowserError(
                f"session cap reached ({_cap}, "
                "NM_BROWSER_MAX_SESSIONS; 0 = unlimited)")
        resolved = self._resolve_browser_profile(profile)
        handle = SessionHandle(name, self)
        handle.browser_profile = resolved
        self._sessions[name] = handle
        _emit("browser.session.opened", {
            "session": name,
            "profile": (resolved.name if resolved is not None
                        else "")})
        return handle

    def _resolve_browser_profile(self, profile: Any) -> Any:
        """A profile argument → a :class:`BrowserProfile` or
        None. Accepts a profile object (validated), a stored
        profile name (loaded from ``<data_dir>/profiles``),
        or None."""
        if profile is None:
            return None
        from .profiles import BrowserProfile, ProfileStore

        if isinstance(profile, BrowserProfile):
            errs = profile.validate()
            if errs:
                raise BrowserError(
                    "browser profile is invalid: " + "; ".join(errs))
            return profile
        if isinstance(profile, str) and profile.strip():
            store = ProfileStore(self.data_dir / "profiles")
            try:
                return store.load(profile.strip())
            except Exception as exc:
                raise BrowserError(str(exc)) from exc
        raise BrowserError(
            "browser profile must be a BrowserProfile or a "
            f"stored profile name, got {type(profile).__name__}")

    def save_browser_profile(self, profile: Any) -> str:
        """Persist a :class:`BrowserProfile` under this
        service's ``profiles/`` dir so :meth:`open_session`
        can load it by name. Returns the stored path."""
        from .profiles import BrowserProfile, ProfileStore

        if not isinstance(profile, BrowserProfile):
            raise BrowserError(
                "save_browser_profile needs a BrowserProfile, got "
                f"{type(profile).__name__}")
        return str(ProfileStore(self.data_dir / "profiles").save(profile))

    def list_browser_profiles(self) -> list[str]:
        """Names of the stored plain-HTTP browser profiles."""
        from .profiles import ProfileStore

        return ProfileStore(self.data_dir / "profiles").list_profiles()

    def close_session(self, name: str) -> None:
        handle = self._sessions.get(name)
        if handle is None:
            raise BrowserError(f"unknown session {name!r}")
        for tab_id in list(handle._tabs):
            handle.close_tab(tab_id)
        for tab_id, tab in list(self._rendered_tabs.items()):
            if tab.session_name == name:
                tab.close()
                del self._rendered_tabs[tab_id]
        del self._sessions[name]
        self.save()
        _emit("browser.session.closed", {"session": name})

    # -- rendered tabs (real headless Chromium via playwright) -----------------
    def _rendered_state_path(self, session_name: str) -> Path:
        return Path(self._cookie_dir(session_name)) / "playwright-storage.json"

    def _driver(self) -> Any:
        """The started playwright driver object, created once and kept for
        the service's lifetime. Fail fast with the install hint when
        playwright is missing or the driver won't start."""
        if self._playwright is not None:
            return self._playwright
        sync_playwright = _require_playwright_sync()  # fail fast first
        try:
            # NOTE: sync_playwright() returns a context manager; .chromium
            # only exists on the object start() returns (what ``with``
            # binds as ``p``). Teardown is __exit__ — there is no stop().
            self._pw_cm = sync_playwright()
            self._playwright = self._pw_cm.start()
        except Exception as exc:  # noqa: BLE001 - driver errors are opaque
            self._pw_cm = None
            self._playwright = None
            raise BrowserError(
                f"rendered tabs could not start the playwright driver: "
                f"{exc}. {_PLAYWRIGHT_HINT}"
            ) from exc
        return self._playwright

    def shutdown(self) -> None:
        """Close all rendered tabs and stop the playwright driver.

        Idempotent. After this, rendered tabs cannot be opened again on
        this service (the sync API cannot restart in one thread) — only
        call it when the service is truly done.
        """
        for tab_id in list(self._rendered_tabs):
            try:
                self.close_rendered_tab(tab_id)
            except Exception as exc:  # noqa: BLE001 - shutdown must complete
                _log.warning("shutdown: closing rendered tab %s failed: %s",
                             tab_id, exc)
        cm, self._pw_cm = self._pw_cm, None
        self._playwright = None
        if cm is not None:
            try:
                cm.__exit__(None, None, None)
            except Exception as exc:  # noqa: BLE001 - shutdown best effort
                _log.warning("browser service shutdown failed: %s", exc)

    def open_rendered_tab(self, session_name: str, url: str = "",
                          proxy: str = "", *,
                          stealth: dict[str, Any] | None = None,
                          shot_on_error: bool = True,
                          retries: int = 2,
                          extra_init_scripts: list[str] | None = None,
                          extra_launch_args: list[str] | None = None,
                          geolocation: dict[str, Any] | None = None,
                          estate_source: str | None = None,
                          ) -> RenderedTab:
        """Open a playwright-backed tab in ``session_name``'s cookie space.

        For JavaScript/Cloudflare-guarded pages that plain-HTTP tabs cannot
        pass. Cookies persist via playwright storage_state in the session's
        cookie dir. ``proxy`` overrides the session's proxy for this tab
        ("" = inherit the session proxy, which may itself be direct).
        ``stealth`` overrides the service's stealth profile for this tab;
        ``shot_on_error`` captures screenshot+DOM on action failures;
        ``retries`` is the navigate retry count. ``estate_source``
        scopes the tab's estate reads/writes to one writer
        (``devon-profile:<name>`` for a Devon profile tab);
        None = the shared service source. Fail fast: raises
        BrowserError when playwright or its chromium build is missing, or
        when the initial navigate fails — and, on a fail-closed
        service, when the cookie estate cannot be opened.
        """
        session_name = (session_name or "").strip()
        if not session_name:
            raise BrowserError("session name must not be empty")
        from .limits import limit as _limit
        _cap = int(_limit("tabs_per_session"))
        if _cap > 0:
            _live = sum(1 for t in self._rendered_tabs.values()
                        if t.session_name == session_name)
            _handle = self._sessions.get(session_name)
            if _handle is not None:
                _live += len(_handle._tabs)
            if _live >= _cap:
                raise BrowserError(
                    f"tab cap reached for session {session_name!r} "
                    f"({_cap}, NM_BROWSER_MAX_TABS_PER_SESSION; "
                    "0 = unlimited)")
        playwright = self._driver()  # fail fast before touching anything
        tab_id = ulid_now()
        tab_proxy = (proxy or "").strip() or self._session_proxies.get(session_name, "")
        tab = RenderedTab(
            tab_id=tab_id,
            session_name=session_name,
            storage_state_path=self._rendered_state_path(session_name),
            playwright=playwright,
            proxy=tab_proxy,
            stealth=_merge_stealth(self._stealth, stealth),
            shot_on_error=shot_on_error,
            retries=retries,
            cookie_estate=self.cookie_estate,
            extra_init_scripts=extra_init_scripts,
            extra_launch_args=extra_launch_args,
            geolocation=geolocation,
            estate_fail_closed=self._estate_fail_closed,
            estate_source=estate_source,
        )
        # Wire the tab into the service: shared pacing, the download
        # auto-capture sink, and the per-session active tab.
        tab.pacing = self._pacing
        tab._download_dir = self.data_dir / "downloads" / session_name
        tab._on_auto_download = (
            lambda record: self._record_auto_download(tab, record))
        self._rendered_tabs[tab_id] = tab
        self._active_rendered[session_name] = tab_id
        try:
            if (url or "").strip():
                tab.navigate(url)
        except BrowserError:
            tab.close()
            del self._rendered_tabs[tab_id]
            if self._active_rendered.get(session_name) == tab_id:
                del self._active_rendered[session_name]
            raise
        return tab

    def solved_session_store(self) -> Any:
        """A :class:`SolvedSessionStore` under this service's takeover
        dir. Solved sessions persist per-site under
        ``data_dir/takeover/solved_sessions/``."""
        from .solved_sessions import SolvedSessionStore
        return SolvedSessionStore(self.data_dir / "takeover",
                                  cookie_estate=self.cookie_estate)

    def takeover_manager(self, *, config: Any | None = None,
                         notifier: Any | None = None,
                         session_store: Any | None = None) -> Any:
        """A :class:`TakeoverManager` bound to this service's data dir.

        The manager's stream server, grants, handoff state and audit log
        all live under ``data_dir/takeover/``. ``config`` may be a
        :class:`TakeoverConfig` or a settings object with a
        ``takeover`` section; omitted = env-driven defaults.
        ``session_store`` (default: this service's solved-session
        store) is where cleared sessions' cookies + storage persist.
        """
        from .takeover import TakeoverConfig, TakeoverManager
        if config is None:
            cfg = TakeoverConfig.from_env()
        elif isinstance(config, TakeoverConfig):
            cfg = config
        else:
            cfg = TakeoverConfig.from_settings(config)
        if session_store is None:
            session_store = self.solved_session_store()
        return TakeoverManager(cfg, data_dir=self.data_dir / "takeover",
                               notifier=notifier,
                               session_store=session_store)

    def close_rendered_tab(self, tab_id: str) -> None:
        tab = self._rendered_tabs.get(tab_id)
        if tab is None:
            raise BrowserError(f"unknown rendered tab {tab_id!r}")
        tab.close()
        del self._rendered_tabs[tab_id]
        if self._active_rendered.get(tab.session_name) == tab_id:
            # fall back to another live tab of the same session, if any
            rest = [t.tab_id for t in self._rendered_tabs.values()
                    if t.session_name == tab.session_name]
            if rest:
                self._active_rendered[tab.session_name] = rest[-1]
            else:
                self._active_rendered.pop(tab.session_name, None)

    def relaunch_rendered_tab(self, tab_id: str, *,
                              proxy: str | None = None) -> RenderedTab:
        """Reopen a rendered tab through a new proxy (or the same
        one, re-resolving it) — the switch path for rendered
        tabs, whose proxy is bound at Chromium launch and
        cannot be changed live (there is no ``set_proxy`` on a
        running Chromium). The NEW tab opens first on the same
        session (same storage state, same URL, same stealth and
        init scripts, same estate source), and only then is the
        old tab closed — a failed relaunch leaves the old tab
        untouched. Returns the new tab. This is what
        :meth:`rotate_proxy` / :meth:`set_session_proxy` use
        for rendered tabs instead of silently skipping them."""
        old = self._rendered_tabs.get(tab_id)
        if old is None:
            raise BrowserError(f"unknown rendered tab {tab_id!r}")
        url = (getattr(old, "url", "") or "").strip()
        new = self.open_rendered_tab(
            old.session_name, url,
            proxy=(old._proxy if proxy is None else proxy),
            stealth=dict(getattr(old, "_stealth", {}) or {}),
            shot_on_error=bool(
                getattr(old, "shot_on_error", True)),
            retries=int(getattr(old, "retries", 2)),
            extra_init_scripts=list(
                getattr(old, "_extra_init_scripts", []) or []),
            estate_source=getattr(old, "_estate_source", None),
        )
        try:
            self.close_rendered_tab(tab_id)
        except Exception:  # noqa: BLE001 - old tab close best-effort
            _log.debug("relaunch: old tab %s close failed", tab_id,
                       exc_info=True)
        return new

    def switch_rendered_tab(self, session_name: str, tab_id: str) -> dict[str, Any]:
        """Make ``tab_id`` the active rendered tab of ``session_name``.

        Fail fast on unknown tabs; the tab must belong to the session.
        """
        session_name = (session_name or "").strip()
        tab = self._rendered_tabs.get(tab_id)
        if tab is None:
            raise BrowserError(f"unknown rendered tab {tab_id!r}")
        if tab.session_name != session_name:
            raise BrowserError(
                f"rendered tab {tab_id!r} belongs to session "
                f"{tab.session_name!r}, not {session_name!r}")
        self._active_rendered[session_name] = tab_id
        _notify_action(tab, f"switched to rendered tab {tab_id}")
        return {"ok": True, "session": session_name, "tab_id": tab_id,
                "url": tab.url, "title": tab.title}

    def active_rendered_tab(self, session_name: str) -> dict[str, Any] | None:
        """The active rendered tab of a session (None when it has none)."""
        tab_id = self._active_rendered.get((session_name or "").strip(), "")
        tab = self._rendered_tabs.get(tab_id) if tab_id else None
        if tab is None:
            return None
        return {"tab_id": tab.tab_id, "session": tab.session_name,
                "url": tab.url, "title": tab.title}

    def _record_auto_download(self, tab: RenderedTab,
                              record: dict[str, Any]) -> dict[str, Any]:
        """Register a context-captured download in the download registry.

        Called by the tab's download-event sink with the saved path, size,
        and suggested filename.
        """
        path = record.get("path", "")
        size = int(record.get("size") or 0)
        suggested = str(record.get("suggested_filename") or "")
        mime = (mimetypes.guess_type(path)[0] or "application/octet-stream")
        download_id = ulid_now()
        self._record_download({
            "id": download_id,
            "session": tab.session_name,
            "tab_id": "",
            "rendered_tab_id": tab.tab_id,
            "url": record.get("url") or tab.url,
            "filename": suggested,
            "trigger": record.get("trigger") or "auto",
            "path": "",
            "size": 0,
            "mime": "",
            "category": "",
            "status": "in_progress",
            "started_at": time.time(),
            "finished_at": 0.0,
            "error": "",
        })
        rec = self._finish_download(
            download_id, status="completed", path=path,
            size=size, mime=mime)
        rec["filename"] = suggested
        _emit("browser.download.completed", {
            "url": tab.url, "path": path, "size": size, "mime": mime,
            "filename": suggested, "trigger": "auto",
            "session": tab.session_name, "rendered_tab_id": tab.tab_id,
            "download_id": download_id, "mission_id": self._mission_id,
        })
        return rec

    def find_rendered_tab(self, tab_id: str) -> RenderedTab | None:
        return self._rendered_tabs.get(tab_id)

    def list_rendered_tabs(self) -> list[dict[str, str]]:
        return [
            {"tab_id": t.tab_id, "session_name": t.session_name,
             "url": t.url, "title": t.title}
            for t in self._rendered_tabs.values()
        ]

    def list_sessions(self) -> list[str]:
        return list(self._sessions)

    def get_session(self, name: str) -> SessionHandle:
        handle = self._sessions.get(name)
        if handle is None:
            raise BrowserError(f"unknown session {name!r}")
        return handle

    def find_tab(self, tab_id: str) -> Tab | None:
        for handle in self._sessions.values():
            tab = handle._tabs.get(tab_id)
            if tab is not None:
                return tab
        return None

    # -- store / mission wiring --------------------------------------------------
    def attach_store(self, store: Any) -> None:
        self._artifact_store = store

    def set_mission(self, mission_id: str) -> None:
        self._mission_id = mission_id or ""

    # -- downloads ---------------------------------------------------------------
    def _load_downloads(self) -> None:
        """Load the download registry. A corrupt registry file resets with
        a warning — it must never kill the service."""
        path = self.data_dir / _DOWNLOADS_FILE
        if not path.is_file():
            return
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            records = payload.get("downloads") or {}
            self._downloads = {
                str(did): dict(rec) for did, rec in records.items()
                if isinstance(rec, dict)}
        except (OSError, ValueError) as exc:
            _log.warning("download registry %s unreadable (%s) — starting empty",
                         path, exc)
            self._downloads = {}

    def _save_downloads(self) -> None:
        path = self.data_dir / _DOWNLOADS_FILE
        tmp = path.with_suffix(".json.tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"version": _SAVE_VERSION, "downloads": self._downloads},
                      fh, indent=2)
        os.replace(tmp, path)

    def _record_download(self, record: dict[str, Any]) -> dict[str, Any]:
        self._downloads[record["id"]] = record
        from .limits import limit as _limit
        _cap = int(_limit("downloads_kept"))
        while _cap > 0 and len(self._downloads) > _cap:
            self._downloads.pop(next(iter(self._downloads)))
        try:
            self._save_downloads()
        except OSError as exc:  # noqa: BLE001 - registry is bookkeeping
            _log.warning("could not persist download registry: %s", exc)
        return record

    def _finish_download(self, download_id: str, *,
                         status: str, path: str = "", size: int = 0,
                         mime: str = "", error: str = "") -> dict[str, Any]:
        rec = self._downloads.get(download_id)
        if rec is None:  # pragma: no cover - defensive
            raise BrowserError(f"unknown download {download_id!r}")
        rec.update({
            "status": status,
            "path": path or rec.get("path", ""),
            "size": size,
            "mime": mime or rec.get("mime", ""),
            "category": _mime_category(mime or rec.get("mime", "")),
            "finished_at": time.time(),
            "error": error,
        })
        return self._record_download(rec)

    def download(
        self,
        tab_or_url: Tab | str,
        url: str = "",
        *,
        filename: str = "",
        organize: bool = False,
    ) -> DownloadResult:
        """Download ``url`` reusing the owning tab's cookies.

        ``tab_or_url`` is a :class:`Tab`, a tab id string (resolved across
        sessions), or — when no tab is involved — the URL itself, in which
        case ``url`` may be omitted. With ``organize=True`` the file lands
        in a MIME-category subfolder (images/, videos/, audio/,
        documents/, other/) under the session's download dir; the default
        keeps the flat ``downloads/<session>/`` layout.

        Every download is registered in the download registry (see
        :meth:`list_downloads` / :meth:`wait_for_download`).
        """
        tab: Tab | None = None
        if isinstance(tab_or_url, Tab):
            tab = tab_or_url
        elif isinstance(tab_or_url, str):
            tab = self.find_tab(tab_or_url)
            if tab is None:
                if (url or "").strip():
                    raise BrowserError(
                        f"unknown tab {tab_or_url!r} and a url was also given — ambiguous")
                url = tab_or_url
        else:
            raise BrowserError(
                f"download needs a Tab, tab id, or URL — got {type(tab_or_url).__name__}")

        url = (url or "").strip()
        if not url:
            raise BrowserError("download needs a url")
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in {"http", "https"}:
            raise BrowserError(f"download: unsupported URL scheme {parsed.scheme!r}")

        session_name = tab.session_name if tab is not None else "default"
        dest_dir = self.data_dir / "downloads" / session_name
        dest_dir.mkdir(parents=True, exist_ok=True)
        name = (filename or "").strip() or _filename_from_url(url)
        path = dest_dir / name

        download_id = ulid_now()
        self._record_download({
            "id": download_id,
            "session": session_name,
            "tab_id": tab.tab_id if tab is not None else "",
            "rendered_tab_id": "",
            "url": url,
            "path": "",
            "size": 0,
            "mime": "",
            "category": "",
            "status": "in_progress",
            "started_at": time.time(),
            "finished_at": 0.0,
            "error": "",
        })

        request = urllib.request.Request(
            url, headers={"User-Agent": "NoMoralsBrowser/0.1 (download)"})
        if tab is not None:
            jar: http.cookiejar.CookieJar = tab.session.cookie_jar
            jar.add_cookie_header(request)
        try:
            with urllib.request.build_opener().open(request, timeout=60) as response:
                status = getattr(response, "status", 200)
                if status >= 400:
                    raise errors.classify_http_status(
                        int(status), url=url,
                        headers=dict(getattr(response, "headers", {}) or {}))
                mime = (response.headers.get("Content-Type", "") or "").split(";")[0].strip()
                data = response.read()
        except BrowserError as exc:
            self._finish_download(download_id, status="failed", error=str(exc))
            raise
        except urllib.error.HTTPError as exc:
            typed = errors.classify_http_status(int(exc.code), url=url)
            self._finish_download(
                download_id, status="failed", error=str(typed))
            raise typed from exc
        except urllib.error.URLError as exc:
            typed = errors.classify_exception(exc, url=url)
            self._finish_download(
                download_id, status="failed", error=str(typed))
            raise typed from exc

        if organize:
            category_dir = dest_dir / _mime_category(mime)
            category_dir.mkdir(parents=True, exist_ok=True)
            path = category_dir / name
        with open(path, "wb") as fh:
            fh.write(data)

        artifact_uri: str | None = None
        if self._artifact_store is not None:
            art = self._artifact_store.put(
                data,
                type="download",
                mime=mime,
                creator="browser-service",
                mission_id=self._mission_id,
                provenance=Provenance(source_type="browser", source_id=url),
            )
            artifact_uri = art.uri
        rec = self._finish_download(
            download_id, status="completed", path=str(path),
            size=len(data), mime=mime)
        rec["artifact_uri"] = artifact_uri
        self._record_download(rec)
        _emit("browser.download.completed", {
            "url": url,
            "path": str(path),
            "size": len(data),
            "mime": mime,
            "artifact_uri": artifact_uri,
            "session": session_name,
            "tab_id": tab.tab_id if tab is not None else "",
            "download_id": download_id,
            "mission_id": self._mission_id,
        })
        return DownloadResult(path=str(path), size=len(data), mime=mime,
                              artifact_uri=artifact_uri)

    def list_downloads(self, session_name: str = "",
                       category: str = "", limit: int = 100) -> list[dict[str, Any]]:
        """The download registry, newest first. Filter by session and/or
        MIME category (images|videos|audio|documents|other)."""
        session_name = (session_name or "").strip()
        category = (category or "").strip().lower()
        recs = sorted(self._downloads.values(),
                      key=lambda r: r.get("started_at", 0.0), reverse=True)
        out = []
        for rec in recs:
            if session_name and rec.get("session") != session_name:
                continue
            if category and rec.get("category") != category:
                continue
            out.append(dict(rec))
            if len(out) >= max(1, limit):
                break
        return out

    def wait_for_download(self, download_id: str,
                          timeout: float = 60.0) -> dict[str, Any]:
        """Wait for a download to finish. Completed/failed records return
        immediately; an in-progress record is polled until its file stops
        growing (2s stable) or the timeout hits — then the record is
        finalized from disk. Fail fast on unknown ids."""
        rec = self._downloads.get(download_id)
        if rec is None:
            raise BrowserError(f"unknown download {download_id!r}")
        if rec.get("status") in {"completed", "failed"}:
            return dict(rec)
        deadline = time.monotonic() + max(1.0, float(timeout))
        last_size = -1
        stable_since = time.monotonic()
        while time.monotonic() < deadline:
            rec = self._downloads.get(download_id) or rec
            if rec.get("status") in {"completed", "failed"}:
                return dict(rec)
            try:
                size = os.path.getsize(rec.get("path") or "")
            except OSError:
                size = -1
            now = time.monotonic()
            if size >= 0 and size == last_size:
                if now - stable_since >= 2.0:
                    break  # file stopped growing — treat as done
            else:
                last_size = size
                stable_since = now
            time.sleep(0.5)
        rec = self._downloads.get(download_id) or rec
        if rec.get("status") == "in_progress":
            size = -1
            try:
                size = os.path.getsize(rec.get("path") or "")
            except OSError:
                size = -1  # file vanished mid-download; mark failed below
            if size and size > 0:
                rec = self._finish_download(
                    download_id, status="completed", size=size)
            else:
                rec = self._finish_download(
                    download_id, status="failed",
                    error="download did not complete within the wait")
        return dict(rec)

    def rendered_tab_download(self, tab_id: str, target: str) -> dict[str, Any]:
        """Click ``target`` in a rendered tab and capture the download it
        triggers (for JS-driven downloads plain HTTP can't see). The
        download is registered like any other."""
        tab = self._rendered_tabs.get(tab_id)
        if tab is None:
            raise BrowserError(f"unknown rendered tab {tab_id!r}")
        dest_dir = self.data_dir / "downloads" / tab.session_name
        download_id = ulid_now()
        self._record_download({
            "id": download_id,
            "session": tab.session_name,
            "tab_id": "",
            "rendered_tab_id": tab_id,
            "url": tab.url,
            "filename": "",
            "trigger": "explicit",
            "path": "",
            "size": 0,
            "mime": "",
            "category": "",
            "status": "in_progress",
            "started_at": time.time(),
            "finished_at": 0.0,
            "error": "",
        })
        try:
            result = tab.trigger_download(target, dest_dir)
        except BrowserError as exc:
            self._finish_download(download_id, status="failed", error=str(exc))
            raise
        path = result["path"]
        mime = (mimetypes.guess_type(path)[0] or "application/octet-stream")
        rec = self._finish_download(
            download_id, status="completed", path=path,
            size=os.path.getsize(path), mime=mime)
        rec["filename"] = result.get("suggested_filename", "")
        _emit("browser.download.completed", {
            "url": tab.url, "path": path, "size": rec["size"], "mime": mime,
            "filename": rec["filename"], "trigger": "explicit",
            "session": tab.session_name, "rendered_tab_id": tab_id,
            "download_id": download_id, "mission_id": self._mission_id,
        })
        return rec

    def screenshot_rendered(self, tab_id: str, *,
                            full_page: bool = False) -> ScreenshotResult:
        """Screenshot a rendered tab's LIVE page — logged-in state and JS
        mutations included (unlike :meth:`screenshot`, which reloads the
        URL in a fresh context)."""
        tab = self._rendered_tabs.get(tab_id)
        if tab is None:
            raise BrowserError(f"unknown rendered tab {tab_id!r}")
        shot = tab.screenshot(full_page=full_page)
        path = Path(shot["path"])
        artifact_uri: str | None = None
        if self._artifact_store is not None:
            art = self._artifact_store.put(
                path.read_bytes(),
                type="screenshot",
                mime="image/png",
                creator="browser-service",
                mission_id=self._mission_id,
                provenance=Provenance(source_type="browser", source_id=tab.url),
            )
            artifact_uri = art.uri
        return ScreenshotResult(path=str(path), artifact_uri=artifact_uri)

    def pdf_rendered(self, tab_id: str,
                     path: str | os.PathLike[str] | None = None
                     ) -> dict[str, Any]:
        """Save a rendered tab's LIVE page as a PDF — receipts, articles,
        invoices. Logged-in state and JS mutations included."""
        tab = self._rendered_tabs.get(tab_id)
        if tab is None:
            raise BrowserError(f"unknown rendered tab {tab_id!r}")
        result = tab.pdf(path=path)
        artifact_uri: str | None = None
        if self._artifact_store is not None:
            pdf_path = Path(result["path"])
            art = self._artifact_store.put(
                pdf_path.read_bytes(),
                type="document",
                mime="application/pdf",
                creator="browser-service",
                mission_id=self._mission_id,
                provenance=Provenance(source_type="browser",
                                      source_id=tab.url),
            )
            artifact_uri = art.uri
        result["artifact_uri"] = artifact_uri
        return result

    def stats(self) -> dict[str, Any]:
        """Honest service snapshot: sessions, tabs, downloads, pacing —
        the daemon's ``stats`` op and CLI status surface."""
        sessions = self.list_sessions()
        plain_tabs = sum(len(self.get_session(n)._tabs) for n in sessions)
        return {
            "sessions": sessions,
            "plain_tabs": plain_tabs,
            "rendered_tabs": len(self._rendered_tabs),
            "rendered_tab_ids": sorted(self._rendered_tabs),
            "downloads": len(self._downloads),
            "pacing": self._pacing.describe(),
            "proxy_pool_attached": self.proxy_pool_attached(),
            "data_dir": str(self.data_dir),
        }

    # -- screenshots -------------------------------------------------------------
    def screenshot(self, tab: Tab | str, *, full_page: bool = False) -> ScreenshotResult:
        """Real PNG screenshot of the tab's current URL via headless Chromium.

        Fail fast: if playwright is not installed this raises BrowserError —
        it never returns a fake or empty image.
        """
        if isinstance(tab, str):
            resolved = self.find_tab(tab)
            if resolved is None:
                raise BrowserError(f"unknown tab {tab!r}")
            tab = resolved
        if not tab.url:
            raise BrowserError("screenshot needs a tab with a loaded URL")
        from .provision import ensure_playwright, run_browser_work

        if not ensure_playwright():
            raise BrowserError(
                "screenshots require the 'playwright' package and "
                "Devon could not provision it herself: "
                "pip install playwright && playwright install chromium")

        dest_dir = self.data_dir / "screenshots" / tab.session_name
        dest_dir.mkdir(parents=True, exist_ok=True)
        path = dest_dir / f"shot-{int(time.time() * 1000)}.png"
        url = tab.url

        def _shoot() -> None:
            # Supervised launch worker: never the caller's asyncio
            # loop thread, one launch at a time, fail-closed inside
            # the dead-engine cooldown (browser/provision.py).
            from playwright.sync_api import sync_playwright
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                try:
                    page = browser.new_page()
                    page.goto(url, timeout=30_000, wait_until="load")
                    page.screenshot(path=str(path), full_page=full_page)
                finally:
                    browser.close()

        try:
            run_browser_work(_shoot, label="screenshot")
        except BrowserError:
            raise
        except Exception as exc:
            raise BrowserError(f"screenshot of {tab.url} failed: {exc}") from exc

        if not path.is_file() or path.stat().st_size == 0:
            raise BrowserError(f"screenshot of {tab.url} produced no image")

        artifact_uri: str | None = None
        if self._artifact_store is not None:
            art = self._artifact_store.put(
                path.read_bytes(),
                type="screenshot",
                mime="image/png",
                creator="browser-service",
                mission_id=self._mission_id,
                provenance=Provenance(source_type="browser", source_id=tab.url),
            )
            artifact_uri = art.uri
        return ScreenshotResult(path=str(path), artifact_uri=artifact_uri)

    # -- cookies: inspect / export / import --------------------------------------
    def _session_jar(self, session_name: str) -> http.cookiejar.CookieJar:
        """All tabs' cookies of a session merged into one jar (deduped by
        name/domain/path)."""
        handle = self.get_session(session_name)  # fail fast: unknown session
        jar = http.cookiejar.CookieJar()
        seen: set[tuple[str, str, str]] = set()
        for tab in handle._tabs.values():
            for cookie in tab.session.cookie_jar:
                key = (cookie.name, cookie.domain, cookie.path)
                if key in seen:
                    continue
                seen.add(key)
                jar.set_cookie(cookie)
        return jar

    def export_cookies(self, session_name: str,
                       path: str | os.PathLike[str],
                       format: str = "netscape") -> dict[str, Any]:
        """Export a session's cookies to ``path``.

        ``format="netscape"`` writes the classic Mozilla cookies.txt that
        curl, wget, and yt-dlp read; ``format="json"`` writes a plain list
        of cookie dicts. An empty jar still writes a valid (empty) file —
        0 cookies is an honest result, not an error.
        """
        fmt = (format or "").strip().lower()
        if fmt not in {"netscape", "json"}:
            raise BrowserError(
                f"unknown cookie format {format!r}: netscape|json")
        jar = self._session_jar(session_name)
        out = Path(path).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        count = len(jar)
        try:
            if fmt == "netscape":
                mcj = http.cookiejar.MozillaCookieJar()
                for cookie in jar:
                    mcj.set_cookie(cookie)
                mcj.save(str(out), ignore_discard=True, ignore_expires=True)
            else:
                payload = [{
                    "name": c.name, "value": c.value, "domain": c.domain,
                    "path": c.path, "secure": bool(c.secure),
                    "expires": c.expires,
                    "http_only": bool(c.has_nonstandard_attr("HttpOnly")),
                } for c in jar]
                tmp = out.with_suffix(out.suffix + ".tmp")
                with open(tmp, "w", encoding="utf-8") as fh:
                    json.dump(payload, fh, indent=2)
                os.replace(tmp, out)
        except OSError as exc:
            raise BrowserError(f"cookie export to {out} failed: {exc}") from exc
        _emit("browser.cookies.exported", {
            "session": session_name, "path": str(out), "format": fmt,
            "cookies": count})
        return {"path": str(out), "format": fmt, "cookies": count,
                "session": session_name}

    def import_cookies(self, session_name: str,
                       path: str | os.PathLike[str],
                       format: str = "netscape") -> dict[str, Any]:
        """Import cookies into every tab of a session (netscape or json, as
        written by :meth:`export_cookies`). The tabs' cookie persistence
        is flushed so the import survives restarts."""
        fmt = (format or "").strip().lower()
        if fmt not in {"netscape", "json"}:
            raise BrowserError(
                f"unknown cookie format {format!r}: netscape|json")
        handle = self.get_session(session_name)  # fail fast: unknown session
        src = Path(path).expanduser()
        if not src.is_file():
            raise BrowserError(f"cookie file not found: {src}")
        try:
            if fmt == "netscape":
                mcj = http.cookiejar.MozillaCookieJar(str(src))
                mcj.load(ignore_discard=True, ignore_expires=True)
                cookies = list(mcj)
            else:
                payload = json.loads(src.read_text(encoding="utf-8"))
                if not isinstance(payload, list):
                    raise BrowserError(
                        f"cookie file {src} is not a JSON list")
                cookies = [_cookie_from_dict(entry) for entry in payload]
        except BrowserError:
            raise
        except (OSError, ValueError,
                http.cookiejar.LoadError) as exc:
            raise BrowserError(f"cannot read cookies from {src}: {exc}") from exc
        if not handle._tabs:
            raise BrowserError(
                f"session {session_name!r} has no tabs — open a tab first")
        for tab in handle._tabs.values():
            for cookie in cookies:
                tab.session.cookie_jar.set_cookie(cookie)
            tab.session._save_cookies()
        # The file is owner-handed, so the estate records it
        # as imported (sticky) — a later harvest refresh must
        # not un-import it, and /cookies clear [all] must
        # still find it.  The tab saves above land as
        # service-source; this upsert stamps the import.
        estate = self.cookie_estate
        if estate is not None and cookies:
            try:
                from ..storage.cookie_estate import SOURCE_IMPORTED

                estate.upsert(
                    [r for r in (record_from_cookie(c) for c in cookies)
                     if r is not None],
                    source=SOURCE_IMPORTED)
            except Exception as exc:  # noqa: BLE001 - the tab
                # saves already landed; the stamp is bookkeeping
                _log.debug("cookie import estate stamp failed: %s", exc)
        _emit("browser.cookies.imported", {
            "session": session_name, "path": str(src), "format": fmt,
            "cookies": len(cookies)})
        return {"session": session_name, "imported": len(cookies),
                "tabs": len(handle._tabs), "format": fmt}

    # -- persistence ---------------------------------------------------------------
    def save(self) -> str:
        """Atomically persist all open sessions to ``sessions.json``."""
        payload = {
            "version": _SAVE_VERSION,
            "saved_at": time.time(),
            "sessions": {
                name: handle.to_dict()
                for name, handle in self._sessions.items()
            },
        }
        path = self.data_dir / _SESSIONS_FILE
        tmp = path.with_suffix(".json.tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2)
        os.replace(tmp, path)
        return str(path)

    def restore(self) -> int:
        """Reload ``sessions.json``: re-create sessions/tabs and re-navigate
        each tab's last URL.

        A tab whose re-navigation fails keeps the tab (and its saved
        history) with the error recorded in ``tab.error`` — one broken page
        never kills the restore.
        """
        path = self.data_dir / _SESSIONS_FILE
        if not path.is_file():
            return 0
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise BrowserError(f"cannot read {path}: {exc}") from exc
        sessions = payload.get("sessions") or {}
        restored = 0
        for name, sdata in sessions.items():
            if name in self._sessions:
                continue  # already open — never clobber live state
            handle = SessionHandle(name, self)
            self._sessions[name] = handle
            for tdata in sdata.get("tabs", []):
                tab_id = str(tdata.get("tab_id") or ulid_now())
                tab = self._make_tab(handle, tab_id)
                handle._tabs[tab_id] = tab
                raw_history = tdata.get("history") or []
                tab.history = _HistoryList(
                    {"url": str(h.get("url", "")),
                     "title": str(h.get("title", "")),
                     "ts": float(h.get("ts", 0.0))}
                    for h in raw_history if h.get("url")
                )
                last_url = tab.history[-1]["url"] if tab.history else (tdata.get("url") or "")
                if last_url:
                    try:
                        tab._load_page(last_url)
                    except BrowserError as exc:
                        tab.error = str(exc)
                        tab.url = last_url
                        _log.warning("restore: tab %s of %r failed to re-navigate: %s",
                                     tab_id, name, exc)
            if sdata.get("active_tab_id") in handle._tabs:
                handle._active_tab_id = sdata["active_tab_id"]
            elif handle._tabs:
                handle._active_tab_id = next(iter(handle._tabs))
            restored += 1
        return restored


# ── shopping: cart + checkout flows (audit gap R2-36) ─────────────────────
"""Browser-driven shopping flows.

The flows drive a duck-typed tab — any object with the ``RenderedTab`` /
``Tab`` verbs ``navigate`` / ``click`` / ``text`` / ``links`` (and
``select`` where the page has one). They never guess success: every
step is verified by reading the page back (added-to-cart markers,
payment-step markers, order-confirmation markers). A missing control
or a missing marker is a :class:`BrowserError` with the reason, never
a fake ``True``.

Checkout stops at the payment step: the flow returns
``status="awaiting_payment"`` and never fills payment fields or
submits anything. Placing the order is a separate, explicitly
approved step (:func:`shop_place_order`).
"""

#: Host suffixes that identify each named retailer. Anything else is
#: the generic flow (common "Add to Cart" controls, verified the same way).
_RETAILER_HOSTS: dict[str, tuple[str, ...]] = {
    "amazon": ("amazon.com", "amazon.co.uk", "amazon.ca", "amazon.de"),
    "ebay": ("ebay.com", "ebay.co.uk"),
    "walmart": ("walmart.com",),
    "bestbuy": ("bestbuy.com",),
}

#: Per-retailer flow spec. ``add_targets`` / ``checkout_targets`` /
#: ``place_order_targets`` are tried in order; the first click that
#: lands wins. ``*_markers`` are page-text fragments that must appear
#: after the step, or the step is a failure.
_SHOPPING_FLOWS: dict[str, dict[str, Any]] = {
    "amazon": {
        "cart_url": "https://www.amazon.com/gp/cart/view.html",
        "add_targets": ("#add-to-cart-button", "#addToCartButton",
                        "Add to Cart"),
        "added_markers": ("Added to Cart", "added to cart"),
        "checkout_targets": ("Proceed to checkout",
                             "#sc-buy-box-ptc-button"),
        "payment_markers": ("Select a payment method",
                            "Add a payment method", "Payment method"),
        "place_order_targets": ("Place your order", "#placeOrder"),
        "order_markers": ("Thank you for your order", "Order placed",
                          "Order confirmation"),
    },
    "ebay": {
        "cart_url": "https://cart.ebay.com/",
        "add_targets": ("Add to cart", "Add to Cart"),
        "added_markers": ("Added to your cart", "added to cart"),
        "checkout_targets": ("Go to checkout", "Proceed to checkout"),
        "payment_markers": ("Pay with", "Add a payment method",
                            "payment method"),
        "place_order_targets": ("Confirm and pay", "Place order"),
        "order_markers": ("Thank you for your order", "Order placed",
                          "Order confirmation"),
    },
    "walmart": {
        "cart_url": "https://www.walmart.com/cart",
        "add_targets": ("Add to cart", "Add to Cart"),
        "added_markers": ("Added to cart", "added to cart"),
        "checkout_targets": ("Proceed to checkout", "Check out"),
        "payment_markers": ("Add a payment method", "Payment method",
                            "Payment"),
        "place_order_targets": ("Place order", "Place your order"),
        "order_markers": ("Thank you for your order", "Order placed",
                          "Order confirmation"),
    },
    "bestbuy": {
        "cart_url": "https://www.bestbuy.com/cart",
        "add_targets": ("Add to Cart", "add-to-cart-button"),
        "added_markers": ("Added to Cart", "added to your cart"),
        "checkout_targets": ("Proceed to Checkout", "Checkout"),
        "payment_markers": ("Payment Information", "Add a payment method",
                            "Payment method"),
        "place_order_targets": ("Place Your Order", "Place order"),
        "order_markers": ("Thank you for your order", "Order placed",
                          "Order confirmation"),
    },
    "generic": {
        "cart_url": "",
        "add_targets": ("Add to Cart", "Add to cart", "add to cart"),
        "added_markers": ("added to cart", "Added to Cart",
                          "in your cart"),
        "checkout_targets": ("Proceed to checkout", "Checkout",
                             "Go to checkout"),
        "payment_markers": ("payment method", "Payment method",
                            "Payment", "Billing"),
        "place_order_targets": ("Place order", "Place your order",
                                "Confirm and pay"),
        "order_markers": ("Thank you", "Order confirmation",
                          "Order placed", "Order #"),
    },
}

#: Retailers the flows know by name. Anything else is refused, naming it.
_KNOWN_RETAILERS = frozenset(_SHOPPING_FLOWS)


def detect_retailer(url: str) -> str:
    """Retailer for a product URL, by host; unknown hosts are generic."""
    host = urllib.parse.urlparse(url or "").netloc.lower()
    host = host.split(":", 1)[0]
    for retailer, suffixes in _RETAILER_HOSTS.items():
        if any(host == s or host.endswith("." + s) for s in suffixes):
            return retailer
    return "generic"


def _shopping_spec(retailer: str) -> dict[str, Any]:
    name = (retailer or "").strip().lower()
    if name not in _KNOWN_RETAILERS:
        raise BrowserError(
            f"checkout not supported for retailer {retailer!r}: "
            f"known retailers are {', '.join(sorted(_KNOWN_RETAILERS))}")
    return _SHOPPING_FLOWS[name]


def _tab_text(tab: Any) -> str:
    page = tab.text() or {}
    return str(page.get("text", "") or "")


def _tab_url(tab: Any) -> str:
    return str(getattr(tab, "url", "") or "")


def _first_marker(text: str, markers: tuple[str, ...]) -> str:
    lowered = text.lower()
    for marker in markers:
        if marker.lower() in lowered:
            return marker
    return ""


def _click_first(tab: Any, targets: tuple[str, ...], what: str,
                 retailer: str) -> str:
    """Click the first target that lands; all-miss is a loud failure."""
    last_error: Exception | None = None
    for target in targets:
        try:
            tab.click(target)
            return target
        except Exception as exc:  # noqa: BLE001 - try the next target
            last_error = exc
    raise BrowserError(
        f"{retailer} {what} failed: no {what} control found on the page"
        + (f" (last error: {last_error})" if last_error else ""))


def open_shopping_tab(service: Any, url: str = "",
                      *, session_name: str = "shopping") -> Any:
    """Open a tab for shopping: rendered (Playwright) first, plain-HTTP
    tab when the rendered one cannot start. Mirrors the
    ``cmdline/commands/account.py`` ``_open_tab`` pattern."""
    try:
        return service.open_rendered_tab(session_name, url)
    except Exception:  # noqa: BLE001 - rendered needs playwright+chromium
        handle = service.open_session(session_name)
        return handle.open_tab(url)


def shop_add_to_cart(tab: Any, retailer: str, quantity: int = 1) -> dict[str, Any]:
    """Add the current product page's item to the cart, verified.

    The tab must already be on the product page. Tries the retailer's
    add controls in order, sets the quantity first when the page has
    a quantity select (best-effort — a missing select never fails the
    add), then reads the page back: without an added-to-cart marker
    the add is a failure, never a success.
    """
    spec = _shopping_spec(retailer)
    if quantity and int(quantity) > 1:
        try:
            tab.select("quantity", str(int(quantity)))
        except Exception:  # noqa: BLE001 - quantity select is optional
            _log.debug("shopping quantity select missing", exc_info=True)
    clicked = _click_first(tab, spec["add_targets"], "add to cart", retailer)
    text = _tab_text(tab)
    marker = _first_marker(text, spec["added_markers"])
    if not marker:
        raise BrowserError(
            f"{retailer} add to cart failed: clicked the add control but "
            "the page shows no added-to-cart confirmation — the page "
            "may have changed")
    return {"ok": True, "retailer": retailer, "url": _tab_url(tab),
            "clicked": clicked, "quantity": int(quantity or 1),
            "confirmation": marker,
            "evidence": text[:300]}


def shop_checkout_to_payment(tab: Any, retailer: str) -> dict[str, Any]:
    """Drive the cart to the payment step and STOP there.

    Cart URL -> proceed to checkout -> verify a payment-step marker in
    the page text. Returns ``status="awaiting_payment"``. Never fills
    payment fields, never submits anything, never places an order.
    A sign-in wall or a changed page has no payment marker, so it is a
    loud failure, not a silent pass.
    """
    spec = _shopping_spec(retailer)
    if spec["cart_url"]:
        tab.navigate(spec["cart_url"])
    _click_first(tab, spec["checkout_targets"], "checkout", retailer)
    text = _tab_text(tab)
    marker = _first_marker(text, spec["payment_markers"])
    if not marker:
        raise BrowserError(
            f"{retailer} checkout failed: reached the checkout page but "
            "no payment step is visible — the page may have changed or "
            "a sign-in is required")
    return {"ok": True, "status": "awaiting_payment", "retailer": retailer,
            "url": _tab_url(tab), "payment_marker": marker,
            "summary": text[:500]}


def shop_place_order(tab: Any, retailer: str) -> dict[str, Any]:
    """Place the order from the payment step. ONLY call this after an
    explicit owner approval — the caller proves it, this function does
    not. Clicks the place-order control and verifies the confirmation
    page; without an order marker the order is a failure, never a
    success."""
    spec = _shopping_spec(retailer)
    _click_first(tab, spec["place_order_targets"], "place order", retailer)
    text = _tab_text(tab)
    marker = _first_marker(text, spec["order_markers"])
    if not marker:
        raise BrowserError(
            f"{retailer} place order failed: clicked the place-order "
            "control but the page shows no order confirmation")
    ref = ""
    match = re.search(r"Order\s*#?\s*([A-Z0-9][A-Z0-9\-]{5,})",
                      text, re.IGNORECASE)
    if match:
        ref = match.group(0).strip()
    return {"ok": True, "status": "placed", "retailer": retailer,
            "url": _tab_url(tab), "order_ref": ref,
            "confirmation": marker, "evidence": text[:300]}


def _filename_from_url(url: str) -> str:
    base = urllib.parse.unquote(
        urllib.parse.urlparse(url).path.rsplit("/", 1)[-1]).strip()
    safe = "".join(c if (c.isalnum() or c in "._-") else "_" for c in base).strip("._")
    return safe or "download.bin"


#: Cookie constructor fields (the same set tools/browser persists).
_COOKIE_FIELDS = {
    "version", "name", "value", "port", "port_specified",
    "domain", "domain_specified", "domain_initial_dot",
    "path", "path_specified", "secure", "expires", "discard",
    "comment", "comment_url", "rest", "rfc2109",
}

_COOKIE_DEFAULTS: dict[str, Any] = {
    "version": 0,
    "port": None,
    "port_specified": False,
    "domain_specified": False,
    "domain_initial_dot": False,
    "path": "/",
    "path_specified": True,
    "secure": False,
    "expires": None,
    "discard": True,
    "comment": None,
    "comment_url": None,
    "rest": {},
    "rfc2109": False,
}


def _cookie_from_dict(entry: dict[str, Any]) -> http.cookiejar.Cookie:
    """Build a Cookie from an exported dict. Fail fast on malformed entries
    — a half-formed cookie is never silently skipped into the jar."""
    if not isinstance(entry, dict):
        raise BrowserError(f"bad cookie entry: {entry!r}"[:160])
    cookie = http.cookiejar.Cookie.__new__(http.cookiejar.Cookie)
    for key, value in entry.items():
        if key in _COOKIE_FIELDS:
            setattr(cookie, key, value)
    for key, value in _COOKIE_DEFAULTS.items():
        if not hasattr(cookie, key):
            setattr(cookie, key, value)
    if not getattr(cookie, "name", "") or not getattr(cookie, "domain", ""):
        raise BrowserError(
            f"cookie entry missing name/domain: {entry!r}"[:160])
    # Cookie.__init__ normally derives _rest from rest; replicate it so
    # has_nonstandard_attr() works on imported cookies.
    cookie._rest = dict(getattr(cookie, "rest", None) or {})
    if getattr(cookie, "http_only", False):
        cookie._rest.setdefault("HttpOnly", "")
    return cookie
