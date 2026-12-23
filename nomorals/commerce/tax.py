"""Tax / VAT: Nigeria FIRS 7.5% VAT + client jurisdictions table.

Nigeria: Value Added Tax is 7.5% (FIRS, since the 2019 Finance Act
raised it from 5%). ``compute_tax(amount, "NG")`` applies exactly that.

The jurisdiction table is a *descriptor* per jurisdiction — name, rate,
tax name, and notes — for the places Devon's clients sell into. Rates
change; the table carries ``verify`` guidance and
:func:`jurisdictions` lets operators override a rate at runtime instead
of trusting a stale constant. ``compute_tax`` uses integer math only
(basis points), so there is no float drift on money.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

__all__ = [
    "Jurisdiction",
    "JURISDICTIONS",
    "jurisdictions",
    "compute_tax",
    "NIGERIA_VAT_BPS",
]

#: Nigeria VAT in basis points: 7.5% = 750 bps.
NIGERIA_VAT_BPS = 750


@dataclass(frozen=True)
class Jurisdiction:
    """Descriptor for one tax jurisdiction."""
    code: str        # ISO country code
    name: str
    tax_name: str    # "VAT" | "GST" | "Sales tax" | ...
    rate_bps: int    # rate in basis points (750 = 7.5%)
    notes: str = ""


JURISDICTIONS: dict[str, Jurisdiction] = {
    "NG": Jurisdiction("NG", "Nigeria", "VAT", 750,
                       "FIRS VAT 7.5% (Finance Act 2019, up from 5%)."),
    "GH": Jurisdiction("GH", "Ghana", "VAT", 1500,
                       "Ghana VAT 15% (incl. levies in practice — "
                       "confirm with GRA for the client's exact mix)."),
    "KE": Jurisdiction("KE", "Kenya", "VAT", 1600,
                       "Kenya VAT 16%."),
    "ZA": Jurisdiction("ZA", "South Africa", "VAT", 1500,
                       "South Africa VAT 15%."),
    "GB": Jurisdiction("GB", "United Kingdom", "VAT", 2000,
                       "UK standard VAT 20%."),
    "US": Jurisdiction("US", "United States", "Sales tax", 0,
                       "No federal VAT — sales tax varies by state/county "
                       "(0–10%+). Rate 0 here means 'not applicable at "
                       "federal level'; pass an override for a real state."),
    "CA": Jurisdiction("CA", "Canada", "GST/HST", 500,
                       "Federal GST 5%; HST/PST extra by province — "
                       "override for the province."),
    "IN": Jurisdiction("IN", "India", "GST", 1800,
                       "GST slabs vary (0/5/12/18/28%); 18% is the common "
                       "standard slab — override per product."),
}


def jurisdictions(overrides: dict[str, int] | None = None) -> dict[str, Jurisdiction]:
    """Jurisdiction table, with optional per-code rate overrides (bps).

    Operators override a rate when the law changes instead of waiting
    for a code update: ``jurisdictions({"NG": 750})``.
    """
    table = dict(JURISDICTIONS)
    # Env overrides: NM_COMMERCE_TAX_<CODE>_BPS (explicit overrides win).
    env_overrides: dict[str, int] = {}
    for key, value in os.environ.items():
        if key.startswith("NM_COMMERCE_TAX_") and key.endswith("_BPS"):
            code = key[len("NM_COMMERCE_TAX_"):-len("_BPS")]
            try:
                env_overrides[code] = int(value)
            except (TypeError, ValueError):
                continue
    # Wave 9: validate every override.  A negative rate for a NEW
    # jurisdiction used to sail through the ``elif`` and produce
    # negative tax (total < net); ``True`` passed isinstance(int) as
    # 1bp.  Explicit overrides raise; a bad env pin is ignored (env
    # must never crash a sale) — owner rates are otherwise unlimited.
    for code, bps in env_overrides.items():
        if bps < 0:
            env_overrides[code] = -1  # sentinel: dropped below
    merged = {**{k: v for k, v in env_overrides.items() if v >= 0},
              **(overrides or {})}
    for code, bps in merged.items():
        key = (code or "").strip().upper()
        if not key:
            continue
        if isinstance(bps, bool) or not isinstance(bps, int) or bps < 0:
            raise ValueError(
                f"tax rate override for {key} must be a non-negative "
                f"integer bps, got {bps!r}")
        if key in table:
            old = table[key]
            table[key] = Jurisdiction(old.code, old.name, old.tax_name,
                                       bps, old.notes + " (operator override)")
        else:
            table[key] = Jurisdiction(key, key, "VAT", bps,
                                       "Operator-added jurisdiction.")
    return table


def compute_tax(amount_minor: int, jurisdiction: str = "NG", *,
                overrides: dict[str, int] | None = None) -> dict[str, Any]:
    """Compute tax on ``amount_minor`` (net, minor units).

    Returns ``{jurisdiction, tax_name, rate_bps, tax_minor,
    total_minor, net_minor}``. Integer math: ``tax = amount * bps // 10000``.
    Raises ValueError on unknown jurisdiction / negative amount.
    """
    if isinstance(amount_minor, bool) or not isinstance(amount_minor, int):
        raise ValueError("amount_minor must be an integer (minor units)")
    if amount_minor < 0:
        raise ValueError("amount_minor must be non-negative")
    code = (jurisdiction or "").strip().upper()
    table = jurisdictions(overrides)
    if code not in table:
        raise ValueError(
            f"unknown jurisdiction {jurisdiction!r} — known: "
            f"{sorted(table)} (or pass an override)")
    j = table[code]
    tax = (int(amount_minor) * j.rate_bps) // 10_000
    return {
        "jurisdiction": j.code,
        "jurisdiction_name": j.name,
        "tax_name": j.tax_name,
        "rate_bps": j.rate_bps,
        "rate_pct": j.rate_bps / 100,
        "net_minor": int(amount_minor),
        "tax_minor": tax,
        "total_minor": int(amount_minor) + tax,
        "notes": j.notes,
    }
