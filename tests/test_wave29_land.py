"""Wave 29 land department: districts/plots/buildings/rent/
blackmarket, standalone.  Isolated tmp stores, fake money only
through the real GroupEconomy ledger in tmp; no network."""
from __future__ import annotations

import pytest

from nomorals.arena.config import PRESETS
from nomorals.arena.land import (
    BUILDINGS,
    DISTRICT_PRESETS,
    LAND_COMMANDS,
    LandOffice,
    build_land_menu,
    catalog_entries,
    dispatch_land,
    dispatch_land_action,
    land_menu,
    parse_land_reply,
    seeded_market_index,
)
from nomorals.community.group_economy import GroupEconomy

DAY = 1767225600.0  # 2026-01-01 00:00 UTC
T = "whatsapp:120363000000000000@g.us"
T2 = "telegram:-1002003004005"


@pytest.fixture()
def office(tmp_path):
    economy = GroupEconomy(tmp_path / "econ")
    return LandOffice(economy, data_dir=tmp_path / "arena")


def fund(office, member="ada", amount=2_000_000, tenant=T):
    office.economy.verify_member(tenant, member)
    office.economy.wager_credit(
        tenant, member, amount, "seed", now=DAY,
        op_id=f"seed:{tenant}:{member}")
    return office.economy.balance(tenant, member)


def tiny_districts(office, plots=3, zones=None):
    """One small district so scarcity/sold-out is reachable."""
    result = office.configure(
        T, "boss", "group_owner",
        {"land": {"districts": [{
            "name": "Testville", "tier": "frontier",
            "plots": plots,
            "zones": zones or ["residential", "commercial",
                               "industrial", "nightlife"]}]}},
        now=DAY, op_id="cfg-tiny")
    assert result["ok"], result
    return result


# ── global presets, multi-tenant ────────────────────────────────

def test_every_arena_preset_has_global_districts(office):
    fund(office)
    for preset in PRESETS:
        result = office.configure(
            T, "boss", "group_admin", {"preset": preset},
            now=DAY, op_id=f"preset:{preset}")
        assert result["ok"], (preset, result)
        names = [d["name"] for d in result["districts"]]
        expected = [d["name"]
                    for d in DISTRICT_PRESETS[preset]]
        assert names == expected, preset
    # not Nigeria-only: a London tenant lives in London districts
    # with GBP display over the same sparks ledger
    office.configure(T, "boss", "group_admin",
                     {"preset": "london"}, now=DAY, op_id="p:lon")
    result = office.districts(T, now=DAY)
    assert result["currency"]["code"] == "GBP"
    assert result["districts"][0]["name"] == "Westminster"
    assert "£" in result["districts"][0]["display_price_from"]


def test_tenant_isolation_and_seeded_maps(office, tmp_path):
    fund(office)
    fund(office, tenant=T2)
    a = office.plots(T, "outskirts", now=DAY)["plots"]
    b = office.plots(T2, "outskirts", now=DAY)["plots"]
    assert a != b  # different tenant, different seeded map
    # same tenant from a fresh office object: identical map/prices
    other = LandOffice(office.economy,
                       data_dir=tmp_path / "arena")
    assert other.plots(T, "outskirts", now=DAY)["plots"] == a
    bought = office.buy_plot(T, "ada", "outskirts", 1, now=DAY,
                             op_id="iso-1")
    assert bought["ok"]
    # the other tenant's district is untouched
    rows = {d["id"]: d
            for d in office.districts(T2, now=DAY)["districts"]}
    assert rows["outskirts"]["available"] == 40
    assert office.myplots(T2, "ada", now=DAY)["count"] == 0


def test_renamed_regions_generate_districts(office):
    result = office.configure(
        T, "boss", "group_owner",
        {"preset": "london",
         "regions": ["Alpha Ward", "Beta Ward"]},
        now=DAY, op_id="cfg-regions")
    assert result["ok"]
    assert [d["name"] for d in result["districts"]] == \
        ["Alpha Ward", "Beta Ward"]


def test_market_index_seeded_bounded_and_moves():
    a = seeded_market_index(T, "outskirts", "2026-01-01")
    assert a == seeded_market_index(T, "outskirts", "2026-01-01")
    values = {seeded_market_index(T, "outskirts",
                                  f"2026-01-{d:02d}")
              for d in range(1, 29)}
    assert len(values) > 10
    assert all(0.65 <= v <= 1.6 for v in values)
    assert seeded_market_index(T2, "outskirts",
                               "2026-01-01") != a


# ── scarcity, sold out, stamp duty, exactly once ────────────────

def test_buy_stamp_duty_treasury_and_exactly_once(office):
    fund(office)
    quote = office.quote_buy(T, "ada", "outskirts", 2, now=DAY)
    assert quote["ok"] and quote["count"] == 2
    assert quote["stamp_duty"] == sum(
        int(p["price"] * 2 // 100) for p in quote["plots"])
    assert quote["total"] == quote["subtotal"] \
        + quote["stamp_duty"]
    before = office.economy.balance(T, "ada")
    treasury_before = office.economy.treasury_balance(T)
    bought = office.buy_plot(T, "ada", "outskirts", 2, now=DAY,
                             op_id="buy-1")
    assert bought["ok"] and bought["total"] == quote["total"]
    assert office.economy.balance(T, "ada") == \
        before - quote["total"]
    assert office.economy.treasury_balance(T) == \
        treasury_before + quote["total"]
    replay = office.buy_plot(T, "ada", "outskirts", 2, now=DAY,
                             op_id="buy-1")
    assert replay["duplicate"] is True
    assert office.economy.balance(T, "ada") == \
        before - quote["total"]
    assert office.myplots(T, "ada", now=DAY)["count"] == 2


def test_scarcity_escalates_and_sold_out_refuses(office):
    fund(office)
    tiny_districts(office, plots=3)
    first = office.quote_buy(T, "ada", "testville", 1, now=DAY)
    bought = office.buy_plot(T, "ada", "testville", "all",
                             now=DAY, op_id="buy-all")
    assert bought["ok"] and bought["count"] == 3
    # sequential scarcity: later picks in the same bulk cost more
    # per unit of plot quality than the first pick did
    rows = office.districts(T, now=DAY)["districts"]
    assert rows[0]["sold_out"] is True
    assert rows[0]["available"] == 0
    assert rows[0]["scarcity_mult"] > 1.0
    assert rows[0]["price_from"] is None
    refused = office.buy_plot(T, "ada", "testville", 1, now=DAY,
                              op_id="buy-late")
    assert refused["ok"] is False
    assert refused["reason"] == "sold_out"
    assert first["plots"][0]["price"] < bought["subtotal"]
    # admin releases a new phase and the district reopens
    released = office.release_plots(
        T, "boss", "group_owner", "testville", 2, now=DAY,
        op_id="release-1")
    assert released["ok"]
    assert released["district"]["available"] == 2
    assert released["district"]["sold_out"] is False


def test_bulk_atomic_and_all_affordable(office):
    fund(office, amount=1500)
    tiny_districts(office, plots=5)
    # exact bulk that cannot be afforded: nothing moves
    refused = office.buy_plot(T, "ada", "testville", 5, now=DAY,
                              op_id="bulk-5")
    assert refused["ok"] is False
    assert refused["reason"] == "funds"
    assert office.myplots(T, "ada", now=DAY)["count"] == 0
    assert office.economy.balance(T, "ada") == 1500
    # all_affordable buys a deterministic affordable subset
    bought = office.buy_plot(T, "ada", "testville",
                             "all_affordable", now=DAY,
                             op_id="bulk-afford")
    assert bought["ok"] and 1 <= bought["count"] < 5
    assert office.economy.balance(T, "ada") == \
        1500 - bought["total"]


def test_specific_plot_and_sold_plot_refusal(office):
    fund(office)
    fund(office, member="bola")
    plots = office.plots(T, "uptown", now=DAY)["plots"]
    target = plots[0]["plot_id"]
    bought = office.buy_plot(T, "ada", target, now=DAY,
                             op_id="specific-1")
    assert bought["ok"]
    assert bought["bought"][0]["plot_id"] == target
    refused = office.buy_plot(T, "bola", target, now=DAY,
                              op_id="specific-2")
    assert refused["ok"] is False
    assert refused["reason"] == "sold"


def test_clean_money_hook(office):
    fund(office)
    office.clean_balance_hook = lambda tenant, member: 10
    refused = office.buy_plot(T, "ada", "outskirts", 1, now=DAY,
                              op_id="clean-1")
    assert refused["ok"] is False
    assert refused["reason"] == "dirty_money"
    assert office.myplots(T, "ada", now=DAY)["count"] == 0


def test_plot_cap_is_opt_in(office):
    fund(office)
    office.configure(T, "boss", "group_owner",
                     {"land": {"per_member_plot_cap": 2}},
                     now=DAY, op_id="cfg-cap")
    refused = office.buy_plot(T, "ada", "outskirts", 3, now=DAY,
                              op_id="cap-1")
    assert refused["reason"] == "plot_cap"
    assert office.buy_plot(T, "ada", "outskirts", 2, now=DAY,
                           op_id="cap-2")["ok"]


# ── buildings ───────────────────────────────────────────────────

def test_all_eight_buildings_buildable(office):
    fund(office, amount=5_000_000)
    assert [b["id"] for b in BUILDINGS] == [
        "bungalow", "duplex", "mansion", "gemmine", "oilrig",
        "safehouse", "nightclub", "hotel"]
    # mixed-zone district allows every zone
    office.buy_plot(T, "ada", "old-town", 8, now=DAY,
                    op_id="buy-8")
    for building in BUILDINGS:
        result = office.build(T, "ada", building["id"], now=DAY,
                              op_id=f"build:{building['id']}")
        assert result["ok"], (building["id"], result)
    mine = office.myplots(T, "ada", now=DAY)
    assert {p["building"] for p in mine["plots"]} == \
        {b["id"] for b in BUILDINGS}
    assert mine["prestige"] > 0
    assert mine["rent_per_day_est"] > 0


def test_zoning_refusal_and_permit_bypass(office):
    fund(office)
    # uptown is residential-only in the global preset
    office.buy_plot(T, "ada", "uptown", 1, now=DAY, op_id="z-1")
    refused = office.build(T, "ada", "oilrig", now=DAY,
                           op_id="z-2")
    assert refused["ok"] is False
    assert refused["reason"] == "zoning"
    board = office.blackmarket(T, "ada", now=DAY)
    permit = next(o for o in board["offers"]
                  if o["kind"] == "permit")
    bought = office.blackmarket_buy(T, "ada", permit["offer_id"],
                                    now=DAY, op_id="z-3")
    assert bought["ok"] and bought["permits"] == 1
    built = office.build(T, "ada", "oilrig", use_permit=True,
                         now=DAY, op_id="z-4")
    assert built["ok"] and built["permits_used"] == 1
    assert office.myplots(T, "ada", now=DAY)["permits"] == 0


def test_build_all_best_effort_with_named_skips(office):
    fund(office, amount=30_000)
    office.buy_plot(T, "ada", "outskirts", 4, now=DAY,
                    op_id="ba-buy")
    # oilrig costs 12000: balance covers some, not all
    result = office.build_all(T, "ada", "oilrig", now=DAY,
                              op_id="ba-build")
    assert result["ok"] and result["count"] >= 1
    assert result["count"] < 4
    assert any(s["reason"] == "funds"
               for s in result["skipped"])
    replay = office.build_all(T, "ada", "oilrig", now=DAY,
                              op_id="ba-build")
    assert replay["duplicate"] is True
    assert office.myplots(T, "ada", now=DAY)["count"] == 4


def test_upgrade_levels_and_demolish(office):
    fund(office)
    office.buy_plot(T, "ada", "uptown", 1, now=DAY, op_id="u-1")
    plot = office.myplots(T, "ada", now=DAY)["plots"][0]
    first = office.build(T, "ada", "bungalow", plot["plot_id"],
                         now=DAY, op_id="u-2")
    assert first["built"][0]["level"] == 1
    second = office.build(T, "ada", "bungalow", plot["plot_id"],
                          now=DAY, op_id="u-3")
    assert second["built"][0]["level"] == 2
    assert second["total"] == 1200  # level-2 cost = 1x base
    occupied = office.build(T, "ada", "duplex", plot["plot_id"],
                            now=DAY, op_id="u-4")
    assert occupied["reason"] == "occupied"
    demolished = office.demolish(T, "ada", plot["plot_id"],
                                 now=DAY, op_id="u-5")
    assert demolished["ok"] and demolished["salvage"] > 0
    assert office.myplots(T, "ada", now=DAY)["plots"][0][
        "building"] is None


# ── gift / sell / listings ──────────────────────────────────────

def test_gift_stamp_notify_and_self_gift(office):
    fund(office)
    fund(office, member="bola")
    office.buy_plot(T, "ada", "uptown", 1, now=DAY, op_id="g-1")
    plot = office.myplots(T, "ada", now=DAY)["plots"][0]
    self_gift = office.gift_plot(T, "ada", plot["plot_id"], "ada",
                                 now=DAY, op_id="g-2")
    assert self_gift["reason"] == "self_gift"
    gifted = office.gift_plot(T, "ada", plot["plot_id"], "bola",
                              now=DAY, op_id="g-3")
    assert gifted["ok"] and gifted["stamp_duty"] >= 0
    assert gifted["notify"][0]["member"] == "bola"
    assert office.myplots(T, "bola", now=DAY)["count"] == 1
    assert office.myplots(T, "ada", now=DAY)["count"] == 0
    replay = office.gift_plot(T, "ada", plot["plot_id"], "bola",
                              now=DAY, op_id="g-3")
    assert replay["duplicate"] is True


def test_list_buy_listed_tax_stamp_and_buyback(office):
    fund(office)
    fund(office, member="bola")
    office.buy_plot(T, "ada", "uptown", 2, now=DAY, op_id="s-1")
    plots = office.myplots(T, "ada", now=DAY)["plots"]
    listed = office.sell_plot(T, "ada", plots[0]["plot_id"],
                              5000, now=DAY, op_id="s-2")
    assert listed["ok"] and listed["listed_price"] == 5000
    rows = office.listings(T, now=DAY)["listings"]
    assert len(rows) == 1 and rows[0]["stamp_duty"] == 100
    ada_before = office.economy.balance(T, "ada")
    bought = office.buy_listed(T, "bola", plots[0]["plot_id"],
                               now=DAY, op_id="s-3")
    assert bought["ok"]
    assert bought["tax"] == 250  # 5% governance tax
    assert bought["seller_receives"] == 4750
    assert bought["total"] == 5100
    assert office.economy.balance(T, "ada") == ada_before + 4750
    assert bought["notify"][0]["member"] == "ada"
    # instant house buyback on the second plot
    sold = office.sell_plot(T, "ada", plots[1]["plot_id"],
                            now=DAY, op_id="s-4")
    assert sold["ok"] and sold["proceeds"] == int(
        sold["valuation"] * 70 // 100)
    assert office.myplots(T, "ada", now=DAY)["count"] == 0


# ── rent ────────────────────────────────────────────────────────

def test_collect_rent_accrual_tax_upkeep_dirty_once(office):
    fund(office)
    office.buy_plot(T, "ada", "old-town", 1, now=DAY, op_id="r-1")
    office.build(T, "ada", "nightclub", now=DAY, op_id="r-2")
    same_day = office.collect_rent(T, "ada", now=DAY, op_id="r-3")
    assert same_day["ok"] is False
    assert same_day["reason"] == "nothing_due"
    later = DAY + 4 * 86400
    due = office.myplots(T, "ada", now=later)
    assert due["rent_due_gross"] > 0
    before = office.economy.balance(T, "ada")
    collected = office.collect_rent(T, "ada", now=later,
                                    op_id="r-4")
    assert collected["ok"]
    assert collected["gross"] == due["rent_due_gross"]
    assert collected["net"] == collected["gross"] \
        - collected["upkeep"] - collected["tax"]
    assert collected["tax"] == int(
        (collected["gross"] - collected["upkeep"]) * 5 // 100)
    assert office.economy.balance(T, "ada") == \
        before + collected["net"]
    # nightclub rent is half dirty; heat effect is reported
    assert collected["effects"]["dirty"] > 0
    assert collected["effects"]["heat"] > 0
    again = office.collect_rent(T, "ada", now=later, op_id="r-5")
    assert again["reason"] == "nothing_due"
    replay = office.collect_rent(T, "ada", now=later, op_id="r-4")
    assert replay["duplicate"] is True
    assert office.economy.balance(T, "ada") == \
        before + collected["net"]


def test_rent_catchup_bounded_and_stated(office):
    fund(office)
    office.buy_plot(T, "ada", "uptown", 1, now=DAY, op_id="c-1")
    office.build(T, "ada", "bungalow", now=DAY, op_id="c-2")
    collected = office.collect_rent(
        T, "ada", now=DAY + 90 * 86400, op_id="c-3")
    assert collected["ok"]
    assert collected["days"] == 30
    assert collected["forfeited_days"] == 60


def test_vacant_plot_ground_rent(office):
    fund(office)
    office.buy_plot(T, "ada", "harbourfront", 1, now=DAY,
                    op_id="v-1")
    collected = office.collect_rent(
        T, "ada", now=DAY + 2 * 86400, op_id="v-2")
    assert collected["ok"] and collected["gross"] > 0
    assert collected["effects"]["dirty"] == 0


# ── blackmarket ─────────────────────────────────────────────────

def _deed_offer(office, member="ada"):
    board = office.blackmarket(T, member, now=DAY)
    return board, next(o for o in board["offers"]
                       if o["kind"] == "deed")


def test_blackmarket_board_seeded(office):
    fund(office)
    first = office.blackmarket(T, "ada", now=DAY)
    assert first == office.blackmarket(T, "ada", now=DAY)
    kinds = [o["kind"] for o in first["offers"]]
    assert kinds == ["deed", "deed", "permit", "fence"]
    for offer in first["offers"]:
        if offer["kind"] == "deed":
            assert offer["stamp_duty"] == 0
            assert 0 < offer["risk_pct"] < 30


def test_blackmarket_deed_off_books_then_register(office):
    fund(office)
    # find a member whose seeded deed roll is not contested
    board, offer = _deed_offer(office)
    result = None
    for i in range(20):
        member = f"buyer{i}"
        fund(office, member=member, amount=500_000)
        result = office.blackmarket_buy(
            T, member, offer["offer_id"], now=DAY,
            op_id=f"bm-deed-{i}")
        if result.get("plot"):
            break
        # contested: offer consumed, use the other deed next
        board = office.blackmarket(T, member, now=DAY)
        offer = next(o for o in board["offers"]
                     if o["kind"] == "deed"
                     and not o["consumed"])
    assert result and result["plot"], result
    plot = result["plot"]
    assert plot["off_books"] is True
    assert result["effects"]["heat"] > 0
    owner = plot["owner"]
    # off-books: cannot gift or list until registered
    gift = office.gift_plot(T, owner, plot["plot_id"], "ada",
                            now=DAY, op_id="bm-gift")
    assert gift["reason"] == "off_books"
    listed = office.sell_plot(T, owner, plot["plot_id"], 1000,
                              now=DAY, op_id="bm-list")
    assert listed["reason"] == "off_books"
    registered = office.register_plot(
        T, owner, plot["plot_id"], now=DAY, op_id="bm-reg")
    assert registered["ok"] and registered["fee"] > 0
    assert registered["penalty"] > 0
    gifted = office.gift_plot(T, owner, plot["plot_id"], "ada",
                              now=DAY, op_id="bm-gift-2")
    assert gifted["ok"]


def test_blackmarket_sell_fence_dirty_heat(office):
    fund(office)
    office.buy_plot(T, "ada", "uptown", 1, now=DAY, op_id="f-1")
    plot = office.myplots(T, "ada", now=DAY)["plots"][0]
    sold = office.blackmarket_sell(T, "ada", plot["plot_id"],
                                   now=DAY, op_id="f-2")
    assert sold["ok"] and sold["proceeds"] > 0
    assert sold["effects"]["dirty"] == int(sold["proceeds"] * 0.6)
    assert sold["effects"]["heat"] > 0
    assert office.myplots(T, "ada", now=DAY)["count"] == 0
    # plot is back in the legit pool
    rows = office.plots(T, "uptown", now=DAY)["plots"]
    assert any(r["plot_id"] == plot["plot_id"] for r in rows)


def test_blackmarket_deed_in_sold_out_district(office):
    fund(office, amount=5_000_000)
    tiny_districts(office, plots=2)
    office.buy_plot(T, "ada", "testville", "all", now=DAY,
                    op_id="so-1")
    board = office.blackmarket(T, "ada", now=DAY)
    deed = next(o for o in board["offers"] if o["kind"] == "deed")
    assert deed["sold_out_district"] is True
    result = None
    for i in range(20):
        member = f"hopeful{i}"
        fund(office, member=member, amount=500_000)
        result = office.blackmarket_buy(
            T, member, deed["offer_id"], now=DAY,
            op_id=f"so-deed-{i}")
        if result.get("plot"):
            break
        # contested deed consumed; tomorrow's board is a new one
        board = office.blackmarket(
            T, member, now=DAY + (i + 1) * 86400)
        deed = next(o for o in board["offers"]
                    if o["kind"] == "deed")
        result = office.blackmarket_buy(
            T, member, deed["offer_id"],
            now=DAY + (i + 1) * 86400, op_id=f"so-deed-b-{i}")
        if result.get("plot"):
            break
    assert result and result["plot"], result
    assert result["plot"]["off_books"] is True


# ── config / admin ──────────────────────────────────────────────

def test_configure_admin_only_and_validation(office):
    member = office.configure(
        T, "ada", "member", {"land": {"stamp_duty_pct": 3}},
        now=DAY, op_id="cfg-1")
    assert member["reason"] == "not_admin"
    system = office.configure(
        T, "ada", "system_owner", {"land": {"stamp_duty_pct": 3}},
        now=DAY, op_id="cfg-2")
    assert system["reason"] == "not_admin"
    bad = office.configure(
        T, "boss", "group_owner", {"land": {"nope": 1}},
        now=DAY, op_id="cfg-3")
    assert bad["reason"] == "bad_config"
    bad_range = office.configure(
        T, "boss", "group_owner",
        {"land": {"stamp_duty_pct": 99}}, now=DAY, op_id="cfg-4")
    assert bad_range["reason"] == "bad_config"
    ok = office.configure(
        T, "boss", "group_owner",
        {"land": {"stamp_duty_pct": 3, "rent_tax_pct": 0}},
        now=DAY, op_id="cfg-5")
    assert ok["ok"] and ok["land"]["stamp_duty_pct"] == 3


# ── menus + dispatch ────────────────────────────────────────────

def test_menus_buttons_numbered_and_parse(office):
    fund(office)
    for menu_id in ("land_home", "land_districts",
                    "land_buildings", "land_buildall_menu",
                    "land_myplots", "land_blackmarket",
                    "land_listings", "land_district:outskirts"):
        bundle = land_menu(office, T, "ada", menu_id, now=DAY)
        assert bundle["ok"], menu_id
        assert "1." in bundle["numbered"]
        assert bundle["whatsapp"]["kind"] in ("buttons", "list")
        assert bundle["telegram"]["kind"] == "inline_keyboard"
        for action in bundle["actions"]:
            assert len(action["id"]) <= 48
            assert ":" not in action["id"]
    menu = build_land_menu("land_home", {"world_name": "Test"})
    assert parse_land_reply("1", menu) == "land_districts"
    assert parse_land_reply("land:land_collect", menu) == \
        "land_collect"
    assert parse_land_reply("arena:land_myplots", menu) == \
        "land_myplots"
    assert parse_land_reply("hello", menu) is None


def test_dispatch_surface_end_to_end(office):
    fund(office)
    fund(office, member="bola")
    result = dispatch_land(office, T, "ada", "districts",
                           now=DAY)
    assert result["ok"] and "Harbourfront" in result["reply"]
    assert result["menu"] is not None
    result = dispatch_land(office, T, "ada", "buyland",
                           ["outskirts", "2"], now=DAY,
                           op_id="d-1")
    assert result["ok"] and "Bought 2" in result["reply"]
    result = dispatch_land(office, T, "ada", "buildall",
                           ["oilrig"], now=DAY, op_id="d-2")
    assert result["ok"] and "Oil Rig" in result["reply"]
    result = dispatch_land(office, T, "ada", "myplots",
                           now=DAY + 86400)
    assert result["ok"] and "My plots (2)" in result["reply"]
    result = dispatch_land(office, T, "ada", "collectrent",
                           now=DAY + 2 * 86400, op_id="d-3")
    assert result["ok"] and "Rent collected" in result["reply"]
    assert result["effects"] is not None
    result = dispatch_land(office, T, "ada", "blackmarket",
                           now=DAY)
    assert result["ok"] and "Blackmarket" in result["reply"]
    plot = office.myplots(T, "ada", now=DAY)["plots"][0]
    result = dispatch_land(office, T, "ada", "giftland",
                           [plot["plot_id"], "@bola"], now=DAY,
                           op_id="d-4")
    assert result["ok"] and result["notify"]
    result = dispatch_land(office, T, "ada", "landbarons",
                           now=DAY)
    assert result["ok"] and "Land barons" in result["reply"]
    unknown = dispatch_land(office, T, "ada", "frobnicate",
                            now=DAY)
    assert unknown["ok"] is False


def test_dispatch_menu_actions(office):
    fund(office)
    menu = dispatch_land_action(office, T, "ada",
                                "land_district.outskirts", now=DAY)
    assert menu["ok"] and "Outskirts" in menu["reply"]
    bought = dispatch_land_action(office, T, "ada",
                                  "land_buy.outskirts", now=DAY,
                                  op_id="a-1")
    assert bought["ok"] and "Bought 1" in bought["reply"]
    built = dispatch_land_action(office, T, "ada",
                                 "land_build.oilrig", now=DAY,
                                 op_id="a-2")
    assert built["ok"]
    home = dispatch_land_action(office, T, "ada", "land_home",
                                now=DAY)
    assert home["ok"] and home["menu"] is not None


def test_catalog_entries_shape():
    entries = catalog_entries()
    assert len(entries) == len(LAND_COMMANDS) == 14
    names = {e["name"] for e in entries}
    assert {"arena_land", "arena_myplots", "arena_collectrent",
            "arena_blackmarket", "arena_buyland",
            "arena_buildall", "arena_giftland",
            "arena_sellland"} <= names
    for entry in entries:
        assert entry["usage"].startswith(f"/{entry['name']}")
        assert entry["blurb"] and entry["menu"]


def test_dispatch_multiword_district_and_override_validation(office):
    fund(office)
    result = dispatch_land(office, T, "ada", "buyland",
                           ["old", "town", "2"], now=DAY,
                           op_id="mw-1")
    assert result["ok"] and result["result"]["count"] == 2
    bad = office.configure(
        T, "boss", "group_owner",
        {"land": {"building_overrides": {"hotel": {"cost": -5}}}},
        now=DAY, op_id="mw-2")
    assert bad["reason"] == "bad_config"
    bad_district = office.configure(
        T, "boss", "group_owner",
        {"land": {"districts": [{"name": "X", "base_price": -1}]}},
        now=DAY, op_id="mw-3")
    assert bad_district["reason"] == "bad_config"
