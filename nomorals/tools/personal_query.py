"""Read-only composition (HTTP + brain + CLI + chat doors) for the health organ + personal finance.

6b scout: health and personal finance had brain tools and chat
doors but no HTTP door (``GET /v1/devon/finance`` is the market
price chain, ``/health`` is the liveness probe). This module is
the one composition the GET doors, the read-only brain
tools and the ``nm personal-health`` / ``nm personal-finance``
CLI doors and the ``/personal_health`` /
``/personal_finance`` chat doors delegate to, so every
door's answers are the organs' own answers by construction.
Chat keeps the owner's write doors unchanged and separate:
``/health`` log/meal/exercise, ``/spend``/``/budget``
logging, ``/finance`` market prices.

Read-only by allowlist, not by denylist: a verb that is not a
named read refuses. Writes (health log/meal/form, finance
log/budget-set/send/trade/mandate-issue, and the sneaky ones --
digest publishes through the Notifier, balances snapshots net
worth, recurring sync_alerts / alert check mutate) refuse
``write_gate``/``spend_gate`` by name and never reach an organ.
Garbage refuses ``bad_input`` before any store is touched,
mirroring the PR #423 input-laundering guards: bool is not an
int, a falsy window never widens, unknown arguments are named.
Paths and symptom text never ride this door: ``path``/``exercise``
are refused outright (photo/video analysis is a POST-shaped,
owner-gated claim of its own).
"""

from __future__ import annotations

import os
from types import SimpleNamespace
from typing import Any

__all__ = ["health_query", "personal_finance_query", "register",
           "HEALTH_READS", "FINANCE_READS"]

HEALTH_READS = (
    "status", "caps", "timeline", "summary", "search", "ask",
    "readiness", "week", "patterns", "costs", "prep", "gate",
    "burnout", "failures", "help",
)
_HEALTH_WRITES = (
    "log", "visited", "exercise", "meal", "form", "gait",
    "proof", "route", "family", "department", "metrics",
    "learning", "qa",
)

FINANCE_READS = (
    "status", "summary", "budgets", "search", "recurring",
    "upcoming", "subscriptions", "insights", "goals", "alerts",
    "mandates", "mandate",
)
_FINANCE_WRITES = (
    "log", "set", "import", "send", "confirm_send", "cancel",
    "add", "remove", "done", "snooze", "sync_alerts",
    "sync_bills", "check", "issue", "revoke", "revoke-all",
    "trade", "unlock", "open", "close", "digest", "balances",
)
_FINANCE_SPEND = ("send", "confirm_send", "trade", "unlock",
                  "open", "close", "issue")


def _bad(detail: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": "bad_input",
            "error": detail}


def _gate(kind: str, action: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": kind,
            "error": f"{action} is not a read; this door is "
                     f"read-only and refuses it by name"}


def _int(value: Any, field: str, *, minimum: int,
         default: int) -> int | dict[str, Any]:
    if value is None:
        return default
    if isinstance(value, bool):
        return _bad(f"{field} must be an integer, got {value!r}")
    if isinstance(value, int) and value >= minimum:
        return value
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        parsed = int(value.strip())
        if parsed >= minimum:
            return parsed
    return _bad(f"{field} must be an integer >= {minimum}, "
                f"got {value!r}")


def _verb(value: Any, reads: tuple[str, ...],
          writes: tuple[str, ...], default: str) -> str | None:
    if not isinstance(value, str):
        return None
    verb = value.strip().lower() or default
    return verb if verb in reads + writes else None


def _health_action() -> Any:
    from nomorals.health.service import health_action
    return health_action


def health_query(action: str = "status", text: str = "",
                 days: Any = None, limit: Any = None,
                 **extra: Any) -> dict[str, Any]:
    """One read over the health organ; identical answers to the
    brain tool / chat door because it is the same engine."""
    if extra:
        return _bad("unknown argument(s): "
                    + ", ".join(sorted(extra)))
    verb = _verb(action, HEALTH_READS, _HEALTH_WRITES, "status")
    if verb is None:
        return _bad(f"unknown health action {action!r}; reads: "
                    + "|".join(HEALTH_READS))
    if verb in _HEALTH_WRITES:
        return _gate("write_gate", verb)
    if not isinstance(text, str):
        return _bad(f"text must be a string, got {text!r}")
    if verb in ("search", "ask") and not text.strip():
        return _bad(f"{verb} needs text")
    parsed_days = _int(days, "days", minimum=0, default=30)
    if isinstance(parsed_days, dict):
        return parsed_days
    parsed_limit = _int(limit, "limit", minimum=0, default=50)
    if isinstance(parsed_limit, dict):
        return parsed_limit
    try:
        out = _health_action()(verb, text=text,
                               days=parsed_days,
                               limit=parsed_limit)
    except Exception as exc:  # organ failure, never fake rows
        return {"ok": False,
                "error_kind": "provider_unavailable",
                "error": f"health organ failed: {exc}"}
    if not isinstance(out, dict):
        return {"ok": False,
                "error_kind": "provider_unavailable",
                "error": "health organ returned no result"}
    return {"action": verb, "source": "health organ", **out}


class _Capture:
    """Registry stand-in that captures the finance brain tools
    so this door calls the exact registered handlers (with
    their PR #423 guards), never a reimplementation."""

    def __init__(self) -> None:
        self.context = None
        self.tools: dict[str, Any] = {}

    def register(self, name: str, **_kw: Any) -> Any:
        def deco(fn: Any) -> Any:
            self.tools[name] = fn
            return fn
        return deco


def _finance_tools() -> dict[str, Any]:
    from nomorals.finance.tools import register
    capture = _Capture()
    register(capture)
    return capture.tools


def _context() -> Any:
    home = os.environ.get("NM_HOME") or os.path.expanduser(
        "~/.nomorals")
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=home))


def personal_finance_query(action: str = "status",
                           period: str = "month",
                           category: str = "", query: str = "",
                           days: Any = None, limit: Any = None,
                           mandate_id: str = "",
                           **extra: Any) -> dict[str, Any]:
    """One read over personal finance (ledger/budgets/goals),
    distinct from the market ``/v1/devon/finance`` price door."""
    if extra:
        return _bad("unknown argument(s): "
                    + ", ".join(sorted(extra)))
    verb = _verb(action, FINANCE_READS, _FINANCE_WRITES, "status")
    if verb is None:
        return _bad(f"unknown personal-finance action "
                    f"{action!r}; reads: "
                    + "|".join(FINANCE_READS))
    if verb in _FINANCE_WRITES:
        kind = ("spend_gate" if verb in _FINANCE_SPEND
                else "write_gate")
        return _gate(kind, verb)
    for field, value in (("period", period),
                         ("category", category),
                         ("query", query),
                         ("mandate_id", mandate_id)):
        if not isinstance(value, str):
            return _bad(f"{field} must be a string, "
                        f"got {value!r}")
    if verb == "search" and not query.strip():
        return _bad("search needs query")
    if verb == "mandate" and not mandate_id.strip():
        return _bad("mandate needs mandate_id")
    parsed_days = _int(days, "days", minimum=1, default=30)
    if isinstance(parsed_days, dict):
        return parsed_days
    parsed_limit = _int(limit, "limit", minimum=0, default=20)
    if isinstance(parsed_limit, dict):
        return parsed_limit
    calls: dict[str, tuple[str, dict[str, Any]]] = {
        "status": ("finance_status", {}),
        "summary": ("finance_summary",
                    {"period": period, "category": category}),
        "budgets": ("finance_budget", {"action": "list"}),
        "search": ("finance_search",
                   {"query": query, "limit": parsed_limit}),
        "recurring": ("finance_recurring",
                      {"action": "list", "days": parsed_days}),
        "upcoming": ("finance_recurring",
                     {"action": "upcoming",
                      "days": parsed_days}),
        "subscriptions": ("finance_subscriptions",
                          {"action": "list",
                           "days": parsed_days}),
        "insights": ("finance_insights",
                     {"days": parsed_days}),
        "goals": ("finance_goal", {"action": "list"}),
        "alerts": ("finance_alert", {"action": "list"}),
        "mandates": ("finance_mandate", {"action": "list"}),
        "mandate": ("finance_mandate",
                    {"action": "describe",
                     "mandate_id": mandate_id}),
    }
    name, kwargs = calls[verb]
    try:
        out = _finance_tools()[name](context=_context(), **kwargs)
    except Exception as exc:
        return {"ok": False,
                "error_kind": "provider_unavailable",
                "error": f"personal finance failed: {exc}"}
    if not isinstance(out, dict):
        return {"ok": False,
                "error_kind": "provider_unavailable",
                "error": "personal finance returned no result"}
    if not out.get("ok"):
        kind = ("bad_input" if out.get("error") == "bad_input"
                else "provider_unavailable")
        detail = out.get("detail") or out.get("error") \
            or "personal finance failed"
        return {"ok": False, "error_kind": kind,
                "error": str(detail)}
    return {"action": verb, "source": "personal finance ledger",
            **out}


def register(registry: Any) -> None:
    """Brain doors: read-only ``personal_health`` +
    ``personal_finance`` over the same composition the HTTP
    doors delegate to (identical answers by construction).

    Capabilities are the narrow personal rungs, never a broad
    read: ``health.read`` (owner/orchestrator enumerated grant
    only — ``db.read`` would widen the owner's health timeline
    to readonly/critic/research presets that cannot call the
    existing ``health`` tool) and ``finance`` (the exact rung
    every registered finance tool already sits on).  There is
    no audience field in the registry; visibility rides the
    capability grant.  Write/spend-shaped actions stay on
    these rungs so the composition's ``write_gate`` /
    ``spend_gate`` refusal surfaces identically instead of a
    capability denial masking it — no write path exists here,
    and ``path``/``exercise`` are never brain-suppliable on
    this door (photo/video analysis stays on the existing
    ``health`` tool / its own owner-gated claim).
    """
    from ..core.policy import Capability

    @registry.register(
        "personal_health",
        description=(
            "Owner's health organ, read-only (tracking/coaching "
            "only, never diagnosis or prescription; distinct "
            "from the /health liveness probe). Plain words: "
            "'how is my health this week', 'my readiness', "
            "'search my health timeline for sleep', 'my "
            "recovery gate'. Actions: " + "|".join(HEALTH_READS)
            + " (status default; search/ask need text; days "
            "window, 0 = all; limit rows, 0 = all). Writes "
            "(log/meal/form/route/visited/exercise/gait/proof) "
            "refuse write_gate: logging stays on the health "
            "tool and chat door. path/exercise are refused "
            "outright on this door."
        ),
        capability=Capability.HEALTH_READ,
        needs_brain=False,
        read_only=True,
        annotations={"idempotent": True, "open_world": False},
        metadata={"graph": {"outputs": "health.record",
                            "cost": "local",
                            "latency": "local"},
                  "schema_handler": {"opaque_reason": "unknown-argument rejection only: extra keys are refused by name, never consumed or forwarded"}},
        parameters={
            "action": "str — " + "|".join(HEALTH_READS)
                      + " (default status); log|meal|form|route "
                      "refuse write_gate",
            "text": "str — search query or ask question",
            "days": "int — window days (default 30, 0 = all)",
            "limit": "int — max rows (default 50, 0 = all)",
        },
        examples=["how is my health this week",
                  "what is my readiness",
                  "search my health timeline for sleep",
                  "show my recovery gate"],
    )
    def personal_health_tool(
            action: str = "status", text: Any = None,
            days: Any = None, limit: Any = None,
            **unknown: Any) -> dict[str, Any]:
        if unknown:
            return _bad("unknown argument(s): "
                        + ", ".join(sorted(unknown)))
        kw = {k: v for k, v in (("text", text), ("days", days),
                                ("limit", limit))
              if v is not None}
        return health_query(action, **kw)

    @registry.register(
        "personal_finance",
        description=(
            "Owner's personal finance (ledger/budgets/goals/"
            "mandates), read-only; distinct from market prices. "
            "Plain words: 'how much did I spend this month', "
            "'show my budgets', 'search my spending for fuel', "
            "'what subscriptions renew soon', 'my savings "
            "goals'. Actions: " + "|".join(FINANCE_READS)
            + " (status default; search needs query, mandate "
            "needs mandate_id; period/category narrow summary; "
            "days window >= 1; limit rows). Writes (log/set/"
            "import/cancel/check/digest/balances) refuse "
            "write_gate and send/trade/unlock/issue refuse "
            "spend_gate: money movement stays behind the "
            "finance gate + confirm claim."
        ),
        capability=Capability.FINANCE,
        needs_brain=False,
        read_only=True,
        annotations={"idempotent": True, "open_world": False},
        metadata={"graph": {"outputs": "finance.record",
                            "cost": "local",
                            "latency": "local"},
                  "schema_handler": {"opaque_reason": "unknown-argument rejection only: extra keys are refused by name, never consumed or forwarded"}},
        parameters={
            "action": "str — " + "|".join(FINANCE_READS)
                      + " (default status); log|set|digest "
                      "refuse write_gate, send|trade|unlock "
                      "refuse spend_gate",
            "period": "str — summary period (default month)",
            "category": "str — summary category filter",
            "query": "str — search text (search only)",
            "days": "int — window days >= 1 (default 30)",
            "limit": "int — max rows (default 20, 0 = all)",
            "mandate_id": "str — mandate id (mandate only)",
        },
        examples=["how much did I spend this month",
                  "show my budgets",
                  "search my spending for fuel",
                  "what subscriptions renew soon"],
    )
    def personal_finance_tool(
            action: str = "status", period: Any = None,
            category: Any = None, query: Any = None,
            days: Any = None, limit: Any = None,
            mandate_id: Any = None,
            **unknown: Any) -> dict[str, Any]:
        if unknown:
            return _bad("unknown argument(s): "
                        + ", ".join(sorted(unknown)))
        kw = {k: v for k, v in (
            ("period", period), ("category", category),
            ("query", query), ("days", days),
            ("limit", limit), ("mandate_id", mandate_id))
            if v is not None}
        return personal_finance_query(action, **kw)
