"""Warn-reply action buttons (owner, 2026-12-02): the /warn reply
carried the warning GIF + text and NO buttons. Pins: the reply
carries Undo / +1 / Warnings / Permissions, and every button's
command actually works — Undo removes the warning just issued,
+1 adds another, Warnings shows the live record, Permissions
shows the live state. A button that does nothing is worse than
no button.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from nomorals.social.chat.group_surface import GroupStore, GroupSurface

KEY = "telegram-bot:-1001"


class _Adapter:
    def __init__(self, *, admin: bool = True):
        self.calls: list = []
        self._admin = admin

    def _out(self, name, *args, **kw):
        self.calls.append((name, args, kw))
        return {"ok": True, "error": ""}

    def admin_member(self, chat, user_id):
        return {"ok": True,
                "status": "administrator" if self._admin else "member"}

    def admin_restrict(self, chat, user_id, *, minutes=60):
        return self._out("restrict", user_id, minutes=minutes)

    def admin_unrestrict(self, chat, user_id):
        return self._out("unrestrict", user_id)

    def admin_ban(self, chat, user_id):
        return self._out("ban", user_id)

    def admin_unban(self, chat, user_id):
        return self._out("unban", user_id)


def _msg(*, sender_id="admin1", tail_text="", reply_to="",
         reply_sender=None):
    meta = {}
    if reply_sender:
        meta["reply_to_sender"] = reply_sender
    return SimpleNamespace(
        chat=SimpleNamespace(key=KEY, platform="telegram-bot",
                             kind="group", title="Builders"),
        sender_id=sender_id, sender="Admin", sender_username="boss",
        text=tail_text, meta=meta, reply_to=reply_to,
        message_id="900")


def _rig(tmp_path: Path, **adapter_kw):
    from nomorals.agents.partner.runtime_group import RuntimeGroupMixin

    surface = GroupSurface(GroupStore(tmp_path / "g.json").load())
    adapter = _Adapter(**adapter_kw)
    mixin = RuntimeGroupMixin()
    mixin._group_surface = lambda: surface  # type: ignore[method-assign]
    mixin._group_adapter = lambda platform: adapter  # type: ignore[method-assign]
    return mixin, surface, adapter


def _text(out) -> str:
    if isinstance(out, str):
        return out
    return str(getattr(out, "text", "") or "")


def _buttons(out) -> list:
    kb = getattr(out, "buttons", None) or []
    return [pair for row in kb for pair in row]


def _warn_once(mixin, surface, msg):
    surface.handle_message(KEY, "777", username="loud", text="hi")
    return mixin._control_warn("@loud caps", msg)


def test_warn_reply_carries_four_buttons(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    out = _warn_once(mixin, surface, _msg())
    assert "1/3" in _text(out)
    btns = _buttons(out)
    assert [label for label, _ in btns] == [
        "↩️ Undo", "➕ +1", "⚠️ Warnings", "🔐 Permissions"]
    assert all("777" in cmd for _, cmd in btns)


def test_warn_undo_button_removes_the_warning(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    out = _warn_once(mixin, surface, _msg())
    undo = [cmd for label, cmd in _buttons(out) if label == "↩️ Undo"]
    assert len(undo) == 1
    tail = undo[0].split(None, 1)[1] if " " in undo[0] else ""
    done = mixin._control_unwarn(tail, _msg())
    assert "removed" in _text(done)
    member = surface.member(KEY, "777")
    assert member["warn_count"] == 0
    assert surface.strikes_for(KEY, "777")["count"] == 0


def test_warn_undo_with_nothing_to_remove_says_so(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    surface.handle_message(KEY, "777", username="loud", text="hi")
    done = mixin._control_unwarn("777", _msg())
    assert "no warnings" in _text(done)


def test_warn_plus_one_button_adds_a_warning(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    out = _warn_once(mixin, surface, _msg())
    plus = [cmd for label, cmd in _buttons(out) if label == "➕ +1"]
    assert len(plus) == 1
    tail = plus[0].split(None, 1)[1] if " " in plus[0] else ""
    out2 = mixin._control_warn(tail, _msg())
    assert "2/3" in _text(out2)
    assert surface.member(KEY, "777")["warn_count"] == 2


def test_warn_warnings_button_shows_the_record(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    out = _warn_once(mixin, surface, _msg())
    show = [cmd for label, cmd in _buttons(out)
            if label == "⚠️ Warnings"]
    assert len(show) == 1
    tail = show[0].split(None, 1)[1] if " " in show[0] else ""
    record = mixin._control_strikes(tail, _msg())
    assert "1 strike" in _text(record)


def test_warn_permissions_button_shows_live_state(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    out = _warn_once(mixin, surface, _msg())
    perms = [cmd for label, cmd in _buttons(out)
             if label == "🔐 Permissions"]
    assert len(perms) == 1
    tail = perms[0].split(None, 1)[1] if " " in perms[0] else ""
    seen = mixin._control_perms(tail, _msg())
    text = _text(seen)
    # Live Telegram status from the adapter (the rig's admin).
    assert "administrator" in text
    # The one live warning on the record — a key number, so the
    # design system renders it double-struck (𝟙), never plain.
    assert "𝟙" in text


def test_warn_step_reply_undo_targets_the_notice(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    surface.handle_message(KEY, "777", username="loud", text="hi")
    msg = _msg()
    mixin._control_warn("@loud caps", msg)
    mixin._control_warn("@loud caps", msg)
    out = mixin._control_warn("@loud caps", msg)
    assert "muted for an hour" in _text(out)
    assert any(c[0] == "restrict" for c in adapter.calls)
    undo = [cmd for label, cmd in _buttons(out) if label == "↩️ Undo"]
    assert len(undo) == 1
    assert undo[0].startswith("undonotice ")
    nid = undo[0].split(None, 1)[1]
    before = surface.strikes_for(KEY, "777")["count"]
    assert before == 3
    done = mixin._control_undonotice(nid, _msg())
    assert "lifted" in _text(done) or "undone" in _text(done)
    assert any(c[0] == "unrestrict" for c in adapter.calls)
    # Undo reverts THIS warning (the step's strike) — the two
    # earlier warnings stand, so the count drops by exactly one.
    assert surface.strikes_for(KEY, "777")["count"] == before - 1


def test_warn_buttons_fit_the_callback_budget(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    long_name = "a" * 32
    surface.handle_message(KEY, "777", username=long_name, text="hi")
    out = mixin._control_warn(f"@{long_name} caps", _msg())
    btns = _buttons(out)
    assert len(btns) == 4
    from nomorals.social.chat.tgbot_buttons import check_callback_data

    for _, cmd in btns:
        check_callback_data(cmd)  # raises when over the 47-byte budget
