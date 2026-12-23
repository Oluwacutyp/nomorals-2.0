"""Browser tool: a stateful web session built on the standard library.

A :class:`BrowserSession` keeps its own cookie jar and current page, so the
agent can do what a human browser does without one — open a page, read it,
follow links, fill and submit forms — with a persistent identity across
steps. Parsing uses ``html.parser`` (stdlib) into a small DOM; no
BeautifulSoup, no Chromium.

If ``playwright`` is installed, sessions transparently use headless
Chromium instead (for JS-heavy sites). Without it, sessions stay on
the standard library — zero extra dependencies.

One tool: ``browser(action, ...)`` behind ``NET_BROWSER``.
"""

from __future__ import annotations

import html
import http.cookiejar
import json
import mimetypes
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from html.parser import HTMLParser
from typing import Any

from ..core.errors import ToolError, classify
from ..core.limits import register_cap
from ..core.logging_setup import get_logger
from ..core.policy import Capability
from ..core.trust import domain_tier

__all__ = ["BrowserSession", "RenderedBrowserSession", "Node", "register",
           "browser_lane_width", "browser_lane_stats",
           "get_session", "get_rendered_session", "drop_session",
           "dom_headings", "dom_tables", "dom_forms", "dom_meta", "dom_nav",
           "parse_html"]

_log = get_logger(__name__)

_VOID = frozenset({
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "source", "track", "wbr",
})
_SKIP = frozenset({"script", "style", "noscript", "template", "svg", "iframe"})
_BLOCK = frozenset({
    "p", "div", "section", "article", "header", "footer", "main", "aside",
    "ul", "ol", "li", "table", "tr", "h1", "h2", "h3", "h4", "h5", "h6",
    "blockquote", "pre", "form", "fieldset", "nav", "figure", "details",
})
#: Most bytes read from one response body (5 MB per page is plenty;
#: bigger is a PDF or a bug). Registered cap (slice 27); 0 = unlimited
#: (read the whole body — ``response.read(0)`` would return ``b""``).
_MAX_BODY = register_cap(
    "NM_TOOLS_BROWSER_MAX_BODY_BYTES",
    5_000_000,
    area="tools",
    what="most bytes read from one fetched page body (0 = unlimited)",
    protective=True,
)


# ── tiny DOM ─────────────────────────────────────────────────────────────────


class Node:
    """One node of the parsed page. Text nodes have ``tag == ""`` and carry
    their string in ``text``; element nodes have ``tag`` and ``attrs``."""

    __slots__ = ("tag", "text", "attrs", "children", "parent")

    def __init__(self, tag: str = "", attrs: dict[str, str] | None = None,
                 text: str = "", parent: "Node | None" = None) -> None:
        self.tag = tag
        self.text = text          # non-empty only on text nodes
        self.attrs = attrs or {}
        self.children: list[Node] = []
        self.parent = parent

    @property
    def is_text(self) -> bool:
        return self.tag == ""

    # -- structure ----------------------------------------------------------
    def append(self, child: "Node") -> None:
        child.parent = self
        self.children.append(child)

    def walk(self):
        """Depth-first over all nodes (including text)."""
        for child in self.children:
            yield child
            if not child.is_text:
                yield from child.walk()

    def find_all(self, tag: "str | tuple[str, ...]" = "", **attr: str) -> list["Node"]:
        """Elements matching ``tag`` (empty = any; a tuple = any of them)
        and all ``attr`` key=value."""
        tags = tag if isinstance(tag, (tuple, list, set, frozenset)) else (tag,)
        out: list[Node] = []
        for node in self.walk():
            if node.is_text:
                continue
            if tags and node.tag not in tags:
                continue
            if attr and not all(node.attrs.get(k) == v for k, v in attr.items()):
                continue
            out.append(node)
        return out

    # -- content ------------------------------------------------------------
    def inner_text(self) -> str:
        """Readable text of this subtree (skips _SKIP tags)."""
        out: list[str] = []

        def _collect(node: "Node") -> None:
            if node.is_text:
                out.append(node.text)
                return
            if node.tag in _SKIP:
                return
            if node.tag in _BLOCK and out and out[-1] != "\n":
                out.append("\n")
            for child in node.children:
                _collect(child)

        _collect(self)
        text = re.sub(r"[ \t]+", " ", "".join(out))
        text = re.sub(r"\n\s*\n+", "\n", text)
        return text.strip()


class _DOMBuilder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node(tag="#root")
        self._stack: list[Node] = [self.root]

    def handle_starttag(self, tag, attrs) -> None:
        node = Node(tag=tag.lower(), attrs=dict(attrs), parent=self._stack[-1])
        self._stack[-1].append(node)
        if tag.lower() not in _VOID:
            self._stack.append(node)

    def handle_startendtag(self, tag, attrs) -> None:
        self._stack[-1].append(Node(tag=tag.lower(), attrs=dict(attrs), parent=self._stack[-1]))

    def handle_endtag(self, tag) -> None:
        tag = tag.lower()
        for i in range(len(self._stack) - 1, 0, -1):
            if self._stack[i].tag == tag:
                del self._stack[i:]
                break

    def handle_data(self, data) -> None:
        if data:
            self._stack[-1].append(Node(text=data, parent=self._stack[-1]))


def parse_html(markup: str) -> Node:
    builder = _DOMBuilder()
    try:
        builder.feed(markup)
        builder.close()
    except Exception:  # noqa: BLE001 - malformed HTML should degrade, not raise
        _log.debug("html parser choked mid-stream; using partial DOM")
    return builder.root


# ── markdown rendering ───────────────────────────────────────────────────────


def node_to_markdown(node: Node, *, depth: int = 0) -> str:
    """Render a DOM subtree as markdown (headings, links, lists, code)."""
    out: list[str] = []
    for child in node.children:
        if child.is_text:
            out.append(child.text)
            continue
        tag = child.tag
        if tag in _SKIP:
            continue
        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            level = int(tag[1])
            out.append("\n" + "#" * level + " " + child.inner_text().strip() + "\n")
        elif tag == "a":
            inner = child.inner_text().strip()
            href = child.attrs.get("href", "")
            out.append(f"[{inner}]({href})" if href else inner)
        elif tag in {"strong", "b"}:
            inner = child.inner_text().strip()
            out.append(f"**{inner}**" if inner else "")
        elif tag in {"em", "i"}:
            inner = child.inner_text().strip()
            out.append(f"*{inner}*" if inner else "")
        elif tag == "code":
            out.append("`" + child.inner_text().strip() + "`")
        elif tag == "pre":
            out.append("\n```\n" + child.inner_text().strip() + "\n```\n")
        elif tag == "li":
            indent = "  " * max(0, depth)
            out.append(f"\n{indent}- " + child.inner_text().strip())
        elif tag == "br":
            out.append("\n")
        elif tag == "img":
            alt = child.attrs.get("alt", "")
            src = child.attrs.get("src", "")
            out.append(f"![{alt}]({src})" if src else "")
        elif tag in _BLOCK:
            out.append("\n" + node_to_markdown(child, depth=depth + (1 if tag in {"ul", "ol"} else 0)) + "\n")
        else:
            out.append(node_to_markdown(child, depth=depth))
    text = re.sub(r"[ \t]+", " ", "".join(out))
    text = re.sub(r"\n\s*\n\s*\n+", "\n\n", text)
    return text.strip()


# ── the session ──────────────────────────────────────────────────────────────


#: Fields of a ``http.cookiejar.Cookie`` state dump (the persisted
#: session format) that are safe to restore onto a fresh Cookie.
_COOKIE_STATE_FIELDS = frozenset({
    "version", "name", "value", "port", "port_specified",
    "domain", "domain_specified", "domain_initial_dot",
    "path", "path_specified", "secure", "expires", "discard",
    "comment", "comment_url", "rest", "rfc2109",
})


def _cookie_state_from_record(rec: dict[str, Any]) -> dict[str, Any]:
    """A canonical estate record → a ``Cookie.__getstate__``
    dict, so :func:`cookies_from_payload` can rebuild the
    jar entry.  ``sameSite`` has no cookiejar field and is
    dropped on this side (urllib never sends it); the
    estate keeps it for the Playwright sides."""
    expires = rec.get("expires")
    try:
        exp = float(expires) if expires is not None else None
    except (TypeError, ValueError):
        exp = None
    if exp is not None and exp <= 0:
        exp = None
    domain = str(rec.get("domain") or "")
    return {
        "version": 0,
        "name": str(rec.get("name") or ""),
        "value": str(rec.get("value") or ""),
        "port": None,
        "port_specified": False,
        "domain": domain,
        "domain_specified": True,
        "domain_initial_dot": domain.startswith("."),
        "path": str(rec.get("path") or "/") or "/",
        "path_specified": True,
        "secure": bool(rec.get("secure")),
        "expires": exp,
        "discard": exp is None,
        "comment": None,
        "comment_url": None,
        "rest": {"HttpOnly": None} if rec.get("httpOnly") else {},
        "rfc2109": False,
    }


def record_from_cookie(cookie: Any) -> dict[str, Any] | None:
    """A live jar ``Cookie`` → a canonical estate record.
    ``None`` when the entry is unusable."""
    name = str(getattr(cookie, "name", "") or "")
    domain = str(getattr(cookie, "domain", "") or "")
    if not name or not domain:
        return None
    expires = getattr(cookie, "expires", None)
    rest = getattr(cookie, "rest", None) or {}
    if not isinstance(rest, dict):
        rest = {}
    return {
        "name": name,
        "value": str(getattr(cookie, "value", "") or ""),
        "domain": domain,
        "path": str(getattr(cookie, "path", "") or "/") or "/",
        "expires": (float(expires) if expires is not None else -1.0),
        "secure": bool(getattr(cookie, "secure", False)),
        "httpOnly": "HttpOnly" in rest,
        "sameSite": str(rest.get("SameSite") or ""),
    }


def cookies_from_payload(payload: Any) -> list[Any]:
    """Rebuild ``http.cookiejar.Cookie`` objects from a persisted
    session payload (list of ``Cookie.__getstate__`` dicts).
    Half-formed entries are skipped; never raises."""
    out: list[Any] = []
    if not isinstance(payload, list):
        return out
    for entry in payload:
        if not isinstance(entry, dict):
            continue
        cookie = http.cookiejar.Cookie.__new__(http.cookiejar.Cookie)
        for key, value in entry.items():
            if key in _COOKIE_STATE_FIELDS:
                setattr(cookie, key, value)
        if not getattr(cookie, "name", "") or \
                not getattr(cookie, "domain", ""):
            continue  # half-formed entry: skip, keep the rest
        out.append(cookie)
    return out


class BrowserSession:
    """One cookie-kept web session with a current page and parsed DOM."""

    def __init__(
        self,
        *,
        user_agent: str = "NoMoralsCore/0.1 (browser tool)",
        timeout: float = 30.0,
        proxy_url: str = "",
        respect_robots: bool = True,
        origin: str = "autonomous",
        name: str = "default",
        session_dir: str = "",
        retries: int = 2,
        max_task_steps: int = 0,
        cookie_estate: Any = None,
    ) -> None:
        self.name = name
        self.user_agent = user_agent
        self.timeout = timeout
        self.respect_robots = respect_robots
        #: Who asked for this session's fetches. ``"owner"`` = the
        #: owner directed the open (a URL he handed Devon, a command
        #: argument, a fallback rung of an owner-directed read):
        #: robots.txt etiquette governs autonomous discovery, never
        #: a page the owner explicitly asked to open, so the robots
        #: gate does not apply. Anything else (the default) is an
        #: autonomous fetch and keeps full robots politeness. The
        #: origin is a property of the request's origin, set by the
        #: caller that knows who asked — never inferred from the URL.
        self.origin = "owner" if str(origin).strip().lower() == "owner" \
            else "autonomous"
        #: wave 86: transient failures (timeout, 5xx, reset) are retried
        #: with backoff before they become errors.
        self.retries = max(0, int(retries))
        #: wave 86: cap for the multi-step ``task`` action (profile-tuned).
        self.max_task_steps = max(0, int(max_task_steps))  # 0=unlimited
        #: wave 86: when set, cookies are persisted here across runs
        #: (data/browser/sessions/<name>.json) — a task that logs in once
        #: keeps the login next time.  Since Navigator A6 that file
        #: is the LEGACY jar: the live store is the unified cookie
        #: estate, and the file is only read/written when the
        #: estate cannot be opened (its contents were imported
        #: once into the estate).
        self.session_dir = str(session_dir or "").strip()
        #: The unified cookie estate (Navigator A6), injected by
        #: callers that hold one (tests, the browser service);
        #: None = opened lazily from the home DB on first use.
        self._cookie_estate = cookie_estate
        self._estate_failed = False
        self.cookie_jar = http.cookiejar.CookieJar()
        self._load_cookies()
        self.proxy_url = (proxy_url or "").strip()
        self._opener = self._build_opener()

        self.url: str = ""
        self.title: str = ""
        self.dom: Node | None = None
        self._raw: str = ""
        #: Extra request headers from an applied BrowserProfile
        #: (never User-Agent — that rides in self.user_agent).
        self._profile_headers: dict[str, str] = {}
        #: Name of the applied BrowserProfile, "" when none.
        self.browser_profile_name: str = ""
        #: agent-supplied field overrides (fill); form fields keep their own
        #: value attribute unless overridden here
        self._form_values: dict[str, str] = {}
        self._history: list[str] = []
        #: solved captcha tokens for the current page (token field name ->
        #: token); merged into the next submit()'s form values.
        self.captcha_tokens: dict[str, str] = {}
        #: solved image/audio captcha text (kind -> text); the agent fills
        #: it into the visible captcha field itself.
        self.captcha_text: dict[str, str] = {}
        self.created_at = time.time()
        self.request_count = 0

    def _build_opener(self) -> Any:
        """The urllib opener for this session: cookie jar + proxy config.

        Rebuilt whenever the proxy changes so the SAME jar survives a
        proxy switch (cookies are not dropped on rotation).
        """
        handlers: list[Any] = [
            urllib.request.HTTPCookieProcessor(self.cookie_jar),
            urllib.request.HTTPSHandler(context=_ssl_context()),
        ]
        if self.proxy_url:
            handlers.append(urllib.request.ProxyHandler(
                {"http": self.proxy_url, "https": self.proxy_url}))
        else:
            handlers.append(urllib.request.ProxyHandler({}))
        return urllib.request.build_opener(*handlers)

    def set_proxy(self, proxy_url: str = "") -> dict[str, Any]:
        """Route this session's traffic through ``proxy_url`` ("" = direct).

        Rebuilds the opener around the existing cookie jar — a proxy
        switch never drops the session's cookies. Returns the applied
        proxy ("direct" when cleared).
        """
        self.proxy_url = (proxy_url or "").strip()
        self._opener = self._build_opener()
        _log.info("browser session %r: proxy -> %s", self.name,
                  self.proxy_url or "direct")
        return {"session": self.name,
                "proxy": self.proxy_url or "direct"}

    def apply_profile(self, profile: Any) -> dict[str, Any]:
        """Apply a plain-HTTP :class:`BrowserProfile` identity to
        this session (Track A item 7 — the wiring that makes
        ``browser/profiles.py`` a live system instead of a
        parallel dead one): the profile's user agent becomes
        this session's UA, its stored headers ride on every
        request, its proxy becomes the session proxy, and its
        cookies (live, unexpired) load into the jar. The
        session's estate/persisted cookies are untouched — the
        profile jar adds to them, never replaces them. Returns
        a log-safe summary (cookie names/domains only)."""
        from ..browser.profiles import BrowserProfile

        if not isinstance(profile, BrowserProfile):
            raise ToolError(
                "apply_profile needs a BrowserProfile, got "
                f"{type(profile).__name__}")
        errs = profile.validate()
        if errs:
            raise ToolError(
                "browser profile is invalid: " + "; ".join(errs))
        if profile.user_agent:
            self.user_agent = profile.user_agent
        headers = profile.headers_for_request()
        headers.pop("User-Agent", None)
        self._profile_headers = {
            str(k): str(v) for k, v in headers.items()}
        if profile.proxy:
            self.set_proxy(profile.proxy)
        self.browser_profile_name = profile.name
        import time as _time

        now = _time.time()
        live = []
        for cookie in (profile.cookies or []):
            expires = cookie.get("expires")
            if expires:
                try:
                    if float(expires) < now:
                        continue
                except (TypeError, ValueError):
                    pass  # unparseable expiry = session cookie
            live.append(cookie)
        count = 0
        for cookie in cookies_from_payload(
                [_cookie_state_from_record(c) for c in live]):
            try:
                self.cookie_jar.set_cookie(cookie)
                count += 1
            except Exception:  # noqa: BLE001 - one bad cookie
                continue  # never sinks the profile
        _log.info("browser session %r: applied profile %r (%d "
                  "cookies)", self.name, profile.name, count)
        return {"profile": profile.name, "cookies": count,
                "proxy": self.proxy_url or "direct"}

    def _robots_blocked(self, url: str) -> bool:
        """The robots.txt gate, scoped by origin.

        Autonomous fetches honour robots.txt (and the
        ``respect_robots`` setting). An owner-directed session
        (``origin == "owner"``) is not crawling — the owner
        handed Devon this page to open — so the gate never
        refuses it."""
        if self.origin == "owner" or not self.respect_robots:
            return False
        return not _robots_allowed(url, self.user_agent)

    # -- low-level fetch ------------------------------------------------------
    def _fetch(self, url: str, *, method: str = "GET",
               form: dict[str, str] | None = None, extra_headers: dict[str, str] | None = None,
               retry: bool = True,
               files: dict[str, tuple[str, bytes, str]] | None = None,
               ) -> dict[str, Any]:
        """Fetch one URL.

        ``retry`` gates the transient-failure retry loop (timeouts, resets,
        5xx with backoff). It must be False for non-idempotent requests —
        retrying a POST that the server already processed would duplicate
        the submission. GETs retry; form POSTs never do.
        """
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in {"http", "https"}:
            raise ToolError(f"unsupported URL scheme: {parsed.scheme or '(none)'}")
        if self._robots_blocked(url):
            raise ToolError(f"robots.txt disallows {url}")

        data = None
        headers = {
            "User-Agent": self.user_agent,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        }
        if files:
            # multipart/form-data (file upload): fields + files in one body.
            data, content_type = _encode_multipart(form or {}, files)
            headers["Content-Type"] = content_type
        elif form is not None:
            data = urllib.parse.urlencode(form).encode("utf-8")
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        if getattr(self, "_profile_headers", None):
            headers.update(self._profile_headers)
        if extra_headers:
            headers.update(extra_headers)
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        # wave D: transient failures (timeout, reset, 5xx) are retried with
        # backoff — but only for idempotent requests. A flaky GET gets a
        # second chance; a POST is attempted exactly once.
        attempts = self.retries + 1 if retry else 1
        last_exc: Exception | None = None
        for attempt in range(attempts):
            try:
                with self._opener.open(request, timeout=self.timeout) as response:
                    body = response.read() if not _MAX_BODY \
                        else response.read(_MAX_BODY)
                    final_url = response.geturl()
                    status = getattr(response, "status", 200)
                    content_type = response.headers.get("Content-Type", "")
                break
            except urllib.error.HTTPError as exc:
                body = (exc.read() if not _MAX_BODY
                        else exc.read(_MAX_BODY)) \
                    if hasattr(exc, "read") else b""
                final_url = url
                status = exc.code
                content_type = exc.headers.get("Content-Type", "") if exc.headers else ""
                if status < 500 or attempt >= attempts - 1:
                    break
                last_exc = exc  # 5xx: retry — the server is having a moment
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                if attempt >= attempts - 1:
                    raise ToolError(
                        f"{method} {url} failed: {classify(exc).message}"
                        + ("" if attempts == 1 else f" (after {attempts} attempts)")
                    ) from exc
                last_exc = exc
            time.sleep(0.5 * (2 ** attempt))
        else:  # pragma: no cover - the loop always breaks or raises
            raise ToolError(f"request failed: {classify(last_exc).message if last_exc else 'unknown'}")

        try:
            charset = (content_type.split("charset=")[-1].split(";")[0].strip()
                       or "utf-8").lower()
        except Exception:  # noqa: BLE001
            charset = "utf-8"
        if charset == "utf-8":
            text = body.decode("utf-8", errors="replace")
        else:
            try:
                text = body.decode(charset, errors="replace")
            except (LookupError, ValueError):
                text = body.decode("utf-8", errors="replace")
        self.request_count += 1
        return {
            "url": final_url, "status": status,
            "content_type": content_type, "text": text,
        }

    def fetch_bytes(self, url: str, dest_path: "str | os.PathLike[str]", *,
                    max_bytes: int = 1_073_741_824,
                    timeout: float | None = None) -> dict[str, Any]:
        """Download raw bytes through this session's opener.

        Cookies, the session proxy, and headers ride along — this is how
        the download fallback chain pulls media through an authenticated
        browser session.  Streams to ``dest_path`` (never holds the whole
        file in memory); raises :class:`ToolError` on failure.
        """
        from pathlib import Path as _Path

        parsed = urllib.parse.urlparse(url or "")
        if parsed.scheme not in {"http", "https"}:
            raise ToolError(f"unsupported URL scheme: {parsed.scheme or '(none)'}")
        if self._robots_blocked(url):
            raise ToolError(f"robots.txt disallows {url}")
        dest = _Path(dest_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        _dl_headers: dict[str, str] = {
            "User-Agent": self.user_agent,
            "Accept": "*/*",
            "Accept-Language": "en-US,en;q=0.9",
            "Referer": self.url or url,
        }
        _dl_headers.update(getattr(self, "_profile_headers", {}) or {})
        request = urllib.request.Request(url, headers=_dl_headers,
                                         method="GET")
        started = time.perf_counter()
        try:
            with self._opener.open(request,
                                   timeout=timeout or self.timeout) as response:
                status = getattr(response, "status", 200)
                content_type = response.headers.get("Content-Type", "")
                final_url = response.geturl()
                written = 0
                with open(dest, "wb") as fh:
                    while True:
                        chunk = response.read(256 * 1024)
                        if not chunk:
                            break
                        written += len(chunk)
                        if written > max_bytes:
                            raise ToolError(
                                f"download exceeds {max_bytes} bytes")
                        fh.write(chunk)
        except urllib.error.HTTPError as exc:
            raise ToolError(
                f"GET {url} -> HTTP {exc.code}: "
                f"{classify(exc).message}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ToolError(
                f"GET {url} failed: {classify(exc).message}") from exc
        self.request_count += 1
        _log.info("browser fetch_bytes url=%s status=%d bytes=%d "
                  "type=%s (%.1fs)", url, status, written,
                  content_type or "?", time.perf_counter() - started)
        return {"url": final_url, "status": status,
                "content_type": content_type, "bytes": written,
                "path": str(dest)}

    # -- public actions --------------------------------------------------------
    def do(self, action: str, **kw: Any) -> dict[str, Any]:
        """Dispatch one action. Returns a JSON-able dict; raises ToolError."""
        action = (action or "state").lower().strip()
        handler = _ACTIONS.get(action)
        if handler is None:
            raise ToolError(f"unknown browser action {action!r}; "
                            f"one of: {', '.join(sorted(_ACTIONS))}")
        return handler(self, **kw)

    def open(self, url: str = "", **_: Any) -> dict[str, Any]:
        if not (url or "").strip():
            raise ToolError("browser open needs a url")
        result = self._fetch(url.strip())
        self.url = result["url"]
        self._raw = result["text"]
        if self.url not in self._history[-20:]:
            self._history.append(self.url)
        self.dom = parse_html(self._raw)
        title_nodes = self.dom.find_all("title")
        self.title = title_nodes[0].inner_text() if title_nodes else ""
        # agent fills do not survive a navigation
        self._form_values = {}
        self.captcha_tokens = {}
        self.captcha_text = {}
        self._save_cookies()
        return {
            "ok": result["status"] < 400,
            "url": self.url,
            "status": result["status"],
            "title": self.title[:200],
            "chars": len(self._raw),
            "links": len(self.dom.find_all("a")),
            "forms": len(self.dom.find_all("form")),
            "cookies": len(self.cookie_jar),
        }

    def text(self, max_chars: int = 40000, **_: Any) -> dict[str, Any]:
        self._require_page()
        content = self.dom.inner_text()
        return {"url": self.url, "title": self.title, "chars": len(content),
                "text": content[:max_chars], "truncated": len(content) > max_chars}

    def markdown(self, max_chars: int = 40000, **_: Any) -> dict[str, Any]:
        self._require_page()
        content = node_to_markdown(self.dom)
        return {"url": self.url, "title": self.title, "chars": len(content),
                "markdown": content[:max_chars], "truncated": len(content) > max_chars}

    def html(self, max_chars: int = 2_000_000, **_: Any) -> dict[str, Any]:
        """Raw page HTML — the fetched markup before DOM parsing strips
        anything (``<script type="application/ld+json">`` blocks included).
        Used by connectors that parse structured data the DOM hides."""
        self._require_page()
        raw = self._raw
        return {"url": self.url, "title": self.title, "chars": len(raw),
                "html": raw[:max_chars], "truncated": len(raw) > max_chars}

    def links(self, max_links: int = 100, **_: Any) -> dict[str, Any]:
        self._require_page()
        out: list[dict[str, str]] = []
        seen: set[str] = set()
        for node in self.dom.find_all("a"):
            href = node.attrs.get("href", "")
            if not href:
                continue
            absolute = urllib.parse.urljoin(self.url, href)
            parsed = urllib.parse.urlparse(absolute)
            if parsed.scheme not in {"http", "https"}:
                continue
            key = absolute.split("#", 1)[0]
            if key in seen:
                continue
            seen.add(key)
            out.append({"text": node.inner_text().strip(), "url": absolute})
            if len(out) >= max_links:
                break
        return {"url": self.url, "count": len(out), "links": out}

    def click(self, target: str = "", **_: Any) -> dict[str, Any]:
        """Follow a link by text, href, or index. Returns the new page."""
        self._require_page()
        if not (target or "").strip():
            raise ToolError("browser click needs a target (link text, href, or index)")
        links = self.dom.find_all("a")
        wanted = target.strip()
        chosen_href = ""
        if wanted.isdigit():
            idx = int(wanted)
            if 0 <= idx < len(links) and links[idx].attrs.get("href"):
                chosen_href = links[idx].attrs["href"]
        else:
            for node in links:
                href = node.attrs.get("href", "")
                if not href:
                    continue
                if href == wanted or node.inner_text().strip() == wanted:
                    chosen_href = href
                    break
        if not chosen_href:
            raise ToolError(f"no link matching {wanted!r} on this page")
        return self.open(urllib.parse.urljoin(self.url, chosen_href))

    def fill(self, name: str = "", value: str = "", **_: Any) -> dict[str, Any]:
        """Store a value for a form field (submitted on the next submit)."""
        self._require_page()
        if not (name or "").strip():
            raise ToolError("browser fill needs a name (the input's name attribute)")
        if name not in _form_field_names(self.dom):
            # still allow it — dynamic forms exist — but flag it
            _log.debug("fill for unknown field %r (proceeding anyway)", name)
        self._form_values[name] = value
        return {"ok": True, "field": name,
                "pending": sorted(self._form_values)}

    def _find_field(self, name: str) -> Any:
        """First form field node with this name (or id), or None."""
        name = (name or "").strip()
        for form in self.dom.find_all("form"):
            for field in _form_fields(form):
                if field.attrs.get("name") == name \
                        or field.attrs.get("id") == name:
                    return field
        return None

    def select(self, name: str = "", value: str = "", **_: Any) -> dict[str, Any]:
        """Pick a ``<select>`` dropdown option (submitted on the next submit).

        ``value`` matches the option's ``value`` attribute first, then its
        visible text. Fail fast when the field is not a ``<select>`` or no
        option matches — a typo'd option name must not silently submit the
        dropdown's default.
        """
        self._require_page()
        field = self._find_field(name or "")
        if field is None:
            raise ToolError(f"browser select: no form field {name!r}")
        if (field.tag or "").lower() != "select":
            raise ToolError(
                f"browser select: field {name!r} is a <{field.tag}>, "
                "not a <select>")
        picked = ""
        for opt in field.find_all("option"):
            opt_value = opt.attrs.get("value", "")
            label = opt.inner_text().strip()
            if value == opt_value or (opt_value == "" and value == label) \
                    or value == label:
                picked = opt_value if "value" in opt.attrs else label
                break
        if not picked and value:
            options = [o.attrs.get("value", o.inner_text().strip()[:40])
                       for o in field.find_all("option")[:10]]
            raise ToolError(
                f"browser select: no option {value!r} in {name!r} "
                f"(options: {options})")
        self._form_values[name] = picked
        return {"ok": True, "field": name, "picked": picked,
                "pending": sorted(self._form_values)}

    def check(self, name: str = "", checked: bool = True, **_: Any) -> dict[str, Any]:
        """Check/uncheck a checkbox, or pick a radio button.

        HTTP forms only submit *checked* boxes, so unchecking removes the
        field from the pending values entirely. Fail fast when the field
        is not a checkbox/radio.
        """
        self._require_page()
        field = self._find_field(name or "")
        if field is None:
            raise ToolError(f"browser check: no form field {name!r}")
        ftype = (field.attrs.get("type") or "").lower()
        if (field.tag or "").lower() != "input" \
                or ftype not in {"checkbox", "radio"}:
            raise ToolError(
                f"browser check: field {name!r} is a <{field.tag}> "
                f"(type={ftype or 'n/a'}), not a checkbox/radio")
        if ftype == "radio" and not checked:
            raise ToolError(
                f"browser check: {name!r} is a radio button — radios "
                "cannot be unchecked, pick another option instead")
        if checked:
            self._form_values[name] = field.attrs.get("value", "on")
        else:
            self._form_values.pop(name, None)
        return {"ok": True, "field": name, "checked": bool(checked),
                "pending": sorted(self._form_values)}

    def submit(self, target: str = "", *,
               uploads: dict[str, str] | None = None, **_: Any) -> dict[str, Any]:
        """Submit a form: by index, id, or action-text match. Uses fills.

        ``uploads`` maps a file-input field name to a local file path —
        the form is then posted as multipart/form-data. A ``fill`` whose
        target is an ``<input type="file">`` is treated the same way (the
        filled value is the file path). Every upload path must exist and
        be a readable file, otherwise the submit fails fast. File uploads
        require a POST form — a GET form with files raises immediately.
        """
        self._require_page()
        forms = self.dom.find_all("form")
        if not forms:
            raise ToolError("no form on this page to submit")
        form = None
        wanted = (target or "").strip()
        if wanted.isdigit():
            idx = int(wanted)
            if 0 <= idx < len(forms):
                form = forms[idx]
        else:
            for node in forms:
                if wanted in ("", "0"):
                    form = node
                    break
                if node.attrs.get("id") == wanted or node.attrs.get("name") == wanted \
                        or node.attrs.get("action", "") == wanted:
                    form = node
                    break
        if form is None:
            raise ToolError(f"no form matching {wanted!r} (have {len(forms)}: use an index)")

        fields = _form_fields(form)
        values: dict[str, str] = {}
        file_field_names: set[str] = set()
        for field in fields:
            name = field.attrs.get("name")
            if not name:
                continue
            ftype = (field.attrs.get("type") or "").lower()
            if field.tag == "input" and ftype == "file":
                file_field_names.add(name)
                continue  # files go in the multipart body, not urlencoded
            if name in self._form_values:
                values[name] = self._form_values[name]
            else:
                values[name] = field.attrs.get("value", "")

        # solved captcha tokens (from check_captcha) ride along on the
        # submit — g-recaptcha-response / h-captcha-response /
        # cf-turnstile-response / fc-token.
        if self.captcha_tokens:
            values.update(self.captcha_tokens)

        # file uploads: explicit uploads= wins, then fills on file fields.
        upload_paths: dict[str, str] = {}
        if uploads:
            if not isinstance(uploads, dict):
                raise ToolError("submit uploads must be a {field_name: file_path} dict")
            for name, path in uploads.items():
                if not isinstance(name, str) or not isinstance(path, str):
                    raise ToolError("submit uploads must map field names to file paths")
                upload_paths[name] = path
        for name in file_field_names:
            if name not in upload_paths and name in self._form_values:
                upload_paths[name] = self._form_values[name]
        files: dict[str, tuple[str, bytes, str]] = {}
        for name, path in upload_paths.items():
            files[name] = _read_upload_file(name, path)

        method = (form.attrs.get("method") or "get").upper()
        if method not in {"GET", "POST"}:
            method = "POST"
        if files and method != "POST":
            raise ToolError(
                "file uploads require a POST form — this form uses GET")
        action = form.attrs.get("action", "") or self.url
        url = urllib.parse.urljoin(self.url, action)
        if method == "GET" and values:
            url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(values)
        # wave D: a POST submit is attempted exactly once — the server may
        # have processed it even when the response is lost, so retrying
        # would risk a duplicate submission. GET submits are idempotent
        # and keep the transient-failure retry.
        result = self._fetch(url, method=method,
                             form=values if method == "POST" else None,
                             files=files or None,
                             retry=(method == "GET"))
        self.url = result["url"]
        self._raw = result["text"]
        if self.url not in self._history[-20:]:
            self._history.append(self.url)
        self.dom = parse_html(self._raw)
        title_nodes = self.dom.find_all("title")
        self.title = title_nodes[0].inner_text() if title_nodes else ""
        self._form_values = {}
        self._save_cookies()
        return {
            "ok": result["status"] < 400,
            "url": self.url, "status": result["status"],
            "title": self.title[:200], "chars": len(self._raw),
            "uploaded": sorted(files),
        }

    def extract(self, target: str = "", kind: str = "", **_: Any) -> dict[str, Any]:
        """Structured extraction from the current page.

        Two modes:

        * ``kind`` empty — text of matching elements: a tag name, #id,
          .class, or css-lite 'tag.class' (the classic behaviour).
        * ``kind`` set — a STRUCTURED view of the page, no selector needed:

          - ``headings`` — the h1-h6 outline (level + text)
          - ``tables``   — every table as {caption, headers, rows}
          - ``forms``    — every form as {id, action, method, fields}
          - ``meta``     — title, description, og:*, canonical, favicon
          - ``nav``      — link groups: {url, text, tag}
        """
        self._require_page()
        kind = (kind or "").strip().lower()
        if kind in {"headings", "h"}:
            return self._extract_headings()
        if kind in {"tables", "table"}:
            return self._extract_tables()
        if kind in {"forms", "form"}:
            return self._extract_forms()
        if kind in {"meta", "head"}:
            return self._extract_meta()
        if kind in {"nav", "links-structured", "sitemap"}:
            return self._extract_nav()
        if kind:
            raise ToolError(f"unknown extract kind {kind!r}; "
                            f"use headings|tables|forms|meta|nav, or leave it empty for selector mode")

        wanted = (target or "body").strip()
        parsed_kind, value = _parse_selector(wanted)
        if parsed_kind == "id":
            nodes = [n for n in self.dom.walk() if not n.is_text and n.attrs.get("id") == value]
        elif parsed_kind == "class":
            nodes = [n for n in self.dom.walk()
                     if not n.is_text and value in (n.attrs.get("class") or "").split()]
        else:
            nodes = self.dom.find_all(value or "body")
        if not nodes:
            return {"url": self.url, "count": 0, "matches": [],
                    "note": f"nothing matched {wanted!r}"}
        matches = []
        for node in nodes[:50]:
            text = node.inner_text().strip()
            if text:
                matches.append(text[:2000])
        return {"url": self.url, "count": len(matches), "matches": matches}

    # -- structured extractors (wave 86 browser v2; bodies live at module
    # level as dom_* so rendered tabs can reuse them without duplication) --
    def _extract_headings(self) -> dict[str, Any]:
        return dom_headings(self.dom, self.url)

    def _extract_tables(self) -> dict[str, Any]:
        return dom_tables(self.dom, self.url)

    def _extract_forms(self) -> dict[str, Any]:
        return dom_forms(self.dom, self.url)

    def _extract_meta(self) -> dict[str, Any]:
        return dom_meta(self.dom, self.url, self.title)

    def _extract_nav(self, limit: int = 200) -> dict[str, Any]:
        return dom_nav(self.dom, self.url, limit)

    # -- advanced multi-page research walk (wave 85) --------------------------
    def walk(self, url: str = "", *, max_pages: int = 4,
             in_domain: bool = True, focus: str = "",
             max_chars: int = 12000, **_: Any) -> dict[str, Any]:
        """A breadth-first research walk — advanced browsing.

        From the current page (or ``url`` when given), repeatedly follows the
        best-scoring link and collects up to ``max_pages`` pages.  Links are
        scored by relevance (keyword overlap with ``focus`` when given) and
        by the domain's trust tier, so the walk drifts toward credible,
        on-topic pages instead of random corners of the site.

        * ``in_domain`` (default) — stay on the seed page's domain;
        * otherwise off-domain links are followed, but only from
          high-trust sources (tier ≥ 0.5);
        * dead links are recorded and skipped, never fatal.

        Returns ``{"pages": [{url, title, trust, excerpt}], "digest"}`` —
        the digest is one structured line per page, ready for the report.
        """
        if url:
            self.open(url)
        self._require_page()
        root_host = (urllib.parse.urlparse(self.url).hostname or "").lower()
        if not root_host:
            raise ToolError("cannot walk: the seed page has no host")
        max_pages = max(1, min(int(max_pages), 12))
        focus_words = {w for w in re.split(r"[^a-z0-9]+", (focus or "").lower())
                       if len(w) > 3}
        visited = {self.url.split("#", 1)[0]}
        pages: list[dict[str, Any]] = []

        def _collect_current() -> None:
            tier = domain_tier(self.url)[0]
            body = self.text(max_chars=max_chars).get("text", "")
            excerpt = " ".join(body.split())[:400]
            pages.append({"url": self.url, "title": self.title[:160],
                          "trust": tier, "chars": len(body),
                          "excerpt": excerpt})

        _collect_current()
        for _ in range(1, max_pages):
            links = self.links(max_links=80).get("links", [])
            best: tuple[float, float, str] | None = None
            for link in links:
                target = link["url"].split("#", 1)[0]
                if target in visited:
                    continue
                parsed = urllib.parse.urlparse(target)
                host = (parsed.hostname or "").lower()
                if not host or parsed.scheme not in {"http", "https"}:
                    continue
                same = host == root_host or host.endswith("." + root_host)
                if in_domain and not same:
                    continue
                tier = domain_tier(target)[0]
                if not in_domain and not same and tier < 0.5:
                    continue  # off-domain only from credible sources
                anchor = {w for w in re.split(r"[^a-z0-9]+",
                                              link.get("text", "").lower())
                          if len(w) > 2}
                relevance = len(anchor & focus_words) if focus_words else 0
                score = (relevance * 2.0, tier)
                if best is None or score > (best[0], best[1]):
                    best = (score[0], score[1], target)
            if best is None:
                break
            target = best[2]
            visited.add(target)
            try:
                self.open(target)
                _collect_current()
            except Exception as exc:  # noqa: BLE001 — a dead link ends the hop,
                pages.append({"url": target, "title": "", "trust": best[1],
                              "chars": 0, "excerpt": f"(unreadable: {exc})"})
                _log.debug("walk hop failed at %s: %s", target, exc)
                continue
        digest = "\n".join(
            f"{i}. [{p['trust']:.2f}] {p['title'] or p['url']}\n"
            f"   {p['url']}\n   {p['excerpt'][:300]}"
            for i, p in enumerate(pages, 1))
        return {"ok": True, "seed": self.url if not url else url,
                "pages": pages, "count": len(pages), "digest": digest}

    # -- multi-step tasks (wave 86 browser v2) --------------------------------
    _TASK_ACTS = {
        "open", "goto", "wait", "click", "fill", "submit", "extract",
        "text", "markdown", "links", "back", "stop",
    }
    #: wave D: only IDEMPOTENT task steps auto-retry on failure.
    #: fill/submit/click can mutate server state, so they run exactly once;
    #: a failure there surfaces immediately instead of risking a duplicate
    #: submission or a double click-through.
    _TASK_IDEMPOTENT = frozenset({
        "open", "text", "markdown", "links", "extract", "back", "wait",
    })

    def task(self, steps: Any = None, stop_on_error: bool = True,
             max_steps: int = 0, **_: Any) -> dict[str, Any]:
        """Multi-step web task: a small program of browsing actions.

        ``steps`` is a list of action dicts (or a JSON string of one),
        executed in order on ONE session — cookies and form fills carry
        across steps, so a login performed in step 2 is alive in step 10:

          [{"act": "open",    "url": "https://example.com"},
           {"act": "extract", "kind": "meta"},
           {"act": "fill",    "name": "q", "value": "no morals"},
           {"act": "submit",  "target": "0"},
           {"act": "extract", "kind": "headings"},
           {"act": "click",   "target": "next page"},
           {"act": "wait",    "seconds": 2},
           {"act": "back"},
           {"act": "stop",    "note": "done"}]

        Supported acts: open/goto | wait | click | fill | submit |
        extract | text | markdown | links | back | stop. Each IDEMPOTENT
        step (open/text/markdown/links/extract/back/wait) is retried once
        on failure; fill/submit/click NEVER auto-retry (they can mutate
        server state — a duplicate submit is worse than a failed one). A
        second failure halts the task (or continues, with
        ``stop_on_error=False``) and the report says exactly where and
        after how many attempts. Capped at ``max_steps`` (or the session's
        profile-tuned cap) so a bad plan cannot loop the network.
        """
        if isinstance(steps, str):
            try:
                steps = json.loads(steps)
            except json.JSONDecodeError as exc:
                raise ToolError(f"task steps must be a JSON list: {exc}") from exc
        if not isinstance(steps, list) or not steps:
            raise ToolError("task needs a non-empty list of step dicts")
        cap = max_steps or self.max_task_steps
        if cap > 0 and len(steps) > cap:
            raise ToolError(f"task has {len(steps)} steps — cap is {cap} "
                            f"(NM_BROWSER_MAX_TASK_STEPS; 0 = unlimited)")
        report: list[dict[str, Any]] = []
        halted = False
        for i, step in enumerate(steps):
            if not isinstance(step, dict):
                raise ToolError(f"step {i} must be a dict, got {type(step).__name__}")
            act = str(step.get("act") or step.get("action") or "").strip().lower()
            if act == "goto":
                act = "open"
            if act not in self._TASK_ACTS:
                raise ToolError(f"step {i}: unknown act {act!r}; "
                                f"one of: {', '.join(sorted(self._TASK_ACTS))}")
            if act == "stop":
                report.append({"i": i, "act": "stop", "ok": True,
                               "note": str(step.get("note", "stopped by task"))[:200]})
                break
            data: Any = None
            error = ""
            attempts = 0
            # wave D: idempotent steps get one retry; mutating steps
            # (fill/submit/click) get exactly one attempt.
            max_attempts = 2 if act in self._TASK_IDEMPOTENT else 1
            for _attempt in range(max_attempts):
                attempts += 1
                try:
                    data = self._run_task_step(act, step)
                    error = ""
                    break
                except ToolError as exc:
                    error = str(exc)
                    if attempts >= max_attempts:
                        break
                except Exception as exc:  # noqa: BLE001 - report, don't crash
                    error = f"{type(exc).__name__}: {exc}"
                    if attempts >= max_attempts:
                        break
            ok = not error
            entry: dict[str, Any] = {"i": i, "act": act, "ok": ok,
                                     "attempts": attempts}
            if error:
                entry["error"] = error[:300]
            else:
                entry["data"] = self._compact_task_data(data)
            report.append(entry)
            if not ok and stop_on_error:
                halted = True
                break
        return {
            "ok": not halted,
            "session": self.name,
            "url": self.url,
            "title": self.title,
            "steps_total": len(steps),
            "steps_done": len(report),
            "steps": report,
        }

    def _run_task_step(self, act: str, step: dict[str, Any]) -> Any:
        if act == "open":
            return self.open(url=str(step.get("url", "")))
        if act == "wait":
            seconds = min(10.0, max(0.0, float(step.get("seconds", 1.0))))
            time.sleep(seconds)
            return {"waited": seconds}
        if act == "click":
            return self.click(target=str(step.get("target", "")))
        if act == "fill":
            return self.fill(name=str(step.get("name", "")),
                             value=str(step.get("value", "")))
        if act == "submit":
            return self.submit(target=str(step.get("target", "")),
                               uploads=step.get("uploads"))
        if act == "extract":
            return self.extract(target=str(step.get("target", "")),
                                kind=str(step.get("kind", "")))
        if act == "text":
            return self.text(max_chars=int(step.get("max_chars", 40000)))
        if act == "markdown":
            return self.markdown(max_chars=int(step.get("max_chars", 40000)))
        if act == "links":
            return self.links(max_links=int(step.get("max_links", 100)))
        if act == "back":
            if len(self._history) <= 1:
                raise ToolError("nowhere to go back to")
            self._history.pop()
            target_url = self._history[-1]
            return self.open(url=target_url)
        raise ToolError(f"unhandled task act {act!r}")

    @staticmethod
    def _compact_task_data(data: Any) -> Any:
        """Keep step data JSON-able and small enough for a tool result."""
        if isinstance(data, dict):
            out: dict[str, Any] = {}
            for k, v in data.items():
                if isinstance(v, list) and len(v) > 25:
                    out[k] = [BrowserSession._compact_task_data(x) for x in v[:25]]
                    out[k + "_truncated"] = len(v) - 25
                else:
                    out[k] = BrowserSession._compact_task_data(v)
            return out
        if isinstance(data, list):
            return [BrowserSession._compact_task_data(x) for x in data[:25]]
        if isinstance(data, str) and len(data) > 4000:
            return data[:4000] + f"… ({len(data)} chars total)"
        return data

    def state(self, **_: Any) -> dict[str, Any]:
        return {
            "session": self.name,
            "url": self.url,
            "title": self.title,
            "cookies": len(self.cookie_jar),
            "requests": self.request_count,
            "seconds_alive": round(time.time() - self.created_at, 1),
            "pending_form_values": sorted(self._form_values),
            "solved_captcha_tokens": sorted(self.captcha_tokens),
            "cookies_persisted_to": self._session_file(),
        }

    def close(self, **_: Any) -> dict[str, Any]:
        # Persist cookies BEFORE clearing: a task that logged in keeps the
        # login for the next session with this name.
        self._save_cookies()
        self.dom = None
        self._raw = ""
        self.url = ""
        self.title = ""
        self.cookie_jar.clear()
        self._form_values = {}
        self._history = []
        self.captcha_tokens = {}
        self.captcha_text = {}
        return {"ok": True, "closed": self.name, "cookies_persisted": bool(self.session_dir)}

    # -- captcha handling -------------------------------------------------------
    def check_captcha(self, solve: bool = True, **_: Any) -> dict[str, Any]:
        """Detect captchas on the current page and, by default, solve them.

        Detection scans the current page HTML (reCAPTCHA, hCaptcha,
        Turnstile, Cloudflare, GeeTest, Arkose, AWS WAF, image/audio
        challenges). When ``solve`` is true each challenge is run
        through the captcha solver (service backend first — the solver
        is ON by default — falling back to an owner takeover ping when
        it can't solve).

        Solved token captchas are stashed on the session and merged
        into the next ``submit`` automatically; solved image/audio text
        is returned (and stashed) so the agent can ``fill`` it into the
        visible captcha field. Challenges the solver couldn't clear come
        back with ``takeover: true`` and the owner already pinged.
        """
        self._require_page()
        from . import captcha as _cap

        challenges = _cap.detect_in_session(self)
        out: list[dict[str, Any]] = []
        # Solver on by default — same rule as the CLI/accounts:
        # explicit NM_CAPTCHA_SOLVER=0 goes straight to takeover.
        solver_on = os.environ.get("NM_CAPTCHA_SOLVER", "1") != "0"
        for ch in challenges:
            item: dict[str, Any] = ch.summary()
            if not solve:
                item["solve_attempted"] = False
                out.append(item)
                continue
            try:
                result = _cap.solve(ch, backend="auto", settings=None,
                                    solver_enabled=solver_on,
                                    notify_owner=True, context=None)
            except _cap.CaptchaError as exc:
                result = _cap.SolveResult(
                    ok=False, kind=ch.kind, backend="error",
                    detail=str(exc))
            item.update(result.to_dict())
            field = _cap.CaptchaKind.TOKEN_FIELD.get(ch.kind, "")
            if result.ok and field and result.token:
                self.captcha_tokens[field] = result.token
                item["injected_into"] = field
            elif result.ok and result.text:
                self.captcha_text[ch.kind] = result.text
                item["note"] = ("fill the captcha field with "
                                "'captcha_text'")
            out.append(item)
        return {
            "url": self.url,
            "challenges": out,
            "solved_tokens": sorted(self.captcha_tokens),
            "captcha_text": dict(self.captcha_text),
        }

    # -- cookie persistence (wave 86) ------------------------------------------
    def _session_file(self) -> str:
        if not self.session_dir:
            return ""
        safe = re.sub(r"[^A-Za-z0-9_.-]", "_", self.name or "default")
        return os.path.join(self.session_dir, f"{safe}.json")

    def _estate(self) -> Any:
        """The session's cookie estate, or None when the home
        DB cannot be opened.  Only persistent sessions
        (``session_dir`` set) join the estate — an ephemeral
        session keeps its old empty jar, exactly as before.
        Never raises — the JSON jar is the fallback, never
        a crash."""
        if self._cookie_estate is not None:
            return self._cookie_estate
        if self._estate_failed or not self.session_dir:
            return None
        try:
            from ..storage.cookie_estate import home_estate

            roots: dict[str, Any] = {}
            if self.session_dir:
                roots["sessions_dir"] = self.session_dir
            self._cookie_estate = home_estate(
                legacy_roots=roots or None)
            return self._cookie_estate
        except Exception:  # noqa: BLE001 - the estate is an
            self._estate_failed = True  # enhancement, never
            return None  # a fetch failure

    def _save_cookies(self) -> None:
        path = self._session_file()
        if not path:
            return
        # The session dir exists whether or not the jar holds
        # anything — callers (and the restore round-trip) treat
        # its presence as the session's cookie space.  The
        # estate branch below must not skip this.
        try:
            os.makedirs(self.session_dir, exist_ok=True)
        except OSError as exc:  # noqa: BLE001 - persistence best-effort
            _log.debug("cookie save failed for session %r: %s", self.name, exc)
            return
        estate = self._estate()
        if estate is not None:
            try:
                from ..storage.cookie_estate import SOURCE_SERVICE

                records = [record_from_cookie(c)
                           for c in self.cookie_jar]
                estate.upsert(
                    [r for r in records if r is not None],
                    source=SOURCE_SERVICE)
                return
            except Exception as exc:  # noqa: BLE001 - the
                # estate failing mid-save falls back to the
                # legacy jar below, never drops the login
                _log.debug("cookie estate save failed for "
                           "session %r: %s", self.name, exc)
        try:
            # __getstate__ is the canonical cookie field dump — immune to
            # constructor signature drift between Python versions.
            payload = [c.__getstate__() for c in self.cookie_jar]
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, default=str)
            os.replace(tmp, path)
        except Exception as exc:  # noqa: BLE001 - persistence is best-effort
            _log.debug("cookie save failed for session %r: %s", self.name, exc)

    def _load_cookies(self) -> None:
        estate = self._estate()
        if estate is not None:
            try:
                count = 0
                for cookie in cookies_from_payload(
                        [_cookie_state_from_record(r)
                         for r in estate.cookies_for()]):
                    self.cookie_jar.set_cookie(cookie)
                    count += 1
                if count:
                    _log.info("browser session %r: restored %d "
                              "persisted cookie(s) from the "
                              "unified estate", self.name, count)
                return
            except Exception as exc:  # noqa: BLE001 - a bad
                # estate read falls back to the legacy jar
                _log.debug("cookie estate load failed for "
                           "session %r: %s", self.name, exc)
        path = self._session_file()
        if not path or not os.path.isfile(path):
            return
        try:
            with open(path, encoding="utf-8") as fh:
                payload = json.load(fh)
            count = 0
            for cookie in cookies_from_payload(payload):
                self.cookie_jar.set_cookie(cookie)
                count += 1
            if count:
                _log.info("browser session %r: restored %d persisted cookie(s)",
                          self.name, count)
        except Exception as exc:  # noqa: BLE001 - a corrupt file just means no cookies
            _log.debug("cookie load failed for session %r: %s", self.name, exc)

    # -- helpers ---------------------------------------------------------------
    def _require_page(self) -> None:
        if self.dom is None:
            raise ToolError("no page open — use browser open <url> first")


# ── rendered engine (Playwright/Chromium) ─────────────────────────────────
#
# The spine ``browser`` tool's default engine is stdlib HTTP (zero deps).
# ``RenderedBrowserSession`` is the same tool with a real browser: it wraps
# ``nomorals.browser.service.BrowserService`` (Playwright/Chromium) and
# exposes the same ``do(action, **kw)`` interface, plus rendered-only
# actions: screenshot, wait, scroll, hover, press, observe.
#
# Engine selection: ``engine="auto"`` (default) uses rendered when Playwright
# + Chromium are installed, else HTTP. ``engine="rendered"`` fails honestly
# with install instructions when the stack is missing. ``engine="http"``
# forces the stdlib path (phone/termux profile).


def _playwright_available() -> tuple[bool, str]:
    """(available, reason). Never imports playwright at module load."""
    import importlib.util
    if importlib.util.find_spec("playwright") is None:
        return False, "playwright not installed: pip install playwright && playwright install chromium"
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
    except Exception as exc:  # noqa: BLE001
        return False, f"playwright import failed: {exc}"
    return True, ""


#: Seconds a dead rendered engine stays dead before one probe is allowed.
#: A dead engine costs one launch attempt per window, never one per call.
_RENDERED_DEAD_COOLDOWN_S = 300.0

# ── per-session browser lanes (wave 3: kill the serial browser) ────────────
#
# The old shape ran EVERY rendered-browser action for EVERY session on one
# thread (ThreadPoolExecutor(max_workers=1)): one slow page in one group
# stalled every other group's browsing.  Playwright's sync API is
# per-thread — the driver must be started AND used on the same thread, and
# it refuses outright on a thread running an asyncio event loop (the
# userbot inbound thread) — so a shared pool that hops a session between
# workers would break driver affinity.  The honest greatest shape is an
# actor per session/profile:
#
# * each session/profile owns ONE dedicated lane thread for its lifetime
#   (driver affinity preserved exactly; same session = strict FIFO);
# * different sessions/profiles run truly in parallel on their own lanes;
# * a profile-sized admission gate bounds how many sessions drive
#   Chromium at once (RAM is the real limit) — sessions past the width
#   queue at the gate with owner-interactive priority + aging, so the
#   owner jumps the queue and background sessions are never starved;
# * nested cross-session calls inherit the caller's admission slot, so
#   the gate can never deadlock a session against itself.
#
# Width comes from core.runtune (build_tune / sizing envelope when the
# envelope API is present, consumed defensively) — big machines run many
# sessions at once, small machines schedule fewer at a time but keep the
# full department: every action, every session, owner lane always first.
# Explicit owner override: NM_BROWSER_LANES (0 = unlimited admission).
from ..core.lanes import BACKGROUND, INTERACTIVE, STANDARD

_BROWSER_THREAD_LOCAL = threading.local()

#: kind → (base admission width, runtune base threads for scaling)
#: Fallback only (no tune): mirrors runtune SizingEnvelope bases.
_BROWSER_PROFILE_WIDTHS = {
    "embedded": (1, 2), "termux": (2, 4), "mobile": (2, 4),
    "vps": (4, 8), "pc": (6, 16), "workstation": (12, 32),
    "laptop": (6, 16),
}


def _envelope_width(tune: Any, keys: tuple[str, ...]) -> int | None:
    """Defensively read a width from a runtune sizing envelope.

    The envelope API (live CPU/RAM/GPU/battery signals) is consumed via
    getattr probing so this works whether or not it has landed, and
    whatever shape it takes: a method/attr returning a dict, a dict
    attr, or a plain int attr.  None = no envelope opinion.
    """
    candidates: list[Any] = []
    for name in ("sizing_envelope", "envelope", "lane_widths",
                 "concurrency_envelope", "widths", "sizing"):
        val = getattr(tune, name, None) if tune is not None else None
        if val is None:
            continue
        try:
            candidates.append(val() if callable(val) else val)
        except Exception:  # noqa: BLE001 - envelope is advisory
            continue
    try:
        from ..core import runtune as _rt
        for name in ("sizing_envelope", "envelope_for", "lane_width"):
            fn = getattr(_rt, name, None)
            if callable(fn):
                for arg in (tune, keys[0], None):
                    try:
                        candidates.append(fn(arg) if arg is not None
                                          else fn())
                        break
                    except TypeError:
                        continue
                    except Exception:  # noqa: BLE001
                        break
    except Exception:  # noqa: BLE001
        pass
    for cand in candidates:
        if isinstance(cand, (int, float)) and cand > 0:
            return int(cand)
        if isinstance(cand, dict):
            scale = cand.get("scale", cand.get("pressure_scale"))
            for key in keys:
                val = cand.get(key)
                if isinstance(val, dict):
                    val = (val.get("width") or val.get("lanes")
                           or val.get("max_concurrent")
                           or val.get("concurrency"))
                if isinstance(val, (int, float)) and val > 0:
                    width = int(val)
                    if isinstance(scale, (int, float)) and 0 < scale < 1:
                        width = max(2, round(width * float(scale)))
                    return width
    return None


def browser_lane_width(settings: Any = None, tune: Any = None) -> int:
    """Concurrent rendered sessions this machine should drive at once.

    0 = unlimited (explicit owner override only).  Resolution: env
    NM_BROWSER_LANES → runtune sizing envelope → build_tune(settings)
    profile/threads/vcpu/RAM → detected profile.  Envelope floors
    bind auto-sizing only; explicit env (incl. 0) always wins.
    """
    for env_name in ("NM_BROWSER_SESSION_LANES", "NM_BROWSER_LANES"):
        env = os.environ.get(env_name, "").strip()
        if env:
            try:
                return max(0, int(env))
            except ValueError:
                pass
    if tune is None and settings is not None:
        tune = getattr(getattr(settings, "extras", None), "get",
                       lambda *_: None)("tune") \
            if isinstance(getattr(settings, "extras", None), dict) else None
        if tune is None:
            try:
                from ..core.runtune import build_tune
                tune = build_tune(settings)
            except Exception:  # noqa: BLE001 - sizing never gates work
                tune = None
    sizing = getattr(tune, "sizing", None)
    exact = getattr(sizing, "browser_session_lanes", None)
    if isinstance(exact, (int, float)) and exact > 0:
        # The envelope already applied profile/pressure/floors and
        # env overrides; consume it verbatim (embedded floor is 1:
        # the owner session, with priority+aging at the gate).
        return max(1, int(exact))
    width = _envelope_width(
        tune, ("browser_session_lanes", "browser", "browser_lanes",
               "rendered_browser", "browser_sessions"))
    if width:
        return max(1, width)
    kind = ""
    threads = 0
    vcpu = 0
    mem_mb = 0
    if tune is not None:
        prof = getattr(tune, "profile", None)
        kind = str(getattr(prof, "kind", "") or "").lower()
        threads = int(getattr(tune, "threads", 0) or 0)
        vcpu = int(getattr(tune, "vcpu_target", 0) or 0)
        mem_mb = int(getattr(prof, "memory_mb", 0) or 0)
    if not kind:
        try:
            from ..core.profile import resolve_profile
            prof = resolve_profile(
                os.environ.get("NM_PROFILE", "").strip())
            kind = str(getattr(prof, "kind", "") or "").lower()
            vcpu = int(getattr(prof, "target_vcpus", 0) or 0)
            mem_mb = int(getattr(prof, "memory_mb", 0) or 0)
            threads = int(getattr(prof, "cpu", 0) or 0) * 2
        except Exception:  # noqa: BLE001
            kind = "pc"
    base, base_threads = _BROWSER_PROFILE_WIDTHS.get(
        kind, _BROWSER_PROFILE_WIDTHS["pc"])
    width = base
    if threads:
        width = round(base * threads / base_threads)
    if vcpu:
        width = min(width, max(1, vcpu * 2))
    if mem_mb:
        # A live Chromium session is a few hundred MB; RAM, not CPU,
        # is the admission limit.
        width = min(width, max(1, mem_mb // 512))
    return max(1, min(64, width))


def _browser_priority(value: Any, *, owner: bool = False) -> int:
    if owner:
        return INTERACTIVE
    if isinstance(value, (int, float)):
        return int(value)
    text = str(value or "").strip().lower()
    if text in ("owner", "interactive", "urgent", "high"):
        return INTERACTIVE
    if text in ("background", "low", "bulk"):
        return BACKGROUND
    return STANDARD


class _AdmissionGate:
    """Profile-width admission with owner priority + aging.

    At most ``width`` root operations drive Chromium at once.  Waiters
    are picked by effective priority (owner first; waiting steadily
    ages a background waiter up so it cannot starve).  Width 0 =
    unlimited (explicit owner override).
    """

    def __init__(self, width: int) -> None:
        self.width = max(0, int(width))
        self._cond = threading.Condition()
        self._active = 0
        self._waiters: list[dict[str, Any]] = []
        self._seq = 0

    def set_width(self, width: int) -> None:
        with self._cond:
            self.width = max(0, int(width))
            self._cond.notify_all()

    def _limit_for(self, priority: int, waited: float = 0.0) -> int:
        """Admission limit for a priority: on a wide gate one slot
        is reserved for owner-interactive work — background/standard
        sessions may not occupy it (unless aged 2s+, so the slot
        is never wasted forever and nobody starves)."""
        if not self.width:
            return 0
        if priority <= INTERACTIVE or self.width < 4 or waited > 2.0:
            return self.width
        return self.width - 1

    def acquire(self, priority: int) -> None:
        with self._cond:
            if not self.width or self._active < self._limit_for(
                    priority) and not self._waiters:
                self._active += 1
                return
            self._seq += 1
            ticket = {"seq": self._seq, "priority": int(priority),
                      "since": time.monotonic()}
            self._waiters.append(ticket)
            try:
                while True:
                    waited = time.monotonic() - ticket["since"]
                    if not self.width or (
                            self._active < self._limit_for(
                                ticket["priority"], waited)
                            and self._best() is ticket):
                        self._waiters.remove(ticket)
                        self._active += 1
                        self._cond.notify_all()
                        return
                    self._cond.wait(timeout=0.25)
            except BaseException:
                if ticket in self._waiters:
                    self._waiters.remove(ticket)
                self._cond.notify_all()
                raise

    def _best(self) -> dict[str, Any] | None:
        now = time.monotonic()

        def rank(t: dict[str, Any]) -> tuple[float, int]:
            waited = now - t["since"]
            eff = t["priority"]
            if eff > INTERACTIVE:
                # Aging: +1 lane step per 5s waited, never past owner.
                eff = max(INTERACTIVE + 0.5, eff - waited / 5.0)
            return (float(eff), t["seq"])
        return min(self._waiters, key=rank) if self._waiters else None

    def release(self) -> None:
        with self._cond:
            self._active = max(0, self._active - 1)
            self._cond.notify_all()

    def stats(self) -> dict[str, Any]:
        with self._cond:
            return {"width": self.width, "active": self._active,
                    "waiting": len(self._waiters)}


class _BrowserLane:
    """One session/profile's dedicated thread + priority FIFO queue.

    Same-lane jobs run strictly in submission order within a priority
    (owner-interactive jumps queued background work for THIS session;
    it never preempts the action already running — a page mid-click
    finishes its click).  The thread lives for the process: the
    Playwright driver started here can only ever be used here.
    """

    def __init__(self, key: str, gate: _AdmissionGate) -> None:
        self.key = key
        self._gate = gate
        # Physics: Playwright sync driver calls are blocking_native
        # (a wedged page can wedge the thread) BUT affinity-bound:
        # the driver must start and run on this session's thread,
        # so sacrificial-process routing would break correctness.
        # The label is truth for stats/audit; the route exception
        # is this dedicated actor thread + admission gate.
        self.work_kind = "blocking_native"
        self._cond = threading.Condition()
        self._queue: list[tuple[int, int, Any, Any, bool]] = []
        self._seq = 0
        self.submitted = 0
        self.completed = 0
        self.failed = 0
        self.thread = threading.Thread(
            target=self._loop, daemon=True,
            name=f"devon-rendered-browser:{key}")
        self.thread.start()

    def submit(self, fn: Any, priority: int,
               inherited_slot: bool = False) -> Any:
        from concurrent.futures import Future
        future: Future = Future()
        with self._cond:
            self._seq += 1
            self.submitted += 1
            # Heap order (priority, seq): FIFO inside a priority.
            import heapq
            heapq.heappush(self._queue, (int(priority), self._seq,
                                         fn, future, inherited_slot))
            self._cond.notify()
        return future.result()

    def _loop(self) -> None:
        import heapq
        _BROWSER_THREAD_LOCAL.is_browser_thread = True
        _BROWSER_THREAD_LOCAL.lane_key = self.key
        while True:
            with self._cond:
                while not self._queue:
                    self._cond.wait()
                priority, _seq, fn, future, inherited = \
                    heapq.heappop(self._queue)
            if not future.set_running_or_notify_cancel():
                continue
            acquired = False
            try:
                if not inherited:
                    self._gate.acquire(priority)
                    acquired = True
                _BROWSER_THREAD_LOCAL.holds_slot = True
                result = fn()
            except BaseException as exc:  # isolation: own future only
                self.failed += 1
                future.set_exception(exc)
            else:
                self.completed += 1
                future.set_result(result)
            finally:
                _BROWSER_THREAD_LOCAL.holds_slot = False
                if acquired:
                    self._gate.release()


_BROWSER_LANES: dict[str, _BrowserLane] = {}
_BROWSER_LANES_LOCK = threading.Lock()
_BROWSER_GATE: _AdmissionGate | None = None


def _browser_gate(settings: Any = None, tune: Any = None) -> _AdmissionGate:
    global _BROWSER_GATE
    with _BROWSER_LANES_LOCK:
        width = browser_lane_width(settings, tune)
        if _BROWSER_GATE is None:
            _BROWSER_GATE = _AdmissionGate(width)
        elif (settings is not None or tune is not None
                or os.environ.get("NM_BROWSER_SESSION_LANES",
                                  "").strip()
                or os.environ.get("NM_BROWSER_LANES", "").strip()):
            # A settings-bearing caller re-sizes the gate to the real
            # profile (first lane may have been sized by detection).
            _BROWSER_GATE.set_width(width)
        return _BROWSER_GATE


def _browser_lane(key: str, settings: Any = None,
                  tune: Any = None) -> _BrowserLane:
    gate = _browser_gate(settings, tune)
    with _BROWSER_LANES_LOCK:
        lane = _BROWSER_LANES.get(key)
        if lane is None:
            lane = _BrowserLane(key, gate)
            _BROWSER_LANES[key] = lane
        return lane


def browser_lane_stats() -> dict[str, Any]:
    """Live lane/gate snapshot (health surfaces, proofs)."""
    with _BROWSER_LANES_LOCK:
        lanes = dict(_BROWSER_LANES)
        gate = _BROWSER_GATE
    return {
        "gate": gate.stats() if gate is not None else None,
        "lanes": {key: {"submitted": lane.submitted,
                        "completed": lane.completed,
                        "failed": lane.failed,
                        "thread": lane.thread.name}
                  for key, lane in sorted(lanes.items())},
    }


_SERVICE_MODULE: Any = None
_SERVICE_MODULE_LOCK = threading.Lock()


def _service_module() -> Any:
    """nomorals.browser.service, imported once (cached).

    The import is heavy; resolving it inside every lane thread made
    parallel first-use sessions serialise on the import lock.  The
    submitting thread resolves it once before dispatch.
    """
    global _SERVICE_MODULE
    if _SERVICE_MODULE is None:
        with _SERVICE_MODULE_LOCK:
            if _SERVICE_MODULE is None:
                from ..browser import service as _svc_mod
                _SERVICE_MODULE = _svc_mod
    return _SERVICE_MODULE

def _run_on_browser_thread(fn: Any, *, session: Any = None,
                           priority: Any = None,
                           owner: bool = False) -> Any:
    """Run ``fn`` on its session's dedicated lane thread.

    Direct when already on that session's lane (no queue hop, no
    deadlock on nested calls).  A nested call for a DIFFERENT session
    hops to that session's lane and inherits the caller's admission
    slot.  Without a session, the shared ``default`` lane is used
    (the old single-thread behaviour, now one lane among many).
    """
    if session is not None:
        key = session._lane_key()
        settings = getattr(session, "_settings", None)
        tune = getattr(session, "_tune", None)
    else:
        key, settings, tune = "default", None, None
    if getattr(_BROWSER_THREAD_LOCAL, "lane_key", None) == key:
        return fn()
    inherited = bool(getattr(_BROWSER_THREAD_LOCAL, "holds_slot", False))
    try:
        _service_module()
    except Exception:  # noqa: BLE001 - lane surfaces the real error
        pass
    lane = _browser_lane(key, settings, tune)
    return lane.submit(fn, _browser_priority(priority, owner=owner),
                       inherited_slot=inherited)



class RenderedBrowserSession:
    """A real Chromium tab behind the spine ``browser`` tool's interface.

    Lazily creates a ``BrowserService`` (Playwright) on first use. Sessions
    persist cookies via Playwright ``storage_state`` (same ``data/browser``
    tree the service uses). Every action returns a JSON-able dict; failures
    raise ``ToolError`` with the honest reason.
    """

    def __init__(self, *, name: str = "default", proxy_url: str = "",
                 session_dir: str = "", timeout: float = 30.0,
                 settings: Any = None, tune: Any = None) -> None:
        self.name = name or "default"
        self.proxy_url = (proxy_url or "").strip()
        self.session_dir = str(session_dir or "").strip()
        self.timeout = timeout
        #: Profile sizing inputs for the admission gate (runtune).
        self._settings = settings
        self._tune = tune
        #: Lane identity, pinned on first dispatch: the Playwright
        #: driver this session starts lives on that lane's thread for
        #: the session's whole life, whatever attrs change later.
        self._pinned_lane_key: str = ""
        self._svc: Any = None
        self._tab: Any = None
        self._tab_id: str = ""
        self.created_at = time.time()
        self.request_count = 0
        #: Fail-closed-once: set when the rendered engine proves dead, with a
        #: cooldown after which exactly one probe is allowed (see
        #: :meth:`rendered_available`). A dead engine must cost one launch
        #: attempt per window, never one per call.
        self._rendered_dead: bool = False
        self._rendered_dead_until: float = 0.0
        self._rendered_dead_reason: str = ""

    def _lane_key(self) -> str:
        """This session/profile's lane: (session_dir, name).

        Same profile (same storage dir + session name) = same lane,
        strictly ordered — two objects for one profile can never drive
        its Chromium/storage concurrently.  Different names or dirs =
        different profiles = parallel lanes.
        """
        if not self._pinned_lane_key:
            self._pinned_lane_key = (
                f"{self.session_dir}::{self.name}"
                if self.session_dir else self.name)
        return self._pinned_lane_key

    # -- rendered-engine death + cooldown ------------------------------------
    def _mark_rendered_dead(self, reason: str) -> None:
        """Fail closed: the rendered engine proved dead. One launch attempt
        per cooldown window from now on, never one per call."""
        self._rendered_dead = True
        self._rendered_dead_reason = str(reason or "rendered engine unavailable")
        self._rendered_dead_until = (
            time.monotonic() + _RENDERED_DEAD_COOLDOWN_S)
        # The engine is process-wide: other launch surfaces
        # (webshot, screenshot, session-forge) fail closed on the
        # same cached reason instead of re-attempting the launch.
        try:
            from ..browser.provision import (
                note_browser_launch_failure,
            )

            note_browser_launch_failure(
                self._rendered_dead_reason, "rendered-browser")
        except Exception:  # noqa: BLE001 - note never gates
            pass

    def rendered_available(self) -> bool:
        """True when a launch may be attempted: alive, or the dead-engine
        cooldown has lapsed (one probe, then dead again on failure)."""
        if not getattr(self, "_rendered_dead", False):
            return True
        if time.monotonic() >= self._rendered_dead_until:
            self._rendered_dead = False
            self._rendered_dead_reason = ""
            return True
        return False

    def _dead_error(self) -> ToolError:
        """The cached engine-dead failure — raised without touching the
        engine again. The original reason rides verbatim so the engine-dead
        markers still match it."""
        return ToolError(
            f"rendered browser unavailable: {self._rendered_dead_reason}")

    # -- lifecycle ---------------------------------------------------------
    def _service(self) -> Any:
        if self._svc is not None:
            return self._svc
        ok, reason = _playwright_available()
        if not ok:
            raise ToolError(f"rendered browser unavailable: {reason}")
        BrowserService = _service_module().BrowserService
        kwargs: dict[str, Any] = {}
        if self.session_dir:
            kwargs["data_dir"] = self.session_dir
        if self.proxy_url:
            kwargs["proxy"] = self.proxy_url
        self._svc = BrowserService(**kwargs)
        return self._svc

    def _tab_obj(self) -> Any:
        if self._tab is not None:
            return self._tab
        if not self.rendered_available():
            # Fail closed: the engine proved dead inside the cooldown window —
            # no launch attempt, the cached reason is the answer.
            raise self._dead_error()
        try:
            svc = self._service()
            # ``open_tab`` lives on SessionHandle, never on BrowserService
            # (calling it here raised AttributeError on every rendered
            # call — the chronic ToolError).  The service's real API is
            # open_rendered_tab; the session-handle route is the fallback
            # for a service without it (the open_shopping_tab pattern).
            open_rendered = getattr(svc, "open_rendered_tab", None)
            if callable(open_rendered):
                self._tab = open_rendered(self.name)
            else:
                self._tab = svc.open_session(self.name).open_tab()
        except Exception as exc:  # noqa: BLE001 - launch errors are marked, then raised
            if _is_engine_dead(exc):
                self._mark_rendered_dead(str(exc))
            raise
        self._tab_id = getattr(self._tab, "tab_id", "")
        return self._tab

    def _wrap(self, fn: Any, action: str, **kw: Any) -> dict[str, Any]:
        """Call a Tab method, normalize errors to ToolError."""
        BrowserError = _service_module().BrowserError
        try:
            self.request_count += 1
            result = fn(**kw)
        except BrowserError as exc:
            if _is_engine_dead(exc):
                self._mark_rendered_dead(str(exc))
            raise ToolError(f"browser {action} failed: {exc}") from exc
        except Exception as exc:  # noqa: BLE001
            if _is_engine_dead(exc):
                self._mark_rendered_dead(str(exc))
            raise ToolError(f"browser {action} failed: {classify(exc).message}") from exc
        if isinstance(result, dict):
            result.setdefault("engine", "rendered")
            return result
        return {"engine": "rendered", "result": result}

    # -- navigation ---------------------------------------------------------
    def open(self, url: str = "", **_: Any) -> dict[str, Any]:
        if not (url or "").strip():
            raise ToolError("browser open needs a url")
        tab = self._tab_obj()
        return self._wrap(tab.navigate, "open", url=url.strip())

    # -- observation ----------------------------------------------------------
    def text(self, max_chars: int = 40000, **_: Any) -> dict[str, Any]:
        return self._wrap(self._tab_obj().text, "text", max_chars=max_chars)

    def markdown(self, max_chars: int = 40000, **_: Any) -> dict[str, Any]:
        return self._wrap(self._tab_obj().markdown, "text", max_chars=max_chars)

    def observe(self, max_chars: int = 12000, **_: Any) -> dict[str, Any]:
        """Grounding view: interactive elements with stable indices.

        Returns the page's clickable/typeable/selectable elements as a
        numbered list (``[0] button "Search"``, ``[1] input name=q``) —
        the set-of-marks text half. Pair with ``screenshot`` for the visual
        half. The brain acts with ``click``/``fill`` using the index or the
        element's label.
        """
        tab = self._tab_obj()
        js = """() => {
            const els = [];
            const seen = new Set();
            const pick = (el, kind) => {
                if (!el || seen.has(el)) return;
                const r = el.getBoundingClientRect();
                if (r.width === 0 && r.height === 0) return;
                seen.add(el);
                const label = (el.getAttribute('aria-label') || el.innerText || el.value || el.placeholder || el.name || el.id || '').trim().replace(/\\s+/g, ' ').slice(0, 80);
                els.push({i: els.length, kind, tag: el.tagName.toLowerCase(), label, name: el.name || '', id: el.id || '', type: el.type || ''});
            };
            document.querySelectorAll('a[href], button, input, select, textarea, [role=button], [onclick]').forEach(el => {
                const t = el.tagName.toLowerCase();
                pick(el, t === 'a' ? 'link' : t === 'input' || t === 'textarea' || t === 'select' ? 'field' : 'button');
            });
            return els.slice(0, 120);
        }"""
        try:
            elements = tab.evaluate(js)
        except Exception as exc:  # noqa: BLE001
            raise ToolError(f"browser observe failed: {classify(exc).message}") from exc
        lines = []
        for el in (elements or []):
            if isinstance(el, dict):
                lines.append(f"[{el.get('i')}] {el.get('kind')} <{el.get('tag')}> \"{el.get('label')}\"")
        out = "\n".join(lines)
        return {"engine": "rendered", "url": getattr(tab, "url", ""),
                "elements": len(lines), "list": out[:max_chars],
                "truncated": len(out) > max_chars}

    def links(self, **_: Any) -> dict[str, Any]:
        return self._wrap(self._tab_obj().links, "links")

    def extract(self, target: str = "", kind: str = "", **_: Any) -> dict[str, Any]:
        return self._wrap(self._tab_obj().extract, "extract", target=target, kind=kind)

    def screenshot(self, full_page: bool = False, **_: Any) -> dict[str, Any]:
        """Capture the live rendered page. Returns the PNG path."""
        return self._wrap(self._tab_obj().screenshot, "screenshot", full_page=bool(full_page))

    # -- interaction ----------------------------------------------------------
    def click(self, target: str = "", **_: Any) -> dict[str, Any]:
        if not (target or "").strip():
            raise ToolError("browser click needs a target (index, label, or selector)")
        return self._wrap(self._tab_obj().click, "click", target=target.strip())

    def fill(self, name: str = "", value: str = "", **_: Any) -> dict[str, Any]:
        if not (name or "").strip():
            raise ToolError("browser fill needs a field name/label")
        return self._wrap(self._tab_obj().fill, "fill", name=name.strip(), value=value or "")

    def select(self, name: str = "", value: str = "", **_: Any) -> dict[str, Any]:
        return self._wrap(self._tab_obj().select, "select", name=(name or "").strip(), value=value or "")

    def check(self, name: str = "", checked: bool = True, **_: Any) -> dict[str, Any]:
        return self._wrap(self._tab_obj().check, "check", name=(name or "").strip(), checked=bool(checked))

    def submit(self, target: str = "", **_: Any) -> dict[str, Any]:
        return self._wrap(self._tab_obj().submit, "submit", target=(target or "").strip())

    def scroll(self, direction: str = "down", pixels: int = 800, **_: Any) -> dict[str, Any]:
        """Scroll the rendered page. direction: up|down|top|bottom."""
        tab = self._tab_obj()
        d = (direction or "down").strip().lower()
        if d == "top":
            js = "() => window.scrollTo(0, 0)"
        elif d == "bottom":
            js = "() => window.scrollTo(0, document.body.scrollHeight)"
        else:
            px = int(pixels or 800) * (-1 if d == "up" else 1)
            js = f"() => window.scrollBy(0, {px})"
        # Split guards: the evaluate IS the scroll (its failure is
        # reported, never dressed as success); the settle wait is
        # best-effort only — the page already moved.
        try:
            tab.evaluate(js)
        except Exception as exc:  # noqa: BLE001 - scroll is best-effort
            return {"engine": "rendered", "url": getattr(tab, "url", ""),
                    "scrolled": d, "ok": False,
                    "error": classify(exc).message}
        try:
            tab.wait_for_load_state("load", timeout=3000)
        except Exception as exc:  # noqa: BLE001 - settle wait is best-effort
            _log.debug("scroll settle wait failed: %s", exc)
        return {"engine": "rendered", "url": getattr(tab, "url", ""), "scrolled": d}

    def hover(self, target: str = "", **_: Any) -> dict[str, Any]:
        tab = self._tab_obj()
        page = tab._require_loaded()
        try:
            page.hover(target.strip())
        except Exception as exc:  # noqa: BLE001
            raise ToolError(f"browser hover failed: {classify(exc).message}") from exc
        return {"engine": "rendered", "hovered": target.strip()}

    def press(self, key: str = "", **_: Any) -> dict[str, Any]:
        if not (key or "").strip():
            raise ToolError("browser press needs a key (Enter, Escape, Tab, ...)")
        tab = self._tab_obj()
        page = tab._require_loaded()
        try:
            page.keyboard.press(key.strip())
            tab.wait_for_load_state("load", timeout=5000)
        except Exception as exc:  # noqa: BLE001
            raise ToolError(f"browser press failed: {classify(exc).message}") from exc
        return {"engine": "rendered", "pressed": key.strip()}

    def wait(self, selector: str = "", text: str = "", timeout: int = 15000, **_: Any) -> dict[str, Any]:
        """Wait for dynamic content: a selector, visible text, or network idle."""
        tab = self._tab_obj()
        if (text or "").strip():
            return self._wrap(tab.wait_for_text, "wait", text=text.strip(), timeout=int(timeout or 15000))
        if (selector or "").strip():
            return self._wrap(tab.wait_for, "wait", selector=selector.strip(), timeout=int(timeout or 15000))
        return self._wrap(tab.wait_for_network_idle, "wait", timeout=int(timeout or 15000))

    def task(self, steps: Any = None, **kwargs: Any) -> dict[str, Any]:
        """Multi-step program on the rendered tab.

        Steps: [{act: open|click|fill|select|check|submit|screenshot|wait|
        scroll|hover|press|extract|observe|text, ...}]. The brain drives
        complex flows (logins, searches, checkouts) as one call.
        """
        priority = kwargs.pop("priority", None)
        owner = bool(kwargs.pop("owner", False))
        return _run_on_browser_thread(
            lambda: self._task_inner(steps, **kwargs),
            session=self, priority=priority, owner=owner)

    def _task_inner(self, steps: Any = None, **kwargs: Any) -> dict[str, Any]:
        if steps is None:
            raise ToolError("browser task needs steps")
        if isinstance(steps, str):
            import json as _json
            try:
                steps = _json.loads(steps)
            except Exception as exc:
                raise ToolError(f"browser task steps must be a list or JSON: {exc}") from exc
        if not isinstance(steps, (list, tuple)):
            raise ToolError("browser task steps must be a list")
        results: list[dict[str, Any]] = []
        for i, step in enumerate(steps):
            if not isinstance(step, dict):
                raise ToolError(f"browser task step {i} must be an object")
            act = str(step.get("act") or step.get("action") or "").lower().strip()
            if act in ("stop", "done"):
                results.append({"step": i, "act": "stop"})
                break
            handler = _RENDERED_ACTIONS.get(act)
            if handler is None:
                raise ToolError(f"browser task step {i}: unknown act {act!r}")
            params = {k: v for k, v in step.items() if k not in ("act", "action")}
            try:
                out = handler(self, **params)
            except ToolError as exc:
                results.append({"step": i, "act": act, "ok": False, "error": str(exc)})
                break
            out["step"] = i
            out["act"] = act
            results.append(out)
        return {"engine": "rendered", "steps": len(results), "results": results}

    # -- state ------------------------------------------------------------------
    def state(self, **_: Any) -> dict[str, Any]:
        tab = self._tab
        return {
            "session": self.name,
            "engine": "rendered",
            "url": getattr(tab, "url", "") if tab else "",
            "title": getattr(tab, "title", "") if tab else "",
            "tab_id": self._tab_id,
            "requests": self.request_count,
            "seconds_alive": round(time.time() - self.created_at, 1),
            "playwright": _playwright_available()[0],
        }

    def close(self, **kw: Any) -> dict[str, Any]:
        """Close the tab — on this session's lane, where the tab lives."""
        return _run_on_browser_thread(
            self._close_inner, session=self,
            priority=kw.get("priority"), owner=bool(kw.get("owner")))

    def _close_inner(self, **_: Any) -> dict[str, Any]:
        if self._tab is not None:
            try:
                svc = self._svc
                if svc is not None and self._tab_id:
                    svc.close_tab(self._tab_id)
            except Exception:  # noqa: BLE001 - close is best-effort
                pass
        self._tab = None
        self._tab_id = ""
        return {"ok": True, "closed": self.name, "engine": "rendered"}

    def do(self, action: str, **kw: Any) -> dict[str, Any]:
        """Dispatch one action. Returns a JSON-able dict; raises ToolError.

        Runs on this session's dedicated lane thread: Playwright's sync
        API must start AND run on one thread, and it refuses outright on
        a thread running an asyncio event loop (the userbot inbound
        thread) — so the hop is what makes a chat-turn browser call
        work at all.  Other sessions run in parallel on their own
        lanes; ``priority="owner"``/``owner=True`` rides the
        owner-interactive lane at the admission gate and in this
        session's queue, ``priority="background"`` yields.
        """
        priority = kw.pop("priority", None)
        owner = bool(kw.pop("owner", False))
        return _run_on_browser_thread(
            lambda: self._do_inner(action, **kw),
            session=self, priority=priority, owner=owner)

    def _do_inner(self, action: str, **kw: Any) -> dict[str, Any]:
        action = (action or "state").lower().strip()
        handler = _RENDERED_ACTIONS.get(action)
        if handler is None:
            raise ToolError(f"unknown browser action {action!r}; "
                            f"one of: {', '.join(sorted(_RENDERED_ACTIONS))}")
        return handler(self, **kw)


_RENDERED_ACTIONS = {
    "open": RenderedBrowserSession.open,
    "text": RenderedBrowserSession.text,
    "markdown": RenderedBrowserSession.markdown,
    "observe": RenderedBrowserSession.observe,
    "links": RenderedBrowserSession.links,
    "extract": RenderedBrowserSession.extract,
    "screenshot": RenderedBrowserSession.screenshot,
    "click": RenderedBrowserSession.click,
    "fill": RenderedBrowserSession.fill,
    "select": RenderedBrowserSession.select,
    "check": RenderedBrowserSession.check,
    "submit": RenderedBrowserSession.submit,
    "scroll": RenderedBrowserSession.scroll,
    "hover": RenderedBrowserSession.hover,
    "press": RenderedBrowserSession.press,
    "wait": RenderedBrowserSession.wait,
    "task": RenderedBrowserSession.task,
    "state": RenderedBrowserSession.state,
    "close": RenderedBrowserSession.close,
}


def get_rendered_session(name: str = "default", **settings: Any) -> RenderedBrowserSession:
    """Named rendered-Chromium sessions (one tab each, cookie-persistent)."""
    with _sessions_lock:
        key = f"rendered:{name or 'default'}"
        session = _sessions.get(key)
        if session is None or not isinstance(session, RenderedBrowserSession):
            session = RenderedBrowserSession(name=name or "default", **settings)
            _sessions[key] = session
        elif settings.get("settings") is not None:
            # Keep admission sizing on the live settings/profile.
            session._settings = settings["settings"]  # noqa: SLF001
        return session  # type: ignore[return-value]


_ACTIONS = {
    "open": BrowserSession.open,
    "text": BrowserSession.text,
    "markdown": BrowserSession.markdown,
    "html": BrowserSession.html,
    "links": BrowserSession.links,
    "click": BrowserSession.click,
    "fill": BrowserSession.fill,
    "submit": BrowserSession.submit,
    "check_captcha": BrowserSession.check_captcha,
    "extract": BrowserSession.extract,
    "walk": BrowserSession.walk,
    "task": BrowserSession.task,
    "state": BrowserSession.state,
    "close": BrowserSession.close,
}


def _parse_selector(selector: str) -> tuple[str, str]:
    """'tag', '#id', or '.class' → (kind, value) with kind in tag|id|class."""
    s = selector.strip()
    if s.startswith("#"):
        return "id", s[1:]
    if s.startswith("."):
        return "class", s[1:]
    return "tag", s


# ── structured DOM extractors (module-level: reusable by rendered tabs) ──


def dom_headings(dom: Node, url: str) -> dict[str, Any]:
    """The h1-h6 outline of a parsed DOM as {level, text} items."""
    out: list[dict[str, Any]] = []
    for node in dom.walk():
        if node.is_text:
            continue
        tag = (node.tag or "").lower()
        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            text = " ".join(node.inner_text().split())
            if text:
                out.append({"level": int(tag[1]), "text": text[:300]})
    return {"url": url, "kind": "headings", "count": len(out), "items": out[:120]}


def dom_tables(dom: Node, url: str) -> dict[str, Any]:
    """Every table as {headers, rows, row_count}."""
    out: list[dict[str, Any]] = []
    for table in dom.find_all("table")[:20]:
        trs = table.find_all("tr")
        rows: list[list[str]] = []
        for tr in trs:
            cells = [
                " ".join(td.inner_text().split())
                for td in tr.find_all(("td", "th"))
            ]
            if any(cells):
                rows.append([c[:200] for c in cells])
        if not rows:
            continue
        first_cells = trs[0].find_all(("td", "th")) if trs else []
        header_row = (
            first_cells
            and any((n.tag or "") == "th" for n in first_cells)
            and all((n.tag or "") == "th" for n in first_cells)
        )
        headers = rows[0] if header_row else []
        data_rows = rows[1:] if header_row else rows
        out.append({
            "headers": headers,
            "rows": data_rows[:100],
            "row_count": len(rows),
        })
    return {"url": url, "kind": "tables", "count": len(out), "tables": out}


def dom_forms(dom: Node, url: str) -> dict[str, Any]:
    """Every form as {id, name, action, method, fields}."""
    out: list[dict[str, Any]] = []
    for form in dom.find_all("form")[:20]:
        fields = []
        for field in _form_fields(form):
            tag = (field.tag or "").lower()
            if tag not in {"input", "select", "textarea"}:
                continue
            ftype = field.attrs.get("type", "" if tag != "input" else "text")
            fields.append({
                "tag": tag,
                "type": ftype if tag == "input" else "",
                "name": field.attrs.get("name", ""),
                "id": field.attrs.get("id", ""),
                "placeholder": field.attrs.get("placeholder", ""),
                "value": field.attrs.get("value", "")[:80],
                "required": field.attrs.get("required") is not None
                            or "aria-required" in field.attrs,
            })
        out.append({
            "id": form.attrs.get("id", ""),
            "name": form.attrs.get("name", ""),
            "action": form.attrs.get("action", ""),
            "method": (form.attrs.get("method") or "get").upper(),
            "fields": fields[:40],
        })
    return {"url": url, "kind": "forms", "count": len(out), "forms": out}


def dom_meta(dom: Node, url: str, title: str) -> dict[str, Any]:
    """Title, description, og:*, canonical, and other head metadata."""
    meta: dict[str, str] = {}
    for node in dom.walk():
        if node.is_text or (node.tag or "").lower() != "meta":
            continue
        key = (node.attrs.get("property") or node.attrs.get("name") or "").strip().lower()
        content = (node.attrs.get("content") or "").strip()
        if key and content and key not in meta:
            meta[key] = content[:300]
    canonical = ""
    for node in dom.walk():
        if not node.is_text and (node.tag or "").lower() == "link" \
                and node.attrs.get("rel") == "canonical":
            canonical = node.attrs.get("href", "")
            break
    return {
        "url": url, "kind": "meta",
        "title": title,
        "description": meta.get("description", "") or meta.get("og:description", ""),
        "canonical": canonical,
        "og": {k: v for k, v in meta.items() if k.startswith("og:")},
        "other": {k: v for k, v in meta.items()
                  if not k.startswith("og:") and k not in {"description", "viewport"}},
    }


def dom_nav(dom: Node, url: str, limit: int = 200) -> dict[str, Any]:
    """Link groups: {url, text, tag}."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for a in dom.find_all("a"):
        href = (a.attrs.get("href") or "").strip()
        if not href or href.startswith(("#", "javascript:")):
            continue
        absolute = urllib.parse.urljoin(url, href)
        text = " ".join(a.inner_text().split())[:120]
        key = (absolute, text)
        if key in seen:
            continue
        seen.add(key)
        out.append({"url": absolute, "text": text, "tag": (a.attrs.get("class") or "")[:60]})
        if len(out) >= limit:
            break
    return {"url": url, "kind": "nav", "count": len(out), "links": out}


# ── form helpers ─────────────────────────────────────────────────────────────


def _form_fields(form: Node) -> list[Node]:
    fields: list[Node] = []
    for node in form.walk():
        if node.tag in {"input", "textarea", "select"}:
            fields.append(node)
    return fields


def _form_field_names(dom: Node) -> set[str]:
    names: set[str] = set()
    for form in dom.find_all("form"):
        for field in _form_fields(form):
            name = field.attrs.get("name")
            if name:
                names.add(name)
    return names


# ── multipart file uploads ─────────────────────────────────────────────────


def _read_upload_file(field: str, path: str) -> tuple[str, bytes, str]:
    """Read an upload file off disk. Fail fast: missing/unreadable files
    are errors, never silent empty uploads."""
    p = os.path.abspath(os.path.expanduser(path))
    if not os.path.isfile(p):
        raise ToolError(f"upload field {field!r}: not a file: {path!r}")
    try:
        with open(p, "rb") as fh:
            data = fh.read()
    except OSError as exc:
        raise ToolError(f"upload field {field!r}: cannot read {path!r}: {exc}") from exc
    mime, _ = mimetypes.guess_type(p)
    return os.path.basename(p), data, mime or "application/octet-stream"


def _encode_multipart(
    fields: dict[str, str],
    files: dict[str, tuple[str, bytes, str]],
) -> tuple[bytes, str]:
    """Encode urlencoded fields + files as multipart/form-data.

    Returns (body, content_type). The boundary is random per call so two
    uploads never collide.
    """
    boundary = "----NoMoralsBoundary" + uuid.uuid4().hex
    buf = bytearray()

    def _part_headers(name: str, filename: str = "", mime: str = "") -> bytes:
        disp = f'form-data; name="{name}"'
        if filename:
            # quote the filename the way browsers do
            disp += f'; filename="{filename}"'
        head = f"--{boundary}\r\nContent-Disposition: {disp}\r\n"
        if mime:
            head += f"Content-Type: {mime}\r\n"
        return head.encode("utf-8") + b"\r\n"

    for name, value in (fields or {}).items():
        buf += _part_headers(str(name))
        buf += str(value).encode("utf-8")
        buf += b"\r\n"
    for name, (filename, data, mime) in (files or {}).items():
        buf += _part_headers(str(name), filename=filename, mime=mime)
        buf += data
        buf += b"\r\n"
    buf += f"--{boundary}--\r\n".encode("utf-8")
    return bytes(buf), f"multipart/form-data; boundary={boundary}"





# ── robots (shared with web tools) ───────────────────────────────────────────


def _robots_allowed(url: str, user_agent: str) -> bool:
    try:
        from .web import _robots

        return _robots.allowed(url, user_agent)
    except Exception:  # noqa: BLE001 - robots should never hard-block the browser
        return True


# ── ssl (one context, shared) ────────────────────────────────────────────────


def _ssl_context():
    import ssl

    return ssl.create_default_context()


# ── session registry ─────────────────────────────────────────────────────────

_sessions: dict[str, BrowserSession] = {}
_sessions_lock = threading.Lock()


def get_session(name: str = "default", **settings: Any) -> BrowserSession:
    with _sessions_lock:
        session = _sessions.get(name or "default")
        if session is None:
            session = BrowserSession(name=name or "default", **settings)
            _sessions[name or "default"] = session
        return session


def drop_session(name: str = "default") -> bool:
    with _sessions_lock:
        return _sessions.pop(name or "default", None) is not None


def seed_session_from_persisted(session: Any, session_dir: str) -> int:
    """Merge every persisted session's cookies in *session_dir* into
    *session*'s jar; returns how many cookies were adopted.

    One browser profile, many session names: a login earned in the
    interactive ``default`` session is Devon's cookie, whoever spends
    it — the downloader's session included — instead of each named
    session starting from an empty jar.  The session's own file is
    included (idempotent: ``set_cookie`` replaces same-name cookies).
    Never raises.
    """
    try:
        import glob as _glob
        count = 0
        for path in sorted(_glob.glob(os.path.join(session_dir, "*.json"))):
            try:
                with open(path, encoding="utf-8") as fh:
                    payload = json.load(fh)
            except Exception:  # noqa: BLE001 - one bad file skips alone
                continue
            for cookie in cookies_from_payload(payload):
                session.cookie_jar.set_cookie(cookie)
                count += 1
        return count
    except Exception:  # noqa: BLE001 - seeding is best-effort
        return 0


# ── tool registration ────────────────────────────────────────────────────────


#: Actions the plain-HTTP engine can serve as a fallback when the
#: rendered engine is dead.  Read-only only: a fallback re-run
#: cannot double-act.  Click/fill/submit/task write or navigate
#: state, and observe/screenshot/select/check/scroll/hover/press/
#: wait need a live rendered page — none of those ever fall back.
_HTTP_FALLBACK_ACTIONS = frozenset({
    "open", "text", "markdown", "links", "extract", "state", "close",
})

#: Fragments of the rendered engine's own fail-fast messages — the
#: engine itself is dead (Chromium cannot launch, the driver cannot
#: start, Playwright is missing), not the page.  An action failure
#: on a live page ("no such element") carries none of these and
#: never triggers a fallback.
_ENGINE_DEAD_MARKERS = (
    "could not launch chromium",
    "could not start the playwright driver",
    "rendered browser unavailable",
)


def _is_engine_dead(exc: BaseException) -> bool:
    """True when *exc* says the rendered engine itself cannot run."""
    msg = str(exc).lower()
    return any(marker in msg for marker in _ENGINE_DEAD_MARKERS)


def register(registry: Any) -> None:
    # Side effect with a purpose: importing the local slider solver
    # registers its `local_slider` backend + slider/geetest kind
    # solvers, so captcha status in this process tells the truth
    # about local solving. Additive — a failure here never sinks the
    # browser tool.
    try:
        from ..browser.slider_solver import register_local_backend
        register_local_backend()
    except Exception:  # noqa: BLE001
        _log.debug("local slider backend registration skipped",
                   exc_info=True)
    # Pass #79: importing the estate aggregator registers the rest
    # of the local kind solvers + backends (ocr / audio / click /
    # question / cloudflare), so every status surface in this
    # process shows the complete kind map. Additive, like above.
    try:
        from ..browser import captcha_estate as _estate  # noqa: F401
    except Exception:  # noqa: BLE001
        _log.debug("captcha estate registration skipped", exc_info=True)
    # Pass #81: arm the Cloudflare cookie rung by default — bind
    # this registry context's accounts vault as the solver's
    # production cookie store (the context-binding seam, as with
    # finance in Pass #75). The adapter is built once here and the
    # vault itself opens lazily inside it, so registration stays
    # side-effect free; a context without a database installs no
    # factory and the rung stays honestly unwired there.
    try:
        from ..accounts.cf_cookie_store import default_cf_cookie_store
        from ..browser.cloudflare_solver import (
            set_default_cookie_store_factory)
        _cf_store = default_cf_cookie_store(
            registry.context, actor="cloudflare-solver")
        if _cf_store is not None:
            set_default_cookie_store_factory(
                lambda _store=_cf_store: _store)
    except Exception:  # noqa: BLE001
        _log.debug("cf cookie store default wiring skipped",
                   exc_info=True)
    context = registry.context
    settings = getattr(context, "settings", None) if context is not None else None
    tools_settings = getattr(settings, "tools", None) if settings else None
    user_agent = getattr(tools_settings, "user_agent", "NoMoralsCore/0.1") if tools_settings else "NoMoralsCore/0.1"
    timeout = getattr(tools_settings, "http_timeout", 30.0) if tools_settings else 30.0
    respect_robots = getattr(tools_settings, "robots_txt", True) if tools_settings else True
    proxy_url = getattr(tools_settings, "proxy_url", "") if tools_settings else ""
    # wave 86: cookie persistence on disk + profile-tuned task cap
    tune = (getattr(context, "extras", None) or {}).get("tune") if context is not None else None
    session_dir = str(getattr(settings, "resolve", lambda p: p)
                      ("data/browser/sessions")) if settings is not None else ""
    tune_profile = getattr(tune, "profile", None) if tune is not None else None
    tune_kind = str(getattr(tune_profile, "kind", ""))
    from ..browser.limits import limit as _browser_limit
    max_task_steps = int(_browser_limit("task_steps"))

    @registry.register(
        "browser",
        description=(
            "stateful web browsing (v2): open a page and read it (text/markdown), "
            "list links, click, fill and submit forms (submit takes a "
            "multipart file upload via uploads={field: path}), extract "
            "elements or "
            "STRUCTURED views (headings/tables/forms/meta/nav), walk a "
            "trust-ranked multi-page research path, or run a multi-step task "
            "(a small program of open/fill/submit/extract/click/back steps); "
            "cookies persist per session AND across restarts; transient "
            "failures on idempotent fetches are retried with backoff, "
            "form submits and other mutating steps never auto-retry; "
            "'check_captcha' detects captchas on the current page and solves "
            "them (service backend first, owner takeover as fallback — the "
            "solver is ON by default), stashing tokens that the next "
            "'submit' posts automatically; "
            "engine='rendered' drives a real Chromium tab (Playwright) for "
            "JS-heavy sites — screenshot, wait (for selector/text/network), "
            "scroll, hover, press keys, and 'observe' (numbered interactive "
            "elements for grounding); engine='auto' (default) picks rendered "
            "when Playwright is installed, else the stdlib HTTP engine"
        ),
        capability=Capability.NET_BROWSER,
        parameters={
            "action": "str — open|text|markdown|links|click|fill|submit|extract|walk|task|state|close|check_captcha (+ rendered: observe|screenshot|wait|scroll|hover|press)",
            "engine": "str — auto|http|rendered (default auto)",
            "solve": "bool — for check_captcha: detect+ solve (default true); false = detect only",
            "url": "str — for open/walk",
            "target": "str — for click (link text/href/index), submit (form index/id), extract (tag, #id, .class)",
            "kind": "str — for extract: headings|tables|forms|meta|nav (structured views, no selector needed)",
            "name": "str — for fill: the input name",
            "value": "str — for fill: the value",
            "session": "str (optional, default 'default') — named cookie session (persisted to disk)",
            "steps": "list|json — for task: [{act, ...}] multi-step program (open/fill/submit/extract/click/back/wait/stop)",
            "uploads": "dict (optional) — for submit: {field_name: local_file_path} multipart file upload",
            "max_chars": "int (optional) — cap for text/markdown output",
            "priority": "str (optional) — owner|standard|background lane for rendered sessions (default standard; owner jumps queued background work)",
        },
    )
    def browser(
        action: str,
        url: str = "",
        target: str = "",
        name: str = "",
        value: str = "",
        kind: str = "",
        steps: Any = None,
        uploads: Any = None,
        session: str = "default",
        max_chars: int = 40000,
        solve: bool = True,
        engine: str = "auto",
        priority: str = "",
        **_: Any,
    ) -> dict[str, Any]:
        auto = (engine or "auto").strip().lower() == "auto"
        eng = (engine or "auto").strip().lower()
        if eng == "auto":
            ok, _ = _playwright_available()
            eng = "rendered" if ok else "http"
        rendered_sess: Any = None
        if eng == "rendered":
            sess = get_rendered_session(session, proxy_url=proxy_url,
                                        session_dir=session_dir, timeout=timeout,
                                        settings=settings)
            _avail = (sess.rendered_available()
                      if hasattr(sess, "rendered_available")
                      else not getattr(sess, "_rendered_dead", False))
            if not _avail and auto:
                # The rendered engine already proved dead and is inside
                # its cooldown — go straight to http, never burn another
                # launch attempt finding out again.
                eng = "http"
            elif not _avail:
                # Explicit rendered request on a dead engine: the cached
                # reason, no launch attempt. A session without the helper
                # (a test fake) falls through and fails honestly on the
                # call instead.
                if hasattr(sess, "_dead_error"):
                    raise sess._dead_error()
                rendered_sess = sess
            else:
                rendered_sess = sess
        if eng != "rendered":
            sess = get_session(session, user_agent=user_agent, timeout=timeout,
                               respect_robots=respect_robots, proxy_url=proxy_url,
                               session_dir=session_dir, max_task_steps=max_task_steps)

        def _http_fallback(exc: BaseException) -> dict[str, Any]:
            """Serve a read-only action from the http engine after
            the rendered engine proved dead.  Marks the rendered
            session dead so the next call skips it.  If the http
            engine fails too, the ORIGINAL rendered failure is the
            story — it propagates, not the fallback's."""
            if hasattr(rendered_sess, "_mark_rendered_dead"):
                rendered_sess._mark_rendered_dead(str(exc))
            else:
                # A session without the helper (a test fake) keeps the
                # old flag-only marking.
                rendered_sess._rendered_dead = True  # noqa: SLF001
            http_sess = get_session(session, user_agent=user_agent,
                                    timeout=timeout,
                                    respect_robots=respect_robots,
                                    proxy_url=proxy_url,
                                    session_dir=session_dir,
                                    max_task_steps=max_task_steps)
            try:
                result = http_sess.do(action, url=url, target=target,
                                      name=name, value=value, kind=kind,
                                      steps=steps, uploads=uploads,
                                      max_chars=max_chars, solve=solve)
            except Exception:  # noqa: BLE001 - original failure stands
                # from None: the fallback's own failure is not the
                # story — the original rendered failure propagates
                # without the fallback's context chained onto it.
                raise exc from None
            note = (f"rendered engine unavailable ({exc}); served "
                    "by the http engine")
            if isinstance(result, dict):
                out = dict(result)
                out.setdefault("engine", "http")
                out["fallback"] = note
                return out
            return {"engine": "http", "result": result, "fallback": note}

        try:
            extra = {"priority": priority} if priority and \
                isinstance(sess, RenderedBrowserSession) else {}
            return sess.do(action, url=url, target=target, name=name,
                           value=value, kind=kind, steps=steps, uploads=uploads,
                           max_chars=max_chars, solve=solve, **extra)
        except ToolError as exc:
            if (rendered_sess is not None and auto
                    and action in _HTTP_FALLBACK_ACTIONS
                    and _is_engine_dead(exc)):
                return _http_fallback(exc)
            raise
        except Exception as exc:  # noqa: BLE001 - a browser error is a result
            if (rendered_sess is not None and auto
                    and action in _HTTP_FALLBACK_ACTIONS
                    and _is_engine_dead(exc)):
                return _http_fallback(exc)
            raise ToolError(f"browser {action} failed: {classify(exc).message}") from exc

    @registry.register(
        "browser_watch",
        description=(
            "the viewable-browser surface: list Devon's live browser "
            "sessions, open an owner takeover on one (returns a "
            "one-time link to drive the live page — hand it to the "
            "owner in chat), or check takeover status. A takeover "
            "parks any run driving the tab at its next step and "
            "resumes it when the owner taps Done or the link "
            "expires. There is NO live-view action here: attaching a "
            "live view needs a chat adapter, so use /browser watch "
            "in chat for that. Plain-HTTP tabs have no live page to "
            "drive and are refused honestly."
        ),
        capability=Capability.NET_BROWSER,
        parameters={
            "action": "str — list|takeover|status",
            "session": "str — for takeover: session name, tab id, URL or title substring (see list)",
        },
    )
    def browser_watch(action: str, session: str = "") -> dict[str, Any]:
        from ..browser.sessions import (
            describe_sessions,
            find_live_tab,
            is_driveable_tab,
            live_sessions,
        )
        from ..browser.takeover import TakeoverConfig, shared_manager, watch_grant

        verb = (action or "").strip().lower()
        if verb not in ("list", "takeover", "status"):
            raise ToolError(
                "browser_watch action must be list|takeover|status")
        if verb == "list":
            return {"action": "list",
                    "sessions": describe_sessions(live_sessions())}
        if settings is None:
            raise ToolError("browser_watch needs settings (no context)")
        resolve = getattr(settings, "resolve", None)
        if not callable(resolve):
            raise ToolError("browser_watch needs settings.resolve")
        mgr = shared_manager(
            TakeoverConfig.from_settings(settings),
            data_dir=resolve("data/takeover"))
        if verb == "status":
            grants = mgr.active_grants()
            return {"action": "status",
                    "active_takeovers": [
                        {"session_id": g["session_id"],
                         "task_label": g["task_label"],
                         "signal_kind": g["signal_kind"],
                         "expires_in_s": g["expires_in_s"],
                         "needs_public_base": g["needs_public_base"]}
                        for g in grants]}
        want = (session or "").strip()
        rec = find_live_tab(want) if want else None
        if rec is None:
            sessions = live_sessions()
            if not want:
                err = "no live session given — say which one to take over."
            else:
                err = "no live session " + repr(want) + "."
            return {"action": "takeover", "ok": False, "error": err,
                    "sessions": describe_sessions(sessions)}
        tab = rec["tab"]
        if not is_driveable_tab(tab):
            return {"action": "takeover", "ok": False,
                    "error": ("session " + repr(rec["display"])
                              + " is an HTTP tab — there is no live "
                              "page to drive. Start a rendered run "
                              "first: /browser run "
                              + (rec["url"] or "<url>"))}
        for grant in mgr.active_grants():
            if grant.get("task_label") == "takeover " + rec["session"]:
                return {"action": "takeover", "ok": False,
                        "error": ("takeover is already active on "
                                  "session " + repr(rec["display"])
                                  + " (expires in "
                                  + str(grant["expires_in_s"]) + "s)")}
        pause = rec.get("pause")
        resume = rec.get("resume")
        parked = False
        if callable(pause):
            try:
                parked = bool(pause())
            except Exception:  # noqa: BLE001 - pause never gates
                parked = False
        try:
            from ..browser.service import RenderedTabTakeoverAdapter

            grant = mgr.request_takeover(
                session_id="watch-takeover-"
                + str(int(time.time() * 1000)),
                url=rec["url"],
                task_label="takeover " + rec["session"],
                signal_kind="owner_takeover", attempts=[],
                resume_state={"step": 0, "url": rec["url"]},
                tab=RenderedTabTakeoverAdapter(tab),
                owner_chat="")
        except Exception as exc:  # noqa: BLE001 - grant errors are data
            if parked and callable(resume):
                try:
                    resume()
                except Exception:  # noqa: BLE001 - resume never gates
                    _log.debug("browser_watch takeover resume failed",
                               exc_info=True)
            return {"action": "takeover", "ok": False,
                    "error": "takeover failed: " + str(exc)[:400]}
        watch_grant(mgr, grant, resume=resume)
        return {"action": "takeover", "ok": True,
                "takeover_url": grant.url,
                "session": rec["display"],
                "url": rec["url"],
                "parked_run": parked,
                "needs_public_base": bool(
                    getattr(grant, "needs_public_base", False)),
                "note": ("Hand this link to the owner in chat — drive "
                         "the live page, then tap \"Done, take over\". "
                         "Devon resumes the run the moment they tap "
                         "Done.")}

    @registry.register(
        "browser_status",
        description=(
            "Devon's browser estate, honestly: action=status|caps|"
            "engines|sessions|profiles|playbooks|downloads|health|parallel_read. status = "
            "rendered engine ready or why not, every selectable "
            "engine probed live (chromium/devon/octo/gologin/"
            "multilogin/adspower/dolphin/kameleo), concurrency + "
            "caps effective values (unlimited named), live "
            "sessions/tabs, proxy wiring. caps = every NM_BROWSER_* "
            "knob. engines = probed engine list. sessions = live "
            "tabs. profiles = Devon's own browser profiles + "
            "fingerprint presets. parallel_read = fetch many URLs "
            "concurrently (reads only, shared concurrency limiter, "
            "unlimited by default) — pass urls=[...]."
        ),
        capability=Capability.NET_BROWSER,
        parameters={
            "action": "str — status|caps|engines|sessions|profiles|playbooks|downloads|health|parallel_read (default status)",
            "urls": "list[str] — for parallel_read: URLs to fetch concurrently",
            "max_chars": "int (optional) — per-page text cap for parallel_read (0 = unlimited)",
        },
    )
    def browser_status_tool(action: str = "status",
                            urls: Any = None,
                            max_chars: int = 0) -> dict[str, Any]:
        from ..browser.standalone import browser_status, format_status

        verb = (action or "status").strip().lower()
        if verb in ("status", "caps", "engines"):
            report = browser_status()
            return {"action": verb, "report": report,
                    "text": format_status(report, section=verb)}
        if verb == "sessions":
            from ..browser.sessions import describe_sessions, live_sessions
            live = live_sessions()
            return {"action": "sessions", "live": len(live),
                    "sessions": describe_sessions(live)}
        if verb == "profiles":
            out: dict[str, Any] = {"action": "profiles"}
            try:
                from ..browser.devon_browser import (
                    FINGERPRINT_PRESETS, DevonBrowserStore)
                out["fingerprint_presets"] = sorted(FINGERPRINT_PRESETS)
                resolve = getattr(settings, "resolve", None)
                if callable(resolve):
                    store = DevonBrowserStore(resolve("data/devon-browser"))
                    out["devon_profiles"] = [
                        {"name": p.name, "preset": p.preset,
                         "engine": getattr(p, "vendor_engine", "") or "devon"}
                        for p in store.list_profiles()]
                else:
                    out["devon_profiles"] = []
                    out["note"] = "no settings context — profiles unread"
            except Exception as exc:  # noqa: BLE001 - status is data
                out["error"] = f"{type(exc).__name__}: {exc}"
            return out
        if verb in ("playbooks", "downloads", "health"):
            from ..browser import standalone as _sa
            fn = {"playbooks": _sa._playbooks,
                  "downloads": _sa._downloads,
                  "health": _sa._session_health}[verb]
            return {"action": verb, verb: fn()}
        if verb == "parallel_read":
            wanted = [str(u).strip() for u in (urls or [])
                      if str(u).strip()]
            if not wanted:
                raise ToolError("parallel_read needs urls=[...]")
            from ..browser.parallel import parallel_reads

            def _fetch(url: str) -> dict[str, Any]:
                sess = BrowserSession(
                    user_agent=user_agent, timeout=timeout,
                    respect_robots=respect_robots, proxy_url=proxy_url)
                opened = sess.do("open", url=url)
                text = sess.do("text", max_chars=max_chars or 10**18)
                from ..browser.filtering import detect_prompt_injection
                return {"ok": bool(opened.get("ok", True)), "url": url,
                        "injection_flags": detect_prompt_injection(
                            text.get("text", "") or ""),
                        "title": opened.get("title", ""),
                        "status": opened.get("status"),
                        "chars": text.get("chars", 0),
                        "text": text.get("text", ""),
                        "truncated": bool(text.get("truncated"))}

            results = parallel_reads(wanted, fetch=_fetch)
            return {"action": "parallel_read", "count": len(results),
                    "results": results}
        raise ToolError(
            "browser_status action must be "
            "status|caps|engines|sessions|profiles|playbooks|downloads|health|parallel_read")
