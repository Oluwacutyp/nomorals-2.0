"""``nm personal-health`` / ``nm personal-finance`` — read-only
console doors for the health organ + personal finance.

The CLI door for the composition in
``nomorals.tools.personal_query``, answering identically to the
HTTP doors (``GET /v1/devon/health`` /
``GET /v1/devon/personal-finance``, #442) and the read-only
brain tools (``personal_health`` / ``personal_finance``, #483)
by construction — this module only parses console words and
renders; every honesty rule lives in the composition:

    nm personal-health [status]
    nm personal-health summary|readiness|week|patterns|costs|
        gate|burnout|failures|caps|help [--days N] [--limit N]
    nm personal-health search|ask|prep <words...>
    nm personal-health log|meal|form|route ...  (write_gate)

    nm personal-finance [status]
    nm personal-finance summary [--period P] [--category C]
    nm personal-finance budgets|goals|alerts|mandates
    nm personal-finance recurring|upcoming|subscriptions|
        insights [--days N]
    nm personal-finance search <words...> [--limit N]
    nm personal-finance mandate <id>
    nm personal-finance log|set|digest ...     (write_gate)
    nm personal-finance send|trade|unlock ...  (spend_gate)

Distinct from ``nm health`` (the write-capable health console:
log/meal/form with photo paths) and ``nm finance`` (bank
account linking) and market prices — these doors are reads
only, ``path``/``exercise`` never ride them, and a write/spend
verb refuses by name before any store is touched.  Tracking /
coaching only, never diagnosis.

Exit codes mirror the cmdline contract: 0 ok, 1 command failed
(write/spend gate, provider unavailable), 2 usage (unknown
action, extra words, garbage days/limit, composition
``bad_input``).  ``--json`` prints the composition payload
verbatim on success and failure alike; the exit code carries
the verdict.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from typing import Any

__all__ = ["_cmd_personal_health", "_cmd_personal_finance"]

_HEALTH_USAGE = (
    "usage: nm personal-health [status] [--json]\n"
    "       nm personal-health summary|timeline|readiness|week|"
    "patterns|costs|gate|burnout|failures|caps|help "
    "[--days N] [--limit N] [--json]\n"
    "       nm personal-health search|ask|prep <words...> "
    "[--days N] [--limit N] [--json]\n"
    "       nm personal-health log|meal|form|route ... "
    "(refuses write gate — read-only; logging is nm health)")
_FINANCE_USAGE = (
    "usage: nm personal-finance [status] [--json]\n"
    "       nm personal-finance summary [--period P] "
    "[--category C] [--json]\n"
    "       nm personal-finance budgets|goals|alerts|mandates "
    "[--json]\n"
    "       nm personal-finance recurring|upcoming|"
    "subscriptions|insights [--days N] [--json]\n"
    "       nm personal-finance search <words...> "
    "[--limit N] [--json]\n"
    "       nm personal-finance mandate <id> [--json]\n"
    "       nm personal-finance log|set|digest ... (write gate) "
    "| send|trade|unlock ... (spend gate)")
# Mirrors of the composition's verb tables: write/spend verbs
# route INTO the composition so its gate refusal surfaces
# identically on every door; anything else unknown is usage.
_HEALTH_READS = (
    "status", "caps", "timeline", "summary", "search", "ask",
    "readiness", "week", "patterns", "costs", "prep", "gate",
    "burnout", "failures", "help")
_HEALTH_WRITES = (
    "log", "visited", "exercise", "meal", "form", "gait",
    "proof", "route", "family", "department", "metrics",
    "learning", "qa")
_HEALTH_TEXT = ("search", "ask", "prep")
_FINANCE_READS = (
    "status", "summary", "budgets", "search", "recurring",
    "upcoming", "subscriptions", "insights", "goals",
    "alerts", "mandates", "mandate")
_FINANCE_WRITES = (
    "log", "set", "import", "send", "confirm_send", "cancel",
    "add", "remove", "done", "snooze", "sync_alerts",
    "sync_bills", "check", "issue", "revoke", "revoke-all",
    "trade", "unlock", "open", "close", "digest", "balances")
_INT = re.compile(r"^-?\d+$")


def _usage_error(message: str) -> int:
    print(message, file=sys.stderr)
    return 2


def _parse_int(label: str, raw: Any) -> int | None:
    """Strict console integer, or None when garbage.

    ``--days 1.5`` / ``--days true`` refuse named here instead
    of argparse laundering or a traceback; range refusal stays
    the composition's ``bad_input`` so every door agrees.
    """
    if raw is None:
        return None
    if isinstance(raw, bool) or not _INT.match(str(raw).strip()):
        raise ValueError(f"--{label} must be an integer, "
                         f"got {raw!r}")
    return int(str(raw).strip())


def _render(payload: dict[str, Any], as_json: bool) -> int:
    if as_json:
        print(json.dumps(payload, indent=2, default=str))
    elif payload.get("ok"):
        text = payload.get("text")
        print(text if isinstance(text, str) and text
              else json.dumps(payload, indent=2, default=str))
    else:
        print(payload.get("error")
              or payload.get("text")
              or "command failed", file=sys.stderr)
    if payload.get("ok"):
        return 0
    if payload.get("error_kind") == "bad_input":
        return 2
    return 1


def _words(args: argparse.Namespace, attr: str) -> list[str] | None:
    rest = list(getattr(args, attr, None) or [])
    if not all(isinstance(token, str) for token in rest):
        return None
    return rest


def _cmd_personal_health(args: argparse.Namespace,
                         context: Any = None) -> int:
    """``nm personal-health [action] [words...] [--days N]``."""
    from ...tools.personal_query import health_query

    raw = getattr(args, "personal_health_action", None) or "status"
    if not isinstance(raw, str):
        return _usage_error(_HEALTH_USAGE)
    action = raw.strip().lower() or "status"
    rest = _words(args, "personal_health_rest")
    if rest is None:
        return _usage_error(_HEALTH_USAGE)
    if action not in _HEALTH_READS + _HEALTH_WRITES:
        return _usage_error(
            f"unknown personal-health action {action!r} — "
            + " | ".join(_HEALTH_READS) + "\n" + _HEALTH_USAGE)
    try:
        days = _parse_int("days", getattr(args, "days", None))
        limit = _parse_int("limit", getattr(args, "limit", None))
    except ValueError as exc:
        return _usage_error(str(exc))
    if action == "status" and (
            rest or days is not None or limit is not None):
        return _usage_error(_HEALTH_USAGE)
    if rest and action not in _HEALTH_TEXT + _HEALTH_WRITES:
        return _usage_error(_HEALTH_USAGE)
    kw: dict[str, Any] = {}
    if rest:
        kw["text"] = " ".join(rest)
    if days is not None:
        kw["days"] = days
    if limit is not None:
        kw["limit"] = limit
    try:
        payload = health_query(action, **kw)
    except Exception:  # noqa: BLE001 - console never tracebacks
        print("personal-health unavailable", file=sys.stderr)
        return 1
    return _render(payload, bool(getattr(args, "json", False)))


def _cmd_personal_finance(args: argparse.Namespace,
                          context: Any = None) -> int:
    """``nm personal-finance [action] [words...] [--days N]``."""
    from ...tools.personal_query import personal_finance_query

    raw = getattr(args, "personal_finance_action", None) \
        or "status"
    if not isinstance(raw, str):
        return _usage_error(_FINANCE_USAGE)
    action = raw.strip().lower() or "status"
    rest = _words(args, "personal_finance_rest")
    if rest is None:
        return _usage_error(_FINANCE_USAGE)
    if action not in _FINANCE_READS + _FINANCE_WRITES:
        return _usage_error(
            f"unknown personal-finance action {action!r} — "
            + " | ".join(_FINANCE_READS) + "\n" + _FINANCE_USAGE)
    period = getattr(args, "period", None)
    category = getattr(args, "category", None)
    query = getattr(args, "query", None)
    mandate_id = getattr(args, "mandate_id", None)
    for label, value in (("period", period),
                         ("category", category),
                         ("query", query),
                         ("mandate-id", mandate_id)):
        if value is not None and not isinstance(value, str):
            return _usage_error(f"--{label} must be a string")
    try:
        days = _parse_int("days", getattr(args, "days", None))
        limit = _parse_int("limit", getattr(args, "limit", None))
    except ValueError as exc:
        return _usage_error(str(exc))
    provided = [period, category, query, mandate_id]
    if action == "status" and (
            rest or any(v is not None for v in provided)
            or days is not None or limit is not None):
        return _usage_error(_FINANCE_USAGE)
    kw: dict[str, Any] = {}
    if action == "search":
        if rest and query is not None:
            return _usage_error(_FINANCE_USAGE)
        if rest:
            kw["query"] = " ".join(rest)
    elif action == "mandate":
        if rest and mandate_id is not None:
            return _usage_error(_FINANCE_USAGE)
        if len(rest) > 1:
            return _usage_error(_FINANCE_USAGE)
        if rest:
            kw["mandate_id"] = rest[0]
    elif rest and action not in _FINANCE_WRITES:
        return _usage_error(_FINANCE_USAGE)
    for key, value in (("period", period),
                       ("category", category),
                       ("query", query),
                       ("mandate_id", mandate_id),
                       ("days", days), ("limit", limit)):
        if value is not None and key not in kw:
            kw[key] = value
    try:
        payload = personal_finance_query(action, **kw)
    except Exception:  # noqa: BLE001 - console never tracebacks
        print("personal-finance unavailable", file=sys.stderr)
        return 1
    return _render(payload, bool(getattr(args, "json", False)))
