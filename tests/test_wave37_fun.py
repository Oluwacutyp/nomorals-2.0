"""Wave 37 arena fun/design deeper: season arc, co-op quest,
duels, generated font pairings, attractiveness audit, and the
53-intent dispatch surface.  Fake arena, no sends, no money."""
from datetime import date

import pytest

from nomorals.arena.commands import (
    ALL_INTENTS,
    HANDLERS,
    catalog_entries,
    dispatch,
    parse_command_text,
    resolve_command,
)
from nomorals.arena.fun import MAX_REWARD_COINS
from nomorals.arena.fun_deeper import (
    SEASON_MAX_POOL_COINS,
    attractiveness_audit,
    comeback_path,
    font_specimen,
    generate_coop_quest,
    generate_duel,
    generate_season,
    season_standings,
    type_pairing,
)

DAY = date(2026, 12, 23)


class FakeArena:
    def wallet(self, tenant, member, now=None):
        return {"streak": 7, "wallet": 100, "clean": 100,
                "dirty": 0, "bank": 0}


def test_season_arc_shape_caps_and_determinism():
    season = generate_season("group-a", start=DAY, days=7)
    again = generate_season("group-a", start=DAY, days=7)
    other = generate_season("group-b", start=DAY, days=7)
    assert season.fingerprint == again.fingerprint
    assert season.fingerprint != other.fingerprint
    shapes = [d.shape for d in season.days]
    assert shapes[0] == "opener" and shapes[-1] == "finale"
    assert "boss" in shapes and "rest" in shapes
    assert season.prize_pool_coins <= SEASON_MAX_POOL_COINS
    for day in season.days:
        assert day.reward_cap_coins <= MAX_REWARD_COINS
        assert day.game_kinds
        assert day.to_dict()["buttons"]
    packet = season.to_dict()
    assert packet["plain"] and packet["alt_text"]
    assert len(packet["themes_seen"]) >= 1


def test_season_standings_and_comeback():
    season = generate_season("group-a", start=DAY, days=7)
    standings = season_standings([
        {"member": "ada", "score": 100, "correct": True},
        {"member": "ada", "score": 50, "correct": True},
        {"member": "bob", "score": 200, "correct": True},
        {"member": "", "score": 999}])
    # showing up counts: ada 152 over 2 days beats bob's 201? no:
    # bob still leads on points, ada second with days_played=2
    assert standings[0]["member"] == "bob"
    assert standings[1]["days_played"] == 2
    path = comeback_path(season, member="ada", days_missed=3,
                         current_day_index=4)
    assert path["remaining_days"] == 3
    assert "boss" in path["shapes_remaining"]
    assert path["shame_copy"] is False
    assert "kept your seat" in path["copy"]


def test_coop_quest_private_clues_anti_carry():
    quest = generate_coop_quest("group-a", ["ada", "bob", "cy"],
                                day=DAY)
    public = quest.public_dict()
    assert public["progress"]["total"] == 3
    # structural no-leak: roles carry commitments, never clues
    for role in public["roles"]:
        assert set(role) == {"member", "role", "solved",
                             "clue_commitment", "clue_kind"}
    clue = quest.clue_for("ada")
    assert clue["ok"] and clue["buttons"]
    assert "answer" not in clue["game"]
    assert quest.clue_for("stranger")["ok"] is False
    # wrong answer: hint, no punishment, no progress
    wrong = quest.answer("ada", "definitely wrong zzz")
    assert wrong["correct"] is False and wrong["hint"]
    assert quest.progress["solved"] == 0
    # one member cannot carry the group
    quest.answer("ada", quest.clues["ada"].answer)
    assert quest.complete is False
    quest.answer("bob", quest.clues["bob"].answer)
    final = quest.answer("cy", quest.clues["cy"].answer)
    assert quest.complete is True
    assert final["reward_spec"]["coins_per_member"] <= \
        MAX_REWARD_COINS
    with pytest.raises(ValueError):
        generate_coop_quest("g", ["solo"], day=DAY)


def test_duel_bracket_bye_named_deterministic():
    duel = generate_duel("group-a", ["ada", "bob", "cy"], day=DAY)
    again = generate_duel("group-a", ["ada", "bob", "cy"], day=DAY)
    assert duel["fingerprint"] == again["fingerprint"]
    assert duel["bye"] in {"ada", "bob", "cy"}
    assert len(duel["pairs"]) == 1
    assert duel["pairs"][0]["buttons"]
    even = generate_duel("group-a", ["ada", "bob"], day=DAY)
    assert even["bye"] is None and len(even["pairs"]) == 1


def test_type_pairing_readable_plain_twin_protected():
    pairing = type_pairing("group-a", "The Arena @ada /arena_fun",
                           body="Today in the arena", day=DAY)
    assert pairing["plain_twin"].startswith("The Arena")
    assert "@ada" in pairing["heading"]["styled"]
    assert "/arena_fun" in pairing["heading"]["styled"]
    assert pairing["heading"]["readability"] >= 0.62
    assert pairing["heading"]["fallback_chain"][-1] == "plain"
    assert pairing["verdict"] == "readable"
    again = type_pairing("group-a", "The Arena @ada /arena_fun",
                         body="Today in the arena", day=DAY)
    assert pairing["fingerprint"] == again["fingerprint"]


def test_font_specimen_beyond_three_families():
    specimen = font_specimen("group-a", "Arena 2026", day=DAY,
                             count=6)
    assert specimen["catalogue_size"] >= 20
    assert len(specimen["specimens"]) == 6
    scores = [s["readability"] for s in specimen["specimens"]]
    assert scores == sorted(scores, reverse=True)
    for row in specimen["specimens"]:
        assert row["plain"] == "Arena 2026"
    assert specimen["buttons"]


def test_attractiveness_audit_scores_named_checks():
    season = generate_season("group-a", start=DAY, days=7)
    audit = attractiveness_audit(season.to_dict())
    assert audit["checks"]["plain_twin"]
    assert audit["checks"]["alt_text"]
    assert audit["score"] >= 60
    stale = attractiveness_audit(
        season.to_dict(),
        seen_fingerprints=[season.fingerprint])
    assert stale["checks"]["novel"] is False
    assert stale["score"] < audit["score"]


def test_dispatch_surface_53_intents():
    entries = catalog_entries()
    assert len(entries) == 61 == len(ALL_INTENTS)  # +4 wave-38 +4 wave-39
    assert set(HANDLERS) == {e["name"] for e in entries}
    for name in ("arena_fun", "arena_minigame",
                 "arena_minigame_answer", "arena_streak",
                 "arena_theme", "arena_fun_event",
                 "arena_season_arc", "arena_coop", "arena_duel",
                 "arena_fonts"):
        assert resolve_command(name)["name"] == name
        assert parse_command_text(f"/{name}")["command"] == name
    arena = FakeArena()
    now = 1766500000
    for cmd, args in [("arena_fun", ()), ("arena_minigame", ()),
                      ("arena_streak", ()), ("arena_theme", ()),
                      ("arena_fun_event", ()),
                      ("arena_season_arc", ("7",)),
                      ("arena_coop", ("bob",)),
                      ("arena_duel", ("bob",)),
                      ("arena_fonts", ("Arena",))]:
        out = dispatch(arena, "t1", "ada", cmd, args, now=now)
        assert out["ok"], (cmd, out)
        assert out["reply"]
    # answer flow is tenant+member sealed
    dealt = dispatch(arena, "t1", "ada", "arena_minigame", (),
                     now=now)
    gid = dealt["result"]["game"]["id"]
    assert "answer" not in dealt["result"]["game"]
    answered = dispatch(arena, "t1", "ada",
                        "arena_minigame_answer", (gid, "1"),
                        now=now)
    assert answered["ok"]
    foreign = dispatch(arena, "t2", "ada",
                       "arena_minigame_answer", (gid, "1"),
                       now=now)
    assert foreign["ok"] is False
