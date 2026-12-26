"""``python -m nomorals.immune [action]``.

Standalone department surface: the parity query actions
(status, actions, specialists, antibodies, corpus, gate, scan,
...) plus the original proof verbs demo|doctor|health|json
with no scope flags (their department proof shapes are
preserved; synthetic seams, no live enforcement).
Examples:
  python -m nomorals.immune status --root ~/.nomorals
  python -m nomorals.immune antibodies --tenant t1 --owner alice
  python -m nomorals.immune gate --tenant t1 --owner alice
"""
from __future__ import annotations

import argparse
import json
import sys

from .department import main as _department_main
from .query import (IMMUNE_QUERY_ACTIONS, format_immune_query,
                    immune_query)

__all__ = ["main"]

_PROOF = ("demo", "doctor", "health", "json")
_QUERY_FLAGS = ("--tenant", "--owner", "--root", "--limit",
                "--offset", "--pattern", "--text", "--json")


def main(argv: list[str] | None = None) -> int:
    argv = list(argv) if argv is not None else sys.argv[1:]
    has_query_flags = any(arg.split("=", 1)[0] in _QUERY_FLAGS
                          for arg in argv[1:])
    if not argv or (not has_query_flags and argv[0] in _PROOF):
        return _department_main(argv)
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.immune")
    parser.add_argument("action", nargs="?", default="status",
                        choices=list(IMMUNE_QUERY_ACTIONS))
    parser.add_argument("--text", default="")
    parser.add_argument("--pattern", default="")
    parser.add_argument("--reason", default="")
    parser.add_argument("--antibody-id", dest="antibody_id",
                        default="")
    parser.add_argument("--grant-id", dest="grant_id", default="")
    parser.add_argument("--process-id", dest="process_id",
                        default="")
    parser.add_argument("--artifact", default="")
    parser.add_argument("--kind", default="")
    parser.add_argument("--pathogen-class", dest="pathogen_class",
                        default="")
    parser.add_argument("--casefile-id", dest="casefile_id",
                        default="")
    parser.add_argument("--seconds", type=float, default=None)
    parser.add_argument("--spawned", type=float, default=None)
    parser.add_argument("--growth", type=float, default=None)
    parser.add_argument("--tokens", type=float, default=None)
    parser.add_argument("--grants", type=float, default=None)
    parser.add_argument("--errors", type=float, default=None)
    parser.add_argument("--system", action="store_true")
    parser.add_argument("--resolved", action="store_true")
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
    out = immune_query(args.action, **fields)
    if args.json:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_immune_query(out),
              file=sys.stdout if out.get("ok") else sys.stderr)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
