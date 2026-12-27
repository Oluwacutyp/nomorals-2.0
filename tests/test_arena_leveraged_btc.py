"""Leveraged BTC desk in the core arena: fresh-quote gate,
isolated margin long/short, partial/close-all, liquidation,
wallet/portfolio integration, menu/plain-form parity, and the
spot sell-fee / avg-cost fixes.  Fake price_fn only — no
network, synthetic members, no phone numbers."""
import pytest

from nomorals.arena.commands import (
    dispatch, dispatch_menu_reply, parse_command_text)
from nomorals.arena.engine import Arena, quest_events_for
from nomorals.arena.menus import (
    build_menu, render_numbered, render_telegram,
    render_whatsapp)

T = "whatsapp:btc-desk"
NOW = 1_700_000_000.0


class FakePrice:
    """Injectable price_fn: mutable quote, counts calls."""

    def __init__(self, price=100_000.0, ts=NOW):
        self.price, self.ts = price, ts
        self.freshness = "fresh"
        self.calls = 0
        self.error = None
        self.bare = False

    def __call__(self, symbol):
        assert symbol == "BTC"
        self.calls += 1
        if self.error is not None:
            raise self.error
        if self.bare:
            return self.price
        quote = {"price": self.price, "source": "fake",
                 "freshness": self.freshness}
        if self.ts is not None:
            quote["quote_ts"] = self.ts
        return quote


@pytest.fixture()
def desk(tmp_path):
    price = FakePrice()
    arena = Arena(data_dir=tmp_path / "arena",
                  economy_dir=tmp_path / "econ",
                  price_fn=price)
    arena.economy.verify_member(T, "ada")
    assert arena.economy.award(
        T, "ada", 100_000, "fund", ref="test", now=NOW,
        op_id="fund-ada") is not None
    # zero tax unless a test says otherwise: exact money math
    out = arena.configure(
        T, "boss", "group_admin",
        {"governance": {"tax_rate_pct": 0}}, now=NOW)
    assert out["ok"], out
    return arena, price


def balance(arena, member="ada", now=NOW):
    return arena.wallet(T, member, now=now)["wallet"]


def test_long_open_math_and_exactly_once(desk):
    arena, _ = desk
    out = arena.open_btc_position(T, "ada", "long", 1000, 10,
                                  now=NOW, op_id="open-1")
    assert out["ok"], out
    assert out["exposure"] == 10_000
    assert out["units"] == 0.1
    assert out["entry_price"] == 100_000
    # maintenance 10% of margin: liq = entry*(1-0.9/10)
    assert out["liquidation_price"] == 91_000
    assert out["fee"] == 100  # 1% of exposure
    assert balance(arena) == 100_000 - 1100
    replay = arena.open_btc_position(T, "ada", "long", 1000,
                                     10, now=NOW, op_id="open-1")
    assert replay["duplicate"] is True
    assert replay["position"]["id"] == out["position"]["id"]
    assert balance(arena) == 100_000 - 1100
    assert arena.btc_positions(T, "ada", now=NOW)["count"] == 1


def test_short_profit_partial_then_close_all(desk):
    arena, price = desk
    out = arena.btc_short(T, "ada", 1000, 10, now=NOW,
                          op_id="short-1")
    assert out["liquidation_price"] == 109_000
    price.price, price.ts = 90_000.0, NOW + 60
    view = arena.btc_positions(T, "ada", now=NOW + 60)
    assert view["unrealized_pnl"] == 1000
    assert view["equity"] == 2000
    half = arena.close_btc_position(
        T, "ada", fraction=0.5, now=NOW + 60, op_id="close-1")
    assert half["ok"], half
    # margin 500 + PnL 500 - close fee 45 (1% of 0.05*90000)
    assert half["payout"] == 955
    assert half["realized_pnl"] == 500 - 50 - 45
    rem = half["remaining"]
    assert rem["margin"] == 500 and rem["units"] == 0.05
    assert rem["liquidation_price"] == 109_000
    replay = arena.close_btc_position(
        T, "ada", fraction=0.5, now=NOW + 60, op_id="close-1")
    assert replay["duplicate"] is True
    rest = arena.close_all_btc_positions(
        T, "ada", now=NOW + 60, op_id="close-2")
    assert rest["count"] == 1 and rest["payout"] == 955
    assert balance(arena, now=NOW + 60) == \
        100_000 - 1100 + 955 + 955
    assert arena.btc_positions(T, "ada", now=NOW + 60)[
        "count"] == 0
    again = arena.close_all_btc_positions(
        T, "ada", now=NOW + 60, op_id="close-3")
    assert again["reason"] == "no_btc_positions"


def test_tax_on_net_profit(desk):
    arena, price = desk
    arena.configure(T, "boss", "group_admin",
                    {"governance": {"tax_rate_pct": 10}},
                    now=NOW)
    arena.btc_long(T, "ada", 1000, 10, now=NOW, op_id="tax-1")
    price.price, price.ts = 110_000.0, NOW + 60
    out = arena.close_btc_position(T, "ada", now=NOW + 60,
                                   op_id="tax-2")
    # PnL 1000 - open fee 100 - close fee 110 = 790; tax 10%
    assert out["realized_pnl"] == 790
    assert out["tax"] == 79
    assert out["payout"] == 1000 + 1000 - 110


def test_fresh_gate_named_refusals_move_nothing(desk):
    arena, price = desk
    price.ts = NOW - 3600  # stale by timestamp
    out = arena.btc_long(T, "ada", 1000, 10, now=NOW,
                         op_id="stale-1")
    assert out["ok"] is False
    assert out["reason"] == "btc_price_stale"
    price.ts, price.freshness = None, "unknown"
    out = arena.btc_long(T, "ada", 1000, 10, now=NOW,
                         op_id="unknown-1")
    assert out["reason"] == "btc_price_unknown_freshness"
    price.error = RuntimeError("feed down")
    out = arena.btc_long(T, "ada", 1000, 10, now=NOW,
                         op_id="down-1")
    assert out["reason"] == "btc_price_unavailable"
    assert balance(arena) == 100_000
    # a refused quote is not receipted: same op_id trades
    # once a fresh price serves
    price.error, price.ts, price.freshness = None, NOW, "fresh"
    out = arena.btc_long(T, "ada", 1000, 10, now=NOW,
                         op_id="stale-1")
    assert out["ok"], out
    # bare injected price is an explicit fresh price
    price.bare = True
    assert arena.btc_quote(T, now=NOW)["ok"]


def test_tenant_caps_and_uncapped_default(desk):
    arena, _ = desk
    # no artificial ceiling by default: 50x opens
    out = arena.btc_long(T, "ada", 100, 50, now=NOW,
                         op_id="cap-0")
    assert out["ok"], out
    arena.close_all_btc_positions(T, "ada", now=NOW,
                                  op_id="cap-0c")
    cfg = arena.configure(
        T, "boss", "group_admin",
        {"markets": {"btc_max_leverage": 20,
                     "btc_max_margin": 1500,
                     "btc_max_exposure": 12_000,
                     "btc_max_positions": 1}}, now=NOW)
    assert cfg["ok"], cfg
    assert arena.btc_long(T, "ada", 100, 21, now=NOW,
                          op_id="cap-1")["reason"] == \
        "btc_leverage_cap"
    assert arena.btc_long(T, "ada", 2000, 5, now=NOW,
                          op_id="cap-2")["reason"] == \
        "btc_margin_cap"
    assert arena.btc_long(T, "ada", 1000, 13, now=NOW,
                          op_id="cap-3")["reason"] == \
        "btc_exposure_cap"
    assert arena.btc_long(T, "ada", 1000, 10, now=NOW,
                          op_id="cap-4")["ok"]
    assert arena.btc_short(T, "ada", 100, 2, now=NOW,
                           op_id="cap-5")["reason"] == \
        "btc_position_cap"
    # admin clears a cap back to uncapped
    arena.configure(T, "boss", "group_admin",
                    {"markets": {"btc_max_positions": None}},
                    now=NOW)
    assert arena.btc_short(T, "ada", 100, 2, now=NOW,
                           op_id="cap-6")["ok"]


def test_liquidation_sweep_exactly_once(desk):
    arena, price = desk
    arena.btc_long(T, "ada", 1000, 10, now=NOW, op_id="liq-1")
    price.price, price.ts = 91_000.0, NOW + 60
    out = arena.check_btc_liquidations(T, now=NOW + 60,
                                       op_id="sweep-1")
    assert out["count"] == 1
    gone = out["liquidated"][0]
    # equity at liq = maintenance 100, close fee 91 -> 9 back
    assert gone["liquidated"] is True and gone["payout"] == 9
    assert out["notify"][0]["kind"] == "arena_btc_liquidation"
    assert "ada" not in out["notify"][0]["text"]
    replay = arena.check_btc_liquidations(T, now=NOW + 60,
                                          op_id="sweep-1")
    assert replay["duplicate"] is True
    again = arena.check_btc_liquidations(T, now=NOW + 60,
                                         op_id="sweep-2")
    assert again["count"] == 0
    assert balance(arena, now=NOW + 60) == 100_000 - 1100 + 9
    # gap straight through: payout floors at 0, deficit named
    arena.btc_long(T, "ada", 1000, 10, now=NOW + 60,
                   op_id="liq-2")
    price.price, price.ts = 50_000.0, NOW + 120
    view = arena.btc_positions(T, "ada", now=NOW + 120)
    assert view["count"] == 0
    assert view["liquidated"][0]["payout"] == 0
    assert view["liquidated"][0]["deficit"] > 0


def test_wallet_portfolio_integration_and_stale_read(desk):
    arena, price = desk
    arena.btc_long(T, "ada", 1000, 10, now=NOW, op_id="wp-1")
    price.price, price.ts = 110_000.0, NOW + 60
    wallet = arena.wallet(T, "ada", now=NOW + 60)
    assert wallet["wallet"] == 100_000 - 1100
    assert wallet["btc_margin"] == 1000
    assert wallet["btc_equity"] == 2000
    assert wallet["btc_unrealized_pnl"] == 1000
    # net worth: wallet + equity (margin not double-counted)
    assert wallet["net_worth"] == 100_000 - 1100 + 2000
    portfolio = arena.portfolio(T, "ada", now=NOW + 60)
    assert portfolio["btc_equity"] == 2000
    assert portfolio["total_value"] == 2000
    assert portfolio["total_pnl"] == 900  # net of open fee
    # stale feed: reads answer at last known price, named,
    # and nothing settles
    price.ts = NOW - 7200
    wallet = arena.wallet(T, "ada", now=NOW + 120)
    assert wallet["btc_price_status"] == "stale"
    assert wallet["btc_equity"] == 2000
    view = arena.btc_positions(T, "ada", now=NOW + 120)
    assert view["price_status"] == "stale"
    assert view["count"] == 1 and view["liquidated"] == []
    # no positions -> wallet never calls the price feed
    arena2_price_calls = price.calls
    arena.wallet(T, "bola", now=NOW + 120)
    assert price.calls == arena2_price_calls


def test_spot_sell_fee_once_and_avg_cost_includes_fee(desk):
    arena, _ = desk
    buy = arena.buy_asset(T, "ada", "DVN", 10, now=NOW,
                          op_id="spot-buy")
    assert buy["ok"], buy
    assert buy["holding"]["avg_cost"] == pytest.approx(
        (buy["cost"] + buy["fee"]) / 10)
    before = balance(arena)
    sell = arena.sell_asset(T, "ada", "DVN", 10, now=NOW,
                            op_id="spot-sell")
    assert sell["ok"], sell
    # proceeds already net of fee; wallet rises by exactly
    # proceeds (tax is 0 here), never proceeds - fee again
    assert balance(arena) - before == sell["proceeds"]
    assert sell["proceeds"] > 0 and sell["fee"] >= 0


def test_plain_forms_and_dispatch(desk):
    arena, _ = desk
    for text, args in (
            ("long BTC 500 10x", ["btc", "long", "500", "10x"]),
            ("short 500 BTC 10x",
             ["btc", "short", "500", "10x"]),
            ("close BTC 50%", ["btc", "close", "50%"]),
            ("close long BTC", ["btc", "close", "long"]),
            ("btc positions", ["btc", "positions"])):
        parsed = parse_command_text(text)
        assert parsed["command"] == "arena_markets", text
        assert parsed["args"] == args, text
    out = dispatch(arena, T, "ada", "arena_markets",
                   ["btc", "long", "500", "10x"], now=NOW,
                   op_id="plain-1")
    assert out["ok"], out
    assert "Long BTC opened" in out["reply"]
    assert "ada" not in out["reply"]
    out = dispatch(arena, T, "ada", "arena_markets",
                   ["btc", "close", "50%"], now=NOW,
                   op_id="plain-2")
    assert out["ok"] and out["result"]["fraction"] == 0.5
    out = dispatch(arena, T, "ada", "arena_markets",
                   ["btc", "close", "all"], now=NOW,
                   op_id="plain-3")
    assert out["ok"] and out["result"]["count"] == 1
    # desk trades prove quest trade progress
    events = quest_events_for(
        "arena_markets", "ada", {"ok": True},
        ("btc", "long", "500", "10x"))
    assert {e["event"] for e in events} == {"trade", "markets"}
    assert all(e["mutating"] for e in events)


def test_crypto_desk_menu_same_ids_every_surface(desk):
    arena, _ = desk
    menu = build_menu("crypto_desk")
    ids = menu.action_ids()
    assert ids == ["btc_long", "btc_short", "btc_positions",
                   "btc_close_all", "crypto_prices",
                   "portfolio", "markets_menu", "home"]
    wa = render_whatsapp(menu)
    assert [r["id"] for r in wa["rows"]] == \
        [f"arena:{i}" for i in ids]
    tg = render_telegram(menu)
    assert [b["callback_data"] for row in tg["keyboard"]
            for b in row] == [f"arena:{i}" for i in ids]
    numbered = render_numbered(menu)
    for n, action in enumerate(menu.actions, 1):
        assert f"{n}. {action.label}" in numbered
    # markets + wallet doors open the desk menu
    for door in ("markets_menu", "wallet"):
        assert "crypto_desk" in build_menu(door).action_ids()
    opened = arena.open_menu(T, "ada", "markets_menu",
                             now=NOW, op_id="menu-1")
    assert opened["ok"]
    desk_menu = dispatch_menu_reply(
        arena, T, "ada", "arena:crypto_desk", now=NOW,
        op_id="menu-2")
    assert desk_menu["opened_menu"] == "crypto_desk"
    # numbered tap on Long starter ticket really trades it
    out = dispatch_menu_reply(arena, T, "ada", "1", now=NOW,
                              op_id="menu-3")
    assert out["ok"], out
    assert out["action"] == "btc_long"
    assert out["result"]["margin"] == 100
    assert out["result"]["leverage"] == 5
    # reopen and tap positions by button payload
    arena.open_menu(T, "ada", "crypto_desk", now=NOW,
                    op_id="menu-4")
    out = dispatch_menu_reply(arena, T, "ada",
                              "arena:btc_positions", now=NOW,
                              op_id="menu-5")
    assert out["ok"] and out["result"]["count"] == 1
    assert "BTC desk" in out["reply"]


def test_default_price_fn_is_market_data_quote(desk):
    arena, _ = desk
    assert arena.price_fn is not None  # injected here
    bare = Arena(data_dir=desk[0].data_dir.parent / "bare",
                 economy_dir=desk[0].data_dir.parent / "bare-e")
    assert bare.price_fn is None  # lazy market_data default
    markets = arena.markets(T, "crypto", now=NOW)
    assert markets["btc_desk"]["asset"] == "BTC"
    assert markets["btc_desk"]["max_leverage"] is None


def test_settle_daily_cap_refusal_moves_nothing(desk):
    # Breaker: cap check must run BEFORE payout (mirror spot
    # sell); a daily_cap refusal leaves wallet + position
    # untouched and cannot be looped to mint.
    arena, price = desk
    arena.configure(T, "boss", "group_admin",
                    {"daily_caps": {"market_gain": 0}},
                    now=NOW)
    arena.btc_long(T, "ada", 1000, 10, now=NOW, op_id="cap-o")
    price.price, price.ts = 110_000.0, NOW + 60
    before = balance(arena, now=NOW + 60)
    for op in ("cap-c1", "cap-c2"):
        out = arena.close_btc_position(
            T, "ada", now=NOW + 60, op_id=op)
        assert out["ok"] is False
        assert out["reason"] == "daily_cap"
        assert balance(arena, now=NOW + 60) == before
        view = arena.btc_positions(T, "ada", now=NOW + 60)
        assert view["count"] == 1
        assert view["positions"][0]["margin"] == 1000
    # cap cleared: the same close now settles exactly once
    arena.configure(T, "boss", "group_admin",
                    {"daily_caps": {"market_gain": None}},
                    now=NOW + 60)
    out = arena.close_btc_position(T, "ada", now=NOW + 60,
                                   op_id="cap-c3")
    assert out["ok"] and out["payout"] == 1890
    assert balance(arena, now=NOW + 60) == before + 1890


def test_close_all_cap_preflight_no_partial_settle(desk):
    # Room for only part of the first profit: the batch
    # refusal lands before ANY position settles.
    arena, price = desk
    arena.btc_long(T, "ada", 1000, 10, now=NOW, op_id="ca-o1")
    arena.btc_long(T, "ada", 1000, 10, now=NOW, op_id="ca-o2")
    arena.configure(T, "boss", "group_admin",
                    {"daily_caps": {"market_gain": 10}},
                    now=NOW)
    price.price, price.ts = 110_000.0, NOW + 60
    before = balance(arena, now=NOW + 60)
    out = arena.close_all_btc_positions(
        T, "ada", now=NOW + 60, op_id="ca-c1")
    assert out["ok"] is False and out["reason"] == "daily_cap"
    assert balance(arena, now=NOW + 60) == before
    assert arena.btc_positions(T, "ada", now=NOW + 60)[
        "count"] == 2


def test_partial_close_proportional_rounds_to_zero_refuses(desk):
    arena, _ = desk
    # margin-1 partial: no crash, no forced 1, no mint —
    # named refusal, position intact, full close still works
    arena.btc_long(T, "ada", 1, 10, now=NOW, op_id="m1-o")
    before = balance(arena)
    out = arena.close_btc_position(
        T, "ada", fraction=0.5, now=NOW, op_id="m1-c1")
    assert out["ok"] is False
    assert out["reason"] == "btc_fraction_too_small"
    assert balance(arena) == before
    view = arena.btc_positions(T, "ada", now=NOW)
    assert view["count"] == 1
    assert view["positions"][0]["margin"] == 1
    out = arena.close_btc_position(T, "ada", now=NOW,
                                   op_id="m1-c2")
    assert out["ok"] and out["payout"] == 1
    # micro-fraction of a big margin rounds to 0: refused,
    # never forced to 1 spark
    arena.btc_long(T, "ada", 1000, 10, now=NOW, op_id="mf-o")
    before = balance(arena)
    out = arena.close_btc_position(
        T, "ada", fraction=0.0004, now=NOW, op_id="mf-c1")
    assert out["reason"] == "btc_fraction_too_small"
    assert balance(arena) == before
    assert arena.btc_positions(T, "ada", now=NOW)[
        "positions"][0]["margin"] == 1000
    # a fraction that rounds to exactly 1 settles exactly 1
    out = arena.close_btc_position(
        T, "ada", fraction=0.001, now=NOW, op_id="mf-c2")
    assert out["ok"] and out["margin_returned"] == 1
    assert out["remaining"]["margin"] == 999


def test_tiny_leverage_zero_units_refused_before_debit(desk):
    arena, _ = desk
    before = balance(arena)
    out = arena.btc_long(T, "ada", 1, 0.000001, now=NOW,
                         op_id="tiny-1")
    assert out["ok"] is False
    assert out["reason"] == "btc_units_too_small"
    assert balance(arena) == before  # no debit taken
    assert arena.btc_positions(T, "ada", now=NOW)["count"] == 0
    # tiny but representable units still open (no blanket ban)
    out = arena.btc_long(T, "ada", 1, 0.01, now=NOW,
                         op_id="tiny-2")
    assert out["ok"] and out["units"] > 0
