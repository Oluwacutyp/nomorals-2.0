"""Analysis-chart lane (owner ask, 2026-12-03): /game analysis
grows a chart.

End to end, through the real engine and the real runtime handlers:

- the chart plots the analysis's own records (career ledger,
  game_stats, finished arena rooms) — every plotted number is
  asserted against the records themselves, never the render.
- play styles are NAMED from the measured pattern (aggression,
  patience, skill reliance, defense, clutch) with the evidence
  line carrying the real numbers; fewer than 3 decisive fights
  earns no name.
- the chart is JS canvas through headless Chromium (HtmlFrameSession)
  — never matplotlib: the module source must not mention it.
- the analysis gets its own button on the profile, stats and final
  screens, and a back button that returns to the surface that
  opened it.
- the chart rides the media head (photo + full text + buttons in
  one message) when the text fits the caption cap; when it cannot,
  the photo goes first with its one-line headline and the full
  text follows as the reply — the chart is never silently dropped.
"""
from __future__ import annotations

import unittest
from unittest import mock

from PIL import Image

from nomorals.agents.partner.runtime_games import RuntimeGamesMixin
from nomorals.games.analysis import build_analysis
from nomorals.games.analysis_chart import (
    chart_headline,
    collect_chart_data,
    derive_play_style,
    render_analysis_chart,
    render_chart_html,
)
from nomorals.games.players import Player
from nomorals.social.chat.tgbot_buttons import buttons_for_text
from tests.test_game_ux import (
    _ENGINES,
    KEY,
    _decisive,
    _finished_arena_states,
    _make,
    _play_to_weave_win,
    _setup_player,
    _text,
)


def _setup_bot_player(engine, stub):
    """Ada as the Bot API endpoint sees her: same ledger key as the
    plain-telegram Ada (the identity aliases telegram-bot to
    telegram), but platform telegram-bot — the media-capable
    endpoint the chart renders for."""
    p = _setup_player(engine, stub)
    return Player.from_sender("telegram-bot", "456", p.name)


def _fake_png() -> str:
    import os
    import tempfile

    fd, tmp = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    img = Image.new("RGB", (1200, 900), (14, 20, 32))
    img.save(tmp)
    return tmp


def _arena_data(**over):
    """A chart-data dict shaped like collect_chart_data's output."""
    base = {
        "name": "Ada",
        "level": 11,
        "xp": 3630,
        "career": {"games": 12, "wins": 8, "losses": 4, "draws": 0,
                   "win_pct": 67, "streak": 2, "best_streak": 4},
        "per_game": [{"game": "arena", "played": 12, "won": 8,
                      "win_rate": 67, "best_score": 0}],
        "arena": {"decisive": 12, "abandoned": 0, "wins": 8,
                  "losses": 4, "avg_dealt": 24, "avg_taken": 11,
                  "avg_turns": 9, "dual_casts": 22, "dodges_you": 6,
                  "dodges_house": 3, "potions": 2, "flawless": 1,
                  "brutal": 1, "comeback": 1},
        "usage": {"tracked": 12, "total_skill_uses": 30,
                  "total_combo_uses": 5,
                  "top_skills": [{"name": "Dragon Punch", "uses": 18}],
                  "top_combos": [{"name": "Dragon's Roar",
                                  "uses": 5}]},
        "form": [{"won": True, "dealt": 30, "taken": 8, "turns": 7,
                  "house": "Rook"},
                 {"won": False, "dealt": 18, "taken": 26, "turns": 12,
                  "house": "Rook"},
                 {"won": True, "dealt": 28, "taken": 5, "turns": 6,
                  "house": "Rook"}],
    }
    base.update(over)
    return base


class AnalysisChartTests(unittest.TestCase):
    def tearDown(self):
        while _ENGINES:
            _ENGINES.pop().shutdown()
        super().tearDown()

    # ── play styles are named from the numbers ──
    def test_style_names_come_from_the_numbers(self):
        cases = [
            # skill-first + aggressive -> Blitz Caster
            ("Blitz Caster", {"arena": {"decisive": 12, "avg_dealt": 30,
                                        "avg_taken": 10, "avg_turns": 7,
                                        "dual_casts": 24, "dodges_you": 2,
                                        "flawless": 0, "brutal": 0,
                                        "comeback": 0},
                              "usage": {"tracked": 12,
                                        "total_skill_uses": 40}}),
            # raw damage, no skills -> Brawler
            ("Brawler", {"arena": {"decisive": 10, "avg_dealt": 28,
                                   "avg_taken": 12, "avg_turns": 8,
                                   "dual_casts": 2, "dodges_you": 1,
                                   "flawless": 0, "brutal": 0,
                                   "comeback": 0},
                         "usage": {"tracked": 10,
                                   "total_skill_uses": 2}}),
            # long fights + dodges -> Patient Duelist
            ("Patient Duelist", {"arena": {"decisive": 10, "avg_dealt": 12,
                                          "avg_taken": 14, "avg_turns": 18,
                                          "dual_casts": 2, "dodges_you": 12,
                                          "flawless": 0, "brutal": 0,
                                          "comeback": 0},
                               "usage": {"tracked": 10,
                                         "total_skill_uses": 5}}),
            # long fights, no dodges -> Grinder
            ("Grinder", {"arena": {"decisive": 10, "avg_dealt": 12,
                                   "avg_taken": 14, "avg_turns": 18,
                                   "dual_casts": 2, "dodges_you": 1,
                                   "flawless": 0, "brutal": 0,
                                   "comeback": 0},
                        "usage": {"tracked": 10,
                                  "total_skill_uses": 5}}),
            # wins the close ones -> Clutch Finisher
            ("Clutch Finisher", {"arena": {"decisive": 10, "avg_dealt": 14,
                                           "avg_taken": 13, "avg_turns": 9,
                                           "dual_casts": 3, "dodges_you": 2,
                                           "flawless": 2, "brutal": 1,
                                           "comeback": 2},
                                "usage": {"tracked": 10,
                                          "total_skill_uses": 8}}),
            # takes little, deals little -> Guardian
            ("Guardian", {"arena": {"decisive": 10, "avg_dealt": 8,
                                    "avg_taken": 14, "avg_turns": 9,
                                    "dual_casts": 1, "dodges_you": 9,
                                    "flawless": 0, "brutal": 0,
                                    "comeback": 0},
                         "usage": {"tracked": 10,
                                   "total_skill_uses": 3}}),
            # nothing dominates -> All-Rounder
            ("All-Rounder", {"arena": {"decisive": 10, "avg_dealt": 14,
                                       "avg_taken": 13, "avg_turns": 9,
                                       "dual_casts": 5, "dodges_you": 3,
                                       "flawless": 0, "brutal": 0,
                                       "comeback": 0},
                            "usage": {"tracked": 10,
                                      "total_skill_uses": 12}}),
        ]
        for want, over in cases:
            data = _arena_data(**over)
            style = derive_play_style(data)
            self.assertEqual(style["name"], want, over)
            # the evidence line carries the real numbers, not the name
            self.assertIn(str(data["arena"]["avg_dealt"]),
                          style["evidence"])
            self.assertIn(str(data["arena"]["avg_taken"]),
                          style["evidence"])

    def test_thin_player_gets_no_style_name(self):
        data = _arena_data(arena={"decisive": 2, "avg_dealt": 20,
                                  "avg_taken": 10, "avg_turns": 7,
                                  "dual_casts": 4, "dodges_you": 1,
                                  "flawless": 0, "brutal": 0,
                                  "comeback": 0})
        style = derive_play_style(data)
        self.assertEqual(style["name"], "")
        self.assertIn("still forming", style["evidence"])
        self.assertIn("2 decisive", style["evidence"])

    # ── the chart plots the real records ──
    def test_chart_data_matches_the_records(self):
        engine, db, stub = _make()
        p = _setup_player(engine, stub)
        _settle, _attempts = _play_to_weave_win(engine, p)
        data = collect_chart_data(db, p.key, display_name=p.name)
        self.assertIsNotNone(data)
        assert data is not None
        prof = engine.store.get_for(p)
        self.assertEqual(data["career"]["games"], prof.games_played)
        self.assertEqual(data["career"]["wins"], prof.wins)
        self.assertEqual(data["career"]["losses"], prof.losses)
        states = _finished_arena_states(db, p.key)
        dec = _decisive(states)
        self.assertEqual(data["arena"]["decisive"], len(dec))
        n = len(dec)
        self.assertEqual(
            data["arena"]["avg_dealt"],
            sum(int(s.get("dmg_dealt", 0)) for s, _ in dec) // n)
        self.assertEqual(
            data["arena"]["avg_taken"],
            sum(int(s.get("dmg_taken", 0)) for s, _ in dec) // n)
        self.assertEqual(
            data["arena"]["dual_casts"],
            sum(int(s.get("dual_casts", 0)) for s, _ in dec))
        # the form line is the same fights, chronological: the
        # oldest of the last 8 first
        self.assertEqual(len(data["form"]), min(8, len(dec)))
        first = dec[max(0, len(dec) - 8)][0]
        self.assertEqual(data["form"][0]["dealt"],
                         int(first.get("dmg_dealt", 0)))

    def test_chart_html_carries_every_plotted_number(self):
        engine, db, stub = _make()
        p = _setup_player(engine, stub)
        _settle, _attempts = _play_to_weave_win(engine, p)
        data = collect_chart_data(db, p.key, display_name=p.name)
        assert data is not None
        style = derive_play_style(data)
        page = render_chart_html(data, style)
        # the style name and its evidence ride the page
        if style["name"]:
            self.assertIn(style["name"], page)
        self.assertIn(style["evidence"], page)
        # every per-game row: name + win rate in the payload
        for g in data["per_game"]:
            self.assertIn(g["game"], page)
            self.assertIn(f'"win_rate": {g["win_rate"]}', page)
        # every top skill / combo: name + uses in the payload
        for sk in data["usage"]["top_skills"]:
            self.assertIn(sk["name"], page)
            self.assertIn(f'"uses": {sk["uses"]}', page)
        for cb in data["usage"]["top_combos"]:
            self.assertIn(cb["name"], page)
        # the stat strip: the arena aggregates in the payload
        for key in ("decisive", "avg_dealt", "avg_taken", "avg_turns",
                    "dual_casts", "dodges_you", "potions"):
            self.assertIn(f'"{key}": {data["arena"][key]}', page)
        # the form line: each fight's damage
        for f in data["form"]:
            self.assertIn(f'"dealt": {f["dealt"]}', page)

    def test_chart_is_js_canvas_never_matplotlib(self):
        import pathlib

        src = pathlib.Path(__file__).parent.parent.joinpath(
            "nomorals", "games", "analysis_chart.py").read_text("utf-8")
        # no matplotlib import or use anywhere — the word may appear
        # in the module docstring naming the rule, never as code
        self.assertNotIn("import matplotlib", src)
        self.assertNotIn("from matplotlib", src)
        self.assertNotIn("plt.", src)
        self.assertIn("getContext('2d')", src)
        self.assertIn("HtmlFrameSession", src)

    def test_no_games_means_no_chart(self):
        _engine, db, _stub = _make()
        # a player who never played: no career, no chart — the
        # render refuses before any browser work.
        fresh = Player.from_sender("telegram", "999", "Fresh")
        self.assertIsNone(collect_chart_data(db, fresh.key))
        res = render_analysis_chart(db, fresh.key, out_path="/tmp/nope.png")
        self.assertFalse(res["ok"])
        self.assertEqual(res["reason"], "no games on record")

    def test_headline_is_short_and_names_the_style(self):
        data = _arena_data()
        style = derive_play_style(data)
        head = chart_headline(data, style)
        self.assertLessEqual(len(head), 1024)
        self.assertIn("Ada", head)
        self.assertIn("8W 4L", head)
        self.assertIn(style["name"], head)

    # ── buttons: analysis has its own, back returns ──
    def test_final_carries_analysis_button(self):
        engine, db, stub = _make()
        p = _setup_player(engine, stub)
        settle, _attempts = _play_to_weave_win(engine, p)
        rows = buttons_for_text(settle)
        flat = [pair for row in rows for pair in row]
        self.assertIn(("⚪ 📊 Analysis", "game analysis from:final"), flat)

    def test_analysis_button_on_profile_stats_and_back(self):
        engine, db, stub = _make()
        p = _setup_bot_player(engine, stub)
        _settle, _attempts = _play_to_weave_win(engine, p)
        # profile -> analysis, back -> profile
        prof_reply = RuntimeGamesMixin._control_game(
            stub, "profile", KEY, player=p, kind="dm")
        self.assertIn("game analysis from:profile",
                      [d for _row in getattr(prof_reply, "buttons", [])
                       for _l, d in _row])
        reply = RuntimeGamesMixin._control_game(
            stub, "analysis from:profile", KEY, player=p, kind="dm")
        labels = [lbl for row in getattr(reply, "buttons", [])
                  for lbl, _ in row]
        cbs = [d for row in getattr(reply, "buttons", [])
               for _l, d in row]
        self.assertIn("⬅️ Back", labels)
        self.assertIn("game profile", cbs)
        back = RuntimeGamesMixin._control_game(
            stub, "profile", KEY, player=p, kind="dm")
        # the back tap lands on the same profile sheet (the name is
        # styled in script font, so compare the whole render)
        self.assertEqual(
            _text(back),
            _text(RuntimeGamesMixin._control_game(
                stub, "profile", KEY, player=p, kind="dm")))
        # stats -> analysis, back -> stats (and the tap lands).
        # The stats verb renders via the mixin's static
        # _profile_line, which the bare test stub lacks — attach it.
        stub._profile_line = RuntimeGamesMixin._profile_line
        reply = RuntimeGamesMixin._control_game(
            stub, "analysis from:stats", KEY, player=p, kind="dm")
        cbs = [d for row in getattr(reply, "buttons", [])
               for _l, d in row]
        self.assertIn("stats", cbs)
        back = RuntimeGamesMixin._control_game(
            stub, "stats", KEY, player=p, kind="dm")
        self.assertEqual(
            _text(back),
            _text(RuntimeGamesMixin._control_game(
                stub, "stats", KEY, player=p, kind="dm")))
        # typed (no source) -> back -> profile
        reply = RuntimeGamesMixin._control_game(
            stub, "analysis", KEY, player=p, kind="dm")
        cbs = [d for row in getattr(reply, "buttons", [])
               for _l, d in row]
        self.assertIn("game profile", cbs)

    # ── wiring: the chart rides the reply, the text never changes ──
    def test_analysis_chart_wiring_attaches_media(self):
        engine, db, stub = _make()
        p = _setup_bot_player(engine, stub)
        _settle, _attempts = _play_to_weave_win(engine, p)
        png = _fake_png()
        fake = {"ok": True, "path": png, "width": 1200, "height": 900,
                "style": {"name": "Brawler", "evidence": "x", "axes": {}},
                "headline": "📊 GAME ANALYSIS — Ada · 1W 0L · Brawler",
                "panels": []}
        plain = build_analysis(db, p.key, display_name=p.name)
        with mock.patch(
                "nomorals.games.analysis_chart.render_analysis_chart",
                return_value=fake):
            reply = RuntimeGamesMixin._control_game(
                stub, "analysis", KEY, player=p, kind="dm")
        # the text is byte-identical to the chartless render
        self.assertEqual(_text(reply), plain)
        # and the chart rides as the media head, not a second send
        self.assertEqual(getattr(reply, "media", None),
                         {"path": png, "kind": "image",
                          "caption": fake["headline"]})
        # a charted render is a fresh photo: no live-session edit
        self.assertEqual(getattr(reply, "session", None), "")

    def test_analysis_text_unchanged_when_chart_fails(self):
        engine, db, stub = _make()
        p = _setup_bot_player(engine, stub)
        _settle, _attempts = _play_to_weave_win(engine, p)
        plain = build_analysis(db, p.key, display_name=p.name)
        with mock.patch(
                "nomorals.games.analysis_chart.render_analysis_chart",
                return_value={"ok": False, "reason": "boom"}):
            reply = RuntimeGamesMixin._control_game(
                stub, "analysis", KEY, player=p, kind="dm")
        self.assertEqual(_text(reply), plain)
        self.assertIsNone(getattr(reply, "media", None))
        # the session is exactly today's: the stats live session
        self.assertEqual(getattr(reply, "session", None), "stats")

    def test_analysis_skips_chart_off_media_platforms(self):
        engine, db, stub = _make()
        p = _setup_player(engine, stub)  # platform "telegram"
        _settle, _attempts = _play_to_weave_win(engine, p)
        plain = build_analysis(db, p.key, display_name=p.name)
        with mock.patch(
                "nomorals.games.analysis_chart.render_analysis_chart",
                side_effect=AssertionError("must not render")) as m:
            reply = RuntimeGamesMixin._control_game(
                stub, "analysis", KEY, player=p, kind="dm")
        self.assertEqual(_text(reply), plain)
        self.assertIsNone(getattr(reply, "media", None))
        m.assert_not_called()
