"""Counted stock: real quantities, not binary in/out.

The Medusa stock commands were binary — "mark X out of stock" forced
quantity 0, "in stock" forced 100. A shop with 3 dresses left and a
shop with 300 both read "in stock", and nothing warned the owner
before the shelf emptied. This module is the counted ledger:

* per-product integer quantities (``set`` / ``adjust`` / ``decrement``
  on sale, floored at 0 with the shortfall reported);
* per-product low-stock thresholds (owner-set, else the
  ``NM_COMMERCE_LOW_STOCK_DEFAULT`` default of 5);
* ``was_out`` / ``restocked`` tracking: a product that hits 0 is
  remembered as out; when it goes positive again it is flagged
  ``restocked`` — the only honest trigger for a "back in stock"
  message to past buyers (see :mod:`nomorals.commerce.loyalty`);
* low-stock alerts for the owner, rendered as plain text.

The ledger is pure (``CountedStock`` over dicts); persistence lives in
:class:`CommerceStore`'s ``stock`` section. The catalog's ``stock``
field stays the display value — ``sync_to_catalog`` copies counted
quantities into it so ``/store products list`` and ``/store page``
tell the truth.

Stdlib only.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from . import limits

__all__ = [
    "StockLevel",
    "CountedStock",
    "low_stock_alerts",
]


@dataclass
class StockLevel:
    """One product's counted stock."""
    product_id: str
    qty: int = 0
    threshold: int = 0
    was_out: bool = False
    restocked: bool = False
    updated_ts: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "product_id": self.product_id,
            "qty": int(self.qty),
            "threshold": int(self.threshold),
            "was_out": bool(self.was_out),
            "restocked": bool(self.restocked),
            "updated_ts": float(self.updated_ts),
        }

    @classmethod
    def from_dict(cls, row: dict[str, Any]) -> StockLevel:
        return cls(
            product_id=str(row.get("product_id") or ""),
            qty=int(row.get("qty") or 0),
            threshold=int(row.get("threshold") or 0),
            was_out=bool(row.get("was_out")),
            restocked=bool(row.get("restocked")),
            updated_ts=float(row.get("updated_ts") or 0.0),
        )


class CountedStock:
    """In-memory counted stock over :class:`StockLevel` rows."""

    def __init__(self, rows: list[dict[str, Any]] | None = None,
                 *, default_threshold: int | None = None) -> None:
        self._levels: dict[str, StockLevel] = {}
        for row in rows or []:
            level = row if isinstance(row, StockLevel) \
                else StockLevel.from_dict(row)
            if level.product_id:
                self._levels[level.product_id] = level
        self.default_threshold = (
            int(default_threshold) if default_threshold is not None
            else limits.low_stock_default())

    # ── reads ──────────────────────────────────────────────────────

    def qty(self, product_id: str) -> int:
        level = self._levels.get(str(product_id))
        return int(level.qty) if level else 0

    def threshold_for(self, product_id: str) -> int:
        level = self._levels.get(str(product_id))
        if level is not None and int(level.threshold) > 0:
            return int(level.threshold)
        return self.default_threshold

    def is_low(self, product_id: str) -> bool:
        return self.qty(product_id) <= self.threshold_for(product_id)

    def is_out(self, product_id: str) -> bool:
        return self.qty(product_id) <= 0

    def list_levels(self) -> list[StockLevel]:
        return [self._levels[k] for k in sorted(self._levels)]

    def to_rows(self) -> list[dict[str, Any]]:
        return [level.to_dict() for level in self.list_levels()]

    def restocked_ids(self) -> set[str]:
        """Products that went 0 → positive and still owe a restock note."""
        return {pid for pid, level in self._levels.items()
                if level.restocked}

    def consume_restock(self, product_id: str) -> bool:
        """Clear a product's restock flag (its alert has been handled)."""
        level = self._levels.get(str(product_id))
        if level is None or not level.restocked:
            return False
        level.restocked = False
        level.updated_ts = time.time()
        return True

    # ── writes ─────────────────────────────────────────────────────

    def _touch(self, level: StockLevel, new_qty: int,
               *, now: float | None = None) -> StockLevel:
        old_qty = int(level.qty)
        level.qty = int(new_qty)
        level.updated_ts = float(now if now is not None else time.time())
        if level.qty <= 0:
            level.qty = 0
            level.was_out = True
            level.restocked = False
        elif old_qty <= 0 and level.was_out:
            level.restocked = True
            level.was_out = False
        return level

    def set_qty(self, product_id: str, qty: int, *,
                threshold: int | None = None,
                now: float | None = None) -> StockLevel:
        """Set an absolute counted quantity (negative → ValueError)."""
        pid = str(product_id or "").strip()
        if not pid:
            raise ValueError("stock needs a product_id")
        if int(qty) < 0:
            raise ValueError("stock qty must be non-negative")
        level = self._levels.get(pid)
        if level is None:
            level = StockLevel(product_id=pid,
                               threshold=int(threshold or 0))
            self._levels[pid] = level
        elif threshold is not None:
            level.threshold = int(threshold)
        return self._touch(level, int(qty), now=now)

    def set_threshold(self, product_id: str, threshold: int) -> StockLevel:
        pid = str(product_id or "").strip()
        if not pid:
            raise ValueError("stock needs a product_id")
        if int(threshold) < 0:
            raise ValueError("low-stock threshold must be non-negative")
        level = self._levels.get(pid)
        if level is None:
            level = StockLevel(product_id=pid, threshold=int(threshold))
            self._levels[pid] = level
        else:
            level.threshold = int(threshold)
        return level

    def adjust(self, product_id: str, delta: int, *,
               now: float | None = None) -> StockLevel:
        """Add (positive) or remove (negative) units; floor at 0."""
        pid = str(product_id or "").strip()
        if not pid:
            raise ValueError("stock needs a product_id")
        level = self._levels.get(pid)
        if level is None:
            level = StockLevel(product_id=pid)
            self._levels[pid] = level
        return self._touch(level, int(level.qty) + int(delta), now=now)

    def decrement(self, product_id: str, qty: int = 1, *,
                  now: float | None = None) -> dict[str, Any]:
        """Remove ``qty`` units for a sale. Floors at 0.

        Returns ``{ok, sold, shortfall}`` — ``shortfall`` > 0 means the
        shop sold more than it had on the books (oversell, flagged
        honestly rather than hidden).
        """
        if int(qty) <= 0:
            raise ValueError("decrement qty must be positive")
        before = self.qty(product_id)
        sold = min(int(qty), before)
        self.adjust(product_id, -int(qty), now=now)
        return {"ok": True, "sold": sold,
                "shortfall": int(qty) - sold,
                "remaining": self.qty(product_id)}

    # ── alerts ─────────────────────────────────────────────────────

    def low_stock(self, catalog: Any = None) -> list[dict[str, Any]]:
        """Every product at or below its threshold.

        Products tracked here plus catalog products with a ``stock``
        field but no ledger row (their catalog stock is the truth
        until the ledger adopts them). Sorted most urgent first.
        """
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        for level in self.list_levels():
            seen.add(level.product_id)
            if level.qty <= self.threshold_for(level.product_id):
                out.append({
                    "product_id": level.product_id,
                    "qty": level.qty,
                    "threshold": self.threshold_for(level.product_id),
                    "out": level.qty <= 0,
                })
        if catalog is not None:
            items = catalog.list() if hasattr(catalog, "list") else catalog
            for p in items or []:
                pid = str(p.get("id") or "")
                if not pid or pid in seen:
                    continue
                stock = p.get("stock")
                if stock is None:
                    continue
                if int(stock) <= self.default_threshold:
                    out.append({
                        "product_id": pid,
                        "qty": int(stock),
                        "threshold": self.default_threshold,
                        "out": int(stock) <= 0,
                    })
        out.sort(key=lambda r: (r["qty"], r["product_id"]))
        return out

    def sync_to_catalog(self, catalog: Any) -> list[str]:
        """Copy counted quantities into catalog ``stock`` fields.

        Returns the product ids updated. The catalog keeps its own
        display stock; this is what makes ``/store products list``
        agree with the counted ledger.
        """
        updated = []
        for level in self.list_levels():
            product = catalog.get(level.product_id)
            if product is None:
                continue
            product["stock"] = int(level.qty)
            catalog.upsert(product)
            updated.append(level.product_id)
        return updated


def low_stock_alerts(stock: CountedStock, catalog: Any = None,
                     *, product_names: dict[str, str] | None = None) -> str:
    """Owner-facing low-stock alert text (empty string when all fine)."""
    low = stock.low_stock(catalog)
    if not low:
        return ""
    names = product_names or {}
    lines = ["⚠️ low stock:"]
    for row in low:
        name = names.get(row["product_id"], row["product_id"])
        state = "OUT OF STOCK" if row["out"] else (
            f"{row['qty']} left (alert at {row['threshold']})")
        lines.append(f"• {name}: {state}")
    return "\n".join(lines)
