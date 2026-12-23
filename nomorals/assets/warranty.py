"""Warranty tracking — coverage windows, expiry alerts, claim readiness.

Warranty facts ride asset metadata (``warranty_end`` ISO date or
``warranty_months`` from purchase, ``warranty_provider``,
``warranty_terms``) — owner-extensible, no schema migration.  This
specialist answers the questions maintenance alone cannot:

- Is this asset covered today, and for how many more days?
- Which warranties expire inside a horizon (the alert list), run
  in parallel over the fleet, soonest first?
- Is a service record claim-ready (inside coverage, vendor and
  receipt named) or would the claim die on paperwork?

Unknown warranty is reported as unknown — never dressed up as
covered, never as expired.  Outcomes record true-label learning,
fail-open.  Standalone: ``python -m nomorals.assets.warranty``.
"""

from __future__ import annotations

import logging
import time
from datetime import date, timedelta
from typing import Any, Iterable

_log = logging.getLogger(__name__)

__all__ = [
    "WarrantyError",
    "warranty_status",
    "expiring_warranties",
    "claim_readiness",
    "main",
]


class WarrantyError(ValueError):
    """Warranty metadata cannot be interpreted as asked."""


def _parse_date(value: Any) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return None


def _add_months(start: date, months: int) -> date:
    month = start.month - 1 + months
    year = start.year + month // 12
    month = month % 12 + 1
    # Clamp the day to the target month's length.
    if month == 12:
        next_month = date(year + 1, 1, 1)
    else:
        next_month = date(year, month + 1, 1)
    last_day = (next_month - timedelta(days=1)).day
    return date(year, month, min(start.day, last_day))


def warranty_end(asset: Any) -> date | None:
    """Coverage end from metadata, or None when honestly unknown."""
    meta = getattr(asset, "metadata", None) or {}
    end = _parse_date(meta.get("warranty_end"))
    if end is not None:
        return end
    months = meta.get("warranty_months")
    purchased = getattr(asset, "purchase_date", None)
    if months is not None and purchased is not None:
        try:
            return _add_months(purchased, int(months))
        except (TypeError, ValueError):
            return None
    return None


def warranty_status(asset: Any, *, as_of: date | None = None,
                    ) -> dict[str, Any]:
    """One asset's coverage: covered / expired / unknown + days."""
    as_of = as_of or date.today()
    meta = getattr(asset, "metadata", None) or {}
    end = warranty_end(asset)
    if end is None:
        status, days = "unknown", None
    elif as_of <= end:
        status, days = "covered", (end - as_of).days
    else:
        status, days = "expired", (end - as_of).days
    return {
        "asset_id": getattr(asset, "id", ""),
        "asset_name": getattr(asset, "name", ""),
        "status": status,
        "warranty_end": end.isoformat() if end else None,
        "days_remaining": days,
        "provider": str(meta.get("warranty_provider") or ""),
        "terms": str(meta.get("warranty_terms") or ""),
        "as_of": as_of.isoformat(),
    }


def expiring_warranties(assets: Iterable[Any], *,
                        as_of: date | None = None,
                        horizon_days: int = 90,
                        workers: int | None = None,
                        include_expired: bool = False,
                        ) -> dict[str, Any]:
    """Fleet alert list: coverage ending inside the horizon.

    Parallel over the fleet (order: soonest expiry first); unknown
    warranties are counted separately, never silently dropped.
    ``horizon_days <= 0`` means no horizon (every known warranty).
    """
    seq = list(assets)
    as_of = as_of or date.today()
    started = time.perf_counter()
    from .department import parallel_map

    rows = parallel_map(
        lambda a: warranty_status(a, as_of=as_of), seq,
        workers=workers, capture_errors=True)
    alerts, unknown, errors = [], 0, []
    for asset, row in zip(seq, rows):
        if not isinstance(row, dict) or "status" not in row:
            errors.append({"asset_id": getattr(asset, "id", ""),
                           "error": (row or {}).get("error", "?")})
            continue
        if row["status"] == "unknown":
            unknown += 1
        elif row["status"] == "expired":
            if include_expired:
                alerts.append(row)
        elif horizon_days <= 0 or row["days_remaining"] <= horizon_days:
            alerts.append(row)
    alerts.sort(key=lambda r: (r["days_remaining"], r["asset_name"]))
    ok = not errors
    try:
        from .department import record_outcome

        record_outcome("expiring_warranties", ok,
                       detail=f"{len(alerts)} alerts, {unknown} unknown",
                       latency_ms=(time.perf_counter() - started) * 1000,
                       status=None if ok else "errored")
    except Exception:  # noqa: BLE001 — learning never breaks work
        _log.debug("warranty learning unavailable", exc_info=True)
    return {"ok": ok, "as_of": as_of.isoformat(),
            "horizon_days": horizon_days, "alerts": alerts,
            "unknown": unknown, "errors": errors, "count": len(seq)}


def claim_readiness(asset: Any, record: Any, *,
                    as_of: date | None = None) -> dict[str, Any]:
    """Would a warranty claim for this service survive paperwork?

    Ready = service inside coverage AND vendor named AND receipt
    referenced.  Every gap is named; unknown coverage is a gap,
    not a pass.
    """
    status = warranty_status(asset, as_of=as_of)
    end = warranty_end(asset)
    service_date = getattr(record, "service_date", None)
    gaps: list[str] = []
    if end is None:
        gaps.append("warranty end unknown")
    elif service_date is None:
        gaps.append("service date unknown")
    elif service_date > end:
        gaps.append(f"service {service_date} after warranty end {end}")
    if not str(getattr(record, "vendor", "") or "").strip():
        gaps.append("vendor not named")
    if not str(getattr(record, "receipt_ref", "") or "").strip():
        gaps.append("receipt not referenced")
    return {"asset_id": getattr(asset, "id", ""),
            "record_id": getattr(record, "id", ""),
            "ready": not gaps, "gaps": gaps, "warranty": status}


def main(argv: Any = None) -> int:
    """Standalone self-check over a synthetic fleet."""
    import json
    from types import SimpleNamespace

    fleet = [
        SimpleNamespace(id="a", name="Generator", metadata={
            "warranty_end": "2026-03-01",
            "warranty_provider": "GenCo"}),
        SimpleNamespace(id="b", name="Laptop", metadata={}),
        SimpleNamespace(id="c", name="AC", metadata={
            "warranty_end": "2025-01-01"}),
    ]
    out = expiring_warranties(fleet, as_of=date(2026, 1, 1),
                              horizon_days=90)
    ok = out["ok"] and len(out["alerts"]) == 1 \
        and out["alerts"][0]["asset_id"] == "a" \
        and out["unknown"] == 1
    print(json.dumps({"ok": ok, "alerts": out["alerts"],
                      "unknown": out["unknown"]}, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
