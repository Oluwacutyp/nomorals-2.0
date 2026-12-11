"""Top-level /takeover command (2026-12-02 owner report).

The owner typed /takeover and it did not work — because no such
command existed: parse_control returned None for the unknown slash
and the message fell through to ordinary chat, answering with
silence (handle_control returned ""). /takeover is now a top-level
alias of /browser takeover (same handler, same owner-only gate),
and a takeover link that cannot open from the owner's phone leads
with that fact instead of trailing it after the link.
"""
from __future__ import annotations

import contextlib
import tempfile
from typing import Any

import pytest

from nomorals.agents.context import build_context
from nomorals.agents.partner_runtime import PartnerRuntime
from nomorals.browser.sessions import register_service
from nomorals.core.config import load_settings
from nomorals.social.chat.base import (
    ChatAdapter,
    ChatKind,
    ChatMessage,
    ChatRef,
    SendResult,
)
from nomorals.social.chat.control import (
    _HELP_GROUPS,
    COMMAND_DETAILS,
    CONTROL_COMMANDS,
    LIST_GROUPS,
    LIST_ONELINERS,
    detailed_help,
    help_text,
    list_catalog,
    parse_control,
)
from nomorals.social.chat.gateway import ChatGateway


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


class FakeRenderedTab:
    """A RenderedTab-shaped tab with a live frame source."""

    def __init__(self) -> None:
        self.session_name = "demo"
        self.tab_id = "tab-demo"
        self.url = "https://example.test/"
        self.title = "Example"

    def html(self) -> dict[str, Any]:
        return {"url": self.url, "title": self.title, "chars": 5,
                "html": "<b>x</b>", "truncated": False}

    def reload(self) -> None:
        pass

    def screenshot_bytes(self) -> bytes:
        return b"\x89PNG\r\n\x1a\nfake-png"

    def click_norm(self, x: float, y: float) -> None:
        pass

    def type_text(self, text: str) -> None:
        pass

    def press_key(self, key: str) -> None:
        pass

    def scroll_norm(self, dx: float, dy: float) -> None:
        pass


class FakeService:
    def __init__(self, tab: Any) -> None:
        self._rendered_tabs = {"t1": tab}
        self._sessions: dict[str, Any] = {}
        self.data_dir = None


@pytest.fixture()
def runtime():
    tmp = tempfile.TemporaryDirectory(prefix="nm-takeover-cmd-")
    settings = load_settings(overrides={
        "home": tmp.name,
        "partner.platforms": "telegram",
        "partner.owner_chats": "telegram:111",
        "partner.enabled": "false",
        "takeover.no_public_base": "warn",
    })
    context = build_context(settings, with_executor=False,
                            with_tools=False)
    adapter = FakeTelegramAdapter("telegram")
    gateway = ChatGateway({"telegram": adapter}, db=context.db)
    rt = PartnerRuntime(context, gateway=gateway)
    yield rt, adapter
    with contextlib.suppress(Exception):
        rt.stop()
    with contextlib.suppress(Exception):
        rt.context.close()
    tmp.cleanup()


def _owner_msg(text: str) -> ChatMessage:
    return ChatMessage(
        chat=ChatRef(platform="telegram", chat_id="111",
                     kind=ChatKind.DM),
        incoming=True, text=text, sender="owner", sender_id="111",
        meta={"is_owner": True})


def _stranger_msg(text: str) -> ChatMessage:
    return ChatMessage(
        chat=ChatRef(platform="telegram", chat_id="999",
                     kind=ChatKind.DM),
        incoming=True, text=text, sender="stranger", sender_id="999",
        meta={})


def test_takeover_parses_as_command():
    cmd = parse_control("/takeover")
    assert cmd is not None and cmd.kind == "takeover"
    cmd = parse_control("/takeover demo")
    assert cmd is not None and cmd.kind == "takeover"
    assert cmd.tail == "demo"


def test_takeover_registered_everywhere():
    assert CONTROL_COMMANDS.get("takeover") == (0, None)
    det = COMMAND_DETAILS.get("takeover") or {}
    for field in ("what", "usage", "example"):
        assert str(det.get(field, "")).strip(), f"empty {field}"
    assert str(LIST_ONELINERS.get("takeover", "")).strip()
    assert [t for t, k in LIST_GROUPS if "takeover" in k] != []
    assert len([t for t, k in LIST_GROUPS if "takeover" in k]) == 1
    assert len([t for t, k in _HELP_GROUPS if "takeover" in k]) == 1
    page = detailed_help("takeover")
    assert page.strip() and "no help page" not in page.lower()
    assert "/takeover" in list_catalog()
    assert "/takeover" in help_text()


def test_bare_takeover_answers_as_command(runtime):
    rt, _adapter = runtime
    reply = rt.handle_control("/takeover", "telegram:111",
                              message=_owner_msg("/takeover"))
    assert isinstance(reply, str)
    assert "no active takeover" in reply.lower()


def test_takeover_refuses_non_owner(runtime):
    rt, adapter = runtime
    before = len(rt._takeover_manager().active_grants())
    reply = rt.handle_control("/takeover", "telegram:999",
                              message=_stranger_msg("/takeover"))
    assert isinstance(reply, str)
    assert ("owner-only" in reply.lower()
            or "just for the owner" in reply.lower())
    assert adapter.sent == []
    assert len(rt._takeover_manager().active_grants()) == before


def test_takeover_session_issues_grant_and_leads_with_warning(runtime):
    rt, _adapter = runtime
    tab = FakeRenderedTab()
    svc = FakeService(tab)
    register_service(svc, label="test-svc")
    reply = rt.handle_control("/takeover demo", "telegram:111",
                              message=_owner_msg("/takeover demo"))
    assert isinstance(reply, str)
    assert "takeover open:" in reply.lower()
    assert "/takeover/" in reply
    assert len(rt._takeover_manager().active_grants()) == 1
    # No public base URL in this harness: the warning leads the
    # reply — the loopback link is never presented as working.
    low = reply.lower()
    assert "no public takeover url" in low
    assert low.index("no public takeover url") < low.index(
        "takeover open:")


def test_browser_takeover_verb_unchanged(runtime):
    rt, _adapter = runtime
    reply = rt.handle_control("/browser takeover", "telegram:111",
                              message=_owner_msg("/browser takeover"))
    assert isinstance(reply, str)
    assert "no active takeover" in reply.lower()
