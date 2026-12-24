"""Model Context Protocol (MCP) server — Devon as infrastructure.

Exposes Devon's memory (query/write), her full tool registry, and
research to external agents (Claude Desktop, Cursor, Cline, ...) over
the Model Context Protocol (spec: https://modelcontextprotocol.io).

Two eras, one endpoint (dispatch by request shape; see
``mcp.server_legacy_mode`` — "auto" by default):

  * Modern — protocol version 2026-07-28, stateless. No ``initialize``
    handshake, no ``Mcp-Session-Id``, no ``ping``, no
    ``logging/setLevel``, no ``resources/subscribe``. Every request
    carries its version and client capabilities in ``params._meta``
    (``io.modelcontextprotocol/protocolVersion`` and
    ``io.modelcontextprotocol/clientCapabilities``); servers answer
    ``server/discover`` (supported versions, capabilities, identity)
    and stamp ``io.modelcontextprotocol/serverInfo`` into every
    result's ``_meta``. Every result carries ``resultType``
    ("complete" or "input_required"); cacheable list/read results
    carry ``ttlMs``/``cacheScope``. Streamable HTTP requires the
    ``MCP-Protocol-Version``, ``Mcp-Method`` and ``Mcp-Name``
    headers; GET/DELETE answer 405; ``Mcp-Session-Id`` and
    ``Last-Event-ID`` are ignored. Server-initiated requests are gone:
    a tool that needs the user answers with an MRTR
    ``InputRequiredResult`` (``resultType: "input_required"``) and the
    client retries with ``inputResponses`` + the echoed
    ``requestState`` (HMAC-signed, short-lived, bound to the
    principal and the request digest). Change notifications flow
    through ``subscriptions/listen``, a long-lived POST stream.
  * Legacy — protocol versions 2025-11-25 down to 2024-11-05, exactly
    as before: ``initialize`` negotiates, ``Mcp-Session-Id`` sessions,
    ``ping``, ``logging/setLevel``, ``resources/subscribe``,
    server→client ``elicitation/create``, GET notification stream,
    DELETE session termination. Kept so older hosts keep working
    while they migrate; set ``mcp.server_legacy_mode`` to "modern"
    to refuse it or "legacy" to serve only it.

Transports:
  * stdio — ``python -m nomorals.api.mcp_server --stdio`` (how MCP
    clients spawn the server). Newline-delimited JSON-RPC
    (Content-Length framing also accepted), concurrent dispatch,
    blank lines tolerated. Boots the real context + registry
    (``mcp.server_stdio_mode``: standard | full | memory) lazily on
    first use so discovery answers instantly.
  * Streamable HTTP — ``POST /mcp`` (JSON or SSE response by Accept),
    mounted on the API server. Modern requests need no session;
    legacy requests use ``Mcp-Session-Id`` sessions as before.
    Origin validated (localhost + configured origins) as a
    DNS-rebinding guard.

COVERAGE — honest accounting of the spec surface:

  Implemented (modern): server/discover, tools/list (built-ins +
    native registry tools, grant-filtered, paginated, deterministic
    order, ttlMs/cacheScope), tools/call (MRTR input_required for
    confirm-required tools), resources/list, resources/templates/list,
    resources/read, subscriptions/listen, prompts/list, prompts/get,
    completion/complete, notifications/progress (honors
    _meta.progressToken), notifications/cancelled, list-changed
    notifications via subscriptions/listen.
  Implemented (legacy only): initialize (version negotiation,
    instructions), notifications/initialized, ping, logging/setLevel
    (+ notifications/message), resources/subscribe + unsubscribe,
    elicitation/create for confirm-required tools when the client
    declares it, GET notification stream, DELETE termination.

  NOT implemented → JSON-RPC -32601 (method_not_found), never fake
    success: sampling/* and roots/* in the server→client direction
    (this server never asks the client for a model or files; the
    client direction implements both — see tools/mcp_client.py).

Auth: the SAME Principal/capability model as ``nomorals.api.server``
— nothing weaker. Every method checks the principal's grant:
memory reads need mem.read, memory_write needs mem.write, tool
calls are gated per-tool by the registry against the grant, and
tools/list only shows what the grant may call (configurable:
``mcp.server_expose``). No hard caps anywhere; limits are
user-configurable with unlimited as the default.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import queue
import re
import sys
import threading
import time
import uuid
from typing import Any, Callable

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

_RESOLVER_FAILURE_WARNED: set[int] = set()


def _warn_resolver_failure(resolver: Any, exc: BaseException) -> None:
    key = id(resolver)
    if key in _RESOLVER_FAILURE_WARNED:
        return
    _RESOLVER_FAILURE_WARNED.add(key)
    _log.warning(
        "mcp: principal resolver failed (%s: %s); falling back to the "
        "configured principal", type(exc).__name__, exc)


#: Current (stateless) protocol version, 2026-07-28.
MCP_PROTOCOL_VERSION = "2026-07-28"
#: Legacy protocol versions the server still negotiates (2025-11-25
#: era). A legacy client that sends ``initialize`` with one of these
#: gets it back; anything else gets the legacy default below.
LEGACY_PROTOCOL_VERSION = "2025-11-25"
_MCP_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
#: Versions the modern (stateless) era serves.
_MODERN_VERSIONS = (MCP_PROTOCOL_VERSION,)
#: All protocol versions the HTTP transport accepts in the
#: MCP-Protocol-Version header (modern + legacy).
_ACCEPTED_HEADER_VERSIONS = _MODERN_VERSIONS + _MCP_VERSIONS

#: _meta keys the 2026-07-28 spec puts on every request/result.
_META_PROTOCOL_VERSION = "io.modelcontextprotocol/protocolVersion"
_META_CLIENT_CAPABILITIES = "io.modelcontextprotocol/clientCapabilities"
_META_CLIENT_INFO = "io.modelcontextprotocol/clientInfo"
_META_LOG_LEVEL = "io.modelcontextprotocol/logLevel"
_META_SERVER_INFO = "io.modelcontextprotocol/serverInfo"
_META_SUBSCRIPTION_ID = "io.modelcontextprotocol/subscriptionId"
_META_IDEMPOTENCY_KEY = "io.modelcontextprotocol/idempotencyKey"

SERVER_NAME = "devon"
SERVER_VERSION = "2.0"
SERVER_TITLE = "Devon (NoMorals 2.0)"

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
RESOURCE_NOT_FOUND = -32002
#: 2026-07-28 transport errors (all returned with HTTP 400).
HEADER_MISMATCH = -32020
MISSING_CAPABILITY = -32021
UNSUPPORTED_VERSION = -32022

_LOG_LEVELS = ("debug", "info", "notice", "warning", "error", "critical",
               "alert", "emergency")

_TOOL_NAME_OK = re.compile(r"^[A-Za-z0-9_.\-]{1,128}$")

EmitFn = Callable[[dict[str, Any]], None]


class MCPError(Exception):
    def __init__(self, message: str, code: int = INTERNAL_ERROR,
                 data: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.data = data


class _InputRequired(Exception):
    """Internal: a tools/call (or prompts/get, resources/read) needs
    the client to supply input first. Carries the MRTR
    ``InputRequiredResult`` to return as the method's result — not an
    error — so the client retries with inputResponses."""

    def __init__(self, result: dict[str, Any]) -> None:
        super().__init__("input required")
        self.result = result


class _ListenStream(Exception):
    """Internal: subscriptions/listen must stream on a streaming
    transport. Carries the subscription; the transport (stdio or
    Streamable HTTP) runs the long-lived loop and returns the
    SubscriptionsListenResult only on a graceful teardown."""

    def __init__(self, subscription: "_Subscription") -> None:
        super().__init__("subscriptions/listen")
        self.subscription = subscription


def _setting(settings: Any, name: str, default: Any) -> Any:
    mcp = getattr(settings, "mcp", None) if settings is not None else None
    if mcp is None:
        return default
    try:
        value = vars(mcp).get(name, default)
    except TypeError:
        value = getattr(mcp, name, default)
    return default if value is None else value


# ── built-in tool definitions ─────────────────────────────────────────────

_MCP_TOOLS: list[dict[str, Any]] = [
    {
        "name": "memory_query",
        "title": "Query memory",
        "description": (
            "Query Devon's two-tier memory (facts + events). Facts rank "
            "first for direct questions; events for temporal context. "
            "Read-only. Requires mem.read."
        ),
        "annotations": {"readOnlyHint": True, "destructiveHint": False,
                        "idempotentHint": True, "openWorldHint": False},
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string",
                          "description": "natural-language memory query"},
                "limit": {"type": "integer", "default": 8, "minimum": 1},
                "hybrid": {"type": "boolean", "default": False,
                           "description": "fuse a BM25 keyword lane via RRF"},
            },
            "required": ["query"],
        },
        "outputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "facts": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["query", "facts"],
        },
    },
    {
        "name": "memory_write",
        "title": "Write memory fact",
        "description": (
            "Write a durable first-person fact to Devon's memory "
            "(ADD-only: never deletes, only supersedes). Requires "
            "mem.write."
        ),
        "annotations": {"readOnlyHint": False, "destructiveHint": False,
                        "idempotentHint": False, "openWorldHint": False},
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string",
                         "description": "atomic first-person fact, e.g. "
                                        "'my girlfriend is Ada'"},
                "confidence": {"type": "number", "default": 0.7,
                               "minimum": 0.0, "maximum": 1.0},
            },
            "required": ["text"],
        },
        "outputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "string"},
                "text": {"type": "string"},
                "confidence": {"type": "number"},
            },
            "required": ["id", "text", "confidence"],
        },
    },
    {
        "name": "tool_call",
        "title": "Call a Devon tool",
        "description": (
            "Call one of Devon's registry tools by name. Capability-"
            "gated: the call runs with the caller's principal grant "
            "and the registry denies what the grant lacks. Registry "
            "tools are also exposed natively in tools/list (mode "
            "dependent); this proxy reaches every one by name."
        ),
        "annotations": {"readOnlyHint": False, "destructiveHint": True,
                        "idempotentHint": False, "openWorldHint": True},
        "inputSchema": {
            "type": "object",
            "properties": {
                "tool": {"type": "string",
                         "description": "registered tool name"},
                "arguments": {"type": "object", "default": {},
                              "description": "tool parameters"},
            },
            "required": ["tool"],
        },
        "outputSchema": {
            "type": "object",
            "properties": {
                "tool": {"type": "string"},
                "ok": {"type": "boolean"},
                "result": {},
            },
            "required": ["tool", "ok"],
        },
    },
    {
        "name": "research_run",
        "title": "Run web research",
        "description": (
            "Run an ad-hoc web research job on a topic. Returns "
            "deduplicated findings (title, url, snippet, detail). "
            "Requires model.call."
        ),
        "annotations": {"readOnlyHint": True, "destructiveHint": False,
                        "idempotentHint": True, "openWorldHint": True},
        "inputSchema": {
            "type": "object",
            "properties": {
                "topic": {"type": "string"},
                "queries": {"type": "array", "items": {"type": "string"},
                            "description": "search queries (default: [topic])"},
                "max_results": {"type": "integer", "default": 6,
                                "minimum": 1},
            },
            "required": ["topic"],
        },
        "outputSchema": {
            "type": "object",
            "properties": {
                "topic": {"type": "string"},
                "findings": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "title": {"type": "string"},
                            "url": {"type": "string"},
                            "snippet": {"type": "string"},
                            "detail": {"type": "string"},
                        },
                    },
                },
            },
            "required": ["topic", "findings"],
        },
    },
]

_BUILTIN_NAMES = {t["name"] for t in _MCP_TOOLS}

_RESOURCES: list[dict[str, Any]] = [
    {"uri": "devon://memory/facts", "name": "memory-facts",
     "title": "Memory facts",
     "description": "Active first-person facts in Devon's two-tier memory",
     "mimeType": "application/json"},
    {"uri": "devon://memory/entities", "name": "memory-entities",
     "title": "Memory entities",
     "description": "Typed memory entities (people, projects, commitments)",
     "mimeType": "application/json"},
    {"uri": "devon://memory/timeline", "name": "memory-timeline",
     "title": "Memory timeline",
     "description": "How beliefs evolved (supersede chains, newest first)",
     "mimeType": "application/json"},
    {"uri": "devon://system/status", "name": "system-status",
     "title": "System status",
     "description": "Devon MCP server status: sessions, tools exposed, mode",
     "mimeType": "application/json"},
]

_RESOURCE_TEMPLATES: list[dict[str, Any]] = [
    {"uriTemplate": "devon://memory/facts/{id}", "name": "memory-fact",
     "title": "Memory fact",
     "description": "A single active memory fact, addressed by its id",
     "mimeType": "application/json"},
]

_PROMPTS: list[dict[str, Any]] = [
    {"name": "devon-brief", "title": "Devon briefing",
     "description": "Ask Devon for a concise briefing on a topic, "
                    "grounded in her memory",
     "arguments": [{"name": "topic", "description": "what to brief on",
                    "required": True}]},
    {"name": "devon-recall", "title": "Devon recall",
     "description": "Ask Devon what she remembers about a person, "
                    "project, or thing",
     "arguments": [{"name": "subject",
                    "description": "who or what to recall",
                    "required": True}]},
]

_INSTRUCTIONS = (
    "Devon is a personal agent with durable memory and a large tool "
    "registry. Start with memory_query for anything about the owner. "
    "Registry tools appear natively in tools/list when your grant "
    "allows them; tool_call reaches any tool by name. Confirm-required "
    "tools ask via elicitation when you declare that capability "
    "(legacy mode) or answer input_required for a retry with "
    "inputResponses (stateless mode)."
)


class _Session:
    """One MCP client session (stdio connection or HTTP session)."""

    def __init__(self, session_id: str) -> None:
        self.id = session_id
        self.created = time.time()
        self.last_seen = self.created
        self.initialized = False
        self.client_info: dict[str, Any] = {}
        self.client_capabilities: dict[str, Any] = {}
        self.protocol_version = ""
        self.principal: Any = None
        self.log_level: str | None = None
        self.subscriptions: set[str] = set()
        self.emit: EmitFn | None = None
        self.cancelled: set[Any] = set()
        self.inflight: set[Any] = set()
        # Server→client requests (elicitation): id -> reply queue.
        self.pending_replies: dict[Any, queue.Queue] = {}
        self._next_server_id = 0
        self.lock = threading.Lock()

    def next_server_id(self) -> str:
        with self.lock:
            self._next_server_id += 1
            return f"devon-{self._next_server_id}"


class _Subscription:
    """One subscriptions/listen stream (stateless era).

    ``filter`` is the client's ``params.notifications`` map; only the
    requested notification types are ever delivered, each tagged with
    the subscription id in ``params._meta``. ``queue`` carries
    notification frames to the transport loop; ``closed`` is set when
    the server tears the subscription down gracefully (the transport
    then sends the SubscriptionsListenResult and ends the stream)."""

    def __init__(self, sub_id: str, filter_: dict[str, Any]) -> None:
        self.id = sub_id
        self.filter = filter_
        # Bounded with drop-oldest: a slow/dead subscriber used to
        # grow this queue without limit (memory DoS by notification
        # flood).  1000 frames is far past any live consumer's lag;
        # drops are counted, never silent.  Owner override via
        # NM_MCP_SUBSCRIPTION_QUEUE (0 = unbounded).
        try:
            bound = int(os.environ.get(
                "NM_MCP_SUBSCRIPTION_QUEUE", "1000") or 1000)
        except ValueError:
            bound = 1000
        self.queue: queue.Queue = queue.Queue(maxsize=max(0, bound))
        self.dropped = 0
        self.closed = threading.Event()

    def offer(self, frame: dict[str, Any]) -> None:
        try:
            self.queue.put_nowait(frame)
        except queue.Full:
            try:
                self.queue.get_nowait()
            except queue.Empty:
                pass
            self.dropped += 1
            try:
                self.queue.put_nowait(frame)
            except queue.Full:
                pass


class MCPServer:
    """MCP server endpoint. Transport-agnostic core; see module docstring."""

    def __init__(
        self,
        context: Any = None,
        registry: Any = None,
        *,
        principal: Any = None,
        principal_resolver: Callable[[], Any] | None = None,
        memory: Any = None,
        settings: Any = None,
        options: dict[str, Any] | None = None,
    ) -> None:
        self.context = context
        self.registry = registry if registry is not None else \
            getattr(context, "tools", None)
        self._principal = principal
        self._principal_resolver = principal_resolver
        self._memory = memory
        self.settings = settings if settings is not None else \
            getattr(context, "settings", None)
        self._options = dict(options or {})
        self._lock = threading.RLock()
        self._principal_tls = threading.local()
        self._emit_tls = threading.local()
        self._session_tls = threading.local()
        self._headers_tls = threading.local()
        self._request_tls = threading.local()
        self._session_id = uuid.uuid4().hex[:16]
        self._sessions: dict[str, _Session] = {}
        # Stateless-era change subscriptions (subscriptions/listen):
        # subscription id -> _Subscription. Never sent a notification
        # type the subscriber did not ask for.
        self._subscriptions: dict[str, _Subscription] = {}
        # HMAC key for MRTR requestState (lazy: setting / env / random).
        self._request_state_key_bytes: bytes | None = None
        # Set when the stdio read loop ends (client gone).
        self._shutdown = threading.Event()
        self._tools_fingerprint = ""
        self._log_level: str | None = None  # no-session fallback
        self._context_factory: Callable[[], Any] | None = None
        self._context_lock = threading.Lock()
        #: Token-mode mismatch notice (profile-runtime Track B,
        #: item 11): set when a presented NM_MCP_TOKEN did not match
        #: and the server fell back to the bounded local grant.
        #: Surfaced loudly in status(); the safe fallback is kept.
        self.token_mismatch_notice: str = ""
        if self._principal is None and self._principal_resolver is None:
            from .server import DEFAULT_PRINCIPAL
            self._principal = DEFAULT_PRINCIPAL

    # ── options ────────────────────────────────────────────────────────
    def _opt(self, name: str, default: Any) -> Any:
        if name in self._options:
            return self._options[name]
        return _setting(self.settings, name, default)

    @property
    def tools_mode(self) -> str:
        mode = str(self._opt("server_tools", "both") or "both").lower()
        return mode if mode in ("both", "native", "proxy") else "both"

    # ── principal / memory / lazy context ──────────────────────────────
    @property
    def principal(self) -> Any:
        override = getattr(self._principal_tls, "principal", None)
        if override is not None:
            return override
        session = self._current_session()
        if session is not None and session.principal is not None:
            return session.principal
        if self._principal_resolver is not None:
            try:
                resolved = self._principal_resolver()
            except Exception as exc:  # noqa: BLE001
                _warn_resolver_failure(self._principal_resolver, exc)
                resolved = None
            if resolved is not None:
                return resolved
        return self._principal

    def _current_session(self) -> _Session | None:
        return getattr(self._session_tls, "session", None)

    def set_context_factory(self, factory: Callable[[], Any]) -> None:
        """Lazy full-context boot (stdio): built on first tool use so
        initialize/tools/list answer instantly."""
        self._context_factory = factory

    def _ensure_context(self) -> None:
        if self.context is not None or self._context_factory is None:
            return
        with self._context_lock:
            if self.context is not None:
                return
            context = self._context_factory()
            self.context = context
            if self.registry is None:
                self.registry = getattr(context, "tools", None)
            if self.settings is None:
                self.settings = getattr(context, "settings", None)

    @property
    def two_tier(self) -> Any:
        if self._memory is None:
            self._ensure_context()
            # Prefer the context's own memory when it has a two-tier
            # store; otherwise build one honoring settings (NM_HOME),
            # never a bare ~/.nomorals guess.
            candidate = getattr(self.context, "two_tier", None)
            if candidate is not None and hasattr(candidate, "recall"):
                self._memory = candidate
            else:
                from ..memory.tiers import TwoTierMemory
                from ..documents.index import DocumentIndex
                from ..documents.model import Document, Section
                from ..memory.hybrid import HybridMemoryIndex
                self._memory = TwoTierMemory(
                    settings=self.settings,
                    hybrid_index_factory=lambda: HybridMemoryIndex(
                        index_factory=DocumentIndex,
                        document_factory=Document,
                        section_factory=Section))
        return self._memory

    # ── sessions ───────────────────────────────────────────────────────
    def _get_session(self, session_id: str | None,
                     create: bool = False) -> _Session | None:
        ttl = float(self._opt("server_session_ttl_s", 0.0) or 0.0)
        now = time.time()
        with self._lock:
            if ttl > 0:
                expired = [sid for sid, s in self._sessions.items()
                           if now - s.last_seen > ttl]
                for sid in expired:
                    del self._sessions[sid]
            if session_id:
                session = self._sessions.get(session_id)
                if session is not None:
                    session.last_seen = now
                    return session
                if not create:
                    return None
            elif not create:
                return None
            session = _Session(session_id or uuid.uuid4().hex)
            self._sessions[session.id] = session
            return session

    def terminate_session(self, session_id: str) -> bool:
        with self._lock:
            return self._sessions.pop(session_id, None) is not None

    def session_count(self) -> int:
        with self._lock:
            return len(self._sessions)

    def handle_client_response(self, session: _Session,
                               msg: dict[str, Any]) -> bool:
        """Route a client's reply to a server→client request."""
        slot = session.pending_replies.pop(msg.get("id"), None)
        if slot is None:
            return False
        slot.put(msg)
        return True

    def _server_request(self, method: str,
                        params: dict[str, Any]) -> dict[str, Any]:
        """Ask the connected client something (elicitation, legacy
        era only). The stateless era has no server→client requests:
        callers must answer input_required instead."""
        if self._current_era() == "modern":
            raise MCPError(
                f"server→client request {method} does not exist in "
                "protocol 2026-07-28; use an input_required result "
                "instead",
                METHOD_NOT_FOUND)
        session = self._current_session()
        emit = self._current_emit()
        if session is None or emit is None:
            raise MCPError("no client channel for server request",
                           METHOD_NOT_FOUND)
        req_id = session.next_server_id()
        slot: queue.Queue = queue.Queue(maxsize=1)
        session.pending_replies[req_id] = slot
        try:
            emit({"jsonrpc": "2.0", "id": req_id, "method": method,
                  "params": params})
            reply = slot.get(timeout=300)
        except queue.Empty as exc:
            session.pending_replies.pop(req_id, None)
            raise MCPError(f"client did not answer {method}",
                           INTERNAL_ERROR) from exc
        if "error" in reply:
            err = reply.get("error") or {}
            raise MCPError(str(err.get("message", "client error")),
                           int(err.get("code", INTERNAL_ERROR)))
        result = reply.get("result")
        return result if isinstance(result, dict) else {}

    # ── notifications ──────────────────────────────────────────────────
    def _current_emit(self) -> EmitFn | None:
        return getattr(self._emit_tls, "emit", None)

    def _notify(self, level: str, message: str,
                *, logger: str = "devon") -> None:
        session = self._current_session()
        log_level = (session.log_level if session is not None
                     and session.log_level is not None
                     else self._log_level)
        if log_level is None:
            return
        if _LOG_LEVELS.index(level) < _LOG_LEVELS.index(log_level):
            return
        emit = self._current_emit()
        if emit is None:
            return
        try:
            emit({"jsonrpc": "2.0", "method": "notifications/message",
                  "params": {"level": level, "logger": logger,
                             "data": message}})
        except Exception:  # noqa: BLE001
            pass

    def _report_progress(self, token: str | int | None, progress: float,
                         *, total: float | None = None,
                         message: str = "") -> None:
        if token is None:
            return
        emit = self._current_emit()
        if emit is None:
            return
        params: dict[str, Any] = {"progressToken": token,
                                  "progress": progress}
        if total is not None:
            params["total"] = total
        if message:
            params["message"] = message
        try:
            emit({"jsonrpc": "2.0", "method": "notifications/progress",
                  "params": params})
        except Exception:  # noqa: BLE001
            pass

    def _broadcast(self, method: str, params: dict[str, Any]) -> None:
        """Push a notification to every legacy session with a live
        channel and every stateless subscription that asked for it.

        Subscriptions only ever receive the notification types in
        their filter, each tagged with their subscription id in
        ``params._meta``."""
        with self._lock:
            sessions = list(self._sessions.values())
            subscriptions = list(self._subscriptions.values())
        for session in sessions:
            if session.emit is None:
                continue
            if method == "notifications/resources/updated" and \
                    params.get("uri") not in session.subscriptions:
                continue
            try:
                session.emit({"jsonrpc": "2.0", "method": method,
                              "params": params})
            except Exception:  # noqa: BLE001
                pass
        for sub in subscriptions:
            if not self._subscription_wants(sub, method, params):
                continue
            tagged = dict(params)
            meta = dict(tagged.get("_meta") or {})
            meta[_META_SUBSCRIPTION_ID] = sub.id
            tagged["_meta"] = meta
            try:
                sub.offer({"jsonrpc": "2.0", "method": method,
                           "params": tagged})
            except Exception:  # noqa: BLE001
                pass

    @staticmethod
    def _subscription_wants(sub: _Subscription, method: str,
                            params: dict[str, Any]) -> bool:
        """True when this subscription's filter asks for the
        notification. An absent filter entry means 'not requested' —
        the server MUST NOT send unrequested types."""
        flt = sub.filter or {}
        if method == "notifications/tools/list_changed":
            return bool(flt.get("toolsListChanged"))
        if method == "notifications/prompts/list_changed":
            return bool(flt.get("promptsListChanged"))
        if method == "notifications/resources/list_changed":
            return bool(flt.get("resourcesListChanged"))
        if method == "notifications/resources/updated":
            wanted = flt.get("resourceSubscriptions") or []
            return isinstance(wanted, list) and \
                params.get("uri") in wanted
        return False

    def _subscriptions_listen(self, params: dict[str, Any],
                              emit: EmitFn) -> Any:
        """subscriptions/listen (stateless era): register the filter,
        acknowledge it, then hand the stream to the transport.

        The subscription id IS the request id (spec). The result is
        only returned on a graceful server-side teardown; an abrupt
        transport close ends the stream with no result. The transport
        loop (stdio / Streamable HTTP) drains ``sub.queue`` and ends
        the stream when the transport dies or ``sub.closed`` is set."""
        flt = params.get("notifications")
        if flt is not None and not isinstance(flt, dict):
            raise MCPError("params.notifications must be an object",
                           INVALID_PARAMS)
        msg_id = getattr(self._emit_tls, "msg_id", None)
        sub_id = str(msg_id) if msg_id is not None else uuid.uuid4().hex
        sub = _Subscription(sub_id, dict(flt or {}))
        with self._lock:
            self._subscriptions[sub_id] = sub
        # Acknowledgement first: the client learns its subscription
        # id before any notification can arrive for it.
        ack_params = {"notifications": dict(flt or {}),
                      "_meta": {_META_SUBSCRIPTION_ID: sub_id}}
        try:
            emit({"jsonrpc": "2.0",
                  "method": "notifications/subscriptions/acknowledged",
                  "params": ack_params})
        except Exception:  # noqa: BLE001
            with self._lock:
                self._subscriptions.pop(sub_id, None)
            raise MCPError("subscription channel closed",
                           INTERNAL_ERROR)
        raise _ListenStream(sub)

    def close_subscription(self, sub_id: str) -> bool:
        """Gracefully tear a subscriptions/listen stream down: the
        transport loop sends the SubscriptionsListenResult and ends
        the stream. Returns False when the id is unknown."""
        with self._lock:
            sub = self._subscriptions.pop(sub_id, None)
        if sub is None:
            return False
        sub.closed.set()
        return True

    @staticmethod
    def _ok(msg_id: Any, result: Any) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    @staticmethod
    def _err(msg_id: Any, code: int, message: str,
             data: Any = None) -> dict[str, Any]:
        error: dict[str, Any] = {"code": code, "message": message}
        if data is not None:
            error["data"] = data
        return {"jsonrpc": "2.0", "id": msg_id, "error": error}

    # ── protocol era (2026-07-28 stateless vs legacy) ──────────────────
    @property
    def legacy_mode(self) -> str:
        """\"auto\" | \"modern\" | \"legacy\" (mcp.server_legacy_mode)."""
        mode = str(self._opt("server_legacy_mode", "auto") or "auto").lower()
        return mode if mode in ("auto", "modern", "legacy") else "auto"

    def _classify_era(self, method: str, params: dict[str, Any],
                      headers: dict[str, Any] | None) -> str:
        """Which era serves this message: "modern" or "legacy".

        Modern when the message carries 2026-07-28 ``_meta``, calls a
        modern-only method, or the transport header says so. Legacy
        when it calls ``initialize``/``ping`` or the transport header
        names a legacy version. The body's ``_meta`` wins over a
        conflicting header: a modern body with a legacy header is a
        header mismatch (-32020), not a legacy request. In "modern"
        mode everything is modern (legacy methods are refused in
        _handle); in "legacy" mode everything is legacy
        (server/discover is unknown there)."""
        mode = self.legacy_mode
        if mode == "modern":
            return "modern"
        if mode == "legacy":
            return "legacy"
        meta = params.get("_meta")
        # A _meta carrying a modern-only key (protocolVersion or
        # clientCapabilities) is a modern request. A _meta with only
        # a progressToken is legacy — legacy clients send that.
        if isinstance(meta, dict) and (
                _META_PROTOCOL_VERSION in meta
                or _META_CLIENT_CAPABILITIES in meta):
            return "modern"
        if method in ("server/discover", "subscriptions/listen"):
            return "modern"
        if headers:
            version = headers.get("MCP-Protocol-Version") or \
                headers.get("mcp-protocol-version")
            if isinstance(version, str):
                if version in _MODERN_VERSIONS:
                    return "modern"
                if version in _MCP_VERSIONS:
                    return "legacy"
        return "legacy"

    def _current_era(self) -> str:
        return getattr(self._session_tls, "era", "legacy")

    def _server_info_meta(self) -> dict[str, Any]:
        return {_META_SERVER_INFO: {
            "name": SERVER_NAME, "title": SERVER_TITLE,
            "version": SERVER_VERSION,
            "protocolVersion": MCP_PROTOCOL_VERSION,
            "supportedVersions": list(_MODERN_VERSIONS),
        }}

    def _cache_hints(self, scope: str) -> dict[str, Any]:
        return {"ttlMs": int(self._opt("server_list_ttl_ms", 60000)),
                "cacheScope": scope}

    def _modernize_result(self, result: dict[str, Any],
                          method: str) -> dict[str, Any]:
        """Stamp a modern-era result: resultType + serverInfo _meta.

        Cacheable list/read results additionally carry ttlMs and
        cacheScope ("private": grant-filtered, per-principal; the
        discover result itself is "public")."""
        out = dict(result)
        out.setdefault("resultType", "complete")
        meta = dict(out.get("_meta") or {})
        meta.setdefault(_META_SERVER_INFO,
                        self._server_info_meta()[_META_SERVER_INFO])
        out["_meta"] = meta
        if method in ("tools/list", "prompts/list", "resources/list",
                      "resources/templates/list", "resources/read"):
            out.update(self._cache_hints("private"))
        return out

    def _require_cap(self, capability: str) -> None:
        from .server import _require_capability
        try:
            _require_capability(self.principal, capability)
        except Exception as exc:
            raise MCPError(str(exc), INVALID_PARAMS) from exc

    # ── dispatch ───────────────────────────────────────────────────────
    def dispatch(self, msg: Any, emit: EmitFn, *,
                 principal: Any = None,
                 session: _Session | None = None,
                 headers: dict[str, Any] | None = None) -> dict[str, Any] | None:
        """Handle one JSON-RPC message. Never raises.

        ``headers`` carries the transport's MCP headers (Streamable
        HTTP: MCP-Protocol-Version / Mcp-Method / Mcp-Name), used for
        era classification and modern header validation. stdio passes
        none."""
        previous = getattr(self._emit_tls, "emit", None)
        self._emit_tls.emit = emit
        previous_principal = getattr(self._principal_tls, "principal", None)
        if principal is not None:
            self._principal_tls.principal = principal
        previous_session = getattr(self._session_tls, "session", None)
        if session is not None:
            self._session_tls.session = session
            if session.emit is None:
                session.emit = emit
        previous_headers = getattr(self._headers_tls, "headers", None)
        if headers is not None:
            self._headers_tls.headers = headers
        try:
            return self._dispatch_inner(msg, emit)
        finally:
            if headers is not None:
                if previous_headers is None:
                    with _suppress_attr():
                        del self._headers_tls.headers
                else:
                    self._headers_tls.headers = previous_headers
            if session is not None:
                if previous_session is None:
                    with _suppress_attr():
                        del self._session_tls.session
                else:
                    self._session_tls.session = previous_session
            if principal is not None:
                if previous_principal is None:
                    with _suppress_attr():
                        del self._principal_tls.principal
                else:
                    self._principal_tls.principal = previous_principal
            if previous is None:
                with _suppress_attr():
                    del self._emit_tls.emit
            else:
                self._emit_tls.emit = previous

    def _dispatch_inner(self, msg: Any, emit: EmitFn) -> dict[str, Any] | None:
        _ = emit
        try:
            if not isinstance(msg, dict):
                return self._err(None, INVALID_REQUEST,
                                 "message must be a JSON object")
            # A reply to a server→client request (elicitation, legacy).
            if "method" not in msg and ("result" in msg or "error" in msg):
                session = self._current_session()
                if session is not None and \
                        self.handle_client_response(session, msg):
                    return None
                return self._err(msg.get("id"), INVALID_REQUEST,
                                 "unexpected response message")
            if msg.get("jsonrpc") != "2.0" or "method" not in msg:
                return self._err(msg.get("id"), INVALID_REQUEST,
                                 "not a JSON-RPC 2.0 request")
            method = msg["method"]
            msg_id = msg.get("id")
            params = msg.get("params") or {}
            if not isinstance(params, dict):
                if msg_id is None:
                    return None
                return self._err(msg_id, INVALID_PARAMS,
                                 "params must be an object")
            headers = getattr(self._headers_tls, "headers", None)
            era = self._classify_era(method, params, headers)
            previous_era = getattr(self._session_tls, "era", None)
            self._session_tls.era = era
            # Modern (stateless) requests carry their identity in
            # params._meta; they get an ephemeral session that is never
            # registered in self._sessions, so no session id is ever
            # issued or needed. Legacy requests keep the connection /
            # HTTP session as before.
            previous_session = getattr(self._session_tls, "session", None)
            if era == "modern" and msg_id is not None:
                meta_error = self._validate_modern_meta(params)
                if meta_error is not None:
                    return self._err(msg_id, meta_error[0], meta_error[1],
                                     meta_error[2] if len(meta_error) > 2
                                     else None)
                meta = params["_meta"]
                ephemeral = _Session(
                    f"stateless-{uuid.uuid4().hex[:12]}")
                ephemeral.client_info = meta.get(_META_CLIENT_INFO) or {}
                if not isinstance(ephemeral.client_info, dict):
                    ephemeral.client_info = {}
                ephemeral.client_capabilities = \
                    meta.get(_META_CLIENT_CAPABILITIES) or {}
                if not isinstance(ephemeral.client_capabilities, dict):
                    ephemeral.client_capabilities = {}
                ephemeral.log_level = meta.get(_META_LOG_LEVEL)
                ephemeral.protocol_version = MCP_PROTOCOL_VERSION
                ephemeral.initialized = True
                ephemeral.emit = emit
                self._session_tls.session = ephemeral
            session = self._current_session()
            if method == "notifications/cancelled":
                if session is not None:
                    session.cancelled.add(params.get("requestId"))
                return None
            previous_msg_id = getattr(self._emit_tls, "msg_id", None)
            self._emit_tls.msg_id = msg_id
            previous_params = getattr(self._request_tls, "params", None)
            self._request_tls.params = params
            if session is not None and msg_id is not None:
                session.inflight.add(msg_id)
            try:
                result = self._handle(method, params, emit)
            except _InputRequired as exc:
                # MRTR: an input_required result is a normal result,
                # not an error — the client retries with inputResponses.
                result = exc.result
            except _ListenStream:
                raise
            except MCPError as exc:
                if msg_id is None:
                    return None
                return self._err(msg_id, exc.code, str(exc), exc.data)
            except Exception as exc:  # noqa: BLE001
                _log.exception("mcp: error in %s", method)
                if msg_id is None:
                    return None
                return self._err(msg_id, INTERNAL_ERROR,
                                 f"{type(exc).__name__}: {exc}")
            finally:
                self._emit_tls.msg_id = previous_msg_id
                if previous_params is None:
                    with _suppress_attr():
                        del self._request_tls.params
                else:
                    self._request_tls.params = previous_params
                if session is not None and msg_id is not None:
                    session.inflight.discard(msg_id)
                if previous_era is None:
                    with _suppress_attr():
                        del self._session_tls.era
                else:
                    self._session_tls.era = previous_era
                if era == "modern" and msg_id is not None:
                    if previous_session is None:
                        with _suppress_attr():
                            del self._session_tls.session
                    else:
                        self._session_tls.session = previous_session
            if msg_id is None:
                return None
            if session is not None and msg_id in session.cancelled:
                session.cancelled.discard(msg_id)
                _log.info("mcp: response to cancelled request %r "
                          "suppressed", msg_id)
                return None
            if era == "modern" and isinstance(result, dict):
                result = self._modernize_result(result, method)
            return self._ok(msg_id, result)
        except _ListenStream:
            raise
        except Exception as exc:  # noqa: BLE001
            _log.exception("mcp: dispatch crashed")
            return self._err(None, INTERNAL_ERROR, f"{type(exc).__name__}")

    def _validate_modern_meta(
            self, params: dict[str, Any]) -> tuple[int, str, Any] | None:
        """Validate a modern request's ``params._meta``.

        Returns ``(code, message, data)`` on failure, else None. The
        protocolVersion and clientCapabilities keys are required by
        the 2026-07-28 spec; an unknown version is
        UnsupportedProtocolVersion (-32022) with the supported list."""
        meta = params.get("_meta")
        if not isinstance(meta, dict):
            return (INVALID_PARAMS,
                    "missing required _meta: "
                    f"{_META_PROTOCOL_VERSION} and "
                    f"{_META_CLIENT_CAPABILITIES} are required on every "
                    "stateless request",
                    None)
        version = meta.get(_META_PROTOCOL_VERSION)
        if not isinstance(version, str) or not version:
            return (INVALID_PARAMS,
                    f"missing required _meta.{_META_PROTOCOL_VERSION}",
                    None)
        if version not in _MODERN_VERSIONS:
            return (UNSUPPORTED_VERSION,
                    f"unsupported protocol version: {version}",
                    {"supported": list(_MODERN_VERSIONS),
                     "requested": version})
        if _META_CLIENT_CAPABILITIES not in meta:
            return (INVALID_PARAMS,
                    f"missing required _meta.{_META_CLIENT_CAPABILITIES}",
                    None)
        if not isinstance(meta[_META_CLIENT_CAPABILITIES], dict):
            return (INVALID_PARAMS,
                    f"_meta.{_META_CLIENT_CAPABILITIES} must be an object",
                    None)
        level = meta.get(_META_LOG_LEVEL)
        if level is not None and level not in _LOG_LEVELS:
            return (INVALID_PARAMS,
                    f"unknown _meta.{_META_LOG_LEVEL}: {level!r}",
                    None)
        return None

    def handle_batch(self, msgs: Any, emit: EmitFn, *,
                     principal: Any = None,
                     session: _Session | None = None,
                     headers: dict[str, Any] | None = None) -> Any:
        """One message or a batch.  Batch members run in parallel on
        priority lanes (responses keep input order): a slow tools/call
        no longer serialises every other request in the batch, ping
        rides the reserved interactive lane, same-tool calls keep FIFO
        (one tool, never overlapped with itself), and ordering-
        sensitive methods (initialize, notifications/*,
        subscriptions/listen) are sequential barriers exactly as
        before."""
        if not isinstance(msgs, list):
            return self.dispatch(msgs, emit, principal=principal,
                                 session=session, headers=headers)
        if not msgs:
            return self._err(None, INVALID_REQUEST, "empty batch")
        if len(msgs) == 1:
            out = [self.dispatch(msgs[0], emit, principal=principal,
                                 session=session, headers=headers)]
            return [r for r in out if r is not None]
        barriers = ("initialize", "subscriptions/listen")
        results: list[Any] = [None] * len(msgs)
        segment: list[int] = []

        def flush() -> None:
            if not segment:
                return
            if len(segment) == 1:
                i = segment[0]
                results[i] = self.dispatch(
                    msgs[i], emit, principal=principal,
                    session=session, headers=headers)
            else:
                from ..core.lanes import (INTERACTIVE, STANDARD,
                                          PriorityLaneExecutor)

                lanes = PriorityLaneExecutor(
                    workers=min(len(segment), 32),
                    thread_name_prefix="mcp-batch", work_kind="unknown")
                try:
                    futures = {}
                    for i in segment:
                        m = msgs[i] if isinstance(msgs[i], dict) else {}
                        method = str(m.get("method") or "")
                        params = m.get("params") or {}
                        tool = (str(params.get("name") or "")
                                if method == "tools/call"
                                and isinstance(params, dict) else "")
                        futures[i] = lanes.submit(
                            self.dispatch, msgs[i], emit,
                            principal=principal, session=session,
                            headers=headers,
                            priority=(INTERACTIVE if method in
                                      ("ping", "server/discover")
                                      else STANDARD),
                            key=f"mcp:{tool}" if tool else None)
                    for i, future in futures.items():
                        results[i] = future.result()
                finally:
                    lanes.shutdown(wait=True)
            segment.clear()

        for i, m in enumerate(msgs):
            method = str(m.get("method") or "") if isinstance(m, dict) else ""
            if method in barriers or method.startswith("notifications/"):
                flush()
                results[i] = self.dispatch(
                    m, emit, principal=principal, session=session,
                    headers=headers)
            else:
                segment.append(i)
        flush()
        return [r for r in results if r is not None]

    # ── method handlers ────────────────────────────────────────────────
    def _handle(self, method: str, params: dict[str, Any],
                emit: EmitFn) -> Any:
        era = self._current_era()
        if era == "modern":
            # Removed in 2026-07-28: the handshake, ping, logging
            # level, and resource subscriptions are gone — and
            # server→client requests with them (see
            # _maybe_elicit_confirmation, which answers input_required
            # instead). Clients that still call them get a plain
            # method-not-found, not a fake success.
            if method == "initialize":
                raise MCPError(
                    "initialize was removed in protocol 2026-07-28; "
                    "call server/discover instead",
                    METHOD_NOT_FOUND)
            if method == "ping":
                raise MCPError(
                    "ping was removed in protocol 2026-07-28",
                    METHOD_NOT_FOUND)
            if method == "logging/setLevel":
                raise MCPError(
                    "logging/setLevel was removed in protocol "
                    "2026-07-28; pass logLevel in _meta instead",
                    METHOD_NOT_FOUND)
            if method in ("resources/subscribe", "resources/unsubscribe"):
                raise MCPError(
                    "resources/subscribe was removed in protocol "
                    "2026-07-28; use subscriptions/listen instead",
                    METHOD_NOT_FOUND)
            if method == "server/discover":
                return self._discover()
            if method == "subscriptions/listen":
                return self._subscriptions_listen(params, emit)
        else:
            if method == "server/discover":
                raise MCPError(
                    "server/discover requires the stateless protocol "
                    "(2026-07-28); this request was served in legacy "
                    "mode",
                    METHOD_NOT_FOUND)
            if method == "subscriptions/listen":
                raise MCPError(
                    "subscriptions/listen requires the stateless "
                    "protocol (2026-07-28); this request was served in "
                    "legacy mode",
                    METHOD_NOT_FOUND)
        if method == "initialize":
            return self._initialize(params)
        if method == "notifications/initialized":
            session = self._current_session()
            if session is not None:
                session.initialized = True
            return None
        if method == "ping":
            return {}
        if method == "tools/list":
            return self._tools_list(params)
        if method == "tools/call":
            return self._tools_call(params, emit)
        if method == "resources/list":
            return self._paginate(_RESOURCES, "resources", params)
        if method == "resources/templates/list":
            return self._paginate(_RESOURCE_TEMPLATES,
                                  "resourceTemplates", params)
        if method == "resources/read":
            return self._resources_read(params)
        if method == "resources/subscribe":
            return self._resources_subscribe(params, subscribe=True)
        if method == "resources/unsubscribe":
            return self._resources_subscribe(params, subscribe=False)
        if method == "prompts/list":
            return self._paginate(_PROMPTS, "prompts", params)
        if method == "prompts/get":
            return self._prompts_get(params)
        if method == "completion/complete":
            return self._completion_complete(params)
        if method == "logging/setLevel":
            return self._logging_set_level(params)
        raise MCPError(f"method not implemented: {method}",
                       METHOD_NOT_FOUND)

    def _discover(self) -> dict[str, Any]:
        """server/discover (stateless era): identity, versions,
        capabilities, instructions, freshness. The only discovery a
        modern client needs — no handshake, no session."""
        return {
            "resultType": "complete",
            "supportedVersions": list(_MODERN_VERSIONS),
            "capabilities": {
                "tools": {"listChanged": True},
                "resources": {"listChanged": True},
                "prompts": {"listChanged": True},
                "completions": {},
            },
            "instructions": _INSTRUCTIONS,
            "ttlMs": int(self._opt("server_list_ttl_ms", 60000)),
            "cacheScope": "public",
            "_meta": self._server_info_meta(),
        }

    @staticmethod
    def _negotiate_version(requested: Any) -> str:
        if isinstance(requested, str) and requested in _MCP_VERSIONS:
            return requested
        return LEGACY_PROTOCOL_VERSION

    def _initialize(self, params: dict[str, Any]) -> dict[str, Any]:
        client_version = (params or {}).get("protocolVersion", "")
        version = self._negotiate_version(client_version)
        session = self._current_session()
        if session is not None:
            session.protocol_version = version
            info = params.get("clientInfo")
            if isinstance(info, dict):
                session.client_info = info
            caps = params.get("capabilities")
            if isinstance(caps, dict):
                session.client_capabilities = caps
        _log.info("mcp: initialize from client protocolVersion=%r "
                  "→ negotiated %r", client_version, version)
        self._notify("info", f"client initialized (protocol {version})")
        return {
            "protocolVersion": version,
            "capabilities": {
                "tools": {"listChanged": True},
                "resources": {"subscribe": True, "listChanged": True},
                "prompts": {"listChanged": True},
                "logging": {},
                "completions": {},
            },
            "serverInfo": {"name": SERVER_NAME, "title": SERVER_TITLE,
                           "version": SERVER_VERSION},
            "instructions": _INSTRUCTIONS,
        }

    def _logging_set_level(self, params: dict[str, Any]) -> dict[str, Any]:
        level = str(params.get("level") or "").lower()
        if level not in _LOG_LEVELS:
            raise MCPError(
                f"unknown log level {params.get('level')!r}; "
                f"expected one of {', '.join(_LOG_LEVELS)}", INVALID_PARAMS)
        session = self._current_session()
        if session is not None:
            session.log_level = level
        self._log_level = level
        _log.info("mcp: client set log level %s", level)
        return {}

    def _paginate(self, items: list[dict[str, Any]], key: str,
                  params: dict[str, Any]) -> dict[str, Any]:
        page_size = int(self._opt("server_page_size", 0) or 0)
        cursor = params.get("cursor")
        start = 0
        if cursor:
            try:
                start = int(base64.urlsafe_b64decode(
                    str(cursor).encode()).decode())
            except Exception as exc:
                raise MCPError("invalid cursor", INVALID_PARAMS) from exc
            if start < 0 or start > len(items):
                raise MCPError("invalid cursor", INVALID_PARAMS)
        if page_size <= 0:
            return {key: items[start:]}
        page = items[start:start + page_size]
        out: dict[str, Any] = {key: page}
        if start + page_size < len(items):
            out["nextCursor"] = base64.urlsafe_b64encode(
                str(start + page_size).encode()).decode()
        return out

    # ── tools ──────────────────────────────────────────────────────────
    def _native_tools(self) -> list[dict[str, Any]]:
        """Registry tools as native MCP tools (grant-filtered)."""
        if self.tools_mode == "proxy":
            return []
        self._ensure_context()
        registry = self.registry
        if registry is None:
            return []
        expose = str(self._opt("server_expose", "granted")).lower()
        prefix = str(self._opt("server_tool_prefix", "") or "")
        grant = getattr(self.principal, "grant", None)
        out: list[dict[str, Any]] = []
        try:
            names = registry.names()
        except Exception:  # noqa: BLE001
            return []
        expose_internal = bool(self._opt("server_expose_internal", False))
        for name in names:
            if name.startswith("__") and not expose_internal:
                continue
            exposed = f"{prefix}{name}"
            if exposed in _BUILTIN_NAMES or not _TOOL_NAME_OK.match(exposed):
                continue
            spec = registry.get(name)
            if spec is None:
                continue
            if expose != "all" and grant is not None \
                    and spec.capability and spec.capability != "none" \
                    and not grant.grants(spec.capability):
                continue
            schema = spec.schema()
            annotations = schema.get("annotations") or {}
            tool: dict[str, Any] = {
                "name": exposed,
                "title": schema.get("title") or name,
                "description": schema.get("description") or name,
                "inputSchema": schema.get("parameters") or
                {"type": "object", "properties": {}},
                "annotations": {
                    "readOnlyHint": bool(annotations.get("read_only")),
                    "destructiveHint": bool(
                        annotations.get("destructive")),
                    "idempotentHint": bool(annotations.get("idempotent")),
                    "openWorldHint": bool(annotations.get("open_world")),
                },
            }
            if schema.get("output_schema"):
                tool["outputSchema"] = schema["output_schema"]
            out.append(tool)
        fingerprint = f"{len(out)}:{','.join(t['name'] for t in out)}"
        if self._tools_fingerprint and \
                fingerprint != self._tools_fingerprint:
            self._broadcast("notifications/tools/list_changed", {})
        self._tools_fingerprint = fingerprint
        return out

    def _tools_list(self, params: dict[str, Any]) -> dict[str, Any]:
        tools = list(_MCP_TOOLS)
        if self.tools_mode == "native":
            tools = [t for t in tools if t["name"] != "tool_call"]
        tools = tools + self._native_tools()
        return self._paginate(tools, "tools", params)

    def _tools_call(self, params: dict[str, Any],
                    emit: EmitFn) -> dict[str, Any]:
        name = params.get("name")
        arguments = params.get("arguments") or {}
        if not isinstance(name, str) or not name:
            raise MCPError("tools/call requires 'name'", INVALID_PARAMS)
        if not isinstance(arguments, dict):
            raise MCPError("'arguments' must be an object", INVALID_PARAMS)
        meta = params.get("_meta") or {}
        progress_token = meta.get("progressToken") if isinstance(
            meta, dict) else None
        if progress_token is not None and not isinstance(
                progress_token, (str, int)):
            raise MCPError("'progressToken' must be a string or integer",
                           INVALID_PARAMS)
        handler = {
            "memory_query": self._tool_memory_query,
            "memory_write": self._tool_memory_write,
            "tool_call": self._tool_tool_call,
            "research_run": self._tool_research_run,
        }.get(name)
        self._report_progress(progress_token, 1, message=f"running {name}")
        try:
            if handler is not None:
                result = handler(arguments)
            else:
                # Native registry tool (strip the configured prefix).
                prefix = str(self._opt("server_tool_prefix", "") or "")
                tool_name = name[len(prefix):] if prefix and \
                    name.startswith(prefix) else name
                result = self._call_registry_tool(tool_name, arguments)
            if isinstance(result, dict) and result.get("isError"):
                # Error results returned (not raised) must still
                # surface on the logging channel the client opted into.
                self._notify("error", f"tool {name} failed")
            return result
        except (_InputRequired, _ListenStream):
            # Not failures: an input_required result is the answer,
            # and a listen stream belongs to the transport loop.
            raise
        except MCPError as exc:
            if exc.code == MISSING_CAPABILITY:
                # Protocol-level: the client lacks a capability the
                # request needs. That is a JSON-RPC error, not a tool
                # result — let dispatch turn it into one.  Still log-
                # notify: a silently failing tool call is exactly what
                # logging/setLevel exists to surface.
                self._notify("error", f"tool {name} failed: {exc}")
                raise
            self._notify("error", f"tool {name} failed: {exc}")
            return self._tool_error(str(exc))
        except Exception as exc:  # noqa: BLE001
            _log.exception("mcp: tool %s failed", name)
            self._notify("error", f"tool {name} failed: {type(exc).__name__}")
            return self._tool_error(f"{type(exc).__name__}: {exc}")
        finally:
            self._report_progress(progress_token, 2,
                                  message=f"finished {name}")

    @staticmethod
    def _tool_ok(text: str,
                 structured: dict[str, Any] | None = None) -> dict[str, Any]:
        result: dict[str, Any] = {
            "content": [{"type": "text", "text": text}],
            "isError": False,
        }
        if structured is not None:
            result["structuredContent"] = structured
        return result

    @staticmethod
    def _tool_error(text: str) -> dict[str, Any]:
        return {"content": [{"type": "text", "text": text}], "isError": True}

    @staticmethod
    def _require_str(args: dict[str, Any], key: str) -> str:
        value = args.get(key)
        if not isinstance(value, str) or not value.strip():
            raise MCPError(f"'{key}' must be a non-empty string",
                           INVALID_PARAMS)
        return value.strip()

    @staticmethod
    def _int_arg(args: dict[str, Any], key: str, default: int,
                 ceiling: int) -> int:
        raw = args.get(key, default)
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise MCPError(f"'{key}' must be an integer", INVALID_PARAMS)
        value = max(1, int(raw))
        if ceiling > 0:
            value = min(ceiling, value)
        return value

    def _tool_memory_query(self, args: dict[str, Any]) -> dict[str, Any]:
        self._require_cap("mem.read")
        query = self._require_str(args, "query")
        limit = self._int_arg(
            args, "limit", 8,
            int(self._opt("server_memory_limit_max", 0) or 0))
        hybrid = bool(args.get("hybrid", False))
        recall = self.two_tier.recall(query, limit=limit, hybrid=hybrid)
        facts = list(recall.texts or [])[:limit]
        structured = {"query": query, "facts": facts}
        return self._tool_ok(json.dumps(structured, ensure_ascii=False),
                             structured)

    def _tool_memory_write(self, args: dict[str, Any]) -> dict[str, Any]:
        self._require_cap("mem.write")
        text = self._require_str(args, "text")
        raw_conf = args.get("confidence", 0.7)
        if isinstance(raw_conf, bool) or \
                not isinstance(raw_conf, (int, float)):
            raise MCPError("'confidence' must be a number", INVALID_PARAMS)
        confidence = max(0.0, min(1.0, float(raw_conf)))
        fact = self.two_tier.facts.add_fact(text, confidence=confidence)
        structured = {"id": fact.id, "text": fact.text,
                      "confidence": fact.confidence}
        self._notify("info", f"memory fact written: {fact.id}")
        self._broadcast("notifications/resources/updated",
                        {"uri": "devon://memory/facts"})
        self._broadcast("notifications/resources/list_changed", {})
        return self._tool_ok(json.dumps(structured, ensure_ascii=False),
                             structured)

    def _tool_tool_call(self, args: dict[str, Any]) -> dict[str, Any]:
        tool = args.get("tool")
        if not isinstance(tool, str) or not tool:
            return self._tool_error("tool_call requires a 'tool' name")
        tool_args = args.get("arguments") or {}
        if not isinstance(tool_args, dict):
            return self._tool_error("tool 'arguments' must be an object")
        return self._call_registry_tool(tool, tool_args)

    def _call_registry_tool(self, tool: str,
                            tool_args: dict[str, Any]) -> dict[str, Any]:
        self._ensure_context()
        if self.registry is None:
            return self._tool_error(
                "no tool registry configured (server_stdio_mode=memory "
                "serves memory only)")
        reserved = sorted({"actor", "capabilities", "confirmation"}
                          .intersection(tool_args))
        if reserved:
            return self._tool_error(
                "tool arguments must not contain reserved name(s): "
                f"{', '.join(reserved)} — actor and capabilities come "
                "from the caller's principal")
        from ..core.result import Ok
        call_args = dict(tool_args)
        msg_id = getattr(self._emit_tls, "msg_id", None)
        if msg_id is not None:
            from ..core.idempotency_keys import derive_idempotency_key
            principal_name = str(
                getattr(self.principal, "name", "") or "anon")
            session = self._current_session()
            scope = session.id if session is not None else self._session_id
            key = derive_idempotency_key(
                f"mcp:{principal_name}:{scope}:{msg_id}", tool, call_args)
            if key:
                call_args["idempotency_key"] = key
        confirmation = self._maybe_elicit_confirmation(tool, call_args)
        outcome = self.registry.call(
            tool, actor=f"mcp:{self.principal.name}",
            capabilities=self.principal.grant,
            confirmation=confirmation, **call_args)
        if isinstance(outcome, Ok):
            value = outcome.unwrap()
            structured: dict[str, Any] = {"tool": tool, "ok": True}
            try:
                json.dumps(value)
                structured["result"] = value
            except (TypeError, ValueError):
                structured["result"] = str(value)
            text = (value if isinstance(value, str)
                    else json.dumps(value, ensure_ascii=False, default=str))
            return self._tool_ok(text, structured)
        err = outcome.error if hasattr(outcome, "error") else outcome
        return self._tool_error(str(getattr(err, "message", err)))

    def _maybe_elicit_confirmation(self, tool: str,
                                   call_args: dict[str, Any]) -> str | None:
        """Confirm-required tool → get the human's yes, then mint the
        registry token. Anything else returns None and the registry
        refuses honestly.

        Legacy era: ask the client with elicitation/create when it
        declares the capability (server→client request, reply
        awaited). Modern era: never send a server→client request —
        raise _InputRequired with an MRTR InputRequiredResult; the
        client retries the same tools/call with inputResponses and
        the echoed requestState (see _mrtr_confirmation). A client
        that did not declare the elicitation capability gets
        MissingRequiredClientCapability (-32021)."""
        if str(self._opt("server_elicitation", "confirm")).lower() != "confirm":
            return None
        registry = self.registry
        spec = registry.get(tool) if registry is not None else None
        if spec is None:
            return None
        from ..core.policy import Capability
        needs_confirm = bool(spec.confirm) or \
            spec.capability in Capability.CONFIRMABLE
        if not needs_confirm or spec.confirm == "biometric":
            return None
        policy = getattr(self.context, "policy", None)
        if policy is None:
            return None
        if self._current_era() == "modern":
            return self._mrtr_confirmation(tool, call_args, spec, policy)
        session = self._current_session()
        if session is None or \
                "elicitation" not in session.client_capabilities:
            return None
        try:
            result = self._server_request("elicitation/create", {
                "mode": "form",
                "message": f"Devon tool {tool!r} "
                           f"({spec.capability}) wants to run with "
                           f"arguments {json.dumps(call_args, default=str)[:500]}. "
                           f"Allow it?",
                "requestedSchema": {
                    "type": "object",
                    "properties": {
                        "confirm": {"type": "boolean",
                                    "title": "Allow this tool call"},
                    },
                    "required": ["confirm"],
                },
            })
        except MCPError as exc:
            _log.info("mcp: elicitation for %s failed: %s", tool, exc)
            return None
        content = result.get("content") or {}
        if result.get("action") != "accept" or \
                not (isinstance(content, dict) and content.get("confirm")):
            return None
        from ..core.oversight import args_digest
        digest_args = {k: v for k, v in call_args.items()
                       if k != "idempotency_key"}
        return policy.issue_confirmation(
            spec.capability, args_digest=args_digest(digest_args))

    # ── MRTR (stateless confirmation) ─────────────────────────────────
    def _request_state_key(self) -> bytes:
        """HMAC key for MRTR requestState: configured key, env
        NM_MCP_REQUEST_STATE_KEY, or a random per-process key (single
        instance only — set the key for multi-instance deploys so a
        retry can land on any instance)."""
        if self._request_state_key_bytes is None:
            configured = str(self._opt("server_request_state_key", "") or "")
            if not configured:
                configured = os.environ.get("NM_MCP_REQUEST_STATE_KEY", "")
            self._request_state_key_bytes = configured.encode("utf-8") \
                if configured else os.urandom(32)
        return self._request_state_key_bytes

    def _sign_request_state(self, payload: dict[str, Any]) -> str:
        body = base64.urlsafe_b64encode(
            json.dumps(payload, sort_keys=True,
                       separators=(",", ":")).encode("utf-8")
        ).decode("ascii").rstrip("=")
        sig = hmac.new(self._request_state_key(), body.encode("ascii"),
                       hashlib.sha256).hexdigest()
        return f"{body}.{sig}"

    def _verify_request_state(self, state: Any) -> dict[str, Any] | None:
        """Verify an echoed requestState: HMAC intact, JSON payload,
        not expired. Any failure returns None (the caller re-asks
        instead of trusting it)."""
        if not isinstance(state, str) or "." not in state:
            return None
        try:
            body, sig = state.rsplit(".", 1)
            expected = hmac.new(
                self._request_state_key(), body.encode("ascii"),
                hashlib.sha256).hexdigest()
            if not hmac.compare_digest(expected, sig):
                return None
            padded = body + "=" * (-len(body) % 4)
            payload = json.loads(base64.urlsafe_b64decode(padded))
        except Exception:  # noqa: BLE001 — tampered state is not trusted
            return None
        if not isinstance(payload, dict):
            return None
        if float(payload.get("exp", 0) or 0) < time.time():
            return None
        return payload

    def _mrtr_confirmation(self, tool: str, call_args: dict[str, Any],
                           spec: Any, policy: Any) -> str | None:
        """Stateless confirmation for one tools/call (SEP-2322).

        First attempt: raise _InputRequired with an ElicitRequest and
        a signed requestState. Retry (inputResponses + requestState
        present): verify the state, read the ElicitResult, mint the
        token on accept. Decline/cancel → None (registry refuses).
        Bad or expired state → re-ask with a fresh state, never an
        error: the spec says to ask again rather than fail."""
        from ..core.oversight import args_digest
        digest_args = {k: v for k, v in call_args.items()
                       if k != "idempotency_key"}
        digest = args_digest(digest_args)
        principal_name = str(getattr(self.principal, "name", "") or "anon")
        session = self._current_session()
        caps = session.client_capabilities if session is not None else {}
        if "elicitation" not in caps:
            raise MCPError(
                f"tool {tool!r} requires confirmation, but this client "
                "did not declare the elicitation capability",
                MISSING_CAPABILITY,
                data={"requiredCapabilities": {
                    "elicitation": {"form": {}}}})
        params = getattr(self._request_tls, "params", None) or {}
        responses = params.get("inputResponses")
        state = params.get("requestState")
        payload = self._verify_request_state(state) \
            if state is not None else None
        if isinstance(responses, dict) and payload is not None \
                and payload.get("tool") == tool \
                and payload.get("digest") == digest \
                and payload.get("principal") == principal_name:
            answer = responses.get("elicit-1")
            if isinstance(answer, dict) and \
                    answer.get("action") in ("accept", "decline", "cancel"):
                content = answer.get("content") or {}
                if answer["action"] == "accept" and \
                        isinstance(content, dict) and content.get("confirm"):
                    return policy.issue_confirmation(
                        spec.capability, args_digest=digest)
                return None
        # First attempt, or a retry whose state/answer did not check
        # out: ask again with a fresh, signed state.
        ttl = float(self._opt("server_mrtr_ttl_s", 300.0) or 300.0)
        fresh = self._sign_request_state({
            "tool": tool, "digest": digest,
            "principal": principal_name,
            "exp": time.time() + max(1.0, ttl),
            "nonce": uuid.uuid4().hex,
        })
        message = (
            f"Devon tool {tool!r} ({spec.capability}) wants to run with "
            f"arguments {json.dumps(call_args, default=str)[:500]}. "
            f"Allow it?")
        if payload is None and state is not None:
            message = ("That confirmation expired or did not match this "
                       "request — " + message)
        raise _InputRequired({
            "resultType": "input_required",
            "inputRequests": {
                "elicit-1": {
                    "method": "elicitation/create",
                    "params": {
                        "mode": "form",
                        "message": message,
                        "requestedSchema": {
                            "type": "object",
                            "properties": {
                                "confirm": {
                                    "type": "boolean",
                                    "title": "Allow this tool call"},
                            },
                            "required": ["confirm"],
                        },
                    },
                },
            },
            "requestState": fresh,
        })

    def _tool_research_run(self, args: dict[str, Any]) -> dict[str, Any]:
        self._require_cap("model.call")
        topic = self._require_str(args, "topic")
        queries = args.get("queries") or [topic]
        if isinstance(queries, str):
            queries = [queries]
        if not isinstance(queries, list) or \
                not all(isinstance(q, str) for q in queries):
            raise MCPError("'queries' must be an array of strings",
                           INVALID_PARAMS)
        max_results = self._int_arg(
            args, "max_results", 6,
            int(self._opt("server_research_max_results", 0) or 0))
        self._ensure_context()
        if self.registry is None:
            return self._tool_error("no tool registry configured "
                                    "(research needs web_search)")
        from ..research.pipeline import ResearchContext, ResearchJob, run_job
        job = ResearchJob(id=f"mcp-{uuid.uuid4().hex[:12]}", topic=topic,
                          queries=list(queries), max_results=max_results)
        rctx = ResearchContext(db=getattr(self.context, "db", None),
                               registry=self.registry)
        findings = run_job(job, rctx)
        structured = {
            "topic": topic,
            "findings": [
                {"title": f.title, "url": f.url, "snippet": f.snippet,
                 "detail": f.detail}
                for f in findings
            ],
        }
        return self._tool_ok(json.dumps(structured, ensure_ascii=False),
                             structured)

    # ── completion ─────────────────────────────────────────────────────
    def _completion_complete(self, params: dict[str, Any]) -> dict[str, Any]:
        ref = params.get("ref") or {}
        argument = params.get("argument") or {}
        arg_name = argument.get("name")
        value = str(argument.get("value") or "")
        ref_type = ref.get("type")
        if ref_type == "ref/prompt":
            name = ref.get("name")
            if not any(p["name"] == name for p in _PROMPTS):
                raise MCPError(f"unknown prompt {name!r}", INVALID_PARAMS)
            values = self._complete_prompt_argument(
                str(name), str(arg_name or ""), value)
        elif ref_type == "ref/resource":
            uri = str(ref.get("uri") or "")
            values = self._complete_resource_argument(
                uri, str(arg_name or ""), value)
        else:
            raise MCPError(f"unknown completion ref type {ref_type!r}",
                           INVALID_PARAMS)
        matched = [v for v in values if v.startswith(value)]
        page = matched[:100]  # spec cap on returned values
        return {"completion": {"values": page, "total": len(matched),
                               "hasMore": len(matched) > len(page)}}

    def _complete_prompt_argument(self, prompt_name: str, arg_name: str,
                                  value: str) -> list[str]:
        _ = value
        if arg_name in ("topic", "subject"):
            try:
                facts = self._list_active_facts(limit=0)
                seen: set[str] = set()
                out: list[str] = []
                for f in facts:
                    topic = str(f.get("text") or "").strip()
                    if topic and topic not in seen:
                        seen.add(topic)
                        out.append(topic)
                return out
            except Exception:  # noqa: BLE001
                return []
        return []

    def _complete_resource_argument(self, uri: str, arg_name: str,
                                    value: str) -> list[str]:
        _ = value
        if uri == "devon://memory/facts/{id}" and arg_name == "id":
            try:
                return [str(f.get("id"))
                        for f in self._list_active_facts(limit=0)
                        if f.get("id")]
            except Exception:  # noqa: BLE001
                return []
        if not uri or uri == "devon://memory/facts":
            return [r["uri"] for r in _RESOURCES] + [
                t["uriTemplate"] for t in _RESOURCE_TEMPLATES]
        return []

    # ── resources ──────────────────────────────────────────────────────
    def _resources_subscribe(self, params: dict[str, Any],
                             *, subscribe: bool) -> dict[str, Any]:
        uri = params.get("uri")
        if not isinstance(uri, str) or not uri:
            raise MCPError("resources/subscribe requires 'uri'",
                           INVALID_PARAMS)
        session = self._current_session()
        if session is not None:
            if subscribe:
                session.subscriptions.add(uri)
            else:
                session.subscriptions.discard(uri)
        return {}

    def _resource_not_found(self, uri: Any) -> MCPError:
        """Unknown resource: -32002 in the legacy era, -32602
        (Invalid params) in the stateless era — the 2026-07-28 spec
        removed ResourceNotFound."""
        code = INVALID_PARAMS if self._current_era() == "modern" \
            else RESOURCE_NOT_FOUND
        return MCPError(f"unknown resource {uri!r}", code)

    def _resources_read(self, params: dict[str, Any]) -> dict[str, Any]:
        uri = params.get("uri")
        if uri == "devon://system/status":
            payload: Any = self.status()
        elif uri == "devon://memory/facts":
            self._require_cap("mem.read")
            payload = self._list_active_facts(limit=0)
        elif uri == "devon://memory/entities":
            self._require_cap("mem.read")
            payload = self._read_entities()
        elif uri == "devon://memory/timeline":
            self._require_cap("mem.read")
            payload = self._read_timeline(limit=0)
        elif isinstance(uri, str) and uri.startswith(
                "devon://memory/facts/"):
            self._require_cap("mem.read")
            fact_id = uri[len("devon://memory/facts/"):]
            fact = self._read_fact(fact_id)
            if fact is None:
                raise self._resource_not_found(uri)
            payload = fact
        else:
            raise self._resource_not_found(uri)
        return {"contents": [{
            "uri": uri, "mimeType": "application/json",
            "text": json.dumps(payload, ensure_ascii=False)}]}

    def _read_fact(self, fact_id: str) -> dict[str, Any] | None:
        try:
            rows = self.two_tier.db.query(
                "SELECT id, text, confidence, valid_from, valid_to "
                "FROM tier_facts WHERE id = ? AND active = 1", (fact_id,))
        except Exception as exc:  # noqa: BLE001
            _log.debug("mcp: fact read failed", exc_info=True)
            raise MCPError(f"fact read failed for {fact_id!r}",
                           INTERNAL_ERROR) from exc
        if not rows:
            return None
        r = rows[0]
        return {"id": str(r["id"]), "text": str(r["text"]),
                "confidence": float(r["confidence"]),
                "valid_from": float(r["valid_from"]),
                "valid_to": (float(r["valid_to"])
                             if r["valid_to"] is not None else None)}

    def _list_active_facts(self, limit: int = 0) -> list[dict[str, Any]]:
        """Active facts, newest first. limit=0 = all (no hard cap).
        A sick DB is an error, never a lying empty list."""
        sql = ("SELECT id, text, confidence, valid_from, valid_to "
               "FROM tier_facts WHERE active = 1 "
               "ORDER BY created_at DESC")
        try:
            if limit > 0:
                rows = self.two_tier.db.query(sql + " LIMIT ?", (limit,))
            else:
                rows = self.two_tier.db.query(sql)
        except Exception as exc:  # noqa: BLE001
            _log.debug("mcp: fact listing failed", exc_info=True)
            raise MCPError("fact listing failed", INTERNAL_ERROR) from exc
        return [{"id": str(r["id"]), "text": str(r["text"]),
                 "confidence": float(r["confidence"]),
                 "valid_from": float(r["valid_from"]),
                 "valid_to": (float(r["valid_to"])
                              if r["valid_to"] is not None else None)}
                for r in rows]

    def _read_timeline(self, limit: int = 0) -> list[dict[str, Any]]:
        try:
            rows = self.two_tier.db.query(
                "SELECT id FROM tier_facts ORDER BY created_at DESC")
            payload: list[dict[str, Any]] = []
            seen: set[str] = set()
            for r in rows:
                for f in self.two_tier.facts.history(str(r["id"])):
                    if f.id not in seen:
                        seen.add(f.id)
                        payload.append({
                            "id": f.id, "text": f.text,
                            "valid_from": f.valid_from,
                            "valid_to": f.valid_to,
                            "supersedes": f.supersedes})
            payload.sort(key=lambda f: f["valid_from"], reverse=True)
            return payload[:limit] if limit > 0 else payload
        except MCPError:
            raise
        except Exception as exc:  # noqa: BLE001
            _log.debug("mcp: timeline read failed", exc_info=True)
            raise MCPError("timeline read failed",
                           INTERNAL_ERROR) from exc

    def _read_entities(self) -> list[dict[str, Any]]:
        try:
            from pathlib import Path
            from ..memory.types import ENTITY_TYPES
            home = getattr(self.settings, "home_path", None)
            base = (Path(home) / "memory" / "entities") if home else \
                Path(os.path.expanduser("~/.nomorals/memory/entities"))
            out: list[dict[str, Any]] = []
            if base.is_dir():
                for etype in ENTITY_TYPES:
                    d = base / etype
                    if not d.is_dir():
                        continue
                    for fp in sorted(d.glob("*.json")):
                        try:
                            out.append(json.loads(fp.read_text()))
                        except Exception:  # noqa: BLE001
                            continue
            return out
        except Exception as exc:  # noqa: BLE001
            _log.debug("mcp: entity read failed", exc_info=True)
            raise MCPError("entity read failed", INTERNAL_ERROR) from exc

    def _prompts_get(self, params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        args = params.get("arguments") or {}
        if not isinstance(args, dict):
            raise MCPError("'arguments' must be an object", INVALID_PARAMS)
        if name == "devon-brief":
            topic = args.get("topic")
            if not isinstance(topic, str) or not topic.strip():
                raise MCPError("prompt 'devon-brief' requires 'topic'",
                               INVALID_PARAMS)
            text = (f"Give me a concise briefing on {topic.strip()}, "
                    "grounded in what you remember about me.")
            description = "Ask Devon for a concise briefing"
        elif name == "devon-recall":
            subject = args.get("subject")
            if not isinstance(subject, str) or not subject.strip():
                raise MCPError("prompt 'devon-recall' requires 'subject'",
                               INVALID_PARAMS)
            text = (f"What do you remember about {subject.strip()}? "
                    "Use memory_query first and cite what you find.")
            description = "Ask Devon what she remembers"
        else:
            raise MCPError(f"unknown prompt {name!r}", INVALID_PARAMS)
        return {
            "description": description,
            "messages": [{
                "role": "user",
                "content": {"type": "text", "text": text},
            }],
        }

    # ── status / serve ─────────────────────────────────────────────────
    def status(self) -> dict[str, Any]:
        with self._lock:
            sessions = [{
                "id": s.id[:8],
                "client": s.client_info.get("name", ""),
                "protocol": s.protocol_version,
                "subscriptions": sorted(s.subscriptions),
                "age_s": round(time.time() - s.created, 1),
            } for s in self._sessions.values()]
        return {
            "name": SERVER_NAME,
            "version": SERVER_VERSION,
            "protocol_version": MCP_PROTOCOL_VERSION,
            "protocol_versions": list(_MCP_VERSIONS),
            "legacy_mode": self.legacy_mode,
            "subscriptions": len(self._subscriptions),
            "tools_mode": self.tools_mode,
            "expose": str(self._opt("server_expose", "granted")),
            "registry_wired": self.registry is not None,
            "sessions": sessions,
            # Loud token-mode failure notice (item 11): a mismatch
            # falls back to the bounded local grant, and status()
            # says so plainly instead of failing silently.
            "token_mismatch": bool(self.token_mismatch_notice),
            "token_mismatch_notice": self.token_mismatch_notice,
        }

    def serve(self, stdin: Any = None, stdout: Any = None) -> int:
        """Serve MCP over stdio (the expose_dormant entry point)."""
        return self.run_stdio(stdin=stdin, stdout=stdout)

    # ── stdio transport ────────────────────────────────────────────────
    @staticmethod
    def _read_stdio_message(stream: Any) -> dict[str, Any] | None:
        while True:
            first = stream.readline()
            if not first:
                return None
            if first.strip():
                break  # blank lines never kill the server
        if first.strip().lower().startswith(b"content-length:"):
            length = int(first.split(b":", 1)[1].strip())
            if length < 0:
                raise ValueError(f"negative Content-Length {length}")
            while True:
                line = stream.readline()
                if not line or line.strip() in (b"", b"\r"):
                    break
            raw = stream.read(length)
            if not raw:
                return None
            return json.loads(raw.decode("utf-8"))
        return json.loads(first.strip().decode("utf-8"))

    def run_stdio(self, stdin: Any = None, stdout: Any = None) -> int:
        """Serve MCP over stdio. Logs go to stderr; stdout is pure
        JSON-RPC. Concurrent dispatch by default (a slow tool call
        never blocks ping); notifications/cancelled suppresses the
        cancelled response. Returns 0 on clean EOF/disconnect."""
        stdin = stdin if stdin is not None else sys.stdin.buffer
        stdout = stdout if stdout is not None else sys.stdout.buffer
        write_lock = threading.Lock()
        self._shutdown = threading.Event()
        session = self._get_session(self._session_id, create=True)
        assert session is not None

        def emit(notification: dict[str, Any]) -> None:
            raw = (json.dumps(notification, ensure_ascii=False) + "\n"
                   ).encode("utf-8")
            with write_lock:
                stdout.write(raw)
                stdout.flush()

        session.emit = emit
        concurrency = str(self._opt("server_concurrency",
                                    "concurrent")).lower()
        max_workers = int(self._opt("server_max_workers", 0) or 0)
        # Priority lanes, not a thread per message behind a semaphore:
        # the old shape spawned unbounded threads (kept in a list that
        # only grew) and ping queued behind slow tool calls on a
        # semaphore with no priority.  Lanes give profile-aware width
        # (server_max_workers pins it), a reserved interactive lane so
        # ping/initialize/cancel never starve, per-tool FIFO, aging
        # so background work is delayed, never starved forever.
        lanes = None
        if concurrency != "sequential":
            from ..core.lanes import PriorityLaneExecutor

            lanes = PriorityLaneExecutor(
                workers=max_workers or None,
                thread_name_prefix="mcp-stdio", work_kind="unknown")
        futures: list[Any] = []

        def handle(msg: Any) -> None:
            try:
                response = self.handle_batch(msg, emit, session=session)
            except _ListenStream as exc:
                # subscriptions/listen on stdio: the acknowledgement
                # already went out via emit; stream queued frames
                # until the client disconnects (EOF) or the server
                # tears the subscription down gracefully (then the
                # result frame is sent and the stream ends).
                sub = exc.subscription
                try:
                    while not self._shutdown.is_set() \
                            and not sub.closed.is_set():
                        try:
                            frame = sub.queue.get(timeout=1)
                        except queue.Empty:
                            continue
                        emit(frame)
                    if sub.closed.is_set() and \
                            not self._shutdown.is_set():
                        emit(self._ok(sub.id, {
                            "resultType": "complete",
                            "_meta": {
                                _META_SUBSCRIPTION_ID: sub.id,
                                **self._server_info_meta(),
                            },
                        }))
                except (BrokenPipeError, ConnectionResetError):
                    pass
                finally:
                    with self._lock:
                        self._subscriptions.pop(sub.id, None)
                return
            except (BrokenPipeError, ConnectionResetError):
                return
            if response is None:
                return
            if isinstance(response, list) and not response:
                return
            try:
                emit(response)  # type: ignore[arg-type]
            except (BrokenPipeError, ConnectionResetError):
                pass

        _log.info("mcp: serving over stdio (%s)", concurrency)
        try:
            while True:
                try:
                    msg = self._read_stdio_message(stdin)
                except (json.JSONDecodeError, ValueError,
                        UnicodeDecodeError) as exc:
                    try:
                        emit(self._err(None, PARSE_ERROR,
                                       f"parse error: {exc}"))
                    except (BrokenPipeError, ConnectionResetError):
                        break
                    continue
                except OSError as exc:
                    _log.info("mcp: stdio read failed: %s", exc)
                    break
                if msg is None:
                    break
                # Replies to server→client requests route inline so a
                # blocked elicitation unblocks even in sequential mode.
                if isinstance(msg, dict) and "method" not in msg and \
                        ("result" in msg or "error" in msg):
                    self.handle_client_response(session, msg)
                    continue
                # Handshake barrier: initialize / discover /
                # notifications/initialized run inline, in read
                # order, so the session is established (and its
                # response emitted) before any later message is
                # dispatched to a lane — concurrent lanes could
                # otherwise answer tools/list before initialize.
                _method = (str(msg.get("method") or "")
                           if isinstance(msg, dict) else "")
                if concurrency == "sequential" or lanes is None \
                        or _method in ("initialize", "server/discover",
                                       "notifications/initialized"):
                    handle(msg)
                else:
                    from ..core.lanes import INTERACTIVE, STANDARD

                    method = (str(msg.get("method") or "")
                              if isinstance(msg, dict) else "")
                    params = (msg.get("params") or {}
                              if isinstance(msg, dict) else {})
                    tool = (str(params.get("name") or "")
                            if method == "tools/call"
                            and isinstance(params, dict) else "")
                    futures[:] = [f for f in futures if not f.done()]
                    futures.append(lanes.submit(
                        handle, msg,
                        priority=(INTERACTIVE if method in (
                            "ping", "initialize", "server/discover",
                            "notifications/cancelled",
                            "notifications/initialized") else STANDARD),
                        key=f"mcp-stdio:{tool}" if tool else None))
        except (BrokenPipeError, ConnectionResetError):
            _log.info("mcp: stdio client disconnected")
        # EOF: tell listen streams the client is gone, then drain
        # in-flight work — a client that half-closed stdin is still
        # reading responses. No timeout: the client owns
        # the process lifetime and can kill a hung tool.
        self._shutdown.set()
        if lanes is not None:
            lanes.shutdown(wait=True)  # drain in-flight, then stop
        _log.info("mcp: stdio EOF, shutting down")
        return 0

    # ── HTTP transport ─────────────────────────────────────────────────
    def handle_http(self, body: Any, *, principal: Any = None) -> Any:
        """Buffered HTTP compat: one JSON-RPC message/batch → payload."""
        def emit(notification: dict[str, Any]) -> None:
            _ = notification
        return self.handle_batch(body, emit, principal=principal)

    def _validate_http_headers(
            self, messages: list[Any],
            headers: dict[str, str] | None) -> tuple[Any, int, str] | None:
        """Validate Streamable-HTTP headers for modern requests.

        The 2026-07-28 spec requires, on every POST: MCP-Protocol-
        Version (must match the request's _meta protocolVersion),
        Mcp-Method (must match the method), and Mcp-Name for
        tools/call, resources/read and prompts/get (must match the
        target name/uri). A mismatch is HeaderMismatch (-32020).
        Legacy requests and header-less (buffered) callers skip this.
        Returns (msg_id, code, message) on failure, else None."""
        if not headers:
            return None
        for msg in messages:
            if not isinstance(msg, dict):
                continue
            method = msg.get("method")
            if not isinstance(method, str):
                continue
            params = msg.get("params") or {}
            if not isinstance(params, dict):
                params = {}
            if self._classify_era(method, params, headers) != "modern":
                continue
            meta = params.get("_meta") or {}
            version = headers.get("mcp-protocol-version")
            if version != meta.get(_META_PROTOCOL_VERSION):
                return (msg.get("id"), HEADER_MISMATCH,
                        "MCP-Protocol-Version header must match "
                        "params._meta.io.modelcontextprotocol/"
                        "protocolVersion")
            if headers.get("mcp-method") != method:
                return (msg.get("id"), HEADER_MISMATCH,
                        "Mcp-Method header must match the method")
            name = headers.get("mcp-name")
            if method == "tools/call":
                if name != params.get("name"):
                    return (msg.get("id"), HEADER_MISMATCH,
                            "Mcp-Name header must match tools/call "
                            "params.name")
            elif method == "resources/read":
                if name != params.get("uri"):
                    return (msg.get("id"), HEADER_MISMATCH,
                            "Mcp-Name header must match resources/read "
                            "params.uri")
            elif method == "prompts/get":
                if name != params.get("name"):
                    return (msg.get("id"), HEADER_MISMATCH,
                            "Mcp-Name header must match prompts/get "
                            "params.name")
        return None

    def handle_http_request(
            self, body: Any, *, principal: Any = None,
            session_id: str | None = None,
            emit: EmitFn | None = None,
            headers: dict[str, str] | None = None,
            ) -> tuple[int, dict[str, str], Any]:
        """Streamable-HTTP semantics.

        Legacy: session issuance on initialize, unknown session →
        404, notifications/responses → 202. Modern: no session is
        created or required — a Mcp-Session-Id header is ignored
        entirely — and header mismatches are 400 HeaderMismatch
        (-32020). Returns (status, extra_headers, payload-or-None)."""
        headers = {str(k).lower(): str(v)
                   for k, v in (headers or {}).items()}
        messages = body if isinstance(body, list) else [body]
        header_error = self._validate_http_headers(messages, headers)
        if header_error is not None:
            msg_id, code, message = header_error
            return 400, {}, self._err(msg_id, code, message)
        is_initialize = any(
            isinstance(m, dict) and m.get("method") == "initialize"
            for m in messages)
        is_modern = any(
            isinstance(m, dict) and self._classify_era(
                str(m.get("method") or ""),
                m.get("params") if isinstance(m.get("params"), dict)
                else {}, headers) == "modern"
            for m in messages)
        session: _Session | None = None
        extra: dict[str, str] = {}
        if is_modern:
            # Stateless: sessions do not exist. A presented
            # Mcp-Session-Id is ignored, never validated; no new
            # session is issued even for initialize (modern
            # initialize is refused by dispatch).
            session = None
        elif session_id:
            session = self._get_session(session_id)
            if session is None and not is_initialize:
                return 404, extra, {
                    "jsonrpc": "2.0", "id": None,
                    "error": {"code": INVALID_REQUEST,
                              "message": "unknown or expired session; "
                                         "re-initialize"}}
        if is_initialize and not is_modern:
            session = self._get_session(None, create=True)
            assert session is not None
            extra["Mcp-Session-Id"] = session.id
        if session is not None:
            if principal is not None:
                session.principal = principal
            if emit is not None:
                session.emit = emit
        collected: list[dict[str, Any]] = []

        def _emit(notification: dict[str, Any]) -> None:
            collected.append(notification)
            if emit is not None:
                emit(notification)

        response = self.handle_batch(body, _emit, principal=principal,
                                     session=session, headers=headers)
        if response is None or (isinstance(response, list)
                                and not response):
            return 202, extra, None
        if emit is not None:
            # SSE mode: notifications already streamed; the caller
            # streams the response frame too.
            return 200, extra, response
        return 200, extra, response


class _suppress_attr:
    def __enter__(self) -> None:
        return None

    def __exit__(self, exc_type: Any, *exc: Any) -> bool:
        return exc_type is AttributeError


# ── mounting on the existing API server ────────────────────────────────

def _origin_allowed(origin: str | None, mcp: MCPServer) -> bool:
    """DNS-rebinding guard: no Origin (non-browser client) or a
    localhost/configured Origin passes; anything else is refused."""
    if not origin:
        return True
    allowed = [str(o) for o in
               (mcp._opt("server_allowed_origins", []) or [])]  # noqa: SLF001
    if "*" in allowed or origin in allowed:
        return True
    from urllib.parse import urlparse
    host = (urlparse(origin).hostname or "").lower()
    return host in ("localhost", "127.0.0.1", "::1")


def register_mcp(api_server: Any, mcp: MCPServer) -> None:
    """Mount Streamable HTTP MCP on an APIServer: POST/GET/DELETE /mcp."""
    api_server._mcp_server = mcp  # noqa: SLF001
    if mcp._principal_resolver is None:  # noqa: SLF001
        own = mcp._principal  # noqa: SLF001

        def _resolve_inflight() -> Any:
            inflight = getattr(api_server, "_inflight_principal", None)
            resolved = inflight() if inflight is not None else None
            return resolved if resolved is not None else own

        mcp._principal_resolver = _resolve_inflight  # noqa: SLF001
    batch_routes = getattr(api_server, "_batch_routes", None)
    if batch_routes is not None:
        batch_routes.add(("POST", "/mcp"))

    @api_server.route("POST", "/mcp",
                      description="Model Context Protocol: Streamable "
                                  "HTTP JSON-RPC endpoint (initialize, "
                                  "tools/list, tools/call, resources/*, "
                                  "prompts/*).")
    def mcp_endpoint(body: dict[str, Any], query: dict[str, str],
                     headers: dict[str, str] | None = None) -> Any:
        _ = query
        headers = {str(k).lower(): v for k, v in (headers or {}).items()}
        if not _origin_allowed(headers.get("origin"), mcp):
            return {"jsonrpc": "2.0", "id": None,
                    "error": {"code": INVALID_REQUEST,
                              "message": "origin not allowed"}}
        try:
            status, extra, payload = mcp.handle_http_request(
                body, session_id=headers.get("mcp-session-id"),
                headers=headers)
        except _ListenStream:
            # The buffered router cannot stream; the real SSE path is
            # serve_mcp_http. Say so plainly instead of hanging.
            return {"jsonrpc": "2.0", "id": None,
                    "error": {"code": INTERNAL_ERROR,
                              "message": "subscriptions/listen needs a "
                                         "streaming transport (POST /mcp "
                                         "with Accept: text/event-stream "
                                         "on the live HTTP server)"}}
        if payload is None:
            return {"jsonrpc": "2.0", "id": None, "result": {}}
        if extra:
            # Session id also rides in the payload meta for buffered
            # clients that cannot read headers through this router;
            # SSE/real-header path sets the actual header.
            if isinstance(payload, dict) and "result" in payload and \
                    isinstance(payload["result"], dict):
                payload = dict(payload)
                result = dict(payload["result"])
                result["_meta"] = {"mcpSessionId":
                                   extra.get("Mcp-Session-Id")}
                payload["result"] = result
        _ = status
        return payload


def serve_mcp_http(handler: Any, api_server: Any, mcp: MCPServer,
                   method: str, raw_body: bytes, *,
                   principal: Any = None) -> None:
    """Serve /mcp with real Streamable-HTTP semantics from the HTTP
    handler's special case (mirrors the ACP SSE precedent):
    POST JSON or SSE by Accept, GET notification stream, DELETE
    session termination. Session + Origin + protocol-version
    headers are honored here, where headers are visible."""
    headers = {str(k).lower(): v for k, v in handler.headers.items()}

    def _send_json(status: int, payload: Any,
                   extra: dict[str, str] | None = None) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        handler.send_response(status)
        handler.send_header("Content-Type", "application/json")
        handler.send_header("Content-Length", str(len(raw)))
        handler.send_header("Cache-Control", "no-store")
        for key, value in (extra or {}).items():
            handler.send_header(key, value)
        handler.end_headers()
        handler.wfile.write(raw)

    if not _origin_allowed(headers.get("origin"), mcp):
        _send_json(403, {"jsonrpc": "2.0", "id": None,
                         "error": {"code": INVALID_REQUEST,
                                   "message": "origin not allowed"}})
        return
    protocol = headers.get("mcp-protocol-version")
    if protocol and protocol not in _ACCEPTED_HEADER_VERSIONS:
        _send_json(400, {"jsonrpc": "2.0", "id": None,
                         "error": {"code": UNSUPPORTED_VERSION,
                                   "message": "unsupported "
                                              "MCP-Protocol-Version "
                                              f"{protocol!r}",
                                   "data": {
                                       "supported": list(
                                           _ACCEPTED_HEADER_VERSIONS),
                                       "requested": protocol}}})
        return
    session_id = headers.get("mcp-session-id")

    def _send_405(message: str) -> None:
        raw = json.dumps({"jsonrpc": "2.0", "id": None,
                          "error": {"code": METHOD_NOT_FOUND,
                                    "message": message}},
                         ensure_ascii=False).encode("utf-8")
        handler.send_response(405)
        handler.send_header("Content-Type", "application/json")
        handler.send_header("Content-Length", str(len(raw)))
        handler.send_header("Cache-Control", "no-store")
        handler.send_header("Allow", "POST")
        handler.end_headers()
        handler.wfile.write(raw)

    if method == "DELETE":
        # Stateless era: no sessions, so no DELETE. Legacy: terminate.
        if not session_id:
            _send_405("DELETE /mcp is not supported in the stateless "
                      "protocol (2026-07-28); legacy DELETE needs a "
                      "Mcp-Session-Id")
            return
        if session_id and mcp.terminate_session(session_id):
            handler.send_response(204)
            handler.end_headers()
        else:
            _send_json(404, {"jsonrpc": "2.0", "id": None,
                             "error": {"code": INVALID_REQUEST,
                                       "message": "unknown session"}})
        return

    if method == "GET":
        # Stateless era: GET is gone (405). Legacy: the notification
        # stream needs a live session.
        if not session_id:
            _send_405("GET /mcp is not supported in the stateless "
                      "protocol (2026-07-28); use subscriptions/listen "
                      "over POST instead. Legacy GET needs a live "
                      "Mcp-Session-Id (initialize first)")
            return
        session = mcp._get_session(session_id) if session_id else None  # noqa: SLF001
        if session is None:
            _send_json(404, {"jsonrpc": "2.0", "id": None,
                             "error": {"code": INVALID_REQUEST,
                                       "message": "GET /mcp needs a "
                                                  "live Mcp-Session-Id "
                                                  "(initialize first)"}})
            return
        handler.send_response(200)
        handler.send_header("Content-Type", "text/event-stream")
        handler.send_header("Cache-Control", "no-store")
        handler.send_header("X-Accel-Buffering", "no")
        handler.end_headers()
        frames: queue.Queue = queue.Queue()

        def _emit(notification: dict[str, Any]) -> None:
            frames.put(notification)

        session.emit = _emit
        try:
            while True:
                try:
                    frame = frames.get(timeout=15)
                except queue.Empty:
                    handler.wfile.write(b": keepalive\n\n")
                    handler.wfile.flush()
                    continue
                raw = ("data: " + json.dumps(frame, ensure_ascii=False)
                       + "\n\n").encode("utf-8")
                handler.wfile.write(raw)
                handler.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            if session.emit is _emit:
                session.emit = None
        return

    # POST
    try:
        body = json.loads(raw_body.decode("utf-8")) if raw_body else {}
    except (UnicodeDecodeError, json.JSONDecodeError):
        _send_json(400, {"jsonrpc": "2.0", "id": None,
                         "error": {"code": PARSE_ERROR,
                                   "message": "body is not valid JSON"}})
        return
    wants_sse = "text/event-stream" in headers.get("accept", "").lower()
    if not wants_sse:
        try:
            status, extra, payload = mcp.handle_http_request(
                body, principal=principal, session_id=session_id,
                headers=headers)
        except _ListenStream:
            # subscriptions/listen is a long-lived stream; a plain
            # JSON POST cannot carry it.
            _send_json(400, {"jsonrpc": "2.0", "id": None,
                             "error": {"code": INTERNAL_ERROR,
                                       "message": "subscriptions/listen "
                                                  "requires an SSE "
                                                  "response (Accept: "
                                                  "text/event-stream)"}})
            return
        if payload is None:
            handler.send_response(202)
            for key, value in extra.items():
                handler.send_header(key, value)
            handler.end_headers()
            return
        _send_json(status, payload, extra)
        return
    # SSE: notifications first, then the response. Handling runs
    # before headers so initialize can put Mcp-Session-Id on the
    # wire (spec: session id rides the initialize response header).
    buffered: list[dict[str, Any]] = []
    try:
        status, extra, payload = mcp.handle_http_request(
            body, principal=principal, session_id=session_id,
            emit=buffered.append, headers=headers)
    except _ListenStream as exc:
        # subscriptions/listen: the acknowledgement already sits in
        # buffered; stream queued notifications until the client
        # disconnects or the server tears the subscription down
        # gracefully (then the result frame ends the stream).
        sub = exc.subscription
        handler.send_response(200)
        handler.send_header("Content-Type", "text/event-stream")
        handler.send_header("Cache-Control", "no-store")
        handler.send_header("X-Accel-Buffering", "no")
        handler.end_headers()
        try:
            for frame in buffered:
                raw = ("data: " + json.dumps(frame, ensure_ascii=False)
                       + "\n\n").encode("utf-8")
                handler.wfile.write(raw)
                handler.wfile.flush()
            while not sub.closed.is_set():
                try:
                    frame = sub.queue.get(timeout=15)
                except queue.Empty:
                    handler.wfile.write(b": keepalive\n\n")
                    handler.wfile.flush()
                    continue
                raw = ("data: " + json.dumps(frame, ensure_ascii=False)
                       + "\n\n").encode("utf-8")
                handler.wfile.write(raw)
                handler.wfile.flush()
            result = {"jsonrpc": "2.0", "id": sub.id,
                      "result": {"resultType": "complete",
                                 "_meta": {
                                     _META_SUBSCRIPTION_ID: sub.id,
                                     **mcp._server_info_meta(),  # noqa: SLF001
                                 }}}
            raw = ("data: " + json.dumps(result, ensure_ascii=False)
                   + "\n\n").encode("utf-8")
            handler.wfile.write(raw)
            handler.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            with mcp._lock:  # noqa: SLF001
                mcp._subscriptions.pop(sub.id, None)  # noqa: SLF001
        return
    handler.send_response(status if payload is not None else 202)
    handler.send_header("Content-Type", "text/event-stream")
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("X-Accel-Buffering", "no")
    for key, value in extra.items():
        handler.send_header(key, value)
    handler.end_headers()
    try:
        frames = list(buffered)
        if payload is not None:
            frames += payload if isinstance(payload, list) else [payload]
        for frame in frames:
            raw = ("data: " + json.dumps(frame, ensure_ascii=False)
                   + "\n\n").encode("utf-8")
            handler.wfile.write(raw)
            handler.wfile.flush()
    except (BrokenPipeError, ConnectionResetError, OSError):
        pass


def server_info(context: Any = None, *,
                settings: Any = None) -> dict[str, Any]:
    """How external clients connect to Devon's MCP server."""
    settings = settings if settings is not None else \
        getattr(context, "settings", None)
    api = getattr(settings, "api", None)
    host = str(getattr(api, "host", "") or "127.0.0.1")
    port = int(getattr(api, "port", 0) or 8731)
    python = sys.executable or "python"
    stdio_command = f"{python} -m nomorals.api.mcp_server --stdio"
    return {
        "name": SERVER_NAME,
        "version": SERVER_VERSION,
        "protocol_version": MCP_PROTOCOL_VERSION,
        "protocol_versions": list(_MCP_VERSIONS),
        "stateless_protocol_version": MCP_PROTOCOL_VERSION,
        "stdio_command": stdio_command,
        "http_endpoint": f"http://{host}:{port}/mcp",
        "http_mounted": bool(getattr(context, "_mcp_mounted", False)),
        "tools_mode": str(_setting(settings, "server_tools", "both")),
        "expose": str(_setting(settings, "server_expose", "granted")),
        "sessions": 0,
        "client_config": {
            "mcpServers": {
                "devon": {
                    "command": python,
                    "args": ["-m", "nomorals.api.mcp_server", "--stdio"],
                }
            }
        },
    }


# ── stdio entry point ─────────────────────────────────────────────────

def _build_stdio_context(mode: str, settings: Any) -> Any:
    """The stdio context: memory + full registry, NO grant of its own.

    Built with ``CapabilitySet.none()`` (profile-runtime Track B,
    item 11): safety used to rest on every call site passing the
    principal grant explicitly — the one registry call site
    (``_call_registry_tool``) does — but a context built without an
    explicit grant used to be owner-full, so any future call site
    that forgot the grant would silently run as the owner. Now a
    forgotten grant is deny-closed instead.
    """
    from ..agents.context import build_context
    from ..core.policy import CapabilitySet
    if mode == "full":
        return build_context(settings, actor="mcp-stdio",
                             capabilities=CapabilitySet.none())
    # standard: memory + full registry, no router probe/executor pool.
    return build_context(settings, actor="mcp-stdio",
                         with_router=False, with_executor=False,
                         capabilities=CapabilitySet.none())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Devon MCP server (Model Context Protocol) over stdio")
    parser.add_argument("--stdio", action="store_true",
                        help="serve JSON-RPC 2.0 over stdin/stdout")
    parser.add_argument("--mode", choices=["standard", "full", "memory"],
                        default="",
                        help="boot depth (default: mcp.server_stdio_mode)")
    parser.add_argument("--principal",
                        choices=["local", "owner", "token"], default="",
                        help="principal grant (default: "
                             "mcp.server_stdio_principal)")
    args = parser.parse_args(argv)
    if not args.stdio:
        parser.error("--stdio is required (MCP clients spawn this over stdio)")
    # stdout is the protocol channel from here on (see below).
    protocol_stdout = os.fdopen(os.dup(sys.stdout.fileno()), "wb")
    sys.stdout = sys.stderr
    from ..core.config import get_settings
    settings = get_settings()
    mode = args.mode or str(
        _setting(settings, "server_stdio_mode", "standard")).lower()
    principal_mode = args.principal or str(
        _setting(settings, "server_stdio_principal", "local")).lower()
    principal = None
    if principal_mode == "owner":
        from .server import OWNER_PRINCIPAL
        principal = OWNER_PRINCIPAL
    elif principal_mode == "token":
        from .server import DEFAULT_PRINCIPAL, OWNER_PRINCIPAL
        expected = str(getattr(getattr(settings, "api", None),
                               "token", "") or "")
        presented = os.environ.get("NM_MCP_TOKEN", "")
        principal = OWNER_PRINCIPAL if expected and \
            presented == expected else DEFAULT_PRINCIPAL
        if principal is DEFAULT_PRINCIPAL:
            # Loud failure notice (item 11): the safe fallback to
            # the bounded local grant is kept, but the mismatch is
            # recorded on the server and surfaced in status()
            # instead of a single quiet warning line.
            _log.error(
                "mcp: NM_MCP_TOKEN missing/mismatched — REFUSED owner "
                "principal; serving with the bounded local grant. "
                "Set NM_MCP_TOKEN to the configured api token to "
                "restore owner access.")
            _token_notice = (
                "NM_MCP_TOKEN missing/mismatched: owner principal "
                "refused, serving with the bounded local grant")
    mcp = MCPServer(settings=settings, principal=principal)
    if principal_mode == "token" and principal is DEFAULT_PRINCIPAL:
        mcp.token_mismatch_notice = _token_notice
    if mode != "memory":
        mcp.set_context_factory(
            lambda: _build_stdio_context(mode, settings))
    _log.info("mcp: stdio mode=%s principal=%s", mode, principal_mode)
    return mcp.run_stdio(stdout=protocol_stdout)


if __name__ == "__main__":
    sys.exit(main())
