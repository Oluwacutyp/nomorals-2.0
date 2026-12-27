"""Septorch floor: Devon composed organ beats Season 3 list."""

from nomorals.arena.septorch_floor import Floor, parse_floor_text

PRICES = {"BTC": 49414.0, "ETH": 1579.43, "SOL": 60.25,
          "BNB": 466.93, "DOGE": 0.0492, "EURUSD": 1.08,
          "GBPUSD": 1.27, "USDJPY": 155.0, "AAPL": 230.0,
          "TSLA": 250.0, "NVDA": 140.0, "SPX": 5900.0}


def make(tmp_path, prices=None, ngn=1395.4):
    box = {"prices": dict(prices or PRICES), "ngn": ngn}
    floor = Floor(tmp_path, price_fn=lambda: dict(box["prices"]),
                  ngn_fn=lambda: box["ngn"])
    return floor, box


def fund(floor, tenant, member, amount, now=1000.0):
    out = floor.dispatch(tenant, member, "grant", [str(amount)],
                         role="group_owner", now=now,
                         op_id=f"grant:{member}:{amount}:{now}")
    assert out["ok"], out
    return out


def test_live_exchange_ngn_leverage_long_short(tmp_path):
    floor, box = make(tmp_path)
    fund(floor, "g", "ada", 100_000)
    board = floor.dispatch("g", "ada", "crypto", [], now=1000.0)
    assert board["ok"] and "49,414" in board["reply"]
    assert "₦" in board["reply"] and "1,395.4" in board["reply"]
    assert board["menu"]["whatsapp"]["type"] == "list"
    assert board["menu"]["telegram"]["inline_keyboard"]
    out = floor.dispatch("g", "ada", "buycrypto",
                         ["BTC", "5000", "2x"], now=1001.0,
                         op_id="op1")
    assert out["ok"], out
    box["prices"]["BTC"] = 54355.4  # +10%
    close = floor.dispatch("g", "ada", "sellcrypto", ["all"],
                           now=1002.0, op_id="op2")
    assert close["ok"] and close["result"]["pnl"] == 1000
    # short profits when price falls; leverage capped at 5
    bad = floor.dispatch("g", "ada", "trade",
                         ["short", "BTC", "5000", "9x"],
                         now=1003.0, op_id="op3")
    assert not bad["ok"] and "5x" in bad["reply"]
    short = floor.dispatch("g", "ada", "trade",
                           ["short", "ETH", "10000", "5x"],
                           now=1004.0, op_id="op4")
    assert short["ok"]
    box["prices"]["ETH"] *= 0.9
    pf = floor.dispatch("g", "ada", "portfolio", [], now=1005.0)
    assert pf["result"]["unrealised_pnl"] == 5000


def test_stale_prices_labelled_not_faked(tmp_path):
    def boom():
        raise RuntimeError("down")
    floor = Floor(tmp_path, price_fn=boom, ngn_fn=lambda: 1400.0)
    out = floor.dispatch("g", "ada", "crypto", [], now=1000.0)
    assert not out["ok"] and "unavailable" in out["reply"]


def test_shop_inflation_quickbuy_nuke_insurance_bunker_icu(tmp_path):
    floor, _ = make(tmp_path)
    for m, amt in [("launcher", 2_000_000_000), ("rich", 10_000_000),
                   ("insured", 10_040_600), ("sheltered", 400_000_000)]:
        fund(floor, "g", m, amt)
    shop = floor.dispatch("g", "rich", "shop", [], now=1000.0)
    assert shop["ok"] and "INFLATION" in shop["reply"]
    assert shop["menu"]["whatsapp"]["sections"]
    for m, item in [("launcher", "nuke"), ("insured", "insurance"),
                    ("sheltered", "bunker")]:
        out = floor.dispatch("g", m, "buy", [item], now=1001.0,
                             op_id=f"buy:{m}")
        assert out["ok"], out
    floor.dispatch("g", "sheltered", "bunker", ["enter"],
                   now=1002.0, op_id="enter")
    boom = floor.dispatch("g", "launcher", "nuke", [], now=1003.0,
                          op_id="boom")
    assert boom["ok"], boom
    rows = {r["member"]: r for r in boom["result"]["casualties"]}
    assert rows["rich"]["lost"] == 5_000_000
    assert rows["insured"]["reimbursed"] == 4_000_000
    assert rows["insured"]["net_lost"] == 1_000_000
    assert "sheltered" not in rows
    assert boom["result"]["bounty"] + boom["result"]["burned"] \
        == boom["result"]["total_lost"]
    # ICU locks play, treatment discharges, ally can pay
    locked = floor.dispatch("g", "rich", "buycrypto",
                            ["BTC", "100"], now=1004.0, op_id="x")
    assert not locked["ok"] and "ICU" in locked["reply"]
    heal = floor.dispatch("g", "launcher", "treatment",
                          ["@rich"], now=1005.0, op_id="heal")
    assert heal["ok"]
    free = floor.dispatch("g", "rich", "wallet", [], now=1006.0)
    assert free["ok"]


def test_support_state_aware_and_declines_wipe(tmp_path):
    floor, _ = make(tmp_path)
    fund(floor, "g", "cana", 92_300_000)
    floor.dispatch("g", "cana", "buyland", ["monaco", "85"],
                   now=1000.0, op_id="land")
    out = floor.dispatch(
        "g", "cana", "support",
        ["those", "people", "wey", "get", "up", "to", "1m", "doss", "delete", "am"],
        now=1001.0, op_id="sup1")
    assert out["ok"] and out["result"]["decision"] == "declined"
    assert "49" in out["reply"] and "85" in out["reply"]
    out2 = floor.dispatch(
        "g", "cana", "support",
        ["the", "time", "I", "make", "my", "first", "billions", "na", "that", "time", "them", "restart", "abi"], now=1002.0, op_id="sup2")
    assert out2["result"]["state"]["land_plots"] == 85
    assert "safe" in out2["reply"].lower()


def test_land_rent_rob_shoot_defence_tools(tmp_path):
    floor, _ = make(tmp_path)
    fund(floor, "g", "ada", 5_000_000)
    fund(floor, "g", "bola", 5_000_000)
    land = floor.dispatch("g", "ada", "buyland",
                          ["southafrica", "10"], now=1000.0,
                          op_id="l1")
    assert land["ok"] and land["result"]["plots"] > 0
    estate = floor.dispatch("g", "ada", "buy", ["penthouse"],
                            now=1001.0, op_id="e1")
    assert estate["ok"]
    rent = floor.dispatch("g", "ada", "rent", [],
                          now=1000.0 + 86400, op_id="r1")
    assert rent["ok"] and rent["result"]["collected"] > 0
    floor.dispatch("g", "bola", "buy", ["vest"], now=1002.0,
                   op_id="v1")
    floor.dispatch("g", "ada", "buy", ["gun"], now=1002.0,
                   op_id="g1")
    shot = floor.dispatch("g", "ada", "shoot", ["@bola"],
                          now=1003.0, op_id="s1")
    assert shot["ok"] and shot["result"]["blocked_by"] == "vest"
    for item in ("rod", "pickaxe", "drone", "bodyguard"):
        out = floor.dispatch("g", "ada", "buy", [item],
                             now=1004.0, op_id=f"b:{item}")
        assert out["ok"], out
    fish = floor.dispatch("g", "ada", "fish", [], now=1005.0,
                          op_id="f1")
    assert fish["ok"] and fish["result"]["earned"] > 0
    mine = floor.dispatch("g", "ada", "mine", [], now=1006.0,
                          op_id="m1")
    assert mine["ok"] and mine["result"]["earned"] > 0


def test_nl_and_dot_commands_and_idempotency(tmp_path):
    assert parse_floor_text(".buycrypto BTC 5000 2x") == \
        ("buycrypto", ["BTC", "5000", "2x"])
    assert parse_floor_text("buy bitcoin with 5000 at 2x leverage") \
        == ("buycrypto", ["BTC", "5000", "2x"])
    assert parse_floor_text("short ethereum 10000 5x")[0] == "trade"
    assert parse_floor_text("nuke the group") == ("nuke", [])
    assert parse_floor_text("support my balance disappeared")[0] \
        == "support"
    floor, _ = make(tmp_path)
    fund(floor, "g", "ada", 100_000)
    a = floor.dispatch("g", "ada", "buycrypto", ["BTC", "5000"],
                       now=1000.0, op_id="same")
    b = floor.dispatch("g", "ada", "buycrypto", ["BTC", "5000"],
                       now=1000.0, op_id="same")
    assert a["ok"] and b.get("duplicate")
    pf = floor.dispatch("g", "ada", "portfolio", [], now=1001.0)
    assert len(pf["result"]["positions"]) == 1


def test_wallet_bank_vault(tmp_path):
    floor, _ = make(tmp_path)
    fund(floor, "g", "ada", 200_000)
    # No safe to buy: .safe/.vault is the ungated Personal
    # Vault, one balance with .deposit/.withdraw/.bank.
    refused = floor.dispatch("g", "ada", "buy", ["safe"],
                             now=1000.0, op_id="safe")
    assert not refused["ok"]
    assert "Personal Vault" in refused["reply"]
    floor.dispatch("g", "ada", "deposit", ["40000"], now=1001.0,
                   op_id="d1")
    floor.dispatch("g", "ada", "safe", ["deposit", "30000"],
                   now=1002.0, op_id="d2")
    w = floor.dispatch("g", "ada", "wallet", [], now=1003.0)
    assert w["result"]["wallet"] == 130_000
    assert w["result"]["bank"] == 70_000
    assert w["result"]["vault"] == 70_000
    assert w["result"]["locked"] == 70_000
    assert w["result"]["safe"] == w["result"]["bank"]
    assert "Personal Vault" in w["reply"]
    out = floor.dispatch("g", "ada", "withdraw", ["all"],
                         now=1004.0, op_id="w1")
    assert out["ok"] and out["result"]["bank"] == 0
    assert out["result"]["vault"] == 0


def test_binding_routes_floor_verbs(tmp_path):
    from nomorals.arena.binding import (
        ArenaCommandContext,
        classify_arena_verb,
        handle_arena_command,
    )
    from nomorals.arena.engine import Arena
    assert classify_arena_verb("floor_shop") == "arena_floor_shop"
    assert classify_arena_verb("floor_nuke") == "arena_floor_nuke"
    arena = Arena(data_dir=tmp_path / "arena",
                  economy_dir=tmp_path / "econ")
    ctx = ArenaCommandContext(platform="whatsapp",
                              chat_id="g1", chat_kind="group",
                              sender_id="ada", is_group_owner=True,
                              message_id="m1")
    out = handle_arena_command("arena", "floor_shop", ctx,
                               arena=arena, now=1000.0)
    assert out is not None and out.ok
    assert "INFLATION" in out.reply and out.menu
