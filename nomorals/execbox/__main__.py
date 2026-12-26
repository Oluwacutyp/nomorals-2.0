"""``python -m nomorals.execbox [action]``.

Standalone department surface: the parity query actions (status,
actions, specialists, languages, language, detect, run, run_many,
until_green, workers, caps, ...) plus the original proof verbs
demo|doctor|health|json|languages with no query flags (their
shapes are preserved; demo runs the standalone proof). The local
CLI is the owner-sovereign surface, so scoped actions default to
the local owner scope; --tenant/--owner override.
Examples:
  python -m nomorals.execbox status
  python -m nomorals.execbox languages --limit 5
  python -m nomorals.execbox run --lang python --code "print(1)"
  python -m nomorals.execbox doctor
"""
from __future__ import annotations

import argparse
import json
import sys

from .department import main as _legacy_main
from .query import (EXECBOX_QUERY_ACTIONS, format_execbox_query,
                    execbox_query)

__all__ = ["main"]

_LEGACY = ("demo", "doctor", "health", "json", "languages")
_QUERY_FLAGS = ("--tenant", "--owner", "--root", "--limit",
                "--offset", "--lang", "--code", "--contains",
                "--status", "--workers", "--timeout-s",
                "--max-rounds", "--json-out")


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
        prog="python -m nomorals.execbox")
    parser.add_argument(
        "action", nargs="?", default="status",
        choices=list(EXECBOX_QUERY_ACTIONS))
    parser.add_argument("words", nargs="*",
                        help="language/version: lang; detect: "
                             "filename; command: plain words")
    for flag in ("text", "code", "stdin", "lang", "filename",
                 "contains", "status", "expected"):
        parser.add_argument(f"--{flag}", default="")
    parser.add_argument("--argv", default="",
                        help="comma-separated argv words")
    parser.add_argument("--refresh", action="store_true",
                        default=None)
    parser.add_argument("--available-only", action="store_true",
                        default=None)
    for flag in ("workers", "max-rounds", "proof-jobs"):
        parser.add_argument(f"--{flag}", type=int, default=None)
    for flag in ("timeout-s", "sleep-s"):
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
        if key == "argv":
            value = [part for part in value.split(",") if part]
        fields[key] = value
    if args.words:
        if args.action in ("language", "version"):
            fields.setdefault("lang", args.words[0])
        elif args.action == "detect":
            fields.setdefault("filename", args.words[0])
        elif args.action == "command":
            fields.setdefault("text", " ".join(args.words))
        elif args.action == "run":
            fields.setdefault("code", " ".join(args.words))
        else:
            print(f"{args.action} takes no positional words",
                  file=sys.stderr)
            return 2
    out = execbox_query(args.action, **fields)
    if args.json_out:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_execbox_query(out),
              file=sys.stdout if out.get("ok") else sys.stderr)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
