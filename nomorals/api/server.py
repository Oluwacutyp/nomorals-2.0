"""HTTP API — stdlib only, so the service runs anywhere Python does.

Deliberately not FastAPI. A dependency-free server means the whole system starts
on a phone with nothing installed, and the API surface here is small enough that
a hand-rolled router is clearer than a framework would be.

Threaded, because agent runs are long and a single-threaded server would block
health checks behind them.

Authentication and principals
-----------------------------
Every request resolves to a :class:`Principal` (a name plus a capability grant)
from its ``Authorization: Bearer <token>`` header:

* The configured owner token maps **explicitly** to full power
  (``CapabilitySet.all()``). This is operator control, not capability
  reduction: whoever holds the owner token runs the machine.
* Additional named principals can be registered with explicit, limited grants
  via the ``principals`` constructor argument.
* When a token *is* configured, a missing or unknown token is rejected
  with 401.
* When *no* token is configured (local dev / loopback use), requests resolve
  to the ``local`` default principal, which carries a deliberately bounded
  grant (:data:`DEFAULT_GRANT`) — never a silent ``all()``. Binding an
  unauthenticated port to anything but loopback is still the operator's
  mistake; the server logs a warning at startup.

The resolved principal is threaded through ``_handle`` → ``dispatch`` →
route handlers via a ``threading.local`` slot, so route signatures stay
backward compatible. ``/tools/call`` invokes tools with exactly the
principal's grant, and the tool-call ``actor`` is ``api:<principal-name>``
(the request body can no longer self-declare an actor).

Request limits
--------------
``Content-Length`` is validated *before* the body is read: missing or garbage
→ 400, larger than ``max_body_bytes`` → 413 without reading a byte. Bodies
without a usable length (chunked transfer encoding) are read through a hard
cap and minimally decoded. Parsed JSON is walked with guards on nesting depth,
per-string length, total string bytes, and container element counts.

Cross-cutting HTTP behavior
---------------------------
* **Request IDs** — every request gets an ``X-Request-ID`` (a client-sent one
  is honored, otherwise ``req_<ulid12>``). It is echoed on every response,
  carried in error bodies (RFC 9457 ``instance``), and included in log lines,
  so any error can be correlated with server logs.
* **Error envelope** — non-2xx responses are RFC 9457 problem-details
  (``application/problem+json``): ``type``/``title``/``status``/``detail``/
  ``instance`` plus ``code`` (stable machine-readable slug) and the legacy
  ``error`` message as extension members, so old clients keep working.
* **Rate limiting** — opt-in token-bucket limiter (the industry default:
  AWS API Gateway, Stripe) keyed by principal name. Exhaustion → 429 with
  ``Retry-After``; every response carries GitHub-style
  ``X-RateLimit-Limit/Remaining/Reset`` headers. The owner principal is
  exempt; the tokenless ``/live`` probe is exempt.
* **Readiness** — ``GET /live`` stays the tokenless static liveness probe;
  ``GET /ready`` (authenticated) verifies the database answers and returns
  503 when it cannot.
* **CORS** — off by default; ``cors_origins=[...]`` enables origin echoing
  plus an ``OPTIONS`` preflight handler.
"""

from __future__ import annotations

import hmac
import inspect
import json
import math
import os
import re
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Iterable
from urllib.parse import (
    parse_qs, parse_qsl, quote, unquote, urlparse)

from ..llm.brain import brain_for
from ..core.errors import (
    CapabilityDenied, NoMoralsError, PaymentRequired, RateLimited,
    classify)
from ..core.ids import new_id
from ..core.limits import register_cap
from ..core.logging_setup import get_logger
from ..core.policy import Capability, CapabilitySet
from ..version import __version__

__all__ = [
    "APIServer",
    "RawResponse",
    "DEFAULT_GRANT",
    "DEFAULT_PRINCIPAL",
    "OWNER_PRINCIPAL",
    "Principal",
    "RateLimiter",
    "ServiceUnavailable",
    "serve",
]

_log = get_logger(__name__)

_ROUTE = re.compile(r"^/[A-Za-z0-9_/-]+$")
#: Client-supplied request ids are echoed verbatim on the response, so
#: they must be header-safe: anything outside this token charset is
#: ignored and a fresh id is minted (blocks response-splitting).
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_.~+/-]{1,128}$")


#: Query parameter names that carry a credential. A credential in
#: the URL leaks into server logs, browser history and referrers,
#: so dispatch refuses the whole class on every route (console
#: bridge, inference-job polling, trigger webhook, and anything
#: registered later) instead of each handler remembering to check.
#: Credentials ride headers: ``Authorization: Bearer`` for the API
#: principal, ``X-Job-Token`` / ``X-Job-Tokens`` for job polling,
#: provider signature headers / envelope body for trigger webhooks.
_CREDENTIAL_QUERY_KEYS = frozenset({
    "token", "tokens", "access_token", "auth_token", "api_key",
    "apikey", "secret", "signature", "password",
})


def _credential_query_refusal(
        query: dict[str, str] | None,
) -> tuple[int, dict[str, Any]] | None:
    """403 ``token_in_query`` when a credential rides the query
    string, else ``None``. The value is never echoed; the hint
    names the header each surface expects."""
    for key in (query or {}):
        if str(key).strip().lower() in _CREDENTIAL_QUERY_KEYS:
            return 403, {
                "ok": False, "code": "token_in_query",
                "error": "credentials in the URL are refused: "
                         "remove the credential query parameter "
                         "and send it in a header instead "
                         "(Authorization: Bearer for the API "
                         "token, X-Job-Token / X-Job-Tokens for "
                         "inference-job polling, the provider "
                         "signature header or envelope body for "
                         "trigger webhooks)"}
    return None


def _new_request_id(headers: Any) -> str:
    presented = headers.get("X-Request-ID", "").strip()
    if presented and _REQUEST_ID_RE.match(presented):
        return presented
    return f"req_{new_id()[:12]}"

#: No hard cap by default: 0 means unlimited. A caller may opt in to a
#: cap via the constructor arguments or ``settings.api.max_body_mb``.
#: Previously the body default was 1 MiB, with JSON depth 64, string
#: 1 MiB, total string payload 4 MiB, and 10,000 elements.
#: Registered caps (slice 30); each 0 = unlimited at its check
#: (``_read_capped`` takes cap <= 0 as unlimited; ``_json_limit_error``
#: guards every check with the cap's truthiness).
DEFAULT_MAX_BODY_BYTES = register_cap(
    "NM_API_MAX_BODY_BYTES", 0, area="api",
    what="largest API request body, bytes (0 = unlimited)")
#: Default cap on JSON nesting depth (0 = unlimited).
DEFAULT_MAX_JSON_DEPTH = register_cap(
    "NM_API_MAX_JSON_DEPTH", 0, area="api",
    what="deepest API request JSON nesting (0 = unlimited)")
#: Default cap on the length of any single JSON string (characters; 0 = unlimited).
DEFAULT_MAX_JSON_STRING_LEN = register_cap(
    "NM_API_MAX_JSON_STRING_LEN", 0, area="api",
    what="longest single JSON string in an API request, chars (0 = unlimited)")
#: Default cap on total JSON string payload (UTF-8 bytes, keys included; 0 = unlimited).
DEFAULT_MAX_JSON_TOTAL_STRING_BYTES = register_cap(
    "NM_API_MAX_JSON_TOTAL_STRING_BYTES", 0, area="api",
    what="largest total JSON string payload in an API request, bytes (0 = unlimited)")
#: Default cap on the element count of any single JSON array or object (0 = unlimited).
DEFAULT_MAX_JSON_ELEMENTS = register_cap(
    "NM_API_MAX_JSON_ELEMENTS", 0, area="api",
    what="most elements in one API request JSON array/object (0 = unlimited)")

#: Content-Security-Policy for every response (MWG legacy-scan audit,
#: 2026-11-14 — the API set none before this). The HTML pages it serves
#: (the public site pages, the read-only pairing page) carry no scripts
#: and no styles, so the policy allows nothing at all; the JSON and SSE
#: responses are unaffected by it. Applied at each inline send site
#: below (``_respond``, the site page, the pairing page).
CSP = (
    "default-src 'none'; script-src 'none'; style-src 'none'; "
    "img-src 'self' data:; connect-src 'none'; font-src 'none'; "
    "object-src 'none'; base-uri 'none'; form-action 'none'; "
    "frame-ancestors 'none'"
)

#: Content-Security-Policy for the live-tick page ONLY (the
#: working message's self-ticking clock): the page IS a script
#: — its clock ticks in inline JavaScript and polls its own
#: state endpoint — so the global policy (script-src 'none')
#: would silence it. Still tight: no external anything, the
#: script and style are inline, the only network the page may
#: make is a same-origin fetch of its state JSON. The page
#: renders all state through textContent, never innerHTML.
LIVE_TICK_CSP = (
    "default-src 'none'; script-src 'unsafe-inline'; "
    "style-src 'unsafe-inline'; connect-src 'self'; "
    "img-src 'none'; font-src 'none'; object-src 'none'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)


@dataclass
class Principal:
    """Who a request is acting as: a name plus an explicit capability grant.

    ``tenant_id`` scopes the principal to one tenant (a group /
    workspace whose admins are principals in their own right —
    public multi-tenant, wave 22). A tenant-scoped principal may
    only address its own tenant in request body/query; the
    dispatcher refuses cross-tenant addressing with 403 before
    any handler runs. Empty = unscoped (operator/local)."""

    name: str
    grant: CapabilitySet = field(default_factory=CapabilitySet.none)
    tenant_id: str = ""


#: The configured owner token resolves to this — full power, by explicit
#: operator choice. The token holder *is* the operator.
OWNER_PRINCIPAL = Principal(name="owner", grant=CapabilitySet.all())

#: Safe default grant used when no token is configured. Read-mostly plus
#: chat and memory: enough for local tooling, never destructive.
DEFAULT_GRANT = CapabilitySet.of(
    Capability.FS_READ,
    Capability.NET_OUT,
    Capability.NET_BROWSER,
    Capability.NET_DOWNLOAD,
    Capability.MODEL_CALL,
    Capability.MEM_READ,
    Capability.MEM_WRITE,
    Capability.DB_READ,
    Capability.SOCIAL_READ,
)

#: The principal every request resolves to when the server runs without an
#: auth token. Explicit and bounded — never a silent ``CapabilitySet.all()``.
DEFAULT_PRINCIPAL = Principal(name="local", grant=DEFAULT_GRANT)


_CONSOLE_SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

_CONSOLE_MEDIA_ID_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")

#: Synced-transcript entry id shape (reply_to quoting target).
_CONSOLE_ENTRY_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")

#: Largest media body the console bridge will relay (matches the
#: adapter's NM_SOCIAL_CHAT_WEB_MAX_MEDIA_BYTES default). A larger
#: upstream body is an honest 502, never a truncated "success".
_CONSOLE_MEDIA_MAX_BYTES = 25_000_000

#: Largest owner attachment the bridge will forward (decoded
#: bytes; matches the adapter's
#: NM_SOCIAL_CHAT_WEB_MAX_UPLOAD_BYTES default). The base64 form
#: is bounded before anything crosses to the bot process.
_CONSOLE_UPLOAD_MAX_BYTES = 20_000_000
#: Multi-attachment batch bounds matching the adapter defaults:
#: at most this many files per message, decoded bytes together
#: under the total cap. Atomic — one bad file refuses the whole
#: message naming it, nothing silently dropped.
_CONSOLE_MAX_ATTACHMENTS = 10
_CONSOLE_UPLOAD_TOTAL_MAX_BYTES = 50_000_000

#: Content types relayed under their own name; anything else from
#: upstream is downgraded to an opaque download.
_CONSOLE_MEDIA_MIME_ALLOW = frozenset({
    "image/png", "image/jpeg", "image/gif", "image/webp",
    "image/avif", "image/bmp",
    "audio/mpeg", "audio/ogg", "audio/wav", "audio/x-wav",
    "audio/webm", "audio/mp4", "audio/aac", "audio/flac",
    "video/mp4", "video/webm", "video/ogg", "video/quicktime",
    "application/pdf", "text/plain", "application/zip",
    "application/octet-stream",
})


class RawResponse:
    """A non-JSON dispatch payload: exact bytes + content type.

    The HTTP handler sends these verbatim (media relay); every other
    route keeps the JSON shape. Headers here are additive — the
    security-header block still applies on top.

    A payload may instead carry a ``stream`` of byte chunks plus a
    known ``content_length``: the handler writes each chunk as it
    arrives, so a large media reply is never buffered whole in this
    process. ``body`` materialises the stream on access (tests and
    small payloads); the handler never touches it when a stream is
    present.
    """

    def __init__(self, body: bytes = b"",
                 content_type: str = "application/octet-stream",
                 headers: dict[str, str] | None = None,
                 stream: Iterable[bytes] | None = None,
                 content_length: int | None = None) -> None:
        self._body = body
        self.content_type = content_type
        self.headers = dict(headers or {})
        self.stream = stream
        self.content_length = content_length

    @property
    def body(self) -> bytes:
        if self.stream is not None:
            self._body = b"".join(self.stream)
            self.stream = None
        return self._body

    @body.setter
    def body(self, value: bytes) -> None:
        self._body = value
        self.stream = None

    def iter_chunks(self) -> Iterable[bytes]:
        if self.stream is not None:
            yield from self.stream
            self.stream = None
        elif self._body:
            yield self._body


def _validate_console_origin(origin: str) -> tuple[str, bool]:
    """Normalise the console bridge origin or refuse it.

    Only a bare http(s) origin is accepted — no userinfo (credentials
    in a URL), no path/query/fragment. Returns ``(origin, bad)``;
    a refused origin is never echoed in any error, so a credential
    pasted into it cannot leak back out.
    """
    text = str(origin or "").strip().rstrip("/")
    if not text:
        return "", False
    parsed = urlparse(text)
    if (parsed.scheme not in ("http", "https") or not parsed.hostname
            or parsed.username or parsed.password
            or parsed.path not in ("", "/")
            or parsed.query or parsed.fragment):
        return "", True
    return text, False


def _disposition_name(raw: Any, fallback: str) -> str:
    """A download name that saves as shown.

    Every server download surface rides the same
    logic as the chat download helpers: no path, no
    controls or bidi/format characters, Windows
    illegal characters dashed, device-name stems
    suffixed, capped with the extension surviving
    inside the filesystem byte limit. A name with
    nothing saveable left answers the fallback.
    """
    from ..social.chat.web import (
        _cap_media_name, _download_safe_name)
    text = str(raw or "").replace("\\", "/")
    text = text.rsplit("/", 1)[-1]
    text = "".join(
        c for c in text if c.isprintable()).strip(" .")
    name = _cap_media_name(_download_safe_name(text))
    return name or fallback


def _content_disposition(kind: str, name: str) -> str:
    """ASCII fallback plus RFC 5987 ``filename*``.

    The fallback keeps the extension for old clients;
    ``filename*`` carries the real (already
    download-safe) name, so a Korean/emoji photo
    name never downloads as ``___.png``.
    """
    fallback = "".join(
        c if 32 <= ord(c) < 127 and c not in '"\\'
        else "_" for c in name).strip(" .") or "download"
    return (f'{kind}; filename="{fallback}"; '
            f"filename*=UTF-8''{quote(name, safe='')}")


def _redact_secret(value: Any, secret: str) -> Any:
    """Strip an exact credential string out of an upstream payload."""
    if not secret:
        return value
    if isinstance(value, str):
        return value.replace(secret, "[redacted]")
    if isinstance(value, list):
        return [_redact_secret(v, secret) for v in value]
    if isinstance(value, dict):
        return {k: _redact_secret(v, secret) for k, v in value.items()}
    return value

#: Argument names owned by the registry call frame (``actor``,
#: ``capabilities``, ``confirmation``, ``idempotency_key``). A tool
#: argument carrying one of these can never reach a tool through a
#: splatting surface (HTTP /tools/call, MCP tool_call) — the surfaces
#: reject it with a clear message instead of a keyword-collision crash.
_RESERVED_ARGUMENT_NAMES = frozenset(
    {"actor", "capabilities", "confirmation", "idempotency_key"})


class ServiceUnavailable(NoMoralsError):
    """The server cannot serve traffic right now (→ 503). Raised by
    ``GET /ready`` when the database does not answer."""

    code = "service_unavailable"
    retryable = True


#: RFC 9457 ``title`` for each status we emit.
_PROBLEM_TITLES = {
    400: "Bad Request",
    401: "Unauthorized",
    402: "Payment Required",
    403: "Forbidden",
    404: "Not Found",
    405: "Method Not Allowed",
    413: "Content Too Large",
    429: "Too Many Requests",
    500: "Internal Server Error",
    503: "Service Unavailable",
}

#: Machine-readable ``code`` slugs for each status we emit.
_PROBLEM_CODES = {
    400: "bad_request",
    401: "auth_required",
    402: "insufficient_credits",
    403: "capability_denied",
    404: "not_found",
    405: "method_not_allowed",
    413: "body_too_large",
    429: "rate_limited",
    500: "internal_error",
    503: "service_unavailable",
}


def _problem_body(
    status: int,
    code: str,
    detail: str,
    request_id: str,
    **extra: Any,
) -> dict[str, Any]:
    """Build an RFC 9457 problem-details envelope.

    ``type`` stays ``about:blank`` (no public docs URL exists for these
    codes — explicitly permitted by the RFC); the stable machine-readable
    slug rides in ``code``, and the legacy ``error`` message is kept as an
    extension member so old clients keep working.
    """
    body: dict[str, Any] = {
        "type": "about:blank",
        "title": _PROBLEM_TITLES.get(status, "Error"),
        "status": status,
        "detail": detail,
        "instance": request_id,
        "code": code,
        "error": detail,
    }
    body.update(extra)
    return body


class RateLimiter:
    """Token-bucket rate limiter, O(1) state per key (tokens + timestamp).

    Mined from the industry default for public APIs (AWS API Gateway,
    Stripe): a bucket holds up to ``capacity`` tokens and refills at a
    steady rate; each request spends one token. Short bursts up to the
    bucket capacity are allowed *by design* — the long-term rate stays
    exact. Refill is lazy, computed from elapsed monotonic time on each
    check, so idle keys cost nothing and there is no sweeper thread.

    ``clock`` is injectable so tests can drive time deterministically.
    """

    def __init__(self, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._buckets: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def check(
        self, key: str, *, per_minute: float
    ) -> tuple[bool, int, float, float]:
        """Try to spend one token for ``key``.

        Returns ``(allowed, remaining, retry_after_s, reset_epoch_s)``:
        ``retry_after_s`` is 0 when allowed, ``reset_epoch_s`` is the wall
        time when the bucket refills completely (GitHub-style
        ``X-RateLimit-Reset``).
        """
        rate = per_minute / 60.0  # tokens per second
        capacity = max(1, int(per_minute))
        now = self._clock()
        with self._lock:
            bucket = self._buckets.get(key)
            if bucket is None:
                bucket = [float(capacity), now]
                self._buckets[key] = bucket
            tokens, updated = bucket
            tokens = min(float(capacity), tokens + (now - updated) * rate)
            if tokens >= 1.0:
                tokens -= 1.0
                allowed, retry_after = True, 0.0
            else:
                allowed = False
                retry_after = (1.0 - tokens) / rate if rate > 0 else 0.0
            bucket[0], bucket[1] = tokens, now
            remaining = int(tokens)
        reset_in = (capacity - tokens) / rate if rate > 0 else 0.0
        return allowed, remaining, retry_after, time.time() + reset_in

    def reset(self, key: str | None = None) -> None:
        """Drop bucket state (``None`` → all keys). Used by tests."""
        with self._lock:
            if key is None:
                self._buckets.clear()
            else:
                self._buckets.pop(key, None)


def _require_capability(principal: Principal, capability: str) -> None:
    """Raise :class:`CapabilityDenied` (→ 403) when ``principal`` lacks
    ``capability``. Route handlers call this so every new endpoint honors
    the resolved principal's grant."""
    if not principal.grant.grants(capability):
        raise CapabilityDenied(
            f"principal {principal.name!r} lacks capability {capability!r}",
            capability=capability,
        )


#: Request fields that address a tenant. A tenant-scoped
#: principal naming a different tenant in any of them is refused
#: before the handler runs (wave 22 tenant isolation).
_TENANT_ADDRESS_KEYS = ("tenant_id", "tenant", "group_key",
                        "group_id")


def _require_tenant(principal: Principal, tenant_id: str) -> None:
    """Raise CapabilityDenied when a tenant-scoped principal
    addresses another tenant. Unscoped principals pass."""
    scoped = str(getattr(principal, "tenant_id", "") or "")
    if scoped and str(tenant_id or "") != scoped:
        raise CapabilityDenied(
            f"principal {principal.name!r} is scoped to tenant "
            f"{scoped!r} and cannot address tenant "
            f"{str(tenant_id or '')!r}",
            capability="tenant.scope")


def _read_panel_file(path: Any) -> Any:
    """One plug-in's ``panel.json`` as a parsed panel, or None when
    the file is missing or fails its own checks. A panel that fails
    validation is absent from the page, never an error on it."""
    try:
        data = path.read_bytes()
    except OSError:
        return None
    try:
        from ..studio.panel import PanelFile

        return PanelFile.parse(data)
    except ValueError:
        return None


def _open_timeline(context: Any) -> Any:
    """Open an ``os.Timeline`` on the context's database (same helper the
    ``nm`` CLI uses). ``db_path`` may be ``None`` → in-memory timeline."""
    from ..os.timeline import Timeline

    db_path = getattr(getattr(context, "db", None), "path", None)
    return Timeline(db_path)


def _inference_data_dir(server: Any) -> str | None:
    """``<home>/data`` for the inference-job store, or ``None`` when
    this server has no home (tests, in-memory contexts)."""
    settings = getattr(server.context, "settings", None)
    home = (getattr(settings, "home", "") or ""
            or str(getattr(settings, "home_path", "") or ""))
    if not home:
        return None
    return os.path.join(str(home), "data")


def _inference_job_store(server: Any) -> Any:
    """The inference-job store for this server, built lazily and kept
    on the instance (one store per server, like the rate limiter).

    Persisted under ``<home>/data/inference_jobs.json`` when the
    server has a home, in-memory otherwise. The wallet starts
    DETACHED (jobs run unbilled) unless a funded wallet file already
    exists under the home — funding is a one-way switch: once the
    owner funds the wallet (``POST /v1/jobs/wallet/credit``) the
    402 gate stays live across restarts.
    """
    store = getattr(server, "_inference_job_store", None)
    if store is not None:
        return store
    from ..core.inference_jobs import InferenceJobStore, WalletStore

    data_dir = _inference_data_dir(server)
    if data_dir is None:
        store = InferenceJobStore()
    else:
        job_path = os.path.join(data_dir, "inference_jobs.json")
        wallet_path = os.path.join(data_dir, "inference_wallet.json")
        wallet = (WalletStore(wallet_path)
                  if os.path.exists(wallet_path) else None)
        store = InferenceJobStore(job_path, wallet=wallet)
    server._inference_job_store = store
    return store


def _json_limit_error(
    body: Any,
    *,
    max_depth: int,
    max_string_len: int,
    max_total_string_bytes: int,
    max_elements: int,
) -> tuple[str, int] | None:
    """Walk parsed JSON and return ``(message, status)`` on the first limit
    breach, else ``None``. Iterative, so hostile nesting cannot blow the
    Python stack even if ``json.loads`` survived it."""
    total_string_bytes = 0
    stack: list[tuple[Any, int]] = [(body, 0)]
    while stack:
        node, depth = stack.pop()
        if max_depth and depth > max_depth:
            return f"JSON exceeds max nesting depth of {max_depth}", 400
        if isinstance(node, str):
            if max_string_len and len(node) > max_string_len:
                return (
                    f"JSON string exceeds max length of {max_string_len} characters",
                    413,
                )
            total_string_bytes += len(node.encode("utf-8"))
            if max_total_string_bytes and total_string_bytes > max_total_string_bytes:
                return (
                    "JSON string payload exceeds "
                    f"{max_total_string_bytes} bytes total",
                    413,
                )
        elif isinstance(node, dict):
            if max_elements and len(node) > max_elements:
                return (
                    f"JSON object exceeds max element count of {max_elements}",
                    413,
                )
            for key, value in node.items():
                if isinstance(key, str):
                    if max_string_len and len(key) > max_string_len:
                        return (
                            "JSON object key exceeds max length of "
                            f"{max_string_len} characters",
                            413,
                        )
                    total_string_bytes += len(key.encode("utf-8"))
                    if max_total_string_bytes and total_string_bytes > max_total_string_bytes:
                        return (
                            "JSON string payload exceeds "
                            f"{max_total_string_bytes} bytes total",
                            413,
                        )
                stack.append((value, depth + 1))
        elif isinstance(node, (list, tuple)):
            if max_elements and len(node) > max_elements:
                return (
                    f"JSON array exceeds max element count of {max_elements}",
                    413,
                )
            for value in node:
                stack.append((value, depth + 1))
    return None


class APIServer:
    """Tiny router plus a threaded HTTP server."""

    def __init__(
        self,
        context: Any,
        *,
        token: str = "",
        principals: dict[str, Principal | tuple[str, CapabilitySet]] | None = None,
        max_body_bytes: int | None = None,
        default_grant: CapabilitySet | None = None,
        max_json_depth: int = DEFAULT_MAX_JSON_DEPTH,
        max_json_string_len: int = DEFAULT_MAX_JSON_STRING_LEN,
        max_json_total_string_bytes: int = DEFAULT_MAX_JSON_TOTAL_STRING_BYTES,
        max_json_elements: int = DEFAULT_MAX_JSON_ELEMENTS,
        rate_limit_per_minute: float = 0,
        rate_limits: dict[str, float] | None = None,
        cors_origins: list[str] | None = None,
        console_origin: str | None = None,
        console_token: str | None = None,
        console_timeout: float = 10.0,
    ) -> None:
        self.context = context
        self.token = token
        self.principals: dict[str, Principal] = {}
        for tok, entry in (principals or {}).items():
            if isinstance(entry, Principal):
                principal = entry
            elif len(entry) == 3:
                name, grant, tenant_id = entry
                principal = Principal(name=name, grant=grant,
                                      tenant_id=str(tenant_id or ""))
            else:
                name, grant = entry
                principal = Principal(name=name, grant=grant)
            # Wave 22 auth hardening: an extra principal named
            # "owner" inherited the owner rate-limit exemption
            # (and any name-based owner check); an empty token
            # key or one equal to the owner token is a wiring
            # bug that must fail loudly, not resolve creatively.
            if not str(tok or ""):
                raise ValueError("principal token must not be empty")
            if token and hmac.compare_digest(str(tok), token):
                raise ValueError(
                    "principal token duplicates the owner token")
            if principal.name in (OWNER_PRINCIPAL.name, "local"):
                raise ValueError(
                    f"principal name {principal.name!r} is reserved")
            if not str(principal.name or "").strip():
                raise ValueError("principal name must not be empty")
            self.principals[tok] = principal
        if max_body_bytes is None:
            configured_mb = getattr(
                getattr(getattr(context, "settings", None), "api", None),
                "max_body_mb",
                0,
            )
            max_body_bytes = (
                int(configured_mb) * 1_048_576
                if configured_mb and int(configured_mb) > 0
                else DEFAULT_MAX_BODY_BYTES
            )
        if max_body_bytes < 0:
            raise ValueError("max_body_bytes must be >= 0 (0 = unlimited)")
        self.max_body_bytes = max_body_bytes
        self.default_principal = Principal(
            name="local",
            grant=default_grant if default_grant is not None else DEFAULT_GRANT,
        )
        self.max_json_depth = max_json_depth
        self.max_json_string_len = max_json_string_len
        self.max_json_total_string_bytes = max_json_total_string_bytes
        self.max_json_elements = max_json_elements
        # Token-bucket rate limiting, keyed by principal name. 0 disables.
        # The owner principal is always exempt (operator control).
        if rate_limit_per_minute < 0:
            raise ValueError("rate_limit_per_minute must not be negative")
        self.rate_limit_per_minute = rate_limit_per_minute
        self.rate_limits = dict(rate_limits or {})
        self.rate_limiter = RateLimiter()
        # CORS: None (default) → no CORS headers at all; a list of origins
        # (or ["*"]) enables origin echoing + the OPTIONS preflight.
        self.cors_origins = list(cors_origins) if cors_origins else None
        # Web-console bridge: the browser talks to this API with the
        # owner token; this server talks to the bot process's console
        # adapter (real partner runtime) with the console credential,
        # which therefore never reaches the browser. Defaults derive
        # from chat.web_console_* settings; explicit args win (tests,
        # split hosts). An invalid origin disables the bridge with an
        # honest misconfigured verdict instead of being echoed back.
        chat_settings = getattr(
            getattr(context, "settings", None), "chat", None)
        if console_origin is None:
            if chat_settings is not None and getattr(
                    chat_settings, "web_console_enabled", True):
                host = str(getattr(chat_settings, "web_console_host",
                                   "127.0.0.1") or "127.0.0.1")
                if host in ("0.0.0.0", "::", "[::]"):
                    host = "127.0.0.1"
                port = int(getattr(chat_settings, "web_console_port",
                                   8791) or 8791)
                console_origin = f"http://{host}:{port}"
            else:
                console_origin = ""
        if console_token is None:
            console_token = str(getattr(
                chat_settings, "web_console_token", "") or "")
        self.console_origin, self._console_misconfigured = \
            _validate_console_origin(console_origin)
        self._console_token = str(console_token or "")
        self.console_timeout = max(0.1, float(console_timeout))
        self._tls = threading.local()
        # Last GPU-attestation allocation (monotonic): /gpu/attest is
        # public like /live, so the throttle below — not bearer auth —
        # bounds proof allocations to one per ATTEST_THROTTLE_S.
        self._attest_last_at: float = 0.0
        # One render at a time on /gpu/imggen: the GPU is a bounded
        # resource, so a second render while one is in flight gets
        # 429 instead of queueing behind it.
        self._imggen_lock = threading.Lock()
        self._routes: dict[tuple[str, str], Callable[..., Any]] = {}
        # (method, path) keys whose handler declares a ``raw_body`` keyword
        # and therefore receives the raw request bytes (see ``route``):
        # HMAC verification must run over the exact bytes the sender
        # signed, never a re-encoding of the parsed JSON.
        self._routes_raw_body: dict[tuple[str, str], bool] = {}
        # (method, path) keys whose handler declares a ``headers``
        # keyword and therefore receives the request headers (see
        # ``route``): a provider signature that travels in a header
        # (``X-Hub-Signature-256``, ``Stripe-Signature``) can only be
        # verified when the handler sees it.
        self._routes_headers: dict[tuple[str, str], bool] = {}
        # (method, path) -> human description, surfaced by GET /docs.
        self._route_docs: dict[tuple[str, str], str] = {}
        # (method, path) keys that skip bearer auth entirely — tokenless
        # liveness only. Anything registered here must return a static
        # payload with no DB, version, or provider facts (see /live).
        self._public_routes: set[tuple[str, str]] = set()
        # (method, path) keys whose handler accepts a JSON *array* body
        # (JSON-RPC batch) as well as an object — the protocol mounts
        # (POST /mcp, POST /acp) register here. Every other route keeps
        # the object-only rule.
        self._batch_routes: set[tuple[str, str]] = set()
        self._register_defaults()

    # ── principals ─────────────────────────────────────────────────────────

    def resolve_principal(self, authorization: str) -> Principal | None:
        """Map an ``Authorization`` header to a principal.

        Returns ``None`` when the request must be rejected (token configured
        but the presented token is missing/unknown) — the caller turns that
        into a 401.
        """
        presented = ""
        # The auth scheme is case-insensitive (RFC 9110); a
        # client sending "bearer <token>" is not unauthenticated.
        if authorization[:7].lower() == "bearer ":
            presented = authorization[7:].strip()
        if self.token:
            if presented and hmac.compare_digest(presented, self.token):
                return OWNER_PRINCIPAL
            if presented:
                for tok, principal in self.principals.items():
                    if hmac.compare_digest(presented, tok):
                        return principal
            return None
        # No owner token configured: open local mode. A known extra principal
        # token still resolves to its grant; anything else gets the bounded
        # default — never full power by accident.
        if presented:
            for tok, principal in self.principals.items():
                if hmac.compare_digest(presented, tok):
                    return principal
        return self.default_principal

    def _current_principal(self) -> Principal:
        return getattr(self._tls, "principal", None) or self.default_principal

    def _inflight_principal(self) -> Principal | None:
        """The principal resolved for the request this thread is currently
        handling, or ``None`` when no request is in flight on it. Mounted
        protocol servers (MCP/ACP) resolve through this so an HTTP request
        runs under ITS principal — never a server-wide default."""
        return getattr(self._tls, "principal", None)

    def _limit_for(self, principal_name: str) -> float:
        """Requests/minute for ``principal_name``; 0 means unlimited.

        The owner principal is always exempt — whoever holds the owner
        token runs the machine and must not be throttled by it.
        """
        if principal_name == OWNER_PRINCIPAL.name:
            return 0
        return self.rate_limits.get(principal_name, self.rate_limit_per_minute)


    # ── web console bridge (real Devon, not the model router) ──────

    def _require_owner(self) -> None:
        # The console seat is the operator seat: slash commands and
        # owner settings run there. A bounded/local or named
        # principal must never reach it through this bridge.
        if self._current_principal().name != OWNER_PRINCIPAL.name:
            raise CapabilityDenied(
                "web console is owner-only: use the owner API token")

    def _console_call(self, method: str, path: str,
                      body: dict[str, Any] | None = None,
                      ) -> tuple[int, dict[str, Any]]:
        """One call to the bot process's console adapter.

        Honest failure states, no credential leakage: unconfigured /
        misconfigured / unreachable / upstream-auth / upstream-error
        are distinct codes, and neither the console credential nor
        the configured origin is ever returned to the browser.
        """
        if self._console_misconfigured:
            return 503, {"ok": False, "code": "console_misconfigured",
                         "error": "web console bridge is misconfigured "
                                  "on the server (invalid console origin)"}
        if not self.console_origin:
            return 503, {"ok": False, "code": "console_not_configured",
                         "error": "web console is not configured: enable "
                                  "chat.web_console_enabled and run the "
                                  "bot process with the web surface"}
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Accept": "application/json"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        if self._console_token:
            headers["X-Console-Token"] = self._console_token
        request = urllib.request.Request(
            self.console_origin + path, data=data, method=method,
            headers=headers)
        try:
            with urllib.request.urlopen(
                    request, timeout=self.console_timeout) as resp:
                raw = resp.read(1_000_001)
                status = resp.status
        except urllib.error.HTTPError as exc:
            if exc.code == 403:
                return 502, {"ok": False, "code": "console_auth_failed",
                             "error": "Devon's console rejected the "
                                      "server-side console credential; "
                                      "check chat.web_console_token "
                                      "matches in both processes"}
            if exc.code in (400, 413):
                # The adapter's own validation verdict (bad
                # attachment, oversized upload, bad cursor) is
                # the honest answer for the browser, relayed
                # redacted — collapsing it into a generic 502
                # would hide exactly what the owner must fix.
                try:
                    payload = json.loads(
                        exc.read(100_001) or b"{}")
                except (ValueError, OSError):
                    payload = None
                if isinstance(payload, dict) and payload.get("error"):
                    return exc.code, _redact_secret(
                        payload, self._console_token)
            return 502, {"ok": False, "code": "console_upstream_error",
                         "error": f"Devon's console answered "
                                  f"{exc.code} for {method} "
                                  f"{path.split('?', 1)[0]}"}
        except (urllib.error.URLError, TimeoutError, OSError):
            return 503, {"ok": False, "code": "console_unreachable",
                         "error": "Devon's console is unreachable: is "
                                  "the bot process running with the "
                                  "web surface enabled?"}
        if len(raw) > 1_000_000:
            return 502, {"ok": False, "code": "console_upstream_error",
                         "error": "Devon's console reply was oversized"}
        try:
            payload = json.loads(raw or b"{}")
        except ValueError:
            payload = None
        if not isinstance(payload, dict):
            return 502, {"ok": False, "code": "console_upstream_error",
                         "error": "Devon's console returned a "
                                  "non-JSON reply"}
        return status, _redact_secret(payload, self._console_token)

    def _console_media_call(self, media_id: str,
                            range_header: str = "",
                            ) -> tuple[int, Any]:
        """Relay one media reply's bytes from the console adapter.

        Same honesty rules as :meth:`_console_call`: distinct codes
        for unconfigured / misconfigured / unreachable / auth, the
        console credential and origin never reach the browser, and
        expired media is a distinct 410 ``media_unavailable`` — not a
        generic upstream failure. The browser authenticates to this
        API with its owner header; no credential ever rides a media
        URL. The body streams chunk-by-chunk from the adapter to
        the browser (Range forwarded, 206 relayed), so progressive
        playback and seeking work without buffering the file here.
        """
        if self._console_misconfigured:
            return 503, {"ok": False, "code": "console_misconfigured",
                         "error": "web console bridge is misconfigured "
                                  "on the server (invalid console origin)"}
        if not self.console_origin:
            return 503, {"ok": False, "code": "console_not_configured",
                         "error": "web console is not configured: enable "
                                  "chat.web_console_enabled and run the "
                                  "bot process with the web surface"}
        range_text = (range_header or "").strip()
        if range_text:
            match = re.match(r"^bytes=(\d*)-(\d*)$", range_text)
            if not match or not (match.group(1) or match.group(2)) \
                    or (not match.group(1)
                        and int(match.group(2)) == 0):
                # Malformed / multi-range / empty-suffix: honest
                # 416 before upstream, never a silent full-body 200
                # the player would misread as a seek answer.
                return 416, {"ok": False,
                             "code": "media_range_invalid",
                             "error": "that byte range is outside "
                                      "this media"}
        headers = {"Accept": "*/*"}
        if self._console_token:
            headers["X-Console-Token"] = self._console_token
        if range_text:
            headers["Range"] = range_text
        request = urllib.request.Request(
            self.console_origin + "/console/media?id=" + media_id,
            method="GET", headers=headers)
        try:
            resp = urllib.request.urlopen(
                request, timeout=self.console_timeout)
            status = resp.status
            upstream_headers = resp.headers
        except urllib.error.HTTPError as exc:
            if exc.code == 403:
                return 502, {"ok": False, "code": "console_auth_failed",
                             "error": "Devon's console rejected the "
                                      "server-side console credential; "
                                      "check chat.web_console_token "
                                      "matches in both processes"}
            if exc.code in (404, 410):
                return 410, {"ok": False, "code": "media_unavailable",
                             "error": "this media expired or is no "
                                      "longer available"}
            if exc.code == 416:
                return 416, {"ok": False, "code": "media_range_invalid",
                             "error": "that byte range is outside "
                                      "this media"}
            return 502, {"ok": False, "code": "console_upstream_error",
                         "error": f"Devon's console answered "
                                  f"{exc.code} for GET /console/media"}
        except (urllib.error.URLError, TimeoutError, OSError):
            return 503, {"ok": False, "code": "console_unreachable",
                         "error": "Devon's console is unreachable: is "
                                  "the bot process running with the "
                                  "web surface enabled?"}
        # Bound before streaming a byte: the declared slice length
        # and, on a 206, the declared total must both fit the cap.
        # A larger upstream body is an honest 502, never a truncated
        # "success" the player would treat as complete media.
        declared = str(
            upstream_headers.get("Content-Length", "")).strip()
        content_length = int(declared) if declared.isdigit() else None
        content_range = str(
            upstream_headers.get("Content-Range", "")).strip()
        range_match = re.match(
            r"^bytes (\d+)-(\d+)/(\d+)$", content_range)
        if (content_length is not None
                and content_length > _CONSOLE_MEDIA_MAX_BYTES) or (
                range_match
                and int(range_match.group(3))
                > _CONSOLE_MEDIA_MAX_BYTES):
            resp.close()
            return 502, {"ok": False, "code": "console_upstream_error",
                         "error": "Devon's console media reply was "
                                  "oversized"}
        mime = str(upstream_headers.get("Content-Type", "")
                   ).split(";", 1)[0].strip().lower()
        if mime not in _CONSOLE_MEDIA_MIME_ALLOW:
            mime = "application/octet-stream"
        # Rebuild the disposition from a sanitized filename: upstream
        # header text is never relayed verbatim into a response.
        # RFC 5987 filename* carries the real name (the adapter's
        # filename="..." is only its ASCII fallback -- reading that
        # alone renamed every Korean/emoji photo to ___.png).
        disposition = str(
            upstream_headers.get("Content-Disposition", ""))
        star_match = re.search(
            r"filename\*\s*=\s*[^';]*''([^;]+)",
            disposition, re.I)
        name_match = re.search(
            r'filename\s*=\s*"([^"]{1,400})"'
            r"|filename\s*=\s*([^;\s]{1,400})",
            disposition, re.I)
        raw_name = ""
        if star_match:
            raw_name = unquote(
                star_match.group(1).strip().strip('"'),
                errors="replace")
        elif name_match:
            raw_name = (name_match.group(1)
                        or name_match.group(2) or "")
        name = _disposition_name(raw_name, "media")
        inline = disposition.lower().startswith("inline") and (
            mime.startswith(("image/", "audio/", "video/"))
            or mime == "application/pdf")
        extra = {
            "Content-Disposition": _content_disposition(
                "inline" if inline else "attachment",
                name),
            "Accept-Ranges": "bytes",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        }
        if status == 206 and range_match:
            extra["Content-Range"] = content_range
            if content_length is None:
                content_length = (int(range_match.group(2))
                                  - int(range_match.group(1)) + 1)

        def _chunks() -> Iterable[bytes]:
            sent = 0
            try:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    sent += len(chunk)
                    if sent > _CONSOLE_MEDIA_MAX_BYTES:
                        # Upstream lied about its length: stop the
                        # relay rather than buffer or bless it. The
                        # short body fails the client's length check
                        # honestly instead of posing as complete.
                        _log.warning(
                            "console media relay exceeded cap "
                            "mid-stream; truncating relay")
                        break
                    yield chunk
            finally:
                resp.close()

        return status, RawResponse(
            content_type=mime, headers=extra, stream=_chunks(),
            content_length=content_length)

    def dispatch(
        self,
        method: str,
        path: str,
        body: dict[str, Any],
        query: dict[str, str],
        principal: Principal | None = None,
        raw_body: bytes = b"",
        headers: dict[str, str] | None = None,
    ) -> tuple[int, Any]:
        """Route a request and learn from its outcome.

        Thin wrapper over :meth:`_dispatch_inner`: every dispatched
        outcome — success AND failure — records into the shared
        department-learning contract under its true label via
        ``nomorals.api.department.note_dispatch`` (2xx/3xx success,
        401/402/403/429 denied access-path, other 4xx failure, 5xx
        errored; the static ``/live`` probe does no work and is not
        recorded).  Recording is fail-open and never blocks or
        breaks dispatch.
        """
        started = time.monotonic()
        status, payload = self._dispatch_inner(
            method, path, body, query, principal=principal,
            raw_body=raw_body, headers=headers)
        try:
            from .department import note_dispatch

            note_dispatch(
                method, path, status,
                latency_ms=(time.monotonic() - started) * 1000.0,
                known_route=(method.upper(), path) in self._routes,
                principal_name=(principal.name if principal is not None
                                else self.default_principal.name))
        except Exception:  # noqa: BLE001 - learning never breaks work
            _log.debug("api dispatch learning unavailable",
                       exc_info=True)
        return status, payload

    def _dispatch_inner(
        self,
        method: str,
        path: str,
        body: dict[str, Any],
        query: dict[str, str],
        principal: Principal | None = None,
        raw_body: bytes = b"",
        headers: dict[str, str] | None = None,
    ) -> tuple[int, Any]:
        """Route a request. ``principal`` defaults to the bounded default
        principal, so direct callers get the safe grant, never ``all()``.
        ``raw_body`` is the exact request bytes as received (``b""`` for
        direct callers that never saw the wire); routes whose handler
        declares a ``raw_body`` keyword receive it, so HMAC verification
        can run over the bytes the sender signed instead of a re-encoding
        of the parsed JSON. ``headers`` is the request headers as received
        (``None`` for direct callers); routes whose handler declares a
        ``headers`` keyword receive them with keys lowercased (HTTP header
        names are case-insensitive), so a provider signature that travels
        in a header (``X-Hub-Signature-256``, ``Stripe-Signature``) can be
        verified. Every other handler keeps the plain ``(body, query)``
        call shape."""
        refusal = _credential_query_refusal(query)
        if refusal is not None:
            return refusal
        handler = self._routes.get((method.upper(), path))
        if handler is None:
            # A known path under a different method is 405, not 404 — the
            # resource exists, the verb does not.
            allowed = sorted({m for (m, p) in self._routes if p == path})
            if allowed:
                return 405, {
                    "error": f"method {method.upper()} not allowed for {path}",
                    "kind": "MethodNotAllowed",
                    "allow": allowed,
                }
            return 404, {"error": f"no route {method} {path}"}
        effective = principal if principal is not None \
            else self.default_principal
        if getattr(effective, "tenant_id", ""):
            for source in (body if isinstance(body, dict) else {},
                           query or {}):
                for key in _TENANT_ADDRESS_KEYS:
                    addressed = source.get(key)
                    if addressed not in (None, ""):
                        try:
                            _require_tenant(effective,
                                            str(addressed))
                        except CapabilityDenied as exc:
                            return 403, {
                                "error": str(exc),
                                "kind": "CapabilityDenied"}
        previous = getattr(self._tls, "principal", None)
        self._tls.principal = effective
        try:
            try:
                kwargs: dict[str, Any] = {}
                if self._routes_raw_body.get((method.upper(), path)):
                    kwargs["raw_body"] = raw_body
                if self._routes_headers.get((method.upper(), path)):
                    kwargs["headers"] = {
                        str(k).lower(): v
                        for k, v in (headers or {}).items()
                    }
                result = handler(body, query, **kwargs)
                # A handler may return (status, payload) to answer a
                # non-200 with its own structured body (wave 21
                # deployment probe: 400/409/429/503 failure shapes
                # that must stay machine-readable, not collapse into
                # a generic error envelope).  Plain payloads keep
                # the historic 200.
                if (isinstance(result, tuple) and len(result) == 2
                        and isinstance(result[0], int)
                        and not isinstance(result[0], bool)
                        and 100 <= result[0] <= 599):
                    return result[0], result[1]
                return 200, result
            except CapabilityDenied as exc:
                return 403, {"error": str(exc) or "capability denied",
                             "kind": "CapabilityDenied"}
            except PaymentRequired as exc:
                # 402: the wallet cannot cover the price. The amounts
                # ride as extension members so a client can say
                # exactly how much more is needed.
                payload: dict[str, Any] = {
                    "error": str(exc) or "payment required",
                    "kind": "PaymentRequired",
                }
                payload.update(exc.details)
                return 402, payload
            except ServiceUnavailable as exc:
                return 503, {"error": str(exc) or "service unavailable",
                             "kind": "ServiceUnavailable"}
            except NoMoralsError as exc:
                outcome = classify(exc)
                return (429 if outcome.retryable else 400), {
                    "error": outcome.message,
                    "kind": type(exc).__name__,
                }
            except (ValueError, TypeError) as exc:
                # Input-shape errors: handlers parse body/query
                # fields (float(body["temperature"]), int(limit),
                # message shapes) and garbage input raises here.
                # That is the client's mistake, not a server bug —
                # answer 400 naming the bad value instead of a
                # bare 500 {"error": "ValueError"} no client can
                # act on. Logged so a genuine internal ValueError
                # still leaves a trail; every other exception
                # keeps the honest 500 below.
                _log.warning(
                    "api bad input on %s %s: %s", method, path, exc)
                return 400, {
                    "error": str(exc)[:300] or "bad input",
                    "kind": "bad_input",
                }
            except Exception as exc:  # noqa: BLE001 - never leak a traceback to a client
                _log.exception("api error on %s %s", method, path)
                return 500, {"error": type(exc).__name__}
        finally:
            self._tls.principal = previous

    def route(self, method: str, path: str, *, description: str = "",
              public: bool = False):
        def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
            key = (method.upper(), path)
            existing = self._routes.get(key)
            if existing is not None and existing is not fn:
                # Wave 22: silently overwriting a route let a
                # later registration replace a handler AND flip
                # it public (auth downgrade). Duplicate
                # registration is a wiring bug; fail loudly.
                raise ValueError(
                    f"route {key[0]} {key[1]} already registered")
            self._routes[key] = fn
            # A handler that declares a ``raw_body`` keyword opts into
            # receiving the raw request bytes at dispatch time (HMAC
            # verification must run over the bytes the sender signed).
            # A handler that declares a ``headers`` keyword opts into
            # receiving the request headers the same way (a provider
            # signature that travels in a header). Every other handler
            # keeps the (body, query) call shape.
            try:
                params = inspect.signature(fn).parameters
                self._routes_raw_body[key] = "raw_body" in params
                self._routes_headers[key] = "headers" in params
            except (TypeError, ValueError):
                self._routes_raw_body[key] = False
                self._routes_headers[key] = False
            # An explicit description wins; otherwise fall back to the
            # handler's name so /docs never shows a blank line.
            self._route_docs[key] = description or fn.__name__
            if public:
                self._public_routes.add(key)
            return fn

        return decorator

    # ── routes ───────────────────────────────────────────────────────────────

    def _register_defaults(self) -> None:
        context = self.context
        server = self

        @self.route("GET", "/live", public=True,
                   description="Tokenless liveness probe for dumb supervisors "
                               "(systemd, Docker HEALTHCHECK): static "
                               "{\"ok\": true}, no auth, no DB, no version, "
                               "no provider facts")
        def live(body: dict[str, Any], query: dict[str, str]) -> dict[str, Any]:
            # Deliberately static: a supervisor only needs alive/dead.
            # Anything informative (providers, beacon state, last_error)
            # stays behind the bearer token on /health.
            return {"ok": True}

        @self.route("GET", "/gpu/attest", public=True,
                   description="Forwarded-GPU VRAM attestation: prove this "
                               "host has a CUDA GPU by measuring it and "
                               "allocating the challenged bytes on it "
                               "(core.gpu protocol — a client believes the "
                               "answer only when the receipt verifies)")
        def gpu_attest(body: dict[str, Any],
                       query: dict[str, str]) -> dict[str, Any]:
            # Public like /live — the attesting client is the owner's
            # own Devon on another box, and there is no shared secret
            # between the two yet. The throttle below is the guard:
            # one proof allocation per ATTEST_THROTTLE_S, so the
            # endpoint cannot be hammered into repeated allocations.
            # The API server binds loopback by default; do not expose
            # it to the open internet without bearer auth in front
            # of it. The answer carries no secrets, no DB access, and
            # no state beyond a transient allocation freed before the
            # response is sent.
            from ..core import gpu as gpu_mod

            challenge = (query.get("challenge") or "").strip()
            if (not challenge or len(challenge) > 64
                    or len(challenge) % 2
                    or any(c not in "0123456789abcdefABCDEF"
                           for c in challenge)):
                raise NoMoralsError(
                    "challenge is required (16-32 bytes, hex)")
            try:
                n_bytes = int(query.get("bytes")
                              or str(gpu_mod.ATTEST_PROOF_BYTES))
            except ValueError:
                raise NoMoralsError("bytes must be an integer") from None
            if (n_bytes < gpu_mod.ATTEST_MIN_BYTES
                    or n_bytes > gpu_mod.ATTEST_MAX_BYTES):
                raise NoMoralsError(
                    "bytes must be between "
                    f"{gpu_mod.ATTEST_MIN_BYTES} and "
                    f"{gpu_mod.ATTEST_MAX_BYTES}")
            now = time.monotonic()
            if now - server._attest_last_at < gpu_mod.ATTEST_THROTTLE_S:
                raise RateLimited(
                    "attestation throttled: one proof allocation per "
                    f"{int(gpu_mod.ATTEST_THROTTLE_S)}s",
                    retry_after=gpu_mod.ATTEST_THROTTLE_S)
            server._attest_last_at = now
            return gpu_mod.probe_attestation(challenge, n_bytes)

        @self.route("POST", "/gpu/imggen", public=True,
                   description="Text-to-image on this host's GPU for "
                               "another Devon whose own box cannot "
                               "render (remote render routing — bearer "
                               "NM_MEDIA_REMOTE_TOKEN required; closed "
                               "by default when unset, tokenless only "
                               "via explicit trusted-loopback opt-in)")
        def gpu_imggen(body: dict[str, Any],
                       query: dict[str, str],
                       headers: dict[str, str] | None = None) -> Any:
            # public=True only skips the API principal check: this
            # endpoint has its own shared-secret guard. When
            # NM_MEDIA_REMOTE_TOKEN is set (same value on the client
            # box), a matching Authorization: Bearer token is required
            # — verified constant-time before body validation, the
            # one-render lock, or any GPU work. Missing/wrong → 401;
            # a configured-but-too-short token → 503 (fail closed,
            # never silently public). Unset is closed by default
            # (503); tokenless loopback trust requires the explicit
            # NM_MEDIA_REMOTE_TRUSTED_LOOPBACK=1 opt-in, which never
            # bypasses a configured token.
            # The render runs Studio.generate with remote routing
            # disabled — a forwarded request is never forwarded on.
            from ..media.imggen import ImgGenError
            from ..media.imggen.remote import (
                REMOTE_TOKEN_ENV,
                REMOTE_TRUSTED_ENV,
                serve_render,
                validate_render_params,
                verify_remote_authorization,
            )

            verdict = verify_remote_authorization(
                (headers or {}).get("authorization", ""))
            if verdict == "unauthorized":
                return 401, {
                    "error": "missing or invalid remote-render token",
                    "kind": "Unauthorized",
                }
            if verdict == "misconfigured":
                return 503, {
                    "error": f"{REMOTE_TOKEN_ENV} is set but too "
                             "short — remote render refused",
                    "kind": "ServiceUnavailable",
                }
            if verdict == "unconfigured":
                return 503, {
                    "error": f"{REMOTE_TOKEN_ENV} is not set — "
                             "remote render refused (set it, or "
                             f"{REMOTE_TRUSTED_ENV}=1 for explicit "
                             "trusted-loopback only)",
                    "kind": "ServiceUnavailable",
                }

            params = validate_render_params(body)
            prompt = params.pop("prompt")
            if not server._imggen_lock.acquire(blocking=False):
                raise RateLimited(
                    "a render is already running on this GPU host — "
                    "try again shortly",
                    retry_after=60.0)
            try:
                return serve_render(prompt, **params)
            except ImgGenError as exc:
                # ImgGenError is not a NoMoralsError, so dispatch
                # would answer 500 with only the type name — the
                # client needs the reason.
                raise NoMoralsError(str(exc)) from exc
            finally:
                server._imggen_lock.release()

        # ── Inference jobs (/v1/jobs) ─────────────────────────────
        # Async generation jobs with tokens, polling, provider
        # webhooks and wallet gating (core.inference_jobs — the
        # artcraft-services job-system pattern). The job token is a
        # capability, so it rides the X-Job-Token header (batch:
        # X-Job-Tokens), never the query string — dispatch refuses
        # credential query parameters on every route. The router
        # matches exact paths only, so no path parameter either.
        @self.route(
            "POST", "/v1/jobs",
            description="Submit an inference job: validate, price, bill "
                        "the wallet, record the job and return its token "
                        "(jinf_…). A wallet that cannot cover the price "
                        "answers 402 with required/available/shortfall; a "
                        "reused idempotency_token is rejected as a duplicate.")
        def jobs_submit(body: dict[str, Any],
                        query: dict[str, str]) -> dict[str, Any]:
            store = _inference_job_store(server)
            data = body or {}
            params = dict(data.get("params") or {})
            for key in ("duration_seconds", "aspect_ratio", "resolution",
                        "generate_audio", "negative_prompt"):
                if key in data and key not in params:
                    params[key] = data[key]
            try:
                max_attempts = int(data.get("max_attempts") or 3)
            except (TypeError, ValueError):
                raise NoMoralsError(
                    "max_attempts must be an integer") from None
            job = store.submit(
                str(data.get("category") or ""),
                str(data.get("model") or ""),
                str(data.get("prompt") or ""),
                params=params,
                idempotency_token=(str(data.get("idempotency_token") or "")
                                   or None),
                webhook_url=(str(data.get("webhook_url") or "") or None),
                webhook_secret=(str(data.get("webhook_secret") or "")
                                or None),
                max_attempts=max_attempts,
            )
            return {"success": True,
                    "inference_job_token": job.token,
                    "all_job_tokens": [job.token]}

        @self.route(
            "GET", "/v1/jobs",
            description="Poll inference-job status: X-Job-Token header "
                        "for one job, X-Job-Tokens: a,b header for a "
                        "batch. Keep polling while "
                        "the state is pending, started or attempt_failed; "
                        "complete_success, complete_failure, dead, "
                        "cancelled_by_user and cancelled_by_system are "
                        "terminal. A finished job's result carries the "
                        "media links (cdn_url).")
        def jobs_status(body: dict[str, Any],
                        query: dict[str, str],
                        headers: dict[str, str] | None = None,
                        ) -> dict[str, Any]:
            store = _inference_job_store(server)
            hdrs = headers or {}
            tokens = str(hdrs.get("x-job-tokens") or "").strip()
            if tokens:
                asked = [t.strip() for t in tokens.split(",") if t.strip()]
                if not asked:
                    raise NoMoralsError(
                        "X-Job-Tokens must name at least one job")
                return store.job_status_batch(asked)
            token = str(hdrs.get("x-job-token") or "").strip()
            if not token:
                raise NoMoralsError(
                    "job token is required — send it in the "
                    "X-Job-Token header (batch: X-Job-Tokens), "
                    "never in the URL")
            return store.job_status(token)

        @self.route(
            "POST", "/v1/jobs/cancel",
            description="Cancel a live inference job: {token, by} with by "
                        "one of 'user' (default) or 'system'. Terminal "
                        "jobs cannot be cancelled.")
        def jobs_cancel(body: dict[str, Any],
                        query: dict[str, str]) -> dict[str, Any]:
            store = _inference_job_store(server)
            data = body or {}
            token = str(data.get("token") or "").strip()
            if not token:
                raise NoMoralsError("token is required")
            job = store.cancel(token, by=str(data.get("by") or "user"))
            return {"success": True, "state": job.to_state()}

        @self.route(
            "POST", "/v1/jobs/webhook",
            description="Provider webhook: a generation provider calls "
                        "back when its work starts, progresses, succeeds "
                        "or fails. Body names the provider, its job id and "
                        "the event; when a secret is registered for the "
                        "provider the X-Webhook-Signature header (HMAC-"
                        "SHA256 over the raw body) is required. Delivery "
                        "is idempotent by event id — a replay returns the "
                        "first outcome without moving the job twice.")
        def jobs_webhook(body: dict[str, Any],
                         query: dict[str, str],
                         raw_body: bytes = b"",
                         headers: dict[str, str] | None = None
                         ) -> dict[str, Any]:
            store = _inference_job_store(server)
            data = body or {}
            provider = str(data.get("provider") or "").strip()
            signature = (headers or {}).get("x-webhook-signature", "")
            return store.receive_provider_webhook(
                provider, data, signature=signature, raw_body=raw_body)

        @self.route(
            "GET", "/v1/jobs/wallet",
            description="Inference-job wallet balance: attached (a funded "
                        "wallet exists, so the 402 gate is live) or "
                        "unavailable (no wallet attached — jobs run "
                        "unbilled).")
        def jobs_wallet(body: dict[str, Any],
                        query: dict[str, str]) -> dict[str, Any]:
            store = _inference_job_store(server)
            wallet = store.wallet()
            if wallet is None:
                return {"success": True, "attached": False,
                        "balance": None, "wallet": "unavailable"}
            return {"success": True, "attached": True,
                    "balance": wallet.balance(),
                    "bills": wallet.bills()[-20:]}

        @self.route(
            "POST", "/v1/jobs/wallet/credit",
            description="Fund the inference-job wallet: {amount, note}. "
                        "Funding attaches the wallet — from then on every "
                        "submit is billed and an empty wallet answers 402. "
                        "Owner configuration (SYS_CONFIG).")
        def jobs_wallet_credit(body: dict[str, Any],
                               query: dict[str, str]) -> dict[str, Any]:
            _require_capability(server._current_principal(),
                                Capability.SYS_CONFIG)
            from ..core.inference_jobs import WalletStore

            store = _inference_job_store(server)
            data = body or {}
            try:
                amount = int(data.get("amount"))
            except (TypeError, ValueError):
                raise NoMoralsError(
                    "amount must be a positive integer") from None
            wallet = store.wallet()
            if wallet is None:
                data_dir = _inference_data_dir(server)
                path = (os.path.join(data_dir, "inference_wallet.json")
                        if data_dir else None)
                wallet = WalletStore(path)
                store.attach_wallet(wallet)
            entry = wallet.credit(amount, note=str(data.get("note") or ""))
            return {"success": True, "balance": wallet.balance(),
                    "credit": entry}

        @self.route("POST", "/site/publish",
                    description="Publish Devon's web presence (her page + "
                                "the claimed groups' rules pages) to the "
                                "two configured WordPress sites; an "
                                "unconfigured site reports exactly that "
                                "(sys.config)")
        def site_publish(body: dict[str, Any],
                         query: dict[str, str]) -> dict[str, Any]:
            # Publishing to external sites is owner configuration
            # work — the same capability that guards /pair.
            _require_capability(server._current_principal(),
                                Capability.SYS_CONFIG)
            from ..social.site import (_surface_for_context,
                                       _titles_for_context,
                                       claimed_group_keys,
                                       publish_to_wordpress)

            settings = getattr(context, "settings", None)
            web = getattr(settings, "web", None)
            surface = _surface_for_context(context)
            titles = _titles_for_context(
                context, claimed_group_keys(surface))
            report = publish_to_wordpress(
                web, surface,
                bot_username=getattr(web, "bot_username", "") or "",
                titles=titles)
            return {"sites": report}

        @self.route("GET", "/ready",
                   description="Readiness probe (authenticated): 200 when "
                               "the database answers, 503 problem when it "
                               "cannot. Liveness stays on tokenless /live.")
        def ready(body: dict[str, Any], query: dict[str, str]) -> dict[str, Any]:
            db = getattr(context, "db", None)
            if db is None:
                raise ServiceUnavailable("no database configured")
            try:
                db.query("SELECT 1")
            except Exception as exc:  # noqa: BLE001 - readiness must degrade
                raise ServiceUnavailable(
                    f"database unreachable: {exc}") from exc
            return {"ok": True}

        @self.route("GET", "/health", description="Health check: version, schema, process and bot runtime state")
        def health(body: dict[str, Any], query: dict[str, str]) -> dict[str, Any]:
            db = getattr(context, "db", None)
            schema = 0
            if db is not None:
                # The migration table is the source of truth; PRAGMA user_version
                # is never written, so reading it reported 0 forever.
                from ..storage.schema import MigrationRunner

                schema = MigrationRunner(db).current_version()
            payload: dict[str, Any] = {
                "version": __version__,
                "ok": True,
                "schema_version": schema,
                # Local-only facts — no network, no model calls, safe for a
                # supervisor to poll every few seconds.
                "pid": os.getpid(),
                "uptime_s": round(
                    time.time() - getattr(context, "started_at", time.time()), 1
                ),
            }
            router = getattr(context, "router", None)
            try:
                payload["providers"] = list(router.providers()) if router else []
            except Exception:  # noqa: BLE001 - health must degrade, not 500
                payload["providers"] = []
            # Is the chat bot (partner runtime) alive in this home? The
            # runtime writes a status beacon every 10s and marks it stopped
            # on a clean shutdown; SIGTERM now takes the same path.
            try:
                from ..agents.beacon import ALIVE_WINDOW_S, read_status

                home = getattr(getattr(context, "settings", None), "home", "")
                state, age = read_status(home) if home else (None, None)
                runtime: dict[str, Any] = {"state": "not_running"}
                if state is not None:
                    if state.get("stopped"):
                        runtime = {"state": "stopped"}
                    elif age is not None and age <= ALIVE_WINDOW_S:
                        runtime = {
                            "state": "alive",
                            "uptime_s": state.get("uptime_s"),
                        }
                    else:
                        runtime = {"state": "stale"}
                    if age is not None:
                        runtime["beacon_age_s"] = round(age, 1)
                    if state.get("last_error"):
                        runtime["last_error"] = str(state["last_error"])[:200]
                    # OS control plane (gap R1-14): the kernel's restart
                    # ledger rides the beacon, so a dead service coming
                    # back is visible here. Absent when the bot runs
                    # without a kernel (or an old beacon).
                    if isinstance(state.get("kernel"), dict):
                        runtime["kernel"] = state["kernel"]
                payload["runtime"] = runtime
            except Exception:  # noqa: BLE001 - health must degrade, not 500
                payload["runtime"] = {"state": "unknown"}
            return payload

        @self.route("GET", "/models", description="List registered LLM models plus registry stats")
        def models(body: dict[str, Any], query: dict[str, str]) -> dict[str, Any]:
            _require_capability(server._current_principal(), Capability.DB_READ)
            from ..llm.registry import ModelRegistry

            registry = ModelRegistry(context.db)
            return {"stats": registry.stats(),
                    "models": [r.__dict__ for r in registry.list(limit=100)]}

        @self.route("GET", "/tools", description="List tool schemas the principal's grant may call")
        def tools(body: dict[str, Any], query: dict[str, str]) -> dict[str, Any]:
            # Filtered to the caller's grant, like ACP's devon/tools: the
            # catalog must not advertise tools this principal cannot call.
            principal = server._current_principal()
            return {"tools": context.tools.register_builtins().schemas(
                capabilities=principal.grant)}

        # Trigger webhooks (nomorals/triggers): POST /triggers/webhook.
        # The server (L7) imports triggers (L5) — downward, layering-safe.
        # Guarded so a triggers problem never breaks the API server.
        try:
            from ..triggers.webhook import register_trigger_routes

            register_trigger_routes(self, context)
        except Exception:  # noqa: BLE001 - webhook routes are additive
            _log.warning("trigger webhook routes not registered", exc_info=True)

        # Control plane (nomorals/hub): GET/POST /control/* — one
        # discovery/routing surface over the organs that already exist.
        # Same guarded shape as the trigger routes above.
        try:
            from .control_routes import register_control_routes

            register_control_routes(self, context)
        except Exception:  # noqa: BLE001 - control routes are additive
            _log.warning("control routes not registered", exc_info=True)

        # Vision department (nomorals/vision): GET/POST /vision/* —
        # the full department surface (status/doctor/metrics, native
        # analyze/metadata/layout, model describe/read-text/locate/
        # compare/extract/screen/screenshot, parallel batch).
        # Same guarded shape as the control routes above.
        try:
            from .vision_routes import register_vision_routes

            register_vision_routes(self, context)
        except Exception:  # noqa: BLE001 - vision routes are additive
            _log.warning("vision routes not registered", exc_info=True)

        # API department itself (nomorals/api/department): GET /api/*
        # catalog/OpenAPI/metrics/health/doctor/learning + POST
        # /api/batch parallel dispatch. Same guarded shape as above.
        try:
            from .department import register_api_department_routes

            register_api_department_routes(self, context)
        except Exception:  # noqa: BLE001 - department routes are additive
            _log.warning("api department routes not registered",
                         exc_info=True)

        # Department health routes (nomorals/api/department_routes):
        # GET /<department>/health|metrics|learning for the wave-14
        # corporations + GET /departments/health parallel sweep.
        # Same guarded shape as above.
        try:
            from .department_routes import register_department_routes

            register_department_routes(self, context)
        except Exception:  # noqa: BLE001 - department routes additive
            _log.warning("department health routes not registered",
                         exc_info=True)

        # Deployment endpoints (nomorals/api/deployment_routes):
        # GET /version + POST /probe/whatsapp-selfchat — the
        # deployment side of the live-proof campaign, authenticated,
        # honest about unwired runners. Same guarded shape as above.
        try:
            from .deployment_routes import register_deployment_routes

            register_deployment_routes(self, context)
        except Exception:  # noqa: BLE001 - deployment routes additive
            _log.warning("deployment routes not registered",
                         exc_info=True)

        # Deployment probe endpoints + real runners (wave 31/32):
        # POST /probe/sparks|buttons|start-bot|media. Runners are built
        # from deployment env config (NM_PROBE_* — see
        # git history); an unconfigured probe gets no
        # runner and answers an honest 503, and building/registering
        # sends nothing. Runners resolve the live gateway per call,
        # so adapter pairing may attach after the API starts.
        try:
            from .probe_routes import register_probe_routes
            from .probe_runners import build_probe_runners

            _probe_runners = build_probe_runners(context)
            self.probe_runner_wiring = _probe_runners.wiring
            register_probe_routes(
                self, context,
                sparks_runner=_probe_runners.sparks,
                buttons_runner=_probe_runners.buttons,
                start_bot_runner=_probe_runners.start_bot,
                media_runner=_probe_runners.media)
            from .theme_probe_routes import register_theme_probe_routes
            register_theme_probe_routes(self, context)
        except Exception:  # noqa: BLE001 - probe routes additive
            _log.warning("probe routes not registered", exc_info=True)

        @self.route(
            "POST", "/tools/call",
            description="Call a tool as the principal, with exactly its capability grant",
        )
        def call_tool(body: dict[str, Any], query: dict[str, str]) -> dict[str, Any]:
            principal = server._current_principal()
            name = str(body.get("name") or "")
            arguments = body.get("arguments") or {}
            if not isinstance(arguments, dict):
                return {"ok": False, "error": "arguments must be an object"}
            # These names belong to the registry call frame, not to any
            # tool: splatting them into the call would collide with the
            # frame's own keywords and crash with an opaque TypeError.
            reserved = sorted(
                _RESERVED_ARGUMENT_NAMES.intersection(arguments))
            if reserved:
                return {
                    "ok": False,
                    "error": "tool arguments must not contain reserved "
                             f"name(s): {', '.join(reserved)} — actor and "
                             "capabilities come from the bearer token; "
                             "pass confirmation / idempotency_key as "
                             "top-level body fields",
                }
            outcome = context.tools.call(
                name,
                # Actor comes from the resolved principal, never from the
                # request body — the body is untrusted.
                actor=f"api:{principal.name}",
                capabilities=principal.grant,
                confirmation=str(body.get("confirmation") or "") or None,
                # A client retrying a timed-out request re-sends the same
                # key and replays the recorded result instead of
                # re-applying the effect (same rule as chat/MCP).
                idempotency_key=str(body.get("idempotency_key") or "")
                or None,
                **arguments,
            )
            if outcome.ok:
                return {"ok": True, "result": outcome.value}
            # Raise so dispatch maps the failure to a non-200 status:
            # CapabilityDenied -> 403, other tool errors -> 400/500.
            raise outcome.error if outcome.error is not None else NoMoralsError("tool call failed")

        @self.route("POST", "/chat", description="Chat with the model router")
        def chat(body: dict[str, Any], query: dict[str, str]) -> dict[str, Any]:
            _require_capability(server._current_principal(),
                                Capability.MODEL_CALL)
            from ..llm.base import Message, SamplingParams

            raw = body.get("messages") or [{"role": "user", "content": str(body.get("prompt") or "")}]
            messages = [
                Message(role=str(m.get("role") or "user"), content=str(m.get("content") or ""))
                for m in raw
                if isinstance(m, dict)
            ]
            params = SamplingParams(
                temperature=float(body.get("temperature", 0.7)),
                max_tokens=int(body.get("max_tokens", 1024)),
            )
            response = brain_for(context).chat(messages, params, task_kind="chat")
            return response.to_dict()


        @self.route("POST", "/console/message",
                    description="Message real Devon via the web console "
                                "runtime (owner only)")
        def console_message(body: dict[str, Any],
                            query: dict[str, str]) -> Any:
            refusal = _query_token_refusal(query)
            if refusal is not None:
                return refusal
            server._require_owner()
            text = str(body.get("text", "") or "")
            session_id = str(body.get("session_id", "") or "")
            if session_id and not _CONSOLE_SESSION_RE.match(session_id):
                return 400, {"ok": False, "code": "invalid_session_id",
                             "error": "invalid session_id"}
            # Reply-to quoting: only the transcript entry id crosses
            # the bridge. The adapter resolves the quoted snapshot
            # from its own synced transcript; client-claimed quoted
            # words (quoted_text/quote fields) are dropped here and
            # never forwarded.
            reply_to = body.get("reply_to")
            if reply_to is not None and reply_to != "":
                if not isinstance(reply_to, str) or \
                        not _CONSOLE_ENTRY_RE.match(reply_to):
                    return 400, {
                        "ok": False, "code": "invalid_reply_to",
                        "error": "reply_to must be a transcript "
                                 "entry id; nothing was sent"}
            else:
                reply_to = ""
            # Offline-outbox exactly-once key: only the id shape
            # crosses the bridge; the adapter dedupes retries.
            client_id = body.get("client_id")
            if client_id is not None and client_id != "":
                if not isinstance(client_id, str) or \
                        not _CONSOLE_ENTRY_RE.match(client_id):
                    return 400, {
                        "ok": False, "code": "invalid_client_id",
                        "error": "client_id must be a send id; "
                                 "nothing was sent"}
            else:
                client_id = ""
            raw_attachments = body.get("attachments")
            legacy = body.get("attachment")
            if raw_attachments is not None and legacy is not None:
                return 400, {
                    "ok": False, "code": "invalid_attachment",
                    "error": "send attachments or attachment, not "
                             "both; nothing was sent"}
            if raw_attachments is None:
                raw_attachments = ([legacy]
                                   if legacy is not None else [])
            if not isinstance(raw_attachments, list):
                return 400, {
                    "ok": False, "code": "invalid_attachment",
                    "error": "attachments must be a list of "
                             "attachment objects; nothing was sent"}
            if len(raw_attachments) > _CONSOLE_MAX_ATTACHMENTS:
                return 400, {
                    "ok": False, "code": "too_many_attachments",
                    "error": f"at most {_CONSOLE_MAX_ATTACHMENTS} "
                             "attachments per message; "
                             "nothing was sent"}
            forwarded_attachments: list[dict[str, Any]] = []
            total_b64 = 0
            for index, attachment in enumerate(raw_attachments):
                label = f"attachment {index + 1}"
                if isinstance(attachment, dict) and \
                        attachment.get("name"):
                    label += f" ({str(attachment['name'])[:80]})"
                if not isinstance(attachment, dict):
                    return 400, {
                                 "code": "invalid_attachment",
                                 "error": f"{label}: attachment "
                                          "must be an object with "
                                          "name, mime and data_b64 "
                                          "— nothing was sent",
                                 "attachment_index": index}
                data_b64 = attachment.get("data_b64")
                if not isinstance(data_b64, str) or not data_b64:
                    return 400, {
                                 "code": "invalid_attachment",
                                 "error": f"{label}: "
                                          "attachment.data_b64 "
                                          "is required — nothing "
                                          "was sent",
                                 "attachment_index": index}
                if len(data_b64) > 4 * (
                        (_CONSOLE_UPLOAD_MAX_BYTES + 2) // 3) + 4:
                    return 413, {
                        "ok": False, "code": "attachment_too_large",
                        "error": f"{label}: attachment exceeds "
                                 "the "
                                 f"{_CONSOLE_UPLOAD_MAX_BYTES} byte "
                                 "upload limit — nothing was sent",
                        "attachment_index": index}
                total_b64 += len(data_b64)
                if total_b64 > 4 * (
                        (_CONSOLE_UPLOAD_TOTAL_MAX_BYTES + 2)
                        // 3) + 4 * len(raw_attachments):
                    return 413, {
                        "ok": False,
                        "code": "attachments_too_large",
                        "error": "attachments together exceed the "
                                 f"{_CONSOLE_UPLOAD_TOTAL_MAX_BYTES} "
                                 "byte total limit — nothing was "
                                 "sent; remove a file and resend"}
                # Only known fields cross the bridge; the adapter
                # re-validates type/size and rebuilds the stored
                # descriptor, so smuggled path/identity fields
                # cannot ride along.
                forwarded_attachments.append({
                    "name": str(attachment.get("name") or "file"),
                    "mime": str(attachment.get("mime") or ""),
                    "data_b64": data_b64,
                    "voice": attachment.get("voice") is True,
                })
            if not text.strip() and not forwarded_attachments:
                return 400, {"ok": False, "code": "text_required",
                             "error": "text is required"}
            forwarded: dict[str, Any] = {"text": text}
            # Only the random sending-device tag crosses
            # the bridge; the adapter re-validates it and
            # claimed labels never ride.
            device = body.get("device")
            if isinstance(device, str):
                forwarded["device"] = device
            if session_id:
                forwarded["session_id"] = session_id
            if reply_to:
                forwarded["reply_to"] = reply_to
            if client_id:
                forwarded["client_id"] = client_id
            if forwarded_attachments:
                forwarded["attachments"] = forwarded_attachments
            return server._console_call(
                "POST", "/console/message", forwarded)

        def _query_token_refusal(
                query: dict[str, str]) -> tuple[int, dict[str, Any]] | None:
            # Header-only auth on the bridge too: a credential in the
            # URL is refused before owner check or any upstream call,
            # even next to a valid Authorization header, and is never
            # echoed. The owner token rides Authorization: Bearer.
            if "token" not in query:
                return None
            return 403, {"ok": False, "code": "token_in_query",
                         "error": "credentials in the URL are refused: "
                                  "remove ?token= and send the owner "
                                  "token as Authorization: Bearer "
                                  "instead"}

        def _console_poll(path: str, query: dict[str, str]) -> Any:
            # The browser session id selects that tab's reply cursor
            # upstream, so concurrent tabs each drain their own
            # complete stream. It is validated here and never treated
            # as identity — owner auth already happened above.
            refusal = _query_token_refusal(query)
            if refusal is not None:
                return refusal
            server._require_owner()
            session_id = str(query.get("session_id", "") or "")
            if session_id and not _CONSOLE_SESSION_RE.match(session_id):
                return 400, {"ok": False, "code": "invalid_session_id",
                             "error": "invalid session_id"}
            if session_id:
                path = f"{path}?session_id={session_id}"
            return server._console_call("GET", path)

        @self.route("GET", "/console/commands",
                    description="Slash-command suggestions from "
                                "Devon's real command registry "
                                "(owner only)")
        def console_commands(body: dict[str, Any],
                             query: dict[str, str]) -> Any:
            refusal = _query_token_refusal(query)
            if refusal is not None:
                return refusal
            server._require_owner()
            q = str(query.get("q", "") or "")
            if not re.match(r"^[A-Za-z0-9_-]{0,40}$", q):
                return 400, {"ok": False,
                             "code": "invalid_command_query",
                             "error": "q must be a command-name "
                                      "prefix (letters, digits, "
                                      "_ or -)"}
            try:
                limit = int(str(query.get("limit", "8") or "8"))
            except ValueError:
                return 400, {"ok": False, "code": "invalid_limit",
                             "error": "limit must be an integer"}
            return server._console_call(
                "GET", "/console/commands?q="
                       + urllib.parse.quote(q, safe="")
                       + f"&limit={max(1, min(limit, 25))}")

        @self.route("GET", "/console/parts",
                    description="Drain Devon web-console reply parts "
                                "for one browser session (owner only)")
        def console_parts(body: dict[str, Any],
                          query: dict[str, str]) -> Any:
            return _console_poll("/console/parts", query)

        @self.route("GET", "/console/typing",
                    description="Devon web-console typing state "
                                "(owner only)")
        def console_typing(body: dict[str, Any],
                           query: dict[str, str]) -> Any:
            return _console_poll("/console/typing", query)

        @self.route("GET", "/console/transcript",
                    description="Synced Devon web-console transcript "
                                "past a seq cursor (owner only)")
        def console_transcript(body: dict[str, Any],
                               query: dict[str, str]) -> Any:
            refusal = _query_token_refusal(query)
            if refusal is not None:
                return refusal
            server._require_owner()
            try:
                after = int(str(query.get("after", "0") or "0"))
                limit = int(str(query.get("limit", "200") or "200"))
            except ValueError:
                return 400, {"ok": False, "code": "invalid_cursor",
                             "error": "after/limit must be integers"}
            if after < 0 or limit < 1:
                return 400, {"ok": False, "code": "invalid_cursor",
                             "error": "after must be >= 0 and "
                                      "limit >= 1"}
            return server._console_call(
                "GET", f"/console/transcript?after={after}"
                       f"&limit={min(limit, 200)}")

        @self.route("POST", "/console/transcript/import",
                    description="Merge pre-sync local web-console "
                                "history, deduped by entry id "
                                "(owner only)")
        def console_transcript_import(body: dict[str, Any],
                                      query: dict[str, str]) -> Any:
            refusal = _query_token_refusal(query)
            if refusal is not None:
                return refusal
            server._require_owner()
            entries = body.get("entries")
            if not isinstance(entries, list) or len(entries) > 100:
                return 400, {"ok": False, "code": "invalid_entries",
                             "error": "entries must be a list of "
                                      "at most 100"}
            # Only the entries cross the bridge; the adapter
            # re-validates and rebuilds every one, so smuggled
            # identity/path/credential fields cannot ride along.
            return server._console_call(
                "POST", "/console/transcript/import",
                {"entries": entries})

        @self.route("POST", "/console/transcript/edit",
                    description="Edit your own synced Devon "
                                "web-console transcript entry "
                                "(owner only)")
        def console_transcript_edit(body: dict[str, Any],
                                    query: dict[str, str]) -> Any:
            refusal = _query_token_refusal(query)
            if refusal is not None:
                return refusal
            server._require_owner()
            entry_id = body.get("id")
            text = body.get("text")
            if not isinstance(entry_id, str) or \
                    not _CONSOLE_ENTRY_RE.match(entry_id):
                return 400, {"ok": False,
                             "code": "invalid_entry_id",
                             "error": "id must be a transcript "
                                      "entry id; nothing was "
                                      "changed"}
            if not isinstance(text, str) or not text.strip():
                return 400, {"ok": False,
                             "code": "text_required",
                             "error": "edited text cannot be "
                                      "empty — delete the "
                                      "message instead; nothing "
                                      "was changed"}
            # Only id + text + the random device tag
            # cross the bridge; ownership is re-checked
            # adapter-side against the synced transcript
            # role, and claimed labels cannot ride.
            device = body.get("device")
            return server._console_call(
                "POST", "/console/transcript/edit",
                {"id": entry_id, "text": text[:20000],
                 "device": device
                 if isinstance(device, str) else ""})

        @self.route("POST", "/console/transcript/delete",
                    description="Delete your own synced Devon "
                                "web-console transcript entry "
                                "(owner only)")
        def console_transcript_delete(body: dict[str, Any],
                                      query: dict[str, str]) -> Any:
            refusal = _query_token_refusal(query)
            if refusal is not None:
                return refusal
            server._require_owner()
            entry_id = body.get("id")
            if not isinstance(entry_id, str) or \
                    not _CONSOLE_ENTRY_RE.match(entry_id):
                return 400, {"ok": False,
                             "code": "invalid_entry_id",
                             "error": "id must be a transcript "
                                      "entry id; nothing was "
                                      "changed"}
            # Only id + the random device tag cross
            # the bridge; claimed labels cannot ride,
            # and the adapter re-validates the tag.
            device = body.get("device")
            return server._console_call(
                "POST", "/console/transcript/delete",
                {"id": entry_id,
                 "device": device
                 if isinstance(device, str) else ""})

        @self.route("POST", "/console/transcript/pin",
                    description="Pin or unpin one synced Devon "
                                "web-console transcript entry "
                                "(owner only)")
        def console_transcript_pin(body: dict[str, Any],
                                   query: dict[str, str]) -> Any:
            refusal = _query_token_refusal(query)
            if refusal is not None:
                return refusal
            server._require_owner()
            entry_id = body.get("id")
            if not isinstance(entry_id, str) or \
                    not _CONSOLE_ENTRY_RE.match(entry_id):
                return 400, {"ok": False,
                             "code": "invalid_entry_id",
                             "error": "id must be a transcript "
                                      "entry id; nothing was "
                                      "changed"}
            pinned = body.get("pinned")
            if not isinstance(pinned, bool):
                return 400, {"ok": False,
                             "code": "invalid_pinned",
                             "error": "pinned must be true or "
                                      "false; nothing was changed"}
            # Only id + pinned cross the bridge; the adapter
            # rebuilds the pin snapshot from its own synced
            # transcript, so claimed words cannot ride along.
            return server._console_call(
                "POST", "/console/transcript/pin",
                {"id": entry_id, "pinned": pinned})

        @self.route("POST", "/console/transcript/save",
                    description="Save or unsave one synced Devon "
                                "web-console transcript entry "
                                "(owner only)")
        def console_transcript_save(body: dict[str, Any],
                                    query: dict[str, str]) -> Any:
            refusal = _query_token_refusal(query)
            if refusal is not None:
                return refusal
            server._require_owner()
            entry_id = body.get("id")
            if not isinstance(entry_id, str) or \
                    not _CONSOLE_ENTRY_RE.match(entry_id):
                return 400, {"ok": False,
                             "code": "invalid_entry_id",
                             "error": "id must be a transcript "
                                      "entry id; nothing was "
                                      "changed"}
            saved = body.get("saved")
            if not isinstance(saved, bool):
                return 400, {"ok": False,
                             "code": "invalid_saved",
                             "error": "saved must be true or "
                                      "false; nothing was changed"}
            # Only id + saved cross the bridge; the adapter
            # rebuilds the saved snapshot from its own synced
            # transcript, so claimed words cannot ride along.
            return server._console_call(
                "POST", "/console/transcript/save",
                {"id": entry_id, "saved": saved})

        @self.route("POST", "/console/favourites",
                    description="Pin or unpin one synced "
                                "Devon web-console "
                                "favourite place "
                                "(owner only)")
        def console_favourites(body: dict[str, Any],
                               query: dict[str, str]) -> Any:
            refusal = _query_token_refusal(query)
            if refusal is not None:
                return refusal
            server._require_owner()
            fav_hash = body.get("hash")
            if not isinstance(fav_hash, str) or \
                    not fav_hash or len(fav_hash) > 800:
                return 400, {"ok": False,
                             "code": "invalid_favourite",
                             "error": "hash must be a "
                                      "canonical "
                                      "pinned-place link; "
                                      "nothing was changed"}
            pinned = body.get("pinned")
            if not isinstance(pinned, bool):
                return 400, {"ok": False,
                             "code": "invalid_pinned",
                             "error": "pinned must be true "
                                      "or false; nothing "
                                      "was changed"}
            # Only hash + pinned cross the bridge; the
            # adapter re-validates the canonical
            # grammar, so claimed labels, search words
            # or credential-shaped segments cannot
            # ride along.
            return server._console_call(
                "POST", "/console/favourites",
                {"hash": fav_hash, "pinned": pinned})

        @self.route("POST", "/console/recents",
                    description="Record one synced "
                                "Devon web-console "
                                "recent place, or "
                                "clear the others "
                                "(owner only)")
        def console_recents(body: dict[str, Any],
                            query: dict[str, str]) -> Any:
            refusal = _query_token_refusal(query)
            if refusal is not None:
                return refusal
            server._require_owner()
            recent_hash = body.get("hash")
            if not isinstance(recent_hash, str) or \
                    not recent_hash or \
                    len(recent_hash) > 800:
                return 400, {"ok": False,
                             "code": "invalid_recent",
                             "error": "hash must be a "
                                      "canonical "
                                      "recent-place "
                                      "link; nothing "
                                      "was changed"}
            clear = body.get("clear")
            if not isinstance(clear, bool):
                return 400, {"ok": False,
                             "code": "invalid_clear",
                             "error": "clear must be "
                                      "true or false; "
                                      "nothing was "
                                      "changed"}
            # Only hash + clear cross the bridge; the
            # adapter re-validates the canonical
            # grammar, so claimed labels, search
            # words or credential-shaped segments
            # cannot ride along.
            return server._console_call(
                "POST", "/console/recents",
                {"hash": recent_hash, "clear": clear})

        @self.route("POST", "/console/current-place",
                    description="Record the synced "
                                "Devon web-console "
                                "current place "
                                "(owner only)")
        def console_current_place(
                body: dict[str, Any],
                query: dict[str, str]) -> Any:
            refusal = _query_token_refusal(query)
            if refusal is not None:
                return refusal
            server._require_owner()
            place_hash = body.get("hash")
            if not isinstance(place_hash, str) or \
                    not place_hash or \
                    len(place_hash) > 800:
                return 400, {
                    "ok": False,
                    "code": "invalid_current_place",
                    "error": "hash must be a "
                             "canonical place "
                             "link; nothing was "
                             "changed"}
            device = body.get("device")
            if not isinstance(device, str) or \
                    not (8 <= len(device) <= 64):
                return 400, {
                    "ok": False,
                    "code": "invalid_current_place",
                    "error": "device must be a "
                             "browser tag; nothing "
                             "was changed"}
            # Only hash + device tag cross the
            # bridge; the adapter re-validates
            # the canonical grammar, so claimed
            # labels, search words or
            # credential-shaped segments cannot
            # ride along.
            return server._console_call(
                "POST", "/console/current-place",
                {"hash": place_hash,
                 "device": device})

        @self.route("POST", "/console/presence",
                    description="Record one synced "
                                "Devon web-console "
                                "device heartbeat "
                                "(owner only)")
        def console_presence(
                body: dict[str, Any],
                query: dict[str, str]) -> Any:
            refusal = _query_token_refusal(query)
            if refusal is not None:
                return refusal
            server._require_owner()
            device = body.get("device")
            if not isinstance(device, str) or \
                    not (8 <= len(device) <= 64):
                return 400, {
                    "ok": False,
                    "code": "invalid_presence",
                    "error": "device must be a "
                             "browser tag; nothing "
                             "was changed"}
            ui = body.get("ui")
            if ui not in ("web", "console"):
                return 400, {
                    "ok": False,
                    "code": "invalid_presence",
                    "error": "ui must be web or "
                             "console; nothing "
                             "was changed"}
            label = body.get("label")
            if label is not None and (
                    not isinstance(label, str) or
                    len(label) > 64):
                return 400, {
                    "ok": False,
                    "code": "invalid_presence",
                    "error": "label must be a "
                             "short chosen name; "
                             "nothing was changed"}
            # Only device tag + UI kind + the
            # owner-chosen label cross the
            # bridge; a claimed name under any
            # other key, browser or location
            # cannot ride along. The adapter
            # re-validates the label grammar.
            forwarded = {"device": device,
                         "ui": ui}
            if label is not None:
                forwarded["label"] = label
            return server._console_call(
                "POST", "/console/presence",
                forwarded)

        @self.route("POST", "/console/owner-typing",
                    description="Record synced Devon "
                                "web-console owner "
                                "typing activity "
                                "(owner only)")
        def console_owner_typing(
                body: dict[str, Any],
                query: dict[str, str]) -> Any:
            refusal = _query_token_refusal(query)
            if refusal is not None:
                return refusal
            server._require_owner()
            device = body.get("device")
            ui = body.get("ui")
            typing = body.get("typing")
            if not isinstance(device, str) or \
                    not (8 <= len(device) <= 64) or \
                    ui not in ("web", "console") or \
                    not isinstance(typing, bool):
                return 400, {
                    "ok": False,
                    "code": "invalid_owner_typing",
                    "error": "device must be a "
                             "browser tag, ui web or "
                             "console and typing a "
                             "boolean; nothing was "
                             "changed"}
            # Only tag + UI kind + boolean cross;
            # composer words cannot ride along.
            return server._console_call(
                "POST", "/console/owner-typing",
                {"device": device, "ui": ui,
                 "typing": typing})

        @self.route("POST", "/console/owner-recording",
                    description="Record synced Devon "
                                "web-console owner "
                                "voice-recording "
                                "activity "
                                "(owner only)")
        def console_owner_recording(
                body: dict[str, Any],
                query: dict[str, str]) -> Any:
            refusal = _query_token_refusal(query)
            if refusal is not None:
                return refusal
            server._require_owner()
            device = body.get("device")
            ui = body.get("ui")
            recording = body.get("recording")
            if not isinstance(device, str) or \
                    not (8 <= len(device) <= 64) or \
                    ui not in ("web", "console") or \
                    not isinstance(recording, bool):
                return 400, {
                    "ok": False,
                    "code":
                        "invalid_owner_recording",
                    "error": "device must be a "
                             "browser tag, ui web or "
                             "console and recording a "
                             "boolean; nothing was "
                             "changed"}
            # Only tag + UI kind + boolean cross;
            # audio cannot ride along.
            return server._console_call(
                "POST", "/console/owner-recording",
                {"device": device, "ui": ui,
                 "recording": recording})

        @self.route("POST", "/console/owner-dictating",
                    description="Record synced Devon "
                                "web-console owner "
                                "dictation activity "
                                "(owner only)")
        def console_owner_dictating(
                body: dict[str, Any],
                query: dict[str, str]) -> Any:
            refusal = _query_token_refusal(query)
            if refusal is not None:
                return refusal
            server._require_owner()
            device = body.get("device")
            ui = body.get("ui")
            dictating = body.get("dictating")
            if not isinstance(device, str) or \
                    not (8 <= len(device) <= 64) or \
                    ui not in ("web", "console") or \
                    not isinstance(dictating, bool):
                return 400, {
                    "ok": False,
                    "code":
                        "invalid_owner_dictating",
                    "error": "device must be a "
                             "browser tag, ui web or "
                             "console and dictating a "
                             "boolean; nothing was "
                             "changed"}
            # Only tag + UI kind + boolean cross;
            # words cannot ride along.
            return server._console_call(
                "POST", "/console/owner-dictating",
                {"device": device, "ui": ui,
                 "dictating": dictating})

        @self.route("POST", "/console/emoji-recents",
                    description="Record one synced "
                                "Devon web-console "
                                "recent emoji pick "
                                "(owner only)")
        def console_emoji_recents(
                body: dict[str, Any],
                query: dict[str, str]) -> Any:
            refusal = _query_token_refusal(query)
            if refusal is not None:
                return refusal
            server._require_owner()
            emoji = body.get("emoji")
            if not isinstance(emoji, str) or \
                    not emoji or len(emoji) > 16:
                return 400, {"ok": False,
                             "code":
                                 "invalid_emoji_recent",
                             "error": "emoji must be "
                                      "one of the "
                                      "picker catalog; "
                                      "nothing was "
                                      "changed"}
            # Only the emoji crosses the bridge;
            # the adapter re-validates against
            # the catalog, so claimed names or
            # junk cannot ride along.
            return server._console_call(
                "POST", "/console/emoji-recents",
                {"emoji": emoji})

        @self.route("POST", "/console/preferences",
                    description="Record synced "
                                "Devon web-console "
                                "theme/text-size/"
                                "audio-speed choices "
                                "(owner only)")
        def console_preferences(
                body: dict[str, Any],
                query: dict[str, str]) -> Any:
            refusal = _query_token_refusal(query)
            if refusal is not None:
                return refusal
            server._require_owner()
            # Only the three choice fields cross
            # the bridge; the adapter
            # re-validates atomically, so junk
            # or claimed labels cannot ride.
            partial = {
                key: body[key]
                for key in ("theme", "text_size",
                            "audio_speed")
                if key in body}
            return server._console_call(
                "POST", "/console/preferences",
                partial)

        @self.route("POST",
                    "/console/notify-preference",
                    description="Record synced "
                                "Devon web-console "
                                "notification want "
                                "(owner only); "
                                "browser permission "
                                "never syncs")
        def console_notify_preference(
                body: dict[str, Any],
                query: dict[str, str]) -> Any:
            refusal = _query_token_refusal(query)
            if refusal is not None:
                return refusal
            server._require_owner()
            notify = body.get("notify")
            if not isinstance(notify, bool):
                return 400, {
                    "ok": False,
                    "code": "invalid_notify_want",
                    "error": "notify must be "
                             "true or false; "
                             "nothing was changed"}
            # Only the boolean crosses the
            # bridge; claimed labels, devices
            # or permission states cannot ride.
            return server._console_call(
                "POST", "/console/notify-preference",
                {"notify": notify})

        @self.route("POST", "/console/read-state",
                    description="Record synced "
                                "Devon web-console "
                                "read state "
                                "(owner only); "
                                "only ever moves "
                                "forward")
        def console_read_state(
                body: dict[str, Any],
                query: dict[str, str]) -> Any:
            refusal = _query_token_refusal(query)
            if refusal is not None:
                return refusal
            server._require_owner()
            read_seq = body.get("read_seq")
            if isinstance(read_seq, bool) or \
                    not isinstance(read_seq, int) or \
                    read_seq < 0:
                return 400, {
                    "ok": False,
                    "code": "invalid_read_seq",
                    "error": "read_seq must be "
                             "a whole number; "
                             "nothing was changed"}
            # Only the number crosses the
            # bridge; claimed words, devices
            # or counts cannot ride, and the
            # adapter max-merges.
            return server._console_call(
                "POST", "/console/read-state",
                {"read_seq": read_seq})

        @self.route("POST", "/console/draft",
                    description="Record synced "
                                "Devon web-console "
                                "composer draft "
                                "(owner only); "
                                "revision-guarded, "
                                "never auto-sends")
        def console_draft(
                body: dict[str, Any],
                query: dict[str, str]) -> Any:
            refusal = _query_token_refusal(query)
            if refusal is not None:
                return refusal
            server._require_owner()
            draft = body.get("draft")
            base_rev = body.get("base_rev")
            if (draft is not None and
                    not isinstance(draft, dict)) or \
                    isinstance(base_rev, bool) or \
                    not isinstance(base_rev, int) or \
                    base_rev < 0:
                return 400, {
                    "ok": False,
                    "code": "invalid_draft",
                    "error": "draft must be an "
                             "object or null with a "
                             "whole-number base_rev; "
                             "nothing was changed"}
            # Only the draft + base revision +
            # the random device tag cross the
            # bridge; claimed labels cannot
            # ride, and the adapter
            # re-validates the tag + guards
            # the revision.
            device = body.get("device")
            return server._console_call(
                "POST", "/console/draft",
                {"draft": draft,
                 "base_rev": base_rev,
                 "device": device
                 if isinstance(device, str)
                 else ""})

        @self.route("POST", "/console/outbox",
                    description="Sync a queued-send "
                                "preview / cancel "
                                "(owner only); "
                                "payload bytes "
                                "never cross")
        def console_outbox(
                body: dict[str, Any],
                query: dict[str, str]) -> Any:
            refusal = _query_token_refusal(query)
            if refusal is not None:
                return refusal
            server._require_owner()
            action = body.get("action")
            client_id = body.get("client_id")
            item = body.get("item")
            if action not in ("register", "remove",
                              "cancel", "ack") or \
                    not isinstance(client_id, str) or \
                    (item is not None and
                     not isinstance(item, dict)):
                return 400, {
                    "ok": False,
                    "code": "invalid_outbox",
                    "error": "action must be "
                             "register, remove, "
                             "cancel or ack with "
                             "a send id; nothing "
                             "was changed"}
            # Only action + id + preview cross
            # the bridge; the adapter strips
            # payload bytes and re-validates.
            return server._console_call(
                "POST", "/console/outbox",
                {"action": action,
                 "client_id": client_id,
                 "item": item})

        @self.route("POST", "/console/undelivered",
                    description="Sync a failed "
                                "send's words / "
                                "resolve (owner "
                                "only); payload "
                                "bytes never cross")
        def console_undelivered(
                body: dict[str, Any],
                query: dict[str, str]) -> Any:
            refusal = _query_token_refusal(query)
            if refusal is not None:
                return refusal
            server._require_owner()
            action = body.get("action")
            client_id = body.get("client_id")
            item = body.get("item")
            if action not in ("register", "resolve",
                              "ack") or \
                    not isinstance(client_id, str) or \
                    (item is not None and
                     not isinstance(item, dict)):
                return 400, {
                    "ok": False,
                    "code": "invalid_undelivered",
                    "error": "action must be "
                             "register, resolve or "
                             "ack with a send id; "
                             "nothing was changed"}
            # Only action + id + capped words
            # cross the bridge; the adapter
            # strips payload bytes and
            # re-validates.
            return server._console_call(
                "POST", "/console/undelivered",
                {"action": action,
                 "client_id": client_id,
                 "item": item})

        @self.route("POST", "/console/transcript/react",
                    description="React to one synced Devon "
                                "web-console transcript entry "
                                "(owner only)")
        def console_transcript_react(body: dict[str, Any],
                                     query: dict[str, str]) -> Any:
            refusal = _query_token_refusal(query)
            if refusal is not None:
                return refusal
            server._require_owner()
            entry_id = body.get("id")
            if not isinstance(entry_id, str) or \
                    not _CONSOLE_ENTRY_RE.match(entry_id):
                return 400, {"ok": False,
                             "code": "invalid_entry_id",
                             "error": "id must be a transcript "
                                      "entry id; nothing was "
                                      "changed"}
            emoji = body.get("emoji")
            if not isinstance(emoji, str) or \
                    (emoji != "" and emoji not in (
                        "👍", "❤️", "😂", "🎉",
                        "🤔", "😢", "🔥", "👀")):
                return 400, {"ok": False,
                             "code": "invalid_emoji",
                             "error": "emoji must be one of "
                                      "👍 ❤️ 😂 🎉 🤔 😢 🔥 👀 "
                                      "(or empty to clear); "
                                      "nothing was changed"}
            # Only id + emoji cross the bridge; the adapter
            # resolves the entry server-side, so claimed
            # words/identity cannot ride along.
            return server._console_call(
                "POST", "/console/transcript/react",
                {"id": entry_id, "emoji": emoji})

        @self.route("GET", "/console/reminders",
                    description="Pending remind-me reminders "
                                "on synced Devon "
                                "web-console entries "
                                "(owner only)")
        def console_reminders_list(body: dict[str, Any],
                                   query: dict[str, str]) -> Any:
            refusal = _query_token_refusal(query)
            if refusal is not None:
                return refusal
            server._require_owner()
            return server._console_call(
                "GET", "/console/reminders")

        @self.route("POST", "/console/reminders",
                    description="Set a remind-me reminder on "
                                "one synced Devon "
                                "web-console entry "
                                "(owner only)")
        def console_reminders_create(body: dict[str, Any],
                                     query: dict[str, str]) -> Any:
            refusal = _query_token_refusal(query)
            if refusal is not None:
                return refusal
            server._require_owner()
            entry_id = body.get("id")
            if not isinstance(entry_id, str) or \
                    not _CONSOLE_ENTRY_RE.match(entry_id):
                return 400, {"ok": False,
                             "code": "invalid_entry_id",
                             "error": "id must be a "
                                      "transcript entry id; "
                                      "nothing was set"}
            remind_at = body.get("remind_at")
            if isinstance(remind_at, bool) or \
                    not isinstance(remind_at, (int, float)):
                return 400, {"ok": False,
                             "code": "invalid_remind_at",
                             "error": "remind_at must be a "
                                      "unix timestamp; "
                                      "nothing was set"}
            # Only id + remind_at cross the bridge; the
            # adapter re-validates the time and resolves
            # the entry server-side, so claimed words or
            # identity cannot ride along.
            return server._console_call(
                "POST", "/console/reminders",
                {"id": entry_id,
                 "remind_at": float(remind_at)})

        @self.route("POST", "/console/reminders/cancel",
                    description="Cancel one pending "
                                "remind-me reminder "
                                "(owner only)")
        def console_reminders_cancel(body: dict[str, Any],
                                     query: dict[str, str]) -> Any:
            refusal = _query_token_refusal(query)
            if refusal is not None:
                return refusal
            server._require_owner()
            reminder_id = body.get("id")
            if not isinstance(reminder_id, str) or \
                    not _CONSOLE_ENTRY_RE.match(reminder_id):
                return 400, {"ok": False,
                             "code": "invalid_reminder_id",
                             "error": "id must be a "
                                      "reminder id; nothing "
                                      "was changed"}
            return server._console_call(
                "POST", "/console/reminders/cancel",
                {"id": reminder_id})

        @self.route("POST", "/console/reminders/snooze",
                    description="Snooze one pending "
                                "remind-me reminder to a "
                                "new due time "
                                "(owner only)")
        def console_reminders_snooze(body: dict[str, Any],
                                     query: dict[str, str]) -> Any:
            refusal = _query_token_refusal(query)
            if refusal is not None:
                return refusal
            server._require_owner()
            reminder_id = body.get("id")
            if not isinstance(reminder_id, str) or \
                    not _CONSOLE_ENTRY_RE.match(reminder_id):
                return 400, {"ok": False,
                             "code": "invalid_reminder_id",
                             "error": "id must be a "
                                      "reminder id; nothing "
                                      "was changed"}
            remind_at = body.get("remind_at")
            if isinstance(remind_at, bool) or \
                    not isinstance(remind_at, (int, float)):
                return 400, {"ok": False,
                             "code": "invalid_remind_at",
                             "error": "remind_at must be a "
                                      "unix timestamp; "
                                      "nothing was changed"}
            # Only the reminder id + new due time cross
            # the bridge; the adapter re-validates and
            # resolves the entry server-side.
            return server._console_call(
                "POST", "/console/reminders/snooze",
                {"id": reminder_id,
                 "remind_at": float(remind_at)})

        @self.route("GET", "/console/scheduled",
                    description="Pending scheduled Devon "
                                "web-console messages "
                                "(owner only)")
        def console_scheduled_list(body: dict[str, Any],
                                   query: dict[str, str]) -> Any:
            refusal = _query_token_refusal(query)
            if refusal is not None:
                return refusal
            server._require_owner()
            return server._console_call(
                "GET", "/console/scheduled")

        @self.route("POST", "/console/scheduled",
                    description="Schedule one Devon web-console "
                                "message for a future time "
                                "(owner only, text-only)")
        def console_scheduled_create(body: dict[str, Any],
                                     query: dict[str, str]) -> Any:
            refusal = _query_token_refusal(query)
            if refusal is not None:
                return refusal
            server._require_owner()
            if body.get("attachments") or \
                    body.get("attachment"):
                return 400, {"ok": False,
                             "code": "scheduled_text_only",
                             "error": "scheduled send is "
                                      "text-only for now - "
                                      "remove the attachments "
                                      "and schedule the words, "
                                      "or Send now with them "
                                      "attached; nothing was "
                                      "scheduled"}
            text = body.get("text")
            if not isinstance(text, str) or not text.strip():
                return 400, {"ok": False,
                             "code": "text_required",
                             "error": "write the message "
                                      "first, then schedule "
                                      "it; nothing was "
                                      "scheduled"}
            send_at = body.get("send_at")
            if isinstance(send_at, bool) or \
                    not isinstance(send_at, (int, float)):
                return 400, {"ok": False,
                             "code": "invalid_send_at",
                             "error": "send_at must be a "
                                      "unix timestamp; "
                                      "nothing was scheduled"}
            forwarded: dict[str, Any] = {
                "text": text[:20000],
                "send_at": float(send_at)}
            reply_to = body.get("reply_to")
            if reply_to is not None and reply_to != "":
                if not isinstance(reply_to, str) or \
                        not _CONSOLE_ENTRY_RE.match(reply_to):
                    return 400, {"ok": False,
                                 "code": "invalid_reply_to",
                                 "error": "reply_to must be "
                                          "a transcript entry "
                                          "id; nothing was "
                                          "scheduled"}
                forwarded["reply_to"] = reply_to
            # Only text + send_at + reply_to cross the
            # bridge; the adapter re-validates the time,
            # resolves any quote server-side, and holds
            # the message until due.
            return server._console_call(
                "POST", "/console/scheduled", forwarded)

        @self.route("POST", "/console/scheduled/cancel",
                    description="Cancel one pending scheduled "
                                "Devon web-console message "
                                "(owner only)")
        def console_scheduled_cancel(body: dict[str, Any],
                                     query: dict[str, str]) -> Any:
            refusal = _query_token_refusal(query)
            if refusal is not None:
                return refusal
            server._require_owner()
            sched_id = body.get("id")
            if not isinstance(sched_id, str) or \
                    not _CONSOLE_ENTRY_RE.match(sched_id):
                return 400, {"ok": False,
                             "code": "invalid_scheduled_id",
                             "error": "id must be a scheduled "
                                      "message id; nothing "
                                      "was changed"}
            return server._console_call(
                "POST", "/console/scheduled/cancel",
                {"id": sched_id})

        @self.route("POST", "/console/scheduled/reschedule",
                    description="Reschedule one pending "
                                "scheduled Devon "
                                "web-console message to "
                                "a new send time "
                                "(owner only)")
        def console_scheduled_reschedule(
                body: dict[str, Any],
                query: dict[str, str]) -> Any:
            refusal = _query_token_refusal(query)
            if refusal is not None:
                return refusal
            server._require_owner()
            sched_id = body.get("id")
            if not isinstance(sched_id, str) or \
                    not _CONSOLE_ENTRY_RE.match(sched_id):
                return 400, {"ok": False,
                             "code":
                                 "invalid_scheduled_id",
                             "error": "id must be a "
                                      "scheduled message "
                                      "id; nothing was "
                                      "changed"}
            send_at = body.get("send_at")
            if isinstance(send_at, bool) or \
                    not isinstance(send_at, (int, float)):
                return 400, {"ok": False,
                             "code": "invalid_send_at",
                             "error": "send_at must be a "
                                      "unix timestamp; "
                                      "nothing was "
                                      "changed"}
            # Only the scheduled id + new send time cross
            # the bridge; the held words never change.
            return server._console_call(
                "POST", "/console/scheduled/reschedule",
                {"id": sched_id,
                 "send_at": float(send_at)})

        @self.route("POST", "/console/transcript/clear",
                    description="Clear the synced web-console "
                                "transcript everywhere (owner only)")
        def console_transcript_clear(body: dict[str, Any],
                                     query: dict[str, str]) -> Any:
            refusal = _query_token_refusal(query)
            if refusal is not None:
                return refusal
            server._require_owner()
            return server._console_call(
                "POST", "/console/transcript/clear", {})

        @self.route("GET", "/console/media",
                    description="Fetch one Devon web-console media "
                                "reply by opaque id (owner only)")
        def console_media(body: dict[str, Any],
                          query: dict[str, str],
                          headers: dict[str, str] | None = None) -> Any:
            refusal = _query_token_refusal(query)
            if refusal is not None:
                return refusal
            server._require_owner()
            media_id = str(query.get("id", "") or "")
            if not _CONSOLE_MEDIA_ID_RE.match(media_id):
                return 400, {"ok": False, "code": "invalid_media_id",
                             "error": "invalid media id"}
            return server._console_media_call(
                media_id, (headers or {}).get("range", ""))

        @self.route("POST", "/memory/remember", description="Store a memory record")
        def remember(body: dict[str, Any], query: dict[str, str]) -> dict[str, Any]:
            _require_capability(server._current_principal(),
                                Capability.MEM_WRITE)
            record_id = context.memory.remember(
                str(body.get("content") or ""),
                kind=str(body.get("kind") or "episode"),
                source=str(body.get("source") or "api"),
                importance=float(body.get("importance", 0.5)),
            )
            return {"id": record_id}

        @self.route("POST", "/memory/recall", description="Recall memory records")
        def recall(body: dict[str, Any], query: dict[str, str]) -> dict[str, Any]:
            _require_capability(server._current_principal(),
                                Capability.MEM_READ)
            result = context.memory.recall(
                str(body.get("query") or ""),
                limit=int(body.get("limit", 8)),
                kind=str(body.get("kind") or "") or None,
            )
            return result.to_dict()

        @self.route("GET", "/memory/stats", description="Memory statistics snapshot")
        def memory_stats(body: dict[str, Any], query: dict[str, str]) -> dict[str, Any]:
            _require_capability(server._current_principal(),
                                Capability.MEM_READ)
            return context.memory.stats_snapshot()

        @self.route("POST", "/agents/run", description="Run the master orchestrator toward a goal")
        def run_agent(body: dict[str, Any], query: dict[str, str]) -> dict[str, Any]:
            # Spawning an autonomous agent is beyond the bounded local
            # grant by design (agent.spawn is not in DEFAULT_GRANT).
            _require_capability(server._current_principal(),
                                Capability.AGENT_SPAWN)
            from ..agents.orchestrator import MasterOrchestrator

            goal = str(body.get("goal") or "")
            if not goal:
                return {"ok": False, "error": "goal is required"}
            orchestrator = MasterOrchestrator(context, max_steps=int(body.get("max_steps", 8)))
            result = orchestrator.run(goal, reflect=bool(body.get("reflect", False)))
            return result.to_dict()

        @self.route("POST", "/backup", description="Create a database backup, then rotate")
        def backup(body: dict[str, Any], query: dict[str, str]) -> dict[str, Any]:
            # A backup writes files and rotation deletes old ones —
            # destructive, so it needs sys.backup (not in DEFAULT_GRANT).
            _require_capability(server._current_principal(),
                                Capability.SYS_BACKUP)
            from ..storage.health import local_backup_manager

            # LOCAL system, all backup.* knobs wired (keep/compress/
            # git branch+author/include_blobs).
            manager = local_backup_manager(context.db, context.settings)
            info = manager.create(label=str(body.get("label") or "api"))
            manager.rotate()
            return info.to_dict()

        @self.route("GET", "/events", description="Event bus snapshot (static; use /stream for live events)")
        def events(body: dict[str, Any], query: dict[str, str]) -> dict[str, Any]:
            _require_capability(server._current_principal(),
                                Capability.DB_READ)
            bus = getattr(context, "bus", None)
            return {"events": bus.snapshot() if bus is not None else []}

        # ── surface track: module endpoints ──────────────────────────────
        # Every handler resolves the principal's grant first (→ 403 when it
        # lacks the needed capability) and validates its input (→ 400 via
        # NoMoralsError). Organ errors that are plain Exceptions (SearchError,
        # WisdomError, TriggerError) are wrapped in NoMoralsError so the
        # dispatch mapping stays consistent.

        @self.route(
            "POST", "/wisdom/ask",
            description="Ask the WisdomKeeper corpus; every passage carries provenance",
        )
        def wisdom_ask(body: dict[str, Any], query: dict[str, str]) -> dict[str, Any]:
            principal = server._current_principal()
            _require_capability(principal, Capability.MEM_READ)
            from ..wisdom.errors import WisdomError
            from ..wisdom.keeper import WisdomKeeper

            question = str(body.get("query") or "").strip()
            if not question:
                raise NoMoralsError("query is required")
            try:
                top = int(body.get("top", 5))
            except (TypeError, ValueError):
                raise NoMoralsError(
                    f"top must be an integer, got {body.get('top')!r}") from None
            top = max(1, min(top, 50))
            keeper = WisdomKeeper(context)
            try:
                answer = keeper.ask(
                    question, top=top, tradition=str(body.get("tradition") or "")
                )
            except WisdomError as exc:
                raise NoMoralsError(str(exc)) from exc
            return {"ok": True, **answer.to_dict()}

        @self.route(
            "POST", "/search",
            description="Federated search across memory, wisdom, books, docs, code, timeline",
        )
        def search(body: dict[str, Any], query: dict[str, str]) -> dict[str, Any]:
            principal = server._current_principal()
            _require_capability(principal, Capability.NET_OUT)
            from ..search.errors import SearchError
            from ..search.federated import federated_search

            text = str(body.get("query") or "").strip()
            if not text:
                raise NoMoralsError("query is required")
            try:
                limit = int(body.get("limit", 10))
            except (TypeError, ValueError):
                raise NoMoralsError(
                    f"limit must be an integer, got {body.get('limit')!r}") from None
            sources = body.get("sources")
            if sources is not None and not isinstance(sources, list):
                raise NoMoralsError("sources must be a list of source names")
            types = body.get("types")
            if types is not None and not isinstance(types, list):
                raise NoMoralsError("types must be a list of result types")
            timeline = _open_timeline(context)
            try:
                response = federated_search(
                    text,
                    context=context,
                    sources=[str(s) for s in sources] if sources is not None else None,
                    limit=limit,
                    types=[str(t) for t in types] if types is not None else None,
                    since=body.get("since"),
                    before=body.get("before"),
                    timeline=timeline,
                    # Private sources require MEM_READ on the
                    # principal; NET_OUT alone gets public sources
                    # with private ones named skipped.
                    audience=("private"
                              if principal.grant.grants(
                                  Capability.MEM_READ)
                              else "restricted"),
                )
            except SearchError as exc:
                raise NoMoralsError(str(exc)) from exc
            finally:
                timeline.close()
            return {"ok": True, **response.to_dict()}

        @self.route(
            "GET", "/connectors",
            description="List registered service connectors (metadata only, no secrets)",
        )
        def connectors(body: dict[str, Any], query: dict[str, str]) -> dict[str, Any]:
            principal = server._current_principal()
            _require_capability(principal, Capability.DB_READ)
            from ..connectors.registry import list_connectors

            return {"connectors": list_connectors()}

        @self.route(
            "GET", "/sessions",
            description="List active OS sessions via the SessionBridge",
        )
        def sessions(body: dict[str, Any], query: dict[str, str]) -> dict[str, Any]:
            principal = server._current_principal()
            _require_capability(principal, Capability.DB_READ)
            from ..os.session_bridge import (
                SessionBridge,
                try_register_account_source,
            )

            bridge = SessionBridge(context.db)
            # Unified view (audit gap R2-37): the vault's account
            # sessions join the bridge's own rows when the vault
            # opens; a locked vault just means bridge-only rows.
            try_register_account_source(bridge, context.db,
                                        context=context)
            return {
                "sessions": [s.to_dict() for s in bridge.list_unified()]
            }

        @self.route(
            "GET", "/projects",
            description="List OS projects (scoping shells for sessions/"
                        "missions/artifacts); ?id= for one summary",
        )
        def projects_list(body: dict[str, Any], query: dict[str, str]) -> dict[str, Any]:
            principal = server._current_principal()
            _require_capability(principal, Capability.DB_READ)
            from ..os.session_bridge import SessionBridge

            bridge = SessionBridge(context.db)
            project_id = str(query.get("id") or "")
            if project_id:
                summary = bridge.project_summary(project_id)
                if summary is None:
                    raise NoMoralsError(f"no such project: {project_id}")
                return {"project": summary}
            return {"projects": [p.to_dict() for p in bridge.projects.list()]}

        @self.route(
            "POST", "/projects",
            description="Create an OS project (name, description, "
                        "mission_ids, tags)",
        )
        def projects_create(body: dict[str, Any], query: dict[str, str]) -> dict[str, Any]:
            principal = server._current_principal()
            _require_capability(principal, Capability.DB_WRITE)
            from ..os.session_bridge import SessionBridge

            name = str(body.get("name") or "").strip()
            if not name:
                return {"ok": False, "error": "name is required"}
            bridge = SessionBridge(context.db)
            project = bridge.projects.create(
                name,
                description=str(body.get("description") or ""),
                mission_ids=[str(m) for m in body.get("mission_ids") or []],
                tags=[str(t) for t in body.get("tags") or []],
            )
            return {"project": project.to_dict()}

        @self.route(
            "GET", "/triggers",
            description="List automation triggers (?enabled_only=1, ?source=NAME)",
        )
        def triggers_list(body: dict[str, Any], query: dict[str, str]) -> dict[str, Any]:
            principal = server._current_principal()
            _require_capability(principal, Capability.DB_READ)
            from ..triggers.models import public_condition
            from ..triggers.store import TriggerStore

            store = TriggerStore(context.db)
            enabled_only = (
                str(query.get("enabled_only", "")).strip().lower()
                in ("1", "true", "yes")
            )
            source = str(query.get("source") or "") or None
            triggers = []
            for t in store.list(enabled_only=enabled_only, source=source):
                # Webhook secrets are credentials: any DB_READ holder
                # may list triggers, but the secret value itself is
                # never disclosed (presence stays visible via the mask
                # + webhook_auth). Pass #51.
                d = t.to_dict()
                d["condition"] = public_condition(t.condition)
                triggers.append(d)
            return {"triggers": triggers}

        @self.route(
            "POST", "/triggers",
            description="Create an automation trigger (name, source, condition, action, action_params)",
        )
        def triggers_create(body: dict[str, Any], query: dict[str, str]) -> dict[str, Any]:
            principal = server._current_principal()
            _require_capability(principal, Capability.DB_WRITE)
            from ..core.ids import new_short_id
            from ..triggers.models import (
                SOURCE_SCHEDULE,
                SOURCE_WEBHOOK,
                Trigger,
                TriggerError,
                public_condition,
                validate_trigger_spec,
                webhook_protection,
            )
            from ..triggers.store import TriggerStore

            name = str(body.get("name") or "").strip()
            if not name:
                raise NoMoralsError("name is required")
            source = str(body.get("source") or "")
            action = str(body.get("action") or "")
            try:
                cooldown_s = float(body.get("cooldown_s", 0.0))
            except (TypeError, ValueError):
                raise NoMoralsError(
                    f"cooldown_s must be a number, "
                    f"got {body.get('cooldown_s')!r}") from None
            try:
                # Full engine parity (pass #51): the spec validator
                # also normalizes the HA-style conditions / mode /
                # poll_s — the previous path silently DROPPED them,
                # so API-created triggers ran without their gates.
                spec = validate_trigger_spec(
                    source,
                    body.get("condition"),
                    action,
                    body.get("action_params"),
                    cooldown_s=cooldown_s,
                    conditions=body.get("conditions"),
                    mode=str(body.get("mode") or "parallel"),
                    poll_s=body.get("poll_s") or 0.0,
                )
            except TriggerError as exc:
                raise NoMoralsError(str(exc)) from exc
            trigger = Trigger(
                id=new_short_id("trg_"),
                name=name,
                enabled=bool(body.get("enabled", True)),
                source=source,
                condition=spec.condition,
                action=action,
                action_params=spec.params,
                cooldown_s=spec.cooldown,
                conditions=spec.conditions,
                mode=spec.mode,
                poll_s=spec.poll_s,
            )
            store = TriggerStore(context.db)
            store.save(trigger)
            if trigger.enabled and source == SOURCE_SCHEDULE:
                # Persisted is not wired: without a scheduler job the
                # trigger could never fire. Wire it like the engine
                # does; on failure leave nothing half-created behind.
                from ..triggers.engine import TriggerEngine

                try:
                    TriggerEngine(context.db, context).wire_schedule(trigger)
                except Exception as exc:  # noqa: BLE001 - fail the create
                    store.delete(trigger.id)
                    raise NoMoralsError(
                        f"schedule wiring failed: {exc}") from exc
            out = trigger.to_dict()
            out["condition"] = public_condition(trigger.condition)
            payload: dict[str, Any] = {"ok": True, "trigger": out}
            if (source == SOURCE_WEBHOOK
                    and webhook_protection(trigger.condition) == "none"):
                # A secret-less plain webhook is a deliberate opt-in —
                # say so at creation time, never silently (pass #51).
                payload["warnings"] = [
                    "webhook trigger has no secret: anyone who can "
                    "reach POST /triggers/webhook can fire it. Set a "
                    "condition.secret (plain) or use the github/stripe "
                    "HMAC scheme to protect it."
                ]
            return payload

        @self.route(
            "GET", "/timeline",
            description="Query the OS event timeline (?topic=, ?since=, ?until=, ?limit=, ...)",
        )
        def timeline(body: dict[str, Any], query: dict[str, str]) -> dict[str, Any]:
            principal = server._current_principal()
            _require_capability(principal, Capability.DB_READ)
            try:
                limit = int(query.get("limit", 100))
            except (TypeError, ValueError):
                raise NoMoralsError(
                    f"limit must be an integer, got {query.get('limit')!r}") from None
            limit = max(1, min(limit, 1000))
            tl = _open_timeline(context)
            try:
                events = tl.query(
                    session_id=str(query.get("session_id") or "") or None,
                    project_id=str(query.get("project_id") or "") or None,
                    mission_id=str(query.get("mission_id") or "") or None,
                    artifact_id=str(query.get("artifact_id") or "") or None,
                    topic=str(query.get("topic") or "") or None,
                    since=str(query.get("since") or "") or None,
                    until=str(query.get("until") or "") or None,
                    limit=limit,
                )
            except ValueError as exc:
                # _coerce_ts rejects unparseable since/until — a 400, not a 500.
                raise NoMoralsError(str(exc)) from exc
            finally:
                tl.close()
            return {"events": events}

        @self.route(
            "GET", "/docs",
            description="Self-documentation: every route on this API",
        )
        def docs(body: dict[str, Any], query: dict[str, str]) -> dict[str, Any]:
            keys = sorted(set(server._routes) | set(server._route_docs))
            return {
                "version": __version__,
                "routes": [
                    {
                        "method": method,
                        "path": path,
                        "description": server._route_docs.get((method, path), ""),
                    }
                    for (method, path) in keys
                ],
            }

        # The pairing pool's machine contract (§15, pairing_web):
        # the seam the PHP pairing page drives.  Same gate as the
        # HTML page at GET /pair — sys.config, which the bounded
        # default grant does not carry: a live pairing code is a
        # credential while it lives, and the actions pair real
        # accounts in.
        @self.route("GET", "/pair/state",
                    description="Pairing pool state as JSON: counts, "
                                "accounts with toggle states, live "
                                "pairing codes, pending Telegram "
                                "flows (owner only)")
        def pair_state(body: dict[str, Any],
                       query: dict[str, str]) -> dict[str, Any]:
            _require_capability(server._current_principal(),
                                Capability.SYS_CONFIG)
            from ..social.pairing_web import pairing_state
            return pairing_state(context)

        @self.route("POST", "/pair/action",
                    description="One pairing pool action "
                                "(pair_whatsapp, pair_telegram, tgcode, "
                                "tgpass, start, stop, restart, remove, "
                                "use, toggle) — owner only")
        def pair_action(body: dict[str, Any],
                        query: dict[str, str]) -> dict[str, Any]:
            _require_capability(server._current_principal(),
                                Capability.SYS_CONFIG)
            from ..social.pairing_web import pairing_action
            return pairing_action(context, body)

        # Live browser sessions for the web Browser card
        # (ux-session1/2): JSON-safe watch surface, owner-gated
        # like pairing. With a home, live_view merges fresh
        # other-process feed snapshots (runtime tabs included,
        # labelled process/age; stale excluded). No home =
        # honest api-process scope.
        @self.route("GET", "/browser/sessions",
                    description="Live browser sessions across "
                                "processes sharing this home: "
                                "title per tab (owner only)")
        def browser_sessions(body: dict[str, Any],
                             query: dict[str, str]) -> dict[str, Any]:
            _require_capability(server._current_principal(),
                                Capability.SYS_CONFIG)
            from ..browser.sessions import live_view
            home = (getattr(getattr(context, "settings", None),
                            "home", "") or "")
            view = live_view(home=home or None, label="api")
            return {"ok": True,
                    "scope": view.get("scope", "api-process"),
                    "feed": view.get("feed", {}),
                    "live": view.get("live", ""),
                    "sessions": view.get("sessions", [])}

        # GET /stream is served directly by the request handler (SSE cannot
        # go through the JSON dispatch); its docs entry is registered here.
        self._route_docs[("GET", "/stream")] = (
            "Live Timeline events as Server-Sent Events (?since=EPOCH, ?topic=GLOB)"
        )
        # Devon's public web presence is likewise served directly by
        # the handler (HTML, public, no bearer auth); docs entries only.
        self._route_docs[("GET", "/devon")] = (
            "Devon's public page, generated from the live command registry"
        )
        self._route_docs[("GET", "/rules")] = (
            "Index of the claimed groups' public rules pages (/rules/<slug>)"
        )
        self._route_docs[("GET", "/economy")] = (
            "Index of the claimed groups' public economy guides "
            "(/economy/<slug>)"
        )
        self._route_docs[("GET", "/standings")] = (
            "Index of the claimed groups' public season standings "
            "(/standings/<slug>)"
        )
        self._route_docs[("GET", "/p/<slug>")] = (
            "Owner-approved public-face pages (/p/<slug>), served as "
            "plain HTML — drafts never serve"
        )
        self._route_docs[("GET", "/studio/photo/<id>")] = (
            "Studio photo editor page for one open photo document "
            "(/studio/photo/<id>), served as plain HTML — bearer-gated, "
            "Capability.MEDIA; unknown ids answer 404"
        )
        self._route_docs[("GET", "/studio/extensions")] = (
            "Studio extensions board (/studio/extensions), served as "
            "plain HTML — bearer-gated, Capability.MEDIA; the list "
            "of installed extensions and the theme the Studio wears"
        )


def _make_handler(server: APIServer) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = f"NoMoralsCore/{__version__}"

        def log_message(self, fmt: str, *args: Any) -> None:  # route through our logger
            request_id = getattr(self, "_request_id", "-")
            _log.debug("api %s [%s] - %s", self.address_string(), request_id,
                       fmt % args)

        def _cors_origin(self) -> str | None:
            """The origin to echo, or ``None`` when CORS is off / no match."""
            origins = server.cors_origins
            if not origins:
                return None
            if "*" in origins:
                return "*"
            origin = self.headers.get("Origin", "").strip()
            return origin if origin and origin in origins else None

        def _send_security_headers(self, csp: str = CSP) -> None:
            """The one security-header block every response carries.

            Cache-Control + CSP + nosniff + Referrer-Policy +
            X-Frame-Options, defined once: nine hand-copied blocks
            are nine chances for a surface to drift or drop one.
            The live-tick page passes its own CSP value; every
            other surface takes the default.
            """
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", csp)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")

        def _respond(self, status: int, payload: Any, *,
                     extra_headers: dict[str, str] | None = None,
                     problem: bool = False) -> None:
            if isinstance(payload, RawResponse):
                merged = {**payload.headers, **(extra_headers or {})}
                self.send_response(status)
                self.send_header("Content-Type", payload.content_type)
                if payload.content_length is not None:
                    self.send_header(
                        "Content-Length",
                        str(payload.content_length))
                elif payload.stream is None:
                    self.send_header(
                        "Content-Length", str(len(payload.body)))
                else:
                    # Unknown-length stream on HTTP/1.1: close
                    # delimits the body honestly.
                    self.send_header("Connection", "close")
                    self.close_connection = True
                self._send_security_headers(
                    merged.pop("Content-Security-Policy", CSP))
                request_id = getattr(self, "_request_id", "")
                if request_id:
                    self.send_header("X-Request-ID", request_id)
                cors_origin = self._cors_origin()
                if cors_origin:
                    self.send_header("Access-Control-Allow-Origin",
                                     cors_origin)
                    self.send_header("Vary", "Origin")
                for name, value in merged.items():
                    self.send_header(name, value)
                self.end_headers()
                for chunk in payload.iter_chunks():
                    if chunk:
                        self.wfile.write(chunk)
                return
            raw = json.dumps(payload, default=str, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            if problem:
                self.send_header("Content-Type",
                                 "application/problem+json; charset=utf-8")
            else:
                self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self._send_security_headers()
            request_id = getattr(self, "_request_id", "")
            if request_id:
                self.send_header("X-Request-ID", request_id)
            cors_origin = self._cors_origin()
            if cors_origin:
                self.send_header("Access-Control-Allow-Origin", cors_origin)
                self.send_header("Vary", "Origin")
            for name, value in (extra_headers or {}).items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(raw)

        def _send_error(self, status: int, detail: str, *,
                        code: str = "",
                        extra: dict[str, Any] | None = None,
                        extra_headers: dict[str, str] | None = None) -> None:
            """Send an RFC 9457 problem-details error response."""
            request_id = getattr(self, "_request_id", "")
            body = _problem_body(
                status,
                code or _PROBLEM_CODES.get(status, "error"),
                detail,
                request_id,
                **(extra or {}),
            )
            self._respond(status, body, problem=True,
                          extra_headers=extra_headers)

        def _wrap_dispatch_error(self, status: int,
                                 payload: Any) -> tuple[Any, bool]:
            """Turn a dispatch-level error payload into a problem-details
            envelope. Returns ``(payload, is_problem)``."""
            if not isinstance(payload, dict) or "type" in payload:
                return payload, False
            request_id = getattr(self, "_request_id", "")
            detail = str(payload.get("error")
                         or _PROBLEM_TITLES.get(status, "Error"))
            body = _problem_body(
                status,
                _PROBLEM_CODES.get(status, "error"),
                detail,
                request_id,
                **{k: v for k, v in payload.items() if k != "error"},
            )
            return body, True

        def _read_exactly(self, n: int) -> bytes:
            chunks: list[bytes] = []
            remaining = n
            while remaining > 0:
                chunk = self.rfile.read(min(65536, remaining))
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
            return b"".join(chunks)

        def _read_capped(self, cap: int) -> bytes | None:
            """Read an unknown-length body, returning ``None`` if it exceeds
            ``cap`` bytes (callers translate that to 413). ``cap <= 0``
            means unlimited: read to EOF with no cap."""
            chunks: list[bytes] = []
            total = 0
            while True:
                chunk = self.rfile.read(65536 if cap <= 0 else min(65536, cap + 1 - total))
                if not chunk:
                    break
                chunks.append(chunk)
                total += len(chunk)
                if cap > 0 and total > cap:
                    return None
            return b"".join(chunks)

        def _read_body(self) -> tuple[bytes | None, str | None, int]:
            """Return ``(data, error, status)``. ``data`` is ``None`` on
            error; a valid-but-empty body yields ``b""``."""
            transfer_encoding = self.headers.get("Transfer-Encoding", "")
            if "chunked" in transfer_encoding.lower():
                raw = self._read_capped(server.max_body_bytes)
                if raw is None:
                    return None, (
                        f"body exceeds max of {server.max_body_bytes} bytes"
                    ), 413
                return self._decode_chunked(raw)
            if transfer_encoding and transfer_encoding.lower() != "identity":
                return None, (
                    f"unsupported Transfer-Encoding {transfer_encoding!r}; "
                    "send Content-Length instead"
                ), 400
            raw_length = self.headers.get("Content-Length")
            if raw_length is None:
                return None, "Content-Length header is required", 400
            try:
                length = int(raw_length.strip())
            except (ValueError, AttributeError):
                return None, f"invalid Content-Length {raw_length!r}", 400
            if length < 0:
                return None, "Content-Length must not be negative", 400
            if server.max_body_bytes and length > server.max_body_bytes:
                # Rejected before reading a single byte of the body.
                return None, (
                    f"Content-Length {length} exceeds max body size of "
                    f"{server.max_body_bytes} bytes"
                ), 413
            if length == 0:
                return b"", None, 200
            return self._read_exactly(length), None, 200

        def _decode_chunked(self, raw: bytes) -> tuple[bytes | None, str | None, int]:
            """Minimal chunked-framing decode over already-capped bytes."""
            out = bytearray()
            pos = 0
            while True:
                eol = raw.find(b"\r\n", pos)
                if eol < 0:
                    return None, "malformed chunked body", 400
                try:
                    size = int(raw[pos:eol].split(b";")[0].strip(), 16)
                except ValueError:
                    return None, "malformed chunked body", 400
                pos = eol + 2
                if size == 0:
                    break
                if pos + size > len(raw):
                    return None, "truncated chunked body", 400
                out += raw[pos:pos + size]
                pos += size
                if raw[pos:pos + 2] != b"\r\n":
                    return None, "malformed chunked body", 400
                pos += 2
                if server.max_body_bytes and len(out) > server.max_body_bytes:
                    return None, (
                        f"body exceeds max of {server.max_body_bytes} bytes"
                    ), 413
            return bytes(out), None, 200

        def _handle(self, method: str) -> None:
            # One request id per request: honor the client's, else mint one.
            # It is echoed on the response, stamped into error bodies
            # (RFC 9457 ``instance``), and carried in log lines.
            self._request_id = _new_request_id(self.headers)
            # This thread may be reused for the next keep-alive request:
            # clear any in-flight principal before this request resolves
            # its own (it is set again right after resolution below).
            server._tls.principal = None
            parsed = urlparse(self.path)
            if not _ROUTE.match(parsed.path):
                self._send_error(400, "malformed path")
                return
            if method == "GET" and (
                    parsed.path in ("/devon", "/rules", "/economy",
                                   "/standings")
                    or parsed.path.startswith(
                        ("/rules/", "/economy/", "/standings/"))):
                # Devon's public web presence (social/site.py):
                # her page + the claimed groups' rules, economy
                # and standings pages.
                # Public like the liveness probe — the content
                # is member-facing by design (rules, treasury
                # state, standings and titles, no ids in slugs,
                # nothing else), so these paths skip bearer auth
                # entirely and never enter the JSON dispatch
                # (HTML cannot ride it — the /pair precedent).
                from ..social.site import render_site_path

                try:
                    page = render_site_path(server.context,
                                            parsed.path)
                except Exception:  # noqa: BLE001 - a broken store
                    _log.exception("site page render failed")
                    self._send_error(503, "site page unavailable")
                    return
                if page is None:
                    self._send_error(404, "no such page")
                    return
                raw = page.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type",
                                 "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self._send_security_headers()
                request_id = getattr(self, "_request_id", "")
                if request_id:
                    self.send_header("X-Request-ID", request_id)
                self.end_headers()
                self.wfile.write(raw)
                return
            if method == "GET" and parsed.path.startswith("/p/"):
                # Public-face pages (lane 68): the /p/<slug> link the
                # gate returns is now a live page. Public like the site
                # pages above — the content is owner-approved by design,
                # so these paths skip bearer <redacted> entirely and never
                # enter the JSON dispatch (HTML cannot ride it — the
                # /pair precedent). Drafts, unpublished, unknown and
                # removed slugs all answer 404, identically — no oracle
                # for guessing slugs. A broken store is a 503, not a 500.
                from ..publicface.serve import serve_public_page
                from ..tools.publicface import publicface_store

                try:
                    # Wave 220: resolved home (context > NM_HOME >
                    # ~/.nomorals); a blank/garbage home used to
                    # serve from an empty in-memory store, so
                    # every public page 404ed silently.
                    store = publicface_store(server.context)
                    status, payload = serve_public_page(
                        store, parsed.path[len("/p/"):])
                except Exception:  # noqa: BLE001 - a broken store is a 503, not a 500
                    _log.exception("public page serve failed")
                    self._send_error(503, "public page unavailable")
                    return
                if status != "ok":
                    self._send_error(404, "no such page")
                    return
                raw = payload["html"].encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type",
                                 "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self._send_security_headers()
                request_id = getattr(self, "_request_id", "")
                if request_id:
                    self.send_header("X-Request-ID", request_id)
                self.end_headers()
                self.wfile.write(raw)
                return
            if method == "GET" and parsed.path.startswith(
                    "/live/tick/"):
                # Live-tick page (the working message's self-ticking
                # clock): GET /live/tick/<token> is the page, GET
                # /live/tick/<token>/state is its 5s poll JSON.
                # Public like the site pages above — the content is
                # a command title, a start timestamp, a milestone
                # and an outcome (no secrets, no chat content), and
                # the token is the capability — so these paths skip
                # bearer <redacted> entirely and never enter the JSON
                # dispatch (HTML cannot ride it — the /pair
                # precedent). Unknown, expired and malformed tokens
                # all answer 404, identically — no oracle for
                # guessing tokens. A broken store is a 503.
                from ..social.chat import live_tick as _live_tick

                settings = getattr(server.context, "settings", None)
                home = _live_tick.home_dir(settings)
                rest = parsed.path[len("/live/tick/"):]
                state_path = rest.endswith("/state")
                token = (rest[:-len("/state")] if state_path
                         else rest).strip("/")
                try:
                    state = (_live_tick.read_state(home, token)
                             if _live_tick.valid_token(token) else None)
                except Exception:  # noqa: BLE001 - a broken store is a 503, not a 500
                    _log.exception("live-tick read failed")
                    self._send_error(503, "live view unavailable")
                    return
                if state is None:
                    self._send_error(404, "no such page")
                    return
                if state_path:
                    raw = json.dumps(
                        _live_tick.state_json(state)).encode("utf-8")
                    self.send_response(200)
                    self.send_header(
                        "Content-Type",
                        "application/json; charset=utf-8")
                else:
                    raw = _live_tick.render_page().encode("utf-8")
                    self.send_response(200)
                    self.send_header(
                        "Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self._send_security_headers(LIVE_TICK_CSP)
                request_id = getattr(self, "_request_id", "")
                if request_id:
                    self.send_header("X-Request-ID", request_id)
                self.end_headers()
                self.wfile.write(raw)
                return
            if method == "GET" and parsed.path.startswith("/share/"):
                # Expiring file shares (File.io build): raw bytes
                # cannot ride the JSON dispatch — the /pair precedent
                # says bytes get their own special path. The token
                # is the capability, so the path is public like the
                # site pages above: no bearer, no principal. Unknown,
                # expired and exhausted tokens all answer 404,
                # identically — no oracle for guessing tokens.
                from ..storage.share import ShareStore, serve_share

                home = getattr(
                    getattr(server.context, "settings", None),
                    "home", "") or ""
                try:
                    status, payload = serve_share(
                        ShareStore(home),
                        parsed.path[len("/share/"):])
                except Exception:  # noqa: BLE001 - a broken store is a 503, not a 500
                    _log.exception("share serve failed")
                    self._send_error(503, "share unavailable")
                    return
                if status != "ok":
                    self._send_error(404, "no such share")
                    return
                raw = payload["bytes"]
                # The stored filename is a display name, never a
                # saved name verbatim: device/illegal/bidi names
                # and over-long names ride the same download-safe
                # logic as every other download surface.
                filename = _disposition_name(
                    payload.get("filename"), "download")
                disposition = _content_disposition(
                    "attachment", filename)
                self.send_response(200)
                from ..storage.blob import _safe_mime
                self.send_header(
                    "Content-Type",
                    _safe_mime(payload.get("mime"), filename))
                self.send_header("Content-Disposition", disposition)
                self.send_header("Content-Length", str(len(raw)))
                self._send_security_headers()
                request_id = getattr(self, "_request_id", "")
                if request_id:
                    self.send_header("X-Request-ID", request_id)
                self.end_headers()
                self.wfile.write(raw)
                return
            if (method.upper(), parsed.path) in server._public_routes:
                # Tokenless liveness: skip bearer auth and serve the static
                # route under the bounded default principal (dispatch fills
                # it in when principal is None).
                principal = None
            else:
                principal = server.resolve_principal(
                    self.headers.get("Authorization", "")
                )
                if principal is None:
                    self._send_error(401, "missing or invalid bearer token")
                    return
            # Publish the resolved principal for the rest of this request:
            # mounted protocol servers (MCP/ACP) resolve through it, and
            # the SSE special paths below never enter dispatch().
            server._tls.principal = principal
            # Token-bucket rate limiting (opt-in), keyed by principal name.
            # The owner principal and the tokenless liveness probe are
            # exempt. 401s above never reach this point, so failed logins
            # do not burn tokens.
            rate_headers: dict[str, str] = {}
            if principal is not None and (
                    method.upper(), parsed.path) not in server._public_routes:
                limit = server._limit_for(principal.name)
                if limit > 0:
                    allowed, remaining, retry_after, reset_at = \
                        server.rate_limiter.check(
                            f"api:{principal.name}", per_minute=limit)
                    rate_headers = {
                        "X-RateLimit-Limit": str(int(limit)),
                        "X-RateLimit-Remaining": str(remaining),
                        "X-RateLimit-Reset": str(int(reset_at)),
                    }
                    if not allowed:
                        self._send_error(
                            429,
                            f"rate limit of {int(limit)} requests/minute "
                            f"exceeded for principal {principal.name!r}",
                            extra_headers={
                                **rate_headers,
                                "Retry-After": str(
                                    max(1, math.ceil(retry_after))),
                            },
                        )
                        return
            if method == "GET" and parsed.path == "/stream":
                # SSE cannot go through the JSON dispatch: the connection is
                # held open and framed as text/event-stream. Reuse the stream
                # server's emitter directly — the streaming API from the mesh
                # track, served on the main API port instead of a separate one.
                from ..stream.server import emit_sse

                try:
                    _require_capability(principal, Capability.DB_READ)
                except CapabilityDenied as exc:
                    # Same kind as the JSON dispatch's denied shape, so
                    # clients can match on kind across both surfaces.
                    self._send_error(403, str(exc) or "capability denied",
                                     extra={"kind": "CapabilityDenied"})
                    return
                emit_sse(
                    self,
                    lambda: _open_timeline(server.context),
                    parse_qs(parsed.query),
                    # The stream follows THIS server's CORS posture —
                    # never emit_sse's wildcard default while CORS is
                    # off here.
                    cors=self._cors_origin(),
                )
                return
            if method == "GET" and parsed.path == "/pair":
                # Devon's pairing page (§15 slice 2): HTML cannot ride
                # the JSON dispatch (same reason as SSE above), and a
                # live pairing code is a credential while it lives —
                # the page rides the sys.config capability, which the
                # bounded default grant does not carry.
                try:
                    _require_capability(principal, Capability.SYS_CONFIG)
                except CapabilityDenied as exc:
                    self._send_error(403, str(exc) or "capability denied",
                                     extra={"kind": "CapabilityDenied"})
                    return
                from ..social.pairing_page import \
                    pairing_page_for_context
                try:
                    page = pairing_page_for_context(server.context)
                except Exception:  # noqa: BLE001 - a broken pool must
                    _log.exception("pairing page render failed")
                    self._send_error(503, "pairing page unavailable")
                    return
                raw = page.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type",
                                 "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self._send_security_headers()
                request_id = getattr(self, "_request_id", "")
                if request_id:
                    self.send_header("X-Request-ID", request_id)
                self.end_headers()
                self.wfile.write(raw)
                return
            if method == "GET" and parsed.path == "/signals":
                # Bet desk signal page (HTML redesign, lane 127):
                # the desk's live signal calls rendered for a
                # browser — the same special-HTML precedent as /pair
                # (HTML cannot ride the JSON dispatch). Bearer-gated
                # AFTER principal resolution, riding Capability
                # .DB_READ like the betdesk tool itself, so the owner
                # reads it in both modes (owner token, or the local
                # default grant in no-token mode) and anyone without
                # a read grant gets a 403. A broken desk is a 503,
                # never a page that lies about the record.
                try:
                    _require_capability(principal, Capability.DB_READ)
                except CapabilityDenied as exc:
                    self._send_error(403, str(exc) or "capability denied",
                                     extra={"kind": "CapabilityDenied"})
                    return
                from ..agents.betdesk.page import signal_page_for_context
                try:
                    page = signal_page_for_context(server.context)
                except Exception:  # noqa: BLE001 - a broken desk is a 503
                    _log.exception("signals page render failed")
                    self._send_error(503, "signals page unavailable")
                    return
                raw = page.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type",
                                 "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self._send_security_headers()
                request_id = getattr(self, "_request_id", "")
                if request_id:
                    self.send_header("X-Request-ID", request_id)
                self.end_headers()
                self.wfile.write(raw)
                return
            if method == "GET" and parsed.path.startswith("/studio/photo/"):
                # Studio photo editor (PhotoCraft port, lane 76): the
                # page for one open photo document, served as plain
                # HTML like /pair — bearer-gated AFTER principal
                # resolution (no bearer is a 401 above), and the page
                # rides Capability.MEDIA, which the bounded default
                # grant does not carry. Unknown ids answer 404,
                # identically — no oracle for guessing ids.
                try:
                    _require_capability(principal, Capability.MEDIA)
                except CapabilityDenied as exc:
                    self._send_error(403, str(exc) or "capability denied",
                                     extra={"kind": "CapabilityDenied"})
                    return
                from ..media.photo_editor.page import photo_page_html
                from ..media.photo_editor.store import PhotoStore

                home = getattr(
                    getattr(server.context, "settings", None),
                    "home", "") or ""
                try:
                    store = PhotoStore(home=home or None)
                    doc_id = parsed.path[len("/studio/photo/"):]
                    doc = store.load(doc_id)
                    if doc is None:
                        self._send_error(404, "no such photo")
                        return
                    # The Studio wears its extensions here: the active
                    # theme's palette and the enabled panels for the
                    # photo page. The reader never writes and never
                    # raises — a store it cannot read counts as
                    # absent, so a broken extension store never
                    # breaks the photo page.
                    theme = None
                    theme_name = ""
                    panels = []
                    try:
                        from ..studio.store import StudioStore

                        ext_store = StudioStore(home=home or None)
                        active = ext_store.active_theme("studio")
                        if active is not None:
                            theme = active.palette
                            theme_name = active.name
                        for entry in ext_store.installed_for(
                                "studio", "plugin"):
                            parsed_panel = _read_panel_file(
                                entry.dir / "panel.json")
                            if parsed_panel is not None \
                                    and parsed_panel.page == "photo":
                                panels.append(parsed_panel)
                    except Exception:  # noqa: BLE001 - extensions are optional
                        _log.exception("studio extensions unreadable")
                        theme = None
                        theme_name = ""
                        panels = []
                    raw = photo_page_html(
                        doc, doc_id=doc_id, theme=theme,
                        theme_name=theme_name, panels=panels).encode(
                        "utf-8")
                except Exception:  # noqa: BLE001 - a broken store is a 503, not a 500
                    _log.exception("studio photo page failed")
                    self._send_error(503, "photo page unavailable")
                    return
                self.send_response(200)
                self.send_header("Content-Type",
                                 "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self._send_security_headers()
                request_id = getattr(self, "_request_id", "")
                if request_id:
                    self.send_header("X-Request-ID", request_id)
                self.end_headers()
                self.wfile.write(raw)
                return
            if method == "GET" and parsed.path == "/studio/extensions":
                # Studio extensions board (craft-extensions port,
                # lane 80): the installed extensions and the theme
                # the Studio wears, as plain HTML — bearer-gated
                # AFTER principal resolution, and the board rides
                # Capability.MEDIA like the photo page. A damaged
                # state file is a 503, never a list that lies.
                try:
                    _require_capability(principal, Capability.MEDIA)
                except CapabilityDenied as exc:
                    self._send_error(403, str(exc) or "capability denied",
                                     extra={"kind": "CapabilityDenied"})
                    return
                from ..studio.page import extensions_board_html
                from ..studio.store import StudioStore

                home = getattr(
                    getattr(server.context, "settings", None),
                    "home", "") or ""
                try:
                    ext_store = StudioStore(home=home or None)
                    raw = extensions_board_html(ext_store).encode(
                        "utf-8")
                except Exception:  # noqa: BLE001 - a broken store is a 503, not a 500
                    _log.exception("studio extensions board failed")
                    self._send_error(503, "extensions board unavailable")
                    return
                self.send_response(200)
                self.send_header("Content-Type",
                                 "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self._send_security_headers()
                request_id = getattr(self, "_request_id", "")
                if request_id:
                    self.send_header("X-Request-ID", request_id)
                self.end_headers()
                self.wfile.write(raw)
                return
            if parsed.path == "/mcp" and method in ("POST", "GET", "DELETE"):
                # MCP Streamable HTTP: session headers, SSE streams,
                # and DELETE termination cannot ride the JSON dispatch
                # (same precedent as /stream and ACP SSE above).
                from .mcp_server import serve_mcp_http
                mcp_server = getattr(server, "_mcp_server", None)
                if mcp_server is None:
                    self._send_error(503, "MCP is not mounted on this API "
                                          "server (mcp.server_enabled)")
                    return
                data = b""
                if method == "POST":
                    data, error, status = self._read_body()
                    if error is not None:
                        self._send_error(status, error)
                        return
                serve_mcp_http(self, server, mcp_server, method,
                               data or b"", principal=principal)
                return
            if method == "POST" and parsed.path == "/acp" and \
                    "text/event-stream" in \
                    self.headers.get("Accept", "").lower():
                # ACP streaming: same precedent as /stream above — SSE cannot
                # go through the JSON dispatch. The ACP server streams
                # session/update notifications, then the final response.
                from .acp import serve_acp_sse
                acp_server = getattr(server, "_acp_server", None)
                if acp_server is None:
                    self._send_error(503, "ACP is not mounted on this API "
                                          "server (register_acp)")
                    return
                data, error, status = self._read_body()
                if error is not None:
                    self._send_error(status, error)
                    return
                # SSE runs the batch on a worker thread where this
                # request's thread-local principal is invisible — hand
                # the resolved principal over explicitly.
                serve_acp_sse(self, server, acp_server, data or b"",
                              principal=principal)
                return
            body: dict[str, Any] = {}
            raw_body: bytes = b""
            if method != "GET":
                data, error, status = self._read_body()
                if error is not None:
                    self._send_error(status, error)
                    return
                # Keep the exact bytes the sender sent: HMAC verification
                # must run over them, never over a re-encoding of the
                # parsed JSON (chunked framing is transport, not content —
                # _read_body already returns the de-chunked content bytes).
                raw_body = data or b""
                if data:
                    try:
                        parsed_body = json.loads(data.decode("utf-8"))
                    except UnicodeDecodeError:
                        self._send_error(400, "body is not valid UTF-8")
                        return
                    except json.JSONDecodeError:
                        self._send_error(400, "body is not valid JSON")
                        return
                    except RecursionError:
                        self._send_error(400, "body JSON is nested too deeply")
                        return
                    if not isinstance(parsed_body, dict) and not (
                        isinstance(parsed_body, list)
                        and (method.upper(), parsed.path)
                        in server._batch_routes
                    ):
                        self._send_error(400, "body must be a JSON object")
                        return
                    limit_error = _json_limit_error(
                        parsed_body,
                        max_depth=server.max_json_depth,
                        max_string_len=server.max_json_string_len,
                        max_total_string_bytes=server.max_json_total_string_bytes,
                        max_elements=server.max_json_elements,
                    )
                    if limit_error is not None:
                        message, limit_status = limit_error
                        self._send_error(limit_status, message)
                        return
                    body = parsed_body
            query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
            # parse_qs drops blank values; a blank credential
            # parameter (?token=) must still reach the dispatch
            # gate so it is refused like any other, not silently
            # ignored. Only credential keys are restored — other
            # blank parameters keep their historic dropped shape.
            for key, value in parse_qsl(parsed.query,
                                        keep_blank_values=True):
                if key.strip().lower() in _CREDENTIAL_QUERY_KEYS:
                    query.setdefault(key, value)
            # The raw headers ride to dispatch alongside the raw body:
            # a provider signature travels in a header, and a handler
            # that declares ``headers`` receives them (keys are lowercased
            # at dispatch time — HTTP header names are case-insensitive).
            headers = dict(self.headers.items())
            status, payload = server.dispatch(
                method, parsed.path, body, query, principal=principal,
                raw_body=raw_body, headers=headers,
            )
            if status >= 400:
                payload, is_problem = self._wrap_dispatch_error(status, payload)
                extra = dict(rate_headers)
                if status == 405 and isinstance(payload, dict):
                    allow = payload.get("allow")
                    if allow:
                        extra["Allow"] = ", ".join(str(m) for m in allow)
                self._respond(status, payload, problem=is_problem,
                              extra_headers=extra or None)
            else:
                self._respond(status, payload,
                              extra_headers=rate_headers or None)

        def do_GET(self) -> None:  # noqa: N802
            self._handle("GET")

        def do_POST(self) -> None:  # noqa: N802
            self._handle("POST")

        def do_DELETE(self) -> None:  # noqa: N802
            self._handle("DELETE")

        def do_OPTIONS(self) -> None:  # noqa: N802
            # CORS preflight. Only meaningful when cors_origins is
            # configured; otherwise OPTIONS is just another unknown method.
            self._request_id = _new_request_id(self.headers)
            parsed = urlparse(self.path)
            if not _ROUTE.match(parsed.path):
                self._send_error(400, "malformed path")
                return
            origin = self._cors_origin()
            if origin is None:
                self._send_error(
                    404, f"no route OPTIONS {parsed.path}")
                return
            allowed = sorted({m for (m, p) in server._routes
                              if p == parsed.path} | {"OPTIONS"})
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods",
                             ", ".join(allowed))
            self.send_header("Access-Control-Allow-Headers",
                             "Authorization, Content-Type, X-Request-ID")
            self.send_header("Access-Control-Max-Age", "86400")
            self.send_header("X-Request-ID", self._request_id)
            self.end_headers()

    return Handler


def _coerce_cors_origins(
    value: list[str] | str | None,
) -> list[str] | None:
    """Normalise a CORS origins setting to the list APIServer expects.

    The config field is a plain string (default "*"); APIServer takes a
    list. ``None`` or a blank string means CORS off; ``"*"`` means allow
    all; anything else is a comma-separated list of origins. A list
    passes through unchanged.
    """
    if value is None:
        return None
    if isinstance(value, list):
        return list(value)
    text = str(value).strip()
    if not text:
        return None
    if text == "*":
        return ["*"]
    return [part.strip() for part in text.split(",") if part.strip()]


def serve(
    context: Any,
    *,
    host: str | None = None,
    port: int = 8787,
    token: str = "",
    background: bool = False,
    expose: bool = False,
    bind_mode: str | None = None,
    max_workers: int = 8,
    principals: dict[str, Principal | tuple[str, CapabilitySet]] | None = None,
    max_body_bytes: int | None = None,
    protocols: bool = True,
    cors_origins: list[str] | str | None = None,
) -> int:
    """Start the API. Returns 0 on clean shutdown.

    ``protocols`` (default True) mounts the agent-protocol endpoints on the
    same port: ``POST /acp`` (Agent Client Protocol, incl. SSE streaming)
    and ``POST /mcp`` (Model Context Protocol). Pass ``protocols=False``
    for a bare HTTP API.

    ``cors_origins`` (default None) is passed to APIServer; when None it
    is read from ``context.settings.api.cors_origins``. None/blank means
    CORS off; a list (or comma-separated string) enables origin echoing
    plus the OPTIONS preflight for the listed origins.
    """
    # M-16/CR-3 bind modes (all options, safe default "loopback"):
    #   loopback — non-loopback host is refused outright.
    #   token — non-loopback allowed only with a token (expose=True or
    #     NM_API_EXPOSE=1 selects this mode for one serve() call).
    #   open — non-loopback without a token, only with the explicit env
    #     opt-in NM_API_ALLOW_OPEN=1 (config alone can never open it).
    # bind_mode may come from serve(..., bind_mode=), the settings
    # api.bind_mode, or NM_API_BIND_MODE.
    import os as _os
    if host is None:
        host = getattr(
            getattr(getattr(context, "settings", None), "api", None),
            "host", "127.0.0.1") or "127.0.0.1"
    _loopback = str(host).strip().lower() in {"127.0.0.1", "::1", "localhost"} \
        or str(host).strip().lower().startswith("127.")
    _mode = (bind_mode or getattr(
        getattr(getattr(context, "settings", None), "api", None),
        "bind_mode", None) or "loopback").strip().lower()
    if expose or _os.environ.get("NM_API_EXPOSE", "").strip() in {"1", "true", "yes"}:
        _mode = "token" if _mode == "loopback" else _mode
    _tok = token or (context.settings.api.token if getattr(getattr(context, "settings", None), "api", None) is not None else "")
    if not _loopback:
        if _mode == "loopback":
            raise NoMoralsError(
                f"api refusing non-loopback bind {host!r} in bind_mode="
                "'loopback' (bind 127.0.0.1, or bind_mode='token' with a "
                "token, or bind_mode='open' with NM_API_ALLOW_OPEN=1)")
        if _mode == "token" and not (_tok or "").strip():
            raise NoMoralsError(
                f"api refusing non-loopback bind {host!r} with no auth token "
                "configured (set api.token / NM_API_TOKEN)")
        if _mode == "open" and _os.environ.get("NM_API_ALLOW_OPEN", "") not in {"1", "true", "yes"}:
            raise NoMoralsError(
                f"api bind_mode='open' with non-loopback host {host!r} "
                "requires the explicit env opt-in NM_API_ALLOW_OPEN=1")
        if _mode == "open":
            _log.warning("api listening non-loopback WITHOUT an auth token (bind_mode=open, NM_API_ALLOW_OPEN=1)")
    elif _mode not in {"loopback", "token", "open"}:
        raise NoMoralsError(f"api bind_mode must be loopback|token|open; got {_mode!r}")
    if cors_origins is None:
        cors_origins = getattr(
            getattr(getattr(context, "settings", None), "api", None),
            "cors_origins",
            None,
        )
    api = APIServer(
        context,
        token=token or context.settings.api.token,
        principals=principals,
        max_body_bytes=max_body_bytes,
        cors_origins=_coerce_cors_origins(cors_origins),
    )
    if protocols:
        # The protocol servers share this API's Principal/capability model —
        # nothing weaker. A mount failure must never break the HTTP API.
        try:
            from .acp import ACPServer, register_acp

            register_acp(api, ACPServer(context))
        except Exception:  # noqa: BLE001 - protocol endpoints are additive
            _log.warning("acp routes not mounted", exc_info=True)
        _a2a_settings = getattr(
            getattr(context, "settings", None), "a2a", None)
        if getattr(_a2a_settings, "server_enabled", False):
            try:
                from ..agents.agent_directory import (
                    AgentDescriptor, AgentKind, Authority, Presence)
                from .a2a_server import (
                    A2AServer, grants_from_config,
                    make_brain_executor, register_a2a)

                _endpoint = str(getattr(
                    _a2a_settings, "server_endpoint_url", "") or "")
                if not _endpoint.strip():
                    _log.warning(
                        "a2a server enabled but server_endpoint_url "
                        "is empty; routes not mounted")
                else:
                    _grants = grants_from_config(
                        getattr(_a2a_settings, "server_grants", []),
                        now_s=time.time())
                    _executor = (
                        make_brain_executor(context, _grants)
                        if getattr(_a2a_settings, "server_executor",
                                   "") == "brain" else None)
                    register_a2a(api, A2AServer(
                        executor=_executor, grants=_grants,
                        endpoint_url=_endpoint,
                        descriptor=AgentDescriptor(
                            agent_id="devon", kind=AgentKind.INTERNAL,
                            capabilities=frozenset(
                                _a2a_settings.server_capabilities),
                            transports=frozenset({"a2a_jsonrpc"}),
                            authority=Authority.READ_ONLY,
                            presence=Presence.READY, source="a2a_server"),
                        name=_a2a_settings.server_name,
                        description=_a2a_settings.server_description))
            except Exception:  # noqa: BLE001 - protocol endpoints are additive
                _log.warning("a2a routes not mounted", exc_info=True)
        _mcp_settings = getattr(
            getattr(context, "settings", None), "mcp", None)
        if getattr(_mcp_settings, "server_enabled", True):
            try:
                from .mcp_server import MCPServer, register_mcp

                register_mcp(api, MCPServer(context))
                context._mcp_mounted = True
            except Exception:  # noqa: BLE001 - protocol endpoints are additive
                _log.warning("mcp route not mounted", exc_info=True)
    try:
        from ..core.farm_executor import FarmThreadPoolExecutor as _TPE
        httpd = ThreadingHTTPServer((host, port), _make_handler(api))
        httpd.daemon_threads = True
        # H-22: bound handler pool (ThreadingHTTPServer spawns one
        # thread per connection otherwise) + socket timeouts so a
        # Slowloris-style client cannot exhaust threads/connections.
        # H-22 bound: only when the server object actually offers
        # process_request/socket (a test double may not) — otherwise the
        # plain ThreadingHTTPServer runs unbounded as before.
        try:
            _pool = _TPE(max_workers=max(1, int(max_workers)),
                         thread_name_prefix="api-handler")
            httpd._handler_pool = _pool  # type: ignore[attr-defined]
            orig_process = httpd.process_request
            _sem = threading.Semaphore(max(1, int(max_workers)) * 2)
            def _bounded_process(request, client_address):  # type: ignore[no-untyped-def]
                if not _sem.acquire(blocking=False):
                    try:
                        request.close()
                    except Exception:
                        pass
                    return
                def _run() -> None:
                    try:
                        orig_process(request, client_address)
                    finally:
                        _sem.release()
                _pool.submit(_run)
            httpd.process_request = _bounded_process  # type: ignore[method-assign]
            httpd.socket.settimeout(30.0)
        except AttributeError:
            _log.debug("api server object lacks process_request/socket; running unbounded", exc_info=True)
    except OSError as exc:
        # A busy port must fail with the address and the cause named —
        # not a bare errno traceback.
        raise NoMoralsError(
            f"api cannot bind {host}:{port}: {exc.strerror or exc} — "
            "is another server already running on that port?"
        ) from exc
    httpd.daemon_threads = True
    _log.info("api listening on http://%s:%s", host, port)
    if not token and not context.settings.api.token:
        _log.warning(
            "api has no auth token configured; requests resolve to the "
            "bounded 'local' principal and this port is bound to loopback "
            f"only ({host})"
        )
    if background:
        thread = threading.Thread(target=httpd.serve_forever, name="api", daemon=True)
        thread.start()
        return 0
    # A supervisor's SIGTERM must drain the server the same way Ctrl-C
    # does. httpd.shutdown() may only be called from a thread OTHER than
    # the serve_forever thread, so the handler maps SIGTERM onto
    # KeyboardInterrupt and the finally block below does the teardown.
    from ..core.shutdown import install_sigterm_as_interrupt

    install_sigterm_as_interrupt()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:  # pragma: no cover  # noqa: E103, E106 - deliberate shutdown hook
        pass
    finally:
        httpd.shutdown()
        httpd.server_close()
    return 0
