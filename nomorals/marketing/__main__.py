"""``python -m nomorals.marketing [action]``.

Standalone department surface: the parity query actions
(status, actions, specialists, providers, rules, tracked,
brief_build, drain, ...) plus the original proof verbs
doctor|capabilities|aeo|batch|stats|self-test|demo|
speed-proof|qa with no scope flags (their department proof
shapes are preserved; synthetic seams, no real sends).
Examples:
  python -m nomorals.marketing status --root ~/.nomorals
  python -m nomorals.marketing rules --tenant t1 --owner alice
  python -m nomorals.marketing tracked --tenant t1 --owner alice
"""
from __future__ import annotations

import argparse
import json
import sys

from .department import main as _department_main
from .query import (MARKETING_QUERY_ACTIONS,
                    format_marketing_query, marketing_query)

__all__ = ["main"]

_PROOF = ("doctor", "capabilities", "aeo", "batch", "stats",
          "self-test", "demo", "speed-proof", "qa", "status")
_QUERY_FLAGS = ("--tenant", "--owner", "--root", "--limit",
                "--offset", "--name", "--brand", "--account",
                "--topic", "--json")


def main(argv: list[str] | None = None) -> int:
    argv = list(argv) if argv is not None else sys.argv[1:]
    has_query_flags = any(arg.split("=", 1)[0] in _QUERY_FLAGS
                          for arg in argv[1:])
    if not argv or (not has_query_flags and argv[0] in _PROOF):
        return _department_main(argv)
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.marketing")
    parser.add_argument("action", nargs="?", default="status",
                        choices=list(MARKETING_QUERY_ACTIONS))
    parser.add_argument("--text", default="")
    parser.add_argument("--name", default="")
    parser.add_argument("--kind", default="")
    parser.add_argument("--brand", default="")
    parser.add_argument("--account", default="")
    parser.add_argument("--platform", default="")
    parser.add_argument("--topic", default="")
    parser.add_argument("--template", default="")
    parser.add_argument("--provider", default="")
    parser.add_argument("--recipient", default="")
    parser.add_argument("--subject", default="")
    parser.add_argument("--body", default="")
    parser.add_argument("--rule", default="")
    parser.add_argument("--preset", default="")
    parser.add_argument("--rule-id", dest="rule_id", default="")
    parser.add_argument("--adset-id", dest="adset_id", default="")
    parser.add_argument("--rate-per-minute",
                        dest="rate_per_minute", type=int,
                        default=None)
    parser.add_argument("--tenant", dest="tenant_id", default="")
    parser.add_argument("--owner", dest="owner_id", default="")
    parser.add_argument("--workers", type=int, default=None)
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--root", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    fields = {}
    for key, value in vars(args).items():
        if key in ("action", "json") or value in ("", None, False):
            continue
        fields[key] = value
    out = marketing_query(args.action, **fields)
    if args.json:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_marketing_query(out),
              file=sys.stdout if out.get("ok") else sys.stderr)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
