"""Asset valuation — depreciation, residual value, replacement horizon.

The maintenance specialist knows what an asset cost to *run*; this
specialist knows what it is *worth* and when replacing it beats
repairing it.  Inputs ride the asset's owner-extensible metadata
(no schema change, no migration): ``purchase_price_minor`` (int,
minor units — float drift impossible), ``residual_minor`` or
``residual_fraction``, ``useful_life_years``; every value is also a
parameter so the owner can model any scenario without storing it.

Methods: straight-line, declining-balance, and usage-based
(odometer against a lifetime-km budget).  All three are reported
side by side with the inputs echoed — a valuation that hides its
assumptions is a guess wearing a suit.  Portfolio valuation runs on
the department lanes (order preserved, one bad asset isolated) and
records true-label learning, fail-open.

Standalone: ``python -m nomorals.assets.valuation`` self-check.
"""

from __future__ import annotations

import logging
import math
import time
from datetime import date
from typing import Any, Iterable

_log = logging.getLogger(__name__)

__all__ = [
    "METHODS",
    "ValuationError",
    "value_asset",
    "value_portfolio",
    "replacement_horizon",
    "main",
]

METHODS = ("straight_line", "declining_balance", "usage")


class ValuationError(ValueError):
    """A valuation cannot be computed from the given inputs."""


def _meta_number(asset: Any, key: str) -> float | None:
    meta = getattr(asset, "metadata", None) or {}
    value = meta.get(key)
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _inputs(asset: Any, overrides: dict[str, Any]) -> dict[str, Any]:
    price = overrides.get("purchase_price_minor")
    if price is None:
        price = _meta_number(asset, "purchase_price_minor")
    if price is None or float(price) < 0:
        raise ValuationError(
            f"asset {getattr(asset, 'name', '?')!r} has no usable "
            "purchase_price_minor (metadata or parameter)")
    price = int(round(float(price)))
    residual = overrides.get("residual_minor")
    if residual is None:
        residual = _meta_number(asset, "residual_minor")
    if residual is None:
        fraction = overrides.get("residual_fraction")
        if fraction is None:
            fraction = _meta_number(asset, "residual_fraction")
        residual = price * float(fraction) if fraction is not None else 0
    residual = max(0, min(price, int(round(float(residual)))))
    life = overrides.get("useful_life_years")
    if life is None:
        life = _meta_number(asset, "useful_life_years")
    life = float(life) if life else 10.0
    if life <= 0:
        raise ValuationError("useful_life_years must be positive")
    lifetime_km = overrides.get("lifetime_km")
    if lifetime_km is None:
        lifetime_km = _meta_number(asset, "lifetime_km")
    return {"purchase_price_minor": price, "residual_minor": residual,
            "useful_life_years": life,
            "lifetime_km": float(lifetime_km) if lifetime_km else None}


def _age_years(asset: Any, as_of: date) -> float:
    purchased = getattr(asset, "purchase_date", None)
    if purchased is None:
        return 0.0
    return max(0.0, (as_of - purchased).days / 365.25)


def value_asset(asset: Any, *, as_of: date | None = None,
                method: str = "straight_line",
                **overrides: Any) -> dict[str, Any]:
    """Value one asset under one method, assumptions echoed.

    Returns minor-unit integers: current value, accumulated
    depreciation, age, and the inputs actually used.
    """
    if method not in METHODS:
        raise ValuationError(
            f"unknown method {method!r}; use one of {METHODS}")
    as_of = as_of or date.today()
    inputs = _inputs(asset, overrides)
    price = inputs["purchase_price_minor"]
    residual = inputs["residual_minor"]
    life = inputs["useful_life_years"]
    age = _age_years(asset, as_of)
    depreciable = price - residual
    if method == "straight_line":
        fraction_used = min(1.0, age / life)
        value = price - depreciable * fraction_used
    elif method == "declining_balance":
        # Rate chosen so value reaches residual exactly at end of
        # life (double-declining when residual is zero).
        if residual > 0:
            rate = 1.0 - (residual / price) ** (1.0 / life) \
                if price else 0.0
        else:
            rate = min(1.0, 2.0 / life)
        value = max(float(residual), price * (1.0 - rate) ** age)
        fraction_used = (price - value) / depreciable \
            if depreciable else 1.0
    else:  # usage
        lifetime_km = inputs["lifetime_km"]
        odometer = float(getattr(asset, "odometer_km", 0.0) or 0.0)
        if not lifetime_km or lifetime_km <= 0:
            raise ValuationError(
                "usage valuation needs lifetime_km "
                "(metadata or parameter)")
        fraction_used = min(1.0, odometer / lifetime_km)
        value = price - depreciable * fraction_used
    value_minor = int(round(max(float(residual), min(float(price),
                                                     value))))
    return {
        "asset_id": getattr(asset, "id", ""),
        "asset_name": getattr(asset, "name", ""),
        "currency": getattr(asset, "currency", ""),
        "method": method,
        "as_of": as_of.isoformat(),
        "age_years": round(age, 3),
        "value_minor": value_minor,
        "depreciated_minor": price - value_minor,
        "fraction_used": round(float(fraction_used), 4),
        "inputs": inputs,
    }


def replacement_horizon(asset: Any, *, as_of: date | None = None,
                        annual_service_cost_minor: int | None = None,
                        **overrides: Any) -> dict[str, Any]:
    """When replacement beats keeping: end of useful life, or sooner
    when a year of service costs more than a year of depreciation
    on a replacement (the classic repair-vs-replace crossover)."""
    as_of = as_of or date.today()
    valuation = value_asset(asset, as_of=as_of, **overrides)
    inputs = valuation["inputs"]
    life = inputs["useful_life_years"]
    age = valuation["age_years"]
    years_left = max(0.0, life - age)
    annual_depreciation = (
        (inputs["purchase_price_minor"] - inputs["residual_minor"])
        / life) if life else 0.0
    verdict = "keep"
    reason = "within useful life"
    if years_left <= 0:
        verdict, reason = "replace", "useful life exhausted"
    elif annual_service_cost_minor is not None \
            and annual_service_cost_minor > annual_depreciation > 0:
        verdict = "replace-soon"
        reason = ("annual service cost exceeds annual depreciation "
                  "of a replacement")
    return {**valuation, "years_left": round(years_left, 3),
            "annual_depreciation_minor": int(round(
                annual_depreciation)),
            "annual_service_cost_minor": annual_service_cost_minor,
            "verdict": verdict, "reason": reason}


def value_portfolio(assets: Iterable[Any], *,
                    as_of: date | None = None,
                    method: str = "straight_line",
                    workers: int | None = None,
                    **overrides: Any) -> dict[str, Any]:
    """Value many assets on department lanes; totals per currency.

    One unvaluable asset is isolated into ``errors`` with its name;
    the rest still value (recovery).  True-label learning, fail-open.
    """
    seq = list(assets)
    started = time.perf_counter()
    from .department import parallel_map

    rows = parallel_map(
        lambda a: value_asset(a, as_of=as_of, method=method,
                              **overrides),
        seq, workers=workers, capture_errors=True)
    valued, errors = [], []
    for asset, row in zip(seq, rows):
        if isinstance(row, dict) and "value_minor" in row:
            valued.append(row)
        else:
            errors.append({
                "asset_id": getattr(asset, "id", ""),
                "asset_name": getattr(asset, "name", ""),
                "error": (row or {}).get("error", "?")})
    totals: dict[str, int] = {}
    for row in valued:
        totals[row["currency"]] = totals.get(row["currency"], 0) \
            + row["value_minor"]
    ok = not errors
    try:
        from .department import record_outcome

        record_outcome("value_portfolio", ok,
                       detail=f"{len(valued)}/{len(seq)} valued",
                       latency_ms=(time.perf_counter() - started) * 1000,
                       status=None if ok else "errored")
    except Exception:  # noqa: BLE001 — learning never breaks work
        _log.debug("valuation learning unavailable", exc_info=True)
    return {"ok": ok, "method": method, "valued": valued,
            "errors": errors, "totals_minor": totals,
            "count": len(seq)}


def main(argv: Any = None) -> int:
    """Standalone self-check over a synthetic fleet."""
    import json
    from types import SimpleNamespace

    asset = SimpleNamespace(
        id="demo", name="Generator", currency="₦",
        purchase_date=date(2021, 1, 1), odometer_km=4000.0,
        metadata={"purchase_price_minor": 100_000_00,
                  "residual_fraction": 0.1,
                  "useful_life_years": 10, "lifetime_km": 10000})
    rows = {m: value_asset(asset, as_of=date(2026, 1, 1), method=m)
            for m in METHODS}
    ok = all(0 < r["value_minor"] < 100_000_00 for r in rows.values())
    print(json.dumps({"ok": ok, "values": {
        m: r["value_minor"] for m, r in rows.items()}}, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
