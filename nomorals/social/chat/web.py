"""Web console adapter: the companion, in your browser.

Inbound never flows from a network peer — the console server below
pushes owner messages into the partner runtime directly, and her
replies land here as captured parts. That split is what makes the
console a *view* of the same partner who lives on the social
platforms: same brain, same mood, same memory, same commands — only
the wire is different.

The console server runs in the bot process, inside :meth:`WebAdapter.run`
(the API server is a separate process with no runtime handle, so it
cannot host the console — the same reason the webhook adapter serves
its own HTTP in-process). Endpoints, all JSON:

* ``POST /console/message {"text": ...}`` — one owner message into the
  runtime; replies are captured, not returned inline (the browser poll
  loop drains them — see :meth:`WebAdapter.take_parts`).
* ``GET /console/parts?session_id=...`` — reply parts for that browser
  session (oldest first). Capture is a bounded per-chat log and every
  session drains from its own cursor, so two tabs polling at once each
  receive the complete reply stream instead of splitting parts between
  them. A session first seen on ``POST /console/message`` is registered
  before delivery, so its reply is never behind its cursor; a brand-new
  session starts at the end of the log (no replay into a fresh tab).
  Parts that expire from the bounded log before a session reads them
  are reported as ``dropped``, never silently lost. No ``session_id``
  keeps the legacy shared-cursor drain for old clients.
* ``GET /console/typing?session_id=...`` — whether a typing indicator
  should render (conversation-level state; the session id only keeps
  that session's cursor registration alive).
* ``GET /health`` — ``{"ok": true, "platform": "web"}``.
* ``GET /`` and ``GET /console`` — the console page itself (static,
  secret-free; the page sends the token in the ``X-Console-Token``
  header from tab storage, never in the URL).

Authentication mirrors the webhook adapter: ``?token=`` or the
``X-Console-Token`` header must match ``chat.web_console_token`` when
one is configured. No token configured means localhost-only binding
plus a warning at bind — the same stance as the API server's no-token
warning.
"""
from __future__ import annotations

import hmac
import json
import re
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from ...core.limits import register_cap
from ...core.logging_setup import get_logger
from .base import ChatAdapter, ChatKind, ChatMessage, ChatRef, IncomingHandler, MediaRef, SendResult

__all__ = ["WebAdapter"]

_CONSOLE_PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Devon — Web Console</title>
<style>
body{font-family:system-ui,sans-serif;margin:0;background:#101418;color:#e8edf2}
main{max-width:820px;margin:0 auto;padding:20px}
#log{display:flex;flex-direction:column;gap:10px;min-height:50vh}
.row{max-width:85%;padding:10px 14px;border-radius:14px;white-space:pre-wrap;word-break:break-word}
.you{align-self:flex-end;background:#2456a6}.devon{align-self:flex-start;background:#1d2630}
form{display:flex;gap:8px;margin-top:14px}textarea{flex:1;min-height:48px;border-radius:10px;padding:10px}
button{border-radius:10px;padding:0 18px;cursor:pointer}#meta{color:#9fb0c0;min-height:1.4em;margin-top:8px}
input[type=password]{width:100%;padding:10px;border-radius:10px;margin:8px 0}
</style></head><body><main>
<h1>Devon</h1>
<p>Real Devon console — same runtime, memory, settings and commands as chat.
Try <code>/menu</code> or <code>/settings</code>.</p>
<div id="tokenbox" hidden><label>Console token
<input id="token" type="password" autocomplete="current-password"></label>
<button id="savetoken" type="button">Save for this tab</button></div>
<div id="log" aria-live="polite"></div><div id="meta" role="status"></div>
<form id="f"><textarea id="text" placeholder="Say something to Devon…" aria-label="Message to Devon"></textarea>
<button id="send" type="submit">Send</button></form>
</main><script>
"use strict";
var log=document.getElementById("log"),meta=document.getElementById("meta");
var sid=sessionStorage.getItem("devon.console.session");
if(!sid){sid="web-"+Math.random().toString(36).slice(2)+Date.now().toString(36);
sessionStorage.setItem("devon.console.session",sid);}
function tok(){return sessionStorage.getItem("devon.console.token")||"";}
function add(who,text){var d=document.createElement("div");d.className="row "+who;
d.textContent=text;log.appendChild(d);window.scrollTo(0,document.body.scrollHeight);
try{var h=JSON.parse(sessionStorage.getItem("devon.console.log")||"[]");
h.push([who,text]);sessionStorage.setItem("devon.console.log",JSON.stringify(h.slice(-100)));}catch(e){}}
try{JSON.parse(sessionStorage.getItem("devon.console.log")||"[]").forEach(function(r){
var d=document.createElement("div");d.className="row "+r[0];d.textContent=r[1];log.appendChild(d);});}catch(e){}
function call(path,opts){opts=opts||{};opts.headers={"Content-Type":"application/json"};
if(tok())opts.headers["X-Console-Token"]=tok();
return fetch(path,opts).then(function(r){return r.json().catch(function(){return{};}).then(function(d){
if(!r.ok){var e=new Error(d.error||("console answered "+r.status));e.status=r.status;throw e;}return d;});});}
function fail(e){if(e.status===403){document.getElementById("tokenbox").hidden=false;
meta.textContent="Console token needed or rejected — enter it above. It stays in this tab only, never in the URL.";}
else meta.textContent="That did not reach Devon: "+e.message;}
function poll(){return call("/console/parts?session_id="+encodeURIComponent(sid)).then(function(d){
if(d.dropped)add("devon","("+d.dropped+" earlier reply part(s) expired before this tab read them.)");
(d.parts||[]).forEach(function(p){add("devon",p);});
return call("/console/typing?session_id="+encodeURIComponent(sid)).then(function(t){
meta.textContent=t.typing?"Devon is typing…":"";});}).catch(fail);}
document.getElementById("savetoken").onclick=function(){
sessionStorage.setItem("devon.console.token",document.getElementById("token").value);
document.getElementById("token").value="";document.getElementById("tokenbox").hidden=true;poll();};
document.getElementById("f").onsubmit=function(ev){ev.preventDefault();
var box=document.getElementById("text"),text=box.value.trim();if(!text)return;
add("you",text);box.value="";meta.textContent="Sending to Devon…";
call("/console/message",{method:"POST",body:JSON.stringify({text:text,session_id:sid})})
.then(function(){meta.textContent="Devon is working…";poll();}).catch(fail);};
document.getElementById("text").addEventListener("keydown",function(ev){
if(ev.key==="Enter"&&!ev.shiftKey){ev.preventDefault();
document.getElementById("f").requestSubmit();}});
poll();setInterval(poll,1500);
</script></body></html>
"""

_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

_log = get_logger(__name__)

#: Largest console request body accepted (1 MiB, the webhook adapter's bound).
#: Registered cap (slice 28), protective; 0 = accept bodies of any
#: size (the empty-body refusal below still applies).
_MAX_BODY_BYTES = register_cap(
    "NM_SOCIAL_CHAT_WEB_MAX_BODY_BYTES",
    1_000_000,
    area="social",
    what="largest web-console request body accepted, bytes (0 = unlimited)",
    protective=True,
)

#: Reply-capture bounds. The per-chat parts log is trimmed to this many
#: newest parts; a session that falls further behind is told how many
#: parts it dropped instead of silently losing them.
_MAX_PARTS_RETAINED = register_cap(
    "NM_SOCIAL_CHAT_WEB_MAX_PARTS_RETAINED",
    500,
    area="social",
    what="reply parts retained per web-console chat for session cursors",
    protective=True,
)

#: Browser sessions tracked per adapter; the least recently seen are
#: evicted past this, and idle sessions expire after the TTL below.
_MAX_SESSIONS = register_cap(
    "NM_SOCIAL_CHAT_WEB_MAX_SESSIONS",
    64,
    area="social",
    what="browser sessions tracked for web-console reply cursors",
    protective=True,
)

_SESSION_TTL_SECONDS = register_cap(
    "NM_SOCIAL_CHAT_WEB_SESSION_TTL_SECONDS",
    3600,
    area="social",
    what="idle seconds before a web-console browser session expires",
    protective=True,
)


class _ConsoleHandler(BaseHTTPRequestHandler):
    adapter: WebAdapter  # set per server instance

    def log_message(self, fmt: str, *args: Any) -> None:  # quiet stdlib chatter
        _log.debug("web console http: " + fmt, *args)

    def _send_page(self) -> None:
        body = _CONSOLE_PAGE.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'unsafe-inline'; "
            "style-src 'unsafe-inline'; connect-src 'self'; "
            "base-uri 'none'; form-action 'self'")
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, code: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self) -> bool:
        adapter = self.adapter
        if not adapter.token:
            return True
        query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        given = (query.get("token", [""])[0]
                 or self.headers.get("X-Console-Token", ""))
        return hmac.compare_digest(given, adapter.token)

    def do_POST(self) -> None:  # noqa: N802 - stdlib naming
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path.rstrip("/") != "/console/message":
            self._send_json(404, {"ok": False,
                                  "error": "want POST /console/message"})
            return
        if not self._authorized():
            self._send_json(403, {"ok": False, "error": "bad token"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            length = 0
        if length <= 0 or (_MAX_BODY_BYTES and length > _MAX_BODY_BYTES):
            self._send_json(400, {"ok": False, "error": "empty or oversized body"})
            return
        try:
            payload = json.loads(self.rfile.read(length))
        except (ValueError, OSError):
            self._send_json(400, {"ok": False, "error": "invalid JSON"})
            return
        if not isinstance(payload, dict):
            # A JSON array / string / number has no .get — reject honestly
            # instead of raising AttributeError into the handler thread.
            self._send_json(400, {"ok": False, "error": "JSON body must be an object"})
            return
        text = str(payload.get("text", "") or "")
        session_id = str(payload.get("session_id", "") or "")
        if session_id and not _SESSION_ID_RE.match(session_id):
            self._send_json(400, {"ok": False,
                                  "error": "invalid session_id"})
            return
        if not text.strip():
            self._send_json(400, {"ok": False, "error": "text is required"})
            return
        adapter = self.adapter
        # Meta is built here, never taken from the client: a browser
        # cannot assert a person_id or any other identity claim. The
        # runtime recomputes identity from the operator seat
        # (web:console) and applies that person's settings.
        meta: dict[str, Any] = {"surface": "web-console"}
        if session_id:
            meta["web_session_id"] = session_id
        message = ChatMessage(
            chat=adapter.chat,
            incoming=True,
            text=text,
            sender="you",
            message_id=f"web-{int(time.time() * 1000)}",
            meta=meta,
        )
        if session_id:
            # Register before delivery: the session cursor starts at
            # the current end of the log, so the reply this message
            # earns is always ahead of it, never replayed or missed.
            adapter.note_session(adapter.chat.key, session_id)
        adapter._deliver(adapter._handler, message)
        self._send_json(200, {"ok": True, "chat": message.chat.key})

    def do_GET(self) -> None:  # noqa: N802 - stdlib naming
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip("/")
        if path == "/health":
            self._send_json(200, {"ok": True, "platform": "web"})
            return
        if path in ("", "/console"):
            # The page carries no secret and no user data; the token
            # is entered into it and sent back as a header only.
            self._send_page()
            return
        if not self._authorized():
            self._send_json(403, {"ok": False, "error": "bad token"})
            return
        adapter = self.adapter
        if path in ("/console/parts", "/console/typing"):
            query = urllib.parse.parse_qs(parsed.query)
            session_id = query.get("session_id", [""])[0]
            if session_id and not _SESSION_ID_RE.match(session_id):
                self._send_json(400, {"ok": False,
                                      "error": "invalid session_id"})
                return
            if path == "/console/parts":
                parts, dropped = adapter.drain_parts(
                    adapter.chat.key, session_id)
                self._send_json(200, {"ok": True, "parts": parts,
                                      "dropped": dropped})
            else:
                self._send_json(200, {"ok": True, "typing":
                                      adapter.typing_active(
                                          adapter.chat.key, session_id)})
        else:
            self._send_json(404, {"ok": False})


class WebAdapter(ChatAdapter):
    name = "web"
    supported_kinds = (ChatKind.DM,)

    def __init__(
        self,
        *,
        chat_id: str = "console",
        title: str = "Web Console",
        peer: str = "you",
        host: str = "127.0.0.1",
        port: int = 8791,
        token: str = "",
    ) -> None:
        super().__init__()
        # chat_id "console" matters: PartnerRuntime._is_operator() treats
        # every "*:console" chat as the owner's, so slash commands work.
        self.chat = ChatRef(platform="web", chat_id=chat_id,
                            kind=ChatKind.DM, title=title, peer=peer)
        self.host = host
        self.port = port
        self.token = token
        self._server: ThreadingHTTPServer | None = None
        self._handler: IncomingHandler | None = None
        #: Bounded reply log per chat key: (sequence, text) oldest
        #: first. Sessions drain from their own cursor into this log,
        #: so concurrent tabs cannot steal parts from each other.
        self._parts_log: dict[str, list[tuple[int, str]]] = {}
        self._parts_seq: dict[str, int] = {}
        #: (chat key, session id) -> {"cursor": last delivered seq,
        #: "seen": last activity}. Session id "" is the legacy shared
        #: cursor for clients that send none.
        self._sessions: dict[tuple[str, str], dict[str, float]] = {}
        self._lock = threading.Lock()
        self._last_send: dict[str, float] = {}
        #: Typing indicator state per chat key: unix timestamp until which
        #: "she is typing…" should render. The browser poll loop reads it
        #: via :meth:`typing_active`; ``typing()`` sets it for the full
        #: requested (length-scaled) window.
        self._typing_until: dict[str, float] = {}

    # ── lifecycle ────────────────────────────────────────────────────────────

    def run(self, handler: IncomingHandler) -> None:
        # The console server, in-process: the API server is a separate
        # process with no runtime handle, so the bot process itself must
        # serve the console — the webhook adapter's proven shape.
        self._handler = handler
        console_handler = type("_BoundConsoleHandler", (_ConsoleHandler,),
                               {"adapter": self})
        self._server = ThreadingHTTPServer((self.host, self.port),
                                           console_handler)
        self.port = self._server.server_address[1]
        if not self.token:
            _log.warning(
                "web console listening on %s:%d with NO token configured; "
                "requests resolve to localhost only — set "
                "chat.web_console_token to require one", self.host, self.port)
        _log.info("web console adapter listening on %s:%d", self.host, self.port)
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

    # ── sending (reply capture) ──────────────────────────────────────────────

    def send(self, chat: ChatRef, text: str, *,
             reply_to: str = "",
             buttons: list[list[tuple[str, str]]] | None = None,
             reply_keyboard: list[list[str]] | None = None,
             parse_mode: str = "",
             fresh: bool = False,
             origin_command: str | None = None,
             output_kind: str | None = None,
             output_meta: dict | None = None) -> SendResult:
        # Buttons ride the captured text as action lines (the web
        # console renders no keyboard yet; dropping them lost
        # authored per-item actions). Undeclared buttons derive
        # by the owner chain.
        if buttons is None and origin_command:
            from .content_buttons import owner_buttons_for

            buttons = owner_buttons_for(
                text, origin_command, output_kind=output_kind,
                output_meta=output_meta)
            if not buttons:
                from .tgbot_buttons import mined_command_buttons

                buttons = mined_command_buttons(text)
        if buttons:
            from .numbered_actions import render_numbered

            text = render_numbered(text, buttons, chat.key)
        with self._lock:
            seq = self._parts_seq.get(chat.key, 0) + 1
            self._parts_seq[chat.key] = seq
            log = self._parts_log.setdefault(chat.key, [])
            log.append((seq, text))
            if _MAX_PARTS_RETAINED and len(log) > _MAX_PARTS_RETAINED:
                del log[:len(log) - _MAX_PARTS_RETAINED]
            self._last_send[chat.key] = time.time()
        self.stats["sent"] += 1
        return SendResult(ok=True, platform=self.name,
                          message_id=f"web-{int(time.time() * 1000)}")

    def _session_locked(self, key: str, session_id: str,
                        now: float) -> dict[str, float]:
        """The session's cursor entry, registering it if new.

        Caller holds the lock. A named session starts at the current
        end of the log (a fresh tab gets no replay; its POST registers
        it before the reply exists). The legacy "" session starts at
        the beginning, preserving the old drain-everything-pending
        shape for clients that send no session id. Idle sessions past
        the TTL expire and the registry is capped, evicting the least
        recently seen — bounded memory however many tabs come and go.
        """
        if _SESSION_TTL_SECONDS:
            stale = [k for k, v in self._sessions.items()
                     if now - v["seen"] > _SESSION_TTL_SECONDS]
            for k in stale:
                del self._sessions[k]
        entry = self._sessions.get((key, session_id))
        if entry is None:
            cursor = 0 if not session_id else self._parts_seq.get(key, 0)
            entry = {"cursor": float(cursor), "seen": now}
            self._sessions[(key, session_id)] = entry
            if _MAX_SESSIONS and len(self._sessions) > _MAX_SESSIONS:
                oldest = sorted(
                    self._sessions.items(), key=lambda kv: kv[1]["seen"])
                for k, _v in oldest[:len(self._sessions) - _MAX_SESSIONS]:
                    if k != (key, session_id):
                        del self._sessions[k]
        else:
            entry["seen"] = now
        return entry

    def note_session(self, key: str, session_id: str) -> None:
        """Register/refresh a browser session without draining."""
        if not session_id:
            return
        with self._lock:
            self._session_locked(key, session_id, time.time())

    def drain_parts(self, key: str,
                    session_id: str = "") -> tuple[list[str], int]:
        """Parts past this session's cursor, plus how many expired.

        Each session advances only its own cursor: two tabs polling
        the same chat both receive every part exactly once. ``dropped``
        counts parts trimmed from the bounded log before this session
        read them — reported, never silently lost.
        """
        with self._lock:
            entry = self._session_locked(key, session_id, time.time())
            cursor = int(entry["cursor"])
            log = self._parts_log.get(key, [])
            dropped = 0
            if log and cursor < log[0][0] - 1:
                dropped = (log[0][0] - 1) - cursor
            parts = [text for seq, text in log if seq > cursor]
            entry["cursor"] = float(self._parts_seq.get(key, 0))
            return parts, dropped

    def take_parts(self, key: str, session_id: str = "") -> list[str]:
        """Drain captured reply parts for one session (oldest first)."""
        return self.drain_parts(key, session_id)[0]

    def pending_parts(self, key: str,
                      session_id: str = "") -> list[str]:
        """Peek at what this session would drain, without advancing."""
        with self._lock:
            entry = self._sessions.get((key, session_id))
            if entry is None:
                # Unregistered named session would start at the end;
                # legacy would start at the beginning. Peek must not
                # register (it would pin a cursor nobody owns).
                if session_id:
                    return []
                cursor = 0
            else:
                cursor = int(entry["cursor"])
            return [text for seq, text in self._parts_log.get(key, [])
                    if seq > cursor]

    def last_send_age(self, key: str) -> float | None:
        """Seconds since the last reply part for this chat (None = never)."""
        with self._lock:
            ts = self._last_send.get(key)
            return None if ts is None else time.time() - ts

    def typing(self, chat: ChatRef, seconds: float = 3.0,
               action: str = "typing") -> bool:
        # The web console has no push channel for a typing event — the
        # browser renders "typing…" from the poll loop, which reads
        # typing_active(key). Record the full length-scaled window so the
        # indicator, when the frontend consumes it, lasts as long as the
        # message takes to type.
        if seconds <= 0:
            return False
        with self._lock:
            self._typing_until[chat.key] = time.time() + float(seconds)
        return True

    def typing_active(self, key: str, session_id: str = "") -> bool:
        """True while a typing indicator should render for this chat.

        Consumed by the web console's poll loop. Typing is
        conversation-level (the runtime's typing signal carries no
        session), so every tab of the operator seat sees it; passing
        a session id only keeps that session's cursor registration
        alive while the tab is open. False when no typing window is
        open or it has expired.
        """
        now = time.time()
        with self._lock:
            if session_id:
                self._session_locked(key, session_id, now)
            until = self._typing_until.get(key, 0.0)
        return now < until

    def send_media(self, chat: ChatRef, media: MediaRef, *, caption: str = "",
                   parse_mode: str = "") -> SendResult:
        # Never leak the server filesystem path to the browser.
        text = "[media]" + (f" — {caption}" if caption else "")
        return self.send(chat, text, reply_to="")

    def console_url(self) -> str:
        """The base URL the browser console talks to."""
        return f"http://{self.host}:{self.port}"

    def health(self) -> dict[str, Any]:
        info = {**super().health(),
                "note": "web console adapter: replies captured in-process"}
        info["listening"] = f"{self.host}:{self.port}" if self._server else ""
        return info
