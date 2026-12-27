"""Hearth Guild department: generated charters, roles,
conserved treasury with exactly-once legs, wars/alliances/
diplomacy, guild quests, reputation, anti-abuse, NPC guilds
in a living world, learning.  Tenant isolation, buttons on
every reply, no phone numbers in public surfaces.  Fake legs
only; no network."""
import json
from datetime import datetime, timezone

import pytest

from nomorals.arena.guilds import (
    GUILD_COMMAND_INTENTS,
    PERMISSIONS,
    ROLES,
    GuildHall,
    allocate_exact,
    audit_guilds,
    catalog_entries,
    control_entries,
    declared_guild_commands,
    generate_charter,
    generate_quest_board,
    guild_integrator_bundle,
    parity_cells,
    reputation_tier,
    resolve_guild_policy,
)

T, T2 = "whatsapp:arena-a", "telegram:arena-b"
NOW = datetime(2026, 1, 5, 12, tzinfo=timezone.utc).timestamp()
DAY = 86400
PHONE = "+2348012345678"
CFG = {"guilds": {"dues": 100, "war_hours": 48}}


def assert_buttons(r):
    assert r["whatsapp"]["kind"] in ("buttons", "list")
    assert r["telegram"]["keyboard"]
    assert "1." in r["numbered"]
    assert r["actions"]
    for row in r["telegram"]["keyboard"]:
        for btn in row:
            assert len(btn["callback_data"].encode()) <= 64


def assert_conserved(h):
    audit = h.audit_conservation()
    assert audit["ok"], audit


@pytest.fixture()
def hall():
    h = GuildHall()
    for i, name in enumerate(
            ("Ada", "Bola", "Chidi", "Dara", "Efe", "Femi",
             "Goke", "Hauwa")):
        h.grant(T, name.lower(), 200_000, name=name,
                op_id=f"g{i}", now=NOW, cfg=CFG)
    return h


def found_open(h, member="ada", now=NOW, op="found-1",
               guild_name=""):
    r = h.found(T, member, guild_name=guild_name, op_id=op,
                now=now, cfg=CFG)
    assert r["ok"], r["reply"]
    h.amend_charter(T, member, admission="open", op_id=op + "-am",
                    now=now, cfg=CFG)
    return r["guild"]["id"]


def join(h, member, gid, now=NOW):
    r = h.join(T, member, gid, name=member.title(),
               op_id=f"join-{member}-{gid}", now=now, cfg=CFG)
    assert r["ok"], r["reply"]
    return r


def two_guilds(h):
    """Ada's guild vs Efe's guild, both funded and staffed."""
    a = found_open(h, "ada", op="found-a")
    for m in ("bola", "chidi", "dara"):
        join(h, m, a)
    h.set_role(T, "ada", "bola", "envoy", op_id="role-bola",
               now=NOW, cfg=CFG)
    h.set_role(T, "ada", "chidi", "warden", op_id="role-chidi",
               now=NOW, cfg=CFG)
    h.set_role(T, "ada", "dara", "steward", op_id="role-dara",
               now=NOW, cfg=CFG)
    h.contribute(T, "ada", 40_000, op_id="fund-a", now=NOW,
                 cfg=CFG)
    b = found_open(h, "efe", op="found-b")
    for m in ("femi", "goke"):
        join(h, m, b)
    h.set_role(T, "efe", "femi", "envoy", op_id="role-femi",
               now=NOW, cfg=CFG)
    h.contribute(T, "efe", 40_000, op_id="fund-b", now=NOW,
                 cfg=CFG)
    return a, b


# ── generation ───────────────────────────────────────────────────

def test_charter_generated_reproducible_and_novel():
    a = generate_charter(T, "ada", epoch=0, cfg=CFG)
    b = generate_charter(T, "ada", epoch=0, cfg=CFG)
    other = generate_charter(T2, "ada", epoch=0, cfg=CFG)
    nxt = generate_charter(T, "ada", epoch=1,
                           past_names=[a["name"]], cfg=CFG)
    assert a == b
    assert a["fingerprint"] != other["fingerprint"]
    assert nxt["name"] != a["name"]
    assert a["motto"] and a["emblem"]["shape"]
    assert 3 <= len(a["creed"]) <= 5
    assert a["hall_district"] and a["focus"]
    named = generate_charter(T, "ada", name="My Own Guild",
                             cfg=CFG)
    assert named["name"] == "My Own Guild"
    assert named["motto"]  # rest still composed


def test_policy_clamped():
    pol = resolve_guild_policy({"guilds": {
        "withdraw_daily_bps": 999_999, "npc_guilds": 99,
        "dues": -5, "war_hours": 0}})
    assert pol["withdraw_daily_bps"] == 10_000
    assert pol["npc_guilds"] == 12
    assert pol["dues"] == 0
    assert pol["war_hours"] >= 0.05
    assert resolve_guild_policy(None)["founding_fee"] > 0
    assert resolve_guild_policy({"guilds": "junk"})["dues"] == 100


def test_allocate_exact_and_tiers():
    shares = allocate_exact(100, {"a": 1, "b": 1, "c": 1})
    assert sum(shares.values()) == 100
    assert allocate_exact(0, {"a": 1}) == {"a": 0}
    assert reputation_tier(0) == "new"
    assert reputation_tier(2_000) == "legendary"
    assert reputation_tier(-5) == "notorious"


def test_quest_board_generated():
    board = generate_quest_board(T, 20458, cfg=CFG)
    assert board == generate_quest_board(T, 20458, cfg=CFG)
    assert len(board) == 3
    assert len({q["event"] for q in board}) == 3
    assert board != generate_quest_board(T2, 20458, cfg=CFG)


# ── founding, membership, roles ──────────────────────────────────

def test_found_join_roles_and_buttons(hall):
    gid = found_open(hall)
    r = join(hall, "bola", gid)
    assert_buttons(r)
    assert r["guild"]["your_role"] == "initiate"
    # one guild per member
    again = hall.found(T, "bola", op_id="found-x", now=NOW,
                       cfg=CFG)
    assert not again["ok"]
    assert again["reason"] == "already_in_guild"
    # roles + permission matrix
    assert hall.set_role(T, "ada", "bola", "steward",
                         op_id="r1", now=NOW, cfg=CFG)["ok"]
    assert "steward" in PERMISSIONS["withdraw"]
    assert "member" not in PERMISSIONS["withdraw"]
    assert set(ROLES) == {"leader", "steward", "envoy",
                          "warden", "member", "initiate"}
    # nobody promotes themselves; steward cannot touch leader
    assert not hall.set_role(T, "bola", "bola", "envoy",
                             op_id="r2", now=NOW, cfg=CFG)["ok"]
    assert not hall.set_role(T, "bola", "ada", "member",
                             op_id="r3", now=NOW, cfg=CFG)["ok"]
    assert not hall.set_role(T, "bola", "ada", "steward",
                             op_id="r4", now=NOW, cfg=CFG)["ok"]
    assert_conserved(hall)


def test_application_and_invite_flows(hall):
    gid = found_open(hall)
    hall.amend_charter(T, "ada", admission="application",
                       op_id="am-app", now=NOW, cfg=CFG)
    r = hall.join(T, "bola", gid, name="Bola", op_id="j-app",
                  now=NOW, cfg=CFG)
    assert r["ok"] and r["application"]
    assert hall.balance(T, "bola")["guild"] == ""
    ok = hall.approve_application(T, "ada", r["application"],
                                  op_id="app-ok", now=NOW,
                                  cfg=CFG)
    assert ok["ok"] and ok["status"] == "approved"
    assert hall.balance(T, "bola")["role"] == "initiate"
    # invite-only
    hall.amend_charter(T, "ada", admission="invite",
                       op_id="am-inv", now=NOW, cfg=CFG)
    refused = hall.join(T, "chidi", gid, op_id="j-inv",
                        now=NOW, cfg=CFG)
    assert not refused["ok"]
    assert refused["reason"] == "invite_only"
    inv = hall.invite(T, "ada", op_id="inv-1", now=NOW, cfg=CFG)
    assert inv["ok"] and inv["invite"]
    joined = hall.redeem_invite(T, "chidi", inv["invite"],
                                op_id="inv-use", now=NOW, cfg=CFG)
    assert joined["ok"]
    spent = hall.redeem_invite(T, "dara", inv["invite"],
                               op_id="inv-use2", now=NOW, cfg=CFG)
    assert not spent["ok"]  # single use
    assert_conserved(hall)


def test_leave_cooldown_kick_succession_transfer(hall):
    gid = found_open(hall)
    join(hall, "bola", gid)
    join(hall, "chidi", gid)
    hall.set_role(T, "ada", "bola", "steward", op_id="r-b",
                  now=NOW, cfg=CFG)
    # kick respects rank
    assert not hall.kick(T, "chidi", "bola", op_id="k1",
                         now=NOW, cfg=CFG)["ok"]
    assert hall.kick(T, "bola", "chidi", op_id="k2", now=NOW,
                     cfg=CFG)["ok"]
    # kicked member cools down before rejoining anywhere
    blocked = hall.join(T, "chidi", gid, op_id="j-back",
                        now=NOW + 3600, cfg=CFG)
    assert not blocked["ok"]
    assert blocked["reason"] == "join_cooldown"
    later = hall.join(T, "chidi", gid, op_id="j-back2",
                      now=NOW + 25 * 3600, cfg=CFG)
    assert later["ok"], later["reply"]
    # leader leaves -> senior officer succeeds
    left = hall.leave(T, "ada", op_id="leave-ada", now=NOW,
                      cfg=CFG)
    assert left["ok"] and "Bola succeeds" in left["reply"]
    assert hall.balance(T, "bola")["role"] == "leader"
    # transfer
    moved = hall.transfer_leadership(T, "bola", "chidi",
                                     op_id="xfer", now=NOW,
                                     cfg=CFG)
    assert moved["ok"]
    assert hall.balance(T, "chidi")["role"] == "leader"
    assert audit_guilds(hall)["leader_ok"]
    assert_conserved(hall)


def test_disband_shares_treasury_exactly(hall):
    gid = found_open(hall)
    join(hall, "bola", gid)
    hall.contribute(T, "ada", 9_999, op_id="fund", now=NOW,
                    cfg=CFG)
    before = {m: hall.balance(T, m)["wallet"]
              for m in ("ada", "bola")}
    treasury = hall.state["tenants"][T]["guilds"][gid]["treasury"]
    r = hall.disband(T, "ada", op_id="disband", now=NOW, cfg=CFG)
    assert r["ok"], r["reply"]
    gained = sum(hall.balance(T, m)["wallet"] - before[m]
                 for m in before)
    assert gained == treasury
    assert sum(leg["amount"] for leg in r["legs"]) == treasury
    assert gid not in hall.state["tenants"][T]["guilds"]
    assert_conserved(hall)


# ── treasury: legs, caps, dual approval, dues ────────────────────

def test_contribute_legs_exactly_once(hall):
    gid = found_open(hall)
    r = hall.contribute(T, "ada", 5_000, op_id="c-1", now=NOW,
                        cfg=CFG)
    assert r["ok"] and len(r["legs"]) == 1
    leg = r["legs"][0]
    assert leg["op_id"].startswith("arena:guild:")
    assert leg["dst"] == f"guild:{gid}:treasury"
    assert leg["amount"] == 5_000 and not leg["fake"]
    wallet = hall.balance(T, "ada")["wallet"]
    dup = hall.contribute(T, "ada", 5_000, op_id="c-1", now=NOW,
                          cfg=CFG)
    assert dup["duplicate"] is True
    assert dup["legs"] == r["legs"]  # replay, never re-applied
    assert hall.balance(T, "ada")["wallet"] == wallet
    assert_conserved(hall)


def test_withdraw_caps_and_dual_approval(hall):
    gid = found_open(hall)
    join(hall, "bola", gid)
    hall.set_role(T, "ada", "bola", "steward", op_id="r-b",
                  now=NOW, cfg=CFG)
    hall.contribute(T, "ada", 100_000, op_id="fund", now=NOW,
                    cfg=CFG)
    treasury = hall.state["tenants"][T]["guilds"][gid]["treasury"]
    # daily cap: 20% of treasury
    too_much = hall.withdraw(T, "ada", treasury // 2,
                             op_id="w-big", now=NOW, cfg=CFG)
    assert not too_much["ok"]
    assert too_much["reason"] == "daily_cap"
    # above approval threshold: escrows, second officer decides
    amount = 6_000
    pending = hall.withdraw(T, "ada", amount, op_id="w-1",
                            now=NOW, cfg=CFG)
    assert pending["ok"] and pending["pending"]
    assert_conserved(hall)
    self_ok = hall.approve_payout(T, "ada", pending["payout"],
                                  op_id="p-self", now=NOW,
                                  cfg=CFG)
    assert not self_ok["ok"]
    assert self_ok["reason"] == "self_approve"
    wallet = hall.balance(T, "ada")["wallet"]
    paid = hall.approve_payout(T, "bola", pending["payout"],
                               op_id="p-ok", now=NOW, cfg=CFG)
    assert paid["ok"] and paid["status"] == "paid"
    assert hall.balance(T, "ada")["wallet"] == wallet + amount
    # small withdrawal pays directly; initiate cannot withdraw
    join(hall, "chidi", gid)
    assert not hall.withdraw(T, "chidi", 100, op_id="w-init",
                             now=NOW, cfg=CFG)["ok"]
    small = hall.withdraw(T, "bola", 500, op_id="w-2", now=NOW,
                          cfg=CFG)
    assert small["ok"] and not small.get("pending")
    assert_conserved(hall)


def test_dues_assessed_and_paid(hall):
    gid = found_open(hall)
    join(hall, "bola", gid)
    # drain bola so dues become debt
    t = hall.state["tenants"][T]
    t["members"]["bola"]["wallet"] = 0
    hall.state["burned"] += 200_000  # test-side burn, tracked
    tick = hall.tick(T, now=NOW + 8 * DAY, cfg=CFG)
    assert tick["ok"]
    roster = t["guilds"][gid]["members"]["bola"]
    assert roster["dues_debt"] == 100
    hall.grant(T, "bola", 1_000, op_id="g-bola2",
               now=NOW + 8 * DAY, cfg=CFG)
    paid = hall.pay_dues(T, "bola", op_id="dues-1",
                         now=NOW + 8 * DAY, cfg=CFG)
    assert paid["ok"] and paid["dues_debt"] == 0
    assert_conserved(hall)


def test_upgrade_spends_and_grows_capacity(hall):
    gid = found_open(hall)
    hall.contribute(T, "ada", 20_000, op_id="fund", now=NOW,
                    cfg=CFG)
    r = hall.upgrade(T, "ada", "hall", op_id="up-1", now=NOW,
                     cfg=CFG)
    assert r["ok"] and r["level"] == 2
    assert hall.state["tenants"][T]["guilds"][gid]["rep"] >= 15
    assert_conserved(hall)


# ── diplomacy ────────────────────────────────────────────────────

def test_pacts_gift_and_breaking_costs_rep(hall):
    a, b = two_guilds(hall)
    proposed = hall.propose_pact(T, "bola", "alliance", b,
                                 op_id="pact-1", now=NOW, cfg=CFG)
    assert proposed["ok"], proposed["reply"]
    # proposer cannot accept their own pact
    assert not hall.respond_pact(T, "bola", proposed["pact"],
                                 op_id="pact-self", now=NOW,
                                 cfg=CFG)["ok"]
    sealed = hall.respond_pact(T, "femi", proposed["pact"],
                               op_id="pact-ok", now=NOW, cfg=CFG)
    assert sealed["ok"] and sealed["status"] == "active"
    # allies cannot be declared on
    war = hall.declare_war(T, "bola", b, 1_000, op_id="war-x",
                           now=NOW, cfg=CFG)
    assert not war["ok"]
    assert war["reason"] == "pact_blocks_war"
    # tribute capped as treasury share
    gift = hall.gift(T, "bola", b, 1_000, op_id="gift-1",
                     now=NOW, cfg=CFG)
    assert gift["ok"] and gift["legs"][0]["amount"] == 1_000
    huge = hall.gift(T, "bola", b, 999_999, op_id="gift-2",
                     now=NOW, cfg=CFG)
    assert not huge["ok"] and huge["reason"] == "gift_cap"
    # breaking costs reputation
    rep_before = hall.state["tenants"][T]["guilds"][a]["rep"]
    broken = hall.break_pact(T, "bola", proposed["pact"],
                             op_id="pact-break", now=NOW, cfg=CFG)
    assert broken["ok"]
    assert broken["rep"] == rep_before - 25
    assert_conserved(hall)


# ── wars ─────────────────────────────────────────────────────────

def test_war_full_cycle_conserved(hall):
    a, b = two_guilds(hall)
    declared = hall.declare_war(T, "chidi", b, 5_000,
                                op_id="war-1", now=NOW, cfg=CFG)
    assert declared["ok"], declared["reply"]
    assert_buttons(declared)
    assert_conserved(hall)
    accepted = hall.respond_war(T, "efe", declared["war"],
                                op_id="war-acc", now=NOW, cfg=CFG)
    assert accepted["ok"] and accepted["status"] == "active"
    rally = hall.rally(T, "bola", 1_000, op_id="rally-1",
                       now=NOW, cfg=CFG)
    assert rally["ok"]
    # rally cap per member
    assert not hall.rally(T, "bola", 99_000, op_id="rally-2",
                          now=NOW, cfg=CFG)["ok"]
    assert_conserved(hall)
    tick = hall.tick(T, now=NOW + 3 * DAY, cfg=CFG)
    assert tick["ok"]
    war = hall.state["tenants"][T]["wars"][declared["war"]]
    assert war["status"] == "settled"
    assert war["winner"] in (a, b)
    assert war["scores"]
    # escrow fully drained for this war; rake reached tenant
    assert_conserved(hall)
    # same pair cannot refight inside the cooldown
    again = hall.declare_war(T, "chidi", b, 1_000,
                             op_id="war-2", now=NOW + 3 * DAY,
                             cfg=CFG)
    assert not again["ok"]
    assert again["reason"] == "war_cooldown"


def test_war_decline_expiry_and_surrender(hall):
    a, b = two_guilds(hall)
    declared = hall.declare_war(T, "ada", b, 2_000,
                                op_id="war-d", now=NOW, cfg=CFG)
    stake_back = hall.state["tenants"][T]["guilds"][a]["treasury"]
    declined = hall.respond_war(T, "efe", declared["war"],
                                accept=False, op_id="war-dec",
                                now=NOW, cfg=CFG)
    assert declined["ok"] and declined["status"] == "declined"
    assert hall.state["tenants"][T]["guilds"][a]["treasury"] \
        == stake_back + 2_000
    # unanswered challenge expires with refund on tick
    declared2 = hall.declare_war(T, "ada", b, 2_000,
                                 op_id="war-e", now=NOW, cfg=CFG)
    assert declared2["ok"]
    hall.tick(T, now=NOW + 2 * DAY, cfg=CFG)
    war2 = hall.state["tenants"][T]["wars"][declared2["war"]]
    assert war2["status"] == "expired"
    assert_conserved(hall)
    # surrender settles to the other side
    declared3 = hall.declare_war(T, "ada", b, 2_000,
                                 op_id="war-s",
                                 now=NOW + 2 * DAY, cfg=CFG)
    hall.respond_war(T, "efe", declared3["war"], op_id="war-sa",
                     now=NOW + 2 * DAY, cfg=CFG)
    out = hall.surrender(T, "efe", op_id="war-surr",
                         now=NOW + 2 * DAY, cfg=CFG)
    assert out["ok"] and out["winner"] == a
    assert_conserved(hall)


def test_truce_refunds_war(hall):
    a, b = two_guilds(hall)
    declared = hall.declare_war(T, "ada", b, 3_000,
                                op_id="war-t", now=NOW, cfg=CFG)
    hall.respond_war(T, "efe", declared["war"], op_id="war-ta",
                     now=NOW, cfg=CFG)
    hall.rally(T, "bola", 500, op_id="rally-t", now=NOW, cfg=CFG)
    before = hall.balance(T, "bola")["wallet"]
    pact = hall.propose_pact(T, "bola", "truce", b,
                             op_id="truce-1", now=NOW, cfg=CFG)
    assert pact["ok"], pact["reply"]
    sealed = hall.respond_pact(T, "femi", pact["pact"],
                               op_id="truce-ok", now=NOW, cfg=CFG)
    assert sealed["ok"]
    war = hall.state["tenants"][T]["wars"][declared["war"]]
    assert war["status"] == "truce"
    assert hall.balance(T, "bola")["wallet"] == before + 500
    assert_conserved(hall)


# ── quests ───────────────────────────────────────────────────────

def test_guild_quest_cycle_and_solo_cap(hall):
    gid = found_open(hall)
    for m in ("bola", "chidi", "dara"):
        join(hall, m, gid)
    hall.set_role(T, "ada", "bola", "warden", op_id="r-b",
                  now=NOW, cfg=CFG)
    hall.contribute(T, "ada", 30_000, op_id="fund", now=NOW,
                    cfg=CFG)
    board = hall.quest_board(T, "ada", now=NOW, cfg=CFG)
    assert board["ok"] and len(board["board"]) == 3
    quest = board["board"][0]
    claimed = hall.claim_quest(T, "bola", quest["id"],
                               op_id="qc-1", now=NOW, cfg=CFG)
    assert claimed["ok"], claimed["reply"]
    assert_conserved(hall)
    # one member grinding alone is capped below the target
    solo = hall.record_event(T, "ada", quest["event"], 10_000,
                             op_id="ev-solo", now=NOW, cfg=CFG)
    assert not solo["completed"]
    assert solo["progress"] < quest["target"]
    result = None
    for i, m in enumerate(("bola", "chidi", "dara", "ada")):
        result = hall.record_event(
            T, m, quest["event"], 10_000, op_id=f"ev-{i}",
            now=NOW, cfg=CFG)
        if result["completed"]:
            break
    assert result["completed"], result["reply"]
    paid = sum(leg["amount"] for leg in result["legs"])
    assert paid == quest["reward"]
    assert_conserved(hall)
    brief = hall.learning_brief(T, "ada", now=NOW)
    assert brief["quest_events"][quest["event"]]["done"] == 1


def test_quest_expiry_refunds(hall):
    gid = found_open(hall)
    hall.contribute(T, "ada", 30_000, op_id="fund", now=NOW,
                    cfg=CFG)
    quest = generate_quest_board(T, int(NOW // DAY))[0]
    claimed = hall.claim_quest(T, "ada", quest["id"],
                               op_id="qc-x", now=NOW, cfg=CFG)
    assert claimed["ok"]
    treasury = hall.state["tenants"][T]["guilds"][gid]["treasury"]
    hall.tick(T, now=NOW + 4 * DAY, cfg=CFG)
    claim = hall.state["tenants"][T]["quests"][claimed["quest"]]
    assert claim["status"] == "expired"
    assert hall.state["tenants"][T]["guilds"][gid]["treasury"] \
        == treasury + claim["guild_share"]
    assert_conserved(hall)


# ── NPC living world, tenancy, privacy, dispatch ─────────────────

def test_npc_guilds_live_and_accept_members(hall):
    view = hall.view(T, "ada", now=NOW, cfg=CFG)
    assert_buttons(view)
    npcs = [g for g in view["guilds"] if g["npc"]]
    assert len(npcs) == 4
    assert all(g["leader_name"] and g["personality"]
               for g in npcs)
    # a player may join an NPC guild
    joined = hall.join(T, "ada", npcs[0]["id"], name="Ada",
                       op_id="join-npc", now=NOW, cfg=CFG)
    assert joined["ok"], joined["reply"]
    # ticks: NPCs trade/drift; repeated same-day tick is quiet
    first = hall.tick(T, now=NOW + DAY, cfg=CFG)
    second = hall.tick(T, now=NOW + DAY + 3600, cfg=CFG)
    assert first["ok"] and second["ok"]
    assert_conserved(hall)
    board = hall.leaderboard(T, "ada", now=NOW + DAY, cfg=CFG)
    assert board["leaderboard"]
    assert board["leaderboard"][0]["rep"] >= \
        board["leaderboard"][-1]["rep"]
    brief = hall.department_brief(T)
    assert brief["active"] and brief["guilds"] >= 4


def test_tenant_isolation(hall):
    gid = found_open(hall)
    hall.grant(T2, "ada", 50_000, name="Ada", op_id="g-t2",
               now=NOW, cfg=CFG)
    other = hall.view(T2, "ada", now=NOW, cfg=CFG)
    assert other["guild"] is None
    assert all(g["id"] != gid for g in other["guilds"])
    assert hall.balance(T2, "ada")["guild"] == ""
    assert_conserved(hall)


def test_no_phone_in_public_surfaces(hall):
    hall.grant(T, PHONE, 100_000, name=f"Call {PHONE}",
               op_id="g-phone", now=NOW, cfg=CFG)
    r = hall.found(T, PHONE, guild_name=f"Guild {PHONE}",
                   op_id="found-phone", now=NOW, cfg=CFG)
    assert r["ok"]
    public = json.dumps({k: r[k] for k in
                         ("reply", "numbered", "actions",
                          "guild")})
    assert "2348012345678" not in public
    view = hall.view(T, PHONE, now=NOW, cfg=CFG)
    assert "2348012345678" not in json.dumps(
        {k: view[k] for k in ("reply", "numbered", "guilds")})


def test_dispatch_verbs_buttons_and_numbers(hall):
    r = hall.dispatch(T, "ada", "arena_guild_found", {},
                      op_id="d-found", now=NOW, name="Ada",
                      cfg=CFG)
    assert r["ok"], r["reply"]
    hall.amend_charter(T, "ada", admission="open", op_id="d-am",
                       now=NOW, cfg=CFG)
    gid = r["guild"]["id"]
    joined = hall.dispatch(T, "bola", f"arena:guild_join_{gid}",
                           {}, op_id="d-join", now=NOW,
                           name="Bola", cfg=CFG)
    assert joined["ok"], joined["reply"]
    view = hall.dispatch(T, "ada", "guild", {}, now=NOW,
                         name="Ada", cfg=CFG)
    assert view["ok"]
    # numbered pick resolves against the live session
    actions = view["actions"]
    pick = str(actions.index(next(
        a for a in actions
        if a["id"].startswith("guild_contribute_"))) + 1)
    wallet = hall.balance(T, "ada")["wallet"]
    tapped = hall.dispatch(T, "ada", pick, {}, op_id="d-num",
                           now=NOW, name="Ada", cfg=CFG)
    assert tapped["ok"], tapped["reply"]
    assert hall.balance(T, "ada")["wallet"] < wallet
    board = hall.dispatch(T, "ada", "guild_board", {}, now=NOW,
                          cfg=CFG)
    assert board["ok"] and board["leaderboard"]
    bad = hall.dispatch(T, "ada", "guild_frobnicate", {},
                        now=NOW, cfg=CFG)
    assert not bad["ok"]
    assert_conserved(hall)


def test_snapshot_restore_and_integrator_surface(hall):
    two_guilds(hall)
    snap = hall.snapshot()
    restored = GuildHall.restore(snap)
    assert restored.audit_conservation()["ok"]
    assert restored.view(T, "ada", now=NOW, cfg=CFG)["guild"]
    audit = audit_guilds(hall)
    assert audit["conservation"]["ok"]
    assert audit["roster_ok"] and audit["leader_ok"]
    assert len(catalog_entries()) == len(GUILD_COMMAND_INTENTS)
    assert len(control_entries()) == len(GUILD_COMMAND_INTENTS)
    assert len(parity_cells()) == 4 * len(GUILD_COMMAND_INTENTS)
    assert declared_guild_commands()[0]["name"] == "arena_guild"
    bundle = guild_integrator_bundle()
    assert bundle["hall_factory"] is GuildHall
    assert "legs" in bundle


def test_learning_brief_advice(hall):
    gid = found_open(hall)
    join(hall, "bola", gid)
    hall.contribute(T, "ada", 10_000, op_id="fund", now=NOW,
                    cfg=CFG)
    brief = hall.learning_brief(T, "ada", now=NOW + 30 * DAY)
    assert brief["guild_advice"]["guild"]
    assert "Ada" in brief["guild_advice"]["churn_risk"]
    assert brief["npc_aggression"]
