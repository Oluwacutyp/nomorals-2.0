"""Game-UX lane (owner asks, 2026-12-03): the arena/game surface.

End to end, through the real engine and the real runtime handlers:

- win an arena fight with a 95% dual-cast -> the title "Perfect
  Weave" unlocks, the final carries View + Equip buttons that
  actually equip (the player's title state changes), and the final
  carries Rematch / Leaderboard / Profile.
- the skills view lists learned skills with their cast line
  (mana / cooldown / once-per-battle) and career fight counts,
  plus the player's own combos with what they do.
- the analysis is the full gameplay record: career W/L from the
  profile ledger and arena fight patterns from the finished room
  rows — every number asserted against the records themselves,
  never against the render.
- coin amounts render with the 🪙 emoji everywhere in game
  messages — never the "Nc" format, never the word "coins" as an
  amount (owner order 2026-12-03, twice; "4568c"/"2425c" is the
  replaced state).
"""
from __future__ import annotations

import json
import re
import unittest
from types import SimpleNamespace

from nomorals.agents.partner.runtime_games import RuntimeGamesMixin
from nomorals.games.engine import GameEngine
from nomorals.games.players import Player
from nomorals.games.skills import SkillStore
from nomorals.games.stats import StatStore
from nomorals.games.titles import TitleStore
from nomorals.social.chat.design import bold as styled_bold
from nomorals.social.chat.design import name as styled_name
from nomorals.social.chat.design import number as styled_number
from nomorals.social.chat.design import section as styled_section
from nomorals.social.chat.tgbot_buttons import buttons_for_text
from nomorals.storage.db import Database

KEY = "test:game-ux"
ADA = Player.from_sender("telegram", "456", "Ada")

#: a "Nc" amount — the replaced coin format, ASCII digits or the
#: double-struck digits (U+1D7D8–U+1D7E1) design.number renders
_OLD_COIN = re.compile(r"[0-9\U0001d7d8-\U0001d7e1]"
                       r"[0-9\U0001d7d8-\U0001d7e1,]*c\b")
#: the word "coins" carrying a number — the other replaced form
_WORD_COINS = re.compile(r"[0-9\U0001d7d8-\U0001d7e1,]+ coins")
#: the old emoji the owner did not pick
_OLD_EMOJI = "\U0001f4b0"


class Ctx:
    def __init__(self, db: Database) -> None:
        self.db = db


#: engines _make() started — GameEngine runs a pump thread, so a
#: test that never shuts it down leaks a live thread into every
#: test file that runs after this one in the same process.
_ENGINES: list = []


def _make():
    db = Database(":memory:")
    db.migrate()
    engine = GameEngine(Ctx(db), send=lambda chat, text: None)
    _ENGINES.append(engine)
    stub = SimpleNamespace(context=SimpleNamespace())
    stub._game_engine = lambda: engine
    return engine, db, stub


def _setup_player(engine, stub):
    """Ada at level 11 (3630 XP -> 30 stat points): 5 intelligence
    so the war_cry + dragon_punch weave lands at exactly 95%, 16
    stamina and 9 strength so she can stand in the arena long
    enough to land it. Level 11 is the honest build: the most
    points the game grants before the house jumps a hunter rank
    at 12 — the stats are the level's own, never borrowed from a
    higher level. Both skills learned through the real handler."""
    p = Player.from_sender("telegram", "456", "Ada")
    engine.store.add_coins(p, 5000, "test")
    engine.store.add_xp(p.key, 3630)
    # level-up points are granted at the level-up event, not by the
    # XP award itself — this is the grant path the engine uses
    points, _stats = StatStore(engine.db).grant_level_points(p.key, 11)
    assert points == 30, f"expected 30 level points, got {points}"
    ok, _msg = StatStore(engine.db).spend(p.key, "intelligence", 5)
    assert ok, "intelligence spend failed"
    ok, _msg = StatStore(engine.db).spend(p.key, "stamina", 16)
    assert ok, "stamina spend failed"
    ok, _msg = StatStore(engine.db).spend(p.key, "strength", 9)
    assert ok, "strength spend failed"
    for slug in ("war_cry", "dragon_punch"):
        reply = RuntimeGamesMixin._control_skills(
            stub, f"learn {slug}", player=p)
        assert "learned" in getattr(reply, "text", str(reply)), reply
    assert set(SkillStore(engine.db).learned(p.key)) >= {"war_cry",
                                                        "dragon_punch"}
    return p


def _pick_move(room, turn):
    """A real fight plan, reading the live room state: focus first
    (next hit +50% — it feeds the weave), weave on turn 2, guard
    when the house is winding up, potion below 50, dragon punch
    when the mana is there, fury when it is ready, else attack."""
    s = room.state
    you = s["you"]
    house = s["house"]
    hp = int(you.get("hp", 0))
    mana = int(you.get("mana", 0))
    potions = int(you.get("potions", 0))
    cd = (s.get("skill_cd") or {}).get("dragon_punch", 0)
    if turn == 0:
        return "focus"
    if turn == 1:
        return "combo war_cry + dragon_punch"
    if bool(house.get("focused")):
        return "defend"
    if hp < 50 and potions > 0:
        return "potion"
    if mana >= 8 and cd <= 0:
        return "skill dragon_punch"
    if int(you.get("fury_cd", 1)) <= 0:
        return "fury"
    if not bool(you.get("focused")) and mana < 8:
        return "focus"
    return "attack"


def _play_to_weave_win(engine, player, max_attempts=12):
    """Play real arena fights (easy — the game's own difficulty
    dial) until one is WON with a successful 95% dual-cast — the
    fight that unlocks Perfect Weave. Returns (settle_text,
    attempts): the settle of the fight where the title unlocked,
    whose line the final's buttons are cut from. The title unlocks
    once, so the loop stops on the fight whose settle carries the
    unlock line — a later weave-win correctly prints none. Raises
    if the weave never lands a win.
    """
    for attempt in range(1, max_attempts + 1):
        wins_before = engine.store.get_for(player).wins
        _room, msgs = engine.start(KEY, "arena", player, kind="dm",
                                   difficulty="easy")
        out = list(msgs)
        turn = 0
        guard = 0
        while engine.live(KEY) is not None and guard < 60:
            live = engine.live(KEY)
            out += engine.move(KEY, _pick_move(live, turn),
                               player, kind="dm")
            turn += 1
            guard += 1
        self_live = engine.live(KEY)
        assert self_live is None, "arena did not finish"
        text = "\n".join(out)
        won = engine.store.get_for(player).wins > wins_before
        if won and ("unlocked the title \u201c"
                    + styled_bold("Perfect Weave") + "\u201d") in text:
            return text, attempt
    raise AssertionError(
        f"no weave-win in {max_attempts} attempts")


def _finished_arena_states(db, player_key):
    """The player's finished arena room states, derived from the
    raw rows — the independent record the analysis must match."""
    rows = db.query(
        "SELECT players, state FROM game_rooms "
        "WHERE game = 'arena' AND status = 'finished' "
        "ORDER BY updated_at")
    states = []
    for row in rows or []:
        try:
            players = json.loads(row["players"] or "[]")
        except Exception:  # noqa: BLE001
            continue
        keys = {p.get("key") for p in players
                if isinstance(p, dict)}
        if player_key not in keys:
            continue
        try:
            state = json.loads(row["state"] or "{}")
        except Exception:  # noqa: BLE001
            continue
        if isinstance(state, dict):
            states.append(state)
    return states


def _decisive(states):
    out = []
    for s in states:
        you = s.get("you") or {}
        house = s.get("house") or {}
        you_hp = int(you.get("hp", -1))
        house_hp = int(house.get("hp", -1))
        if house_hp <= 0 and you_hp > 0:
            out.append((s, True))
        elif you_hp <= 0 and house_hp > 0:
            out.append((s, False))
    return out


def _labels(reply):
    kb = getattr(reply, "buttons", None) or []
    return [label for row in kb for label, _ in row]


def _callbacks(reply):
    kb = getattr(reply, "buttons", None) or []
    return [data for row in kb for _, data in row]


def _text(reply):
    return getattr(reply, "text", str(reply))


class GameUxTests(unittest.TestCase):
    def tearDown(self):
        # shut the pump threads _make() started — a leaked thread
        # slows the timing-sensitive tests that run after this file
        # in the same pytest process (the ⏳ progress test trips).
        while _ENGINES:
            _ENGINES.pop().shutdown()
        super().tearDown()

    def test_arena_win_unlocks_perfect_weave_and_equip_equips(self):
        engine, db, stub = _make()
        p = _setup_player(engine, stub)
        settle, _attempts = _play_to_weave_win(engine, p)
        # the unlock line rides the settle message itself — the
        # title in bold — but its effect line does NOT: the effect
        # stays off until the title is equipped (owner correction
        # 2026-12-03: the line read as if the effect were already
        # on). The winner block above it still shows the ACTIVE
        # title's live line — Novice here, so "collection only".
        self.assertIn("unlocked the title \u201c"
                      + styled_bold("Perfect Weave") + "\u201d",
                      settle)
        self.assertNotIn("⚔️ when equipped: +𝟙𝟘% dual-cast", settle)
        self.assertNotIn("⚔️ active: +𝟙𝟘% dual-cast", settle)
        self.assertIn("⚔️ collection only — no battle effect", settle)
        self.assertIn("perfect_weave",
                      TitleStore(db).unlocked(p.key))
        # the final's buttons: View + Equip for the title, and the
        # equip callback is the real title command, not a dead tap
        rows = buttons_for_text(settle)
        self.assertIsNotNone(rows)
        flat = [pair for row in rows for pair in row]
        self.assertIn(("⚪ 👑 View titles", "title"), flat)
        self.assertIn(("⚪ ⚔️ Equip Perfect Weave",
                       "title set perfect_weave"), flat)
        self.assertIn(("⚪ 👤 Profile", "game profile"), flat)
        self.assertIn(("🔵 🏆 Leaderboard", "game leaderboard"), flat)
        self.assertTrue(any(label.startswith("🟢 🔁 Rematch")
                            for label, _ in flat))
        # equip through the handler the button calls — the title
        # state itself must change. The equip reply opens with the
        # centered block (title BOLD on its own line, name under
        # it) and names the title bold — never the old joined
        # "you now fight as Perfect Weave Ada" shape.
        self.assertNotEqual(TitleStore(db).active(p.key),
                            "Perfect Weave")
        reply = RuntimeGamesMixin._control_titles(
            stub, "set perfect_weave", player=p)
        reply_text = _text(reply)
        self.assertIn(styled_bold("Perfect Weave"), reply_text)
        self.assertIn(styled_name("Ada"), reply_text)
        self.assertIn("you now fight as", reply_text)
        self.assertNotIn("Perfect Weave Ada", reply_text)
        # the equip reply carries the LIVE line — the moment you
        # equip is the moment the effect is on.
        self.assertIn("⚔️ active: +𝟙𝟘% dual-cast", reply_text)
        self.assertNotIn("⚔️ when equipped:", reply_text)
        self.assertEqual(TitleStore(db).active(p.key), "Perfect Weave")

    def test_arena_final_carries_profile(self):
        engine, db, stub = _make()
        p = _setup_player(engine, stub)
        settle, _attempts = _play_to_weave_win(engine, p)
        rows = buttons_for_text(settle)
        flat = [pair for row in rows for pair in row]
        self.assertIn(("⚪ 👤 Profile", "game profile"), flat)
        # the profile the button opens carries the way back to the
        # analysis — the records surface lives there
        reply = RuntimeGamesMixin._control_game(
            stub, "profile", KEY, player=p, kind="dm")
        self.assertIn("📊 Analysis", _labels(reply))
        # the callback carries its source ("from:profile") so the
        # analysis's back button knows where to return — the pin
        # follows the command the button actually sends.
        self.assertIn("game analysis from:profile", _callbacks(reply))

    def test_skills_view_shows_learned_usage_and_combos(self):
        engine, db, stub = _make()
        p = _setup_player(engine, stub)
        _settle, _attempts = _play_to_weave_win(engine, p)
        reply = RuntimeGamesMixin._control_skills(stub, "", player=p)
        text = _text(reply)
        # learned, with the cast line: mana, cooldown — names render
        # in script and digits in double-struck (the design system),
        # so the assertions use the same styling the render does
        self.assertIn(styled_name("War Cry"), text)
        self.assertIn(styled_name("Dragon Punch"), text)
        self.assertIn(
            f"cast: {styled_number(6)} mana · "
            f"{styled_number(4)}-turn cd", text)
        self.assertIn(
            f"cast: {styled_number(8)} mana · "
            f"{styled_number(3)}-turn cd", text)
        # the player's own combos: both halves learned, what the
        # combo does, and how often it has landed in real fights.
        # (The combos label is a monospace section header per the
        # design system since the format sweep, not plain text.)
        self.assertIn(styled_section("YOUR COMBOS"), text)
        self.assertIn(styled_name("Dragon's Roar"), text)
        self.assertIn("war_cry → dragon_punch", text)
        states = _finished_arena_states(db, p.key)
        landed = sum(int((s.get("combos_used") or {}).get(
            "Dragon's Roar", 0)) for s in states)
        self.assertGreaterEqual(landed, 1)
        self.assertIn(f"hit {styled_number(landed)}×", text)
        # the combos catalog names the same pair and its cost
        combos = RuntimeGamesMixin._control_skills(
            stub, "combos", player=p)
        self.assertIn(styled_name("Dragon's Roar"), _text(combos))
        self.assertIn("war_cry → dragon_punch", _text(combos))

    def test_analysis_matches_the_records_exactly(self):
        engine, db, stub = _make()
        p = _setup_player(engine, stub)
        _settle, _attempts = _play_to_weave_win(engine, p)
        reply = RuntimeGamesMixin._control_game(
            stub, "analysis", KEY, player=p, kind="dm")
        text = _text(reply)
        # career: the profile ledger's own numbers — digits render
        # double-struck, so the expected values are styled the same
        prof = engine.store.get_for(p)
        self.assertIn(
            f"{styled_number(prof.wins)}W {styled_number(prof.losses)}L "
            f"{styled_number(prof.draws)}D", text)
        # arena pattern: derived from the finished room rows, not
        # from the render — W/L, average damage, dual-casts, dodges
        states = _finished_arena_states(db, p.key)
        dec = _decisive(states)
        self.assertGreater(len(dec), 0)
        fw = sum(1 for _s, w in dec if w)
        fl = len(dec) - fw
        self.assertIn(f"{styled_number(fw)}W {styled_number(fl)}L", text)
        n = len(dec)
        avg_dealt = sum(int(s.get("dmg_dealt", 0)) for s, _ in dec) // n
        avg_taken = sum(int(s.get("dmg_taken", 0)) for s, _ in dec) // n
        self.assertIn(f"avg {styled_number(avg_dealt)} / fight", text)
        self.assertIn(f"avg {styled_number(avg_taken)} / fight", text)
        duals = sum(int(s.get("dual_casts", 0)) for s, _ in dec)
        self.assertGreaterEqual(duals, 1)
        dodges = sum(int(s.get("dodges_you", 0)) for s, _ in dec)
        dodge_lines = [ln for ln in text.splitlines()
                       if "dodged" in ln]
        self.assertTrue(
            any(styled_number(dodges) in ln for ln in dodge_lines),
            text)
        # the most-used section names the combo that actually landed
        self.assertIn(styled_name("Dragon's Roar"), text)
        # and the surface is reached from the profile, not pasted
        # onto a match ending: the settle carries no analysis
        self.assertNotIn("GAME ANALYSIS", _settle)

    def test_coin_amounts_render_emoji_everywhere(self):
        engine, db, stub = _make()
        p = _setup_player(engine, stub)
        settle, _attempts = _play_to_weave_win(engine, p)
        # renders that carry a coin amount: the amount wears 🪙
        coin_renders = {
            "settle": settle,
            "profile": _text(RuntimeGamesMixin._control_game(
                stub, "profile", KEY, player=p, kind="dm")),
            "skills": _text(RuntimeGamesMixin._control_skills(
                stub, "", player=p)),
            "balance": _text(RuntimeGamesMixin._control_game(
                stub, "balance", KEY, player=p, kind="dm")),
            "shop": _text(RuntimeGamesMixin._control_game(
                stub, "shop", KEY, player=p, kind="dm")),
        }
        # the analysis carries no coin amount — it must only be
        # free of the replaced forms, like every other render
        all_renders = dict(coin_renders)
        all_renders["analysis"] = _text(
            RuntimeGamesMixin._control_game(
                stub, "analysis", KEY, player=p, kind="dm"))
        for name, text in coin_renders.items():
            with self.subTest(render=name):
                self.assertIn("🪙", text, text)
        for name, text in all_renders.items():
            with self.subTest(render=name):
                self.assertIsNone(_OLD_COIN.search(text), text)
                self.assertIsNone(_WORD_COINS.search(text), text)
                self.assertNotIn(_OLD_EMOJI, text)
class TitleEffectEquipOnlyTests(unittest.TestCase):
    """Title effects show only where the title is equipped (owner
    correction 2026-12-03: an effect line under a title you have
    not equipped reads as if the effect were already on).

    - the titles list carries the effect line ONLY on the active
      header, live; unlocked and locked rows carry none.
    - /title view <name> previews an unequipped title (preview
      wording + a plain "not equipped yet" line + an Equip button)
      and equipping from it works; a locked title previews with
      no Equip button.
    - the battle proof: a title unlocked-but-unequipped grants no
      bonus in a real fight; equipped, its real effect applies.
    """

    def tearDown(self):
        while _ENGINES:
            _ENGINES.pop().shutdown()
        super().tearDown()

    def test_list_shows_effect_only_on_active_title(self):
        engine, db, stub = _make()
        p = _setup_player(engine, stub)
        TitleStore(db).unlock(p.key, "perfect_weave")
        self.assertEqual(TitleStore(db).active(p.key), "Novice")
        text = _text(RuntimeGamesMixin._control_titles(
            stub, "", player=p))
        # Perfect Weave is listed, but no effect line under it —
        # and none under any row: the only ⚔️ line in the whole
        # list is the Novice header's honest no-effect line.
        self.assertIn(styled_bold("Perfect Weave"), text)
        self.assertNotIn("⚔️ when equipped", text)
        self.assertNotIn("⚔️ active:", text)
        self.assertEqual(text.count("⚔️"), 1)
        self.assertIn("⚔️ collection only — no battle effect", text)

    def test_list_header_and_equip_show_live_line(self):
        engine, db, stub = _make()
        p = _setup_player(engine, stub)
        TitleStore(db).unlock(p.key, "perfect_weave")
        RuntimeGamesMixin._control_titles(
            stub, "set perfect_weave", player=p)
        text = _text(RuntimeGamesMixin._control_titles(
            stub, "", player=p))
        self.assertIn("⚔️ active: +𝟙𝟘% dual-cast", text)
        self.assertNotIn("⚔️ when equipped", text)
        self.assertNotIn("⚔️ collection only", text)

    def test_view_previews_unequipped_title_and_equips_from_it(self):
        engine, db, stub = _make()
        p = _setup_player(engine, stub)
        TitleStore(db).unlock(p.key, "perfect_weave")
        reply = RuntimeGamesMixin._control_titles(
            stub, "view perfect_weave", player=p)
        text = _text(reply)
        # preview wording, never the live line — it is not on yet.
        self.assertIn("⚔️ when equipped: +𝟙𝟘% dual-cast", text)
        self.assertNotIn("⚔️ active:", text)
        self.assertIn("not equipped yet", text)
        self.assertIn(styled_bold("Perfect Weave"), text)
        self.assertIn(styled_name("Ada"), text)
        # the Equip button is the real title command, and it works.
        self.assertIn(("⚔️ Equip Perfect Weave",
                       "title set perfect_weave"),
                      [(label, data) for row in (reply.buttons or [])
                       for label, data in row])
        equipped = RuntimeGamesMixin._control_titles(
            stub, "set perfect_weave", player=p)
        self.assertIn("⚔️ active: +𝟙𝟘% dual-cast", _text(equipped))
        self.assertEqual(TitleStore(db).active(p.key), "Perfect Weave")

    def test_view_locked_title_previews_without_equip(self):
        engine, db, stub = _make()
        p = _setup_player(engine, stub)
        # Immortal is locked — viewing is allowed, equipping is not.
        reply = RuntimeGamesMixin._control_titles(
            stub, "view immortal", player=p)
        text = _text(reply)
        self.assertIn("⚔️ when equipped: +𝟙𝟚 atk, +𝟚𝟘 max HP", text)
        self.assertIn("not equipped yet", text)
        datas = [data for row in (reply.buttons or [])
                 for _label, data in row]
        self.assertNotIn("title set immortal", datas)
        # "My titles" opens the earned-only mine view, not the
        # catalogue (owner correction 2026-12-03).
        self.assertIn("title mine", datas)

    def test_unlocked_title_grants_no_bonus_until_equipped(self):
        engine, db, stub = _make()
        # Two identical fresh players — the same level, the same
        # stats — so the only difference between their fights is
        # the title. (One player fighting twice would not do: the
        # quit between fights pays XP and can level them.)
        novice = Player.from_sender("telegram", "456", "Ada")
        immortal = Player.from_sender("telegram", "457", "Bea")
        TitleStore(db).unlock(immortal.key, "immortal")
        self.assertEqual(TitleStore(db).active(novice.key), "Novice")
        self.assertEqual(TitleStore(db).active(immortal.key), "Novice")
        # Immortal unlocked but Novice active: the real fight state
        # carries no title bonus at all.
        room, _msgs = engine.start(KEY, "arena", novice, kind="dm",
                                   difficulty="easy")
        base = dict(room.state["you"])
        self.assertFalse(room.state.get("title_effects"))
        engine.quit(KEY)
        # Equipped: the same build, the same fight — +12 atk and
        # +20 max HP in the real fight state, nothing else moved.
        self.assertTrue(TitleStore(db).set_active(immortal.key,
                                                  "immortal"))
        room, msgs = engine.start(KEY, "arena", immortal, kind="dm",
                                  difficulty="easy")
        you = room.state["you"]
        self.assertEqual(room.state.get("title_effects"),
                         {"atk": 12, "max_hp": 20})
        self.assertEqual(int(you["atk"]) - int(base["atk"]), 12)
        self.assertEqual(int(you["max_hp"]) - int(base["max_hp"]), 20)
        self.assertEqual(int(you["def"]) - int(base["def"]), 0)
        # the arena intro names the equipped effect live.
        self.assertIn("⚔️ active: +𝟙𝟚 atk, +𝟚𝟘 max HP",
                      "\n".join(msgs))
        engine.quit(KEY)


class TitleMineViewTests(unittest.TestCase):
    """MY TITLES — the earned-only view (owner correction
    2026-12-03: "my titles is meant to be different from title").

    /title itself stays exactly as it was — the full catalogue,
    locked + unlocked, with /title view still working. The mine
    view lists ONLY unlocked titles, each with its real effect
    line inline (active live, the rest "when equipped", buffs
    and debuffs both), and is reached from the "👑 My titles"
    button and by typing /title mine.
    """

    def tearDown(self):
        while _ENGINES:
            _ENGINES.pop().shutdown()
        super().tearDown()

    def _mine_player(self, unlock=(), active=None):
        engine, db, stub = _make()
        p = _setup_player(engine, stub)
        for tid in unlock:
            TitleStore(db).unlock(p.key, tid)
        if active is not None:
            self.assertTrue(TitleStore(db).set_active(p.key, active))
        return engine, db, stub, p

    def test_mine_lists_only_unlocked_titles(self):
        engine, db, stub, p = self._mine_player(
            unlock=("perfect_weave", "untouched"))
        text = _text(RuntimeGamesMixin._control_titles(
            stub, "mine", player=p))
        self.assertIn(styled_bold("Perfect Weave"), text)
        self.assertIn(styled_bold("Untouched"), text)
        self.assertIn(styled_bold("Novice"), text)
        self.assertNotIn(styled_bold("Gladiator"), text)
        self.assertNotIn(styled_bold("Immortal"), text)
        self.assertNotIn(styled_section("STILL TO EARN"), text)
        self.assertNotIn("🔒", text)

    def test_mine_rows_carry_effects_active_reads_live(self):
        engine, db, stub, p = self._mine_player(
            unlock=("perfect_weave", "untouched"),
            active="perfect_weave")
        text = _text(RuntimeGamesMixin._control_titles(
            stub, "mine", player=p))
        # the equipped title reads live, header + row; the rest
        # read "when equipped", debuff included; Novice is honest.
        self.assertIn("⚔️ active: +𝟙𝟘% dual-cast", text)
        self.assertEqual(text.count("⚔️ active:"), 2)
        self.assertIn("⚔️ when equipped: -𝟛 atk, +𝟠 def", text)
        self.assertIn("⚔️ collection only — no battle effect", text)

    def test_my_titles_button_opens_mine(self):
        from nomorals.social.chat.design import header as _header
        engine, db, stub, p = self._mine_player(
            unlock=("perfect_weave",), active="perfect_weave")
        equipped = RuntimeGamesMixin._control_titles(
            stub, "set perfect_weave", player=p)
        self.assertIn(("👑 My titles", "title mine"),
                      [(label, data) for row in (equipped.buttons or [])
                       for label, data in row])
        reply = RuntimeGamesMixin._control_titles(
            stub, "mine", player=p)
        self.assertIn(_header("MY TITLES"), _text(reply))
        self.assertIn(("👑 All titles", "title"),
                      [(label, data) for row in (reply.buttons or [])
                       for label, data in row])

    def test_title_list_and_view_unchanged(self):
        engine, db, stub, p = self._mine_player(
            unlock=("perfect_weave",))
        text = _text(RuntimeGamesMixin._control_titles(
            stub, "", player=p))
        # the catalogue still hides effects under earned rows and
        # still points at the preview command.
        self.assertNotIn("⚔️ when equipped", text)
        self.assertIn("preview one: /title view <name>", text)
        self.assertEqual(text.count("⚔️"), 1)
        view = _text(RuntimeGamesMixin._control_titles(
            stub, "view perfect_weave", player=p))
        self.assertIn("⚔️ when equipped: +𝟙𝟘% dual-cast", view)
        self.assertIn("not equipped yet", view)


if __name__ == "__main__":
    unittest.main()
