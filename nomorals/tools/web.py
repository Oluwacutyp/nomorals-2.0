"""Web tools: fetch, search, extract, and download.

Search is multi-engine and AGGREGATING: every engine is tried and its
results merged + deduped — never break on the first engine with results
(the old behaviour meant a search effectively used ONE source).  Engines:
DuckDuckGo HTML, DDG lite, Bing, Mojeek, Ecosia, Yahoo, Startpage,
Yandex.  One engine failing or returning nothing never ends the search;
the chain continues through ALL of them.

Pass #90 (open-sources law): every engine in this chain is a source in
the ONE media source registry (``media/source_registry.py``, kinds
``search``/``web-search`` — see :data:`SEARCH_ENGINE_DOMAINS`).  Every
attempt on the real path records its outcome there: served results
credit the engine, an empty page is weak no-result evidence (it sinks
the score, never trips the breaker), a transport/HTTP failure records
with an error class, an HTTP 403 bot wall records as blocked (never
dead), and an HTTP 429 records as rate-limited — its own class, a hard
stop for that engine: recorded once, never retried around.  With no
learned state the engine order is :data:`_SEARCH_ENGINES` byte-for-byte
(the day-one pin); with evidence, :func:`ordered_search_engines` sorts
active engines by registry score and demotes stood-down/disabled/dead
engines to the end — demoted, never dropped from the record or the
chain.  Discovery verdict for this pass was a named absence: search
result hosts are content sources, not engines.

AA-54 (assembly audit, owner's open-sources law): the absence is now
closed with a genuine ENGINE channel — the public SearXNG instance
directory (searx.space).  :func:`discover_search_engines` fetches the
directory, intakes each listed public instance as a registry
candidate (kinds ``web-search``) carrying the standard SearXNG
search template, and the shared health loop probes it through that
real search endpoint (the #90 honest probe) — verified instances
promote to grown engines, join :func:`ordered_search_engines` in
learned order, and are actually run by the chain (their JSON API
shape) and by the federated SearXNG backend in ``search/web.py``
(as failover instances).  Result hosts are still content, never
engines: only the directory's listed instances intake.

Fetch detects the page charset (Content-Type header first, then ``<meta>``)
instead of blindly assuming UTF-8. ``web_extract`` adds readability-style
main-content extraction for article pages.

robots.txt is honoured by default. It costs nothing and it is the difference
between a tool and a nuisance.
"""

from __future__ import annotations

import html
import json
import re
import time
import urllib.parse
import urllib.robotparser
from typing import Any

from ..core.errors import ToolError, classify
from ..core.http import HttpClient, unwrap_redirect_url
from ..core.limits import register_cap
from ..core.logging_setup import get_logger
from ..core.policy import Capability
from ..core.text import approx_token_count, normalize_text

__all__ = ["html_to_text", "readability_extract", "web_extract", "register",
           "SEARCH_ENGINE_DOMAINS", "web_registry_for_context",
           "ordered_search_engines", "grown_search_engines",
           "discover_search_engines", "SEARX_DIRECTORY_URL"]

_log = get_logger(__name__)

_SCRIPT_STYLE = re.compile(r"(?is)<(script|style|noscript|svg|iframe).*?>.*?</\1>")
_TAGS = re.compile(r"(?s)<[^>]*>")
_ENTITIES = re.compile(r"&(?!#?\w+;)")

#: Per-engine search timeout. Search engines should answer fast; if one is
#: slow it is usually about to be down, so fail soft and move on.
SEARCH_TIMEOUT = 8.0

#: Fetch response bounds (Dec 11 2026 reference-servers v2.8.0,
#: GHSA-hv7x-73r7-c6pf). The old fetch server counted its 5 MiB limit
#: only after decompression, so a gzip bomb sailed through: bound the
#: encoded (wire) bytes separately from the decoded bytes. These are
#: the defaults when no settings object is available; the live values
#: come from ``tools.fetch_max_body_bytes`` /
#: ``fetch_max_decompressed_bytes`` (0 = unlimited for that bound).
FETCH_MAX_BODY_BYTES = 5_308_416  # 5 MiB + 64 KiB (encoded)
FETCH_MAX_DECOMPRESSED_BYTES = 5_242_880  # 5 MiB (decoded)
#: One deadline (seconds) for a whole page fetch + simplification, so
#: a slow fetch plus a slow extraction cannot add up past it.
#: Live value: ``tools.fetch_page_deadline_s`` (0 = no deadline).
FETCH_PAGE_DEADLINE_S = 60.0


def _check_deadline(started: float, deadline_s: float, what: str) -> None:
    """Raise when a page fetch + simplification has run past its
    single deadline. 0 disables the deadline."""
    if deadline_s > 0 and time.monotonic() - started > deadline_s:
        raise ToolError(
            f"{what} exceeded the per-page deadline of {deadline_s:g}s "
            "(fetch + simplification)")


def _remaining_timeout(timeout: float, started: float,
                       deadline_s: float) -> float:
    """HTTP timeout capped at the deadline that is left. Raises when
    the deadline is already spent, so a stalled fetch cannot start
    a fresh 30 s wait after 59 s of work."""
    if deadline_s <= 0:
        return timeout
    remaining = deadline_s - (time.monotonic() - started)
    if remaining <= 0:
        raise ToolError(
            f"fetch exceeded the per-page deadline of {deadline_s:g}s")
    return min(timeout, remaining)

#: Boilerplate elements stripped before readability scoring. Never the
#: article itself.
_BOILERPLATE = re.compile(
    r"(?is)<(nav|header|footer|aside|form|menu|script|style|noscript|svg|iframe|canvas|object|embed)[^>]*>.*?</\1>"
)


def html_to_text(markup: str, *, keep_links: bool = False) -> str:
    """Strip HTML to readable text. No BeautifulSoup required."""
    if not markup:
        return ""
    text = _SCRIPT_STYLE.sub(" ", markup)
    if keep_links:
        text = re.sub(
            r'(?i)<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
            lambda m: f"{_TAGS.sub('', m.group(2))} [{m.group(1)}]",
            text,
            flags=re.S,
        )
    text = re.sub(r"(?i)<(br|/p|/div|/li|/h[1-6]|/tr)[^>]*>", "\n", text)
    text = _TAGS.sub(" ", text)
    text = html.unescape(_ENTITIES.sub("&amp;", text))
    return normalize_text(text)


class RobotsCache:
    """Per-host robots.txt, cached for ten minutes."""

    def __init__(self, ttl: float = 600.0) -> None:
        self._cache: dict[str, tuple[float, urllib.robotparser.RobotFileParser | None]] = {}
        self.ttl = ttl

    def allowed(self, url: str, user_agent: str = "*", client: HttpClient | None = None) -> bool:
        parts = urllib.parse.urlparse(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        entry = self._cache.get(origin)
        now = time.time()
        if entry and now - entry[0] < self.ttl:
            parser = entry[1]
        else:
            parser = urllib.robotparser.RobotFileParser()
            try:
                response = (client or HttpClient(timeout=10.0)).get(f"{origin}/robots.txt")
                parser.parse(response.text.splitlines() if response.ok else [])
            except Exception:  # noqa: BLE001 - unreachable robots.txt means "no restrictions known"
                parser = None
            self._cache[origin] = (now, parser)
        if parser is None:
            return True
        try:
            return parser.can_fetch(user_agent, url)
        except Exception:  # noqa: BLE001 - malformed robots.txt must not block
            return True


_robots = RobotsCache()


def web_extract(
    url: str,
    *,
    max_chars: int = 20000,
    client: HttpClient | None = None,
    user_agent: str = "NoMoralsCore/0.1",
    respect_robots: bool = True,
    deadline_s: float = FETCH_PAGE_DEADLINE_S,
) -> dict[str, Any]:
    """Readability-style extraction: main content, not the chrome.

    Returns title + best content + word count. Raises ToolError when
    robots.txt disallows the URL. The whole page fetch +
    simplification runs under one deadline (``deadline_s`` seconds;
    0 = no deadline), and a client created here is bounded on the
    wire and after decompression (see FETCH_MAX_BODY_BYTES)."""
    # A click-tracking URL (Bing /ck/a, Google /url, …) is never the
    # destination — resolve it before the robots check so the tracker
    # host's robots.txt can't veto a page it doesn't own.
    url = unwrap_redirect_url(url)
    client = client or HttpClient(
        timeout=30.0, max_body_bytes=FETCH_MAX_BODY_BYTES,
        max_decompressed_bytes=FETCH_MAX_DECOMPRESSED_BYTES)
    started = time.monotonic()
    if respect_robots and not _robots.allowed(url, user_agent, client):
        raise ToolError(f"robots.txt disallows {url}")
    response = client.get(
        url, timeout=_remaining_timeout(30.0, started, deadline_s))
    _check_deadline(started, deadline_s, f"fetch of {url}")
    markup = _decode_body(response.body, response.content_type)
    article = readability_extract(markup)
    _check_deadline(started, deadline_s, f"fetch of {url}")
    text = article["text"]
    return {
        "url": response.url or url,
        "status": response.status,
        "content_type": response.content_type,
        "title": article["title"],
        "words": article["words"],
        "chars": len(text),
        "tokens": approx_token_count(text),
        "text": text[:max_chars],
        "truncated": len(text) > max_chars,
    }


def register(registry: Any) -> None:
    """Attach the web tools to a registry."""
    context = registry.context
    settings = getattr(context, "settings", None) if context is not None else None
    tools_settings = getattr(settings, "tools", None) if settings else None
    user_agent = getattr(tools_settings, "user_agent", "NoMoralsCore/0.1") if tools_settings else "NoMoralsCore/0.1"
    timeout = getattr(tools_settings, "http_timeout", 30.0) if tools_settings else 30.0
    respect_robots = getattr(tools_settings, "robots_txt", True) if tools_settings else True
    # Dec-11 fetch bounds (GHSA-hv7x-73r7-c6pf): the response is
    # bounded on the wire and after decompression, and each page
    # fetch + simplification runs under one deadline. All three are
    # configurable (0 = unlimited / no deadline).
    max_body = int(getattr(tools_settings, "fetch_max_body_bytes",
                           FETCH_MAX_BODY_BYTES) or 0) \
        if tools_settings else FETCH_MAX_BODY_BYTES
    max_decompressed = int(getattr(
        tools_settings, "fetch_max_decompressed_bytes",
        FETCH_MAX_DECOMPRESSED_BYTES) or 0) \
        if tools_settings else FETCH_MAX_DECOMPRESSED_BYTES
    deadline_s = float(getattr(tools_settings, "fetch_page_deadline_s",
                               FETCH_PAGE_DEADLINE_S) or 0) \
        if tools_settings else FETCH_PAGE_DEADLINE_S
    client = HttpClient(timeout=timeout, user_agent=user_agent,
                        max_body_bytes=max_body,
                        max_decompressed_bytes=max_decompressed)
    # Search gets its own short-timeout client: one sluggish engine must not
    # hold the whole search hostage. Same response bounds: a search
    # engine can serve a gzip bomb too.
    search_client = HttpClient(timeout=SEARCH_TIMEOUT, user_agent=user_agent,
                               max_body_bytes=max_body,
                               max_decompressed_bytes=max_decompressed)

    @registry.register(
        "web_fetch",
        description="Fetch a URL and return its text content. Pass extract=True for the readable article body instead of the whole page.",
        capability=Capability.NET_OUT,
    )
    def web_fetch(url: str, *, max_chars: int = 40000, raw: bool = False, extract: bool = False) -> dict[str, Any]:
        """Fetch a URL; charset-detected, robots-checked. ``extract=True``
        returns the readability-style article body instead of full-page text."""
        url = unwrap_redirect_url(url)  # trackers resolve before robots
        started = time.monotonic()
        if respect_robots and not _robots.allowed(url, user_agent, client):
            raise ToolError(f"robots.txt disallows {url}")
        response = client.get(
            url, timeout=_remaining_timeout(timeout, started, deadline_s))
        _check_deadline(started, deadline_s, f"fetch of {url}")
        markup = _decode_body(response.body, response.content_type)
        title = _extract_title(markup)
        if extract:
            article = readability_extract(markup)
            text = article["text"]
            title = article["title"] or title
        else:
            text = markup if raw else html_to_text(markup)
        _check_deadline(started, deadline_s, f"fetch of {url}")
        return {
            "url": response.url or url,
            "status": response.status,
            "content_type": response.content_type,
            "title": title,
            "chars": len(text),
            "tokens": approx_token_count(text),
            "text": text[:max_chars],
            "truncated": len(text) > max_chars,
        }

    @registry.register(
        "web_extract",
        description="Extract the readable article body from a URL: strips nav/header/footer/aside and returns the main content with title and word count.",
        capability=Capability.NET_OUT,
    )
    def _web_extract_tool(url: str, *, max_chars: int = 20000) -> dict[str, Any]:
        """Readability-style extraction: main content, not the chrome."""
        return web_extract(
            url, max_chars=max_chars, client=client,
            user_agent=user_agent, respect_robots=respect_robots,
            deadline_s=deadline_s,
        )

    @registry.register(
        "web_search",
        description="Search the web across MANY engines (DuckDuckGo, DDG lite, Bing, Mojeek, Ecosia, Yahoo, Startpage, Yandex — all aggregated + deduped; no API key) and return ranked links.",
        capability=Capability.NET_OUT,
    )
    def web_search(query: str, *, max_results: int = 8, site: str = "", freshness: str = "") -> dict[str, Any]:
        needle = f"{query} site:{site}" if site else query
        # Pass #90: the chain's outcomes land in the ONE source
        # registry, and its order consults what the registry has
        # learned (day-one pin: no evidence → _SEARCH_ENGINES order).
        reg = web_registry_for_context(context)
        engines = ordered_search_engines(reg) if reg is not None \
            else list(_SEARCH_ENGINES)
        results, engines_used, engines_failed = _run_engines(
            search_client, needle, registry=reg, engines=engines,
            freshness=freshness)
        # No click-tracking URL leaves the search layer: every result
        # names the real destination, so downstream fetchers never chase
        # a tracker into its host's robots.txt.
        for item in results:
            item["url"] = unwrap_redirect_url(item.get("url", ""))
        results = _dedupe_results(results)
        return {
            "query": needle,
            "count": len(results[:max_results]),
            "engines": engines_used,
            "engines_tried": engines,
            "engines_failed": engines_failed,
            "freshness": freshness,
            "freshness_applied": [e for e in engines
                                  if e in _FRESHNESS_PARAMS]
            if freshness in ("d", "w", "m", "y") else [],
            "results": results[:max_results],
        }

    @registry.register(
        "search_sources",
        description=(
            "Web-search source registry — the search engines (the "
            "keyless scrape chain AND the federated Tavily/Serper/"
            "Exa/Brave/SearXNG backends) in the ONE source registry "
            "(pass #90, same registry as download_sources): "
            "action=status (per-engine origin/health, served / "
            "failed / blocked / rate-limited / no-result counts) | "
            "health (run the shared source health loop: keyless "
            "engines probed through their real search endpoints, "
            "keyed APIs root-checked only — no quota spent) | "
            "discover (AA-54: intake new engines from the public "
            "SearXNG instance directory as untrusted candidates, "
            "then run the health loop that can promote them)."
        ),
        capability=Capability.NET_OUT,
    )
    def search_sources(*, action: str = "status") -> dict[str, Any]:
        reg = web_registry_for_context(context)
        if reg is None:
            from ..media.source_registry import DEFAULT_REGISTRY

            reg = DEFAULT_REGISTRY
        act = (action or "status").strip().lower()
        if act == "health":
            return reg.verify_health()
        if act == "discover":
            summary = discover_search_engines(reg, client)
            health = reg.verify_health()
            return {"discovery": summary, "health": health,
                    "status": reg.web_search_status()}
        if act == "status":
            return reg.web_search_status()
        return {"error": f"unknown action {act!r} — status|health|discover"}

    @registry.register(
        "web_download",
        description="Download a URL to a file in the workspace.",
        capability=Capability.NET_DOWNLOAD,
    )
    def web_download(url: str, *, filename: str = "") -> dict[str, Any]:
        from .filesystem import safe_path

        name = filename or urllib.parse.urlparse(url).path.rsplit("/", 1)[-1] or "download.bin"
        target = safe_path(context, f"downloads/{name}")
        client.download(url, target)
        return {"url": url, "path": str(target), "bytes": target.stat().st_size}

    @registry.register(
        "web_page",
        description=(
            "Render a page in Devon's shared HTML shell "
            "(nomorals.web.shell): one heading hierarchy, tables with "
            "real headers, an honest freshness stamp, and a footer "
            "naming where to manage the thing. No scripts, no styles "
            "— the API server's CSP forbids both, so the design is "
            "structure and order. body is HTML the caller already "
            "escaped/built (tables, lists, paragraphs); title and "
            "heading are escaped by the shell. Returns the full "
            "document; hand it to the API/page publisher to serve."
        ),
        capability=Capability.FS_READ,
        parameters={
            "title": "str — <title> of the page",
            "heading": "str — the page's <h1>",
            "body": "str — already-built HTML for <main>",
            "manage_line": "str — where to manage the thing "
                           "(e.g. 'Manage it with /craft')",
        },
    )
    def web_page(*, title: str = "", heading: str = "",
                 body: str = "", manage_line: str = "") -> dict[str, Any]:
        from ..web.shell import page_shell

        if not (title or "").strip() and not (heading or "").strip():
            return {"error": "web_page needs title=<title> or "
                             "heading=<heading>"}
        html_doc = page_shell(
            title=(title or heading or "Devon").strip(),
            heading=(heading or title or "Devon").strip(),
            body=body or "<p>(empty page)</p>",
            manage_line=(manage_line or "").strip())
        return {"html": html_doc, "chars": len(html_doc)}


# ── charset ──────────────────────────────────────────────────────────────────

_CHARSET_PARAM = re.compile(r"(?i)charset\s*=\s*[\"']?([\w\-\.]+)")
_META_CHARSET = re.compile(r'(?is)<meta[^>]+charset\s*=\s*["\']?([\w\-\.]+)')


def _decode_body(body: bytes, content_type: str) -> str:
    """Decode page bytes using the Content-Type charset, then ``<meta
    charset>``, then UTF-8 with errors replaced. Never raises."""
    charset: str | None = None
    if content_type:
        match = _CHARSET_PARAM.search(content_type)
        if match:
            charset = match.group(1)
    if not charset and body:
        head = body[:4096].decode("latin-1", errors="replace")
        match = _META_CHARSET.search(head)
        if match:
            charset = match.group(1)
    for candidate in (charset, "utf-8"):
        if not candidate:
            continue
        try:
            return body.decode(candidate)
        except (LookupError, UnicodeDecodeError):
            continue
    return body.decode("utf-8", errors="replace")


def _extract_title(markup: str) -> str:
    match = re.search(r"(?is)<title[^>]*>(.*?)</title>", markup)
    if not match:
        return ""
    return html.unescape(_TAGS.sub("", match.group(1))).strip()


# ── readability-style extraction ─────────────────────────────────────────────

_BLOCK_RE = re.compile(r"(?is)<(article|main|section|div|td)\b[^>]*>(.*?)</\1>")
_LINK_TEXT_RE = re.compile(r"(?is)<a\b[^>]*>(.*?)</a>")
_HEADING_RE = re.compile(r"(?is)<h[1-6]\b[^>]*>(.*?)</h[1-6]>")

#: A block this long is worth keeping even when link-heavy.
_MIN_BLOCK_CHARS = 280


def _trafilatura_extract(markup: str, url: str = "",
                     favor_recall: bool = False,
                     output_format: str = "txt") -> dict[str, Any] | None:
    """Try trafilatura (best general-purpose extractor, F1 ~0.94).

    Returns None when trafilatura is not installed or extraction yields
    nothing - the caller falls back to the built-in scorer. Metadata
    (title/author/date) comes from trafilatura's JSON output.
    """
    try:
        import trafilatura  # type: ignore
    except Exception:  # noqa: BLE001 - optional dependency
        return None
    try:
        if output_format == "json":
            raw = trafilatura.extract(
                markup, output_format="json", include_tables=True,
                favor_recall=favor_recall, url=url or None)
            if not raw:
                return None
            data = json.loads(raw)
            text = data.get("text") or ""
            if not text.strip():
                return None
            return {
                "title": data.get("title") or "",
                "author": data.get("author") or "",
                "date": data.get("date") or "",
                "text": text,
                "words": len(text.split()),
                "engine": "trafilatura",
                "confidence": "high",
            }
        fmt = "markdown" if output_format == "markdown" else "txt"
        text = trafilatura.extract(
            markup, output_format=fmt, include_tables=True,
            include_links=(fmt == "markdown"),
            favor_recall=favor_recall, url=url or None)
        if not text or not text.strip():
            return None
        return {
            "title": _extract_title(markup),
            "text": text,
            "words": len(text.split()),
            "engine": "trafilatura",
            "confidence": "high",
        }
    except Exception:  # noqa: BLE001 - fall back to the built-in scorer
        return None


def readability_extract(markup: str, url: str = "",
                        favor_recall: bool = False,
                        output_format: str = "txt") -> dict[str, Any]:
    """Pull the main article out of a page.

    Extraction ladder (mined best practice): trafilatura first (best
    general-purpose extractor), then the built-in scorer (boilerplate
    strip + block scoring by length penalized by link density;
    ``<article>`` wins outright when present and non-trivial).

    ``output_format``: "txt" (default), "markdown" (keeps headings,
    lists, tables, links - best for LLM ingestion), or "json" (adds
    author/date metadata when the engine provides it).
    ``favor_recall`` extracts more (less precision) for difficult pages.
    The result always names its ``engine`` and a ``confidence`` note so
    callers know when the page defeated the extractor.
    """
    if not markup:
        return {"title": "", "text": "", "words": 0,
                "engine": "none", "confidence": "empty"}
    first = _trafilatura_extract(markup, url, favor_recall, output_format)
    if first is not None:
        return first
    title = _extract_title(markup)
    cleaned = _BOILERPLATE.sub(" ", markup)

    # An explicit <article> is the page telling us where the content is.
    best_html: str | None = None
    best_text: str | None = None
    for match in re.finditer(r"(?is)<article\b[^>]*>(.*?)</article>", cleaned):
        text = html_to_text(match.group(1))
        if len(text) >= _MIN_BLOCK_CHARS and (best_text is None or len(text) > len(best_text)):
            best_text, best_html = text, match.group(1)
    if best_text is not None:
        text = (_html_to_markdown(best_html)
                if output_format == "markdown" and best_html else best_text)
        return {"title": title, "text": text, "words": len(text.split()),
                "engine": "builtin", "confidence": "medium"}

    scored: list[tuple[float, str, str]] = []
    for match in _BLOCK_RE.finditer(cleaned):
        inner = match.group(2)
        if "<article" in inner.lower():
            continue  # already considered
        text = html_to_text(inner)
        if len(text) < _MIN_BLOCK_CHARS:
            continue
        link_text = "".join(
            _TAGS.sub(" ", m.group(1)) for m in _LINK_TEXT_RE.finditer(inner)
        )
        density = len(link_text) / max(len(text), 1)
        heading_bonus = len(_HEADING_RE.findall(inner)) * 60.0
        score = len(text) * (1.0 - min(density, 0.95)) + heading_bonus
        scored.append((score, text, inner))

    if scored:
        scored.sort(key=lambda item: item[0], reverse=True)
        _score, text, inner = scored[0]
        if output_format == "markdown":
            text = _html_to_markdown(inner)
        return {"title": title, "text": text, "words": len(text.split()),
                "engine": "builtin", "confidence": "medium"}

    # Nothing scored: the page is flat (or the regexes missed it). Whole page.
    # Low confidence - the caller should know this may be boilerplate.
    text = html_to_text(cleaned)
    if output_format == "markdown":
        text = _html_to_markdown(cleaned)
    return {"title": title, "text": text, "words": len(text.split()),
            "engine": "builtin", "confidence": "low"}


def _html_to_markdown(html: str) -> str:
    """Best-effort HTML -> markdown for LLM ingestion.

    markdownify when installed (better nested lists/tables), else the
    stdlib fallback below. Never raises.
    """
    try:
        import markdownify  # type: ignore
        return markdownify.markdownify(html or "", heading_style="ATX").strip()
    except Exception:  # noqa: BLE001 - optional dependency
        pass
    text = html or ""
    text = re.sub(r"(?is)<h([1-6])[^>]*>(.*?)</h\1>",
                  lambda m: "\n" + "#" * int(m.group(1)) + " " +
                  _TAGS.sub("", m.group(2)).strip() + "\n", text)
    text = re.sub(r"(?is)<(strong|b)[^>]*>(.*?)</\1>", r"**\2**", text)
    text = re.sub(r"(?is)<(em|i)[^>]*>(.*?)</\1>", r"*\2*", text)
    text = re.sub(r'(?is)<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>',
                  lambda m: "[" + _TAGS.sub("", m.group(2)).strip() + "](" +
                  m.group(1) + ")", text)
    text = re.sub(r"(?is)<li[^>]*>", "\n- ", text)
    text = re.sub(r"(?is)<(br|p|tr)[^>]*>", "\n", text)
    return html_to_text(text).strip()


# ── search ───────────────────────────────────────────────────────────────────

#: Every search engine web_search aggregates, in order.  All are keyless
#: HTML endpoints — no API key, no account.  The list is single-sourced
#: so tests can count it (owner rule: MANY sources, never 1–2).
#: GLOBAL: no engine URL carries a region pin (no cc=/gl=/hl=/region=
#: params) — results are worldwide, never one country.
_SEARCH_ENGINES: tuple[str, ...] = (
    "duckduckgo",
    "duckduckgo-lite",
    "bing",
    "mojeek",
    "ecosia",
    "yahoo",
    "startpage",
    "yandex",
    "brave",
    "qwant",
)

#: The host each chain engine actually fetches from — the engine's
#: source in the ONE source registry (Pass #90).  This map is the
#: scrape chain's membership list for the web-search class: the
#: chain credits outcomes to the registry descriptor for this
#: domain, the registry's status surface renders the class from it,
#: and the health loop verifies these hosts (through the search URL
#: templates the seeds carry).  Domains are evidence from
#: :func:`_engine_url`, NOT the engines' marketing domains — the
#: DuckDuckGo engine fetches ``html.duckduckgo.com`` and the Brave
#: engine fetches the public HTML page at ``search.brave.com``
#: (the Brave Search *API* is a different host and a different
#: class member, in ``search/web.py``).
SEARCH_ENGINE_DOMAINS: dict[str, str] = {
    "duckduckgo": "html.duckduckgo.com",
    "duckduckgo-lite": "lite.duckduckgo.com",
    "bing": "bing.com",
    "mojeek": "mojeek.com",
    "ecosia": "ecosia.org",
    "yahoo": "search.yahoo.com",
    "startpage": "startpage.com",
    "yandex": "yandex.com",
    "brave": "search.brave.com",
    "qwant": "qwant.com",
}


def web_registry_for_context(context: Any = None,
                             injected: Any = None) -> Any:
    """The source registry web-search outcomes land in, or None.

    Mirrors the #88/#89 resolution exactly: an injected registry
    wins; otherwise the shared ``DEFAULT_REGISTRY`` bound to the
    context's KV store — and only when the context carries a
    database, so db-less callers (pure/offline contexts, the fake-
    client test harnesses) keep the pre-#90 behaviour exactly.
    Never raises."""
    if injected is not None:
        return injected
    try:
        db = getattr(context, "db", None) if context is not None else None
        if db is None:
            return None
        from ..media.source_registry import DEFAULT_REGISTRY
        reg = DEFAULT_REGISTRY
        try:
            from ..storage.kv import KVStore
            reg.bind_store(KVStore(db))
        except Exception:  # noqa: BLE001 - persistence is an
            # enhancement; its absence never sinks a search
            pass
        return reg
    except Exception:  # noqa: BLE001
        return None


def _engine_desc(reg: Any, engine: str) -> Any:
    """The registry descriptor for one chain engine, or None.
    Never raises."""
    try:
        domain = SEARCH_ENGINE_DOMAINS.get(engine)
        if not domain and engine.startswith(_GROWN_ENGINE_PREFIX) \
                and reg is not None:
            # a grown engine's name carries its host (AA-54)
            domain = engine[len(_GROWN_ENGINE_PREFIX):]
        if not domain or reg is None:
            return None
        return reg.for_domain(domain)
    except Exception:  # noqa: BLE001
        return None


#: Grown engines (AA-54) are SearXNG instances promoted by the
#: registry health loop from the public instance directory.  Their
#: chain name carries the host — ``searxng:<host>`` — so every
#: name-keyed seam (descriptor lookup, outcome recording) resolves
#: them statelessly, exactly like the seed engines.
_GROWN_ENGINE_PREFIX = "searxng:"

#: The public SearXNG instance directory — the engine catalog the
#: discovery channel reads (a JSON map of instance URL → metadata,
#: maintained by the SearXNG project at searx.space).
SEARX_DIRECTORY_URL = "https://searx.space/data/instances.json"

#: Discovery is bounded per run: the directory lists hundreds of
#: instances; a run intakes at most this many NEW candidates (the
#: health loop's promotion budget is the real gate). Registered cap
#: (slice 27); 0 = intake every listed candidate.
_DISCOVERY_MAX_CANDIDATES = register_cap(
    "NM_TOOLS_WEB_DISCOVERY_MAX_CANDIDATES",
    48,
    area="tools",
    what="most new SearXNG discovery candidates intaken per run (0 = unlimited)",
)


def grown_search_engines(reg: Any) -> list[str]:
    """Chain names of the grown web-search engines (AA-54):
    registry sources the health loop promoted from discovery
    candidates (origin ``grown``, kind ``web-search``) that carry a
    usable search template.  Candidates serve nothing — only
    promoted sources appear here.  Sorted by domain for a stable
    pre-evidence order.  Never raises."""
    try:
        if reg is None:
            return []
        out: list[str] = []
        for desc in reg.by_kind("web-search"):
            if reg.origin_for(desc) != "grown":
                continue
            if not getattr(desc, "search_url_template", ""):
                continue
            out.append(_GROWN_ENGINE_PREFIX + desc.domain)
        return sorted(set(out))
    except Exception:  # noqa: BLE001
        return []


def _attach_engine_template(reg: Any, host: str) -> bool:
    """Give one pending web-search candidate the standard SearXNG
    search template, so the shared health loop probes the candidate
    through its REAL search endpoint (the #90 honest probe) and a
    promotion keeps the template the chain runs.  Idempotent;
    returns True when a template was set/changed.  Never raises."""
    try:
        import dataclasses

        template = f"https://{host}/search?q={{query}}&format=json"
        for cand in reg.candidates():
            if cand.domain == host \
                    and cand.search_url_template != template:
                # SourceDescriptor is frozen: the candidate is
                # REPLACED in the pending map (its key — nation,
                # language, domain — is template-independent).
                reg._candidates[cand.key] = dataclasses.replace(
                    cand, search_url_template=template)
                return True
        return False
    except Exception:  # noqa: BLE001
        return False


def discover_search_engines(reg: Any, client: Any = None) -> dict[str, Any]:
    """The web-search class's discovery intake (AA-54).

    Fetches the public SearXNG instance directory (searx.space) and
    intakes every listed public (https, normal-network) instance as
    an UNTRUSTED registry candidate (``note_candidate``, kinds
    ``web-search``) carrying the standard SearXNG search template.
    Candidates serve nothing: the shared health loop probes them
    through their real search endpoints and only verified instances
    promote to grown engines (see :func:`grown_search_engines`).
    Bounded per run; already-known hosts are re-noted (their
    templates re-attached) so a candidate persisted before its
    template still gets probed honestly.  Never raises."""
    summary: dict[str, Any] = {"listed": 0, "noted": 0, "attached": 0,
                               "skipped": 0, "error": ""}
    try:
        if reg is None:
            summary["error"] = "no source registry in reach"
            return summary
        http = client or HttpClient(timeout=20.0)
        response = http.get(SEARX_DIRECTORY_URL)
        text = getattr(response, "text", None)
        if text is None:
            body = getattr(response, "body", b"") or b""
            text = body.decode("utf-8", "replace") \
                if isinstance(body, bytes) else str(body)
        payload = json.loads(text)
        instances = payload.get("instances") or {}
        if not isinstance(instances, dict):
            summary["error"] = "directory payload has no instances map"
            return summary
        summary["listed"] = len(instances)
        noted = 0
        for url, meta in instances.items():
            if _DISCOVERY_MAX_CANDIDATES and noted >= _DISCOVERY_MAX_CANDIDATES:
                break
            try:
                parsed = urllib.parse.urlparse(str(url or ""))
                host = (parsed.hostname or "").lower()
                if parsed.scheme != "https" or not host \
                        or host.endswith(".onion") or "." not in host:
                    summary["skipped"] += 1
                    continue
                if isinstance(meta, dict) \
                        and meta.get("network_type") not in (None,
                                                             "normal"):
                    summary["skipped"] += 1
                    continue
                is_new = reg.note_candidate(
                    host, via="searx.space instance directory",
                    kinds=("web-search",))
                if _attach_engine_template(reg, host):
                    summary["attached"] += 1
                if is_new:
                    noted += 1
                    summary["noted"] += 1
            except Exception:  # noqa: BLE001 - one bad row never
                # sinks the intake
                summary["skipped"] += 1
        try:
            reg._persist()  # candidates + templates survive restarts
        except Exception as exc:  # noqa: BLE001 - persistence is an
            # enhancement; the intake itself already landed
            summary["persist_error"] = (
                f"{type(exc).__name__}: {exc}")[:120]
        return summary
    except Exception as exc:  # noqa: BLE001 - discovery reports,
        # never raises into a search
        summary["error"] = f"{type(exc).__name__}: {exc}"[:200]
        return summary


def _parse_searxng_json(markup: str) -> list[dict[str, str]]:
    """Parse a SearXNG JSON API response (the grown engines' shape)
    into the chain's result dicts.  Defensive by design: a non-JSON
    or result-less payload yields [] for that engine, never a
    crash."""
    try:
        payload = json.loads(markup or "")
    except (ValueError, TypeError):
        return []
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for hit in (payload.get("results") or [])[:20]:
        if not isinstance(hit, dict):
            continue
        url = str(hit.get("url") or "").strip()
        title = str(hit.get("title") or "").strip()
        if not url or url in seen:
            continue
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            continue
        seen.add(url)
        out.append({"url": url, "title": title,
                    "snippet": str(hit.get("content") or "")[:400]})
    return out


def ordered_search_engines(reg: Any,
                           engines: tuple[str, ...] | None = None) -> list[str]:
    """Outcome-aware engine order (Pass #90), through the registry's
    score/health semantics, mirroring the #88 resolver / #89 adapter
    ordering:

    * NO learned state anywhere in the chain → the list is returned
      untouched: day-one behaviour is :data:`_SEARCH_ENGINES`,
      byte-for-byte;
    * otherwise active engines sort by registry score (stable —
      ties keep chain order) and stood-down / disabled / dead
      engines are demoted to the end, in chain order: they leave
      the active ordering but are still tried last rather than
      pretending they do not exist.
    Never raises; a registry hiccup returns the chain as-is."""
    if engines is not None:
        pool = list(engines)
    else:
        # AA-54: the default chain is the seed engines PLUS the
        # grown engines the health loop promoted (learned order
        # applies to them identically — they carry descriptors and
        # outcome stats like any seed).  An explicit ``engines``
        # argument stays exactly as passed: the caller's roster.
        pool = list(_SEARCH_ENGINES)
        if reg is not None:
            for name in grown_search_engines(reg):
                if name not in pool:
                    pool.append(name)
    try:
        if reg is None:
            return pool
        items: list[tuple[str, Any]] = []
        evidence = False
        for engine in pool:
            desc = _engine_desc(reg, engine)
            items.append((engine, desc))
            if desc is None:
                continue
            st = reg.stats_for(desc)
            if st["ok"] or st["fail"] or st["no_result"] \
                    or st.get("blocked") or st.get("rate_limited") \
                    or not reg.is_active(desc):
                evidence = True
        if not evidence:
            return pool
        active = [it for it in items
                  if it[1] is None or reg.is_active(it[1])]
        inactive = [it for it in items
                    if it[1] is not None and not reg.is_active(it[1])]
        active.sort(key=lambda it: -reg.score(it[1])
                    if it[1] is not None else 0.0)
        return [e for e, _d in active] + [e for e, _d in inactive]
    except Exception:  # noqa: BLE001
        return pool


def _record_engine_outcome(reg: Any, engine: str, kind: str,
                           latency_s: float = 0.0,
                           error_class: str = "") -> None:
    """Record one chain attempt's outcome against its engine's
    registry source.  ``kind``: served | no_result | failure |
    blocked | rate_limited.  Best-effort; never raises — bookkeeping
    must never break a search."""
    try:
        if reg is None:
            return
        desc = _engine_desc(reg, engine)
        if desc is None:
            return
        if kind == "served":
            reg.record_outcome(desc, True, latency_s=latency_s)
        elif kind == "no_result":
            reg.record_no_result(desc)
        elif kind == "blocked":
            reg.record_blocked(desc, latency_s=latency_s)
        elif kind == "rate_limited":
            # recorded once — a 429 is a hard stop for this engine,
            # never a cue to retry, rotate or re-query around it
            reg.record_rate_limited(desc, latency_s=latency_s)
        else:
            reg.record_outcome(desc, False, latency_s=latency_s,
                               error_class=error_class or "site_error")
    except Exception:  # noqa: BLE001
        pass


def _engine_error_class(exc: BaseException) -> str:
    """The error class a chain transport exception earns: a timeout
    is its own class; anything else is a network failure."""
    msg = f"{type(exc).__name__}: {exc}".lower()
    if "timed out" in msg or "timeout" in msg:
        return "timeout"
    return "network_failure"


#: Host fragments that mark a link as the engine's own chrome, not a
#: result — the generic parser drops these.
_ENGINE_CHROME_HOSTS = (
    "duckduckgo.com", "lite.duckduckgo.com", "bing.com", "mojeek.com",
    "ecosia.org", "search.yahoo.com", "yahoo.com", "startpage.com",
    "yandex.com", "yandex.ru", "microsoft.com", "msn.com",
    "search.brave.com", "brave.com", "qwant.com",
)


#: Engines with a real recency parameter, by freshness code d|w|m|y.
_FRESHNESS_PARAMS = {
    "duckduckgo": lambda f: f"&df={f}",
    "duckduckgo-lite": lambda f: f"&df={f}",
    "brave": lambda f: f"&tf=p{f}",
    "bing": lambda f: "&qft=+filterui:age-lt" + {
        "d": "1440", "w": "10080", "m": "43200", "y": "525600"}[f],
}


def _engine_url(engine: str, encoded: str, freshness: str = "") -> str:
    url = {
        "duckduckgo": f"https://html.duckduckgo.com/html/?q={encoded}",
        "duckduckgo-lite": f"https://lite.duckduckgo.com/lite/?q={encoded}",
        "bing": f"https://www.bing.com/search?q={encoded}&count=10",
        "mojeek": f"https://www.mojeek.com/search?q={encoded}",
        "ecosia": f"https://www.ecosia.org/search?q={encoded}",
        "yahoo": f"https://search.yahoo.com/search?p={encoded}",
        "startpage": f"https://www.startpage.com/sp/search?query={encoded}",
        "yandex": f"https://yandex.com/search/?text={encoded}",
        "brave": f"https://search.brave.com/search?q={encoded}",
        "qwant": f"https://www.qwant.com/?q={encoded}&t=web",
    }[engine]
    if freshness in ("d", "w", "m", "y") and engine in _FRESHNESS_PARAMS:
        url += _FRESHNESS_PARAMS[engine](freshness)
    return url


def _engine_parser(engine: str) -> Any:
    return {
        "duckduckgo": _parse_results,
        "duckduckgo-lite": _parse_results,
        "bing": _parse_bing,
        "mojeek": _parse_mojeek,
        "ecosia": _parse_generic,
        "yahoo": _parse_generic,
        "startpage": _parse_generic,
        "yandex": _parse_generic,
        "brave": _parse_generic,
        "qwant": _parse_generic,
    }[engine]


def _grown_engine_url(reg: Any, engine: str, encoded: str) -> str:
    """The search URL for one grown engine: its registry
    descriptor's template (the standard SearXNG shape the discovery
    intake attached), formatted with the encoded query.  Raises
    ValueError when the engine has no usable template — the caller
    records that as this engine's failure, like any dead engine."""
    desc = _engine_desc(reg, engine)
    template = getattr(desc, "search_url_template", "") \
        if desc is not None else ""
    if not template:
        raise ValueError(
            f"grown engine {engine} has no search template")
    return template.format(query=encoded)


def _run_engines(client: Any, needle: str, *,
                 registry: Any = None,
                 engines: Any = None,
                 freshness: str = "") -> tuple[
        list[dict[str, str]], list[str], list[str]]:
    """Run ALL engines, merge results.  One engine failing or returning
    nothing never ends the search — the chain continues through all of
    them.  Returns (results, engines_with_results, engines_failed).

    Pass #90: when *registry* is given, every attempt records its
    outcome against the engine's registry source (served / no-result
    / failure with error class / blocked on a 403 bot wall /
    rate-limited on a 429 — recorded once, never retried), and the
    iteration order is *engines* when supplied, else the registry's
    learned order over the chain (day-one pin: no learned state →
    :data:`_SEARCH_ENGINES` byte-for-byte).  With no registry this
    is the pre-#90 function, exactly."""
    encoded = urllib.parse.quote_plus(needle)
    results: list[dict[str, str]] = []
    used: list[str] = []
    failed: list[str] = []
    order = list(engines) if engines is not None \
        else ordered_search_engines(registry)
    for engine in order:
        t0 = time.monotonic()
        try:
            # AA-54: a grown engine's URL comes from its registry
            # descriptor's template; seed engines from the table.
            url = _grown_engine_url(registry, engine, encoded) \
                if engine.startswith(_GROWN_ENGINE_PREFIX) \
                else _engine_url(engine, encoded, freshness)
            response = client.get(url)
        except Exception as exc:  # noqa: BLE001 - try the next engine
            _log.debug("search engine %s failed: %s", engine,
                       classify(exc).message)
            _record_engine_outcome(
                registry, engine, "failure", time.monotonic() - t0,
                error_class=_engine_error_class(exc))
            failed.append(engine)
            continue
        if not getattr(response, "ok", True):
            # An HTTP error status (403 bot wall, 429, 5xx) is a FAILED
            # engine, not "no results" — report it as one.  (Duck-typed
            # responses without an ``ok`` attribute are treated as OK.)
            status = int(getattr(response, "status", 0) or 0)
            _log.debug("search engine %s returned HTTP %s", engine,
                       getattr(response, "status", "?"))
            if status == 429:
                _record_engine_outcome(
                    registry, engine, "rate_limited", time.monotonic() - t0)
            elif status == 403:
                _record_engine_outcome(
                    registry, engine, "blocked", time.monotonic() - t0)
            else:
                _record_engine_outcome(
                    registry, engine, "failure", time.monotonic() - t0,
                    error_class=f"http_{status}" if status
                    else "site_error")
            failed.append(engine)
            continue
        try:
            parser = _parse_searxng_json \
                if engine.startswith(_GROWN_ENGINE_PREFIX) \
                else _engine_parser(engine)
            got = parser(response.text)
        except Exception as exc:  # noqa: BLE001 - a parser bug must not
            # kill the other engines
            _log.debug("search engine %s parser failed: %s", engine, exc)
            _record_engine_outcome(
                registry, engine, "failure", time.monotonic() - t0,
                error_class="malformed_response")
            failed.append(engine)
            continue
        if got:
            _record_engine_outcome(
                registry, engine, "served", time.monotonic() - t0)
            used.append(engine)
            results.extend(got)
        else:
            _record_engine_outcome(
                registry, engine, "no_result", time.monotonic() - t0)
            _log.debug("search engine %s returned no results", engine)
    return results, used, failed


#: Click-tracking parameters that never identify a page — stripped for
#: dedupe so the same link with different campaign tags still dedupes.
_TRACKING_PARAMS = frozenset({
    "utm", "fbclid", "gclid", "dclid", "gbraid", "wbraid", "msclkid",
    "mc_cid", "mc_eid", "igshid", "_ga",
})


def _normalize_url(url: str) -> str:
    """Canonical form for dedupe: scheme + lowercased host + bare path +
    identity-bearing query.

    Query parameters are part of a page's identity (``watch?v=AAA`` and
    ``watch?v=BBB`` are different pages), so they are kept — sorted, so
    parameter order still canonicalizes. Only click-tracking params
    (``utm_*``, ``fbclid``, …) and the fragment are dropped: they never
    change which page a URL names."""
    parsed = urllib.parse.urlparse(url.strip())
    path = parsed.path.rstrip("/") or "/"
    pairs = [
        (k, v) for k, v in urllib.parse.parse_qsl(parsed.query,
                                                  keep_blank_values=True)
        if not (k.lower().startswith("utm_") or k.lower() in _TRACKING_PARAMS)
    ]
    base = f"{parsed.scheme.lower()}://{parsed.netloc.lower()}{path}"
    if pairs:
        return f"{base}?{urllib.parse.urlencode(sorted(pairs))}"
    return base


def _dedupe_results(results: list[dict[str, str]]) -> list[dict[str, str]]:
    """Drop duplicate URLs (engine overlap), keeping first-seen order."""
    seen: set[str] = set()
    out: list[dict[str, str]] = []
    for item in results:
        key = _normalize_url(item["url"])
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def _parse_results(markup: str) -> list[dict[str, str]]:
    """Extract result links and snippets from DuckDuckGo's HTML."""
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for match in re.finditer(
        r'(?is)<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', markup
    ):
        href, title = match.group(1), html.unescape(_TAGS.sub("", match.group(2))).strip()
        url = _unwrap_ddg(href)
        if not url or url in seen:
            continue
        seen.add(url)
        out.append({"url": url, "title": title, "snippet": ""})
    if out:
        return out
    # Fallback shape: plain links outside the site's own navigation.
    for match in re.finditer(r'(?is)<a[^>]+rel="nofollow"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', markup):
        url = _unwrap_ddg(match.group(1))
        title = html.unescape(_TAGS.sub("", match.group(2))).strip()
        if url and url not in seen and title:
            seen.add(url)
            out.append({"url": url, "title": title, "snippet": ""})
    return out


def _parse_bing(markup: str) -> list[dict[str, str]]:
    """Extract results from Bing's HTML search page (``li.b_algo`` blocks)."""
    out: list[dict[str, str]] = []
    for block in re.finditer(r'(?is)<li\b[^>]*class="b_algo"[^>]*>(.*?)</li>', markup):
        inner = block.group(1)
        link = re.search(r'(?is)<h2>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', inner)
        if not link:
            continue
        href = html.unescape(link.group(1)).strip()
        title = html.unescape(_TAGS.sub("", link.group(2))).strip()
        if href.startswith("//"):
            href = "https:" + href
        parsed = urllib.parse.urlparse(href)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            continue
        # Bing wraps results in /ck/a click-tracking URLs — emit the
        # destination, never the tracker.
        href = unwrap_redirect_url(href)
        snippet = ""
        caption = re.search(r'(?is)<div\b[^>]*class="b_caption"[^>]*>(.*?)</div>', inner)
        if caption:
            snippet = html_to_text(caption.group(1))[:400]
        out.append({"url": href, "title": title, "snippet": snippet})
    return out


def _parse_ddg(markup: str) -> list[dict[str, str]]:
    """DuckDuckGo HTML endpoint parser (html.duckduckgo.com)."""
    return _parse_results(markup)


def _parse_lite(markup: str) -> list[dict[str, str]]:
    """DuckDuckGo lite endpoint parser (lite.duckduckgo.com).

    The lite page uses the ``rel="nofollow"`` plain-link shape, which the
    shared DDG parser already handles as its fallback."""
    return _parse_results(markup)


def _parse_mojeek(markup: str) -> list[dict[str, str]]:
    """Extract results from Mojeek's HTML search page."""
    out: list[dict[str, str]] = []
    for match in re.finditer(
        r'(?is)<a[^>]+class="title"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', markup
    ):
        href = html.unescape(match.group(1)).strip()
        title = html.unescape(_TAGS.sub("", match.group(2))).strip()
        if href.startswith("//"):
            href = "https:" + href
        parsed = urllib.parse.urlparse(href)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc or not title:
            continue
        out.append({"url": href, "title": title, "snippet": ""})
    return out


def _parse_generic(markup: str) -> list[dict[str, str]]:
    """Generic result parser for engines without a dedicated parser
    (Ecosia, Yahoo, Startpage, Yandex).

    Extracts outbound <a> links with real titles, dropping the engine's
    own chrome (nav, ads, search-internal links) by host.  Defensive by
    design: an engine that changes markup yields [] for that engine,
    never a crash, and the other engines still contribute.
    """
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for match in re.finditer(
        r'(?is)<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', markup or ""
    ):
        href = html.unescape(match.group(1)).strip()
        title = html.unescape(_TAGS.sub("", match.group(2))).strip()
        title = re.sub(r"\s+", " ", title)
        if href.startswith("//"):
            href = "https:" + href
        if href.startswith("/"):
            continue  # relative link — engine-internal, not a result
        parsed = urllib.parse.urlparse(href)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            continue
        # Unwrap first: the chrome test below judges the DESTINATION's
        # host, not the tracker's — a wrapped result is a result.
        href = unwrap_redirect_url(href)
        parsed = urllib.parse.urlparse(href)
        host = parsed.netloc.lower()
        if any(chrome in host for chrome in _ENGINE_CHROME_HOSTS):
            continue
        if len(title) < 10 or len(title) > 300:
            continue
        if href in seen:
            continue
        seen.add(href)
        out.append({"url": href, "title": title, "snippet": ""})
        if len(out) >= 20:
            break
    return out


def _unwrap_ddg(href: str) -> str:
    """DuckDuckGo wraps outbound links in a redirect; pull the real URL out."""
    if not href:
        return ""
    if href.startswith("//"):
        href = "https:" + href
    parsed = urllib.parse.urlparse(href)
    if "duckduckgo.com" in parsed.netloc and parsed.path.startswith("/l/"):
        target = urllib.parse.parse_qs(parsed.query).get("uddg", [""])[0]
        return target
    return href if parsed.scheme in {"http", "https"} else ""
