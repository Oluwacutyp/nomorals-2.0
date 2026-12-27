"""Finance tools: log spends, summaries, budgets."""

from __future__ import annotations

from typing import Any

from ..core.logging_setup import get_logger
from .budgets import (
    BudgetStore,
    budget_status,
    finance_paths,
    finance_store_path,
    month_key,
    weekly_digest,
)
from .ledger import Ledger, format_naira, parse_amount
from .limits import clamp_window, env_window_days

_log = get_logger(__name__)


def _ledger_budgets(context: Any = None) -> tuple[Ledger, BudgetStore]:
    settings = getattr(context, "settings", None)
    ledger_path, budgets_path = finance_paths(settings)
    return Ledger(ledger_path), BudgetStore(budgets_path)


# --- input-laundering guards (6b D4) ---------------------------------
# Brain-tool arguments arrive from an LLM: bool is an int subclass
# (amount=True logged ₦1), "false" is truthy (confirmed="false"
# could arm a live order), garbage actions fell through to a
# default verb, and falsy zeros widened windows. Every tool below
# validates before touching a store and refuses by name.

def _bad(field: str, value: Any) -> dict[str, Any]:
    return {"ok": False, "error": "bad_input",
            "detail": f"{field} must be a valid value, got {value!r}"}


def _amount_kobo(amount: Any) -> int | None:
    """Kobo for a str|int|float amount, else None. Bool refused;
    float must land on a whole kobo (no silent sub-kobo rounding)."""
    if isinstance(amount, bool):
        return None
    if isinstance(amount, int):
        return amount * 100
    if isinstance(amount, float):
        from decimal import Decimal
        if amount != amount or amount in (float("inf"), float("-inf")):
            return None
        kobo = Decimal(str(amount)) * 100
        return int(kobo) if kobo == int(kobo) else None
    if isinstance(amount, str):
        return parse_amount(amount)
    return None


def _int_arg(value: Any, *, minimum: int = 0) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= minimum else None
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        parsed = int(value.strip())
        return parsed if parsed >= minimum else None
    return None


def _num_arg(value: Any, *, minimum: float | None = None,
             exclusive_minimum: bool = False) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        parsed = float(value.strip()) if isinstance(value, str) else float(value)
    except ValueError:
        return None
    if parsed != parsed or parsed in (float("inf"), float("-inf")):
        return None
    if minimum is not None and (parsed <= minimum if exclusive_minimum
                                else parsed < minimum):
        return None
    return parsed


def _str_arg(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _action_arg(value: Any, allowed: tuple[str, ...],
                default: str) -> str | None:
    if not isinstance(value, str):
        return None
    verb = value.strip().lower() or default
    return verb if verb in allowed else None


def _kind_arg(value: Any) -> str | None:
    return _action_arg(value, ("spend", "income"), "spend")


def register(registry: Any) -> None:
    def _resolve_context(context: Any = None) -> Any:
        # Tools read the per-call context from the registry (the
        # ``context=`` call kwarg is the override seam, never a tool
        # parameter — declaring it required made every registry
        # dispatch fail with a missing positional argument). A
        # direct caller may still pass a context explicitly.
        return context if context is not None else registry.context

    @registry.register(
        "finance_log",
        description=(
            "Log a spend or income. Args: amount (e.g. '5k', 2000, '₦1,500' — "
            "Nigerian shorthand ok), category (optional, auto-detected from "
            "note), note (optional text), kind (spend|income, default spend)."
        ),
        capability="finance",
        parameters={
            "amount": "str|int — amount, e.g. '5k' or 2000",
            "category": "str — optional category (auto-detected when omitted)",
            "note": "str — optional note",
            "kind": "str — spend|income (default spend)",
        },
    )
    def finance_log(
        context: Any = None,
        amount: Any = "",
        category: str = "",
        note: str = "",
        kind: str = "spend", **extra: Any,
    ) -> dict[str, Any]:
        if extra:
            return _bad("unknown argument(s)", ", ".join(sorted(extra)))
        kind = _kind_arg(kind)
        if kind is None or _str_arg(category) is None or _str_arg(note) is None:
            return _bad("kind/category/note", (kind, category, note))
        kobo = _amount_kobo(amount)
        if kobo is None or kobo <= 0:
            return {"ok": False, "error": f"couldn't parse amount {amount!r}"}
        context = _resolve_context(context)
        ledger, _ = _ledger_budgets(context)
        txn = ledger.log(kobo, category=category or None, note=note, kind=kind)
        return {
            "ok": True,
            "amount": format_naira(txn.amount_kobo),
            "category": txn.category,
            "kind": txn.kind,
            "note": txn.note,
        }

    @registry.register(
        "finance_summary",
        description=(
            "Spending summary vs budgets. Args: period (week|month, default "
            "month), category (optional filter)."
        ),
        capability="finance",
        parameters={
            "period": "str — week|month (default month)",
            "category": "str — optional category filter",
        },
    )
    def finance_summary(
        context: Any = None, period: str = "month", category: str = "",
        **extra: Any,
    ) -> dict[str, Any]:
        if extra:
            return _bad("unknown argument(s)", ", ".join(sorted(extra)))
        period = _action_arg(period, ("week", "month"), "month")
        if period is None or _str_arg(category) is None:
            return _bad("period/category", (period, category))
        context = _resolve_context(context)
        ledger, budgets = _ledger_budgets(context)
        if period == "week":
            return {"ok": True, "period": "week",
                    "text": weekly_digest(ledger, budgets)}
        from .budgets import render_budget_grid
        statuses = budget_status(ledger, budgets, month_key())
        cat = (category or "").strip().lower()
        if cat:
            statuses = [s for s in statuses if s.category == cat]
        return {"ok": True, "period": "month",
                "text": render_budget_grid(statuses, month_key()),
                "statuses": [s.to_dict() for s in statuses]}

    @registry.register(
        "finance_budget",
        description=(
            "Set or list monthly budgets. Args: action (set|list), category, "
            "amount (for set, e.g. '50k')."
        ),
        capability="finance",
        parameters={
            "action": "str — set|list",
            "category": "str — category (for set)",
            "amount": "str|int — amount (for set, e.g. '50k')",
        },
    )
    def finance_budget(
        context: Any = None, action: str = "list", category: str = "",
        amount: Any = "", **extra: Any,
    ) -> dict[str, Any]:
        if extra:
            return _bad("unknown argument(s)", ", ".join(sorted(extra)))
        action = _action_arg(action, ("set", "list"), "list")
        if action is None or _str_arg(category) is None:
            return _bad("action/category", (action, category))
        kobo = _amount_kobo(amount) if action == "set" else None
        if action == "set" and (kobo is None or kobo <= 0):
            return {"ok": False, "error": f"couldn't parse amount {amount!r}"}
        if action == "set" and not category.strip():
            return {"ok": False, "error": "category is required for set"}
        context = _resolve_context(context)
        _, budgets = _ledger_budgets(context)
        if action == "set":
            budgets.set_budget(category, kobo)
            return {"ok": True, "category": category.strip().lower(),
                    "budget": format_naira(kobo), "month": month_key()}
        items = budgets.list_budgets()
        lines = [f"budgets — {month_key()}"]
        for cat, amt in sorted(items.items()):
            lines.append(f"  • {cat}: {format_naira(amt)}")
        if not items:
            lines.append("  none yet — /budget set <category> <amount>")
        return {"ok": True, "text": "\n".join(lines), "budgets": items}

    @registry.register(
        "finance_search",
        description=(
            "Full-text search over the ledger (notes, merchants, categories). "
            "Args: query (text), limit (default 20; 0 = every match, "
            "no ceiling unless NM_FINANCE_SEARCH_MAX is set)."
        ),
        capability="finance",
        parameters={
            "query": "str — search text, e.g. 'netflix' or 'mama put'",
            "limit": "int — max results (default 20; 0 = all)",
        },
    )
    def finance_search(context: Any = None, query: str = "",
                       limit: int = 20, **extra: Any) -> dict[str, Any]:
        if extra:
            return _bad("unknown argument(s)", ", ".join(sorted(extra)))
        limit = _int_arg(limit)
        if limit is None or _str_arg(query) is None:
            return _bad("query/limit", (query, limit))
        context = _resolve_context(context)
        ledger, _ = _ledger_budgets(context)
        hits = ledger.search(query, limit=limit)
        return {"ok": True, "count": len(hits), "query": query,
                "transactions": [
                    {"id": t.id, "amount": format_naira(t.amount_kobo),
                     "category": t.category, "note": t.note,
                     "merchant": t.merchant, "kind": t.kind,
                     "ts": t.ts}
                    for t in hits]}

    @registry.register(
        "finance_import",
        description=(
            "Import a bank-statement CSV into the ledger. Columns are "
            "sniffed (date/amount/narration); override with date_col, "
            "amount_col, note_col. Duplicates (same amount + merchant "
            "within 3 days) are skipped. Args: path, date_col, amount_col, "
            "note_col, kind (spend|income default)."
        ),
        capability="finance",
        parameters={
            "path": "str — path to the CSV file",
            "date_col": "str — optional explicit date column",
            "amount_col": "str — optional explicit amount column",
            "note_col": "str — optional explicit note column",
            "kind": "str — spend|income (default spend)",
        },
    )
    def finance_import(context: Any = None, path: str = "", date_col: str = "",
                       amount_col: str = "", note_col: str = "",
                       kind: str = "spend", **extra: Any) -> dict[str, Any]:
        if extra:
            return _bad("unknown argument(s)", ", ".join(sorted(extra)))
        kind = _kind_arg(kind)
        if kind is None or any(_str_arg(v) is None for v in
                               (path, date_col, amount_col, note_col)):
            return _bad("path/columns/kind", (path, kind))
        if not path:
            return {"ok": False, "error": "path is required"}
        context = _resolve_context(context)
        ledger, _ = _ledger_budgets(context)
        try:
            report = ledger.import_csv(
                path, date_col=date_col, amount_col=amount_col,
                note_col=note_col, kind=kind)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": True, **report}

    @registry.register(
        "finance_recurring",
        description=(
            "Recurring-charge intelligence: detected subscriptions, "
            "price hikes, upcoming bills, and committed monthly/yearly "
            "cost. Args: action (list|upcoming|sync_alerts), days "
            "(window for upcoming, default 14)."
        ),
        capability="finance",
        parameters={
            "action": "str — list|upcoming|sync_alerts (default list)",
            "days": "int — upcoming window in days (default 14)",
        },
    )
    def finance_recurring(context: Any = None, action: str = "list",
                          days: int = 14, **extra: Any) -> dict[str, Any]:
        if extra:
            return _bad("unknown argument(s)", ", ".join(sorted(extra)))
        action = _action_arg(action, ("list", "upcoming", "sync_alerts"),
                             "list")
        days = _int_arg(days, minimum=1)
        if action is None or days is None:
            return _bad("action/days", (action, days))
        context = _resolve_context(context)
        import time as _t

        from .insights import detect_recurring, render_recurring, upcoming_bills
        ledger, _ = _ledger_budgets(context)
        now = _t.time()
        if action == "upcoming":
            bills = upcoming_bills(ledger, days=days, now=now)
            return {"ok": True, "count": len(bills),
                    "text": render_recurring(bills),
                    "bills": [
                        {"note": b.note_pattern, "category": b.category,
                         "amount": format_naira(b.amount_kobo),
                         "amount_kobo": b.amount_kobo,
                         "next_due_ts": b.next_due_ts,
                         "price_changed": b.price_changed}
                        for b in bills]}
        if action == "sync_alerts":
            from .alerts import AlertStore, sync_bill_alerts
            result = sync_bill_alerts(
                AlertStore(finance_store_path(getattr(context, "settings", None), "alerts.json")),
                ledger, now=now,
                settings=getattr(context, "settings", None))
            return {"ok": True, **result,
                    "text": f"watching {result['total']} recurring "
                            f"charge(s): {result['created']} new bill "
                            f"alert(s), {result['refreshed']} refreshed"}
        _win = env_window_days("NM_FINANCE_RECURRING_WINDOW_DAYS", 120)
        txns = ledger.transactions(
            since=now - _win * 86400 if _win > 0 else None)
        recurring = detect_recurring(txns)
        return {"ok": True, "count": len(recurring),
                "text": render_recurring(recurring),
                "total_yearly_kobo": sum(r.yearly_cost_kobo
                                         for r in recurring),
                "charges": [
                    {"note": r.note_pattern, "category": r.category,
                     "amount_kobo": r.amount_kobo,
                     "occurrences": r.occurrences,
                     "avg_interval_days": r.avg_interval_days,
                     "price_changed": r.price_changed,
                     "price_change_kobo": r.price_change_kobo,
                     "yearly_cost_kobo": r.yearly_cost_kobo,
                     "next_due_ts": r.next_due_ts}
                    for r in recurring]}

    @registry.register(
        "finance_subscriptions",
        description=(
            "Subscription audit (MORE_TO_ADD gap 9): subscriptions "
            "detected from the real Ledger only — never invented — with "
            "renewal reminders, unused flags from recorded usage, and "
            "real cancellation (owner order 2026-11-15): cancel drives "
            "the billing page through the web-driving seam and verifies "
            "the page shows cancelled; the draft cancel text is only "
            "the fallback when a real cancel cannot run. Args: action "
            "(list|upcoming|used|cancel), days (upcoming window, "
            "default 7), merchant, date (YYYY-MM-DD last-used date for "
            "used, default today)."
        ),
        capability="finance",
        parameters={
            "action": "str — list|upcoming|used|cancel (default list)",
            "days": "int — upcoming window in days (default 7)",
            "merchant": "str — merchant for used|cancel",
            "date": "str — YYYY-MM-DD last-used date for used (default today)",
        },
    )
    def finance_subscriptions(context: Any = None, action: str = "list",
                              days: int = 7, merchant: str = "",
                              date: str = "", **extra: Any) -> dict[str, Any]:
        if extra:
            return _bad("unknown argument(s)", ", ".join(sorted(extra)))
        action = _action_arg(action, ("list", "upcoming", "used", "cancel"),
                             "list")
        days = _int_arg(days, minimum=1)
        if action is None or days is None or _str_arg(merchant) is None \
                or _str_arg(date) is None:
            return _bad("action/days/merchant/date",
                        (action, days, merchant, date))
        context = _resolve_context(context)
        import time as _t
        from datetime import date as _date

        from .subscriptions import (
            UsageStore,
            audit,
            monthly_equivalent,
            render_audit,
            render_reminders,
        )
        ledger, _ = _ledger_budgets(context)
        store = UsageStore(ledger.path.parent / "subscription_usage.json")
        window_days = env_window_days(
            "NM_FINANCE_SUBSCRIPTIONS_WINDOW_DAYS", 365)
        txns = ledger.transactions(
            kind="spend",
            since=(_t.time() - window_days * 86400
                   if window_days > 0 else None))
        if action == "used":
            merchant = (merchant or "").strip()
            if not merchant:
                return {"ok": False,
                        "error": "merchant is required for used"}
            when = None
            if (date or "").strip():
                try:
                    when = _date.fromisoformat(date.strip())
                except ValueError:
                    return {"ok": False,
                            "error": "date must be YYYY-MM-DD"}
            recorded = store.record(merchant, when)
            return {"ok": True,
                    "text": f"recorded: {merchant} last used {recorded}.",
                    "merchant": merchant,
                    "last_used": recorded.isoformat()}
        if action == "cancel":
            from .commands import perform_cancel

            merchant = (merchant or "").strip()
            if not merchant:
                return {"ok": False,
                        "error": "merchant is required for cancel"}
            text = perform_cancel(merchant, context)
            status = "cancelled" if text.startswith("cancelled:") else (
                "already_cancelled"
                if text.startswith("already cancelled:") else "failed")
            return {"ok": status != "failed", "merchant": merchant,
                    "status": status, "text": text}
        if action == "upcoming":
            _, reminders = audit(txns, usage_records=store.all(),
                                 days_ahead=days)
            return {"ok": True, "count": len(reminders),
                    "text": render_reminders(reminders,
                                             days_ahead=days),
                    "reminders": [
                        {"merchant": r.merchant,
                         "renewal_date": r.renewal_date.isoformat(),
                         "days_until": r.days_until,
                         "cost_minor": r.cost_minor,
                         "currency": r.currency,
                         "suspected_unused": r.suspected_unused,
                         "draft_message": r.draft_message}
                        for r in reminders]}
        subs, _ = audit(txns, usage_records=store.all())
        return {"ok": True, "count": len(subs),
                "text": render_audit(subs, window_days=window_days),
                "total_monthly_kobo": sum(monthly_equivalent(s) for s in subs),
                "total_yearly_kobo": sum(s.yearly_cost_minor for s in subs),
                "charges": [
                    {"merchant": s.merchant,
                     "cost_minor": s.cost_minor,
                     "currency": s.currency,
                     "period_days": s.period_days,
                     "occurrences": s.occurrences,
                     "estimated_next_renewal":
                         (s.estimated_next_renewal.isoformat()
                          if s.estimated_next_renewal else None),
                     "suspected_unused": s.suspected_unused,
                     "unused_reason": s.unused_reason,
                     "yearly_cost_minor": s.yearly_cost_minor}
                    for s in subs]}

    @registry.register(
        "finance_send",
        description=(
            "Send money as a chat primitive ('send 5k to Mama'). Args: to "
            "(recipient name), amount (e.g. '5k'), note (optional). Flow: "
            "resolves recipient (asks when unknown, never guesses) → "
            "mandate check (active payment mandate required, #69) → guard "
            "check (warns on anomalies, advisory only) → stages → returns "
            "a biometric prompt. Money moves ONLY via finance_confirm_send "
            "with a biometric token. override_warning=True executes after "
            "an explicit 'send it anyway'."
        ),
        capability="finance",
        # Slot-fill is a structured result, not a failure: the
        # {"ok": False, "needs": "recipient", "ask": ...} dict must
        # reach the caller whole. Under the default dict_ok protocol
        # (CR-10) it collapsed to an Err carrying only the error
        # text and the ask/needs fields were lost.
        result_protocol="raw",
        parameters={
            "to": "str — recipient name, e.g. 'Mama'",
            "amount": "str|int — amount, e.g. '5k' or 5000",
            "note": "str — optional note",
            "override_warning": "bool — set true after explicit 'send it anyway'",
        },
    )
    def finance_send(
        context: Any = None, to: str = "", amount: Any = "", note: str = "",
        override_warning: bool = False, **extra: Any,
    ) -> dict[str, Any]:
        if extra:
            return _bad("unknown argument(s)", ", ".join(sorted(extra)))
        # bool("false") is True: a string override must never arm
        # a send, and amount=True must never become ₦1.
        if not isinstance(override_warning, bool) \
                or _str_arg(to) is None or _str_arg(note) is None \
                or isinstance(amount, bool):
            return _bad("to/amount/note/override_warning",
                        (to, amount, note, override_warning))
        context = _resolve_context(context)
        from .send import send_money
        # video-defects 2026-11-19: the brain's tool loop gives the
        # LLM the full registry with no per-tool intent check, so a
        # stray finance_send call with an empty recipient (the LLM
        # inventing a transfer after an unrelated turn — "/play cheap
        # thrills" — with a hallucinated amount) reached
        # resolve_recipient's slot-fill ask "who should I send it
        # to?" in a 1:1 DM. A transfer executes only when the turn
        # carries money intent (the turn text parses as a transfer
        # via the shared voice-money parser, which never guesses) OR
        # the args are complete (both to and amount — preserves
        # legitimate slot-fill continuations, e.g. "send 5k" → ask
        # for the recipient, and direct non-brain callers). Anything
        # else is a structured refusal, never a question.
        if not str(to or "").strip():
            turn_text = ""
            if isinstance(context, dict):
                turn_text = str(context.get("turn_text", "") or "")
            else:
                # Production shape: the AgentContext (per-call copy)
                # carries the turn in loop_ctx (brain threading);
                # a bare turn_text attribute is the direct shape.
                _loop = getattr(context, "loop_ctx", None)
                if isinstance(_loop, dict):
                    turn_text = str(_loop.get("turn_text", "") or "")
                if not turn_text:
                    turn_text = str(
                        getattr(context, "turn_text", "") or "")
            intent = None
            try:
                from ..voice.money import parse_voice_money
                intent = parse_voice_money(turn_text)
            except Exception:  # noqa: BLE001 - unparseable: refuse
                intent = None
            if intent is None or getattr(intent, "kind", None) != "transfer":
                return {
                    "ok": False,
                    "error": (
                        "No money transfer was requested in this "
                        "turn, so nothing was sent."
                    ),
                }
        return send_money(to, amount, note=note, context=context,
                          override_warning=override_warning)

    @registry.register(
        "finance_confirm_send",
        description=(
            "Execute a staged transfer after biometric approval. Args: "
            "staged_id (from finance_send), biometric_token (capability-bound "
            "token from policy.approve_with_biometric — no token, no movement). "
            "The active payment mandate (#69) is re-checked here: no mandate, "
            "expired/revoked, or over cap → money does not move."
        ),
        capability="finance",
        parameters={
            "staged_id": "str — staged transfer id",
            "biometric_token": "str — token from approve_with_biometric()",
        },
    )
    def finance_confirm_send(
        context: Any = None, staged_id: str = "", biometric_token: str = "",
        **extra: Any,
    ) -> dict[str, Any]:
        if extra:
            return _bad("unknown argument(s)", ", ".join(sorted(extra)))
        if _str_arg(staged_id) is None or _str_arg(biometric_token) is None:
            return _bad("staged_id/biometric_token",
                        (staged_id, type(biometric_token).__name__))
        context = _resolve_context(context)
        from .send import RecipientStore, confirm_send
        paystack = getattr(context, "paystack", None)
        return confirm_send(staged_id, biometric_token or None,
                            context=context, paystack=paystack,
                            recipients=RecipientStore(
                                settings=getattr(context, "settings", None)))

    @registry.register(
        "finance_balances",
        description=(
            "Unified money view: balances across every connected rail "
            "(Mono banks, Binance, Coinbase, Exness, Wise), converted to "
            "NGN. Rails that aren't connected are reported as such — "
            "never as zero. Args: rails (optional comma-separated subset, "
            "e.g. 'mono,binance')."
        ),
        capability="finance",
        parameters={
            "rails": "str — optional comma-separated rail subset",
        },
    )
    def finance_balances(context: Any = None, rails: str = "",
                         **extra: Any) -> dict[str, Any]:
        if extra:
            return _bad("unknown argument(s)", ", ".join(sorted(extra)))
        if _str_arg(rails) is None:
            return _bad("rails", rails)
        context = _resolve_context(context)
        from .overview import BalanceCache, render_overview, snapshot_net_worth
        try:
            from ..accounts.vault import open_vault
            vault = open_vault(getattr(context, "db", None),
                               context=context, actor="finance")
        except Exception as exc:
            return {"ok": False, "error": f"vault unavailable: {exc}"}
        wanted = tuple(r.strip() for r in rails.split(",") if r.strip()) or None
        cache = getattr(context, "_finance_balance_cache", None)
        if cache is None:
            cache = BalanceCache()
            try:
                context._finance_balance_cache = cache
            except Exception as _exc:
                _log.debug("tools.finance_balances failed", exc_info=True)
        ov = cache.get(vault, rails=wanted)
        snapshot_net_worth(ov,
                           settings=getattr(context, "settings", None))
        return {
            "ok": True,
            "text": render_overview(ov),
            "total_ngn": round(ov.total_ngn, 2),
            "rails": [
                {"rail": r.rail, "label": r.label, "amount": r.amount,
                 "currency": r.currency, "amount_ngn": r.amount_ngn,
                 "status": r.status, "detail": r.detail}
                for r in ov.rails
            ],
        }

    @registry.register(
        "finance_alert",
        description=(
            "Price & money alerts (Devon's own watchtower, checked every "
            "15 min). Args: action (add|list|remove|check|snooze|"
            "sync_bills), kind (price_above|price_below|pct_change|"
            "budget_pct|fx_rate|bill_due), target (symbol, category, FX "
            "base like USD, or bill name), threshold, market "
            "(crypto|forex|stock), alert_id (for remove|snooze), "
            "snooze_days."
        ),
        capability="finance",
        parameters={
            "action": "str — add|list|remove|check|snooze|sync_bills",
            "kind": "str — price_above|price_below|pct_change|budget_pct|fx_rate|bill_due",
            "target": "str — symbol, category, FX base, or bill name",
            "threshold": "float — price / % / budget fraction / days-ahead",
            "market": "str — crypto|forex|stock (default crypto)",
            "alert_id": "str — for remove|snooze",
            "snooze_days": "float — snooze length (default 7)",
            "deliver": "bool — publish fired alerts via Notifier "
                       "(default false; the scheduler uses true)",
        },
    )
    def finance_alert(
        context: Any = None, action: str = "list", kind: str = "",
        target: str = "", threshold: float = 0.0, market: str = "crypto",
        alert_id: str = "", snooze_days: float = 7.0,
        deliver: bool = False, **extra: Any,
    ) -> dict[str, Any]:
        if extra:
            return _bad("unknown argument(s)", ", ".join(sorted(extra)))
        action = _action_arg(
            action, ("add", "list", "remove", "check", "snooze",
                     "sync_bills"), "list")
        threshold = _num_arg(threshold)
        snooze_days = _num_arg(snooze_days, minimum=0,
                               exclusive_minimum=True)
        if action is None or threshold is None or snooze_days is None \
                or not isinstance(deliver, bool) \
                or any(_str_arg(v) is None
                       for v in (kind, target, market, alert_id)):
            return _bad("action/threshold/snooze_days/deliver",
                        (action, threshold, snooze_days, deliver))
        context = _resolve_context(context)
        from .alerts import AlertStore, add_alert, evaluate_alerts, render_alerts, sync_bill_alerts
        store = AlertStore(finance_store_path(getattr(context, "settings", None), "alerts.json"))
        if action == "add":
            try:
                a = add_alert(kind, target, threshold, market=market,
                              store=store)
            except ValueError as exc:
                return {"ok": False, "error": str(exc)}
            return {"ok": True, "alert_id": a.id,
                    "description": a.describe()}
        if action == "remove":
            ok = store.remove(alert_id)
            return {"ok": ok, "alert_id": alert_id}
        if action == "snooze":
            ok = store.snooze(alert_id, days=snooze_days)
            return {"ok": ok, "alert_id": alert_id,
                    "snoozed_days": snooze_days}
        if action == "sync_bills":
            ledger, _ = _ledger_budgets(context)
            result = sync_bill_alerts(
                store, ledger,
                settings=getattr(context, "settings", None))
            return {"ok": True, **result}
        if action == "check":
            fired_msgs: list[str] = []

            def _notify(title: str, body: str) -> None:
                fired_msgs.append(f"{title}\n{body}")
                if deliver:
                    try:
                        from ..agents.notifier import Notifier
                        Notifier(context).publish(
                            "price_alert", title, body)
                    except Exception as exc:
                        _log.debug("tools._notify failed", exc_info=True)

            result = evaluate_alerts(
                notify=_notify,
                settings=getattr(context, "settings", None))
            return {"ok": True, "delivered": bool(deliver),
                    "messages": fired_msgs, **result}
        alerts = store.list()
        return {"ok": True, "count": len(alerts),
                "text": render_alerts(alerts),
                "alerts": [
                    {"id": a.id, "kind": a.kind, "target": a.target,
                     "threshold": a.threshold, "enabled": a.enabled,
                     "description": a.describe(),
                     "fire_count": a.fire_count}
                    for a in alerts
                ]}

    @registry.register(
        "finance_insights",
        description=(
            "Native money analytics over the ledger: burn rate, savings "
            "rate, runway, top categories/merchants, recurring charges. "
            "Args: days (window, default 30)."
        ),
        capability="finance",
        parameters={"days": "int — analysis window in days (default 30)"},
    )
    def finance_insights(context: Any = None, days: int = 30,
                         **extra: Any) -> dict[str, Any]:
        if extra:
            return _bad("unknown argument(s)", ", ".join(sorted(extra)))
        days = _int_arg(days, minimum=1)
        if days is None:
            return _bad("days", days)
        context = _resolve_context(context)
        from .insights import compute_insights, render_insights, safe_to_spend
        ledger, _ = _ledger_budgets(context)
        days = clamp_window(days)
        ins = compute_insights(ledger, window_days=days)
        safe = safe_to_spend(ledger)
        return {
            "ok": True, "text": render_insights(ins),
            "burn_rate_kobo_per_day": ins.burn_rate_kobo_per_day,
            "savings_rate": ins.savings_rate,
            "runway_days": ins.runway_days,
            "trend_pct": ins.trend_pct,
            "safe_to_spend_kobo": safe["safe_kobo"],
            "safe_to_spend": format_naira(safe["safe_kobo"]),
            "top_categories": ins.top_categories,
            "top_merchants": ins.top_merchants,
            "recurring": [
                {"note": r.note_pattern, "category": r.category,
                 "amount_kobo": r.amount_kobo,
                 "occurrences": r.occurrences,
                 "avg_interval_days": r.avg_interval_days}
                for r in ins.recurring
            ],
        }

    @registry.register(
        "finance_goal",
        description=(
            "Savings goals (YNAB-style: target|monthly|by_date). Args: "
            "action (add|list|done|remove|snooze), name, amount (e.g. "
            "'500k'), deadline ('2026-12-31', 'in 90d', or 'dec'), "
            "goal_type (target|monthly|by_date), goal_id (for done|"
            "remove|snooze), snooze_days."
        ),
        capability="finance",
        parameters={
            "action": "str — add|list|done|remove|snooze",
            "name": "str — goal name (for add)",
            "amount": "str|int — target amount (for add)",
            "deadline": "str — deadline (for add)",
            "goal_type": "str — target|monthly|by_date (for add)",
            "goal_id": "str — for done|remove|snooze",
            "snooze_days": "float — snooze length (default 30)",
        },
    )
    def finance_goal(
        context: Any = None, action: str = "list", name: str = "",
        amount: Any = "", deadline: str = "", goal_type: str = "target",
        goal_id: str = "", snooze_days: float = 30.0, **extra: Any,
    ) -> dict[str, Any]:
        if extra:
            return _bad("unknown argument(s)", ", ".join(sorted(extra)))
        action = _action_arg(
            action, ("add", "list", "done", "remove", "snooze"), "list")
        snooze_days = _num_arg(snooze_days, minimum=0,
                               exclusive_minimum=True)
        if action is None or snooze_days is None or any(
                _str_arg(v) is None
                for v in (name, deadline, goal_type, goal_id)):
            return _bad("action/snooze_days/name/deadline",
                        (action, snooze_days, name, deadline))
        kobo = _amount_kobo(amount) if action == "add" else None
        if action == "add" and (kobo is None or kobo <= 0):
            return {"ok": False,
                    "error": f"couldn't parse amount {amount!r}"}
        context = _resolve_context(context)
        from .goals import GoalStore, create_goal, goal_progress, render_goals
        ledger, _ = _ledger_budgets(context)
        store = GoalStore(finance_store_path(getattr(context, "settings", None), "goals.json"))
        if action == "add":
            try:
                g = create_goal(name, kobo, deadline=deadline,
                                goal_type=goal_type, store=store)
            except ValueError as exc:
                return {"ok": False, "error": str(exc)}
            return {"ok": True, "goal_id": g.id, "name": g.name,
                    "target": format_naira(g.target_kobo),
                    "goal_type": g.goal_type}
        if action == "done":
            return {"ok": store.mark_done(goal_id), "goal_id": goal_id}
        if action == "remove":
            return {"ok": store.remove(goal_id), "goal_id": goal_id}
        if action == "snooze":
            ok = store.snooze(goal_id, days=snooze_days)
            return {"ok": ok, "goal_id": goal_id,
                    "snoozed_days": snooze_days}
        goals = store.list()
        return {"ok": True, "count": len(goals),
                "text": render_goals(goals, ledger),
                "goals": [goal_progress(g, ledger) for g in goals]}

    @registry.register(
        "finance_digest",
        description=(
            "Weekly money digest: spending vs last week, top categories, "
            "budget flags, savings-goal pace. Publishes through the "
            "Notifier (the scheduler runs this weekly). No args."
        ),
        capability="finance",
        parameters={},
        metadata={"schema_handler": {"opaque_reason": "unknown-argument rejection only: extra keys are refused by name, never consumed or forwarded"}},
    )
    def finance_digest(context: Any = None, **extra: Any) -> dict[str, Any]:
        if extra:
            return _bad("unknown argument(s)", ", ".join(sorted(extra)))
        # The composition lives in finance/digest.py (AA-45): one
        # canonical weekly digest for the tool and the cron surfaces.
        context = _resolve_context(context)
        from .digest import compose_weekly_digest

        return compose_weekly_digest(context)

    @registry.register(
        "finance_mandate",
        description=(
            "Payment mandates: the agent's standing authority to move "
            "money (who, scope, per-txn / per-day / per-week / per-month "
            "caps, expiry). Money cannot move without an active mandate. "
            "Args: action (issue|list|revoke|revoke-all|describe), scope "
            "(transfer|travel|all), per_txn (e.g. '50k'), per_day "
            "(e.g. '200k'), per_week, per_month, ttl_days, mandate_id "
            "(for revoke|describe)."
        ),
        capability="finance",
        parameters={
            "action": "str — issue|list|revoke|revoke-all|describe",
            "scope": "str — transfer|travel|all",
            "per_txn": "str|int — per-transaction cap",
            "per_day": "str|int — daily cap",
            "per_week": "str|int — optional weekly cap",
            "per_month": "str|int — optional monthly cap",
            "ttl_days": "float — mandate lifetime in days",
            "mandate_id": "str — for revoke|describe",
        },
    )
    def finance_mandate(
        context: Any = None, action: str = "list", scope: str = "transfer",
        per_txn: Any = "", per_day: Any = "", per_week: Any = "",
        per_month: Any = "", ttl_days: float = 30.0,
        mandate_id: str = "", **extra: Any,
    ) -> dict[str, Any]:
        if extra:
            return _bad("unknown argument(s)", ", ".join(sorted(extra)))
        action = _action_arg(
            action, ("issue", "list", "revoke", "revoke-all", "describe"),
            "list")
        ttl_days = _num_arg(ttl_days, minimum=0, exclusive_minimum=True)
        if action is None or ttl_days is None \
                or _str_arg(scope) is None or _str_arg(mandate_id) is None:
            return _bad("action/scope/ttl_days", (action, scope, ttl_days))
        def _kobo(v: Any) -> int | None:
            if v == "" or v is None:
                return None
            k = _amount_kobo(v)
            return k if k and k > 0 else None

        txn_kobo = _kobo(per_txn) if action == "issue" else None
        day_kobo = _kobo(per_day) if action == "issue" else None
        if action == "issue" and (txn_kobo is None or day_kobo is None):
            return {"ok": False, "error": "couldn't parse caps"}
        context = _resolve_context(context)
        from .mandate import MandateStore, issue_mandate, mandate_remaining
        store = MandateStore(finance_store_path(getattr(context, "settings", None), "mandates.json"))
        if action == "issue":
            try:
                m = issue_mandate(store, scope=scope, cap_per_txn=txn_kobo,
                                  cap_per_day=day_kobo,
                                  ttl_days=ttl_days,
                                  cap_per_week=_kobo(per_week),
                                  cap_per_month=_kobo(per_month))
            except Exception as exc:
                return {"ok": False, "error": str(exc)}
            return {"ok": True, "mandate_id": m.id, "scope": m.scope,
                    "cap_per_txn": format_naira(m.cap_per_txn),
                    "cap_per_day": format_naira(m.cap_per_day),
                    "describe": m.describe()}
        if action == "revoke":
            try:
                ok = store.revoke(mandate_id)
            except Exception as exc:
                return {"ok": False, "error": str(exc)}
            return {"ok": ok, "mandate_id": mandate_id}
        if action == "revoke-all":
            n = store.revoke_all("owner")
            return {"ok": True, "revoked": n}
        if action == "describe":
            m = store.get(mandate_id)
            if m is None:
                return {"ok": False,
                        "error": f"no mandate {mandate_id!r}"}
            ledger, _ = _ledger_budgets(context)
            return {"ok": True, "describe": m.describe(),
                    "remaining_kobo": mandate_remaining(m, ledger),
                    "remaining": {
                        k: format_naira(v)
                        for k, v in mandate_remaining(m, ledger).items()}}
        mandates = store.list("owner")
        return {"ok": True, "count": len(mandates),
                "mandates": [m.to_dict() for m in mandates]}

    @registry.register(
        "finance_status",
        description=(
            "Honest standalone status for the finance package: ledger "
            "state, store counts, expected jobs (presence checked only "
            "when a scheduler handle is on the context), price/FX/rail "
            "backends (unprobed reads unknown, never zero), and every "
            "NM_FINANCE_* cap/window knob with its effective value. "
            "No args; never touches the network."
        ),
        capability="finance",
        parameters={},
        metadata={"schema_handler": {"opaque_reason": "unknown-argument rejection only: extra keys are refused by name, never consumed or forwarded"}},
    )
    def finance_status(context: Any = None, **extra: Any) -> dict[str, Any]:
        if extra:
            return _bad("unknown argument(s)", ", ".join(sorted(extra)))
        context = _resolve_context(context)
        from .standalone import finance_status as _status
        from .standalone import render_finance_status

        status = _status(context)
        return {"ok": True, "text": render_finance_status(status),
                **status}

    @registry.register(
        "finance_trade",
        description=(
            "Trading desk: risk-managed trading over Exness — the "
            "CANONICAL Exness desk surface (the `trading` tool's "
            "`exness_*` verbs are aliases of this one and delegate to "
            "the same desk). The mode comes from the persistent "
            "trading-mode state (demo by default, flipped from chat "
            "with /trade mode live|demo). Args: action (mode|size|open|"
            "close|positions|stats|heat|kelly|unlock|live_status|"
            "feed_status|force_include|retry|release_override), "
            "instrument (e.g. XAUUSD), side (buy|sell), volume, entry, "
            "stop_loss, take_profit, position_id, confirmed, confirm. "
            "Demo mode opens paper (simulated) positions only — no "
            "broker order is ever placed. Live mode opens REAL "
            "positions and needs the ONE unified live unlock "
            "(confirm=\"I understand the risks\"; the old "
            "\"I understand\" is accepted during the transition, "
            "deprecated) + live enabled in config "
            "(NM_TRADING_ALLOW_LIVE=1) + confirmed=true on the order; "
            "without confirmed=true a live order is refused. A grant "
            "here authorises the CCXT live path too and vice versa — "
            "live_status reports that one state. Every market order "
            "requires a stop-loss. Feed actions ride the signal-feed "
            "validation engine (per-symbol quarantine, never engine "
            "death): feed_status reports active/quarantined/"
            "force-included symbols, force_include is the recorded "
            "owner override for instrument= (reason=, ttl_s=0 means "
            "no expiry), retry reports the retry schedule for "
            "instrument= without fabricating a frame, "
            "release_override drops an override."
        ),
        capability="finance",
        parameters={
            "action": "str — mode|size|open|close|positions|stats|heat|kelly|unlock|live_status|feed_status|force_include|retry|release_override",
            "reason": "str — owner-override reason for force_include",
            "ttl_s": "float — force_include override TTL seconds (0=no expiry)",
            "instrument": "str — e.g. XAUUSD",
            "side": "str — buy|sell",
            "volume": "float — lots",
            "entry": "float — optional entry price (default: latest close)",
            "stop_loss": "float — required for open",
            "take_profit": "float — optional",
            "position_id": "str — for close",
            "risk_pct": "float — for size (default: policy max)",
            "confirmed": "bool — live orders only: true places a real order (default false = refused)",
            "confirm": "str — 'I understand the risks' (unlock; legacy 'I understand' still accepted, deprecated)",
        },
    )
    def finance_trade(
        context: Any = None, action: str = "stats", instrument: str = "",
        side: str = "", volume: float = 0.0, entry: float = 0.0,
        stop_loss: float = 0.0, take_profit: float = 0.0,
        position_id: str = "", risk_pct: float = 0.0,
        reason: str = "", ttl_s: float = 0.0,
        confirmed: bool = False, confirm: str = "", **extra: Any,
    ) -> dict[str, Any]:
        if extra:
            return _bad("unknown argument(s)", ", ".join(sorted(extra)))
        # confirmed="false" is truthy: a string must never satisfy
        # the live-order gate. Numerics likewise refuse bool/garbage
        # instead of crashing in float() mid-dispatch.
        _nums = {name: _num_arg(value) for name, value in (
            ("volume", volume), ("entry", entry),
            ("stop_loss", stop_loss), ("take_profit", take_profit),
            ("risk_pct", risk_pct), ("ttl_s", ttl_s))}
        if not isinstance(confirmed, bool) \
                or any(v is None for v in _nums.values()) \
                or _nums["ttl_s"] < 0 \
                or any(_str_arg(v) is None for v in
                       (action, instrument, side, position_id, reason,
                        confirm)):
            return _bad("action/confirmed/numerics",
                        (action, confirmed, _nums))
        volume, entry = _nums["volume"], _nums["entry"]
        stop_loss, take_profit = _nums["stop_loss"], _nums["take_profit"]
        risk_pct, ttl_s = _nums["risk_pct"], _nums["ttl_s"]
        # Feed-validation actions first: they need no Exness
        # connector (the quarantine state is the point), so an
        # unavailable execution rung must never hide them.
        context = _resolve_context(context)
        verb = (action or "stats").strip().lower()
        from .feed_validation import FEED_TOOL_ACTIONS, feed_tool_action

        if verb in FEED_TOOL_ACTIONS:
            return feed_tool_action(verb, instrument, reason=reason,
                                    ttl_s=ttl_s)
        from .trading_desk import DeskError, size_position
        from .trading_mode import TradingModeStore
        settings = getattr(context, "settings", None)
        # The mode is the persistent chat-visible state (demo by
        # default), never a hardcoded "paper" — see
        # nomorals/finance/trading_mode.py.
        store = TradingModeStore(settings)
        chat_mode = store.read()
        desk_mode = store.desk_mode()
        if verb == "mode":
            # Read-only: current mode + account + gates. Never places
            # an order, and answers even when the connector is down
            # (the account is then honestly "unknown").
            out: dict[str, Any] = {
                "ok": True, "mode": chat_mode, "desk_mode": desk_mode,
                "source": store.source,
                "live_enabled": bool(getattr(
                    getattr(settings, "trading", None),
                    "live_enabled", False)),
                "account_id": None, "account_kind": "unknown",
            }
            try:
                desk = _trade_desk_for_tool(context, store)
                info = desk.account_info()
                out["account_id"] = info.get("account_id")
                out["account_kind"] = info.get("kind")
                out["live_unlocked"] = desk.policy.live_unlocked
            except Exception as exc:  # noqa: BLE001 - mode still answers
                out["account_error"] = str(exc)
            return out
        try:
            desk = _trade_desk_for_tool(context, store)
        except Exception as exc:
            return {"ok": False,
                    "error": f"no Exness connector available: {exc}"}
        # Account identity for every result below (one best-effort
        # details fetch per call; "unknown" when unreadable).
        acct = desk.account_info()
        base = {"mode": chat_mode, "desk_mode": desk_mode,
                "account_id": acct.get("account_id"),
                "account_kind": acct.get("kind")}
        action = (action or "stats").lower()
        try:
            if action == "unlock":
                return {"ok": True, **desk.unlock_live(confirm)}
            if action == "live_status":
                return {"ok": True, **desk.live_status()}
            if action == "size":
                eq = desk.equity()
                spec = desk.contract_specs(instrument)
                cv = desk._contract_value(instrument)
                sized = size_position(
                    equity=eq, entry=float(entry),
                    stop_loss=float(stop_loss),
                    risk_pct=float(risk_pct or desk.policy.max_risk_pct_per_trade),
                    contract_value=cv,
                    volume_min=float(spec.get("volume_min", 0.01)),
                    volume_max=float(spec.get("volume_max", 100.0)),
                    volume_step=float(spec.get("volume_step", 0.01)))
                return {"ok": True, "equity": eq, **base, **sized}
            if action == "open":
                if chat_mode == "live":
                    if not confirmed:
                        return {"ok": False, **base,
                                "error": "live order needs confirmed=True — "
                                         "the order was NOT placed; pass "
                                         "confirmed=true to place it"}
                    result = desk.live_open(
                        instrument, side, float(volume),
                        entry=float(entry) or None,
                        stop_loss=float(stop_loss) or None,
                        take_profit=float(take_profit) or None,
                        confirmed=True,
                        db=getattr(context, "db", None), context=context)
                    resp = result.get("response") or {}
                    return {"ok": True, **base,
                            "position_id": (resp.get("position_id")
                                            or resp.get("operation_id")),
                            "instrument": instrument.upper(),
                            "side": side, "volume": float(volume),
                            "response": result.get("response")}
                pos = desk.paper_open(
                    instrument, side, float(volume),
                    entry=float(entry) or None,
                    stop_loss=float(stop_loss) or None,
                    take_profit=float(take_profit) or None)
                return {"ok": True, **base, "position_id": pos.id,
                        "instrument": pos.instrument, "side": pos.side,
                        "volume": pos.volume, "entry": pos.entry,
                        "stop_loss": pos.stop_loss,
                        "take_profit": pos.take_profit,
                        "risk_amount": pos.risk_amount}
            if action == "close":
                if chat_mode == "live":
                    if not confirmed:
                        return {"ok": False, **base,
                                "error": "live close needs confirmed=True — "
                                         "nothing was closed; pass "
                                         "confirmed=true to close it"}
                    result = desk.live_close(
                        position_id, confirmed=True,
                        db=getattr(context, "db", None), context=context)
                    return {"ok": True, **base, **result}
                return {"ok": True, **base, **desk.paper_close(
                    position_id, exit_price=float(entry) or None)}
            if action == "positions":
                if chat_mode == "live":
                    snap = desk.account()
                    return {"ok": True, **base,
                            "positions": snap.get("positions") or []}
                return {"ok": True, **base, "positions": [
                    {"id": p.id, "instrument": p.instrument,
                     "side": p.side, "volume": p.volume, "entry": p.entry,
                     "stop_loss": p.stop_loss, "take_profit": p.take_profit,
                     "risk_amount": p.risk_amount}
                    for p in desk.paper_positions()]}
            if action == "heat":
                return {"ok": True, **base, **desk.portfolio_heat()}
            if action == "kelly":
                return {"ok": True, **base, **desk.kelly_fraction()}
            # stats (default)
            s = desk.stats()
            return {"ok": True, "text": desk.render_stats(), **s,
                    **base}
        except DeskError as exc:
            return {"ok": False, **base, "error": str(exc)}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, **base, "error": f"trade failed: {exc}"}


def _trade_desk_for_tool(context: Any, store: Any) -> Any:
    """Build the chat-mode desk for ``finance_trade``.

    The connector comes from the context when present, else the vault
    (same seam as the chat desk). Raises when no connector is
    available — the caller turns that into the tool's error result."""
    from .trading_desk import TradingDesk
    connector = getattr(context, "exness", None)
    if connector is None:
        from ..accounts.vault import open_vault
        from ..connectors.exness import ExnessConnector
        vault = open_vault(getattr(context, "db", None),
                           context=context, actor="finance")
        connector = ExnessConnector(vault=vault)
    if connector is None:
        raise RuntimeError("no Exness connector available")
    return TradingDesk(connector, mode=store.desk_mode(),
                       settings=getattr(context, "settings", None),
                       db=getattr(context, "db", None))


__all__ = [
    'register',
]
