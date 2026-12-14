"""Business ops extras: best times to post, posts that sell, order
status answers, and the morning digest.

Every answer here is grounded in the shop's own recorded data:

* **Best times to post** come from the shop's own posted-post
  engagement (``content_pipeline.optimal_windows`` over the social
  db) first. Competitor timestamps are a second source — only when
  real competitor posts are supplied. When neither exists the answer
  is "no data yet", never a plausible-looking generic schedule. The
  competitor module's default scrape seam stays honestly empty; this
  module does not invent a scraper for it.
* **Posts that sell** join sales to posts on the sale's ``post_id`` —
  only sales that actually carry one. A post with no linked sale is
  reported as unattributed, never credited by guesswork.
* **Order status** reads payments, invoices, shipments and tickets —
  the answer is what is on record, or "no record found".
* **Digest** is the morning one-pager: sales, low stock, care due,
  open tickets.

Stdlib only.
"""

from __future__ import annotations

import time
from datetime import datetime
from typing import Any

__all__ = [
    "best_times_to_post",
    "posts_that_sell",
    "order_status",
    "business_digest",
]


def best_times_to_post(*, db: Any = None,
                       competitor_posts: list[Any] | None = None,
                       days: int = 90, n: int = 5,
                       now: datetime | None = None) -> dict[str, Any]:
    """Best posting times from real data — own metrics first.

    Returns ``{source, from_data, windows, by_hour, by_weekday,
    note}``. ``source`` is ``own_metrics`` when the shop's own posted
    posts produced windows, ``competitor`` when real competitor posts
    did, and ``none`` when there is nothing to learn from — in which
    case ``windows`` is empty and the note says so plainly. The
    fallback generic windows inside ``optimal_windows`` are *not*
    surfaced as data: a fallback is labelled a fallback.
    """
    now = now or datetime.now()
    if db is not None:
        try:
            from ..social.content_pipeline import optimal_windows

            windows, from_data = optimal_windows(db, days=days, n=n,
                                                 now=now)
            if from_data:
                return {
                    "source": "own_metrics",
                    "from_data": True,
                    "windows": [w.isoformat() for w in windows],
                    "by_hour": [],
                    "by_weekday": [],
                    "note": ("from your own posted posts' engagement "
                             f"(last {days} days)"),
                }
        except Exception:  # noqa: BLE001 — no social db/table → try next source
            pass
    if competitor_posts:
        try:
            from ..marketing.competitor import best_times

            result = best_times(competitor_posts)
            if result.get("best_hour") is not None:
                return {
                    "source": "competitor",
                    "from_data": True,
                    "windows": [],
                    "by_hour": result.get("by_hour", []),
                    "by_weekday": result.get("by_weekday", []),
                    "note": ("from competitor public post timestamps "
                             f"({len(competitor_posts)} posts) — "
                             "competitor timing, not your audience"),
                }
        except Exception:  # noqa: BLE001 — competitor analysis never raises anyway
            pass
    return {
        "source": "none",
        "from_data": False,
        "windows": [],
        "by_hour": [],
        "by_weekday": [],
        "note": ("no engagement data yet — no posted posts with metrics "
                 "on record and no competitor posts supplied. Post when "
                 "your customers are online and the next report will "
                 "learn from it."),
    }


def posts_that_sell(sales: Any, posts: list[Any] | None,
                    *, since: float = 0.0,
                    until: float = float("inf")) -> dict[str, Any]:
    """Join sales to the posts that drove them (``sale.post_id`` only).

    ``posts`` are dicts/objects with ``id`` and ``text`` (or ``content``).
    Returns ranked posts by attributed revenue plus the unattributed
    share. A post is never credited with a sale that does not name it.
    """
    by_id: dict[str, dict[str, Any]] = {}
    for p in posts or []:
        data = p if isinstance(p, dict) else getattr(p, "__dict__", {}) or {}
        pid = str(data.get("id") or "")
        if pid:
            by_id[pid] = {
                "post_id": pid,
                "text": str(data.get("text") or data.get("content") or ""),
                "units": 0, "revenue_minor": 0, "orders": 0,
            }
    rows = []
    for row in sales or []:
        data = row.to_dict() if hasattr(row, "to_dict") else dict(row)
        rows.append(data)
    total_units = 0
    attributed_units = 0
    for r in rows:
        ts = float(r.get("ts") or 0)
        if not (since <= ts < until):
            continue
        qty = int(r.get("qty") or 0)
        total_units += qty
        post_id = str(r.get("post_id") or "").strip()
        if post_id and post_id in by_id:
            agg = by_id[post_id]
            agg["units"] += qty
            agg["revenue_minor"] += int(r.get("amount_minor") or 0)
            agg["orders"] += 1
            attributed_units += qty
    ranked = sorted((a for a in by_id.values() if a["orders"] > 0),
                    key=lambda a: (-a["revenue_minor"], -a["units"]))
    return {
        "posts": ranked,
        "total_units": total_units,
        "attributed_units": attributed_units,
        "unattributed_units": total_units - attributed_units,
        "has_data": total_units > 0,
    }


def order_status(store: Any, query: str) -> dict[str, Any]:
    """Answer 'where is my order?' from recorded data.

    ``query`` is a payment reference, an order ref, or a customer name.
    The answer assembles payment → invoice → shipment → ticket, and
    says plainly which links are missing. Never invents a status.
    """
    q = (query or "").strip()
    if not q:
        return {"ok": False, "query": q,
                "message": "give a payment reference, order ref, or "
                           "customer name."}
    gateway = store.gateway()
    q_lower = q.lower()
    payments = [p for p in gateway.payments
                if q_lower in str(p.reference or "").lower()
                or q_lower in str(p.customer or "").lower()
                or q_lower == str(p.id or "").lower()]
    invoices = [i for i in gateway.invoices
                if q_lower in str(i.customer or "").lower()
                or q_lower == str(i.id or "").lower()]
    shipments = [s for s in store.list_shipments()
                 if q_lower in str(s.get("order_ref") or "").lower()
                 or q_lower in str(s.get("waybill") or "").lower()
                 or q_lower in str(s.get("recipient") or "").lower()]
    inbox = store.inbox()
    tickets = [t for t in inbox.tickets
               if q_lower in str(t.customer or "").lower()
               or q_lower in str(t.message or "").lower()]
    found = bool(payments or invoices or shipments or tickets)
    lines = [f"🔎 order lookup — {q!r}", ""]
    if not found:
        lines.append("No payment, invoice, shipment or ticket on record "
                     "matches that. Check the reference spelling, or "
                     "record the sale with /store sale record.")
        return {"ok": False, "query": q, "found": False,
                "message": "\n".join(lines)}
    for p in payments:
        lines.append(f"• payment {p.reference}: {p.status} — "
                     f"{p.amount_minor / 100:,.2f} {p.currency} "
                     f"({p.provider}, {p.channel})")
    for i in invoices:
        lines.append(f"• invoice {i.id}: {i.customer} — "
                     f"{i.amount_minor / 100:,.2f} {i.currency} "
                     f"({i.status})")
    for s in shipments:
        lines.append(f"• shipment: {s.get('carrier')} waybill "
                     f"{s.get('waybill')} (order {s.get('order_ref', '—')})")
    for t in tickets:
        lines.append(f"• ticket {t.id}: {t.status} — "
                     f"{str(t.message)[:80]}")
    if payments and not shipments:
        lines.append("")
        lines.append("_Paid, but no shipment on record yet — "
                     "record it with /store ship send._")
    return {"ok": True, "query": q, "found": True,
            "payments": [p.to_dict() for p in payments],
            "invoices": [i.to_dict() for i in invoices],
            "shipments": shipments,
            "tickets": [t.to_dict() for t in tickets],
            "message": "\n".join(lines)}


def business_digest(store: Any, *, now: float | None = None,
                    days: float = 1.0, db: Any = None,
                    store_name: str = "your business") -> str:
    """Morning digest: sales, low stock, care due, open tickets.

    Everything is counted from the store's own records. An empty shop
    gets an honest empty digest, not a cheerful fabrication.
    """
    from .analytics import what_sold_summary
    from .loyalty import LoyaltyCare
    from .stock import CountedStock, low_stock_alerts

    now = float(now if now is not None else time.time())
    since = now - float(days) * 86400
    label = "today" if days <= 1 else f"last {days:g} day(s)"
    sales = store.list_sales()
    summary = what_sold_summary(sales, since=since, until=now)
    gateway = store.gateway()
    stock = CountedStock(store.list_stock_rows())
    catalog = store.catalog()
    names = {str(p.get("id")): str(p.get("name"))
             for p in catalog.list()}
    care = LoyaltyCare(store.list_care())
    due = care.due_care(sales, gateway.payments,
                        restocked=stock.restocked_ids(), now=now)
    inbox = store.inbox()
    open_tickets = [t for t in inbox.tickets
                    if str(t.status or "").lower() in ("open", "new")]
    lines = [f"# ☀️ Business digest — {store_name} ({label})", ""]
    if summary["has_data"]:
        lines.append(
            f"**Sold:** {summary['total_units']} unit(s), "
            f"₦{summary['total_revenue_minor'] / 100:,.2f} "
            f"across {summary['sale_rows']} sale(s).")
        for b in summary["bestsellers"][:3]:
            lines.append(f"• bestseller: {b['product_name']} "
                         f"({b['units']} unit(s))")
    else:
        lines.append("_No sales recorded in this period._")
    lines.append("")
    alerts = low_stock_alerts(stock, catalog, product_names=names)
    lines.append(alerts if alerts else "✅ No low-stock alerts.")
    lines.append("")
    if due:
        lines.append(f"💛 Customer care due ({len(due)} draft(s) — "
                     "approve before anything is sent):")
        for d in due:
            lines.append(f"• [{d.kind}] {d.customer}: {d.reason}")
    else:
        lines.append("💛 No customer care due.")
    lines.append("")
    lines.append(f"🎫 Open tickets: {len(open_tickets)}.")
    best = best_times_to_post(db=db)
    if best["from_data"]:
        lines.append("")
        lines.append("🕐 Best times to post: from your own data — "
                     + ", ".join(best["windows"][:3]))
    else:
        lines.append("")
        lines.append("🕐 Best times to post: " + best["note"])
    return "\n".join(lines)
