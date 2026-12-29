"""getpp fetch door (WhatsApp-bot parity: .getpp).

Converged on the lookup department's photo machinery — WA
bridges' contact_info profile-picture URL, TG userbot
user_photo_path, t.me page last rung — no parallel fetch
store.  Pins: reply/mention/self/group/explicit target order,
plain + dot grammar (ordinary chat never claims), caption
name/handle only (a WhatsApp id is a phone number, never
rendered), privacy/no-photo/unregistered named honestly,
quoted-sender emission on both WA bridges + the Python stamp,
registry/help presence.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from nomorals.social.chat import control  # noqa: E402
from nomorals.social.chat.chatops import plain_getpp_tail  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PHONE = "2348012345678"
WA_GROUP = "120363000000000000@g.us"


class _WhatsApp:
    def __init__(self, info=None):
        self.info = info if info is not None else {
            "ok": True, "registered": True, "has_photo": True,
            "photo_url": "https://cdn.example/pfp.jpg",
            "verified_name": "Ada Lovelace"}
        self.asked = []

    def contact_info(self, jid):
        self.asked.append(str(jid))
        return dict(self.info)


class _Telegram:
    def __init__(self, *, photo=True):
        self.photo = photo
        self.asked = []

    def user_photo_path(self, user_id, dest_dir):
        self.asked.append(str(user_id))
        if not self.photo:
            return None
        path = os.path.join(dest_dir, f"pfp-{user_id}.jpg")
        with open(path, "wb") as fh:
            fh.write(b"\xff\xd8\xff")
        return path


def _msg(platform="whatsapp", sender_id=PHONE, kind="group",
         meta=None, reply_to="", chat_id=WA_GROUP):
    return SimpleNamespace(
        chat=SimpleNamespace(
            key=f"{platform}:{chat_id}", platform=platform,
            kind=kind, title="Builders", chat_id=chat_id),
        sender_id=sender_id, sender="Steph",
        sender_username="steph", text="", meta=meta or {},
        reply_to=reply_to, message_id="900")


def _rig(adapter, platform="whatsapp"):
    from nomorals.agents.partner.runtime_group import (
        RuntimeGroupMixin)
    mixin = RuntimeGroupMixin()
    mixin._group_adapter = (  # type: ignore[method-assign]
        lambda p: adapter if p == platform else None)
    sent = []
    mixin._lookup_send_photo_url = (  # type: ignore[method-assign]
        lambda message, url, caption:
        sent.append(("url", url, caption)) or True)
    mixin._lookup_send_photo = (  # type: ignore[method-assign]
        lambda message, path, caption:
        sent.append(("path", path, caption)) or True)
    return mixin, sent


def test_registry_public_and_listed():
    assert "getpp" in control.CONTROL_COMMANDS
    assert control.CONTROL_COMMANDS["getpp"] == (0, 1)
    assert "getpp" in control.PUBLIC_COMMANDS
    assert control.command_scope("getpp", "") == "public"
    assert "getpp" in control.COMMAND_DETAILS
    assert "getpp" in control.LIST_ONELINERS
    flat = [c for _, cs in control.LIST_GROUPS for c in cs]
    assert flat.count("getpp") == 1
    assert "getpp" not in control.WHATSAPP_UNSUPPORTED_KINDS
    cmd = control.parse_control("/getpp @ada")
    assert cmd is not None and cmd.kind == "getpp"
    assert cmd.tail == "@ada"


def test_plain_grammar_exact_only():
    assert plain_getpp_tail("getpp") == ""
    assert plain_getpp_tail(".getpp") == ""
    assert plain_getpp_tail("getpp group") == "group"
    assert plain_getpp_tail(".getpp @ada_love") == "@ada_love"
    assert plain_getpp_tail(f"getpp {PHONE}") == PHONE
    assert plain_getpp_tail("getpp please send mine") is None
    assert plain_getpp_tail("getpp please") is None
    assert plain_getpp_tail("getting pp today") is None
    assert plain_getpp_tail("getpp @ada extra") is None


def test_whatsapp_reply_author_no_phone_caption():
    wa = _WhatsApp()
    mixin, sent = _rig(wa)
    msg = _msg(meta={"reply_to_sender": {
        "id": "2348099999999@s.whatsapp.net", "name": "Bola"}})
    assert mixin._control_getpp("", msg) == ""
    assert wa.asked == ["2348099999999@s.whatsapp.net"]
    assert sent[0][0] == "url"
    assert "Bola" in sent[0][2]
    assert "2348099999999" not in sent[0][2]


def test_whatsapp_bare_is_self_and_mention_wins_over_self():
    wa = _WhatsApp()
    mixin, sent = _rig(wa)
    assert mixin._control_getpp("", _msg()) == ""
    assert wa.asked[-1] == PHONE
    msg = _msg(meta={"envelope": {"mentions": [
        "2348077777777@s.whatsapp.net"]}})
    assert mixin._control_getpp("", msg) == ""
    assert wa.asked[-1] == "2348077777777@s.whatsapp.net"
    assert PHONE not in sent[-1][2]


def test_whatsapp_explicit_number_and_group():
    wa = _WhatsApp()
    mixin, sent = _rig(wa)
    assert mixin._control_getpp(PHONE, _msg()) == ""
    assert wa.asked[-1] == PHONE
    assert PHONE not in sent[-1][2]
    assert mixin._control_getpp("group", _msg()) == ""
    assert wa.asked[-1] == WA_GROUP
    assert "Builders" in sent[-1][2]
    out = mixin._control_getpp("group", _msg(kind="dm"))
    assert "inside the group" in out


def test_whatsapp_honest_refusals_no_phone_echo():
    wa = _WhatsApp({"ok": True, "registered": False})
    mixin, sent = _rig(wa)
    out = mixin._control_getpp(PHONE, _msg())
    assert "isn't on WhatsApp" in out and PHONE not in out
    assert sent == []
    wa2 = _WhatsApp({"ok": True, "registered": True,
                     "has_photo": False, "photo_url": ""})
    mixin2, sent2 = _rig(wa2)
    out = mixin2._control_getpp(PHONE, _msg())
    assert "no visible profile picture" in out
    assert PHONE not in out and sent2 == []
    mixin3, _ = _rig(None)
    assert "bridge isn't up" in mixin3._control_getpp(
        "", _msg())


def test_telegram_reply_and_no_photo(tmp_path):
    tg = _Telegram()
    mixin, sent = _rig(tg, platform="telegram")
    mixin._lookup_photo_dir = lambda: str(tmp_path)  # type: ignore[method-assign]
    msg = _msg(platform="telegram", sender_id="111",
               chat_id="-1001",
               meta={"reply_to_sender": {
                   "id": "222", "name": "Chidi",
                   "username": "chidi"}})
    assert mixin._control_getpp("", msg) == ""
    assert tg.asked == ["222"]
    assert sent[0][0] == "path"
    assert "Chidi" in sent[0][2] and "222" not in sent[0][2]
    tg2 = _Telegram(photo=False)
    mixin2, sent2 = _rig(tg2, platform="telegram")
    mixin2._lookup_photo_dir = lambda: str(tmp_path)  # type: ignore[method-assign]
    out = mixin2._control_getpp("", msg)
    assert "no visible profile picture" in out
    assert sent2 == []


def test_telegram_handle_tme_and_candidates(tmp_path):
    tg = _Telegram()
    mixin, sent = _rig(tg, platform="telegram")
    from nomorals.social.chat.group_surface import (
        GroupStore, GroupSurface)
    surface = GroupSurface(GroupStore(tmp_path / "g.json").load())
    mixin._group_surface = lambda: surface  # type: ignore[method-assign]
    mixin._lookup_resolve_telegram = (  # type: ignore[method-assign]
        lambda surface, token, message, group_key, had_at=False:
        {"kind": "tme", "tme": {
            "photo_url": "https://cdn.example/tme.jpg",
            "title": "Dara"}, "tried": []})
    msg = _msg(platform="telegram", sender_id="111",
               chat_id="-1001")
    assert mixin._control_getpp("@dara", msg) == ""
    assert sent[0][1] == "https://cdn.example/tme.jpg"
    assert "Dara" in sent[0][2]
    mixin._lookup_resolve_telegram = (  # type: ignore[method-assign]
        lambda surface, token, message, group_key, had_at=False:
        {"kind": "candidates", "candidates": [{}, {}],
         "tried": []})
    out = mixin._control_getpp("dara", msg)
    assert "several accounts match" in out


def test_quoted_sender_stamp_python():
    from nomorals.social.chat.base import ChatMessage, ChatRef
    from nomorals.social.chat.whatsapp import _wa_stamp_quoted
    msg = ChatMessage(
        chat=ChatRef(platform="whatsapp", chat_id=WA_GROUP,
                     kind="group"),
        incoming=True, text="getpp")
    _wa_stamp_quoted(msg, {
        "quoted_sender": "2348099999999@s.whatsapp.net",
        "quoted_text": "hi"})
    assert msg.meta["reply_to_sender"] == {
        "id": "2348099999999@s.whatsapp.net"}


def test_bridges_emit_quoted_sender_and_group_photo():
    js = (ROOT / "bridge/whatsapp-bridge.mjs").read_text()
    assert "out.quoted_sender = String(ctx.participant)" in js
    assert "jid.endsWith('@g.us')" in js
    go = (ROOT / "bridge/gobridge/messages.go").read_text()
    assert 'out["quoted_sender"] = p' in go
    assert "ci.GetParticipant()" in go
    profile = (ROOT / "bridge/gobridge/profile.go").read_text()
    assert "jid.Server == types.GroupServer" in profile
