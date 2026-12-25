"""WhatsApp next/back button navigation (2026-12-13).

A crowded menu goes out one page at a time in the native form —
pages of three tappable native buttons — and the user walks the
pages by tapping Next/Back instead of typing an id or scrolling
a flood of pages. These tests pin:

* the planner's nav pages (native 2/1/2 items around the nav
  buttons, list 9/8/9 rows, no nav on a single page, no nav
  below a 3-button page, nav data round-trips);
* the adapter sending only page 1 and storing the session, the
  tap re-rendering the requested page of the SAME screen
  (same body on page 1, title + "continued i/n" after), Back
  returning, an unknown/expired/out-of-range tap falling
  through to the handler instead of being swallowed, and
  ordinary item taps still reaching the handler;
* the kill-switches: NM_WA_BUTTON_NAV=off restores the old
  send-every-page list shape, NM_WA_BUTTON_NAV_FORM=list pages
  ten-row lists with nav rows, a text-pinned account never
  navigates, and edits keep the bridge's own pagination.
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from nomorals.social.chat.base import ChatKind, ChatMessage, ChatRef
from nomorals.social.chat.button_pagination import (
    button_nav_form_from_env,
    button_nav_from_env,
    flatten_buttons,
    nav_data,
    parse_nav_data,
    plan_pages,
)
from nomorals.social.chat.whatsapp import WhatsAppAdapter


def _keyboard(count: int) -> list:
    return [[(f"B{i}", f"cmd {i}")] for i in range(count)]


def _wa_chat() -> ChatRef:
    return ChatRef(platform="whatsapp",
                   chat_id="234801@s.whatsapp.net", kind=ChatKind.DM)


def _wa_adapter(tmp: str, responder=None):
    """A connected adapter whose bridge is a recorder that
    answers in the form the request asked for."""
    adapter = WhatsAppAdapter(outbox_dir=str(Path(tmp) / "outbox"))
    adapter.connected.set()
    calls: list = []

    def default_responder(cmd):
        style = cmd.get("buttons_style")
        form = style if style in ("list", "text") \
            else "interactive"
        return {"ok": True, "message_id": "M1",
                "message_ids": ["M1"], "buttons_form": form,
                "buttons_pages": 1}

    def fake_send_cmd(cmd, timeout=25.0):
        calls.append(dict(cmd))
        return (responder or default_responder)(cmd)

    adapter._send_cmd = fake_send_cmd  # type: ignore[method-assign]
    return adapter, calls


def _journal_rows(adapter: WhatsAppAdapter) -> list[dict[str, Any]]:
    path = adapter._buttons_journal_path()
    if not Path(path).exists():
        return []
    return [json.loads(line)
            for line in Path(path).read_text(
                encoding="utf-8").splitlines() if line.strip()]


def _nav_key(adapter: WhatsAppAdapter) -> str:
    sessions = adapter._load_button_pages()
    assert len(sessions) == 1, sessions
    return next(iter(sessions))


def _tap(adapter: WhatsAppAdapter, delivered: list,
         text: str) -> None:
    """One inbound turn through the adapter's delivery funnel,
    recording whatever reaches the handler. Wave 81: nav
    renders run on the nav lane off the reader thread, so the
    tap waits for the lane to drain before asserting."""
    adapter._deliver(delivered.append, ChatMessage(
        chat=_wa_chat(), incoming=True, text=text))
    assert adapter._wait_nav_idle(timeout=5.0)


class PlanNavTests(unittest.TestCase):
    def test_native_nav_pages_share_the_three_slots(self) -> None:
        pages = plan_pages(_keyboard(44), "native",
                           nav=True, nav_key="k1")
        self.assertEqual(len(pages), 42)
        self.assertEqual([len(p.buttons) for p in pages[:3]],
                         [3, 3, 3])
        self.assertEqual([len(p.buttons) for p in pages[-2:]],
                         [3, 3])
        # First page: two items + Next. Middle: Back + one item
        # + Next. Last: Back + two items.
        self.assertEqual(
            pages[0].buttons,
            (("B0", "cmd 0"), ("B1", "cmd 1"),
             ("Next ›", "wa_page k1 2")))
        self.assertEqual(
            pages[1].buttons,
            (("‹ Back", "wa_page k1 1"), ("B2", "cmd 2"),
             ("Next ›", "wa_page k1 3")))
        self.assertEqual(
            pages[-1].buttons,
            (("‹ Back", "wa_page k1 41"), ("B42", "cmd 42"),
             ("B43", "cmd 43")))
        # Every item exactly once, in authored order; every nav
        # button points at a real page.
        items = [pair for page in pages for pair in page.buttons
                 if not pair[1].startswith("wa_page")]
        self.assertEqual(items, flatten_buttons(_keyboard(44)))
        for page in pages:
            for _label, data in page.buttons:
                parsed = parse_nav_data(data)
                if parsed is not None:
                    self.assertEqual(parsed[0], "k1")
                    self.assertTrue(1 <= parsed[1] <= 42)

    def test_native_nav_small_keyboard(self) -> None:
        pages = plan_pages(_keyboard(4), "native",
                           nav=True, nav_key="k")
        self.assertEqual(len(pages), 2)
        self.assertEqual(
            pages[0].buttons,
            (("B0", "cmd 0"), ("B1", "cmd 1"),
             ("Next ›", "wa_page k 2")))
        self.assertEqual(
            pages[1].buttons,
            (("‹ Back", "wa_page k 1"), ("B2", "cmd 2"),
             ("B3", "cmd 3")))

    def test_list_nav_pages_hold_nine_eight_nine(self) -> None:
        pages = plan_pages(_keyboard(44), "list",
                           nav=True, nav_key="k")
        self.assertEqual(len(pages), 6)
        self.assertEqual([len(p.buttons) for p in pages],
                         [10, 10, 10, 10, 10, 4])
        self.assertEqual(pages[0].buttons[-1],
                         ("Next ›", "wa_page k 2"))
        self.assertEqual(pages[1].buttons[0],
                         ("‹ Back", "wa_page k 1"))
        self.assertEqual(pages[1].buttons[-1],
                         ("Next ›", "wa_page k 3"))
        self.assertEqual(pages[-1].buttons[0],
                         ("‹ Back", "wa_page k 5"))
        items = [pair for page in pages for pair in page.buttons
                 if not pair[1].startswith("wa_page")]
        self.assertEqual(items, flatten_buttons(_keyboard(44)))

    def test_nav_skipped_when_there_is_nowhere_to_walk(self) -> None:
        # One page: no nav buttons at all.
        pages = plan_pages(_keyboard(3), "native",
                           nav=True, nav_key="k")
        self.assertEqual(len(pages), 1)
        self.assertEqual(pages[0].buttons,
                         tuple(flatten_buttons(_keyboard(3))))
        # No key, or a page size below 3 (no room for a nav
        # button beside an item): plain plan, no empty pages.
        self.assertEqual(
            [len(p.buttons) for p in
             plan_pages(_keyboard(7), "native", nav=True)],
            [3, 3, 1])
        self.assertEqual(
            [len(p.buttons) for p in
             plan_pages(_keyboard(7), "native", page_size=2,
                        nav=True, nav_key="k")],
            [2, 2, 2, 1])
        # Text overflow has no page to walk to either.
        pages = plan_pages(_keyboard(44), "native",
                           overflow="text", nav=True, nav_key="k")
        self.assertEqual(len(pages), 1)
        self.assertEqual(len(pages[0].overflow_buttons), 41)

    def test_nav_data_round_trip(self) -> None:
        self.assertEqual(nav_data("abcd1234", 7),
                         "wa_page abcd1234 7")
        self.assertEqual(parse_nav_data("wa_page abcd1234 7"),
                         ("abcd1234", 7))
        # The bridges map a tap back to "/<data>".
        self.assertEqual(parse_nav_data("/wa_page abcd1234 7"),
                         ("abcd1234", 7))
        self.assertIsNone(parse_nav_data("cmd 3"))
        self.assertIsNone(parse_nav_data("wa_page k 0"))
        self.assertIsNone(parse_nav_data("wa_page k"))
        self.assertIsNone(parse_nav_data("wa_page k 2 extra"))
        self.assertIsNone(parse_nav_data(None))

    def test_nav_env_helpers(self) -> None:
        self.assertTrue(button_nav_from_env({}))
        for off in ("off", "0", "false", "no", "OFF"):
            self.assertFalse(
                button_nav_from_env({"NM_WA_BUTTON_NAV": off}))
        self.assertTrue(
            button_nav_from_env({"NM_WA_BUTTON_NAV": "junk"}))
        # Wave 81: list is the default nav form; native only
        # when explicitly configured, junk keeps the default.
        self.assertEqual(button_nav_form_from_env({}), "list")
        self.assertEqual(
            button_nav_form_from_env(
                {"NM_WA_BUTTON_NAV_FORM": "list"}), "list")
        self.assertEqual(
            button_nav_form_from_env(
                {"NM_WA_BUTTON_NAV_FORM": "native"}), "native")
        self.assertEqual(
            button_nav_form_from_env(
                {"NM_WA_BUTTON_NAV_FORM": "junk"}), "list")


class AdapterNavTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        # These walk tests pin the explicit native nav form;
        # the wave-81 list default is covered in
        # test_wave81_wa_p0.py.
        env = {k: v for k, v in os.environ.items()
               if not k.startswith("NM_WA_")}
        env["NM_WA_BUTTON_NAV_FORM"] = "native"
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_next_and_back_walk_the_same_screen(self) -> None:
        adapter, calls = _wa_adapter(self._tmp.name)
        delivered: list = []
        self.assertTrue(adapter.send(
            _wa_chat(), "shop", buttons=_keyboard(44)).ok)
        self.assertEqual(len(calls), 1)
        key = _nav_key(adapter)
        # Next: page 2, same screen — title + continued line,
        # Back + the one item + Next — and the handler never
        # sees the tap.
        _tap(adapter, delivered, f"/wa_page {key} 2")
        self.assertEqual(delivered, [])
        self.assertEqual(len(calls), 2)
        page2 = calls[-1]
        self.assertEqual(page2["text"], "shop\ncontinued 2/42")
        self.assertEqual(
            page2["buttons"],
            [[["‹ Back", f"wa_page {key} 1"],
              ["B2", "cmd 2"],
              ["Next ›", f"wa_page {key} 3"]]])
        # A nav tap proves the form, like any tap.
        self.assertTrue(adapter.buttons_form_state()["proven"])
        # Back: page 1 again, the screen's own body.
        _tap(adapter, delivered, f"wa_page {key} 1")
        self.assertEqual(delivered, [])
        self.assertEqual(calls[-1]["text"], "shop")
        self.assertEqual(
            calls[-1]["buttons"],
            [[["B0", "cmd 0"], ["B1", "cmd 1"],
              ["Next ›", f"wa_page {key} 2"]]])
        # The last page: Back + two items, no Next.
        _tap(adapter, delivered, f"/wa_page {key} 42")
        self.assertEqual(delivered, [])
        self.assertEqual(calls[-1]["text"],
                         "shop\ncontinued 42/42")
        self.assertEqual(
            calls[-1]["buttons"],
            [[["‹ Back", f"wa_page {key} 41"],
              ["B42", "cmd 42"], ["B43", "cmd 43"]]])

    def test_item_taps_still_reach_the_handler(self) -> None:
        adapter, calls = _wa_adapter(self._tmp.name)
        delivered: list = []
        self.assertTrue(adapter.send(
            _wa_chat(), "shop", buttons=_keyboard(44)).ok)
        # An item button is a command, not navigation: it flows
        # to the handler exactly like a typed command.
        _tap(adapter, delivered, "/cmd 0")
        self.assertEqual(len(delivered), 1)
        self.assertEqual(delivered[0].text, "/cmd 0")
        # A plain command does too.
        _tap(adapter, delivered, "/game shop")
        self.assertEqual(len(delivered), 2)

    def test_unknown_expired_and_out_of_range_taps_fall_through(
            self) -> None:
        adapter, _calls = _wa_adapter(self._tmp.name)
        delivered: list = []
        self.assertTrue(adapter.send(
            _wa_chat(), "shop", buttons=_keyboard(44)).ok)
        key = _nav_key(adapter)
        # No such session.
        _tap(adapter, delivered, "/wa_page deadbeef 2")
        self.assertEqual(len(delivered), 1)
        # No such page in this session.
        _tap(adapter, delivered, f"/wa_page {key} 43")
        self.assertEqual(len(delivered), 2)
        _tap(adapter, delivered, f"/wa_page {key} 0")
        self.assertEqual(len(delivered), 3)
        # An expired session: aged past the TTL in the store.
        path = Path(adapter._button_pages_path())
        store = json.loads(path.read_text(encoding="utf-8"))
        store["sessions"][key]["created"] = 1000000000.0
        path.write_text(json.dumps(store), encoding="utf-8")
        _tap(adapter, delivered, f"/wa_page {key} 2")
        self.assertEqual(len(delivered), 4)

    def test_nav_tap_from_another_chat_is_not_honoured(self) -> None:
        adapter, calls = _wa_adapter(self._tmp.name)
        delivered: list = []
        self.assertTrue(adapter.send(
            _wa_chat(), "shop", buttons=_keyboard(44)).ok)
        key = _nav_key(adapter)
        before = len(calls)
        other = ChatMessage(
            chat=ChatRef(platform="whatsapp",
                         chat_id="999999@g.us", kind=ChatKind.GROUP),
            incoming=True, text=f"/wa_page {key} 2")
        adapter._deliver(delivered.append, other)
        self.assertTrue(adapter._wait_nav_idle(timeout=5.0))
        self.assertEqual(len(delivered), 1)
        self.assertEqual(len(calls), before)

    def test_session_survives_an_adapter_reload(self) -> None:
        adapter, _calls = _wa_adapter(self._tmp.name)
        self.assertTrue(adapter.send(
            _wa_chat(), "shop", buttons=_keyboard(44)).ok)
        key = _nav_key(adapter)
        reloaded, calls = _wa_adapter(self._tmp.name)
        delivered: list = []
        _tap(reloaded, delivered, f"/wa_page {key} 2")
        self.assertEqual(delivered, [])
        self.assertEqual(calls[-1]["text"], "shop\ncontinued 2/42")

    def test_session_cap_evicts_the_oldest_menu(self) -> None:
        with mock.patch.dict(os.environ, {
                "NM_WA_BUTTON_PAGE_SESSIONS": "1"}):
            adapter, _calls = _wa_adapter(self._tmp.name)
            self.assertTrue(adapter.send(
                _wa_chat(), "shop", buttons=_keyboard(44)).ok)
            first_key = _nav_key(adapter)
            self.assertTrue(adapter.send(
                _wa_chat(), "menu", buttons=_keyboard(10)).ok)
            sessions = adapter._load_button_pages()
            self.assertEqual(len(sessions), 1)
            self.assertNotIn(first_key, sessions)
            delivered: list = []
            _tap(adapter, delivered, f"/wa_page {first_key} 2")
            self.assertEqual(len(delivered), 1)

    def test_nav_form_list_pages_ten_row_lists(self) -> None:
        with mock.patch.dict(os.environ, {
                "NM_WA_BUTTON_NAV_FORM": "list"}):
            adapter, calls = _wa_adapter(self._tmp.name)
            self.assertTrue(adapter.send(
                _wa_chat(), "shop", buttons=_keyboard(44)).ok)
        send_cmd = calls[-1]
        self.assertEqual(send_cmd.get("buttons_style"), "list")
        self.assertEqual(send_cmd.get("buttons_page_size"), 10)
        page_buttons = send_cmd["buttons"]
        self.assertEqual(len(page_buttons), 1)
        self.assertEqual(len(page_buttons[0]), 10)
        self.assertEqual(page_buttons[0][-1][0], "Next ›")
        session = next(iter(adapter._load_button_pages().values()))
        self.assertEqual(session["form"], "list")

    def test_text_pinned_account_never_navigates(self) -> None:
        adapter, calls = _wa_adapter(self._tmp.name)
        adapter.set_buttons_form_preference("text")
        self.assertTrue(adapter.send(
            _wa_chat(), "shop", buttons=_keyboard(44)).ok)
        self.assertEqual(calls[-1].get("buttons_style"), "text")
        self.assertEqual(adapter._load_button_pages(), {})

    def test_list_pinned_account_navigates_in_list_form(self) -> None:
        adapter, calls = _wa_adapter(self._tmp.name)
        adapter.set_buttons_form_preference("list")
        self.assertTrue(adapter.send(
            _wa_chat(), "shop", buttons=_keyboard(44)).ok)
        self.assertEqual(calls[-1].get("buttons_style"), "list")
        self.assertEqual(len(calls[-1]["buttons"][0]), 10)
        session = next(iter(adapter._load_button_pages().values()))
        self.assertEqual(session["form"], "list")

    def test_media_wide_keyboard_rides_nav_followup(self) -> None:
        adapter, calls = _wa_adapter(self._tmp.name)
        image = Path(self._tmp.name) / "card.png"
        image.write_bytes(b"\x89PNG")
        from nomorals.social.chat.base import MediaRef
        result = adapter.send_media(
            _wa_chat(), MediaRef(path=str(image), kind="image"),
            caption="card", buttons=_keyboard(44))
        self.assertTrue(result.ok, result)
        # The media went out bare; the keyboard followed as a
        # text send — page 1, native, with its Next button.
        self.assertEqual(calls[0]["cmd"], "send_media")
        self.assertNotIn("buttons", calls[0])
        self.assertEqual(calls[-1]["cmd"], "send")
        self.assertNotIn("buttons_style", calls[-1])
        self.assertEqual(len(calls[-1]["buttons"][0]), 3)
        self.assertEqual(calls[-1]["buttons"][0][2][0], "Next ›")
        self.assertEqual(len(adapter._load_button_pages()), 1)

    def test_edit_keeps_bridge_pagination(self) -> None:
        # An edit hands the whole keyboard to the bridge (no
        # page session behind an edit), so it still requests
        # the paginated list — and opens no session.
        adapter, calls = _wa_adapter(self._tmp.name)
        verdict = adapter.edit_message(
            _wa_chat(), "M9", "edited", buttons=_keyboard(44))
        self.assertTrue(verdict.get("ok"), verdict)
        edit_cmd = calls[-1]
        self.assertEqual(edit_cmd["cmd"], "edit")
        self.assertEqual(edit_cmd.get("buttons_style"), "list")
        self.assertEqual(edit_cmd.get("buttons_page_size"), 10)
        self.assertEqual(len(edit_cmd["buttons"]), 44)
        self.assertEqual(adapter._load_button_pages(), {})


if __name__ == "__main__":
    unittest.main()
