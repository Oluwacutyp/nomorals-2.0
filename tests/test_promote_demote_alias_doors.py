"""Promote/demote doors + peer-bot alias doors (WhatsApp-bot
parity sweep, 2026-12-27).

Devon had admin_promote/admin_demote adapter verbs on WhatsApp,
the Telegram userbot and the Bot API, but no command surface —
every peer bot has promote/demote in its group menu. Pins: the
registry entries (1:1 details, public scope, listed), the
handler's admin gate / reply+name targeting / one audited
adapter call / honest refusal, the demote self-guard, and the
muscle-memory alias doors resolving onto existing departments
with the resolved kind's scope unchanged (antilink -> links
lock, antidelete -> gsettings defense, tomp3 -> convert,
ytmp3 -> download audio, savestatus -> pair saved).
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from nomorals.social.chat.control import (
    COMMAND_DETAILS,
    CONTROL_COMMANDS,
    LIST_GROUPS,
    PEER_ALIAS_COMMANDS,
    PUBLIC_COMMANDS,
    command_scope,
    parse_control,
    resolve_peer_alias,
)
from nomorals.social.chat.group_surface import GroupStore, GroupSurface

KEY = "telegram-bot:-1001"


class _Adapter:
    def __init__(self, *, admin: bool = True, refuse: bool = False):
        self.calls: list = []
        self._admin = admin
        self._refuse = refuse

    def admin_member(self, chat, user_id):
        return {"status": "administrator" if self._admin
                else "member"}

    def admin_promote(self, chat, user_id):
        self.calls.append(("promote", user_id))
        return {"ok": not self._refuse,
                "error": "nope" if self._refuse else ""}

    def admin_demote(self, chat, user_id):
        self.calls.append(("demote", user_id))
        return {"ok": not self._refuse,
                "error": "nope" if self._refuse else ""}


def _msg(*, sender_id="admin1", reply_sender=None):
    meta = {}
    if reply_sender:
        meta["reply_to_sender"] = reply_sender
    return SimpleNamespace(
        chat=SimpleNamespace(key=KEY, platform="telegram-bot",
                             kind="group", title="Builders"),
        sender_id=sender_id, sender="Admin", sender_username="boss",
        text="", meta=meta, reply_to="", message_id="900")


def _rig(tmp_path: Path, **adapter_kw):
    from nomorals.agents.partner.runtime_group import RuntimeGroupMixin

    surface = GroupSurface(GroupStore(tmp_path / "g.json").load())
    adapter = _Adapter(**adapter_kw)
    mixin = RuntimeGroupMixin()
    mixin._group_surface = lambda: surface  # type: ignore[method-assign]
    mixin._group_adapter = lambda platform: adapter  # type: ignore[method-assign]
    return mixin, surface, adapter


def _text(out):
    return getattr(out, "text", out) or ""


# ── registry ──────────────────────────────────────────────────

def test_promote_demote_registered_public_listed_detailed():
    for kind in ("promote", "demote"):
        assert kind in CONTROL_COMMANDS
        assert kind in PUBLIC_COMMANDS
        assert kind in COMMAND_DETAILS
        assert command_scope(kind) == "public"
        assert any(kind in kinds for _name, kinds in LIST_GROUPS)
        cmd = parse_control(f"/{kind} @ada")
        assert cmd is not None and cmd.kind == kind
        assert cmd.tail == "@ada"


def test_alias_doors_are_hidden_not_registered():
    for alias in PEER_ALIAS_COMMANDS:
        assert alias not in CONTROL_COMMANDS
        assert alias not in COMMAND_DETAILS
        assert alias not in PUBLIC_COMMANDS


# ── handler ───────────────────────────────────────────────────

def test_promote_by_reply_one_call_audited(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    msg = _msg(reply_sender={"id": "555", "username": "ada",
                             "name": "Ada"})
    out = mixin._control_promote("", msg)
    assert adapter.calls == [("promote", "555")]
    assert "admin" in _text(out)
    audit = surface.audit(KEY, limit=5)
    assert any(e["kind"] == "admin_action"
               and e["action"] == "promote" for e in audit)


def test_demote_by_username_from_ledger(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    surface.handle_message(KEY, "777", username="loud", text="hi")
    out = mixin._control_demote("@loud", _msg())
    assert adapter.calls == [("demote", "777")]
    assert "member" in _text(out)


def test_non_admin_refused_without_adapter_calls(tmp_path):
    mixin, _surface, adapter = _rig(tmp_path, admin=False)
    out = mixin._control_promote("@whoever", _msg())
    assert "admin" in _text(out)
    assert adapter.calls == []


def test_platform_refusal_is_reported_as_refusal(tmp_path):
    mixin, surface, adapter = _rig(tmp_path, refuse=True)
    surface.handle_message(KEY, "777", username="loud", text="hi")
    out = mixin._control_promote("@loud", _msg())
    assert "didn't go through" in _text(out)
    audit = surface.audit(KEY, limit=5)
    assert any(e["kind"] == "admin_action_failed"
               and e["action"] == "promote" for e in audit)


def test_no_target_asks_who(tmp_path):
    mixin, _surface, adapter = _rig(tmp_path)
    out = mixin._control_demote("", _msg())
    assert "who should I demote" in _text(out)
    assert adapter.calls == []


def test_demote_is_self_guarded():
    from nomorals.agents.partner.runtime_group import RuntimeGroupMixin

    assert "demote" in RuntimeGroupMixin._SELF_GUARD_MOD_PENALTIES
    assert "promote" not in RuntimeGroupMixin._SELF_GUARD_MOD_PENALTIES


# ── alias doors ───────────────────────────────────────────────

def test_antilink_door_maps_to_links_lock():
    assert resolve_peer_alias("antilink", "on") == ("lock", "links")
    assert resolve_peer_alias("antilink", "off") == ("unlock", "links")
    assert resolve_peer_alias("antilink", "delete") == \
        ("lock", "links delete")
    assert resolve_peer_alias("antilink", "") == ("locks", "")
    cmd = parse_control("/antilink on")
    assert (cmd.kind, cmd.tail) == ("lock", "links")
    assert command_scope("antilink", "on") == "public"


def test_antidelete_door_maps_to_gsettings_defense():
    cmd = parse_control("/antidelete on")
    assert (cmd.kind, cmd.tail) == ("gsettings", "antidelete on")
    cmd = parse_control("/antidelete mode callout")
    assert (cmd.kind, cmd.tail) == \
        ("gsettings", "antidelete mode callout")


def test_tomp3_and_ytmp3_doors():
    cmd = parse_control("/tomp3")
    assert (cmd.kind, cmd.tail) == ("convert", "mp4-to-mp3")
    cmd = parse_control("/ytmp3 https://youtu.be/x")
    assert (cmd.kind, cmd.tail) == \
        ("download", "https://youtu.be/x audio")
    # download is owner-personal; the alias must not widen it
    assert command_scope("ytmp3", "https://youtu.be/x") == "personal"


def test_savestatus_door_stays_owner_only():
    cmd = parse_control("/savestatus")
    assert (cmd.kind, cmd.tail) == ("pair", "saved")
    assert command_scope("savestatus") == "personal"


def test_unknown_alias_resolves_none():
    assert resolve_peer_alias("frobnicate", "") is None
    assert parse_control("/frobnicate") is None
