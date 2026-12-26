"""``python -m nomorals.self_improvement [action]``.

Standalone department surface: the parity query actions (status,
actions, specialists, pipeline, brief, targets, deep_eval,
verification, experiments, record, search_demo, ...) plus the
original proof verbs demo|doctor|health|json with no query
flags (their shapes are preserved; demo runs the full proof).
The local CLI is the owner-sovereign surface, so scoped actions
default to the local owner scope; --tenant/--owner override.
Examples:
  python -m nomorals.self_improvement status
  python -m nomorals.self_improvement brief --limit 5
  python -m nomorals.self_improvement doctor
"""
from __future__ import annotations

import argparse
import json
import sys

from .department import main as _legacy_main
from .query import (SELF_IMPROVEMENT_QUERY_ACTIONS,
                    format_self_improvement_query,
                    self_improvement_query)

__all__ = ["main"]

_LEGACY = ("demo", "doctor", "health", "json")
_QUERY_FLAGS = ("--tenant", "--owner", "--root", "--limit",
                "--offset", "--contains", "--workers",
                "--timeout-s", "--json-out")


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
        prog="python -m nomorals.self_improvement")
    parser.add_argument(
        "action", nargs="?", default="status",
        choices=list(SELF_IMPROVEMENT_QUERY_ACTIONS))
    parser.add_argument("words", nargs="*",
                        help="command: plain words")
    for flag in ("text", "contains", "department",
                 "outcome-action", "detail"):
        parser.add_argument(f"--{flag}", default="")
    for flag in ("success", "promoted", "forced", "full"):
        parser.add_argument(f"--{flag}", action="store_true",
                            default=None)
    parser.add_argument("--workers", type=int, default=None)
    for flag in ("timeout-s", "threshold"):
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
        fields[key] = value
    if args.words:
        if args.action == "command":
            fields.setdefault("text", " ".join(args.words))
        else:
            print(f"{args.action} takes no positional words",
                  file=sys.stderr)
            return 2
    out = self_improvement_query(args.action, **fields)
    if args.json_out:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_self_improvement_query(out),
              file=sys.stdout if out.get("ok") else sys.stderr)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
