"""``python -m nomorals.relay [action]``.

Standalone department surface: the parity query actions (status,
actions, specialists, states, verbs, board, ticket, open, sync,
...) plus the original proof verbs demo|doctor|health|json|
tool-spec (health with no scope flags keeps the department proof
shape). Live filing still needs a connected GitHub credential and
is named unavailable without one. Examples:
  python -m nomorals.relay status
  python -m nomorals.relay board --tenant t1 --owner alice
  python -m nomorals.relay open --tenant t1 --owner alice \
      --repo owner/name --title "login broken"
"""
from __future__ import annotations

import argparse
import json
import sys

from .query import RELAY_QUERY_ACTIONS, format_relay_query, relay_query

__all__ = ["main"]

_PROOF = ("demo", "doctor", "json", "tool-spec")


def main(argv: list[str] | None = None) -> int:
    argv = list(argv) if argv is not None else sys.argv[1:]
    if argv and (argv[0] in _PROOF or argv == ["health"]):
        from .department import main as department_main
        return department_main(argv)
    parser = argparse.ArgumentParser(prog="python -m nomorals.relay")
    parser.add_argument("action", nargs="?", default="status",
                        choices=list(RELAY_QUERY_ACTIONS))
    parser.add_argument("--text", default="")
    parser.add_argument("--ref", default="")
    parser.add_argument("--repo", default="")
    parser.add_argument("--title", default="")
    parser.add_argument("--body", default="")
    parser.add_argument("--state", default="")
    parser.add_argument("--labels", default="",
                        help="comma-separated labels")
    parser.add_argument("--tenant", dest="tenant_id", default="")
    parser.add_argument("--owner", dest="owner_id", default="")
    parser.add_argument("--workers", type=int, default=None)
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--root", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    fields = {k: v for k, v in vars(args).items()
              if k not in ("action", "json", "labels")
              and v not in ("", None)}
    if args.labels:
        fields["labels"] = [p.strip() for p in args.labels.split(",")
                            if p.strip()]
    out = relay_query(args.action, **fields)
    if args.json:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_relay_query(out),
              file=sys.stdout if out.get("ok") else sys.stderr)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
