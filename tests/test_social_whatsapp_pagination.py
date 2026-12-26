"""WhatsApp button pagination + list-form evidence loop
(2026-12-11).

The bridges used to chunk a wide keyboard into sections of
ten inside ONE ListMessage — but Meta caps a ListMessage at
10 rows TOTAL, so the 44-button shop keyboard went out as a
shape no client is obliged to render past row 10, and the
evidence loop that flips native -> list on unacked sends had
no list rung at all: list sends could go unrendered forever.

These tests pin the fix:

* the pure planner pages a 44-button keyboard into five list
  pages (10,10,10,10,4) and native pages of at most 3, with
  page size configurable and clamped to the platform ceiling;
* next/back navigation (2026-12-13, default on) sends a wide
  keyboard one page at a time and a tap walks the same screen
  instead of blasting every page at once; wave 81 made LIST
  the default nav form (page 1 = nine items plus Next), with
  native 2/1/2 paging on explicit NM_WA_BUTTON_NAV_FORM=native
  and NM_WA_BUTTON_NAV=off restoring the old send-every-page
  list shape;
* the adapter sends the pagination contract (buttons_overflow
  + buttons_page_size) on text, media and edit paths, and the
  journal names the paginated request;
* unacked list sends flip the preference to "text" at the
  (env-configurable, default 10) threshold, text sends then
  request buttons_style=text and stay there, a tap resets
  both evidence counters, and counters + preference persist
  across a reload;
* a <=3 native keyboard with no preference keeps its old
  shape (no buttons_style, one interactive page).
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

from nomorals.social.chat import failures
from nomorals.social.chat.base import ChatKind, ChatRef, MediaRef
from nomorals.social.chat.button_pagination import (
    button_overflow_from_env,
    button_page_size_from_env,
    clamp_page_size,
    flatten_buttons,
    list_unverified_threshold_from_env,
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


class PlanPagesTests(unittest.TestCase):
    def test_shop_44_buttons_is_five_list_pages(self) -> None:
        pages = plan_pages(_keyboard(44), "list")
        self.assertEqual([len(p.buttons) for p in pages],
                         [10, 10, 10, 10, 4])
        self.assertEqual([p.title for p in pages],
                         [f"Actions {i}/5" for i in range(1, 6)])
        self.assertTrue(all(p.form == "list" for p in pages))
        # Authored order survives paging, nothing dropped.
        flat = [pair for page in pages for pair in page.buttons]
        self.assertEqual(flat, flatten_buttons(_keyboard(44)))

    def test_native_pages_cap_at_three(self) -> None:
        pages = plan_pages(_keyboard(44), "native")
        self.assertEqual(len(pages), 15)
        self.assertTrue(all(len(p.buttons) <= 3 for p in pages))
        self.assertEqual(len(pages[-1].buttons), 2)
        # The wire aliases plan identically.
        self.assertEqual(
            [len(p.buttons) for p in plan_pages(_keyboard(7),
                                                "quick")],
            [3, 3, 1])
        self.assertEqual(
            [len(p.buttons)
             for p in plan_pages(_keyboard(7), "interactive")],
            [3, 3, 1])

    def test_page_size_configurable_and_clamped(self) -> None:
        # Above the ceiling clamps down to it (WhatsApp's cap,
        # not a preference); below it pages more finely.
        self.assertEqual(clamp_page_size("list", 44), 10)
        self.assertEqual(clamp_page_size("native", 10), 3)
        self.assertEqual(clamp_page_size("list", 4), 4)
        self.assertEqual(
            [len(p.buttons)
             for p in plan_pages(_keyboard(44), "list",
                                 page_size=44)],
            [10, 10, 10, 10, 4])
        self.assertEqual(
            [len(p.buttons)
             for p in plan_pages(_keyboard(9), "list",
                                 page_size=4)],
            [4, 4, 1])
        # 0 / None / garbage mean the platform maximum.
        for size in (0, None, -2, "junk"):
            self.assertEqual(clamp_page_size("list", size), 10)
            self.assertEqual(clamp_page_size("native", size), 3)

    def test_overflow_text_keeps_one_page_plus_lines(self) -> None:
        pages = plan_pages(_keyboard(44), "native",
                           overflow="text")
        self.assertEqual(len(pages), 1)
        self.assertEqual(len(pages[0].buttons), 3)
        self.assertEqual(len(pages[0].overflow_buttons), 41)
        pages = plan_pages(_keyboard(44), "list",
                           overflow="text")
        self.assertEqual(len(pages[0].buttons), 10)
        self.assertEqual(len(pages[0].overflow_buttons), 34)
        # Paginate is the default overflow mode.
        self.assertEqual(len(plan_pages(_keyboard(44), "list")), 5)

    def test_text_form_and_empty_keyboard(self) -> None:
        pages = plan_pages(_keyboard(44), "text")
        self.assertEqual(len(pages), 1)
        self.assertEqual(len(pages[0].buttons), 44)
        self.assertEqual(plan_pages([], "list"), [])
        self.assertEqual(plan_pages(None, "native"), [])

    def test_env_helpers(self) -> None:
        self.assertIsNone(button_page_size_from_env({}))
        self.assertIsNone(
            button_page_size_from_env(
                {"NM_WA_BUTTON_PAGE_SIZE": "0"}))
        self.assertIsNone(
            button_page_size_from_env(
                {"NM_WA_BUTTON_PAGE_SIZE": "junk"}))
        self.assertEqual(
            button_page_size_from_env(
                {"NM_WA_BUTTON_PAGE_SIZE": "4"}), 4)
        self.assertEqual(button_overflow_from_env({}), "paginate")
        self.assertEqual(
            button_overflow_from_env(
                {"NM_WA_BUTTON_OVERFLOW": "text"}), "text")
        self.assertEqual(
            button_overflow_from_env(
                {"NM_WA_BUTTON_OVERFLOW": "junk"}), "paginate")
        self.assertEqual(
            list_unverified_threshold_from_env({}), 10)
        self.assertEqual(
            list_unverified_threshold_from_env(
                {"NM_WA_LIST_UNVERIFIED_THRESHOLD": "3"}), 3)
        self.assertEqual(
            list_unverified_threshold_from_env(
                {"NM_WA_LIST_UNVERIFIED_THRESHOLD": "0"}), 10)


class AdapterPaginationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        failures.clear_failures()
        # The env config must not leak in from the test runner.
        env = {k: v for k, v in os.environ.items()
               if not k.startswith("NM_WA_")}
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self) -> None:
        self._tmp.cleanup()
        failures.clear_failures()

    def test_wide_keyboard_nav_pages_list_one_page_at_a_time(
            self) -> None:
        # Wave 81 default (navigation on, list form): a
        # 44-button shop keyboard goes out as ONE ListMessage —
        # page 1, nine item rows plus Next — and the rest waits
        # in the page session for a tap to ask for it.
        adapter, calls = _wa_adapter(self._tmp.name)
        result = adapter.send(_wa_chat(), "shop",
                              buttons=_keyboard(44))
        self.assertTrue(result.ok, result)
        self.assertEqual(len(calls), 1)
        send_cmd = calls[-1]
        self.assertEqual(send_cmd.get("buttons_style"), "list")
        self.assertEqual(send_cmd.get("buttons_overflow"),
                         "paginate")
        self.assertEqual(send_cmd.get("buttons_page_size"), 10)
        page_buttons = send_cmd["buttons"]
        self.assertEqual(len(page_buttons), 1)
        self.assertEqual(len(page_buttons[0]), 10)
        self.assertEqual(page_buttons[0][0], ["B0", "cmd 0"])
        self.assertEqual(page_buttons[0][8], ["B8", "cmd 8"])
        self.assertEqual(page_buttons[0][9][0], "Next ›")
        self.assertRegex(page_buttons[0][9][1],
                         r"^wa_page [0-9a-f]+ 2$")
        sessions = adapter._load_button_pages()
        self.assertEqual(len(sessions), 1)
        session = next(iter(sessions.values()))
        self.assertEqual(len(session["buttons"]), 44)
        self.assertEqual(session["form"], "list")
        # The journal names the nav request, and the list
        # evidence count has started (not the native one).
        rows = _journal_rows(adapter)
        self.assertEqual(rows[-1]["requested_form"],
                         "list:6pages")
        self.assertEqual(rows[-1]["requested_pages"], 6)
        self.assertTrue(rows[-1]["requested_nav"])
        self.assertEqual(adapter._buttons_unacked_interactive, 0)
        self.assertEqual(adapter._buttons_unacked_list, 1)

    def test_wide_keyboard_nav_off_requests_paginated_list(
            self) -> None:
        # Navigation off restores the old shape: the whole
        # keyboard rides to the bridge as a paginated list.
        adapter, calls = _wa_adapter(self._tmp.name)
        with mock.patch.dict(os.environ,
                             {"NM_WA_BUTTON_NAV": "off"}):
            result = adapter.send(_wa_chat(), "shop",
                                  buttons=_keyboard(44))
        self.assertTrue(result.ok, result)
        send_cmd = calls[-1]
        self.assertEqual(send_cmd.get("buttons_style"), "list")
        self.assertEqual(send_cmd.get("buttons_overflow"),
                         "paginate")
        self.assertEqual(send_cmd.get("buttons_page_size"), 10)
        # The journal names the paginated request, and the
        # list evidence count has started.
        rows = _journal_rows(adapter)
        self.assertEqual(rows[-1]["requested_form"],
                         "list:5pages")
        self.assertEqual(rows[-1]["requested_pages"], 5)
        self.assertFalse(rows[-1]["requested_nav"])
        self.assertEqual(adapter._buttons_unacked_list, 1)

    def test_small_native_keyboard_keeps_its_shape(self) -> None:
        adapter, calls = _wa_adapter(self._tmp.name)
        result = adapter.send(_wa_chat(), "pick",
                              buttons=_keyboard(3))
        self.assertTrue(result.ok, result)
        send_cmd = calls[-1]
        self.assertNotIn("buttons_style", send_cmd)
        self.assertEqual(send_cmd.get("buttons_overflow"),
                         "paginate")
        self.assertEqual(send_cmd.get("buttons_page_size"), 3)
        rows = _journal_rows(adapter)
        self.assertEqual(rows[-1]["requested_form"], "quick")
        self.assertEqual(rows[-1]["requested_pages"], 1)

    def test_env_page_size_and_overflow_ride_the_wire(self) -> None:
        adapter, calls = _wa_adapter(self._tmp.name)
        with mock.patch.dict(os.environ, {
                "NM_WA_BUTTON_PAGE_SIZE": "4",
                "NM_WA_BUTTON_OVERFLOW": "text"}):
            self.assertTrue(adapter.send(
                _wa_chat(), "shop", buttons=_keyboard(44)).ok)
            self.assertEqual(calls[-1].get("buttons_page_size"), 4)
            self.assertEqual(calls[-1].get("buttons_overflow"),
                             "text")
            # Native clamps the same configured size to 3.
            self.assertTrue(adapter.send(
                _wa_chat(), "pick", buttons=_keyboard(3)).ok)
            self.assertEqual(calls[-1].get("buttons_page_size"), 3)

    def test_list_unacked_swaps_to_native_never_text(self) -> None:
        # Wave 68: unacked list sends swap the STARTING form
        # to native quick_reply at the threshold — never to
        # learned text (no tap != route failure; that verdict
        # was the live /help plain-list bug). A pinned list
        # preference is the owner's instruction and is never
        # swapped by evidence.
        adapter, calls = _wa_adapter(self._tmp.name)
        adapter._buttons_form_pref = "list"
        adapter._buttons_form_pinned = False
        with mock.patch.dict(os.environ, {
                "NM_WA_LIST_UNVERIFIED_THRESHOLD": "3"}):
            for _ in range(2):
                self.assertTrue(adapter.send(
                    _wa_chat(), "menu",
                    buttons=_keyboard(2)).ok)
            self.assertEqual(adapter._buttons_form_pref, "list")
            self.assertEqual(adapter._buttons_unacked_list, 2)
            self.assertTrue(adapter.send(
                _wa_chat(), "menu", buttons=_keyboard(2)).ok)
        self.assertEqual(adapter._buttons_form_pref, "")
        self.assertTrue(any(
            getattr(f, "site", "") ==
            "whatsapp.WhatsAppAdapter.send.buttons"
            ".list_unverified"
            for f in failures.recent_failures(5000)))
        # Next send attempts native, not text.
        self.assertTrue(adapter.send(
            _wa_chat(), "menu", buttons=_keyboard(2)).ok)
        self.assertNotEqual(calls[-1].get("buttons_style"), "text")
        # Pinned list is honoured past the threshold.
        adapter.set_buttons_form_preference("list")
        with mock.patch.dict(os.environ, {
                "NM_WA_LIST_UNVERIFIED_THRESHOLD": "2"}):
            for _ in range(3):
                self.assertTrue(adapter.send(
                    _wa_chat(), "menu",
                    buttons=_keyboard(2)).ok)
        self.assertEqual(adapter._buttons_form_pref, "list")
        self.assertTrue(adapter._buttons_form_pinned)

    def test_default_list_threshold_is_ten(self) -> None:
        adapter, _calls = _wa_adapter(self._tmp.name)
        adapter._buttons_form_pref = "list"
        adapter._buttons_form_pinned = False
        for _ in range(9):
            self.assertTrue(adapter.send(
                _wa_chat(), "menu", buttons=_keyboard(2)).ok)
        self.assertEqual(adapter._buttons_form_pref, "list")
        self.assertTrue(adapter.send(
            _wa_chat(), "menu", buttons=_keyboard(2)).ok)
        # Wave 68: swaps to native, never learned text.
        self.assertEqual(adapter._buttons_form_pref, "")

    def test_list_degrading_to_text_swaps_to_native(
            self) -> None:
        # Wave 68: an ACTUAL list degradation is that send's
        # text fallback; the next send starts from native.
        # It never learns text, however often it repeats.
        patcher = mock.patch.dict(
            os.environ, {"NM_WA_BUTTON_NAV": "off"})
        patcher.start()
        self.addCleanup(patcher.stop)

        def responder(cmd):
            return {"ok": True, "message_id": "M1",
                    "buttons_form": "text"}

        adapter, calls = _wa_adapter(self._tmp.name, responder)
        self.assertTrue(adapter.send(
            _wa_chat(), "shop", buttons=_keyboard(44)).ok)
        self.assertEqual(adapter._buttons_form_pref, "")
        # Next wide send attempts a tappable form again
        # (list by width with nav off), not text.
        self.assertTrue(adapter.send(
            _wa_chat(), "shop", buttons=_keyboard(44)).ok)
        self.assertEqual(calls[-1].get("buttons_style"), "list")
        self.assertNotEqual(adapter._buttons_form_pref, "text")

    def test_tap_resets_both_counters(self) -> None:
        # This pins the evidence counters for the list shape,
        # so navigation is off here: with it on, a wide keyboard
        # counts as native, not list, and the counts differ.
        patcher = mock.patch.dict(
            os.environ, {"NM_WA_BUTTON_NAV": "off"})
        patcher.start()
        self.addCleanup(patcher.stop)
        adapter, _calls = _wa_adapter(self._tmp.name)
        for _ in range(2):
            self.assertTrue(adapter.send(
                _wa_chat(), "pick", buttons=_keyboard(3)).ok)
        for _ in range(2):
            self.assertTrue(adapter.send(
                _wa_chat(), "shop", buttons=_keyboard(44)).ok)
        self.assertEqual(adapter._buttons_unacked_interactive, 2)
        self.assertEqual(adapter._buttons_unacked_list, 2)
        # The tap re-enters as the command the button carried.
        inbound = SimpleNamespace(
            chat=SimpleNamespace(chat_id="234801@s.whatsapp.net"),
            text="/cmd 0")
        adapter._track_inbound(inbound)
        self.assertEqual(adapter._buttons_unacked_interactive, 0)
        self.assertEqual(adapter._buttons_unacked_list, 0)
        self.assertTrue(adapter.buttons_form_state()["proven"])

    def test_pref_and_counters_persist_across_reload(self) -> None:
        adapter, _calls = _wa_adapter(self._tmp.name)
        adapter.set_buttons_form_preference("list")
        self.assertTrue(adapter.send(
            _wa_chat(), "menu", buttons=_keyboard(2)).ok)
        self.assertEqual(adapter._buttons_unacked_list, 1)
        reloaded, _ = _wa_adapter(self._tmp.name)
        self.assertEqual(reloaded._buttons_form_pref, "list")
        self.assertEqual(reloaded._buttons_unacked_list, 1)
        # And the text rung persists too.
        reloaded.set_buttons_form_preference("text")
        again, _ = _wa_adapter(self._tmp.name)
        self.assertEqual(again._buttons_form_pref, "text")
        self.assertEqual(
            again.buttons_form_state()["preference"], "text")

    def test_media_and_edit_paths_carry_the_contract(self) -> None:
        adapter, calls = _wa_adapter(self._tmp.name)
        image = Path(self._tmp.name) / "card.png"
        image.write_bytes(b"\x89PNG")
        result = adapter.send_media(
            _wa_chat(), MediaRef(path=str(image), kind="image"),
            caption="card", buttons=_keyboard(2))
        self.assertTrue(result.ok, result)
        media_cmd = calls[-1]
        self.assertEqual(media_cmd["cmd"], "send_media")
        self.assertIn("buttons", media_cmd)
        self.assertEqual(media_cmd.get("buttons_overflow"),
                         "paginate")
        self.assertEqual(media_cmd.get("buttons_page_size"), 3)

        verdict = adapter.edit_message(
            _wa_chat(), "M9", "edited", buttons=_keyboard(44))
        self.assertTrue(verdict.get("ok"), verdict)
        edit_cmd = calls[-1]
        self.assertEqual(edit_cmd["cmd"], "edit")
        self.assertEqual(edit_cmd.get("buttons_style"), "list")
        self.assertEqual(edit_cmd.get("buttons_overflow"),
                         "paginate")
        self.assertEqual(edit_cmd.get("buttons_page_size"), 10)

    def test_text_pref_media_keyboard_rides_followup(self) -> None:
        adapter, calls = _wa_adapter(self._tmp.name)
        adapter.set_buttons_form_preference("text")
        image = Path(self._tmp.name) / "card.png"
        image.write_bytes(b"\x89PNG")
        result = adapter.send_media(
            _wa_chat(), MediaRef(path=str(image), kind="image"),
            caption="card", buttons=_keyboard(2))
        self.assertTrue(result.ok, result)
        # The media went out bare; the keyboard followed as a
        # text-form send.
        self.assertEqual(calls[0]["cmd"], "send_media")
        self.assertNotIn("buttons", calls[0])
        self.assertEqual(calls[-1]["cmd"], "send")
        self.assertEqual(calls[-1].get("buttons_style"), "text")


if __name__ == "__main__":
    unittest.main()
