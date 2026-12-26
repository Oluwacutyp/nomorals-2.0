"""``python -m nomorals.anticipation [action]``.

Standalone department surface: the parity query actions (status,
mechanisms, claims, health/doctor, pre_mortem, drill, proof, ...)
plus plain ``command`` words. The local CLI is the owner-sovereign
surface, so scoped actions default to the local owner scope;
--tenant/--owner override. Examples:
  python -m nomorals.anticipation status
  python -m nomorals.anticipation claims --limit 5
  python -m nomorals.anticipation doctor
  python -m nomorals.anticipation command anticipation proof
"""
from __future__ import annotations

import argparse
import json
import sys

from .query import (ANTICIPATION_QUERY_ACTIONS,
                    anticipation_query, format_anticipation_query)

__all__ = ["main"]

_ALIASES = {"doctor": "health", "demo": "proof",
            "premortem": "pre_mortem"}


def main(argv: list[str] | None = None) -> int:
    argv = list(argv) if argv is not None else sys.argv[1:]
    if any(not isinstance(arg, str) for arg in argv):
        raise TypeError("argv must be a sequence of strings")
    if argv and argv[0] in _ALIASES:
        argv[0] = _ALIASES[argv[0]]
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.anticipation")
    parser.add_argument(
        "action", nargs="?", default="status",
        choices=list(ANTICIPATION_QUERY_ACTIONS))
    parser.add_argument("words", nargs="*",
                        help="command/pre_mortem/deploy: plain words")
    for flag in ("text", "contains", "mechanism", "detail",
                 "profile"):
        parser.add_argument(f"--{flag}", default="")
    for flag in ("mechanisms", "guards", "components"):
        parser.add_argument(f"--{flag}", nargs="*", default=None)
    parser.add_argument("--weight", type=float, default=None)
    parser.add_argument("--budget", type=int, default=None)
    parser.add_argument("--seed", type=int, default=None)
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
        if args.action in ("command", "pre_mortem", "deploy"):
            fields.setdefault("text", " ".join(args.words))
        else:
            print(f"{args.action} takes no positional words",
                  file=sys.stderr)
            return 2
    out = anticipation_query(args.action, **fields)
    if args.json_out:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_anticipation_query(out),
              file=sys.stdout if out.get("ok") else sys.stderr)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
