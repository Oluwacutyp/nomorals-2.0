"""``nm anime`` — anime/manga lookup from the console.

The console twin of chat ``/anime`` (``agents/partner/
runtime_anime.py``) over the same brain tool (``tools/anime.py``):
``nm anime title frieren``, ``nm anime top``, ``nm anime airing``,
``nm anime favorites add frieren``. No second lookup logic — the
command only parses argv and prints what the tool returns.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

__all__ = ["_cmd_anime"]


def _cmd_anime(args: argparse.Namespace, context: Any) -> int:
    """Route ``nm anime <action> <words...> [--kind anime|manga]``."""
    from ...tools.anime import run_anime

    action = str(getattr(args, "anime_action", "") or "title").strip().lower()
    words = [str(w) for w in (getattr(args, "anime_rest", []) or [])]
    kind = str(getattr(args, "kind", "") or "anime").strip().lower()
    user = str(getattr(args, "user", "") or "").strip()
    n = int(getattr(args, "n", 0) or 0)
    query = " ".join(words)

    if action == "favorites":
        sub = (words[0].lower() if words else "list")
        if sub not in ("list", "add", "remove", "open"):
            print(f"unknown favorites action: {sub} "
                  "(list|add|remove|open)", file=sys.stderr)
            return 2
        kind = sub
        query = " ".join(words[1:])
        if sub == "open":
            try:
                n = int(words[1]) if len(words) > 1 else n
            except ValueError:
                print("favorites open needs a number.", file=sys.stderr)
                return 2
    elif action == "open":
        try:
            n = int(words[0]) if words else n
        except ValueError:
            print(f"open needs a number, not {words[0]!r}.",
                  file=sys.stderr)
            return 2
        query = ""
    try:
        result = run_anime(context, action=action, query=query,
                           kind=kind, user=user, n=n)
    except Exception as exc:  # noqa: BLE001 - a failed lookup is a CLI error, not a crash
        print(f"anime {action} failed: {type(exc).__name__}: {exc}",
              file=sys.stderr)
        return 1
    if getattr(args, "json", False):
        print(json.dumps({"action": action, "query": query, "kind": kind,
                          "result": result}, indent=2, default=str))
    else:
        print(result)
    return 0
