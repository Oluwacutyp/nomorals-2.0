"""``python -m nomorals.cognition [action]``.

Standalone department surface: the wave-272 parity query actions
(status, failures, calibration, thresholds, trajectories,
lessons, proposals, strategies, health, qa, ...) plus the
original demo|doctor|health|json verbs with no query flags
(their JSON shapes preserved via
``nomorals.cognition.department.main``). The local CLI is the
owner-sovereign surface, so scoped actions default to the local
owner scope; --tenant/--owner override. --home names the
NM_HOME database root. Examples:
  python -m nomorals.cognition status
  python -m nomorals.cognition failures --limit 5
  python -m nomorals.cognition demo
  nm cognition failures
"""
from __future__ import annotations

import argparse
import json
import sys

from .department import main as _legacy_main
from .query import COGNITION_QUERY_ACTIONS, cognition_query
from .query import format_cognition_query

__all__ = ["main"]

_LEGACY = ("demo", "doctor", "health", "json")
_QUERY_FLAGS = ("--tenant", "--owner", "--home", "--contains",
                "--task-kind", "--candidates", "--json-out",
                "--offset", "--name", "--model")
_ALIASES = {"demo": "proof", "selftest": "proof",
            "abstention": "thresholds", "list": "strategies"}


def main(argv: list[str] | None = None) -> int:
    argv = list(argv) if argv is not None else sys.argv[1:]
    if any(not isinstance(arg, str) for arg in argv):
        raise TypeError("argv must be a sequence of strings")
    if not argv:
        return _legacy_main(["demo"])
    has_query_flags = any(arg.split("=", 1)[0] in _QUERY_FLAGS
                          for arg in argv[1:])
    if not has_query_flags and argv[0] in _LEGACY:
        return _legacy_main(argv)
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.cognition")
    parser.add_argument(
        "action", nargs="?", default="status",
        choices=list(COGNITION_QUERY_ACTIONS) + list(_ALIASES))
    parser.add_argument("words", nargs="*",
                        help="command/strategy: plain words")
    for flag in ("text", "contains", "name", "task", "task-kind",
                 "capability", "model", "cluster-key", "note",
                 "error"):
        parser.add_argument(f"--{flag}", default="")
    parser.add_argument("--candidates", default="",
                        help="comma-separated candidate names")
    parser.add_argument("--success", action="store_true",
                        default=None)
    parser.add_argument("--failure", dest="success",
                        action="store_false", default=None)
    parser.add_argument("--confidence", type=float, default=None)
    parser.add_argument("--latency-s", type=float, default=None)
    parser.add_argument("--cost", type=float, default=None)
    parser.add_argument("--index", type=int, default=None)
    parser.add_argument("--workers", type=int, default=None,
                        help="parallel lanes (0 = sized to work)")
    parser.add_argument("--home", default=None,
                        help="NM_HOME database root")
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
        if key in ("action", "json_out", "words", "candidates") \
                or value in ("", None):
            continue
        fields[key] = value
    if args.candidates:
        fields["candidates"] = [c.strip() for c in
                                args.candidates.split(",")
                                if c.strip()]
    if args.words:
        if action in ("command", "dispatch"):
            fields.setdefault("text", " ".join(args.words))
        elif action == "strategy":
            fields.setdefault("name", args.words[0])
        elif action in ("strategies", "clusters", "lessons"):
            fields.setdefault("contains", " ".join(args.words))
        else:
            print(f"{action} takes no positional words",
                  file=sys.stderr)
            return 2
    out = cognition_query(action, **fields)
    if args.json_out:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_cognition_query(out),
              file=sys.stdout if out.get("ok") else sys.stderr)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
