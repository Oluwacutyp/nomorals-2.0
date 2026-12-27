"""Wave10 slots: one edited message vs Septorch 3-message flow."""
from nomorals.arena.septorch_floor import FLOOR_COMMANDS, Floor, parse_floor_text


def _f(tmp_path):
    return Floor(tmp_path, price_fn=lambda: {"_NGN": 1395.4},
                 ngn_fn=lambda: 1395.4)


def _rich(f, amt=5_020_223, now=1000.0):
    f.dispatch("g", "ada", "grant", [str(amt)],
               role="group_owner", now=now, op_id="grant1")


def test_slots_one_message_animation_card_buttons(tmp_path):
    f = _f(tmp_path)
    _rich(f)
    out = f.dispatch("g", "ada", "slots", ["10000"],
                     now=2000.0, op_id="spin1")
    assert out["ok"], out
    r = out["result"]
    assert r["messages"] == 1 and r["edit_in_place"] is True
    assert len(r["frames"]) >= 3
    assert r["frames"][-1]["reels"] == r["reels"]
    assert r["card"]["wager"] == 10000
    assert r["card"]["balance"] == r["wallet"]
    assert "jackpot_pool" in r and "streak" in r
    assert "near_miss" in r
    labels = [row["title"] for s in
              out["menu"]["whatsapp"]["sections"]
              for row in s["rows"]]
    assert any("Spin" in x for x in labels)
    assert any("Forbes" in x for x in labels)
    tg = [b["text"] for row in
          out["menu"]["telegram"]["inline_keyboard"] for b in row]
    assert any("Spin" in x for x in tg)
    # wallet reconciles exactly
    assert r["wallet"] == 5_020_223 - 10000 + r["payout"]


def test_slots_wider_bet_and_idempotent(tmp_path):
    f = _f(tmp_path)
    _rich(f, amt=10_000_000)
    # Septorch caps 15,000; Devon takes 100,000
    out = f.dispatch("g", "ada", "slots", ["100000"],
                     now=2000.0, op_id="big1")
    assert out["ok"], out
    dup = f.dispatch("g", "ada", "slots", ["100000"],
                     now=2000.0, op_id="big1")
    assert dup.get("duplicate") is True
    assert dup["result"]["wallet"] == out["result"]["wallet"]
    assert dup["menu"] == out["menu"]
    for bad in ("50", "2000000", "abc"):
        no = f.dispatch("g", "ada", "slots", [bad], now=3000.0,
                        op_id=f"bad{bad}")
        assert not no["ok"] and "100" in no["reply"]


def test_slotodds_disclosed_and_jackpot_grows(tmp_path):
    f = _f(tmp_path)
    _rich(f, amt=10_000_000)
    odds = f.dispatch("g", "ada", "slotodds", [], now=1000.0)
    assert odds["ok"]
    assert "RTP" in odds["reply"] and "👑" in odds["reply"]
    assert odds["result"]["rtp"]["house_edge_pct"] > 0
    before = odds["result"]["jackpot_pool"]
    out = f.dispatch("g", "ada", "slots", ["10000"],
                     now=2000.0, op_id="j1")
    if not out["result"]["jackpot_won"]:
        assert out["result"]["jackpot_pool"] == before + 200


def test_slots_nl_dot_and_tap(tmp_path):
    assert parse_floor_text(".slots 10000") == ("slots",
                                                ["10000"])
    assert parse_floor_text("spin slots 10000") == (
        "slots", ["10000"])
    assert parse_floor_text("slots odds") == ("slotodds", [])
    assert parse_floor_text("floor:slots:10000") == (
        "slots", ["10000"])
    f = _f(tmp_path)
    _rich(f)
    out = f.dispatch("g", "ada", "floor:slots:10000", [],
                     now=2000.0, op_id="tap1")
    assert out["ok"] and out["result"]["bet"] == 10000


def test_wave10_census_wiring():
    for cmd in ("slots", "slotodds"):
        assert cmd in FLOOR_COMMANDS, cmd
    from nomorals.arena.binding import FLOOR_KINDS
    assert len(FLOOR_KINDS) == len(FLOOR_COMMANDS) == 299
    assert len(FLOOR_COMMANDS) == len(set(FLOOR_COMMANDS))
