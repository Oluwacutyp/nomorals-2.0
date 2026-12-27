"""Championship department: generated tournament season with a
real field (members + persistent NPC roster), seeded bracket
with byes, tactics, parimutuel spectator backing (futures +
match), titles/honours/hall of fame, news/saga hooks.
Tenant isolation, exactly-once, conserved money, buttons on
every reply, no phone numbers.  Fake legs only; no network.
"""
import json
from datetime import datetime, timezone

import pytest

from nomorals.arena.tournament import (
    TACTICS,
    TOURNAMENT_COMMAND_INTENTS,
    TournamentHall,
    allocate_exact,
    audit_tournament,
    catalog_entries,
    control_entries,
    declared_tournament_commands,
    generate_championship,
    parity_cells,
    resolve_tournament_policy,
    tournament_integrator_bundle,
)

T, T2 = "whatsapp:arena-a", "telegram:arena-b"
NOW = datetime(2026, 1, 5, 12, tzinfo=timezone.utc).timestamp()
HOUR = 3600
PHONE = "+2348012345678"
CFG = {"tournament": {"field_size": 8, "entry_fee": 500,
                      "sponsor_seed": 5000, "registration_hours": 2,
                      "round_hours": 2, "rest_hours": 2}}


def assert_buttons(r):
    assert r["whatsapp"]["kind"] in ("buttons", "list")
    assert r["telegram"]["keyboard"]
    assert "1." in r["numbered"]
    assert r["actions"]
    for row in r["telegram"]["keyboard"]:
        for btn in row:
            assert len(btn["callback_data"].encode()) <= 64


@pytest.fixture()
def hall():
    h = TournamentHall()
    for i, name in enumerate(("Ada", "Bola", "Chidi", "Dara")):
        h.grant(T, name.lower(), 100_000, name=name,
                op_id=f"g{i}", now=NOW)
    h.view(T, "ada", now=NOW, cfg=CFG)
    return h


def cup_of(h, tenant=T):
    return h.state["tenants"][tenant]["current"]


def entrant_id(h, name, tenant=T):
    return next(e["id"] for e in cup_of(h, tenant)["entrants"]
                .values() if e["name"] == name)


def play_out(h, tenant=T, start=NOW):
    """Advance on schedule until the season finishes."""
    result = None
    for step in range(1, 30):
        result = h.advance(tenant, now=start + step * 3 * HOUR,
                           cfg=CFG)
        if result["tournament"]["status"] == "finished":
            return result
    raise AssertionError("season never finished")


# ── generation ────────────────────────────────────────────────────

def test_generated_not_preset_and_reproducible():
    a = generate_championship(T, 1, NOW, cfg=CFG)
    b = generate_championship(T, 1, NOW, cfg=CFG)
    other = generate_championship(T2, 1, NOW, cfg=CFG)
    season2 = generate_championship(T, 2, NOW, cfg=CFG,
                                    past_names=[a["name"]])
    assert a == b
    assert a["fingerprint"] != other["fingerprint"]
    assert season2["name"] != a["name"]
    assert a["discipline"]["form"] and a["discipline"]["twists"]
    assert a["venue"]["district"] and a["festival"]


def test_saga_brief_bends_the_season():
    brief = {"active": True, "department": "markets",
             "title": "The Ledger Panic"}
    spec = generate_championship(T, 1, NOW, cfg=CFG,
                                 saga_brief=brief)
    assert "Ledger Panic" in spec["saga_pressure"]
    assert "Ledger Panic" in spec["discipline"]["twists"][0]


def test_policy_clamps():
    pol = resolve_tournament_policy({"tournament": {
        "field_size": 99, "rake_bps": 99999, "min_bet": 10,
        "max_bet": 1, "entry_fee": -5}})
    assert pol["field_size"] == 16 and pol["rake_bps"] == 2000
    assert pol["max_bet"] >= pol["min_bet"]
    assert pol["entry_fee"] == 0
    assert resolve_tournament_policy(None)["field_size"] == 8
    assert resolve_tournament_policy({"tournament": "junk"})


def test_allocate_exact_always_sums_to_pool():
    for pool in (0, 1, 7, 100, 99991):
        shares = allocate_exact(pool, {"a": 55, "b": 25,
                                       "c": 12, "d": 8})
        assert sum(shares.values()) == pool
    assert allocate_exact(10, {"a": 0, "b": 0}) == {"a": 0,
                                                     "b": 0}


# ── entry / waitlist / withdraw ───────────────────────────────────

def test_enter_fee_pool_and_exactly_once(hall):
    r = hall.enter(T, "ada", op_id="e1", now=NOW)
    assert r["ok"] and r["prize_pool"] == 5500
    assert r["wallet"] == 99_500
    assert_buttons(r)
    dup = hall.enter(T, "ada", op_id="e1", now=NOW)
    assert dup["duplicate"] is True
    assert hall.balance(T, "ada")["wallet"] == 99_500
    again = hall.enter(T, "ada", op_id="e2", now=NOW)
    assert not again["ok"] and again["reason"] == "already_entered"
    assert hall.audit_conservation()["ok"]


def test_enter_insufficient_and_stranger_public(hall):
    poor = hall.enter(T, "stranger", name="Stranger",
                      op_id="e9", now=NOW)
    assert not poor["ok"] and poor["shortfall"] == 500
    hall.grant(T, "stranger", 500, name="Stranger", op_id="g9",
               now=NOW)
    assert hall.enter(T, "stranger", op_id="e10", now=NOW)["ok"]


def test_waitlist_promotion_and_refund():
    cfg = {"tournament": {**CFG["tournament"], "field_size": 4}}
    h = TournamentHall()
    for i in range(6):
        h.grant(T, f"m{i}", 10_000, name=f"M{i}", op_id=f"g{i}",
                now=NOW)
    h.view(T, "m0", now=NOW, cfg=cfg)
    for i in range(6):
        r = h.enter(T, f"m{i}", op_id=f"e{i}", now=NOW)
        assert r["ok"] and r["waitlisted"] is (i >= 4)
    out = h.withdraw(T, "m0", op_id="w0", now=NOW)
    assert out["ok"] and out["refunded"] == 500
    assert out["promoted"]["name"] == "M4"
    assert h.balance(T, "m0")["wallet"] == 10_000
    # remaining waitlist refunded at seeding
    h.advance(T, now=NOW + 3 * HOUR, cfg=cfg)
    assert h.balance(T, "m5")["wallet"] == 10_000
    assert len(cup_of(h)["entrants"]) == 4
    assert h.audit_conservation()["ok"]


def test_withdraw_waitlisted_refunds(hall):
    hall.enter(T, "ada", op_id="e1", now=NOW)
    r = hall.withdraw(T, "ada", op_id="w1", now=NOW)
    assert r["ok"] and hall.balance(T, "ada")["wallet"] == 100_000
    assert cup_of(hall)["prize_pool"] == 5000
    assert not hall.withdraw(T, "ada", op_id="w2",
                             now=NOW)["ok"]


# ── seeding / bracket / play ──────────────────────────────────────

def test_npc_fill_seeding_and_bracket(hall):
    hall.enter(T, "ada", op_id="e1", now=NOW)
    r = hall.advance(T, now=NOW + 3 * HOUR, cfg=CFG)
    assert "seeded" in r["events"]
    cup = cup_of(hall)
    assert len(cup["entrants"]) == 8
    kinds = [e["kind"] for e in cup["entrants"].values()]
    assert kinds.count("member") == 1 and kinds.count("npc") == 7
    seeds = sorted(e["seed"] for e in cup["entrants"].values())
    assert seeds == list(range(1, 9))
    first = [m for m in cup["matches"] if m["round"] == 1]
    assert len(first) == 4
    assert all(m["status"] == "ready" for m in first)
    # standard seeding: 1 plays 8, 2 plays 7 somewhere
    pairs = {frozenset((cup["entrants"][m["a"]]["seed"],
                        cup["entrants"][m["b"]]["seed"]))
             for m in first}
    assert frozenset((1, 8)) in pairs
    assert frozenset((2, 7)) in pairs
    bracket = hall.bracket(T, "ada", now=NOW)
    assert "Quarterfinal" in bracket["reply"]
    assert_buttons(bracket)
    assert hall.audit_conservation()["ok"]


def test_byes_for_odd_field():
    cfg = {"tournament": {**CFG["tournament"], "field_size": 5,
                          "registration_hours": 1,
                          "round_hours": 1}}
    h = TournamentHall()
    h.view(T, "ada", now=NOW, cfg=cfg)
    h.advance(T, now=NOW + 2 * HOUR, cfg=cfg)
    cup = cup_of(h)
    byes = [m for m in cup["matches"] if m["status"] == "bye"]
    assert len(byes) == 3
    assert all(cup["entrants"][m["winner"]]["seed"] <= 3
               for m in byes)
    result = play_out(h, start=NOW)
    assert result["tournament"]["champion"]
    assert h.audit_conservation()["ok"]


def test_full_season_titles_honours_hooks(hall):
    hall.enter(T, "ada", op_id="e1", now=NOW)
    hall.enter(T, "bola", op_id="e2", now=NOW)
    result = play_out(hall)
    cup = cup_of(hall)
    assert cup["status"] == "finished"
    assert cup["champion"] and cup["champion_title"]
    assert sum(cup["payouts"].values()) == 6000
    assert cup["prize_pool"] == 0
    hooks = result["hooks"]
    assert any(h["kind"] == "tournament_champion" for h in hooks)
    assert any(h["kind"] == "tournament_saga" for h in hooks)
    honours = hall.honours(T, "ada", now=NOW)
    assert "Hall of fame" in honours["reply"]
    assert len(honours["hall_of_fame"]) == 1
    assert_buttons(honours)
    assert hall.audit_conservation()["ok"]
    assert audit_tournament(hall)["bracket_ok"]


def test_tick_exactly_once_and_catch_up(hall):
    hall.enter(T, "ada", op_id="e1", now=NOW)
    first = hall.tick(T, now=NOW + 3 * HOUR, cfg=CFG)
    assert "seeded" in first["events"]
    again = hall.tick(T, now=NOW + 3 * HOUR, cfg=CFG)
    assert again["events"] == []
    # a very late tick catches up every due round in one call
    late = hall.tick(T, now=NOW + 200 * HOUR, cfg=CFG)
    assert "finished" in late["events"]
    assert hall.audit_conservation()["ok"]


def test_next_season_opens_after_rest(hall):
    play_out(hall)
    rested = hall.advance(T, now=NOW + 10 * HOUR, cfg=CFG)
    assert rested["tournament"]["status"] == "finished"
    opened = hall.advance(T, now=NOW + 12 * HOUR, cfg=CFG)
    assert "season_opened" in opened["events"]
    assert opened["tournament"]["season"] == 2
    assert opened["tournament"]["status"] == "registration"
    assert hall.audit_conservation()["ok"]


def test_tactic_buttons_and_effect_recorded(hall):
    hall.enter(T, "ada", op_id="e1", now=NOW)
    hall.advance(T, now=NOW + 3 * HOUR, cfg=CFG)
    view = hall.view(T, "ada", now=NOW + 3 * HOUR)
    tactic_actions = [a for a in view["actions"]
                      if a["id"].startswith("cup_tactic_")]
    assert len(tactic_actions) == 3
    r = hall.dispatch(T, "ada", "arena:cup_tactic_press",
                      op_id="t1", now=NOW + 3 * HOUR)
    assert r["ok"] and r["tactic"] == "press"
    bad = hall.tactic(T, "ada", "sneak", op_id="t2", now=NOW)
    assert not bad["ok"]
    outsider = hall.tactic(T, "chidi", "press", op_id="t3",
                           now=NOW)
    assert not outsider["ok"]
    play_out(hall, start=NOW + 3 * HOUR)
    played = [m for m in cup_of(hall)["matches"]
              if m["status"] == "played"]
    assert played and all(
        set(m["tactics"].values()) <= set(TACTICS)
        for m in played)


def test_forfeit_advances_and_refunds_match_backing(hall):
    hall.enter(T, "ada", op_id="e1", now=NOW)
    hall.advance(T, now=NOW + 3 * HOUR, cfg=CFG)
    cup = cup_of(hall)
    match = next(m for m in cup["matches"]
                 if m["status"] == "ready"
                 and entrant_id(hall, "Ada") in (m["a"], m["b"]))
    r = hall.bet(T, "chidi", match["a"], 1000, market="match",
                 match_id=match["id"], op_id="b1", now=NOW)
    assert r["ok"]
    before = hall.balance(T, "chidi")["wallet"]
    out = hall.forfeit(T, "ada", op_id="f1", now=NOW + 3 * HOUR)
    assert out["ok"]
    assert hall.balance(T, "chidi")["wallet"] == before + 1000
    assert match["status"] == "forfeit"
    assert hall.audit_conservation()["ok"]


# ── backing economy ───────────────────────────────────────────────

def test_futures_parimutuel_exact_settlement(hall):
    hall.enter(T, "ada", op_id="e1", now=NOW)
    ada = entrant_id(hall, "Ada")
    # entrant backs self; spectator backs Ada; another backs field
    assert hall.bet(T, "ada", ada, 1000, op_id="b1",
                    now=NOW)["ok"]
    assert hall.bet(T, "chidi", ada, 3000, op_id="b2",
                    now=NOW)["ok"]
    # settle against whoever wins and check the arithmetic
    result = play_out(hall)
    cup = cup_of(hall)
    settlement = cup["futures_settlement"]
    assert settlement["pool"] == 4000
    if cup["champion"] == ada:
        assert settlement["rake"] == 200
        assert settlement["paid"] == 3800
        slips = {s["name"]: s for s in cup["bets"]}
        assert slips["Ada"]["payout"] == 950
        assert slips["Chidi"]["payout"] == 2850
    else:
        assert settlement["refunded"] == 4000
        assert settlement["rake"] == 0
    assert hall.audit_conservation()["ok"]


def test_match_market_settles_with_rake(hall):
    hall.advance(T, now=NOW + 3 * HOUR, cfg=CFG)
    cup = cup_of(hall)
    match = next(m for m in cup["matches"]
                 if m["status"] == "ready")
    hall.bet(T, "ada", match["a"], 2000, market="match",
             match_id=match["id"], op_id="b1", now=NOW)
    hall.bet(T, "bola", match["b"], 2000, market="match",
             match_id=match["id"], op_id="b2", now=NOW)
    hall.advance(T, now=NOW + 6 * HOUR, cfg=CFG)
    assert match["status"] == "played"
    settlement = match["settlement"]
    assert settlement["pool"] == 4000
    assert settlement["rake"] == 200
    assert settlement["paid"] == 3800
    winner_name = cup["entrants"][match["winner"]]["name"]
    assert hall.audit_conservation()["ok"]


def test_backing_rules(hall):
    hall.enter(T, "ada", op_id="e1", now=NOW)
    hall.enter(T, "bola", op_id="e2", now=NOW)
    ada, bola = entrant_id(hall, "Ada"), entrant_id(hall, "Bola")
    # entrant may not back a rival for the title
    r = hall.bet(T, "ada", bola, 500, op_id="b1", now=NOW)
    assert not r["ok"] and r["reason"] == "self_backing"
    # stake range + unknown entrant + insufficient
    assert not hall.bet(T, "chidi", ada, 1, op_id="b2",
                        now=NOW)["ok"]
    assert not hall.bet(T, "chidi", "Nobody", 500, op_id="b3",
                        now=NOW)["ok"]
    assert not hall.bet(T, "dara", ada, 10**9, op_id="b4",
                        now=NOW)["ok"]
    # duplicate slip op is exactly-once
    ok = hall.bet(T, "chidi", ada, 500, op_id="b5", now=NOW)
    dup = hall.bet(T, "chidi", ada, 500, op_id="b5", now=NOW)
    assert ok["ok"] and dup["duplicate"] is True
    assert len(cup_of(hall)["bets"]) == 1
    assert hall.audit_conservation()["ok"]


def test_futures_close_at_semifinals(hall):
    hall.advance(T, now=NOW + 3 * HOUR, cfg=CFG)   # seed
    hall.advance(T, now=NOW + 5 * HOUR, cfg=CFG)   # quarters
    hall.advance(T, now=NOW + 7 * HOUR, cfg=CFG)   # semis
    cup = cup_of(hall)
    alive = next(e for e in cup["entrants"].values()
                 if e["status"] == "alive")
    r = hall.bet(T, "chidi", alive["id"], 500, op_id="b1",
                 now=NOW + 7 * HOUR)
    assert not r["ok"] and r["reason"] == "futures_closed"


# ── authority / cancel ────────────────────────────────────────────

def test_force_and_cancel_are_admin_only(hall):
    hall.enter(T, "ada", op_id="e1", now=NOW)
    forced = hall.advance(T, now=NOW, force=True, role="member",
                          member="ada")
    assert not forced["ok"] and forced["reason"] == "admin_only"
    ok = hall.advance(T, now=NOW, force=True, role="admin",
                      member="ada", cfg=CFG)
    assert ok["ok"] and "seeded" in ok["events"]
    denied = hall.cancel(T, role="member", member="ada", now=NOW)
    assert not denied["ok"]


def test_cancel_refunds_everything(hall):
    hall.enter(T, "ada", op_id="e1", now=NOW)
    ada = entrant_id(hall, "Ada")
    hall.bet(T, "chidi", ada, 2000, op_id="b1", now=NOW)
    r = hall.cancel(T, role="owner", member="ada", op_id="c1",
                    now=NOW)
    assert r["ok"] and r["refunded"] == 2500
    assert hall.balance(T, "ada")["wallet"] == 100_000
    assert hall.balance(T, "chidi")["wallet"] == 100_000
    assert cup_of(hall)["status"] == "cancelled"
    dup = hall.cancel(T, role="owner", member="ada", op_id="c1",
                      now=NOW)
    assert dup["duplicate"] is True
    assert hall.audit_conservation()["ok"]


# ── surfaces / privacy / isolation ────────────────────────────────

def test_dispatch_verbs_buttons_and_numbered(hall):
    view = hall.dispatch(T, "ada", "arena_tournament", now=NOW,
                         cfg=CFG)
    assert view["ok"]
    assert_buttons(view)
    # numbered pick resolves against the member's live menu
    first = view["actions"][0]["id"]
    picked = hall.dispatch(T, "ada", "1", op_id="p1", now=NOW)
    assert picked["ok"]
    if first == "cup_enter":
        assert cup_of(hall)["entrants"]
    # backing menu carries named dynamic buttons
    back = hall.dispatch(T, "chidi", "cup_back", now=NOW)
    assert back["ok"] and back["actions"]
    bet_action = next(a for a in back["actions"]
                      if a["id"].startswith("cup_bet_"))
    placed = hall.dispatch(T, "chidi", f"arena:{bet_action['id']}",
                           op_id="p2", now=NOW)
    assert placed["ok"] and placed["slip"]["amount"] == 250
    bad = hall.dispatch(T, "ada", "cup_dance", now=NOW)
    assert not bad["ok"] and bad["reason"] == "bad_verb"
    assert_buttons(bad)


def test_no_phones_no_member_keys(hall):
    hall.grant(T, PHONE, 100_000, name=f"Zainab {PHONE}",
               op_id="gp", now=NOW)
    r = hall.enter(T, PHONE, name=f"Zainab {PHONE}", op_id="ep",
                   now=NOW)
    assert r["ok"]
    blob = json.dumps(r) + json.dumps(
        hall.view(T, "ada", now=NOW)["tournament"])
    assert "2348012345678" not in blob
    assert "member_key" not in blob


def test_tenant_isolation(hall):
    hall.grant(T2, "ada", 50_000, name="Ada", op_id="g1", now=NOW)
    hall.view(T2, "ada", now=NOW, cfg=CFG)
    hall.enter(T, "ada", op_id="e1", now=NOW)
    assert len(cup_of(hall, T)["entrants"]) == 1
    assert len(cup_of(hall, T2)["entrants"]) == 0
    assert cup_of(hall, T)["id"] != cup_of(hall, T2)["id"]
    play_out(hall, tenant=T)
    assert cup_of(hall, T2)["status"] == "registration"
    assert hall.audit_conservation()["ok"]


def test_snapshot_restore_json_round_trip(hall):
    hall.enter(T, "ada", op_id="e1", now=NOW)
    snap = json.loads(json.dumps(hall.snapshot()))
    restored = TournamentHall.restore(snap)
    assert restored.audit_conservation()["ok"]
    result = play_out(restored)
    assert result["tournament"]["champion"]
    assert restored.audit_conservation()["ok"]


def test_careers_and_roster_persist_across_seasons(hall):
    hall.enter(T, "ada", op_id="e1", now=NOW)
    play_out(hall)
    tenant = hall.state["tenants"][T]
    assert len(tenant["npcs"]) >= 8
    assert any(n["career"]["played"] for n in
               tenant["npcs"].values())
    ada_career = hall.balance(T, "ada")["career"]
    assert ada_career["played"] >= 1
    hall.advance(T, now=NOW + 100 * HOUR, cfg=CFG)
    assert cup_of(hall)["season"] == 2
    assert len(tenant["npcs"]) >= 8  # same roster, not regrown


def test_department_brief_and_bundle(hall):
    brief = hall.department_brief(T)
    assert brief["active"] and brief["department"] == "tournament"
    bundle = tournament_integrator_bundle()
    # wave 51: fake legs are unbound-only; bound halls
    # ride the canonical group ledger
    assert "unbound only" in bundle["fake_legs"]
    assert len(bundle["catalog"]) == len(
        TOURNAMENT_COMMAND_INTENTS)
    assert len(catalog_entries()) == len(control_entries())
    assert all(c["public"] for c in control_entries())
    cells = parity_cells()
    assert len(cells) == len(TOURNAMENT_COMMAND_INTENTS) * 4
    assert declared_tournament_commands()[0]["name"] == \
        "arena_tournament"
    audit = audit_tournament(hall)
    assert audit["conservation"]["ok"] and audit["bracket_ok"]


def test_conservation_through_a_busy_season(hall):
    for name in ("ada", "bola"):
        hall.enter(T, name, op_id=f"e-{name}", now=NOW)
    ada = entrant_id(hall, "Ada")
    hall.bet(T, "chidi", ada, 1234, op_id="b1", now=NOW)
    hall.bet(T, "dara", ada, 777, op_id="b2", now=NOW)
    for step in range(1, 12):
        hall.advance(T, now=NOW + step * 3 * HOUR, cfg=CFG)
        assert hall.audit_conservation()["ok"], step
    assert cup_of(hall)["status"] == "finished"
