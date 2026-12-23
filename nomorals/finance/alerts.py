"""Native price/money alert engine — Devon's own watchtower.

Kinds of alerts:
  price_above / price_below  — an instrument crosses a price
                              (target = "BTC" / "BTC/USDT" etc.)
  pct_change                — 24h move magnitude exceeds a % (target = symbol)
  budget_pct                — a category's budget usage crosses a %
                              (target = category name, threshold = 0.8)
  fx_rate                   — USD→NGN (or EUR/GBP→NGN) crosses a rate

Alerts are evaluated by ``evaluate_alerts`` (pure-ish: takes price and
notifier callables so tests run offline) and by the scheduler hook
``ensure_alerts_job`` which runs every 15 minutes and delivers through
the Notifier. One-shot alerts auto-disable after firing; repeating
alerts re-arm only after the condition clears (no spam while the price
sits above the line).

Prices come from ``nomorals.integrations.market_data.quote`` (keyless:
Binance/CoinGecko) — external APIs are the fallback data source, never
the product: the alert state, dedup, and delivery are Devon's own.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from typing import Any

from ..core.logging_setup import get_logger
from .budgets import (BudgetStore, budget_status, finance_paths,
                      finance_store_path, month_key)
from .limits import env_cap_or_default, env_window_days
from .ledger import Ledger
# The durable alert registry lives in .alert_store (L4, beside the
# sibling stores); this module re-exports it so every existing
# `from .alerts import AlertStore` keeps working (slice 117).
from .alert_store import (Alert, AlertStore, KIND_BILL_DUE,
                          KIND_BUDGET_PCT, KIND_FX_RATE, KIND_PCT_CHANGE,
                          KIND_PRICE_ABOVE, KIND_PRICE_BELOW, KINDS)

_log = get_logger("nomorals.finance")

__all__ = [
    "Alert",
    "AlertStore",
    "add_alert",
    "evaluate_alerts",
    "ensure_alerts_job",
    "sync_bill_alerts",
    "render_alerts",
    "ALERTS_CRON",
    "KIND_PRICE_ABOVE",
    "KIND_PRICE_BELOW",
    "KIND_PCT_CHANGE",
    "KIND_BUDGET_PCT",
    "KIND_FX_RATE",
    "KIND_BILL_DUE",
]


#: How often the scheduler evaluates alerts.
ALERTS_CRON = "*/15 * * * *"
ALERTS_TASK_ID = "finance.alerts_evaluate"
ALERTS_ACTION = "finance.alerts_evaluate"


def add_alert(
    kind: str,
    target: str,
    threshold: float,
    *,
    market: str = "crypto",
    note: str = "",
    one_shot: bool = True,
    store: AlertStore | None = None,
) -> Alert:
    """Validate and persist a new alert. Raises ValueError on bad input."""
    kind = (kind or "").strip().lower().replace("-", "_")
    if kind not in KINDS:
        raise ValueError(
            f"unknown alert kind {kind!r} — pick from: {', '.join(KINDS)}")
    target = (target or "").strip()
    if not target:
        raise ValueError("alert target is required")
    try:
        threshold = float(threshold)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"threshold must be a number: {exc}") from exc
    if threshold <= 0:
        raise ValueError("threshold must be positive")
    pct_max = env_cap_or_default("NM_FINANCE_ALERT_BUDGET_PCT_MAX", 5.0)
    if kind == KIND_BUDGET_PCT and pct_max is not None \
            and not 0 < threshold <= pct_max:
        raise ValueError("budget_pct threshold is a fraction (e.g. 0.8 = 80%)")
    bill_max = env_cap_or_default(
        "NM_FINANCE_ALERT_BILL_DUE_MAX_DAYS", 90.0)
    if kind == KIND_BILL_DUE and bill_max is not None \
            and not 0 < threshold <= bill_max:
        raise ValueError("bill_due threshold is days ahead (e.g. 3 = 3 days)")
    if kind == KIND_BILL_DUE:
        # Bills recur — a one-shot bill alert would die after the first
        # cycle; default to repeating.
        one_shot = False
    alert = Alert(
        id="alr_" + uuid.uuid4().hex[:10],
        kind=kind, target=target, threshold=threshold,
        market=(market or "crypto").strip().lower() or "crypto",
        note=note.strip(), one_shot=bool(one_shot),
        created_at=time.time(),
    )
    return (store or AlertStore()).add(alert)


# ── evaluation ─────────────────────────────────────────────────────────

def _default_price_fn(symbol: str, market: str) -> dict[str, Any] | None:
    from ..integrations.market_data import quote
    try:
        return quote(symbol, market=market)
    except Exception:  # noqa: BLE001 - a dead source is "no data", not a crash
        _log.debug("quote failed for %s", symbol, exc_info=True)
        return None


def _default_fx_fn(base: str) -> float | None:
    from ..integrations.naija_shopping import get_fx_rate
    try:
        return get_fx_rate(base.upper(), "NGN")
    except Exception:  # noqa: BLE001
        return None


def evaluate_alerts(
    *,
    store: AlertStore | None = None,
    ledger: Ledger | None = None,
    budgets: BudgetStore | None = None,
    price_fn: Callable[[str, str], dict[str, Any] | None] | None = None,
    fx_fn: Callable[[str], float | None] | None = None,
    notify: Callable[[str, str], None] | None = None,
    now: float | None = None,
    settings: Any = None,
    workers: int | None = None,
) -> dict[str, Any]:
    """Check every enabled alert once. Returns {"checked", "fired", "details"}.

    ``price_fn(symbol, market)`` → quote dict with "price" and
    "change_pct_24h" (or None). ``fx_fn(base)`` → NGN rate (or None).
    ``notify(title, body)`` delivers. All three are injectable so tests
    run offline; defaults hit the real (keyless) sources.
    Never raises — a broken source marks the alert unchecked, not dead.

    Wave 11B: price/FX fetching (the I/O bottleneck) is prefetched
    in parallel lanes, deduplicated per symbol/base — ten BTC
    alerts fetch BTC once, concurrently with every other symbol,
    instead of queueing serially behind the slowest quote.  State
    transitions (fire/re-arm/one-shot/notify) still apply in alert
    order, so firing semantics are exactly the serial ones.
    ``workers`` / ``NM_FINANCE_WORKERS`` size the lanes (``0`` =
    unlimited, a lane per fetch; ``1`` = the old serial path).
    """
    now = time.time() if now is None else now
    store = store or AlertStore(finance_store_path(settings, "alerts.json"))
    price_fn = price_fn or _default_price_fn
    fx_fn = fx_fn or _default_fx_fn
    fired: list[dict[str, Any]] = []
    checked = 0
    skipped_snoozed = 0

    enabled = store.list(enabled_only=True)
    # Budget usage snapshot, computed once for all budget alerts.
    budget_usage: dict[str, float] = {}
    need_budgets = any(a.kind == KIND_BUDGET_PCT for a in enabled)
    if need_budgets:
        try:
            ledger_path, budgets_path = finance_paths(settings)
            ledger = ledger or Ledger(ledger_path)
            budgets = budgets or BudgetStore(budgets_path)
            for s in budget_status(ledger, budgets, month_key(now)):
                budget_usage[s.category] = s.pct_used
        except Exception:  # noqa: BLE001
            _log.debug("budget snapshot failed", exc_info=True)

    # Recurring-charge snapshot for bill_due alerts.
    recurring: list[Any] = []
    need_bills = any(a.kind == KIND_BILL_DUE for a in enabled)
    if need_bills:
        try:
            from .insights import _window, detect_recurring
            ledger_path, _ = finance_paths(settings)
            ledger = ledger or Ledger(ledger_path)
            recurring = detect_recurring(_window(
                ledger, env_window_days(
                    "NM_FINANCE_RECURRING_WINDOW_DAYS", 120), now), now=now)
        except Exception:  # noqa: BLE001
            _log.debug("recurring snapshot failed", exc_info=True)

    price_fn, fx_fn = _prefetch_quotes(
        enabled, price_fn, fx_fn, workers=workers)
    for alert in enabled:
        if alert.snoozed:
            skipped_snoozed += 1
            continue
        checked += 1
        try:
            current, message = _check_one(
                alert, budget_usage, recurring, price_fn, fx_fn, now)
        except Exception:  # noqa: BLE001
            _log.debug("alert %s check failed", alert.id, exc_info=True)
            continue
        if current is None:
            # No data — leave state untouched, try again next round.
            continue
        triggered, clear = current
        if triggered and alert.was_clear:
            alert.fire_count += 1
            alert.last_fired_at = now
            alert.was_clear = False
            if alert.kind == KIND_BILL_DUE:
                # Remember which billing cycle fired — one ping per cycle.
                for r in recurring:
                    if r.note_pattern.lower() == alert.target.lower():
                        alert.last_due_ts = r.next_due_ts
                        break
            if alert.one_shot:
                alert.enabled = False
            store.update(alert)
            fired.append({"id": alert.id, "kind": alert.kind,
                          "target": alert.target, "message": message})
            if notify is not None:
                try:
                    notify(f"🔔 {alert.describe()}", message)
                except Exception:  # noqa: BLE001
                    _log.debug("alert notify failed", exc_info=True)
        elif clear and not alert.was_clear:
            alert.was_clear = True
            store.update(alert)

    return {"checked": checked, "fired": len(fired), "details": fired,
            "skipped_snoozed": skipped_snoozed}


def _prefetch_quotes(enabled, price_fn, fx_fn, *, workers=None):
    """Parallel, deduplicated price/FX prefetch for one alert pass.

    Returns (price_fn, fx_fn) wrappers serving the prefetched
    truth (re-raising a fetch's own error in the alert's slot, so
    a broken source still marks only its alerts unchecked).
    Snoozed alerts fetch nothing.  Falls back to the live callables
    when there is at most one distinct fetch or lanes are refused.
    """
    price_keys = list(dict.fromkeys(
        (a.target, a.market) for a in enabled
        if not a.snoozed and a.kind in (
            KIND_PRICE_ABOVE, KIND_PRICE_BELOW, KIND_PCT_CHANGE)))
    fx_keys = list(dict.fromkeys(
        a.target for a in enabled
        if not a.snoozed and a.kind == KIND_FX_RATE))
    jobs = ([("price", k) for k in price_keys]
            + [("fx", k) for k in fx_keys])
    if len(jobs) <= 1:
        return price_fn, fx_fn

    def fetch(job):
        kind, key = job
        if kind == "price":
            return price_fn(key[0], key[1])
        return fx_fn(key)

    try:
        from .department import parallel_map

        results = parallel_map(fetch, jobs, workers=workers,
                               background=True, capture_errors=True,
                               key=lambda j: f"{j[0]}:{j[1]}")
    except Exception:  # noqa: BLE001 - lanes refused: serial truth
        _log.debug("alert prefetch lanes unavailable", exc_info=True)
        return price_fn, fx_fn
    cache = {job: result for job, result in zip(jobs, results)}

    def cached_price(symbol, market):
        result = cache.get(("price", (symbol, market)))
        if isinstance(result, dict) and result.get("ok") is False \
                and "error" in result and len(result) == 2:
            raise RuntimeError(result["error"])
        if ("price", (symbol, market)) in cache:
            return result
        return price_fn(symbol, market)

    def cached_fx(base):
        result = cache.get(("fx", base))
        if isinstance(result, dict) and result.get("ok") is False \
                and "error" in result and len(result) == 2:
            raise RuntimeError(result["error"])
        if ("fx", base) in cache:
            return result
        return fx_fn(base)

    return cached_price, cached_fx


def _check_one(
    alert: Alert,
    budget_usage: dict[str, float],
    recurring: list[Any],
    price_fn: Callable[[str, str], dict[str, Any] | None],
    fx_fn: Callable[[str], float | None],
    now: float,
) -> tuple[tuple[bool, bool] | None, str]:
    """(triggered, clear) + message, or (None, msg) when no data."""
    from .ledger import format_naira
    k = alert.kind
    if k in (KIND_PRICE_ABOVE, KIND_PRICE_BELOW):
        q = price_fn(alert.target, alert.market)
        if not q or q.get("price") is None:
            return None, "no price data"
        price = float(q["price"])
        if k == KIND_PRICE_ABOVE:
            hit, clear = price >= alert.threshold, price < alert.threshold
        else:
            hit, clear = price <= alert.threshold, price > alert.threshold
        return (hit, clear), (
            f"{alert.target} is now {price:,.2f} "
            f"({'≥' if k == KIND_PRICE_ABOVE else '≤'} "
            f"{alert.threshold:,.2f} — alert: {alert.describe()})")
    if k == KIND_PCT_CHANGE:
        q = price_fn(alert.target, alert.market)
        if not q or q.get("change_pct_24h") is None:
            return None, "no change data"
        move = abs(float(q["change_pct_24h"]))
        hit = move >= alert.threshold
        return (hit, not hit), (
            f"{alert.target} moved {float(q['change_pct_24h']):+.1f}% in 24h "
            f"(threshold ±{alert.threshold:.1f}%)")
    if k == KIND_BUDGET_PCT:
        usage = budget_usage.get(alert.target.strip().lower())
        if usage is None:
            return None, f"no budget set for '{alert.target}'"
        hit = usage >= alert.threshold
        return (hit, not hit), (
            f"{alert.target} budget at {usage:.0%} "
            f"(threshold {alert.threshold:.0%})")
    if k == KIND_FX_RATE:
        rate = fx_fn(alert.target)
        if rate is None:
            return None, "no FX data"
        hit = rate >= alert.threshold
        return (hit, not hit), (
            f"{alert.target}/NGN is now {rate:,.0f} "
            f"(threshold {alert.threshold:,.0f})")
    if k == KIND_BILL_DUE:
        charge = next(
            (r for r in recurring
             if r.note_pattern.lower() == alert.target.strip().lower()
             or alert.target.strip().lower() in r.note_pattern.lower()),
            None)
        if charge is None or not charge.next_due_ts:
            return None, f"no recurring charge matching '{alert.target}'"
        days_left = (charge.next_due_ts - now) / 86400
        hit = 0 < days_left <= alert.threshold
        # Clear once the due date passes (bill presumably paid) or a new
        # cycle's due date appears — re-arms for the next cycle.
        clear = days_left <= 0 or (
            alert.last_due_ts is not None
            and charge.next_due_ts != alert.last_due_ts)
        return (hit, clear), (
            f"🧾 {charge.note_pattern} — "
            f"{format_naira(charge.amount_kobo)} due in "
            f"{max(0, days_left):.0f} day(s)")
    return None, f"unknown kind {k}"


def sync_bill_alerts(store: AlertStore | None = None,
                     ledger: Ledger | None = None,
                     *, days_ahead: float = 7.0,
                     now: float | None = None,
                     settings: Any = None) -> dict[str, int]:
    """Auto-watch detected recurring bills (Rocket Money's core loop).

    Creates/refreshes a repeating ``bill_due`` alert for every recurring
    charge whose next due date falls within ``days_ahead``. Idempotent:
    an alert for the same charge is reused, never duplicated. Returns
    {"created", "refreshed", "total"}.
    """
    from .insights import _window, detect_recurring
    now = time.time() if now is None else now
    store = store or AlertStore(finance_store_path(settings, "alerts.json"))
    ledger_path, _ = finance_paths(settings)
    ledger = ledger or Ledger(ledger_path)
    recurring = detect_recurring(_window(
                ledger, env_window_days(
                    "NM_FINANCE_RECURRING_WINDOW_DAYS", 120), now), now=now)
    existing = {a.target.strip().lower(): a
                for a in store.list()
                if a.kind == KIND_BILL_DUE}
    created = refreshed = 0
    for r in recurring:
        if not (0 < (r.next_due_ts - now) / 86400 <= days_ahead):
            continue
        key = r.note_pattern.strip().lower()
        if key in existing:
            a = existing[key]
            if a.threshold != days_ahead:
                a.threshold = days_ahead
                store.update(a)
                refreshed += 1
        else:
            add_alert(KIND_BILL_DUE, r.note_pattern, days_ahead,
                      note=f"auto: {r.note_pattern} "
                           f"{r.amount_kobo // 100:,}/cycle",
                      one_shot=False, store=store)
            created += 1
    return {"created": created, "refreshed": refreshed,
            "total": len(recurring)}


def render_alerts(alerts: list[Alert],
                  theme: str | None = None) -> str:
    """One readable view of the whole watchtower."""
    from .style import current_theme
    th = current_theme(theme)
    if not alerts:
        return "no alerts set — /alert add price_above BTC 90000"
    lines = [th.paint(f"{th.alert} alerts — {len(alerts)} watching",
                      th.bold)]
    for a in alerts:
        state = ("💤 snoozed" if a.snoozed else
                 "on" if a.enabled else "off")
        extra = f" · fired {a.fire_count}×" if a.fire_count else ""
        lines.append(f"  {th.bullet} {a.id} [{state}] "
                     f"{a.describe()}{extra}")
    return "\n".join(lines)


# ── scheduler hook (follows the digest.py pattern) ─────────────────────

async def ensure_alerts_job(scheduler: Any, context: Any) -> bool:
    """Register the 15-minute alert evaluation job. Idempotent.

    One live scheduling path at boot: given the canonical agent
    scheduler this delegates to
    :func:`nomorals.finance.jobs.ensure_finance_jobs` (``ensure_job``
    upsert), which already registers the ``"finance alerts"`` job
    (every 15m, tool ``finance_alert`` action ``check`` with
    delivery) — the same :func:`evaluate_alerts` this module's own
    run would call — and reports whether that job is (now)
    scheduled.  Given an async cron scheduler it registers the
    async action below instead (same evaluation, same Notifier
    delivery) as a compatibility twin.

    Do NOT register the job on both schedulers in one process: the
    two firings would each evaluate and each notify, double-delivering
    every repeating alert.  In the partner runtime the canonical
    path (``ensure_finance_jobs``, called at boot) is the one that
    runs; this registrar is not boot-called.
    """
    from ..scheduler.ensure import is_canonical_scheduler

    if is_canonical_scheduler(scheduler):
        from .jobs import FINANCE_ALERTS_JOB, ensure_finance_jobs

        try:
            results = ensure_finance_jobs(scheduler)
        except Exception as exc:  # noqa: BLE001
            _log.warning("alerts: delegation failed: %s", exc)
            return False
        for result in results:
            if result.get("name") == FINANCE_ALERTS_JOB and (
                    result.get("scheduled")
                    or result.get("already_scheduled")):
                return True
        return False
    try:
        existing = await scheduler.list_cron_jobs()
    except Exception as exc:  # noqa: BLE001
        _log.warning("alerts: could not list cron jobs: %s", exc)
        return False
    if any(getattr(j, "task_id", "") == ALERTS_TASK_ID for j in existing):
        return True

    async def _run(**params: Any) -> None:
        try:
            def _notify(title: str, body: str) -> None:
                try:
                    from ..agents.notifier import Notifier
                    Notifier(context).publish("price_alert", title, body)
                except Exception as exc:  # noqa: BLE001
                    _log.debug("alert notify failed: %s", exc)

            result = evaluate_alerts(notify=_notify)
            if result["fired"]:
                _log.info("alerts fired: %d", result["fired"])
        except Exception as exc:  # noqa: BLE001
            _log.warning("alert evaluation failed: %s", exc)

    scheduler.register_action(ALERTS_ACTION, _run)
    await scheduler.schedule_cron(ALERTS_TASK_ID, ALERTS_CRON, ALERTS_ACTION,
                                  parameters={})
    _log.info("alert evaluation scheduled (%s)", ALERTS_CRON)
    return True
