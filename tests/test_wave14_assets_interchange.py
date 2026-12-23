"""Wave-14 assets CSV interchange. Hermetic, in-memory ledgers."""

from __future__ import annotations

from datetime import date

import pytest

from nomorals.assets.interchange import (
    InterchangeError,
    export_assets_csv,
    export_service_csv,
    import_assets_csv,
    import_service_csv,
)
from nomorals.assets.maintenance import Asset, AssetLedger, ServiceRecord


def _fleet():
    ledger = AssetLedger()
    gen = ledger.add_asset(Asset(
        name="Generator", kind="generator", interval_days=30,
        purchase_date=date(2024, 5, 1),
        metadata={"purchase_price_minor": 500_000_00,
                  "warranty_end": "2027-06-01",
                  "tags": ["critical", "backup"]}))
    ledger.log_service(ServiceRecord(
        asset_id=gen.id, service_date=date(2026, 1, 31),
        description="oil change, filters", cost_minor=15000,
        vendor="GenCo", receipt_ref="R-1"))
    return ledger, gen


def test_csv_round_trip_exact():
    source, gen = _fleet()
    target = AssetLedger()
    assert import_assets_csv(target, export_assets_csv(source))["ok"]
    assert import_service_csv(target, export_service_csv(source))["ok"]
    clone = target.get_asset(gen.id)
    assert clone.name == "Generator"
    assert clone.purchase_date == date(2024, 5, 1)
    assert clone.metadata["purchase_price_minor"] == 500_000_00
    assert clone.metadata["tags"] == ["critical", "backup"]
    assert target.total_cost(gen.id) == 15000
    assert target.history(gen.id)[0].description == "oil change, filters"


def test_import_row_errors_isolated_by_line():
    ledger = AssetLedger()
    text = ("name,kind,interval_days\n"
            "Pump,appliance,90\n"
            ",appliance,90\n"
            "Fan,appliance,not-a-number\n"
            "AC,ac,180\n")
    out = import_assets_csv(ledger, text)
    assert out["ok"] is False
    assert out["count"] == 2
    assert [e["line"] for e in out["errors"]] == [3, 4]
    assert {a.name for a in ledger.list_assets()} == {"Pump", "AC"}


def test_import_duplicates_skipped_or_replaced_keeping_history():
    source, gen = _fleet()
    again = import_assets_csv(source, export_assets_csv(source))
    assert again["count"] == 0 and len(again["skipped"]) == 1
    replaced = import_assets_csv(source, export_assets_csv(source),
                                 replace_existing=True)
    assert replaced["count"] == 1
    assert source.total_cost(gen.id) == 15000  # history stayed attached


def test_service_import_unknown_asset_isolated():
    ledger, gen = _fleet()
    text = ("asset_id,service_date,description,cost_minor\n"
            f"{gen.id},2026-02-01,check,500\n"
            "nope,2026-02-01,ghost,500\n")
    out = import_service_csv(ledger, text)
    assert out["ok"] is False and out["imported"] == 1
    assert out["errors"][0]["line"] == 3
    assert ledger.total_cost(gen.id) == 15500


def test_missing_required_column_fails_honestly():
    with pytest.raises(InterchangeError):
        import_assets_csv(AssetLedger(), "kind,notes\nac,x\n")
    with pytest.raises(InterchangeError):
        import_assets_csv(AssetLedger(), "   ")
