"""setprefix / echo / statusmention (WhatsApp-bot parity).

Real departments, not doors onto nothing: setprefix persists
ONE extra command prefix honoured by parse_control (slash and
plain words never stop working); echo repeats the owner's
words into the chat over the chatops send home (standing stop
+ journal on personal surfaces); statusmention posts a WA
status whose @numbers ride as real mentionedJid mentions on
both bridges. Owner-only throughout; plain + dot + slash
forms claim at intake with exact grammar.
"""
from __future__ import annotations

import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from nomorals.social.chat import control  # noqa: E402
from nomorals.social.chat.base import (  # noqa: E402
    ChatKind, ChatMessage, ChatRef)
from nomorals.social.chat.chatops import (  # noqa: E402
    CHATOPS_COMMANDS, plain_door_tail, status_mention_jids)

WA_DM = ChatRef(platform="whatsapp",
                chat_id="2348011111111@s.whatsapp.net",
                kind=ChatKind.DM, title="Ada",
                peer="2348011111111@s.whatsapp.net")
TG_DM = ChatRef(platform="telegram", chat_id="777",
                kind=ChatKind.DM, title="Bob", peer="777")
KINDS = ("setprefix", "echo", "statusmention")


def _msg(chat, **kw):
    return ChatMessage(chat=chat, incoming=True,
                       sender_id="111", message_id="c1", **kw)


def test_registry_and_owner_only():
    for kind in KINDS:
        assert kind in CHATOPS_COMMANDS
        assert kind in control.CONTROL_COMMANDS
        assert kind in control.COMMAND_DETAILS
        assert kind in control.LIST_ONELINERS
        assert kind not in control.PUBLIC_COMMANDS
        assert control.command_scope(kind) == "personal"
        assert control.caller_may_run(kind, is_owner=True)
        assert not control.caller_may_run(kind, is_owner=False)
        homes = [m for _n, m in control.LIST_GROUPS
                 if kind in m]
        assert len(homes) == 1


def test_plain_grammar_exact():
    assert plain_door_tail("setprefix !") == ("setprefix", "!")
    assert plain_door_tail(".setprefix .") == ("setprefix", ".")
    assert plain_door_tail("setprefix") == ("setprefix", "")
    assert plain_door_tail("setprefix reset") == (
        "setprefix", "reset")
    assert plain_door_tail("setprefix is a word") is None
    assert plain_door_tail("echo Keep Case") == (
        "echo", "Keep Case")
    assert plain_door_tail(".echo hi") == ("echo", "hi")
    assert plain_door_tail("echo") is None
    assert plain_door_tail(
        "statusmention @2348012345678 yo") == (
        "statusmention", "@2348012345678 yo")
    assert plain_door_tail("statusmention yo") is None
    assert plain_door_tail("statusmention @ada yo") is None
    assert plain_door_tail("hello there") is None


def test_mention_jids_dedupe_and_shape():
    assert status_mention_jids(
        "@2348012345678 @2348012345678 @ada @123") == [
        "2348012345678@s.whatsapp.net"]
    assert status_mention_jids("no mentions") == []


def test_setprefix_persists_and_parse_honours(
        tmp_path, monkeypatch):
    monkeypatch.setenv(
        "NM_COMMAND_PREFIX_STORE",
        str(tmp_path / "prefix.json"))
    assert control.command_prefix() == "/"
    assert control.parse_control("!help") is None
    ok, got = control.set_command_prefix("!")
    assert (ok, got) == (True, "!")
    assert control.command_prefix() == "!"
    assert control.parse_control("!help").kind == "help"
    assert control.parse_control("!echo hi").tail == "hi"
    # slash never stops working; chat opening with ! and no
    # real command never claims
    assert control.parse_control("/help").kind == "help"
    assert control.parse_control("!nosuchcmd") is None
    assert control.parse_control("! wow") is None
    ok, reason = control.set_command_prefix("ab")
    assert not ok and "can't be a prefix" in reason
    assert control.command_prefix() == "!"  # unchanged
    ok, got = control.set_command_prefix("reset")
    assert (ok, got) == (True, "/")
    assert control.parse_control("!help") is None


class _FakeAdapter:
    def __init__(self):
        self.calls = []

    def send(self, chat, text):
        self.calls.append(("send", chat.chat_id, text))
        return SimpleNamespace(ok=True, error="",
                               message_id="m42")

    def send_status(self, text, media_path="", caption="",
                    mentions=None):
        self.calls.append(("send_status", text, media_path,
                           caption, list(mentions or [])))
        return {"ok": True, "message_id": "s42"}


def _runtime(tmp_path, adapters):
    from nomorals.agents.partner.runtime_chatops import (
        RuntimeChatOpsMixin)
    from nomorals.social.pairing import (
        AccountRecord, PairingRegistry)
    from nomorals.social.personal import (
        PersonalSurfaces, PersonalVault)

    registry = PairingRegistry(tmp_path / "paired.json")
    for platform in ("whatsapp", "telegram"):
        registry.upsert(AccountRecord(
            id=f"{platform}:owner", platform=platform,
            identity="owner", status="linked", created_at=1.0))
    personal = PersonalSurfaces(
        registry, PersonalVault(tmp_path / "personal"))
    svc = {"registry": registry, "personal": personal}

    class _RT(RuntimeChatOpsMixin):
        pass

    rt = object.__new__(_RT)
    rt._adapter_for = lambda platform: adapters.get(platform)
    rt._pairing_personal = lambda: svc
    return rt, registry, personal


def test_echo_wa_sends_and_journals(tmp_path):
    wa = _FakeAdapter()
    rt, _reg, personal = _runtime(tmp_path, {"whatsapp": wa})
    out = rt._control_chatops("echo", "we move at dawn",
                              _msg(WA_DM))
    assert out == "echoed."
    assert wa.calls == [("send", WA_DM.chat_id,
                         "we move at dawn")]
    kinds = [r["kind"] for r in
             personal.vault.journal("whatsapp:owner")]
    assert "message_echo_sent" in kinds


def test_echo_bare_usage_and_standing_stop(tmp_path):
    wa = _FakeAdapter()
    rt, registry, _p = _runtime(tmp_path, {"whatsapp": wa})
    assert "usage: echo" in rt._control_chatops(
        "echo", "", _msg(WA_DM))
    registry.set_owner_stopped("whatsapp", True)
    out = rt._control_chatops("echo", "hi", _msg(WA_DM))
    assert "standing stop" in out and wa.calls == []


def test_statusmention_posts_with_mentions(tmp_path):
    wa = _FakeAdapter()
    rt, _reg, personal = _runtime(tmp_path, {"whatsapp": wa})
    out = rt._control_chatops(
        "statusmention", "@2348012345678 happy birthday!",
        _msg(WA_DM))
    assert "mentioning 1 person" in out
    assert "2348012345678" not in out  # no number leak
    assert wa.calls == [(
        "send_status", "@2348012345678 happy birthday!", "",
        "", ["2348012345678@s.whatsapp.net"])]
    kinds = [r["kind"] for r in
             personal.vault.journal("whatsapp:owner")]
    assert kinds  # status post journaled


def test_statusmention_refusals_honest(tmp_path):
    wa = _FakeAdapter()
    rt, registry, _p = _runtime(
        tmp_path, {"whatsapp": wa, "telegram": _FakeAdapter()})
    assert "usage: statusmention" in rt._control_chatops(
        "statusmention", "no one named", _msg(WA_DM))
    assert "WhatsApp shape" in rt._control_chatops(
        "statusmention", "@2348012345678 hi", _msg(TG_DM))
    registry.set_owner_stopped("whatsapp", True)
    out = rt._control_chatops(
        "statusmention", "@2348012345678 hi", _msg(WA_DM))
    assert "standing stop" in out and wa.calls == []


def test_setprefix_handler_words(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "NM_COMMAND_PREFIX_STORE",
        str(tmp_path / "prefix.json"))
    rt, _reg, _p = _runtime(tmp_path, {})
    assert "/ only" in rt._chatops_setprefix("")
    assert "prefix set: !" in rt._chatops_setprefix("!")
    assert "/ and !" in rt._chatops_setprefix("")
    assert "can't be a prefix" in rt._chatops_setprefix("ab")
    assert "prefix reset" in rt._chatops_setprefix("reset")


def test_adapter_payload_carries_mentions():
    from nomorals.social.chat.whatsapp import WhatsAppAdapter
    sent = {}
    adapter = object.__new__(WhatsAppAdapter)
    adapter._admin_cmd = lambda verb, payload, timeout=0: (
        sent.update(verb=verb, payload=payload)
        or {"ok": True})
    verdict = adapter.send_status(
        "@2348012345678 hi",
        mentions=["2348012345678@s.whatsapp.net"])
    assert verdict["ok"]
    assert sent["verb"] == "status_send"
    assert sent["payload"]["mentions"] == [
        "2348012345678@s.whatsapp.net"]
