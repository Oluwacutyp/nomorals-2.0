"""/fakequote — fabricated WhatsApp quote, honest Telegram absence.

Fake legs only: handler over fake adapters, adapter over a stubbed
bridge command channel, bridge shapes pinned in source. No live
bridge, no binary rebuild proof — that stays owed.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from nomorals.social.chat import control  # noqa: E402
from nomorals.social.chat.base import ChatKind, ChatMessage, ChatRef  # noqa: E402
from nomorals.social.chat.chatops import (  # noqa: E402
    CHATOPS_COMMANDS,
    parse_fakequote_args,
)
from nomorals.social.chat.whatsapp import (  # noqa: E402
    WhatsAppAdapter,
    _fake_quote_payload,
    _wa_stamp_quoted,
)

WA_GROUP = ChatRef(platform="whatsapp", chat_id="123@g.us",
                   kind=ChatKind.GROUP, title="Family")
WA_DM = ChatRef(platform="whatsapp",
                chat_id="2348011111111@s.whatsapp.net",
                kind=ChatKind.DM, title="Ada",
                peer="2348011111111@s.whatsapp.net")
TG_GROUP = ChatRef(platform="telegram", chat_id="-100123",
                   kind=ChatKind.GROUP, title="TG")


def _msg(chat, *, meta=None, reply_to=""):
    return ChatMessage(chat=chat, incoming=True, text="",
                       sender="Owner", sender_id="111",
                       message_id="c1", reply_to=reply_to,
                       meta=meta or {})


def _runtime(tmp_path):
    from nomorals.agents.partner.runtime_chatops import (
        RuntimeChatOpsMixin,
    )
    from nomorals.agents.partner.runtime_provision import (
        RuntimeProvisionMixin,
    )

    sends = []

    class _WA:
        name = "whatsapp"

        def send(self, chat, text, *, fake_quote=None, **kw):
            sends.append((chat, text, fake_quote))
            return SimpleNamespace(ok=True, error="")

    class _RT(RuntimeChatOpsMixin, RuntimeProvisionMixin):
        pass

    rt = object.__new__(_RT)
    rt.context = SimpleNamespace(
        db=None,
        settings=SimpleNamespace(workspace_dir=str(tmp_path)))
    rt.gateway = SimpleNamespace(
        adapters={"whatsapp": _WA()}, send=lambda *a: None)
    rt._housekeeping_beat = lambda **kw: None
    return rt, sends


def test_parse_fakequote_args():
    assert parse_fakequote_args("i owe you | noted") == (
        "i owe you", "noted")
    assert parse_fakequote_args("a | b | c") == ("a", "b | c")
    assert parse_fakequote_args("no separator") is None
    assert parse_fakequote_args(" | reply") is None
    assert parse_fakequote_args("quoted | ") is None
    assert parse_fakequote_args("x" * 1001 + " | y") is None


def test_registry_owner_only():
    assert "fakequote" in CHATOPS_COMMANDS
    assert "fakequote" in control.CONTROL_COMMANDS
    assert "fakequote" in control.COMMAND_DETAILS
    assert "fakequote" in control.LIST_ONELINERS
    assert "fakequote" not in control.PUBLIC_COMMANDS
    assert control.caller_may_run("fakequote", is_owner=True)
    assert not control.caller_may_run("fakequote", is_owner=False)


def test_handler_reply_attribution_no_phone(tmp_path):
    rt, sends = _runtime(tmp_path)
    out = rt._control_chatops(
        "fakequote", "i owe you lunch | collecting friday",
        _msg(WA_GROUP, reply_to="m9", meta={
            "quoted_participant": "2348099990000@s.whatsapp.net"}))
    assert out == "sent under the fabricated quote."
    assert "2348099990000" not in out
    assert len(sends) == 1
    _chat, text, fq = sends[0]
    assert text == "collecting friday"
    assert fq == {"participant": "2348099990000@s.whatsapp.net",
                  "text": "i owe you lunch"}


def test_handler_mention_and_dm_partner(tmp_path):
    rt, sends = _runtime(tmp_path)
    out = rt._control_chatops(
        "fakequote", "soon | define soon",
        _msg(WA_GROUP, meta={"envelope": {
            "mentions": ["555@s.whatsapp.net"]}}))
    assert "sent" in out
    assert sends[-1][2]["participant"] == "555@s.whatsapp.net"
    out = rt._control_chatops("fakequote", "hi | hello",
                              _msg(WA_DM))
    assert "sent" in out
    assert sends[-1][2]["participant"] == WA_DM.peer


def test_handler_group_no_person_refuses(tmp_path):
    rt, sends = _runtime(tmp_path)
    out = rt._control_chatops("fakequote", "words | reply",
                              _msg(WA_GROUP))
    assert "won't guess" in out and sends == []


def test_handler_telegram_honest_absence(tmp_path):
    rt, sends = _runtime(tmp_path)
    out = rt._control_chatops("fakequote", "words | reply",
                              _msg(TG_GROUP))
    assert "can't fabricate" in out and sends == []


def test_payload_normalizes_and_mints_stanza():
    fq = _fake_quote_payload(
        {"participant": "1@s.whatsapp.net", "text": " hi "})
    assert fq["text"] == "hi"
    assert len(fq["stanza_id"]) == 32
    assert fq["stanza_id"].isalnum()
    assert _fake_quote_payload(
        {"participant": "12345", "text": "hi"}) is None
    assert _fake_quote_payload(
        {"participant": "1@s.whatsapp.net", "text": ""}) is None
    assert _fake_quote_payload(None) is None


def test_stamp_quoted_participant():
    msg = _msg(WA_GROUP)
    _wa_stamp_quoted(msg, {
        "quoted_participant": "9@s.whatsapp.net",
        "quoted_text": "hello"})
    assert msg.meta["quoted_participant"] == "9@s.whatsapp.net"
    assert msg.meta["quoted_text"] == "hello"


def _adapter(tmp_path):
    a = WhatsAppAdapter(outbox_dir=str(tmp_path / "outbox"))
    a.connected.set()
    a.bridge_build = {"fake_quote": True}
    reqs = []

    def fake_cmd(req):
        reqs.append(req)
        return {"ok": True, "message_id": "m1"}

    a._send_cmd = fake_cmd
    return a, reqs


def test_adapter_request_carries_fake_quote(tmp_path):
    a, reqs = _adapter(tmp_path)
    result, known = a._send_text_outcome(
        WA_GROUP, "collecting friday",
        fake_quote={"participant": "9@s.whatsapp.net",
                    "text": "i owe you lunch"})
    assert result.ok and known
    assert reqs[0]["fake_quote"]["participant"] == \
        "9@s.whatsapp.net"
    assert reqs[0]["fake_quote"]["text"] == "i owe you lunch"
    assert reqs[0]["fake_quote"]["stanza_id"]


def test_adapter_old_bridge_refuses_never_plain(tmp_path):
    a, reqs = _adapter(tmp_path)
    a.bridge_build = {"interactive_verbs": True}
    result, known = a._send_text_outcome(
        WA_GROUP, "reply",
        fake_quote={"participant": "9@s.whatsapp.net",
                    "text": "words"})
    assert not result.ok and known
    assert "no fabricated-quote verb" in result.error
    assert reqs == []  # nothing dispatched unquoted


def test_adapter_invalid_quote_refuses(tmp_path):
    a, reqs = _adapter(tmp_path)
    result, _known = a._send_text_outcome(
        WA_GROUP, "reply",
        fake_quote={"participant": "123", "text": "words"})
    assert not result.ok and reqs == []


def test_bridge_sources_fabricate_context():
    root = Path(__file__).resolve().parent.parent
    js = (root / "bridge/whatsapp-bridge.mjs").read_text()
    assert "fake_quote: true" in js
    assert "opts.quoted = {" in js
    assert "quoted_participant" in js
    go = (root / "bridge/gobridge/messages.go").read_text()
    assert "func fakeQuoteContext" in go
    assert "QuotedMessage:" in go
    assert "quoted_participant" in go
    main = (root / "bridge/gobridge/main.go").read_text()
    assert '"fake_quote"' in main
