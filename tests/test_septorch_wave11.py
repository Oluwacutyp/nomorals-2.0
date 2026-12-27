"""Wave11 passport/embassy: dossier card, transparent visa odds
BEFORE fee, confirm tap, decline reasons + appeal, stamps."""
from nomorals.arena.septorch_floor import (
    EMBASSY,
    FLOOR_COMMANDS,
    STATES,
    Floor,
    parse_floor_text,
)

DAY = 86400.0


def _f(tmp_path):
    return Floor(tmp_path, price_fn=lambda: {"_NGN": 1395.4},
                 ngn_fn=lambda: 1395.4)


def _rich(f, m="ada", amt=100_000_000, now=1000.0):
    f.dispatch("g", m, "grant", [str(amt)], role="group_owner",
               now=now, op_id=f"g:{m}:{now}")


def _citizen(f, m="ada", amt=100_000_000):
    _rich(f, m, amt)
    f.dispatch("g", m, "register", [], now=1000.0, op_id=f"reg{m}")
    for i in range(13):
        f.dispatch("g", m, "work", ["10"], now=1010.0 + i,
                   op_id=f"wk{m}{i}")
    pp = f.dispatch("g", m, "buypassport", [], now=1100.0,
                    op_id=f"pp{m}")
    assert pp["ok"], pp
    return pp


def test_passport_dossier_card_36_states_title_legal_stamps(tmp_path):
    f = _f(tmp_path)
    pp = _citizen(f)
    assert pp["result"]["passport_no"].startswith("NG-")
    assert pp["result"]["fee"] == 50000
    assert pp["result"]["treasury"] == 50000
    out = f.dispatch("g", "ada", "passport", ["home", "ekiti"],
                     now=1200.0, op_id="home1")
    assert out["ok"] and out["result"]["card"]["home_state"] == "ekiti"
    card = out["result"]["card"]
    assert card["messages"] == 1 and card["edit_in_place"] is True
    assert len(STATES) == 37 and card["home_name"] == "Ekiti"
    assert card["civic_title"] and card["legal_record"]
    assert card["stamps"][0]["code"] == "NG"
    assert card["stamp_count"] == 1
    assert card["stamp_total"] > 13  # Septorch 13, Devon more
    assert card["expires_at"] > card["issued_at"]
    labels = [r["title"] for s in out["menu"]["whatsapp"]["sections"]
              for r in s["rows"]]
    assert any("Embassy" in x for x in labels)
    assert any("Stamps" in x for x in labels)


def test_embassy_fees_cheaper_ungated_more_countries(tmp_path):
    # Septorch exact fees; Devon 80%, no Lvl/Torch gates
    assert EMBASSY["benin"]["septorch_fee"] == 6000
    assert EMBASSY["togo"]["septorch_fee"] == 7500
    assert EMBASSY["uk"]["septorch_fee"] == 120000
    assert EMBASSY["usa"]["septorch_fee"] == 185000
    for dest in ("benin", "togo", "gambia", "rwanda", "ghana",
                 "kenya", "egypt", "morocco", "southafrica",
                 "uk", "uae", "usa", "france", "germany",
                 "china", "india", "australia", "brazil",
                 "canada", "japan", "monaco"):
        assert dest in EMBASSY, dest
        assert EMBASSY[dest]["fee"] < EMBASSY[dest]["septorch_fee"]
    f = _f(tmp_path)
    _citizen(f)
    out = f.dispatch("g", "ada", "embassy", [], now=1200.0)
    assert out["ok"] and "Togo" in out["reply"]
    assert out["result"]["countries"] >= 20


def test_visa_quote_odds_shortfall_before_fee_confirm_tap(tmp_path):
    f = _f(tmp_path)
    # poor bank proof: quote must show odds + exact shortfall,
    # take NO fee until confirm
    _citizen(f, amt=200_000)
    q = f.dispatch("g", "ada", "visa", ["togo"], now=1200.0,
                   op_id="q1")
    assert q["ok"], q
    r = q["result"]
    assert r["stage"] == "quote" and r["fee_taken"] == 0
    assert 0 < r["odds_pct"] < 100
    assert r["bank_shortfall"] > 0
    assert "before" in q["reply"].lower()
    assert str(r["bank_shortfall"]) not in ("0",)
    labels = [row["title"] for s in
              q["menu"]["whatsapp"]["sections"] for row in s["rows"]]
    assert any("Confirm" in x for x in labels)
    # wallet untouched by quote (200k grant +2500 -50k passport
    # + work pay; just check confirm is the fee event)
    before = q["result"]["wallet"]
    c = f.dispatch("g", "ada", "visa", ["togo", "confirm"],
                   now=1201.0, op_id="c1")
    assert c["ok"], c
    assert c["result"]["fee_taken"] == EMBASSY["togo"]["fee"]
    assert c["result"]["wallet"] == before - EMBASSY["togo"]["fee"]
    dup = f.dispatch("g", "ada", "visa", ["togo", "confirm"],
                     now=1201.0, op_id="c1")
    assert dup.get("duplicate") is True
    assert dup["result"]["wallet"] == c["result"]["wallet"]


def test_visa_decline_reasons_cooldown_appeal_new_proof(tmp_path):
    f = _f(tmp_path)
    _citizen(f, amt=200_000)
    # force a decline path: heat + tax due crush odds, confirm
    # repeatedly across destinations until a decline lands
    declined = None
    for i, dest in enumerate(("usa", "uk", "uae", "monaco",
                              "japan", "canada")):
        out = f.dispatch("g", "ada", "visa", [dest, "confirm"],
                         now=1300.0 + i, op_id=f"dc{i}")
        if out["ok"] and out["result"].get("decision") == "declined":
            declined = (dest, out)
            break
    assert declined, "expected a decline for weak proof"
    dest, out = declined
    r = out["result"]
    assert r["reasons"] and r["cooldown_hours"] <= 2  # vs 12h
    assert r["appeal_fee"] < EMBASSY[dest]["fee"]
    # appeal without new proof: refused, no fee
    no = f.dispatch("g", "ada", "appeal", [dest], now=1400.0,
                    op_id="ap0")
    assert not no["ok"] and "proof" in no["reply"].lower()
    # new proof: deposit to bank, then appeal at reduced fee
    f.dispatch("g", "ada", "deposit", ["50000"], now=1401.0,
               op_id="dep1")
    ap = f.dispatch("g", "ada", "appeal", [dest], now=1402.0,
                    op_id="ap1")
    assert ap["ok"], ap
    assert ap["result"]["fee_taken"] == r["appeal_fee"]
    assert ap["result"]["decision"] in ("approved", "declined")


def test_stamps_history_expiry_renew_lost_dual(tmp_path):
    f = _f(tmp_path)
    _citizen(f)
    v = f.dispatch("g", "ada", "visa", ["ghana", "confirm"],
                   now=1200.0, op_id="v1")
    assert v["ok"] and v["result"]["decision"] == "approved", v
    assert len(v["result"]["frames"]) >= 3  # stamp animation
    fly = f.dispatch("g", "ada", "fly", ["ghana"], now=1201.0,
                     op_id="f1")
    assert fly["ok"] and fly["result"]["stamp"]["code"] == "GH"
    hist = f.dispatch("g", "ada", "travelhistory", [], now=1202.0)
    assert hist["ok"] and hist["result"]["trips"]
    stamps = f.dispatch("g", "ada", "stamps", [], now=1203.0)
    assert stamps["result"]["stamp_count"] >= 2
    dual = f.dispatch("g", "ada", "passport", ["dual", "ghana"],
                      now=1204.0, op_id="dual1")
    assert dual["ok"] and "ghana" in dual["result"]["dual"]
    # expiry: 181 days later passport expired, fly refused named
    late = 1200.0 + 181 * DAY
    exp = f.dispatch("g", "ada", "passport", [], now=late)
    assert exp["result"]["card"]["status"] == "expired"
    nofly = f.dispatch("g", "ada", "fly", ["ghana"], now=late,
                       op_id="f2")
    assert not nofly["ok"] and "expired" in nofly["reply"].lower()
    ren = f.dispatch("g", "ada", "passport", ["renew"], now=late,
                     op_id="ren1")
    assert ren["ok"] and ren["result"]["card"]["status"] == "valid"
    lost = f.dispatch("g", "ada", "passport", ["lost"], now=late + 1,
                      op_id="lost1")
    assert lost["ok"]
    assert lost["result"]["passport_no"] != \
        ren["result"]["card"]["passport_no"]


def test_wave11_nl_dot_tap_census(tmp_path):
    assert parse_floor_text(".passport") == ("passport", [])
    assert parse_floor_text(".visa togo") == ("visa", ["togo"])
    assert parse_floor_text("show my passport") == ("passport", [])
    assert parse_floor_text("apply visa for togo") == ("visa", ["togo"])
    assert parse_floor_text("appeal togo visa") == ("appeal", ["togo"])
    assert parse_floor_text("floor:visa:togo:confirm") == (
        "visa", ["togo", "confirm"])
    for cmd in ("embassy", "appeal", "stamps", "travelhistory"):
        assert cmd in FLOOR_COMMANDS, cmd
    from nomorals.arena.binding import FLOOR_KINDS
    assert len(FLOOR_KINDS) == len(FLOOR_COMMANDS) == 300
