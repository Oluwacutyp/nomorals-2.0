"""Devon must never penalize herself (owner report 2026-12-02).

The main bot's game narration arrives at the userbot (MTProto) as
inbound group traffic.  The group surface turn ran BEFORE the
bot-post guard in _process_inner, so the Moderator flood-counted
her own rapid narration (6 msgs / 10s), the strike spine muted
at 3 / kicked at 5 / banned at 7, and she restricted — then
removed — herself: the live 400 "not enough rights to send text
messages to the chat" was her own flood mute, and the removal
was her own strike ladder.  These tests pin the protection at
every seam: the surface turn stands down for a bot post, and no
execution funnel (automatic or manual) ever lands a penalty on
one of Devon's own accounts or the owner's userbot account.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.social.chat.group_surface import GroupStore, GroupSurface

KEY = "telegram:-1004381594376"
MAIN_BOT = "8133295902"
PERSONAL_BOT = "8647356776"
USERBOT = "5478650254"
HUMAN = "777000111"


class _Adapter:
    def __init__(self, *, admin: bool = True):
        self.calls: list = []
        self._admin = admin

    def _out(self, name, *args, **kw):
        self.calls.append((name, args, kw))
        return {"ok": True, "error": ""}

    def admin_member(self, chat, user_id):
        return {"status": "administrator" if self._admin
                else "member"}

    def admin_member_mtproto(self, chat, user_id):
        return self.admin_member(chat, user_id)

    def admin_restrict(self, chat, user_id, *, minutes=60):
        return self._out("restrict", user_id, minutes=minutes)

    def admin_unrestrict(self, chat, user_id):
        return self._out("unrestrict", user_id)

    def admin_ban(self, chat, user_id):
        return self._out("ban", user_id)

    def admin_unban(self, chat, user_id):
        return self._out("unban", user_id)

    def admin_pin(self, chat, message_id):
        return self._out("pin", message_id)

    def admin_unpin(self, chat):
        return self._out("unpin")

    def admin_delete(self, chat, message_id):
        return self._out("delete", message_id)


def _msg(*, sender_id, text, username="", name="",
         meta=None, message_id="1", reply_sender=None):
    meta = dict(meta or {})
    if reply_sender:
        meta["reply_to_sender"] = reply_sender
    return SimpleNamespace(
        chat=SimpleNamespace(key=KEY, platform="telegram",
                             kind="group", title="Arena"),
        sender_id=sender_id, sender=name or sender_id,
        sender_username=username, text=text,
        meta=meta, reply_to="", message_id=message_id)


def _bot_post_msg(*, sender_id, text, message_id):
    """A bot's own post as the userbot adapter delivers it:
    a peer-post observation, never a turn."""
    return _msg(
        sender_id=sender_id, text=text,
        username="Nomorals_bot" if sender_id == MAIN_BOT
        else "De_von_bot",
        name="Devon", message_id=message_id,
        meta={"service": "peer_post", "observe_only": True,
              "peer_is_bot": True})


def _rig(tmp_path: Path, **adapter_kw):
    from nomorals.agents.partner.runtime_group import RuntimeGroupMixin

    surface = GroupSurface(GroupStore(tmp_path / "g.json").load())
    adapter = _Adapter(**adapter_kw)
    mixin = RuntimeGroupMixin()
    mixin._group_surface = lambda: surface  # type: ignore[method-assign]
    mixin._group_adapter = lambda platform: adapter  # type: ignore[method-assign]
    mixin._send = lambda *a, **k: None  # type: ignore[method-assign]
    mixin._peer_post_observed = lambda m: None  # type: ignore[method-assign]
    mixin._sender_is_bot_account = (  # type: ignore[method-assign]
        lambda m: str(getattr(m, "sender_id", "")) in
        {MAIN_BOT, PERSONAL_BOT})
    mixin._bot_account_ids = (  # type: ignore[method-assign]
        lambda: {MAIN_BOT, PERSONAL_BOT})
    return mixin, surface, adapter


def _drive_rapid(mixin, *, sender_id, n=8, peer_post=True):
    """n rapid messages from one sender through the surface turn."""
    for i in range(n):
        text = (f"you lands {19 + i} — house at "
                f"{112 - i * 3} HP. turn {i}")
        if peer_post:
            msg = _bot_post_msg(sender_id=sender_id, text=text,
                                message_id=str(100 + i))
        else:
            msg = _msg(sender_id=sender_id, text=text,
                       username="human", name="Human",
                       message_id=str(100 + i))
        mixin._group_surface_turn(msg)


def _penalty_calls(adapter):
    return [c for c in adapter.calls
            if c[0] in ("restrict", "ban", "unban")]


def test_bot_rapid_messages_never_muted(tmp_path):
    mixin, surface, adapter = _rig(tmp_path, admin=False)
    _drive_rapid(mixin, sender_id=MAIN_BOT)
    assert _penalty_calls(adapter) == []
    assert surface.strikes_for(KEY, MAIN_BOT).get("strikes") == []


def test_personal_bot_rapid_messages_never_muted(tmp_path):
    mixin, surface, adapter = _rig(tmp_path, admin=False)
    _drive_rapid(mixin, sender_id=PERSONAL_BOT)
    assert _penalty_calls(adapter) == []
    assert surface.strikes_for(KEY, PERSONAL_BOT).get("strikes") == []


def test_human_rapid_messages_still_muted(tmp_path):
    """Control: the protection must not disable flood for humans."""
    mixin, surface, adapter = _rig(tmp_path, admin=False)
    _drive_rapid(mixin, sender_id=HUMAN, peer_post=False)
    assert any(c[0] == "restrict" for c in adapter.calls)
    assert surface.strikes_for(KEY, HUMAN).get("strikes")


@pytest.mark.parametrize("kind,extra", [
    ("mute", {"minutes": 60}),
    ("kick", {}),
    ("ban", {}),
    ("tban", {"seconds": 3600}),
    ("tmute", {"seconds": 3600}),
    ("acceptance_restrict", {}),
    ("warn", {}),
])
@pytest.mark.parametrize("target", [MAIN_BOT, PERSONAL_BOT, USERBOT])
def test_execute_group_action_refuses_protected_target(
        tmp_path, kind, extra, target):
    mixin, surface, adapter = _rig(tmp_path, admin=True)
    # The userbot is the owner's account: the owner registry
    # carries it, so the execution guard sees it too.
    surface.owner_registry = SimpleNamespace(
        is_owner=lambda platform, uid: str(uid) == USERBOT,
        identities=lambda platform: [USERBOT])
    msg = _msg(sender_id="admin1", text="", message_id="900")
    action = {"kind": kind, "user_id": target, "group_id": KEY,
              "rule": "flood", **extra}
    assert mixin._execute_group_action(
        surface, KEY, adapter, msg, action) is False
    assert adapter.calls == []


@pytest.mark.parametrize("action_name", ["mute", "kick", "ban", "fban"])
@pytest.mark.parametrize("target", [MAIN_BOT, USERBOT])
def test_mod_run_refuses_protected_target(
        tmp_path, action_name, target):
    mixin, surface, adapter = _rig(tmp_path, admin=True)
    surface.owner_registry = SimpleNamespace(
        is_owner=lambda platform, uid: str(uid) == USERBOT,
        identities=lambda platform: [USERBOT])
    msg = _msg(sender_id="admin1", text="", message_id="900")

    def call(ad):
        fn = getattr(ad, "admin_ban", None) or getattr(
            ad, "admin_restrict", None)
        return fn(msg.chat, target)

    assert mixin._mod_run(
        surface, KEY, msg, action_name, target, call) is False
    assert adapter.calls == []


def _text(out) -> str:
    """An admin reply may be a plain str or an ActionableMessage."""
    return str(getattr(out, "text", out) or "")


def test_warn_on_bot_refused(tmp_path):
    mixin, surface, adapter = _rig(tmp_path, admin=True)
    msg = _msg(sender_id="admin1", text="/warn",
               reply_sender={"id": MAIN_BOT,
                             "username": "Nomorals_bot",
                             "name": "Devon"},
               message_id="900")
    out = mixin._control_warn("", msg)
    assert "warning" not in _text(out)
    assert surface.strikes_for(KEY, MAIN_BOT).get("strikes") == []
    assert adapter.calls == []
