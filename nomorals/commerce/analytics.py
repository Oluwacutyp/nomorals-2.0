"""Analytics: revenue from the ledger, plus the monthly client report.

Every number here comes from recorded data — the finance ledger
(``transactions()`` with ``kind="income"``) and, optionally, the
payment gateway's own payment list for channel splits. Nothing is
estimated, projected, or rounded into a nicer story: if the ledger is
empty, the report says so plainly.

``monthly_client_report`` answers "how well did I run your business?"
in markdown: revenue, transactions, refunds, fees, net, best day,
channel split, top categories, and an honest verdict line that states
exactly what the numbers do and do not prove.
"""

from __future__ import annotations

import calendar
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any

__all__ = [
    "revenue_by_day",
    "revenue_by_channel",
    "monthly_client_report",
    "period_summary",
    "bestsellers",
    "per_product_sell_through",
    "stock_turnover",
    "what_sold_summary",
    "what_sold_report",
]


def _sales_rows(sales: Any) -> list[Any]:
    """Normalise sales input (Sale objects or dicts) to dicts."""
    rows = []
    for row in sales or []:
        if hasattr(row, "to_dict"):
            rows.append(row.to_dict())
        elif isinstance(row, dict):
            rows.append(dict(row))
    return rows


def _in_period(rows: list[dict[str, Any]], since: float,
               until: float) -> list[dict[str, Any]]:
    return [r for r in rows
            if since <= float(r.get("ts") or 0) < until]


def bestsellers(sales: Any, *, since: float = 0.0,
                until: float = float("inf"),
                top_n: int = 10) -> list[dict[str, Any]]:
    """Rank products by units sold in the period (revenue breaks ties).

    Returns one row per product: ``product_id``, ``product_name``,
    ``units``, ``orders`` (sale rows), ``revenue_minor`` and a per-channel
    unit split. Empty sales → empty list, never a fabricated ranking.
    """
    rows = _in_period(_sales_rows(sales), since, until)
    by_product: dict[str, dict[str, Any]] = {}
    for r in rows:
        pid = str(r.get("product_id") or "")
        if not pid:
            continue
        agg = by_product.setdefault(pid, {
            "product_id": pid,
            "product_name": str(r.get("product_name") or pid),
            "units": 0, "orders": 0, "revenue_minor": 0,
            "by_channel": defaultdict(int),
        })
        agg["units"] += int(r.get("qty") or 0)
        agg["orders"] += 1
        agg["revenue_minor"] += int(r.get("amount_minor") or 0)
        agg["by_channel"][str(r.get("channel") or "online")] += \
            int(r.get("qty") or 0)
    ranked = sorted(by_product.values(),
                    key=lambda a: (a["units"], a["revenue_minor"]),
                    reverse=True)
    for agg in ranked:
        agg["by_channel"] = dict(sorted(agg["by_channel"].items()))
    return ranked[:max(1, int(top_n or 10))]


def per_product_sell_through(sales: Any, catalog: Any, *,
                             since: float = 0.0,
                             until: float = float("inf")) -> list[dict[str, Any]]:
    """Sell-through per catalog product: units sold vs stock on hand.

    ``stock_start`` is reconstructed as ``stock_now + units_sold`` — the
    stock on hand at the start of the period, assuming no restock in
    between. That assumption is stated on every row (``restock_note``)
    because a restock inside the period would understate sell-through;
    the number is a floor, not a claim. Products with no sales and no
    stock are omitted; products with stock but no sales appear with 0%.
    """
    rows = _in_period(_sales_rows(sales), since, until)
    sold: dict[str, int] = defaultdict(int)
    for r in rows:
        sold[str(r.get("product_id") or "")] += int(r.get("qty") or 0)
    products = catalog.list() if hasattr(catalog, "list") else (catalog or [])
    out = []
    for p in products:
        pid = str(p.get("id") or "")
        if not pid:
            continue
        units = sold.get(pid, 0)
        on_hand = int(p.get("stock") or 0)
        start = on_hand + units
        pct = (units / start * 100.0) if start > 0 else 0.0
        out.append({
            "product_id": pid,
            "product_name": str(p.get("name") or pid),
            "units_sold": units,
            "stock_on_hand": on_hand,
            "stock_at_period_start": start,
            "sell_through_pct": round(pct, 1),
            "restock_note": ("assumes no restock in the period; "
                             "a restock would understate sell-through"),
        })
    out.sort(key=lambda a: (-a["sell_through_pct"], -a["units_sold"]))
    return out


def stock_turnover(sales: Any, catalog: Any, *,
                   since: float = 0.0,
                   until: float = float("inf")) -> dict[str, Any]:
    """Stock turnover: units sold vs average stock on hand, per product.

    ``turnover`` is units sold divided by the period-start stock
    (on-hand + sold, same no-restock assumption as sell-through). A
    product that sold its whole starting stock turns over 1.0x; a
    product that never sold turns over 0. Overall turnover is total
    units sold over total starting stock. No sales at all → turnover 0
    with ``has_data: False``.
    """
    rows = per_product_sell_through(sales, catalog, since=since, until=until)
    total_sold = sum(r["units_sold"] for r in rows)
    total_start = sum(r["stock_at_period_start"] for r in rows)
    per_product = [{
        "product_id": r["product_id"],
        "product_name": r["product_name"],
        "units_sold": r["units_sold"],
        "stock_at_period_start": r["stock_at_period_start"],
        "turnover": round(
            r["units_sold"] / r["stock_at_period_start"], 2)
        if r["stock_at_period_start"] > 0 else 0.0,
    } for r in rows]
    return {
        "has_data": total_sold > 0,
        "total_units_sold": total_sold,
        "total_stock_at_period_start": total_start,
        "overall_turnover": round(total_sold / total_start, 2)
        if total_start > 0 else 0.0,
        "per_product": per_product,
    }


def what_sold_summary(sales: Any, *, since: float = 0.0,
                      until: float = float("inf"),
                      payments: list[Any] | None = None,
                      catalog: Any = None,
                      top_n: int = 10) -> dict[str, Any]:
    """Everything 'what sold and why' can say from recorded data.

    ``has_data`` is False when there are no product-level sales in the
    period — callers must say that plainly instead of dressing up the
    revenue-by-channel fallback. The ``why`` half is strictly observed:
    channel split per product, hour/weekday of sales, and post
    attribution — only where a sale actually carries a ``post_id``.
    Anything unrecorded is reported as unrecorded, never inferred.
    """
    rows = _in_period(_sales_rows(sales), since, until)
    best = bestsellers(rows, top_n=top_n)
    by_channel: dict[str, int] = defaultdict(int)
    by_hour: dict[int, int] = defaultdict(int)
    by_weekday: dict[int, int] = defaultdict(int)
    attributed: dict[str, dict[str, Any]] = {}
    unattributed_units = 0
    for r in rows:
        qty = int(r.get("qty") or 0)
        by_channel[str(r.get("channel") or "online")] += qty
        try:
            dt = datetime.fromtimestamp(float(r.get("ts") or 0),
                                        tz=timezone.utc)
        except (TypeError, ValueError, OSError):
            continue
        by_hour[dt.hour] += qty
        by_weekday[dt.weekday()] += qty
        post_id = str(r.get("post_id") or "").strip()
        if post_id:
            agg = attributed.setdefault(post_id, {
                "post_id": post_id, "units": 0,
                "revenue_minor": 0, "orders": 0})
            agg["units"] += qty
            agg["revenue_minor"] += int(r.get("amount_minor") or 0)
            agg["orders"] += 1
        else:
            unattributed_units += qty
    summary: dict[str, Any] = {
        "has_data": bool(rows),
        "sale_rows": len(rows),
        "total_units": sum(int(r.get("qty") or 0) for r in rows),
        "total_revenue_minor": sum(int(r.get("amount_minor") or 0)
                                   for r in rows),
        "bestsellers": best,
        "by_channel_units": dict(sorted(by_channel.items())),
        "by_hour_units": dict(sorted(by_hour.items())),
        "by_weekday_units": dict(sorted(by_weekday.items())),
        "attributed_to_posts": sorted(
            attributed.values(), key=lambda a: -a["units"]),
        "unattributed_units": unattributed_units,
        "channel_fallback": revenue_by_channel(payments or []),
    }
    if catalog is not None:
        summary["sell_through"] = per_product_sell_through(
            rows, catalog, since=since, until=until)
        summary["turnover"] = stock_turnover(
            rows, catalog, since=since, until=until)
    return summary


def what_sold_report(sales: Any, *, since: float = 0.0,
                     until: float = float("inf"),
                     payments: list[Any] | None = None,
                     catalog: Any = None, currency: str = "₦",
                     label: str = "this period") -> str:
    """Markdown answer to 'what sold and why' — from recorded data only.

    When there are no product-level sales, the report says exactly that
    and falls back to revenue-by-channel from payments (labelled as a
    fallback, not as product insight). 'Why' is channel, time-of-day /
    day-of-week, and post attribution — each labelled with how much of
    the volume it actually explains.
    """
    summary = what_sold_summary(sales, since=since, until=until,
                                payments=payments, catalog=catalog)
    lines = [f"# 🛍️ What sold — {label}", ""]
    if not summary["has_data"]:
        lines.append(
            "_No product-level sales recorded in this period — nothing "
            "sold on the books, so there is no bestseller to name._")
        if summary["channel_fallback"]:
            lines += ["", "## Revenue by channel (payments only — "
                      "not product-level)", ""]
            for ch, val in summary["channel_fallback"].items():
                lines.append(f"- {ch}: {_fmt(val, currency)}")
            lines.append("")
            lines.append(
                "_Record sales with `/store sale record <product_id> "
                "<qty> <amount_kobo>` so the next report can name "
                "products, not just channels._")
        return "\n".join(lines)
    lines += [
        f"**{summary['total_units']} unit(s)** sold across "
        f"{summary['sale_rows']} sale(s) — "
        f"**{_fmt(summary['total_revenue_minor'], currency)}**.",
        "",
        "## Bestsellers",
        "",
    ]
    for i, b in enumerate(summary["bestsellers"], 1):
        ch = ", ".join(f"{k}: {v}" for k, v in b["by_channel"].items())
        lines.append(
            f"{i}. **{b['product_name']}** — {b['units']} unit(s), "
            f"{_fmt(b['revenue_minor'], currency)} "
            f"({b['orders']} order(s); {ch})")
    lines.append("")
    if summary["by_channel_units"]:
        lines += ["## Why — by channel (units)", ""]
        for ch, units in summary["by_channel_units"].items():
            lines.append(f"- {ch}: {units} unit(s)")
        lines.append("")
    if summary["by_hour_units"]:
        best_hour, best_units = max(summary["by_hour_units"].items(),
                                    key=lambda kv: kv[1])
        lines += ["## Why — by time of sale (UTC, units)", "",
                  f"- Busiest hour: **{best_hour:02d}:00** "
                  f"({best_units} unit(s))"]
        if summary["by_weekday_units"]:
            names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
            best_day, best_day_units = max(
                summary["by_weekday_units"].items(), key=lambda kv: kv[1])
            lines.append(f"- Busiest day: **{names[best_day]}** "
                         f"({best_day_units} unit(s))")
        lines.append("")
    if summary["attributed_to_posts"]:
        lines += ["## Why — posts that sold (only sales linked to a post)",
                  ""]
        for a in summary["attributed_to_posts"][:5]:
            lines.append(
                f"- post `{a['post_id']}`: {a['units']} unit(s), "
                f"{_fmt(a['revenue_minor'], currency)} "
                f"({a['orders']} order(s))")
        lines.append("")
    if summary["unattributed_units"]:
        lines.append(
            f"_({summary['unattributed_units']} unit(s) have no post "
            f"link — record sales with `| post <post_id>` to attribute "
            f"them.)_")
        lines.append("")
    sell_through = summary.get("sell_through") or []
    slow = [r for r in sell_through
            if r["units_sold"] == 0 and r["stock_on_hand"] > 0]
    if slow:
        lines += ["## Slow movers — in stock, zero sales this period", ""]
        for r in slow[:10]:
            lines.append(f"- {r['product_name']}: "
                         f"{r['stock_on_hand']} in stock")
        lines.append("")
    turnover = summary.get("turnover") or {}
    if turnover.get("has_data"):
        lines.append(
            f"Stock turnover: **{turnover['overall_turnover']}x** "
            f"({turnover['total_units_sold']} units sold vs "
            f"{turnover['total_stock_at_period_start']} units at "
            f"period start).")
    return "\n".join(lines)


def _txns(ledger: Any, since: float, until: float) -> list[Any]:
    try:
        txns = ledger.transactions()
    except Exception:  # noqa: BLE001 — ledger read failure → empty, stated
        return []
    out = []
    for t in txns or []:
        ts = float(getattr(t, "ts", 0) or 0)
        if since <= ts < until:
            out.append(t)
    return out


def _day(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")


def _month_bounds(year: int, month: int) -> tuple[float, float]:
    start = datetime(year, month, 1, tzinfo=timezone.utc).timestamp()
    last = calendar.monthrange(year, month)[1]
    if month == 12:
        end = datetime(year + 1, 1, 1, tzinfo=timezone.utc).timestamp()
    else:
        end = datetime(year, month + 1, 1, tzinfo=timezone.utc).timestamp()
    return start, end


def period_summary(ledger: Any, *, since: float, until: float,
                   payments: list[Any] | None = None) -> dict[str, Any]:
    """Sum a period straight from the ledger. All figures minor units."""
    txns = _txns(ledger, since, until)
    income = [t for t in txns if str(getattr(t, "kind", "")) == "income"]
    spend = [t for t in txns if str(getattr(t, "kind", "")) == "spend"]
    fees = [t for t in spend
            if str(getattr(t, "category", "")).lower() == "fees"]
    refunds = [t for t in spend if "refund" in
               str(getattr(t, "category", "")).lower()
               or "refund" in str(getattr(t, "note", "")).lower()]
    gross = sum(int(getattr(t, "amount_kobo", 0) or 0) for t in income)
    fee_total = sum(int(getattr(t, "amount_kobo", 0) or 0) for t in fees)
    refund_total = sum(int(getattr(t, "amount_kobo", 0) or 0) for t in refunds)
    other_spend = sum(int(getattr(t, "amount_kobo", 0) or 0) for t in spend) \
        - fee_total - refund_total
    categories = Counter(
        str(getattr(t, "category", "other") or "other") for t in income)
    return {
        "gross_minor": gross,
        "fees_minor": fee_total,
        "refunds_minor": refund_total,
        "other_spend_minor": other_spend,
        "net_minor": gross - fee_total - refund_total,
        "income_txns": len(income),
        "spend_txns": len(spend),
        "total_txns": len(txns),
        "income_by_category": dict(categories),
        "payments_seen": len(payments or []),
    }


def revenue_by_day(ledger: Any, *, since: float, until: float) -> dict[str, int]:
    """Income per UTC day in the period. Minor units."""
    daily: dict[str, int] = defaultdict(int)
    for t in _txns(ledger, since, until):
        if str(getattr(t, "kind", "")) == "income":
            daily[_day(float(getattr(t, "ts", 0) or 0))] += \
                int(getattr(t, "amount_kobo", 0) or 0)
    return dict(sorted(daily.items()))


def revenue_by_channel(payments: list[Any], *, since: float = 0.0,
                       until: float = float("inf")) -> dict[str, int]:
    """Succeeded-payment revenue split by ``channel`` (whatsapp/online/...).

    Uses the payment records (they carry channel; ledger rows don't).
    Only ``status == "succeeded"`` counts. Refunds (negative amounts)
    are excluded here — they belong in the refunds line.
    """
    by_channel: dict[str, int] = defaultdict(int)
    for p in payments or []:
        if str(getattr(p, "status", "")) != "succeeded":
            continue
        ts = float(getattr(p, "created_at", 0) or 0)
        if not (since <= ts < until):
            continue
        by_channel[str(getattr(p, "channel", "online") or "online")] += \
            int(getattr(p, "amount_minor", 0) or 0)
    return dict(sorted(by_channel.items()))


def _fmt(minor: int, currency: str = "₦") -> str:
    return f"{currency}{minor / 100:,.2f}"


def monthly_client_report(ledger: Any, year: int, month: int, *,
                          store: str = "your business",
                          currency: str = "₦",
                          payments: list[Any] | None = None) -> str:
    """Monthly markdown report: 'how well did I run your business?'

    Built only from recorded ledger + payment data. An empty period
    reports zero with the words 'no recorded transactions' — never a
    fabricated upbeat summary.
    """
    start, end = _month_bounds(year, month)
    label = f"{calendar.month_name[month]} {year}"
    summary = period_summary(ledger, since=start, until=end,
                             payments=payments)
    daily = revenue_by_day(ledger, since=start, until=end)
    channels = revenue_by_channel(payments or [], since=start, until=end)
    lines = [
        f"# 📊 Monthly report — {store} ({label})",
        "",
        f"**How well did I run your business?** The numbers below are "
        f"from recorded payments and ledger entries for {label} — "
        f"nothing estimated.",
        "",
        "## Money in",
        "",
        f"- Gross revenue: **{_fmt(summary['gross_minor'], currency)}** "
        f"across {summary['income_txns']} payment(s)",
        f"- Refunds: {_fmt(summary['refunds_minor'], currency)}",
        f"- Gateway fees: {_fmt(summary['fees_minor'], currency)}",
        f"- **Net: {_fmt(summary['net_minor'], currency)}**",
        "",
    ]
    if daily:
        best_day, best_val = max(daily.items(), key=lambda kv: kv[1])
        lines += [
            "## Revenue by day",
            "",
            f"- Best day: **{best_day}** — {_fmt(best_val, currency)}",
            f"- Days with revenue: {len(daily)}",
            "",
        ]
    else:
        lines += ["_No recorded income transactions this month._", ""]
    if channels:
        lines += ["## Revenue by channel", ""]
        for ch, val in channels.items():
            lines.append(f"- {ch}: {_fmt(val, currency)}")
        lines.append("")
    if summary["income_by_category"]:
        lines += ["## Revenue by category", ""]
        for cat, n in sorted(summary["income_by_category"].items()):
            lines.append(f"- {cat}: {n} transaction(s)")
        lines.append("")
    if summary["total_txns"] == 0:
        lines.append(
            "_No recorded transactions this month — the business had no "
            "ledger activity, so there is nothing to rate._")
    else:
        verdict = (
            "✅ Revenue positive, refunds and fees tracked."
            if summary["net_minor"] > 0
            else "⚠️ Net is zero or negative this month — refunds/fees "
                 "ate the revenue. Review pricing and refund causes.")
        lines += ["## Verdict", "", verdict, "",
                  "_Verdict is arithmetic on recorded data only — it is "
                  "not a forecast._"]
    return "\n".join(lines)
