"""``nm errors`` — the error ledger from the console.

The console twin of ``/errors``: the same incident journal,
learned-fix KB and budget policy the chat surface reads, printed
from the same code (``core/error_surface.py``) so the two never
diverge.

``nm errors`` — summary (health, top failures, groups, budgets)
``nm errors list [subsystem] [n] [--json]`` — newest incidents
``nm errors top [n] [--json]`` — top failures + top learned groups
``nm errors budgets [--json]`` — budget status + freeze/warn policy
``nm errors diagnose [text...]`` — diagnose pasted error text
  (or stdin when no text is given: ``pbpaste | nm errors diagnose``)
``nm errors diagnose last`` — diagnose the newest incident
``nm errors ack <fingerprint-prefix>`` — operator has seen it
``nm errors resolve <fingerprint-prefix>`` — the fix landed
"""

from __future__ import annotations

__all__ = [
    "_cmd_errors",
]

import sys
from typing import Any

from ..emit import _emit

_USAGE = ("nm errors [summary]\n"
          "nm errors list [subsystem] [n] [--json]\n"
          "nm errors top [n] [--json]\n"
          "nm errors budgets [--json]\n"
          "nm errors diagnose [text...] | diagnose last\n"
          "nm errors ack <fingerprint-prefix>\n"
          "nm errors resolve <fingerprint-prefix>")


def _error_system(context: Any) -> Any | None:
    """The live ErrorSystem: the context's, else the module-level
    one, else built from the CLI settings (persistent journal at
    <home>/data/error_journal.db — the same journal the bot uses)."""
    es = getattr(context, "error_system", None)
    if es is not None:
        return es
    try:
        from ...core.error_system import get_error_system

        es = get_error_system()
        if es is not None:
            return es
    except Exception:  # noqa: BLE001
        pass
    settings = getattr(context, "settings", None)
    if settings is None:
        return None
    try:
        from ...core.error_system import build_error_system

        return build_error_system(settings)
    except Exception:  # noqa: BLE001
        return None


def _words(args: Any) -> list[str]:
    return [str(w) for w in (getattr(args, "errors_rest", None) or [])]


def _cmd_errors(args: Any, context: Any) -> int:
    """``nm errors ...`` — see the module docstring. Never raises."""
    from ...core.error_surface import (
        diagnose_last,
        diagnose_text,
        errors_ack,
        errors_budgets,
        errors_list,
        errors_resolve,
        errors_summary,
        errors_top,
    )

    action = (getattr(args, "errors_action", None) or "summary").strip().lower()
    rest = _words(args)
    es = _error_system(context)
    if es is None:
        print("error system unavailable (no settings, no live system)",
              file=sys.stderr)
        return 1

    if action == "summary":
        try:
            _emit(args, es.health(), errors_summary(es))
        except Exception as exc:  # noqa: BLE001
            print(f"health unavailable: {exc}", file=sys.stderr)
            return 1
        return 0

    if action == "list":
        sub: str | None = None
        n = 10
        if rest:
            if rest[0].isdigit():
                n = int(rest[0])
            else:
                sub = rest[0]
                if len(rest) > 1 and rest[1].isdigit():
                    n = int(rest[1])
        try:
            rows = es.journal.recent_incidents(sub, limit=n)
        except Exception as exc:  # noqa: BLE001
            print(f"incident list unavailable: {exc}", file=sys.stderr)
            return 1
        _emit(args, rows, errors_list(es, subsystem=sub, limit=n))
        return 0

    if action == "top":
        n = 10
        if rest and rest[0].isdigit():
            n = int(rest[0])
        try:
            payload = {
                "top_failing_24h": es.journal.top_failing(
                    window_s=86400, limit=n),
                "top_groups": es.health().get("top_error_groups", []),
            }
        except Exception as exc:  # noqa: BLE001
            print(f"top list unavailable: {exc}", file=sys.stderr)
            return 1
        _emit(args, payload, errors_top(es, limit=n))
        return 0

    if action == "budgets":
        try:
            payload = {
                "budgets": es.budgets.status_all(),
                "policy": {s: {"action": a, "detail": m}
                           for s, (a, m)
                           in es.budgets.policy_actions().items()},
                "frozen": sorted(getattr(es, "_frozen", set()) or set()),
            }
        except Exception as exc:  # noqa: BLE001
            print(f"budget status unavailable: {exc}", file=sys.stderr)
            return 1
        _emit(args, payload, errors_budgets(es))
        return 0

    if action == "diagnose":
        if rest and rest[0].lower() == "last":
            out = diagnose_last(es)
            _emit(args, {"diagnosis": out}, out)
            return 0
        text = " ".join(rest)
        if not text and not sys.stdin.isatty():
            text = sys.stdin.read()
        out = diagnose_text(text)
        _emit(args, {"diagnosis": out}, out)
        return 0

    if action == "ack":
        out = errors_ack(rest[0] if rest else "")
        _emit(args, {"result": out}, out)
        return 0

    if action == "resolve":
        out = errors_resolve(rest[0] if rest else "")
        _emit(args, {"result": out}, out)
        return 0

    print(_USAGE, file=sys.stderr)
    return 2
