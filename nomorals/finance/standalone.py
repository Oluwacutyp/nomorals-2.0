"""Standalone surface for the finance package (census #14).

One honest status read (ledger state, stores, jobs, backends, caps)
plus a CLI-ready verb surface the coordinator can wrap as
``nm ledger ...`` — deliberately NOT ``nm finance``, which is the
Mono/Plaid bank-linking command (a decoy for ledger work).

Honesty rules: a backend that was not probed says so
(``configured: None`` / ``"unknown"``), never ``False``/zero; a
missing store file is ``exists: False`` with count ``None``, not an
empty store; job presence is ``"unknown"`` without a scheduler
handle.  Nothing here touches the network: price/FX status is read
from the providers' own status surfaces, rail status only from an
already-openable vault on the context.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from .budgets import (BudgetStore, budget_status, finance_dir,
                      finance_paths, month_key)
from .ledger import Ledger, format_naira
from .limits import cap_status

__all__ = [
    "EXPECTED_JOBS",
    "BRAIN_TOOLS",
    "CHAT_VERBS",
    "LEDGER_CLI_VERBS",
    "finance_status",
    "render_finance_status",
    "run_alert_tick",
    "run_digest_tick",
    "ledger_cli_help",
    "run_ledger_cli",
]

#: Every durable job this package registers (registrar of record).
EXPECTED_JOBS: tuple[dict[str, Any], ...] = (
    {"name": "finance alerts", "spec": "every 15m",
     "tool": "finance_alert", "args": {"action": "check", "deliver": True},
     "registrar": "finance.jobs.ensure_finance_jobs", "routine": False},
    {"name": "finance digest", "spec": "cron 0 9 * * SUN",
     "tool": "finance_digest", "args": {},
     "registrar": "finance.jobs.ensure_finance_jobs", "routine": False},
    {"name": "price source health", "spec": "every 6h",
     "tool": "price_sources", "args": {"action": "health"},
     "registrar": "finance.price_jobs.ensure_price_source_health_jobs",
     "routine": True},
    {"name": "trading pipeline", "spec": "every 15m (settings override)",
     "tool": "trading", "args": {"action": "pipeline_tick"},
     "registrar": "finance.trading_jobs.ensure_trading_jobs",
     "routine": True},
    {"name": "trading audit", "spec": "every 6h (settings override)",
     "tool": "trading", "args": {"action": "pipeline_audit"},
     "registrar": "finance.trading_jobs.ensure_trading_jobs",
     "routine": True},
    {"name": "goldenswing watch", "spec": "every 15m (NM_GS_WATCH_SPEC)",
     "tool": "trading", "args": {"action": "goldenswing_watch"},
     "registrar": "agents.goldenswing_watch.ensure_goldenswing_watch_job",
     "routine": True},
)

#: Brain tools registered by finance/tools.register (16 + status).
BRAIN_TOOLS: tuple[str, ...] = (
    "finance_log", "finance_summary", "finance_budget", "finance_search",
    "finance_import", "finance_recurring", "finance_subscriptions",
    "finance_send", "finance_confirm_send", "finance_balances",
    "finance_alert", "finance_insights", "finance_goal",
    "finance_digest", "finance_mandate", "finance_trade",
    "finance_status",
)

#: Chat verbs handled by finance/commands.control_* (dispatch lives
#: in the partner runtime — coordinator seam).
CHAT_VERBS: tuple[str, ...] = (
    "/spend", "/budget", "/spending", "/mandate", "/balances",
    "/alert", "/goal", "/insights", "/recurring", "/subscriptions",
    "/trade", "/import",
)

#: Proposed CLI: ``nm ledger <verb>`` (avoids the ``nm finance``
#: bank-linking decoy).  Coordinator wraps run_ledger_cli.
LEDGER_CLI_VERBS: tuple[str, ...] = (
    "status", "log", "income", "summary", "search", "budget",
    "insights", "recurring", "alerts", "goals", "digest", "import",
    "help",
)

_STORE_FILES = (
    "ledger.jsonl", "budgets.json", "alerts.json", "goals.json",
    "mandates.json", "recipients.json", "merchant_memory.json",
    "subscription_usage.json", "subscription_channels.json",
    "subscription_cancels.json", "staged_transfers.jsonl",
    "net_worth.jsonl", "trading_journal.jsonl", "trading_desk.json",
    "trading_system_journal.jsonl",
)


def _settings_of(context: Any, settings: Any) -> Any:
    if settings is not None:
        return settings
    return getattr(context, "settings", None)


def _ledger_section(ledger: Ledger) -> dict[str, Any]:
    txns = ledger.transactions()
    malformed = 0
    lines = 0
    if ledger.path.exists():
        for line in ledger.path.read_text(
                encoding="utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            lines += 1
            try:
                json.loads(line)
            except ValueError:
                malformed += 1
    by_kind: dict[str, int] = {}
    by_category: dict[str, int] = {}
    by_source: dict[str, int] = {}
    for t in txns:
        by_kind[t.kind] = by_kind.get(t.kind, 0) + 1
        by_category[t.category] = by_category.get(t.category, 0) + 1
        by_source[t.source] = by_source.get(t.source, 0) + 1
    return {
        "path": str(ledger.path),
        "exists": ledger.path.exists(),
        "lines": lines,
        "transactions": len(txns),
        "malformed_lines": malformed,
        "total_spent_kobo": sum(t.amount_kobo for t in txns
                                if t.kind == "spend"),
        "total_income_kobo": sum(t.amount_kobo for t in txns
                                 if t.kind == "income"),
        "by_kind": by_kind,
        "by_category": by_category,
        "by_source": by_source,
        # send/guard audit rows are 1-kobo spend rows; they inflate
        # spend totals by 1 kobo each — surfaced, not hidden.
        "transfer_audit_rows": by_category.get("transfer_audit", 0),
        "first_ts": min((t.ts for t in txns), default=None),
        "last_ts": max((t.ts for t in txns), default=None),
    }


def _stores_section(base: Path) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name in _STORE_FILES:
        path = base / name
        out[name] = {
            "path": str(path),
            "exists": path.exists(),
            "bytes": path.stat().st_size if path.exists() else None,
        }
    return out


def _counts_section(settings: Any, ledger: Ledger,
                    budgets: BudgetStore) -> dict[str, Any]:
    counts: dict[str, Any] = {}

    def _count(key: str, fn: Any) -> None:
        try:
            counts[key] = fn()
        except Exception as exc:  # noqa: BLE001 - status never raises
            counts[key] = {"error": str(exc)}

    # The alert registry lives in .alert_store (L4, beside the sibling
    # stores); the evaluation/notification engine stays L5 in .alerts,
    # so the status count reaches the store, not the engine (slice 117).
    from .alert_store import AlertStore
    from .goals import GoalStore
    from .mandate import MandateStore
    from .send import RecipientStore

    _count("budgets_this_month",
           lambda: len(budgets.list_budgets(month_key())))
    _count("budget_statuses",
           lambda: len(budget_status(ledger, budgets, month_key())))
    _count("alerts", lambda: len(AlertStore(settings=settings).list()))
    _count("alerts_enabled",
           lambda: len(AlertStore(settings=settings).list(
               enabled_only=True)))
    _count("goals", lambda: len(GoalStore(settings=settings).list(
        include_done=True)))
    _count("mandates",
           lambda: len(MandateStore(settings=settings).list()))
    _count("mandates_active_owner",
           lambda: len(MandateStore(settings=settings).active("owner")))
    # Count only — recipient bank details never leave the store here.
    _count("recipients",
           lambda: len(RecipientStore(settings=settings).names()))
    return counts


def _jobs_section(scheduler: Any) -> dict[str, Any]:
    if scheduler is None or not hasattr(scheduler, "list_jobs"):
        return {
            "scheduler_handle": False,
            "presence": "unknown — no scheduler handle supplied",
            "expected": [dict(j) for j in EXPECTED_JOBS],
            "note": ("registrars are idempotent by name only: a "
                     "disabled or spec-drifted job counts as present "
                     "and is not repaired"),
        }
    try:
        live = scheduler.list_jobs()
    except Exception as exc:  # noqa: BLE001
        return {"scheduler_handle": True, "presence": "error",
                "error": str(exc),
                "expected": [dict(j) for j in EXPECTED_JOBS]}
    by_name: dict[str, list[dict[str, Any]]] = {}
    for job in live or []:
        if isinstance(job, dict) and job.get("name"):
            by_name.setdefault(str(job["name"]), []).append(job)
    expected = []
    for spec in EXPECTED_JOBS:
        matches = by_name.get(spec["name"], [])
        expected.append({
            **spec,
            "present": bool(matches),
            "copies": len(matches),
            "enabled": [bool(m.get("enabled", True)) for m in matches],
        })
    return {"scheduler_handle": True, "presence": "checked",
            "expected": expected}


def _backends_section(context: Any) -> dict[str, Any]:
    backends: dict[str, Any] = {}

    # Price sources: the market-data layer's own status (no network).
    try:
        # Absolute form on purpose: market_data is pinned L2 in
        # tests/test_layering.py; the relative form is attributed to
        # the L5 integrations package by the layering scan.
        import nomorals.integrations.market_data as market_data

        status = market_data.source_status()
        keyed_env = {
            env: bool(status.get("keyed", {}).get(src))
            for env, src in getattr(market_data, "KEYED_SOURCES",
                                    {}).items()
        }
        backends["price"] = {
            "provider_module": "nomorals.integrations.market_data",
            "keyless_sources": status.get("keyless"),
            "keyed_env_configured": keyed_env,  # env names + bool only
            "probed_live": False,
        }
    except Exception as exc:  # noqa: BLE001
        backends["price"] = {"configured": None,
                             "error": f"source_status unavailable: {exc}"}

    # FX: keyless live fetch with a silent approximate fallback —
    # callers cannot tell live from fallback; say so.
    try:
        from ..integrations import naija_shopping

        backends["fx"] = {
            "provider_module": "nomorals.integrations.naija_shopping",
            "function": "get_fx_rate",
            "keyless": True,
            "approximate_fallback_when_offline": hasattr(
                naija_shopping, "FALLBACK_RATES"),
            "fallback_is_indistinguishable_to_callers": True,
            "probed_live": False,
        }
    except Exception as exc:  # noqa: BLE001
        backends["fx"] = {"configured": None, "error": str(exc)}

    # Money rails live behind the credential vault.  Without a
    # context that can open it, configured-ness is unknown — the
    # connectors are vault-backed, not env-backed.
    rails = ("mono", "binance", "coinbase", "exness", "wise",
             "paystack")
    vault = None
    if context is not None:
        try:
            from ..accounts.vault import open_vault

            vault = open_vault(getattr(context, "db", None),
                               context=context, actor="finance")
        except Exception:  # noqa: BLE001 - locked vault = unknown
            vault = None
    if vault is None:
        backends["rails"] = {
            rail: {"configured": None,
                   "status": "unknown — needs the credential vault"}
            for rail in rails
        }
    else:
        rail_status: dict[str, Any] = {}
        for rail in rails:
            try:
                # Static per-rail import (slice 141): the rail set is
                # fixed, so each connector class is named directly
                # instead of discovered by dir() pattern-matching.
                # A per-rail import failure still reports per-rail
                # instead of failing the whole status read.
                if rail == "mono":
                    from ..connectors.mono import MonoConnector

                    cls = MonoConnector
                elif rail == "binance":
                    from ..connectors.binance import BinanceConnector

                    cls = BinanceConnector
                elif rail == "coinbase":
                    from ..connectors.coinbase import CoinbaseConnector

                    cls = CoinbaseConnector
                elif rail == "exness":
                    from ..connectors.exness import ExnessConnector

                    cls = ExnessConnector
                elif rail == "wise":
                    from ..connectors.wise import WiseConnector

                    cls = WiseConnector
                elif rail == "paystack":
                    from ..connectors.paystack import PaystackConnector

                    cls = PaystackConnector
                else:  # pragma: no cover - rails tuple is fixed above
                    raise ImportError(f"unknown money rail {rail!r}")
                st = cls(vault=vault).status()
                rail_status[rail] = {
                    "configured": bool(getattr(st, "connected", False)),
                    "status": ("connected" if getattr(st, "connected",
                                                      False)
                               else "not_connected"),
                }
            except Exception as exc:  # noqa: BLE001
                rail_status[rail] = {"configured": None,
                                     "status": "error",
                                     "error": str(exc)}
        backends["rails"] = rail_status
    backends["send_execution"] = {
        "rail": "paystack",
        "note": ("send_money stages only; confirm_send executes via "
                 "Paystack after biometric + mandate, fail-closed "
                 "when no connector is configured"),
    }
    backends["bank_auto_import"] = {
        "configured": False,
        "note": ("no Mono/Plaid auto-import writes the ledger yet; "
                 "CSV import (finance_import / /import) is the "
                 "intake path"),
    }
    return backends


def finance_status(context: Any = None, *, settings: Any = None,
                   scheduler: Any = None,
                   include_backends: bool = True) -> dict[str, Any]:
    """Honest standalone status for the whole finance package."""
    settings = _settings_of(context, settings)
    if scheduler is None and context is not None:
        scheduler = (getattr(context, "scheduler", None)
                     or getattr(context, "_scheduler", None))
    ledger_path, budgets_path = finance_paths(settings)
    ledger, budgets = Ledger(ledger_path), BudgetStore(budgets_path)
    base = finance_dir(settings)
    legacy_base = finance_dir(None)
    warnings: list[str] = []
    if base != legacy_base and legacy_base.exists() and any(
            (legacy_base / name).exists() for name in _STORE_FILES):
        warnings.append(
            f"finance data also exists in the legacy default dir "
            f"{legacy_base}; this runtime reads {base} — stores "
            "created before settings-threading may live there")
    ledger_info = _ledger_section(ledger)
    if ledger_info["malformed_lines"]:
        warnings.append(
            f"{ledger_info['malformed_lines']} malformed ledger "
            "line(s) are skipped on read")
    if ledger_info["transfer_audit_rows"]:
        warnings.append(
            f"{ledger_info['transfer_audit_rows']} transfer_audit "
            "row(s) count as 1-kobo spends in totals")
    status: dict[str, Any] = {
        "ok": True,
        "package": "nomorals.finance",
        "checked_at": time.time(),
        "data_dir": str(base),
        "ledger": ledger_info,
        "stores": _stores_section(base),
        "counts": _counts_section(settings, ledger, budgets),
        "jobs": _jobs_section(scheduler),
        "caps": cap_status(),
        "surfaces": {
            "brain_tools": list(BRAIN_TOOLS),
            "chat_verbs": list(CHAT_VERBS),
            "cli_proposal": "nm ledger <verb> (not nm finance — "
                            "that is bank linking)",
            "cli_verbs": list(LEDGER_CLI_VERBS),
        },
        "warnings": warnings,
    }
    if include_backends:
        status["backends"] = _backends_section(context)
    return status


def render_finance_status(status: dict[str, Any]) -> str:
    """Human-readable status (CLI/chat surface)."""
    ledger = status["ledger"]
    lines = [
        "finance — standalone status",
        f"  data dir: {status['data_dir']}",
        f"  ledger: {ledger['transactions']} txn(s), "
        f"spent {format_naira(ledger['total_spent_kobo'])}, "
        f"income {format_naira(ledger['total_income_kobo'])}"
        + (f", {ledger['malformed_lines']} malformed line(s)"
           if ledger["malformed_lines"] else ""),
    ]
    counts = status["counts"]
    lines.append(
        "  counts: " + ", ".join(
            f"{k}={v}" for k, v in counts.items()
            if not isinstance(v, dict)))
    jobs = status["jobs"]
    if jobs.get("scheduler_handle"):
        lines.append("  jobs: " + ", ".join(
            f"{j['name']}={'present' if j['present'] else 'MISSING'}"
            for j in jobs["expected"]))
    else:
        lines.append("  jobs: presence unknown (no scheduler handle); "
                     f"{len(jobs['expected'])} expected")
    backends = status.get("backends") or {}
    price = backends.get("price") or {}
    if price.get("keyless_sources") is not None:
        keyed = price.get("keyed_env_configured") or {}
        lines.append(
            f"  price sources: {len(price['keyless_sources'])} keyless; "
            "keyed env configured: "
            + (", ".join(f"{k}={'yes' if v else 'no'}"
                         for k, v in keyed.items()) or "none"))
    rails = backends.get("rails") or {}
    if rails:
        lines.append("  rails: " + ", ".join(
            f"{name}={info.get('status')}"
            for name, info in rails.items()))
    capped = [knob for knob, info in status["caps"]["caps"].items()
              if not info["unlimited"]]
    lines.append("  caps: " + (", ".join(capped) if capped
                               else "all unlimited (no NM_FINANCE_*_MAX set)"))
    for warning in status.get("warnings") or []:
        lines.append(f"  ! {warning}")
    return "\n".join(lines)


# ── job tick handlers (the scheduler payloads, callable directly) ──

def run_alert_tick(context: Any = None, *, settings: Any = None,
                   notify: Any = None, price_fn: Any = None,
                   fx_fn: Any = None,
                   now: float | None = None) -> dict[str, Any]:
    """One finance-alerts tick (``finance_alert action=check``)."""
    from .alerts import evaluate_alerts

    return evaluate_alerts(
        notify=notify, price_fn=price_fn, fx_fn=fx_fn, now=now,
        settings=_settings_of(context, settings))


def run_digest_tick(context: Any) -> dict[str, Any]:
    """One finance-digest tick (``finance_digest`` tool body)."""
    from .digest import compose_weekly_digest

    return compose_weekly_digest(context)


# ── CLI-ready surface: `nm ledger ...` ─────────────────────────────

def ledger_cli_help() -> str:
    return (
        "nm ledger — naira-first personal finance (the ledger, not "
        "bank linking; that is `nm finance`)\n"
        "  nm ledger status                 honest package status\n"
        "  nm ledger log <amount> [on <category>] [note...]\n"
        "  nm ledger income <amount> [note...]\n"
        "  nm ledger summary [week|month]\n"
        "  nm ledger search <text> [--limit N]   (0 = all matches)\n"
        "  nm ledger budget [list|set <category> <amount>]\n"
        "  nm ledger insights [days]\n"
        "  nm ledger recurring [list|upcoming|sync]\n"
        "  nm ledger alerts [list|check|sync-bills|...]\n"
        "  nm ledger goals [list|add|done|snooze|remove ...]\n"
        "  nm ledger digest                 weekly digest text "
        "(no publish)\n"
        "  nm ledger import <csv path>"
    )


def run_ledger_cli(argv: list[str], context: Any = None, *,
                   settings: Any = None) -> tuple[int, str]:
    """Dispatch one ``nm ledger`` invocation.  Returns (exit, text).

    Pure package surface: the coordinator's CLI wrapper supplies
    argv/settings and prints the text.  Money movement is
    deliberately absent — sends stay on the biometric chat/brain
    path, never a CLI verb.
    """
    from . import commands as chat

    settings = _settings_of(context, settings)
    ctx = context if context is not None else SimpleNamespace(
        settings=settings)
    if getattr(ctx, "settings", None) is None and settings is not None:
        try:
            ctx.settings = settings
        except Exception:  # noqa: BLE001 - frozen context: rebuild
            ctx = SimpleNamespace(settings=settings)
    args = [str(a) for a in (argv or [])]
    verb = args[0].lower() if args else "status"
    tail = " ".join(args[1:])
    if verb in ("help", "--help", "-h"):
        return 0, ledger_cli_help()
    if verb == "status":
        return 0, render_finance_status(
            finance_status(ctx, settings=settings))
    if verb == "log":
        return 0, chat.control_spend(tail, ctx)
    if verb == "income":
        from .ledger import parse_amount

        parts = tail.split(None, 1)
        kobo = parse_amount(parts[0]) if parts else None
        if kobo is None or kobo <= 0:
            return 2, "usage: nm ledger income <amount> [note...]"
        ledger_path, _ = finance_paths(settings)
        txn = Ledger(ledger_path).log(
            kobo, note=parts[1] if len(parts) > 1 else "",
            kind="income", category="income")
        return 0, f"logged income {format_naira(txn.amount_kobo)}"
    if verb == "summary":
        return 0, chat.control_spending(tail, ctx)
    if verb == "search":
        limit = 0
        words: list[str] = []
        i = 0
        rest = args[1:]
        while i < len(rest):
            if rest[i] == "--limit" and i + 1 < len(rest):
                try:
                    limit = int(rest[i + 1])
                except ValueError:
                    return 2, "--limit must be an integer (0 = all)"
                i += 2
            else:
                words.append(rest[i])
                i += 1
        query = " ".join(words).strip()
        if not query:
            return 2, "usage: nm ledger search <text> [--limit N]"
        ledger_path, _ = finance_paths(settings)
        hits = Ledger(ledger_path).search(query, limit=limit)
        if not hits:
            return 0, f"no matches for {query!r}"
        lines = [f"{len(hits)} match(es) for {query!r}:"]
        for t in hits:
            lines.append(
                f"  {t.id} {format_naira(t.amount_kobo)} "
                f"[{t.category}/{t.kind}] {t.note}")
        return 0, "\n".join(lines)
    if verb == "budget":
        return 0, chat.control_budget(tail, ctx)
    if verb == "insights":
        return 0, chat.control_insights(tail, ctx)
    if verb == "recurring":
        return 0, chat.control_recurring(tail, ctx)
    if verb == "alerts":
        return 0, chat.control_alert(tail, ctx)
    if verb == "goals":
        return 0, chat.control_goal(tail, ctx)
    if verb == "digest":
        # Text only: the scheduled digest publishes via Notifier;
        # a CLI read must not double-publish.
        from .budgets import weekly_digest

        ledger_path, budgets_path = finance_paths(settings)
        return 0, weekly_digest(Ledger(ledger_path),
                                BudgetStore(budgets_path))
    if verb == "import":
        return 0, chat.control_import(tail, ctx)
    return 2, f"unknown verb {verb!r}\n{ledger_cli_help()}"
