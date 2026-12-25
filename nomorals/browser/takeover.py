"""Human-in-the-loop browser takeover: ONE session, owner takes the mouse.

When Devon hits a wall she cannot clear herself, the takeover manager
opens a live view of the EXACT browser session she is driving — not a
copy. The owner opens the link (Telegram webview, or "open in Chrome"),
sees Devon's real browser, taps/types into it, and those inputs go
straight into her session: same cookies, same login, same challenge.

Safety, by construction:
- the link carries a one-time, expiring token; the stream never serves
  without a valid token;
- a new takeover for a session supersedes (closes) any prior grant;
- the grant dies on hand-back, expiry, or supersede — a leaked link
  stops working;
- the audit log records every grant / hand-back / resume with only a
  token-hash prefix, never the token;
- while a takeover is active the agent's own actions are paused
  (``HandoffSession`` HANDED state) — Devon never fights the owner
  for the mouse.

Deployment-agnostic: bind address, port, public base URL, TTLs and
timeouts all come from :class:`TakeoverConfig` (env ``NM_TAKEOVER_*``
or settings) — nothing here knows about EC2, Windows, hostnames, or
IPs. When no public base URL is configured and the bind is loopback,
the grant is flagged ``needs_public_base``: the link works on the host
network only until the operator configures a tunnel / port-forward.

Transport (Node, since the 2026-12-01 forced-Python fix): the live
view is served by ``nomorals/browser/takeover-node/server.js`` — a
Node process that streams frames from the browser over CDP screencast
(a real video stream, no polling, no per-second screenshots) and
forwards the owner's inputs through the same CDP session. Python owns
everything else: grants, tokens, expiry, supersede, hand-back, audit
log, the ``HandoffSession`` HANDED pause. Node validates every
request against a loopback control endpoint owned by this manager and
never mints or stores grants. If Node is missing, the takeover fails
loudly instead of issuing a dead link.
"""
from __future__ import annotations

import atexit
import contextlib
import hashlib
import json
import os
import queue
import secrets
import shutil
import socket
import subprocess
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Protocol
from urllib.parse import urlparse

from ..core.logging_setup import get_logger
from .handoff import HandoffSession

_log = get_logger(__name__)

__all__ = [
    "Resolution",
    "TakeoverConfig",
    "TakeoverGrant",
    "TakeoverManager",
    "TakeoverTabAdapter",
    "public_base_warning",
]


class TakeoverTabAdapter(Protocol):
    """Duck-typed live tab. Anything with these members works."""

    @property
    def url(self) -> str: ...
    @property
    def title(self) -> str: ...
    def html(self) -> str: ...
    def reload(self) -> None: ...
    def screenshot_png(self) -> bytes: ...
    def click_norm(self, x: float, y: float) -> None: ...
    def type_text(self, text: str) -> None: ...
    def press_key(self, key: str) -> None: ...
    def scroll_norm(self, dx: float, dy: float) -> None: ...


@dataclass
class TakeoverConfig:
    """All takeover knobs. No hostnames, IPs, or ports are hardcoded."""

    enabled: bool = True
    #: Public URL prefix for takeover links, e.g. a tunnel URL or
    #: ``http://host:PORT``. Empty = fall back to the bind address
    #: (works on the host network only).
    base_url: str = ""
    bind_host: str = "127.0.0.1"
    port: int = 0  # 0 = ephemeral; the OS picks a free port
    link_ttl_s: int = 900
    wait_timeout_s: int = 900
    poll_s: float = 2.0
    #: Node binary for the frame server (the transport). "node" is
    #: resolved on PATH; override when Node lives elsewhere.
    node_bin: str = "node"
    #: What to do when no public base URL is configured and the bind
    #: is loopback (H-28, both options, new user rule): ``"fail"``
    #: (default, safe) refuses to issue a loopback link at all —
    #: grant creation raises loudly naming NM_TAKEOVER_BASE_URL;
    #: ``"warn"`` is the legacy behaviour — issue the host-only link
    #: with ``needs_public_base`` set and the warning text.
    no_public_base: str = "fail"

    @classmethod
    def from_env(cls) -> "TakeoverConfig":
        """Read ``NM_TAKEOVER_*`` env vars. Missing = defaults."""
        def _int(name: str, default: int) -> int:
            try:
                return int(os.environ.get(name, "") or default)
            except ValueError:
                return default

        def _float(name: str, default: float) -> float:
            try:
                return float(os.environ.get(name, "") or default)
            except ValueError:
                return default

        return cls(
            enabled=os.environ.get("NM_TAKEOVER_ENABLED", "1") != "0",
            base_url=os.environ.get("NM_TAKEOVER_BASE_URL", "").strip(),
            bind_host=os.environ.get("NM_TAKEOVER_BIND_HOST",
                                     "127.0.0.1").strip() or "127.0.0.1",
            port=_int("NM_TAKEOVER_PORT", 0),
            link_ttl_s=_int("NM_TAKEOVER_LINK_TTL_S", 900),
            wait_timeout_s=_int("NM_TAKEOVER_WAIT_TIMEOUT_S", 900),
            poll_s=_float("NM_TAKEOVER_POLL_S", 2.0),
            node_bin=os.environ.get("NM_TAKEOVER_NODE_BIN", "node").strip()
            or "node",
            no_public_base=os.environ.get(
                "NM_TAKEOVER_NO_PUBLIC_BASE", "fail").strip().lower()
            or "fail",
        )

    @classmethod
    def from_settings(cls, settings: Any) -> "TakeoverConfig":
        """Read a ``settings.takeover`` section when present."""
        section = getattr(settings, "takeover", None)
        if section is None:
            return cls.from_env()
        return cls(
            enabled=bool(getattr(section, "enabled", True)),
            base_url=str(getattr(section, "base_url", "") or "").strip(),
            bind_host=str(getattr(section, "bind_host", "127.0.0.1")
                          or "127.0.0.1"),
            port=int(getattr(section, "port", 0) or 0),
            link_ttl_s=int(getattr(section, "link_ttl_s", 900) or 900),
            wait_timeout_s=int(getattr(section, "wait_timeout_s", 900)
                               or 900),
            poll_s=float(getattr(section, "poll_s", 2.0) or 2.0),
            node_bin=str(getattr(section, "node_bin", "node") or "node"),
            no_public_base=str(getattr(section, "no_public_base", "fail")
                               or "fail").strip().lower(),
        )


@dataclass
class TakeoverGrant:
    """One takeover grant: one token, one session, one expiry."""

    token: str
    token_hash: str
    url: str
    session_id: str
    owner_chat: str
    created_at: float
    expires_at: float
    resume_state: dict[str, Any] = field(default_factory=dict)
    task_label: str = ""
    signal_kind: str = ""
    done: bool = False
    done_note: str = ""
    closed: bool = False
    #: True when a newer grant for the same session replaced this
    #: one (request_takeover supersede). Distinct from owner Done
    #: and from expiry: a superseded grant's watcher must not act
    #: on the session — the successor grant owns it now. Set under
    #: the manager lock in the same instant the successor is
    #: installed, so there is no window where neither grant is
    #: current (the proxy-switch relaunch race, wave 74).
    superseded: bool = False
    #: True when no public base URL is configured and the bind is
    #: loopback — the link is host-network-only until the operator
    #: configures a tunnel / port-forward.
    needs_public_base: bool = False
    #: Goal the owner handed the tab to Devon with (``/give`` from
    #: the takeover page or ``/browser give``). Empty = no handover
    #: requested; the watcher hands the tab back idle instead.
    handover_goal: str = ""
    tab: Any = None
    handoff: Any = None

    def to_dict(self) -> dict[str, Any]:
        return {"url": self.url, "session_id": self.session_id,
                "owner_chat": self.owner_chat,
                "created_at": self.created_at,
                "expires_at": self.expires_at,
                "task_label": self.task_label,
                "signal_kind": self.signal_kind, "done": self.done,
                "closed": self.closed,
                "needs_public_base": self.needs_public_base,
                "token_hash_prefix": self.token_hash[:8]}


@dataclass
class Resolution:
    cleared: bool
    via: str  # owner_done | auto_detected | still_blocked
    resume_state: dict[str, Any] | None = None
    waited_s: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {"cleared": self.cleared, "via": self.via,
                "resume_state": self.resume_state,
                "waited_s": self.waited_s}


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def public_base_warning() -> str:
    """The host-network-only warning, in one place.

    A takeover grant URL without a configured public base is
    ``http://127.0.0.1:<port>/...`` — it cannot open from the owner's
    phone. Every site that hands the owner a link leads with this
    (never trails it after the link presented as working), so a dead
    link is never the headline. The fix it names is the operator
    step: set ``NM_TAKEOVER_BASE_URL`` to a public URL for the box
    and ask for a new link.
    """
    return (
        "⚠️ This link will not open from your phone — no public "
        "takeover URL is configured (NM_TAKEOVER_BASE_URL). Set it "
        "to a public URL for this box and ask for a new link; until "
        "then the link works on the host network only.")


class _HeldPort:
    """A loopback port held open (bind-then-hand-off, H-28).

    The socket stays bound until :meth:`release` — no other process
    can steal the port between the pick and the bind. The consumer
    closes the held socket immediately before binding the same port
    itself (same function, no intervening I/O) and retries on a
    fresh held port if that bind loses the race.
    """

    def __init__(self, sock: socket.socket) -> None:
        self._sock = sock
        self.port = int(sock.getsockname()[1])

    def release(self) -> None:
        with contextlib.suppress(OSError):
            self._sock.close()


def _hold_loopback_port() -> _HeldPort:
    """Hold a free 127.0.0.1 port: bind 0 and KEEP the socket open."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", 0))
        sock.listen(1)
    except OSError:
        with contextlib.suppress(OSError):
            sock.close()
        raise
    return _HeldPort(sock)


def _free_loopback_port() -> int:
    """Deprecated alias: kept for callers that only need a port number.

    Prefer :func:`_hold_loopback_port` — this helper reintroduces the
    bind-read-close race (the port can be stolen before the caller
    binds it) and exists only for backwards compatibility.
    """
    held = _hold_loopback_port()
    port = held.port
    held.release()
    return port


# -- Node transport ---------------------------------------------------------
# The live view is served by a Node process (CDP screencast). Python
# owns grants; Node validates every request against the loopback
# control server below and never mints or stores grants. The control
# server answers from this manager's grant store only.

#: Transports alive in this process — killed at interpreter exit so a
#: dead parent never strands a stream server.
_LIVE_TRANSPORTS: set["_NodeTransport"] = set()


def _kill_all_transports() -> None:
    for transport in list(_LIVE_TRANSPORTS):
        # Exit-time teardown: never raise.
        with contextlib.suppress(Exception):
            transport.shutdown()


atexit.register(_kill_all_transports)


class _ControlHandler(BaseHTTPRequestHandler):
    """Loopback control endpoint for the Node transport. Never logs.

    POST /validate {token} -> the grant verdict (valid, token-hash
    prefix, live tab URL, CDP endpoint, expiry). POST /done {token,
    note} -> mark_done. POST /handover {token, goal} -> record the
    owner's hand-to-Devon goal and mark_done. POST /options {token}
    -> the page switcher's choices (engines + pool proxies, via
    the manager's options_handler). POST /switch {token, browser?,
    proxy?, profile?} -> one-tap switch via the manager's
    switch_handler, returning the NEW grant URL. GET /health ->
    liveness. Auth is a shared secret header; the listener is
    loopback-only by construction.
    """

    protocol_version = "HTTP/1.1"

    def log_message(self, *args: Any) -> None:  # noqa: ANN401
        pass  # never log control traffic (bodies carry tokens)

    def _send(self, code: int, body: bytes) -> None:
        try:
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass  # a dead peer ends the send; no state depends on it

    def _json(self, code: int, payload: dict[str, Any]) -> None:
        self._send(code, json.dumps(payload).encode("utf-8"))

    def _manager(self) -> TakeoverManager:
        return self.server.manager  # type: ignore[attr-defined]

    def _authed(self) -> bool:
        return (self.headers.get("X-Takeover-Control") or "") == \
            self.server.secret  # type: ignore[attr-defined]

    def _body_json(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return {}
        if length <= 0 or length > 1_000_000:
            return {}
        try:
            raw = self.rfile.read(length)
            parsed = json.loads(raw.decode("utf-8"))
            return parsed if isinstance(parsed, dict) else {}
        except (ValueError, UnicodeDecodeError):
            return {}

    def do_GET(self) -> None:  # noqa: N802 - stdlib name
        if urlparse(self.path).path != "/health" or not self._authed():
            self._json(404, {"ok": False})
            return
        self._json(200, {"ok": True})

    def do_POST(self) -> None:  # noqa: N802 - stdlib name
        path = urlparse(self.path).path
        if not self._authed():
            self._json(403, {"ok": False})
            return
        body = self._body_json()
        manager = self._manager()
        if path == "/validate":
            self._json(200, manager.control_verdict(
                str(body.get("token", "") or "")))
            return
        if path == "/done":
            grant = manager.validate_token(
                str(body.get("token", "") or ""))
            if grant is None:
                self._json(200, {"ok": False})
                return
            manager.mark_done(grant, note=str(body.get("note", "") or ""))
            self._json(200, {"ok": True})
            return
        if path == "/handover":
            # The owner handed the tab to Devon from the takeover
            # page ("🤖 Hand to Devon"): record the goal, close the
            # live view. The watcher owns what happens next.
            grant = manager.validate_token(
                str(body.get("token", "") or ""))
            if grant is None:
                self._json(200, {"ok": False})
                return
            manager.record_handover(
                grant, goal=str(body.get("goal", "") or ""))
            self._json(200, {"ok": True})
            return
        if path == "/options":
            # The takeover page's switcher asks what it may switch
            # to: engines (with live availability) + healthy pool
            # proxies. The runtime owns the answer (it knows the
            # pool); without a handler there is nothing to offer.
            grant = manager.validate_token(
                str(body.get("token", "") or ""))
            if grant is None:
                self._json(200, {"ok": False})
                return
            handler = getattr(manager, "options_handler", None)
            if not callable(handler):
                self._json(200, {"ok": False,
                                 "error": "switching is not wired"})
                return
            try:
                self._json(200, handler(grant))
            except Exception as exc:  # noqa: BLE001 - handler is data
                self._json(200, {"ok": False, "error": str(exc)[:300]})
            return
        if path == "/switch":
            # One-tap browser/proxy switch from the takeover page:
            # the runtime relaunches the session's tab on the new
            # choice and returns the NEW grant URL (the old link
            # dies with the relaunch — the page redirects to it).
            grant = manager.validate_token(
                str(body.get("token", "") or ""))
            if grant is None:
                self._json(200, {"ok": False})
                return
            handler = getattr(manager, "switch_handler", None)
            if not callable(handler):
                self._json(200, {"ok": False,
                                 "error": "switching is not wired"})
                return
            try:
                self._json(200, handler(grant, body))
            except Exception as exc:  # noqa: BLE001 - handler is data
                self._json(200, {"ok": False, "error": str(exc)[:300]})
            return
        if path == "/downloads":
            # The viewer downloads panel: what this session's
            # browser has downloaded (names, sizes, times — never
            # file contents; the Node server serves a file only by
            # name from the dir this returns, with a traversal
            # guard).
            grant = manager.validate_token(
                str(body.get("token", "") or ""))
            if grant is None:
                self._json(200, {"ok": False})
                return
            handler = getattr(manager, "downloads_handler", None)
            if not callable(handler):
                self._json(200, {"ok": False,
                                 "error": "downloads are not wired"})
                return
            try:
                self._json(200, handler(grant))
            except Exception as exc:  # noqa: BLE001 - handler is data
                self._json(200, {"ok": False, "error": str(exc)[:300]})
            return
        if path == "/flows":
            # Session replay: list / save / replay named flows.
            # ``body["action"]`` is "list" | "save" | "replay".
            grant = manager.validate_token(
                str(body.get("token", "") or ""))
            if grant is None:
                self._json(200, {"ok": False})
                return
            handler = getattr(manager, "flows_handler", None)
            if not callable(handler):
                self._json(200, {"ok": False,
                                 "error": "flows are not wired"})
                return
            try:
                self._json(200, handler(
                    grant, str(body.get("action") or "list"), body))
            except Exception as exc:  # noqa: BLE001 - handler is data
                self._json(200, {"ok": False, "error": str(exc)[:300]})
            return
        self._json(404, {"ok": False})


class _NodeTransport:
    """One spawned Node frame server. Quacks like the old stdlib
    server for shutdown: ``shutdown()`` then ``server_close()``,
    best effort, and ``server_address`` for the public URL.

    ``stderr_tail`` is the last few lines Node wrote to stderr,
    kept in memory for diagnostics — never logged (a crash line
    could carry a URL) and never shown to the owner."""

    def __init__(self, proc: subprocess.Popen, host: str,
                 port: int, stderr_tail: list[str] | None = None,
                 stderr_lock: threading.Lock | None = None) -> None:
        self._proc = proc
        self._host = host
        self._port = port
        self._stderr_tail = stderr_tail if stderr_tail is not None else []
        self._stderr_lock = (stderr_lock if stderr_lock is not None
                             else threading.Lock())

    @property
    def server_address(self) -> tuple[str, int]:
        return (self._host, self._port)

    def stderr_tail(self) -> list[str]:
        with self._stderr_lock:
            return list(self._stderr_tail)

    def shutdown(self) -> None:
        proc, self._proc = self._proc, None  # type: ignore[assignment]
        if proc is None:
            return
        # stdin end: Node exits by itself. Every step is best
        # effort — a half-dead child never blocks teardown.
        with contextlib.suppress(Exception):
            if proc.stdin is not None:
                proc.stdin.close()
        try:
            proc.wait(timeout=5)
        except Exception:  # noqa: BLE001 - still running: kill it
            with contextlib.suppress(Exception):
                proc.kill()
            with contextlib.suppress(Exception):
                proc.wait(timeout=5)
        _LIVE_TRANSPORTS.discard(self)

    def server_close(self) -> None:
        # No socket of our own to close (the child owns the port);
        # kept so shutdown() keeps the old call shape.
        return None


class TakeoverManager:
    """Issues takeover grants, serves the live view, waits for hand-back."""

    def __init__(self, config: TakeoverConfig | None = None, *,
                 data_dir: str | Path | None = None,
                 notifier: Callable[[str, str], Any] | None = None,
                 session_store: Any | None = None,
                 clock: Callable[[], float] | None = None) -> None:
        self._config = config or TakeoverConfig()
        self._data_dir = Path(data_dir).expanduser() if data_dir else None
        if self._data_dir is not None:
            self._data_dir.mkdir(parents=True, exist_ok=True)
        self._notifier = notifier
        self._session_store = session_store
        self._clock = clock or time.time
        self._grants: dict[str, TakeoverGrant] = {}
        self._by_session: dict[str, TakeoverGrant] = {}
        # H-28: grants survive a process restart when a data dir is
        # configured (token hashes + expiry + session + resume state,
        # never the raw token — the hash IS the lookup key).
        self._load_grants()
        self._lock = threading.Lock()
        self._server: _NodeTransport | None = None
        self._control_server: ThreadingHTTPServer | None = None
        self._control_port: int | None = None
        self._control_secret: str | None = None
        #: Page-switcher hooks, set by the runtime that owns
        #: user sessions (see /options + /switch above). The
        #: manager never implements switching itself — it only
        #: routes the validated token to the runtime's handler.
        #: ``options_handler(grant) -> dict``,
        #: ``switch_handler(grant, body) -> dict`` (with "ok"
        #: + "url" on success). None = switching is not wired.
        self.options_handler: Any = None
        self.switch_handler: Any = None
        #: Viewer-panel hooks, same shape as the switcher:
        #: ``downloads_handler(grant) -> dict`` (the session's
        #: downloads + the dir Node serves them from) and
        #: ``flows_handler(grant, action, body) -> dict``
        #: (action "list" | "save" | "replay"). None = the panel
        #: reports itself unwired instead of faking content.
        self.downloads_handler: Any = None
        self.flows_handler: Any = None

    # -- config ---------------------------------------------------------------
    @property
    def wait_timeout_s(self) -> int:
        return self._config.wait_timeout_s

    @property
    def data_dir(self) -> Path | None:
        """Where grants audit + handoff state live (None = in-memory)."""
        return self._data_dir

    def grant_for_session(self, session_id: str) -> TakeoverGrant | None:
        """The live grant for a session id, or None.

        The object (not the ``active_grants`` dict) — callers that
        need to close or hand a grant over need the real thing.
        Superseded, done, closed and expired grants are None."""
        grant = self._by_session.get((session_id or "").strip())
        if grant is None or grant.closed or grant.done:
            return None
        if self._clock() >= grant.expires_at:
            return None
        return grant

    def active_grants(self) -> list[dict[str, Any]]:
        """Active (not closed, not expired) grants, for status displays.

        Never includes the grant URL — it carries the one-time token.
        """
        now = self._clock()
        out: list[dict[str, Any]] = []
        with self._lock:
            for grant in self._grants.values():
                if grant.closed or grant.done or now >= grant.expires_at:
                    continue
                out.append({
                    "session_id": grant.session_id,
                    "owner_chat": grant.owner_chat,
                    "task_label": grant.task_label,
                    "signal_kind": grant.signal_kind,
                    "created_at": grant.created_at,
                    "expires_at": grant.expires_at,
                    "expires_in_s": max(0, int(grant.expires_at - now)),
                    "done": grant.done,
                    "closed": grant.closed,
                    "needs_public_base": grant.needs_public_base,
                    "token_hash_prefix": grant.token_hash[:8],
                })
        return out

    # -- grant persistence (H-28) ----------------------------------------
    def _grants_path(self) -> Path | None:
        if self._data_dir is None:
            return None
        return self._data_dir / "takeover_grants.json"

    def _persist_grants(self) -> None:
        """Persist active grants atomically (tmp + fsync + rename)."""
        path = self._grants_path()
        if path is None:
            return
        now = self._clock()
        rows = []
        with self._lock:
            grants = list(self._grants.values())
        for grant in grants:
            if grant.closed or grant.done or now >= grant.expires_at:
                continue
            rows.append({
                "token_hash": grant.token_hash,
                "session_id": grant.session_id,
                "owner_chat": grant.owner_chat,
                "created_at": grant.created_at,
                "expires_at": grant.expires_at,
                "resume_state": grant.resume_state,
                "task_label": grant.task_label,
                "signal_kind": grant.signal_kind,
                "needs_public_base": grant.needs_public_base,
            })
        payload = {"version": 1, "grants": rows}
        try:
            import tempfile
            fd, tmp = tempfile.mkstemp(dir=str(path.parent),
                                       prefix=path.name + ".", suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, sort_keys=True)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, path)
        except OSError as exc:
            _log.debug("takeover grants persist failed: %s", exc)

    def _load_grants(self) -> None:
        """Reload persisted grants (token hash only — raw tokens are
        never stored, so a reloaded grant validates by hash exactly
        like a fresh one; its tab/handoff are re-attached on use)."""
        path = self._grants_path()
        if path is None or not path.exists():
            return
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(raw, dict):
            return
        for row in raw.get("grants") or []:
            if not isinstance(row, dict) or not row.get("token_hash"):
                continue
            grant = TakeoverGrant(
                token="", token_hash=str(row["token_hash"]),
                url="", session_id=str(row.get("session_id") or ""),
                owner_chat=str(row.get("owner_chat") or ""),
                created_at=float(row.get("created_at") or 0),
                expires_at=float(row.get("expires_at") or 0),
                resume_state=dict(row.get("resume_state") or {}),
                task_label=str(row.get("task_label") or ""),
                signal_kind=str(row.get("signal_kind") or ""),
                needs_public_base=bool(row.get("needs_public_base")))
            self._grants[grant.token_hash] = grant
            self._by_session[grant.session_id] = grant

    # -- grants -----------------------------------------------------------------
    def request_takeover(self, *, session_id: str, url: str,
                         task_label: str, signal_kind: str,
                         attempts: list[Any], resume_state: dict[str, Any],
                         tab: Any, owner_chat: str = "") -> TakeoverGrant:
        """Pause the agent, issue a one-time expiring takeover link."""
        _needs_base = (not self._config.base_url
                       and self._config.bind_host in
                       ("127.0.0.1", "localhost", "::1"))
        if _needs_base and str(
                getattr(self._config, "no_public_base", "fail")
                ).strip().lower() == "fail":
            # H-28: fail loudly instead of handing out a loopback link
            # that cannot open from the owner's phone. Opt out with
            # NM_TAKEOVER_NO_PUBLIC_BASE=warn (legacy host-only link).
            raise RuntimeError(
                "takeover needs a public base URL "
                "(NM_TAKEOVER_BASE_URL) — refusing to issue a loopback "
                "link that cannot open from the owner's phone. Set "
                "NM_TAKEOVER_BASE_URL to a public URL for this box, or "
                "set NM_TAKEOVER_NO_PUBLIC_BASE=warn for the legacy "
                "host-network-only link.")
        now = self._clock()
        with self._lock:
            prior = self._by_session.get(session_id)
            if prior is not None:
                # Replaced by this grant whatever state it was in
                # (live, done-by-relaunch, closed) — its watcher
                # is stale from this instant.
                prior.superseded = True
                if not prior.closed:
                    prior.closed = True
                    self._audit("grant_superseded", prior)
            token = secrets.token_urlsafe(32)
            grant = TakeoverGrant(
                token=token, token_hash=_hash_token(token), url="",
                session_id=session_id, owner_chat=owner_chat,
                created_at=now,
                expires_at=now + max(1, self._config.link_ttl_s),
                resume_state=dict(resume_state or {}),
                task_label=task_label, signal_kind=signal_kind,
                needs_public_base=(
                    not self._config.base_url
                    and self._config.bind_host in
                    ("127.0.0.1", "localhost", "::1")),
                tab=tab)
            handoff = self._new_handoff(session_id, task_label)
            grant.handoff = handoff
            grant.url = f"{self._public_base()}/takeover/{token}"
            self._grants[grant.token_hash] = grant
            self._by_session[session_id] = grant
        self._persist_grants()
        try:
            handoff.start_live()
            handoff.pause()
            handoff.hand_mouse()
        except Exception:  # noqa: BLE001 - handoff state is bookkeeping
            _log.debug("takeover handoff transition failed", exc_info=True)
        self._audit("grant_issued", grant,
                    {"url": url, "attempts": len(attempts)})
        return grant

    def validate_token(self, token: str) -> TakeoverGrant | None:
        """Token -> grant, or None. Never reveals why a token failed."""
        grant = self._grants.get(_hash_token(token or ""))
        if grant is None or grant.closed or grant.done:
            return None
        if self._clock() >= grant.expires_at:
            grant.closed = True
            self._persist_grants()
            return None
        return grant

    def record_session_saved(self, grant: TakeoverGrant, *,
                             site: str, cookie_count: int,
                             via: str) -> None:
        """Audit a solved-session save. Site + count + via only — never
        cookie values. Called by the solver on a verified clear."""
        from .challenge_memory import _site_of
        self._audit("session_saved", grant,
                    {"site": _site_of(site),
                     "cookies": max(0, int(cookie_count)),
                     "via": via})

    def mark_done(self, grant: TakeoverGrant, *, note: str = "") -> None:
        """Owner tapped Done. The token dies; resolution verifies the wall."""
        with self._lock:
            if grant.done or grant.closed:
                return
            # Note BEFORE done: watcher threads poll grant.done
            # without the lock, so done must be the last write —
            # a watcher that sees done=True must already see the
            # note that says WHY (owner Done vs system relaunch).
            grant.done_note = (note or "").strip()
            grant.done = True
            handoff = grant.handoff
        if handoff is not None:
            try:
                handoff.owner_note(grant.done_note or "owner done")
            except Exception:  # noqa: BLE001 - notes are bookkeeping
                pass
        self._audit("owner_done", grant, {"note": grant.done_note})
        self._persist_grants()

    def record_handover(self, grant: TakeoverGrant, *,
                        goal: str = "") -> None:
        """Owner handed the tab to Devon from the takeover page.

        Records the goal the owner gave ("" = just drive it), then
        marks the grant done so the live view closes — the watcher
        that owns the grant (see :func:`watch_grant`) picks the
        goal up and starts Devon on the tab. A handover is a
        hand-back with a job attached, not a wall resolution: no
        wall check runs here.
        """
        with self._lock:
            grant.handover_goal = (goal or "").strip()
        self._audit("handover", grant, {"goal": grant.handover_goal})
        self.mark_done(grant, note=(
            "owner handed to Devon"
            + (f": {grant.handover_goal}" if grant.handover_goal else "")))

    # -- resolution ---------------------------------------------------------------
    def wait_for_resolution(self, grant: TakeoverGrant, *,
                            cleared_check: Callable[[], bool],
                            timeout_s: float | None = None,
                            poll_s: float | None = None) -> Resolution:
        """Wait for hand-back: explicit Done, or auto-detected clear.

        Done alone is NOT a clear — the wall is verified before resume.
        If the wall is still up, the result is honestly ``still_blocked``
        and the run does NOT blindly continue.
        """
        started = self._clock()
        timeout = (self._config.wait_timeout_s if timeout_s is None
                   else timeout_s)
        interval = (self._config.poll_s if poll_s is None else poll_s)
        deadline = started + max(0.0, float(timeout))
        while True:
            if grant.done:
                if self._safe_check(cleared_check):
                    self._resume(grant, "owner_done")
                    return Resolution(cleared=True, via="owner_done",
                                      resume_state=dict(grant.resume_state),
                                      waited_s=self._clock() - started)
                self._audit("still_blocked_after_done", grant)
                return Resolution(cleared=False, via="still_blocked",
                                  resume_state=None,
                                  waited_s=self._clock() - started)
            if self._safe_check(cleared_check):
                self._resume(grant, "auto_detected")
                return Resolution(cleared=True, via="auto_detected",
                                  resume_state=dict(grant.resume_state),
                                  waited_s=self._clock() - started)
            if self._clock() >= deadline:
                return Resolution(cleared=False, via="still_blocked",
                                  resume_state=None,
                                  waited_s=self._clock() - started)
            time.sleep(max(0.01, float(interval)))

    def _safe_check(self, cleared_check: Callable[[], bool]) -> bool:
        try:
            return bool(cleared_check())
        except Exception:  # noqa: BLE001 - check errors mean "not cleared"
            return False

    def _resume(self, grant: TakeoverGrant, via: str) -> None:
        with self._lock:
            grant.closed = True
        handoff = grant.handoff
        if handoff is not None:
            try:
                handoff.resume(note=f"takeover resolved via {via}")
            except Exception:  # noqa: BLE001 - handoff is bookkeeping
                _log.debug("takeover handoff resume failed", exc_info=True)
        self._audit("resumed", grant, {"via": via})

    def hand_back(self, grant: TakeoverGrant, *, note: str = "") -> bool:
        """Hand a takeover back to the agent outside the wall flow.

        Owner-initiated session takeovers (``/browser takeover
        <session>``) have no solver thread waiting on
        :meth:`wait_for_resolution`, so the watcher thread that owns
        the grant calls this when the owner taps Done (already
        resumed — a no-op) or when the grant expires: the handoff
        resumes and Devon drives again instead of staying paused
        forever. Returns True when nothing is left paused. A handoff
        already RESUMED/DONE is a no-op True; a resume that cannot
        run (never paused) is a False with the grant still closed.
        """
        handoff = grant.handoff
        state = getattr(handoff, "state", "") if handoff is not None else ""
        if state in ("resumed", "done"):
            return True
        with self._lock:
            grant.closed = True
        if handoff is None:
            return True
        try:
            handoff.resume(note=note or "handed back")
        except Exception:  # noqa: BLE001 - resume errors are data
            _log.debug("takeover hand_back resume failed", exc_info=True)
            return False
        self._audit("hand_back", grant, {"note": note})
        self._persist_grants()
        return True

    # -- live view server (Node transport) ----------------------------------
    def _ensure_control_server(self) -> int:
        """Loopback control endpoint for the Node transport (once).

        Returns its port. The Node process validates tokens and
        reports Done through here; the secret is per-manager and
        never leaves the loopback.
        """
        if self._control_server is not None and self._control_port:
            return self._control_port
        secret = secrets.token_hex(16)
        handler = _ControlHandler
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        server.daemon_threads = True
        server.manager = self  # type: ignore[attr-defined]
        server.secret = secret  # type: ignore[attr-defined]
        thread = threading.Thread(target=server.serve_forever, daemon=True,
                                  name="takeover-control")
        thread.start()
        self._control_server = server
        self._control_port = int(server.server_address[1])
        self._control_secret = secret
        return self._control_port

    @property
    def _control_url(self) -> str:
        return f"http://127.0.0.1:{self._ensure_control_server()}"

    def control_verdict(self, token: str) -> dict[str, Any]:
        """Grant verdict for the Node transport's /validate call.

        Never reveals why a token failed. Includes the live tab URL
        and CDP endpoint so Node can attach its screencast to the
        right page; a tab without a CDP endpoint yields an empty
        string and the stream 502s honestly instead of faking a
        frame.
        """
        grant = self.validate_token(token or "")
        if grant is None:
            return {"valid": False, "token_hash_prefix": "",
                    "tab_url": "", "cdp_http_url": "", "expires_at": 0}
        tab = grant.tab
        tab_url = ""
        cdp_http_url = ""
        if tab is not None:
            try:
                tab_url = str(getattr(tab, "url", "") or "")
            except Exception:  # noqa: BLE001 - tab reads are data
                tab_url = ""
            getter = getattr(tab, "cdp_http_url", None)
            try:
                cdp_http_url = str(getter() if callable(getter)
                                   else (getter or ""))
            except Exception:  # noqa: BLE001 - tab reads are data
                cdp_http_url = ""
        resume = grant.resume_state or {}
        # Who holds the tab right now, from the handoff state machine
        # (handoff.py): HANDED = the owner is driving; RESUMED/LIVE/
        # PAUSED = Devon holds it; anything else = idle. The takeover
        # page shows this in its session bar — control is explicit
        # and visible, never guessed from the URL.
        handoff = getattr(grant, "handoff", None)
        handoff_state = (getattr(handoff, "state", "") or "").strip().lower()
        if handoff_state == "handed":
            control = "owner"
        elif handoff_state in ("resumed", "live", "paused"):
            control = "agent"
        else:
            control = "idle"
        browser = str(resume.get("browser") or "chromium")
        return {"valid": True,
                "token_hash_prefix": grant.token_hash[:8],
                "tab_url": tab_url, "cdp_http_url": cdp_http_url,
                "expires_at": grant.expires_at,
                "session_id": grant.session_id,
                "task_label": grant.task_label,
                "signal_kind": grant.signal_kind,
                "control": control,
                "started_by": str(resume.get("started_by") or ""),
                "start_url": str(resume.get("url") or tab_url),
                "created_at": grant.created_at,
                "proxy": str(resume.get("proxy") or ""),
                "proxy_label": str(resume.get("proxy_label") or ""),
                "browser": browser,
                # Whose browser this is: "devon" when the tab runs
                # in Devon's own browser, "owner" otherwise. The
                # viewer shows "Devon's browser" distinctly — her
                # browser is never presented as the user's.
                "browser_owner": ("devon" if browser == "devon"
                                  else "owner"),
                "profile_id": str(resume.get("profile_id") or ""),
                "handover_goal": str(getattr(grant, "handover_goal", "") or "")}

    def ensure_server(self) -> _NodeTransport:
        """Start the Node frame server (once). Binds the configured
        address. Raises an honest error when Node is missing or the
        server fails to come up — a takeover link is never issued
        against a dead stream.
        """
        if self._server is not None:
            return self._server
        node_bin = (self._config.node_bin or "node").strip() or "node"
        node_path = shutil.which(node_bin)
        if node_path is None:
            raise RuntimeError(
                "takeover frame server needs Node.js "
                f"({node_bin!r} not found on PATH) — the Node transport "
                "serves the live view; install Node.js to enable "
                "takeovers")
        server_js = (Path(__file__).resolve().parent
                     / "takeover-node" / "server.js")
        if not server_js.is_file():
            raise RuntimeError(
                "takeover frame server is missing: "
                f"{server_js} not found")
        control_port = self._ensure_control_server()
        env = dict(os.environ)
        env.update({
            "TAKEOVER_HOST": self._config.bind_host,
            "TAKEOVER_PORT": str(self._config.port),
            "TAKEOVER_CONTROL_URL": f"http://127.0.0.1:{control_port}",
            "TAKEOVER_CONTROL_SECRET": self._control_secret or "",
        })
        try:
            proc = subprocess.Popen(
                [node_path, str(server_js)],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, env=env)
        except OSError as exc:
            raise RuntimeError(
                f"takeover frame server failed to start ({exc})") from exc
        # Drain both pipes in daemon threads: a PIPE nobody reads
        # fills and stalls the child. stdout feeds the READY wait;
        # stderr is kept (bounded, in memory, never logged).
        stdout_lines: queue.Queue[str] = queue.Queue()
        stderr_lines: list[str] = []
        stderr_lock = threading.Lock()

        def _drain_stdout() -> None:
            assert proc.stdout is not None
            for raw in proc.stdout:
                try:
                    stdout_lines.put(
                        raw.decode("utf-8", "replace").strip())
                except Exception:  # noqa: BLE001 - decode is data
                    continue

        def _drain_stderr() -> None:
            assert proc.stderr is not None
            for raw in proc.stderr:
                try:
                    line = raw.decode("utf-8", "replace").rstrip("\n")
                except Exception:  # noqa: BLE001 - decode is data
                    continue
                with stderr_lock:
                    stderr_lines.append(line)
                    del stderr_lines[:-50]

        threading.Thread(target=_drain_stdout, daemon=True,
                         name="takeover-node-stdout").start()
        threading.Thread(target=_drain_stderr, daemon=True,
                         name="takeover-node-stderr").start()
        host, port = self._config.bind_host, self._config.port
        try:
            port = self._wait_node_ready(proc, stdout_lines)
        except Exception:
            with contextlib.suppress(Exception):
                proc.kill()
            err = ""
            try:
                _, raw_err = proc.communicate(timeout=5)
                err = (raw_err or b"").decode("utf-8", "replace")[-500:]
            except Exception:  # noqa: BLE001 - stderr is best effort
                pass
            raise RuntimeError(
                "takeover frame server failed to start"
                + (f": {err.strip()}" if err.strip() else "")) from None
        transport = _NodeTransport(proc, host, port, stderr_lines,
                                 stderr_lock)
        _LIVE_TRANSPORTS.add(transport)
        self._server = transport
        return transport

    def _wait_node_ready(self, proc: subprocess.Popen,
                         stdout_lines: queue.Queue[str],
                         timeout_s: float = 15.0) -> int:
        """Read the Node READY line (``READY {"port": N}``) with a
        deadline. Returns the bound port. The stdout drain thread
        feeds the queue; the wait polls it so a silent-but-alive
        Node cannot hang the wait past its deadline."""
        deadline = time.monotonic() + max(1.0, timeout_s)
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise RuntimeError("node exited before READY")
            try:
                text = stdout_lines.get(timeout=0.2)
            except queue.Empty:
                continue
            if text.startswith("READY "):
                try:
                    return int(json.loads(text[6:])["port"])
                except (ValueError, KeyError, TypeError):
                    continue
        raise RuntimeError("node did not report READY in time")

    @property
    def server_url(self) -> str:
        server = self.ensure_server()
        host, port = server.server_address[:2]
        return f"http://{host}:{port}"

    def _public_base(self) -> str:
        if self._config.base_url:
            return self._config.base_url.rstrip("/")
        return self.server_url

    def shutdown(self) -> None:
        server, self._server = self._server, None
        if server is not None:
            try:
                server.shutdown()
                server.server_close()
            except Exception:  # noqa: BLE001 - shutdown is best effort
                pass
        control, self._control_server = self._control_server, None
        if control is not None:
            try:
                control.shutdown()
                control.server_close()
            except Exception:  # noqa: BLE001 - shutdown is best effort
                pass

    def __enter__(self) -> "TakeoverManager":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.shutdown()

    # -- internals --------------------------------------------------------------------
    def _new_handoff(self, session_id: str,
                     task_label: str) -> HandoffSession:
        state_path = None
        if self._data_dir is not None:
            state_path = (self._data_dir / "handoffs"
                          / f"{session_id}.json")
        return HandoffSession(session_id=session_id,
                              task_label=task_label,
                              state_path=state_path)

    def _audit(self, event: str, grant: TakeoverGrant,
               extra: dict[str, Any] | None = None) -> None:
        if self._data_dir is None:
            return
        entry = {"ts": self._clock(), "event": event,
                 "token_hash_prefix": grant.token_hash[:8],
                 "session_id": grant.session_id,
                 "owner_chat": grant.owner_chat,
                 "task_label": grant.task_label,
                 "signal_kind": grant.signal_kind}
        if extra:
            entry.update(extra)
        try:
            path = self._data_dir / "takeover-audit.jsonl"
            with path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, sort_keys=True) + "\n")
        except OSError:
            _log.debug("takeover audit write failed", exc_info=True)


def watch_grant(manager: TakeoverManager, grant: TakeoverGrant,
                *, resume: Any = None, on_handback: Any = None) -> None:
    """Daemon watcher for an owner-initiated takeover grant.

    Waits for hand-back (owner taps Done) the way the wall flow
    does; on expiry it hands the grant back AND calls ``resume``
    (the parked run job's bound ``resume``), so a takeover can
    never strand Devon paused forever. ``on_handback`` (optional,
    ``(grant) -> None``) runs after the grant resolves — cleared
    or expired — so the caller can pick up what the owner left
    behind: a user session goes idle, or a handover goal
    (``grant.handover_goal``) starts Devon on the tab. Never
    raises — a dead watcher must not kill the command that
    started it."""
    import threading

    def _handback() -> None:
        if callable(on_handback):
            try:
                on_handback(grant)
            except Exception:  # noqa: BLE001 - never gates
                _log.debug("takeover watcher on_handback failed",
                           exc_info=True)

    def _wait() -> None:
        try:
            res = manager.wait_for_resolution(
                grant, cleared_check=lambda: grant.done)
        except Exception:  # noqa: BLE001 - watcher never raises
            res = None
        if res is not None and res.cleared:
            if callable(resume):
                try:
                    resume()
                except Exception:  # noqa: BLE001 - never gates
                    _log.debug("takeover watcher resume failed",
                               exc_info=True)
            _handback()
            return
        try:
            manager.hand_back(
                grant, note="takeover link expired — handed back")
        except Exception:  # noqa: BLE001 - watcher never raises
            _log.debug("takeover watcher hand_back failed", exc_info=True)
        if callable(resume):
            try:
                resume()
            except Exception:  # noqa: BLE001 - resume never gates
                _log.debug("takeover watcher resume failed", exc_info=True)
        _handback()

    try:
        thread = threading.Thread(target=_wait, daemon=True,
                                  name="watch-takeover")
        thread.start()
    except Exception:  # noqa: BLE001 - watcher never gates
        _log.debug("session takeover watcher failed to start",
                   exc_info=True)


# One takeover manager per data dir per process. The runtime's
# ``/browser takeover`` and the brain tool's ``browser_watch`` both
# issue grants — they must land on the SAME manager, or the two
# surfaces would serve different live pages, list different grants,
# and fight over the stream port. First builder wins its notifier
# (in production that is the runtime's Telegram notifier, built at
# startup before any tool call); later callers share the instance.
_shared_managers: dict[str, TakeoverManager] = {}
_shared_lock = threading.Lock()


def shared_manager(config: TakeoverConfig | None = None, *,
                   data_dir: str | Path | None = None,
                   notifier: Any = None) -> TakeoverManager:
    """The process-wide takeover manager for ``data_dir``."""
    from pathlib import Path as _Path

    key = str(_Path(data_dir).expanduser()) if data_dir else ""
    with _shared_lock:
        mgr = _shared_managers.get(key)
        if mgr is None:
            mgr = TakeoverManager(config, data_dir=data_dir,
                                  notifier=notifier)
            _shared_managers[key] = mgr
        return mgr
