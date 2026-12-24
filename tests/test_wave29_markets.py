"""Wave 29 builder E: markets + casino departments.

Isolated: imports only the two owned modules, in-memory state,
seeded clocks/RNG, fake ledger where a ledger is needed.  No
network, no engine, synthetic member ids.
"""
import hashlib
import math

import pytest

from nomorals.arena.casino import (
    CasinoEngine, crash_point_from_u, odds_from_prob, slot_rtp)
from nomorals.arena.markets import (
    ASSET_UNIVERSE, MarketEngine, asset_ids)

T = "whatsapp:arena-a"
T2 = "telegram:arena-b"
NOW = 1_800_000_000.0
DAY = 86400


def markets(seed="wave29"):
    engine = MarketEngine(seed=seed)
    engine.quote(T, now=NOW)          # tenant genesis at NOW
    engine.fund(T, "111", 100_000, now=NOW, op_id="fund-111")
    engine.fund(T, "222", 50_000, now=NOW, op_id="fund-222")
    return engine


def casino(seed="wave29"):
    engine = CasinoEngine(seed=seed)
    engine.fund_house(T, 5_000_000, now=NOW, op_id="house")
    engine.fund(T, "111", 100_000, now=NOW, op_id="fund-111")
    engine.fund(T, "222", 50_000, now=NOW, op_id="fund-222")
    return engine


def window_time(engine, tenant=T, now=NOW, inside=True):
    """Locate the secret window white-box; assertions stay public."""
    epoch = int(now // DAY)
    schedule = engine._window_schedule(tenant, epoch)
    start = epoch * DAY + schedule["start_minute"] * 60
    if inside:
        return start + 60
    return epoch * DAY + ((schedule["start_minute"]
                           + schedule["length_minutes"] + 120)
                          % (24 * 60)) * 60


# ── markets: universe, cycles, news ──────────────────────────────────

def test_universe_covers_four_classes_and_wave26_ids():
    classes = {a["market"] for a in ASSET_UNIVERSE}
    assert classes == {"stocks", "crypto", "forex", "index"}
    for legacy in ("DVN", "ORB", "USDX", "EURX", "ACME", "NOVA"):
        assert legacy in asset_ids()
    assert len(asset_ids("index")) == 3


def test_seeded_prices_replay_and_tenants_diverge():
    a, b = markets(), markets()
    qa = a.quote(T, now=NOW + 30 * DAY)
    qb = b.quote(T, now=NOW + 30 * DAY)
    assert [x["price"] for x in qa["assets"]] == \
        [x["price"] for x in qb["assets"]]
    assert qa["regimes"] == qb["regimes"]
    b.quote(T2, now=NOW)
    other = b.quote(T2, now=NOW + 30 * DAY)
    assert [x["price"] for x in other["assets"]] != \
        [x["price"] for x in qa["assets"]]


def test_cycles_flip_and_news_is_generated_with_impact():
    engine = markets()
    seen = set()
    for day in range(0, 181, 30):
        result = engine.tick(T, now=NOW + day * DAY,
                             op_id=f"tick-{day}")
        seen |= {r["regime"] for r in result["regimes"].values()}
    assert len(seen) >= 3                     # real cycle movement
    feed = engine.news_feed(T, limit=50, now=NOW + 180 * DAY)
    assert feed["news"]
    assert all(n["headline"] and -1 <= n["sentiment"] <= 1
               for n in feed["news"])
    kinds = {n["kind"] for n in feed["news"]}
    assert kinds & {"regime_flip", "daily", "shock"}


def test_index_return_is_basket_return():
    engine = markets()
    before = {a["id"]: a["price"]
              for a in engine.quote(T, now=NOW)["assets"]}
    after = {a["id"]: a["price"] for a in
             engine.quote(T, now=NOW + 3600)["assets"]}
    basket = next(a for a in ASSET_UNIVERSE if a["id"] == "AR50")
    expected = sum((after[c] / before[c] - 1) * w
                   for c, w in basket["basket"].items())
    assert after["AR50"] / before["AR50"] - 1 == \
        pytest.approx(expected, abs=2e-4)


def test_brain_news_hook_validated_and_clamped():
    engine = MarketEngine(
        seed="brain",
        news_generator=lambda ctx: {"headline": "Brain headline",
                                    "body": "x", "sentiment": 99})
    engine.quote(T, now=NOW)
    engine.apply_election_event(
        T, {"kind": "winner_declared", "office": "president",
            "winner": "222"}, now=NOW, op_id="ev-1")
    item = engine.news_feed(T, now=NOW)["news"][0]
    assert item["headline"] == "Brain headline"
    assert item["sentiment"] == 1.0           # clamped, not trusted

    broken = MarketEngine(seed="brain",
                          news_generator=lambda ctx: 1 / 0)
    broken.quote(T, now=NOW)
    result = broken.apply_election_event(
        T, {"kind": "winner_declared", "office": "president",
            "winner": "222"}, now=NOW, op_id="ev-1")
    assert result["ok"] and result["news"]["headline"]  # seeded floor


# ── markets: trading / portfolio / orders ────────────────────────────

def test_buy_sell_exactly_once_and_portfolio_pnl():
    engine = markets()
    buy = engine.buy(T, "111", "ACME", 10, now=NOW, op_id="buy-1")
    assert buy["ok"] and buy["fee"] > 0
    replay = engine.buy(T, "111", "ACME", 10, now=NOW, op_id="buy-1")
    assert replay["duplicate"] is True
    assert engine.balance(T, "111") == buy["balance"]
    pf = engine.portfolio(T, "111", now=NOW + 7 * DAY)
    assert pf["holdings"][0]["asset"] == "ACME"
    assert pf["value"] > 0
    assert pf["holdings"][0]["allocation_pct"] == 100.0
    sell = engine.sell(T, "111", "ACME", sell_all=True,
                       now=NOW + 7 * DAY, op_id="sell-1")
    assert sell["ok"] and sell["holding"]["units"] == 0
    assert engine.portfolio(T, "111", now=NOW + 7 * DAY)[
        "holdings"] == []
    again = engine.sell(T, "111", "ACME", 1, now=NOW + 7 * DAY,
                        op_id="sell-2")
    assert again["ok"] is False
    assert again["reason"] == "insufficient_units"


def test_spend_buy_min_trade_and_insufficient():
    engine = markets()
    result = engine.buy(T, "111", "DVN", spend=1000, now=NOW,
                        op_id="spend-1")
    assert result["ok"] and result["cost"] <= 1000
    small = engine.buy(T, "111", "DVN", 0.001, now=NOW, op_id="s2")
    assert small["reason"] == "below_min_trade"
    poor = engine.buy(T, "222", "AR50", 10_000, now=NOW, op_id="s3")
    assert poor["reason"] == "insufficient_funds"
    unknown = engine.buy(T, "111", "NOPE", 1, now=NOW, op_id="s4")
    assert unknown["reason"] == "unknown_asset"


def test_limit_order_escrow_fill_and_cancel_refund():
    engine = markets()
    price = next(a["price"] for a in engine.quote(T, now=NOW)
                 ["assets"] if a["id"] == "ACME")
    balance0 = engine.balance(T, "111")
    placed = engine.place_order(T, "111", "ACME", "buy", "limit",
                                2, price * 2, now=NOW, op_id="ord-1")
    assert placed["ok"] and placed["order"]["escrow"] > 0
    assert engine.balance(T, "111") < balance0
    tick = engine.tick(T, now=NOW + 3600, op_id="tick-fill")
    filled = [f for f in tick["filled_orders"]
              if f["order"]["id"] == placed["order"]["id"]]
    assert filled and filled[0]["order"]["status"] == "filled"
    assert engine.portfolio(T, "111", now=NOW + 3600)[
        "holdings"][0]["units"] == 2
    # unreachable limit: escrow returns whole on cancel, once
    placed2 = engine.place_order(T, "111", "ACME", "buy", "limit",
                                 1, price * 0.01, now=NOW + 3600,
                                 op_id="ord-2")
    balance1 = engine.balance(T, "111")
    cancelled = engine.cancel_order(
        T, "111", placed2["order"]["id"], now=NOW + 3600,
        op_id="ord-2-cancel")
    assert cancelled["ok"]
    assert engine.balance(T, "111") == \
        balance1 + placed2["order"]["escrow"]
    replay = engine.cancel_order(T, "111", placed2["order"]["id"],
                                 now=NOW + 3600, op_id="ord-2-cancel")
    assert replay["duplicate"] is True
    assert engine.balance(T, "111") == \
        balance1 + placed2["order"]["escrow"]


def test_stop_order_reserves_units():
    engine = markets()
    engine.buy(T, "111", "NOVA", 5, now=NOW, op_id="buy-nova")
    price = next(a["price"] for a in engine.quote(T, now=NOW)
                 ["assets"] if a["id"] == "NOVA")
    placed = engine.place_order(T, "111", "NOVA", "sell", "stop",
                                5, price * 0.5, now=NOW, op_id="stop-1")
    assert placed["ok"]
    blocked = engine.sell(T, "111", "NOVA", 1, now=NOW, op_id="s-x")
    assert blocked["reason"] == "insufficient_units"
    assert blocked["available"] == 0


def test_yield_pays_once_per_day():
    engine = markets()
    engine.buy(T, "111", "ATLS", 100, now=NOW, op_id="buy-atls")
    balance0 = engine.balance(T, "111")
    engine.tick(T, now=NOW + DAY, op_id="tick-y1")
    balance1 = engine.balance(T, "111")
    assert balance1 > balance0                 # 3.5%/yr dividend
    engine.tick(T, now=NOW + DAY, op_id="tick-y2")   # same day again
    assert engine.balance(T, "111") == balance1


def test_configure_tenant_admin_only_and_bounds():
    engine = markets()
    assert engine.configure(T, "111", "member",
                            {"fee_pct": 2}, now=NOW)["ok"] is False
    assert engine.configure(T, "111", "system_owner",
                            {"fee_pct": 2}, now=NOW)["ok"] is False
    assert engine.configure(T, "111", "group_admin",
                            {"fee_pct": 99}, now=NOW)["ok"] is False
    ok = engine.configure(T, "111", "group_admin",
                          {"fee_pct": 2,
                           "enabled_markets": ["stocks"]},
                          now=NOW, op_id="cfg-1")
    assert ok["ok"] and ok["config"]["fee_pct"] == 2
    blocked = engine.buy(T, "111", "DVN", 1, now=NOW, op_id="cfg-b")
    assert blocked["reason"] == "market_disabled"
    # other tenant untouched
    engine.quote(T2, now=NOW)
    engine.fund(T2, "111", 10_000, now=NOW, op_id="f2")
    assert engine.buy(T2, "111", "DVN", 1, now=NOW,
                      op_id="b2")["ok"]


def test_external_ledger_and_pending_payout():
    ledger_calls, balances = [], {"111": 10_000}
    fail_credit = {"on": False}

    def ledger(tenant, member, delta, op_id, reason):
        if delta > 0 and fail_credit["on"]:
            return False
        if balances.get(member, 0) + delta < 0:
            return False
        balances[member] = balances.get(member, 0) + delta
        ledger_calls.append((member, delta, op_id))
        return True

    engine = MarketEngine(seed="led", ledger=ledger,
                          balance_fn=lambda t, m: balances.get(m, 0))
    engine.quote(T, now=NOW)
    with pytest.raises(Exception):
        engine.fund(T, "111", 100, now=NOW, op_id="nope")
    buy = engine.buy(T, "111", "ACME", 2, now=NOW, op_id="lb-1")
    assert buy["ok"] and balances["111"] < 10_000
    assert any(op == "lb-1:buy" for _, _, op in ledger_calls)
    fail_credit["on"] = True
    sell = engine.sell(T, "111", "ACME", sell_all=True, now=NOW,
                       op_id="ls-1")
    assert sell["ok"]                          # queued, not dropped
    fail_credit["on"] = False
    retried = engine.retry_pending(T, now=NOW, op_id="retry-1")
    assert len(retried["paid"]) == 1
    assert engine.retry_pending(T, now=NOW, op_id="retry-2")[
        "paid"] == []


def test_state_export_import_round_trip():
    engine = markets()
    engine.buy(T, "111", "DVN", 3, now=NOW, op_id="buy-dvn")
    snapshot = engine.export_state(T)
    clone = MarketEngine(seed="wave29")
    clone.import_state(T, snapshot)
    assert clone.portfolio(T, "111", now=NOW) == \
        engine.portfolio(T, "111", now=NOW)
    with pytest.raises(Exception):
        clone.import_state(T2, snapshot)       # tenant stamp guard


# ── Rich List / Kingmakers / elections ──────────────────────────────────

def test_rich_list_and_kingmakers_are_different_lists():
    engine = markets()
    engine.back_candidate(T, "222", "cand-a", 20_000, now=NOW,
                          op_id="back-1")
    published = engine.publish_lists(
        T, externals={"111": {"bank": 500_000},
                      "222": {"endorsements": 5}},
        now=NOW, op_id="pub-1")
    assert published["rich_list"][0]["member"] == "111"
    assert published["rich_list"][0]["main_source"] == "bank"
    assert published["rich_list"][0]["tier"]
    king = {r["member"]: r for r in published["kingmakers"]}
    assert king["222"]["components"]["backing"] > 0
    assert king["222"]["backing_total"] == 20_000
    # second edition measures movement against the first
    engine.fund(T, "222", 10_000, now=NOW, op_id="fund-more")
    second = engine.publish_lists(
        T, externals={"111": {"bank": 500_000}}, now=NOW,
        op_id="pub-2")
    row = next(r for r in second["rich_list"] if r["member"] == "222")
    assert row["movement"] == 10_000
    assert second["edition"] == 2


def test_election_event_shocks_news_spec_and_hooks_once():
    engine = markets()
    fired = []
    engine.register_hook(fired.append)
    engine.back_candidate(T, "111", "cand-a", 30_000, now=NOW,
                          op_id="back-a")
    result = engine.apply_election_event(
        T, {"kind": "election_opened", "id": "e1",
            "office": "president",
            "candidates": ["cand-a", "cand-b"],
            "voting_ends": NOW + DAY}, now=NOW, op_id="ev-open")
    assert result["ok"] and result["shocks"]
    spec = result["betting_spec"]
    assert spec["book_id"] == "election:e1"
    probs = {o["id"]: o["prob"] for o in spec["outcomes"]}
    assert probs["cand-a"] > probs["cand-b"]   # backing informs
    assert sum(probs.values()) == pytest.approx(1.0, abs=0.01)
    replay = engine.apply_election_event(
        T, {"kind": "election_opened", "id": "e1",
            "office": "president", "candidates": ["cand-a"]},
        now=NOW, op_id="ev-open")
    assert replay["duplicate"] is True
    kinds = [e["kind"] for e in fired]
    assert kinds.count("election_event") == 1  # hook exactly once
    winner = engine.apply_election_event(
        T, {"kind": "winner_declared", "office": "president",
            "winner": "cand-a"}, now=NOW, op_id="ev-win")
    assert winner["news"] and "cand-a" in winner["news"]["headline"]


def test_market_buttons_bound_single_use_numbered():
    engine = markets()
    menu = engine.menu(T, "111", "trade:ACME", now=NOW)
    assert menu["whatsapp"]["kind"] == "list"
    assert menu["telegram"]["keyboard"]
    assert "1." in menu["text"]
    buy_action = next(a for a in menu["actions"]
                      if a["id"] == "buy:ACME:100")
    # another member cannot tap it; another tenant cannot either
    assert engine.handle_button(T, "222", buy_action["payload"],
                                now=NOW, op_id="tap-x")["reason"] \
        == "button_not_yours"
    assert engine.handle_button(T2, "111", buy_action["payload"],
                                now=NOW, op_id="tap-y")["ok"] is False
    balance0 = engine.balance(T, "111")
    tapped = engine.handle_button(T, "111", buy_action["payload"],
                                  now=NOW, op_id="tap-1")
    assert tapped["ok"] and engine.balance(T, "111") < balance0
    redelivered = engine.handle_button(T, "111",
                                       buy_action["payload"],
                                       now=NOW, op_id="tap-1")
    assert redelivered["duplicate"] is True
    balance1 = engine.balance(T, "111")
    second_tap = engine.handle_button(T, "111",
                                      buy_action["payload"],
                                      now=NOW, op_id="tap-2")
    assert second_tap["reason"] == "button_already_used"
    assert engine.balance(T, "111") == balance1
    # numbered fallback on a fresh menu + expiry
    menu2 = engine.menu(T, "111", "home", now=NOW)
    numbered = engine.handle_numbered(T, "111", menu2["token"], 4,
                                      now=NOW, op_id="num-1")
    assert numbered["ok"] and numbered["menu"]["view"] == "portfolio"
    expired = engine.handle_button(
        T, "111", menu2["actions"][0]["payload"],
        now=NOW + 1801, op_id="tap-old")
    assert expired["reason"] == "button_expired"


# ── casino: math + disclosure ────────────────────────────────────────

def test_house_edge_disclosed_and_math_exact():
    rtp = slot_rtp()
    assert 90 < rtp["total_rtp_pct"] < 97
    assert rtp["house_edge_pct"] == pytest.approx(
        100 - rtp["total_rtp_pct"], abs=0.01)
    engine = casino()
    rules = engine.rules(T, now=NOW)
    for phrase in ("house edge", "overround", "Secret win window",
                   "Fair RNG", "commit"):
        assert phrase in rules["text"]
    assert crash_point_from_u(0.01) == 1.0     # instant bust = edge
    assert crash_point_from_u(0.5) == pytest.approx(1.94)
    assert odds_from_prob(0.5, 5.0) == pytest.approx(1.90)


def test_slots_exactly_once_seeded_and_audit_verifies():
    a, b = casino(), casino()
    spin_a = a.spin_slots(T, "111", 50, now=NOW, op_id="spin-1")
    spin_b = b.spin_slots(T, "111", 50, now=NOW, op_id="spin-1")
    assert spin_a["reels"] == spin_b["reels"]  # seeded replay
    replay = a.spin_slots(T, "111", 50, now=NOW, op_id="spin-1")
    assert replay["duplicate"] is True
    assert a.balance(T, "111") == spin_a["balance"]
    # commit-reveal: commitment published, seed revealed next day,
    # every reel recomputes from the revealed seed
    commitment = a.commitment(T, now=NOW)
    assert spin_a["audit"]["seed_commitment"] == \
        commitment["seed_commitment"]
    assert a.reveal_epoch(T, commitment["epoch"],
                          now=NOW)["ok"] is False   # not over yet
    revealed = a.reveal_epoch(T, commitment["epoch"],
                              now=NOW + DAY, op_id="reveal-1")
    assert hashlib.sha256(revealed["seed"].encode()).hexdigest() \
        == commitment["seed_commitment"]
    nonce = spin_a["audit"]["nonce"]
    for block in range(3):
        u = CasinoEngine.verify_roll(revealed["seed"], T, "111",
                                     "slots", nonce, block)
        assert 0 <= u < 1
    # play in a revealed epoch is refused (no rollback farming)
    late = a.spin_slots(T, "111", 50, now=NOW, op_id="spin-late")
    assert late["reason"] == "epoch_revealed"


def test_secret_window_boosts_and_commitment_verifies():
    engine = casino()
    inside = window_time(engine, inside=True)
    outside = window_time(engine, inside=False)
    commitment = engine.commitment(T, now=inside)
    spin_in = engine.spin_slots(T, "111", 50, now=inside,
                                op_id="spin-in")
    assert spin_in["secret_window"] is True
    spin_out = engine.spin_slots(T, "111", 50, now=outside,
                                 op_id="spin-out")
    assert spin_out["secret_window"] is False
    # schedule was committed before, revealed after, and verifies
    epoch = int(inside // DAY)
    revealed = engine.reveal_epoch(T, epoch, now=inside + DAY,
                                   op_id="reveal-w")
    assert CasinoEngine.verify_window(
        T, epoch, revealed["window"], revealed["window_salt"],
        commitment["window_commitment"])
    assert 60 <= revealed["window"]["length_minutes"] <= 120
    # crash edge drops to zero inside the window
    engine2 = casino()
    round_in = engine2.open_crash_round(T, now=inside, op_id="cr-in")
    assert round_in["edge_pct"] == 0.0
    round_out = engine2.open_crash_round(T, now=outside,
                                         op_id="cr-out")
    assert round_out["edge_pct"] == 3.0


def test_crash_round_auto_cashout_commitment_and_bust():
    engine = casino()
    opened = engine.open_crash_round(T, now=NOW, op_id="cr-1")
    bet = engine.bet_crash(T, "111", opened["round"], 100,
                           auto_cashout=1.5, now=NOW, op_id="cb-1")
    assert bet["ok"]
    assert engine.bet_crash(T, "111", opened["round"], 100,
                            now=NOW, op_id="cb-2")["reason"] \
        == "already_bet"
    settled = engine.settle_crash_round(T, opened["round"],
                                        now=NOW + 120, op_id="cs-1")
    point = settled["crash_point"]
    expected = 150 if point > 1.5 else 0
    assert settled["results"][0]["payout"] == expected
    assert settled["commitment"] == opened["commitment"]
    again = engine.settle_crash_round(T, opened["round"],
                                      now=NOW + 180, op_id="cs-2")
    assert again["already_settled"] is True
    balance = engine.balance(T, "111")
    engine.settle_crash_round(T, opened["round"], now=NOW + 240,
                              op_id="cs-3")
    assert engine.balance(T, "111") == balance  # paid exactly once


def test_crash_manual_cashout_curve():
    engine = casino()
    opened = engine.open_crash_round(T, betting_seconds=10,
                                     now=NOW, op_id="cr-m")
    engine.bet_crash(T, "111", opened["round"], 100, now=NOW,
                     op_id="cb-m")
    early = engine.cash_out_crash(T, "111", opened["round"],
                                  now=NOW + 5, op_id="co-early")
    assert early["reason"] == "not_flying_yet"
    # cash out the instant it flies: multiplier ~1.0x, below any
    # non-instant crash point; if instant-bust, result says so
    result = engine.cash_out_crash(T, "111", opened["round"],
                                   now=NOW + 11, op_id="co-1")
    assert result["ok"]
    if not result["busted"]:
        assert result["multiplier"] >= 1.0
        assert result["payout"] == int(100 * result["multiplier"])


def test_odds_book_lifecycle_and_void():
    engine = casino()
    book = engine.create_book(
        T, "match-1", "A vs B",
        [{"id": "a", "label": "A", "prob": 0.6},
         {"id": "b", "label": "B", "prob": 0.4}],
        now=NOW, op_id="book-1")
    assert book["ok"]
    odds = {o["id"]: o["odds"] for o in book["book"]["outcomes"]}
    assert odds["a"] < odds["b"]
    assert book["book"]["overround_pct"] == 5.0
    bet = engine.bet_odds(T, "111", "match-1", "a", 100, now=NOW,
                          op_id="bet-1")
    assert bet["potential"] == int(100 * odds["a"]
                                   * (1.10 if bet["secret_window"]
                                      else 1.0))
    settled = engine.settle_book(T, "match-1", "a", now=NOW,
                                 op_id="settle-1")
    assert settled["results"][0]["payout"] == bet["potential"]
    assert engine.settle_book(T, "match-1", "b", now=NOW,
                              op_id="settle-2")["already_settled"]
    # void refunds whole
    engine.create_book(T, "match-2", "C vs D",
                       [{"id": "c", "prob": 0.5},
                        {"id": "d", "prob": 0.5}],
                       now=NOW, op_id="book-2")
    balance0 = engine.balance(T, "111")
    engine.bet_odds(T, "111", "match-2", "c", 200, now=NOW,
                    op_id="bet-2")
    voided = engine.void_book(T, "match-2", now=NOW, op_id="void-1")
    assert voided["refunded"] == 200
    assert engine.balance(T, "111") == balance0


def test_election_book_composes_markets_to_casino():
    market_engine, casino_engine = markets(), casino()
    market_engine.back_candidate(T, "111", "cand-a", 10_000,
                                 now=NOW, op_id="back-1")
    event = market_engine.apply_election_event(
        T, {"kind": "election_opened", "id": "e9",
            "office": "president",
            "candidates": ["cand-a", "cand-b"]},
        now=NOW, op_id="ev-9")
    opened = casino_engine.open_election_book(
        T, event["betting_spec"], now=NOW, op_id="eb-9")
    assert opened["ok"]
    assert opened["book"]["category"] == "election"
    bet = casino_engine.bet_odds(T, "222", "election:e9", "cand-a",
                                 100, now=NOW, op_id="eb-bet")
    assert bet["ok"]
    settled = casino_engine.settle_election_book(
        T, "e9", "cand-a", now=NOW, op_id="eb-settle")
    assert settled["results"][0]["payout"] == bet["potential"]
    # wealth inputs feed markets net worth (escrow counted)
    wealth = casino_engine.wealth_inputs(T)
    assert wealth["222"]["casino"] >= bet["potential"] - 100


def test_limits_exclusion_and_house_cap():
    engine = casino()
    engine.set_limits(T, "111", daily_wager_cap=100, now=NOW,
                      op_id="lim-1")
    assert engine.spin_slots(T, "111", 60, now=NOW,
                             op_id="lim-s1")["ok"]
    capped = engine.spin_slots(T, "111", 60, now=NOW, op_id="lim-s2")
    assert capped["reason"] == "daily_wager_cap"
    raised = engine.set_limits(T, "111", daily_wager_cap=10_000,
                               now=NOW, op_id="lim-2")
    assert raised["applies_tomorrow"] == {"daily_wager_cap": 10_000}
    assert engine.spin_slots(T, "111", 60, now=NOW,
                             op_id="lim-s3")["reason"] \
        == "daily_wager_cap"                    # not yet raised
    assert engine.spin_slots(T, "111", 60, now=NOW + DAY,
                             op_id="lim-s4")["ok"]   # tomorrow: raised
    engine.self_exclude(T, "222", 7, now=NOW, op_id="ex-1")
    excluded = engine.spin_slots(T, "222", 50, now=NOW, op_id="ex-s")
    assert excluded["reason"] == "self_excluded"
    shorter = engine.self_exclude(T, "222", 1, now=NOW, op_id="ex-2")
    assert shorter["excluded_until"] >= NOW + 7 * DAY
    # a thin house cannot advertise a win it cannot pay
    thin = CasinoEngine(seed="thin")
    thin.fund_house(T, 1000, now=NOW, op_id="h")
    thin.fund(T, "111", 10_000, now=NOW, op_id="f")
    refused = thin.spin_slots(T, "111", 100, now=NOW, op_id="s")
    assert refused["reason"] == "payout_exceeds_house_cap"


def test_casino_buttons_bound_single_use_and_tenant_isolation():
    engine = casino()
    engine.fund_house(T2, 5_000_000, now=NOW, op_id="house-2")
    engine.fund(T2, "111", 1000, now=NOW, op_id="fund-t2")
    menu = engine.menu(T, "111", "slots", now=NOW)
    spin = next(a for a in menu["actions"] if a["id"] == "spin:50")
    assert engine.handle_button(T, "222", spin["payload"], now=NOW,
                                op_id="tap-x")["reason"] \
        == "button_not_yours"
    assert engine.handle_button(T2, "111", spin["payload"], now=NOW,
                                op_id="tap-y")["ok"] is False
    tapped = engine.handle_button(T, "111", spin["payload"],
                                  now=NOW, op_id="tap-1")
    assert tapped["ok"] and "reels" in tapped["result"]
    assert engine.handle_button(T, "111", spin["payload"], now=NOW,
                                op_id="tap-1")["duplicate"] is True
    assert engine.handle_button(T, "111", spin["payload"], now=NOW,
                                op_id="tap-2")["reason"] \
        == "button_already_used"
    assert engine.balance(T2, "111") == 1000   # other tenant intact
    rules_menu = engine.menu(T, "111", "rules", now=NOW)
    assert "house edge" in rules_menu["text"]


def test_casino_stats_and_jackpot_contribution():
    engine = casino()
    pool0 = engine.stats(T, now=NOW)["jackpot"]
    for i in range(10):
        engine.spin_slots(T, "111", 100, now=NOW, op_id=f"jp-{i}")
    stats = engine.stats(T, "111", now=NOW)["stats"]
    assert stats["wagered"] == 1000 and stats["games"] == 10
    pool1 = engine.stats(T, now=NOW)["jackpot"]
    # 2% of 1000 contributed, unless the pool was won and reseeded
    assert pool1 >= pool0 + 20 or stats["biggest_win"] > 5000
    board = engine.stats(T, now=NOW)
    assert board["house_stats"]["wagered"] == 1000
    assert board["leaderboard"][0]["member"] == "111"


def test_odds_button_with_colon_book_id():
    engine = casino()
    engine.create_book(T, "election:e1", "President",
                       [{"id": "cand-a", "label": "A", "prob": 0.5},
                        {"id": "cand-b", "label": "B", "prob": 0.5}],
                       category="election", now=NOW, op_id="bk-e")
    menu = engine.menu(T, "111", "odds", now=NOW)
    bet = next(a for a in menu["actions"]
               if a["id"].startswith("bet:election:e1:cand-a"))
    tapped = engine.handle_button(T, "111", bet["payload"], now=NOW,
                                  op_id="tap-bet")
    assert tapped["ok"] and tapped["result"]["outcome"] == "cand-a"
    assert engine.handle_button(T, "111", bet["payload"], now=NOW,
                                op_id="tap-bet2")["reason"] \
        == "button_already_used"


def test_order_expiry_refunds_escrow_and_tick_notifies():
    engine = markets()
    price = next(a["price"] for a in engine.quote(T, now=NOW)
                 ["assets"] if a["id"] == "ACME")
    placed = engine.place_order(T, "111", "ACME", "buy", "limit",
                                1, price * 0.01, now=NOW,
                                op_id="ord-exp")
    balance0 = engine.balance(T, "111")
    result = None
    for day in (30, 60, 90):       # ttl 72h; catch-up in capped steps
        result = engine.tick(T, now=NOW + day * DAY,
                             op_id=f"tick-exp-{day}")
    assert engine.orders(T, "111", now=NOW + 90 * DAY)["orders"] == []
    assert engine.balance(T, "111") >= \
        balance0 + placed["order"]["escrow"] - 1  # yield may add
    assert result["notify"] is not None


def test_casino_export_import_and_pending_payout():
    engine = casino()
    engine.spin_slots(T, "111", 50, now=NOW, op_id="spin-x")
    clone = CasinoEngine(seed="wave29")
    clone.import_state(T, engine.export_state(T))
    assert clone.balance(T, "111") == engine.balance(T, "111")
    assert clone.stats(T, "111", now=NOW) == \
        engine.stats(T, "111", now=NOW)
    # external ledger credit failure queues, retry pays once
    balances = {"111": 10_000}
    fail = {"on": True}

    def ledger(tenant, member, delta, op_id, reason):
        if delta > 0 and fail["on"]:
            return False
        balances[member] = balances.get(member, 0) + delta
        return True

    bound = CasinoEngine(seed="led", ledger=ledger,
                         balance_fn=lambda t, m: balances.get(m, 0))
    bound.fund_house(T, 5_000_000, now=NOW, op_id="h")
    book = bound.create_book(T, "m", "M", [{"id": "a", "prob": 0.5},
                                           {"id": "b", "prob": 0.5}],
                             now=NOW, op_id="bk")
    assert book["ok"]
    bound.bet_odds(T, "111", "m", "a", 100, now=NOW, op_id="bet")
    bound.settle_book(T, "m", "a", now=NOW, op_id="settle")
    assert balances["111"] == 9900             # payout queued
    fail["on"] = False
    assert len(bound.retry_pending(T, now=NOW, op_id="r1")["paid"]) == 1
    assert balances["111"] > 9900
    assert bound.retry_pending(T, now=NOW, op_id="r2")["paid"] == []
