"""Carnival department: generated seasonal fair with stalls,
games, rival stage acts, charms, quest, finale and learning.
Tenant isolation, exactly-once, conserved money, anti-farm
caps, buttons on every reply, no phone numbers.  Fake legs
only (plus a fake canonical ledger for the bound path); no
network."""
import json
from datetime import datetime, timezone

import pytest

from nomorals.arena.carnival import (
    APPROACHES,
    CARNIVAL_COMMAND_INTENTS,
    CarnivalError,
    CarnivalGrounds,
    audit_carnival,
    carnival_integrator_bundle,
    catalog_entries,
    control_entries,
    declared_carnival_commands,
    generate_carnival,
    learning_weights,
    parity_cells,
    resolve_carnival_policy,
)

T, T2 = "whatsapp:arena-a", "telegram:arena-b"
NOW = datetime(2026, 1, 5, 12, tzinfo=timezone.utc).timestamp()
HOUR = 3600
PHONE = "+2348012345678"
CFG = {"carnival": {"duration_hours": 6, "slot_hours": 2,
                    "rest_hours": 2, "pass_fee": 300,
                    "sponsor_seed": 8_000, "base_stake": 100}}


def assert_buttons(r):
    assert r["whatsapp"]["kind"] in ("buttons", "list")
    assert r["telegram"]["keyboard"]
    assert "1." in r["numbered"]
    assert r["actions"]
    for row in r["telegram"]["keyboard"]:
        for btn in row:
            assert len(btn["callback_data"].encode()) <= 64


@pytest.fixture()
def grounds():
    g = CarnivalGrounds()
    for i, name in enumerate(("Ada", "Bola", "Chidi")):
        g.grant(T, name.lower(), 100_000, name=name,
                op_id=f"g{i}", now=NOW)
    g.view(T, "ada", now=NOW, cfg=CFG)
    return g


def edition(g, tenant=T):
    return g.state["tenants"][tenant]["current"]


def pass_holder(g, member="ada", name="Ada", tenant=T,
                now=NOW):
    r = g.buy_pass(tenant, member, name=name,
                   op_id=f"pass-{tenant}-{member}", now=now)
    assert r["ok"], r["reply"]
    return r


# ── generation ────────────────────────────────────────────────────

def test_generated_not_preset_and_reproducible():
    a = generate_carnival(T, 1, NOW, cfg=CFG)
    b = generate_carnival(T, 1, NOW, cfg=CFG)
    other = generate_carnival(T2, 1, NOW, cfg=CFG)
    edition2 = generate_carnival(T, 2, NOW, cfg=CFG,
                                 past_names=[a["name"]])
    assert a == b
    assert a["fingerprint"] != other["fingerprint"]
    assert edition2["name"] != a["name"]
    assert a["season"] == "winter" and a["theme"]
    assert a["stalls"] and a["games"] and a["shows"]
    assert len(a["shows"]) == a["slots_total"] * 2
    assert a["quest"]["bonus"] == CFG["carnival"].get(
        "quest_bonus", 600)
    # seasonal: a summer edition themes differently
    summer = generate_carnival(
        T, 1, datetime(2026, 7, 5, 12,
                       tzinfo=timezone.utc).timestamp(),
        cfg=CFG)
    assert summer["season"] == "summer"
    assert summer["theme"] != a["theme"]


def test_policy_clamped():
    pol = resolve_carnival_policy({"carnival": {
        "stall_count": 99, "game_count": 0, "pass_fee": -5,
        "finale_share_bps": 99_999, "max_plays_per_game": 999,
        "max_plays_per_edition": 10, "slot_hours": 999,
        "duration_hours": 6}})
    assert pol["stall_count"] == 8
    assert pol["game_count"] == 3
    assert pol["pass_fee"] == 0
    assert pol["finale_share_bps"] == 10_000
    assert pol["max_plays_per_game"] == 10
    assert pol["slot_hours"] <= pol["duration_hours"]
    assert resolve_carnival_policy(None)["pass_fee"] == 300
    assert resolve_carnival_policy({"carnival": "junk"})


def test_saga_brief_bends_finale():
    brief = {"active": True, "department": "justice",
             "title": "The Long Trial"}
    spec = generate_carnival(T, 1, NOW, cfg=CFG,
                             saga_brief=brief)
    assert "Long Trial" in spec["finale_twist"]
    assert "justice" in spec["saga_pressure"]


# ── opening, pass, conservation ───────────────────────────────────

def test_open_idempotent_and_seed_leg(grounds):
    again = grounds.open_edition(T, now=NOW, cfg=CFG)
    assert again["ok"]
    assert edition(grounds)["edition"] == 1
    assert edition(grounds)["pool"] == 8_000
    assert grounds.audit_conservation()["ok"]


def test_pass_exactly_once_and_pool(grounds):
    r = pass_holder(grounds)
    assert_buttons(r)
    assert r["legs"] and r["legs"][0]["dst"] == "escrow"
    assert r["legs"][0]["fake"] is True
    assert edition(grounds)["pool"] == 8_300
    dup = grounds.buy_pass(T, "ada", op_id="pass-whatsapp:arena-a-ada",
                           now=NOW)
    assert dup["duplicate"] is True
    again = grounds.buy_pass(T, "ada", op_id="pass-2", now=NOW)
    assert again["ok"] and again["duplicate_pass"] is True
    assert edition(grounds)["pool"] == 8_300
    assert grounds.audit_conservation()["ok"]


def test_pass_required_and_insufficient(grounds):
    stall = edition(grounds)["stalls"][0]
    r = grounds.buy_stall(T, "bola", stall["id"], op_id="x1",
                          now=NOW)
    assert not r["ok"] and r["reason"] == "pass_required"
    assert_buttons(r)
    grounds.grant(T, "poor", 10, name="Poor", op_id="gp",
                  now=NOW)
    r = grounds.buy_pass(T, "poor", op_id="pp", now=NOW)
    assert not r["ok"] and r["reason"] == "insufficient"
    assert_buttons(r)
    assert grounds.audit_conservation()["ok"]


# ── stalls, games, charms ─────────────────────────────────────────

def test_stall_purchase_charm_and_stock(grounds):
    pass_holder(grounds)
    stall = edition(grounds)["stalls"][0]
    stock = stall["stock"]
    r = grounds.buy_stall(T, "ada", stall["id"], op_id="s1",
                          now=NOW)
    assert r["ok"] and stall["ware"] in r["reply"]
    assert r["legs"][0]["dst"] == "treasury"
    assert stall["stock"] == stock - 1
    me = r["carnival"]["me"]
    assert me["charm"] == stall["charm"]
    assert me["charm_charges"] == 2
    assert me["score"] == 5
    # duplicate op: no second charge, no second stock loss
    dup = grounds.buy_stall(T, "ada", stall["id"], op_id="s1",
                            now=NOW)
    assert dup["duplicate"] is True
    assert stall["stock"] == stock - 1
    assert grounds.audit_conservation()["ok"]


def test_game_play_deterministic_and_conserved(grounds):
    pass_holder(grounds)
    game = edition(grounds)["games"][0]
    r = grounds.play_game(T, "ada", game["id"], "bold",
                          op_id="play1", now=NOW)
    assert r["ok"] and r["approach"] == "bold"
    assert_buttons(r)
    # replay from snapshot reproduces the same outcome
    clone = CarnivalGrounds.restore(grounds.snapshot())
    # (state already includes the play; a fresh grounds with
    # the same history must land identically)
    fresh = CarnivalGrounds()
    fresh.grant(T, "ada", 100_000, name="Ada", op_id="g0",
                now=NOW)
    fresh.view(T, "ada", now=NOW, cfg=CFG)
    pass_holder(fresh)
    r2 = fresh.play_game(T, "ada", game["id"], "bold",
                         op_id="play1", now=NOW)
    assert r2["won"] == r["won"]
    assert r2["prize"] == r["prize"]
    assert clone.audit_conservation()["ok"]
    assert grounds.audit_conservation()["ok"]
    # duplicate op never rerolls or recharges
    dup = grounds.play_game(T, "ada", game["id"], "bold",
                            op_id="play1", now=NOW)
    assert dup["duplicate"] is True
    assert grounds.audit_conservation()["ok"]


def test_approach_choice_bends_odds(grounds):
    pass_holder(grounds)
    game = edition(grounds)["games"][0]
    odds = {}
    for i, approach in enumerate(APPROACHES):
        r = grounds.play_game(T, "ada", game["id"], approach,
                              op_id=f"odds{i}", now=NOW)
        odds[approach] = r["win_bps"]
    # the keeper's rotating style bends odds by a 1400bps
    # swing between the approach that beats it and the one
    # that loses to it (mood drift between plays is tiny)
    style = grounds._keeper_style(edition(grounds), game)
    beats = {"bold": "steady", "steady": "clever",
             "clever": "bold"}
    beater = next(a for a in APPROACHES
                  if beats[a] == style)
    loser = beats[style]
    base = {"steady": 5200, "clever": 4500, "bold": 3400}
    swing = (odds[beater] - base[beater]) \
        - (odds[loser] - base[loser])
    assert swing >= 1300
    bad = grounds.play_game(T, "ada", game["id"], "sneaky",
                            op_id="odds-bad", now=NOW)
    assert not bad["ok"] and bad["reason"] == "bad_approach"


def test_anti_farm_caps(grounds):
    cfg = {"carnival": {**CFG["carnival"],
                        "max_plays_per_slot": 2,
                        "max_plays_per_game": 3,
                        "max_plays_per_edition": 4,
                        "max_earned_per_edition": 150}}
    g = CarnivalGrounds()
    g.grant(T, "ada", 100_000, name="Ada", op_id="g0", now=NOW)
    g.view(T, "ada", now=NOW, cfg=cfg)
    pass_holder(g)
    games = edition(g)["games"]
    for i in range(2):
        assert g.play_game(T, "ada", games[0]["id"], "steady",
                           op_id=f"f{i}", now=NOW)["ok"]
    capped = g.play_game(T, "ada", games[1]["id"], "steady",
                         op_id="f2", now=NOW)
    assert not capped["ok"]
    assert capped["reason"] == "anti_farm_cap"
    # earned cap binds prizes even across slots
    player = edition(g)["players"]["ada"]
    assert player["earned"] <= 150
    assert g.audit_conservation()["ok"]
    # tip cap
    show = edition(g)["shows"][0]
    tip = g.tip(T, "ada", show["id"], 999_999, op_id="tip1",
                now=NOW)
    assert not tip["ok"] and tip["reason"] == "tip_cap"


# ── stage: cheers and tips bend the slot ──────────────────────────

def test_cheer_once_and_bends_slot(grounds):
    pass_holder(grounds)
    pass_holder(grounds, "bola", "Bola")
    shows = [s for s in edition(grounds)["shows"]
             if s["slot"] == 0]
    target, rival = shows
    r = grounds.cheer(T, "ada", target["id"], op_id="c1",
                      now=NOW)
    assert r["ok"] and target["cheers"] == 1
    again = grounds.cheer(T, "ada", rival["id"], op_id="c2",
                          now=NOW)
    assert again["ok"] and again["duplicate_cheer"] is True
    assert rival["cheers"] == 0
    grounds.cheer(T, "bola", target["id"], op_id="c3", now=NOW)
    grounds.tip(T, "ada", target["id"], 500, op_id="t1",
                now=NOW)
    assert target["tips"] == 500
    score_before = edition(grounds)["players"]["ada"]["score"]
    out = grounds.advance(T, now=NOW + 2 * HOUR)
    assert out["ok"]
    assert target["resolved"] and rival["resolved"]
    # two cheers + a tip outweigh the seeded crowd band
    assert target["won_slot"] is True
    assert edition(grounds)["players"]["ada"]["score"] \
        == score_before + 15
    assert grounds.audit_conservation()["ok"]


def test_quest_completes_and_claims_once(grounds):
    pass_holder(grounds)
    ed = edition(grounds)
    early = grounds.quest(T, "ada", op_id="q0", now=NOW)
    assert early["ok"] and not early["quest"]["claimed"]
    for i in range(ed["quest"]["stalls"]):
        grounds.buy_stall(T, "ada", ed["stalls"][i]["id"],
                          op_id=f"qs{i}", now=NOW)
    for i in range(ed["quest"]["games"]):
        grounds.play_game(T, "ada", ed["games"][i]["id"],
                          "steady", op_id=f"qg{i}", now=NOW)
    for slot in range(ed["quest"]["cheers"]):
        show = next(s for s in ed["shows"]
                    if s["slot"] == ed["slot"])
        grounds.cheer(T, "ada", show["id"],
                      op_id=f"qc{slot}", now=NOW)
        if slot + 1 < ed["quest"]["cheers"]:
            grounds.advance(T, now=NOW + (slot + 1) * 2 * HOUR)
    pool_before = ed["pool"]
    done = grounds.quest(T, "ada", op_id="q1", now=NOW)
    assert done["quest"]["claimed"] is True
    assert done["quest"]["bonus_paid"] == min(
        ed["quest"]["bonus"], pool_before)
    assert ed["pool"] == pool_before - done["quest"][
        "bonus_paid"]
    again = grounds.quest(T, "ada", op_id="q2", now=NOW)
    assert "exactly once" in again["reply"]
    assert grounds.audit_conservation()["ok"]


# ── lifecycle: tick, finale, rest, next edition, learning ─────────

def test_full_lifecycle_and_finale_exact(grounds):
    pass_holder(grounds)
    pass_holder(grounds, "bola", "Bola")
    ed = edition(grounds)
    grounds.play_game(T, "ada", ed["games"][0]["id"], "bold",
                      op_id="L1", now=NOW)
    grounds.buy_stall(T, "bola", ed["stalls"][0]["id"],
                      op_id="L2", now=NOW)
    out = grounds.advance(T, now=NOW + 7 * HOUR)
    assert out["ok"] and "finale" in out["reply"]
    assert ed["status"] == "finished" and ed["pool"] == 0
    assert ed["encore"]
    assert ed["leaderboard"]
    assert grounds.audit_conservation()["ok"]
    # finale is exactly-once: advancing again pays nothing
    held = grounds.audit_conservation()["held"]
    grounds.advance(T, now=NOW + 7 * HOUR)
    assert grounds.audit_conservation()["held"] == held
    # after rest the next generated edition opens, new name
    nxt = grounds.view(T, "ada", now=NOW + 9 * HOUR, cfg=CFG)
    assert nxt["carnival"]["edition"] == 2
    assert nxt["carnival"]["name"] != ed["name"]
    assert grounds.audit_conservation()["ok"]
    board = grounds.board(T, "ada", now=NOW + 9 * HOUR)
    assert "hall_of_fame" not in board["reply"]
    assert board["hall_of_fame"]
    assert board["me"]["career"]["passes"] == 1


def test_learning_bends_next_edition(grounds):
    pass_holder(grounds)
    ed = edition(grounds)
    form = ed["games"][0]["form"]
    kind = ed["stalls"][0]["kind"]
    for i in range(6):
        grounds.play_game(T, "ada",
                          ed["games"][i % 2]["id"], "steady",
                          op_id=f"learn{i}", now=NOW)
    grounds.buy_stall(T, "ada", ed["stalls"][0]["id"],
                      op_id="learn-s", now=NOW)
    weights = learning_weights(
        grounds.state["tenants"][T]["learning"])
    assert weights["game_weights"][form] > 100
    assert weights["stall_weights"][kind] > 100
    # exploration floor: unplayed forms keep weight
    assert min(weights["game_weights"].values()) >= 100
    grounds.advance(T, now=NOW + 7 * HOUR)
    learn = grounds.state["tenants"][T]["learning"]
    assert learn["editions_learned"] == 1
    assert -400 <= learn["difficulty_bps"] <= 900
    nxt = grounds.view(T, "ada", now=NOW + 9 * HOUR, cfg=CFG)
    # the snapshot used is printed in the edition spec
    assert nxt["carnival"]["learning"]["game_weights"][form] \
        > 100


def test_difficulty_drifts_toward_target():
    learn = {"games": {}, "stalls": {}, "acts": {},
             "difficulty_bps": 5_000}
    assert learning_weights(learn)["difficulty_bps"] == 900
    learn["difficulty_bps"] = -5_000
    assert learning_weights(learn)["difficulty_bps"] == -400


def test_cancel_refunds_and_admin_gate(grounds):
    pass_holder(grounds)
    pass_holder(grounds, "bola", "Bola")
    denied = grounds.cancel(T, role="member", member="ada",
                            op_id="cx0", now=NOW)
    assert not denied["ok"]
    assert denied["reason"] == "admin_only"
    wallet_before = grounds.balance(T, "ada")["wallet"]
    out = grounds.cancel(T, role="admin", member="ada",
                         op_id="cx1", now=NOW)
    assert out["ok"] and out["refunded"] == 600
    assert grounds.balance(T, "ada")["wallet"] \
        == wallet_before + 300
    assert edition(grounds)["status"] == "cancelled"
    assert grounds.audit_conservation()["ok"]
    forced = grounds.advance(T, now=NOW, force=True,
                             role="member", member="ada")
    assert not forced["ok"]
    assert forced["reason"] == "admin_only"


def test_force_advance_admin(grounds):
    pass_holder(grounds)
    out = grounds.advance(T, now=NOW, force=True, role="owner",
                          member="ada", op_id="force1")
    assert out["ok"]
    assert edition(grounds)["slot"] == 1


# ── tenancy, names, dispatch, surfaces ────────────────────────────

def test_tenant_isolation(grounds):
    grounds.grant(T2, "ada", 50_000, name="Ada", op_id="g9",
                  now=NOW)
    view2 = grounds.view(T2, "ada", now=NOW, cfg=CFG)
    assert view2["carnival"]["fingerprint"] != \
        edition(grounds)["fingerprint"]
    pass_holder(grounds)
    # a pass in one tenant is not a pass in the other
    stall2 = edition(grounds, T2)["stalls"][0]
    r = grounds.buy_stall(T2, "ada", stall2["id"], op_id="iso1",
                          now=NOW)
    assert not r["ok"] and r["reason"] == "pass_required"
    assert grounds.audit_conservation()["ok"]


def test_no_phone_numbers_or_member_keys(grounds):
    grounds.grant(T, PHONE, 100_000, name=f"Zuri {PHONE}",
                  op_id="gp1", now=NOW)
    r = grounds.buy_pass(T, PHONE, name=f"Zuri {PHONE}",
                         op_id="pp1", now=NOW)
    blob = json.dumps(r)
    assert PHONE not in blob
    assert "2348012345678" not in blob
    board = grounds.board(T, PHONE, now=NOW)
    assert PHONE not in json.dumps(board)
    assert "Zuri" in board["reply"] or board["me"]["name"]


def test_dispatch_verbs_buttons_and_numbered(grounds):
    r = grounds.dispatch(T, "ada", "arena_carnival_pass",
                         op_id="d1", now=NOW, name="Ada")
    assert r["ok"]
    stalls = grounds.dispatch(T, "ada", "arena:carnival_stalls",
                              now=NOW)
    assert stalls["ok"] and stalls["actions"]
    # numbered pick against the live session buys the stall
    pick = grounds.dispatch(T, "ada", "1", op_id="d2", now=NOW)
    assert pick["ok"], pick["reply"]
    games = grounds.dispatch(T, "ada", "games", now=NOW)
    game_action = games["actions"][0]["id"]
    approach = grounds.dispatch(
        T, "ada", f"arena:{game_action}", now=NOW)
    assert approach["ok"]
    play_action = approach["actions"][0]["id"]
    played = grounds.dispatch(T, "ada", f"arena:{play_action}",
                              op_id="d3", now=NOW)
    assert played["ok"] and "stake" in played["reply"]
    shows = grounds.dispatch(T, "ada", "shows", now=NOW)
    cheer_action = shows["actions"][0]["id"]
    cheered = grounds.dispatch(T, "ada", cheer_action,
                               op_id="d4", now=NOW)
    assert cheered["ok"]
    bad = grounds.dispatch(T, "ada", "dance", now=NOW)
    assert not bad["ok"] and bad["reason"] == "bad_verb"
    assert_buttons(bad)
    assert grounds.audit_conservation()["ok"]


def test_every_reply_has_buttons(grounds):
    pass_holder(grounds)
    ed = edition(grounds)
    replies = [
        grounds.view(T, "ada", now=NOW),
        grounds.stalls(T, "ada", now=NOW),
        grounds.games(T, "ada", now=NOW),
        grounds.shows(T, "ada", now=NOW),
        grounds.board(T, "ada", now=NOW),
        grounds.quest(T, "ada", op_id="bq", now=NOW),
        grounds.advance(T, now=NOW),
        grounds.buy_stall(T, "ada", "nope", op_id="bb",
                          now=NOW),
    ]
    for r in replies:
        assert_buttons(r)
        assert r["plain"] == r["reply"]
        assert r["alt_text"]
    assert ed["status"] == "open"


def test_snapshot_restore_round_trip(grounds):
    pass_holder(grounds)
    clone = CarnivalGrounds.restore(
        json.loads(json.dumps(grounds.snapshot())))
    assert clone.audit_conservation()["ok"]
    assert edition(clone)["name"] == edition(grounds)["name"]
    r = clone.play_game(T, "ada",
                        edition(clone)["games"][0]["id"],
                        "clever", op_id="snap1", now=NOW)
    assert r["ok"]
    assert clone.audit_conservation()["ok"]


def test_department_brief_and_hooks(grounds):
    pass_holder(grounds)
    brief = grounds.department_brief(T)
    assert brief["active"] is True
    assert brief["department"] == "carnival"
    assert brief["pool"] == edition(grounds)["pool"]
    assert grounds.department_brief("nowhere")["active"] \
        is False


def test_integrator_surface():
    assert len(CARNIVAL_COMMAND_INTENTS) == 8
    assert declared_carnival_commands()[0]["name"] == \
        "arena_carnival"
    assert len(catalog_entries()) == 8
    assert len(control_entries()) == 8
    assert len(parity_cells()) == 32
    bundle = carnival_integrator_bundle()
    assert bundle["grounds_factory"] is CarnivalGrounds
    audit = audit_carnival()
    assert audit["conservation"]["ok"]
    assert audit["ids_ok"]
    assert "learning" in audit["surfaces"]


# ── bound canonical ledger (fake economy, real interface) ─────────

class FakeEconomy:
    """The GroupEconomy surface carnival binds to, with op-id
    dedupe exactly like the canonical ledger."""

    def __init__(self):
        self.balances = {}
        self.ops = set()
        self.moves = []

    def balance(self, tenant, member):
        return self.balances.get((tenant, member), 0)

    def treasury_balance(self, tenant):
        return self.balance(tenant, "")

    def is_verified(self, tenant, member):
        return True

    def verify_member(self, tenant, member):
        pass

    def is_pseudo_member(self, member):
        return ":" in str(member)

    def award(self, tenant, member, amount, reason, ref=None,
              now=None, op_id=None):
        if op_id in self.ops:
            return {"duplicate": True}
        self.ops.add(op_id)
        self.balances[(tenant, member)] = \
            self.balance(tenant, member) + amount
        return {"ok": True}

    def _move(self, tenant, src, dst, amount, kind, reason,
              now=None, op_id=None):
        if op_id in self.ops:
            return True
        if self.balance(tenant, src) < amount:
            return False
        self.ops.add(op_id)
        self.moves.append((src, dst, amount, op_id))
        self.balances[(tenant, src)] = \
            self.balance(tenant, src) - amount
        self.balances[(tenant, dst)] = \
            self.balance(tenant, dst) + amount
        return True


def test_bound_economy_legs_exactly_once():
    eco = FakeEconomy()
    eco.balances[(T, "")] = 50_000      # treasury funds seed
    eco.balances[(T, "ada")] = 100_000
    g = CarnivalGrounds(economy=eco)
    view = g.view(T, "ada", now=NOW, cfg=CFG)
    assert view["ok"]
    assert eco.balance(T, "carnival:escrow") == 8_000
    assert view["legs"] and view["legs"][0]["fake"] is False
    assert view["legs"][0]["op_id"].startswith(
        "arena:carnival:")
    r = g.buy_pass(T, "ada", name="Ada", op_id="bp1", now=NOW)
    assert r["ok"]
    assert eco.balance(T, "carnival:escrow") == 8_300
    ed = edition(g)
    played = g.play_game(T, "ada", ed["games"][0]["id"],
                         "steady", op_id="bp2", now=NOW)
    assert played["ok"]
    assert eco.balance(T, "carnival:escrow") == ed["pool"]
    assert g.audit_conservation()["ok"]
    assert g.audit_conservation()["bound"] is True
    # rebinding to another economy is refused loudly
    with pytest.raises(CarnivalError):
        g.bind_economy(FakeEconomy())
    # bound grant rides the earn leg, never a fake mint
    granted = g.grant(T, "bola", 500, name="Bola", op_id="bg1",
                      now=NOW)
    assert granted["fake"] is False
    assert eco.balance(T, "bola") == 500
