"""Anti-media group-mode doors (WhatsApp-bot parity sweep).

Peer bots spell group media modes antiimage/antivideo/
antisticker; Devon already owns the capability — the group
defense organ's media locks (photos/videos/stickers struck on
the shared spine by their action).  These doors resolve at
parse time onto /lock, /unlock and /locks, hidden like the
other peer aliases, with the lock department's scope and
admin gate unchanged.  Same-family siblings (antigif,
antiaudio, antivoice, antidoc) ride the same map.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from nomorals.social.chat.control import (
    ANTI_LOCK_DOORS,
    COMMAND_DETAILS,
    CONTROL_COMMANDS,
    PEER_ALIAS_COMMANDS,
    PUBLIC_COMMANDS,
    command_scope,
    parse_control,
    resolve_peer_alias,
)
from nomorals.social.chat.group_defense import MEDIA_LOCK_KINDS
from nomorals.social.chat.group_surface import GroupStore, GroupSurface

KEY = "telegram-bot:-1001"
DOORS = {
    "antiimage": "photos",
    "antivideo": "videos",
    "antisticker": "stickers",
}


def test_named_doors_map_to_media_lock_kinds():
    for door, kind in DOORS.items():
        assert ANTI_LOCK_DOORS[door] == kind
        assert kind in MEDIA_LOCK_KINDS
        assert door in PEER_ALIAS_COMMANDS


def test_every_anti_door_targets_a_real_lock_kind():
    for door, kind in ANTI_LOCK_DOORS.items():
        assert kind in MEDIA_LOCK_KINDS, door


def test_on_off_action_and_bare_forms():
    for door, kind in DOORS.items():
        assert resolve_peer_alias(door, "on") == ("lock", kind)
        assert resolve_peer_alias(door, "off") == ("unlock", kind)
        assert resolve_peer_alias(door, "delete") == \
            ("lock", f"{kind} delete")
        assert resolve_peer_alias(door, "") == ("locks", "")


def test_parse_control_resolves_doors():
    cmd = parse_control("/antiimage on")
    assert (cmd.kind, cmd.tail) == ("lock", "photos")
    cmd = parse_control("/antivideo off")
    assert (cmd.kind, cmd.tail) == ("unlock", "videos")
    cmd = parse_control("/antisticker kick")
    assert (cmd.kind, cmd.tail) == ("lock", "stickers kick")
    cmd = parse_control("/antisticker")
    assert (cmd.kind, cmd.tail) == ("locks", "")


def test_doors_hidden_and_scope_is_lock_departments():
    for door in DOORS:
        assert door not in CONTROL_COMMANDS
        assert door not in COMMAND_DETAILS
        assert door not in PUBLIC_COMMANDS
        # the alias never widens (or narrows) the lock scope
        assert command_scope(door, "on") == \
            command_scope("lock", DOORS[door])


def test_antilink_door_unchanged_by_generalisation():
    assert resolve_peer_alias("antilink", "on") == ("lock", "links")
    assert resolve_peer_alias("antilink", "off") == \
        ("unlock", "links")
    assert resolve_peer_alias("antilink", "") == ("locks", "")


class _Adapter:
    def __init__(self, *, admin: bool = True):
        self._admin = admin

    def admin_member(self, chat, user_id):
        return {"status": "administrator" if self._admin
                else "member"}


def _rig(tmp_path: Path, *, admin: bool = True):
    from nomorals.agents.partner.runtime_group import RuntimeGroupMixin

    surface = GroupSurface(GroupStore(tmp_path / "g.json").load())
    mixin = RuntimeGroupMixin()
    mixin._group_surface = lambda: surface  # type: ignore[method-assign]
    mixin._group_adapter = (  # type: ignore[method-assign]
        lambda platform: _Adapter(admin=admin))
    return mixin, surface


def _msg():
    return SimpleNamespace(
        chat=SimpleNamespace(key=KEY, platform="telegram-bot",
                             kind="group", title="Builders"),
        sender_id="admin1", sender="Admin", sender_username="boss",
        text="", meta={}, reply_to="", message_id="900")


def _locks(surface):
    return (surface.store.settings(KEY).get("defense") or {}
            ).get("media_locks") or {}


def test_door_locks_and_unlocks_through_real_handler(tmp_path):
    mixin, surface = _rig(tmp_path)
    cmd = parse_control("/antiimage on")
    out = mixin._control_lock(cmd.tail, _msg())
    assert "photos locked" in out
    assert _locks(surface).get("photos") is True
    cmd = parse_control("/antisticker delete")
    out = mixin._control_lock(cmd.tail, _msg())
    assert "stickers locked" in out
    assert _locks(surface).get("stickers") is True
    cmd = parse_control("/antiimage off")
    out = mixin._control_unlock(cmd.tail, _msg())
    assert _locks(surface).get("photos") in (False, None)
    assert _locks(surface).get("stickers") is True


def test_non_admin_cannot_use_door(tmp_path):
    mixin, surface = _rig(tmp_path, admin=False)
    cmd = parse_control("/antivideo on")
    out = mixin._control_lock(cmd.tail, _msg())
    assert "admin" in out
    assert _locks(surface).get("videos") in (False, None)
