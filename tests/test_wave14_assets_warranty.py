"""Wave-14 assets warranty + surface verbs. Hermetic temp ledger."""

from __future__ import annotations

from datetime import date

from nomorals.assets.maintenance import Asset, AssetLedger, ServiceRecord
from nomorals.assets.surface import ACTIONS, dispatch
from nomorals.assets.warranty import (
    claim_readiness,
    expiring_warranties,
    warranty_status,
)


def _asset(name, **meta):
    return Asset(name=name, kind="generator",
                 purchase_date=date(2024, 1, 31), metadata=meta)


def test_status_covered_expired_unknown():
    covered = _asset("A", warranty_end="2027-01-01",
                     warranty_provider="GenCo")
    row = warranty_status(covered, as_of=date(2026, 1, 1))
    assert row["status"] == "covered" and row["days_remaining"] == 365
    assert row["provider"] == "GenCo"
    expired = _asset("B", warranty_end="2025-01-01")
    assert warranty_status(expired, as_of=date(2026, 1, 1))[
        "status"] == "expired"
    unknown = _asset("C")
    row = warranty_status(unknown, as_of=date(2026, 1, 1))
    assert row["status"] == "unknown" and row["days_remaining"] is None


def test_warranty_months_from_purchase_clamps_month_end():
    asset = _asset("A", warranty_months=1)  # bought Jan 31
    row = warranty_status(asset, as_of=date(2024, 2, 1))
    assert row["warranty_end"] == "2024-02-29"  # leap year clamp


def test_expiring_alerts_sorted_unknown_counted():
    fleet = [_asset("Soon", warranty_end="2026-02-01"),
             _asset("Later", warranty_end="2026-12-01"),
             _asset("Mystery"),
             _asset("Gone", warranty_end="2025-01-01")]
    out = expiring_warranties(fleet, as_of=date(2026, 1, 1),
                              horizon_days=90, workers=4)
    assert [a["asset_name"] for a in out["alerts"]] == ["Soon"]
    assert out["unknown"] == 1
    out = expiring_warranties(fleet, as_of=date(2026, 1, 1),
                              horizon_days=0, include_expired=True)
    assert [a["asset_name"] for a in out["alerts"]] == [
        "Gone", "Soon", "Later"]


def test_claim_readiness_names_every_gap():
    asset = _asset("A", warranty_end="2026-06-01")
    good = ServiceRecord(asset_id=asset.id,
                         service_date=date(2026, 1, 1),
                         description="repair", vendor="GenCo",
                         receipt_ref="R-9")
    assert claim_readiness(asset, good)["ready"] is True
    bad = ServiceRecord(asset_id=asset.id,
                        service_date=date(2026, 7, 1),
                        description="repair")
    out = claim_readiness(asset, bad)
    assert out["ready"] is False
    assert len(out["gaps"]) == 3


def test_surface_verbs(tmp_path):
    path = str(tmp_path / "assets.json")
    ledger = AssetLedger(path)
    asset = ledger.add_asset(Asset(
        name="Generator", kind="generator",
        purchase_date=date(2024, 1, 1),
        metadata={"purchase_price_minor": 100_000_00,
                  "useful_life_years": 10,
                  "warranty_end": "2026-03-01"}))
    for verb in ("valuation", "replacement", "warranties",
                 "export_csv", "import_csv"):
        assert verb in ACTIONS
    out = dispatch("valuation", path=path, asset_id=asset.id,
                   as_of="2026-01-01")
    assert out["ok"] and out["valuation"]["value_minor"] > 0
    out = dispatch("warranties", path=path, as_of="2026-01-01",
                   horizon_days=90)
    assert out["ok"] and len(out["warranties"]["alerts"]) == 1
    out = dispatch("export_csv", path=path)
    assert out["ok"] and "Generator" in out["assets_csv"]
    clone_path = str(tmp_path / "clone.json")
    out = dispatch("import_csv", path=clone_path,
                   assets_csv=out["assets_csv"])
    assert out["ok"] and out["assets"]["count"] == 1
    out = dispatch("import_csv", path=clone_path)
    assert out["ok"] is False  # honest error, named
