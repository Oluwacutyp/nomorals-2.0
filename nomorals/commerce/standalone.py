"""Standalone status + tool surface for the commerce package.

Census #14: commerce had chat verbs (``/store …``), brain tools
(``nomorals/tools/commerce.py``) and scheduled ticks (dunning, price
history) but no CLI and no single honest answer to "what is actually
configured and working here?". This module is that answer, plus the
package-internal tool dispatch the coordinator can register:

* :func:`status` — dict: payment providers configured or not (env key
  *names* only, never values) with the named fix, provisioned stores,
  durable-store / cart-recovery / price-history state, dunning state,
  and every effective cap from :mod:`.limits`.
* :func:`format_status` — the same as chat/CLI text.
* :func:`run_tool_action` + :data:`TOOL_ACTIONS` — brain-tool actions
  implemented inside the package (status, cart funnel/expire,
  dunning tick) for registration in ``nomorals/tools/commerce.py``.
* ``python -m nomorals.commerce.standalone [status|json] [--home DIR]``
  — the CLI entry the coordinator can wire into cmdline.

Status never creates files and never invents a backend: a missing
store/db/key is reported as missing with the exact fix.
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any

from ..core.paths import nm_home
from . import limits
from .payments import PROVIDERS
from .store import CommerceStore, default_commerce_path

__all__ = ["status", "format_status", "run_tool_action", "TOOL_ACTIONS",
           "main"]

#: Brain-tool actions this package implements itself. The coordinator
#: registers these in nomorals/tools/commerce.py (shared seam).
TOOL_ACTIONS: tuple[str, ...] = (
    "status", "cart_stats", "cart_funnel", "cart_expire", "dunning_tick",
)


def _home(home: Path | str | None) -> Path:
    return Path(home).expanduser() if home else nm_home()


def _sqlite_counts(path: Path, tables: dict[str, str]) -> dict[str, Any] | None:
    """Row counts per table, read-only. None when the db doesn't exist."""
    if not path.exists():
        return None
    out: dict[str, Any] = {}
    try:
        # Hardened read-only probe (busy_timeout, quoted URI, sees WAL).
        from ..storage.db import connect_hardened

        conn = connect_hardened(path, readonly=True, immutable=False)
        try:
            for label, query in tables.items():
                try:
                    out[label] = conn.execute(query).fetchone()[0]
                except sqlite3.Error:
                    out[label] = None
        finally:
            conn.close()
    except sqlite3.Error:
        return {"error": "unreadable sqlite db"}
    return out


def status(home: Path | str | None = None, *,
           environ: Any = None, now: float | None = None) -> dict[str, Any]:
    """Honest commerce status. Env key names only — never values."""
    env = os.environ if environ is None else environ
    root = _home(home)
    moment = time.time() if now is None else now

    providers = []
    for provider in PROVIDERS.values():
        configured = bool(str(env.get(provider.env_key, "") or "").strip())
        providers.append({
            "provider": provider.name.lower(),
            "env_key": provider.env_key,
            "configured": configured,
            "fix": ("" if configured else
                    f"set {provider.env_key} (or pass keys= to "
                    "PaymentGateway) to enable live charges/refunds"),
        })

    # Provisioned stores (Medusa/WooCommerce registry).
    stores_db = root / "commerce" / "stores.db"
    store_counts = _sqlite_counts(stores_db, {
        "total": "SELECT COUNT(*) FROM stores",
        "ready": "SELECT COUNT(*) FROM stores WHERE status='ready'",
        "failed": "SELECT COUNT(*) FROM stores WHERE status='failed'",
    })
    stores = {
        "registry": str(stores_db),
        "exists": stores_db.exists(),
        "counts": store_counts,
        "fix": ("" if store_counts and store_counts.get("ready") else
                "no ready store — provision one: /store provision "
                "(Medusa backend reachable) or WooCommerce with "
                "consumer key/secret vault refs"),
    }

    # Durable commerce store (payments/invoices/subscriptions/...).
    commerce_path = default_commerce_path(root)
    durable: dict[str, Any] = {"path": str(commerce_path),
                               "exists": commerce_path.exists()}
    dunning: dict[str, Any] = {"due": 0, "past_due": 0, "active": 0,
                               "journal_rows": 0}
    if commerce_path.exists():
        try:
            store = CommerceStore(commerce_path)
            gw = store.gateway(now=lambda: moment)
            durable.update({
                "products": len(store.catalog()),
                "payments": len(gw.payments),
                "invoices": len(gw.invoices),
                "subscriptions": len(gw.subscriptions),
                "disputes": len(gw.disputes),
                "tickets": len(store.inbox().tickets),
                "shipments": len(store.list_shipments()),
            })
            dunning.update({
                "due": len(gw.dunning_due()),
                "past_due": sum(1 for s in gw.subscriptions
                                if s.status == "past_due"),
                "active": sum(1 for s in gw.subscriptions
                              if s.status == "active"),
                "journal_rows": len(store.list_dunning_attempts(limit=0)),
                "job": "daily 09:00 (__dunning_tick__)",
            })
        except Exception as exc:  # noqa: BLE001 — status never raises
            durable["error"] = f"{type(exc).__name__}: {exc}"
    else:
        durable["fix"] = ("no commerce.json yet — it is created by the "
                          "first /store products|pay|invoice|… verb")

    cart_db = root / "commerce" / "cart_recovery.db"
    cart_counts = _sqlite_counts(cart_db, {
        "carts": "SELECT COUNT(*) FROM carts",
        "abandoned": ("SELECT COUNT(*) FROM carts "
                      "WHERE status='abandoned'"),
        "recovered": ("SELECT COUNT(*) FROM carts "
                      "WHERE status='recovered'"),
        "steps_pending": ("SELECT COUNT(*) FROM cart_steps "
                          "WHERE status='pending'"),
        "steps_sent": ("SELECT COUNT(*) FROM cart_steps "
                       "WHERE status='sent'"),
        "steps_failed": ("SELECT COUNT(*) FROM cart_steps "
                         "WHERE status='failed'"),
    })
    cart = {
        "db": str(cart_db),
        "exists": cart_db.exists(),
        "counts": cart_counts,
        "max_messages": limits.cart_max_messages(),
        "max_retries": limits.cart_max_retries(),
        "fix": ("" if cart_db.exists() else
                "no cart-recovery db yet — created on first cart "
                "webhook (opted-in carts only)"),
    }

    price_db = root / "commerce" / "price_history.db"
    price_counts = _sqlite_counts(price_db, {
        "watches": "SELECT COUNT(*) FROM price_watches",
        "points": "SELECT COUNT(*) FROM price_points",
    })
    price_history = {
        "db": str(price_db),
        "exists": price_db.exists(),
        "counts": price_counts,
        "job": "daily 07:00 (price history tick)",
        "fix": ("" if price_db.exists() else
                "no price-history db yet — created by the first "
                "price-watch request"),
    }

    any_provider = any(p["configured"] for p in providers)
    return {
        "ok": True,
        "home": str(root),
        "providers": providers,
        "any_provider_configured": any_provider,
        "live_charges_possible": any_provider,
        "stores": stores,
        "durable_store": durable,
        "dunning": dunning,
        "cart_recovery": cart,
        "price_history": price_history,
        "caps": limits.effective_caps(),
        "surfaces": {
            "chat": "/store <verb> (commerce.commands.COMMERCE_VERBS)",
            "brain_tool": "nomorals/tools/commerce.py (commerce)",
            "cli": "python -m nomorals.commerce.standalone status",
            "jobs": ["__dunning_tick__ daily 09:00",
                     "price history tick daily 07:00"],
        },
    }


def _cap_text(value: Any) -> str:
    return "unlimited" if value is None else str(value)


def format_status(report: dict[str, Any] | None = None, *,
                  home: Path | str | None = None) -> str:
    """Chat/CLI rendering of :func:`status`."""
    r = report if report is not None else status(home)
    lines = ["🛍️ commerce status"]
    lines.append("payment providers:")
    for p in r["providers"]:
        mark = "✅ configured" if p["configured"] else "❌ not configured"
        lines.append(f"• {p['provider']} ({p['env_key']}): {mark}"
                     + (f" — fix: {p['fix']}" if p["fix"] else ""))
    if not r["any_provider_configured"]:
        lines.append("⚠️ no provider key set — live charges/refunds "
                     "refuse honestly; records/quotes still work.")
    stores = r["stores"]
    lines.append(f"stores: {stores['counts'] or 'none provisioned'}"
                 + (f" — fix: {stores['fix']}" if stores["fix"] else ""))
    durable = r["durable_store"]
    if durable.get("error"):
        lines.append(f"durable store: ⚠️ {durable['error']}")
    elif durable["exists"]:
        lines.append(
            "durable store: "
            + ", ".join(f"{k}={durable[k]}" for k in
                        ("products", "payments", "invoices",
                         "subscriptions", "disputes", "tickets",
                         "shipments") if k in durable))
    else:
        lines.append(f"durable store: not created — {durable['fix']}")
    d = r["dunning"]
    lines.append(f"dunning: {d['due']} due, {d['past_due']} past_due, "
                 f"{d['active']} active, {d['journal_rows']} journal "
                 f"row(s); job {d['job'] if 'job' in d else 'daily 09:00'}")
    cart = r["cart_recovery"]
    lines.append(
        f"cart recovery: {cart['counts'] or 'no db yet'}; "
        f"max_messages={_cap_text(cart['max_messages'])}, "
        f"max_retries={_cap_text(cart['max_retries'])}"
        + (f" — {cart['fix']}" if cart["fix"] else ""))
    ph = r["price_history"]
    lines.append(f"price history: {ph['counts'] or 'no db yet'}; "
                 f"job {ph['job']}"
                 + (f" — {ph['fix']}" if ph["fix"] else ""))
    lines.append("caps (NM_COMMERCE_*; 0=unlimited):")
    for name, value in r["caps"].items():
        lines.append(f"• {name}={_cap_text(value)}")
    return "\n".join(lines)


def run_tool_action(action: str, *, home: Path | str | None = None,
                    **kwargs: Any) -> dict[str, Any]:
    """Package-internal brain-tool dispatch (see TOOL_ACTIONS)."""
    action = (action or "").strip().lower()
    root = _home(home)
    if action == "status":
        report = status(root)
        return {"ok": True, "status": report,
                "report": format_status(report)}
    if action in ("cart_stats", "cart_funnel", "cart_expire"):
        from .cart_recovery import CartRecovery

        db_path = str(kwargs.get("db_path") or
                      root / "commerce" / "cart_recovery.db")
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        recovery = CartRecovery(db_path=db_path)
        if action == "cart_stats":
            return {"ok": True, "stats": recovery.stats(),
                    "report": recovery.weekly_report()}
        if action == "cart_funnel":
            days = float(kwargs.get("days") or 7.0)
            return {"ok": True, "report": recovery.funnel_report(days)}
        expired = recovery.expire_dead_carts(
            grace_days=kwargs.get("grace_days"))
        return {"ok": True, "expired": expired}
    if action == "dunning_tick":
        from .dunning import run_dunning_tick_once

        class _Ctx:
            class settings:  # noqa: N801 — duck-typed context seam
                home = str(root)

            extras: dict[str, Any] = {}

        return run_dunning_tick_once(
            _Ctx(), http=kwargs.get("http"), now=kwargs.get("now"))
    return {"ok": False,
            "error": f"unknown commerce action {action!r} — "
                     f"known: {list(TOOL_ACTIONS)}"}


def main(argv: list[str] | None = None) -> int:
    """CLI: ``status`` (text, default) | ``json``; ``--home DIR``."""
    args = list(sys.argv[1:] if argv is None else argv)
    home: str | None = None
    if "--home" in args:
        idx = args.index("--home")
        home = args[idx + 1] if idx + 1 < len(args) else None
        args = args[:idx] + args[idx + 2:]
    verb = args[0].lower() if args else "status"
    if verb == "json":
        print(json.dumps(status(home), indent=2, default=str))
        return 0
    if verb in ("status", "report"):
        print(format_status(home=home))
        return 0
    print("usage: python -m nomorals.commerce.standalone "
          "[status|json] [--home DIR]")
    return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
