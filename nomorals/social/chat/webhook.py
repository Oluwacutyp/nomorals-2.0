"""Webhook adapter: anything that can POST JSON can talk to her.

``POST /hook/<key>`` with a JSON body::

    {"text": "BTC just wicked below 60k", "sender": "sentinel", "chat_id": "alerts"}

The adapter turns it into a normal inbound ChatMessage on the ``webhook``
platform, so the brain, memory, gating and rate limits all apply exactly
like any other chat. Replies go to the configured ``reply_url`` when one
is set, otherwise they're captured for ``take_parts(key)`` polling.

Authentication, strongest first:

* ``chat.webhook_signing_secret`` set: every POST must carry
  ``X-Webhook-Signature: t=<unix>,v1=<hmac>`` where ``v1`` is
  HMAC-SHA256(secret, ``"<t>.<raw-body>"``), verified over the raw
  bytes before JSON parsing, constant-time, inside a replay window
  (default 300s). A captured request cannot be replayed outside the
  window and the body cannot be altered. This is the mode that makes
  the payload's ``sender`` trustworthy — without it, anyone who can
  reach the port can claim any sender.
* else ``chat.webhook_token`` set: the ``X-Webhook-Token`` header
  must match. The token authenticates the caller, not the body; a
  captured request replays forever.

A ``?token=`` query parameter is refused outright in every mode
(code ``token_in_query``), even alongside a valid header or
signature — credentials in URLs leak into logs, so the refusal names
the header migration instead of silently accepting.
* else open: accepted, and named ``webhook_auth="open"`` in message
  meta and health so downstream never mistakes it for verified.

Binds to localhost by default; opening it wider is the operator's
call — and without a signing secret, an unwise one.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import threading
import time
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from ...core.logging_setup import get_logger
from .base import ChatAdapter, ChatKind, ChatMessage, ChatRef, IncomingHandler, SendResult

__all__ = ["WebhookAdapter", "sign_payload", "verify_signature"]

_log = get_logger(__name__)

#: Default replay window for signed webhooks (seconds).
DEFAULT_REPLAY_WINDOW_S = 300.0
_MAX_IDENTITY_LEN = 128
_MAX_SEEN_EVENTS = 4096


def sign_payload(secret: str, body: bytes, *, ts: float | None = None) -> str:
    """Build an ``X-Webhook-Signature`` header value for ``body``."""
    stamp = str(int(time.time() if ts is None else ts))
    mac = hmac.new(secret.encode("utf-8"),
                   stamp.encode("ascii") + b"." + body,
                   hashlib.sha256).hexdigest()
    return f"t={stamp},v1={mac}"


def verify_signature(secret: str, body: bytes, header: str, *,
                     replay_window_s: float = DEFAULT_REPLAY_WINDOW_S,
                     now: float | None = None) -> str:
    """Verify a signed webhook. Returns "" on success, else the refusal
    reason (never echoing the secret or the given MAC)."""
    if not secret:
        return "no signing secret configured"
    parts: dict[str, str] = {}
    for chunk in (header or "").split(","):
        if "=" in chunk:
            k, v = chunk.split("=", 1)
            parts[k.strip()] = v.strip()
    stamp, given = parts.get("t", ""), parts.get("v1", "")
    if not stamp or not given:
        return "malformed signature (want t=<unix>,v1=<hmac>)"
    try:
        ts = float(stamp)
    except ValueError:
        return "signature timestamp is not numeric"
    if replay_window_s and abs((time.time() if now is None else now) - ts) > replay_window_s:
        return "signature timestamp outside replay window"
    expected = hmac.new(secret.encode("utf-8"),
                        stamp.encode("utf-8", "surrogatepass") + b"." + body,
                        hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected.encode("ascii"),
                               given.encode("utf-8", "surrogatepass")):
        return "signature mismatch"
    return ""


def _identity_ok(value: str) -> bool:
    return (0 < len(value) <= _MAX_IDENTITY_LEN
            and all(ord(c) >= 0x20 and ord(c) != 0x7F for c in value))


class _HookHandler(BaseHTTPRequestHandler):
    adapter: "WebhookAdapter"  # set per server instance

    def log_message(self, fmt: str, *args: Any) -> None:  # quiet stdlib chatter
        _log.debug("webhook http: " + fmt, *args)

    def _send_json(self, code: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:  # noqa: N802 - stdlib naming
        parsed = urllib.parse.urlparse(self.path)
        parts = parsed.path.strip("/").split("/")
        if len(parts) != 2 or parts[0] != "hook" or not parts[1]:
            self._send_json(404, {"ok": False, "error": "want POST /hook/<key>"})
            return
        key = urllib.parse.unquote(parts[1])
        adapter = self.adapter
        if not _identity_ok(key):
            self._send_json(400, {"ok": False, "error": "bad hook key"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            length = 0
        if length <= 0 or length > 1_000_000:
            self._send_json(400, {"ok": False, "error": "empty or oversized body"})
            return
        try:
            raw = self.rfile.read(length)
        except OSError:
            self._send_json(400, {"ok": False, "error": "unreadable body"})
            return
        if len(raw) != length:
            self._send_json(400, {"ok": False, "error": "truncated body"})
            return
        # A credential in the URL is refused in every auth mode,
        # before anything else: it leaks into logs and history, and
        # accepting it next to a valid header would keep that habit
        # alive. The value is never echoed back.
        query = urllib.parse.parse_qs(parsed.query,
                                      keep_blank_values=True)
        if "token" in query:
            self._send_json(403, {
                "ok": False, "code": "token_in_query",
                "error": "credentials in the URL are refused: remove "
                         "?token= and send the X-Webhook-Token header "
                         "(or sign with X-Webhook-Signature) instead"})
            return
        # Authenticate before parsing: signature over the raw bytes
        # when a signing secret is set; else the shared token header;
        # else open (named as such in meta/health, never as verified).
        if adapter.signing_secret:
            reason = verify_signature(
                adapter.signing_secret, raw,
                self.headers.get("X-Webhook-Signature", ""),
                replay_window_s=adapter.replay_window_s)
            if reason:
                self._send_json(403, {"ok": False, "error": reason})
                return
            auth = "hmac"
        elif adapter.token:
            given = self.headers.get("X-Webhook-Token", "")
            # Bytes compare: compare_digest on str raises TypeError
            # for non-ASCII, which used to kill the handler thread.
            if not hmac.compare_digest(
                    given.encode("utf-8", "surrogatepass"),
                    adapter.token.encode("utf-8", "surrogatepass")):
                self._send_json(403, {"ok": False, "code": "bad_token",
                                      "error": "bad token: send the "
                                               "X-Webhook-Token header"})
                return
            auth = "token"
        else:
            auth = "open"
        try:
            payload = json.loads(raw)
        except ValueError:
            self._send_json(400, {"ok": False, "error": "invalid JSON"})
            return
        if not isinstance(payload, dict):
            # A JSON array / string / number has no .get — reject honestly
            # instead of raising AttributeError into the handler thread.
            self._send_json(400, {"ok": False, "error": "JSON body must be an object"})
            return
        text = str(payload.get("text", "") or "")
        if not text.strip():
            self._send_json(400, {"ok": False, "error": "text is required"})
            return
        sender = str(payload.get("sender", "") or key)
        chat_id = str(payload.get("chat_id", "") or key)
        title = str(payload.get("title", "") or key)
        if chat_id == "console" or chat_id.endswith(":console"):
            # Reserved: the local/web console chat is always-owner;
            # a webhook must never claim it, signed or not.
            self._send_json(400, {"ok": False,
                                  "error": "chat_id 'console' is reserved"})
            return
        if not (_identity_ok(sender) and _identity_ok(chat_id)
                and len(title) <= _MAX_IDENTITY_LEN):
            self._send_json(400, {"ok": False,
                                  "error": "sender/chat_id/title too long or control chars"})
            return
        event_id = str(payload.get("event_id", "") or "")
        if event_id:
            if not _identity_ok(event_id):
                self._send_json(400, {"ok": False, "error": "bad event_id"})
                return
            if adapter._seen_event(key, event_id):
                self._send_json(200, {"ok": True, "duplicate": True})
                return
        kind = ChatKind.GROUP if payload.get("group") else ChatKind.DM
        message = ChatMessage(
            chat=ChatRef(platform=adapter.name, chat_id=chat_id, kind=kind,
                         title=title, peer=sender),
            incoming=True,
            text=text,
            sender=sender,
            message_id=f"wh-{uuid.uuid4().hex}",
            meta={"hook_key": key, "webhook_auth": auth,
                  "event_id": event_id},
        )
        adapter._deliver(adapter._handler, message)
        self._send_json(200, {"ok": True, "chat": message.chat.key,
                              "auth": auth})

    def do_GET(self) -> None:  # noqa: N802 - stdlib naming
        if self.path.rstrip("/") == "/health":
            self._send_json(200, {"ok": True, "platform": "webhook"})
        else:
            self._send_json(404, {"ok": False})


class WebhookAdapter(ChatAdapter):
    """Inbound JSON webhooks in, replies out via reply_url or polling."""

    name = "webhook"
    supported_kinds = (ChatKind.DM, ChatKind.GROUP)

    def __init__(
        self,
        *,
        host: str = "127.0.0.1",
        port: int = 0,
        token: str = "",
        signing_secret: str = "",
        replay_window_s: float = DEFAULT_REPLAY_WINDOW_S,
        reply_url: str = "",
        media_dir: str = "data/media/webhook",
    ) -> None:
        super().__init__(media_dir=media_dir)
        self.host = host
        self.port = port
        self.token = token
        self.signing_secret = signing_secret
        self.replay_window_s = replay_window_s
        self.reply_url = reply_url
        self._seen: dict[tuple[str, str], float] = {}
        self._server: ThreadingHTTPServer | None = None
        self._handler: IncomingHandler | None = None
        self._parts: dict[str, list[str]] = {}
        self._lock = threading.Lock()

    @property
    def auth_mode(self) -> str:
        """Strongest configured inbound auth: hmac > token > open."""
        if self.signing_secret:
            return "hmac"
        return "token" if self.token else "open"

    def _seen_event(self, key: str, event_id: str) -> bool:
        """True if (key,event_id) already delivered; else mark it.
        Bounded in-memory dedupe for at-least-once senders."""
        now = time.time()
        with self._lock:
            if len(self._seen) >= _MAX_SEEN_EVENTS:
                cutoff = now - 86400.0
                self._seen = {k: ts for k, ts in self._seen.items()
                              if ts > cutoff}
                if len(self._seen) >= _MAX_SEEN_EVENTS:
                    oldest = sorted(self._seen, key=self._seen.get)
                    for k in oldest[:len(self._seen) - _MAX_SEEN_EVENTS + 1]:
                        del self._seen[k]
            if (key, event_id) in self._seen:
                return True
            self._seen[(key, event_id)] = now
            return False

    # ── lifecycle ───────────────────────────────────────────────────────────
    def run(self, handler: IncomingHandler) -> None:
        self._handler = handler
        hook_handler = type("_BoundHookHandler", (_HookHandler,), {"adapter": self})
        self._server = ThreadingHTTPServer((self.host, self.port), hook_handler)
        self.port = self._server.server_address[1]
        _log.info("webhook adapter listening on %s:%d", self.host, self.port)
        self._server.serve_forever(poll_interval=0.5)

    def stop(self) -> None:
        super().stop()
        server, self._server = self._server, None
        if server is None:
            return

        def _close() -> None:
            server.shutdown()
            server.server_close()

        threading.Thread(target=_close, daemon=True).start()

    # ── outbound ──────────────────────────────────────────────────────────
    def send(self, chat: ChatRef, text: str, *,
             reply_to: str = "",
             buttons: list[list[tuple[str, str]]] | None = None,
             reply_keyboard: list[list[str]] | None = None,
             parse_mode: str = "",
             fresh: bool = False) -> SendResult:
        started = time.perf_counter()
        # Buttons were dropped here (wave 64 audit): the payload
        # now carries structured actions a consumer can render
        # as real buttons, and the text carries the numbered
        # fallback for consumers that only show text.
        actions = []
        if buttons:
            from .numbered_actions import _flatten, render_numbered

            actions = [{"label": label, "command": "/" + data.lstrip("/")}
                       for label, data in _flatten(buttons)]
            text = render_numbered(text, buttons, chat.key)
        payload = {"chat": chat.key, "chat_id": chat.chat_id,
                   "text": text, "reply_to": reply_to,
                   "actions": actions}
        if self.reply_url:
            try:
                req = urllib.request.Request(
                    self.reply_url,
                    data=json.dumps(payload).encode(),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=15) as resp:
                    if resp.status >= 400:
                        raise OSError(f"reply_url returned {resp.status}")
            except Exception as exc:  # noqa: BLE001 - ordinary failure
                self.stats["send_errors"] += 1
                return SendResult(ok=False, platform=self.name, error=str(exc),
                                  seconds=time.perf_counter() - started)
        else:
            with self._lock:
                self._parts.setdefault(chat.key, []).append(text)
        self.stats["sent"] += 1
        return SendResult(ok=True, platform=self.name,
                          message_id=f"wh-{int(time.time() * 1000)}",
                          seconds=time.perf_counter() - started)

    def take_parts(self, key: str) -> list[str]:
        """Drain captured reply parts for one chat (oldest first)."""
        with self._lock:
            return self._parts.pop(key, [])

    def hook_url(self, key: str) -> str:
        """The URL an external service POSTs to for ``key``."""
        return f"http://{self.host}:{self.port}/hook/{key}"

    def health(self) -> dict[str, Any]:
        info = super().health()
        info["listening"] = f"{self.host}:{self.port}" if self._server else ""
        info["auth"] = self.auth_mode
        return info
