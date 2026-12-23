"""Wave 23: parity room-lane contract root-fix.

Wave 21 wired a room sender into the runtime parity funnel, so
``handle_control`` self-delivered plain text via ``gateway.send``
and returned ``""`` — or, on a non-delivering gateway, replaced
the reply with a held-parts notice. 48 suite failures + the
WhatsApp menu session frame (expf1) were that one contract break:
every ``handle_control`` caller delivers the return value itself,
and the production caller (``_run_control_command`` ->
``_send_control_reply``) is the one lane that renders
buttons/actionable payloads, replaces progress, honors the answer
claim, and lets the gateway split long answers.

Contract pinned here:
* the runtime funnel does not self-deliver; ``handle_control``
  returns the reply (actionable intact), caller sends it once;
* a non-delivering gateway never loses reply text;
* the dispatcher's explicit room lane (for callers that do NOT
  send the return value) still delivers exactly once, never
  flattens an actionable, and returns the full reply when a
  definitive failure landed nothing — only partial/uncertain
  delivery holds parts instead of re-returning text that would
  double-send;
* lossless chunking stays real: dispatcher parts and the gateway
  split both reconstruct the body exactly, remedy flags honest.
"""

from __future__ import annotations

import re
from types import SimpleNamespace

from nomorals.agents.partner.runtime import PartnerRuntime
from nomorals.social.chat.base import ChatKind, ChatRef, SendResult
from nomorals.social.chat.gateway import ChatGateway
from nomorals.social.chat.parity import DispatchContext, ParityDispatcher
from nomorals.storage.db import Database


def ctx(surface="discord", **kw):
    kw.setdefault("tenant_id", "t")
    kw.setdefault("chat_id", "g")
    kw.setdefault("user_id", "owner")
    kw.setdefault("is_owner", True)
    return DispatchContext(surface, **kw)


LONG = "\n".join(f"entry {i} " + "x" * 90 for i in range(60))


def _strip_markers(parts):
    # Parity parts carry a "(i/n) " prefix; gateway chunks a
    # " (i/n)" suffix. Either way the body reconstructs exactly.
    return "".join(
        re.sub(r" \(\d+/\d+\)$", "",
               re.sub(r"^\(\d+/\d+\) ", "", p)) for p in parts)


# ── dispatcher room lane: never lose the reply ─────────────────────


def test_non_delivering_room_sender_returns_full_reply():
    attempts = []
    d = ParityDispatcher(
        lambda t, c: "the full answer",
        room_sender=lambda c, text, key: attempts.append(text) or False)
    out = d.handle("/help", ctx(message_id="m1"))
    assert out.reply == "the full answer"  # never the held notice
    assert not out.delivered_room and not out.remedy_applied
    assert "nothing landed" in out.detail
    assert attempts == ["the full answer"]


def test_non_delivering_room_sender_long_reply_lossless_parts():
    attempts = []
    d = ParityDispatcher(
        lambda t, c: LONG,
        room_sender=lambda c, text, key: attempts.append(text) or False)
    out = d.handle("/help", ctx(message_id="m1"))
    assert out.reply == LONG
    assert len(out.parts) > 1 and _strip_markers(out.parts) == LONG
    assert out.remedy_kind == "lossless_chunking"
    assert not out.remedy_applied  # computed, not delivered: honest
    assert len(attempts) == 1  # stop at the hole, no part jumping


def test_delivering_room_sender_single_delivery():
    sent = []
    d = ParityDispatcher(
        lambda t, c: "the full answer",
        room_sender=lambda c, text, key: sent.append(text) or True)
    out = d.handle("/help", ctx(message_id="m1"))
    assert sent == ["the full answer"]
    assert out.delivered_room and out.reply == ""


def test_actionable_reply_never_flattened_by_room_sender():
    sent = []
    reply = SimpleNamespace(
        text="menu frame", buttons=[[("Games", "list games")]],
        session="menu")
    d = ParityDispatcher(
        lambda t, c: reply,
        room_sender=lambda c, text, key: sent.append(text) or True)
    out = d.handle("/menu", ctx("whatsapp-dm", message_id="m1"))
    assert out.reply is reply  # buttons + session intact
    assert out.reply.buttons and out.reply.session == "menu"
    assert sent == [] and not out.delivered_room
    assert "actionable reply preserved" in out.detail


def test_uncertain_room_delivery_holds_instead_of_resending():
    # Ambiguity parks: the part may have landed, so the full text
    # must NOT come back for a caller re-send (exactly-once).
    def boom(c, text, key):
        raise RuntimeError("transport died mid-send")

    d = ParityDispatcher(lambda t, c: LONG, room_sender=boom)
    out = d.handle("/help", ctx(message_id="m1"))
    assert not out.delivered_room
    assert "held, not dropped" in out.text
    assert out.parts and _strip_markers(out.parts) == LONG


def test_no_room_sender_parts_lossless_reply_intact():
    # The runtime funnel's shape: caller delivers outcome.reply.
    d = ParityDispatcher(lambda t, c: LONG)
    out = d.handle("/help", ctx())
    assert out.reply == LONG
    assert len(out.parts) > 1 and _strip_markers(out.parts) == LONG
    assert out.remedy_kind == "lossless_chunking"
    assert not out.remedy_applied


# ── caller path: gateway split is the lossless chunking ────────────


def test_gateway_split_long_reply_lossless():
    sent = []

    class _Adapter:
        platform = "discord"

        def send(self, chat, text, **kwargs):
            sent.append(text)
            return SendResult(ok=True, platform="discord",
                              message_id=str(len(sent)))

    gateway = ChatGateway({"discord": _Adapter()})
    result = gateway.send(
        "discord",
        ChatRef(platform="discord", chat_id="g", kind=ChatKind.GROUP),
        LONG)
    assert result.ok and len(sent) > 1
    assert all(len(part) <= 2000 for part in sent)
    assert _strip_markers(sent) == LONG


# ── runtime funnel: return-the-reply, single caller delivery ───────


def _whatsapp_runtime(*, delivering=True):
    rt = PartnerRuntime.__new__(PartnerRuntime)
    db = Database(":memory:")
    db.migrate()
    rt.context = SimpleNamespace(db=db)
    chat = ChatRef(platform="whatsapp", chat_id="42", kind=ChatKind.DM)
    rt._owner_chats = {chat.key}

    class _Gateway:
        def __init__(self):
            self.adapters = {"whatsapp": SimpleNamespace(edits=[])}
            self.sends = []

        def send(self, platform_, chat_, text, **kwargs):
            self.sends.append(SimpleNamespace(
                platform=platform_, chat=chat_, text=text,
                kwargs=kwargs))
            return SendResult(ok=delivering, platform=platform_,
                              message_id="101")

    rt.gateway = _Gateway()
    rt._typing_for = lambda chat_, text: None
    return rt, chat


def _msg(chat, text):
    return SimpleNamespace(chat=chat, text=text, meta={},
                           sender="owner")


def test_handle_control_returns_actionable_without_self_delivery():
    rt, chat = _whatsapp_runtime()
    reply = rt.handle_control("/menu", chat.key,
                              message=_msg(chat, "/menu"))
    assert getattr(reply, "session", "") == "menu"
    assert getattr(reply, "buttons", None)
    assert rt.gateway.sends == []  # funnel never self-delivers
    # The production caller lane sends it exactly once, buttons on.
    rt._send_control_reply(_msg(chat, "/menu"), reply,
                           command_kind="menu")
    assert len(rt.gateway.sends) == 1
    assert rt.gateway.sends[0].kwargs.get("buttons")


def test_handle_control_non_delivering_gateway_keeps_reply():
    rt, chat = _whatsapp_runtime(delivering=False)
    reply = rt.handle_control("/menu", chat.key,
                              message=_msg(chat, "/menu"))
    assert getattr(reply, "session", "") == "menu"
    assert getattr(reply, "buttons", None)
    assert "couldn't be delivered" not in str(reply.text)
    assert rt.gateway.sends == []
