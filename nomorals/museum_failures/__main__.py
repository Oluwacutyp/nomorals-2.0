"""``python -m nomorals.museum_failures [action]``.

Standalone department surface: the parity query actions
(status, actions, specialists, recent, groups, trend, record,
acknowledge, prune, import, ...) plus the original proof verbs
demo|doctor|health|json|recent|groups|metrics|trend|alerts|
learning|specialists with no query flags (their shapes are
preserved; demo runs the net-zero standalone proof). The local
CLI is the owner-sovereign surface, so scoped actions default
to the local owner scope; --tenant/--owner override.
Examples:
  python -m nomorals.museum_failures status --root ~/.nomorals
  python -m nomorals.museum_failures recent --limit 5
  python -m nomorals.museum_failures record museum.index "boom"
  python -m nomorals.museum_failures doctor
"""
from __future__ import annotations

import argparse
import json
import sys

from .corporation import main as _legacy_main
from .query import (MUSEUM_FAILURES_QUERY_ACTIONS,
                    format_museum_failures_query,
                    museum_failures_query)

__all__ = ["main"]

_LEGACY = ("demo", "doctor", "health", "json", "recent",
           "groups", "metrics", "trend", "alerts", "learning",
           "specialists")
_QUERY_FLAGS = ("--tenant", "--owner", "--root", "--limit",
                "--offset", "--site", "--message", "--fingerprint",
                "--contains", "--keep-last", "--json-out")


def main(argv: list[str] | None = None) -> int:
    argv = list(argv) if argv is not None else sys.argv[1:]
    has_query_flags = any(arg.split("=", 1)[0] in _QUERY_FLAGS
                          for arg in argv[1:])
    if not argv:
        return _legacy_main(["demo"])
    if not has_query_flags and argv[0] in _LEGACY:
        return _legacy_main(argv)
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.museum_failures")
    parser.add_argument(
        "action", nargs="?", default="status",
        choices=list(MUSEUM_FAILURES_QUERY_ACTIONS))
    parser.add_argument("words", nargs="*",
                        help="record: site message; "
                             "acknowledge: fingerprint")
    for flag in ("text", "site", "site-prefix", "exc-type",
                 "contains", "fingerprint", "message", "detail"):
        parser.add_argument(f"--{flag}", default="")
    parser.add_argument("--rows", default="",
                        help="import rows as a JSON list")
    parser.add_argument("--dedup", action="store_true",
                        default=None)
    parser.add_argument("--no-dedup", dest="dedup",
                        action="store_false")
    for flag in ("keep-last", "total-ever", "threshold",
                 "buckets", "burst"):
        parser.add_argument(f"--{flag}", type=int, default=None)
    for flag in ("since", "until", "bucket-s", "window-s", "now",
                 "older-than", "timeout-s"):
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
        if key == "rows":
            try:
                value = json.loads(value)
            except ValueError:
                print("--rows must be valid JSON", file=sys.stderr)
                return 2
        fields[key] = value
    if args.words:
        if args.action == "record" and len(args.words) >= 2:
            fields.setdefault("site", args.words[0])
            fields.setdefault("message", " ".join(args.words[1:]))
        elif args.action in ("acknowledge", "unacknowledge",
                             "fingerprint_report"):
            fields.setdefault("fingerprint", args.words[0])
        elif args.action == "site_report":
            fields.setdefault("site", args.words[0])
        elif args.action == "command":
            fields.setdefault("text", " ".join(args.words))
        else:
            print(f"{args.action} takes no positional words",
                  file=sys.stderr)
            return 2
    out = museum_failures_query(args.action, **fields)
    if args.json_out:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_museum_failures_query(out),
              file=sys.stdout if out.get("ok") else sys.stderr)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
