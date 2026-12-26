"""Septorch wave3: stocks LIVE, NGX CACHED honesty, ally heal."""
from nomorals.arena.septorch_floor import Floor, parse_floor_text

PRICES = {"BTC": 49414.0, "NVDA": 140.0, "AAPL": 230.0,
          "TSLA": 250.0, "MSFT": 420.0, "AMZN": 200.0,
          "NGX": 98000.0, "MTNN": 240.0, "GTCO": 55.0,
          "ZENITH": 38.0, "DANGCEM": 480.0, "_NGN": 1395.4}


def test_stocks_board_live_labels_quick_buttons(tmp_path):
    f = Floor(tmp_path, price_fn=lambda: dict(PRICES),
              ngn_fn=lambda: 1395.4)
    out = f.dispatch("g", "ada", "stocks", [], now=1000.0)
    assert out["ok"], out
    for sym in ("NVDA", "AAPL", "TSLA", "MSFT", "AMZN"):
        assert sym in out["reply"]
    assert "LIVE" in out["reply"]
    assert out["result"]["freshness"] == "live"
    labels = [r["title"] for r in
              out["menu"]["whatsapp"]["sections"][0]["rows"]]
    joined = " ".join(labels).lower()
    assert "portfolio" in joined and "close" in joined
    assert "long" in joined or "buy" in joined
    assert parse_floor_text(".stocks") == ("stocks", [])


def test_ngx_board_cached_honesty(tmp_path):
    box = {"live": True}
    def feed():
        if not box["live"]:
            raise RuntimeError("down")
        return dict(PRICES)
    f = Floor(tmp_path, price_fn=feed, ngn_fn=lambda: 1395.4)
    out = f.dispatch("g", "ada", "ngx", [], now=1000.0)
    assert out["ok"], out
    for sym in ("MTNN", "GTCO", "ZENITH", "DANGCEM"):
        assert sym in out["reply"]
    assert "NGX" in out["reply"]
    box["live"] = False
    cached = f.dispatch("g", "ada", "ngx", [], now=1600.0)
    assert cached["ok"], cached
    assert "CACHED" in cached["reply"]
    assert cached["result"]["freshness"] == "cached"
    assert cached["result"]["cache_age_seconds"] >= 600
    # never-cached dead feed refuses by name, never invents
    f2 = Floor(tmp_path / "x", price_fn=feed, ngn_fn=lambda: 1395.4)
    dead = f2.dispatch("g", "ada", "ngx", [], now=1000.0)
    assert not dead["ok"] and "unavailable" in dead["reply"]
    assert parse_floor_text(".ngx") == ("ngx", [])


def test_ngx_trade_ngn_priced(tmp_path):
    f = Floor(tmp_path, price_fn=lambda: dict(PRICES),
              ngn_fn=lambda: 1395.4)
    f.dispatch("g", "ada", "grant", ["100000"], role="group_owner",
               now=1000.0, op_id="g1")
    out = f.dispatch("g", "ada", "buycrypto", ["MTNN", "10000", "2x"],
                     now=1001.0, op_id="b1")
    assert out["ok"], out
    assert out["result"]["position"]["symbol"] == "MTNN"


def test_ally_heal_pays_patient_bill_payer_balance(tmp_path):
    f = Floor(tmp_path, price_fn=lambda: dict(PRICES),
              ngn_fn=lambda: 1395.4)
    for m, amt in [("patient", 1000), ("ally", 100000)]:
        f.dispatch("g", m, "grant", [str(amt)], role="group_owner",
                   now=1000.0, op_id=f"g:{m}")
    # put patient in ICU via shoot from ally? use nuke-free path:
    # ally buys gun, patient no vest -> ICU
    f.dispatch("g", "ally", "buy", ["gun"], now=1001.0, op_id="gun")
    shot = f.dispatch("g", "ally", "shoot", ["@patient"],
                      now=1002.0, op_id="shot")
    assert shot["ok"], shot
    heal = f.dispatch("g", "ally", "heal", ["@patient"],
                      now=1003.0, op_id="heal")
    assert heal["ok"], heal
    r = heal["result"]
    assert r["discharged"] == "patient"
    assert r["payer"] == "ally"
    assert r["bill_diamonds"] == 4
    assert r["payer_balance"] == r["payer_wallet"]
    assert "ally" in heal["reply"] and "💎" in heal["reply"]
    assert f"{r['payer_balance']:,}" in heal["reply"]
