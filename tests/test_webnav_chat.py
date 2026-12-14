"""`/webnav` chat command — catalog, owner gate, dispatch, help (fake driver)."""
from __future__ import annotations

import contextlib
import tempfile
from typing import Any

from nomorals.agents.context import build_context
from nomorals.agents.partner_runtime import PartnerRuntime
from nomorals.core.config import load_settings
from nomorals.social.chat.base import (
    ChatAdapter,
    ChatKind,
    ChatMessage,
    ChatRef,
    SendResult,
)
from nomorals.social.chat.gateway import ChatGateway
from tests.registry_census import CONTROL_COMMAND_CENSUS


class FakeTelegramAdapter(ChatAdapter):
    def __init__(self, name: str = "telegram") -> None:
        super().__init__(media_dir="/tmp/nm-test-media")
        self.name = name
        self.sent: list[tuple[str, str]] = []

    def run(self, handler: Any) -> None:
        pass

    def send(self, chat: ChatRef, text: str, *, reply_to: str = "",
             buttons: Any = None, parse_mode: str = "") -> SendResult:
        self.sent.append((chat.chat_id, text))
        return SendResult(ok=True, platform=self.name,
                          message_id=f"m{len(self.sent)}")


def _make_runtime() -> tuple[PartnerRuntime, FakeTelegramAdapter,
                             tempfile.TemporaryDirectory]:
    tmp = tempfile.TemporaryDirectory(prefix="nm-webnav-chat-")
    settings = load_settings(overrides={
        "home": tmp.name,
        "partner.platforms": "telegram",
        "partner.owner_chats": "telegram:111",
        "partner.enabled": "false",
    })
    context = build_context(settings, with_executor=False, with_tools=False)
    adapter = FakeTelegramAdapter("telegram")
    gateway = ChatGateway({"telegram": adapter}, db=context.db)
    runtime = PartnerRuntime(context, gateway=gateway)
    return runtime, adapter, tmp


def _owner_msg(text: str = "/webnav https://example.com") -> ChatMessage:
    return ChatMessage(
        chat=ChatRef(platform="telegram", chat_id="111", kind=ChatKind.DM),
        incoming=True, text=text, sender="owner",
        sender_id="111", meta={"is_owner": True})


def _stranger_msg(text: str = "/webnav https://example.com") -> ChatMessage:
    return ChatMessage(
        chat=ChatRef(platform="telegram", chat_id="999", kind=ChatKind.DM),
        incoming=True, text=text, sender="stranger",
        sender_id="999", meta={})


def _teardown(runtime: PartnerRuntime, tmp: tempfile.TemporaryDirectory) -> None:
    with contextlib.suppress(Exception):
        runtime.stop()
    with contextlib.suppress(Exception):
        runtime.context.close()
    tmp.cleanup()


def test_webnav_in_chat_catalog_owner_only():
    from nomorals.social.chat.control import (
        COMMAND_DETAILS,
        CONTROL_COMMANDS,
        LIST_GROUPS,
        LIST_ONELINERS,
        PUBLIC_COMMANDS,
        caller_may_run,
    )

    assert len(CONTROL_COMMANDS) == CONTROL_COMMAND_CENSUS
    assert "webnav" in CONTROL_COMMANDS
    assert "webnav" not in PUBLIC_COMMANDS  # owner-only by default
    assert caller_may_run("webnav", True) is True
    assert caller_may_run("webnav", False) is False
    assert "webnav" in COMMAND_DETAILS
    assert "/webnav" in COMMAND_DETAILS["webnav"]["usage"]
    assert "webnav" in LIST_ONELINERS
    listed = [k for _t, ks in LIST_GROUPS for k in ks]
    assert "webnav" in listed
    assert len(listed) == len(set(listed))


def test_webnav_help_pages_name_it():
    from nomorals.social.chat.control import detailed_help, list_catalog

    assert "/webnav" in detailed_help("webnav")
    assert "/webnav" in list_catalog()


def test_webnav_owner_runs_via_dispatch(monkeypatch):
    import nomorals.tools.webnav as wv

    seen: dict = {}

    def fake_run(url, steps, **kwargs):
        seen["url"] = url
        seen["steps"] = steps
        return {"ok": True, "url": url, "title": "Example Domain",
                "steps": [{"step": {"action": "extract", "kind": "links"},
                           "ok": True, "kind": "links",
                           "items": ["https://www.iana.org/domains/example"],
                           "count": 1}],
                "text": "webnav: https://example.com — Example Domain\n"
                        "  ✓ extract links: 1 item(s)"}

    monkeypatch.setattr(wv, "webnav_run", fake_run)
    runtime, _adapter, tmp = _make_runtime()
    try:
        reply = runtime._handle_control_inner(
            "/webnav https://example.com extract links", "telegram:111",
            message=_owner_msg("/webnav https://example.com extract links"))
        assert "Example Domain" in reply
        assert "iana.org" in reply
        assert seen["url"] == "https://example.com"
        assert [s["action"] for s in seen["steps"]] == ["extract"]
    finally:
        _teardown(runtime, tmp)


def test_webnav_non_owner_denied_at_dispatch():
    runtime, adapter, tmp = _make_runtime()
    try:
        reply = runtime._handle_control_inner(
            "/webnav https://example.com", "telegram:999",
            message=_stranger_msg())
        assert "just for the owner" in reply
        assert adapter.sent == []
    finally:
        _teardown(runtime, tmp)


def test_webnav_bare_shows_help():
    runtime, _adapter, tmp = _make_runtime()
    try:
        reply = runtime._control_webnav("", chat_key="telegram:111",
                                        message=_owner_msg("/webnav"))
        assert "/webnav <url>" in reply
    finally:
        _teardown(runtime, tmp)


def test_webnav_handler_failure_is_short_not_a_trace(monkeypatch):
    import nomorals.tools.webnav as wv

    def boom(url, steps, **kwargs):
        raise RuntimeError("chromium died")

    monkeypatch.setattr(wv, "webnav_run", boom)
    runtime, _adapter, tmp = _make_runtime()
    try:
        reply = runtime._control_webnav(
            "https://example.com", chat_key="telegram:111",
            message=_owner_msg())
        assert reply == "webnav: failed (chromium died)"
        assert "Traceback" not in reply
    finally:
        _teardown(runtime, tmp)
