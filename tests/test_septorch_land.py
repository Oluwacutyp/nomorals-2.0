"""Septorch wave4: plot IDs, build, monopoly, rent/tax accounting."""
from nomorals.arena.septorch_floor import Floor, parse_floor_text

DAY = 86400.0


def _floor(tmp_path):
    return Floor(tmp_path, price_fn=lambda: {"_NGN": 1395.4},
                 ngn_fn=lambda: 1395.4)


def _rich(f, member="ada", amount=50_000_000, now=1000.0):
    f.dispatch("g", member, "grant", [str(amount)],
               role="group_owner", now=now, op_id=f"g:{member}")


def test_buyland_mints_plot_ids_view_lands_menu(tmp_path):
    f = _floor(tmp_path)
    _rich(f)
    out = f.dispatch("g", "ada", "buyland", ["nigeria", "3"],
                     now=1001.0, op_id="land1")
    assert out["ok"], out
    ids = out["result"]["plot_ids"]
    assert len(ids) == 3 and len(set(ids)) == 3
    assert all("-" in i for i in ids)
    view = f.dispatch("g", "ada", "lands", [], now=1002.0)
    assert view["ok"], view
    for pid in ids:
        assert pid in view["reply"]
    labels = " ".join(
        r["title"] for r in
        view["menu"]["whatsapp"]["sections"][0]["rows"]).lower()
    assert "build" in labels and "rent" in labels
    assert parse_floor_text(".lands") == ("lands", [])
    assert parse_floor_text("show my lands") == ("lands", [])


def test_build_bungalow_bank_vault_multiplier_bulk(tmp_path):
    f = _floor(tmp_path)
    _rich(f)
    f.dispatch("g", "ada", "deposit", ["10000000"], now=1001.0,
               op_id="dep")
    bought = f.dispatch("g", "ada", "buyland", ["nigeria", "4"],
                        now=1002.0, op_id="land1")
    pid = bought["result"]["plot_ids"][0]
    out = f.dispatch("g", "ada", "build", ["bungalow", pid],
                     now=1003.0, op_id="build1")
    assert out["ok"], out
    r = out["result"]
    assert r["structure"] == "bungalow"
    assert r["rent_multiplier"] == 1.5
    assert r["paid_bank"] == r["cost"] and r["paid_wallet"] == 0
    assert pid in out["reply"]
    # bulk build on remaining empty plots
    bulk = f.dispatch("g", "ada", "build", ["gemmine", "all"],
                      now=1004.0, op_id="build2")
    assert bulk["ok"], bulk
    assert bulk["result"]["built"] == 3
    assert bulk["result"]["structure"] == "gemmine"
    assert parse_floor_text(f".build bungalow {pid}") == (
        "build", ["bungalow", pid])
    assert parse_floor_text(f"build a bungalow on {pid}") == (
        "build", ["bungalow", pid])


def test_rent_monopoly_tax_accounting_idempotent(tmp_path):
    f = _floor(tmp_path)
    _rich(f)
    f.dispatch("g", "ada", "buyland", ["nigeria", "3"],
               now=1000.0, op_id="land1")
    # 3 plots same district = monopoly set 1.8x
    out = f.dispatch("g", "ada", "rent", [], now=1000.0 + DAY,
                     op_id="rent1")
    assert out["ok"], out
    r = out["result"]
    assert r["monopoly_sets"] >= 1
    assert r["gross"] > 0
    assert r["citizen_tax"] == round(r["gross"] * 0.10)
    # correct accounting: gross - tax = net credited
    assert r["net"] == r["gross"] - r["citizen_tax"]
    assert r["collected"] == r["net"]
    assert r["council_pool"] >= r["citizen_tax"]
    assert r["property_tax_accrued"] > 0
    assert r["property_tax_due"] == r["property_tax_accrued"]
    wallet_after = r["wallet"]
    # same day again: nothing more, idempotent daily
    again = f.dispatch("g", "ada", "rent", [], now=1000.0 + DAY + 60,
                       op_id="rent2")
    assert again["ok"], again
    assert again["result"]["collected"] == 0
    assert again["result"]["wallet"] == wallet_after
    assert parse_floor_text("collect rent") == ("rent", [])


def test_paytax_clears_accrual_penalty_overdue(tmp_path):
    f = _floor(tmp_path)
    _rich(f)
    f.dispatch("g", "ada", "buyland", ["nigeria", "3"],
               now=1000.0, op_id="land1")
    rent = f.dispatch("g", "ada", "rent", [], now=1000.0 + DAY,
                      op_id="rent1")
    due = rent["result"]["property_tax_due"]
    assert due > 0
    # pay 20 days later: penalty applies, receipt splits it
    out = f.dispatch("g", "ada", "paytax", ["all"],
                     now=1000.0 + 21 * DAY, op_id="tax1")
    assert out["ok"], out
    r = out["result"]
    assert r["principal"] == due
    assert r["penalty"] > 0
    assert r["paid"] == r["principal"] + r["penalty"]
    assert r["property_tax_due"] == 0
    assert parse_floor_text(".paytax") == ("paytax", [])
    assert parse_floor_text("pay my tax") == ("paytax", ["all"])
    # nothing due now
    none = f.dispatch("g", "ada", "paytax", ["all"],
                      now=1000.0 + 22 * DAY, op_id="tax2")
    assert not none["ok"] and "no property tax" in none["reply"]


def test_rent_estates_still_count_gross(tmp_path):
    f = _floor(tmp_path)
    _rich(f)
    f.dispatch("g", "ada", "buy", ["penthouse"], now=1000.0,
               op_id="buy1")
    out = f.dispatch("g", "ada", "rent", [], now=1000.0 + DAY,
                     op_id="rent1")
    assert out["ok"], out
    assert out["result"]["gross"] >= 18000
    assert out["result"]["net"] == (
        out["result"]["gross"] - out["result"]["citizen_tax"])
