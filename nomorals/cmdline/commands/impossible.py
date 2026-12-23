"""``nm impossible`` — CLI front door over nomorals.impossible.

Delegates to :func:`nomorals.impossible.chat.control_impossible` — the same
control the chat /impossible command uses — so CLI and chat stay in sync.
The Library graph is built from the context DB when present, so
ask/read/library/digest/physics shelve and retrieve exactly as in chat.
"""

from __future__ import annotations

__all__ = [
    "_cmd_impossible",
]

import sys
from typing import Any


def _cmd_impossible(args: Any, context: Any) -> int:
    """Route ``nm impossible ...``."""
    words = list(getattr(args, "task", None) or [])
    if not words:
        print("usage: nm impossible ask <question> | read <topic> | "
              "library [query] | physics <question> | digest | "
              "solve <problem> [--software] [--fetch-art] | status <id> | "
              "attempt <id> | dossier <id> | queue | charter | lattice | "
              "examples | sources [domain] | cross <problem>",
              file=sys.stderr)
        return 2
    from ...impossible.chat import control_impossible
    graph = None
    try:
        db = getattr(context, "db", None)
        if db is not None:
            from ...agents.kg import KnowledgeGraph
            graph = KnowledgeGraph(db)
    except Exception:  # noqa: BLE001 - verbs degrade honestly without a graph
        graph = None
    print(control_impossible("/impossible " + " ".join(words),
                             context=context, chat_key="cli", graph=graph))
    return 0
