"""Wave 18 — WhatsApp self-chat /help no-reply root fix.

Live report (Stephanie, parity law: Telegram work must not leave
WhatsApp behind): /help typed in the WhatsApp self-chat earned
total silence. The canonical own_message self-chat shape already
worked; the drop points were the OTHER fromMe shapes the same
typing arrives in, each reproduced synthetically before the fix:

* ``message``-branch fromMe (key.fromMe) with a device/@c.us
  sender form — exact-string own recognition missed it, so the
  turn carried no owner stamps at all (stranger DM).
* LID self-chat through the message branch — from_owner only,
  never self_chat; plain conversation was not first-class.
* An empty status payload (closed/reconnecting) clobbered the
  learned user_jid/user_lid, so the next self-chat message fell
  to persist-only.
* A LID self-chat whose LID status never reported stayed
  unrecognised even though the own_message sender WAS the chat
  peer — proof the adapter ignored.
* Devon's own reply echo through the message branch was never
  checked against sent ids, so a command-shaped echo
  re-dispatched as an owner command (reply loop); the
  dispatch-time content mark now covers ack-race/lost-ack plain
  echoes, and never claims command-shaped text.
* The redelivery dedupe keyed bare message ids, so an unrelated
  chat's message with a colliding stanza id ate the self-chat
  /help whole.
* The account's own status text promoted to owner_command and
  would have been answered to status@broadcast.
* Node bridge: fresh own messages syncing from the phone ride
  'append' upserts, which the bridge dropped whole; its
  own_message payload also lacked from/key/media (Go parity).
* Gateway: the own-system-notification filter could eat an
  owner slash command (ledger fingerprint / banner shape), and
  a brain error on an owner command was log-only silence.

The law pinned here: owner self-chat is first-class on every
fromMe shape, exactly once, no reply loop, bot/system
notifications still ignored, and no silent no-reply — every
persist-only own message names its reason.
"""
from __future__ import annotations

import time
from pathlib import Path

from nomorals.social.chat.base import ChatKind, ChatMessage, ChatRef
from nomorals.social.chat.gateway import ChatGateway
from nomorals.social.chat.local import LocalAdapter
from nomorals.social.chat.whatsapp import WhatsAppAdapter

OWNER = "2348012345678@s.whatsapp.net"
OWNER_DEVICE = "2348012345678:4@c.us"
LID = "105382746195847@lid"
OTHER = "2348099999999@s.whatsapp.net"
GROUP = "120363123456789@g.us"
REPO = Path(__file__).resolve().parent.parent


def _now_ms() -> int:
    return int(time.time() * 1000)


def _adapter(tmp_path, *, status=True, lid=LID):
    adapter = WhatsAppAdapter(
        media_dir=str(tmp_path / "media"),
        outbox_dir=str(tmp_path / "outbox"))
    msgs: list = []
    if status:
        adapter._dispatch(
            {"type": "status", "state": "open", "user": OWNER,
             "lid": lid}, msgs.append)
    return adapter, msgs


def _own(chat_id, *, kind="dm", text="/help", mid="m1",
         sender=None, alt=""):
    event = {"type": "own_message", "id": mid,
             "chat": {"id": chat_id, "kind": kind, "title": ""},
             "text": text, "ts": _now_ms()}
    if sender is not None:
        event["from"] = {"id": sender, "name": "Stephanie"}
        if alt:
            event["from"]["alt"] = alt
    return event


def _msg(chat_id, *, kind="dm", text="/help", mid="m1",
         sender=OWNER, alt="", from_me=True):
    event = {"type": "message", "id": mid,
             "chat": {"id": chat_id, "kind": kind, "title": ""},
             "from": {"id": sender, "name": "Stephanie"},
             "key": {"remoteJid": chat_id, "id": mid,
                     "fromMe": from_me},
             "text": text, "ts": _now_ms()}
    if alt:
        event["from"]["alt"] = alt
    if kind == "group":
        event["key"]["participant"] = sender
    return event


# ── fromMe /help, every shape ────────────────────────────────────

def test_own_message_self_chat_help_is_owner_turn(tmp_path):
    adapter, msgs = _adapter(tmp_path)
    adapter._dispatch(_own(OWNER, sender=OWNER), msgs.append)
    assert len(msgs) == 1
    assert msgs[0].incoming is True
    assert msgs[0].meta.get("self_chat") is True
    assert msgs[0].meta.get("from_owner") is True
    assert "own_message" not in msgs[0].meta
    assert "stale_replay" not in msgs[0].meta


def test_message_branch_fromme_self_chat_device_form(tmp_path):
    """The reproduced drop: key.fromMe + device/@c.us sender used
    to carry NO owner stamps (stranger DM)."""
    adapter, msgs = _adapter(tmp_path)
    adapter._dispatch(
        _msg(OWNER, sender=OWNER_DEVICE), msgs.append)
    assert len(msgs) == 1
    assert msgs[0].incoming is True
    assert msgs[0].meta.get("self_chat") is True
    assert msgs[0].meta.get("from_owner") is True


def test_message_branch_fromme_lid_self_chat_plain_text(tmp_path):
    """Plain conversation in the LID self-chat is first-class,
    not commands only."""
    adapter, msgs = _adapter(tmp_path)
    adapter._dispatch(
        _msg(LID, text="hello devon", sender=OWNER), msgs.append)
    assert len(msgs) == 1
    assert msgs[0].incoming is True
    assert msgs[0].meta.get("self_chat") is True


def test_empty_status_does_not_clobber_identity(tmp_path):
    adapter, msgs = _adapter(tmp_path)
    adapter._dispatch(
        {"type": "status", "state": "closed", "user": "",
         "lid": ""}, msgs.append)
    assert adapter.user_jid == OWNER
    assert adapter.user_lid == LID
    adapter._dispatch(
        _own(OWNER, text="hello devon", sender=OWNER), msgs.append)
    assert msgs[-1].incoming is True
    assert msgs[-1].meta.get("self_chat") is True


def test_lid_self_chat_proven_by_sender_when_lid_unreported(tmp_path):
    """Status never reported a LID, but the own_message sender IS
    the chat peer: that chat can only be Message-yourself. The
    identity is learned for the rest of the session."""
    adapter, msgs = _adapter(tmp_path, lid="")
    assert adapter.user_lid == ""
    adapter._dispatch(
        _own(LID, text="hello devon", sender=LID), msgs.append)
    assert len(msgs) == 1
    assert msgs[0].incoming is True
    assert msgs[0].meta.get("self_chat") is True
    assert adapter.user_lid == LID


def test_self_chat_before_any_status_event(tmp_path):
    adapter, msgs = _adapter(tmp_path, status=False)
    adapter._dispatch(_own(OWNER, sender=OWNER), msgs.append)
    assert len(msgs) == 1
    assert msgs[0].incoming is True
    assert msgs[0].meta.get("self_chat") is True
    assert msgs[0].sender_id == OWNER
    assert adapter.user_jid == OWNER


def test_stranger_dm_sender_equals_chat_is_not_self_chat(tmp_path):
    """Negative control: without fromMe provenance, sender==chat
    is an ordinary DM and proves nothing."""
    adapter, msgs = _adapter(tmp_path)
    adapter._dispatch(
        _msg(OTHER, sender=OTHER, from_me=False), msgs.append)
    assert len(msgs) == 1
    assert "self_chat" not in msgs[0].meta
    assert "from_owner" not in msgs[0].meta
    assert "owner_command" not in msgs[0].meta


def test_self_chat_media_rides_the_turn(tmp_path):
    adapter, msgs = _adapter(tmp_path)
    event = _own(OWNER, text="", sender=OWNER)
    event["media"] = [{"path": "/tmp/pic.jpg", "mime": "image/jpeg",
                       "kind": "image"}]
    adapter._dispatch(event, msgs.append)
    assert len(msgs) == 1
    assert msgs[0].incoming is True
    assert [m.path for m in msgs[0].media] == ["/tmp/pic.jpg"]


# ── own-reply loop prevention ────────────────────────────────────

def _send_as_devon(adapter, chat_id, text, message_id):
    adapter.connected.set()
    adapter._send_cmd_raw = lambda cmd, timeout=25.0: {
        "ok": True, "message_id": message_id}
    chat = ChatRef(platform="whatsapp", chat_id=chat_id,
                   kind=ChatKind.DM, peer=chat_id)
    result = adapter.send(chat, text)
    assert result.ok


def test_own_reply_echo_acked_id_persist_only_both_branches(tmp_path):
    adapter, msgs = _adapter(tmp_path)
    _send_as_devon(adapter, OWNER, "the help menu", "ECHO-1")
    # Echo through own_message…
    adapter._dispatch(
        _own(OWNER, text="the help menu", mid="ECHO-1",
             sender=OWNER), msgs.append)
    assert msgs[-1].incoming is False
    assert msgs[-1].meta.get("own_reply") is True
    assert msgs[-1].meta.get("own_ignored_reason") == \
        "own_reply_echo"
    # …and the same echo through the message branch (fresh id
    # space per branch is not assumed: use a second acked send).
    _send_as_devon(adapter, OWNER, "/ping", "ECHO-2")
    adapter._dispatch(
        _msg(OWNER, text="/ping", mid="ECHO-2"), msgs.append)
    assert msgs[-1].incoming is False
    assert msgs[-1].meta.get("own_reply") is True
    assert "owner_command" not in msgs[-1].meta
    assert "self_chat" not in msgs[-1].meta


def test_own_reply_echo_content_mark_without_ack_id(tmp_path):
    """Ack lost / echo raced the ack: the dispatch-time content
    mark still recognises Devon's plain reply echo."""
    adapter, msgs = _adapter(tmp_path)
    _send_as_devon(adapter, OWNER, "here is your answer", "ECHO-3")
    adapter._dispatch(
        _own(OWNER, text="here is your answer", mid="UNACKED-9",
             sender=OWNER), msgs.append)
    assert msgs[-1].incoming is False
    assert msgs[-1].meta.get("own_reply") is True


def test_owner_help_never_eaten_by_content_mark(tmp_path):
    """Even if Devon once sent the literal words /help, the owner
    typing /help is a command, never a guessed echo."""
    adapter, msgs = _adapter(tmp_path)
    _send_as_devon(adapter, OWNER, "/help", "ECHO-4")
    adapter._dispatch(
        _own(OWNER, text="/help", mid="OWNER-1", sender=OWNER),
        msgs.append)
    assert msgs[-1].incoming is True
    assert msgs[-1].meta.get("self_chat") is True


# ── exactly once ─────────────────────────────────────────────────

def test_duplicate_delivery_own_then_message_one_turn(tmp_path):
    adapter, msgs = _adapter(tmp_path)
    adapter._dispatch(_own(OWNER, mid="dup1", sender=OWNER),
                      msgs.append)
    adapter._dispatch(_msg(OWNER, mid="dup1"), msgs.append)
    assert len(msgs) == 1
    assert msgs[0].meta.get("self_chat") is True


def test_duplicate_delivery_message_then_own_one_turn(tmp_path):
    adapter, msgs = _adapter(tmp_path)
    adapter._dispatch(_msg(OWNER, mid="dup2"), msgs.append)
    adapter._dispatch(_own(OWNER, mid="dup2", sender=OWNER),
                      msgs.append)
    assert len(msgs) == 1
    assert msgs[0].meta.get("self_chat") is True


def test_duplicate_self_chat_across_addressing_forms(tmp_path):
    """Same self-chat message under phone JID and LID forms still
    dedupes exactly once."""
    adapter, msgs = _adapter(tmp_path)
    adapter._dispatch(_own(OWNER, mid="dup3", sender=OWNER),
                      msgs.append)
    adapter._dispatch(_own(LID, mid="dup3", sender=LID),
                      msgs.append)
    assert len(msgs) == 1


def test_id_collision_across_chats_eats_nothing(tmp_path):
    """Stanza ids are chat-scoped: a group message must not eat
    the self-chat /help that happens to share its id."""
    adapter, msgs = _adapter(tmp_path)
    adapter._dispatch(
        _msg(GROUP, kind="group", text="hi", mid="same",
             sender=OTHER, from_me=False), msgs.append)
    adapter._dispatch(_own(OWNER, mid="same", sender=OWNER),
                      msgs.append)
    assert len(msgs) == 2
    assert msgs[1].incoming is True
    assert msgs[1].meta.get("self_chat") is True


# ── DM / group / status / channel audit ──────────────────────────

def test_group_fromme_message_branch_device_form(tmp_path):
    adapter, msgs = _adapter(tmp_path)
    adapter._dispatch(
        _msg(GROUP, kind="group", sender=OWNER_DEVICE),
        msgs.append)
    assert len(msgs) == 1
    assert msgs[0].incoming is True
    assert msgs[0].meta.get("from_owner") is True
    assert msgs[0].meta.get("owner_command") is True
    assert "self_chat" not in msgs[0].meta


def test_group_own_plain_text_persist_only_with_reason(tmp_path):
    adapter, msgs = _adapter(tmp_path)
    adapter._dispatch(
        _own(GROUP, kind="group", text="gm all", sender=OWNER),
        msgs.append)
    assert msgs[0].incoming is False
    assert msgs[0].meta.get("own_ignored_reason") == \
        "plain_own_text"


def test_third_party_dm_own_command_promotes_plain_does_not(tmp_path):
    adapter, msgs = _adapter(tmp_path)
    adapter._dispatch(_own(OTHER, mid="d1", sender=OWNER),
                      msgs.append)
    assert msgs[-1].incoming is True
    assert msgs[-1].meta.get("owner_command") is True
    assert "self_chat" not in msgs[-1].meta
    adapter._dispatch(
        _own(OTHER, text="hi there", mid="d2", sender=OWNER),
        msgs.append)
    assert msgs[-1].incoming is False
    assert msgs[-1].meta.get("own_ignored_reason") == \
        "plain_own_text"
    adapter._dispatch(
        _own(OTHER, text="/notacommand", mid="d3", sender=OWNER),
        msgs.append)
    assert msgs[-1].incoming is False
    assert msgs[-1].meta.get("own_ignored_reason") == \
        "unknown_command"


def test_own_status_command_never_dispatches(tmp_path):
    """A status is never a command seat, on either branch."""
    adapter, msgs = _adapter(tmp_path)
    adapter._dispatch(
        _own("status@broadcast", mid="s1", sender=OWNER),
        msgs.append)
    assert msgs[-1].incoming is False
    assert "owner_command" not in msgs[-1].meta
    assert msgs[-1].meta.get("own_ignored_reason") == \
        "status_broadcast"
    adapter._dispatch(
        _msg("status@broadcast", mid="s2"), msgs.append)
    assert msgs[-1].incoming is False
    assert "owner_command" not in msgs[-1].meta
    assert msgs[-1].meta.get("own_ignored_reason") == \
        "status_broadcast"


def test_own_channel_command_never_dispatches(tmp_path):
    adapter, msgs = _adapter(tmp_path)
    adapter._dispatch(
        _own("120363999@newsletter", kind="channel", sender=OWNER),
        msgs.append)
    assert msgs[-1].incoming is False
    assert "owner_command" not in msgs[-1].meta
    assert msgs[-1].meta.get("own_ignored_reason") == "channel"


# ── gateway: no silent no-reply ──────────────────────────────────

def _gateway():
    gw = ChatGateway({"local": LocalAdapter()}, db=None)
    seen: list = []
    gw._inbound = seen.append
    return gw, seen


def _self_chat_turn(text="/help", mid="g1"):
    msg = ChatMessage(
        chat=ChatRef(platform="whatsapp", chat_id=OWNER,
                     kind=ChatKind.DM, peer=OWNER),
        incoming=True, text=text, sender="Stephanie",
        sender_id=OWNER, message_id=mid, ts=time.time())
    msg.meta["from_owner"] = True
    msg.meta["self_chat"] = True
    return msg


def test_gateway_owner_command_survives_ledger_fingerprint():
    gw, seen = _gateway()
    # Devon provably sent this exact content before (menu line /
    # echoed command): the fingerprint alone must not eat the
    # owner's explicit summons.
    gw.notification_ledger.claim_outbound(
        scope="owner", text="/help", surface="whatsapp")
    msg = _self_chat_turn()
    gw._on_inbound(msg)
    assert seen == [msg]
    assert msg.meta.get("is_owner") is True


def test_gateway_plain_system_banner_self_chat_still_ignored():
    """Bot/system notifications stay ignored: plain banner text
    in the self-chat is the notification-echo shape."""
    gw, seen = _gateway()
    msg = _self_chat_turn(
        text="🔔 **Heads up**\nclaimed 50 sparks", mid="g2")
    gw._on_inbound(msg)
    assert seen == []
    assert gw.stats["own_system_notifications_ignored"] == 1


def test_gateway_brain_error_on_owner_command_acks():
    gw, _seen = _gateway()
    acks: list = []
    gw.send = lambda platform, chat, text, **kw: acks.append(
        (platform, chat.chat_id, text))

    def boom(_msg):
        raise RuntimeError("brain exploded")

    gw._inbound = boom
    gw._on_inbound(_self_chat_turn(mid="g3"))
    assert len(acks) == 1
    assert acks[0][0] == "whatsapp"
    assert acks[0][1] == OWNER
    assert "error" in acks[0][2].lower()


def test_gateway_brain_error_on_stranger_turn_no_ack():
    gw, _seen = _gateway()
    acks: list = []
    gw.send = lambda platform, chat, text, **kw: acks.append(text)
    gw._inbound = lambda _msg: (_ for _ in ()).throw(
        RuntimeError("boom"))
    msg = ChatMessage(
        chat=ChatRef(platform="whatsapp", chat_id=OTHER,
                     kind=ChatKind.DM, peer=OTHER),
        incoming=True, text="hi", sender="Ada", sender_id=OTHER,
        message_id="g4", ts=time.time())
    gw._on_inbound(msg)
    assert acks == []


# ── Node bridge parity pins ──────────────────────────────────────

def test_node_bridge_append_fromme_and_own_payload_parity():
    src = (REPO / "bridge" / "whatsapp-bridge.mjs").read_text(
        encoding="utf-8")
    # Fresh own messages proceed from 'append' upserts.
    assert "ownFresh" in src
    assert "m.key.fromMe" in src
    # own_message carries sender identity + key + media, like Go.
    assert "ownSenderId" in src
    assert "from: { id: ownSenderId" in src
    assert "key: m.key" in src
    assert "media: ownMedia ? [ownMedia] : []" in src


# ── generalization: same class, sibling routes/surfaces ─────────
# Stephanie's standing law: a report is an example of a class, not
# the scope. The shapes below are the same silent-drop / loop
# class on neighbouring routes, hunted proactively.

def test_wa_owner_edit_into_self_chat_command(tmp_path):
    adapter, msgs = _adapter(tmp_path)
    adapter._dispatch(
        {"type": "edit", "id": "e1",
         "chat": {"id": OWNER, "kind": "dm"},
         "from": {"id": OWNER, "name": "Stephanie"},
         "text": "/help", "ts": _now_ms()}, msgs.append)
    assert msgs[-1].incoming is True
    assert msgs[-1].meta.get("edited") is True
    assert msgs[-1].meta.get("self_chat") is True
    assert msgs[-1].meta.get("from_owner") is True


def test_wa_devon_edit_echo_persist_only(tmp_path):
    adapter, msgs = _adapter(tmp_path)
    _send_as_devon(adapter, OWNER, "working on it", "EDIT-1")
    adapter._dispatch(
        {"type": "edit", "id": "EDIT-1",
         "chat": {"id": OWNER, "kind": "dm"},
         "from": {"id": OWNER, "name": "Stephanie"},
         "text": "working on it — done", "ts": _now_ms()},
        msgs.append)
    assert msgs[-1].incoming is False
    assert msgs[-1].meta.get("own_reply") is True


def test_wa_own_status_post_stamped_not_conversation(tmp_path):
    adapter, msgs = _adapter(tmp_path)
    adapter._dispatch(
        {"type": "status_post", "id": "sp1",
         "from": {"id": OWNER, "name": "Stephanie"},
         "text": "my status", "media": [], "ts": _now_ms()},
        msgs.append)
    assert msgs[-1].meta.get("service") == "status_post"
    assert msgs[-1].meta.get("own_message") is True
    assert msgs[-1].meta.get("from_owner") is True


def test_wa_poll_send_echo_marked(tmp_path):
    """Devon posting a poll in the self-chat: acked id registered
    by the generic send-verb path, echo persist-only."""
    adapter, msgs = _adapter(tmp_path)
    adapter.connected.set()
    adapter._send_cmd_raw = lambda cmd, timeout=25.0: {
        "ok": True, "message_id": "POLL-1"}
    chat = ChatRef(platform="whatsapp", chat_id=OWNER,
                   kind=ChatKind.DM, peer=OWNER)
    result = adapter.send_poll(chat, "Lunch?", ["yes", "no"])
    assert result.ok
    adapter._dispatch(
        _own(OWNER, text="Lunch?", mid="POLL-1", sender=OWNER),
        msgs.append)
    assert msgs[-1].incoming is False
    assert msgs[-1].meta.get("own_reply") is True


def test_discord_own_message_verdicts(tmp_path):
    from nomorals.social.chat.discord import DiscordAdapter
    adapter = DiscordAdapter(
        token="x", media_dir=str(tmp_path / "media"))
    # Self-DM: first-class, plain text too.
    v = adapter._own_message_verdict(
        message_id="1", text="hello", kind=ChatKind.DM,
        is_self_dm=True)
    assert v["incoming"] is True and v["self_chat"] is True
    # Command in a channel/DM: owner turn.
    v = adapter._own_message_verdict(
        message_id="2", text="/help", kind=ChatKind.GROUP,
        is_self_dm=False)
    assert v["incoming"] is True and v["owner_command"] is True
    # Plain own conversation: persist-only with reason.
    v = adapter._own_message_verdict(
        message_id="3", text="gm all", kind=ChatKind.GROUP,
        is_self_dm=False)
    assert v["incoming"] is False
    assert v["own_ignored_reason"] == "plain_own_text"
    # Devon's own acked send echo: never a turn.
    adapter._note_sent_id("4")
    v = adapter._own_message_verdict(
        message_id="4", text="/help", kind=ChatKind.DM,
        is_self_dm=True)
    assert v["incoming"] is False and v["own_reply"] is True


def test_gateway_owner_slash_any_surface_survives_ledger():
    """Telegram bot DM / Discord DM owner command: same summons,
    same protection, no WhatsApp stamps required."""
    gw, seen = _gateway()
    gw.notification_ledger.claim_outbound(
        scope="owner", text="/help", surface="telegram")
    msg = ChatMessage(
        chat=ChatRef(platform="telegram-bot", chat_id="777",
                     kind=ChatKind.DM, peer="777"),
        incoming=True, text="/help", sender="Stephanie",
        sender_id="777", message_id="t1", ts=time.time())
    gw.owner_sender_ids = {"777"}
    gw._on_inbound(msg)
    assert seen == [msg]


def test_gateway_brain_error_owner_dm_plain_text_acks():
    gw, _seen = _gateway()
    acks: list = []
    gw.send = lambda platform, chat, text, **kw: acks.append(text)
    gw._inbound = lambda _msg: (_ for _ in ()).throw(
        RuntimeError("boom"))
    msg = _self_chat_turn(text="are you there", mid="g5")
    gw._on_inbound(msg)
    assert len(acks) == 1
