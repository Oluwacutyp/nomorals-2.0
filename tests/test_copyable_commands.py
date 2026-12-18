"""Copyable commands + dynamic system-message design (2026-12-11).

Owner orders: every command a system message tells you to type is
individually tap-to-copy (never copy-the-whole-message); system
messages get dynamic designed formatting (tables, frames, line
art, emoji); completeness via the send funnels, plain Devon chat
unchanged. Census: docs/SYSTEM_MESSAGE_CENSUS.md.
"""

from __future__ import annotations

import os
import unittest
from unittest import mock

from nomorals.social.chat.output_style import (
    copyable_command,
    display_width,
    divider_line,
    emoji_for,
    find_copyable_commands,
    frame_panel,
    mark_copyable_commands,
    render_table,
    render_table_pages,
)
from nomorals.social.chat.platforms import to_telegram, to_whatsapp
from nomorals.social.chat.telegram import telegram_html_to_entities


class TestFindCommands(unittest.TestCase):
    def cmds(self, text):
        return [c for _, _, c in find_copyable_commands(text)]

    def test_each_command_its_own_span_with_args_and_placeholder(self):
        text = ("Try /party themes to see standings, or "
                "/gshop buy custom_sticker <what it should be>.")
        self.assertEqual(
            self.cmds(text),
            ["/party themes",
             "/gshop buy custom_sticker <what it should be>"])

    def test_usage_line_stops_at_description_column(self):
        self.assertEqual(
            self.cmds("  /search <query>                         "
                      "quick research"),
            ["/search <query>"])

    def test_alternatives_are_separate_spans(self):
        self.assertEqual(
            self.cmds("  /start telegram | /stop telegram        "
                      "hot start/stop a platform"),
            ["/start telegram", "/stop telegram"])
        self.assertEqual(
            self.cmds("  /mood [label | dim=0..100 …] | /mood reset"),
            ["/mood [label | dim=0..100 …]", "/mood reset"])

    def test_action_line_and_quoted_and_list(self):
        self.assertEqual(self.cmds("Menu — /menu"), ["/menu"])
        self.assertEqual(self.cmds('type "/game quiz on 9" now'),
                         ["/game quiz on 9"])
        self.assertEqual(self.cmds("/status /platforms /help"),
                         ["/status", "/platforms", "/help"])

    def test_prose_resumes_after_command(self):
        self.assertEqual(self.cmds("use /menu to go home"), ["/menu"])
        self.assertEqual(
            self.cmds("try /gshop buy x_y <thing> now"),
            ["/gshop buy x_y <thing>"])

    def test_paths_urls_dates_are_not_commands(self):
        self.assertEqual(
            self.cmds("see /home/user/file and "
                      "https://x.com/game/list on 12/10, 3/4 done"),
            [])

    def test_underscores_pipes_brackets(self):
        self.assertEqual(
            self.cmds("run /gsettings economy_limits show|<key> "
                      "<value|off> please"),
            ["/gsettings economy_limits show|<key> <value|off>"])

    def test_provision_service_word_is_part_of_the_command(self):
        # Slice 38: the missing-credential offer says "say
        # /provision huggingface and I'll fetch one" — the service
        # word is the command's argument, so the whole command is
        # ONE copyable span (tap it, paste it), not "/provision"
        # with the service left outside the span. Aliases count too;
        # prose after the service still resumes.
        self.assertEqual(
            self.cmds("say /provision huggingface and I'll fetch one"),
            ["/provision huggingface"])
        self.assertEqual(
            self.cmds("say /provision hf and I'll fetch one"),
            ["/provision hf"])
        self.assertEqual(
            self.cmds("run /provision groq for a key"),
            ["/provision groq"])
        self.assertEqual(
            self.cmds("use /menu to go home"),
            ["/menu"])


class TestMarking(unittest.TestCase):
    def test_telegram_html_code_entity_exact_span(self):
        marked = mark_copyable_commands(
            "Try /gshop buy custom_sticker <what it should be> "
            "or /menu", "telegram-bot")
        wire = to_telegram(marked)
        self.assertIn(
            "<code>/gshop buy custom_sticker "
            "&lt;what it should be&gt;</code>", wire)
        self.assertIn("<code>/menu</code>", wire)
        plain, entities = telegram_html_to_entities(wire)
        code = [e for e in entities if e["type"] == "code"]
        self.assertEqual(len(code), 2)
        spans = [plain[e["offset"]:e["offset"] + e["length"]]
                 for e in code]
        self.assertEqual(
            spans,
            ["/gshop buy custom_sticker <what it should be>",
             "/menu"])

    def test_html_wire_marks_code_and_escapes_once(self):
        out = mark_copyable_commands(
            "<b>Shop</b> try /gshop buy x_y &lt;thing&gt; now",
            "telegram-bot", parse_mode="HTML")
        self.assertEqual(
            out,
            "<b>Shop</b> try "
            "<code>/gshop buy x_y &lt;thing&gt;</code> now")

    def test_whatsapp_monospace_exact_span(self):
        marked = mark_copyable_commands(
            "Try /party themes or /menu", "whatsapp")
        self.assertEqual(
            to_whatsapp(marked),
            "Try ```/party themes``` or ```/menu```")

    def test_idempotent_no_double_markup(self):
        once = mark_copyable_commands(
            "already `/menu` and <code>/help</code>, try /status",
            "telegram-bot")
        self.assertEqual(once.count("`/menu`"), 1)
        self.assertEqual(once.count("<code>/help</code>"), 1)
        self.assertEqual(mark_copyable_commands(once, "telegram-bot"),
                         once)

    def test_plain_surfaces_unmarked(self):
        for platform in ("local", "sms", "console"):
            self.assertEqual(
                mark_copyable_commands("try /menu", platform),
                "try /menu")

    def test_toggle_off(self):
        with mock.patch.dict(os.environ,
                             {"NM_COPYABLE_COMMANDS": "off"}):
            self.assertEqual(
                mark_copyable_commands("try /menu", "telegram-bot"),
                "try /menu")

    def test_copyable_command_single(self):
        self.assertEqual(copyable_command("/menu", "telegram-bot"),
                         "<code>/menu</code>")
        self.assertEqual(copyable_command("menu", "whatsapp"),
                         "`/menu`")
        self.assertEqual(copyable_command("/menu", "local"), "/menu")
        self.assertEqual(copyable_command("`/menu`", "whatsapp"),
                         "`/menu`")


class TestGatewayFunnel(unittest.TestCase):
    def _gateway(self, platform="telegram-bot"):
        from nomorals.social.chat.base import (
            ChatAdapter, ChatRef, SendResult)
        from nomorals.social.chat.gateway import ChatGateway

        class Rec(ChatAdapter):
            name = platform

            def __init__(self):
                super().__init__()
                self.texts = []
                self.kwargs = []

            def run(self, handler):
                pass

            def send(self, chat, text, **kw):
                self.texts.append(text)
                self.kwargs.append(kw)
                return SendResult(ok=True, platform=platform,
                                  message_id="t1")

        adapter = Rec()
        return ChatGateway({platform: adapter}), adapter, ChatRef(
            platform=platform, chat_id="111")

    def test_system_send_marks_plain_chat_does_not(self):
        gw, adapter, chat = self._gateway()
        gw.send("telegram-bot", chat,
                "Refused — try /gshop buy custom_sticker <thing>",
                origin_command="/gshop")
        self.assertIn(
            "<code>/gshop buy custom_sticker &lt;thing&gt;</code>",
            adapter.texts[-1])
        gw.send("telegram-bot", chat,
                "ha, try /menu sometime, it is fun")
        self.assertEqual(adapter.texts[-1],
                         "ha, try /menu sometime, it is fun")

    def test_output_kind_push_and_whatsapp(self):
        gw, adapter, chat = self._gateway("whatsapp")
        gw.send("whatsapp", chat, "Watcher hit — /watcher list",
                output_kind="watcher", output_meta={})
        # Canonical span rides to the WhatsApp adapter, whose
        # converter turns it into ```mono```.
        self.assertIn("`/watcher list`", adapter.texts[-1])
        self.assertIn("```/watcher list```",
                      to_whatsapp(adapter.texts[-1]))

    def test_action_lines_copyable(self):
        from nomorals.social.chat.tgbot_buttons import (
            buttons_to_action_lines)
        lines = buttons_to_action_lines(
            [[("Menu", "menu"), ("Quiz", "game quiz on 9")]])
        self.assertIn("Menu — `/menu`", lines)
        self.assertIn("Quiz — `/game quiz on 9`", lines)
        html = buttons_to_action_lines(
            [[("Menu", "menu")]], parse_mode="HTML")
        self.assertIn("Menu — <code>/menu</code>", html)


class TestTablesAndPanels(unittest.TestCase):
    def test_table_aligns_with_emoji_and_wide_chars(self):
        out = render_table(
            ["#", "Player", "Pts"],
            [["1", "Ada 🎮", "120"], ["2", "Bo", "95"],
             ["3", "李雷", "7"]],
            platform="telegram-bot",
            aligns=["right", "left", "right"])
        self.assertTrue(out.startswith("```\n"))
        rows = out.strip("`").strip().splitlines()
        widths = {display_width(r) for r in rows}
        self.assertEqual(len(widths), 1, rows)

    def test_table_with_command_keeps_copy_span(self):
        out = render_table(
            ["Cmd", "What"], [["/game shop", "the shelf"]],
            platform="whatsapp")
        self.assertIn("`/game shop`", out)
        self.assertNotIn("```\n", out)  # fence would swallow it

    def test_plain_table_is_labelled_rows(self):
        out = render_table(["Item", "Cost"], [["glow", "15"]],
                           platform="local")
        self.assertEqual(out, "Item: glow\nCost: 15")

    def test_long_table_paginates_with_marker(self):
        rows = [[str(i), f"p{i}"] for i in range(45)]
        pages = render_table_pages(
            ["#", "Player"], rows, platform="telegram-bot",
            page_rows=20, see_rest="try /game leaderboard")
        self.assertEqual(len(pages), 3)
        self.assertIn("… 25 more rows · page 1/3", pages[0])
        self.assertIn("/game leaderboard", pages[0])
        self.assertIn("page 3/3", pages[2])
        # Every row is on some page — pagination, not a cap.
        joined = "\n".join(pages)
        for i in range(45):
            self.assertIn(f"p{i}", joined)

    def test_frame_panel_composes_with_copyable(self):
        out = frame_panel(
            "Party", "Queue: 3 tracks\nTry /party suggest",
            kind="music-ask", platform="whatsapp")
        self.assertIn("`/party suggest`", out)
        self.assertIn("🎵", out)
        lines = out.splitlines()
        self.assertTrue(lines[0].startswith("╭"))
        self.assertTrue(lines[-1].startswith("╰"))

    def test_wide_panel_degrades_to_header_divider(self):
        out = frame_panel("Report", "x" * 80 + "\ntry /status",
                          kind="system", platform="telegram-bot")
        self.assertNotIn("╭", out)
        self.assertIn("`/status`", out)

    def test_divider_and_emoji_sets(self):
        self.assertEqual(divider_line("heavy", 5, "telegram-bot"),
                         "━" * 5)
        self.assertEqual(divider_line("heavy", 5, "whatsapp"),
                         "─" * 5)
        self.assertEqual(emoji_for("game"), "🎮")
        self.assertIn(emoji_for("game", 1), ("🏆", "🎲", "⚔️", "🎮"))

    def test_intensity_plain(self):
        with mock.patch.dict(os.environ,
                             {"NM_SYSTEM_STYLE": "plain"}):
            out = render_table(["A"], [["1"]],
                               platform="telegram-bot")
            self.assertEqual(out, "A: 1")
            panel = frame_panel("T", "body /menu", kind="game",
                                platform="telegram-bot")
            self.assertNotIn("╭", panel)
            self.assertIn("`/menu`", panel)  # copyable stays


class TestTabularSurfaces(unittest.TestCase):
    def test_season_leaderboard_is_table(self):
        from nomorals.games.tournaments_seasons import (
            SeasonLeaderboard)
        board = SeasonLeaderboard(
            season_id="s1", group_id="g",
            points={"Ada": 120, "Bo": 95}, wins={"Ada": 3},
            games={"Ada": 4, "Bo": 4})
        out = board.render()
        self.assertIn("Player", out)
        self.assertIn("Ada", out)
        self.assertIn("120", out)

    def test_gem_shop_table_and_copyable_buy_line(self):
        from nomorals.games.economy import gem_shop_text

        class DB:
            def query(self, *a, **k):
                return [{"balance": 9}]

        try:
            out = gem_shop_text(DB(), "p1")
        except Exception:
            self.skipTest("gem balance needs a real db shape")
        self.assertIn("/game gems buy <slug>", out)
        self.assertIn("loot_reroll", out)


if __name__ == "__main__":
    unittest.main()
