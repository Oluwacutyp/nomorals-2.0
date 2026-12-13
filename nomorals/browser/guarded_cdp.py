"""Guarded CDP for Devon's browser (P8).

A token-authenticated, loopback-only guard in front of a
browser session's CDP access, with an atomic single-owner
acquire (Cabin's guarded CDP on 127.0.0.1:18922; Moltskin's
loopback allowlist + constant-time bearer; ShardBrowser's
local API bearer):

- Loopback only: the server binds 127.0.0.1 and refuses any
  non-loopback peer. No CDP port is ever reachable from the
  network.
- Token auth: ``Authorization: Bearer <token>``, compared with
  :func:`hmac.compare_digest` (constant time). No token (or a
  wrong one) -> 401. The token is never in a URL or a log.
- Single owner: one (namespace, profile) slot has exactly one
  owner at a time. A second acquire while busy -> ``409
  PROFILE_BUSY`` with the current owner's identity in the
  body, so the caller knows WHO holds the profile instead of
  guessing. Release is owner-only (a stranger's release ->
  403); re-acquire after release works.
- Namespaces: Devon's profiles (``devon``) and the user's
  profiles (``user``) are different lock keys — they can never
  share an owner slot, even for the same profile name.

This guards the *session slot*, not the Chromium CDP port
itself: the launch path acquires the slot before opening the
tab and releases it when the tab closes, so two drivers can
never drive one Devon profile at once. Stdlib only.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib import error as urlerror
from urllib import request as urlrequest

__all__ = [
    "OWNER_NAMESPACE_DEVON",
    "OWNER_NAMESPACE_USER",
    "GuardError",
    "GuardedCDP",
    "GuardedCDPClient",
]

#: Owner namespaces — Devon's slots and the user's slots are
#: different keys, so they can never collide.
OWNER_NAMESPACE_DEVON = "devon"
OWNER_NAMESPACE_USER = "user"


class GuardError(RuntimeError):
    """A guard call failed (401/403/409/transport)."""

    def __init__(self, message: str, *, status: int = 0, owner: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.owner = owner


def _make_handler(guard: GuardedCDP) -> type[BaseHTTPRequestHandler]:
    """Request handler bound to one guard instance."""

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args: Any) -> None:
            pass  # never log requests (a token could be in one)

        def _send(self, status: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload, sort_keys=True).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            with contextlib.suppress(BrokenPipeError, ConnectionResetError):
                self.wfile.write(body)

        def _authed(self) -> bool:
            # Loopback allowlist: the socket is bound to
            # 127.0.0.1, and a non-loopback peer is refused here
            # too, so a forwarded socket cannot sneak in.
            peer = (self.client_address or ("", 0))[0]
            if peer not in ("127.0.0.1", "::1"):
                return False
            auth = self.headers.get("Authorization") or ""
            if not auth.startswith("Bearer "):
                return False
            presented = auth[len("Bearer ") :].strip()
            # Constant-time compare: no timing oracle on the token.
            return hmac.compare_digest(presented, guard.token)

        def _read_json(self) -> dict[str, Any]:
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            raw = self.rfile.read(length) if length > 0 else b""
            try:
                data = json.loads(raw.decode("utf-8")) if raw else {}
            except ValueError:
                return {}
            return data if isinstance(data, dict) else {}

        def do_POST(self) -> None:
            if not self._authed():
                self._send(401, {"error": "UNAUTHORIZED"})
                return
            body = self._read_json()
            namespace = str(body.get("namespace") or "")
            profile = str(body.get("profile") or "")
            owner = str(body.get("owner") or "")
            if not namespace or not profile or not owner:
                self._send(
                    400,
                    {"error": "BAD_REQUEST", "detail": "namespace, profile and owner are required"},
                )
                return
            key = (namespace, profile)
            if self.path == "/acquire":
                with guard._lock:
                    current = guard._owners.get(key)
                    if current is None:
                        guard._owners[key] = owner
                        self._send(
                            200, {"owner": owner, "namespace": namespace, "profile": profile}
                        )
                    else:
                        self._send(
                            409,
                            {
                                "error": "PROFILE_BUSY",
                                "owner": current,
                                "namespace": namespace,
                                "profile": profile,
                            },
                        )
                return
            if self.path == "/release":
                with guard._lock:
                    current = guard._owners.get(key)
                    if current is None:
                        self._send(200, {"released": True, "owner": None})
                    elif current != owner:
                        self._send(
                            403,
                            {
                                "error": "NOT_OWNER",
                                "owner": current,
                                "namespace": namespace,
                                "profile": profile,
                            },
                        )
                    else:
                        del guard._owners[key]
                        self._send(200, {"released": True, "owner": owner})
                return
            self._send(404, {"error": "NOT_FOUND"})

        def do_GET(self) -> None:
            if self.path != "/status":
                self._send(404, {"error": "NOT_FOUND"})
                return
            if not self._authed():
                self._send(401, {"error": "UNAUTHORIZED"})
                return
            with guard._lock:
                owners = {f"{ns}:{prof}": own for (ns, prof), own in guard._owners.items()}
            self._send(200, {"owners": owners})

    return Handler


class GuardedCDP:
    """The guard server: one loopback endpoint, one token,
    one owner per (namespace, profile) slot.

    ``token=None`` generates a fresh random token (the normal
    path — a token is per-process, never stored). Start it
    with :meth:`start`; :attr:`base_url` is the loopback URL
    for the client.
    """

    def __init__(self, *, token: str | None = None) -> None:
        self.token = token or secrets.token_urlsafe(32)
        self._owners: dict[tuple[str, str], str] = {}
        self._lock = threading.Lock()
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> GuardedCDP:
        """Bind 127.0.0.1:0 and serve (idempotent)."""
        if self._server is not None:
            return self
        handler = _make_handler(self)
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self._server.daemon_threads = True
        self._thread = threading.Thread(
            target=self._server.serve_forever, daemon=True, name="devon-guarded-cdp"
        )
        self._thread.start()
        return self

    def stop(self) -> None:
        """Stop serving and drop all owner slots."""
        server, self._server = self._server, None
        if server is not None:
            server.shutdown()
            server.server_close()
        with self._lock:
            self._owners.clear()

    @property
    def base_url(self) -> str:
        """``http://127.0.0.1:<port>`` (empty before start)."""
        if self._server is None:
            return ""
        return f"http://127.0.0.1:{self._server.server_address[1]}"

    @property
    def token_fingerprint(self) -> str:
        """First 8 hex of the token's SHA-256 — for logs, never
        the token itself."""
        return hashlib.sha256(self.token.encode()).hexdigest()[:8]


class GuardedCDPClient:
    """Client for a guard server (urllib, no extra deps)."""

    def __init__(self, base_url: str, token: str, *, timeout_s: float = 5.0) -> None:
        self.base_url = (base_url or "").rstrip("/")
        self._token = token
        self._timeout_s = float(timeout_s)

    def _call(self, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        body = json.dumps(payload).encode() if payload is not None else None
        req = urlrequest.Request(
            self.base_url + path,
            data=body,
            method="POST",
            headers={"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"},
        )
        try:
            with urlrequest.urlopen(req, timeout=self._timeout_s) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urlerror.HTTPError as exc:
            try:
                data = json.loads(exc.read().decode("utf-8"))
            except Exception:  # noqa: BLE001 - error body is best effort
                data = {}
            raise GuardError(
                f"guard {path} failed: HTTP {exc.code} ({data.get('error') or 'no detail'})",
                status=int(exc.code),
                owner=str(data.get("owner") or ""),
            ) from exc
        except Exception as exc:  # noqa: BLE001 - transport is data
            raise GuardError(f"guard {path} unreachable: {exc}") from exc

    def acquire(self, namespace: str, profile: str, owner: str) -> dict[str, Any]:
        """Acquire the slot, or raise :class:`GuardError`
        (409, ``.owner`` = who holds it)."""
        return self._call("/acquire", {"namespace": namespace, "profile": profile, "owner": owner})

    def release(self, namespace: str, profile: str, owner: str) -> dict[str, Any]:
        """Release the slot (owner-only; 403 otherwise)."""
        return self._call("/release", {"namespace": namespace, "profile": profile, "owner": owner})
