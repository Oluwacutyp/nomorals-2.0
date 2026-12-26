"""``nm prefs`` — learned cross-domain taste from the terminal.

Mirrors chat ``/prefs`` and the ``preferences`` brain tool over the
one composed ``preferences_query`` (wave 229), so the three
surfaces cannot drift::

    nm prefs status
    nm prefs list
    nm prefs show music
    nm prefs like music genre:afrobeats era:2010s
    nm prefs dislike search source:web
    nm prefs record music approve genre:jazz
    nm prefs rank music a=genre:afrobeats,era:2010s b=genre:rock
    nm prefs score music genre:afrobeats
    nm prefs search afrobeats
    nm prefs weights [domain]
    nm prefs signals [domain] [n]
    nm prefs learn
    nm prefs clear music
    nm prefs actions|adapters|capabilities|config|health|metrics|
             learning|department|qa|doctor

Plain words work too: ``nm prefs like music genre:afrobeats`` is
the same verb Telegram/WhatsApp ``/prefs`` speaks.  The handler
reads the verb and tokens from ``args.prefs_args`` (REMAINDER) and
also tolerates being called with a plain token list, so it is
testable without the parser.
"""

from __future__ import annotations

__all__ = [
    "run_prefs",
    "_cmd_prefs",
]

import argparse
from typing import Any

_USAGE = ("usage: nm prefs status | list | show <domain> | "
          "like <domain> axis:value ... | "
          "dislike <domain> axis:value ... | "
          "record <domain> approve|disapprove axis:value ... | "
          "rank <domain> <label>=axis:value,... ... | "
          "score <domain> axis:value ... | search <words> | "
          "weights [domain] | signals [domain] [n] | learn | "
          "clear <domain> | actions | adapters | capabilities | "
          "config | health | metrics | learning | department | "
          "qa | doctor")

_SIMPLE = ("status", "list", "learn", "actions", "adapters",
           "capabilities", "config", "health", "metrics",
           "learning", "department", "qa", "doctor", "home")


def run_prefs(tokens: list[str]) -> tuple[int, str]:
    """Execute one ``nm prefs`` invocation; returns (exit_code, text)."""
    from ...preferences.query import preferences_query
    from ...preferences.service import parse_pairs

    if isinstance(tokens, str) or not isinstance(
            tokens, (list, tuple)) or any(
            not isinstance(t, str) for t in tokens):
        return 2, _USAGE
    verb = tokens[0].lower().replace("-", "_") if tokens else "status"
    rest = list(tokens[1:])
    fields: dict[str, Any] = {"limit": 1_000_000}
    if verb in _SIMPLE:
        if rest and verb in ("actions", "adapters",
                             "capabilities", "list"):
            fields["query"] = " ".join(rest)
        elif rest:
            return 2, _USAGE
    elif verb == "search":
        if not rest:
            return 2, _USAGE
        fields["query"] = " ".join(rest)
    elif verb == "show":
        if len(rest) != 1:
            return 2, _USAGE
        fields["domain"] = rest[0]
    elif verb == "weights":
        if len(rest) > 1:
            return 2, _USAGE
        if rest:
            fields["domain"] = rest[0]
    elif verb in ("like", "dislike", "score"):
        if len(rest) < 2:
            return 2, _USAGE
        item = parse_pairs(rest[1:])
        if item is None:
            return 2, "bad axis:value pairs — " + _USAGE
        fields.update(domain=rest[0], item=item)
        if verb in ("like", "dislike"):
            fields["source"] = "cli"
    elif verb == "record":
        if len(rest) < 3 or rest[1].lower() not in (
                "approve", "disapprove", "like", "dislike"):
            return 2, _USAGE
        item = parse_pairs(rest[2:])
        if item is None:
            return 2, "bad axis:value pairs — " + _USAGE
        fields.update(domain=rest[0], item=item,
                      approve=rest[1].lower() in ("approve", "like"),
                      source="cli")
    elif verb in ("rank", "reader_rank"):
        if len(rest) < 2:
            return 2, _USAGE
        candidates: list[dict[str, Any]] = []
        for index, field in enumerate(rest[1:], 1):
            label, sep, axes_text = field.partition("=")
            if not sep:
                axes_text, label = label, f"candidate {index}"
            pairs = [p.strip() for p in axes_text.split(",")
                     if p.strip()]
            item = parse_pairs(pairs)
            if item is None:
                return 2, "bad candidate — " + _USAGE
            item["title"] = label.strip()
            candidates.append(item)
        fields.update(domain=rest[0], candidates=candidates)
    elif verb == "signals":
        domain, limit = "", None
        for token in rest:
            if token.isdigit():
                limit = int(token)
                if limit < 1:
                    # n=0 never widens to every signal.
                    return 2, _USAGE
            elif not domain:
                domain = token
            else:
                return 2, _USAGE
        if domain:
            fields["domain"] = domain
        result = preferences_query(verb, **fields)
        if not result.get("ok"):
            return 1, str(result.get("error")
                          or "preferences failed")
        rows = result["signals"]
        shown = rows[-limit:] if limit else rows
        lines = [f"│ {result['total']} signal(s)"
                 + (f" · {result['domain']}"
                    if result.get("domain") else " · all domains")]
        for row in reversed(shown):
            verdict = "♥ approve" if row.get("approve") \
                else "✕ disapprove"
            lines.append(
                f"│ {row.get('domain', '')} {verdict} "
                f"{float(row.get('delta') or 0):+.2f} "
                f"[{row.get('source', '')}] {row.get('item')}")
        if not rows:
            lines.append("│ no signals yet — `/prefs like music | "
                         "genre:afrobeats` teaches it")
        return 0, "\n".join(lines)
    elif verb == "clear":
        if len(rest) != 1:
            return 2, _USAGE
        # The CLI verb itself is the owner's explicit erase intent
        # (legacy shape); the query still requires confirm.
        fields.update(domain=rest[0], confirm=True)
    else:
        return 2, "unknown prefs verb\n" + _USAGE
    result = preferences_query(verb, **fields)
    if not result.get("ok"):
        return 1, str(result.get("error") or "preferences failed")
    # Legacy service frame where the organ provides one; the
    # composed plain-words reply everywhere else.
    return 0, str(result.get("text") or result.get("reply") or "")


def _cmd_prefs(args: argparse.Namespace, context: Any) -> int:
    """Route `nm prefs` — learned taste, same store as chat /prefs."""
    tokens = list(getattr(args, "prefs_args", None) or [])
    if not tokens and getattr(args, "prefs_action", None):
        tokens = [str(args.prefs_action),
                  *[str(t) for t in getattr(args, "prefs_rest", []) or []]]
    code, text = run_prefs(tokens)
    print(text)
    return code
