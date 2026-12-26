"""``python -m nomorals.tech_radar [action]``.

Standalone department surface: the parity query actions (status,
assumptions, health/doctor, ingest, scan_local, proof, ...) plus
plain ``command`` words. The local CLI is the owner-sovereign
surface, so scoped actions default to the local owner scope;
--tenant/--owner override. Examples:
  python -m nomorals.tech_radar status
  python -m nomorals.tech_radar assumptions --limit 5
  python -m nomorals.tech_radar doctor
  python -m nomorals.tech_radar command tech radar proof
"""
from __future__ import annotations

import argparse
import json
import sys

from .query import (TECH_RADAR_QUERY_ACTIONS, format_tech_radar_query,
                    tech_radar_query)

__all__ = ["main"]

_ALIASES = {"doctor": "health", "demo": "proof", "scan": "scan_local"}


def main(argv: list[str] | None = None) -> int:
    argv = list(argv) if argv is not None else sys.argv[1:]
    if any(not isinstance(arg, str) for arg in argv):
        raise TypeError("argv must be a sequence of strings")
    if argv and argv[0] in _ALIASES:
        argv[0] = _ALIASES[argv[0]]
    parser = argparse.ArgumentParser(prog="python -m nomorals.tech_radar")
    parser.add_argument(
        "action", nargs="?", default="status",
        choices=list(TECH_RADAR_QUERY_ACTIONS))
    parser.add_argument("words", nargs="*",
                        help="command/ingest/mission: plain words")
    for flag in ("text", "contains", "name", "kind", "summary",
                 "department", "maturity", "assumption-id"):
        parser.add_argument(f"--{flag}", default="")
    for flag in ("departments", "capabilities"):
        parser.add_argument(f"--{flag}", nargs="*", default=None)
    parser.add_argument("--trust", type=float, default=None)
    parser.add_argument("--cost", type=float, default=None)
    parser.add_argument("--budget", type=int, default=None)
    parser.add_argument("--breaking", action="store_true",
                        default=None)
    parser.add_argument("--full", action="store_true", default=None)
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
        if args.action in ("command", "ingest", "mission",
                           "register_assumption"):
            fields.setdefault("text", " ".join(args.words))
            if args.action == "ingest":
                fields.setdefault("name", " ".join(args.words))
        else:
            print(f"{args.action} takes no positional words",
                  file=sys.stderr)
            return 2
    out = tech_radar_query(args.action, **fields)
    if args.json_out:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_tech_radar_query(out),
              file=sys.stdout if out.get("ok") else sys.stderr)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
