"""Minimal HTTP client on ``urllib``.

Lives in the kernel because providers (L3), tools (L4), and social (L4) all need
it, and a shared dependency must sit below all of them. Stdlib-only: no requests,
no httpx, so it works on Termux with nothing installed.

It adds exactly what the raw stdlib is missing and nothing else: timeouts that
actually apply, automatic redirect handling with a bound, JSON helpers, streaming
downloads with resume, and multipart uploads.

TLS: verified requests use an explicit CA bundle — an explicitly set
``SSL_CERT_FILE`` wins, otherwise certifi's bundle, otherwise the platform
default store — so hosts with a missing/stale system CA store (Windows
Server) still verify. Verification is never disabled on the verified path.
"""

from __future__ import annotations

import gzip
import http.client
import ipaddress
import json
import mimetypes
import os
import re
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zlib
from contextlib import ExitStack, contextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO, Callable, Iterator, Mapping, Sequence

from .errors import NoMoralsError, ProviderError, RateLimited, TimeoutError_, classify
from .limits import register_cap
from .logging_setup import get_logger
from .progress import observe as _observe_progress


def _observe_bytes(total_bytes: int) -> None:
    """Report the HTTP organ's byte position to the progress ledger.

    The byte offset is the monotonic position: bytes flowed through
    this client.  A no-op when the thread has no active observation.
    Never raises: observation must not break the request.
    """
    with suppress(Exception):  # noqa: BLE001 - observation is best-effort
        _observe_progress("bytes", int(total_bytes))

__all__ = ["HttpClient", "HttpResponse", "HttpStream", "RequestError",
           "download", "is_loopback_url", "proxy_for_url",
           "stream_post_lines", "tls_cafile", "unwrap_redirect_url",
           "url_filename", "validate_public_url"]

_log = get_logger(__name__)

def _multipart_param(value: object, fallback: str,
                     *, basename: bool = False) -> str:
    """One quoted Content-Disposition parameter, injection-safe.

    A quote, backslash or control (CRLF above all) in a field
    name or filename would break out of the quoted parameter
    and inject extra part headers or a whole extra form part,
    so those dash; a filename is basename-only so a path never
    rides through. Ordinary names, non-ASCII included, and the
    extension survive untouched.
    """
    text = str(value or "")
    if basename:
        text = text.replace("\\", "/").rsplit("/", 1)[-1]
        text = text.replace(":", "-")
    text = re.sub(r'["\\\x00-\x1f\x7f]', "-", text).strip()
    if not text.strip(".- "):
        return fallback
    return text


_MIME_RE = re.compile(
    r"^[A-Za-z0-9!#$&^_.+\-]+/[A-Za-z0-9!#$&^_.+\-]+"
    r"(?:\s*;\s*[A-Za-z0-9!#$&^_.+\-]+="
    r"(?:[A-Za-z0-9!#$&^_.+\-]+|\"[^\"\x00-\x1f\x7f]*\"))*$")


def _multipart_mime(value: object, filename: str) -> str:
    """A part Content-Type that cannot inject a header line."""
    text = str(value or "").strip()
    if _MIME_RE.match(text):
        return text
    return (mimetypes.guess_type(filename)[0]
            or "application/octet-stream")


DEFAULT_UA = "NoMoralsCore/0.1 (+https://github.com/Oluwacutyp/No-morals-ai)"
#: No hard cap by default: 0 means unlimited. A caller may opt in to a
#: cap per client via max_body_bytes / max_decompressed_bytes (0 = no
#: cap). Previously (H-22) these defaulted to 10 MiB / 50 MiB.
#: ``NM_CORE_HTTP_MAX_BODY_BYTES`` / ``NM_CORE_HTTP_MAX_DECOMPRESSED_BYTES``.
DEFAULT_MAX_BODY_BYTES = register_cap(
    "NM_CORE_HTTP_MAX_BODY_BYTES", 0, area="core",
    what="most response body bytes one HTTP client call may read")
DEFAULT_MAX_DECOMPRESSED_BYTES = register_cap(
    "NM_CORE_HTTP_MAX_DECOMPRESSED_BYTES", 0, area="core",
    what="most decompressed bytes one HTTP client call may produce")


# ── Retired endpoint registry ─────────────────────────────────────────
# APIs that training knowledge still suggests but no longer exist. Matched
# by (host, path-prefix); the request is rejected BEFORE any network I/O
# with redirect guidance, instead of dying on a cryptic DNS/HTTP error.
# Add entries here as dead endpoints are discovered — never silently drop.
DEAD_ENDPOINTS: tuple[tuple[str, str, str], ...] = (
    # CoinDesk v1 price API was retired; the host no longer serves it.
    ("api.coindesk.com", "/v1/bpi/",
     "CoinDesk v1 price API is retired. Use the finance_price tool "
     "(Binance → CoinGecko fallback chain) for crypto prices."),
)


def _check_dead_endpoint(url: str) -> None:
    """Reject known-retired API endpoints with redirect guidance."""
    try:
        parts = urllib.parse.urlparse(url)
        host = (parts.hostname or "").lower()
        path = parts.path or "/"
    except Exception:  # noqa: BLE001 - unparseable; SSRF guard handles it
        return
    for dead_host, dead_prefix, guidance in DEAD_ENDPOINTS:
        if host == dead_host and path.startswith(dead_prefix):
            raise RequestError(
                f"Retired endpoint {host}{dead_prefix}* — {guidance}")
    return None


class RequestError(ProviderError):
    code = "http.request"


def _size_cap_error(cap: int, what: str = "response body") -> RequestError:
    """The one named size-cap refusal (``error_code="size_cap"``), so
    callers branch on the code, never on the message text."""
    return RequestError(
        f"{what} exceeds {cap}-byte cap",
        details={"error_code": "size_cap", "cap_bytes": int(cap)})


def _ssrf_error(message: str) -> NoMoralsError:
    return NoMoralsError(message, details={"error_code": "ssrf_block"})


def _redacted_url_for_error(url: object) -> str:
    """URL safe to echo in an ssrf_block message.

    Signed/tokenised fetch URLs carry credentials in the query
    string (and sometimes userinfo/fragment); a refusal message
    lands in logs and on the user surface, so it must never echo
    them.  For http/https, scheme/authority/path stay — enough
    to identify what was refused — with query/fragment/userinfo
    dropped and the redaction named when a query was present.
    Other schemes are named only: an opaque payload (``data:``)
    is not echoed at all.  String surgery, no parsing: the
    unparseable-URL leg calls this too, and it must not raise.
    """
    text = str(url or "")
    had_query = "?" in text.split("#", 1)[0]
    cut = text.split("#", 1)[0].split("?", 1)[0]
    scheme, sep, rest = cut.partition(":")
    if sep and scheme.lower() not in ("http", "https"):
        return f"{scheme.lower()}:<redacted>"
    if rest.startswith("//"):
        authority, slash, path = rest[2:].partition("/")
        if "@" in authority:
            authority = authority.rsplit("@", 1)[1]
        cut = f"{scheme.lower()}://{authority}{slash}{path}"
    return (cut or "<empty url>") + ("?<redacted>" if had_query else "")


def _check_ssrf_url(url: str, allow_private_ips: bool) -> str | None:
    """Reject URLs resolving to private/loopback/link-local addresses.

    Returns the checked IP to dial (H-4: connect to the checked IP,
    like egress — no second resolution, no DNS-rebinding window), or
    None when the host could not be resolved here (the request will
    raise the real DNS error). When allow_private_ips is set, the
    host is still resolved and the IP returned for dialing.
    """
    try:
        host = urllib.parse.urlparse(url).hostname or ""
    except Exception as exc:
        raise _ssrf_error(f"SSRF block: unparseable URL {_redacted_url_for_error(url)!r}") from exc
    if not host:
        raise _ssrf_error(f"SSRF block: empty hostname in {_redacted_url_for_error(url)!r}")
    if not allow_private_ips and (
            host.lower() == "localhost"
            or host.lower().endswith(".localhost")):
        # Loopback by name, refused without trusting DNS to say so
        # (a resolver that cannot resolve localhost must not wave
        # it through as "unknown, therefore public").
        raise _ssrf_error(f"SSRF block: loopback hostname {host!r}")
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        try:
            infos = socket.getaddrinfo(host, None, family=socket.AF_UNSPEC)
        except socket.gaierror:
            return None
        checked: str | None = None
        for _fam, _, _, _, sockaddr in infos:
            try:
                addr = ipaddress.ip_address(sockaddr[0])
            except ValueError:
                continue
            if checked is None:
                checked = sockaddr[0]
            if not allow_private_ips and (addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_multicast or addr.is_reserved):
                raise _ssrf_error(
                    f"SSRF block: {host} resolves to private address {addr}")
        return checked
    if not allow_private_ips and (addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_multicast or addr.is_reserved):
        raise _ssrf_error(f"SSRF block: private address {addr} in {_redacted_url_for_error(url)!r}")
    return str(addr)


def validate_public_url(url: str, *,
                        allow_private_ips: bool = False) -> str:
    """SSRF-validate *url* without fetching it; return it unchanged.

    The pre-check for fetchers core cannot guard from inside (the
    yt-dlp rungs): scheme must be http/https, a host must be present,
    and every address the host resolves to must be public (private /
    loopback / link-local / multicast / reserved refused with
    ``error_code="ssrf_block"``) unless *allow_private_ips* is set
    explicitly.  No fetch is made.

    Residual, named: this validates the initial URL at check time.
    A fetcher that re-resolves the name, follows its own redirects,
    or discovers further URLs internally is not guarded by this call
    — only core's own request/open_stream path dials the checked IP
    and re-checks every redirect hop.
    """
    text = str(url or "")
    try:
        parts = urllib.parse.urlparse(text)
    except Exception as exc:
        raise _ssrf_error(f"SSRF block: unparseable URL {_redacted_url_for_error(text)!r}") from exc
    if parts.scheme.lower() not in ("http", "https"):
        raise _ssrf_error(
            f"SSRF block: scheme {parts.scheme!r} is not http/https "
            f"in {_redacted_url_for_error(text)!r}")
    if not parts.hostname:
        raise _ssrf_error(f"SSRF block: empty hostname in {_redacted_url_for_error(text)!r}")
    _check_ssrf_url(text, allow_private_ips)
    return text


class ProxyExhaustedError(RequestError):
    """Named refusal: a proxy was required but none is available.

    Raised (never a silent direct fallback) when rotation is on in
    fail-closed mode and the pool is empty or every proxy is cooling
    down, or when an ``HttpClient(require_proxy=True)`` has no proxy
    at all — no rotation configured, no explicit proxy, no default.
    ``reason_code`` names which of the two it was:
    ``pool_exhausted`` (rotation on, pool dead/empty) or
    ``no_proxy_configured`` (rotation off, nothing configured).
    Retryable: a cooling proxy revives on its own, and a refresh
    rebuilds the pool.
    """

    code = "http.proxy_exhausted"

    def __init__(self, message: str, *, reason_code: str = "") -> None:
        super().__init__(message)
        self.reason_code = reason_code


@dataclass
class HttpResponse:
    status: int
    body: bytes
    headers: dict[str, str] = field(default_factory=dict)
    url: str = ""

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

    @property
    def text(self) -> str:
        # Respect the charset from Content-Type if present; fall back to
        # UTF-8. Only use errors="replace" as a last resort — silent
        # replacement corrupts non-UTF-8 responses (e.g. OpenRouter).
        charset = "utf-8"
        ctype = self.headers.get("content-type", "")
        if "charset=" in ctype:
            charset = ctype.split("charset=")[-1].split(";")[0].strip().strip('"')
        try:
            return self.body.decode(charset, errors="strict")
        except (UnicodeDecodeError, LookupError):
            _log.warning("http: response not decodable as %s, using replace", charset)
            return self.body.decode(charset, errors="replace")

    def json(self) -> Any:
        from .intake import IntakeRefused, guard_intake
        try:
            guard_intake(self.body, source="http_json")
        except IntakeRefused as exc:
            raise RequestError(str(exc),
                               details={"intake": exc.verdict.to_dict()}) from exc
        try:
            return json.loads(self.text)
        except json.JSONDecodeError as exc:
            raise RequestError(
                f"response was not valid JSON: {exc}",
                details={"body_head": self.text[:200]},
            ) from exc

    @property
    def content_type(self) -> str:
        return self.headers.get("content-type", "")

    def raise_for_status(self) -> "HttpResponse":
        if self.ok:
            return self
        raise http_error(self.status, self.text, self.url, self.headers)


@dataclass
class _OpenedResponse:
    """One final (post-redirect) raw response plus its routing facts."""
    raw: Any
    status: int
    headers: dict[str, str]
    url: str
    effective_proxy: str = ""
    fetch_start: float = 0.0


class HttpStream:
    """A guarded streaming response: metadata first, then chunks.

    Returned by :meth:`HttpClient.open_stream`; use as a context
    manager.  Entering performs the request (SSRF check, manual
    redirects with per-hop re-check, proxy chain, checked-IP
    dialing — the exact :meth:`HttpClient.request` path) and exposes
    ``status`` / ``headers`` (lower-cased keys) / ``url`` (final URL
    after redirects) BEFORE any body byte is read, so a caller can
    judge 206-vs-200 / Content-Range before writing anything.
    Iterating yields body chunks in bounded pieces; a named cap
    (``error_code="size_cap"``) aborts during iteration — the chunk
    that crosses the cap is yielded only up to the cap, never past
    it, and the next pull raises.  Leaving the context early closes
    the response; unread bytes are simply not fetched.
    """

    def __init__(self, client: HttpClient, method: str, url: str, *,
                 data: bytes | None = None,
                 headers: Mapping[str, str] | None = None,
                 timeout: float | None = None,
                 max_bytes: int = 0,
                 chunk_bytes: int = 256 * 1024) -> None:
        self._client = client
        self._method = method
        self._url = url
        self._data = data
        self._headers = headers
        self._timeout = timeout
        # Effective cap: the smallest positive of the per-call cap and
        # the client's own max_body_bytes; 0 = unlimited (H-22).
        caps = [int(c) for c in (max_bytes, client.max_body_bytes) if c]
        self._cap = min(caps) if caps else 0
        self._chunk_bytes = max(1, int(chunk_bytes))
        self.status: int = 0
        self.headers: dict[str, str] = {}
        self.url: str = ""
        self._opened: _OpenedResponse | None = None
        self._stack: ExitStack | None = None
        self._yielded = 0
        self._cap_pending = False
        self._exhausted = False

    def __enter__(self) -> HttpStream:
        self._stack = ExitStack()
        try:
            opened = self._stack.enter_context(
                self._client._open_response(
                    self._method, self._url, data=self._data,
                    headers=self._headers, timeout=self._timeout,
                    force_accept_encoding=(
                        None if self._headers and any(
                            k.lower() == "accept-encoding"
                            for k in self._headers) else "identity")))
        except BaseException:
            self._stack.close()
            self._stack = None
            raise
        self._opened = opened
        self.status = opened.status
        self.headers = opened.headers
        self.url = opened.url
        return self

    def __exit__(self, *exc: Any) -> bool:
        stack, self._stack = self._stack, None
        if stack is None:
            return False
        # Propagate the caller's exception into the open path so
        # transport failures during iteration map exactly as
        # request() maps them; a clean exit just closes.
        return bool(stack.__exit__(*exc))

    def close(self) -> None:
        self.__exit__(None, None, None)

    def __iter__(self) -> Iterator[bytes]:
        if self._opened is None:
            raise RequestError(
                "HttpStream iterated before entering its context")
        raw = self._opened.raw
        while True:
            if self._cap_pending:
                self._cap_pending = False
                raise _size_cap_error(self._cap)
            chunk = raw.read(self._chunk_bytes)
            if not chunk:
                self._exhausted = True
                if self._opened.effective_proxy:
                    _report_proxy_success(
                        self._opened.effective_proxy,
                        (time.monotonic()
                         - self._opened.fetch_start) * 1000.0)
                return
            if self._cap and self._yielded + len(chunk) > self._cap:
                keep = self._cap - self._yielded
                self._cap_pending = True
                if keep > 0:
                    piece = chunk[:keep]
                    self._yielded += len(piece)
                    self._client.stats["bytes"] += len(piece)
                    _observe_bytes(self._client.stats["bytes"])
                    yield piece
                continue
            self._yielded += len(chunk)
            self._client.stats["bytes"] += len(chunk)
            _observe_bytes(self._client.stats["bytes"])
            yield chunk


def _error_snippet(body: str) -> str:
    """The server's own reason, if it gave one.

    OpenAI-shaped error JSON ({"error": {"message": ...}}) is unwrapped;
    otherwise the raw body trimmed. Empty/HTML bodies stay empty so the
    message never ends in a dangling dash."""
    body = (body or "").strip()
    if not body or body[0] == "<":
        return ""
    if body[0] == "{":
        try:
            import json

            data = json.loads(body)
            message = ((data.get("error") or {}).get("message")
                       if isinstance(data.get("error"), dict)
                       else data.get("error")) or ""
            if message:
                return str(message)[:200]
        except (ValueError, TypeError):  # noqa: E103 - falls through to raw body
            pass
    return body[:200]


def _safe_detail(body: str, limit: int = 500) -> str:
    """Make an error detail from a response body that may be binary.

    Response bodies are decoded with ``errors="replace"``, so a gzip or
    other binary body shows up as mojibake: U+FFFD replacement characters
    mixed with printable garbage. Quoting that corrupts logs and
    terminals, so detect it (a text body has essentially no U+FFFD) and
    say so instead of dumping it.
    """
    text = body or ""
    if text:
        fffd = text.count("�")
        if fffd / len(text) > 0.03:
            return "<non-text (likely compressed) response body>"
    text = "".join(
        ch if (ch.isprintable() or ch in " \t\n\r") else ""
        for ch in text
    )
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > limit:
        text = text[:limit].rstrip() + "…"
    return text or "<no readable error detail>"


def _parse_retry_after(headers: Mapping[str, str] | None) -> float:
    """Seconds to wait per the server's rate-limit headers.

    Reads ``Retry-After`` (delay-seconds or HTTP-date) and the common
    ``X-RateLimit-Reset`` epoch variants. Falls back to 1.0s when nothing
    usable is present. Header names are matched case-insensitively so
    both plain dicts and ``http.client.HTTPMessage`` work.
    """
    if not headers:
        return 1.0
    lowered: dict[str, str] = {}
    try:
        items = headers.items()  # type: ignore[union-attr]
    except AttributeError:
        items = []
    for k, v in items:
        lowered[str(k).lower()] = str(v).strip()

    def _get(*names: str) -> str:
        for name in names:
            val = lowered.get(name, "")
            if val:
                return val
        return ""

    raw = _get("retry-after")
    if raw:
        try:
            return max(0.0, float(raw))
        except ValueError:
            _log.debug("retry-after %r is not seconds; trying HTTP date", raw)
        try:
            from datetime import datetime, timezone
            from email.utils import parsedate_to_datetime
            reset = parsedate_to_datetime(raw)
            if reset.tzinfo is None:
                reset = reset.replace(tzinfo=timezone.utc)
            delta = (reset - datetime.now(timezone.utc)).total_seconds()
            return max(0.0, min(delta, 3600.0))
        except Exception:  # noqa: BLE001 - unparsable date, fall through
            pass
    for name in ("x-ratelimit-reset", "ratelimit-reset",
                 "x-rate-limit-reset"):
        raw = _get(name)
        if raw:
            try:
                delta = float(raw) - time.time()
            except ValueError:
                continue
            if delta > 0:
                return min(delta, 3600.0)
    return 1.0


#: Telegram Bot API URLs embed the token in the path: bot<id>:<secret>.
#: Error messages carry the URL, so every message built from a URL must
#: pass through this first — otherwise the token leaks into logs, error
#: journals, and CLI output. (Mirrors the logging redactor pattern; this
#: module must not import logging_setup.)
_BOT_TOKEN_RE = re.compile(r"bot(\d+):[A-Za-z0-9_\-]{20,}")


def _redact_url(url: str) -> str:
    """Scrub a Telegram bot token out of a URL (``bot<id>:***``)."""
    if not url:
        return url
    return _BOT_TOKEN_RE.sub(r"bot\1:***", url)


def http_error(status: int, body: str, url: str = "",
               headers: Mapping[str, str] | None = None) -> NoMoralsError:
    """Map an HTTP status onto the framework error hierarchy.

    Every mapped error carries ``details["http_status"]`` so callers can
    branch on the status *machine-readably* (auth vs not-found vs
    rate-limit) instead of regexing the message.  :func:`classify` passes
    these errors through unchanged, so the status survives into providers.
    """
    detail = _safe_detail(body)
    url = _redact_url(url)
    if status == 429:
        retry_after = _parse_retry_after(headers)
        return RateLimited(f"429 from {url}: {detail}",
                           retry_after=retry_after,
                           details={"http_status": 429})
    if status in {401, 403}:
        # Auth is terminal for this key: never retried, never healed by
        # swapping models — a different model won't fix a bad key.
        return ProviderError(f"{status} unauthorized for {url}: {detail}",
                             retryable=False,
                             details={"http_status": status})
    if status == 404:
        # a 404 without the server's reason is unactionable — "model not
        # found: <retired-id>" is exactly what tells the owner to fix config
        why = _error_snippet(body)
        return ProviderError(
            f"404 not found: {url}" + (f" — {why}" if why else ""),
            retryable=False,
            details={"http_status": 404})
    if status in {408, 425} or status >= 500:
        # 503 included: the server is down or overloaded — back off and retry.
        return ProviderError(f"{status} from {url}: {detail}",
                             retryable=True,
                             details={"http_status": status})
    return ProviderError(f"HTTP {status} from {url}: {detail}",
                         retryable=False,
                         details={"http_status": status})


def _certifi_cafile() -> str | None:
    """certifi's CA bundle path, or None when certifi is unavailable.

    certifi ships Mozilla's CA bundle. On hosts where the system OpenSSL
    store is missing or stale (notably Windows Server), the system store
    fails verification with ``CERTIFICATE_VERIFY_FAILED`` even though the
    server's chain is fine — certifi is the maintained fallback.
    """
    try:
        import certifi
    except ImportError:
        return None
    try:
        path = certifi.where()
    except Exception:  # noqa: BLE001 - broken certifi install: fall back
        return None
    return path if path and os.path.isfile(path) else None


def tls_cafile() -> str | None:
    """The CA bundle verified requests in this process use.

    Precedence: an explicitly set, existing ``SSL_CERT_FILE`` wins (the
    operator's choice); otherwise certifi's bundle; None means "the
    platform default store" (``ssl.create_default_context()`` with no
    cafile). Never returns a path that does not exist.
    """
    env = os.environ.get("SSL_CERT_FILE", "")
    if env and os.path.isfile(env):
        return env
    return _certifi_cafile()


#: One verifying TLS context per CA bundle, built once per process.
#: ``ssl.create_default_context()`` with no cafile enumerates the
#: platform certificate store — on Windows Server that enumeration
#: costs seconds per call (the 2026-11-14 trading-pipeline timeout:
#: every market-data fetch built a fresh HttpClient, and every
#: HttpClient built a fresh context, so one tick paid the store
#: enumeration 7+ times). An SSLContext is only ever read after
#: creation (urllib wraps sockets from it; nothing mutates it), so
#: sharing one per cafile is safe. Keyed by cafile: a client with an
#: explicit bundle never shares with the platform-default one.
_TLS_CONTEXT_CACHE: dict[str | None, ssl.SSLContext] = {}
_TLS_CONTEXT_LOCK = threading.Lock()


def _build_tls_context(cafile: str | None) -> "ssl.SSLContext":
    """A verifying client TLS context for ``cafile`` (or the platform
    default when ``cafile`` is None). Verification is always on — there
    is no path here that disables it (H-21: verify_tls=False / CERT_NONE
    was removed; pin a cert with tls_fingerprint instead).

    Cached per cafile: the first build still pays the store
    enumeration, every later build reuses the context.
    """
    with _TLS_CONTEXT_LOCK:
        ctx = _TLS_CONTEXT_CACHE.get(cafile)
        if ctx is None:
            ctx = ssl.create_default_context(cafile=cafile)
            _TLS_CONTEXT_CACHE[cafile] = ctx
        return ctx


def is_loopback_url(url: str) -> bool:
    """True for ``localhost``, ``127.0.0.0/8`` and ``::1`` hosts.
    Nothing else, and no name resolution — only an address proven
    to be this machine is exempt from the environment's proxy."""
    host = (urllib.parse.urlsplit(str(url)).hostname or "").lower()
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def proxy_for_url(url: str) -> str:
    """The proxy setting for one target URL, decided from the
    address: loopback takes NO proxy whatever the environment says
    (local model traffic must never leave the computer); hosted
    targets keep the process-wide default, else the
    ``HTTPS_PROXY``/``HTTP_PROXY`` variables, else direct."""
    if is_loopback_url(url):
        return ""
    return (get_default_proxy()
            or os.environ.get("HTTPS_PROXY")
            or os.environ.get("HTTP_PROXY") or "")


def stream_post_lines(url: str, payload: Mapping[str, Any], *,
                      headers: Mapping[str, str] | None = None,
                      timeout: float = 120.0):
    """POST JSON and yield response lines as they arrive (SSE/NDJSON).

    The one streaming transport: shared verifying TLS context plus
    :func:`proxy_for_url` (loopback never proxied). Lives in core
    so L3 providers and L4 craftlibs share it without an upward
    import. Transport errors propagate as ``urllib.error``
    exceptions for the caller to classify; nothing is swallowed
    or retried here."""
    body = json.dumps(dict(payload)).encode("utf-8")
    request = urllib.request.Request(url, data=body, method="POST")
    request.add_header("Content-Type", "application/json")
    request.add_header("Accept", "text/event-stream, application/x-ndjson")
    for key, value in (headers or {}).items():
        request.add_header(key, value)
    proxy = proxy_for_url(url)
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler(
            {"http": proxy, "https": proxy} if proxy else {}),
        urllib.request.HTTPSHandler(
            context=_build_tls_context(tls_cafile())),
    )
    with opener.open(request, timeout=timeout) as response:
        for raw in response:
            yield raw.decode("utf-8", "replace").rstrip("\r\n")


class HttpClient:
    """Small, predictable HTTP client."""

    def __init__(
        self,
        *,
        timeout: float = 30.0,
        user_agent: str = DEFAULT_UA,
        headers: Mapping[str, str] | None = None,
        max_redirects: int = 5,
        verify_tls: bool = True,
        proxy_url: str = "",
        allow_private_ips: bool = False,
        force_direct: bool = False,
        require_proxy: bool = False,
        # H-21: pin a self-signed/local service's cert instead of
        # disabling verification. tls_fingerprint: hex SHA-256 of the
        # DER cert, or "sha256/<base64>" SPKI pin (needs cryptography).
        # Caps — 0 = no cap, which is the default; a caller may opt in
        # to a finite cap per client.
        tls_fingerprint: str = "",
        max_body_bytes: int = DEFAULT_MAX_BODY_BYTES,
        max_decompressed_bytes: int = DEFAULT_MAX_DECOMPRESSED_BYTES,
    ) -> None:
        if not verify_tls:
            # H-21: verify_tls=False / CERT_NONE is removed. For a
            # self-signed local service, pass tls_fingerprint= (the
            # expected cert SHA-256) instead of disabling verification.
            raise ValueError(
                "HttpClient(verify_tls=False) is removed — TLS "
                "verification cannot be disabled; for a self-signed "
                "local service pass tls_fingerprint=<sha256 hex> to pin "
                "its certificate instead")
        self.tls_fingerprint = (tls_fingerprint or "").strip()
        self.max_body_bytes = int(max_body_bytes)
        self.max_decompressed_bytes = int(max_decompressed_bytes)
        self.timeout = timeout
        self._headers: dict[str, str] = {"User-Agent": user_agent,
                                         **dict(headers or {})}
        #: ``headers`` is the same store as ``_headers`` — the public
        #: alias the request path and existing callers already use.
        self.headers = self._headers
        self.cookies: dict[str, str] = {}
        self.max_redirects = max_redirects
        self.verify_tls = True
        self.proxy_url = proxy_url
        #: When False (default), requests to private/loopback/link-local IPs
        #: are rejected — SSRF protection. Set True only for explicitly
        #: internal tooling that needs loopback access.
        self.allow_private_ips = allow_private_ips
        #: When True, no proxy is used for any request, whatever the
        #: explicit proxy, the rotation resolver or the process-wide
        #: default says. The ai-http loopback rule: loopback traffic
        #: is cleartext the consent architecture promises never leaves
        #: the computer.
        self.force_direct = force_direct
        #: When True, a request with no proxy to go through FAILS with
        #: ProxyExhaustedError instead of going direct — the fail-closed
        #: half of rotation. Off by default: rotation is config-gated,
        #: and an unconfigured client goes direct, named as direct.
        #: A resolver raising ProxyExhaustedError (rotation on,
        #: fail-closed, pool exhausted) propagates whatever this is.
        self.require_proxy = require_proxy
        self.stats = {"requests": 0, "errors": 0, "bytes": 0}
        # Verifying TLS context, built once: an explicit SSL_CERT_FILE
        # wins, else certifi's bundle, else the platform default store.
        self.tls_cafile: str | None = tls_cafile()
        self._tls_context = _build_tls_context(self.tls_cafile)

    @property
    def user_agent(self) -> str:
        return self._headers.get("User-Agent", "")

    @user_agent.setter
    def user_agent(self, value: str) -> None:
        self._headers["User-Agent"] = value

    def cookie_dict(self) -> list[tuple[str, str]]:
        """(name, value) pairs — httpx jar semantics without the dependency."""
        jar = getattr(self, "cookies", None)
        if hasattr(jar, "items"):
            return list(jar.items())
        if hasattr(jar, "jar"):
            return [(c.name, c.value) for c in jar.jar]
        return []

    def set_cookie(self, name: str, value: str) -> None:
        jar = getattr(self, "cookies", None)
        if hasattr(jar, "__setitem__"):
            jar[name] = value

    def _store_response_cookies(self, headers: Any) -> None:
        """Fold Set-Cookie headers into the jar (name=value before ';')."""
        try:
            raw_cookies = headers.get_all("Set-Cookie") or []
        except Exception:  # noqa: BLE001 - cookie storage must not break a fetch
            return
        for raw_cookie in raw_cookies:
            pair = raw_cookie.split(";", 1)[0].strip()
            if "=" in pair:
                name, value = pair.split("=", 1)
                self.cookies[name.strip()] = value.strip()

    def _effective_proxy(self, target: str) -> str:
        """Which proxy (if any) this request goes through.

        Precedence: the client's explicit ``proxy_url`` → the
        registered rotation resolver (called WITH the target URL so
        per-domain affinity applies; zero-arg resolvers still work) →
        the process-wide default (``proxy_set``).

        A resolver raising :class:`ProxyExhaustedError` (rotation on,
        fail-closed, pool exhausted) is NOT swallowed into a direct
        fallback — the named refusal propagates to the caller.
        Any other resolver failure still goes direct (a broken
        resolver must not wedge every request); that path is
        debug-logged, and a ``require_proxy`` client refuses it
        explicitly in :meth:`request`.
        """
        if self.force_direct:
            return ""
        if self.proxy_url:
            return self.proxy_url
        resolver = get_proxy_resolver()
        if resolver is not None:
            try:
                try:
                    return resolver(target) or ""
                except TypeError:
                    return resolver() or ""
            except ProxyExhaustedError:
                raise
            except Exception:  # noqa: BLE001 - a broken resolver = direct
                _log.debug("proxy resolver raised; going direct",
                           exc_info=True)
        return get_default_proxy()

    def _check_ssrf(self, url: str) -> str | None:
        """Reject URLs resolving to private/loopback/link-local
        addresses; see :func:`_check_ssrf_url` (the one SSRF
        implementation, shared with :func:`validate_public_url`)."""
        return _check_ssrf_url(url, self.allow_private_ips)

    # ── core ─────────────────────────────────────────────────────────────────
    @contextmanager
    def _open_response(
        self,
        method: str,
        url: str,
        *,
        data: bytes | None = None,
        headers: Mapping[str, str] | None = None,
        params: Mapping[str, Any] | None = None,
        timeout: float | None = None,
        force_accept_encoding: str | None = None,
    ) -> Iterator[_OpenedResponse]:
        """Open *url* through the guarded path and yield the final
        response.  The ONE transport both :meth:`request` and
        :meth:`open_stream` ride: manual redirects (auto-redirects
        disabled via _NoRedirectHandler) with a per-hop SSRF re-check,
        the redirect budget enforced against ``self.max_redirects``,
        direct connections dialing the checked IP (no DNS-rebinding
        window), and the proxy chain honoured (proxied hops keep the
        per-hop SSRF re-check; the proxy itself resolves).  Caller
        headers — Range included — are re-sent on redirect hops,
        except Cookie/Authorization, which are dropped when the hop
        crosses to a different host (yt-dlp phase 2: extractor
        http_headers must never leak to a redirect target);
        the status/headers yielded are the final hop's, which is
        what the caller judges.  Transport failures map onto the
        framework errors exactly as request() always mapped them,
        including failures raised while the caller reads the body.
        """
        target = url
        if params:
            separator = "&" if urllib.parse.urlparse(url).query else "?"
            target = f"{url}{separator}{urllib.parse.urlencode(params)}"
        _check_dead_endpoint(target)
        merged = {
            "User-Agent": self.user_agent,
            "Accept": "*/*",
            "Accept-Encoding": "gzip, deflate",
            **self.headers,
            **(headers or {}),
        }
        if force_accept_encoding is not None:
            for key in [k for k in merged
                        if k.lower() == "accept-encoding"]:
                del merged[key]
            merged["Accept-Encoding"] = force_accept_encoding
        if self.cookies and not any(k.lower() == "cookie" for k in merged):
            merged["Cookie"] = "; ".join(
                f"{k}={v}" for k, v in self.cookies.items())
        _method = method.upper()
        _data = data
        _redirects = 0
        effective_proxy = ""
        fetch_start = time.monotonic()
        try:
            while True:
                checked_ip = self._check_ssrf(target)
                opener_kwargs: dict[str, Any] = {}
                if self._tls_context is not None:
                    opener_kwargs["context"] = self._tls_context
                if self.tls_fingerprint:
                    opener_kwargs["tls_pin"] = self.tls_fingerprint
                if checked_ip:
                    opener_kwargs["checked_ip"] = checked_ip
                effective_proxy = self._effective_proxy(target)
                if self.require_proxy and not effective_proxy:
                    if get_proxy_resolver() is not None:
                        raise ProxyExhaustedError(
                            "proxy required: rotation is on but no healthy "
                            "proxy is available — pool empty or every proxy "
                            "in cooldown; wait for revival or run "
                            "/proxy refresh to rebuild the pool",
                            reason_code="pool_exhausted")
                    raise ProxyExhaustedError(
                        "proxy required but no proxy is configured — enable "
                        "rotation (/proxy rotate start) or set a proxy first "
                        "(/proxy set <url>); refusing to go direct",
                        reason_code="no_proxy_configured")
                request = urllib.request.Request(
                    target, data=_data, headers=merged, method=_method)
                self.stats["requests"] += 1
                fetch_start = time.monotonic()
                if effective_proxy:
                    raw_cm = _proxied_open(request, effective_proxy,
                                           timeout or self.timeout,
                                           opener_kwargs)
                else:
                    raw_cm = _no_proxy_opener(opener_kwargs).open(
                        request, timeout=timeout or self.timeout)
                with raw_cm as raw:
                    final_url = raw.geturl()
                    response_headers = {
                        k.lower(): v for k, v in raw.headers.items()}
                    self._store_response_cookies(raw.headers)
                    # Manual redirect: 3xx + Location, within budget.
                    if raw.status in (301, 302, 303, 307, 308):
                        location = response_headers.get("location", "")
                        if location:
                            if _redirects >= self.max_redirects:
                                raise RequestError(
                                    f"too many redirects (>{self.max_redirects}) for {_redact_url(target)}")
                            _redirects += 1
                            try:
                                raw.read(65536)
                            except Exception:  # noqa: BLE001 - drain is best-effort
                                pass
                            _next = urllib.parse.urljoin(target, location)
                            if (urllib.parse.urlparse(_next).hostname or "").lower() != (urllib.parse.urlparse(target).hostname or "").lower():
                                for _k in [k for k in merged if k.lower() in ("cookie", "authorization")]:
                                    del merged[_k]
                            target = _next
                            _check_dead_endpoint(target)
                            if raw.status == 303 or (raw.status in (301, 302) and _method == "POST"):
                                _method, _data = "GET", None
                                merged.pop("Content-Length", None)
                                merged.pop("Content-Type", None)
                            continue
                    yield _OpenedResponse(
                        raw=raw, status=raw.status,
                        headers=response_headers, url=final_url,
                        effective_proxy=effective_proxy,
                        fetch_start=fetch_start)
                    return
        except urllib.error.HTTPError as exc:
            body = b""
            try:
                body = exc.read()
            except Exception:  # noqa: BLE001 - error path must not raise
                pass
            self.stats["errors"] += 1
            if effective_proxy:
                if exc.code == 407:
                    _report_proxy_failure(
                        effective_proxy, "proxy authentication failed (407)")
                else:
                    _report_proxy_success(
                        effective_proxy,
                        (time.monotonic() - fetch_start) * 1000.0)
            try:
                err_headers = dict(exc.headers.items()) if exc.headers else None
            except Exception:  # noqa: BLE001 - error path must not raise
                err_headers = None
            if exc.headers is not None:
                self._store_response_cookies(exc.headers)
            raise http_error(exc.code, body.decode("utf-8", "replace"),
                             target, err_headers) from exc
        except urllib.error.URLError as exc:
            self.stats["errors"] += 1
            reason = str(exc.reason)
            _report_proxy_failure(effective_proxy, f"URLError: {reason}")
            if "timed out" in reason.lower():
                raise TimeoutError_(f"request to {_redact_url(target)} timed out: {reason}", retryable=True) from exc
            raise RequestError(f"request to {_redact_url(target)} failed: {reason}", retryable=True) from exc
        except TimeoutError as exc:
            self.stats["errors"] += 1
            _report_proxy_failure(effective_proxy, "request timed out")
            raise TimeoutError_(f"request to {_redact_url(target)} timed out", retryable=True) from exc
        except OSError as exc:
            self.stats["errors"] += 1
            _report_proxy_failure(effective_proxy, f"OSError: {exc}")
            raise classify(exc) from exc

    def open_stream(
        self,
        method: str,
        url: str,
        *,
        data: bytes | None = None,
        headers: Mapping[str, str] | None = None,
        timeout: float | None = None,
        max_bytes: int = 0,
        chunk_bytes: int = 256 * 1024,
    ) -> HttpStream:
        """Open a guarded streaming response (see :class:`HttpStream`).

        Additive sibling of :meth:`request` for range/stream
        fetchers: same SSRF/redirect/proxy/checked-IP path, but the
        caller sees the final status/headers before the first chunk
        and pulls the body in bounded pieces.  ``max_bytes`` is
        enforced during iteration (named ``size_cap`` abort, never
        yielding past the cap); 0 = unlimited, and the client's own
        ``max_body_bytes`` still applies when set (smallest positive
        cap wins) — H-22's no-new-default rule is preserved, media
        callers pass the cap their policy names.  Range headers pass
        through and are re-sent on redirect hops; the final status
        (206 vs 200) is the caller's to judge.  Unless the caller
        sets Accept-Encoding explicitly, identity encoding is
        requested: a byte range over a gzip representation is not
        the file the caller asked for.
        """
        scheme = urllib.parse.urlparse(str(url or "")).scheme.lower()
        if scheme not in ("http", "https"):
            raise _ssrf_error(
                f"SSRF block: scheme {scheme!r} is not http/https "
                f"in {_redacted_url_for_error(url)!r}")
        return HttpStream(self, method, url, data=data, headers=headers,
                          timeout=timeout, max_bytes=max_bytes,
                          chunk_bytes=chunk_bytes)

    def request(
        self,
        method: str,
        url: str,
        *,
        data: bytes | None = None,
        headers: Mapping[str, str] | None = None,
        params: Mapping[str, Any] | None = None,
        timeout: float | None = None,
        stream_to: str | Path | None = None,
        progress: Callable[[int, int], None] | None = None,
        resume: bool = False,
    ) -> HttpResponse:
        destination = Path(stream_to) if stream_to else None
        start_byte = 0
        req_headers = dict(headers or {})
        if destination is not None and resume and destination.exists():
            start_byte = destination.stat().st_size
            if start_byte:
                req_headers["Range"] = f"bytes={start_byte}-"
        with self._open_response(
                method, url, data=data, headers=req_headers,
                params=params, timeout=timeout) as opened:
            raw = opened.raw
            if destination is not None:
                mode = "ab" if start_byte and opened.status == 206 else "wb"
                written = start_byte if mode == "ab" else 0
                # The total must match the bytes this transfer will
                # actually write: on a 206 the server resumes from
                # start_byte, so the total is start_byte + the
                # remaining length; on a 200 the server ignored the
                # Range and the file is rewritten from zero, so the
                # total is just the Content-Length. Adding start_byte
                # unconditionally (the old order) doubled the total
                # on a 200-after-Range, so the progress percentage
                # could never reach 100 (slice 233: a 65536-byte
                # file re-downloaded over itself reported
                # (65536, 131072) and pct 50).
                total = written + int(
                    raw.headers.get("Content-Length") or 0)
                with destination.open(mode) as handle:
                    while chunk := raw.read(256 * 1024):
                        if self.max_body_bytes and written + len(chunk) > self.max_body_bytes:
                            raise _size_cap_error(self.max_body_bytes)
                        handle.write(chunk)
                        written += len(chunk)
                        self.stats["bytes"] += len(chunk)
                        _observe_bytes(self.stats["bytes"])
                        if progress:
                            progress(written, total)
                if opened.effective_proxy:
                    _report_proxy_success(
                        opened.effective_proxy,
                        (time.monotonic() - opened.fetch_start) * 1000.0)
                return HttpResponse(
                    status=opened.status, body=b"",
                    headers=opened.headers, url=opened.url)
            # H-22: capped body read (never unbounded raw.read()).
            if self.max_body_bytes:
                payload_raw = raw.read(self.max_body_bytes + 1)
                if len(payload_raw) > self.max_body_bytes:
                    raise _size_cap_error(self.max_body_bytes)
            else:
                payload_raw = raw.read()
            payload = self._decode_body(payload_raw, opened.headers)
            self.stats["bytes"] += len(payload)
            _observe_bytes(self.stats["bytes"])
            if opened.effective_proxy:
                _report_proxy_success(
                    opened.effective_proxy,
                    (time.monotonic() - opened.fetch_start) * 1000.0)
            return HttpResponse(
                status=opened.status, body=payload,
                headers=opened.headers, url=opened.url)

    def _decode_body(self, payload: bytes, headers: Mapping[str, str]) -> bytes:
        # H-22: stream-decompress with a cap — gzip/zlib bombs (a small
        # compressed payload expanding to gigabytes) are refused, not
        # decompressed unboundedly. max_decompressed_bytes=0 = no cap
        # (operator opt-out).
        encoding = headers.get("content-encoding", "").lower()
        if "gzip" not in encoding and "deflate" not in encoding:
            return payload
        cap = self.max_decompressed_bytes
        try:
            if "gzip" in encoding:
                decomp = zlib.decompressobj(31)
            else:
                try:
                    decomp = zlib.decompressobj()
                except zlib.error:
                    decomp = zlib.decompressobj(-zlib.MAX_WBITS)
            out = bytearray()
            chunk_size = 256 * 1024
            for off in range(0, len(payload), chunk_size):
                out += decomp.decompress(payload[off:off + chunk_size])
                if cap and len(out) > cap:
                    raise _size_cap_error(cap, "decompressed body")
            out += decomp.flush()
            if cap and len(out) > cap:
                raise _size_cap_error(cap, "decompressed body")
            return bytes(out)
        except RequestError:
            raise
        except (OSError, zlib.error):
            _log.debug("could not decode body encoding %r; using raw bytes", encoding)
        return payload

    # ── conveniences ─────────────────────────────────────────────────────────
    def get(self, url: str, **kw: Any) -> HttpResponse:
        return self.request("GET", url, **kw)

    def head(self, url: str, **kw: Any) -> HttpResponse:
        return self.request("HEAD", url, **kw)

    def post(self, url: str, data: Any = None, **kw: Any) -> HttpResponse:
        """POST a form mapping, a str/bytes body, or an empty body.

        The shape the auth plugins call: ``data`` as a mapping is
        form-encoded like :meth:`post_form`; a str/bytes body goes
        as-is (the caller sets Content-Type via ``headers``).
        """
        if data is None:
            return self.request("POST", url, data=b"", **kw)
        if isinstance(data, Mapping):
            return self.post_form(url, data, **kw)
        body = data.encode("utf-8") if isinstance(data, str) else data
        return self.request("POST", url, data=body, **kw)

    def post_json(
        self, url: str, payload: Mapping[str, Any], **kw: Any
    ) -> HttpResponse:
        body = json.dumps(payload, default=str).encode("utf-8")
        headers = {"Content-Type": "application/json", **(kw.pop("headers", None) or {})}
        return self.request("POST", url, data=body, headers=headers, **kw)

    def put_json(
        self, url: str, payload: Mapping[str, Any], **kw: Any
    ) -> HttpResponse:
        body = json.dumps(payload, default=str).encode("utf-8")
        headers = {"Content-Type": "application/json", **(kw.pop("headers", None) or {})}
        return self.request("PUT", url, data=body, headers=headers, **kw)

    def post_form(self, url: str, form: Mapping[str, Any], **kw: Any) -> HttpResponse:
        body = urllib.parse.urlencode(form).encode("utf-8")
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            **(kw.pop("headers", None) or {}),
        }
        return self.request("POST", url, data=body, headers=headers, **kw)

    def post_multipart(
        self,
        url: str,
        fields: Mapping[str, str] | None = None,
        files: Sequence[tuple[str, str | Path, str]] | None = None,
        **kw: Any,
    ) -> HttpResponse:
        """``files`` entries are ``(form_name, path, mime)`` or
        ``(form_name, path, mime, filename)``. The 4-tuple form sends an
        explicit multipart ``filename`` (needed when the on-disk name
        has no usable extension — e.g. a ``.bin`` temp download — but
        the bytes are a known audio format: the API decides the type
        from the filename extension, not the MIME)."""
        boundary = f"----nomorals{uuid.uuid4().hex}"
        chunks: list[bytes] = []
        for key, value in (fields or {}).items():
            chunks.append(
                f"--{boundary}\r\nContent-Disposition: form-data; "
                f'name="{_multipart_param(key, "field")}"'
                f"\r\n\r\n{value}\r\n".encode()
            )
        for entry in files or ():
            name, path, mime = entry[0], entry[1], entry[2]
            file_path = Path(path)
            raw_name = entry[3] if len(entry) > 3 and entry[3] else file_path.name
            filename = _multipart_param(raw_name, "file", basename=True)
            guess = _multipart_mime(mime, filename)
            chunks.append(
                (
                    f"--{boundary}\r\nContent-Disposition: form-data; "
                    f'name="{_multipart_param(name, "file")}"; '
                    f'filename="{filename}"\r\nContent-Type: {guess}\r\n\r\n'
                ).encode()
            )
            chunks.append(file_path.read_bytes())
            chunks.append(b"\r\n")
        chunks.append(f"--{boundary}--\r\n".encode())
        body = b"".join(chunks)
        headers = {
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            **(kw.pop("headers", None) or {}),
        }
        return self.request("POST", url, data=body, headers=headers, **kw)

    def download(
        self,
        url: str,
        destination: str | Path,
        *,
        resume: bool = True,
        progress: Callable[[int, int], None] | None = None,
        chunk_bytes: int = 256 * 1024,
    ) -> Path:
        """Stream a URL to disk, resuming a partial download when possible.

        ``destination`` may be a file path or a directory (the filename is
        then derived from the URL via :func:`url_filename`).
        """
        target = Path(destination).expanduser()
        if target.is_dir():
            target = target / url_filename(url)
        target.parent.mkdir(parents=True, exist_ok=True)
        self.request(
            "GET",
            url,
            stream_to=target,
            progress=progress,
            resume=resume,
            timeout=max(self.timeout, 120.0),
        )
        return target


def url_filename(url: str, default: str = "download.bin") -> str:
    """Best-effort filename from a URL path."""
    path = urllib.parse.urlparse(url).path
    name = Path(path).name
    return name or default


def _b64url_text(raw: str) -> str:
    """Decode a base64url blob to text ("" when it isn't one)."""
    import base64
    try:
        padded = raw + "=" * (-len(raw) % 4)
        return base64.urlsafe_b64decode(padded.encode("ascii")).decode(
            "utf-8", errors="strict")
    except Exception:  # noqa: BLE001 - a non-base64 payload is not a target
        return ""


def unwrap_redirect_url(url: str) -> str:
    """Resolve a search-engine click-tracking URL to its real destination.

    Search engines wrap outbound results in tracker URLs — Bing
    ``/ck/a?!&&p=…&u=a1<base64url>``, DuckDuckGo ``/l/?uddg=…``,
    Google ``/url?q=…``, Yahoo ``/RU=<encoded>/RK=…``.  Fetching the
    tracker raw is doubly wrong: the tracker host's robots.txt often
    disallows the path outright (killing a research fetch for no
    reason), and the page behind it is a redirect hop, not content.

    Returns the destination when *url* is a known wrapper and the
    destination parses as an http(s) URL; otherwise returns *url*
    unchanged.  Pure string work — no network.  Never raises.
    """
    try:
        text = str(url or "").strip()
        if not text:
            return text
        if text.startswith("//"):
            text = "https:" + text
        parsed = urllib.parse.urlparse(text)
        host = (parsed.netloc or "").lower()
        path = parsed.path or ""
        params = urllib.parse.parse_qs(parsed.query)
        target = ""
        if "duckduckgo.com" in host and path.startswith("/l/"):
            target = params.get("uddg", [""])[0]
        elif host.endswith("bing.com") and path.startswith("/ck/"):
            raw_u = params.get("u", [""])[0]
            if raw_u.startswith("a1") and len(raw_u) > 2:
                target = _b64url_text(raw_u[2:])
            elif raw_u.startswith(("http://", "https://")):
                target = raw_u
        elif "google." in host and path in ("/url", "/url/"):
            target = params.get("q", [""])[0] or params.get("url", [""])[0]
        elif "search.yahoo.com" in host or host.startswith("r.search.yahoo"):
            match = re.search(r"/RU=([^/]+)", path)
            if match:
                target = urllib.parse.unquote(match.group(1))
        if target:
            tparsed = urllib.parse.urlparse(target)
            if tparsed.scheme in {"http", "https"} and tparsed.netloc:
                return target
        return text
    except Exception:  # noqa: BLE001 - unwrapping must never break a caller
        return str(url or "")


def default_proxy_handler() -> dict[str, Any] | None:
    """Stub: default proxy handler (removed). Returns None (no proxy)."""
    return None


def apply_socks_proxy(proxy_url: str) -> bool:
    """Route raw-socket traffic through a SOCKS proxy via PySocks.

    Patches :mod:`socket` so urllib and raw-socket code honor the proxy.
    Returns True on success, False if PySocks is not installed.
    """
    global _ambient_socks_url
    try:
        import socks  # type: ignore[import-not-found]
        import socket as _socket
    except ImportError:
        return False
    parsed = urllib.parse.urlparse(proxy_url)
    if not parsed.hostname or not parsed.port:
        return False
    proxy_type = {
        "socks5": socks.SOCKS5,
        "socks5h": socks.SOCKS5,
        "socks4": socks.SOCKS4,
        "socks4a": socks.SOCKS4,
    }.get((parsed.scheme or "").lower(), socks.SOCKS5)
    socks.set_default_proxy(
        proxy_type,
        parsed.hostname,
        parsed.port,
        username=parsed.username,
        password=parsed.password,
    )
    _socket.socket = socks.socksocket  # type: ignore[assignment]
    _ambient_socks_url = proxy_url  # restored after per-request SOCKS windows
    return True


def reset_socks_proxy() -> None:
    """Restore direct socket routing (undo :func:`apply_socks_proxy`)."""
    global _ambient_socks_url
    try:
        import socks  # type: ignore[import-not-found]
        import socket as _socket
    except ImportError:
        _ambient_socks_url = ""
        return
    socks.set_default_proxy()
    _ambient_socks_url = ""
    # Restore the original socket class if it was patched.
    if getattr(_socket.socket, "__module__", "") == "socks":
        import _socket as _real_socket  # type: ignore[import-not-found]

        _socket.socket = _real_socket.socket


_default_proxy: str = ""


def set_default_proxy(proxy_url: str) -> None:
    """Set the process-wide default proxy URL."""
    global _default_proxy
    _default_proxy = proxy_url or ""


def get_default_proxy() -> str:
    """Get the process-wide default proxy URL."""
    return _default_proxy


_proxy_resolver = None


def set_proxy_resolver(resolver):
    """Register a callable that returns a proxy URL for a given target.

    Used by proxylab to route HTTP requests through rotating proxies.
    Pass None to clear.
    """
    global _proxy_resolver
    _proxy_resolver = resolver


def get_proxy_resolver():
    """Return the currently registered proxy resolver, or None."""
    return _proxy_resolver


_proxy_error_reporter = None


def set_proxy_error_reporter(reporter):
    """Register a callable that reports proxy errors for rotation/cooldown.

    Used by proxylab to track proxy failures and remove bad proxies from rotation.
    Pass None to clear.
    """
    global _proxy_error_reporter
    _proxy_error_reporter = reporter


def get_proxy_error_reporter():
    """Return the currently registered proxy error reporter, or None."""
    return _proxy_error_reporter


_proxy_success_reporter = None


def set_proxy_success_reporter(reporter):
    """Register a callable ``(proxy_url, latency_ms)`` for successful
    requests that went through a proxy — feeds the lab's decayed
    latency scoring with real traffic.  Pass None to clear.
    """
    global _proxy_success_reporter
    _proxy_success_reporter = reporter


def get_proxy_success_reporter():
    """Return the currently registered proxy success reporter, or None."""
    return _proxy_success_reporter


def _report_proxy_failure(proxy_url: str, reason: str) -> None:
    if not proxy_url:
        return
    reporter = get_proxy_error_reporter()
    if reporter is None:
        return
    try:
        reporter(proxy_url, reason)
    except Exception:  # noqa: BLE001 - reporting must never break requests
        _log.debug("proxy error reporter raised", exc_info=True)


def _report_proxy_success(proxy_url: str, latency_ms: float) -> None:
    if not proxy_url:
        return
    reporter = get_proxy_success_reporter()
    if reporter is None:
        return
    try:
        reporter(proxy_url, latency_ms)
    except Exception:  # noqa: BLE001 - reporting must never break requests
        _log.debug("proxy success reporter raised", exc_info=True)


_socks_lock = threading.RLock()
_socks_warned_no_pysocks = False


def _socks_available() -> bool:
    try:
        import socks  # type: ignore[import-not-found]

        return True
    except ImportError:
        return False


@contextmanager
def _temporary_socks_proxy(proxy_url: str):
    """Route one request through a SOCKS proxy, then restore the ambient
    SOCKS default.  Serialized: while one request holds the window, no
    other thread's proxy setting can interleave."""
    global _socks_warned_no_pysocks
    parsed = urllib.parse.urlparse(proxy_url)
    if not _socks_available():
        if not _socks_warned_no_pysocks:
            _socks_warned_no_pysocks = True
            _log.warning("SOCKS proxy %s requested but PySocks is not "
                         "installed — request goes direct (pip install "
                         "pysocks)", proxy_url)
        yield False  # direct fallback; the caller still performs the request
        return
    import socks  # type: ignore[import-not-found]

    proxy_type = {
        "socks5": socks.SOCKS5,
        "socks5h": socks.SOCKS5,
        "socks4": socks.SOCKS4,
        "socks4a": socks.SOCKS4,
    }.get((parsed.scheme or "").lower(), socks.SOCKS5)
    with _socks_lock:
        try:
            import socket as _socket

            if getattr(_socket.socket, "__module__", "") != "socks":
                _socket.socket = socks.socksocket  # type: ignore[assignment]
            socks.set_default_proxy(
                proxy_type, parsed.hostname, parsed.port,
                username=parsed.username, password=parsed.password)
            yield True
        finally:
            # restore the ambient SOCKS default (proxy_set's global patch
            # or nothing), never leave a per-request proxy behind
            if _ambient_socks_url:
                _restore_socks_url(_ambient_socks_url)
            else:
                socks.set_default_proxy()


_ambient_socks_url = ""


def _restore_socks_url(proxy_url: str) -> None:
    """Re-apply a SOCKS default without touching the ambient record."""
    try:
        import socks  # type: ignore[import-not-found]
    except ImportError:
        return
    parsed = urllib.parse.urlparse(proxy_url)
    proxy_type = {
        "socks5": socks.SOCKS5,
        "socks5h": socks.SOCKS5,
        "socks4": socks.SOCKS4,
        "socks4a": socks.SOCKS4,
    }.get((parsed.scheme or "").lower(), socks.SOCKS5)
    socks.set_default_proxy(
        proxy_type, parsed.hostname, parsed.port,
        username=parsed.username, password=parsed.password)


class _PassRedirectErrorProcessor(urllib.request.HTTPErrorProcessor):
    """Let 3xx redirect responses through: the default processor raises
    HTTPError for any non-2xx status, which would defeat manual
    redirect handling (HTTPRedirectHandler returning None only stops
    the *follow* — the processor still raises)."""

    def http_response(self, request, response):  # noqa: D102
        if getattr(response, "status", None) in (301, 302, 303, 307, 308):
            return response
        return super().http_response(request, response)


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Disable urllib auto-redirects: HttpClient follows them manually
    (per-hop SSRF re-check, enforced max_redirects). Returning None
    makes urllib return the 3xx response untouched."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D102
        return None


def _check_cert_fingerprint(cert_der: bytes, pin: str) -> None:
    """Verify a DER cert against a fingerprint/SPKI pin (H-21).

    ``pin`` is either a hex SHA-256 of the DER cert, or
    ``"sha256/<base64>"`` — the SPKI (public-key) pin, which needs the
    ``cryptography`` package. Mismatch raises RequestError.
    """
    pin = (pin or "").strip()
    if pin.lower().startswith("sha256/"):
        try:
            from cryptography import x509 as _x509
            from cryptography.hazmat.primitives import hashes as _hashes
            from cryptography.hazmat.primitives.serialization import Encoding as _Enc
        except ImportError as exc:
            raise RequestError(
                "SPKI pin requires the 'cryptography' package") from exc
        import base64 as _b64
        cert = _x509.load_der_x509_certificate(cert_der)
        spki = cert.public_key().public_bytes(_Enc.DER, _x509.PublicFormat.SubjectPublicKeyInfo) if hasattr(_x509, "PublicFormat") else None
        # cryptography's SubjectPublicKeyInfo encoding:
        from cryptography.hazmat.primitives.serialization import PublicFormat as _PF
        spki = cert.public_key().public_bytes(_Enc.DER, _PF.SubjectPublicKeyInfo)
        digest = _b64.b64encode(__import__("hashlib").sha256(spki).digest()).decode()
        if digest != pin[len("sha256/"):]:
            raise RequestError("TLS SPKI pin mismatch — refusing connection")
        return
    digest = __import__("hashlib").sha256(cert_der).hexdigest()
    if digest.lower() != pin.lower():
        raise RequestError("TLS certificate fingerprint pin mismatch — refusing connection")


class _CheckedHTTPConnection(http.client.HTTPConnection):
    """Plain-HTTP to a CHECKED IP (H-4, like egress): dial the IP the
    SSRF check validated; the Host header still names the hostname."""

    def __init__(self, host: str, *args: Any, checked_ip: str = "", **kwargs: Any) -> None:
        super().__init__(host, *args, **kwargs)
        self._checked_ip = checked_ip or host

    def connect(self) -> None:
        self.sock = socket.create_connection((self._checked_ip, self.port), timeout=self.timeout)
        if self._tunnel_host:
            self._tunnel()


class _CheckedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPS to a CHECKED IP, with SNI + cert verification for the
    hostname (mirrors egress._CheckedHTTPSConnection)."""

    def __init__(self, host: str, *args: Any, checked_ip: str = "", tls_pin: str = "", **kwargs: Any) -> None:
        super().__init__(host, *args, **kwargs)
        self._checked_ip = checked_ip or host
        self._tls_pin = tls_pin

    def connect(self) -> None:
        sock = socket.create_connection((self._checked_ip, self.port), timeout=self.timeout)
        try:
            self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
        except Exception:
            sock.close()
            raise
        if self._tls_pin:
            cert_der = self.sock.getpeercert(binary_form=True)
            if not cert_der:
                self.sock.close()
                raise RequestError("TLS pin set but no peer certificate presented")
            _check_cert_fingerprint(cert_der, self._tls_pin)


class _CheckedHTTPHandler(urllib.request.HTTPHandler):
    def __init__(self, checked_ip: str = "") -> None:
        super().__init__()
        self._checked_ip = checked_ip

    def http_open(self, req):  # noqa: D102
        return self.do_open(_CheckedHTTPConnection, req, checked_ip=self._checked_ip)


class _CheckedHTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self, context: Any = None, checked_ip: str = "", tls_pin: str = "") -> None:
        super().__init__(context=context)
        self._checked_ip = checked_ip
        self._tls_pin = tls_pin

    def https_open(self, req):  # noqa: D102
        # No check_hostname kwarg: the stdlib HTTPSHandler applies
        # check_hostname to the context itself (and Python 3.12's
        # HTTPSConnection.__init__ no longer accepts it, nor does
        # HTTPSHandler.__init__ store self._check_hostname). The
        # context governs hostname checking, as in the stdlib's own
        # https_open; passing it explicitly raised AttributeError on
        # 3.12 (no _check_hostname) and would raise TypeError next.
        return self.do_open(
            _CheckedHTTPSConnection, req, context=self._context,
            checked_ip=self._checked_ip, tls_pin=self._tls_pin)


def _no_proxy_opener(opener_kwargs: dict) -> urllib.request.OpenerDirector:
    """An opener that never uses a proxy, whatever the process env says.

    ``urllib.request.urlopen`` uses the process-global opener, whose
    ProxyHandler snapshots the process env at first build — in a
    long-lived process an earlier env (or an earlier test) can route a
    supposedly-direct request through an egress proxy, or fail it
    outright (the egress proxy closes loopback fetches). A direct
    request must be direct regardless of env history, so every
    no-proxy path builds its own opener with an explicit empty
    ProxyHandler instead of touching the global one.
    """
    handlers: list = [urllib.request.ProxyHandler({}), _NoRedirectHandler(), _PassRedirectErrorProcessor()]
    ctx = opener_kwargs.get("context")
    pin = opener_kwargs.get("tls_pin", "")
    checked_ip = opener_kwargs.get("checked_ip", "")
    if pin or checked_ip:
        handlers.append(_CheckedHTTPSHandler(context=ctx, checked_ip=checked_ip, tls_pin=pin))
    elif ctx is not None:
        handlers.append(urllib.request.HTTPSHandler(context=ctx))
    if checked_ip:
        handlers.append(_CheckedHTTPHandler(checked_ip=checked_ip))
    return urllib.request.build_opener(*handlers)


def _proxied_open(request, proxy_url: str, timeout: float,
                  opener_kwargs: dict):
    """Open ``request`` through ``proxy_url``.

    HTTP(S) proxies → urllib ProxyHandler on a dedicated opener (the
    TLS context still applies).  SOCKS proxies → a scoped PySocks
    default around a plain opener (urllib cannot speak SOCKS itself).
    Returns a context manager yielding the response.
    """
    scheme = (urllib.parse.urlparse(proxy_url).scheme or "").lower()
    if scheme in ("http", "https"):
        handlers: list = [urllib.request.ProxyHandler(
            {"http": proxy_url, "https": proxy_url}), _NoRedirectHandler(),
            _PassRedirectErrorProcessor()]
        ctx = opener_kwargs.get("context")
        pin = opener_kwargs.get("tls_pin", "")
        if pin:
            handlers.append(_CheckedHTTPSHandler(context=ctx, tls_pin=pin))
        elif ctx is not None:
            handlers.append(urllib.request.HTTPSHandler(context=ctx))
        opener = urllib.request.build_opener(*handlers)
        return opener.open(request, timeout=timeout)
    if scheme not in ("socks4", "socks4a", "socks5", "socks5h", "socks"):
        _log.warning("unsupported proxy scheme %r — request goes direct",
                     scheme)
        return _no_proxy_opener(opener_kwargs).open(request, timeout=timeout)

    @contextmanager
    def _socks_open():
        with _temporary_socks_proxy(proxy_url):
            # No-proxy opener: the SOCKS tunnel is applied at the
            # socket layer by _temporary_socks_proxy; the global
            # opener's cached env proxy must not interfere.
            with _no_proxy_opener(opener_kwargs).open(
                    request, timeout=timeout) as raw:
                yield raw

    return _socks_open()


def download(
    url: str,
    dest: str | Path | None = None,
    *,
    client: HttpClient | None = None,
    resume: bool = True,
    progress: Any = None,
    show_progress: bool = False,
    timeout: float | None = None,
) -> Path:
    """Download a URL to disk — the one-call convenience.

    ``dest`` is a file path, a directory (filename derived from the URL),
    or None (current directory + URL filename). Streams in chunks with
    resume support; ``show_progress=True`` prints a simple progress line.
    Returns the final file path.
    """
    from pathlib import Path as _Path

    target = _Path(dest).expanduser() if dest else _Path.cwd()
    if target.is_dir():
        target = target / url_filename(url)
    cli = client or HttpClient(timeout=timeout or 30.0)
    if show_progress and progress is None:
        def progress(written: int, total: int) -> None:
            if total > 0:
                pct = written / total * 100
                print(f"\r  {written:,}/{total:,} bytes ({pct:.1f}%)",
                      end="", flush=True)
            else:
                print(f"\r  {written:,} bytes", end="", flush=True)
    try:
        return cli.download(url, target, resume=resume, progress=progress)
    finally:
        if show_progress:
            print()


# ── urllib-compatible shim (H-29) ─────────────────────────────────────
# Bare urllib.request.urlopen bypasses HttpClient's SSRF/TLS/redirect
# treatment. Tools route through this helper instead: it performs the
# request with HttpClient (manual redirects, per-hop SSRF, checked-IP
# dialing, verified TLS, body caps) and presents the urllib response
# shape (status / headers.get / read(n) / geturl / context manager)
# so existing call sites change by one line. HTTP error statuses raise
# urllib.error.HTTPError, as urlopen did.
import io as _io


class _UrlopenHeaders(dict):
    """Case-insensitive header mapping (urllib headers are CI)."""

    def get(self, key: str, default: Any = None) -> Any:  # type: ignore[override]
        for k, v in self.items():
            if k.lower() == str(key).lower():
                return v
        return default


class _UrlopenResponse:
    def __init__(self, response: HttpResponse) -> None:
        self._resp = response
        self.status = response.status
        self.headers = _UrlopenHeaders(response.headers)
        self._body = response.body
        self._pos = 0

    def read(self, n: int = -1) -> bytes:
        if n is None or n < 0:
            out = self._body[self._pos:]
            self._pos = len(self._body)
            return out
        out = self._body[self._pos:self._pos + n]
        self._pos += len(out)
        return out

    def geturl(self) -> str:
        return self._resp.url

    def __enter__(self) -> "_UrlopenResponse":
        return self

    def __exit__(self, *exc: Any) -> bool:
        return False


def http_urlopen(url_or_request: Any, timeout: float = 30.0, *,
                 max_body_bytes: int = DEFAULT_MAX_BODY_BYTES,
                 allow_private_ips: bool = False) -> _UrlopenResponse:
    """Drop-in replacement for ``urllib.request.urlopen`` via HttpClient."""
    if isinstance(url_or_request, urllib.request.Request):
        url = url_or_request.full_url
        method = url_or_request.get_method() or "GET"
        data = url_or_request.data
        headers = dict(url_or_request.header_items())
    else:
        url, method, data, headers = str(url_or_request), "GET", None, {}
    client = HttpClient(timeout=timeout, max_body_bytes=max_body_bytes,
                        allow_private_ips=allow_private_ips)
    try:
        resp = client.request(method, url, data=data, headers=headers)
    except Exception as exc:
        # Preserve urlopen's HTTPError contract for error statuses.
        status = None
        try:
            status = int((getattr(exc, "details", {}) or {}).get("http_status") or 0) or None
        except Exception:
            status = None
        if status:
            raise urllib.error.HTTPError(
                url, status, str(exc), _UrlopenHeaders({}),
                _io.BytesIO(b"")) from exc
        raise
    return _UrlopenResponse(resp)
