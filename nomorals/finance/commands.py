"""Chat command handlers: /spend, /budget, /spending, /mandate, /balances,
/alert, /goal, /insights, /recurring, /subscriptions, /trade, /import."""

from __future__ import annotations

import re
import time
from datetime import date
from typing import Any

from ..core.logging_setup import get_logger
from .budgets import (
    BudgetStore,
    budget_status,
    finance_paths,
    finance_store_path,
    month_key,
    render_budget_grid,
)
from .ledger import Ledger, format_naira, parse_amount
from .limits import apply_max, clamp_window, env_window_days

_log = get_logger(__name__)

# /spend 5k on transport for lunch  → amount, category, note
_RE_SPEND_ON = re.compile(
    r"^\s*(?P<amount>\S+)\s+on\s+(?P<category>[a-zA-Z][\w-]*)\s*(?P<note>.*)$")
_RE_SPEND_BARE = re.compile(r"^\s*(?P<amount>\S+)\s*(?P<note>.*)$")


def _ledger_budgets(context: Any) -> tuple[Ledger, BudgetStore]:
    settings = getattr(context, "settings", None)
    ledger_path, budgets_path = finance_paths(settings)
    return Ledger(ledger_path), BudgetStore(budgets_path)


def parse_spend_tail(tail: str) -> dict[str, Any] | None:
    """/spend <amount> [on <category>] [note...] → dict or None.

    Returns {"amount_kobo", "category" (may be ""), "note"}.
    """
    tail = (tail or "").strip()
    m = _RE_SPEND_ON.match(tail)
    if m:
        kobo = parse_amount(m.group("amount"))
        if kobo is None:
            return None
        return {"amount_kobo": kobo,
                "category": m.group("category").strip().lower(),
                "note": m.group("note").strip()}
    m = _RE_SPEND_BARE.match(tail)
    if m:
        kobo = parse_amount(m.group("amount"))
        if kobo is None:
            return None
        return {"amount_kobo": kobo, "category": "",
                "note": m.group("note").strip()}
    return None


def control_spend(tail: str, context: Any) -> str:
    """/spend <amount> [on <category>] [note...] — log a spend."""
    parsed = parse_spend_tail(tail)
    if parsed is None:
        return ("usage: /spend <amount> [on <category>] [note...]\n"
                "e.g. /spend 5k on transport — or /spend 2000 lunch at mama put")
    ledger, _ = _ledger_budgets(context)
    txn = ledger.log(parsed["amount_kobo"],
                     category=parsed["category"] or None,
                     note=parsed["note"])
    bits = [f"logged {format_naira(txn.amount_kobo)} → {txn.category}"]
    if txn.note:
        bits.append(f"({txn.note})")
    return " ".join(bits)


def control_budget(tail: str, context: Any) -> str:
    """/budget set <category> <amount> | /budget list."""
    _, budgets = _ledger_budgets(context)
    parts = (tail or "").split()
    if not parts or parts[0].lower() == "list":
        items = budgets.list_budgets()
        lines = [f"budgets — {month_key()}"]
        for cat, amt in sorted(items.items()):
            lines.append(f"  • {cat}: {format_naira(amt)}")
        if not items:
            lines.append("  none yet — /budget set food 50k")
        return "\n".join(lines)
    if parts[0].lower() == "set" and len(parts) >= 3:
        category = parts[1].lower()
        kobo = parse_amount(parts[2])
        if kobo is None or kobo <= 0:
            return f"couldn't parse amount {parts[2]!r} — try /budget set food 50k"
        budgets.set_budget(category, kobo)
        return f"budget set: {category} → {format_naira(kobo)}/month"
    return ("usage: /budget set <category> <amount>  ·  /budget list\n"
            "e.g. /budget set food 50k")


def control_spending(tail: str, context: Any) -> str:
    """/spending [week|month] — summary vs budgets."""
    from .budgets import weekly_digest

    ledger, budgets = _ledger_budgets(context)
    period = (tail or "").strip().lower() or "month"
    if period == "week":
        return weekly_digest(ledger, budgets)
    if period != "month":
        return "usage: /spending [week|month]"
    statuses = budget_status(ledger, budgets, month_key())
    return render_budget_grid(statuses, month_key())


# ── /mandate ───────────────────────────────────────────────────────────

def control_mandate(tail: str, context: Any) -> str:
    """/mandate issue <scope> <per-txn> [per-day] [ttl-days] [per-week] [per-month]
    /mandate list | /mandate describe <id> | /mandate revoke <id> | /mandate revoke-all

    The one mandate handler (AA-51, 2026-11-05): the partner
    runtime's second dispatch branch and its mixin handler
    (``_control_mandate``) were unreachable and are consolidated
    here.  That handler's documented grammar survives the merge:
    per-day is optional (default 4× the per-transaction cap) and
    ``stop all`` is accepted as a synonym for ``revoke-all`` — both
    spellings are what the command catalogue has always promised.
    """
    from .mandate import SCOPE_ALL, SCOPE_TRANSFER, SCOPE_TRAVEL, MandateStore, mandate_remaining

    store = MandateStore(finance_store_path(getattr(context, "settings", None), "mandates.json"))
    parts = (tail or "").split()
    if not parts or parts[0].lower() == "list":
        mandates = store.list("owner")
        if not mandates:
            return ("no payment mandates. Money can't move until you issue "
                    "one:\n/mandate issue transfer 50k 200k  — ₦50k/txn, "
                    "₦200k/day, 30 days")
        lines = ["payment mandates:"]
        now = time.time()
        for m in mandates:
            state = ("revoked" if m.revoked else
                     "expired" if m.expires_at <= now else "ACTIVE")
            caps = (f"{format_naira(m.cap_per_txn)}/txn "
                    f"{format_naira(m.cap_per_day)}/day")
            if m.cap_per_week:
                caps += f" {format_naira(m.cap_per_week)}/wk"
            if m.cap_per_month:
                caps += f" {format_naira(m.cap_per_month)}/mo"
            lines.append(f"  • {m.id} [{state}] scope={m.scope} {caps}")
        return "\n".join(lines)
    verb = parts[0].lower()
    if verb == "stop" and len(parts) >= 2 and parts[1].lower() == "all":
        verb = "revoke-all"  # documented synonym, see docstring
    if verb == "describe" and len(parts) >= 2:
        m = store.get(parts[1])
        if m is None:
            return f"no mandate {parts[1]!r} found."
        settings = getattr(context, "settings", None)
        ledger_path, _ = finance_paths(settings)
        rem = mandate_remaining(m, Ledger(ledger_path))
        rem_txt = ", ".join(f"{k}: {format_naira(v)}"
                            for k, v in rem.items())
        return m.describe() + f"\nremaining → {rem_txt}"
    if verb == "issue" and len(parts) >= 3:
        scope = parts[1].lower()
        if scope not in (SCOPE_TRANSFER, SCOPE_TRAVEL, SCOPE_ALL):
            return (f"unknown scope {scope!r} — use transfer, travel, or all")
        txn_kobo = parse_amount(parts[2])
        # Per-day is optional (the documented grammar): default 4×
        # the per-transaction cap, the retired handler's rule.
        day_kobo = (parse_amount(parts[3]) if len(parts) >= 4
                    else (txn_kobo * 4 if txn_kobo is not None else None))
        if txn_kobo is None or txn_kobo <= 0 or day_kobo is None:
            return ("couldn't parse caps — "
                    "e.g. /mandate issue transfer 50k 200k")
        ttl = 30.0
        week_kobo = month_kobo = None
        if len(parts) >= 5:
            try:
                ttl = float(parts[4])
            except ValueError:
                return f"couldn't parse ttl {parts[4]!r} (days)"
        if len(parts) >= 6:
            week_kobo = parse_amount(parts[5])
            if week_kobo is None:
                return f"couldn't parse weekly cap {parts[5]!r}"
        if len(parts) >= 7:
            month_kobo = parse_amount(parts[6])
            if month_kobo is None:
                return f"couldn't parse monthly cap {parts[6]!r}"
        try:
            m = store.issue(scope=scope, cap_per_txn=txn_kobo,
                            cap_per_day=day_kobo, ttl_days=ttl,
                            cap_per_week=week_kobo,
                            cap_per_month=month_kobo)
        except Exception as exc:
            return f"couldn't issue mandate: {exc}"
        return (f"mandate issued: {m.id}\n" + m.describe() +
                f"\nRevoke anytime: /mandate revoke {m.id} "
                f"or /mandate revoke-all")
    if verb == "revoke" and len(parts) >= 2:
        try:
            ok = store.revoke(parts[1])
        except Exception as exc:
            return f"couldn't revoke: {exc}"
        return (f"mandate {parts[1]} revoked — money stops moving on it "
                "immediately." if ok else f"no mandate {parts[1]!r} found.")
    if verb == "revoke-all":
        n = store.revoke_all("owner")
        return f"revoked {n} mandate(s) — all agent spending is now blocked."
    return ("usage:\n"
            "  /mandate issue <transfer|travel|all> <per-txn> [per-day] "
            "[days] [per-week] [per-month]\n"
            "  /mandate list | /mandate describe <id>\n"
            "  /mandate revoke <id> | /mandate revoke-all (or stop all)\n"
            "e.g. /mandate issue transfer 50k 200k 30 1m 3m")


# ── /balances ──────────────────────────────────────────────────────────

def control_balances(tail: str, context: Any) -> str:
    """/balances — unified money view across every connected rail."""
    from .overview import (
        collect_balances,
        render_net_worth_trend,
        render_overview,
        snapshot_net_worth,
    )

    vault = _vault_from_context(context)
    if vault is None:
        return ("the credential vault is locked — no owner credential "
                "could open it (owner seal, power key, or "
                "NM_VAULT_PASSPHRASE), so I can't read rail balances.")
    rails = None
    tail = (tail or "").strip().lower()
    if tail:
        rails = tuple(r.strip() for r in tail.split(",") if r.strip())
    try:
        ov = collect_balances(vault, rails=rails)
        snapshot_net_worth(
            ov, settings=getattr(context, "settings", None))
    except Exception as exc:
        return f"couldn't collect balances: {exc}"
    return (render_overview(ov) + "\n\n" + render_net_worth_trend(
        settings=getattr(context, "settings", None)))


def _vault_from_context(context: Any) -> Any | None:
    """The accounts vault via the one unlock path, or None when no
    owner credential (seal, power key, legacy passphrase) opens it."""
    try:
        from ..accounts.vault import open_vault
        return open_vault(getattr(context, "db", None), context=context,
                          actor="finance")
    except Exception as exc:
        _log.debug("commands._vault_from_context failed", exc_info=True)
        return None


# ── /alert ──────────────────────────────────────────────────────────────

_ALERT_USAGE = ("usage:\n"
                "  /alert add price_above BTC 90000\n"
                "  /alert add price_below BTC/USDT 60000 --market crypto\n"
                "  /alert add pct_change ETH 10\n"
                "  /alert add budget_pct food 0.8\n"
                "  /alert add fx_rate USD 1600\n"
                "  /alert add bill_due <bill name> 3   (3 days ahead)\n"
                "  /alert list\n"
                "  /alert remove <id> | /alert snooze <id> [days]\n"
                "  /alert check   (evaluate now)\n"
                "  /alert sync-bills   (auto-watch detected subscriptions)")


def control_alert(tail: str, context: Any) -> str:
    """/alert add|list|remove|check|snooze|sync-bills — price & money alerts."""
    from .alerts import AlertStore, add_alert, evaluate_alerts, render_alerts, sync_bill_alerts

    settings = getattr(context, "settings", None)
    parts = (tail or "").split()
    if not parts or parts[0].lower() == "list":
        alerts = AlertStore(finance_store_path(settings, "alerts.json")).list()
        if not alerts:
            return "no alerts set.\n" + _ALERT_USAGE
        return render_alerts(alerts)
    verb = parts[0].lower()
    if verb == "remove" and len(parts) >= 2:
        ok = AlertStore(finance_store_path(settings, "alerts.json")).remove(parts[1])
        return (f"alert {parts[1]} removed." if ok
                else f"no alert {parts[1]!r} found.")
    if verb == "snooze" and len(parts) >= 2:
        days = 7.0
        if len(parts) >= 3:
            try:
                days = float(parts[2])
            except ValueError:
                return f"couldn't parse days {parts[2]!r}"
        ok = AlertStore(finance_store_path(settings, "alerts.json")).snooze(parts[1], days=days)
        return (f"alert {parts[1]} snoozed for {days:g} day(s)." if ok
                else f"no alert {parts[1]!r} found.")
    if verb in ("sync-bills", "sync_bills"):
        ledger_path, _ = finance_paths(settings)
        result = sync_bill_alerts(AlertStore(finance_store_path(settings, "alerts.json")),
                                  Ledger(ledger_path), settings=settings)
        return (f"watching {result['total']} recurring charge(s): "
                f"{result['created']} new bill alert(s), "
                f"{result['refreshed']} refreshed.")
    if verb == "check":
        fired_msgs: list[str] = []

        def _notify(title: str, body: str) -> None:
            fired_msgs.append(f"{title}\n{body}")

        result = evaluate_alerts(notify=_notify, settings=settings)
        if result["fired"]:
            return ("checked "
                    f"{result['checked']} alert(s) — {result['fired']} fired:\n"
                    + "\n\n".join(fired_msgs))
        return (f"checked {result['checked']} alert(s) — none firing.")
    if verb == "add" and len(parts) >= 4:
        kind, target = parts[1].lower(), parts[2]
        try:
            threshold = float(parts[3])
        except ValueError:
            return f"threshold must be a number, got {parts[3]!r}"
        market = "crypto"
        for i, p in enumerate(parts):
            if p == "--market" and i + 1 < len(parts):
                market = parts[i + 1]
        try:
            a = add_alert(kind, target, threshold, market=market,
                          store=AlertStore(finance_store_path(settings, "alerts.json")))
        except ValueError as exc:
            return f"couldn't add alert: {exc}\n{_ALERT_USAGE}"
        return (f"alert set: {a.id}\n{a.describe()}\n"
                "I'll check every 15 minutes and ping you when it fires.")
    return _ALERT_USAGE


# ── /fx ─────────────────────────────────────────────────────────────────

def control_fx(tail: str, context: Any) -> str:
    """/fx <amount> <FROM> [to] <TO> | /fx <FROM> <TO> | /fx list.

    Fiat + crypto conversion on the free keyless rate chain
    (``nomorals.finance.fx_rates``). Plain text only — WhatsApp-safe
    (no HTML, no buttons needed). /convert is untouched: it stays
    media conversion in DMs and games-coins in groups.
    """
    from .fx_rates import FX_USAGE, FxRates, FxUnavailable, parse_fx_tail, render_conversion

    settings = getattr(context, "settings", None)
    source = FxRates(cache_path=finance_store_path(settings, "fx_cache.json"))
    parsed = parse_fx_tail(tail)
    if parsed is None:
        return FX_USAGE
    if parsed.get("list"):
        codes = source.list_currencies()
        return ("supported currencies (" + str(len(codes)) + "):\n"
                + ", ".join(codes)
                + "\n\nfiat rates: ExchangeRate-API · "
                  "crypto (BTC, ETH…): fawazahmed0 currency-api\n"
                  "try: /fx 100 USD to NGN")
    from_code, to_code = parsed["from"], parsed["to"]
    try:
        if parsed["amount"] is None:
            conv = source.rate(from_code, to_code)
        else:
            conv = source.convert(parsed["amount"], from_code, to_code)
    except FxUnavailable as exc:
        return (f"couldn't convert {from_code} → {to_code}: {exc}\n"
                "try /fx list for supported currencies.")
    return render_conversion(conv)


# ── /tradingdesk ────────────────────────────────────────────────────────

DESK_CRYPTO = ("BTC", "ETH", "SOL", "BNB", "XRP")
DESK_FX_PAIRS = (("USD", "NGN"), ("EUR", "NGN"), ("GBP", "NGN"))


def control_tradingdesk(tail: str = "", context: Any = None, *,
                        fx_source: Any = None,
                        trade_fn: Any = None) -> str:
    """/tradingdesk — the live board: crypto, gold, naira FX and
    portfolio state on one card (Peace .desk shape, Devon organs).

    No second price-fetch system: every rate rides the same
    ``FxRates`` chain (and cache file) as /fx and the /crypto
    /forex /goldprice doors; portfolio state is ``control_trade``
    "positions", exactly what /portfolio renders. A pair whose
    chain is down is named unavailable on its own line — the rest
    of the board still answers, nothing is faked. /desk stays the
    betting desk and /markets the markets lab; this board is also
    reachable as /desk board and /markets board. Owner-only: the
    portfolio line is personal.
    """
    from .fx_rates import FxRates, FxUnavailable, format_money

    source = fx_source
    if source is None:
        settings = getattr(context, "settings", None)
        source = FxRates(
            cache_path=finance_store_path(settings, "fx_cache.json"))

    def rate_line(label: str, from_code: str, to_code: str) -> str:
        try:
            conv = source.rate(from_code, to_code)
        except FxUnavailable as exc:
            return f"{label} — unavailable ({exc})"
        line = f"{label} {format_money(conv.rate, to_code)}"
        if conv.approximate:
            stamp = conv.cached_date or conv.rate_date
            line += f" (approximate{', ' + stamp if stamp else ''})"
        return line

    lines = ["📊 Trading desk — live board", "", "Crypto (USD)"]
    lines += [rate_line(coin, coin, "USD") for coin in DESK_CRYPTO]
    lines += ["", "Gold", rate_line("XAUUSD", "XAU", "USD")]
    lines += ["", "Naira FX"]
    for from_code, to_code in DESK_FX_PAIRS:
        try:
            conv = source.rate(from_code, to_code)
        except FxUnavailable as exc:
            lines.append(
                f"1 {from_code} → {to_code} — unavailable ({exc})")
            continue
        line = (f"1 {from_code} = "
                f"{format_money(conv.rate, to_code)}")
        if conv.approximate:
            stamp = conv.cached_date or conv.rate_date
            line += f" (approximate{', ' + stamp if stamp else ''})"
        lines.append(line)
    lines += ["", "Portfolio"]
    try:
        portfolio = (trade_fn or control_trade)("positions", context)
    except Exception as exc:  # noqa: BLE001 - board still answers
        portfolio = f"portfolio unreachable: {exc}"
    portfolio_lines = [ln for ln in str(portfolio).splitlines()
                       if ln.strip()]
    lines += portfolio_lines[:15] or ["(no portfolio state)"]
    if len(portfolio_lines) > 15:
        lines.append("… full state: /portfolio")
    lines += [
        "",
        "Rates via the /fx chain (ExchangeRate-API · fawazahmed0 "
        "crypto); stale cache is labelled approximate.",
        "• Refresh board: `/tradingdesk`",
        "• Bitcoin price: `/crypto BTC`",
        "• Gold price: `/goldprice`",
        "• Dollar to naira: `/forex`",
        "• My portfolio: `/portfolio`",
        "• Trade desk: `/trade`",
    ]
    return "\n".join(lines)


# ── /goal ───────────────────────────────────────────────────────────────

def control_goal(tail: str, context: Any) -> str:
    """/goal add <name> <amount> [deadline] [type] | /goal list
    /goal done <id> | /goal snooze <id> [days] | /goal remove <id>
    types: target (have ₦X) | monthly (save ₦X/mo) | by_date (₦X by deadline)"""
    from .goals import GoalStore, create_goal, render_goals

    settings = getattr(context, "settings", None)
    ledger_path, _ = finance_paths(settings)
    ledger = Ledger(ledger_path)
    store = GoalStore(finance_store_path(settings, "goals.json"))
    parts = (tail or "").split()
    if not parts or parts[0].lower() == "list":
        return render_goals(store.list(), ledger)
    verb = parts[0].lower()
    if verb == "add" and len(parts) >= 3:
        name = parts[1]
        kobo = parse_amount(parts[2])
        if kobo is None or kobo <= 0:
            return f"couldn't parse amount {parts[2]!r} — try /goal add name 500k"
        deadline = parts[3] if len(parts) >= 4 else ""
        goal_type = parts[4] if len(parts) >= 5 else "target"
        try:
            g = create_goal(name, kobo, deadline=deadline,
                            goal_type=goal_type, store=store)
        except ValueError as exc:
            return f"couldn't create goal: {exc}"
        return (f"goal set [{g.goal_type}]: {g.name} → "
                f"{format_naira(g.target_kobo)}"
                + (f" by {deadline}" if deadline else "")
                + "\nLog savings with /spend <amount> on savings <note>.")
    if verb == "done" and len(parts) >= 2:
        ok = store.mark_done(parts[1])
        return (f"goal {parts[1]} marked done. 🎉" if ok
                else f"no goal {parts[1]!r} found.")
    if verb == "snooze" and len(parts) >= 2:
        days = 30.0
        if len(parts) >= 3:
            try:
                days = float(parts[2])
            except ValueError:
                return f"couldn't parse days {parts[2]!r}"
        ok = store.snooze(parts[1], days=days)
        return (f"goal {parts[1]} snoozed for {days:g} day(s) — no pace "
                f"nagging till then." if ok
                else f"no goal {parts[1]!r} found.")
    if verb == "remove" and len(parts) >= 2:
        ok = store.remove(parts[1])
        return (f"goal {parts[1]} removed." if ok
                else f"no goal {parts[1]!r} found.")
    return ("usage:\n"
            "  /goal add <name> <amount> [deadline] [target|monthly|by_date]\n"
            "  /goal list\n"
            "  /goal done <id> | /goal snooze <id> [days] | /goal remove <id>\n"
            "e.g. /goal add emergency-fund 500k dec\n"
            "e.g. /goal add rent 120k 2026-12-31 by_date")


# ── /insights ────────────────────────────────────────────────────────────

def control_insights(tail: str, context: Any) -> str:
    """/insights [days] — native money analytics."""
    from .insights import compute_insights, render_insights

    settings = getattr(context, "settings", None)
    ledger_path, _ = finance_paths(settings)
    days = 30
    tail = (tail or "").strip()
    if tail:
        try:
            days = clamp_window(int(tail))
        except ValueError:
            return "usage: /insights [days]"
    return render_insights(compute_insights(Ledger(ledger_path),
                                            window_days=days))


# ── /recurring ───────────────────────────────────────────────────────────

def control_recurring(tail: str, context: Any) -> str:
    """/recurring [list|upcoming|sync] — subscription intelligence."""
    from .alerts import AlertStore, sync_bill_alerts
    from .insights import detect_recurring, render_recurring, upcoming_bills

    settings = getattr(context, "settings", None)
    ledger_path, _ = finance_paths(settings)
    ledger = Ledger(ledger_path)
    verb = (tail or "").strip().lower() or "list"
    if verb == "upcoming":
        return render_recurring(upcoming_bills(ledger, days=14))
    if verb in ("sync", "sync_alerts", "sync-bills"):
        result = sync_bill_alerts(AlertStore(finance_store_path(settings, "alerts.json")), ledger,
                                  settings=settings)
        return (f"watching {result['total']} recurring charge(s): "
                f"{result['created']} new bill alert(s), "
                f"{result['refreshed']} refreshed. I'll ping you before "
                f"each one lands.")
    if verb != "list":
        return "usage: /recurring [list|upcoming|sync]"
    window = env_window_days("NM_FINANCE_RECURRING_WINDOW_DAYS", 120)
    txns = ledger.transactions(
        since=time.time() - window * 86400 if window > 0 else None)
    return render_recurring(detect_recurring(txns))


# ── /subscriptions ───────────────────────────────────────────────────────

_SUBSCRIPTIONS_USAGE = ("usage: /subscriptions [list | upcoming [days] | "
                        "used <merchant> [YYYY-MM-DD] | cancel <merchant> | "
                        "channel <merchant> <google_play|app_store|website> "
                        "[url]]")

# Detection window: a quarterly subscription needs two charges in view.
# Legacy default; NM_FINANCE_SUBSCRIPTIONS_WINDOW_DAYS overrides
# (0 = all history).
_WINDOW_DAYS = 365


def _subscriptions_window_days() -> int:
    return env_window_days("NM_FINANCE_SUBSCRIPTIONS_WINDOW_DAYS",
                           _WINDOW_DAYS)


def _window_since(window_days: int) -> float | None:
    return (time.time() - window_days * 86400
            if window_days > 0 else None)


# ── /subscriptions cancel — real cancellation ───────────────────────────

class _TabDriver:
    """Adapter: a browser tab (rendered or plain) behind the cancel
    engine's duck-typed driver protocol (``navigate`` / ``click`` /
    ``page_text`` / ``close``). Tab methods return ``{"ok": ...}``
    dicts; a failed click/navigate raises, exactly like the fake
    driver the tests script."""

    def __init__(self, tab: Any) -> None:
        self._tab = tab

    def navigate(self, url: str) -> None:
        result = self._tab.navigate(url)
        if isinstance(result, dict) and result.get("ok") is False:
            raise RuntimeError(f"could not open {url}: {result}")

    def click(self, target: str) -> None:
        result = self._tab.click(target)
        if isinstance(result, dict) and result.get("ok") is False:
            raise LookupError(f"no {target!r} on the page: {result}")

    def page_text(self) -> str:
        text = self._tab.text()
        if isinstance(text, dict):
            return str(text.get("text") or "")
        return str(text)

    def close(self) -> None:
        self._tab.close()


def _real_cancel_driver(context: Any, route: Any) -> _TabDriver:
    """Build a signed-in tab driver for a cancel route.

    Sign-in runs through the saved login for the route's vault service
    (``nm account store-login`` is the handoff that stores one; no
    password is ever asked for in chat). When no login exists,
    ``ensure_login`` raises NotFound and the cancel fails honestly,
    naming the account. The cancel drive then runs in a fresh tab in
    the same browser session, so the sign-in cookies carry over.
    """
    from ..accounts.browser_login import LoginConfig, ensure_login
    from ..accounts.manager import AccountManager
    from ..accounts.sessions import SessionManager
    from ..accounts.vault import open_vault
    from ..browser.service import BrowserService

    settings = getattr(context, "settings", None)
    try:
        data_dir = settings.resolve("data/browser-service")
    except Exception:
        data_dir = None
    service = BrowserService(data_dir=data_dir)
    vault = open_vault(context.db, context=context,
                       actor="subscriptions-cancel")
    manager = AccountManager(vault)
    sessions = SessionManager(vault)

    def _open_tab() -> Any:
        try:
            return service.open_rendered_tab(route.session_name)
        except Exception:
            # Rendered tabs need Playwright+Chromium; fall back to the
            # plain-HTTP tab (works for simple login forms).
            handle = service.open_session(route.session_name)
            return handle.open_tab()

    ensure_login(manager, sessions, _open_tab, service=route.service,
                 config=LoginConfig(login_url=route.login_url,
                                    success_text=route.login_success_text))
    try:
        tab = service.open_rendered_tab(route.session_name, route.url)
    except Exception:
        handle = service.open_session(route.session_name)
        tab = handle.open_tab(route.url)
    return _TabDriver(tab)


def _login_failure(exc: Exception, route: Any) -> tuple[str, str]:
    """Classify a driver-construction failure into a cancel outcome."""
    from ..accounts.vault import VaultLockedError
    from ..core.errors import NotFound

    if isinstance(exc, NotFound):
        return ("login_missing",
                f"{exc} — store one with: nm account store-login "
                f"--service {route.service} --username <you>")
    if isinstance(exc, VaultLockedError):
        return ("failed",
                "the vault is locked — open it first, then ask me to "
                "cancel again")
    return ("failed", f"could not start the cancel drive: {exc}")


def perform_cancel(merchant: str, context: Any) -> str:
    """Cancel one subscription for real, or say honestly why it cannot.

    Detection runs on the real Ledger only. The channel resolves from
    the owner's stored record first, then the transaction descriptors.
    When a route exists, the cancel drives through Devon's web-driving
    seam (a rendered tab in the route's browser session, signed in
    through the saved login); the page state read back afterwards is
    the only arbiter of success. Every outcome is journaled, and every
    failure falls back to the draft cancel text, labelled as such.
    """
    from .subscriptions import (
        CancelJournal,
        CancelOutcome,
        ChannelStore,
        UsageStore,
        audit,
        draft_cancel_message,
        render_cancel_outcome,
        resolve_channel,
        route_for,
        run_cancel_flow,
    )

    settings = getattr(context, "settings", None)
    ledger_path, _ = finance_paths(settings)
    ledger = Ledger(ledger_path)
    store = UsageStore(ledger_path.parent / "subscription_usage.json")
    channels = ChannelStore(ledger_path.parent / "subscription_channels.json")
    journal = CancelJournal(ledger_path.parent / "subscription_cancels.json")
    txns = ledger.transactions(kind="spend",
                               since=_window_since(_subscriptions_window_days()))
    subs, _ = audit(txns, usage_records=store.all())
    match = next((s for s in subs if s.merchant.lower() == merchant.lower()),
                 None)
    if match is None:
        return (f"no subscription found for {merchant} — nothing to cancel. "
                "Run /subscriptions to see what is detected.")
    channel = resolve_channel(match.merchant, txns, channels)
    route = route_for(match, channel, channels)
    draft = draft_cancel_message(match)
    if route is None:
        outcome = CancelOutcome(
            merchant=match.merchant, channel=channel, status="no_route",
            route_url="",
            detail=("no cancel route for this billing channel — I don't "
                    "know where its cancel page is"),
            draft=draft)
        journal.record(outcome)
        return (
            f"couldn't cancel {match.merchant} for real: {outcome.detail}.\n"
            "You're still subscribed as far as I can tell.\n"
            "Tell me how it bills first:\n"
            f"  /subscriptions channel {match.merchant} website "
            "<cancel-page-url>\n"
            "or google_play / app_store if it bills through a store.\n"
            "\nDraft cancel text — the fallback, send it yourself:\n\n"
            f"{draft}")
    factory = getattr(context, "driver_factory", None)
    try:
        driver = (factory(route) if factory is not None
                  else _real_cancel_driver(context, route))
    except Exception as exc:
        status, detail = _login_failure(exc, route)
        outcome = CancelOutcome(
            merchant=match.merchant, channel=channel, status=status,
            route_url=route.url, detail=detail, draft=draft)
        journal.record(outcome)
        return render_cancel_outcome(outcome, match)
    outcome = run_cancel_flow(
        driver, match, route,
        settle_s=0.0 if factory is not None else 2.0)
    journal.record(outcome)
    return render_cancel_outcome(outcome, match)


def control_subscriptions(tail: str, context: Any) -> str:
    """ /subscriptions — the subscription auditor (MORE_TO_ADD gap 9).

    Detection runs on the real Ledger only — never invented. ``used``
    records a last-used date so the unused flag clears; ``cancel``
    really cancels (owner order 2026-11-15): it drives the billing
    page through the web-driving seam, verifies the page shows
    cancelled, and falls back to draft text only when a real cancel
    cannot run. ``channel`` records how a merchant bills.
    """
    from .subscriptions import (
        UsageStore,
        audit,
        render_audit,
        render_reminders,
    )

    settings = getattr(context, "settings", None)
    ledger_path, _ = finance_paths(settings)
    ledger = Ledger(ledger_path)
    store = UsageStore(ledger_path.parent / "subscription_usage.json")
    parts = (tail or "").strip().split()
    verb = parts[0].lower() if parts else "list"

    if verb == "used":
        rest = (tail or "").strip()[len(parts[0]):].strip()
        if not rest:
            return _SUBSCRIPTIONS_USAGE
        tokens = rest.split()
        when: date | None = None
        merchant = rest
        if len(tokens) >= 2 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", tokens[-1]):
            try:
                when = date.fromisoformat(tokens[-1])
            except ValueError:
                return _SUBSCRIPTIONS_USAGE
            merchant = " ".join(tokens[:-1]).strip()
        if not merchant:
            return _SUBSCRIPTIONS_USAGE
        recorded = store.record(merchant, when)
        subs, _ = audit(
            ledger.transactions(kind="spend",
                                since=_window_since(_subscriptions_window_days())),
            usage_records=store.all())
        matched = any(s.merchant.lower() == merchant.lower() for s in subs)
        note = ("It is a detected subscription — the unused flag clears."
                if matched else
                "No subscription detected for that name right now — the "
                "record stands for when its charges show up.")
        return f"recorded: {merchant} last used {recorded}. {note}"

    if verb == "cancel":
        merchant = (tail or "").strip()[len(parts[0]):].strip()
        if not merchant:
            return _SUBSCRIPTIONS_USAGE
        return perform_cancel(merchant, context)

    if verb == "channel":
        from .subscriptions import CHANNELS, ChannelStore

        channels = ChannelStore(
            ledger_path.parent / "subscription_channels.json")
        rest = (tail or "").strip()[len(parts[0]):].strip()
        if not rest:
            return _SUBSCRIPTIONS_USAGE
        tokens = rest.split()
        channel_idx = next(
            (i for i, token in enumerate(tokens)
             if token.lower() in CHANNELS), None)
        if channel_idx is None:
            if len(tokens) >= 2:
                # A trailing word that is not a channel is a mistyped
                # channel, not a merchant name — say so.
                return (_SUBSCRIPTIONS_USAGE + "\n"
                        f"{tokens[-1]!r} is not a billing channel "
                        "(google_play | app_store | website | unknown).")
            merchant = rest
            stored = channels.channel(merchant)
            if stored is None:
                return (f"no billing channel recorded for {merchant} — "
                        "set one with:\n"
                        f"  /subscriptions channel {merchant} "
                        "<google_play|app_store|website> [url]")
            url = channels.cancel_url(merchant)
            tail_text = f" (cancel page: {url})" if url else ""
            return f"{merchant} bills via {stored}.{tail_text}"
        merchant = " ".join(tokens[:channel_idx]).strip()
        channel = tokens[channel_idx].lower()
        url = (tokens[channel_idx + 1]
               if len(tokens) > channel_idx + 1 else None)
        if not merchant:
            return _SUBSCRIPTIONS_USAGE
        try:
            channels.set_channel(merchant, channel, url)
        except ValueError as exc:
            return str(exc) + "\n" + _SUBSCRIPTIONS_USAGE
        tail_text = f" (cancel page: {url})" if url else ""
        return f"recorded: {merchant} bills via {channel}.{tail_text}"

    if verb == "upcoming":
        days = 7
        if len(parts) > 1:
            try:
                days = clamp_window(int(parts[1]), minimum=0)
            except ValueError:
                return _SUBSCRIPTIONS_USAGE
        _, reminders = audit(
            ledger.transactions(kind="spend",
                                since=_window_since(_subscriptions_window_days())),
            usage_records=store.all(), days_ahead=days)
        return render_reminders(reminders, days_ahead=days)

    if verb != "list":
        return _SUBSCRIPTIONS_USAGE
    subs, _ = audit(
        ledger.transactions(kind="spend",
                            since=_window_since(_subscriptions_window_days())),
        usage_records=store.all())
    return render_audit(subs, window_days=_subscriptions_window_days())


# ── /trade ───────────────────────────────────────────────────────────────

_TRADE_USAGE = ("usage:\n"
                "  /trade mode                — show demo/live mode + gates\n"
                "  /trade mode demo           — switch to demo (paper sim, always safe)\n"
                "  /trade mode live \"I understand the risks\"  — switch to live\n"
                "  /trade live | /trade demo  — shorthand for the above\n"
                "  /trade size XAUUSD <entry> <stop> [risk%]  — position size\n"
                "  /trade open XAUUSD buy 0.5 --sl 2600 --tp 2700 [--confirm]\n"
                "  /trade close <position_id> [--confirm]\n"
                "  /trade positions\n"
                "  /trade stats   (win rate, profit factor, expectancy…)\n"
                "  /trade heat    (portfolio heat vs 6%)\n"
                "  /trade kelly   (Kelly sizing from your journal)\n"
                "  /trade policy  (desk risk policy — read-only)\n"
                "  /trade policy set <field> <value>  (change one policy field — persisted + journaled)\n"
                "  ── live gates (every live order needs ALL of them) ──\n"
                "  mode live + the unlock phrase + live enabled in config\n"
                "  (NM_TRADING_ALLOW_LIVE=1) + --confirm on the order.\n"
                "  Demo mode is paper simulation — no broker order is placed.\n"
                "  ── TA brain (paper/research, never executes) ──\n"
                "  /trade analyze BTC/USDT [1h]  — regime + committee brief\n"
                "  /trade backtest BTC/USDT [default]  — backtest + evidence\n"
                "  /trade signal BTC/USDT  — directional bias + invalidation\n"
                "  /trade indicators BTC/USDT [1h] [--meta]  — indicator read\n"
                "  /trade risk <equity> <entry> <atr> [profile]  — size+stops\n"
                "  /trade risk kelly <win_rate> <payoff>  — Kelly fraction\n"
                "  /trade lessons [SYMBOL] [timeframe]  — pre-trade lesson check\n"
                "  /trade lessons list  — every lesson, yours first\n"
                "  /trade meta [SYMBOL]  — meta-gate approval of the vote\n"
                "  /trade meta status  — gate training state\n"
                "  /trade evidence [setup]  — decay-weighted results\n"
                "  /trade evidence list|monitor  — records / stale setups\n"
                "  /trade status  — feeds, live gates, paper vs live\n"
                "  ── live (one state, both brokers) ──\n"
                "  live is ONE state: unlock once (phrase "
                "'I understand the risks') and it authorises the Exness "
                "desk AND the CCXT path — see `live_status`.\n"
                "  /trade live status  — live on? expiry, phrase, mode\n"
                "  /trade live unlock <phrase>  — grant the live unlock\n"
                "  live CCXT orders go through the desk's risk policy "
                "(HALT, loss streak, SL required, position count, "
                "daily/weekly loss kills); a stop-loss is required.\n"
                "  ── GoldenSwing supervision (external observed, never owned/killed) ──\n"
                "  /trade supervision  — mode, process, heartbeat, circuit, banners\n"
                "  /trade supervision start|stop|reset  — owner control")


def _mode_store(context: Any) -> Any:
    from .trading_mode import TradingModeStore
    return TradingModeStore(getattr(context, "settings", None))


def _account_line(desk: Any) -> str:
    """One-line mode + account identity for cards and confirmations.

    Best-effort, never raises: the account kind is ``unknown`` (not
    ``real``) when the details could not be read, and the mode is
    ``unknown`` when the desk does not carry one (test doubles)."""
    from .trading_mode import desk_mode_to_chat_mode
    mode = getattr(desk, "mode", None)
    chat = (desk_mode_to_chat_mode(mode) if isinstance(mode, str)
            else "unknown")
    try:
        info = desk.account_info()
    except Exception:  # noqa: BLE001 - display-only, fail to unknown
        return f"mode: {chat} · account: unknown"
    aid = (info or {}).get("account_id") or "?"
    kind = (info or {}).get("kind") or "unknown"
    mark = {"demo": "DEMO account",
            "real": "REAL account — real money",
            "unknown": "account kind unknown"}.get(kind, kind)
    return f"mode: {chat} · account {aid} · {mark}"


def _mode_card(context: Any) -> str:
    """`/trade mode` — current mode, source, account, and the gates."""
    from .trading_mode import LIVE_PHRASE
    store = _mode_store(context)
    desc = store.describe()
    lines = [
        f"trading mode: {desc['mode']} "
        f"(desk: {desc['desk_mode']}, source: {desc['source']})",
        f"live enabled in config: {desc['live_enabled']}",
    ]
    try:
        desk = _trade_desk(context)
        lines.append(_account_line(desk))
        lines.append(
            f"live unlocked on this desk: {desk.policy.live_unlocked}")
    except Exception as exc:  # noqa: BLE001 - card still answers
        lines.append(f"account: unreachable ({exc})")
    if desc["mode"] == "demo":
        lines.append("demo = paper simulation — no broker order is placed.")
        lines.append(
            f"to go live: /trade mode live \"{LIVE_PHRASE}\" "
            "(also needs NM_TRADING_ALLOW_LIVE=1 unless the account "
            "is a verified demo account)")
    else:
        lines.append(
            "LIVE — orders move real money; every order needs --confirm.")
        lines.append("to go back: /trade mode demo (no confirmation needed)")
    return "\n".join(lines)


def _journal_flip(context: Any, previous: str, mode: str) -> None:
    """Record a mode flip in the trading journal (best-effort)."""
    try:
        desk = _trade_desk(context)
        desk._journal("mode_flip", previous=previous, by="chat")
    except Exception:  # noqa: BLE001 - the flip itself already landed
        pass


def _flip_mode(context: Any, target: str, phrase: str) -> str:
    """Flip the persistent trading mode from chat.

    Demo always works, no confirmation needed. Live goes through the
    EXISTING explicit confirmation: the unlock phrase (validated by
    ``TradingDesk.unlock_live``) plus ``live_enabled`` in config for
    non-demo accounts — a flip without them is refused loudly, with
    the exact step still needed. Nothing here weakens any gate: the
    flip only changes which desk ``_trade_desk`` builds; every live
    order still needs its own --confirm."""
    from .trading_desk import DeskError
    from .trading_mode import LIVE_PHRASE
    settings = getattr(context, "settings", None)
    store = _mode_store(context)
    target = (target or "").strip().lower()
    if target not in ("demo", "live"):
        return "mode must be demo|live.\n" + _TRADE_USAGE
    if store.source == "config":
        return ("trading mode is config-managed "
                "(NM_TRADING_MODE_SOURCE=config) — chat cannot flip it. "
                "Change NM_TRADING_MODE=paper|live "
                "(settings.trading.mode) instead; live orders still need "
                "the unlock phrase + live_enabled + --confirm per order.")
    current = store.read()
    if target == current:
        return f"already in {target} mode.\n" + _mode_card(context)
    if target == "demo":
        store.write("demo", by="chat:/trade mode demo")
        _journal_flip(context, current, "demo")
        return ("mode is now demo — paper simulation, no broker order "
                "is placed.\n" + _mode_card(context))
    # target == "live": the existing explicit confirmation.
    phrase = (phrase or "").strip().strip("\"'")
    if not phrase:
        return ("LIVE IS NOT FLIPPED — the flip to live needs the explicit "
                "confirmation phrase. Run:\n"
                f"  /trade mode live \"{LIVE_PHRASE}\"\n"
                "Live also needs live enabled in config "
                "(NM_TRADING_ALLOW_LIVE=1, unless the account is a "
                "verified demo account); every live order then still "
                "needs --confirm.")
    try:
        desk = _trade_desk(context)
    except Exception as exc:
        return (f"couldn't reach the trading desk to verify the account: "
                f"{exc} — refusing the flip to live (fail closed).")
    live_enabled = bool(getattr(
        getattr(settings, "trading", None), "live_enabled", False))
    try:
        is_demo = desk._is_demo_account()
    except Exception:  # noqa: BLE001 - fail closed, not demo
        is_demo = False
    if not live_enabled and not is_demo:
        return ("LIVE IS NOT FLIPPED — live trading is disabled in config. "
                "Set NM_TRADING_ALLOW_LIVE=1 "
                "(settings.trading.live_enabled) first, then run:\n"
                f"  /trade mode live \"{LIVE_PHRASE}\"\n"
                "(Demo accounts are exempt from the config gate; this "
                "account is not a verified demo account.)")
    try:
        unlocked = desk.unlock_live(phrase)
    except DeskError as exc:
        return (f"LIVE IS NOT FLIPPED — {exc}\nRun:\n"
                f"  /trade mode live \"{LIVE_PHRASE}\"")
    store.write("live", by="chat:/trade mode live")
    _journal_flip(context, current, "live")
    note = str((unlocked or {}).get("note") or "")
    return ("mode is now LIVE — real orders through the desk. "
            f"{note}\n" + _mode_card(context))


def _trade_desk(context: Any) -> Any:
    from .trading_desk import TradingDesk
    from .trading_mode import TradingModeStore
    connector = getattr(context, "exness", None)
    if connector is None:
        from ..accounts.vault import VaultLockedError, open_vault
        from ..connectors.exness import ExnessConnector
        try:
            vault = open_vault(getattr(context, "db", None),
                               context=context, actor="finance")
        except VaultLockedError as exc:
            raise RuntimeError(str(exc)) from exc
        connector = ExnessConnector(vault=vault)
    settings = getattr(context, "settings", None)
    # The mode is the persistent chat-visible state (demo by default),
    # never a hardcoded "paper" — see nomorals/finance/trading_mode.py.
    mode = TradingModeStore(settings).desk_mode()
    return TradingDesk(connector, mode=mode,
                       settings=settings,
                       db=getattr(context, "db", None))


def _trade_ta(verb: str, args: list[str], context: Any) -> str:
    """TA brain verbs for /trade — thin delegation to nomorals.tools.ta
    (and FinancialExpert for analyze/signal, the same engine the
    `trading` brain tool uses). Every reply is paper/research; nothing
    here executes or touches live gates. Errors come back as plain
    text with the copyable command to retry, never a traceback."""
    from ..agents.financial_expert import FinancialExpert
    from ..tools import ta as ta_tools

    def _need(n: int, what: str) -> str | None:
        if len(args) < n:
            return f"{what}\n" + _TRADE_USAGE
        return None

    try:
        if verb == "analyze":
            if (err := _need(1, "analyze needs a symbol")) is not None:
                return err
            rep = FinancialExpert(context).analyze(
                args[0], market="crypto",
                timeframe=args[1] if len(args) > 1 else "1h")
            return rep.summary_text()
        if verb == "backtest":
            if (err := _need(1, "backtest needs a symbol")) is not None:
                return err
            out = ta_tools.ta_backtest(
                context, args[0],
                profile=args[1] if len(args) > 1 else "default")
            return out["rendered"]
        if verb == "signal":
            if (err := _need(1, "signal needs a symbol")) is not None:
                return err
            return FinancialExpert(context).signal(args[0]).summary_text()
        if verb == "indicators":
            if (err := _need(1, "indicators needs a symbol")) is not None:
                return err
            timeframe = "1h"
            meta_gate = False
            for a in args[1:]:
                if a == "--meta":
                    meta_gate = True
                elif not a.startswith("--"):
                    timeframe = a
            out = ta_tools.ta_indicators(
                context, args[0], timeframe=timeframe,
                meta_gate=meta_gate)
            return out["rendered"]
        if verb == "risk":
            if args and args[0].lower() == "kelly":
                if len(args) < 3:
                    return ("risk kelly needs win_rate and payoff — e.g. "
                            "`/trade risk kelly 0.55 1.8`")
                out = ta_tools.ta_risk(
                    context, "kelly", win_rate=float(args[1]),
                    payoff=float(args[2]))
                return out["rendered"]
            if len(args) < 3:
                return ("risk needs equity, entry and ATR — e.g. "
                        "`/trade risk 10000 2650 18`")
            out = ta_tools.ta_risk(
                context, "size", equity=float(args[0]),
                entry=float(args[1]), atr=float(args[2]),
                profile=args[3] if len(args) > 3 else "default")
            return out["rendered"]
        if verb == "lessons":
            if args and args[0].lower() == "list":
                return ta_tools.ta_lessons(
                    context, "list")["rendered"]
            if not args:
                return ("lessons needs a symbol — e.g. "
                        "`/trade lessons XAUUSD 1h`")
            out = ta_tools.ta_lessons(
                context, "check", symbol=args[0],
                timeframe=args[1] if len(args) > 1 else "")
            return out["rendered"]
        if verb == "meta":
            if args and args[0].lower() == "status":
                return ta_tools.ta_meta(context, "status")["rendered"]
            if not args:
                return ("meta needs a symbol — e.g. "
                        "`/trade meta BTC/USDT` "
                        "(or `/trade meta status`)")
            out = ta_tools.ta_meta(context, "approve", symbol=args[0])
            return out["rendered"]
        if verb == "evidence":
            if args and args[0].lower() == "list":
                return ta_tools.ta_evidence(context, "list")["rendered"]
            if args and args[0].lower() == "monitor":
                return ta_tools.ta_evidence(
                    context, "monitor")["rendered"]
            if not args:
                return ("evidence needs a setup — e.g. "
                        "`/trade evidence backtest:committee:default` "
                        "(or `/trade evidence list`)")
            out = ta_tools.ta_evidence(context, "weighted",
                                       setup=args[0])
            return out["rendered"]
        if verb == "status":
            return ta_tools.ta_status(context)["rendered"]
    except Exception as exc:  # noqa: BLE001 - chat surface never tracebacks
        return (f"/trade {verb} failed: {exc}\n"
                f"Try `/trade status` to check the feeds, or "
                f"`/trade {verb} --help` in the CLI: "
                f"`nm trade {verb} --help`")
    return _TRADE_USAGE


def _trade_supervisor(context: Any) -> Any:
    """The live GoldenSwing supervisor: the runtime's from
    ``context.extras``, else a fresh env-built one kept in extras
    for the next verb.  Reading status never starts anything; the
    ``start`` verb is the only one that launches."""
    from ..connectors.mt5_bridge import GoldenSwingConfig, GoldenSwingSupervisor

    extras = getattr(context, "extras", None)
    if isinstance(extras, dict):
        sup = extras.get("goldenswing_supervisor")
        if sup is not None:
            return sup
        sup = GoldenSwingSupervisor(GoldenSwingConfig.from_env())
        try:
            extras["goldenswing_supervisor"] = sup
        except Exception:  # noqa: BLE001 - extras may be read-only
            pass
        return sup
    return GoldenSwingSupervisor(GoldenSwingConfig.from_env())


def _trade_supervision(args: list[str], context: Any) -> str:
    """``/trade supervision [start|stop|reset]`` — the supervisor
    status surface.  Status is a read; start/stop/reset change
    state and ride the owner-only /trade dispatch, like every
    other /trade verb.  An external GoldenSwing is observed only:
    start observes it, stop touches nothing owned, reset clears
    the circuit of a supervised process (a no-op with nothing
    supervised)."""
    from ..connectors.mt5_bridge import render_supervisor_status

    sup = _trade_supervisor(context)
    sub = (args[0].lower() if args else "status")
    try:
        if sub == "status":
            return render_supervisor_status(sup.status())
        if sub == "start":
            force = len(args) > 1 and args[1].lower() == "force"
            out = sup.start(force=force, by="owner",
                            monitor_interval_s=2.0)
            text = render_supervisor_status(out)
            if not out.get("started"):
                text += f"\nnot started: {out.get('reason', '')}"
                if out.get("state") == "circuit_open" and not force:
                    text += ("\n(circuit is open — "
                             "`/trade supervision reset` or "
                             "`/trade supervision start force` reopens it)")
            return text
        if sub == "stop":
            out = sup.stop(by="owner")
            text = render_supervisor_status(out)
            if out.get("owned") is False:
                text += f"\n{out.get('reason', '')}"
            return text
        if sub == "reset":
            sup.reset_circuit(by="owner")
            return render_supervisor_status(sup.status())
        return ("supervision takes status | start | stop | reset — e.g. "
                "`/trade supervision`")
    except Exception as exc:  # noqa: BLE001 - chat surface never tracebacks
        return f"/trade supervision failed: {exc}"


def control_trade(tail: str, context: Any) -> str:
    """/trade … — the trading desk's chat surface.

    The mode comes from the persistent trading-mode state (demo by
    default, flipped with ``/trade mode live|demo``): demo runs the
    paper simulator, live runs the live-mode desk behind the existing
    gates (unlock phrase + live_enabled + --confirm per order)."""
    from .trading_desk import DeskError, size_position

    parts = (tail or "").split()
    if not parts:
        lines = [_TRADE_USAGE]
        try:
            desk = _trade_desk(context)
            lines.append(_account_line(desk))
        except Exception:  # noqa: BLE001 - usage still answers
            lines.append(f"mode: {_mode_store(context).read()} · "
                         "account: unreachable")
        return "\n".join(lines)
    verb = parts[0].lower()
    # ── TA brain verbs: delegate to nomorals.tools.ta (paper/research,
    # never executes). These run before the desk is built — they need no
    # Exness vault, only market data.
    if verb in ("analyze", "backtest", "signal", "indicators", "risk",
                "lessons", "meta", "evidence", "status"):
        return _trade_ta(verb, parts[1:], context)
    # ── GoldenSwing supervision: no vault, no desk — the supervisor
    # lives in context.extras (built at boot) or from env.
    if verb == "supervision":
        return _trade_supervision(parts[1:], context)
    # ── Mode verbs: show/flip the persistent trading mode. The flip
    # to live goes through the existing explicit confirmation
    # (unlock phrase + live_enabled); the flip to demo always works.
    # Both spellings are supported: `/trade mode live|demo` and the
    # `/trade live` / `/trade demo` shorthand.
    if verb == "mode":
        if len(parts) < 2:
            return _mode_card(context)
        return _flip_mode(context, parts[1], " ".join(parts[2:]))
    if verb in ("live", "demo") and not (
            verb == "live" and len(parts) >= 2
            and parts[1].lower() in ("status", "unlock")):
        # Bare `/trade live` / `/trade demo` (or with a phrase) flips the
        # mode. `/trade live status` / `/trade live unlock …` are the
        # Focus 2 live-state verbs and fall through to the desk handler
        # below — they must not be swallowed as a flip attempt.
        return _flip_mode(context, verb, " ".join(parts[1:]))
    try:
        desk = _trade_desk(context)
    except Exception as exc:
        return f"couldn't reach the trading desk: {exc}"
    try:
        if verb == "live":
            # One live state (Focus 2): status + unlock for the shared
            # store — a grant here authorises the CCXT path too.
            sub = parts[1].lower() if len(parts) >= 2 else "status"
            if sub == "status":
                st = desk.live_status()
                lines = ["live: " + ("ON" if st.get("live") else "OFF")]
                if st.get("live"):
                    lines.append(
                        f"  expires in {st.get('expires_in_hours')}h "
                        f"(store: {st.get('store')})")
                    if st.get("deprecated_phrase"):
                        lines.append(
                            "  granted with the legacy phrase — next "
                            "unlock use \"I understand the risks\"")
                lines.append(
                    f"  chat mode: {st.get('chat_mode')} · desk mode: "
                    f"{st.get('desk_mode')} · live_enabled: "
                    f"{st.get('live_enabled')} · account: "
                    f"{st.get('account_kind')}")
                if st.get("mode_note"):
                    lines.append(f"  {st['mode_note']}")
                return "\n".join(lines)
            if sub == "unlock":
                phrase = " ".join(parts[2:])
                out = desk.unlock_live(phrase)
                if out.get("mode") == "demo":
                    return ("demo account — no unlock needed "
                            "(confirmation gates still apply)")
                extra = ""
                if out.get("deprecated_phrase"):
                    extra = (" (legacy phrase — next time use "
                             "\"I understand the risks\")")
                return (f"live unlocked for {out.get('expires_in_hours')}h"
                        f"{extra} — every order still needs its own gates")
            return ("usage:\n"
                    "  /trade live status\n"
                    "  /trade live unlock I understand the risks")
        if verb == "stats":
            return desk.render_stats() + "\n" + _account_line(desk)
        if verb == "positions":
            if _mode_store(context).read() == "live":
                snap = desk.account()
                poss = snap.get("positions") or []
                if not poss:
                    return ("no open live positions.\n"
                            + _account_line(desk))
                lines = ["live positions (REAL money):"]
                for p in poss:
                    lines.append(
                        f"  • {p.get('id')} {p.get('side')} "
                        f"{p.get('volume')} {p.get('instrument')} @ "
                        f"{p.get('entry')}")
                lines.append(_account_line(desk))
                return "\n".join(lines)
            poss = desk.paper_positions()
            if not poss:
                return "no open paper positions.\n" + _account_line(desk)
            lines = ["paper positions:"]
            for p in poss:
                lines.append(
                    f"  • {p.id} {p.side} {p.volume} {p.instrument} @ "
                    f"{p.entry} (SL {p.stop_loss or '—'}, "
                    f"TP {p.take_profit or '—'}, "
                    f"risk {p.risk_amount:.2f})")
            lines.append(_account_line(desk))
            return "\n".join(lines)
        if verb == "heat":
            h = desk.portfolio_heat()
            flag = ("✅ within the 6% rule" if h["within_limits"]
                    else "🚨 OVER 6% — reduce risk")
            return (f"portfolio heat: {h['heat_pct']:.1f}% "
                    f"({h['heat_amount']:.2f} risked on "
                    f"{h['equity']:.2f} equity, "
                    f"{h['open_positions']} open) — {flag}")
        if verb == "kelly":
            k = desk.kelly_fraction()
            if not k.get("ok"):
                return k["reason"]
            return (f"Kelly: {k['kelly_pct']:.1f}% full / "
                    f"{k['quarter_kelly_pct']:.1f}% quarter-Kelly. "
                    f"{k['note']}")
        if verb == "policy":
            # Read-only show, or `policy set <field> <value>` to
            # change one field (owner-only dispatch; persisted to
            # the desk state file and journaled by the desk;
            # live_unlocked is refused there — use the unlock).
            if len(parts) >= 4 and parts[1].lower() == "set":
                changed = desk.set_policy_field(
                    parts[2], parts[3], actor="chat")
                return (f"risk policy updated: {changed['field']} "
                        f"{changed['old']} → {changed['new']} "
                        f"(persisted to desk state, journaled)")
            if len(parts) >= 2:
                return ("usage: /trade policy  — or  "
                        "/trade policy set <field> <value>\n"
                        + desk.render_policy())
            return desk.render_policy()
        if verb == "size" and len(parts) >= 4:
            instrument = parts[1].upper()
            entry, stop = float(parts[2]), float(parts[3])
            risk_pct = float(parts[4]) if len(parts) >= 5 else \
                desk.policy.max_risk_pct_per_trade
            spec = desk.contract_specs(instrument)
            cv = desk._contract_value(instrument)
            sized = size_position(
                equity=desk.equity(), entry=entry, stop_loss=stop,
                risk_pct=risk_pct, contract_value=cv,
                volume_min=float(spec.get("volume_min", 0.01)),
                volume_max=float(spec.get("volume_max", 100.0)),
                volume_step=float(spec.get("volume_step", 0.01)))
            return (f"size for {instrument}: {sized['volume']} lots — "
                    f"risking {sized['actual_risk']:.2f} "
                    f"({sized['actual_risk_pct']:.2f}%) on a "
                    f"{sized['stop_distance']} stop")
        if verb == "open" and len(parts) >= 4:
            instrument, side, volume = parts[1].upper(), parts[2].lower(), \
                float(parts[3])
            sl = tp = None
            confirm = False
            for i, p in enumerate(parts):
                if p == "--sl" and i + 1 < len(parts):
                    sl = float(parts[i + 1])
                if p == "--tp" and i + 1 < len(parts):
                    tp = float(parts[i + 1])
                if p == "--confirm":
                    confirm = True
            if _mode_store(context).read() == "live":
                if not confirm:
                    retry = (f"/trade open {instrument} {side} {volume}"
                             + (f" --sl {sl}" if sl is not None else "")
                             + (f" --tp {tp}" if tp is not None else "")
                             + " --confirm")
                    return ("LIVE ORDER NOT PLACED — a live order needs "
                            "--confirm. Check the instrument, side, volume, "
                            "SL and TP, then run:\n  " + retry)
                result = desk.live_open(
                    instrument, side, volume, stop_loss=sl, take_profit=tp,
                    confirmed=True, db=getattr(context, "db", None),
                    context=context)
                resp = result.get("response") or {}
                pid = (resp.get("position_id")
                       or resp.get("operation_id") or "?")
                entry = resp.get("price") or resp.get("entry") or "?"
                return (f"LIVE opened: {pid} {side} {volume} "
                        f"{instrument} @ {entry} "
                        f"(SL {sl or '—'}, TP {tp or '—'})\n"
                        + _account_line(desk))
            pos = desk.paper_open(instrument, side, volume,
                                  stop_loss=sl, take_profit=tp)
            return (f"paper opened: {pos.id} {side} {volume} "
                    f"{instrument} @ {pos.entry} "
                    f"(SL {sl or '—'}, TP {tp or '—'})\n"
                    + _account_line(desk))
        if verb == "close" and len(parts) >= 2:
            if _mode_store(context).read() == "live":
                if "--confirm" not in parts:
                    return ("LIVE CLOSE NOT PLACED — a live close needs "
                            "--confirm. Run:\n"
                            f"  /trade close {parts[1]} --confirm")
                desk.live_close(parts[1], confirmed=True,
                                db=getattr(context, "db", None),
                                context=context)
                return (f"live closed {parts[1]}\n"
                        + _account_line(desk))
            closed = desk.paper_close(parts[1])
            r = (f" ({closed['r_multiple']:+.2f}R)"
                 if closed.get("r_multiple") is not None else "")
            return (f"closed {closed['position_id']}: "
                    f"{closed['pnl']:+.2f}{r} — {closed['reason']}\n"
                    + _account_line(desk))
    except DeskError as exc:
        return f"desk refused: {exc}"
    except (ValueError, IndexError):
        return "couldn't parse that.\n" + _TRADE_USAGE
    return _TRADE_USAGE


# ── /import ──────────────────────────────────────────────────────────────

def control_import(tail: str, context: Any) -> str:
    """/import <csv path> — import a bank statement into the ledger."""
    settings = getattr(context, "settings", None)
    ledger_path, _ = finance_paths(settings)
    path = (tail or "").strip().strip("'\"")
    if not path:
        return ("usage: /import <csv path>\n"
                "imports a bank-statement CSV (columns auto-sniffed), "
                "skipping duplicates.")
    ledger = Ledger(ledger_path)
    try:
        report = ledger.import_csv(path)
    except Exception as exc:
        return f"import failed: {exc}"
    lines = [f"imported {report['imported']} transaction(s)"]
    if report["skipped_duplicates"]:
        lines.append(f"skipped {report['skipped_duplicates']} duplicate(s)")
    shown = apply_max(list(report["errors"]),
                      "NM_FINANCE_ERRORS_SHOWN")
    for err in shown:
        lines.append(f"  ! {err}")
    if len(shown) < len(report["errors"]):
        lines.append(f"  …and {len(report['errors']) - len(shown)} "
                     "more errors")
    return "\n".join(lines)


__all__ = [
    'parse_spend_tail',
    'control_spend',
    'control_budget',
    'control_spending',
    'control_mandate',
    'control_balances',
    'control_alert',
    'control_fx',
    'control_goal',
    'control_insights',
    'control_recurring',
    'perform_cancel',
    'control_subscriptions',
    'control_trade',
    'control_import',
]
