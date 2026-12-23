"""``nm ticket`` — Discord tickets filed as GitHub issues, both ways.

    nm ticket list [--json]
    nm ticket open <owner/repo> | <title> [| <body>]
    nm ticket status <ref>
    nm ticket comment <ref> | <text>
    nm ticket close <ref>
    nm ticket sync [ref]

Delegates to nomorals.relay.cli so chat, brain tool and CLI share
one engine and one rendering.
"""
from __future__ import annotations

__all__ = [
    "_cmd_ticket",
]

from typing import Any


def _cmd_ticket(args: Any, context: Any) -> int:
    from ...relay.cli import main as _ticket_main
    words = list(getattr(args, "task", None) or [])
    if getattr(args, "json", False) and "--json" not in words:
        words.append("--json")
    return _ticket_main(words, lambda: context)
