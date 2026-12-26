"""Septorch wave2: military HQ, recruitment, FBI heist, lockdown."""
from nomorals.arena.septorch_floor import Floor, parse_floor_text


def make(tmp_path):
    return Floor(tmp_path, price_fn=lambda: {"BTC": 1.0, "_NGN": 1400.0},
                 ngn_fn=lambda: 1400.0)


def fund(f, m, amt, now=1000.0):
    out = f.dispatch("g", m, "grant", [str(amt)], role="group_owner",
                     now=now, op_id=f"grant:{m}:{amt}:{now}")
    assert out["ok"], out


def test_hire_caps_costs_upkeep_strength_transparent(tmp_path):
    f = make(tmp_path)
    fund(f, "ada", 500_000_000)
    out = f.dispatch("g", "ada", "hire", ["bodyguard", "37"],
                     now=1000.0, op_id="h1")
    assert out["ok"] and out["result"]["forces"]["bodyguard"] == 37
    over = f.dispatch("g", "ada", "hire", ["bodyguard", "14"],
                      now=1001.0, op_id="h2")
    assert not over["ok"] and "50" in over["reply"]
    for unit, n in [("militant", 30), ("pmc", 19), ("safecracker", 7)]:
        o = f.dispatch("g", "ada", "hire", [unit, str(n)],
                       now=1002.0, op_id=f"h:{unit}")
        assert o["ok"], o
    hq = f.dispatch("g", "ada", "military", [], now=1003.0)
    assert hq["ok"] and "37/50" in hq["reply"] and "19/30" in hq["reply"]
    s = hq["result"]["strength"]
    assert s["attack"] > 0 and s["defense"] > 0
    assert s["total"] == s["attack"] + s["defense"]
    assert s["breakdown"] and hq["result"]["upkeep_day"] > 0
    assert hq["menu"]["whatsapp"]["sections"]
    # upkeep charged after a day, named in result
    later = f.dispatch("g", "ada", "military", [], now=1003.0 + 86400)
    assert later["result"]["upkeep_paid"] > 0
    # idempotent hire
    dup = f.dispatch("g", "ada", "hire", ["bodyguard", "37"],
                     now=1000.0, op_id="h1")
    assert dup.get("duplicate")


def test_armoury_levels_scifi_inventory(tmp_path):
    f = make(tmp_path)
    fund(f, "ada", 2_000_000_000)
    for i in range(20):
        o = f.dispatch("g", "ada", "armoury", ["upgrade"],
                       now=1000.0 + i, op_id=f"a{i}")
        assert o["ok"], o
    hq = f.dispatch("g", "ada", "military", [], now=2000.0)
    assert hq["result"]["armoury_level"] == 20
    assert hq["result"]["armoury_multiplier"] == 4.0
    over = f.dispatch("g", "ada", "armoury", ["upgrade"],
                      now=2001.0, op_id="aover")
    assert not over["ok"]
    buy = f.dispatch("g", "ada", "armoury", ["buy", "railgun", "5"],
                     now=2002.0, op_id="r1")
    assert buy["ok"] and buy["result"]["arsenal"]["railgun"] == 5
    over2 = f.dispatch("g", "ada", "armoury", ["buy", "railgun", "1"],
                       now=2003.0, op_id="r2")
    assert not over2["ok"] and "5" in over2["reply"]
    for item in ("emp", "mech", "apc", "gunship", "hovertank",
                 "antimatter", "satellite", "dreadnought"):
        o = f.dispatch("g", "ada", "armoury", ["buy", item, "1"],
                       now=2004.0, op_id=f"s:{item}")
        assert o["ok"], o
    hq2 = f.dispatch("g", "ada", "military", [], now=2005.0)
    assert hq2["result"]["strength"]["attack"] > 10_000


def test_clash_sequence_defense_insurance_bunker_safecracker(tmp_path):
    f = make(tmp_path)
    fund(f, "atk", 100_000_000)
    fund(f, "def", 20_000_000)
    f.dispatch("g", "def", "buy", ["safe"], now=1000.0, op_id="safe")
    f.dispatch("g", "def", "safe", ["deposit", "5000000"],
               now=1001.0, op_id="sd")
    f.dispatch("g", "def", "buy", ["insurance"], now=1002.0, op_id="ins")
    f.dispatch("g", "atk", "hire", ["pmc", "30"], now=1003.0, op_id="pmc")
    f.dispatch("g", "atk", "hire", ["militant", "50"], now=1004.0, op_id="mil")
    f.dispatch("g", "atk", "hire", ["safecracker", "15"], now=1005.0, op_id="sc")
    out = f.dispatch("g", "atk", "clash", ["@def"], now=1006.0, op_id="c1")
    assert out["ok"], out
    r = out["result"]
    assert 0 < r["win_probability"] <= 0.97
    assert r["loot_cap"] >= 50_000 + 50 * 2000 + 30 * 6000
    assert "safecrack" in r and r["record"]["wins"] + r["record"]["losses"] == 1
    if r["won"]:
        assert r["loot"] > 0 and r["insurance_reimbursed"] >= 0
    # cooldown named
    again = f.dispatch("g", "atk", "clash", ["@def"], now=1007.0, op_id="c2")
    assert not again["ok"] and "cooldown" in again["reply"].lower()
    # bunker shelter blocks clash
    fund(f, "shel", 400_000_000)
    f.dispatch("g", "shel", "buy", ["bunker"], now=1008.0, op_id="bk")
    f.dispatch("g", "shel", "bunker", ["enter"], now=1009.0, op_id="be")
    blocked = f.dispatch("g", "atk", "clash", ["@shel"],
                         now=1006.0 + 1801, op_id="c3")
    assert blocked["ok"] and blocked["result"]["blocked_by"] == "bunker"
    # rob vault grammar
    assert parse_floor_text(".rob @def vault") == ("rob", ["@def", "vault"])
    assert parse_floor_text("hire 10 militants") == ("hire", ["militant", "10"])
    assert parse_floor_text("clash with @def") == ("clash", ["@def"])


def test_bankheist_fbi_bust_sanctions_bail(tmp_path):
    f = make(tmp_path)
    fund(f, "ada", 50_000_000)
    f.dispatch("g", "ada", "buy", ["gun"], now=1000.0, op_id="gun")
    f.dispatch("g", "ada", "buyland", ["nigeria", "5"], now=1001.0, op_id="land")
    # force bust deterministically: weak forces, many attempts diff tenants
    bust = None
    for i in range(40):
        t = f"t{i}"
        f.dispatch(t, "ada", "grant", [str(5_000_000 + i * 137)], role="group_owner",
                   now=1000.0, op_id=f"g{i}")
        f.dispatch(t, "ada", "buy", ["gun"], now=1001.0, op_id=f"gun{i}")
        o = f.dispatch(t, "ada", "bankheist", [], now=1002.0, op_id=f"bh{i}")
        assert o["ok"], o
        assert 0.05 <= o["result"]["bust_probability"] <= 0.80
        if o["result"]["busted"]:
            bust = (t, o)
            break
    assert bust, "no bust in 40 seeded heists"
    t, o = bust
    r = o["result"]
    assert r["watchlist_until"] > 1002.0 + 6 * 86400
    assert r["deposit_blacklist_until"] > 1002.0 + 23 * 3600
    assert r["jailed_until"] >= 1002.0 + 1800 - 1
    assert r["icu_until"] >= 1002.0 + 1200 - 1
    assert r["forfeited"] and "FBI" in o["reply"]
    dep = f.dispatch(t, "ada", "deposit", ["100"], now=1003.0, op_id="dep")
    assert not dep["ok"]
    f.dispatch(t, "ada", "bail", [], now=1004.0, op_id="bail")
    # wallet stripped -> cannot self-bail unless funds remain; ally can
    f.dispatch(t, "ally", "grant", ["5000000"], role="group_owner",
               now=1004.0, op_id="allygrant")
    bail2 = f.dispatch(t, "ally", "bail", ["@ada"], now=1005.0, op_id="bail2")
    assert bail2["ok"], bail2
    heist = f.dispatch(t, "ada", "bankheist", [], now=1006.0, op_id="bhx")
    assert not heist["ok"] and ("watchlist" in heist["reply"].lower()
                                or "ICU" in heist["reply"])


def test_lockdown_patrol_cooldowns_warden(tmp_path):
    f = make(tmp_path)
    fund(f, "ada", 10_000_000)
    fund(f, "bola", 10_000_000)
    f.dispatch("g", "ada", "buy", ["gun"], now=1000.0, op_id="gun")
    denied = f.dispatch("g", "ada", "lockdown", ["on", "81"],
                        now=1001.0, op_id="ld0")
    assert not denied["ok"] and "warden" in denied["reply"].lower()
    on = f.dispatch("g", "ada", "lockdown", ["on", "81"],
                    role="group_owner", now=1002.0, op_id="ld1")
    assert on["ok"] and on["result"]["remaining"] >= 81 * 60 - 1
    rob = f.dispatch("g", "ada", "rob", ["@bola"], now=1003.0, op_id="rob1")
    assert not rob["ok"] and "lockdown" in rob["reply"].lower()
    assert "m" in rob["reply"]
    status = f.dispatch("g", "ada", "lockdown", ["status"], now=1004.0)
    assert status["ok"] and status["result"]["active"]
    patrol = f.dispatch("g", "ada", "patrol", [], now=1004.0)
    assert patrol["ok"] and "patrol" in patrol["reply"].lower()
    off = f.dispatch("g", "ada", "lockdown", ["off"],
                     role="group_owner", now=1005.0, op_id="ld2")
    assert off["ok"]
    rob2 = f.dispatch("g", "ada", "rob", ["@bola"], now=1006.0, op_id="rob2")
    assert rob2["ok"], rob2
    rob3 = f.dispatch("g", "ada", "rob", ["@bola"], now=1010.0, op_id="rob3")
    assert not rob3["ok"] and "cooldown" in rob3["reply"].lower()
    assert parse_floor_text(".lockdown") == ("lockdown", [])
    assert parse_floor_text(".hire pmc 5") == ("hire", ["pmc", "5"])
