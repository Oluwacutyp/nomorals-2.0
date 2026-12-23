"""Wave-14 assets valuation specialist. Hermetic, in-memory ledger."""

from __future__ import annotations

from datetime import date

import pytest

from nomorals.assets.maintenance import Asset, AssetLedger
from nomorals.assets.valuation import (
    ValuationError,
    replacement_horizon,
    value_asset,
    value_portfolio,
)


def _asset(**meta):
    base = {"purchase_price_minor": 100_000_00,
            "residual_fraction": 0.1, "useful_life_years": 10,
            "lifetime_km": 10000}
    base.update(meta)
    return Asset(name="Generator", kind="generator",
                 purchase_date=date(2021, 1, 1), odometer_km=4000.0,
                 metadata=base)


def test_straight_line_midlife():
    row = value_asset(_asset(), as_of=date(2026, 1, 1))
    # ~5 of 10 years: 100k - 90k*0.5 = ~55k (minor units x100).
    assert 5_400_000 < row["value_minor"] < 5_600_000
    assert row["depreciated_minor"] == 100_000_00 - row["value_minor"]
    assert row["inputs"]["residual_minor"] == 10_000_00


def test_declining_and_usage_methods():
    declining = value_asset(_asset(), as_of=date(2026, 1, 1),
                            method="declining_balance")
    usage = value_asset(_asset(), as_of=date(2026, 1, 1),
                        method="usage")
    assert 0 < declining["value_minor"] < 100_000_00
    assert usage["fraction_used"] == 0.4
    assert usage["value_minor"] == 100_000_00 - 36_000_00


def test_value_floors_at_residual():
    row = value_asset(_asset(), as_of=date(2041, 1, 1))
    assert row["value_minor"] == 10_000_00


def test_missing_price_and_bad_method_fail_honestly():
    bare = Asset(name="Mystery", kind="other")
    with pytest.raises(ValuationError):
        value_asset(bare)
    with pytest.raises(ValuationError):
        value_asset(_asset(), method="vibes")
    # Parameter override rescues a metadata-less asset.
    row = value_asset(bare, purchase_price_minor=500_00,
                      useful_life_years=5)
    assert row["value_minor"] == 500_00


def test_replacement_horizon_verdicts():
    keep = replacement_horizon(_asset(), as_of=date(2026, 1, 1),
                               annual_service_cost_minor=100_00)
    assert keep["verdict"] == "keep" and keep["years_left"] > 4
    pricey = replacement_horizon(
        _asset(), as_of=date(2026, 1, 1),
        annual_service_cost_minor=50_000_00)
    assert pricey["verdict"] == "replace-soon"
    dead = replacement_horizon(_asset(), as_of=date(2035, 1, 1))
    assert dead["verdict"] == "replace" and dead["years_left"] == 0


def test_portfolio_isolates_unvaluable_and_totals():
    ledger = AssetLedger()
    ledger.add_asset(_asset())
    ledger.add_asset(Asset(name="Mystery", kind="other"))
    out = value_portfolio(ledger.list_assets(),
                          as_of=date(2026, 1, 1), workers=4)
    assert out["ok"] is False
    assert len(out["valued"]) == 1 and len(out["errors"]) == 1
    assert out["errors"][0]["asset_name"] == "Mystery"
    assert list(out["totals_minor"].values())[0] == \
        out["valued"][0]["value_minor"]
