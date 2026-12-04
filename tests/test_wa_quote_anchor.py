"""WhatsApp group replies quote the wrong message — the fix.

Live defect, owner screenshot 2026-12-04 13:58 MST (WhatsApp group
"The O-Fam"): Devon's replies quoted the WRONG message — its own
earlier message, or the owner's — instead of the message it was
answering. RonDon's "Ik" quoted the owner's "Na so Pablo dey do"
message; Devon answered RonDon with "omoh? you okay?" but the quote
on it was the OWNER's message — the one RonDon's trigger had quoted —
not RonDon's message.

Cause: ``_send_reply`` anchored to ``message.reply_to``, which on
WhatsApp is the id of the message the TRIGGER quoted — not the
trigger itself. The fix anchors to the trigger's own ``message_id``,
the same rule as ``_send_control_reply``; ``reply_to`` survives only
as a fallback when the trigger carries no id.

Prove on the real paths: real PartnerRuntime + real ChatGateway +
real WhatsAppAdapter against a fake bridge TCP server (pattern copied
from tests/test_gapfix_baileys_cap.py — test modules don't import each
other), capturing the ``{"cmd": "send"}`` request the adapter emits.
Telegram goes through the real gateway with a capture adapter (the
established Telegram test pattern — the anchor is decided in the
shared ``_send_reply`` before any adapter code runs).

Failing-first: on the pre-fix code checks 1–3 fail — check 1 quotes
the quoted id, checks 2–3 float free (reply_to == "").
"""

from __future__ import annotations

import contextlib
import json
import os
import socket
import tempfile
import threading
import unittest
from pathlib import Path

from nomorals.agents.context import build_context
from nomorals.agents.partner_runtime import PartnerRuntime
from nomorals.core.config import load_settings
from nomorals.social.chat.base import (
    ChatAdapter,
    ChatKind,
    ChatMessage,
    ChatRef,
    SendResult,
)
from nomorals.social.chat.gateway import ChatGateway
from nomorals.social.chat.whatsapp import WhatsAppAdapter

_TEST_TMPDIR = (os.environ.get("NM_TEST_TMPDIR")
                or os.environ.get("TMPDIR")
                or os.path.expanduser("~/workspace/wa-quote-anchor-verify/tmp"))

RON_JID = "2348031112222@s.whatsapp.net"
OWNER_JID = "2348164302080@s.whatsapp.net"
GROUP_JID = "120363025456789012@g.us"
GROUP_KEY = f"whatsapp:{GROUP_JID}"
TELEGRAM_CHAT = "8101548727"


class FakeBridge:
    """A scripted JSON-lines bridge on 127.0.0.1:<ephemeral>."""

    def __init__(self, script=None):
        self.script = script or {}
        self.received: list[dict] = []
        self._srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._srv.bind(("127.0.0.1", 0))
        self._srv.listen(1)
        self.port = self._srv.getsockname()[1]
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self):
        try:
            conn, _ = self._srv.accept()
        except OSError:
            return
        buf = b""
        try:
            with conn:
                conn.settimeout(5)
                while True:
                    chunk = conn.recv(65536)
                    if not chunk:
                        return
                    buf += chunk
                    while b"\n" in buf:
                        line, _, buf = buf.partition(b"\n")
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            obj = json.loads(line.decode("utf-8"))
                        except json.JSONDecodeError:
                            continue
                        self.received.append(obj)
                        resp = self._respond(obj)
                        if resp is not None:
                            conn.sendall((json.dumps(resp) + "\n").encode())
        except OSError:
            return

    def _respond(self, obj):
        handler = self.script.get(obj.get("cmd"))
        if handler is None:
            return {"id": obj.get("id"), "ok": False,
                    "error": "unknown command"}
        if callable(handler):
            return handler(obj)
        return {"id": obj.get("id"), **handler}

    def close(self):
        try:
            self._srv.close()
        except OSError:
            return


class CaptureAdapter(ChatAdapter):
    """Records every send as (text, reply_to, buttons)."""

    def __init__(self, name: str) -> None:
        super().__init__(media_dir="/tmp/nm-test-media")
        self.name = name
        self.sent: list = []

    def run(self, handler) -> None:
        pass

    def send(self, chat: ChatRef, text: str, *, reply_to: str = "",
             buttons=None, reply_keyboard=None,
             parse_mode: str = "") -> SendResult:
        self.sent.append((text, reply_to, buttons))
        return SendResult(ok=True, platform=self.name,
                          message_id=f"m{len(self.sent)}")


def _make_wa_adapter(bridge, tmpdir):
    adapter = WhatsAppAdapter(
        host="127.0.0.1", port=bridge.port,
        outbox_dir=str(Path(tmpdir) / "outbox"))
    sock = socket.create_connection(("127.0.0.1", bridge.port), timeout=5)
    adapter._sock = sock
    handler_msgs: list = []
    reader = threading.Thread(
        target=adapter._reader_loop, args=(handler_msgs.append,),
        daemon=True)
    reader.start()
    adapter.connected.set()
    return adapter


def _context(home: str):
    overrides = {
        "home": home,
        "partner.platforms": "local",
        "chat.local_enabled": "true",
        "partner.enabled": "false",
        "web.bot_username": "Nomorals_bot",
    }
    settings = load_settings(overrides=overrides)
    return build_context(settings, with_executor=False, with_tools=False)


def _wa_group_msg(text: str, message_id: str, *, reply_to: str = "",
                  sender_id: str = RON_JID) -> ChatMessage:
    chat = ChatRef(platform="whatsapp", chat_id=GROUP_JID,
                   kind=ChatKind.GROUP, peer=GROUP_JID)
    meta: dict = {}
    if reply_to:
        meta["reply_to"] = reply_to
    msg = ChatMessage(chat=chat, incoming=True, text=text,
                      sender="RonDon", message_id=message_id, meta=meta)
    msg.sender_id = sender_id
    if reply_to:
        msg.reply_to = reply_to
    return msg


def _tg_group_msg(text: str, message_id: str, *,
                  reply_to: str = "") -> ChatMessage:
    chat = ChatRef(platform="telegram", chat_id=TELEGRAM_CHAT,
                   kind=ChatKind.GROUP, peer=TELEGRAM_CHAT)
    meta: dict = {}
    if reply_to:
        meta["reply_to"] = reply_to
    msg = ChatMessage(chat=chat, incoming=True, text=text,
                      sender="RonDon", message_id=message_id, meta=meta)
    msg.sender_id = "123456"
    if reply_to:
        msg.reply_to = reply_to
    return msg


class WaQuoteAnchorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(dir=_TEST_TMPDIR)
        self.context = _context(self.tmp.name)
        self.bridge = FakeBridge({"send": {"ok": True}})
        self.wa = _make_wa_adapter(self.bridge, self.tmp.name)
        self.tg = CaptureAdapter("telegram")
        self.gateway = ChatGateway(
            {"whatsapp": self.wa, "telegram": self.tg},
            db=self.context.db)
        self.runtime = PartnerRuntime(self.context, gateway=self.gateway)
        import random
        self.runtime.brain.presence_rng = random.Random(34)
        self.runtime._typing_enabled = lambda chat: False
        self.runtime._start_peer_deferral_sweeper = lambda: None

    def tearDown(self) -> None:
        with contextlib.suppress(Exception):  # noqa: BLE001 - teardown
            self.runtime.stop()
        with contextlib.suppress(Exception):  # noqa: BLE001 - teardown
            self.bridge.close()
        self.context.close()
        self.tmp.cleanup()

    def _wa_sends(self) -> list[dict]:
        return [r for r in self.bridge.received if r.get("cmd") == "send"]

    def test_quoted_trigger_quotes_the_trigger_not_the_quote(self) -> None:
        """The screenshot shape: RonDon's trigger quotes the owner's
        message. Devon's reply must quote RonDon's trigger id, not
        the id the trigger quoted."""
        msg = _wa_group_msg("Ik", "trigger-1", reply_to="quoted-9")
        self.runtime._send_reply(msg, ["omoh? you okay?"])
        sends = self._wa_sends()
        self.assertEqual(len(sends), 1, "the reply must post once")
        self.assertEqual(sends[0].get("reply_to"), "trigger-1",
                         "the reply must quote the trigger, not the "
                         "message the trigger quoted")

    def test_plain_trigger_quotes_the_trigger(self) -> None:
        """A plain trigger (no quote) used to float free
        (reply_to == "") — the reply must now quote the trigger."""
        msg = _wa_group_msg("Ik", "trigger-2")
        self.runtime._send_reply(msg, ["omoh? you okay?"])
        sends = self._wa_sends()
        self.assertEqual(len(sends), 1, "the reply must post once")
        self.assertEqual(sends[0].get("reply_to"), "trigger-2",
                         "a plain trigger's reply must quote the "
                         "trigger, not float free")

    def test_telegram_free_reply_follows_the_same_rule(self) -> None:
        """The same wrong field fed Telegram free replies — the
        shared _send_reply anchor fixes both surfaces."""
        msg = _tg_group_msg("Ik", "tg-trigger-1", reply_to="tg-quoted-9")
        self.runtime._send_reply(msg, ["omoh? you okay?"])
        self.assertEqual(len(self.tg.sent), 1,
                         "the reply must post once")
        self.assertEqual(self.tg.sent[0][1], "tg-trigger-1",
                         "the Telegram reply must quote the trigger, "
                         "not the message the trigger quoted")

    def test_control_reply_still_quotes_the_command(self) -> None:
        """The control path is untouched by this fix: a control
        reply still quotes the command it answers."""
        msg = _wa_group_msg("/help", "cmd-9")
        self.runtime._send_control_reply(msg, "help text here")
        sends = self._wa_sends()
        self.assertEqual(len(sends), 1, "the reply must post once")
        self.assertEqual(sends[0].get("reply_to"), "cmd-9",
                         "a control reply must quote the command")


if __name__ == "__main__":
    unittest.main()
