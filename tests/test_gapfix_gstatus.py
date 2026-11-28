"""Gapfix 172 — /gstatus: post a WhatsApp GROUP status.

The follow-up the statusview ship (223d2cc6) left out: group
statuses (groupStatusMessageV2, the purple-ring status) were
out of scope there. This lane IS that follow-up.

Reference: the owner's shared Baileys script (2026-11-27) —
generateWAMessageFromContent + the groupStatusMessageV2
envelope, relayed to the group JID. The script text itself
was not found in any file on this box (workspace-wide grep
found only the survey's discussion of it and the bridge's
own generateWAMessageFromContent uses), so the shape is
built from the survey shape (~/workspace/
statusview-react-survey/SURVEY.md §1.4) and verified against
the live Baileys source: canonical generateWAMessageContent
has NO groupStatusMessage branch (it would fall through to
media preparation and throw), so the envelope is hand-built
— and against the WAProto itself (local whatsmeow copy):
Message.groupStatusMessageV2 is field 103, a
FutureProofMessage{ message } — the same wrapper
viewOnceMessageV2 uses — and Baileys' normalizeMessageContent
unwraps it, so the stanza type and mediatype descend into
the inner content. The audience IS the group: relayMessage /
SendMessage to the @g.us JID encrypts with the group's
sender key to every member — no per-person list rides the
wire, and no alt-JID form is ever substituted for the
destination (the group JID is the destination, whatever
alternate form the poster or any member carries — that is
the statusview fix's poster_alt_id lesson, applied here by
never letting a participant id near the destination).

Per-engine honesty, both grounded in the libraries and
verified live against the pinned copies: the Go rung sends
TEXT only — whatsmeow's getTypeFromMessage /
getMediaTypeFromMessage do NOT descend into
GroupStatusMessageV2, so a media group status there would go
out as a text-typed stanza with no mediatype (a pairing no
real client sends, silently dropped) and is refused instead.
The Baileys rung refuses EVERYTHING on the pinned 6.7.24 —
its WAProto carries groupStatusMessage (V1, field 96) but NO
groupStatusMessageV2 (field 103): a V2 probe envelope encodes
to ZERO bytes, a silent fake send, and its
normalizeMessageContent does not unwrap the envelope either
(canonical generateWAMessageContent has no groupStatusMessage
branch at all — the fork shape throws). So the Baileys case
PROBES at runtime (encode the envelope: non-empty bytes
means the field is live; normalize the envelope: an inner
result means typing descends) and refuses honestly when the
probes fail, naming the Go engine and the Baileys upgrade
that would carry the field — never a version string, so a
future Baileys that carries the field just works. Media group
statuses are refused on both engines today, each naming its
reason. The Go engine is the default launch rung, so text
/gstatus works on the owner's box as it stands.

Everything is faked at the adapter/bridge seam, like the
presence suites: the verbs' wire shapes are pinned here,
the bridges' own implementations are pinned by source
shape, and the command is driven through the real chatops
handler on the walive bare-runtime harness.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from nomorals.social.pairing import AccountRecord

_REPO = Path(__file__).resolve().parent.parent

GROUP_JID = "120363025000000@g.us"
OTHER_GROUP_JID = "120363025000001@g.us"


# ── 1. the WhatsApp adapter's group_status_send verb ───────────────

def _wa_adapter_capturing(verdict=None):
    from nomorals.social.chat.whatsapp import WhatsAppAdapter

    adapter = WhatsAppAdapter(outbox_enabled=False)
    adapter.connected.set()
    sent = []

    def fake_send_cmd(cmd, *, timeout=25.0):
        sent.append(dict(cmd))
        return verdict or {"ok": True, "message_id": "GSTATUS1"}

    adapter._send_cmd = fake_send_cmd
    return adapter, sent


def test_whatsapp_adapter_send_group_status_text_shape():
    adapter, sent = _wa_adapter_capturing()
    res = adapter.send_group_status(GROUP_JID, "hello group")
    assert res["ok"] is True
    assert sent == [{"cmd": "group_status_send",
                     "group": GROUP_JID, "text": "hello group",
                     "path": "", "caption": ""}]


def test_whatsapp_adapter_send_group_status_media_shape():
    adapter, sent = _wa_adapter_capturing()
    res = adapter.send_group_status(
        GROUP_JID, "day one", media_path="/tmp/shot.jpg",
        caption="day one")
    assert res["ok"] is True
    assert sent[0]["cmd"] == "group_status_send"
    assert sent[0]["group"] == GROUP_JID
    assert sent[0]["path"] == "/tmp/shot.jpg"
    assert sent[0]["caption"] == "day one"


def test_whatsapp_adapter_send_group_status_no_audience_list():
    # The audience IS the group: the relay encrypts to every
    # member. A per-person list would be silently ignored by
    # the relay — so none rides the wire, and no participant
    # JID form (LID vs phone) is ever substituted for the
    # destination.
    adapter, sent = _wa_adapter_capturing()
    adapter.send_group_status(GROUP_JID, "hello group")
    assert "audience" not in sent[0]


def test_whatsapp_adapter_send_group_status_dm_refuses():
    # A DM JID is not a group — the post would land as an
    # ordinary message, never a group status. Refuse, never
    # misroute.
    adapter, sent = _wa_adapter_capturing()
    res = adapter.send_group_status("2348012345678@s.whatsapp.net",
                                    "hello")
    assert res["ok"] is False
    assert "group" in res["error"]
    assert sent == []


def test_whatsapp_adapter_send_group_status_lid_refuses():
    adapter, sent = _wa_adapter_capturing()
    res = adapter.send_group_status("277249332879413@lid", "hello")
    assert res["ok"] is False
    assert sent == []


def test_whatsapp_adapter_send_group_status_empty_refuses():
    adapter, sent = _wa_adapter_capturing()
    res = adapter.send_group_status(GROUP_JID, "")
    assert res["ok"] is False
    assert sent == []


def test_whatsapp_adapter_send_group_status_disconnected():
    from nomorals.social.chat.whatsapp import WhatsAppAdapter

    adapter = WhatsAppAdapter(outbox_enabled=False)
    res = adapter.send_group_status(GROUP_JID, "hello")
    assert res["ok"] is False
    assert "not connected" in res["error"]


def test_whatsapp_adapter_group_status_send_is_guarded():
    # A group status PUTS a message on WhatsApp, like
    # status_send — so the Baileys safety guard wraps it.
    from nomorals.social.chat.whatsapp import _GUARD_SEND_CMDS

    assert "group_status_send" in _GUARD_SEND_CMDS


# ── 2. the bridges carry the verb (source pins) ────────────────────

def test_go_bridge_has_group_status_send_text_only():
    messages = (_REPO / "bridge" / "gobridge"
                / "messages.go").read_text(encoding="utf-8")
    assert '"group_status_send"' in messages
    assert "cmdGroupStatusSend" in messages
    # the V2 envelope: FutureProofMessage{ message } (WAProto
    # field 103) around the inner content
    assert "GroupStatusMessageV2" in messages
    assert "FutureProofMessage" in messages
    # media is refused on this engine, honestly: whatsmeow's
    # stanza typing does not descend into the V2 envelope
    assert "types.ParseJID" in messages


def test_node_bridge_has_group_status_send():
    mjs = (_REPO / "bridge"
           / "whatsapp-bridge.mjs").read_text(encoding="utf-8")
    assert "case 'group_status_send'" in mjs
    # the owner's script shape: hand-built V2 envelope,
    # relayed to the group JID (canonical Baileys has no
    # group-status verb — sendMessage would throw)
    assert "groupStatusMessageV2" in mjs
    assert "generateWAMessageFromContent" in mjs
    assert "generateWAMessageContent" in mjs
    assert "relayMessage" in mjs
    # but the send is PROBED, never assumed: the pinned
    # 6.7.24 WAProto has no V2 field (a probe envelope
    # encodes to zero bytes), so the case refuses honestly
    # until a Baileys that carries the field is installed —
    # and media is refused unless the build's typing unwraps
    # the envelope
    assert "normalizeMessageContent" in mjs
    assert "no group-status shape in its protocol definitions" \
        in mjs
    assert "cannot type a media group status" in mjs


# ── 3. /gstatus: the command path ──────────────────────────────────

def _beat_runtime(tmp_path):
    """PartnerRuntime on the walive2 bare harness (mirrors
    test_presence_status_posting): real provision mixin + real
    gateway, supervision sweep stubbed."""
    from types import SimpleNamespace as NS

    from nomorals.agents.partner.runtime import PartnerRuntime
    from nomorals.social.chat.gateway import ChatGateway
    from nomorals.social.chat.local import LocalAdapter

    chat = NS(whatsapp_enabled=True, whatsapp_host="127.0.0.1",
              whatsapp_port=8787, whatsapp_outbox_dir="",
              telegram_api_id="", telegram_api_hash="")
    settings = NS(chat=chat, workspace_dir=str(tmp_path),
                  resolve=lambda rel: Path(tmp_path) / rel)
    rt = PartnerRuntime.__new__(PartnerRuntime)
    rt.settings = settings
    rt.context = NS(settings=settings)
    rt.gateway = ChatGateway({"local": LocalAdapter()}, db=None)
    rt._bump = lambda *a, **k: None
    rt._harvest_play_downloads = lambda *a, **k: None
    rt._drive_webshot_watches = None
    svc = rt._pairing_personal()
    svc["supervision"] = NS(sweep=lambda: None)
    return rt, svc


class FakeWAGroupStatusAdapter:
    def __init__(self, verdict=None, groups=None):
        self.calls: list[dict] = []
        self.verdict = verdict or {"ok": True,
                                   "message_id": "GSTATUS1"}
        self._groups = groups or []

    def send_group_status(self, group, text, *, media_path="",
                          caption=""):
        self.calls.append({"group": group, "text": text,
                           "media_path": media_path,
                           "caption": caption})
        return self.verdict

    def groups(self, limit=100):
        return list(self._groups)


def _command_runtime(tmp_path, adapter, groups=None):
    rt, svc = _beat_runtime(tmp_path)
    registry = svc["registry"]
    rec = registry.upsert(AccountRecord(
        id="whatsapp:2348012345678", platform="whatsapp",
        identity="2348012345678", status="linked",
        created_at=1.0))
    if groups is not None:
        adapter._groups = groups
    rt.gateway.adapters["whatsapp"] = adapter
    return rt, svc, rec


def _group_message(chat_id=GROUP_JID, media=None, meta=None):
    return SimpleNamespace(
        chat=SimpleNamespace(platform="whatsapp",
                             chat_id=chat_id, kind="group",
                             title="Devon"),
        media=media or [], meta=meta or {})


def _dm_message():
    return SimpleNamespace(
        chat=SimpleNamespace(platform="whatsapp",
                             chat_id="2348012345678@s.whatsapp.net",
                             kind="dm", title=""),
        media=[], meta={})


def _media_file(tmp_path, name="pic.jpg"):
    p = tmp_path / name
    p.write_bytes(b"\xff\xd8jpeg")
    return str(p)


def test_gstatus_text_posts_to_current_group_and_journals(
        tmp_path):
    fake = FakeWAGroupStatusAdapter()
    rt, svc, rec = _command_runtime(tmp_path, fake)
    reply = rt._control_chatops(
        "gstatus", "hello group", _group_message())
    assert reply.startswith("posted to the Devon group status")
    assert fake.calls == [{"group": GROUP_JID,
                           "text": "hello group", "media_path": "",
                           "caption": ""}]
    rows = [r for r in svc["personal"].vault.journal(rec.id)
            if r["kind"] == "status_posted"]
    assert len(rows) == 1
    assert rows[0]["source_id"] == "GSTATUS1"
    assert rows[0]["counterpart_id"] == GROUP_JID


def test_gstatus_destination_is_group_jid_not_poster_alt(
        tmp_path):
    # The statusview lesson: a member's alternate JID rides
    # the status path for view/react — but the gstatus
    # DESTINATION is the group JID itself, never any
    # participant's alternate form.
    fake = FakeWAGroupStatusAdapter()
    rt, svc, rec = _command_runtime(tmp_path, fake)
    msg = _group_message(
        meta={"poster_alt_id": "277249332879413@lid"})
    reply = rt._control_chatops("gstatus", "hello", msg)
    assert reply.startswith("posted to the Devon group status")
    assert fake.calls[0]["group"] == GROUP_JID


def test_gstatus_media_from_caption_message(tmp_path):
    fake = FakeWAGroupStatusAdapter()
    rt, svc, rec = _command_runtime(tmp_path, fake)
    src = _media_file(tmp_path, "shot.jpg")
    msg = _group_message(
        media=[SimpleNamespace(path=src, kind="image")])
    reply = rt._control_chatops("gstatus", "day one", msg)
    assert reply.startswith("posted to the Devon group status")
    assert fake.calls[0]["media_path"] == src
    assert fake.calls[0]["caption"] == "day one"


def test_gstatus_media_from_quoted_message(tmp_path):
    fake = FakeWAGroupStatusAdapter()
    rt, svc, rec = _command_runtime(tmp_path, fake)
    src = _media_file(tmp_path, "quoted.jpg")
    msg = _group_message(
        meta={"replied_media_local": {
            "path": src, "kind": "image", "mime": "image/jpeg"}})
    reply = rt._control_chatops("gstatus", "", msg)
    assert reply.startswith("posted to the Devon group status")
    assert fake.calls[0]["media_path"] == src


def test_gstatus_named_group_by_jid_from_dm(tmp_path):
    fake = FakeWAGroupStatusAdapter()
    rt, svc, rec = _command_runtime(tmp_path, fake)
    reply = rt._control_chatops(
        "gstatus", f"to {GROUP_JID} hello there", _dm_message())
    assert reply.startswith("posted to the")
    assert fake.calls[0]["group"] == GROUP_JID
    assert fake.calls[0]["text"] == "hello there"


def test_gstatus_named_group_by_subject_from_dm(tmp_path):
    fake = FakeWAGroupStatusAdapter()
    rt, svc, rec = _command_runtime(
        tmp_path, fake,
        groups=[{"id": GROUP_JID, "subject": "Devon",
                 "size": 20, "is_community": False,
                 "linked_parent": ""},
                {"id": OTHER_GROUP_JID,
                 "subject": "Think Creativity Think Peace",
                 "size": 40, "is_community": False,
                 "linked_parent": ""}])
    reply = rt._control_chatops(
        "gstatus", "to Think Creativity Think Peace hello all",
        _dm_message())
    assert reply.startswith("posted to the")
    assert fake.calls[0]["group"] == OTHER_GROUP_JID
    assert fake.calls[0]["text"] == "hello all"


def test_gstatus_named_group_longest_subject_wins(tmp_path):
    # "Devon" is a prefix of "Devon Fans" — the longest
    # matching subject wins, deterministically.
    fake = FakeWAGroupStatusAdapter()
    rt, svc, rec = _command_runtime(
        tmp_path, fake,
        groups=[{"id": GROUP_JID, "subject": "Devon",
                 "size": 20, "is_community": False,
                 "linked_parent": ""},
                {"id": OTHER_GROUP_JID, "subject": "Devon Fans",
                 "size": 12, "is_community": False,
                 "linked_parent": ""}])
    reply = rt._control_chatops(
        "gstatus", "to Devon Fans big news", _dm_message())
    assert reply.startswith("posted to the Devon Fans group status")
    assert fake.calls[0]["group"] == OTHER_GROUP_JID
    assert fake.calls[0]["text"] == "big news"


def test_gstatus_unknown_named_group_refuses(tmp_path):
    fake = FakeWAGroupStatusAdapter()
    rt, svc, rec = _command_runtime(
        tmp_path, fake,
        groups=[{"id": GROUP_JID, "subject": "Devon",
                 "size": 20, "is_community": False,
                 "linked_parent": ""}])
    reply = rt._control_chatops(
        "gstatus", "to Nowhere Group hello", _dm_message())
    assert "no group" in reply
    assert fake.calls == []


def test_gstatus_dm_without_target_says_how(tmp_path):
    fake = FakeWAGroupStatusAdapter()
    rt, svc, rec = _command_runtime(tmp_path, fake)
    reply = rt._control_chatops("gstatus", "hello", _dm_message())
    assert "in a group" in reply and "to <group>" in reply
    assert fake.calls == []


def test_gstatus_usage_when_nothing_to_post(tmp_path):
    fake = FakeWAGroupStatusAdapter()
    rt, svc, rec = _command_runtime(tmp_path, fake)
    reply = rt._control_chatops("gstatus", "", _group_message())
    assert reply.startswith("usage: /gstatus")
    assert fake.calls == []


def test_gstatus_bridge_refusal_is_honest(tmp_path):
    fake = FakeWAGroupStatusAdapter(
        verdict={"ok": False, "error": "bridge down"})
    rt, svc, rec = _command_runtime(tmp_path, fake)
    reply = rt._control_chatops(
        "gstatus", "hello", _group_message())
    assert "couldn't do it" in reply and "bridge down" in reply
    rows = [r for r in svc["personal"].vault.journal(rec.id)
            if r["kind"] == "status_posted"]
    assert rows == []


def test_gstatus_owner_stop_halts(tmp_path):
    fake = FakeWAGroupStatusAdapter()
    rt, svc, rec = _command_runtime(tmp_path, fake)
    svc["registry"].set_owner_stopped("whatsapp", True)
    reply = rt._control_chatops(
        "gstatus", "hello", _group_message())
    assert "standing stop" in reply
    assert fake.calls == []


def test_gstatus_unpaired_account_says_so(tmp_path):
    rt, svc = _beat_runtime(tmp_path)
    reply = rt._control_chatops(
        "gstatus", "hello", _group_message())
    assert "no paired whatsapp account" in reply


def test_gstatus_adapter_without_verb_says_so(tmp_path):
    class NoVerbAdapter:
        pass

    rt, svc, rec = _command_runtime(tmp_path, NoVerbAdapter())
    reply = rt._control_chatops(
        "gstatus", "hello", _group_message())
    assert "no group-status" in reply


def test_gstatus_telegram_gets_platform_truth(tmp_path):
    fake = FakeWAGroupStatusAdapter()
    rt, svc, rec = _command_runtime(tmp_path, fake)
    msg = SimpleNamespace(
        chat=SimpleNamespace(platform="telegram", chat_id="-1001",
                             kind="group", title="Devon"),
        media=[], meta={})
    reply = rt._control_chatops("gstatus", "hello", msg)
    assert "WhatsApp" in reply
    assert fake.calls == []


def test_gstatus_registered_owner_only_kind():
    from nomorals.social.chat.chatops import CHATOPS_COMMANDS
    from nomorals.social.chat.control import (
        COMMAND_DETAILS,
        CONTROL_COMMANDS,
        LIST_ONELINERS,
        PUBLIC_COMMANDS,
        parse_control,
    )

    assert "gstatus" in CONTROL_COMMANDS
    assert "gstatus" in CHATOPS_COMMANDS
    assert "gstatus" in COMMAND_DETAILS
    assert "gstatus" in LIST_ONELINERS
    assert "gstatus" not in PUBLIC_COMMANDS
    cmd = parse_control("/gstatus hello group")
    assert cmd is not None and cmd.kind == "gstatus"
