"""Wave 48 — WA self-chat /help plain-list root fix.

Live report shape: Devon WA self-chat ``/help`` replies a plain
list carrying a ``wa_page`` token, NO buttons. Root cause: the
button-form evidence ladder flips the persisted preference to
"text" after enough list sends with no tap back — but no tap is
not a route failure (the owner types commands in self-chat),
and once learned, "text" pre-empted every native/list attempt
forever; the nav page's Next button then degraded into the
body as ``• Next › — /wa_page <key> 2``.

Pins:
* learned (unpinned) text never pre-empts native/list on the
  self-chat (any command) or a help/menu origin (any chat);
  numbered/text fallback only on an actual bridge degradation
  of that send;
* an owner-pinned text preference is honoured, but nav
  buttons/tokens still never reach user text;
* a tap proving the reprobed form heals the learned verdict;
* legacy persisted stores (no pin source) read as learned;
* arena board menu emits roll/landlord/rent as buttons AND
  numbered fallback (benchmark check).
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from nomorals.social.chat.base import ChatKind, ChatMessage, ChatRef
from nomorals.social.chat.button_pagination import (
    is_nav_data, scrub_nav_tokens, strip_nav_buttons)
from nomorals.social.chat.whatsapp import WhatsAppAdapter

SELF = "2348011111111@s.whatsapp.net"
OTHER = "2348022222222@s.whatsapp.net"


def _adapter(tmp: str, responder=None):
    adapter = WhatsAppAdapter(outbox_dir=str(Path(tmp) / "outbox"))
    adapter.connected.set()
    adapter._learn_own_identity(SELF)
    calls: list = []

    def default(cmd):
        style = cmd.get("buttons_style")
        form = style if style in ("list", "text") else "interactive"
        return {"ok": True, "message_id": "M1",
                "buttons_form": form, "buttons_pages": 1}

    def fake(cmd, timeout=25.0):
        calls.append(dict(cmd))
        return (responder or default)(cmd)

    adapter._send_cmd = fake  # type: ignore[method-assign]
    return adapter, calls


def _learned_text(adapter: WhatsAppAdapter) -> None:
    """The live state: ladder reached text, nobody pinned it."""
    adapter._buttons_form_pref = "text"
    adapter._buttons_form_pinned = False
    adapter._save_buttons_form()


def _self_chat() -> ChatRef:
    return ChatRef(platform="whatsapp", chat_id=SELF,
                   kind=ChatKind.DM)


def _help_keyboard() -> list:
    return [[(f"Cat {i}", f"list cat{i}")] for i in range(11)]


class ReprobeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def test_self_chat_help_attempts_native_first(self) -> None:
        adapter, calls = _adapter(self._tmp.name)
        _learned_text(adapter)
        # Inbound /help in self-chat, reply derives its keyboard.
        adapter._track_inbound(ChatMessage(
            chat=_self_chat(), incoming=True, text="/help"))
        result = adapter.send(_self_chat(), "Help catalog",
                              origin_command="help")
        self.assertTrue(result.ok, result)
        cmd = calls[-1]
        self.assertNotEqual(cmd.get("buttons_style"), "text", cmd)
        self.assertIn("buttons", cmd)
        flat = [pair for row in cmd["buttons"] for pair in row]
        self.assertTrue(flat)
        # Nav rides as a BUTTON payload, never in user text.
        self.assertNotIn("wa_page", cmd["text"])
        self.assertTrue(any(is_nav_data(d) for _l, d in flat), flat)

    def test_help_in_any_chat_attempts_native_first(self) -> None:
        adapter, calls = _adapter(self._tmp.name)
        _learned_text(adapter)
        group = ChatRef(platform="whatsapp",
                        chat_id="120363@g.us", kind=ChatKind.GROUP)
        result = adapter.send(group, "Help", buttons=_help_keyboard(),
                              origin_command="/help")
        self.assertTrue(result.ok, result)
        self.assertNotEqual(calls[-1].get("buttons_style"), "text")
        self.assertNotIn("wa_page", calls[-1]["text"])

    def test_self_chat_any_command_attempts_native(self) -> None:
        adapter, calls = _adapter(self._tmp.name)
        _learned_text(adapter)
        result = adapter.send(
            _self_chat(), "Status",
            buttons=[[("Refresh", "status")]],
            origin_command="status")
        self.assertTrue(result.ok, result)
        self.assertNotEqual(calls[-1].get("buttons_style"), "text")

    def test_non_help_other_chat_reprobes_native_wave68(self) -> None:
        # Wave 68 audit: wave 48 scoped the reprobe to
        # self-chat/help, leaving every other chat/command
        # suppressed by the learned text verdict forever.
        # No tap is not a route failure anywhere.
        adapter, calls = _adapter(self._tmp.name)
        _learned_text(adapter)
        other = ChatRef(platform="whatsapp", chat_id=OTHER,
                        kind=ChatKind.DM)
        result = adapter.send(other, "Status",
                              buttons=[[("Refresh", "status")]],
                              origin_command="status")
        self.assertTrue(result.ok, result)
        self.assertNotEqual(calls[-1].get("buttons_style"), "text")

    def test_fallback_only_on_actual_route_failure(self) -> None:
        # Bridge refuses the interactive form and degrades THIS
        # send to text: that is the one legitimate fallback —
        # and the request must show native was attempted first.
        def degrading(cmd):
            return {"ok": True, "message_id": "M1",
                    "buttons_form": "text", "buttons_pages": 1}

        adapter, calls = _adapter(self._tmp.name, degrading)
        _learned_text(adapter)
        result = adapter.send(_self_chat(), "Help",
                              buttons=_help_keyboard(),
                              origin_command="help")
        self.assertTrue(result.ok, result)
        self.assertNotEqual(calls[-1].get("buttons_style"), "text")
        self.assertEqual(result.buttons_form, "text")

    def test_pinned_text_honoured_but_nav_never_leaks(self) -> None:
        adapter, calls = _adapter(self._tmp.name)
        adapter.set_buttons_form_preference("text")
        buttons = [[("Search", "list search"),
                    ("Next ›", "wa_page abcd1234 2")]]
        result = adapter.send(_self_chat(), "Help",
                              buttons=buttons,
                              origin_command="help")
        self.assertTrue(result.ok, result)
        cmd = calls[-1]
        self.assertEqual(cmd.get("buttons_style"), "text")
        flat = [pair for row in cmd.get("buttons") or []
                for pair in row]
        self.assertEqual(flat, [["Search", "list search"]])
        self.assertNotIn("wa_page", cmd["text"])

    def test_legacy_store_reads_as_learned_not_pinned(self) -> None:
        adapter, _calls = _adapter(self._tmp.name)
        path = Path(adapter._buttons_form_store_path())
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(
            {"preference": "text", "last_form": "text"}),
            encoding="utf-8")
        reloaded, calls = _adapter(self._tmp.name)
        self.assertEqual(reloaded._buttons_form_pref, "text")
        self.assertFalse(reloaded._buttons_form_pinned)
        result = reloaded.send(_self_chat(), "Help",
                               buttons=_help_keyboard(),
                               origin_command="help")
        self.assertTrue(result.ok, result)
        self.assertNotEqual(calls[-1].get("buttons_style"), "text")

    def test_tap_heals_learned_text(self) -> None:
        adapter, _calls = _adapter(self._tmp.name)
        _learned_text(adapter)
        adapter._last_buttons_form = "interactive"
        adapter.note_button_tap()
        self.assertEqual(adapter._buttons_form_pref, "")
        self.assertTrue(adapter.buttons_form_state()["proven"])


class NavTokenGuardTests(unittest.TestCase):
    def test_scrub_and_strip(self) -> None:
        text = ("Help\n• Next › — ```/wa_page abcd1234 2```\n"
                "• Search — ```/list search```")
        cleaned = scrub_nav_tokens(text)
        self.assertNotIn("wa_page", cleaned)
        self.assertIn("Search", cleaned)
        rows = strip_nav_buttons(
            [[("A", "a"), ("Next ›", "wa_page k 2")],
             [("‹ Back", "wa_page k 1")]])
        self.assertEqual(rows, [[("A", "a")]])
        self.assertTrue(is_nav_data("wa_page k 2"))
        self.assertFalse(is_nav_data("list search"))


class BoardMenuTests(unittest.TestCase):
    def test_roll_landlord_rent_buttons_and_numbered(self) -> None:
        from nomorals.arena.menus import (
            build_menu, parse_reply, render_numbered,
            render_whatsapp)

        menu = build_menu("board_menu")
        ids = menu.action_ids()
        for wanted in ("board_roll", "board_landlord", "board_rent"):
            self.assertIn(wanted, ids)
        rendered = render_whatsapp(menu)
        self.assertIn(rendered["kind"], ("buttons", "list"))
        labels = [row["title"] for row in rendered.get("rows") or []]
        joined = " ".join(labels)
        for word in ("Roll", "Landlord", "rent"):
            self.assertIn(word, joined)
        self.assertTrue(rendered["bridge_buttons"])
        numbered = render_numbered(menu)
        for word in ("Roll", "Landlord", "rent"):
            self.assertIn(word, numbered)
        # Bare numbers resolve roll/landlord/rent (fallback works).
        for wanted in ("board_roll", "board_landlord", "board_rent"):
            n = ids.index(wanted) + 1
            self.assertEqual(parse_reply(str(n), menu), wanted)


if __name__ == "__main__":
    unittest.main()
