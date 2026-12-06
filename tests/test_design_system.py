"""The message design system (game + music + all system texts).

The settled look (owner, 2026-12-02 ~07:22 MST): headers
double-struck, section headers monospace, names script, key
numbers double-struck digits, story italic serif, labels plain.
Text art in the message, never an image; the footer
``Powered by peacethefirst`` stays exactly as it is.

Two load-bearing contracts are pinned here, not just the look:

* the pick-list's row numbers stay ASCII ``1.`` and the
  ``pick:<token>`` line stays plain — the adapters derive the
  tappable buttons from exactly those shapes;
* the game-over card's head stays ``🏁 𝐬𝐥𝐨𝐭𝐬 — final`` (the
  game name in Unicode bold, never ``**`` markers — the final
  is sent without Markdown parsing, so markers would leak as
  raw text) — the button derivation keys the Rematch strip on
  the head and matches the old ``**`` form too.

Free-conversation chats and the as-him voice are NEVER styled:
that boundary lives at the call sites (only system-message
renderers import the design module).
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from nomorals.social.chat.design import (
    amount,
    divider,
    header,
    moderation_banner,
    name,
    number,
    progress_bar,
    result_banner,
    section,
    stat_block,
    story,
)


class DesignHelpersTests(unittest.TestCase):
    def test_font_map_is_the_settled_map(self):
        self.assertEqual(header("ARENA"), "𝔸ℝ𝔼ℕ𝔸")
        self.assertEqual(header("Devon music engine"),
                         "𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼")
        self.assertEqual(section("BATTLE REPORT"), "𝙱𝙰𝚃𝚃𝙻𝙴 𝚁𝙴𝙿𝙾𝚁𝚃")
        self.assertEqual(name("Peacethefirst"), "𝒫ℯ𝒶𝒸ℯ𝓉𝒽ℯ𝒻𝒾𝓇𝓈𝓉")
        self.assertEqual(number(540), "𝟝𝟜𝟘")
        self.assertEqual(number("90%"), "𝟡𝟘%")
        self.assertEqual(story("Peacethefirst raises…"),
                         "𝑃𝑒𝑎𝑐𝑒𝑡ℎ𝑒𝑓𝑖𝑟𝑠𝑡 𝑟𝑎𝑖𝑠𝑒𝑠…")

    def test_number_styles_only_digits(self):
        # A word must never come out double-struck: number() maps
        # digits and passes everything else through unchanged.
        self.assertEqual(number("540 score"), "𝟝𝟜𝟘 score")
        self.assertEqual(number("1,250"), "𝟙,𝟚𝟝𝟘")

    def test_amount_groups_and_keeps_the_unit_plain(self):
        self.assertEqual(amount(1250, "c"), "𝟙,𝟚𝟝𝟘c")
        self.assertEqual(amount(1250, " sparks"), "𝟙,𝟚𝟝𝟘 sparks")
        self.assertEqual(amount("n/a", "c"), "n/ac")

    def test_helpers_never_raise(self):
        for fn in (header, section, name, story):
            self.assertEqual(fn(""), "")
        self.assertEqual(number(None), "None")
        self.assertEqual(progress_bar("nope"), "░" * 10 + " 𝟘%")
        self.assertEqual(stat_block([]), "")
        self.assertEqual(result_banner("???"), "")
        self.assertEqual(moderation_banner("???"), "")

    def test_progress_bar_is_the_real_number(self):
        self.assertEqual(progress_bar(0.6), "██████░░░░ 𝟞𝟘%")
        self.assertEqual(progress_bar(0.0), "░" * 10 + " 𝟘%")
        self.assertEqual(progress_bar(1.0), "█" * 10 + " 𝟙𝟘𝟘%")

    def test_stat_block_aligns_labels_plain(self):
        self.assertEqual(
            stat_block([("Score", "𝟝𝟜𝟘"), ("Coins", "𝟙,𝟚𝟝𝟘c")]),
            "Score  𝟝𝟜𝟘\nCoins  𝟙,𝟚𝟝𝟘c")

    def test_result_banner_only_for_real_outcomes(self):
        self.assertEqual(result_banner("win", "Peacethefirst"),
                         "🏆 𝕎𝕀ℕ · 𝒫ℯ𝒶𝒸ℯ𝓉𝒽ℯ𝒻𝒾𝓇𝓈𝓉")
        self.assertEqual(result_banner("loss"), "💀 𝔻𝔼𝔽𝔼𝔸𝕋")
        self.assertEqual(result_banner("win"), "🏆 𝕎𝕀ℕ")

    def test_moderation_banner_only_for_acts_not_acks(self):
        self.assertEqual(moderation_banner("warn"), "⚠️ 𝚆𝙰𝚁𝙽𝙸𝙽𝙶")
        self.assertEqual(moderation_banner("ban"), "🔨 𝙱𝙰𝙽𝙽𝙴𝙳")
        self.assertEqual(moderation_banner("mute"), "🔇 𝙼𝚄𝚃𝙴𝙳")
        # Acks and reports carry no banner — framing a one-word
        # ack is noise.
        self.assertEqual(moderation_banner("pin"), "")
        self.assertEqual(moderation_banner("purge"), "")
        self.assertEqual(moderation_banner("slowmode"), "")


class MusicCardDesignTests(unittest.TestCase):
    def test_card_uses_the_settled_map_and_keeps_the_footer(self):
        from nomorals.media.music_card import render_music_caption

        caption = render_music_caption("Lose My Mind", "I&T")
        self.assertIn("𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼", caption)
        self.assertIn("ℒℴ𝓈ℯ ℳ𝓎 ℳ𝒾𝓃𝒹", caption)
        self.assertIn("ℐ&𝒯", caption)
        # The footer is the house stamp, exactly as it is.
        self.assertTrue(caption.rstrip().endswith(
            "Powered by peacethefirst"))
        self.assertIn(divider(), caption)

    def test_stage_keeps_the_diagnostic_line_plain(self):
        from nomorals.media.music_card import render_music_stage

        stage = render_music_stage(
            "Lose My Mind", "I&T",
            "couldn't download the audio: download failed")
        self.assertIn("𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼", stage)
        self.assertIn("couldn't download the audio: download failed",
                      stage)

    def test_url_title_stays_plain_and_tappable(self):
        from nomorals.media.music_card import render_music_text_card

        card = render_music_text_card(
            "https://soundcloud.com/it50l02/lose-my-mind", "")
        self.assertIn("https://soundcloud.com/it50l02/lose-my-mind",
                      card)

    def test_empty_title_falls_back(self):
        from nomorals.media.music_card import render_music_text_card

        # "audio" in script — the 'o' is the Letterlike resident ℴ.
        self.assertIn("𝒶𝓊𝒹𝒾ℴ",
                      render_music_text_card("", ""))


class PicklistDesignTests(unittest.TestCase):
    def _list(self):
        from nomorals.media.picklist import format_picklist

        cands = [
            SimpleNamespace(title="Lose My Mind", artist="I&T",
                            duration=248.0, kind="soundcloud",
                            source_name="SoundCloud",
                            downloadable=True),
            SimpleNamespace(title="Catch Me If I Lose My Mind",
                            artist="T-Rock", duration=225.0,
                            kind="soundcloud", source_name="SoundCloud",
                            downloadable=True),
        ]
        return format_picklist(cands, "Lose my mind By T. I BLAZE",
                               "418b837d")

    def test_list_is_designed_but_the_load_bearing_lines_hold(self):
        from nomorals.social.chat.design import name as _name

        text = self._list()
        self.assertIn("𝕄𝕌𝕊𝕀ℂ ℙ𝕀ℂ𝕂", text)
        self.assertIn("— pick one", text)
        # Row numbers stay ASCII (the button derivation regex
        # reads ^(\d{1,2})\. ) and the token stays plain. The ROWS
        # themselves wear the design now (owner order 2026-12-05):
        # title and artist are names in script.
        self.assertIn(
            f"1. {_name('Lose My Mind')} — {_name('I&T')} (4:08) "
            "[SoundCloud]",
            text)
        self.assertIn("pick:418b837d", text)

    def test_buttons_still_derive_from_the_designed_list(self):
        from nomorals.social.chat.tgbot_buttons import buttons_for_text

        kb = buttons_for_text(self._list())
        self.assertTrue(kb, "no buttons derived from the pick-list")
        flat = [data for row in kb for _, data in row]
        self.assertIn("play pick 418b837d 1", flat)
        self.assertIn("play pick 418b837d 2", flat)


class GameResultDesignTests(unittest.TestCase):
    def _card(self):
        from nomorals.games.engine import render_game_over_card
        from nomorals.games.players import Player

        p1 = Player.from_sender("telegram", "111", "Peacethefirst")
        p2 = Player.from_sender("telegram", "222", "Ada")
        return render_game_over_card(
            "slots", [p1, p2], {p1.key: 540, p2.key: 210},
            winner_label="Peacethefirst",
            balances={p1.key: 1250, p2.key: 300})

    def test_card_head_stays_load_bearing(self):
        card = self._card()
        self.assertIn("🏁 𝐬𝐥𝐨𝐭𝐬 — final", card)
        self.assertNotIn("**", card)
        self.assertIn("🏆 𝕎𝕀ℕ · 𝒫ℯ𝒶𝒸ℯ𝓉𝒽ℯ𝒻𝒾𝓇𝓈𝓉", card)
        # coin amounts wear 🪙 (owner order 2026-12-03) — the
        # "𝟙𝟚𝟝𝟘c" form is the replaced state.
        self.assertIn("🥇 𝒫ℯ𝒶𝒸ℯ𝓉𝒽ℯ𝒻𝒾𝓇𝓈𝓉 · 𝟝𝟜𝟘 score · 🪙 𝟙𝟚𝟝𝟘",
                      card)

    def test_rematch_strip_still_derives(self):
        from nomorals.social.chat.tgbot_buttons import buttons_for_text

        kb = buttons_for_text(self._card())
        labels = [label for row in kb for label, _ in row]
        # Hardcoded-buttons S2 fix: the rematch names the game
        # parsed from the card head ("Rematch slots" here).
        self.assertIn("🟢 🔁 Rematch slots", labels)

    def test_no_winner_means_no_banner(self):
        from nomorals.games.engine import render_game_over_card
        from nomorals.games.players import Player

        p1 = Player.from_sender("telegram", "111", "Peacethefirst")
        card = render_game_over_card(
            "slots", [p1], {p1.key: 100}, balances={p1.key: 50})
        self.assertNotIn("𝕎𝕀ℕ", card)
        self.assertIn("🏁 𝐬𝐥𝐨𝐭𝐬 — final", card)
        self.assertNotIn("**", card)


class LeaderboardDesignTests(unittest.TestCase):
    def test_board_uses_the_settled_map(self):
        from nomorals.games.players import Leaderboard

        class FakeStore:
            def all(self, limit=500):
                return [SimpleNamespace(
                    key="telegram:111", name="Peacethefirst",
                    platform="telegram", points=540, wins=26,
                    losses=4, win_rate=0.867, streak=5,
                    games_played=30, per_game={})]

        text = Leaderboard(FakeStore()).render(10)
        self.assertIn("🏆 𝕃𝔼𝔸𝔻𝔼ℝ𝔹𝕆𝔸ℝ𝔻", text)
        self.assertIn("𝒫ℯ𝒶𝒸ℯ𝓉𝒽ℯ𝒻𝒾𝓇𝓈𝓉 — 𝟝𝟜𝟘 pts · 𝟚𝟞W-𝟜L · 𝟠𝟟%",
                      text)


class SkillDesignTests(unittest.TestCase):
    def _learn(self):
        from nomorals.agents.partner.runtime_games import RuntimeGamesMixin
        from nomorals.games.engine import GameEngine
        from nomorals.games.players import Player
        from nomorals.storage.db import Database

        db = Database(":memory:")
        db.migrate()

        class Ctx:
            def __init__(self, _db):
                self.db = _db

        engine = GameEngine(Ctx(db), send=lambda chat, text: None)
        stub = SimpleNamespace(context=SimpleNamespace())
        stub._game_engine = lambda: engine
        p = Player.from_sender("telegram", "456", "Ada")
        engine.store.add_coins(p, 5375, "test")
        engine.store.add_xp(p.key, 2700)
        return RuntimeGamesMixin._control_skills(
            stub, "learn slaying_force", player=p)

    def test_learn_reply_is_designed_and_buttons_stay_plain(self):
        reply = self._learn()
        self.assertIn("learned 𝒮𝓁𝒶𝓎𝒾𝓃ℊ ℱℴ𝓇𝒸ℯ!", reply.text)
        # coins render 🪙 (owner order 2026-12-03) — the "375c"
        # form is the replaced state, not the format.
        self.assertIn("🪙 𝟛𝟟𝟝 left", reply.text)
        labels = [label for row in (getattr(reply, "buttons", None) or [])
                  for label, _ in row]
        self.assertIn("⬆️ Upgrade Slaying Force (🪙 9000)", labels)


class ModerationDesignTests(unittest.TestCase):
    def _reply(self, moment, text, **kw):
        from nomorals.agents.partner.runtime_group import RuntimeGroupMixin

        stub = SimpleNamespace(
            _mention_for=lambda message, uid, allow_html=False: (
                f"@{uid}", [uid]))
        return RuntimeGroupMixin._admin_reply(
            stub, SimpleNamespace(), moment, text, **kw)

    def test_warn_carries_its_banner(self):
        text = self._reply("warn", "⚠️ Peacethefirst: warning 1/3")
        self.assertTrue(text.startswith("⚠️ 𝚆𝙰𝚁𝙽𝙸𝙽𝙶\n"))
        self.assertIn("warning 1/3", text)

    def test_warn_with_tag_keeps_tag_first(self):
        # The tagging contract: the tag leads, on the same line as
        # the banner; the body follows underneath. With a target
        # the reply rides an ActionableMessage (the ping list),
        # so read its text.
        reply = self._reply(
            "warn", "⚠️ Peacethefirst: warning 1/3",
            tag_user_id=123)
        text = getattr(reply, "text", reply)
        self.assertTrue(text.startswith(
            "@123 ⚠️ 𝚆𝙰𝚁𝙽𝙸𝙽𝙶\n⚠️ Peacethefirst: warning 1/3"))

    def test_pin_stays_exactly_as_it_was(self):
        self.assertEqual(self._reply("pin", "📌 pinned."),
                         "📌 pinned.")


class EconomyCardDesignTests(unittest.TestCase):
    def _render(self, card):
        from nomorals.agents.partner.runtime_group import RuntimeGroupMixin

        surface = SimpleNamespace(
            store=SimpleNamespace(settings=lambda key: {}))
        stub = SimpleNamespace()
        stub._group_surface = lambda: surface
        message = SimpleNamespace(
            chat=SimpleNamespace(key="telegram:1",
                                 platform="telegram-bot"))
        return RuntimeGroupMixin._card(stub, message, card)

    def test_economy_title_is_the_settled_header(self):
        from nomorals.social.chat.typography import (
            STAMP_TEXT_STYLED,
            Card,
        )

        text = self._render(Card("economy", title="Payment sent",
                                 icon="💸"))
        self.assertIn("💸 <b>ℙ𝔸𝕐𝕄𝔼ℕ𝕋 𝕊𝔼ℕ𝕋</b>", text)
        # The stamp is untouched by the design system: the
        # rendering path stamps it exactly as before.
        self.assertIn(STAMP_TEXT_STYLED, text)

    def test_menu_title_is_not_restyled(self):
        from nomorals.social.chat.typography import Card

        text = self._render(Card("menu", title="Help", icon="📖"))
        self.assertIn("<b>Help</b>", text)
        self.assertNotIn("ℍ𝔼𝕃ℙ", text)


if __name__ == "__main__":
    unittest.main()
