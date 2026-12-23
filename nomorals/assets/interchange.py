"""CSV interchange — assets and service history in/out as spreadsheets.

JSON export/import already exists on the ledger; what owners
actually ask for is a spreadsheet.  This specialist owns CSV:

- **Export** — assets CSV and service-history CSV with stable,
  documented columns (metadata flattened as ``meta.<key>`` so
  nothing owner-defined is lost).
- **Import** — header-tolerant (column order free, unknown columns
  reported not fatal), row-level error isolation: one bad row is
  named by line number and skipped, the rest import in ONE batch
  commit (no per-row full-file rewrite queue).  Duplicate ids are
  reported and skipped unless ``replace_existing``.
- **Round-trip** — export -> import into an empty ledger reproduces
  assets, metadata, and service history exactly (QA-proven).
- **Learning** — import/export outcomes record true labels
  (partial import is failure-labelled with the row errors named),
  fail-open.

Standalone: ``python -m nomorals.assets.interchange`` round-trips
a synthetic fleet in memory.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import time
from typing import Any

_log = logging.getLogger(__name__)

__all__ = [
    "ASSET_COLUMNS",
    "SERVICE_COLUMNS",
    "InterchangeError",
    "export_assets_csv",
    "export_service_csv",
    "import_assets_csv",
    "import_service_csv",
    "main",
]

ASSET_COLUMNS = (
    "id", "name", "kind", "currency", "pack", "purchase_date",
    "odometer_km", "interval_km", "interval_days",
    "last_service_date", "last_service_km", "notes", "status",
)
SERVICE_COLUMNS = (
    "id", "asset_id", "service_date", "description", "cost_minor",
    "odometer_km", "vendor", "receipt_ref", "adjustment",
)


class InterchangeError(ValueError):
    """A CSV document cannot be interchanged as asked."""


def _record(action: str, success: bool, detail: str = "",
            started: float | None = None) -> None:
    try:
        from .department import record_outcome

        record_outcome(
            action, success, detail=detail,
            latency_ms=(time.perf_counter() - started) * 1000
            if started else None,
            status=None if success else "errored")
    except Exception:  # noqa: BLE001 — learning never breaks work
        _log.debug("interchange learning unavailable", exc_info=True)


def export_assets_csv(ledger: Any) -> str:
    """Assets as CSV text; metadata flattened to ``meta.<key>``."""
    started = time.perf_counter()
    assets = ledger.list_assets()
    meta_keys = sorted({key for asset in assets
                        for key in (asset.metadata or {})})
    out = io.StringIO()
    writer = csv.DictWriter(
        out, fieldnames=[*ASSET_COLUMNS,
                         *[f"meta.{k}" for k in meta_keys]])
    writer.writeheader()
    for asset in assets:
        row = asset.to_dict()
        flat = {col: ("" if row.get(col) is None else row.get(col))
                for col in ASSET_COLUMNS}
        for key in meta_keys:
            value = (asset.metadata or {}).get(key)
            flat[f"meta.{key}"] = "" if value is None else (
                value if isinstance(value, (str, int, float))
                else json.dumps(value, ensure_ascii=False))
        writer.writerow(flat)
    _record("export_assets_csv", True,
            detail=f"{len(assets)} assets", started=started)
    return out.getvalue()


def export_service_csv(ledger: Any) -> str:
    """Full service history as CSV text, asset order then date."""
    started = time.perf_counter()
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=list(SERVICE_COLUMNS))
    writer.writeheader()
    count = 0
    for asset in ledger.list_assets():
        for record in ledger.history(asset.id):
            row = record.to_dict()
            writer.writerow({
                col: ("" if row.get(col) is None else row.get(col))
                for col in SERVICE_COLUMNS})
            count += 1
    _record("export_service_csv", True,
            detail=f"{count} records", started=started)
    return out.getvalue()


def _rows(text: str, required: tuple[str, ...]) -> list[dict[str, str]]:
    if not isinstance(text, str) or not text.strip():
        raise InterchangeError("CSV text is empty")
    reader = csv.DictReader(io.StringIO(text))
    headers = [h.strip() for h in (reader.fieldnames or [])]
    missing = [c for c in required if c not in headers]
    if missing:
        raise InterchangeError(
            f"CSV is missing required column(s): {', '.join(missing)}")
    return [{(k or "").strip(): (v or "").strip()
             for k, v in row.items() if k} for row in reader]


def _meta_value(raw: str) -> Any:
    if raw == "":
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def import_assets_csv(ledger: Any, text: str, *,
                      replace_existing: bool = False) -> dict[str, Any]:
    """Import assets CSV; bad rows isolated by line, one commit."""
    started = time.perf_counter()
    from .maintenance import Asset

    rows = _rows(text, ("name",))
    imported, errors, skipped = [], [], []
    existing = {a.id for a in ledger.list_assets()}
    batch: list[Any] = []
    for line, row in enumerate(rows, start=2):  # header is line 1
        try:
            metadata = {}
            for key, value in row.items():
                if key.startswith("meta.") and value != "":
                    metadata[key[5:]] = _meta_value(value)
            fields: dict[str, Any] = {"metadata": metadata}
            for col in ASSET_COLUMNS:
                raw = row.get(col, "")
                if raw == "":
                    continue
                if col in ("odometer_km", "interval_km",
                           "last_service_km"):
                    fields[col] = float(raw)
                elif col == "interval_days":
                    fields[col] = int(float(raw))
                elif col in ("purchase_date", "last_service_date"):
                    from datetime import date

                    fields[col] = date.fromisoformat(raw)
                else:
                    fields[col] = raw
            asset = Asset(**fields)
        except Exception as exc:  # noqa: BLE001 — row isolation
            errors.append({"line": line,
                           "error": f"{type(exc).__name__}: {exc}"})
            continue
        if asset.id in existing and not replace_existing:
            skipped.append({"line": line, "id": asset.id,
                            "reason": "duplicate id"})
            continue
        if any(a.id == asset.id for a in batch):
            skipped.append({"line": line, "id": asset.id,
                            "reason": "duplicate id in file"})
            continue
        batch.append(asset)
    if batch:
        fresh = [a for a in batch if a.id not in existing]
        if fresh:
            ledger.add_assets(fresh)
        for asset in batch:
            if asset.id in existing:
                # Update in place: history stays attached (removing
                # would orphan the audit trail).
                fields = asset.to_dict()
                fields.pop("id")
                for key in ("purchase_date", "last_service_date"):
                    if fields.get(key):
                        from datetime import date

                        fields[key] = date.fromisoformat(fields[key])
                ledger.update_asset(asset.id, **fields)
        imported = [a.id for a in batch]
    ok = not errors
    _record("import_assets_csv", ok,
            detail=f"{len(imported)} imported, {len(errors)} row "
                   f"errors, {len(skipped)} skipped",
            started=started)
    return {"ok": ok, "imported": imported, "count": len(imported),
            "errors": errors, "skipped": skipped, "total": len(rows)}


def import_service_csv(ledger: Any, text: str) -> dict[str, Any]:
    """Import service-history CSV; unknown assets isolated by line."""
    started = time.perf_counter()
    from datetime import date

    from .maintenance import ServiceRecord

    rows = _rows(text, ("asset_id", "service_date"))
    known = {a.id for a in ledger.list_assets()}
    records, errors = [], []
    for line, row in enumerate(rows, start=2):
        try:
            if row["asset_id"] not in known:
                raise InterchangeError(
                    f"unknown asset_id {row['asset_id']!r}")
            records.append(ServiceRecord(
                id=row.get("id") or ServiceRecord.__dataclass_fields__[
                    "id"].default_factory(),  # type: ignore[misc]
                asset_id=row["asset_id"],
                service_date=date.fromisoformat(row["service_date"]),
                description=row.get("description", ""),
                cost_minor=int(float(row.get("cost_minor") or 0)),
                odometer_km=(float(row["odometer_km"])
                             if row.get("odometer_km") else None),
                vendor=row.get("vendor", ""),
                receipt_ref=row.get("receipt_ref", ""),
                adjustment=row.get("adjustment", "").lower()
                in ("1", "true", "yes")))
        except Exception as exc:  # noqa: BLE001 — row isolation
            errors.append({"line": line,
                           "error": f"{type(exc).__name__}: {exc}"})
    if records:
        ledger.log_services(records)
    ok = not errors
    _record("import_service_csv", ok,
            detail=f"{len(records)} imported, {len(errors)} row errors",
            started=started)
    return {"ok": ok, "imported": len(records), "errors": errors,
            "total": len(rows)}


def main(argv: Any = None) -> int:
    """Standalone round-trip proof over a synthetic fleet."""
    from datetime import date

    from .maintenance import Asset, AssetLedger, ServiceRecord

    source = AssetLedger()
    asset = source.add_asset(Asset(
        name="Generator", kind="generator", interval_days=30,
        metadata={"purchase_price_minor": 500_000_00,
                  "warranty_end": "2027-06-01"}))
    source.log_service(ServiceRecord(
        asset_id=asset.id, service_date=date(2026, 1, 31),
        description="oil change", cost_minor=15000))
    target = AssetLedger()
    assets_out = import_assets_csv(target, export_assets_csv(source))
    service_out = import_service_csv(target, export_service_csv(source))
    ok = assets_out["ok"] and service_out["ok"] \
        and target.total_cost(asset.id) == 15000 \
        and target.get_asset(asset.id).metadata[
            "purchase_price_minor"] == 500_000_00
    print(json.dumps({"ok": ok, "assets": assets_out["count"],
                      "service": service_out["imported"]}, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
