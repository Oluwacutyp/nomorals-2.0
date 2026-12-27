"""Wave 48 Empire surpass batch: work/tax/transport/garage/
promotion/quest buttons, global land sold-out/restock/auction,
bulk shortfall math, collect/paytax/deposit, hidden world-first,
fake Paystack pass checkout + numbered fallback, bunker/rob/gun/
diamonds, council/jail/decree/bail/pardon, safe billions,
rentinfo/monopoly/pass/daytime.  Tenant isolation, exactly-once,
conserved money, no phone numbers.  No network, fake payment."""
from datetime import datetime, timezone

import pytest

from nomorals.arena.empire import (
    EmpireError,
    EmpireWorld,
    audit_empire,
    bulk_quote,
    catalog_entries,
    control_entries,
    empire_integrator_bundle,
    format_big,
    parity_cells,
)

T, T2 = "whatsapp:arena-a", "telegram:arena-b"
DAY = datetime(2026, 1, 5, 12, tzinfo=timezone.utc).timestamp()
NIGHT = datetime(2026, 1, 5, 23, tzinfo=timezone.utc).timestamp()
PHONE = "+2348012345678"


@pytest.fixture()
def world():
    w = EmpireWorld()
    w.grant(T, "ada", 5_000_000, name="Ada", op_id="g1", now=DAY)
    w.grant(T, "bola", 5_000_000, name="Bola", op_id="g2", now=DAY)
    return w


def assert_buttons(r):
    assert r["whatsapp"]["kind"] in ("buttons", "list")
    assert r["telegram"]["keyboard"]
    assert "1." in r["numbered"]
    for cb_row in r["telegram"]["keyboard"]:
        for btn in cb_row:
            assert len(btn["callback_data"].encode()) <= 64


def test_work_tax_promotion_quest_buttons(world):
    r = world.work(T, "ada", op_id="w1", now=DAY)
    assert r["ok"] and r["wage"] > r["tax"] >= 0
    assert_buttons(r)
    dup = world.work(T, "ada", op_id="w1", now=DAY)
    assert dup["duplicate"] is True
    assert world.balance(T, "ada")["wallet"] == r["wallet"]
    night = world.work(T, "ada", op_id="w2", now=NIGHT)
    assert not night["ok"] and night["phase"] == "night"
    paid = world.paytax(T, "ada", op_id="t1", now=DAY)
    assert paid["ok"] and paid["tax_due"] == 0
    assert world.paytax(T, "ada", op_id="t1", now=DAY)["duplicate"]
    promo = world.promotion(T, "ada", op_id="p1", now=DAY)
    assert not promo["ok"] and promo["shortfall"] > 0
    q = world.quest(T, "ada", op_id="q1", now=DAY)
    assert q["ok"] and q["quest"]["target"] >= 2
    assert_buttons(q)
    assert world.audit_conservation()["ok"]


def test_transport_garage_collect_deposit(world):
    g = world.garage_buy(T, "ada", "bus", op_id="gb1", now=DAY)
    assert g["ok"]
    assert_buttons(g)
    ride = world.transport_ride(T, "bola", op_id="r1", now=DAY)
    assert ride["ok"] and ride["fare"] > 0
    assert world.balance(T, "ada")["pending"] > 0
    c = world.collect(T, "ada", op_id="c1", now=DAY)
    assert c["ok"] and c["collected"] > 0
    assert world.collect(T, "ada", op_id="c1", now=DAY)["duplicate"]
    d = world.deposit(T, "ada", 10_000, to="bank", op_id="d1",
                      now=DAY)
    assert d["ok"] and d["balance"] == 10_000
    short = world.deposit(T, "ada", 10**12, op_id="d2", now=DAY)
    assert not short["ok"] and short["shortfall"] > 0
    assert world.audit_conservation()["ok"]


def test_global_land_soldout_restock_auction(world):
    # Drain a small district globally from tenant A...
    world.grant(T, "ada", 50_000_000, op_id="gx", now=DAY)
    r = world.land_buy(T, "ada", "abuja_central", qty=6, bulk=True,
                       op_id="lb1", now=DAY)
    assert r["ok"] and r["bought"] == 6 and r["available"] == 0
    # ...tenant B sees the same global sold-out.
    world.grant(T2, "chidi", 50_000_000, name="Chidi", op_id="g3",
                now=DAY)
    board = world.land_board(T2, now=DAY)
    row = [x for x in board["districts"]
           if x["district"] == "abuja_central"][0]
    assert row["sold_out"] is True
    sold = world.land_buy(T2, "chidi", "abuja_central", op_id="lb2",
                          now=DAY)
    assert not sold["ok"] and sold["sold_out"]
    assert sold["restock_at"] > DAY
    # Restock wave lands after the timer.
    later = sold["restock_at"] + 1
    board2 = world.land_board(T2, now=later)
    row2 = [x for x in board2["districts"]
            if x["district"] == "abuja_central"][0]
    assert row2["available"] > 0 and not row2["sold_out"]
    # Auction with escrow refund + exactly-once settle.
    a = world.auction_open(T, "ada", "lekki", op_id="ao1", now=DAY,
                           duration=60)
    aid = a["auction_id"]
    world.auction_bid(T, "bola", aid, 200_000, op_id="ab1", now=DAY)
    bola_after = world.balance(T, "bola")["wallet"]
    world.auction_bid(T2, "chidi", aid, 250_000, op_id="ab2",
                      now=DAY)
    assert world.balance(T, "bola")["wallet"] == bola_after + 200_000
    low = world.auction_bid(T, "bola", aid, 100, op_id="ab3",
                            now=DAY)
    assert not low["ok"] and low["shortfall"] > 0
    s = world.auction_settle(T, aid, op_id="as1", now=DAY + 61)
    assert s["ok"] and s["winner"] == "Chidi"
    again = world.auction_settle(T, aid, op_id="as2", now=DAY + 62)
    assert again["ok"] and again["duplicate_settle"]
    assert world.audit_conservation()["ok"]


def test_bulk_shortfall_math_and_build(world):
    q = bulk_quote(unit_price=1000, qty=100, balance=50_000,
                   materials={"cement": 150, "steel": 500},
                   per_unit_materials={"cement": 2, "steel": 1})
    assert q["discount_bps"] == 1500
    assert q["effective_unit"] == 850 and q["total"] == 85_000
    assert q["money_shortfall"] == 35_000
    assert q["material_shortfall"] == {"cement": 50}
    assert q["affordable_qty"] == 58  # 50000//850, cement allows 75
    assert not q["can_afford_all"]
    with pytest.raises(EmpireError):
        bulk_quote(unit_price=1, qty=0, balance=0)
    # Build: shortfall refusal, then partial execution.
    t = world._tenant(T)
    m = world._member(t, "ada")
    m["materials"] = {"cement": 10, "steel": 10}
    refuse = world.bulk_build(T, "ada", 100, op_id="bb1")
    assert not refuse["ok"]
    assert refuse["quote"]["material_shortfall"]["cement"] == 190
    part = world.bulk_build(T, "ada", 100, partial=True, op_id="bb2")
    assert part["ok"] and part["built"] == 5
    assert m["materials"] == {"cement": 0, "steel": 5}
    assert world.audit_conservation()["ok"]


def test_hidden_objective_world_first(world):
    status = world.hidden_status(T)
    assert status["revealed"] is False
    assert "objective" not in status  # truly hidden
    # Drive every counter past any target; first claim wins once.
    t = world._tenant(T)
    h = t["hidden"]
    m = world._member(t, "ada")
    m["counters"][h["counter"]] = h["target"] - 1
    # Trigger via the real action for that counter where possible,
    # else the bump seam the actions themselves use.
    r = world._bump(t, m, h["counter"], DAY, T)
    assert r and r["world_first"] and r["prize"] == 25_000
    assert world.hidden_status(T)["revealed"] is True
    assert world.hidden_status(T)["world_first"]["name"] == "Ada"
    m2 = world._member(t, "bola")
    m2["counters"][h["counter"]] = h["target"] + 5
    assert world._bump(t, m2, h["counter"], DAY, T) is None
    assert world.audit_conservation()["ok"]


def test_pass_fake_paystack_numbered_fallback(world):
    co = world.pass_checkout(T, "ada", "gold", op_id="pc1", now=DAY)
    assert co["ok"] and co["mode"] == "fake"
    assert co["provider"] == "paystack"
    assert "FAKE" in co["reply"] and "1." in co["numbered"]
    assert_buttons(co)
    # Numbered fallback "1" pays (fake); replay is idempotent.
    paid = world.pass_confirm(T, co["ref"], member="ada", reply="1", op_id="pf1",
                              now=DAY)
    assert paid["ok"] and paid["status"] == "paid"
    assert world.balance(T, "ada")["pass"] == "gold"
    replay = world.pass_confirm(T, co["ref"], member="ada", reply="1", op_id="pf2",
                                now=DAY)
    assert replay["duplicate_confirm"] is True
    # Numbered "2" cancels a fresh checkout.
    co2 = world.pass_checkout(T, "bola", "silver", op_id="pc2",
                              now=DAY)
    cancelled = world.pass_confirm(T, co2["ref"], member="bola", reply="2",
                                   op_id="pf3", now=DAY)
    assert cancelled["status"] == "cancelled"
    assert world.balance(T, "bola")["pass"] == "free"
    with pytest.raises(EmpireError):
        world.pass_checkout(T, "ada", "free", op_id="pc3", now=DAY)


def test_bunker_rob_gun_diamonds(world):
    world.grant_diamonds(T, "bola", 90, op_id="gd1")
    stash = world.bunker_stash(T, "bola", 60, op_id="bs1")
    assert stash["bunker_diamonds"] == 60 and stash["diamonds"] == 30
    gun = world.buy_gun(T, "ada", "rifle", op_id="bg1")
    assert gun["ok"]
    day_rob = world.rob(T, "ada", "bola", op_id="rob0", now=DAY)
    assert not day_rob["ok"]  # daytime gate
    before_bunker = world.balance(T, "bola")["bunker_diamonds"]
    total_dia = (world.balance(T, "ada")["diamonds"]
                 + world.balance(T, "bola")["diamonds"]
                 + before_bunker)
    r = world.rob(T, "ada", "bola", op_id="rob1", now=NIGHT)
    after = (world.balance(T, "ada")["diamonds"]
             + world.balance(T, "bola")["diamonds"]
             + world.balance(T, "bola")["bunker_diamonds"])
    assert after == total_dia  # diamonds conserved either way
    assert world.balance(T, "bola")["bunker_diamonds"] == before_bunker
    if r["ok"]:
        assert r["diamonds"] == 10  # a third of loose 30
    back = world.bunker_stash(T, "bola", -60, op_id="bs2")
    assert back["bunker_diamonds"] == 0
    assert world.audit_conservation()["ok"]


def test_council_jail_decree_bail_pardon(world):
    world.council_appoint(T, "ada", name="Ada", op_id="ca1")
    world.council_appoint(T, "bola", name="Bola", op_id="ca2")
    outsider = world.decree_propose(T, "mallam", "tax_rate", 500,
                                    op_id="dp0")
    assert not outsider["ok"]
    dec = world.decree_propose(T, "ada", "tax_rate", 500, op_id="dp1")
    vote = world.decree_vote(T, "bola", dec["decree_id"], op_id="dv1",
                             now=DAY)
    assert vote["enacted"] is True
    assert world._tenant(T)["tax_rate_bps"] == 500
    j = world.jail(T, "ada", "bola", hours=12, op_id="j1", now=DAY)
    assert j["ok"] and j["bail"] > 0
    blocked = world.work(T, "bola", op_id="wj", now=DAY)
    assert not blocked["ok"]
    b = world.bail(T, "ada", "bola", op_id="b1", now=DAY)
    assert b["ok"] and b["paid"] == j["bail"]
    assert world.work(T, "bola", op_id="wj2", now=DAY)["ok"]
    world.jail(T, "ada", "bola", hours=12, op_id="j2", now=DAY)
    p = world.pardon(T, "ada", "bola", op_id="pd1", now=DAY)
    assert p["ok"]
    assert world.balance(T, "bola")["tax_due"] == 0
    assert world.audit_conservation()["ok"]


def test_safe_billions_exact(world):
    # Vault fold: safe is a plain alias for the uncapped
    # Personal Vault (bank); upgrade explains, charges nothing.
    assert format_big(2_500_000_000) == "2.50B (2,500,000,000)"
    world.grant(T, "ada", 3_000_000_000, op_id="big1", now=DAY)
    up = world.safe_upgrade(T, "ada", op_id="su1")
    assert up["ok"] and up["charged"] == 0
    d = world.deposit(T, "ada", 2_500_000_000, to="safe", op_id="sd2",
                      now=DAY)
    assert d["ok"] and d["balance"] == 2_500_000_000
    assert d["bank"] == d["vault"] == 2_500_000_000
    assert d["safe"] == d["locked"] == d["bank"]
    assert isinstance(d["balance"], int)
    assert world.balance(T, "ada")["vault_fmt"].startswith("2.50B")
    assert world.audit_conservation()["ok"]


def test_rentinfo_district_hold_pass_daytime(world):
    world.grant(T, "ada", 20_000_000, op_id="gx2", now=DAY)
    # District hold: own >= 1/3 of surulere (16 plots -> 5).
    world.land_buy(T, "ada", "surulere", qty=5, bulk=True,
                   op_id="lb9", now=DAY)
    co = world.pass_checkout(T, "ada", "diamond", op_id="pc9",
                             now=DAY)
    world.pass_confirm(T, co["ref"], member="ada", reply="1", op_id="pf9", now=DAY)
    info = world.rentinfo(T, "ada", now=DAY + 2 * 86400)
    assert info["rows"] and info["total_net"] > 0
    row = info["rows"][0]
    assert row["district_hold"] is True and row["district_hold_bonus"] > 0
    assert row["pass_bonus"] > 0 and row["tax"] > 0
    assert row["net"] == row["gross"] - row["tax"] - row["upkeep"]
    assert "district hold" in info["reply"]
    night = world.rentinfo(T, "ada", now=NIGHT + 2 * 86400)
    assert night["phase"] == "night"
    c = world.collect(T, "ada", op_id="rc1", now=DAY + 2 * 86400)
    assert c["rent"] == info["total_net"]
    assert world.audit_conservation()["ok"]


def test_tenant_isolation_privacy_dispatch(world):
    world.grant(T2, "ada", 777, name=PHONE, op_id="g9", now=DAY)
    assert world.balance(T2, "ada")["wallet"] == 777
    assert world.balance(T, "ada")["wallet"] != 777
    assert PHONE not in world.balance(T2, "ada")["name"]
    r = world.dispatch(T, "ada", "arena:empire_work", op_id="dx1",
                       now=DAY)
    assert r["ok"]
    numbered = world.dispatch(T, "ada", "1", op_id="dx2", now=DAY)
    assert numbered["ok"]  # numbered fallback -> work
    unknown = world.dispatch(T, "ada", "nope", now=DAY)
    assert not unknown["ok"]
    for reply in (r["reply"], numbered["reply"]):
        assert PHONE not in reply and "2348012" not in reply
    assert world.audit_conservation()["ok"]


def test_integrator_surface(world):
    assert len(catalog_entries()) == len(control_entries()) == 23
    cells = parity_cells()
    assert {c["surface"] for c in cells} == {
        "wa-whatsmeow", "wa-cloud", "telegram", "numbered"}
    assert all(c["status"] == "works" for c in cells
               if c["surface"] == "numbered")
    bundle = empire_integrator_bundle()
    assert bundle["fake_payment"] is True
    audit = audit_empire(world)
    assert audit["conservation"]["ok"] and audit["fake_payment"]
    for surface in ("land", "auction", "hidden", "bunker",
                    "council", "rentinfo", "district_hold", "daytime"):
        assert surface in audit["surfaces"]
