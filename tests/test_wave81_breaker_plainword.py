"""Wave 81 breaker slice B: plain-word page movement.

Owner types next/back/prev/page 2 in plain words (no slash) while
a paged WhatsApp menu session is active in that chat — the page
must move. Honest chat must not be hijacked: a sentence containing
"next", a bare number (that is the button-pick / convtxt pick
mechanism downstream), a slash command, a stale/expired session,
another group member's plain word, or a plain word in a chat with
no session all fall through to the handler untouched.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from nomorals.social.chat.base import ChatKind, ChatMessage, ChatRef
from nomorals.social.chat.button_pagination import (
    parse_plain_page_word,
)
from nomorals.social.chat.whatsapp import WhatsAppAdapter


def _keyboard(count: int) -> list:
    return [[(f"B{i}", f"cmd {i}")] for i in range(count)]


def _dm() -> ChatRef:
    return ChatRef(platform="whatsapp",
                   chat_id="234801@s.whatsapp.net",
                   kind=ChatKind.DM)


def _group() -> ChatRef:
    return ChatRef(platform="whatsapp",
                   chat_id="120363@g.us", kind=ChatKind.GROUP)


def _adapter(tmp: str):
    adapter = WhatsAppAdapter(outbox_dir=str(Path(tmp) / "outbox"))
    adapter.connected.set()
    calls: list = []

    def fake_send_cmd(cmd, timeout=25.0):
        calls.append(dict(cmd))
        style = cmd.get("buttons_style")
        form = style if style in ("list", "text") else "interactive"
        return {"ok": True, "message_id": "M1",
                "message_ids": ["M1"], "buttons_form": form,
                "buttons_pages": 1}

    adapter._send_cmd = fake_send_cmd  # type: ignore[method-assign]
    return adapter, calls


def _say(adapter, delivered, text, chat=None, meta=None,
         sender_id="234801@s.whatsapp.net"):
    adapter._deliver(delivered.append, ChatMessage(
        chat=chat or _dm(), incoming=True, text=text,
        sender_id=sender_id, meta=dict(meta or {})))
    assert adapter._wait_nav_idle(timeout=5.0)


class ParsePlainPageWordTests(unittest.TestCase):
    def test_exact_plain_words_parse(self) -> None:
        for text in ("next", "Next", " next ", "next page",
                     "Next ›", "next!"):
            self.assertEqual(parse_plain_page_word(text),
                             ("next", None), text)
        for text in ("back", "‹ Back", "prev", "previous",
                     "prev page", "previous page"):
            self.assertEqual(parse_plain_page_word(text),
                             ("back", None), text)
        self.assertEqual(parse_plain_page_word("page 2"),
                         ("page", 2))
        self.assertEqual(parse_plain_page_word("Page 12"),
                         ("page", 12))

    def test_honest_chat_and_other_routes_do_not_parse(self) -> None:
        for text in (
                "what is next for us", "next week abeg",
                "come back later", "back to back",
                "2", "12",            # bare number = pick, not page
                "/next", "/back",     # slash = command route
                "page 0", "page", "page two", "pages 2",
                "wa_page abc 2", "", "   ", None):
            self.assertIsNone(parse_plain_page_word(text), repr(text))


class PlainWordWalkTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        env = {k: v for k, v in os.environ.items()
               if not k.startswith("NM_WA_")}
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.adapter, self.calls = _adapter(self._tmp.name)
        self.delivered: list = []

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _open_menu(self, chat=None, title="shop", count=44) -> str:
        self.assertTrue(self.adapter.send(
            chat or _dm(), title, buttons=_keyboard(count)).ok)
        sessions = self.adapter._load_button_pages()
        return max(sessions,
                   key=lambda k: sessions[k].get("updated", 0))

    def test_next_back_prev_and_page_n_walk(self) -> None:
        self._open_menu()  # 44 buttons, list form: 6 pages
        _say(self.adapter, self.delivered, "next")
        self.assertEqual(self.delivered, [])
        self.assertEqual(self.calls[-1]["text"],
                         "shop\ncontinued 2/6")
        _say(self.adapter, self.delivered, "Next")
        self.assertEqual(self.calls[-1]["text"],
                         "shop\ncontinued 3/6")
        _say(self.adapter, self.delivered, "prev")
        self.assertEqual(self.calls[-1]["text"],
                         "shop\ncontinued 2/6")
        _say(self.adapter, self.delivered, "back")
        self.assertEqual(self.calls[-1]["text"], "shop")
        _say(self.adapter, self.delivered, "page 4")
        self.assertEqual(self.calls[-1]["text"],
                         "shop\ncontinued 4/6")
        self.assertEqual(self.delivered, [])

    def test_plain_word_after_a_tap_uses_the_tapped_page(self) -> None:
        key = self._open_menu()
        _say(self.adapter, self.delivered, f"/wa_page {key} 3")
        self.assertEqual(self.calls[-1]["text"],
                         "shop\ncontinued 3/6")
        # Not stale page 1: plain next goes 3 -> 4.
        _say(self.adapter, self.delivered, "next")
        self.assertEqual(self.calls[-1]["text"],
                         "shop\ncontinued 4/6")

    def test_rapid_double_next_moves_two_pages(self) -> None:
        self._open_menu()
        # Both words land before the nav lane renders either:
        # the second must move from where the first landed,
        # not re-render the same page from a stale intake read.
        for _ in range(2):
            self.adapter._deliver(self.delivered.append, ChatMessage(
                chat=_dm(), incoming=True, text="next"))
        self.assertTrue(self.adapter._wait_nav_idle(timeout=5.0))
        self.assertEqual(self.delivered, [])
        self.assertEqual(self.calls[-1]["text"],
                         "shop\ncontinued 3/6")

    def test_boundaries_do_not_deadlock_or_wrap(self) -> None:
        self._open_menu()
        _say(self.adapter, self.delivered, "back")  # page 1 already
        self.assertEqual(self.delivered, [])
        self.assertEqual(self.calls[-1]["text"], "shop")
        _say(self.adapter, self.delivered, "page 99")  # clamps
        self.assertEqual(self.calls[-1]["text"],
                         "shop\ncontinued 6/6")
        _say(self.adapter, self.delivered, "next")  # last already
        self.assertEqual(self.delivered, [])
        self.assertEqual(self.calls[-1]["text"],
                         "shop\ncontinued 6/6")

    def test_latest_menu_in_the_chat_wins(self) -> None:
        self._open_menu(title="shop")
        self._open_menu(title="menu", count=20)  # 3 pages
        _say(self.adapter, self.delivered, "next")
        self.assertEqual(self.calls[-1]["text"],
                         "menu\ncontinued 2/3")

    def test_no_session_sentence_and_bare_number_fall_through(
            self) -> None:
        # No session at all: plain word is honest chat.
        _say(self.adapter, self.delivered, "next")
        self.assertEqual(len(self.delivered), 1)
        self._open_menu()
        before = len(self.calls)
        # Sentence containing next: not hijacked.
        _say(self.adapter, self.delivered, "what is next for us")
        # Bare number: the pick mechanism downstream owns it.
        _say(self.adapter, self.delivered, "2")
        # Slash form: the command route owns it.
        _say(self.adapter, self.delivered, "/next")
        self.assertEqual(len(self.delivered), 4)
        self.assertEqual(len(self.calls), before)

    def test_stale_session_does_not_hijack(self) -> None:
        key = self._open_menu()
        path = Path(self.adapter._button_pages_path())
        store = json.loads(path.read_text(encoding="utf-8"))
        # Inside the 24h tap TTL, past the plain-word window:
        # a tap would still work, a typed "next" is honest chat.
        old = time.time() - 2 * 3600
        store["sessions"][key]["created"] = old
        store["sessions"][key]["updated"] = old
        path.write_text(json.dumps(store), encoding="utf-8")
        before = len(self.calls)
        _say(self.adapter, self.delivered, "next")
        self.assertEqual(len(self.delivered), 1)
        self.assertEqual(len(self.calls), before)
        # The tap still honours the durable session.
        _say(self.adapter, self.delivered, f"/wa_page {key} 2")
        self.assertEqual(len(self.delivered), 1)
        self.assertEqual(self.calls[-1]["text"],
                         "shop\ncontinued 2/6")

    def test_plain_word_kill_switch(self) -> None:
        self._open_menu()
        with mock.patch.dict(os.environ, {
                "NM_WA_BUTTON_PLAIN_NAV_MINUTES": "0"}):
            _say(self.adapter, self.delivered, "next")
        self.assertEqual(len(self.delivered), 1)

    def test_group_only_the_owner_moves_the_page(self) -> None:
        self._open_menu(chat=_group())
        before = len(self.calls)
        # Another member's plain word: honest group chat.
        _say(self.adapter, self.delivered, "next", chat=_group(),
             sender_id="234999@s.whatsapp.net")
        self.assertEqual(len(self.delivered), 1)
        self.assertEqual(len(self.calls), before)
        # The owner's plain word moves it.
        _say(self.adapter, self.delivered, "next", chat=_group(),
             meta={"from_owner": True})
        self.assertEqual(len(self.delivered), 1)
        self.assertEqual(self.calls[-1]["text"],
                         "shop\ncontinued 2/6")

    def test_plain_word_in_another_chat_falls_through(self) -> None:
        self._open_menu()
        other = ChatRef(platform="whatsapp",
                        chat_id="234802@s.whatsapp.net",
                        kind=ChatKind.DM)
        before = len(self.calls)
        _say(self.adapter, self.delivered, "next", chat=other,
             sender_id="234802@s.whatsapp.net")
        self.assertEqual(len(self.delivered), 1)
        self.assertEqual(len(self.calls), before)


if __name__ == "__main__":
    unittest.main()
