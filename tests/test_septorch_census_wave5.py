"""Wave5 census: help centre + games/economy/family/federation."""
from nomorals.arena.septorch_floor import Floor, parse_floor_text

DAY = 86400.0


def _f(tmp_path):
    return Floor(tmp_path, price_fn=lambda: {"_NGN": 1395.4},
                 ngn_fn=lambda: 1395.4)


def _rich(f, m="ada", amt=100_000_000, now=1000.0):
    f.dispatch("g", m, "grant", [str(amt)], role="group_owner",
               now=now, op_id=f"g:{m}:{now}")


def test_help_one_message_paginated_buttons_numbered_direct(tmp_path):
    f = _f(tmp_path)
    out = f.dispatch("g", "ada", "help", [], now=1000.0)
    assert out["ok"], out
    r = out["result"]
    assert r["messages"] == 1 and r["edit_in_place"] is True
    assert r["pages"] >= 2 and r["page"] == 1
    rows = out["menu"]["whatsapp"]["sections"][0]["rows"]
    numbered = out["menu"]["numbered"]
    assert len(rows) == len(numbered)
    assert rows[0]["title"] in numbered[0]
    assert "${prefix}" not in out["reply"]
    page2 = f.dispatch("g", "ada", "help", ["2"], now=1001.0)
    assert page2["result"]["page"] == 2
    assert page2["reply"] != out["reply"]
    direct = f.dispatch("g", "ada", "help", ["crash"], now=1002.0)
    assert direct["ok"] and ".crash" in direct["reply"]
    assert direct["result"]["messages"] == 1
    cat = f.dispatch("g", "ada", "help", ["games"], now=1003.0)
    assert cat["ok"] and cat["result"]["category"] == "games"
    assert parse_floor_text(".help crash") == ("help", ["crash"])
    assert parse_floor_text(".menu") == ("menu", [])


def test_register_daily_weekly_checkin_quest(tmp_path):
    f = _f(tmp_path)
    reg = f.dispatch("g", "ada", "register", [], now=1000.0,
                     op_id="reg1")
    assert reg["ok"] and reg["result"]["welcome_bonus"] == 2500
    again = f.dispatch("g", "ada", "register", [], now=1001.0,
                       op_id="reg2")
    assert not again["ok"]
    d = f.dispatch("g", "ada", "daily", [], now=1002.0, op_id="d1")
    assert d["ok"] and d["result"]["amount"] > 0
    d2 = f.dispatch("g", "ada", "daily", [], now=1003.0, op_id="d2")
    assert not d2["ok"] and "left" in d2["reply"]
    w = f.dispatch("g", "ada", "weekly", [], now=1004.0, op_id="w1")
    assert w["ok"] and w["result"]["amount"] > d["result"]["amount"]
    c = f.dispatch("g", "ada", "checkin", [], now=1005.0,
                   op_id="c1")
    assert c["ok"] and c["result"]["streak"] >= 1
    q = f.dispatch("g", "ada", "quest", [], now=1006.0)
    assert q["ok"] and q["result"]["steps"]
    assert parse_floor_text("claim daily") == ("daily", [])


def test_work_jobs_apply_loan_repay(tmp_path):
    f = _f(tmp_path)
    _rich(f, amt=1000)
    jobs = f.dispatch("g", "ada", "jobs", [], now=1000.0)
    assert jobs["ok"] and jobs["result"]["jobs"]
    app = f.dispatch("g", "ada", "apply", ["driver"], now=1001.0,
                     op_id="a1")
    assert app["ok"] and app["result"]["job"] == "driver"
    work = f.dispatch("g", "ada", "work", [], now=1002.0,
                      op_id="wk1")
    assert work["ok"] and work["result"]["pay"] > 0
    loan = f.dispatch("g", "ada", "loan", ["20000"], now=1003.0,
                      op_id="l1")
    assert loan["ok"] and loan["result"]["debt"] > 20000
    repay = f.dispatch("g", "ada", "repay", ["all"], now=1004.0,
                       op_id="r1")
    assert repay["ok"] and repay["result"]["debt"] == 0
    assert parse_floor_text(".work") == ("work", [])


def test_crash_rain_grab_odds_matchbet(tmp_path):
    f = _f(tmp_path)
    _rich(f)
    crash = f.dispatch("g", "ada", "crash", ["5000", "2.5x"],
                       now=1000.0, op_id="cr1")
    assert crash["ok"], crash
    assert crash["result"]["crash_point"] >= 1.0
    assert crash["result"]["house_edge"] > 0
    rain = f.dispatch("g", "ada", "rain", ["100000", "10"],
                      now=1001.0, op_id="rain1")
    assert rain["ok"] and rain["result"]["shares"] == 10
    grab = f.dispatch("g", "bola", "grab", [], now=1002.0,
                      op_id="grab1")
    assert grab["ok"] and grab["result"]["amount"] == 10000
    grab2 = f.dispatch("g", "bola", "grab", [], now=1003.0,
                       op_id="grab2")
    assert not grab2["ok"]
    odds = f.dispatch("g", "ada", "odds", ["epl"], now=1004.0)
    assert odds["ok"] and odds["result"]["matches"]
    assert "Devon book" in odds["reply"]
    mid = odds["result"]["matches"][0]["id"]
    bet = f.dispatch("g", "ada", "matchbet", [mid, "1", "5000"],
                     now=1005.0, op_id="mb1")
    assert bet["ok"] and bet["result"]["potential"] > 5000


def test_family_marry_date_adopt_divorce(tmp_path):
    f = _f(tmp_path)
    _rich(f)
    _rich(f, "bola")
    prop = f.dispatch("g", "ada", "marry", ["@bola"], now=1000.0,
                      op_id="m1")
    assert prop["ok"] and prop["result"]["proposal"]
    acc = f.dispatch("g", "bola", "acceptmarry", [], now=1001.0,
                     op_id="m2")
    assert acc["ok"] and acc["result"]["spouse"] == "ada"
    fam = f.dispatch("g", "ada", "family", [], now=1002.0)
    assert fam["ok"] and fam["result"]["spouse"] == "bola"
    date = f.dispatch("g", "ada", "date", [], now=1003.0,
                      op_id="dt1")
    assert date["ok"] and date["result"]["bond"] >= 1
    adopt = f.dispatch("g", "ada", "adopt", ["Zuri"], now=1004.0,
                       op_id="ad1")
    assert adopt["ok"] and "Zuri" in adopt["result"]["children"]
    div = f.dispatch("g", "ada", "divorce", [], now=1005.0,
                     op_id="dv1")
    assert div["ok"] and div["result"]["spouse"] is None


def test_federation_states_gov_passport_visa_fly_vote(tmp_path):
    f = _f(tmp_path)
    _rich(f)
    states = f.dispatch("g", "ada", "states", [], now=1000.0)
    assert states["ok"] and len(states["result"]["states"]) == 37
    gov = f.dispatch("g", "ada", "gov", [], now=1001.0)
    assert gov["ok"] and gov["result"]["president"] is not None
    locked = f.dispatch("g", "ada", "buypassport", [],
                        now=1002.0)
    assert not locked["ok"]  # Lvl10+ gate wave7
    for i in range(13):
        f.dispatch("g", "ada", "work", ["10"],
                   now=1002.0 + i, op_id=f"wk{i}")
    pp = f.dispatch("g", "ada", "buypassport", [], now=1020.0,
                    op_id="pp1")
    assert pp["ok"] and pp["result"]["level"] >= 1
    torch = f.dispatch("g", "ada", "torchpass", [], now=1021.0,
                       op_id="tp1")
    assert torch["ok"]  # Lvl11+ cool countries
    f.dispatch("g", "ada", "deposit", ["600000"], now=1021.5,
               op_id="dep1")
    quote = f.dispatch("g", "ada", "visa", ["uk"], now=1022.0,
                       op_id="vq1")
    assert quote["ok"] and quote["result"]["fee_taken"] == 0
    visa = f.dispatch("g", "ada", "visa", ["uk", "confirm"],
                      now=1022.5, op_id="v1")
    assert visa["ok"] and "uk" in visa["result"]["visas"]
    fly = f.dispatch("g", "ada", "fly", ["uk"], now=1023.0,
                     op_id="f1")
    assert fly["ok"] and fly["result"]["location"] == "uk"
    vote = f.dispatch("g", "ada", "vote", ["ada"], now=1005.0,
                      op_id="vt1")
    assert vote["ok"] and vote["result"]["votes"]["ada"] >= 1
    nofly = f.dispatch("g", "bola", "fly", ["usa"], now=1006.0)
    assert not nofly["ok"]


def test_council_warden_nightshield_activeworks_hangar_lore(tmp_path):
    f = _f(tmp_path)
    _rich(f)
    _rich(f, "bola")
    council = f.dispatch("g", "ada", "council", ["seats"],
                         now=1000.0)
    assert council["ok"] and council["result"]["seats"] == 6
    assert "pool" in council["reply"].lower()
    warden = f.dispatch("g", "ada", "warden", ["status"],
                        now=1001.0, role="group_owner")
    assert warden["ok"]
    ns = f.dispatch("g", "ada", "nightshield", ["on", "22:00",
                                                "06:00"],
                    now=1002.0, role="group_owner", op_id="ns1")
    assert ns["ok"] and ns["result"]["nightshield"]["on"]
    post = f.dispatch("g", "ada", "postwork",
                      ["build", "50000", "paint", "my", "house"],
                      now=1003.0, op_id="pw1")
    assert post["ok"] and post["result"]["work_id"]
    wid = post["result"]["work_id"]
    do = f.dispatch("g", "bola", "dowork", [wid], now=1004.0,
                    op_id="dw1")
    assert do["ok"] and do["result"]["paid"] == 50000
    works = f.dispatch("g", "ada", "activeworks", [], now=1005.0)
    assert works["ok"]
    hangar = f.dispatch("g", "ada", "hangar", [], now=1006.0)
    assert hangar["ok"] and hangar["result"]["fleet"]
    jet = f.dispatch("g", "ada", "buyjet", ["gulfstream"],
                     now=1007.0, op_id="jet1")
    assert jet["ok"] and jet["result"]["asset"]
    crate = f.dispatch("g", "ada", "crate", [], now=1008.0)
    assert crate["ok"]
    opened = f.dispatch("g", "ada", "opencrate", ["diamond"],
                        now=1009.0, op_id="oc1")
    assert opened["ok"] and opened["result"]["prize"] >= 0
    lore = f.dispatch("g", "ada", "lore", [], now=1010.0)
    assert lore["ok"] and lore["result"]["chapter"]
    mp = f.dispatch("g", "ada", "map", [], now=1011.0)
    assert mp["ok"] and mp["result"]["cities"]
    shards = f.dispatch("g", "ada", "shards", [], now=1012.0)
    assert shards["ok"] and "shards" in shards["result"]
    assert parse_floor_text(".help games") == ("help", ["games"])
