"""Group-protection peer doors (WhatsApp-bot parity sweep).

Peer bots spell group protection antibadword/welcome/goodbye/
antispam; Devon already owns the capability — the group
settings department (word_filters + filter_action, welcome/
goodbye switches, flood limit/action).  These doors resolve
at parse time onto /gsettings, hidden like the other peer
aliases, with the department's scope and admin gate unchanged.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from nomorals.social.chat.control import (
    COMMAND_DETAILS,
    CONTROL_COMMANDS,
    GSETTINGS_DOORS,
    PEER_ALIAS_COMMANDS,
    PUBLIC_COMMANDS,
    command_scope,
    parse_control,
    resolve_peer_alias,
)
from nomorals.social.chat.group_surface import GroupStore, GroupSurface

KEY = "telegram-bot:-1001"
DOORS = ("antibadword", "addbadword", "delbadword",
         "welcome", "goodbye", "antispam")


def test_doors_are_peer_aliases():
    for door in DOORS:
        assert door in PEER_ALIAS_COMMANDS
    assert GSETTINGS_DOORS == {"welcome": "welcome",
                               "goodbye": "goodbye",
                               "antispam": "flood"}


def test_badword_forms():
    assert resolve_peer_alias("antibadword", "") == ("gsettings", "")
    assert resolve_peer_alias("antibadword", "add scam") == \
        ("gsettings", "filter add scam")
    assert resolve_peer_alias("antibadword", "clear") == \
        ("gsettings", "filter clear")
    assert resolve_peer_alias("antibadword", "action warn") == \
        ("gsettings", "filter action warn")
    assert resolve_peer_alias("addbadword", "scam") == \
        ("gsettings", "filter add scam")
    assert resolve_peer_alias("delbadword", "scam") == \
        ("gsettings", "filter remove scam")


def test_greeting_and_antispam_forms():
    assert resolve_peer_alias("welcome", "off") == \
        ("gsettings", "welcome off")
    assert resolve_peer_alias("goodbye", "on") == \
        ("gsettings", "goodbye on")
    assert resolve_peer_alias("antispam", "4") == \
        ("gsettings", "flood 4")
    assert resolve_peer_alias("antispam", "mode kick") == \
        ("gsettings", "flood mode kick")


def test_parse_control_resolves_doors():
    cmd = parse_control("/addbadword scam")
    assert (cmd.kind, cmd.tail) == ("gsettings", "filter add scam")
    cmd = parse_control("/welcome off")
    assert (cmd.kind, cmd.tail) == ("gsettings", "welcome off")
    cmd = parse_control("/antispam 4")
    assert (cmd.kind, cmd.tail) == ("gsettings", "flood 4")


def test_doors_hidden_and_scope_is_gsettings():
    for door in DOORS:
        assert door not in CONTROL_COMMANDS
        assert door not in COMMAND_DETAILS
        assert door not in PUBLIC_COMMANDS
        assert command_scope(door, "on") == \
            command_scope("gsettings", "welcome on")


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


def _run(mixin, text):
    cmd = parse_control(text)
    return mixin._control_gsettings(cmd.tail, _msg())


def test_doors_through_real_handler(tmp_path):
    mixin, surface = _rig(tmp_path)
    out = _run(mixin, "/addbadword scam")
    assert "filter added" in out
    mod = surface.store.settings(KEY)["moderation"]
    assert mod["word_filters"] == ["scam"]
    out = _run(mixin, "/antibadword action warn")
    assert "filter action: warn" in out
    out = _run(mixin, "/delbadword scam")
    assert "0 entries" in out
    out = _run(mixin, "/welcome off")
    assert "welcome off" in out
    assert surface.store.settings(KEY)["welcome_enabled"] is False
    out = _run(mixin, "/goodbye on")
    assert "goodbye on" in out
    assert surface.store.settings(KEY)["goodbye_enabled"] is True
    out = _run(mixin, "/antispam 4")
    assert "flood limit 4" in out
    mod = surface.store.settings(KEY)["moderation"]
    assert mod["flood_max"] == 4


def test_non_admin_cannot_use_door(tmp_path):
    mixin, surface = _rig(tmp_path, admin=False)
    out = _run(mixin, "/addbadword scam")
    assert "admin" in out
    mod = surface.store.settings(KEY)["moderation"]
    assert not mod.get("word_filters")
