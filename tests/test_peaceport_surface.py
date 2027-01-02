"""Peaceport owner surface — slash/NL doors for the 7 verbs.

The bridge shapes shipped adapter-only (buried capability);
these pin the reachable surface: registry/help/parity, pure
parsers, plain-words doors, handler routing over fake adapters,
honest non-WhatsApp refusal, and the Go mirror's presence.
No live bridge — phone tap-through stays owed.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from nomorals.social.chat import control  # noqa: E402
from nomorals.social.chat.base import (  # noqa: E402
    ChatKind,
    ChatMessage,
    ChatRef,
)
from nomorals.social.chat.chatops import (  # noqa: E402
    CHATOPS_COMMANDS,
    PEACEPORT_ALIASES,
    PEACEPORT_COMMANDS,
    parse_adminbadge_args,
    parse_bizpills_args,
    parse_btnicon_args,
    parse_nativeform_args,
    parse_statusreactpost_args,
    parse_voalbum_args,
    parse_webview_args,
    plain_peaceport_tail,
)

ROOT = Path(__file__).resolve().parent.parent
WA_GROUP = ChatRef(platform="whatsapp", chat_id="123@g.us",
                   kind=ChatKind.GROUP, title="Family")
WA_DM = ChatRef(platform="whatsapp",
                chat_id="2348011111111@s.whatsapp.net",
                kind=ChatKind.DM, title="Ada",
                peer="2348011111111@s.whatsapp.net")
TG_GROUP = ChatRef(platform="telegram", chat_id="-100123",
                   kind=ChatKind.GROUP, title="TG")


def _msg(chat, *, media=None, meta=None):
    return ChatMessage(chat=chat, incoming=True, text="",
                       sender="Owner", sender_id="111",
                       message_id="c1", media=media or [],
                       meta=meta or {})


def _runtime(tmp_path):
    from nomorals.agents.partner.runtime_chatops import (
        RuntimeChatOpsMixin,
    )
    from nomorals.agents.partner.runtime_provision import (
        RuntimeProvisionMixin,
    )

    calls = []

    class _WA:
        name = "whatsapp"

        def __getattr__(self, verb):
            def _call(*args, **kwargs):
                calls.append((verb, args, kwargs))
                return {"ok": True, "mode": "pills",
                        "session": "abc123"}
            return _call

    class _RT(RuntimeChatOpsMixin, RuntimeProvisionMixin):
        pass

    rt = object.__new__(_RT)
    rt.context = SimpleNamespace(
        db=None,
        settings=SimpleNamespace(workspace_dir=str(tmp_path)))
    rt.gateway = SimpleNamespace(
        adapters={"whatsapp": _WA()}, send=lambda *a: None)
    rt._housekeeping_beat = lambda **kw: None
    return rt, calls


def test_registry_owner_only_and_help():
    for kind in PEACEPORT_COMMANDS:
        assert kind in CHATOPS_COMMANDS
        assert kind in control.CONTROL_COMMANDS
        assert kind in control.COMMAND_DETAILS
        assert kind in control.LIST_ONELINERS
        assert kind not in control.PUBLIC_COMMANDS
        assert control.caller_may_run(kind, is_owner=True)
        assert not control.caller_may_run(kind, is_owner=False)
    for alias, kind in PEACEPORT_ALIASES.items():
        assert control.LEGACY_COMMAND_ALIASES[alias] == kind
        parsed = control.parse_control("/" + alias + " x")
        assert parsed is not None and parsed.kind == kind


def test_parsers():
    tpl = parse_nativeform_args("feedback")
    assert tpl["ok"] and tpl["title"] == "Feedback"
    custom = parse_nativeform_args("Survey | Name | Size: S/M/L")
    assert custom["ok"] and custom["fields"][1]["options"] == [
        "S", "M", "L"]
    assert not parse_nativeform_args("Title")["ok"]
    assert not parse_nativeform_args(
        "T | a | b | c | d | e | f")["ok"]
    assert parse_webview_args(
        "https://example.com Open")["label"] == "Open"
    assert not parse_webview_args("http://example.com")["ok"]
    btn = parse_btnicon_args("Pick | Rate:REVIEW | Offer")
    assert btn["ok"] and btn["buttons"][0]["icon"] == "REVIEW"
    assert btn["buttons"][1]["icon"] == "DEFAULT"
    assert not parse_btnicon_args("Pick")["ok"]
    assert parse_bizpills_args("")["number"] == ""
    assert parse_bizpills_args(
        "+2348012345678 Shop")["name"] == "Shop"
    assert not parse_bizpills_args("08012345678")["ok"]
    assert parse_adminbadge_args("on DEVON") == {
        "ok": True, "on": True, "label": "DEVON"}
    assert parse_adminbadge_args("clear")["label"] == ""
    assert not parse_adminbadge_args("maybe")["ok"]
    post = parse_statusreactpost_args("🔥 @2348012345678 luck")
    assert post["ok"] and post["audience"] == [
        "2348012345678@s.whatsapp.net"]
    assert post["caption"] == "luck"
    assert not parse_statusreactpost_args("🔥 luck")["ok"]
    assert parse_voalbum_args("a.jpg b.mp4")["ok"]
    assert parse_voalbum_args("")["items"] == []
    assert not parse_voalbum_args("a.jpg")["ok"]
    assert not parse_voalbum_args("a.txt b.jpg")["ok"]


def test_plain_doors_exact_grammar():
    assert plain_peaceport_tail("nativeform feedback") == (
        "nativeform", "feedback")
    assert plain_peaceport_tail(".waform order") == (
        "nativeform", "order")
    assert plain_peaceport_tail(
        "webview https://example.com") is not None
    assert plain_peaceport_tail("webview my site") is None
    assert plain_peaceport_tail("adminbadge on DEVON") == (
        "adminbadge", "on DEVON")
    assert plain_peaceport_tail("badge of honour") is None
    assert plain_peaceport_tail("album of photos") is None
    assert plain_peaceport_tail("voalbum a.jpg b.jpg") == (
        "voalbum", "a.jpg b.jpg")
    assert plain_peaceport_tail(
        "btnicon Pick | Rate:REVIEW") is not None
    assert plain_peaceport_tail("pills are bitter") is None
    assert plain_peaceport_tail("bizpills") == ("bizpills", "")
    assert plain_peaceport_tail(
        "bizpills +2348012345678") is not None
    assert plain_peaceport_tail("the album drops friday") is None


def test_handler_routes_all_seven(tmp_path):
    rt, calls = _runtime(tmp_path)
    out = rt._control_chatops("nativeform", "feedback",
                              _msg(WA_GROUP))
    assert "form" in out and calls[-1][0] == "send_native_form"
    out = rt._control_chatops(
        "webview", "https://example.com Open", _msg(WA_GROUP))
    assert "webview" in out and calls[-1][0] == "send_webview"
    out = rt._control_chatops(
        "btnicon", "Pick | Rate:REVIEW", _msg(WA_GROUP))
    assert "icon button" in out
    assert calls[-1][0] == "send_icon_buttons"
    out = rt._control_chatops("bizpills", "", _msg(WA_DM))
    assert "pills" in out and calls[-1][0] == "send_biz_pills"
    assert "2348011111111" not in out
    out = rt._control_chatops("adminbadge", "on DEVON",
                              _msg(WA_GROUP))
    assert "DEVON" in out and calls[-1][0] == "admin_badge"
    media = [SimpleNamespace(path="/tmp/a.jpg", kind="image")]
    out = rt._control_chatops(
        "statusreactpost", "🔥 @2348012345678",
        _msg(WA_DM, media=media))
    assert "status posted" in out
    assert calls[-1][0] == "status_reaction_post"
    assert calls[-1][2]["audience"] == [
        "2348012345678@s.whatsapp.net"]
    out = rt._control_chatops("voalbum", "a.jpg b.mp4",
                              _msg(WA_GROUP))
    assert "album" in out and calls[-1][0] == "send_vo_album"


def test_handler_honest_refusals(tmp_path):
    rt, calls = _runtime(tmp_path)
    out = rt._control_chatops("nativeform", "feedback",
                              _msg(TG_GROUP))
    assert "WhatsApp shape" in out and calls == []
    out = rt._control_chatops("webview", "http://x.com",
                              _msg(WA_GROUP))
    assert "https" in out and calls == []
    out = rt._control_chatops(
        "statusreactpost", "🔥 @2348012345678", _msg(WA_DM))
    assert "rides media" in out and calls == []
    out = rt._control_chatops("voalbum", "", _msg(WA_GROUP))
    assert "2..10" in out and calls == []


def test_go_mirror_and_capability():
    go = (ROOT / "bridge" / "gobridge" / "peaceport.go").read_text()
    for verb in ("send_native_form", "send_webview",
                 "send_icon_buttons", "send_biz_pills",
                 "admin_badge", "status_reaction_post",
                 "send_vo_album"):
        assert verb in go
    # The one honest Go refusal names its reason + route.
    assert "per-post status" in go and "Node/Baileys" in go
    main = (ROOT / "bridge" / "gobridge" / "main.go").read_text()
    assert '"peaceport_verbs"' in main
    messages = (ROOT / "bridge" / "gobridge"
                / "messages.go").read_text()
    assert "handlePeacePortCommand" in messages
    assert "form_message" in messages
    rebuild = (ROOT / "nomorals" / "social" / "chat"
               / "whatsapp_bridge_rebuild.py").read_text()
    assert '"peaceport_verbs"' in rebuild
