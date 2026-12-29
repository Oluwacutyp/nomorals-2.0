"""/resetwarns all + /tagadmins + /listadmins (peer parity).

Converged, no parallel surfaces: reset-all is the existing
resetwarns department over clear_all_warns (one save, honest
counts); tag/list admins read the platform's own admin roster
(WhatsApp roster roles, Telegram administrators either route)
and mention through the shared mention renderer.  Admin-gated
like /onlineusers; listadmins renders names/handles only —
a WhatsApp number never appears; Devon never tags herself.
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
OWNER_JID = "2348011111111@s.whatsapp.net"
ADMIN_JID = "2348022222222@s.whatsapp.net"
MEMBER_JID = "2348033333333@s.whatsapp.net"
SELF_JID = "2348044444444@s.whatsapp.net"


class _Telegram:
    _bot_id = 999

    def __init__(self, *, sender_admin=True):
        self._sender_admin = sender_admin

    def admin_member(self, chat, user_id):
        return {"ok": True, "status": (
            "administrator" if self._sender_admin
            else "member")}

    def admin_administrators(self, chat):
        return {"ok": True, "administrators": [
            {"id": "999", "name": "Devon", "username": "devon",
             "status": "administrator"},
            {"id": "u2", "name": "Bola", "username": "",
             "status": "administrator"},
            {"id": "u1", "name": "Ada", "username": "ada",
             "status": "creator"},
        ]}


class _WhatsApp:
    user_jid = SELF_JID

    def __init__(self, *, sender_admin=True):
        self._sender_admin = sender_admin

    def admin_member(self, chat, user_id):
        return {"ok": True, "status": (
            "admin" if self._sender_admin else "member")}

    def group_participants(self, chat):
        return [
            {"jid": MEMBER_JID, "name": "Member", "role": ""},
            {"jid": ADMIN_JID, "name": "Bola", "role": "admin"},
            {"jid": SELF_JID, "name": "Devon", "role": "admin"},
            {"jid": OWNER_JID, "name": "Ada",
             "role": "superadmin"},
        ]


def _msg(key=TG, platform="telegram", sender_id="admin1",
         kind="group"):
    return SimpleNamespace(
        chat=SimpleNamespace(
            key=key, platform=platform, kind=kind,
            title="Builders", chat_id=key.split(":", 1)[1]),
        sender_id=sender_id, sender="Admin",
        sender_username="boss", text="", meta={}, reply_to="",
        message_id="900")


def _rig(tmp_path: Path, adapter):
    from nomorals.agents.partner.runtime_group import (
        RuntimeGroupMixin)
    surface = GroupSurface(GroupStore(tmp_path / "g.json").load())
    mixin = RuntimeGroupMixin()
    mixin._group_surface = lambda: surface  # type: ignore[method-assign]
    mixin._group_adapter = lambda platform: adapter  # type: ignore[method-assign]
    mixin._is_operator = lambda message: False  # type: ignore[method-assign]
    return mixin, surface


def _seed_warns(surface, key=TG):
    surface.handle_message(key, "u1", name="Ada", text="hi",
                           ts=NOW)
    surface.handle_message(key, "u2", name="Bola", text="yo",
                           ts=NOW)
    surface.handle_message(key, "u3", name="Clean", text="ok",
                           ts=NOW)
    members = surface.store.group(key)["members"]
    members["u1"]["strikes"] = [{"rule": "manual_warn",
                                 "ts": NOW}] * 2
    members["u1"]["warn_count"] = 2
    members["u2"]["strikes"] = [{"rule": "antilink",
                                 "ts": NOW}]
    members["u2"]["warns"] = [{"ts": NOW}]


def test_registry_and_alias_doors():
    for kind in ("tagadmins", "listadmins"):
        assert kind in control.CONTROL_COMMANDS
        assert kind in control.PUBLIC_COMMANDS
        assert kind in control.COMMAND_DETAILS
        assert kind in control.LIST_ONELINERS
        flat = [c for _, cs in control.LIST_GROUPS for c in cs]
        assert flat.count(kind) == 1
        assert kind not in control.WHATSAPP_UNSUPPORTED_KINDS
    # Peer spellings resolve onto the one department.
    assert control.resolve_peer_alias(
        "resetallwarns") == ("resetwarns", "all")
    assert control.resolve_peer_alias(
        "clearallwarns") == ("resetwarns", "all")
    for text, kind in (("/resetallwarns", "resetwarns"),
                       ("/clearallwarns", "resetwarns"),
                       ("/resetwarns all", "resetwarns"),
                       ("/tagadmins help", "tagadmins"),
                       ("/listadmins", "listadmins")):
        cmd = control.parse_control(text)
        assert cmd is not None and cmd.kind == kind, text


def test_resetwarns_all_clears_room_counts(tmp_path):
    mixin, surface = _rig(tmp_path, _Telegram())
    _seed_warns(surface)
    out = mixin._control_resetwarns("all", _msg())
    assert "warns cleared for 2 members" in out
    assert "3 strikes gone" in out
    members = surface.store.group(TG)["members"]
    assert members["u1"]["strikes"] == []
    assert members["u1"]["warn_count"] == 0
    assert members["u2"]["warns"] == []
    # Second run: honest already-clean, no fake clear.
    out = mixin._control_resetwarns("all", _msg())
    assert "already clean" in out


def test_resetwarns_all_admin_gated(tmp_path):
    mixin, surface = _rig(
        tmp_path, _Telegram(sender_admin=False))
    _seed_warns(surface)
    out = mixin._control_resetwarns("all", _msg(sender_id="u1"))
    assert "admin call" in out
    members = surface.store.group(TG)["members"]
    assert len(members["u1"]["strikes"]) == 2


def test_listadmins_telegram_owner_first_no_ping(tmp_path):
    mixin, _surface = _rig(tmp_path, _Telegram())
    out = mixin._control_admins("listadmins", "", _msg())
    assert "admins here (3)" in out
    assert out.index("Ada (@ada)") < out.index("Bola")
    assert "👑 owner" in out
    assert "nobody was pinged" in out


def test_tagadmins_telegram_mentions_admins_not_self(tmp_path):
    mixin, _surface = _rig(tmp_path, _Telegram())
    out = mixin._control_admins(
        "tagadmins", "raid in progress", _msg())
    text = getattr(out, "text", str(out))
    assert "@ada" in text
    assert 'tg://user?id=u2' not in text  # non-numeric: name
    assert "Bola" in text
    assert "Devon" not in text  # never tags herself
    assert "raid in progress" in text


def test_whatsapp_list_and_tag_admins(tmp_path):
    mixin, _surface = _rig(tmp_path, _WhatsApp())
    msg = _msg(key=WA, platform="whatsapp",
               sender_id=OWNER_JID)
    out = mixin._control_admins("listadmins", "", msg)
    assert "admins here (3)" in out
    assert "Ada" in out and "👑 owner" in out
    assert "Member" not in out
    for number in ("2348011111111", "2348022222222",
                   "2348033333333"):
        assert number not in out  # never a phone echo
    tagged = mixin._control_admins("tagadmins", "", msg)
    assert set(tagged.mentions or []) == {OWNER_JID, ADMIN_JID}
    assert SELF_JID not in (tagged.mentions or [])
    assert MEMBER_JID not in (tagged.mentions or [])


def test_admins_nonadmin_and_empty_roster_honest(tmp_path):
    mixin, _surface = _rig(
        tmp_path, _Telegram(sender_admin=False))
    out = mixin._control_admins(
        "listadmins", "", _msg(sender_id="u1"))
    assert "admin call" in out

    class _Empty(_Telegram):
        def admin_administrators(self, chat):
            return {"ok": True, "administrators": []}

    mixin2, _s2 = _rig(tmp_path / "b", _Empty())
    out = mixin2._control_admins("tagadmins", "", _msg())
    assert "no admins came back" in out
