"""``python -m nomorals.triage [action]``.

Standalone department surface: the parity query actions (status,
actions, specialists, capabilities, board, queue, decisions,
classify, track, sync, ...) plus the original proof verbs
doctor|capabilities|classify TITLE|batch|stats|self-test|demo|
speed-proof|status|qa with no scope flags (their department proof
shapes are preserved). Live sync still needs a connected GitHub
credential and is named unavailable without one. Examples:
  python -m nomorals.triage status --root ~/.nomorals
  python -m nomorals.triage board --tenant t1 --owner alice
  python -m nomorals.triage queue --tenant t1 --owner alice \
      --repo owner/name
"""
from __future__ import annotations

import argparse
import json
import sys

from .query import (TRIAGE_QUERY_ACTIONS, format_triage_query,
                    triage_query)

__all__ = ["main"]

_PROOF = ("doctor", "capabilities", "batch", "stats", "self-test",
          "demo", "speed-proof", "status", "qa")
_QUERY_FLAGS = ("--tenant", "--owner", "--root", "--limit",
                "--offset", "--repo", "--key", "--decision-id",
                "--option", "--title", "--keep", "--json")


def main(argv: list[str] | None = None) -> int:
    argv = list(argv) if argv is not None else sys.argv[1:]
    has_query_flags = any(arg.split("=", 1)[0] in _QUERY_FLAGS
                          for arg in argv[1:])
    if argv and not has_query_flags and (
            argv[0] in _PROOF
            or (argv[0] == "classify" and len(argv) > 1)):
        from .department import main as department_main
        return department_main(argv)
    parser = argparse.ArgumentParser(prog="python -m nomorals.triage")
    parser.add_argument("action", nargs="?", default="status",
                        choices=list(TRIAGE_QUERY_ACTIONS))
    parser.add_argument("--text", default="")
    parser.add_argument("--repo", default="")
    parser.add_argument("--key", default="")
    parser.add_argument("--number", type=int, default=None)
    parser.add_argument("--decision-id", dest="decision_id",
                        default="")
    parser.add_argument("--option", default="")
    parser.add_argument("--decision-status", dest="decision_status",
                        default="")
    parser.add_argument("--title", default="")
    parser.add_argument("--body", default="")
    parser.add_argument("--tenant", dest="tenant_id", default="")
    parser.add_argument("--owner", dest="owner_id", default="")
    parser.add_argument("--keep", type=int, default=None)
    parser.add_argument("--fetch-limit", dest="fetch_limit",
                        type=int, default=None)
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--root", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    fields = {k: v for k, v in vars(args).items()
              if k not in ("action", "json") and v not in ("", None)}
    out = triage_query(args.action, **fields)
    if args.json:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_triage_query(out),
              file=sys.stdout if out.get("ok") else sys.stderr)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
