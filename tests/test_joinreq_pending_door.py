"""Join-request pending/approve surface (WhatsApp-bot parity).

The §28 queue existed behind /joinq, but the list showed no id
or number, so a typed decision had nothing to aim at, and the
peer-bot words (pending / joinreq / approveall / rejectall)
were silent no-replies.  Pins: hidden alias doors resolving
onto /joinq with its scope unchanged, the numbered FIFO list,
approve/decline by number and by @username, reject as a
decline synonym, bulk doors, and honest refusal on a selector
that is not waiting.
"""
from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace

from nomorals.social.chat.control import (
    COMMAND_DETAILS,
    CONTROL_COMMANDS,
    PEER_ALIAS_COMMANDS,
    PUBLIC_COMMANDS,
    command_scope,
    parse_control,
    resolve_peer_alias,
)
from nomorals.social.chat.group_surface import GroupStore, GroupSurface

KEY = "telegram-bot:-1001"
NOW = 1_800_000_000.0


class _BotAdapter:
    name = "telegram-bot"

    def __init__(self):
        self.calls: list = []

    def admin_member(self, chat, user_id):
        return {"status": "administrator"}

    def admin_join_request(self, chat, user_id, approve):
        self.calls.append(("join_request", user_id, approve))
        return {"ok": True}

    def admin_ban(self, chat, user_id):
        self.calls.append(("ban", user_id))
        return {"ok": True}


def _msg():
    return SimpleNamespace(
        chat=SimpleNamespace(key=KEY, platform="telegram-bot",
                             kind="group", title="Builders",
                             chat_id="-1001"),
        sender_id="admin1", sender="Admin",
        sender_username="boss", text="", meta={}, reply_to="",
        message_id="900")


def _rig(tmp_path: Path):
    from nomorals.agents.partner.runtime_group import RuntimeGroupMixin

    surface = GroupSurface(GroupStore(tmp_path / "g.json").load())
    crit = {name: False for name in (
        "username", "photo", "firstname", "lastname", "hygiene",
        "banned", "bots")}
    crit["username"] = True
    surface.update_settings(KEY, acceptance={
        "mode": "request", "auto_approve": False,
        "criteria": crit})
    bot = _BotAdapter()
    mixin = RuntimeGroupMixin()
    mixin._group_surface = lambda: surface  # type: ignore
    mixin._group_adapter = lambda platform: bot  # type: ignore
    mixin.gateway = SimpleNamespace(  # type: ignore
        send=lambda *a, **k: None,
        adapters={"telegram-bot": bot})
    return mixin, surface, bot


def _request(surface, user_id, username, name, ts):
    return surface.acceptance_on_request(KEY, {
        "user_id": user_id, "username": username,
        "first_name": name, "last_name": "", "name": name,
        "is_bot": False, "has_photo": True,
        "previously_banned": False, "whitelisted": False,
        "filter_words": []}, now=ts)


def _plain(out):
    return getattr(out, "text", out) or ""


# ── alias doors ───────────────────────────────────────────────

def test_pending_doors_hidden_and_resolve_to_joinq():
    for alias in ("pending", "joinreq", "joinrequests",
                  "approveall", "declineall", "rejectall"):
        assert alias in PEER_ALIAS_COMMANDS
        assert alias not in CONTROL_COMMANDS
        assert alias not in COMMAND_DETAILS
        assert alias not in PUBLIC_COMMANDS
    assert resolve_peer_alias("pending", "") == ("joinq", "")
    assert resolve_peer_alias("pending", "approve 1") == (
        "joinq", "approve 1")
    assert resolve_peer_alias("joinreq", "decline @ada") == (
        "joinq", "decline @ada")
    assert resolve_peer_alias("approveall", "") == (
        "joinq", "approve all")
    assert resolve_peer_alias("rejectall", "") == (
        "joinq", "decline all")
    assert resolve_peer_alias("declineall", "") == (
        "joinq", "decline all")


def test_pending_doors_parse_with_joinq_scope():
    for text, tail in (("/pending", ""), ("/joinreq", ""),
                       ("/pending approve 1", "approve 1"),
                       ("/approveall", "approve all"),
                       ("/rejectall", "decline all")):
        cmd = parse_control(text)
        assert cmd is not None and cmd.kind == "joinq", text
        assert cmd.tail == tail, text
        assert command_scope(cmd.kind, cmd.tail) == \
            command_scope("joinq", tail)


# ── numbered pending list + decisions ─────────────────────────

def test_pending_list_is_numbered_fifo(tmp_path):
    mixin, surface, _bot = _rig(tmp_path)
    _request(surface, "42", "ada", "Ada", NOW)
    _request(surface, "43", "bob", "Bob", NOW + 60)
    listing = _plain(mixin._control_joinq("", _msg()))
    assert "1. Ada" in listing or "1. @ada" in listing
    assert "2. Bob" in listing or "2. @bob" in listing
    assert listing.index("1.") < listing.index("2.")
    assert "approve 1" in listing


def test_approve_by_number_admits_oldest(tmp_path):
    mixin, surface, bot = _rig(tmp_path)
    _request(surface, "42", "ada", "Ada", NOW)
    _request(surface, "43", "bob", "Bob", NOW + 60)
    reply = mixin._control_joinq("approve 1", _msg())
    assert "approved" in reply or "admitted" in reply
    assert ("join_request", "42", True) in bot.calls
    assert len(surface.acceptance_queue(KEY)) == 1


def test_reject_by_username_declines(tmp_path):
    mixin, surface, bot = _rig(tmp_path)
    _request(surface, "42", "ada", "Ada", NOW)
    _request(surface, "43", "bob", "Bob", NOW + 60)
    reply = mixin._control_joinq("reject @bob", _msg())
    assert "declined" in reply or "refused" in reply \
        or "Bob" in reply
    assert ("join_request", "43", False) in bot.calls
    queue = surface.acceptance_queue(KEY)
    assert [r["user_id"] for r in queue] == ["42"]


def test_unknown_number_refused_honestly(tmp_path):
    mixin, surface, bot = _rig(tmp_path)
    _request(surface, "42", "ada", "Ada", NOW)
    reply = mixin._control_joinq("approve 9", _msg())
    assert "isn't waiting anymore" in reply
    assert bot.calls == []
    assert len(surface.acceptance_queue(KEY)) == 1


def test_approve_all_via_bulk_tail(tmp_path):
    mixin, surface, bot = _rig(tmp_path)
    _request(surface, "42", "ada", "Ada", NOW)
    _request(surface, "43", "bob", "Bob", NOW + 60)
    mixin._control_joinq("approve all", _msg())
    assert ("join_request", "42", True) in bot.calls
    assert ("join_request", "43", True) in bot.calls
    assert surface.acceptance_queue(KEY) == []
    assert "empty" in _plain(mixin._control_joinq("", _msg()))


def test_raw_id_still_decides(tmp_path):
    mixin, surface, bot = _rig(tmp_path)
    out = _request(surface, "42", "ada", "Ada", time.time())
    reply = mixin._control_joinq(
        f"approve {out['request_id']}", _msg())
    assert "approved" in reply or "admitted" in reply
    assert ("join_request", "42", True) in bot.calls
