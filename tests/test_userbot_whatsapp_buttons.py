"""Userbot + WhatsApp buttons delivery (owner live report 2026-12-08:
"Userbot has no buttons!!! And Whatsapp got none too!!!!").

Failing-first: every test asserts on the ACTUAL outgoing payload the
send path produces — the Telethon `send_message` / `send_file` kwargs on
the userbot, the bridge request JSON on WhatsApp — never on a helper in
isolation. The old code fails the *_without_tracked_origin, edit, media
and empty-list tests; the fix makes them pass. The guards pin behaviour
that already worked (tracked-origin sends, the userbot edit, the tap).

Userbot note (2026-12-10): a user account cannot render inline
keyboards — Telegram accepts the markup and clients silently show
nothing — so the userbot's derived strip rides the message body as
tappable command lines (``label — /command``), never a ``buttons``
kwarg. The assertions below pin THAT: no buttons kwarg on the wire,
the actions as text lines. The WhatsApp half still pins real bridge
keyboards.
"""

from __future__ import annotations

import asyncio
import contextlib
import sys
import tempfile
import types
import unittest
from pathlib import Path
from types import SimpleNamespace

from nomorals.agents.partner_runtime import PartnerRuntime
from nomorals.social.chat import ChatKind, ChatRef
from nomorals.social.chat.gateway import ChatGateway
from nomorals.social.chat.telegram import TelegramAdapter
from nomorals.social.chat.tgbot_buttons import actionable
from nomorals.social.chat.whatsapp import WhatsAppAdapter
from nomorals.storage.db import Database

STATUS_TEXT = "Devon — status\nEngine: RUNNING\nFeed: OK\n"
STATUS_STRIP = [[("⚡ Power status", "power status"),
                 ("📊 Providers", "providers")]]
# The bridge request carries the same strip JSON-shaped (lists).
STATUS_STRIP_WA = [[["⚡ Power status", "power status"],
                    ["📊 Providers", "providers"]]]

UB_CHAT_ID = "5478650254"
WA_CHAT_ID = "2348000000000@c.us"


# ── stub Telethon (precedent: tests/test_exporter.py) ────────────────
# telegram.py imports Button lazily inside _inline_markup, so a module
# stub installed before the tests run drives the REAL markup code
# without the real Telethon install.


class _StubButton:
    def __init__(self, kind, text, data, style=None):
        self.kind, self.text, self.data, self.style = (
            kind, text, data, style)

    def __repr__(self):  # pragma: no cover - debugging aid
        return (f"Button.{self.kind}({self.text!r}, {self.data!r}, "
                f"{self.style!r})")


class _StubButtonFactory:
    @staticmethod
    def inline(text, data, style=None):
        return _StubButton("inline", text, data, style)

    @staticmethod
    def url(text, url):
        return _StubButton("url", text, url)


def _install_telethon_stub():
    mod = types.ModuleType("telethon")
    mod.Button = _StubButtonFactory
    sys.modules["telethon"] = mod
    return mod


async def _awaitable(value):
    return value


class _FakeTelethonMessage:
    def __init__(self, mid):
        self.id = mid


class _FakeClient:
    """Records exactly what the userbot adapter puts on the wire."""

    def __init__(self):
        self.sends: list = []
        self.edits: list = []
        self.files: list = []

    async def send_message(self, entity, body, **kwargs):
        self.sends.append({"entity": entity, "body": body,
                           "kwargs": kwargs})
        return _FakeTelethonMessage(4242)

    async def edit_message(self, entity, mid, text, **kwargs):
        self.edits.append({"entity": entity, "mid": mid, "text": text,
                           "kwargs": kwargs})

    async def send_file(self, entity, path, caption=None, **kwargs):
        self.files.append({"entity": entity, "path": path,
                           "caption": caption, "kwargs": kwargs})
        return _FakeTelethonMessage(4243)


class _FakeCallbackEvent:
    def __init__(self, data: bytes, chat_id: str):
        self.data = data
        self.chat_id = chat_id
        self.sender_id = chat_id
        self.message_id = 7

    async def answer(self):
        return None

    async def get_chat(self):
        return None

    async def get_sender(self):
        return None


def _msg(chat, text):
    return SimpleNamespace(chat=chat, text=text, sender_id=UB_CHAT_ID,
                           sender="owner", sender_username="",
                           message_id="10",
                           meta={"is_owner": True}, reply_to="")


def _payload_buttons(kwargs):
    """The derived strip as plain (label, data) pairs, or None."""
    markup = kwargs.get("buttons")
    if not markup:
        return None
    out = []
    for row in markup:
        out.append([(getattr(b, "text", b),
                     getattr(b, "data", b).decode("utf-8", "replace")
                     if isinstance(getattr(b, "data", None), (bytes, bytearray))
                     else getattr(b, "data", None))
                    for b in row])
    return out


def _assert_userbot_action_lines(testcase, body, kwargs):
    """The userbot degrade: no inline markup on the wire, the
    derived strip as tappable command lines in the text."""
    testcase.assertNotIn("buttons", kwargs,
                         "userbot sent an inline matrix clients never render")
    testcase.assertIn("── actions ──", body)
    # Commands ride copyable spans (2026-12-11): <code> on an
    # HTML wire, house code span otherwise — either way the
    # exact command is its own tap-to-copy unit.
    testcase.assertTrue(
        "⚡ Power status — <code>/power status</code>" in body
        or "⚡ Power status — `/power status`" in body, body)
    testcase.assertTrue(
        "📊 Providers — <code>/providers</code>" in body
        or "📊 Providers — `/providers`" in body, body)


class UserbotWhatsappButtonsTest(unittest.TestCase):
    def setUp(self):
        self._saved_telethon = sys.modules.get("telethon")
        _install_telethon_stub()
        self._tmp = tempfile.mkdtemp(prefix="ubwa-test-")

        # Real userbot adapter, fake Telethon client.
        self.ub = TelegramAdapter(api_id=12345, api_hash="x" * 32,
                                  session_path="/tmp/nope.session")
        self.client = _FakeClient()
        self.ub._client = self.client
        self.ub._resolve = lambda chat: _awaitable(chat.chat_id)
        self.ub._input_entity_cache = {}
        self.ub._run_on_loop = lambda coro, timeout=60.0: asyncio.run(coro)
        self.ub._admin = lambda coro, what, timeout=30.0: (
            asyncio.run(coro) or {"ok": True})

        # Real WhatsApp adapter, stub bridge.
        self.wa = WhatsAppAdapter(media_dir=self._tmp + "/media",
                                  outbox_dir=self._tmp + "/outbox")
        self.wa_requests: list = []

        def _send_cmd(cmd, timeout=25.0):
            self.wa_requests.append(dict(cmd))
            return {"ok": True, "message_id": "wamid.X",
                    "buttons_form": "interactive"}

        self.wa._send_cmd = _send_cmd
        self.wa.connected.set()

        # Real gateway + bare runtime (test_commandbuttons pattern).
        self.rt = PartnerRuntime.__new__(PartnerRuntime)
        db = Database(":memory:")
        db.migrate()
        self.rt.context = SimpleNamespace(
            db=db, settings=SimpleNamespace(workspace_dir=".",
                                            typing_in_groups=False))
        self.rt.settings = SimpleNamespace(
            partner=SimpleNamespace(typing_in_groups=False))
        self.rt._typing_enabled = lambda chat: False
        self.rt.gateway = ChatGateway({"telegram": self.ub,
                                       "whatsapp": self.wa})
        self.rt._note_control_answer = lambda *a, **k: None
        self.rt._register_confirm_live = lambda *a, **k: None
        self.rt._typing_for = lambda *a, **k: None
        self.rt._bump = lambda *a, **k: None
        self.rt._game_clear_stale_menu = lambda msg, rk, b, t: rk
        self.rt._game_consume_pending_hide = lambda msg, rk, b, t: rk
        self.rt._live_tick_update = lambda *a, **k: None

        self.ub_chat = ChatRef(platform="telegram", chat_id=UB_CHAT_ID,
                               kind=ChatKind.DM, title="Saved Messages")
        self.wa_chat = ChatRef(platform="whatsapp", chat_id=WA_CHAT_ID,
                               kind=ChatKind.DM, title="owner")

    def tearDown(self):
        with contextlib.suppress(Exception):
            self.wa._live_edit.stop()
        with contextlib.suppress(Exception):
            self.ub._live_edit.stop()
        if self._saved_telethon is None:
            sys.modules.pop("telethon", None)
        else:
            sys.modules["telethon"] = self._saved_telethon

    # ── helpers ──────────────────────────────────────────────────────

    def _track_ub(self, text="/status"):
        self.ub._note_inbound_origin(UB_CHAT_ID, text)

    def _track_wa(self, text="/status"):
        msg = SimpleNamespace(
            chat=SimpleNamespace(chat_id=WA_CHAT_ID), text=text)
        self.wa._track_inbound(msg)

    def _arm_progress(self, msg, kind="status"):
        state = self.rt._begin_command_progress(
            msg, msg.chat.key, SimpleNamespace(kind=kind, tail=""))
        assert state is not None, "progress did not arm"
        return state

    def _tiny_png(self):
        path = str(Path(self._tmp) / "shot.png")
        # Minimal valid 1x1 PNG.
        Path(path).write_bytes(
            bytes.fromhex(
                "89504e470d0a1a0a0000000d49484452000000010000000108060000"
                "001f15c4890000000a49444154789c6360000000020001e221bc3300"
                "00000049454e44ae426082"))
        return path

    # ── userbot fresh sends ──────────────────────────────────────────

    def test_userbot_fresh_reply_carries_derived_buttons_untracked(self):
        """No tracked origin: the reply's own command must still earn
        its strip — the origin travels with the message, not with
        mutable per-chat state (old code: no buttons key at all).
        The strip rides as text action lines: a user account cannot
        render an inline keyboard."""
        self.rt._send_control_reply(_msg(self.ub_chat, "/status"),
                                    STATUS_TEXT, command_kind="status")
        self.assertEqual(len(self.client.sends), 1)
        _assert_userbot_action_lines(
            self, self.client.sends[0]["body"],
            self.client.sends[0]["kwargs"])

    def test_userbot_fresh_reply_carries_derived_buttons_tracked(self):
        """Guard: the tracked-origin path that already worked."""
        self._track_ub()
        self.rt._send_control_reply(_msg(self.ub_chat, "/status"),
                                    STATUS_TEXT, command_kind="status")
        self.assertEqual(len(self.client.sends), 1)
        _assert_userbot_action_lines(
            self, self.client.sends[0]["body"],
            self.client.sends[0]["kwargs"])

    def test_userbot_empty_list_buttons_do_not_kill_derivation(self):
        """Guard: a handler returning actionable(text, []) must not
        poison the fresh send — the gateway's _normalize_buttons maps
        an empty authored list to None, so derivation still runs.
        (Pinned here because the funnel passes the raw list.)"""
        self._track_ub()
        reply = actionable(STATUS_TEXT, [])
        self.rt._send_control_reply(_msg(self.ub_chat, "/status"),
                                    reply, command_kind="status")
        self.assertEqual(len(self.client.sends), 1)
        _assert_userbot_action_lines(
            self, self.client.sends[0]["body"],
            self.client.sends[0]["kwargs"])

    # ── userbot edit + media ─────────────────────────────────────────

    def test_userbot_working_message_edit_carries_derived_buttons(self):
        """Guard: the working-message edit that already derived —
        the strip rides the edited text as action lines (an edit
        must not silently drop the actions the send carried)."""
        self._track_ub()
        msg = _msg(self.ub_chat, "/status")
        state = self._arm_progress(msg)
        state["message_id"] = "99"
        msg.meta["command_progress_id"] = "99"
        self.rt._send_control_reply(msg, STATUS_TEXT,
                                    command_kind="status")
        self.assertTrue(self.ub._live_edit.flush(timeout=5),
                        "live-edit queue did not drain")
        self.assertEqual(len(self.client.sends), 0)
        self.assertEqual(len(self.client.edits), 1)
        _assert_userbot_action_lines(
            self, self.client.edits[0]["text"],
            self.client.edits[0]["kwargs"])

    def test_userbot_media_reply_carries_derived_buttons(self):
        """A media-headed control reply carries its derived strip in
        the photo's caption as action lines (old code: send_media
        takes no buttons at all, so the funnel refuses the media
        head and the photo never goes out with buttons)."""
        self._track_ub()
        reply = actionable(STATUS_TEXT, [],
                           media={"path": self._tiny_png(),
                                  "kind": "image"})
        self.rt._send_control_reply(_msg(self.ub_chat, "/status"),
                                    reply, command_kind="status")
        self.assertEqual(len(self.client.files), 1,
                         "media head never went out")
        _assert_userbot_action_lines(
            self, self.client.files[0]["caption"],
            self.client.files[0]["kwargs"])

    def test_userbot_tap_on_derived_button_routes_as_command(self):
        """Guard: a tap on a derived button re-enters as /<data> and
        records the tap as the origin (the interaction path)."""
        delivered: list = []
        event = _FakeCallbackEvent(b"power status", UB_CHAT_ID)
        asyncio.run(self.ub._handle_callback_query(
            event, delivered.append))
        self.assertEqual(len(delivered), 1)
        self.assertEqual(delivered[0].text, "/power status")
        self.assertEqual(self.ub._fresh_origin(self.ub_chat),
                         "/power status")

    # ── WhatsApp fresh sends ─────────────────────────────────────────

    def test_whatsapp_fresh_reply_carries_derived_buttons_untracked(self):
        """No tracked origin: the bridge send request must still carry
        the derived strip (old code: request has no buttons key)."""
        self.rt._send_control_reply(_msg(self.wa_chat, "/status"),
                                    STATUS_TEXT, command_kind="status")
        sends = [r for r in self.wa_requests if r.get("cmd") == "send"]
        self.assertEqual(len(sends), 1)
        self.assertEqual(sends[0].get("buttons"), STATUS_STRIP_WA)

    def test_whatsapp_fresh_reply_carries_derived_buttons_tracked(self):
        """Guard: the tracked-origin path that already worked."""
        self._track_wa()
        self.rt._send_control_reply(_msg(self.wa_chat, "/status"),
                                    STATUS_TEXT, command_kind="status")
        sends = [r for r in self.wa_requests if r.get("cmd") == "send"]
        self.assertEqual(len(sends), 1)
        self.assertEqual(sends[0].get("buttons"), STATUS_STRIP_WA)

    # ── WhatsApp edit + media ────────────────────────────────────────

    def test_whatsapp_working_message_edit_carries_derived_buttons(self):
        """The working-message edit — the path most control replies
        take — must carry the derived strip (old code: the bridge
        edit request carries buttons=None; a text-only edit)."""
        self._track_wa()
        msg = _msg(self.wa_chat, "/status")
        state = self._arm_progress(msg)
        state["message_id"] = "wamid.99"
        msg.meta["command_progress_id"] = "wamid.99"
        self.rt._send_control_reply(msg, STATUS_TEXT,
                                    command_kind="status")
        self.assertTrue(self.wa._live_edit.flush(timeout=5),
                        "live-edit queue did not drain")
        edits = [r for r in self.wa_requests if r.get("cmd") == "edit"]
        self.assertEqual(len(edits), 1)
        self.assertEqual(edits[0].get("buttons"), STATUS_STRIP_WA)

    def test_whatsapp_media_reply_carries_derived_buttons(self):
        """A media-headed control reply carries its derived strip
        (old code: send_media never derives, the photo goes out
        bare)."""
        self._track_wa()
        reply = actionable(STATUS_TEXT, [],
                           media={"path": self._tiny_png(),
                                  "kind": "image"})
        self.rt._send_control_reply(_msg(self.wa_chat, "/status"),
                                    reply, command_kind="status")
        media = [r for r in self.wa_requests
                 if r.get("cmd") == "send_media"]
        self.assertEqual(len(media), 1, "media head never went out")
        self.assertEqual(media[0].get("buttons"), STATUS_STRIP_WA)


if __name__ == "__main__":
    unittest.main()
