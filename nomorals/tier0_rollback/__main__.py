"""``python -m nomorals.tier0_rollback [action]``.

Standalone department surface: the parity query actions
(status, actions, specialists, list, promotion, history, plan,
rollback, rollback_many, retry, forget, prune, ...) plus the
original proof verbs demo|doctor|health|json|list|recover|
history|plan|audit|metrics|learning|specialists|verify-journal|
compact-journal with no query flags (their shapes are
preserved; demo runs the standalone proof). The local CLI is
the owner-sovereign surface, so scoped actions default to the
local owner scope; --tenant/--owner override.
Examples:
  python -m nomorals.tier0_rollback status --root ~/.nomorals
  python -m nomorals.tier0_rollback list --limit 5
  python -m nomorals.tier0_rollback rollback my-promo
  python -m nomorals.tier0_rollback doctor
"""
from __future__ import annotations

import argparse
import json
import sys

from .corporation import main as _legacy_main
from .query import (TIER0_ROLLBACK_QUERY_ACTIONS,
                    format_tier0_rollback_query,
                    tier0_rollback_query)

__all__ = ["main"]

_LEGACY = ("demo", "doctor", "health", "json", "list",
           "recover", "history", "plan", "audit", "metrics",
           "learning", "specialists", "verify-journal",
           "compact-journal")
_QUERY_FLAGS = ("--tenant", "--owner", "--root", "--limit",
                "--offset", "--name", "--names", "--status",
                "--statuses", "--contains", "--cascade",
                "--force", "--workers", "--keep-last",
                "--json-out")


def main(argv: list[str] | None = None) -> int:
    argv = list(argv) if argv is not None else sys.argv[1:]
    if any(not isinstance(arg, str) for arg in argv):
        raise TypeError("argv must be a sequence of strings")
    has_query_flags = any(arg.split("=", 1)[0] in _QUERY_FLAGS
                          for arg in argv[1:])
    if not argv:
        return _legacy_main(["demo"])
    if not has_query_flags and argv[0] in _LEGACY:
        return _legacy_main(argv)
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.tier0_rollback")
    parser.add_argument(
        "action", nargs="?", default="status",
        choices=list(TIER0_ROLLBACK_QUERY_ACTIONS))
    parser.add_argument("words", nargs="*",
                        help="rollback/retry/forget/promotion: "
                             "name; command: plain words")
    for flag in ("text", "name", "status", "contains",
                 "description"):
        parser.add_argument(f"--{flag}", default="")
    parser.add_argument("--names", default="",
                        help="comma-separated promotion names")
    parser.add_argument("--statuses", default="",
                        help="comma-separated statuses")
    parser.add_argument("--cascade", action="store_true",
                        default=None)
    parser.add_argument("--force", action="store_true",
                        default=None)
    for flag in ("workers", "attempts", "keep-last",
                 "history-limit", "jobs"):
        parser.add_argument(f"--{flag}", type=int, default=None)
    for flag in ("timeout-s", "backoff-s", "max-backoff-s",
                 "stuck-after-s", "sleep-s"):
        parser.add_argument(f"--{flag}", type=float, default=None)
    parser.add_argument("--tenant", dest="tenant_id",
                        default="local-cli")
    parser.add_argument("--owner", dest="owner_id", default="owner")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--root", default=None)
    parser.add_argument("--json-out", action="store_true")
    args = parser.parse_args(argv)
    fields = {}
    for key, value in vars(args).items():
        if key in ("action", "json_out", "words") \
                or value in ("", None):
            continue
        if key in ("names", "statuses"):
            value = [part.strip() for part in value.split(",")
                     if part.strip()]
        fields[key] = value
    if args.words:
        if args.action in ("rollback", "retry", "forget",
                           "promotion", "history", "record"):
            fields.setdefault("name", args.words[0])
        elif args.action == "command":
            fields.setdefault("text", " ".join(args.words))
        elif args.action in ("rollback_many", "plan"):
            fields.setdefault("names", args.words)
        else:
            print(f"{args.action} takes no positional words",
                  file=sys.stderr)
            return 2
    out = tier0_rollback_query(args.action, **fields)
    if args.json_out:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_tier0_rollback_query(out),
              file=sys.stdout if out.get("ok") else sys.stderr)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
