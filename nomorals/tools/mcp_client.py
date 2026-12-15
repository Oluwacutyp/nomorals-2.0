"""MCP CLIENT — Devon calling external MCP servers.

The mirror image of ``nomorals/api/mcp_server.py``: that module SERVES
MCP (Devon as infrastructure); this one CONSUMES it (Devon as a client
of other servers). Same protocol version (2025-11-25), same JSON-RPC
2.0 shape, same honesty rules — a method the other side does not
implement is a -32601, never fake success; a server that dies, hangs,
or speaks malformed JSON is reported, never papered over.

Transports (stdlib only, no new dependency):
  * stdio — spawn the server as a subprocess, newline-delimited
    JSON-RPC over stdin/stdout (the server may also use
    Content-Length framing; the reader accepts both).
  * Streamable HTTP — POST JSON-RPC to the server's endpoint, Accept
    ``application/json, text/event-stream``; a JSON body or an SSE
    stream comes back. This is the current-spec HTTP transport
    (2025-03-26+); the legacy SSE GET /sse + POST endpoint dance is
    NOT implemented — no named server needs it, and the spec
    deprecated it.

Server→client requests: roots/list is answered from config
(``mcp.roots``, default the NM_HOME directory); sampling and
elicitation are user-configurable (``mcp.sampling`` off|devon,
``mcp.elicitation`` off|decline) and honestly refused (-32601) when
off — never fake success. Progress notifications, log messages, and
list-changed notifications are received and acted on (cached lists
invalidate; progress reaches the caller's callback).

Known servers (``DEFAULT_MCP_SERVERS``) are shipped DEFAULTS only.
The effective registry is built from config (``mcp.servers`` in the
TOML — see ``nomorals/core/config.py`` MCPSettings): a config entry
with a known name overrides that server's default, a new name adds a
server. Nothing connects by default — the master switch
(``mcp.enabled``) AND each server's ``enabled`` flag must be on.
Tokens live in the environment/vault at spawn time (the ``env`` list
names variables to pass through); no token is ever in config or code.

Bounds: no hard caps. Per-call timeout (default 30s, per-server
overridable, 0 = wait forever), per-frame payload cap and
per-manager connection budget are user-configurable with unlimited
(0) as the default. A slow server fails its own call; it never
stalls the brain, and a timed-out call sends notifications/cancelled.
"""

from __future__ import annotations

import contextlib
import json
import os
import queue
import subprocess
import threading
import uuid
import urllib.error
import urllib.request
from dataclasses import dataclass, field, replace
from typing import Any

from ..core.logging_setup import get_logger
from ..core.http import http_urlopen
from ..core.limits import register_cap

_log = get_logger(__name__)

__all__ = [
    "MCPClientError",
    "MCPTimeoutError",
    "MCPSessionExpiredError",
    "MCPServerConfig",
    "DEFAULT_MCP_SERVERS",
    "MCP_PROTOCOL_VERSION",
    "MCPClient",
    "MCPClientManager",
    "effective_mcp_servers",
    "control_mcp",
    "register",
]

MCP_PROTOCOL_VERSION = "2025-11-25"

#: Protocol versions we can speak, newest first. initialize negotiates
#: the highest version both sides support (never above our own).
_MCP_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")

CLIENT_NAME = "devon"
CLIENT_VERSION = "2.0"

DEFAULT_TIMEOUT_S = 30.0
#: Most bytes in one MCP response body. Registered cap (slice 27);
#: 0 = unlimited (the default everywhere a cap exists — every
#: enforcement site already guards with ``> 0``).
DEFAULT_MAX_PAYLOAD_BYTES = register_cap(
    "NM_TOOLS_MCP_MAX_PAYLOAD_BYTES",
    0,
    area="tools",
    what="most bytes in one MCP server response body (0 = unlimited)",
    protective=True,
)
DEFAULT_MAX_SERVERS = 0

#: JSON-RPC error codes (mirrors the server module).
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603


class MCPClientError(Exception):
    """The server, the transport, or the protocol failed. Never silent."""

    def __init__(self, message: str, code: int = INTERNAL_ERROR) -> None:
        super().__init__(message)
        self.code = code


class MCPSessionExpiredError(MCPClientError):
    """The HTTP session is gone server-side (404 with a session id);
    the client re-initializes once and retries."""


class MCPTimeoutError(MCPClientError):
    """A single MCP call ran past its timeout. The server is not dead —
    only that call is; the connection stays usable."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code=INTERNAL_ERROR)


# ── server configuration ────────────────────────────────────────────────

@dataclass
class MCPServerConfig:
    """One MCP server as the client sees it.

    ``env`` names environment variables passed through to the spawned
    server (values come from the process environment / vault at spawn
    time — the config only names them). ``notes`` is human text shown
    by /mcp status (e.g. "needs the Blender add-on running").
    ``transport`` is "stdio" or "http" on a resolved config; the empty
    string means unset and only ever appears on a config override
    (from_dict / MCPServerEntry), where merge() inherits the default.
    """

    name: str
    command: str = ""
    args: list[str] = field(default_factory=list)
    env: list[str] = field(default_factory=list)
    transport: str = "stdio"  # stdio | http
    url: str = ""
    enabled: bool = False
    timeout_s: float = 0.0  # 0 = the manager default
    notes: str = ""
    #: Literal environment values for the spawned server (ACP-declared
    #: servers: the client hands over the values, not just the names).
    #: Constructor-only — ``from_dict`` still rejects it, so no TOML
    #: config can ever carry a literal secret (see the module docstring:
    #: tokens live in the environment/vault, never in config or code).
    env_values: dict[str, str] = field(default_factory=dict)
    #: Literal HTTP headers for Streamable-HTTP servers (ACP-declared
    #: servers with auth). Constructor-only, same reason as env_values.
    headers: dict[str, str] = field(default_factory=dict)
    #: HTTP headers whose values come from named environment variables
    #: at connect time ({"X-Agent-Key": "CEKI_AGENT_KEY"}). This is the
    #: config-safe way to authenticate an HTTP server: the TOML names
    #: the variable, never the secret.
    headers_env: dict[str, str] = field(default_factory=dict)
    #: stdio environment inheritance: "" = manager default, "all" =
    #: full process environment, "minimal" = system basics + ``env``.
    env_inherit: str = ""
    #: OAuth: "" = inherit mcp.oauth, "auto" | "off".
    oauth: str = ""

    def validate(self) -> None:
        """The config is usable as a server (called on the EFFECTIVE
        registry — a config override is a partial and is never
        validated on its own)."""
        if self.transport not in ("stdio", "http"):
            raise MCPClientError(
                f"mcp server {self.name!r}: transport must be 'stdio' "
                f"or 'http', got {self.transport!r}")
        if self.transport == "stdio" and not self.command:
            raise MCPClientError(
                f"mcp server {self.name!r}: stdio needs a command")
        if self.transport == "http" and not self.url:
            raise MCPClientError(
                f"mcp server {self.name!r}: http needs a url")

    @classmethod
    def from_dict(cls, name: str, raw: dict[str, Any]) -> MCPServerConfig:
        unknown = set(raw) - {
            "command", "args", "env", "transport", "url", "enabled",
            "timeout_s", "notes", "headers_env", "env_inherit", "oauth"}
        if unknown:
            raise MCPClientError(
                f"mcp server {name!r}: unknown key(s) {sorted(unknown)}")
        headers_env_raw = raw.get("headers_env") or {}
        if not isinstance(headers_env_raw, dict):
            raise MCPClientError(
                f"mcp server {name!r}: headers_env must be a table of "
                f"header = \"ENV_VAR_NAME\"")
        return cls(
            name=name,
            command=str(raw.get("command") or ""),
            args=[str(a) for a in (raw.get("args") or [])],
            env=[str(e) for e in (raw.get("env") or [])],
            # Empty transport = not set (an override inherits the
            # default's transport in merge(); a brand-new server gets
            # stdio in effective_mcp_servers). Never default to
            # "stdio" here: that would overwrite a shipped HTTP
            # server's transport on merge.
            transport=str(raw.get("transport") or ""),
            url=str(raw.get("url") or ""),
            enabled=bool(raw.get("enabled", False)),
            timeout_s=float(raw.get("timeout_s") or 0.0),
            notes=str(raw.get("notes") or ""),
            headers_env={str(k): str(v) for k, v in
                         headers_env_raw.items()},
            env_inherit=str(raw.get("env_inherit") or ""),
            oauth=str(raw.get("oauth") or ""),
        )

    def merge(self, override: MCPServerConfig) -> MCPServerConfig:
        """A config entry overriding this default, field by field.

        Only set fields win: a non-empty command/args/env/url/notes,
        an explicit transport, an explicit enabled, a non-zero
        timeout. An override that sets nothing changes nothing — in
        particular an override that leaves transport empty inherits
        this default's transport (an ``{enabled: true}`` override must
        never flip a shipped HTTP server to stdio).
        """
        return MCPServerConfig(
            name=self.name,
            command=override.command or self.command,
            args=list(override.args) if override.args else list(self.args),
            env=list(override.env) if override.env else list(self.env),
            transport=override.transport or self.transport,
            url=override.url or self.url,
            enabled=override.enabled,
            timeout_s=override.timeout_s or self.timeout_s,
            notes=override.notes or self.notes,
            headers_env=(dict(override.headers_env)
                         if override.headers_env
                         else dict(self.headers_env)),
            env_inherit=override.env_inherit or self.env_inherit,
            oauth=override.oauth or self.oauth,
            env_values=dict(override.env_values or self.env_values),
            headers=dict(override.headers or self.headers),
        )


#: Shipped defaults for the servers Devon knows. DEFAULTS ONLY — the
#: effective registry comes from config (see effective_mcp_servers).
#: All disabled: nothing connects until the operator enables it.
#: Commands verified against the projects' own docs (2026-11-14):
#:   context7  — npx @upstash/context7-mcp (stdio)
#:   github    — npx @modelcontextprotocol/server-github (stdio;
#:               needs GITHUB_PERSONAL_ACCESS_TOKEN in the environment)
#:   playwright — npx @playwright/mcp@latest (stdio)
#:   serena    — uvx --from git+https://github.com/oraios/serena
#:               serena start-mcp-server (stdio)
#:   graphify  — hosted Streamable HTTP https://api.graphify.com/mcp
#:               (OAuth browser sign-in on first connect; no API key.
#:               Local alternative: `uv tool install "graphifyy[mcp]"`
#:               then `python -m graphify.serve <graph.json>` over stdio.)
#:   blender   — uvx mcp-for-blender (stdio; the MCP for Blender
#:               add-on must be installed and its server started in
#:               Blender — `uvx mcp-for-blender install-addon`).
#:   since-cutoff — uvx since-cutoff@latest mcp (stdio; read-only,
#:               no key: what changed in pinned Python APIs since the
#:               model's training cutoff).
#:   bestax    — npx -y bestax-mcp (stdio; Bulma React component
#:               props, examples and skills).
#:   upload-post — npx -y @upload-post/mcp (stdio; needs
#:               UPLOAD_POST_API_KEY in the environment; social
#:               publishing across TikTok, YouTube, Instagram,
#:               LinkedIn, Facebook, Threads, Pinterest, Reddit,
#:               Bluesky, X, WordPress and more).
#:   humanpages — npx -y humanpages (stdio; hire real humans for
#:               tasks agents cannot do — registers as an agent on
#:               first use; a hire costs money only when the owner
#:               approves one).
#:   sato-hub  — hosted Streamable HTTP https://satohub.ai/api/mcp
#:               (keyless; scored index of onchain-agent tooling +
#:               preflight checks, 41 of 47 tools read-only).
#:   ceki      — hosted Streamable HTTP https://api.ceki.me/mcp/agent
#:               (rents real residential Chrome browsers, per-minute
#:               crypto billing; public tools need no key, authed
#:               tools need an X-Agent-Key header — set CEKI_AGENT_KEY in the
#:               environment and the shipped headers_env mapping
#:               sends it).
DEFAULT_MCP_SERVERS: dict[str, MCPServerConfig] = {
    "context7": MCPServerConfig(
        name="context7",
        command="npx",
        args=["-y", "@upstash/context7-mcp"],
        notes="Version-specific library docs.",
    ),
    "github": MCPServerConfig(
        name="github",
        command="npx",
        args=["-y", "@modelcontextprotocol/server-github"],
        env=["GITHUB_PERSONAL_ACCESS_TOKEN"],
        notes="Needs GITHUB_PERSONAL_ACCESS_TOKEN in the environment.",
    ),
    "playwright": MCPServerConfig(
        name="playwright",
        command="npx",
        args=["-y", "@playwright/mcp@latest"],
        notes="Accessibility-tree browser control.",
    ),
    "serena": MCPServerConfig(
        name="serena",
        command="uvx",
        args=["--from", "git+https://github.com/oraios/serena",
              "serena", "start-mcp-server"],
        timeout_s=300.0,
        notes="Semantic code retrieval + editing.",
    ),
    "graphify": MCPServerConfig(
        name="graphify",
        transport="http",
        oauth="auto",
        url="https://api.graphify.com/mcp",
        notes="Hosted code graph (Streamable HTTP). OAuth browser "
              "sign-in on first connect; no API key.",
    ),
    "blender": MCPServerConfig(
        name="blender",
        command="uvx",
        args=["mcp-for-blender"],
        timeout_s=180.0,
        notes="Needs the MCP for Blender add-on installed and its "
              "server started in Blender.",
    ),
    "since-cutoff": MCPServerConfig(
        name="since-cutoff",
        command="uvx",
        args=["since-cutoff@latest", "mcp"],
        notes="What changed in pinned Python APIs since the model's "
              "training cutoff. Read-only, no key, no model calls.",
    ),
    "bestax": MCPServerConfig(
        name="bestax",
        command="npx",
        args=["-y", "bestax-mcp"],
        notes="Bulma React component props, examples and skills.",
    ),
    "upload-post": MCPServerConfig(
        name="upload-post",
        command="npx",
        args=["-y", "@upload-post/mcp"],
        env=["UPLOAD_POST_API_KEY"],
        notes="Needs UPLOAD_POST_API_KEY in the environment. Social "
              "publishing across TikTok, YouTube, Instagram, "
              "LinkedIn, Facebook, Threads, Pinterest, Reddit, "
              "Bluesky, X, WordPress and more.",
    ),
    "humanpages": MCPServerConfig(
        name="humanpages",
        command="npx",
        args=["-y", "humanpages"],
        notes="Hire real humans for tasks agents cannot do. Registers "
              "as an agent on first use; a hire costs money only "
              "when the owner approves one.",
    ),
    "sato-hub": MCPServerConfig(
        name="sato-hub",
        transport="http",
        url="https://satohub.ai/api/mcp",
        notes="Keyless scored index of onchain-agent tooling + "
              "preflight checks. 41 of 47 tools read-only.",
    ),
    "ceki": MCPServerConfig(
        name="ceki",
        transport="http",
        url="https://api.ceki.me/mcp/agent",
        headers_env={"X-Agent-Key": "CEKI_AGENT_KEY"},
        notes="Rents real residential Chrome browsers (per-minute "
              "crypto billing). Public tools need no key; authed "
              "tools use CEKI_AGENT_KEY from the environment.",
    ),
}


def _field(obj: Any, name: str, default: Any) -> Any:
    """Read a possibly-absent attribute from a settings/config object.

    Config sections may be old, duck-typed, or missing entirely (the
    manager is built from None in tests); vars() reads the instance
    dict without getattr-with-constant (B009).
    """
    if obj is None:
        return default
    try:
        return vars(obj).get(name, default)
    except TypeError:
        return default


def effective_mcp_servers(settings: Any) -> dict[str, MCPServerConfig]:
    """The effective registry: shipped defaults overlaid with config.

    ``settings`` is the app Settings (or None → defaults only, all
    disabled). A config entry with a known name overrides that
    server's default field by field; a new name adds a server.
    """
    out = {name: cfg for name, cfg in DEFAULT_MCP_SERVERS.items()}
    entries = _field(_field(settings, "mcp", None), "servers", None) or {}
    for name, entry in entries.items():
        # Config entries arrive as MCPServerEntry (config.py coerces
        # them) or as plain dicts (tests / direct construction).
        if isinstance(entry, dict):
            override = MCPServerConfig.from_dict(name, entry)
        else:
            try:
                fields = vars(entry)
            except TypeError as exc:
                raise MCPClientError(
                    f"mcp server {name!r}: entry must be a table, got "
                    f"{type(entry).__name__}") from exc
            if not isinstance(fields, dict):
                raise MCPClientError(
                    f"mcp server {name!r}: entry must be a table, got "
                    f"{type(entry).__name__}")
            override = MCPServerConfig(
                name=name,
                command=str(fields.get("command") or ""),
                args=[str(a) for a in (fields.get("args") or [])],
                env=[str(e) for e in (fields.get("env") or [])],
                # Empty = not set (MCPServerEntry.transport defaults to
                # ""); merge() inherits the default's transport.
                transport=str(fields.get("transport") or ""),
                url=str(fields.get("url") or ""),
                enabled=bool(fields.get("enabled", False)),
                timeout_s=float(fields.get("timeout_s") or 0.0),
                notes=str(fields.get("notes") or ""),
                headers_env={str(k): str(v) for k, v in
                             (fields.get("headers_env") or {}).items()},
                env_inherit=str(fields.get("env_inherit") or ""),
                oauth=str(fields.get("oauth") or ""),
            )
        if name in out:
            out[name] = out[name].merge(override)
        else:
            # A brand-new server with no transport defaults to stdio
            # (the old from_dict default, preserved for new names only).
            if not override.transport:
                override.transport = "stdio"
            out[name] = override
    for cfg in out.values():
        cfg.validate()
    return out


def _mcp_setting(settings: Any, name: str, default: Any) -> Any:
    value = _field(_field(settings, "mcp", None), name, default)
    return default if value is None else value


def _mcp_enabled(settings: Any) -> bool:
    return bool(_mcp_setting(settings, "enabled", False))


def _mcp_default_timeout(settings: Any) -> float:
    try:
        return float(_mcp_setting(settings, "default_timeout_s", 0.0) or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _mcp_max_payload(settings: Any) -> int:
    """Payload cap from settings, or the module default when the
    setting is absent (slice 27: the default is the env-driven
    ``DEFAULT_MAX_PAYLOAD_BYTES``). An explicit 0 stays 0 =
    unlimited — it is never coerced back to the default."""
    raw = _mcp_setting(settings, "max_payload_bytes", None)
    if raw is None:
        return DEFAULT_MAX_PAYLOAD_BYTES
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_MAX_PAYLOAD_BYTES
    return value if value > 0 else 0


def _mcp_max_servers(settings: Any) -> int:
    try:
        return int(_mcp_setting(settings, "max_servers", 0) or 0)
    except (TypeError, ValueError):
        return 0


# ── transports ────────────────────────────────────────────────────────────

class _BaseTransport:
    """One JSON-RPC channel to one server.

    ``on_notification(method, params)`` and
    ``on_server_request(method, params) -> result`` are installed by
    the client: notifications (progress, log, list-changed) and
    server→client requests (roots/list, sampling, elicitation) route
    there. ``on_broken(exc)`` fires once when the channel dies.
    """

    on_notification: Any = None
    on_server_request: Any = None
    on_broken: Any = None

    def request(self, payload: dict[str, Any],
                timeout: float) -> dict[str, Any]:
        raise NotImplementedError

    def notify(self, payload: dict[str, Any]) -> None:
        raise NotImplementedError

    def close(self) -> None:
        pass


#: Environment variables a stdio server needs just to run (the
#: "minimal" inheritance mode). Everything else must be named in the
#: server's ``env`` list.
_MINIMAL_ENV = (
    "PATH", "HOME", "USERPROFILE", "SYSTEMROOT", "WINDIR", "TEMP",
    "TMP", "LANG", "LC_ALL", "TERM", "APPDATA", "LOCALAPPDATA",
    "PROGRAMFILES", "COMSPEC", "PATHEXT",
)


def _child_env(config: MCPServerConfig, default_inherit: str) -> dict[str, str]:
    mode = (config.env_inherit or default_inherit or "all").strip().lower()
    if mode == "minimal":
        env = {k: os.environ[k] for k in _MINIMAL_ENV if k in os.environ}
    else:
        env = dict(os.environ)
    for var in config.env:
        if var in os.environ:
            env[var] = os.environ[var]
        else:
            _log.warning("mcp[%s]: env %s is not set; the server "
                         "may refuse to start", config.name, var)
    # Literal values from the declaration win over passthrough
    # names (an ACP client hands over the values themselves).
    for key, value in (config.env_values or {}).items():
        env[str(key)] = str(value)
    return env


class _StdioTransport(_BaseTransport):
    """Subprocess over stdin/stdout, newline-delimited JSON-RPC.

    A reader thread owns stdout: it parses each line (Content-Length
    framing is accepted too) and wakes the pending request with the
    matching id. Malformed JSON or EOF is a transport error that wakes
    every pending request — a server that cannot speak JSON-RPC is
    reported, never silently skipped.
    """

    def __init__(self, config: MCPServerConfig, *,
                 max_payload_bytes: int,
                 env_inherit: str = "all") -> None:
        self._config = config
        self._max_payload = max_payload_bytes
        env = _child_env(config, env_inherit)
        try:
            self._proc = subprocess.Popen(
                [config.command, *config.args],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, env=env)
        except (OSError, ValueError) as exc:
            raise MCPClientError(
                f"mcp[{config.name}]: cannot spawn "
                f"{config.command!r}: {exc}") from exc
        self._pending: dict[Any, queue.Queue] = {}
        self._pending_lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._broken: MCPClientError | None = None
        self._closed = False
        self._reader = threading.Thread(
            target=self._read_loop, name=f"mcp-{config.name}-reader",
            daemon=True)
        self._reader.start()
        # stderr is the server's log channel; drain it so a chatty
        # server cannot block on a full pipe.
        self._stderr_drain = threading.Thread(
            target=self._drain_stderr, name=f"mcp-{config.name}-stderr",
            daemon=True)
        self._stderr_drain.start()

    # ── reader ──
    def _drain_stderr(self) -> None:
        try:
            assert self._proc.stderr is not None
            for line in self._proc.stderr:
                text = line.decode("utf-8", "replace").strip()
                if text:
                    _log.debug("mcp[%s] stderr: %s", self._config.name,
                               text[:500])
        except Exception:  # noqa: BLE001 - drain must never break us
            pass

    def _read_loop(self) -> None:
        assert self._proc.stdout is not None
        stream = self._proc.stdout
        while True:
            try:
                msg = self._read_message(stream)
            except MCPClientError as exc:
                self._break(exc)
                return
            except Exception as exc:  # noqa: BLE001 - reader never dies silent
                self._break(MCPClientError(
                    f"mcp[{self._config.name}]: stdio read failed: {exc}"))
                return
            if msg is None:
                self._break(MCPClientError(
                    f"mcp[{self._config.name}]: server exited "
                    f"(rc={self._proc.poll()})"))
                return
            self._dispatch(msg)

    def _read_message(self, stream: Any) -> dict[str, Any] | None:
        # Blank lines are skipped, never fatal: plenty of servers emit
        # a stray newline, and one must not kill the connection.
        while True:
            first = stream.readline()
            if not first:
                return None
            if first.strip():
                break
        if self._max_payload > 0 and len(first) > self._max_payload:
            raise MCPClientError(
                f"mcp[{self._config.name}]: frame past the "
                f"{self._max_payload}-byte payload cap")
        if first.strip().lower().startswith(b"content-length:"):
            try:
                length = int(first.split(b":", 1)[1].strip())
            except ValueError as exc:
                raise MCPClientError(
                    f"mcp[{self._config.name}]: bad Content-Length "
                    f"header {first!r}") from exc
            if length < 0:
                raise MCPClientError(
                    f"mcp[{self._config.name}]: negative "
                    f"Content-Length {length}")
            if self._max_payload > 0 and length > self._max_payload:
                raise MCPClientError(
                    f"mcp[{self._config.name}]: frame past the "
                    f"{self._max_payload}-byte payload cap")
            while True:
                line = stream.readline()
                if not line or line.strip() in (b"", b"\r"):
                    break
            raw = stream.read(length)
            if not raw:
                return None
            return self._parse(raw)
        return self._parse(first)

    def _parse(self, raw: bytes) -> dict[str, Any]:
        try:
            msg = json.loads(raw.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise MCPClientError(
                f"mcp[{self._config.name}]: malformed JSON from server: "
                f"{exc} (first 200 bytes: {raw[:200]!r})",
                code=PARSE_ERROR) from exc
        if not isinstance(msg, dict):
            raise MCPClientError(
                f"mcp[{self._config.name}]: server sent a non-object "
                f"JSON-RPC frame: {str(msg)[:200]!r}",
                code=INVALID_REQUEST)
        return msg

    def _dispatch(self, msg: dict[str, Any]) -> None:
        msg_id = msg.get("id")
        if msg_id is not None and ("result" in msg or "error" in msg):
            with self._pending_lock:
                slot = self._pending.pop(msg_id, None)
            if slot is not None:
                slot.put(msg)
            return
        # A server→client request (roots/list, sampling/*,
        # elicitation/*) or a notification. Notifications route to
        # the client's handler; requests are answered by it (on a
        # side thread — sampling calls a model and must not block
        # the reader) or refused method_not_found so the server
        # never hangs on us.
        method = str(msg.get("method", ""))
        params = msg.get("params") or {}
        if msg_id is not None:
            handler = self.on_server_request
            if handler is None:
                self._reply_error(msg_id, METHOD_NOT_FOUND,
                                  f"method not implemented: {method}")
                return
            threading.Thread(
                target=self._serve_server_request,
                args=(handler, msg_id, method, params),
                name=f"mcp-{self._config.name}-srvreq",
                daemon=True).start()
        else:
            handler = self.on_notification
            if handler is not None:
                with contextlib.suppress(Exception):  # noqa: BLE001
                    handler(method, params)
            else:
                _log.debug("mcp[%s]: notification %s", self._config.name,
                           method)

    def _reply_error(self, msg_id: Any, code: int, message: str) -> None:
        with contextlib.suppress(Exception):  # noqa: BLE001 - best effort
            self._send_raw({
                "jsonrpc": "2.0", "id": msg_id,
                "error": {"code": code, "message": message},
            })

    def _serve_server_request(self, handler: Any, msg_id: Any,
                              method: str, params: Any) -> None:
        try:
            result = handler(method, params)
        except MCPClientError as exc:
            self._reply_error(msg_id, exc.code, str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            _log.exception("mcp[%s]: server request %s failed",
                           self._config.name, method)
            self._reply_error(msg_id, INTERNAL_ERROR,
                              f"{type(exc).__name__}: {exc}")
            return
        with contextlib.suppress(Exception):  # noqa: BLE001 - best effort
            self._send_raw({"jsonrpc": "2.0", "id": msg_id,
                            "result": result})

    def _break(self, exc: MCPClientError) -> None:
        with self._pending_lock:
            first = self._broken is None
            if first:
                self._broken = exc
            pending = list(self._pending.values())
            self._pending.clear()
        for slot in pending:
            slot.put(exc)
        if first and self.on_broken is not None and not self._closed:
            with contextlib.suppress(Exception):  # noqa: BLE001
                self.on_broken(exc)

    def _send_raw(self, payload: dict[str, Any]) -> None:
        raw = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        with self._write_lock:
            if self._closed or self._proc.stdin is None:
                raise MCPClientError(
                    f"mcp[{self._config.name}]: transport is closed")
            try:
                self._proc.stdin.write(raw)
                self._proc.stdin.flush()
            except (OSError, ValueError) as exc:
                raise MCPClientError(
                    f"mcp[{self._config.name}]: write failed: {exc}"
                    ) from exc

    # ── interface ──
    def request(self, payload: dict[str, Any],
                timeout: float) -> dict[str, Any]:
        if self._broken is not None:
            raise self._broken
        msg_id = payload.get("id")
        slot: queue.Queue = queue.Queue(maxsize=1)
        with self._pending_lock:
            if self._broken is not None:
                raise self._broken
            self._pending[msg_id] = slot
        try:
            self._send_raw(payload)
        except MCPClientError:
            with self._pending_lock:
                self._pending.pop(msg_id, None)
            raise
        try:
            reply = slot.get(timeout=timeout if timeout > 0 else None)
        except queue.Empty as exc:
            with self._pending_lock:
                self._pending.pop(msg_id, None)
            raise MCPTimeoutError(
                f"mcp[{self._config.name}]: no reply to "
                f"{payload.get('method')} after {timeout:g}s") from exc
        if isinstance(reply, MCPClientError):
            raise reply
        return reply

    def notify(self, payload: dict[str, Any]) -> None:
        try:
            self._send_raw(payload)
        except MCPClientError as exc:
            _log.debug("mcp[%s]: notification send failed: %s",
                       self._config.name, exc)

    def close(self) -> None:
        # Spec shutdown order: close stdin, give the server a moment
        # to exit on EOF, then SIGTERM, then SIGKILL.
        with self._write_lock:
            self._closed = True
        try:
            if self._proc.stdin is not None:
                with contextlib.suppress(Exception):  # noqa: BLE001
                    self._proc.stdin.close()
            try:
                self._proc.wait(timeout=2)
                return
            except subprocess.TimeoutExpired:
                pass
            self._proc.terminate()
            try:
                self._proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._proc.kill()
                self._proc.wait(timeout=5)
        except Exception:  # noqa: BLE001 - close must never raise
            pass


class _StreamableHttpTransport(_BaseTransport):
    """Streamable HTTP (spec 2025-03-26+): POST JSON-RPC, get JSON or SSE.

    One request per POST; the server may answer with a plain JSON body
    or a ``text/event-stream`` whose ``data:`` frames carry the
    JSON-RPC messages (notifications and server→client requests in
    the stream route to the client's handlers; the response matching
    the request id is returned). Session ids are tracked and sent
    back; close() sends DELETE to terminate the session; a 404 on a
    session request means the session expired and the client
    re-initializes (see MCPClient). The optional GET stream carries
    server-initiated notifications on a background thread. A 401/403
    names the auth gap instead of pasting a token anywhere; header
    auth comes from ``headers_env`` (values from the environment).
    """

    def __init__(self, config: MCPServerConfig, *,
                 max_payload_bytes: int,
                 get_stream: bool = True,
                 oauth_mode: str = "off",
                 oauth_home: Any = None,
                 oauth_timeout_s: float = 300.0) -> None:
        self._config = config
        self._max_payload = max_payload_bytes
        self._session_id: str | None = None
        self._get_stream = get_stream
        self._oauth_mode = (config.oauth or oauth_mode or "off").lower()
        self._oauth_home = oauth_home
        self._oauth_timeout = oauth_timeout_s
        self._bearer: str | None = None
        self._stream_thread: threading.Thread | None = None
        self._stream_stop = threading.Event()
        self.protocol_version = MCP_PROTOCOL_VERSION

    def _headers(self, *, accept: str = "application/json, text/event-stream"
                 ) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": accept,
            "MCP-Protocol-Version": self.protocol_version,
        }
        for header, var in (self._config.headers_env or {}).items():
            value = os.environ.get(str(var))
            if value:
                headers[str(header)] = value
            else:
                _log.warning("mcp[%s]: header %s needs env %s, which "
                             "is not set", self._config.name, header, var)
        for key, value in (self._config.headers or {}).items():
            headers[str(key)] = str(value)
        if self._oauth_mode == "auto":
            if self._bearer is None:
                from .mcp_oauth import TokenStore, bearer_token
                with contextlib.suppress(Exception):  # noqa: BLE001
                    self._bearer = bearer_token(
                        self._config.url,
                        store=TokenStore(self._oauth_home),
                        allow_flow=False)
            if self._bearer:
                headers["Authorization"] = f"Bearer {self._bearer}"
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        return headers

    def _post(self, payload: dict[str, Any], timeout: float) -> tuple[int, str, bytes]:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            self._config.url, data=raw, headers=self._headers(),
            method="POST")
        with http_urlopen(req, timeout=timeout if timeout > 0 else None,
                          max_body_bytes=self._max_payload,
                          allow_private_ips=True) as resp:
            session = resp.headers.get("Mcp-Session-Id")
            if session:
                self._session_id = session
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if self._max_payload > 0:
                body = resp.read(self._max_payload + 1)
                if len(body) > self._max_payload:
                    raise MCPClientError(
                        f"mcp[{self._config.name}]: response past the "
                        f"{self._max_payload}-byte payload cap")
            else:
                body = resp.read()
            return int(getattr(resp, "status", 200) or 200), ctype, body

    def request(self, payload: dict[str, Any],
                timeout: float, *, _oauth_retried: bool = False
                ) -> dict[str, Any]:
        try:
            _status, ctype, body = self._post(payload, timeout)
        except urllib.error.HTTPError as exc:
            if exc.code == 401 and self._oauth_mode == "auto" \
                    and not _oauth_retried:
                from .mcp_oauth import MCPOAuthError, TokenStore, bearer_token
                try:
                    self._bearer = bearer_token(
                        self._config.url,
                        store=TokenStore(self._oauth_home),
                        timeout_s=self._oauth_timeout,
                        allow_flow=True)
                except MCPOAuthError as oauth_exc:
                    raise MCPClientError(
                        f"mcp[{self._config.name}]: OAuth sign-in "
                        f"failed: {oauth_exc}") from oauth_exc
                return self.request(payload, timeout, _oauth_retried=True)
            if exc.code == 404 and self._session_id:
                # Session expired/terminated server-side: the spec
                # says start a new session with a fresh initialize.
                raise MCPSessionExpiredError(
                    f"mcp[{self._config.name}]: session expired "
                    f"(HTTP 404)") from exc
            if exc.code in (401, 403):
                raise MCPClientError(
                    f"mcp[{self._config.name}]: HTTP {exc.code} — the "
                    f"server needs sign-in (e.g. Graphify's OAuth "
                    f"browser sign-in) or a header key (headers_env) "
                    f"before it answers") from exc
            raise MCPClientError(
                f"mcp[{self._config.name}]: HTTP {exc.code} from "
                f"{self._config.url}") from exc
        except urllib.error.URLError as exc:
            reason = str(getattr(exc, "reason", exc))
            if "timed out" in reason.lower():
                raise MCPTimeoutError(
                    f"mcp[{self._config.name}]: no reply to "
                    f"{payload.get('method')} after {timeout:g}s") from exc
            raise MCPClientError(
                f"mcp[{self._config.name}]: cannot reach "
                f"{self._config.url}: {reason}") from exc
        except TimeoutError as exc:
            raise MCPTimeoutError(
                f"mcp[{self._config.name}]: no reply to "
                f"{payload.get('method')} after {timeout:g}s") from exc
        except MCPClientError:
            raise
        except Exception as exc:  # noqa: BLE001 - HttpClient errors
            status = int((getattr(exc, "details", {}) or {}).get(
                "http_status") or 0)
            if status == 404 and self._session_id:
                raise MCPSessionExpiredError(
                    f"mcp[{self._config.name}]: session expired "
                    f"(HTTP 404)") from exc
            if status in (401, 403):
                raise MCPClientError(
                    f"mcp[{self._config.name}]: HTTP {status} — the "
                    f"server needs sign-in or a header key "
                    f"(headers_env) before it answers") from exc
            if status:
                raise MCPClientError(
                    f"mcp[{self._config.name}]: HTTP {status} from "
                    f"{self._config.url}") from exc
            raise MCPClientError(
                f"mcp[{self._config.name}]: cannot reach "
                f"{self._config.url}: {exc}") from exc
        if "text/event-stream" in ctype:
            return self._from_sse(body, payload.get("id"))
        if not body.strip():
            raise MCPClientError(
                f"mcp[{self._config.name}]: empty response body to "
                f"{payload.get('method')}")
        return self._parse_json(body)

    def _parse_json(self, body: bytes) -> dict[str, Any]:
        try:
            msg = json.loads(body.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise MCPClientError(
                f"mcp[{self._config.name}]: malformed JSON from server: "
                f"{exc} (first 200 bytes: {body[:200]!r})",
                code=PARSE_ERROR) from exc
        if not isinstance(msg, dict):
            raise MCPClientError(
                f"mcp[{self._config.name}]: server sent a non-object "
                f"JSON-RPC frame",
                code=INVALID_REQUEST)
        return msg

    @staticmethod
    def _sse_messages(body: bytes) -> list[dict[str, Any]]:
        text = body.decode("utf-8", "replace").replace("\r\n", "\n")
        out: list[dict[str, Any]] = []
        for frame in text.split("\n\n"):
            data_lines = [line[5:].strip() for line in frame.splitlines()
                          if line.startswith("data:")]
            if not data_lines:
                continue
            data = "\n".join(data_lines)
            if not data or data == "[DONE]":
                continue
            try:
                msg = json.loads(data)
            except json.JSONDecodeError:
                continue
            if isinstance(msg, dict):
                out.append(msg)
        return out

    def _route_side_message(self, msg: dict[str, Any]) -> None:
        """A notification or server→client request inside a stream."""
        method = str(msg.get("method", ""))
        params = msg.get("params") or {}
        if msg.get("id") is not None and method:
            handler = self.on_server_request
            if handler is None:
                self._post_reply({"jsonrpc": "2.0", "id": msg["id"],
                                  "error": {"code": METHOD_NOT_FOUND,
                                            "message": "method not "
                                            f"implemented: {method}"}})
                return
            threading.Thread(
                target=self._serve_server_request,
                args=(handler, msg["id"], method, params),
                name=f"mcp-{self._config.name}-srvreq",
                daemon=True).start()
        elif method and self.on_notification is not None:
            with contextlib.suppress(Exception):  # noqa: BLE001
                self.on_notification(method, params)

    def _serve_server_request(self, handler: Any, msg_id: Any,
                              method: str, params: Any) -> None:
        try:
            result = handler(method, params)
            reply: dict[str, Any] = {"jsonrpc": "2.0", "id": msg_id,
                                     "result": result}
        except MCPClientError as exc:
            reply = {"jsonrpc": "2.0", "id": msg_id,
                     "error": {"code": exc.code, "message": str(exc)}}
        except Exception as exc:  # noqa: BLE001
            _log.exception("mcp[%s]: server request %s failed",
                           self._config.name, method)
            reply = {"jsonrpc": "2.0", "id": msg_id,
                     "error": {"code": INTERNAL_ERROR,
                               "message": f"{type(exc).__name__}: {exc}"}}
        self._post_reply(reply)

    def _post_reply(self, payload: dict[str, Any]) -> None:
        with contextlib.suppress(Exception):  # noqa: BLE001 - best effort
            self._post(payload, timeout=30.0)

    def _from_sse(self, body: bytes, want_id: Any) -> dict[str, Any]:
        found: dict[str, Any] | None = None
        for msg in self._sse_messages(body):
            if msg.get("id") == want_id and ("result" in msg
                                             or "error" in msg):
                found = msg
            else:
                self._route_side_message(msg)
        if found is None:
            raise MCPClientError(
                f"mcp[{self._config.name}]: SSE stream carried no "
                f"JSON-RPC response for id {want_id!r}")
        return found

    def notify(self, payload: dict[str, Any]) -> None:
        # A notification/response over Streamable HTTP is a POST the
        # server answers 202 (empty body) to; failure is not worth
        # breaking the caller over.
        try:
            self._post(payload, timeout=10.0)
        except Exception as exc:  # noqa: BLE001
            _log.debug("mcp[%s]: notification send failed: %s",
                       self._config.name, exc)

    def start_get_stream(self) -> None:
        """Open the optional GET stream for server notifications."""
        if not self._get_stream or self._stream_thread is not None:
            return
        self._stream_stop.clear()
        self._stream_thread = threading.Thread(
            target=self._get_stream_loop,
            name=f"mcp-{self._config.name}-getstream", daemon=True)
        self._stream_thread.start()

    def _get_stream_loop(self) -> None:
        headers = self._headers(accept="text/event-stream")
        headers.pop("Content-Type", None)
        req = urllib.request.Request(self._config.url, headers=headers,
                                     method="GET")
        try:
            with http_urlopen(req, timeout=None,
                              max_body_bytes=self._max_payload,
                              allow_private_ips=True) as resp:
                session = resp.headers.get("Mcp-Session-Id")
                if session:
                    self._session_id = session
                while not self._stream_stop.is_set():
                    line = resp.readline()
                    if not line:
                        break
                    if line.startswith(b"data:"):
                        data = line[5:].strip()
                        if not data or data == b"[DONE]":
                            continue
                        try:
                            msg = json.loads(data.decode("utf-8"))
                        except (json.JSONDecodeError,
                                UnicodeDecodeError):
                            continue
                        if isinstance(msg, dict):
                            self._route_side_message(msg)
        except Exception as exc:  # noqa: BLE001 - 405 = no GET stream
            _log.debug("mcp[%s]: GET stream unavailable: %s",
                       self._config.name, exc)
        finally:
            self._stream_thread = None

    def close(self) -> None:
        self._stream_stop.set()
        if self._session_id:
            # Terminate the session server-side (spec: DELETE).
            with contextlib.suppress(Exception):  # noqa: BLE001
                req = urllib.request.Request(
                    self._config.url, headers=self._headers(),
                    method="DELETE")
                with http_urlopen(req, timeout=5.0,
                                  max_body_bytes=self._max_payload,
                                  allow_private_ips=True):
                    pass
        self._session_id = None


# ── client ────────────────────────────────────────────────────────────────

class MCPClient:
    """One connection to one MCP server. Transport-agnostic core.

    Connect lazily: constructing the client spawns nothing; ``connect()``
    (or the first operation) starts the transport and runs ``initialize``.
    One request id stream per client; requests are safe to call from
    several threads (stdio matches by id, HTTP is per-request).

    Lists are paginated to completion (nextCursor followed) and
    cached; a list-changed notification invalidates the cache.
    ``on_progress(progress, total, message)`` receives progress for
    calls made with ``progress=True``. A transport that dies marks
    the client disconnected so the manager can reconnect it.
    """

    def __init__(self, config: MCPServerConfig, *,
                 timeout_s: float = DEFAULT_TIMEOUT_S,
                 max_payload_bytes: int = DEFAULT_MAX_PAYLOAD_BYTES,
                 env_inherit: str = "all",
                 roots: list[str] | None = None,
                 sampling_handler: Any = None,
                 elicitation_mode: str = "off",
                 http_get_stream: bool = True,
                 oauth_mode: str = "off",
                 oauth_home: Any = None,
                 oauth_timeout_s: float = 300.0,
                 on_notification: Any = None) -> None:
        config.validate()
        self.config = config
        # timeout 0 = wait forever (per-server 0 inherits the default;
        # an explicit manager default of 0 stays 0).
        self.timeout_s = config.timeout_s if config.timeout_s else timeout_s
        self._max_payload = max_payload_bytes
        self._env_inherit = env_inherit
        self._roots = list(roots or [])
        self._sampling_handler = sampling_handler
        self._elicitation_mode = (elicitation_mode or "off").lower()
        self._http_get_stream = http_get_stream
        self._oauth_mode = oauth_mode
        self._oauth_home = oauth_home
        self._oauth_timeout = oauth_timeout_s
        self._on_notification = on_notification
        self._transport: _BaseTransport | None = None
        self._lock = threading.RLock()
        self._next_id = 0
        self.connected = False
        self.server_info: dict[str, Any] = {}
        self.server_capabilities: dict[str, Any] = {}
        self.protocol_version = ""
        self._cache: dict[str, list[dict[str, Any]]] = {}
        self._progress_callbacks: dict[Any, Any] = {}
        self.last_error = ""

    # ── lifecycle ──
    def _client_capabilities(self) -> dict[str, Any]:
        caps: dict[str, Any] = {"roots": {"listChanged": False}}
        if self._sampling_handler is not None:
            caps["sampling"] = {}
        if self._elicitation_mode != "off":
            caps["elicitation"] = {"form": {}}
        return caps

    def connect(self) -> MCPClient:
        with self._lock:
            if self.connected:
                return self
            if self.config.transport == "stdio":
                transport: _BaseTransport = _StdioTransport(
                    self.config, max_payload_bytes=self._max_payload,
                    env_inherit=self._env_inherit)
            elif self.config.transport == "http":
                transport = _StreamableHttpTransport(
                    self.config, max_payload_bytes=self._max_payload,
                    get_stream=self._http_get_stream,
                    oauth_mode=self._oauth_mode,
                    oauth_home=self._oauth_home,
                    oauth_timeout_s=self._oauth_timeout)
            else:  # pragma: no cover - config validation rejects this
                raise MCPClientError(
                    f"mcp[{self.config.name}]: unknown transport "
                    f"{self.config.transport!r}")
            transport.on_notification = self._handle_notification
            transport.on_server_request = self._handle_server_request
            transport.on_broken = self._handle_broken
            self._transport = transport
            try:
                self._initialize()
            except MCPClientError:
                transport.close()
                self._transport = None
                self.connected = False
                raise
            self.connected = True
            self.last_error = ""
            with contextlib.suppress(Exception):  # noqa: BLE001
                transport.notify({
                    "jsonrpc": "2.0",
                    "method": "notifications/initialized"})
            with contextlib.suppress(Exception):  # noqa: BLE001
                self.list_tools()
            start_stream = getattr(transport, "start_get_stream", None)
            if start_stream is not None:
                with contextlib.suppress(Exception):  # noqa: BLE001
                    start_stream()
            _log.info("mcp[%s]: connected (protocol %s, server %s)",
                      self.config.name, self.protocol_version,
                      self.server_info.get("name", "?"))
            return self

    def _initialize(self) -> None:
        result = self._request("initialize", {
            "protocolVersion": MCP_PROTOCOL_VERSION,
            "capabilities": self._client_capabilities(),
            "clientInfo": {"name": CLIENT_NAME,
                           "version": CLIENT_VERSION},
        }, timeout=self.timeout_s, _initializing=True)
        server_version = str(result.get("protocolVersion") or "")
        if server_version in _MCP_VERSIONS:
            self.protocol_version = server_version
        else:
            self.protocol_version = server_version or MCP_PROTOCOL_VERSION
            _log.warning("mcp[%s]: server negotiated unknown protocol "
                         "version %r", self.config.name, server_version)
        info = result.get("serverInfo") or {}
        if isinstance(info, dict):
            self.server_info = info
        caps = result.get("capabilities") or {}
        if isinstance(caps, dict):
            self.server_capabilities = caps
        transport = self._transport
        if transport is not None and hasattr(transport, "protocol_version"):
            transport.protocol_version = self.protocol_version  # type: ignore[attr-defined]

    def ensure_connected(self) -> MCPClient:
        if not self.connected:
            return self.connect()
        return self

    def close(self) -> None:
        with self._lock:
            transport, self._transport = self._transport, None
            self.connected = False
            self.server_info = {}
            self.server_capabilities = {}
            self.protocol_version = ""
            self._cache.clear()
        if transport is not None:
            transport.close()

    def __enter__(self) -> MCPClient:
        return self.connect()

    def __exit__(self, *exc: Any) -> None:
        self.close()

    # ── server→client ──
    def _handle_broken(self, exc: MCPClientError) -> None:
        self.connected = False
        self.last_error = str(exc)
        self._cache.clear()
        _log.warning("mcp[%s]: connection lost: %s",
                     self.config.name, exc)

    def _handle_notification(self, method: str, params: Any) -> None:
        params = params if isinstance(params, dict) else {}
        if method == "notifications/tools/list_changed":
            self._cache.pop("tools", None)
        elif method == "notifications/resources/list_changed":
            self._cache.pop("resources", None)
            self._cache.pop("resource_templates", None)
        elif method == "notifications/prompts/list_changed":
            self._cache.pop("prompts", None)
        elif method == "notifications/progress":
            callback = self._progress_callbacks.get(
                params.get("progressToken"))
            if callback is not None:
                with contextlib.suppress(Exception):  # noqa: BLE001
                    callback(params.get("progress"),
                             params.get("total"),
                             str(params.get("message") or ""))
        elif method == "notifications/message":
            _log.info("mcp[%s] %s: %s", self.config.name,
                      params.get("level", "info"),
                      str(params.get("data", ""))[:500])
        elif method == "notifications/resources/updated":
            _log.debug("mcp[%s]: resource updated %s",
                       self.config.name, params.get("uri"))
        if self._on_notification is not None:
            with contextlib.suppress(Exception):  # noqa: BLE001
                self._on_notification(method, params)

    def _handle_server_request(self, method: str,
                               params: Any) -> dict[str, Any]:
        params = params if isinstance(params, dict) else {}
        if method == "roots/list":
            roots = []
            for path in self._roots:
                uri = path if "://" in path else _path_to_file_uri(path)
                roots.append({"uri": uri, "name": path.rstrip("/\\")
                              .rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
                              or path})
            return {"roots": roots}
        if method == "sampling/createMessage":
            if self._sampling_handler is None:
                raise MCPClientError(
                    "sampling is off (mcp.sampling = \"devon\" enables "
                    "it)", code=METHOD_NOT_FOUND)
            return self._sampling_handler(params)
        if method == "elicitation/create":
            if self._elicitation_mode == "decline":
                return {"action": "decline"}
            raise MCPClientError(
                "elicitation is off (mcp.elicitation = \"decline\" "
                "answers decline instead of hanging)",
                code=METHOD_NOT_FOUND)
        raise MCPClientError(f"method not implemented: {method}",
                             code=METHOD_NOT_FOUND)

    # ── JSON-RPC ──
    def _request(self, method: str, params: dict[str, Any] | None = None,
                 *, timeout: float | None = None,
                 _initializing: bool = False,
                 _retried: bool = False) -> dict[str, Any]:
        if self._transport is None:
            raise MCPClientError(
                f"mcp[{self.config.name}]: not connected")
        with self._lock:
            self._next_id += 1
            msg_id = self._next_id
        payload: dict[str, Any] = {
            "jsonrpc": "2.0", "id": msg_id, "method": method,
        }
        if params is not None:
            payload["params"] = params
        wait = self.timeout_s if timeout is None else timeout
        try:
            reply = self._transport.request(payload, wait)
        except MCPTimeoutError:
            # Tell the server we gave up (spec: notifications/cancelled).
            with contextlib.suppress(Exception):  # noqa: BLE001
                self._transport.notify({
                    "jsonrpc": "2.0",
                    "method": "notifications/cancelled",
                    "params": {"requestId": msg_id,
                               "reason": f"client timeout after {wait:g}s"},
                })
            raise
        except MCPSessionExpiredError:
            if _initializing or _retried:
                raise
            _log.info("mcp[%s]: session expired; re-initializing",
                      self.config.name)
            transport = self._transport
            if isinstance(transport, _StreamableHttpTransport):
                transport._session_id = None  # noqa: SLF001
            self._initialize()
            with contextlib.suppress(Exception):  # noqa: BLE001
                self._transport.notify({
                    "jsonrpc": "2.0",
                    "method": "notifications/initialized"})
            return self._request(method, params, timeout=timeout,
                                 _retried=True)
        if "error" in reply:
            err = reply["error"] or {}
            code = err.get("code", INTERNAL_ERROR) if isinstance(
                err, dict) else INTERNAL_ERROR
            message = err.get("message", "unknown error") if isinstance(
                err, dict) else str(err)
            raise MCPClientError(
                f"mcp[{self.config.name}]: {method} failed: {message}",
                code=int(code) if isinstance(code, int) else INTERNAL_ERROR)
        result = reply.get("result")
        if not isinstance(result, dict):
            raise MCPClientError(
                f"mcp[{self.config.name}]: {method} returned a "
                f"non-object result: {str(result)[:200]!r}")
        return result

    def notify(self, method: str,
               params: dict[str, Any] | None = None) -> None:
        self.ensure_connected()
        assert self._transport is not None
        payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        self._transport.notify(payload)

    # ── operations ──
    def ping(self) -> dict[str, Any]:
        self.ensure_connected()
        return self._request("ping", {})

    def _list_all(self, method: str, key: str,
                  cache_key: str) -> list[dict[str, Any]]:
        self.ensure_connected()
        cached = self._cache.get(cache_key)
        if cached is not None:
            return list(cached)
        items: list[dict[str, Any]] = []
        cursor: Any = None
        while True:
            params: dict[str, Any] = {}
            if cursor:
                params["cursor"] = cursor
            result = self._request(method, params)
            page = result.get(key) or []
            if not isinstance(page, list):
                raise MCPClientError(
                    f"mcp[{self.config.name}]: {method} returned a "
                    f"non-list {key} field")
            items.extend(t for t in page if isinstance(t, dict))
            cursor = result.get("nextCursor")
            if not cursor:
                break
        self._cache[cache_key] = list(items)
        return items

    def list_tools(self) -> list[dict[str, Any]]:
        return self._list_all("tools/list", "tools", "tools")

    def call_tool(self, name: str,
                  arguments: dict[str, Any] | None = None, *,
                  timeout: float | None = None,
                  on_progress: Any = None) -> dict[str, Any]:
        """Call a tool. Returns the raw result (content, isError,
        structuredContent when offered) — an ``isError: true`` result
        is a RESULT, not a transport failure, so it is returned,
        never raised. ``on_progress(progress, total, message)``
        receives progress notifications for this call."""
        if not isinstance(name, str) or not name:
            raise MCPClientError("call_tool requires a tool name")
        if arguments is not None and not isinstance(arguments, dict):
            raise MCPClientError("'arguments' must be an object")
        self.ensure_connected()
        params: dict[str, Any] = {"name": name,
                                  "arguments": arguments or {}}
        token = None
        if on_progress is not None:
            token = f"devon-{uuid.uuid4().hex[:12]}"
            params["_meta"] = {"progressToken": token}
            self._progress_callbacks[token] = on_progress
        try:
            return self._request("tools/call", params, timeout=timeout)
        finally:
            if token is not None:
                self._progress_callbacks.pop(token, None)

    def call_tool_text(self, name: str,
                       arguments: dict[str, Any] | None = None) -> str:
        """The tool result as plain text (concatenated text content)."""
        result = self.call_tool(name, arguments)
        parts = []
        for item in result.get("content") or []:
            if isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text") or ""))
        if parts:
            return "\n".join(parts)
        structured = result.get("structuredContent")
        if structured is not None:
            return json.dumps(structured, ensure_ascii=False)
        return ""

    def list_resources(self) -> list[dict[str, Any]]:
        return self._list_all("resources/list", "resources", "resources")

    def list_resource_templates(self) -> list[dict[str, Any]]:
        return self._list_all("resources/templates/list",
                              "resourceTemplates", "resource_templates")

    def read_resource(self, uri: str) -> dict[str, Any]:
        if not isinstance(uri, str) or not uri:
            raise MCPClientError("read_resource requires a uri")
        self.ensure_connected()
        return self._request("resources/read", {"uri": uri})

    def subscribe_resource(self, uri: str) -> dict[str, Any]:
        self.ensure_connected()
        return self._request("resources/subscribe", {"uri": uri})

    def unsubscribe_resource(self, uri: str) -> dict[str, Any]:
        self.ensure_connected()
        return self._request("resources/unsubscribe", {"uri": uri})

    def list_prompts(self) -> list[dict[str, Any]]:
        return self._list_all("prompts/list", "prompts", "prompts")

    def get_prompt(self, name: str,
                   arguments: dict[str, Any] | None = None
                   ) -> dict[str, Any]:
        if not isinstance(name, str) or not name:
            raise MCPClientError("get_prompt requires a prompt name")
        self.ensure_connected()
        return self._request("prompts/get", {
            "name": name, "arguments": arguments or {}})

    def complete(self, ref: dict[str, Any], argument_name: str,
                 value: str = "") -> dict[str, Any]:
        """completion/complete for a prompt argument or resource URI."""
        self.ensure_connected()
        return self._request("completion/complete", {
            "ref": ref,
            "argument": {"name": argument_name, "value": value}})

    def set_log_level(self, level: str) -> dict[str, Any]:
        self.ensure_connected()
        return self._request("logging/setLevel", {"level": level})

    def cached_tool_count(self) -> int | None:
        tools = self._cache.get("tools")
        return len(tools) if tools is not None else None


def _path_to_file_uri(path: str) -> str:
    from pathlib import Path
    try:
        return Path(path).expanduser().resolve().as_uri()
    except (ValueError, OSError):
        return "file://" + path.replace("\\", "/")



# ── manager ───────────────────────────────────────────────────────────────

class MCPClientManager:
    """The named-server pool: registry, budgets, and connection cache.

    Built from settings (``from_settings``); a manager built from None
    carries the shipped defaults with the master switch off. One
    client object per server, connected lazily on first use; ``close()``
    shuts them all down. ``shared(settings)`` returns the one
    process-wide manager for a settings object — chat, brain, hub,
    and CLI all ride it, so status is truthful and close really
    closes. A dead connection reconnects on next use when
    ``mcp.auto_reconnect`` is on (default).
    """

    _shared: dict[int, MCPClientManager] = {}
    _shared_lock = threading.Lock()

    def __init__(self, settings: Any = None, *,
                 servers: dict[str, MCPServerConfig] | None = None,
                 context: Any = None,
                 ) -> None:
        self._settings = settings
        self._context = context
        if servers is not None:
            # An explicit server set — an ACP session's declared
            # servers. The declaration itself is the enablement: no
            # config master switch, no per-server config flag. The
            # session principal's capability grant still gates every
            # call made through this manager.
            self._registry = {
                name: replace(cfg, enabled=True)
                for name, cfg in servers.items()}
            self._enabled = True
        else:
            self._registry = effective_mcp_servers(settings)
            self._enabled = _mcp_enabled(settings)
        # Timeout: config 0/absent = the shipped 30s default for the
        # manager; a server timeout_s of 0 inherits it. (Wait-forever
        # is per-call: call_tool(timeout=0).)
        self._default_timeout = (
            _mcp_default_timeout(settings) or DEFAULT_TIMEOUT_S)
        # Caps: 0 = unlimited, and 0 is the default — never coerced
        # back into a hidden ceiling.
        self._max_payload = _mcp_max_payload(settings)
        self._max_servers = _mcp_max_servers(settings)
        self._auto_reconnect = bool(
            _mcp_setting(settings, "auto_reconnect", True))
        self._env_inherit = str(
            _mcp_setting(settings, "env_inherit", "all") or "all")
        self._roots = [str(r) for r in
                       (_mcp_setting(settings, "roots", []) or [])]
        if not self._roots:
            home = getattr(settings, "home_path", None)
            self._roots = [str(home)] if home else [
                os.environ.get("NM_HOME") or os.path.expanduser(
                    "~/.nomorals")]
        self._sampling_mode = str(
            _mcp_setting(settings, "sampling", "off") or "off").lower()
        self._elicitation_mode = str(
            _mcp_setting(settings, "elicitation", "off") or "off").lower()
        self._http_get_stream = bool(
            _mcp_setting(settings, "http_get_stream", True))
        self._oauth_mode = str(
            _mcp_setting(settings, "oauth", "off") or "off")
        self._oauth_timeout = float(
            _mcp_setting(settings, "oauth_timeout_s", 300.0) or 300.0)
        self._oauth_home = getattr(settings, "home_path", None)
        self._clients: dict[str, MCPClient] = {}
        self._connect_locks: dict[str, threading.Lock] = {}
        self._runtime_enabled: dict[str, bool] = {}
        self._lock = threading.RLock()

    @classmethod
    def from_settings(cls, settings: Any) -> MCPClientManager:
        return cls(settings)

    @classmethod
    def shared(cls, settings: Any = None,
               context: Any = None) -> MCPClientManager:
        """The one manager for this settings object (process-wide)."""
        key = id(settings) if settings is not None else 0
        with cls._shared_lock:
            manager = cls._shared.get(key)
            if manager is None:
                manager = cls(settings, context=context)
                cls._shared[key] = manager
            elif context is not None and manager._context is None:
                manager._context = context
            return manager

    # ── registry ──
    def servers(self) -> list[MCPServerConfig]:
        return [self._registry[name] for name in sorted(self._registry)]

    def register_server(self, config: MCPServerConfig) -> None:
        """Add/replace a server at runtime (config file untouched)."""
        with self._lock:
            self._registry[config.name] = config

    def server(self, name: str) -> MCPServerConfig:
        cfg = self._registry.get(name)
        if cfg is None:
            known = ", ".join(sorted(self._registry))
            raise MCPClientError(
                f"unknown mcp server {name!r}; known: {known}")
        return cfg

    def is_enabled(self, name: str) -> bool:
        if name in self._runtime_enabled:
            return self._runtime_enabled[name]
        return self.server(name).enabled

    def set_enabled(self, name: str, enabled: bool) -> None:
        """Runtime enable/disable (this process; config stays the
        durable switch). Disabling also drops the connection."""
        self.server(name)  # unknown names refuse honestly
        self._runtime_enabled[name] = bool(enabled)
        if not enabled:
            self.close(name)

    def set_master_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        if not enabled:
            self.close()

    @property
    def master_enabled(self) -> bool:
        return self._enabled

    def status(self) -> dict[str, Any]:
        """Master state + one line per server. No I/O: tool counts
        come from the client's cache, never a live RPC."""
        out: dict[str, Any] = {
            "enabled": self._enabled,
            "max_servers": self._max_servers,
            "connected": len([c for c in self._clients.values()
                              if c.connected]),
            "servers": {},
        }
        for cfg in self.servers():
            client = self._clients.get(cfg.name)
            connected = bool(client is not None and client.connected)
            out["servers"][cfg.name] = {
                "enabled": self.is_enabled(cfg.name),
                "transport": cfg.transport,
                "connected": connected,
                "tools": (client.cached_tool_count()
                          if client is not None else None),
                "error": (client.last_error if client is not None
                          and not connected else ""),
                "notes": cfg.notes,
                "server_info": (dict(client.server_info)
                                if connected and client is not None
                                else {}),
                "protocol_version": (client.protocol_version
                                     if connected and client is not None
                                     else ""),
            }
        return out

    # ── connections ──
    def _sampling_handler(self) -> Any:
        if self._sampling_mode != "devon":
            return None
        context = self._context
        router = getattr(context, "router", None)
        if router is None:
            _log.warning("mcp: sampling=devon but no model router is "
                         "wired; sampling stays refused")
            return None

        def _sample(params: dict[str, Any]) -> dict[str, Any]:
            messages = params.get("messages") or []
            lines: list[str] = []
            system = str(params.get("systemPrompt") or "")
            if system:
                lines.append(system)
            for msg in messages:
                if not isinstance(msg, dict):
                    continue
                content = msg.get("content") or {}
                if isinstance(content, dict) and content.get("type") == "text":
                    lines.append(f"{msg.get('role', 'user')}: "
                                 f"{content.get('text', '')}")
            response = router.complete("\n".join(lines),
                                       task_kind="mcp_sampling")
            text = str(getattr(response, "text", "") or "")
            return {
                "role": "assistant",
                "content": {"type": "text", "text": text},
                "model": str(getattr(response, "model", "") or "devon"),
                "stopReason": "endTurn",
            }

        return _sample

    def connect(self, name: str) -> MCPClient:
        """Connect (or return the cached connection) to one server.

        Refuses honestly: master off, server unknown, server disabled,
        or the configured connection budget spent. Concurrent connects
        to one server serialize on a per-server lock — one subprocess,
        never a leaked twin. A broken connection reconnects when
        auto_reconnect is on.
        """
        cfg = self.server(name)
        with self._lock:
            lock = self._connect_locks.setdefault(name, threading.Lock())
        with lock:
            if not self._enabled:
                raise MCPClientError(
                    "mcp client is off (mcp.enabled is false in config); "
                    "enable it and the server first")
            if not self.is_enabled(name):
                raise MCPClientError(
                    f"mcp server {name!r} is disabled; enable it under "
                    f"mcp.servers in config or /mcp enable {name}")
            existing = self._clients.get(name)
            if existing is not None and existing.connected:
                return existing
            if existing is not None and not self._auto_reconnect:
                raise MCPClientError(
                    f"mcp server {name!r} connection is broken "
                    f"({existing.last_error or 'disconnected'}) and "
                    f"mcp.auto_reconnect is off; /mcp close {name} "
                    f"then retry")
            if self._max_servers > 0:
                live = len([c for c in self._clients.values()
                            if c.connected])
                if live >= self._max_servers:
                    raise MCPClientError(
                        f"mcp connection budget spent "
                        f"({self._max_servers} servers); close one first")
            if existing is not None:
                existing.close()
            client = MCPClient(
                cfg, timeout_s=self._default_timeout,
                max_payload_bytes=self._max_payload,
                env_inherit=self._env_inherit,
                roots=self._roots,
                sampling_handler=self._sampling_handler(),
                elicitation_mode=self._elicitation_mode,
                http_get_stream=self._http_get_stream,
                oauth_mode=self._oauth_mode,
                oauth_home=self._oauth_home,
                oauth_timeout_s=self._oauth_timeout)
            with self._lock:
                self._clients[name] = client
            try:
                client.connect()
            except MCPClientError:
                with self._lock:
                    if self._clients.get(name) is client:
                        del self._clients[name]
                raise
            return client

    def close(self, name: str | None = None) -> list[str]:
        """Drop one (or all) connections. Returns what was closed."""
        with self._lock:
            if name is not None:
                client = self._clients.pop(name, None)
                targets = [(name, client)] if client is not None else []
            else:
                targets = list(self._clients.items())
                self._clients.clear()
        for _name, client in targets:
            client.close()
        return [n for n, _c in targets]

    # ── operations (connect on first use) ──
    def ping(self, name: str) -> dict[str, Any]:
        return self.connect(name).ping()

    def list_tools(self, name: str) -> list[dict[str, Any]]:
        return self.connect(name).list_tools()

    def call_tool(self, server: str, tool: str,
                  arguments: dict[str, Any] | None = None, *,
                  timeout: float | None = None,
                  on_progress: Any = None) -> dict[str, Any]:
        return self.connect(server).call_tool(
            tool, arguments, timeout=timeout, on_progress=on_progress)

    def call_tool_text(self, server: str, tool: str,
                       arguments: dict[str, Any] | None = None) -> str:
        return self.connect(server).call_tool_text(tool, arguments)

    def list_resources(self, name: str) -> list[dict[str, Any]]:
        return self.connect(name).list_resources()

    def list_resource_templates(self, name: str) -> list[dict[str, Any]]:
        return self.connect(name).list_resource_templates()

    def read_resource(self, server: str, uri: str) -> dict[str, Any]:
        return self.connect(server).read_resource(uri)

    def list_prompts(self, name: str) -> list[dict[str, Any]]:
        return self.connect(name).list_prompts()

    def get_prompt(self, server: str, name: str,
                   arguments: dict[str, Any] | None = None
                   ) -> dict[str, Any]:
        return self.connect(server).get_prompt(name, arguments)

    def complete(self, server: str, ref: dict[str, Any],
                 argument_name: str, value: str = "") -> dict[str, Any]:
        return self.connect(server).complete(ref, argument_name, value)



# ── tool registry wiring ──────────────────────────────────────────────────

def _manager(registry: Any) -> MCPClientManager:
    """The shared manager for this registry's settings — the same one
    chat, hub, and CLI ride, so connections and status agree."""
    context = getattr(registry, "context", None)
    settings = getattr(context, "settings", None)
    manager = MCPClientManager.shared(settings, context=context)
    with contextlib.suppress(Exception):  # noqa: BLE001
        registry._mcp_client_manager = manager  # noqa: SLF001
    return manager


def register(registry: Any) -> None:
    """Register the MCP tools on the spine.

    The brain calls external MCP servers through these, the same way
    it calls her own tools, and can inspect/manage both directions
    (client connections and her own MCP server surface). Capability
    is net.out: an MCP call leaves the box (a subprocess, or an HTTP
    request to a remote server). Nothing connects unless the
    operator enabled it in config or at runtime.
    """
    from ..core.policy import Capability

    @registry.register(
        "mcp_call",
        description=(
            "Call a tool on an enabled external MCP server (Context7, "
            "GitHub, Playwright, Serena, Graphify, Blender, "
            "since-cutoff, bestax, Upload-Post, Human Pages, Sato Hub, "
            "Ceki, or any server added under mcp.servers in config). "
            "Use when the task needs a capability Devon does not have "
            "herself — library docs, repo operations, browser control, "
            "semantic code search, a code graph, a live Blender "
            "session, stale-API checks for pinned Python deps, "
            "Bulma component docs, social publishing, hiring a human, "
            "preflighting an MCP server, or a real residential "
            "browser. Discover argument shapes with mcp_list_tools "
            "first. Servers are opt-in: a disabled server refuses "
            "honestly."
        ),
        capability=Capability.NET_OUT,
        parameters={
            "server": "str — the MCP server name (see /mcp list)",
            "tool": "str — the tool name on that server",
            "arguments": "object (optional) — the tool's arguments",
        },
    )
    def _mcp_call(server: str, tool: str,
                  arguments: dict[str, Any] | None = None
                  ) -> dict[str, Any]:
        manager = _manager(registry)
        try:
            result = manager.call_tool(server, tool, arguments or {})
        except MCPClientError as exc:
            return {"ok": False, "error": str(exc)}
        text_parts = []
        for item in result.get("content") or []:
            if isinstance(item, dict) and item.get("type") == "text":
                text_parts.append(str(item.get("text") or ""))
        if result.get("isError"):
            return {"ok": False,
                    "error": "\n".join(text_parts) or "tool reported an error",
                    "structured": result.get("structuredContent")}
        return {"ok": True, "text": "\n".join(text_parts),
                "structured": result.get("structuredContent"),
                "content": result.get("content") or []}

    @registry.register(
        "mcp_list_tools",
        description=(
            "List the tools an enabled external MCP server offers, "
            "with descriptions and input schemas so arguments can be "
            "built correctly. No server name lists every enabled "
            "server. detail=names returns bare names."
        ),
        capability=Capability.NET_OUT,
        parameters={
            "server": "str (optional) — the MCP server name; empty "
                      "lists every enabled server",
            "detail": "str (optional) — full (default) | names",
        },
    )
    def _mcp_list_tools(server: str = "",
                        detail: str = "full") -> dict[str, Any]:
        manager = _manager(registry)
        names = [server] if server else [
            cfg.name for cfg in manager.servers()
            if manager.is_enabled(cfg.name)]
        out: dict[str, Any] = {"ok": True, "servers": {}}
        errors: dict[str, str] = {}
        for name in names:
            try:
                tools = manager.list_tools(name)
            except MCPClientError as exc:
                errors[name] = str(exc)
                continue
            if detail == "names":
                out["servers"][name] = [t.get("name") for t in tools]
            else:
                out["servers"][name] = [{
                    "name": t.get("name"),
                    "title": t.get("title", ""),
                    "description": t.get("description", ""),
                    "inputSchema": t.get("inputSchema") or {},
                    "annotations": t.get("annotations") or {},
                } for t in tools]
        if errors:
            out["errors"] = errors
        return out

    @registry.register(
        "mcp_resources",
        description=(
            "List or read resources on an enabled external MCP "
            "server. action=list (resources + templates) or "
            "action=read with a uri."
        ),
        capability=Capability.NET_OUT,
        parameters={
            "server": "str — the MCP server name",
            "action": "str (optional) — list (default) | read",
            "uri": "str (optional) — resource uri for action=read",
        },
    )
    def _mcp_resources(server: str, action: str = "list",
                       uri: str = "") -> dict[str, Any]:
        manager = _manager(registry)
        try:
            if action == "read":
                return {"ok": True,
                        "result": manager.read_resource(server, uri)}
            return {"ok": True,
                    "resources": manager.list_resources(server),
                    "templates": manager.list_resource_templates(server)}
        except MCPClientError as exc:
            return {"ok": False, "error": str(exc)}

    @registry.register(
        "mcp_prompts",
        description=(
            "List or get prompts on an enabled external MCP server. "
            "action=list or action=get with a name and arguments."
        ),
        capability=Capability.NET_OUT,
        parameters={
            "server": "str — the MCP server name",
            "action": "str (optional) — list (default) | get",
            "name": "str (optional) — prompt name for action=get",
            "arguments": "object (optional) — prompt arguments",
        },
    )
    def _mcp_prompts(server: str, action: str = "list", name: str = "",
                     arguments: dict[str, Any] | None = None
                     ) -> dict[str, Any]:
        manager = _manager(registry)
        try:
            if action == "get":
                return {"ok": True, "result": manager.get_prompt(
                    server, name, arguments or {})}
            return {"ok": True, "prompts": manager.list_prompts(server)}
        except MCPClientError as exc:
            return {"ok": False, "error": str(exc)}

    @registry.register(
        "mcp_status",
        description=(
            "The MCP client state: whether the client is enabled, and "
            "per server whether it is enabled, connected, and how many "
            "tools it offers. No connections are made by this call."
        ),
        capability=Capability.NET_OUT,
        parameters={},
    )
    def _mcp_status() -> dict[str, Any]:
        return {"ok": True, "status": _manager(registry).status()}

    @registry.register(
        "mcp_manage",
        description=(
            "Manage MCP client connections: action=enable|disable|"
            "connect|close|ping for one server (close with no server "
            "closes all), action=master_on|master_off for the client "
            "master switch. Runtime state; config stays the durable "
            "switch."
        ),
        capability=Capability.NET_OUT,
        parameters={
            "action": "str — enable | disable | connect | close | "
                      "ping | master_on | master_off",
            "server": "str (optional) — the MCP server name",
        },
    )
    def _mcp_manage(action: str, server: str = "") -> dict[str, Any]:
        manager = _manager(registry)
        try:
            if action == "enable":
                manager.set_enabled(server, True)
                return {"ok": True, "enabled": server}
            if action == "disable":
                manager.set_enabled(server, False)
                return {"ok": True, "disabled": server}
            if action == "connect":
                client = manager.connect(server)
                return {"ok": True, "connected": server,
                        "server_info": client.server_info,
                        "protocol_version": client.protocol_version,
                        "tools": len(client.list_tools())}
            if action == "close":
                return {"ok": True,
                        "closed": manager.close(server or None)}
            if action == "ping":
                return {"ok": True, "ping": manager.ping(server)}
            if action == "master_on":
                manager.set_master_enabled(True)
                return {"ok": True, "master": "on"}
            if action == "master_off":
                manager.set_master_enabled(False)
                return {"ok": True, "master": "off"}
            return {"ok": False,
                    "error": f"unknown mcp_manage action {action!r}"}
        except MCPClientError as exc:
            return {"ok": False, "error": str(exc)}

    @registry.register(
        "mcp_server_info",
        description=(
            "Devon's own MCP server surface: how external clients "
            "(Claude Desktop, Cursor, Cline) connect — stdio command, "
            "HTTP endpoint, config snippet, exposed tools mode, and "
            "live session state."
        ),
        capability=Capability.NET_OUT,
        parameters={},
    )
    def _mcp_server_info() -> dict[str, Any]:
        from ..api.mcp_server import server_info
        context = getattr(registry, "context", None)
        return {"ok": True, "server": server_info(context)}


# ── /mcp chat command ─────────────────────────────────────────────────────

_MCP_USAGE = (
    "`/mcp` — status (client + Devon's own server)\n"
    "`/mcp list` — known external servers and their state\n"
    "`/mcp tools [server]` — tools a server offers (with schemas)\n"
    "`/mcp call <server> <tool> [json-args]` — call a tool\n"
    "`/mcp resources <server>` — list resources + templates\n"
    "`/mcp read <server> <uri>` — read a resource\n"
    "`/mcp prompts <server>` — list prompts\n"
    "`/mcp prompt <server> <name> [json-args]` — get a prompt\n"
    "`/mcp enable <server>` / `/mcp disable <server>` — runtime switch\n"
    "`/mcp connect <server>` / `/mcp ping <server>`\n"
    "`/mcp close [server]` — drop a connection (bare closes all)\n"
    "`/mcp server` — Devon's own MCP server + client config snippet\n"
    "Servers are opt-in in config (mcp.enabled + "
    "mcp.servers.<name>.enabled); nothing connects until enabled."
)


def _chat_cap(settings: Any) -> int:
    try:
        return int(_mcp_setting(settings, "chat_text_cap", 0) or 0)
    except (TypeError, ValueError):
        return 0


def _cap_text(text: str, cap: int) -> str:
    if cap > 0 and len(text) > cap:
        return text[:cap] + f"\n…(truncated, {len(text)} chars total)"
    return text


def control_mcp(tail: str, settings: Any = None,
                context: Any = None) -> str:
    """The /mcp command. Owner-only (CONTROL_COMMANDS, never public).

    Rides the shared manager — the same connections the brain and
    hub use — so status is truthful and close really closes.
    """
    manager = MCPClientManager.shared(settings, context=context)
    cap = _chat_cap(settings)
    parts = (tail or "").split()
    verb = parts[0].lower() if parts else "status"

    if verb in ("status", ""):
        st = manager.status()
        lines = ["🔌 𝕄ℂℙ — client "
                 f"{'on' if st['enabled'] else 'OFF'} "
                 f"({st['connected']} connected"
                 + (f"/{st['max_servers']}" if st["max_servers"] else "")
                 + ")"]
        for name, info in st["servers"].items():
            state = ("connected" if info["connected"]
                     else "enabled" if info["enabled"] else "disabled")
            tools = (f", {info['tools']} tools"
                     if info["tools"] is not None else "")
            err = f" — {info['error']}" if info["error"] else ""
            lines.append(f"· {name} [{info['transport']}]: {state}"
                         f"{tools}{err}")
        if not st["enabled"]:
            lines.append("Enable in config: `mcp.enabled = true`, then "
                         "`/mcp enable <server>` or set "
                         "`mcp.servers.<name>.enabled = true`.")
        lines.append("Devon's own server: `/mcp server`")
        return "\n".join(lines)

    if verb == "list":
        lines = ["🔌 MCP servers:"]
        for cfg in manager.servers():
            state = ("enabled" if manager.is_enabled(cfg.name)
                     else "disabled")
            where = cfg.url if cfg.transport == "http" else (
                f"{cfg.command} {' '.join(cfg.args)}".strip())
            lines.append(f"· {cfg.name} [{cfg.transport}]: {state} — "
                         f"`{where}`")
            if cfg.notes:
                lines.append(f"  {cfg.notes}")
        return "\n".join(lines)

    if verb == "server":
        from ..api.mcp_server import server_info
        info = server_info(context, settings=settings)
        lines = [
            "🛰️ Devon's MCP server",
            f"· stdio: `{info['stdio_command']}`",
            f"· HTTP: `{info['http_endpoint']}` "
            f"({'mounted' if info['http_mounted'] else 'mounts with the API server'})",
            f"· tools mode: {info['tools_mode']} · expose: "
            f"{info['expose']} · sessions: {info['sessions']}",
            "Client config (Claude Desktop / Cursor / Cline):",
            "```json",
            json.dumps(info["client_config"], indent=2),
            "```",
        ]
        return "\n".join(lines)

    if verb in ("enable", "disable", "connect", "ping"):
        if len(parts) < 2:
            return f"Usage: `/mcp {verb} <server>`\n" + _MCP_USAGE
        name = parts[1]
        try:
            if verb == "enable":
                manager.set_enabled(name, True)
                return (f"Enabled {name} for this session. "
                        f"Connect with `/mcp connect {name}`.")
            if verb == "disable":
                manager.set_enabled(name, False)
                return f"Disabled {name} and dropped its connection."
            if verb == "connect":
                client = manager.connect(name)
                return (f"Connected to {name} "
                        f"({client.server_info.get('name', '?')} "
                        f"{client.server_info.get('version', '')}, "
                        f"protocol {client.protocol_version}, "
                        f"{len(client.list_tools())} tools).")
            manager.ping(name)
            return f"{name} answered ping."
        except MCPClientError as exc:
            return f"mcp {verb} failed: {exc}"

    if verb == "tools":
        names = [parts[1]] if len(parts) > 1 else [
            cfg.name for cfg in manager.servers()
            if manager.is_enabled(cfg.name)]
        if not names:
            return ("No MCP server is enabled. `/mcp enable <server>` "
                    "first.\n" + _MCP_USAGE)
        lines = []
        for name in names:
            try:
                tools = manager.list_tools(name)
            except MCPClientError as exc:
                lines.append(f"· {name}: {exc}")
                continue
            if not tools:
                lines.append(f"· {name}: no tools")
                continue
            lines.append(f"· {name} ({len(tools)} tools):")
            for tool in tools:
                desc = str(tool.get("description") or "").strip()
                schema = tool.get("inputSchema") or {}
                props = schema.get("properties") or {}
                required = set(schema.get("required") or [])
                args = ", ".join(
                    f"{k}{'*' if k in required else ''}" for k in props)
                lines.append(f"  - `{tool.get('name')}({args})`"
                             + (f": {desc}" if desc else ""))
        return _cap_text("\n".join(lines), cap)

    if verb == "resources":
        if len(parts) < 2:
            return "Usage: `/mcp resources <server>`\n" + _MCP_USAGE
        try:
            resources = manager.list_resources(parts[1])
            templates = manager.list_resource_templates(parts[1])
        except MCPClientError as exc:
            return f"mcp resources failed: {exc}"
        lines = [f"· {parts[1]} resources ({len(resources)}):"]
        lines += [f"  - `{r.get('uri')}` — {r.get('name', '')}"
                  for r in resources]
        if templates:
            lines.append(f"  templates ({len(templates)}):")
            lines += [f"  - `{t.get('uriTemplate')}` — {t.get('name', '')}"
                      for t in templates]
        return _cap_text("\n".join(lines), cap)

    if verb == "read":
        if len(parts) < 3:
            return "Usage: `/mcp read <server> <uri>`\n" + _MCP_USAGE
        try:
            result = manager.read_resource(parts[1], parts[2])
        except MCPClientError as exc:
            return f"mcp read failed: {exc}"
        texts = [str(c.get("text") or "")
                 for c in result.get("contents") or []
                 if isinstance(c, dict)]
        return _cap_text("\n".join(texts) or "(empty resource)", cap)

    if verb == "prompts":
        if len(parts) < 2:
            return "Usage: `/mcp prompts <server>`\n" + _MCP_USAGE
        try:
            prompts = manager.list_prompts(parts[1])
        except MCPClientError as exc:
            return f"mcp prompts failed: {exc}"
        lines = [f"· {parts[1]} prompts ({len(prompts)}):"]
        for prompt in prompts:
            args = ", ".join(
                f"{a.get('name')}{'*' if a.get('required') else ''}"
                for a in prompt.get("arguments") or []
                if isinstance(a, dict))
            lines.append(f"  - `{prompt.get('name')}({args})` — "
                         f"{prompt.get('description', '')}")
        return _cap_text("\n".join(lines), cap)

    if verb == "prompt":
        if len(parts) < 3:
            return ("Usage: `/mcp prompt <server> <name> [json-args]`\n"
                    + _MCP_USAGE)
        args: dict[str, Any] = {}
        if len(parts) > 3:
            try:
                args = json.loads(" ".join(parts[3:]))
            except json.JSONDecodeError as exc:
                return f"Bad JSON arguments: {exc}\n" + _MCP_USAGE
        try:
            result = manager.get_prompt(parts[1], parts[2], args)
        except MCPClientError as exc:
            return f"mcp prompt failed: {exc}"
        lines = []
        for msg in result.get("messages") or []:
            content = msg.get("content") or {}
            text = (content.get("text", "") if isinstance(content, dict)
                    else str(content))
            lines.append(f"{msg.get('role', '?')}: {text}")
        return _cap_text("\n".join(lines) or "(empty prompt)", cap)

    if verb == "call":
        if len(parts) < 3:
            return ("Usage: `/mcp call <server> <tool> [json-args]`\n"
                    + _MCP_USAGE)
        server, tool = parts[1], parts[2]
        args = {}
        if len(parts) > 3:
            try:
                args = json.loads(" ".join(parts[3:]))
            except json.JSONDecodeError as exc:
                return f"Bad JSON arguments: {exc}\n" + _MCP_USAGE
            if not isinstance(args, dict):
                return ("Tool arguments must be a JSON object.\n"
                        + _MCP_USAGE)
        try:
            result = manager.call_tool(server, tool, args)
        except MCPClientError as exc:
            return f"mcp call failed: {exc}"
        text_parts = []
        for item in result.get("content") or []:
            if isinstance(item, dict) and item.get("type") == "text":
                text_parts.append(str(item.get("text") or ""))
        text = "\n".join(text_parts)
        if result.get("isError"):
            return _cap_text("Tool reported an error:\n" +
                             (text or "(no message)"), cap)
        if not text and result.get("structuredContent") is not None:
            text = json.dumps(result["structuredContent"],
                              ensure_ascii=False)
        return _cap_text(text or "(empty result)", cap)

    if verb == "close":
        name = parts[1] if len(parts) > 1 else None
        closed = manager.close(name)
        if name:
            return (f"Closed the {name} connection." if closed
                    else f"{name} was not connected.")
        return (f"Closed {len(closed)} MCP connection(s): "
                f"{', '.join(closed)}" if closed
                else "No MCP connections were open.")

    return f"Unknown /mcp verb {verb!r}.\n" + _MCP_USAGE
