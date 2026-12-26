"""``python -m nomorals.autonomy [action]``.

Standalone department surface: the wave-271 parity query actions
(status, why_last, why_list, ladder, rhythm, budget_check,
usage, health, qa, ...) — the local CLI is the owner-sovereign
surface, so scoped actions default to the local owner scope;
--tenant/--owner override. --home names the NM_HOME store root.
Legacy ``nm autonomy`` verbs status/tick/report/on/off/budget/
ledger keep their shapes there. Examples:
  python -m nomorals.autonomy status
  python -m nomorals.autonomy why_last
  python -m nomorals.autonomy ladder
  nm autonomy why
"""
from __future__ import annotations

import argparse
import json
import sys

from .query import AUTONOMY_QUERY_ACTIONS, autonomy_query
from .query import format_autonomy_query

__all__ = ["main"]

_ALIASES = {"doctor": "health", "explain": "why_last",
            "list": "why_list", "prep": "usage"}


def main(argv: list[str] | None = None) -> int:
    argv = list(argv) if argv is not None else sys.argv[1:]
    if any(not isinstance(arg, str) for arg in argv):
        raise TypeError("argv must be a sequence of strings")
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.autonomy")
    parser.add_argument(
        "action", nargs="?", default="status",
        choices=list(AUTONOMY_QUERY_ACTIONS) + list(_ALIASES))
    parser.add_argument("words", nargs="*",
                        help="command/why: plain words")
    for flag in ("text", "contains", "name", "firing-id",
                 "item-id", "what-fired", "model", "did",
                 "happened", "victim", "preempted-by", "reason",
                 "priority", "current", "incoming", "kind",
                 "title", "detail", "note", "organ", "state",
                 "intensity", "profile", "quiet-hours"):
        parser.add_argument(f"--{flag}", default="")
    parser.add_argument("--force", action="store_true",
                        default=None)
    parser.add_argument("--busy", action="store_true",
                        default=None)
    parser.add_argument("--quiet-start", type=int, default=None)
    parser.add_argument("--quiet-end", type=int, default=None)
    for flag in ("now", "urgency", "importance",
                 "interruptibility", "ceiling-tokens",
                 "ceiling-cost", "ceiling-seconds",
                 "spent-tokens", "spent-cost", "spent-seconds"):
        parser.add_argument(f"--{flag}", type=float, default=None)
    parser.add_argument("--home", default=None,
                        help="NM_HOME store root")
    parser.add_argument("--tenant", dest="tenant_id",
                        default="local-cli")
    parser.add_argument("--owner", dest="owner_id", default="owner")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--json-out", action="store_true")
    args = parser.parse_args(argv)
    action = _ALIASES.get(args.action, args.action)
    fields = {}
    for key, value in vars(args).items():
        if key in ("action", "json_out", "words") \
                or value in ("", None):
            continue
        fields[key] = value
    if args.words:
        if action in ("command", "dispatch"):
            fields.setdefault("text", " ".join(args.words))
        elif action == "why":
            fields.setdefault("firing_id", args.words[0])
        elif action in ("why_list", "preemptions", "usage"):
            fields.setdefault("contains", " ".join(args.words))
        else:
            print(f"{action} takes no positional words",
                  file=sys.stderr)
            return 2
    out = autonomy_query(action, **fields)
    if args.json_out:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_autonomy_query(out),
              file=sys.stdout if out.get("ok") else sys.stderr)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
