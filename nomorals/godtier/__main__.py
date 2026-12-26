"""``python -m nomorals.godtier [action]``.

Standalone department surface: the wave-270 parity query actions
(status, summary, weakest, modules, departments, contract,
health, proof, ...) plus the original scorecard verbs
summary|weakest|package|module|json|departments|health|selftest
with no query flags (their text/JSON shapes are preserved via
``nomorals.godtier.scorecard.main``). The local CLI is the
owner-sovereign surface, so scoped actions default to the local
owner scope; --tenant/--owner override. --root names the scan
root, --home the NM_HOME learning-ledger root. Examples:
  python -m nomorals.godtier status
  python -m nomorals.godtier weakest --limit 5
  python -m nomorals.godtier summary
  nm godtier departments
"""
from __future__ import annotations

import argparse
import json
import sys

from .query import GODTIER_QUERY_ACTIONS, format_godtier_query
from .query import godtier_query
from .scorecard import main as _legacy_main

__all__ = ["main"]

_LEGACY = ("summary", "weakest", "package", "module", "json",
           "departments", "health", "selftest")
_QUERY_FLAGS = ("--tenant", "--owner", "--home", "--contains",
                "--min-modules", "--min-score", "--max-score",
                "--proof-modules", "--text", "--refresh",
                "--include-trivial", "--learning-stats",
                "--json-out", "--offset", "--grade", "--layer")
_ALIASES = {"demo": "proof", "doctor": "health",
            "selftest": "proof", "list": "modules"}


def main(argv: list[str] | None = None) -> int:
    argv = list(argv) if argv is not None else sys.argv[1:]
    if any(not isinstance(arg, str) for arg in argv):
        raise TypeError("argv must be a sequence of strings")
    if not argv:
        return _legacy_main(["summary"])
    has_query_flags = any(arg.split("=", 1)[0] in _QUERY_FLAGS
                          for arg in argv[1:])
    if not has_query_flags and argv[0] in _LEGACY:
        return _legacy_main(argv)
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.godtier")
    parser.add_argument(
        "action", nargs="?", default="status",
        choices=list(GODTIER_QUERY_ACTIONS) + list(_ALIASES))
    parser.add_argument("words", nargs="*",
                        help="command/module/package/department: "
                             "plain words")
    for flag in ("text", "contains", "name", "grade", "layer"):
        parser.add_argument(f"--{flag}", default="")
    parser.add_argument("--full", action="store_true",
                        default=None)
    parser.add_argument("--refresh", action="store_true",
                        default=None)
    parser.add_argument("--include-trivial", action="store_true",
                        default=None)
    parser.add_argument("--learning-stats", action="store_true",
                        default=None)
    parser.add_argument("--workers", type=int, default=None,
                        help="parallel lanes (0 = every lane)")
    parser.add_argument("--min-modules", type=int, default=None)
    parser.add_argument("--min-score", type=float, default=None)
    parser.add_argument("--max-score", type=float, default=None)
    parser.add_argument("--proof-modules", type=int, default=None)
    parser.add_argument("--root", default=None,
                        help="scan root (default: discovered)")
    parser.add_argument("--home", default=None,
                        help="NM_HOME learning-ledger root")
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
        elif action in ("package", "module", "department"):
            fields.setdefault("name", args.words[0])
        elif action in ("modules", "packages", "departments",
                        "weakest"):
            fields.setdefault("contains", " ".join(args.words))
        else:
            print(f"{action} takes no positional words",
                  file=sys.stderr)
            return 2
    out = godtier_query(action, **fields)
    if args.json_out:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_godtier_query(out),
              file=sys.stdout if out.get("ok") else sys.stderr)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
