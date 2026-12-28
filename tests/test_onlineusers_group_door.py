"""/onlineusers group door (WhatsApp-bot parity gap 8).

Converged on the cleanup roster + member ledger ``last_seen``
— no parallel presence store.  Pins: Telegram live presence
buckets from the userbot member list, Bot-API ledger-only
honesty, WhatsApp named-unavailable + ledger activity (never
dressed as online), admin + claimed-room authority, names/
handles only (a WhatsApp member id is a phone number and is
never rendered), paging, registry/help presence.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from nomorals.social.chat import control  # noqa: E402
from nomorals.social.chat.group_surface import (  # noqa: E402
    GroupStore, GroupSurface)

NOW = time.time()
TG = "telegram:-1001"
WA = "whatsapp:120363000000000000@g.us"
PHONE_UID = "2348012345678"


def _row(uid, name, *, username="", bot=False, deleted=False,
         status_kind="", was_online=None, phone=""):
    return {"id": uid, "name": name, "username": username,
            "bot": bot, "deleted": deleted, "phone": phone,
            "status_kind": status_kind, "was_online": was_online}


class _Userbot:
    def __init__(self, members=(), *, sender_admin=True):
        self._members = list(members)
        self._sender_admin = sender_admin
        self._me_id = 4242

    def admin_member(self, chat, user_id):
        return {"ok": True, "status": (
            "administrator" if str(user_id) == "admin1"
            and self._sender_admin else "member")}

    def admin_members_full(self, chat):
        return {"ok": True, "members": list(self._members),
                "count": len(self._members), "truncated": False}

    def admin_administrators(self, chat):
        return {"ok": True, "administrators": [
            {"id": "admin1", "status": "administrator"}]}

    def admin_member_count(self, chat):
        return {"ok": True, "count": len(self._members)}


class _WhatsApp:
    def __init__(self, *, sender_admin=True):
        self._sender_admin = sender_admin

    def admin_member(self, chat, user_id):
        return {"ok": True, "status": (
            "admin" if self._sender_admin else "member")}


def _msg(key=TG, platform="telegram", sender_id="admin1",
         kind="group"):
    return SimpleNamespace(
        chat=SimpleNamespace(
            key=key, platform=platform, kind=kind,
            title="Builders", chat_id=key.split(":", 1)[1]),
        sender_id=sender_id, sender="Admin",
        sender_username="boss", text="", meta={}, reply_to="",
        message_id="900")


def _rig(tmp_path: Path, adapter, *, key=TG, designate=True):
    from nomorals.agents.partner.runtime_group import (
        RuntimeGroupMixin)
    surface = GroupSurface(GroupStore(tmp_path / "g.json").load())
    if designate:
        surface.set_designated(key, True, by="owner")
    mixin = RuntimeGroupMixin()
    mixin._group_surface = lambda: surface  # type: ignore[method-assign]
    mixin._group_adapter = lambda platform: adapter  # type: ignore[method-assign]
    mixin._is_operator = lambda message: False  # type: ignore[method-assign]
    return mixin, surface


def test_registry_public_and_listed():
    assert "onlineusers" in control.CONTROL_COMMANDS
    assert "onlineusers" in control.PUBLIC_COMMANDS
    assert "onlineusers" in control.COMMAND_DETAILS
    assert "onlineusers" in control.LIST_ONELINERS
    flat = [c for _, cs in control.LIST_GROUPS for c in cs]
    assert flat.count("onlineusers") == 1
    # Same door on WhatsApp — not an unsupported kind.
    assert "onlineusers" not in control.WHATSAPP_UNSUPPORTED_KINDS


def test_telegram_presence_buckets_no_phone(tmp_path):
    adapter = _Userbot([
        _row("u1", "Ada", username="ada", status_kind="online",
             phone=PHONE_UID),
        _row("u2", "Bola", status_kind="recently"),
        _row("u3", "Chidi", status_kind="offline",
             was_online=NOW - 3600),
        _row("u4", "Dara", status_kind="last_week"),
        _row("u5", "Efe", status_kind="unknown"),
        _row("b1", "HelperBot", bot=True, status_kind="online"),
        _row("d1", "Deleted Account", deleted=True),
    ])
    mixin, surface = _rig(tmp_path, adapter)
    surface.handle_message(TG, "u5", name="Efe", text="hi",
                           ts=NOW - 7200)
    out = mixin._control_onlineusers("", _msg())
    assert "online now: 1" in out
    assert "Ada (@ada)" in out and "online now" in out
    assert "Bola" in out and "recently" in out
    assert "Chidi" in out and "last seen 1h ago" in out
    assert "Dara" in out and "within the last week" in out
    assert "Efe" in out and "presence not visible" in out
    assert "last active here 2h ago" in out  # ledger merge
    assert "HelperBot" not in out and "1 bot(s)" in out
    assert "Deleted Account" not in out
    assert PHONE_UID not in out  # never a phone echo
    assert "nobody was pinged" in out


def test_telegram_bot_api_ledger_only_is_honest(tmp_path):
    class _BotOnly:
        _bot_id = 777

        def admin_member(self, chat, user_id):
            return {"ok": True, "status": "administrator"}

        def admin_member_profile(self, chat, user_id):
            return {"ok": True, "status": "member",
                    "user": {"first_name": "Ada"}}

    mixin, surface = _rig(tmp_path, _BotOnly())
    surface.handle_message(TG, "u1", name="Ada", text="hi",
                           ts=NOW - 1800)
    out = mixin._control_onlineusers("", _msg())
    assert "no live presence on this route" in out
    assert "Ada" in out and "last active here 30m ago" in out
    assert "online now:" not in out


def test_whatsapp_named_unavailable_ledger_activity(tmp_path):
    mixin, surface = _rig(tmp_path, _WhatsApp(), key=WA)
    surface.handle_message(WA, PHONE_UID, name="Ada",
                           text="hi", ts=NOW - 600)
    surface.handle_message(WA, "2348099999999", name="",
                           text="yo", ts=NOW - 86400)
    out = mixin._control_onlineusers(
        "", _msg(key=WA, platform="whatsapp",
                 sender_id=PHONE_UID))
    assert "live presence is not available on WhatsApp" in out
    assert "activity, not online status" in out
    assert "Ada" in out and "last active here 10m ago" in out
    assert "a member (no name on record)" in out
    assert PHONE_UID not in out
    assert "2348099999999" not in out
    assert "online now" not in out


def test_authority_dm_nonadmin_unclaimed(tmp_path):
    adapter = _Userbot([_row("u1", "Ada", status_kind="online")])
    mixin, _surface = _rig(tmp_path, adapter)
    dm = mixin._control_onlineusers("", _msg(kind="dm"))
    assert "group command" in dm
    nonadmin = mixin._control_onlineusers(
        "", _msg(sender_id="u1"))
    assert "admin call" in nonadmin
    mixin2, _s2 = _rig(tmp_path / "b", adapter, designate=False)
    unclaimed = mixin2._control_onlineusers("", _msg())
    assert "isn't switched on" in unclaimed
    usage = mixin._control_onlineusers("soon", _msg())
    assert "usage:" in usage and "/onlineusers" in usage


def test_paging(tmp_path):
    members = [_row(f"u{i}", f"Member{i:02d}",
                    status_kind="online") for i in range(20)]
    mixin, _surface = _rig(tmp_path, _Userbot(members))
    page1 = mixin._control_onlineusers("", _msg())
    assert "Member00" in page1 and "Member19" not in page1
    assert "Page 1 of 2" in page1
    page2 = mixin._control_onlineusers("2", _msg())
    assert "Member19" in page2 and "Member00" not in page2
    assert "Page 2 of 2" in page2
