"""S1+S2 hardcoded-buttons fix — mechanism + acceptance tests.

The generic Rematch / Next / Leaderboard strip (S1, stamped by
``adaptive_buttons._game_buttons`` on every ``output_kind="game"``
reply) and the Rematch / Next / Arena / Expert settle strip (S2,
``tgbot_buttons.buttons_for_text`` game-results pattern) pasted the
same actions on every game moment. Each moment now carries its own
declared actions — the survey's 19 rows plus the two exhibits the
owner reported (property reply with no buttons; ``/game profile``
carrying "Rematch profile").

Failing-first: on the pre-fix tree these tests fail — the wrong
strip appears, or no buttons at all where the moment names its
actions. On the fixed tree they pass.
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from nomorals.agents.partner.runtime_games import RuntimeGamesMixin
from nomorals.agents.partner.runtime_group import RuntimeGroupMixin
from nomorals.games.players import Player
from nomorals.social.chat.adaptive_buttons import adaptive_buttons_for
from nomorals.social.chat.tgbot_buttons import (
    ActionableMessage,
    buttons_for_text,
)
from nomorals.storage.db import Database


def _cmds(out):
    """Flattened [(label, callback)] from a handler reply, [] if plain."""
    if isinstance(out, ActionableMessage):
        return [(label, data) for row in (out.buttons or [])
                for label, data in row]
    return []


def _labels(out):
    return [label for label, _ in _cmds(out)]


def _datas(out):
    return [data for _, data in _cmds(out)]


def _settle_text(game: str, *, purse: bool = False) -> str:
    """A realistic settle: the game-over card head + the credited tail."""
    tail = ("points credited · wagers settled in the purse"
            if purse else "points and coins credited")
    return (f"🏁 **{game}** — final\n"
            f"🥇 Alice — 10 score\n"
            f"50 {tail}.")


class _Stub(RuntimeGamesMixin):
    """A runtime with a real engine and no-op side channels."""

    def __init__(self, db):
        self.context = SimpleNamespace(db=db)
        self.sent: list[tuple[str, str]] = []

    def _game_send(self, chat, text):
        self.sent.append((chat, text))

    def _game_suggest(self, name):
        return None

    def _group_system_blocked(self, chat_key):
        return False

    def _group_coin_sink(self, *args, **kwargs):
        return None

    def _group_wager_purse(self, *args, **kwargs):
        return None

    def _game_table_sink(self, room, event):
        return None

    def _live_session_registry(self):
        class _Registry:
            def lookup(self, *args, **kwargs):
                return None

        return _Registry()

    def _relay_send(self, chat_key, text, **kwargs):
        self.sent.append((chat_key, text))
        return True


def _make_stub():
    db = Database(":memory:")
    db.migrate()
    stub = _Stub(db)
    alice = Player(key="local:alice", platform="local", name="Alice")
    bob = Player(key="local:bob", platform="local", name="Bob")
    return stub, db, alice, bob


def _engine(stub):
    return stub._game_engine()


def _give_coins(stub, player, amount=100000):
    _engine(stub).store.add_coins(player, amount, "test-grant")


class S1MechanismTests(unittest.TestCase):
    """The kind handler (S1): no declared actions → no *rematch*
    strip — the family navigation answers instead.

    SUPERSEDED (slice 48): these pins were written when a game
    payload declaring no actions earned no keyboard at all. The
    wide-buttons ship (d200cac, 2026-12-11) answers that case
    with the game family's own navigation (Games / Leaderboard /
    Home) — "a game-kind output never ships buttonless", pinned
    by test_contextual_buttons_live
    .test_game_family_fallback_never_ships_buttonless. The S1
    rule that survives is narrower: no REMATCH strip is ever
    minted for a payload that declares no actions — the family
    strip below carries no rematch.
    """

    def test_no_actions_gets_family_nav(self):
        kb = adaptive_buttons_for(
            output_kind="game", payload={"game": "profile"},
            text="Alice — level 1")
        self.assertEqual(kb, [[("🎮 Games", "game list"),
                               ("🏆 Leaderboard", "game leaderboard")],
                              [("🏠 Home", "menu")]])

    def test_no_payload_gets_family_nav(self):
        kb = adaptive_buttons_for(output_kind="game", payload=None,
                                  text="Alice — level 1")
        self.assertEqual(kb, [[("🎮 Games", "game list"),
                               ("🏆 Leaderboard", "game leaderboard")],
                              [("🏠 Home", "menu")]])

    def test_declared_actions_render(self):
        kb = adaptive_buttons_for(
            output_kind="game",
            payload={"actions": [("⚔️ Cast in Arena", "game arena"),
                                 ("🥋 My skills", "skill")]},
            text="learned!")
        # Declared actions render, plus the Home row the shared
        # style layer appends to every kind strip.
        self.assertEqual(kb, [[("⚔️ Cast in Arena", "game arena"),
                               ("🥋 My skills", "skill")],
                              [("🏠 Home", "menu")]])

    def test_declared_all_over_budget_gets_family_nav(self):
        kb = adaptive_buttons_for(
            output_kind="game",
            payload={"actions": [("Too long", "x" * 60)]},
            text="learned!")
        # All declared actions over budget: the kind handler
        # returns None (never a truncated query) and the
        # dispatcher answers with the family navigation — never a
        # rematch strip for a message that is not a fight.
        self.assertEqual(kb, [[("🎮 Games", "game list"),
                               ("🏆 Leaderboard", "game leaderboard")],
                              [("🏠 Home", "menu")]])

    def test_kind_none_falls_through_to_settle_pattern(self):
        # A game reply that declares nothing falls through to the
        # text patterns — a settle still earns its rematch.
        # The strip gained rows since this pin was written: Profile
        # (game-UX ship, the arena final carries a Profile button)
        # and Analysis (analysis-chart ship, from:final backs to
        # the game menu). The Rematch / Leaderboard pair is intact.
        # The shared style layer also appends the Home row.
        kb = adaptive_buttons_for(
            output_kind="game", payload={"game": "trivia"},
            text=_settle_text("trivia"))
        self.assertEqual(kb, [[("🔁 Rematch trivia", "game rematch"),
                               ("🏆 Leaderboard", "game leaderboard")],
                              [("👤 Profile", "game profile"),
                               ("📊 Analysis",
                                "game analysis from:final")],
                              [("🏠 Home", "menu")]])


class S2MechanismTests(unittest.TestCase):
    """The settle pattern (S2): names the game that settled."""

    def test_names_the_settled_game(self):
        # The strip gained rows since this pin was written: Profile
        # (game-UX ship) and Analysis from:final (analysis-chart
        # ship). The Rematch / Leaderboard pair is intact.
        kb = buttons_for_text(_settle_text("trivia"))
        self.assertEqual(kb, [[("🔁 Rematch trivia", "game rematch"),
                               ("🏆 Leaderboard", "game leaderboard")],
                              [("👤 Profile", "game profile"),
                               ("📊 Analysis",
                                "game analysis from:final")]])

    def test_fair_game_gets_fairness(self):
        kb = buttons_for_text(_settle_text("blackjack"))
        self.assertEqual(kb, [[("🔁 Rematch blackjack", "game rematch"),
                               ("🏆 Leaderboard", "game leaderboard")],
                              [("👤 Profile", "game profile"),
                               ("📊 Analysis",
                                "game analysis from:final")],
                              [("🔒 Fairness", "game fair")]])

    def test_house_wins_without_head_is_plain_rematch(self):
        kb = buttons_for_text(
            "The House wins! 50 points and coins credited.")
        self.assertEqual(kb, [[("🔁 Rematch", "game rematch"),
                               ("🏆 Leaderboard", "game leaderboard")],
                              [("👤 Profile", "game profile"),
                               ("📊 Analysis",
                                "game analysis from:final")]])

    def test_purse_trigger(self):
        kb = buttons_for_text(_settle_text("blackjack", purse=True))
        self.assertEqual(kb, [[("🔁 Rematch blackjack", "game rematch"),
                               ("🏆 Leaderboard", "game leaderboard")],
                              [("👤 Profile", "game profile"),
                               ("📊 Analysis",
                                "game analysis from:final")],
                              [("🔒 Fairness", "game fair")]])

    def test_no_next_arena_expert_anywhere(self):
        for game in ("trivia", "blackjack", "slots", "ttt"):
            kb = buttons_for_text(_settle_text(game))
            labels = [label for row in (kb or []) for label, _ in row]
            self.assertNotIn("⏭️ Next", labels)
            self.assertNotIn("🏟️ Arena", labels)
            self.assertNotIn("💀 Expert", labels)


class ProfileExhibitTests(unittest.TestCase):
    """Owner exhibit 2: /game profile never carries "Rematch profile"."""

    def test_profile_carries_arena_shop_leaderboard(self):
        stub, db, alice, _ = _make_stub()
        try:
            out = stub._control_game("profile", "local:alice",
                                     player=alice, kind="dm")
            self.assertNotIn("Rematch profile", _labels(out))
            # Stat-buttons edit-in-place lane: the profile is the
            # stats live session's second view, so it carries the
            # way back to the sheet (the exact list below is the
            # post-fix behaviour, not the pre-fix one).
            # Two rows joined since: Analysis from:profile
            # (analysis-chart ship) and Back to stats (format
            # sweep — every connected view carries its way back).
            self.assertEqual(
                _cmds(out),
                [("⚔️ Arena", "game arena"),
                 ("🛒 Shop", "game shop"),
                 ("🏆 Leaderboard", "game leaderboard"),
                 ("📊 My stats", "stats"),
                 ("📊 Analysis", "game analysis from:profile"),
                 ("↩️ Back", "stats")])
        finally:
            _engine(stub).shutdown()


class GameMomentTests(unittest.TestCase):
    """Survey rows 1–19: each moment carries ITS declared actions."""

    def setUp(self):
        self.stub, self.db, self.alice, self.bob = _make_stub()
        self.chat = "local:alice"

    def tearDown(self):
        _engine(self.stub).shutdown()

    def _game(self, tail, player=None):
        return self.stub._control_game(
            tail, self.chat, player=player or self.alice, kind="dm")

    # row 1 — balance
    def test_balance_offers_play(self):
        out = self._game("balance")
        self.assertEqual(_cmds(out), [("🎮 Play", "game list")])

    # row 2 — shop list: Buy per consumable in the text list
    def test_shop_offers_buy_per_item(self):
        out = self._game("shop")
        engine = _engine(self.stub)
        items = [i for i in engine.economy.catalog("")
                 if i.slug not in ("gear_sword", "gear_armor")]
        # The format sweep added Inventory + Back (to the profile)
        # beside the Buy buttons — the buy set itself is unchanged.
        self.assertEqual(
            {d for d in _datas(out) if d.startswith("game shop buy ")},
            {f"game shop buy {i.slug}" for i in items})
        self.assertIn("inventory", _datas(out))
        self.assertIn("game profile", _datas(out))
        self.assertTrue(all(label.startswith("🛒 Buy ")
                            for label, data in _cmds(out)
                            if data.startswith("game shop buy ")))

    # row 2b — shop buy result: Shop + Inventory
    def test_shop_buy_result_offers_shop_and_inventory(self):
        _give_coins(self.stub, self.alice)
        engine = _engine(self.stub)
        slug = next(i.slug for i in engine.economy.catalog("")
                    if i.slug not in ("gear_sword", "gear_armor"))
        out = self._game(f"shop buy {slug}")
        self.assertEqual(_cmds(out), [("🛒 Shop", "game shop"),
                                      ("🎒 Inventory", "inventory")])

    # row 3 — leaderboard
    def test_leaderboard_offers_play_and_stats(self):
        out = self._game("leaderboard")
        # The format sweep added a Back button to the profile —
        # the Play / My stats pair is untouched.
        self.assertEqual(_cmds(out), [("🎮 Play", "game list"),
                                      ("📊 My stats", "game stats"),
                                      ("↩️ Back", "game profile")])

    # row 4 — stats list, no points: Profile only
    def test_stats_list_no_points_offers_profile(self):
        out = self.stub._control_stats("", player=self.alice)
        # The analysis-chart ship gave the stats sheet its own
        # Analysis button (from:stats backs to the sheet).
        self.assertEqual(_cmds(out), [("👤 Profile", "game profile"),
                                      ("📊 Analysis",
                                       "game analysis from:stats")])

    # row 4b — stats list, points to spend: +attr + Profile
    def test_stats_list_with_points_offers_spend(self):
        from nomorals.games.stats import STAT_NAMES, StatStore
        StatStore(self.db).grant_level_points(self.alice.key, 2)
        out = self.stub._control_stats("", player=self.alice)
        self.assertEqual(
            _cmds(out),
            [(f"+{a}", f"stats {a} 1") for a in STAT_NAMES]
            + [("👤 Profile", "game profile"),
               ("📊 Analysis", "game analysis from:stats")])

    # row 4c — stats spend result: remaining points still spendable
    def test_stats_spend_keeps_spend_buttons(self):
        from nomorals.games.stats import StatStore
        StatStore(self.db).grant_level_points(self.alice.key, 2)
        out = self.stub._control_stats("strength", player=self.alice)
        self.assertIn(("+stamina", "stats stamina 1"), _cmds(out))
        self.assertIn(("👤 Profile", "game profile"), _cmds(out))

    # row 5 — level
    def test_level_offers_play_and_stats(self):
        out = self.stub._control_level(player=self.alice)
        self.assertEqual(_cmds(out), [("🎮 Play", "game list"),
                                      ("📊 My stats", "game stats")])

    # row 6 — skills list: Learn per unlearned skill — behind the
    # school tap now. The list itself shows ONLY learnt skills
    # (owner order); the catalogue lives behind Browse the school,
    # and Learn lives in that school view.
    def test_skills_list_offers_learn(self):
        out = self.stub._control_skills("", player=self.alice)
        datas = _datas(out)
        self.assertIn("skill school", datas)
        self.assertNotIn("skill learn slaying_force", datas)
        self.assertNotIn("⏭️ Next", _labels(out))
        school = self.stub._control_skills("school", player=self.alice)
        self.assertIn("skill learn slaying_force", _datas(school))

    # row 6b — skills list with one learned: Upgrade for it
    def test_skills_list_offers_upgrade_for_learned(self):
        from nomorals.games.skills import SkillStore
        SkillStore(self.db).learn(self.alice.key, "slaying_force")
        out = self.stub._control_skills("", player=self.alice)
        # Coins render as the 🪙 emoji, never "9000c" (owner rule,
        # game-UX ship) — the cost is the same 9000.
        self.assertIn(("⬆️ Upgrade Slaying Force (🪙 9000)",
                       "skill upgrade slaying_force"), _cmds(out))

    # row 6c — combos with no live fight: no Cast, no strip
    def test_combos_without_fight_has_no_buttons(self):
        out = self.stub._control_skills(
            "combos", chat_key=self.chat, player=self.alice)
        # The format sweep gave the combos view navigation (Arena
        # + Back to the skills list) — still no Cast buttons with
        # no live fight.
        self.assertEqual(_cmds(out), [("⚔️ Arena", "game arena"),
                                      ("↩️ Back", "skill")])
        self.assertNotIn("Cast", " ".join(_labels(out)))

    # row 6d — combos mid-fight: Cast the combos this game accepts
    def test_combos_mid_fight_offers_cast(self):
        from nomorals.games.skills import COMBO_CATALOG, SkillStore
        first, second = sorted(COMBO_CATALOG)[0]
        store = SkillStore(self.db)
        store.learn(self.alice.key, first)
        store.learn(self.alice.key, second)
        engine = _engine(self.stub)
        engine.start(self.chat, "arena", self.alice, kind="dm")
        out = self.stub._control_skills(
            "combos", chat_key=self.chat, player=self.alice)
        casts = [d for d in _datas(out) if d.startswith("game move ")]
        self.assertTrue(
            casts,
            "no Cast button mid-fight — the live game takes no combo?")
        self.assertTrue(all("combo " in d for d in casts))
        self.assertNotIn("⏭️ Next", _labels(out))

    # row 6e — upgrade result: Cast + My skills (+ Upgrade again)
    def test_upgrade_result_offers_cast_and_my_skills(self):
        from nomorals.games.skills import SkillStore
        SkillStore(self.db).learn(self.alice.key, "slaying_force")
        _give_coins(self.stub, self.alice)
        # tier II needs level 13 — the handler refuses below it.
        _engine(self.stub).store.add_xp(self.alice.key, 100000)
        out = self.stub._control_skills(
            "upgrade slaying_force", player=self.alice)
        self.assertIn(("⚔️ Cast in Arena", "game arena"), _cmds(out))
        self.assertIn(("🥋 My skills", "skill"), _cmds(out))

    # row 7 — titles list: Equip per unlocked title
    def test_titles_list_offers_equip(self):
        from nomorals.games.titles import TitleStore
        # 'novice' is default-unlocked AND default-active, so it
        # correctly earns no Equip button — use another title.
        tid = "gladiator"
        TitleStore(self.db).unlock(self.alice.key, tid)
        out = self.stub._control_titles("", player=self.alice)
        datas = _datas(out)
        self.assertIn(f"title set {tid}", datas)

    # row 7b — title set result: My titles (opens the earned-only
    # mine view, owner correction 2026-12-03 — "My titles" is the
    # player's own titles, not the full catalogue).
    def test_title_set_result_offers_my_titles(self):
        from nomorals.games.titles import TITLE_CATALOG, TitleStore
        tid = TITLE_CATALOG[0].id
        TitleStore(self.db).unlock(self.alice.key, tid)
        out = self.stub._control_titles(f"set {tid}", player=self.alice)
        self.assertEqual(_cmds(out), [("👑 My titles", "title mine")])

    # row 8 — gift preview: Confirm / Cancel
    def test_gift_preview_offers_confirm_cancel(self):
        _give_coins(self.stub, self.alice)
        _engine(self.stub).store.get_for(self.bob)
        out = self.stub._control_gift("@bob 100", player=self.alice)
        self.assertEqual(_cmds(out), [("✅ Confirm", "gift confirm"),
                                      ("❌ Cancel", "gift cancel")])

    # row 8b — gift help with a pending gift: Confirm / Cancel
    def test_gift_help_pending_offers_confirm_cancel(self):
        _give_coins(self.stub, self.alice)
        _engine(self.stub).store.get_for(self.bob)
        self.stub._control_gift("@bob 100", player=self.alice)
        out = self.stub._control_gift("", player=self.alice)
        self.assertEqual(_cmds(out), [("✅ Confirm", "gift confirm"),
                                      ("❌ Cancel", "gift cancel")])

    # row 8c — gift confirm result: History
    def test_gift_confirm_result_offers_history(self):
        _give_coins(self.stub, self.alice)
        _engine(self.stub).store.get_for(self.bob)
        self.stub._control_gift("@bob 100", player=self.alice)
        out = self.stub._control_gift("confirm", player=self.alice)
        self.assertEqual(_cmds(out), [("📜 History", "gift history")])

    # row 9 — daily: Play today's hunt + My stats
    def test_daily_offers_hunt_and_stats(self):
        out = self.stub._control_daily(player=self.alice)
        self.assertEqual(_cmds(out),
                         [("⚔️ Play today's hunt", "game arena"),
                          ("📊 My stats", "game stats")])

    # row 10 — mastery list: Play; single game: Play game + Mastery
    def test_mastery_list_offers_play(self):
        out = self.stub._control_mastery("", player=self.alice)
        self.assertEqual(_cmds(out), [("🎮 Play", "game list")])

    def test_mastery_single_game_offers_play_and_list(self):
        out = self.stub._control_mastery("trivia", player=self.alice)
        # The format sweep's back-button rule: the Mastery button
        # became a Back button to the mastery board — same
        # destination, one tap back instead of a named action.
        self.assertEqual(_cmds(out),
                         [("🎮 Play trivia", "game trivia"),
                          ("↩️ Back", "mastery")])

    # row 11 — gear inventory: Equip per closet piece
    def test_inventory_offers_equip(self):
        from nomorals.games.gear import GearStore
        GearStore(self.db).grant(self.alice.key, "katana_common")
        out = self.stub._control_gear("inventory", "", player=self.alice)
        self.assertIn(("⚔️ Equip Katana [common]", "equip katana_common"),
                      _cmds(out))

    # row 11b — gear inventory empty: Shop
    def test_inventory_empty_offers_shop(self):
        out = self.stub._control_gear("inventory", "", player=self.alice)
        # The format sweep added a Back button (to the shop) —
        # the Shop button is untouched.
        self.assertEqual(_cmds(out), [("🛒 Shop", "game shop"),
                                      ("↩️ Back", "game shop")])

    # row 11c — equip result: Inventory
    def test_equip_result_offers_inventory(self):
        from nomorals.games.gear import GearStore
        GearStore(self.db).grant(self.alice.key, "katana_common")
        out = self.stub._control_gear("equip", "katana_common",
                                      player=self.alice)
        self.assertEqual(_cmds(out), [("🎒 Inventory", "inventory")])

    # row 12 — fair status (no live fair table): My seed
    def test_fair_offers_my_seed(self):
        out = self._game("fair")
        self.assertEqual(_cmds(out), [("🔒 My seed", "game seed")])

    # row 12b — seed set: Play
    def test_seed_set_offers_play(self):
        out = self._game("seed entropyword")
        self.assertEqual(_cmds(out), [("🎮 Play", "game list")])

    # row 13 — events / season: Play
    def test_events_offers_play(self):
        out = self._game("events")
        self.assertEqual(_cmds(out), [("🎮 Play", "game list")])

    def test_season_offers_play(self):
        out = self._game("season")
        self.assertEqual(_cmds(out), [("🎮 Play", "game list")])

    # row 14 — accept: Quit
    def test_accept_offers_quit(self):
        relay = _engine(self.stub).relay
        invite = relay.create_invite(self.chat, self.alice, "pvp",
                                     to_label="")
        out = self.stub._control_game(
            f"accept {invite.code}", "local:bob",
            player=self.bob, kind="dm")
        self.assertEqual(_cmds(out), [("🚪 Quit", "game quit")])

    # row 15 — game start: solo → Quit only; multiplayer → Join + Quit
    def test_solo_start_offers_quit_only(self):
        out = self._game("trivia")
        self.assertEqual(_cmds(out), [("🚪 Quit", "game quit")])

    def test_multiplayer_start_offers_join_and_quit(self):
        # Mafia refuses DMs ("needs a group") — the multiplayer
        # start is exercised as a group turn (the stub's §33 gate
        # is open).
        out = self.stub._control_game(
            "mafia", self.chat, player=self.alice, kind="group")
        self.assertEqual(_cmds(out), [("🎮 Join", "game join"),
                                      ("🚪 Quit", "game quit")])

    # row 16 — table: the live table's options + Pass + Resign
    def test_table_offers_options_pass_resign(self):
        engine = _engine(self.stub)
        engine.start(self.chat, "auction", self.alice, kind="dm")
        out = self._game("table")
        datas = _datas(out)
        self.assertTrue(any(d.startswith("game move ") for d in datas),
                        f"no move buttons in {datas}")
        self.assertIn("game resign", datas)
        self.assertNotIn("game rematch", datas)

    # row 16b — move reply: current options + Pass + Quit
    def test_move_reply_offers_options_and_quit(self):
        engine = _engine(self.stub)
        room, _ = engine.start(self.chat, "ttt", self.alice, kind="dm")
        opts = []
        try:
            opts = list(engine.games["ttt"].describe_options(room) or [])
        except Exception:
            opts = []
        move = opts[0] if opts else "a1"
        out = self._game(f"move {room.revision} {move}")
        datas = _datas(out)
        self.assertIn("game quit", datas)
        self.assertNotIn("game rematch", datas)
        self.assertNotIn("game list", datas)
        self.assertTrue(all(d.startswith("game move ") or d == "game quit"
                            for d in datas))

    # row 17 — queue: not queued → per-game Queue buttons
    def test_queue_status_offers_per_game_queue(self):
        out = self._game("queue")
        self.assertEqual(
            set(_datas(out)),
            {"game queue pvp", "game queue connect4", "game queue ttt"})

    # row 17b — queue: queued → Leave queue
    def test_queue_queued_offers_leave(self):
        self._game("queue pvp")
        out = self._game("queue")
        self.assertEqual(_cmds(out), [("🚪 Leave queue", "game dequeue")])

    # row 18 — ratings: Play game / Play
    def test_ratings_named_offers_play_game(self):
        out = self._game("ratings pvp")
        self.assertEqual(_cmds(out), [("🎮 Play pvp", "game pvp")])

    def test_ratings_unnamed_offers_play(self):
        out = self._game("ratings")
        self.assertEqual(_cmds(out), [("🎮 Play", "game list")])

    # row 19 — quit: the final comes back as plain text, and the
    # funnel derives the full strip from it (title-display lane,
    # 2026-12-03: a quit that settles a live table used to hard-code
    # Play + My stats, so it could never show Rematch / Leaderboard
    # / Profile — the owner's arena quit showed exactly that).
    def test_quit_settled_offers_full_strip(self):
        engine = _engine(self.stub)
        engine.start(self.chat, "trivia", self.alice, kind="dm")
        out = self._game("quit")
        self.assertNotIsInstance(out, ActionableMessage)
        kb = buttons_for_text(out)
        self.assertIsNotNone(kb)
        flat = [pair for row in kb for pair in row]
        self.assertIn(("🔁 Rematch trivia", "game rematch"), flat)
        self.assertIn(("🏆 Leaderboard", "game leaderboard"), flat)
        self.assertIn(("👤 Profile", "game profile"), flat)

    # row 19b — quit with no game live keeps the fallback
    def test_quit_with_no_game_live_offers_play_and_stats(self):
        out = self._game("quit")
        self.assertEqual(_cmds(out), [("🎮 Play", "game list"),
                                      ("📊 My stats", "game stats")])

    # row 19b — rematch (non-slots): the start's own rows
    def test_rematch_offers_start_rows(self):
        engine = _engine(self.stub)
        room, _ = engine.start(self.chat, "ttt", self.alice, kind="dm")
        room.state["done"] = True
        engine._finish(room)
        out = self._game("rematch")
        self.assertEqual(_cmds(out), [("🚪 Quit", "game quit")])


class PropertyExhibitTests(unittest.TestCase):
    """Owner exhibit 1: the no-property rent reply gets its buttons."""

    def test_no_property_rent_offers_property_and_buy(self):
        from types import SimpleNamespace as _NS

        class _Surface:
            def estate_frozen(self, key):
                return False

            def estate_collect_rent(self, key, user_id):
                return {"ok": True, "lines": []}

            def estate_summary(self, key, user_id):
                return {"properties": []}

        stub = _NS(
            _estate_gate=lambda message: ("g1", None),
            _group_surface=lambda: _Surface(),
        )
        message = _NS(sender_id="123", sender="123")
        out = RuntimeGroupMixin._control_rent(stub, message)
        # Label follows the economy-buttons ship (main c6b859bc), which wired
        # this reply first with 🛒; this test pins the two commands, not the emoji.
        self.assertEqual(_cmds(out), [("🏘️ Property", "property"),
                                      ("🛒 Buy property", "buyproperty")])


if __name__ == "__main__":
    unittest.main()
