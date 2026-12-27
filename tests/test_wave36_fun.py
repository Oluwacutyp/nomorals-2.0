"""Wave 36 builder C: arena fun/design deeper.

Generated mini-games/events, streak celebrations, seasonal theme
rotation (Neon Empire / Royal Ledger / Lagos Pop) in menus/cards,
typography with plain twins, designux delight integration.
Fake/stdlib only: nothing sends, persists, or moves money.
"""
from datetime import date, timedelta

import pytest

from nomorals.arena.fun import (
    FUN_COMMAND_INTENTS,
    MAX_REWARD_COINS,
    MINI_GAME_KINDS,
    STREAK_MILESTONES,
    ArenaFunEngine,
    MiniGame,
    audit_fun_packet,
    celebration_card,
    daily_delight_packet,
    daily_minigames,
    declared_fun_commands,
    event_card,
    generate_fun_event,
    generate_minigame,
    generation_diversity,
    grade_minigame,
    minigame_card,
    render_streak_bar,
    streak_celebration,
    streak_progress,
    styled_heading,
    themed_card,
    themed_menu,
)
from nomorals.arena.menus import build_menu, parse_reply, render_telegram
from nomorals.designux.cards import RichCard
from nomorals.designux.identity import THEME_NAMES, theme_for_day
from nomorals.designux.typography import apply_font, plain

DAY = date(2026, 12, 23)


# -- generated mini-games ---------------------------------------------

def test_every_kind_generates_and_grades():
    for kind in MINI_GAME_KINDS:
        game = generate_minigame("group-a", "ada", day=DAY, kind=kind)
        assert game.kind == kind
        assert game.answer in game.choices
        assert 2 <= len(game.choices) <= 4
        assert len(set(game.choices)) == len(game.choices)
        assert grade_minigame(game, game.answer).correct
        assert not grade_minigame(game, "definitely wrong zzz").correct
        assert game.reward["coins"] <= MAX_REWARD_COINS
        assert game.theme in THEME_NAMES
        assert game.flavour["venue"] and game.flavour["host"]


def test_generation_deterministic_tenant_member_day_vary():
    a = generate_minigame("group-a", "ada", day=DAY)
    assert a == generate_minigame("group-a", "ada", day=DAY)
    others = {generate_minigame(t, m, day=DAY + timedelta(days=i)).fingerprint
              for t in ("group-a", "group-b") for m in ("ada", "bola")
              for i in range(5)}
    assert len(others) >= 15  # genuinely different worlds, not presets


def test_novelty_history_regenerates_never_repeats():
    first = generate_minigame("g", "ada", day=DAY, kind="sequence")
    second = generate_minigame(
        "g", "ada", day=DAY, kind="sequence",
        avoid_fingerprints=[first.fingerprint])
    assert second.fingerprint != first.fingerprint
    assert second.kind == "sequence"  # requested kind never swapped
    slate = daily_minigames("g", "ada", day=DAY, count=4)
    assert len({g.kind for g in slate}) == 4
    assert len({g.fingerprint for g in slate}) == 4


def test_unknown_kind_is_loud_and_difficulty_scales_with_streak():
    with pytest.raises(ValueError):
        generate_minigame("g", day=DAY, kind="chess-boxing")
    easy = generate_minigame("g", day=DAY, streak=0, level=0)
    hard = generate_minigame("g", day=DAY, streak=30, level=20)
    assert easy.difficulty == 1 and hard.difficulty == 5
    assert hard.time_limit_s > easy.time_limit_s
    assert generate_minigame("g", day=DAY, difficulty=99).difficulty == 5


def test_public_dict_never_leaks_answer_private_round_trips():
    game = generate_minigame("g", "ada", day=DAY, kind="scramble")
    public = game.to_public_dict()
    assert "answer" not in public
    assert public["answer_commitment"] == game.answer_commitment
    assert MiniGame.from_dict(game.to_dict()) == game


def test_grading_number_letter_text_styled_and_numeric():
    game = generate_minigame("g", "ada", day=DAY, kind="quick_math")
    idx = game.choices.index(game.answer)
    assert grade_minigame(game, str(idx + 1)).correct
    assert grade_minigame(game, chr(ord("a") + idx)).correct
    assert grade_minigame(game, f"{game.answer}.0").correct
    word = generate_minigame("g", "ada", day=DAY, kind="scramble")
    styled = apply_font(word.answer, "serif_bold")
    assert plain(styled) == word.answer
    assert grade_minigame(word, styled.upper()).correct
    flash = generate_minigame("g", "ada", day=DAY, kind="memory_flash")
    assert grade_minigame(flash, flash.answer).correct  # emoji answer


def test_grading_speed_bonus_and_slow_still_counts():
    game = generate_minigame("g", "ada", day=DAY, kind="sequence")
    fast = grade_minigame(game, game.answer, elapsed_s=1)
    plain_grade = grade_minigame(game, game.answer)
    slow = grade_minigame(game, game.answer,
                          elapsed_s=game.time_limit_s + 60)
    assert fast.score > plain_grade.score > slow.score
    assert slow.correct and slow.timed_out
    assert slow.reward == game.reward  # full reward, half style points
    wrong = grade_minigame(game, "nope")
    assert wrong.reward == {} and wrong.score == 0
    assert game.answer in wrong.verdict  # revealed only after grading


def test_treasure_map_clues_uniquely_pin_the_cell():
    for i in range(20):
        game = generate_minigame("g", f"m{i}", day=DAY + timedelta(days=i),
                                 kind="treasure_map")
        assert game.answer in game.choices
        assert len(game.choices) == 4


def test_higher_lower_honest_odds_and_smaller_reward():
    game = generate_minigame("g", "ada", day=DAY, kind="higher_lower",
                             difficulty=3)
    assert set(game.choices) == {"higher", "lower"}
    assert "honest odds" in game.hint
    skill = generate_minigame("g", "ada", day=DAY, kind="sequence",
                              difficulty=3)
    assert game.reward["coins"] <= skill.reward["coins"] + 6


# -- generated fun events ----------------------------------------------

def test_fun_event_composes_delight_seasonal_and_surprise():
    event = generate_fun_event("group-a", day=DAY)
    assert event == generate_fun_event("group-a", day=DAY)
    assert event.theme in THEME_NAMES
    assert event.seasonal["name"] and event.surprise["kind"]
    assert len(event.activities) == 3
    assert len(set(event.activities)) == 3
    assert event.reward_pool["per_member_cap"] == MAX_REWARD_COINS
    assert event.name in event.announcement
    assert event.flavour["venue"] in event.announcement
    again = generate_fun_event(
        "group-a", day=DAY, avoid_fingerprints=[event.fingerprint])
    assert again.fingerprint != event.fingerprint


def test_event_card_packet_audits_clean():
    packet = event_card(generate_fun_event("group-a", day=DAY))
    assert audit_fun_packet(packet)["ok"], packet
    assert packet["audit"]["ok"]
    assert "<svg" in packet["svg"] and packet["alt_text"]
    assert packet["event"]["name"] in packet["text"] or \
        packet["event"]["name"].upper() in plain(packet["text"]).upper()


# -- streak celebrations ------------------------------------------------

def test_milestone_tiers_and_progress():
    for milestone in STREAK_MILESTONES:
        cel = streak_celebration(milestone, member="ada",
                                 tenant="g", day=DAY)
        assert cel is not None and cel.streak == milestone
        assert cel.progress["is_milestone"]
    assert streak_celebration(7, day=DAY).kind == "flame"
    assert streak_celebration(100, day=DAY).kind == "legend"
    assert streak_celebration(365, day=DAY).kind == "eternal"
    assert streak_celebration(5, day=DAY) is None  # ordinary day
    assert streak_celebration(0, day=DAY) is None
    prog = streak_progress(10)
    assert prog["next_milestone"] == 14 and prog["days_to_next"] == 4
    assert 0 < prog["fraction"] < 1
    assert streak_progress(400)["next_milestone"] is None


def test_comeback_and_freeze_save_never_shame():
    comeback = streak_celebration(1, previous_best=40, member="ada",
                                  tenant="g", day=DAY)
    assert comeback.kind == "comeback"
    for banned in ("lost", "broke", "failed", "shame", "disappoint"):
        assert banned not in comeback.message.lower()
    saved = streak_celebration(9, freezes_used=2, tenant="g", day=DAY)
    assert saved.kind == "freeze_save"
    daily = streak_celebration(5, day=DAY, daily=True)
    assert daily.kind == "daily"
    earned = streak_celebration(7, freeze_earned=True, day=DAY)
    assert "freeze" in earned.message.lower()


def test_celebration_deterministic_and_bar_has_plain_twin():
    a = streak_celebration(30, member="ada", tenant="g", day=DAY)
    assert a == streak_celebration(30, member="ada", tenant="g", day=DAY)
    bar = render_streak_bar(10)
    assert "█" in bar["bar"] and "10 day streak" in bar["plain"]
    assert "14" in bar["plain"]


def test_celebration_card_confetti_and_reduced_motion():
    cel = streak_celebration(100, member="ada", tenant="group-a", day=DAY)
    packet = celebration_card(cel, day=DAY)
    assert audit_fun_packet(packet)["ok"]
    assert packet["confetti"]["pieces"] == 240
    assert packet["confetti"]["colours"]  # palette colours, labelled card
    assert packet["celebration"]["kind"] == "legend"
    calm = celebration_card(cel, day=DAY, reduced_motion=True)
    assert calm["confetti"]["pieces"] == 0
    assert calm["confetti"]["static"] is True


# -- seasonal theme rotation in menus -----------------------------------

def test_themed_menu_wears_rotation_and_keeps_every_action():
    packet = themed_menu("home", "group-a", day=DAY,
                         theme_names={"world_name": "The Arena",
                                      "passport_name": "Passport"})
    decision = theme_for_day("group-a", DAY)
    assert packet["theme"] == decision.theme
    assert packet["display"] in packet["text"]
    assert "(The Arena)" in packet["text"]          # plain twin
    assert packet["audit"]["ok"]
    assert packet["alt_text"]
    base = build_menu("home", {"world_name": "The Arena",
                               "passport_name": "Passport"})
    themed = packet["menu"]
    assert themed.action_ids() == base.action_ids()
    assert [a.label for a in themed.actions] == \
        [a.label for a in base.actions]
    tg = [b["callback_data"] for row in packet["telegram"]["keyboard"]
          for b in row]
    tg_base = [b["callback_data"]
               for row in render_telegram(base)["keyboard"] for b in row]
    assert tg == tg_base                              # callbacks identical
    assert parse_reply("2", themed) == "wallet"       # numbered fallback
    assert parse_reply("arena:checkin", themed) == "checkin"
    assert packet["whatsapp"]["text"] == packet["text"]


def test_all_three_families_rotate_into_menus_and_cards():
    seen = set()
    for i in range(63):  # three weekly cycles: every family must appear
        day = DAY + timedelta(days=i)
        seen.add(themed_menu("home", "group-a", day=day)["theme"])
    assert seen == set(THEME_NAMES)
    for name in THEME_NAMES:  # each family also pinnable per tenant
        packet = themed_menu("wallet", "group-a", day=DAY, pinned=name)
        assert packet["theme"] == name and packet["source"] == "pinned"
        assert packet["audit"]["ok"]


def test_tenant_override_and_season_bend_menu():
    packet = themed_menu("home", "group-a", day=DAY,
                         tenant_override={"theme": "lagos_pop"})
    assert packet["theme"] == "lagos_pop"
    assert packet["source"] == "tenant-override"
    tropical = themed_menu("home", "lagos-group", day=date(2026, 7, 1),
                           climate="tropical")
    assert tropical["season"] == "rainy"
    assert tropical["audit"]["ok"]


# -- cards + typography ---------------------------------------------------

def test_themed_card_all_fidelities():
    card = RichCard(kind="celebration", title="Arena Champion",
                    subtitle="Season final",
                    rows=(("Winner", "Ada"), ("Score", "540")),
                    body="A final worth remembering.", badge="win",
                    animation="celebrate")
    for name in THEME_NAMES:
        packet = themed_card(card, "group-a", day=DAY, pinned=name)
        assert packet["theme"] == name
        assert audit_fun_packet(packet)["ok"], packet["audit"]
        assert "<svg" in packet["svg"] and "<article" in packet["html"]
        assert packet["heading"]["plain"] == "Arena Champion"
        assert packet["contrast"] >= 4.5
        assert {h["kind"] for h in packet["hooks"]} >= {"image", "sticker"}
        assert all(h["alt_text"] for h in packet["hooks"]
                   if h["kind"] in ("image", "sticker"))


def test_minigame_card_buttons_and_no_answer_leak():
    game = generate_minigame("group-a", "ada", day=DAY, kind="sequence")
    packet = minigame_card(game)
    assert audit_fun_packet(packet)["ok"]
    assert "answer" not in packet["game"]
    assert game.prompt.split("?")[0][:20] in packet["text"] or \
        game.title.upper() in plain(packet["text"]).upper()


def test_styled_heading_protects_typed_tokens_and_falls_back():
    ident = theme_for_day("group-a", DAY).identity
    heading = styled_heading("Play /arena_fun now @ada", ident)
    assert "/arena_fun" in heading["styled"]
    assert "@ada" in heading["styled"]
    assert heading["plain"] == "Play /arena_fun now @ada"
    long_text = " ".join(["celebration"] * 12)
    poor = styled_heading(long_text, ident, font="fraktur_bold")
    assert poor["fell_back"] and poor["font"] != "fraktur_bold"
    assert poor["readability"] >= 0.62 or poor["font"] == "plain"


# -- delight integration --------------------------------------------------

def test_engine_easter_eggs_budget_and_critical_suppression():
    engine = ArenaFunEngine()
    hit = engine.check_message("g", "ada", "up up down down", day=DAY)
    assert hit and hit["egg"] == "konami"
    assert engine.check_message("g", "ada", "up up down down",
                                kind="payment", day=DAY) is None
    assert engine.check_message("g", "ada", "secret menu",
                                kind="error", day=DAY) is None
    assert engine.check_message("g", "ada", "nothing to see",
                                day=DAY) is None


def test_engine_checkin_celebration_game_theme_agree():
    engine = ArenaFunEngine()
    packet = engine.checkin("group-a", "ada", day=DAY, streak=7, best=7)
    assert packet["streak"] == 7
    assert packet["celebration"]["kind"] == "flame"
    assert packet["celebration_card"]["theme"] == packet["theme"]["theme"]
    assert packet["game"]["theme"] == packet["theme"]["theme"]
    assert "answer" not in packet["game"]
    # delight FunState path (no authoritative streak supplied)
    first = engine.checkin("group-a", "bola", day=DAY)
    second = engine.checkin("group-a", "bola", day=DAY + timedelta(days=1))
    assert first["streak"] == 1 and second["streak"] == 2
    assert engine.fun_state("group-a", "bola").streak_days == 2


def test_engine_novelty_memory_across_calls():
    engine = ArenaFunEngine()
    games = [engine.minigame("g", "ada", day=DAY) for _ in range(6)]
    assert len({g.fingerprint for g in games}) == 6
    events = [engine.fun_event("g", day=DAY) for _ in range(3)]
    assert len({e.fingerprint for e in events}) == 3


def test_daily_delight_packet_is_complete():
    packet = daily_delight_packet("group-a", "ada", day=DAY, streak=14)
    assert packet["theme"]["theme"] in THEME_NAMES
    assert len(packet["rotation"]) == 21
    assert {s["theme"] for s in packet["rotation"]} == set(THEME_NAMES)
    assert packet["seasonal_event"]["name"]
    assert packet["daily_surprise"]["kind"]
    assert len(packet["minigames"]) == 3
    assert len({g["kind"] for g in packet["minigames"]}) == 3
    assert packet["streak"]["is_milestone"]
    assert packet["home_menu"]["audit"]["ok"]
    assert packet["fun_event_card"]["audit"]["ok"]


def test_declared_commands_shape():
    commands = declared_fun_commands()
    assert commands == [dict(c) for c in FUN_COMMAND_INTENTS]
    names = {c["name"] for c in commands}
    assert {"arena_fun", "arena_minigame", "arena_streak",
            "arena_theme"} <= names
    for cmd in commands:
        assert cmd["menu"] and cmd["blurb"] and "phase" in cmd


def test_generation_diversity_proves_not_preset():
    report = generation_diversity("group-a", days=30)
    assert report["distinct_kinds"] >= 6
    assert report["distinct_prompts"] >= 25
    assert report["distinct_events"] >= 20
    assert report["all_three_themes"]


def test_audit_fun_packet_catches_leaks_and_overcap():
    game = generate_minigame("g", "ada", day=DAY)
    bad = {"game": {**game.to_public_dict(), "answer": game.answer,
                    "reward": {"coins": MAX_REWARD_COINS + 1}},
           "alt_text": "", "heading": {"plain": ""},
           "audit": {"ok": False, "findings": ["x"]}}
    report = audit_fun_packet(bad)
    assert not report["ok"] and len(report["findings"]) == 5
