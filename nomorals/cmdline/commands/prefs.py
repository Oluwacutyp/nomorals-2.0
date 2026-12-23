"""``nm prefs`` — learned cross-domain taste from the terminal.

Mirrors chat ``/prefs`` and the ``preferences`` brain tool over the
one :class:`~nomorals.preferences.service.PreferencesService`, so the
three surfaces cannot drift::

    nm prefs status
    nm prefs list
    nm prefs show music
    nm prefs like music genre:afrobeats era:2010s
    nm prefs dislike search source:web
    nm prefs rank music a=genre:afrobeats,era:2010s b=genre:rock
    nm prefs signals [domain] [n]
    nm prefs learn
    nm prefs clear music

Wiring (shared files, integrator): parser + dispatch entries are in
docs/HEALTH_LIFE_PEOPLE.md.  The handler reads the verb and tokens
from ``args.prefs_args`` (REMAINDER) and also tolerates being called
with a plain token list, so it is testable without the parser.
"""

from __future__ import annotations

__all__ = [
    "run_prefs",
    "_cmd_prefs",
]

import argparse
from typing import Any

_USAGE = ("usage: nm prefs status | list | show <domain> | "
          "like <domain> axis:value ... | dislike <domain> axis:value ... | "
          "rank <domain> <label>=axis:value,... ... | "
          "signals [domain] [n] | learn | clear <domain>")


def run_prefs(tokens: list[str]) -> tuple[int, str]:
    """Execute one ``nm prefs`` invocation; returns (exit_code, text)."""
    from ...preferences.service import PreferencesService, parse_pairs

    verb = tokens[0].lower() if tokens else "status"
    rest = tokens[1:]
    service = PreferencesService()
    try:
        if verb == "status":
            result = service.status()
        elif verb == "list":
            result = service.list_domains()
        elif verb == "show":
            if not rest:
                return 2, _USAGE
            result = service.show(rest[0])
        elif verb in ("like", "dislike"):
            if len(rest) < 2:
                return 2, _USAGE
            item = parse_pairs(rest[1:])
            if item is None:
                return 2, ("bad axis:value pairs — " + _USAGE)
            result = service.record(rest[0], item, verb == "like",
                                    source="cli")
        elif verb == "rank":
            if len(rest) < 2:
                return 2, _USAGE
            candidates: list[dict[str, Any]] = []
            for index, field in enumerate(rest[1:], 1):
                label, sep, axes_text = field.partition("=")
                if not sep:
                    axes_text, label = label, f"candidate {index}"
                pairs = [p.strip() for p in axes_text.split(",") if p.strip()]
                item = parse_pairs(pairs)
                if item is None:
                    return 2, f"bad candidate {field!r} — " + _USAGE
                item["title"] = label.strip()
                candidates.append(item)
            result = service.rank(rest[0], candidates)
        elif verb == "signals":
            domain, limit = "", 0
            for token in rest:
                if token.isdigit():
                    limit = int(token)
                elif not domain:
                    domain = token
            result = service.signals(domain, limit=limit)
        elif verb == "learn":
            result = service.learn()
        elif verb == "clear":
            if not rest:
                return 2, _USAGE
            result = service.clear(rest[0])
        else:
            return 2, f"unknown prefs verb {verb!r}\n" + _USAGE
    finally:
        service.store.close()
    if not result.get("ok"):
        return 1, str(result.get("error") or "preferences failed")
    return 0, str(result.get("text") or "")


def _cmd_prefs(args: argparse.Namespace, context: Any) -> int:
    """Route `nm prefs` — learned taste, same store as chat /prefs."""
    tokens = list(getattr(args, "prefs_args", None) or [])
    if not tokens and getattr(args, "prefs_action", None):
        tokens = [str(args.prefs_action),
                  *[str(t) for t in getattr(args, "prefs_rest", []) or []]]
    code, text = run_prefs(tokens)
    print(text)
    return code
