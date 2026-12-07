"""Per-surface fonts + REAL colored buttons (owner correction 2026-12-06).

Correction 1: every surface carries its OWN font identity — the settled
2026-12-02 map (double-struck headers, monospace sections, script
names, double-struck digits) stays ONLY on games/music/arena, the
surface it was settled for. Correction 2: buttons are colored by the
platform's REAL mechanism (Telegram Bot API 9.4 ``style``:
primary/success/danger; Telethon ``Button.inline(..., style=...)`` on
1.43.2+) — never by an emoji-circle marker in the label.
"""

import unittest

#: The rejected tone markers — no button label may lead with one.
_TONE_MARKERS = ("🟢", "🔴", "🔵", "🟡", "⚪")


class SurfaceFontsTests(unittest.TestCase):
    def test_every_surface_has_a_distinct_font_treatment(self):
        from nomorals.social.chat.design import SURFACE_FONTS

        # games/music/arena are ONE surface by the owner's own
        # 2026-12-02 order — they share the settled entry
        # deliberately, so they are exempt from uniqueness here
        # (pinned separately below).
        seen: dict[tuple[str, ...], str] = {}
        for surface, fonts in SURFACE_FONTS.items():
            if surface in ("games", "music", "arena"):
                continue
            self.assertEqual(len(fonts), 5, surface)
            self.assertNotIn(
                fonts, seen,
                f"{surface} shares its font treatment with "
                f"{seen.get(fonts)}")
            seen[fonts] = surface
        # the named surfaces from the correction are all mapped
        for surface in ("status", "platforms", "music", "games",
                        "arena", "wisdom", "errors", "help",
                        "providers", "search"):
            self.assertIn(surface, SURFACE_FONTS)

    def test_settled_map_stays_only_on_games_music_arena(self):
        from nomorals.social.chat.design import (
            DEFAULT_FONTS,
            SETTLED_FONTS,
            SURFACE_FONTS,
            fonts_for,
        )

        for surface in SURFACE_FONTS:
            if surface in ("games", "music", "arena"):
                self.assertEqual(fonts_for(surface), SETTLED_FONTS,
                                 surface)
            else:
                self.assertNotEqual(fonts_for(surface), SETTLED_FONTS,
                                    surface)
        # an unmapped kind gets its OWN treatment, derived from its
        # name — never the games map, never the shared default, never
        # another surface's treatment (motivation-design sweep: the
        # old shared-DEFAULT fallback left 688 kinds fontless)
        self.assertNotEqual(fonts_for("balance"), DEFAULT_FONTS)
        self.assertNotEqual(fonts_for("balance"), SETTLED_FONTS)
        self.assertNotEqual(fonts_for("balance"), fonts_for("balances"))
        self.assertEqual(fonts_for(""), DEFAULT_FONTS)
        # aliases of the one settled surface resolve to it
        self.assertEqual(fonts_for("game"), SETTLED_FONTS)

    def test_every_style_name_in_the_map_resolves(self):
        from nomorals.social.chat.design import SURFACE_FONTS
        from nomorals.social.chat.text_styles import apply_style

        for surface, fonts in SURFACE_FONTS.items():
            for style in fonts:
                self.assertIsNotNone(
                    apply_style("Abc 123", style),
                    f"{surface} uses unresolvable style {style!r}")

    def test_every_number_style_carries_digits(self):
        from nomorals.social.chat.design import SURFACE_FONTS
        from nomorals.social.chat.text_styles import base_map

        for surface, fonts in SURFACE_FONTS.items():
            digits = (base_map(fonts[3]) or {})
            missing = [d for d in "0123456789" if d not in digits]
            self.assertEqual(missing, [],
                             f"{surface} number style {fonts[3]!r} "
                             f"has no digits for {missing}")

    def test_two_surfaces_render_differently(self):
        from nomorals.social.chat.design import surface_header
        from nomorals.social.chat.design import surface_number
        from nomorals.social.chat.design import surface_section

        self.assertNotEqual(surface_header("status", "Status"),
                            surface_header("platforms", "Status"))
        self.assertNotEqual(surface_section("status", "State"),
                            surface_section("platforms", "State"))
        self.assertNotEqual(surface_number("status", 28),
                            surface_number("platforms", 28))
        self.assertNotEqual(surface_header("status", "Status"),
                            surface_header("errors", "Status"))
        self.assertNotEqual(surface_header("help", "Help"),
                            surface_header("wisdom", "Help"))

    def test_games_surface_is_the_settled_map(self):
        from nomorals.social.chat.design import header as design_header
        from nomorals.social.chat.design import surface_header

        self.assertEqual(surface_header("music", "music"),
                         design_header("music"))
        self.assertEqual(surface_header("games", "arena"),
                         design_header("arena"))
        self.assertEqual(surface_header("arena", "arena"),
                         design_header("arena"))

    def test_plain_inverts_every_surface_alphabet(self):
        from nomorals.social.chat.design import SURFACE_FONTS
        from nomorals.social.chat.design import plain
        from nomorals.social.chat.design import surface_header
        from nomorals.social.chat.design import surface_name
        from nomorals.social.chat.design import surface_number

        for surface in SURFACE_FONTS:
            # headers/names compare case-insensitively: the
            # smallcaps alphabet collapses case ('A' and 'a'
            # render the same glyph), so plain() returns the
            # lower form for those surfaces — the letters are
            # still exactly the letters.
            self.assertEqual(plain(surface_header(surface, "Abc")).upper(),
                             "ABC", surface)
            self.assertEqual(plain(surface_name(surface, "Ada")).lower(),
                             "ada", surface)
            self.assertEqual(plain(surface_number(surface, 28)),
                             "28", surface)

    def test_frame_uses_the_surface_fonts(self):
        from nomorals.social.chat.design import divider
        from nomorals.social.chat.design import frame_command_reply
        from nomorals.social.chat.design import header as design_header
        from nomorals.social.chat.design import surface_header

        out = frame_command_reply("first line\nsecond line", "status")
        self.assertTrue(
            out.startswith(
                f"{surface_header('status', 'STATUS')}\n{divider()}\n"
                "first line\nsecond line"),
            f"status frame did not wear the status fonts: {out!r}")
        # music keeps the settled map — the frame header is the
        # double-struck one, exactly as before
        music = frame_command_reply("first line\nsecond line", "music")
        self.assertTrue(music.startswith(
            f"{design_header('music')}\n{divider()}\n"))
        # an unmapped kind frames in the default surface, never in
        # the games map
        balance = frame_command_reply("first line\nsecond line",
                                      "balance")
        self.assertTrue(balance.startswith(
            f"{surface_header('balance', 'BALANCE')}\n{divider()}\n"))
        self.assertFalse(balance.startswith(
            f"{design_header('balance')}\n{divider()}\n"))
        # an explicit surface overrides the title's default
        explicit = frame_command_reply(
            "first line\nsecond line", "balance", surface="status")
        self.assertTrue(explicit.startswith(
            f"{surface_header('status', 'BALANCE')}\n{divider()}\n"))

    def test_looks_designed_spots_surface_fonts(self):
        from nomorals.social.chat.design import looks_designed
        from nomorals.social.chat.design import surface_header

        headed = f"{surface_header('status', 'STATUS')}\nbody\nmore"
        self.assertTrue(looks_designed(headed))
        self.assertFalse(looks_designed("plain first\nplain second"))


class ButtonStyleTests(unittest.TestCase):
    """Real button color (owner correction 2026-12-06): Telegram
    Bot API 9.4 ``style`` (primary blue / success green / danger
    red) derived from the callback's action verb — the same verb
    tables and right-to-left action-verb scan the tone markers
    used, with the 4 tone classes collapsing onto the 3 styles
    Telegram offers (warning joins the blue attention family:
    there is no yellow style)."""

    def test_style_comes_from_the_action_verb(self):
        from nomorals.social.chat.design import button_style

        self.assertEqual(button_style("power status"), "primary")
        self.assertEqual(button_style("power off"), "danger")
        self.assertEqual(button_style("status errors"), "danger")
        self.assertEqual(button_style("status errors 2"), "danger")
        self.assertEqual(button_style("game join"), "success")
        self.assertEqual(button_style("game quit"), "danger")
        self.assertEqual(button_style("play pause"), "primary")
        self.assertEqual(button_style("research approve latest"),
                         "success")
        self.assertEqual(button_style("checkpoints"), "primary")
        # the ACTION verb wins over the command noun: "quit
        # confirm" confirms (go), it does not quit (stop)
        self.assertEqual(button_style("quit confirm"), "success")
        self.assertEqual(button_style("quit cancel"), "danger")
        self.assertEqual(button_style(""), "")

    def _bot_adapter(self):
        from nomorals.social.chat.telegram import TelegramBotAdapter

        return TelegramBotAdapter(token="test-token")

    def test_bot_adapter_attaches_the_real_style(self):
        adapter = self._bot_adapter()
        btn = adapter._button_from_item(("⚡ Power status",
                                         "power status"))
        self.assertEqual(btn["text"], "⚡ Power status")
        self.assertEqual(btn["style"], "primary")
        self.assertIn("callback_data", btn)
        btn = adapter._button_from_item(("🔌 Power Off", "power off"))
        self.assertEqual(btn["style"], "danger")
        btn = adapter._button_from_item(("🎮 Join", "game join"))
        self.assertEqual(btn["style"], "success")
        # no verb matches → the navigation default (primary): a real
        # button always carries a color, never the plain default
        btn = adapter._button_from_item(("📋 Checkpoints",
                                         "checkpoints"))
        self.assertEqual(btn["style"], "primary")
        self.assertEqual(btn["text"], "📋 Checkpoints")

    def test_bot_adapter_keeps_an_explicit_style(self):
        adapter = self._bot_adapter()
        btn = adapter._button_from_item(
            {"label": "Delete", "data": "delete it", "style": "danger"})
        self.assertEqual(btn["style"], "danger")
        # a dict with no style derives one from the verb
        btn = adapter._button_from_item(
            {"label": "Power status", "data": "power status"})
        self.assertEqual(btn["style"], "primary")

    def test_bot_adapter_rejects_an_unknown_style(self):
        adapter = self._bot_adapter()
        btn = adapter._button_from_item(
            {"label": "Delete", "data": "delete it",
             "style": "destructive"})
        # "destructive" is not a Bot API 9.4 style — dropped, never
        # sent (the termo.ai value is wrong; danger is the real one)
        self.assertNotIn("style", btn)

    def test_reply_keyboard_cells_carry_style(self):
        from nomorals.social.chat.base import ChatKind, ChatRef

        adapter = self._bot_adapter()
        posted: list[dict] = []

        def _api(method: str, **params):
            posted.append({"method": method, **params})
            return {"ok": True, "result": {"message_id": 1}}

        adapter._api = _api  # type: ignore[method-assign]
        chat = ChatRef(platform="telegram-bot", chat_id="42",
                       kind=ChatKind.DM)
        adapter.send(chat, "pick one",
                     reply_keyboard=[["/help", "/search"],
                                     ["/power off"]])
        self.assertEqual(len(posted), 1)
        markup = posted[0].get("reply_markup") or {}
        rows = markup.get("keyboard") or []
        self.assertEqual(len(rows), 2)
        # Bot API 9.4: each reply-keyboard cell carries style
        self.assertEqual(rows[0][0], {"text": "/help",
                                      "style": "primary"})
        self.assertEqual(rows[0][1], {"text": "/search",
                                      "style": "primary"})
        self.assertEqual(rows[1][0], {"text": "/power off",
                                      "style": "danger"})

    def test_telethon_inline_buttons_carry_style_when_supported(self):
        import sys
        import types

        from nomorals.social.chat.telegram import TelegramAdapter

        seen: list[dict] = []

        class _Button:
            @staticmethod
            def inline(text, data, *, style=None):
                seen.append({"text": text, "data": data,
                             "style": style})
                return ("inline", text, data, style)

            @staticmethod
            def url(text, data):
                return ("url", text, data)

        fake = types.ModuleType("telethon")
        fake.Button = _Button
        old = sys.modules.get("telethon")
        sys.modules["telethon"] = fake
        try:
            adapter = TelegramAdapter.__new__(TelegramAdapter)
            rows = adapter._inline_markup(
                [[("⚡ Power status", "power status"),
                  ("🔌 Power Off", "power off"),
                  ("📋 Checkpoints", "checkpoints")]])
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0][0][3], "primary")
            self.assertEqual(rows[0][1][3], "danger")
            self.assertEqual(rows[0][2][3], "primary")
            self.assertEqual(
                [s["style"] for s in seen],
                ["primary", "danger", "primary"])
        finally:
            if old is None:
                sys.modules.pop("telethon", None)
            else:
                sys.modules["telethon"] = old

    def test_telethon_inline_falls_back_when_style_unsupported(self):
        import sys
        import types

        from nomorals.social.chat.telegram import TelegramAdapter

        class _OldButton:
            @staticmethod
            def inline(text, data):
                return ("inline", text, data)

            @staticmethod
            def url(text, data):
                return ("url", text, data)

        fake = types.ModuleType("telethon")
        fake.Button = _OldButton
        old = sys.modules.get("telethon")
        sys.modules["telethon"] = fake
        try:
            adapter = TelegramAdapter.__new__(TelegramAdapter)
            # an older Telethon (pre-1.43) rejects the style kwarg:
            # the button still goes out, plain, never a crash
            rows = adapter._inline_markup(
                [[("⚡ Power status", "power status")]])
            self.assertEqual(rows, [[("inline", "⚡ Power status",
                                      b"power status")]])
        finally:
            if old is None:
                sys.modules.pop("telethon", None)
            else:
                sys.modules["telethon"] = old

    def test_no_button_label_wears_an_emoji_circle(self):
        from tests.test_status_format import (
            _seed_ledger,
            _status_instance,
            _status_out,
            clear_failures,
        )
        from nomorals.social.chat.adaptive_buttons import _btn
        from nomorals.social.chat.hub import keyboard_for_screen
        from nomorals.social.chat.tgbot_buttons import (
            buttons_for_text,
            personal_buttons_for,
        )

        def _labels(keyboard):
            return [label for row in (keyboard or [])
                    for label, _ in row]

        clear_failures()
        try:
            _seed_ledger()
            out = _status_out(_status_instance())
            labels: list[str] = []
            labels += _labels(personal_buttons_for(out, "/status"))
            labels += _labels(personal_buttons_for(out, "/power"))
            labels += _labels(personal_buttons_for(out, "/help"))
            detail = _status_instance()._control_status("errors")
            labels += _labels(personal_buttons_for(
                detail, "/status errors"))
        finally:
            clear_failures()
        labels += _labels(buttons_for_text(
            "🎵 “Lagos Nights”\nby Someone"))
        labels += _labels(buttons_for_text(
            "⚠️ confirm: /quit are you sure?"))
        labels += _labels(buttons_for_text(
            "approve: /research approve\ndeny: /research deny"))
        for screen in ("hub", "proxy", "proxy_result",
                       "proxy_cooldown", "bin", "bin_result", "help"):
            labels += _labels(keyboard_for_screen(screen))
        for label, data in (("⚔️ Attack", "game attack"),
                            ("🎮 Join", "game join"),
                            ("📋 Checkpoints", "checkpoints")):
            btn = _btn(label, data)
            assert btn is not None
            labels.append(btn[0])
        self.assertTrue(labels)
        for label in labels:
            self.assertFalse(
                label.startswith(_TONE_MARKERS),
                f"button still wears a tone marker: {label!r}")
        # the domain icons stay — only the tone marker is gone
        self.assertIn("⚡ Power status", labels)
        self.assertIn("⚠️ All errors", labels)


if __name__ == "__main__":
    unittest.main()
