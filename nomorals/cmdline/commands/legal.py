"""``nm legal`` — CLI front door over nomorals.legal (Tier 0 wiring).

Delegates to :func:`nomorals.legal.chat.control_legal_full` — the same
control the chat /legal command uses — so CLI and chat stay in sync.
Every legal output carries the "not legal advice" disclaimer (each
legal module attaches it; the router adds it to its own outputs).
"""

from __future__ import annotations

__all__ = [
    "_cmd_legal",
]

import sys
from typing import Any


def _cmd_legal(args: Any, context: Any) -> int:
    """Route ``nm legal <subcommand> ...``."""
    words = list(getattr(args, "task", None) or [])
    if not words:
        print("usage: nm legal contract review [tenancy|employment|freelance] <paste contract text>\n"
              "       nm legal portfolio — obligation tracker (renewals, notice deadlines, SLA)\n"
              "       nm legal regulatory regulators | add <REG> [topics] | list | check | calendar\n"
              "       nm legal aid [en|pcm|yo|ha|ig] <question> — plain-language aid\n"
              "       nm legal research <question> — grounded research with citations\n"
              "       nm legal citations — why information-only (precedent citations)\n"
              "       nm legal status — live counts, daily jobs, failures\n"
              "       nm legal caps — every NM_LEGAL_* limit (0 = unlimited)\n"
              "       nm legal [en|pcm|yo|ha|ig] <question> — ask directly (aid)",
              file=sys.stderr)
        return 2
    action = words[0].strip().lower().replace("-", "_")
    from ...legal.query import LEGAL_QUERY_ACTIONS, legal_query
    if action in LEGAL_QUERY_ACTIONS and action not in (
            "contract", "portfolio", "contracts", "regulatory",
            "regwatch", "aid", "ask", "research"):
        result = legal_query(action, text=" ".join(words[1:]),
                             context=context)
        if not result.get("ok"):
            print(str(result.get("error")), file=sys.stderr)
            return 2
        if getattr(args, "json", False):
            import json as _json
            print(_json.dumps(result, indent=2, default=str))
        else:
            from ...legal.query import format_legal_query
            print(format_legal_query(result))
        return 0
    from ...legal.chat import control_legal_full
    print(control_legal_full(" ".join(words), context=context))
    return 0
